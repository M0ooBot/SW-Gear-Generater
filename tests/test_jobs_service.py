"""jobs.service: ServiceTransport against a fake SW-Agent bridge speaking the real wire (PLAN-MCP §2.6, SPEC/09 X1, X2).

The fake follows SW-Agent 690c698's sources: the hello line (``HelloLine``, ``AgentPipeServer.Refusal``,
``ServicePipeSession.Negotiate``), 4-byte little-endian frames of at most 256 KiB (``FramedChannel``,
``ServiceProtocol``), the submit frame's allowed members, ``ExtensionJobs.Prepare``'s input rules, the ledger's replay
before the grant and its conflict (``ClientJobLedger``), the grant refusals (``ServiceGrants.Authorize``) and the
receipt (``ServicePipeSession.Reply``). Where the SW-Agent checkout is present, the constants are held to its text.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from gear_generator.jobs import service as sv
from gear_generator.jobs.model import job_for_spec
from gear_generator.jobs.result import LAYER_CLEAN, LAYER_JOB
from gear_generator.jobs.transport import (AcknowledgementLost, DuplicateSubmission, ShimTransport, StillPending,
                                           TransportError, TruncatedResult)
from gear_generator.spec import GearSpec

ROOT = Path(__file__).resolve().parents[1]
SWAGENT = Path(os.environ.get("GEAR_SWAGENT_CHECKOUT", "/mnt/c/Users/M0obo/source/Gear-SWAgent-M1SDK"))
GRANT = "ab" * 32
GRANT2 = "cd" * 32
OWNER = "0f" * 32
CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
SUBMIT_MEMBERS = {"type", "requestKey", "operation", "input", "initiatingSessionId", "studyId", "grant"}
PREPARE_FIELDS = {"extension", "entry", "job", "purpose", "summary", "effects", "targets", "outputFolder",
                  "newDocument", "activeConfiguration", "writeContract", "recoveryPolicy", "expectedState",
                  "timeoutMinutes", "params"}


def job_result(key, ok=True):
    data = {"schema": 1, "job": "part.build", "requestKey": key, "ok": ok, "document": {"title": "Part7"},
            "kind": "spur", "recipe": "A", "trig": "degrees", "done": ["new part Part7"], "features": ["Blank"],
            "rebuilt": ok, "failures": [] if ok else [["Cut", "refused"]], "stoppedAt": "" if ok else "Cut",
            "created": {"documents": ["Part7"]}, "left": "open, unsaved"}
    return data


# --------------------------------------------------------------------------------------------------- the fake bridge

class FakePipe(sv.Pipe):
    def __init__(self, bridge):
        self.bridge, self.inbox, self.out = bridge, bytearray(), bytearray()
        self.greeted = False
        self.closed = self.hung_up = False
        self.writes = []

    def write(self, data):
        if self.closed or self.hung_up:
            raise sv.ConnectionLost("closed")
        self.writes.append(bytes(data))
        self.inbox.extend(data)
        self.bridge.process(self)

    def read(self, size, deadline):
        if len(self.out) >= size:
            chunk = bytes(self.out[:size])
            del self.out[:size]
            return chunk
        if self.hung_up:
            raise sv.ConnectionLost("SW-Agent closed its pipe.")
        raise sv.ServiceTimeout("no answer")

    def close(self):
        self.closed = True


class FakeBridge:
    """The bridge's side of the service pipe, as far as these tests need it."""

    def __init__(self, tmp_path=None):
        self.pipes = []
        self.grants = {GRANT: {"service": "gear-generator", "owner": None, "expired": False,
                               "ceiling": "modifies-models", "session": "s-0123456789ab"}}
        self.ledger = {}                    # (owner, key) -> job id
        self.jobs = {}                      # job id -> record
        self.dispatched = []
        self.polls_before_done = 2
        self.outcome = None                 # callable(record) -> outcome; default: a clean job result
        self.hello_reply = None             # replaces the reply line when set
        self.agree_version = 2
        self.unavailable = 0                # connector refusals before a pipe opens
        self.drop_before = 0                # frames dropped (pipe hung up) before they are processed
        self.drop_after = 0                 # frames processed, then the pipe hangs up with no reply
        self.reply_override = None          # callable(message) -> raw frame bytes
        self.receipt_edit = None            # callable(receipt) -> None
        self.state_after = "acting"
        self.cancelled = []
        self.counter = 0

    def connector(self, name, timeout):
        self.names = getattr(self, "names", []) + [name]
        if self.unavailable:
            self.unavailable -= 1
            raise sv.ServiceUnavailable("No SW-Agent bridge is listening.")
        pipe = FakePipe(self)
        self.pipes.append(pipe)
        return pipe

    # --- wire

    def process(self, pipe):
        if not pipe.greeted:
            if b"\n" not in pipe.inbox:
                return
            line, _, rest = bytes(pipe.inbox).partition(b"\n")
            pipe.inbox[:] = rest
            assert len(line) + 1 <= 4096
            self.hello = json.loads(line)
            pipe.greeted = True
            reply = self.hello_reply or self.greet(self.hello)
            pipe.out.extend(json.dumps(reply).encode() + b"\n")
            return
        while len(pipe.inbox) >= 4:
            (length,) = struct.unpack("<I", pipe.inbox[:4])
            assert 0 < length <= 256 * 1024
            if len(pipe.inbox) < 4 + length:
                return
            body = bytes(pipe.inbox[4:4 + length])
            del pipe.inbox[:4 + length]
            message = json.loads(body)
            if self.drop_before:
                self.drop_before -= 1
                pipe.hung_up = True
                return
            if self.reply_override is not None:
                pipe.out.extend(self.reply_override(message))
                continue
            result = self.dispatch(pipe, message)
            if self.drop_after:
                self.drop_after -= 1
                pipe.hung_up = True
                return
            payload = json.dumps({"type": "service.reply", "result": result}).encode()
            pipe.out.extend(struct.pack("<I", len(payload)) + payload)

    def greet(self, hello):
        assert set(hello) == {"role", "protocol", "client", "sessionId", "caller", "service"}
        assert hello["role"] == "app" and hello["protocol"] == 2 and hello["caller"] == "windows"
        service = hello["service"]
        assert re.fullmatch(r"[0-9a-fA-F]{64}", service["ownerToken"]) and service["versions"] == [2]
        self.owner = hashlib.sha256((service["name"] + ":" + service["ownerToken"].upper()).encode()).hexdigest()
        self.service = service["name"]
        return {"ok": True, "service": {"version": self.agree_version, "operations": service["operations"]}}

    # --- requests

    def failure(self, code, message):
        return {"ok": False, "summary": message, "error": {"code": code, "message": message}}

    def new_id(self):
        self.counter += 1
        n, digits = self.counter, []
        for _ in range(25):
            digits.append(CROCKFORD[n % 32])
            n //= 32
        return "j_0" + "".join(reversed(digits))

    def dispatch(self, pipe, message):
        kind = message.get("type")
        if kind == "service.submit":
            assert set(message) <= SUBMIT_MEMBERS
            return self.submit(message)
        if kind == "service.poll":
            assert set(message) == {"type", "jobId"}
            record = self.jobs.get(message["jobId"])
            if record is None or record["owner"] != self.owner:
                return self.failure("not_found", "No service job with that ID belongs to this client.")
            record["polls"] += 1
            return self.receipt(record)
        if kind == "service.cancel":
            assert set(message) == {"type", "jobId"}
            self.cancelled.append(message["jobId"])
            return {"ok": True, "summary": "Cancellation requested."}
        return self.failure("invalid_argument", "Expected a service submit, poll, or cancel request.")

    def submit(self, message):
        key, data, grant = message["requestKey"], message["input"], message.get("grant")
        assert re.fullmatch(r"[A-Za-z0-9._-]{1,128}", key)
        assert message["operation"] in self.hello["service"]["operations"]
        if any(g in json.dumps(data).lower() or g in key for g in self.grants):
            return self.failure("invalid_argument", "Supply service grants only in the submit frame's grant field.")
        held = self.ledger.get((self.owner, key))
        if held is not None:                                       # the replay is looked up before the grant
            if self.jobs[held]["input"] != data:
                return self.failure("invalid_argument", sv.KEY_CONFLICT)
            return self.receipt(self.jobs[held])
        assert "requestKey" not in data
        if message["operation"] == "runExtensionJob":
            assert set(data) <= PREPARE_FIELDS
            assert isinstance(data["job"], (dict, list)) and isinstance(data["summary"], list)
        if grant is None:
            return self.failure("invalid_argument", "This operation requires a service grant.")
        held_grant = self.grants.get(grant)
        if held_grant is None:
            return self.failure("invalid_argument",
                                "The grant is unknown. Grants do not outlive the bridge. Request a new grant.")
        if held_grant["owner"] not in (None, self.owner):
            return self.failure("invalid_argument", "The grant belongs to another service owner.")
        if held_grant["expired"]:
            return self.failure("invalid_argument", "The grant expired.")
        held_grant["owner"] = self.owner
        job_id = self.new_id()
        operation = message["operation"]
        write = data.get("effects", "read-only") != "read-only" if operation in ("runExtensionJob", "runSnippet") \
            else operation == "cleanupChange"
        record = {"id": job_id, "key": key, "owner": self.owner, "input": data, "polls": 0,
                  "session": held_grant["session"], "write": write, "operation": operation}
        self.jobs[job_id] = record
        self.ledger[(self.owner, key)] = job_id
        self.dispatched.append(job_id)
        return self.receipt(record)

    def receipt(self, record):
        done = record["polls"] >= self.polls_before_done
        receipt = {"ok": True, "summary": "Service job recorded.", "id": record["id"],
                   "state": "done" if done else self.state_after,
                   "operation": record.get("operation", "runExtensionJob"),
                   "requestKey": record["key"], "slot": "User", "client": self.service,
                   "sessionLabel": record["session"], "sessionClient": "claude-code"}
        if record["write"]:
            receipt["changeId"] = "c_" + record["id"][2:]
        if done:
            receipt["outcome"] = (self.outcome or self.clean)(record)
        if self.receipt_edit is not None:
            self.receipt_edit(receipt)
        return receipt

    def clean(self, record):
        return {"ok": True, "summary": "Created and verified.", "changeId": "c_" + record["id"][2:],
                "result": job_result(record["key"])}


