"""jobs.assembly_service: M2's assembly routes, jobs and landing (docs/PLAN-MCP.md §1, §2.3-§2.5, §2.8; phase M2).

Nothing here runs SolidWorks or SW-Agent. The jobs go through the real ``ServiceTransport`` to ``test_jobs_service``'s
fake bridge (the real wire: hello, frames, ``ExtensionJobs.Prepare``'s fields, receipts), and a fake world answers as
SW-Agent's routes and the C# library would, in the shapes their sources write: the C# result as
``AssemblyResult.ToJson`` writes it, SW-Agent's creation receipt as ``AgentWriteAct.Create`` and its live edit receipt as
``AgentWriteAct.Assembly`` (merged into the outcome by ``Complete``). The jobs sent are held byte for byte to the
C# library's own M2 fixtures, and the constants to the C# and SDK sources where those checkouts are present.
"""

from __future__ import annotations

import base64
import json
import ntpath
import os
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from gear_generator import findings, swbuild
from gear_generator.jobs import assembly_plan as ap
from gear_generator.jobs import assembly_service as asv
from gear_generator.jobs import locators as lc
from gear_generator.jobs import service
from gear_generator.jobs.result import LAYER_CLEAN, LAYER_JOB, LAYER_SW_AGENT, MateReading
from gear_generator.workbook import layout
from test_jobs_assembly_plan import LAYOUT, TURNED, part, ring_session, session_a, session_a_placement
from test_jobs_service import GRANT, FakeBridge, make
from test_workbook_gearbox import SETTLED

ROOT = Path(__file__).resolve().parents[1]
CSHARP = ROOT / "csharp"
M2 = CSHARP / "GearGenerator.Assembly.Tests" / "fixtures" / "m2"
# The SW-Agent SDK checkout: GEAR_SWAGENT_SDK (as test_jobs_locators and test_jobs_inspection name it), or
# GEAR_SWAGENT_CHECKOUT (test_jobs_service's name for the same checkout).
SDK = Path(os.environ.get("GEAR_SWAGENT_SDK") or os.environ.get("GEAR_SWAGENT_CHECKOUT")
           or Path(__file__).resolve().parents[2] / "SW-Agent")
DEV = asv.DEV_EXTENSION                      # the one extension whose manifest declares the assembly entries
DOC = "document:0123456789abcdef0123456789abcdef"
OTHER = "document:fedcba9876543210fedcba9876543210"


@pytest.fixture(autouse=True)
def settled_findings(monkeypatch):
    for name, value in {**SETTLED, **TURNED}.items():
        monkeypatch.setattr(findings, name, value)


def token(seed):
    return base64.b64encode(seed.encode("ascii")).decode("ascii")


def ident(seed, kind=lc.COMPONENT, doc=DOC):
    return f"assembly-object:{doc}:{kind}:{token(seed)}"


def fixture(name):
    with open(M2 / name, encoding="utf-8") as f:
        return json.load(f)


# -- a fake SolidWorks assembly, answering as SW-Agent's routes and the C# library would --------------------------


def transform(frame):
    """``Transform2.ArrayData``: the rotation's columns, metres, scale 1 (findings.TRANSFORM_ARRAY_ORDER)."""
    r = frame["rotation"]
    return [r[i * 3 + j] for j in range(3) for i in range(3)] + [v / 1000.0 for v in frame["at"]] + [1.0, 0, 0, 0]


class World:
    """One open assembly. ``parts``: Name2 -> {seed, path, frame}; ``mates``: Name2 -> seed. ``title`` untitled."""

    def __init__(self):
        self.title, self.path, self.doc = "Assem1", "", DOC
        self.parts, self.mates = {}, {}
        self.sent = []                       # every runExtensionJob input, in order
        self.fail = None                     # (step, why) for the next write
        self.rename = {}                     # Name2 -> new Name2, applied before the next job
        self.mate_status = 1                 # findings.ADD_MATE_NO_ERROR
        self.constrained = 2                 # findings.COMPONENT_UNDER_DEFINED
        self.turn_ok = True
        self.created_override = None
        self.edit_receipt_override = None         # callable(created) -> created, the receipt's created components
        self.extra_occurrences = []

    # -- SW-Agent's records

    def occurrence(self, name):
        p = self.parts[name]
        return {"identity": ident(p["seed"]), "name": name, "path": p["path"], "configuration": "Default",
                "suppression": 2, "fixed": name.startswith("Box_Layout"), "virtual": False,
                "transform": transform(p["frame"]), "documentDirty": False}

    def mate(self, name):
        return {"identity": ident(self.mates[name], lc.MATE), "name": name, "type": "MateGear", "suppressed": False,
                "error": 0, "warning": False, "dimensions": [], "nativeType": 1, "alignment": 0, "flipped": None,
                "rotationLocked": False, "firstArcCondition": None, "secondArcCondition": None, "definition": "{}",
                "endpoints": []}

    def document(self, dirty=True):
        return {"documentRef": self.doc, "path": self.path, "title": self.title, "configuration": "Default",
                "dirty": dirty, "stamp": 7, "type": 2, "visible": True}

    # -- the C# library

    def run(self, data, change_id):
        job, kind = data["job"], data["job"]["job"]
        for old, new in self.rename.items():
            self.parts[new] = self.parts.pop(old)
        self.rename = {}
        result = {"schema": 1, "job": kind, "requestKey": job["requestKey"], "ok": True,
                  "library": {"name": "gear-generator", "version": "0.4.0"}, "solidworks": {"revision": "34.1.1"},
                  "document": {"title": self.title, "path": self.path, "documentRef": ""}, "kind": "assembly",
                  "recipe": "", "trig": "", "done": [], "failures": [], "stoppedAt": "", "features": [],
                  "dimensions": {}, "components": {}, "mates": [], "mateProblems": [], "turnedRound": [],
                  "checks": [], "rebuilt": False, "read": {},
                  "created": {"documents": [], "components": [], "mates": [], "features": []},
                  "left": "" if kind == asv.ENTRY_READ else "open, unsaved"}

        def failed(step, why):
            result.update(ok=False, failures=[[step, why]], stoppedAt=step)
            return result

        for handle, bound in job["components"].items():
            if bound["name"] not in self.parts or self.parts[bound["name"]]["path"].lower() != bound["path"].lower():
                return failed(f"find {handle}", f"There is no top-level component named {bound['name']} from "
                                                f"{ntpath.basename(bound['path'])}.")
            result["components"][handle] = bound["name"]
        if kind == asv.ENTRY_READ:
            result["read"] = {
                "configuration": self.document()["configuration"],
                "frames": {h: self.parts[b["name"]]["frame"] for h, b in job["components"].items()},
                "constrained": {h: self.constrained for h in job["components"]},
                "occurrences": [{"name": n, "path": p["path"], "fixed": False, "suppression": 2, "frame": p["frame"]}
                                for n, p in self.parts.items()]}
            result["done"] = ["read"]
            return result
        if kind == asv.ENTRY_BUILD:
            result["created"]["documents"] = [self.title]
        made, turning = [], []
        for op in job["plan"]["ops"]:
            if op["op"] == "AddComponent":
                name = ntpath.splitext(ntpath.basename(op["path"]))[0] + "-1"
                self.parts[name] = {"seed": f"{name}@{change_id}", "path": op["path"],
                                    "frame": job["frames"][op["id"]]}
                result["components"][op["id"]] = name
                result["created"]["components"].append(name)
            elif op["op"] == "Unfix":
                turning.append(op["component"])
            elif op["op"] == "Mate":
                if self.fail and self.fail[0] == "mate":
                    return failed(f"mate {op['kind']}", self.fail[1])
                name = op["name"] or op["id"]
                self.mates[name] = f"{name}@{change_id}"
                made.append(name)
                result["created"]["mates"].append(name)
                if op["kind"] == "point distance":
                    result["dimensions"][f"D1@{name}"] = f"D1@{name}"
                if op["kind"] == "gear":
                    turning += [s.partition(":")[0] for s in (op["a"], op["b"])]
        result["rebuilt"] = True
        result["read"] = {"mateStatuses": {n: self.mate_status for n in made},
                          "constrained": {h: self.constrained for h in dict.fromkeys(turning)},
                          "frames": dict(job["frames"]),
                          "turnedSincePlacedDeg": {h: 0.0 for h in job["frames"] if h not in job["components"]}}
        result["mates"] = [{"name": n, "code": 0, "warning": True, "suppressed": False} for n in self.mates]
        test = job.get("turnTest")
        if test is not None:
            report = {"drive": test["drive"], "plannedStartDeg": test["startDeg"], "stepDeg": test["stepDeg"],
                      "driveSenseMeasured": test["driveSenseMeasured"], "startDeg": test["startDeg"],
                      "back": {g: True for g in test["gears"]},
                      "gears": [{"gear": g, "handle": h, "measuredDeg": test["expectedDeg"][g] * (1 if self.turn_ok
                                                                                                    else -1),
                                 "expectedDeg": test["expectedDeg"][g], "ok": self.turn_ok}
                                for g, h in zip(test["gears"], test["handles"])],
                      "left": [], "trouble": [], "ok": self.turn_ok, "failures": [] if self.turn_ok else [
                          f"{test['gears'][1]} turned the wrong way."]}
            result["turnTest"] = report
            if not self.turn_ok:
                return failed("the turn test", report["failures"][0])
        result["timing"] = {"jobMs": 1.0}
        result["kitProblems"] = []
        result["callLog"] = []
        return result

    # -- SW-Agent's outcome around it

    def outcome(self, record):
        data = record["input"]
        self.sent.append(data)
        change = "c_" + record["id"][2:]
        if data["job"]["job"] == asv.ENTRY_READ:
            assert data["effects"] == "read-only" and data["targets"] == [self.read_target()]
            result = self.run(data, change)
            if result["ok"]:
                return {"ok": True, "summary": "Read.", "value": result}
            return {"ok": False, "summary": "The extension job failed.",
                    "error": {"code": "extension_failed", "message": result["failures"][0][1]},
                    "extensionResult": result}
        before = {n: dict(p) for n, p in self.parts.items()}
        mates_before = dict(self.mates)
        result = self.run(data, change)
        created = [self.occurrence(n) for n in self.parts if n not in before]
        created_mates = [self.mate(n) for n in self.mates if n not in mates_before]
        if self.created_override:
            created = self.created_override(created)
        if not result["ok"]:
            difference = {"created": {"components": created, "mates": created_mates},
                          "removed": {"components": [], "mates": []}, "changedComponents": [], "changedMates": [],
                          "moved": [], "equationsChanged": False, "featuresChanged": None,
                          "configurationsChanged": False}
            return {"ok": False, "summary": "The extension job failed.", "changeId": change, "actDispatched": True,
                    "outcome": "partial", "error": {"code": "extension_failed", "message": result["failures"][0][1]},
                    "extensionResult": result,
                    "retainedArtifacts": [{"artifactRef": "artifact:" + "a" * 32, "detail": "created"}],
                    "findings": [{"kind": "assemblyDifference", "path": "",
                                  "detail": json.dumps(difference)}] if data["job"]["job"] == asv.ENTRY_EDIT else []}
        if data["job"]["job"] == asv.ENTRY_BUILD:
            return {"ok": True, "summary": "Created and verified an isolated untitled assembly.", "changeId": change,
                    "result": result, "document": self.document(),
                    "artifacts": [{"artifactRef": "artifact:" + "b" * 32, "changeId": change,
                                   "document": self.document()}],
                    "verification": {"bystandersPreserved": True, "noNativeSave": True},
                    "openedComponentInputs": data["targets"], "stage": "verified"}
        additions = [
            {"text": f'"{op.get("name", op.get("dimension"))}"= {op["expression"]}', "global": op["op"] == "AddGlobal"}
            for op in data["job"]["plan"]["ops"] if op["op"] in ("AddGlobal", "LinkDimension")
        ]
        receipt = {"ok": True, "summary": "Ran the live assembly edit and verified saved files.", "changeId": change,
                "result": result, "document": self.document(),
                "created": {"components": created, "mates": created_mates},
                "removed": {"components": [], "mates": []},
                "occurrences": [self.occurrence(n) for n in self.parts] + self.extra_occurrences,
                "changed": {"components": [], "mates": [], "equations": bool(additions), "features": None,
                            "configurations": False},
                "nativeRebuildSamples": [], "moved": [], "returned": [], "unprotected": [], "dirtyComponents": [],
                "saveFlagSet": False, "artifacts": [], "stage": "verified", "route": "live-assembly-edit",
                "writeContract": "agent-v1", "recoveryPolicy": "agent-managed", "outcome": "success",
                "actDispatched": True}
        if additions:
            receipt["addedEquations"] = additions
        if self.edit_receipt_override:
            self.edit_receipt_override(receipt)
        return receipt

    def read_target(self):
        return self.path or f"doc:{self.title}"


