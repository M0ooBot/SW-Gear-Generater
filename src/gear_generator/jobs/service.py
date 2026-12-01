r"""Gear jobs through SW-Agent's service pipe (docs/PLAN-MCP.md §2.6, ServiceTransport; SW-Agent SPEC/09 X1, X2).

From M1 a gear job is a ``runExtensionJob`` on SW-Agent's agent pipe, role ``app``, service version 2: the installed
(or development) worker library ``gear-generator`` is named with an entry, and the job travels as JSON data, never as
code. The agent's session owns the work through a **grant** (``sw_grant_service``, offered while SW-Agent's Developer
extensions switch is on; from M6 one arrives with every routed tool call). ``ServiceTransport`` has the interface
``ShimTransport`` has: ``run(job, route)``, ``poll(id)``, ``cancel(id)``, with ``submit``, ``settle`` and ``recover``
beside them. ``submit_operation`` and ``run_operation`` send the other delegated operations the gear tools use under
the same grant and the same promises: ``runSnippet`` (SW-Agent's first save of a set of owned documents, SPEC/09
X3.3), ``describeDocument`` (``sw_describe_document``) and ``cleanupChange`` (``sw_cleanup_change``). A receipt is held
to the operation its key was sent as.

The wire, as SW-Agent 690c698 speaks it (``SwAgent.Core.Ipc``):

* **Hello.** One UTF-8 JSON line of at most 4,096 bytes (``HelloLine.MaxLineBytes``): ``role: "app"``, ``protocol: 2``,
  ``caller: "windows"`` and ``service: {name, ownerToken, versions: [2], operations}``; the bridge answers one line,
  ``{ok, reason?, service: {version, operations}}``, within ten seconds (``AgentPipeServer.HelloTimeout``).
* **Frames.** A 4-byte little-endian length, then that many bytes of UTF-8 JSON, 1 to 262,144 bytes
  (``ServiceProtocol.MaxFrameBytes``). ``service.submit {requestKey, operation, input, grant}``, ``service.poll
  {jobId}``, ``service.cancel {jobId}``; every request is answered by one ``service.reply {result}``. One exchange at a
  time on a connection; no other field is sent (the bridge disallows unmapped members).
* **runExtensionJob's input** (``ExtensionJobs.Prepare``): ``extension``, ``entry``, ``job`` (JSON, at most 192 KiB),
  ``purpose``, ``summary`` (up to 12 single lines of up to 240 characters), and ``sw_run_snippet``'s scope arguments.
  ``params`` takes only the gate's own keys; the entry's data is ``job``. A write names ``writeContract: "agent-v1"``
  and a ``recoveryPolicy``. ``requestKey`` goes on the frame, never in the input. ``ExtensionRoute.part_build()`` is
  the gear library's ``part.build`` route: a new part, agent-v1, and ``params.preferences: ["swInputDimValOnCreate"]``,
  which the entry needs and its manifest grants; a ``part.build`` route of the library without it is refused here.
* **The receipt** (``ServicePipeSession.Reply``): ``id`` (``j_`` and a ULID), ``state`` (``done`` is terminal; a write
  reports its change's stage, ``confirming`` while the tray waits), ``changeId`` (``c_`` and the same ULID for a
  write), ``operation``, ``requestKey``, ``client``, ``sessionLabel`` and ``sessionClient`` (the grant's session: the
  attribution), and, when done, ``outcome``: the tool result the job would have given as ``sw_run_snippet``.

What it promises, as ``ShimTransport`` does, because a gear job is a write:

* **A submission is sent once.** The frame's ``requestKey`` is the job's own ``requestKey`` when it has one. SW-Agent's
  service ledger keeps every key an owner has used and answers a repeated key with the job it recorded, looked up
  before the grant (SPEC/09 X1.11), and refuses one sent again with other input. So ``run`` never sends a key twice;
  when a submission's answer never came (``AcknowledgementLost``), ``recover(key)`` sends the *identical* frame again,
  and the ledger returns the recorded job if it was admitted. The ledger is keyed by the service's name and owner
  token: keep one owner token (``load_owner_token``) for dedup to hold across processes. A submission SW-Agent
  refused before it recorded anything (a refused grant, an argument it would not bind) frees its key here, so the same
  job may go again, say with a fresh grant.
* **Pending is not success.** A receipt whose ``state`` is not ``done`` is polled until it is, or until the caller's
  wait ends (``StillPending`` with the job id; poll it, never send it again).
* **A cut result is not the result.** An outcome with ``truncated: true`` is read whole from its ``fullResultPath``
  (a Windows path; ``path_mapper`` maps it), or ``OutcomeUnread`` (a ``TruncatedResult``) is raised carrying the cut
  receipt, whose change id, error code, ``actDispatched`` and retained artifacts SW-Agent's cut always keeps.
* **A busy answer is final under its key.** ``user_busy``, ``write_busy`` or ``sw_busy`` after admission is kept by
  the ledger and replayed for the same key (``ServiceResult.retry_needs_new_key``): a retry is a new job, new key.
* **A broken connection is reconnected, under the same owner.** Every request opens the pipe again when the last one
  broke, at most ``reconnect_attempts`` times. A poll or a cancel lost on the way is asked again once; a submission
  never is (see above). An asked-for grant is bound to the owner, not the connection, so it survives a reconnect.
* **The grant is a secret.** It is held in memory, sent only in the frame's ``grant`` field, never put in an input,
  an exception, a ``repr`` or a log; an input that holds it is refused before anything is sent (the bridge refuses
  it too). Nor is the user's SID, which the pipe's name carries, put in any message.
* **No cleanup of its own**, and no COM: this module imports neither ``pythoncom`` nor ``win32com``. On Windows it
  opens the pipe with ``ctypes`` and checks that the pipe's owner is this user, as .NET's ``CurrentUserOnly`` does;
  anywhere else ``WindowsPipe`` refuses with a sentence. Tests hand in their own ``connector``.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import struct
import threading
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .. import __version__
from .result import JobOutcome, job_value, land
from .transport import (CREATED_PART_PREFERENCES, EFFECTS, RECOVERY_POLICIES, AcknowledgementLost,
                        DuplicateSubmission, NotAdmitted, StillPending, TransportError, TruncatedResult, _has_control,
                        _strict_loads, is_tool_result, new_request_key, utf16_units)

# What SW-Agent 690c698 allows (sources in SwAgent.Core.Ipc and SwAgent.Bridge.Mcp, named beside each).
HELLO_PROTOCOL = 2                      # HelloLine.ProtocolVersion; the bridge also takes 1
SERVICE_VERSION = 2                     # ServiceProtocol.DelegatedVersion: generic jobs and grants
MAX_HELLO_LINE_BYTES = 4_096            # HelloLine.MaxLineBytes, the newline included
MAX_FRAME_BYTES = 256 * 1024            # ServiceProtocol.MaxFrameBytes
MAX_JOB_BYTES = 192 * 1024              # ExtensionJobs.MaxJobBytes (the job's raw JSON as UTF-8)
MAX_RESULT_FILE_BYTES = 64 * 1024 * 1024  # FramedChannel.MaxFrameBytes, the largest result the worker sends
HELLO_TIMEOUT = 10.0                    # AgentPipeServer.HelloTimeout
MAX_SUMMARY_LINES = 12                  # ExtensionJobs.Prepare
MAX_SUMMARY_LINE = 240
MAX_ENTRY = 150
MAX_PURPOSE = 4_096                     # sw_run_snippet purpose maxLength
MAX_TARGET = 32_767                     # sw_run_snippet targets item maxLength
MAX_EXPECTED_STATE = 256
MAX_ACTIVE_CONFIGURATION = 512
RUN_EXTENSION_JOB = "runExtensionJob"   # ServiceProtocol.RunExtensionJob
DELEGATED_OPERATIONS = ("runQuery", "runSnippet", "runExtensionJob", "describeDocument", "cleanupChange",
                        "listOpenDocuments", "exportOpenPartStep", "captureStudy", "rebuildStudyVariant")
DEFAULT_SERVICE = "gear-generator"      # the manifest's frontend.service; sw_grant_service names it
DEFAULT_EXTENSION = "gear-generator"    # PLAN-MCP §2.3's library name, the extension's id
GATE_PARAMS = frozenset({"discardUnsaved", "overwrite", "fileName", "fileNames", "preferences", "preserveExisting",
                         "mayChange", "expectNoNetChange", "transformTolerance", "stepProtocol"})
EXTENSION_NEW_DOCUMENTS = ("part", "assembly")   # ExtensionJobs.ValidEntry
# The gear library's entries (csharp/GearGenerator.Worker/extension.json). part.build turns swInputDimValOnCreate off
# through Kit.Prefs.With; SW-Agent lets it only when the request names the toggle in params.preferences
# (AgentWriteAct: "swInputDimValOnCreate was not declared in params.preferences.") and the entry's manifest grants it
# (ExtensionJobs.RequireScope). Without it the job is refused mid-act, after the gate made the part.
PART_BUILD_ENTRY = "part.build"
PART_READ_ENTRY = "part.read"
PART_BUILD_PREFERENCES = CREATED_PART_PREFERENCES    # ("swInputDimValOnCreate",): the manifest's part.build grant
# What an agent-v1 write may name in params.preferences (AgentWriteRequest.DeclaresInputDimensionToggle).
AGENT_WRITE_PREFERENCES = CREATED_PART_PREFERENCES
# Codes SW-Agent answers when the job could not start because something else held SolidWorks or the user's input. The
# ledger keeps the answer under the request key, so the same key replays it: a retry is a new job with a new key.
BUSY_CODES = ("user_busy", "write_busy", "sw_busy")
DONE = "done"
CONFIRMING = "confirming"

IDENTIFIER = re.compile(r"[A-Za-z0-9._-]{1,128}")            # ServiceProtocol.IsIdentifier
SECRET = re.compile(r"[0-9A-Fa-f]{64}")                       # ownerToken, launchToken: 32 bytes as hex
GRANT = re.compile(r"[0-9a-f]{64}")                           # ServiceGrants.Mint: Convert.ToHexStringLower
EXTENSION_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")         # ExtensionInvocation.ValidId
DEVICE_NAME = re.compile(r"(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(?:\.|$)",
                         re.IGNORECASE)
ENTRY_NAME = re.compile(r"[A-Za-z0-9._-]{1,150}")             # ExtensionJobs.ValidEntry
JOB_ID = re.compile(r"j_[0-7][0-9A-HJKMNP-TV-Z]{25}")         # JobId: "j_" and a Crockford ULID
CHANGE_ID = re.compile(r"c_[0-7][0-9A-HJKMNP-TV-Z]{25}")
INSTANCE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")             # InstanceName.IsValid
SID = re.compile(r"S-1-[0-9-]+")
SESSION_LABEL = re.compile(r"s-[0-9a-f]{12}")                # AgentSession.SessionRef: "s-" and 12 hex digits

# What the bridge says when it refuses a grant (ServiceGrants.Authorize, ServicePipeSession.SubmitDelegated). Each is
# invalid_argument before admission: nothing was recorded, and the same job may be sent again with a good grant.
GRANT_REFUSALS = (
    "The grant is unknown.", "The grant belongs to another service.", "A launched extension needs the grant",
    "The grant is bound to another service connection.", "The grant belongs to another service owner.",
    "The grant was revoked.", "The grant expired.", "The requested effect exceeds the grant's effect ceiling.",
    "This operation requires a service grant.", "This operation requires the grant injected",
    "Supply service grants only in the submit frame's grant field.",
)
KEY_CONFLICT = "This request key has already been used for different input."   # ServicePipeSession.Dispatch


# --------------------------------------------------------------------------------------------------- errors

class ServiceUnavailable(TransportError):
    """SW-Agent's pipe could not be opened: no bridge, busy past the wait, not this user's, or not Windows."""


class ServiceRefused(NotAdmitted):
    """The bridge refused the hello, or did not agree service version 2 and the operations asked for."""


class ServiceProtocolError(TransportError):
    """The bridge sent something that is not the service protocol this speaks. The connection is dropped."""


class ServiceTimeout(TransportError):
    """No reply before the deadline. The connection is dropped; the request may still have been taken."""


class ConnectionLost(TransportError):
    """The pipe closed or failed while a request was open. The connection is dropped."""


class NoGrant(TransportError):
    """``runExtensionJob`` needs a grant and none has been handed over (``set_grant``)."""


class GrantRefused(TransportError):
    """SW-Agent refused the grant (unknown, expired, revoked, another owner's, past its ceiling). Nothing was recorded;
    the same job may be sent again once a new grant is handed over. The message is SW-Agent's own sentence."""


class RequestKeyConflict(TransportError):
    """SW-Agent's ledger holds this request key for different input. The job is not sent under it again."""


class OutcomeUnread(TruncatedResult):
    """A finished job's outcome was cut and its whole could not be read (no ``fullResultPath``, the file pruned, or
    unreadable). The cut outcome is never the result, but it is still SW-Agent's receipt: ``result`` is the cut
    :class:`ServiceResult`, whose ``change_id``, ``error_code``, ``act_dispatched``, ``retained_artifacts``,
    ``artifacts`` and ``document_ref`` hold; ``job_id``, ``change_id``, ``request_key`` and ``payload`` are set as
    on any :class:`TruncatedResult`. Polling again raises again while the file stays unreadable."""

    def __init__(self, message: str, result: "ServiceResult"):
        super().__init__(message, job_id=result.job_id, request_key=result.request_key, change_id=result.change_id,
                         payload=result.payload)
        self.result = result


# --------------------------------------------------------------------------------------------------- the route

def _single_line(text: str) -> bool:
    return not any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in text)


