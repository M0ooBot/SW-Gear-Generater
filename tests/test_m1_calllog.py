"""M1 guard 1 offline (probe/csharp/m1_calllog.py), its scoped differences file and the published report
(probe/results/csharp/m1/call-differences-34.json, call-log-2026.json): the build phases are found from content the same
way on both sides, the diff is exact, the strict pass allows only the declared normalisations, a rule explains only its
own call (with its result) in its own phase, a named fault names a difference without explaining it, no raw Python
title is written, a bare -0 on the wire is read as the negative zero System.Text.Json wrote, and the committed report
says what was found. Synthetic logs, run against the committed rules; no SolidWorks."""

import copy
import glob
import hashlib
import importlib.util
import json
import math
import os
import re
import sys
from pathlib import Path

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = os.path.join(REPO, "probe", "csharp")
M1 = os.path.join(REPO, "probe", "results", "csharp", "m1")
DIFFERENCES = os.path.join(M1, "call-differences-34.json")
ARCHIVED_DIFFERENCES = os.path.join(M1, "archive", "call-differences-34-3fcfb341.json")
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
        ("AccessSelections", "1", "VT_DISPATCH", False), ("Get6", "2", "VT_BSTR", True), ("Get6", "3", "VT_BSTR", True), ("Get6", "4", "VT_BOOL", True),
        ("Get6", "5", "VT_BOOL", True), ("ModifyDefinition", "2", "VT_DISPATCH", False),
        ("Select4", "1", "VT_DISPATCH", False), ("SelectByID2", "7", "VT_DISPATCH", False)]
    assert [(v["member"], v["fixture"], v["op"], v["value"]) for v in norm["variants"] if "fixture" in v] == [
        ("AccessSelections", "herringbone_grooved", "invoke", None),
        ("ModifyDefinition", "herringbone_grooved", "invoke", None),
    ]
    assert [(v["member"], v["fixtures"], v["op"], v["value"]) for v in norm["variants"] if "fixtures" in v] == [
        ("SelectByID2", ["bevel", "crown"], "invoke", None),
    ]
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


@pytest.mark.parametrize("fixture, member, position", [
    ("herringbone_grooved", "AccessSelections", 1), ("herringbone_grooved", "ModifyDefinition", 2),
    ("bevel", "SelectByID2", 7), ("crown", "SelectByID2", 7),
])
@pytest.mark.parametrize("changed", [None, "position", "byref", "true-byref", "type", "missing-value",
                                      "extra-field", "value", "fixture", "op", "csharp-value", "result"])
def test_only_the_observed_null_is_normalised(tmp_path, differences, fixture, member, position, changed):
    py, cs = python_log(), csharp_log()
    call_position = 0 if changed == "position" else position
    variant = {"variant": "VT_DISPATCH", "byref": False, "value": None}
    cs_args = (["Line1@Blank Sketch", "EXTSKETCHSEGMENT", 0.0, 0.0, 0.0, True, 16, None, 0]
               if member == "SelectByID2" else [None] * (position + 1))
    if changed == "byref":
        variant["byref"] = 0
    elif changed == "true-byref":
        variant["byref"] = True
    elif changed == "type":
        variant["variant"] = []
    elif changed == "missing-value":
        del variant["value"]
    elif changed == "extra-field":
        variant["extra"] = None
    elif changed == "value":
        variant["value"] = cs_args[position] = "component"
    elif changed == "csharp-value":
        cs_args[position] = "component"
    py_args = cs_args.copy()
    py_args[call_position] = variant
    op = "put" if changed == "op" else "invoke"
    py.insert(8, _call(member, py_args, True, op))
    cs.insert(6, _call(member, cs_args, changed != "result", op))
    folder, ref = records(tmp_path, py=py, cs=cs)
    fixture = "spur_involute" if changed == "fixture" else fixture
    case = g1.compare_case(fixture, folder, ref, differences)
    if changed is None:
        assert case["verdict"] == "explained"
        assert case["strict"]["variantsAsDeclared"] == {f"{member} {position} VT_DISPATCH": 1}
    else:
        assert case["verdict"] == "not-explained"
        assert member == case["unexplained"][0]["python"]["member"]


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


# -- negative zero on the wire --------------------------------------------------------------------------------------
# System.Text.Json writes a double's -0.0 as a bare -0 (and 25.0 as 25); json.loads reads -0 as the integer 0.

WIRE_TOKENS = '[-0,-0.0,0,0.0,25,-1,-0e0,-0E+2,1e2,12345678901234567890123]'


def _sign(x):
    return math.copysign(1.0, x)


def test_wire_tokens_keep_negative_zero_and_integers_stay_integers():
    got = g1.loads(WIRE_TOKENS)
    assert [type(v).__name__ for v in got] == ["float", "float", "int", "float", "int", "int", "float", "float",
                                               "float", "int"]
    assert [_sign(v) for v in got[:4]] == [-1.0, -1.0, 1.0, 1.0] and _sign(got[6]) == _sign(got[7]) == -1.0
    assert got[4:6] == [25, -1] and got[8] == 100.0 and got[9] == 12345678901234567890123
    assert g1.loads('{"x": -0}') == {"x": 0.0} and _sign(g1.loads('{"x": -0}')["x"]) == -1.0
    plain = json.loads(WIRE_TOKENS)                         # the gap: json's own reading has no sign for -0
    assert type(plain[0]) is int and plain[0] == 0