ROUTE = sv.ExtensionRoute.part_build(purpose="Build gear P as a new part.",
                                     summary=["Spur gear P: module 1.5, 25 teeth, bore 10 mm."])


@pytest.fixture
def bridge():
    return FakeBridge()


def make(bridge, **kwargs):
    kwargs.setdefault("connector", bridge.connector)
    kwargs.setdefault("pipe_name", r"\\.\pipe\SwAgent-S-1-5-21-1-2-3-1001-test")
    kwargs.setdefault("owner_token", OWNER)
    kwargs.setdefault("sleep", lambda seconds: None)
    transport = sv.ServiceTransport(**kwargs)
    return transport


def spur_job(key="gj-" + "1" * 32):
    return job_for_spec(GearSpec(), key)


def sent_frames(bridge):
    frames = []
    for pipe in bridge.pipes:
        data = b"".join(pipe.writes)
        data = data[data.index(b"\n") + 1:]
        while data:
            (length,) = struct.unpack("<I", data[:4])
            frames.append(json.loads(data[4:4 + length]))
            data = data[4 + length:]
    return frames


# --------------------------------------------------------------------------------------------------- the hello

def test_start_greets_as_an_app_with_service_version_2(bridge):
    t = make(bridge)
    agreement = t.start()
    assert agreement == sv.Agreement(2, ("runExtensionJob",)) and t.connected and t.connections == 1
    service = bridge.hello["service"]
    assert service == {"name": "gear-generator", "ownerToken": OWNER, "versions": [2],
                       "operations": ["runExtensionJob"]}
    assert bridge.hello["client"] == sv.__version__


def test_a_launch_token_goes_in_the_registration(bridge):
    make(bridge, launch_token="9" * 64).start()
    assert bridge.hello["service"]["launchToken"] == "9" * 64


@pytest.mark.parametrize("reply, match", [
    ({"ok": False, "reason": "this bridge does not serve service clients"}, "does not serve service clients"),
    ({"ok": True, "service": {"version": 1, "operations": ["runExtensionJob"]}}, "version 1"),
    ({"ok": True, "service": {"version": 2, "operations": ["runQuery"]}}, "did not agree runExtensionJob"),
])
def test_a_refused_or_short_agreement_is_refused_and_not_retried(bridge, reply, match):
    bridge.hello_reply = reply
    t = make(bridge)
    with pytest.raises(sv.ServiceRefused, match=match):
        t.start()
    assert len(bridge.pipes) == 1 and bridge.pipes[0].closed and not t.connected


def test_a_bridge_that_is_not_there_is_tried_a_bounded_number_of_times(bridge):
    bridge.unavailable = 10
    pauses = []
    t = make(bridge, reconnect_attempts=3, reconnect_pause=0.5, sleep=pauses.append)
    with pytest.raises(sv.ServiceUnavailable, match="3 attempt"):
        t.start()
    assert pauses == [0.5, 1.0] and not bridge.pipes


class RawPipe(sv.Pipe):
    """A pipe that answers whatever bytes it was given, and records what it was sent."""

    def __init__(self, answer):
        self.answer, self.sent, self.closed = bytearray(answer), bytearray(), False

    def write(self, data):
        self.sent.extend(data)

    def read(self, size, deadline):
        if len(self.answer) < size:
            raise sv.ServiceTimeout("no answer")
        chunk = bytes(self.answer[:size])
        del self.answer[:size]
        return chunk

    def close(self):
        self.closed = True


@pytest.mark.parametrize("answer, error, match", [
    (b"x" * 5000, sv.ServiceProtocolError, "longer"),
    (b"not json\n", sv.ServiceProtocolError, "not JSON"),
    (b'{"ok":true}\n', sv.ServiceProtocolError, "without a service agreement"),
    (b'{"reason":"x"}\n', sv.ServiceProtocolError, "no ok field"),
    (b'{"ok":true,"service":{"version":2,"operations":["runExtensionJob"]}}', sv.ServiceTimeout, "no answer"),
])
def test_a_hello_reply_that_is_not_one_closes_the_pipe(answer, error, match):
    t = sv.ServiceTransport(owner_token=OWNER)
    pipe = RawPipe(answer)
    with pytest.raises(error, match=match):
        sv.ServiceConnection.greet(pipe, t._hello(), ("runExtensionJob",))
    assert pipe.closed and pipe.sent.endswith(b"\n") and pipe.sent.count(b"\n") == 1


def test_a_hello_reply_ending_in_crlf_is_read():
    pipe = RawPipe(b'{"ok":true,"service":{"version":2,"operations":["runExtensionJob"]}}\r\n')
    connection = sv.ServiceConnection.greet(pipe, sv.ServiceTransport(owner_token=OWNER)._hello(),
                                            ("runExtensionJob",))
    assert connection.agreement.version == 2 and not pipe.closed


# --------------------------------------------------------------------------------------------------- a job

