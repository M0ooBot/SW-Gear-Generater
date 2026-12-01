r"""M0's reference build: one plain spur gear by the desktop app's own Python path, with the call log on.

    python.exe probe/csharp/reference.py --pid PID --out C:\...\folder [--sw-agent-status FILE | --sw-agent-not-running]
                                        [--close]

PLAN-MCP §2.7 (guards 1 and 4) and §5 M0. Builds the spur of M0 (module 1.5, 25 teeth, 20°, face 10, bore 10,
machined, the default recipe) exactly as the strip's Build does, through ``kind.plan`` and ``swbuild.build`` on a
``swcom.Session``, but with the plan's SaveAs left out, so the part is new, untitled and never saved. With swcom's call
log on (off by default everywhere else), it then reads the part back, sets "No. of Teeth" to 40 in it, rebuilds and
reads it again, and writes one evidence file in the schema ``compare.py`` documents. ``compare.py`` diffs it with the C#
trial's evidence. Exit 0 when the evidence is complete, 1 when it is not (the file still says what is missing), 2 when
nothing was started.

What it will and will not do (PLAN-MCP §0, the house rules; HANDOFF-WORKBOOK *Rules carried over*):

* **Only in a SolidWorks no one else is driving.** SW-Agent's worker is the other SolidWorks driver on this machine.
  Every SW-Agent bridge's status file (``status.json`` in each ``%LOCALAPPDATA%\SwAgentData*`` folder, or the one
  named by ``--sw-agent-status``; SW-Agent ``StatusFile.Build``, schema 1) is read before and, a second after the
  run (the bridge writes at most every 250 ms), after. A file whose bridge has stopped (its last state says so, or
  the process ``bridge.pid`` started at ``bridge.start`` is gone) holds nothing live. A running bridge must have
  no job running, no write change or study write change held, no confirmation
  pending, and no SolidWorks or user dialog up, before and after; its ``lastCallAt`` must not move and it must be the
  same bridge after as before. The file is written by the bridge for status bars; it is not a lock, and SW-Agent
  offers no route that holds its queue for another driver. With no status file the run is refused unless
  ``--sw-agent-not-running`` says no bridge is running; with a file, the file is judged whatever is said. Starting no
  other heavy SolidWorks job at the same time is the operator's to keep (one heavy job at a time).
* **Attaches, never launches.** It joins the SolidWorks with the PID given, through the Running Object Table
  (``swcom.find_candidates``), and refuses any other or an unsupported version. The call log is started after
  attaching, so the attach's own reads (``RevisionNumber``, ``ActiveDoc``) are not a document's calls and are not in it.
* **Only in an empty SolidWorks.** The session at ``--pid`` must have no document open, read once after attaching and
  again just before the build; otherwise nothing is made (exit 2). This is an isolated reference on a disposable
  SolidWorks, not the desktop app's behaviour among the user's documents.
* **Makes one new part and touches nothing else.** The only document it makes is the build's new part (``NewDocument``
  from SolidWorks' default part template; a template other than the default is refused, PLAN-MCP §8 decision 13); it
  never opens, saves, renames or edits another document, and never saves its own. Before reading or editing, it checks
  that the build document is the one it made (its title is the build's and was not open before, its path is empty).
  The open documents and their save flags are read before and after (titles kept in memory only) and every change is
  named by placeholder. ``--close`` closes the new part afterwards, by its exact title, only if it is still untitled
  (``CloseDoc`` closes without asking); without it the part is left open and unsaved.
* **The build's own application-preference change is the desktop path's.** ``Session.begin_build`` turns
  ``swInputDimValOnCreate`` off for the build and ``end_build`` puts it back, as every desktop build does; the evidence
  records it before and after.
* **Keeps the user's paths private.** The evidence holds no user document's title or path; every path in the call log
  (the default template's, any in an error) is redacted as ``compare.redact`` does, at write time.
* **Never writes over a file.** The evidence goes to a new file in ``--out``, named by time, process and a random
  part, so two runs in one second do not collide. A run that stops anywhere after the build started still writes
  what it has, marked incomplete, with any part it made and could not identify counted as left open.

Not done here, on purpose: the C# trial, the job serialiser and the dimension-dialog probe (other phases' and other
agents' work), and any call through SW-Agent. The edit of "No. of Teeth" is made by the API (``Session.
set_global_variable``, an indexed put of ``Equation(i)``), not by hand: the evidence says so (``teethEdit.method``).
"""

