"""M1's per-kind qualification tooling (probe/csharp/parts_qualification.py): the fixtures are held to their generator,
the Python reference keeps every measurement it can whatever fails, the C# evidence is read from the service's receipts
without filling anything in, the comparison is deterministic and clears no difference by itself, M0's contracts are
neither reused nor weakened, and nothing private is written. No COM, no SolidWorks, no service."""

import copy
import hashlib
import importlib.util
import json
import math
import os
import shutil
import sys
import time

import pytest

from gear_generator import swcom
from gear_generator.gears.equations import split_equation

from test_swbuild import FakeSolidWorks

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = os.path.join(REPO, "probe", "csharp")


def _load(name, file):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, os.path.join(PROBE, file))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


compare = _load("m0_compare", "compare.py")
reference = _load("m0_reference", "reference.py")
pq = _load("m1_parts_qualification", "parts_qualification.py")

GEARS = ["spur_involute", "spur_arcs", "spur_shifted", "helical", "herringbone_grooved", "ring_internal", "bevel",
         "crown", "printed_dflat"]
IDLE = {"schema": 1, "running": None, "writeChange": None, "studyWriteChange": None, "pendingConfirmation": None,
        "currentWrite": None, "lastCallAt": "2026-12-01T10:00:00Z", "solidWorks": {"dialog": None,
                                                                                  "notResponding": False}}
EMPTY_DIFFS = {"schema": pq.DIFFERENCES_SCHEMA, "schemaVersion": 1, "rules": []}


# -- the fixtures ------------------------------------------------------------------------------------------------------


def test_every_m1_fixture_loads_and_each_gear_is_made_again_from_its_spec():
    names = pq.fixture_names()
    assert set(GEARS) <= set(names) and "layout_line_axis" in names
    for name in GEARS:
        fixture = pq.load_fixture(name)
        assert fixture.regenerated and fixture.spec is not None and fixture.plan.ops[0].template == ""
        target = pq.edit_target(fixture)
        assert target["global"] == "No. of Teeth" and int(target["to"]) == int(target["from"]) + 15
    assert pq.edit_target(pq.load_fixture("spur_involute")) == {"global": "No. of Teeth", "from": "25", "to": "40"}
    layout = pq.load_fixture("layout_line_axis")
    assert not layout.regenerated and layout.spec is None
    with pytest.raises(pq.FixtureError, match="no-edit"):
        pq.edit_target(layout)


def _copy_fixtures(tmp_path, name="spur_involute"):
    folder = tmp_path / "m1"
    folder.mkdir()
    for suffix in ("job.json", "trace.json"):
        shutil.copy(os.path.join(pq.FIXTURES_DIR, f"{name}.{suffix}"), folder / f"{name}.{suffix}")
    return folder


def test_a_fixture_whose_job_changed_or_drifted_from_its_generator_is_refused(tmp_path):
    folder = _copy_fixtures(tmp_path)
    job_path = folder / "spur_involute.job.json"
    job = json.loads(job_path.read_text(encoding="utf-8"))
    job["plan"]["ops"][1]["expression"] = "26"
    job_path.write_text(json.dumps(job), encoding="utf-8")
    with pytest.raises(pq.FixtureError, match="jobSha256"):
        pq.load_fixture("spur_involute", str(folder))
    # The digest is made to agree, but the spec no longer makes this job: drift, refused.
    trace_path = folder / "spur_involute.trace.json"
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    trace["jobSha256"] = pq.canonical_sha256(job)
    trace_path.write_text(json.dumps(trace), encoding="utf-8")
    with pytest.raises(pq.FixtureError, match="drifted"):
        pq.load_fixture("spur_involute", str(folder))


@pytest.mark.parametrize("name", ["../spur_involute", "Spur", "", "a/b"])
def test_a_fixture_name_is_never_a_path(name):
    with pytest.raises(pq.FixtureError, match="not a fixture name"):
        pq.load_fixture(name)


def test_a_job_to_send_is_the_fixtures_own_but_for_a_fresh_request_key(tmp_path):
    fixture = pq.load_fixture("helical")
    key = pq.new_request_key("helical")
    job = pq.job_for(fixture, key)
    assert job["requestKey"] == key != fixture.job["requestKey"]
    assert dict(job, requestKey="") == dict(fixture.job, requestKey="")
    requests = pq.extension_requests(fixture, job, "Part7")
    build, read = requests["build"], requests["read"]
    assert build["entry"] == "part.build" and build["newDocument"] == "part" and build["effects"] == \
        "edits-open-document" and build["writeContract"] == "agent-v1" and build["recoveryPolicy"] == "agent-managed"
    assert build["params"] == {"preferences": ["swInputDimValOnCreate"]} and build["job"] is job
    assert read["entry"] == "part.read" and read["effects"] == "read-only" and read["targets"] == ["doc:Part7"]
    assert read["job"] == dict(job, job="part.read") and "newDocument" not in read
    assert all(len(line) <= 240 for line in build["summary"] + read["summary"])


def test_the_request_command_writes_the_job_verbatim_and_never_over_a_file(tmp_path, capsys):
    out = tmp_path / "req"
    args = ["request", "--fixture", "bevel", "--out", str(out), "--request-key", "gj-test-bevel-1"]
    assert pq.main(args) == 0
    job = json.loads((out / "bevel-gj-test-bevel-1.job.json").read_text(encoding="utf-8"))
    assert job == pq.job_for(pq.load_fixture("bevel"), "gj-test-bevel-1")
    assert pq.main(args) == 2 and "never written over" in capsys.readouterr().out


# -- the Python reference, on a fake session ---------------------------------------------------------------------------


class App:
    def __init__(self):
        self.toggle = True

    def GetUserPreferenceToggle(self, which):  # noqa: N802 - a COM member's name
        return self.toggle


class HostDoc:
    def __init__(self, title, path, flag):
        self.GetTitle, self.GetPathName, self.GetSaveFlag = title, path, flag


