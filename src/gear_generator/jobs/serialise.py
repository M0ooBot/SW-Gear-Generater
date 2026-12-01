"""A gear job as strict JSON, and back (docs/PLAN-MCP.md §2.3, §2.7).

The wire form, schema 1::

    {"schema": 1, "job": "part.build", "requestKey": "gj-…",
     "plan": {"kind": "spur", "recipe": "A", "ops": [{"op": "NewPart", "template": ""}, …]},
     "expect": {"globals": {"degrees": {"Module": 1.5, …}, "radians": {…}}, "valueTolerance": 1e-06},
     "senses": {}, "frames": {}, "locators": []}

An op is its class name under ``"op"`` and every field of ``base.op_fields`` under the field's own name, tuples as
arrays. Lengths are millimetres and angles degrees, as in the plan. The op form is generic: it is read from each op's
type hints, so it serves every op in ``base.OPS`` (a test runs every one through it) and a new op either fits or
fails that test. What a *job* may hold is narrower: M0's ops only (``model.M0_OPS``).

Strict both ways: UTF-8, at most ``model.MAX_JOB_BYTES``; no NaN or infinity; no duplicate, missing or unknown key;
an ``int`` field is never given a ``bool`` or a ``float``, a ``float`` field takes an integer and makes it a float.
"""

from __future__ import annotations

import json
import math
import typing
from dataclasses import fields
from typing import Any, Dict, List, Mapping, Tuple, Union

from ..gears import base
from ..gears.base import BuildPlan, Op
from ..spec import GearSpec
from .model import (JOB_PART_BUILD, M0_OPS, MAX_JOB_BYTES, SCHEMA, Expect, Job, JobError, check_request_key,
                    job_for_plan, job_for_spec)

JOB_KEYS = ("schema", "job", "requestKey", "plan", "expect", "senses", "frames", "locators")
PLAN_KEYS = ("kind", "recipe", "ops")
EXPECT_KEYS = ("globals", "valueTolerance")
OP_KEY = "op"

_OPS_BY_NAME = {cls.__name__: cls for cls in base.OPS}


# -- one op -----------------------------------------------------------------


def _hints(cls: type) -> Dict[str, Any]:
    return typing.get_type_hints(cls, vars(base))


def _encode(hint: Any, value: Any, where: str) -> Any:
    origin = typing.get_origin(hint)
    if hint is bool:
        if not isinstance(value, bool):
            raise JobError(f"{where} is {value!r}, not true or false.")
        return value
    if hint is int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise JobError(f"{where} is {value!r}, not a whole number.")
        return value
    if hint is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise JobError(f"{where} is {value!r}, not a finite number.")
        return float(value)
    if hint is str:
        if not isinstance(value, str):
            raise JobError(f"{where} is {value!r}, not text.")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise JobError(f"{where} is not text UTF-8 can hold: {exc}") from exc
        return value
    if origin is Union:
        for arm in typing.get_args(hint):
            try:
                return _encode(arm, value, where)
            except JobError:
                continue
        raise JobError(f"{where} is {value!r}, which is none of {_hint_words(hint)}.")
    if origin is tuple:
        if not isinstance(value, tuple):
            raise JobError(f"{where} is {value!r}, not a tuple.")
        return [_encode(arm, item, f"{where}[{i}]") for i, (arm, item) in enumerate(_tuple_arms(hint, value, where))]
    raise JobError(f"{where} has the type {hint!r}, which a job cannot carry; that is a fault in Gear Generator.")


def _decode(hint: Any, value: Any, where: str) -> Any:
    origin = typing.get_origin(hint)
    if hint is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise JobError(f"{where} is {value!r}, not a finite number.")
        return float(value)
    if hint in (bool, int, str):
        return _encode(hint, value, where)
    if origin is Union:
        for arm in typing.get_args(hint):
            try:
                return _decode(arm, value, where)
            except JobError:
                continue
        raise JobError(f"{where} is {value!r}, which is none of {_hint_words(hint)}.")
    if origin is tuple:
        if not isinstance(value, list):
            raise JobError(f"{where} is {value!r}, not an array.")
        return tuple(_decode(arm, item, f"{where}[{i}]")
                     for i, (arm, item) in enumerate(_tuple_arms(hint, value, where)))
    raise JobError(f"{where} has the type {hint!r}, which a job cannot carry; that is a fault in Gear Generator.")


def _tuple_arms(hint: Any, value: Any, where: str) -> List[Tuple[Any, Any]]:
    args = typing.get_args(hint)
    if len(args) == 2 and args[1] is Ellipsis:
        return [(args[0], item) for item in value]
    if len(value) != len(args):
        raise JobError(f"{where} has {len(value)} items where {len(args)} belong.")
    return list(zip(args, value))


