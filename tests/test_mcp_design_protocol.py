"""PLAN-MCP M5, design-time half: the stdio protocol and the tool definitions (no SolidWorks; Linux).

The server speaks MCP's subset by hand (§8 item 14): initialize, ping, tools/list, tools/call. These tests hold it to
what SW-Agent's bridge asks of a front end (SPEC/09 X4, X5): the envelope, one tool list that never changes, every
definition within the extension rules, and the SolidWorks tools of §1.2 neither listed nor simulated.
"""

import json
import os
import subprocess
import sys

import pytest

from gear_generator.mcp import live_config, live_server, live_tools, schemas, server, tools

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
GRANT = "0123456789abcdef" * 4


def request(srv, method, params=None, message_id=1):
    message = {"jsonrpc": "2.0", "id": message_id, "method": method}
    if params is not None:
        message["params"] = params
    return srv.handle(message)


def call(srv, name, arguments=None):
    return request(srv, "tools/call", {"name": name, "arguments": arguments or {}})


def ready():
    """A server that has answered initialize, as every client's first request is."""
    srv = server.Server()
    assert "result" in request(srv, "initialize", {"protocolVersion": "2025-06-18"}, message_id=0)
    return srv


def test_installed_cad_grant_is_scoped_to_one_routed_call(monkeypatch):
    class Transport:
        connected = False
        grant = None

        def start(self):
            self.connected = True

        def set_grant(self, grant):
            self.grant = grant

        def clear_grant(self):
            self.grant = None

    transport = Transport()
    capabilities = live_config.load(os.path.join(ROOT, "extension", "capabilities.json"), installed=True)
    srv = live_server.make(capabilities, lambda _: transport, installed=True)
    assert transport.connected
    request(srv, "initialize")

    def handler(live, session, arguments):
        assert live._granted(session).grant == GRANT
        return tools.ok("Test result", echoed=GRANT)

    monkeypatch.setitem(live_tools.HANDLERS, "gear_job", handler)
    routed = {"sessionLabel": "s-000000000001", "extension": {"id": "gear-generator"}}
    params = {"name": "gear_job", "arguments": {}, "_meta": {server.CALL_META: routed}}
    assert request(srv, "tools/call", params)["result"]["structuredContent"]["error"]["code"] == "no_grant"
    routed["grant"] = GRANT
    response = request(srv, "tools/call", params)["result"]["structuredContent"]
    assert response["ok"] and response["echoed"] == tools.WITHHELD
    assert transport.grant is None
    assert not srv.sessions[routed["sessionLabel"]].grant
    del routed["grant"]
    routed["sessionLabel"] = "s-000000000002"
    assert request(srv, "tools/call", params)["result"]["structuredContent"]["error"]["code"] == "no_grant"


def test_installed_cad_fails_startup_with_partial_bridge_environment(monkeypatch):
    for name in live_server.LAUNCH_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SW_AGENT_PIPE", "fake")
    with pytest.raises(live_config.CapabilityError, match="could not authenticate"):
        live_server.make(installed=True)


# -- the protocol ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("asked", list(server.PROTOCOL_VERSIONS))
def test_initialize_answers_a_supported_version_with_itself(asked):
    answer = request(server.Server(), "initialize", {"protocolVersion": asked, "capabilities": {}})
    result = answer["result"]
    assert answer["id"] == 1 and result["protocolVersion"] == asked
    assert result["capabilities"] == {"tools": {"listChanged": False}}
    assert result["serverInfo"]["name"] == "gear-generator"


def test_initialize_answers_an_unknown_version_with_the_newest():
    answer = request(server.Server(), "initialize", {"protocolVersion": "1999-01-01"})
    assert answer["result"]["protocolVersion"] == server.PROTOCOL_VERSIONS[-1]
    answer = request(server.Server(), "initialize", {})
    assert answer["result"]["protocolVersion"] == server.PROTOCOL_VERSIONS[-1]


def test_ping_answers_an_empty_result():
    assert request(server.Server(), "ping", message_id="p-1") == {"jsonrpc": "2.0", "id": "p-1", "result": {}}