@pytest.fixture
def world():
    return World()


@pytest.fixture
def transport(world):
    bridge = FakeBridge()
    bridge.outcome = world.outcome
    t = make(bridge)
    t.set_grant(GRANT)
    return t


def send(transport, request):
    return asv.land(request, transport.run(request.job, request.route, wait_seconds=5))


def session(world, transport, *, through="mesh", turn_test=True, at_face=False):
    """PLAN-MCP §1.4 session A through the service: place P (build), place W (edit), read, mesh."""
    box = ap.new_box(session_a(), LAYOUT)
    p = ap.place_plan(box, "P", part("P"), **session_a_placement("P", at_face))
    first = send(transport, asv.build_request(p, "gj-m2-a-place-p", extension=DEV))
    assert first.ok, first.problems
    out = {"p": p, "first": first}
    if through == "p":
        return out
    w = ap.place_plan(p.box, "W", part("W"), phase_to="P", **session_a_placement("W", at_face))
    second = send(transport, asv.edit_request(w, first.record, world.document(), "gj-m2-a-place-w", extension=DEV))
    out.update(w=w, second=second)
    if through == "w":
        return out
    assert second.ok, second.problems
    read = send(transport, asv.read_request(second.record, world.document(), "gj-m2-a-read", extension=DEV))
    assert read.ok, read.problems
    mesh = ap.mesh_plan(w.box, "P", "W", read_frames=read.read_frames(w.box), turn_test=turn_test)
    out.update(read=read, mesh=mesh)
    if through == "read":
        return out
    out["meshed"] = send(transport, asv.edit_request(mesh, second.record, world.document(), "gj-m2-a-mesh",
                                                     extension=DEV))
    return out


# -- the jobs are the C# library's fixtures, sent the way SW-Agent's routes take them ----------------------------------


def same_as_fixture(job, name):
    """The job is the C# library's fixture exactly, key order and all (the fixtures carry ``library`` and bind
    exactly the reader's ``NeededBindings``); returns the bound handles."""
    wire = fixture(f"{name}.job.json")
    assert json.dumps(job, ensure_ascii=False) == json.dumps(wire, ensure_ascii=False), name
    assert job["library"] == {"name": "gear-generator", "minVersion": "0.4.0"}
    needed = asv.needed_bindings(job["plan"]["ops"], list(job["frames"]), job.get("turnTest"))
    assert list(job["components"]) == needed, name
    return needed


def test_session_a_sends_exactly_the_jobs_the_c_sharp_library_is_tested_on(world, transport):
    s = session(world, transport)
    sent = {d["job"]["requestKey"]: d["job"] for d in world.sent}
    assert same_as_fixture(sent["gj-m2-a-place-p"], "session_a_place_p") == []
    assert same_as_fixture(sent["gj-m2-a-place-w"], "session_a_place_w") == ["layout"]
    assert same_as_fixture(sent["gj-m2-a-mesh"], "session_a_mesh") == ["gear1", "gear2", "layout"]
    assert list(sent["gj-m2-a-mesh"])[:5] == ["schema", "job", "requestKey", "library", "plan"]
    assert s["meshed"].ok, s["meshed"].problems


def test_native_session_a_sends_exactly_the_c_sharp_face_placement_fixtures(world, transport):
    placed = session(world, transport, through="w", at_face=True)
    sent = {d["job"]["requestKey"]: d["job"] for d in world.sent}
    assert same_as_fixture(sent["gj-m2-a-place-p"], "session_a_place_p_face") == []
    assert same_as_fixture(sent["gj-m2-a-place-w"], "session_a_place_w_face") == ["layout"]
    assert placed["second"].ok, placed["second"].problems


@pytest.mark.parametrize(("change_receipt", "problem"), [
    (lambda r: r.pop("addedEquations"), "did not report exactly"),
    (lambda r: r["addedEquations"].append({"text": '"Extra"= 9', "global": True}), "did not report exactly"),
    (lambda r: r["addedEquations"].reverse(), "unexpected assembly equation"),
    (lambda r: r["addedEquations"][0].update(global_=True), "unexpected assembly equation"),
    (lambda r: r["addedEquations"][0].update(text='"W Face Z"= 15'), "does not match"),
    (lambda r: r["addedEquations"][1].update(text='"D1@W along S2"= "Other"'), "does not match"),
    (lambda r: r["addedEquations"][1].update(text='"D1@W along S2"= "W Face Z"\n'), "unreadable"),
    (lambda r: r["result"]["dimensions"].update({"D1@W along S2": "D1@P along S1"}), "local dimension"),
    (lambda r: r["result"]["dimensions"].update({"D1@W along S2": "D1@W along S2@W-1"}), "local dimension"),
    (lambda r: r["created"]["mates"].pop(), "unique new mate"),
    (lambda r: r["created"]["mates"][0].update(identity=r["created"]["mates"][1]["identity"]), "unique new mate"),
    (lambda r: r["changed"].update(equations=False), "did not verify"),
    (lambda r: r.update(stage="failed"), "did not verify"),
    (lambda r: r.update(actDispatched=False), "did not verify"),
    (lambda r: r["changed"].update(configurations=True), "changed the assembly's configurations"),
])
def test_face_placement_requires_the_exact_verified_additions(world, transport, change_receipt, problem):
    world.edit_receipt_override = change_receipt
    placed = session(world, transport, through="w", at_face=True)
    assert not placed["second"].ok
    assert any(problem in sentence for sentence in placed["second"].problems)
    assert placed["first"].record.component("gear1") == placed["second"].record.component("gear1")
    assert placed["second"].record.component("gear2") is None


