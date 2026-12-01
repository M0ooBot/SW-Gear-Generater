"""jobs.service: the delegated operations besides runExtensionJob (submit_operation, run_operation) keep every
promise submit keeps: the grant only in the frame, a key sent once, the input bound as SW-Agent binds it, and a
receipt held to the operation its key was sent as. Against the fake bridge on the real wire; no SolidWorks."""

from __future__ import annotations

import pytest

from test_mcp_live_bridge import GRANT, LiveBridge, factory

from gear_generator.jobs import service as sv
from gear_generator.jobs.transport import DuplicateSubmission, StillPending
from gear_generator.mcp import live_config

CLEANUP = {"changeId": "c_01M8RX36V6NKBXKDDWCVXTA15R", "artifactRefs": ["artifact:" + "0" * 32]}


def transport(bridge, **kwargs):
    t = factory(bridge)(live_config.DEFAULT)
    t.set_grant(GRANT)
    return t


def test_describe_is_sent_as_its_own_operation_and_its_receipt_is_held_to_it():
    bridge = LiveBridge()
    t = transport(bridge)
    document = bridge.new_document("Part9")
    result = t.run_operation("describeDocument", {"target": document["documentRef"]}, request_key="k-1",
                             wait_seconds=5)
    assert result.succeeded and result.whole_outcome()["title"] == "Part9"
    assert bridge.submitted[0][:2] == ("describeDocument", "k-1")
    assert result.change_id is None, "a read makes no change"


def test_a_pending_cleanup_is_polled_as_cleanup_change():
    bridge = LiveBridge()
    bridge.done_after["cleanupChange"] = 5
    t = transport(bridge)
    with pytest.raises(StillPending) as held:
        t.run_operation("cleanupChange", CLEANUP, request_key="k-2", wait_seconds=0)
    assert held.value.payload["state"] == "confirming"
    receipt = t.poll(held.value.job_id)
    assert receipt.pending and receipt.payload["operation"] == "cleanupChange"


def test_a_receipt_naming_another_operation_is_a_protocol_error():
    bridge = LiveBridge()
    t = transport(bridge)
    bridge.receipt_edit = lambda receipt: receipt.update(operation="runExtensionJob")
    with pytest.raises(sv.ServiceProtocolError, match="operation 'runExtensionJob'"):
        t.submit_operation("describeDocument", {"target": "document:" + "1" * 32}, request_key="k-3")


@pytest.mark.parametrize("operation, data, words", [
    ("runExtensionJob", {}, "submit\\(job, route\\)"),
    ("runEverything", {}, "not one of SW-Agent's service operations"),
    ("listOpenDocuments", {}, "not asked for in this service's hello"),
    ("describeDocument", {"target": "x", "requestKey": "k"}, "on the submit frame"),
    ("describeDocument", {"target": GRANT}, "grant's text"),
    ("describeDocument", {"target": float("nan")}, "JSON"),
])
def test_what_sw_agent_would_refuse_is_refused_before_anything_is_sent(operation, data, words):
    bridge = LiveBridge()
    t = transport(bridge)
    with pytest.raises(ValueError, match=words):
        t.submit_operation(operation, data, request_key="k-4")
    assert bridge.submitted == []


def test_no_grant_and_a_key_sent_twice_are_refused():
    bridge = LiveBridge()
    t = transport(bridge)
    t.submit_operation("describeDocument", {"target": "document:" + "2" * 32}, request_key="k-5")
    with pytest.raises(DuplicateSubmission):
        t.submit_operation("describeDocument", {"target": "document:" + "2" * 32}, request_key="k-5")
    t.clear_grant()
    with pytest.raises(sv.NoGrant, match="cleanupChange needs a grant"):
        t.submit_operation("cleanupChange", CLEANUP, request_key="k-6")
    assert [key for _, key, _ in bridge.submitted] == ["k-5"]
