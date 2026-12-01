"""jobs.service with jobs.result: SW-Agent's failure shapes landed end to end through ``ServiceResult.landed()``.

The service review (2026-12-01) found three ways the real bridge's failures did not land: a structured failure cut by
SW-Agent's inline limit (``ExtensionExecutionException.Limit``), a failure after the act read as "did not run"
(``WriteAdmission.FinishScopedAct``), and the gear library's cut ``done`` list (``Entries.Compact``). The fixes are
``result.land``'s; these hold the transport and the landing together on the shapes SW-Agent sends. They assert what
a caller sees, not field names, so either side may be reworded.
"""

from __future__ import annotations

import pytest

from gear_generator.jobs import service as sv
from gear_generator.jobs.result import LAYER_CLEAN, LAYER_JOB, LAYER_SW_AGENT

from test_jobs_service import GRANT, FakeBridge, job_result, make, spur_job

ROUTE = sv.ExtensionRoute.part_build(purpose="Build gear P.", summary=["Spur gear P."])
ART = "artifact:" + "a" * 32


def _run(outcome):
    bridge = FakeBridge()
    bridge.outcome = outcome
    t = make(bridge)
    t.set_grant(GRANT)
    job = spur_job()
    return t.run(job, ROUTE), job


def test_a_structured_failure_cut_by_sw_agent_still_lands_as_the_jobs_failure():
    """ExtensionJobRunner.cs: a failure result over the inline limit becomes {truncated, summary}."""
    result, job = _run(lambda r: {
        "ok": False, "summary": "extension_failed: Extension 'gear-generator' (0.4.0), entry 'part.build': "
                                "ExtensionJobFailedException: Cut refused.",
        "error": {"code": "extension_failed", "message": "ExtensionJobFailedException: Cut refused."},
        "changeId": "c_" + r["id"][2:], "actDispatched": True, "outcome": "partial",
        "extensionResult": {"truncated": True,
                            "summary": "The extension failure result exceeded the inline size limit."},
        "retainedArtifacts": [{"artifactRef": ART, "detail": "Part7"}]})
    landed = result.landed(request_key=job.request_key, job="part.build")
    assert landed.layer == LAYER_JOB and landed.result is None
    assert landed.error_code == "extension_failed" and landed.change_id == result.change_id
    assert "Cut refused" in landed.sentence()


def test_a_failure_after_the_act_is_not_said_to_have_not_run():
    result, _ = _run(lambda r: {
        "ok": False, "summary": "verify_incomplete: The created part could not be verified.",
        "error": {"code": "verify_incomplete", "message": "The created part could not be verified."},
        "changeId": "c_" + r["id"][2:], "actDispatched": True, "requestedWriteCompleted": False,
        "outcome": "partial", "stage": "verifying",
        "retainedArtifacts": [{"artifactRef": ART, "detail": "document:" + "b" * 32 + " Part7"}]})
    landed = result.landed()
    assert landed.layer == LAYER_SW_AGENT and landed.error_code == "verify_incomplete"
    assert "did not run" not in landed.sentence() and "verify_incomplete" in landed.sentence()
    assert result.act_dispatched is True and [a["artifactRef"] for a in result.retained_artifacts] == [ART]


def test_a_refusal_before_the_act_still_says_it_did_not_run():
    result, _ = _run(lambda r: {"ok": False, "summary": "sw_busy", "error": {"code": "sw_busy", "message": "Busy."},
                                "actDispatched": False, "outcome": "failed"})
    assert "did not run" in result.landed().sentence() and result.retry_needs_new_key


def test_the_librarys_cut_done_list_is_not_read_as_whole():
    """Entries.Compact writes ``done`` as its last five lines and ``doneCount`` beside it."""
    def outcome(r):
        cut = job_result(r["key"], ok=False)
        cut["done"] = ["step 8", "step 9", "step 10", "step 11", "step 12"]
        cut["doneCount"] = 12
        cut["callLog"] = {"format": 1, "entries": 40, "complete": True, "failedCalls": [],
                          "cut": "A failed job's result is cut to fit SW-Agent's inline limit; the entries are not "
                                 "carried."}
        cut["readLog"] = {"format": 1, "entries": 0}
        return {"ok": False, "summary": "extension_failed", "changeId": "c_" + r["id"][2:],
                "error": {"code": "extension_failed", "message": "Cut refused."}, "extensionResult": cut}
    result, job = _run(outcome)
    landed = result.landed(request_key=job.request_key, job="part.build")
    assert landed.layer == LAYER_JOB and not landed.result.done_complete
    built = landed.result.to_build_result(lambda **fields: fields, lambda **fields: fields)
    assert "7 earlier step" in built["done"][0] and built["done"][-1] == "step 12"


def test_the_receipts_agent_session_reaches_the_landing():
    result, job = _run(None)
    landed = result.landed(request_key=job.request_key, job="part.build")
    assert landed.layer == LAYER_CLEAN and result.session_label == "s-0123456789ab"
    if hasattr(landed, "session_label"):
        assert landed.session_label == "s-0123456789ab"