def test_unrequested_additions_do_not_pass_a_plain_edit(world, transport):
    world.edit_receipt_override = lambda r: r.update(addedEquations=[{"text": '"Extra"= 9', "global": True}])
    placed = session(world, transport, through="w")
    assert not placed["second"].ok
    assert "SW-Agent reported equation additions the edit did not request." in placed["second"].problems


def test_the_build_route_is_assembly_creation_with_the_saved_parts_as_targets(world, transport):
    session(world, transport, through="p")
    build = world.sent[0]
    assert build["entry"] == "assembly.build" and build["newDocument"] == "assembly" and build["extension"] == DEV
    assert build["effects"] == "edits-open-document" and build["writeContract"] == "agent-v1"
    assert build["recoveryPolicy"] == "agent-managed"
    assert build["targets"] == [LAYOUT, part("P")]
    assert "params" not in build and "outputFolder" not in build and "activeConfiguration" not in build
    assert all(len(line) <= 240 and "\n" not in line for line in build["summary"])


def test_the_edit_route_targets_the_documentref_then_the_parts_it_inserts(world, transport):
    session(world, transport, through="w")
    edit = world.sent[1]
    assert edit["entry"] == "assembly.edit" and "newDocument" not in edit and edit["extension"] == DEV
    assert edit["targets"] == [DOC, part("W")]
    assert edit["recoveryPolicy"] == "agent-managed" and edit["writeContract"] == "agent-v1"
    assert edit["params"] == {"preserveExisting": True, "mayChange": []}     # a placement lets nothing move


def test_the_read_is_targeted_by_the_untitled_title_never_the_documentref(world, transport):
    s = session(world, transport, through="read")
    read = world.sent[2]
    assert read["entry"] == "assembly.read" and read["effects"] == "read-only" and read["extension"] == DEV
    assert read["targets"] == ["doc:Assem1"] and "writeContract" not in read
    assert read["job"]["plan"] == {"kind": "assembly", "recipe": "", "ops": []}
    assert set(read["job"]["components"]) == {"layout", "gear1", "gear2"}
    assert s["read"].frames["gear2"] == s["w"].placement.frame


def test_a_saved_assembly_is_read_by_its_path(world, transport):
    s = session(world, transport, through="w")
    world.path, world.title = r"C:\Work\Reducer.SLDASM", "Reducer.SLDASM"
    read = send(transport, asv.read_request(s["second"].record, world.document(), "gj-read-saved", extension=DEV))
    assert world.sent[-1]["targets"] == [r"C:\Work\Reducer.SLDASM"] and read.ok
    assert read.record.document.path == r"C:\Work\Reducer.SLDASM"


# -- identity: from SW-Agent's receipts, never from a name -------------------------------------------------------------


def test_a_build_publishes_no_identity_and_says_so(world, transport):
    first = session(world, transport, through="p")["first"]
    rec = first.record
    assert rec.document == asv.AssemblyDocument(DOC, "Assem1", "", first.change_id)
    assert [(c.handle, c.name, c.identity) for c in rec.components] == [("layout", "Box_Layout-1", None),
                                                                        ("gear1", "P-1", None)]
    assert any("publishes no component identities" in n for n in first.notes)
    assert [m.identity for m in rec.mates] == [None] * len(rec.mates) and rec.mates


def test_an_edit_takes_identities_from_its_receipt(world, transport):
    s = session(world, transport, through="w")
    rec = s["second"].record
    rows = {c.handle: c for c in rec.components}
    assert rows["gear2"].identity == ident(f"W-1@{s['second'].change_id}")
    assert rows["gear2"].source == asv.IDENTITY_CREATED and rows["gear2"].evidence == s["second"].change_id
    assert rows["layout"].source == asv.IDENTITY_CORROBORATED          # bound by this edit: W mates to it
    assert rows["gear1"].identity is None                              # not used by this edit, so not bound
    assert any("gear1 is still known by Name2 and file only" in n for n in s["second"].notes)
    assert all(m.identity for m in rec.mates[-2:])         # the two mates this edit made


def test_a_mesh_lets_its_train_move_by_identity_and_protects_what_has_none(world, transport):
    s = session(world, transport)
    rows = {c.handle: c for c in s["second"].record.components}
    params = world.sent[-1]["params"]
    assert params == {"preserveExisting": True, "mayChange": [rows["gear2"].identity]}   # gear1: no identity yet
    request_notes = [n for n in s["meshed"].notes if "no SW-Agent identity yet" in n]
    assert request_notes and "gear1 has no SW-Agent identity yet" in request_notes[0]
    assert s["meshed"].turn_test.ok and [g.gear for g in s["meshed"].turn_test.gears] == ["P", "W"]
    assert s["meshed"].record.mates[-1].name == "P meshes W" and s["meshed"].record.mates[-1].identity
    after = {c.handle: c for c in s["meshed"].record.components}
    assert after["gear1"].source == asv.IDENTITY_CORROBORATED     # the mesh bound it, so now it has one


def test_gears_with_no_identity_yet_are_protected_and_said_so(world, transport):
    s = session(world, transport, through="w")
    rec = s["second"].record
    blind = replace(rec, components=tuple(replace(c, identity=None, source="") for c in rec.components))
    read = send(transport, asv.read_request(blind, world.document(), "gj-read-blind", extension=DEV))
    mesh = ap.mesh_plan(s["w"].box, "P", "W", read_frames=read.read_frames(s["w"].box))
    request = asv.edit_request(mesh, blind, world.document(), "gj-mesh-blind", extension=DEV)
    assert request.params == {"preserveExisting": True, "mayChange": []}
    assert any("gear1 and gear2 have no SW-Agent identity yet" in n for n in request.notes)


def with_identity(record, handle, seed, *, evidence="c_earlier", unresolved=""):
    """``record`` with ``handle`` given the identity of ``seed``, as an earlier edit that bound it left it."""
    return replace(record, components=tuple(
        replace(c, identity=ident(seed), source=asv.IDENTITY_CORROBORATED, evidence=evidence, unresolved=unresolved)
        if c.handle == handle else c for c in record.components))


def namesake(world, old="P-1", new="Pinion-9", *, reissue=False):
    """The user renames the box's ``old`` to ``new`` and gives ``old`` to another component of the same file; with
    ``reissue`` SW-Agent's token text for the renamed one changes too (only resolution is proven to survive a rename,
    SPEC/09 experiment 3, not the text)."""
    moved = world.parts.pop(old)
    world.parts[new] = dict(moved, seed=moved["seed"] + "#reissued") if reissue else moved
    world.parts[old] = {"seed": "intruder", "path": moved["path"], "frame": moved["frame"]}


def read_then_mesh(world, transport, s, record, key):
    read = send(transport, asv.read_request(record, world.document(), key + "-read", extension=DEV))
    assert read.ok, read.problems
    return read, ap.mesh_plan(s["w"].box, "P", "W", read_frames=read.read_frames(s["w"].box))


def test_a_component_renamed_and_its_name_given_to_another_fails_the_landing(world, transport):
    s = session(world, transport, through="w")
    rec = with_identity(s["second"].record, "gear1", world.parts["P-1"]["seed"])
    namesake(world)                                        # the identity's text is unchanged: SW-Agent lists it
    _, mesh = read_then_mesh(world, transport, s, rec, "gj-r")
    landed = send(transport, asv.edit_request(mesh, rec, world.document(), "gj-mesh-r", extension=DEV))
    assert not landed.ok and landed.layer == LAYER_CLEAN
    assert any("renamed or replaced" in p for p in landed.problems)
    assert landed.made is not None                         # what the change made, for cleanup by its change id
    # The box keeps what it had, following its gear by the identity the receipt listed: a retry binds the right one.
    gear1 = landed.record.component("gear1")
    assert (gear1.name, gear1.identity, gear1.unresolved) == ("Pinion-9", rec.component("gear1").identity, "")
    assert [c for c in landed.record.components if c.handle != "gear1"] == \
        [c for c in rec.components if c.handle != "gear1"] and landed.record.mates == rec.mates