def test_a_part_build_runs_once_under_the_grant_and_lands_clean(bridge):
    t = make(bridge)
    t.set_grant(GRANT)
    job = spur_job()
    result = t.run(job, ROUTE, wait_seconds=10)
    assert result.succeeded and result.done and not result.pending
    assert result.attributed and result.session_label == "s-0123456789ab" and result.client == "gear-generator"
    assert result.change_id == "c_" + result.job_id[2:] and len(bridge.dispatched) == 1
    landed = result.landed(request_key=job.request_key, job="part.build")
    assert landed.layer == LAYER_CLEAN and landed.result.document.title == "Part7"
    submit = sent_frames(bridge)[0]
    assert submit["requestKey"] == job.request_key and submit["grant"] == GRANT
    data = submit["input"]
    assert data["extension"] == "gear-generator" and data["entry"] == "part.build"
    assert data["effects"] == "edits-open-document" and data["newDocument"] == "part"
    assert data["writeContract"] == "agent-v1" and data["recoveryPolicy"] == "agent-managed"
    assert isinstance(data["job"], dict) and data["job"]["requestKey"] == job.request_key  # data, not code or text
    assert t.key_state(job.request_key) == "recorded"


def test_the_job_may_come_as_text_or_a_mapping(bridge):
    t = make(bridge)
    t.set_grant(GRANT)
    text = json.dumps({"schema": 1, "requestKey": "gj-text"})
    assert t.run(text, ROUTE).succeeded
    assert sent_frames(bridge)[0]["requestKey"] == "gj-text"
    r = t.submit({"schema": 1}, ROUTE, request_key="gj-explicit")
    assert r.request_key == "gj-explicit"


def test_a_key_beside_the_jobs_own_must_be_the_same(bridge):
    t = make(bridge)
    t.set_grant(GRANT)
    with pytest.raises(ValueError, match="not the job's requestKey"):
        t.submit(spur_job(), ROUTE, request_key="gj-other")
    assert not bridge.pipes


def test_no_grant_sends_nothing(bridge):
    t = make(bridge)
    with pytest.raises(sv.NoGrant, match="sw_grant_service"):
        t.submit(spur_job(), ROUTE)
    assert not bridge.pipes


def test_a_job_that_failed_lands_in_the_job_layer(bridge):
    bridge.outcome = lambda r: {"ok": False, "summary": "failed", "changeId": "c_" + r["id"][2:],
                                "error": {"code": "extension_failed", "message": "Cut refused."},
                                "extensionResult": job_result(r["key"], ok=False)}
    t = make(bridge)
    t.set_grant(GRANT)
    result = t.run(spur_job(), ROUTE)
    assert result.done and not result.succeeded and result.error_code == "extension_failed"
    landed = result.landed()
    assert landed.layer == LAYER_JOB and landed.result.stopped_at == "Cut"


def test_pending_is_not_success_and_a_wait_that_ends_names_the_job(bridge):
    bridge.polls_before_done = 10 ** 6
    bridge.state_after = "confirming"
    clock = iter(range(0, 10 ** 6, 5))
    t = make(bridge, clock=lambda: next(clock))
    t.set_grant(GRANT)
    with pytest.raises(StillPending, match="approval in SW-Agent's tray") as caught:
        t.run(spur_job(), ROUTE, wait_seconds=12)
    assert caught.value.job_id == bridge.dispatched[0] and caught.value.payload["state"] == "confirming"
    assert len(bridge.dispatched) == 1
    assert t.poll(caught.value.job_id).pending


# --------------------------------------------------------------------------------------------------- sent once

def test_a_key_is_never_sent_twice(bridge):
    t = make(bridge)
    t.set_grant(GRANT)
    job = spur_job()
    t.run(job, ROUTE)
    with pytest.raises(DuplicateSubmission):
        t.submit(job, ROUTE)
    assert len(sent_frames(bridge)) == 1 + bridge.polls_before_done


def test_a_lost_answer_is_recovered_by_the_identical_frame_after_a_reconnect(bridge):
    bridge.drop_after = 1                   # SW-Agent records the job; its receipt never arrives
    t = make(bridge)
    t.set_grant(GRANT)
    job = spur_job()
    with pytest.raises(AcknowledgementLost) as lost:
        t.submit(job, ROUTE)
    assert lost.value.request_key == job.request_key and t.key_state(job.request_key) == "lost"
    assert not t.connected
    with pytest.raises(DuplicateSubmission, match="recover"):
        t.submit(job, ROUTE)
    result = t.recover(job.request_key)
    assert result.succeeded and t.connections == 2 and len(bridge.dispatched) == 1
    first, again = (p.writes[1] for p in bridge.pipes)
    assert first == again                   # byte for byte
    with pytest.raises(TransportError, match="did not lose"):
        t.recover(job.request_key)


def test_a_frame_lost_before_it_was_taken_is_recorded_once_on_recovery(bridge):
    bridge.drop_before = 1
    t = make(bridge)
    t.set_grant(GRANT)
    job = spur_job()
    with pytest.raises(AcknowledgementLost):
        t.submit(job, ROUTE)
    assert not bridge.dispatched
    assert t.recover(job.request_key).succeeded and len(bridge.dispatched) == 1


def test_a_replay_is_answered_before_the_grant_is_checked(bridge):
    bridge.drop_after = 1
    t = make(bridge)
    t.set_grant(GRANT)
    job = spur_job()
    with pytest.raises(AcknowledgementLost):
        t.submit(job, ROUTE)
    bridge.grants.clear()                   # a bridge restart: every grant is gone
    assert t.recover(job.request_key).succeeded and len(bridge.dispatched) == 1


def test_a_key_held_for_other_input_is_a_conflict(bridge):
    t = make(bridge)
    t.set_grant(GRANT)
    t.start()
    bridge.ledger[(bridge.owner, "gj-taken")] = "j_0000000000000000000000000Z"
    bridge.jobs["j_0000000000000000000000000Z"] = {"input": {"other": True}}
    with pytest.raises(sv.RequestKeyConflict):
        t.submit({"schema": 1}, ROUTE, request_key="gj-taken")
    assert t.key_state("gj-taken") == "conflict"
    with pytest.raises(DuplicateSubmission):
        t.submit({"schema": 1}, ROUTE, request_key="gj-taken")


def test_a_refused_grant_frees_the_key_for_the_same_job_with_a_new_grant(bridge):
    bridge.grants[GRANT]["expired"] = True
    bridge.grants[GRANT2] = {"service": "gear-generator", "owner": None, "expired": False,
                             "ceiling": "modifies-models", "session": "s-0123456789ab"}
    t = make(bridge)
    t.set_grant(GRANT)
    job = spur_job()
    with pytest.raises(sv.GrantRefused, match="The grant expired.") as refused:
        t.submit(job, ROUTE)
    assert GRANT not in str(refused.value) and t.key_state(job.request_key) == "refused"
    t.set_grant(GRANT2)
    assert t.run(job, ROUTE).succeeded and len(bridge.dispatched) == 1


def test_an_unknown_grant_is_refused_by_name(bridge):
    t = make(bridge)
    t.set_grant(GRANT2)
    with pytest.raises(sv.GrantRefused, match="do not outlive the bridge"):
        t.submit(spur_job(), ROUTE)


def test_a_refusal_with_another_code_comes_back_as_the_result(bridge):
    bridge.reply_override = lambda m: frame({"type": "service.reply", "result": {
        "ok": False, "summary": "x",
        "error": {"code": "extension_disabled", "message": "Enable Developer extensions"}}})
    t = make(bridge)
    t.set_grant(GRANT)
    result = t.run(spur_job(), ROUTE)
    assert not result.ok and result.error_code == "extension_disabled" and result.job_id is None
    assert t.key_state(spur_job().request_key) == "refused"


def test_bridge_unavailable_on_submit_leaves_the_key_to_recover(bridge):
    replies = iter([{"ok": False, "error": {"code": "bridge_unavailable",
                                             "message": "The bridge could not access its service job records."}}])
    original = FakeBridge.dispatch
    bridge.dispatch = lambda pipe, m: next(replies, None) or original(bridge, pipe, m)
    t = make(bridge)
    t.set_grant(GRANT)
    job = spur_job()
    result = t.submit(job, ROUTE)
    assert result.error_code == "bridge_unavailable" and t.key_state(job.request_key) == "lost"
    assert t.recover(job.request_key).succeeded


