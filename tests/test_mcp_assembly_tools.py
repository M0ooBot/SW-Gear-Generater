"""The assembly tools (PLAN-MCP §1.2, M5 over M2 and M3's plans): gear_assembly, gear_place, gear_mesh and
gear_selection through the production ServiceTransport, against the live tools' fake SW-Agent bridge
(``test_mcp_live_bridge.LiveBridge``) with ``test_jobs_assembly_service.World`` answering the assembly jobs as the C#
library and SW-Agent's routes write them, and the locator read's contract answering the selection.

What is held here: an assembly tool is listed only when the capabilities record qualifies a step of its, and every
combination no evidence covers is refused by name with nothing sent; session A of §1.4 runs end to end over the fake
(layout part, saves, assembly creation, a live edit, the read, the mesh with its turn test) and every job is the one
``jobs.assembly_service`` makes; a change that fails keeps the box as it was and a failed edit is given to SW-Agent's
cleanup at once, pending on the user's tray answer; a job not finished is pending, never done, and lands when polled;
an assembly SW-Agent no longer finds is gone, nothing guessed. No SolidWorks, no COM.
"""

from __future__ import annotations

import copy
import json
import math
import ntpath
import os
import re

import pytest

from test_jobs_assembly_plan import TURNED
from test_jobs_assembly_service import DOC, World
from test_mcp_live_bridge import GRANT, RECORDED_BUILD, LiveBridge, factory
from test_mcp_live_tools import windows
from test_workbook_gearbox import SETTLED

from gear_generator import findings
from gear_generator.jobs import assembly_service as asv
from gear_generator.mcp import live_assembly, live_assembly_schemas, live_config, live_server, live_state, schemas
from gear_generator.mcp import server, tools
from gear_generator.workbook import layout

CONTRACT_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "jobs", "locators", "contract.json")
ALL_ENTRIES = ["part.build", "part.read", "assembly.build", "assembly.edit", "assembly.read", "assembly.locators"]
EVIDENCE = "probe/results/csharp/m2/session-a (test)"
SHAFTS = [{"id": "S1", "pointMm": [0, 0, 0], "axis": "Z+"}, {"id": "S2", "pointMm": [60, 0, 0], "axis": "Z+"}]
P = {"id": "P", "module": 1.5, "teeth": 20, "faceWidthMm": 10, "boreMm": 5}
W = dict(P, id="W", teeth=60)


@pytest.fixture(autouse=True)
def settled_findings(monkeypatch):
    for name, value in {**SETTLED, **TURNED}.items():
        monkeypatch.setattr(findings, name, value)


def steps(**overrides):
    """Every assembly step qualified, each as ``overrides`` says (None leaves a step out)."""
    out = {"layout": {}, "create": {"holds": ["turning", "fixed"]}, "place": {"holds": ["turning", "fixed"]},
           "read": {}, "mesh": {"meshes": ["parallel", "ring", "bevel"], "turnTest": ["on", "off"]}, "selection": {}}
    out.update(overrides)
    return [{"step": k, "revisions": ["34.1.1"], "evidence": EVIDENCE, **v} for k, v in out.items() if v is not None]


def caps(assemblies=None, entries=ALL_ENTRIES, extension=asv.DEV_EXTENSION):
    """A capabilities record; ``extension`` the one its service names (``service.extension``): by default the
    development bundle, the only manifest that declares the assembly entries."""
    part = {"form": "spur", "flanks": ["involute"], "options": ["bore", "printed"], "revisions": ["34.0.0"],
            "evidence": "probe/results/csharp/m1/spur (test)"}
    record = {"schema": live_config.SCHEMA, "schemaVersion": 1, "parts": [part],
              "assemblies": steps() if assemblies is None else assemblies, "workerEntries": entries}
    if extension is not None:
        record["service"] = {"extension": extension}
    return live_config.parse(record, "test record")


# The recorded clean part.build's feature tree (fixtures/mcp_live, SolidWorks 2026 SP0) up to and including the
# template's Origin: the folders, the material and the three base planes every default-template part starts with.
def _through_origin(rows):
    return [list(r) for r in rows[:[r[1] for r in rows].index("OriginProfileFeature") + 1]]


TEMPLATE_TREE = _through_origin(RECORDED_BUILD["read"]["features"])
TEMPLATE_STATES = _through_origin(RECORDED_BUILD["read"]["featureStates"])
MADE_TYPES = {"RefPlane": "RefPlane", "RefPlaneNormal": "RefPlane", "Axis": "RefAxis", "LineAxis": "RefAxis"}


def layout_read_back(result, job):
    """A clean layout part.build's result as the C# part worker writes it (Readings.Take, PartBuild.Kept): the
    template's tree then each plane and axis the plan made, [name, GetTypeName2] (a LineAxis's 3D sketch before its
    axis); the names kept, in op order; the solid body count 0; and no volume, the reading that would not read
    (CreateMassProperty gives nothing back for a part with no solid body) named in readErrors."""
    made, done, tree, states = [], [], [list(f) for f in TEMPLATE_TREE], [list(s) for s in TEMPLATE_STATES]
    for op in job["plan"]["ops"]:
        kind = MADE_TYPES.get(op["op"])
        if kind is None:
            continue
        if op["op"] == "LineAxis":
            sketch = op["name"].replace(" Axis", " Line")
            tree.append([sketch, "3DProfileFeature"])
            states.append([sketch, "3DProfileFeature", 0, False])
        tree.append([op["name"], kind])
        states.append([op["name"], kind, 0, False])
        made.append(op["name"])
        done.append(f"{'plane' if kind == 'RefPlane' else 'axis'} {op['name']}")
    result["features"] = list(made)
    result["created"]["features"] = list(made)
    result["dimensions"] = {d: d for d in (f"Offset@{op['name']}" for op in job["plan"]["ops"]
                                           if op["op"] == "RefPlane")}
    result["checks"], result["manual"] = [], []
    result["done"] = result["done"][:1] + done + ["rebuild"]
    read = result["read"]
    read.update(features=tree, featureStates=states, featureErrors=[], sketches={}, bodies=0, rebuildStatus=0,
                equations=[[f"\"{n}\" = {v!r}", v] for n, v in read["globals"].items()])
    read.pop("volumeMm3", None)
    result["readErrors"] = {"volumeMm3": "CreateMassProperty gave nothing back."}


class WorkerWorld(World):
    """``test_jobs_assembly_service.World`` answering as the C# assembly worker writes, where the shared fake is
    looser: an ``assembly.read`` carries every mate's state (``AssemblyRead.Run``: ``result.Mates`` is
    ``MateStates()``) and each occurrence's ``IsFixed`` (the layout part is fixed), its done lines are the reader's,
    and every result carries ``AssemblyEntries.Decorate``'s fields (the development bundle). ``cleanup(change)``
    removes what that change created, as SW-Agent's live-edit cleanup does, moving nothing back."""

    def run(self, data, change_id):
        if data["job"].get("locators"):
            data = copy.deepcopy(data)
            for op in data["job"]["plan"]["ops"]:
                if op["op"] == "Mate" and op["id"] in self.mates:
                    op["id"] = f"Mate{len(self.mates) + 1}-{op['id']}"
        result = super().run(data, change_id)
        job = data["job"]
        if job["job"] == asv.ENTRY_READ and result["ok"]:
            for handle, binding in job["components"].items():
                if binding.get("identity") and binding["identity"] != self.occurrence(binding["name"])["identity"]:
                    result.update(ok=False, failures=[[f"find {handle}", "The name does not match the recorded occurrence."]],
                                  stoppedAt=f"find {handle}")
                    break
        if job["job"] == asv.ENTRY_READ and result["ok"]:
            occurrences = result["read"]["occurrences"]
            for o in occurrences:
                o["fixed"] = ntpath.basename(o["path"]).lower().endswith(layout.LAYOUT_SUFFIX.lower() + ".sldprt")
            result["mates"] = [{"name": n, "code": 0, "warning": False, "suppressed": False} for n in self.mates]
            result["done"] = [f"assembly {self.title}", f"read {len(job['components'])} named component(s), "
                                                        f"{len(occurrences)} occurrence(s), {len(self.mates)} mate(s)"]
        result["library"] = dict(result["library"], form="library", assembly="GearGenerator.Assembly.DevBundle",
                                 bundle="development", jobs="GearGenerator.Jobs", jobsVersion="0.4.0")
        result["entry"] = job["job"]
        result["kitProblems"] = []
        result["callLog"] = {"format": 1, "complete": True, "entries": []}
        result["timing"] = {"jobMs": 1.0}
        return result

    def cleanup(self, change):
        for name in [n for n, p in self.parts.items() if p["seed"].endswith("@" + change)]:
            del self.parts[name]
        for name in [n for n, seed in self.mates.items() if seed.endswith("@" + change)]:
            del self.mates[name]


