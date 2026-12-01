"""The M0 spur trial's C# (probe/csharp/spur/*.csx) and its join script (probe/csharp/join_spur.py), PLAN-MCP §4 and
phase M0.

On any machine: the pieces join into one method body under SW-Agent's 65,536 UTF-16 unit limit, with no type of
their own, no comment left and nothing SW-Agent's script contract refuses; the C# reader's op table is gears/base.py's
for every op jobs/model.M0_OPS names, so a field added to an op cannot be read past; the constants the C# passes to
SolidWorks are findings.py's; every COM member the C# logs is one swcom reaches, and every member swcom reaches for
a plain spur is one the C# logs; it never saves, opens, closes or toggles a preference by hand; and its result
carries swbuild.BuildResult's fields.

On Windows with an SW-Agent worker folder in GEAR_SWAGENT_WORKER (and a .NET 10 SDK): both variants compile through
that worker's own QueryEmitter, and the build runs offline on the fixture job against fake/FakeRun.cs's fake
SolidWorks with SW-Agent's own ScriptContext, Kit runtime and result walker, step for step as swbuild.build runs the
same plan on tests/test_swbuild.py's FakeSolidWorks, a failure included.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import os
import re
import sys
import typing
from pathlib import Path

import pytest

from gear_generator import findings, swbuild
from gear_generator.gears import base
from gear_generator.gears.__main__ import parse_spec
from gear_generator.jobs import model, serialise

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "jobs" / "spur_m1.5_z25_bore10_A.json"
SWCOM = ROOT / "src" / "gear_generator" / "swcom.py"


def _load_join():
    spec = importlib.util.spec_from_file_location("join_spur", ROOT / "probe" / "csharp" / "join_spur.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["join_spur"] = module
    spec.loader.exec_module(module)
    return module


join_spur = _load_join()


def _source(name: str) -> str:
    return (join_spur.PIECES / name).read_text(encoding="utf-8")


def _code(variant: str = "build") -> str:
    """The joined body with every string and char literal blanked: what is left is code."""
    return "\n".join(join_spur.code_outside_strings(line) for line in join_spur.checked(variant=variant).splitlines())


# -- the join -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("variant", join_spur.VARIANTS)
def test_the_pieces_join_into_one_body_under_the_limit(variant):
    body = join_spur.checked(variant=variant)
    assert join_spur.code_units(body) <= join_spur.MAX_CODE_UNITS == 65_536
    lines = body.splitlines()
    assert lines and all(line and line == line.strip() for line in lines)
    assert not any(line.startswith("//") for line in lines)
    names = [p.name for p in join_spur.pieces(variant=variant)]
    assert names[-1] == f"main_{variant}.csx" and names[:-1] == sorted(names[:-1])
    assert not any(n.startswith("main_") for n in names[:-1])


def test_the_build_leaves_room_and_is_the_bigger():
    build, read = (join_spur.code_units(join_spur.checked(variant=v)) for v in ("build", "read"))
    assert read < build < join_spur.MAX_CODE_UNITS


def test_units_are_utf16_code_units():
    assert join_spur.code_units("×") == 1 and join_spur.code_units("\U0001F600") == 2


@pytest.mark.parametrize("line, why", [
    ("public static class Foo {", "declares a type"),
    ("record Point(double X);", "declares a type"),
    ("struct S { }", "declares a type"),
    ("interface IThing {", "declares a type"),
    ("var x = 1; // a note", "comment after code"),
    ("var x = /* a */ 1;", "block comment"),
    ("#line 1 \"x\"", "preprocessor"),
    ("async void Go() { }", "async or await"),
    ("var t = await x;", "async or await"),
    ("var s = \"open;", "not closed"),
])
def test_the_join_refuses_what_a_snippet_cannot_be(line, why):
    with pytest.raises(join_spur.JoinError, match=why):
        join_spur.strip_piece(line + "\n", "x.csx")


@pytest.mark.parametrize("line", [
    'record["name"] = kept;',
    "var record = Record(handle);",
    'var url = "http://x//y";',
    "var c = '\"';",
    "var q = '\\'';",
    'var s = $"{(a ? "x" : "y")} // not a comment";',
    'var v = @"C:\\path\\""quoted""";',
])
def test_the_join_keeps_code_that_only_looks_refused(line):
    assert join_spur.strip_piece(line + "\n", "x.csx") == [line]