class QualifyFake(FakeSolidWorks):
    """FakeSolidWorks with what the qualification reads besides the build: the session's documents, the preference,
    the title, the whole feature tree, each equation's value, the bodies, and a volume that follows the tooth count."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._app = App()
        self.host = []
        self.made_title = ""
        self.path_now = ""

    def new_part(self, template=""):
        info = super().new_part(template)
        self.made_title = info.title
        self.host.append(HostDoc(info.title, "", True))
        return info

    def set_rebuild_suppressed(self, suppressed):
        super().set_rebuild_suppressed(suppressed)
        swcom._put_plain(self._app, "CommandInProgress", bool(suppressed), "Session.set_rebuild_suppressed")

    def _walk_documents(self):
        return list(self.host)

    def document_title(self):
        return self.made_title

    def document_path(self):
        return self.path_now

    def equations(self):
        values = self.equation_values()
        return [(text, float(values.get(split_equation(text)[0], 0.0))) for text in self.equations_text]

    def features(self):
        return [swcom.FeatureInfo(s.name, s.type_name) for s in self.feature_states()]

    def solid_body_count(self):
        return 1

    def volume_mm3(self):
        return 1000.0 + 10.0 * self.equation_values().get("No. of Teeth", 0.0)

    def close_document(self, title):
        super().close_document(title)
        self.host = [d for d in self.host if d.GetTitle != title]


def _python_run(fake, name="spur_involute", close=False, edit=True):
    fixture = pq.load_fixture(name)
    target = pq.edit_target(fixture) if edit else None
    log = swcom.start_call_log()
    try:
        job = pq.run_fixture(fake, fixture, target, log, close=close)
    finally:
        swcom.stop_call_log()
    agent = reference.sw_agent_record(IDLE, dict(IDLE), False)
    return pq.python_evidence(fixture, "34.0.0", job, log, agent, target), job


@pytest.mark.parametrize("name", GEARS)
def test_each_gear_builds_reads_and_edits_on_the_fake_into_whole_evidence(name):
    fake = QualifyFake()
    data, job = _python_run(fake, name)
    assert data["complete"], data["problems"]
    fixture = pq.load_fixture(name)
    target = pq.edit_target(fixture)
    names = [c[0] for c in fake.calls]
    assert names.count("new_part") == 1 and "save_as" not in names and "open_document" not in names
    assert ("set_global_variable", (target["global"], target["to"])) in fake.calls
    assert data["edit"]["valueRead"] == float(target["to"]) and data["edit"]["rebuilt"] is True
    assert data["baseline"]["measurements"]["volumeMm3"] != data["edit"]["measurements"]["volumeMm3"]
    assert [s["name"] for s in data["baseline"]["measurements"]["sketches"]] == fixture.sketches
    assert data["plan"]["sha256"] == compare.plan_digest(fixture.plan.ops)
    assert data["fixture"]["regenerated"] and pq.evidence_problems(pq.scrub(data), pq.PYTHON) == []


def test_several_fixtures_in_one_session_each_start_empty_and_close_their_part():
    fake = QualifyFake()
    first, _ = _python_run(fake, "spur_involute", close=True)
    second, _ = _python_run(fake, "helical", close=True)
    assert first["complete"] and second["complete"] and fake.host == []
    assert first["document"]["closedAfter"] and second["document"]["closedAfter"]


def test_an_open_document_refuses_the_run_and_nothing_is_made():
    fake = QualifyFake()
    fake.host = [HostDoc("Bracket", "C:\\Users\\someone\\Bracket.SLDPRT", False)]
    data, job = _python_run(fake)
    assert "refused" in job and not any(c[0] == "new_part" for c in fake.calls)
    assert not data["complete"]


def test_a_failed_read_keeps_every_other_measurement_and_the_edit():
    fake = QualifyFake()

    def broken():
        raise swcom.SolidWorksError("Volume would not come.")
    fake.volume_mm3 = broken
    data, _ = _python_run(fake)
    baseline = data["baseline"]
    assert "volumeMm3" not in baseline["measurements"] and baseline["readErrors"]["volumeMm3"] == \
        "Volume would not come."
    assert {"equations", "features", "featureStates", "sketches", "bodies", "saveFlag"} <= set(baseline["measurements"])
    assert data["edit"]["made"] and data["edit"]["valueRead"] == 40.0
    assert not data["complete"] and any("baseline: volumeMm3 was not read (Volume would not come.)" in p
                                        for p in data["problems"])


def test_an_edit_that_raises_keeps_the_baseline_and_still_reads_after_it():
    fake = QualifyFake()

    def refuse(name, expression):
        raise swcom.SolidWorksError(f"There is no global variable \"{name}\" in Part1.")
    fake.set_global_variable = refuse
    data, _ = _python_run(fake)
    assert data["baseline"]["measurements"]["volumeMm3"] == 1250.0
    edit = data["edit"]
    assert edit["made"] is False and edit["rebuilt"] is None and edit["valueRead"] == 25.0
    assert edit["measurements"]["volumeMm3"] == 1250.0 and "The edit stopped" in edit["problems"][0]
    assert not data["complete"] and any("the edit was not made cleanly" in p for p in data["problems"])


def test_an_untraced_member_reached_makes_the_evidence_incomplete_and_keeps_the_measurements():
    fake = QualifyFake()
    original = fake.rebuild

    def rebuild(kind=None):
        fake.delete_mate("stray")                # a member swcom reaches outside its call log
        return original(kind)
    fake.delete_mate = lambda handle: None
    watch = pq.UntracedWatch(fake)
    fake.rebuild = rebuild
    fixture = pq.load_fixture("spur_involute")
    log = swcom.start_call_log()
    try:
        job = pq.run_fixture(fake, fixture, pq.edit_target(fixture), log, watch=watch)
    finally:
        swcom.stop_call_log()
    data = pq.python_evidence(fixture, "34.0.0", job, log, reference.sw_agent_record(IDLE, dict(IDLE), False),
                              pq.edit_target(fixture))
    assert data["callLog"]["untracedReached"] == ["delete_mate"] and not data["complete"]
    assert data["baseline"]["measurements"]["bodies"] == 1 and data["edit"]["made"]


def test_a_build_that_fails_is_not_edited_and_says_why():
    fake = QualifyFake()
    original = fake.rebuild
    fake.rebuild = lambda kind=None: (original(kind), False)[1]
    data, job = _python_run(fake)
    assert data["edit"] is None and not data["complete"]
    assert any("The build did not run clean to the end" in p and "did not rebuild" in p for p in data["problems"])
    assert any("The edit was not made, because the build did not run clean." == p for p in data["problems"])
    assert "baseline" in job                       # the part is still read: a measurement of what was built


def test_no_edit_is_named_as_missing():
    data, _ = _python_run(QualifyFake(), edit=False)
    assert data["edit"] is None and not data["complete"]
    assert any("No edit was asked for" in p for p in data["problems"])


# -- the C# side, from receipts ----------------------------------------------------------------------------------------


def _as_result(data, job, side_title="Part3", read_of=None, measurements=None):
    """A C# job result (§2.4) holding what one Python evidence measured, as the library would report it."""
    m = measurements if measurements is not None else (read_of or data["baseline"]["measurements"])
    read = {"equations": [[r["text"], r["value"]] for r in m["equations"]],
            "features": [[f["name"], f["type"]] for f in m["features"]],
            "featureStates": [[s["name"], s["type"], s["code"], s["warning"]] for s in m["featureStates"]],
            "sketches": {s["name"]: s["status"] for s in m["sketches"]},
            "bodies": m["bodies"], "volumeMm3": m["volumeMm3"], "saveFlag": True, "rebuildStatus": 0}
    return {"schema": 1, "job": job["job"], "requestKey": job["requestKey"], "ok": True,
            "library": {"name": "gear-generator", "version": "0.4.0", "form": "library"},
            "solidworks": {"revision": "34.0.0"},
            "document": {"title": side_title, "path": "", "documentRef": ""}, "read": read, "readErrors": {},
            "callLog": {"format": 1, "complete": True, "problems": [], "untracedReached": [], "entries": []},
            "readLog": {"format": 1, "entries": [{"seq": 1, "phase": "read", "op": "invoke", "member": "GetTitle",
                                                  "args": [], "ms": 0.1, "result": side_title, "error": None}]}}


def _csharp_logs(python_data):
    """The worker's two logs: the build's calls (as Python's, its step labels its own) and the read log."""
    entries = []
    for e in python_data["callLog"]["phases"]["build"]:
        c = {k: v for k, v in e.items() if k != "python"}
        c["phase"] = "AddGlobal \"Module\""
        entries.append(c)
    reads = [{"seq": 1, "phase": "read features", "op": "invoke", "member": "FirstFeature", "args": [], "ms": 0.1,
              "result": {"object": "com"}, "error": None}]
    return ({"format": 1, "complete": True, "problems": [], "untracedReached": [], "entries": entries},
            {"format": 1, "entries": reads})


