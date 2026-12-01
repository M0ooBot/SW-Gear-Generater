"""M1 guard 1 on SOLIDWORKS 2024 (probe/results/csharp/m1/call-differences-32.json): the edition's differences file is
valid for both comparators, is for 32.5.0, is scoped to the measured fixtures on 2024 and names the rest as missing.
Its preference rules are held to what the real Python build does: swcom.Session.begin_build and end_build are driven
against a fake application whose swInputDimValOnCreate starts off (as on the 2024 host), and they put back off. No
SolidWorks; synthetic logs for the comparator."""

import hashlib
import importlib.util
import json
import os
import re
import sys

import pytest

from gear_generator import swcom

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = os.path.join(REPO, "probe", "csharp")
M1 = os.path.join(REPO, "probe", "results", "csharp", "m1")
D32 = os.path.join(M1, "call-differences-32.json")
HISTORIC_D32 = os.path.join(M1, "archive", "call-differences-32-86f8c047.json")
D34 = os.path.join(M1, "call-differences-34.json")


def _load(name, file):
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, os.path.join(PROBE, file))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


g1 = _load("m1_calllog", "m1_calllog.py")
pq = _load("parts_qualification", "parts_qualification.py")


def _json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module")
def d32():
    return _json(D32)


def _rule(data, rule_id):
    return next(r for r in data["rules"] if r["id"] == rule_id)


class _App:
    """The two ISldWorks members begin_build and end_build reach, holding one toggle as SolidWorks would."""

    def __init__(self, dim_dialog):
        self.toggles = {10: dim_dialog}

    def GetUserPreferenceToggle(self, which):  # noqa: N802 - the COM member's name
        return self.toggles[which]

    def SetUserPreferenceToggle(self, which, value):  # noqa: N802
        self.toggles[which] = value


def _real_build_frame(dim_dialog):
    """The entries the real Session.begin_build and end_build log, and the toggle they leave."""
    app = _App(dim_dialog)
    session = swcom.Session(app, (32, 5, 0), 0)
    log = swcom.start_call_log()
    try:
        session.begin_build()
        inside = app.toggles[10]
        session.end_build()
    finally:
        swcom.stop_call_log()
    return [{k: e[k] for k in ("op", "member", "args", "result")} for e in log.entries], inside, app.toggles[10]


def test_real_python_puts_back_the_disabled_dimension_preference(d32):
    entries, inside, after = _real_build_frame(False)
    assert entries == [
        {"op": "invoke", "member": "GetUserPreferenceToggle", "args": [10], "result": False},
        {"op": "invoke", "member": "SetUserPreferenceToggle", "args": [10, False], "result": None},
        {"op": "invoke", "member": "SetUserPreferenceToggle", "args": [10, False], "result": None},
    ]
    assert inside is False and after is False
    read, off, restore = (_rule(d32, i) for i in ("dimension-dialog-read", "dimension-dialog-off",
                                                     "dimension-dialog-restore"))
    assert [read["member"], read["args"], read["result"]] == [entries[0]["member"], entries[0]["args"],
                                                               entries[0]["result"]]
    for rule, entry in ((off, entries[1]), (restore, entries[2])):
        assert {k: rule["python"][k] for k in ("op", "member", "args", "result")} == entry
    assert d32["hostPreference"]["inputDimValOnCreate"] is False


def test_a_host_with_the_dialog_on_gets_true_back_so_the_2024_rule_is_host_bound(d32):
    entries, inside, after = _real_build_frame(True)
    assert entries[0]["result"] is True and entries[2]["args"] == [10, True]
    assert inside is False and after is True
    assert _rule(d32, "dimension-dialog-restore")["python"]["args"] != entries[2]["args"]
    assert _rule(_json(D34), "dimension-dialog-restore")["python"]["args"] == entries[2]["args"]