def test_a_bound_gear_whose_identity_the_receipt_does_not_list_fails_and_is_never_bound_again(world, transport):
    """The review's hole: the renamed gear's token text is reissued and its old name given to a copy of its file. The
    mesh is bound by name to the copy; the receipt does not list the box's identity, so nothing proves the change
    acted on the box's gear: the landing fails, what it made is kept for cleanup, and the row is marked so that the
    next edit is refused before it writes."""
    s = session(world, transport, through="w")
    rec = with_identity(s["second"].record, "gear1", world.parts["P-1"]["seed"])
    namesake(world, reissue=True)
    _, mesh = read_then_mesh(world, transport, s, rec, "gj-r2")
    landed = send(transport, asv.edit_request(mesh, rec, world.document(), "gj-mesh-r2", extension=DEV))
    assert not landed.ok and landed.layer == LAYER_CLEAN and landed.made is not None
    assert any("nothing proves the change acted on the box's gear1" in p for p in landed.problems)
    assert "gear meshes" not in landed.sentence() and landed.sentence().startswith("The job ran, and the checks")
    gear1 = landed.record.component("gear1")
    assert gear1.unresolved == landed.change_id and gear1.identity == rec.component("gear1").identity
    assert landed.record.unresolved() == ("gear1",)
    sent = len(world.sent)
    with pytest.raises(asv.AssemblyServiceError, match="not proven to be the box's.*Nothing was sent"):
        asv.edit_request(mesh, landed.record, world.document(), "gj-mesh-r2-again", extension=DEV)
    assert len(world.sent) == sent
    reread = asv.read_request(landed.record, world.document(), "gj-r2-reread", extension=DEV)   # a read changes nothing
    assert any("gear1 is read by name only and not proven" in n for n in reread.notes)


def test_an_unused_gear_whose_identity_text_changed_is_marked_and_the_change_stands(world, transport):
    first = session(world, transport, through="p")["first"]
    rec = with_identity(first.record, "gear1", world.parts["P-1"]["seed"])
    world.parts["P-1"]["seed"] += "#reissued"            # no rename: only the token text SW-Agent publishes changed
    w = ap.place_plan(ap.place_plan(ap.new_box(session_a(), LAYOUT), "P", part("P")).box, "W", part("W"),
                      phase_to="P")
    landed = send(transport, asv.edit_request(w, rec, world.document(), "gj-text", extension=DEV))
    assert landed.ok, landed.problems                    # the placement binds the layout only, and it is proven
    assert landed.record.component("gear1").unresolved == landed.change_id
    assert any("no later edit binds it or lets it move" in n for n in landed.notes)
    mesh = ap.mesh_plan(w.box, "P", "W", read_frames={p.handle: p.frame for p in w.box.placements})
    with pytest.raises(asv.AssemblyServiceError, match="gear1 \\(P-1\\) is not proven"):
        asv.edit_request(mesh, landed.record, world.document(), "gj-text-mesh", extension=DEV)


def test_a_receipt_that_lists_the_identity_again_clears_the_mark(world, transport):
    first = session(world, transport, through="p")["first"]
    rec = with_identity(first.record, "gear1", world.parts["P-1"]["seed"], unresolved="c_earlier")
    w = ap.place_plan(ap.place_plan(ap.new_box(session_a(), LAYOUT), "P", part("P")).box, "W", part("W"),
                      phase_to="P")
    landed = send(transport, asv.edit_request(w, rec, world.document(), "gj-clear", extension=DEV))
    assert landed.ok and landed.record.component("gear1").unresolved == "" and not landed.record.unresolved()


def test_without_an_identity_a_namesake_fails_the_landing(world, transport):
    """A gear with no identity yet (assembly creation publishes none), renamed, its name given to a copy of its file:
    the C# binds the copy by name, and the receipt shows two components of the file where the box placed one, so
    nothing proves the change was on the box's gear. It fails, never ok, and what it made is left for cleanup."""
    s = session(world, transport, through="w")
    namesake(world)
    _, mesh = read_then_mesh(world, transport, s, s["second"].record, "gj-n")
    landed = send(transport, asv.edit_request(mesh, s["second"].record, world.document(), "gj-mesh-n",
                                              extension=DEV))
    assert not landed.ok and landed.layer == LAYER_CLEAN and landed.made is not None
    assert any("a copy given its name" in p for p in landed.problems)
    assert landed.record.component("gear1").identity is None


def test_with_the_read_before_it_a_namesake_is_refused_before_any_write(world, transport):
    s = session(world, transport, through="w")
    namesake(world)
    read, mesh = read_then_mesh(world, transport, s, s["second"].record, "gj-n2")
    sent = len(world.sent)
    with pytest.raises(asv.AssemblyServiceError, match="cannot be shown to be the box's.*Nothing was sent"):
        asv.edit_request(mesh, s["second"].record, world.document(), "gj-mesh-n2", extension=DEV, observed=read)
    assert len(world.sent) == sent
    gone = replace(read, occurrences=tuple(o for o in read.occurrences if o["name"] != "W-1"))
    with pytest.raises(asv.AssemblyServiceError, match="shows no component W-1"):
        asv.edit_request(mesh, s["second"].record, world.document(), "gj-mesh-n3", extension=DEV, observed=gone)
    with pytest.raises(asv.AssemblyServiceError, match="assembly.read that ran clean"):
        asv.edit_request(mesh, s["second"].record, world.document(), "gj-mesh-n4", extension=DEV,
                         observed=s["second"])


def test_a_copy_of_a_gear_with_an_identity_is_left_to_the_receipt_to_prove(world, transport):
    s = session(world, transport, through="w")
    rec = with_identity(s["second"].record, "gear1", world.parts["P-1"]["seed"])
    world.parts["P-2"] = {"seed": "copy", "path": part("P"), "frame": world.parts["P-1"]["frame"]}
    read, mesh = read_then_mesh(world, transport, s, rec, "gj-copy")
    request = asv.edit_request(mesh, rec, world.document(), "gj-mesh-copy", extension=DEV, observed=read)
    assert any("only the edit's receipt" in n for n in request.notes)
    landed = send(transport, request)
    assert landed.ok, landed.problems                    # the receipt lists the identity under the bound name


@pytest.mark.parametrize("change, words", [
    (lambda rows: [replace(rows[0], name=rows[1].name)] + rows[1:], "share one name"),
    (lambda rows: [replace(r, identity=ident("same"), source=asv.IDENTITY_CREATED, evidence="c_1") for r in rows],
     "share one identity"),
    (lambda rows: [replace(rows[0], identity=ident("x", doc=OTHER), source=asv.IDENTITY_CREATED, evidence="c_1")]
     + rows[1:], "not bound to the assembly"),
    (lambda rows: [replace(rows[0], identity=ident("x"), source="", evidence="")] + rows[1:], "names no receipt"),
    (lambda rows: [replace(rows[0], identity=None, source=asv.IDENTITY_CREATED)] + rows[1:], "names where one came"),
])
def test_a_record_that_cannot_tie_a_row_to_one_component_sends_nothing(world, transport, change, words):
    s = session(world, transport, through="read")
    rec = replace(s["second"].record, components=tuple(change(list(s["second"].record.components))))
    sent = len(world.sent)
    with pytest.raises(asv.AssemblyServiceError, match=words):
        asv.edit_request(s["mesh"], rec, world.document(), "gj-bad-record", extension=DEV)
    assert len(world.sent) == sent


def test_a_component_gone_by_name_is_refused_by_the_c_sharp_and_nothing_is_rebound(world, transport):
    s = session(world, transport, through="w")
    world.rename = {"P-1": "Pinion-1"}
    read = send(transport, asv.read_request(s["second"].record, world.document(), "gj-read-gone", extension=DEV))
    assert read.layer == LAYER_JOB and not read.ok and read.record == s["second"].record
    assert "find gear1" in read.partial.stopped_at


def test_two_occurrences_of_one_file_are_never_told_apart_by_name(world, transport):
    first = session(world, transport, through="p")["first"]
    world.parts["P-2"] = {"seed": "second P", "path": part("P"), "frame": world.parts["P-1"]["frame"]}
    box = ap.new_box(session_a(), LAYOUT)
    p = ap.place_plan(box, "P", part("P"))
    w = ap.place_plan(p.box, "W", part("W"), phase_to="P")
    landed = send(transport, asv.edit_request(w, first.record, world.document(), "gj-two", extension=DEV))
    rows = {c.handle: c for c in landed.record.components}
    assert landed.ok and rows["gear1"].identity is None and rows["layout"].identity     # gear1 is not bound here
    assert any("gear1 is still known by Name2 and file only" in n for n in landed.notes)