def _receipts(python_data, fixture, job):
    build = _as_result(python_data, job)
    build.update({"trig": python_data["build"]["trig"], "done": 12, "failures": [], "stoppedAt": "",
                  "features": python_data["build"]["features"], "dimensions": python_data["build"]["dimensions"],
                  "manual": [], "checks": [], "rebuilt": True, "saved": ""})
    build["callLog"], build["readLog"] = _csharp_logs(python_data)
    build["preference"] = {"inputDimValOnCreate": {"before": True, "inside": False, "after": True}}
    build["batch"], build["endBuild"], build["timing"] = {"problems": []}, {"problems": []}, {"totalMs": 20500}
    read = _as_result(python_data, dict(job, job="part.read", requestKey=job["requestKey"] + "-r1"))
    edited = _as_result(python_data, dict(job, job="part.read", requestKey=job["requestKey"] + "-r2"),
                        measurements=python_data["edit"]["measurements"])
    document = {"documentRef": REF, "path": "", "title": "Part3", "configuration": "Default", "dirty": True,
                "stamp": 139, "type": 1, "visible": True}
    poll = {"ok": True, "id": "j_01ARZ3NDEKTSV4RRFFQ69G5FAV", "state": "done", "sessionLabel": "s-0123456789ab",
            "outcome": {"ok": True, "changeId": "c_01ARZ3NDEKTSV4RRFFQ69G5FAV", "result": build,
                        "document": document,
                        "artifacts": [{"artifactRef": "artifact:" + "a" * 32, "document": document}]}}
    reads = [{"ok": True, "id": f"j_01ARZ3NDEKTSV4RRFFQ69G5FB{n}", "state": "done", "sessionLabel": "s-0123456789ab",
              "requestKey": key, "outcome": {"ok": True, "value": value}}
             for n, value, key in ((0, read, read["requestKey"]), (1, json.dumps(edited), edited["requestKey"]))]
    return poll, reads[0], reads[1]


REF = "document:" + "4" * 32
BASE_TOKEN, EDITED_TOKEN = "state:" + "b" * 64, "state:" + "e" * 64


def _observed(stamp=139, token=BASE_TOKEN, ref=REF):
    return {"documentRef": ref, "configuration": "Default", "stamp": stamp, "dirty": True, "stateToken": token}


OBSERVED = [_observed(), _observed()]
EDIT_OBSERVED = [{"ok": True, "value": 1.0, "observation": _observed(151, EDITED_TOKEN)},
                 {"ok": True, "value": 1.0, "observation": _observed(151, EDITED_TOKEN)}]


def _pair(name="spur_involute"):
    python_data, _ = _python_run(QualifyFake(), name)
    fixture = pq.load_fixture(name)
    job = pq.job_for(fixture, f"gj-test-{name.replace('_', '-')}")
    build, read, edited = _receipts(python_data, fixture, job)
    csharp = pq.csharp_evidence(fixture, job, build, read, edited, pq.edit_target(fixture), "by hand", True,
                                {"bridgeSeconds": 41.4}, observations=OBSERVED, edit_observations=EDIT_OBSERVED)
    return python_data, csharp, (fixture, job, build, read, edited)


def _cs(fixture, job, build, read, edited, method="by hand", attested=True, **kw):
    """csharp_evidence with the observations a coordinator takes, unless the test gives its own."""
    kw.setdefault("observations", OBSERVED)
    kw.setdefault("edit_observations", EDIT_OBSERVED)
    return pq.csharp_evidence(fixture, job, build, read, edited, pq.edit_target(fixture), method, attested, **kw)


def test_csharp_evidence_from_whole_receipts_is_whole_and_unwraps_every_receipt_form():
    python_data, csharp, _ = _pair()
    assert csharp["complete"], csharp["problems"]
    assert csharp["service"]["build"]["changeId"].startswith("c_") and csharp["service"]["build"]["artifacts"] == 1
    phases = csharp["callLog"]["phases"]
    assert csharp["callLog"]["stepLabels"] == ["AddGlobal \"Module\""]
    assert len(phases["build"]) == len(python_data["callLog"]["phases"]["build"])
    assert [(e["phase"], e["step"]) for e in phases["readback"]] == [("readback", "read features")]
    assert [e["phase"] for e in phases["read"]] == ["read"] and [e["phase"] for e in phases["editread"]] == ["editread"]
    assert csharp["timings"] == {"bridgeSeconds": 41.4, "workerSeconds": 20.5}
    assert csharp["edit"]["made"] and csharp["edit"]["rebuilt"] and csharp["consistency"] == []


def test_the_operator_must_attest_the_hand_edit():
    _, _, (fixture, job, build, read, edited) = _pair()
    data = _cs(fixture, job, build, read, edited, attested=False)
    assert not data["complete"] and any("operator has not confirmed" in p for p in data["problems"])


def test_csharp_evidence_names_what_is_missing_and_fills_nothing_in():
    _, _, (fixture, job, build, read, edited) = _pair()
    data = _cs(fixture, job, build, None, None)
    assert data["baseline"] is None and data["edit"]["measurements"] == {} and not data["complete"]
    assert "baseline measurements are missing" in data["problems"]
    failed = {"ok": True, "state": "done", "sessionLabel": "s-0123456789ab", "outcome": {
        "ok": False, "error": {"code": "extension_failed", "message": "The build stopped at the cut."},
        "extensionResult": dict(build["outcome"]["result"], ok=False, rebuilt=False,
                                failures=[["cut", "SolidWorks refused the cut."]], stoppedAt="cut")}}
    data = _cs(fixture, job, failed, read, edited)
    assert data["build"]["stoppedAt"] == "cut" and data["service"]["build"]["error"]["code"] == "extension_failed"
    assert not data["complete"] and data["baseline"]["measurements"]["bodies"] == 1


def test_a_cut_result_is_never_taken_for_the_result(tmp_path):
    cut = {"ok": True, "truncated": True, "fullResultPath": str(tmp_path / "missing.json"), "value": "{\"job\":"}
    result, envelope, problems = pq.job_result(cut)
    assert result is None and envelope["truncated"] and "cut the result" in problems[0]
    _, _, (_, _, build, _, _) = _pair()
    whole = tmp_path / "whole.json"
    whole.write_text(json.dumps(build["outcome"]), encoding="utf-8")
    result, _, problems = pq.job_result(dict(cut, fullResultPath=str(whole)))
    assert problems == [] and result["job"] == "part.build"


def test_a_result_for_another_request_or_another_job_is_refused():
    _, _, (fixture, job, build, read, edited) = _pair()
    other = copy.deepcopy(build)
    other["outcome"]["result"]["requestKey"] = "gj-someone-else"
    data = _cs(fixture, job, other, read, edited)
    assert any("answers request" in p for p in data["problems"])
    changed = copy.deepcopy(job)
    changed["plan"]["ops"][1]["expression"] = "26"
    data = _cs(fixture, changed, build, read, edited)
    assert any("not the fixture's job" in p for p in data["problems"])


def test_the_build_read_and_the_independent_read_must_agree():
    _, _, (fixture, job, build, read, edited) = _pair()
    moved = copy.deepcopy(read)
    moved["outcome"]["value"]["read"]["volumeMm3"] *= 1.01
    moved["outcome"]["value"]["read"]["rebuildStatus"] = 2
    data = _cs(fixture, job, build, moved, edited)
    assert any("volumes" in c for c in data["consistency"]) and any("waiting for a rebuild" in c
                                                                    for c in data["consistency"])
    assert not data["complete"]


# -- the comparison ----------------------------------------------------------------------------------------------------


def test_matching_sides_are_equivalent_and_the_report_is_deterministic():
    python_data, csharp, _ = _pair()
    python_data, csharp = pq.scrub(python_data), pq.scrub(csharp)
    one = pq.compare_evidence(python_data, csharp, EMPTY_DIFFS)
    two = pq.compare_evidence(copy.deepcopy(python_data), copy.deepcopy(csharp), EMPTY_DIFFS)
    assert one["verdict"] == "equivalent" and one["ok"], [c for c in one["checks"] if c["ok"] is not True]
    assert json.dumps(one, sort_keys=True) == json.dumps(two, sort_keys=True)
    assert "createdAt" not in one and one["timings"]["judged"] is False
    assert {c["id"] for c in one["checks"]} >= {"baseline-equations", "baseline-volume", "edit-volume", "call-log",
                                                 "baseline-globals-python", "baseline-globals-csharp",
                                                 "edit-changed-geometry", "csharp-read-consistency"}


