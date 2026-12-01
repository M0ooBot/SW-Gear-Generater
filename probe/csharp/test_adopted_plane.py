"""Offline regressions for the assembly-plane probe's guarded submission."""
import json
import shutil
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import adopted_plane as probe


def reply(state, **fields):
    return probe.service.ServiceResult("poll", {
        "ok": True, "id": "fixture-job", "state": state, "requestKey": "fixture-key",
        "client": "gear-generator", "sessionLabel": "fixture-session", "changeId": "fixture-change",
        **fields,
    })


def run_and_request():
    transport = Mock(service_name="gear-generator")
    run = SimpleNamespace(transport=transport, wait=1, session="fixture-session", log=Mock())
    request = Mock(request_key="fixture-key")
    request.input.return_value = {"fixture": True}
    return run, request


def test_settled_receipt_can_pass_without_confirmation():
    run, request = run_and_request()
    done = reply(probe.service.DONE)
    run.transport.submit.return_value = done
    assert probe.submit_probe(run, request) is done
    run.transport.cancel.assert_not_called()
    run.transport.poll.assert_not_called()


def test_confirmation_is_cancelled_and_never_passes(monkeypatch):
    monkeypatch.setattr(probe.time, "sleep", lambda _: None)
    run, request = run_and_request()
    run.transport.submit.return_value = reply(probe.service.CONFIRMING)
    done = reply(probe.service.DONE)
    run.transport.poll.side_effect = [reply(probe.service.CONFIRMING), done]
    run.transport.cancel.return_value = done
    with pytest.raises(RuntimeError, match="entered tray confirmation"):
        probe.submit_probe(run, request)
    run.transport.cancel.assert_called_once_with("fixture-job")
    assert run.transport.poll.call_count == 2


def test_lost_acknowledgement_recovers_same_key_and_still_checks_confirmation(monkeypatch):
    monkeypatch.setattr(probe.time, "sleep", lambda _: None)
    run, request = run_and_request()
    run.transport.submit.side_effect = probe.service.AcknowledgementLost("Lost", request_key="fixture-key")
    confirming = reply(probe.service.CONFIRMING)
    run.transport.recover.side_effect = probe.StillPending("Pending", job_id=confirming.job_id,
                                                         payload=confirming.payload)
    run.transport.cancel.return_value = run.transport.poll.return_value = reply(probe.service.DONE)
    with pytest.raises(RuntimeError, match="entered tray confirmation"):
        probe.submit_probe(run, request)
    run.transport.submit.assert_called_once()
    run.transport.recover.assert_called_once_with("fixture-key", wait_seconds=0)
    run.transport.cancel.assert_called_once_with("fixture-job")


def test_missing_change_identity_is_refused():
    run, request = run_and_request()
    run.transport.submit.return_value = reply(probe.service.DONE, changeId=None)
    with pytest.raises(RuntimeError, match="does not identify"):
        probe.submit_probe(run, request)


def test_timeout_reports_the_job_to_poll():
    run, request = run_and_request()
    run.wait = 0
    run.transport.submit.return_value = reply("queued")
    with pytest.raises(probe.StillPending) as pending:
        probe.submit_probe(run, request)
    assert pending.value.job_id == "fixture-job"
    run.transport.cancel.assert_not_called()


