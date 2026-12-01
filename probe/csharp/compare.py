r"""M0's equivalence comparison: the Python reference build against the C# trial build of one spec.

    python compare.py PYTHON_EVIDENCE CSHARP_EVIDENCE --differences DIFFERENCES --out REPORT

PLAN-MCP §2.7 (guard 4, with guard 1's call log) and §5 M0. The two builds must agree on the Equation Manager (texts and
values, in order), the feature tree (names and types, in order), each sketch's definition, the body count and the
volume, and each must rebuild clean after "No. of Teeth" is set to 40. Their call logs are diffed entry by entry, and
every difference must be one the DIFFERENCES file explains, with its reason and how many times it occurs. The timings
are set against decision 8 (§8): the plan stops and asks when the bridge took more than twice the Python build's time,
or more than a minute longer.

Nothing here talks to SolidWorks. Both inputs are read-only; the report is written to a new file (never over one), with
every path redacted. Exit codes: 0 equivalent and the timings within decision 8; 1 not equivalent, or evidence missing,
partial or unredacted; 2 the command line was wrong; 3 equivalent, but decision 8 says stop and ask the user.

Evidence (one file per build, both sides the same shape; ``reference.py`` writes the Python side)
---------------------------------------------------------------------------------------------------
Lengths are millimetres, volumes mm³, times seconds. Every key is required unless marked optional.

    schema          "gear-generator/m0-evidence"
    schemaVersion   1
    side            "python-reference" | "csharp-trial"
    complete        true; the writer's own claim, and false with ``problems`` when any step below is missing
    problems        [sentence, ...]; empty when complete
    createdAt       ISO 8601, UTC
    tool            {"name": str, "gearGenerator": version str, "commit": str | null}
    solidworks      {"revision": "34.0.0"}; the comparison needs the same revision on both sides
    spec            GearSpec.to_dict() of the spec built; equal on both sides
    plan            {"kind": "spur", "recipe": "A", "opCount": int, "sha256": plan_digest(plan)}: the digest of the
                    plan's ops with SaveAs left out (PLAN-MCP §2.3: a SaveAs is never sent), as plan_digest below
                    computes it. The C# side's is computed in Python from the plan its job was made from.
    document        {"title": str, "path": "", "saved": false}: a new part, never saved
    build           {"ok": true, "rebuilt": true, "trig": "degrees" | "radians", "failures": [], "stoppedAt": ""}
    equations       [{"text": str, "value": number}, ...] the Equation Manager after the build, in its order
    features        [{"name": str, "type": str}, ...] top-level features, FirstFeature / GetNextFeature order
    featureErrors   [{"name": str, "code": int}, ...] features whose GetErrorCode2 is not 0; empty to pass
    sketches        [{"name": str, "status": int}, ...] every sketch the plan closes, GetConstrainedStatus (3 = fully)
    bodies          int, solid bodies
    volumeMm3       number
    teethEdit       {"global": "No. of Teeth", "from": "25", "to": "40", "method": str ("api" or "by hand"),
                     "valueRead": number, "rebuilt": bool, "featureErrors": [...], "sketches": [...],
                     "bodies": int, "volumeMm3": number, "equations": [...]}: the part after the edit and a rebuild
    callLog         {"format": 1, "complete": true, "problems": [], "untracedReached": [],
                     "phases": {"build": [entry, ...], "readback": [...]?, "edit": [...]?}}
                    "build" is required and diffed; the other phases are optional and only counted.
    timings         python: {"buildSeconds": number}
                    csharp: {"buildSeconds": number (the first run's, inside the worker),
                             "runs": [{"run": "first", "compileSeconds", "buildSeconds", "bridgeSeconds"},
                                      {"run": "repeat", "compileSeconds", "buildSeconds", "bridgeSeconds"}]}
                    bridgeSeconds is the whole round trip through sw_run_snippet, as the caller timed it.
    snippet         csharp only: {"characters": int, "limit": 65536}; characters at most the limit
    preference      {"inputDimValOnCreate": {"before": bool, "after": bool}}; the same both times
    host            {"openDocumentsBefore": int, "openDocumentsAfter": int, "othersUnchanged": true,
                     "changes": [sentence naming "<user document N>", ...]}
    swAgent         python only: {"checked": "status-file" | "attested-not-running", "idleBefore": true,
                     "idleAfter": true, "quietThroughout": true, "why": [...]}

A call-log entry (the same from swcom's log and from the C# wrapper's):

    seq     int, from 1, in the order members were reached
    phase   str
    op      "invoke" (a method called, or a property read) | "put" (a property set) | "kit" (C# only: a call into
            SW-Agent's Kit made where the Python build makes COM calls of its own; no ms, error or result, and a
            ``note`` sentence naming the Python calls it stands for)
    member  the COM member's name as SolidWorks' API names it: a property by its name ("Equation", not
            "get_Equation"/"set_Equation"), a method by its name; a kit entry's is the Kit member ("Kit.Batch")
    index   int, an indexed property's index (optional; a put of IEquationMgr.Equation(i) has one)
    args    [value, ...] as passed, taken before the call; a put's is [the value set]
    result  value, invoke only; compared like an argument (objects equal, titles set aside), and a difference is
            ``"result"``; an entry with an error may leave it out
    out     {"<position>": value}, by-reference arguments as SolidWorks left them (optional)
    error   null | {"type": str, "text": str, "hresult": "0x80020009" (optional)}; whether there was one is compared,
            and the HRESULT when both sides give one (the type and text are each language's own)
    ms      number
    python / csharp   optional, the writer's own notes (swcom writes {"via": "call"|"read"|"put"|"put_indexed",
                      "form": "property"|"method"|"unbound"}); never compared

A value is JSON: null, a bool, a number, a string, a list (an array or SAFEARRAY), or one of these objects:
{"float": "nan"|"inf"|"-inf"}; {"variant": "VT_DISPATCH", "byref": bool, "value": value} (a typed argument);
{"bytes": hex}; {"datetime": iso}; {"object": type name} (a COM object, never described further);
{"path": "<redacted>", "ext": ".prtdot"} (a redacted path); {"cut": type name} (nested too deep: the log is then
incomplete).

What the comparison normalises before diffing, each counted in the report: each side's own document title becomes
"<document>"; a variant compares as its value; any two objects compare equal; two redacted paths compare equal when
their extensions are; numbers (never bools) compare within --argument-tolerance. Entries are aligned on (op, member)
by a shortest edit script (Myers), whose cost grows with the log's length times the number of differences, not with
the length squared; logs more than MAX_EDITS insertions and deletions apart are not aligned at all and fail.

Differences (one file, written by whoever ran the C# build; every difference the diff finds must be in it)
---------------------------------------------------------------------------------------------------------
    {"schema": "gear-generator/m0-call-differences", "schemaVersion": 1,
     "rules": [{"id": str, "kind": "python-only" | "csharp-only" | "arguments" | "renamed",
                "op": "invoke" | "put", "member": str,           (python-only, csharp-only, arguments)
                "python": {"op", "member"}, "csharp": {"op", "member"},          (renamed)
                "argIndexes": [int | "index" | "out:<n>" | "result" | "error", ...] (arguments, optional: the only
                              parts allowed to differ, as the report's "differing" names them),
                "args": [value, ...] (python-only, csharp-only, arguments (the Python entry's), and inside each
                        half of renamed; optional: only entries passed exactly these, after normalisation, are the
                        rule's, so a rule for one call is not one for every call of that member),
                "count": int >= 1, "reason": sentence, "evidence": str (a finding, a probe result, a line)}]}

A rule explains exactly ``count`` occurrences: a python-only entry the C# build did not reach, a csharp-only one, an
aligned pair whose arguments differ, or a python-only entry and a csharp-only entry taken as one member renamed. A rule
that finds more or fewer than its count fails the comparison, so a call one side makes twice is never hidden. A
"kit" op is the C# side's only: a csharp-only rule or the csharp half of a renamed one may name it, and a kit entry no
rule explains is a difference like any other.

The report
----------
    {"schema": "gear-generator/m0-comparison", "schemaVersion": 1, "createdAt": str,
     "verdict": "equivalent" | "not-equivalent" | "incomplete-evidence", "ok": bool, "stopAndAsk": bool | null,
     "inputs": {"python": {"sha256", "revision", "side"}, "csharp": {...}, "differences": {"sha256", "rules"}},
     "evidenceProblems": {"python": [...], "csharp": [...]},
     "checks": [{"id": str, "ok": bool, "detail": str}, ...],
     "callLog": {"phase": "build", "python": int, "csharp": int, "aligned": int, "explained": [...],
                 "unexplained": [...], "rules": [{"id", "count", "found", "ok"}], "normalised": {...},
                 "otherPhases": {...}},
     "timings": {"python": {...}, "csharp": {...}, "snippet": {...}, "thresholds": {...}, "judged": [...],
                 "stopAndAsk": bool}}

Timing is judged independently of the tooth edit when both successful builds ran the same spec and plan on the
same revision. A missing or incomparable timing measurement leaves both ``timings`` and ``stopAndAsk`` null.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import os
import re
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

EVIDENCE_SCHEMA = "gear-generator/m0-evidence"
DIFFERENCES_SCHEMA = "gear-generator/m0-call-differences"
REPORT_SCHEMA = "gear-generator/m0-comparison"
SCHEMA_VERSION = 1
CALL_LOG_FORMAT = 1
PYTHON, CSHARP = "python-reference", "csharp-trial"
SIDES = (PYTHON, CSHARP)

TEETH_GLOBAL = "No. of Teeth"
TEETH_FROM, TEETH_TO = "25", "40"
FULLY_DEFINED = 3
SNIPPET_LIMIT = 65536                 # VerifiedScriptRequest.MaxCodeLength (PLAN-MCP F2)
VALUE_TOLERANCE = 1e-6                # swbuild.VALUE_TOLERANCE: a global, relative above 1
VOLUME_TOLERANCE = 1e-6               # relative (§2.7 guard 4; tightened if the first runs allow)
ARGUMENT_TOLERANCE = 1e-12            # relative above 1, between two numbers passed to one member
TIME_RATIO, TIME_EXTRA = 2.0, 60.0    # decision 8: more than twice the Python build's time, or a minute longer
EXIT_OK, EXIT_FAILED, EXIT_USAGE, EXIT_ASK = 0, 1, 2, 3

OPS = ("invoke", "put")
KIT = "kit"                           # the C# log's own op: a call into SW-Agent's Kit, standing for Python's calls
CSHARP_OPS = OPS + (KIT,)
MAX_EDITS = 2000                      # insertions plus deletions beyond which two logs are not aligned
RULE_KINDS = ("python-only", "csharp-only", "arguments", "renamed")


# -- privacy --------------------------------------------------------------------------------------------------------

# A path: a drive letter, a UNC share, or a POSIX home or mount. Ends at a quote, a bracket or the end of the line.
_PATH = re.compile(r"(?:\b[A-Za-z]:[\\/]|\\\\[^\\/\s]+[\\/]|(?<![\w.])/(?:home|mnt|Users|root)/)[^\"'<>|\r\n]*")
REDACTED = "<redacted>"


def _extension(path: str) -> str:
    name = re.split(r"[\\/]", path.rstrip("\\/ ."))[-1]
    return os.path.splitext(name)[1].lower()


def redact(value: Any) -> Any:
    """``value`` with every path taken out: a string that is a path becomes ``{"path": "<redacted>", "ext": ...}``,
    a path inside a sentence becomes ``<path>``. Keys are kept (they are the schema's own)."""
    if isinstance(value, str):
        stripped = value.strip()
        if stripped and _PATH.fullmatch(stripped):
            return {"path": REDACTED, "ext": _extension(stripped)}
        return _PATH.sub("<path>", value)
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, dict):
        return {key: redact(item) for key, item in value.items()}
    return value


