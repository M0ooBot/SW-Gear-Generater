r"""The live gear tools (PLAN-MCP §1.2, M5): ``gear_make``, ``gear_save``, ``gear_discard`` and ``gear_job``, through
SW-Agent's service pipe under the agent's grant (``jobs.service.ServiceTransport``; §2.6, ServiceTransport).

What each sends, and by which of SW-Agent's routes (SW-Agent 690c698, read for this module):

* ``gear_make``: ``runExtensionJob`` of the worker library's ``part.build`` entry with the gear's data-only job
  (``jobs.parts.part_build_job``): isolated part creation, ``newDocument: "part"``, agent-v1, agent-managed, the one
  preference the entry declares. No tray approval. Only a gear form the capabilities file says is qualified
  (:mod:`.live_config`) is sent.
* ``gear_save``: first ``describeDocument`` of each gear's ``documentRef`` (a stale reference marks the gear gone),
  then one ``runSnippet`` on SW-Agent's first-save-set route (SPEC/09 X3.3): ``effects: "writes-new-files"``, the
  documents as targets, an existing ``outputFolder``, ``params.fileNames`` one leaf per target, ``overwrite: false``,
  and ``Kit.Docs.FirstSaveOwned(documentRef, path)`` per target, the reviewed form SW-Agent's own acceptance
  (``tools/e3-assembly-save-set.py``) sends. SW-Agent asks the user once, in its tray, for the set.
* ``gear_discard``: ``cleanupChange`` with the change id and the artifact SW-Agent retained the document under. SW-Agent
  confirms a cleanup in its tray and closes only what the change made, while it is as the change left it.
* ``gear_job``: ``connect`` (the hello; SW-Agent mints a grant only for a connected service), ``status`` (poll and
  land), ``cancel``, ``recover`` (the identical frame again after a lost answer).

**Approvals and grants are SW-Agent's.** This module never answers a tray prompt, never treats a pending job as done,
never re-sends a request, and never invents a grant: it uses the one the agent handed over with ``gear_box {grant}``,
and when SW-Agent refuses it, says SW-Agent's sentence. A save or cleanup the user has not answered comes back
``pending`` with its job id (SW-Agent's own form: ``ok``, ``pending: true``, the id and the stage).

**Three layers of failure** stay apart (§2.4): SW-Agent refused or lost the job (its code is passed on), the job ran
and a step failed (the step and SolidWorks' sentence), or the tool's own judgement. A job's result that cannot be read
whole is never taken as a result.

**A gear is built only when Python's judgement passes** (§2.1, "Python judges afterwards"). A clean ``part.build`` is
judged by :func:`verification_problems`: its read-back by ``jobs.result.read_problems`` against the ``expect`` the job
was sent with (kept on the job), and the user's preference put back as the job reported it. A gear that fails is
``failed``, never ``built``, so gear_save refuses it, and its part stays retained for gear_discard. A failure says only
what SW-Agent's report and the job's result name: what was done (no count when the result carries none), what SW-Agent
retained, and whether the job reached SolidWorks. A make SW-Agent did not run and that retained nothing is ``refused``,
and its id is free again.

Nothing here imports ``swcom``, ``swbuild`` or pywin32: SW-Agent's worker is the only SolidWorks driver.
"""

from __future__ import annotations

import json
import ntpath
import os
import re
import weakref
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from ..gears import kind_for
from ..jobs import parts as part_jobs
from ..jobs import service
from ..jobs.model import JobError
from ..jobs.result import LAYER_CLEAN, LAYER_JOB, ResultError, read_problems
from ..jobs.transport import AcknowledgementLost, DuplicateSubmission, StillPending, TruncatedResult, new_request_key
from ..spec import InputError, sanitize_stem
from ..store import same_path
from . import live_config, live_schemas, live_state, paths, schemas, tools
from .live_config import Capabilities
from .live_state import LiveGear, LiveJob, LiveState

OPERATIONS = (service.RUN_EXTENSION_JOB, "runSnippet", "describeDocument", "cleanupChange")
PART_SUFFIX = ".SLDPRT"
DESCRIBE_WAIT = 60

# Codes this module adds beside SW-Agent's own (which are passed on as they come).
NO_GRANT = "no_grant"
GRANT_REFUSED = "grant_refused"
UNAVAILABLE = "sw_agent_unavailable"
NOT_QUALIFIED = "not_qualified"
UNREADABLE = "result_unreadable"
LOST = "acknowledgement_lost"
NOT_OFFERED = "not_offered"
VERIFY_FAILED = "verification_failed"

# PLAN-MCP §2.4's third layer, beside result.LAYER_SW_AGENT and LAYER_JOB: the job ran clean, SW-Agent recorded the
# change as verified, and this server's judgement of what the job read back failed it.
LAYER_VERIFY = "verification"

# describeDocument could not resolve a documentRef because the document is no longer open as it was. SW-Agent
# (690c698) reports that as ``preflight_failed`` with AgentDocuments' sentence (``Resolve``: "Document reference '…' is
# stale or unavailable on this worker"; ``Observe``: "… no longer in this SolidWorks instance's open inventory").
# ToolDispatcher.DescribeFailure gives every failed describe ``diagnostic.kind: "identity"``, a busy SolidWorks
# included, so the kind alone does not say the document is gone.
STALE_CODE = "preflight_failed"
STALE_SENTENCES = ("is stale or unavailable on this worker", "no longer in this SolidWorks instance's open inventory")

GRANT_HOW = ("Call gear_job {action: connect}, then SW-Agent's sw_grant_service {service: \"gear-generator\", "
             "effects: \"modifies-models\"} (Developer extensions on), and hand the grant over with gear_box {action: "
             "grant}.")


def default_owner_token_file() -> str:
    """Where the service's owner token is kept between processes: the user's local data, never the repository."""
    if os.name == "nt":
        root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(root, "GearGenerator", "mcp-service.owner")
    root = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(root, "gear-generator", "mcp-service.owner")


def default_transport(capabilities: Capabilities) -> service.ServiceTransport:
    """The production transport: SW-Agent's agent pipe for this user, the gear service's name and a kept owner token."""
    settings = capabilities.service
    path = settings.owner_token_file or default_owner_token_file()
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    return service.ServiceTransport(service_name=settings.name, instance=settings.instance,
                                    owner_token=service.load_owner_token(path), operations=OPERATIONS,
                                    path_mapper=paths.default_local())


# What a submission raises when SW-Agent cannot have recorded it: no grant, a grant SW-Agent refused, a pipe that would not
# open or greet, a request this side refused to write, a key already used. Anything else may come after the job was taken.
BEFORE_SENDING = (service.NoGrant, service.GrantRefused, service.ServiceUnavailable, service.ServiceRefused,
                  DuplicateSubmission, service.RequestKeyConflict, ValueError)


def pending(summary: str, job: LiveJob, **fields: Any) -> Dict[str, Any]:
    """SW-Agent's pending form: ok, ``pending: true``, the job's id and stage. Not success: poll it."""
    return tools.ok(summary, pending=True, jobId=job.job_id, stage=job.stage, requestKey=job.request_key, **fields)