def test_two_occurrences_of_a_bound_file_with_no_identity_fail_the_landing(world, transport):
    s = session(world, transport, through="w")
    world.parts["W-2"] = {"seed": "second W", "path": part("W"), "frame": world.parts["W-1"]["frame"]}
    rec = replace(s["second"].record, components=tuple(replace(c, identity=None, source="", evidence="")
                                                       for c in s["second"].record.components))
    _, mesh = read_then_mesh(world, transport, s, rec, "gj-2w")
    landed = send(transport, asv.edit_request(mesh, rec, world.document(), "gj-mesh-2w", extension=DEV))
    assert not landed.ok and any("components of W.SLDPRT where the box placed 1" in p for p in landed.problems)
    assert landed.record.component("gear2").identity is None


def test_a_receipt_that_created_from_another_file_contradicts_the_job(world, transport):
    first = session(world, transport, through="p")["first"]
    world.created_override = lambda created: [dict(c, path=r"C:\Work\Other.SLDPRT") for c in created]
    box = ap.new_box(session_a(), LAYOUT)
    p = ap.place_plan(box, "P", part("P"))
    w = ap.place_plan(p.box, "W", part("W"), phase_to="P")
    landed = send(transport, asv.edit_request(w, first.record, world.document(), "gj-other", extension=DEV))
    assert not landed.ok and any("from W.SLDPRT" in p for p in landed.problems)
    assert landed.record == first.record


def test_an_edit_receipt_for_another_assembly_is_not_taken(world, transport):
    first = session(world, transport, through="p")["first"]
    w = ap.place_plan(ap.place_plan(ap.new_box(session_a(), LAYOUT), "P", part("P")).box, "W", part("W"),
                      phase_to="P")
    request = asv.edit_request(w, first.record, world.document(), "gj-other-doc", extension=DEV)
    world.doc = OTHER
    with pytest.raises(asv.AssemblyServiceError, match="not the box's assembly"):
        send(transport, request)


# -- failures keep what they left --------------------------------------------------------------------------------------


def test_a_failed_turn_test_keeps_everything_the_change_left(world, transport):
    world.turn_ok = False
    s = session(world, transport)
    m = s["meshed"]
    assert not m.ok and m.layer == LAYER_JOB and m.error_code == "extension_failed"
    assert m.record == s["second"].record                  # the mesh is not kept
    part_ = m.partial
    assert part_.stopped_at == "the turn test" and part_.created_mates == ("P meshes W",)
    assert part_.turn_test is not None and not part_.turn_test.ok and part_.turn_test.failures
    assert [n for _, n in part_.difference.created_mates] == ["P meshes W"]
    assert part_.retained_artifacts and part_.needs_cleanup and part_.change_id == m.change_id
    assert "turned the wrong way" in m.sentence()


def test_a_failed_build_is_left_for_cleanup_and_kept_nowhere(world, transport):
    world.fail = ("mate", "SolidWorks would not make the mate.")
    first = send(transport, asv.build_request(ap.place_plan(ap.new_box(session_a(), LAYOUT), "P", part("P")),
                                              "gj-failed-build", extension=DEV))
    assert not first.ok and first.record is None and first.layer == LAYER_JOB
    assert first.partial.created_components == ("Box_Layout-1", "P-1") and first.partial.needs_cleanup
    assert any("left open and unsaved" in n for n in first.notes)


def test_a_refusal_before_the_act_ran_nothing(world, transport):
    def refuse(record):
        world.sent.append(record["input"])
        return {"ok": False, "summary": "refused", "changeId": "c_" + record["id"][2:], "actDispatched": False,
                "outcome": "failed", "error": {"code": "preflight_failed", "message": "Supply an open assembly."}}
    transport._connector.__self__.outcome = refuse
    box = ap.new_box(session_a(), LAYOUT)
    landed = send(transport, asv.build_request(ap.place_plan(box, "P", part("P")), "gj-refused", extension=DEV))
    assert landed.layer == LAYER_SW_AGENT and not landed.ok and landed.error_code == "preflight_failed"
    assert landed.partial is not None and landed.partial.act_dispatched is False and not landed.partial.needs_cleanup
    assert "did not run" in landed.sentence()


def test_judged_readings_fail_a_clean_change(world, transport):
    first = session(world, transport, through="p")["first"]
    world.mate_status, world.constrained = findings.ADD_MATE_OVER_DEFINED, findings.COMPONENT_FULLY_DEFINED
    w = ap.place_plan(ap.place_plan(ap.new_box(session_a(), LAYOUT), "P", part("P")).box, "W", part("W"),
                      phase_to="P")
    landed = send(transport, asv.edit_request(w, first.record, world.document(), "gj-judged", extension=DEV))
    assert landed.layer == LAYER_CLEAN and not landed.ok and landed.record == first.record
    assert "The mate W on S2 Axis over-defines the assembly." in landed.problems
    assert "W cannot turn: SolidWorks reads it fully defined." in landed.problems


# -- the mirrored judgement is swbuild's ------------------------------------------------------------------------------


class FakeSw:
    def __init__(self, statuses, states, constrained):
        self.statuses, self.states, self.constrained = statuses, states, constrained

    def mate_status(self, name):
        return self.statuses.get(name)

    def mate_states(self):
        return [swbuild.MateState(name=s.name, code=s.code, warning=s.warning, suppressed=s.suppressed)
                for s in self.states]

    def constrained_status(self, handle):
        return self.constrained.get(handle)


CASES = [
    ({"A": 1, "B": 1}, [MateReading("A"), MateReading("B")], {"gear1": 2}),
    ({"A": 5, "B": None, "C": 7}, [MateReading("A"), MateReading("C", suppressed=True)], {"gear1": 3, "gear2": 4}),
    ({"A": 1}, [MateReading("A", code=12, warning=True), MateReading("U", code=3, warning=False)], {"g C carrier": 3}),
    ({"A": 1}, [MateReading("A", code=12, warning=True), MateReading("U", code=3, warning=True)], {"gear1": None}),
    ({}, [MateReading("X", code=1, warning=False)], {"gear1": 9}),
]


@pytest.mark.parametrize("statuses, states, constrained", CASES)
def test_the_mate_check_over_readings_is_swbuilds(statuses, states, constrained):
    sw = FakeSw(statuses, states, constrained)
    want, _ = swbuild._mate_problems(sw, list(statuses), True)
    assert asv.mate_problems(statuses, states) == want
    name = {"gear1": "P", "gear2": "W"}.get
    assert asv.free_to_turn(constrained, lambda h: name(h) or h) == \
        swbuild._free_to_turn(sw, list(constrained), lambda h: name(h) or h)


# -- refused by name: what the backend does not do yet --------------------------------------------------------------


def place_w_fields():
    w = ap.place_plan(ap.place_plan(ap.new_box(session_a(), LAYOUT), "P", part("P")).box, "W", part("W"),
                      phase_to="P")
    return w.job_fields()


COMPONENTS = {"layout": ("Box_Layout-1", LAYOUT), "gear1": ("P-1", part("P"))}


@pytest.mark.parametrize("change, words", [
    (lambda f: f.update(job="assembly.turn"), "assembly.turn"),
    (lambda f: f["plan"]["ops"][4].update(b="ext:hole1"), "comes with M3: AssemblyJobReader refuses any locator"),
    (lambda f: f.update(library={"name": "gear-generator"}), "no other key is read"),
    (lambda f: f["plan"]["ops"].append({"op": "Rebuild"}), "rebuilds once"),
    (lambda f: f["frames"].pop("gear2"), "carries no frame"),
    (lambda f: f.update(job="assembly.build"), "starts by making the assembly"),
    (lambda f: f["plan"]["ops"][0].update(path="/home/x/W.SLDPRT"), "not a Windows path"),
])
def test_what_the_c_sharp_reader_refuses_is_refused_before_sending(change, words):
    fields = place_w_fields()
    change(fields)
    with pytest.raises(asv.AssemblyServiceError, match=re.escape(words) if "(" in words else words):
        asv.assemble_job(fields, "gj-x", COMPONENTS)


def test_a_turn_test_against_the_assemblys_own_plane_waits_for_m3(world, transport):
    s = session(world, transport, through="read")
    fields = s["mesh"].job_fields()
    fields["turnTest"]["against"] = "asm:plane3"
    comps = {c.handle: (c.name, c.path) for c in s["second"].record.components}
    with pytest.raises(asv.AssemblyServiceError, match="not proven as a drive reference"):
        asv.assemble_job(fields, "gj-x", comps)


def test_a_build_carries_no_turn_test():
    p = ap.place_plan(ap.new_box(session_a(), LAYOUT), "P", part("P"))
    fields = p.job_fields()
    fields["turnTest"] = {"against": ap.LAYOUT_RIGHT_PLANE}
    with pytest.raises(asv.AssemblyServiceError, match="Kit.Assembly.Restoring"):
        asv.assemble_job(fields, "gj-x", {})


