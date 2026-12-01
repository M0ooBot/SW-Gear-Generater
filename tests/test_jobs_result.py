"""jobs.result: the C# job's result, and SW-Agent's outcome around it, landed in the Python model (PLAN-MCP §2.4).

Besides the hand-made results, every outcome the C# library makes of the M1 fixtures (tests/fixtures/jobs/m1-results,
written by csharp/GearGenerator.Jobs.Tests/ResultContractTests.cs and held there to what the library makes now) is
landed here, and each build is held to the result ``swbuild.build`` made of the same answers. The facts both languages
must agree on (Findings.cs, the op catalogue, the readings, the library version) are read from the C# as text
(PLAN-MCP §2.7)."""

from __future__ import annotations

import copy
import dataclasses
import json
import re
import subprocess
import sys
import typing
from pathlib import Path
from typing import Tuple, Union

import pytest

from gear_generator import swbuild
from gear_generator.jobs import result as jr

ROOT = Path(__file__).resolve().parents[1]
KEY = "gj-" + "a" * 32


def good(**changes):
    """A part.build result in the shape the trial's C# returns (probe/csharp/spur/main_build.csx)."""
    data = {
        "schema": 1, "job": "part.build", "requestKey": KEY, "ok": True,
        "library": {"name": "gear-generator", "version": "0.4.0", "findings": "sha256:00"},
        "solidworks": {"revision": "34.1.1"},
        "document": {"title": "Part3", "path": "", "documentRef": "ref-1"},
        "kind": "spur", "recipe": "A", "trig": "degrees",
        "done": ["new part Part3", "trig units measured: degrees", "global \"Module\""],
        "failures": [], "stoppedAt": "",
        "features": ["Gear Axis", "Blank Sketch", "Blank"],
        "dimensions": {"Width@Blank": "D1@Blank"},
        "manual": [], "checks": ["look at the tooth tip"], "rebuilt": True, "saved": "",
        "components": {}, "mates": [], "mateProblems": [], "turnedRound": [],
        "read": {"globals": {"Module": 1.5}, "bodies": 1, "volumeMm3": 8123.4}, "readErrors": {},
        "created": {"documents": ["Part3"], "components": [], "mates": [], "features": ["Gear Axis"]},
        "left": "open, unsaved",
        "timing": {"totalMs": 1234}, "callLog": {"format": 1, "entries": []},
    }
    data.update(changes)
    return data


def failed(**changes):
    data = dict(ok=False, failures=[["Cut", "SolidWorks refused the cut."]], stoppedAt="Cut")
    data.update(changes)
    return good(**data)


# --------------------------------------------------------------------------------------------------- parse

def test_a_clean_result_reads_field_for_field():
    r = jr.parse(good(), request_key=KEY, job="part.build")
    assert r.ok and r.job == "part.build" and r.request_key == KEY and r.revision == "34.1.1"
    assert r.document == jr.DocumentRead("Part3", "", "ref-1")
    assert r.done_complete and r.done_count == 3
    assert r.dimensions == {"Width@Blank": "D1@Blank"} and r.read["volumeMm3"] == 8123.4
    assert r.created.documents == ("Part3",) and r.left == "open, unsaved"
    assert set(r.extra) == {"timing", "callLog"}         # the trial's diagnostics are kept, not refused


def test_the_build_fields_are_exactly_swbuild_build_results():
    """A field added to BuildResult, or one dropped here, fails this before it fails a log."""
    fields = jr.parse(good()).build_fields()
    assert set(fields) == {f.name for f in dataclasses.fields(swbuild.BuildResult)}


def test_it_becomes_a_build_result_whose_log_reads_as_the_desktop_one():
    data = good(mates=[{"name": "G1-G2", "code": 46, "warning": False, "suppressed": True}],
                components={"g1": "Gear1-1"}, turnedRound=["G1-G2"])
    built = jr.parse(data).to_build_result()
    assert isinstance(built, swbuild.BuildResult) and built.ok
    assert built.mates == [swbuild.MateState("G1-G2", 46, False, True)]
    lines = built.log_lines()
    assert lines[0] == "build   Part3 · spur · recipe A · trig degrees"
    assert "mate    G1-G2 · error code 46, at fault · suppressed" in lines
    assert lines[-1] == "not saved"


