"""A fake SW-Agent bridge for the live gear tools: ``test_jobs_service.FakeBridge`` (the real hello, frames, ledger
replay and grant refusals) taught the three other delegated operations the tools send.

Shapes follow SW-Agent 690c698: ``ServicePipeSession.SubmitDelegated`` (operation to tool: ``runSnippet`` and
``runExtensionJob`` bind ``sw_run_snippet``, ``describeDocument`` ``sw_describe_document``, ``cleanupChange``
``sw_cleanup_change``; a describe or cleanup without a grant is refused; a cleanup's effect is edits-open-document),
``ServiceGrants.Covers`` (a ceiling covers itself and read-only; modifies-models covers the two below it), the isolated
creation report (``AgentWriteAct``: ``document`` and ``artifacts`` of ``AgentDocumentArtifact``), the describe answer
(``AgentDocumentState`` as web JSON), the first-save set's ``files`` (``WriteAdmission.FirstSaveSetProgress``) and the
cleanup's ``artifacts`` with ``disposition: "closed"`` and ``retainedArtifacts``.

Not a test module of its own: ``test_mcp_live_tools.py`` imports it.
"""

from __future__ import annotations

import copy
import json
import re
import uuid
from pathlib import Path

from test_jobs_service import GRANT, OWNER, SUBMIT_MEMBERS, FakeBridge

from gear_generator.jobs import service as sv
from gear_generator.mcp import live_tools

SNIPPET_FIELDS = {"code", "purpose", "effects", "targets", "outputFolder", "params", "newDocument",
                  "activeConfiguration", "writeContract", "recoveryPolicy", "expectedState", "timeoutMinutes"}
PREPARE_FIELDS = {"extension", "entry", "job", "purpose", "summary", "effects", "targets", "outputFolder",
                  "newDocument", "activeConfiguration", "writeContract", "recoveryPolicy", "expectedState",
                  "timeoutMinutes", "params"}
ARTIFACT = re.compile(r"artifact:[0-9a-f]{32}")
DOCUMENT = re.compile(r"document:[0-9a-f]{32}")
PIPE = r"\\.\pipe\SwAgent-S-1-5-21-1-2-3-1001-test"
FIXTURES = Path(__file__).parent / "fixtures" / "mcp_live"


