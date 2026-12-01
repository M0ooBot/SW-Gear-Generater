r"""M1 guard 1 (PLAN-MCP §2.7): the C# library's ``part.build`` call log against the Python reference's build phase,
call by call and exactly, from the private SW-Agent service records. Offline: no SolidWorks, no COM, no service. It
reads only the files named on its command line and writes one new file.

    python probe/csharp/m1_calllog.py \
        --differences probe/results/csharp/m1/call-differences-34.json \
        --case spur_involute BUILD_DIR PYTHON_REFERENCE [--case NAME BUILD_DIR PYTHON_REFERENCE ...] \
        --out NEW.json

BUILD_DIR and PYTHON_REFERENCE are what ``m1_progress.py`` takes: the coordinator's run folder (``job.json``,
``full.json``) and a ``gear-generator/m0-evidence`` file from ``reference.py`` for the same spec. A case is diffed only
when the job's ops hash (``m1_progress.job_plan_digest``) to the reference's ``plan.sha256`` and both ran on the
revision the differences file is for; otherwise nothing is written.

Canonical M1 records (a report of its own, ``gear-generator/m1-evidence-call-log-comparison``; never mixed with
``--case``, whose M0-shaped report is unchanged):

    python probe/csharp/m1_calllog.py --differences probe/results/csharp/m1/call-differences-34.json \
        --evidence helical PYTHON_EVIDENCE CSHARP_EVIDENCE [--wire helical WIRE] \
        --receipt helical PYTHON_EVIDENCE JOB RECEIPT \
        --out NEW.json

* ``--evidence``: two ``gear-generator/m1-part-evidence`` files as parts_qualification wrote them, the
  ``python-reference`` side (provenance ``m1-reference`` only: an import of M0's evidence is M0's record) and the
  ``csharp-library`` side, of the case's fixture, the same fixture job, plan and revision as the differences file.
  The C# log is the evidence's ``callLog.phases.build``. ``--wire`` names that build's wire (its receipt, or
  SW-Agent's own results file for the job): its entries must be the evidence's call for call, and a -0.0 the wire
  carries where the evidence's plain reading wrote 0 is kept. Anything else that differs refuses the case.
* ``--receipt``: a production ``part.build`` as it came back, the submitted job (its ops hash to the reference's plan)
  and its receipt or SW-Agent results file (the result for that job's request key), read as the wire wrote it.
* Each case records its sources as they are (file name, sha256, schema, side, bare ``-0`` count), each side's own
  attribution (tool and commit, provenance, request key, change, extension entry, library) and ``signedZeros``: how
  many strict differences are a zero's sign, which side has it, and whether the C# wire could show one. A Python
  -0.0 against a C# 0 whose wire holds no bare ``-0`` stays unexplained, with that limit said.
* The diff is the same function for every shape: ``strict_case`` (or ``_strict_core``) takes two build logs and the
  differences file, so a coordinator can apply it to any new case.

What is diffed, and how
-----------------------
* **The true build phases.** Python: ``callLog.phases.build``, held to run from ``begin_build``
  (``GetUserPreferenceToggle(10)``) to ``end_build`` (``SetUserPreferenceToggle(10, <the value read>)``), every entry
  filed ``build``. C#: the result's ``callLog`` (the worker keeps the read-back in ``readLog``, never diffed here), held
  to open with the gate's ``ctx.Document`` and to hold ``Kit.Batch end``. Python's ``readback``/``edit`` phases and the
  C# ``readLog`` are counted only.
* **Phases detected from content, the same way on both sides.** The worker's own step labels are not used: the
  library that ran began no step for some ops (their calls carry the previous step's label). Anchors: the first
  ``GetTitle``; the one ``Add2`` of ``"Gear Generator Trig Check"`` and the first ``Delete`` after it; the build's one
  rebuild (``ForceRebuild3`` or ``EditRebuild3``, with a ``GetType`` straight before it). Phases: ``open`` (before the
  document is described), ``document``, ``trig``, ``ops``, ``rebuild``, ``verify``. A log whose anchors are missing,
  repeated or out of order is not diffed. Every aligned pair must lie in one phase on both sides.
* **Document identities.** Each side's identity is its first ``GetTitle`` result, held equal to the document title on
  record (Python's public reference scrubs it to ``<user document N>``; a private one holds the raw untitled name).
  Every place a title, a ``<placeholder>`` or a redacted path appears in either log is counted by member and position.
  The titles are normalised to ``<document>`` before the diff (``compare._replace_title``), as M0 does. A raw Python
  title is never written out.
* **Exact.** The diff is M0's (``compare.compare_call_logs``: Myers alignment on (op, member), arguments, index,
  by-reference outs, results, errors) with the numeric argument tolerance **0**: a number differs unless it is equal.
  The diff at M0's 1e-12 tolerance is also run, and every difference that tolerance would hide is listed.
* **Strict, over every aligned pair, narrower than M0's normalisations.** M0's comparator lets any typed variant
  compare as its value, any two ``{"object": ...}`` markers compare equal, a redacted path compare by its extension,
  two errors without an HRESULT compare equal, and numbers compare by ``==`` (so ``-0.0`` equals ``0``). This script
  runs its own pass over the same alignment and allows only what the differences file's ``normalisations`` declare:
  a typed variant only on the Python side, only at a declared (member, part, VT type, by-reference), compared by its
  value. A declaration may require an exact wrapped value and limit the fixture and operation. An object is compared
  only as the declared pair of markers (Python ``CDispatch``, C# ``com``; the C# log writes any
  other non-COM value as ``{"object": <type name>}``, which M0 would take as equal). Two floats must be the same
  bits, so a signed-zero mismatch is a difference. A Python double with an integral value against a C# integer is
  counted, not hidden: the C# log is written by System.Text.Json, which writes 25.0 as ``25``, so the record cannot
  show whether C# passed a double; that is a limit of the record, not a finding. A path in an aligned pair, a typed
  variant in the C# log, and an error on either side are differences. Whatever the strict pass finds that the exact
  diff did not is listed as unexplained, ``foundBy: "strict"``; nothing the exact diff found may be missed by it.
* **A negative zero is read as it was written.** System.Text.Json writes a double's -0.0 as a bare ``-0``, and
  Python's ``json`` reads ``-0`` as the integer 0, which has no sign: a C# -0.0 would then compare equal to a Python
  0.0. No integer is negative zero, so every file here is read with ``-0`` as the double -0.0 (``loads``); ``-0.0``
  and ``-0e0`` are doubles already, and every other integer stays an integer. This cannot restore a sign lost before
  the file was written: the C# worker turns the ``-0`` it serialised into a ``long`` 0 before ``ctx.SetResult``
  (``Entries.Plain(JsonElement)``), and a ``full.json`` that Python re-wrote after a plain parse holds ``0``.
* **Rules hold call fields.** A rule's half (or a one-sided rule) that gives ``result`` holds its entry's result as the
  same JSON value; one that gives none holds that the entry has no result. One-sided and renamed rules also hold
  declared arguments, by-reference outputs and index.
* **Scoped rules.** The differences file is ``gear-generator/m1-call-differences`` (parts_qualification's schema: M0's
  rules, each optionally limited by ``fixtures``), with two additions this script requires and holds to: the file's
  ``solidworksRevision``, and each rule's ``phases`` ({"python": phase, "csharp": phase}, one for each side the rule
  names). Every entry a rule explains must lie in its phase, and every rule must find exactly its ``count``.
* **Named faults are not explanations.** The file's ``namedFaults`` name a difference that is a real gap (an exact
  member, position, phase on both sides and pair of values). A difference a fault names is reported with the fault's
  id, and the case still fails.
* **A fault fixed in source does not clear a record.** A fault may carry ``status`` ``"open"`` (the default) or
  ``"fixed-in-source"`` with a ``fix`` sentence (what changed, where, and that it has not run on SolidWorks). A
  record that still shows a fixed fault was made by a library from before the fix: the case still fails, and the report
  says so in the case's ``notes`` and ``faultStatus``. Only a new live build, diffed here, can show the fix.

Exit codes: 0 written, every case explained; 1 written, some case not explained; 2 a wrong command line, a refused
case, an invalid differences file or a privacy failure (nothing written). Deterministic (no clock); a new file only.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
REPORT_SCHEMA = "gear-generator/m1-call-log-comparison"
DIFFERENCES_SCHEMA = "gear-generator/m1-call-differences"
CANONICAL_REPORT_SCHEMA = "gear-generator/m1-evidence-call-log-comparison"
EVIDENCE_SCHEMA = "gear-generator/m1-part-evidence"
PYTHON_SIDE, CSHARP_SIDE = "python-reference", "csharp-library"
M1_REFERENCE = "m1-reference"
SCHEMA_VERSION = 1
EXACT = 0.0
PHASES = ("open", "document", "trig", "ops", "rebuild", "verify")
TRIG_CHECK = '"Gear Generator Trig Check"='
REBUILDS = ("ForceRebuild3", "EditRebuild3")
INPUT_DIM_VAL_ON_CREATE = 10
FIXTURE_NAME = re.compile(r"[a-z0-9][a-z0-9_]{0,63}")
USER_DOCUMENT = re.compile(r"<user document \d+>")
PLACEHOLDER = re.compile(r"<[^<>]{1,80}>")
PYTHON_IDENTITY = "<python document>"
FAULT_STATUSES = ("open", "fixed-in-source")
PART_NAME = re.compile(r"\d+|result|out:\d+")
VT_NAME = re.compile(r"VT_[A-Z0-9_]+")


def _load(name: str, file: str) -> Any:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


compare = _load("m0_compare", "compare.py")          # M0's diff, aligner and normalisation; not changed here
progress = _load("m1_progress", "m1_progress.py")    # plan digest, privacy filter, the JSON layout; not changed here


class Refused(ValueError):
    pass


# -- the differences file -------------------------------------------------------------------------------------------


def _sides(rule: Dict[str, Any]) -> Tuple[str, ...]:
    kind = rule.get("kind")
    return ("python",) if kind == "python-only" else ("csharp",) if kind == "csharp-only" else ("python", "csharp")


def differences_problems(data: Any) -> List[str]:
    """Problems with an M1 differences file: M0's rule format (``compare.differences_problems``), parts_qualification's
    ``fixtures`` scope, and this script's own requirements (a revision, a phase for every side a rule names, named
    faults that are exact)."""
    if not isinstance(data, dict) or data.get("schema") != DIFFERENCES_SCHEMA \
            or data.get("schemaVersion") != SCHEMA_VERSION or not isinstance(data.get("rules"), list):
        return [f"the differences file is not {DIFFERENCES_SCHEMA} version {SCHEMA_VERSION} with a rules list"]
    out = compare.differences_problems(dict(data, schema=compare.DIFFERENCES_SCHEMA,
                                            schemaVersion=compare.SCHEMA_VERSION))
    if not (isinstance(data.get("solidworksRevision"), str) and data["solidworksRevision"]):
        out.append("solidworksRevision is missing")
    for i, rule in enumerate(data["rules"]):
        if not isinstance(rule, dict):
            continue
        if "fixtures" in rule and not (isinstance(rule["fixtures"], list) and rule["fixtures"] and all(
                isinstance(n, str) and FIXTURE_NAME.fullmatch(n) for n in rule["fixtures"])):
            out.append(f"rules[{i}].fixtures is not a list of fixture names")
        phases = rule.get("phases")
        if not isinstance(phases, dict) or set(phases) != set(_sides(rule)) \
                or not all(p in PHASES for p in phases.values()):
            out.append(f"rules[{i}].phases must name one of {PHASES} for each of {_sides(rule)}")
    out += _normalisation_problems(data.get("normalisations"))
    seen = {r.get("id") for r in data["rules"] if isinstance(r, dict)}
    faults = data.get("namedFaults", [])
    if not isinstance(faults, list):
        return out + ["namedFaults is not a list"]
    for i, fault in enumerate(faults):
        at = f"namedFaults[{i}]"
        if not isinstance(fault, dict) or not isinstance(fault.get("id"), str) or not fault["id"] \
                or fault["id"] in seen:
            out.append(f"{at}.id is missing or used twice")
            continue
        seen.add(fault["id"])
        if not (isinstance(fault.get("fixtures"), list) and fault["fixtures"]
                and all(isinstance(n, str) and FIXTURE_NAME.fullmatch(n) for n in fault["fixtures"])):
            out.append(f"{at}.fixtures is not a list of fixture names (a fault is never unscoped)")
        for key in ("gap", "evidence"):
            if not isinstance(fault.get(key), str) or len(fault[key].strip()) < 10:
                out.append(f"{at}.{key} is missing")
        matches = fault.get("matches")
        if not (isinstance(matches, list) and matches and all(
                isinstance(m, dict) and isinstance(m.get("member"), str) and isinstance(m.get("part"), str)
                and "python" in m and "csharp" in m and m.get("phase") in PHASES for m in matches)):
            out.append(f"{at}.matches is not a list of {{member, part, phase, python, csharp}}")
        status = fault.get("status", "open")
        if status not in FAULT_STATUSES:
            out.append(f"{at}.status is not one of {FAULT_STATUSES}")
        elif status == "fixed-in-source" and not (isinstance(fault.get("fix"), str) and len(fault["fix"].strip()) >= 10):
            out.append(f"{at}.fix is missing (a fault fixed in source says what changed and where)")
    return out


def _normalisation_problems(norm: Any) -> List[str]:
    """The strict pass's allowances: one pair of object markers and a list of typed variants, each with its reason."""
    if not isinstance(norm, dict):
        return ["normalisations is missing (the strict pass allows only what it declares)"]
    out = []
    objects = norm.get("objects")
    if not (isinstance(objects, dict) and all(isinstance(objects.get(k), str) and objects[k]
                                              for k in ("python", "csharp"))):
        out.append("normalisations.objects is not {python, csharp} markers")
    variants = norm.get("variants")
    if not isinstance(variants, list):
        return out + ["normalisations.variants is not a list"]
    keys = set()
    for i, v in enumerate(variants):
        at = f"normalisations.variants[{i}]"
        if not (isinstance(v, dict) and isinstance(v.get("member"), str) and v["member"]
                and isinstance(v.get("part"), str) and PART_NAME.fullmatch(v["part"])
                and isinstance(v.get("variant"), str) and VT_NAME.fullmatch(v["variant"])
                and isinstance(v.get("byref"), bool)):
            out.append(f"{at} is not {{member, part, variant, byref}}")
            continue
        if "fixture" in v and not (isinstance(v["fixture"], str) and FIXTURE_NAME.fullmatch(v["fixture"])):
            out.append(f"{at}.fixture is not a fixture name")
        if "fixtures" in v and ("fixture" in v or not (
                isinstance(v["fixtures"], list) and v["fixtures"]
                and all(isinstance(n, str) and FIXTURE_NAME.fullmatch(n) for n in v["fixtures"]))):
            out.append(f"{at}.fixtures must list fixture names and cannot be used with fixture")
        if "op" in v and v["op"] != "invoke":
            out.append(f"{at}.op must be invoke")
        key = (v["member"], v["part"], v["variant"], v["byref"])
        if key in keys:
            out.append(f"{at} is declared twice")
        keys.add(key)
    for i, holder in enumerate([objects] + list(variants)):
        if isinstance(holder, dict) and not all(isinstance(holder.get(k), str) and len(holder[k].strip()) >= 10
                                                for k in ("reason", "evidence")):
            out.append(f"normalisations{'.objects' if i == 0 else f'.variants[{i - 1}]'} has no reason or evidence")
    return out


