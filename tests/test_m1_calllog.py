"""M1 guard 1 offline (probe/csharp/m1_calllog.py), its scoped differences file and the published report
(probe/results/csharp/m1/call-differences-34.json, call-log-2026.json): the build phases are found from content the same
way on both sides, the diff is exact, the strict pass allows only the declared normalisations, a rule explains only its
own call (with its result) in its own phase, a named fault names a difference without explaining it, no raw Python
title is written, and the committed report says what was found.
Synthetic logs, run against the committed rules; no SolidWorks."""

import copy
import hashlib
import importlib.util
import json
import os
import re
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = os.path.join(REPO, "probe", "csharp")
M1 = os.path.join(REPO, "probe", "results", "csharp", "m1")
DIFFERENCES = os.path.join(M1, "call-differences-34.json")
PUBLISHED = os.path.join(M1, "call-log-2026.json")


def _load(name, file):
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, os.path.join(PROBE, file))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


g1 = _load("m1_calllog", "m1_calllog.py")
OPS = [{"op": "NewPart", "template": ""}, {"op": "SweepCut", "id": "s", "twist": 13.586775433240762}, {"op": "Rebuild"}]
PY_ANGLE, CS_ANGLE = 0.2371339660391303, 0.23713396603913034       # math.radians; the library's Rad before its fix
TRIG = '"Gear Generator Trig Check"= sin ( 90 )'
TEMPLATE = {"path": "<redacted>", "ext": ".prtdot"}


def _sweep(angle):
    """InsertCutSwept5's 22 arguments as both builds pass them, the twist in radians at position 14."""
    return [False, False, 8, False, False, 0, 0, False, 0.0, 0.0, 0, 0, True, True, angle, True, False, False, False,
            False, 0.0, 0]


