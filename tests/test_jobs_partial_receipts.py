"""Landing SW-Agent's failure receipts as the real bridge writes them (the M1 service review's findings 1, 2, 5, 6).

The shapes follow SW-Agent 690c698 and the gear worker field for field, not the fake bridge's simpler ones:

* ``ExtensionExecutionException.Limit`` (SwAgent.Host/Jobs/ExtensionJobRunner.cs): a structured failure over the
  inline limit becomes ``{truncated: true, summary}``.
* ``WriteAdmission.FinishScopedAct`` (SwAgent.Bridge/Jobs/WriteAdmission.Agent.cs): a failure writes
  ``actDispatched``, ``requestedWriteCompleted: false``, ``diagnostic`` and, after the act, ``retainedArtifacts``;
  ``ChangeHistory.FinalReport`` adds ``outcome`` (``partial`` after the act, ``failed`` or ``cancelled`` before).
* ``Entries.Compact`` (csharp/GearGenerator.Worker/Entries.cs): a failed result over 15,000 bytes has its call log
  made a count, then ``read``, ``done``, ``features``, ``dimensions``, ``created``, ``manual`` in turn cut to their
  last five beside ``<key>Count`` (lists) or left out (objects); its last resort keeps the receipt and six failures
  beside ``failuresCount``.

Every path and title here is made up; none is a user's (the repository is public).
"""

from __future__ import annotations

import copy

import pytest

from gear_generator.jobs import result as jr
from gear_generator.jobs.parts import LIBRARY_NAME, MIN_LIBRARY_VERSION
from gear_generator.jobs.service import ServiceResult

KEY = "gj-test-partial-receipts"
JOB_ID = "j_01ARZ3NDEKTSV4RRFFQ69G5FAV"
CHANGE = "c_01ARZ3NDEKTSV4RRFFQ69G5FAV"
LABEL = "s-0123456789ab"
ARTIFACT_PATH = r"C:\SwAgentData\artifacts\Part3.SLDPRT"           # made up; stands for a path SW-Agent may name
BACKUP_DIR = r"C:\SwAgentData\backups\c_01ARZ3NDEKTSV4RRFFQ69G5FAV"


def failed_result(**over):
    """A whole failed part.build result, as Results.ToJson writes it (every key present)."""
    data = {
        "schema": 1, "job": "part.build", "requestKey": KEY, "ok": False,
        "library": {"name": LIBRARY_NAME, "version": MIN_LIBRARY_VERSION, "form": "library"},
        "solidworks": {"revision": "34.0.0"},
        "document": {"title": "Part3", "path": "", "documentRef": ""},
        "kind": "spur", "recipe": "involute", "trig": "degrees",
        "done": [f"step {n}" for n in range(1, 41)],
        "failures": [["Cut", "SolidWorks refused the cut."]], "stoppedAt": "Cut",
        "features": [f"Feature {n}" for n in range(1, 13)], "dimensions": {"Width@Blank": "D1@Blank"},
        "manual": [], "checks": [], "rebuilt": True, "saved": "",
        "components": {}, "mates": [], "mateProblems": [], "turnedRound": [],
        "read": {"bodies": 1}, "readErrors": {},
        "created": {"documents": ["Part3"], "components": [], "mates": [], "features": ["Feature 1"]},
        "left": "open, unsaved",
    }
    data.update(over)
    return data


def compact(data, keys):
    """``Entries.Compact`` for the keys the loop reached before the result fit: the call log made a count, each list
    cut to its last five beside ``<key>Count``, each object (or empty list) left out."""
    out = copy.deepcopy(data)
    out["callLog"] = {"format": 1, "entries": 812, "complete": True, "failedCalls": ["Cut: FeatureCut4 -> null"],
                      "cut": "A failed job's result is cut to fit SW-Agent's inline limit; "
                             "the entries are not carried."}
    out["readLog"] = {"format": 1, "entries": 0}
    for key in keys:
        if isinstance(out.get(key), list) and out[key]:
            out[key + "Count"] = len(out[key])
            out[key] = out[key][-5:]
        else:
            out.pop(key, None)
    return out


