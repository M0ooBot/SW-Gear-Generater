r"""An independent audit of one formal M1 case on SOLIDWORKS 2026 (PLAN-MCP §2.7 guards 1 and 4, §5 M1), made again
from the private canonical records and written as a sanitized report. Offline: no SolidWorks, no COM, no SW-Agent
service. It reads only what is named on its command line and writes one new file.

    # from the private records (WSL or Windows; nothing is sent anywhere)
    python probe/csharp/m1_verified_cases.py extract --fixture spur_involute \
        --production PRODUCTION_DIR --isolated ISOLATED_DIR \
        --python-reference REFERENCE_EVIDENCE --differences probe/results/csharp/m1/call-differences-34.json \
        [--staged-root STAGED_ROOT] [--sw-agent-data SW_AGENT_DATA] [--ignore FILE_NAME ...] --out NEW.json

    # without the private records: the committed report against what this repository holds
    python probe/csharp/m1_verified_cases.py verify [REPORT.json]

PRODUCTION_DIR is the folder of the separate production ``part.build`` + ``part.read`` run of the fixture's job
(``parts_qualification.py live``). ISOLATED_DIR is the folder of the DEV-ONLY isolated-edit run
(``qualification/isolated_edit.py live``): the unchanged production entry, then "No. of Teeth" + 15 in the same
gate-made part, in one isolated change, and a separate production ``part.read`` after it. It also holds that run's
C# evidence (``m1-csharp-ingate-*``), its isolated-edit evidence (``m1-isoedit-*``), the comparison the coordinator
made (``independent-comparison.json``) and the production run's observations copied beside it
(``baseline-observations.json``). REFERENCE_EVIDENCE is the Python reference evidence of the same fixture (a
``gear-generator/m1-part-evidence`` file, side ``python-reference``); its bytes must match the evidence
committed under ``probe/results/csharp/m1/sw2026/reference``. STAGED_ROOT is the folder SW-Agent was told to load the
two development packages from (``production`` and ``isolated`` under it). SW_AGENT_DATA is the SW-Agent data folder
the run used (its ``settings.json`` and ``changes``). Each folder must hold exactly its expected files; anything else
is refused unless named with ``--ignore`` (and then only counted, never read).

What is checked, each as one entry of ``checks`` (``ok`` true or false, never left out)
-----------------------------------------------------------------------------------------
* **Inputs.** The sha256 of every canonical file, by role. The Python reference matches the committed reference index and gzip. The differences file passes ``m1_calllog.differences_problems`` and is for the
  revision both sides ran on.
* **Fixture.** The committed fixture's job (canonical sha256), trace (bytes) and plan digest are those every evidence
  file names. Both submitted jobs are that job except for their request keys, which differ from each other.
* **Staged packages.** The two packages' before-run file hashes match across both runs and the C# evidence. The isolated writer
  marked the packages unchanged during the run; the legacy record retains only the before-run hashes. The production and development packages
  hold byte-identical worker and jobs DLLs. With ``--staged-root``, the files on disk now hash the same. With
  ``--sw-agent-data``, SW-Agent's ``developmentExtensions`` name exactly those two folders.
* **Observations.** Around each separate ``part.read``: two ``sw_query`` observations, in job-id order before and after
  the read, of the part the change made (its ``documentRef``) in the state the change left (its ``stamp``), with one
  ``stateToken``, configuration and save flag. ``baseline-observations.json`` is the production pair, unchanged.
* **Evidence made again.** ``parts_qualification.csharp_evidence`` on the raw receipts gives the recorded C# evidence,
  except its clock (``createdAt``), the tool's own provenance (``tool``), the timings the live driver added
  (``timings``) and which Python made the fixture's job again (``fixture.regeneration``). Each of those is reported.
  The recorded build log is the isolated receipt's, refiled under ``build``, with the worker's label kept as ``step``.
* **Comparison made again.** ``parts_qualification.compare_evidence`` on the canonical Python reference, the recorded C#
  evidence and the differences file gives the recorded ``independent-comparison.json`` byte for byte.
* **Guard 1, strict.** ``m1_calllog.compare_case``, unchanged, over each C# build log (the isolated change's and the
  production change's) against the reference's build phase. It is reached through an adapter, because that script
  takes M0-format inputs: the reference is relabelled ``gear-generator/m0-evidence`` (its fields are what the script
  reads), and each receipt's ``outcome.result`` becomes a ``full.json`` beside its ``job.json``. Nothing else is
  changed. The two C# build logs are also held equal to each other, entry for entry, with the document title and
  the per-call milliseconds set aside.
* **Signed zeros.** Every file is read again with each integer token ``-0`` kept as its own type, so a C# ``-0``
  (System.Text.Json's form of -0.0) cannot pass as ``0``. Every negative zero in every file is counted by role.
* **Per-operation counts.** The plan's ops by kind. The build phases' calls by (op, member) on both sides, with every
  difference in count accounted for by the differences file's rules. The read phases' calls by member, counted
  and not diffed.
* **Cleanup (with ``--sw-agent-data``).** Every ``sw_cleanup_change`` record aimed at either build's change: its
  route, stages, outcome, error, whether the act was dispatched and whether the write completed.

What is published
-----------------
Exact numbers as JSON numbers (shortest repr; nothing rounded), the rounded figures the comparison's own detail
sentences display (kept as text, marked ``display``), and the checks. No change id, job id, request key, session
label or id, documentRef, stateToken, artifact or backup reference, grant, path, file name of a private record,
process id, user, device or host name, or document title. The two C# parts are named by role (``<production part>``,
``<isolated part>``), and the Python reference's part ``<python part>``. :func:`private_problems` refuses a report
that holds any value collected from the private records' identity fields, or anything that looks like one.

Exit codes: 0 written (or verified) and every check passed; 1 written but a check failed (or verification found a
problem); 2 a wrong command line, unreadable or unexpected inputs, or a privacy failure (nothing written).
Deterministic (no clock); a new file only.
"""

from __future__ import annotations

import argparse
import collections
import copy
import gzip
import hashlib
import importlib.util
import json
import math
import os
import re
import sys
import tempfile
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SCHEMA = "gear-generator/m1-verified-case"
SCHEMA_VERSION = 1
REFERENCE_DIR = os.path.join(REPO, "probe", "results", "csharp", "m1", "sw2026", "reference")
DIFFERENCES = os.path.join(REPO, "probe", "results", "csharp", "m1", "call-differences-34.json")
ARCHIVED_DIFFERENCES = os.path.join(os.path.dirname(DIFFERENCES), "archive", "call-differences-34-3fcfb341.json")
QUALIFIED_DIR = os.path.join(REPO, "probe", "results", "csharp", "m1", "sw2026", "qualified")
FIXTURES_DIR = os.path.join(REPO, "tests", "fixtures", "jobs", "m1")
EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2

# Fields the evidence regeneration may differ in, and why (each is reported, never hidden).
REGENERATION_EXEMPT = {
    "createdAt": "the writer's clock",
    "tool": "the writer's own provenance: the checkout's HEAD and source hashes when it ran",
    "timings": "the live driver adds the isolated change's and the read's client times; the offline command cannot",
    "fixture": "fixture.regeneration only: which Python made the fixture's job again, and how near it came",
}
ROLE_TITLES = {"python": "<python part>", "production": "<production part>", "isolated": "<isolated part>"}