def unredacted_paths(value: Any, where: str = "$") -> List[str]:
    """Where in ``value`` a path is still written out (as JSON paths, never the text found)."""
    if isinstance(value, str):
        return [where] if _PATH.search(value) else []
    if isinstance(value, list):
        return [p for i, item in enumerate(value) for p in unredacted_paths(item, f"{where}[{i}]")]
    if isinstance(value, dict):
        return [p for key, item in value.items() for p in unredacted_paths(item, f"{where}.{key}")]
    return []


# -- the plan's digest ----------------------------------------------------------------------------------------------


def plan_digest(ops: Sequence[Any]) -> str:
    """sha256 of the plan's ops as §2.3 sends them (each its class name and ``base.op_fields``, tuples as lists),
    with every SaveAs left out, as canonical JSON (sorted keys, no spaces, floats as Python's repr)."""
    from gear_generator.gears import base
    rows = [{"op": type(op).__name__, **base.op_fields(op)} for op in ops if not isinstance(op, base.SaveAs)]
    text = json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# -- reading and checking one evidence file -------------------------------------------------------------------------


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) <= sys.float_info.max


def _is_list_of(value: Any, keys: Dict[str, Any]) -> bool:
    return isinstance(value, list) and all(isinstance(item, dict) and all(check(item.get(k)) for k, check in keys.items())
                                           for item in value)