def last_resort(data, failures):
    """``Entries.Compact``'s last resort: the receipt and the first six failures beside ``failuresCount``."""
    return {"schema": data["schema"], "job": data["job"], "requestKey": data["requestKey"], "ok": False,
            "library": data["library"], "document": data["document"], "failuresCount": len(failures),
            "failures": failures[:6], "stoppedAt": data["stoppedAt"], "left": data["left"]}


def report(code, *, ok=False, act=True, ended=None, artifacts=(ARTIFACT_PATH,), **over):
    """A change report as FinishScopedAct and ChangeHistory.FinalReport leave it (the parts this module reads, and
    the receipt fields beside them)."""
    body = {
        "ok": ok, "summary": "The worker did not verify this request." if not ok else "Created and verified.",
        "changeId": CHANGE, "route": "isolated-part-creation", "planHash": "sha256:" + "0" * 64,
        "actDispatched": act, "writeContract": "agent-write/1", "recoveryPolicy": "retain-artifacts",
        "recoveryGuarantee": "retain-artifacts" if act else "no-act",
        "outcome": ended or ("success" if ok else "partial" if act else "failed"),
    }
    if not ok:
        body["error"] = {"code": code, "message": f"SW-Agent said {code}."}
        body["requestedWriteCompleted"] = False
        body["stage"] = "verifying" if act else "preflight"
        body["diagnostic"] = {"phase": "verification" if act else "request", "next": "Poll sw_change for evidence."}
    if act and not ok:
        body["retainedArtifacts"] = [{"artifactRef": a, "detail": "Part3 (stamp 7, dirty True)"} for a in artifacts]
        body["backupDir"] = BACKUP_DIR
    body.update(over)
    return body


def build_lines(job_result):
    """``to_build_result`` with plain types (no swbuild): the done lines a log would print."""
    return job_result.to_build_result(build_result=dict, mate_state=dict)["done"]


# --------------------------------------------------------------------------------------------------- finding 1

def test_a_structured_failure_sw_agent_cut_lands_in_the_job_layer_with_its_code_and_change():
    cut = {"truncated": True, "summary": "The extension failure result exceeded the inline size limit."}
    landed = jr.land(report("extension_failed", extensionResult=cut), request_key=KEY, job="part.build")
    assert landed.layer == jr.LAYER_JOB and landed.result is None and landed.result_cut
    assert landed.error_code == "extension_failed" and landed.change_id == CHANGE
    assert landed.ran and landed.partial and not landed.ok
    sentence = landed.sentence()
    assert sentence.startswith("The job stopped at a step; its result was too large for SW-Agent to keep.")
    assert sentence.endswith("SW-Agent said extension_failed.")
    assert len(landed.retained_artifacts) == 1                        # the caller words what was kept


def test_a_cut_result_is_still_never_parsed_as_a_result():
    with pytest.raises(jr.ResultError, match="cut"):
        jr.parse({"truncated": True, "summary": "too large"})


def test_a_whole_structured_failure_still_lands_with_its_result_and_what_was_kept():
    landed = jr.land(report("extension_failed", extensionResult=failed_result()), request_key=KEY)
    assert landed.layer == jr.LAYER_JOB and landed.result is not None and not landed.result_cut
    assert landed.sentence() == "The job stopped at Cut. Cut: SolidWorks refused the cut."
    assert landed.partial and len(landed.retained_artifacts) == 1


# --------------------------------------------------------------------------------------------------- finding 2

@pytest.mark.parametrize("code", ["verify_incomplete", "timeout", "sw_lost", "cancelled"])
def test_a_failure_after_the_act_is_not_reported_as_did_not_run(code):
    landed = jr.land(report(code, artifacts=(ARTIFACT_PATH, "doc:0002")), request_key=KEY, job="part.build")
    assert landed.layer == jr.LAYER_SW_AGENT and landed.result is None
    assert landed.act_dispatched is True and landed.change_outcome == "partial"
    assert landed.ran and landed.partial
    assert [a["artifactRef"] for a in landed.retained_artifacts] == [ARTIFACT_PATH, "doc:0002"]
    sentence = landed.sentence()
    assert "did not run" not in sentence
    assert sentence == f"SW-Agent stopped the job after it reached SolidWorks ({code}): SW-Agent said {code}."