def _wire_records(tmp_path, name, python_value, wire_text):
    """Records whose C# SystemValue result is ``wire_text`` exactly as written on the wire (not via json.dumps)."""
    py, cs = python_log(), csharp_log()
    py[9] = _call("SystemValue", [], python_value)
    cs[7] = _call("SystemValue", [], "__WIRE__")
    folder, reference = records(_sub(tmp_path, name), py=py, cs=cs)
    full = os.path.join(folder, "full.json")
    with open(full, encoding="utf-8") as handle:
        text = handle.read()
    assert text.count('"__WIRE__"') == 1
    with open(full, "w", encoding="utf-8") as handle:
        handle.write(text.replace('"__WIRE__"', wire_text))
    return folder, reference


def _strict_found(case):
    return [(d["part"], d["at"], d["python"], d["csharp"], d["why"]) for u in _strict_rows(case) for d in u["differing"]]


@pytest.mark.parametrize("python_value, wire, verdict, found, before_fix", [
    # C# -0.0, sent as -0, against Python -0.0: the same value. Read plainly it was a false signed-zero difference.
    ([1.0, -0.0, 0.0, -0.0, 25.0], "[1,-0,0,-0.0,25]", "explained", [], "not-explained"),
    # C# -0.0 against Python 0.0: a real sign difference, which a plain reading hid as an integral double.
    ([0.0], "[-0]", "not-explained", [("result", "[0]", 0.0, -0.0, "signed zero")], "explained"),
    # C# 0 against Python -0.0: the archived helical shape, a difference before and after.
    ([-0.0], "[0]", "not-explained", [("result", "[0]", -0.0, 0, "signed zero")], "not-explained"),
    # C# -0.0 against a Python integer 0: no longer equal integers.
    ([0], "[-0]", "not-explained", [("result", "[0]", 0, -0.0, "an integer against a double")], "explained"),
])
def test_raw_wire_negative_zero_is_compared_by_sign(tmp_path, differences, monkeypatch, python_value, wire, verdict,
                                                    found, before_fix):
    case = g1.compare_case("spur_involute", *_wire_records(tmp_path, "fixed", python_value, wire), differences)
    assert case["verdict"] == verdict and case["problems"] == []
    got = _strict_found(case)
    assert got == found and all(_sign(a[2]) == _sign(b[2]) and _sign(a[3]) == _sign(b[3]) and type(a[2]) is type(b[2])
                                and type(a[3]) is type(b[3])
                                for a, b in zip(got, found))
    assert case["atM0ArgumentTolerance"]["unexplained"] == 0          # M0's == never sees a zero's sign
    monkeypatch.setattr(g1, "loads", json.loads)                       # the reading before this fix
    old = g1.compare_case("spur_involute", *_wire_records(tmp_path, "plain", python_value, wire), differences)
    assert old["verdict"] == before_fix


def test_raw_wire_through_the_command_line_writes_the_sign(tmp_path):
    folder, reference = _wire_records(tmp_path, "cli", [0.0, 1.0, -0.0], "[-0,1,-0]")
    out = tmp_path / "wire.json"
    assert g1.main(["--differences", DIFFERENCES, "--case", "spur_involute", folder, reference,
                    "--out", str(out)]) == 1
    text = out.read_text(encoding="utf-8")
    case = g1.loads(text)["cases"][0]
    assert _strict_found(case) == [("result", "[0]", 0.0, -0.0, "signed zero")]
    assert _sign(case["unexplained"][0]["differing"][0]["csharp"]) == -1.0 and '"csharp": -0.0' in text
    assert case["strict"]["integralDoublesWrittenAsIntegers"] == 1      # 1.0 against 1; -0.0 against -0 is equal


def test_reading_the_committed_files_is_unchanged_by_the_wire_reading():
    """No committed input or report holds a bare -0, so the fix reads each exactly as json did."""
    for path in (DIFFERENCES, PUBLISHED, os.path.join(REPO, "probe", "results", "csharp", "sw2026",
                                                      "python-reference.json")):
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        assert re.search(r"[\[,:]\s*-0(?![.\deE])", text) is None
        assert json.dumps(g1.loads(text)) == json.dumps(json.loads(text))


# The private run records the published report was made from (CALL-LOG-2026.md, Rerun). Not in the repository.
RUNS = os.environ.get("GEAR_M1_RUN_RECORDS")
ARCHIVED = [("spur_involute", "gear-m1-library-gearm1dev26-spur_involute-20261201-142347", None),
            ("helical", "gear-m1-library-gearm1dev26-helical-20261201-143047",
             "gear-m1-reference-20261201-141111/helical/m0-reference-*.json"),
            ("spur_arcs", "gear-m1-library-gearm1dev26-spur_arcs-20261201-143353",
             "gear-m1-reference-20261201-140917/spur_arcs/m0-reference-*.json")]


def _archived_cases():
    if not RUNS:
        return None
    cases = []
    for name, build, ref in ARCHIVED:
        found = [os.path.join(REPO, "probe", "results", "csharp", "sw2026", "python-reference.json")] if ref is None \
            else glob.glob(os.path.join(RUNS, ref))
        if len(found) != 1 or not os.path.isfile(os.path.join(RUNS, build, "full.json")):
            return None
        cases.append((name, os.path.join(RUNS, build), found[0]))
    return cases


