"""Drive the opt-in inspection tools through the normal MCP and SW-Agent service envelopes."""

import json
from dataclasses import replace

import pytest

from gear_generator.jobs import assembly_service as asv
from gear_generator.jobs import inspection as ins
from gear_generator.mcp import live_config, tools
from test_jobs_inspection import check, turn_read
from test_mcp_assembly_tools import ALL_ENTRIES, Rig, caps, settled_findings, state, steps


def configured(*, read=True, interference=True, turn=True):
    return caps(steps(read={} if read else None, interference={} if interference else None,
                      turn={} if turn else None), entries=[*ALL_ENTRIES, "assembly.turn"])


def rigged(tmp_path, *, clashes=False, outcome=None):
    rig = Rig(tmp_path, configured())
    rig.through("mesh")
    original = rig.extension_job

    def run(record):
        job = record["input"]["job"]
        if "inspect" not in job:
            return original(record)
        assert record["input"]["params"] == {
            "preserveExisting": True, "mayChange": [], "expectNoNetChange": True,
        }
        assert record["input"]["extension"] == asv.DEV_EXTENSION
        assert record["input"]["effects"] == "edits-open-document"
        assert record["input"]["targets"] == [rig.world.doc]
        change = "c_" + record["id"][2:]
        if outcome is not None:
            return outcome(rig, job, change)
        occurrences = job["inspect"]["components"]
        gears = {c["gear"]: c["name"] for c in occurrences}
        items = [((gears["P"], gears["W"]), 0.125), ((gears["P"], gears["W"]), 0.25)] if clashes else ()
        result = {
            "schema": 1, "job": job["job"], "requestKey": job["requestKey"], "ok": True,
            "read": {"inspection": {
                "schema": 1, "components": [{"handle": c["handle"], "name": c["name"],
                                              "found": c["name"] in rig.world.parts,
                                              "visible": c["name"] in rig.world.parts,
                                              "suppression": 2 if c["name"] in rig.world.parts else 0}
                                             for c in occurrences],
                "selection": {"before": 1, "after": 1, "clearedForCheck": True, "restored": True},
                "interference": [check(items=items)] if "interference" in job["inspect"] else [],
                "turn": turn_read() if "turnTest" in job else None,
            }}
        }
        return {"ok": True, "summary": "Ran inspection.", "changeId": change, "actDispatched": True,
                "document": rig.world.document(), "value": result, "saveFlagSet": True, "artifacts": [],
                "created": {"components": [], "mates": []}, "removed": {"components": [], "mates": []},
                "occurrences": [rig.world.occurrence(n) for n in rig.world.parts],
                "changed": {"components": [], "mates": [], "equations": False, "features": None,
                            "configurations": False},
                "nativeRebuildSamples": [], "moved": [], "returned": [], "unprotected": [], "dirtyComponents": []}

    rig.bridge.outcomes["runExtensionJob"] = run
    return rig


def test_inspection_opt_in_is_tied_to_read_mode_evidence_and_dev_extension(tmp_path):
    assert "gear_check" not in configured(read=False).assembly_tools()
    assert "gear_check" not in configured(interference=False, turn=False).assembly_tools()
    with pytest.raises(live_config.CapabilityError, match="development extension"):
        caps(steps(interference={}), extension="gear-generator")
    with pytest.raises(live_config.CapabilityError, match="workerEntries"):
        caps(steps(turn={}))
    rig = Rig(tmp_path, configured(turn=False))
    assert "gear_check" in [t["name"] for t in rig.request("tools/list")["result"]["tools"]]
    ans = rig.call("gear_check", {"interference": True, "turn": {"drive": "P"}})
    assert ans["error"]["code"] == "not_qualified"
    assert not rig.sent()


@pytest.mark.parametrize("args", [{}, {"interference": False}, {"interference": True, "turn": {}},
                                  {"interference": True, "turn": {"drive": "P", "angleDeg": 90}},
                                  {"interference": True, "turn": {"drive": "missing"}}])