def test_a_partial_outcome_alone_says_the_job_ran():
    body = report("timeout")
    del body["actDispatched"]
    landed = jr.land(body)
    assert landed.act_dispatched is None and landed.ran and "did not run" not in landed.sentence()


@pytest.mark.parametrize("code, ended", [("preflight_failed", "failed"), ("not_confirmed", "failed"),
                                         ("cancelled", "cancelled")])
def test_a_failure_before_the_act_did_not_run(code, ended):
    landed = jr.land(report(code, act=False, ended=ended))
    assert landed.act_dispatched is False and not landed.ran and not landed.partial
    assert landed.retained_artifacts == ()
    assert landed.sentence() == f"SW-Agent did not run the job ({code}): SW-Agent said {code}."


def test_a_refusal_with_no_change_report_still_did_not_run():
    landed = jr.land({"ok": False, "error": {"code": "user_busy", "message": "busy"}})
    assert landed.act_dispatched is None and landed.change_outcome == "" and not landed.ran
    assert landed.sentence() == "SW-Agent did not run the job (user_busy): busy"


def test_a_clean_change_keeps_its_receipt_fields():
    ok = failed_result(ok=True, failures=[], stoppedAt="")
    landed = jr.land(report(None, ok=True, result=ok), request_key=KEY, job="part.build")
    assert landed.ok and landed.ran and not landed.partial
    assert landed.act_dispatched is True and landed.change_outcome == "success" and landed.error_message is None


@pytest.mark.parametrize("over, words", [
    ({"actDispatched": "yes"}, "actDispatched"),
    ({"outcome": {"ok": True}}, "how the change ended"),
    ({"retainedArtifacts": [{"detail": "no ref"}]}, "retainedArtifacts"),
    ({"retainedArtifacts": "C:\\a.sldprt"}, "retainedArtifacts"),
])
def test_a_malformed_receipt_field_is_refused(over, words):
    with pytest.raises(jr.ResultError, match=words):
        jr.land(report("timeout", **over))


def test_the_transports_landing_reads_the_real_receipt_shape():
    """Through ``ServiceResult.landed``, as the transport hands on a finished poll (state ``done``, outcome whole)."""
    payload = {"ok": True, "id": JOB_ID, "state": "done", "changeId": CHANGE, "operation": "runExtensionJob",
               "requestKey": KEY, "client": "gear-generator", "sessionLabel": LABEL, "sessionClient": "claude-code",
               "outcome": report("verify_incomplete")}
    landed = ServiceResult("poll", payload).landed(request_key=KEY, job="part.build")
    assert landed.layer == jr.LAYER_SW_AGENT and landed.partial and landed.change_id == CHANGE
    cut = {"truncated": True, "summary": "The extension failure result exceeded the inline size limit."}
    payload["outcome"] = report("extension_failed", extensionResult=cut)
    landed = ServiceResult("poll", payload).landed(request_key=KEY, job="part.build")
    assert landed.layer == jr.LAYER_JOB and landed.result_cut and landed.change_id == CHANGE


# --------------------------------------------------------------------------------------------------- finding 5

def test_the_csharp_done_count_says_how_many_steps_are_not_listed():
    r = jr.parse(compact(failed_result(), ["read", "done"]), request_key=KEY, job="part.build")
    assert r.done == ("step 36", "step 37", "step 38", "step 39", "step 40") and r.done_count == 40
    assert not r.done_complete and r.cut and r.left_out == ("read",)
    assert r.shortened == {"done": 40}
    lines = build_lines(r)
    assert lines[0] == "(35 earlier step(s) done, not listed in the job's result)"
    assert lines[1] == "(not carried in the job's result, cut to fit SW-Agent's limit: read)"
    assert lines[2:] == list(r.done)