def test_notifications_get_no_answer():
    srv = server.Server()
    for method in ("notifications/initialized", "notifications/cancelled", "notifications/anything"):
        assert srv.handle({"jsonrpc": "2.0", "method": method, "params": {"requestId": 3}}) is None


def test_an_unknown_method_is_method_not_found():
    answer = request(ready(), "resources/list")
    assert answer["error"]["code"] == server.METHOD_NOT_FOUND
    assert "resources/list" in answer["error"]["message"]


@pytest.mark.parametrize("line, code", [
    (b"{not json", server.PARSE_ERROR),
    (b'{"jsonrpc":"2.0","id":1,"method":"ping","params":{"x":NaN}}', server.PARSE_ERROR),
    (b"\xff\xfe", None),
    (b'[{"jsonrpc":"2.0","id":1,"method":"ping"}]', server.INVALID_REQUEST),
    (b'{"jsonrpc":"1.0","id":1,"method":"ping"}', server.INVALID_REQUEST),
    (b'{"jsonrpc":"2.0","id":1}', server.INVALID_REQUEST),
    (b'{"jsonrpc":"2.0","id":true,"method":"ping"}', server.INVALID_REQUEST),
    (b'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":[1]}', server.INVALID_PARAMS),
])
def test_a_bad_message_is_a_json_rpc_error(line, code):
    out = _Out()
    server.serve([line], out)
    answer = json.loads(out.text())
    assert "error" in answer and "result" not in answer
    assert answer["error"]["code"] == (code if code is not None else server.PARSE_ERROR)


def test_blank_lines_are_skipped():
    assert server.Server().handle_line(b"   \n") is None


def test_tools_list_is_the_design_tools_and_never_changes():
    srv = ready()
    first = request(srv, "tools/list")["result"]["tools"]
    names = [t["name"] for t in first]
    assert names == ["gear_describe", "gear_solve_pair", "gear_box_check", "gear_kinematics", "gear_box"]
    call(srv, "gear_box", {"action": "grant", "grant": GRANT})
    call(srv, "gear_box", {"action": "load", "box": {"shafts": [], "gears": [], "meshes": []}})
    assert request(srv, "tools/list")["result"]["tools"] == first


def test_no_solidworks_tool_is_listed_and_each_is_refused_by_its_phase():
    srv = ready()
    listed = {t["name"] for t in request(srv, "tools/list")["result"]["tools"]}
    assert listed.isdisjoint(schemas.LATER_TOOLS)
    assert set(schemas.LATER_TOOLS) == {"gear_make", "gear_save", "gear_assembly", "gear_place", "gear_mesh",
                                        "gear_selection", "gear_attach", "gear_check", "gear_discard"}
    for name, phase in schemas.LATER_TOOLS.items():
        answer = call(srv, name, {"id": "P"})
        assert answer["error"]["code"] == server.INVALID_PARAMS
        message = answer["error"]["message"]
        assert message.startswith(f"{name} is not offered by this server yet") and phase in message
        assert "Nothing was done." in message
    assert srv.session.box is None


def test_an_unknown_tool_and_a_malformed_call_are_invalid_params():
    srv = ready()
    assert call(srv, "gear_nothing")["error"]["code"] == server.INVALID_PARAMS
    answer = request(srv, "tools/call", {"arguments": {}})
    assert answer["error"]["code"] == server.INVALID_PARAMS
    answer = request(srv, "tools/call", {"name": "gear_box", "arguments": ["get"]})
    assert answer["error"]["code"] == server.INVALID_PARAMS


def test_a_tool_result_is_the_envelope_as_structured_content_and_as_its_one_text_block():
    srv = ready()
    good = call(srv, "gear_describe", {"module": 1.5, "teeth": 25, "faceWidthMm": 10})["result"]
    bad = call(srv, "gear_describe", {"module": 1.5, "teeth": 5, "faceWidthMm": 10})["result"]
    for result, is_error in ((good, False), (bad, True)):
        assert result["isError"] is is_error
        assert [block["type"] for block in result["content"]] == ["text"]
        assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    assert bad["structuredContent"]["error"]["code"] == "invalid_argument"