_STR = lambda v: isinstance(v, str)  # noqa: E731
_INT = lambda v: isinstance(v, int) and not isinstance(v, bool)  # noqa: E731
_EQUATIONS = {"text": _STR, "value": _number}
_FEATURES = {"name": _STR, "type": _STR}
_ERRORS = {"name": _STR, "code": _INT}
_SKETCHES = {"name": _STR, "status": _INT}


def _entry_problems(entries: Any, phase: str, side: str = PYTHON) -> List[str]:
    if not isinstance(entries, list):
        return [f"callLog.phases.{phase} is not a list"]
    out: List[str] = []
    last = 0
    ops = CSHARP_OPS if side == CSHARP else OPS
    for i, entry in enumerate(entries):
        at = f"callLog.phases.{phase}[{i}]"
        if not isinstance(entry, dict):
            out.append(f"{at} is not an object")
            continue
        if not _INT(entry.get("seq")) or entry["seq"] <= last:
            out.append(f"{at}.seq is missing or not after the entry before it")
        else:
            last = entry["seq"]
        if entry.get("op") not in ops:
            out.append(f"{at}.op is not one of {ops}")
        if not _STR(entry.get("member")) or not entry["member"]:
            out.append(f"{at}.member is missing")
        if not isinstance(entry.get("args"), list):
            out.append(f"{at}.args is missing")
        if entry.get("op") == KIT:
            if not _STR(entry.get("note")) or not entry["note"].strip():
                out.append(f"{at} is a kit entry without the note naming the Python calls it stands for")
            if _holds_cut(entry.get("args")):
                out.append(f"{at} holds a value cut short")
            continue
        if "error" not in entry or not (entry["error"] is None or isinstance(entry["error"], dict)):
            out.append(f"{at}.error is missing (null when there was none)")
        if not _number(entry.get("ms")):
            out.append(f"{at}.ms is missing")
        if "out" in entry and not isinstance(entry["out"], dict):
            out.append(f"{at}.out is not an object")
        if _holds_cut(entry.get("args")) or _holds_cut(entry.get("out")) or _holds_cut(entry.get("result")):
            out.append(f"{at} holds a value cut short")
    return out


def _holds_cut(value: Any) -> bool:
    if isinstance(value, dict):
        return "cut" in value and len(value) == 1 or any(_holds_cut(v) for v in value.values())
    if isinstance(value, list):
        return any(_holds_cut(v) for v in value)
    return False


