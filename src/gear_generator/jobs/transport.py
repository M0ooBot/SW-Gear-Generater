r"""How a gear job reaches SW-Agent's worker and how its answer comes back (docs/PLAN-MCP.md §2.6).

One interface, whatever carries the job: ``run(job, route)`` submits it and waits for its settled result, ``poll(id)``
reads a job or change once, ``cancel(id)`` asks SW-Agent to cancel one. ``ServiceTransport`` (Option B, from M1) is in
:mod:`gear_generator.jobs.service` and is importable from here too. ``ShimTransport`` (Option A) starts SW-Agent's
shim (``SwAgent.Shim.exe --caller windows``) as a subprocess and is an MCP client of it over stdio, so the job runs as
``sw_run_snippet`` with the trial's C# as ``code`` and the job as the one string parameter ``job``. It is the
transport of phase 0 and of single-call C# probes; it changes nothing in SW-Agent and speaks only the shim's published
tools (``src/Shared/mcp-tools.json``): ``sw_status``, ``sw_run_snippet``, ``sw_change``, ``sw_cancel`` and, on a
caller's explicit request, ``sw_cleanup_change``.

What it promises, because a gear job is a write:

* **A submission is sent once.** Every agent-v1 write carries a ``requestKey``: the job's own ``requestKey`` when the
  job has one, so SW-Agent holds the change under the key the job names (PLAN-MCP §2.5). A key this transport has
  sent is never sent again by ``run``. When the answer to a submission never came (``AcknowledgementLost``), the only way to ask
  again is ``recover(key)``, which sends the *identical* request with the same key, as SW-Agent's ``requestKey``
  contract asks (SPEC/06 §2), and only when the attached bridge advertises ``writeCapabilities.requestKey``.
* **Pending is not success.** A ``{pending: true, id}`` answer (``ok`` is true on it) is polled through
  ``sw_change`` until it settles or the caller's deadline passes, which raises ``StillPending`` with the id. A job
  SolidWorks holds behind a modal box raises ``DialogHeld`` (SW-Agent never answers a dialog, and nor does this).
* **A cut result is not the result.** ``truncated: true`` is read from its ``fullResultPath``; when that file is
  missing or unreadable, ``TruncatedResult`` is raised.
* **A read names its document.** A read-only snippet goes to SW-Agent only with explicit ``targets`` (SW-Agent's
  ``SnippetRequest.Parse`` refuses one without); a route never falls back to the active document.
* **No cleanup of its own.** It never closes a document or removes what a change made. ``cleanup`` exists only to
  pass a caller's explicit request to ``sw_cleanup_change``, which the user confirms in SW-Agent's tray.

The transport imports no COM. It reads one kind of file, a ``fullResultPath`` SW-Agent names, and writes none.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from queue import Empty, Queue
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

# What the shim and the bridge allow (SW-Agent src/Shared/mcp-tools.json and the sources named). SW-Agent holds a
# string to its maxLength by .NET's string.Length (ToolArguments), so each length here is in UTF-16 code units: a
# character outside the Basic Multilingual Plane counts two.
MAX_CODE_CHARACTERS = 65_536            # sw_run_snippet code maxLength; VerifiedScriptRequest.MaxCodeLength
MAX_PURPOSE_CHARACTERS = 4_096          # sw_run_snippet purpose maxLength; SnippetRequest.Parse
MAX_TARGET_CHARACTERS = 32_767          # sw_run_snippet targets item maxLength
MAX_REQUEST_KEY = 128                   # sw_run_snippet requestKey maxLength
# PLAN-MCP §2.3's own bound on a job, chosen under SW-Agent's 256 KiB service frame (ServiceProtocol.MaxFrameBytes) so
# the same job fits a service submission later. The shim route itself takes a 16 MiB line (LocalServer.MaxLineBytes).
MAX_JOB_BYTES = 192 * 1024
# What sw_change and sw_cancel take: a call id (JobId, "j_" and a 26-character ULID) or a durable change id ("c_" and
# the same ULID). sw_cleanup_change takes a change id and one "artifact:" reference with a GUID in "N" form
# (ToolDispatcher, AgentCleanupRequest.Validate).
CALL_ID = re.compile(r"[jc]_[0-7][0-9A-HJKMNP-TV-Z]{25}")
CHANGE_ID = re.compile(r"c_[0-7][0-9A-HJKMNP-TV-Z]{25}")
ARTIFACT_REF = re.compile(r"artifact:[0-9A-Fa-f]{32}")
# params.preferences on agent-v1 isolated part creation: at most one name, from this list
# (AgentWriteRequest.ValidatePreferences, InputDimensionPreference).
CREATED_PART_PREFERENCES = ("swInputDimValOnCreate",)
# The Kit that carries Kit.Batch(ModelDoc2) for the created part and Kit.Prefs.With under the route's journal
# (SW-Agent 52d8981, SwAgentKitVersion 0.9.0). A job that uses either needs a worker on this Kit or later.
MIN_SCOPED_KIT = (0, 9, 0)
RESERVED_PARAMS = frozenset({"targets", "output"})
EFFECTS = ("read-only", "edits-open-document", "writes-new-files", "modifies-models")
NEW_DOCUMENTS = ("part", "assembly", "drawing")
RECOVERY_POLICIES = ("agent-managed", "verified-only")
PROTOCOL_VERSION = "2025-06-18"         # one of SwAgent.Shim McpProtocolVersions.Supported
SUPPORTED_PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
REQUIRED_TOOLS = ("sw_status", "sw_run_snippet", "sw_change", "sw_cancel")
CHANGE_WAIT_MAX = 300                   # sw_change waitSeconds maximum
JOB_PARAM = "job"


# --------------------------------------------------------------------------------------------------- errors

class TransportError(Exception):
    """Something between this process and SW-Agent's answer went wrong. The message is a full sentence."""