def rules_for(differences: Dict[str, Any], fixture: str) -> List[Dict[str, Any]]:
    """parts_qualification's scoping: a rule with no ``fixtures`` holds for every fixture."""
    return [r for r in differences["rules"] if "fixtures" not in r or fixture in r["fixtures"]]


# -- phases and identities ------------------------------------------------------------------------------------------


def detect_phases(entries: Sequence[Dict[str, Any]]) -> Tuple[Optional[List[str]], Dict[str, Any], List[str]]:
    """Each entry's phase, the anchors' seqs, and why the phases could not be detected (empty when they were)."""
    def where(test: Any) -> List[int]:
        return [i for i, e in enumerate(entries) if test(e)]

    titles = where(lambda e: e.get("op") == "invoke" and e.get("member") == "GetTitle")
    trigs = where(lambda e: e.get("op") == "invoke" and e.get("member") == "Add2" and len(e.get("args") or []) > 1
                  and isinstance(e["args"][1], str) and e["args"][1].startswith(TRIG_CHECK))
    rebuilds = where(lambda e: e.get("op") == "invoke" and e.get("member") in REBUILDS)
    why = []
    if not titles:
        why.append("no GetTitle: the document is never described")
    if len(trigs) != 1:
        why.append(f"{len(trigs)} trig-check Add2 calls, not one")
    if len(rebuilds) != 1:
        why.append(f"{len(rebuilds)} rebuild calls ({'/'.join(REBUILDS)}), not one")
    if why:
        return None, {}, why
    title, trig, rebuild = titles[0], trigs[0], rebuilds[0]
    deletes = [i for i in range(trig + 1, len(entries)) if entries[i].get("member") == "Delete"]
    if not deletes:
        return None, {}, ["no Delete after the trig check"]
    delete = deletes[0]
    start = rebuild - 1 if rebuild > 0 and entries[rebuild - 1].get("member") == "GetType" else rebuild
    if not title < trig < delete < start:
        return None, {}, ["the anchors are out of order (GetTitle, trig Add2, its Delete, the rebuild)"]
    phases = []
    for i in range(len(entries)):
        phases.append("open" if i < title else "document" if i < trig else "trig" if i <= delete else
                      "ops" if i < start else "rebuild" if i <= rebuild else "verify")
    anchors = {"getTitle": entries[title]["seq"], "trigAdd2": entries[trig]["seq"],
               "trigDelete": entries[delete]["seq"], "rebuild": entries[rebuild]["seq"],
               "rebuildMember": entries[rebuild]["member"]}
    return phases, anchors, []


def _leaves(value: Any, where: str) -> List[Tuple[str, Any]]:
    """Every string in ``value``, and every redacted path (``{"path": ..., "ext": ...}``) as one leaf, with where."""
    if isinstance(value, str):
        return [(where, value)]
    if isinstance(value, dict) and "path" in value:
        return [(where, value)]
    if isinstance(value, list):
        return [x for i, v in enumerate(value) for x in _leaves(v, f"{where}[{i}]")]
    if isinstance(value, dict):
        return [x for k, v in value.items() for x in _leaves(v, f"{where}.{k}")]
    return []


