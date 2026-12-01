"""The M0 gear job as data: one plain spur gear built as a new part (docs/PLAN-MCP.md §2.3, phase M0).

A job is a whole build. Its plan is the gear's :class:`~gear_generator.gears.base.BuildPlan`, exactly as the strip
makes it (``gears.plan_for``), with two changes §2.3 asks for and nothing else:

* the part is made by SW-Agent's gate from SolidWorks' default template, so the plan is made with template ``""``
  and a plan naming any other template is refused (§8, decision 13);
* the build never saves (saving is its own change, §2.2), so the plan is made with no path and its terminal
  ``SaveAs`` is dropped. A ``SaveAs`` anywhere else is refused.

Beside the plan the job carries what the C# compares the read-back against: every global's value in both trig modes
(``BuildPlan.values``), since only SolidWorks knows which one the new document uses, and the tolerance
``swbuild._verify`` uses.

M0 serves ``part.build`` of a plain spur gear only: external spur teeth, recipe A (the involute), machined, no
profile shift, a round bore or none. Everything else is refused here by name, before anything is sent; it comes with
M1 (PLAN-MCP §5). Lengths are millimetres and angles degrees, as in the plan; nothing here converts them.

Nothing in this module talks to SolidWorks or imports :mod:`gear_generator.swbuild` (which imports ``swcom`` and so,
on Windows, ``pythoncom``).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .. import findings
from ..gears import base, kind_for, plan_for
from ..gears.base import BuildPlan, GeometryError
from ..gears.equations import DEGREES, RADIANS, EquationError
from ..spec import DRIVE_ROUND, KIND_SPUR, RECIPE_INVOLUTE, TEETH_EXTERNAL, GearSpec, InputError

SCHEMA = 1
JOB_PART_BUILD = "part.build"
MAX_JOB_BYTES = 192 * 1024          # §2.3's bound on the job as UTF-8, under SW-Agent's 256 KiB service frame
VALUE_TOLERANCE = 1e-6              # swbuild.VALUE_TOLERANCE; a test holds the two together
TRIG_MODES = (DEGREES, RADIANS)

# A requestKey is the runner's; SW-Agent looks a lost job up by it (§2.5). Its rule is the narrowest SW-Agent holds a
# key to, the service pipe's (ServiceProtocol.IsIdentifier: 1 to 128 ASCII letters, digits, "-", "_" and "."), so one
# key serves the shim route (any nonblank text of 128 with no control character) and a service submission alike.
REQUEST_KEY = re.compile(r"[A-Za-z0-9._-]{1,128}")

# The op kinds a plain spur gear's plan holds, and so all the M0 trial's C# interprets. ``SaveAs`` is not among them:
# it is dropped before the job is made. ``ManualStep`` is carried as data and does nothing, as in ``swbuild._run``.
M0_OPS = (
    base.NewPart, base.AddGlobal, base.LinkDimension, base.Axis, base.OpenSketch, base.Circle, base.Arc, base.Line,
    base.EquationCurve, base.Relation, base.Dimension, base.CloseSketch, base.Extrude, base.Cut,
    base.CircularPattern, base.CustomProperty, base.ManualStep, base.Rebuild,
)
M0_PLAN_KIND = KIND_SPUR


class JobError(ValueError):
    """A job that cannot be made, or text that is not a sound job, said as a sentence."""


@dataclass(frozen=True)
class Expect:
    """What the build's read-back is held to: each global's value in a degree and in a radian document, by name, in
    the order the plan adds them, and the relative tolerance (``swbuild._verify``: ``|got - want| <= tol ·
    max(1, |want|)``)."""

    degrees: Dict[str, float]
    radians: Dict[str, float]
    value_tolerance: float = VALUE_TOLERANCE


@dataclass(frozen=True)
class Job:
    """One ``part.build`` job, schema 1. ``plan`` holds no ``SaveAs`` and names no template."""

    request_key: str
    plan: BuildPlan
    expect: Expect
    job: str = JOB_PART_BUILD
    schema: int = SCHEMA
    # Empty for a part; kept so the job's shape is §2.3's (gear mate senses, checked frames, the user's entities).
    senses: Dict[str, object] = field(default_factory=dict)
    frames: Dict[str, object] = field(default_factory=dict)
    locators: tuple = ()


# -- the gate ---------------------------------------------------------------


def m0_refusal(spec: GearSpec) -> Optional[str]:
    """Why ``spec`` is not a gear the M0 trial builds, as a sentence; None when it is.

    Field errors (a module that is not a number) are left to the kind's own checks in :func:`spur_trial_plan`."""
    later = "The M0 trial builds a plain spur gear only; {} comes with M1 (PLAN-MCP §5)."
    if spec.kind != KIND_SPUR:
        return later.format(f"a {spec.kind or 'blank'} gear")
    try:
        if spec.teeth_side_value() != TEETH_EXTERNAL:
            return later.format("a ring (internal teeth)")
        recipe = spec.recipe_or(findings.DEFAULT_RECIPE)
        if recipe != RECIPE_INVOLUTE:
            return later.format(f"recipe {recipe}")
        if spec.is_printed():
            return later.format("a printed gear")
        if spec.profile_shift_value() != 0.0:
            return later.format("a shifted gear")
        if spec.drive_value() != DRIVE_ROUND:
            return later.format("a bore with a flat")
        if spec.has_bands():
            return later.format("a gear toothed in bands")
    except InputError as exc:
        return str(exc)
    return None


