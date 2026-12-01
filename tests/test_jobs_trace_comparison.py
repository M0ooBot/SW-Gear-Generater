"""probe/csharp/compare.py's call-log diff (PLAN-MCP §2.7 guard 1): what it aligns, what it compares, what a rule may
explain, and probe/csharp/differences-34.json held to the schema and to the 2026 run's measured shape. No COM."""

import copy
import importlib.util
import json
import os
import random
import sys
import time

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = os.path.join(REPO, "probe", "csharp")


def _load(name, file):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, os.path.join(PROBE, file))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


compare = _load("m0_compare", "compare.py")


def entry(seq, member, args=(), op="invoke", **extra):
    e = {"seq": seq, "phase": "build", "op": op, "member": member, "args": list(args), "error": None, "ms": 0.1}
    if op == "invoke":
        e["result"] = None
    e.update(extra)
    return e


def kit(seq, member, args=(), note="SW-Agent's Kit does this (Python: a call of its own)"):
    return {"seq": seq, "phase": "batch", "op": "kit", "member": member, "args": list(args), "note": note}


def numbered(entries):
    for i, e in enumerate(entries, start=1):
        e["seq"] = i
    return entries


def rule(identifier, kind, member=None, count=1, op="invoke", **extra):
    out = {"id": identifier, "kind": kind, "count": count, "reason": "Measured on the run and explained here.",
           "evidence": "the run's seq numbers", **extra}
    if kind != "renamed":
        out.update(op=op, member=member)
    return out


def diff(python, csharp, rules=(), title_py="Part1", title_cs="Part2"):
    return compare.compare_call_logs(python, csharp, list(rules), title_py, title_cs)


# -- return values ----------------------------------------------------------------------------------------------------


def test_a_changed_return_value_is_a_difference():
    python = [entry(1, "GetEquationMgr", result={"object": "CDispatch"}),
              entry(2, "Add2", [-1, '"A"= 1', True], result=0)]
    csharp = copy.deepcopy(python)
    csharp[0]["result"] = {"object": "com"}
    assert diff(python, csharp)["ok"]                                   # two objects are equal, whatever their type
    csharp[1]["result"] = -1                                            # Add2 refused: same call, different answer
    report = diff(python, csharp)
    assert not report["ok"] and report["unexplained"] == [
        {"python": {"seq": 2, "op": "invoke", "member": "Add2"}, "csharp": {"seq": 2, "op": "invoke", "member": "Add2"},
         "differing": ["result"]}]
    assert diff(python, csharp, [rule("r", "arguments", "Add2", argIndexes=["result"])])["ok"]
    assert not diff(python, csharp, [rule("r", "arguments", "Add2", argIndexes=[0])])["ok"]


@pytest.mark.parametrize("python_result, csharp_result, same", [
    (25.0, 25, True),                       # a double and an int that are the same number
    (True, 1, False),                       # a bool is never a number
    ({"object": "CDispatch"}, None, False),  # an object against nothing: GetNextFeature ended early on one side
    ("Part1", "Part2", True),               # each side's own title
    ("Plane1@Part1", "Plane1@Part2", True),
    ("Blank", "Blank1", False),             # a name SolidWorks kept differently
    (0.01, 0.01 * (1 + 1e-9), False),       # beyond the argument tolerance
])
def test_results_are_compared_after_the_documented_normalisation(python_result, csharp_result, same):
    report = diff([entry(1, "Name", result=python_result)], [entry(1, "Name", result=csharp_result)])
    assert report["ok"] is same, report
    assert report["normalised"]["resultsCompared"] == 1


def test_a_result_on_one_side_only_is_a_difference_and_none_on_both_is_counted():
    with_result, without = entry(1, "GetTitle", result="Part1"), entry(1, "GetTitle")
    del without["result"]
    assert diff([with_result], [without])["unexplained"][0]["differing"] == ["result"]
    report = diff([copy.deepcopy(without)], [without])
    assert report["ok"] and report["normalised"]["invokesWithoutResult"] == 1


