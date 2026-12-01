r"""M1 progress projector: private SW-Agent service records of the C# library's ``part.build`` (and ``part.read``)
against standalone Python reference builds, projected into one small public summary. Offline: no SolidWorks, no COM,
no service. It reads only the files named on its command line.

    python probe/csharp/m1_progress.py \
        --case spur_involute  BUILD_DIR  PYTHON_REFERENCE \
        [--case NAME BUILD_DIR PYTHON_REFERENCE ...] \
        [--failed-attempt NAME RECORD_DIR ...] \
        --out probe/results/csharp/m1/NEW.json

BUILD_DIR is one run folder as the coordinator's live script writes it: ``job.json`` (the job exactly as submitted),
``full.json`` (the build's whole outcome), ``receipt.json``, and when they were taken ``initial-full.json`` with
``initial-observations.json`` and ``initial-receipt.json`` (an independent ``part.read`` straight after the build) and
``edit-receipt.json`` (an attempted live edit). PYTHON_REFERENCE is a ``gear-generator/m0-evidence`` file written by
``probe/csharp/reference.py`` for the same spec. A failed attempt's RECORD_DIR needs only ``receipt.json``.

What is compared, and only when the inputs are proven to match (the job's ops hash, as ``compare.plan_digest`` hashes
them, to the reference's ``plan.sha256`` exactly; otherwise the case is refused and nothing is compared): the Equation
Manager (texts and values, in order), the top-level feature tree (names and types, in order), the build's kept feature
and dimension names, each sketch's status in plan order, the body count, the volume (relative tolerance 1e-6, as
PLAN-MCP §2.7 guard 4), feature errors, the input-dimension preference around the build, the gate's bystander and
no-save verification, and the times as recorded on each side. What is **not** compared is listed in each case under
``notCompared``: in particular the call logs are counted, never diffed here (no M1 differences file has been reviewed),
and a post-edit comparison is made only where a C# post-edit read exists.

The output holds no path, no token or state token, no document reference, no backup folder and no hash of anything
private: only ``changeId``s (as M0's public evidence keeps them), plan digests (of public fixtures), titles of the parts
the runs themselves created, and measured values. It is deterministic (no clock), and is written to a new file only.
Exit codes: 0 written; 1 a case refused or a privacy check failed (nothing written); 2 a wrong command line.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
from typing import Any, Dict, List, Optional, Sequence

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA = "gear-generator/m1-progress"
SCHEMA_VERSION = 1
VOLUME_TOLERANCE = 1e-6          # relative, PLAN-MCP §2.7 guard 4
VALUE_TOLERANCE = 1e-6           # swbuild.VALUE_TOLERANCE, for globals against the job's expectations
FULLY_DEFINED = 3
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
FORBIDDEN_KEYS = frozenset({"statetoken", "token", "grant", "ownertoken", "nonce", "documentref", "backupdir",
                            "fullresultpath", "artifactref", "planhash", "jobhash", "sessionlabel", "path"})


def _load_compare() -> Any:
    name = "m0_compare"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, "compare.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


class Refused(ValueError):
    pass


def _read(folder: str, name: str, required: bool = True) -> Optional[Any]:
    path = os.path.join(folder, name)
    if not os.path.exists(path):
        if required:
            raise Refused(f"{name} is missing from a record folder")
        return None
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def job_plan_digest(job: Dict[str, Any]) -> str:
    """``compare.plan_digest`` over the job's own JSON ops: each op already is its class name and ``op_fields``,
    tuples as lists, so the same canonical text, with SaveAs left out."""
    rows = [op for op in job["plan"]["ops"] if op.get("op") != "SaveAs"]
    return hashlib.sha256(canonical(rows).encode("utf-8")).hexdigest()


def _equations(rows: Sequence[Any]) -> List[List[Any]]:
    out = []
    for row in rows:
        text, value = (row["text"], row["value"]) if isinstance(row, dict) else (row[0], row[1])
        out.append([text, float(value)])
    return out


def _pairs(rows: Sequence[Any]) -> List[List[str]]:
    return [[r["name"], r["type"]] if isinstance(r, dict) else [r[0], r[1]] for r in rows]


def _sketches(value: Any) -> List[List[Any]]:
    if isinstance(value, dict):
        return [[k, v] for k, v in value.items()]
    return [[s["name"], s["status"]] for s in value]


def _relative(a: float, b: float) -> float:
    return abs(a - b) / max(abs(a), abs(b)) if (a or b) else 0.0


def _seconds(ms: Optional[float]) -> Optional[float]:
    return None if ms is None else round(ms / 1000.0, 3)


def _outcome(receipt: Dict[str, Any]) -> Dict[str, Any]:
    inner = receipt.get("outcome")
    return inner if isinstance(inner, dict) else receipt


def _change_timing(receipt: Dict[str, Any]) -> Dict[str, Any]:
    q = receipt.get("queueReceipt") or _outcome(receipt).get("queueReceipt") or {}
    stages = {j.get("changeStage") or "job": _seconds(j.get("workerRunMs")) for j in q.get("jobs", [])}
    out = {"queueWaitSeconds": _seconds(q.get("queueWaitMs")), "executionSeconds": _seconds(q.get("executionMs"))}
    if stages:
        out["workerStageSeconds"] = stages
    elif q.get("workerRunMs") is not None:
        out["workerRunSeconds"] = _seconds(q.get("workerRunMs"))
    return out


def read_block(read: Dict[str, Any]) -> Dict[str, Any]:
    return {"equations": _equations(read["equations"]), "topLevel": _pairs(read["featureStates"]),
            "tree": _pairs(read["features"]), "sketches": _sketches(read["sketches"]), "bodies": read["bodies"],
            "volumeMm3": read["volumeMm3"], "featureErrors": read["featureErrors"],
            "rebuildStatus": read.get("rebuildStatus"), "saveFlag": read.get("saveFlag")}


def compare_case(name: str, folder: str, reference_file: str) -> Dict[str, Any]:
    job, full, receipt = _read(folder, "job.json"), _read(folder, "full.json"), _read(folder, "receipt.json")
    with open(reference_file, encoding="utf-8") as handle:
        ref = json.load(handle)
    if ref.get("schema") != "gear-generator/m0-evidence" or ref.get("side") != "python-reference":
        raise Refused(f"{name}: the reference is not a Python reference evidence file")
    if not ref.get("complete") or ref.get("problems"):
        raise Refused(f"{name}: the Python reference is incomplete")
    digest = job_plan_digest(job)
    if digest != ref["plan"]["sha256"] or len(job["plan"]["ops"]) != ref["plan"]["opCount"]:
        raise Refused(f"{name}: the submitted job's plan is not the reference's plan; nothing is compared")
    res = full["result"]
    if res.get("requestKey") != job.get("requestKey") or res.get("job") != "part.build":
        raise Refused(f"{name}: the build result is not the submitted job's")
    if res["solidworks"]["revision"] != ref["solidworks"]["revision"]:
        raise Refused(f"{name}: the two sides ran on different SolidWorks revisions")
    cs = read_block(res["read"])
    py_eq = _equations(ref["equations"])
    py_top = _pairs(ref["features"])
    py_sk = _sketches(ref["sketches"])
    volume_off = _relative(cs["volumeMm3"], ref["volumeMm3"])
    expect = job["expect"]["globals"].get(res["trig"], {})
    globals_off = max((abs(float(res["read"]["globals"][k]) - float(v)) for k, v in expect.items()), default=None)
    parity = {
        "equations": {"count": [len(cs["equations"]), len(py_eq)],
                      "textsIdenticalInOrder": [e[0] for e in cs["equations"]] == [e[0] for e in py_eq],
                      "valuesBitIdentical": [e[1] for e in cs["equations"]] == [e[1] for e in py_eq],
                      "largestAbsoluteDifference": max((abs(a[1] - b[1]) for a, b in zip(cs["equations"], py_eq)),
                                                       default=0.0) if len(cs["equations"]) == len(py_eq) else None},
        "topLevelTree": {"count": [len(cs["topLevel"]), len(py_top)], "namesAndTypesIdenticalInOrder":
                         cs["topLevel"] == py_top},
        "buildFeatureNamesIdentical": res["features"] == ref["build"]["features"],
        "dimensionNamesIdentical": res["dimensions"] == ref["build"]["dimensions"],
        "sketches": {"identicalInOrder": cs["sketches"] == py_sk,
                     "allFullyDefined": all(s[1] == FULLY_DEFINED for s in cs["sketches"] + py_sk)},
        "bodies": [cs["bodies"], ref["bodies"]],
        "volumeMm3": {"csharp": cs["volumeMm3"], "python": ref["volumeMm3"], "relativeDifference": volume_off,
                      "withinTolerance": volume_off <= VOLUME_TOLERANCE, "tolerance": VOLUME_TOLERANCE},
        "featureErrors": {"csharp": len(cs["featureErrors"]), "python": len(ref["featureErrors"])},
        "trig": [res["trig"], ref["build"]["trig"]],
        "doneCount": [len(res["done"]), ref["build"]["doneCount"]],
        "globalsAgainstJobExpectations": {"largestAbsoluteDifference": globals_off, "tolerance": VALUE_TOLERANCE},
    }
    parity["asBuiltEquivalent"] = bool(
        parity["equations"]["textsIdenticalInOrder"] and parity["equations"]["largestAbsoluteDifference"] is not None
        and parity["equations"]["largestAbsoluteDifference"] <= VALUE_TOLERANCE
        and parity["topLevelTree"]["namesAndTypesIdenticalInOrder"] and parity["buildFeatureNamesIdentical"]
        and parity["dimensionNamesIdentical"] and parity["sketches"]["identicalInOrder"]
        and parity["sketches"]["allFullyDefined"] and cs["bodies"] == ref["bodies"] == 1
        and parity["volumeMm3"]["withinTolerance"] and not cs["featureErrors"] and not ref["featureErrors"]
        and res["trig"] == ref["build"]["trig"] and res["ok"] and res["rebuilt"] and not res["failures"]
        and not res["stoppedAt"] and ref["build"]["ok"] and globals_off is not None and globals_off <= VALUE_TOLERANCE)

    timing = _change_timing(receipt)
    py_build = ref["timings"]["buildSeconds"]
    exec_s = timing["executionSeconds"]
    csharp = {
        "title": res["document"]["title"], "changeId": full.get("changeId"), "route": full.get("route"),
        "stage": full.get("stage"), "outcome": full.get("outcome"), "writeContract": full.get("writeContract"),
        "recovery": [full.get("recoveryPolicy"), full.get("recoveryGuarantee")],
        "library": {k: res["library"].get(k) for k in ("name", "version", "form")},
        "extensionDevelopment": (full.get("extension") or {}).get("development"),
        "ok": res["ok"], "rebuilt": res["rebuilt"], "stoppedAt": res["stoppedAt"], "failures": len(res["failures"]),
        "checks": len(res["checks"]), "rebuildStatus": cs["rebuildStatus"], "readErrors": len(res["readErrors"]),
        "left": res["left"], "saved": res["saved"],
        "created": {k: len(v) for k, v in res["created"].items()},
        "retainedArtifacts": len(full.get("artifacts") or []),
        "gateVerification": full.get("verification"),
        "preference": res["preference"], "batchProblems": len(res["batch"]["problems"]),
        "endBuildProblems": len(res["endBuild"]["problems"]),
        "callLog": {"entries": len(res["callLog"].get("entries", [])), "complete": res["callLog"]["complete"],
                    "problems": len(res["callLog"]["problems"]),
                    "untracedReached": len(res["callLog"]["untracedReached"])},
        "readLogEntries": len(res["readLog"].get("entries", [])),
        "recursiveTreeEntries": len(cs["tree"]),
        "timing": {"libraryEntryTotalSeconds": _seconds(res["timing"]["totalMs"]), **timing},
    }
    python = {
        "tool": {"name": ref["tool"]["name"], "commit": ref["tool"]["commit"]},
        "ok": ref["build"]["ok"], "rebuilt": ref["build"]["rebuilt"], "preference": ref["preference"],
        "host": {k: ref["host"][k] for k in ("openDocumentsBefore", "openDocumentsAfter", "othersUnchanged")},
        "leftOpen": len(ref["leftOpen"]),
        "swAgentQuiet": {k: ref["swAgent"][k] for k in ("idleBefore", "idleAfter", "quietThroughout")},
        "callLogBuildEntries": len(ref["callLog"]["phases"]["build"]), "callLogComplete": ref["callLog"]["complete"],
        "timing": {"buildSeconds": round(py_build, 3), "readbackSeconds": round(ref["timings"]["readbackSeconds"], 3)},
        "ownEdit": {k: ref["teethEdit"][k] for k in ("global", "from", "to", "method", "valueRead", "rebuilt",
                                                    "bodies", "volumeMm3")} if ref.get("teethEdit") else None,
    }
    times = {"changeExecutionOverPythonBuild": round(exec_s / py_build, 3) if exec_s else None,
             "changeExecutionMinusPythonBuildSeconds": round(exec_s - py_build, 3) if exec_s else None,
             "libraryEntryOverPythonBuild": round(res["timing"]["totalMs"] / 1000.0 / py_build, 3),
             "note": "Python buildSeconds excludes its read-back; the change's execution includes preflight, the "
                     "library build with its verification and read-back, and the gate's own checks."}
    case = {"fixture": name, "solidworksRevision": res["solidworks"]["revision"],
            "input": {"kind": ref["plan"]["kind"], "recipe": ref["plan"]["recipe"], "opCount": ref["plan"]["opCount"],
                      "planSha256": digest, "jobPlanEqualsReferencePlan": True,
                      "spec": {k: v for k, v in ref["spec"].items() if v not in ("", None)}},
            "parity": parity, "csharp": csharp, "python": python, "timeComparison": times,
            "independentRead": independent_read(folder, res, (full.get("document") or {}).get("documentRef")), "liveEdit": live_edit(folder)}
    if parity["equations"]["textsIdenticalInOrder"] and parity["equations"]["valuesBitIdentical"]:
        case["asBuiltEquations"] = py_eq
    if parity["topLevelTree"]["namesAndTypesIdenticalInOrder"]:
        case["asBuiltTopLevelTree"] = py_top
    case["notCompared"] = not_compared(case)
    return case


def independent_read(folder: str, build: Dict[str, Any], build_ref: Optional[str]) -> Dict[str, Any]:
    full = _read(folder, "initial-full.json", required=False)
    if full is None:
        return {"present": False}
    value = full.get("value") or full.get("result") or {}
    obs = _read(folder, "initial-observations.json", required=False) or []
    receipt = _read(folder, "initial-receipt.json", required=False) or {}
    a, b = read_block(build["read"]), read_block(value["read"])
    same = {k: a[k] == b[k] for k in ("equations", "topLevel", "tree", "sketches", "bodies", "volumeMm3",
                                       "featureErrors", "rebuildStatus", "saveFlag")}
    keys = ("documentRef", "configuration", "dirty", "stamp")
    unchanged = len(obs) == 2 and all(obs[0].get(k) == obs[1].get(k) for k in keys)
    return {"present": True, "ok": bool(full.get("ok") and value.get("ok")), "title": value["document"]["title"],
            "sameDocumentAsBuild": bool(obs and build_ref) and obs[0].get("documentRef") == build_ref,
            "measurementsEqualBuildRead": same, "allEqual": all(same.values()),
            "documentUnchangedByRead": unchanged, "stamp": obs[0].get("stamp") if obs else None,
            "callLogEntries": len(value["callLog"].get("entries", [])), "readLogEntries":
            len(value["readLog"].get("entries", [])), "timing": {"libraryEntryTotalSeconds":
                                                                   _seconds(value["timing"]["totalMs"]),
                                                                   **_change_timing(receipt)}}


def live_edit(folder: str) -> Dict[str, Any]:
    r = _read(folder, "edit-receipt.json", required=False)
    if r is None:
        return {"attempted": False}
    diag = r.get("diagnostic") or {}
    return {"attempted": True, "ok": r.get("ok"), "route": r.get("route"), "changeId": r.get("changeId"),
            "code": (r.get("error") or {}).get("code"), "message": (r.get("error") or {}).get("message"),
            "stage": r.get("stage"), "kind": diag.get("kind"), "actDispatched": r.get("actDispatched"),
            "requestedWriteCompleted": r.get("requestedWriteCompleted"),
            "recoveryGuarantee": r.get("recoveryGuarantee"), "outcome": r.get("outcome")}


def failed_attempt(name: str, folder: str) -> Dict[str, Any]:
    receipt = _read(folder, "receipt.json")
    out = _outcome(receipt)
    retained = [a.get("detail", "").split(" ")[1] for a in out.get("retainedArtifacts", [])
                if len(a.get("detail", "").split(" ")) > 1]
    return {"fixture": name, "changeId": out.get("changeId") or receipt.get("changeId"), "ok": out.get("ok"),
            "code": (out.get("error") or {}).get("code"), "message": (out.get("error") or {}).get("message"),
            "stage": out.get("stage"), "outcome": out.get("outcome"), "route": out.get("route"),
            "actDispatched": out.get("actDispatched"), "requestedWriteCompleted": out.get("requestedWriteCompleted"),
            "retainedPartTitles": retained, **_change_timing(receipt)}


def not_compared(case: Dict[str, Any]) -> List[str]:
    out = ["call logs: counted on both sides, not diffed (no reviewed M1 call-differences file exists)",
           "the C# recursive feature tree (the Python reference records the top level only)"]
    if not case["independentRead"]["present"]:
        out.append("an independent part.read after the build (none was taken)")
    edit = case["liveEdit"]
    out.append("post-edit geometry: no C# read after a tooth-count edit exists" +
               (f" (the automated live edit was refused: {edit['code']})" if edit.get("attempted") else ""))
    out.append("SolidWorks 2024: no M1 C# build on 2024 is in these records")
    return out


def forbidden(value: Any, where: str = "$") -> List[str]:
    """Where a forbidden key, a written-out path, or a private-looking string remains."""
    compare = _load_compare()
    out = [f"a path at {p}" for p in compare.unredacted_paths(value)]

    def walk(v: Any, at: str) -> None:
        if isinstance(v, dict):
            for k, x in v.items():
                if k.lower() in FORBIDDEN_KEYS:
                    out.append(f"a forbidden key at {at}.{k}")
                walk(x, f"{at}.{k}")
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, f"{at}[{i}]")
        elif isinstance(v, str):
            low = v.lower()
            if EMAIL.search(v) or any(s in low for s in ("state:", "document:", "artifact:", "swagentdata", "appdata")):
                out.append(f"a private-looking string at {at}")
    walk(value, where)
    return out


def project(cases: Sequence[Sequence[str]], failed: Sequence[Sequence[str]]) -> Dict[str, Any]:
    built = [compare_case(n, d, r) for n, d, r in cases]
    attempts = [failed_attempt(n, d) for n, d in failed]
    report = {
        "schema": SCHEMA, "schemaVersion": SCHEMA_VERSION,
        "phase": "M1", "status": "incomplete",
        "statusWhy": ["only these fixtures have a C# library build on record; the M1 set also needs spur_shifted, "
                      "herringbone_grooved, ring_internal, bevel, crown and printed_dflat",
                      "no post-edit C# comparison: the automated live edit was refused by SW-Agent's preflight",
                      "no call-log diff has been adjudicated for M1",
                      "no SolidWorks 2024 confirming build"],
        "tolerances": {"volumeRelative": VOLUME_TOLERANCE, "globalValue": VALUE_TOLERANCE},
        "cases": built, "failedAttempts": attempts,
        "summary": [{"fixture": c["fixture"], "title": c["csharp"]["title"],
                     "asBuiltEquivalent": c["parity"]["asBuiltEquivalent"],
                     "equations": c["parity"]["equations"]["count"][0],
                     "topLevelFeatures": c["parity"]["topLevelTree"]["count"][0],
                     "volumeMm3": c["parity"]["volumeMm3"]["csharp"],
                     "independentRead": c["independentRead"].get("allEqual") if c["independentRead"]["present"]
                     else None,
                     "liveEdit": c["liveEdit"].get("code") if c["liveEdit"]["attempted"] else None}
                    for c in built],
    }
    problems = forbidden(report)
    if problems:
        raise Refused("the projection would publish private data: " + "; ".join(problems[:5]))
    return report


def dumps(value: Any, indent: str = "") -> str:
    """JSON with one key per line, but every list of scalars (an equation row, a pair of counts) on one line."""
    inner = indent + " "
    if isinstance(value, dict) and value:
        rows = [f"{inner}{json.dumps(k, ensure_ascii=False)}: {dumps(v, inner)}" for k, v in value.items()]
        return "{\n" + ",\n".join(rows) + "\n" + indent + "}"
    if isinstance(value, list) and any(isinstance(v, (dict, list)) for v in value):
        return "[\n" + ",\n".join(inner + dumps(v, inner) for v in value) + "\n" + indent + "]"
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(", ", ": "))


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--case", nargs=3, action="append", required=True, metavar=("NAME", "BUILD_DIR", "PYTHON_REF"))
    p.add_argument("--failed-attempt", nargs=2, action="append", default=[], metavar=("NAME", "RECORD_DIR"))
    p.add_argument("--out", required=True, help="a new file; never written over")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        args = parser().parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    if os.path.exists(args.out):
        print(f"refused: {os.path.basename(args.out)} exists; the output must be a new file", file=sys.stderr)
        return 1
    try:
        report = project(args.case, args.failed_attempt)
    except (Refused, KeyError, TypeError, ValueError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    text = dumps(report) + "\n"
    with open(args.out, "x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    for row in report["summary"]:
        print(json.dumps(row, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