def _text(value: Any, name: str, limit: int, *, line: bool = False) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is nonblank text.")
    if utf16_units(value) > limit:
        raise ValueError(f"{name} is over SW-Agent's {limit} UTF-16 code units.")
    if line and not _single_line(value):
        raise ValueError(f"{name} is one line of text, with no control or format characters.")
    return value


def _gate_params(params: Mapping[str, Any]) -> Dict[str, Any]:
    checked: Dict[str, Any] = {}
    for name, value in dict(params).items():
        if name not in GATE_PARAMS:
            raise ValueError(f"params takes only SW-Agent's gate keys ({', '.join(sorted(GATE_PARAMS))}); "
                             f"{name!r} is the entry's data and belongs in the job.")
        if isinstance(value, bool) or isinstance(value, (str, int)):
            checked[name] = value
        elif isinstance(value, float):
            if value != value or value in (float("inf"), float("-inf")):
                raise ValueError(f"params.{name} is not a finite number.")
            checked[name] = value
        elif isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value):
            checked[name] = list(value)
        else:
            raise ValueError(f"params.{name} is a string, number, boolean or list of strings.")
    if "preferences" in checked and not isinstance(checked["preferences"], list):
        raise ValueError("params.preferences is a list of preference names.")
    return checked


def job_data(job: Any) -> Any:
    """A job as the JSON value ``runExtensionJob`` carries: a ``jobs.model.Job`` through ``serialise.job_to_data``, a
    mapping as it is, text parsed strictly (no NaN, no duplicate key)."""
    if isinstance(job, str):
        try:
            return _strict_loads(job)
        except ValueError as error:
            raise ValueError(f"The job is not JSON ({error}).") from None
    if isinstance(job, Mapping):
        return dict(job)
    from .model import Job
    if isinstance(job, Job):
        from .serialise import job_to_data
        return job_to_data(job)
    raise ValueError(f"A job is a jobs.model.Job, a mapping or JSON text, not {type(job).__name__}.")