def test_invalid_check_arguments_submit_nothing(tmp_path, args):
    rig = rigged(tmp_path)
    sent = len(rig.sent())
    out = rig.call("gear_check", args)
    assert not out["ok"] and out["error"]["code"] == tools.INVALID
    assert len(rig.sent()) == sent


@pytest.mark.parametrize("args, entry", [
    ({"interference": True}, "assembly.edit"),
    ({"turn": {"drive": "P"}}, "assembly.turn"),
    ({"interference": True, "turn": {"drive": "P"}}, "assembly.turn"),
])
def test_check_lands_verified_readings_and_preserves_record(tmp_path, args, entry):
    rig = rigged(tmp_path)
    held = state(rig).assembly
    record = held.record
    sent = len(rig.sent())
    out = rig.call("gear_check", args)
    assert out["ok"], out
    assert out["saveFlagSet"] and out["selectionRestored"] and out["boxActive"]
    assert [job.get("entry") for job in rig.sent()[sent:]] == [None, "assembly.read", entry]
    bound = rig.sent()[sent + 1]["job"]["components"]
    assert set(bound) == ({"layout", "gear1", "gear2"} if "turn" in args else set())
    assert held.record is record and held.hold is None
    if "turn" in args:
        wheel = next(gear for gear in out["turn"]["gears"] if gear["gear"] == "W")
        assert wheel["expectedDeg"] == pytest.approx(-10)
        assert wheel["measuredDeg"] == pytest.approx(-10)
        assert wheel["restored"] is True
    if args.get("interference"):
        assert out["interference"][0]["clear"]


def test_check_reports_aggregated_clash_without_creating_a_hold(tmp_path):
    rig = rigged(tmp_path, clashes=True)
    out = rig.call("gear_check", {"interference": True})
    assert not out["ok"], out
    check_out, = out["interference"]
    clash, = check_out["pairs"]
    assert check_out["regionCount"] == 2 and not check_out["clear"]
    assert set(clash["gears"]) == {"P", "W"}
    assert clash["volumeMm3"] == pytest.approx(0.375)
    assert state(rig).assembly.hold is None
    assert not rig.cleanups


def test_whole_assembly_scan_uses_inventory_even_when_a_recorded_name_is_missing(tmp_path):
    rig = rigged(tmp_path)
    held = state(rig).assembly
    missing = held.record.component("gear2").name
    rig.world.parts.pop(missing)

    out = rig.call("gear_check", {"interference": True})

    assert out["interference"][0]["regionCount"] == 0
    assert out["interference"][0]["unchecked"] == ["W"]
    assert rig.sent("runExtensionJob", "assembly.read")[-1]["job"]["components"] == {}
    assert held.record.component("gear2").name == missing
    assert not held.hold


def test_turn_pre_read_binds_only_its_train_and_reference(tmp_path):
    rig = rigged(tmp_path)
    held = state(rig).assembly
    unrelated = asv.ComponentRow("gear9", "Missing-1", r"C:\Work\Missing.SLDPRT", "Other")
    held.record = replace(held.record, components=held.record.components + (unrelated,))
    record = held.record

    out = rig.call("gear_check", {"turn": {"drive": "P"}})

    assert out["ok"], out
    assert set(rig.sent("runExtensionJob", "assembly.read")[-1]["job"]["components"]) == {"layout", "gear1", "gear2"}
    assert held.record is record