def test_a_hello_refused_mid_submit_frees_the_key(bridge):
    bridge.hello_reply = {"ok": False, "reason": "no common service protocol version and CAD operation"}
    t = make(bridge)
    t.set_grant(GRANT)
    with pytest.raises(sv.ServiceRefused):
        t.submit(spur_job(), ROUTE)
    assert t.key_state(spur_job().request_key) == "refused"


# --------------------------------------------------------------------------------------------------- poll, cancel

def test_a_poll_whose_reply_was_lost_is_asked_again_once_on_a_new_connection(bridge):
    t = make(bridge)
    t.set_grant(GRANT)
    bridge.polls_before_done = 10
    receipt = t.submit(spur_job(), ROUTE)
    bridge.drop_after = 1
    assert t.poll(receipt.job_id).pending and t.connections == 2
    bridge.drop_after = 2
    with pytest.raises(sv.ConnectionLost):
        t.poll(receipt.job_id)


def test_cancel_and_poll_take_job_ids_only(bridge):
    t = make(bridge)
    t.set_grant(GRANT)
    receipt = t.submit(spur_job(), ROUTE)
    answer = t.cancel(receipt.job_id)
    assert answer.ok and bridge.cancelled == [receipt.job_id]
    for bad in ("c_" + receipt.job_id[2:], "j_123", "", None):
        with pytest.raises(ValueError):
            t.poll(bad)
        with pytest.raises(ValueError):
            t.cancel(bad)


def test_a_poll_for_someone_elses_job_is_not_found(bridge):
    t = make(bridge)
    t.start()
    result = t.poll("j_0" + "Z" * 25)
    assert not result.ok and result.error_code == "not_found"


@pytest.mark.parametrize("edit, match", [
    (lambda r: r.update(requestKey="gj-else"), "names request"),
    (lambda r: r.update(client="sim"), "names service 'sim'"),
    (lambda r: r.update(changeId="c_0" + "1" * 25), "not this job's"),
    (lambda r: r.update(operation="runSnippet"), "operation 'runSnippet'"),
    (lambda r: r.update(id="j_bad"), "not a job id"),
    (lambda r: r.pop("state"), "no state"),
    (lambda r: r.pop("sessionLabel"), "agent session None"),
    (lambda r: r.update(sessionLabel="someone"), "agent session 'someone'"),
])
def test_a_receipt_that_does_not_match_the_request_is_a_protocol_error(bridge, edit, match):
    bridge.receipt_edit = edit
    t = make(bridge)
    t.set_grant(GRANT)
    with pytest.raises(sv.ServiceProtocolError, match=match):
        t.submit(spur_job(), ROUTE)


def test_a_done_receipt_without_an_outcome_is_a_protocol_error(bridge):
    bridge.polls_before_done = 0
    bridge.receipt_edit = lambda r: r.pop("outcome")
    t = make(bridge)
    t.set_grant(GRANT)
    with pytest.raises(sv.ServiceProtocolError, match="done with no outcome"):
        t.submit(spur_job(), ROUTE)


# --------------------------------------------------------------------------------------------------- frames

def frame(message):
    payload = json.dumps(message).encode()
    return struct.pack("<I", len(payload)) + payload


@pytest.mark.parametrize("raw, error, match", [
    (struct.pack("<I", 0), sv.ServiceProtocolError, "empty frame"),
    (struct.pack("<I", 256 * 1024 + 1), sv.ServiceProtocolError, "over the 262144"),
    (struct.pack("<I", 3) + b"\xff\xfe\x00", sv.ServiceProtocolError, "not strict UTF-8 JSON"),
    (frame([1, 2]), sv.ServiceProtocolError, "not a JSON object"),
    (struct.pack("<I", 13) + b'{"a":1,"a":2}', sv.ServiceProtocolError, "not strict"),
    (frame({"type": "service.submit", "result": {}}), sv.ServiceProtocolError, "other than a service reply"),
    (frame({"type": "service.reply", "result": {}, "extra": 1}), sv.ServiceProtocolError, "other than"),
    (struct.pack("<I", 100) + b"{", sv.ServiceTimeout, "no answer"),
])
def test_a_bad_reply_frame_drops_the_connection(bridge, raw, error, match):
    bridge.reply_override = lambda m: raw
    t = make(bridge, retries=0)
    t.start()
    with pytest.raises(error, match=match):
        t.poll("j_0" + "A" * 25)
    assert not t.connected and bridge.pipes[0].closed


def test_the_frame_and_job_bounds_are_held_before_anything_is_sent(bridge):
    t = make(bridge)
    t.set_grant(GRANT)
    with pytest.raises(ValueError, match="over the 196608"):
        t.submit({"schema": 1, "pad": "x" * (192 * 1024)}, ROUTE, request_key="gj-big")
    route = sv.ExtensionRoute(entry="part.build", purpose="p" * 4000, summary=["s"],
                              params={"fileNames": ["n" * 30000] * 3, "preferences": ["swInputDimValOnCreate"]})
    with pytest.raises(ValueError, match="frame"):
        t.submit({"schema": 1, "pad": "x" * (190 * 1024)}, route, request_key="gj-big2")
    assert not bridge.pipes
    assert len(sv.encode_frame({"x": "y" * (256 * 1024 - 20)})) <= 256 * 1024 + 4


def test_the_grant_never_travels_in_the_input_and_never_shows(bridge):
    t = make(bridge)
    t.set_grant(GRANT)
    with pytest.raises(ValueError, match="grant's text"):
        t.submit({"schema": 1, "note": GRANT.upper()}, ROUTE, request_key="gj-leak")
    with pytest.raises(ValueError, match="grant's text"):
        t.submit({"schema": 1}, ROUTE, request_key="gj-" + GRANT)
    with pytest.raises(ValueError, match="owner token"):
        t.submit({"schema": 1, "note": OWNER}, ROUTE, request_key="gj-owner")
    assert not bridge.pipes
    t.submit(spur_job(), ROUTE)
    for text in (repr(t), repr(t._keys), str(t.__dict__.get("_connection"))):
        assert GRANT not in text and OWNER not in text
    with pytest.raises(ValueError):
        t.set_grant(GRANT.upper())          # minted lower-case; the bridge compares it exactly


# --------------------------------------------------------------------------------------------------- cut outcomes

def test_a_cut_outcome_is_read_whole_from_its_file(bridge, tmp_path):
    whole = {"ok": True, "summary": "Created and verified.", "result": job_result("gj-" + "1" * 32)}
    path = tmp_path / "j_whole.json"
    path.write_text(json.dumps(whole), encoding="utf-8-sig")
    bridge.outcome = lambda r: {"ok": True, "summary": "cut", "truncated": True, "fullResultPath": "C:\\r\\x.json"}
    t = make(bridge, path_mapper=lambda p: str(path))
    t.set_grant(GRANT)
    result = t.run(spur_job(), ROUTE)
    assert result.truncated and result.complete and result.succeeded
    assert result.whole_outcome() == whole and result.landed().layer == LAYER_CLEAN


def test_a_cut_value_file_is_the_jobs_value(bridge, tmp_path):
    path = tmp_path / "value.json"
    path.write_text(json.dumps(job_result("gj-" + "1" * 32)), encoding="utf-8")
    bridge.outcome = lambda r: {"ok": True, "summary": "cut", "truncated": True, "fullResultPath": "C:\\v.json"}
    t = make(bridge, path_mapper=lambda p: str(path))
    t.set_grant(GRANT)
    result = t.run(spur_job(), ROUTE)
    assert result.job_value()["document"]["title"] == "Part7"
    with pytest.raises(TruncatedResult, match="value"):
        result.whole_outcome()
    assert result.landed().result.document.title == "Part7"


