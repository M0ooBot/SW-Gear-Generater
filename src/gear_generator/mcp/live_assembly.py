r"""The assembly tools (PLAN-MCP §1.2, M5 over M2 through M4): ``gear_assembly``, ``gear_place``, ``gear_mesh``,
``gear_selection`` and ``gear_check``, through SW-Agent's service pipe under the agent's grant, as :mod:`.live_tools` sends the part
tools.

**Nothing here plans.** What each change holds is ``jobs.assembly_plan``'s (``layout_part_plan``, ``place_plan``,
``mesh_plan``), the jobs and routes are ``jobs.assembly_service``'s and ``jobs.locator_read``'s, and the landing and
judgement of a result are theirs too (``assembly_service.land``, ``locator_read.parse_locator_read``). This module
holds the session's assembly between calls (:class:`.live_state.LiveAssembly`), checks each step against the
capabilities record before anything is sent (``live_config.step_coverage``: a combination no evidence covers is
refused by name, nothing sent), and turns landings into SW-Agent's result envelope.

What each tool sends, by which route:

* ``gear_assembly new``: the layout part (``layout.layout_plan``'s ops, as a §2.3 ``part.build`` job) through
  isolated part creation, as ``gear_make`` sends a gear. It is a row of the session's parts under the id ``layout``
  (its form ``layout``), so ``gear_save`` saves it and ``gear_discard`` closes it. Its read-back is judged as a
  layout part's (:func:`layout_problems`: no solid body), never as a gear's.
* ``gear_place``: the first placement ``assembly.build`` (assembly creation, the layout part and the gear as saved
  targets), each later one ``assembly.edit`` (the live assembly edit by the assembly's documentRef, described again
  first) with ``preserveExisting`` and nothing let move.
* ``gear_mesh``: ``assembly.read`` of the box's components (read-only, by the path or untitled title a fresh
  description gives), the checks on the frames read, then ``assembly.edit`` with the gear mate and the turn test,
  letting the turn test's train move by identity.
* ``gear_selection``: ``assembly.locators`` (read-only), the user's selected faces.
* ``gear_check``: ``assembly.read``, then the inspection service's whole-change no-net-change edit.

**Where the jobs go.** Every job is sent to the extension the capabilities record names
(``capabilities.service.extension``): the layout part's ``part.build``, the assembly jobs (``assembly_service``'s
requests take it, and refuse any extension whose manifest does not declare the assembly entries) and the selection
read. ``gear_assembly new`` checks it before the layout part is built, so a record naming an extension without the
assembly entries is refused before anything is sent, never after a layout part is made.

**The layout part is judged as one** (:func:`layout_problems`): the read-back's solid body count must be read and be
0 (missing is a failure, never "none"), and the reference planes and axes SolidWorks' feature tree shows must be
exactly the plan's (the planes beyond the template's three base planes, and the axes, by name and in order), as must
the names the job says it kept. Nothing else counts as a layout part.

**Failure and cleanup** (§2.4, §2.5; decision 4). A change that fails keeps the box as it was. A live edit that fails
after its act, or that ran clean and whose read-back the judgement fails, is given at once to SW-Agent's cleanup by
its change id and the first artifact SW-Agent named (``cleanupChange``: a live-edit cleanup takes exactly one); SW-Agent
asks the user in its tray, so the cleanup usually comes back pending with its own job id, polled with ``gear_job``. A
failed assembly creation is left open and named, as a failed part build is. Nothing is ever cleaned up by this
server itself, and a change whose answer could not be read is never taken as made.

**Held until observed.** Such a failed edit, and any assembly change whose answer could not be taken, **holds** the
assembly (``LiveAssembly.hold``): no ``gear_place``, ``gear_mesh`` or ``gear_assembly new`` is sent while it is held,
whether the cleanup is pending, refused, failed or done, since SW-Agent's cleanup removes what a change created and
moves nothing back. ``gear_assembly {action: reconcile}`` releases it only on SW-Agent's own observation: the held
change's answer read again when it could not be taken, the cleanup settled, then a fresh ``describeDocument`` and an
``assembly.read`` of the assembly whose components (by Name2 and file, nothing more), mates (by name, none in error)
and placed gears' axes match the box's record. Anything else keeps the hold and says what differs.

Nothing here imports ``swcom``, ``swbuild`` or pywin32: SW-Agent's worker is the only SolidWorks driver.
"""

from __future__ import annotations

import hashlib
import json
import math
import ntpath
import os
import stat
import sys
from collections import Counter
from contextlib import contextmanager
import weakref
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from ..gears import base
from ..jobs import assembly_plan as ap
from ..jobs import assembly_service as asv
from ..jobs import attach as att
from ..jobs import attach_service as ats
from ..jobs import inspection as ins
from ..jobs import inspection_service as isv
from ..jobs import locator_read as lr
from ..jobs import locators as lc
from ..jobs import parts as part_jobs
from ..jobs import service
from ..jobs.model import Job, JobError, check_request_key, expectations, without_save
from ..jobs.result import LAYER_CLEAN, read_problems
from ..jobs.serialise import dump_data, job_to_data
from ..jobs.transport import AcknowledgementLost, StillPending, TransportError, TruncatedResult, new_request_key
from ..spec import sanitize_stem
from ..store import same_path
from ..workbook import layout
from ..workbook.model import Gear, Shaft
from . import box as boxes
from . import live_config, live_state, paths, tools
from .live_config import (STEP_CREATE, STEP_INTERFERENCE, STEP_LAYOUT, STEP_MESH, STEP_PLACE, STEP_READ,
                          STEP_SELECTION, STEP_TURN, AssemblyCapability)
from .live_state import LiveAssembly, LiveGear, LiveJob, LiveState
from .live_tools import (DESCRIBE_WAIT, LOST, NOT_OFFERED, NOT_QUALIFIED, UNAVAILABLE, UNREADABLE, VERIFY_FAILED, Live,
                         _artifacts, _error, _outcome, _stale, land_make, pending, preference_problems)
from .live_tools import (definitely_not_saved, native_save_row, save_collisions, save_folder,
                         save_receipt_rows, save_set_data)


LAYOUT_FORM = "layout"
LAYOUT_OPS = part_jobs.PART_OPS          # what the worker's part interpreter takes; the layout plan uses a subset
GONE = "assembly_gone"
HELD = "assembly_held"
NOT_MESHED = "not_meshed"
CLEANUP_WAIT = 5                          # s: the cleanup asked for at once waits this long, then answers pending
# A plan's notes written before anything was sent, which a landed change makes untrue (jobs.assembly_plan).
_PLANNING_NOTES = tuple(n for n in (getattr(ap, "NOT_RUN", None), getattr(ap, "NEEDS_X3_BUILD", None),
                                    getattr(ap, "NEEDS_X3_EDIT", None)) if n)
_NO_SOLID = ("The read-back has no bodies.", "The read-back has no volumeMm3.")
PLACES = tools.PLACES

# The layout part's reference geometry as the C# part worker reads it back (Readings.cs "features": every feature of
# the tree, [name, GetTypeName2]; GearSolidWorks.Read.Walk). The default template's three base planes come first in
# the tree (swcom and GearSolidWorks select a base plane by that index), so every RefPlane after them is the plan's.
PLANE_TYPE, AXIS_TYPE = "RefPlane", "RefAxis"
TEMPLATE_PLANES = 3
LAYOUT_PLANE_OPS = (base.RefPlane, base.RefPlaneNormal)
LAYOUT_AXIS_OPS = (base.Axis, base.LineAxis)
VOLUME_ZERO = 1e-9                        # mm3: a part with no solid body has no volume
# What reconciling compares a placed gear's frame by: its origin (mm) and its own axis (the rotation's third column);
# its turn about that axis is free (a turning gear may be turned by hand or by a mate).
FRAME_TOLERANCE = 1e-6
# A cleanup's states that are not settled: the hold waits for them.
_CLEANUP_OPEN = ("sent", "pending", "lost")


class Refusal(Exception):
    """A tool's refusal envelope, raised from a helper and answered as it is."""

    def __init__(self, envelope: Dict[str, Any]) -> None:
        super().__init__(envelope.get("error", {}).get("message", ""))
        self.envelope = envelope


def _refuse(code: str, message: str, **fields: Any) -> Refusal:
    return Refusal(tools.failed(code, message, **fields))


def _guarded(handler: Callable[[Live, tools.Session, Dict[str, Any]], Dict[str, Any]]
             ) -> Callable[[Live, tools.Session, Dict[str, Any]], Dict[str, Any]]:
    """A handler whose refusals (a plan the checks refuse, a request the service will not make, a face that does not
    read) are answered as ``invalid_argument`` with every sentence and fix; anything else goes to ``Live._call``."""
    def run(live: Live, session: tools.Session, args: Dict[str, Any]) -> Dict[str, Any]:
        try:
            return handler(live, session, args)
        except Refusal as exc:
            return exc.envelope
        except ap.PlanRefused as exc:
            fields: Dict[str, Any] = {}
            if exc.sentences:
                fields["checks"] = list(exc.sentences)
            if exc.fixes:
                fields["fixes"] = [_fix(f) for f in exc.fixes]
            return tools.failed(tools.INVALID, f"{exc} Nothing was sent.", **fields)
        except (asv.AssemblyServiceError, ins.InspectionError, lc.LocatorError) as exc:
            return tools.failed(tools.INVALID, f"{exc} Nothing was sent.")
    run.__name__ = handler.__name__
    run.__doc__ = handler.__doc__
    return run


def _fix(fix: Any) -> Dict[str, Any]:
    """A fix the checks offered (``workbook.fixes.Fix``), as ``gear_box_check`` gives one. Offered, never applied."""
    return {"title": fix.title, "detail": fix.detail,
            "edits": [{"item": f"{'shaft' if e.sheet == 'Shafts' else 'gear'} {e.item}",
                       "field": boxes.edit_field(e.sheet, e.key), "value": e.value} for e in fix.edits]}


# -- shared ---------------------------------------------------------------------------------------------------------


def _r(value: Any) -> Any:
    return tools._r(value, PLACES)


def _frame(frame: Any) -> Dict[str, Any]:
    return {"rotation": [_r(v) for v in frame.rotation], "atMm": [_r(v) for v in frame.at]}


def _qualified(live: Live, step: str, **combination: Any) -> AssemblyCapability:
    entry, why = live_config.step_coverage(live.capabilities, step, **combination)
    if entry is None:
        raise _refuse(NOT_QUALIFIED, why + " Nothing was sent.",
                      qualified=[a.as_json() for a in live.capabilities.assemblies])
    return entry


def _session_ref(session: tools.Session) -> Callable[[], Optional[tools.Session]]:
    return weakref.ref(session)


def _wait(live: Live, args: Mapping[str, Any]) -> int:
    return live._wait(args)


def _revision(entry: Mapping[str, Any], result: Any) -> Dict[str, Any]:
    revision = getattr(result, "revision", "") if result is not None else ""
    out: Dict[str, Any] = {"revision": revision or None}
    if revision and entry.get("revisions"):
        out["revisionQualified"] = revision in entry["revisions"]
    return out


def _bundle(result: Any) -> Optional[str]:
    library = getattr(result, "library", None) or {}
    bundle = library.get("bundle") if isinstance(library, Mapping) else None
    return bundle if isinstance(bundle, str) and bundle else None


def _notes(landing: Any) -> List[str]:
    """The landing's notes, less the plan's notes from before anything was sent, which the run has made untrue."""
    return [n for n in landing.notes if n not in _PLANNING_NOTES]


def _assembly(state: LiveState) -> LiveAssembly:
    if state.assembly is None:
        raise _refuse(tools.INVALID, "This session has no assembly: start one with gear_assembly {action: new}. "
                                     "Nothing was sent.")
    if state.assembly.state == live_state.ASSEMBLY_GONE:
        raise _refuse(GONE, f"SW-Agent no longer finds the session's assembly by its reference "
                            f"({state.assembly.note}); it was closed or replaced. Nothing is guessed from a title. "
                            "Nothing was sent.", assembly=state.assembly.as_json())
    return state.assembly


def _extension(live: Live) -> str:
    """The extension the capabilities record names (``service.extension``), held to the one whose manifest declares
    the assembly entries (``assembly_service.check_extension``). Raises ``AssemblyServiceError``: nothing is sent."""
    return asv.check_extension(live.capabilities.service.extension)


def _hold_how(hold: Mapping[str, Any]) -> str:
    """What releases a hold, as a sentence: what is still to settle first, then the reconcile."""
    change = hold.get("changeId") or "not named"
    cleanup = hold.get("cleanup") or {}
    if hold.get("what") == live_state.ASSEMBLY_SAVE:
        return f"Review change {change} with sw_change for native save evidence and poll its job if available."
    if hold.get("what") == live_state.CHECK:
        reconcile = f"then review change {change} with sw_change for restoration evidence"
    else:
        reconcile = "then use gear_assembly {action: reconcile} to verify and release the hold"
    if cleanup.get("state") in ("sent", "pending"):
        return (f"SW-Agent's cleanup of change {change} is not finished (job {cleanup.get('jobId') or 'not named'}; "
                f"the user answers it in SW-Agent's tray): poll it with gear_job, {reconcile}.")
    if cleanup.get("state") == "lost":
        return (f"The answer to the cleanup of change {change} never came: gear_job {{action: recover, requestKey: "
                f"\"{cleanup.get('requestKey')}\"}}, {reconcile}.")
    if hold.get("what") == live_state.CHECK:
        return (f"Review change {change} with sw_change for restoration evidence. Reconcile can reread an "
                "incomplete receipt.")
    if hold.get("unreadable"):
        return (f"Look at change {change} with sw_change, and remove what it made with sw_cleanup_change if it made "
                f"anything; {reconcile} (it reads the change's answer again first).")
    if cleanup.get("state") == "done":
        return f"SW-Agent removed what change {change} created, and moves nothing back; {reconcile}."
    refs = hold.get("artifactRefs") or []
    named = f", artifactRefs: [\"{refs[0]}\"]" if refs else ""
    return (f"Remove what change {change} made (sw_cleanup_change {{changeId: \"{change}\"{named}}}, or by hand); "
            f"{reconcile}.")


