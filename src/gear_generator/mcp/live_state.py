"""What the live gear tools know between calls: each gear they built and each job they sent (PLAN-MCP §1, *What a row
is known by*; §2.5).

A built gear is known by what SW-Agent identifies it by, never by its title alone: the ``documentRef`` SW-Agent's
report gave the new document, the ``changeId`` of the change that made it and the ``artifactRef`` SW-Agent retained it
under (what ``sw_cleanup_change`` is asked for). The title is kept for people. A reference SW-Agent no longer finds
marks the gear ``gone``; nothing is guessed from a title.

A job is known by SW-Agent's job id (``j_…``) and the request key it was sent under, with what it was for (a make, a
save, a discard) and which gears. A job whose answer was lost is kept by its request key only, so it can be recovered
by that key and is never sent again.

Held in memory for one server process. Nothing here holds a grant, an owner token or a user's personal data, and
nothing here talks to SolidWorks or SW-Agent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

# A gear's states.
BUILDING = "building"       # part.build sent, not finished
BUILT = "built"             # part.build ran clean: an untitled, unsaved part is open
FAILED = "failed"           # part.build failed; SW-Agent may have retained the document it made
SAVING = "saving"           # a first save sent, not finished (often waiting on the user's tray answer)
SAVED = "saved"             # the first save verified: the part has a path
DISCARDING = "discarding"   # a cleanup sent, not finished
DISCARDED = "discarded"     # SW-Agent closed the document
GONE = "gone"               # SW-Agent no longer finds the document by its reference
LOST = "lost"               # the make's answer never came: recover it by its request key
REFUSED = "refused"         # SW-Agent refused the make before running it: nothing was made
STATES = (BUILDING, BUILT, FAILED, SAVING, SAVED, DISCARDING, DISCARDED, GONE, LOST, REFUSED)

# Which states mean the id may be used for a new gear: nothing of it is open, or what is open is not ours to track.
REUSABLE = (DISCARDED, GONE, REFUSED)

MAKE, SAVE, DISCARD = "make", "save", "discard"
ASSEMBLY_SAVE = "assembly save"
# The assembly tools' jobs (live_assembly): the layout part's build, a placement, the read before a mesh, the mesh, the
# selection read, and the cleanup asked for at once after a failed edit.
LAYOUT, PLACE, READ, MESH, SELECTION, CLEANUP = "layout", "place", "read", "mesh", "selection", "cleanup"
CHECK = "check"
ATTACH = "attach"
ATTACH_READ = "attach_read"
USE = "assembly use"
LAYOUT_ID = "layout"        # the layout part's row among the session's parts; gear_save and gear_discard take it so

# The assembly's states.
PLANNED = "planned"         # gear_assembly new held the shafts; no assembly document exists yet
OPEN = "open"               # the first gear_place made the assembly: SW-Agent knows it by its documentRef
ASSEMBLY_GONE = "gone"      # SW-Agent no longer finds the assembly by its documentRef


@dataclass
class LiveGear:
    id: str
    stem: str
    gear_class: Dict[str, Any]
    request_key: str
    state: str = BUILDING
    job_id: str = ""
    change_id: str = ""
    document_ref: str = ""
    artifact_ref: str = ""
    title: str = ""
    path: str = ""
    revision: str = ""
    revision_qualified: Optional[bool] = None
    note: str = ""
    file_name: str = ""
    # The gear_make arguments the part was built from (gear_place rebuilds the box's row from them, so what is placed
    # is what was built); kept in memory only, never in a result.
    design: Dict[str, Any] = field(default_factory=dict, repr=False)

    def as_json(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"id": self.id, "state": self.state, "stem": self.stem, "class": self.gear_class,
                               "saved": self.state == SAVED, "requestKey": self.request_key}
        for key, value in (("jobId", self.job_id), ("changeId", self.change_id), ("documentRef", self.document_ref),
                           ("artifactRef", self.artifact_ref), ("title", self.title), ("revision", self.revision),
                           ("note", self.note)):
            if value:
                out[key] = value
        if self.path:
            out["path"] = {"swPath": self.path}
        if self.revision_qualified is not None:
            out["revisionQualified"] = self.revision_qualified
        return out


@dataclass
class LiveJob:
    request_key: str
    what: str                                   # make, save or discard
    gears: Tuple[str, ...]
    job_id: str = ""
    state: str = "sent"                         # sent, pending, done, lost, refused
    stage: str = ""
    change_id: str = ""
    result: Dict[str, Any] = field(default_factory=dict)    # the tool's landed envelope, once done
    detail: Dict[str, Any] = field(default_factory=dict)    # what landing needs: destinations, artifact refs

    def as_json(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"requestKey": self.request_key, "for": self.what, "gears": list(self.gears),
                               "state": self.state}
        for key, value in (("jobId", self.job_id), ("stage", self.stage), ("changeId", self.change_id)):
            if value:
                out[key] = value
        if self.result:
            out["summary"] = self.result.get("summary", "")
            out["ok"] = self.result.get("ok")
        return out


@dataclass
class LiveAssembly:
    """The session's gearbox as the assembly tools hold it: the plan's box (``jobs.assembly_plan.AssemblyBox``: rows,
    the saved layout part, what was placed and meshed) and the assembly as SW-Agent's last landed receipt left it
    (``jobs.assembly_service.AssemblyRecord``: its documentRef, and each component and mate by Name2 and, where a
    receipt gave one, SW-Agent's identity). Both move on only when a change lands clean.

    ``hold``: set when a change may have left the assembly other than the record says (an edit that failed after its
    act, or ran and was judged wrong, whatever its cleanup did; a change whose answer could not be taken). While it is
    set no assembly change is sent; ``gear_assembly {action: reconcile}`` clears it only when SW-Agent's own
    observation of the assembly matches the record (``live_assembly``). Its keys: ``what``, ``requestKey``, ``jobId``,
    ``changeId``, ``why``, ``artifactRefs`` and ``cleanup`` (the cleanup asked for at once: ``requestKey``, ``jobId``,
    ``state``), or ``unreadable`` (the answer could not be taken)."""

    box: Any
    record: Any = None
    state: str = PLANNED
    change_id: str = ""                         # the change that made the assembly
    artifact_ref: str = ""                      # what SW-Agent retained the new assembly under
    revision: str = ""
    bundle: str = ""                            # the worker library's bundle as the last result named it
    note: str = ""
    hold: Optional[Dict[str, Any]] = None

    external_baseline: Any = None

    def as_json(self) -> Dict[str, Any]:
        box = self.box
        out: Dict[str, Any] = {"state": self.state,
                               "shafts": [s.id for s in box.spec.shafts],
                               "layoutSaved": bool(box.layout_path),
                               "placed": [{"gear": p.gear, "component": p.handle, "shaft": p.shaft, "hold": p.hold,
                                           "role": p.role, "turnDeg": round(p.turn_deg, 6), "turnFrom": p.turn_from}
                                          for p in box.placements],
                               "meshes": [{"name": m.name, "kind": m.kind, "ratio": list(m.ratio), "mated": m.mated}
                                          for m in box.meshes]}
        record = self.record
        if record is not None:
            out["documentRef"] = record.document.document_ref
            out["title"] = record.document.title
            if record.document.path:
                out["path"] = {"swPath": record.document.path}
            out["components"] = [{"handle": c.handle, "gear": c.gear or None, "name": c.name,
                                  "identity": c.identity, "identitySource": c.source or None}
                                 for c in record.components]
            out["mates"] = [{"name": m.name, "identity": m.identity} for m in record.mates]
        for key, value in (("changeId", self.change_id), ("revision", self.revision), ("bundle", self.bundle),
                           ("note", self.note)):
            if value:
                out[key] = value
        if self.hold is not None:
            out["hold"] = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, (list, tuple)) else v)
                           for k, v in self.hold.items()}
        return out


@dataclass
class LiveState:
    gears: Dict[str, LiveGear] = field(default_factory=dict)
    jobs: Dict[str, LiveJob] = field(default_factory=dict)       # by request key
    folder: str = ""                                               # gear_save's folder, remembered once a save landed
    assembly: Optional[LiveAssembly] = None
    # The faces gear_selection located, by locator id: (locator, the read's FaceRead, assembly configuration). Held in memory for
    # gear_attach (M3); the face references stay here and are never put in a result.
    locators: Dict[str, Any] = field(default_factory=dict)

    def job_by_id(self, job_id: str) -> Optional[LiveJob]:
        return next((job for job in self.jobs.values() if job.job_id == job_id), None)

    def gear_by_change(self, change_id: str) -> Optional[LiveGear]:
        return next((gear for gear in self.gears.values() if gear.change_id == change_id), None)

    def as_json(self) -> Dict[str, Any]:
        out = {"gears": [g.as_json() for g in self.gears.values()], "jobs": [j.as_json() for j in self.jobs.values()],
               "folder": {"swPath": self.folder} if self.folder else None}
        if self.assembly is not None:
            out["assembly"] = self.assembly.as_json()
        return out

    def pending(self) -> List[LiveJob]:
        return [job for job in self.jobs.values() if job.state in ("sent", "pending", "lost")]