def test_two_errors_with_different_hresults_differ():
    def failed(hresult, kind):
        e = entry(1, "AddDimension2", [0.0, 0.0, 0.0])
        del e["result"]
        e["error"] = {"type": kind, "text": "x", "hresult": hresult}
        return e
    assert diff([failed("0x80020009", "com_error")], [failed("0x80020009", "COMException")])["ok"]
    report = diff([failed("0x80020009", "com_error")], [failed("0x80010001", "COMException")])
    assert report["unexplained"][0]["differing"] == ["error"]


# -- kit entries ------------------------------------------------------------------------------------------------------


def test_a_kit_entry_must_be_explained_and_only_by_name_and_arguments():
    python = numbered([entry(0, "SetUserPreferenceToggle", [10, False]), entry(0, "GetTitle", result="Part1"),
                       entry(0, "SetUserPreferenceToggle", [10, True])])
    csharp = numbered([kit(0, "Kit.Prefs.With", ["swInputDimValOnCreate", False]), entry(0, "GetTitle", result="Part2"),
                       kit(0, "Kit.Prefs.With end")])
    report = diff(python, csharp)
    assert not report["ok"] and len(report["unexplained"]) == 4 and report["aligned"] == 1
    off = rule("off", "renamed", python={"op": "invoke", "member": "SetUserPreferenceToggle", "args": [10, False]},
               csharp={"op": "kit", "member": "Kit.Prefs.With", "args": ["swInputDimValOnCreate", False]})
    back = rule("back", "renamed", python={"op": "invoke", "member": "SetUserPreferenceToggle", "args": [10, True]},
                csharp={"op": "kit", "member": "Kit.Prefs.With end", "args": []})
    assert diff(python, csharp, [back, off])["ok"]                     # each rule takes its own call, in any order
    python[2]["args"] = [10, False]                                     # the preference put back wrong
    report = diff(python, csharp, [back, off])
    assert not report["ok"]
    assert [r["found"] for r in report["rules"]] == [0, 1]
    assert {"python": {"seq": 3, "op": "invoke", "member": "SetUserPreferenceToggle"}} in report["unexplained"]


def test_a_rule_without_arguments_still_takes_every_call_of_its_member():
    python = numbered([entry(0, "SetUserPreferenceToggle", [10, False]),
                       entry(0, "SetUserPreferenceToggle", [10, False])])
    loose = diff(python, [], [rule("r", "python-only", "SetUserPreferenceToggle", count=2)])
    narrow = diff(python, [], [rule("r", "python-only", "SetUserPreferenceToggle", count=2, args=[10, True])])
    assert loose["ok"] and not narrow["ok"] and narrow["rules"][0]["found"] == 0


def test_kit_entries_are_the_csharp_logs_only_and_carry_their_note():
    good = [kit(1, "Kit.Batch"), entry(2, "GetTitle", result="Part1")]
    assert compare._entry_problems(good, "build", compare.CSHARP) == []
    assert any("op is not one of" in p for p in compare._entry_problems(good, "build", compare.PYTHON))
    no_note = [kit(1, "Kit.Batch", note=" ")]
    assert any("note" in p for p in compare._entry_problems(no_note, "build", compare.CSHARP))


@pytest.mark.parametrize("bad, said", [
    (rule("r", "python-only", "Kit.Batch", op="kit"), "{op, member}"),                # Python never has a kit entry
    (rule("r", "renamed", python={"op": "kit", "member": "Kit.Batch"},
          csharp={"op": "put", "member": "CommandInProgress"}), "python {op, member}"),
    (rule("r", "python-only", "X", argIndexes=[0]), "arguments rule only"),
    (rule("r", "arguments", "X", argIndexes=["results"]), "argIndexes"),
    (rule("r", "arguments", "X", argIndexes=[]), "argIndexes"),
    (rule("r", "python-only", "X", args=10), "args is not a list"),
    (rule("r", "renamed", python={"op": "invoke", "member": "A"}, csharp={"op": "invoke", "member": "B"}, args=[]),
     "inside its python or csharp half"),
])
def test_a_rule_that_could_explain_more_than_it_says_is_refused(bad, said):
    problems = compare.differences_problems({"schema": compare.DIFFERENCES_SCHEMA, "schemaVersion": 1, "rules": [bad]})
    assert any(said in p for p in problems), problems