@pytest.mark.skipif(_archived_cases() is None, reason="the private M1 run records are not on this machine")
def test_archived_report_reconstructs_byte_for_byte_with_the_wire_reading(tmp_path):
    cases = _archived_cases()
    out = tmp_path / "rerun.json"
    argv = ["--differences", ARCHIVED_DIFFERENCES] + [x for c in cases for x in ("--case",) + c] + ["--out", str(out)]
    assert g1.main(argv) == 1                                             # helical is not explained
    with open(PUBLISHED, "rb") as handle:
        assert out.read_bytes() == handle.read()
    assert hashlib.sha256(out.read_bytes()).hexdigest() == \
        "2048eee6365872ab2b6ff78e13bf2669ce786656ffa2f6bc245173309cee2a77"
    with open(ARCHIVED_DIFFERENCES, "rb") as handle:
        assert hashlib.sha256(handle.read()).hexdigest() == \
            "3fcfb3413df91312d8f0120f8e0007beb3d87c5423ae9e587f0e8588bf32ab21"
    for _, build, _ in cases:                                             # Python re-wrote these: no bare -0 survives
        with open(os.path.join(build, "full.json"), encoding="utf-8") as handle:
            text = handle.read()
        assert re.search(r"[\[,:]\s*-0(?![.\deE])", text) is None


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
    with open(ARCHIVED_DIFFERENCES, "rb") as handle:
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


# -- canonical M1 records: m1-part-evidence on both sides, a production receipt, the wire ----------------------------

EVIDENCE = "gear-generator/m1-part-evidence"
JOB_SHA = "a" * 64
KEY = "gj-m1e-test-000000000000"


def _evidence(side, name, entries, title, *, ops=OPS, revision="34.0.0", **extra):
    data = {"schema": EVIDENCE, "schemaVersion": 1, "side": side, "complete": True, "problems": [],
            "createdAt": "2026-12-01T20:00:00+00:00",
            "fixture": {"name": name, "jobSha256": JOB_SHA, "planSha256": _digest(OPS)},   # the fixture's own
            "tool": {"name": "probe/csharp/parts_qualification.py", "gearGenerator": "0.3.2", "commit": "1" * 40},
            "solidworks": {"revision": revision},
            "plan": {"kind": "helical", "recipe": "A", "opCount": len(ops), "sha256": _digest(ops)},
            "document": {"title": title},
            "callLog": {"format": 1, "complete": True, "problems": [], "untracedReached": [],
                        "phases": {"build": entries, "readback": [{}] * 2}}}
    data.update(extra)
    return data


def _write(path, data, wire=None):
    text = json.dumps(data)
    if wire is not None:
        assert text.count('"__WIRE__"') == 1
        text = text.replace('"__WIRE__"', wire)
    path.write_text(text, encoding="utf-8")
    return str(path)


def canonical(tmp_path, name="helical", *, py=None, cs=None, wire_cs=None, wire_text=None, py_extra=None,
              cs_extra=None, py_ops=OPS, cs_ops=OPS, job_ops=OPS, revision="34.0.0", key=KEY):
    """A canonical case on disk: Python and C# evidence as parts_qualification writes them, the C# build's wire (its
    results file, the worker's own step labels kept), the submitted job and a receipt around the same result."""
    py_entries = _numbered(python_log("Part2") if py is None else py, "build")
    labelled = _numbered(csharp_log() if cs is None else cs, "new part")
    filed = [dict(e, step=e["phase"], phase="build") for e in labelled]
    py_file = _write(tmp_path / "py.json", _evidence(
        "python-reference", name, py_entries, "Part2", ops=py_ops, **dict({"provenance": {"kind": "m1-reference"}},
                                                                         **(py_extra or {}))))
    cs_file = _write(tmp_path / "cs.json", _evidence(
        "csharp-library", name, filed, "Part9", ops=cs_ops, revision=revision,
        service={"build": {"requestKey": KEY, "changeId": "c_TEST", "route": "isolated-part-creation",
                           "stage": "verified", "extension": {"id": "gear-generator-isoedit", "version": "0.4.0",
                                                              "entry": "qualification.isolated-edit",
                                                              "development": True}}},
        edit={"provenance": {"kind": "in-gate-isolated-edit"}}, **(cs_extra or {})))
    result = {"schema": 1, "job": "part.build", "requestKey": key, "ok": True, "entry": "part.build",
              "library": {"name": "gear-generator", "version": "0.4.0", "form": "library"},
              "solidworks": {"revision": revision}, "document": {"title": "Part9", "path": ""},
              "callLog": {"format": 1, "complete": True, "problems": [], "untracedReached": [],
                          "entries": labelled if wire_cs is None else _numbered(wire_cs, "new part")},
              "readLog": {"format": 1, "entries": [{}] * 4}}
    wire = _write(tmp_path / "wire.json", {"ok": True, "summary": "Created.", "result": result}, wire_text)
    job = _write(tmp_path / "job.json", {"schema": 1, "job": "part.build", "requestKey": KEY,
                                        "plan": {"kind": "helical", "recipe": "A", "ops": job_ops}})
    receipt = _write(tmp_path / "receipt.json", {
        "ok": True, "id": "j_TEST", "requestKey": KEY, "changeId": "c_TEST",
        "outcome": {"ok": True, "result": result, "changeId": "c_TEST", "route": "isolated-part-creation",
                    "stage": "verified", "extension": {"id": "gear-generator", "version": "0.4.0",
                                                       "entry": "part.build", "development": True}}}, wire_text)
    return {"py": py_file, "cs": cs_file, "wire": wire, "job": job, "receipt": receipt}