def _timing_input_problems(data: Any, side: str) -> List[str]:
    """Which inputs for timing the completed build are missing, independent of the later tooth edit."""
    if not isinstance(data, dict):
        return ["the evidence is not a JSON object"]
    p: List[str] = []

    def need(ok: bool, what: str) -> None:
        if not ok:
            p.append(what)

    need(data.get("schema") == EVIDENCE_SCHEMA and _INT(data.get("schemaVersion"))
         and data["schemaVersion"] == SCHEMA_VERSION,
         f"schema is not {EVIDENCE_SCHEMA} version {SCHEMA_VERSION}")
    need(data.get("side") == side, f"side is {data.get('side')!r}, not {side!r}")
    sw = data.get("solidworks")
    need(isinstance(sw, dict) and _STR(sw.get("revision")) and bool(sw.get("revision")), "solidworks.revision is missing")
    need(isinstance(data.get("spec"), dict) and bool(data.get("spec")), "spec is missing")
    plan = data.get("plan")
    need(isinstance(plan, dict) and _STR(plan.get("kind")) and bool(plan["kind"])
         and _STR(plan.get("recipe")) and bool(plan["recipe"]) and _INT(plan.get("opCount")) and plan["opCount"] > 0
         and isinstance(plan.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", plan.get("sha256", "")) is not None,
         "plan {kind, recipe, opCount, sha256} is missing or malformed")
    build = data.get("build")
    need(isinstance(build, dict) and build.get("ok") is True and build.get("rebuilt") is True
         and build.get("failures") == [] and build.get("stoppedAt") == "",
         "build did not run to the end clean (ok, rebuilt, no failures, not stopped)")
    need(isinstance(build, dict) and build.get("trig") in ("degrees", "radians"), "build.trig is missing")
    timings = data.get("timings")
    if not isinstance(timings, dict) or not _number(timings.get("buildSeconds")) or timings["buildSeconds"] <= 0:
        p.append("timings.buildSeconds is missing or invalid")
    if side == CSHARP:
        runs = timings.get("runs") if isinstance(timings, dict) else None
        if not _is_list_of(runs, {"run": _STR}) or sorted(r["run"] for r in runs) != ["first", "repeat"]:
            p.append("timings.runs requires exactly one first and one repeat run")
        else:
            for r in runs:
                need(all(_number(r.get(k)) and r[k] >= 0 for k in ("compileSeconds", "buildSeconds", "bridgeSeconds")),
                     f"timings.runs has no complete {r['run']!r} run (compileSeconds, buildSeconds, bridgeSeconds)")
    return p


def evidence_problems(data: Any, side: str) -> List[str]:
    """Everything missing, partial or wrong in one evidence file, as short sentences; empty when it can be compared."""
    p = _timing_input_problems(data, side)
    if not isinstance(data, dict):
        return p

    def need(ok: bool, what: str) -> None:
        if not ok:
            p.append(what)

    need(data.get("complete") is True, "the writer marked it incomplete" +
         (f": {'; '.join(map(str, data.get('problems') or []))}" if data.get("problems") else ""))
    need(data.get("problems") == [], "problems is not an empty list")
    need(_STR(data.get("createdAt")), "createdAt is missing")
    doc = data.get("document")
    need(isinstance(doc, dict) and _STR(doc.get("title")) and bool(doc.get("title")), "document.title is missing")
    need(isinstance(doc, dict) and doc.get("path") == "" and doc.get("saved") is False,
         "document is not a new part left unsaved (path \"\", saved false)")
    need(_is_list_of(data.get("equations"), _EQUATIONS) and bool(data.get("equations")), "equations are missing")
    need(_is_list_of(data.get("features"), _FEATURES) and bool(data.get("features")), "features are missing")
    need(_is_list_of(data.get("featureErrors"), _ERRORS), "featureErrors is missing")
    need(_is_list_of(data.get("sketches"), _SKETCHES) and bool(data.get("sketches")), "sketches are missing")
    need(_INT(data.get("bodies")), "bodies is missing")
    need(_number(data.get("volumeMm3")), "volumeMm3 is missing")
    edit = data.get("teethEdit")
    if side == CSHARP and isinstance(edit, dict):
        need(edit.get("method") == "by hand" and edit.get("operatorAttested") is True,
             "the operator has not confirmed the manual tooth edit and rebuild on the C# part")
    need(isinstance(edit, dict) and edit.get("global") == TEETH_GLOBAL and edit.get("to") == TEETH_TO
         and edit.get("from") == TEETH_FROM and _STR(edit.get("method")) and _number(edit.get("valueRead"))
         and isinstance(edit.get("rebuilt"), bool) and _is_list_of(edit.get("featureErrors"), _ERRORS)
         and _is_list_of(edit.get("sketches"), _SKETCHES) and bool(edit.get("sketches"))
         and _INT(edit.get("bodies")) and _number(edit.get("volumeMm3"))
         and _is_list_of(edit.get("equations"), _EQUATIONS) and bool(edit.get("equations")),
         f"teethEdit ({TEETH_GLOBAL!r} {TEETH_FROM} -> {TEETH_TO}, read back, rebuilt, its reads) is missing or partial")
    log = data.get("callLog")
    if not isinstance(log, dict):
        p.append("callLog is missing")
    else:
        need(log.get("format") == CALL_LOG_FORMAT, f"callLog.format is not {CALL_LOG_FORMAT}")
        need(log.get("complete") is True and log.get("problems") == [],
             f"callLog is incomplete: {log.get('problems')}")
        need(log.get("untracedReached") == [],
             f"members outside the call log were reached: {log.get('untracedReached')}")
        phases = log.get("phases")
        if not isinstance(phases, dict) or not isinstance(phases.get("build"), list) or not phases.get("build"):
            p.append("callLog.phases.build is missing or empty")
        else:
            for name, entries in phases.items():
                p.extend(_entry_problems(entries, name, side))
    if side == CSHARP:
        snippet = data.get("snippet")
        need(isinstance(snippet, dict) and _INT(snippet.get("characters")) and snippet.get("limit") == SNIPPET_LIMIT,
             "snippet {characters, limit} is missing")
        need(isinstance(snippet, dict) and _INT(snippet.get("characters")) and snippet["characters"] <= SNIPPET_LIMIT,
             f"the snippet is over {SNIPPET_LIMIT} characters")
    pref = (data.get("preference") or {}).get("inputDimValOnCreate") if isinstance(data.get("preference"), dict) \
        else None
    if isinstance(pref, dict) and isinstance(pref.get("before"), bool) and isinstance(pref.get("after"), bool):
        need(pref["before"] == pref["after"], "the dimension dialog preference was left changed")
    else:
        p.append("preference.inputDimValOnCreate {before, after} is missing")
    host = data.get("host")
    need(isinstance(host, dict) and _INT(host.get("openDocumentsBefore")) and _INT(host.get("openDocumentsAfter"))
         and isinstance(host.get("changes"), list), "host {openDocumentsBefore, openDocumentsAfter, changes} is missing")
    need(isinstance(host, dict) and host.get("othersUnchanged") is True,
         "documents open before the build were not all left as they were"
         + (f": {'; '.join(map(str, host.get('changes') or []))}" if isinstance(host, dict) else ""))
    if side == PYTHON:
        agent = data.get("swAgent")
        need(isinstance(agent, dict) and agent.get("checked") in ("status-file", "attested-not-running")
             and agent.get("idleBefore") is True and agent.get("idleAfter") is True
             and agent.get("quietThroughout") is True,
             "SW-Agent was not shown idle before, after and throughout the reference build")
    leaks = unredacted_paths(data)
    if leaks:
        p.append(f"paths are written out at {', '.join(leaks[:5])}{' …' if len(leaks) > 5 else ''}: redact them")
    return p


def _differing_part(value: Any) -> bool:
    """Whether ``value`` names a part of an entry that ``_differing_args`` reports."""
    if _INT(value):
        return value >= 0
    return isinstance(value, str) and (value in ("index", "result", "error")
                                       or re.fullmatch(r"out:\d+", value) is not None)


def differences_problems(data: Any) -> List[str]:
    if not isinstance(data, dict) or data.get("schema") != DIFFERENCES_SCHEMA \
            or data.get("schemaVersion") != SCHEMA_VERSION or not isinstance(data.get("rules"), list):
        return [f"the differences file is not {DIFFERENCES_SCHEMA} version {SCHEMA_VERSION} with a rules list"]
    out: List[str] = []
    seen = set()
    for i, rule in enumerate(data["rules"]):
        at = f"rules[{i}]"
        if not isinstance(rule, dict):
            out.append(f"{at} is not an object")
            continue
        if not _STR(rule.get("id")) or not rule["id"] or rule["id"] in seen:
            out.append(f"{at}.id is missing or used twice")
        seen.add(rule.get("id"))
        if rule.get("kind") not in RULE_KINDS:
            out.append(f"{at}.kind is not one of {RULE_KINDS}")
        elif rule["kind"] == "renamed":
            for side, ops in (("python", OPS), ("csharp", CSHARP_OPS)):
                s = rule.get(side)
                if not (isinstance(s, dict) and s.get("op") in ops and _STR(s.get("member")) and s["member"]):
                    out.append(f"{at}.{side} {{op, member}} is missing")
        elif rule.get("op") not in (CSHARP_OPS if rule["kind"] == "csharp-only" else OPS) \
                or not _STR(rule.get("member")) or not rule["member"]:
            out.append(f"{at} {{op, member}} is missing")
        if "argIndexes" in rule and not (isinstance(rule["argIndexes"], list) and rule["argIndexes"]
                                         and all(map(_differing_part, rule["argIndexes"]))):
            out.append(f"{at}.argIndexes is not a list of positions, \"index\", \"out:<n>\", \"result\" or \"error\"")
        if "argIndexes" in rule and rule.get("kind") != "arguments":
            out.append(f"{at}.argIndexes belongs to an arguments rule only")
        for where, holder in ((at, rule), (f"{at}.python", rule.get("python")),
                              (f"{at}.csharp", rule.get("csharp"))):
            if isinstance(holder, dict) and "args" in holder and not isinstance(holder["args"], list):
                out.append(f"{where}.args is not a list")
        if rule.get("kind") == "renamed" and "args" in rule:
            out.append(f"{at}.args belongs inside its python or csharp half")
        if not _INT(rule.get("count")) or rule["count"] < 1:
            out.append(f"{at}.count is not a whole number of at least 1")
        if not _STR(rule.get("reason")) or len(rule["reason"].strip()) < 10:
            out.append(f"{at}.reason is missing: every difference is explained")
        if not _STR(rule.get("evidence")) or not rule["evidence"].strip():
            out.append(f"{at}.evidence is missing")
    return out


# -- comparing ------------------------------------------------------------------------------------------------------


def _close(a: float, b: float, tolerance: float) -> bool:
    return abs(a - b) <= tolerance * max(1.0, abs(a), abs(b))


def _replace_title(value: Any, title: str) -> Any:
    if not title:
        return value
    pattern = re.compile(r"(?<![A-Za-z0-9])" + re.escape(title) + r"(?![A-Za-z0-9])")
    if isinstance(value, str):
        return pattern.sub("<document>", value)
    if isinstance(value, list):
        return [_replace_title(v, title) for v in value]
    if isinstance(value, dict):
        return {k: _replace_title(v, title) for k, v in value.items()}
    return value


class _Normalised:
    def __init__(self) -> None:
        self.counts = {"variantsUnwrapped": 0, "objectsTakenAsEqual": 0, "pathsComparedByExtension": 0,
                       "numbersWithinTolerance": 0, "resultsCompared": 0, "invokesWithoutResult": 0}


def _same_value(a: Any, b: Any, tolerance: float, seen: _Normalised) -> bool:
    if isinstance(a, dict) and "variant" in a and "value" in a:
        seen.counts["variantsUnwrapped"] += 1
        return _same_value(a["value"], b, tolerance, seen)
    if isinstance(b, dict) and "variant" in b and "value" in b:
        seen.counts["variantsUnwrapped"] += 1
        return _same_value(a, b["value"], tolerance, seen)
    if isinstance(a, dict) and isinstance(b, dict) and "object" in a and "object" in b:
        seen.counts["objectsTakenAsEqual"] += 1
        return True
    if isinstance(a, dict) and isinstance(b, dict) and "path" in a and "path" in b:
        seen.counts["pathsComparedByExtension"] += 1
        return a.get("ext") == b.get("ext")
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if _number(a) and _number(b):
        if a == b:
            return True
        if _close(float(a), float(b), tolerance):
            seen.counts["numbersWithinTolerance"] += 1
            return True
        return False
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same_value(x, y, tolerance, seen) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same_value(a[k], b[k], tolerance, seen) for k in a)
    return a == b