def identity_scan(entries: Sequence[Dict[str, Any]], title: str) -> Dict[str, Any]:
    """Where the side's own title, any other <placeholder> and any redacted path appear, counted by op, member and
    position (``args[0]``, ``result`` …). Values are never kept, only where they were."""
    word = re.compile(r"(?<![A-Za-z0-9])" + re.escape(title) + r"(?![A-Za-z0-9])") if title else None
    titles: Dict[str, int] = {}
    marks: Dict[str, int] = {}
    for e in entries:
        for part in ("args", "result", "out", "error"):
            for where, value in _leaves(e.get(part), part) if part in e else []:
                key = f"{e['op']} {e['member']} {where}"
                if isinstance(value, dict):
                    mark = f"{key} = redacted path ({value.get('ext')})"
                    marks[mark] = marks.get(mark, 0) + 1
                    continue
                if word is not None and word.search(value):
                    titles[key] = titles.get(key, 0) + 1
                for found in PLACEHOLDER.findall(value):
                    if found != title:
                        marks[f"{key} = {found}"] = marks.get(f"{key} = {found}", 0) + 1
    return {"title": dict(sorted(titles.items())), "placeholders": dict(sorted(marks.items()))}


def _identity(entries: Sequence[Dict[str, Any]], recorded: str, side: str) -> Tuple[str, Dict[str, Any], List[str]]:
    got = next((e.get("result") for e in entries if e.get("op") == "invoke" and e.get("member") == "GetTitle"), None)
    problems = []
    if not isinstance(got, str) or not got:
        problems.append(f"{side}: the first GetTitle returned no title")
        got = ""
    elif got != recorded:
        problems.append(f"{side}: the log's GetTitle is not the document title on record")
    scan = identity_scan(entries, got)
    stray = {k: n for k, n in scan["title"].items() if k != "invoke GetTitle result"}
    if stray:
        problems.append(f"{side}: the document's title appears outside GetTitle's result: {sorted(stray)}")
    if scan["title"].get("invoke GetTitle result", 0) != 1:
        problems.append(f"{side}: the title is not read exactly once by GetTitle")
    return got, scan, problems


# -- one case -------------------------------------------------------------------------------------------------------


def _wire_int(token: str) -> Any:
    """A JSON integer token. ``-0`` can only be a double's negative zero as System.Text.Json writes it, so it is -0.0;
    ``json``'s own reading (``int("-0")``) would drop the sign."""
    return -0.0 if token == "-0" else int(token)


def loads(text: str) -> Any:
    """JSON text read with its negative zeros kept (``_wire_int``); otherwise exactly ``json.loads``."""
    return json.loads(text, parse_int=_wire_int)


def _read(path: str) -> Any:
    with open(path, encoding="utf-8") as handle:
        return loads(handle.read())


def _ulps(a: Any, b: Any) -> Optional[int]:
    if isinstance(a, bool) or isinstance(b, bool) or not all(isinstance(v, (int, float)) for v in (a, b)):
        return None
    a, b = float(a), float(b)
    if not (math.isfinite(a) and math.isfinite(b)) or (a < 0) != (b < 0):
        return None
    steps, x = 0, min(a, b)
    while x < max(a, b) and steps < 64:
        x, steps = math.nextafter(x, math.inf), steps + 1
    return steps if x == max(a, b) else None


def _part(entry: Dict[str, Any], part: str) -> Any:
    if part == "result":
        return entry.get("result")
    if part == "index":
        return entry.get("index")
    if part == "error":
        return entry.get("error")
    if part.startswith("out:"):
        return (entry.get("out") or {}).get(part[4:])
    args = entry.get("args") or []
    return args[int(part)] if part.isdigit() and int(part) < len(args) else None


def _brief(entry: Dict[str, Any], phase: Optional[str]) -> Dict[str, Any]:
    return {"seq": entry["seq"], "op": entry["op"], "member": entry["member"], "phase": phase}


def _python_reference_problems(log: Dict[str, Any], build: List[Dict[str, Any]]) -> List[str]:
    out = []
    if log.get("complete") is not True or log.get("problems") or log.get("untracedReached"):
        out.append("the Python call log is incomplete or reached untraced members")
    if any(e.get("phase") != "build" for e in build):
        out.append("an entry of the Python build phase is filed under another phase")
    first, last = (build[0], build[-1]) if build else ({}, {})
    if not (first.get("member") == "GetUserPreferenceToggle" and first.get("args") == [INPUT_DIM_VAL_ON_CREATE]):
        out.append("the Python build phase does not open with begin_build's GetUserPreferenceToggle(10)")
    if not (last.get("member") == "SetUserPreferenceToggle"
            and last.get("args") == [INPUT_DIM_VAL_ON_CREATE, first.get("result")]):
        out.append("the Python build phase does not close with end_build's SetUserPreferenceToggle(10, value read)")
    return out


def _csharp_problems(log: Dict[str, Any], build: List[Dict[str, Any]]) -> List[str]:
    out = []
    if log.get("complete") is not True or log.get("problems") or log.get("untracedReached"):
        out.append("the C# call log is incomplete or reached untraced members")
    if not build or build[0].get("op") != "kit" or build[0].get("member") != "ctx.Document":
        out.append("the C# build log does not open with the gate's ctx.Document")
    if not any(e.get("op") == "kit" and e.get("member") == "Kit.Batch end" for e in build):
        out.append("the C# build log never closes SW-Agent's batch")
    return out


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _negative(x: float) -> bool:
    return math.copysign(1.0, x) < 0


class _Strict:
    """The strict pass: one aligned pair at a time, the differences file's normalisations and nothing else."""

    def __init__(self, normalisations: Dict[str, Any], fixture: str) -> None:
        self.variants = {(v["member"], v["part"], v["variant"], v["byref"]): v
                         for v in normalisations["variants"] if fixture in v.get("fixtures", [v.get("fixture", fixture)])}
        self.objects = (normalisations["objects"]["python"], normalisations["objects"]["csharp"])
        self.used: Dict[str, int] = {}
        self.object_pairs = 0
        self.integral_doubles = 0

    def allows_variant(self, value: Any, op: str, member: str, part: str) -> bool:
        if not (isinstance(value, dict) and value.keys() == {"variant", "byref", "value"}
                and isinstance(value["variant"], str) and isinstance(value["byref"], bool)):
            return False
        spec = self.variants.get((member, part, value["variant"], value["byref"]))
        return spec is not None and spec.get("op", op) == op and (
            "value" not in spec or _same_json(spec["value"], value["value"]))

    def _leaves(self, a: Any, b: Any, member: str, part: str, at: str, out: List[Tuple[str, Any, Any, str]],
                op: str = "") -> None:
        if isinstance(a, dict) and "variant" in a:
            if op and self.allows_variant(a, op, member, part):
                name = f"{member} {part} {a['variant']}{' byref' if a['byref'] else ''}"
                self.used[name] = self.used.get(name, 0) + 1
                self._leaves(a["value"], b, member, part, at, out)
            else:
                out.append((at, a, b, "a typed variant not declared at this member and part"))
            return
        if isinstance(b, dict) and "variant" in b:
            out.append((at, a, b, "a typed variant in the C# log"))
            return
        if (isinstance(a, dict) and "object" in a) or (isinstance(b, dict) and "object" in b):
            if a == {"object": self.objects[0]} and b == {"object": self.objects[1]}:
                self.object_pairs += 1
            else:
                out.append((at, a, b, "object markers other than the declared pair"))
            return
        if isinstance(a, bool) or isinstance(b, bool):
            if not (isinstance(a, bool) and isinstance(b, bool) and a == b):
                out.append((at, a, b, "not equal"))
            return
        if _number(a) and _number(b):
            if isinstance(a, float) and isinstance(b, float):
                if not (a == b and _negative(a) == _negative(b)):
                    out.append((at, a, b, "signed zero" if a == b else "not equal"))
            elif isinstance(a, float):
                if a == b and not (a == 0 and _negative(a)):
                    self.integral_doubles += 1
                else:
                    out.append((at, a, b, "signed zero" if a == b else "not equal"))
            elif isinstance(b, float) or a != b:
                out.append((at, a, b, "an integer against a double" if isinstance(b, float) else "not equal"))
            return
        if isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                out.append((at, len(a), len(b), "lists of different lengths (lengths shown)"))
                return
            for i, (x, y) in enumerate(zip(a, b)):
                self._leaves(x, y, member, part, f"{at}[{i}]", out)
            return
        if isinstance(a, dict) and isinstance(b, dict):
            if "path" in a or "path" in b:
                out.append((at, a, b, "a path in an aligned pair (M1 does not compare paths by extension)"))
            elif a.keys() != b.keys():
                out.append((at, sorted(a), sorted(b), "objects with different keys (keys shown)"))
            else:
                for k in a:
                    self._leaves(a[k], b[k], member, part, f"{at}.{k}", out)
            return
        if type(a) is not type(b) or a != b:
            out.append((at, a, b, "not equal"))

    def pair(self, a: Dict[str, Any], b: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Every place two aligned (title-normalised) entries are not the same, after the declared normalisations."""
        found: List[Tuple[str, str, Any, Any, str]] = []

        def part(name: str, x: Any, y: Any) -> None:
            out: List[Tuple[str, Any, Any, str]] = []
            self._leaves(x, y, a["member"], name, "", out, a["op"])
            found.extend((name,) + row for row in out)

        args_a, args_b = a.get("args") or [], b.get("args") or []
        if len(args_a) != len(args_b):
            found.append(("args", "", len(args_a), len(args_b), "different numbers of arguments (counts shown)"))
        for i, (x, y) in enumerate(zip(args_a, args_b)):
            part(str(i), x, y)
        if a.get("index") != b.get("index") or type(a.get("index")) is not type(b.get("index")):
            found.append(("index", "", a.get("index"), b.get("index"), "not equal"))
        outs_a, outs_b = a.get("out") or {}, b.get("out") or {}
        for key in sorted(set(outs_a) | set(outs_b)):
            if key in outs_a and key in outs_b:
                part(f"out:{key}", outs_a[key], outs_b[key])
            else:
                found.append((f"out:{key}", "", key in outs_a, key in outs_b, "an out on one side only (presence shown)"))
        if ("result" in a) != ("result" in b):
            found.append(("result", "", "result" in a, "result" in b, "a result on one side only (presence shown)"))
        elif "result" in a:
            part("result", a["result"], b["result"])
        if a.get("error") is not None or b.get("error") is not None:
            found.append(("error", "", a.get("error") is not None, b.get("error") is not None,
                          "an error (M1 diffs error-free builds; presence shown)"))
        return [{"part": p, "at": at, "python": x, "csharp": y, "why": why} for p, at, x, y, why in found]


def _same_json(a: Any, b: Any) -> bool:
    """The same JSON value, type for type (True is not 1, 0.0 is not 0) and sign for sign."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _rule_fields(spec: Dict[str, Any], entry: Dict[str, Any], side: str, strict: _Strict
                 ) -> List[str]:
    fields = []
    if ("index" in spec) != ("index" in entry) or not _same_json(spec.get("index"), entry.get("index")):
        fields.append("index")
    if not _same_json(spec.get("out", {}), entry.get("out", {})):
        fields.append("out")
    if "args" not in spec:
        return fields
    args = list(entry.get("args") or [])
    if side == "python":
        for i, value in enumerate(args):
            if (strict.allows_variant(value, entry["op"], entry["member"], str(i))
                    and i < len(spec["args"]) and not _same_json(spec["args"][i], value)):
                args[i] = value["value"]
    if not _same_json(spec["args"], args):
        fields.append("args")
    return fields