def test_fixture_requires_saved_path_identity_and_configuration(tmp_path):
    model = tmp_path / "Session-A.sldasm"
    data = {"document": {"document_ref": "doc-fixture", "title": "Session-A", "path": str(model),
                         "configuration": "Default"},
            "components": [{"handle": h, "name": f"{g}-1", "gear": g, "path": str(tmp_path / f"{g}.sldprt")}
                           for h, g in (("gear1", "P"), ("gear2", "W"))], "mates": []}
    passed = {"stage": "session A", "event": "passed", "documentRef": "doc-fixture"}
    landed = {"stage": "read saved assembly", "event": "judgement", "ok": True, "record": data}
    events = tmp_path / "events.jsonl"

    def read(path=model):
        events.write_text(json.dumps(passed) + "\n" + json.dumps(landed), encoding="utf-8")
        return probe.fixture_data(events, path)

    record, turn = read()
    assert record.document.configuration == "Default"
    assert turn.against == "asm:plane3" and turn.expected_deg == {"P": 30, "W": -10}
    first_key, next_key = probe.new_request_key(), probe.new_request_key()
    initial = probe.name_drive(turn, first_key)
    later = probe.name_drive(turn, next_key)
    assert initial == probe.name_drive(turn, first_key)
    assert initial.global_name != later.global_name and initial.mate_name != later.mate_name
    with pytest.raises(RuntimeError, match="scratch path"):
        read(tmp_path / "different.sldasm")
    passed["documentRef"] = "other-fixture"
    with pytest.raises(RuntimeError, match="document identity"):
        read()
    passed["documentRef"] = "doc-fixture"
    data["document"]["configuration"] = None
    with pytest.raises(RuntimeError, match="active configuration"):
        read()


def test_different_active_configuration_never_submits(tmp_path):
    path = str(tmp_path / "Session-A.sldasm")
    doc = probe.assembly_service.AssemblyDocument("fixture-ref", "Session-A", path, configuration="Default")
    run = Mock()
    run.describe.return_value = {}, {"type": 2, "path": path, "configuration": "Other"}
    with pytest.raises(RuntimeError, match="configuration differs"):
        probe.perform(run, probe.assembly_service.AssemblyRecord(doc), None, None)
    run.transport.submit.assert_not_called()


def test_overlay_rejects_name_collisions_before_mutation(tmp_path):
    assembly = probe.ROOT / "csharp/GearGenerator.Assembly"
    reader, turn = "AssemblyJobReader.cs", "TurnTestRun.cs"
    for name in (reader, turn):
        shutil.copy2(assembly / name, tmp_path)
    probe.patch_overlay(tmp_path)
    source = (tmp_path / turn).read_text(encoding="utf-8")
    guard = source.index("if (planeProbe &&")
    assert guard < source.index("state.Started = true")
    collision = source[guard:source.index("var layout = planeProbe", guard)]
    assert "sw.MateStates()" in collision
    assert "sw.Equations()" in collision
    assert "row.Text.Contains(test.GlobalName, StringComparison.OrdinalIgnoreCase)" in collision
    assert "row.Text.Contains(test.MateName, StringComparison.OrdinalIgnoreCase)" in collision
    with pytest.raises(RuntimeError, match="expected source changed"):
        probe.patch_overlay(tmp_path)


def test_pin_covers_final_manifest_and_all_dlls(tmp_path):
    package = tmp_path / "package"
    worker = package / "worker"
    worker.mkdir(parents=True)
    manifest = package / "extension.json"
    manifest.write_text("final manifest")
    for name in probe.WORKER_FILES:
        (worker / name).write_text(name)
    pin = tmp_path / "package-sha256.json"
    pin.write_text(json.dumps(probe.package_hashes(package)), encoding="utf-8")
    assert len(probe.read_pin(pin)) == 1 + len(probe.WORKER_FILES)
    manifest.write_text("stale manifest")
    with pytest.raises(RuntimeError, match="no longer matches"):
        probe.read_pin(pin)


@pytest.mark.parametrize("field", ["writeContract", "route", "actDispatched", "outcome"])
def test_missing_native_receipt_fields_do_not_pass(field):
    native = {"writeContract": "agent-v1", "route": "live-assembly-edit", "actDispatched": True,
              "outcome": "success"}
    probe.check_completed_receipt(reply(probe.service.DONE, outcome=native), "32.5.0", "32.5.0")
    native[field] = None
    with pytest.raises(RuntimeError, match="no successful agent-v1"):
        probe.check_completed_receipt(reply(probe.service.DONE, outcome=native), "32.5.0", "32.5.0")