def test_m0_and_m1_contracts_never_pass_as_each_other():
    python_data, csharp, _ = _pair()
    m0_diffs = {"schema": compare.DIFFERENCES_SCHEMA, "schemaVersion": 1, "rules": []}
    assert pq.differences_problems(m0_diffs) and compare.differences_problems(EMPTY_DIFFS)
    assert compare.evidence_problems(python_data, compare.PYTHON)[0].startswith("schema is not")
    m0_like = dict(python_data, schema=compare.EVIDENCE_SCHEMA)
    assert pq.evidence_problems(m0_like, pq.PYTHON)[0].startswith("schema is not")
    report = pq.compare_evidence(python_data, csharp, m0_diffs)
    assert report["verdict"] == "incomplete-evidence" and not report["ok"]
    assert next(c for c in report["checks"] if c["id"] == "call-log")["ok"] is None


def test_incomplete_evidence_is_never_equivalent_and_unmade_checks_are_null():
    python_data, csharp, (fixture, job, build, read, _) = _pair()
    partial = _cs(fixture, job, build, read, None)
    report = pq.compare_evidence(python_data, partial, EMPTY_DIFFS)
    assert report["verdict"] == "incomplete-evidence" and not report["ok"]
    by_id = {c["id"]: c for c in report["checks"]}
    assert by_id["baseline-volume"]["ok"] is True and by_id["edit-volume"]["ok"] is None
    assert by_id["edit-changed-geometry"]["ok"] is None and by_id["edit-made-and-rebuilt"]["ok"] is False


@pytest.mark.parametrize("damage, check", [
    (lambda d: d["baseline"]["measurements"]["equations"][2].update(value=99.0), "baseline-equations"),
    (lambda d: d["baseline"]["measurements"]["features"].reverse(), "baseline-features"),
    (lambda d: d["baseline"]["measurements"].update(volumeMm3=1250.1), "baseline-volume"),
    (lambda d: d["baseline"]["measurements"]["sketches"][0].update(status=2), "baseline-sketches"),
    (lambda d: d["edit"]["measurements"].update(volumeMm3=d["baseline"]["measurements"]["volumeMm3"]),
     "edit-changed-geometry"),
])
def test_each_difference_in_the_part_fails_its_check(damage, check):
    python_data, csharp, _ = _pair()
    damage(csharp)
    report = pq.compare_evidence(python_data, csharp, EMPTY_DIFFS)
    by_id = {c["id"]: c for c in report["checks"]}
    assert by_id[check]["ok"] is False and report["verdict"] == "not-equivalent"


def test_a_global_off_the_maths_fails_on_the_side_that_reads_it():
    python_data, csharp, _ = _pair()
    for d in (python_data, csharp):
        for row in d["baseline"]["measurements"]["equations"]:
            if row["text"].startswith('"Module"'):
                row["value"] = 2.0
    report = pq.compare_evidence(python_data, csharp, EMPTY_DIFFS)
    by_id = {c["id"]: c for c in report["checks"]}
    assert by_id["baseline-equations"]["ok"] is True       # the two sides agree with each other ...
    assert by_id["baseline-globals-python"]["ok"] is False and by_id["baseline-globals-csharp"]["ok"] is False


def _extra_call(csharp, member="GetTitle"):
    entries = csharp["callLog"]["phases"]["build"]
    entries.insert(3, {"seq": 0, "phase": "build", "op": "invoke", "member": member, "args": [], "ms": 0.1,
                       "result": "<x>", "error": None})
    for n, e in enumerate(entries, start=1):
        e["seq"] = n


def test_a_call_difference_is_cleared_only_by_a_written_rule_with_its_count(tmp_path):
    python_data, csharp, _ = _pair()
    _extra_call(csharp)
    report = pq.compare_evidence(python_data, csharp, EMPTY_DIFFS)
    assert report["verdict"] == "not-equivalent" and len(report["callLog"]["unexplained"]) == 1
    draft = pq.draft_differences(report, python_data, csharp)
    assert [r["kind"] for r in draft["rules"]] == ["csharp-only"] and draft["rules"][0]["count"] == 1
    assert pq.differences_problems(draft)                                 # empty reasons: refused
    assert pq.compare_evidence(python_data, csharp, draft)["verdict"] == "incomplete-evidence"
    filled = copy.deepcopy(draft)
    filled["rules"][0].update(reason="The library reads the title once more before the cut.", evidence="a test")
    assert pq.differences_problems(filled) == []
    assert pq.compare_evidence(python_data, csharp, filled)["verdict"] == "equivalent"
    filled["rules"][0]["count"] = 2
    assert pq.compare_evidence(python_data, csharp, filled)["verdict"] == "not-equivalent"
    scoped = copy.deepcopy(filled)
    scoped["rules"][0].update(count=1, fixtures=["helical"])
    assert pq.compare_evidence(python_data, csharp, scoped)["verdict"] == "not-equivalent"


def test_the_command_line_compares_once_and_drafts_without_clearing(tmp_path, capsys):
    python_data, csharp, _ = _pair()
    _extra_call(csharp)
    paths = {}
    for name, data in (("py", python_data), ("cs", csharp), ("diffs", EMPTY_DIFFS)):
        paths[name] = tmp_path / f"{name}.json"
        pq.write_new(str(paths[name]), data)
    report = tmp_path / "report.json"
    assert pq.main(["compare", str(paths["py"]), str(paths["cs"]), "--differences", str(paths["diffs"]),
                    "--out", str(report)]) == 1
    first = report.read_bytes()
    assert pq.main(["compare", str(paths["py"]), str(paths["cs"]), "--differences", str(paths["diffs"]),
                    "--out", str(report)]) == 2
    again = tmp_path / "again.json"
    pq.main(["compare", str(paths["py"]), str(paths["cs"]), "--differences", str(paths["diffs"]), "--out", str(again)])
    assert again.read_bytes() == first
    draft = tmp_path / "draft.json"
    assert pq.main(["draft-differences", str(paths["py"]), str(paths["cs"]), "--out", str(draft)]) == 0
    assert pq.differences_problems(json.loads(draft.read_text(encoding="utf-8")))


def test_the_csharp_command_writes_evidence_from_receipt_files(tmp_path):
    _, _, (fixture, job, build, read, edited) = _pair()
    files = {}
    for name, data in (("job", job), ("build", build), ("read", read), ("edit", edited), ("seen", OBSERVED),
                       ("seen2", EDIT_OBSERVED)):
        files[name] = tmp_path / f"{name}.json"
        files[name].write_text(json.dumps(data), encoding="utf-8")
    out = tmp_path / "out"
    code = pq.main(["csharp", "--fixture", "spur_involute", "--job", str(files["job"]), "--build", str(files["build"]),
                    "--read", str(files["read"]), "--edit-read", str(files["edit"]), "--operator-attested",
                    "--observations", str(files["seen"]), "--edit-observations", str(files["seen2"]),
                    "--bridge-seconds", "41.4", "--out", str(out)])
    [written] = list(out.iterdir())
    data = json.loads(written.read_text(encoding="utf-8"))
    assert code == 0 and data["complete"] and data["timings"] == {"bridgeSeconds": 41.4, "workerSeconds": 20.5}


# -- privacy and the command line's refusals ---------------------------------------------------------------------------


def test_scrub_takes_out_paths_sids_addresses_and_secrets():
    data = {"error": "Could not open C:\\Users\\someone\\Secret.SLDPRT for S-1-5-21-111-222-333-1001",
            "pipe": "\\\\.\\pipe\\SwAgent-S-1-5-21-111-222-333-1001-inst", "who": "mail someone@example.com",
            "grant": "g-123456", "equation": '"D1@Plane.1"= 3', "nested": [{"ownerToken": "abc"}]}
    clean = pq.scrub(data)
    text = json.dumps(clean)
    assert "someone" not in text and "S-1-5-21" not in text and "g-123456" not in text and "abc" not in text
    assert clean["equation"] == '"D1@Plane.1"= 3' and pq.privacy_problems(clean) == []
    assert len(pq.privacy_problems(data)) >= 4