def test_a_failed_result_keeps_where_it_stopped():
    built = jr.parse(failed()).to_build_result()
    assert not built.ok and built.stopped_at == "Cut"
    assert "FAIL    Cut: SolidWorks refused the cut." in built.log_lines()
    assert "STOPPED at Cut; the part is left open as it is" in built.log_lines()


def test_a_shortened_done_says_how_many_steps_are_not_listed():
    r = jr.parse(good(done={"count": 40, "last": ["Rebuild", "verify"]}))
    assert not r.done_complete and r.done_count == 40 and r.done == ("Rebuild", "verify")
    built = r.to_build_result()
    assert built.done[0] == "(38 earlier step(s) done, not listed in the job's result)"
    with pytest.raises(jr.ResultError, match="1 steps were done and lists 2"):
        jr.parse(good(done={"count": 1, "last": ["a", "b"]}))


def test_own_types_keep_the_desktop_modules_out():
    made = jr.parse(good(mates=[{"name": "M"}])).to_build_result(dict, lambda **kw: kw)
    assert made["mates"] == [{"name": "M", "code": 0, "warning": True, "suppressed": False}]


def test_failures_may_come_as_objects():
    r = jr.parse(failed(failures=[{"what": "Cut", "why": "no"}]))
    assert r.failures == (("Cut", "no"),)


@pytest.mark.parametrize("change, match", [
    (dict(schema=2), "schema 2"),
    (dict(schema=True), "schema True"),
    (dict(job="part.paint"), "not one of"),
    (dict(job="part.read"), "the job sent was 'part.build'"),
    (dict(requestKey="gj-other"), "names request"),
    (dict(ok=False), "ok is false with 0 failure"),
    (dict(failures=[["Cut", "no"]]), "ok is true with 1 failure"),
    (dict(stoppedAt="Cut"), "stopped at 'Cut' and names no failure"),
    (dict(saved="C:\\x.SLDPRT"), "a job never saves"),
    (dict(trig="grads"), "trig"),
    (dict(truncated=True), "cut"),
    (dict(document={"title": "P", "secret": 1}), "document names secret"),
    (dict(created={"documents": [], "drawings": []}), "drawings"),
    (dict(mates=[{"name": "M", "colour": "red"}]), "mate in the job result"),
    (dict(mates=[{"name": "M", "code": "46"}]), "whole number"),
    (dict(dimensions={"a": 1}), "map of names"),
    (dict(features="Blank"), "list of text"),
    (dict(failures=[["Cut"]]), "a step and its reason"),
    (dict(rebuilt="yes"), "true or false"),
    (dict(readErrors=[]), "readErrors is not a map"),
    (dict(readErrors={"volumeMm3": 1}), "readErrors is not a map"),
    (dict(library={"name": "other", "version": "0.4.0"}), "from library 'other'"),
    (dict(library={"name": "gear-generator", "version": "0.3.9"}), "asked for 0.4.0 or newer"),
    (dict(library={"name": "gear-generator", "version": "0.4"}), "not three whole numbers"),
    (dict(library={"name": "gear-generator", "version": "0.4.0", "form": "script"}), "library.form"),
    (dict(refused="no", failures=[["the job", "no"]], stoppedAt="the job"), "refused and that it is ok"),
    (dict(ok=False, refused="", failures=[["the job", "no"]]), "refused and gives no reason"),
])
def test_a_result_that_cannot_be_taken_is_refused_by_name(change, match):
    with pytest.raises(jr.ResultError, match=match):
        jr.parse(good(**change), request_key=KEY, job="part.build")


def test_a_failed_reading_is_kept_by_its_key():
    r = jr.parse(good(readErrors={"volumeMm3": "CreateMassProperty gave nothing back."}))
    assert r.read_errors == {"volumeMm3": "CreateMassProperty gave nothing back."}