def _held_refusal(hold: Mapping[str, Any], held: LiveAssembly) -> Refusal:
    why = hold.get("why") or "a change may have left it other than recorded."
    return _refuse(HELD, f"The assembly is held: {why} {_hold_how(hold)} Nothing was sent.",
                   hold=dict(hold), assembly=held.as_json())


def _settled(state: LiveState) -> None:
    """Refuse a new assembly change while the assembly is held (:func:`_hold`: a failed edit, an answer that could not
    be taken) or one of the session's changes is not settled: the box moves on only when a change lands, so a change
    planned meanwhile would be planned on the box as it was (a second assembly.build, a gear placed twice)."""
    held = state.assembly
    if held is not None and held.hold is not None:
        raise _held_refusal(held.hold, held)
    open_jobs = [j for j in state.jobs.values()
                 if (j.what in (live_state.PLACE, live_state.MESH, live_state.CHECK, live_state.ATTACH, live_state.ASSEMBLY_SAVE) and j.state in ("sent", "pending", "lost",
                                                                                 "unreadable"))
                 or ((j.what == live_state.USE or (j.what == live_state.MAKE and j.gears == (live_state.LAYOUT_ID,)))
                     and j.state in ("sent", "pending", "lost"))]
    if open_jobs:
        job = open_jobs[0]
        if job.state == "unreadable" and held is not None:
            _hold(state, job, f"SW-Agent's answer to the {job.what} of {', '.join(job.gears)} could not be taken, so "
                              "the change may have been made.", unreadable=True)
            raise _held_refusal(held.hold, held)
        how = (f"recover it with gear_job {{action: recover, requestKey: \"{job.request_key}\"}}" if job.state == "lost"
               else f"poll it with gear_job {{jobId: \"{job.job_id}\"}}" if job.job_id
               else "its answer could not be read; look at it with sw_change")
        raise _refuse(tools.INVALID, f"The {job.what} of {', '.join(job.gears)} is not finished ({job.state}); the "
                                     f"assembly changes one change at a time: {how} first. Nothing was sent.",
                      pendingJob=job.as_json())


def _hold(state: LiveState, job: LiveJob, why: str, *, artifacts: Sequence[str] = (), unreadable: bool = False
          ) -> Optional[Dict[str, Any]]:
    """Hold the session's assembly after ``job`` (a placement or mesh) may have left it other than its record says.
    Released only by :func:`_reconcile`."""
    held = job.detail.get("assembly", state.assembly)
    if held is None:
        return None
    held.hold = {"what": job.what, "gears": list(job.gears), "requestKey": job.request_key,
                 "jobId": job.job_id or None, "changeId": job.change_id or None, "why": why,
                 "artifactRefs": list(artifacts), "cleanup": None, "unreadable": unreadable}
    return held.hold


def _describe_assembly(live: Live, transport: Any, state: LiveState, document_ref: str, *,
                       ours: bool) -> Mapping[str, Any]:
    """SW-Agent's description of an open assembly by its documentRef (``describeDocument``), checked as an assembly
    (``assembly_service.described_document``). A reference SW-Agent no longer resolves marks the session's own
    assembly gone. Raises :class:`Refusal`."""
    try:
        result = transport.run_operation("describeDocument", {"target": document_ref},
                                         request_key=new_request_key(), wait_seconds=DESCRIBE_WAIT)
    except StillPending as exc:
        raise _refuse(tools.FAILED, f"SW-Agent did not describe the assembly within {DESCRIBE_WAIT} s (job "
                                    f"{exc.job_id}); nothing was sent.") from None
    except AcknowledgementLost:
        raise _refuse(UNAVAILABLE, "SW-Agent's answer to describing the assembly never came; nothing was sent.") \
            from None
    if not result.succeeded:
        code, message = _error(result)
        if _stale(code, message):
            if ours and state.assembly is not None:
                state.assembly.state = live_state.ASSEMBLY_GONE
                state.assembly.note = message
            raise _refuse(code if not ours else GONE,
                          f"SW-Agent no longer finds the assembly by its reference ({message}); it was closed or "
                          "replaced. Nothing is guessed from a title. Nothing was sent.")
        raise _refuse(code, f"SW-Agent could not describe the assembly: {message} Nothing was sent.")
    described = dict(_outcome(result))
    asv.described_document(described, document_ref)        # an assembly, visible, this documentRef: else refused
    return described


def _new_job(live: Live, state: LiveState, what: str, gears: Tuple[str, ...], key: str, session: tools.Session,
             wait: int, **detail: Any) -> LiveJob:
    return live._new_job(state, what, gears, key, live=live, session=_session_ref(session), wait=wait, **detail)


def _send_job(live: Live, state: LiveState, job: LiveJob, send: Callable[[], Any]) -> Dict[str, Any]:
    """Send once; pending or lost comes back as such (poll or recover with gear_job), anything else is landed. An
    answer that cannot be read after the frame went holds the assembly (the change may have been made)."""
    try:
        result = live._send(job, send)
    except Exception:
        if job.state == "unreadable":
            _hold(state, job, f"SW-Agent's answer to the {job.what} of {', '.join(job.gears)} could not be read after "
                              "it was sent, so the change may have been made.", unreadable=True)
        raise
    if result is None:
        return live.unsettled(job)
    return live.land(state, job, result)


def _require_active_box(session: tools.Session, state: LiveState, held: LiveAssembly, box: Any) -> None:
    if state.assembly is not held or held.box is not box or session.box is not box.spec:
        raise _refuse(tools.INVALID, "The active gear_box design has changed since this assembly was planned. "
                                     "Nothing was sent to change the assembly.", assembly=held.as_json())


def _land_box(state: LiveState, job: LiveJob, held: LiveAssembly, box: Any) -> bool:
    """Record the physical change on its assembly. Update the active design only if it still belongs to that job."""
    session = job.detail["session"]()
    expected = job.detail["expectedBox"]
    active = state.assembly is held and held.box is expected and session is not None and session.box is expected.spec
    held.box = box
    if active:
        session.box = box.spec
    return active


_NEWER_BOX = " The active gear_box design changed while SW-Agent was working and is preserved."


# -- gear_assembly --------------------------------------------------------------------------------------------------


ASSEMBLY_ACTIONS = {"get": (), "new": ("shafts", "waitSeconds"), "use": ("assembly", "waitSeconds"), "reconcile": ("waitSeconds",)}


@_guarded
def gear_assembly(live: Live, session: tools.Session, args: Dict[str, Any]) -> Dict[str, Any]:
    state = live.state_for(session)
    action = args.get("action", "get")
    takes = ASSEMBLY_ACTIONS[action]
    extra = [k for k in args if k != "action" and k not in takes]
    if extra:
        return tools.failed(tools.INVALID, f"gear_assembly {action} takes {', '.join(takes) or 'nothing else'}, not "
                                           f"{', '.join(extra)}.")
    if action == "get":
        if state.assembly is None:
            return tools.ok("This session has no assembly yet; start one with gear_assembly {action: new}.",
                            assembly=None)
        held = state.assembly
        layout_row = state.gears.get(live_state.LAYOUT_ID)
        said = f" It is held: {_hold_how(held.hold)}" if held.hold is not None else ""
        return tools.ok(f"The assembly is {held.state}: {len(held.box.spec.shafts)} shaft(s), "
                        f"{len(held.box.placements)} gear(s) placed, {len(held.box.meshes)} mesh(es).{said}",
                        assembly=held.as_json(), layout=layout_row.as_json() if layout_row is not None else None)
    if action == "reconcile":
        return _reconcile(live, session, state, args)
    if action == "use":
        return _assembly_use(live, session, state, args)
    return _assembly_new(live, session, state, args)



def _assembly_use(live: Live, session: tools.Session, state: LiveState, args: Mapping[str, Any]) -> Dict[str, Any]:
    if "gear_attach" not in live.assembly_offered:
        raise _refuse(NOT_OFFERED, "gear_assembly use requires qualified face attachment. Nothing was sent.")
    _settled(state)
    if state.assembly is not None:
        raise _refuse(tools.INVALID, "This session already holds an assembly. Nothing was sent.")
    document_ref = args.get("assembly")
    if not document_ref:
        raise _refuse(tools.INVALID, "gear_assembly use needs the open assembly's documentRef in assembly.")
    expected = session.box
    box = ap.new_box(expected if expected is not None else boxes.spec_from_box({"schema": boxes.SCHEMA}))
    transport = live._granted(session)
    described = _describe_assembly(live, transport, state, document_ref, ours=False)
    document = asv.described_document(described, document_ref)
    key = new_request_key()
    wait = _wait(live, args)
    entry = _qualified(live, STEP_READ)
    request = asv.read_request(asv.AssemblyRecord(document), described, key, extension=_extension(live))
    job = _new_job(live, state, live_state.USE, (), key, session, wait, request=request, box=box,
                   expectedSpec=expected, qualification=entry.as_json())
    result = live._send(job, lambda: transport.run(request.job, request.route, request_key=key, wait_seconds=wait))
    return live.unsettled(job) if result is None else live.land(state, job, result)


def land_use(state: LiveState, job: LiveJob, result: Any) -> Dict[str, Any]:
    out = land_read(state, job, result)
    if not out.get("ok"):
        return out
    session = job.detail["session"]()
    if state.assembly is not None or session is None or session.box is not job.detail["expectedSpec"]:
        return tools.failed(tools.INVALID, "The active design or assembly changed while the assembly was read.")
    landing = job.detail["landing"]
    box = job.detail["box"]
    components = []
    for row in landing.occurrences:
        frame = row["frame"]
        components.append({"name": row["name"], "path": paths.sw_path(row["path"]) if row["path"] else None,
                           "fixed": row["fixed"], "suppression": row["suppression"],
                           "frame": _frame(asv.frame_from_data(frame, row["name"])) if frame is not None else None})
    state.assembly = LiveAssembly(box, record=landing.record, state=live_state.OPEN,
                                  external_baseline=(landing.occurrences, tuple(landing.result.mates)))
    session.box = box.spec
    return tools.ok(f"Using {landing.record.document.title} for face attachment.", assembly=state.assembly.as_json(),
                    observedComponents=components)

def _spec_for(session: tools.Session, shafts: Optional[List[Any]]) -> Any:
    record: Dict[str, Any] = boxes.box_from_spec(session.box) if session.box is not None else {"schema": boxes.SCHEMA}
    if shafts is not None:
        if record.get("shafts") and record["shafts"] != shafts:
            raise _refuse(tools.INVALID, "The session's box holds shafts already "
                                         f"({', '.join(s['id'] for s in record['shafts'])}); leave shafts out to use "
                                         "them, or load a box without shafts with gear_box. Nothing was sent.")
        record["shafts"] = shafts
    if not record.get("shafts"):
        raise _refuse(tools.INVALID, "gear_assembly new needs shafts: give them, or hold a box with shafts (gear_box "
                                     "load). Nothing was sent.")
    try:
        return boxes.spec_from_box(record)
    except boxes.BoxError as exc:
        raise _refuse(tools.INVALID, f"The shafts cannot be held: {exc.problems[0]} Nothing was sent.",
                      problems=exc.problems) from None


def layout_job(plan: base.BuildPlan, request_key: str) -> str:
    """The layout part's ``part.build`` job (§2.3's form, as ``jobs.parts`` writes a gear's): the plan's ops without
    its ``SaveAs``, the globals' expected values in both trig modes, the library. Raises :class:`JobError` for a plan
    the worker's part interpreter does not take."""
    check_request_key(request_key)
    plan = without_save(plan)
    problems = list(plan.check())
    for index, op in enumerate(plan.ops):
        if not isinstance(op, LAYOUT_OPS):
            problems.append(f"Step {index} is {type(op).__name__}, which cannot run as a part operation.")
        elif index and isinstance(op, base.NewPart):
            problems.append(f"Step {index} would create a second part.")
    if not plan.ops or not isinstance(plan.ops[0], base.NewPart) or plan.ops[0].template:
        problems.append("A layout job starts with a part created from the default template.")
    if problems:
        raise JobError("No layout job is made: " + " ".join(problems))
    data = job_to_data(Job(request_key=request_key, plan=plan, expect=expectations(plan)))
    data["library"] = {"name": part_jobs.LIBRARY_NAME, "minVersion": part_jobs.MIN_LIBRARY_VERSION}
    return dump_data(data)


@dataclass(frozen=True)
class LayoutGeometry:
    """The reference geometry a layout plan makes, by the names SolidWorks must keep: its planes and its axes, each in
    op order, and every one of them in op order (what the job reports it kept, ``JobResult.features``)."""

    planes: Tuple[str, ...]
    axes: Tuple[str, ...]
    kept: Tuple[str, ...]


def layout_geometry(plan: base.BuildPlan) -> LayoutGeometry:
    return LayoutGeometry(planes=tuple(op.name for op in plan.ops if isinstance(op, LAYOUT_PLANE_OPS)),
                          axes=tuple(op.name for op in plan.ops if isinstance(op, LAYOUT_AXIS_OPS)),
                          kept=tuple(op.name for op in plan.ops if isinstance(op, LAYOUT_PLANE_OPS + LAYOUT_AXIS_OPS)))


def _names(items: Sequence[str]) -> str:
    return ", ".join(repr(n) for n in items) if items else "none"