def test_evidence_written_holds_no_path_of_the_users(tmp_path):
    fake = QualifyFake()

    def broken():
        raise swcom.SolidWorksError("Could not read C:\\Users\\someone\\Secret Bracket.SLDPRT.")
    fake.volume_mm3 = broken
    data, _ = _python_run(fake)
    path = tmp_path / "e.json"
    pq.write_new(str(path), data)
    assert "someone" not in path.read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        pq.write_new(str(path), data)


def test_the_reference_refuses_to_start_without_pywin32_or_with_several_fixtures_and_no_close(monkeypatch, capsys):
    monkeypatch.setattr(swcom, "is_available", lambda: False)
    assert pq.main(["reference", "--pid", "1", "--out", "x", "--fixture", "spur_involute"]) == 2
    monkeypatch.setattr(swcom, "is_available", lambda: True)
    assert pq.main(["reference", "--pid", "1", "--out", "x", "--fixture", "spur_involute", "--fixture",
                    "helical"]) == 2
    assert "needs --close" in capsys.readouterr().out
    assert pq.main(["reference", "--pid", "1", "--out", "x", "--fixture", "layout_line_axis"]) == 2
    assert "no-edit" in capsys.readouterr().out


def test_the_fixtures_command_validates_every_fixture(capsys):
    assert pq.main(["fixtures"]) == 0
    out = capsys.readouterr().out
    assert all(f"{name}: " in out for name in GEARS) and "REFUSED" not in out


@pytest.mark.parametrize("damage, said", [
    (lambda r: r["preference"]["inputDimValOnCreate"].update(after=False), "not shown the same before and after"),
    (lambda r: r["preference"]["inputDimValOnCreate"].update(inside=True), "not shown off inside the build"),
    (lambda r: r.pop("preference"), "not shown the same before and after"),
    (lambda r: r["batch"].update(problems=["Kit.Batch's own rebuild failed."]), "batch reported: Kit.Batch's own"),
    (lambda r: r["endBuild"].update(problems=["putting the sketch settings back: no"]), "endBuild reported"),
])
def test_the_workers_own_records_are_held_to(damage, said):
    _, _, (fixture, job, build, read, edited) = _pair()
    build = copy.deepcopy(build)
    damage(build["outcome"]["result"])
    data = _cs(fixture, job, build, read, edited)
    assert not data["complete"] and any(said in p for p in data["problems"])


def test_a_failed_jobs_compacted_log_is_named_and_never_taken_for_a_log():
    _, _, (fixture, job, build, read, edited) = _pair()
    value = copy.deepcopy(build["outcome"]["result"])
    value.update(ok=False, failures=[["cut", "SolidWorks refused the cut."]], stoppedAt="cut",
                 callLog={"format": 1, "entries": 312, "complete": True, "failedCalls": [], "cut": "cut"},
                 readLog={"format": 1, "entries": 9})
    failed = {"ok": True, "state": "done", "sessionLabel": "s-0123456789ab",
              "outcome": {"ok": False, "error": {"code": "extension_failed", "message": "stopped"},
                          "extensionResult": value}}
    data = _cs(fixture, job, failed, read, edited)
    assert data["callLog"]["complete"] is False and data["callLog"]["phases"]["build"] == []
    assert any("cut to a count (312 entries)" in p for p in data["callLog"]["problems"])
    assert not data["complete"]


def test_a_bare_result_or_a_snippet_result_does_not_show_the_library_ran_under_a_grant():
    _, _, (fixture, job, build, read, edited) = _pair()
    bare = build["outcome"]["result"]
    data = _cs(fixture, job, bare, read, edited)
    assert not data["complete"] and any("part.build: the receipt does not show the job ran through SW-Agent's "
                                        "service under a grant" in p for p in data["problems"])
    snippet = copy.deepcopy(build)
    snippet["outcome"]["result"]["library"]["form"] = "snippet"
    data = _cs(fixture, job, snippet, read, edited)
    assert any("no snippet carries the library" in p for p in data["problems"])


# -- live, through the service transport against the service tests' fake bridge ----------------------------------------


def _live_bridge(build, read, edited):
    """The fake bridge answering part.build, part.read and runQuery observations of the built part (REF), stamp 139
    until the operator's edit, then 151."""
    from test_jobs_service import FakeBridge

    values = {"build": build["outcome"]["result"], "read": read["outcome"]["value"],
              "edit": json.loads(edited["outcome"]["value"])}
    bridge = FakeBridge()
    bridge.polls_before_done = 0
    bridge.reads, bridge.edited = [], False

    def outcome(record):
        data = record["input"]
        if record["operation"] == "runQuery":
            assert data == pq.observe_arguments(REF)
            seen = _observed(151, EDITED_TOKEN) if bridge.edited else _observed()
            return {"ok": True, "summary": "Ran the query.", "value": 11, "observation": seen}
        if data["entry"] == "part.build":
            value = dict(values["build"], requestKey=record["key"])
            return {"ok": True, "summary": "Created and verified.", "changeId": "c_" + record["id"][2:],
                    "result": value, "document": build["outcome"]["document"]}
        assert data["effects"] == "read-only" and data["targets"] == ["doc:Part3"] and "newDocument" not in data
        bridge.reads.append(record["key"])
        return {"ok": True, "summary": "Read.",
                "value": dict(values["read" if len(bridge.reads) == 1 else "edit"], requestKey=record["key"])}
    bridge.outcome = outcome
    return bridge


def _live_factory(bridge, operations=("runExtensionJob", "runQuery")):
    from gear_generator.jobs import service as sv
    from test_jobs_service import OWNER

    def factory():
        return sv.ServiceTransport(connector=bridge.connector, pipe_name=r"\\.\pipe\SwAgent-S-1-5-21-1-2-3-1001-t",
                                   owner_token=OWNER, sleep=lambda s: None, operations=operations)
    return factory


def _fresh_grant(path, offset=5.0):
    """The grant written as the coordinator writes it: after this caller connected (its time ``offset`` from now)."""
    from test_jobs_service import GRANT
    path.write_text(GRANT + "\n", encoding="utf-8")
    os.utime(path, (time.time() + offset, time.time() + offset))
    return path


def test_live_runs_both_stages_as_one_caller_each_observing_every_read_and_writes_whole_evidence(tmp_path, capsys):
    from test_jobs_service import GRANT, OWNER

    python_data, _, (fixture, _, build, read, edited) = _pair()
    bridge = _live_bridge(build, read, edited)
    package = tmp_path / "gear-m1-dev-package"
    (package / "worker").mkdir(parents=True)
    (package / "extension.json").write_text(json.dumps({"id": "gear-generator", "version": "0.4.0",
        "worker": {"entries": [{"name": "part.build"}, {"name": "part.read"}]}}), "utf-8")
    (package / "worker" / "GearGenerator.Worker.dll").write_bytes(b"il")
    (package / "worker" / "GearGenerator.Jobs.dll").write_bytes(b"jobs")
    grant = tmp_path / "grant.txt"
    out = tmp_path / "out"
    common = ["live", "--fixture", "spur_involute", "--out", str(out), "--grant-file", str(grant), "--grant-wait", "1",
              "--package", f"gear-generator={package}"]
    _fresh_grant(grant)
    assert pq.run_live(pq.parser().parse_args(common + ["--stage", "build"]), _live_factory(bridge)) == 0
    said = capsys.readouterr().out
    assert "consumed" in said and not grant.exists()
    key = said.split("--request-key ")[1].split()[0]
    job = json.loads((out / f"spur_involute-{key}.job.json").read_text(encoding="utf-8"))
    assert job == pq.job_for(fixture, key)
    kinds = [(bridge.jobs[j]["operation"], bridge.jobs[j]["key"]) for j in bridge.dispatched]
    assert kinds == [("runExtensionJob", key), ("runQuery", key + "-o1"), ("runExtensionJob", key + "-r1"),
                     ("runQuery", key + "-o2")]
    submitted = [bridge.jobs[j]["input"] for j in bridge.dispatched]
    assert submitted[0]["entry"] == "part.build" and submitted[0]["job"] == job and submitted[0]["params"] == {
        "preferences": ["swInputDimValOnCreate"]}
    assert submitted[2]["job"] == dict(job, job="part.read", requestKey=key + "-r1")
    # the edit-read stage refuses to run before the operator says the edit is made
    assert pq.run_live(pq.parser().parse_args(common + ["--stage", "edit-read", "--request-key", key]),
                       _live_factory(bridge)) == 2
    bridge.edited = True
    _fresh_grant(grant)                                                  # the first grant was consumed: a new one
    assert pq.run_live(pq.parser().parse_args(common + ["--stage", "edit-read", "--request-key", key,
                                                        "--operator-attested"]), _live_factory(bridge)) == 0
    assert bridge.reads == [key + "-r1", key + "-r2"] and len(bridge.dispatched) == 7
    [evidence] = [p for p in out.iterdir() if p.name.startswith("m1-csharp-")]
    data = json.loads(evidence.read_text(encoding="utf-8"))
    assert data["complete"], data["problems"]
    assert data["service"]["build"]["attributed"] and data["timings"]["bridgeSeconds"] >= 0
    identity = data["documentIdentity"]
    assert identity["tied"] and identity["baseline"]["order"].startswith("job ids")
    assert identity["afterEdit"]["stamp"] == 151 and identity["afterEdit"]["order"].startswith("job ids")
    assert data["tool"]["staged"]["verified"] and data["missingFacts"] == []
    written = "".join(p.read_text(encoding="utf-8") for p in out.iterdir())
    assert GRANT not in written and OWNER not in written and "S-1-5-21" not in written and str(tmp_path) not in written
    report = pq.compare_evidence(python_data, data, EMPTY_DIFFS)
    assert report["verdict"] == "equivalent", [c for c in report["checks"] if c["ok"] is not True]