def test_a_cut_outcome_whose_file_cannot_be_read_is_never_the_result(bridge, tmp_path):
    bridge.outcome = lambda r: {"ok": True, "summary": "cut", "truncated": True, "fullResultPath": "C:\\gone.json"}
    t = make(bridge, path_mapper=lambda p: str(tmp_path / "gone.json"))
    t.set_grant(GRANT)
    with pytest.raises(TruncatedResult, match="could not be read"):
        t.run(spur_job(), ROUTE)
    bridge2 = FakeBridge()
    bridge2.outcome = lambda r: {"ok": True, "summary": "cut", "truncated": True}
    t2 = make(bridge2)
    t2.set_grant(GRANT)
    with pytest.raises(TruncatedResult, match="no whole copy"):
        t2.run(spur_job(), ROUTE)


C_ART = "artifact:" + "a" * 32


def post_act_failure(record, **fields):
    """A write that failed after its act, as FinishScopedAct reports it (WriteAdmission.Agent.cs): actDispatched,
    requestedWriteCompleted, the change outcome "partial" and what SW-Agent kept for cleanup."""
    outcome = {"ok": False, "summary": "verify_incomplete: The created part could not be verified.",
               "error": {"code": "verify_incomplete", "message": "The created part could not be verified."},
               "changeId": "c_" + record["id"][2:], "actDispatched": True, "requestedWriteCompleted": False,
               "stage": "verifying", "outcome": "partial", "recoveryGuarantee": "retain-artifacts",
               "retainedArtifacts": [{"artifactRef": C_ART, "detail": "document:" + "b" * 32 + " Part7"}],
               "artifacts": [{"artifactRef": C_ART, "changeId": "c_" + record["id"][2:],
                              "document": {"documentRef": "document:" + "b" * 32, "title": "Part7", "path": ""}}],
               "document": {"documentRef": "document:" + "b" * 32, "title": "Part7", "path": ""}}
    outcome.update(fields)
    return outcome


def test_a_cut_outcome_that_cannot_be_read_still_hands_back_the_receipt(bridge, tmp_path):
    """Review bug 3: the cut receipt keeps SW-Agent's receipt fields, so the exception carries them."""
    bridge.outcome = lambda r: post_act_failure(r, truncated=True, fullResultPath="C:\\pruned\\j.json")
    t = make(bridge, path_mapper=lambda p: str(tmp_path / "pruned.json"))
    t.set_grant(GRANT)
    job = spur_job()
    with pytest.raises(sv.OutcomeUnread, match="could not be read") as caught:
        t.run(job, ROUTE)
    cut = caught.value
    assert isinstance(cut, TruncatedResult)
    job_id = bridge.dispatched[0]
    assert cut.job_id == job_id and cut.change_id == "c_" + job_id[2:] and cut.request_key == job.request_key
    assert cut.payload["outcome"]["truncated"] is True and cut.result.error_code == "verify_incomplete"
    assert cut.result.act_dispatched is True and cut.result.change_outcome == "partial"
    assert [a["artifactRef"] for a in cut.result.retained_artifacts] == [C_ART]
    assert cut.result.document_ref == "document:" + "b" * 32 and not cut.result.complete
    assert t.key_state(job.request_key) == "recorded"
    for text in (str(cut), repr(cut.result), json.dumps(cut.payload)):
        assert GRANT not in text and OWNER not in text
    with pytest.raises(sv.OutcomeUnread) as again:        # every re-poll says the same, with the same receipt
        t.poll(job_id)
    assert again.value.change_id == cut.change_id and len(bridge.dispatched) == 1


def test_a_failure_after_the_act_is_read_as_one(bridge):
    """Review bug 2, the transport's side: actDispatched, the change outcome and the kept artifacts are typed."""
    bridge.outcome = post_act_failure
    t = make(bridge)
    t.set_grant(GRANT)
    result = t.run(spur_job(), ROUTE)
    assert result.done and not result.succeeded and result.error_code == "verify_incomplete"
    assert result.act_dispatched is True and result.requested_write_completed is False
    assert result.change_outcome == "partial" and result.stage == "verifying"
    assert result.recovery_guarantee == "retain-artifacts" and not result.retry_needs_new_key
    assert [a["artifactRef"] for a in result.artifacts] == [C_ART]


@pytest.mark.parametrize("code, dispatched, retry", [
    ("user_busy", False, True), ("write_busy", None, True), ("sw_busy", False, True),
    ("sw_busy", True, False), ("preflight_failed", False, False),
])
def test_a_busy_answer_after_admission_needs_a_new_key(bridge, code, dispatched, retry):
    def outcome(record):
        body = {"ok": False, "summary": code, "error": {"code": code, "message": "busy"}, "outcome": "failed"}
        if dispatched is not None:
            body["actDispatched"] = dispatched
        return body
    bridge.outcome = outcome
    t = make(bridge)
    t.set_grant(GRANT)
    job = spur_job()
    result = t.run(job, ROUTE)
    assert result.retry_needs_new_key is retry
    with pytest.raises(DuplicateSubmission):            # the same key would only replay the answer
        t.submit(job, ROUTE)


def test_a_clean_receipt_reads_its_document_and_artifacts(bridge):
    bridge.outcome = lambda r: dict(bridge.clean(r), actDispatched=True, outcome="success", stage="verified",
                                    document={"documentRef": "document:" + "c" * 32, "title": "Part7"},
                                    artifacts=[{"artifactRef": C_ART, "changeId": "c_" + r["id"][2:]}])
    t = make(bridge)
    t.set_grant(GRANT)
    result = t.run(spur_job(), ROUTE)
    assert result.succeeded and result.act_dispatched and result.change_outcome == "success"
    assert result.document_ref == "document:" + "c" * 32 and result.retained_artifacts == ()
    assert result.diagnostic is None and not result.retry_needs_new_key


def test_a_recovery_that_cannot_reconnect_leaves_the_key_lost(bridge):
    """Review bug 4: the first sending may have been recorded, so the key is not freed for submit()."""
    bridge.drop_after = 1
    t = make(bridge)
    t.set_grant(GRANT)
    job = spur_job()
    with pytest.raises(AcknowledgementLost):
        t.submit(job, ROUTE)
    bridge.unavailable = 10
    with pytest.raises(sv.ServiceUnavailable):
        t.recover(job.request_key)
    assert t.key_state(job.request_key) == "lost"
    with pytest.raises(DuplicateSubmission, match="recover"):
        t.submit(job, ROUTE)
    bridge.unavailable = 0
    assert t.recover(job.request_key).succeeded and len(bridge.dispatched) == 1


def test_a_recovery_whose_hello_is_refused_leaves_the_key_lost(bridge):
    bridge.drop_after = 1
    t = make(bridge)
    t.set_grant(GRANT)
    job = spur_job()
    with pytest.raises(AcknowledgementLost):
        t.submit(job, ROUTE)
    bridge.hello_reply = {"ok": False, "reason": "busy restarting"}
    with pytest.raises(sv.ServiceRefused):
        t.recover(job.request_key)
    assert t.key_state(job.request_key) == "lost"


def test_a_poll_for_another_processes_extension_job_needs_the_session_too(bridge):
    t = make(bridge)
    t.set_grant(GRANT)
    receipt = t.submit(spur_job(), ROUTE)
    bridge.receipt_edit = lambda r: r.pop("sessionLabel")
    with pytest.raises(sv.ServiceProtocolError, match="agent session"):
        make(bridge).poll(receipt.job_id)


# --------------------------------------------------------------------------------------------------- other operations

def test_a_cleanup_goes_once_under_the_grant_and_is_held_to_its_operation(bridge):
    t = make(bridge, operations=("runExtensionJob", "cleanupChange", "describeDocument"))
    t.set_grant(GRANT)
    data = {"changeId": "c_0" + "1" * 25, "artifactRefs": [C_ART]}
    result = t.run_operation("cleanupChange", data, request_key="gc-1", wait_seconds=10)
    assert result.succeeded and result.change_id == "c_" + result.job_id[2:]
    frame_sent = sent_frames(bridge)[0]
    assert frame_sent["operation"] == "cleanupChange" and frame_sent["input"] == data
    assert frame_sent["grant"] == GRANT and frame_sent["requestKey"] == "gc-1"
    assert t.key_state("gc-1") == "recorded" and t.poll(result.job_id).succeeded
    with pytest.raises(DuplicateSubmission):
        t.submit_operation("cleanupChange", data, request_key="gc-1")
    described = t.submit_operation("describeDocument", {"target": "doc:Part7"}, request_key="gd-1")
    assert described.ok and described.change_id is None