def _load(name: str, file: str) -> Any:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


class Refused(ValueError):
    pass


# -- reading ---------------------------------------------------------------------------------------------------------


class NegativeZeroInt(int):
    """An integer token ``-0``: equal to 0, but kept apart so a C# negative zero is not lost on reading."""


def _raw(path: str) -> bytes:
    with open(path, "rb") as handle:
        return handle.read()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json(data: bytes) -> Any:
    return json.loads(data.decode("utf-8-sig"))


def _json_zeros(data: bytes) -> Any:
    return json.loads(data.decode("utf-8-sig"), parse_int=lambda s: NegativeZeroInt(0) if s == "-0" else int(s))


def negative_zeros(value: Any, at: str = "$") -> List[Tuple[str, str]]:
    """Every negative zero in ``value`` read by :func:`_json_zeros`: a float -0.0, or an integer token ``-0``."""
    out: List[Tuple[str, str]] = []
    if isinstance(value, NegativeZeroInt):
        out.append((at, "-0"))
    elif isinstance(value, float) and value == 0.0 and math.copysign(1.0, value) < 0:
        out.append((at, "-0.0"))
    elif isinstance(value, dict):
        for k, v in value.items():
            out += negative_zeros(v, f"{at}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            out += negative_zeros(v, f"{at}[{i}]")
    return out


# The roles each folder must hold, by file-name pattern (one file each).
PRODUCTION_ROLES = {
    "job": r".+\.job\.json", "build": r".+\.build\.receipt\.json", "read": r".+\.read\.receipt\.json",
    "observe1": r".+\.read\.observe-1\.json", "observe2": r".+\.read\.observe-2\.json",
    "stagedBefore": r".+\.staged-before\.json", "timing": r".+\.timing\.json",
}
ISOLATED_ROLES = {
    "job": r".+\.job\.json", "isolated": r".+\.isolated\.receipt\.json", "read": r".+\.read\.receipt\.json",
    "observe1": r".+\.read\.observe-1\.json", "observe2": r".+\.read\.observe-2\.json",
    "staged": r".+\.staged\.json", "timing": r".+\.timing\.json",
    "baselineObservations": r"baseline-observations\.json", "comparison": r"independent-comparison\.json",
    "csharpEvidence": r"m1-csharp-ingate-.+\.json", "isoeditEvidence": r"m1-isoedit-.+\.json",
}


def roles_of(folder: str, roles: Dict[str, str], ignore: Sequence[str], what: str) -> Tuple[Dict[str, str], int]:
    """Each role's file in ``folder``; refuses a role with no file or with two, and any file no role takes and
    ``ignore`` does not name. Returns the paths and how many named files were ignored."""
    names = sorted(n for n in os.listdir(folder) if os.path.isfile(os.path.join(folder, n)))
    found: Dict[str, str] = {}
    ignored = 0
    for name in names:
        hits = [r for r, pattern in roles.items() if re.fullmatch(pattern, name)]
        if name in ignore:
            ignored += 1
            continue
        if len(hits) != 1:
            raise Refused(f"the {what} folder holds a file no single role takes; name it with --ignore if it is not "
                          "part of the case")
        if hits[0] in found:
            raise Refused(f"the {what} folder holds two files for the role {hits[0]}")
        found[hits[0]] = os.path.join(folder, name)
    missing = sorted(set(roles) - set(found))
    if missing:
        raise Refused(f"the {what} folder lacks {', '.join(missing)}")
    return found, ignored


# -- small helpers ---------------------------------------------------------------------------------------------------


def ulps(a: float, b: float) -> Optional[int]:
    """How many representable doubles apart ``a`` and ``b`` are (None for a sign change or more than 2**20)."""
    a, b = float(a), float(b)
    if a == b:
        return 0
    if (a < 0) != (b < 0) or not (math.isfinite(a) and math.isfinite(b)):
        return None
    lo, hi, steps = min(a, b), max(a, b), 0
    while lo < hi and steps <= 1 << 20:
        lo, steps = math.nextafter(lo, math.inf), steps + 1
    return steps if lo == hi else None


def relative(a: float, b: float) -> float:
    return abs(a - b) / max(abs(a), abs(b), 1.0)


def check(checks: List[Dict[str, Any]], cid: str, ok: bool, detail: str) -> bool:
    checks.append({"id": cid, "ok": bool(ok), "detail": detail})
    return bool(ok)


def _outcome(receipt: Dict[str, Any]) -> Dict[str, Any]:
    return receipt["outcome"] if isinstance(receipt.get("outcome"), dict) else receipt


def _ulid_order(ids: Sequence[str]) -> bool:
    """Job ids are ULIDs: in Crockford base 32 their text sorts as their creation time."""
    return all(isinstance(i, str) and re.fullmatch(r"j_[0-7][0-9A-HJKMNP-TV-Z]{25}", i) for i in ids) \
        and list(ids) == sorted(ids) and len(set(ids)) == len(ids)


def _no_timing(entries: Sequence[Dict[str, Any]], title: str) -> List[Dict[str, Any]]:
    text = json.dumps([{k: v for k, v in e.items() if k != "ms"} for e in entries], ensure_ascii=False)
    return json.loads(text.replace(json.dumps(title)[1:-1], "<document>"))


def _counts(entries: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    c = collections.Counter(f"{e.get('op')} {e.get('member')}" for e in entries)
    return dict(sorted(c.items()))


# -- the parts of the audit ------------------------------------------------------------------------------------------


def _staged(prod_before: Dict[str, Any], iso_after: Dict[str, Any], evidence: Dict[str, Any],
            staged_root: Optional[str], settings: Optional[Dict[str, Any]], pq: Any,
            checks: List[Dict[str, Any]]) -> Dict[str, Any]:
    def files(record: Dict[str, Any]) -> Dict[str, Dict[str, str]]:
        return {k: dict(v.get("files") or {}) for k, v in (record.get("packages") or {}).items()}

    before, isolated, inside = files(prod_before), files(iso_after), files((evidence.get("tool") or {}).get("staged") or {})
    check(checks, "staged-recorded-equal", bool(before) and before == isolated == inside,
          "the before-run package hashes match across both runs and the C# evidence" if before and before == isolated == inside
          else "the recorded package hashes differ")
    unchanged = all(p.get("unchangedDuringRun") is True for p in (iso_after.get("packages") or {}).values())
    check(checks, "staged-unchanged-during-run", unchanged and iso_after.get("verified") is True
          and not iso_after.get("problems"), "the isolated writer marked every package unchanged during the run; "
          "the record retains only the before-run hashes")
    prod, dev = before.get("gear-generator", {}), before.get("gear-generator-isoedit", {})
    shared = all(prod.get(f) and prod.get(f) == dev.get(f) for f in pq.SHARED_WORKER_FILES)
    check(checks, "staged-shared-dlls", shared,
          "the development package holds the production package's GearGenerator.Worker.dll and GearGenerator.Jobs.dll "
          "byte for byte" if shared else "the two packages' shared DLLs differ")
    out: Dict[str, Any] = {"packages": {k: {"manifest": (prod_before["packages"][k].get("manifest")),
                                            "files": v} for k, v in sorted(before.items())},
                           "limit": "The legacy staged records retain no after-run hashes. Development receipts "
                                    "do not identify the bytes loaded by the worker."}
    if staged_root is not None:
        disk = {"gear-generator": pq.package_hashes(os.path.join(staged_root, "production")),
                "gear-generator-isoedit": pq.package_hashes(os.path.join(staged_root, "isolated"))}
        disk_files = {k: dict(v.get("files") or {}) for k, v in disk.items()}
        out["onDiskAtAudit"] = disk_files == before
        check(checks, "staged-on-disk", disk_files == before,
              "the staged folders hash now as recorded" if disk_files == before else "the staged folders hash otherwise "
              "now than recorded")
    if settings is not None:
        dev_ext = settings.get("developmentExtensions") or {}

        def tail(p: str) -> List[str]:
            return [x for x in re.split(r"[\\/]+", str(p)) if x][-2:]

        root = os.path.basename(os.path.normpath(staged_root)) if staged_root else None
        named = {"gear-generator": tail(dev_ext.get("gear-generator", "")),
                 "gear-generator-isoedit": tail(dev_ext.get("gear-generator-isoedit", ""))}
        ok = set(dev_ext) == {"gear-generator", "gear-generator-isoedit"} and root is not None \
            and named == {"gear-generator": [root, "production"], "gear-generator-isoedit": [root, "isolated"]}
        out["swAgentLoadsFromHashedFolders"] = ok
        check(checks, "staged-are-what-sw-agent-loads", ok,
              "SW-Agent's development extensions are exactly these two hashed folders" if ok else
              "SW-Agent's development extensions are not the hashed folders (or --staged-root was not given)")
    return out


def _observations(name: str, build_receipt: Dict[str, Any], read_receipt: Dict[str, Any], o1: Dict[str, Any],
                  o2: Dict[str, Any], checks: List[Dict[str, Any]]) -> Dict[str, Any]:
    left = _outcome(build_receipt).get("document") or {}
    obs = [(_outcome(o).get("observation") or {}) for o in (o1, o2)]
    order = _ulid_order([o1.get("id"), read_receipt.get("id"), o2.get("id")])
    same_doc = all(o.get("documentRef") == left.get("documentRef") and o.get("documentRef") for o in obs)
    same_state = obs[0].get("stateToken") == obs[1].get("stateToken") and bool(obs[0].get("stateToken"))
    stamps = [o.get("stamp") for o in obs]
    as_left = all(s == left.get("stamp") for s in stamps) and isinstance(left.get("stamp"), int)
    flags = all(o.get("dirty") == left.get("dirty") and o.get("configuration") == left.get("configuration")
                for o in obs)
    queried = all(_outcome(o).get("ok") is True and o.get("operation") == "runQuery" and o.get("changeId") is None
                  for o in (o1, o2))
    ok = order and same_doc and same_state and as_left and flags and queried
    check(checks, f"observations-{name}", ok,
          f"the {name} read was observed before and after, in job-id order, on the part the change made, at the "
          "stamp it left, with one state token, configuration and save flag" if ok else
          f"the {name} read's observations do not tie it to the part the change left")
    return {"dirty": [o.get("dirty") for o in obs],
            "configuration": [o.get("configuration") for o in obs], "sameDocument": same_doc,
            "sameStateToken": same_state, "orderedBeforeReadAfter": order, "observedAsLeft": as_left,
            "observationsWereReadOnlyQueries": queried}


def _measures(m: Dict[str, Any]) -> Dict[str, Any]:
    return {"equations": len(m.get("equations") or []), "features": len(m.get("features") or []),
            "topLevelFeatures": len(m.get("featureStates") or []),
            "sketches": [[s["name"], s["status"]] for s in m.get("sketches") or []],
            "bodies": m.get("bodies"), "volumeMm3": m.get("volumeMm3"), "featureErrors": len(m.get("featureErrors")
                                                                                              or []),
            "saveFlag": m.get("saveFlag"), "rebuildStatus": m.get("rebuildStatus")}


def _equation_bits(a: Sequence[Dict[str, Any]], b: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    texts = [e.get("text") for e in a] == [e.get("text") for e in b]
    pairs = list(zip([e.get("value") for e in a], [e.get("value") for e in b]))
    same_bits = sum(1 for x, y in pairs if isinstance(x, float) and isinstance(y, float)
                    and x == y and math.copysign(1, x) == math.copysign(1, y)
                    or (not isinstance(x, float) and x == y and type(x) is type(y)))
    worst = max((ulps(x, y) or 0 for x, y in pairs if isinstance(x, (int, float)) and isinstance(y, (int, float))),
                default=0)
    return {"count": [len(a), len(b)], "textsEqualInOrder": texts, "valuesBitIdentical": same_bits,
            "valuesCompared": len(pairs), "largestUlps": worst}


def _side_by_side(py: Dict[str, Any], cs: Dict[str, Any]) -> Dict[str, Any]:
    pv, cv = py.get("volumeMm3"), cs.get("volumeMm3")

    def held(states: Any) -> List[List[Any]]:
        return [[s.get("name"), s.get("type"), s.get("code")] for s in states or []]

    def flags(states: Any) -> Dict[str, int]:
        return dict(sorted(collections.Counter(str(s.get("warning")).lower() for s in states or []).items()))

    return {"python": _measures(py), "csharp": _measures(cs),
            "equations": _equation_bits(py.get("equations") or [], cs.get("equations") or []),
            "featuresEqualInOrder": py.get("features") == cs.get("features"),
            "featureStatesNameTypeCodeEqualInOrder": held(py.get("featureStates")) == held(cs.get("featureStates")),
            "featureStateWarningFlags": {"python": flags(py.get("featureStates")),
                                         "csharp": flags(cs.get("featureStates"))},
            "volume": {"python": pv, "csharp": cv, "relative": relative(pv, cv), "ulps": ulps(pv, cv),
                       "bitIdentical": pv == cv}}


def _warning_outs(entries: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    """What SolidWorks put in GetErrorCode2's by-reference warning flag, as the Python log recorded it."""
    c = collections.Counter(str((e.get("out") or {}).get("0")).lower() for e in entries
                            if e.get("member") == "GetErrorCode2")
    return dict(sorted(c.items()))


def _call_log(fixture: str, ref: Dict[str, Any], jobs: Dict[str, Dict[str, Any]],
              receipts: Dict[str, Dict[str, Any]], differences: Dict[str, Any], g1: Any,
              checks: List[Dict[str, Any]]) -> Dict[str, Any]:
    """m1_calllog.compare_case, unchanged, over each C# build log, through the adapter the docstring describes."""
    out: Dict[str, Any] = {"adapter": "reference relabelled gear-generator/m0-evidence; receipt outcome.result as "
                                      "full.json beside the submitted job.json; changeId and paths not carried",
                           "cases": {}}
    with tempfile.TemporaryDirectory(prefix="m1-verified-") as tmp:
        ref_path = os.path.join(tmp, "reference.json")
        with open(ref_path, "w", encoding="utf-8") as handle:
            json.dump(dict(ref, schema="gear-generator/m0-evidence"), handle)
        for role in ("isolated", "production"):
            folder = os.path.join(tmp, role)
            os.mkdir(folder)
            with open(os.path.join(folder, "job.json"), "w", encoding="utf-8") as handle:
                json.dump(jobs[role], handle)
            with open(os.path.join(folder, "full.json"), "w", encoding="utf-8") as handle:
                json.dump({"result": _outcome(receipts[role])["result"], "changeId": None,
                           "extension": {"development": True}}, handle)
            case = g1.compare_case(fixture, folder, ref_path, differences)
            kept = {k: case[k] for k in ("verdict", "counts", "argumentTolerance", "normalised", "strict", "phases",
                                         "rules", "explained", "outOfScope", "unexplained", "namedFaults",
                                         "faultStatus", "notes", "atM0ArgumentTolerance", "problems")}
            kept["identities"] = {"python": {"titleAt": case["identities"]["python"]["titleAt"],
                                             "placeholders": case["identities"]["python"]["placeholders"]},
                                  "csharp": {"titleAt": case["identities"]["csharp"]["titleAt"],
                                             "placeholders": case["identities"]["csharp"]["placeholders"]}}
            out["cases"][role] = kept
            check(checks, f"guard1-strict-{role}", case["verdict"] == "explained" and not case["unexplained"]
                  and not case["problems"],
                  f"the {role} change's build log against the reference's build phase: {case['counts']['aligned']} "
                  f"aligned, {case['counts']['explained']} explained by rule, {case['counts']['unexplained']} "
                  f"unexplained, {case['strict']['differencesFound']} strict differences")
    a = _outcome(receipts["isolated"])["result"]
    b = _outcome(receipts["production"])["result"]
    same = _no_timing(a["callLog"]["entries"], a["document"]["title"]) == \
        _no_timing(b["callLog"]["entries"], b["document"]["title"])
    out["csharpLogsEqual"] = same
    check(checks, "guard1-csharp-runs-agree", same,
          "the isolated and production changes' build logs are the same entry for entry, the title and milliseconds "
          "set aside" if same else "the two C# build logs differ")
    return out


def _per_operation(job: Dict[str, Any], ref: Dict[str, Any], cs_result: Dict[str, Any], evidence: Dict[str, Any],
                   differences: Dict[str, Any], g1: Any, checks: List[Dict[str, Any]]) -> Dict[str, Any]:
    plan = dict(sorted(collections.Counter(op["op"] for op in job["plan"]["ops"]).items()))
    py_build = _counts(ref["callLog"]["phases"]["build"])
    cs_build = _counts(cs_result["callLog"]["entries"])
    rule_py: collections.Counter = collections.Counter()
    rule_cs: collections.Counter = collections.Counter()
    for rule in g1.rules_for(differences, evidence["fixture"]["name"]):
        for side, counter in (("python", rule_py), ("csharp", rule_cs)):
            if side in g1._sides(rule):  # noqa: SLF001
                spec = rule if rule["kind"] in ("python-only", "csharp-only") else rule[side]
                counter[f"{spec['op']} {spec['member']}"] += rule.get("count", 1)
    keys = sorted(set(py_build) | set(cs_build))
    differing = {k: [py_build.get(k, 0), cs_build.get(k, 0)] for k in keys if py_build.get(k, 0) != cs_build.get(k, 0)}
    accounted = all(py_build.get(k, 0) - rule_py.get(k, 0) == cs_build.get(k, 0) - rule_cs.get(k, 0) for k in keys)
    check(checks, "per-operation-accounted", accounted,
          f"{len(keys)} (op, member) kinds in the two build phases; every difference in count is a rule's entry"
          if accounted else "a difference in call counts is not a rule's entry")
    phases = ref["callLog"]["phases"]
    cs_phases = evidence["callLog"]["phases"]
    return {"planOps": plan, "planOpCount": len(job["plan"]["ops"]),
            "build": {"python": py_build, "csharp": cs_build, "differing": differing,
                      "ruleEntries": {"python": dict(sorted(rule_py.items())), "csharp": dict(sorted(rule_cs.items()))},
                      "accountedForByRules": accounted},
            "notDiffed": {
                "pythonReadback": _counts(phases["readback"]), "csharpBuildRead": _counts(cs_phases["readback"]),
                "pythonEdit": _counts(phases["edit"]), "csharpEdit": "not logged: the in-gate edit's calls are in no "
                                                                     "call log",
                "pythonEditRead": _counts(phases["editread"]), "csharpEditRead": _counts(cs_phases["editread"])},
            "phaseSizes": {"python": {k: len(v) for k, v in phases.items()},
                           "csharp": {k: len(v) for k, v in cs_phases.items()}}}


def _cleanup(data_dir: str, builds: Dict[str, Dict[str, Any]], checks: List[Dict[str, Any]]) -> Dict[str, Any]:
    folder = os.path.join(data_dir, "changes")
    records = []
    for name in sorted(os.listdir(folder)):
        if name.endswith(".json"):
            records.append(_json(_raw(os.path.join(folder, name))))
    by_change = {role: _outcome(r).get("changeId") for role, r in builds.items()}
    known = set(by_change.values())
    tools = collections.Counter(r.get("tool") for r in records)
    out: Dict[str, Any] = {"changeRecords": len(records), "byTool": dict(sorted(tools.items())), "attempts": {}}
    build_clients = {role: (next((r for r in records if r.get("id") == c), {}).get("owner") or {}).get("client")
                     for role, c in by_change.items()}
    for role, change in by_change.items():
        rows = []
        for r in records:
            if r.get("tool") != "sw_cleanup_change" or ((r.get("request") or {}).get("original") or {}).get(
                    "changeId") != change:
                continue
            rep = r.get("report") or {}
            diag = rep.get("diagnostic") or {}
            rows.append({
                "route": ((r.get("approval") or {}).get("plan") or {}).get("route") or diag.get("attemptedRoute"),
                "recoveryGuarantee": ((r.get("approval") or {}).get("plan") or {}).get("recoveryGuarantee"),
                "stages": [s.get("stage") for s in r.get("stages") or []],
                "stoppedAtStage": rep.get("stage"), "outcome": r.get("outcome"),
                "actDispatched": rep.get("actDispatched"), "requestedWriteCompleted": rep.get("requestedWriteCompleted"),
                "error": {"code": (rep.get("error") or {}).get("code"),
                          "message": (rep.get("error") or {}).get("message")},
                "approvalCouldProceed": diag.get("approvalCouldProceed"),
                "release": diag.get("release"), "revision": diag.get("revision"),
                "requestedBySameClientAsBuild": (r.get("owner") or {}).get("client") == build_clients[role]})
        out["attempts"][role] = rows
    other = [r for r in records if r.get("id") not in known and r.get("tool") != "sw_cleanup_change"]
    out["otherChanges"] = len(other)
    prod = out["attempts"].get("production") or []
    refused = len(prod) == 1 and prod[0]["outcome"] == "failed" and prod[0]["actDispatched"] is False \
        and prod[0]["requestedWriteCompleted"] is False and prod[0]["stoppedAtStage"] == "backup"
    check(checks, "cleanup-recorded", refused and not (out["attempts"].get("isolated") or []),
          "the one cleanup on record (the production part) was refused at its backup stage before the act was "
          "dispatched; none was asked for the isolated part" if refused else "the cleanup records are not as reported")
    return out


# -- the report ------------------------------------------------------------------------------------------------------


def extract(args: argparse.Namespace) -> Tuple[Dict[str, Any], Set[str]]:
    pq = _load("parts_qualification", "parts_qualification.py")
    g1 = _load("m1_calllog", "m1_calllog.py")
    ignore = list(args.ignore or [])
    prod_files, prod_ignored = roles_of(args.production, PRODUCTION_ROLES, ignore, "production")
    iso_files, iso_ignored = roles_of(args.isolated, ISOLATED_ROLES, ignore, "isolated")
    raw: Dict[str, bytes] = {}
    for role, path in prod_files.items():
        raw[f"production.{role}"] = _raw(path)
    for role, path in iso_files.items():
        raw[f"isolated.{role}"] = _raw(path)
    raw["pythonReference"] = _raw(args.python_reference)
    raw["differences"] = _raw(args.differences)
    data = {k: _json(v) for k, v in raw.items()}
    zeros = {k: negative_zeros(_json_zeros(v)) for k, v in raw.items()}
    checks: List[Dict[str, Any]] = []

    # Private values the report must never hold: collected from every identity field the records carry.
    secrets: Set[str] = set()
    _collect_secrets(data, secrets)
    for path in list(prod_files.values()) + list(iso_files.values()) + [args.python_reference]:
        secrets.add(os.path.abspath(path))
        stem = os.path.basename(path)
        if re.search(r"gj-|-p\d+-", stem):      # a request key or a writer's process id and clock in the name
            secrets.add(stem)
    for folder in (args.production, args.isolated, args.staged_root, args.sw_agent_data):
        if folder:
            secrets.add(os.path.basename(os.path.normpath(folder)))
    secrets |= _user_names(list(prod_files.values()) + [args.python_reference, args.production, args.isolated]
                           + [p for p in (args.staged_root, args.sw_agent_data) if p])

    ref, diff = data["pythonReference"], data["differences"]
    evidence, comparison = data["isolated.csharpEvidence"], data["isolated.comparison"]
    isoedit = data["isolated.isoeditEvidence"]
    fixture = pq.load_fixture(args.fixture, args.fixtures_dir)

    # Inputs: the reference is the committed one; the differences file is valid and for this revision.
    index = _json(_raw(os.path.join(REFERENCE_DIR, "index.json")))
    entry = next((r for r in index["references"] if r["fixture"] == args.fixture), None)
    committed_plain = gzip.decompress(_raw(os.path.join(REFERENCE_DIR, f"{args.fixture}.json.gz")))
    ref_sha = _sha(raw["pythonReference"])
    check(checks, "reference-is-committed", entry is not None and entry["file"]["json"]["sha256"] == ref_sha
          and _sha(committed_plain) == ref_sha,
          "the Python reference is byte for byte the committed sw2026 reference (index and gzip)")
    problems = g1.differences_problems(diff)
    revision = ref["solidworks"]["revision"]
    check(checks, "differences-valid", not problems and diff.get("solidworksRevision") == revision
          == evidence["solidworks"]["revision"], f"differences file valid, for SolidWorks {diff.get('solidworksRevision')}")

    # Fixture identities.
    job_sha = pq.canonical_sha256(fixture.job)
    trace_sha = _sha(_raw(os.path.join(args.fixtures_dir, f"{args.fixture}.trace.json")))
    plan_sha = pq.compare.plan_digest(fixture.plan.ops)
    named = [(d.get("fixture") or {}) for d in (ref, evidence, isoedit)]
    ok = all(n.get("jobSha256") == job_sha and n.get("traceSha256") == trace_sha and n.get("planSha256") == plan_sha
             for n in named) and all((d.get("plan") or {}).get("sha256") == plan_sha for d in (ref, evidence, isoedit))
    check(checks, "fixture-identities", ok, f"job {job_sha[:12]}, trace {trace_sha[:12]}, plan {plan_sha[:12]} "
                                            f"({len(fixture.plan.ops)} ops) on every evidence file")
    jobs = {"production": data["production.job"], "isolated": data["isolated.job"]}
    same = all(dict(j, requestKey="") == dict(fixture.job, requestKey="") for j in jobs.values())
    distinct = jobs["production"]["requestKey"] != jobs["isolated"]["requestKey"]
    check(checks, "jobs-are-the-fixture", same and distinct and all(
        g1.progress.job_plan_digest(j) == plan_sha for j in jobs.values()),
        "both submitted jobs are the committed fixture's job but for their own, different request keys")

    # Staged packages.
    settings = None
    if args.sw_agent_data:
        settings = _json(_raw(os.path.join(args.sw_agent_data, "settings.json")))
        _collect_secrets(settings, secrets)
    staged = _staged(data["production.stagedBefore"], data["isolated.staged"], evidence, args.staged_root, settings,
                     pq, checks)

    # Observations around each separate read.
    receipts = {"production": data["production.build"], "isolated": data["isolated.isolated"]}
    observations = {
        "production": _observations("production", receipts["production"], data["production.read"],
                                    data["production.observe1"], data["production.observe2"], checks),
        "isolated": _observations("isolated", receipts["isolated"], data["isolated.read"],
                                  data["isolated.observe1"], data["isolated.observe2"], checks)}
    copy_ok = data["isolated.baselineObservations"] == [data["production.observe1"], data["production.observe2"]]
    check(checks, "baseline-observations-copy", copy_ok,
          "the corroboration record contains the production read's two observations, unchanged")
    observations["isolated"]["noObservationBeforeEdit"] = (
        "the isolated part was made and edited inside one change, so no read or observation of it before the edit "
        "exists; its baseline is the build's own read in that change, corroborated by the production part")

    # Evidence made again from the raw receipts.
    pq_receipts = (data["isolated.isolated"], None, data["isolated.read"])
    extra = {"wholes": {"build": None, "read": None, "editRead": None}, "observations": None,
             "edit_observations": [data["isolated.observe1"], data["isolated.observe2"]],
             "edit_write": None, "edit_request": None, "staged": data["isolated.staged"],
             "corroboration": {"job": data["production.job"], "build": data["production.build"],
                               "read": data["production.read"], "wholes": {"build": None, "read": None},
                               "observations": [data["production.observe1"], data["production.observe2"]]}}
    edit = pq.edit_target(fixture, None, None)
    regenerated = pq.scrub(pq.csharp_evidence(fixture, data["isolated.job"], *pq_receipts, edit=edit,
                                              method=pq.EDIT_IN_GATE, attested=False, timings={}, **extra))
    differing = sorted(k for k in set(regenerated) | set(evidence) if regenerated.get(k) != evidence.get(k))
    fixture_ok = {k: v for k, v in regenerated["fixture"].items() if k != "regeneration"} == \
        {k: v for k, v in evidence["fixture"].items() if k != "regeneration"}
    regen_ok = set(differing) <= set(REGENERATION_EXEMPT) and fixture_ok
    timing = data["isolated.timing"]
    timings_ok = evidence["timings"].get("isolatedSeconds") == timing.get("isolatedSeconds") \
        and evidence["timings"].get("readSeconds") == timing.get("readSeconds") \
        and evidence["timings"].get("workerSeconds") == regenerated["timings"].get("workerSeconds")
    check(checks, "evidence-regenerated", regen_ok and timings_ok,
          "the C# evidence made again from the raw receipts is the recorded one but for "
          + ", ".join(differing) + "; its timings are the run's timing file and the worker's own")
    refiled = [dict({k: v for k, v in e.items() if k != "phase"}, step=e["phase"]) for e in
               _outcome(receipts["isolated"])["result"]["callLog"]["entries"]]
    ev_build = [dict({k: v for k, v in e.items() if k != "phase"}) for e in evidence["callLog"]["phases"]["build"]]
    check(checks, "evidence-build-log-is-receipt", refiled == ev_build and all(
        e["phase"] == "build" for e in evidence["callLog"]["phases"]["build"]),
        "the evidence's build log is the isolated receipt's, entry for entry, refiled under build")

    # The recorded comparison made again, byte for byte.
    report = pq.compare_evidence(ref, evidence, diff)
    report["inputs"] = {"python": {"sha256": ref_sha}, "csharp": {"sha256": _sha(raw["isolated.csharpEvidence"])},
                        "differences": {"sha256": _sha(raw["differences"]), "rules": len(diff.get("rules") or [])}}
    again = (json.dumps(pq.scrub(report), indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    check(checks, "comparison-reproduced", again == raw["isolated.comparison"],
          f"historical judge reproduced the recorded comparison byte for byte ({_sha(again)[:12]})")
    check(checks, "comparison-verdict", comparison.get("verdict") == "equivalent" and comparison.get("ok") is True
          and all(c.get("ok") is True for c in comparison.get("checks") or []) and not comparison.get("limits")
          and not any(comparison.get("missingFacts") or {}),
          f"recorded historical verdict {comparison.get('verdict')}, {len(comparison.get('checks') or [])} checks, every one ok")
    check(checks, "isoedit-evidence", isoedit.get("verdict") == "verified" and isoedit.get("ok") is True
          and not isoedit.get("problems") and all(c.get("ok") is True for c in isoedit.get("checks") or []),
          f"the isolated-edit evidence: verdict {isoedit.get('verdict')}, "
          f"{len(isoedit.get('checks') or [])} checks, every one ok")

    # Guard 1, strict, on both C# logs; per-operation counts.
    call_log = _call_log(args.fixture, ref, jobs, receipts, diff, g1, checks)
    per_op = _per_operation(data["isolated.job"], ref, _outcome(receipts["isolated"])["result"], evidence, diff, g1,
                            checks)

    # Signed zeros.
    zero_rows = {k: len(v) for k, v in sorted(zeros.items())}
    check(checks, "signed-zeros", not any(zero_rows.values()),
          f"no negative zero (-0.0 or -0) in any of the {len(zero_rows)} files" if not any(zero_rows.values())
          else "negative zeros found: " + ", ".join(f"{k} {n}" for k, n in zero_rows.items() if n))
    zero_where = {k: [{"at": at, "token": tok} for at, tok in v] for k, v in zeros.items() if v}

    # Cleanup.
    cleanup: Any = "not checked: --sw-agent-data was not given"
    if args.sw_agent_data:
        cleanup = _cleanup(args.sw_agent_data, receipts, checks)
        for name in os.listdir(os.path.join(args.sw_agent_data, "changes")):
            secrets.add(name.rsplit(".", 1)[0])

    # Exact measurements.
    py_m, cs_m = ref, evidence
    measured = {
        "baseline": _side_by_side(py_m["baseline"]["measurements"], cs_m["baseline"]["measurements"]),
        "afterEdit": _side_by_side(py_m["edit"]["measurements"], cs_m["edit"]["measurements"]),
        "productionBuildRead": _measures(evidence["baselineCorroboration"]["measurements"]["build"]),
        "productionIndependentRead": _measures(evidence["baselineCorroboration"]["measurements"]["read"]),
        "edit": {"global": evidence["edit"]["global"], "from": evidence["edit"]["from"], "to": evidence["edit"]["to"],
                 "valueRead": {"python": ref["edit"]["valueRead"], "csharp": evidence["edit"]["valueRead"]},
                 "method": {"python": ref["edit"]["method"], "csharp": isoedit["target"]["method"]}},
        "featureStateWarning": {
            "pythonLogOuts": {"readback": _warning_outs(ref["callLog"]["phases"]["readback"]),
                              "editread": _warning_outs(ref["callLog"]["phases"]["editread"])},
            "why": "the two ports report the flag differently: swcom._error_code reports True whenever the code is 0, "
                   "the C# reader keeps SolidWorks' by-reference flag. The Python log's outs are what SolidWorks "
                   "returned. parts_qualification compares top-level features on (name, type, code) only, so the "
                   "flag is outside its verdict"},
        "display": {c["id"]: c["detail"] for c in comparison["checks"] if c["id"] in ("baseline-volume",
                                                                                       "edit-volume")},
        "displayNote": "the comparison's own sentences round each volume to six decimals and the relative "
                       "difference to four significant figures; the exact values are the numbers above"}
    globals_off = _globals_off(evidence, ref)

    build = _outcome(receipts["isolated"])["result"]
    result = {
        "schema": SCHEMA, "schemaVersion": SCHEMA_VERSION,
        "about": "An independent offline audit of the first formal M1 case on SOLIDWORKS 2026: spur_involute built by "
                 "the C# library through SW-Agent and by the Python desktop path, each edited No. of Teeth 25 -> 40 "
                 "and read again, compared. Made by probe/csharp/m1_verified_cases.py from the private records.",
        "fixture": {"name": args.fixture, "jobSha256": job_sha, "traceSha256": trace_sha, "planSha256": plan_sha,
                    "opCount": len(fixture.plan.ops), "spec": {k: v for k, v in (entry or {}).get("spec", {}).items()}},
        "solidworks": {"revision": revision, "release": (cleanup["attempts"]["production"][0]["release"]
                                                         if isinstance(cleanup, dict) and cleanup["attempts"].get(
                                                             "production") else None),
                       "releaseSource": "SW-Agent's cleanup diagnostic (the build and read records name the "
                                        "revision only)"},
        "verdict": {
            "asBuiltAndAfterEdit": comparison.get("verdict"),
            "guard1Strict": {role: c["verdict"] for role, c in call_log["cases"].items()},
            "allChecksPassed": all(c["ok"] for c in checks),
            "teardown": "not shown: SW-Agent refused the one cleanup asked for, at its backup stage, before the "
                        "act was dispatched; no cleanup was asked for the isolated part; neither part is shown closed",
        },
        "inputs": {
            "sha256": {k: _sha(v) for k, v in sorted(raw.items())},
            "pythonReferenceCommitted": f"probe/results/csharp/m1/sw2026/reference/{args.fixture}.json.gz",
            "differencesCommitted": os.path.relpath(os.path.abspath(args.differences), REPO).replace(os.sep, "/")
            if os.path.abspath(args.differences).startswith(REPO + os.sep) else "<not in the repository>",
            "ignoredFiles": {"production": prod_ignored, "isolated": iso_ignored},
        },
        "runs": {
            "python": {"part": ROLE_TITLES["python"], "writer": ref["tool"].get("name"),
                       "headAtWrite": ref["tool"].get("commit"),
                       "timings": {k: ref["timings"][k] for k in ("buildSeconds", "readbackSeconds", "editSeconds")
                                   if k in (ref.get("timings") or {})},
                       "preference": ref.get("preference")},
            "production": {"part": ROLE_TITLES["production"], "extension": _outcome(receipts["production"]).get(
                "extension"), "route": _outcome(receipts["production"]).get("route"),
                "stage": _outcome(receipts["production"]).get("stage"),
                "verification": _outcome(receipts["production"]).get("verification"),
                "left": _outcome(receipts["production"])["result"].get("left"),
                "bridgeSeconds": data["production.timing"].get("bridgeSeconds")},
            "isolated": {"part": ROLE_TITLES["isolated"], "extension": _outcome(receipts["isolated"]).get("extension"),
                         "route": _outcome(receipts["isolated"]).get("route"),
                         "stage": _outcome(receipts["isolated"]).get("stage"),
                         "verification": _outcome(receipts["isolated"]).get("verification"),
                         "left": build.get("left"), "library": build.get("library"),
                         "timings": evidence["timings"], "preference": evidence.get("preference"),
                         "editProvenanceVerified": evidence["edit"]["provenance"].get("verified")},
            "evidenceWriter": {"recordedHead": (evidence.get("tool") or {}).get("commit"),
                               "recordedSources": ((evidence.get("tool") or {}).get("sources") or {}).get("files")},
        },
        "checks": checks,
        "staged": staged,
        "observations": observations,
        "measured": measured,
        "globalsAgainstMaths": globals_off,
        "comparison": {"sha256": _sha(raw["isolated.comparison"]), "verdict": comparison.get("verdict"),
                       "tolerances": comparison.get("tolerances"),
                       "checks": [{"id": c["id"], "ok": c["ok"]} for c in comparison.get("checks") or []],
                       "callLog": {k: comparison["callLog"][k] for k in ("phase", "python", "csharp", "aligned")},
                       "normalised": comparison["callLog"]["normalised"]},
        "evidenceRegeneration": {"differsOnlyIn": {k: REGENERATION_EXEMPT[k] for k in differing
                                                   if k in REGENERATION_EXEMPT},
                                 "recordedRegeneration": evidence["fixture"].get("regeneration")},
        "callLog": call_log,
        "perOperation": per_op,
        "signedZeros": {"countsByFile": zero_rows, "where": zero_where,
                        "method": "each file read with integer tokens -0 kept apart from 0; floats keep their sign"},
        "cleanup": cleanup,
    }
    return result, secrets


def _globals_off(evidence: Dict[str, Any], ref: Dict[str, Any]) -> Dict[str, Any]:
    """The largest absolute difference of a global read from the job's expected value, per side and read."""
    trig = evidence["build"].get("trig")
    expect = evidence["expect"]["radians" if trig == "radians" else "degrees"]
    out: Dict[str, Any] = {"trig": trig, "measure": "|read - expected| / max(1, |read|, |expected|), as "
                                                    "parts_qualification compares"}
    for name, m in (("python", ref["baseline"]["measurements"]), ("csharp", evidence["baseline"]["measurements"])):
        values = {}
        for e in m.get("equations") or []:
            hit = re.match(r'^"([^"]+)"\s*=', str(e.get("text")))
            if hit and hit.group(1) in expect:
                values[hit.group(1)] = e.get("value")
        diffs = [abs(values[k] - v) / max(1.0, abs(values[k]), abs(v)) for k, v in expect.items() if k in values]
        out[name] = {"globalsExpected": len(expect), "globalsCompared": len(diffs),
                     "largestRelative": max(diffs, default=None)}
    out["tolerance"] = evidence["expect"]["valueTolerance"]
    return out


# -- privacy ---------------------------------------------------------------------------------------------------------

IDENTITY_KEYS = frozenset({"documentref", "statetoken", "changeid", "id", "jobid", "requestkey", "sessionlabel",
                           "sessionid", "initiatingsessionid", "ownersessionid", "artifactref", "bridgejobid",
                           "title", "nonce", "planhash", "jobhash", "grant", "token", "path", "backupdir",
                           "othertitle", "servicejobid", "workerjobid", "pid"})
PRIVATE_PATTERNS = [
    (re.compile(r"\bc_[0-7][0-9A-HJKMNP-TV-Z]{25}\b"), "a change id"),
    (re.compile(r"\bj_[0-7][0-9A-HJKMNP-TV-Z]{25}\b"), "a job id"),
    (re.compile(r"\bgj-[A-Za-z0-9_-]+"), "a request key"),
    (re.compile(r"\bs-[0-9a-f]{12}\b"), "a session label"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"), "a session or GUID"),
    (re.compile(r"(document|state|artifact|checkpoint):[0-9a-f]{8,}"), "a SW-Agent reference"),
    (re.compile(r"[A-Za-z]:\\|/mnt/[a-z]/|/home/|\\Users\\|/Users/", re.I), "an absolute path"),
    (re.compile(r"appdata|swagentdata|\\temp\\|/temp/", re.I), "a private folder"),
    (re.compile(r"\bPart\d+\b"), "a document title"),
    (re.compile(r"\bp\d{3,}-[0-9a-f]{8}\b"), "a private record's file-name stamp"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"), "an e-mail address"),
    (re.compile(r"S-1-5-21(?:-\d+){1,8}"), "a Windows SID"),
]


def _collect_secrets(value: Any, out: Set[str], key: str = "") -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _collect_secrets(v, out, str(k).lower())
            if str(k).lower() == "developmentextensions" and isinstance(v, dict):
                out.update(str(x) for x in v.values())
    elif isinstance(value, list):
        for v in value:
            _collect_secrets(v, out, key)
    elif isinstance(value, str) and key in IDENTITY_KEYS and len(value) >= 6 and value not in ("<redacted>",
                                                                                               "<scrubbed>"):
        # A bare "id" also names checks, rules and extensions: only a SW-Agent id (a ULID with its prefix) is private.
        # Plain lowercase words joined by hyphens (a route's name, say) are SW-Agent's vocabulary, not an identity.
        if (key != "id" or re.fullmatch(r"[a-z]_[0-7][0-9A-HJKMNP-TV-Z]{25}", value)) \
                and not re.fullmatch(r"[a-z]+(?:-[a-z]+)+", value):
            out.add(value)
    elif isinstance(value, int) and not isinstance(value, bool) and key == "pid" and value > 99:
        out.add(str(value))


def _user_names(paths: Sequence[str]) -> Set[str]:
    out = set()
    for p in paths:
        m = re.search(r"(?:/mnt/[a-z]/Users/|/home/|[A-Za-z]:\\Users\\)([^/\\]+)", os.path.abspath(p))
        if m:
            out.add(m.group(1))
    return out


def private_problems(report: Dict[str, Any], secrets: Iterable[str] = ()) -> List[str]:
    """Where the report would publish a private value: any value collected from the records' identity fields, or
    anything that looks like a reference, a path, a title, an address or an id. Positions only, never the value."""
    text = json.dumps(report, ensure_ascii=False)
    out = []
    for secret in sorted(set(secrets), key=len, reverse=True):
        if secret and len(secret) >= 4 and secret in text:
            out.append(f"a value from the private records' identity fields (length {len(secret)})")
    for pattern, what in PRIVATE_PATTERNS:
        if pattern.search(text):
            out.append(what)
    progress = _load("m1_progress", "m1_progress.py")
    out += progress.forbidden(report)
    return out


# -- output ----------------------------------------------------------------------------------------------------------


def dumps(report: Dict[str, Any]) -> str:
    return _load("m1_progress", "m1_progress.py").dumps(report) + "\n"


def main_extract(args: argparse.Namespace) -> int:
    if os.path.exists(args.out):
        print("refused: the output exists; it must be a new file", file=sys.stderr)
        return EXIT_USAGE
    try:
        report, secrets = extract(args)
    except (Refused, KeyError, TypeError, ValueError, OSError) as exc:
        print(f"refused: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_USAGE
    leaks = private_problems(report, secrets)
    if leaks:
        print("refused: the report would publish private data: " + "; ".join(sorted(set(leaks))[:8]), file=sys.stderr)
        return EXIT_USAGE
    with open(args.out, "x", encoding="utf-8", newline="\n") as handle:
        handle.write(dumps(report))
    for c in report["checks"]:
        print(f"  {'ok  ' if c['ok'] else 'FAIL'} {c['id']}: {c['detail']}")
    return EXIT_OK if report["verdict"]["allChecksPassed"] else EXIT_FAILED


# -- verify, offline -------------------------------------------------------------------------------------------------

EXPECTED_CHECKS = (
    "reference-is-committed", "differences-valid", "fixture-identities", "jobs-are-the-fixture",
    "staged-recorded-equal", "staged-unchanged-during-run", "staged-shared-dlls", "staged-on-disk",
    "staged-are-what-sw-agent-loads", "observations-production", "observations-isolated", "baseline-observations-copy",
    "evidence-regenerated", "evidence-build-log-is-receipt", "comparison-reproduced", "comparison-verdict",
    "isoedit-evidence", "guard1-strict-isolated", "guard1-strict-production", "guard1-csharp-runs-agree",
    "per-operation-accounted", "signed-zeros", "cleanup-recorded")


def verify_problems(report: Any, markdown: Optional[str] = None) -> List[str]:
    """What is wrong with a committed report, from what this repository holds: its schema and checks, its privacy, its
    committed reference, differences file and fixture, and the companion page's
    exact figures."""
    out: List[str] = []
    if not isinstance(report, dict) or report.get("schema") != SCHEMA or report.get("schemaVersion") != SCHEMA_VERSION:
        return [f"not a {SCHEMA} version {SCHEMA_VERSION} report"]
    ids = [c.get("id") for c in report.get("checks") or []]
    if tuple(ids) != EXPECTED_CHECKS:
        out.append("the checks are not the full set, in order")
    if not all(c.get("ok") is True for c in report.get("checks") or []) or \
            report.get("verdict", {}).get("allChecksPassed") is not True:
        out.append("a check did not pass")
    out += [f"privacy: {p}" for p in private_problems(report)]
    name = report.get("fixture", {}).get("name")
    sha = report.get("inputs", {}).get("sha256", {})
    try:
        index = _json(_raw(os.path.join(REFERENCE_DIR, "index.json")))
        entry = next(r for r in index["references"] if r["fixture"] == name)
        plain = gzip.decompress(_raw(os.path.join(REFERENCE_DIR, f"{name}.json.gz")))
        if not (entry["file"]["json"]["sha256"] == _sha(plain) == sha.get("pythonReference")):
            out.append("the committed reference is not the one audited")
        if sha.get("differences") not in (_sha(_raw(DIFFERENCES)), _sha(_raw(ARCHIVED_DIFFERENCES))):
            out.append("the committed differences file is not the one audited")
        pq = _load("parts_qualification", "parts_qualification.py")
        fixture = pq.load_fixture(name, FIXTURES_DIR)
        fx = report["fixture"]
        if (pq.canonical_sha256(fixture.job), _sha(_raw(os.path.join(FIXTURES_DIR, f"{name}.trace.json"))),
                pq.compare.plan_digest(fixture.plan.ops)) != (fx["jobSha256"], fx["traceSha256"], fx["planSha256"]):
            out.append("the committed fixture is not the one audited")
    except (OSError, KeyError, StopIteration, ValueError) as exc:
        out.append(f"a committed input could not be read: {type(exc).__name__}")
    m = report.get("measured", {})
    for phase in ("baseline", "afterEdit"):
        v = (m.get(phase) or {}).get("volume") or {}
        if not (isinstance(v.get("python"), float) and isinstance(v.get("csharp"), float)) or \
                v.get("relative") != relative(v["python"], v["csharp"]) or v.get("ulps") != ulps(v["python"],
                                                                                                 v["csharp"]):
            out.append(f"the {phase} volume figures do not hold together")
        elif markdown is not None and not all(_shows_number(markdown, x) for x in (v["python"], v["csharp"])):
            out.append(f"the page does not show the {phase} volumes exactly")
    if markdown is not None:
        for role, case in (report.get("callLog", {}).get("cases") or {}).items():
            c = case["counts"]
            if f"| {c['python']} | {c['csharp']} | {c['aligned']} |" not in markdown:
                out.append(f"the page's guard 1 row for {role} is not the report's")
        for token in ("before the act was dispatched", "not shown"):
            if token not in markdown:
                out.append(f"the page does not say {token!r}")
    return out


def _shows_number(text: str, value: float) -> bool:
    """Whether ``text`` shows ``value`` as a whole number in its shortest form: 26643.13852567469 is not shown by
    26643.138525674694, which starts with the same digits."""
    return re.search(r"(?<![\d.])" + re.escape(repr(value)) + r"(?![\d])", text) is not None


def main_verify(args: argparse.Namespace) -> int:
    path = args.report or os.path.join(QUALIFIED_DIR, "spur_involute.json")
    page = os.path.splitext(path)[0] + ".md"
    try:
        report = _json(_raw(path))
        markdown = _raw(page).decode("utf-8") if os.path.exists(page) else None
    except (OSError, ValueError) as exc:
        print(f"problem: the report could not be read: {type(exc).__name__}")
        return EXIT_FAILED
    problems = verify_problems(report, markdown)
    if markdown is None:
        problems.append("the companion page is missing")
    for p in problems:
        print(f"problem: {p}")
    if not problems:
        print(f"verified: {os.path.basename(path)} ({len(report['checks'])} checks)")
    return EXIT_FAILED if problems else EXIT_OK


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    e = sub.add_parser("extract", help="audit the private records and write a sanitized report")
    e.add_argument("--fixture", required=True)
    e.add_argument("--production", required=True)
    e.add_argument("--isolated", required=True)
    e.add_argument("--python-reference", required=True)
    e.add_argument("--differences", required=True)
    e.add_argument("--staged-root", default=None)
    e.add_argument("--sw-agent-data", default=None)
    e.add_argument("--ignore", nargs="*", default=[], metavar="FILE_NAME")
    e.add_argument("--fixtures-dir", default=FIXTURES_DIR)
    e.add_argument("--out", required=True)
    v = sub.add_parser("verify", help="check a committed report against this repository, offline")
    v.add_argument("report", nargs="?", default=None)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        args = parser().parse_args(argv)
    except SystemExit:
        return EXIT_USAGE
    return main_extract(args) if args.command == "extract" else main_verify(args)


if __name__ == "__main__":
    sys.exit(main())