class Rig:
    """A live server with the fake bridge, the World behind its assembly jobs, and the grant held."""

    def __init__(self, tmp_path, capabilities=None):
        self.bridge = LiveBridge()
        self.world = WorkerWorld()
        self.cleanup_answer = None                # a cleanup's outcome other than done, when set
        self.tmp = tmp_path
        self.selection = None                     # a selection read's result, when one is answered
        self.layout_edit = None                   # changes the layout part's read-back, when set
        self.edit_outcome = None                  # answers an assembly.edit in the World's place, when set
        self.cleanups = []
        self.bridge.outcomes["runExtensionJob"] = self.extension_job
        self.bridge.outcomes["describeDocument"] = self.describe
        self.bridge.outcomes["cleanupChange"] = self.cleanup
        self.bridge.result_edit = self.layout_result
        self.session = tools.Session(local=windows(tmp_path))
        self.srv = live_server.make(caps() if capabilities is None else capabilities, factory(self.bridge),
                                    session=self.session)
        self.ids = 0
        assert "result" in self.request("initialize", {"protocolVersion": "2025-06-18"})
        assert self.call("gear_box", {"action": "grant", "grant": GRANT, "minutes": 10})["ok"]

    # -- the fake's answers

    def extension_job(self, record):
        entry = record["input"]["entry"]
        if entry == "part.build":
            return self.bridge.outcome_runExtensionJob(record)
        if entry == "assembly.locators":
            return self.locators(record)
        if self.edit_outcome is not None and entry == "assembly.edit":
            return self.edit_outcome(record)
        return self.world.outcome(record)

    def layout_result(self, result):
        if result["kind"] != "layout":
            return
        job = next(d["job"] for op, _, d in self.bridge.submitted
                   if op == "runExtensionJob" and d["job"].get("requestKey") == result["requestKey"])
        layout_read_back(result, job)
        if self.layout_edit is not None:
            self.layout_edit(result)

    def describe(self, record):
        target = record["input"]["target"]
        if target == self.world.doc:
            return {"ok": True, "summary": "open", **self.world.document()}
        return self.bridge.outcome_describeDocument(record)

    def cleanup(self, record):
        data = record["input"]
        self.cleanups.append(data)
        assert len(data["artifactRefs"]) == 1, "a live-edit cleanup takes exactly one artifactRef"
        if self.cleanup_answer is not None:
            return dict(self.cleanup_answer, changeId="c_" + record["id"][2:])
        self.world.cleanup(data["changeId"])
        return {"ok": True, "summary": "Removed the created assembly objects.", "changeId": "c_" + record["id"][2:],
                "route": "live-assembly-edit-cleanup", "outcome": "success",
                "artifacts": [{"artifactRef": a, "disposition": "removed"} for a in data["artifactRefs"]],
                "removed": ["P meshes W"], "retained": []}

    def locators(self, record):
        data = record["input"]
        assert data["effects"] == "read-only" and "writeContract" not in data
        result = copy.deepcopy(self.selection)
        result["requestKey"] = data["job"]["requestKey"]
        return {"ok": True, "summary": "Read.", "value": result}

    # -- the client

    def request(self, method, params=None):
        self.ids += 1
        return self.srv.handle({"jsonrpc": "2.0", "id": self.ids, "method": method, "params": params or {}})

    def call(self, name, arguments=None):
        answer = self.request("tools/call", {"name": name, "arguments": arguments or {}})
        assert GRANT not in json.dumps(answer).lower()
        if "error" in answer:
            return answer
        return answer["result"]["structuredContent"]

    def folder(self, path="C:\\Work"):
        os.makedirs(windows(self.tmp)(path), exist_ok=True)
        return path

    def sent(self, operation=None, entry=None):
        return [data for op, _, data in self.bridge.submitted
                if operation in (None, op) and (entry is None or data.get("entry") == entry)]

    def through(self, last):
        """Session A (§1.4) up to and including ``last``: assembly, layout save, P and W made and saved, place P,
        place W, mesh."""
        order = ["assembly", "save-layout", "gears", "place-p", "place-w", "mesh"]
        out = {}
        for step in order[:order.index(last) + 1]:
            if step == "assembly":
                out[step] = self.call("gear_assembly", {"action": "new", "shafts": SHAFTS})
            elif step == "save-layout":
                out[step] = self.call("gear_save", {"gears": ["layout"], "folder": self.folder()})
            elif step == "gears":
                out[step] = [self.call("gear_make", P), self.call("gear_make", W),
                             self.call("gear_save", {"gears": ["P", "W"]})]
            elif step == "place-p":
                out[step] = self.call("gear_place", {"gear": "P", "onShaft": "S1", "atMm": 0})
            elif step == "place-w":
                out[step] = self.call("gear_place", {"gear": "W", "onShaft": "S2", "atMm": 0, "phaseTo": "P"})
            else:
                out[step] = self.call("gear_mesh", {"a": "P", "b": "W"})
            answer = out[step]
            for one in answer if isinstance(answer, list) else [answer]:
                assert one.get("ok"), (step, one)
        return out


def state(rig):
    return rig.srv.live.state_for(rig.session)


# -- what is listed, and what is refused by name -----------------------------------------------------------------------


def test_with_no_assembly_step_qualified_no_assembly_tool_is_listed_and_each_is_refused_by_name(tmp_path):
    rig = Rig(tmp_path, capabilities=caps(assemblies=[]))
    names = [t["name"] for t in rig.request("tools/list")["result"]["tools"]]
    assert names[-4:] == ["gear_make", "gear_save", "gear_discard", "gear_job"]
    assert not set(names) & set(live_config.ASSEMBLY_TOOLS)
    for name in live_config.ASSEMBLY_TOOLS:
        message = rig.call(name, {})["error"]["message"]
        assert message.startswith(f"{name} is not offered") and message.endswith("Nothing was done.")
    assert "qualifies an assembly step" in rig.call("gear_place", {})["error"]["message"]
    assert rig.bridge.pipes == []


def test_the_m2_tools_are_listed_once_a_step_is_qualified_and_selection_only_with_its_own(tmp_path):
    rig = Rig(tmp_path, capabilities=caps(steps(selection=None)))
    names = [t["name"] for t in rig.request("tools/list")["result"]["tools"]]
    assert names[-3:] == ["gear_assembly", "gear_place", "gear_mesh"] and "gear_selection" not in names
    only = Rig(tmp_path, capabilities=caps([{"step": "selection", "revisions": ["34.1.1"], "evidence": EVIDENCE}]))
    assert [t["name"] for t in only.request("tools/list")["result"]["tools"]][-1] == "gear_selection"
    instructions = only.srv.instructions
    assert "gear_selection" in instructions and "gear_attach" not in instructions


@pytest.mark.parametrize("name", ["gear_attach", "gear_check"])
def test_attach_and_unqualified_check_are_refused(tmp_path, name):
    rig = Rig(tmp_path)
    assert name not in [t["name"] for t in rig.request("tools/list")["result"]["tools"]]
    answer = rig.call(name, {"gear": "P"})
    assert answer["error"]["code"] == server.INVALID_PARAMS
    message = answer["error"]["message"]
    assert message.startswith(f"{name} is not offered:")
    assert "Nothing was done." in message


@pytest.mark.parametrize("tool", live_assembly_schemas.TOOLS, ids=lambda t: t["name"])
def test_each_assembly_tool_keeps_sw_agents_rules_for_an_extensions_tools(tool):
    assert tool["name"].startswith(schemas.PREFIX) and len(tool["name"]) <= schemas.MAX_NAME
    assert len(tool["description"]) <= schemas.MAX_DESCRIPTION
    for sub in schemas.walk(tool["inputSchema"]):
        assert set(sub) <= schemas.KEYWORDS
    assert tool["_meta"]["sw-agent/needsSolidWorks"] is True
    assert tool["_meta"]["sw-agent/effects"] in ("read-only", "edits-open-document")


@pytest.mark.parametrize("record, words", [
    ([{"step": "mesh", "meshes": ["parallel"], "turnTest": ["on"], "revisions": ["34.1.1"], "evidence": "x"}],
     "workerEntries does not list"),
    ([{"step": "create", "revisions": ["34.1.1"], "evidence": "x"}], "holds"),
    ([{"step": "mesh", "meshes": ["parallel"], "revisions": ["34.1.1"], "evidence": "x"}], "turnTest is required"),
    ([{"step": "mesh", "meshes": ["crossed"], "turnTest": ["on"], "revisions": ["34.1.1"], "evidence": "x"}],
     "crossed"),
    ([{"step": "read", "revisions": ["34.1.1"], "evidence": " "}], "evidence"),
    ([{"step": "read", "revisions": [], "evidence": "x"}], "at least one"),
    ([{"step": "attach", "revisions": ["34.1.1"], "evidence": "x"}], "qualified read and selection steps"),
    ([{"step": "read", "revisions": ["34.1.1"], "evidence": "x", "holds": ["fixed"]}], "not holds"),
    ([{"step": "read", "revisions": ["1"], "evidence": "x"}] * 2, "listed twice"),
])
def test_a_record_that_does_not_say_what_its_evidence_covers_is_refused(record, words):
    entries = ["part.build", "part.read", "assembly.read"] if words.startswith("workerEntries") else ALL_ENTRIES
    with pytest.raises(live_config.CapabilityError, match=re.escape(words)):
        live_config.parse({"schema": live_config.SCHEMA, "schemaVersion": 1, "assemblies": record,
                           "workerEntries": entries}, "test")


def test_the_status_lists_the_qualified_assembly_steps(tmp_path):
    rig = Rig(tmp_path)
    status = rig.call("gear_job", {})
    assert [a["step"] for a in status["capabilities"]["assemblies"]] == [row["step"] for row in steps()]
    assert status["capabilities"]["assemblies"][4]["entry"] == "assembly.edit"
    assert "assembly" not in status, "no assembly is reported before one is started"


# -- session A, end to end over the fake -------------------------------------------------------------------------------