def test_arguments_that_break_the_schema_are_refused_with_every_reason_as_a_tool_error():
    srv = ready()
    result = call(srv, "gear_describe", {"module": "1.5", "teeth": 20.5, "colour": "red"})["result"]
    envelope = result["structuredContent"]
    assert result["isError"] and envelope["error"]["code"] == "invalid_argument"
    problems = envelope["problems"]
    assert "arguments.faceWidthMm is needed." in problems
    assert "arguments.module must be a number (got '1.5')." in problems
    assert "arguments.teeth must be a whole number (got 20.5)." in problems
    assert any(p.startswith("arguments has no field 'colour'") for p in problems)


# -- the envelope ----------------------------------------------------------------------------------------------------


def envelope_ok(envelope):
    """SW-Agent's rules for a front end's result (ExtensionToolPayload.Result)."""
    assert isinstance(envelope["ok"], bool)
    summary = envelope["summary"]
    assert isinstance(summary, str) and summary.strip() and "\n" not in summary and "\r" not in summary
    if not envelope["ok"]:
        assert isinstance(envelope["error"]["code"], str) and isinstance(envelope["error"]["message"], str)
    json.dumps(envelope, allow_nan=False)        # no NaN or infinity in what is returned


CALLS = [
    ("gear_describe", {"module": 1.5, "teeth": 25, "faceWidthMm": 10}),
    ("gear_describe", {"kind": "bevel", "module": 3, "teeth": 20, "faceWidthMm": 20}),
    ("gear_describe", {"kind": "helical", "module": 2, "teeth": 20, "faceWidthMm": 20, "helixAngleDeg": 15}),
    ("gear_solve_pair", {"centreDistanceMm": 60, "ratio": 3}),
    ("gear_solve_pair", {"centreDistanceMm": 1, "ratio": 3}),
    ("gear_solve_pair", {"mesh": "bevel", "ratio": 2}),
    ("gear_box_check", {}),
    ("gear_kinematics", {}),
    ("gear_box", {"action": "get"}),
    ("gear_box", {"action": "fromWorkbook", "path": "/mnt/c/Work/R.xlsx"}),
    ("gear_box", {"action": "grant", "grant": "short"}),
]


@pytest.mark.parametrize("name, arguments", CALLS)
def test_every_result_keeps_the_envelope(name, arguments):
    envelope = tools.call(tools.Session(), name, arguments)
    envelope_ok(envelope)


def test_a_fault_in_a_handler_is_an_envelope_not_a_traceback(monkeypatch):
    def broken(_session, _args):
        raise RuntimeError("deliberately")
    monkeypatch.setitem(tools.HANDLERS, "gear_box", broken)
    envelope = tools.call(tools.Session(), "gear_box", {"action": "get"})
    envelope_ok(envelope)
    assert envelope["error"] == {"code": "extension_failed",
                                 "message": "gear_box failed unexpectedly: RuntimeError: deliberately"}


def test_a_summary_is_one_short_line():
    assert tools.one_line("a\nb\r\n  c") == "a b c"
    assert tools.one_line("") == "Done."
    assert len(tools.one_line("x" * 5000)) == tools.MAX_SUMMARY


# -- the definitions -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tool", schemas.TOOLS, ids=lambda t: t["name"])
def test_each_definition_keeps_sw_agents_extension_rules(tool):
    assert tool["name"].startswith(schemas.PREFIX) and len(tool["name"]) <= schemas.MAX_NAME
    assert len(tool["description"]) < 2048 and tool["title"]
    annotations = tool["annotations"]
    assert "readOnlyHint" in annotations or "destructiveHint" in annotations
    assert tool["_meta"] == {"sw-agent/needsSolidWorks": False, "sw-agent/timeoutMinutes": 2,
                             "sw-agent/effects": "read-only"}
    schema = tool["inputSchema"]
    assert schema["type"] == "object" and schema["additionalProperties"] is False
    for sub in schemas.walk(schema):
        assert set(sub) <= schemas.KEYWORDS, sub
        assert set(sub.get("required", ())) <= set(sub.get("properties", {}))
        if sub.get("format") == "sw-path":
            assert sub["type"] == "string"