def _python_identity(title: str) -> Dict[str, str]:
    """How the Python side's document is named in a report: a scrubbed placeholder as it is, a raw name withheld."""
    scrubbed = bool(USER_DOCUMENT.fullmatch(title))
    return {"identity": title if scrubbed else PYTHON_IDENTITY,
            "identityInSource": "scrubbed placeholder" if scrubbed else "raw untitled name (withheld here)"}


def _withhold(name: str, case: Dict[str, Any], py_title: str, cs_title: str) -> Dict[str, Any]:
    """A raw Python title is private: it must be written nowhere. Nothing writes it; this holds that."""
    if py_title and not USER_DOCUMENT.fullmatch(py_title) and py_title != cs_title and re.search(
            r"(?<![A-Za-z0-9])" + re.escape(py_title) + r"(?![A-Za-z0-9])", json.dumps(case, ensure_ascii=False)):
        raise Refused(f"{name}: the report would publish the Python reference's raw document title")
    return case


def _side(side: Any, what: str) -> Dict[str, Any]:
    if not (isinstance(side, dict) and isinstance(side.get("entries"), list)
            and all(isinstance(e, dict) for e in side["entries"]) and isinstance(side.get("log"), dict)
            and isinstance(side.get("title"), str)):
        raise Refused(f"the {what} side is not {{entries: [entry, ...], log: {{...}}, title: text}}")
    return side