def test_session_a_runs_end_to_end_and_every_job_is_the_services(tmp_path):
    rig = Rig(tmp_path)
    out = rig.through("mesh")
    layout = out["assembly"]
    assert layout["summary"].startswith("The layout part built as Part1 (unsaved)")
    assert "gear_save {gears: [\"layout\"]}" in layout["summary"]
    built = rig.sent("runExtensionJob", "part.build")[0]
    assert built["job"]["plan"]["kind"] == "layout" and built["newDocument"] == "part"
    assert [op["op"] for op in built["job"]["plan"]["ops"]][-1] == "Rebuild"
    assert all(op["op"] != "SaveAs" for op in built["job"]["plan"]["ops"])
    assert out["save-layout"]["saved"] == [{"gear": "layout", "path": {"swPath": "C:\\Work\\Gearbox_Layout.SLDPRT"}}]

    create, place_w, mesh = (rig.sent("runExtensionJob", e) for e in ("assembly.build", "assembly.edit",
                                                                       "assembly.read"))
    assert len(create) == 1 and create[0]["newDocument"] == "assembly"
    assert create[0]["targets"] == ["C:\\Work\\Gearbox_Layout.SLDPRT", "C:\\Work\\Gear_m1.5_N20_P.SLDPRT"]
    edits = rig.sent("runExtensionJob", "assembly.edit")
    assert [e["targets"] for e in edits] == [[DOC, "C:\\Work\\Gear_m1.5_N60_P.SLDPRT"], [DOC]]
    assert edits[0]["params"] == {"preserveExisting": True, "mayChange": []}
    # P was inserted by assembly creation, which publishes no identity, and W's placement did not bind it, so the mesh
    # lets W move by identity and P stays protected, said in the result (assembly_service._check_bound's rule).
    assert edits[1]["params"]["preserveExisting"] is True and len(edits[1]["params"]["mayChange"]) == 1
    assert "turnTest" in edits[1]["job"] and edits[1]["job"]["turnTest"]["drive"] == "P"
    assert mesh[0]["targets"] == ["doc:Assem1"] and mesh[0]["effects"] == "read-only"
    assert {d["extension"] for d in rig.sent("runExtensionJob")} == {asv.DEV_EXTENSION}, \
        "every job goes to the extension capabilities.service.extension names"

    placed = out["place-p"]
    assert placed["job"] == "assembly.build" and placed["component"]["name"] == "Gear_m1.5_N20_P-1"
    assert placed["component"]["identity"] is None, "assembly creation publishes no identity"
    assert placed["frameRead"] == placed["frame"]
    assert not any("has not been run through SW-Agent" in n or "has no route" in n for n in placed["notes"])
    second = out["place-w"]
    assert second["job"] == "assembly.edit" and second["turnFrom"] == "phaseTo P"
    assert second["component"]["identity"].startswith(f"assembly-object:{DOC}:component:")

    meshed = out["mesh"]
    assert meshed["mesh"] == {"name": "P meshes W", "a": "P", "b": "W", "kind": "parallel", "ratio": [20, 60],
                              "sense": 1}
    assert meshed["centreMm"] == {"needed": 60.0, "placed": 60.0}
    assert meshed["turnTest"]["ok"] and [g["gear"] for g in meshed["turnTest"]["gears"]] == ["P", "W"]
    assert any("gear1 has no SW-Agent identity yet" in n for n in meshed["notes"])
    assert meshed["summary"].startswith("SW-Agent edited the assembly: P meshes W, gear mate 20 : 60; turn test "
                                        "passed")
    held = rig.call("gear_assembly", {"action": "get"})["assembly"]
    assert held["state"] == "open" and held["documentRef"] == DOC
    assert [p["gear"] for p in held["placed"]] == ["P", "W"] and held["meshes"][0]["mated"] is True
    assert [m["a"] for m in rig.call("gear_box", {"action": "get"})["box"]["meshes"]] == ["P"]
    assert rig.call("gear_job", {})["assembly"]["state"] == "open"


def test_session_a_over_json_lines_as_a_client_on_stdio_sends_it(tmp_path):
    rig = Rig(tmp_path)
    folder = rig.folder()
    calls = [("gear_assembly", {"action": "new", "shafts": SHAFTS}), ("gear_save", {"gears": ["layout"],
                                                                                   "folder": folder}),
             ("gear_make", P), ("gear_make", W), ("gear_save", {"gears": ["P", "W"]}),
             ("gear_place", {"gear": "P", "onShaft": "S1"}), ("gear_place", {"gear": "W", "onShaft": "S2",
                                                                             "phaseTo": "P"}),
             ("gear_mesh", {"a": "P", "b": "W", "turnTest": False})]
    lines = [json.dumps({"jsonrpc": "2.0", "id": 100 + i, "method": "tools/call",
                         "params": {"name": name, "arguments": args}}).encode("utf-8") + b"\n"
             for i, (name, args) in enumerate(calls)]
    import io
    out = io.BytesIO()
    assert server.serve(lines, out, rig.srv) == 0
    answers = [json.loads(line) for line in out.getvalue().decode("ascii").splitlines()]
    assert [a["id"] for a in answers] == [100 + i for i in range(len(calls))]
    results = [a["result"]["structuredContent"] for a in answers]
    assert all(r["ok"] for r in results), [r for r in results if not r["ok"]]
    assert results[-1]["turnTest"] is None and "no turn test" in results[-1]["summary"]
    assert "turnTest" not in rig.sent("runExtensionJob", "assembly.edit")[-1]["job"]


# -- refused before anything is sent ----------------------------------------------------------------------------------


def test_a_hold_its_evidence_does_not_cover_is_refused_and_nothing_is_sent(tmp_path):
    rig = Rig(tmp_path, capabilities=caps(steps(create={"holds": ["fixed"]})))
    rig.through("gears")
    out = rig.call("gear_place", {"gear": "P", "onShaft": "S1"})
    assert out["error"]["code"] == "not_qualified" and "held turning is not qualified" in out["error"]["message"]
    assert out["error"]["message"].endswith("Nothing was sent.")
    assert rig.sent("runExtensionJob", "assembly.build") == []
    assert state(rig).assembly.state == "planned"


def test_a_mesh_kind_its_evidence_does_not_cover_is_read_and_then_refused_with_no_edit(tmp_path):
    rig = Rig(tmp_path, capabilities=caps(steps(mesh={"meshes": ["ring"], "turnTest": ["on"]})))
    rig.through("place-w")
    out = rig.call("gear_mesh", {"a": "P", "b": "W"})
    assert out["error"]["code"] == "not_qualified" and "A parallel mesh is not qualified" in out["error"]["message"]
    assert len(rig.sent("runExtensionJob", "assembly.read")) == 1
    assert len(rig.sent("runExtensionJob", "assembly.edit")) == 1, "only W's placement"
    assert state(rig).assembly.box.meshes == ()


def test_a_mesh_without_its_turn_test_is_refused_before_the_read_when_only_the_test_was_measured(tmp_path):
    rig = Rig(tmp_path, capabilities=caps(steps(mesh={"meshes": ["parallel"], "turnTest": ["on"]})))
    rig.through("place-w")
    out = rig.call("gear_mesh", {"a": "P", "b": "W", "turnTest": False})
    assert out["error"]["code"] == "not_qualified" and "without its turn test" in out["error"]["message"]
    assert rig.sent("runExtensionJob", "assembly.read") == []


def test_no_layout_step_no_layout_part_and_nothing_held(tmp_path):
    rig = Rig(tmp_path, capabilities=caps(steps(layout=None)))
    out = rig.call("gear_assembly", {"action": "new", "shafts": SHAFTS})
    assert out["error"]["code"] == "not_qualified" and "Building the layout part" in out["error"]["message"]
    assert state(rig).assembly is None and rig.sent() == []


@pytest.mark.parametrize("before, call, words", [
    ("assembly", {"gear": "P", "onShaft": "S1"}, "The layout part is built, not saved"),
    ("save-layout", {"gear": "P", "onShaft": "S1"}, "There is no gear P built"),
    ("gears", {"gear": "layout"}, "The layout part is placed by the first gear_place"),
])
def test_a_placement_needs_the_layout_part_and_the_gear_saved(tmp_path, before, call, words):
    rig = Rig(tmp_path)
    rig.through(before)
    out = rig.call("gear_place", call)
    assert not out["ok"] and words in out["error"]["message"], out
    assert rig.sent("runExtensionJob", "assembly.build") == []


@pytest.mark.parametrize("shaft_fields", [{"onShaft": "S1"}, {"atMm": 1000}, {"onShaft": "S1", "atMm": 1000}])
def test_a_placement_with_both_point_and_shaft_arguments_is_refused_before_dispatch(tmp_path, shaft_fields):
    rig = Rig(tmp_path)
    rig.through("gears")
    before = rig.sent()
    out = rig.call("gear_place", {"gear": "P", "atPointMm": [50, 0, 0], "axis": "Z+", "hold": "fixed",
                                 **shaft_fields})
    assert not out["ok"] and "given a shaft and a point" in out["error"]["message"], out
    assert rig.sent() == before
    assert state(rig).assembly.box.placements == ()


def load_another_design(rig):
    loaded = rig.call("gear_box", {"action": "load", "box": {
        "shafts": [{"id": "UNRELATED", "pointMm": [0, 0, 0], "axis": "Y+"}],
    }})
    assert loaded["ok"]
    return rig.call("gear_box", {"action": "get"})["box"]