def test_pending_check_waits_for_confirmation_and_lands_for_submitted_design(tmp_path):
    rig = rigged(tmp_path)
    bridge_edit = rig.bridge.receipt_edit

    def receipt_edit(receipt):
        if bridge_edit is not None:
            bridge_edit(receipt)
        data = rig.bridge.jobs[receipt["id"]]["input"]
        if "inspect" in data.get("job", {}):
            receipt.update(state="confirming")
            receipt.pop("outcome", None)

    rig.bridge.receipt_edit = receipt_edit
    pending = rig.call("gear_check", {"turn": {"drive": "P"}, "waitSeconds": 0})
    assert pending["pending"] and "tray" in pending["summary"], pending
    record = state(rig).assembly.record
    blocked = rig.call("gear_check", {"interference": True})
    assert not blocked["ok"] and blocked["pendingJob"]["jobId"] == pending["jobId"]
    assert rig.call("gear_box", {"action": "load", "box": {"gears": [], "meshes": [], "shafts": []}})["ok"]
    updated = rig.session.box
    rig.bridge.receipt_edit = bridge_edit
    landed = rig.call("gear_job", {"jobId": pending["jobId"]})
    assert landed["ok"] and not landed["boxActive"], landed
    assert rig.session.box is updated and state(rig).assembly.record is record


def test_declined_check_reports_no_readings_and_leaves_no_hold(tmp_path):
    def decline(rig, job, change):
        return {"ok": False, "summary": "Declined", "changeId": change, "actDispatched": False,
                "error": {"code": "not_confirmed", "message": "The user declined this inspection."}}

    rig = rigged(tmp_path, outcome=decline)
    out = rig.call("gear_check", {"turn": {"drive": "P"}})
    assert out["error"]["code"] == "not_confirmed", out
    assert "turn" not in out and "interference" not in out
    assert state(rig).assembly.hold is None and not rig.cleanups


def test_partial_check_requests_cleanup_and_keeps_assembly_held(tmp_path):
    artifact = "artifact:" + "e" * 32

    def partial(rig, job, change):
        mate = job["turnTest"]["mateName"]
        rig.world.mates[mate] = mate + "@" + change
        difference = {"created": {"components": [], "mates": [rig.world.mate(mate)]},
                      "removed": {"components": [], "mates": []}, "changedComponents": [], "changedMates": [],
                      "moved": [], "equationsChanged": True, "featuresChanged": None,
                      "configurationsChanged": False}
        return {"ok": False, "summary": "Verification failed", "changeId": change, "actDispatched": True,
                "outcome": "partial", "retainedArtifacts": [{"artifactRef": artifact, "detail": "drive"}],
                "error": {"code": "verify_failed", "message": "The drive did not come back."},
                "findings": [{"kind": "assemblyDifference", "path": "", "detail": json.dumps(difference)}]}

    rig = rigged(tmp_path, outcome=partial)
    rig.bridge.done_after["cleanupChange"] = 100
    out = rig.call("gear_check", {"turn": {"drive": "P"}, "waitSeconds": 0})
    assert out["error"]["code"] == "verify_failed", out
    assert out["hold"]["changeId"] == out["changeId"] and out["differenceKnown"]
    assert out["createdMates"] and "turn" not in out
    assert out["cleanup"]["state"] == "pending" and out["cleanup"]["artifactRefs"] == [artifact]
    assert len(rig.cleanups) == 0
    rig.bridge.done_after["cleanupChange"] = 0
    settled = rig.call("gear_job", {"jobId": out["cleanup"]["jobId"]})
    assert settled["ok"] and len(rig.cleanups) == 1, settled
    assert state(rig).assembly.hold is not None
    sent = rig.sent()
    blocked = rig.call("gear_assembly", {"action": "reconcile"})
    assert blocked["error"]["code"] == "assembly_held" and "restoration" in blocked["error"]["message"], blocked
    assert rig.sent() == sent


def test_a_changed_design_refuses_check_before_describing_or_writing(tmp_path):
    rig = rigged(tmp_path)
    assert rig.call("gear_box", {"action": "load", "box": {"gears": [], "meshes": [], "shafts": []}})["ok"]
    sent = len(rig.sent())
    out = rig.call("gear_check", {"interference": True})
    assert not out["ok"] and "active gear_box design has changed" in out["error"]["message"]
    assert len(rig.sent()) == sent


