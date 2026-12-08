"""The MCP server over stdio, with the standard library alone (PLAN-MCP § Context; §8 item 14: written by hand).

The subset is what SW-Agent's bridge asks of an extension's front end (SPEC/09 X5.2) and what a client registering the
server directly asks: ``initialize``, ``ping``, ``tools/list``, ``tools/call``, and the notifications
``notifications/initialized`` and ``notifications/cancelled``, which need no answer (every call here is answered
before the next is read, so there is nothing to cancel). Messages are JSON-RPC 2.0, one per line, UTF-8, as MCP's stdio
transport has them; nothing but messages is written to stdout, and what is written is ASCII (``\\uXXXX`` escapes), so
no text a caller sent can stop a line being written.

**The lifecycle.** Before ``initialize`` has been answered only ``ping`` is; a second ``initialize`` is refused and the
version first agreed stands. **One request, one answer:** a request that cannot be answered for any reason (a fault of
the server's included) gets a JSON-RPC error carrying its own id, so no client waits on an id that never comes back. A
line that is not JSON, holds a key twice, or holds text that is not Unicode (a lone surrogate) is refused, with the
request's id when it can be read.

**Sessions.** Registered directly, the server has one client and one :class:`tools.Session`. Under SW-Agent's bridge one
process serves every agent session (SPEC/09 X5.1), and each routed call says whose it is in
``params._meta["sw-agent/call"].sessionLabel``; each label gets its own session, so one chat's box and grant are never
another's. Every result and error is scrubbed of every grant a session holds before it is written (:func:`tools.scrub`).

``tools/list`` offers the design-time tools (:data:`schemas.TOOLS`) and, when the server runs with ``--live``, the live
SolidWorks tools after them (:mod:`.live_schemas`); the list never changes in a process (SPEC/09 X5.2: an extension's
tools are fixed for its version). A call to a SolidWorks tool of PLAN-MCP §1.2 that is not offered is a JSON-RPC error
saying why (:data:`schemas.LATER_TOOLS`, or the live registry's refusal), as for any tool the list does not hold:
nothing is simulated. A tool's result is SW-Agent's envelope (:mod:`.tools`) as ``structuredContent``, the same JSON
as the one text block, and ``isError`` when it is not ok.
"""

from __future__ import annotations

import json
import re
import sys
from collections import OrderedDict
from typing import Any, BinaryIO, Dict, Iterable, List, Optional

from .. import __version__
from . import schemas, tools

# What the bridge's MCP SDK negotiates (SW-Agent src/SwAgent.Shim/McpProtocolVersions.cs), oldest first. A client asking
# for one of them gets it; any other request gets the newest, as the SDK answers.
PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
SERVER_INFO = {"name": "gear-generator", "title": "Gear Generator", "version": __version__}
INSTRUCTIONS = (
    "Gear tools: work out gears, solve pairs, and check a gearbox design held as the session's box. Millimetres and "
    "degrees, units in field names. The server makes no design decision and applies no fix. Building in SolidWorks "
    "(gear_make, gear_place, gear_mesh …) is not offered yet: it comes through SW-Agent's worker in a later phase.")

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

CALL_META = "sw-agent/call"                     # SPEC/09 X5.3: what the bridge sends with a routed call
SESSION_LABEL = re.compile(r"s-[0-9a-f]{12}")   # DESIGN §6.3: "s-" and twelve hex digits
MAX_SESSIONS = 64                               # labelled sessions kept; the one used longest ago goes first


def negotiate(requested: Any) -> str:
    return requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[-1]


def _error(message_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "error": {"code": code, "message": message}}


def _result(message_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "result": result}


class Refused(ValueError):
    """A line that is JSON but not a message this server reads, with the request's id when it could be read."""

    def __init__(self, message: str, message_id: Any = None) -> None:
        super().__init__(message)
        self.message_id = message_id


def _readable_id(message_id: Any) -> Any:
    """A request's id when it is one an answer can carry (a string or an integer), else None."""
    if isinstance(message_id, bool) or not isinstance(message_id, (str, int)):
        return None
    return message_id