def _geometry_problems(built: Any, planned: LayoutGeometry) -> List[str]:
    """The planes and axes SolidWorks' feature tree shows (the read-back, as observed) and those the job says it kept,
    against the plan's, exactly. A tree that did not read, or not as ``[name, type]`` pairs, fails: what the part
    holds is then not observed."""
    problems: List[str] = []
    tree = built.read.get("features")
    if "features" in built.read_errors or "features" not in built.read:
        problems.append("The feature tree was not read back, so the layout part's planes and axes are not observed.")
    elif not isinstance(tree, list) or not all(isinstance(f, list) and len(f) == 2 and all(isinstance(v, str)
                                                                                         for v in f) for f in tree):
        problems.append("The feature tree did not read back as [name, type] pairs, so the layout part's planes and "
                        "axes are not observed.")
    else:
        planes = [name for name, kind in tree if kind == PLANE_TYPE]
        axes = [name for name, kind in tree if kind == AXIS_TYPE]
        if len(planes) < TEMPLATE_PLANES:
            problems.append(f"The feature tree shows {len(planes)} reference plane(s), fewer than the template's "
                            f"{TEMPLATE_PLANES} base planes, so the part is not the one the plan builds on.")
        elif tuple(planes[TEMPLATE_PLANES:]) != planned.planes:
            problems.append(f"The feature tree shows the reference planes {_names(planes[TEMPLATE_PLANES:])} beyond "
                            f"the template's {TEMPLATE_PLANES}, where the layout plan makes exactly "
                            f"{_names(planned.planes)}.")
        if tuple(axes) != planned.axes:
            problems.append(f"The feature tree shows the reference axes {_names(axes)}, where the layout plan makes "
                            f"exactly {_names(planned.axes)}.")
    if "features" in getattr(built, "left_out", ()):
        problems.append("The job's result does not carry the names it kept, so they are not held to the plan.")
    elif tuple(built.features) != planned.kept:
        problems.append(f"The job reports it kept {_names(built.features)}, where the layout plan makes exactly "
                        f"{_names(planned.kept)}.")
    return problems


def layout_problems(built: Any, expect: Optional[Mapping[str, Any]],
                    planned: Optional[LayoutGeometry] = None) -> List[str]:
    """Python's judgement of a clean layout part build: ``jobs.result.read_problems`` (every reading read, no feature
    in error, no rebuild pending, every global against the job's ``expect``) without its gear rules (one solid body,
    a volume); the solid body count **measured** and 0 (a count not read is a failure, never taken as none); no
    volume (a part with no solid body may have no mass properties to read, so a volume that would not read is not
    held against it once the count is 0); the planes and axes observed exactly the plan's (``planned``,
    :func:`layout_geometry`; without it nothing is judged as a layout part). The user's preferences put back
    (``live_tools.preference_problems``). Empty: nothing wrong."""
    read, errors = built.read, dict(built.read_errors)
    if not read and not errors:
        return ["The build's result carries no read-back, so the layout part it made is not verified."]
    volume_error = errors.pop("volumeMm3", None)
    kept = {k: v for k, v in read.items() if k not in ("bodies", "volumeMm3")}
    problems = [p for p in read_problems(replace(built, read=kept, read_errors=errors), expect) if p not in _NO_SOLID]
    bodies = read.get("bodies")
    if "bodies" in errors:
        pass                                      # read_problems named the reading that failed
    elif "bodies" not in read:
        problems.append("The read-back has no solid body count, so that the layout part holds no solid is not "
                        "measured.")
    elif isinstance(bodies, bool) or not isinstance(bodies, int) or bodies != 0:
        problems.append(f"The layout part has {bodies!r} solid bodies, where it holds only planes and axes.")
    volume = read.get("volumeMm3")
    if "volumeMm3" in read:
        if isinstance(volume, bool) or not isinstance(volume, (int, float)) or not abs(volume) <= VOLUME_ZERO:
            problems.append(f"The layout part's volume reads {volume!r} mm3, where a part with no solid body has "
                            "none.")
    elif volume_error is None:
        problems.append("The read-back has neither a volume nor the reason it did not read, so it is not the "
                        "worker's read-back.")
    elif bodies != 0 or isinstance(bodies, bool):
        problems.append(f"The read-back could not read volumeMm3: {volume_error}")
    if planned is None:
        problems.append("The layout plan's planes and axes were not kept, so the part is not judged as a layout part.")
    else:
        problems += _geometry_problems(built, planned)
    if expect is None:
        problems.append("The job's expected values were not kept, so its globals are not judged.")
    return problems + preference_problems(built)


def _assembly_new(live: Live, session: tools.Session, state: LiveState, args: Dict[str, Any]) -> Dict[str, Any]:
    held = state.assembly
    _settled(state)
    if held is not None and (held.state != live_state.PLANNED or held.box.placements):
        raise _refuse(tools.INVALID, f"This session has an assembly already ({held.state}, "
                                     f"{len(held.box.placements)} gear(s) placed); a session holds one. Nothing was "
                                     "sent.", assembly=held.as_json())
    row = state.gears.get(live_state.LAYOUT_ID)
    if row is not None and row.state not in live_state.REUSABLE:
        if row.gear_class.get("form") != LAYOUT_FORM:
            raise _refuse(tools.INVALID, "A gear of this session has the id layout, which the layout part's row "
                                         "takes; discard it, or make it again under another id. Nothing was sent.")
        if not (row.state == live_state.FAILED and not row.artifact_ref):
            raise _refuse(tools.INVALID, f"The layout part is {row.state} already"
                                         f"{f' ({row.title})' if row.title else ''}; it is kept (gear_assembly get), "
                                         "or closed with gear_discard {gear: \"layout\"} first. Nothing was sent.",
                          layout=row.as_json())
    expected_spec = session.box
    spec = _spec_for(session, args.get("shafts"))
    box = ap.new_box(spec)
    plan = ap.layout_part_plan(spec)
    entry = _qualified(live, STEP_LAYOUT)
    extension = _extension(live)          # the assembly jobs go there too: refused now, before a layout part is made
    geometry = layout_geometry(plan)
    key = new_request_key()
    job_text = layout_job(plan, key)
    transport = live._granted(session)
    stem = sanitize_stem(spec.box.name.strip() or "Gearbox") + layout.LAYOUT_SUFFIX
    shafts = ", ".join(s.id for s in spec.shafts)
    route = service.ExtensionRoute(
        entry=live_config.ENTRY_BUILD, extension=extension,
        purpose=f"Gear Generator gear_assembly: build the layout part ({stem}), one axis per shaft.",
        summary=[f"Build the layout part {stem}: axes for shafts {shafts}."[:240],
                 "Nothing is saved; the part is left open, untitled."],
        params={"preferences": list(live_config.BUILD_PREFERENCES)})
    row = LiveGear(id=live_state.LAYOUT_ID, stem=stem, gear_class={"form": LAYOUT_FORM, "flank": "", "options": []},
                   request_key=key)
    if state.assembly is not held or session.box is not expected_spec:
        raise _refuse(tools.INVALID, "The active gear_box design changed while the layout was planned. Nothing was sent.")
    state.gears[live_state.LAYOUT_ID] = row
    state.assembly = LiveAssembly(box=box)
    session.box = spec
    job = live._new_job(state, live_state.MAKE, (live_state.LAYOUT_ID,), key, qualification=entry.as_json(),
                        expect=json.loads(job_text)["expect"], noun="The layout part", geometry=geometry,
                        verify=lambda built, expect: layout_problems(built, expect, geometry))
    try:
        result = live._send(job, lambda: transport.run(job_text, route, wait_seconds=_wait(live, args)))
    except Exception:
        if job.state == "refused":
            row.state = live_state.REFUSED
        else:
            row.job_id, row.change_id = job.job_id, job.change_id
            row.note = "SW-Agent's answer could not be read; the build may have run: poll its job with gear_job."
        raise
    if result is None:
        row.state = live_state.LOST if job.state == "lost" else live_state.BUILDING
        row.job_id, row.change_id = job.job_id, job.change_id
        return live.unsettled(job)
    out = live.land(state, job, result)
    if out.get("ok"):
        out = dict(out, assembly=state.assembly.as_json(),
                   summary=tools.one_line(out["summary"] + " Save it with gear_save {gears: [\"layout\"]} before the "
                                                           "first gear_place."))
    return out


# -- gear_place -----------------------------------------------------------------------------------------------------


GEAR_FIELDS_COMPARED = ("kind", "module", "teeth", "pressure_angle", "face_width", "helix_angle", "hand",
                        "profile_shift", "groove")


def _norm(text: Any) -> Any:
    value = str(text).strip()
    try:
        return round(float(value), 9)
    except ValueError:
        return value.lower()


def _differs(row_spec: Any, built_spec: Any) -> List[str]:
    """The fields a placement depends on where the box's row and the part as built differ."""
    out = []
    helical = built_spec.kind in ("helical", "herringbone")
    for name in GEAR_FIELDS_COMPARED:
        if name == "hand" and not helical:
            continue
        if _norm(getattr(row_spec, name) or "0") != _norm(getattr(built_spec, name) or "0"):
            out.append(name)
    if row_spec.teeth_side_value() != built_spec.teeth_side_value():
        out.append("side")
    if row_spec.process_value() != built_spec.process_value():
        out.append("process")
    return out


def _with_gear_row(box: Any, row: LiveGear, args: Mapping[str, Any], *, attach: bool = False) -> Any:
    """The box with a row for the built gear: the box's own, held to the part as built, or one made from the
    arguments the part was built with (so what is placed is what was built)."""
    design = dict(row.design)
    if not design:
        raise _refuse(tools.INVALID, f"Gear {row.id} has no record of what it was built from in this session, so it "
                                     "cannot be placed. Nothing was sent.")
    built = tools.gear_spec(design)
    spec = box.spec
    existing = next((g for g in spec.gears if g.id == row.id), None)
    if existing is not None:
        different = _differs(existing.gear_spec(spec.box), built)
        if different:
            raise _refuse(tools.INVALID, f"The box's row {row.id} is not the gear that was built: its "
                                         f"{', '.join(different)} differ from the part's. Load a box whose row is the "
                                         "part, or make the gear again. Nothing was sent.")
        return box
    if built.process_value() != (spec.box.process or "printed"):
        raise _refuse(tools.INVALID, f"Gear {row.id} was built {built.process_value()} and the box's process is "
                                     f"{spec.box.process or 'printed'}; a box's gears share one process. Nothing was "
                                     "sent.")
    shaft = args.get("onShaft", "")
    if not shaft and "atPointMm" not in args and not attach:
        raise _refuse(tools.INVALID, f"The box has no row for {row.id}, so say where it goes: onShaft (with atMm), or "
                                     "atPointMm with axis. Nothing was sent.")
    values = {field: boxes.typed(design[key]) for key, field in boxes.GEAR_KEYS.items() if key in design}
    if "drive" in design:
        values["drive"] = boxes.DRIVE_IN[design["drive"]]
    values.update(shaft=shaft, at=boxes.typed(args.get("atMm", 0)))
    gear = Gear(id=row.id, row=max([g.row for g in spec.gears] + [0]) + 1, **values)
    return replace(box, spec=replace(spec, gears=spec.gears + (gear,)))


def _made_for(row: LiveGear) -> Optional[Tuple[int, float]]:
    design = row.design
    if design.get("kind") != "bevel":
        return None
    if "mateTeeth" not in design:
        raise _refuse(tools.INVALID, f"Bevel gear {row.id} was built without mateTeeth, so the mate it was cut for "
                                     "is not known. Nothing was sent.")
    return int(design["mateTeeth"]), float(design.get("shaftAngleDeg", 90.0))


@_guarded
def gear_place(live: Live, session: tools.Session, args: Dict[str, Any]) -> Dict[str, Any]:
    state = live.state_for(session)
    held = _assembly(state)
    gear_id = args["gear"]
    if held.external_baseline is not None:
        raise _refuse(NOT_QUALIFIED, "gear_place needs a layout assembly. Use gear_attach on this assembly.")
    _settled(state)
    expected_box = held.box
    _require_active_box(session, state, held, expected_box)
    if gear_id == live_state.LAYOUT_ID:
        raise _refuse(tools.INVALID, "The layout part is placed by the first gear_place, fixed at the origin; place "
                                     "a gear. Nothing was sent.")
    layout_row = state.gears.get(live_state.LAYOUT_ID)
    if layout_row is None or layout_row.gear_class.get("form") != LAYOUT_FORM:
        raise _refuse(tools.INVALID, "The session has no layout part; gear_assembly {action: new} builds it. Nothing "
                                     "was sent.")
    if layout_row.state != live_state.SAVED or not layout_row.path:
        raise _refuse(tools.INVALID, f"The layout part is {layout_row.state}, not saved: a component must be a saved "
                                     "file (F4). Save it with gear_save {gears: [\"layout\"]}. Nothing was sent.")
    row = state.gears.get(gear_id)
    if row is None or row.gear_class.get("form") == LAYOUT_FORM:
        raise _refuse(tools.INVALID, f"There is no gear {gear_id} built in this session; gear_make, then gear_save. "
                                     "Nothing was sent.")
    if row.state != live_state.SAVED or not row.path:
        raise _refuse(tools.INVALID, f"Gear {gear_id} is {row.state}, not saved: a component must be a saved file "
                                     "(F4). Save it with gear_save. Nothing was sent.", gear=row.as_json())
    box = expected_box
    if not box.layout_path:
        box = ap.with_layout(box, layout_row.path)
    elif not same_path(box.layout_path, layout_row.path):
        raise _refuse(tools.INVALID, "The assembly holds another layout part than the session's saved one. Nothing "
                                     "was sent.")
    box = _with_gear_row(box, row, args)
    hold = args.get("hold", ap.HOLD_TURNING)
    point = args.get("atPointMm")
    plan = ap.place_plan(box, gear_id, row.path, hold=hold, turn_deg=args.get("turnDeg"),
                         phase_to=args.get("phaseTo"), made_for=_made_for(row),
                         on_shaft=args.get("onShaft"), at_mm=args.get("atMm"), at_point=point, axis=args.get("axis"))
    first = plan.job == asv.ENTRY_BUILD
    step = STEP_CREATE if first else STEP_PLACE
    entry = _qualified(live, step, hold=hold)
    extension = _extension(live)
    key = new_request_key()
    transport = live._granted(session)
    if first:
        request = asv.build_request(plan, key, extension=extension)
    else:
        if held.record is None:
            raise _refuse(tools.INVALID, "The assembly has no record of SW-Agent's yet, so it cannot be edited. "
                                         "Nothing was sent.")
        _require_active_box(session, state, held, expected_box)
        described = _describe_assembly(live, transport, state, held.record.document.document_ref, ours=True)
        request = asv.edit_request(plan, held.record, described, key, extension=extension)
    wait = _wait(live, args)
    _require_active_box(session, state, held, expected_box)
    _settled(state)
    job = _new_job(live, state, live_state.PLACE, (gear_id,), key, session, wait, request=request, plan=plan,
                   qualification=entry.as_json(), step=step, assembly=held, expectedBox=expected_box)
    return _send_job(live, state, job, lambda: transport.run(request.job, request.route, request_key=key,
                                                             wait_seconds=wait))


