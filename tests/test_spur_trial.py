"""probe/csharp/spur_trial.py, the M0 spur runner, against a fake transport. No shim, no SW-Agent, no COM.

The answers here have the shape of the first SolidWorks 2026 trial's run.json (2026-12-01): SW-Agent's receipt fields,
a cut result whose file leaves the queue receipt out, the C#'s value. They are sanitised: ids, paths, timings and the
user's documents are made up; the feature names, types and their order are SolidWorks' own from that run."""

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

from gear_generator.jobs.transport import AcknowledgementLost, NotAdmitted, ToolResult

ROOT = Path(__file__).resolve().parents[1]


def _load(name, file):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "probe" / "csharp" / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


trial = _load("m0_spur_trial", "spur_trial.py")
reference = _load("m0_reference", "reference.py")
join_spur = _load("m0_join_spur", "join_spur.py")

STATUS = {
    "ok": True, "state": "ready", "connection": "attached",
    "solidWorks": {"pid": 4242, "revision": "34.0.0"}, "health": {"state": "ok", "attached": True},
    "versions": {"bridge": "0.9.0", "protocol": 1, "kit": "0.9.0"},
    "writeCapabilities": {
        "solidWorksRevision": "34.0.0", "workerGeneration": "g-1", "requestKey": True,
        "isolatedPartCreation": {
            "state": "conditional", "acceptedContracts": ["agent-v1"], "agentV1RecoveryPolicies": ["agent-managed"],
            "preferences": ["swInputDimValOnCreate"], "batch": True,
            "qualification": {"revision": "34.0.0", "verifiedOn": ["34.0.0"], "state": "verified"},
        },
    },
}
CODE = join_spur.checked(variant="build")
READ_CODE = join_spur.checked(variant="read")

# SolidWorks 2026's top-level walk of the trial's part (FirstFeature / GetNextFeature), and Session._walk's tree of it
# (sub-features included: the lights, the notes' end tag, each absorbed sketch a second time), from the 2026 run.
TOP_LEVEL = [
    ("Comments", "CommentsFolder"), ("Favorites", "FavoriteFolder"), ("History", "HistoryFolder"),
    ("Selection Sets", "SelectionSetFolder"), ("Sensors", "SensorFolder"), ("Design Binder", "DocsFolder"),
    ("Annotations", "DetailCabinet"), ("Surface Bodies", "SurfaceBodyFolder"), ("Solid Bodies", "SolidBodyFolder"),
    ("Lights and Cameras", "EnvFolder"), ("Markups", "InkMarkupFolder"), ("Equations", "EqnFolder"),
    ("Material <not specified>", "MaterialFolder"), ("Front Plane", "RefPlane"), ("Top Plane", "RefPlane"),
    ("Right Plane", "RefPlane"), ("Origin", "OriginProfileFeature"), ("Gear Axis", "RefAxis"),
    ("Blank Sketch", "ProfileFeature"), ("Blank", "Extrusion"), ("Tooth Space Sketch", "ProfileFeature"),
    ("Tooth Space", "ICE"), ("Teeth", "CirPattern"), ("Bore Sketch", "ProfileFeature"), ("Bore", "ICE"),
]
TREE = (TOP_LEVEL[:7] + [("Notes", "NotesAreaFtrFolder"), ("Notes1___EndTag___", "NotesAreaFtrFolder")]
        + TOP_LEVEL[7:10] + [("Ambient", "AmbientLight")] + [(f"Directional{i}", "DirectionLight") for i in (1, 2, 3)]
        + TOP_LEVEL[10:20] + [("Blank Sketch", "ProfileFeature")] + TOP_LEVEL[20:22]
        + [("Tooth Space Sketch", "ProfileFeature")] + TOP_LEVEL[22:] + [("Bore Sketch", "ProfileFeature")])
KEPT = ["Gear Axis", "Blank Sketch", "Blank", "Tooth Space Sketch", "Tooth Space", "Teeth", "Bore Sketch", "Bore"]
SKETCHES = {"Blank Sketch": 3, "Tooth Space Sketch": 3, "Bore Sketch": 3}


def equations(teeth):
    return [['"No. of Teeth"= ' + str(teeth), float(teeth)], ['"Module"= 1.5', 1.5],
            ['"Outer Diameter"= ( "No. of Teeth" + 2 ) * "Module"', (teeth + 2) * 1.5]]


def call(seq, member, phase="global", **fields):
    return {"seq": seq, "phase": phase, "op": "invoke", "member": member, "args": [], "ms": 1.0, "result": None,
            "error": None, **fields}


def kit(seq, member):
    return {"seq": seq, "phase": "batch", "op": "kit", "member": member, "args": [],
            "note": f"SW-Agent's {member} (Python makes its own COM calls here)"}


