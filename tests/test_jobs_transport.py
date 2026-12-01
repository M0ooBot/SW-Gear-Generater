"""The shim transport (PLAN-MCP §2.6) and the M0 dimension probe, against a scripted fake shim.

The fake is a small MCP server over stdio, written to the test's folder and run with this Python: it answers
``initialize`` and ``tools/list``, answers each ``tools/call`` from a script of payloads, and logs every line it
reads, so a test can count what the transport sent. No SolidWorks, no SW-Agent, no COM.
"""

import importlib.util
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from gear_generator.jobs import transport as tr
from gear_generator.jobs.transport import (
    AcknowledgementLost, DialogHeld, DuplicateSubmission, NotAdmitted, ShimProtocolError, ShimTransport,
    ShimUnavailable, SnippetRoute, StillPending, ToolResult, TransportError, TruncatedResult, admit_part_creation,
)

ROOT = Path(__file__).resolve().parents[1]


def call_id(prefix, n):
    """A call (j_) or change (c_) id as SW-Agent makes them: the prefix and a 26-character ULID."""
    return f"{prefix}_01{n:024d}"


J1, J7, J8, J9 = (call_id("j", n) for n in (1, 7, 8, 9))
C01, C02, CA, CB = (call_id("c", n) for n in (1, 2, 10, 11))
ART_1, ART_2, ART_A, ART_B = (f"artifact:{n:032x}" for n in (1, 2, 10, 11))

FAKE_SHIM = r'''
import json, sys
scenario = json.load(open(sys.argv[1], encoding="utf-8"))
log = open(sys.argv[2], "a", encoding="utf-8")
answers = {k: list(v) for k, v in scenario.get("answers", {}).items()}
actions = {k: list(v) for k, v in scenario.get("actions", {}).items()}
preamble = {k: list(v) for k, v in scenario.get("preamble", {}).items()}
tools = scenario.get("tools", ["sw_status", "sw_run_snippet", "sw_change", "sw_cancel", "sw_cleanup_change"])
out = sys.stdout.buffer

def send(message):
    out.write((json.dumps(message) + "\n").encode("utf-8"))
    out.flush()

def take(table, key, repeat):
    queue = table.get(key)
    if not queue:
        return None
    return queue[0] if repeat and len(queue) == 1 else queue.pop(0)

sys.stderr.write("fake shim: started\n")
sys.stderr.flush()
for raw in sys.stdin.buffer:
    message = json.loads(raw)
    log.write(json.dumps(message) + "\n")
    log.flush()
    if "method" not in message or "id" not in message:
        continue
    method, number = message["method"], message["id"]
    if method == "initialize":
        version = scenario.get("protocolVersion", message["params"]["protocolVersion"])
        send({"jsonrpc": "2.0", "id": number, "result": {"protocolVersion": version, "capabilities": {"tools": {}},
                                                         "serverInfo": {"name": "fake-shim", "version": "0"}}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": number,
              "result": {"tools": [{"name": n, "inputSchema": {"type": "object"}} for n in tools]}})
    elif method == "tools/call":
        name, arguments = message["params"]["name"], message["params"]["arguments"]
        key = name + (":" + arguments.get("effects", "") if name == "sw_run_snippet" else "")
        for extra in (take(preamble, key, False) or []):
            send(extra)
        action = take(actions, key, False) or take(actions, name, False)
        if action == "silent":
            continue
        if action == "exit":
            sys.exit(3)
        if action == "garbage":
            out.write(b"this is not json\n")
            out.flush()
            continue
        if action == "rpc-error":
            send({"jsonrpc": "2.0", "id": number, "error": {"code": -32602, "message": "invalid params"}})
            continue
        payload = take(answers, key, True) if key in answers else take(answers, name, True)
        if payload is None:
            payload = {"ok": False, "summary": "unscripted", "error": {"code": "internal", "message": "unscripted " + key}}
        send({"jsonrpc": "2.0", "id": number,
              "result": {"content": [{"type": "text", "text": json.dumps(payload)}], "isError": not payload["ok"]}})
    else:
        send({"jsonrpc": "2.0", "id": number, "error": {"code": -32601, "message": "unknown " + method}})
'''

STATUS = {
    "ok": True, "summary": "ready", "state": "ready", "connection": "attached",
    "solidWorks": {"pid": 4242, "revision": "34.0.0"},
    "health": {"state": "ok", "attached": True},
    "writeCapabilities": {
        "solidWorksRevision": "34.0.0", "workerGeneration": "g-1", "requestKey": True,
        "isolatedPartCreation": {
            "state": "conditional", "acceptedContracts": ["agent-v1"], "agentV1RecoveryPolicies": ["agent-managed"],
            "preferences": ["swInputDimValOnCreate"], "batch": True,
            "qualification": {"revision": "34.0.0", "release": "2026 SP0", "verifiedOn": ["34.0.0"], "state": "verified"},
        },
    },
    "versions": {"bridge": "0.9.0", "protocol": 1, "kit": "0.9.0"},
}


def status(**changes):
    """STATUS deep-copied, with dotted keys set (a value of ``...`` deletes the key)."""
    copy = json.loads(json.dumps(STATUS))
    for dotted, value in changes.items():
        *path, last = dotted.split("__")
        node = copy
        for key in path:
            node = node[key]
        if value is ...:
            node.pop(last, None)
        else:
            node[last] = value
    return copy


def route(**changes):
    fields = dict(code="ctx.SetResult(1);", purpose="test", params={"preferences": ["swInputDimValOnCreate"]})
    fields.update(changes)
    return SnippetRoute(**fields)


@pytest.fixture
def shim(tmp_path):
    """make(scenario, **transport options) -> (started transport, a reader of what the fake received)."""
    script = tmp_path / "fake_shim.py"
    script.write_text(FAKE_SHIM, encoding="utf-8")
    made = []

    def make(scenario=None, *, start=True, **options):
        number = len(made)
        plan = tmp_path / f"scenario{number}.json"
        plan.write_text(json.dumps(scenario or {}), encoding="utf-8")
        log = tmp_path / f"received{number}.jsonl"
        options.setdefault("request_timeout", 5.0)
        options.setdefault("start_timeout", 30.0)
        options.setdefault("poll_pause", 0)
        transport = ShimTransport([sys.executable, str(script), str(plan), str(log)], **options)
        made.append(transport)
        if start:
            transport.start()
        return transport, Received(log)

    yield make
    for transport in made:
        transport.close()


class Received:
    def __init__(self, path):
        self.path = path

    def messages(self):
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line]

    def calls(self, tool=None, effects=None):
        found = []
        for message in self.messages():
            if message.get("method") != "tools/call":
                continue
            params = message["params"]
            if tool is not None and params["name"] != tool:
                continue
            if effects is not None and params["arguments"].get("effects") != effects:
                continue
            found.append(params["arguments"])
        return found