def test_the_file_is_valid_for_32_5_0_and_scoped_to_what_was_measured(d32):
    assert g1.differences_problems(d32) == []
    assert pq.differences_problems(d32) == []
    assert d32["solidworksRevision"] == "32.5.0" and d32["namedFaults"] == []
    assert d32["verifiedOn"] == ["spur_involute", *d32["additionalBuildEvidence"]]
    assert all(r["fixtures"] == d32["verifiedOn"] for r in d32["rules"])
    assert "spur_arcs" in d32["verifiedOn"]
    assert sorted(d32["notVerified"]["fixtures"] + d32["verifiedOn"]) == sorted(pq.fixture_names())
    assert {r["id"] for r in d32["rules"]} == {r["id"] for r in _json(D34)["rules"]}


def test_historical_ledger_hash_is_unchanged():
    with open(HISTORIC_D32, "rb") as handle:
        assert hashlib.sha256(handle.read()).hexdigest() == (
            "86f8c047b707627c02b88af27fc70826d9ab32eed7405dfe3458e55afd58c4ac")


@pytest.mark.parametrize(("fixture", "member", "index", "out_of_scope"), [
    ("spur_arcs", "Select4", 1, "layout_line_axis"),
    ("herringbone_grooved", "AccessSelections", 1, "helical"),
    ("herringbone_grooved", "ModifyDefinition", 2, "helical"),
    ("bevel", "SelectByID2", 7, "ring_internal"),
    ("crown", "SelectByID2", 7, "ring_internal"),
])
def test_observed_typed_null_is_exact_and_scoped(d32, fixture, member, index, out_of_scope):
    value = {"variant": "VT_DISPATCH", "byref": False, "value": None}
    part = str(index)
    strict = g1._Strict(d32["normalisations"], fixture)
    assert strict.allows_variant(value, "invoke", member, part)
    assert not strict.allows_variant(dict(value, value="unexpected"), "invoke", member, part)
    assert not strict.allows_variant(dict(value, byref=True), "invoke", member, part)
    assert not strict.allows_variant(dict(value, variant="VT_UNKNOWN"), "invoke", member, part)
    assert not strict.allows_variant(value, "get", member, part)
    assert not strict.allows_variant(value, "invoke", member, "0")
    assert not g1._Strict(d32["normalisations"], out_of_scope).allows_variant(value, "invoke", member, part)
    args = [True] * index
    call = {"op": "invoke", "member": member, "args": [*args, value], "result": True}
    assert strict.pair(call, dict(call, args=[*args, None])) == []
    assert strict.pair(call, dict(call, args=[*args, {"object": "com"}]))


PRIVATE = re.compile(r"Part\d+|\b[cj]_[0-9A-Z]{20,}|document:[0-9a-f]{8}|state:[0-9a-f]{8}|artifact:|\bs-[0-9a-f]{12}"
                     r"|\bgj-m1|[A-Za-z]:\\|/mnt/|/home/|Users[\\/]", re.IGNORECASE)


@pytest.mark.parametrize("path", [D32, os.path.join(M1, "sw2024", "GUARD-1.md")])
def test_no_titles_ids_tokens_or_local_paths(path):
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    assert PRIVATE.findall(text) == []


# -- the comparator over a synthetic 2024 pair --------------------------------------------------------------------

OPS = [{"op": "NewPart", "template": ""}, {"op": "Rebuild"}]
TEMPLATE = {"path": "<redacted>", "ext": ".prtdot"}
TRIG = '"Gear Generator Trig Check"= sin ( 90 )'


def _call(member, args=(), result=None, op="invoke"):
    entry = {"op": op, "member": member, "args": list(args), "error": None}
    if op == "invoke":
        entry["result"] = result
    return entry


def _kit(member, args=()):
    return {"op": "kit", "member": member, "args": list(args)}