def land_place(state: LiveState, job: LiveJob, result: Any) -> Dict[str, Any]:
    request, plan = job.detail["request"], job.detail["plan"]
    held = job.detail["assembly"]
    common = {"jobId": job.job_id or None, "changeId": job.change_id or None, "requestKey": job.request_key,
              "gear": job.gears[0], "job": request.kind}
    landing, refusal = _landing(request, result, job, common, state)
    if refusal is not None:
        return refusal
    if not landing.ok:
        return _failed_change(state, job, landing, f"{plan.placement.gear} was not placed", common)
    _release(held, job)
    box_active = _land_box(state, job, held, plan.box)
    held.record = landing.record
    held.revision = getattr(landing.result, "revision", "") or held.revision
    held.bundle = _bundle(landing.result) or held.bundle
    if request.kind == asv.ENTRY_BUILD:
        held.state = live_state.OPEN
        held.change_id = landing.change_id or ""
        whole = landing.outcome.outcome if landing.outcome is not None else {}
        owned = [a for a in _artifacts(whole, ("artifacts",))
                 if a.get("changeId") == held.change_id and isinstance(a.get("document"), Mapping)
                 and held.record is not None
                 and a["document"].get("documentRef") == held.record.document.document_ref]
        held.artifact_ref = owned[0]["artifactRef"] if len(owned) == 1 else ""
        if owned and held.record is not None and isinstance(owned[0]["document"].get("configuration"), str):
            held.record = replace(held.record, document=replace(held.record.document,
                                  configuration=owned[0]["document"]["configuration"]))
    placement = plan.placement
    read = landing.frames.get(placement.handle)
    component = landing.record.component(placement.handle) if landing.record is not None else None
    entry = job.detail.get("qualification", {})
    out = {"component": {"handle": placement.handle, "name": component.name if component else None,
                         "identity": component.identity if component else None},
           "frame": _frame(placement.frame), "frameRead": _frame(read) if read is not None else None,
           "turnDeg": _r(placement.turn_deg), "turnFrom": placement.turn_from, "hold": placement.hold,
           "role": placement.role, "shaft": placement.shaft, "checks": list(plan.check_errors),
           "warnings": list(plan.warnings), "notes": _notes(landing), "assembly": held.as_json(),
           "bundle": _bundle(landing.result), "qualification": entry, **_revision(entry, landing.result), **common}
    made = "made the assembly with the layout part fixed at its origin and" if request.kind == asv.ENTRY_BUILD \
        else "edited the assembly:"
    return tools.ok(f"SW-Agent {made} placed {placement.gear} as {out['component']['name'] or placement.handle} "
                    f"(change {landing.change_id}). {plan.summary}" + ("" if box_active else _NEWER_BOX),
                    boxActive=box_active, **out)



@_guarded
def save_assembly(live: Live, session: tools.Session, args: Dict[str, Any]) -> Dict[str, Any]:
    qualification = live.capabilities.assembly_save()
    if qualification is None:
        raise _refuse(NOT_QUALIFIED, "Assembly first save requires qualified development evidence.")
    if "gears" in args or "frame" in args:
        raise _refuse(tools.INVALID, "Use assembly: true by itself. Save the layout and gears before placing them.")
    state = live.state_for(session)
    _settled(state)
    held = _assembly(state)
    box, record = held.box, held.record
    _require_active_box(session, state, held, box)
    if held.state != live_state.OPEN or held.external_baseline is not None or record is None or not held.change_id \
            or not held.artifact_ref or record.document.change_id != held.change_id:
        raise _refuse(tools.INVALID, "Assembly first save requires this session's owned assembly creation receipt.")
    if record.document.path:
        raise _refuse(tools.INVALID, f"The assembly already has a file at {record.document.path}.")
    if held.revision not in qualification.revisions:
        raise _refuse(NOT_QUALIFIED, f"Assembly first save is not qualified for SolidWorks revision {held.revision!r}.")
    try:
        folder = save_folder(session, args.get("folder") or state.folder)
        stem = sanitize_stem(box.spec.box.name, fallback="Assembly")
        if stem.split(".")[0].rstrip().upper() in {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
                                           *(f"{k}{n}" for k in ("COM", "LPT") for n in "123456789\u00b9\u00b2\u00b3")}:
            raise paths.PathRefused(f"The box name {stem!r} is a reserved Windows filename.")
        destination = paths.windows_path(ntpath.join(folder, stem + ".SLDASM"), "assembly destination")
        sidecar = paths.windows_path(boxes.sidecar_path(destination), "sidecar destination")
        taken = save_collisions(session, folder, [destination, sidecar])
    except (OSError, paths.PathRefused) as exc:
        raise _refuse(tools.INVALID, str(exc)) from None
    if taken:
        raise _refuse(tools.INVALID, f"{taken[0]} already exists. Choose another folder. Nothing was sent.",
                      existing=[paths.sw_path(p) for p in taken])

    ref = record.document.document_ref
    transport = live._granted(session)
    source = asv.described_document(_describe_assembly(live, transport, state, ref, ours=True), ref)
    if source.path or not source.configuration or (record.document.configuration is not None
                                                     and source.configuration != record.document.configuration):
        raise _refuse(tools.INVALID, "The owned assembly's path or configuration has changed since it was recorded.")
    _require_active_box(session, state, held, box)
    _settled(state)
    key, wait = new_request_key(), _wait(live, args)
    data = save_set_data(folder, [ref], [destination],
                         f"Gear Generator gear_save: first native save of the owned assembly to {destination}.")
    data["activeConfiguration"] = source.configuration
    job = _new_job(live, state, live_state.ASSEMBLY_SAVE, ("assembly",), key, session, wait,
                   assembly=held, expectedBox=box, source=source, destination=destination, sidecar=sidecar,
                   folder=folder, local=session.local, qualification=qualification.as_json())
    return _send_job(live, state, job, lambda: transport.run_operation("runSnippet", data, request_key=key,
                                                                       wait_seconds=wait))


@contextmanager
def _verified_native_file(path: str, native: Mapping[str, Any]):
    """Verify the receipt hash and keep the same local file open through publication.

    Native Windows on Python 3.12+ also exposes the saved Win32 file ID. On other runtimes a byte-identical
    replacement before the first local observation is indistinguishable from the file in the receipt.
    """
    def signature(info: os.stat_result) -> tuple:
        reparse_point = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        if not stat.S_ISREG(info.st_mode) or reparse_point:
            raise OSError("The verified native assembly path is no longer an ordinary file.")
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    expected = signature(os.lstat(path))
    if os.name == "nt" and sys.version_info >= (3, 12):
        identity = native["identity"]
        # CPython 3.12+ exposes the Win32 volume serial number and 128-bit file ID.
        if expected[:2] != (identity["volume"], identity["low"] | identity["high"] << 64):
            raise OSError("The native assembly file identity no longer matches SW-Agent's verified save receipt.")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = signature(os.fstat(stream.fileno()))
        # On Windows the path and open handle can report different creation/change times in st_ctime_ns.
        # Compare their common file evidence, then check each view against its own baseline.
        comparable = slice(0, 4) if os.name == "nt" else slice(None)
        if opened[comparable] != expected[comparable]:
            raise OSError("The verified native assembly path or file changed before sidecar publication.")

        def require_same_file() -> None:
            if signature(os.fstat(stream.fileno())) != opened or signature(os.lstat(path)) != expected:
                raise OSError("The verified native assembly path or file changed before sidecar publication.")

        require_same_file()
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        if expected[2] != native["length"] or digest.hexdigest() != native["sha256"].lower():
            raise OSError("The native assembly bytes no longer match SW-Agent's verified save receipt.")
        require_same_file()
        yield require_same_file


def land_assembly_save(state: LiveState, job: LiveJob, result: Any) -> Dict[str, Any]:
    held, source = job.detail["assembly"], job.detail["source"]
    destination, sidecar = job.detail["destination"], job.detail["sidecar"]
    ref = source.document_ref
    common = {"jobId": job.job_id or None, "changeId": job.change_id or None, "requestKey": job.request_key}
    code, message = _error(result)
    if not result.job_id:
        _release(held, job)
        return tools.failed(code, message, assembly=held.as_json(), saved=[], **common)
    try:
        outcome = result.whole_outcome()
    except TruncatedResult:
        outcome = {}
        job.state = "unreadable"
        code, message = UNREADABLE, "SW-Agent's whole assembly save receipt could not be read."
    ([row], complete) = save_receipt_rows(outcome, [ref], [destination])
    route_matches = (outcome.get("route") == "first-native-save-set" and bool(job.change_id)
                     and outcome.get("changeId") == job.change_id)
    stopped = outcome.get("actDispatched") is False or code == "not_confirmed"
    saved = (route_matches and outcome.get("actDispatched") is True and not stopped and
             native_save_row(row, ref, destination, 2, configuration=source.configuration))
    status = "saved" if saved else "unverified"
    if not saved and ((stopped and "files" not in outcome) or route_matches and definitely_not_saved(row)):
        status = "not-saved"
    if saved:
        document = asv.described_document(row["document"], ref)
        held.record = replace(held.record, document=replace(document, change_id=held.change_id))
        state.folder = job.detail["folder"]

    checks = outcome.get("verification")
    success = (result.succeeded and outcome.get("outcome") == "success" and complete and saved
               and outcome.get("requestedWriteCompleted", True) is True
               and isinstance(checks, Mapping) and checks.get("bystandersPreserved") is True
               and checks.get("savedPathsAndLiveRemapsVerified") is True)
    common.update(saved=[{"assembly": True, "path": paths.sw_path(destination)}] if saved else [],
                  notSaved=[] if saved else [{"assembly": True, "status": status}],
                  sidecar={"status": "not-written", "path": paths.sw_path(sidecar)})
    if not success:
        if status != "not-saved":
            _hold(state, job, "The complete first native assembly save was not verified.",
                  unreadable=job.state == "unreadable")
        else:
            _release(held, job)
        if result.succeeded and code != UNREADABLE:
            code, message = VERIFY_FAILED, "SW-Agent did not verify the complete assembly save."
        return tools.failed(code, message + " The box sidecar was not written.", assembly=held.as_json(), **common)

    _release(held, job)
    folder, local = job.detail["folder"], job.detail["local"]
    try:
        with _verified_native_file(local(destination), row["nativeFile"]) as same:
            if any(name.casefold() == ntpath.basename(sidecar).casefold() for name in os.listdir(local(folder))):
                raise FileExistsError(f"{sidecar} already exists")
            boxes.write_sidecar(job.detail["expectedBox"].spec, destination, local(sidecar), create_only=True,
                                before_publish=same)
    except (OSError, boxes.StoreError) as exc:
        return tools.failed(tools.FAILED, f"The assembly was saved to {destination}. The box sidecar could not be "
                            f"created: {exc}.", assembly=held.as_json(), **common)
    common["sidecar"].update(status="written", nativeSha256=row["nativeSha256"],
                             nativeFileIdentity=("matched-receipt" if os.name == "nt" and sys.version_info >= (3, 12)
                                                 else "stable-during-publication"))
    session = job.detail["session"]()
    box_active = state.assembly is held and session is not None and session.box is job.detail["expectedBox"].spec
    return tools.ok(f"Saved the assembly and its box sidecar in {folder}." + ("" if box_active else _NEWER_BOX),
                    assembly=held.as_json(), boxActive=box_active, **common)