def _differing_args(a: Dict[str, Any], b: Dict[str, Any], tolerance: float, seen: _Normalised) -> List[str]:
    """Which parts of two aligned entries differ: argument positions, "index", "out:<position>", "error"."""
    out: List[str] = []
    args_a, args_b = a.get("args") or [], b.get("args") or []
    for i in range(max(len(args_a), len(args_b))):
        if i >= len(args_a) or i >= len(args_b) or not _same_value(args_a[i], args_b[i], tolerance, seen):
            out.append(str(i))
    if a.get("index") != b.get("index"):
        out.append("index")
    outs_a, outs_b = a.get("out") or {}, b.get("out") or {}
    for key in sorted(set(outs_a) | set(outs_b)):
        if key not in outs_a or key not in outs_b or not _same_value(outs_a[key], outs_b[key], tolerance, seen):
            out.append(f"out:{key}")
    if ("result" in a) != ("result" in b):
        out.append("result")
    elif "result" in a:
        seen.counts["resultsCompared"] += 1
        if not _same_value(a["result"], b["result"], tolerance, seen):
            out.append("result")
    elif a.get("op") == "invoke" and a.get("error") is None:
        seen.counts["invokesWithoutResult"] += 1
    error_a, error_b = a.get("error"), b.get("error")
    if (error_a is None) != (error_b is None):
        out.append("error")
    elif error_a is not None and error_a.get("hresult") and error_b.get("hresult") \
            and str(error_a["hresult"]).lower() != str(error_b["hresult"]).lower():
        out.append("error")
    return out