@pytest.mark.parametrize(("step", "tool", "args"), [
    ("gears", "gear_place", {"gear": "P", "onShaft": "S1"}),
    ("place-p", "gear_place", {"gear": "W", "onShaft": "S2"}),
    ("place-w", "gear_mesh", {"a": "P", "b": "W"}),
])
def test_a_reloaded_design_refuses_writes_to_the_old_assembly_before_any_cad_call(tmp_path, step, tool, args):
    rig = Rig(tmp_path)
    rig.through(step)
    newer = load_another_design(rig)
    before = rig.sent()
    old = state(rig).assembly.box
    refused = rig.call(tool, args)
    assert not refused["ok"] and "active gear_box design has changed" in refused["error"]["message"], refused
    assert rig.sent() == before
    assert state(rig).assembly.box is old
    assert rig.call("gear_box", {"action": "get"})["box"] == newer


def test_a_new_design_loaded_during_the_mesh_read_stops_the_edit(tmp_path):
    rig = Rig(tmp_path)
    rig.through("place-w")
    old = state(rig).assembly.box
    run = rig.bridge.outcomes["runExtensionJob"]
    newer = {}

    def reload_after_read(record):
        result = run(record)
        if record["input"]["entry"] == "assembly.read":
            newer.update(load_another_design(rig))
        return result

    rig.bridge.outcomes["runExtensionJob"] = reload_after_read
    refused = rig.call("gear_mesh", {"a": "P", "b": "W"})
    assert not refused["ok"] and "active gear_box design has changed" in refused["error"]["message"], refused
    assert len(rig.sent("runExtensionJob", "assembly.read")) == 1
    assert len(rig.sent("runExtensionJob", "assembly.edit")) == 1  # the earlier placement of W
    assert state(rig).assembly.box is old
    assert newer and rig.call("gear_box", {"action": "get"})["box"] == newer


@pytest.mark.parametrize(("step", "tool", "args", "placed", "mesh_count"), [
    ("gears", "gear_place", {"gear": "P", "onShaft": "S1"}, ["P"], 0),
    ("place-p", "gear_place", {"gear": "W", "onShaft": "S2", "phaseTo": "P"}, ["P", "W"], 0),
    ("place-w", "gear_mesh", {"a": "P", "b": "W"}, ["P", "W"], 1),
])
def test_a_pending_change_lands_in_its_assembly_and_preserves_a_newer_design(
    tmp_path, step, tool, args, placed, mesh_count
):
    rig = Rig(tmp_path)
    rig.through(step)
    receipt = rig.bridge.receipt

    def pend_write(record):
        if record["operation"] == "runExtensionJob":
            rig.bridge.done_after["runExtensionJob"] = 2 if record["write"] else 0
        return receipt(record)

    rig.bridge.receipt = pend_write
    pending = rig.call(tool, dict(args, waitSeconds=0))
    assert pending["ok"] and pending["pending"], pending
    newer = load_another_design(rig)
    landed = rig.call("gear_job", {"jobId": pending["jobId"], "waitSeconds": 5})
    assert landed["ok"] and landed["boxActive"] is False and "is preserved" in landed["summary"], landed
    assert [p["gear"] for p in landed["assembly"]["placed"]] == placed
    assert len(landed["assembly"]["meshes"]) == mesh_count
    assert rig.call("gear_assembly", {"action": "get"})["assembly"] == landed["assembly"]
    assert rig.call("gear_box", {"action": "get"})["box"] == newer


def test_a_box_row_that_is_not_the_part_built_is_refused(tmp_path):
    rig = Rig(tmp_path)
    box = {"shafts": SHAFTS, "gears": [{"id": "P", "shaft": "S1", "atMm": 0, "module": 1.5, "teeth": 21,
                                        "faceWidthMm": 10, "boreMm": 5}]}
    assert rig.call("gear_box", {"action": "load", "box": box})["ok"]
    rig.call("gear_assembly", {"action": "new"})
    rig.call("gear_save", {"gears": ["layout"], "folder": rig.folder()})
    rig.call("gear_make", P)
    rig.call("gear_save", {"gears": ["P"]})
    out = rig.call("gear_place", {"gear": "P"})
    assert "is not the gear that was built: its teeth differ" in out["error"]["message"]


def test_a_mesh_the_checks_refuse_is_said_with_its_fixes_and_nothing_is_edited(tmp_path):
    rig = Rig(tmp_path)
    shafts = [dict(SHAFTS[0]), dict(SHAFTS[1], pointMm=[60.5, 0, 0])]
    assert rig.call("gear_assembly", {"action": "new", "shafts": shafts})["ok"]
    assert rig.call("gear_save", {"gears": ["layout"], "folder": rig.folder()})["ok"]
    for gear in (P, W):
        assert rig.call("gear_make", gear)["ok"]
    assert rig.call("gear_save", {"gears": ["P", "W"]})["ok"]
    assert rig.call("gear_place", {"gear": "P", "onShaft": "S1"})["ok"]
    assert rig.call("gear_place", {"gear": "W", "onShaft": "S2", "phaseTo": "P"})["ok"]
    edits = len(rig.sent("runExtensionJob", "assembly.edit"))
    out = rig.call("gear_mesh", {"a": "P", "b": "W"})
    assert out["error"]["code"] == "invalid_argument" and "cannot be meshed as placed" in out["error"]["message"]
    assert out["fixes"] and all("edits" in f for f in out["fixes"])
    assert len(rig.sent("runExtensionJob", "assembly.edit")) == edits
    assert state(rig).assembly.box.meshes == ()


# -- what fails, and what is cleaned up --------------------------------------------------------------------------------


def test_a_mesh_that_fails_its_turn_test_keeps_the_box_and_asks_sw_agent_to_clean_up_at_once(tmp_path):
    rig = Rig(tmp_path)
    rig.through("place-w")
    rig.world.turn_ok = False
    rig.bridge.done_after["cleanupChange"] = 1                 # the user has not answered the tray yet
    out = rig.call("gear_mesh", {"a": "P", "b": "W", "waitSeconds": 0})
    assert not out["ok"] and out["error"]["code"] == "extension_failed"
    assert out["error"]["message"].startswith("P and W were not meshed: ")
    assert out["turnTest"]["ok"] is False and out["turnTest"]["failures"] == ["W turned the wrong way."]
    assert out["cleanup"]["state"] == "pending" and out["cleanup"]["artifactRefs"] == ["artifact:" + "a" * 32]
    assert "poll it with gear_job" in out["error"]["message"]
    assert state(rig).assembly.box.meshes == ()
    assert "P meshes W" not in [m.name for m in state(rig).assembly.record.mates]
    cleanup = rig.sent("cleanupChange")
    assert cleanup == [{"changeId": out["changeId"], "artifactRefs": ["artifact:" + "a" * 32]}]
    polled = rig.call("gear_job", {"jobId": out["cleanup"]["jobId"]})
    assert polled["ok"] and polled["summary"].startswith(f"SW-Agent removed what change {out['changeId']} made")
    assert len(rig.sent("cleanupChange")) == 1, "the cleanup is asked for once"


def held_refusal(rig, name, args):
    out = rig.call(name, args)
    assert not out["ok"] and out["error"]["code"] == "assembly_held", out
    assert out["error"]["message"].endswith("Nothing was sent.")
    return out


def writes(rig):
    return len(rig.sent("runExtensionJob", "assembly.edit")) + len(rig.sent("runExtensionJob", "assembly.build"))


def test_a_failed_mesh_holds_the_assembly_through_its_cleanup_until_an_observation_releases_it(tmp_path):
    rig = Rig(tmp_path)
    rig.through("place-w")
    rig.world.turn_ok = False
    rig.bridge.done_after["cleanupChange"] = 1                 # the user has not answered the tray yet
    failed = rig.call("gear_mesh", {"a": "P", "b": "W", "waitSeconds": 0})
    assert failed["hold"]["changeId"] == failed["changeId"] and failed["hold"]["cleanup"]["state"] == "pending"
    assert "The assembly is held until it is reconciled" in failed["error"]["message"]
    before = writes(rig)
    rig.world.turn_ok = True
    out = held_refusal(rig, "gear_mesh", {"a": "P", "b": "W"})
    assert "poll it with gear_job" in out["error"]["message"] and out["hold"]["cleanup"]["state"] == "pending"
    held_refusal(rig, "gear_place", {"gear": "W", "onShaft": "S2"})
    early = held_refusal(rig, "gear_assembly", {"action": "reconcile"})
    assert "poll it with gear_job" in early["error"]["message"]
    assert writes(rig) == before and rig.sent("runExtensionJob", "assembly.read") == rig.sent(
        "runExtensionJob", "assembly.read")[:1], "nothing sent while held, no observation before the cleanup settles"

    polled = rig.call("gear_job", {"jobId": failed["cleanup"]["jobId"]})
    assert polled["ok"] and "stays held until gear_assembly {action: reconcile}" in polled["summary"]
    assert state(rig).assembly.hold["cleanup"]["state"] == "done"
    still = held_refusal(rig, "gear_mesh", {"a": "P", "b": "W"})
    assert "moves nothing back" in still["error"]["message"]
    got = rig.call("gear_assembly", {"action": "get"})
    assert got["assembly"]["hold"]["changeId"] == failed["changeId"] and "It is held" in got["summary"]

    reads = len(rig.sent("runExtensionJob", "assembly.read"))
    released = rig.call("gear_assembly", {"action": "reconcile"})
    assert released["ok"] and released["reconciled"] is True, released
    assert released["released"]["changeId"] == failed["changeId"]
    assert len(rig.sent("runExtensionJob", "assembly.read")) == reads + 1
    assert rig.sent("runExtensionJob", "assembly.read")[-1]["extension"] == asv.DEV_EXTENSION
    assert state(rig).assembly.hold is None and "hold" not in released["assembly"]
    meshed = rig.call("gear_mesh", {"a": "P", "b": "W"})
    assert meshed["ok"] and meshed["turnTest"]["ok"], meshed
    again = rig.call("gear_assembly", {"action": "reconcile"})
    assert again["ok"] and again["reconciled"] is False