def _hint_words(hint: Any) -> str:
    return " or ".join(getattr(arm, "__name__", repr(arm)) for arm in typing.get_args(hint))


def op_to_data(op: Op) -> Dict[str, Any]:
    """``{"op": <class name>, <field>: <value>, …}`` in field order, tuples as lists. Raises :class:`JobError` for
    an object that is not an op, or a field whose value does not fit its type."""
    cls = type(op)
    if _OPS_BY_NAME.get(cls.__name__) is not cls:
        raise JobError(f"{op!r} is not a build step.")
    hints = _hints(cls)
    data: Dict[str, Any] = {OP_KEY: cls.__name__}
    for name, value in base.op_fields(op).items():
        data[name] = _encode(hints[name], value, f"{cls.__name__}.{name}")
    return data


def op_from_data(data: Any) -> Op:
    """The op ``data`` describes. Raises :class:`JobError` for an unknown op, or a field missing, unknown or of the
    wrong type."""
    if not isinstance(data, dict):
        raise JobError(f"A step is {data!r}, not an object.")
    name = data.get(OP_KEY)
    cls = _OPS_BY_NAME.get(name) if isinstance(name, str) else None
    if cls is None:
        raise JobError(f"A step names the op {name!r}, which is not one.")
    hints = _hints(cls)
    names = [f.name for f in fields(cls)]
    _exact_keys(data, (OP_KEY, *names), f"The {name} step")
    return cls(**{f: _decode(hints[f], data[f], f"{name}.{f}") for f in names})


# -- the plan and the job ---------------------------------------------------


def plan_to_data(plan: BuildPlan) -> Dict[str, Any]:
    """``{"kind", "recipe", "ops"}``. A plan's ``path`` and ``notes`` have no place in a job: refused when set."""
    if plan.path or plan.notes:
        raise JobError("A job's plan carries no path and no notes.")
    return {"kind": _text(plan.kind, "plan.kind"), "recipe": _text(plan.recipe, "plan.recipe"),
            "ops": [op_to_data(op) for op in plan.ops]}


def plan_from_data(data: Any) -> BuildPlan:
    _exact_keys(data, PLAN_KEYS, "The plan")
    ops = data["ops"]
    if not isinstance(ops, list):
        raise JobError(f"plan.ops is {type(ops).__name__}, not an array.")
    return BuildPlan(kind=_text(data["kind"], "plan.kind"), recipe=_text(data["recipe"], "plan.recipe"),
                     ops=tuple(op_from_data(op) for op in ops))


def job_to_data(job: Job) -> Dict[str, Any]:
    """The job as plain JSON values, in §2.3's key order."""
    return {
        "schema": job.schema,
        "job": job.job,
        "requestKey": job.request_key,
        "plan": plan_to_data(job.plan),
        "expect": {
            "globals": {"degrees": _numbers(job.expect.degrees, "expect.globals.degrees"),
                        "radians": _numbers(job.expect.radians, "expect.globals.radians")},
            "valueTolerance": _encode(float, job.expect.value_tolerance, "expect.valueTolerance"),
        },
        "senses": dict(job.senses),
        "frames": dict(job.frames),
        "locators": list(job.locators),
    }


def job_from_data(data: Any) -> Job:
    """The job ``data`` describes, held to everything :func:`model.job_for_plan` holds a new job to, and to its own
    expectations naming the plan's globals in order. Raises :class:`JobError`."""
    _exact_keys(data, JOB_KEYS, "The job")
    schema = data["schema"]
    if isinstance(schema, bool) or schema != SCHEMA or not isinstance(schema, int):
        raise JobError(f"The job is schema {schema!r}; this reads schema {SCHEMA}.")
    if data["job"] != JOB_PART_BUILD:
        raise JobError(f"The job is {data['job']!r}; M0 serves {JOB_PART_BUILD!r} only.")
    for key, empty in (("senses", {}), ("frames", {}), ("locators", [])):
        if data[key] != empty or type(data[key]) is not type(empty):
            raise JobError(f"A part job's {key} is {empty!r}; this one's is {data[key]!r}.")
    request_key = check_request_key(data["requestKey"])
    plan = plan_from_data(data["plan"])
    expect = data["expect"]
    _exact_keys(expect, EXPECT_KEYS, "expect")
    _exact_keys(expect["globals"], ("degrees", "radians"), "expect.globals")
    degrees = _numbers(expect["globals"]["degrees"], "expect.globals.degrees")
    radians = _numbers(expect["globals"]["radians"], "expect.globals.radians")
    tolerance = _decode(float, expect["valueTolerance"], "expect.valueTolerance")
    if tolerance <= 0.0:
        raise JobError(f"expect.valueTolerance is {tolerance!r}, not above 0.")

    job = job_for_plan(plan, request_key)        # every refusal a new job gets
    if job.plan != plan:
        raise JobError("The job's plan holds a SaveAs, and a job never saves.")
    names = [op.name for op in plan.globals()]
    for trig, values in (("degrees", degrees), ("radians", radians)):
        if list(values) != names:
            raise JobError(f"expect.globals.{trig} names {list(values)}, not the plan's globals {names} in order.")
    return Job(request_key=request_key, plan=plan, expect=Expect(degrees=degrees, radians=radians,
                                                                  value_tolerance=tolerance))


