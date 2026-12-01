"""Qualify the PLAN-MCP §2.8 assembly Right plane on an explicitly disposable copy."""
from __future__ import annotations

import argparse
from dataclasses import asdict, replace
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import time

from m2_session_a import EXTENSION as M2_EXTENSION, Run, require, receipt_of, take_grant
from gear_generator.jobs import assembly_plan, assembly_service, inspection_service, service
from gear_generator.jobs.transport import StillPending, new_request_key
from gear_generator.mcp import live_tools
from gear_generator.store import same_path


ROOT = Path(__file__).resolve().parents[2]
EXTENSION = "gear-generator-asm-plane-dev"
OPERATIONS = ("describeDocument", "runExtensionJob", "runQuery")
PURPOSE = "Probe the temporary gear drive against the disposable assembly's own Right plane."
WORKER_FILES = (
    "GearGenerator.Assembly.DevBundle.dll", "GearGenerator.Assembly.Worker.dll",
    "GearGenerator.Assembly.dll", "GearGenerator.Worker.dll", "GearGenerator.Jobs.dll",
    "GearGenerator.Locators.dll",
)


def replace_in(path, old, new):
    source = path.read_text(encoding="utf-8")
    require(source.count(old) == 1, f"{path.name}: the probe's expected source changed.")
    path.write_text(source.replace(old, new), encoding="utf-8")


def patch_overlay(assembly):
    replace_in(assembly / "AssemblyJobReader.cs",
               'if (test.Against.Kind == MateRefKind.AssemblyPlane)\n            throw Refuse',
               'var planeProbe = onDemand && test.Against.Text == "asm:plane3";\n'
               '        if (!planeProbe && test.Against.Kind == MateRefKind.AssemblyPlane)\n            throw Refuse')
    replace_in(assembly / "AssemblyJobReader.cs",
               'if (test.Against.Text != AssemblyFindings.LayoutRightPlane)',
               'if (!planeProbe && test.Against.Text != AssemblyFindings.LayoutRightPlane)')
    replace_in(assembly / "AssemblyJobReader.cs", '        Uses(job, known, test.Against.Handle, null);',
               '        if (!planeProbe)\n            Uses(job, known, test.Against.Handle, null);')
    replace_in(assembly / "TurnTestRun.cs",
               'var layout = sw.ComponentFrame(test.Against.Handle);',
               '''var planeProbe = test.Against.Text == "asm:plane3";
        if (planeProbe && (sw.MateStates().Any(m => m.Name.Equals(test.MateName, StringComparison.OrdinalIgnoreCase)) ||
            sw.Equations().Any(row => row.Text.Contains(test.GlobalName, StringComparison.OrdinalIgnoreCase) ||
                                      row.Text.Contains(test.MateName, StringComparison.OrdinalIgnoreCase))))
            throw new SolidWorksRefusalException("The probe's temporary names already occur in a mate or equation.");
        var layout = planeProbe ? Frame.Identity : sw.ComponentFrame(test.Against.Handle);''')


def package_hashes(package):
    actual = list((package / "worker").iterdir())
    require({p.name for p in actual} == set(WORKER_FILES) and all(p.is_file() for p in actual),
            "The package's worker files do not match the expected DLLs.")
    paths = ("extension.json", *(f"worker/{name}" for name in WORKER_FILES))
    return {path: hashlib.sha256((package / path).read_bytes()).hexdigest() for path in paths}


def read_pin(pin):
    expected = json.loads(pin.read_text(encoding="utf-8"))
    require(expected == package_hashes(pin.parent / "package"), "The staged package no longer matches its hashes.")
    return expected


def stage(folder, sdk, interop):
    """Compile a source copy with a narrowly scoped experimental override."""
    require(folder.is_absolute() and not folder.exists(), "Use a new absolute staging directory.")
    copy = folder / "source"
    copy.mkdir(parents=True)
    shutil.copy2(ROOT / "global.json", copy)
    projects = ("Assembly", "Assembly.DevBundle", "Assembly.Worker", "Jobs", "Locators", "Worker")
    for project in projects:
        source = ROOT / "csharp" / f"GearGenerator.{project}"
        shutil.copytree(source, copy / "csharp" / source.name, ignore=shutil.ignore_patterns("bin", "obj"))
    patch_overlay(copy / "csharp/GearGenerator.Assembly")
    bundle = copy / "csharp/GearGenerator.Assembly.DevBundle"
    package = folder / "package"
    command = ["pwsh", "-NoProfile", "-File", str(bundle / "stage-dev-bundle.ps1"),
               "-SwAgentReferenceDir", str(sdk), "-SwInteropDir", str(interop),
               "-Package", str(package), "-ArtifactsPath", str(folder / "artifacts")]
    subprocess.run(command, cwd=copy, check=True)
    path = package / "extension.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["id"] = EXTENSION
    manifest["name"] = "Gear Generator assembly plane probe"
    manifest["description"] = "Disposable fixture qualification of asm:plane3 as a temporary drive reference."
    manifest["worker"]["entries"] = [row for row in manifest["worker"]["entries"] if row["name"] == "assembly.turn"]
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    pin = folder / "package-sha256.json"
    pin.write_text(json.dumps(package_hashes(package), indent=2) + "\n", encoding="utf-8")
    print(f"Final package hashes written to {pin}", flush=True)
    print(f'Map developmentExtensions."{EXTENSION}" to {package}', flush=True)