def test_live_without_observations_or_packages_says_what_it_does_not_show(tmp_path, capsys):
    python_data, _, (fixture, _, build, read, edited) = _pair()
    bridge = _live_bridge(build, read, edited)
    grant = tmp_path / "grant.txt"
    out = tmp_path / "out"
    common = ["live", "--fixture", "spur_involute", "--out", str(out), "--grant-file", str(grant), "--grant-wait", "1",
              "--observe-via", "none", "--request-key", "gj-m1q-spur-involute-2"]
    _fresh_grant(grant)
    assert pq.run_live(pq.parser().parse_args(common + ["--stage", "build"]),
                       _live_factory(bridge, ("runExtensionJob",))) == 0
    _fresh_grant(grant)
    assert pq.run_live(pq.parser().parse_args(common + ["--stage", "edit-read", "--operator-attested"]),
                       _live_factory(bridge, ("runExtensionJob",))) == 1
    said = capsys.readouterr().out
    assert "tied to the built part by title only" in said and "not shown: which binaries" in said
    assert all(bridge.jobs[j]["operation"] == "runExtensionJob" for j in bridge.dispatched)


def test_live_sends_nothing_without_a_fresh_grant_and_never_reuses_a_key(tmp_path, capsys):
    from test_jobs_service import FakeBridge

    bridge = FakeBridge()
    common = ["live", "--fixture", "helical", "--out", str(tmp_path), "--grant-file", str(tmp_path / "none.txt"),
              "--grant-wait", "0", "--stage", "build", "--request-key", "gj-m1q-helical-1"]
    assert pq.run_live(pq.parser().parse_args(common), _live_factory(bridge)) == 2
    assert bridge.dispatched == [] and "no grant came" in capsys.readouterr().out
    assert pq.run_live(pq.parser().parse_args(common), _live_factory(bridge)) == 2      # the job file is there
    assert "already" in capsys.readouterr().out and bridge.dispatched == []
    stale = _fresh_grant(tmp_path / "stale.txt", offset=-120.0)
    common = ["live", "--fixture", "helical", "--out", str(tmp_path / "o2"), "--grant-file", str(stale),
              "--grant-wait", "0", "--stage", "build"]
    assert pq.run_live(pq.parser().parse_args(common), _live_factory(bridge)) == 2
    assert bridge.dispatched == [] and stale.exists() and "before this caller connected" in capsys.readouterr().out
    common[-1:] = ["build", "--edit-method", "in-gate"]
    assert pq.run_live(pq.parser().parse_args(common), _live_factory(bridge)) == 2
    assert "isolated-edit probe's" in capsys.readouterr().out


def test_a_job_made_again_elsewhere_is_the_same_when_only_the_last_places_differ():
    job = {"ops": [{"op": "Line", "end": [-17.520509831248418, 0.0]},
                   {"op": "AddGlobal", "expression": '"Module" * 12.02050983124842', "name": "Toe 2"}], "n": 3}
    near = copy.deepcopy(job)
    near["ops"][0]["end"][0] = -17.52050983124842
    near["ops"][1]["expression"] = '"Module" * 12.020509831248422'
    assert pq.same_job(job, near)[:2] == (True, 2) and pq.same_job(job, near)[2] < 1e-15
    assert pq.same_job(job, job) == (True, 0, 0.0)
    for change in (lambda j: j["ops"][0]["end"].__setitem__(0, -17.5205), lambda j: j.update(n=4),
                   lambda j: j["ops"][1].update(expression='"Modul" * 12.02050983124842'),
                   lambda j: j["ops"][1].update(name="Toe 3"), lambda j: j["ops"].pop()):
        other = copy.deepcopy(job)
        change(other)
        assert pq.same_job(job, other)[0] is False


def test_the_job_sent_is_the_fixtures_own_bytes_whatever_this_machine_would_make(monkeypatch):
    fixture = pq.load_fixture("bevel")
    monkeypatch.setattr(pq.parts, "part_build_job", lambda spec, key: (_ for _ in ()).throw(AssertionError("remade")))
    job = pq.job_for(fixture, "gj-test-bevel-2")
    assert json.dumps(dict(job, requestKey="")) == json.dumps(dict(fixture.job, requestKey=""))
    assert fixture.regeneration["made"] and fixture.summary()["regeneration"]["tolerance"] == 1e-12


# -- cut receipts, request keys and the part's identity ----------------------------------------------------------------


def _cut(receipt, key="result"):
    """``receipt`` as SW-Agent hands back a long one: the outcome cut, the whole elsewhere."""
    cut = copy.deepcopy(receipt)
    whole = cut["outcome"]
    cut["outcome"] = {k: v for k, v in whole.items() if k != key}
    cut["outcome"].update(truncated=True, fullResultPath="C:\\Users\\someone\\AppData\\Local\\results\\j_1.json",
                          jobHash="a" * 64)
    return cut, dict(whole, jobHash="a" * 64)


def test_a_cut_receipt_is_completed_from_its_whole_only_when_the_whole_is_its_own():
    _, _, (fixture, job, build, read, edited) = _pair()
    cut, whole = _cut(build)
    data = _cs(fixture, job, cut, read, edited, wholes={"build": whole})
    assert data["complete"], data["problems"]
    assert data["service"]["build"]["wholeFrom"] == "given" and data["service"]["build"]["truncated"]
    assert data["documentIdentity"]["documentRef"] == REF
    data = _cs(fixture, job, cut, read, edited)
    assert any("cut the result and its whole file is not here" in p for p in data["problems"])
    for change in ({"changeId": "c_someone"}, {"jobHash": "b" * 64}, {"ok": False},
                   {"document": dict(whole["document"], documentRef="document:" + "9" * 32)}):
        data = _cs(fixture, job, cut, read, edited, wholes={"build": dict(whole, **change)})
        assert not data["complete"] and any("is not this receipt's" in p for p in data["problems"]), change
    data = _cs(fixture, job, build, read, edited, wholes={"build": whole})
    assert any("not cut, or it was not used" in p for p in data["problems"])


