"""Exercise the opt-in save selectors through the normal MCP and SW-Agent approval path."""

import hashlib
import ntpath
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from gear_generator.mcp import box, live_assembly, live_config
from test_mcp_assembly_tools import P, W, Rig, caps, steps
from test_mcp_live_tools import windows


def native_row(destination, ref, doc, backup=r"C:\Agent\backups\change\1"):
    # Session A's real partial receipt includes a reopened copy, clean live remap, and native file metadata.
    suffix = ntpath.splitext(destination)[1]
    sha = "E8E27C5A1408AB367129AE47A9CAEFD9AF47E9C345D6C53EFE61309E3618974A"
    return {"destination": destination, "previousDocumentRef": ref, "status": "saved", "verified": True,
            "document": doc, "checkpointCopy": ntpath.join(backup, "checkpoint", "checkpoint" + suffix),
            "savedVerificationCopy": ntpath.join(backup, "reopened" + suffix), "nativeSha256": sha,
            "nativeFile": {"identity": {"volume": 5963405525017535193, "low": 7318349395714106, "high": 0},
                           "length": 55579, "sha256": sha}}


def assembly_rig(tmp_path):
    rig = Rig(tmp_path, caps(steps(save={})))
    rig.through("place-p")
    return rig


def assembly_receipt(rig, receipt_edit=lambda outcome: None):
    def answer(record):
        data = record["input"]
        [ref] = data["targets"]
        assert ref == rig.world.doc
        [name] = data["params"]["fileNames"]
        destination = ntpath.join(data["outputFolder"], name)
        assert data["params"]["overwrite"] is False and data["writeContract"] == "agent-v1"
        assert "Kit.Docs.FirstSaveOwned" in data["code"] and data["activeConfiguration"] == "Default"
        rig.world.path = destination
        rig.world.title = name
        native = Path(windows(rig.tmp)(destination))
        content = b"fake bridge test output"
        native.write_bytes(content)
        row = native_row(destination, ref, rig.world.document(False))
        row["nativeSha256"] = hashlib.sha256(content).hexdigest()
        file_stat = native.stat()
        row["nativeFile"].update(length=len(content), sha256=row["nativeSha256"],
                                 identity={"volume": file_stat.st_dev, "low": file_stat.st_ino & ((1 << 64) - 1),
                                           "high": file_stat.st_ino >> 64})
        outcome = {"ok": True, "summary": "Saved.", "changeId": "c_" + record["id"][2:],
                   "stage": "verified", "outcome": "success", "actDispatched": True,
                   "route": "first-native-save-set", "files": [row],
                   "verification": {"bystandersPreserved": True, "savedPathsAndLiveRemapsVerified": True}}
        receipt_edit(outcome)
        return outcome

    rig.bridge.outcomes["runSnippet"] = answer


def test_save_assembly_requires_an_explicit_development_qualification(tmp_path):
    ordinary = Rig(tmp_path)
    schema = next(t["inputSchema"] for t in ordinary.srv.live.tools if t["name"] == "gear_save")
    assert "frame" in schema["properties"] and "assembly" not in schema["properties"]
    assert not ordinary.call("gear_save", {"assembly": True})["ok"]
    with pytest.raises(live_config.CapabilityError, match="development extension"):
        caps(steps(save={}), extension="gear-generator")
    with pytest.raises(live_config.CapabilityError, match="qualified assembly creation"):
        caps(steps(create=None, save={}))


def test_assembly_save_waits_for_approval_and_writes_the_bound_box_after_verification(tmp_path):
    rig = assembly_rig(tmp_path)
    assembly_receipt(rig)
    rig.bridge.done_after["runSnippet"] = 2
    pending = rig.call("gear_save", {"assembly": True, "waitSeconds": 0})
    assert pending["pending"] and pending["stage"] == "confirming"
    assert not list(tmp_path.rglob("*.gear-box.json"))
    assert not rig.call("gear_save", {"assembly": True})["ok"]
    assert not rig.call("gear_place", {"gear": "W", "onShaft": "S2", "atMm": 0})["ok"]
    done = rig.call("gear_job", {"jobId": pending["jobId"], "waitSeconds": 30})
    assert done["ok"], done
    [saved] = done["saved"]
    assert saved == {"assembly": True, "path": {"swPath": r"C:\Work\Assembly.SLDASM"}}
    assert done["assembly"]["path"] == saved["path"]
    assert done["sidecar"]["status"] == "written"
    assert len(done["sidecar"]["nativeSha256"]) == 64
    assert done["sidecar"]["nativeFileIdentity"] in ("matched-receipt", "stable-during-publication")
    sidecar = Path(windows(tmp_path)(done["sidecar"]["path"]["swPath"]))
    spec, name = box.read_sidecar(str(sidecar))
    assert name == "Assembly.SLDASM" and box.box_from_spec(spec) == box.box_from_spec(rig.session.box)
    assert not rig.call("gear_save", {"assembly": True})["ok"]