def test_a_refused_cleanup_keeps_the_hold_until_what_the_change_made_is_gone(tmp_path):
    rig = Rig(tmp_path)
    rig.through("place-w")
    rig.world.turn_ok = False
    rig.cleanup_answer = {"ok": False, "summary": "not_confirmed: The user declined the cleanup.",
                          "error": {"code": "not_confirmed", "message": "The user declined the cleanup."}}
    failed = rig.call("gear_mesh", {"a": "P", "b": "W"})
    assert failed["cleanup"]["state"] == "failed" and state(rig).assembly.hold["cleanup"]["state"] == "refused"
    out = held_refusal(rig, "gear_mesh", {"a": "P", "b": "W"})
    assert f"sw_cleanup_change {{changeId: \"{failed['changeId']}\"" in out["error"]["message"]
    observed = rig.call("gear_assembly", {"action": "reconcile"})
    assert not observed["ok"] and observed["error"]["code"] == "assembly_held"
    assert any("holds mate(s) the record does not: P meshes W" in d for d in observed["differences"])
    assert state(rig).assembly.hold is not None
    rig.world.cleanup(failed["changeId"])                      # sw_cleanup_change, approved this time
    released = rig.call("gear_assembly", {"action": "reconcile"})
    assert released["ok"] and released["reconciled"] is True
    rig.world.turn_ok = True
    assert rig.call("gear_mesh", {"a": "P", "b": "W"})["ok"]


@pytest.mark.parametrize("answer", ["empty", "retained", "partial", "mixed"])
def test_a_successful_cleanup_status_without_full_removal_keeps_the_assembly_held(tmp_path, answer):
    rig = Rig(tmp_path)
    rig.through("place-w")
    rig.world.turn_ok = False
    rig.bridge.done_after["cleanupChange"] = 1

    def cleanup_receipt(record):
        ref = record["input"]["artifactRefs"][0]
        if answer == "partial":
            return {"ok": True, "summary": "Cleanup finished.", "outcome": "partial",
                    "artifacts": [{"artifactRef": ref, "disposition": "partial"}],
                    "removed": ["Some object"], "retained": ["P meshes W"]}
        artifacts = [{"artifactRef": ref, "disposition": "removed"}] if answer == "mixed" else []
        retained = [{"artifactRef": ref, "detail": "Still open"}] if answer != "empty" else []
        return {"ok": True, "summary": "Cleanup finished.", "artifacts": artifacts, "retainedArtifacts": retained}

    rig.bridge.outcomes["cleanupChange"] = cleanup_receipt
    failed = rig.call("gear_mesh", {"a": "P", "b": "W", "waitSeconds": 0})
    assert failed["cleanup"]["state"] == "pending"
    polled = rig.call("gear_job", {"jobId": failed["cleanup"]["jobId"]})
    assert not polled["ok"] and "did not confirm removal" in polled["error"]["message"], polled
    assert state(rig).assembly.hold["cleanup"]["state"] == "failed"
    if answer == "partial":
        assert polled["retainedObjects"] == ["P meshes W"]
    before = rig.sent()
    held_refusal(rig, "gear_mesh", {"a": "P", "b": "W"})
    assert rig.sent() == before
    observed = rig.call("gear_assembly", {"action": "reconcile"})
    assert not observed["ok"] and observed["error"]["code"] == "assembly_held"


def test_an_edit_whose_answer_cannot_be_taken_holds_the_assembly_and_is_observed_not_guessed(tmp_path):
    rig = Rig(tmp_path)
    rig.through("place-p")

    def other_document(record):
        outcome = rig.world.outcome(record)
        outcome["document"] = dict(outcome["document"], documentRef="document:" + "e" * 32)
        return outcome
    rig.edit_outcome = other_document
    out = rig.call("gear_place", {"gear": "W", "onShaft": "S2", "phaseTo": "P"})
    assert not out["ok"] and out["error"]["code"] == "result_unreadable"
    assert out["hold"]["unreadable"] is True and "sw_change" in out["error"]["message"]
    assert [p.gear for p in state(rig).assembly.box.placements] == ["P"], "never taken as made"
    held_refusal(rig, "gear_place", {"gear": "W", "onShaft": "S2", "phaseTo": "P"})
    held_refusal(rig, "gear_assembly", {"action": "new"})

    observed = rig.call("gear_assembly", {"action": "reconcile"})
    assert not observed["ok"] and observed["error"]["code"] == "assembly_held"
    assert any("holds component(s) the record does not: Gear_m1.5_N60_P-1" in d for d in observed["differences"])
    rig.world.cleanup(out["changeId"])                         # what the change made, removed through SW-Agent
    released = rig.call("gear_assembly", {"action": "reconcile"})
    assert released["ok"] and released["reconciled"] is True, released
    assert state(rig).jobs[out["requestKey"]].state == "reconciled"
    rig.edit_outcome = None
    placed = rig.call("gear_place", {"gear": "W", "onShaft": "S2", "phaseTo": "P"})
    assert placed["ok"], placed


def test_an_answer_read_again_that_lands_clean_releases_the_hold_with_the_change(tmp_path):
    rig = Rig(tmp_path)
    rig.through("place-p")
    clean = {}

    def unreadable_once(record):
        clean["outcome"] = rig.world.outcome(record)
        return dict(clean["outcome"], document=dict(clean["outcome"]["document"], documentRef="document:" + "e" * 32))
    rig.edit_outcome = unreadable_once
    out = rig.call("gear_place", {"gear": "W", "onShaft": "S2", "phaseTo": "P"})
    assert out["error"]["code"] == "result_unreadable"
    job = next(j for j in rig.bridge.jobs.values() if j["key"] == out["requestKey"])
    job["outcome"] = clean["outcome"]                         # SW-Agent's record, read whole this time
    released = rig.call("gear_assembly", {"action": "reconcile"})
    assert released["ok"] and released["reconciled"] is True and released["component"]["handle"] == "gear2"
    assert [p.gear for p in state(rig).assembly.box.placements] == ["P", "W"]
    assert state(rig).assembly.hold is None


def test_an_edit_refused_before_its_act_holds_nothing(tmp_path):
    rig = Rig(tmp_path)
    rig.through("place-w")

    def refused(record):
        return {"ok": False, "summary": "preflight_failed: Another document is being edited.", "actDispatched": False,
                "error": {"code": "preflight_failed", "message": "Another document is being edited."}}
    rig.edit_outcome = refused
    out = rig.call("gear_mesh", {"a": "P", "b": "W"})
    assert not out["ok"] and "Nothing reached SolidWorks." in out["error"]["message"] and "hold" not in out
    assert state(rig).assembly.hold is None and rig.sent("cleanupChange") == []
    rig.edit_outcome = None
    assert rig.call("gear_mesh", {"a": "P", "b": "W"})["ok"]


def test_a_gear_moved_off_its_place_keeps_the_hold(tmp_path):
    rig = Rig(tmp_path)
    rig.through("place-w")
    rig.world.turn_ok = False
    failed = rig.call("gear_mesh", {"a": "P", "b": "W"})
    assert failed["cleanup"]["state"] == "done" and state(rig).assembly.hold["cleanup"]["state"] == "done"
    name = next(n for n in rig.world.parts if "N60" in n)
    frame = rig.world.parts[name]["frame"]
    rig.world.parts[name]["frame"] = dict(frame, at=[frame["at"][0] + 0.5, frame["at"][1], frame["at"][2]])
    observed = rig.call("gear_assembly", {"action": "reconcile"})
    assert not observed["ok"] and any("W (gear2) is not where it was placed" in d for d in observed["differences"])
    rig.world.parts[name]["frame"] = frame
    assert rig.call("gear_assembly", {"action": "reconcile"})["reconciled"] is True


def test_assembly_jobs_go_only_to_an_extension_that_declares_them(tmp_path):
    rig = Rig(tmp_path, capabilities=caps(extension=None))   # service.extension left as the default gear-generator
    out = rig.call("gear_assembly", {"action": "new", "shafts": SHAFTS})
    assert out["error"]["code"] == "invalid_argument" and "'gear-generator', which declares no assembly entry" in \
        out["error"]["message"] and out["error"]["message"].endswith("Nothing was sent.")
    assert rig.sent() == [] and state(rig).assembly is None and "layout" not in state(rig).gears


def test_a_failed_creation_is_left_open_and_named_not_cleaned_up_by_the_server(tmp_path):
    rig = Rig(tmp_path)
    rig.through("gears")
    rig.world.fail = ("mate", "SolidWorks refused the mate.")
    out = rig.call("gear_place", {"gear": "P", "onShaft": "S1"})
    assert not out["ok"] and "SolidWorks refused the mate." in out["error"]["message"]
    assert "sw_cleanup_change closes it" in out["error"]["message"] and "cleanup" not in out
    assert rig.sent("cleanupChange") == []
    assert state(rig).assembly.state == "planned" and state(rig).assembly.box.placements == ()


def test_a_place_not_finished_is_pending_never_done_and_lands_when_polled(tmp_path):
    rig = Rig(tmp_path)
    rig.through("gears")
    rig.bridge.done_after["runExtensionJob"] = 2
    out = rig.call("gear_place", {"gear": "P", "onShaft": "S1", "waitSeconds": 0})
    assert out["ok"] and out["pending"] is True and out["jobId"].startswith("j_")
    assert state(rig).assembly.box.placements == ()
    polled = rig.call("gear_job", {"jobId": out["jobId"], "waitSeconds": 5})
    assert polled["ok"] and polled.get("pending") is None and polled["component"]["handle"] == "gear1"
    assert polled["boxActive"] is True
    assert [p.gear for p in state(rig).assembly.box.placements] == ["P"]
    again = rig.call("gear_job", {"jobId": out["jobId"]})
    assert again["landedEarlier"] is True
    assert len(rig.sent("runExtensionJob", "assembly.build")) == 1