def test_interference_is_not_an_assembly_read(world, transport):
    s = session(world, transport, through="w")
    with pytest.raises(asv.AssemblyServiceError, match="experiment 6"):
        asv.read_request(s["second"].record, world.document(), "gj-x", interference=True, extension=DEV)


def test_a_mesh_that_closes_a_loop_sends_nothing(world, transport):
    s = session(world, transport, through="w")
    loop = replace(ap.mesh_plan(s["w"].box, "P", "W", read_frames={p.handle: p.frame
                                                                   for p in s["w"].box.placements}), job=None)
    with pytest.raises(asv.AssemblyServiceError, match="closes a loop"):
        asv.edit_request(loop, s["second"].record, world.document(), "gj-x", extension=DEV)


@pytest.mark.parametrize("described, words", [
    ({"documentRef": OTHER, "title": "Assem1", "path": "", "type": 2}, "not the box's assembly"),
    ({"documentRef": DOC, "title": "Part1", "path": "", "type": 1}, "not an assembly"),
    ({"documentRef": DOC, "title": "Assem1", "path": "", "type": 2, "visible": False}, "not visible"),
    (None, "describe its documentRef"),
])
def test_an_edit_or_read_needs_a_fresh_description_of_the_same_documentref(world, transport, described, words):
    s = session(world, transport, through="w")
    with pytest.raises(asv.AssemblyServiceError, match=words):
        asv.read_request(s["second"].record, described, "gj-x", extension=DEV)


def test_a_read_whose_document_is_another_is_not_taken(world, transport):
    s = session(world, transport, through="w")
    request = asv.read_request(s["second"].record, world.document(), "gj-read-other", extension=DEV)
    world.title = "Assem2"                 # the worker read another untitled assembly by the time it ran
    request = replace(request, route=asv.read_route("doc:Assem2", extension=DEV))
    with pytest.raises(asv.AssemblyServiceError, match="not of the box's assembly"):
        send(transport, request)


@pytest.mark.parametrize("paths, words", [
    ([LAYOUT, LAYOUT.lower()], "given twice"),
    ([r"C:\A\P.SLDPRT", r"D:\B\p.sldprt"], "share the title"),
    ([r"C:\Work\Box.SLDASM"], "not a saved part"),
    (["Work\\P.SLDPRT"], "not a fully qualified"),
    ([], "names the saved parts"),
])
def test_assembly_creation_inputs_follow_inspect_inputs(paths, words):
    with pytest.raises(asv.AssemblyServiceError, match=words):
        route = asv.AssemblyCreateRoute(entry="assembly.build", purpose="p", summary=("s",), extension=DEV,
                                        new_document="assembly", targets=tuple(paths))
        route.input({"job": "assembly.build"})


def test_creation_refuses_what_its_preflight_refuses():
    base_ = asv.build_route([LAYOUT, part("P")], extension=DEV)
    for change, words in ((dict(recovery_policy="verified-only"), "agent-managed"),
                          (dict(output_folder=r"C:\Out"), "no output folder"),
                          (dict(params={"preferences": ["swInputDimValOnCreate"]}), "no params")):
        with pytest.raises(asv.AssemblyServiceError, match=words):
            replace(base_, **change).input({"job": "x"})


@pytest.mark.parametrize("params, words", [
    ({"preserveExisting": True, "discardUnsaved": True}, "discardUnsaved"),
    ({"preserveExisting": True, "expectNoNetChange": True}, "expectNoNetChange"),
    ({"mayChange": []}, "preserveExisting"),
    ({"preserveExisting": True, "mayChange": [ident("x", doc=OTHER)]}, "not bound to the assembly"),
])
def test_an_edit_sends_only_preservation_params(params, words):
    with pytest.raises(asv.AssemblyServiceError, match=words):
        asv.edit_route(DOC, [], params, extension=DEV)


def test_a_read_route_refuses_a_documentref():
    with pytest.raises(asv.AssemblyServiceError, match="refuses a documentRef as a read target"):
        asv.read_route(DOC, extension=DEV)
    assert asv.read_route("doc:Assem1", extension=DEV).input({"job": "x"})["targets"] == ["doc:Assem1"]


def test_the_turn_report_is_read_strictly():
    good = {"drive": "P", "plannedStartDeg": 90.0, "stepDeg": 30.0, "driveSenseMeasured": True, "left": [],
            "trouble": [], "ok": True, "failures": []}
    assert asv.turn_report(good).ok
    with pytest.raises(asv.AssemblyServiceError, match="ok is true with 1 failure"):
        asv.turn_report(dict(good, failures=["x"]))
    with pytest.raises(asv.AssemblyServiceError, match="names extra"):
        asv.turn_report(dict(good, extra=1))


def test_the_ring_mesh_job_is_the_c_sharp_fixture_too(world, transport):
    spec = ring_session()
    box = ap.new_box(replace(spec, meshes=()), LAYOUT)
    first = ap.place_plan(box, "Ring", part("Ring"))
    built = send(transport, asv.build_request(first, "gj-ring-p", extension=DEV))
    second = ap.place_plan(first.box, "Pin", part("Pin"), phase_to="Ring")
    placed = send(transport, asv.edit_request(second, built.record, world.document(), "gj-ring-w", extension=DEV))
    mesh = ap.mesh_plan(second.box, "Ring", "Pin", read_frames={p.handle: p.frame for p in second.box.placements})
    request = asv.edit_request(mesh, placed.record, world.document(), "gj-m2-ring-mesh", extension=DEV)
    assert dict(request.job) == fixture("ring_mesh.job.json")


# -- held to the C# and SDK sources --------------------------------------------------------------------------------


def _cs(path):
    full = CSHARP / path
    if not full.exists():
        pytest.skip(f"{path} is not in this checkout")
    return full.read_text(encoding="utf-8")


def _list(text, name):
    match = re.search(rf"{name}\s*=\s*\[([^\]]*)\]", text, re.S)
    return tuple(re.findall(r'"([^"]+)"', match.group(1)))


def test_the_job_keys_are_the_c_sharp_readers():
    reader = _cs("GearGenerator.Assembly/AssemblyJobReader.cs")
    assert _list(reader, "RequiredKeys") == asv.JOB_KEYS
    assert _list(reader, "OptionalKeys") == asv.JOB_OPTIONAL_KEYS
    assert _list(reader, "LibraryKeys") == tuple(asv.LIBRARY)
    assert _list(reader, "TestHookKeys") == asv.TEST_HOOK_KEYS
    needed = reader.split("public static IReadOnlyList<string> NeededBindings")[1].split("private static void")[0]
    for piece in ("case PlaceOp place:", "case FixOp fix:", "case UnfixOp unfix:", "case MateOp mate:",
                  'mate.MateKind == "lock"', "reference.Kind != MateRefKind.AssemblyPlane", "foreach (var handle in "
                  "frameHandles)", "turnTest.Handles", "turnTest.Against.Kind != MateRefKind.AssemblyPlane",
                  "!inserted.Contains(handle)"):
        assert piece in needed, piece
    assert 'GeneratedRegex(@"^(?:[A-Za-z]:\\\\|\\\\\\\\[^\\\\]+\\\\[^\\\\]+\\\\)"' in reader
    assert asv._WINDOWS_PATH.pattern == r"^(?:[A-Za-z]:\\|\\\\[^\\]+\\[^\\]+\\)"


def test_the_readings_and_turn_report_are_what_the_c_sharp_writes():
    run = _cs("GearGenerator.Assembly/TurnTestRun.cs")
    initial = run.split("var report = new JsonObject")[1].split("};")[0]
    written = set(re.findall(r'\["(\w+)"\] = ', initial)) | set(re.findall(r'report\["(\w+)"\] = ', run))
    assert written == set(asv.TURN_REPORT_KEYS) | set(asv.TURN_REPORT_OPTIONAL)
    assert set(re.findall(r'\["(\w+)"\] = ', run.split('report["interrupted"] = new JsonObject')[1].split("};")[0])) \
        == {"type", "message"}
    puts = re.findall(r"PutBack\.Add\(new JsonObject \{([^}]*)\}", run)
    assert sorted(tuple(re.findall(r'\["(\w+)"\]', p)) for p in puts) == sorted([asv.PUT_BACK_KEYS,
                                                                                asv.PUT_BACK_FAILED_KEYS])
    gear = run.split("gears.Add(new JsonObject")[1].split("});")[0]
    assert tuple(re.findall(r'\["(\w+)"\] = ', gear)) == asv.TURN_GEAR_KEYS
    build = _cs("GearGenerator.Assembly/AssemblyBuild.cs")
    assert set(re.findall(r'result\.Read\["(\w+)"\]', build)) == set(asv.READ_KEYS_EDIT)
    read = _cs("GearGenerator.Assembly/AssemblyRead.cs")
    assert set(re.findall(r'result\.Read\["(\w+)"\]', read)) == set(asv.READ_KEYS_READ)
    occurrence = read.split("occurrences.Add(new JsonObject")[1].split("});")[0]
    assert tuple(re.findall(r'\["(\w+)"\]', occurrence)) == asv.OCCURRENCE_READ_KEYS