def test_an_operation_is_checked_before_it_is_sent(bridge):
    t = make(bridge, operations=("runExtensionJob", "cleanupChange"))
    with pytest.raises(sv.NoGrant):
        t.submit_operation("cleanupChange", {"changeId": "c_x"})
    t.set_grant(GRANT)
    for operation, data, match in [
            ("runExtensionJob", {}, "submit\\(job, route\\)"), ("runEverything", {}, "not one of"),
            ("describeDocument", {"target": "doc:P"}, "not asked for"), ("cleanupChange", [], "JSON object"),
            ("cleanupChange", {"requestKey": "k"}, "on the submit frame"),
            ("cleanupChange", {"note": GRANT}, "grant's text"), ("cleanupChange", {"note": OWNER}, "owner token")]:
        with pytest.raises(ValueError, match=match):
            t.submit_operation(operation, data)
    with pytest.raises(ValueError, match="request key"):
        t.submit_operation("cleanupChange", {}, request_key="a b")
    assert not bridge.pipes


# --------------------------------------------------------------------------------------------------- the route

@pytest.mark.parametrize("changes, match", [
    (dict(summary=[]), "1 to 12"),
    (dict(summary=["x"] * 13), "1 to 12"),
    (dict(summary="one line"), "list of lines"),
    (dict(summary=["a\nb"]), "one line"),
    (dict(summary=["a\u200bb"]), "one line"),
    (dict(summary=["x" * 241]), "240"),
    (dict(summary=[" "]), "nonblank"),
    (dict(purpose=""), "purpose"),
    (dict(extension="Gear"), "extension id"),
    (dict(extension="con"), "extension id"),
    (dict(extension="a" * 41), "extension id"),
    (dict(entry="part build"), "entry name"),
    (dict(effects="writes"), "effects"),
    (dict(new_document="drawing"), "part or assembly"),
    (dict(effects="read-only", new_document=None, write_contract=None, recovery_policy=None), "explicit target"),
    (dict(effects="read-only", new_document=None, targets=["doc:Part1"]), "no writeContract"),
    (dict(write_contract=None), "agent-v1"),
    (dict(recovery_policy="none"), "recoveryPolicy"),
    (dict(new_document="part", targets=["doc:P"]), "no targets"),
    (dict(effects="writes-new-files"), "newDocument is only"),
    (dict(targets=["a\tb"], new_document=None), "control"),
    (dict(params={"gearTeeth": 25}), "belongs in the job"),
    (dict(params={"preferences": "swInputDimValOnCreate"}), "list of preference"),
    (dict(params={"overwrite": {"x": 1}}), "string, number"),
    (dict(params={"transformTolerance": float("nan")}), "finite"),
    (dict(timeout_minutes=0), "1 to 120"),
    (dict(timeout_minutes=True), "1 to 120"),
    (dict(expected_state="s" * 257), "256"),
])
def test_a_route_sw_agent_would_refuse_is_refused_here_first(changes, match):
    fields = dict(entry="part.build", purpose="Build.", summary=["Gear P."],
                  params={"preferences": ["swInputDimValOnCreate"]})
    fields.update(changes)
    with pytest.raises(ValueError, match=match):
        sv.ExtensionRoute(**fields).input({"schema": 1})


def test_a_read_and_a_live_edit_route_carry_their_scope():
    read = sv.ExtensionRoute(entry="part.read", purpose="Read gear P.", summary=["Read P."], effects="read-only",
                             new_document=None, write_contract=None, recovery_policy=None,
                             targets=["doc:Part7"], timeout_minutes=2).input({"schema": 1})
    assert read["targets"] == ["doc:Part7"] and "writeContract" not in read and read["timeoutMinutes"] == 2
    edit = sv.ExtensionRoute(entry="assembly.edit", purpose="Mesh P and W.", summary=["Gear mate P:W."],
                             new_document=None, targets=["doc:Gearbox"],
                             params={"preserveExisting": True, "mayChange": ["P-1", "W-1"]},
                             expected_state="tok").input({"schema": 1})
    assert edit["params"] == {"preserveExisting": True, "mayChange": ["P-1", "W-1"]}
    assert edit["expectedState"] == "tok" and set(edit) <= PREPARE_FIELDS


def test_the_part_build_route_grants_the_dimension_toggle_the_entry_needs():
    data = sv.ExtensionRoute.part_build().input({"schema": 1})
    assert data["entry"] == "part.build" and data["extension"] == "gear-generator"
    assert data["newDocument"] == "part" and data["effects"] == "edits-open-document" and "targets" not in data
    assert data["writeContract"] == "agent-v1" and data["recoveryPolicy"] == "agent-managed"
    assert data["params"] == {"preferences": ["swInputDimValOnCreate"]}
    assert 1 <= len(data["summary"]) <= 12 and data["purpose"]
    custom = sv.ExtensionRoute.part_build(purpose="Build P.", summary=["P."], timeout_minutes=5,
                                          recovery_policy="verified-only").input({"schema": 1})
    assert custom["timeoutMinutes"] == 5 and custom["recoveryPolicy"] == "verified-only"
    assert custom["params"]["preferences"] == ["swInputDimValOnCreate"]


def test_the_part_read_route_is_a_read_of_one_target():
    data = sv.ExtensionRoute.part_read("doc:Part9", timeout_minutes=2).input({"schema": 1})
    assert data["entry"] == "part.read" and data["effects"] == "read-only" and data["targets"] == ["doc:Part9"]
    assert not {"newDocument", "writeContract", "recoveryPolicy", "params"} & set(data)


@pytest.mark.parametrize("changes, match", [
    (dict(params={}), "part_build"),
    (dict(params={"preferences": []}), "part_build"),
    (dict(params={"preferences": ["swInputDimValOnCreate", "swInputDimValOnCreate"]}), "once"),
    (dict(params={"preferences": ["swStepAP"]}), "names only swInputDimValOnCreate"),
    (dict(entry="part.read", effects="read-only", new_document=None, write_contract=None, recovery_policy=None,
          targets=["doc:P"], params={"preferences": ["swInputDimValOnCreate"]}), "read-only job changes no"),
])
def test_a_route_with_the_wrong_preferences_is_refused(changes, match):
    fields = dict(entry="part.build", purpose="Build.", summary=["Gear P."])
    fields.update(changes)
    with pytest.raises(ValueError, match=match):
        sv.ExtensionRoute(**fields).input({"schema": 1})


def test_another_extensions_part_build_is_not_held_to_the_gear_librarys_needs():
    data = sv.ExtensionRoute(extension="echo", entry="part.build", purpose="Echo.", summary=["E."]).input({})
    assert "params" not in data


def test_the_part_build_preferences_are_the_manifests():
    manifest = json.loads((ROOT / "csharp" / "GearGenerator.Worker" / "extension.json").read_text(encoding="utf-8-sig"))
    entries = {e["name"]: e for e in manifest["worker"]["entries"]}
    assert manifest["id"] == sv.DEFAULT_EXTENSION == manifest["frontend"]["service"] == sv.DEFAULT_SERVICE
    assert tuple(entries[sv.PART_BUILD_ENTRY]["preferences"]) == sv.PART_BUILD_PREFERENCES
    assert entries[sv.PART_BUILD_ENTRY]["newDocument"] == ["part"]
    assert entries[sv.PART_BUILD_ENTRY]["effects"] == ["edits-open-document"]
    assert entries[sv.PART_READ_ENTRY]["effects"] == ["read-only"] and "preferences" not in entries[sv.PART_READ_ENTRY]