@_guarded
def gear_attach(live: Live, session: tools.Session, args: Dict[str, Any]) -> Dict[str, Any]:
    for option in ("meshWith", "turnTest", "turnTestDeg"):
        if option in args:
            raise _refuse(NOT_QUALIFIED, f"gear_attach {option} is unavailable. No assembly edit was sent.")
    entry = _qualified(live, live_config.STEP_ATTACH)
    phase_entries = ()
    phase_to = args.get("phaseTo")
    if phase_to is not None:
        if "turnDeg" in args:
            raise _refuse(tools.INVALID, "Choose either turnDeg or phaseTo for gear_attach.")
        attach_entry = entry
        entry = _qualified(live, live_config.STEP_ATTACH_PHASE)
        phase_entries = (attach_entry, entry, _qualified(live, STEP_READ), _qualified(live, STEP_SELECTION))
    state = live.state_for(session)
    _settled(state)
    held = _assembly(state)
    expected_box = held.box
    _require_active_box(session, state, held, expected_box)
    if held.state != live_state.OPEN or held.record is None:
        raise _refuse(tools.INVALID, "gear_attach needs an open assembly held by this session.")
    record = held.record
    document_ref = record.document.document_ref
    if args.get("assembly", document_ref) != document_ref:
        raise _refuse(tools.INVALID, "The requested assembly differs from the session's active assembly.")
    locators = []
    configurations = set()
    for key in ("axis", "face"):
        locator_id = args[key]
        selected = state.locators.get(locator_id)
        if selected is None:
            raise _refuse(tools.INVALID, f"Unknown {key} locator {locator_id}. Use gear_selection.")
        locator, item, configuration = selected
        configurations.add(configuration)
        if isinstance(locator, lr.EdgeLocator):
            raise _refuse(NOT_QUALIFIED, f"{key} locator {locator_id} is a circular edge. "
                                        "Circular-edge attachment is unavailable.")
        if item.top_level is not True:
            raise _refuse(tools.INVALID, f"{key} locator {locator_id} belongs to a nested component.")
        locators.append(locator)
    gear = args["gear"]
    row = state.gears.get(gear)
    if row is None or row.gear_class.get("form") == LAYOUT_FORM or row.state != live_state.SAVED or not row.path:
        raise _refuse(tools.INVALID, f"Gear {gear} must be saved with gear_save before attachment.")
    if expected_box.placement(gear) is not None:
        raise _refuse(tools.INVALID, f"Gear {gear} is already placed.")
    partner = expected_box.placement(phase_to) if phase_to is not None else None
    if phase_to is not None:
        component = record.component(partner.handle) if partner is not None else None
        if (component is None or component.gear != phase_to or component.unresolved or not component.identity
                or not same_path(component.path, partner.part_path)):
            raise _refuse(tools.INVALID, f"phaseTo needs a placed gear with a current occurrence identity: {phase_to}.")
    box = _with_gear_row(expected_box, row, {}, attach=True)
    handle = f"{layout.GEAR_HANDLE}{[g.id for g in box.spec.gears].index(gear) + 1}"
    turn = args.get("turnDeg", 0.0)
    plan = att.plan_attach(gear, handle, *locators, args.get("offsetMm", 0.0), document_ref=document_ref,
                           box_components=record.identities(), turn_deg=turn,
                           bevel=tools.gear_spec(row.design).kind == "bevel")
    shaft_id = f"{gear}-attach"
    if box.spec.shaft(shaft_id) is not None:
        raise _refuse(tools.INVALID, f"Shaft {shaft_id} already exists in the design.")
    shaft = Shaft(shaft_id, "", *(repr(v) for v in plan.origin), ", ".join(repr(v) for v in plan.axis))
    gears = tuple(replace(g, shaft=shaft_id, at="0") if g.id == gear else g for g in box.spec.gears)
    spec = replace(box.spec, shafts=box.spec.shafts + (shaft,), gears=gears)
    wait = _wait(live, args)
    extension = _extension(live)
    transport = live._granted(session)
    described = _describe_assembly(live, transport, state, document_ref, ours=True)
    read_key = lr.new_locator_request_key()
    read_data = lr.locator_read_job(document_ref, request_key=read_key, references=plan.locators)
    read_route = lr.locator_read_route(asv.described_document(described, document_ref).read_target, extension=extension)
    read_job = _new_job(live, state, live_state.ATTACH_READ, (gear,), read_key, session, wait, job=read_data,
                        described=described)
    result = live._send(read_job, lambda: transport.run(read_data, read_route, request_key=read_key,
                                                       wait_seconds=wait))
    if result is None:
        return dict(live.unsettled(read_job), editSent=False)
    checked = live.land(state, read_job, result)
    if not checked.get("ok"):
        return checked
    read = read_job.detail["read"]
    if configurations != {read.configuration}:
        raise _refuse(tools.INVALID, "A locator was selected in a different assembly configuration. Use gear_selection.")
    key = new_request_key()
    if held.record is not record:
        raise _refuse(tools.INVALID, "The active assembly record changed during the locator recheck.")
    observed = None
    turn_from = "turnDeg" if "turnDeg" in args else "default"
    if partner is not None:
        # Use geometry from the checked references read, including the seat's actual position and axis.
        for locator in plan.locators:
            status = lr.recheck_locator(locator, read)
            if status.state != lc.CURRENT or not status.face_checked:
                raise _refuse(tools.INVALID, status.sentence or f"Could not check the exact locator {locator.id}.")
        fresh = [replace(lr.locator_from_read(locator.id, read.item(locator.id)), reference=locator.reference)
                 for locator in plan.locators]
        plan = att.plan_attach(gear, handle, *fresh, args.get("offsetMm", 0.0), document_ref=document_ref,
                               box_components=record.identities())
        part_width = tools.gear_spec(row.design).face_width_mm()
        midpoint = tuple(at + direction * part_width / 2 for at, direction in zip(plan.origin, plan.axis))
        shaft = Shaft(shaft_id, "", *(repr(v) for v in midpoint), ", ".join(repr(v) for v in plan.axis))
        spec = replace(spec, shafts=box.spec.shafts + (shaft,))
        _require_active_box(session, state, held, expected_box)
        _settled(state)
        partner_key = new_request_key()
        partner_request = asv.read_request(record, described, partner_key, extension=extension,
                                           bind_handles=(partner.handle,), exact_handles=(partner.handle,))
        partner_job = _new_job(live, state, live_state.READ, (phase_to,), partner_key, session, wait,
                               request=partner_request, qualification=_qualified(live, STEP_READ).as_json())
        partner_result = live._send(partner_job, lambda: transport.run(
            partner_request.job, partner_request.route, request_key=partner_key, wait_seconds=wait))
        if partner_result is None:
            return dict(live.unsettled(partner_job), editSent=False)
        out = live.land(state, partner_job, partner_result)
        if not out.get("ok"):
            return dict(out, editSent=False)
        observed = partner_job.detail["landing"]
        revision = observed.result.revision
        missing = [e.step for e in phase_entries if revision not in e.revisions]
        if missing:
            raise _refuse(NOT_QUALIFIED, f"phaseTo has no attachment evidence for {', '.join(missing)} on the running "
                                        f"SolidWorks revision {revision or 'unknown'}. No assembly edit was sent.")
        partner_frame = observed.frames.get(partner.handle)
        if (partner_frame is None or observed.result.read.get("configuration") != read.configuration
                or held.record is not record):
            raise _refuse(tools.INVALID, "The assembly changed or the phase partner frame could not be read "
                                        "in the attachment configuration.")
        turn = math.degrees(ap.attachment_phase(replace(box, spec=spec), gear, plan.frame, phase_to, partner_frame))
        turn_from = f"phaseTo {phase_to}"
        frame, _, _ = att.attach_frame(fresh[0].surface, fresh[1].surface, args.get("offsetMm", 0.0), turn)
        plan = replace(plan, frame=frame)
    placement = ap.Placement(gear, handle, shaft_id, ap.HOLD_TURNING, ap.ROLE_ANCHOR,
                             math.radians(turn), turn, turn_from, plan.frame, row.path,
                             point=midpoint if partner is not None else plan.origin)
    box = replace(box, spec=spec, placements=box.placements + (placement,))
    request = ats.attach_request(plan, row.path, record, described, read, key, extension=extension,
                                 phase_handle=partner.handle if partner else "", observed=observed)
    _require_active_box(session, state, held, expected_box)
    _settled(state)
    job = _new_job(live, state, live_state.ATTACH, (gear,), key, session, wait, request=request, plan=plan,
                   box=box, assembly=held, expectedBox=expected_box, qualification=entry.as_json(),
                   turnDeg=turn if phase_to is not None else args.get("turnDeg"), turnFrom=turn_from,
                   phaseHandle=partner.handle if partner is not None else "")
    return _send_job(live, state, job, lambda: transport.run(request.job, request.route, request_key=key,
                                                            wait_seconds=wait))


def land_attach_read(state: LiveState, job: LiveJob, result: Any) -> Dict[str, Any]:
    common = {"jobId": job.job_id or None, "requestKey": job.request_key, "editSent": False}
    if not result.succeeded:
        code, message = _error(result)
        return tools.failed(code, f"The locator recheck failed: {message}", **common)
    try:
        job.detail["read"] = lr.parse_locator_read(result.job_value(), job.detail["job"],
                                                  described=job.detail["described"])
    except (lc.LocatorError, TransportError, TruncatedResult, ValueError) as exc:
        return tools.failed(UNREADABLE, f"The locator recheck could not be read: {exc}", **common)
    return tools.ok("The locator recheck was read. An attachment edit requires a fresh gear_attach call.", **common)


def land_attach(state: LiveState, job: LiveJob, result: Any) -> Dict[str, Any]:
    request, plan = job.detail["request"], job.detail["plan"]
    held = job.detail["assembly"]
    common = {"jobId": job.job_id or None, "changeId": job.change_id or None, "requestKey": job.request_key,
              "gear": plan.gear}
    landing, refusal = _landing(request, result, job, common, state)
    if refusal is not None:
        return refusal
    read = landing.frames.get(plan.handle)
    if landing.ok:
        problems = (att.check_attached(plan, read, turn_deg=job.detail["turnDeg"], turn_from=job.detail["turnFrom"]) if read is not None
                    else ["The attached gear frame was not read."])
        phase_handle = job.detail["phaseHandle"]
        if phase_handle:
            expected = request.job["frames"][phase_handle]
            partner_read = landing.frames.get(phase_handle)
            if (landing.result.components.get(phase_handle) != request.job["components"][phase_handle]["name"]
                    or partner_read is None
                    or any(abs(a - b) > ap.FRAME_TOLERANCE
                           for a, b in zip((*partner_read.rotation, *partner_read.at),
                                           (*expected["rotation"], *expected["at"])))):
                problems.append("The attachment did not confirm the phase partner stayed on the frame used.")
        if plan.handle not in landing.constrained:
            problems.append("The attached gear's freedom to turn was not read.")
        if problems:
            landing = replace(landing, ok=False, problems=tuple(problems), record=request.record)
    if not landing.ok:
        return _failed_change(state, job, landing, f"{plan.gear} was not attached", common)
    _release(held, job)
    active = _land_box(state, job, held, job.detail["box"])
    held.record = landing.record
    held.revision = getattr(landing.result, "revision", "") or held.revision
    held.bundle = _bundle(landing.result) or held.bundle
    component = held.record.component(plan.handle)
    entry = job.detail["qualification"]
    phase_result = {}
    if job.detail["phaseHandle"]:
        turn_read = att.turn_read_deg(plan, read, job.detail["turnDeg"])
        phase_result = {"turnDeg": _r(turn_read), "turnFrom": job.detail["turnFrom"]}
    return tools.ok(f"Attached {plan.gear} as {component.name}." + ("" if active else _NEWER_BOX),
                    boxActive=active, component={"handle": component.handle, "name": component.name,
                                                 "identity": component.identity},
                    mates=[m.name for m in held.record.mates[len(request.record.mates):]], frameRead=_frame(read),
                    assembly=held.as_json(), qualification=entry, **_revision(entry, landing.result), **phase_result, **common)

def _landing(request: Any, result: Any, job: LiveJob, common: Mapping[str, Any],
             state: Optional[LiveState] = None) -> Tuple[Any, Optional[Dict]]:
    """``assembly_service.land``; an answer that cannot be taken is never taken as made. A write's (``state`` given)
    holds the assembly until it is reconciled."""
    try:
        return asv.land(request, result), None
    except asv.AssemblyServiceError as exc:
        job.state = "unreadable"
        fields: Dict[str, Any] = dict(common)
        said = ""
        if state is not None and request.kind != asv.ENTRY_READ:
            hold = _hold(state, job, f"SW-Agent's answer to the {job.what} of {', '.join(job.gears)} (change "
                                     f"{job.change_id or 'not named'}) cannot be taken, so the change may have been "
                                     "made.", unreadable=True)
            if hold is not None:
                fields["hold"] = dict(hold)
                said = f" The assembly is held: {_hold_how(hold)}"
        return None, tools.failed(UNREADABLE, f"SW-Agent answered, and its answer cannot be taken: {exc} The change "
                                              f"may have been made (change {job.change_id or 'not named'}); the box "
                                              "keeps the assembly as it was, and nothing is taken as made. Look at it "
                                              f"with sw_change before anything else.{said}", **fields)


def _release(held: Optional[LiveAssembly], job: LiveJob) -> None:
    """A held change's own answer, read again, landed clean: the hold it set is over (the box moves on with it)."""
    if held is not None and held.hold is not None and held.hold.get("requestKey") == job.request_key:
        held.hold = None


def _may_have_changed(landing: Any) -> bool:
    """Whether a failed change may have left anything (fail closed: not known is yes). A refusal SW-Agent recorded
    nothing for, or one before its act with nothing retained, did not."""
    if landing.layer == LAYER_CLEAN:
        return True
    if landing.outcome is not None:
        return bool(landing.outcome.ran or landing.outcome.retained_artifacts)
    partial = landing.partial
    if partial is None:
        return False                          # SW-Agent refused the job before it recorded anything
    return partial.act_dispatched is not False or bool(partial.retained_artifacts)


def _change_artifacts(landing: Any) -> List[str]:
    """The artifacts SW-Agent named for a change, as its report has them: the outcome's ``artifacts`` and
    ``retainedArtifacts``, or, when the job's result could not be read whole, the retained ones the receipt kept."""
    whole = landing.outcome.outcome if landing.outcome is not None else {}
    refs = [a["artifactRef"] for a in _artifacts(whole)]
    if not refs and landing.partial is not None:
        refs = [a["artifactRef"] for a in landing.partial.retained_artifacts if isinstance(a.get("artifactRef"), str)]
    return list(dict.fromkeys(refs))