def test_a_read_cut_to_its_value_is_completed_from_the_value():
    _, _, (fixture, job, build, read, edited) = _pair()
    cut, whole = _cut(read, key="value")
    data = _cs(fixture, job, build, cut, edited, wholes={"read": whole["value"]})
    assert data["complete"], data["problems"]
    data = _cs(fixture, job, build, cut, edited, wholes={"read": dict(whole["value"], requestKey="gj-other")})
    assert any("answers request 'gj-other', where the receipt is for" in p for p in data["problems"])


def test_a_windows_result_path_is_opened_under_wsl(monkeypatch):
    monkeypatch.setattr(pq.os, "name", "posix")
    monkeypatch.setattr(pq.os.path, "isfile", lambda p: p == "/mnt/c/Users/x/results/j_1.json")
    assert pq.local_path("C:\\Users\\x\\results\\j_1.json") == "/mnt/c/Users/x/results/j_1.json"
    assert pq.local_path("D:\\nowhere.json") is None and pq.local_path(None) is None


def test_each_job_answers_its_own_request_key():
    _, _, (fixture, job, build, read, edited) = _pair()
    same = copy.deepcopy(edited)
    value = json.loads(same["outcome"]["value"])
    same["requestKey"] = value["requestKey"] = read["outcome"]["value"]["requestKey"]
    same["outcome"]["value"] = value
    data = _cs(fixture, job, build, read, same)
    assert any("as part.read (baseline) does: each job needs its own key" in p for p in data["problems"])
    other = copy.deepcopy(read)
    other["requestKey"] = "gj-someone-else-r1"
    data = _cs(fixture, job, build, other, edited)
    assert any("where the receipt is for 'gj-someone-else-r1'" in p for p in data["problems"])


@pytest.mark.parametrize("seen, seen2, said", [
    (None, EDIT_OBSERVED, "part.read (baseline) is tied to the built part by title only"),
    ([_observed()], EDIT_OBSERVED, "one observation does not bracket the read"),
    ([_observed(ref="document:" + "9" * 32)] * 2, EDIT_OBSERVED, "not the part the build made"),
    ([_observed(), _observed(140, "state:" + "c" * 64)], EDIT_OBSERVED, "the part changed while it was read"),
    ([_observed(140)] * 2, EDIT_OBSERVED, "changed between the build and the baseline read (stamp 139 after the "
                                          "build, 140 at the read)"),
    (OBSERVED, OBSERVED, "observed the part in the baseline's state: nothing was edited"),
    (OBSERVED, [{"documentRef": REF, "stamp": 151}] * 2, "is not an sw_query observeDocument observation"),
])
def test_each_read_is_tied_to_the_built_part_by_reference_and_stamp(seen, seen2, said):
    _, _, (fixture, job, build, read, edited) = _pair()
    data = _cs(fixture, job, build, read, edited, observations=seen, edit_observations=seen2)
    assert not data["complete"] and data["documentIdentity"]["tied"] is False
    assert any(said in p for p in data["problems"]), data["problems"]
    assert "the reads are not tied to the built part by documentRef and stamp" in data["problems"]


def test_a_read_naming_its_document_needs_no_observation_and_a_build_naming_none_ties_nothing():
    _, _, (fixture, job, build, read, edited) = _pair()
    own = copy.deepcopy(read)
    own["outcome"]["value"]["document"]["documentRef"] = REF
    data = _cs(fixture, job, build, own, edited, observations=None)
    assert data["complete"], data["problems"]
    assert data["documentIdentity"]["baseline"]["tiedBy"] == ["the read's documentRef"]
    own["outcome"]["value"]["document"]["documentRef"] = "document:" + "9" * 32
    data = _cs(fixture, job, build, own, edited)
    assert any("read document:9999" in p for p in data["problems"])
    anonymous = copy.deepcopy(build)
    del anonymous["outcome"]["document"]
    data = _cs(fixture, job, anonymous, read, edited)
    assert any("names no documentRef for the part it made" in p for p in data["problems"])


# -- the edit made by SW-Agent, conditional on what the baseline read observed -----------------------------------------


def _sw_agent_write(**change):
    receipt = {"ok": True, "summary": "Verified the live part edit.", "changeId": "c_01ARZ3NDEKTSV4RRFFQ69G5FC0",
               "stage": "verified", "route": "live-edit", "outcome": "success", "actDispatched": True,
               "writeContract": "agent-v1", "recoveryPolicy": "agent-managed",
               "document": {"documentRef": REF, "path": "", "title": "Part3", "configuration": "Default",
                            "dirty": True, "stamp": 151, "type": 1, "visible": True},
               "verification": {"bystandersPreserved": True, "noNativeSave": True}}
    receipt.update(change)
    request = {"targets": [REF], "expectedState": BASE_TOKEN, "effects": "edits-open-document",
               "writeContract": "agent-v1", "recoveryPolicy": "agent-managed", "code": "...",
               "purpose": "Set No. of Teeth to 40 and rebuild."}
    return receipt, request


def test_an_edit_sw_agent_made_on_the_observed_baseline_is_its_own_provenance_and_needs_no_attestation():
    python_data, _, (fixture, job, build, read, edited) = _pair()
    write, request = _sw_agent_write()
    data = _cs(fixture, job, build, read, edited, method="sw-agent", attested=False, edit_write=write,
               edit_request=request)
    assert data["complete"], data["problems"]
    made = data["edit"]
    assert made["method"] == "sw-agent" and made["operatorAttested"] is None
    assert made["provenance"]["kind"] == "sw-agent-conditional-edit" and made["provenance"]["verified"]
    assert made["provenance"]["conditionalOnBaseline"] and made["provenance"]["via"] == "mcp"
    report = pq.compare_evidence(pq.scrub(python_data), pq.scrub(data), EMPTY_DIFFS)
    assert report["verdict"] == "equivalent", [c for c in report["checks"] if c["ok"] is not True]
    assert report["provenance"] == {"python": "m1-reference", "csharpEdit": "sw-agent-conditional-edit"}


@pytest.mark.parametrize("write_change, request_change, said", [
    ({"ok": False, "stage": "backup", "actDispatched": False, "outcome": "failed", "document": None,
      "error": {"code": "preflight_failed", "message": "The sketch includes a segment type whose live geometry "
                                                       "cannot be verified."},
      "diagnostic": {"kind": "request", "failingPrerequisite": "The sketch includes a segment type whose live "
                                                               "geometry cannot be verified.",
                     "affectedScope": [REF]}},
     {}, "SW-Agent did not make the edit: preflight_failed"),
    ({}, {"expectedState": "state:" + "c" * 64}, "not the state the baseline read observed"),
    ({}, {"expectedState": None}, "carries no expectedState"),
    ({}, {"targets": ["doc:Part3"]}, "not the built part's documentRef"),
    ({"route": "closed-edit"}, {}, "not SW-Agent's live part edit"),
    ({"document": {"documentRef": REF, "stamp": 150}}, {}, "the part changed between SW-Agent's edit (stamp 150)"),
    ({"document": {"documentRef": "document:" + "9" * 32, "stamp": 151}}, {}, "not the built part"),
])
def test_an_sw_agent_edit_not_shown_made_on_the_observed_baseline_leaves_the_evidence_incomplete(
        write_change, request_change, said):
    _, _, (fixture, job, build, read, edited) = _pair()
    write, request = _sw_agent_write(**write_change)
    if write.get("document") is None:
        del write["document"]
    request.update(request_change)
    data = _cs(fixture, job, build, read, edited, method="sw-agent", attested=False, edit_write=write,
               edit_request=request)
    assert not data["complete"] and data["edit"]["provenance"]["verified"] is False
    assert any(said in p for p in data["edit"]["provenance"]["problems"]), data["edit"]["provenance"]["problems"]
    assert any("SW-Agent's edit is not shown made on the built part" in p for p in data["problems"])