def _has_surrogate(value: Any) -> bool:
    if isinstance(value, str):
        return any(0xD800 <= ord(c) <= 0xDFFF for c in value)
    if isinstance(value, dict):
        return any(_has_surrogate(k) or _has_surrogate(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_surrogate(v) for v in value)
    return False


def _strict_json(text: str) -> Any:
    """The line's message. Raises ValueError for text that is not JSON or holds NaN or an infinity, and
    :class:`Refused` for a key given twice in one object (the last would win unseen) or a lone surrogate."""
    def refuse(name: str) -> Any:
        raise ValueError(f"{name} is not a JSON number")
    twice: List[Any] = []

    def pairs(items: List[Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for key, value in items:
            if key in out:
                twice.append((out, key))
            out[key] = value
        return out
    message = json.loads(text, parse_constant=refuse, object_pairs_hook=pairs)
    top_id = None
    if isinstance(message, dict):
        id_twice = any(holder is message and key == "id" for holder, key in twice)
        top_id = None if id_twice or _has_surrogate(message.get("id")) else _readable_id(message.get("id"))
    if twice:
        raise Refused("A key is given twice in one object; give each once.", top_id)
    if _has_surrogate(message):
        raise Refused("The message holds text that is not Unicode (a lone surrogate).", top_id)
    return message


def tool_result(envelope: Dict[str, Any]) -> Dict[str, Any]:
    """A tool's envelope as an MCP ``CallToolResult``."""
    text = json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))
    return {"content": [{"type": "text", "text": text}], "structuredContent": envelope,
            "isError": not envelope.get("ok", False)}


class Server:
    """One stdio connection: the protocol version agreed at ``initialize`` (``""`` until then), the session of a
    client registered directly (:attr:`session`), and one session per agent session the bridge names
    (:meth:`session_for`).

    ``live`` is the registry of the live SolidWorks tools (``live_server.make``, run with ``--live``): its ``tools``
    are listed after the design tools, its ``call`` answers them, and its ``refusal`` says why a SolidWorks tool it
    does not offer is refused. Without it the server is the design-time server, unchanged."""

    def __init__(self, session: Optional[tools.Session] = None, live: Any = None,
                 instructions: str = INSTRUCTIONS, *, installed: bool = False) -> None:
        self.session = session or tools.Session()
        self.sessions: "OrderedDict[str, tools.Session]" = OrderedDict()
        self.protocol_version = ""
        self.live = live
        self.instructions = instructions
        self.installed = installed
        design_tools = schemas.installed_tools() if installed else list(schemas.TOOLS)
        self.tools = design_tools + (list(live.tools) if live is not None else [])

    @property
    def initialized(self) -> bool:
        return bool(self.protocol_version)

    def session_for(self, params: Dict[str, Any]) -> tools.Session:
        """The session a call belongs to: the bridge's ``sessionLabel`` when the call carries
        ``_meta["sw-agent/call"]``, else the directly registered client's. Raises :class:`Refused` for routing
        metadata that names no session."""
        meta = params.get("_meta")
        routed = meta.get(CALL_META) if isinstance(meta, dict) else None
        if routed is None and not self.installed:
            return self.session
        label = routed.get("sessionLabel") if isinstance(routed, dict) else None
        if not isinstance(label, str) or not SESSION_LABEL.fullmatch(label):
            raise Refused(f"_meta[{CALL_META!r}] names no session: its sessionLabel must be s- and twelve hexadecimal "
                          "digits.")
        held = self.sessions.get(label)
        if held is None:
            held = tools.Session(local=self.session.local, read_book=self.session.read_book, clock=self.session.clock)
            self.sessions[label] = held
            while len(self.sessions) > MAX_SESSIONS:
                self.sessions.popitem(last=False)
        self.sessions.move_to_end(label)
        return held

    def grants(self) -> List[str]:
        """Every grant a session of this process holds, to scrub from what is written."""
        return [s.grant for s in [self.session, *self.sessions.values()] if s.grant]

    def handle(self, message: Any) -> Optional[Dict[str, Any]]:
        """The answer to one parsed message, or None for a notification. Never raises: a fault while answering a
        request is an internal error carrying the request's id."""
        try:
            answer = self._answer(message)
        except Exception as exc:  # noqa: BLE001 - the connection outlives one bad message
            print(f"gear-generator mcp: {type(exc).__name__} while answering a message", file=sys.stderr)
            if isinstance(message, dict) and "id" not in message:
                return None
            message_id = _readable_id(message.get("id")) if isinstance(message, dict) else None
            answer = _error(message_id, INTERNAL_ERROR, f"The server could not answer: {type(exc).__name__}.")
        if answer is not None and "error" in answer:
            answer["error"]["message"] = tools.scrub(answer["error"]["message"], self.grants())
        return answer

    def _answer(self, message: Any) -> Optional[Dict[str, Any]]:
        if isinstance(message, list):
            return _error(None, INVALID_REQUEST, "Batches are not supported; send one message per line.")
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"),
                                                                                                str):
            message_id = message.get("id") if isinstance(message, dict) else None
            return _error(message_id, INVALID_REQUEST, "A message is a JSON-RPC 2.0 object with a method.")
        method = message["method"]
        if "id" not in message:
            return None                 # notifications/initialized, notifications/cancelled and any other: no answer
        message_id = message["id"]
        if not isinstance(message_id, (str, int)) or isinstance(message_id, bool):
            return _error(None, INVALID_REQUEST, "A request's id is a string or an integer.")
        params = message.get("params", {})
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return _error(message_id, INVALID_PARAMS, "params must be an object.")
        if method == "initialize":
            if self.initialized:
                return _error(message_id, INVALID_REQUEST, "The connection is initialized already, at protocol "
                                                           f"version {self.protocol_version}; initialize once.")
            self.protocol_version = negotiate(params.get("protocolVersion"))
            return _result(message_id, {"protocolVersion": self.protocol_version,
                                        "capabilities": {"tools": {"listChanged": False}},
                                        "serverInfo": dict(SERVER_INFO), "instructions": self.instructions})
        if method == "ping":
            return _result(message_id, {})
        if not self.initialized:
            return _error(message_id, INVALID_REQUEST, "Send initialize first: only ping is answered before it.")
        if method == "tools/list":
            return _result(message_id, {"tools": self.tools})
        if method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments", {})
            if arguments is None:
                arguments = {}
            if not isinstance(name, str):
                return _error(message_id, INVALID_PARAMS, "tools/call needs the tool's name.")
            try:
                session = self.session_for(params)
            except Refused as exc:
                return _error(message_id, INVALID_PARAMS, str(exc))
            if self.live is not None and self.live.handles(name):
                if not isinstance(arguments, dict):
                    return _error(message_id, INVALID_PARAMS, "A tool's arguments are an object.")
                if not self.installed:
                    return self._tool_answer(message_id, self.live.call(session, name, arguments))
                routed = params["_meta"][CALL_META]
                grant = routed.get("grant")
                extension = routed.get("extension")
                if not isinstance(grant, str) or not tools.GRANT.fullmatch(grant) or (
                    not isinstance(extension, dict) or extension.get("id") != self.live.capabilities.service.extension
                ):
                    return self._tool_answer(message_id, tools.failed(
                        "no_grant", "SW-Agent must supply authorization for this CAD call."))
                session.hold_grant(grant, minutes=150)
                try:
                    return self._tool_answer(message_id, self.live.call(session, name, arguments))
                finally:
                    session.drop_grant()
                    self.live.clear_call_grant()
            if self.live is not None and self.live.refusal(name):
                return _error(message_id, INVALID_PARAMS, self.live.refusal(name))
            if name in schemas.LATER_TOOLS:
                return _error(message_id, INVALID_PARAMS, schemas.later_sentence(name))
            if name not in schemas.BY_NAME:
                return _error(message_id, INVALID_PARAMS,
                              f"There is no tool {schemas.shown(name)}; tools/list says which there are.")
            if not isinstance(arguments, dict):
                return _error(message_id, INVALID_PARAMS, "A tool's arguments are an object.")
            if self.installed and name == "gear_box" and (
                arguments.get("action") not in schemas.BOX_DESIGN_ACTIONS or {"grant", "minutes"} & arguments.keys()
            ):
                return _error(message_id, INVALID_PARAMS, "The installed box takes get, load, or fromWorkbook.")
            result = tools.call(session, name, arguments)
            if self.installed and name == "gear_box":
                result.pop("grantHeld", None)
            return self._tool_answer(message_id, result)
        return _error(message_id, METHOD_NOT_FOUND, f"This server does not answer {schemas.shown(method)}.")

    def _tool_answer(self, message_id: Any, envelope: Dict[str, Any]) -> Dict[str, Any]:
        """A tool's envelope as the answer, scrubbed of every grant this process holds."""
        return _result(message_id, tool_result(tools.scrub(envelope, self.grants())))

    def handle_line(self, line: bytes) -> Optional[Dict[str, Any]]:
        """The answer to one line of input, or None for a notification or a blank line."""
        text = line.decode("utf-8", errors="strict").strip() if isinstance(line, bytes) else str(line).strip()
        if not text:
            return None
        try:
            message = _strict_json(text)
        except Refused as exc:
            return _error(exc.message_id, INVALID_REQUEST, str(exc))
        except RecursionError:
            return _error(None, PARSE_ERROR, "The line is not JSON this server reads: it is nested too deeply.")
        except ValueError as exc:
            return _error(None, PARSE_ERROR, f"The line is not JSON: {exc}")
        return self.handle(message)