def _turn_json(report: Any) -> Optional[Dict[str, Any]]:
    if report is None:
        return None
    return {"ok": report.ok, "drive": report.drive, "stepDeg": _r(report.step_deg),
            "startDeg": _r(report.start_deg) if report.start_deg is not None else None,
            "driveSenseMeasured": report.drive_sense_measured,
            "gears": [{"gear": g.gear, "component": g.handle, "measuredDeg": _r(g.measured_deg),
                       "expectedDeg": _r(g.expected_deg), "ok": g.ok} for g in report.gears],
            "back": dict(report.back), "failures": list(report.failures), "left": list(report.left),
            "trouble": list(report.trouble)}


def _failed_change(state: LiveState, job: LiveJob, landing: Any, what: str,
                   common: Mapping[str, Any]) -> Dict[str, Any]:
    """A change that failed (§2.4's three layers) or ran and was judged wrong: the box keeps the assembly as it was;
    what SW-Agent and the job say it left is named; a live edit's leftovers go to SW-Agent's cleanup at once (§2.5,
    decision 4)."""
    request = job.detail["request"]
    partial = landing.partial
    code = landing.error_code or (VERIFY_FAILED if landing.layer == LAYER_CLEAN else tools.FAILED)
    sentence = landing.sentence()
    fields: Dict[str, Any] = {"layer": landing.layer, "problems": list(landing.problems), "notes": _notes(landing),
                              **common}
    report = landing.turn_test or (partial.turn_test if partial is not None else None)
    if report is not None:
        fields["turnTest"] = _turn_json(report)
    if partial is not None:
        fields.update(stoppedAt=partial.stopped_at, failures=[list(f) for f in partial.failures],
                      createdComponents=list(partial.created_components), createdMates=list(partial.created_mates),
                      retained=len(partial.retained_artifacts), actDispatched=partial.act_dispatched)
        if partial.difference is not None:
            fields["difference"] = {"problems": list(partial.difference.problems),
                                    "notes": list(partial.difference.notes),
                                    "carried": list(partial.difference.carried)}
    artifacts = _change_artifacts(landing)
    message = f"{what}: {sentence}"
    if request.kind == asv.ENTRY_EDIT:
        if _may_have_changed(landing):
            job.change_id = landing.change_id or job.change_id
            hold = _hold(state, job, f"The {job.what} of {', '.join(job.gears)} failed after it reached SolidWorks "
                                     f"(change {landing.change_id or 'not named'}), so the assembly may hold what it "
                                     "made.", artifacts=artifacts)
            if artifacts and landing.change_id:
                cleanup = _cleanup_at_once(state, job, landing.change_id, artifacts)
                fields["cleanup"] = cleanup
                message += " " + cleanup["said"]
            else:
                message += (" SW-Agent named no artifact for the change, so nothing could be given to its cleanup; "
                            "what it made is in its change record (sw_change).")
            if hold is not None:
                fields["hold"] = dict(hold)
                message += f" The assembly is held until it is reconciled: {_hold_how(hold)}"
        else:
            message += " Nothing reached SolidWorks."
    elif request.kind == asv.ENTRY_BUILD and artifacts:
        message += (" The assembly the creation made is left open and unsaved, and SW-Agent keeps it under the change "
                    f"{landing.change_id}: sw_cleanup_change closes it.")
    return tools.failed(code, message, f"{what}: {sentence}", **fields)


def _cleanup_at_once(state: LiveState, job: LiveJob, change_id: str, artifacts: Sequence[str]) -> Dict[str, Any]:
    """Ask SW-Agent to remove what a failed edit made (``cleanupChange``, by its change id and the first artifact it
    named: a live-edit cleanup takes exactly one, ``AgentCleanupPlan.CoversRequest``), at once and once. Answers what
    came back: done, pending (the user's tray answer), or why it could not be asked; the assembly's hold follows it."""
    live: Live = job.detail["live"]
    ref = job.detail.get("session")
    session = ref() if callable(ref) else None
    sent = list(artifacts[:1])
    out: Dict[str, Any] = {"changeId": change_id, "artifactRefs": sent}
    held = job.detail["assembly"]
    hold = held.hold
    if len(artifacts) > 1:
        out["notSent"] = list(artifacts[1:])
    if session is None or not session.live_grant():
        out.update(state="not asked", said=(f"The cleanup of change {change_id} could not be asked for: the session's "
                                            "grant is not held. sw_cleanup_change removes what it made."))
        _cleanup_state(hold, out)
        return out
    key = new_request_key()
    wait = min(CLEANUP_WAIT, int(job.detail.get("wait", CLEANUP_WAIT)))     # never longer than the call asked to wait
    cleanup = live._new_job(state, live_state.CLEANUP, job.gears, key, previous=job.request_key, changeId=change_id,
                            artifacts=sent, assembly=held)
    out["requestKey"] = key
    _cleanup_state(hold, dict(out, state="sent"))
    try:
        transport = live._granted(session)
        result = live._send(cleanup, lambda: transport.run_operation("cleanupChange", {"changeId": change_id,
                                                                                       "artifactRefs": sent},
                                                                     request_key=key, wait_seconds=wait))
    except Exception as exc:  # noqa: BLE001 - the failure is still reported; the cleanup's own trouble is said
        out.update(state="not asked" if cleanup.state == "refused" else "unreadable",
                   said=(f"Asking SW-Agent to clean up change {change_id} failed ({exc}); sw_cleanup_change removes "
                         "what it made."))
        _cleanup_state(hold, out)
        return out
    if result is None:
        if cleanup.state == "lost":
            said = (f"SW-Agent was asked to remove what change {change_id} made and its answer never came: gear_job "
                    f"{{action: recover, requestKey: \"{key}\"}} asks again.")
        else:
            waiting = ("waiting for the user's answer in SW-Agent's tray" if cleanup.stage == service.CONFIRMING
                       else "running")
            said = (f"SW-Agent was asked at once to remove what change {change_id} made; that cleanup is {waiting} "
                    f"(job {cleanup.job_id}): poll it with gear_job.")
        out.update(state=cleanup.state, jobId=cleanup.job_id or None, said=said)
        _cleanup_state(hold, out)
        return out
    landed = live.land(state, cleanup, result)              # land_cleanup follows the hold
    out.update(state="done" if landed.get("ok") else "failed", jobId=cleanup.job_id or None,
               said=landed["error"]["message"] if not landed.get("ok") else landed["summary"],
               removed=landed.get("removed", []), retainedByCleanup=landed.get("retained", []),
               retainedObjects=landed.get("retainedObjects", []))
    return out


def _cleanup_state(hold: Optional[Dict[str, Any]], cleanup: Mapping[str, Any]) -> None:
    """The hold's record of the cleanup asked for at once, as it stands."""
    if hold is None:
        return
    hold["cleanup"] = {"requestKey": cleanup.get("requestKey"), "jobId": cleanup.get("jobId"),
                       "state": cleanup.get("state")}


def land_cleanup(state: LiveState, job: LiveJob, result: Any) -> Dict[str, Any]:
    common = {"jobId": job.job_id or None, "changeId": job.detail.get("changeId"), "requestKey": job.request_key}
    hold = job.detail["assembly"].hold
    if hold is not None and (hold.get("cleanup") or {}).get("requestKey") != job.request_key:
        hold = None                                         # another change's cleanup: this hold is not its
    held_said = (" The assembly stays held until gear_assembly {action: reconcile} observes it: cleanup removes what "
                 "the change created and moves nothing back.") if hold is not None else ""
    if not result.job_id:
        code, message = _error(result)
        _cleanup_state(hold, {"requestKey": job.request_key, "jobId": None, "state": "not asked"})
        return tools.failed(code, f"SW-Agent did not take the cleanup of change {job.detail.get('changeId')}: "
                                  f"{message}{held_said}", **common)
    outcome = _outcome(result)
    removed = [dict(a) for a in outcome.get("artifacts") or () if isinstance(a, Mapping)
               and a.get("disposition") == "removed"]
    retained = [dict(a) for a in outcome.get("retainedArtifacts") or () if isinstance(a, Mapping)]
    retained_objects = outcome.get("retained") or []
    expected = set(job.detail["artifacts"])
    removed_refs = {a.get("artifactRef") for a in removed if isinstance(a.get("artifactRef"), str)}
    if (result.succeeded and expected <= removed_refs and outcome.get("outcome") != "partial"
            and not outcome.get("retainedArtifacts") and not retained_objects):
        _cleanup_state(hold, {"requestKey": job.request_key, "jobId": job.job_id or None, "state": "done"})
        return tools.ok(f"SW-Agent removed what change {job.detail.get('changeId')} made "
                        f"({outcome.get('summary') or 'cleanup done'}). Cleanup moves nothing back.{held_said}",
                        removed=removed, retained=retained, retainedObjects=retained_objects, **common)
    code, message = _error(result) if not result.succeeded else (
        tools.FAILED, "SW-Agent did not confirm removal of every requested artifact or reported retained artifacts."
    )
    _cleanup_state(hold, {"requestKey": job.request_key, "jobId": job.job_id or None,
                          "state": "refused" if code == "not_confirmed" else "failed"})
    if code == "not_confirmed":
        message = f"The user did not approve the cleanup in SW-Agent's tray ({message})."
    return tools.failed(code, f"What change {job.detail.get('changeId')} made was not removed: {message} "
                              f"sw_cleanup_change asks again.{held_said}", removed=removed, retained=retained,
                        retainedObjects=retained_objects, **common)


# -- gear_mesh ------------------------------------------------------------------------------------------------------


@_guarded
def gear_mesh(live: Live, session: tools.Session, args: Dict[str, Any]) -> Dict[str, Any]:
    state = live.state_for(session)
    held = _assembly(state)
    a, b = args["a"], args["b"]
    _settled(state)
    expected_box = held.box
    _require_active_box(session, state, held, expected_box)
    if held.state != live_state.OPEN or held.record is None:
        raise _refuse(tools.INVALID, "The assembly is not made yet: the first gear_place makes it. Nothing was sent.")
    for gear in (a, b):
        if held.box.placement(gear) is None:
            raise _refuse(tools.INVALID, f"{gear} is not placed in the assembly; gear_place it first. Nothing was "
                                         "sent.")
    turn_test = bool(args.get("turnTest", True))
    step_deg = float(args.get("turnTestDeg", ap.TURN_TEST_DEG))
    read_entry = _qualified(live, STEP_READ)
    _qualified(live, STEP_MESH, turn_test=turn_test)            # the kind is known after the read: checked again then
    extension = _extension(live)
    transport = live._granted(session)
    wait = _wait(live, args)
    _require_active_box(session, state, held, expected_box)
    described = _describe_assembly(live, transport, state, held.record.document.document_ref, ours=True)
    read_key = new_request_key()
    read_request = asv.read_request(held.record, described, read_key, extension=extension)
    _require_active_box(session, state, held, expected_box)
    read_job = _new_job(live, state, live_state.READ, (a, b), read_key, session, wait, request=read_request,
                        qualification=read_entry.as_json())
    read_result = live._send(read_job, lambda: transport.run(read_request.job, read_request.route,
                                                             request_key=read_key, wait_seconds=wait))
    if read_result is None:
        how = ("its answer never came: gear_job {action: recover, requestKey: \"" + read_key + "\"} asks again"
               if read_job.state == "lost" else f"it is still running (job {read_job.job_id}): gear_job shows it")
        return tools.failed(NOT_MESHED, f"The read of the assembly before meshing {a} and {b} did not finish in "
                                        f"{wait} s; {how}. Nothing was meshed: call gear_mesh again once it has.",
                            readJob=read_job.as_json())
    read_out = live.land(state, read_job, read_result)
    landing = read_job.detail.get("landing")
    if not read_out.get("ok") or landing is None:
        message = read_out.get("error", {}).get("message", "") if not read_out.get("ok") else "it was not landed"
        return tools.failed(read_out.get("error", {}).get("code", tools.FAILED),
                            f"The read before meshing {a} and {b} failed, so nothing was meshed: {message}",
                            read=read_out)
    _require_active_box(session, state, held, expected_box)
    _settled(state)
    held.record = landing.record or held.record
    frames = landing.read_frames(expected_box)
    plan = ap.mesh_plan(expected_box, a, b, read_frames=frames, turn_test=turn_test, turn_test_deg=step_deg)
    if not plan.sends:
        _require_active_box(session, state, held, expected_box)
        held.box = plan.box
        session.box = plan.box.spec
        return tools.ok(plan.summary, mesh={"name": plan.mesh.name, "kind": plan.mesh.kind,
                                            "ratio": list(plan.mesh.ratio), "mated": False},
                        sent=False, assembly=held.as_json(), warnings=list(plan.warnings))
    entry = _qualified(live, STEP_MESH, mesh=plan.mesh.kind, turn_test=plan.turn_test is not None)
    key = new_request_key()
    # The read just made is the observation the edit's bindings are checked against before it is sent.
    request = asv.edit_request(plan, held.record, described, key, extension=extension, observed=landing)
    _require_active_box(session, state, held, expected_box)
    _settled(state)
    job = _new_job(live, state, live_state.MESH, (a, b), key, session, wait, request=request, plan=plan,
                   qualification=entry.as_json(), readJob=read_job.job_id, assembly=held, expectedBox=expected_box)
    return _send_job(live, state, job, lambda: transport.run(request.job, request.route, request_key=key,
                                                             wait_seconds=wait))


def land_read(state: LiveState, job: LiveJob, result: Any) -> Dict[str, Any]:
    request = job.detail["request"]
    common = {"jobId": job.job_id or None, "requestKey": job.request_key, "job": request.kind}
    landing, refusal = _landing(request, result, job, common)
    if refusal is not None:
        return refusal
    job.detail["landing"] = landing
    if not landing.ok:
        return tools.failed(landing.error_code or tools.FAILED, landing.sentence(), problems=list(landing.problems),
                            notes=_notes(landing), layer=landing.layer, **common)
    entry = job.detail.get("qualification", {})
    return tools.ok(f"Read the assembly: {len(landing.frames)} component frame(s).",
                    frames={h: _frame(f) for h, f in landing.frames.items()}, constrained=dict(landing.constrained),
                    notes=_notes(landing), bundle=_bundle(landing.result), **_revision(entry, landing.result), **common)