def test_the_tool_list_is_json_and_the_command_line_prints_it():
    text = json.dumps({"tools": schemas.TOOLS}, allow_nan=False)
    assert len(schemas.TOOLS) <= 32
    done = subprocess.run([sys.executable, "-m", "gear_generator.mcp", "--tools"], capture_output=True,
                          cwd=ROOT, env={**os.environ, "PYTHONPATH": SRC}, timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == json.loads(text)


@pytest.mark.parametrize("schema, value, problem", [
    ({"type": "integer"}, 3.0, None),
    ({"type": "integer"}, True, "x must be a whole number (got True)."),
    ({"type": "number"}, float("nan"), "x must be a finite number (got nan)."),
    ({"type": "string", "enum": ["a", "b"]}, "c", "x must be a, b (got 'c')."),
    ({"type": "string", "pattern": schemas.ID_PATTERN}, "P 1", "x may use letters, digits, _ and - only (got 'P 1')."),
    ({"type": "array", "items": {"type": "number"}, "minItems": 3}, [1, 2], "x must hold at least 3 items (got 2)."),
    ({"type": "integer", "minimum": 1, "maximum": 50}, 51, "x must be at most 50 (got 51)."),
    ({"anyOf": [{"type": "number"}, {"type": "string"}]}, "3:1", None),
    ({"anyOf": [{"type": "number"}, {"type": "string"}]}, [3], "x is not one of the forms it takes (got [3])."),
])
def test_the_check_reads_the_keywords_the_definitions_use(schema, value, problem):
    assert schemas.check(schema, value, "x") == ([] if problem is None else [problem])


def test_the_check_refuses_a_keyword_it_does_not_read():
    with pytest.raises(ValueError, match="oneOf"):
        schemas.check({"oneOf": []}, 1)


# -- over a real pipe ------------------------------------------------------------------------------------------------


class _Out:
    def __init__(self):
        self.chunks = []

    def write(self, data):
        self.chunks.append(data)

    def flush(self):
        pass

    def text(self):
        return b"".join(self.chunks).decode("utf-8")


def test_the_server_answers_a_session_over_stdio_and_writes_nothing_else():
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "gear_describe", "arguments": {"module": 1.5, "teeth": 25, "faceWidthMm": 10,
                                                            "partName": "Zahnrad Ø30"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "gear_make", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 5, "method": "ping"},
    ]
    stdin = "".join(json.dumps(m) + "\n" for m in lines).encode("utf-8")
    done = subprocess.run([sys.executable, "-m", "gear_generator.mcp"], input=stdin, capture_output=True,
                          cwd=ROOT, env={**os.environ, "PYTHONPATH": SRC}, timeout=120)
    assert done.returncode == 0, done.stderr
    answers = [json.loads(line) for line in done.stdout.decode("utf-8").splitlines()]
    assert [a["id"] for a in answers] == [1, 2, 3, 4, 5]
    assert answers[2]["result"]["structuredContent"]["stem"] == "Zahnrad Ø30"
    assert "error" in answers[3]
    assert done.stderr == b""


def test_what_is_written_is_ascii_so_any_text_can_be_written():
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "gear_describe", "arguments": {"module": 1.5, "teeth": 25, "faceWidthMm": 10,
                                                            "partName": "Zahnrad Ø30 × 2"}}},
    ]
    stdin = "".join(json.dumps(m, ensure_ascii=False) + "\n" for m in lines).encode("utf-8")
    done = subprocess.run([sys.executable, "-m", "gear_generator.mcp"], input=stdin, capture_output=True,
                          cwd=ROOT, env={**os.environ, "PYTHONPATH": SRC, "PYTHONIOENCODING": "cp1252"}, timeout=120)
    assert done.returncode == 0, done.stderr
    done.stdout.decode("ascii")
    answers = [json.loads(line) for line in done.stdout.decode("ascii").splitlines()]
    assert answers[1]["result"]["structuredContent"]["stem"] == "Zahnrad Ø30 × 2"


# -- review of 2026-12-01: a bad message never costs the server, nor the request its answer ---------------------------