def align(a: Sequence[Any], b: Sequence[Any], limit: int = MAX_EDITS) -> Optional[List[Tuple[int, int]]]:
    """The pairs (i, j) with ``a[i] == b[j]`` that a shortest edit script keeps (Myers 1986, "An O(ND) difference
    algorithm"), in order; None when more than ``limit`` insertions and deletions separate the two. The work is
    about (len(a) + len(b)) times the number of edits, so two long logs a few calls apart align at once."""
    n, m = len(a), len(b)
    v: Dict[int, int] = {1: 0}
    trace: List[Dict[int, int]] = []
    for d in range(min(n + m, limit) + 1):
        trace.append(dict(v))
        for k in range(-d, d + 1, 2):
            x = v[k + 1] if k == -d or (k != d and v[k - 1] < v[k + 1]) else v[k - 1] + 1
            y = x - k
            while x < n and y < m and a[x] == b[y]:
                x, y = x + 1, y + 1
            v[k] = x
            if x >= n and y >= m:
                return _backtrack(trace, n, m)
    return None


def _backtrack(trace: List[Dict[int, int]], x: int, y: int) -> List[Tuple[int, int]]:
    pairs: List[Tuple[int, int]] = []
    for d in range(len(trace) - 1, -1, -1):
        v, k = trace[d], x - y
        previous = k + 1 if k == -d or (k != d and v[k - 1] < v[k + 1]) else k - 1
        start_x = v[previous]
        start_y = start_x - previous
        while x > start_x and y > start_y:
            x, y = x - 1, y - 1
            pairs.append((x, y))
        x, y = start_x, start_y
    pairs.reverse()
    return pairs


def _brief(entry: Dict[str, Any]) -> Dict[str, Any]:
    return {"seq": entry.get("seq"), "op": entry.get("op"), "member": entry.get("member")}


def compare_call_logs(python: List[Dict[str, Any]], csharp: List[Dict[str, Any]], rules: List[Dict[str, Any]],
                      python_title: str, csharp_title: str,
                      tolerance: float = ARGUMENT_TOLERANCE) -> Dict[str, Any]:
    """Align the two logs on (op, member), find what differs, and hold every difference to the rules."""
    seen = _Normalised()
    py = [_replace_title(e, python_title) for e in python]
    cs = [_replace_title(e, csharp_title) for e in csharp]
    keys_py = [(e["op"], e["member"]) for e in py]
    keys_cs = [(e["op"], e["member"]) for e in cs]
    pairs = align(keys_py, keys_cs)
    if pairs is None:
        return {"phase": "build", "python": len(py), "csharp": len(cs), "aligned": 0, "explained": [],
                "unexplained": [], "rules": [], "normalised": seen.counts, "ok": False,
                "notAligned": f"the two logs are more than {MAX_EDITS} insertions and deletions apart"}
    argued: List[Tuple[Dict[str, Any], Dict[str, Any], List[str]]] = []
    for i, j in pairs:
        differing = _differing_args(py[i], cs[j], tolerance, seen)
        if differing:
            argued.append((py[i], cs[j], differing))
    kept_py, kept_cs = {i for i, _ in pairs}, {j for _, j in pairs}
    py_only = [e for i, e in enumerate(py) if i not in kept_py]
    cs_only = [e for j, e in enumerate(cs) if j not in kept_cs]
    aligned = len(pairs)

    explained: List[Dict[str, Any]] = []
    verdicts: List[Dict[str, Any]] = []
    unseen = _Normalised()                 # a rule's own argument test is not counted as the logs' normalisation

    def mine(entry: Dict[str, Any], spec: Dict[str, Any]) -> bool:
        return entry["op"] == spec["op"] and entry["member"] == spec["member"] and (
            "args" not in spec or _same_value(entry.get("args") or [], spec["args"], tolerance, unseen))

    for rule in rules:
        kind, count, found = rule["kind"], rule["count"], 0
        if kind in ("python-only", "csharp-only"):
            pool = py_only if kind == "python-only" else cs_only
            hits = [e for e in pool if mine(e, rule)][:count]
            for e in hits:
                pool.remove(e)
                explained.append({"rule": rule["id"], kind.split("-")[0]: _brief(e)})
            found = len(hits) + sum(1 for e in pool if mine(e, rule))
        elif kind == "arguments":
            allowed = set(map(str, rule["argIndexes"])) if "argIndexes" in rule else None
            matching = [t for t in argued if mine(t[0], rule) and (allowed is None or set(t[2]) <= allowed)]
            found = len(matching)
            for t in matching[:count]:
                argued.remove(t)
                explained.append({"rule": rule["id"], "python": _brief(t[0]), "csharp": _brief(t[1]),
                                  "differing": t[2]})
        else:
            a, b = rule["python"], rule["csharp"]
            left = [e for e in py_only if mine(e, a)]
            right = [e for e in cs_only if mine(e, b)]
            found = min(len(left), len(right))
            for x, y in list(zip(left, right))[:count]:
                py_only.remove(x)
                cs_only.remove(y)
                explained.append({"rule": rule["id"], "python": _brief(x), "csharp": _brief(y)})
        verdicts.append({"id": rule["id"], "count": count, "found": found, "ok": found == count})

    unexplained = ([{"python": _brief(e)} for e in py_only] + [{"csharp": _brief(e)} for e in cs_only]
                   + [{"python": _brief(a), "csharp": _brief(b), "differing": d} for a, b, d in argued])
    return {"phase": "build", "python": len(py), "csharp": len(cs), "aligned": aligned, "explained": explained,
            "unexplained": unexplained, "rules": verdicts, "normalised": seen.counts,
            "ok": not unexplained and all(v["ok"] for v in verdicts)}