# --------------------------------------------------------------------------------------------------- start

def test_start_initializes_and_lists_the_tools(shim):
    transport, received = shim()
    messages = received.messages()
    assert messages[0]["method"] == "initialize"
    assert messages[0]["params"]["protocolVersion"] == tr.PROTOCOL_VERSION
    assert messages[1] == {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
    assert messages[2]["method"] == "tools/list"
    assert set(tr.REQUIRED_TOOLS) <= set(transport.tools)
    transport.close()
    assert "fake shim: started" in transport.stderr_tail


def test_a_shim_without_a_tool_it_needs_is_refused_and_stopped(shim):
    transport, _ = shim({"tools": ["sw_status", "sw_run_snippet"]}, start=False)
    with pytest.raises(ShimProtocolError, match="sw_change, sw_cancel"):
        with transport:
            pass
    assert transport._client._process.poll() is not None


def test_an_unknown_protocol_version_is_refused(shim):
    transport, _ = shim({"protocolVersion": "1999-01-01"}, start=False)
    with pytest.raises(ShimProtocolError, match="1999-01-01"):
        transport.start()


def test_a_shim_that_cannot_start_says_so(tmp_path):
    transport = ShimTransport([str(tmp_path / "no-such-shim.exe"), "--caller", "windows"])
    with pytest.raises(ShimUnavailable, match="could not be started"):
        transport.start()


# --------------------------------------------------------------------------------------------------- run

def done(value=None, **fields):
    payload = {"ok": True, "summary": "done", "changeId": C01, "result": value if value is not None else {"n": 1},
               "artifacts": [{"artifactRef": ART_1}]}
    payload.update(fields)
    return payload


def test_run_sends_the_route_and_the_job_once_and_returns_the_settled_result(shim):
    transport, received = shim({"answers": {"sw_run_snippet:edits-open-document": [done()]}})
    result = transport.run({"schema": 1, "job": "part.build", "name": "Größe"}, route(timeout_minutes=1))
    assert result.succeeded and result.change_id == C01 and result.value("result") == {"n": 1}
    [sent] = received.calls("sw_run_snippet")
    assert sent["newDocument"] == "part" and sent["effects"] == "edits-open-document"
    assert sent["writeContract"] == "agent-v1" and sent["recoveryPolicy"] == "agent-managed"
    assert sent["timeoutMinutes"] == 1
    assert sent["requestKey"].startswith("gj-") and transport.submitted == (sent["requestKey"],)
    assert sent["params"]["preferences"] == ["swInputDimValOnCreate"]
    assert json.loads(sent["params"]["job"]) == {"schema": 1, "job": "part.build", "name": "Größe"}
    assert not received.calls("sw_cleanup_change") and not received.calls("sw_cancel")


def test_pending_is_polled_until_it_settles_and_is_never_success_on_its_own(shim):
    pending = {"ok": True, "summary": "running", "pending": True, "id": J7, "stage": "running"}
    transport, received = shim({"answers": {"sw_run_snippet:edits-open-document": [pending],
                                            "sw_change": [pending, done()]}})
    assert not ToolResult("sw_run_snippet", pending).succeeded
    result = transport.run(None, route())
    assert result.succeeded
    assert len(received.calls("sw_run_snippet")) == 1
    assert [c["id"] for c in received.calls("sw_change")] == [J7, J7]


def test_a_job_still_pending_at_the_deadline_is_raised_with_its_id_and_not_sent_again(shim):
    pending = {"ok": True, "summary": "running", "pending": True, "id": J8, "stage": "running"}
    transport, received = shim({"answers": {"sw_run_snippet:edits-open-document": [pending], "sw_change": [pending]}},
                               poll_wait=0)
    with pytest.raises(StillPending) as raised:
        transport.run(None, route(), wait_seconds=0.3)
    assert raised.value.job_id == J8 and raised.value.payload["pending"] is True
    assert len(received.calls("sw_run_snippet")) == 1


def test_a_job_held_by_a_modal_box_stops_at_once_and_nothing_answers_it(shim):
    held = {"ok": True, "summary": "held", "pending": True, "id": J9, "stage": "waiting_for_dialog",
            "dialog": {"title": "Modify", "text": "25mm"}}
    transport, received = shim({"answers": {"sw_run_snippet:edits-open-document": [held]}})
    with pytest.raises(DialogHeld) as raised:
        transport.run(None, route())
    assert raised.value.job_id == J9 and raised.value.dialog["title"] == "Modify"
    assert not received.calls("sw_change") and not received.calls("sw_cancel")


def test_a_failed_act_is_returned_not_raised_and_nothing_is_cleaned_up(shim):
    failed = {"ok": False, "summary": "failed", "changeId": C02, "error": {"code": "query_failed", "message": "x"},
              "retainedArtifacts": [{"artifactRef": ART_2}]}
    transport, received = shim({"answers": {"sw_run_snippet:edits-open-document": [failed]}})
    result = transport.run(None, route())
    assert not result.succeeded and result.error_code == "query_failed" and result.change_id == C02
    assert not received.calls("sw_cleanup_change")


# --------------------------------------------------------------------------------------------------- truncation

def test_a_cut_result_is_read_whole_from_its_file(shim, tmp_path):
    whole = done({"big": list(range(5))})
    (tmp_path / "whole.json").write_text("\ufeff" + json.dumps(whole), encoding="utf-8")
    cut = {"ok": True, "summary": "cut", "changeId": C01, "truncated": True,
           "fullResultPath": str(tmp_path / "whole.json")}
    transport, _ = shim({"answers": {"sw_run_snippet:edits-open-document": [cut]}})
    result = transport.run(None, route())
    assert result.truncated and result.complete and result.succeeded
    assert result.whole() == whole and result.value("result") == {"big": [0, 1, 2, 3, 4]}


def test_a_cut_value_file_is_the_value(shim, tmp_path):
    (tmp_path / "value.json").write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    cut = {"ok": True, "summary": "cut", "truncated": True, "fullResultPath": str(tmp_path / "value.json")}
    transport, _ = shim({"answers": {"sw_status": [cut]}})
    result = transport.status()
    assert result.value("value") == [1, 2, 3]
    with pytest.raises(TruncatedResult):
        result.whole()


def test_the_path_mapper_turns_the_named_path_into_one_this_process_opens(shim, tmp_path):
    (tmp_path / "w.json").write_text(json.dumps(done()), encoding="utf-8")
    cut = {"ok": True, "summary": "cut", "truncated": True, "fullResultPath": r"C:\SwAgentData\results\w.json"}
    seen = []
    transport, _ = shim({"answers": {"sw_run_snippet:edits-open-document": [cut]}},
                        path_mapper=lambda p: seen.append(p) or str(tmp_path / "w.json"))
    assert transport.run(None, route()).succeeded and seen == [r"C:\SwAgentData\results\w.json"]


@pytest.mark.parametrize("path", [None, "missing.json", "broken.json"])
def test_a_cut_result_whose_whole_cannot_be_read_is_never_the_result(shim, tmp_path, path):
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    cut = {"ok": True, "summary": "cut", "truncated": True}
    if path:
        cut["fullResultPath"] = str(tmp_path / path)
    transport, received = shim({"answers": {"sw_run_snippet:edits-open-document": [cut]}})
    with pytest.raises(TruncatedResult):
        transport.run(None, route())
    assert len(received.calls("sw_run_snippet")) == 1
    assert not ToolResult("x", cut).complete and not ToolResult("x", cut).succeeded


def test_a_cut_result_that_cannot_be_read_carries_its_receipt(shim, tmp_path):
    cut = {"ok": False, "summary": "cut", "changeId": C01, "truncated": True, "actDispatched": True,
           "error": {"code": "verify_incomplete", "message": "x"}, "fullResultPath": str(tmp_path / "gone.json")}
    transport, _ = shim({"answers": {"sw_run_snippet:edits-open-document": [cut]}})
    with pytest.raises(TruncatedResult) as caught:
        transport.run(None, route())
    assert caught.value.change_id == C01 and caught.value.payload["actDispatched"] is True
    assert caught.value.payload["error"]["code"] == "verify_incomplete"


def test_a_value_file_with_its_own_ok_is_still_the_value(shim, tmp_path):
    """A gear job's own result has ``ok`` and no ``summary``: the file is the job's value, not the whole answer."""
    value = {"schema": 1, "job": "part.build", "ok": True, "done": ["new part Part1"]}
    (tmp_path / "value.json").write_text(json.dumps(value), encoding="utf-8")
    cut = {"ok": True, "summary": "cut", "changeId": C01, "truncated": True,
           "fullResultPath": str(tmp_path / "value.json")}
    transport, _ = shim({"answers": {"sw_run_snippet:edits-open-document": [cut]}})
    result = transport.run(None, route())
    assert result.value("result") == value
    with pytest.raises(TruncatedResult, match="holds a value") as caught:
        result.whole()
    assert caught.value.change_id == C01 and caught.value.payload == cut


def test_truncated_result_keeps_its_old_form():
    plain = TruncatedResult("cut")
    assert str(plain) == "cut" and plain.payload is None and plain.job_id is None and plain.change_id is None


# --------------------------------------------------------------------------------------------------- no duplicates

def test_a_lost_answer_is_never_resent_by_run_and_recover_sends_the_identical_request(shim):
    transport, received = shim({"actions": {"sw_run_snippet:edits-open-document": ["silent"]},
                                "answers": {"sw_run_snippet:edits-open-document": [done()], "sw_status": [STATUS]}},
                               request_timeout=1.0)
    with pytest.raises(AcknowledgementLost) as raised:
        transport.run({"a": 1}, route(request_key="gj-fixed"))
    assert raised.value.request_key == "gj-fixed"
    with pytest.raises(DuplicateSubmission):
        transport.run({"a": 1}, route(request_key="gj-fixed"))
    assert len(received.calls("sw_run_snippet")) == 1
    result = transport.recover("gj-fixed")
    assert result.succeeded
    first, again = received.calls("sw_run_snippet")
    assert first == again and again["requestKey"] == "gj-fixed"
    with pytest.raises(TransportError, match="not sent again"):
        transport.recover("gj-fixed")              # answered now: nothing lost


def test_recover_refuses_a_key_that_was_not_lost_and_a_worker_without_request_keys(shim):
    transport, received = shim({"actions": {"sw_run_snippet:edits-open-document": ["silent"]},
                                "answers": {"sw_status": [status(writeCapabilities__requestKey=False)]}},
                               request_timeout=1.0)
    with pytest.raises(TransportError, match="did not lose"):
        transport.recover("gj-never")
    with pytest.raises(AcknowledgementLost):
        transport.run(None, route(request_key="gj-k"))
    with pytest.raises(TransportError, match="twice"):
        transport.recover("gj-k")
    assert len(received.calls("sw_run_snippet")) == 1


def test_a_shim_that_exits_during_a_write_loses_the_answer_not_the_key(shim):
    transport, received = shim({"actions": {"sw_run_snippet:edits-open-document": ["exit"]}})
    with pytest.raises(AcknowledgementLost, match="may have run"):
        transport.run(None, route(request_key="gj-exit"))
    with pytest.raises(ShimUnavailable):
        transport.status()


def test_call_will_not_send_a_write(shim):
    transport, received = shim()
    with pytest.raises(TransportError, match="run()"):
        transport.call("sw_run_snippet", route().arguments())
    assert not received.calls("sw_run_snippet")


# --------------------------------------------------------------------------------------------------- the wire

def test_protocol_faults_are_raised(shim):
    transport, _ = shim({"actions": {"sw_status": ["rpc-error", "garbage"]}})
    with pytest.raises(ShimProtocolError, match="invalid params"):
        transport.status()
    with pytest.raises(ShimProtocolError, match="not JSON"):
        transport.status()


def test_notifications_pings_and_stray_answers_do_not_take_a_request_s_place(shim):
    preamble = [{"jsonrpc": "2.0", "method": "notifications/tools/list_changed"},
                {"jsonrpc": "2.0", "id": "srv-1", "method": "ping"},
                {"jsonrpc": "2.0", "id": "srv-2", "method": "roots/list"},
                {"jsonrpc": "2.0", "id": 999, "result": {"stray": True}}]
    transport, received = shim({"preamble": {"sw_status": [preamble]}, "answers": {"sw_status": [STATUS]}})
    assert transport.status().payload["state"] == "ready"
    client = transport._client
    assert "notifications/tools/list_changed" in client.notifications and client.late[999]["result"] == {"stray": True}
    transport.close()
    replies = {m.get("id"): m for m in received.messages() if "method" not in m}
    assert replies["srv-1"]["result"] == {} and replies["srv-2"]["error"]["code"] == -32601


def test_poll_and_cancel_name_the_job(shim):
    transport, received = shim({"answers": {"sw_change": [done()], "sw_cancel": [{"ok": True, "summary": "asked"}]}})
    assert transport.poll(J1, wait_seconds=999).succeeded
    assert transport.cancel(J1).ok
    assert received.calls("sw_change") == [{"id": J1, "waitSeconds": tr.CHANGE_WAIT_MAX}]
    assert received.calls("sw_cancel") == [{"id": J1}]


def test_cleanup_is_only_the_explicit_request(shim):
    transport, received = shim({"answers": {"sw_cleanup_change": [{"ok": True, "summary": "closed"}]}})
    assert transport.cleanup(C01, ART_1).succeeded
    assert received.calls("sw_cleanup_change") == [{"changeId": C01, "artifactRefs": [ART_1]}]


@pytest.mark.parametrize("response, match", [
    ({}, "no text content"),
    ({"content": [{"type": "text", "text": "nope"}]}, "not JSON"),
    ({"content": [{"type": "text", "text": "{}"}]}, "without an ok"),
    ({"content": [{"type": "text", "text": '{"ok": true}'}], "isError": True}, "isError"),
])
def test_tool_payload_refuses_malformed_answers(response, match):
    with pytest.raises(ShimProtocolError, match=match):
        tr.tool_payload(response, "sw_status")


# --------------------------------------------------------------------------------------------------- the route

@pytest.mark.parametrize("changes, match", [
    (dict(code="x" * (tr.MAX_CODE_CHARACTERS + 1)), "over SW-Agent's"),
    (dict(code="  "), "no code"),
    (dict(purpose=""), "purpose"),
    (dict(params={"targets": "a"}), "reserved"),
    (dict(params={"n": None}), "string, number"),
    (dict(params={"n": [1, 2]}), "string, number"),
    (dict(params={"n": math.nan}), "finite"),
    (dict(params={"job": "{}"}), "already hold"),
    (dict(effects="read-only"), "newDocument is only"),
    (dict(effects="deletes-everything", new_document=None), "effects must be"),
    (dict(write_contract=None, params={}), "belong to"),
    (dict(write_contract=None), "preferences belongs to agent-v1"),
    (dict(params={"preferences": ["swInputDimValOnCreate", "swInputDimValOnCreate"]}), "at most one"),
    (dict(params={"preferences": ["swDetailingNoOptions"]}), "at most one"),
    (dict(targets=("C:\\a.sldprt",)), "no targets"),
    (dict(targets=("doc:Part1\x85",), new_document=None), "control"),
    (dict(effects="read-only", new_document=None, write_contract=None, recovery_policy=None, params={}),
     "explicit target"),
    (dict(effects="read-only", new_document=None, targets=("doc:Part1",), params={}), "no writeContract"),
    (dict(new_document=None, params={}), "explicit targets or newDocument"),
    (dict(code="\U0001F600" * (tr.MAX_CODE_CHARACTERS // 2 + 1)), "UTF-16"),
    (dict(purpose="p" * (tr.MAX_PURPOSE_CHARACTERS + 1)), "purpose"),
    (dict(request_key="k" * 127 + "\U0001F600"), "UTF-16"),
    (dict(request_key="bad\x9bkey"), "control"),
    (dict(recovery_policy=None), "recoveryPolicy"),
    (dict(request_key="bad\nkey"), "control"),
    (dict(timeout_minutes=0), "1 to 120"),
    (dict(timeout_minutes=True), "1 to 120"),
])
def test_a_route_the_bridge_would_refuse_is_refused_before_it_is_sent(changes, match):
    with pytest.raises(ValueError, match=match):
        route(**changes).arguments({"a": 1})


def test_a_job_over_the_size_or_not_json_is_refused():
    with pytest.raises(ValueError, match="bytes"):
        tr.job_text({"x": "é" * tr.MAX_JOB_BYTES})
    with pytest.raises(ValueError, match="not JSON"):
        tr.job_text("{")
    with pytest.raises(ValueError, match="cannot be written"):
        tr.job_text({"x": math.inf})


def test_a_read_only_route_carries_no_contract_or_key():
    arguments = SnippetRoute(code="ctx.SetResult(1);", purpose="read", effects="read-only", new_document=None,
                             write_contract=None, recovery_policy=None, targets=("doc:Part3",)).arguments()
    assert arguments == {"code": "ctx.SetResult(1);", "purpose": "read", "effects": "read-only",
                         "targets": ["doc:Part3"]}


def test_lengths_are_counted_in_utf16_code_units_as_sw_agent_counts_them():
    assert tr.utf16_units("abc") == 3 and tr.utf16_units("é") == 1 and tr.utf16_units("\U0001F600") == 2
    exactly = "\U0001F600" * (tr.MAX_CODE_CHARACTERS // 2)               # 65,536 code units, 32,768 code points
    assert route(code=exactly).arguments()["code"] == exactly
    with pytest.raises(ValueError, match="lone surrogate"):
        tr.utf16_units("\ud800")


def test_the_job_s_own_request_key_is_the_submission_s():
    job = {"schema": 1, "job": "part.build", "requestKey": "gj-from-the-job"}
    assert route().arguments(job)["requestKey"] == "gj-from-the-job"
    assert route(request_key="gj-from-the-job").arguments(job)["requestKey"] == "gj-from-the-job"
    assert route().arguments(json.dumps(job), request_key="gj-from-the-job")["requestKey"] == "gj-from-the-job"
    with pytest.raises(ValueError, match="not the job's requestKey"):
        route(request_key="gj-other").arguments(job)
    with pytest.raises(ValueError, match="not text"):
        route().arguments({"requestKey": 5})
    assert route().arguments({"schema": 1})["requestKey"].startswith("gj-")     # a job with no key gets a fresh one


def test_a_job_text_that_is_not_strict_json_is_refused():
    for text in ('{"a": NaN}', '{"a": 1, "a": 2}', '{"a": Infinity}'):
        with pytest.raises(ValueError, match="not JSON"):
            tr.job_text(text)


def test_the_job_bound_is_the_model_s():
    from gear_generator.jobs import model
    assert tr.MAX_JOB_BYTES == model.MAX_JOB_BYTES


@pytest.mark.parametrize("bad", ["j_1", "", None, "c_01" + "0" * 23 + "U", "x_01" + "0" * 24, "j_81" + "0" * 24,
                                 call_id("j", 1) + " "])
def test_poll_cancel_and_settle_take_only_a_call_or_change_id(shim, bad):
    transport, received = shim()
    for ask in (transport.poll, transport.cancel, lambda i: transport.settle(i, wait_seconds=1)):
        with pytest.raises(ValueError, match="not a call id"):
            ask(bad)
    assert not received.calls("sw_change") and not received.calls("sw_cancel")


def test_cleanup_takes_only_a_change_id_and_an_artifact_reference(shim):
    transport, received = shim()
    with pytest.raises(ValueError, match="change id"):
        transport.cleanup(J1, ART_1)
    with pytest.raises(ValueError, match="artifact reference"):
        transport.cleanup(C01, "artifact:part-1")
    assert not received.calls("sw_cleanup_change")


def test_a_poll_that_times_out_keeps_the_job_id(shim):
    pending = {"ok": True, "summary": "running", "pending": True, "id": J7, "stage": "running"}
    transport, received = shim({"answers": {"sw_run_snippet:edits-open-document": [pending]},
                                "actions": {"sw_change": ["silent"]}}, request_timeout=1.0, poll_wait=0)
    with pytest.raises(StillPending) as raised:
        transport.run(None, route(), wait_seconds=30)
    assert raised.value.job_id == J7 and raised.value.payload["stage"] == "running"
    assert len(received.calls("sw_run_snippet")) == 1


def test_a_pending_answer_with_a_malformed_id_is_a_protocol_fault(shim):
    pending = {"ok": True, "summary": "running", "pending": True, "id": "j_1"}
    transport, received = shim({"answers": {"sw_run_snippet:edits-open-document": [pending]}})
    with pytest.raises(ShimProtocolError, match="not a call or change id"):
        transport.run(None, route())
    assert not received.calls("sw_change")


def test_recover_reads_a_status_with_no_write_capabilities_as_no_request_keys(shim):
    transport, received = shim({"actions": {"sw_run_snippet:edits-open-document": ["silent"]},
                                "answers": {"sw_status": [status(writeCapabilities=None)]}}, request_timeout=1.0)
    with pytest.raises(AcknowledgementLost):
        transport.run(None, route(request_key="gj-k"))
    with pytest.raises(TransportError, match="twice"):
        transport.recover("gj-k")
    assert len(received.calls("sw_run_snippet")) == 1


# --------------------------------------------------------------------------------------------------- admission

def test_a_ready_qualified_attachment_is_admitted():
    admission = admit_part_creation(STATUS, preferences=["swInputDimValOnCreate"], batch=True, revision_major="34")
    assert admission.revision == "34.0.0" and admission.pid == 4242 and admission.worker_generation == "g-1"
    assert admission.qualification == "verified" and admission.preferences == ("swInputDimValOnCreate",)
    assert admission.batch is True and admission.kit == "0.9.0"
    assert admission.as_dict()["batch"] is True and admission.as_dict()["kit"] == "0.9.0"


@pytest.mark.parametrize("changes, match", [
    (dict(writeCapabilities__isolatedPartCreation__batch=False), "Kit.Batch"),
    (dict(writeCapabilities__isolatedPartCreation__batch=...), "Kit.Batch"),
    (dict(versions__kit="0.8.9"), "Kit 0.9.0 or later"),
    (dict(versions__kit=None), "Kit 0.9.0 or later"),
    (dict(versions__kit="0.9"), "Kit 0.9.0 or later"),
])
def test_a_scoped_job_needs_the_batch_and_the_kit(changes, match):
    with pytest.raises(NotAdmitted, match=match):
        admit_part_creation(status(**changes), preferences=["swInputDimValOnCreate"], batch=True)


def test_a_job_with_no_scope_needs_neither_the_batch_nor_the_kit():
    bare = status(writeCapabilities__isolatedPartCreation__batch=False, versions=...)
    assert admit_part_creation(bare).batch is False
    with pytest.raises(NotAdmitted, match="Kit 0.9.0"):
        admit_part_creation(bare, preferences=["swInputDimValOnCreate"])
    assert admit_part_creation(status(versions__kit="0.10.0"), preferences=["swInputDimValOnCreate"],
                               batch=True).kit == "0.10.0"


@pytest.mark.parametrize("changes, match", [
    (dict(state="recovering"), "not ready"),
    (dict(connection="lost"), "not attached"),
    (dict(dialog={"title": "Modify"}), "modal box"),
    (dict(health__state="restart_recommended"), "restarting"),
    (dict(solidWorks__revision=...), "no attached SolidWorks revision"),
    (dict(writeCapabilities__solidWorksRevision="32.5.0"), "not the attached"),
    (dict(writeCapabilities__requestKey=False), "requestKey"),
    (dict(writeCapabilities__isolatedPartCreation__state="unavailable"), "unavailable"),
    (dict(writeCapabilities__isolatedPartCreation__acceptedContracts=["legacy"]), "agent-v1"),
    (dict(writeCapabilities__isolatedPartCreation__agentV1RecoveryPolicies=[]), "agent-managed"),
    (dict(writeCapabilities__isolatedPartCreation__preferences=[]), "does not grant the preference"),
    (dict(writeCapabilities__isolatedPartCreation__qualification__state="unavailable"), "does not qualify"),
    (dict(writeCapabilities__isolatedPartCreation__qualification__revision="33.0.0"), "qualification is for"),
    (dict(writeCapabilities__isolatedPartCreation__qualification__state="unverified-revision"), "unverified"),
])
def test_each_gap_in_the_route_is_named(changes, match):
    with pytest.raises(NotAdmitted, match=match):
        admit_part_creation(status(**changes), preferences=["swInputDimValOnCreate"])


def test_an_unverified_revision_goes_on_only_when_asked_and_a_wrong_major_never():
    unverified = status(writeCapabilities__isolatedPartCreation__qualification__state="unverified-revision")
    assert admit_part_creation(unverified, allow_unverified_revision=True).qualification == "unverified-revision"
    with pytest.raises(NotAdmitted, match="not the 32.x"):
        admit_part_creation(STATUS, revision_major="32")
    with pytest.raises(NotAdmitted, match="did not answer"):
        admit_part_creation({"ok": False, "error": {"code": "no_bridge"}})
    with pytest.raises(NotAdmitted, match="predates"):
        admit_part_creation(status(writeCapabilities=...))


def test_the_jobs_package_imports_no_com():
    code = ("import sys; sys.path.insert(0, %r); import gear_generator.jobs.transport; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('pythoncom', 'win32com', 'pywintypes')))"
            % str(ROOT / "src"))
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"


# --------------------------------------------------------------------------------------------------- the M0 probe

def _probe():
    spec = importlib.util.spec_from_file_location("dimension_trial", ROOT / "probe" / "csharp" / "dimension_trial.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


probe = _probe()


@pytest.mark.parametrize("variant", probe.VARIANTS)
def test_each_variant_is_one_complete_snippet_through_the_scopes_only(variant):
    code = probe.snippet(variant)
    assert not probe.MARKER.search(code) and len(code) < tr.MAX_CODE_CHARACTERS
    assert "Kit.Prefs.With(toggle, false, () =>" in code
    assert "SetUserPreferenceToggle" not in code                  # never a raw toggle
    assert "CommandInProgress =" not in code                      # never a raw property put
    assert ("using (Kit.Batch(ctx.Document!))" in code) == (variant == "scoped")
    assert ("CommandInProgress reads off inside Kit.Batch" in code) == (variant == "scoped")
    assert code.index("if (promptInside != false)") < code.index("AddDimension2")
    assert f'variant = "{variant}"' in code and code.count("ctx.SetResult(") == 1
    assert "SaveAs" not in code and "CloseDoc" not in code and "OpenDoc" not in code


def test_the_act_route_declares_the_preference_on_a_new_part():
    arguments = probe.act_route("scoped").arguments()
    assert arguments["newDocument"] == "part" and arguments["effects"] == "edits-open-document"
    assert arguments["writeContract"] == "agent-v1" and arguments["recoveryPolicy"] == "agent-managed"
    assert arguments["params"] == {"preferences": ["swInputDimValOnCreate"]} and arguments["timeoutMinutes"] == 1


def test_the_flags_read_is_scoped_to_the_created_part_and_checks_it_in_c_sharp():
    arguments = probe.flags_route("doc:Part3").arguments()
    assert arguments["effects"] == "read-only" and arguments["targets"] == ["doc:Part3"]
    assert arguments["params"] == {"createdPart": "doc:Part3"}
    assert "writeContract" not in arguments and "requestKey" not in arguments and "newDocument" not in arguments
    code = arguments["code"]
    assert 'ctx.Params.GetFiles("targets")' in code and "targets.Count != 1" in code
    assert code.index("throw new InvalidOperationException") < code.index("ctx.SetResult(")
    assert "SetUserPreferenceToggle" not in code and "CommandInProgress =" not in code
    for bad in ("Part3", "doc:", "doc: ", None):
        with pytest.raises(ValueError):
            probe.flags_route(bad)


def receipt(variant="scoped", change=CA, artifact=ART_A, title="Part3", **changes):
    """A settled act as SW-Agent answers it: the snippet's value, the created document and its one artifact."""
    document = {"documentRef": "document:" + "ab" * 16, "path": "", "title": title, "configuration": "Default",
                "dirty": True, "stamp": 7, "type": 1, "visible": True}
    payload = done(value(variant), changeId=change, document=document,
                   artifacts=[{"artifactRef": artifact, "changeId": change, "document": dict(document)}])
    payload.update(changes)
    return payload


def test_the_created_part_is_named_only_when_the_receipt_and_the_act_agree():
    good = receipt()
    assert probe.created_target(good, CA, good["result"]) == ("doc:Part3", None)
    for broken, words in [
        (dict(document=None), "names no created document"),
        (dict(document={**good["document"], "path": "C:\\gear.SLDPRT"}), "with a path"),
        (dict(document={**good["document"], "title": ""}), "no usable title"),
        (dict(document={**good["document"], "documentRef": None}), "no documentRef"),
        (dict(artifacts=[]), "exactly one"),
        (dict(artifacts=good["artifacts"] * 2), "exactly one"),
        (dict(artifacts=[{**good["artifacts"][0], "changeId": CB}]), "does not belong"),
        (dict(artifacts=[{**good["artifacts"][0], "artifactRef": "artifact:x"}]), "no artifact reference"),
        (dict(artifacts=[{**good["artifacts"][0], "document": {**good["document"], "title": "Part4"}}]),
         "another document"),
    ]:
        bad = {**good, **broken}
        target, why = probe.created_target(bad, CA, good["result"])
        assert target is None and words in why, (broken, why)
    target, why = probe.created_target(good, CA, {**good["result"], "document": {"title": "Part9", "path": ""}})
    assert target is None and "another document" in why
    target, why = probe.created_target(good, CA, {k: v for k, v in good["result"].items() if k != "document"})
    assert target is None and "did not report" in why
    assert probe.created_target(good, None, good["result"])[0] is None


def value(variant="scoped", **changes):
    reading = {"variant": variant, "document": {"title": "Part3", "path": ""}, "sketch": "Sketch1",
               "dimension": {"metres": 0.025, "name": "D1@Sketch1", "count": 1, "milliseconds": 12},
               "preference": {"before": True, "inside": False, "afterScope": True, "end": True},
               "batch": {"before": False, "inside": variant == "scoped", "afterPreferenceScope": variant == "scoped",
                         "end": False}}
    for dotted, setting in changes.items():
        group, key = dotted.split("__")
        reading[group][key] = setting
    return reading


def test_the_judgement_passes_a_clean_act_and_names_each_fault():
    flags = {"prompt": True, "batch": False}
    assert probe.judge("scoped", value(), after=flags)[0] == []
    assert probe.judge("prefs-only", value("prefs-only"), after=flags)[0] == []
    for changes, words in [
        (dict(preference__inside=True), "inside Kit.Prefs.With"),
        (dict(preference__afterScope=False), "after its scope"),
        (dict(preference__end=False), "act's end"),
        (dict(dimension__metres=0.02), "not 0.025"),
        (dict(dimension__count=2), "exactly one"),
        (dict(batch__inside=False), "inside Kit.Batch"),
        (dict(batch__end=True), "CommandInProgress read True"),
    ]:
        problems, _ = probe.judge("scoped", value(**changes), after=flags)
        assert any(words in p for p in problems), (changes, problems)
    problems, _ = probe.judge("scoped", value(), after={"prompt": False, "batch": False})
    assert any("after the act" in p for p in problems)
    problems, _ = probe.judge("scoped", value(), after={"prompt": True, "batch": True})
    assert any("CommandInProgress reads on after the act" in p for p in problems)
    problems, notes = probe.judge("scoped", value(preference__before=False, preference__afterScope=False,
                                                  preference__end=False))
    assert problems == [] and any("already off" in n for n in notes) and any("not read after" in n for n in notes)
    assert probe.judge("scoped", None)[0] == ["The act returned no readings."]


def test_drift_across_the_act_is_named():
    admitted = admit_part_creation(STATUS).as_dict()
    assert probe.session_drift(admitted, STATUS) == []
    drifted = status(solidWorks__pid=1, writeCapabilities__workerGeneration="g-2", userDialog={"title": "Rebuild"})
    words = " ".join(probe.session_drift(admitted, drifted))
    assert "modal box" in words and "different SolidWorks" in words and "worker generation" in words


def test_artifact_refs_come_from_either_list():
    assert probe.artifact_refs({"artifacts": [{"artifactRef": ART_A}, {"artifactRef": ART_A}]}) == \
        [ART_A]
    assert probe.artifact_refs({"retainedArtifacts": [{"artifactRef": ART_B}, {"artifactRef": "C:\\x"}]}) == \
        [ART_B]


@pytest.fixture
def run_probe(shim, monkeypatch):
    """Run the probe's main against the fake: (exit code, what the fake received)."""
    def go(scenario, *argv):
        holder = {}

        def fake_transport(_shim, **options):
            options.pop("path_mapper", None)
            transport, received = shim(scenario, start=False, **options)
            holder["received"] = received
            return transport

        monkeypatch.setattr(probe, "ShimTransport", fake_transport)
        code = probe.main(["--shim", r"C:\fake\SwAgent.Shim.exe", "--wait", "5", *argv])
        return code, holder["received"]
    return go


FLAGS = {"ok": True, "summary": "read", "result": {"target": "doc:Part3", "prompt": True, "batch": False}}


def test_without_go_the_probe_checks_and_sends_nothing_to_solidworks(run_probe):
    code, received = run_probe({"answers": {"sw_status": [STATUS], "sw_run_snippet:read-only": [FLAGS]}})
    assert code == 3
    assert received.calls("sw_run_snippet") == []                  # no read with no target, no read of a user model


def test_a_probe_not_admitted_sends_nothing(run_probe):
    unverified = status(writeCapabilities__isolatedPartCreation__qualification__state="unverified-revision")
    code, received = run_probe({"answers": {"sw_status": [unverified]}}, "--go")
    assert code == 2 and received.calls("sw_run_snippet") == []


def test_the_probe_runs_both_variants_and_writes_private_evidence_once(run_probe, tmp_path):
    out = tmp_path / "evidence.json"
    acts = [receipt("scoped", CA, ART_A, "Part3"), receipt("prefs-only", CB, ART_B, "Part4")]
    acts[1]["result"]["document"]["title"] = "Part4"
    reads = [FLAGS, {**FLAGS, "result": {**FLAGS["result"], "target": "doc:Part4"}}]
    scenario = {"answers": {"sw_status": [STATUS], "sw_run_snippet:read-only": reads,
                            "sw_run_snippet:edits-open-document": acts}}
    code, received = run_probe(scenario, "--go", "--out", str(out))
    assert code == 0
    writes = received.calls("sw_run_snippet", effects="edits-open-document")
    assert len(writes) == 2 and len({w["requestKey"] for w in writes}) == 2
    assert all(w["params"] == {"preferences": ["swInputDimValOnCreate"]} for w in writes)
    assert [r["targets"] for r in received.calls("sw_run_snippet", effects="read-only")] == [["doc:Part3"],
                                                                                             ["doc:Part4"]]
    assert received.calls("sw_cleanup_change") == []
    evidence = json.loads(out.read_text(encoding="utf-8"))
    assert evidence["passed"] is True and [s["variant"] for s in evidence["steps"]] == ["scoped", "prefs-only"]
    assert [s["changeId"] for s in evidence["steps"]] == [CA, CB]
    assert all(s["preferenceObservedBy"] == probe.IN_ACT for s in evidence["steps"])
    assert [s["flagsAfter"]["target"] for s in evidence["steps"]] == ["doc:Part3", "doc:Part4"]
    assert all(s["flagsAfter"]["read"] is True and "scoped to the created part" in s["flagsAfter"]["observedBy"]
               for s in evidence["steps"])
    assert "flagsBefore" not in evidence
    assert evidence["admission"]["revision"] == "34.0.0" and evidence["admission"]["batch"] is True
    assert "message" not in json.dumps(evidence)
    with pytest.raises(SystemExit):                                # never over an existing file
        probe.main(["--shim", "x", "--out", str(out)])


def test_a_modal_box_fails_the_probe_and_stops_it(run_probe, tmp_path):
    held = {"ok": True, "summary": "held", "pending": True, "id": J1, "dialog": {"title": "Modify"}}
    scenario = {"answers": {"sw_status": [STATUS], "sw_run_snippet:read-only": [FLAGS],
                            "sw_run_snippet:edits-open-document": [held]}}
    out = tmp_path / "e.json"
    code, received = run_probe(scenario, "--go", "--out", str(out))
    assert code == 1
    assert len(received.calls("sw_run_snippet", effects="edits-open-document")) == 1
    assert received.calls("sw_change") == [] and received.calls("sw_cleanup_change") == []
    [step] = json.loads(out.read_text(encoding="utf-8"))["steps"]
    assert step["outcome"] == "modal-dialog" and step["jobId"] == J1 and step["requestKey"].startswith("gj-")
    assert "dialogTitle" not in step


def test_an_act_whose_part_is_not_verified_is_not_read_after_and_says_why(run_probe, tmp_path):
    unverified = receipt(document={"documentRef": "document:" + "ab" * 16, "path": "", "title": "Part9"})
    scenario = {"answers": {"sw_status": [STATUS], "sw_run_snippet:read-only": [FLAGS],
                            "sw_run_snippet:edits-open-document": [unverified]}}
    out = tmp_path / "e.json"
    code, received = run_probe(scenario, "--go", "--variant", "scoped", "--out", str(out))
    assert code == 0 and received.calls("sw_run_snippet", effects="read-only") == []
    [step] = json.loads(out.read_text(encoding="utf-8"))["steps"]
    assert step["flagsAfter"]["read"] is False and "another document" in step["flagsAfter"]["why"]


def test_a_read_that_answers_for_another_target_is_not_taken(run_probe, tmp_path):
    other = {**FLAGS, "result": {**FLAGS["result"], "target": "doc:Part1"}}
    scenario = {"answers": {"sw_status": [STATUS], "sw_run_snippet:read-only": [other],
                            "sw_run_snippet:edits-open-document": [receipt()]}}
    out = tmp_path / "e.json"
    code, _ = run_probe(scenario, "--go", "--variant", "scoped", "--out", str(out))
    [step] = json.loads(out.read_text(encoding="utf-8"))["steps"]
    assert code == 0 and step["flagsAfter"]["read"] is False and step["flagsAfter"]["target"] == "doc:Part3"


def test_the_scoped_variant_is_not_sent_to_a_worker_without_the_batch(run_probe):
    code, received = run_probe({"answers": {"sw_status": [status(writeCapabilities__isolatedPartCreation__batch=False)]}},
                               "--go")
    assert code == 2 and received.calls("sw_run_snippet") == []


def test_cleanup_is_asked_only_with_the_flag(run_probe):
    acts = [receipt()]
    scenario = {"answers": {"sw_status": [STATUS], "sw_run_snippet:read-only": [FLAGS],
                            "sw_run_snippet:edits-open-document": acts,
                            "sw_cleanup_change": [{"ok": True, "summary": "closed"}]}}
    code, received = run_probe(scenario, "--go", "--variant", "scoped", "--request-cleanup")
    assert code == 0
    assert received.calls("sw_cleanup_change") == [{"changeId": CA, "artifactRefs": [ART_A]}]


# --------------------------------------------------------------------------------------------------- a double's -0.0
#
# .NET's System.Text.Json writes a double's -0.0 as the bare token ``-0`` (and 25.0 as ``25``); SW-Agent's walker writes
# a SetResult double the same way, so a gear result's signed zero arrives as ``-0``. Plain ``json.loads`` reads that as
# the int 0, and the sign is gone. No integer is negative zero, so ``-0`` is read as -0.0 and every other integer token
# stays an int. The C# side, through SW-Agent's own SetResult, is csharp/GearGenerator.Worker.Tests/SignedZeroTests.cs.

# What SW-Agent's walker wrote for the worker's ArrayData-like row and its zeros (SignedZeroTests), and the integers a
# frame carries beside them.
WIRE_VALUE = '{"rows":[1,0,-0,-0.0015],"z":-0,"n":0,"neg":-0.0,"e":-0e0,"count":25,"minus":-1,"flag":true}'


def _negative_zero(value):
    return type(value) is float and value == 0 and math.copysign(1.0, value) < 0


def _whole(value, n):
    return type(value) is int and value == n


def _check_wire_value(value):
    assert _whole(value["rows"][0], 1) and _whole(value["rows"][1], 0)
    assert _negative_zero(value["rows"][2]) and value["rows"][3] == -0.0015
    assert _negative_zero(value["z"]) and _negative_zero(value["neg"]) and _negative_zero(value["e"])
    assert _whole(value["n"], 0) and _whole(value["count"], 25) and _whole(value["minus"], -1)
    assert value["flag"] is True


def test_strict_loads_reads_the_bare_negative_zero_as_a_signed_double_and_every_other_integer_as_an_int():
    big = "123456789012345678901234567"
    tokens = tr._strict_loads(f"[-0,-0.0,0,0.0,25,-1,-0e0,-0E+2,1e2,{big},-{big}]")
    assert [type(t) for t in tokens] == [float, float, int, float, int, int, float, float, float, int, int]
    assert _negative_zero(tokens[0]) and _negative_zero(tokens[1])
    assert _negative_zero(tokens[6]) and _negative_zero(tokens[7])
    assert _whole(tokens[2], 0) and _whole(tokens[4], 25) and _whole(tokens[5], -1)
    assert tokens[3] == 0.0 and math.copysign(1.0, tokens[3]) > 0
    assert tokens[8] == 100.0 and tokens[9] == int(big) and tokens[10] == -int(big)
    # What plain json gives: the sign lost, the reason for the hook.
    assert type(json.loads("-0")) is int and json.loads("-0") == 0
    # The strictness is unchanged beside it.
    for text in ('{"a": NaN}', '{"a": -Infinity}', '{"a": 1, "a": 2}', '-00', '[-]'):
        with pytest.raises(ValueError):
            tr._strict_loads(text)
    _check_wire_value(tr._strict_loads(WIRE_VALUE))


class _FramePipe:
    """A pipe holding bytes SW-Agent wrote: what service.read_frame reads."""

    def __init__(self, data):
        self.data = bytearray(data)

    def read(self, size, deadline):
        chunk = bytes(self.data[:size])
        del self.data[:size]
        assert len(chunk) == size, "the frame ran short"
        return chunk


def test_a_service_frame_keeps_a_negative_zero_and_its_protocol_integers():
    from gear_generator.jobs import service as sv
    body = ('{"type":"service.reply","id":7,"result":{"ok":true,"id":"' + J1 + '","state":"done","outcome":'
            '{"ok":true,"result":' + WIRE_VALUE + ',"jobs":0,"elapsedMs":1250}}}').encode("utf-8")
    message = sv.read_frame(_FramePipe(len(body).to_bytes(4, "little") + body), deadline=0.0)
    assert _whole(message["id"], 7)
    outcome = message["result"]["outcome"]
    assert _whole(outcome["jobs"], 0) and _whole(outcome["elapsedMs"], 1250)
    _check_wire_value(outcome["result"])
    result = sv.ServiceResult("poll", message["result"])
    assert result.done and result.job_id == J1 and _negative_zero(result.outcome["result"]["z"])


def test_a_hello_reply_s_version_is_an_int_and_a_negative_zero_version_is_not_one():
    from gear_generator.jobs import service as sv

    def greet(reply):
        class Pipe(_FramePipe):
            def write(self, data):
                pass

            def close(self):
                self.closed = True
        return sv.ServiceConnection.greet(Pipe(reply), sv.ServiceTransport(owner_token="0f" * 32)._hello(),
                                          ("runExtensionJob",))

    connection = greet(b'{"ok":true,"service":{"version":2,"operations":["runExtensionJob"]}}\n')
    assert _whole(connection.agreement.version, 2)
    # An unknown wire value stays refused: -0 is no service version (a double, not an int).
    with pytest.raises(sv.ServiceProtocolError, match="without a service agreement"):
        greet(b'{"ok":true,"service":{"version":-0,"operations":["runExtensionJob"]}}\n')


def test_a_service_outcome_read_whole_from_its_file_keeps_a_negative_zero(tmp_path):
    from gear_generator.jobs import service as sv
    # As SW-Agent writes a results file: UTF-8 with a BOM, the walker's -0 as it is.
    whole = '{"ok":true,"changeId":"' + C01 + '","result":' + WIRE_VALUE + ',"seq":0}'
    (tmp_path / "j.json").write_bytes(b"\xef\xbb\xbf" + whole.encode("utf-8"))
    opened = []
    transport = sv.ServiceTransport(owner_token="0f" * 32,
                                    path_mapper=lambda p: opened.append(p) or str(tmp_path / "j.json"))
    cut = sv.ServiceResult("poll", {"ok": True, "id": J1, "state": "done",
                                    "outcome": {"ok": True, "truncated": True,
                                                "fullResultPath": "C:\\SwAgentData\\results\\j.json"}})
    result = transport._complete(cut)
    assert opened == ["C:\\SwAgentData\\results\\j.json"] and result.complete
    assert _whole(result.outcome_full["seq"], 0)
    _check_wire_value(result.outcome_full["result"])


def test_the_shim_s_answer_and_its_whole_file_keep_a_negative_zero(shim, tmp_path):
    payload = tr.tool_payload({"content": [{"type": "text", "text": '{"ok":true,"result":' + WIRE_VALUE + '}'}]},
                              "sw_run_snippet")
    _check_wire_value(payload["result"])
    (tmp_path / "whole.json").write_text('\ufeff{"ok":true,"summary":"done","changeId":"' + C01 + '","result":'
                                         + WIRE_VALUE + '}', encoding="utf-8")
    cut = {"ok": True, "summary": "cut", "changeId": C01, "truncated": True,
           "fullResultPath": str(tmp_path / "whole.json")}
    transport, _ = shim({"answers": {"sw_run_snippet:edits-open-document": [cut]}})
    result = transport.run(None, route())
    assert result.complete and result.succeeded
    _check_wire_value(result.value("result"))


def test_a_job_text_with_a_negative_zero_is_sent_as_written():
    text = '{"schema":1,"job":"part.build","requestKey":"gj-zero","x":-0,"n":0}'
    assert tr.job_text(text) == text and tr.job_request_key(text) == "gj-zero"
    from gear_generator.jobs import service as sv
    data = sv.job_data(text)
    assert _negative_zero(data["x"]) and _whole(data["n"], 0) and _whole(data["schema"], 1)