def land_mesh(state: LiveState, job: LiveJob, result: Any) -> Dict[str, Any]:
    request, plan = job.detail["request"], job.detail["plan"]
    held = job.detail["assembly"]
    mesh = plan.mesh
    common = {"jobId": job.job_id or None, "changeId": job.change_id or None, "requestKey": job.request_key,
              "mesh": {"name": mesh.name, "a": mesh.a, "b": mesh.b, "kind": mesh.kind, "ratio": list(mesh.ratio),
                       "sense": mesh.sense}, "job": request.kind}
    landing, refusal = _landing(request, result, job, common, state)
    if refusal is not None:
        return refusal
    if not landing.ok:
        return _failed_change(state, job, landing, f"{mesh.a} and {mesh.b} were not meshed", common)
    _release(held, job)
    box_active = _land_box(state, job, held, plan.box)
    held.record = landing.record
    held.revision = getattr(landing.result, "revision", "") or held.revision
    held.bundle = _bundle(landing.result) or held.bundle
    entry = job.detail.get("qualification", {})
    receipt = landing.receipt
    needed, placed = plan.centre
    remade = [n for n in getattr(landing.result, "turned_round", ()) if n]
    out = {"mate": mesh.name, "centreMm": {"needed": _r(needed), "placed": _r(placed)},
           "remadeWithOtherFlip": remade, "turnTest": _turn_json(landing.turn_test),
           "carried": list(receipt.carried) if receipt is not None else [],
           "unclassified": list(receipt.unclassified) if receipt is not None else [],
           "warnings": list(plan.warnings), "notes": _notes(landing), "assembly": held.as_json(),
           "bundle": _bundle(landing.result), "qualification": entry, **_revision(entry, landing.result), **common}
    tested = ("; turn test passed" if landing.turn_test is not None and landing.turn_test.ok else
              "; no turn test (turnTest: false)" if plan.turn_test is None else "")
    return tools.ok(f"SW-Agent edited the assembly: {mesh.name}, gear mate {mesh.ratio[0]} : {mesh.ratio[1]}{tested} "
                    f"(change {landing.change_id})." + ("" if box_active else _NEWER_BOX), boxActive=box_active, **out)


# -- gear_assembly reconcile ----------------------------------------------------------------------------------------


def _axis_and_origin(frame: Any) -> Tuple[Tuple[float, ...], Tuple[float, ...]]:
    r = tuple(frame.rotation)
    return (r[2], r[5], r[8]), tuple(frame.at)


def observed_differences(held: LiveAssembly, landing: Any) -> List[str]:
    """Where a clean ``assembly.read`` of the session's assembly (``landing``) differs from what the box's record
    holds, as sentences; empty when it matches. Compared: each recorded component observed exactly once under its
    Name2 from its file, and no other component; the mates by name, exactly those recorded, none suppressed or in
    error; each placed gear's origin and own axis (its turn about that axis is free). Fail closed: a reading that is
    not there is a difference."""
    record = held.record
    out: List[str] = []
    occurrences = list(landing.occurrences)
    names = [str(o.get("name", "")) for o in occurrences]
    for row in record.components:
        seen = [o for o in occurrences if o.get("name") == row.name]
        if len(seen) != 1:
            out.append(f"{row.handle} ({row.name}) is observed {len(seen)} time(s), where the record holds it once.")
        elif not same_path(str(seen[0].get("path", "")), row.path):
            out.append(f"{row.handle} ({row.name}) is observed from {ntpath.basename(str(seen[0].get('path', '')))}, "
                       f"where the record holds {ntpath.basename(row.path)}.")
    recorded = {row.name for row in record.components}
    extra = [n for n in names if n not in recorded]
    if held.external_baseline is not None:
        baseline_occurrences, baseline_mates = held.external_baseline
        external = {o["name"]: o for o in occurrences if o["name"] not in recorded}
        if len(external) != len(extra) or external != {o["name"]: o for o in baseline_occurrences}:
            out.append("The existing components differ from the adopted assembly's baseline.")
    elif extra:
        out.append(f"The assembly holds component(s) the record does not: {', '.join(extra)}.")
    result = landing.result
    if result is None:
        out.append("The read carries no mates, so they are not observed.")
    else:
        observed = [m.name for m in result.mates]
        wanted = [m.name for m in record.mates]
        twice = sorted({n for n in observed if observed.count(n) > 1})
        missing = [n for n in wanted if n not in observed]
        more = [n for n in dict.fromkeys(observed) if n not in wanted]
        if held.external_baseline is not None:
            remaining = [m for m in result.mates if m.name not in wanted]
            if Counter(remaining) != Counter(baseline_mates):
                out.append("The existing mates differ from the adopted assembly's baseline.")
            more = []
        if twice:
            out.append(f"The mate name(s) {', '.join(twice)} are observed more than once.")
        if missing:
            out.append(f"The mate(s) {', '.join(missing)} the record holds are not observed.")
        if more:
            out.append(f"The assembly holds mate(s) the record does not: {', '.join(more)}.")
        for mate in result.mates:
            if held.external_baseline is not None and mate.name not in wanted:
                continue
            if mate.suppressed:
                out.append(f"The mate {mate.name} is suppressed.")
            elif mate.code and not mate.warning:
                out.append(f"The mate {mate.name} is in error in SolidWorks (code {mate.code}).")
    for placement in held.box.placements:
        frame = landing.frames.get(placement.handle)
        if frame is None:
            out.append(f"{placement.gear}'s frame ({placement.handle}) was not read.")
            continue
        (axis, at), (want_axis, want_at) = _axis_and_origin(frame), _axis_and_origin(placement.frame)
        if any(not math.isfinite(v) or abs(v - w) > FRAME_TOLERANCE for v, w in zip(at + axis, want_at + want_axis)):
            out.append(f"{placement.gear} ({placement.handle}) is not where it was placed: origin "
                       f"{[_r(v) for v in at]} mm, axis {[_r(v) for v in axis]}, where the box holds "
                       f"{[_r(v) for v in want_at]} mm, axis {[_r(v) for v in want_axis]}.")
    return out


def _reconcile(live: Live, session: tools.Session, state: LiveState, args: Mapping[str, Any]) -> Dict[str, Any]:
    """``gear_assembly {action: reconcile}``: release the assembly's hold only on SW-Agent's own observation. First
    the held change's answer is read again when it could not be taken (it may now land, as made or as failed); then
    the cleanup asked for at once must be settled; then the assembly is described by its documentRef and read
    (``assembly.read``), and the hold is released only when :func:`observed_differences` finds nothing."""
    held = _assembly(state)
    hold = held.hold
    if hold is None:
        return tools.ok("The assembly is not held; there is nothing to reconcile.", reconciled=False,
                        assembly=held.as_json())
    wait = _wait(live, args)
    job = state.jobs.get(hold.get("requestKey") or "")
    if job is not None and job.state in ("sent", "pending", "lost"):
        how = (f"gear_job {{action: recover, requestKey: \"{job.request_key}\"}}" if job.state == "lost"
               else f"gear_job {{jobId: \"{job.job_id}\"}}")
        raise _refuse(HELD, f"The held {job.what} is not finished ({job.state}): {how} first. Nothing was sent.",
                      hold=dict(hold))
    if hold.get("unreadable") and job is not None and job.job_id:
        transport = live._granted(session)
        try:
            result = transport.settle(job.job_id, wait_seconds=wait)
        except StillPending as exc:
            job.state, job.stage = "pending", str(exc.payload.get("state") or job.stage)
            return live.unsettled(job)
        out = live.land(state, job, result)
        if held.hold is None or not held.hold.get("unreadable"):
            # Its answer could be taken now: as made (the hold is over) or as failed (a new hold, its cleanup asked).
            return dict(out, reconciled=held.hold is None, rereadJob=job.job_id)
        hold = held.hold                                        # still not taken: the observation decides
    cleanup = hold.get("cleanup") or {}
    if cleanup.get("state") in _CLEANUP_OPEN:
        raise _held_refusal(hold, held)
    if hold.get("what") == live_state.ASSEMBLY_SAVE:
        raise _refuse(HELD, f"Assembly readback cannot establish the native save result. {_hold_how(hold)}",
                      hold=dict(hold), assembly=held.as_json())
    if hold.get("what") == live_state.CHECK:
        raise _refuse(HELD, "The inspection receipt has not confirmed restoration. Assembly readback covers frames "
                            "and mates only. The assembly stays held.", hold=dict(hold), assembly=held.as_json())
    if held.record is None:
        raise _refuse(HELD, "The assembly's creation could not be read, so no documentRef here names the assembly it "
                            "may have made, and nothing can be observed. Look at change "
                            f"{hold.get('changeId') or 'not named'} with sw_change and close what it made with "
                            "sw_cleanup_change; this session's assembly cannot go on. Nothing was sent.",
                      hold=dict(hold))
    read_entry = _qualified(live, STEP_READ)
    extension = _extension(live)
    transport = live._granted(session)
    described = _describe_assembly(live, transport, state, held.record.document.document_ref, ours=True)
    key = new_request_key()
    request = asv.read_request(held.record, described, key, extension=extension)
    read_job = _new_job(live, state, live_state.READ, tuple(hold.get("gears") or ()), key, session, wait,
                        request=request, qualification=read_entry.as_json())
    result = live._send(read_job, lambda: transport.run(request.job, request.route, request_key=key,
                                                        wait_seconds=wait))
    if result is None:
        how = ("its answer never came: gear_job {action: recover, requestKey: \"" + key + "\"}"
               if read_job.state == "lost" else f"it is still running (job {read_job.job_id})")
        raise _refuse(HELD, f"The read that observes the assembly did not finish in {wait} s; {how}. The assembly "
                            "stays held: call gear_assembly {action: reconcile} again.", hold=dict(hold))
    read_out = live.land(state, read_job, result)
    landing = read_job.detail.get("landing")
    if not read_out.get("ok") or landing is None:
        message = read_out.get("error", {}).get("message", "it was not landed")
        raise _refuse(HELD, f"The read that observes the assembly failed, so the assembly stays held: {message}",
                      hold=dict(hold), read=read_out)
    differences = observed_differences(held, landing)
    if differences:
        return tools.failed(HELD, f"SW-Agent's observation of the assembly does not match what this session holds: "
                                  f"{' '.join(differences)} The assembly stays held. {_hold_how(hold)}",
                            differences=differences, hold=dict(hold), readJob=read_job.job_id or None,
                            assembly=held.as_json())
    released = dict(held.hold)
    held.hold = None
    held.record = landing.record or held.record
    if job is not None and job.state == "unreadable":
        job.state = "reconciled"
    return tools.ok(f"SW-Agent's observation of the assembly matches what this session holds "
                    f"({len(held.record.components)} component(s), {len(held.record.mates)} mate(s), "
                    f"{len(held.box.placements)} gear(s) where placed); the hold of change "
                    f"{released.get('changeId') or 'not named'} is released.", reconciled=True, released=released,
                    readJob=read_job.job_id or None, assembly=held.as_json())


# -- gear_selection -------------------------------------------------------------------------------------------------


@_guarded
def gear_selection(live: Live, session: tools.Session, args: Dict[str, Any]) -> Dict[str, Any]:
    state = live.state_for(session)
    entry = _qualified(live, STEP_SELECTION)
    held = state.assembly
    document_ref = args.get("assembly")
    if document_ref is None:
        if held is None or held.record is None or held.state != live_state.OPEN:
            raise _refuse(tools.INVALID, "Name the open assembly by its documentRef (assembly), as "
                                         "sw_describe_document gives it; this session has made none. Nothing was "
                                         "sent.")
        document_ref = held.record.document.document_ref
    ours = held is not None and held.record is not None and held.record.document.document_ref == document_ref
    if ours:
        _assembly(state)
    transport = live._granted(session)
    described = _describe_assembly(live, transport, state, document_ref, ours=ours)
    target = asv.described_document(described, document_ref).read_target
    key = lr.new_locator_request_key()
    job_data = lr.locator_read_job(document_ref, request_key=key)
    route = lr.locator_read_route(target, extension=live.capabilities.service.extension)
    wait = _wait(live, args)
    job = _new_job(live, state, live_state.SELECTION, (), key, session, wait, job=job_data, described=described,
                   qualification=entry.as_json())
    result = live._send(job, lambda: transport.run(job_data, route, request_key=key, wait_seconds=wait))
    if result is None:
        if job.state == "lost":
            return tools.failed(LOST, f"The selection read was sent and SW-Agent's answer never came; it "
                                                   f"is not sent again: gear_job {{action: recover, requestKey: "
                                                   f"\"{key}\"}}.", requestKey=key)
        return pending(f"The selection read is still running (job {job.job_id}); poll it with gear_job "
                       f"{{jobId: \"{job.job_id}\"}}.", job)
    return live.land(state, job, result)


def _next_locator_id(state: LiveState) -> str:
    n = len(state.locators) + 1
    while f"face{n}" in state.locators:
        n += 1
    return f"face{n}"


def _surface_json(surface: Any) -> Dict[str, Any]:
    """A located face or circular edge in the assembly's frame, mm, as gear_selection gives it."""
    if isinstance(surface, lc.Cylinder):
        return {"kind": lc.CYLINDER, "axisPointMm": [_r(v) for v in surface.point],
                "axisDirection": [_r(v) for v in surface.axis], "radiusMm": _r(surface.radius),
                "hole": bool(surface.concave)}
    if isinstance(surface, lr.Circle):
        out = {"kind": "circle", "centreMm": [_r(v) for v in surface.centre],
               "axisDirection": [_r(v) for v in surface.axis], "radiusMm": _r(surface.radius),
               "closed": bool(surface.closed), "extentDeg": _r(surface.extent)}
        if surface.wall is not None:
            out["hole"] = bool(surface.wall.concave)
        if surface.opens_on is not None:
            out["opensOnNormal"] = [_r(v) for v in surface.opens_on.normal]
        return out
    return {"kind": lc.PLANE, "normal": [_r(v) for v in surface.normal], "distanceMm": _r(surface.distance),
            "pointMm": [_r(v) for v in surface.point]}