def _compact(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ValueError(f"The request cannot be written as JSON ({error}).") from None
    except UnicodeEncodeError:
        raise ValueError("The request holds a lone surrogate, which JSON in UTF-8 cannot carry.") from None


@dataclass(frozen=True)
class ExtensionRoute:
    """The ``runExtensionJob`` request that carries a job: everything but the job and the request key.

    The defaults are PLAN-MCP's ``part.build``: a new part made by the gate (``newDocument: "part"``,
    ``effects: "edits-open-document"``), agent-v1, agent-managed, the ``gear-generator`` extension. ``entry`` names
    the manifest's entry; ``summary`` is what a person reads in the tray and the change record (1 to 12 lines).
    """

    entry: str
    purpose: str
    summary: Sequence[str]
    extension: str = DEFAULT_EXTENSION
    effects: str = "edits-open-document"
    new_document: Optional[str] = "part"
    targets: Sequence[str] = ()
    output_folder: Optional[str] = None
    active_configuration: Optional[str] = None
    write_contract: Optional[str] = "agent-v1"
    recovery_policy: Optional[str] = "agent-managed"
    expected_state: Optional[str] = None
    timeout_minutes: Optional[int] = None
    params: Mapping[str, Any] = field(default_factory=dict)

    def input(self, job: Any) -> Dict[str, Any]:
        """The ``runExtensionJob`` input for ``job``, checked as SW-Agent checks it. Raises ``ValueError``."""
        if not isinstance(self.extension, str) or not EXTENSION_ID.fullmatch(self.extension) \
                or DEVICE_NAME.match(self.extension):
            raise ValueError(f"{self.extension!r} is not an extension id (lower-case letters, digits and '-', "
                             "at most 40).")
        if not isinstance(self.entry, str) or not ENTRY_NAME.fullmatch(self.entry):
            raise ValueError(f"{self.entry!r} is not an entry name (letters, digits, '.', '-', '_', at most 150).")
        purpose = _text(self.purpose, "The purpose", MAX_PURPOSE)
        if isinstance(self.summary, str):
            raise ValueError("The summary is a list of lines, not one string.")
        summary = list(self.summary)
        if not 1 <= len(summary) <= MAX_SUMMARY_LINES:
            raise ValueError(f"The summary is 1 to {MAX_SUMMARY_LINES} lines a person reads.")
        for line in summary:
            _text(line, "Each summary line", MAX_SUMMARY_LINE, line=True)
        if self.effects not in EFFECTS:
            raise ValueError(f"effects must be one of {', '.join(EFFECTS)}, not {self.effects!r}.")
        read_only = self.effects == "read-only"
        out: Dict[str, Any] = {"extension": self.extension, "entry": self.entry, "job": job_data(job),
                               "purpose": purpose, "summary": summary, "effects": self.effects}
        targets = list(self.targets)
        for target in targets:
            if not isinstance(target, str) or not target.strip() or _has_control(target):
                raise ValueError("Every target is a nonblank string with no control characters.")
            if utf16_units(target) > MAX_TARGET:
                raise ValueError(f"A target is over SW-Agent's {MAX_TARGET} UTF-16 code units.")
        if self.new_document is not None:
            if self.new_document not in EXTENSION_NEW_DOCUMENTS:
                raise ValueError(f"An extension entry is handed a new {' or '.join(EXTENSION_NEW_DOCUMENTS)}, "
                                 f"not {self.new_document!r}.")
            if self.effects != "edits-open-document":
                raise ValueError("newDocument is only for effects \"edits-open-document\".")
            if targets:
                raise ValueError("A new document is made with no targets: SW-Agent's gate makes it.")
        if read_only and not targets:
            raise ValueError("A read-only job names at least one explicit target (a model path, doc:Title or a "
                             "documentRef); SW-Agent refuses one without.")
        if targets:
            out["targets"] = targets
        if self.output_folder is not None:
            out["outputFolder"] = _text(self.output_folder, "outputFolder", MAX_TARGET)
        if self.new_document is not None:
            out["newDocument"] = self.new_document
        if self.active_configuration is not None:
            out["activeConfiguration"] = _text(self.active_configuration, "activeConfiguration",
                                               MAX_ACTIVE_CONFIGURATION)
        if read_only:
            if self.write_contract is not None or self.recovery_policy is not None:
                raise ValueError("A read-only job carries no writeContract or recoveryPolicy.")
        else:
            if self.write_contract != "agent-v1":
                raise ValueError("An extension write needs writeContract \"agent-v1\" (ExtensionJobs.Prepare).")
            if self.recovery_policy not in RECOVERY_POLICIES:
                raise ValueError("An extension write needs an explicit recoveryPolicy: agent-managed or verified-only.")
            out["writeContract"] = self.write_contract
            out["recoveryPolicy"] = self.recovery_policy
        if self.expected_state is not None:
            out["expectedState"] = _text(self.expected_state, "expectedState", MAX_EXPECTED_STATE)
        if self.timeout_minutes is not None:
            if isinstance(self.timeout_minutes, bool) or not isinstance(self.timeout_minutes, int) \
                    or not 1 <= self.timeout_minutes <= 120:
                raise ValueError("timeoutMinutes is a whole number from 1 to 120.")
            out["timeoutMinutes"] = self.timeout_minutes
        params = _gate_params(self.params)
        if "preferences" in params:
            names = params["preferences"]
            if read_only:
                raise ValueError("A read-only job changes no application preference; params.preferences is for a "
                                 "write.")
            if len(set(names)) != len(names):
                raise ValueError("params.preferences names each preference once.")
            if self.write_contract == "agent-v1" and any(n not in AGENT_WRITE_PREFERENCES for n in names):
                raise ValueError(f"An agent-v1 write's params.preferences names only "
                                 f"{', '.join(AGENT_WRITE_PREFERENCES)} (AgentWriteRequest).")
        if self.extension == DEFAULT_EXTENSION and self.entry == PART_BUILD_ENTRY \
                and not set(PART_BUILD_PREFERENCES) <= set(params.get("preferences") or ()):
            raise ValueError(f"gear-generator's part.build turns {', '.join(PART_BUILD_PREFERENCES)} off through "
                             "SW-Agent's journaled preference scope, which SW-Agent refuses mid-act unless "
                             "params.preferences names it; use ExtensionRoute.part_build(), which does.")
        if params:
            out["params"] = params
        size = len(_compact(out["job"]))
        if size > MAX_JOB_BYTES:
            raise ValueError(f"The job is {size} bytes of JSON, over the {MAX_JOB_BYTES} SW-Agent takes.")
        return out

    @classmethod
    def part_build(cls, *, purpose: str = "Build a gear as a new part with Gear Generator's library.",
                   summary: Sequence[str] = ("Build one gear in a new part made by SW-Agent's gate.",
                                             "Nothing is saved; the part is left open, untitled."),
                   extension: str = DEFAULT_EXTENSION, recovery_policy: str = "agent-managed",
                   timeout_minutes: Optional[int] = None, expected_state: Optional[str] = None) -> "ExtensionRoute":
        """The route of a ``part.build`` job (PLAN-MCP §2.3): isolated part creation (``newDocument: "part"``,
        ``edits-open-document``), agent-v1, and ``params.preferences: ["swInputDimValOnCreate"]``, the toggle the entry
        turns off for the build through SW-Agent's journaled scope and its manifest grants (F3, SPEC/09 X3.4)."""
        return cls(entry=PART_BUILD_ENTRY, purpose=purpose, summary=tuple(summary), extension=extension,
                   effects="edits-open-document", new_document="part", write_contract="agent-v1",
                   recovery_policy=recovery_policy, timeout_minutes=timeout_minutes, expected_state=expected_state,
                   params={"preferences": list(PART_BUILD_PREFERENCES)})

    @classmethod
    def part_read(cls, target: str, *, purpose: str = "Read a gear part back for Gear Generator.",
                  summary: Sequence[str] = ("Read the gear part's equations, features, sketches, bodies and volume.",),
                  extension: str = DEFAULT_EXTENSION, timeout_minutes: Optional[int] = None) -> "ExtensionRoute":
        """The route of a ``part.read`` job: read-only, one explicit target (``doc:Title``, a path or a
        ``documentRef``), no write contract and no preference."""
        return cls(entry=PART_READ_ENTRY, purpose=purpose, summary=tuple(summary), extension=extension,
                   effects="read-only", new_document=None, targets=(target,), write_contract=None,
                   recovery_policy=None, timeout_minutes=timeout_minutes)


def request_key_for(job: Any, request_key: Optional[str] = None) -> str:
    """The frame's request key: the job's own ``requestKey`` (the change is held under the key the job names, PLAN-MCP
    §2.5), else ``request_key``, else a fresh ``gj-`` key. Both named and different is refused."""
    data = job_data(job)
    own = data.get("requestKey") if isinstance(data, Mapping) else None
    if own is not None and not isinstance(own, str):
        raise ValueError(f"The job's requestKey is {own!r}, not text.")
    if own is not None and request_key is not None and own != request_key:
        raise ValueError(f"The request key {request_key!r} is not the job's requestKey {own!r}; the change is held "
                         "under the key the job names.")
    key = own if own is not None else request_key if request_key is not None else new_request_key()
    if not IDENTIFIER.fullmatch(key):
        raise ValueError(f"A service request key is 1 to 128 ASCII letters, digits, '.', '-' or '_', not {key!r}.")
    return key


def holds_secret(value: Any, secret: str) -> bool:
    """Whether ``secret`` appears in any text of ``value``, keys included, in any case (ServiceGrants.ContainsGrant)."""
    needle = secret.lower()
    if isinstance(value, str):
        return needle in value.lower()
    if isinstance(value, Mapping):
        return any(holds_secret(k, secret) or holds_secret(v, secret) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(holds_secret(v, secret) for v in value)
    return False


# --------------------------------------------------------------------------------------------------- the pipe

class Pipe:
    """What the transport needs of a connected pipe. ``read`` returns exactly ``size`` bytes or raises
    ``ServiceTimeout`` at ``deadline`` (a ``time.monotonic`` value) or ``ConnectionLost`` when the pipe ends."""

    def write(self, data: bytes) -> None:   # pragma: no cover - an interface
        raise NotImplementedError

    def read(self, size: int, deadline: float) -> bytes:   # pragma: no cover - an interface
        raise NotImplementedError

    def close(self) -> None:   # pragma: no cover - an interface
        raise NotImplementedError


def agent_pipe_name(sid: Optional[str] = None, instance: Optional[str] = None) -> str:
    r"""``\\.\pipe\SwAgent-<SID>[-<instance>]`` (``Endpoints.AgentPipeName``), for this user when ``sid`` is None."""
    sid = current_user_sid() if sid is None else sid
    if not isinstance(sid, str) or not SID.fullmatch(sid):
        raise ValueError("The SID is not one (S-1-…).")
    if instance is not None and (not isinstance(instance, str) or not INSTANCE.fullmatch(instance)):
        raise ValueError(f"{instance!r} is not an instance name (1-32 lower-case letters, digits or '-').")
    return "\\\\.\\pipe\\SwAgent-" + sid + ("" if instance is None else "-" + instance)


def _windows() -> Any:
    if os.name != "nt":
        raise ServiceUnavailable("SW-Agent's service pipe is a Windows named pipe; the transport runs under Windows "
                                 "Python (python.exe), not in WSL (PLAN-MCP §2.6).")
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    HANDLE, DWORD, BOOL, LPVOID = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.LPVOID
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, DWORD, DWORD, LPVOID, DWORD, DWORD, HANDLE]
    k32.CreateFileW.restype = HANDLE
    k32.WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, DWORD]
    k32.WaitNamedPipeW.restype = BOOL
    k32.PeekNamedPipe.argtypes = [HANDLE, LPVOID, DWORD, ctypes.POINTER(DWORD), ctypes.POINTER(DWORD),
                                  ctypes.POINTER(DWORD)]
    k32.PeekNamedPipe.restype = BOOL
    k32.ReadFile.argtypes = [HANDLE, LPVOID, DWORD, ctypes.POINTER(DWORD), LPVOID]
    k32.ReadFile.restype = BOOL
    k32.WriteFile.argtypes = [HANDLE, LPVOID, DWORD, ctypes.POINTER(DWORD), LPVOID]
    k32.WriteFile.restype = BOOL
    k32.FlushFileBuffers.argtypes = [HANDLE]
    k32.FlushFileBuffers.restype = BOOL
    k32.CloseHandle.argtypes = [HANDLE]
    k32.CloseHandle.restype = BOOL
    k32.GetCurrentProcess.restype = HANDLE
    k32.LocalFree.argtypes = [LPVOID]
    k32.LocalFree.restype = LPVOID
    adv.OpenProcessToken.argtypes = [HANDLE, DWORD, ctypes.POINTER(HANDLE)]
    adv.OpenProcessToken.restype = BOOL
    adv.GetTokenInformation.argtypes = [HANDLE, ctypes.c_int, LPVOID, DWORD, ctypes.POINTER(DWORD)]
    adv.GetTokenInformation.restype = BOOL
    adv.ConvertSidToStringSidW.argtypes = [LPVOID, ctypes.POINTER(wintypes.LPWSTR)]
    adv.ConvertSidToStringSidW.restype = BOOL
    adv.GetSecurityInfo.argtypes = [HANDLE, ctypes.c_int, DWORD, ctypes.POINTER(LPVOID), ctypes.POINTER(LPVOID),
                                    LPVOID, LPVOID, ctypes.POINTER(LPVOID)]
    adv.GetSecurityInfo.restype = DWORD
    adv.EqualSid.argtypes = [LPVOID, LPVOID]
    adv.EqualSid.restype = BOOL
    return ctypes, wintypes, k32, adv