def test_out_never_writes_over_a_file(tmp_path, capsys):
    target = tmp_path / "snippet.csx"
    target.write_text("keep", encoding="utf-8")
    assert join_spur.main(["--out", str(target)]) == 2
    assert target.read_text(encoding="utf-8") == "keep"
    fresh = tmp_path / "fresh.csx"
    assert join_spur.main(["--out", str(fresh)]) == 0
    assert fresh.read_text(encoding="utf-8") == join_spur.checked()


def test_compile_and_run_need_a_worker(capsys, monkeypatch):
    monkeypatch.delenv("GEAR_SWAGENT_WORKER", raising=False)
    assert join_spur.main(["--compile", "--worker", ""]) == 3
    assert join_spur.main(["--run-fake", str(FIXTURE), "--worker", ""]) == 3


# -- the job reader -----------------------------------------------------------------------------------------------


def _op_table() -> dict:
    text = _source("20_job.csx")
    block = re.search(r"var opFields = new Dictionary<string, string>\s*\{(.*?)\n\};", text, re.S).group(1)
    return {name: [tuple(f.split(":")) for f in spec.split(",") if f]
            for name, spec in re.findall(r'\["(\w+)"\] = "([^"]*)"', block)}


def _relations() -> dict:
    text = _source("20_job.csx")
    block = re.search(r"var relations = new Dictionary<string, string>\s*\{(.*?)\n\};", text, re.S).group(1)
    return dict(re.findall(r'\["(\w+)"\] = "(\w+)"', block))


def _letter(hint) -> str:
    """The C# reader's type letter for a field of this type hint (PlaneRef narrowed to a number: M0 refuses a
    plane made in the build)."""
    if hint is str:
        return "s"
    if hint is float:
        return "n"
    if hint is int:
        return "i"
    if hint is bool:
        return "b"
    origin, args = typing.get_origin(hint), typing.get_args(hint)
    if origin is typing.Union and set(args) == {int, str}:
        return "i"
    if origin is tuple and args == (float, float):
        return "p"
    if origin is tuple and len(args) == 2 and all(typing.get_origin(a) is typing.Union for a in args):
        return "i2"
    if origin is tuple and args[-1] is Ellipsis and args[0] is str:
        return "sa"
    raise AssertionError(f"no reader letter for {hint!r}")


def test_the_op_table_is_bases_for_every_m0_op():
    table = _op_table()
    assert set(table) == {cls.__name__ for cls in model.M0_OPS}
    for cls in model.M0_OPS:
        hints = typing.get_type_hints(cls)
        expected = [(f.name, _letter(hints[f.name])) for f in dataclasses.fields(cls)]
        assert table[cls.__name__] == expected, cls.__name__
    assert "SaveAs" not in table and "RefPlane" not in table and "Mate" not in table


def test_the_relations_are_findings():
    assert _relations() == findings.RELATIONS


def _jobs():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    made = json.loads(serialise.spur_trial_job(parse_spec("m=1.5,z=25,bore=10,process=machined"), "gj-test-spur"))
    return [fixture, made]


@pytest.mark.parametrize("job", _jobs(), ids=["fixture", "serialised"])
def test_every_op_of_the_trial_job_is_read(job):
    table = _op_table()
    assert list(job) == ["schema", "job", "requestKey", "plan", "expect", "senses", "frames", "locators"]
    assert list(job["plan"]) == ["kind", "recipe", "ops"] and (job["plan"]["kind"], job["plan"]["recipe"]) == ("spur", "A")
    assert list(job["expect"]) == ["globals", "valueTolerance"] and list(job["expect"]["globals"]) == ["degrees", "radians"]
    ops = job["plan"]["ops"]
    assert ops[0] == {"op": "NewPart", "template": ""}
    assert sum(op["op"] == "Rebuild" for op in ops) == 1
    for op in ops:
        assert list(op) == ["op"] + [name for name, _ in table[op["op"]]], op["op"]
        for name, letter in table[op["op"]]:
            value = op[name]
            ok = {"s": isinstance(value, str), "n": isinstance(value, (int, float)) and not isinstance(value, bool),
                  "i": isinstance(value, int) and not isinstance(value, bool), "b": isinstance(value, bool),
                  "p": isinstance(value, list) and len(value) == 2,
                  "i2": isinstance(value, list) and len(value) == 2 and all(type(v) is int for v in value),
                  "sa": isinstance(value, list) and value and all(isinstance(v, str) for v in value)}[letter]
            assert ok, (op["op"], name, value)
        if op["op"] == "Relation":
            assert op["kind"] in _relations()
        if op["op"] == "Dimension":
            assert op["unit"] == "mm"
    names = [op["name"] for op in ops if op["op"] == "AddGlobal"]
    assert list(job["expect"]["globals"]["degrees"]) == names == list(job["expect"]["globals"]["radians"])