def csharp_value(title="Part7", **changes):
    """A value shaped as probe/csharp/spur/main_build.csx's ctx.SetResult (BuildResult-shaped, PLAN-MCP §2.4)."""
    value = {
        "schema": 1, "job": "part.build", "requestKey": "gj-x", "ok": True, "rebuilt": True, "trig": "degrees",
        "failures": [], "stoppedAt": "", "saved": "", "document": {"title": title, "path": "", "documentRef": ""},
        "features": KEPT, "dimensions": {"OD@Blank Sketch": "OD@Blank Sketch"}, "checks": [],
        "done": [f"new part {title}", "trig units measured: degrees"],
        "read": {"equations": equations(25), "features": [list(r) for r in TREE],
                 "featureStates": [[n, t, 0, False] for n, t in TOP_LEVEL], "featureErrors": [], "rebuildStatus": 0,
                 "sketches": dict(SKETCHES), "bodies": 1, "volumeMm3": 9717.124998915508, "saveFlag": True},
        "readErrors": {}, "batch": {"problems": []},
        "timing": {"newPartMs": 26, "trigMs": 117, "opsMs": 12914, "batchMs": 13177, "rebuildMs": 13946,
                   "verifyMs": 12500, "readMs": 15075, "totalMs": 15075},
        "preference": {"inputDimValOnCreate": {"before": True, "inside": False, "after": True}},
        "callLog": {"format": 1, "complete": True, "problems": [], "untracedReached": [],
                    "entries": [kit(1, "ctx.Document"), call(2, "GetTitle", phase="new part"), kit(3, "Kit.Batch"),
                                call(4, "Add2"), kit(5, "Kit.Batch end")]},
        "readLog": {"format": 1, "entries": [call(1, "GetCount", phase="read equations")]},
    }
    value.update(changes)
    return value


def ref(change):
    """An artifact reference as SW-Agent writes one: artifact: and 32 hex digits."""
    return "artifact:" + change.encode().hex().ljust(32, "0")


def document_ref(title):
    return "document:" + title.encode().hex().ljust(32, "0")


def receipt(title, change, stamp=139, verification=None):
    """SW-Agent's answer to an agent-v1 isolated part creation, its fields as the 2026 run's (sanitised)."""
    document = {"documentRef": document_ref(title), "path": "", "title": title, "configuration": "Default",
                "dirty": True, "stamp": stamp, "type": 1, "visible": True}
    return {
        "ok": True, "summary": "Created and verified an isolated untitled part.", "document": document,
        "artifacts": [{"artifactRef": ref(change), "changeId": change, "document": document}],
        "verification": {"bystandersPreserved": True, "noNativeSave": True} if verification is None else verification,
        "changeId": change, "planHash": "9" * 64, "stage": "verified", "route": "isolated-part-creation",
        "revision": "34.0.0", "recoveryPolicy": "agent-managed", "recoveryGuarantee": "retain-artifacts",
        "backupDir": "C:\\Users\\someone\\AppData\\Local\\SwAgentData-x\\backups\\" + change,
        "findings": [{"kind": "artifactRetained", "path": ref(change),
                      "detail": f"{document_ref(title)} {title} (stamp {stamp}, dirty True)"},
                     {"kind": "inputHoldOff", "path": "isolated-part-creation",
                      "detail": "The input hold ended with the operation."}],
        "actDispatched": True, "writeContract": "agent-v1", "outcome": "success"}


def answer(value=None, change="c_1", job="j_1", title="Part7", **fields):
    payload = receipt(title, change, **{k: fields.pop(k) for k in ("verification",) if k in fields})
    payload.update(result=value, queueReceipt={"slot": "user", "changeId": change, "jobs": [{"jobId": job}]})
    payload.update(fields)
    return payload


def documents(*rows):
    """sw_query OpenDocuments()'s answer: DocInfo rows under their C# names; an untitled part's Path is null."""
    return {"ok": True, "value": [{"Path": path or None, "Title": title, "Type": "Part", "Visible": True,
                                   "Dirty": dirty, "ActiveConfiguration": "Default", "IsActive": False}
                                  for title, path, dirty in rows]}


USER = ("Secret Bracket.SLDPRT", "C:\\Users\\someone\\Projects\\Secret Bracket.SLDPRT", False)
PART7, PART8 = ("Part7", "", True), ("Part8", "", True)
TRIAL_DOCUMENTS = [documents(USER), documents(USER, PART7), documents(USER, PART7, PART8)]


def observation(title, stamp, dirty=True, ok=True):
    if not ok:
        return {"ok": False, "error": {"code": "query_failed", "message": f"Document reference '{document_ref(title)}' "
                                       "is stale or unavailable on this worker. Inspect the live document again."}}
    return {"ok": True, "value": [{"Name": "Default", "IsActive": True, "Parent": None}],
            "observation": {"documentRef": document_ref(title), "configuration": "Default", "stamp": stamp,
                            "dirty": dirty, "stateToken": "token"}}


def read_value(title="Part8", teeth=40, rebuild=0, titled=1, **changes):
    """main_read.csx's value: the same read-back, of the part after the by-hand edit."""
    value = {"schema": 1, "job": "part.read", "ok": True, "solidworks": {"revision": "34.0.0"},
             "document": {"title": title, "path": "", "documentRef": "", "titled": titled},
             "read": {"equations": equations(teeth), "features": [list(r) for r in TREE],
                      "featureStates": [[n, t, 0, False] for n, t in TOP_LEVEL], "featureErrors": [],
                      "rebuildStatus": rebuild, "sketches": dict(SKETCHES), "bodies": 1,
                      "volumeMm3": 26643.13852567469, "saveFlag": True},
             "readErrors": {}, "timing": {"totalMs": 900},
             "readLog": {"format": 1, "entries": [call(1, "GetCount", phase="read equations")]}}
    value.update(changes)
    return value


def read_answer(value):
    return {"ok": True, "summary": "The snippet finished and the read passed verification.", "value": value,
            "contributable": True}