def recorded(name):
    """One recorded M1 live run (tests/fixtures/mcp_live): the job sent, SW-Agent's receipt and, for a build, the whole
    outcome its fullResultPath held (call-log entries cut to counts, user folders replaced)."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


# The library's own clean part.build result for the spur m1.5 z25 bore 10, SolidWorks 2026 SP0 (14:23 on 2026-12-01).
RECORDED_BUILD = recorded("build-2026-spur_involute")["full"]["result"]


def covers(ceiling: str, effects: str) -> bool:
    return effects == "read-only" or effects == ceiling or (
        ceiling == "modifies-models" and effects in ("edits-open-document", "writes-new-files"))


class LiveBridge(FakeBridge):
    """The bridge's side for every operation the live tools send. ``docs`` is SolidWorks as SW-Agent sees it: a
    documentRef to its state; ``done_after`` how many polls each operation takes to finish; ``outcomes`` replaces an
    operation's default outcome."""

    def __init__(self):
        super().__init__()
        self.docs = {}
        self.done_after = {"runExtensionJob": 0, "runSnippet": 0, "describeDocument": 0, "cleanupChange": 0}
        self.outcomes = {}
        self.pending_state = {"runExtensionJob": "acting", "runSnippet": "confirming", "describeDocument": "running",
                              "cleanupChange": "confirming"}
        self.revision = "34.0.0"
        self.submitted = []                 # (operation, key, input) in order
        self.title_counter = 0
        self.result_edit = None             # changes a clean build's result before it is sent back

    # -- wire ---------------------------------------------------------------------------------------------------

    def submit(self, message):
        assert set(message) <= SUBMIT_MEMBERS
        key, data, grant, operation = message["requestKey"], message["input"], message.get("grant"), \
            message["operation"]
        assert re.fullmatch(r"[A-Za-z0-9._-]{1,128}", key)
        assert operation in self.hello["service"]["operations"], "operation not negotiated"
        if any(g in str(data).lower() or g in key for g in self.grants):
            return self.failure("invalid_argument", "Supply service grants only in the submit frame's grant field.")
        held = self.ledger.get((self.owner, key))
        if held is not None:
            if self.jobs[held]["input"] != data:
                return self.failure("invalid_argument", sv.KEY_CONFLICT)
            return self.receipt(self.jobs[held])
        assert "requestKey" not in data
        if operation == "runExtensionJob":
            assert set(data) <= PREPARE_FIELDS and isinstance(data["job"], dict)
            effects = data["effects"]
        elif operation == "runSnippet":
            assert set(data) <= SNIPPET_FIELDS and isinstance(data["code"], str)
            effects = data["effects"]
        elif operation == "describeDocument":
            assert set(data) == {"target"}
            effects = "read-only"
        elif operation == "cleanupChange":
            assert set(data) == {"changeId", "artifactRefs"}
            assert all(ARTIFACT.fullmatch(a) for a in data["artifactRefs"])
            effects = "edits-open-document"
        else:
            raise AssertionError(operation)
        if grant is None:
            return self.failure("invalid_argument", "This operation requires a service grant.")
        held_grant = self.grants.get(grant)
        if held_grant is None:
            return self.failure("invalid_argument",
                                "The grant is unknown. Grants do not outlive the bridge. Request a new grant.")
        if held_grant["owner"] not in (None, self.owner):
            return self.failure("invalid_argument", "The grant belongs to another service owner.")
        if held_grant["expired"]:
            return self.failure("invalid_argument", "The grant expired.")
        held_grant["owner"] = self.owner
        if not covers(held_grant["ceiling"], effects):
            return self.failure("invalid_argument", "The requested effect exceeds the grant's effect ceiling.")
        job_id = self.new_id()
        record = {"id": job_id, "key": key, "owner": self.owner, "input": data, "polls": 0, "operation": operation,
                  "session": held_grant["session"], "write": effects != "read-only"}
        self.jobs[job_id] = record
        self.ledger[(self.owner, key)] = job_id
        self.dispatched.append(job_id)
        self.submitted.append((operation, key, data))
        return self.receipt(record)

    def receipt(self, record):
        operation = record.get("operation", "runExtensionJob")
        done = record["polls"] >= self.done_after[operation]
        receipt = {"ok": True, "summary": "Service job recorded.", "id": record["id"],
                   "state": "done" if done else self.pending_state[operation], "operation": operation,
                   "requestKey": record["key"], "slot": "User", "client": self.service,
                   "sessionLabel": record["session"], "sessionClient": "claude-code"}
        if record["write"]:
            receipt["changeId"] = "c_" + record["id"][2:]
        if done:
            if "outcome" not in record:
                maker = self.outcomes.get(operation) or getattr(self, "outcome_" + operation)
                record["outcome"] = maker(record)
            receipt["outcome"] = record["outcome"]
        if self.receipt_edit is not None:
            self.receipt_edit(receipt)
        return receipt

    # -- default outcomes, as SW-Agent shapes them --------------------------------------------------------------

    def new_document(self, title=None, kind=1):
        self.title_counter += 1
        ref = "document:" + uuid.uuid4().hex
        state = {"documentRef": ref, "path": "", "title": title or f"Part{self.title_counter}",
                 "configuration": "Default", "dirty": True, "stamp": 139, "type": kind, "visible": True}
        self.docs[ref] = state
        return state

    def gear_result(self, record, ok=True, document=None):
        job = record["input"]["job"]
        title = (document or {}).get("title", "Part1")
        if ok:
            # The recorded library result, as the worker sent it, for the job just sent: its key, kind, recipe and
            # title, and the globals it asked for read back exactly (``expect`` in the trig units the build measured).
            result = copy.deepcopy(RECORDED_BUILD)
            result.update(requestKey=job["requestKey"], kind=job["plan"]["kind"], recipe=job["plan"]["recipe"],
                          solidworks={"revision": self.revision}, document={"title": title, "path": "",
                                                                             "documentRef": ""})
            result["done"][0] = f"new part {title}"
            result["created"]["documents"] = [title]
            result["read"]["globals"] = dict(job["expect"]["globals"][result["trig"]])
            if self.result_edit is not None:
                self.result_edit(result)
            return result
        result = {"schema": 1, "job": job["job"], "requestKey": job["requestKey"], "ok": ok,
                  "solidworks": {"revision": self.revision},
                  "document": {"title": (document or {}).get("title", "Part1"), "path": ""},
                  "kind": job["plan"]["kind"], "recipe": job["plan"]["recipe"], "trig": "degrees",
                  "done": ["new part"], "features": ["Gear Axis", "Blank Sketch", "Blank"], "rebuilt": ok,
                  "failures": [] if ok else [["Cut", "SolidWorks refused the cut."]],
                  "stoppedAt": "" if ok else "Cut", "read": {"volumeMm3": 9717.124999, "bodies": 1},
                  "created": {"documents": [(document or {}).get("title", "Part1")]}, "left": "open, unsaved"}
        return result

    def outcome_runExtensionJob(self, record):
        change = "c_" + record["id"][2:]
        document = self.new_document()
        artifact = {"artifactRef": "artifact:" + uuid.uuid4().hex, "changeId": change, "document": document}
        self.artifacts = getattr(self, "artifacts", {})
        self.artifacts[artifact["artifactRef"]] = (change, document["documentRef"])
        return {"ok": True, "summary": "Created and verified an isolated untitled part.", "changeId": change,
                "route": "isolated-part-creation", "document": document, "artifacts": [artifact],
                "verification": {"bystandersPreserved": True, "noNativeSave": True},
                "result": self.gear_result(record, document=document)}

    def failed_build(self, record):
        change = "c_" + record["id"][2:]
        document = self.new_document()
        artifact = {"artifactRef": "artifact:" + uuid.uuid4().hex, "changeId": change, "document": document}
        self.artifacts = getattr(self, "artifacts", {})
        self.artifacts[artifact["artifactRef"]] = (change, document["documentRef"])
        # As SW-Agent reported the failed 14:21 build (fixtures/mcp_live/failed-2026-spur_involute.json): after the
        # act, the part kept under retainedArtifacts with a detail line, no artifacts and no document.
        detail = f"{document['documentRef']} {document['title']} (stamp 139, dirty True)"
        return {"ok": False, "summary": "extension_failed: The gear job stopped at Cut.", "changeId": change,
                "error": {"code": "extension_failed", "message": "The gear job stopped at Cut."},
                "actDispatched": True, "requestedWriteCompleted": False, "stage": "acting", "outcome": "partial",
                "retainedArtifacts": [{"artifactRef": artifact["artifactRef"], "detail": detail}],
                "extensionResult": self.gear_result(record, ok=False, document=document)}

    def outcome_describeDocument(self, record):
        target = record["input"]["target"]
        state = self.docs.get(target)
        if state is None:
            # AgentDocuments.Resolve throws UnavailableDocumentException (an IOException JobErrors.ClassifyKnown does
            # not know), so JobRunner.AgentDocument reports preflight_failed; ToolDispatcher.DescribeFailure adds the
            # identity diagnostic.
            message = (f"Document reference '{target}' is stale or unavailable on this worker. Inspect the live "
                       "document again.")
            return {"ok": False, "summary": f"preflight_failed: {message}",
                    "error": {"code": "preflight_failed", "message": message},
                    "diagnostic": {"revision": self.revision, "attemptedRoute": "live-document-inspection",
                                   "kind": "identity", "failingPrerequisite": message, "affectedScope": [target],
                                   "nextStep": "Identify the exact current live part by path or doc:Title and request "
                                               "a fresh documentRef."}}
        return {"ok": True, "summary": f"{state['title']} is open.", **state}

    def outcome_runSnippet(self, record):
        data = record["input"]
        assert data["effects"] == "writes-new-files" and data["params"]["overwrite"] is False
        files = []
        for target, name in zip(data["targets"], data["params"]["fileNames"]):
            destination = data["outputFolder"].rstrip("\\") + "\\" + name
            self.docs[target]["path"] = destination
            files.append({"destination": destination, "previousDocumentRef": target, "status": "saved",
                          "verified": True})
        return {"ok": True, "summary": "Saved the first-save set.", "changeId": "c_" + record["id"][2:],
                "route": "first-native-save-set", "files": files}

    def outcome_cleanupChange(self, record):
        data = record["input"]
        closed = []
        for ref in data["artifactRefs"]:
            change, document = self.artifacts[ref]
            assert change == data["changeId"]
            closed.append({"artifactRef": ref, "document": self.docs.pop(document), "disposition": "closed"})
        return {"ok": True, "summary": "Closed the owned untitled part.", "changeId": "c_" + record["id"][2:],
                "route": "owned-untitled-part-close", "artifacts": closed, "retainedArtifacts": []}


def factory(bridge):
    """The live tools' transport factory over ``bridge``: the production ServiceTransport, its pipe the fake's."""
    def make(capabilities):
        return sv.ServiceTransport(connector=bridge.connector, pipe_name=PIPE, owner_token=OWNER,
                                   service_name=capabilities.service.name, operations=live_tools.OPERATIONS,
                                   sleep=lambda seconds: None)
    return make


__all__ = ["GRANT", "LiveBridge", "factory", "covers", "recorded", "RECORDED_BUILD"]