def test_the_reader_refuses_by_name_before_anything_is_drawn():
    text = _source("20_job.csx")
    for refusal in ("does not build (it comes with M1", "one other than SolidWorks' default is refused",
                    "exactly one rebuild", "a part job carries no senses", "the M0 trial builds a spur gear, recipe A",
                    "lengths in mm only", "no verified constant"):
        assert refusal in text
    main = _source("main_build.csx")
    assert main.index("ReadJob(") < main.index("C(") < main.index("Kit.Batch(")


# -- what the C# calls --------------------------------------------------------------------------------------------


def _members(variant: str = "build") -> set:
    body = join_spur.checked(variant=variant)
    return set(re.findall(r'\b[CVP]\("(\w+)"', body)) | set(re.findall(r'Entry\("invoke", "(\w+)"', body))


# What swcom.Session reaches for a plain spur's build and its read-back: _describe, _set_millimetres, the equations,
# detect_trig_units, selecting, the sketch members, insert_axis, extrude, cut_extrude, circular_pattern,
# set_custom_property, rebuild, sketch_status, features, solid_body_count, volume_mm3, _error_code.
SPUR_MEMBERS = {
    "GetTitle", "GetPathName", "GetType", "Extension", "GetUserPreferenceInteger", "SetUserPreferenceInteger",
    "GetEquationMgr", "Add2", "Equation", "Value", "Delete", "GetCount", "FirstFeature", "GetNextFeature", "Name",
    "GetTypeName2", "GetFirstSubFeature", "GetNextSubFeature", "ClearSelection2", "SelectionManager",
    "GetSelectedObjectCount2", "Select2", "SelectByID2", "ActiveDoc", "InsertAxis2", "SketchManager", "AddToDB",
    "DisplayWhenAdded", "InsertSketch", "ActiveSketch", "CreateCircleByRadius", "CreateArc", "CreateLine", "GetName",
    "ConstructionGeometry", "CreateEquationSpline2", "GetPoints2", "X", "Y", "GetSketchPoints2",
    "GetSpecificFeature2", "GetStartPoint2", "GetEndPoint2", "GetCenterPoint2", "Select4", "SketchAddConstraints",
    "ModelToSketchTransform", "Inverse", "ArrayData", "AddDimension2", "GetDimension2", "FeatureManager",
    "FeatureExtrusion3", "FeatureCut4", "FeatureCircularPattern5", "GetFirstDisplayDimension",
    "GetNextDisplayDimension", "SystemValue", "CustomPropertyManager", "Add3", "Get6", "ForceRebuild3",
    "GetConstrainedStatus", "GetBodies2", "CreateMassProperty", "Volume", "GetErrorCode2", "RevisionNumber",
    "GetUserPreferenceToggle",
}


def test_every_member_swcom_reaches_for_a_spur_is_logged():
    assert SPUR_MEMBERS <= _members()


@pytest.mark.parametrize("variant", join_spur.VARIANTS)
def test_every_member_logged_is_one_swcom_reaches(variant):
    swcom = SWCOM.read_text(encoding="utf-8")
    for member in _members(variant):
        # The standalone post-edit reader also verifies that SolidWorks has no pending rebuild.
        assert member == "NeedsRebuild2" or f'"{member}"' in swcom, member


@pytest.mark.parametrize("variant", join_spur.VARIANTS)
def test_it_never_saves_opens_closes_or_toggles_by_hand(variant):
    code = _code(variant)
    for forbidden in ("SaveAs", "Save3", "OpenDoc", "CloseDoc", "QuitDoc", "NewDocument", "ActivateDoc",
                      "SetUserPreferenceToggle", "CommandInProgress", "EditDelete", "LoadFile",
                      "new System.Threading.Thread", "Task.", "dynamic "):
        assert forbidden not in code, forbidden
    # The user's preference is only ever read, in one place (ReadPreference), never set by hand.
    assert code.count("GetUserPreferenceToggle(") == (1 if variant == "build" else 0)