def spur_trial_plan(spec: GearSpec) -> BuildPlan:
    """The strip's plan for ``spec`` (``gears.plan_for``), made with the default template and no path, its terminal
    ``SaveAs`` dropped. Raises :class:`JobError` for a gear outside M0 or one that does not work out."""
    refusal = m0_refusal(spec)
    if refusal is not None:
        raise JobError(refusal)
    return gear_part_plan(spec)


def gear_part_plan(spec: GearSpec) -> BuildPlan:
    """Make the validated desktop gear plan for a gate-created, unsaved part."""
    kind = kind_for(spec)
    if kind is None:
        raise JobError(f"No gear part builder supports {spec.kind!r} with the requested tooth side.")
    try:
        derived = kind.derive(spec)
        errors = [d.message for d in kind.validate(spec, derived) if d.is_error]
        if errors:
            raise JobError("The gear does not work out, so no job is made: " + " ".join(errors))
        plan = plan_for(spec, derived, "", "")
    except (GeometryError, InputError) as exc:
        raise JobError(f"The gear does not work out, so no job is made: {exc}") from exc
    return without_save(plan)


def without_save(plan: BuildPlan) -> BuildPlan:
    """``plan`` with its last op dropped when that is a ``SaveAs``, and its path cleared. Refuses a ``SaveAs`` that
    is not the last op, since the plan's own check would not have passed it."""
    ops = plan.ops
    if ops and isinstance(ops[-1], base.SaveAs):
        ops = ops[:-1]
    if any(isinstance(op, base.SaveAs) for op in ops):
        raise JobError("The plan saves before its last step, and a job never saves; that is a fault in Gear "
                       "Generator.")
    return BuildPlan(kind=plan.kind, recipe=plan.recipe, ops=ops, path="", notes=plan.notes)


def plan_refusals(plan: BuildPlan) -> List[str]:
    """Every reason ``plan`` cannot be an M0 ``part.build`` job's plan, as sentences; empty when it can."""
    problems = []
    if plan.kind != M0_PLAN_KIND:
        problems.append(f"The M0 trial builds a plain spur gear only; the plan is for a {plan.kind or 'blank'} gear.")
    if plan.path:
        problems.append("A job's plan names no path: the build never saves.")
    if plan.notes:
        problems.append("A spur plan has no notes, and this one has.")
    if not plan.ops or not isinstance(plan.ops[0], base.NewPart):
        problems.append("A part job's plan starts with NewPart.")
    for index, op in enumerate(plan.ops):
        if isinstance(op, base.SaveAs):
            problems.append(f"Step {index} is a SaveAs, and a job never saves.")
        elif not isinstance(op, M0_OPS):
            problems.append(f"Step {index} is a {type(op).__name__}, which the M0 trial does not build.")
        elif isinstance(op, base.NewPart) and op.template:
            problems.append(f"The part template {op.template!r} is refused: a job's part is made by SW-Agent from "
                            "SolidWorks' default template.")
        if index and isinstance(op, base.NewPart):
            problems.append(f"Step {index} is a second NewPart.")
    problems.extend(plan.check())
    return problems


def expectations(plan: BuildPlan) -> Expect:
    """Each global's value in a degree and in a radian document (``BuildPlan.values``). Raises :class:`JobError` when
    the maths cannot be worked out or a value is not finite."""
    values = {}
    for trig in TRIG_MODES:
        try:
            values[trig] = plan.values(trig)
        except EquationError as exc:
            raise JobError(f"The globals cannot be worked out in {trig}: {exc}") from exc
        for name, value in values[trig].items():
            if not math.isfinite(value):
                raise JobError(f"\"{name}\" works out to {value!r} in {trig}, which no document can hold.")
    return Expect(degrees=dict(values[DEGREES]), radians=dict(values[RADIANS]))


def check_request_key(request_key: object) -> str:
    if not isinstance(request_key, str) or not REQUEST_KEY.fullmatch(request_key):
        raise JobError(f"A requestKey is 1 to 128 ASCII letters, digits, '-', '_' and '.'; {request_key!r} is not.")
    return request_key


def job_for_plan(plan: BuildPlan, request_key: str) -> Job:
    """The ``part.build`` job for an M0 plan, its terminal ``SaveAs`` dropped. Raises :class:`JobError`, naming every
    problem, for a plan M0 does not build."""
    check_request_key(request_key)
    plan = without_save(plan)
    problems = plan_refusals(plan)
    if problems:
        raise JobError("No job is made: " + " ".join(dict.fromkeys(problems)))
    return Job(request_key=request_key, plan=plan, expect=expectations(plan))


def job_for_spec(spec: GearSpec, request_key: str) -> Job:
    """The ``part.build`` job for one plain spur gear. Raises :class:`JobError` before anything is sent when the gear
    is outside M0, does not work out, or the key is not one."""
    check_request_key(request_key)
    return job_for_plan(spur_trial_plan(spec), request_key)