def _records(tmp_path, dim_dialog, revision="32.5.0", fixture_ops=OPS):
    frame, _, _ = _real_build_frame(dim_dialog)   # the real begin_build / end_build calls, as logged
    py = [dict(e, error=None) for e in frame[:2]] + [
        _call("GetDocumentTemplate", [1, "", 0, 0.0, 0.0], TEMPLATE),
        _call("NewDocument", [TEMPLATE, 0, 0.0, 0.0], {"object": "CDispatch"}), _call("GetTitle", [], "Part1"),
        _call("Add2", [-1, TRIG, True], 0), _call("Delete", [0], 0), _call("CommandInProgress", [True], op="put"),
        _call("GetCount", [], 3), _call("CommandInProgress", [False], op="put"), _call("GetType", [], 1),
        _call("ForceRebuild3", [False], True), _call("GetCount", [], 3)] + [dict(frame[2], error=None)]
    cs = [_kit("ctx.Document"), _call("GetTitle", [], "Part2"), _call("Add2", [-1, TRIG, True], 0),
          _call("Delete", [0], 0), _kit("Kit.Batch"), _kit("Kit.Prefs.With", ["swInputDimValOnCreate", False]),
          _call("GetCount", [], 3), _kit("Kit.Prefs.With end"), _kit("Kit.Batch end"), _call("GetType", [], 1),
          _call("ForceRebuild3", [False], True), _call("GetCount", [], 3)]
    py = [dict(e, seq=i, phase="build") for i, e in enumerate(py, start=1)]
    cs = [dict(e, seq=i, phase="") for i, e in enumerate(cs, start=1)]
    folder = tmp_path / "build"
    folder.mkdir()
    digest = hashlib.sha256(json.dumps(fixture_ops, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    (folder / "job.json").write_text(json.dumps({"requestKey": "k", "plan": {"ops": OPS}}), encoding="utf-8")
    (folder / "full.json").write_text(json.dumps({"changeId": "c", "extension": {"development": True}, "result": {
        "requestKey": "k", "job": "part.build", "solidworks": {"revision": revision}, "document": {"title": "Part2"},
        "library": {"name": "gear-generator", "version": "0.4.0", "form": "library"},
        "callLog": {"format": 1, "complete": True, "problems": [], "untracedReached": [], "entries": cs},
        "readLog": {"entries": []}}}), encoding="utf-8")
    reference = tmp_path / "reference.json"
    reference.write_text(json.dumps({
        "schema": "gear-generator/m0-evidence", "side": "python-reference", "solidworks": {"revision": revision},
        "plan": {"kind": "spur", "recipe": "A", "opCount": len(OPS), "sha256": digest},
        "document": {"title": "Part1"}, "tool": {"name": "test", "commit": "0" * 40},
        "callLog": {"format": 1, "complete": True, "problems": [], "untracedReached": [], "phases": {"build": py}}}),
        encoding="utf-8")
    return str(folder), str(reference)


def test_the_2024_rules_explain_a_build_whose_host_had_the_dialog_off(tmp_path, d32):
    case = g1.compare_case("spur_involute", *_records(tmp_path, False), d32)
    assert case["verdict"] == "explained" and case["problems"] == [] and case["unexplained"] == []
    assert all(r["ok"] and r["resultsHeld"] for r in case["rules"])


def test_the_2026_rules_do_not_explain_it(tmp_path):
    d34 = dict(_json(D34), solidworksRevision="32.5.0")
    case = g1.compare_case("spur_involute", *_records(tmp_path, False), d34)
    assert case["verdict"] == "not-explained"
    assert {r["id"]: r["ok"] for r in case["rules"]}["dimension-dialog-restore"] is False


def test_a_host_with_the_dialog_on_is_not_explained_by_the_2024_rules(tmp_path, d32):
    case = g1.compare_case("spur_involute", *_records(tmp_path, True), d32)
    assert case["verdict"] == "not-explained"


def test_no_2024_rule_reaches_a_fixture_not_measured_on_2024(tmp_path, d32):
    fixture = "layout_line_axis"
    assert fixture in d32["notVerified"]["fixtures"]
    case = g1.compare_case(fixture, *_records(tmp_path, False), d32)
    assert case["verdict"] == "not-explained" and case["counts"]["explained"] == 0


def test_another_revision_is_refused(tmp_path, d32):
    with pytest.raises(g1.Refused):
        g1.compare_case("spur_involute", *_records(tmp_path, False, revision="34.0.0"), d32)