_TOKEN_QUERY = 0x0008
_TOKEN_USER, _TOKEN_OWNER = 1, 4
_SE_KERNEL_OBJECT, _OWNER_SECURITY_INFORMATION = 6, 0x1
_GENERIC_READ, _GENERIC_WRITE, _OPEN_EXISTING = 0x80000000, 0x40000000, 3
_ERROR_FILE_NOT_FOUND, _ERROR_BROKEN_PIPE, _ERROR_PIPE_BUSY, _ERROR_MORE_DATA = 2, 109, 231, 234
_ERROR_PIPE_NOT_CONNECTED, _ERROR_NO_DATA = 233, 232


def _token_sids(api: Any) -> List[Any]:
    """This process token's user and default owner, as buffers holding a SID (the owner differs when elevated)."""
    ctypes, wintypes, k32, adv = api
    token = wintypes.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
        raise ServiceUnavailable(f"This process's token could not be read (Windows error {ctypes.get_last_error()}).")
    try:
        sids = []
        for kind in (_TOKEN_USER, _TOKEN_OWNER):
            size = wintypes.DWORD()
            adv.GetTokenInformation(token, kind, None, 0, ctypes.byref(size))
            buffer = ctypes.create_string_buffer(size.value)
            if not adv.GetTokenInformation(token, kind, buffer, size, ctypes.byref(size)):
                raise ServiceUnavailable(f"This process's token could not be read (Windows error "
                                         f"{ctypes.get_last_error()}).")
            # TOKEN_USER is {SID_AND_ATTRIBUTES {PSID, DWORD}}; TOKEN_OWNER is {PSID}: the first pointer either way.
            sids.append((buffer, ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]))
        return sids
    finally:
        k32.CloseHandle(token)


def current_user_sid() -> str:
    """This user's SID as text, read from the process token (``WindowsIdentity.GetCurrent().User``)."""
    api = _windows()
    ctypes, wintypes, k32, adv = api
    (_buffer, sid), _owner = _token_sids(api)
    text = wintypes.LPWSTR()
    if not adv.ConvertSidToStringSidW(sid, ctypes.byref(text)):
        raise ServiceUnavailable(f"This user's SID could not be read (Windows error {ctypes.get_last_error()}).")
    try:
        return text.value
    finally:
        k32.LocalFree(text)


