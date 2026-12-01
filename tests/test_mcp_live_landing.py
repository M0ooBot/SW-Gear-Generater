"""How gear_make lands what SW-Agent answered (PLAN-MCP §2.4, §2.5; M5), held with the recorded M1 live runs.

The fixtures in tests/fixtures/mcp_live are SW-Agent's own answers from the M1 runs of 2026-12-01: the job each run
sent, the receipt the service pipe returned and, for a build, the whole outcome its ``fullResultPath`` held. They are
trimmed (the call logs' entries are cut to counts, which nothing here reads) and scrubbed (user folders read
``<user folder>``); nothing else is changed. Four clean builds (spur involute, spur arcs and helical on 2026 SP0,
spur involute on 2024 SP5), the 14:21 build whose entry failed after the act, and a live edit SW-Agent refused before
its act.

What is held here:

* a clean build is ``built`` only when Python's judgement of its read-back passes: :func:`jobs.result.read_problems`
  against the ``expect`` the job was sent with, and the user's preference put back as the job reported it. Anything
  else is ``failed``, said with its problems, never offered to gear_save, and still closed by gear_discard;
* a failure says what SW-Agent's report and the job's result name, and no more: what was done (the count only when the
  result carries it), what SW-Agent retained, and whether the job reached SolidWorks;
* a make SW-Agent refused before its act, with nothing retained, is ``refused`` and its id may be made again;
* a stale documentRef in SW-Agent's real shape (``preflight_failed``, "stale or unavailable") marks the gear gone.

No SolidWorks, no COM, no pipe: the receipts are landed as the transport would hand them over, and the tool calls run
against ``test_mcp_live_bridge.LiveBridge``.
"""

from __future__ import annotations

import copy
import json

import pytest

from test_mcp_live_bridge import RECORDED_BUILD, recorded
from test_mcp_live_tools import SPUR, Rig, qualified

from gear_generator.jobs.result import read_problems, parse
from gear_generator.jobs.service import ServiceResult
from gear_generator.mcp import live_state, live_tools
from gear_generator.mcp.live_state import LiveGear, LiveJob, LiveState

BUILDS = ("build-2026-spur_involute", "build-2026-spur_arcs", "build-2026-helical", "build-2024-spur_involute")
QUALIFICATION = {"form": "spur", "revisions": ["34.0.0", "32.5.0"], "evidence": "test"}


def land(receipt, full=None, job=None, expect="from job"):
    """Land one receipt as gear_make would: a gear row and its make job, keyed as the run sent it."""
    state = LiveState()
    key = (job or {}).get("requestKey") or receipt["requestKey"]
    state.gears["P"] = LiveGear(id="P", stem="Gear", gear_class={"form": "spur"}, request_key=key)
    detail = {"describe": {}, "qualification": QUALIFICATION}
    if expect == "from job":
        detail["expect"] = job["expect"]
    elif expect is not None:
        detail["expect"] = expect
    made = LiveJob(request_key=key, what=live_state.MAKE, gears=("P",), job_id=receipt.get("id", ""), detail=detail)
    state.jobs[key] = made
    out = live_tools.Live().land(state, made, ServiceResult("poll", receipt, outcome_full=full))
    return out, state.gears["P"], made


def corrupted(name, edit):
    """A recorded clean build with its result's read-back changed by ``edit``: what SW-Agent would hand back had the
    worker read that."""
    run = copy.deepcopy(recorded(name))
    edit(run["full"]["result"])
    return run


# -- the recorded clean builds -------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", BUILDS)
def test_each_recorded_clean_build_is_judged_against_what_it_was_sent_and_lands_built(name):
    run = recorded(name)
    result = parse(run["full"]["result"], request_key=run["job"]["requestKey"], job="part.build")
    assert read_problems(result, run["job"]["expect"]) == []
    assert live_tools.verification_problems(result, run["job"]["expect"]) == []
    out, row, made = land(run["receipt"], run["full"], run["job"])
    assert out["ok"], out
    assert row.state == live_state.BUILT and made.state == "done"
    assert out["documentRef"] == run["full"]["document"]["documentRef"] == row.document_ref
    assert row.artifact_ref == run["full"]["artifacts"][0]["artifactRef"]
    assert out["revision"] == run["full"]["revision"] and out["revisionQualified"] is True
    assert out["bodies"] == 1 and out["volumeMm3"] == run["full"]["result"]["read"]["volumeMm3"]
    assert out["session"] == run["receipt"]["sessionLabel"]


def test_the_2024_build_found_the_preference_off_and_left_it_off_which_is_put_back():
    run = recorded("build-2024-spur_involute")
    assert run["full"]["result"]["preference"] == {"inputDimValOnCreate": {"before": False, "inside": False,
                                                                           "after": False}}
    assert land(run["receipt"], run["full"], run["job"])[0]["ok"]