def test_a_csharp_only_kit_rule_and_argument_parts_by_name_are_accepted():
    rules = [rule("k", "csharp-only", "Kit.Batch", op="kit"),
             rule("a", "arguments", "GetErrorCode2", argIndexes=[0, "out:0", "result", "error", "index"])]
    data = {"schema": compare.DIFFERENCES_SCHEMA, "schemaVersion": 1, "rules": rules}
    assert compare.differences_problems(data) == []


# -- alignment --------------------------------------------------------------------------------------------------------


def _lcs_length(a, b):
    row = [0] * (len(b) + 1)
    for x in a:
        previous = 0
        for j, y in enumerate(b, start=1):
            previous, row[j] = row[j], previous + 1 if x == y else max(row[j], row[j - 1])
    return row[-1]


def test_the_alignment_is_a_longest_common_subsequence_in_order():
    chance = random.Random(20261201)
    for _ in range(300):
        a = [chance.choice("abcd") for _ in range(chance.randrange(0, 30))]
        b = [chance.choice("abcd") for _ in range(chance.randrange(0, 30))]
        pairs = compare.align(a, b)
        assert len(pairs) == _lcs_length(a, b)
        assert all(a[i] == b[j] for i, j in pairs)
        assert all(i1 < i2 and j1 < j2 for (i1, j1), (i2, j2) in zip(pairs, pairs[1:]))


def test_long_logs_a_few_calls_apart_align_in_linear_time():
    members = ["FirstFeature", "Name", "GetNextFeature", "GetTypeName2", "GetEquationMgr", "Add2", "Equation",
               "SelectByID2", "ClearSelection2", "SystemValue"]
    chance = random.Random(7)
    python = [entry(i, chance.choice(members)) for i in range(1, 40001)]
    csharp = copy.deepcopy(python)
    for at in (5, 19000, 39990):
        del csharp[at]
    csharp.insert(100, entry(0, "put_Name", op="put"))
    numbered(csharp)
    started = time.perf_counter()
    report = diff(python, csharp)
    assert time.perf_counter() - started < 5.0                  # difflib took about 9 s at 17,000 entries
    assert report["aligned"] == 39997 and len(report["unexplained"]) == 4


def test_logs_too_far_apart_are_not_aligned_and_fail():
    report = diff([entry(i, "A") for i in range(1, 1202)], [entry(i, "B") for i in range(1, 1202)])
    assert not report["ok"] and report["aligned"] == 0 and "notAligned" in report


def test_a_reordered_call_is_never_aligned_away():
    python = numbered([entry(0, "A"), entry(0, "B"), entry(0, "C")])
    csharp = numbered([entry(0, "A"), entry(0, "C"), entry(0, "B")])
    report = diff(python, csharp)
    assert not report["ok"] and len(report["unexplained"]) == 2
    one_way = [rule("b", "python-only", "B"), rule("c", "csharp-only", "B")]
    other = [rule("b", "python-only", "C"), rule("c", "csharp-only", "C")]
    assert diff(python, csharp, one_way)["ok"] != diff(python, csharp, other)["ok"]   # exactly one names what moved


# -- differences-34.json ----------------------------------------------------------------------------------------------


DIFFERENCES_34 = os.path.join(PROBE, "differences-34.json")


def _differences():
    with open(DIFFERENCES_34, encoding="utf-8") as handle:
        return json.load(handle)


def test_the_2026_differences_are_well_formed_narrow_and_redacted():
    data = _differences()
    assert compare.differences_problems(data) == []
    assert compare.unredacted_paths(data) == []
    for r in data["rules"]:
        assert r["count"] == 1
        halves = [r["python"], r["csharp"]] if r["kind"] == "renamed" else [r]
        assert all("args" in h for h in halves), r["id"]      # every rule is held to the exact call it explains