def test_the_library_version_is_held_to_what_the_job_asked_for():
    newer = good(library={"name": "gear-generator", "version": "0.10.0", "form": "library"})
    assert jr.parse(newer).library["version"] == "0.10.0"          # numbers, not text: 0.10.0 > 0.4.0
    with pytest.raises(jr.ResultError, match="asked for 0.11.0 or newer"):
        jr.parse(newer, min_version="0.11.0")
    with pytest.raises(jr.ResultError, match="asked for 0.11.0 or newer"):
        jr.land({"ok": True, "result": newer}, min_version="0.11.0")
    trial = good(library={"name": "gear-generator", "version": "m0-trial", "form": "snippet", "source": "probe"})
    assert jr.parse(trial).library["form"] == "snippet"             # M0's trial names no version to hold
    assert jr.parse(good(library={})).library == {}


def test_a_refusal_may_name_no_job_kind_and_lands_in_the_job_layer():
    refusal = {"schema": 1, "job": "", "requestKey": "", "ok": False, "refused": "The job is not JSON.",
               "library": {"name": "gear-generator", "version": "0.4.0", "form": "library"},
               "failures": [["the job", "The job is not JSON."]], "stoppedAt": "the job", "left": "nothing was made"}
    landed = jr.land({"ok": False, "error": {"code": "extension_failed", "message": "refused"},
                      "extensionResult": refusal}, request_key=KEY, job="part.build")
    assert landed.layer == jr.LAYER_JOB and landed.result.refused == "The job is not JSON."
    assert landed.result.job == "part.build"                        # the kind sent, since the result names none
    assert landed.sentence() == "The job stopped at the job. the job: The job is not JSON."
    with pytest.raises(jr.ResultError, match="nonblank text"):          # only a refusal may name no kind
        jr.parse({k: v for k, v in refusal.items() if k != "refused"})


def test_the_rebuild_line_the_wire_adds_is_not_in_the_build_result():
    data = good(ok=False, rebuilt=False, failures=[list(jr.REBUILD_FAILURE)])
    r = jr.parse(data)
    assert not r.ok and r.failures == (jr.REBUILD_FAILURE,)
    built = r.to_build_result()
    assert built.ok and not built.rebuilt and built.failures == []  # swbuild's BuildResult, as the desktop makes it
    assert "FAIL    the rebuild reported an error" in built.log_lines()
    kept = jr.parse(good(ok=False, failures=[list(jr.REBUILD_FAILURE)])).build_fields()
    assert kept["failures"] == [jr.REBUILD_FAILURE]                 # rebuilt: the line is not the wire's, keep it


def test_every_field_the_trial_returns_is_read_or_kept():
    """The fields main_build.csx's result dictionary names are the adapter's own or extras it keeps."""
    text = (ROOT / "probe" / "csharp" / "spur" / "main_build.csx").read_text(encoding="utf-8")
    block = text[text.index("var result = new Dictionary<string, object>"):text.index("ctx.SetResult(result);")]
    names = set(re.findall(r'^    \["(\w+)"\] =', block, re.MULTILINE))
    assert {"schema", "job", "ok", "failures", "stoppedAt", "done", "created", "left"} <= names
    known = names & jr._KNOWN
    assert names - known == {"batch", "timing", "preference", "callLog", "readLog"}


# --------------------------------------------------------------------------------------------------- land

def test_a_clean_write_lands_in_the_clean_layer():
    outcome = {"ok": True, "summary": "Created and verified.", "changeId": "c_01", "result": good()}
    landed = jr.land(outcome, request_key=KEY, job="part.build")
    assert landed.ok and landed.layer == jr.LAYER_CLEAN and landed.result.document.title == "Part3"
    assert landed.change_id == "c_01" and landed.sentence() == "Created and verified."


def test_a_read_lands_from_value():
    landed = jr.land({"ok": True, "summary": "read", "value": good(job="part.read")}, job="part.read")
    assert landed.ok and landed.result.job == "part.read"


def test_a_step_that_failed_is_the_job_layer_with_its_result():
    outcome = {"ok": False, "error": {"code": "extension_failed", "message": "Cut failed."},
               "extensionResult": failed(), "changeId": "c_01"}
    landed = jr.land(outcome)
    assert landed.layer == jr.LAYER_JOB and not landed.ok and landed.result.stopped_at == "Cut"
    assert landed.sentence() == "The job stopped at Cut. Cut: SolidWorks refused the cut."