def test_the_live_tools_send_the_expectations_the_recorded_run_was_judged_by(tmp_path):
    rig = Rig(tmp_path)
    assert rig.call("gear_make", SPUR)["ok"]
    [(_, _, data)] = rig.frames("runExtensionJob")
    assert data["job"]["expect"] == recorded("build-2026-spur_involute")["job"]["expect"]
    assert rig.srv.live.state_for(rig.srv.session).jobs[data["job"]["requestKey"]].detail["expect"] == \
        data["job"]["expect"], "the make keeps the expect it sent, to judge the read-back by"


# -- a clean build whose read-back fails it ------------------------------------------------------------------------


def _set(path, value):
    def edit(result):
        node = result
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value
    return edit


def _drop_globals(result):
    del result["read"]["globals"]
    result["readErrors"] = {"globals": "GetEquationMgr returned nothing."}


def _module_off(result):
    result["read"]["globals"]["Module"] = 1.5 + 1e-4


def _no_read(result):
    result["read"] = {}


BAD_READS = [
    ("two bodies", _set(("read", "bodies"), 2), "The part has 2 solid bodies, where a gear has one."),
    ("no volume", _set(("read", "volumeMm3"), 0), "The part's volume reads 0 mm3"),
    ("a feature in error", _set(("read", "featureErrors"), [["Teeth", 41, False]]),
     "The feature 'Teeth' has an error (code 41)."),
    ("needs a rebuild", _set(("read", "rebuildStatus"), 2), "still needs a rebuild (NeedsRebuild2 status 2)"),
    ("globals unread", _drop_globals, "The read-back could not read globals: GetEquationMgr returned nothing."),
    ("a global off", _module_off, "\"Module\" reads 1.5001 where the maths says 1.5 (degrees)."),
    ("no read-back", _no_read, "carries no read-back, so the part it made is not verified"),
    ("preference not put back", _set(("preference", "inputDimValOnCreate", "after"), False),
     "The user's inputDimValOnCreate was on before the build and is off after it: it was not put back."),
    ("preference unread after", _set(("preference", "inputDimValOnCreate", "after"), "GetUserPreferenceToggle failed."),
     "was not read after the build (unread (GetUserPreferenceToggle failed.)), so that it was put back is not shown"),
    ("preference on inside", _set(("preference", "inputDimValOnCreate", "inside"), True),
     "read on during the build, which asked SW-Agent to hold it off"),
    ("settings not put back", _set(("endBuild", "problems"), ["putting the sketch settings back: E_FAIL"]),
     "The build reported a problem in putting the part's settings back: putting the sketch settings back: E_FAIL"),
]


@pytest.mark.parametrize("label, edit, words", BAD_READS, ids=[b[0] for b in BAD_READS])
def test_a_clean_build_whose_read_back_fails_is_failed_with_its_problem_not_built(label, edit, words):
    run = corrupted("build-2026-spur_involute", edit)
    out, row, _ = land(run["receipt"], run["full"], run["job"])
    assert not out["ok"] and out["error"]["code"] == "verification_failed" and out["layer"] == "verification"
    assert any(words in p for p in out["problems"]), out["problems"]
    assert words in out["error"]["message"]
    assert "It is not taken as built and gear_save will not save it." in out["error"]["message"]
    assert out["error"]["message"].endswith("SW-Agent reported the part the change made as its artifact; "
                                            "gear_discard asks SW-Agent to close it.")
    assert row.state == live_state.FAILED and row.artifact_ref and row.document_ref
    assert out["gear"]["state"] == "failed" and out["changeId"] == run["receipt"]["changeId"]


def test_without_the_expectations_it_was_sent_with_a_build_is_not_taken_as_verified():
    run = recorded("build-2026-spur_involute")
    out, row, _ = land(run["receipt"], run["full"], run["job"], expect=None)
    assert not out["ok"] and row.state == live_state.FAILED
    assert out["problems"] == ["The job's expected values were not kept, so its globals are not judged."]


def test_a_preference_the_job_did_not_report_is_not_judged():
    run = corrupted("build-2026-spur_involute", _set(("preference",), {"inputDimValOnCreate": {}}))
    assert land(run["receipt"], run["full"], run["job"])[0]["ok"]
    run = corrupted("build-2026-spur_involute", lambda r: r.pop("preference"))
    assert land(run["receipt"], run["full"], run["job"])[0]["ok"]