def _sdk(path):
    full = SDK / path
    if not full.exists():
        pytest.skip(f"SW-Agent's {path} is not checked out at {SDK}")
    return full.read_text(encoding="utf-8")


def test_the_routes_are_what_sw_agent_takes():
    bind = _sdk("src/SwAgent.Bridge/Mcp/AgentWriteArguments.cs")
    assert "Only assembly creation accepts saved part targets." in bind
    assert 'create != "assembly" && targets.Length != 0' in bind
    assert 'target.StartsWith("document:", StringComparison.Ordinal)' in bind       # a write takes a documentRef
    edit = _sdk("src/SwAgent.Host/Jobs/AgentAssemblyEditPreflight.cs")
    assert "InspectInputs(request.Targets.Skip(1)" in edit
    assert 'request.RecoveryPolicy != "agent-managed" || request.OutputFolder is not null' in edit
    for key in ("preserveExisting", "expectNoNetChange", "discardUnsaved", "mayChange", "transformTolerance"):
        assert f'"{key}"' in edit
    create = _sdk("src/SwAgent.Host/Jobs/AgentAssemblyCreate.cs")
    assert "request.OutputFolder is not null" in create and "request.ActiveConfiguration is not null" in create
    assert "!stems.Add(stem)" in create and "!paths.Add(path)" in create
    snippet = _sdk("src/SwAgent.Core/Ipc/SnippetRequest.cs")
    assert '".sldprt", ".sldasm", ".slddrw"' in snippet and 'StartsWith("doc:"' in snippet   # no document: read


def test_only_the_live_edit_publishes_identities():
    act = _sdk("src/SwAgent.Host/Jobs/AgentWriteAct.cs")
    create = act.split("JsonObject CreateCore()")[1].split("JsonObject Edit()")[0]
    assert '["openedComponentInputs"]' in create and "occurrences" not in create
    edit = _sdk("src/SwAgent.Host/Jobs/AgentWriteAct.Assembly.cs")
    assert "occurrences = after.Components.Select(item => AssemblyObjectReference.Publish(" in edit
    assert "published.Created" in edit


def test_assembly_jobs_go_only_to_the_extensions_whose_manifest_declares_them():
    dev = json.loads(_cs("GearGenerator.Assembly.DevBundle/extension.json"))
    production = json.loads(_cs("GearGenerator.Worker/extension.json"))
    for manifest in (dev, production):
        declared = {e["name"] for e in manifest["worker"]["entries"]}
        assert (manifest["id"] in asv.ASSEMBLY_EXTENSIONS) == (set(asv.ENTRIES) <= declared), manifest["id"]
    assert dev["id"] == asv.DEV_EXTENSION and asv.ASSEMBLY_EXTENSIONS == asv.TEST_HOOK_EXTENSIONS == (dev["id"],)
    entries = _cs("GearGenerator.Assembly.DevBundle/DevEntries.cs")       # the development entries take the hooks
    assert sum(f"Run(ctx, AssemblyFindings.Job{e}, allowTestHooks: true)" in entries
               for e in ("AssemblyBuild", "AssemblyEdit", "AssemblyRead")) == 3
    if not set(asv.ENTRIES) <= {e["name"] for e in production["worker"]["entries"]}:
        assert "declares only part.build and part.read" in asv.UNSUPPORTED["manifest"]


def test_the_module_imports_no_solidworks_module():
    code = ("import sys; import gear_generator.jobs.assembly_service; "
            "bad = sorted(m for m in sys.modules if m.split('.')[0] in ('pythoncom', 'win32com', 'pywintypes') "
            "or m in ('gear_generator.swcom', 'gear_generator.swbuild')); print(bad); sys.exit(1 if bad else 0)")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT,
                         env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
    assert run.returncode == 0, run.stdout + run.stderr


# -- the development bundle's wrong-Flip hook, the C#'s last-resort receipt, a failure SW-Agent finds after the act ---


@pytest.mark.parametrize("extension", [service.DEFAULT_EXTENSION, "gear-generator-m2-dev2", "Gear-Generator-M2-Dev",
                                       " gear-generator-m2-dev", "", None])
def test_every_assembly_route_and_request_refuses_any_other_extension(world, transport, extension):
    s = session(world, transport, through="read")
    sent = len(world.sent)
    rec = s["second"].record
    for make in (lambda: asv.build_route([LAYOUT, part("P")], extension=extension),
                 lambda: asv.edit_route(DOC, [], {"preserveExisting": True, "mayChange": []}, extension=extension),
                 lambda: asv.read_route("doc:Assem1", extension=extension),
                 lambda: asv.build_request(s["p"], "gj-x", extension=extension),
                 lambda: asv.edit_request(s["mesh"], rec, world.document(), "gj-x", extension=extension),
                 lambda: asv.read_request(rec, world.document(), "gj-x", extension=extension)):
        with pytest.raises(asv.AssemblyServiceError, match="declares no assembly entry"):
            make()
    # A request made right and then pointed elsewhere is refused when its input is made, as is a plain route.
    request = asv.read_request(rec, world.document(), "gj-x", extension=DEV)
    with pytest.raises(asv.AssemblyServiceError, match="declares no assembly entry"):
        replace(request, route=replace(request.route, extension=extension)).input()
    plain = service.ExtensionRoute(entry=asv.ENTRY_READ, purpose="p", summary=("s",), extension=DEV,
                                   effects="read-only", new_document=None, targets=("doc:Assem1",),
                                   write_contract=None, recovery_policy=None)
    with pytest.raises(asv.AssemblyServiceError, match="goes by an assembly route"):
        replace(request, route=plain).input()
    assert len(world.sent) == sent


def test_the_extension_is_always_named():
    with pytest.raises(TypeError, match="extension"):
        asv.build_route([LAYOUT, part("P")])
    with pytest.raises(TypeError, match="extension"):
        asv.build_request(ap.place_plan(ap.new_box(session_a(), LAYOUT), "P", part("P")), "gj-x")


def test_the_wrong_flip_hook_goes_only_to_the_development_bundle(world, transport, monkeypatch):
    s = session(world, transport, through="read")
    rec = s["second"].record
    request = asv.edit_request(s["mesh"], rec, world.document(), "gj-hook", test_hooks=["P meshes W"],
                               extension=DEV)
    assert request.job["testHooks"] == {"wrongFlip": ["P meshes W"]}
    assert request.input()["extension"] == DEV
    assert any(n.startswith("TEST HOOK") for n in request.notes)
    for hooks, words in ((["Nope"], "no gear mate this job makes"), ([], "names no gear mate"),
                         (["P meshes W", "P meshes W"], "twice")):
        with pytest.raises(asv.AssemblyServiceError, match=words):
            asv.edit_request(s["mesh"], rec, world.document(), "gj-hook", test_hooks=hooks, extension=DEV)
    no_test = ap.mesh_plan(s["w"].box, "P", "W", read_frames=s["read"].read_frames(s["w"].box), turn_test=False)
    with pytest.raises(asv.AssemblyServiceError, match="whose turn test must catch it"):
        asv.edit_request(no_test, rec, world.document(), "gj-hook", test_hooks=["P meshes W"], extension=DEV)
    # Were the production manifest to declare the assembly entries, its entries would still refuse the hooks.
    monkeypatch.setattr(asv, "ASSEMBLY_EXTENSIONS", (DEV, service.DEFAULT_EXTENSION))
    plain = asv.edit_request(s["mesh"], rec, world.document(), "gj-plain", extension=service.DEFAULT_EXTENSION)
    assert "testHooks" not in plain.job
    with pytest.raises(asv.AssemblyServiceError, match="only the development bundle's entries take"):
        asv.edit_request(s["mesh"], rec, world.document(), "gj-hook", test_hooks=["P meshes W"],
                         extension=service.DEFAULT_EXTENSION)
    with pytest.raises(asv.AssemblyServiceError, match="only the development bundle's entries take"):
        replace(request, route=replace(request.route, extension=service.DEFAULT_EXTENSION)).input()


def test_a_hooked_job_that_comes_back_clean_is_not_taken(world, transport):
    s = session(world, transport, through="read")
    request = asv.edit_request(s["mesh"], s["second"].record, world.document(), "gj-hook-clean",
                               test_hooks=["P meshes W"], extension=DEV)
    landed = send(transport, request)                      # the fake applies no hook, so the mesh turns right
    assert not landed.ok and any("a job with a hook never succeeds" in p for p in landed.problems)
    assert landed.record == s["second"].record and landed.made is not None