def _equations_differ(a: List[Dict[str, Any]], b: List[Dict[str, Any]], *, after_edit: bool = False) -> List[str]:
    out: List[str] = []
    if len(a) != len(b):
        out.append(f"{len(a)} equations against {len(b)}")
    for i, (x, y) in enumerate(zip(a, b)):
        # The Equation Manager can preserve spaces either side of '=' when the operator enters 40.
        # Match only this literal assignment after the manual edit. Keep both original texts in evidence.
        manual_assignment = after_edit and all(
            re.fullmatch(rf'"{re.escape(TEETH_GLOBAL)}" *= *{TEETH_TO}', row["text"]) for row in (x, y)
        )
        if x["text"] != y["text"] and not manual_assignment:
            spacing = x["text"].replace(" ", "") == y["text"].replace(" ", "")
            out.append(f"equation {i + 1}: {x['text']!r} against {y['text']!r}" + (" (spacing only)" if spacing else ""))
        if not _close(float(x["value"]), float(y["value"]), VALUE_TOLERANCE):
            out.append(f"equation {i + 1} ({x['text']!r}): {x['value']!r} against {y['value']!r}")
    return out


def _features_differ(a: List[Dict[str, Any]], b: List[Dict[str, Any]]) -> List[str]:
    out = [] if len(a) == len(b) else [f"{len(a)} features against {len(b)}"]
    out += [f"feature {i + 1}: {x['name']!r} ({x['type']}) against {y['name']!r} ({y['type']})"
            for i, (x, y) in enumerate(zip(a, b)) if (x["name"], x["type"]) != (y["name"], y["type"])]
    return out


def _sketches_judged(a: List[Dict[str, Any]], b: List[Dict[str, Any]]) -> List[str]:
    out = [f"{side}: {s['name']} is in state {s['status']}, not fully defined"
           for side, sketches in (("python", a), ("csharp", b)) for s in sketches if s["status"] != FULLY_DEFINED]
    if [s["name"] for s in a] != [s["name"] for s in b]:
        out.append(f"sketch names {[s['name'] for s in a]} against {[s['name'] for s in b]}")
    return out


def _edit_problems(edit: Dict[str, Any]) -> List[str]:
    out = []
    if not _close(float(edit["valueRead"]), float(TEETH_TO), VALUE_TOLERANCE):
        out.append(f"{TEETH_GLOBAL} reads {edit['valueRead']!r} after it was set to {TEETH_TO}")
    if not edit["rebuilt"]:
        out.append("the rebuild after the edit failed")
    if edit["featureErrors"]:
        out.append(f"features in error after the edit: {[e['name'] for e in edit['featureErrors']]}")
    out += [f"{s['name']} is in state {s['status']} after the edit" for s in edit["sketches"]
            if s["status"] != FULLY_DEFINED]
    if edit["bodies"] != 1:
        out.append(f"{edit['bodies']} bodies after the edit")
    return out


def judge_timings(python: Dict[str, Any], csharp: Dict[str, Any], csharp_evidence: Dict[str, Any]) -> Dict[str, Any]:
    base_seconds = float(python["buildSeconds"])
    judged = []
    for run in csharp.get("runs", []):
        bridge = float(run["bridgeSeconds"])
        over = bridge > TIME_RATIO * base_seconds or bridge - base_seconds > TIME_EXTRA
        judged.append({"run": run["run"], "bridgeSeconds": bridge, "pythonSeconds": base_seconds,
                       "ratio": round(bridge / base_seconds, 3), "extraSeconds": round(bridge - base_seconds, 3),
                       "stopAndAsk": over})
    return {"python": python, "csharp": csharp, "snippet": csharp_evidence.get("snippet"),
            "thresholds": {"ratio": TIME_RATIO, "extraSeconds": TIME_EXTRA}, "judged": judged,
            "stopAndAsk": any(j["stopAndAsk"] for j in judged)}