def test_no_assembly_change_is_planned_while_another_is_not_settled(tmp_path):
    rig = Rig(tmp_path)
    rig.through("gears")
    rig.bridge.done_after["runExtensionJob"] = 2
    first = rig.call("gear_place", {"gear": "P", "onShaft": "S1", "waitSeconds": 0})
    assert first["pending"] is True
    for name, args in (("gear_place", {"gear": "W", "onShaft": "S2"}), ("gear_assembly", {"action": "new"})):
        out = rig.call(name, args)
        assert out["error"]["code"] == "invalid_argument" and "is not finished (pending)" in out["error"]["message"]
        assert out["pendingJob"]["jobId"] == first["jobId"]
    assert len(rig.sent("runExtensionJob", "assembly.build")) == 1, "never a second assembly"
    assert rig.call("gear_job", {"jobId": first["jobId"], "waitSeconds": 5})["ok"]
    rig.bridge.done_after["runExtensionJob"] = 0
    assert rig.call("gear_place", {"gear": "W", "onShaft": "S2", "phaseTo": "P"})["ok"]


def test_an_assembly_sw_agent_no_longer_finds_is_gone_and_nothing_is_guessed(tmp_path):
    rig = Rig(tmp_path)
    rig.through("place-p")
    rig.world.doc = "document:" + "f" * 32                     # closed and another opened: the old ref is stale
    out = rig.call("gear_place", {"gear": "W", "onShaft": "S2"})
    assert out["error"]["code"] == "assembly_gone" and "Nothing is guessed from a title" in out["error"]["message"]
    assert state(rig).assembly.state == "gone"
    again = rig.call("gear_mesh", {"a": "P", "b": "W"})
    assert again["error"]["code"] == "assembly_gone"
    assert rig.sent("runExtensionJob", "assembly.edit") == []


def test_without_a_grant_nothing_is_sent_and_nothing_is_held(tmp_path):
    rig = Rig(tmp_path)
    assert rig.call("gear_box", {"action": "dropGrant"})["ok"]
    out = rig.call("gear_assembly", {"action": "new", "shafts": SHAFTS})
    assert out["error"]["code"] == "no_grant" and rig.sent() == []


def test_use_is_not_offered_yet_and_says_why(tmp_path):
    rig = Rig(tmp_path)
    out = rig.call("gear_assembly", {"action": "use", "assembly": DOC})
    assert out["error"]["code"] == "not_offered" and "qualified face attachment" in out["error"]["message"]
    assert rig.sent() == []


# -- gear_selection ----------------------------------------------------------------------------------------------------


def test_the_selection_is_read_by_the_described_target_and_kept_as_locators(tmp_path):
    contract = json.load(open(CONTRACT_PATH, encoding="utf-8"))
    rig = Rig(tmp_path)
    rig.world.doc, rig.world.path = contract["documentRef"], contract["described"]["path"]
    rig.world.title = contract["described"]["title"]
    rig.selection = contract["results"]["selection"]
    out = rig.call("gear_selection", {"assembly": contract["documentRef"]})
    assert out["ok"], out
    sent = rig.sent("runExtensionJob", "assembly.locators")[0]
    assert sent["targets"] == [contract["described"]["path"]] and sent["effects"] == "read-only"
    assert sent["job"]["documentRef"] == contract["documentRef"] and sent["job"]["read"] == "selection"
    usable = [e for e in out["entities"] if e["usable"]]
    assert usable and all(e["locator"] in state(rig).locators for e in usable)
    assert "component-entity:" not in json.dumps(out), "a face reference is never shown"
    assert out["entities"][0]["kind"] == "cylinder" and out["entities"][0]["hole"] is True
    assert any(not e["usable"] and e["why"] for e in out["entities"])


def test_a_selection_read_its_evidence_does_not_cover_is_not_offered(tmp_path):
    rig = Rig(tmp_path, capabilities=caps(steps(selection=None)))
    answer = rig.call("gear_selection", {"assembly": DOC})
    assert answer["error"]["code"] == server.INVALID_PARAMS and "the selection read" in answer["error"]["message"]


# -- gear_attach -------------------------------------------------------------------------------------------------------


def attach_rig(tmp_path, monkeypatch, edit_reference=None, *, phase=False):
    monkeypatch.setattr(findings, "AXIAL_MATE_ROUTE", "origin distance")
    monkeypatch.setattr(findings, "EXTRUDE_Z_SIGN", 1)
    with open(CONTRACT_PATH, encoding="utf-8") as handle:
        contract = json.load(handle)
    entries = steps(attach={}, attachPhase={"evidence": "phaseTo test fixture"} if phase else None)
    rig = Rig(tmp_path, capabilities=caps(entries))
    rig.world.doc, rig.world.path = contract["documentRef"], contract["described"]["path"]
    rig.world.title = contract["described"]["title"]
    selection = contract["results"]["selection"]
    rig.selection = selection

    def read_locators(record):
        job = record["input"]["job"]
        if job["read"] == "selection":
            return Rig.locators(rig, record)
        result = copy.deepcopy(selection)
        result.update(read="references", requestKey=job["requestKey"], selectionCount=None)
        result["items"] = []
        for reference, pick in zip(job["references"], selection["items"]):
            item = copy.deepcopy(pick)
            del item["index"]
            item.update(id=reference["id"], selectType=None, mark=None, route="resolve",
                        identityMatch="exact", entityMatch="exact")
            result["items"].append(item)
        if edit_reference:
            edit_reference(result["items"][0])
        return {"ok": True, "summary": "Read.", "value": result}

    rig.locators = read_locators
    frame = {"rotation": [1, 0, 0, 0, 1, 0, 0, 0, 1], "at": [100, 50, 0]}
    rig.world.parts["Plate-1"] = {"seed": "Plate-1 occurrence", "path": selection["items"][0]["partPath"],
                                  "frame": frame}
    adopted = rig.call("gear_assembly", {"action": "use", "assembly": rig.world.doc})
    assert adopted["ok"], adopted
    assert adopted["assembly"]["components"] == []
    assert adopted["observedComponents"] == [
        {"name": "Plate-1", "path": {"swPath": selection["items"][0]["partPath"]}, "fixed": False,
         "suppression": 2, "frame": {"rotation": frame["rotation"], "atMm": frame["at"]}},
    ]
    assert rig.call("gear_make", P)["ok"]
    assert rig.call("gear_save", {"gears": ["P"], "folder": rig.folder()})["ok"]
    assert rig.call("gear_selection")["ok"]
    return rig


ATTACH_ARGS = {"gear": "P", "axis": "face1", "face": "face2", "offsetMm": 2}


def test_face_attachment_uses_one_protected_edit_after_fresh_read(tmp_path, monkeypatch):
    rig = attach_rig(tmp_path, monkeypatch)
    assert "gear_attach" in [t["name"] for t in rig.request("tools/list")["result"]["tools"]]
    result = rig.call("gear_attach", ATTACH_ARGS)
    assert result["ok"], result
    assert result["component"]["handle"] == "gear1"
    assert len(result["mates"]) == 2 and result["frameRead"]["atMm"] == [100.0, 70.0, 7.0]
    reads = rig.sent("runExtensionJob", "assembly.locators")
    edits = rig.sent("runExtensionJob", "assembly.edit")
    assert [r["job"]["read"] for r in reads] == ["selection", "references"]
    assert len(edits) == 1 and edits[0]["targets"][0] == rig.world.doc
    assert edits[0]["params"] == {"preserveExisting": True, "mayChange": []}
    assert [p.gear for p in state(rig).assembly.box.placements] == ["P"]


@pytest.mark.parametrize("receipt_configuration", ["Other", None])
def test_attach_refuses_receipts_without_the_pinned_configuration(tmp_path, monkeypatch, receipt_configuration):
    rig = attach_rig(tmp_path, monkeypatch)
    original = rig.world.outcome
    held = state(rig).assembly
    record = held.record

    def mismatch(request):
        outcome = original(request)
        if receipt_configuration is None:
            del outcome["document"]["configuration"]
        else:
            outcome["document"]["configuration"] = receipt_configuration
        return outcome

    rig.edit_outcome = mismatch
    result = rig.call("gear_attach", ATTACH_ARGS)
    assert not result["ok"] and result["hold"], result
    assert "requested assembly configuration" in result["error"]["message"]
    assert rig.sent("runExtensionJob", "assembly.edit")[-1]["activeConfiguration"] == "Default"
    assert held.record is record and not held.box.placements


@pytest.mark.parametrize("change, words", [
    (lambda item: item["occurrence"]["transform"].__setitem__(9, 0.25), "moved"),
    (lambda item: item.update(topLevel=False), "top-level"),
])
def test_a_stale_or_nested_attach_target_never_sends_an_edit(tmp_path, monkeypatch, change, words):
    rig = attach_rig(tmp_path, monkeypatch, change)
    result = rig.call("gear_attach", ATTACH_ARGS)
    assert not result["ok"] and words in result["error"]["message"], result
    assert len(rig.sent("runExtensionJob", "assembly.locators")) == 2
    assert rig.sent("runExtensionJob", "assembly.edit") == []