def test_check_never_claims_a_failed_job_left_nothing_without_evidence(tmp_path):
    def failed(rig, job, change):
        return {"ok": False, "summary": "Worker failed", "changeId": change, "actDispatched": True,
                "outcome": "partial", "error": {"code": "extension_failed", "message": "Drive failed."}}

    rig = rigged(tmp_path, outcome=failed)
    out = rig.call("gear_check", {"turn": {"drive": "P"}})
    assert not out["ok"] and out["differenceKnown"] is False and "turn" not in out, out
    assert out["hold"]["changeId"] == out["changeId"]
    assert "no assemblyDifference" in out["error"]["message"]
    assert not rig.cleanups


def test_adopted_turn_is_refused_before_one_read_or_write(tmp_path):
    rig = Rig(tmp_path, caps(steps(attach={}, turn={}), entries=[*ALL_ENTRIES, "assembly.turn"]))
    adopted = rig.call("gear_assembly", {"action": "use", "assembly": rig.world.doc})
    assert adopted["ok"], adopted
    sent = rig.sent()
    out = rig.call("gear_check", {"turn": {"drive": "P"}})
    assert out["error"]["code"] == "not_qualified" and "assembly-owned drive plane" in out["error"]["message"], out
    assert rig.sent() == sent


@pytest.mark.parametrize("condition", ["selection", "dirty", "equations", "equations-conflict", "unprotected"])
def test_partial_check_requires_restoration_evidence_beyond_frames_and_mates(tmp_path, condition):
    def partial(rig, job, change):
        difference = {"created": {"components": [], "mates": []},
                      "removed": {"components": [], "mates": []}, "changedComponents": [], "changedMates": [],
                      "moved": [], "equationsChanged": condition == "equations", "featuresChanged": None,
                      "configurationsChanged": False}
        findings = [{"kind": "assemblyDifference", "path": "", "detail": json.dumps(difference)}]
        if condition == "dirty":
            findings.append({"kind": "assemblyComponentDirty", "path": "", "detail": "P-1"})
        result = {"ok": False, "summary": "Verification failed", "changeId": change, "actDispatched": True,
                "document": rig.world.document(), "outcome": "partial", "saveFlagSet": True, "findings": findings,
                "dirtyComponents": [], "unprotected": ["P-1"] if condition == "unprotected" else [],
                "error": {"code": "verify_failed", "message": "The inspection did not verify."}}
        if condition == "equations-conflict":
            result["changed"] = {"equations": True}
            result["error"]["code"] = "extension_failed"
            result["extensionResult"] = {
                "schema": 1, "job": job["job"], "requestKey": job["requestKey"], "ok": False,
                "failures": [{"what": "verification", "why": "Conflicting equation evidence."}],
                "read": {"inspection": {"schema": 1, "selection": {
                    "before": 1, "after": 1, "clearedForCheck": True, "restored": True,
                }}},
            }
        return result

    rig = rigged(tmp_path, outcome=partial)
    out = rig.call("gear_check", {"interference": True})
    assert not out["ok"] and out["differenceKnown"] and out["hold"], out
    assert out["saveFlagSet"] is True
    assert out["selectionRestored"] is (True if condition == "equations-conflict" else None)
    assert out["equationsRestored"] is (condition not in ("equations", "equations-conflict"))
    if condition == "equations-conflict":
        assert any("contradictory evidence" in problem for problem in out["problems"])
    assert out["dirtyComponents"] == (["P-1"] if condition == "dirty" else [])
    assert out["unprotectedComponents"] == (["P-1"] if condition == "unprotected" else [])
    sent = rig.sent()
    reconcile = rig.call("gear_assembly", {"action": "reconcile"})
    assert reconcile["error"]["code"] == "assembly_held" and "restoration" in reconcile["error"]["message"], reconcile
    assert state(rig).assembly.hold and rig.sent() == sent