def test_the_build_uses_the_gates_two_scopes_once_each():
    code = _code("build")
    assert code.count("Kit.Batch(doc)") == 1
    assert code.count("Kit.Prefs.With(swUserPreferenceToggle_e.swInputDimValOnCreate, false,") == 1
    assert code.count("Kit.") == 2
    assert join_spur.PREFERENCES == ("swInputDimValOnCreate",)
    assert findings.INPUT_DIM_VAL_ON_CREATE == 10
    # The proven nesting (probe/csharp/dimension_trial.csx, "scoped"): the batch outside, the preference inside.
    assert code.index("Kit.Batch(doc)") < code.index("Kit.Prefs.With(") < code.index("batch.Dispose()")
    assert "Kit." not in _code("read")


def test_the_job_comes_from_params_job():
    for variant in join_spur.VARIANTS:
        assert f'ctx.Params.GetString("{join_spur.JOB_PARAM}")' in join_spur.checked(variant=variant)
    from gear_generator.jobs import transport
    assert transport.JOB_PARAM == join_spur.JOB_PARAM


def test_the_constants_are_findings():
    body = join_spur.checked()
    assert f"FeatureCut4(false, false, false, {findings.CUT_END_CONDITION}, {findings.CUT_END_CONDITION}," in body
    linear = f"GetUserPreferenceInteger({findings.UNITS_LINEAR}, 0), {findings.UNITS_LINEAR}, 0)"
    assert f"{linear} == {findings.LENGTH_MM}" in body and f"{linear} != {findings.LENGTH_MM}" in body
    assert f"SetUserPreferenceInteger({findings.UNIT_SYSTEM}, 0, {findings.UNIT_SYSTEM_MMGS})" in body
    assert f"Add3(name, {findings.CUSTOM_INFO_TEXT}, value, {findings.CUSTOM_PROPERTY_REPLACE})" in body
    assert findings.CUSTOM_PROPERTY_ROUTE == "Add3" and findings.PROPERTY_READ_ROUTE.startswith("Get6")
    assert findings.EQUATION_ADD_CALL == "Add2" and "manager.Add2(-1, text, true)" in body
    assert f"status != {swbuild.FULLY_DEFINED}" in body
    assert 'FeatureCircularPattern5(count, 2 * Math.PI, false, "NULL", false, true,' in body
    trig_check = '"Gear Generator Trig Check"= sin ( 90 )'
    assert trig_check in SWCOM.read_text(encoding="utf-8")
    assert trig_check.replace('"', '\\"') in body
    assert 'ForceRebuild3(false)' in body


def test_the_result_carries_build_results_fields():
    main = _source("main_build.csx")
    keys = set(re.findall(r'\["(\w+)"\] =', main))
    renamed = {"stopped_at": "stoppedAt", "mate_problems": "mateProblems", "turned_round": "turnedRound",
               "path": "document", "document": "document"}
    for field in dataclasses.fields(swbuild.BuildResult):
        assert renamed.get(field.name, field.name) in keys, field.name
    for key in ("schema", "job", "requestKey", "ok", "library", "solidworks", "document", "read", "created", "left",
                "callLog", "readLog", "timing"):
        assert key in keys, key
    reads = set(re.findall(r'Reading\("(\w+)"', _source("70_read.csx")))
    assert {"equations", "globals", "features", "featureErrors", "sketches", "bodies", "volumeMm3"} <= reads


def test_a_failed_build_throws_after_setting_its_result():
    main = _source("main_build.csx")
    assert main.index("ctx.SetResult(result)") < main.index("if (!ok || !rebuilt)") < main.rindex("throw new")


# -- on Windows, with a worker ------------------------------------------------------------------------------------

WORKER = os.environ.get("GEAR_SWAGENT_WORKER", "")
needs_worker = pytest.mark.skipif(not WORKER, reason="set GEAR_SWAGENT_WORKER to an SW-Agent worker folder")


@needs_worker
@pytest.mark.parametrize("variant", join_spur.VARIANTS)
def test_it_compiles_as_the_worker_compiles(variant):
    report = join_spur.compile_with_worker(join_spur.checked(variant=variant), WORKER)
    assert report["ok"], report
    assert report["entry"] == "SwAgentScript.Run(SwAgent.ScriptContext)"
    assert report["codeUnits"] <= report["maxCodeLength"] == join_spur.MAX_CODE_UNITS


def _python_build(**fake):
    sys.path.insert(0, str(ROOT / "tests"))
    from test_swbuild import FakeSolidWorks
    job = serialise.loads(FIXTURE.read_text(encoding="utf-8"))
    return swbuild.build(FakeSolidWorks(**fake), job.plan)