@pytest.mark.parametrize("args, words", [
    ({"phaseTo": "W"}, "phaseTo"),
    ({"meshWith": "W"}, "meshWith"),
    ({"axis": "face3"}, "circular edge"),
    ({"assembly": "document:" + "f" * 32}, "active assembly"),
])
def test_unavailable_attach_options_are_refused_before_the_recheck(tmp_path, monkeypatch, args, words):
    rig = attach_rig(tmp_path, monkeypatch)
    sent = rig.sent()
    result = rig.call("gear_attach", dict(ATTACH_ARGS, **args))
    assert not result["ok"] and words in result["error"]["message"], result
    assert rig.sent() == sent


def phase_attach_rig(tmp_path, monkeypatch, *, distance_mm=60):
    rig = attach_rig(tmp_path, monkeypatch, phase=True)
    first = rig.call("gear_attach", ATTACH_ARGS)
    assert first["ok"], first
    assert rig.call("gear_make", W)["ok"]
    assert rig.call("gear_save", {"gears": ["W"], "folder": rig.folder()})["ok"]
    for picked in rig.selection["items"][:2]:
        picked["occurrence"]["transform"][9] += distance_mm / 1000
    selection = rig.call("gear_selection")
    assert selection["ok"], selection
    return rig, first["component"], {
        "gear": "W", "axis": "face4", "face": "face5", "offsetMm": 2, "phaseTo": "P"
    }


def test_phase_attach_uses_fresh_partner_rotation_and_pins_it_on_the_protected_edit(tmp_path, monkeypatch):
    rig, partner, args = phase_attach_rig(tmp_path, monkeypatch)
    # P now reads at +30 degrees. W must turn 5 degrees for the 20:60 pair on the +X line of centres.
    native = rig.world.parts[partner["name"]]["frame"]
    native["rotation"] = [math.sqrt(3) / 2, -0.5, 0, 0.5, math.sqrt(3) / 2, 0, 0, 0, 1]
    out = rig.call("gear_attach", args)
    assert out["ok"], out
    assert out["turnDeg"] == pytest.approx(5) and out["turnFrom"] == "phaseTo P"
    assert out["qualification"]["step"] == "attachPhase"
    assert out["frameRead"]["atMm"] == [160.0, 70.0, 7.0]
    edit = rig.sent("runExtensionJob", "assembly.edit")[-1]
    read = rig.sent("runExtensionJob", "assembly.read")[-1]
    assert edit["job"]["components"] == read["job"]["components"]
    assert edit["job"]["components"]["gear1"]["identity"] == partner["identity"]
    assert edit["job"]["frames"]["gear1"] == native
    assert edit["params"] == {"preserveExisting": True, "mayChange": []}


@pytest.mark.parametrize("refusal, words", [("move", "has moved"), ("replace", "recorded occurrence"),
                                          ("centre", "teeth make"), ("overlap", "do not meet along the axis"),
                                          ("turnDeg", "either turnDeg or phaseTo")])
def test_invalid_phase_attachment_sends_no_new_edit(tmp_path, monkeypatch, refusal, words):
    rig, partner, args = phase_attach_rig(tmp_path, monkeypatch, distance_mm=70 if refusal == "centre" else 60)
    if refusal == "move":
        rig.world.parts[partner["name"]]["frame"]["at"][0] += 10
    elif refusal == "replace":
        rig.world.parts[partner["name"]]["seed"] = "same-named replacement"
    elif refusal == "overlap":
        args["offsetMm"] = 12
    elif refusal == "turnDeg":
        args["turnDeg"] = 0
    result = rig.call("gear_attach", args)
    assert not result["ok"] and words in result["error"]["message"], result
    assert len(rig.sent("runExtensionJob", "assembly.edit")) == 1


@pytest.mark.parametrize("reading, words", [("revision", "no attachment evidence"), ("frame", "frame could not be read")])
def test_phase_attachment_requires_current_read_evidence(tmp_path, monkeypatch, reading, words):
    rig, partner, args = phase_attach_rig(tmp_path, monkeypatch)
    run = rig.world.run

    def changed_read(data, change):
        result = run(data, change)
        if data["entry"] == "assembly.read":
            if reading == "revision":
                result["solidworks"]["revision"] = "32.5.0"
            else:
                del result["read"]["frames"][partner["handle"]]
        return result

    rig.world.run = changed_read
    out = rig.call("gear_attach", args)
    assert not out["ok"] and words in out["error"]["message"], out
    assert len(rig.sent("runExtensionJob", "assembly.edit")) == 1



@pytest.mark.parametrize("step", ["attach", "read", "selection"])
def test_phase_attachment_requires_each_prerequisite_on_the_observed_revision(tmp_path, monkeypatch, step):
    from dataclasses import replace

    rig, _, args = phase_attach_rig(tmp_path, monkeypatch)
    capabilities = rig.srv.live.capabilities
    rig.srv.live.capabilities = replace(
        capabilities, assemblies=tuple(replace(e, revisions=("32.5.0",)) if e.step == step else e
                                       for e in capabilities.assemblies))
    result = rig.call("gear_attach", args)
    assert not result["ok"] and result["error"]["code"] == "not_qualified"
    assert f"attachment evidence for {step} " in result["error"]["message"]
    assert len(rig.sent("runExtensionJob", "assembly.edit")) == 1


def test_phase_attachment_refuses_wrong_landed_angle_and_holds_the_box(tmp_path, monkeypatch):
    rig, _, args = phase_attach_rig(tmp_path, monkeypatch)
    run = rig.world.run

    def slipped(data, change):
        result = run(data, change)
        if data["entry"] == "assembly.edit":
            result["read"]["frames"]["gear2"] = dict(result["read"]["frames"]["gear2"],
                                                     rotation=[1, 0, 0, 0, 1, 0, 0, 0, 1])
        return result

    rig.world.run = slipped
    out = rig.call("gear_attach", args)
    assert not out["ok"] and "expected 3.000000° from phaseTo P" in out["error"]["message"], out
    assert out["hold"] and state(rig).assembly.box.placement("W") is None


def test_attach_waits_for_pending_mutations_and_lands_only_on_its_box(tmp_path, monkeypatch):
    rig = attach_rig(tmp_path, monkeypatch)
    receipt = rig.bridge.receipt

    def pend_edit(record):
        if record["operation"] == "runExtensionJob":
            rig.bridge.done_after["runExtensionJob"] = 2 if record["write"] else 0
        return receipt(record)

    rig.bridge.receipt = pend_edit
    pending = rig.call("gear_attach", dict(ATTACH_ARGS, waitSeconds=0))
    assert pending["pending"], pending
    blocked = rig.call("gear_attach", ATTACH_ARGS)
    assert blocked["pendingJob"]["jobId"] == pending["jobId"], blocked
    load_another_design(rig)
    newer = rig.session.box
    landed = rig.call("gear_job", {"jobId": pending["jobId"], "waitSeconds": 5})
    assert landed["ok"] and landed["boxActive"] is False, landed
    assert rig.session.box is newer
    assert [p.gear for p in state(rig).assembly.box.placements] == ["P"]


@pytest.mark.parametrize("explicit", [False, True])
def test_attach_checks_the_initial_angle_when_requested(tmp_path, monkeypatch, explicit):
    rig = attach_rig(tmp_path, monkeypatch)
    run = rig.world.run

    def rotate_after_mating(data, change):
        result = run(data, change)
        if data["entry"] == "assembly.edit":
            frame = result["read"]["frames"]["gear1"]
            result["read"]["frames"]["gear1"] = dict(frame, rotation=[0, -1, 0, 1, 0, 0, 0, 0, 1])
        return result

    rig.world.run = rotate_after_mating
    args = dict(ATTACH_ARGS, turnDeg=30) if explicit else ATTACH_ARGS
    out = rig.call("gear_attach", args)
    assert out["ok"] is not explicit, out
    if explicit:
        assert "turnDeg" in out["error"]["message"] and state(rig).assembly.hold


@pytest.mark.parametrize("source", ["worker", "receipt", "existing"])
def test_attach_rejects_warnings_on_new_mates_and_preserves_existing_mates(tmp_path, monkeypatch, source):
    rig = attach_rig(tmp_path, monkeypatch)
    original = rig.world.outcome

    def warn(record):
        out = original(record)
        if source == "worker":
            out["result"]["mates"][0].update(code=1, warning=True)
        elif source == "receipt":
            out["created"]["mates"][0].update(error=1, warning=True)
        else:
            out["result"]["mates"].append({"name": "Existing mate", "code": 1, "warning": True, "suppressed": False})
        return out

    rig.edit_outcome = warn
    out = rig.call("gear_attach", ATTACH_ARGS)
    assert out["ok"] is (source == "existing"), out
    if source != "existing":
        assert "new mate" in out["error"]["message"] and state(rig).assembly.hold


def test_a_failed_attach_holds_the_assembly_and_requests_cleanup(tmp_path, monkeypatch):
    rig = attach_rig(tmp_path, monkeypatch)
    rig.world.fail = ("mate", "The attach mate failed.")
    failed = rig.call("gear_attach", ATTACH_ARGS)
    assert not failed["ok"] and failed["hold"]["changeId"] == failed["changeId"], failed
    assert rig.cleanups and not state(rig).assembly.box.placements


# -- pieces ------------------------------------------------------------------------------------------------------------