def _strict_core(name: str, python: Dict[str, Any], csharp: Dict[str, Any], differences: Dict[str, Any]
                 ) -> Tuple[Dict[str, Any], str, str]:
    """Guard 1 over one case's two build logs, whatever records they came from: the per-case part of the report (from
    ``verdict`` to ``problems``) and the two sides' titles (the Python one possibly raw: the caller withholds it).

    ``python`` and ``csharp`` are ``{"entries": the build phase's entries, "log": the call log's own record (its
    complete, problems and untracedReached), "title": the document title on record}``."""
    if not FIXTURE_NAME.fullmatch(name):
        raise Refused(f"{name!r} is not a fixture name")
    py, cs = _side(python, "Python")["entries"], _side(csharp, "C#")["entries"]
    problems = _python_reference_problems(python["log"], py) + _csharp_problems(csharp["log"], cs)
    errors = (sum(1 for e in py if e.get("error") is not None), sum(1 for e in cs if e.get("error") is not None))
    if any(errors):
        problems.append(f"M1 diffs error-free builds: {errors[0]} Python and {errors[1]} C# entries carry an error")
    py_title, py_scan, p1 = _identity(py, python["title"], "python")
    cs_title, cs_scan, p2 = _identity(cs, csharp["title"], "csharp")
    problems += p1 + p2
    py_phases, py_anchors, why_py = detect_phases(py)
    cs_phases, cs_anchors, why_cs = detect_phases(cs)
    problems += [f"python phases: {w}" for w in why_py] + [f"csharp phases: {w}" for w in why_cs]

    rules = rules_for(differences, name)
    exact = compare.compare_call_logs(py, cs, rules, py_title, cs_title, EXACT)
    loose = compare.compare_call_logs(py, cs, rules, py_title, cs_title, compare.ARGUMENT_TOLERANCE)
    by_py = {e["seq"]: i for i, e in enumerate(py)}
    by_cs = {e["seq"]: i for i, e in enumerate(cs)}

    def phase_py(seq: int) -> Optional[str]:
        return py_phases[by_py[seq]] if py_phases else None

    def phase_cs(seq: int) -> Optional[str]:
        return cs_phases[by_cs[seq]] if cs_phases else None

    pairs = compare.align([(e["op"], e["member"]) for e in py], [(e["op"], e["member"]) for e in cs])
    if pairs is None:
        pairs = []
        if "notAligned" not in exact:
            problems.append("the strict pass could not align the logs")
    if "notAligned" in exact:
        problems.append(exact["notAligned"])
    if len(pairs) != exact["aligned"]:
        problems.append("the strict pass's alignment is not the exact diff's")
    phase_counts = None
    cross: List[Dict[str, Any]] = []
    if py_phases and cs_phases:
        aligned_in = {p: 0 for p in PHASES}
        for i, j in pairs:
            if py_phases[i] != cs_phases[j]:
                cross.append({"python": _brief(py[i], py_phases[i]), "csharp": _brief(cs[j], cs_phases[j])})
            else:
                aligned_in[py_phases[i]] += 1
        phase_counts = {p: {"python": py_phases.count(p), "csharp": cs_phases.count(p), "aligned": aligned_in[p]}
                        for p in PHASES}
        if cross:
            problems.append(f"{len(cross)} aligned pairs lie in different phases on the two sides")

    rule_by_id = {r["id"]: r for r in rules}
    py_raw = {e["seq"]: e for e in py}
    cs_raw = {e["seq"]: e for e in cs}
    strict = _Strict(differences["normalisations"], name)
    explained, out_of_scope, wrong_results = [], [], []
    wrong_fields = {}
    for item in exact["explained"]:
        rule = rule_by_id[item["rule"]]
        row = {"rule": item["rule"]}
        for side, lookup in (("python", phase_py), ("csharp", phase_cs)):
            if side in item:
                entry = (py_raw if side == "python" else cs_raw)[item[side]["seq"]]
                if rule["kind"] != "arguments":
                    spec = rule[side] if rule["kind"] == "renamed" else rule
                    if ("result" in spec) != ("result" in entry) or (
                            "result" in spec and not _same_json(spec["result"], entry["result"])):
                        wrong_results.append({"rule": item["rule"], "side": side, "seq": item[side]["seq"]})
                    fields = _rule_fields(spec, entry, side, strict)
                    if fields:
                        wrong_fields.setdefault(item["rule"], []).append(
                            f"{side} seq {entry['seq']}: {', '.join(fields)}")
                phase = lookup(item[side]["seq"])
                row[side] = dict(item[side], phase=phase)
                if phase != rule["phases"][side]:
                    out_of_scope.append({"rule": item["rule"], "side": side, "seq": item[side]["seq"],
                                         "phase": phase, "scope": rule["phases"][side]})
        if "differing" in item:
            row["differing"] = item["differing"]
        explained.append(row)
    if out_of_scope:
        problems.append(f"{len(out_of_scope)} explained entries lie outside their rule's phase")
    if wrong_results:
        problems.append(f"{len(wrong_results)} explained entries' results are not their rule's: "
                        + ", ".join(f"{w['rule']} ({w['side']} seq {w['seq']})" for w in wrong_results))

    # Values shown come from the title-normalised entries, so no title (and no raw Python title) is written out.
    py_by_seq = {e["seq"]: compare._replace_title(e, py_title) for e in py}  # noqa: SLF001
    cs_by_seq = {e["seq"]: compare._replace_title(e, cs_title) for e in cs}  # noqa: SLF001
    faults = [f for f in differences.get("namedFaults", []) if name in f["fixtures"]]
    strict_rows = {}
    for i, j in pairs:
        found = strict.pair(py_by_seq[py[i]["seq"]], cs_by_seq[cs[j]["seq"]])
        if found:
            strict_rows[(py[i]["seq"], cs[j]["seq"])] = found
    explained_pairs = {(x["python"]["seq"], x["csharp"]["seq"]) for x in exact["explained"]
                       if "python" in x and "csharp" in x}
    for item in exact["explained"]:
        rule = rule_by_id[item["rule"]]
        if rule["kind"] != "arguments":
            continue
        ps, cq = item["python"]["seq"], item["csharp"]["seq"]
        allowed = set(map(str, rule.get("argIndexes", item["differing"])))
        outside = sorted({d["part"] for d in strict_rows.get((ps, cq), [])} - allowed)
        if outside:
            wrong_fields.setdefault(item["rule"], []).append(
                f"python seq {ps}, csharp seq {cq}: {', '.join(outside)}")
    if wrong_fields:
        problems.append("explained entries have fields outside their rule: " + ", ".join(
            f"{rule} ({detail})" for rule, details in wrong_fields.items() for detail in details))
    exact_pairs = {(x["python"]["seq"], x["csharp"]["seq"]) for x in exact["unexplained"] if "differing" in x}
    missed = sorted(exact_pairs - set(strict_rows))
    if missed:
        problems.append(f"the strict pass missed {len(missed)} differences the exact diff found: {missed[:5]}")

    def named_by(member: str, row: Dict[str, Any]) -> None:
        for fault in faults:
            for m in fault["matches"]:
                if all(m["member"] == member and d["part"] == m["part"] and d.get("at", "") == ""
                       and m["phase"] == row["python"]["phase"] == row["csharp"]["phase"]
                       and _same_json(d["python"], m["python"]) and _same_json(d["csharp"], m["csharp"])
                       for d in row["differing"]):
                    row["namedFault"] = fault["id"]
                    named[fault["id"]] = named.get(fault["id"], 0) + 1
                    return

    unexplained, named = [], {}
    for item in exact["unexplained"]:
        row: Dict[str, Any] = {"foundBy": "exact"}
        if "python" in item:
            row["python"] = _brief(py_by_seq[item["python"]["seq"]], phase_py(item["python"]["seq"]))
        if "csharp" in item:
            row["csharp"] = _brief(cs_by_seq[item["csharp"]["seq"]], phase_cs(item["csharp"]["seq"]))
        if "differing" in item:
            a, b = py_by_seq[item["python"]["seq"]], cs_by_seq[item["csharp"]["seq"]]
            row["differing"] = [{"part": d, "python": _part(a, d), "csharp": _part(b, d),
                                 "ulps": _ulps(_part(a, d), _part(b, d))} for d in item["differing"]]
            named_by(a["member"], row)
        unexplained.append(row)
    for (ps, cq), found in sorted(strict_rows.items()):
        if (ps, cq) in exact_pairs or (ps, cq) in explained_pairs:
            continue
        row = {"foundBy": "strict", "python": _brief(py_by_seq[ps], phase_py(ps)),
               "csharp": _brief(cs_by_seq[cq], phase_cs(cq)),
               "differing": [dict(d, ulps=_ulps(d["python"], d["csharp"])) for d in found]}
        named_by(py_by_seq[ps]["member"], row)
        unexplained.append(row)
    hidden = [u for u in unexplained if u["foundBy"] == "exact" and "differing" in u
              and not any(x.get("python", {}).get("seq") == u["python"]["seq"] for x in loose["unexplained"])]

    # A fault fixed in source that this record still shows: the record predates the fix. It stays failed.
    status = {f["id"]: f.get("status", "open") for f in faults if f["id"] in named}
    notes = [f"{f['id']} is fixed in source ({f['fix']}), but this record still shows it: it was made by a library "
             f"from before the fix, so it cannot qualify {name}. Only a new live build of {name}, diffed here, can."
             for f in faults if status.get(f["id"]) == "fixed-in-source"]

    checked_rules = sorted((v["id"], v["count"]) for v in exact["rules"])
    if "notAligned" not in exact and checked_rules != sorted((r["id"], r["count"]) for r in rules):
        problems.append("the exact diff did not check the expected rules and counts")
    rules_ok = all(v["ok"] for v in exact["rules"]) and not wrong_results and not wrong_fields
    explained_ok = not unexplained and rules_ok and not problems
    core = {
        "verdict": "explained" if explained_ok else "not-explained",
        "counts": {"python": len(py), "csharp": len(cs), "aligned": exact["aligned"],
                   "explained": len(explained), "unexplained": len(unexplained)},
        "argumentTolerance": EXACT,
        "normalised": exact["normalised"],
        "strict": {"differencesFound": sum(len(v) for v in strict_rows.values()),
                   "pairsWithDifferences": len(strict_rows),
                   "onlyStrictFound": sum(1 for u in unexplained if u["foundBy"] == "strict"),
                   "variantsAsDeclared": dict(sorted(strict.used.items())),
                   "objectPairs": strict.object_pairs,
                   "integralDoublesWrittenAsIntegers": strict.integral_doubles,
                   "errors": {"python": errors[0], "csharp": errors[1]}},
        "phases": {"anchors": {"python": py_anchors, "csharp": cs_anchors}, "entries": phase_counts,
                   "crossPhasePairs": cross},
        "identities": {"python": {"titleAt": py_scan["title"], "placeholders": py_scan["placeholders"]},
                       "csharp": {"titleAt": cs_scan["title"], "placeholders": cs_scan["placeholders"]}},
        "rules": [dict(v, ok=v["ok"] and v["id"] not in wrong_fields, phases=rule_by_id[v["id"]]["phases"],
                       resultsHeld=not any(w["rule"] == v["id"] for w in wrong_results)) for v in exact["rules"]],
        "explained": explained, "outOfScope": out_of_scope,
        "unexplained": unexplained, "namedFaults": named, "faultStatus": status, "notes": notes,
        "atM0ArgumentTolerance": {"tolerance": compare.ARGUMENT_TOLERANCE,
                                  "unexplained": len(loose["unexplained"]),
                                  "numbersWithinTolerance": loose["normalised"]["numbersWithinTolerance"],
                                  "hiddenByTolerance": [{"python": u["python"]["seq"], "csharp": u["csharp"]["seq"],
                                                         "member": u["python"]["member"]} for u in hidden]},
        "problems": problems,
    }
    return core, py_title, cs_title


def strict_case(name: str, python: Dict[str, Any], csharp: Dict[str, Any], differences: Dict[str, Any]
                ) -> Dict[str, Any]:
    """Guard 1's whole per-case judgement, for any pair of build logs (the coordinator's entry point for a new case):
    ``{"fixture", "csharpTitle", "python": {"identity", "identityInSource"}, "verdict", "counts", ..., "problems"}``,
    the same strict pass, rules, faults and phases as every report here. ``python``/``csharp`` are
    ``{"entries", "log", "title"}`` (see ``_strict_core``); ``differences`` a valid differences file
    (``differences_problems``). Records are not checked against each other here: that is the caller's (the plan, the
    revision, the request), as ``compare_case`` and ``evidence_case`` do. The raw Python title is never returned."""
    core, py_title, cs_title = _strict_core(name, python, csharp, differences)
    case = {"fixture": name, "csharpTitle": cs_title, "python": _python_identity(py_title)}
    case.update(core)
    return _withhold(name, case, py_title, cs_title)


def compare_case(name: str, folder: str, reference_file: str, differences: Dict[str, Any]) -> Dict[str, Any]:
    """One M0-shaped case: a coordinator's run folder (``job.json``, ``full.json``) and an M0 Python reference
    (``gear-generator/m0-evidence``). Its report is the published one's, field for field."""
    if not FIXTURE_NAME.fullmatch(name):
        raise Refused(f"{name!r} is not a fixture name")
    job, full, ref = _read(os.path.join(folder, "job.json")), _read(os.path.join(folder, "full.json")), \
        _read(reference_file)
    if ref.get("schema") != "gear-generator/m0-evidence" or ref.get("side") != "python-reference":
        raise Refused(f"{name}: the reference is not a Python reference evidence file")
    digest = progress.job_plan_digest(job)
    if digest != ref["plan"]["sha256"] or len(job["plan"]["ops"]) != ref["plan"]["opCount"]:
        raise Refused(f"{name}: the submitted job's plan is not the reference's plan; nothing is compared")
    res = full["result"]
    if res.get("requestKey") != job.get("requestKey") or res.get("job") != "part.build":
        raise Refused(f"{name}: the build result is not the submitted job's")
    revision = res["solidworks"]["revision"]
    if revision != ref["solidworks"]["revision"] or revision != differences["solidworksRevision"]:
        raise Refused(f"{name}: the two sides and the differences file are not all for one SolidWorks revision")

    core, py_title, cs_title = _strict_core(
        name, {"entries": ref["callLog"]["phases"]["build"], "log": ref.get("callLog") or {},
               "title": ref["document"]["title"]},
        {"entries": res["callLog"]["entries"], "log": res.get("callLog") or {}, "title": res["document"]["title"]},
        differences)
    core["counts"]["otherPhasesNotDiffed"] = {
        "python": {k: len(v) for k, v in ref["callLog"]["phases"].items() if k != "build"},
        "csharpReadLog": len((res.get("readLog") or {}).get("entries") or [])}
    case = {
        "fixture": name, "solidworksRevision": revision,
        "plan": {"kind": ref["plan"]["kind"], "recipe": ref["plan"]["recipe"], "opCount": ref["plan"]["opCount"],
                 "sha256": digest},
        "csharp": {"title": cs_title, "changeId": full.get("changeId"),
                   "library": {k: res["library"].get(k) for k in ("name", "version", "form")},
                   "extensionDevelopment": (full.get("extension") or {}).get("development")},
        "python": dict(_python_identity(py_title), tool={k: ref["tool"].get(k) for k in ("name", "commit")}),
    }
    case.update(core)
    return _withhold(name, case, py_title, cs_title)