class ShimUnavailable(TransportError):
    """The shim could not be started, or it exited or closed its output while a request was open."""


class ShimProtocolError(TransportError):
    """The shim answered something that is not the MCP this transport speaks, or a JSON-RPC error."""


class ShimTimeout(TransportError):
    """No answer to a request before its deadline. The request may still be running in SW-Agent."""

    def __init__(self, message: str, *, method: str, request_id: int):
        super().__init__(message)
        self.method = method
        self.request_id = request_id


class AcknowledgementLost(TransportError):
    """A write was sent and its answer never came: it may have run. Ask again only through ``recover(key)``."""

    def __init__(self, message: str, *, request_key: str):
        super().__init__(message)
        self.request_key = request_key


class StillPending(TransportError):
    """The job had not settled when the caller's deadline passed. ``job_id`` polls it; ``payload`` is the last answer."""

    def __init__(self, message: str, *, job_id: str, payload: Mapping[str, Any]):
        super().__init__(message)
        self.job_id = job_id
        self.payload = dict(payload)


class DialogHeld(StillPending):
    """SolidWorks is showing a modal box and the job waits on it; SW-Agent never answers it, and nor does this."""

    @property
    def dialog(self) -> Mapping[str, Any]:
        return self.payload.get("dialog") or {}


class TruncatedResult(TransportError):
    """SW-Agent cut the result and the whole of it could not be read; the cut text is never taken as the result.

    The cut answer is still SW-Agent's receipt: ``ResultCut`` leaves out only bulk, and keeps every receipt field (the
    error, ``changeId``, ``actDispatched``, ``retainedArtifacts``, ``artifacts``, ``document``). So ``payload`` holds
    the cut answer as it came, ``job_id`` the job to poll, ``change_id`` the change to clean up after and
    ``request_key`` the key it was sent under, when known; never the grant, which no answer carries."""

    def __init__(self, message: str, *, job_id: Optional[str] = None, request_key: Optional[str] = None,
                 change_id: Optional[str] = None, payload: Optional[Mapping[str, Any]] = None):
        super().__init__(message)
        self.job_id = job_id
        self.request_key = request_key
        self.change_id = change_id
        self.payload = dict(payload) if payload is not None else None


class DuplicateSubmission(TransportError):
    """A request key this transport already sent was given to ``run`` again."""


class NotAdmitted(TransportError):
    """The attached SolidWorks or worker does not offer the route the job needs; ``reasons`` lists each sentence."""

    def __init__(self, reasons: Sequence[str]):
        super().__init__(" ".join(reasons))
        self.reasons = tuple(reasons)


# --------------------------------------------------------------------------------------------------- data

@dataclass(frozen=True)
class SnippetRoute:
    """The ``sw_run_snippet`` request that carries a job (Option A): everything but the job itself.

    The defaults are the isolated part creation route PLAN-MCP's phase 0 uses: ``newDocument: "part"``,
    ``effects: "edits-open-document"``, agent-v1, agent-managed. ``params`` are named primitives or string arrays
    (SW-Agent's ``SnippetRequest.Bind``); the job goes in as the string parameter ``job``.
    """

    code: str
    purpose: str
    effects: str = "edits-open-document"
    new_document: Optional[str] = "part"
    write_contract: Optional[str] = "agent-v1"
    recovery_policy: Optional[str] = "agent-managed"
    params: Mapping[str, Any] = field(default_factory=dict)
    targets: Sequence[str] = ()
    timeout_minutes: Optional[int] = None
    request_key: Optional[str] = None

    def arguments(self, job: Any = None, *, request_key: Optional[str] = None) -> dict:
        """The tool call's arguments, checked against what the bridge accepts. Raises ``ValueError``.

        A job carrying a ``requestKey`` lends it to the submission; a different key named beside it is refused, since
        SW-Agent would then hold the change under a key the job does not name.
        """
        if not isinstance(self.code, str) or not self.code.strip():
            raise ValueError("The snippet has no code.")
        if utf16_units(self.code) > MAX_CODE_CHARACTERS:
            raise ValueError(f"The snippet is {utf16_units(self.code)} UTF-16 code units, over SW-Agent's "
                             f"{MAX_CODE_CHARACTERS}.")
        if not isinstance(self.purpose, str) or not self.purpose.strip():
            raise ValueError("A snippet needs a purpose: SW-Agent shows it with the change.")
        if utf16_units(self.purpose) > MAX_PURPOSE_CHARACTERS:
            raise ValueError(f"The purpose is over SW-Agent's {MAX_PURPOSE_CHARACTERS} UTF-16 code units.")
        if self.effects not in EFFECTS:
            raise ValueError(f"effects must be one of {', '.join(EFFECTS)}, not {self.effects!r}.")
        if self.new_document is not None and self.new_document not in NEW_DOCUMENTS:
            raise ValueError(f"newDocument must be one of {', '.join(NEW_DOCUMENTS)}, not {self.new_document!r}.")
        if self.new_document is not None and self.effects != "edits-open-document":
            raise ValueError("newDocument is only for effects \"edits-open-document\".")
        targets = list(self.targets)
        for target in targets:
            if not isinstance(target, str) or not target.strip() or _has_control(target):
                raise ValueError("Every target is a nonblank string with no control characters.")
            if utf16_units(target) > MAX_TARGET_CHARACTERS:
                raise ValueError(f"A target is over SW-Agent's {MAX_TARGET_CHARACTERS} UTF-16 code units.")
        if self.new_document is not None and targets:
            raise ValueError("A new document is made with no targets: SW-Agent's gate makes it.")
        read_only = self.effects == "read-only"
        if read_only and not targets:
            raise ValueError("A read-only snippet names at least one explicit target (a model path or doc:Title); "
                             "SW-Agent refuses one without.")
        if read_only and self.write_contract is not None:
            raise ValueError("A read-only snippet carries no writeContract.")
        if self.write_contract is not None and self.new_document is None and not targets:
            raise ValueError("An agent-v1 write names explicit targets or newDocument.")
        arguments: dict = {"code": self.code, "purpose": self.purpose, "effects": self.effects}
        if targets:
            arguments["targets"] = targets
        if self.new_document is not None:
            arguments["newDocument"] = self.new_document
        params = _checked_params(self.params)
        if "preferences" in params:
            names = params["preferences"]
            if self.write_contract is None or self.new_document != "part":
                raise ValueError("params.preferences belongs to agent-v1 isolated part creation only.")
            if not isinstance(names, list) or len(names) > 1 or any(n not in CREATED_PART_PREFERENCES for n in names):
                raise ValueError(f"params.preferences lists at most one of {', '.join(CREATED_PART_PREFERENCES)}.")
        job_key = None
        if job is not None:
            if JOB_PARAM in params:
                raise ValueError(f"The route's params already hold {JOB_PARAM!r}; the job goes there.")
            params[JOB_PARAM] = job_text(job)
            job_key = job_request_key(params[JOB_PARAM])
        if params:
            arguments["params"] = params
        key = request_key if request_key is not None else self.request_key
        if self.write_contract is not None:
            if self.write_contract != "agent-v1":
                raise ValueError(f"writeContract must be \"agent-v1\", not {self.write_contract!r}.")
            if self.recovery_policy not in RECOVERY_POLICIES:
                raise ValueError("agent-v1 needs a recoveryPolicy: agent-managed or verified-only.")
            if job_key is not None:
                if key is not None and key != job_key:
                    raise ValueError(f"The request key {key!r} is not the job's requestKey {job_key!r}; the change "
                                     "is held under the key the job names.")
                key = job_key
            arguments["writeContract"] = self.write_contract
            arguments["recoveryPolicy"] = self.recovery_policy
            arguments["requestKey"] = _checked_key(key if key is not None else new_request_key())
        elif self.recovery_policy is not None or key is not None:
            raise ValueError("recoveryPolicy and requestKey belong to writeContract \"agent-v1\".")
        if self.timeout_minutes is not None:
            if isinstance(self.timeout_minutes, bool) or not isinstance(self.timeout_minutes, int) \
                    or not 1 <= self.timeout_minutes <= 120:
                raise ValueError("timeoutMinutes is a whole number from 1 to 120.")
            arguments["timeoutMinutes"] = self.timeout_minutes
        return arguments


