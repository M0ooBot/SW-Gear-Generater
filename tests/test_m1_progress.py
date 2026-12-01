"""The M1 progress projector (probe/csharp/m1_progress.py) and the public summary it wrote
(probe/results/csharp/m1/sw2026-progress.json): it compares only when the job's plan is the reference's plan, a
difference in any compared measurement clears ``asBuiltEquivalent``, nothing private reaches the output, the output is
deterministic and never written over, and the committed summary says what was and was not shown. Offline."""

import copy
import hashlib
import importlib.util
import json
import os
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = os.path.join(REPO, "probe", "csharp")
PUBLISHED = os.path.join(REPO, "probe", "results", "csharp", "m1", "sw2026-progress.json")


def _load(name, file):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, os.path.join(PROBE, file))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


mp = _load("m1_progress", "m1_progress.py")

OPS = [{"op": "NewPart", "template": ""}, {"op": "AddGlobal", "name": "Module", "expression": "1.5",
                                          "radian_expression": ""}, {"op": "Rebuild"}]
EQUATIONS = [['"Module"= 1.5', 1.5], ['"No. of Teeth"= 25', 25]]
TOP = [["Comments", "CommentsFolder"], ["Gear Axis", "RefAxis"], ["Blank", "Extrusion"]]
SKETCHES = {"Blank Sketch": 3}
PRIVATE = "C:\\Users\\someone\\AppData\\Local\\SwAgentData-x\\backups\\c_1"