def _without_notes(lines):
    return [re.sub(r" \(already one point\)$", "", line) for line in lines]


SCOPES = ["Batch: CommandInProgress on", "Prefs.With Toggle 10 = false: begin", "Prefs.With Toggle 10: restored",
          "Batch: rebuild (EditRebuild3), CommandInProgress restored"]


@needs_worker
def test_the_build_runs_offline_as_swbuild_runs_it():
    report = join_spur.run_fake(join_spur.checked(), WORKER, FIXTURE)
    assert report["compiled"] and report["threw"] is None and report["resultSet"], report
    assert report["kit"] == SCOPES and report["denied"] is False and report["commandInProgressAfter"] is False
    result = report["result"]
    python = _python_build()
    assert result["ok"] and result["rebuilt"] and result["trig"] == "degrees" and result["stoppedAt"] == ""
    # The fakes differ in one answer only: which coincident relations join one point already (FakeRun shares a
    # point by where it is, as SolidWorks does; FakeSolidWorks names one pair).
    assert _without_notes(result["done"]) == _without_notes(python.done)
    assert result["features"] == python.features
    assert result["dimensions"] == python.dimensions
    assert result["manual"] == python.manual and result["checks"] == python.checks == []
    assert result["read"]["bodies"] == 1 and not result["readErrors"]
    # Read, never set: on before, off inside Kit's scope, put back after (the fake's user has the dialog on).
    assert result["preference"] == {"inputDimValOnCreate": {"before": True, "inside": False, "after": True}}
    entries = result["callLog"]["entries"]
    assert result["callLog"]["untracedReached"] == []
    assert "GetUserPreferenceToggle" not in {e["member"] for e in entries}
    assert [e["member"] for e in result["readLog"]["entries"]].count("GetUserPreferenceToggle") == 3
    assert result["callLog"]["complete"] and [e["seq"] for e in entries] == list(range(1, len(entries) + 1))
    assert {e["op"] for e in entries} == {"invoke", "put", "kit"}
    assert [e["member"] for e in entries if e["op"] == "kit"] == [
        "ctx.Document", "Kit.Batch", "Kit.Prefs.With", "Kit.Prefs.With end", "Kit.Batch end"]


@needs_worker
def test_a_refused_step_is_reported_as_swbuild_reports_it():
    report = join_spur.run_fake(join_spur.checked(), WORKER, FIXTURE, fail_at="FeatureCut4")
    result = report["result"]
    python = _python_build(fail_on={"cut_extrude": "FeatureCut4 would not cut the tooth space."})
    assert not result["ok"] and result["stoppedAt"] == python.stopped_at
    assert [f[0] for f in result["failures"]] == [what for what, _ in python.failures]
    assert result["failures"][0][1].startswith("SolidWorks did not complete FeatureCut4: ")
    assert _without_notes(result["done"]) == _without_notes(python.done)
    assert result["rebuilt"] and report["kit"] == SCOPES
    assert result["preference"] == {"inputDimValOnCreate": {"before": True, "inside": False, "after": True}}
    assert report["threw"].startswith("InvalidOperationException: The gear build of Part1 failed at cut ")


# -- the review of 2026-12-01: the key rule, the sketch settings, a failed build's notes, the read's bystanders ------


def _csharp_key_rule():
    found = re.findall(r'Regex\.IsMatch\(requestKey, @"([^"]+)"\)', _source("20_job.csx"))
    assert len(found) == 1, found
    pattern = found[0]
    # .NET's \z is the very end, as Python's \Z is; $ would let a trailing newline through.
    assert pattern.startswith("^") and pattern.endswith(r"\z") and "$" not in pattern
    return re.compile(pattern[:-2] + r"\Z")


@pytest.mark.parametrize("key", ["gj-1", "a", "a" * 128, "a" * 129, "", ".x", "_x", "-x", "A.b_c-9", "a:b", "a\n",
                                 "a b", "é", "gj-test-spur"])
def test_the_request_key_rule_is_the_models(key):
    assert bool(_csharp_key_rule().match(key)) == bool(model.REQUEST_KEY.fullmatch(key)), key