def test_an_entry_that_threw_without_a_result_is_still_the_job_layer():
    outcome = {"ok": False, "error": {"code": "extension_failed", "message": "NullReferenceException: x"}}
    landed = jr.land(outcome)
    assert landed.layer == jr.LAYER_JOB and landed.result is None
    assert "NullReferenceException" in landed.sentence()


@pytest.mark.parametrize("code", ["preflight_failed", "user_busy", "write_busy", "sw_busy", "not_confirmed",
                                  "timeout", "sw_lost"])
def test_sw_agent_refusing_or_losing_the_job_is_passed_on_with_its_code(code):
    landed = jr.land({"ok": False, "error": {"code": code, "message": "said so"}})
    assert landed.layer == jr.LAYER_SW_AGENT and landed.result is None and landed.error_code == code
    assert landed.sentence() == f"SW-Agent did not run the job ({code}): said so"


@pytest.mark.parametrize("outcome, match", [
    ({"ok": True, "result": failed()}, "instead of throwing"),
    ({"ok": False, "error": {"code": "extension_failed", "message": "m"}, "extensionResult": good()},
     "says it succeeded"),
    ({"ok": True}, "holds no job result"),
    ({"ok": True, "result": good(), "error": {"code": "x"}}, "carries an error"),
    ({"ok": False}, "names no error code"),
    ({"ok": True, "result": good(), "truncated": True, "fullResultPath": "C:\\r.json"}, "cut"),
    ({"summary": "no ok"}, "no ok field"),
])
def test_an_outcome_that_disagrees_with_itself_is_refused(outcome, match):
    with pytest.raises(jr.ResultError, match=match):
        jr.land(outcome)


def test_a_result_is_not_changed_by_reading_it():
    data = good()
    before = copy.deepcopy(data)
    jr.land({"ok": True, "result": data})
    assert data == before


def test_the_module_imports_neither_swbuild_nor_com():
    code = ("import sys; sys.path.insert(0, %r); import gear_generator.jobs.result; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('pythoncom', 'win32com', 'pywintypes') "
            "or m in ('gear_generator.swcom', 'gear_generator.swbuild')))" % str(ROOT / "src"))
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"


# --------------------------------------------------------------------------------------------------- judging the read-back

def read_result(job="part.build", trig="degrees", **read):
    base = {"equations": [], "globals": {"Module": 1.5}, "features": [], "featureStates": [], "featureErrors": [],
            "rebuildStatus": 0, "sketches": {"Blank Sketch": 3}, "bodies": 1, "volumeMm3": 8123.4,
            "saveFlag": True}
    base.update(read)
    return jr.parse(good(job=job, trig=trig, read=base))


def test_a_sound_read_back_has_no_problems():
    assert jr.read_problems(read_result()) == []
    assert jr.read_problems(jr.parse(good(read={}, readErrors={}))) == []          # nothing made, nothing to judge


@pytest.mark.parametrize("read, words", [
    (dict(featureErrors=[["Blank", 45, False]]), "'Blank' has an error (code 45)"),
    (dict(featureErrors=[["Blank", 3, True]]), "'Blank' has a warning (code 3)"),
    (dict(rebuildStatus=2), "still needs a rebuild (NeedsRebuild2 status 2)"),
    (dict(bodies=2), "has 2 solid bodies"),
    (dict(bodies=0), "has 0 solid bodies"),
    (dict(volumeMm3=0.0), "volume reads 0.0 mm3"),
    (dict(volumeMm3={"float": "nan"}), "volume reads {'float': 'nan'} mm3"),
])
def test_a_read_back_problem_is_named(read, words):
    problems = jr.read_problems(read_result(**read))
    assert len(problems) == 1 and words in problems[0]


def test_a_reading_missing_or_unread_is_named():
    r = jr.parse(good(read={"globals": {}}, readErrors={"volumeMm3": "CreateMassProperty gave nothing back."}))
    problems = jr.read_problems(r)
    assert problems[0] == "The read-back could not read volumeMm3: CreateMassProperty gave nothing back."
    assert "The read-back has no bodies." in problems and not any("no volumeMm3" in p for p in problems)