def compare(python: Dict[str, Any], csharp: Dict[str, Any], differences: Dict[str, Any],
            volume_tolerance: float = VOLUME_TOLERANCE,
            argument_tolerance: float = ARGUMENT_TOLERANCE) -> Dict[str, Any]:
    """Judge timing as soon as comparable measurements exist. Geometry requires complete evidence on both sides."""
    report: Dict[str, Any] = {
        "schema": REPORT_SCHEMA, "schemaVersion": SCHEMA_VERSION,
        "createdAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "verdict": "incomplete-evidence", "ok": False, "stopAndAsk": None,
        "evidenceProblems": {"python": evidence_problems(python, PYTHON),
                             "csharp": evidence_problems(csharp, CSHARP),
                             "differences": differences_problems(differences)},
        "checks": [], "callLog": None, "timings": None,
    }
    if (not _timing_input_problems(python, PYTHON) and not _timing_input_problems(csharp, CSHARP)
            and python["solidworks"]["revision"] == csharp["solidworks"]["revision"]
            and python["spec"] == csharp["spec"] and python["plan"] == csharp["plan"]
            and python["build"]["trig"] == csharp["build"]["trig"]):
        if not all(r["buildSeconds"] > 0 and r["bridgeSeconds"] > 0 for r in csharp["timings"]["runs"]):
            report["evidenceProblems"]["csharp"].append("a build or bridge timing is below measurement resolution")
        elif all(math.isfinite(r["bridgeSeconds"] / python["timings"]["buildSeconds"]) for r in csharp["timings"]["runs"]):
            report["timings"] = judge_timings(python["timings"], csharp["timings"], csharp)
            report["stopAndAsk"] = report["timings"]["stopAndAsk"]
        else:
            report["evidenceProblems"]["csharp"].append("the bridge/Python timing ratio exceeds the report's range")
    if any(report["evidenceProblems"].values()):
        return report
    checks: List[Dict[str, Any]] = report["checks"]

    def check(identifier: str, problems: List[str], passed: str) -> None:
        checks.append({"id": identifier, "ok": not problems, "detail": "; ".join(problems) if problems else passed})

    check("same-spec", [] if python["spec"] == csharp["spec"] else ["the two builds were of different specs"],
          "one spec")
    check("same-plan", [] if python["plan"] == csharp["plan"]
          else ["the two builds ran different plans"], f"plan {python['plan']['sha256'][:12]}")
    check("same-solidworks", [] if python["solidworks"]["revision"] == csharp["solidworks"]["revision"]
          else [f"revision {python['solidworks']['revision']} against {csharp['solidworks']['revision']}"],
          f"SolidWorks {python['solidworks']['revision']}")
    check("same-trig", [] if python["build"]["trig"] == csharp["build"]["trig"]
          else [f"trig units {python['build']['trig']} against {csharp['build']['trig']}"], python["build"]["trig"])
    check("equations", _equations_differ(python["equations"], csharp["equations"]),
          f"{len(python['equations'])} equations, the same texts and values in order")
    check("features", _features_differ(python["features"], csharp["features"]),
          f"{len(python['features'])} features, the same names and types in order")
    check("feature-errors", [f"{side}: {[e['name'] for e in d['featureErrors']]}" for side, d in
                             (("python", python), ("csharp", csharp)) if d["featureErrors"]], "none in error")
    check("sketches", _sketches_judged(python["sketches"], csharp["sketches"]),
          f"{len(python['sketches'])} sketches, each fully defined on both")
    check("bodies", [f"{python['bodies']} bodies against {csharp['bodies']}"] if python["bodies"] != csharp["bodies"]
          else ([f"{python['bodies']} bodies, not one"] if python["bodies"] != 1 else []), "one body each")
    vp, vc = float(python["volumeMm3"]), float(csharp["volumeMm3"])
    off = abs(vp - vc) / max(abs(vp), abs(vc), 1e-300)
    check("volume", [] if off <= volume_tolerance else [f"{vp!r} mm³ against {vc!r} mm³ ({off:.3e} relative, "
                                                         f"tolerance {volume_tolerance:g})"],
          f"{vp:.6f} mm³ and {vc:.6f} mm³ ({off:.3e} relative)")
    edit_problems = [f"{side}: {x}" for side, d in (("python", python), ("csharp", csharp))
                     for x in _edit_problems(d["teethEdit"])]
    ep, ec = python["teethEdit"], csharp["teethEdit"]
    edit_off = abs(ep["volumeMm3"] - ec["volumeMm3"]) / max(abs(ep["volumeMm3"]), abs(ec["volumeMm3"]), 1e-300)
    if edit_off > volume_tolerance:
        edit_problems.append(f"the volumes after the edit differ by {edit_off:.3e} relative")
    edit_problems += [f"after the edit: {x}" for x in _equations_differ(ep["equations"], ec["equations"], after_edit=True)]
    check("teeth-edit", edit_problems, f"{TEETH_GLOBAL} {TEETH_FROM} -> {TEETH_TO} on both "
                                       f"(python {ep['method']}, csharp {ec['method']}), rebuilt clean, the same "
                                       "equations and volume")
    log = compare_call_logs(python["callLog"]["phases"]["build"], csharp["callLog"]["phases"]["build"],
                            differences["rules"], python["document"]["title"], csharp["document"]["title"],
                            argument_tolerance)
    log["otherPhases"] = {side: {k: len(v) for k, v in d["callLog"]["phases"].items() if k != "build"}
                          for side, d in (("python", python), ("csharp", csharp))}
    report["callLog"] = log
    check("call-log", [] if log["ok"] else ([log["notAligned"]] if "notAligned" in log else [])
          + [f"{len(log['unexplained'])} differences unexplained"]
          + [f"rule {r['id']} expects {r['count']} and found {r['found']}" for r in log["rules"] if not r["ok"]],
          f"{log['aligned']} entries aligned, {len(log['explained'])} differences explained")
    report["ok"] = all(c["ok"] for c in checks)
    report["verdict"] = "equivalent" if report["ok"] else "not-equivalent"
    return report


# -- files ----------------------------------------------------------------------------------------------------------


def _load(path: str) -> Tuple[Any, str]:
    with open(path, "rb") as handle:
        raw = handle.read()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


def write_new(path: str, data: Dict[str, Any]) -> None:
    """Write ``data`` (redacted) as JSON to a file that must not exist yet."""
    text = json.dumps(redact(data), indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    with open(path, "x", encoding="utf-8") as handle:
        handle.write(text)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Compare M0's Python reference build with the C# trial build.")
    parser.add_argument("python_evidence")
    parser.add_argument("csharp_evidence")
    parser.add_argument("--differences", required=True, help="the documented call-log differences (JSON)")
    parser.add_argument("--out", required=True, help="the report to write; must not exist")
    parser.add_argument("--volume-tolerance", type=float, default=VOLUME_TOLERANCE)
    parser.add_argument("--argument-tolerance", type=float, default=ARGUMENT_TOLERANCE)
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return EXIT_USAGE
    if os.path.exists(args.out):
        print("The report's path is taken; nothing was written (a report is never written over another).")
        return EXIT_USAGE
    try:
        (python, py_sha), (csharp, cs_sha), (diffs, diff_sha) = (_load(args.python_evidence),
                                                                 _load(args.csharp_evidence), _load(args.differences))
    except (OSError, ValueError) as exc:
        print(f"An input could not be read as JSON: {type(exc).__name__}.")
        return EXIT_FAILED
    report = compare(python, csharp, diffs, args.volume_tolerance, args.argument_tolerance)
    report["inputs"] = {
        "python": {"sha256": py_sha, "side": (python or {}).get("side") if isinstance(python, dict) else None,
                   "revision": ((python or {}).get("solidworks") or {}).get("revision") if isinstance(python, dict)
                   else None},
        "csharp": {"sha256": cs_sha, "side": (csharp or {}).get("side") if isinstance(csharp, dict) else None,
                   "revision": ((csharp or {}).get("solidworks") or {}).get("revision") if isinstance(csharp, dict)
                   else None},
        "differences": {"sha256": diff_sha, "rules": len(diffs.get("rules") or []) if isinstance(diffs, dict) else 0},
    }
    write_new(args.out, report)
    print(f"verdict {report['verdict']}; stop and ask: {report['stopAndAsk']}")
    for side, problems in report["evidenceProblems"].items():
        for problem in problems:
            print(f"  {side}: {redact(problem)}")
    for c in report["checks"]:
        print(f"  {'ok  ' if c['ok'] else 'FAIL'} {c['id']}: {redact(c['detail'])}")
    if not report["ok"]:
        return EXIT_FAILED
    return EXIT_ASK if report["stopAndAsk"] else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