@pytest.mark.skipif(os.name != "nt", reason="Windows path and handle change times can differ.")
def test_assembly_sidecar_compares_windows_path_and_handle_times_independently(tmp_path, monkeypatch):
    native = tmp_path / "test-file.bin"
    content = b"assembly save fixture"
    native.write_bytes(content)
    metadata = native.stat()
    receipt = {
        "length": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "identity": {"volume": metadata.st_dev, "low": metadata.st_ino & ((1 << 64) - 1),
                     "high": metadata.st_ino >> 64},
    }
    fstat = os.fstat
    handle_change = 100

    def with_handle_change_time(fd):
        info = fstat(fd)
        return SimpleNamespace(st_mode=info.st_mode, st_dev=info.st_dev, st_ino=info.st_ino,
                               st_size=info.st_size, st_mtime_ns=info.st_mtime_ns,
                               st_ctime_ns=metadata.st_ctime_ns + handle_change)

    monkeypatch.setattr(os, "fstat", with_handle_change_time)
    with live_assembly._verified_native_file(str(native), receipt) as require_same_file:
        require_same_file()
        handle_change += 100
        with pytest.raises(OSError, match="changed before sidecar publication"):
            require_same_file()



@pytest.mark.parametrize("change", ["stale", "external-save", "configuration"])
def test_assembly_source_is_described_again_before_the_first_save(tmp_path, change):
    rig = assembly_rig(tmp_path)
    count = len(rig.sent("runSnippet"))
    if change == "stale":
        rig.bridge.outcomes["describeDocument"] = lambda _: {
            "ok": False, "summary": "Unavailable.",
            "error": {"code": "preflight_failed", "message": "Document reference is stale or unavailable on this worker"}}
    elif change == "external-save":
        rig.world.path = r"C:\Work\Other.SLDASM"
    else:
        rig.bridge.outcomes["describeDocument"] = lambda _: {
            "ok": True, "summary": "Open.", **dict(rig.world.document(), configuration="Other")}
    result = rig.call("gear_save", {"assembly": True})
    assert not result["ok"] and len(rig.sent("runSnippet")) == count
    assert not list(tmp_path.rglob("*.gear-box.json"))
    if change == "stale":
        assert rig.call("gear_assembly", {"action": "get"})["assembly"]["state"] == "gone"


def test_assembly_preexisting_sidecar_and_late_sidecar_are_preserved(tmp_path):
    rig = assembly_rig(tmp_path)
    sidecar = Path(windows(tmp_path)(r"C:\Work\assembly.GEAR-BOX.JSON"))
    sidecar.write_bytes(b"user record")
    count = len(rig.sent("runSnippet"))
    assert not rig.call("gear_save", {"assembly": True})["ok"]
    assert len(rig.sent("runSnippet")) == count and sidecar.read_bytes() == b"user record"
    sidecar.unlink()
    assembly_receipt(rig, lambda _: sidecar.write_bytes(b"new user record"))
    result = rig.call("gear_save", {"assembly": True})
    assert not result["ok"] and result["saved"] and result["sidecar"]["status"] == "not-written"
    assert sidecar.read_bytes() == b"new user record"



@pytest.mark.parametrize("replacement", ["bytes", "symlink"])
def test_assembly_path_rotated_before_pending_job_lands(tmp_path, replacement):
    rig = assembly_rig(tmp_path)
    native = Path(windows(tmp_path)(r"C:\Work\Assembly.SLDASM"))

    def rotate(_):
        retained = native.with_name("retained.SLDASM")
        native.rename(retained)
        if replacement == "symlink":
            try:
                native.symlink_to(retained)
            except OSError as exc:
                if os.name == "nt" and getattr(exc, "winerror", None) == 1314:
                    pytest.skip("Windows lacks permission to create the test symlink (WinError 1314).")
                raise
        else:
            native.write_bytes(b"a different assembly")

    assembly_receipt(rig, rotate)
    rig.bridge.done_after["runSnippet"] = 2
    pending = rig.call("gear_save", {"assembly": True, "waitSeconds": 0})
    assert pending["pending"]
    result = rig.call("gear_job", {"jobId": pending["jobId"], "waitSeconds": 30})
    assert not result["ok"] and result["saved"] and result["sidecar"]["status"] == "not-written"
    assert native.with_name("retained.SLDASM").read_bytes() == b"fake bridge test output"
    assert not list(tmp_path.rglob("*.gear-box.json"))


@pytest.mark.skipif(os.name == "nt", reason="Windows can deny rotation while the assembly is open.")
def test_assembly_same_bytes_replacement_before_sidecar_publication(tmp_path, monkeypatch):
    rig = assembly_rig(tmp_path)
    native = Path(windows(tmp_path)(r"C:\Work\Assembly.SLDASM"))
    assembly_receipt(rig)
    original = box.write_sidecar

    def rotate(*args, **kwargs):
        retained = native.with_name("retained.SLDASM")
        native.rename(retained)
        native.write_bytes(retained.read_bytes())
        return original(*args, **kwargs)

    monkeypatch.setattr(box, "write_sidecar", rotate)
    result = rig.call("gear_save", {"assembly": True})
    assert not result["ok"] and result["saved"] and result["sidecar"]["status"] == "not-written"
    assert "changed before sidecar publication" in result["error"]["message"]
    assert not list(tmp_path.rglob("*.gear-box.json"))