class FakeTransport:
    """What spur_trial uses of ShimTransport: status, run, and the reads (sw_query and a read-only sw_run_snippet),
    each answered from its own script, with what was sent kept; anything unscripted is a failed answer."""

    def __init__(self, statuses, runs, documents=(), observations=(), reads=()):
        self.statuses, self.runs = list(statuses), list(runs)
        self.documents, self.observations, self.read_answers = list(documents), list(observations), list(reads)
        self.sent, self.reads, self.cleanups = [], [], []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    @property
    def tools_called(self):
        return [tool for tool, _ in self.reads]

    def status(self):
        payload = self.statuses[0] if len(self.statuses) == 1 else self.statuses.pop(0)
        self.reads.append(("sw_status", None))
        return ToolResult("sw_status", payload)

    def call(self, tool, arguments=None, **_):
        self.reads.append((tool, arguments))
        arguments = arguments or {}
        if tool == "sw_query" and arguments.get("code") == trial.OPEN_DOCUMENTS and self.documents:
            return ToolResult(tool, self.documents.pop(0))
        if tool == "sw_query" and "observeDocument" in arguments and self.observations:
            return ToolResult(tool, self.observations.pop(0))
        if tool == "sw_run_snippet" and arguments.get("effects") == "read-only" and self.read_answers:
            answer = self.read_answers.pop(0)
            answer["value"].setdefault("requestKey", json.loads(arguments["params"]["job"])["requestKey"])
            return ToolResult(tool, answer)
        return ToolResult(tool, {"ok": False, "error": {"code": "unscripted"}})

    def run(self, job, route, **_):
        self.sent.append(route.arguments(job))
        outcome = self.runs.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome if isinstance(outcome, ToolResult) else ToolResult("sw_run_snippet", outcome)

    def cleanup(self, *args, **_):
        self.cleanups.append(args)


@pytest.fixture
def run_trial(tmp_path, monkeypatch):
    snippet = tmp_path / "joined.cs"
    snippet.write_bytes(CODE.encode("utf-8"))
    read_snippet = tmp_path / "read.cs"
    read_snippet.write_bytes(READ_CODE.encode("utf-8"))
    timing = tmp_path / "timing.jsonl"
    timing.write_text("\n".join(json.dumps(line) for line in (
        {"tool": "sw_run_snippet", "jobId": "j_1", "compileMs": 2400, "workerMs": 14000},
        {"tool": "sw_change", "jobId": "j_2", "compileMs": 3, "workerMs": 12000},
        {"tool": "sw_status", "jobId": None})) + "\n", encoding="utf-8")

    def go(fake, *argv, out="out", read=False):
        monkeypatch.setattr(trial, "ShimTransport", lambda *a, **k: fake)
        code = trial.main(["--snippet", str(read_snippet if read else snippet), "--shim", "C:\\fake\\SwAgent.Shim.exe",
                           "--expect-revision", "34.0.0", "--out-dir", str(tmp_path / out), "--timing-log",
                           str(timing), *argv])
        folder = tmp_path / out
        load = lambda name: json.loads((folder / name).read_text(encoding="utf-8")) if (folder / name).exists() \
            else None  # noqa: E731
        return code, load("read.json" if read else "run.json"), load("evidence.json")
    go.folder = tmp_path
    return go


def trial_fake(**changes):
    """Two runs that succeed, each making its own part, with the user's one document open beside them."""
    return FakeTransport([STATUS], [answer(csharp_value()), answer(csharp_value("Part8"), "c_2", "j_2", "Part8")],
                         documents=changes.pop("documents", TRIAL_DOCUMENTS), **changes)


# --------------------------------------------------------------------------------------------------- the request

def test_the_trial_gear_and_plan_are_the_reference_build_s():
    spec = trial.trial_spec()
    assert spec == reference.reference_spec()
    plan = trial.serialise.loads(trial.serialise.spur_trial_job(spec, "gj-x")).plan
    assert trial.compare.plan_digest(plan.ops) == trial.compare.plan_digest(reference.reference_plan(spec).ops)


def test_one_key_goes_in_the_job_and_on_the_route_and_each_run_has_its_own():
    spec = trial.trial_spec()
    key, job, route = trial.request(spec, CODE, 10)
    sent = route.arguments(job)
    assert json.loads(job)["requestKey"] == sent["requestKey"] == key == json.loads(sent["params"]["job"])["requestKey"]
    assert sent["params"]["preferences"] == ["swInputDimValOnCreate"] and sent["newDocument"] == "part"
    assert (sent["writeContract"], sent["recoveryPolicy"], sent["effects"]) == ("agent-v1", "agent-managed",
                                                                                "edits-open-document")
    other, _, again = trial.request(spec, CODE, 10)
    assert other != key and again.code == route.code