def last_resort(result, names=50, text=200):
    """``ResultFit.Receipt`` (csharp/GearGenerator.Assembly/ResultFit.cs), key for key and in its order: what a failed
    result too large for SW-Agent's inline limit is cut to at last, ``Make(names, text)``. The fake's names are short,
    so ``Clip`` leaves them whole."""
    created = result["created"]
    assert all(len(n) <= text for k in ("documents", "components", "mates") for n in created[k])
    return {"schema": result["schema"], "job": result["job"], "requestKey": result["requestKey"], "ok": False,
            "library": result["library"], "failuresCount": len(result["failures"]),
            "failures": [[f[0], f[1]] for f in result["failures"][:3]], "stoppedAt": result["stoppedAt"],
            "created": {k: created[k][:names] for k in ("documents", "components", "mates")},
            "createdCounts": {k: len(created[k]) for k in ("documents", "components", "mates")},
            "left": result["left"],
            "notCarried": {"receipt": "everything but the failures, where it stopped and what was created: the result "
                                      "was too large for SW-Agent's inline failure limit"}}


def failed_build_cut_to(world, transport, key, cut, *, extra_components=0):
    """A build that fails at its mate, its result replaced by ``cut(result)`` as the C# would send it."""
    world.fail = ("mate", "SolidWorks would not make the mate.")
    outcome = world.outcome
    bridge = transport._connector.__self__

    def answer(record):
        whole = outcome(record)
        whole["extensionResult"]["created"]["components"] += [f"Extra-{i}" for i in range(extra_components)]
        whole["extensionResult"] = cut(whole["extensionResult"])
        return whole
    bridge.outcome = answer
    return send(transport, asv.build_request(ap.place_plan(ap.new_box(session_a(), LAYOUT), "P", part("P")), key,
                                             extension=DEV))


def test_the_c_sharp_last_resort_receipt_is_read_and_its_counts_kept(world, transport):
    landed = failed_build_cut_to(world, transport, "gj-cut", lambda r: last_resort(r, names=5, text=32),
                                 extra_components=8)
    assert landed.layer == LAYER_JOB and not landed.ok and landed.record is None and landed.result is not None
    p = landed.partial
    assert p.stopped_at.startswith("mate") and p.failures and p.retained_artifacts and p.needs_cleanup
    assert p.created_components == ("Box_Layout-1", "P-1", "Extra-0", "Extra-1", "Extra-2")
    assert p.created_counts == {"documents": 1, "components": 10, "mates": 0} and not p.created_complete
    assert p.created_documents == ("Assem1",) and p.result_cut
    assert any("The job created 10 components, of which 5 are named" in n for n in landed.notes)
    assert any("does not carry: receipt" in n for n in landed.notes)
    assert any("clipped" in n for n in landed.notes)
    assert landed.sentence()


def test_a_whole_last_resort_receipt_says_its_lists_are_whole(world, transport):
    landed = failed_build_cut_to(world, transport, "gj-cut-whole", last_resort)
    p = landed.partial
    assert p.created_counts == {"documents": 1, "components": 2, "mates": 0} and p.created_complete
    assert p.created_components == ("Box_Layout-1", "P-1") and not landed.problems
    assert not any("of which" in n for n in landed.notes)


def test_created_counts_that_contradict_the_names_are_not_kept(world, transport):
    def fewer(result):
        cut = last_resort(result)
        cut["createdCounts"]["components"] = 1
        return cut
    landed = failed_build_cut_to(world, transport, "gj-cut-fewer", fewer)
    assert landed.partial.created_counts == {} and landed.partial.created_components == ("Box_Layout-1", "P-1")
    assert any("contradicts itself" in p for p in landed.problems) and landed.partial.needs_cleanup


def test_an_unreadable_failure_lands_raw_with_its_counts(world, transport):
    def unreadable(result):
        cut = last_resort(result, names=1)
        cut["failuresCount"] = 0                            # below the failures it lists: jobs.result refuses it
        return cut
    landed = failed_build_cut_to(world, transport, "gj-cut-raw", unreadable)
    assert landed.layer == LAYER_JOB and landed.result is None and not landed.ok
    p = landed.partial
    assert p.raw["createdCounts"] == {"documents": 1, "components": 2, "mates": 0}
    assert p.created_counts == {"documents": 1, "components": 2, "mates": 0} and not p.created_complete
    assert p.created_components == ("Box_Layout-1",) and p.result_cut and p.needs_cleanup
    assert any("could not be read whole" in n for n in landed.notes)
    assert any("The job created 2 components, of which 1 is named" in n for n in landed.notes)
    assert landed.sentence().startswith("The job stopped at mate")


def test_a_clean_result_carrying_a_cut_failures_counts_is_not_taken(world, transport):
    first = session(world, transport, through="p")["first"]
    outcome = world.outcome
    bridge = transport._connector.__self__

    def counted(record):
        answer = outcome(record)
        answer["result"]["createdCounts"] = {"documents": 0, "components": 1, "mates": 2}
        return answer
    bridge.outcome = counted
    w = ap.place_plan(ap.place_plan(ap.new_box(session_a(), LAYOUT), "P", part("P")).box, "W", part("W"),
                      phase_to="P")
    landed = send(transport, asv.edit_request(w, first.record, world.document(), "gj-counted", extension=DEV))
    assert not landed.ok and any("createdCounts" in p for p in landed.problems) and landed.record == first.record


def test_a_clean_answer_that_cannot_be_read_is_never_taken(world, transport):
    outcome = world.outcome
    bridge = transport._connector.__self__

    def bad(record):
        answer = outcome(record)
        answer["result"]["ok"] = False             # contradicts SW-Agent's ok
        return answer
    bridge.outcome = bad
    with pytest.raises(asv.AssemblyServiceError, match="cannot be taken"):
        send(transport, asv.build_request(ap.place_plan(ap.new_box(session_a(), LAYOUT), "P", part("P")), "gj-bad",
                                          extension=DEV))


def test_an_edit_sw_agent_fails_after_its_act_says_what_moved(world, transport):
    s = session(world, transport, through="read")
    world.parts["Cover-1"] = {"seed": "cover", "path": r"C:\Work\Cover.SLDPRT", "frame": world.parts["P-1"]["frame"]}
    outcome = world.outcome
    bridge = transport._connector.__self__

    def moved(record):
        answer = outcome(record)
        cover = world.occurrence("Cover-1")
        after = dict(cover, transform=cover["transform"][:9] + [0.01, 0.0, 0.0] + cover["transform"][12:])
        difference = {"created": answer["created"], "removed": {"components": [], "mates": []},
                      "changedComponents": [], "changedMates": [], "moved": [{"before": cover, "after": after}],
                      "equationsChanged": False, "featuresChanged": None, "configurationsChanged": False}
        return {"ok": False, "summary": "failed", "changeId": answer["changeId"], "actDispatched": True,
                "outcome": "partial", "error": {"code": "verify_failed", "message": "The live assembly edit did not "
                                                "preserve the protected existing state; see the recorded differences."},
                "retainedArtifacts": [{"artifactRef": "artifact:" + "c" * 32, "detail": "mate"}],
                "findings": [{"kind": "assemblyDifference", "path": "", "detail": json.dumps(difference)}]}
    bridge.outcome = moved
    landed = send(transport, asv.edit_request(s["mesh"], s["second"].record, world.document(), "gj-moved",
                                              extension=DEV))
    assert landed.layer == LAYER_SW_AGENT and not landed.ok and landed.record == s["second"].record
    assert any("Cover-1 moved and was not let move" in p for p in landed.problems)
    assert [n for _, n in landed.partial.difference.created_mates] == ["P meshes W"]
    assert landed.partial.act_dispatched is True and landed.partial.needs_cleanup
    assert "after it reached SolidWorks" in landed.sentence()


def test_the_turn_report_keeps_its_put_back_trace_and_interruption():
    report = asv.turn_report({"drive": "P", "plannedStartDeg": 90.0, "stepDeg": 30.0, "driveSenseMeasured": True,
                              "interrupted": {"type": "COMException", "message": "lost"},
                              "left": ["the drive mate Turn Test Drive P"], "trouble": ["x"],
                              "putBack": [{"step": "set the drive back", "ok": True},
                                          {"step": "delete the drive mate", "ok": False, "type": "COMException",
                                           "error": "refused"}],
                              "ok": False, "failures": ["The turn test was interrupted."]})
    assert report.put_back_failed == ("delete the drive mate: refused",) and report.interrupted["type"] == "COMException"
    with pytest.raises(asv.AssemblyServiceError, match="putBack"):
        asv.turn_report({"drive": "P", "plannedStartDeg": 90.0, "stepDeg": 30.0, "driveSenseMeasured": True,
                         "left": [], "trouble": [], "putBack": [{"step": "x", "ok": False}], "ok": True,
                         "failures": []})