def _digest(ops):
    text = json.dumps(ops, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read(volume=9717.125, equations=EQUATIONS):
    return {"equations": copy.deepcopy(equations), "globals": {"Module": 1.5},
            "features": TOP + [["Sketch", "ProfileFeature"]], "featureStates": [t + [0, False] for t in TOP],
            "featureErrors": [], "rebuildStatus": 0, "sketches": dict(SKETCHES), "bodies": 1, "volumeMm3": volume,
            "saveFlag": True}


def _records(tmp_path, *, volume=9717.125, equations=EQUATIONS, ops=OPS, edit=True, independent=True):
    build = tmp_path / "build"
    build.mkdir()
    job = {"schema": 1, "job": "part.build", "requestKey": "gear-m1-test", "plan": {"kind": "spur", "recipe": "A",
           "ops": ops}, "expect": {"globals": {"degrees": {"Module": 1.5}, "radians": {"Module": 1.5}},
                                    "valueTolerance": 1e-6}}
    result = {"schema": 1, "job": "part.build", "requestKey": "gear-m1-test", "ok": True,
              "library": {"name": "gear-generator", "version": "0.4.0", "form": "library"},
              "solidworks": {"revision": "34.0.0"}, "document": {"title": "Part9", "path": "", "documentRef": ""},
              "trig": "degrees", "done": ["a", "b"], "failures": [], "stoppedAt": "", "checks": [],
              "features": ["Gear Axis", "Blank"], "dimensions": {"Width@Blank": "Width@Blank"}, "rebuilt": True,
              "saved": "", "read": _read(volume, equations), "readErrors": {},
              "created": {"documents": ["x"], "components": [], "mates": [], "features": ["a", "b"]},
              "left": "open, unsaved", "preference": {"inputDimValOnCreate": {"before": True, "inside": False,
                                                                              "after": True}},
              "batch": {"problems": []}, "endBuild": {"problems": []},
              "callLog": {"format": 1, "complete": True, "problems": [], "untracedReached": [], "entries": [{}] * 5},
              "readLog": {"format": 1, "entries": [{}] * 3}, "timing": {"totalMs": 19193}}
    doc_ref = "document:abc"
    full = {"ok": True, "result": result, "document": {"documentRef": doc_ref, "title": "Part9", "stamp": 139},
            "artifacts": [{"artifactRef": "artifact:1"}], "verification": {"bystandersPreserved": True,
                                                                           "noNativeSave": True},
            "changeId": "c_TEST", "stage": "verified", "route": "isolated-part-creation", "outcome": "success",
            "writeContract": "agent-v1", "recoveryPolicy": "agent-managed", "recoveryGuarantee": "retain-artifacts",
            "backupDir": PRIVATE, "planHash": "f" * 64, "extension": {"development": True}}
    receipt = {"queueReceipt": {"queueWaitMs": 23, "executionMs": 44060, "jobs": [
        {"changeStage": "preflight", "workerRunMs": 168}, {"changeStage": "act", "workerRunMs": 43836}]},
        "outcome": {"backupDir": PRIVATE}}
    for name, data in (("job.json", job), ("full.json", full), ("receipt.json", receipt)):
        (build / name).write_text(json.dumps(data), encoding="utf-8")
    if independent:
        value = {"ok": True, "document": {"title": "Part9"}, "read": _read(volume, equations),
                 "callLog": {"entries": []}, "readLog": {"entries": [{}] * 4}, "timing": {"totalMs": 1744}}
        obs = [{"documentRef": doc_ref, "configuration": "Default", "dirty": True, "stamp": 139,
                "stateToken": "state:secret"}] * 2
        (build / "initial-full.json").write_text(json.dumps({"ok": True, "value": value}), encoding="utf-8")
        (build / "initial-observations.json").write_text(json.dumps(obs), encoding="utf-8")
        (build / "initial-receipt.json").write_text(json.dumps({"outcome": {"queueReceipt": {
            "queueWaitMs": 0, "executionMs": 11386, "workerRunMs": 11375}, "fullResultPath": PRIVATE}}),
            encoding="utf-8")
    if edit:
        (build / "edit-receipt.json").write_text(json.dumps({
            "ok": False, "error": {"code": "preflight_failed", "message": "The sketch includes a segment type whose "
                                   "live geometry cannot be verified."}, "route": "live-edit", "stage": "backup",
            "changeId": "c_EDIT", "actDispatched": False, "requestedWriteCompleted": False,
            "recoveryGuarantee": "no-act", "outcome": "failed", "diagnostic": {"kind": "request",
                                                                                "affectedScope": [doc_ref]}}),
            encoding="utf-8")
    reference = {"schema": "gear-generator/m0-evidence", "schemaVersion": 1, "side": "python-reference",
                 "complete": True, "problems": [], "tool": {"name": "probe/csharp/reference.py", "commit": "0" * 40},
                 "solidworks": {"revision": "34.0.0"}, "spec": {"kind": "spur", "teeth": "25", "name": ""},
                 "plan": {"kind": "spur", "recipe": "A", "opCount": len(OPS), "sha256": _digest(OPS)},
                 "document": {"title": "<user document 1>"},
                 "build": {"ok": True, "rebuilt": True, "trig": "degrees", "stoppedAt": "", "failures": [],
                           "features": ["Gear Axis", "Blank"], "dimensions": {"Width@Blank": "Width@Blank"},
                           "doneCount": 2},
                 "equations": [{"text": t, "value": float(v)} for t, v in EQUATIONS],
                 "features": [{"name": n, "type": t} for n, t in TOP], "featureErrors": [],
                 "sketches": [{"name": n, "status": s} for n, s in SKETCHES.items()], "bodies": 1,
                 "volumeMm3": 9717.125,
                 "callLog": {"complete": True, "phases": {"build": [{}] * 6}},
                 "timings": {"buildSeconds": 26.9076, "readbackSeconds": 1.35},
                 "preference": {"inputDimValOnCreate": {"before": True, "after": True}},
                 "host": {"openDocumentsBefore": 0, "openDocumentsAfter": 0, "othersUnchanged": True, "changes": []},
                 "leftOpen": [], "swAgent": {"idleBefore": True, "idleAfter": True, "quietThroughout": True},
                 "teethEdit": None}
    ref = tmp_path / "reference.json"
    ref.write_text(json.dumps(reference), encoding="utf-8")
    return str(build), str(ref)


def test_matching_inputs_and_measurements_are_as_built_equivalent(tmp_path):
    build, ref = _records(tmp_path)
    case = mp.compare_case("spur_involute", build, ref)
    assert case["parity"]["asBuiltEquivalent"] is True
    assert case["input"]["jobPlanEqualsReferencePlan"] is True
    assert case["asBuiltEquations"] == [[t, float(v)] for t, v in EQUATIONS]
    assert case["independentRead"]["allEqual"] and case["independentRead"]["documentUnchangedByRead"]
    assert case["independentRead"]["sameDocumentAsBuild"] is True
    assert case["liveEdit"]["code"] == "preflight_failed" and case["liveEdit"]["actDispatched"] is False
    assert case["timeComparison"]["changeExecutionOverPythonBuild"] == round(44.06 / 26.9076, 3)
    assert any("call logs" in line and "not diffed" in line for line in case["notCompared"])
    assert any("post-edit" in line for line in case["notCompared"])


def test_a_different_plan_is_refused_before_anything_is_compared(tmp_path):
    ops = copy.deepcopy(OPS)
    ops[1]["expression"] = "1.5000000000000002"
    build, ref = _records(tmp_path, ops=ops)
    with pytest.raises(mp.Refused, match="not the reference's plan"):
        mp.compare_case("spur_involute", build, ref)


@pytest.mark.parametrize("change", ["text", "value", "volume"])
def test_any_measured_difference_clears_equivalence(tmp_path, change):
    equations = copy.deepcopy(EQUATIONS)
    volume = 9717.125
    if change == "text":
        equations[0][0] = '"Module" = 1.5'
    elif change == "value":
        equations[0][1] = 1.6
    else:
        volume *= 1 + 2e-6
    build, ref = _records(tmp_path, equations=equations, volume=volume)
    case = mp.compare_case("spur_involute", build, ref)
    assert case["parity"]["asBuiltEquivalent"] is False
    if change != "volume":
        assert "asBuiltEquations" not in case


def test_nothing_private_is_projected_and_the_output_is_new_and_deterministic(tmp_path):
    build, ref = _records(tmp_path)
    one, two = str(tmp_path / "one.json"), str(tmp_path / "two.json")
    assert mp.main(["--case", "spur_involute", build, ref, "--out", one]) == 0
    assert mp.main(["--case", "spur_involute", build, ref, "--out", two]) == 0
    text = open(one, encoding="utf-8").read()
    assert text == open(two, encoding="utf-8").read()
    for private in ("SwAgentData", "AppData", "state:", "document:abc", "artifact:", "f" * 64, "backupDir"):
        assert private not in text
    assert mp.forbidden(json.loads(text)) == []
    assert mp.main(["--case", "spur_involute", build, ref, "--out", one]) == 1


def test_a_missing_independent_read_and_edit_are_named_not_filled_in(tmp_path):
    build, ref = _records(tmp_path, edit=False, independent=False)
    case = mp.compare_case("spur_involute", build, ref)
    assert case["independentRead"] == {"present": False} and case["liveEdit"] == {"attempted": False}
    assert any("independent part.read" in line for line in case["notCompared"])


def test_the_forbidden_check_catches_paths_keys_and_tokens():
    assert mp.forbidden({"a": PRIVATE})
    assert mp.forbidden({"stateToken": "x"})
    assert mp.forbidden({"a": "state:5d40"})
    assert mp.forbidden({"a": "someone@example.com"})
    assert not mp.forbidden({"a": '"OD@Blank Sketch"= "Outer Diameter"'})


# -- the committed public summary -----------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def published():
    with open(PUBLISHED, encoding="utf-8") as handle:
        text = handle.read()
    return text, json.loads(text)


def test_published_summary_is_well_formed_private_free_and_incomplete(published):
    text, data = published
    assert data["schema"] == mp.SCHEMA and data["status"] == "incomplete"
    assert mp.dumps(data) + "\n" == text
    assert mp.forbidden(data) == []
    assert [c["fixture"] for c in data["cases"]] == ["spur_involute", "helical", "spur_arcs"]


EXPECTED = {
    # fixture: (title, plan sha256, ops, equations, top-level features, C# volume, Python volume)
    "spur_involute": ("Part9", "d8895d4891a7e2f9071a2b345ec2add5cd0c25d2628ff5837a700588e93eb1c6", 82, 30, 25,
                      9717.124998915508, 9717.124998915508),
    "helical": ("Part10", "cb4d07cba104f23b091285bd3db22db959d5fe42c82990fcb1e1a5c981ae709f", 104, 41, 27,
                11153.102041908507, 11153.102041908509),
    "spur_arcs": ("Part11", "624279c8c8835b24879323f5c744fb22dc23f6f25a41e5dba26f788a60ed3fa3", 103, 35, 25,
                  9741.823425042818, 9741.823425042818),
}


@pytest.mark.parametrize("fixture", sorted(EXPECTED))
def test_published_values(published, fixture):
    _, data = published
    case = next(c for c in data["cases"] if c["fixture"] == fixture)
    title, sha, ops, eqs, top, cs_volume, py_volume = EXPECTED[fixture]
    p = case["parity"]
    assert case["csharp"]["title"] == title
    assert case["input"]["planSha256"] == sha and case["input"]["opCount"] == ops
    assert p["equations"]["count"] == [eqs, eqs] and p["equations"]["textsIdenticalInOrder"]
    assert p["equations"]["valuesBitIdentical"] and len(case["asBuiltEquations"]) == eqs
    assert p["topLevelTree"]["count"] == [top, top] and len(case["asBuiltTopLevelTree"]) == top
    assert p["volumeMm3"]["csharp"] == cs_volume and p["volumeMm3"]["python"] == py_volume
    assert p["volumeMm3"]["relativeDifference"] <= 1e-6 and p["bodies"] == [1, 1]
    assert p["asBuiltEquivalent"] is True
    assert case["csharp"]["gateVerification"] == {"bystandersPreserved": True, "noNativeSave": True}
    assert case["csharp"]["preference"]["inputDimValOnCreate"] == {"before": True, "inside": False, "after": True}
    assert case["independentRead"]["allEqual"] and case["independentRead"]["documentUnchangedByRead"]
    assert any("not diffed" in line for line in case["notCompared"])


def test_published_refusals_are_recorded(published):
    _, data = published
    spur = data["cases"][0]
    assert spur["liveEdit"]["code"] == "preflight_failed" and spur["liveEdit"]["requestedWriteCompleted"] is False
    attempt = data["failedAttempts"][0]
    assert attempt["code"] == "extension_failed" and attempt["retainedPartTitles"] == ["Part8"]