def is_tool_result(value: Any) -> bool:
    """Whether a ``fullResultPath`` file holds a whole tool result rather than the worker's value. Every SW-Agent tool
    result has ``ok`` and ``summary``; ``ok`` alone does not tell them apart, because a gear job's own result has
    ``ok`` too (and no ``summary``)."""
    return isinstance(value, Mapping) and isinstance(value.get("ok"), bool) and isinstance(value.get("summary"), str)


@dataclass(frozen=True)
class ToolResult:
    """One tool answer from SW-Agent: ``payload`` as it came, and ``full``, the parsed ``fullResultPath``, when cut."""

    tool: str
    payload: Mapping[str, Any]
    full: Any = None

    @property
    def ok(self) -> bool:
        return self.payload.get("ok") is True

    @property
    def pending(self) -> bool:
        return self.payload.get("pending") is True

    @property
    def truncated(self) -> bool:
        return self.payload.get("truncated") is True

    @property
    def complete(self) -> bool:
        """Whether the whole result is in hand: not cut, or cut and its file read."""
        return not self.truncated or self.full is not None

    @property
    def succeeded(self) -> bool:
        """Settled, complete and ok. A pending answer is ``ok`` on the wire and is not success."""
        return self.ok and not self.pending and self.complete

    @property
    def error_code(self) -> Optional[str]:
        error = self.payload.get("error")
        return error.get("code") if isinstance(error, Mapping) else None

    @property
    def error_message(self) -> Optional[str]:
        error = self.payload.get("error")
        return error.get("message") if isinstance(error, Mapping) else None

    @property
    def change_id(self) -> Optional[str]:
        value = self.payload.get("changeId")
        return value if isinstance(value, str) and value else None

    def whole(self) -> Mapping[str, Any]:
        """The whole result: the payload when it was not cut, the file when the file is the whole tool result.

        SW-Agent's file is either the whole tool result (``ResultCut``) or the worker's whole value
        (``JobResults``); in the second case there is no whole result object, and ``value`` reads the field.
        """
        if not self.truncated:
            return self.payload
        if is_tool_result(self.full):
            return self.full
        raise TruncatedResult("The result was cut and its file holds a value, not the whole result; read it by field.",
                              change_id=self.change_id, payload=self.payload)

    def value(self, name: str) -> Any:
        """A field of the result (a snippet's ``result``, a query's ``value``), whole even when the answer was cut."""
        if not self.truncated:
            return self.payload.get(name)
        if self.full is None:
            raise TruncatedResult(f"The result was cut and its whole {name!r} was not read.", change_id=self.change_id,
                                  payload=self.payload)
        if is_tool_result(self.full):
            return self.full.get(name)
        return self.full


@dataclass(frozen=True)
class Admission:
    """What ``sw_status`` said about the attached SolidWorks and the part creation route, when it was admitted."""

    revision: str
    pid: Optional[int]
    worker_generation: Optional[str]
    qualification: str                  # "verified", "unverified-revision" or "revision-independent"
    verified_on: tuple
    preferences: tuple                  # application toggles the route lets Kit.Prefs.With change
    request_key: bool                   # writeCapabilities.requestKey
    batch: bool = False                 # isolatedPartCreation.batch: Kit.Batch(ctx.Document) is journaled
    kit: Optional[str] = None           # versions.kit, the worker's Kit

    def as_dict(self) -> dict:
        return {"revision": self.revision, "pid": self.pid, "workerGeneration": self.worker_generation,
                "qualification": self.qualification, "verifiedOn": list(self.verified_on),
                "preferences": list(self.preferences), "batch": self.batch, "kit": self.kit,
                "requestKey": self.request_key}