def test_bad_construction_is_refused():
    for kwargs, match in [(dict(service_name="gear generator"), "service name"),
                          (dict(owner_token="xyz"), "owner token"), (dict(launch_token="1" * 63), "launch token"),
                          (dict(operations=()), "operations"), (dict(operations=("runExtensionJob", "runEverything")),
                                                                "operations"),
                          (dict(pipe_name="p", instance="i"), "not both")]:
        with pytest.raises(ValueError, match=match):
            sv.ServiceTransport(**kwargs)


# --------------------------------------------------------------------------------------------------- the pipe

def test_the_agent_pipe_name_is_sw_agents():
    assert sv.agent_pipe_name("S-1-5-21-1-2-3-1001") == "\\\\.\\pipe\\SwAgent-S-1-5-21-1-2-3-1001"
    assert sv.agent_pipe_name("S-1-5-21-1-2-3-1001", "e3x2abc") == "\\\\.\\pipe\\SwAgent-S-1-5-21-1-2-3-1001-e3x2abc"
    for sid, instance in [("S-1-5", "-x"), ("S-1-5", "Upper"), ("S-1-5", "a" * 33), ("bob", None)]:
        with pytest.raises(ValueError):
            sv.agent_pipe_name(sid, instance)


@pytest.mark.skipif(os.name == "nt", reason="the refusal is for hosts without Windows named pipes")
def test_off_windows_the_pipe_refuses_with_a_sentence():
    with pytest.raises(sv.ServiceUnavailable, match="Windows Python"):
        sv.WindowsPipe.open("\\\\.\\pipe\\x", 1)
    t = sv.ServiceTransport(owner_token=OWNER, sleep=lambda s: None)
    with pytest.raises(sv.ServiceUnavailable, match="not in WSL"):
        t.start()


def test_the_owner_token_is_kept_in_a_file_of_its_own(tmp_path):
    path = tmp_path / "owner.token"
    first = sv.load_owner_token(str(path))
    assert re.fullmatch(r"[0-9a-f]{64}", first) and sv.load_owner_token(str(path)) == first
    if os.name != "nt":
        assert path.stat().st_mode & 0o077 == 0
    path.write_text("not a token")
    with pytest.raises(ValueError, match="64 hexadecimal"):
        sv.load_owner_token(str(path))


def test_one_owner_token_keeps_the_ledger_across_transports(bridge):
    """A second transport with the same owner token polls the first one's job; a fresh token would not find it."""
    t = make(bridge)
    t.set_grant(GRANT)
    receipt = t.submit(spur_job(), ROUTE)
    again = make(bridge)
    assert again.poll(receipt.job_id).ok
    stranger = make(bridge, owner_token="1" * 64)
    assert stranger.poll(receipt.job_id).error_code == "not_found"


# --------------------------------------------------------------------------------------------------- the package

def test_the_service_is_reachable_from_transport_and_imports_no_com():
    from gear_generator.jobs import transport
    assert transport.ServiceTransport is sv.ServiceTransport and transport.ExtensionRoute is sv.ExtensionRoute
    with pytest.raises(AttributeError):
        transport.NoSuchThing
    code = ("import sys; sys.path.insert(0, %r); import gear_generator.jobs.service; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('pythoncom', 'win32com', 'pywintypes') "
            "or m in ('gear_generator.swcom', 'gear_generator.swbuild')))" % str(ROOT / "src"))
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"


def test_the_shim_transport_is_unchanged_beside_it():
    assert ShimTransport.run.__qualname__ == "ShimTransport.run" and hasattr(ShimTransport, "recover")


# --------------------------------------------------------------------------------------------------- SW-Agent's text

needs_checkout = pytest.mark.skipif(not (SWAGENT / "src" / "SwAgent.Core" / "Ipc" / "ServiceProtocol.cs").is_file(),
                                    reason="the SW-Agent checkout is not here")


def _cs(relative):
    return (SWAGENT / relative).read_text(encoding="utf-8-sig")


@needs_checkout
def test_the_limits_are_sw_agents_own():
    protocol = _cs("src/SwAgent.Core/Ipc/ServiceProtocol.cs")
    assert "public const int MaxFrameBytes = 256 * 1024;" in protocol
    assert "public const int DelegatedVersion = 2;" in protocol
    assert 'public const string RunExtensionJob = "runExtensionJob";' in protocol
    hello = _cs("src/SwAgent.Core/Ipc/HelloLine.cs")
    assert "public const int ProtocolVersion = 2;" in hello and "public const int MaxLineBytes = 4096;" in hello
    jobs = _cs("src/SwAgent.Bridge/Mcp/ExtensionJobs.cs")
    assert "public const int MaxJobBytes = 192 * 1024;" in jobs
    assert "GetArrayLength() > 12" in jobs and '"summary line", 240' in jobs and '"entry", 150' in jobs
    keys = re.search(r'parameters\.Any\(item => item\.Key is not \((.*?)\)\)\)', jobs, re.S).group(1)
    assert set(re.findall(r'"(\w+)"', keys)) == sv.GATE_PARAMS
    fields = re.search(r'fields\.Keys\.Any\(key => key is not \((.*?)\)\)\)', jobs, re.S).group(1)
    assert set(re.findall(r'"(\w+)"', fields)) == PREPARE_FIELDS
    timeout = _cs("src/SwAgent.Bridge/Mcp/AgentPipeServer.cs")
    assert "HelloTimeout = TimeSpan.FromSeconds(10)" in timeout


@needs_checkout
def test_the_grant_refusals_and_the_conflict_are_sw_agents_sentences():
    text = _cs("src/SwAgent.Bridge/Mcp/ServiceGrants.cs") + _cs("src/SwAgent.Bridge/Mcp/ServicePipeSession.cs")
    for prefix in sv.GRANT_REFUSALS:
        assert prefix in text, prefix
    assert sv.KEY_CONFLICT in text
    assert "Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32))" in text


@needs_checkout
def test_the_submit_frame_and_receipt_fields_are_sw_agents():
    protocol = _cs("src/SwAgent.Core/Ipc/ServiceProtocol.cs")
    record = re.search(r"record ServiceSubmitMessage\((.*?)\) : IpcMessage", protocol, re.S).group(1)
    names = {n[0].lower() + n[1:] for n in re.findall(r"\b(\w+)\s*=\s*null|\b(?:string|JsonElement)\??\s+(\w+)",
                                                       record) for n in n if n}
    assert names | {"type"} == SUBMIT_MEMBERS
    messages = _cs("src/SwAgent.Core/Ipc/Messages.cs")
    for kind in ("service.submit", "service.poll", "service.cancel", "service.reply"):
        assert f'"{kind}")]' in messages
    session = _cs("src/SwAgent.Bridge/Mcp/ServicePipeSession.cs")
    for name in ("id", "state", "changeId", "operation", "requestKey", "client", "outcome", "sessionLabel",
                 "sessionClient"):
        assert f'"{name}"' in session
    ledger = _cs("src/SwAgent.Bridge/Jobs/ClientJobLedger.cs")
    assert 'var changeId = isWrite ? "c_" + id.Value[2..] : null;' in ledger