def _digest(ops):
    return hashlib.sha256(json.dumps(ops, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _call(member, args=(), result=None, op="invoke"):
    entry = {"op": op, "member": member, "args": list(args), "ms": 1.0, "error": None}
    if op == "invoke":
        entry["result"] = result
    return entry


def _kit(member, args=()):
    return {"op": "kit", "member": member, "args": list(args), "note": "stands for Python's calls"}


def _numbered(entries, phase):
    return [dict(e, seq=i, phase=phase) for i, e in enumerate(entries, start=1)]


def python_log(title="<user document 1>", angle=PY_ANGLE):
    return [_call("GetUserPreferenceToggle", [10], True), _call("SetUserPreferenceToggle", [10, False]),
            _call("GetDocumentTemplate", [1, "", 0, 0.0, 0.0], TEMPLATE),
            _call("NewDocument", [TEMPLATE, 0, 0.0, 0.0], {"object": "CDispatch"}),
            _call("GetTitle", [], title), _call("Add2", [-1, TRIG, True], 0), _call("Delete", [0], 0),
            _call("CommandInProgress", [True], op="put"),
            _call("InsertCutSwept5", _sweep(angle), {"object": "CDispatch"}), _call("SystemValue", [], angle),
            _call("CommandInProgress", [False], op="put"), _call("GetType", [], 1), _call("ForceRebuild3", [False], True),
            _call("GetCount", [], 3), _call("SetUserPreferenceToggle", [10, True])]


def csharp_log(title="Part9", angle=PY_ANGLE):
    return [_kit("ctx.Document"), _call("GetTitle", [], title), _call("Add2", [-1, TRIG, True], 0),
            _call("Delete", [0], 0), _kit("Kit.Batch"), _kit("Kit.Prefs.With", ["swInputDimValOnCreate", False]),
            _call("InsertCutSwept5", _sweep(angle), {"object": "com"}), _call("SystemValue", [], angle),
            _kit("Kit.Prefs.With end"), _kit("Kit.Batch end"), _call("GetType", [], 1),
            _call("ForceRebuild3", [False], True), _call("GetCount", [], 3)]


def _sub(tmp_path, name):
    folder = tmp_path / name
    folder.mkdir()
    return folder


def records(tmp_path, *, py=None, cs=None, py_title="<user document 1>", cs_title="Part9", ops=OPS,
            revision="34.0.0"):
    folder = tmp_path / "build"
    folder.mkdir()
    py = _numbered(python_log(py_title) if py is None else py, "build")
    cs = _numbered(csharp_log(cs_title) if cs is None else cs, "")
    job = {"requestKey": "gear-m1-test", "plan": {"ops": ops}}
    full = {"changeId": "c_TEST", "extension": {"development": True},
            "result": {"requestKey": "gear-m1-test", "job": "part.build", "solidworks": {"revision": revision},
                       "document": {"title": cs_title},
                       "library": {"name": "gear-generator", "version": "0.4.0", "form": "library"},
                       "callLog": {"format": 1, "complete": True, "problems": [], "untracedReached": [],
                                   "entries": cs}, "readLog": {"entries": [{}] * 4}}}
    ref = {"schema": "gear-generator/m0-evidence", "side": "python-reference", "solidworks": {"revision": "34.0.0"},
           "plan": {"kind": "helical", "recipe": "A", "opCount": len(OPS), "sha256": _digest(OPS)},
           "document": {"title": py_title}, "tool": {"name": "probe/csharp/reference.py", "commit": "0" * 40},
           "callLog": {"format": 1, "complete": True, "problems": [], "untracedReached": [],
                       "phases": {"build": py, "readback": [{}] * 2}}}
    (folder / "job.json").write_text(json.dumps(job), encoding="utf-8")
    (folder / "full.json").write_text(json.dumps(full), encoding="utf-8")
    reference = tmp_path / "reference.json"
    reference.write_text(json.dumps(ref), encoding="utf-8")
    return str(folder), str(reference)


@pytest.fixture(scope="module")
def differences():
    with open(DIFFERENCES, encoding="utf-8") as handle:
        return json.load(handle)


def test_committed_differences_file_is_valid_and_scoped(differences):
    assert g1.differences_problems(differences) == []
    assert differences["solidworksRevision"] == "34.0.0"
    assert len(differences["rules"]) == 7 and all(r["count"] == 1 for r in differences["rules"])
    for rule in differences["rules"]:
        assert set(rule["phases"]) == set(g1._sides(rule))
        assert "args" in rule or all("args" in rule[s] for s in ("python", "csharp"))
    faults = differences["namedFaults"]
    assert [f["id"] for f in faults] == ["csharp-rad-rounding"] and faults[0]["fixtures"] == ["helical"]
    norm = differences["normalisations"]
    assert (norm["objects"]["python"], norm["objects"]["csharp"]) == ("CDispatch", "com")
    assert sorted((v["member"], v["part"], v["variant"], v["byref"]) for v in norm["variants"]) == [
        ("Get6", "2", "VT_BSTR", True), ("Get6", "3", "VT_BSTR", True), ("Get6", "4", "VT_BOOL", True),
        ("Get6", "5", "VT_BOOL", True), ("Select4", "1", "VT_DISPATCH", False)]
    # Fixed in the library's source, never run: the historic records still show it (test_worker_radians.py holds Rad).
    assert faults[0]["status"] == "fixed-in-source"
    assert "GearSolidWorks.cs" in faults[0]["fix"] and "not run on SolidWorks" in faults[0]["fix"]
    # parts_qualification's own check is M0's rule check under the M1 schema, which this file also passes.
    swapped = dict(differences, schema="gear-generator/m0-call-differences")
    assert g1.compare.differences_problems(swapped) == []


def test_identical_logs_are_explained_by_the_seven_rules(tmp_path, differences):
    case = g1.compare_case("spur_involute", *records(tmp_path), differences)
    assert case["verdict"] == "explained" and case["problems"] == []
    assert case["counts"]["explained"] == 7 and case["unexplained"] == []
    assert {r["id"]: r["found"] for r in case["rules"]} == {r["id"]: 1 for r in differences["rules"]}
    phases = case["phases"]["entries"]
    assert phases["open"] == {"python": 4, "csharp": 1, "aligned": 0}
    assert phases["rebuild"] == {"python": 2, "csharp": 2, "aligned": 2}
    assert case["phases"]["crossPhasePairs"] == []
    assert case["python"]["identityInSource"] == "scrubbed placeholder"


def test_one_ulp_is_unexplained_named_on_helical_and_hidden_at_m0_tolerance(tmp_path, differences):
    case = g1.compare_case("helical", *records(tmp_path, cs=csharp_log(angle=CS_ANGLE)), differences)
    assert case["verdict"] == "not-explained"
    assert case["namedFaults"] == {"csharp-rad-rounding": 2}
    assert [d["ulps"] for u in case["unexplained"] for d in u["differing"]] == [1, 1]
    assert [u["python"]["member"] for u in case["unexplained"]] == ["InsertCutSwept5", "SystemValue"]
    assert case["atM0ArgumentTolerance"]["unexplained"] == 0
    assert len(case["atM0ArgumentTolerance"]["hiddenByTolerance"]) == 2
    # The fault is fixed in source; a record that still shows it predates the fix and stays failed, saying so.
    assert case["faultStatus"] == {"csharp-rad-rounding": "fixed-in-source"}
    assert len(case["notes"]) == 1 and "cannot qualify helical" in case["notes"][0]
    assert "Only a new live build of helical" in case["notes"][0]


def test_a_record_built_with_the_fix_is_explained_with_no_fault_or_note(tmp_path, differences):
    """What the next live helical run must show: the twist sent as math.radians gives it, so the named fault finds
    nothing and the seven rules explain the rest."""
    case = g1.compare_case("helical", *records(tmp_path, cs=csharp_log(angle=PY_ANGLE)), differences)
    assert case["verdict"] == "explained" and case["unexplained"] == []
    assert case["namedFaults"] == {} and case["faultStatus"] == {} and case["notes"] == []


@pytest.mark.parametrize("change, said", [({"status": "closed"}, "status is not one of"),
                                          ({"fix": ""}, "fix is missing"),
                                          ({"fix": None}, "fix is missing")])
def test_a_fault_status_is_checked(differences, change, said):
    bad = copy.deepcopy(differences)
    bad["namedFaults"][0].update(change)
    assert any(said in p for p in g1.differences_problems(bad))
    open_fault = copy.deepcopy(differences)
    del open_fault["namedFaults"][0]["status"], open_fault["namedFaults"][0]["fix"]
    assert g1.differences_problems(open_fault) == []               # status defaults to open; no fix needed


def test_an_open_fault_is_named_without_a_note(tmp_path, differences):
    still_open = copy.deepcopy(differences)
    still_open["namedFaults"][0]["status"] = "open"
    case = g1.compare_case("helical", *records(tmp_path, cs=csharp_log(angle=CS_ANGLE)), still_open)
    assert case["verdict"] == "not-explained" and case["faultStatus"] == {"csharp-rad-rounding": "open"}
    assert case["notes"] == []


def test_a_named_fault_names_only_its_own_fixture_and_values(tmp_path, differences):
    case = g1.compare_case("spur_arcs", *records(tmp_path, cs=csharp_log(angle=CS_ANGLE)), differences)
    assert case["verdict"] == "not-explained" and case["namedFaults"] == {}
    other = csharp_log(angle=0.25)
    case = g1.compare_case("helical", *records(_sub(tmp_path, "other"), cs=other), differences)
    assert case["verdict"] == "not-explained" and case["namedFaults"] == {}


def test_a_rule_explains_nothing_outside_its_phase(tmp_path, differences):
    py = python_log()
    put = py.pop(7)                       # CommandInProgress true, moved before the trig check
    py.insert(5, put)
    case = g1.compare_case("spur_involute", *records(tmp_path, py=py), differences)
    assert case["verdict"] == "not-explained"
    assert {"rule": "batch-on", "side": "python", "seq": 6, "phase": "document", "scope": "ops"} in case["outOfScope"]


def test_a_call_made_twice_is_never_hidden(tmp_path, differences):
    cs = csharp_log()
    cs.insert(7, copy.deepcopy(cs[6]))
    case = g1.compare_case("spur_involute", *records(tmp_path, cs=cs), differences)
    assert case["verdict"] == "not-explained"
    assert case["unexplained"] == [{"foundBy": "exact", "csharp": {"seq": 8, "op": "invoke", "member": "InsertCutSwept5", "phase": "ops"}}]


def _strict_rows(case):
    return [u for u in case["unexplained"] if u["foundBy"] == "strict"]


def test_a_declared_variant_is_its_value_and_an_undeclared_one_is_a_difference(tmp_path, differences):
    py = python_log()
    py.insert(8, _call("Select4", [False, {"variant": "VT_DISPATCH", "byref": False, "value": None}], True))
    cs = csharp_log()
    cs.insert(6, _call("Select4", [False, None], True))
    case = g1.compare_case("spur_involute", *records(tmp_path, py=py, cs=cs), differences)
    assert case["verdict"] == "explained" and case["strict"]["variantsAsDeclared"] == {"Select4 1 VT_DISPATCH": 1}
    py[8] = _call("Select4", [False, {"variant": "VT_UNKNOWN", "byref": False, "value": None}], True)
    case = g1.compare_case("spur_involute", *records(_sub(tmp_path, "undeclared"), py=py, cs=cs), differences)
    assert case["verdict"] == "not-explained" and case["atM0ArgumentTolerance"]["unexplained"] == 0
    assert [d["why"] for u in _strict_rows(case) for d in u["differing"]] == [
        "a typed variant not declared at this member and part"]


def test_only_the_declared_object_markers_compare_equal(tmp_path, differences):
    cs = csharp_log()
    cs[7] = _call("SystemValue", [], {"object": "Single"})       # CallLog.Plain's marker for a value it does not know
    py = python_log()
    py[9] = _call("SystemValue", [], {"object": "CDispatch"})
    case = g1.compare_case("spur_involute", *records(tmp_path, py=py, cs=cs), differences)
    assert case["normalised"]["objectsTakenAsEqual"] == 2         # M0's comparator takes them as equal ...
    assert case["verdict"] == "not-explained"                    # ... the strict pass does not
    assert [(u["python"]["member"], u["differing"][0]["why"]) for u in _strict_rows(case)] == [
        ("SystemValue", "object markers other than the declared pair")]


def test_a_signed_zero_is_a_difference_and_an_integral_double_is_counted(tmp_path, differences):
    cs = csharp_log()
    cs[7] = _call("SystemValue", [], 0)
    py = python_log()
    py[9] = _call("SystemValue", [], -0.0)
    case = g1.compare_case("spur_involute", *records(tmp_path, py=py, cs=cs), differences)
    assert case["verdict"] == "not-explained" and case["atM0ArgumentTolerance"]["unexplained"] == 0
    assert [(d["part"], d["python"], d["csharp"], d["why"]) for u in _strict_rows(case) for d in u["differing"]] == [
        ("result", -0.0, 0, "signed zero")]
    py[9] = _call("SystemValue", [], -1.0)
    cs[7] = _call("SystemValue", [], -1)                          # System.Text.Json writes -1.0 as -1
    case = g1.compare_case("spur_involute", *records(_sub(tmp_path, "integral"), py=py, cs=cs), differences)
    assert case["verdict"] == "explained" and case["strict"]["integralDoublesWrittenAsIntegers"] == 1
    py[9] = _call("SystemValue", [], 2)
    cs[7] = _call("SystemValue", [], 2.5)
    case = g1.compare_case("spur_involute", *records(_sub(tmp_path, "int"), py=py, cs=cs), differences)
    assert case["verdict"] == "not-explained"


def test_a_rule_holds_its_entries_results(tmp_path, differences):
    py = python_log()
    py[2] = _call("GetDocumentTemplate", [1, "", 0, 0.0, 0.0], {"path": "<redacted>", "ext": ".asmdot"})
    case = g1.compare_case("spur_involute", *records(tmp_path, py=py), differences)
    assert case["verdict"] == "not-explained"
    assert {r["id"]: r["resultsHeld"] for r in case["rules"]}["gate-template"] is False
    assert any("gate-template (python seq 3)" in p for p in case["problems"])


def test_an_error_on_either_side_is_never_matched_leniently(tmp_path, differences):
    py, cs = python_log(), csharp_log()
    py[12]["error"] = {"type": "com_error", "text": "x"}
    cs[11]["error"] = {"type": "COMException", "text": "y"}       # no HRESULT on either: M0 takes them as equal
    case = g1.compare_case("spur_involute", *records(tmp_path, py=py, cs=cs), differences)
    assert case["verdict"] == "not-explained"
    assert case["strict"]["errors"] == {"python": 1, "csharp": 1}
    assert any("error-free" in p for p in case["problems"])


def test_a_differences_file_without_normalisations_is_invalid(differences):
    bare = {k: v for k, v in differences.items() if k != "normalisations"}
    assert any("normalisations is missing" in p for p in g1.differences_problems(bare))
    twice = copy.deepcopy(differences)
    twice["normalisations"]["variants"].append(dict(twice["normalisations"]["variants"][0]))
    assert any("declared twice" in p for p in g1.differences_problems(twice))


def test_phases_are_found_from_content_not_labels():
    phases, anchors, why = g1.detect_phases(_numbered(csharp_log(), "a stale step label"))
    assert why == [] and phases == ["open", "document", "trig", "trig", "ops", "ops", "ops", "ops", "ops", "ops",
                                    "rebuild", "rebuild", "verify"]
    assert anchors == {"getTitle": 2, "trigAdd2": 3, "trigDelete": 4, "rebuild": 12, "rebuildMember": "ForceRebuild3"}
    twice = csharp_log() + [_call("ForceRebuild3", [False], True)]
    assert g1.detect_phases(_numbered(twice, ""))[2] == ["2 rebuild calls (ForceRebuild3/EditRebuild3), not one"]
    no_trig = [e for e in csharp_log() if e["member"] != "Add2"]
    assert "0 trig-check Add2 calls, not one" in g1.detect_phases(_numbered(no_trig, ""))[2]


def test_the_python_build_phase_must_run_from_begin_build_to_end_build(tmp_path, differences):
    case = g1.compare_case("spur_involute", *records(tmp_path, py=python_log()[:-1]), differences)
    assert case["verdict"] == "not-explained"
    assert any("does not close with end_build" in p for p in case["problems"])


def test_a_raw_python_title_is_never_written_and_titles_stay_in_get_title(tmp_path, differences):
    case = g1.compare_case("spur_arcs", *records(tmp_path, py_title="Part4"), differences)
    assert case["verdict"] == "explained"
    assert case["python"]["identity"] == "<python document>"
    assert re.search(r"\bPart4\b", json.dumps(case)) is None
    stray = csharp_log()
    stray[2] = _call("Add2", [-1, TRIG, True], "Part9")
    case = g1.compare_case("spur_arcs", *records(_sub(tmp_path, "stray"), cs=stray), differences)
    assert any("appears outside GetTitle's result" in p for p in case["problems"])


@pytest.mark.parametrize("change", ["plan", "revision"])
def test_mismatched_inputs_are_refused(tmp_path, differences, change):
    kwargs = {"ops": OPS[:2]} if change == "plan" else {"revision": "32.5.0"}
    with pytest.raises(g1.Refused):
        g1.compare_case("spur_involute", *records(tmp_path, **kwargs), differences)


def test_the_command_line_writes_a_new_deterministic_file(tmp_path):
    folder, reference = records(tmp_path)
    out_a, out_b = tmp_path / "a.json", tmp_path / "b.json"
    argv = ["--differences", DIFFERENCES, "--case", "spur_involute", folder, reference]
    assert g1.main(argv + ["--out", str(out_a)]) == 0
    assert g1.main(argv + ["--out", str(out_b)]) == 0
    assert out_a.read_bytes() == out_b.read_bytes()
    assert g1.main(argv + ["--out", str(out_a)]) == 2
    bad, ref2 = records(_sub(tmp_path, "ulp"), cs=csharp_log(angle=CS_ANGLE))
    assert g1.main(["--differences", DIFFERENCES, "--case", "helical", bad, ref2, "--out", str(tmp_path / "c.json")]) == 1


# -- the published report -------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def published():
    with open(PUBLISHED, encoding="utf-8") as handle:
        return json.load(handle)


def test_published_report_is_tied_to_the_committed_rules_and_private_free(published):
    with open(DIFFERENCES, "rb") as handle:
        assert published["differences"]["sha256"] == hashlib.sha256(handle.read()).hexdigest()
    assert published["argumentTolerance"] == 0.0
    assert g1.progress.forbidden(published) == []
    text = json.dumps(published)
    # The private references' raw titles are untitled-part names; the only part names written are the C# parts'.
    titles = {c["csharp"]["title"] for c in published["cases"]}
    assert set(re.findall(r"\bPart\d+\b", text)) == titles
    assert all(c["python"]["identity"] in ("<user document 1>", "<python document>") for c in published["cases"])


PINNED = {"spur_involute": ("explained", 2111, 2109, 2104, 0, {}, 117, 26),
          "helical": ("not-explained", 2976, 2974, 2969, 4, {"csharp-rad-rounding": 2}, 157, 32),
          "spur_arcs": ("explained", 2564, 2562, 2557, 0, {}, 216, 54)}


@pytest.mark.parametrize("fixture", sorted(PINNED))
def test_published_values(published, fixture):
    case = next(c for c in published["cases"] if c["fixture"] == fixture)
    verdict, py, cs, aligned, unexplained, named, integral, select4 = PINNED[fixture]
    assert (case["verdict"], case["counts"]["python"], case["counts"]["csharp"], case["counts"]["aligned"],
            case["counts"]["unexplained"], case["namedFaults"]) == (verdict, py, cs, aligned, unexplained, named)
    assert case["solidworksRevision"] == "34.0.0" and case["problems"] == [] and case["outOfScope"] == []
    assert case["phases"]["crossPhasePairs"] == [] and all(r["ok"] and r["resultsHeld"] for r in case["rules"])
    assert case["normalised"]["numbersWithinTolerance"] == 0
    strict = case["strict"]
    assert strict["integralDoublesWrittenAsIntegers"] == integral and strict["errors"] == {"python": 0, "csharp": 0}
    assert strict["variantsAsDeclared"] == {"Get6 2 VT_BSTR byref": 4, "Get6 3 VT_BSTR byref": 4,
                                            "Get6 4 VT_BOOL byref": 4, "Get6 5 VT_BOOL byref": 4,
                                            "Select4 1 VT_DISPATCH": select4}
    assert strict["objectPairs"] == case["normalised"]["objectsTakenAsEqual"]


def test_published_helical_difference_is_the_named_one_ulp(published):
    case = next(c for c in published["cases"] if c["fixture"] == "helical")
    assert [(u["python"]["seq"], u["csharp"]["seq"], u["python"]["member"], u["differing"][0]["part"],
             u["differing"][0]["python"], u["differing"][0]["csharp"], u["differing"][0]["ulps"])
            for u in case["unexplained"] if u["foundBy"] == "exact"] == [
        (1896, 1894, "InsertCutSwept5", "14", PY_ANGLE, CS_ANGLE, 1),
        (1964, 1962, "SystemValue", "result", PY_ANGLE, CS_ANGLE, 1)]
    assert case["atM0ArgumentTolerance"]["unexplained"] == 0


def test_published_helical_signed_zeros_are_unexplained_and_unnamed(published):
    case = next(c for c in published["cases"] if c["fixture"] == "helical")
    rows = [(u["python"]["seq"], u["csharp"]["seq"], u["python"]["member"], d["part"], d["at"], repr(d["python"]),
             repr(d["csharp"]), d["why"]) for u in case["unexplained"] if u["foundBy"] == "strict"
            for d in u["differing"]]
    assert rows == [(p, c, "ArrayData", "result", at, "-0.0", "0", "signed zero")
                    for p, c in ((1295, 1293), (1309, 1307)) for at in ("[9]", "[10]")]
    assert not any("namedFault" in u for u in case["unexplained"] if u["foundBy"] == "strict")
    # Reviewed again after the fix in source: the historic record is unchanged and still cannot qualify helical.
    assert case["faultStatus"] == {"csharp-rad-rounding": "fixed-in-source"}
    assert len(case["notes"]) == 1 and "cannot qualify helical" in case["notes"][0]
    for other in (c for c in published["cases"] if c["fixture"] != "helical"):
        assert other["faultStatus"] == {} and other["notes"] == []