def test_a_gear_whose_verification_failed_is_not_saved_and_is_discarded(tmp_path):
    rig = Rig(tmp_path)
    rig.bridge.result_edit = _set(("read", "bodies"), 2)
    out = rig.call("gear_make", SPUR)
    assert out["error"]["code"] == "verification_failed" and out["gear"]["state"] == "failed"
    saved = rig.call("gear_save", {"gears": ["P"], "folder": rig.folder()})
    assert not saved["ok"] and "is failed, not built" in saved["error"]["message"]
    assert rig.frames("describeDocument") == [] and rig.frames("runSnippet") == []
    again = rig.call("gear_job", {"jobId": out["jobId"]})
    assert again["landedEarlier"] is True and again["error"]["code"] == "verification_failed"
    discarded = rig.call("gear_discard", {"gear": "P"})
    assert discarded["ok"] and discarded["gear"]["state"] == "discarded"
    rig.bridge.result_edit = None
    assert rig.call("gear_make", SPUR)["ok"], "once discarded, the id is made again"
    assert rig.call("gear_save", {"gears": ["P"], "folder": rig.folder()})["ok"]


# -- failures: what was partial, what was retained ------------------------------------------------------------------


def test_the_recorded_build_whose_entry_failed_after_the_act_is_worded_by_what_sw_agent_reported():
    run = recorded("failed-2026-spur_involute")
    out, row, _ = land(run["receipt"], job=run["job"])
    message = out["error"]["message"]
    assert out["error"]["code"] == "extension_failed" and out["layer"] == "job"
    assert message.startswith("The job's entry failed without returning its result, so the step it reached is not "
                              "known: Extension 'gear-generator' (0.4.0), entry 'part.build': QueryValueException")
    assert "stopped at a step" not in message and "did not run" not in message
    assert message.endswith("SW-Agent kept the part the change made as a retained artifact; gear_discard asks "
                            "SW-Agent to close it.")
    assert out["ran"] is True and out["partial"] is True and out["retained"] == 1
    assert "done" not in out and "stoppedAt" not in out, "the job returned no result, so no count is made up"
    assert row.state == live_state.FAILED
    assert row.artifact_ref == run["receipt"]["outcome"]["retainedArtifacts"][0]["artifactRef"]
    assert row.change_id == run["receipt"]["changeId"]


def _failed_build(**changes):
    """The recorded clean result turned into the failure the library throws when the cut step fails."""
    result = copy.deepcopy(RECORDED_BUILD)
    result.update(ok=False, failures=[["Tooth Space", "SolidWorks refused the cut."]], stoppedAt="Tooth Space",
                  rebuilt=False)
    result.update(changes)
    return result


def _receipt(outcome, job_id="j_01M8SH0B67KG8W4ED6SPEF8EMV"):
    return {"ok": True, "summary": "Service job recorded.", "id": job_id, "state": "done",
            "changeId": outcome.get("changeId"), "operation": "runExtensionJob", "requestKey": "gear-m1-x",
            "sessionLabel": "s-4b12db701a01", "outcome": outcome}


def _thrown(result):
    """SW-Agent's report of an entry that threw the library's failure, as the 14:21 receipt shapes it."""
    failed = recorded("failed-2026-spur_involute")["receipt"]["outcome"]
    outcome = {k: v for k, v in failed.items() if k not in ("summary", "error")}
    outcome.update(summary="extension_failed: The gear job stopped.", extensionResult=result,
                   error={"code": "extension_failed", "message": "The gear job stopped."})
    return _receipt(outcome)


def test_a_failure_cut_to_its_last_resort_says_no_done_count():
    whole = _failed_build(requestKey="gear-m1-x")
    cut = {k: whole[k] for k in ("schema", "job", "requestKey", "ok", "library", "document", "stoppedAt", "left")}
    cut.update(failuresCount=1, failures=whole["failures"],
               callLog={"format": 1, "entries": 2109, "cut": "only the failed calls are carried."})
    out, row, _ = land(_thrown(cut), expect=None)
    message = out["error"]["message"]
    assert out["layer"] == "job" and "done" not in out and out["stoppedAt"] == "Tooth Space"
    assert "Before it stopped" not in message and "0 steps" not in message
    assert "The job's result does not carry done, created, features, read, so what it made is not all listed." \
        in message
    assert row.state == live_state.FAILED and out["retained"] == 1


def test_a_failure_whose_done_list_was_shortened_gives_the_whole_count():
    whole = _failed_build(requestKey="gear-m1-x")
    count = len(whole["done"])
    whole.update(done=whole["done"][-5:], doneCount=count,
                 callLog={"format": 1, "entries": 2109, "cut": "only the stopped step's entries are carried."})
    out, _, _ = land(_thrown(whole), expect=None)
    assert out["done"] == count == 85
    assert f"Before it stopped: {count} steps done, 8 features made." in out["error"]["message"]