# --------------------------------------------------------------------------------------------------- pure helpers

def new_request_key() -> str:
    """A fresh request key: ``gj-`` and 32 hex digits (PLAN-MCP §2.3)."""
    return "gj-" + uuid.uuid4().hex


def utf16_units(text: str) -> int:
    """``text``'s length as SW-Agent counts it (.NET ``string.Length``): UTF-16 code units. Raises ``ValueError`` for
    a lone surrogate, which no UTF-8 JSON can carry."""
    try:
        return len(text.encode("utf-16-le")) // 2
    except UnicodeEncodeError:
        raise ValueError("The text holds a lone surrogate, which JSON in UTF-8 cannot carry.") from None


def _has_control(text: str) -> bool:
    """Whether ``text`` holds a character .NET's ``char.IsControl`` names: U+0000 to U+001F and U+007F to U+009F."""
    return any(ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F for c in text)


def _strict_pairs(pairs: list) -> dict:
    out: dict = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"the key {key!r} appears twice in one object")
        out[key] = value
    return out


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not a number strict JSON allows")


def _signed_int(token: str) -> Any:
    """A JSON integer token as Python reads it, except the bare ``-0``, which is read as ``-0.0``.

    No integer is negative zero, so ``-0`` on the wire can only be a double: .NET's System.Text.Json writes a double
    -0.0 as ``-0`` (as it writes 25.0 as ``25``), and SW-Agent's walker writes a ``SetResult`` double the same way. Read
    as an int it would become 0 and lose its sign. Every other integer token, ``0`` included, stays an ``int``; ``-0.0``
    and ``-0e0`` never come here (``float`` reads them, sign and all). What a double written without its fraction
    cannot say (25.0 against 25, 0.0 against 0) is not recovered."""
    return -0.0 if token == "-0" else int(token)


def _strict_loads(text: str) -> Any:
    """``text`` as JSON, strictly: a duplicate key or NaN/Infinity is a ``ValueError``; a bare ``-0`` is ``-0.0``
    (:func:`_signed_int`). The service's frames, its hello reply and a ``fullResultPath`` file are read with it."""
    return json.loads(text, object_pairs_hook=_strict_pairs, parse_constant=_no_constant, parse_int=_signed_int)