def test_sketches_are_judged_for_a_read_and_left_to_verify_for_a_build():
    assert jr.read_problems(read_result(sketches={"Blank Sketch": 2})) == []
    assert jr.read_problems(read_result("part.read", "", sketches={"Blank Sketch": 2, "Tooth": 4})) == [
        "The sketch 'Blank Sketch' is under-defined.", "The sketch 'Tooth' is over-defined."]


def test_globals_are_judged_against_the_jobs_expect_when_given():
    expect = {"globals": {"degrees": {"Module": 1.5, "Angle": 20.0}, "radians": {"Module": 1.5, "Angle": 0.349}},
              "valueTolerance": 1e-6}
    as_degrees = {"Module": 1.5, "Angle": 20.0}
    assert jr.read_problems(read_result(globals=as_degrees), expect) == []
    assert jr.read_problems(read_result("part.read", "", globals={"Module": 1.5, "Angle": 0.349}), expect) == []
    off = jr.read_problems(read_result(globals={"Module": 1.5, "Angle": 20.1}), expect)
    assert off == ["\"Angle\" reads 20.1 where the maths says 20.0 (degrees)."]
    assert jr.read_problems(read_result(globals={"Module": 1.5, "Angle": None}), expect) == [
        "\"Angle\" did not read back as a number (None)."]
    assert jr.read_problems(read_result(globals=as_degrees)) == []                  # no expect: not judged


# --------------------------------------------------------------------------------------------------- the C# library's own output

M1 = ROOT / "tests" / "fixtures" / "jobs" / "m1"
OUTCOMES = ROOT / "tests" / "fixtures" / "jobs" / "m1-results" / "outcomes.json"
CSHARP = ROOT / "csharp"


def _outcomes():
    return json.loads(OUTCOMES.read_text(encoding="utf-8"))["outcomes"]


def _sw_agent(entry):
    """What SW-Agent hands back for an entry: a clean result is set (``result``); a failed one is thrown with
    ``failureMessage`` and comes back as ``extension_failed`` carrying it (SPEC/09 X2.8)."""
    if entry["ok"]:
        return {"ok": True, "summary": "Created and verified.", "changeId": "c_01", "result": entry["result"]}
    return {"ok": False, "error": {"code": jr.EXTENSION_FAILED, "message": entry["failureMessage"]},
            "extensionResult": entry["result"], "changeId": "c_01"}


@pytest.mark.parametrize("entry", _outcomes(), ids=lambda e: e["name"])
def test_every_outcome_the_csharp_library_makes_lands(entry):
    """The reviewer's 60 of 60: before readErrors was agreed as a map, none of these landed."""
    sent = entry["sent"]
    landed = jr.land(_sw_agent(entry), request_key=sent["requestKey"], job=sent["job"])
    assert landed.layer == (jr.LAYER_CLEAN if entry["ok"] else jr.LAYER_JOB)
    assert landed.result.ok is entry["ok"] and landed.result.job == sent["job"]
    assert landed.result.library == {"name": "gear-generator", "version": "0.4.0", "form": "library"}
    if not entry["ok"]:
        what, why = landed.result.failures[0]
        assert why in landed.sentence() and entry["failureMessage"]


def _scenario(name, scenario):
    trace = json.loads((M1 / f"{name}.trace.json").read_text(encoding="utf-8"))
    return next(s for s in trace["scenarios"] if s["name"] == scenario)


_BUILDS = [e for e in _outcomes() if e["name"].count("/") == 2 and e["name"].startswith("build/")
           and not e["name"].endswith("/older-solidworks")]


@pytest.mark.parametrize("entry", _BUILDS, ids=lambda e: e["name"])
def test_each_build_lands_as_the_build_result_and_log_swbuild_made_of_the_same_answers(entry):
    """Desktop parity through the wire: the trace fixture's result is ``swbuild.build``'s on the scenario's answers."""
    _, name, scenario = entry["name"].split("/")
    expected = _scenario(name, scenario)["result"]
    built = jr.land(_sw_agent(entry), job="part.build").result.to_build_result()
    fields = {"ok": built.ok, "kind": built.kind, "recipe": built.recipe, "document": built.document,
              "trig": built.trig, "done": built.done, "failures": [list(f) for f in built.failures],
              "stoppedAt": built.stopped_at, "features": built.features, "dimensions": built.dimensions,
              "manual": built.manual, "checks": built.checks, "rebuilt": built.rebuilt}
    assert fields == expected
    assert built.log_lines() == entry["logLines"]


