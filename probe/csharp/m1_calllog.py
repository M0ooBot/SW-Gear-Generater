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
  value; an object only as the declared pair of markers (Python ``CDispatch``, C# ``com``; the C# log writes any
  other non-COM value as ``{"object": <type name>}``, which M0 would take as equal). Two floats must be the same
  bits, so a signed-zero mismatch is a difference. A Python double with an integral value against a C# integer is
  counted, not hidden: the C# log is written by System.Text.Json, which writes 25.0 as ``25``, so the record cannot
  show whether C# passed a double; that is a limit of the record, not a finding. A path in an aligned pair, a typed
  variant in the C# log, and an error on either side are differences. Whatever the strict pass finds that the exact
  diff did not is listed as unexplained, ``foundBy: "strict"``; nothing the exact diff found may be missed by it.
* **Rules hold results.** A rule's half (or a one-sided rule) that gives ``result`` holds its entry's result as the
  same JSON value; one that gives none holds that the entry has no result.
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


def _read(path: str) -> Any:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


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


def _python_reference_problems(ref: Dict[str, Any], build: List[Dict[str, Any]]) -> List[str]:
    log = ref.get("callLog") or {}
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


def _csharp_problems(res: Dict[str, Any], build: List[Dict[str, Any]]) -> List[str]:
    log = res.get("callLog") or {}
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

    def __init__(self, normalisations: Dict[str, Any]) -> None:
        self.variants = {(v["member"], v["part"], v["variant"], v["byref"]) for v in normalisations["variants"]}
        self.objects = (normalisations["objects"]["python"], normalisations["objects"]["csharp"])
        self.used: Dict[str, int] = {}
        self.object_pairs = 0
        self.integral_doubles = 0

    def _leaves(self, a: Any, b: Any, member: str, part: str, at: str, out: List[Tuple[str, Any, Any, str]],
                top: bool = True) -> None:
        if isinstance(a, dict) and "variant" in a:
            key = (member, part, a.get("variant"), a.get("byref"))
            if top and key in self.variants and set(a) == {"variant", "byref", "value"}:
                name = f"{member} {part} {key[2]}{' byref' if key[3] else ''}"
                self.used[name] = self.used.get(name, 0) + 1
                self._leaves(a["value"], b, member, part, at, out, top=False)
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
                self._leaves(x, y, member, part, f"{at}[{i}]", out, top=False)
            return
        if isinstance(a, dict) and isinstance(b, dict):
            if "path" in a or "path" in b:
                out.append((at, a, b, "a path in an aligned pair (M1 does not compare paths by extension)"))
            elif a.keys() != b.keys():
                out.append((at, sorted(a), sorted(b), "objects with different keys (keys shown)"))
            else:
                for k in a:
                    self._leaves(a[k], b[k], member, part, f"{at}.{k}", out, top=False)
            return
        if type(a) is not type(b) or a != b:
            out.append((at, a, b, "not equal"))

    def pair(self, a: Dict[str, Any], b: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Every place two aligned (title-normalised) entries are not the same, after the declared normalisations."""
        found: List[Tuple[str, str, Any, Any, str]] = []

        def part(name: str, x: Any, y: Any) -> None:
            out: List[Tuple[str, Any, Any, str]] = []
            self._leaves(x, y, a["member"], name, "", out)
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


def compare_case(name: str, folder: str, reference_file: str, differences: Dict[str, Any]) -> Dict[str, Any]:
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

    py = ref["callLog"]["phases"]["build"]
    cs = res["callLog"]["entries"]
    problems = _python_reference_problems(ref, py) + _csharp_problems(res, cs)
    errors = (sum(1 for e in py if e.get("error") is not None), sum(1 for e in cs if e.get("error") is not None))
    if any(errors):
        problems.append(f"M1 diffs error-free builds: {errors[0]} Python and {errors[1]} C# entries carry an error")
    py_title, py_scan, p1 = _identity(py, ref["document"]["title"], "python")
    cs_title, cs_scan, p2 = _identity(cs, res["document"]["title"], "csharp")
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

    pairs = compare.align([(e["op"], e["member"]) for e in py], [(e["op"], e["member"]) for e in cs]) or []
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
    explained, out_of_scope, wrong_results = [], [], []
    for item in exact["explained"]:
        rule = rule_by_id[item["rule"]]
        row = {"rule": item["rule"]}
        for side, lookup in (("python", phase_py), ("csharp", phase_cs)):
            if side in item:
                spec = rule if rule["kind"] in ("python-only", "csharp-only") else rule[side]
                entry = (py_raw if side == "python" else cs_raw)[item[side]["seq"]]
                if ("result" in spec) != ("result" in entry) or (
                        "result" in spec and not _same_json(spec["result"], entry["result"])):
                    wrong_results.append({"rule": item["rule"], "side": side, "seq": item[side]["seq"]})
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
    strict = _Strict(differences["normalisations"])
    strict_rows = {}
    for i, j in pairs:
        found = strict.pair(py_by_seq[py[i]["seq"]], cs_by_seq[cs[j]["seq"]])
        if found:
            strict_rows[(py[i]["seq"], cs[j]["seq"])] = found
    explained_pairs = {(x["python"]["seq"], x["csharp"]["seq"]) for x in exact["explained"]
                       if "python" in x and "csharp" in x}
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

    rules_ok = all(v["ok"] for v in exact["rules"]) and not wrong_results
    explained_ok = not unexplained and rules_ok and not problems
    case = {
        "fixture": name, "solidworksRevision": revision,
        "plan": {"kind": ref["plan"]["kind"], "recipe": ref["plan"]["recipe"], "opCount": ref["plan"]["opCount"],
                 "sha256": digest},
        "csharp": {"title": cs_title, "changeId": full.get("changeId"),
                   "library": {k: res["library"].get(k) for k in ("name", "version", "form")},
                   "extensionDevelopment": (full.get("extension") or {}).get("development")},
        "python": {"identity": py_title if USER_DOCUMENT.fullmatch(py_title) else PYTHON_IDENTITY,
                   "identityInSource": "scrubbed placeholder" if USER_DOCUMENT.fullmatch(py_title) else
                   "raw untitled name (withheld here)", "tool": {k: ref["tool"].get(k) for k in ("name", "commit")}},
        "verdict": "explained" if explained_ok else "not-explained",
        "counts": {"python": len(py), "csharp": len(cs), "aligned": exact["aligned"],
                   "explained": len(explained), "unexplained": len(unexplained),
                   "otherPhasesNotDiffed": {"python": {k: len(v) for k, v in ref["callLog"]["phases"].items()
                                                       if k != "build"},
                                            "csharpReadLog": len((res.get("readLog") or {}).get("entries") or [])}},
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
        "rules": [dict(v, phases=rule_by_id[v["id"]]["phases"],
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
    # A raw Python title is private: it must be written nowhere. Nothing above writes it; this holds that.
    if py_title and not USER_DOCUMENT.fullmatch(py_title) and py_title != cs_title and re.search(
            r"(?<![A-Za-z0-9])" + re.escape(py_title) + r"(?![A-Za-z0-9])", json.dumps(case, ensure_ascii=False)):
        raise Refused(f"{name}: the report would publish the Python reference's raw document title")
    return case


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
    p.add_argument("--case", nargs=3, action="append", required=True, metavar=("NAME", "BUILD_DIR", "PYTHON_REF"))
    p.add_argument("--out", required=True, help="a new file; never written over")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        args = parser().parse_args(argv)
    except SystemExit:
        return 2
    if os.path.exists(args.out):
        print(f"refused: {os.path.basename(args.out)} exists; the output must be a new file", file=sys.stderr)
        return 2
    try:
        with open(args.differences, "rb") as handle:
            raw = handle.read()
        differences = json.loads(raw.decode("utf-8"))
        problems = differences_problems(differences)
        if problems:
            raise Refused("the differences file is invalid: " + "; ".join(problems))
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
        for u in case["unexplained"]:
            print(f"  {case['fixture']}: unexplained {json.dumps(u, ensure_ascii=False)}")
    return 0 if all(c["verdict"] == "explained" for c in data["cases"]) else 1


if __name__ == "__main__":
    sys.exit(main())