def _session(messages, timeout=60, env=None):
    """Run the real server over a pipe; ``messages`` as dicts or raw lines. Returns (answers, stderr, exit status)."""
    stdin = b"".join((m if isinstance(m, bytes) else json.dumps(m).encode("utf-8")) + b"\n" for m in messages)
    done = subprocess.run([sys.executable, "-m", "gear_generator.mcp"], input=stdin, capture_output=True, cwd=ROOT,
                          env={**os.environ, "PYTHONPATH": SRC, **(env or {})}, timeout=timeout)
    return [json.loads(line) for line in done.stdout.decode("ascii").splitlines()], done.stderr, done.returncode


INIT = {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}
PING = {"jsonrpc": "2.0", "id": "after", "method": "ping"}


@pytest.mark.parametrize("line", [
    b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"gear_describe","arguments":{"module":1,'
    b'"teeth":20,"faceWidthMm":5,"partName":"\\ud800"}}}',
    b'{"jsonrpc":"2.0","id":1,"method":"\\udfff"}',
    b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"gear_box","arguments":{"action":"get",'
    b'"\\ud800":1}}}',
])
def test_a_lone_surrogate_is_refused_with_its_id_and_the_server_carries_on(line):
    answers, stderr, status = _session([INIT, line, PING])
    assert status == 0 and [a["id"] for a in answers] == [0, 1, "after"], stderr
    assert answers[1]["error"]["code"] == server.INVALID_REQUEST
    assert "lone surrogate" in answers[1]["error"]["message"]
    assert answers[2]["result"] == {}


def test_an_answer_holding_a_lone_surrogate_is_still_written():
    message = {"jsonrpc": "2.0", "id": 3, "result": {"text": "\ud800"}}
    assert json.loads(server.encode(message))["result"]["text"] == "\ud800"


def test_a_number_too_large_for_a_float_is_a_tool_error_with_its_id():
    huge = b"1" + b"0" * 400
    line = (b'{"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"gear_describe","arguments":{"module":'
            + huge + b',"teeth":' + huge + b',"faceWidthMm":5}}}')
    answers, stderr, _ = _session([INIT, line, PING])
    assert [a["id"] for a in answers] == [0, 7, "after"], stderr
    envelope = answers[1]["result"]["structuredContent"]
    assert envelope["error"]["code"] == "invalid_argument"
    assert "arguments.module is too large to be a number (got a whole number of 401 digits)." in envelope["problems"]
    assert "arguments.teeth is too large to be a number (got a whole number of 401 digits)." in envelope["problems"]


def test_a_fault_while_answering_keeps_the_requests_id(monkeypatch):
    srv = ready()

    def broken(*_args):
        raise RuntimeError("deliberately")
    monkeypatch.setattr(server.tools, "call", broken)
    answer = call(srv, "gear_box", {"action": "get"})
    assert answer["id"] == 1 and answer["error"]["code"] == server.INTERNAL_ERROR
    assert answer["error"]["message"] == "The server could not answer: RuntimeError."
    monkeypatch.setattr(server.schemas, "check", broken)
    monkeypatch.undo()
    monkeypatch.setattr(server.tools.schemas, "check", broken)
    envelope = call(srv, "gear_box", {"action": "get"})["result"]["structuredContent"]
    assert envelope["error"]["code"] == "extension_failed", "a fault in the check is the tool's own error"


def test_a_fault_while_answering_a_notification_writes_nothing(monkeypatch):
    srv = ready()
    monkeypatch.setattr(srv, "_answer", lambda message: 1 / 0)
    assert srv.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert srv.handle({"jsonrpc": "2.0", "id": "x", "method": "ping"})["id"] == "x"


@pytest.mark.parametrize("line, answer_id", [
    (b'{"jsonrpc":"2.0","id":4,"method":"ping","method":"tools/list"}', 4),
    (b'{"jsonrpc":"2.0","id":4,"id":5,"method":"ping"}', None),
    (b'{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"gear_box","arguments":{"action":"get",'
     b'"action":"dropGrant"}}}', 4),
])
def test_a_key_given_twice_is_refused_never_read_last_one_wins(line, answer_id):
    answer = ready().handle_line(line)
    assert answer["id"] == answer_id and answer["error"]["code"] == server.INVALID_REQUEST
    assert "given twice" in answer["error"]["message"]


def test_a_line_nested_too_deeply_is_a_parse_error_and_the_server_carries_on():
    answers, stderr, status = _session([INIT, b"[" * 100000 + b"]" * 100000, PING])
    assert status == 0 and [a["id"] for a in answers] == [0, None, "after"], stderr
    assert answers[1]["error"]["code"] == server.PARSE_ERROR


def test_the_server_stops_quietly_when_the_client_stops_reading():
    class Gone:
        def write(self, data):
            raise BrokenPipeError()

        def flush(self):
            pass
    assert server.serve([json.dumps(INIT).encode()], Gone()) == 0


# -- the lifecycle ----------------------------------------------------------------------------------------------------


def test_only_ping_is_answered_before_initialize():
    srv = server.Server()
    for method, params in (("tools/list", None), ("tools/call", {"name": "gear_box", "arguments": {"action": "get"}}),
                           ("resources/list", None)):
        answer = request(srv, method, params, message_id="early")
        assert answer["id"] == "early" and answer["error"]["code"] == server.INVALID_REQUEST
        assert answer["error"]["message"] == "Send initialize first: only ping is answered before it."
    assert request(srv, "ping")["result"] == {}
    assert srv.session.box is None and not srv.initialized
    assert srv.handle({"jsonrpc": "2.0", "method": "notifications/cancelled"}) is None


def test_a_second_initialize_is_refused_and_the_first_version_stands():
    srv = server.Server()
    assert request(srv, "initialize", {"protocolVersion": "2024-11-05"})["result"]["protocolVersion"] == "2024-11-05"
    again = request(srv, "initialize", {"protocolVersion": "2025-06-18"}, message_id=2)
    assert again["id"] == 2 and again["error"]["code"] == server.INVALID_REQUEST
    assert "2024-11-05" in again["error"]["message"] and srv.protocol_version == "2024-11-05"


def test_over_a_pipe_a_call_before_initialize_is_refused_with_its_id():
    early = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "gear_describe", "arguments": {"module": 1, "teeth": 20, "faceWidthMm": 5}}}
    answers, _, _ = _session([early, INIT, {**early, "id": 2}, {**INIT, "id": 3}])
    assert [a["id"] for a in answers] == [1, 0, 2, 3]
    assert "error" in answers[0] and "result" in answers[2] and "error" in answers[3]