def _measured_2026_shape():
    """The 2026 run's build log in outline: the calls around each difference, with the arguments measured (the full
    complete logs have 2111 Python and 2109 C# entries)."""
    template = {"path": "<redacted>", "ext": ".prtdot"}
    common_head = [entry(0, "GetTitle", result="Part3"), entry(0, "GetPathName", result=""),
                   entry(0, "GetType", result=1)]
    middle = [entry(0, "SystemValue", result=0.0405), entry(0, "Name", result="Width")]
    tail = [entry(0, "GetType", result=1), entry(0, "ForceRebuild3", [False], result=True),
            entry(0, "GetConstrainedStatus", result=3)]
    python = numbered(
        [entry(0, "GetUserPreferenceToggle", [10], result=True), entry(0, "SetUserPreferenceToggle", [10, False]),
         entry(0, "GetDocumentTemplate", [1, "", 0, 0.0, 0.0], result=template),
         entry(0, "NewDocument", [template, 0, 0.0, 0.0], result={"object": "CDispatch"})]
        + copy.deepcopy(common_head) + [entry(0, "CommandInProgress", [True], op="put")]
        + copy.deepcopy(middle[:1]) + [entry(0, "Name", ["Width"], op="put")] + copy.deepcopy(middle[1:])
        + [entry(0, "CommandInProgress", [False], op="put")] + copy.deepcopy(tail)
        + [entry(0, "SetUserPreferenceToggle", [10, True])])
    csharp_head = copy.deepcopy(common_head)
    csharp_head[0]["result"] = "Part4"
    csharp = numbered(
        [kit(0, "ctx.Document")] + csharp_head
        + [kit(0, "Kit.Batch"), kit(0, "Kit.Prefs.With", ["swInputDimValOnCreate", False])]
        + copy.deepcopy(middle[:1]) + [entry(0, "Name", ["Width"], op="put")] + copy.deepcopy(middle[1:])
        + [kit(0, "Kit.Prefs.With end"), kit(0, "Kit.Batch end")] + copy.deepcopy(tail))
    return python, csharp


def test_the_2026_rules_explain_the_measured_differences_each_once():
    python, csharp = _measured_2026_shape()
    report = compare.compare_call_logs(python, csharp, _differences()["rules"], "Part3", "Part4")
    assert report["ok"], report
    assert all(r["found"] == r["count"] == 1 for r in report["rules"])
    assert len(report["explained"]) == 7 and report["aligned"] == 9


def test_2024_rules_account_for_both_writes_of_the_initially_disabled_prompt():
    python, csharp = _measured_2026_shape()
    python[0]["result"] = False
    python[-1]["args"] = [10, False]
    with open(os.path.join(PROBE, "differences-32.json"), encoding="utf-8") as handle:
        data = json.load(handle)
    assert not compare.differences_problems(data)
    assert not compare.unredacted_paths(data)
    report = compare.compare_call_logs(python, csharp, data["rules"], "Part3", "Part4")
    assert report["ok"] and all(r["found"] == r["count"] == 1 for r in report["rules"])
    python[-1]["args"] = [10, True]
    bad = compare.compare_call_logs(python, csharp, data["rules"], "Part3", "Part4")
    assert not bad["ok"]
    assert any(r["id"] == "dimension-dialog-restore" and r["found"] == 0 for r in bad["rules"])


def test_the_2026_rules_do_not_cover_the_reference_log_gap_or_a_changed_call():
    python, csharp = _measured_2026_shape()
    rules = _differences()["rules"]
    gap = [e for e in python if not (e["op"] == "put" and e["member"] == "Name")]     # the 13:06 reference's log
    report = compare.compare_call_logs(numbered(gap), csharp, rules, "Part3", "Part4")
    assert not report["ok"] and report["unexplained"] == [{"csharp": {"seq": 8, "op": "put", "member": "Name"}}]
    python, csharp = _measured_2026_shape()
    python[-1]["args"] = [10, False]                       # the user's preference not put back as it was read
    report = compare.compare_call_logs(python, csharp, rules, "Part3", "Part4")
    assert not report["ok"] and {r["id"]: r["found"] for r in report["rules"]}["dimension-dialog-restore"] == 0
    python, csharp = _measured_2026_shape()
    python.insert(5, entry(0, "SetUserPreferenceToggle", [10, False]))      # one call more than the rules say
    report = compare.compare_call_logs(numbered(python), csharp, rules, "Part3", "Part4")
    assert not report["ok"]