def test_every_object_the_compaction_left_out_is_named_never_read_as_empty():
    r = jr.parse(compact(failed_result(), list(jr._COMPACTED)))
    # Objects are left out whole; so is an empty list (manual), which Compact removes rather than shortens.
    assert r.left_out == ("read", "dimensions", "created", "manual") and r.created == jr.Created()
    assert r.shortened == {"done": 40, "features": 12}
    lines = build_lines(r)
    assert "(features: 5 of 12 listed; the job's result was cut to fit SW-Agent's limit)" in lines
    assert "(not carried in the job's result, cut to fit SW-Agent's limit: read, dimensions, created, manual)" in lines


def test_the_last_resort_keeps_the_receipt_and_says_what_it_dropped():
    failures = [[f"Step {n}", f"SolidWorks refused step {n}."] for n in range(1, 10)]
    data = last_resort(failed_result(failures=failures, stoppedAt="Step 1"), failures)
    r = jr.parse(data, request_key=KEY, job="part.build")
    assert len(r.failures) == 6 and r.shortened == {"failures": 9}
    assert r.done == () and r.done_count == 0 and not r.done_complete  # "done" left out is not "nothing done"
    assert {"done", "created", "checks", "read", "features"} <= set(r.left_out)
    lines = build_lines(r)
    assert lines[0] == "(failures: 6 of 9 listed; the job's result was cut to fit SW-Agent's limit)"
    assert lines[1].startswith("(not carried in the job's result, cut to fit SW-Agent's limit: solidworks, kind")


def test_a_whole_result_is_not_cut():
    r = jr.parse(failed_result())
    assert not r.cut and r.done_complete and r.shortened == {} and r.left_out == ()
    assert build_lines(r) == list(r.done)


def test_a_cut_under_the_limit_left_nothing_out():
    r = jr.parse(compact(failed_result(), []))                         # the call log alone made it fit
    assert not r.cut and r.left_out == () and r.extra["callLog"]["entries"] == 812


@pytest.mark.parametrize("over, words", [
    ({"doneCount": 40}, "says nothing of being cut"),
    ({"featuresCount": 3}, "says nothing of being cut"),
])
def test_a_count_on_a_whole_result_is_refused(over, words):
    with pytest.raises(jr.ResultError, match=words):
        jr.parse(failed_result(**over))


def test_a_count_below_what_is_listed_is_refused():
    data = compact(failed_result(), ["read", "done"])
    data["doneCount"] = 3
    with pytest.raises(jr.ResultError, match="3 steps were done and lists 5"):
        jr.parse(data)
    data = compact(failed_result(), ["read", "done", "features"])
    data["featuresCount"] = 2
    with pytest.raises(jr.ResultError, match="featuresCount is 2 and it lists 5"):
        jr.parse(data)


def test_both_forms_of_a_shortened_done_at_once_are_refused():
    data = compact(failed_result(), ["read", "done"])
    data["done"] = {"count": 40, "last": data["done"]}
    with pytest.raises(jr.ResultError, match="doneCount beside it"):
        jr.parse(data)


# --------------------------------------------------------------------------------------------------- finding 6

def test_the_session_a_job_ran_for_is_kept():
    landed = jr.land(report("timeout"), session_label=LABEL)
    assert landed.attributed and landed.session_label == LABEL
    assert not jr.land(report("timeout")).attributed
    with pytest.raises(jr.ResultError, match="session label"):
        jr.land(report("timeout"), session_label="  ")


def test_a_landed_outcome_does_not_print_the_users_paths():
    landed = jr.land(report("sw_lost"), session_label=LABEL)
    text = repr(landed)
    assert ARTIFACT_PATH not in text and BACKUP_DIR not in text and "Part3 (stamp" not in text
    assert ARTIFACT_PATH not in landed.sentence() and "Part3" not in landed.sentence()
    assert landed.outcome["backupDir"] == BACKUP_DIR                   # kept for the server, only not printed