def _layout_build(rig_tmp, edit=None):
    """A layout part built by gear_assembly new over the fake, its read-back changed by ``edit`` first."""
    rig = Rig(rig_tmp)
    rig.layout_edit = edit
    return rig, rig.call("gear_assembly", {"action": "new", "shafts": SHAFTS + [
        {"id": "S3", "pointMm": [0, 30, 5], "axis": [1, 1, 0]}]})


def test_a_layout_part_built_as_the_worker_reads_it_back_is_taken(tmp_path):
    rig, out = _layout_build(tmp_path)
    assert out["ok"], out
    row = state(rig).gears["layout"]
    assert row.state == "built"
    sent = rig.sent("runExtensionJob", "part.build")[0]
    assert sent["extension"] == asv.DEV_EXTENSION
    geometry = live_assembly.layout_geometry(live_assembly.ap.layout_part_plan(rig.session.box))
    assert geometry.planes == ("S2 X Plane",) and geometry.axes == ("S1 Axis", "S2 Axis", "S3 Axis")


def _drop(key):
    def edit(result):
        result["read"].pop(key, None)
        result["readErrors"].pop(key, None)
    return edit


@pytest.mark.parametrize("edit, words", [
    (_drop("bodies"), "has no solid body count"),
    (lambda r: r["read"].update(bodies=1), "has 1 solid bodies"),
    (lambda r: r["read"].update(bodies=False), "has False solid bodies"),
    (lambda r: (r["read"].pop("bodies"), r["readErrors"].update(bodies="GetBodies2 refused.")),
     "could not read bodies: GetBodies2 refused."),
    (lambda r: (r["readErrors"].pop("volumeMm3"), r["read"].update(volumeMm3=12.5)), "volume reads 12.5"),
    (_drop("volumeMm3"), "neither a volume nor the reason"),
    (lambda r: r["read"]["features"].append(["Axis1", "RefAxis"]), "the reference axes 'S1 Axis', 'S2 Axis', "
                                                                    "'S3 Axis', 'Axis1'"),
    (lambda r: r["read"]["features"].remove(["S2 Axis", "RefAxis"]), "where the layout plan makes exactly"),
    (lambda r: r["read"]["features"].remove(["S2 X Plane", "RefPlane"]), "the reference planes none beyond"),
    (lambda r: r["read"]["features"].insert(len(TEMPLATE_TREE), ["Plane1", "RefPlane"]),
     "'Plane1', 'S2 X Plane' beyond"),
    (lambda r: r["read"].update(features=[x for x in r["read"]["features"] if x[1] != "RefPlane"]),
     "fewer than the template's 3 base planes"),
    (lambda r: r["read"].update(features={"S1 Axis": "RefAxis"}), "did not read back as [name, type] pairs"),
    (lambda r: (r["read"].pop("features"), r["readErrors"].update(features="The tree would not read.")),
     "The feature tree was not read back"),
    (lambda r: r.update(features=["S1 Axis"]), "The job reports it kept 'S1 Axis'"),
])
def test_a_layout_part_is_judged_on_what_was_measured_and_observed_and_fails_closed(tmp_path, edit, words):
    rig, out = _layout_build(tmp_path, edit)
    assert not out["ok"] and out["error"]["code"] == "verification_failed", out
    assert any(words in p for p in out["problems"]), out["problems"]
    assert state(rig).gears["layout"].state == "failed"
    assert not rig.call("gear_save", {"gears": ["layout"], "folder": rig.folder()})["ok"]


def test_a_layout_part_whose_volume_reads_zero_is_taken(tmp_path):
    def zero(result):
        result["readErrors"].pop("volumeMm3")
        result["read"]["volumeMm3"] = 0.0
    rig, out = _layout_build(tmp_path, zero)
    assert out["ok"], out


def test_a_layout_part_is_judged_as_one_not_as_a_gear():
    from gear_generator.jobs.result import JobResult
    planned = live_assembly.LayoutGeometry(planes=(), axes=("S1 Axis",), kept=("S1 Axis",))
    tree = TEMPLATE_TREE + [["S1 Axis", "RefAxis"]]
    clean = JobResult(schema=1, job="part.build", ok=True, features=("S1 Axis",),
                      read={"equations": [], "globals": {}, "features": tree, "featureStates": [],
                            "featureErrors": [], "rebuildStatus": 0, "sketches": {}, "bodies": 0,
                            "volumeMm3": 0.0, "saveFlag": True})
    expect = {"degrees": {}, "radians": {}, "valueTolerance": 1e-6}
    assert live_assembly.layout_problems(clean, expect, planned) == []
    solid = JobResult(**{**clean.__dict__, "read": dict(clean.read, bodies=1, volumeMm3=9717.1)})
    problems = live_assembly.layout_problems(solid, expect, planned)
    assert any("solid bod" in p for p in problems) and any("volume reads" in p for p in problems)
    assert any("not judged as a layout part" in p for p in live_assembly.layout_problems(clean, expect))


def test_nothing_the_assembly_tools_import_talks_to_solidworks():
    import subprocess
    import sys
    code = ("import sys; import gear_generator.mcp.live_assembly, gear_generator.mcp.live_server; "
            "bad = [m for m in sys.modules if m.split('.')[0] in ('pythoncom', 'win32com', 'pywintypes') "
            "or m in ('gear_generator.swcom', 'gear_generator.swbuild')]; print(bad); sys.exit(1 if bad else 0)")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_service_module_is_the_one_whose_routes_are_sent():
    assert asv.ENTRY_BUILD == live_config.STEP_ENTRIES["create"] and asv.ENTRY_EDIT == live_config.STEP_ENTRIES["mesh"]
    assert asv.ENTRY_READ == live_config.STEP_ENTRIES["read"]
    assert live_state.LAYOUT_ID == "layout"


def test_a_box_loaded_with_its_rows_is_placed_from_its_rows_and_meshed(tmp_path):
    rig = Rig(tmp_path)
    box = {"shafts": SHAFTS, "gears": [{"id": "P", "shaft": "S1", "atMm": 0, "module": 1.5, "teeth": 20,
                                        "faceWidthMm": 10, "boreMm": 5},
                                       {"id": "W", "shaft": "S2", "atMm": 0, "module": 1.5, "teeth": 60,
                                        "faceWidthMm": 10, "boreMm": 5}],
           "meshes": [{"a": "P", "b": "W"}]}
    assert rig.call("gear_box", {"action": "load", "box": box})["ok"]
    assert rig.call("gear_assembly", {"action": "new"})["ok"]
    assert rig.call("gear_save", {"gears": ["layout"], "folder": rig.folder()})["ok"]
    for gear in (P, W):
        assert rig.call("gear_make", gear)["ok"]
    assert rig.call("gear_save", {"gears": ["P", "W"]})["ok"]
    assert rig.call("gear_place", {"gear": "P"})["shaft"] == "S1"
    assert rig.call("gear_place", {"gear": "W", "phaseTo": "P"})["shaft"] == "S2"
    meshed = rig.call("gear_mesh", {"a": "P", "b": "W"})
    assert meshed["ok"] and meshed["mesh"]["name"] == "P meshes W"
    assert rig.call("gear_box", {"action": "get"})["box"]["meshes"] == [{"a": "P", "b": "W"}]


def _cli(tmp_path, args, lines=()):
    import subprocess
    import sys
    env = dict(os.environ, XDG_STATE_HOME=str(tmp_path / "state"), PYTHONIOENCODING="utf-8")
    env.pop(live_config.ENVIRONMENT, None)
    data = b"".join(json.dumps(m).encode("utf-8") + b"\n" for m in lines)
    done = subprocess.run([sys.executable, "-m", "gear_generator.mcp", *args], input=data, capture_output=True,
                          env=env, timeout=120)
    return done


def test_the_cli_on_stdio_lists_and_refuses_as_its_capabilities_file_says(tmp_path):
    record = {"schema": live_config.SCHEMA, "schemaVersion": 1, "assemblies": steps(selection=None),
              "service": {"extension": asv.DEV_EXTENSION}, "workerEntries": ALL_ENTRIES}
    path = tmp_path / "caps.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    listed = _cli(tmp_path, ["--live", "--capabilities", str(path), "--tools"])
    assert listed.returncode == 0, listed.stderr
    names = [t["name"] for t in json.loads(listed.stdout.decode("utf-8"))["tools"]]
    assert names[5:] == ["gear_make", "gear_save", "gear_discard", "gear_job", "gear_assembly", "gear_place",
                         "gear_mesh"]
    plain = _cli(tmp_path, ["--live", "--tools"])
    assert [t["name"] for t in json.loads(plain.stdout.decode("utf-8"))["tools"]][5:] == [
        "gear_make", "gear_save", "gear_discard", "gear_job"]

    messages = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                 "params": {"name": "gear_assembly", "arguments": {"action": "new", "shafts": SHAFTS}}},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "gear_attach", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "gear_selection",
                                                                               "arguments": {}}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                 "params": {"name": "gear_assembly", "arguments": {"action": "get"}}}]
    run = _cli(tmp_path, ["--live", "--capabilities", str(path)], messages)
    assert run.returncode == 0, run.stderr
    answers = {a["id"]: a for a in (json.loads(line) for line in run.stdout.decode("ascii").splitlines())}
    assert "gear_assembly" in answers[1]["result"]["instructions"]
    new = answers[2]["result"]["structuredContent"]
    assert new["error"]["code"] == "no_grant", "nothing is sent without the agent's grant"
    assert answers[3]["error"]["message"].startswith("gear_attach is not offered: the capabilities record must qualify face attachment")
    assert answers[4]["error"]["message"].startswith("gear_selection is not offered")
    assert answers[5]["result"]["structuredContent"]["assembly"] is None, "a refused new holds nothing"