def test_an_sw_agent_edit_without_its_request_or_receipt_is_not_taken_on_trust(tmp_path):
    _, _, (fixture, job, build, read, edited) = _pair()
    write, _ = _sw_agent_write()
    data = _cs(fixture, job, build, read, edited, method="sw-agent", edit_write=write)
    assert any("request the edit was sent with is not given" in p for p in data["edit"]["provenance"]["problems"])
    data = _cs(fixture, job, build, read, edited, method="sw-agent")
    assert data["edit"]["provenance"]["problems"] == ["the SW-Agent edit's receipt was not given"]
    # an attestation does not stand in for SW-Agent's receipt, nor SW-Agent's receipt for a person's word
    data = _cs(fixture, job, build, read, edited, method="sw-agent", attested=True)
    assert not data["complete"]
    data = _cs(fixture, job, build, read, edited, method="by hand", attested=False, edit_write=write)
    assert not data["complete"] and data["edit"]["provenance"]["kind"] == "operator-attested-hand-edit"


def test_the_live_edit_read_stage_takes_sw_agents_edit_in_place_of_an_attestation(tmp_path, capsys):
    args = ["live", "--fixture", "spur_involute", "--out", str(tmp_path), "--grant-file", str(tmp_path / "g"),
            "--stage", "edit-read", "--request-key", "gj-m1q-spur-involute-1", "--edit-method", "sw-agent"]
    assert pq.run_live(pq.parser().parse_args(args), lambda: None) == 2
    assert "needs --edit-write" in capsys.readouterr().out


def test_a_job_made_again_on_another_python_is_recorded_as_built_and_near_the_fixtures():
    python_data, _, (fixture, job, build, read, edited) = _pair()
    near = copy.deepcopy(job)
    at = job["plan"]["ops"][29]["at"][1]
    near["plan"]["ops"][29]["at"][1] = math.nextafter(at, math.inf)     # Windows' Python made it so (2026-12-01)
    data = _cs(fixture, near, build, read, edited)
    assert data["complete"], data["problems"]
    assert data["plan"]["sha256"] != data["fixture"]["planSha256"]
    assert data["planEquivalence"]["same"] and data["planEquivalence"]["numbersDiffering"] == 1
    report = pq.compare_evidence(python_data, data, EMPTY_DIFFS)
    check = next(c for c in report["checks"] if c["id"] == "same-spec-and-plan")
    assert check["ok"] and "python exact, csharp within 1e-12" in check["detail"]
    far = copy.deepcopy(job)
    far["plan"]["ops"][29]["at"][1] += 1e-6
    assert any("not the fixture's job" in p for p in _cs(fixture, far, build, read, edited)["problems"])


# -- M0's reference evidence, taken in where it is the fixture's -------------------------------------------------------


def _m0_evidence():
    plan = reference.reference_plan(reference.reference_spec())
    log = swcom.start_call_log()
    try:
        job = reference.run_reference(QualifyFake(), plan, log)
    finally:
        swcom.stop_call_log()
    agent = reference.sw_agent_record(IDLE, dict(IDLE), False)
    return compare.redact(reference.evidence(reference.reference_spec(), plan, "34.0.0", job, log, agent))


def test_m0s_reference_evidence_is_taken_in_with_its_limits_declared_and_compares_within_them():
    m0 = _m0_evidence()
    assert m0["complete"], m0["problems"]
    fixture = pq.load_fixture("spur_involute")
    data = pq.import_m0(m0, fixture, "f" * 64)
    assert data["complete"], data["problems"]
    assert data["provenance"]["kind"] == "m0-reference" and data["provenance"]["notMeasured"] == ["features",
                                                                                                  "saveFlag"]
    assert "features" not in data["baseline"]["measurements"] and "saveFlag" not in data["edit"]["measurements"]
    assert all(s["warning"] is None for s in data["baseline"]["measurements"]["featureStates"])
    assert data["planEquivalence"]["exact"] and data["edit"]["provenance"] == {"kind": "api", "by": pq.M0_TOOL}
    _, csharp, _ = _pair()
    report = pq.compare_evidence(pq.scrub(data), csharp, EMPTY_DIFFS)
    assert report["verdict"] == "equivalent-within-limits" and report["ok"] is False
    assert report["limits"] == ["baseline-features", "edit-features"]
    assert all(c["ok"] is True for c in report["checks"] if c["id"] not in report["limits"]), \
        [c for c in report["checks"] if c["ok"] is not True]
    # a native M1 file claiming M0's limits without M0's proof is not whole
    claimed = dict(pq.scrub(data), provenance=dict(data["provenance"], planDigestReproduced=False))
    assert "M0's plan digest was not reproduced from its spec, so what M0 built is not known" in \
        pq.evidence_problems(claimed, pq.PYTHON)


@pytest.mark.parametrize("damage, said", [
    (lambda m: m["plan"].update(sha256="0" * 64), "is not what Python"),
    (lambda m: m["spec"].update(teeth="26"), "M0's spec is not the fixture's spec"),
    (lambda m: m["teethEdit"].update(to="41"), "is not the fixture's"),
    (lambda m: m.update(complete=False, problems=["the edit stopped"]), "not whole by its own contract"),
    (lambda m: m["tool"].update(name="someone/else.py"), "not written by probe/csharp/reference.py"),
    (lambda m: m.update(schema=pq.EVIDENCE_SCHEMA), "is not M0's Python reference evidence"),
    (lambda m: m["featureErrors"].append({"name": "Nowhere", "code": 2}), "name features its feature states"),
])
def test_m0_evidence_that_is_not_the_fixtures_or_not_whole_is_refused(damage, said):
    m0 = _m0_evidence()
    damage(m0)
    data = pq.import_m0(m0, pq.load_fixture("spur_involute"), "f" * 64)
    assert not data["complete"] and any(said in p for p in data["problems"]), data["problems"]


def test_m0_evidence_for_another_fixture_is_refused_and_the_command_writes_a_new_file(tmp_path, capsys):
    m0 = _m0_evidence()
    data = pq.import_m0(m0, pq.load_fixture("helical"), "f" * 64)
    assert not data["complete"] and any("M0's spec is not the fixture's spec" in p for p in data["problems"])
    source = tmp_path / "m0.json"
    source.write_text(json.dumps(m0), encoding="utf-8")
    assert pq.main(["import-m0", str(source), "--fixture", "spur_involute", "--out", str(tmp_path / "o")]) == 0
    [written] = list((tmp_path / "o").iterdir())
    data = json.loads(written.read_text(encoding="utf-8"))
    assert written.name.startswith("m1-reference-from-m0-spur_involute-") and data["complete"]
    assert data["provenance"]["file"]["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()


def test_the_live_receipt_of_a_cut_outcome_keeps_the_whole_and_the_evidence_takes_it():
    from gear_generator.jobs import service as sv

    _, _, (fixture, job, build, read, edited) = _pair()
    cut, whole = _cut(build)
    payload = {k: v for k, v in cut.items() if k != "outcome"}
    kept = pq.receipt_of(sv.ServiceResult("poll", dict(payload, outcome=cut["outcome"]),
                                          dict(whole, summary="Created.")))
    assert kept["outcome"]["wasCut"] and "fullResultPath" not in kept["outcome"]
    assert kept["outcome"]["document"]["documentRef"] == REF and kept["sessionLabel"]
    data = _cs(fixture, job, kept, read, edited)
    assert data["complete"], data["problems"]
    value_cut, value_whole = _cut(read, key="value")
    payload = {k: v for k, v in value_cut.items() if k != "outcome"}
    kept = pq.receipt_of(sv.ServiceResult("poll", dict(payload, outcome=value_cut["outcome"]), value_whole["value"]))
    assert kept["outcome"]["result"] == value_whole["value"]
    assert _cs(fixture, job, build, kept, edited)["complete"]
    unread = pq.receipt_of(sv.ServiceResult("poll", dict(payload, outcome=value_cut["outcome"]), None))
    assert "unread" in unread["outcome"]
    assert not _cs(fixture, job, build, unread, edited)["complete"]