# -- text -------------------------------------------------------------------


def dumps(job: Job, indent: Union[int, None] = None) -> str:
    """The job as strict JSON text: compact, or ``indent``-ed for a fixture. Raises :class:`JobError` past
    :data:`model.MAX_JOB_BYTES` as UTF-8."""
    return dump_data(job_to_data(job), indent)


def dump_data(data: Mapping[str, Any], indent: Union[int, None] = None) -> str:
    """Encode one job envelope within the service's UTF-8 byte limit."""
    separators = (",", ":") if indent is None else (",", ": ")
    try:
        text = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=indent,
                          separators=separators)
        size = len(text.encode("utf-8"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise JobError(f"The job is not strict JSON in UTF-8: {exc}") from exc
    if size > MAX_JOB_BYTES:
        raise JobError(f"The job is {size} bytes as UTF-8, over the {MAX_JOB_BYTES} a job may be.")
    return text


def encode(job: Job) -> bytes:
    """:func:`dumps` as UTF-8 bytes, what goes on the wire."""
    return dumps(job).encode("utf-8")


def loads(text: Union[str, bytes]) -> Job:
    """The job in ``text`` (str, or UTF-8 bytes with no byte-order mark). Raises :class:`JobError` for anything that
    is not a sound M0 job in strict JSON."""
    if isinstance(text, (bytes, bytearray)):
        if len(text) > MAX_JOB_BYTES:
            raise JobError(f"The job is {len(text)} bytes, over the {MAX_JOB_BYTES} a job may be.")
        try:
            text = bytes(text).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise JobError(f"The job is not UTF-8: {exc}") from exc
    if not isinstance(text, str):
        raise JobError(f"A job is text, not {type(text).__name__}.")
    if text.startswith("﻿"):
        raise JobError("The job starts with a byte-order mark, which strict JSON does not.")
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise JobError(f"The job is not UTF-8: {exc}") from exc
    if size > MAX_JOB_BYTES:
        raise JobError(f"The job is {size} bytes as UTF-8, over the {MAX_JOB_BYTES} a job may be.")
    try:
        data = json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_no_constant)
    except ValueError as exc:            # json.JSONDecodeError, and JobError from the hooks, are ValueErrors
        if isinstance(exc, JobError):
            raise
        raise JobError(f"The job is not JSON: {exc}") from exc
    return job_from_data(data)


def spur_trial_job(spec: GearSpec, request_key: str) -> str:
    """The M0 runner's one call: the ``part.build`` job for one plain spur gear, as the JSON text to send. Raises
    :class:`model.JobError`, before anything is sent, for a gear outside M0 or one that does not work out."""
    return dumps(job_for_spec(spec, request_key))


# -- helpers ----------------------------------------------------------------


def _exact_keys(data: Any, keys: Tuple[str, ...], what: str) -> None:
    if not isinstance(data, dict):
        raise JobError(f"{what} is {type(data).__name__}, not an object.")
    missing = [k for k in keys if k not in data]
    unknown = [k for k in data if k not in keys]
    if missing or unknown:
        parts = ([f"has no {', '.join(missing)}"] if missing else []) + \
                ([f"has unknown {', '.join(map(repr, unknown))}"] if unknown else [])
        raise JobError(f"{what} {' and '.join(parts)}.")


def _text(value: Any, where: str) -> str:
    return _encode(str, value, where)


def _numbers(values: Any, where: str) -> Dict[str, float]:
    if not isinstance(values, Mapping):
        raise JobError(f"{where} is {type(values).__name__}, not an object.")
    return {_text(name, f"{where} key"): _decode(float, value, f"{where}[{name!r}]") for name, value in values.items()}


def _no_duplicates(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise JobError(f"The key {key!r} appears twice in one object.")
        out[key] = value
    return out


def _no_constant(name: str) -> Any:
    raise JobError(f"{name} is not a number strict JSON allows.")


__all__ = ["JOB_KEYS", "PLAN_KEYS", "EXPECT_KEYS", "OP_KEY", "M0_OPS", "op_to_data", "op_from_data", "plan_to_data",
           "plan_from_data", "job_to_data", "job_from_data", "dumps", "encode", "loads", "spur_trial_job"]