def fixture_data(path, assembly_path):
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    passed = [e for e in events if e.get("stage") == "session A" and e.get("event") == "passed"]
    rows = [e for e in events if e.get("stage") == "read saved assembly" and e.get("event") == "judgement"]
    require(len(passed) == len(rows) == 1 and rows[0].get("ok") is True,
            "Use a successful M2 Session A evidence log for this attachment.")
    data = rows[0]["record"]
    record = assembly_service.AssemblyRecord(
        assembly_service.AssemblyDocument(**data["document"]),
        tuple(assembly_service.ComponentRow(**row) for row in data["components"]),
        tuple(assembly_service.MateRow(**row) for row in data["mates"]),
    )
    require(record.document.document_ref == passed[0]["documentRef"]
            and bool(record.document.path) and same_path(record.document.path, str(assembly_path)),
            "The explicit scratch path does not match Session A's saved assembly and document identity.")
    require(bool(record.document.configuration and record.document.configuration.strip()),
            "Session A's saved assembly read did not record the active configuration.")
    pinion, wheel = (next(row for row in record.components if row.gear == gear) for gear in ("P", "W"))
    handles = (pinion.handle, wheel.handle)
    # Session A's P is on world Z+ and starts at 90°. Lowering the drive's angle by 30° should turn P by +30°.
    turn = assembly_plan.TurnTest("P", pinion.handle, f"{pinion.handle}:plane2", "asm:plane3",
                                 "", "", 90, -30, 30, True,
                                 ("P", "W"), handles, {"P": 1, "W": -1/3}, {"P": 30, "W": -10})
    return record, turn


def check_status(status):
    require(status.get("connection") == "attached" and status.get("state") == "ready",
            "SW-Agent must report an attached and ready worker.")
    require(not (status.get("dialog") or status.get("userDialog") or status.get("notResponding")
                 or (status.get("health") or {}).get("state") == "restart_recommended"),
            "Resolve the reported SolidWorks dialog or health problem first.")
    caps = status.get("writeCapabilities", {})
    route = caps.get("liveAssemblyEdit", {})
    revision = status.get("solidWorks", {}).get("revision")
    require(bool(revision) and caps.get("solidWorksRevision") == revision
            and route.get("state") == "conditional" and "agent-v1" in route.get("acceptedContracts", ())
            and "agent-managed" in route.get("agentV1RecoveryPolicies", ()),
            "The current SW-Agent attachment does not advertise an agent-v1 live assembly edit.")
    return revision


def submit_probe(run, request):
    key = request.request_key
    label = "assembly plane drive"
    run.log(label, event="plan", request=request.input())
    try:
        answer = run.transport.submit(request.job, request.route, request_key=key)
    except service.AcknowledgementLost:
        try:
            answer = run.transport.recover(key, wait_seconds=0)
        except StillPending as pending:
            answer = service.ServiceResult("poll", pending.payload)
    deadline = time.monotonic() + run.wait
    observed_approval = False
    while True:
        run.log(label, event="receipt", receipt=receipt_of(answer), queueReceipt=answer.queue_receipt)
        if answer.state == service.CONFIRMING and not observed_approval:
            observed_approval = True
            cancelled = run.transport.cancel(answer.job_id)
            run.log(label, event="unexpected-confirmation", receipt=receipt_of(cancelled))
        if not answer.pending:
            break
        if time.monotonic() >= deadline:
            raise StillPending(f"Probe job {answer.job_id} is still pending.", job_id=answer.job_id,
                               payload=answer.payload)
        time.sleep(0.25)
        answer = run.transport.poll(answer.job_id)
    require(not observed_approval, "The assembly edit entered tray confirmation.")
    require(answer.request_key == key and answer.client == run.transport.service_name
            and answer.session_label == run.session and bool(answer.change_id),
            "The receipt does not identify the delegated request and owning service session.")
    return answer


def check_completed_receipt(answer, revision, actual_revision):
    receipt = receipt_of(answer).get("outcome", {})
    require(actual_revision == revision and answer.change_outcome == "success"
            and receipt.get("writeContract") == "agent-v1" and receipt.get("route") == "live-assembly-edit"
            and answer.act_dispatched is True,
            "The probe has no successful agent-v1 live assembly edit receipt for the intended revision.")


def name_drive(turn, request_key):
    suffix = request_key.removeprefix("gj-")
    return replace(turn, global_name=f"GG_AsmPlane_{suffix}", mate_name=f"GG_AsmPlane_{suffix}_P")