def test_canonical_evidence_is_diffed_by_the_same_strict_core(tmp_path, differences):
    f = canonical(tmp_path)
    case = g1.evidence_case("helical", f["py"], f["cs"], differences)
    assert case["verdict"] == "explained" and case["problems"] == [] and case["record"] == "evidence"
    assert case["counts"]["explained"] == 7 and case["counts"]["otherPhasesNotDiffed"] == {
        "python": {"readback": 2}, "csharp": {"readback": 2}}
    # The sources are recorded as they are: schema, side, provenance and attribution, never relabelled.
    assert case["sources"]["python"]["schema"] == case["sources"]["csharp"]["schema"] == EVIDENCE
    assert (case["sources"]["python"]["side"], case["sources"]["csharp"]["side"]) == ("python-reference",
                                                                                      "csharp-library")
    assert case["sources"]["csharpWire"] == {"given": False}
    assert case["python"]["provenance"] == {"kind": "m1-reference"} and "gitHead" not in case["python"]["tool"]
    assert case["csharp"]["extension"]["entry"] == "qualification.isolated-edit"
    assert case["csharp"]["editProvenance"] == "in-gate-isolated-edit" and case["csharp"]["requestKey"] == KEY
    assert "m0" not in json.dumps(case["sources"]).lower()
    assert re.search(r"\bPart2\b", json.dumps(case)) is None          # the raw Python title is withheld
    # The same logs through the M0-shaped path and the public per-case function give the same judgement.
    m0 = g1.compare_case("helical", *records(_sub(tmp_path, "m0"), py=python_log("Part2"), py_title="Part2"),
                         differences)
    public = g1.strict_case("helical", {"entries": _numbered(python_log("Part2"), "build"), "log": {
        "complete": True, "problems": [], "untracedReached": []}, "title": "Part2"},
        {"entries": _numbered(csharp_log(), ""), "log": {"complete": True, "problems": [], "untracedReached": []},
         "title": "Part9"}, differences)
    for key in ("verdict", "normalised", "strict", "phases", "rules", "explained", "unexplained", "problems"):
        assert case[key] == m0[key] == public[key], key
    assert public["python"] == {"identity": "<python document>", "identityInSource": "raw untitled name (withheld here)"}
    assert re.search(r"\bPart2\b", json.dumps(public)) is None


def test_canonical_receipt_is_a_production_build_as_it_came_back(tmp_path, differences):
    f = canonical(tmp_path)
    case = g1.receipt_case("helical", f["py"], f["job"], f["receipt"], differences)
    assert case["verdict"] == "explained" and case["record"] == "receipt"
    assert case["csharp"]["extension"]["entry"] == "part.build" and case["csharp"]["changeId"] == "c_TEST"
    assert case["counts"]["otherPhasesNotDiffed"]["csharp"] == {"readLog": 4}
    raw = g1.receipt_case("helical", f["py"], f["job"], f["wire"], differences)     # SW-Agent's own results file
    assert raw["verdict"] == "explained" and raw["csharp"]["extension"] is None


@pytest.mark.parametrize("change, said", [
    ({"cs_ops": OPS[:2]}, "plan is not the Python reference's plan"),
    ({"cs_extra": {"fixture": {"name": "helical", "jobSha256": "b" * 64, "planSha256": _digest(OPS)}}},
     "different fixture jobs"),
    ({"revision": "32.5.0"}, "not all for one SolidWorks revision"),
    ({"name": "spur_involute"}, "evidence of fixture 'spur_involute', not 'helical'"),
    ({"py_extra": {"provenance": {"kind": "m0-reference"}}}, "only a Python reference M1 measured is canonical"),
    ({"py_extra": {"schemaVersion": 2}}, "is not gear-generator/m1-part-evidence version 1"),
    ({"cs_extra": {"schema": "gear-generator/m1-part-comparison"}}, "is not gear-generator/m1-part-evidence"),
    ({"py_extra": {"schema": "gear-generator/m0-evidence"}}, "is M0 evidence"),
])
def test_canonical_evidence_of_another_plan_reference_or_schema_is_refused(tmp_path, differences, change, said):
    name = change.pop("name", "helical")
    f = canonical(tmp_path, name, **change)
    with pytest.raises(g1.Refused, match=re.escape(said)):
        g1.evidence_case("helical", f["py"], f["cs"], differences)


def test_canonical_sides_swapped_are_refused(tmp_path, differences):
    f = canonical(tmp_path)
    with pytest.raises(g1.Refused, match="is the 'csharp-library' side, not 'python-reference'"):
        g1.evidence_case("helical", f["cs"], f["py"], differences)


@pytest.mark.parametrize("change, said", [
    ({"job_ops": OPS[:2]}, "plan is not the Python reference's plan"),
    ({"key": "gj-m1q-other-000000000000"}, "is not the result of the submitted job"),
    ({"revision": "32.5.0"}, "not all for one SolidWorks revision"),
])
def test_a_receipt_of_another_plan_or_request_is_refused(tmp_path, differences, change, said):
    f = canonical(tmp_path, **change)
    with pytest.raises(g1.Refused, match=re.escape(said)):
        g1.receipt_case("helical", f["py"], f["job"], f["receipt"], differences)


def test_an_incomplete_evidence_file_cannot_be_explained(tmp_path, differences):
    f = canonical(tmp_path, cs_extra={"complete": False, "problems": ["the edit was not read"]})
    case = g1.evidence_case("helical", f["py"], f["cs"], differences)
    assert case["verdict"] == "not-explained" and case["unexplained"] == []
    assert case["problems"] == ["the C# evidence is not complete by its own contract: ['the edit was not read']"]