def test_the_outcomes_cover_every_fixture_scenario_and_a_read_of_each():
    index = json.loads((M1 / "index.json").read_text(encoding="utf-8"))
    names = [e["name"] for e in _outcomes()]
    assert len(names) == len(set(names))
    for fixture in index["fixtures"]:
        for scenario in fixture["scenarios"]:
            assert f"build/{fixture['name']}/{scenario}" in names
        assert f"read/{fixture['name']}" in names
    assert {"refused/not-json", "refused/later-job", "refused/loose-tolerance",
            "read/spur_involute/volume-unread", "read/spur_involute/older-solidworks",
            "build/spur_involute/older-solidworks"} <= set(names)


@pytest.mark.parametrize("entry", [e for e in _outcomes() if e["name"].count("/") == 1 and e["name"].startswith("read/")],
                         ids=lambda e: e["name"])
def test_a_clean_read_of_each_fixture_judges_clean_against_its_jobs_expect(entry):
    job = json.loads((M1 / f"{entry['name'].split('/')[1]}.job.json").read_text(encoding="utf-8"))
    result = jr.land(_sw_agent(entry), job="part.read").result
    assert result.read_errors == {} and list(result.read) == list(jr.READINGS)
    assert jr.read_problems(result, job["expect"]) == []


def test_an_unread_volume_lands_as_a_failed_read_and_is_judged():
    entry = next(e for e in _outcomes() if e["name"] == "read/spur_involute/volume-unread")
    landed = jr.land(_sw_agent(entry), job="part.read")
    assert landed.layer == jr.LAYER_JOB
    assert landed.result.failures == ((jr.READ_FAILURE + "volumeMm3", "The fake would not read volume_mm3."),)
    assert landed.result.read_errors == {"volumeMm3": "The fake would not read volume_mm3."}
    assert jr.read_problems(landed.result) == [
        "The read-back could not read volumeMm3: The fake would not read volume_mm3."]


# The Worker's call logs, as its two cuts leave them (csharp/GearGenerator.Worker/Entries.cs).
_WHY = "The whole result was 4,100,000 characters as SW-Agent's walker counts them; the entries are not carried."


def _success_cut_logs(data):
    """``SuccessValue``'s ``WithoutLogEntries``: a clean result over the walker's limit, its logs' entries left out."""
    for key, count in (("callLog", 30_000), ("readLog", 900)):
        data[key] = {"format": 1, "complete": False, "problems": [_WHY], "untracedReached": False,
                     "entriesCount": count, "entries": [], "cut": _WHY}
    return data


def _compact_logs(data):
    """``Compact``: a failed result's logs made counts, which it does to every failed result, cut or not."""
    data["callLog"] = {"format": 1, "entries": 30_000, "complete": True, "failedCalls": [], "stoppedStep": None,
                       "cut": "A failed job's result is cut to fit SW-Agent's inline limit; only the stopped step's "
                              "entries are carried."}
    data["readLog"] = {"format": 1, "entries": 900}
    return data


def _clean_read():
    return copy.deepcopy(next(e for e in _outcomes() if e["name"] == "read/spur_involute"))


def test_a_clean_read_whose_call_logs_were_cut_names_no_field_left_out():
    """The reviewer's false note: a read has no done, features, dimensions, created or manual to leave out, and a
    clean result's cut takes out only its logs' entries, which the logs themselves say."""
    entry = _clean_read()
    assert entry["ok"] and "done" not in entry["result"]
    _success_cut_logs(entry["result"])
    landed = jr.land({"ok": True, "summary": "read", "value": entry["result"]}, job="part.read")
    r = landed.result
    assert landed.ok and r.left_out == () and r.shortened == {} and not r.cut and r.done_complete
    assert r.cut_lines() == [] and not any("not carried" in line for line in r.to_build_result(dict, dict)["done"])
    assert r.extra["callLog"]["complete"] is False and r.extra["callLog"]["entriesCount"] == 30_000
    job = json.loads((M1 / "spur_involute.job.json").read_text(encoding="utf-8"))
    assert jr.read_problems(r, job["expect"]) == []