class Live:
    """The live tools' link to SW-Agent, one per server process, and each agent session's gears and jobs.

    ``transport_factory(capabilities)`` makes the transport the first time one is needed (:func:`default_transport`;
    tests pass a fake bridge's). One transport serves every session: its owner token is the service's, and each job
    goes under the grant of the session that sends it (set before every submission; a call is answered before the
    next is read). What one session built, saved or sent is its own (:meth:`state_for`): another session neither
    sees nor polls nor discards it."""

    def __init__(self, capabilities: Capabilities = live_config.DEFAULT,
                 transport_factory: Optional[Callable[[Capabilities], Any]] = None, *, installed: bool = False) -> None:
        self.capabilities = capabilities
        self.installed = installed
        self._states: Dict[int, Tuple[Any, LiveState]] = {}
        self._factory = transport_factory or default_transport
        self._transport: Any = None
        # The assembly tools this record qualifies a step of (live_config.Capabilities.assembly_tools), listed after
        # the part tools; fixed for the process, as an extension's tools are (SPEC/09 X5.2).
        self.assembly_offered: Tuple[str, ...] = capabilities.assembly_tools()
        self.save_definition = live_schemas.save_definition(assembly=bool(capabilities.assembly_save()),
                                                          frame=bool(capabilities.step(live_config.STEP_LAYOUT)))
        self.tools = [self.save_definition if tool["name"] == "gear_save" else tool for tool in live_schemas.TOOLS]
        if self.assembly_offered:
            from . import live_assembly_schemas
            self.tools += [live_assembly_schemas.BY_NAME[n] for n in self.assembly_offered]
        if installed:
            self.tools = [live_schemas.installed_definition(definition) for definition in self.tools]
        self._definitions = {definition["name"]: definition for definition in self.tools}

    def state_for(self, session: tools.Session) -> LiveState:
        """The live state of one agent session, kept while the session object lives (the server drops the least
        recent of many routed sessions; their state goes with them)."""
        for key in [k for k, (ref, _) in self._states.items() if ref() is None]:
            del self._states[key]
        held = self._states.get(id(session))
        if held is None or held[0]() is not session:
            held = (weakref.ref(session), LiveState())
            self._states[id(session)] = held
        return held[1]

    # -- the registry the server reads ------------------------------------------------------------------------------

    tools = live_schemas.TOOLS

    def handles(self, name: str) -> bool:
        return name in HANDLERS or name in self.assembly_offered

    def refusal(self, name: str) -> Optional[str]:
        """Why a SolidWorks tool this build does not offer is refused, said honestly; None for one it offers."""
        if name not in live_config.ASSEMBLY_TOOLS or name in self.assembly_offered:
            return None
        entries = ", ".join(self.capabilities.worker_entries)
        declared = (f"Gear Generator's worker library is declared with the entries {entries} "
                    f"({self.capabilities.source})")
        if name == "gear_attach":
            return (f"{name} is not offered: the capabilities record must qualify face attachment, assembly read, "
                    f"and locator reads through {live_config.INSPECTION_EXTENSION}. {declared}. Nothing was done.")
        if name == "gear_check":
            return (f"{name} is not offered: the capabilities record must qualify the assembly read and at least "
                    f"one of interference or turn through {live_config.INSPECTION_EXTENSION}. "
                    f"{declared}. Nothing was done.")
        step = ("the selection read" if name == "gear_selection"
                else "an assembly step (layout, create, place, read, mesh)")
        return (f"{name} is not offered: the capabilities record qualifies {step} nowhere, and an assembly job is sent "
                f"only for a step its evidence covers (docs/PLAN-MCP.md §5, M2 and M3). {declared}; the assembly "
                "entries are not in the manifest committed today. Nothing was done.")

    @property
    def transport(self) -> Any:
        if self._transport is None:
            self._transport = self._factory(self.capabilities)
        return self._transport

    def clear_call_grant(self) -> None:
        if self._transport is not None:
            self._transport.clear_grant()

    def call(self, session: tools.Session, name: str, arguments: Mapping[str, Any]) -> Dict[str, Any]:
        """One live tool call, its arguments held to its schema first, its result scrubbed of any piece of the
        session's grant as the design tools' are (:func:`tools.scrub`). Never raises."""
        return tools.scrub(self._call(session, name, arguments), [session.grant])

    def _call(self, session: tools.Session, name: str, arguments: Mapping[str, Any]) -> Dict[str, Any]:
        if name in HANDLERS:
            handler = HANDLERS[name]
        else:
            from . import live_assembly
            handler = live_assembly.HANDLERS[name]
        definition = self._definitions[name]
        problems = schemas.check(definition["inputSchema"], arguments)
        if problems:
            return tools.failed(tools.INVALID, problems[0], f"{name} was not run: {problems[0]}", problems=problems)
        try:
            return handler(self, session, dict(arguments))
        except (InputError, JobError) as exc:
            return tools.failed(tools.INVALID, str(exc))
        except service.NoGrant:
            if self.installed:
                return tools.failed(NO_GRANT, "SW-Agent did not authorize this CAD call. Nothing was sent.")
            why = ("the grant handed over has run out by the minutes it was given with" if session.grant
                   else "none is held")
            return tools.failed(NO_GRANT, f"{name} needs the agent session's grant and {why}. Nothing was sent. "
                                          f"{GRANT_HOW}")
        except service.GrantRefused as exc:
            if self.installed:
                return tools.failed(GRANT_REFUSED, f"SW-Agent refused the routed grant: {exc} Nothing was recorded.")
            return tools.failed(GRANT_REFUSED, f"SW-Agent refused the grant: {exc} Nothing was recorded, so the same "
                                               f"request may go again with a new grant. {GRANT_HOW}")
        except (service.ServiceUnavailable, service.ServiceRefused) as exc:
            return tools.failed(UNAVAILABLE, f"SW-Agent's service pipe could not be used: {exc}")
        except (service.ConnectionLost, service.ServiceTimeout, service.ServiceProtocolError) as exc:
            return tools.failed(UNAVAILABLE, f"SW-Agent's service pipe failed: {exc}")
        except TruncatedResult as exc:
            return tools.failed(UNREADABLE, f"{exc} A cut result is never taken as the result.")
        except (DuplicateSubmission, service.RequestKeyConflict) as exc:
            return tools.failed(tools.FAILED, str(exc))
        except Exception as exc:  # noqa: BLE001 - a tool answers with a sentence, never a traceback
            return tools.failed(tools.FAILED, f"{name} failed unexpectedly: {type(exc).__name__}: {exc}")

    # -- shared --------------------------------------------------------------------------------------------------

    def _wait(self, args: Mapping[str, Any]) -> int:
        return int(args.get("waitSeconds", self.capabilities.service.wait_seconds))

    def _granted(self, session: tools.Session) -> Any:
        grant = session.live_grant()                    # "" once the minutes it was handed over with have passed
        transport = self.transport
        if not grant:
            transport.clear_grant()
            raise service.NoGrant("no grant")
        transport.set_grant(grant)
        return transport

    def _new_job(self, state: LiveState, what: str, gears: Tuple[str, ...], key: str, **detail: Any) -> LiveJob:
        job = LiveJob(request_key=key, what=what, gears=gears, detail=dict(detail))
        state.jobs[key] = job
        return job

    def _send(self, job: LiveJob, send: Callable[[], Any]) -> Optional[Any]:
        """Send once and settle. The result when SW-Agent answered for good; None when the job is pending (its id and
        stage are kept) or its answer was lost (kept by its request key, for ``gear_job recover``). Anything else
        SW-Agent or the pipe refused is raised, and the job is marked refused: SW-Agent recorded nothing."""
        try:
            result = send()
        except StillPending as exc:
            job.job_id, job.state = exc.job_id, "pending"
            job.stage = str(exc.payload.get("state") or "")
            job.change_id = str(exc.payload.get("changeId") or "")
            return None
        except AcknowledgementLost:
            job.state = "lost"
            return None
        except BEFORE_SENDING:
            job.state = "refused"
            raise
        except Exception as exc:
            # After the frame went: SW-Agent may hold the job, and may have run it. Never "nothing was recorded".
            job.state = "unreadable"
            job.job_id = getattr(exc, "job_id", None) or job.job_id
            job.change_id = getattr(exc, "change_id", None) or job.change_id
            raise
        job.job_id = result.job_id or ""
        job.change_id = result.change_id or ""
        job.stage = result.state or ""
        return result

    def land(self, state: LiveState, job: LiveJob, result: Any) -> Dict[str, Any]:
        """Land a job SW-Agent finished (or refused before admission) in the session's state; its envelope is kept,
        so a later ``gear_job`` for it answers the same."""
        job.state = "done" if result.job_id else "refused"
        job.stage = result.state or job.stage
        job.change_id = result.change_id or job.change_id
        lander = LANDERS.get(job.what)
        if lander is None:
            from . import live_assembly
            lander = live_assembly.LANDERS[job.what]
        envelope = lander(state, job, result)
        job.result = envelope
        return envelope

    def unsettled(self, job: LiveJob) -> Dict[str, Any]:
        """The answer for a job sent and not finished, or whose answer was lost."""
        names = ", ".join(job.gears)
        if job.state == "lost":
            return tools.failed(LOST, f"The {job.what} of {names} was sent and SW-Agent's answer never came; it may "
                                      f"have been taken. It is not sent again: recover it with gear_job {{action: "
                                      f"recover, requestKey: \"{job.request_key}\"}}.", requestKey=job.request_key,
                                gears=list(job.gears))
        waiting = (" waiting for the user's answer in SW-Agent's tray" if job.stage == service.CONFIRMING
                   else f" (stage {job.stage})" if job.stage else "")
        return pending(f"The {job.what} of {names} is still running{waiting}: job {job.job_id}. It is not done; poll "
                       f"it with gear_job {{jobId: \"{job.job_id}\"}}.", job, gears=list(job.gears),
                       **({"changeId": job.change_id} if job.change_id else {}))