# The C# SystemValue at csharp_log()[7] / python_log()[9]: the evidence keeps what a plain reading of the wire left.

def _zero_logs(python_value, evidence_value, wire_value="__WIRE__"):
    py, cs, wire = python_log("Part2"), csharp_log(), csharp_log()
    py[9] = _call("SystemValue", [], python_value)
    cs[7] = _call("SystemValue", [], evidence_value)
    wire[7] = _call("SystemValue", [], wire_value)
    return py, cs, wire


def test_a_bare_negative_zero_on_the_wire_is_kept_over_the_evidences_plain_reading(tmp_path, differences):
    py, cs, wire = _zero_logs([1.0, -0.0], [1, 0])
    f = canonical(tmp_path, py=py, cs=cs, wire_cs=wire, wire_text="[1,-0]")
    without = g1.evidence_case("helical", f["py"], f["cs"], differences)
    assert without["verdict"] == "not-explained" and without["signedZeros"]["pythonNegative"] == 1
    assert "no C# wire was given" in without["signedZeros"]["limit"]
    kept = g1.evidence_case("helical", f["py"], f["cs"], differences, f["wire"])
    assert kept["verdict"] == "explained" and kept["unexplained"] == []
    assert kept["sources"]["csharpWire"]["bareNegativeZeros"] == 1
    assert kept["sources"]["csharpWire"]["restoredOverEvidence"] == 1
    assert kept["sources"]["csharpWire"]["evidenceAgrees"] is True
    assert kept["signedZeros"] == {"differences": 0, "pythonNegative": 0, "csharpNegative": 0,
                                   "csharpWireGiven": True, "csharpWireHoldsBareNegativeZero": True}
    receipt = g1.receipt_case("helical", f["py"], f["job"], f["receipt"], differences)
    assert receipt["verdict"] == "explained" and receipt["sources"]["csharp"]["bareNegativeZeros"] == 1


def test_a_wire_negative_zero_against_a_python_positive_zero_is_a_difference(tmp_path, differences):
    py, cs, wire = _zero_logs([0.0], [0])
    f = canonical(tmp_path, py=py, cs=cs, wire_cs=wire, wire_text="[-0]")
    assert g1.evidence_case("helical", f["py"], f["cs"], differences)["verdict"] == "explained"   # sign lost
    case = g1.evidence_case("helical", f["py"], f["cs"], differences, f["wire"])
    assert case["verdict"] == "not-explained"
    assert [(d["python"], d["csharp"], d["why"]) for u in _strict_rows(case) for d in u["differing"]] == [
        (0.0, -0.0, "signed zero")]
    assert _sign(_strict_rows(case)[0]["differing"][0]["csharp"]) == -1.0
    assert case["signedZeros"]["csharpNegative"] == 1 and "limit" not in case["signedZeros"]


def test_a_wire_without_the_sign_leaves_python_negative_zero_unexplained_and_says_why(tmp_path, differences):
    py, cs, wire = _zero_logs([-0.0], [0])
    f = canonical(tmp_path, py=py, cs=cs, wire_cs=wire, wire_text="[0]")
    case = g1.evidence_case("helical", f["py"], f["cs"], differences, f["wire"])
    assert case["verdict"] == "not-explained" and case["namedFaults"] == {}
    assert case["signedZeros"]["csharpWireHoldsBareNegativeZero"] is False
    assert "cannot show whether C# passed -0.0 or 0" in case["signedZeros"]["limit"]


@pytest.mark.parametrize("wire_value, key, said", [
    ([2], KEY, "build call seq 8 is not the evidence's"),          # anything but a lost sign differs: refused
    ([0], "gj-m1e-other-000000000000", "is not the result of the evidence's build"),
])
def test_a_wire_that_is_not_the_evidences_build_is_refused(tmp_path, differences, wire_value, key, said):
    py, cs, wire = _zero_logs([0.0], [0], wire_value)
    f = canonical(tmp_path, py=py, cs=cs, wire_cs=wire, key=key)
    with pytest.raises(g1.Refused, match=re.escape(said)):
        g1.evidence_case("helical", f["py"], f["cs"], differences, f["wire"])


def test_unalignable_builds_cannot_be_explained(tmp_path, differences, monkeypatch):
    align = g1.compare.align
    monkeypatch.setattr(g1.compare, "align", lambda a, b: align(a, b, limit=20))
    cs = csharp_log()
    cs[6:6] = [_call(f"DifferentMember{i}", []) for i in range(21)]
    f = canonical(tmp_path, cs=cs)
    case = g1.evidence_case("helical", f["py"], f["cs"], differences)
    assert case["verdict"] == "not-explained" and case["counts"]["aligned"] == 0
    assert any("insertions and deletions apart" in p for p in case["problems"])


def test_exact_diff_must_report_that_it_checked_the_applicable_rules(tmp_path, differences, monkeypatch):
    compare_logs = g1.compare.compare_call_logs

    def without_rules(*args):
        return dict(compare_logs(*args), rules=[])

    monkeypatch.setattr(g1.compare, "compare_call_logs", without_rules)
    f = canonical(tmp_path)
    case = g1.evidence_case("helical", f["py"], f["cs"], differences)
    assert case["verdict"] == "not-explained"
    assert "the exact diff did not check the expected rules and counts" in case["problems"]