# -- canonical M1 records: true m1-part-evidence, a production build receipt, the wire ------------------------------


def read_record(path: str) -> Tuple[Any, Dict[str, Any]]:
    """A record read as ``loads`` reads it (a bare ``-0`` as the double -0.0), and what it is: its file name, sha256,
    schema, schemaVersion, side, and how many bare ``-0`` tokens its bytes hold (``bareNegativeZeros``). Only the base
    name is kept: the folders are private."""
    with open(path, "rb") as handle:
        raw = handle.read()
    seen = [0]

    def wire_int(token: str) -> Any:
        if token == "-0":
            seen[0] += 1
        return _wire_int(token)

    data = json.loads(raw.decode("utf-8"), parse_int=wire_int)
    head = data if isinstance(data, dict) else {}
    return data, {"file": os.path.basename(path), "sha256": hashlib.sha256(raw).hexdigest(),
                  "schema": head.get("schema"), "schemaVersion": head.get("schemaVersion"), "side": head.get("side"),
                  "bareNegativeZeros": seen[0]}


def _dig(data: Any, *keys: str) -> Any:
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None
    return data


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _evidence(data: Any, source: Dict[str, Any], name: str, side: str) -> Dict[str, Any]:
    """One side's ``gear-generator/m1-part-evidence``, held to its own schema and side and to the case's fixture.
    Nothing in it is changed or relabelled."""
    what = f"{name}: {source['file']}"
    if not isinstance(data, dict):
        raise Refused(f"{what} is not a JSON object")
    if data.get("schema") == "gear-generator/m0-evidence":
        raise Refused(f"{what} is M0 evidence ({data.get('side')}); an M0 record is compared with --case, never as "
                      f"canonical M1 evidence")
    if data.get("schema") != EVIDENCE_SCHEMA or data.get("schemaVersion") != SCHEMA_VERSION:
        raise Refused(f"{what} is not {EVIDENCE_SCHEMA} version {SCHEMA_VERSION} (schema {data.get('schema')!r}, "
                      f"version {data.get('schemaVersion')!r})")
    if data.get("side") != side:
        raise Refused(f"{what} is the {data.get('side')!r} side, not {side!r}")
    if _dig(data, "fixture", "name") != name:
        raise Refused(f"{what} is the evidence of fixture {_dig(data, 'fixture', 'name')!r}, not {name!r}")
    if side == PYTHON_SIDE and _dig(data, "provenance", "kind") != M1_REFERENCE:
        raise Refused(f"{what}: provenance {_dig(data, 'provenance', 'kind')!r}, not {M1_REFERENCE!r}: only a "
                      f"Python reference M1 measured is canonical (an import of M0's evidence is M0's record)")
    log = data.get("callLog")
    if not (isinstance(log, dict) and isinstance(_dig(log, "phases", "build"), list)):
        raise Refused(f"{what} holds no callLog.phases.build")
    plan = data.get("plan")
    if not (isinstance(plan, dict) and all(isinstance(plan.get(k), str) and plan[k] for k in ("kind", "recipe"))
            and type(plan.get("opCount")) is int and plan["opCount"] > 0
            and _is_sha256(plan.get("sha256"))):
        raise Refused(f"{what} has no valid plan with kind, recipe, opCount and sha256")
    if side == CSHARP_SIDE:
        build = _dig(data, "service", "build")
        key = _dig(build, "requestKey")
        if not isinstance(key, str) or not key.strip():
            raise Refused(f"{what} has no C# build requestKey")
        _build_extension(build, what)
    for key in ("planSha256", "jobSha256"):
        if not _is_sha256(_dig(data, "fixture", key)):
            raise Refused(f"{what} has no valid fixture.{key}")
    if not (isinstance(_dig(data, "solidworks", "revision"), str)
            and isinstance(_dig(data, "document", "title"), str)):
        raise Refused(f"{what} has no SolidWorks revision or document title")
    return data


def _plan_of(data: Dict[str, Any]) -> Dict[str, Any]:
    return {k: data["plan"].get(k) for k in ("kind", "recipe", "opCount", "sha256")}


def _tool(data: Dict[str, Any]) -> Dict[str, Any]:
    """The record's own tool attribution, only the keys it holds (an absent one is not written as null)."""
    tool = data.get("tool") if isinstance(data.get("tool"), dict) else {}
    out = {k: tool[k] for k in ("name", "gearGenerator", "commit") if k in tool}
    if isinstance(_dig(tool, "sources", "gitHead"), str):
        out["gitHead"] = tool["sources"]["gitHead"]
    return out


def _evidence_problems(data: Dict[str, Any], label: str) -> List[str]:
    """An evidence file not complete by its own contract cannot qualify a case, whatever its log shows."""
    if data.get("complete") is True and not data.get("problems"):
        return []
    return [f"the {label} evidence is not complete by its own contract: {list(data.get('problems') or [])[:5]}"]


def _wire_result(data: Any) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """The job result in a receipt (``{..., "outcome": {"result": ...}}``) or in SW-Agent's own results file
    (``{"ok", "summary", "result"}``), and the envelope around it."""
    if isinstance(data, dict) and isinstance(_dig(data, "outcome", "result"), dict):
        return data["outcome"]["result"], data["outcome"]
    if isinstance(data, dict) and isinstance(data.get("result"), dict):
        return data["result"], data
    raise Refused("the file holds no job result (neither outcome.result nor result)")


def _log_entries(result: Dict[str, Any], what: str) -> List[Dict[str, Any]]:
    entries = _dig(result, "callLog", "entries")
    if not (isinstance(entries, list) and all(isinstance(e, dict) for e in entries)):
        raise Refused(f"{what}: the result's callLog holds no entries (a failed job's result carries only counts)")
    return entries


def _same_but_restored(wire: Any, kept: Any, restored: List[int]) -> bool:
    """The same JSON value, except where the wire holds -0.0 and the evidence a zero: the sign the evidence's plain
    reading lost (counted in ``restored`` when the evidence had no sign)."""
    if isinstance(wire, float) and wire == 0 and _negative(wire) and _number(kept) and kept == 0:
        if not (isinstance(kept, float) and _negative(kept)):
            restored[0] += 1
        return True
    if isinstance(wire, dict) and isinstance(kept, dict):
        return wire.keys() == kept.keys() and all(_same_but_restored(wire[k], kept[k], restored) for k in wire)
    if isinstance(wire, list) and isinstance(kept, list):
        return len(wire) == len(kept) and all(_same_but_restored(x, y, restored) for x, y in zip(wire, kept))
    return _same_json(wire, kept)


def _negative_zeros(value: Any) -> int:
    if isinstance(value, float):
        return int(value == 0 and _negative(value))
    if isinstance(value, dict):
        return sum(_negative_zeros(v) for v in value.values())
    if isinstance(value, list):
        return sum(_negative_zeros(v) for v in value)
    return 0


def _wire_ok(wire: Dict[str, Any], envelope: Dict[str, Any], result: Dict[str, Any]) -> bool:
    return result.get("ok") is True and all(
        r.get("ok", True) is True and r.get("state", "done") == "done"
        and (isinstance(r.get("outcome"), dict) or r.get("outcome", "success") == "success")
        for r in (wire, envelope))


def _build_library(result: Dict[str, Any], what: str) -> Dict[str, Any]:
    library = {k: _dig(result, "library", k) for k in ("name", "version", "form")}
    if library["name"] != "gear-generator" or library["form"] != "library" or not (
            isinstance(library["version"], str) and library["version"]):
        raise Refused(f"{what} is not attributed to the gear-generator library")
    if "entry" in result and result["entry"] != "part.build":
        raise Refused(f"{what} is not attributed to the part.build library entry")
    return library


def _build_extension(record: Dict[str, Any], what: str) -> Optional[Dict[str, Any]]:
    if "extension" not in record:
        return None
    extension = record["extension"]
    if not (isinstance(extension, dict) and all(isinstance(extension.get(k), str) and extension[k].strip()
                                               for k in ("id", "entry", "version"))):
        raise Refused(f"{what} has invalid extension attribution (expected id, entry and version)")
    return extension


def _match_library_version(library: Dict[str, Any], what: str, *extensions: Optional[Dict[str, Any]]) -> None:
    if any(ext is not None and ext["version"] != library["version"] for ext in extensions):
        raise Refused(f"{what} has a library version that disagrees with its extension attribution")