from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import glob
import os
import re
import sys
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))

from gear_generator import __version__, findings, swbuild, swcom  # noqa: E402
from gear_generator.gears import base, kind_for  # noqa: E402
from gear_generator.gears.equations import split_equation  # noqa: E402
from gear_generator.spec import KIND_SPUR, PROCESS_MACHINED, GearSpec  # noqa: E402


def _load_compare() -> Any:
    spec = importlib.util.spec_from_file_location("m0_compare", os.path.join(HERE, "compare.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("m0_compare", module)
    spec.loader.exec_module(module)
    return module


compare = sys.modules.get("m0_compare") or _load_compare()

EXIT_COMPLETE, EXIT_INCOMPLETE, EXIT_NOT_STARTED = 0, 1, 2
BUILD_WAIT = 900.0                     # seconds the run waits for the worker's one job
STATUS_SCHEMA = 1                      # SW-Agent's status.json schema this reads
# What the status file must hold as nothing for the bridge to be idle (StatusFile.Build): a job on the worker, a write
# change or study write change held, a confirmation pending, a write in progress.
STATUS_BUSY_KEYS = ("running", "writeChange", "studyWriteChange", "pendingConfirmation", "currentWrite")
# How long after the run the status files are read again: past StatusFile.MinInterval (250 ms) and a reader-blocked
# retry (RetryInterval, 100 ms), so a call taken in the run's last moments is in the file read.
SETTLE_SECONDS = 1.0
# How far a running process's creation time may be from the bridge.start its status file gives and still be that
# bridge (the bridge writes Process.StartTime, the same creation time, so only rounding separates them).
START_TOLERANCE = 2.0


# -- the spec and the plan ------------------------------------------------------------------------------------------


def reference_spec() -> GearSpec:
    """M0's spur (PLAN-MCP §5 M0: "a spur m 1.5 z 25 (bore 10)"), every field written out, machined."""
    return GearSpec(kind=KIND_SPUR, recipe="", module="1.5", teeth=compare.TEETH_FROM, pressure_angle="20",
                    face_width="10", bore="10", profile_shift="0", process=PROCESS_MACHINED)


def reference_plan(spec: GearSpec) -> base.BuildPlan:
    """The strip's plan for ``spec`` with no template and no path, and its SaveAs left out (PLAN-MCP §2.3: a SaveAs
    is never sent; ``swbuild.build`` then saves nothing). Refused unless it is sound and makes a new part."""
    kind = kind_for(spec)
    derived = kind.derive(spec)
    plan = kind.plan(spec, derived, kind.recipe_for(spec), "", "")
    ops = tuple(op for op in plan.ops if not isinstance(op, base.SaveAs))
    kept = base.BuildPlan(kind=plan.kind, recipe=plan.recipe, ops=ops, path="", notes=plan.notes)
    first = kept.ops[0] if kept.ops else None
    if not isinstance(first, base.NewPart) or first.template:
        raise ValueError("The reference plan must start by making a new part from the default template.")
    if any(isinstance(op, (base.SaveAs, base.NewAssembly)) for op in kept.ops):
        raise ValueError("The reference plan must neither save nor make an assembly.")
    problems = kept.check()
    if problems:
        raise ValueError("The reference plan is not sound: " + " ".join(problems))
    return kept


def sketch_names(plan: base.BuildPlan) -> List[str]:
    return [op.name for op in plan.ops if isinstance(op, base.CloseSketch)]


# -- SW-Agent: no other driver on this SolidWorks ------------------------------------------------------------------


def _dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def status_paths(named: Optional[str], environ: Optional[Dict[str, str]] = None) -> List[str]:
    """The status files to judge: the one named, or every SW-Agent data root's (``%LOCALAPPDATA%\\SwAgentData`` and
    any ``SwAgentData-*`` a bridge was started with), in name order."""
    if named:
        return [named]
    local = (environ if environ is not None else os.environ).get("LOCALAPPDATA")
    if not local:
        return []
    return sorted(glob.glob(os.path.join(glob.escape(local), "SwAgentData*", "status.json")))


def default_status_path(environ: Optional[Dict[str, str]] = None) -> Optional[str]:
    local = (environ if environ is not None else os.environ).get("LOCALAPPDATA")
    return os.path.join(local, "SwAgentData", "status.json") if local else None


def read_status(path: Optional[str]) -> Optional[Dict[str, Any]]:
    """SW-Agent's status file, read-only; None when there is none (or no path)."""
    if not path or not os.path.isfile(path):
        return None
    with open(path, "rb") as handle:
        data = json.loads(handle.read().decode("utf-8-sig"))
    return data if isinstance(data, dict) else {"schema": None}


def read_statuses(paths: Sequence[str]) -> Dict[str, Optional[Dict[str, Any]]]:
    """Each status file by its path; one that cannot be read or parsed is ``{"schema": None}``, judged unreadable."""
    out: Dict[str, Optional[Dict[str, Any]]] = {}
    for path in paths:
        try:
            out[path] = read_status(path)
        except (OSError, ValueError):
            out[path] = {"schema": None}
    return out


def _utc(text: Any) -> Optional[datetime.datetime]:
    """An ISO 8601 time as SW-Agent writes it (``O``: seven fractional digits), as an aware UTC datetime; None when it
    is not one."""
    if not isinstance(text, str):
        return None
    match = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:\d\d)?", text.strip())
    if not match:
        return None
    zone = match.group(3) or "+00:00"
    try:
        when = datetime.datetime.fromisoformat(match.group(1) + ("+00:00" if zone == "Z" else zone))
    except ValueError:
        return None
    fraction = (match.group(2) or "")[:6].ljust(6, "0")
    return (when + datetime.timedelta(microseconds=int(fraction))).astimezone(datetime.timezone.utc)


def process_alive(pid: int, start: Any) -> Optional[bool]:
    """Whether process ``pid`` is running and was started at ``start`` (within :data:`START_TOLERANCE`): False when
    there is no such process, it has exited, or the PID now belongs to a process started at another time; None when
    it cannot be told (not Windows, or the process will not say)."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(0x1000, False, pid)              # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False if ctypes.get_last_error() == 87 else None    # ERROR_INVALID_PARAMETER: no such process
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return None
        if code.value != 259:                                      # STILL_ACTIVE
            return False
        given = _utc(start)
        times = [wintypes.FILETIME() for _ in range(4)]
        if given is None or not kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return True                                            # running; whether it is that bridge, unknown
        ticks = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        made = datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(
            microseconds=ticks // 10)
        return abs((made - given).total_seconds()) <= START_TOLERANCE
    finally:
        kernel32.CloseHandle(handle)


def bridge_running(status: Dict[str, Any], alive: Callable[[int, Any], Optional[bool]] = process_alive) -> bool:
    """Whether the bridge that wrote ``status`` may still be running. Not when its last state says it stopped, nor when
    its process (``bridge.pid``, started at ``bridge.start``) is gone; otherwise, and whenever that cannot be told, it
    is taken as running."""
    if _dict(status.get("solidWorks")).get("state") == "stopped":
        return False
    pid = _dict(status.get("bridge")).get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool):
        return True
    return alive(pid, _dict(status.get("bridge")).get("start")) is not False


def idle_reasons(status: Optional[Dict[str, Any]], attested_not_running: bool, pid: Optional[int] = None,
                 alive: Callable[[int, Any], Optional[bool]] = process_alive) -> List[str]:
    """Report activity that would compete with the desktop reference build (PLAN-MCP §0)."""
    if status is None:
        return [] if attested_not_running else [
            "No SW-Agent status file was found; say --sw-agent-not-running if no bridge is running, or name the "
            "file with --sw-agent-status."]
    if status.get("schema") != STATUS_SCHEMA:
        return [f"SW-Agent's status file is not schema {STATUS_SCHEMA}, so whether it is idle cannot be read."]
    if not bridge_running(status, alive):
        return []
    why = [f"SW-Agent's status shows {key} set." for key in STATUS_BUSY_KEYS if status.get(key) is not None]
    solidworks = _dict(status.get("solidWorks"))
    if solidworks.get("dialog") is not None:
        why.append("SW-Agent's status shows a SolidWorks dialog up.")
    if solidworks.get("userDialog") is not None:
        why.append("SW-Agent's status shows a dialog up for the user.")
    if solidworks.get("notResponding"):
        why.append("SW-Agent's status shows SolidWorks not responding.")
    return why


def _bridge_identity(status: Optional[Dict[str, Any]]) -> Any:
    bridge = _dict((status or {}).get("bridge"))
    return bridge.get("pid"), bridge.get("start")


def sw_agent_record(before: Any, after: Any, attested_not_running: bool, pid: Optional[int] = None,
                    alive: Callable[[int, Any], Optional[bool]] = process_alive) -> Dict[str, Any]:
    """The evidence's ``swAgent`` part: every bridge left this SolidWorks alone before and after, and none took a call
    in between (``lastCallAt`` still, the same bridge). ``before`` and ``after`` are each one status (None for no
    file), or status files by path (:func:`read_statuses`); a sentence about one of several names its folder only."""
    by_path = isinstance(before, dict) and "schema" not in before    # a status always holds "schema"
    if not by_path:
        before, after = {"": before}, {"": after}
    paths = [p for p in sorted(set(before) | set(after)) if before.get(p) is not None or after.get(p) is not None]
    if not paths:                                                     # no status file at all, before or after
        why = idle_reasons(None, attested_not_running, pid, alive)
        return {"checked": "attested-not-running", "files": 0, "settleSeconds": SETTLE_SECONDS,
                "idleBefore": not why, "idleAfter": not why, "quietThroughout": True, "why": why + why}
    why_before: List[str] = []
    why_after: List[str] = []
    quiet = True
    for path in paths:
        name = os.path.basename(os.path.dirname(path.replace("\\", "/"))) if path else ""
        said = (lambda s, n=name: f"{n}: {s}") if name and len(paths) > 1 else (lambda s: s)
        b, a = before.get(path), after.get(path)
        # A file that is missing on one side is judged by its sentence below, not as "no status file at all".
        why_before += [said(s) for s in idle_reasons(b, True, pid, alive)] if b is not None else []
        why_after += [said(s) for s in idle_reasons(a, True, pid, alive)] if a is not None else []
        if b is None or a is None:
            why_after.append(said("SW-Agent's status file appeared or went away during the run."))
            quiet = False
        else:
            if _bridge_identity(b) != _bridge_identity(a):
                why_after.append(said("SW-Agent's status file was written by another bridge after the run than "
                                      "before it."))
                quiet = False
            elif b.get("lastCallAt") != a.get("lastCallAt"):
                why_after.append(said("SW-Agent took a call during the run (its lastCallAt moved)."))
                quiet = False
    return {"checked": "status-file", "files": len(paths),
            "settleSeconds": SETTLE_SECONDS, "idleBefore": not why_before, "idleAfter": not why_after,
            "quietThroughout": quiet, "why": why_before + why_after}


# -- the documents open in that SolidWorks -------------------------------------------------------------------------


Snapshot = List[Tuple[str, str, Optional[bool]]]          # (title, path, save flag): kept in memory, never written


def snapshot_host(session: Any) -> Snapshot:
    """Every open document's title, path and save flag (``GetSaveFlag``; None when it will not say)."""
    out: Snapshot = []
    for doc in session._walk_documents():  # noqa: SLF001 - the documents as COM objects, for their save flags
        try:
            flag: Optional[bool] = bool(swcom._read(doc, "GetSaveFlag"))  # noqa: SLF001
        except Exception:  # noqa: BLE001 - a document that will not say is compared as such
            flag = None
        out.append((str(swcom.call(doc, "GetTitle")), str(swcom.call(doc, "GetPathName") or ""), flag))
    return out


def judge_host(before: Snapshot, after: Snapshot, ours: str, closed_ours: bool) -> Dict[str, Any]:
    """The evidence's ``host`` part: counts, each change to a document open before (by placeholder only; a save flag
    that cannot be read before or after counts as a change, since no change cannot be shown), and every document
    opened during the run but the build's own part (``ours``; "" when the run identified none)."""
    changes: List[str] = []
    later = {(t, p): f for t, p, f in after}
    for n, (title, path, flag) in enumerate(before, start=1):
        if (title, path) not in later:
            changes.append(f"<user document {n}> is no longer open")
        elif flag is None or later[(title, path)] is None:
            changes.append(f"<user document {n}>'s save flag could not be read (before: {flag}, after: "
                           f"{later[(title, path)]}), so it cannot be shown unchanged")
        elif later[(title, path)] != flag:
            changes.append(f"<user document {n}>'s save flag went from {flag} to {later[(title, path)]}")
    known = {(t, p) for t, p, _ in before}
    new = [(t, p) for t, p, _ in after if (t, p) not in known]
    expected_new = [] if closed_ours or not ours else [(ours, "")]
    if sorted(new) != sorted(expected_new):
        changes.append(f"{len(new)} document(s) opened during the run where {len(expected_new)} was expected")
    return {"openDocumentsBefore": len(before), "openDocumentsAfter": len(after), "othersUnchanged": not changes,
            "changes": changes}


def left_open(before: Snapshot, after: Snapshot, ours: str) -> List[str]:
    """The untitled documents open after the run that were not open before and are not the build's identified part
    (``ours``): a part the run made and could not identify (a build that raised after NewDocument), left unsaved. Named
    by SolidWorks' own title for an untitled document; a document with a path is never named."""
    known = {(t, p) for t, p, _ in before}
    return sorted(t for t, p, _ in after if p == "" and (t, p) not in known and t != ours)


def dimension_dialog_toggle(session: Any) -> bool:
    return bool(swcom.call(session._app, "GetUserPreferenceToggle", findings.INPUT_DIM_VAL_ON_CREATE))  # noqa: SLF001


def not_empty(open_documents: int, pid: Any) -> str:
    return (f"SolidWorks (PID {pid}) has {open_documents} document(s) open; the reference build runs only in a "
            "SolidWorks with none open (a disposable session of its own), so nothing was made.")


# -- the run ------------------------------------------------------------------------------------------------------


def watch_untraced(session: Any, log: swcom.CallLog) -> None:
    """Wrap, on this session only, every member that reaches COM outside the call log (swcom.CALL_LOG_UNTRACED): one
    reached marks the log incomplete, by name. Each still does exactly what it did. None is on a part build's path."""
    for name in swcom.CALL_LOG_UNTRACED:
        original = getattr(session, name, None)
        if original is None:
            continue

        def flagged(*args: Any, _original: Callable[..., Any] = original, _name: str = name, **kwargs: Any) -> Any:
            if _name not in log.untraced_reached:
                log.untraced_reached.append(_name)
            return _original(*args, **kwargs)
        setattr(session, name, flagged)


def read_part(session: Any, sketches: Sequence[str]) -> Dict[str, Any]:
    """What the comparison holds the two builds to, read from the build document."""
    states = session.feature_states()
    return {
        "equations": [{"text": str(text), "value": float(value)} for text, value in session.equations()],
        "features": [{"name": s.name, "type": s.type_name} for s in states],
        "featureErrors": [{"name": s.name, "code": int(s.code)} for s in states if s.code != 0],
        "sketches": [{"name": name, "status": int(session.sketch_status(name))} for name in sketches],
        "bodies": int(session.solid_body_count()),
        "volumeMm3": float(session.volume_mm3()),
    }


def teeth_value(equations: Sequence[Dict[str, Any]]) -> Optional[float]:
    for row in equations:
        try:
            name, _ = split_equation(row["text"])
        except ValueError:
            continue
        if name == compare.TEETH_GLOBAL:
            return float(row["value"])
    return None


def _said(exc: BaseException) -> str:
    return compare.redact(swcom._as_sentence(exc))  # noqa: SLF001


def run_reference(session: Any, plan: base.BuildPlan, log: swcom.CallLog, close: bool = False,
                  clock: Callable[[], float] = time.perf_counter) -> Dict[str, Any]:
    """The worker's one job: the build, the reads, the edit, with the host read before and after. Returns the parts
    of the evidence the job knows, and ``problems`` for every step that did not happen or did not pass.

    Refused, with ``refused`` and nothing made, unless the session has no document open. Once the build has started,
    nothing it or a later step raises ends the job: what was found so far is kept, the host is read after whatever
    happened, and a part the run made but could not identify is named in ``host`` as left open."""
    problems: List[str] = []
    out: Dict[str, Any] = {"problems": problems}
    with log.paused():
        before = snapshot_host(session)
    if before:
        out["refused"] = not_empty(len(before), getattr(session, "pid", "?"))
        return out
    with log.paused():
        try:
            out["preferenceBefore"] = dimension_dialog_toggle(session)
        except Exception as exc:  # noqa: BLE001 - the evidence says it is missing
            problems.append(f"The dimension dialog preference could not be read before the build: {_said(exc)}")
    watch_untraced(session, log)

    result: Any = None
    log.phase = "build"
    started = clock()
    try:
        result = swbuild.build(session, plan)
    except Exception as exc:  # noqa: BLE001 - a raise is kept as a problem; the host is still read after
        problems.append(f"The build raised before it handed back a result: {_said(exc)}")
    finally:
        out["buildSeconds"] = clock() - started
        log.phase = ""
    out["result"] = result

    title, path = "", None
    if result is not None and result.document:
        with log.paused():
            try:
                title, path = session.document_title(), session.document_path()
            except Exception as exc:  # noqa: BLE001
                problems.append(f"The build document's title or path could not be read: {_said(exc)}")
    ours = bool(result is not None and result.document) and title == result.document and path == "" \
        and all(t != title for t, _, _ in before)
    out["title"] = title if ours else ""
    if not ours:
        problems.append("The build document is not a new, untitled part this run made, so nothing was read or "
                        "edited in it.")
    if result is not None and not (result.ok and result.rebuilt):
        problems.append("The build did not run clean to the end: " + "; ".join(f"{w}: {s}" for w, s in
                                                                                 result.failures))
    if ours:
        try:
            log.phase = "readback"
            started = clock()
            out["read"] = read_part(session, sketch_names(plan))
            out["readbackSeconds"] = clock() - started
            if result.ok and result.rebuilt:
                log.phase = "edit"
                started = clock()
                session.set_global_variable(compare.TEETH_GLOBAL, compare.TEETH_TO)
                rebuilt = bool(session.rebuild())
                after_edit = read_part(session, sketch_names(plan))
                out["editSeconds"] = clock() - started
                out["edit"] = {"global": compare.TEETH_GLOBAL, "from": compare.TEETH_FROM, "to": compare.TEETH_TO,
                               "method": "api: Session.set_global_variable (put Equation(i)), then Session.rebuild",
                               "valueRead": teeth_value(after_edit["equations"]), "rebuilt": rebuilt, **after_edit}
        except Exception as exc:  # noqa: BLE001 - what was read so far is kept; the evidence says where it stopped
            problems.append(f"The {log.phase or 'read'} step stopped: {_said(exc)}")
        finally:
            log.phase = ""

    closed = False
    after: Optional[Snapshot] = None
    with log.paused():
        if close and ours:
            try:
                if session.document_title() == title and session.document_path() == "":
                    session.close_document(title)
                    closed = True
                else:
                    problems.append("The build document was no longer the untitled part this run made, so it was "
                                    "not closed.")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"Closing the new part stopped: {_said(exc)}")
        try:
            out["preferenceAfter"] = dimension_dialog_toggle(session)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"The dimension dialog preference could not be read after the run: {_said(exc)}")
        try:
            after = snapshot_host(session)
        except Exception as exc:  # noqa: BLE001 - without it, nothing can be said of what was left open
            problems.append(f"The open documents could not be read after the run: {_said(exc)}")
    out["closed"] = closed
    if after is not None:
        out["host"] = judge_host(before, after, title if ours else "", closed)
        out["leftOpen"] = left = left_open(before, after, title if ours else "")
        if left:
            problems.append(f"The run left {len(left)} new untitled document(s) open that it did not identify as its "
                            f"build document ({', '.join(left)}); each is unsaved and was not closed.")
    return out