def test_a_clean_build_whose_call_logs_were_cut_names_nothing_left_out_and_takes_no_count():
    r = jr.parse(_success_cut_logs(good()), request_key=KEY, job="part.build")
    assert r.ok and r.left_out == () and r.shortened == {} and not r.cut
    with pytest.raises(jr.ResultError, match="doneCount and is ok; only a failed result is cut"):
        jr.parse(_success_cut_logs(good(doneCount=40)))


def test_a_failed_reads_cut_names_only_what_a_read_has():
    entry = next(e for e in _outcomes() if e["name"] == "read/spur_involute/volume-unread")
    whole = jr.parse(_compact_logs(copy.deepcopy(entry["result"])), job="part.read")
    assert not whole.ok and whole.left_out == () and not whole.cut           # Compact ran; Fit dropped nothing
    data = _compact_logs(copy.deepcopy(entry["result"]))
    del data["read"]
    assert jr.parse(data, job="part.read").left_out == ("read",)
    # SuccessValue's own failure: a clean read too large even without its logs' entries, then fitted.
    data = _success_cut_logs(copy.deepcopy(_clean_read()["result"]))
    data.update(ok=False, failures=[["the result", "The job ran cleanly, but its result is too large."]],
                stoppedAt="the result")
    del data["read"]
    assert jr.parse(data, job="part.read").left_out == ("read",)


# --------------------------------------------------------------------------------------------------- one fact, two languages

def _cs(path):
    return (CSHARP / path).read_text(encoding="utf-8")


def _const(text, name):
    match = re.search(rf"public const (?:string|int|double) {name} = (.+?);", text)
    assert match, f"Findings.cs has no constant {name}"
    raw = match.group(1)
    if raw.startswith('"'):
        return json.loads(raw)
    if re.fullmatch(r"\d+ \* \d+", raw):
        a, b = raw.split(" * ")
        return int(a) * int(b)
    return float(raw) if any(c in raw for c in ".e") else int(raw)


def _list_in(text, name):
    match = re.search(rf"{name} =\s*\[(.*?)\];", text, re.DOTALL)
    assert match, f"no list {name}"
    return re.findall(r'"([^"]*)"', match.group(1))


def _block(text, start):
    at = text.index(start)
    return text[at:text.index("};", at)]


def test_findings_cs_holds_the_python_facts():
    from gear_generator import findings, swcom
    from gear_generator.gears import base
    from gear_generator.jobs import model, parts
    text = _cs("GearGenerator.Jobs/Findings.cs")
    assert _const(text, "LibraryName") == parts.LIBRARY_NAME == jr.LIBRARY_NAME
    assert _const(text, "LibraryForm") == jr.LIBRARY_FORM
    assert _const(text, "Schema") == model.SCHEMA == jr.RESULT_SCHEMA
    assert _const(text, "MaxJobBytes") == model.MAX_JOB_BYTES
    assert _const(text, "ValueTolerance") == swbuild.VALUE_TOLERANCE == model.VALUE_TOLERANCE
    assert _const(text, "FullyDefined") == swbuild.FULLY_DEFINED == jr.FULLY_DEFINED
    assert {_const(text, "UnderDefined"): "under-defined", _const(text, "OverDefined"): "over-defined"} == \
        jr.SKETCH_STATES
    assert _const(text, "MinimumMajor") == swcom.MINIMUM_MAJOR
    assert _const(text, "YearOffset") == swcom._YEAR_OFFSET
    assert (_const(text, "DocPart"), _const(text, "DocAssembly")) == (swcom.DOC_PART, swcom.DOC_ASSEMBLY)
    assert _const(text, "Unread") == swcom.UNREAD
    assert _const(text, "EntityAlong") == swcom.ENTITY_ALONG
    assert (_const(text, "Degrees"), _const(text, "Radians")) == (jr.DEGREES, jr.RADIANS)
    assert (_const(text, "Origin"), _const(text, "Assembly")) == (base.ORIGIN, base.ASSEMBLY)
    assert tuple(_list_in(text, "ValuedMates")) == base.VALUED_MATES
    assert dict(re.findall(r'\["(\w+)"\] = "(\w+)"', _block(text, "Relations ="))) == findings.RELATIONS
    assert (_const(text, "RebuildFailureWhat"), _const(text, "RebuildFailureWhy")) == jr.REBUILD_FAILURE
    assert _const(text, "ReadFailurePrefix") == jr.READ_FAILURE
    jobs = [_const(text, "JobPartBuild"), _const(text, "JobPartRead")] + _list_in(text, "LaterJobs")
    assert tuple(jobs) == jr.JOB_KINDS