def _wire_binding(what: str, wire: Dict[str, Any], envelope: Dict[str, Any], expected: Dict[str, Any]) -> None:
    for field in ("requestKey", "changeId", "id", "jobHash", "route", "stage", "operation", "revision"):
        values = [r[field] for r in (wire, envelope, expected) if field in r]
        if any(not _same_json(v, values[0]) for v in values[1:]):
            raise Refused(f"{what} has conflicting build attribution ({field})")
    for field in ("id", "entry", "version", "digest", "development"):
        values = [_dig(r, "extension", field) for r in (wire, envelope, expected)
                  if isinstance(r.get("extension"), dict) and field in r["extension"]]
        if any(not _same_json(v, values[0]) for v in values[1:]):
            raise Refused(f"{what} has conflicting build attribution (extension.{field})")


def _document_binding(what: str, *records: Dict[str, Any]) -> None:
    documents = [record["document"] for record in records if "document" in record]
    if any(not isinstance(document, dict) for document in documents):
        raise Refused(f"{what} has invalid document metadata")
    for field in ("title", "documentRef", "configuration", "configurationRef"):
        # The worker writes an empty documentRef when it cannot assign a service reference.
        values = [d[field] for d in documents if field in d and (field == "title" or d[field] not in ("", None))]
        if any(not _same_json(v, values[0]) for v in values[1:]):
            raise Refused(f"{what} has conflicting build document metadata ({field})")