def perform(run, record, turn, carried):
    described, doc = run.describe("describe scratch assembly", record.document.document_ref)
    require(doc.get("type") == 2 and same_path(doc.get("path", ""), record.document.path),
            "The target is no longer the same disposable saved assembly.")
    require(doc.get("configuration") == record.document.configuration,
            "The active assembly configuration differs from the one saved by Session A.")
    dirty = doc.get("dirty")
    require(isinstance(dirty, bool) and (not carried or dirty),
            "The save flag must be readable, and the carried-component fixture must start dirty.")
    key = new_request_key()
    turn = name_drive(turn, key)
    request = inspection_service.build_request(
        record, described, key, extension=M2_EXTENSION, turn=turn, purpose=PURPOSE)
    request = replace(request, route=replace(request.route, extension=EXTENSION))
    answer = submit_probe(run, request)
    landed = inspection_service.land(request, answer)
    run.log("assembly plane drive", event="judgement", **asdict(landed))
    require(landed.ok and landed.equations_restored is True and landed.selection_restored is True
            and not landed.unprotected_components and not landed.dirty_components,
            "The gate or the production inspection judge could not verify restoration. " + " ".join(landed.lines()))
    result = answer.landed(request_key=request.request_key, job=request.kind).result
    check_completed_receipt(answer, run.revision, result.revision)
    verdict = landed.verdict.turn
    measured = {gear.gear: gear.measured_deg for gear in verdict.gears if gear.back is True}
    require(set(measured) == {"P", "W"} and all(
        measured[g] is not None and math.isclose(
            measured[g], expected, abs_tol=math.degrees(turn.tolerance_rad), rel_tol=0)
        for g, expected in (("P", 30), ("W", -10))), "Expected P +30°, W −10°, and both frames restored.")
    if carried:
        require(carried in landed.no_net_change.carried,
                f"The gate did not report the fixture's occurrence {carried} moved and returned.")
    require(landed.save_flag_set is (not dirty), "The gate did not confirm the expected save-flag transition.")
    _, after = run.describe("describe restored assembly", record.document.document_ref)
    require(after.get("dirty") is True and same_path(after.get("path", ""), record.document.path)
            and after.get("configuration") == doc.get("configuration"),
            "The restored assembly lost its identity, configuration or modified state.")
    health = run.operation("health", "runQuery", {"code": "Health().Where(d => d.Problems.Count > 0).ToArray()"})
    require(live_tools._outcome(health).get("value") == [], "SW-Agent reported document health problems.")
    run.complete("assembly plane probe", solidWorks=run.revision, changeId=answer.change_id,
                 reference=turn.against, measured=measured, carried=landed.no_net_change.carried,
                 initiallyDirty=dirty, saveFlagSet=landed.save_flag_set)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    build = modes.add_parser("stage", help="Build the isolated experimental development package.")
    build.add_argument("--folder", required=True, type=Path)
    build.add_argument("--sdk", required=True, type=Path)
    build.add_argument("--interop", required=True, type=Path)
    live = modes.add_parser("live", help="Run one serialized live edit on the specified scratch assembly.")
    live.add_argument("--confirm-disposable-assembly", required=True, action="store_true")
    live.add_argument("--instance")
    live.add_argument("--owner-token-file", required=True)
    live.add_argument("--grant-file", required=True)
    live.add_argument("--status", required=True, type=Path)
    live.add_argument("--package-pin", required=True, type=Path)
    live.add_argument("--session-a", required=True, type=Path)
    live.add_argument("--assembly", required=True, type=Path)
    live.add_argument("--expect-carried", metavar="NAME2")
    live.add_argument("--evidence", required=True, type=Path)
    live.add_argument("--wait", type=int, default=180)
    args = parser.parse_args()
    require(os.name == "nt", "Use Windows Python.")
    if args.mode == "stage":
        stage(args.folder, args.sdk, args.interop)
        return
    require(args.assembly.is_absolute() and args.assembly.suffix.lower() == ".sldasm",
            "--assembly must be the absolute path of the saved scratch assembly.")
    require(args.wait > 0, "--wait must be positive.")
    record, turn = fixture_data(args.session_a, args.assembly)
    hashes = read_pin(args.package_pin)
    status = json.loads(args.status.read_text(encoding="utf-8-sig"))
    revision = check_status(status)
    owner = service.load_owner_token(args.owner_token_file)
    with args.evidence.open("x", encoding="utf-8") as evidence:
        with service.ServiceTransport(instance=args.instance, service_name="gear-generator", owner_token=owner,
                                      operations=OPERATIONS) as transport:
            require(set(OPERATIONS) <= set(transport.agreement.operations), "Service agreement lacks a required operation.")
            since = time.time()
            print(f"Connected as gear-generator. Mint an edits-open-document grant and write it to {args.grant_file}.",
                  flush=True)
            grant, note = take_grant(args.grant_file, args.wait, since)
            require(grant is not None, note)
            transport.set_grant(grant)
            run = Run(transport, evidence, args.wait, revision)
            try:
                require(read_pin(args.package_pin) == hashes, "Package hashes changed while waiting for the grant.")
                run.log("probe package", path=str(args.package_pin.parent / "package"), sha256=hashes)
                perform(run, record, turn, args.expect_carried)
            except Exception as error:
                run.log("assembly plane probe", event="stopped", error=str(error))
                raise


if __name__ == "__main__":
    main()