class WindowsPipe(Pipe):
    """SW-Agent's agent pipe opened with ``ctypes`` (no pywin32). Reads poll ``PeekNamedPipe`` so each has a deadline,
    as SW-Agent's own Windows service probes read. Opening checks that the pipe's owner is this user (or this token's
    default owner), so a pipe some other account made first under the same name is refused before the owner token or
    a grant is written to it."""

    def __init__(self, handle: Any, api: Any, *, pause: float = 0.005):
        self._handle, self._api, self._pause = handle, api, pause

    @classmethod
    def open(cls, name: str, timeout: float, *, check_owner: bool = True) -> "WindowsPipe":
        api = _windows()
        ctypes, wintypes, k32, adv = api
        invalid = ctypes.c_void_p(-1).value
        deadline = time.monotonic() + timeout
        while True:
            handle = k32.CreateFileW(name, _GENERIC_READ | _GENERIC_WRITE, 0, None, _OPEN_EXISTING, 0, None)
            if handle and handle != invalid:
                break
            error = ctypes.get_last_error()
            if error == _ERROR_FILE_NOT_FOUND:
                raise ServiceUnavailable("No SW-Agent bridge is listening on its agent pipe for this user; start "
                                         "SW-Agent, or name the instance it runs as.")
            if error != _ERROR_PIPE_BUSY:
                raise ServiceUnavailable(f"SW-Agent's agent pipe could not be opened (Windows error {error}).")
            remaining = int((deadline - time.monotonic()) * 1000)
            if remaining <= 0:
                raise ServiceUnavailable(f"SW-Agent's agent pipe stayed busy for {timeout:g} s.")
            k32.WaitNamedPipeW(name, min(remaining, 1000))
        pipe = cls(handle, api)
        if check_owner and not pipe._owned_by_this_user():
            pipe.close()
            raise ServiceUnavailable("SW-Agent's agent pipe is owned by another account, so nothing was sent to it.")
        return pipe

    def _owned_by_this_user(self) -> bool:
        ctypes, wintypes, k32, adv = self._api
        owner, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
        status = adv.GetSecurityInfo(self._handle, _SE_KERNEL_OBJECT, _OWNER_SECURITY_INFORMATION,
                                     ctypes.byref(owner), None, None, None, ctypes.byref(descriptor))
        if status != 0:
            return False
        try:
            return any(adv.EqualSid(owner, sid) for _buffer, sid in _token_sids(self._api))
        finally:
            k32.LocalFree(descriptor)

    def write(self, data: bytes) -> None:
        ctypes, wintypes, k32, adv = self._api
        view = memoryview(bytes(data))
        while view:
            written = wintypes.DWORD()
            chunk = ctypes.create_string_buffer(view.tobytes(), len(view))
            if not k32.WriteFile(self._handle, chunk, len(view), ctypes.byref(written), None):
                raise ConnectionLost(f"SW-Agent's pipe refused a write (Windows error {ctypes.get_last_error()}).")
            view = view[written.value:]

    def read(self, size: int, deadline: float) -> bytes:
        ctypes, wintypes, k32, adv = self._api
        out = bytearray()
        while len(out) < size:
            available = wintypes.DWORD()
            if not k32.PeekNamedPipe(self._handle, None, 0, None, ctypes.byref(available), None):
                error = ctypes.get_last_error()
                raise ConnectionLost("SW-Agent closed its pipe." if error in (_ERROR_BROKEN_PIPE, _ERROR_NO_DATA,
                                     _ERROR_PIPE_NOT_CONNECTED) else f"SW-Agent's pipe failed (Windows error {error}).")
            if available.value:
                want = min(size - len(out), available.value)
                buffer = ctypes.create_string_buffer(want)
                got = wintypes.DWORD()
                if not k32.ReadFile(self._handle, buffer, want, ctypes.byref(got), None) \
                        and ctypes.get_last_error() != _ERROR_MORE_DATA:
                    raise ConnectionLost(f"SW-Agent's pipe failed a read (Windows error {ctypes.get_last_error()}).")
                out.extend(buffer.raw[:got.value])
                continue
            if time.monotonic() >= deadline:
                raise ServiceTimeout("SW-Agent did not answer on its pipe before the deadline.")
            time.sleep(self._pause)
        return bytes(out)

    def close(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            self._api[2].CloseHandle(handle)


# --------------------------------------------------------------------------------------------------- frames

def encode_frame(message: Mapping[str, Any]) -> bytes:
    """One frame: the message's compact UTF-8 JSON behind its 4-byte little-endian length (``FramedChannel``)."""
    payload = _compact(dict(message))
    if not 0 < len(payload) <= MAX_FRAME_BYTES:
        raise ValueError(f"The request is {len(payload)} bytes, over SW-Agent's {MAX_FRAME_BYTES}-byte frame.")
    return struct.pack("<I", len(payload)) + payload


def read_frame(pipe: Pipe, deadline: float) -> Dict[str, Any]:
    """One frame read whole; a length of 0 or over the limit, or a body that is not one strict JSON object, is a
    protocol error (the channel cannot go on: its place in the stream is unknown)."""
    (length,) = struct.unpack("<I", pipe.read(4, deadline))
    if length == 0:
        raise ServiceProtocolError("SW-Agent sent an empty frame.")
    if length > MAX_FRAME_BYTES:
        raise ServiceProtocolError(f"SW-Agent announced a {length}-byte frame, over the {MAX_FRAME_BYTES} allowed.")
    body = pipe.read(length, deadline)
    try:
        message = _strict_loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ServiceProtocolError("SW-Agent sent a frame that is not strict UTF-8 JSON.") from None
    if not isinstance(message, dict):
        raise ServiceProtocolError("SW-Agent sent a frame that is not a JSON object.")
    return message


@dataclass(frozen=True)
class Agreement:
    """What the bridge agreed in its hello reply."""

    version: int
    operations: Tuple[str, ...]


class ServiceConnection:
    """One connected, greeted pipe: the hello, then one request and its reply at a time."""

    def __init__(self, pipe: Pipe, agreement: Agreement):
        self._pipe = pipe
        self.agreement = agreement
        self.broken = False

    @classmethod
    def greet(cls, pipe: Pipe, hello: Mapping[str, Any], operations: Sequence[str], *,
              timeout: float = HELLO_TIMEOUT) -> "ServiceConnection":
        """Write the hello line, read the reply line, check the agreement. Closes the pipe on any failure."""
        try:
            line = _compact(dict(hello))
            if len(line) + 1 > MAX_HELLO_LINE_BYTES:
                raise ValueError(f"The hello is {len(line) + 1} bytes, over SW-Agent's {MAX_HELLO_LINE_BYTES}.")
            pipe.write(line + b"\n")
            deadline = time.monotonic() + timeout
            reply = bytearray()
            while True:
                byte = pipe.read(1, deadline)
                if byte == b"\n":
                    break
                if len(reply) + 1 >= MAX_HELLO_LINE_BYTES:
                    raise ServiceProtocolError("SW-Agent's hello reply is longer than a hello line may be.")
                reply.extend(byte)
            if reply.endswith(b"\r"):
                del reply[-1]
            try:
                answer = _strict_loads(bytes(reply).decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                raise ServiceProtocolError("SW-Agent's hello reply is not JSON.") from None
            if not isinstance(answer, dict) or not isinstance(answer.get("ok"), bool):
                raise ServiceProtocolError("SW-Agent's hello reply has no ok field.")
            if not answer["ok"]:
                reason = answer.get("reason") if isinstance(answer.get("reason"), str) else "no reason given"
                raise ServiceRefused([f"SW-Agent refused this service's hello: {reason}."])
            service = answer.get("service")
            if not isinstance(service, Mapping) or isinstance(service.get("version"), bool) \
                    or not isinstance(service.get("version"), int) or not isinstance(service.get("operations"), list) \
                    or not all(isinstance(o, str) for o in service["operations"]):
                raise ServiceProtocolError("SW-Agent accepted the hello without a service agreement.")
            agreement = Agreement(service["version"], tuple(service["operations"]))
            reasons = []
            if agreement.version != SERVICE_VERSION:
                reasons.append(f"SW-Agent agreed service version {agreement.version}; jobs for a session need "
                               f"version {SERVICE_VERSION} (SPEC/09 X1).")
            missing = [o for o in operations if o not in agreement.operations]
            if missing:
                reasons.append(f"SW-Agent did not agree {', '.join(missing)} for this service.")
            if reasons:
                raise ServiceRefused(reasons)
            return cls(pipe, agreement)
        except BaseException:
            pipe.close()
            raise

    def exchange(self, frame: bytes, timeout: float) -> Dict[str, Any]:
        """Send one encoded frame and read its reply's ``result``. Any failure breaks the connection."""
        if self.broken:
            raise ConnectionLost("This connection broke earlier.")
        try:
            self._pipe.write(frame)
            message = read_frame(self._pipe, time.monotonic() + timeout)
            if message.get("type") != "service.reply" or set(message) != {"type", "result"} \
                    or not isinstance(message.get("result"), dict):
                raise ServiceProtocolError("SW-Agent answered with something other than a service reply.")
            return message["result"]
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        self.broken = True
        self._pipe.close()


# --------------------------------------------------------------------------------------------------- results

_is_tool_result = is_tool_result         # ``ok`` and ``summary``: a whole tool result, not the worker's value


@dataclass(frozen=True)
class ServiceResult:
    """One reply from SW-Agent: ``payload`` as it came, and ``outcome_full``, the parsed ``fullResultPath``, when the
    outcome was cut. A receipt (submit, poll) names the job; a cancel's answer is a plain tool result."""

    operation: str                       # "submit", "poll" or "cancel"
    payload: Mapping[str, Any]
    outcome_full: Any = None

    def _field(self, name: str) -> Optional[str]:
        value = self.payload.get(name)
        return value if isinstance(value, str) and value else None

    @property
    def ok(self) -> bool:
        return self.payload.get("ok") is True

    @property
    def job_id(self) -> Optional[str]:
        return self._field("id")

    @property
    def state(self) -> Optional[str]:
        return self._field("state")

    @property
    def done(self) -> bool:
        return self.state == DONE

    @property
    def pending(self) -> bool:
        """A receipt for a job that has not finished. Like a pending tool answer: ok on the wire, not success."""
        return self.ok and self.job_id is not None and not self.done

    @property
    def change_id(self) -> Optional[str]:
        return self._field("changeId") or (self._outcome_field("changeId"))

    @property
    def request_key(self) -> Optional[str]:
        return self._field("requestKey")

    @property
    def client(self) -> Optional[str]:
        return self._field("client")

    @property
    def session_label(self) -> Optional[str]:
        """The label of the agent session the grant named (``s-`` and twelve hex digits): whose work this is."""
        return self._field("sessionLabel")

    @property
    def session_client(self) -> Optional[str]:
        return self._field("sessionClient")

    @property
    def attributed(self) -> bool:
        """Whether SW-Agent holds the job as an agent session's (it ran under a grant), not the service's own."""
        return self.session_label is not None

    @property
    def progress(self) -> Optional[str]:
        return self._field("progress")

    @property
    def queue_receipt(self) -> Optional[Mapping[str, Any]]:
        value = self.payload.get("queueReceipt")
        return value if isinstance(value, Mapping) else None

    @property
    def outcome(self) -> Optional[Mapping[str, Any]]:
        value = self.payload.get("outcome")
        return value if isinstance(value, Mapping) else None

    def _outcome_field(self, name: str) -> Optional[str]:
        value = (self.outcome or {}).get(name)
        return value if isinstance(value, str) and value else None

    @property
    def truncated(self) -> bool:
        return (self.outcome or {}).get("truncated") is True

    @property
    def complete(self) -> bool:
        """Whether the whole outcome is in hand: not cut, or cut and its file read."""
        return not self.truncated or self.outcome_full is not None

    @property
    def error_code(self) -> Optional[str]:
        """The refusal's code, or the finished job's (``preflight_failed``, ``extension_failed`` …)."""
        for source in (self.payload, self.outcome or {}):
            error = source.get("error")
            if isinstance(error, Mapping) and isinstance(error.get("code"), str):
                return error["code"]
        return None

    @property
    def error_message(self) -> Optional[str]:
        for source in (self.payload, self.outcome or {}):
            error = source.get("error")
            if isinstance(error, Mapping) and isinstance(error.get("message"), str):
                return error["message"]
        return None

    @property
    def succeeded(self) -> bool:
        """Finished, whole, and SW-Agent's outcome is ok. Python's judgement of the job's result comes after this."""
        return self.ok and self.done and self.complete and (self.outcome or {}).get("ok") is True

    # SW-Agent's change report, read from the whole outcome when it is in hand and from the cut one otherwise: ResultCut
    # keeps every receipt field (the error, changeId, actDispatched, retainedArtifacts, artifacts, document,
    # diagnostic) and leaves out only bulk, so these hold even when the whole could not be read.

    def _report(self) -> Mapping[str, Any]:
        if self.truncated and _is_tool_result(self.outcome_full):
            return self.outcome_full
        return self.outcome or {}

    def _report_field(self, name: str, kind: type) -> Any:
        value = self._report().get(name)
        return value if isinstance(value, kind) else None

    def _report_objects(self, name: str) -> Tuple[Mapping[str, Any], ...]:
        value = self._report().get(name)
        return tuple(v for v in value if isinstance(v, Mapping)) if isinstance(value, list) else ()

    @property
    def act_dispatched(self) -> Optional[bool]:
        """Whether SW-Agent dispatched the act (``actDispatched``): False means nothing of the job ran on the
        document; True on a failure means it ran and SW-Agent's report says what it left. None when not reported."""
        return self._report_field("actDispatched", bool)

    @property
    def requested_write_completed(self) -> Optional[bool]:
        return self._report_field("requestedWriteCompleted", bool)

    @property
    def change_outcome(self) -> Optional[str]:
        """The change record's outcome: ``success``, ``partial`` (failed after the act), ``failed``, ``cancelled``."""
        return self._report_field("outcome", str)

    @property
    def stage(self) -> Optional[str]:
        """The change's stage in the report (``verified``, ``backup``, ``acting`` …); the receipt's own ``state``
        is :attr:`state`."""
        return self._report_field("stage", str)

    @property
    def recovery_guarantee(self) -> Optional[str]:
        return self._report_field("recoveryGuarantee", str)

    @property
    def retained_artifacts(self) -> Tuple[Mapping[str, Any], ...]:
        """What a failed change left and SW-Agent kept for cleanup (``retainedArtifacts``: ``{artifactRef, detail}``),
        reported when the act was dispatched and the change failed."""
        return self._report_objects("retainedArtifacts")

    @property
    def artifacts(self) -> Tuple[Mapping[str, Any], ...]:
        """The change's artifacts (``{artifactRef, changeId, document}``): what ``cleanupChange`` is asked to close."""
        return self._report_objects("artifacts")

    @property
    def document(self) -> Optional[Mapping[str, Any]]:
        """The document the change made or edited, as SW-Agent describes it (``documentRef``, title, path …)."""
        return self._report_field("document", Mapping)

    @property
    def document_ref(self) -> Optional[str]:
        value = (self.document or {}).get("documentRef")
        return value if isinstance(value, str) and value else None

    @property
    def diagnostic(self) -> Optional[Mapping[str, Any]]:
        return self._report_field("diagnostic", Mapping)

    @property
    def retry_needs_new_key(self) -> bool:
        """SW-Agent answered the job, before its act, that SolidWorks or the user's input was busy. The ledger holds
        that answer under the request key and replays it for the same key: try again as a new job with a new
        ``requestKey`` (for a gear job, the key inside the job), never with :meth:`ServiceTransport.recover`."""
        return self.done and (self.outcome or {}).get("ok") is False and self.error_code in BUSY_CODES \
            and self.act_dispatched is not True

    def whole_outcome(self) -> Mapping[str, Any]:
        """The whole outcome: as it came when not cut, or the file when the file is the whole tool result. Raises
        ``TruncatedResult`` when the file holds only the worker's value (read it with :meth:`job_value`)."""
        outcome = self.outcome
        if outcome is None:
            raise TransportError("This reply carries no outcome (the job has not finished, or it was refused).")
        if not self.truncated:
            return outcome
        if _is_tool_result(self.outcome_full):
            return self.outcome_full
        if self.outcome_full is None:
            raise TruncatedResult("SW-Agent cut the outcome and its whole was not read.")
        raise TruncatedResult("The outcome was cut and its file holds the job's value, not the whole outcome.")

    def job_value(self) -> Any:
        """The entry's ``ctx.SetResult`` value, whole even when the outcome was cut (``result.job_value``)."""
        if self.truncated and self.outcome_full is not None and not _is_tool_result(self.outcome_full):
            return self.outcome_full
        return job_value(self.whole_outcome())

    def landed(self, *, request_key: Optional[str] = None, job: Optional[str] = None) -> JobOutcome:
        """The outcome landed in PLAN-MCP §2.4's layers, with the gear job's own result (``result.land``), and the
        receipt's ``sessionLabel`` (whose work it is) passed on when ``land`` takes it."""
        extra = {"session_label": self.session_label} if _land_takes_session_label() else {}
        if self.truncated and self.outcome_full is not None and not _is_tool_result(self.outcome_full):
            outcome = {k: v for k, v in self.outcome.items() if k not in ("truncated", "fullResultPath")}
            outcome["value"] = self.outcome_full
            return land(outcome, request_key=request_key, job=job, **extra)
        return land(self.whole_outcome(), request_key=request_key, job=job, **extra)

    def __repr__(self) -> str:
        return (f"ServiceResult(operation={self.operation!r}, ok={self.ok}, id={self.job_id!r}, state={self.state!r}, "
                f"changeId={self.change_id!r}, error={self.error_code!r})")


def _land_takes_session_label() -> bool:
    """Whether ``result.land`` takes ``session_label`` (it gains it beside this module; asked, not assumed)."""
    import inspect
    try:
        return "session_label" in inspect.signature(land).parameters
    except (TypeError, ValueError):
        return False


@dataclass
class _Sent:
    """What this transport did with one request key: the frame as sent (for an identical recovery), and its state:
    ``sent`` (no answer yet), ``lost`` (no answer came), ``recorded`` (SW-Agent holds a job), ``refused`` (SW-Agent
    refused it before recording anything), ``conflict`` (SW-Agent holds the key for other input)."""

    frame: bytes
    state: str
    job_id: Optional[str] = None
    operation: str = RUN_EXTENSION_JOB

    def __repr__(self) -> str:                # the frame holds the grant
        return f"_Sent(state={self.state!r}, job_id={self.job_id!r}, operation={self.operation!r})"


def load_owner_token(path: str) -> str:
    """The service's owner token kept in ``path`` (64 hex digits), made there on first use with no access for others.

    SW-Agent keys a service's jobs and request keys by its name and owner token; one token kept across processes is
    what lets a restarted server poll its jobs and keeps a request key from running twice. The file is a secret: keep
    it out of the repository and out of any sidecar."""
    try:
        with open(path, "r", encoding="ascii") as handle:
            token = handle.read().strip()
    except FileNotFoundError:
        token = secrets.token_hex(32)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        descriptor = os.open(path, flags, 0o600)
        with os.fdopen(descriptor, "w", encoding="ascii") as handle:
            handle.write(token + "\n")
        return token
    if not SECRET.fullmatch(token):
        raise ValueError("The owner token file does not hold 64 hexadecimal digits.")
    return token


# --------------------------------------------------------------------------------------------------- the transport

def _identity(path: str) -> str:
    return path


class ServiceTransport:
    """Gear jobs as ``runExtensionJob`` on SW-Agent's agent pipe (PLAN-MCP §2.6, ServiceTransport).

    ``pipe_name`` is the agent pipe (``agent_pipe_name()``, this user's, by default; ``instance`` names a test
    bridge's). ``owner_token`` keeps the service's jobs its own across reconnects and processes (``load_owner_token``);
    a fresh one is made when none is given, which holds for this transport's life only. ``launch_token`` is the
    ``SW_AGENT_SERVICE_TOKEN`` a front end SW-Agent launched (M6) presents. ``connector(name, timeout)`` opens a
    :class:`Pipe` (``WindowsPipe.open``; tests pass their own). ``path_mapper`` turns a ``fullResultPath`` into a path
    this process can open. ``sleep`` and ``clock`` are for tests.

    Use it as a context manager, or call ``start`` and ``close``. ``start`` connects at once, because SW-Agent mints a
    grant (``sw_grant_service``) only for a service that is connected.
    """

    def __init__(self, *, pipe_name: Optional[str] = None, instance: Optional[str] = None,
                 service_name: str = DEFAULT_SERVICE, owner_token: Optional[str] = None,
                 launch_token: Optional[str] = None, operations: Sequence[str] = (RUN_EXTENSION_JOB,),
                 client_version: str = __version__,
                 connector: Optional[Callable[[str, float], Pipe]] = None,
                 path_mapper: Callable[[str], str] = _identity, reply_timeout: float = 30.0,
                 connect_timeout: float = 10.0, reconnect_attempts: int = 3, reconnect_pause: float = 0.5,
                 retries: int = 1, poll_interval: float = 0.25, poll_interval_max: float = 2.0,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
        if not isinstance(service_name, str) or not IDENTIFIER.fullmatch(service_name):
            raise ValueError(f"{service_name!r} is not a service name (1 to 128 ASCII letters, digits, '.', '-', '_').")
        operations = tuple(operations)
        if not operations or len(set(operations)) != len(operations) \
                or any(o not in DELEGATED_OPERATIONS for o in operations):
            raise ValueError(f"operations are distinct names among {', '.join(DELEGATED_OPERATIONS)}.")
        if owner_token is not None and (not isinstance(owner_token, str) or not SECRET.fullmatch(owner_token)):
            raise ValueError("The owner token is 64 hexadecimal digits.")
        if launch_token is not None and (not isinstance(launch_token, str) or not SECRET.fullmatch(launch_token)):
            raise ValueError("The launch token is 64 hexadecimal digits.")
        if not isinstance(client_version, str) or not client_version.strip():
            raise ValueError("The client version is nonblank text.")
        if instance is not None and pipe_name is not None:
            raise ValueError("Name the pipe or the instance, not both.")
        self._pipe_name = pipe_name
        self._instance = instance
        self.service_name = service_name
        self._owner_token = owner_token or secrets.token_hex(32)
        self._launch_token = launch_token
        self.operations = operations
        self._client_version = client_version
        self._connector = connector or (lambda name, timeout: WindowsPipe.open(name, timeout))
        self._paths = path_mapper
        self._reply_timeout = reply_timeout
        self._connect_timeout = connect_timeout
        self._reconnect_attempts = max(1, int(reconnect_attempts))
        self._reconnect_pause = reconnect_pause
        self._retries = max(0, int(retries))
        self._poll_interval = poll_interval
        self._poll_interval_max = max(poll_interval, poll_interval_max)
        self._sleep, self._clock = sleep, clock
        self._lock = threading.RLock()
        self._connection: Optional[ServiceConnection] = None
        self._grant: Optional[str] = None
        self._keys: Dict[str, _Sent] = {}
        self.connections = 0                  # connections opened and greeted, the first included
        self.agreement: Optional[Agreement] = None

    def __repr__(self) -> str:
        return (f"ServiceTransport(service={self.service_name!r}, connected={self.connected}, "
                f"grant={'held' if self._grant else 'none'}, connections={self.connections})")

    # --- life

    def __enter__(self) -> "ServiceTransport":
        try:
            self.start()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def start(self) -> Agreement:
        """Connect and greet now. Returns the agreement."""
        with self._lock:
            return self._ensure().agreement

    def close(self) -> None:
        with self._lock:
            connection, self._connection = self._connection, None
            if connection is not None:
                connection.close()

    @property
    def connected(self) -> bool:
        return self._connection is not None and not self._connection.broken

    @property
    def submitted(self) -> Tuple[str, ...]:
        """The request keys this transport sent, in order."""
        return tuple(self._keys)

    def key_state(self, request_key: str) -> Optional[str]:
        """What happened to a request key here: sent, lost, recorded, refused, conflict, or None if never sent."""
        sent = self._keys.get(request_key)
        return sent.state if sent is not None else None

    # --- the grant

    def set_grant(self, grant: str) -> None:
        """Hand over the grant the agent's session asked SW-Agent for (``sw_grant_service``, PLAN-MCP ``gear_box
        {grant}``). It is checked for form only; SW-Agent checks the rest when a job uses it."""
        if not isinstance(grant, str) or not GRANT.fullmatch(grant):
            raise ValueError("A grant is the 64 lower-case hexadecimal digits sw_grant_service returned.")
        self._grant = grant

    def clear_grant(self) -> None:
        self._grant = None

    @property
    def has_grant(self) -> bool:
        return self._grant is not None

    # --- the connection

    def _hello(self) -> Dict[str, Any]:
        service: Dict[str, Any] = {"name": self.service_name, "ownerToken": self._owner_token,
                                   "versions": [SERVICE_VERSION], "operations": list(self.operations)}
        if self._launch_token is not None:
            service["launchToken"] = self._launch_token
        return {"role": "app", "protocol": HELLO_PROTOCOL, "client": self._client_version,
                "sessionId": str(uuid.uuid4()), "caller": "windows", "service": service}

    def _name(self) -> str:
        if self._pipe_name is None:
            self._pipe_name = agent_pipe_name(instance=self._instance)
        return self._pipe_name

    def _ensure(self) -> ServiceConnection:
        if self._connection is not None and not self._connection.broken:
            return self._connection
        self._connection = None
        name = self._name()                   # outside the loop: no SID, or not Windows, is not worth a retry
        last: Optional[BaseException] = None
        for attempt in range(self._reconnect_attempts):
            if attempt:
                self._sleep(self._reconnect_pause * (2 ** (attempt - 1)))
            try:
                pipe = self._connector(name, self._connect_timeout)
            except ServiceUnavailable as error:
                last = error
                continue
            try:
                connection = ServiceConnection.greet(pipe, self._hello(), self.operations,
                                                     timeout=min(HELLO_TIMEOUT, self._connect_timeout))
            except (ConnectionLost, ServiceTimeout, ServiceProtocolError) as error:
                last = error
                continue
            self._connection, self.agreement = connection, connection.agreement
            self.connections += 1
            return connection
        raise ServiceUnavailable(f"SW-Agent's service pipe could not be reached in {self._reconnect_attempts} "
                                 f"attempt(s): {last}") from last

    def _exchange(self, frame: bytes, *, retry: bool) -> Dict[str, Any]:
        with self._lock:
            tries = 0
            while True:
                connection = self._ensure()
                try:
                    return connection.exchange(frame, self._reply_timeout)
                except (ConnectionLost, ServiceTimeout, ServiceProtocolError):
                    self._connection = None
                    if not retry or tries >= self._retries:
                        raise
                    tries += 1

    # --- reads

    def poll(self, job_id: str) -> ServiceResult:
        """``service.poll`` once, for a job id (``j_``) this service submitted. Asked again once if the reply was
        lost. A finished job's cut outcome is read whole."""
        if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
            raise ValueError(f"{job_id!r} is not a job id (j_ and a ULID) to poll.")
        reply = self._exchange(encode_frame({"type": "service.poll", "jobId": job_id}), retry=True)
        result = self._receipt("poll", reply, job_id=job_id, operation=self._operation_of(job_id))
        return self._complete(result) if result.done else result

    def _operation_of(self, job_id: str) -> Optional[str]:
        """The operation this transport submitted ``job_id`` as; None for a job it did not send (another process's,
        under the same owner token), whose receipt may then name any operation agreed for this connection."""
        for sent in self._keys.values():
            if sent.job_id == job_id:
                return sent.operation
        return None

    def cancel(self, job_id: str) -> ServiceResult:
        """``service.cancel`` for a job id this service submitted. Its answer is not the job's end; poll for that."""
        if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
            raise ValueError(f"{job_id!r} is not a job id (j_ and a ULID) to cancel.")
        reply = self._exchange(encode_frame({"type": "service.cancel", "jobId": job_id}), retry=True)
        if not isinstance(reply.get("ok"), bool):
            raise ServiceProtocolError("SW-Agent answered the cancel without an ok field.")
        return ServiceResult("cancel", reply)

    def settle(self, job_id: str, *, wait_seconds: float) -> ServiceResult:
        """Poll a job until it is done or ``wait_seconds`` pass (``StillPending`` names it then)."""
        return self._settle(self.poll(job_id), self._clock() + wait_seconds)

    # --- writes

    def submit(self, job: Any, route: ExtensionRoute, *, request_key: Optional[str] = None) -> ServiceResult:
        """Send ``job`` once by ``route`` and return SW-Agent's first answer: a receipt (pending or done), or a refusal.

        Raises ``NoGrant`` with no grant, ``GrantRefused`` when SW-Agent refused it (the key is freed),
        ``RequestKeyConflict`` when SW-Agent holds the key for other input, ``DuplicateSubmission`` for a key already
        sent, and ``AcknowledgementLost`` when no answer came (``recover(key)`` asks again)."""
        if self._grant is None:
            raise NoGrant(f"runExtensionJob needs a grant for the agent's session. Ask SW-Agent for one with "
                          f"sw_grant_service (service \"{self.service_name}\", Developer extensions on) and hand it "
                          "over; this service must be connected when it is asked for.")
        data = route.input(job)
        key = request_key_for(data["job"], request_key)
        return self._submit_frame(RUN_EXTENSION_JOB, data, key)

    def submit_operation(self, operation: str, data: Mapping[str, Any], *, request_key: Optional[str] = None
                         ) -> ServiceResult:
        """Send one delegated operation other than ``runExtensionJob`` once, under the grant, and return SW-Agent's
        first answer: ``runSnippet`` (``sw_run_snippet``'s arguments; the first-save set of SPEC/09 X3.3),
        ``describeDocument`` (``{target}``) or ``cleanupChange`` (``{changeId, artifactRefs}``). The input is
        ``data`` as the bridge binds it to the tool's schema (``ServicePipeSession.SubmitDelegated``); a request key
        is never put in it. Every promise of :meth:`submit` holds: the key is sent once, the grant only in the frame,
        a refused grant frees the key, a lost answer is recovered with :meth:`recover`."""
        if self._grant is None:
            raise NoGrant(f"{operation} needs a grant for the agent's session. Ask SW-Agent for one with "
                          f"sw_grant_service (service \"{self.service_name}\", Developer extensions on) and hand it "
                          "over; this service must be connected when it is asked for.")
        if operation == RUN_EXTENSION_JOB:
            raise ValueError("runExtensionJob is sent with submit(job, route).")
        if operation not in DELEGATED_OPERATIONS:
            raise ValueError(f"{operation!r} is not one of SW-Agent's service operations.")
        if operation not in self.operations:
            raise ValueError(f"{operation} was not asked for in this service's hello (operations: "
                             f"{', '.join(self.operations)}).")
        if not isinstance(data, Mapping):
            raise ValueError("A service operation's input is a JSON object.")
        data = dict(data)
        if "requestKey" in data:
            raise ValueError("The request key goes on the submit frame, never in the input.")
        _compact(data)                        # JSON, finite, no lone surrogate
        key = request_key if request_key is not None else new_request_key()
        if not isinstance(key, str) or not IDENTIFIER.fullmatch(key):
            raise ValueError(f"A service request key is 1 to 128 ASCII letters, digits, '.', '-' or '_', not {key!r}.")
        return self._submit_frame(operation, data, key)

    def run_operation(self, operation: str, data: Mapping[str, Any], *, request_key: Optional[str] = None,
                      wait_seconds: float = 180.0) -> ServiceResult:
        """``submit_operation``, then wait up to ``wait_seconds`` as :meth:`run` does (``StillPending`` names the job
        when it had not finished: a first save or a cleanup waits on the user's answer in SW-Agent's tray)."""
        deadline = self._clock() + wait_seconds
        return self._settle(self.submit_operation(operation, data, request_key=request_key), deadline)

    def _submit_frame(self, operation: str, data: Dict[str, Any], key: str) -> ServiceResult:
        if holds_secret(data, self._grant) or holds_secret(key, self._grant):
            raise ValueError("The request holds the grant's text; a grant travels only in the frame's grant field.")
        if holds_secret(data, self._owner_token) or holds_secret(key, self._owner_token):
            raise ValueError("The request holds the service's owner token, which travels only in the hello.")
        frame = encode_frame({"type": "service.submit", "requestKey": key, "operation": operation,
                              "input": data, "grant": self._grant})
        with self._lock:
            known = self._keys.get(key)
            if known is not None and known.state != "refused":
                raise DuplicateSubmission(f"Request {key} was sent already ({known.state}); it is never sent twice "
                                          "(recover() asks again after a lost answer).")
            self._keys.pop(key, None)
            self._keys[key] = _Sent(frame, "sent", operation=operation)
            return self._send(key)

    def run(self, job: Any, route: ExtensionRoute, *, request_key: Optional[str] = None,
            wait_seconds: float = 180.0) -> ServiceResult:
        """``submit``, then wait up to ``wait_seconds`` for the job to finish. Returns the settled result, ok or not
        (``result.succeeded``); a refusal before admission is returned as it came. Raises as ``submit`` does, and
        ``StillPending`` when the job had not finished, ``TruncatedResult`` when its whole outcome could not be read."""
        deadline = self._clock() + wait_seconds
        return self._settle(self.submit(job, route, request_key=request_key), deadline)

    def recover(self, request_key: str, *, wait_seconds: float = 180.0) -> ServiceResult:
        """Send again, byte for byte, a submission whose answer never came. SW-Agent's ledger answers a key it holds
        with the job it recorded (whatever grant comes with it) and records the job only if it never arrived."""
        with self._lock:
            sent = self._keys.get(request_key)
            if sent is None or sent.state != "lost":
                raise TransportError(f"Request {request_key} did not lose its answer here; it is not sent again.")
            sent.state = "sent"
            result = self._send(request_key, recovering=True)
        return self._settle(result, self._clock() + wait_seconds)

    def _send(self, key: str, *, recovering: bool = False) -> ServiceResult:
        sent = self._keys[key]
        try:
            reply = self._exchange(sent.frame, retry=False)
        except (ConnectionLost, ServiceTimeout, ServiceProtocolError) as error:
            sent.state = "lost"
            raise AcknowledgementLost(f"Request {key} was sent and no answer came ({error}); it may have been taken. "
                                      "It is not sent again: recover() asks SW-Agent for it by its key.",
                                      request_key=key) from error
        except (ServiceUnavailable, ServiceRefused):
            # This frame was not written now. On a first submission nothing can have been recorded, so the key is
            # free again. On a recovery the first sending may have been recorded: the key stays lost, for recover().
            sent.state = "lost" if recovering else "refused"
            raise
        if reply.get("ok") is False and not isinstance(reply.get("id"), str):
            error = reply.get("error") if isinstance(reply.get("error"), Mapping) else {}
            code, message = error.get("code"), error.get("message") or ""
            if not isinstance(code, str):
                sent.state = "lost"
                raise ServiceProtocolError("SW-Agent refused the submission without an error code.")
            if message == KEY_CONFLICT:
                sent.state = "conflict"
                raise RequestKeyConflict(f"SW-Agent holds request {key} for different input; it is not sent again "
                                         "under that key.")
            if code == "bridge_unavailable":
                sent.state = "lost"             # its records could not be read: whether it was taken is unknown
                return ServiceResult("submit", reply)
            sent.state = "refused"
            if code == "invalid_argument" and message.startswith(GRANT_REFUSALS):
                raise GrantRefused(message)
            return ServiceResult("submit", reply)
        result = self._receipt("submit", reply, request_key=key, operation=sent.operation)
        sent.state, sent.job_id = "recorded", result.job_id
        return self._complete(result) if result.done else result

    # --- answers

    def _receipt(self, kind: str, reply: Dict[str, Any], *, job_id: Optional[str] = None,
                 request_key: Optional[str] = None, operation: Optional[str] = RUN_EXTENSION_JOB) -> ServiceResult:
        """Check a receipt against what was asked; a mismatch is a protocol error, the job's id kept in the sentence.
        ``operation`` is the one submitted; None (a poll for a job sent by another process) admits any operation
        agreed for this connection."""
        result = ServiceResult(kind, reply)
        if not isinstance(reply.get("ok"), bool):
            raise ServiceProtocolError(f"SW-Agent answered the {kind} without an ok field.")
        if not result.ok:
            error = reply.get("error")
            if not isinstance(error, Mapping) or not isinstance(error.get("code"), str):
                raise ServiceProtocolError(f"SW-Agent refused the {kind} without an error code.")
            return result
        problems = []
        if result.job_id is None or not JOB_ID.fullmatch(result.job_id):
            problems.append(f"names job {reply.get('id')!r}, not a job id")
        elif job_id is not None and result.job_id != job_id:
            problems.append(f"is for job {result.job_id}, not {job_id}")
        if result.state is None:
            problems.append("has no state")
        if (reply.get("operation") != operation if operation is not None
                else reply.get("operation") not in self.operations):
            problems.append(f"is for operation {reply.get('operation')!r}")
        if request_key is not None and reply.get("requestKey") != request_key:
            problems.append(f"names request {reply.get('requestKey')!r}, not {request_key}")
        if reply.get("client") != self.service_name:
            problems.append(f"names service {reply.get('client')!r}")
        change = reply.get("changeId")
        if change is not None and (not isinstance(change, str) or not CHANGE_ID.fullmatch(change)
                                   or (result.job_id and change[2:] != result.job_id[2:])):
            problems.append(f"names change {change!r}, which is not this job's")
        if result.done and not (isinstance(reply.get("outcome"), Mapping)
                                and isinstance(reply["outcome"].get("ok"), bool)):
            problems.append("is done with no outcome")
        # Every job this transport sends carries the agent's grant, and runExtensionJob cannot run without one, so its
        # receipt names the agent session the grant belongs to (ServicePipeSession.Reply). One that does not was not
        # run as the agent's work.
        if (operation is not None or reply.get("operation") == RUN_EXTENSION_JOB) \
                and not (isinstance(reply.get("sessionLabel"), str) and SESSION_LABEL.fullmatch(reply["sessionLabel"])):
            problems.append(f"names agent session {reply.get('sessionLabel')!r}, not the grant's (s- and 12 hex "
                            "digits)")
        if problems:
            raise ServiceProtocolError(f"SW-Agent's receipt for job {result.job_id or '?'} "
                                       + "; ".join(problems) + ".")
        return result

    def _settle(self, result: ServiceResult, deadline: float) -> ServiceResult:
        interval = self._poll_interval
        while result.pending:
            job_id = result.job_id
            remaining = deadline - self._clock()
            if remaining <= 0:
                waiting = " for the user's approval in SW-Agent's tray" if result.state == CONFIRMING else ""
                raise StillPending(f"Job {job_id} had not finished when the wait ended (state {result.state}"
                                   f"{waiting}); poll it, never send it again.", job_id=job_id, payload=result.payload)
            self._sleep(min(interval, remaining))
            interval = min(interval * 1.5, self._poll_interval_max)
            try:
                result = self.poll(job_id)
            except (ConnectionLost, ServiceTimeout, ServiceProtocolError, ServiceUnavailable) as error:
                raise StillPending(f"Job {job_id} was polled and no answer came ({error}); poll it, never send it "
                                   "again.", job_id=job_id, payload=result.payload) from error
        return result

    def _complete(self, result: ServiceResult) -> ServiceResult:
        """Read a cut outcome's whole from ``fullResultPath``; never hand on the cut text as the outcome."""
        if not result.truncated:
            return result
        path = (result.outcome or {}).get("fullResultPath")
        # The cut receipt still holds SW-Agent's receipt fields; they go with the exception, so a caller that cannot
        # have the whole keeps the job, the change and what was left (never the cut text as the result).
        if not isinstance(path, str) or not path:
            raise OutcomeUnread(f"SW-Agent cut job {result.job_id}'s outcome and saved no whole copy.", result)
        try:
            with open(self._paths(path), "rb") as handle:
                raw = handle.read(MAX_RESULT_FILE_BYTES + 1)
            if len(raw) > MAX_RESULT_FILE_BYTES:
                raise ValueError("the file is larger than any result SW-Agent writes")
            whole = _strict_loads(raw.decode("utf-8-sig"))
        except (OSError, UnicodeDecodeError, ValueError) as error:
            raise OutcomeUnread(f"SW-Agent cut job {result.job_id}'s outcome and its whole copy could not be read "
                                f"({type(error).__name__}).", result) from None
        return ServiceResult(result.operation, result.payload, whole)


__all__ = [
    "Agreement", "ConnectionLost", "ExtensionRoute", "GrantRefused", "NoGrant", "OutcomeUnread", "Pipe",
    "RequestKeyConflict",
    "ServiceConnection", "ServiceProtocolError", "ServiceRefused", "ServiceResult", "ServiceTimeout",
    "ServiceTransport", "ServiceUnavailable", "WindowsPipe", "agent_pipe_name", "current_user_sid", "encode_frame",
    "holds_secret", "job_data", "load_owner_token", "read_frame", "request_key_for",
]