def encode(message: Dict[str, Any]) -> bytes:
    """One message as the line written: ASCII JSON, so any text in it (a lone surrogate included) can be written."""
    return (json.dumps(message, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + "\n").encode("ascii")


def write(out: BinaryIO, message: Dict[str, Any]) -> None:
    out.write(encode(message))
    out.flush()


def serve(lines: Iterable[bytes], out: BinaryIO, server: Optional[Server] = None) -> int:
    """Answer every message until the input ends or the client stops reading. Returns the exit status, 0. A fault
    anywhere in answering one line is that line's error, with its request's id when the line gave one: the server
    carries on."""
    server = server or Server()
    for line in lines:
        try:
            answer = server.handle_line(line)
        except UnicodeDecodeError:
            answer = _error(None, PARSE_ERROR, "The line is not UTF-8.")
        except Exception as exc:  # noqa: BLE001 - the connection outlives one bad message
            print(f"gear-generator mcp: {type(exc).__name__} while answering a message", file=sys.stderr)
            answer = _error(None, INTERNAL_ERROR, f"The server could not answer: {type(exc).__name__}.")
        if answer is None:
            continue
        try:
            data = encode(answer)
        except Exception as exc:  # noqa: BLE001 - an answer that cannot be written is still answered
            print(f"gear-generator mcp: {type(exc).__name__} while writing an answer", file=sys.stderr)
            data = encode(_error(_readable_id(answer.get("id")), INTERNAL_ERROR,
                                 f"The server could not write its answer: {type(exc).__name__}."))
        try:
            out.write(data)
            out.flush()
        except OSError:
            return 0                    # the client has gone (a broken pipe): nothing more can be answered
    return 0