def test_a_failed_step_puts_the_sketch_settings_back():
    sketch = _source("40_sketch.csx")
    opening = sketch[sketch.index("void OpenSketch("):sketch.index("string CloseSketch(")]
    closing = sketch[sketch.index("string CloseSketch("):sketch.index("void ResetSketchSettings(")]
    reset = sketch[sketch.index("void ResetSketchSettings("):sketch.index("void Keep(")]
    # Marked changed before the first put, cleared only once both are put back.
    assert opening.index("sketchSettingsChanged = true;") < opening.index('P("AddToDB", true')
    assert opening.index('P("DisplayWhenAdded", true') < opening.index("sketchSettingsChanged = false;")
    assert closing.index('P("DisplayWhenAdded", true') < closing.index("sketchSettingsChanged = false;")
    assert 'P("AddToDB", false' in reset and 'P("DisplayWhenAdded", true' in reset
    assert "if (!sketchSettingsChanged)" in reset and "OperationCanceledException" in reset
    run = _source("60_run.csx")
    loop = run[run.index("void RunOps("):run.index("void Verify(")]
    # Both ways a step fails reach it: a refusal (recorded, then put back) and anything else (put back, rethrown);
    # a cancellation makes no more calls.
    assert loop.count("ResetSketchSettings();") == 2
    assert loop.index("stoppedAt = phase;") < loop.index("ResetSketchSettings();")
    assert "!(x is OperationCanceledException) && sketchSettingsChanged" in loop and "throw;" in loop


def test_a_failed_build_notes_its_last_calls_before_it_throws():
    main = _source("main_build.csx")
    tail = main[main.index("if (!ok || !rebuilt)"):]
    assert main.index("ctx.SetResult(result)") < main.index("if (!ok || !rebuilt)")
    assert tail.index("FailedCalls(") < tail.index("throw new")
    log = _source("10_log.csx")
    helper = log[log.index("List<string> FailedCalls("):]
    # At most three lines: with the opening note and the twenty summary lines, within SW-Agent's 24 a job.
    assert "shown.Count - 3" in helper and "lines.Take(20)" in main and main.count("Note(") == 3
    # The active document's title (Where's sentence) is left out of a step's calls.
    assert '"GetTitle"' in helper and '"ActiveDoc"' in helper
    # Succinct: arguments and error text are clipped.
    assert "Clip(System.Text.Json.JsonSerializer.Serialize(e[\"args\"]), 100)" in log


def test_the_read_keeps_bystanders_titles_out_of_its_log():
    main = _source("main_read.csx")
    walk = main[main.index('phase = "find";'):main.index("doc = open;")]
    got = walk.index('var walkedTitle = C("GetTitle"')
    withheld = walk.index('["result"] = "<another document>"')
    assert got < withheld < walk.index("if (walkedTitle == title)")
    assert "if (walkedTitle != title)" in walk and walk.count('C("GetTitle"') == 1


@needs_worker
def test_a_failure_inside_a_sketch_puts_its_settings_back_and_notes_the_call():
    report = join_spur.run_fake(join_spur.checked(), WORKER, FIXTURE, fail_at="CreateCircleByRadius")
    result = report["result"]
    assert report["resultSet"] and not result["ok"] and result["stoppedAt"].startswith("circle  od")
    assert [f[0] for f in result["failures"]] == [result["stoppedAt"]]
    entries = result["callLog"]["entries"]
    failed = next(i for i, e in enumerate(entries) if e["member"] == "CreateCircleByRadius")
    back = [(e["op"], e["member"], e["args"], e["error"]) for e in entries
            if e["phase"] == "putting the sketch settings back"]
    assert back == [("invoke", "SketchManager", [], None), ("put", "AddToDB", [False], None),
                    ("put", "DisplayWhenAdded", [True], None)]
    assert all(i > failed for i, e in enumerate(entries) if e["phase"] == "putting the sketch settings back")
    assert report["kit"] == SCOPES
    calls = [line for line in report["logs"] if line.startswith("Log: CALL    ")]
    assert len(calls) == 1 and " CreateCircleByRadius [" in calls[0] and "COMException 0x80004005" in calls[0]
    assert report["threw"].startswith("InvalidOperationException: The gear build of Part1 failed at circle  od")


@needs_worker
def test_a_failure_outside_a_sketch_notes_the_call_and_puts_nothing_back():
    report = join_spur.run_fake(join_spur.checked(), WORKER, FIXTURE, fail_at="FeatureCut4")
    entries = report["result"]["callLog"]["entries"]
    assert not [e for e in entries if e["phase"] == "putting the sketch settings back"]
    calls = [line for line in report["logs"] if line.startswith("Log: CALL    ")]
    assert len(calls) == 1 and " FeatureCut4 [" in calls[0] and "-> error COMException 0x80004005: " in calls[0]
    assert len(report["logs"]) <= 24