@needs_checkout
def test_the_echo_fixture_is_a_route_this_transport_accepts():
    """Echo's manifest entries, as SW-Agent's X2 driver submits them, pass this route's checks unchanged."""
    manifest = json.loads(_cs("tests/fixtures/extensions/echo/extension.json"))
    entries = {e["name"]: e for e in manifest["worker"]["entries"]}
    coords = entries["coords"]
    route = sv.ExtensionRoute(extension=manifest["id"], entry="coords", effects=coords["effects"][0],
                              new_document=coords["newDocument"][0], purpose="Exercise the coords entry.",
                              summary=["Run the installed fixture's reviewable job."])
    data = route.input({"feature": "X2 Coordinate Fixture"})
    assert data["extension"] == "echo" and data["newDocument"] == "part" and data["writeContract"] == "agent-v1"
    revision = sv.ExtensionRoute(extension="echo", entry="revision", effects="read-only", new_document=None,
                                 write_contract=None, recovery_policy=None, targets=["doc:Part1"],
                                 purpose="Exercise the revision entry.", summary=["Read revision."])
    assert revision.input({})["effects"] == "read-only"
    for entry in entries.values():
        assert sv.ENTRY_NAME.fullmatch(entry["name"]) and set(entry["effects"]) <= set(sv.EFFECTS)
        assert set(entry.get("newDocument") or ()) <= set(sv.EXTENSION_NEW_DOCUMENTS)
    driver = _cs("tools/e3-extension-jobs.py")
    assert 'role="app", protocol=2' in _cs("tools/e3-live-service-proof.py") and "runExtensionJob" in driver


@needs_checkout
def test_the_route_and_receipt_rules_are_sw_agents():
    request = _cs("src/SwAgent.Core/Ipc/AgentWriteRequest.cs")
    assert f'InputDimensionToggle = "{sv.AGENT_WRITE_PREFERENCES[0]}";' in request
    act = _cs("src/SwAgent.Host/Jobs/AgentWriteAct.cs")
    assert "was not declared in params.preferences." in act
    assert "entry.Preferences?.Contains(name, StringComparer.Ordinal) != true" in _cs(
        "src/SwAgent.Bridge/Mcp/ExtensionJobs.cs")
    assert 'return "s-" + SessionDigest(sessionId)[..12];' in _cs("src/SwAgent.Bridge/Mcp/AgentSession.cs")
    session = _cs("src/SwAgent.Bridge/Mcp/ServicePipeSession.cs")
    assert '.WithField("sessionLabel", JsonValue.Create(AgentSession.SessionRef(owner))!)' in session
    assert '(ErrorCode.InvalidArgument, "This operation requires a service grant.");' in session
    admission = _cs("src/SwAgent.Bridge/Jobs/WriteAdmission.Agent.cs")
    for field in ('body["actDispatched"] = crossedAct;', 'body["retainedArtifacts"] = new JsonArray',
                  '"partial"', 'body["requestedWriteCompleted"] = false;'):
        assert field in admission, field
    cut = _cs("src/SwAgent.Bridge/Tools/ResultCut.cs")
    for field in ("actDispatched", "retainedArtifacts", "artifacts", "document", "changeId", "diagnostic"):
        assert f'"{field}"' in cut, field


# --------------------------------------------------------------------------------------------------- the live receipt

# The coordinator's saved M1 run on SolidWorks 2026 (private: a user's temp folder, never copied into the repository).
# Replayed offline through the real transport: its receipts as SW-Agent framed them, its whole result as the file.
M1_RECEIPT = Path(os.environ.get("GEAR_M1_LIVE_RECEIPT", "/mnt/c/Users/M0obo/AppData/Local/Temp/"
                                 "gear-m1-library-gearm1dev26-spur_involute-20261201-142347"))
needs_receipt = pytest.mark.skipif(not (M1_RECEIPT / "receipt.json").is_file(),
                                   reason="the saved live M1 receipt is not on this machine")


def _saved(name):
    return json.loads((M1_RECEIPT / name).read_text(encoding="utf-8-sig"))


def _replaying(bridge, receipt):
    bridge.reply_override = lambda message: frame({"type": "service.reply", "result": receipt})


@needs_receipt
def test_the_live_part_build_receipt_lands_clean_through_the_transport(bridge):
    receipt, job = _saved("receipt.json"), _saved("job.json")
    _replaying(bridge, receipt)
    opened = []
    t = make(bridge, path_mapper=lambda p: opened.append(p) or str(M1_RECEIPT / "full.json"))
    t.set_grant(GRANT)
    result = t.run(job, ROUTE, wait_seconds=10)
    assert opened == [receipt["outcome"]["fullResultPath"]] and result.truncated and result.complete
    assert result.succeeded and result.job_id == receipt["id"] and result.change_id == receipt["changeId"]
    assert result.attributed and result.session_label == receipt["sessionLabel"]
    assert result.act_dispatched is True and result.change_outcome == "success" and result.stage == "verified"
    assert result.document_ref and result.document_ref.startswith("document:") and result.retained_artifacts == ()
    assert [a["changeId"] for a in result.artifacts] == [receipt["changeId"]] and not result.retry_needs_new_key
    landed = result.landed(request_key=job["requestKey"], job="part.build")
    assert landed.layer == LAYER_CLEAN and landed.change_id == receipt["changeId"]
    assert landed.result.document.title == "Part9" and landed.result.rebuilt and not landed.result.failures
    assert landed.result.features[0] == "Gear Axis" and len(landed.result.features) == 8
    assert t.key_state(job["requestKey"]) == "recorded"
    submitted = sent_frames(bridge)[0]
    assert submitted["input"]["params"] == {"preferences": ["swInputDimValOnCreate"]}
    assert submitted["input"]["job"] == job and submitted["requestKey"] == job["requestKey"]


@needs_receipt
def test_the_live_receipt_with_its_file_gone_still_names_the_change_and_its_part(bridge, tmp_path):
    receipt, job = _saved("receipt.json"), _saved("job.json")
    _replaying(bridge, receipt)
    t = make(bridge, path_mapper=lambda p: str(tmp_path / "pruned.json"))
    t.set_grant(GRANT)
    with pytest.raises(sv.OutcomeUnread) as caught:
        t.run(job, ROUTE)
    cut = caught.value
    assert cut.job_id == receipt["id"] and cut.change_id == receipt["changeId"]
    assert cut.request_key == job["requestKey"] and cut.result.act_dispatched is True
    assert cut.result.document_ref == receipt["outcome"]["document"]["documentRef"]
    assert [a["artifactRef"] for a in cut.result.artifacts] == [a["artifactRef"] for a in
                                                                receipt["outcome"]["artifacts"]]
    assert GRANT not in str(cut) and OWNER not in json.dumps(cut.payload)


@needs_receipt
def test_the_live_part_read_receipt_lands_its_value(bridge):
    receipt, whole = _saved("initial-receipt.json"), _saved("initial-full.json")
    _replaying(bridge, receipt)
    t = make(bridge, path_mapper=lambda p: str(M1_RECEIPT / "initial-full.json"))
    t.set_grant(GRANT)
    job = {"schema": 1, "job": "part.read", "requestKey": receipt["requestKey"]}
    result = t.run(job, sv.ExtensionRoute.part_read("doc:Part9"))
    assert result.succeeded and result.change_id is None and result.whole_outcome() == whole
    landed = result.landed(request_key=receipt["requestKey"], job="part.read")
    assert landed.layer == LAYER_CLEAN and landed.result.document.title == "Part9"
    assert landed.result.read["equations"][0][0] == '"No. of Teeth"= 25'
    assert sent_frames(bridge)[0]["input"]["effects"] == "read-only"


@needs_receipt
def test_the_live_preflight_refusal_reads_as_not_run(bridge):
    """A live edit SW-Agent refused at preflight (a sw_run_snippet answer, the change report a service outcome is)."""
    refused = _saved("edit-receipt.json")
    bridge.outcome = lambda record: refused
    t = make(bridge)
    t.set_grant(GRANT)
    result = t.run(spur_job(), ROUTE)
    assert result.done and not result.succeeded and result.error_code == "preflight_failed"
    assert result.act_dispatched is False and result.change_outcome == "failed" and result.retained_artifacts == ()
    assert result.recovery_guarantee == "no-act" and result.diagnostic["kind"] == "request"
    assert not result.retry_needs_new_key
    landed = result.landed()
    assert landed.layer == "sw-agent" and "preflight_failed" in landed.sentence()