# -- sessions under the bridge: one process, every agent session (SPEC/09 X5.1) ---------------------------------------


def _routed(srv, label, name, arguments, message_id=1):
    meta = {"sw-agent/call": {"sessionLabel": label, "client": "test", "caller": {"kind": "windows"}}}
    return request(srv, "tools/call", {"name": name, "arguments": arguments, "_meta": meta}, message_id=message_id)


def test_each_session_label_has_its_own_box_and_grant():
    srv = ready()
    a, b = "s-0123456789ab", "s-ba9876543210"
    box = {"shafts": [{"id": "S1", "pointMm": [0, 0, 0]}], "gears": [], "meshes": []}
    assert _routed(srv, a, "gear_box", {"action": "load", "box": box})["result"]["structuredContent"]["ok"]
    assert _routed(srv, a, "gear_box", {"action": "grant", "grant": GRANT})["result"]["structuredContent"]["ok"]
    other = _routed(srv, b, "gear_box", {"action": "get"})["result"]["structuredContent"]
    assert other["box"] is None and other["grantHeld"] is False
    own = _routed(srv, a, "gear_box", {"action": "get"})["result"]["structuredContent"]
    assert own["box"]["shafts"][0]["id"] == "S1" and own["grantHeld"] is True
    direct = call(srv, "gear_box", {"action": "get"})["result"]["structuredContent"]
    assert direct["box"] is None and direct["grantHeld"] is False, "a direct client is a session of its own"
    assert srv.sessions[a].grant == GRANT and srv.sessions[b].grant == "" and srv.session.grant == ""