@pytest.mark.parametrize("edition", ["34", "32"])
@pytest.mark.parametrize("side, call, field, value", [
    ("python", 2, "args", [1, "", 0, -0.0, 0.0]),
    ("python", 2, "args", [{"variant": "VT_I4", "byref": False, "value": 1}, "", 0, 0.0, 0.0]),
    ("csharp", 0, "out", {"99": "extra"}),
    ("csharp", 0, "index", 0),
])
def test_unapproved_rule_fields_cannot_be_explained(tmp_path, edition, side, call, field, value):
    with open(os.path.join(M1, f"call-differences-{edition}.json"), encoding="utf-8") as handle:
        differences = json.load(handle)
    py, cs = python_log("Part2"), csharp_log()
    (py if side == "python" else cs)[call][field] = value
    fixture = "helical" if edition == "34" else "spur_involute"
    f = canonical(tmp_path, fixture, py=py, cs=cs, revision=differences["solidworksRevision"],
                  py_extra={"solidworks": {"revision": differences["solidworksRevision"]}})
    case = g1.evidence_case(fixture, f["py"], f["cs"], differences)
    assert case["verdict"] == "not-explained"
    assert any("fields outside their rule" in p and field in p for p in case["problems"])


def test_an_argument_rule_cannot_hide_a_strict_difference_outside_its_positions(tmp_path, differences):
    differences = copy.deepcopy(differences)
    differences["rules"].append({
        "id": "first-position-only", "kind": "arguments", "op": "invoke", "member": "GetCount", "count": 1,
        "argIndexes": [0], "phases": {"python": "verify", "csharp": "verify"},
        "reason": "Only argument zero may differ.", "evidence": "Synthetic regression."})
    py, cs = python_log("Part2"), csharp_log()
    py[13]["args"] = [1, -0.0]
    cs[12]["args"] = [2, 0.0]
    f = canonical(tmp_path, py=py, cs=cs)
    case = g1.evidence_case("helical", f["py"], f["cs"], differences)
    assert case["verdict"] == "not-explained"
    assert any("first-position-only" in p and p.endswith(": 1)") for p in case["problems"])


def _mutate_record(path, keys, value):
    with open(path, encoding="utf-8") as handle:
        record = json.load(handle)
    parent = record
    for key in keys[:-1]:
        parent = parent[key]
    parent[keys[-1]] = value
    _write(Path(path), record)


@pytest.mark.parametrize("keys, value, reason", [
    (("ok",), False, "did not report a successful build"),
    (("outcome",), "failed", "did not report a successful build"),
    (("revision",), "32.5.0", "conflicting build attribution (revision)"),
    (("result", "ok"), False, "did not report a successful build"),
    (("result", "solidworks", "revision"), "32.5.0", "evidence's SolidWorks revision"),
    (("result", "library", "name"), "different", "gear-generator library"),
    (("result", "library", "form"), "snippet", "gear-generator library"),
    (("result", "library", "version"), "99.99.99", "library version that disagrees"),
    (("result", "document", "title"), "Part10", "conflicting build document metadata (title)"),
    (("document",), {"title": "Part10"}, "conflicting build document metadata (title)"),
    (("document",), "malformed", "invalid document metadata"),
    (("result", "callLog", "complete"), False, "incomplete call log"),
    (("changeId",), "c_OTHER", "conflicting build attribution"),
    (("extension",), {"id": "different", "entry": "qualification.isolated-edit", "version": "0.4.0"},
     "conflicting build attribution"),
    (("extension",), {}, "invalid extension attribution"),
    (("extension",), "malformed", "invalid extension attribution"),
])
def test_wire_contradictions_are_refused(tmp_path, differences, keys, value, reason):
    f = canonical(tmp_path)
    _mutate_record(f["wire"], keys, value)
    with pytest.raises(g1.Refused, match=re.escape(reason)):
        g1.evidence_case("helical", f["py"], f["cs"], differences, f["wire"])


@pytest.mark.parametrize("keys, value", [(("ok",), False), (("state",), "failed"),
                                         (("outcome", "outcome"), "failed")])
def test_receipt_failure_cannot_be_explained(tmp_path, differences, keys, value):
    f = canonical(tmp_path)
    _mutate_record(f["receipt"], keys, value)
    case = g1.receipt_case("helical", f["py"], f["job"], f["receipt"], differences)
    assert case["verdict"] == "not-explained" and "the C# build did not report ok" in case["problems"]


@pytest.mark.parametrize("keys, value, reason", [
    (("outcome", "extension", "entry"), "qualification.isolated-edit", "extension.entry"),
    (("outcome", "stage"), "rolled-back", "conflicting build attribution (stage)"),
    (("outcome", "revision"), "32.5.0", "conflicting build attribution (revision)"),
    (("outcome", "document"), {"title": "Part10"}, "conflicting build document metadata (title)"),
    (("outcome", "result", "library", "name"), "different", "gear-generator library"),
    (("outcome", "result", "library", "version"), "99.99.99", "library version that disagrees"),
    (("outcome", "extension"), {}, "invalid extension attribution"),
    (("outcome", "extension"), "malformed", "invalid extension attribution"),
    (("outcome", "result", "entry"), "part.read", "part.build library entry"),
])
def test_receipt_from_another_library_or_entry_is_refused(tmp_path, differences, keys, value, reason):
    f = canonical(tmp_path)
    _mutate_record(f["receipt"], keys, value)
    with pytest.raises(g1.Refused, match=re.escape(reason)):
        g1.receipt_case("helical", f["py"], f["job"], f["receipt"], differences)


