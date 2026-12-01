"""Offline tests of the DEV-ONLY isolated-edit probe (probe/csharp/qualification). No SolidWorks, no COM, no service:
receipts are made from the Python reference run on the fake, as tests/test_jobs_parts_qualification.py makes them, in
the shapes SW-Agent 690c698's service hands back (a receipt around its outcome; a cut outcome beside its whole).

    .venv/bin/python -m pytest probe/csharp/qualification/test_isolated_edit.py
"""

import copy
import importlib.util
import json
import os
import re
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
for path in (os.path.join(REPO, "src"), os.path.join(REPO, "tests")):
    if path not in sys.path:
        sys.path.insert(0, path)

from test_jobs_parts_qualification import EMPTY_DIFFS, QualifyFake, _python_run, _receipts, pq  # noqa: E402


def _load():
    if "m1_isolated_edit" in sys.modules:
        return sys.modules["m1_isolated_edit"]
    spec = importlib.util.spec_from_file_location("m1_isolated_edit", os.path.join(HERE, "isolated_edit.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules["m1_isolated_edit"] = module
    spec.loader.exec_module(module)
    return module


ie = _load()
assert ie.pq is pq                                       # one parts_qualification module, shared with its own tests

SESSION = "s-0123456789ab"                               # the fake bridge's grant session (test_jobs_service.GRANT)
DEV = {"id": ie.EXTENSION, "version": "0.4.0", "digest": None, "entry": ie.ENTRY, "development": True}
PROD_READ = {"id": "gear-generator", "version": "0.4.0", "digest": None, "entry": "part.read", "development": True}
PROD_BUILD = dict(PROD_READ, entry="part.build")
ISO_REF = "document:" + "1" * 32
LEFT_STAMP = 159                                         # the stamp the isolated change says it left
EDITED_TOKEN = "state:" + "e" * 64
IDS = {"isolated": "j_01ARZ3NDEKTSV4RRFFQ69G5FAV", "o1": "j_01ARZ3NDEKTSV4RRFFQ69G5FB0",
       "read": "j_01ARZ3NDEKTSV4RRFFQ69G5FB1", "o2": "j_01ARZ3NDEKTSV4RRFFQ69G5FB2"}


def _worker(result, entry):
    """What GearGenerator.Worker's Decorate adds that the existing helpers leave out."""
    result["entry"] = entry
    result["library"] = dict(result["library"], assembly="GearGenerator.Worker", jobs="GearGenerator.Jobs")
    read = result["read"]                                   # Readings.Take writes these two as well
    read.setdefault("globals", {ie.name_of(t): v for t, v in read["equations"] if ie.name_of(t)})
    read.setdefault("featureErrors", [[n, c, w] for n, _, c, w in read["featureStates"] if c != 0])
    return result


def _document(title, ref=ISO_REF, stamp=LEFT_STAMP):
    return {"documentRef": ref, "path": "", "title": title, "configuration": "Default", "dirty": True,
            "stamp": stamp, "type": 1, "visible": True}


def _observation(key, job_id, ref=ISO_REF, stamp=LEFT_STAMP, token=EDITED_TOKEN, session=SESSION):
    """A runQuery receipt with SW-Agent's observation, as the connected caller's ServiceObserver writes it."""
    return {"ok": True, "id": job_id, "state": "done", "operation": "runQuery", "requestKey": key, "client":
            "gear-generator", "sessionLabel": session, "outcome": {
                "ok": True, "summary": "Ran the query.", "value": 11,
                "observation": {"documentRef": ref, "configuration": "Default", "stamp": stamp, "dirty": True,
                                "stateToken": token}}}


def _case(name="spur_involute", key=None, title="Part3"):
    """A whole set: the Python reference evidence, the fixture, the isolated change's job and receipt, the production
    read's receipt after it, and the observations around that read, all as the live run would write them."""
    python_data, _ = _python_run(QualifyFake(), name)
    fixture = pq.load_fixture(name)
    key = key or f"gj-m1e-test-{name.replace('_', '-')}"
    job = pq.job_for(fixture, key)
    build_receipt, _, edited_receipt = _receipts(python_data, fixture, job)
    built = _worker(build_receipt["outcome"]["result"], "part.build")
    built["document"]["title"] = title
    doc = _document(title)
    isolated = {"ok": True, "id": IDS["isolated"], "state": "done", "operation": "runExtensionJob",
                "requestKey": key, "sessionLabel": SESSION,
                "outcome": {"ok": True, "summary": "Created and verified an isolated untitled part.",
                            "changeId": "c_" + IDS["isolated"][2:], "result": built, "extension": dict(DEV),
                            "jobHash": "f" * 64, "document": doc, "stage": "verified",
                            "route": "isolated-part-creation", "outcome": "success", "actDispatched": True,
                            "writeContract": "agent-v1", "recoveryPolicy": "agent-managed",
                            "verification": {"bystandersPreserved": True, "noNativeSave": True},
                            "artifacts": [{"artifactRef": "artifact:" + "a" * 32, "document": dict(doc)}]}}
    after = _worker(json.loads(edited_receipt["outcome"]["value"]), "part.read")
    after["requestKey"] = key + "-r1"
    after["document"]["title"] = title
    read = {"ok": True, "id": IDS["read"], "state": "done", "operation": "runExtensionJob",
            "requestKey": key + "-r1", "sessionLabel": SESSION,
            "outcome": {"ok": True, "summary": "Read.", "value": after, "extension": dict(PROD_READ),
                        "jobHash": "e" * 64}}
    observed = [_observation(key + "-o1", IDS["o1"]), _observation(key + "-o2", IDS["o2"])]
    return python_data, fixture, job, isolated, read, observed


PROD_FILES = {"extension.json": "a" * 64, "worker/GearGenerator.Jobs.dll": "c" * 64,
              "worker/GearGenerator.Worker.dll": "b" * 64}
ISO_FILES = {"extension.json": "d" * 64, "worker/GearGenerator.Jobs.dll": "c" * 64,
             "worker/GearGenerator.Qualification.dll": "9" * 64, "worker/GearGenerator.Worker.dll": "b" * 64}


def _measured(iso_files=None, prod_files=None):
    return {ie.EXTENSION: {"files": dict(iso_files or ISO_FILES),
                           "manifest": {"id": ie.EXTENSION, "version": "0.4.0", "entries": [ie.ENTRY]}},
            "gear-generator": {"files": dict(prod_files or PROD_FILES),
                               "manifest": {"id": "gear-generator", "version": "0.4.0",
                                            "entries": ["part.build", "part.read"]}}}


def _summary(files=None):
    return {"schema": pq.STAGE_SUMMARY_SCHEMA, "schemaVersion": 1, "extension": ie.EXTENSION, "entry": ie.ENTRY,
            "files": dict(files or ISO_FILES), "productionManifestSha256": PROD_FILES["extension.json"]}


def _staged(before=None, after=None, summary=None):
    before = before or _measured()
    return pq.staged_record(before, after if after is not None else copy.deepcopy(before),
                            _summary() if summary is None else summary, required=sorted(before))


PROD_SESSION = "s-fedcba987654"                          # the production stage's own caller and grant
PROD_IDS = ("j_01ARZ3NDEKTSV4RRFFQ69G5FA0", "j_01ARZ3NDEKTSV4RRFFQ69G5FB0", "j_01ARZ3NDEKTSV4RRFFQ69G5FB1",
            "j_01ARZ3NDEKTSV4RRFFQ69G5FB2")              # build < observation 1 < read < observation 2


def _production(python_data, fixture, key="gj-m1q-test-spur", title="Part4"):
    """Separate production receipts of another part (title Part4, documentRef 4…4, stamp 139), observed around its
    read by the same caller (runQuery receipts), all under the production stage's own grant session, as
    parts_qualification's live --stage build writes them."""
    job = pq.job_for(fixture, key)
    build_receipt, read_receipt, _ = _receipts(python_data, fixture, job)
    build_receipt["sessionLabel"] = read_receipt["sessionLabel"] = PROD_SESSION
    build_receipt["id"], read_receipt["id"] = PROD_IDS[0], PROD_IDS[2]
    build_receipt["operation"] = read_receipt["operation"] = "runExtensionJob"
    build_receipt["requestKey"], read_receipt["requestKey"] = key, key + "-r1"
    build_receipt["outcome"]["result"] = _worker(build_receipt["outcome"]["result"], "part.build")
    build_receipt["outcome"]["result"]["document"]["title"] = title
    build_receipt["outcome"]["extension"] = dict(PROD_BUILD)
    for doc in [build_receipt["outcome"]["document"]] + [a["document"] for a in build_receipt["outcome"]["artifacts"]]:
        doc["title"] = title
    value = _worker(read_receipt["outcome"]["value"], "part.read")
    value["requestKey"] = key + "-r1"
    value["document"]["title"] = title
    read_receipt["outcome"]["extension"] = dict(PROD_READ)
    seen = [_observation(f"{key}-o{n}", PROD_IDS[2 * n - 1], ref="document:" + "4" * 32, stamp=139,
                         token="state:" + "b" * 64, session=PROD_SESSION) for n in (1, 2)]
    return job, build_receipt, read_receipt, seen


def _edit_record(key, title="Part3", index=0, text='"No. of Teeth"= 40', read=None, rebuilt=True, value=40.0, **extra):
    """The in-gate entry's edit-call record, as IsolatedEditRules.EditCallsRecord makes it."""
    return dict({"requestKey": key, "title": title, "global": "No. of Teeth", "count": 30, "index": index,
                 "calls": [["put", "Equation", [index, text], None], ["get", "Equation", [index], read or text],
                           ["call", "ForceRebuild3", [False], rebuilt], ["get", "Value", [index], value]]}, **extra)


def _edit_log(*records, job="j_01ARZ3NDEKTSV4RRFFQ69G5FAW"):
    """SW-Agent worker-log text around the entry's edit-call line(s) (FileWorkerLog's LogLine format)."""
    lines = ["2026-12-01T20:23:32.137Z [70028] script.progress " + job + " isolated edit: Part3 is new"]
    lines += ["2026-12-01T20:23:58.001Z [70028] script.progress " + job + " " + pq.EDIT_CALLS_PREFIX
              + json.dumps(r, separators=(",", ":")) for r in records]
    lines += ["2026-12-01T20:24:08.121Z [70028] job.done " + job + " agent_write_act run=45112ms"]
    return "\n".join(lines) + "\n"


def _legacy_staged(before=None, summary=None):
    """A staged record in the form the 2026-12-01 run wrote (no schema): before-run hashes and a flag only."""
    before = before or _measured()
    return {"packages": {pid: dict(m, unchangedDuringRun=True) for pid, m in sorted(before.items())},
            "summary": {k: (summary or _summary()).get(k) for k in pq.SUMMARY_KEPT},
            "required": sorted(before), "problems": [], "verified": True, "limit": pq.STAGE_LIMIT}


def _evidence(fixture, job, isolated, read, observed, production=None, **kw):
    """ie.evidence with what a live run gathers, unless the test takes it out."""
    kw.setdefault("read_observations", observed)
    kw.setdefault("staged", _staged())
    if production is not None:
        p_job, p_build, p_read, p_seen = production
        kw.setdefault("production_observations", p_seen)
        return ie.evidence(fixture, job, isolated, read, p_job, p_build, p_read, **kw)
    return ie.evidence(fixture, job, isolated, read, **kw)


def _failed(data):
    return {c["id"]: c["detail"] for c in data["checks"] if c["ok"] is False}


def _status(data):
    return {c["id"]: c["ok"] for c in data["checks"]}


# -- the whole run ------------------------------------------------------------------------------------------------


def test_whole_receipts_verify_the_edit_with_no_attestation_and_keep_the_receipts_apart():
    _, fixture, job, isolated, read, observed = _case()
    data = _evidence(fixture, job, isolated, read, observed)
    assert data["verdict"] == "verified", data["problems"]
    assert data["target"] == {"global": "No. of Teeth", "from": "25", "to": "40", "method": ie.EDIT_METHOD,
                              "operatorAttested": None}
    assert data["inGate"]["receipt"]["extension"]["id"] == "gear-generator-isoedit"
    assert data["inGate"]["document"] == {"title": "Part3", "path": "", "documentRef": ISO_REF, "stamp": LEFT_STAMP,
                                          "dirty": True, "configuration": "Default"}
    assert data["independentRead"]["receipt"]["extension"]["id"] == "gear-generator"
    assert data["independentRead"]["identity"]["stamp"] == LEFT_STAMP
    assert data["independentRead"]["identity"]["order"].startswith("job ids")
    assert data["inGate"]["provenance"] != data["independentRead"]["provenance"]
    assert data["sessions"] == [SESSION]
    m0, m1 = data["inGate"]["buildRead"]["measurements"], data["independentRead"]["measurements"]
    assert ie.value_in(data["inGate"]["buildRead"]["read"], "No. of Teeth") == 25
    assert ie.value_in(data["independentRead"]["read"], "No. of Teeth") == 40
    assert m0["volumeMm3"] != m1["volumeMm3"]
    assert data["production"] is None and data["pythonReference"] is None
    assert data["tool"]["sources"]["files"]["probe/csharp/qualification/isolated_edit.py"]
    assert "commit" not in data["tool"]                  # Git HEAD is never what is said to have run
    # without the production corroboration the M1 C# evidence names what it lacks
    assert data["m1Csharp"]["complete"] is False
    assert any("not corroborated" in p for p in data["m1Csharp"]["problems"])


def test_the_in_gate_run_composes_into_the_strict_m1_comparison():
    python_data, fixture, job, isolated, read, observed = _case()
    production = _production(python_data, fixture)
    data = _evidence(fixture, job, isolated, read, observed, production, python=python_data,
                     edit_log=_edit_log(_edit_record(job["requestKey"])))
    assert data["verdict"] == "verified", data["problems"]
    status = _status(data)
    assert status["production-corroboration"] and status["python-reference"] and status["ingate-edit-calls"]
    assert data["sessionProof"]["ok"] is True and data["tool"]["stagedJudgement"]["ok"] is True
    m1 = data["_m1"]
    assert m1["complete"], m1["problems"]
    assert m1["edit"]["provenance"]["calls"]["source"] == "worker-log"
    assert "outside its verification" in m1["edit"]["provenance"]["calls"]["provenance"]
    assert m1["edit"]["method"] == "in-gate" and m1["edit"]["operatorAttested"] is None
    assert m1["edit"]["provenance"]["kind"] == "in-gate-isolated-edit" and m1["edit"]["provenance"]["verified"]
    assert m1["baseline"]["source"] == pq.BASELINE_BUILD_READ
    assert m1["baselineCorroboration"]["corroborates"] and m1["consistency"] == []
    assert m1["documentIdentity"]["baseline"]["tiedBy"] == [pq.BASELINE_BUILD_READ]
    assert m1["tool"]["staged"]["verified"] and m1["missingFacts"] == []
    report = pq.compare_evidence(pq.scrub(python_data), pq.scrub(m1), EMPTY_DIFFS)
    assert report["verdict"] == "equivalent", [c for c in report["checks"] if c["ok"] is not True]
    assert report["provenance"] == {"python": "m1-reference", "csharpEdit": "in-gate-isolated-edit",
                                    "csharpBaseline": pq.BASELINE_BUILD_READ}


def test_without_the_corroboration_the_comparison_is_incomplete_and_says_why():
    python_data, fixture, job, isolated, read, observed = _case()
    m1 = _evidence(fixture, job, isolated, read, observed)["_m1"]
    report = pq.compare_evidence(pq.scrub(python_data), pq.scrub(m1), EMPTY_DIFFS)
    assert report["verdict"] == "incomplete-evidence" and not report["ok"]
    consistency = next(c for c in report["checks"] if c["id"] == "csharp-read-consistency")
    assert consistency["ok"] is None and "corroborate" in consistency["detail"]


def test_production_receipts_are_recorded_as_submitted_never_rewritten():
    """A read sent under its own key and a plan made again on another Python a unit in the last place apart: both are
    said, and the corroboration stands on the observed identity, not on the keys."""
    python_data, fixture, job, isolated, read, observed = _case()
    p_job, p_build, p_read, p_seen = _production(python_data, fixture, key="gear-m1-0899c9754bd93f7acc4b")
    near = copy.deepcopy(p_job)
    dim = next(op for op in near["plan"]["ops"] if op["op"] == "Dimension")
    dim["at"][1] = dim["at"][1] * (1 + 2e-16) if dim["at"][1] else 1e-300
    other_key = "gear-read-46dd9ee48f7febd7ab3fc7da"
    p_read["requestKey"] = other_key
    p_read["outcome"]["value"]["requestKey"] = other_key
    data = _evidence(fixture, job, isolated, read, observed, (near, p_build, p_read, p_seen))
    production = data["production"]
    assert production["corroborates"], production["problems"]
    assert production["requestKeys"]["read"] == other_key and not production["requestKeys"]["readKeyFromBuildKey"]
    assert "its own key" in production["requestKeys"]["note"]
    detail = next(c for c in data["checks"] if c["id"] == "production-corroboration")["detail"]
    assert other_key in detail and "gear-m1-0899c9754bd93f7acc4b" in detail
    if production["plan"]["exact"] is False:
        assert production["plan"]["same"] and "within 1e-12 relative" in detail


def test_production_receipts_of_the_same_part_another_job_or_unobserved_do_not_corroborate():
    python_data, fixture, job, isolated, read, observed = _case()
    p_job, p_build, p_read, p_seen = _production(python_data, fixture)
    same_part = copy.deepcopy(p_build)
    same_part["outcome"]["document"]["documentRef"] = ISO_REF
    for a in same_part["outcome"]["artifacts"]:
        a["document"]["documentRef"] = ISO_REF
    assert "must be two parts" in _failed(_evidence(fixture, job, isolated, read, observed,
                                                    (p_job, same_part, p_read, p_seen)))["production-corroboration"]
    other_job = copy.deepcopy(p_job)
    other_job["expect"]["valueTolerance"] = 1e-3
    assert "not the fixture's job" in _failed(_evidence(fixture, job, isolated, read, observed,
                                                        (other_job, p_build, p_read, p_seen)))[
        "production-corroboration"]
    reused = _production(python_data, fixture, key=job["requestKey"])
    assert "reuses request key" in _failed(_evidence(fixture, job, isolated, read, observed, reused))[
        "production-corroboration"]
    unobserved = _evidence(fixture, job, isolated, read, observed, (p_job, p_build, p_read, None))
    assert "title only" in _failed(unobserved)["production-corroboration"]
    whole_only = _evidence(fixture, job, isolated, read, observed,
                           (p_job, p_build["outcome"], p_read, p_seen))  # the outcome, not the service's receipt
    assert "no grant's session" in _failed(whole_only)["production-corroboration"]


def test_a_cut_production_receipt_is_taken_with_its_whole():
    python_data, fixture, job, isolated, read, observed = _case()
    p_job, p_build, p_read, p_seen = _production(python_data, fixture)
    cut = copy.deepcopy(p_build)
    whole = cut["outcome"]
    cut["outcome"] = {"ok": True, "summary": "cut", "truncated": True, "fullResultPath": r"C:\nowhere\j.json",
                      "changeId": whole["changeId"], "document": whole["document"]}
    whole = dict(whole, summary="Created and verified.")
    data = _evidence(fixture, job, isolated, read, observed, (p_job, cut, p_read, p_seen),
                     production_wholes={"build": whole})
    assert data["production"]["corroborates"], data["production"]["problems"]
    data = _evidence(fixture, job, isolated, read, observed, (p_job, cut, p_read, p_seen))
    assert "whole file is not here" in _failed(data)["production-corroboration"]


def test_the_job_sent_must_be_the_fixtures_own():
    _, fixture, job, isolated, read, observed = _case()
    other = copy.deepcopy(job)
    other["plan"]["ops"][1]["expression"] = "2"
    assert "same-original-job-ingate" in _failed(_evidence(fixture, other, isolated, read, observed))


def test_receipts_from_the_wrong_extension_or_without_a_session_are_refused():
    _, fixture, job, isolated, read, observed = _case()
    prod_made = copy.deepcopy(isolated)
    prod_made["outcome"]["extension"] = dict(PROD_BUILD)
    assert "ingate-change-verified" in _failed(_evidence(fixture, job, prod_made, read, observed))
    unnamed = copy.deepcopy(isolated)
    del unnamed["outcome"]["extension"]
    assert "ingate-change-verified" in _failed(_evidence(fixture, job, unnamed, read, observed))
    dev_read = copy.deepcopy(read)
    dev_read["outcome"]["extension"] = dict(DEV)
    assert "independent-read-receipt" in _failed(_evidence(fixture, job, isolated, dev_read, observed))
    bare = copy.deepcopy(read)
    del bare["sessionLabel"]
    assert "independent-read-receipt" in _failed(_evidence(fixture, job, isolated, bare, observed))
    other_entry = copy.deepcopy(isolated)
    other_entry["outcome"]["result"]["entry"] = "qualification.isolated-edit"
    assert "ingate-build-result" in _failed(_evidence(fixture, job, other_entry, read, observed))
    unverified = copy.deepcopy(isolated)
    unverified["outcome"]["verification"]["bystandersPreserved"] = False
    assert "every other document preserved" in _failed(_evidence(fixture, job, unverified, read, observed))[
        "ingate-change-verified"]


@pytest.mark.parametrize("change, said", [
    (lambda d: d.update(documentRef="doc-ref-1"), "not a documentRef"),
    (lambda d: d.pop("documentRef"), "no documentRef"),
    (lambda d: d.pop("stamp"), "no update stamp"),
    (lambda d: d.update(title="Part8"), "the gate's record 'Part8'"),
])
def test_the_part_is_known_by_its_document_ref_and_stamp_never_by_title_alone(change, said):
    _, fixture, job, isolated, read, observed = _case()
    change(isolated["outcome"]["document"])
    failed = _failed(_evidence(fixture, job, isolated, read, observed))
    assert said in failed["ingate-same-document"], failed


def test_a_read_of_another_part_or_key_is_refused():
    _, fixture, job, isolated, read, observed = _case()
    other = copy.deepcopy(read)
    other["outcome"]["value"]["document"]["title"] = "Part9"
    assert "independent-read-receipt" in _failed(_evidence(fixture, job, isolated, other, observed))
    key = copy.deepcopy(read)
    key["outcome"]["value"]["requestKey"] = job["requestKey"] + "-r2"
    assert "independent-read-receipt" in _failed(_evidence(fixture, job, isolated, key, observed))


def test_an_unobserved_read_after_the_edit_leaves_the_evidence_incomplete_never_verified():
    _, fixture, job, isolated, read, _ = _case()
    data = _evidence(fixture, job, isolated, read, None)
    assert data["verdict"] == "incomplete-evidence" and not data["ok"]
    assert _status(data)["independent-read-identity"] is None
    assert "title only" in next(c["detail"] for c in data["checks"] if c["id"] == "independent-read-identity")
    assert any("title only" in p for p in data["m1Csharp"]["problems"])


@pytest.mark.parametrize("seen, said", [
    (lambda o: [o[0]], "one observation does not bracket the read"),
    (lambda o: [_observation("k1", IDS["o1"], ref="document:" + "9" * 32)] * 2, "not the part the build made"),
    (lambda o: [_observation("k1", IDS["o1"], stamp=160), _observation("k2", IDS["o2"], stamp=160)],
     "between the isolated change (stamp 159) and the read after it (stamp 160)"),
    (lambda o: [o[0], _observation("k2", IDS["o2"], stamp=160, token="state:" + "f" * 64)],
     "the part changed while it was read"),
    (lambda o: [o[1], o[0]], "do not bracket the read's"),
    (lambda o: [o[0], o[0]], "do not bracket the read's"),
])
def test_the_read_after_the_edit_is_tied_by_observations_of_that_part_in_the_state_the_change_left(seen, said):
    _, fixture, job, isolated, read, observed = _case()
    data = _evidence(fixture, job, isolated, read, seen(observed))
    failed = _failed(data)
    assert data["verdict"] == "not-verified" and said in failed["independent-read-identity"], failed


def test_bare_observations_tie_by_identity_but_cannot_show_the_grant_so_never_verify():
    _, fixture, job, isolated, read, observed = _case()
    bare = [o["outcome"]["observation"] for o in observed]
    data = _evidence(fixture, job, isolated, read, bare)
    assert _status(data)["independent-read-identity"] is True
    assert data["independentRead"]["identity"]["order"].startswith("not shown by job ids")
    assert data["verdict"] == "incomplete-evidence" and _status(data)["one-caller-one-grant"] is None
    assert "bare observation" in next(c["detail"] for c in data["checks"] if c["id"] == "one-caller-one-grant")
    assert not data["m1Csharp"]["complete"]


def test_every_receipt_of_the_run_names_one_session():
    _, fixture, job, isolated, read, observed = _case()
    other = copy.deepcopy(observed)
    other[1]["sessionLabel"] = "s-999999999999"
    data = _evidence(fixture, job, isolated, read, other)
    assert "2 agent sessions" in _failed(data)["one-caller-one-grant"]
    assert any("2 agent sessions" in p for p in data["m1Csharp"]["problems"])


def test_what_was_staged_is_measured_and_held_to_the_summary():
    _, fixture, job, isolated, read, observed = _case()
    data = _evidence(fixture, job, isolated, read, observed, staged=None)
    assert data["verdict"] == "incomplete-evidence" and _status(data)["staged-binaries"] is None
    changed = _measured()
    changed[ie.EXTENSION]["files"]["worker/GearGenerator.Qualification.dll"] = "8" * 64
    for staged, said in (
            (_staged(after=changed), "changed during the run"),
            (_staged(summary=_summary(dict(ISO_FILES, **{"worker/GearGenerator.Qualification.dll": "7" * 64}))),
             "not what the isolated-edit package held"),
            (_staged(before=_measured(iso_files=dict(ISO_FILES, **{"worker/GearGenerator.Worker.dll": "6" * 64}))),
             "not byte-identical"),
            (_staged(after={}), "not measured both before the first job and after the last")):
        failed = _failed(_evidence(fixture, job, isolated, read, observed, staged=staged))
        assert said in failed["staged-binaries"], failed


# -- the review's negative controls (2026-12-01): each must flip the verdict, offline, from stored facts alone ----------


def _whole_run():
    python_data, fixture, job, isolated, read, observed = _case()
    return python_data, fixture, job, isolated, read, observed, _production(python_data, fixture)


def _judged_everywhere(python_data, fixture, job, isolated, read, observed, production, **kw):
    """The probe's verdict, the M1 C# evidence's completeness and compare's verdict for one set of inputs."""
    data = _evidence(fixture, job, isolated, read, observed, production, python=python_data, **kw)
    report = pq.compare_evidence(pq.scrub(python_data), pq.scrub(data["_m1"]), EMPTY_DIFFS)
    return data, data["_m1"]["complete"], report["verdict"]


def test_the_untouched_run_is_verified_end_to_end():
    data, complete, verdict = _judged_everywhere(*_whole_run())
    assert (data["verdict"], complete, verdict) == ("verified", True, "equivalent"), data["problems"]


@pytest.mark.parametrize("control, tamper, said", [
    ("I-staged-changed", lambda s: s["packages"]["gear-generator"].__setitem__("unchangedDuringRun", False),
     "are not what its own measurements before and after give"),
    ("J-iso-dll-differs", lambda s: s["packages"][ie.EXTENSION]["files"].__setitem__(
        "worker/GearGenerator.Worker.dll", "0" * 64), "are not what its own measurements before and after give"),
    ("J2-iso-dll-differs-in-both-measurements", lambda s: [s["packages"][ie.EXTENSION][w]["files"].__setitem__(
        "worker/GearGenerator.Worker.dll", "0" * 64) for w in ("before", "after")], "not byte-identical"),
    ("I2-after-measurement-differs", lambda s: s["packages"]["gear-generator"]["after"]["files"].__setitem__(
        "worker/GearGenerator.Jobs.dll", "2" * 64), "changed during the run"),
    ("K-summary-mismatch", lambda s: s["summary"]["files"].__setitem__(
        "worker/GearGenerator.Qualification.dll", "1" * 64), "not what the isolated-edit package held"),
    ("V-verified-flag-only", lambda s: s.__setitem__("verified", False), "contradicts itself"),
])
def test_staged_tampering_is_caught_by_working_the_rules_out_again(control, tamper, said):
    """Controls I, J and K: the judge never reads the record's own verdict; it runs the rules on the stored hashes."""
    python_data, fixture, job, isolated, read, observed, production = _whole_run()
    staged = _staged()
    tamper(staged)
    data, complete, verdict = _judged_everywhere(python_data, fixture, job, isolated, read, observed, production,
                                                 staged=staged)
    assert data["verdict"] == "not-verified" and said in _failed(data)["staged-binaries"], control
    assert complete is False and verdict == "incomplete-evidence", control


def test_a_stored_verified_record_tampered_after_the_m1_evidence_was_written_is_caught_at_compare():
    python_data, fixture, job, isolated, read, observed, production = _whole_run()
    data = _evidence(fixture, job, isolated, read, observed, production, python=python_data)
    m1 = copy.deepcopy(pq.scrub(data["_m1"]))
    assert pq.evidence_problems(m1, pq.CSHARP) == []
    m1["tool"]["staged"]["packages"][ie.EXTENSION]["after"]["files"]["worker/GearGenerator.Worker.dll"] = "0" * 64
    assert any("changed during the run" in p for p in pq.evidence_problems(m1, pq.CSHARP))
    m1 = copy.deepcopy(pq.scrub(data["_m1"]))
    m1["sessionProof"]["receipts"][-1]["session"] = "s-000000000000"
    assert any("one grant's session" in p for p in pq.evidence_problems(m1, pq.CSHARP))


@pytest.mark.parametrize("stage", ["in-gate", "production"])
@pytest.mark.parametrize("tamper, expected", [
    (lambda build, read, seen: build.pop("id"), "does not show its id"),
    (lambda build, read, seen: seen[1].pop("id"), "does not show its id"),
    (lambda build, read, seen: read.__setitem__("id", "not-a-job-id"), "invalid id"),
    (lambda build, read, seen: build.__setitem__("id", seen[0]["id"]), "do not show build or change"),
    (lambda build, read, seen: build.__setitem__("id", "j_01ARZ3NDEKTSV4RRFFQ69G5FZZ"),
     "do not show build or change"),
    (lambda build, read, seen: read.__setitem__("state", "running"), "successful terminal"),
    (lambda build, read, seen: read.__setitem__("ok", False), "successful terminal"),
    (lambda build, read, seen: read["outcome"].__setitem__("ok", False), "successful terminal"),
    (lambda build, read, seen: seen[0]["outcome"].__setitem__("ok", False), "successful terminal"),
    (lambda build, read, seen: seen[1].__setitem__("operation", "runExtensionJob"), "successful terminal"),
    (lambda build, read, seen: seen[0]["outcome"]["observation"].__setitem__("stamp", True),
     "no valid observeDocument observation"),
    (lambda build, read, seen: seen.append(copy.deepcopy(seen[0])), "exactly two observations"),
])
def test_only_successful_terminal_jobs_in_bracket_order_count(stage, tamper, expected):
    python_data, fixture, job, isolated, read, observed, production = _whole_run()
    tamper(*(production[1:] if stage == "production" else (isolated, read, observed)))
    data, complete, verdict = _judged_everywhere(python_data, fixture, job, isolated, read, observed, production)
    assert data["verdict"] != "verified"
    assert complete is False and verdict == "incomplete-evidence"
    assert any(expected in p for p in data["problems"]), data["problems"]


@pytest.mark.parametrize("proof_stage", ["in-gate", "production"])
def test_compare_rechecks_all_four_stored_receipt_roles(proof_stage):
    data, _, _ = _judged_everywhere(*_whole_run())
    m1 = pq.scrub(data["_m1"])
    for alter in (
        lambda p: p["receipts"].pop(),
        lambda p: p["receipts"].append(copy.deepcopy(p["receipts"][1])),
        lambda p: p["receipts"].reverse(),
        lambda p: p["receipts"][1].pop("id"),
        lambda p: p["receipts"][0].__setitem__("id", p["receipts"][2]["id"]),
        lambda p: p["receipts"][2].__setitem__("requestKey", "gj-unrelated-read"),
        lambda p: p["receipts"][3].__setitem__("outcomeOk", False),
        lambda p: p["receipts"][3]["observation"].__setitem__("stamp", 333),
    ):
        tampered = copy.deepcopy(m1)
        proof = tampered["sessionProof"] if proof_stage == "in-gate" else \
            tampered["baselineCorroboration"]["sessions"]
        alter(proof)
        assert any("receipts and observations do not prove one grant's session" in p
                   for p in pq.evidence_problems(tampered, pq.CSHARP))


@pytest.mark.parametrize("files, package, file, digest", [
    (ISO_FILES, ie.EXTENSION, "extension.json", "manifest"),
    (ISO_FILES, ie.EXTENSION, "worker/GearGenerator.Qualification.dll", "Z" * 64),
    (PROD_FILES, "gear-generator", "extension.json", None),
    (PROD_FILES, "gear-generator", "worker/GearGenerator.Worker.dll", "0" * 63),
])
def test_staged_files_need_typed_sha256_even_when_both_measurements_match(files, package, file, digest):
    measured = _measured()
    measured[package]["files"] = dict(files, **{file: digest}) if digest is not None else \
        {f: h for f, h in files.items() if f != file}
    staged = _staged(before=measured)
    judged = pq.judge_staged(staged, pq.IN_GATE_PACKAGES)
    assert judged["ok"] is False and any(f"{file} has no valid SHA-256" in p for p in judged["problems"])


@pytest.mark.parametrize("field, value", [("version", 4), ("entries", [["part.build"]]), ("entries", ["part.build"])])
def test_staged_manifest_needs_a_version_and_the_expected_entries(field, value):
    measured = _measured()
    measured["gear-generator"]["manifest"][field] = value
    judged = pq.judge_staged(_staged(before=measured), pq.IN_GATE_PACKAGES)
    assert judged["ok"] is False and any("manifest" in p for p in judged["problems"])


def test_the_in_gate_read_can_use_its_own_request_key():
    python_data, fixture, job, isolated, read, observed, production = _whole_run()
    read["requestKey"] = read["outcome"]["value"]["requestKey"] = "gj-independent-after-edit"
    data, complete, verdict = _judged_everywhere(python_data, fixture, job, isolated, read, observed, production)
    assert (data["verdict"], complete, verdict) == ("verified", True, "equivalent")
    assert data["independentRead"]["requestKey"] == "gj-independent-after-edit"


def test_a_record_of_the_earlier_form_fails_closed_and_says_what_it_can_still_show():
    """The 2026-12-01 run's staged record kept the hashes before the run and a flag: what those hashes show is worked
    out again and said; that the packages were unchanged cannot be, so the check is not made and never passes."""
    python_data, fixture, job, isolated, read, observed, production = _whole_run()
    data, complete, verdict = _judged_everywhere(python_data, fixture, job, isolated, read, observed, production,
                                                 staged=_legacy_staged())
    check = next(c for c in data["checks"] if c["id"] == "staged-binaries")
    assert check["ok"] is None and data["verdict"] == "incomplete-evidence"
    assert "recomputed from the hashes before the run" in check["detail"]
    assert "keeps no measurement after the run" in check["detail"]
    assert data["tool"]["stagedJudgement"]["form"].startswith("an earlier record")
    assert complete is False and verdict == "incomplete-evidence"
    for tamper, said in ((lambda s: s["packages"]["gear-generator"].__setitem__("unchangedDuringRun", False),
                          "itself says the package was not shown unchanged"),
                         (lambda s: s["packages"][ie.EXTENSION]["files"].__setitem__(
                             "worker/GearGenerator.Worker.dll", "0" * 64), "not byte-identical"),
                         (lambda s: s["summary"]["files"].__setitem__("worker/GearGenerator.Qualification.dll",
                                                                      "1" * 64), "not what the isolated-edit package")):
        legacy = _legacy_staged()
        tamper(legacy)
        failed = _failed(_evidence(fixture, job, isolated, read, observed, production, staged=legacy))
        assert said in failed["staged-binaries"], failed


def test_an_in_gate_record_must_have_measured_both_packages():
    _, fixture, job, isolated, read, observed = _case()
    only_iso = {ie.EXTENSION: _measured()[ie.EXTENSION]}
    staged = pq.staged_record(only_iso, copy.deepcopy(only_iso), None, required=[ie.EXTENSION])
    assert staged["verified"] is True                        # by its own lights
    assert "gear-generator: the staged package was not measured" in _failed(
        _evidence(fixture, job, isolated, read, observed, staged=staged))["staged-binaries"]


def test_observations_stripped_of_their_session_are_not_under_the_grant():
    """Control T2: runQuery receipts that name no session did not run under the grant; the check fails."""
    python_data, fixture, job, isolated, read, observed, production = _whole_run()
    stripped = copy.deepcopy(observed)
    for o in stripped:
        del o["sessionLabel"]
    data, complete, verdict = _judged_everywhere(python_data, fixture, job, isolated, read, stripped, production)
    assert data["verdict"] == "not-verified"
    assert "names no agent session" in _failed(data)["one-caller-one-grant"]
    assert complete is False and verdict == "incomplete-evidence"
    one = copy.deepcopy(observed)
    del one[1]["sessionLabel"]
    assert "observation 2: the receipt names no agent session" in _failed(
        _evidence(fixture, job, isolated, read, one))["one-caller-one-grant"]


def test_shim_observations_are_labelled_no_same_grant_proof_and_never_approved():
    """Control S: ShimObserver's receipts name no session (the shim's MCP session is not the grant's)."""
    python_data, fixture, job, isolated, read, observed, production = _whole_run()
    shim = [{"via": pq.ShimObserver.via, "requestKey": o["requestKey"], "outcome": o["outcome"]} for o in observed]
    data, complete, verdict = _judged_everywhere(python_data, fixture, job, isolated, read, shim, production)
    check = next(c for c in data["checks"] if c["id"] == "one-caller-one-grant")
    assert check["ok"] is None and "no same-grant proof" in check["detail"] and "shim" in check["detail"]
    assert data["verdict"] == "incomplete-evidence" and complete is False and verdict == "incomplete-evidence"
    assert any("shim" in p for p in data["m1Csharp"]["problems"])


def test_production_receipts_must_name_their_own_one_session():
    python_data, fixture, job, isolated, read, observed = _case()
    p_job, p_build, p_read, p_seen = _production(python_data, fixture)
    stripped = copy.deepcopy(p_seen)
    del stripped[0]["sessionLabel"]
    assert "names no agent session" in _failed(_evidence(fixture, job, isolated, read, observed,
                                                         (p_job, p_build, p_read, stripped)))["production-corroboration"]
    other = copy.deepcopy(p_seen)
    other[1]["sessionLabel"] = "s-999999999999"
    assert "2 agent sessions" in _failed(_evidence(fixture, job, isolated, read, observed,
                                                   (p_job, p_build, p_read, other)))["production-corroboration"]


# -- the edit's own calls (PLAN-MCP §2.7): the entry's word, never a substitute for the observed read ---------------


@pytest.mark.parametrize("record, said", [
    (dict(value=25.0), "Value(0) read 25.0 after the rebuild, not 40"),
    (dict(rebuilt=False), "returned False, not true"),
    (dict(read='"No. of Teeth"= 25'), "read back"),
    (dict(text='"No. of Teeth"= 41'), "the put set Equation"),
    (dict(title="Part9"), "the edit calls name part 'Part9'"),
])
def test_edit_calls_that_say_the_edit_did_not_take_fail(record, said):
    _, fixture, job, isolated, read, observed = _case()
    data = _evidence(fixture, job, isolated, read, observed, edit_log=_edit_log(_edit_record(job["requestKey"],
                                                                                             **record)))
    assert said in _failed(data)["ingate-edit-calls"]
    assert not data["m1Csharp"]["complete"]


def test_edit_calls_must_be_one_whole_line_of_this_run():
    _, fixture, job, isolated, read, observed = _case()
    key = job["requestKey"]
    for log, said in ((_edit_log(_edit_record("gj-m1e-other")), "no edit-call line"),
                      (_edit_log(_edit_record(key), _edit_record(key)), "2 edit-call lines"),
                      (_edit_log(_edit_record(key))[:-200] + "\n", "not whole JSON")):
        assert said in _failed(_evidence(fixture, job, isolated, read, observed, edit_log=log))["ingate-edit-calls"]
    said = _evidence(fixture, job, isolated, read, observed, edit_log=_edit_log(
        {"requestKey": key, "title": "Part3", "notLogged": "the edit-call record is 612 characters, over SW-Agent's "
                                                           "500-character progress line"}))
    check = next(c for c in said["checks"] if c["id"] == "ingate-edit-calls")
    assert check["ok"] is None and "612 characters" in check["detail"] and said["verdict"] == "verified"


def test_without_edit_calls_the_run_still_rests_on_the_observed_read_and_says_what_it_lacks():
    python_data, fixture, job, isolated, read, observed, production = _whole_run()
    data = _evidence(fixture, job, isolated, read, observed, production, python=python_data)
    assert data["verdict"] == "verified" and _status(data)["ingate-edit-calls"] is None
    assert data["_m1"]["missingFacts"] == [pq.EDIT_CALLS_NOT_SHOWN]
    # and calls that look right never stand in for the observed read after the edit
    unobserved = _evidence(fixture, job, isolated, read, None, production,
                           edit_log=_edit_log(_edit_record(job["requestKey"])))
    assert unobserved["verdict"] == "incomplete-evidence" and _status(unobserved)["ingate-edit-calls"] is True


def test_a_failed_change_carries_its_edit_calls_inside_the_receipt():
    _, fixture, job, isolated, _, _ = _case()
    failed = copy.deepcopy(isolated)
    record = {"schema": ie.INGATE_SCHEMA, "schemaVersion": 1, "ok": False, "entry": ie.ENTRY, "stage": "postedit",
              "requestKey": job["requestKey"], "problems": ["the edit: ForceRebuild3(false) returned false"],
              "edit": {"calls": _edit_record(job["requestKey"], rebuilt=False)}}
    failed["outcome"] = {"ok": False, "error": {"code": "extension_failed", "message": "did not verify"},
                         "extensionResult": record, "extension": dict(DEV), "changeId": "c_01ARZ3NDEKTSV4RRFFQ69G5FAV"}
    data = _evidence(fixture, job, failed, None, None, edit_log=_edit_log(_edit_record(job["requestKey"])))
    assert data["inGate"]["editCalls"]["source"] == "receipt"            # the receipt's own, not the log's
    assert "returned False" in _failed(data)["ingate-edit-calls"]


@pytest.mark.parametrize("damage, says", [
    (lambda r: r.update(volumeMm3=None), "volume"),
    (lambda r: r.update(rebuildStatus=2), "waits for a rebuild"),
    (lambda r: r.update(bodies=2), "solid bodies"),
    (lambda r: r.update(featureErrors=[["Tooth Cut", 7, False]]), "in error"),
    (lambda r: r["sketches"].update({next(iter(r["sketches"])): 2}), "not fully defined"),
    (lambda r: r["features"].reverse(), "features"),
])
def test_a_read_after_the_edit_that_is_off_is_not_verified(damage, says):
    _, fixture, job, isolated, read, observed = _case()
    damage(read["outcome"]["value"]["read"])
    failed = _failed(_evidence(fixture, job, isolated, read, observed))
    assert "post-edit-read" in failed and says in failed["post-edit-read"]


def test_an_edit_that_did_not_happen_is_caught_by_the_value_and_the_volume():
    _, fixture, job, isolated, read, observed = _case()
    unedited = copy.deepcopy(read)
    unedited["outcome"]["value"]["read"] = copy.deepcopy(isolated["outcome"]["result"]["read"])
    failed = _failed(_evidence(fixture, job, isolated, unedited, observed))["post-edit-read"]
    assert "reads 25.0, not 40" in failed and "volume did not change" in failed


def test_a_failed_isolated_change_names_its_in_gate_stage_and_nothing_is_read():
    _, fixture, job, isolated, _, _ = _case()
    failed = copy.deepcopy(isolated)
    record = {"schema": ie.INGATE_SCHEMA, "schemaVersion": 1, "ok": False, "entry": ie.ENTRY, "stage": "postedit",
              "problems": ["after the edit: the volume did not change, so the edit did not reach the geometry"],
              "message": "The isolated edit did not verify."}
    failed["outcome"] = {"ok": False, "error": {"code": "extension_failed", "message": "The isolated edit did not "
                                                "verify."}, "extensionResult": record, "extension": dict(DEV),
                         "changeId": "c_01ARZ3NDEKTSV4RRFFQ69G5FAV"}
    data = _evidence(fixture, job, failed, None, None)
    assert data["verdict"] == "not-verified" and data["inGate"]["failure"]["stage"] == "postedit"
    assert "'postedit'" in _failed(data)["ingate-change-verified"]
    assert _status(data)["independent-read-receipt"] is None
    assert not data["m1Csharp"]["complete"]


def test_without_the_read_the_evidence_is_incomplete_not_verified():
    _, fixture, job, isolated, _, _ = _case()
    data = _evidence(fixture, job, isolated, None, None)
    assert data["verdict"] == "incomplete-evidence" and not data["ok"]


# -- the rules, as the entry holds them ------------------------------------------------------------------------------


def test_the_edit_target_and_the_refusal_follow_parts_qualification():
    assert ie.target_for(pq.load_fixture("spur_shifted")) == {"global": "No. of Teeth", "from": "14", "to": "29"}
    with pytest.raises(pq.FixtureError):
        ie.target_for(pq.load_fixture("layout_line_axis"))


def test_built_problems_find_the_trig_units_and_the_start_value():
    _, fixture, _, isolated, _, _ = _case()
    read = isolated["outcome"]["result"]["read"]
    target = ie.target_for(fixture)
    assert ie.built_problems(read, {}, fixture, target) == ([], "degrees")
    off = copy.deepcopy(read)
    off["equations"][0][1] += 1
    problems, trig = ie.built_problems(off, {}, fixture, target)
    assert trig == "" and any("neither trig unit" in p for p in problems)


# -- the C# and the stage script say the same ------------------------------------------------------------------------


def _text(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as handle:
        return handle.read()


def test_the_csharp_constants_are_the_pythons():
    rules = _text("GearGenerator.Qualification", "IsolatedEditRules.cs")
    entry = _text("GearGenerator.Qualification", "IsolatedEditEntry.cs")
    stage = _text("stage-isolated-edit.ps1")

    def const(name, text=rules):
        return re.search(rf"const \w+ {name} = (.+?);", text).group(1).strip('"')
    assert const("EntryName") == ie.ENTRY and const("ExtensionId") == ie.EXTENSION
    assert const("EditGlobal") == ie.EDIT_GLOBAL and int(const("EditStep")) == ie.EDIT_STEP
    assert float(const("ValueTolerance")) == ie.VALUE_TOLERANCE
    assert float(const("VolumeTolerance")) == ie.VOLUME_TOLERANCE
    assert int(const("FullyDefined")) == ie.FULLY_DEFINED and const("JobKind") == pq.ENTRY_BUILD
    assert const("Schema", entry) == ie.INGATE_SCHEMA
    assert f"$ExtensionId = '{ie.EXTENSION}'" in stage and f"$EntryName = '{ie.ENTRY}'" in stage
    assert "$EntryType = 'GearGenerator.Qualification.IsolatedEditEntry'" in stage
    assert f"schema            = '{pq.STAGE_SUMMARY_SCHEMA}'" in stage
    assert "new PartBuildEntry().Run(ctx);" in entry
    assert const("EditCallsPrefix") == pq.EDIT_CALLS_PREFIX and int(const("ProgressLineLimit")) == 500
    assert "Note(ctx, IsolatedEditRules.EditCallsLine(" in entry


def test_the_production_manifest_holds_no_qualification_entry():
    with open(os.path.join(REPO, "csharp", "GearGenerator.Worker", "extension.json"), encoding="utf-8") as handle:
        manifest = json.load(handle)
    assert manifest["id"] == "gear-generator"
    assert [e["name"] for e in manifest["worker"]["entries"]] == ["part.build", "part.read"]
    assert "Qualification" not in json.dumps(manifest)


def test_the_entry_reaches_no_document_but_ctx_document():
    """The probe's C# never walks, opens, activates or selects a document: only ctx.Document is touched."""
    source = _text("GearGenerator.Qualification", "IsolatedEditEntry.cs") \
        + _text("GearGenerator.Qualification", "IsolatedReadSolidWorks.cs")
    for member in ("GetFirstDocument", "GetDocuments", "ActivateDoc", "ActiveDoc", "OpenDoc", "SelectByID", "Select2",
                   "Select4", "CloseDoc", "SaveAs", "Save3", "NewDocument", "ctx.Sw"):
        assert member not in re.sub(r"//.*", "", source), member


# -- request, evidence and live ---------------------------------------------------------------------------------------


def test_request_writes_the_fixtures_job_and_both_requests(tmp_path, capsys):
    assert ie.main(["request", "--fixture", "spur_involute", "--out", str(tmp_path), "--request-key", "gj-m1e-k1"]) == 0
    job = json.loads((tmp_path / "spur_involute-gj-m1e-k1.job.json").read_text(encoding="utf-8"))
    assert job == pq.job_for(pq.load_fixture("spur_involute"), "gj-m1e-k1")
    iso = json.loads((tmp_path / "spur_involute-gj-m1e-k1.isolated-request.json").read_text(encoding="utf-8"))
    assert (iso["extension"], iso["entry"], iso["newDocument"], iso["effects"]) == (
        ie.EXTENSION, ie.ENTRY, "part", "edits-open-document")
    assert iso["params"] == {"preferences": ["swInputDimValOnCreate"]} and iso["job"] == job
    rd = json.loads((tmp_path / "spur_involute-gj-m1e-k1.read-request.json").read_text(encoding="utf-8"))
    assert rd["extension"] == "gear-generator" and rd["job"]["requestKey"] == "gj-m1e-k1-r1"
    assert ie.main(["request", "--fixture", "spur_involute", "--out", str(tmp_path), "--request-key", "gj-m1e-k1"]) == 2
    assert ie.main(["request", "--fixture", "layout_line_axis", "--out", str(tmp_path)]) == 2


def test_evidence_command_writes_both_files_scrubbed_never_over_a_file(tmp_path):
    python_data, fixture, job, isolated, read, observed = _case()
    p_job, p_build, p_read, p_seen = _production(python_data, fixture)
    paths = {}
    for name, data in (("job", job), ("iso", isolated), ("read", read), ("seen1", observed[0]),
                       ("seen2", observed[1]), ("py", python_data), ("staged", _staged()), ("pjob", p_job),
                       ("pbuild", p_build), ("pread", p_read), ("pseen", p_seen)):
        paths[name] = tmp_path / f"{name}.json"
        paths[name].write_text(json.dumps(data), encoding="utf-8")
    out = tmp_path / "out"
    args = ["evidence", "--fixture", "spur_involute", "--job", str(paths["job"]), "--isolated", str(paths["iso"]),
            "--read", str(paths["read"]), "--read-observations", str(paths["seen1"]), str(paths["seen2"]),
            "--staged", str(paths["staged"]),
            "--production-job", str(paths["pjob"]), "--production-build", str(paths["pbuild"]),
            "--production-read", str(paths["pread"]), "--production-observations", str(paths["pseen"]),
            "--python-reference", str(paths["py"]), "--out", str(out)]
    assert ie.main(args) == 0
    [own] = list(out.glob("m1-isoedit-*.json"))
    [m1] = list(out.glob("m1-csharp-ingate-*.json"))
    assert json.loads(own.read_text(encoding="utf-8"))["verdict"] == "verified"
    m1_data = json.loads(m1.read_text(encoding="utf-8"))
    assert m1_data["complete"] and m1_data["edit"]["method"] == "in-gate"
    report = tmp_path / "report.json"
    assert pq.main(["compare", str(paths["py"]), str(m1), "--differences", str(tmp_path / "d.json"),
                    "--out", str(report)]) == 1                       # no differences file yet: read error
    (tmp_path / "d.json").write_text(json.dumps(EMPTY_DIFFS), encoding="utf-8")
    assert pq.main(["compare", str(paths["py"]), str(m1), "--differences", str(tmp_path / "d.json"),
                    "--out", str(report)]) == 0
    assert ie.main(args) == 2                                # the same key and revision: never over a file


def _packages(tmp_path):
    """Two staged packages on disk and the stage script's summary of the isolated-edit one."""
    shared = {"GearGenerator.Worker.dll": b"worker-il", "GearGenerator.Jobs.dll": b"jobs-il"}
    folders = {}
    for pid, extra in (("gear-generator", {}), (ie.EXTENSION, {"GearGenerator.Qualification.dll": b"qual-il"})):
        folder = tmp_path / pid
        (folder / "worker").mkdir(parents=True)
        (folder / "extension.json").write_text(json.dumps({"id": pid, "version": "0.4.0", "worker": {
            "entries": [{"name": n} for n in ((ie.ENTRY,) if extra else ("part.build", "part.read"))]}}),
            encoding="utf-8")
        for name, data in {**shared, **extra}.items():
            (folder / "worker" / name).write_bytes(data)
        folders[pid] = folder
    summary = {"schema": pq.STAGE_SUMMARY_SCHEMA, "schemaVersion": 1, "extension": ie.EXTENSION, "entry": ie.ENTRY,
               "package": str(folders[ie.EXTENSION]), "productionPackage": str(folders["gear-generator"]),
               "productionManifestSha256": pq.package_hashes(str(folders["gear-generator"]))["files"]["extension.json"],
               "files": pq.package_hashes(str(folders[ie.EXTENSION]))["files"]}
    path = tmp_path / "stage-summary.json"
    path.write_text(json.dumps(summary), encoding="utf-8")
    return folders, path


def _grant_file(tmp_path, offset=5.0):
    """A grant file written 'after' the caller connects (its time set ``offset`` seconds from now)."""
    from test_jobs_service import GRANT
    path = tmp_path / "grant.txt"
    path.write_text(GRANT + "\n", encoding="utf-8")
    os.utime(path, (time.time() + offset, time.time() + offset))
    return path


def _bridge(isolated, read):
    from test_jobs_service import FakeBridge
    bridge = FakeBridge()
    bridge.polls_before_done = 0
    seen = []

    def outcome(record):
        data = record["input"]
        if record["operation"] == "runQuery":
            assert data == {"code": pq.OBSERVE_CODE.format(ref=ISO_REF), "observeDocument": ISO_REF,
                            "timeoutSeconds": 60}
            seen.append(record["key"])
            return _observation(record["key"], record["id"])["outcome"]
        if data["entry"] == ie.ENTRY:
            value = dict(isolated["outcome"]["result"], requestKey=record["key"])
            return dict(isolated["outcome"], result=value, changeId="c_" + record["id"][2:])
        assert data["effects"] == "read-only" and data["targets"] == ["doc:Part3"] and "newDocument" not in data
        return dict(read["outcome"], value=dict(read["outcome"]["value"], requestKey=record["key"]))
    bridge.outcome = outcome
    return bridge, seen


def _factory(bridge, operations=("runExtensionJob", "runQuery")):
    from gear_generator.jobs import service as sv
    from test_jobs_service import OWNER

    def factory():
        return sv.ServiceTransport(connector=bridge.connector, pipe_name=r"\\.\pipe\SwAgent-S-1-5-21-1-2-3-1001-t",
                                   owner_token=OWNER, sleep=lambda s: None, operations=operations)
    return factory


def test_live_is_one_caller_under_one_grant_observing_the_read_and_measuring_what_ran(tmp_path, capsys):
    from test_jobs_service import GRANT, OWNER

    python_data, fixture, _, isolated, read, _ = _case()
    p_job, p_build, p_read, p_seen = _production(python_data, fixture)
    side = {}
    for name, data in (("pjob", p_job), ("pbuild", p_build), ("pread", p_read), ("pseen", p_seen),
                       ("py", python_data)):
        side[name] = tmp_path / f"{name}.json"
        side[name].write_text(json.dumps(data), encoding="utf-8")
    bridge, seen = _bridge(isolated, read)
    _, summary = _packages(tmp_path)
    grant = _grant_file(tmp_path)
    out = tmp_path / "out"
    args = ie.parser().parse_args([
        "live", "--fixture", "spur_involute", "--out", str(out), "--grant-file", str(grant), "--grant-wait", "1",
        "--request-key", "gj-m1e-live-1", "--stage-summary", str(summary),
        "--production-job", str(side["pjob"]), "--production-build", str(side["pbuild"]),
        "--production-read", str(side["pread"]), "--production-observations", str(side["pseen"]),
        "--python-reference", str(side["py"])])
    assert ie.run_live(args, _factory(bridge)) == 0, capsys.readouterr().out
    said = capsys.readouterr().out
    assert "consumed (deleted)" in said and not grant.exists()          # the grant is never presented again
    assert bridge.hello["service"]["operations"] == ["runExtensionJob", "runQuery"]
    assert len(bridge.pipes) == 1                                        # one caller, one connection
    order = [(bridge.jobs[j]["operation"], bridge.jobs[j]["input"].get("entry")) for j in bridge.dispatched]
    assert order == [("runExtensionJob", ie.ENTRY), ("runQuery", None), ("runExtensionJob", "part.read"),
                     ("runQuery", None)]
    assert seen == ["gj-m1e-live-1-o1", "gj-m1e-live-1-o2"]
    submitted = [bridge.jobs[j]["input"] for j in bridge.dispatched]
    assert submitted[0]["job"] == pq.job_for(fixture, "gj-m1e-live-1") and submitted[0]["newDocument"] == "part"
    assert submitted[2]["job"]["requestKey"] == "gj-m1e-live-1-r1"
    [own] = list(out.glob("m1-isoedit-*.json"))
    data = json.loads(own.read_text(encoding="utf-8"))
    assert data["verdict"] == "verified", data["problems"]
    assert data["tool"]["staged"]["verified"] and data["tool"]["staged"]["summary"]["files"]
    [m1] = list(out.glob("m1-csharp-ingate-*.json"))
    m1_data = json.loads(m1.read_text(encoding="utf-8"))
    assert m1_data["complete"], m1_data["problems"]
    report = pq.compare_evidence(python_data, m1_data, EMPTY_DIFFS)
    assert report["verdict"] == "equivalent", [c for c in report["checks"] if c["ok"] is not True]
    written = "".join(p.read_text(encoding="utf-8") for p in out.iterdir())
    assert GRANT not in written and OWNER not in written and "S-1-5-21" not in written
    assert str(tmp_path) not in written                                  # package folders are never written out
    assert ie.run_live(args, _factory(bridge)) == 2 and len(bridge.dispatched) == 4     # never sent twice


def test_live_takes_no_grant_written_before_it_connected(tmp_path, capsys):
    _, _, _, isolated, read, _ = _case()
    bridge, _ = _bridge(isolated, read)
    grant = _grant_file(tmp_path, offset=-120.0)
    args = ie.parser().parse_args(["live", "--fixture", "spur_involute", "--out", str(tmp_path / "o"),
                                   "--grant-file", str(grant), "--grant-wait", "0"])
    assert ie.run_live(args, _factory(bridge)) == 2
    assert bridge.dispatched == [] and grant.exists()
    assert "written before this caller connected" in capsys.readouterr().out


def test_live_refuses_to_observe_through_a_caller_that_did_not_agree_run_query(tmp_path, capsys):
    _, _, _, isolated, read, _ = _case()
    bridge, _ = _bridge(isolated, read)
    args = ie.parser().parse_args(["live", "--fixture", "spur_involute", "--out", str(tmp_path / "o"),
                                   "--grant-file", str(_grant_file(tmp_path)), "--grant-wait", "1"])
    assert ie.run_live(args, _factory(bridge, operations=("runExtensionJob",))) == 2
    assert bridge.dispatched == [] and "did not agree runQuery" in capsys.readouterr().out


def test_live_with_an_owner_transport_of_the_callers_own_observes_through_it(tmp_path, capsys):
    """observer_factory: the shim path's shape (ShimObserver over a stand-in ShimTransport)."""
    from gear_generator.jobs.transport import ToolResult

    _, _, _, isolated, read, observed = _case()
    bridge, seen = _bridge(isolated, read)
    calls = []

    class Shim:
        def __init__(self, argv):
            calls.append(("argv", argv))

        def start(self):
            calls.append(("start",))

        def call(self, tool, arguments, timeout):
            calls.append((tool, arguments))
            return ToolResult(tool, dict(observed[0]["outcome"]))

        def close(self):
            calls.append(("close",))

    def observer_factory(transport):
        return pq.ShimObserver(pq.shim_argv(r"C:\SwAgent\SwAgent.Shim.exe", "gearproof24"), factory=Shim)
    args = ie.parser().parse_args(["live", "--fixture", "spur_involute", "--out", str(tmp_path / "o"),
                                   "--grant-file", str(_grant_file(tmp_path)), "--grant-wait", "1",
                                   "--observe-via", "shim", "--shim", "unused"])
    assert ie.run_live(args, _factory(bridge, operations=("runExtensionJob",)), observer_factory=observer_factory) == 1
    assert calls[0] == ("argv", [r"C:\SwAgent\SwAgent.Shim.exe", "--caller", "windows", "--instance", "gearproof24"])
    assert [c[0] for c in calls] == ["argv", "start", "sw_query", "sw_query", "close"]
    assert calls[2][1] == pq.observe_arguments(ISO_REF) and seen == []
    said = capsys.readouterr().out
    assert "no proof it ran under the service caller's grant" in said      # said before anything is sent
    [own] = list((tmp_path / "o").glob("m1-isoedit-*.json"))
    data = json.loads(own.read_text(encoding="utf-8"))
    status = _status(data)
    # observed through the shim: the identity holds, the order is only as given, and no package was named
    assert status["independent-read-identity"] is True and status["staged-binaries"] is None
    assert data["verdict"] == "incomplete-evidence"
    # and the one-grant check is labelled as unproven, never approved
    assert status["one-caller-one-grant"] is None
    assert "shim" in next(c["detail"] for c in data["checks"] if c["id"] == "one-caller-one-grant")
    assert [r["kind"] for r in data["sessionProof"]["receipts"]] == ["service", "shim", "service", "shim"]


def test_live_sends_no_read_when_the_isolated_change_failed(tmp_path, capsys):
    from test_jobs_service import FakeBridge

    bridge = FakeBridge()
    bridge.polls_before_done = 0
    bridge.outcome = lambda record: {"ok": False, "error": {"code": "extension_failed", "message": "stopped"},
                                     "extensionResult": {"schema": ie.INGATE_SCHEMA, "stage": "fresh",
                                                         "problems": ["ctx.Document has a path"]},
                                     "extension": dict(DEV)}
    args = ie.parser().parse_args(["live", "--fixture", "spur_involute", "--out", str(tmp_path / "o"),
                                   "--grant-file", str(_grant_file(tmp_path)), "--grant-wait", "1"])
    assert ie.run_live(args, _factory(bridge)) == 1
    assert len(bridge.dispatched) == 1 and "no read was sent" in capsys.readouterr().out


def test_the_csharp_command_composes_an_in_gate_run_from_its_files(tmp_path, capsys):
    """The offline path for receipts a coordinator already holds: the isolated change's receipt as --build, the
    observed read after it, and a separate production build and read as the baseline's corroboration."""
    python_data, fixture, job, isolated, read, observed = _case()
    p_job, p_build, p_read, p_seen = _production(python_data, fixture)
    files = {}
    for name, data in (("job", job), ("iso", isolated), ("read", read), ("seen", observed), ("staged", _staged()),
                       ("pjob", p_job), ("pbuild", p_build), ("pread", p_read), ("pseen", p_seen)):
        files[name] = tmp_path / f"{name}.json"
        files[name].write_text(json.dumps(data), encoding="utf-8")
    files["log"] = tmp_path / "worker.log"
    files["log"].write_text(_edit_log(_edit_record(job["requestKey"])), encoding="utf-8")
    base = ["csharp", "--fixture", "spur_involute", "--job", str(files["job"]), "--build", str(files["iso"]),
            "--edit-read", str(files["read"]), "--edit-observations", str(files["seen"]), "--edit-method", "in-gate",
            "--out", str(tmp_path / "out")]
    assert pq.main(base + ["--read", str(files["read"])]) == 2
    assert pq.main(base) == 1
    said = capsys.readouterr().out
    # in-gate, an unmeasured package makes the evidence incomplete: it is a problem, not a missing fact on the side
    assert "not corroborated" in said and "is not shown" in said and "not shown: which binaries" not in said
    full = base + ["--staged", str(files["staged"]), "--production-job", str(files["pjob"]),
                   "--production-build", str(files["pbuild"]), "--production-read", str(files["pread"]),
                   "--production-observations", str(files["pseen"])]
    assert pq.main(full) == 0                    # without the edit log: complete, the edit's calls a missing fact
    said = capsys.readouterr().out
    assert "not shown: the in-gate edit's own SolidWorks calls" in said
    assert pq.main(full + ["--edit-log", str(files["log"])]) == 0
    [made] = sorted((tmp_path / "out").glob("m1-csharp-ingate-*.json"), key=os.path.getmtime)[-1:]
    data = json.loads(made.read_text(encoding="utf-8"))
    assert data["complete"] and data["edit"]["provenance"]["kind"] == "in-gate-isolated-edit"
    assert data["edit"]["provenance"]["calls"]["ok"] is True and data["missingFacts"] == []


# -- the helpers the live run stands on -----------------------------------------------------------------------------


def test_take_grant_waits_for_a_fresh_file_and_consumes_it(tmp_path):
    path = tmp_path / "g.txt"
    now = time.time()
    assert pq.take_grant(str(path), 0, now) == (None, "no grant file came")
    path.write_text("old\n", encoding="utf-8")
    os.utime(path, (now - 60, now - 60))
    grant, note = pq.take_grant(str(path), 0, now)
    assert grant is None and "another caller's grant" in note and path.exists()
    os.utime(path, (now + 1, now + 1))
    assert pq.take_grant(str(path), 0, now, consume=False)[0] == "old" and path.exists()
    grant, note = pq.take_grant(str(path), 0, now)
    assert grant == "old" and "consumed" in note and not path.exists()


def test_package_hashes_and_the_stage_scripts_schema(tmp_path):
    folders, summary_path = _packages(tmp_path)
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    measured = pq.measure_packages(pq.packages_of(ie.parser().parse_args(
        ["live", "--fixture", "x", "--out", "o", "--grant-file", "g"]), summary))
    assert sorted(measured) == ["gear-generator", ie.EXTENSION]
    record = pq.staged_record(measured, pq.measure_packages({k: str(v) for k, v in folders.items()}), summary,
                              required=sorted(measured))
    assert record["verified"], record["problems"]
    assert pq.staged_record({}, {}, None, required=["gear-generator"])["verified"] is False
    (folders[ie.EXTENSION] / "worker" / "Other.dll").write_bytes(b"x")
    record = pq.staged_record(measured, pq.measure_packages({k: str(v) for k, v in folders.items()}), summary,
                              required=sorted(measured))
    assert not record["verified"] and any("changed during the run" in p for p in record["problems"])


def test_observe_arguments_take_only_a_document_ref():
    assert pq.observe_arguments(ISO_REF)["observeDocument"] == ISO_REF
    with pytest.raises(ValueError):
        pq.observe_arguments("doc:Part3")