# -- reading SW-Agent's outcome ----------------------------------------------------------------------------------


def _outcome(result: Any) -> Mapping[str, Any]:
    """The outcome's own fields (document, artifacts, files …), whole when SW-Agent cut it and the whole was read."""
    try:
        return result.whole_outcome()
    except TruncatedResult:
        return result.outcome or {}


def _document(outcome: Mapping[str, Any]) -> Dict[str, Any]:
    """SW-Agent's document state wherever a result carries it: at the top (a tool's flattened value), under
    ``document``, or under ``value``."""
    for candidate in (outcome, outcome.get("document"), outcome.get("value")):
        if isinstance(candidate, Mapping) and isinstance(candidate.get("documentRef"), str):
            return dict(candidate)
    return {}


def _artifacts(outcome: Mapping[str, Any],
               keys: Tuple[str, ...] = ("artifacts", "retainedArtifacts")) -> List[Dict[str, Any]]:
    """SW-Agent's artifacts: ``artifacts`` (what the change made, ``{artifactRef, changeId, document}``) and
    ``retainedArtifacts`` (what a change that failed after its act kept for cleanup, ``{artifactRef, detail}``)."""
    found = []
    for key in keys:
        for item in outcome.get(key) or ():
            if isinstance(item, Mapping) and isinstance(item.get("artifactRef"), str):
                found.append(dict(item))
    return found


def _error(result: Any) -> Tuple[str, str]:
    return result.error_code or "extension_failed", result.error_message or "SW-Agent gave no reason."


def _stale(code: str, message: str) -> bool:
    """Whether a failed describe says the documentRef no longer names an open document (see :data:`STALE_SENTENCES`)."""
    return code == STALE_CODE and any(sentence in message for sentence in STALE_SENTENCES)


# -- gear_make ----------------------------------------------------------------------------------------------------