@pytest.mark.parametrize("mutate, saved", [
    (lambda o: o["files"][0].pop("nativeFile"), False),
    (lambda o: o["files"][0].pop("verified"), False),
    (lambda o: o["files"][0]["document"].update(documentRef="document:" + "9" * 32), False),
    (lambda o: o["files"].append(o["files"][0]), False),
    (lambda o: o["verification"].update(bystandersPreserved=False), True),
    (lambda o: o.update(ok=False, outcome="partial", requestedWriteCompleted=False), True),
])
def test_assembly_bad_receipt_does_not_write_sidecar(tmp_path, mutate, saved):
    rig = assembly_rig(tmp_path)
    assembly_receipt(rig, mutate)
    out = rig.call("gear_save", {"assembly": True})
    assert not out["ok"] and bool(out["saved"]) is saved and out["assembly"]["hold"], out
    assert not list(tmp_path.rglob("*.gear-box.json"))


def test_assembly_decline_keeps_the_first_save_available(tmp_path):
    rig = assembly_rig(tmp_path)
    rig.bridge.outcomes["runSnippet"] = lambda record: {
        "ok": False, "summary": "Declined.", "changeId": "c_" + record["id"][2:],
        "error": {"code": "not_confirmed", "message": "Declined."}}
    declined = rig.call("gear_save", {"assembly": True})
    assert not declined["ok"] and "hold" not in declined["assembly"]
    assert declined["notSaved"] == [{"assembly": True, "status": "not-saved"}]
    assert not list(tmp_path.rglob("*.gear-box.json"))
    assembly_receipt(rig)
    assert rig.call("gear_save", {"assembly": True})["ok"]


def test_frame_and_two_gears_report_session_a_partial_receipt_per_file(tmp_path):
    rig = Rig(tmp_path)
    rig.through("assembly")
    assert rig.call("gear_make", P)["ok"] and rig.call("gear_make", W)["ok"]

    def session_a_partial(record):
        data = record["input"]
        assert data["params"]["fileNames"] == ["Gearbox_Layout.SLDPRT", "Gear_m1.5_N20_P.SLDPRT",
                                               "Gear_m1.5_N60_P.SLDPRT"]
        refs = data["targets"]
        destinations = [ntpath.join(data["outputFolder"], name) for name in data["params"]["fileNames"]]
        doc = dict(rig.bridge.docs[refs[0]], path=destinations[0], dirty=False, visible=True)
        files = [native_row(destinations[0], refs[0], doc)]
        files += [{"destination": path, "previousDocumentRef": ref, "status": "not-saved"}
                  for path, ref in zip(destinations[1:], refs[1:])]
        return {"ok": False, "summary": "query_failed", "changeId": "c_" + record["id"][2:],
                "error": {"code": "query_failed", "message": "Sketch 'Tooth Space Sketch' includes a spline "
                                                             "segment whose live geometry cannot be verified."},
                "route": "first-native-save-set", "stage": "acting", "outcome": "partial",
                "actDispatched": True, "requestedWriteCompleted": False, "files": files}

    rig.bridge.outcomes["runSnippet"] = session_a_partial
    result = rig.call("gear_save", {"frame": True, "gears": ["P", "W"], "folder": rig.folder()})
    assert not result["ok"] and result["error"]["code"] == "query_failed", result
    assert result["saved"] == [{"gear": "layout", "path": {"swPath": r"C:\Work\Gearbox_Layout.SLDPRT"}}]
    assert result["notSaved"] == [{"gear": gear, "status": "not-saved"} for gear in ("P", "W")]
    assert {g["id"]: g["state"] for g in result["gears"]} == {"layout": "saved", "P": "built", "W": "built"}
    assert len(rig.sent("runSnippet")) == 1


def test_standalone_frame_retains_the_explicitly_verified_legacy_receipt(tmp_path):
    rig = Rig(tmp_path)
    rig.through("assembly")
    done = rig.call("gear_save", {"frame": True, "folder": rig.folder()})
    assert done["ok"] and [row["gear"] for row in done["saved"]] == ["layout"]


@pytest.mark.parametrize("mutate", [
    lambda o: o["files"][0].pop("verified"),
    lambda o: o["files"][0].update(savedDocumentRef="document:" + "9" * 32),
    lambda o: o["files"].append(o["files"][0]),
])
def test_legacy_parts_do_not_land_unproven_or_contradictory_receipts(tmp_path, mutate):
    rig = Rig(tmp_path)
    assert rig.call("gear_make", P)["ok"]

    def answer(record):
        outcome = rig.bridge.outcome_runSnippet(record)
        mutate(outcome)
        return outcome

    rig.bridge.outcomes["runSnippet"] = answer
    result = rig.call("gear_save", {"gears": ["P"], "folder": rig.folder()})
    assert not result["ok"] and result["saved"] == []
    assert result["notSaved"] == [{"gear": "P", "status": "unverified"}]
