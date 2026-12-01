"""Drive M2 Session A on Windows through one granted SW-Agent service connection.

Capture a fresh, full sw_status payload from the intended bridge in --status.
After this process connects, mint a modifies-models service grant for gear-generator
in the owning MCP session and write its token to --grant-file. Review the three-part
save in the tray. A second review for the assembly follows the whole-assembly check.
The JSONL evidence contains live identities and local paths. Use a private location.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import sys
import time
from dataclasses import asdict

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from gear_generator.jobs import assembly_plan as ap, assembly_service as asv, parts, service
from gear_generator.jobs import inspection, inspection_service
from gear_generator.jobs.locators import check_document_ref
from gear_generator.jobs.transport import StillPending, new_request_key
from gear_generator.mcp import box as boxes, live_assembly, live_config, live_state, live_tools, tools
from gear_generator.store import same_path
from parts_qualification import receipt_of, take_grant


EXTENSION = "gear-generator-m2-dev"
SERVICE = "gear-generator"
OPERATIONS = ("runExtensionJob", "runSnippet", "describeDocument", "runQuery")
NAMES = ("Layout.sldprt", "P.sldprt", "W.sldprt")
ASSEMBLY_NAME = "Session-A.sldasm"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def fixture():
    shafts = [{"id": shaft, "pointMm": [x, 0, 0], "axis": "Z+"} for shaft, x in (("S1", 0), ("S2", 60))]
    common = dict(kind="spur", module=1.5, faceWidthMm=10, boreMm=5, drive="D", flatMm=4.5,
                  process="printed", nozzleMm=0.4)
    gears = {gear: dict(common, teeth=teeth) for gear, teeth in (("P", 20), ("W", 60))}
    spec = boxes.spec_from_box({"schema": boxes.SCHEMA, "shafts": shafts, "process": "printed", "nozzleMm": 0.4,
                                "gears": [dict(design, id=gear, shaft=shaft)
                                          for (gear, design), shaft in zip(gears.items(), ("S1", "S2"))]})
    return ap.new_box(spec), gears


def check_status(status):
    require(status.get("connection") == "attached" and status.get("state") == "ready",
            "SW-Agent must report an attached and ready worker.")
    require(not (status.get("dialog") or status.get("userDialog") or status.get("notResponding")),
            "SW-Agent reports a dialog or an unresponsive SolidWorks attachment.")
    health = status.get("health")
    require(not (isinstance(health, dict) and health.get("state") == "restart_recommended"),
            "SW-Agent recommends a SolidWorks restart.")
    capabilities = status.get("writeCapabilities", {})
    revision = status.get("solidWorks", {}).get("revision")
    require(bool(revision) and capabilities.get("solidWorksRevision") == revision
            and "agent-v1" in capabilities.get("acceptedContracts", ()),
            "The status payload lacks this attachment's agent-v1 capabilities.")
    for name in ("isolatedPartCreation", "firstSaveSet", "isolatedAssemblyCreation", "liveAssemblyEdit"):
        route = capabilities.get(name, {})
        require(route.get("state") == "conditional" and "agent-managed" in route.get("agentV1RecoveryPolicies", ()),
                f"SW-Agent does not advertise {name} for agent-managed use: {route}")
    save = capabilities["firstSaveSet"]
    require(save.get("approvalPolicy") == "tray-confirmation"
            and save.get("qualification", {}).get("state") == "verified"
            and save["qualification"].get("revision") == revision,
            f"The installed gate has no verified first-save set with tray review for {revision}: {save}")
    return revision


class Run:
    def __init__(self, transport, evidence, wait, revision):
        self.transport, self.evidence, self.wait, self.revision = transport, evidence, wait, revision
        self.session = None
        self.completed = []

    def log(self, stage, **fields):
        self.evidence.write(json.dumps(dict(stage=stage, **fields), ensure_ascii=True, allow_nan=False) + "\n")
        self.evidence.flush()

    def complete(self, stage, **fields):
        self.completed.append(stage)
        self.log(stage, event="verified", **fields)

    def send(self, label, key, submit, *, tray=None):
        self.log(label, event="request", requestKey=key)
        try:
            result = submit()
            self.log(label, event="receipt", receipt=receipt_of(result), queueReceipt=result.queue_receipt)
            if result.pending:
                if tray is not None:
                    print(f"Review change {result.change_id} in SW-Agent's tray for {', '.join(tray)}.",
                          flush=True)
                result = self.transport.settle(result.job_id, wait_seconds=self.wait)
                self.log(label, event="settled", receipt=receipt_of(result), queueReceipt=result.queue_receipt)
        except service.OutcomeUnread as error:
            self.log(label, event="unread", receipt=receipt_of(error.result))
            raise
        except StillPending as error:
            self.log(label, event="pending", receipt=receipt_of(service.ServiceResult("poll", error.payload)))
            raise
        require(result.succeeded, f"{label} failed ({result.error_code or result.state}): {result.error_message or ''}")
        require(result.request_key == key and result.client == SERVICE and result.session_label,
                f"{label} lacks the expected service and grant attribution.")
        if self.session is None:
            self.session = result.session_label
        require(result.session_label == self.session, f"{label} was attributed to a different grant owner.")
        return result

    def operation(self, label, operation, data, *, tray=None):
        key = new_request_key()
        return self.send(label, key, lambda: self.transport.submit_operation(operation, data, request_key=key),
                         tray=tray)

    def describe(self, label, ref):
        answer = self.operation(label, "describeDocument", {"target": ref})
        outcome = live_tools._outcome(answer)
        doc = live_tools._document(outcome)
        require(doc.get("documentRef") == ref and doc.get("visible") is True,
                f"{label} did not resolve the owned visible document {ref}.")
        return outcome, doc

    def part(self, state, gear, job_text, *, verify=None):
        data = json.loads(job_text)
        key = data["requestKey"]
        route = service.ExtensionRoute(entry="part.build", extension=EXTENSION,
                                       purpose=f"M2 Session A: build {gear} as a new untitled part.",
                                       summary=[f"Build the Session A {gear} part without saving."],
                                       params={"preferences": list(live_config.BUILD_PREFERENCES)})
        state.gears[gear] = row = live_state.LiveGear(gear, gear, {}, key)
        result = self.send(f"build {gear}", key, lambda: self.transport.submit(job_text, route, request_key=key))
        job = live_state.LiveJob(key, live_state.MAKE, (gear,), job_id=result.job_id, change_id=result.change_id,
                                 detail={"expect": data["expect"], "verify": verify})
        landed = live_tools.land_make(state, job, result)
        self.log(f"build {gear}", event="judgement", result=landed)
        require(landed.get("ok") and row.artifact_ref and row.change_id and row.revision == self.revision,
                f"Build {gear} could not be verified as an owned part on {self.revision}.")
        check_document_ref(row.document_ref)
        _, described = self.describe(f"describe built {gear}", row.document_ref)
        require(described.get("type") == 1 and described.get("path") == "", f"{gear} is not an untitled part.")
        self.complete(f"build {gear}", changeId=row.change_id, documentRef=row.document_ref)
        return row.document_ref

    def assembly(self, label, request):
        key = request.request_key
        self.log(label, event="plan", params=dict(request.params), notes=request.notes, job=request.job)
        answer = self.send(label, key, lambda: self.transport.submit(request.job, request.route, request_key=key))
        landed = asv.land(request, answer)
        self.log(label, event="judgement", ok=landed.ok, notes=landed.notes, problems=landed.problems,
                 record=asdict(landed.record) if landed.record is not None else None,
                 turnTest=asdict(landed.turn_test) if landed.turn_test is not None else None)
        require(landed.ok and landed.record is not None and landed.result.revision == self.revision, landed.sentence())
        if request.kind == asv.ENTRY_BUILD:
            ref = landed.record.document.document_ref
            require(answer.change_id and any(row.get("artifactRef") and row.get("changeId") == answer.change_id
                    and row.get("document", {}).get("documentRef") == ref for row in answer.artifacts),
                    "The assembly creation receipt did not identify an owned artifact.")
        return landed


def first_save(run, label, folder, refs, names):
    require(len(set(refs)) == len(names), "The first-save targets are not distinct owned documents.")
    destinations = [str(folder / name) for name in names]
    require(all(not os.path.lexists(path) for path in destinations), "A first-save destination already exists.")
    run.log(label, event="plan", documentRefs=refs, destinations=destinations)
    calls = [f"Kit.Docs.FirstSaveOwned({json.dumps(ref)}, SwPath.FromString({json.dumps(path)}));"
             for ref, path in zip(refs, destinations)]
    answer = run.operation(label, "runSnippet",
                           {"purpose": f"M2 Session A: {label}.",
                            "effects": "writes-new-files", "targets": refs, "outputFolder": str(folder),
                            "params": {"fileNames": list(names), "overwrite": False},
                            "writeContract": "agent-v1", "recoveryPolicy": "agent-managed",
                            "code": "\n".join(calls)}, tray=destinations)
    files = live_tools._outcome(answer).get("files", [])
    require(answer.change_id and answer.change_outcome == "success" and len(files) == len(destinations),
            f"The first-save set did not report {len(destinations)} verified files.")
    for ref, path, row in zip(refs, destinations, files):
        doc = row.get("document", {})
        require(row.get("status") == "saved" and row.get("verified") is True
                and row.get("previousDocumentRef") == ref and doc.get("documentRef") == ref
                and same_path(row.get("destination", ""), path) and same_path(doc.get("path", ""), path)
                and row.get("savedVerificationCopy") and row.get("nativeSha256")
                and Path(path).is_file(), f"The first-save set did not verify the native path {path}.")
    return answer.change_id, files


def check_interference(run, record, described, observed):
    label = "whole-assembly interference"
    request = inspection_service.build_request(record, described, new_request_key(), extension=EXTENSION,
                                               interference=inspection.InterferenceRequest(), observed=observed)
    run.log(label, event="plan", job=request.job, params=request.inspection.params())
    key = request.request_key
    result = run.send(label, key, lambda: run.transport.submit(request.job, request.route, request_key=key))
    landed = inspection_service.land(request, result)
    run.log(label, event="judgement", result=asdict(landed))
    require(landed.ok and landed.change_id and landed.verdict is not None,
            "The whole-assembly interference check failed. " + " ".join(landed.lines()))
    checks = landed.verdict.interference
    require(len(checks) == 1 and checks[0].whole_assembly and checks[0].at == inspection.AT_STATIC
            and checks[0].clear and checks[0].count == 0,
            "SolidWorks did not verify zero interference regions across the whole assembly.")
    require(result.landed(request_key=key, job=request.kind).result.revision == run.revision,
            "The interference report names a different SolidWorks revision.")
    run.complete(label, changeId=landed.change_id, regions=checks[0].count)


def perform(run, folder):
    box, gears = fixture()
    plan = ap.layout_part_plan(box.spec)
    geometry = live_assembly.layout_geometry(plan)
    state = live_state.LiveState()
    refs = [run.part(state, "layout", live_assembly.layout_job(plan, new_request_key()),
                     verify=lambda built, expect: live_assembly.layout_problems(built, expect, geometry))]
    for gear, design in gears.items():
        refs.append(run.part(state, gear, parts.part_build_job(tools.gear_spec(design), new_request_key())))
    for gear, ref in zip(("layout", "P", "W"), refs):
        _, doc = run.describe(f"pre-save {gear}", ref)
        require(doc.get("type") == 1 and doc.get("path") == "", f"{gear} changed before its first save.")
    part_save_id, files = first_save(run, "first-save parts", folder, refs, NAMES)
    layout_path, p_path, w_path = part_paths = [row["destination"] for row in files]
    run.complete("first-save parts", changeId=part_save_id, paths=part_paths)

    box = ap.with_layout(box, layout_path)
    p_plan = ap.place_plan(box, "P", p_path, on_shaft="S1", at_mm=0, hold=ap.HOLD_TURNING)
    created = run.assembly("place P", asv.build_request(p_plan, new_request_key(), extension=EXTENSION))
    ref = created.record.document.document_ref
    run.complete("place P", changeId=created.change_id, documentRef=ref)
    described, _ = run.describe("describe for W", ref)
    w_plan = ap.place_plan(p_plan.box, "W", w_path, on_shaft="S2", at_mm=0, hold=ap.HOLD_TURNING, phase_to="P")
    placed = run.assembly("place W", asv.edit_request(w_plan, created.record, described, new_request_key(),
                                                     extension=EXTENSION))
    run.complete("place W", changeId=placed.change_id, documentRef=ref)
    described, _ = run.describe("describe before mesh", ref)
    before = run.assembly("read before mesh", asv.read_request(placed.record, described, new_request_key(),
                                                               extension=EXTENSION))
    mesh = ap.mesh_plan(w_plan.box, "P", "W", read_frames=before.read_frames(w_plan.box))
    run.log("mesh P and W", event="centre distance", neededMm=mesh.centre[0], readMm=mesh.centre[1])
    require(mesh.mesh.ratio == (20, 60) and not mesh.mesh.same and mesh.turn_test is not None
            and all(math.isclose(value, 60, rel_tol=0, abs_tol=ap.FRAME_TOLERANCE) for value in mesh.centre),
            "The planned mesh is not the required external 20:60 pair with a turn test.")
    meshed = run.assembly("mesh P and W", asv.edit_request(mesh, before.record, described, new_request_key(),
                                                          extension=EXTENSION, observed=before))
    turn = meshed.turn_test
    require(turn is not None and turn.ok and turn.drive == "P" and turn.step_deg == 30
            and turn.drive_sense_measured and set(turn.back) == {"P", "W"} and all(turn.back.values())
            and not turn.left and not turn.trouble
            and turn.put_back_carried and not turn.put_back_failed,
            "The mesh's receipt did not verify the 30-degree drive and restoration.")
    steps = {row["step"] for row in turn.put_back}
    require({"read the Equation Manager after the turn test", "read the mates after the turn test"} <= steps,
            "The turn-test receipt did not show the checks for temporary equations and mates.")
    angles = {row.gear: row for row in turn.gears}
    require(set(angles) == {"P", "W"} and all(angles[g].ok and angles[g].expected_deg == angle
            and math.isclose(angles[g].measured_deg, angle, rel_tol=0, abs_tol=math.degrees(ap.TURN_TOLERANCE))
            for g, angle in (("P", 30), ("W", -10))),
            "The mesh's reported turns differ from P +30 and W -10 degrees.")
    described, _ = run.describe("describe after mesh", ref)
    after = run.assembly("read after mesh", asv.read_request(meshed.record, described, new_request_key(),
                                                             extension=EXTENSION))
    check_readback(before, after, mesh.mesh.name)
    run.complete("place and mesh", changeId=meshed.change_id, documentRef=ref)

    described, _ = run.describe("describe for interference", ref)
    check_interference(run, after.record, described, after)
    _, doc = run.describe("describe before assembly save", ref)
    require(doc.get("type") == 2 and doc.get("path") == "", "The owned assembly is no longer untitled.")
    save_id, (saved,) = first_save(run, "first-save assembly", folder, [ref], [ASSEMBLY_NAME])
    require(save_id != part_save_id, "The assembly save did not get a separate SW-Agent change.")
    described, doc = run.describe("describe saved assembly", ref)
    require(same_path(doc.get("path", ""), saved["destination"]),
            "SW-Agent's description did not confirm the assembly's new live path.")
    reopened = saved["savedVerificationCopy"]
    result = run.operation("read saved assembly dependencies", "runQuery", {
        "code": f"References({json.dumps(reopened)}).Where(x => x.Exists).Select(x => x.Path.WindowsPath).ToArray()",
    })
    resolved = live_tools._outcome(result).get("value")
    require(isinstance(resolved, list) and all(isinstance(path, str) for path in resolved)
            and len(resolved) == len(part_paths)
            and all(sum(same_path(wanted, path) for path in resolved) == 1 for wanted in part_paths),
            "The reopened verification copy did not report all three saved part dependencies.")
    final = run.assembly("read saved assembly", asv.read_request(after.record, described, new_request_key(),
                                                                 extension=EXTENSION))
    check_readback(before, final, mesh.mesh.name)
    run.complete("first-save assembly", changeId=save_id, path=saved["destination"])
    health = run.operation("health", "runQuery", {"code": "Health().Where(d => d.Problems.Count > 0).ToArray()"})
    require(live_tools._outcome(health).get("value") == [], "SW-Agent reported document health problems.")
    run.log("session A", event="passed", documentRef=ref, meshChangeId=meshed.change_id, saveChangeId=save_id)


def check_readback(before, after, mesh_name):
    rows = after.record.components
    occurrences = after.occurrences
    require(len(rows) == 3 and len(occurrences) == 3, "The read must show exactly three top-level occurrences.")
    for row in rows:
        matched = [o for o in occurrences if o.get("name") == row.name and same_path(o.get("path", ""), row.path)]
        require(len(matched) == 1 and matched[0].get("fixed") is (not bool(row.gear)),
                f"The final read did not confirm the expected fixed state and source for {row.handle}.")
    gears = {row.handle: row.gear for row in rows if row.gear}
    require(set(gears.values()) == {"P", "W"}, "The assembly record did not identify P and W.")
    problems = asv.free_to_turn({handle: after.constrained.get(handle) for handle in gears}, gears.__getitem__)
    require(not problems, f"The final read did not verify free rotation: {problems}")
    before_mates = Counter(mate.name for mate in before.result.mates)
    after_mates = Counter(mate.name for mate in after.result.mates)
    require(all(count == 1 for count in before_mates.values()) and mesh_name not in before_mates
            and after_mates == before_mates + Counter({mesh_name: 1}),
            "The final read did not show exactly one gear mate added to the original unique mates.")
    flagged = [mate.name for mate in after.result.mates if mate.suppressed or mate.code]
    require(not flagged, f"The final read showed suppressed or flagged mates: {flagged}")
    require(set(before.frames) == set(after.frames) == {row.handle for row in rows},
            "The reads must carry the same three component frames.")
    for handle, initial in before.frames.items():
        final = after.frames[handle]
        require(max(abs(a - b) for a, b in zip(initial.at, final.at)) <= ap.FRAME_TOLERANCE
                and max(abs(a - b) for a, b in zip(initial.rotation, final.rotation)) <= asv.ROTATION_TOLERANCE,
                f"{handle} did not return to its pre-mesh frame.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance")
    parser.add_argument("--owner-token-file", required=True)
    parser.add_argument("--status", type=Path, required=True)
    parser.add_argument("--grant-file", required=True)
    parser.add_argument("--output", type=Path, required=True, help="New absolute Windows scratch directory")
    parser.add_argument("--evidence", type=Path, required=True, help="New private JSONL evidence outside --output")
    parser.add_argument("--grant-wait", type=int, default=180)
    parser.add_argument("--wait", type=int, default=180)
    args = parser.parse_args()
    require(os.name == "nt", "Run the driver using Windows Python.")
    status = json.loads(args.status.read_text(encoding="utf-8-sig"))
    revision = check_status(status)
    require(args.output.is_absolute() and not args.output.exists(), "--output must be a new absolute Windows path.")
    owner = service.load_owner_token(args.owner_token_file)
    with args.evidence.open("x", encoding="utf-8") as evidence:
        with service.ServiceTransport(instance=args.instance, service_name=SERVICE, owner_token=owner,
                                      operations=OPERATIONS) as transport:
            run = Run(transport, evidence, args.wait, revision)
            require(set(OPERATIONS) <= set(transport.agreement.operations),
                    "The connected SW-Agent service did not agree to every required operation.")
            since = time.time()
            print(f"Connected as {SERVICE}. Mint a modifies-models grant for the edit and first-save routes and write it to {args.grant_file}.",
                  flush=True)
            grant, note = take_grant(args.grant_file, args.grant_wait, since)
            try:
                require(grant is not None, note)
                transport.set_grant(grant)
                run.log("preflight", solidWorks=status["solidWorks"], status={name: status["writeCapabilities"][name]
                        for name in ("isolatedPartCreation", "firstSaveSet", "isolatedAssemblyCreation",
                                     "liveAssemblyEdit")})
                args.output.mkdir()
                perform(run, args.output)
            except Exception as error:
                run.log("session A", event="partial" if run.completed else "stopped",
                        completed=run.completed, error=str(error))
                raise


if __name__ == "__main__":
    main()