@pytest.mark.parametrize("field, envelope_value, evidence_value", [
    ("documentRef", "document:one", "document:two"),
    ("configuration", "Default", "Alternate"),
    ("configurationRef", "configuration:one", "configuration:two"),
])
def test_independently_disclosed_build_document_identity_must_agree(
        tmp_path, differences, field, envelope_value, evidence_value):
    f = canonical(tmp_path)
    _mutate_record(f["cs"], ("service", "build", "document"), {field: evidence_value})
    _mutate_record(f["wire"], ("document",), {field: envelope_value})
    with pytest.raises(g1.Refused, match=re.escape(f"conflicting build document metadata ({field})")):
        g1.evidence_case("helical", f["py"], f["cs"], differences, f["wire"])
    _mutate_record(f["receipt"], ("document",), {field: envelope_value})
    _mutate_record(f["receipt"], ("outcome", "document"), {field: evidence_value})
    with pytest.raises(g1.Refused, match=re.escape(f"conflicting build document metadata ({field})")):
        g1.receipt_case("helical", f["py"], f["job"], f["receipt"], differences)


@pytest.mark.parametrize("keys, value, reason", [
    (("plan",), {}, "has no valid plan"),
    (("plan", "sha256"), "", "has no valid plan"),
    (("plan", "recipe"), "", "has no valid plan"),
    (("plan", "opCount"), True, "has no valid plan"),
    (("fixture", "jobSha256"), None, "fixture.jobSha256"),
    (("fixture", "planSha256"), "x" * 64, "fixture.planSha256"),
])
def test_matching_invalid_canonical_plan_identity_is_refused(tmp_path, differences, keys, value, reason):
    f = canonical(tmp_path)
    for side in ("py", "cs"):
        _mutate_record(f[side], keys, value)
    with pytest.raises(g1.Refused, match=re.escape(reason)):
        g1.evidence_case("helical", f["py"], f["cs"], differences)


def test_csharp_evidence_requires_a_nonempty_build_request_key(tmp_path, differences):
    f = canonical(tmp_path)
    _mutate_record(f["cs"], ("service", "build", "requestKey"), "")
    with pytest.raises(g1.Refused, match="has no C# build requestKey"):
        g1.evidence_case("helical", f["py"], f["cs"], differences)


def test_canonical_report_withholds_a_shared_private_document_title(tmp_path, differences):
    title = "CustomerDesignUndisclosed"
    f = canonical(tmp_path, py=python_log(title), cs=csharp_log(title), py_extra={
        "document": {"title": title}, "provenance": {"kind": "m1-reference", "notes": title}},
        cs_extra={"document": {"title": title}})
    report = g1.canonical_report([("helical", f["py"], f["cs"])], [], {}, differences, "0" * 64)
    assert report["cases"][0]["verdict"] == "explained"
    assert title not in json.dumps(report)


def test_the_canonical_command_line(tmp_path):
    f = canonical(tmp_path)
    base = ["--differences", DIFFERENCES]
    ev = ["--evidence", "helical", f["py"], f["cs"]]
    rc = ["--receipt", "helical", f["py"], f["job"], f["receipt"]]
    out_a, out_b = tmp_path / "a.json", tmp_path / "b.json"
    assert g1.main(base + ev + ["--wire", "helical", f["wire"]] + rc + ["--out", str(out_a)]) == 0
    assert g1.main(base + ev + ["--wire", "helical", f["wire"]] + rc + ["--out", str(out_b)]) == 0
    assert out_a.read_bytes() == out_b.read_bytes()
    data = g1.loads(out_a.read_text(encoding="utf-8"))
    assert data["schema"] == "gear-generator/m1-evidence-call-log-comparison" and data["schema"] != g1.REPORT_SCHEMA
    assert [(s["record"], s["csharpEntry"], s["verdict"]) for s in data["summary"]] == [
        ("evidence", "qualification.isolated-edit", "explained"), ("receipt", "part.build", "explained")]
    assert g1.progress.forbidden(data) == [] and str(tmp_path) not in out_a.read_text(encoding="utf-8")
    assert [c["sources"]["csharp"]["file"] for c in data["cases"]] == ["cs.json", "receipt.json"]
    folder, reference = records(_sub(tmp_path, "m0"))
    refused = [ev + ["--case", "helical", folder, reference],          # both shapes at once
               ["--wire", "helical", f["wire"], "--case", "helical", folder, reference],
               ev + ["--wire", "spur_involute", f["wire"]],             # a wire for no evidence case
               ev + ev + ["--wire", "helical", f["wire"]],              # a wire for two
               ev + ["--wire", "helical", f["wire"], "--wire", "helical", f["wire"]],
               [],                                                     # neither shape
               ["--evidence", "helical", f["cs"], f["py"]]]            # the sides swapped
    for i, argv in enumerate(refused):
        assert g1.main(base + argv + ["--out", str(tmp_path / f"r{i}.json")]) == 2, argv
        assert not (tmp_path / f"r{i}.json").exists()
    py, cs, wire = _zero_logs([-0.0], [0])
    g = canonical(_sub(tmp_path, "zero"), py=py, cs=cs, wire_cs=wire, wire_text="[0]")
    assert g1.main(base + ["--evidence", "helical", g["py"], g["cs"], "--out", str(tmp_path / "z.json")]) == 1