def _git_head() -> Optional[str]:
    """The checkout's commit, read from .git as files (no git process); None when it cannot be read."""
    try:
        with open(os.path.join(REPO, ".git", "HEAD"), encoding="utf-8") as handle:
            head = handle.read().strip()
        if not head.startswith("ref: "):
            return head or None
        ref = head[5:]
        loose = os.path.join(REPO, ".git", *ref.split("/"))
        if os.path.isfile(loose):
            with open(loose, encoding="utf-8") as handle:
                return handle.read().strip() or None
        with open(os.path.join(REPO, ".git", "packed-refs"), encoding="utf-8") as handle:
            for line in handle:
                if line.strip().endswith(" " + ref):
                    return line.split()[0]
    except OSError:
        return None
    return None


def evidence(spec: GearSpec, plan: base.BuildPlan, revision: str, job: Dict[str, Any], log: swcom.CallLog,
             agent: Dict[str, Any], extra_problems: Sequence[str] = ()) -> Dict[str, Any]:
    """The evidence file's content (compare.py's schema), with ``complete`` and ``problems`` from what is missing."""
    problems = list(extra_problems) + list(job.get("problems", []))
    result = job.get("result")
    read = job.get("read") or {}
    phases: Dict[str, List[Dict[str, Any]]] = {"build": [], "readback": [], "edit": []}
    for entry in log.entries:
        phases.setdefault(entry.get("phase") or "outside", []).append(entry)
    data: Dict[str, Any] = {
        "schema": compare.EVIDENCE_SCHEMA, "schemaVersion": compare.SCHEMA_VERSION, "side": compare.PYTHON,
        "complete": False, "problems": problems,
        "createdAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "tool": {"name": "probe/csharp/reference.py", "gearGenerator": __version__, "commit": _git_head()},
        "solidworks": {"revision": revision},
        "spec": spec.to_dict(),
        "plan": {"kind": plan.kind, "recipe": plan.recipe, "opCount": len(plan.ops),
                 "sha256": compare.plan_digest(plan.ops)},
        "document": {"title": job.get("title", ""), "path": "", "saved": False, "closedAfter": job.get("closed", False)},
        "build": None if result is None else {
            "ok": result.ok, "rebuilt": result.rebuilt, "trig": result.trig, "stoppedAt": result.stopped_at,
            "failures": [[w, s] for w, s in result.failures], "checks": list(result.checks),
            "features": list(result.features), "dimensions": dict(result.dimensions), "doneCount": len(result.done)},
        **{key: read.get(key) for key in ("equations", "features", "featureErrors", "sketches", "bodies", "volumeMm3")},
        "teethEdit": job.get("edit"),
        "callLog": {"format": swcom.CALL_LOG_FORMAT, "complete": log.complete, "problems": list(log.problems),
                    "untracedReached": list(log.untraced_reached), "phases": phases},
        "timings": {"buildSeconds": job.get("buildSeconds"), "readbackSeconds": job.get("readbackSeconds"),
                    "editSeconds": job.get("editSeconds")},
        "preference": {"inputDimValOnCreate": {"before": job.get("preferenceBefore"),
                                               "after": job.get("preferenceAfter")}},
        "host": job.get("host"),
        "leftOpen": job.get("leftOpen"),
        "swAgent": agent,
    }
    if phases.get("outside"):
        problems.append(f"{len(phases['outside'])} call(s) were logged outside the build, readback and edit")
    if result is not None and result.saved:
        problems.append("The build saved its part, which the reference build never does.")
    data["document"]["saved"] = bool(result is not None and result.saved)
    # The schema's own judgement of what is missing, partial or wrong (on the redacted form, as it will be written).
    data["complete"] = True
    found = [p for p in compare.evidence_problems(compare.redact(dict(data, problems=[])), compare.PYTHON)]
    for p in found:
        if p not in problems:
            problems.append(p)
    data["complete"] = not problems
    return data