@pytest.mark.parametrize("call_meta", [{}, {"sessionLabel": "s-XYZ"}, {"sessionLabel": 7}, "s-0123456789ab"])
def test_routing_metadata_naming_no_session_is_refused(call_meta):
    srv = ready()
    answer = request(srv, "tools/call", {"name": "gear_box", "arguments": {"action": "get"},
                                         "_meta": {"sw-agent/call": call_meta}})
    assert answer["error"]["code"] == server.INVALID_PARAMS and "sessionLabel" in answer["error"]["message"]


def test_the_sessions_kept_are_bounded_and_the_longest_unused_goes_first():
    srv = ready()
    labels = [f"s-{i:012x}" for i in range(server.MAX_SESSIONS + 1)]
    for label in labels:
        _routed(srv, label, "gear_box", {"action": "get"})
        if label == labels[1]:
            _routed(srv, labels[0], "gear_box", {"action": "get"})      # labels[0] used again: labels[1] is oldest
    assert len(srv.sessions) == server.MAX_SESSIONS
    assert labels[0] in srv.sessions and labels[1] not in srv.sessions


# -- no piece of a grant is ever written ------------------------------------------------------------------------------


def _pieces(text, grant=GRANT, size=8):
    return [grant[i:i + size] for i in range(len(grant) - size + 1) if grant[i:i + size] in text.lower()]


@pytest.mark.parametrize("name, arguments", [
    ("gear_box", {"action": GRANT}),
    ("gear_box", {"action": GRANT[:56]}),
    ("gear_box", {"action": "grant", "grant": [GRANT]}),
    ("gear_box", {"action": "get", GRANT: 1}),
    ("gear_box", {"action": "fromWorkbook", "path": GRANT}),
    ("gear_box", {"action": "fromWorkbook", "path": "C:\\Work\\" + GRANT + ".xls"}),
    ("gear_box", {"action": "fromWorkbook", "path": "/mnt/c/" + GRANT + ".xlsx"}),
    ("gear_kinematics", {"input": GRANT[:32]}),
    ("gear_kinematics", {"input": GRANT[:32] + "!"}),
    ("gear_solve_pair", {"ratio": {"g": GRANT}}),
    ("gear_solve_pair", {"ratio": GRANT[:30], "centreDistanceMm": 60}),
    ("gear_describe", {"module": 1, "teeth": 20, "faceWidthMm": 5, "kind": GRANT}),
    ("gear_describe", {"module": GRANT, "teeth": 20, "faceWidthMm": 5}),
])
def test_a_sentence_never_quotes_a_piece_of_a_grant_given_in_the_wrong_place(name, arguments):
    srv = ready()
    answer = call(srv, name, arguments)
    text = json.dumps(answer)
    assert _pieces(text) == [], text


@pytest.mark.parametrize("method, params", [
    (GRANT, None),
    ("tools/call", {"name": GRANT, "arguments": {}}),
])
def test_an_error_never_quotes_a_piece_of_a_grant(method, params):
    answer = request(ready(), method, params)
    assert "error" in answer and _pieces(json.dumps(answer)) == []


def test_a_held_grant_is_scrubbed_from_every_result_and_error():
    srv = ready()
    call(srv, "gear_box", {"action": "grant", "grant": GRANT})
    named = call(srv, "gear_describe", {"module": 1.5, "teeth": 20, "faceWidthMm": 10, "partName": GRANT})
    envelope = named["result"]["structuredContent"]
    assert envelope["ok"] and "[withheld]" in envelope["stem"]
    assert _pieces(json.dumps(named)) == []
    shifted = "x" + GRANT[3:20].upper() + "y"
    piece = call(srv, "gear_describe", {"module": 1.5, "teeth": 20, "faceWidthMm": 10, "partName": shifted})
    assert piece["result"]["structuredContent"]["stem"] == "x[withheld]y"
    unknown = request(srv, "x/" + GRANT[10:30], None, message_id=9)
    assert _pieces(json.dumps(unknown)) == []
    clean = call(srv, "gear_describe", {"module": 1.5, "teeth": 20, "faceWidthMm": 10, "partName": "fedcba9876543210"})
    assert clean["result"]["structuredContent"]["stem"] == "fedcba9876543210", "hex that is not the grant's stays"