# The fresh canonical records of 2026-12-01 (private, not in the repository): the 2026 references, the in-gate
# builds, the independent production builds and SW-Agent's own results files for them.
FRESH = {
    "herringbone_grooved": ("call-differences-34.json", "gear-m1-canonical-reference-26-20261201-150329",
                           "gear-m1-proof-gearregion26-herringbone_grooved-20261201-170545/checked-170929",
                           "SwAgentData-gearregion26/results/j_01M8ST8XXRM4QWNJ094TP4JBEW.json",
                           "gear-m1-proof-gearregion26-herringbone_grooved-20261201-170201",
                           "herringbone_grooved-gj-m1q-herringbone-grooved-080c0526dd03"),
    "helical": ("call-differences-34.json", "gear-m1-canonical-reference-26-20261201-150329",
                "gear-m1-proof-gearcopy26-helical-20261201-153753", "SwAgentData-gearcopy26/results/"
                "j_01M8SN80WX3THJCP69T1RQYHBP.json", "gear-m1-proof-gearcopy26-helical-20261201-153500",
                "helical-gj-m1q-helical-256e1320c22c"),
    "spur_involute": ("call-differences-34.json", "gear-m1-canonical-reference-26-20261201-150329",
                      "gear-m1-proof-gearproof26-spur_involute-20261201-152322", "SwAgentData-gearproof26/results/"
                      "j_01M8SMDEJ0HCNQ249VQJRK8S2M.json", "gear-m1-proof-gearproof26-spur_involute-20261201-152055",
                      "spur_involute-gj-m1q-spur-involute-c6e9f320e2ba"),
    "spur_involute_24": ("archive/call-differences-32-86f8c047.json", "gear-m1-canonical-reference-24-20261201-144245",
                         "gear-m1-proof-gearspatial24-spur_involute-20261201-152906", "SwAgentData-gearspatial24/"
                         "results/j_01M8SMQYB25EA195TN06ZH1AFP.json",
                         "gear-m1-proof-gearspatial24-spur_involute-20261201-152825",
                         "spur_involute-gj-m1q-spur-involute-3341a240e2f7")}


def _fresh(key):
    """The records under GEAR_M1_RUN_RECORDS (opt-in, as the archived ones); SW-Agent's own results files are read
    from beside it when it is the host's Temp folder (AppData/Local/SwAgentData-*), else from inside it."""
    if not RUNS:
        return None
    local = os.path.dirname(os.path.normpath(RUNS)) if os.path.basename(os.path.normpath(RUNS)) == "Temp" else RUNS
    diffs, ref_dir, ingate, wire, prod, stem = FRESH[key]
    fixture = key.replace("_24", "")
    found = (glob.glob(os.path.join(RUNS, ref_dir, f"m1-reference-{fixture}-*.json")),
             glob.glob(os.path.join(RUNS, ingate, f"m1-csharp-ingate-{fixture}-*.json")))
    paths = (os.path.join(local, wire), os.path.join(RUNS, prod, stem + ".job.json"),
             os.path.join(RUNS, prod, stem + ".build.receipt.json"))
    if any(len(f) != 1 for f in found) or not all(os.path.isfile(p) for p in paths):
        return None
    return os.path.join(M1, diffs), fixture, found[0][0], found[1][0], *paths


@pytest.mark.parametrize("key, verdict", [("helical", "not-explained"), ("spur_involute", "explained"),
                                          ("spur_involute_24", "explained"), ("herringbone_grooved", "explained")])
def test_fresh_canonical_records(key, verdict):
    got = _fresh(key)
    if got is None:
        pytest.skip("the private fresh M1 records are not on this machine (GEAR_M1_RUN_RECORDS)")
    diffs, fixture, ref, ingate, wire, job, receipt = got
    with open(diffs, encoding="utf-8") as handle:
        differences = json.load(handle)
    cases = [g1.evidence_case(fixture, ref, ingate, differences, wire),
             g1.receipt_case(fixture, ref, job, receipt, differences)]
    for case in cases:
        assert case["verdict"] == verdict and case["problems"] == [] and case["namedFaults"] == {}
        assert case["outOfScope"] == [] and all(r["ok"] and r["resultsHeld"] for r in case["rules"])
        assert case["atM0ArgumentTolerance"]["unexplained"] == 0 and case["python"]["provenance"] == {
            "kind": "m1-reference"}
    assert cases[0]["sources"]["csharpWire"]["evidenceAgrees"] is True
    if key == "herringbone_grooved":
        for case in cases:
            assert case["counts"]["aligned"] == 3771 and case["counts"]["unexplained"] == 0
            assert case["strict"]["variantsAsDeclared"]["AccessSelections 1 VT_DISPATCH"] == 1
            assert case["strict"]["variantsAsDeclared"]["ModifyDefinition 2 VT_DISPATCH"] == 1
    if key != "helical":
        return
    # The one-ulp twist is gone in both fresh C# builds; four signed zeros remain, which neither wire can settle.
    for case in cases:
        assert [(u["python"]["seq"], u["csharp"]["seq"], u["python"]["member"], d["at"], repr(d["python"]),
                 repr(d["csharp"])) for u in case["unexplained"] for d in u["differing"]] == [
            (p, c, "ArrayData", at, "-0.0", "0") for p, c in ((1295, 1293), (1309, 1307)) for at in ("[9]", "[10]")]
        assert case["signedZeros"]["csharpWireHoldsBareNegativeZero"] is False and "limit" in case["signedZeros"]