def test_the_readings_are_the_ones_python_judges():
    assert tuple(_list_in(_cs("GearGenerator.Jobs/Readings.cs"), "Keys")) == jr.READINGS


_FIELD_TYPES = {
    "s": str, "n": float, "i": int, "b": bool, "p2": Tuple[float, float], "n2": Tuple[float, float],
    "p3": Tuple[float, float, float], "pr": Union[int, str], "pr2": Tuple[Union[int, str], Union[int, str]],
    "sa": Tuple[str, ...], "na": Tuple[float, ...],
}


def test_the_op_catalogue_is_base_ops_field_for_field():
    """OpCatalogue.Fields against base.OPS: every op, its fields in op_fields order, each of the type it decodes."""
    from gear_generator.gears import base
    text = _cs("GearGenerator.Jobs/Ops.cs")
    catalogue = dict(re.findall(r'\["(\w+)"\] = "([^"]*)",', _block(text, "Fields = new Dictionary")))
    assert list(catalogue) == [op.__name__ for op in base.OPS]
    for op in base.OPS:
        hints = typing.get_type_hints(op)
        spec = [f.split(":") for f in catalogue[op.__name__].split(",")] if catalogue[op.__name__] else []
        assert [name for name, _ in spec] == [f.name for f in dataclasses.fields(op)], op.__name__
        for name, code in spec:
            assert hints[name] == _FIELD_TYPES[code], f"{op.__name__}.{name}: {hints[name]} against {code}"


def test_the_part_ops_are_parts_part_ops_and_the_rest_are_assembly_ops_or_a_save():
    from gear_generator.gears import base
    from gear_generator.jobs import parts
    text = _cs("GearGenerator.Jobs/Ops.cs")
    part_ops = set(re.findall(r'"(\w+)"', _block(text, "PartOps = new HashSet")))
    assembly_ops = set(re.findall(r'"(\w+)"', _block(text, "AssemblyOps = new HashSet")))
    assert part_ops == {op.__name__ for op in parts.PART_OPS}
    assert part_ops | assembly_ops | {"SaveAs"} == {op.__name__ for op in base.OPS}
    assert not part_ops & assembly_ops


def test_the_library_version_is_one_text_in_every_place_it_is_written():
    from gear_generator.jobs import parts
    findings_version = _const(_cs("GearGenerator.Jobs/Findings.cs"), "LibraryVersion")
    for project in ("GearGenerator.Jobs/GearGenerator.Jobs.csproj", "GearGenerator.Worker/GearGenerator.Worker.csproj"):
        assert re.findall(r"<Version>([^<]*)</Version>", _cs(project)) == [findings_version], project
    assert json.loads(_cs("GearGenerator.Worker/extension.json"))["version"] == findings_version
    fixtures = (ROOT / "probe" / "csharp" / "m1_fixtures.py").read_text(encoding="utf-8")
    assert re.search(r'^LIBRARY = \{"name": "gear-generator", "minVersion": "([^"]+)"\}', fixtures,
                     re.MULTILINE).group(1) == parts.MIN_LIBRARY_VERSION
    for job in M1.glob("*.job.json"):
        assert json.loads(job.read_text(encoding="utf-8"))["library"]["minVersion"] == parts.MIN_LIBRARY_VERSION
    assert jr._version(parts.MIN_LIBRARY_VERSION) <= jr._version(findings_version)
    assert jr.MIN_LIBRARY_VERSION == parts.MIN_LIBRARY_VERSION
    assert json.loads(OUTCOMES.read_text(encoding="utf-8"))["library"]["version"] == findings_version