def job_text(job: Any) -> str:
    """A job as the one string parameter it travels in: strict compact UTF-8 JSON (no NaN, no duplicate key), at most
    :data:`MAX_JOB_BYTES`."""
    if isinstance(job, str):
        try:
            _strict_loads(job)
        except ValueError as error:
            raise ValueError(f"The job is not JSON ({error}).") from None
        text = job
    else:
        try:
            text = json.dumps(job, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as error:
            raise ValueError(f"The job cannot be written as JSON ({error}).") from None
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError:
        raise ValueError("The job holds a lone surrogate, which JSON in UTF-8 cannot carry.") from None
    if size > MAX_JOB_BYTES:
        raise ValueError(f"The job is {size} bytes, over the {MAX_JOB_BYTES} a job may be.")
    return text


def job_request_key(text: str) -> Optional[str]:
    """The ``requestKey`` a job's text names, or None when it names none (a job that is not an object names none)."""
    data = _strict_loads(text)
    if not isinstance(data, dict) or "requestKey" not in data:
        return None
    key = data["requestKey"]
    if not isinstance(key, str):
        raise ValueError(f"The job's requestKey is {key!r}, not text.")
    return key


def _checked_key(key: Any) -> str:
    """SW-Agent's rule for an agent-v1 requestKey (AgentWriteArguments.BindKey and the tool's maxLength)."""
    if not isinstance(key, str) or not key.strip() or _has_control(key) or utf16_units(key) > MAX_REQUEST_KEY:
        raise ValueError(f"A requestKey is nonblank, at most {MAX_REQUEST_KEY} UTF-16 code units, with no control "
                         "characters.")
    return key


def _checked_id(job_id: Any, pattern: "re.Pattern", what: str) -> str:
    if not isinstance(job_id, str) or not pattern.fullmatch(job_id):
        raise ValueError(f"{job_id!r} is not {what}.")
    return job_id


def _kit_version(text: Any) -> Optional[tuple]:
    if not isinstance(text, str):
        return None
    parts = text.split(".")
    if len(parts) != 3 or not all(part.isdigit() and part.isascii() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def _checked_params(params: Mapping[str, Any]) -> dict:
    checked = {}
    for name, value in dict(params).items():
        if not isinstance(name, str) or not name:
            raise ValueError("A parameter's name is a nonblank string.")
        if name in RESERVED_PARAMS:
            raise ValueError(f"The parameter name {name!r} is reserved by SW-Agent.")
        if isinstance(value, bool) or isinstance(value, (str, int)):
            checked[name] = value
        elif isinstance(value, float):
            if not math.isfinite(value):
                raise ValueError(f"Parameter {name!r} is not a finite number.")
            checked[name] = value
        elif isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value):
            checked[name] = list(value)
        else:
            raise ValueError(f"Parameter {name!r} must be a string, number, boolean or list of strings.")
    return checked


def _get(mapping: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(mapping, Mapping):
            return None
        mapping = mapping.get(key)
    return mapping


def admit_part_creation(status: Mapping[str, Any], *, preferences: Iterable[str] = (), batch: bool = False,
                        allow_unverified_revision: bool = False,
                        revision_major: Optional[str] = None) -> Admission:
    """Check an ``sw_status`` answer before an isolated part creation is sent; raise ``NotAdmitted`` naming each gap.

    PLAN-MCP M0: ``writeCapabilities.isolatedPartCreation`` must be available with agent-v1 and agent-managed, every
    preference the job's code changes must be listed in its ``preferences``, a job that opens ``Kit.Batch`` on the
    created part (``batch``) needs ``isolatedPartCreation.batch`` true, either scope needs the worker's Kit
    (``versions.kit``) at :data:`MIN_SCOPED_KIT` or later, and the running revision is set against
    SW-Agent's qualification: ``verified`` passes; ``unverified-revision`` passes only when the caller says so
    (``allow_unverified_revision``), and the trial stops and says so otherwise.
    """
    reasons = []
    if status.get("ok") is not True:
        reasons.append(f"sw_status did not answer ({_get(status, 'error', 'code') or 'no error code'}).")
        raise NotAdmitted(reasons)
    if status.get("state") != "ready":
        reasons.append(f"SW-Agent's worker is {status.get('state')!r}, not ready.")
    if status.get("connection") != "attached":
        reasons.append(f"SW-Agent is {status.get('connection')!r} to SolidWorks, not attached.")
    for key in ("dialog", "userDialog"):
        if status.get(key):
            reasons.append(f"SolidWorks is showing a modal box ({key}); nothing is sent while it is up.")
    if _get(status, "health", "state") == "restart_recommended" and _get(status, "health", "attached") is True:
        reasons.append("SW-Agent recommends restarting this SolidWorks; nothing is sent to it.")
    revision = _get(status, "solidWorks", "revision")
    pid = _get(status, "solidWorks", "pid")
    if not isinstance(revision, str) or not revision:
        reasons.append("sw_status names no attached SolidWorks revision.")
        revision = ""
    elif revision_major is not None and not revision.startswith(f"{revision_major}."):
        reasons.append(f"The attached SolidWorks is revision {revision}, not the {revision_major}.x asked for.")
    capabilities = status.get("writeCapabilities")
    if not isinstance(capabilities, Mapping):
        reasons.append("sw_status has no writeCapabilities: this SW-Agent predates agent-v1.")
        raise NotAdmitted(reasons)
    if revision and capabilities.get("solidWorksRevision") != revision:
        reasons.append(f"writeCapabilities describe revision {capabilities.get('solidWorksRevision')!r}, "
                       f"not the attached {revision}.")
    if capabilities.get("requestKey") is not True:
        reasons.append("The attached worker does not take a requestKey, so a lost answer could not be recovered "
                       "without sending the job twice.")
    route = capabilities.get("isolatedPartCreation")
    if not isinstance(route, Mapping):
        reasons.append("writeCapabilities has no isolatedPartCreation.")
        raise NotAdmitted(reasons)
    if route.get("state") == "unavailable":
        reasons.append(f"Isolated part creation is unavailable: {route.get('unmetPrerequisite') or 'no reason given'}")
    if "agent-v1" not in (route.get("acceptedContracts") or ()):
        reasons.append("Isolated part creation does not accept writeContract agent-v1 here.")
    if "agent-managed" not in (route.get("agentV1RecoveryPolicies") or ()):
        reasons.append("Isolated part creation does not offer recoveryPolicy agent-managed here.")
    offered = tuple(route.get("preferences") or ())
    preferences = tuple(preferences)
    for name in preferences:
        if name not in offered:
            reasons.append(f"Isolated part creation does not grant the preference {name} on this worker "
                           f"(it grants {', '.join(offered) or 'none'}).")
    batched = route.get("batch") is True
    if batch and not batched:
        reasons.append("Isolated part creation does not journal Kit.Batch on the created part on this worker "
                       "(isolatedPartCreation.batch is not true).")
    kit = _get(status, "versions", "kit")
    if batch or preferences:
        found = _kit_version(kit)
        if found is None or found < MIN_SCOPED_KIT:
            reasons.append(f"The worker's Kit is {kit!r}; the created part's scopes need Kit "
                           f"{'.'.join(map(str, MIN_SCOPED_KIT))} or later.")
    qualification = route.get("qualification") if isinstance(route.get("qualification"), Mapping) else {}
    state = qualification.get("state")
    verified_on = tuple(qualification.get("verifiedOn") or ())
    if revision and qualification.get("revision") not in (None, revision):
        reasons.append(f"The route's qualification is for revision {qualification.get('revision')}, "
                       f"not the attached {revision}.")
    if state == "unverified-revision" and not allow_unverified_revision:
        reasons.append(f"Revision {revision} is not one SW-Agent verified isolated part creation on "
                       f"(verified on {', '.join(verified_on) or 'none'}); run it as an unverified revision only "
                       "when that is meant.")
    elif state not in ("verified", "unverified-revision", "revision-independent"):
        reasons.append(f"SW-Agent does not qualify isolated part creation on revision {revision or 'unknown'} "
                       f"(qualification {state!r}).")
    if reasons:
        raise NotAdmitted(reasons)
    generation = status.get("workerGeneration", capabilities.get("workerGeneration"))
    return Admission(revision=revision, pid=pid if isinstance(pid, int) else None,
                     worker_generation=generation if isinstance(generation, str) else None,
                     qualification=state, verified_on=verified_on, preferences=offered, request_key=True,
                     batch=batched, kit=kit if isinstance(kit, str) else None)


def tool_payload(response: Mapping[str, Any], tool: str) -> dict:
    """The JSON object SW-Agent put in a ``tools/call`` result's text content."""
    content = response.get("content")
    if not isinstance(content, list) or not content or not isinstance(content[0], Mapping) \
            or content[0].get("type") != "text" or not isinstance(content[0].get("text"), str):
        raise ShimProtocolError(f"{tool} answered with no text content.")
    try:
        payload = json.loads(content[0]["text"], parse_int=_signed_int)
    except ValueError:
        raise ShimProtocolError(f"{tool} answered with text that is not JSON.") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("ok"), bool):
        raise ShimProtocolError(f"{tool} answered without an ok field.")
    if response.get("isError") is True and payload["ok"]:
        raise ShimProtocolError(f"{tool} answered isError with ok true.")
    return payload


# --------------------------------------------------------------------------------------------------- the shim process

class McpStdioClient:
    """A minimal MCP client over a subprocess's stdin and stdout: one JSON-RPC message per UTF-8 line.

    Answers the server's ``ping``; refuses other server requests with -32601; keeps notifications it does not need
    out of the way. A response to a request that already timed out is kept in ``late`` by id, never taken as another
    request's answer. The child's stderr is drained into a bounded tail for diagnostics.
    """

    def __init__(self, argv: Sequence[str], *, popen: Callable[..., Any] = subprocess.Popen,
                 env: Optional[Mapping[str, str]] = None, stderr_lines: int = 200):
        self._argv = list(argv)
        self._popen = popen
        self._env = dict(env) if env is not None else None
        self._process = None
        self._lines: Queue = Queue()
        self._stderr: deque = deque(maxlen=stderr_lines)
        self._sequence = 0
        self._lock = threading.Lock()
        self._closed = False
        self.late: dict = {}
        self.notifications: list = []
        self.server_info: Mapping[str, Any] = {}
        self.protocol_version: Optional[str] = None

    # --- life

    def start(self, *, client_name: str, client_version: str, timeout: float = 30.0) -> None:
        if self._process is not None:
            raise TransportError("This client was started already.")
        kwargs = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        if self._env is not None:
            kwargs["env"] = self._env
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._process = self._popen(self._argv, **kwargs)
        except OSError as error:
            raise ShimUnavailable(f"The shim {self._argv[0]!r} could not be started ({error}).") from None
        threading.Thread(target=self._pump_stdout, name="shim-stdout", daemon=True).start()
        threading.Thread(target=self._pump_stderr, name="shim-stderr", daemon=True).start()
        answer = self.request("initialize", {
            "protocolVersion": PROTOCOL_VERSION, "capabilities": {},
            "clientInfo": {"name": client_name, "version": client_version}}, timeout=timeout)
        version = answer.get("protocolVersion")
        if version not in SUPPORTED_PROTOCOLS:
            raise ShimProtocolError(f"The shim negotiated MCP protocol {version!r}, which this client does not speak.")
        self.protocol_version = version
        self.server_info = answer.get("serverInfo") or {}
        self.notify("notifications/initialized", {})

    def close(self, timeout: float = 15.0) -> Optional[int]:
        """Close stdin (the shim's end of session), wait, and stop it only if it does not leave by itself."""
        process, self._closed = self._process, True
        if process is None:
            return None
        try:
            process.stdin.close()
        except OSError:
            pass
        try:
            return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                return process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                return process.wait(timeout=5)

    @property
    def stderr_tail(self) -> list:
        return list(self._stderr)

    def _pump_stdout(self) -> None:
        try:
            for raw in iter(self._process.stdout.readline, b""):
                self._lines.put(raw)
        except (OSError, ValueError):
            pass
        finally:
            self._lines.put(None)

    def _pump_stderr(self) -> None:
        try:
            for raw in iter(self._process.stderr.readline, b""):
                self._stderr.append(raw.decode("utf-8", "replace").rstrip("\r\n"))
        except (OSError, ValueError):
            pass

    # --- messages

    def _send(self, message: Mapping[str, Any]) -> None:
        if self._process is None or self._closed:
            raise ShimUnavailable("The shim is not running.")
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        try:
            self._process.stdin.write(line + b"\n")
            self._process.stdin.flush()
        except (OSError, ValueError) as error:
            raise ShimUnavailable(f"The shim's input is closed ({error}).{self._exit_note()}") from None

    def _exit_note(self) -> str:
        code = self._process.poll() if self._process is not None else None
        tail = "; ".join(self._stderr)[-600:]
        return (f" It exited with code {code}." if code is not None else "") + (f" Its last words: {tail}" if tail else "")

    def notify(self, method: str, params: Mapping[str, Any]) -> None:
        with self._lock:
            self._send({"jsonrpc": "2.0", "method": method, "params": dict(params)})

    def request(self, method: str, params: Mapping[str, Any], *, timeout: float) -> Mapping[str, Any]:
        """Send one request and wait for its own response; raises on a JSON-RPC error, an exit or the deadline."""
        with self._lock:
            self._sequence += 1
            number = self._sequence
            self._send({"jsonrpc": "2.0", "id": number, "method": method, "params": dict(params)})
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ShimTimeout(f"The shim did not answer {method} within {timeout:g} s.",
                                      method=method, request_id=number)
                try:
                    raw = self._lines.get(timeout=remaining)
                except Empty:
                    continue
                if raw is None:
                    self._lines.put(None)       # every later read sees the end too
                    raise ShimUnavailable(f"The shim closed its output while {method} was open.{self._exit_note()}")
                message = self._parse(raw)
                if "method" in message:
                    self._from_server(message)
                    continue
                answered = message.get("id")
                if answered != number:
                    self.late[answered] = message
                    continue
                if "error" in message:
                    error = message["error"] if isinstance(message["error"], Mapping) else {}
                    raise ShimProtocolError(f"The shim refused {method}: {error.get('message', 'no message')} "
                                            f"(JSON-RPC {error.get('code')}).")
                result = message.get("result")
                if not isinstance(result, Mapping):
                    raise ShimProtocolError(f"The shim answered {method} with no result object.")
                return result

    def _parse(self, raw: bytes) -> Mapping[str, Any]:
        try:
            message = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ShimProtocolError("The shim wrote a line that is not JSON to its output.") from None
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            raise ShimProtocolError("The shim wrote a message that is not JSON-RPC 2.0.")
        return message

    def _from_server(self, message: Mapping[str, Any]) -> None:
        if "id" not in message:
            self.notifications.append(message.get("method"))
            return
        if message.get("method") == "ping":
            self._send({"jsonrpc": "2.0", "id": message["id"], "result": {}})
        else:
            self._send({"jsonrpc": "2.0", "id": message["id"],
                        "error": {"code": -32601, "message": f"This client does not serve {message.get('method')}."}})

    def call_tool(self, name: str, arguments: Mapping[str, Any], *, timeout: float) -> dict:
        return tool_payload(self.request("tools/call", {"name": name, "arguments": dict(arguments)},
                                         timeout=timeout), name)

    def list_tools(self, *, timeout: float) -> list:
        tools = self.request("tools/list", {}, timeout=timeout).get("tools")
        if not isinstance(tools, list):
            raise ShimProtocolError("The shim's tools/list has no tools.")
        return [tool.get("name") for tool in tools if isinstance(tool, Mapping)]


# --------------------------------------------------------------------------------------------------- the transport

def _identity(path: str) -> str:
    return path


class ShimTransport:
    """Jobs through SW-Agent's shim, as ``sw_run_snippet`` (PLAN-MCP §2.6, Option A).

    ``shim`` is the command that starts the shim, ``[r"C:\\...\\SwAgent.Shim.exe", "--caller", "windows"]`` on
    Windows (``--instance NAME`` after it reaches a Debug build's test bridge). ``path_mapper`` turns a
    ``fullResultPath`` SW-Agent names into a path this process can open (identity under Windows Python).
    Use it as a context manager, or call ``start`` and ``close``.
    """

    def __init__(self, shim: Sequence[str], *, client_name: str = "gear-generator-jobs",
                 client_version: str = "0", path_mapper: Callable[[str], str] = _identity,
                 popen: Callable[..., Any] = subprocess.Popen, env: Optional[Mapping[str, str]] = None,
                 request_timeout: float = 60.0, start_timeout: float = 60.0, poll_wait: int = 15,
                 poll_pause: float = 0.25):
        if not shim:
            raise ValueError("Name the shim to start.")
        self._client = McpStdioClient(shim, popen=popen, env=env)
        self._name, self._version = client_name, client_version
        self._paths = path_mapper
        self._request_timeout = request_timeout
        self._start_timeout = start_timeout
        self._poll_wait = max(0, min(int(poll_wait), CHANGE_WAIT_MAX))
        self._pause = poll_pause
        self._submitted: dict = {}          # request key -> the arguments sent with it
        self._lost: set = set()             # request keys whose answer never came
        self.tools: list = []

    # --- life

    def __enter__(self) -> "ShimTransport":
        try:
            self.start()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def start(self) -> None:
        self._client.start(client_name=self._name, client_version=self._version, timeout=self._start_timeout)
        self.tools = self._client.list_tools(timeout=self._start_timeout)
        missing = [name for name in REQUIRED_TOOLS if name not in self.tools]
        if missing:
            raise ShimProtocolError(f"The shim does not offer {', '.join(missing)}.")

    def close(self) -> Optional[int]:
        return self._client.close()

    @property
    def stderr_tail(self) -> list:
        return self._client.stderr_tail

    @property
    def submitted(self) -> tuple:
        """The request keys this transport sent, in order."""
        return tuple(self._submitted)

    # --- reads

    def call(self, tool: str, arguments: Optional[Mapping[str, Any]] = None, *,
             timeout: Optional[float] = None) -> ToolResult:
        """One tool call, answered as it came (pending included): for reads, never for a write's submission."""
        if tool == "sw_run_snippet" and (arguments or {}).get("effects", "read-only") != "read-only":
            raise TransportError("A write goes through run(), which sends it once; call() is for reads.")
        payload = self._client.call_tool(tool, arguments or {}, timeout=timeout or self._request_timeout)
        return self._complete(ToolResult(tool, payload))

    def status(self) -> ToolResult:
        return self.call("sw_status")

    def admit_part_creation(self, **checks) -> Admission:
        """``sw_status`` now, checked by ``admit_part_creation``."""
        return admit_part_creation(self.status().payload, **checks)

    def poll(self, job_id: str, *, wait_seconds: int = 0) -> ToolResult:
        """``sw_change(id)`` once, for a call id (``j_``) or a change id (``c_``). The answer may still be pending;
        ``succeeded`` says whether it is a success."""
        _checked_id(job_id, CALL_ID, "a call id (j_…) or a change id (c_…) to poll")
        wait = max(0, min(int(wait_seconds), CHANGE_WAIT_MAX))
        return self.call("sw_change", {"id": job_id, "waitSeconds": wait}, timeout=wait + self._request_timeout)

    def cancel(self, job_id: str) -> ToolResult:
        """``sw_cancel(id)`` for a call id (``j_``) or a change id (``c_``). Only the session that sent it can cancel
        it, so a job sent through another shim session (an earlier transport) cannot be cancelled from here. Its answer
        is not the job's end; poll for that."""
        _checked_id(job_id, CALL_ID, "a call id (j_…) or a change id (c_…) to cancel")
        return self.call("sw_cancel", {"id": job_id})

    def settle(self, job_id: str, *, wait_seconds: float, stop_on_dialog: bool = True) -> ToolResult:
        """Poll a pending job until it settles or ``wait_seconds`` pass (``StillPending`` names it then)."""
        _checked_id(job_id, CALL_ID, "a call id (j_…) or a change id (c_…) to wait for")
        return self._settle(ToolResult("sw_change", {"ok": True, "pending": True, "id": job_id}),
                            time.monotonic() + wait_seconds, stop_on_dialog)

    # --- writes

    def run(self, job: Any, route: SnippetRoute, *, wait_seconds: float = 180.0,
            stop_on_dialog: bool = True) -> ToolResult:
        """Send ``job`` once by ``route`` and wait up to ``wait_seconds`` for its settled, whole result.

        Returns the settled result, ok or not: ``result.succeeded`` is the job's success. Raises
        ``AcknowledgementLost`` when the submission got no answer, ``StillPending`` (``DialogHeld``) when it had not
        settled, ``TruncatedResult`` when its whole result could not be read, and ``DuplicateSubmission`` for a key
        already sent.
        """
        arguments = route.arguments(job)
        key = arguments.get("requestKey")
        if key is not None:
            if key in self._submitted:
                raise DuplicateSubmission(f"Request {key} was sent already; it is never sent twice "
                                          "(recover() asks again after a lost answer).")
            self._submitted[key] = arguments
        deadline = time.monotonic() + wait_seconds
        return self._submit(arguments, deadline, stop_on_dialog)

    def recover(self, request_key: str, *, wait_seconds: float = 180.0, stop_on_dialog: bool = True) -> ToolResult:
        """Ask again, with the identical request and key, for a submission whose answer never came.

        SW-Agent answers a repeated key with the change it already made (or refuses a key bound to a different
        request); it does not run the act again. Only offered when the attached worker advertises
        ``writeCapabilities.requestKey`` now.
        """
        if request_key not in self._lost:
            raise TransportError(f"Request {request_key} did not lose its answer here; it is not sent again.")
        if _get(self.status().payload, "writeCapabilities", "requestKey") is not True:
            raise TransportError("The attached worker does not take a requestKey now, so asking again could run "
                                 "the job twice; read the change list instead.")
        return self._submit(self._submitted[request_key], time.monotonic() + wait_seconds, stop_on_dialog)

    def cleanup(self, change_id: str, artifact_ref: str, *, wait_seconds: float = 300.0) -> ToolResult:
        """Pass a caller's explicit cleanup request to ``sw_cleanup_change``; the user confirms it in the tray.

        Never called by ``run``. Returns the settled answer; a refusal or a retained artifact is the answer.
        """
        _checked_id(change_id, CHANGE_ID, "a change id (c_…) to clean up after")
        _checked_id(artifact_ref, ARTIFACT_REF, "an artifact reference (artifact: and 32 hex digits)")
        payload = self._client.call_tool("sw_cleanup_change", {"changeId": change_id, "artifactRefs": [artifact_ref]},
                                         timeout=self._request_timeout)
        return self._settle(self._complete(ToolResult("sw_cleanup_change", payload)),
                            time.monotonic() + wait_seconds, stop_on_dialog=True)

    def _submit(self, arguments: Mapping[str, Any], deadline: float, stop_on_dialog: bool) -> ToolResult:
        key = arguments.get("requestKey")
        try:
            payload = self._client.call_tool("sw_run_snippet", arguments, timeout=self._request_timeout)
        except (ShimTimeout, ShimUnavailable) as error:
            if key is None:
                raise
            self._lost.add(key)
            raise AcknowledgementLost(f"Request {key} was sent and no answer came ({error}); it may have run. "
                                      "It is not sent again: recover() asks SW-Agent for it by its key.",
                                      request_key=key) from error
        self._lost.discard(key)
        return self._settle(self._complete(ToolResult("sw_run_snippet", payload)), deadline, stop_on_dialog)

    def _settle(self, result: ToolResult, deadline: float, stop_on_dialog: bool) -> ToolResult:
        while result.pending:
            job_id = result.payload.get("id")
            if not isinstance(job_id, str) or not CALL_ID.fullmatch(job_id):
                raise ShimProtocolError(f"A pending answer named {job_id!r}, not a call or change id to poll.")
            if stop_on_dialog and result.payload.get("dialog"):
                title = _get(result.payload, "dialog", "title") or "untitled"
                raise DialogHeld(f"Job {job_id} waits on a SolidWorks modal box ({title!r}); SW-Agent never answers "
                                 "it and nor does this. The user answers it; then poll the job.",
                                 job_id=job_id, payload=result.payload)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise StillPending(f"Job {job_id} had not finished when the wait ended; poll it, never send it again.",
                                   job_id=job_id, payload=result.payload)
            if self._pause:
                time.sleep(min(self._pause, remaining))
            wait = max(0, min(self._poll_wait, int(remaining)))
            try:
                result = self.poll(job_id, wait_seconds=wait)
            except ShimTimeout as error:
                # The job is SW-Agent's and goes on; only this read of it went unanswered. Its id is kept.
                raise StillPending(f"Job {job_id} was polled and no answer came ({error}); poll it, never send it "
                                   "again.", job_id=job_id, payload=result.payload) from error
        return result

    def _complete(self, result: ToolResult) -> ToolResult:
        """Read a cut result's whole from ``fullResultPath``; never hand on the cut text as the result."""
        if not result.truncated:
            return result
        path = result.payload.get("fullResultPath")
        job_id = result.payload.get("id") if isinstance(result.payload.get("id"), str) else None
        if not isinstance(path, str) or not path:
            raise TruncatedResult(f"SW-Agent cut the {result.tool} result and saved no whole copy.", job_id=job_id,
                                  change_id=result.change_id, payload=result.payload)
        try:
            with open(self._paths(path), "rb") as handle:
                whole = json.loads(handle.read().decode("utf-8-sig"), parse_int=_signed_int)
        except (OSError, UnicodeDecodeError, ValueError) as error:
            raise TruncatedResult(f"SW-Agent cut the {result.tool} result and its whole copy could not be read "
                                  f"({type(error).__name__}).", job_id=job_id, change_id=result.change_id,
                                  payload=result.payload) from None
        return ToolResult(result.tool, result.payload, whole)


# The service transport lives in .service, which imports this module; it is reached from here on first use only.
_SERVICE_NAMES = frozenset({"ServiceTransport", "ExtensionRoute", "ServiceResult", "NoGrant", "GrantRefused",
                            "RequestKeyConflict", "ServiceUnavailable", "ServiceRefused"})


def __getattr__(name: str) -> Any:
    if name in _SERVICE_NAMES:
        from . import service
        return getattr(service, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