def test_a_snippet_over_the_limit_or_empty_is_refused(tmp_path):
    big = tmp_path / "big.cs"
    big.write_text("x" * (trial.MAX_CODE_CHARACTERS + 1), encoding="utf-8")
    with pytest.raises(ValueError, match="over SW-Agent"):
        trial.read_snippet(big)
    empty = tmp_path / "empty.cs"
    empty.write_text("  \n", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        trial.read_snippet(empty)


def status(**changes):
    copy = json.loads(json.dumps(STATUS))
    for dotted, value in changes.items():
        *path, last = dotted.split("__")
        node = copy
        for key in path:
            node = node[key]
        node[last] = value
    return copy


@pytest.mark.parametrize("changes, words", [
    ({"writeCapabilities__isolatedPartCreation__batch": False}, "Kit.Batch"),
    ({"versions__kit": "0.8.9"}, "Kit"),
    ({"writeCapabilities__isolatedPartCreation__preferences": []}, "swInputDimValOnCreate"),
    ({"solidWorks__revision": "34.1.1", "writeCapabilities__solidWorksRevision": "34.1.1"}, "not the 34.0.0"),
])
def test_admission_needs_the_batch_the_preference_and_the_expected_revision(changes, words):
    with pytest.raises(NotAdmitted, match=words):
        trial.admit(status(**changes), "34.0.0", False)
    assert trial.admit(STATUS, "34.0.0", False).worker_generation == "g-1"


# --------------------------------------------------------------------------------------------------- the trial

def test_without_go_nothing_that_writes_is_sent(run_trial):
    fake = FakeTransport([STATUS], [])
    code, run, evidence = run_trial(fake)
    assert code == trial.EXIT_CHECKS_ONLY and fake.sent == [] and evidence is None
    assert fake.tools_called == ["sw_status"]
    assert run["admission"]["workerGeneration"] == "g-1" and run["admission"]["batch"] is True


def test_not_admitted_sends_nothing_and_says_why(run_trial):
    fake = FakeTransport([status(writeCapabilities__isolatedPartCreation__batch=False)], [])
    code, run, _ = run_trial(fake, "--go")
    assert code == trial.EXIT_NOT_RUN and fake.sent == [] and fake.tools_called == ["sw_status"]
    assert any("Kit.Batch" in r for r in run["notAdmitted"])


def test_two_runs_leave_only_the_by_hand_edit_to_read_after(run_trial):
    fake = trial_fake()
    code, run, evidence = run_trial(fake, "--go")
    assert code == trial.EXIT_FAILED
    assert evidence["problems"] == [
        "teethEdit ('No. of Teeth' 25 -> 40, read back, rebuilt, its reads) is missing or partial"]
    assert [s["code"] for s in fake.sent] == [CODE, CODE]                      # the same source: the cache's key
    keys = [s["requestKey"] for s in fake.sent]
    assert len(set(keys)) == 2 and [json.loads(s["params"]["job"])["requestKey"] for s in fake.sent] == keys
    assert [r["requestKey"] for r in run["runs"]] == keys and fake.cleanups == []
    # Reads only: the open documents before, and after each run.
    assert [(t, (a or {}).get("code")) for t, a in fake.reads if t != "sw_status"] == \
        [("sw_query", trial.OPEN_DOCUMENTS)] * 3
    first, repeat = run["runs"]
    assert (first["compileSeconds"], repeat["compileSeconds"]) == (2.4, 0.003)
    assert first["workerGeneration"] == {"before": "g-1", "after": "g-1", "engaged": "g-1"}
    assert first["queueReceipt"]["jobs"] == [{"jobId": "j_1"}] and first["changeId"] == "c_1"
    assert first["receipt"]["verification"]["bystandersPreserved"] is True
    assert evidence["side"] == "csharp-trial"
    assert evidence["timings"]["runs"] == [
        {"run": "first", "compileSeconds": 2.4, "buildSeconds": 12.5, "bridgeSeconds": first["bridgeSeconds"]},
        {"run": "repeat", "compileSeconds": 0.003, "buildSeconds": 12.5, "bridgeSeconds": repeat["bridgeSeconds"]}]
    assert evidence["preference"] == {"inputDimValOnCreate": {"before": True, "inside": False, "after": True}}
    assert evidence["build"]["features"] == KEPT and evidence["build"]["doneCount"] == 2
    assert {k: evidence["build"][k] for k in trial.BUILD_KEYS} == {"ok": True, "rebuilt": True, "trig": "degrees",
                                                                  "failures": [], "stoppedAt": ""}
    assert evidence["document"] == {"title": "Part7", "path": "", "saved": False, "closedAfter": False}
    assert evidence["features"] == [{"name": n, "type": t} for n, t in TOP_LEVEL]
    assert evidence["sketches"] == [{"name": n, "status": 3} for n in SKETCHES]
    assert [e["member"] for e in evidence["callLog"]["phases"]["build"]] == [
        "ctx.Document", "GetTitle", "Kit.Batch", "Add2", "Kit.Batch end"]
    assert [e["member"] for e in evidence["callLog"]["phases"]["readback"]] == ["GetCount"]
    assert evidence["host"]["othersUnchanged"] is True and evidence["host"]["changes"] == []
    assert (evidence["host"]["openDocumentsBefore"], evidence["host"]["openDocumentsAfter"]) == (1, 3)
    assert evidence["host"]["swAgentBystandersPreserved"] == {"first": True, "repeat": True}
    assert [r["document"]["title"] for r in evidence["swAgentReceipts"]] == ["Part7", "Part8"]
    assert evidence["swAgentReceipts"][0]["stage"] == "verified" and evidence["swAgentReceipts"][0]["rebuildWarnings"] == 0


def test_features_are_the_top_level_walk_never_the_kept_names_or_the_tree():
    rows = trial.carried(csharp_value())
    assert rows["features"] == [{"name": n, "type": t} for n, t in TOP_LEVEL] and len(rows["features"]) == 25
    assert rows["build"]["features"] == KEPT and len(TREE) == 34
    errored = csharp_value()
    errored["read"]["featureStates"][19][2:] = [42, False]
    assert trial.carried(errored)["featureErrors"] == [{"name": "Blank", "code": 42, "warning": False}]


def test_the_user_s_documents_stay_in_run_json_and_out_of_the_evidence(run_trial):
    dirty = ("Secret Bracket.SLDPRT", USER[1], True)
    fake = trial_fake(documents=[documents(USER), documents(USER, PART7), documents(dirty, PART7, PART8)])
    code, run, evidence = run_trial(fake, "--go")
    text = (run_trial.folder / "out" / "evidence.json").read_text(encoding="utf-8")
    assert "Secret" not in text and "someone" not in text
    assert run["openDocumentsBefore"][0]["title"] == "Secret Bracket.SLDPRT"
    assert evidence["host"]["othersUnchanged"] is False
    assert evidence["host"]["changes"] == ["<user document 1>'s unsaved-changes flag went from False to True"]
    assert code == trial.EXIT_FAILED and "documents open before the build were not all left as they were: " \
        "<user document 1>'s unsaved-changes flag went from False to True" in evidence["problems"]


def test_open_documents_that_cannot_be_read_are_a_gap_not_a_count(run_trial):
    fake = trial_fake(documents=[])
    code, run, evidence = run_trial(fake, "--go")
    assert run["openDocumentsBefore"] is None and evidence["host"] is None and code == trial.EXIT_FAILED
    assert "sw_query OpenDocuments() did not succeed (unscripted: None), so the open documents are not known." \
        in evidence["problems"]


def test_a_receipt_that_does_not_vouch_for_bystanders_is_a_gap(run_trial):
    unvouched = answer(csharp_value(), verification={"noNativeSave": True})
    fake = FakeTransport([STATUS], [unvouched], documents=TRIAL_DOCUMENTS)
    code, run, evidence = run_trial(fake, "--go", "--no-repeat")
    assert code == trial.EXIT_FAILED
    assert evidence["host"]["swAgentBystandersPreserved"] == {"first": None}
    assert any(p.startswith("Run first: SW-Agent's receipt does not report verification.bystandersPreserved")
               for p in evidence["problems"])


def test_a_preference_the_csharp_could_not_read_is_named_not_assumed(run_trial):
    said = "SolidWorks did not complete GetUserPreferenceToggle: busy (0x8001010A)."
    value = csharp_value(preference={"inputDimValOnCreate": {"before": True, "inside": False, "after": said}})
    fake = FakeTransport([STATUS], [answer(value)], documents=TRIAL_DOCUMENTS)
    code, _, evidence = run_trial(fake, "--go", "--no-repeat")
    assert evidence["preference"] == {"inputDimValOnCreate": {"before": True, "inside": False}}
    assert f"The C# could not read the dimension dialog preference after Kit's scope: {said}" in evidence["problems"]
    assert "preference.inputDimValOnCreate {before, after} is missing" in evidence["problems"]


def test_a_repeat_with_incomplete_readings_cannot_qualify(run_trial):
    fake = trial_fake()
    value = fake.runs[1]["result"]
    value["read"].pop("volumeMm3")
    value["preference"]["inputDimValOnCreate"]["after"] = "busy"
    _, _, evidence = run_trial(fake, "--go")
    assert "Run repeat: volumeMm3 is missing" in evidence["problems"]
    assert any(p.startswith("Run repeat: The C# could not read the dimension dialog preference") for p in evidence["problems"])


def test_a_different_build_snippet_is_refused_before_admission(run_trial, tmp_path):
    (tmp_path / "joined.cs").write_bytes((CODE + "// different source").encode("utf-8"))
    fake = trial_fake()
    code, run, evidence = run_trial(fake, "--go")
    assert code == trial.EXIT_NOT_RUN and run is evidence is None
    assert fake.reads == [] and fake.sent == []


def test_a_value_in_another_form_is_not_translated_but_named():
    raw = {"ok": True, "read": {"equations": [["Module"]], "sketches": [["Blank Sketch", 3]]}}
    out = trial.carried(raw)
    assert out["equations"] == [["Module"]] and out["sketches"] == [["Blank Sketch", 3]] and out["callLog"] is None
    assert out["features"] is None and out["preference"] is None


def test_a_step_that_fails_mid_build_keeps_its_change_and_stops_the_runs(run_trial):
    message = "The gear build of Part7 failed at sketch Tooth Sketch: SolidWorks did not complete InsertSketch."
    failed = answer(None, ok=False, error={"code": "snippet_failed", "message": message},
                    log=["STOPPED at sketch Tooth Sketch; the part is left open as it is"])
    fake = FakeTransport([STATUS], [failed], documents=TRIAL_DOCUMENTS)
    code, run, evidence = run_trial(fake, "--go")
    assert code == trial.EXIT_FAILED and len(fake.sent) == 1 and fake.cleanups == []
    first = run["runs"][0]
    assert first["outcome"] == "failed" and first["changeId"] == "c_1" and first["artifactRefs"] == [ref("c_1")]
    assert first["errorMessage"] == message and first["log"][0].startswith("STOPPED at sketch Tooth Sketch")
    assert (first["stoppedAt"], first["stoppedAtFrom"]) == ("sketch Tooth Sketch", "errorMessage")
    assert evidence["complete"] is False and any("did not succeed" in p for p in evidence["problems"])


def test_a_value_that_stopped_is_a_failure_with_where(run_trial):
    stopped = csharp_value(ok=False, stoppedAt="sketch Tooth", failures=[["sketch Tooth", "no arc"]])
    fake = FakeTransport([STATUS], [answer(stopped)], documents=TRIAL_DOCUMENTS)
    code, run, _ = run_trial(fake, "--go")
    assert code == trial.EXIT_FAILED and len(fake.sent) == 1
    assert run["runs"][0]["stoppedAt"] == "sketch Tooth" and run["runs"][0]["failures"] == [["sketch Tooth", "no arc"]]


def test_a_lost_answer_is_not_sent_again(run_trial):
    fake = FakeTransport([STATUS], [AcknowledgementLost("no answer", request_key="gj-lost")],
                         documents=TRIAL_DOCUMENTS)
    code, run, _ = run_trial(fake, "--go")
    assert code == trial.EXIT_FAILED and len(fake.sent) == 1
    assert run["runs"][0]["outcome"] == "acknowledgement-lost"


def test_a_worker_replaced_across_the_run_leaves_the_engaged_generation_unknown(run_trial):
    fake = FakeTransport([STATUS, status(writeCapabilities__workerGeneration="g-2")], [answer(csharp_value())],
                         documents=TRIAL_DOCUMENTS)
    code, run, evidence = run_trial(fake, "--go", "--no-repeat")
    generation = run["runs"][0]["workerGeneration"]
    assert generation == {"before": "g-1", "after": "g-2", "engaged": None}
    assert code == trial.EXIT_FAILED and any("worker generation" in p for p in evidence["problems"])


def test_a_missing_timing_log_is_a_gap_not_a_number(run_trial):
    fake = FakeTransport([STATUS], [answer(csharp_value(), job="j_9", change="c_9")], documents=TRIAL_DOCUMENTS)
    code, run, evidence = run_trial(fake, "--go", "--no-repeat")
    assert run["runs"][0]["compileSeconds"] is None and code == trial.EXIT_FAILED
    assert any("timing log has no line" in p for p in evidence["problems"])


def test_results_are_never_written_over(run_trial, tmp_path):
    (tmp_path / "out").mkdir()
    with pytest.raises(SystemExit):
        run_trial(FakeTransport([STATUS], []))


# --------------------------------------------------------------------------------------------------- a saved run

def saved_2026_record(title="Part5", change="c_01M8RVP00RCT6KQS558E6FT7QH", run="repeat"):
    """A run as the first runner saved it on 2026-12-01: the C# before featureStates and the preference readings
    (read.features the recursive tree, kit entries in the log, no untracedReached), a cut answer whose file has no
    queue receipt, and the runner's own gap about timing.buildSeconds."""
    value = csharp_value(title)
    value["read"] = {k: v for k, v in value["read"].items() if k not in ("featureStates", "rebuildStatus")}
    value["timing"]["verifyMs"] = 14320
    del value["preference"]
    value["callLog"] = {k: v for k, v in value["callLog"].items() if k != "untracedReached"}
    payload = answer(dict(value, callLog={"format": 1}), change, "j_01M8RVP02CG4Z771T61AEYSFAA", title)
    payload.update(truncated=True, fullResultPath="C:\\Users\\someone\\AppData\\Local\\SwAgentData-x\\results\\x.json")
    full = {k: v for k, v in payload.items() if k not in ("truncated", "fullResultPath", "queueReceipt")}
    full["result"] = value
    key = "gj-14d5eb43552f444a9aea5dfc38c1243a"
    return {"run": run, "requestKey": key, "jobSha256": trial.sha256(trial.serialise.spur_trial_job(trial.trial_spec(), key)),
            "codeSha256": "1" * 64, "outcome": "answered", "succeeded": True,
            "gaps": ["The C# value has no timing.buildSeconds."], "bridgeSeconds": 24.1,
            "result": {"payload": payload, "full": full}, "ok": True, "changeId": change, "queueReceipt": None,
            "artifactRefs": [ref(change)], "log": None, "value": value, "valueField": "result", "stoppedAt": "",
            "failures": [], "workerGeneration": {"before": "g-1", "after": "g-1", "engaged": "g-1"}, "drift": [],
            "timingLog": [{"jobId": "j_01M8RVP02CG4Z771T61AEYSFAA", "compileMs": 0}], "compileSeconds": 1.9,
            "workerSeconds": 20.3, "buildSeconds": None}


def test_the_saved_2026_run_is_carried_by_this_version_without_new_observations():
    record = trial.refreshed(saved_2026_record())
    assert record["queueReceipt"]["jobs"] == [{"jobId": "j_01M8RVP02CG4Z771T61AEYSFAA"}]
    assert record["buildSeconds"] == 14.32 and record["gaps"] == []
    assert record["receipt"]["document"]["title"] == "Part5" and record["receipt"]["stage"] == "verified"
    rows = trial.carried(record["value"])
    assert rows["features"] is None                                   # neither the tree nor the kept names
    assert rows["featureErrors"] == [] and rows["sketches"] == [{"name": n, "status": 3} for n in SKETCHES]
    assert [e["op"] for e in rows["callLog"]["phases"]["build"]].count("kit") == 3
    assert "untracedReached" not in rows["callLog"] and rows["preference"] is None
    spec = trial.trial_spec()
    plan = trial.serialise.loads(trial.serialise.spur_trial_job(spec, "gj-x")).plan
    data = trial.evidence(spec, plan, "34.0.0", {"characters": 50877, "sha256": "2" * 64},
                          [trial.refreshed(saved_2026_record("Part4", "c_1", "first")), record])
    assert data["timings"]["buildSeconds"] == 14.32
    for line in ("The C# read gave no top-level features (read.featureStates); its read.features is Session._walk's "
                 "tree, sub-features included, and its top-level features are the names the build kept, so neither is "
                 "compare's feature list and none is given.",
                 "The C# value has no preference readings (the C# before 2026-12-01 read none).",
                 "members outside the call log were reached: None",
                 "host {openDocumentsBefore, openDocumentsAfter, changes} is missing"):
        assert line in data["problems"]
    assert "someone" not in json.dumps(trial.compare.redact(data))


# --------------------------------------------------------------------------------------------------- after the edit

def saved_trial(run_trial):
    """A trial run by this version (two runs, the user's document open beside them), as its run.json."""
    code, run, _ = run_trial(trial_fake(), "--go", out="trial")
    assert code == trial.EXIT_FAILED
    return run_trial.folder / "trial" / "run.json", run


def read_fake(observations=None, value=None, statuses=(STATUS,)):
    return FakeTransport(list(statuses), [],
                         observations=observations or [observation("Part8", 171), observation("Part8", 171)],
                         reads=[read_answer(value or read_value())])


def test_the_part_edited_by_hand_completes_the_evidence_without_another_build(run_trial):
    saved, run = saved_trial(run_trial)
    fake = read_fake()
    code, read, evidence = run_trial(fake, "--read-after-edit", str(saved), "--run", "repeat", "--attest-manual-edit",
                                     out="read", read=True)
    assert code == trial.EXIT_PASSED, evidence["problems"]
    assert evidence["complete"] is True and evidence["problems"] == []
    assert fake.sent == [] and fake.tools_called == ["sw_status", "sw_query", "sw_run_snippet", "sw_query"]
    observe, snippet = fake.reads[1][1], fake.reads[2][1]
    assert observe == {"code": 'return Configurations("doc:Part8");', "observeDocument": document_ref("Part8")}
    assert snippet["effects"] == "read-only" and snippet["targets"] == ["doc:Part8"] and snippet["code"] == READ_CODE
    assert not {"writeContract", "newDocument", "requestKey", "recoveryPolicy"} & set(snippet)
    assert json.loads(snippet["params"]["job"])["requestKey"] == run["runs"][1]["requestKey"] and read["jobMatchesRun"]
    edit = evidence["teethEdit"]
    assert (edit["from"], edit["to"], edit["valueRead"], edit["rebuilt"]) == ("25", "40", 40.0, True)
    assert edit["method"] == "by hand" and edit["operatorAttested"] is True
    assert edit["run"] == "repeat" and edit["document"] == "Part8"
    assert edit["stamp"] == {"atBuild": 139, "atRead": 171} and edit["volumeMm3"] == 26643.13852567469
    assert edit["features"] == [{"name": n, "type": t} for n, t in TOP_LEVEL]
    assert evidence["document"]["title"] == "Part7"                    # the build's reads stay the first run's
    assert read["target"]["documentRef"] == document_ref("Part8") and "stateToken" not in json.dumps(read)
    assert trial.compare.evidence_problems(evidence, trial.compare.CSHARP) == []


@pytest.mark.parametrize("observations, words", [
    ([observation("Part8", 0, ok=False)], "stale or unavailable"),                           # closed since the run
    ([dict(observation("Part8", 171), observation=dict(observation("Part9", 171)["observation"]))],
     "does not name its documentRef"),                                                    # another document
])
def test_a_part_closed_or_replaced_is_not_read_and_its_retained_state_is_shown(run_trial, observations, words):
    saved, _ = saved_trial(run_trial)
    fake = read_fake(observations=observations)
    code, read, evidence = run_trial(fake, "--read-after-edit", str(saved), "--run", "repeat", out="read", read=True)
    assert code == trial.EXIT_NOT_RUN and evidence is None and "sw_run_snippet" not in fake.tools_called
    assert any(words in r for r in read["refused"])
    repeat = [s for s in read["retainedStates"] if s["run"] == "repeat"][0]
    assert repeat["changeId"] == "c_2" and repeat["artifactRefs"] == [ref("c_2")]
    assert repeat["document"]["documentRef"] == document_ref("Part8") and repeat["document"]["stamp"] == 139


@pytest.mark.parametrize("value, after, words", [
    (read_value(requestKey="wrong-key"), None, "different request key"),
    (read_value(solidworks={"revision": "32.5.0"}), None, "different SolidWorks revision"),
    (read_value(teeth=25), None, "No. of Teeth reads 25.0, not 40"),
    (read_value(rebuild=2), None, "waits for a rebuild (NeedsRebuild2 2)"),
    (read_value(titled=2), None, "did not find one untitled part titled Part8"),
    (read_value(readErrors={"volumeMm3": "CreateMassProperty gave nothing back."}), None, "The read of volumeMm3"),
    (read_value(), observation("Part8", 172), "not the same document at the same stamp"),
])
def test_a_read_that_is_not_a_clean_40_writes_no_teeth_edit(run_trial, value, after, words):
    saved, _ = saved_trial(run_trial)
    fake = read_fake(observations=[observation("Part8", 171), after or observation("Part8", 171)], value=value)
    code, read, evidence = run_trial(fake, "--read-after-edit", str(saved), "--run", "repeat", out="read", read=True)
    assert code == trial.EXIT_FAILED and read["teethEdit"] is False and evidence["teethEdit"] is None
    assert any(words in p for p in read["problems"]) and any(words in p for p in evidence["problems"])


def test_a_part_whose_stamp_never_moved_was_not_edited(run_trial):
    saved, _ = saved_trial(run_trial)
    fake = read_fake(observations=[observation("Part8", 139), observation("Part8", 139)])
    code, read, _ = run_trial(fake, "--read-after-edit", str(saved), "--run", "repeat", out="read", read=True)
    assert code == trial.EXIT_FAILED and any("has not changed since the build" in p for p in read["problems"])


def test_the_saved_2026_run_s_part_is_named_by_its_receipt(run_trial, tmp_path):
    saved = {"spec": trial.trial_spec().to_dict(), "planSha256": trial.compare.plan_digest(
        trial.serialise.loads(trial.serialise.spur_trial_job(trial.trial_spec(), "gj-x")).plan.ops),
        "admission": {"revision": "34.0.0", "pid": 4242}, "snippet": {"characters": 50877, "sha256": "1" * 64},
        "runs": [saved_2026_record("Part4", "c_1", "first"), saved_2026_record()]}
    target, _, reasons = trial.edit_target(saved, "repeat")
    assert reasons == [] and target["title"] == "Part5" and target["documentRef"] == document_ref("Part5")
    assert target["stampAtBuild"] == 139 and target["changeId"] == "c_01M8RVP00RCT6KQS558E6FT7QH"
    path = tmp_path / "saved-run.json"
    path.write_text(json.dumps(saved), encoding="utf-8")
    fake = read_fake(observations=[observation("Part5", 160), observation("Part5", 160)], value=read_value("Part5"))
    code, read, evidence = run_trial(fake, "--read-after-edit", str(path), "--run", "repeat", "--attest-manual-edit",
                                     out="read", read=True)
    # The edit is read and written; what the first runner never observed stays missing.
    assert evidence["teethEdit"]["valueRead"] == 40.0 and code == trial.EXIT_FAILED
    assert evidence["host"] is None and evidence["preference"] is None and evidence["features"] is None


def test_a_build_snippet_is_not_taken_for_the_read(run_trial, tmp_path):
    saved, _ = saved_trial(run_trial)
    (tmp_path / "read.cs").write_text(CODE + '// ["job"] = "part.read"', encoding="utf-8")
    fake = read_fake()
    code, read, _ = run_trial(fake, "--read-after-edit", str(saved), "--run", "repeat", out="read", read=True)
    assert code == trial.EXIT_NOT_RUN and fake.reads == [] and "--variant read" in read["refused"][0]


@pytest.mark.parametrize("field", ["jobSha256", "codeSha256"])
def test_a_substituted_build_is_refused_before_a_read(run_trial, field):
    saved, record = saved_trial(run_trial)
    record["runs"][1][field] = "f" * 64
    saved.write_text(json.dumps(record), encoding="utf-8")
    fake = read_fake()
    code, read, _ = run_trial(fake, "--read-after-edit", str(saved), "--run", "repeat", out="read", read=True)
    assert code == trial.EXIT_NOT_RUN and not fake.reads and "SHA-256" in read["refused"][0]


def test_clean_40_tooth_read_alone_does_not_prove_a_manual_edit(run_trial):
    saved, _ = saved_trial(run_trial)
    code, read, evidence = run_trial(read_fake(), "--read-after-edit", str(saved), "--run", "repeat", out="read", read=True)
    assert code == trial.EXIT_FAILED and evidence["teethEdit"] is None
    assert read["operatorAttested"] is False and read["value"]["read"]["rebuildStatus"] == 0
    assert any("operator has not confirmed" in p for p in read["problems"])


@pytest.mark.parametrize("argv", [["--read-after-edit", "{saved}", "--run", "repeat", "--go"],
                                  ["--read-after-edit", "{saved}"], ["--run", "repeat"]])
def test_the_read_and_the_trial_do_not_mix(run_trial, argv):
    saved, _ = saved_trial(run_trial)
    with pytest.raises(SystemExit):
        run_trial(FakeTransport([STATUS], []), *[a.format(saved=saved) for a in argv], out="read")


# --------------------------------------------------------------------------------------------------- the C# source

@pytest.mark.parametrize("variant", join_spur.VARIANTS)
def test_every_com_member_the_csharp_logs_is_reached_only_where_it_is_logged(variant):
    """untracedReached is [] in main_build.csx because every COM member it reaches is an entry: each use of a member
    the log names is on a line that logs it (C, V, P, or Entry), and each Kit call has a kit entry before it."""
    lines = [join_spur.code_outside_strings(line) + "\t" + line for line in join_spur.checked(variant=variant).splitlines()]
    body = "\n".join(line.split("\t", 1)[1] for line in lines)
    logged = set(re.findall(r'\b[CVP]\("(\w+)"', body)) | set(re.findall(r'Entry\("invoke", "(\w+)"', body))
    for i, (code, line) in enumerate(entry.split("\t", 1) for entry in lines):
        # .NET's own, not COM's: System.Object's type name, and .Value of a KeyValuePair or a regex group (the C#
        # reads the Equation Manager's Value as get_Value, inside C("Value", ...)).
        code = code.replace(".GetType().Name", "").replace(".Value", "")
        above = "\n".join(entry.split("\t", 1)[1] for entry in lines[max(0, i - 5):i])
        for member in re.findall(r"\.(\w+)\s*[(=]?", code):
            if member in logged and not re.search(rf'\b[CVP]\("{member}"|\b[CVP]\(', line) \
                    and f'Entry("invoke", "{member}"' not in above:
                pytest.fail(f"{member} is reached outside the call log: {line.strip()}")
    kit_calls = [i for i, (code, _) in enumerate(entry.split("\t", 1) for entry in lines)
                 if "Kit." in code and "K(" not in code or ".Dispose()" in code]
    for i in kit_calls:
        before = "\n".join(entry.split("\t", 1)[1] for entry in lines[max(0, i - 3):i])
        assert 'K("' in before, lines[i]
    assert (len(kit_calls) == 3) == (variant == "build")