def _design_args(args: Mapping[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in args.items() if k not in ("id", "waitSeconds")}


def gear_make(live: Live, session: tools.Session, args: Dict[str, Any]) -> Dict[str, Any]:
    state = live.state_for(session)
    gear_id = args["id"]
    held = state.gears.get(gear_id)
    # A failed gear SW-Agent named no artifact for cannot be discarded through this server; its id is not held hostage.
    if held is not None and held.state not in live_state.REUSABLE and not (held.state == live_state.FAILED
                                                                         and not held.artifact_ref):
        return tools.failed(tools.INVALID, f"Gear {gear_id} is {held.state} already"
                                           f"{f' ({held.title})' if held.title else ''}; discard it first, or give "
                                           "another id. Nothing was sent.", gear=held.as_json())
    described = tools.describe(session, _design_args(args))
    if not described["ok"]:
        return described                                       # the gear does not work out: nothing is sent
    spec = tools.gear_spec(_design_args(args))
    kind = kind_for(spec)
    recipe = kind.recipe_for(spec)
    gear_class = live_config.classify(spec, recipe, kind.derive(spec))
    entry, why = live_config.coverage(live.capabilities, gear_class)
    if entry is None:
        return tools.failed(NOT_QUALIFIED, why + " Nothing was sent.", gear={"id": gear_id, "class": gear_class.as_json()},
                            qualified=[p.as_json() for p in live.capabilities.parts])
    key = new_request_key()
    job_text = part_jobs.part_build_job(spec, key)           # refused here, before anything reaches SW-Agent
    transport = live._granted(session)
    stem = spec.stem()
    route = service.ExtensionRoute(
        entry=live_config.ENTRY_BUILD, extension=live.capabilities.service.extension,
        purpose=f"Gear Generator gear_make: build gear {gear_id} ({stem}) as a new part.",
        summary=[f"Build gear {gear_id}: {stem}, {gear_class.words()}.",
                 "Nothing is saved; the part is left open, untitled."],
        params={"preferences": list(live_config.BUILD_PREFERENCES)})
    row = LiveGear(id=gear_id, stem=stem, gear_class=gear_class.as_json(), request_key=key,
                   design=_design_args(args))
    state.gears[gear_id] = row
    job = live._new_job(state, live_state.MAKE, (gear_id,), key, describe={k: described[k] for k in
                                                                   ("sizes", "diagnostics", "rating", "span", "plan")
                                                                   if k in described},
                        qualification=entry.as_json(), expect=json.loads(job_text)["expect"])
    try:
        result = live._send(job, lambda: transport.run(job_text, route, wait_seconds=live._wait(args)))
    except Exception as exc:
        if job.state == "refused":
            row.state = live_state.REFUSED
        else:
            row.job_id, row.change_id = job.job_id, job.change_id
            row.note = "SW-Agent's answer could not be read; the build may have run: poll its job with gear_job."
            cut = getattr(exc, "result", None)          # service.OutcomeUnread keeps SW-Agent's cut receipt
            receipt = (cut.outcome or {}) if cut is not None else {}
            artifacts = _artifacts(receipt)
            if artifacts:
                row.artifact_ref = artifacts[0]["artifactRef"]
            document = _document(receipt) or (dict(artifacts[0].get("document") or {}) if artifacts else {})
            row.document_ref = document.get("documentRef", row.document_ref)
            row.title = document.get("title", row.title)
        raise
    if result is None:
        row.state = live_state.LOST if job.state == "lost" else live_state.BUILDING
        row.job_id, row.change_id = job.job_id, job.change_id
        return live.unsettled(job)
    return live.land(state, job, result)


def _kept(retained: List[Dict[str, Any]], reported: List[Dict[str, Any]], ran: Optional[bool]) -> str:
    """What SW-Agent said it kept of a change that is not taken as a built gear, as a sentence for the message: only
    what its report names (``retainedArtifacts``, else ``artifacts``), never inferred. The refs, which may be paths,
    stay in the gear's fields, never in the sentence. ``ran`` is whether the job reached SolidWorks (None: not
    known)."""
    if retained:
        many = (f" ({len(retained)} retained artifacts; gear_discard names the first)" if len(retained) > 1 else "")
        return (f" SW-Agent kept the part the change made as a retained artifact{many}; gear_discard asks SW-Agent to "
                "close it.")
    if reported:
        return " SW-Agent reported the part the change made as its artifact; gear_discard asks SW-Agent to close it."
    if ran:
        return (" The job reached SolidWorks, and SW-Agent reported no retained artifact, so this server has nothing "
                "to name to a cleanup; what was left is in SW-Agent's change record.")
    return " SW-Agent reported no artifact for the change."


def _done_known(built: Any) -> bool:
    """Whether the result says how many steps the job did. A result cut to fit SW-Agent's limit may leave ``done``
    out, and a refusal has none; read, either is an empty list, which is not a count of none. Every part.build that
    ran records its first step ("new part …"), so an empty list says nothing either."""
    return "done" not in built.left_out and not built.refused and built.done_count > 0


def _done_fields(built: Any) -> Dict[str, Any]:
    """``done``, how many steps the job did, only when the result says (:func:`_done_known`)."""
    return {"done": built.done_count} if _done_known(built) else {}


def _partial(built: Any) -> str:
    """What the job's own result says it did before it stopped, as a sentence; empty when it says nothing."""
    if built.refused:
        return f" It changed nothing; the part is left {built.left or 'as the gate made it'}."
    said = []
    if _done_known(built):
        said.append(f"{built.done_count} step{'s' if built.done_count != 1 else ''} done")
    if "created" not in built.left_out and built.created.features:
        count = len(built.created.features)
        said.append(f"{count} feature{'s' if count != 1 else ''} made")
    text = f" Before it stopped: {', '.join(said)}." if said else ""
    missing = [key for key in ("done", "created", "features", "read") if key in built.left_out]
    if missing:
        text += f" The job's result does not carry {', '.join(missing)}, so what it made is not all listed."
    if built.left:
        text += f" The job left the part {built.left}."
    return text


def _land_failed(row: LiveGear, landed: Any, built: Any, retained: List[Dict[str, Any]],
                 reported: List[Dict[str, Any]], common: Mapping[str, Any], noun: str = "") -> Dict[str, Any]:
    """A make that SW-Agent stopped or refused, or whose job failed a step (§2.4's first two layers). What it says it
    left is only what SW-Agent's report and the job's result name. One that never reached SolidWorks and left no
    artifact is ``refused``, so its id can be made again; anything else is ``failed`` until gear_discard."""
    noun = noun or f"Gear {row.id}"
    code = landed.error_code or tools.FAILED
    sentence = landed.sentence()
    if landed.layer == LAYER_JOB and built is None and not landed.result_cut:
        # The entry threw something other than the library's own failure: there is no step to name.
        sentence = (f"The job's entry failed without returning its result, so the step it reached is not known: "
                    f"{landed.error_message or 'SW-Agent gave no reason.'}")
    elif landed.layer == LAYER_JOB and built is None:
        sentence += " What the job did before it stopped is not known here."
    elif landed.layer == LAYER_JOB and built.refused:
        sentence = f"The library refused the job: {built.refused}"
    if not landed.ran and not retained and not reported:
        row.state = live_state.REFUSED
        row.note = f"SW-Agent did not run the build ({code})."
        return tools.failed(code, f"{sentence} Nothing was made; the id {row.id} may be made again.",
                            f"{noun} was not built: {sentence}", gear=row.as_json(), layer=landed.layer,
                            ran=False, partial=False, retained=0, **common)
    row.state = live_state.FAILED
    extra: Dict[str, Any] = {}
    message = sentence
    if built is not None:
        extra.update(stoppedAt=built.stopped_at, failures=[list(f) for f in built.failures], **_done_fields(built))
        if built.refused:
            extra["refusedByLibrary"] = built.refused
        message += _partial(built)
    # Partial: the job reached SolidWorks and may have changed the part. A refusal by the library changed nothing,
    # though the part the gate made for it is still there (``retained``).
    partial = landed.partial and not (built is not None and built.refused)
    message += _kept(retained, reported, landed.ran)
    return tools.failed(code, message, f"{noun} was not built: {sentence}", gear=row.as_json(),
                        layer=landed.layer, ran=landed.ran, partial=partial, retained=len(retained), **extra, **common)


def _readings_word(value: Any) -> str:
    return "on" if value is True else "off" if value is False else f"unread ({value})"


def preference_problems(built: Any) -> List[str]:
    """Whether the user's application preferences the build turned off were put back, from what the job reported
    (``preference``: name -> ``{before, inside, after}``, each read with SolidWorks' GetUserPreferenceToggle, true or
    false, or the refusal's text when the read failed; Entries.Decorate). A preference with no readings (a part.read
    sets none) is not judged; one reported is judged whole: both ends read, the end as the start, off inside. The
    document settings the build could not put back (``endBuild.problems``) and SW-Agent's journaled scope's own
    problems (``batch.problems``) are named too."""
    problems: List[str] = []
    report = built.extra.get("preference")
    if report is not None and not isinstance(report, Mapping):
        problems.append(f"The job's preference report is {report!r}, not readings, so whether the user's preferences "
                        "were put back is not shown.")
        report = None
    for name, readings in (report or {}).items():
        if readings is None or readings == {}:
            continue
        if not isinstance(readings, Mapping):
            problems.append(f"The job's readings of the user's {name} are {readings!r}, so whether it was put back is "
                            "not shown.")
            continue
        before, inside, after = readings.get("before"), readings.get("inside"), readings.get("after")
        if not isinstance(before, bool) or not isinstance(after, bool):
            unread = [w for w, v in (("before", before), ("after", after)) if not isinstance(v, bool)]
            problems.append(f"The user's {name} was not read {' or '.join(unread)} the build "
                            f"({'; '.join(_readings_word(readings.get(w)) for w in unread)}), so that it was put back "
                            "is not shown.")
        elif after != before:
            problems.append(f"The user's {name} was {_readings_word(before)} before the build and is "
                            f"{_readings_word(after)} after it: it was not put back.")
        if inside is True:
            problems.append(f"The user's {name} read on during the build, which asked SW-Agent to hold it off.")
    for key, what in (("endBuild", "putting the part's settings back"), ("batch", "SW-Agent's journaled scope")):
        section = built.extra.get(key)
        for problem in (section.get("problems") or ()) if isinstance(section, Mapping) else ():
            problems.append(f"The build reported a problem in {what}: {problem}")
    return problems


def verification_problems(built: Any, expect: Optional[Mapping[str, Any]]) -> List[str]:
    """Python's judgement of a clean build (§2.1, "Python judges afterwards"): the read-back against the job's
    ``expect`` as it was sent (:func:`jobs.result.read_problems`), and the user's preferences put back
    (:func:`preference_problems`). A clean build that carries no read-back is not verified. Empty: nothing wrong."""
    problems: List[str] = []
    if not built.read and not built.read_errors:
        problems.append("The build's result carries no read-back, so the part it made is not verified.")
    else:
        problems += read_problems(built, expect)
    if expect is None:
        problems.append("The job's expected values were not kept, so its globals are not judged.")
    return problems + preference_problems(built)


def land_make(state: LiveState, job: LiveJob, result: Any) -> Dict[str, Any]:
    """A part.build landed: a gear's, or (``live_assembly``) the layout part's, whose job carries its own ``noun``
    and its own judgement (``verify``: a layout part holds no solid body) in its detail."""
    row = state.gears[job.gears[0]]
    row.job_id, row.change_id = job.job_id, job.change_id
    noun = job.detail.get("noun") or f"Gear {row.id}"
    verify = job.detail.get("verify") or verification_problems
    described = job.detail.get("describe", {})
    entry = job.detail.get("qualification", {})
    common = {"jobId": job.job_id or None, "requestKey": job.request_key, "session": result.session_label}
    if not result.job_id:
        row.state = live_state.REFUSED
        code, message = _error(result)
        return tools.failed(code, f"SW-Agent did not take the build of {noun[0].lower() + noun[1:]}: {message} "
                                  "Nothing was made.",
                            gear=row.as_json(), **common)
    outcome = _outcome(result)
    document = _document(outcome)
    retained = _artifacts(outcome, ("retainedArtifacts",))
    reported = _artifacts(outcome, ("artifacts",))
    artifacts = reported + retained
    if artifacts:
        row.artifact_ref = artifacts[0]["artifactRef"]
        document = document or dict(artifacts[0].get("document") or {})
    try:
        landed = result.landed(request_key=job.request_key, job=live_config.ENTRY_BUILD)
    except (ResultError, TruncatedResult) as exc:
        row.state = live_state.FAILED
        row.document_ref = document.get("documentRef", "")
        row.title = document.get("title", "")
        row.note = f"The job's result could not be read: {exc}"
        return tools.failed(UNREADABLE, f"{noun}'s build finished, and its result could not be read whole: "
                                        f"{exc} It is not taken as built." + _kept(retained, reported, None),
                            gear=row.as_json(), retained=len(retained), **common)
    built = landed.result
    if built is not None:
        row.title = document.get("title") or built.document.title
        row.document_ref = document.get("documentRef") or built.document.document_ref
        row.revision = built.revision
        if row.revision and entry.get("revisions"):
            row.revision_qualified = row.revision in entry["revisions"]
    elif document:
        row.title, row.document_ref = document.get("title", ""), document.get("documentRef", "")
    if landed.layer != LAYER_CLEAN:
        return _land_failed(row, landed, built, retained, reported, common, noun)
    problems = verify(built, job.detail.get("expect"))
    if problems:
        # SW-Agent recorded the change as created and verified; the read-back says otherwise. The part stays open and
        # retained under the change's artifact, never offered to gear_save.
        row.state = live_state.FAILED
        row.note = f"Its verification failed: {problems[0]}"
        said = " ".join(problems)
        what = "it" if job.detail.get("noun") else "the gear"
        return tools.failed(VERIFY_FAILED, f"{noun}'s build ran, and what it read back fails {what}: {said} "
                                           "It is not taken as built and gear_save will not save it."
                                           + _kept(retained, reported, True),
                            f"{noun} was not built: its verification failed ({len(problems)} "
                            f"problem{'s' if len(problems) != 1 else ''}).",
                            gear=row.as_json(), layer=LAYER_VERIFY, problems=problems, changeId=row.change_id,
                            documentRef=row.document_ref or None, title=row.title, revision=built.revision or None,
                            read={k: built.read[k] for k in ("bodies", "volumeMm3", "rebuildStatus", "featureErrors")
                                  if k in built.read},
                            preference=built.extra.get("preference"), retained=len(retained), **common)
    row.state = live_state.BUILT
    read = dict(built.read)
    out: Dict[str, Any] = {
        "gear": row.as_json(), "documentRef": row.document_ref or None, "title": row.title, "changeId": row.change_id,
        "saved": False, "features": list(built.features), "trig": built.trig, "rebuilt": built.rebuilt,
        "checks": list(built.checks), "manualSteps": list(built.manual), "revision": built.revision or None,
        "revisionQualified": row.revision_qualified, "qualification": entry, **described, **common}
    for key, name in (("volumeMm3", "volumeMm3"), ("bodies", "bodies")):
        if key in read:
            out[name] = read[key]
    warnings = [d for d in described.get("diagnostics", []) if d.get("level") != "error"]
    revision_note = ""
    if row.revision_qualified is False:
        revision_note = (f" SolidWorks {row.revision} is not among the revisions this form was qualified on "
                         f"({', '.join(entry.get('revisions', []))}).")
    if not row.document_ref:
        revision_note += " SW-Agent's report named no documentRef, so gear_save cannot find this part again."
    summary = (f"{noun} built as {row.title or 'a new part'} (unsaved), change {row.change_id}"
               + (f"; {len(warnings)} warning{'s' if len(warnings) != 1 else ''}" if warnings else "")
               + "." + revision_note)
    return tools.ok(summary, **out)


# -- gear_save ----------------------------------------------------------------------------------------------------


def gear_save(live: Live, session: tools.Session, args: Dict[str, Any]) -> Dict[str, Any]:
    state = live.state_for(session)
    if args.get("assembly"):
        from .live_assembly import save_assembly
        return save_assembly(live, session, args)
    gears = args.get("gears", [])
    ids = list(dict.fromkeys(gears))
    if len(ids) != len(gears):
        return tools.failed(tools.INVALID, "gears names a gear twice.")
    if args.get("frame"):
        layout = state.gears.get(live_state.LAYOUT_ID)
        if live_state.LAYOUT_ID in ids:
            return tools.failed(tools.INVALID, "The layout was named in gears and frame. Choose one selector.")
        if not layout or layout.gear_class.get("form") != "layout" or not layout.artifact_ref or not state.assembly:
            return tools.failed(tools.INVALID, "This session has no owned layout part. Start with gear_assembly new.")
        if session.box is not state.assembly.box.spec:
            return tools.failed(tools.INVALID, "The active gear_box design has changed since the layout was built.")
        ids.insert(0, live_state.LAYOUT_ID)
    rows = []
    for gear_id in ids:
        row = state.gears.get(gear_id)
        if row is None:
            return tools.failed(tools.INVALID, f"There is no gear {gear_id} built in this session; make it with "
                                               "gear_make first. Nothing was sent.")
        if row.state == live_state.SAVED:
            return tools.failed(tools.INVALID, f"Gear {gear_id} is saved already at {row.path}. Nothing was sent.",
                                gear=row.as_json())
        if row.state != live_state.BUILT:
            return tools.failed(tools.INVALID, f"Gear {gear_id} is {row.state}, not built: only a gear built clean "
                                               "and unsaved is saved. Nothing was sent.", gear=row.as_json())
        if not row.document_ref or not row.change_id:
            return tools.failed(tools.INVALID, f"Gear {gear_id} has no documentRef or change id from SW-Agent, so its "
                                               "document cannot be named to the save. Nothing was sent.")
        rows.append(row)
    try:
        folder = save_folder(session, args.get("folder") or state.folder)
    except paths.PathRefused as exc:
        return tools.failed(tools.INVALID, str(exc))
    refs = [row.document_ref for row in rows]
    if len(set(refs)) != len(refs):
        return tools.failed(tools.INVALID, "The save set names one document more than once.")
    names = [sanitize_stem(row.stem) + PART_SUFFIX for row in rows]
    lowered = [n.lower() for n in names]
    clash = sorted({n for n in names if lowered.count(n.lower()) > 1})
    if clash:
        return tools.failed(tools.INVALID, f"Two gears would be saved as {clash[0]}; give one a partName. Nothing was "
                                           "sent.")
    try:
        destinations = [paths.windows_path(ntpath.join(folder, n), "part destination") for n in names]
        taken = save_collisions(session, folder, destinations)
    except (OSError, paths.PathRefused) as exc:
        return tools.failed(tools.INVALID, str(exc))
    if taken:
        return tools.failed(tools.INVALID, f"{taken[0]} exists already, and gear_save never saves over a file: give "
                                           "the gear another partName (make it again), or another folder. Nothing "
                                           "was sent.", existing=[paths.sw_path(t) for t in taken])
    transport = live._granted(session)
    wait = live._wait(args)
    for row in rows:                                    # each document is found again by its reference first
        refusal = _describe_again(live, transport, row, DESCRIBE_WAIT)
        if refusal is not None:
            return refusal
    key = new_request_key()
    data = save_set_data(folder, refs, destinations,
                         f"Gear Generator gear_save: first native save of {', '.join(ids)} in {folder}.")
    job = live._new_job(state, live_state.SAVE, tuple(ids), key, destinations=destinations, folder=folder, refs=data["targets"])
    for row in rows:
        row.state, row.file_name = live_state.SAVING, ntpath.basename(destinations[rows.index(row)])
    try:
        result = live._send(job, lambda: transport.run_operation("runSnippet", data, request_key=key,
                                                                 wait_seconds=wait))
    except Exception:
        for row in rows:
            if job.state == "refused":
                row.state = live_state.BUILT
            else:
                row.note = "SW-Agent's answer to the save could not be read; poll its job with gear_job."
        raise
    if result is None:
        return live.unsettled(job)
    return live.land(state, job, result)


def save_folder(session: tools.Session, folder_text: str) -> str:
    if not folder_text:
        raise paths.PathRefused(r"gear_save needs folder the first time: an existing Windows folder, C:\…")
    folder = paths.windows_path(folder_text, "folder").rstrip("\\")
    if len(folder) == 2:
        folder += "\\"
    if not os.path.isdir(session.local(folder)):
        raise paths.PathRefused(f"The folder {folder} does not exist; gear_save saves into an existing folder "
                                "and makes none. Nothing was sent.")
    return folder


def save_collisions(session: tools.Session, folder: str, destinations: List[str]) -> List[str]:
    """Check case-insensitively even on a case-sensitive mount, including dangling links."""
    names = {name.casefold() for name in os.listdir(session.local(folder))}
    return [d for d in destinations if ntpath.basename(d).casefold() in names or os.path.lexists(session.local(d))]


def save_set_data(folder: str, refs: List[str], destinations: List[str], purpose: str) -> Dict[str, Any]:
    code = "\n".join(f"Kit.Docs.FirstSaveOwned({json.dumps(ref)}, SwPath.FromString({json.dumps(dest)}));"
                     for ref, dest in zip(refs, destinations))
    return {"code": code, "purpose": purpose, "effects": "writes-new-files", "targets": refs,
            "outputFolder": folder, "params": {"fileNames": [ntpath.basename(d) for d in destinations],
                                              "overwrite": False},
            "writeContract": "agent-v1", "recoveryPolicy": "agent-managed"}


def save_receipt_rows(outcome: Mapping[str, Any], refs: List[str], destinations: List[str]
                      ) -> Tuple[List[Mapping[str, Any]], bool]:
    """Bind every row to its intended source and destination without trusting order or dropping duplicate evidence."""
    files = outcome.get("files")
    if not isinstance(files, list):
        return [{} for _ in refs], False
    rows = []
    for ref, destination in zip(refs, destinations):
        matches = [f for f in files if isinstance(f, Mapping)
                   and (f.get("previousDocumentRef") == ref or
                        isinstance(f.get("destination"), str) and same_path(f["destination"], destination))]
        if len(matches) == 1:
            row = matches[0]
            if isinstance(row.get("destination"), str) and same_path(row["destination"], destination) \
                    and row.get("previousDocumentRef") == ref:
                rows.append(row)
                continue
        rows.append({})
    return rows, len(files) == len(refs) and all(rows)


def definitely_not_saved(row: Mapping[str, Any]) -> bool:
    return row.get("status") == "not-saved" and row.get("verified") is not True and not any(
        key in row for key in ("document", "nativeFile", "nativeSha256", "savedVerificationCopy"))


def native_save_row(row: Mapping[str, Any], ref: str, destination: str, kind: int,
                    *, configuration: Optional[str] = None) -> bool:
    """The final native save receipt, including the reopened copy and live remap checked by SW-Agent."""
    if (row.get("status") != "saved" or row.get("verified") is not True or "previousDestinationBackup" in row
            or any(row.get(k, ref) != ref for k in ("documentRef", "savedDocumentRef"))):
        return False
    doc, native, sha = row.get("document"), row.get("nativeFile"), row.get("nativeSha256")
    if not isinstance(doc, Mapping) or not isinstance(native, Mapping) or not isinstance(sha, str) \
            or re.fullmatch("[0-9A-Fa-f]{64}", sha) is None or native.get("sha256") != sha:
        return False
    identity, length = native.get("identity"), native.get("length")
    if type(length) is not int or length <= 0 or not isinstance(identity, Mapping) \
            or any(type(identity.get(k)) is not int or identity[k] < 0 for k in ("volume", "low", "high")):
        return False
    if doc.get("documentRef") != ref or not isinstance(doc.get("path"), str) or not same_path(doc["path"], destination) \
            or type(doc.get("type")) is not int or doc["type"] != kind or doc.get("visible") is not True \
            or doc.get("dirty") is not False or not isinstance(doc.get("title"), str) or not doc["title"].strip() \
            or (configuration is not None and doc.get("configuration") != configuration):
        return False
    copies = [row.get("checkpointCopy"), row.get("savedVerificationCopy")]
    suffix = ntpath.splitext(destination)[1]
    try:
        for copy in copies:
            if not isinstance(copy, str) or paths.windows_path(copy, "verification copy", (suffix,)) != copy \
                    or same_path(copy, destination):
                return False
    except paths.PathRefused:
        return False
    return not same_path(copies[0], copies[1])


def parts_save_row(row: Mapping[str, Any], ref: str, destination: str, modern: bool) -> bool:
    if modern or any(key in row for key in ("document", "nativeSha256", "nativeFile", "checkpointCopy",
                                            "savedVerificationCopy", "previousDestinationBackup")):
        return native_save_row(row, ref, destination, 1)
    # The old service shape explicitly verified the destination and source but did not include a native evidence bundle.
    return (row.get("status") == "saved" and row.get("verified") is True
            and all(row.get(k, ref) == ref for k in ("documentRef", "savedDocumentRef")))


def _describe_again(live: Live, transport: Any, row: LiveGear, wait: int) -> Optional[Dict[str, Any]]:
    """Ask SW-Agent to describe the gear's document by its reference; a refusal envelope when it cannot be saved."""
    try:
        result = transport.run_operation("describeDocument", {"target": row.document_ref},
                                         request_key=new_request_key(), wait_seconds=wait)
    except StillPending as exc:
        return tools.failed(tools.FAILED, f"SW-Agent did not describe gear {row.id}'s document within {wait} s (job "
                                          f"{exc.job_id}); nothing was saved.", gear=row.as_json())
    except AcknowledgementLost:
        return tools.failed(UNAVAILABLE, f"SW-Agent's answer to describing gear {row.id}'s document never came; "
                                         "nothing was saved.", gear=row.as_json())
    outcome = _outcome(result)
    if not result.succeeded:
        code, message = _error(result)
        if _stale(code, message):
            row.state = live_state.GONE
            row.note = f"SW-Agent no longer finds its document: {message}"
            return tools.failed(code, f"SW-Agent no longer finds gear {row.id}'s document by its reference ({message}"
                                      f"); it was closed or replaced. Nothing is guessed from a title: make the gear "
                                      "again. Nothing was saved.", gear=row.as_json())
        return tools.failed(code, f"SW-Agent could not describe gear {row.id}'s document: {message} Nothing was "
                                  "saved.", gear=row.as_json())
    document = _document(outcome)
    if document.get("documentRef") != row.document_ref:
        return tools.failed(UNREADABLE, f"SW-Agent did not identify gear {row.id}'s expected documentRef; nothing "
                                        "was saved.", gear=row.as_json())
    if document.get("type") not in (None, 1) or document.get("type") is True:
        return tools.failed(tools.INVALID, f"Gear {row.id}'s reference now names a document of type "
                                           f"{document.get('type')}, not a part; nothing was saved.", gear=row.as_json())
    if document.get("path"):
        row.note = "the document was given a file outside gear_save"
        return tools.failed(tools.INVALID, f"Gear {row.id}'s document has a file already ({document['path']}); it was "
                                           "saved outside gear_save and is not saved again.", gear=row.as_json())
    row.title = document.get("title") or row.title
    return None


def land_save(state: LiveState, job: LiveJob, result: Any) -> Dict[str, Any]:
    rows = [state.gears[g] for g in job.gears]
    destinations = job.detail["destinations"]
    if not result.job_id:
        for row in rows:
            row.state = live_state.BUILT
        code, message = _error(result)
        return tools.failed(code, f"SW-Agent did not take the save: {message} Nothing was saved.",
                            gears=[r.as_json() for r in rows], requestKey=job.request_key)
    unreadable = False
    try:
        outcome = result.whole_outcome()
    except TruncatedResult:
        outcome, unreadable = {}, True
        job.state = "unreadable"
    refs = job.detail["refs"]
    files, complete = save_receipt_rows(outcome, refs, destinations)
    route = outcome.get("route")
    modern = "actDispatched" in outcome or "requestedWriteCompleted" in outcome or "verification" in outcome
    no_write = (outcome.get("actDispatched") is False
                or ("actDispatched" not in outcome and _error(result)[0] in ("not_confirmed", "cancelled")))
    route_matches = ((route == "first-native-save-set" and bool(job.change_id)
                      and outcome.get("changeId") == job.change_id) if modern
                     else route in (None, "first-native-save-set"))
    saved, unsaved = [], []
    for row, destination, ref, record in zip(rows, destinations, refs, files):
        if route_matches and not no_write and parts_save_row(record, ref, destination, modern):
            row.state, row.path, row.note = live_state.SAVED, destination, ""
            saved.append(row)
        else:
            not_saved = ((route_matches and definitely_not_saved(record))
                         or (not record and no_write and "files" not in outcome))
            status = "not-saved" if not_saved else "unverified"
            row.state = live_state.BUILT if not_saved else live_state.SAVING
            row.note = "" if not_saved else "SW-Agent did not verify the file outcome for this gear. Review the change."
            unsaved.append((row, status))
    paths_out = [{"gear": r.id, "path": paths.sw_path(r.path)} for r in saved]
    common = {"jobId": job.job_id, "changeId": job.change_id or None, "saved": paths_out,
              "notSaved": [{"gear": r.id, "status": s} for r, s in unsaved], "gears": [r.as_json() for r in rows]}
    succeeded = (result.succeeded and not no_write and outcome.get("requestedWriteCompleted") is not False
                 and outcome.get("outcome") in (None, "success"))
    if succeeded and complete and not unsaved:
        state.folder = job.detail["folder"]
        return tools.ok(f"Saved {', '.join(r.id for r in saved)} in {job.detail['folder']}.", **common)
    if saved:
        state.folder = job.detail["folder"]
    code, message = _error(result) if not result.succeeded else (tools.FAILED, "SW-Agent reported the save done "
                                                                 "without saving every file.")
    if unreadable:
        code, message = UNREADABLE, "SW-Agent's whole save receipt could not be read."
    if code == "not_confirmed":
        message = f"The user did not approve the save in SW-Agent's tray ({message})."
    dispositions = ", ".join(f"{row.id} ({status})" for row, status in unsaved)
    return tools.failed(code, f"{message} Saved: {', '.join(r.id for r in saved) or 'none'}."
                              + (f" Other files: {dispositions}." if dispositions else ""), **common)


# -- gear_discard ---------------------------------------------------------------------------------------------------


def gear_discard(live: Live, session: tools.Session, args: Dict[str, Any]) -> Dict[str, Any]:
    state = live.state_for(session)
    if ("gear" in args) == ("changeId" in args):
        return tools.failed(tools.INVALID, "gear_discard takes a gear or a changeId, one of them.")
    if "gear" in args:
        row = state.gears.get(args["gear"])
        if row is None:
            return tools.failed(tools.INVALID, f"There is no gear {args['gear']} built in this session. Nothing was "
                                               "sent.")
    else:
        row = state.gear_by_change(args["changeId"])
        if row is None:
            return tools.failed(tools.INVALID, f"Change {args['changeId']} did not make a gear in this session; the "
                                               "server discards only what its own gear_make made. Nothing was sent.")
    if row.state == live_state.SAVED:
        return tools.failed(tools.INVALID, f"Gear {row.id} is saved at {row.path}; its file is the user's, and "
                                           "gear_discard closes only an untitled document a build left. Nothing was "
                                           "sent.", gear=row.as_json())
    if row.state not in (live_state.BUILT, live_state.FAILED):
        return tools.failed(tools.INVALID, f"Gear {row.id} is {row.state}; only a built or failed gear's document is "
                                           "discarded. Nothing was sent.", gear=row.as_json())
    if not row.change_id or not row.artifact_ref:
        return tools.failed(tools.INVALID, f"SW-Agent reported no retained artifact for gear {row.id}'s change, so "
                                           "there is nothing to name to its cleanup. Nothing was sent.",
                            gear=row.as_json())
    transport = live._granted(session)
    key = new_request_key()
    data = {"changeId": row.change_id, "artifactRefs": [row.artifact_ref]}
    job = live._new_job(state, live_state.DISCARD, (row.id,), key, previous=row.state, artifact=row.artifact_ref)
    row.state = live_state.DISCARDING
    try:
        result = live._send(job, lambda: transport.run_operation("cleanupChange", data, request_key=key,
                                                                 wait_seconds=live._wait(args)))
    except Exception:
        if job.state == "refused":
            row.state = job.detail["previous"]
        else:
            row.note = "SW-Agent's answer to the cleanup could not be read; poll its job with gear_job."
        raise
    if result is None:
        return live.unsettled(job)
    return live.land(state, job, result)


def land_discard(state: LiveState, job: LiveJob, result: Any) -> Dict[str, Any]:
    row = state.gears[job.gears[0]]
    previous = job.detail["previous"]
    common = {"jobId": job.job_id or None, "changeId": job.change_id or None, "requestKey": job.request_key}
    if not result.job_id:
        row.state = previous
        code, message = _error(result)
        return tools.failed(code, f"SW-Agent did not take the cleanup of gear {row.id}: {message} Nothing was closed.",
                            gear=row.as_json(), **common)
    outcome = _outcome(result)
    closed = [a for a in outcome.get("artifacts") or () if isinstance(a, Mapping)
              and a.get("artifactRef") == job.detail["artifact"] and a.get("disposition") == "closed"]
    retained = [dict(a) for a in outcome.get("retainedArtifacts") or () if isinstance(a, Mapping)]
    if result.succeeded and closed:
        row.state = live_state.DISCARDED
        return tools.ok(f"Gear {row.id}'s untitled part ({row.title or 'its document'}) was closed by SW-Agent.",
                        gear=row.as_json(), removed=[row.artifact_ref], retained=retained, **common)
    row.state = previous
    code, message = _error(result) if not result.succeeded else (tools.FAILED, "SW-Agent reported the cleanup done "
                                                                 "without closing the gear's document.")
    if code == "not_confirmed":
        message = f"The user did not approve the cleanup in SW-Agent's tray ({message})."
    return tools.failed(code, f"Gear {row.id}'s document was not closed: {message}", gear=row.as_json(),
                        removed=[], retained=retained, **common)


# -- gear_job -------------------------------------------------------------------------------------------------------


def gear_job(live: Live, session: tools.Session, args: Dict[str, Any]) -> Dict[str, Any]:
    state = live.state_for(session)
    action = args.get("action", "status")
    allowed = {"status": ("jobId", "waitSeconds"), "connect": (), "cancel": ("jobId",),
               "recover": ("requestKey", "waitSeconds")}[action]
    extra = [k for k in args if k not in ("action",) + allowed]
    if extra:
        return tools.failed(tools.INVALID, f"gear_job {action} takes {', '.join(allowed) or 'nothing else'}, not "
                                           f"{', '.join(extra)}.")
    if action == "connect":
        agreement = live.transport.start()
        return tools.ok(f"Connected to SW-Agent's service pipe as service \"{live.capabilities.service.name}\". Ask "
                        f"sw_grant_service for it now and hand the grant over with gear_box {{action: grant}}.",
                        connected=True, serviceVersion=agreement.version, operations=list(agreement.operations))
    if action == "status" and "jobId" not in args:
        transport = live._transport
        authorization = {} if live.installed else session.grant_state()
        return tools.ok(f"{len(state.gears)} gear(s), {len(state.jobs)} job(s), {len(state.pending())} "
                        "not finished.", connected=bool(transport is not None and transport.connected),
                        capabilities=live.capabilities.summary(), **authorization, **state.as_json())
    if action == "recover":
        job = state.jobs.get(args["requestKey"])
        if job is None or job.state != "lost":
            return tools.failed(tools.INVALID, f"Request {args['requestKey']} is not a job of this session whose answer "
                                               "was lost; nothing is sent again.")
        live._granted(session)
        try:
            result = live.transport.recover(job.request_key, wait_seconds=live._wait(args))
        except StillPending as exc:
            job.job_id, job.state, job.stage = exc.job_id, "pending", str(exc.payload.get("state") or "")
            if job.what == live_state.MAKE:
                row = state.gears[job.gears[0]]
                row.state, row.job_id = live_state.BUILDING, job.job_id
            return live.unsettled(job)
        except AcknowledgementLost:
            job.state = "lost"
            return live.unsettled(job)
        job.job_id = result.job_id or job.job_id
        return live.land(state, job, result)
    job_id = args["jobId"]
    job = state.job_by_id(job_id)
    if job is None:
        return tools.failed(tools.INVALID, f"Job {job_id} was not sent by this server in this session; nothing is "
                                           "landed from it.")
    if action == "cancel":
        answer = live.transport.cancel(job_id)
        payload = dict(answer.payload)
        if not answer.ok:
            code, message = _error(answer)
            return tools.failed(code, f"SW-Agent did not cancel job {job_id}: {message}", jobId=job_id)
        return tools.ok(f"SW-Agent was asked to cancel job {job_id}; it is not over until a poll says so.",
                        jobId=job_id, answer={k: payload[k] for k in ("summary",) if k in payload})
    if job.state == "done":
        return dict(job.result, landedEarlier=True)
    try:
        result = live.transport.settle(job_id, wait_seconds=live._wait(args))
    except StillPending as exc:
        job.state, job.stage = "pending", str(exc.payload.get("state") or job.stage)
        return live.unsettled(job)
    return live.land(state, job, result)


HANDLERS: Dict[str, Callable[[Live, tools.Session, Dict[str, Any]], Dict[str, Any]]] = {
    "gear_make": gear_make,
    "gear_save": gear_save,
    "gear_discard": gear_discard,
    "gear_job": gear_job,
}
LANDERS = {live_state.MAKE: land_make, live_state.SAVE: land_save, live_state.DISCARD: land_discard}