def test_a_grant_held_by_another_session_is_scrubbed_too():
    srv = ready()
    _routed(srv, "s-0123456789ab", "gear_box", {"action": "grant", "grant": GRANT})
    other = _routed(srv, "s-ba9876543210", "gear_describe",
                    {"module": 1.5, "teeth": 20, "faceWidthMm": 10, "partName": "G" + GRANT[:40]})
    assert _pieces(json.dumps(other)) == []


# -- inputs that would hold the server ------------------------------------------------------------------------------


@pytest.mark.parametrize("name, arguments, problem", [
    ("gear_describe", {"module": 1, "teeth": 10 ** 9, "faceWidthMm": 5},
     f"arguments.teeth must be at most {schemas.MAX_TEETH} (got 1000000000)."),
    ("gear_describe", {"kind": "bevel", "module": 1, "teeth": 20, "mateTeeth": 10 ** 6, "faceWidthMm": 5},
     f"arguments.mateTeeth must be at most {schemas.MAX_TEETH} (got 1000000)."),
    ("gear_solve_pair", {"centreDistanceMm": 60, "ratio": 3, "maxTeeth": 10 ** 7, "series": "1+2+fine"},
     f"arguments.maxTeeth must be at most {schemas.MAX_TEETH} (got 10000000)."),
    ("gear_solve_pair", {"centreDistanceMm": 60, "ratio": 3, "minTeeth": 5000},
     f"arguments.minTeeth must be at most {schemas.MAX_TEETH} (got 5000)."),
    ("gear_box_check", {"box": {"shafts": [{"id": "S1", "pointMm": [0, 0, 0]}],
                                "gears": [{"id": "P", "shaft": "S1", "module": 1, "teeth": 10 ** 9, "faceWidthMm": 5}],
                                "meshes": []}},
     f"arguments.box.gears[0].teeth must be at most {schemas.MAX_TEETH} (got 1000000000)."),
])
def test_a_tooth_count_past_the_cap_is_refused_before_any_work(name, arguments, problem):
    envelope = tools.call(tools.Session(), name, arguments)
    assert not envelope["ok"] and problem in envelope["problems"]


def test_over_a_pipe_the_reviewers_hanging_calls_are_answered_at_once():
    calls = [{"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
             for i, (name, arguments) in enumerate([
                 ("gear_describe", {"module": 1, "teeth": 10 ** 9, "faceWidthMm": 5}),
                 ("gear_solve_pair", {"centreDistanceMm": 60, "ratio": 3, "maxTeeth": 10 ** 7, "series": "1+2+fine"}),
                 ("gear_solve_pair", {"mesh": "crossed", "centreDistanceMm": 60000, "ratio": 3,
                                      "maxTeeth": schemas.MAX_TEETH, "minTeeth": 5, "series": "1+2+fine"}),
                 ("gear_describe", {"module": 1, "teeth": schemas.MAX_TEETH, "faceWidthMm": 5}),
             ], start=1)]
    answers, stderr, _ = _session([INIT, *calls, PING], timeout=30)
    assert [a["id"] for a in answers] == [0, 1, 2, 3, 4, "after"], stderr
    assert [a["result"]["isError"] for a in answers[1:5]] == [True, True, False, False]


# -- the command line ---------------------------------------------------------------------------------------------


def test_the_tool_list_is_utf8_whatever_the_consoles_code_page():
    done = subprocess.run([sys.executable, "-m", "gear_generator.mcp", "--tools"], capture_output=True, cwd=ROOT,
                          env={**os.environ, "PYTHONPATH": SRC, "PYTHONIOENCODING": "cp1252"}, timeout=60)
    assert done.returncode == 0, done.stderr
    listed = json.loads(done.stdout.decode("utf-8"))
    assert listed == json.loads(json.dumps({"tools": schemas.TOOLS}))
    assert "×".encode("utf-8") in done.stdout


def test_the_command_line_runs_optimised():
    done = subprocess.run([sys.executable, "-OO", "-m", "gear_generator.mcp", "--help"], capture_output=True,
                          cwd=ROOT, env={**os.environ, "PYTHONPATH": SRC}, timeout=60)
    assert done.returncode == 0, done.stderr
    assert b"MCP server on stdio" in done.stdout
