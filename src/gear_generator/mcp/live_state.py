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
class LiveState:
    gears: Dict[str, LiveGear] = field(default_factory=dict)
    jobs: Dict[str, LiveJob] = field(default_factory=dict)       # by request key
    folder: str = ""                                               # gear_save's folder, remembered once a save landed

    def job_by_id(self, job_id: str) -> Optional[LiveJob]:
        return next((job for job in self.jobs.values() if job.job_id == job_id), None)

    def gear_by_change(self, change_id: str) -> Optional[LiveGear]:
        return next((gear for gear in self.gears.values() if gear.change_id == change_id), None)

    def as_json(self) -> Dict[str, Any]:
        return {"gears": [g.as_json() for g in self.gears.values()], "jobs": [j.as_json() for j in self.jobs.values()],
                "folder": {"swPath": self.folder} if self.folder else None}

    def pending(self) -> List[LiveJob]:
        return [job for job in self.jobs.values() if job.state in ("sent", "pending", "lost")]