def land_selection(state: LiveState, job: LiveJob, result: Any) -> Dict[str, Any]:
    common = {"jobId": job.job_id or None, "requestKey": job.request_key}
    if not result.job_id:
        code, message = _error(result)
        return tools.failed(code, f"SW-Agent did not take the selection read: {message} Nothing was read.", **common)
    if not result.succeeded:
        code, message = _error(result)
        outcome = _outcome(result)
        stopped = ""
        failure = outcome.get("extensionResult")
        if failure is not None:
            try:
                stopped, message = lr.parse_locator_failure(failure)
            except lc.LocatorError:
                pass
        return tools.failed(code, f"The selection read failed{f' at {stopped}' if stopped else ''}: {message} "
                                  "It changes nothing, so nothing is left.", **common)
    try:
        read = lr.parse_locator_read(result.job_value(), job.detail["job"], described=job.detail["described"])
    except (lc.LocatorError, TransportError, TruncatedResult, ValueError) as exc:
        return tools.failed(UNREADABLE, f"The selection read finished and its result cannot be taken: {exc}",
                            **common)
    entities: List[Dict[str, Any]] = []
    axes: List[Tuple[str, Any]] = []
    for item in read.items:
        located = item.circle if item.kind == lr.KIND_EDGE else item.surface
        if not item.usable or located is None:
            entities.append({"item": item.key, "usable": False, "status": item.status or None,
                             "why": item.refusal or "It is not a cylinder or a plane, or a circular edge, of a "
                                                    "top-level component.",
                             "component": item.occurrence.name if item.occurrence is not None else None})
            continue
        lid = _next_locator_id(state)
        locator = (lr.edge_locator_from_read(lid, item) if item.kind == lr.KIND_EDGE
                   else lr.locator_from_read(lid, item))
        state.locators[lid] = (locator, item, read.configuration)
        entity = {"item": item.key, "usable": True, "locator": lid, "component": item.occurrence.name,
                  **_surface_json(located)}
        if item.witness:
            entity["witness"] = list(item.witness)
        entities.append(entity)
        if isinstance(located, (lc.Cylinder, lr.Circle)):
            axes.append((lid, located))
    pairs = []
    for i in range(len(axes)):
        for j in range(i + 1, len(axes)):
            parallel, apart = lr.axis_pair(axes[i][1], axes[j][1])
            pairs.append({"a": axes[i][0], "b": axes[j][0], "parallel": parallel,
                          "axesApartMm": _r(apart) if apart is not None else None})
    usable = sum(1 for e in entities if e["usable"])
    summary = (f"{read.selection_count or 0} selected item(s) in {read.title}: {usable} located"
               + (f", {len(entities) - usable} not usable" if usable != len(entities) else "") + ".")
    if len(pairs) == 1 and pairs[0]["parallel"]:
        summary += f" The two axes are parallel, {pairs[0]['axesApartMm']} mm apart."
    return tools.ok(summary, document={"title": read.title, "path": paths.sw_path(read.path) if read.path else None,
                                       "configuration": read.configuration},
                    entities=entities, axisPairs=pairs,
                    **common)


# -- gear_check -----------------------------------------------------------------------------------------------------


@_guarded
def gear_check(live: Live, session: tools.Session, args: Dict[str, Any]) -> Dict[str, Any]:
    interference = ins.InterferenceRequest() if args.get("interference") else None
    turn_args = args.get("turn")
    if interference is None and turn_args is None:
        raise _refuse(tools.INVALID, "Request interference: true, a turn, or both. Nothing was sent.")
    read_entry = _qualified(live, STEP_READ)
    qualifications = [read_entry]
    if interference is not None:
        qualifications.append(_qualified(live, STEP_INTERFERENCE))
    if turn_args is not None:
        qualifications.append(_qualified(live, STEP_TURN))
    extension = _extension(live)
    state = live.state_for(session)
    _settled(state)
    held = _assembly(state)
    expected_box = held.box
    _require_active_box(session, state, held, expected_box)
    if held.state != live_state.OPEN or held.record is None:
        raise _refuse(tools.INVALID, "The first gear_place makes the assembly to check. Nothing was sent.")
    record = held.record
    document_ref = record.document.document_ref
    if args.get("assembly", document_ref) != document_ref:
        raise _refuse(tools.INVALID, "Name the recorded assembly by its documentRef to use this tool. Nothing was sent.")
    drive = turn_args["drive"] if turn_args is not None else None
    if drive is not None:
        if held.external_baseline is not None:
            raise _refuse(NOT_QUALIFIED, "gear_check turn requires a qualified assembly-owned drive plane. "
                                         "That plane is unavailable in an adopted assembly. Nothing was sent.")
        placement = expected_box.placement(drive)
        if placement is None:
            raise _refuse(tools.INVALID, f"{drive} is not placed in the assembly. Nothing was sent.")
        if placement.hold == ap.HOLD_FIXED:
            raise _refuse(tools.INVALID, f"{drive} was placed fixed. Choose a gear that can turn. Nothing was sent.")

    transport = live._granted(session)
    wait = _wait(live, args)
    described = _describe_assembly(live, transport, state, document_ref, ours=True)
    key = new_request_key()
    bindings = ap.turn_bindings(expected_box, drive) if drive is not None else ()
    read = asv.read_request(record, described, key, extension=extension, bind_handles=bindings)
    _require_active_box(session, state, held, expected_box)
    label = (drive,) if drive is not None else ("the assembly",)
    read_job = _new_job(live, state, live_state.READ, label, key, session, wait, request=read,
                        qualification=read_entry.as_json())
    answer = live._send(read_job, lambda: transport.run(read.job, read.route, request_key=key, wait_seconds=wait))
    if answer is None:
        read_out = live.unsettled(read_job)
        return tools.failed(tools.FAILED, f"The read before the inspection is unfinished. {read_out['summary']} "
                                          "Call gear_check again after the read settles.", read=read_out)
    read_out = live.land(state, read_job, answer)
    observed = read_job.detail.get("landing")
    if not read_out["ok"] or observed is None:
        return tools.failed(read_out.get("error", {}).get("code", tools.FAILED),
                            f"The read before the inspection failed. {read_out['summary']}", read=read_out)

    turn = None
    if turn_args is not None:
        drive_row = record.component(placement.handle)
        if drive_row is not None and any(o["name"] == drive_row.name and o["fixed"] is True
                                         for o in observed.occurrences):
            raise _refuse(tools.INVALID, f"SolidWorks reports that {drive} is fixed. Choose a gear that can turn.")
        missing = [handle for handle in bindings if handle not in observed.frames]
        if missing:
            raise _refuse(VERIFY_FAILED, f"The inspection read returned no frame for {', '.join(missing)}.")
        placements = tuple(replace(p, frame=observed.frames[p.handle]) if p.handle in bindings else p
                           for p in expected_box.placements)
        turn = ap.turn_test_for(replace(expected_box, placements=placements), drive,
                                turn_args.get("angleDeg", ap.TURN_TEST_DEG))
    key = new_request_key()
    request = isv.build_request(record, described, key, extension=extension,
                                interference=interference, turn=turn, observed=observed)
    _require_active_box(session, state, held, expected_box)
    _settled(state)
    if held.record is not record:
        raise _refuse(tools.INVALID, "The assembly record changed during the read. Call gear_check again.")
    job = _new_job(live, state, live_state.CHECK, label, key, session, wait, request=request,
                   qualification=[entry.as_json() for entry in qualifications], readJob=read_job.job_id,
                   assembly=held, expectedBox=expected_box)
    return _send_job(live, state, job, lambda: transport.run(request.job, request.route, request_key=key,
                                                             wait_seconds=wait))


def _inspection_interference(report: ins.InterferenceVerdict) -> Dict[str, Any]:
    return {"at": report.at, "scope": report.scope, "clear": report.clear, "usable": report.usable,
            "regionCount": report.count, "unchecked": list(report.unchecked), "problems": list(report.refused),
            "notes": list(report.notes), "pairs": [
                {"components": list(pair.components), "gears": [gear or None for gear in pair.gears],
                 "regions": pair.regions, "volumeMm3": pair.volume_mm3, "kind": pair.kind}
                for pair in report.pairs]}


def _inspection_turn(report: ins.TurnVerdict, test: ap.TurnTest) -> Dict[str, Any]:
    return {"ok": report.ok, "drive": report.drive, "stepDeg": test.step_deg, "driveDeg": report.drive_deg,
            "problems": list(report.problems), "notes": list(report.notes), "gears": [
                {"gear": gear.gear, "component": gear.handle, "ratio": gear.ratio,
                 "expectedDeg": gear.expected_deg, "measuredDeg": gear.measured_deg,
                 "status": gear.status, "restored": gear.back}
                for gear in report.gears]}


def land_check(state: LiveState, job: LiveJob, result: Any) -> Dict[str, Any]:
    request = job.detail["request"]
    held = job.detail["assembly"]
    session = job.detail["session"]()
    expected_box = job.detail["expectedBox"]
    active = (session is not None and state.assembly is held and held.box is expected_box
              and session.box is expected_box.spec and held.record is request.record)
    common = {"jobId": job.job_id or None, "requestKey": job.request_key, "job": request.kind,
              "changeId": job.change_id or None, "readJob": job.detail["readJob"], "boxActive": active,
              "qualification": job.detail["qualification"]}
    if not result.job_id and result.outcome is None:
        code, message = _error(result)
        return tools.failed(code, f"SW-Agent did not accept the inspection: {message}", **common)
    landing = isv.land(request, result)
    common.update(changeId=landing.change_id or job.change_id or None, layer=landing.layer,
                  checks=landing.lines(), problems=list(landing.problems), notes=list(landing.notes),
                  selectionRestored=landing.selection_restored, equationsRestored=landing.equations_restored,
                  saveFlagSet=landing.save_flag_set,
                  dirtyComponents=(list(landing.dirty_components) if landing.dirty_components is not None else None),
                  unprotectedComponents=(list(landing.unprotected_components)
                                         if landing.unprotected_components is not None else None))
    if landing.verdict is not None:
        _release(held, job)
        verdict, change = landing.verdict, landing.no_net_change
        modified = landing.save_flag_set
        common.update(interference=[_inspection_interference(report) for report in verdict.interference],
                      turn=_inspection_turn(verdict.turn, request.inspection.turn) if verdict.turn else None,
                      selectionRestored=verdict.selection.ok, carried=list(change.carried),
                      unclassified=list(change.unclassified), saveFlagSet=modified)
        sentences = [report.summary() for report in verdict.interference]
        if verdict.turn is not None:
            sentences.append("The turn test passed." if verdict.turn.ok else "The turn test failed.")
        if modified is True:
            sentences.append("SolidWorks marked the assembly modified.")
        if not active:
            sentences.append("This result is for the assembly and design submitted with the job.")
        message = " ".join(sentences)
        if landing.ok:
            return tools.ok(message, **common)
        return tools.failed(VERIFY_FAILED, message, **common)

    code = result.error_code or (VERIFY_FAILED if landing.layer == LAYER_CLEAN else UNREADABLE)
    message = " ".join(landing.problems) or "SW-Agent did not confirm the inspection result."
    failed = landing.failed_change
    same_request = not result.request_key or result.request_key == job.request_key
    artifacts = list(dict.fromkeys(a["artifactRef"] for a in _artifacts(_outcome(result)))) if same_request else []
    ran = not same_request or bool(artifacts) or result.act_dispatched is not False
    if failed is not None:
        common.update(differenceKnown=failed.known,
                      createdComponents=[{"identity": identity, "name": name}
                                         for identity, name in failed.created_components],
                      createdMates=[{"identity": identity, "name": name} for identity, name in failed.created_mates])
    restored = (failed is not None and failed.left_nothing and not artifacts
                and landing.selection_restored is True and landing.equations_restored is True
                and landing.dirty_components == () and landing.unprotected_components == ())
    if not ran or restored:
        _release(held, job)
    else:
        unreadable = not artifacts and (not same_request or not result.complete or result.outcome is None)
        if unreadable:
            job.state = "unreadable"
        hold = _hold(state, job, message, artifacts=artifacts, unreadable=unreadable)
        if artifacts and landing.change_id:
            cleanup = _cleanup_at_once(state, job, landing.change_id, artifacts)
            common["cleanup"] = cleanup
            message += " " + cleanup["said"]
        if hold is not None:
            common["hold"] = dict(hold)
            message += f" The assembly is held. {_hold_how(hold)}"
    return tools.failed(code, message, **common)


HANDLERS: Dict[str, Callable[[Live, tools.Session, Dict[str, Any]], Dict[str, Any]]] = {
    "gear_assembly": gear_assembly,
    "gear_place": gear_place,
    "gear_mesh": gear_mesh,
    "gear_selection": gear_selection,
    "gear_attach": gear_attach,
    "gear_check": gear_check,
}
LANDERS = {live_state.ASSEMBLY_SAVE: land_assembly_save, live_state.LAYOUT: land_make, live_state.PLACE: land_place, live_state.READ: land_read,
           live_state.MESH: land_mesh, live_state.SELECTION: land_selection, live_state.CHECK: land_check,
           live_state.CLEANUP: land_cleanup, live_state.USE: land_use,
           live_state.ATTACH: land_attach, live_state.ATTACH_READ: land_attach_read}

__all__ = ["HANDLERS", "LANDERS", "LayoutGeometry", "layout_geometry", "layout_job", "layout_problems",
           "observed_differences"]