def write_evidence(folder: str, data: Dict[str, Any], revision: str) -> str:
    """Write the evidence to a new file in ``folder``, named by time, this process and a random part (two runs in one
    second, or one run's two writes, never meet), and never over another file."""
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    revision = re.sub(r"[^0-9A-Za-z.]+", "_", str(revision)) or "unknown"
    path = os.path.join(folder, f"m0-reference-{stamp}-p{os.getpid()}-{uuid.uuid4().hex[:8]}-sw{revision}.json")
    compare.write_new(path, data)
    return path


def _connect_to(pid: int) -> Callable[[], swcom.Session]:
    def connect() -> swcom.Session:
        found = [c for c in swcom.find_candidates() if c.pid == pid]
        if not found:
            raise swcom.NotRunning(f"No SolidWorks session with PID {pid} is reachable; nothing is launched.")
        chosen = found[0]
        if not chosen.revision or chosen.revision[0] < swcom.MINIMUM_MAJOR:
            raise swcom.SolidWorksError(f"SolidWorks {swcom.version_label(chosen.revision)} is older than this app "
                                        "supports.")
        return swcom.Session(chosen.app, chosen.revision, chosen.pid)
    return connect


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="M0's Python reference build, with the call log on.")
    parser.add_argument("--pid", type=int, required=True, help="the SolidWorks session to attach to")
    parser.add_argument("--out", required=True, help="the folder the evidence file is written to (a new file)")
    who = parser.add_mutually_exclusive_group()
    who.add_argument("--sw-agent-status", help="SW-Agent's status.json (default: under %%LOCALAPPDATA%%)")
    who.add_argument("--sw-agent-not-running", action="store_true",
                     help="the SW-Agent bridge is not running (only taken when there is no status file)")
    parser.add_argument("--close", action="store_true", help="close the new part afterwards (it is never saved)")
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return EXIT_NOT_STARTED
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    if not swcom.is_available():
        print(f"pywin32 is not usable here ({swcom.unavailable_reason()}); run this with the Windows Python.")
        return EXIT_NOT_STARTED
    if args.sw_agent_status and not os.path.isfile(args.sw_agent_status):
        print("The SW-Agent status file named is not there; nothing was started.")
        return EXIT_NOT_STARTED
    paths = status_paths(args.sw_agent_status)
    statuses_before = read_statuses(paths)
    # Judged as the evidence will judge it, with "after" the same as "before": only the idle-before half counts here.
    why = sw_agent_record(statuses_before, statuses_before, args.sw_agent_not_running, args.pid)["why"]
    if why:
        print("Not started: " + " ".join(dict.fromkeys(why)))
        return EXIT_NOT_STARTED
    spec = reference_spec()
    plan = reference_plan(spec)

    def attach(s: Any) -> Tuple[str, str, int]:
        # Attaching (find_candidates' RevisionNumber and ActiveDoc) and this read of the open documents are made
        # before the call log is started: they are not the build's calls.
        return ".".join(map(str, s.revision)), s.label, len(snapshot_host(s))

    worker = swcom.Worker(_connect_to(args.pid))
    log: Optional[swcom.CallLog] = None
    job: Dict[str, Any] = {"problems": []}
    extra: List[str] = []
    revision = "unknown"
    try:
        try:
            value, error = worker.submit(attach).wait(timeout=120)
        except Exception:  # noqa: BLE001 - queue.Empty: SolidWorks did not answer the attach
            print("Not started: SolidWorks did not answer within 120 s (a dialog may be open in it).")
            return EXIT_NOT_STARTED
        if error is not None:
            print(f"Not started: {compare.redact(str(error))}")
            return EXIT_NOT_STARTED
        revision, label, open_documents = value
        if open_documents:
            print("Not started: " + not_empty(open_documents, args.pid))
            return EXIT_NOT_STARTED
        print(f"attached to {label} (revision {revision}), PID {args.pid}, no document open; building M0's spur "
              "with the call log on")
        log = swcom.start_call_log()
        run_log = log
        try:
            value, error = worker.submit(lambda s: run_reference(s, plan, run_log, close=args.close)).wait(
                timeout=BUILD_WAIT)
        except Exception:  # noqa: BLE001 - queue.Empty: the job is still running in SolidWorks
            value, error = None, None
            extra.append(f"The job did not finish within {BUILD_WAIT:.0f} s and may still be running in SolidWorks.")
        if error is not None:
            extra.append(f"The job stopped on {type(error).__name__}: {compare.redact(str(error))}")
        if isinstance(value, dict):
            job = value
        if job.get("refused"):
            print("Not started: " + job["refused"])
            return EXIT_NOT_STARTED
    finally:
        if log is not None:
            swcom.stop_call_log()
        worker.shutdown()
    time.sleep(SETTLE_SECONDS)             # past the bridge's status write interval, so a late call is in the file
    statuses_after = read_statuses(sorted(set(paths) | set(status_paths(args.sw_agent_status))))
    agent = sw_agent_record(statuses_before, statuses_after, args.sw_agent_not_running, args.pid)
    if agent["why"]:
        extra.extend(agent["why"])
    data = evidence(spec, plan, revision, job, log, agent, extra)
    path = write_evidence(args.out, data, revision)
    print(f"evidence written: {path}")
    print(f"complete: {data['complete']}; {len(data['callLog']['phases']['build'])} calls in the build")
    for problem in data["problems"]:
        print(f"  missing or failed: {compare.redact(problem)}")
    return EXIT_COMPLETE if data["complete"] else EXIT_INCOMPLETE


if __name__ == "__main__":
    sys.exit(main())