def _wire_over_evidence(name: str, cs: Dict[str, Any], wire: Any, source: Dict[str, Any]
                        ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """The C# build log as the wire carried it: the evidence's build entries, held to be the wire's own entries call
    for call (the evidence files each under ``build`` with its step label as ``step``), with any -0.0 the wire holds
    where the evidence lost the sign put back. Anything else that differs refuses the case."""
    what = f"{name}: wire {source['file']}"
    result, envelope = _wire_result(wire)
    key = _dig(cs, "service", "build", "requestKey")
    if not isinstance(key, str) or not key or result.get("job") != "part.build" or result.get("requestKey") != key or (
            "requestKey" in wire and wire["requestKey"] != key):
        raise Refused(f"{what} is not the result of the evidence's build ({key!r})")
    if not _wire_ok(wire, envelope, result):
        raise Refused(f"{what} did not report a successful build")
    _wire_binding(what, wire, envelope, dict(cs["service"]["build"], revision=cs["solidworks"]["revision"]))
    identity = cs.get("documentIdentity")
    identity_document = {k: _dig(identity, source_key) for k, source_key in (
        ("title", "title"), ("documentRef", "documentRef"), ("configuration", "buildConfiguration"))
        if _dig(identity, source_key) is not None}
    _document_binding(what, wire, envelope, result, cs, cs["service"]["build"], {"document": identity_document})
    log = result.get("callLog")
    if isinstance(log, dict) and (("complete" in log and log["complete"] is not True)
                                  or log.get("problems") or log.get("untracedReached")):
        raise Refused(f"{what} has an incomplete call log")
    if _dig(result, "solidworks", "revision") != cs["solidworks"]["revision"]:
        raise Refused(f"{what} is not for the evidence's SolidWorks revision")
    library = _build_library(result, what)
    _match_library_version(library, what, *(_build_extension(r, what)
                                            for r in (wire, envelope, cs["service"]["build"])))
    entries = _log_entries(result, what)
    kept = cs["callLog"]["phases"]["build"]
    if len(entries) != len(kept):
        raise Refused(f"{what} holds {len(entries)} build calls, the evidence {len(kept)}")
    restored = [0]
    out = []
    for w, k in zip(entries, kept):
        shaped = dict(w, step=str(w.get("phase") or ""), phase="build")
        if not _same_but_restored(shaped, k, restored):
            raise Refused(f"{what}: build call seq {w.get('seq')} is not the evidence's")
        out.append(shaped)
    return out, dict(source, requestKey=key, negativeZerosInBuildLog=_negative_zeros(entries),
                     restoredOverEvidence=restored[0], evidenceAgrees=True,
                     library=library)


def _signed_zeros(core: Dict[str, Any], wire: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The strict pass's signed-zero differences, by which side has the sign, and whether the C# record could show
    one: a bare ``-0`` reaching the wire is kept as -0.0 (``loads``); a wire with none cannot say whether C# passed
    -0.0 or 0. Counted only; every one stays unexplained."""
    rows = [d for u in core["unexplained"] if u["foundBy"] == "strict" for d in u["differing"]
            if d["why"] == "signed zero"]
    python_only = sum(1 for d in rows if _negative(float(d["python"])) and not _negative(float(d["csharp"])))
    shown = None if wire is None else wire["bareNegativeZeros"] > 0
    out = {"differences": len(rows), "pythonNegative": python_only, "csharpNegative": len(rows) - python_only,
           "csharpWireGiven": wire is not None, "csharpWireHoldsBareNegativeZero": shown}
    if python_only and shown is not True:
        out["limit"] = ("Python -0.0 against a C# zero, and the C# wire given here holds no bare -0: the record cannot "
                        "show whether C# passed -0.0 or 0 (a worker whose Plain(JsonElement) takes -0 for a whole "
                        "number writes 0). Not explained, and not a finding on the library either."
                        if wire is not None else
                        "Python -0.0 against a C# zero, and no C# wire was given: the evidence file was written after a "
                        "plain JSON reading, so it cannot show a C# -0.0. Give the build's wire (--wire) to see it.")
    return out


def _canonical_case(name: str, py: Dict[str, Any], py_source: Dict[str, Any], csharp: Dict[str, Any],
                    cs_meta: Dict[str, Any], differences: Dict[str, Any], problems: List[str],
                    wire: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    core, py_title, cs_title = _strict_core(
        name, {"entries": py["callLog"]["phases"]["build"], "log": py["callLog"], "title": py["document"]["title"]},
        csharp, differences)
    core["problems"] = problems + core["problems"]
    if problems:
        core["verdict"] = "not-explained"
    core["counts"]["otherPhasesNotDiffed"] = {
        "python": {k: len(v) for k, v in py["callLog"]["phases"].items() if k != "build" and isinstance(v, list)},
        "csharp": cs_meta.pop("otherPhases")}
    case = {"fixture": name, "record": cs_meta.pop("record"), "solidworksRevision": py["solidworks"]["revision"],
            "plan": _plan_of(py),
            "sources": {"python": py_source, **cs_meta.pop("sources")},
            "csharp": dict(cs_meta, title=cs_title if re.fullmatch(r"Part[0-9]+", cs_title) else "<csharp document>"),
            "python": dict(_python_identity(py_title), tool=_tool(py), provenance={"kind": M1_REFERENCE},
                           createdAt=py.get("createdAt")),
            "signedZeros": _signed_zeros(core, wire)}
    case.update(core)
    return _withhold(name, case, py_title, case["csharp"]["title"])


def _same_case(name: str, py: Dict[str, Any], plan: Dict[str, Any], revision: Any, differences: Dict[str, Any],
               what: str) -> None:
    if plan != _plan_of(py):
        raise Refused(f"{name}: the {what}'s plan is not the Python reference's plan; nothing is compared")
    if revision != py["solidworks"]["revision"] or revision != differences["solidworksRevision"]:
        raise Refused(f"{name}: the two sides and the differences file are not all for one SolidWorks revision")


def evidence_case(name: str, python_file: str, csharp_file: str, differences: Dict[str, Any],
                  wire_file: Optional[str] = None) -> Dict[str, Any]:
    """Guard 1 over two canonical M1 records: a Python reference and a C# library build, each
    ``gear-generator/m1-part-evidence`` as parts_qualification wrote it, for one fixture, plan and revision. With
    ``wire_file`` (the C# build's receipt, or SW-Agent's own results file for its job) the C# log is the wire's, held
    to be the evidence's call for call, so a -0.0 the evidence's plain reading lost is kept."""
    py_raw, py_source = read_record(python_file)
    cs_raw, cs_source = read_record(csharp_file)
    py = _evidence(py_raw, py_source, name, PYTHON_SIDE)
    cs = _evidence(cs_raw, cs_source, name, CSHARP_SIDE)
    for key in ("planSha256", "jobSha256"):
        if _dig(py, "fixture", key) != _dig(cs, "fixture", key):
            raise Refused(f"{name}: the two records are of different fixture jobs (fixture.{key})")
    _same_case(name, py, _plan_of(cs), cs["solidworks"]["revision"], differences, "C# evidence")
    entries, wire = cs["callLog"]["phases"]["build"], None
    if wire_file is not None:
        wire_raw, wire_source = read_record(wire_file)
        entries, wire = _wire_over_evidence(name, cs, wire_raw, wire_source)
    build = _dig(cs, "service", "build") or {}
    meta = {"record": "evidence",
            "sources": {"csharp": cs_source, "csharpWire": wire if wire is not None else {"given": False}},
            "otherPhases": {k: len(v) for k, v in cs["callLog"]["phases"].items()
                            if k != "build" and isinstance(v, list)},
            "requestKey": build.get("requestKey"), "changeId": build.get("changeId"),
            "extension": build.get("extension"), "route": build.get("route"), "stage": build.get("stage"),
            "library": None if wire is None else wire.pop("library"),
            "editProvenance": _dig(cs, "edit", "provenance", "kind"),
            "baselineSource": _dig(cs, "baseline", "source"),
            "tool": _tool(cs), "createdAt": cs.get("createdAt")}
    problems = _evidence_problems(py, "Python") + _evidence_problems(cs, "C#")
    return _canonical_case(name, py, py_source, {"entries": entries, "log": cs["callLog"],
                                                 "title": cs["document"]["title"]},
                           meta, differences, problems, wire)


def receipt_case(name: str, python_file: str, job_file: str, receipt_file: str, differences: Dict[str, Any]
                 ) -> Dict[str, Any]:
    """Guard 1 over a canonical Python reference and a production ``part.build`` as it came back: the submitted job and
    its receipt (or SW-Agent's own results file for it), read as the wire wrote it."""
    py_raw, py_source = read_record(python_file)
    py = _evidence(py_raw, py_source, name, PYTHON_SIDE)
    job, job_source = read_record(job_file)
    receipt, receipt_source = read_record(receipt_file)
    what = f"{name}: {receipt_source['file']}"
    if not (isinstance(job, dict) and job.get("job") == "part.build" and isinstance(_dig(job, "plan", "ops"), list)):
        raise Refused(f"{name}: {job_source['file']} is not a part.build job")
    result, envelope = _wire_result(receipt)
    key = job.get("requestKey")
    if not isinstance(key, str) or not key or result.get("job") != "part.build" or result.get("requestKey") != key or (
            "requestKey" in receipt and receipt["requestKey"] != key):
        raise Refused(f"{what} is not the result of the submitted job ({job.get('requestKey')!r})")
    _wire_binding(what, receipt, envelope, {
        "requestKey": key, "stage": "verified", "operation": "runExtensionJob",
        "revision": _dig(result, "solidworks", "revision"), "extension": {"id": "gear-generator", "entry": "part.build"}})
    library = _build_library(result, what)
    receipt_extension = _build_extension(receipt, what)
    outcome_extension = _build_extension(envelope, what)
    if envelope is not receipt and outcome_extension is None and receipt_extension is None:
        raise Refused(f"{what} has no production extension attribution")
    _match_library_version(library, what, receipt_extension, outcome_extension)
    plan = {"kind": job["plan"].get("kind"), "recipe": job["plan"].get("recipe"), "opCount": len(job["plan"]["ops"]),
            "sha256": progress.job_plan_digest(job)}
    _same_case(name, py, plan, _dig(result, "solidworks", "revision"), differences, "submitted job")
    entries = _log_entries(result, what)
    if not isinstance(_dig(result, "document", "title"), str):
        raise Refused(f"{what} has no document title")
    _document_binding(what, receipt, envelope, result)
    problems = _evidence_problems(py, "Python")
    if not _wire_ok(receipt, envelope, result):
        problems.append("the C# build did not report ok")
    wire = dict(receipt_source, requestKey=job.get("requestKey"), negativeZerosInBuildLog=_negative_zeros(entries))
    meta = {"record": "receipt",
            "sources": {"csharp": receipt_source, "job": job_source},
            "otherPhases": {"readLog": len(_dig(result, "readLog", "entries") or [])},
            "requestKey": job.get("requestKey"), "changeId": envelope.get("changeId", receipt.get("changeId")),
            "extension": outcome_extension or receipt_extension,
            "route": envelope.get("route"), "stage": envelope.get("stage"),
            "library": library, "resultEntry": result.get("entry")}
    return _canonical_case(name, py, py_source, {"entries": entries, "log": result["callLog"],
                                                 "title": result["document"]["title"]},
                           meta, differences, problems, wire)


def canonical_report(evidence: Sequence[Sequence[str]], receipts: Sequence[Sequence[str]],
                     wires: Dict[str, str], differences: Dict[str, Any], differences_sha: str) -> Dict[str, Any]:
    built = [evidence_case(n, p, c, differences, wires.get(n)) for n, p, c in evidence] + \
        [receipt_case(n, p, j, r, differences) for n, p, j, r in receipts]
    out = {"schema": CANONICAL_REPORT_SCHEMA, "schemaVersion": SCHEMA_VERSION, "guard": "PLAN-MCP §2.7 guard 1",
           "differences": {"sha256": differences_sha, "rules": len(differences["rules"]),
                           "namedFaults": len(differences.get("namedFaults", [])),
                           "solidworksRevision": differences["solidworksRevision"]},
           "argumentTolerance": EXACT,
           "summary": [{"fixture": c["fixture"], "record": c["record"], "csharpRequestKey": c["csharp"]["requestKey"],
                        "csharpEntry": (c["csharp"]["extension"] or {}).get("entry"),
                        "verdict": c["verdict"], "python": c["counts"]["python"],
                        "csharp": c["counts"]["csharp"], "aligned": c["counts"]["aligned"],
                        "explained": c["counts"]["explained"], "unexplained": c["counts"]["unexplained"],
                        "onlyStrictFound": c["strict"]["onlyStrictFound"],
                        "signedZeros": c["signedZeros"]["differences"],
                        "namedFaults": c["namedFaults"], "faultStatus": c["faultStatus"]} for c in built],
           "cases": built}
    leaks = progress.forbidden(out)
    if leaks:
        raise Refused("the report would publish private data: " + "; ".join(leaks[:5]))
    return out


def report(cases: Sequence[Sequence[str]], differences: Dict[str, Any], differences_sha: str) -> Dict[str, Any]:
    built = [compare_case(n, d, r, differences) for n, d, r in cases]
    out = {"schema": REPORT_SCHEMA, "schemaVersion": SCHEMA_VERSION, "guard": "PLAN-MCP §2.7 guard 1",
           "differences": {"sha256": differences_sha, "rules": len(differences["rules"]),
                           "namedFaults": len(differences.get("namedFaults", [])),
                           "solidworksRevision": differences["solidworksRevision"]},
           "argumentTolerance": EXACT,
           "summary": [{"fixture": c["fixture"], "verdict": c["verdict"], "python": c["counts"]["python"],
                        "csharp": c["counts"]["csharp"], "aligned": c["counts"]["aligned"],
                        "explained": c["counts"]["explained"], "unexplained": c["counts"]["unexplained"],
                        "onlyStrictFound": c["strict"]["onlyStrictFound"],
                        "namedFaults": c["namedFaults"], "faultStatus": c["faultStatus"]} for c in built],
           "cases": built}
    leaks = progress.forbidden(out)
    if leaks:
        raise Refused("the report would publish private data: " + "; ".join(leaks[:5]))
    return out


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--differences", required=True)
    p.add_argument("--case", nargs=3, action="append", metavar=("NAME", "BUILD_DIR", "PYTHON_REF"),
                   help="an M0-shaped case: a run folder (job.json, full.json) and M0 Python evidence")
    p.add_argument("--evidence", nargs=3, action="append", metavar=("NAME", "PYTHON_EVIDENCE", "CSHARP_EVIDENCE"),
                   help="a canonical case: m1-part-evidence of the Python reference and of the C# library build")
    p.add_argument("--wire", nargs=2, action="append", metavar=("NAME", "WIRE"),
                   help="the C# build's receipt or SW-Agent results file for the --evidence case NAME")
    p.add_argument("--receipt", nargs=4, action="append", metavar=("NAME", "PYTHON_EVIDENCE", "JOB", "RECEIPT"),
                   help="a production part.build: its submitted job and its receipt (or SW-Agent results file)")
    p.add_argument("--out", required=True, help="a new file; never written over")
    return p


def _wires(args: argparse.Namespace) -> Dict[str, str]:
    """Each --wire names exactly one --evidence case, once."""
    names = [e[0] for e in args.evidence or []]
    out: Dict[str, str] = {}
    for name, path in args.wire or []:
        if names.count(name) != 1 or name in out:
            raise Refused(f"--wire {name}: it must name exactly one --evidence case, once")
        out[name] = path
    return out


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        args = parser().parse_args(argv)
    except SystemExit:
        return 2
    canonical = bool(args.evidence or args.receipt)
    if bool(args.case) == canonical or (args.wire and not canonical):
        print("refused: give --case (M0-shaped records), or --evidence/--receipt (canonical M1 records), not both "
              "and not neither; --wire goes with --evidence", file=sys.stderr)
        return 2
    if os.path.exists(args.out):
        print(f"refused: {os.path.basename(args.out)} exists; the output must be a new file", file=sys.stderr)
        return 2
    try:
        with open(args.differences, "rb") as handle:
            raw = handle.read()
        differences = loads(raw.decode("utf-8"))
        problems = differences_problems(differences)
        if problems:
            raise Refused("the differences file is invalid: " + "; ".join(problems))
        if canonical:
            data = canonical_report(args.evidence or [], args.receipt or [], _wires(args), differences,
                                    hashlib.sha256(raw).hexdigest())
        else:
            data = report(args.case, differences, hashlib.sha256(raw).hexdigest())
    except (Refused, KeyError, TypeError, ValueError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    with open(args.out, "x", encoding="utf-8", newline="\n") as handle:
        handle.write(progress.dumps(data) + "\n")
    for row in data["summary"]:
        print(json.dumps(row, ensure_ascii=False))
    for case in data["cases"]:
        for problem in case["problems"]:
            print(f"  {case['fixture']}: {problem}")
        for note in case["notes"]:
            print(f"  {case['fixture']}: {note}")
        if "limit" in case.get("signedZeros", {}):
            print(f"  {case['fixture']}: {case['signedZeros']['limit']}")
        for u in case["unexplained"]:
            print(f"  {case['fixture']}: unexplained {json.dumps(u, ensure_ascii=False)}")
    return 0 if all(c["verdict"] == "explained" for c in data["cases"]) else 1


if __name__ == "__main__":
    sys.exit(main())