def test_a_job_the_library_refused_is_not_called_partial_and_its_gate_part_is_still_retained():
    refused = {"schema": 1, "job": "part.build", "requestKey": "gear-m1-x", "ok": False,
               "library": RECORDED_BUILD["library"], "failures": [["the job", "The job asks for library 9.9.9."]],
               "stoppedAt": "the job", "left": "as the gate made it", "refused": "The job asks for library 9.9.9."}
    out, row, _ = land(_thrown(refused), expect=None)
    message = out["error"]["message"]
    assert message.startswith("The library refused the job: The job asks for library 9.9.9. It changed nothing; the "
                              "part is left as the gate made it. SW-Agent kept the part")
    assert out["partial"] is False and out["ran"] is True and out["retained"] == 1
    assert out["refusedByLibrary"] == "The job asks for library 9.9.9." and "done" not in out
    assert row.state == live_state.FAILED and row.artifact_ref, "the gate's part is closed by gear_discard"


def _refused_before_the_act(code="preflight_failed"):
    outcome = copy.deepcopy(recorded("refused-2026-live_edit")["outcome"])
    if code != "preflight_failed":
        outcome["error"] = {"code": code, "message": "The user is in a command."}
    return _receipt(outcome)


@pytest.mark.parametrize("code", ["preflight_failed", "user_busy"])
def test_a_make_sw_agent_refused_before_its_act_is_refused_and_its_id_free(code):
    out, row, _ = land(_refused_before_the_act(code), expect=None)
    assert out["error"]["code"] == code and out["layer"] == "sw-agent"
    assert out["error"]["message"].startswith(f"SW-Agent did not run the job ({code}):")
    assert out["error"]["message"].endswith("Nothing was made; the id P may be made again.")
    assert out["ran"] is False and out["partial"] is False and out["retained"] == 0
    assert row.state == live_state.REFUSED and row.state in live_state.REUSABLE


def test_through_the_tools_a_refused_make_can_be_made_again(tmp_path):
    rig = Rig(tmp_path)
    recorded_outcome = recorded("refused-2026-live_edit")["outcome"]
    rig.bridge.outcomes["runExtensionJob"] = lambda record: dict(copy.deepcopy(recorded_outcome),
                                                                 error={"code": "user_busy",
                                                                        "message": "The user is in a sketch."})
    out = rig.call("gear_make", SPUR)
    assert out["error"]["code"] == "user_busy" and out["gear"]["state"] == "refused"
    rig.bridge.outcomes.pop("runExtensionJob")
    assert rig.call("gear_make", SPUR)["ok"]
    assert len(rig.frames("runExtensionJob")) == 2


def test_a_failure_after_the_act_with_nothing_retained_says_so_and_does_not_hold_the_id(tmp_path):
    rig = Rig(tmp_path)
    rig.bridge.outcomes["runExtensionJob"] = lambda record: {
        "ok": False, "summary": "timeout", "changeId": "c_" + record["id"][2:], "actDispatched": True,
        "outcome": "partial", "error": {"code": "timeout", "message": "The job outlasted its deadline."}}
    out = rig.call("gear_make", SPUR)
    message = out["error"]["message"]
    assert message.startswith("SW-Agent stopped the job after it reached SolidWorks (timeout)")
    assert "reported no retained artifact, so this server has nothing to name to a cleanup" in message
    assert out["gear"]["state"] == "failed" and out["ran"] is True and out["retained"] == 0
    rig.bridge.outcomes.pop("runExtensionJob")
    assert rig.call("gear_make", SPUR)["ok"], "a failed gear with nothing to discard does not hold its id"


# -- a stale reference, in SW-Agent's real shape --------------------------------------------------------------------


def test_only_sw_agents_stale_reference_sentence_marks_a_gear_gone(tmp_path):
    rig = Rig(tmp_path)
    assert rig.call("gear_make", SPUR)["ok"]
    busy = {"ok": False, "summary": "preflight_failed: SolidWorks is busy.",
            "error": {"code": "preflight_failed", "message": "SolidWorks is showing a dialog."},
            "diagnostic": {"kind": "identity"}}
    rig.bridge.outcomes["describeDocument"] = lambda record: busy
    out = rig.call("gear_save", {"gears": ["P"], "folder": rig.folder()})
    assert not out["ok"] and "could not describe gear P's document" in out["error"]["message"]
    assert out["gear"]["state"] == "built", "an identity diagnostic alone does not say the document is gone"
    rig.bridge.outcomes.pop("describeDocument")
    rig.bridge.docs.clear()
    out = rig.call("gear_save", {"gears": ["P"], "folder": rig.folder()})
    assert out["error"]["code"] == "preflight_failed" and out["gear"]["state"] == "gone"
    assert "is stale or unavailable on this worker" in out["error"]["message"]
    assert rig.frames("runSnippet") == []


def test_the_fixtures_hold_no_user_folder():
    for name in BUILDS + ("failed-2026-spur_involute", "refused-2026-live_edit"):
        text = json.dumps(recorded(name))
        assert "\\\\Users\\\\" not in text and "/Users/" not in text and "/home/" not in text, name
