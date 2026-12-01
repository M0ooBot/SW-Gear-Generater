"""The audited M1 case (probe/csharp/m1_verified_cases.py, probe/results/csharp/m1/sw2026/qualified/): the committed
report verifies against what this repository holds, its published figures are pinned, its privacy filter refuses
what the records' identity fields hold or anything shaped like them, the negative-zero reader keeps a .NET ``-0``,
each folder must hold exactly its roles, observations must bracket their read, and cleanup records are read as they
are. Offline: no SolidWorks, no SW-Agent, no private records."""

import copy
import importlib.util
import json
import os
from pathlib import Path
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = os.path.join(REPO, "probe", "csharp")
QUALIFIED = os.path.join(REPO, "probe", "results", "csharp", "m1", "sw2026", "qualified")
REPORT = os.path.join(QUALIFIED, "spur_involute.json")
PAGE = os.path.join(QUALIFIED, "spur_involute.md")


def _load(name, file):
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, os.path.join(PROBE, file))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


vc = _load("m1_verified_cases", "m1_verified_cases.py")


@pytest.fixture(scope="module")
def report():
    with open(REPORT, encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module")
def page():
    with open(PAGE, encoding="utf-8") as handle:
        return handle.read()


# -- the committed report ------------------------------------------------------------------------------------------


def test_committed_report_verifies(report, page):
    assert vc.verify_problems(report, page) == []
    assert vc.main(["verify", REPORT]) == 0


def test_published_figures(report):
    m = report["measured"]
    assert m["baseline"]["volume"] == {"python": 9717.124998915508, "csharp": 9717.124998915508, "relative": 0.0,
                                       "ulps": 0, "bitIdentical": True}
    assert m["afterEdit"]["volume"]["python"] == 26643.138525674694
    assert m["afterEdit"]["volume"]["csharp"] == 26643.13852567469
    assert m["afterEdit"]["volume"]["ulps"] == 1 and m["afterEdit"]["volume"]["bitIdentical"] is False
    for phase in ("baseline", "afterEdit"):
        assert m[phase]["equations"] == {"count": [30, 30], "textsEqualInOrder": True, "valuesBitIdentical": 30,
                                         "valuesCompared": 30, "largestUlps": 0}
        assert m[phase]["featuresEqualInOrder"] and m[phase]["featureStatesNameTypeCodeEqualInOrder"]
        # The ports' warning conventions differ (swcom reports True with code 0; C# keeps SolidWorks' flag) ...
        assert m[phase]["featureStateWarningFlags"] == {"python": {"true": 25}, "csharp": {"false": 25}}
    # ... and SolidWorks itself returned False to Python.
    assert m["featureStateWarning"]["pythonLogOuts"] == {"readback": {"false": 25}, "editread": {"false": 25}}
    # The rounded display is kept as text, apart from the exact numbers.
    assert m["display"]["edit-volume"] == "26643.138526 and 26643.138526 mm3 (1.365e-16 relative)"
    assert report["verdict"]["asBuiltAndAfterEdit"] == "equivalent"
    assert report["verdict"]["guard1Strict"] == {"isolated": "explained", "production": "explained"}
    for case in report["callLog"]["cases"].values():
        assert (case["counts"]["python"], case["counts"]["csharp"], case["counts"]["aligned"]) == (2111, 2109, 2104)
        assert case["unexplained"] == [] and case["strict"]["differencesFound"] == 0
        assert case["strict"]["integralDoublesWrittenAsIntegers"] == 117
    assert report["callLog"]["csharpLogsEqual"] is True
    assert not any(report["signedZeros"]["countsByFile"].values()) and len(report["signedZeros"]["countsByFile"]) == 20
    build = report["perOperation"]["build"]
    assert build["accountedForByRules"] is True and report["perOperation"]["planOpCount"] == 82
    assert sum(py - cs for py, cs in build["differing"].values()) == 2111 - 2109


def test_cleanup_is_not_a_teardown(report, page):
    rows = report["cleanup"]["attempts"]
    assert rows["isolated"] == [] and len(rows["production"]) == 1
    row = rows["production"][0]
    assert (row["stoppedAtStage"], row["outcome"], row["actDispatched"], row["requestedWriteCompleted"]) == \
        ("backup", "failed", False, False)
    assert row["error"]["code"] == "preflight_failed"
    assert report["verdict"]["teardown"].startswith("not shown")
    assert "before the act was dispatched" in page and "**not** a passed teardown" in page


def test_report_is_private(report):
    assert vc.private_problems(report) == []
    text = json.dumps(report)
    for role in ("<python part>", "<production part>", "<isolated part>"):
        assert role in text


# -- verify catches a changed report or page ---------------------------------------------------------------------------


def test_verify_catches_tampering(report, page):
    bad = copy.deepcopy(report)
    bad["inputs"]["sha256"]["pythonReference"] = "0" * 64
    assert any("reference" in p for p in vc.verify_problems(bad, page))
    bad = copy.deepcopy(report)
    bad["checks"][3]["ok"] = False
    assert "a check did not pass" in vc.verify_problems(bad, page)
    bad = copy.deepcopy(report)
    bad["checks"].pop()
    assert any("full set" in p for p in vc.verify_problems(bad, page))
    bad = copy.deepcopy(report)
    bad["measured"]["afterEdit"]["volume"]["ulps"] = 0
    assert any("hold together" in p for p in vc.verify_problems(bad, page))
    assert any("volumes exactly" in p for p in vc.verify_problems(report, page.replace("26643.13852567469 ", "x ")))
    assert any("guard 1 row" in p for p in vc.verify_problems(report, page.replace("| 2111 | 2109 | 2104 |", "|")))


# -- privacy -----------------------------------------------------------------------------------------------------------


# Zero-clock synthetic ULIDs preserve the sort order used by the observation check.
CHANGE_BUILD = "c_" + "0" * 25 + "1"
CHANGE_CLEANUP = "c_" + "0" * 25 + "2"
CHANGE_ISOLATED = "c_" + "0" * 25 + "3"
JOB_BEFORE = "j_" + "0" * 25 + "1"
JOB_READ = "j_" + "0" * 25 + "2"
JOB_AFTER = "j_" + "0" * 25 + "3"
STATE_TOKEN = "state:" + "0123456789abcdef"


@pytest.mark.parametrize("path", [REPORT, PAGE, __file__])
def test_public_files_contain_no_literal_private_values(path):
    text = Path(path).read_text(encoding="utf-8")
    assert [what for pattern, what in vc.PRIVATE_PATTERNS if pattern.search(text)] == []


@pytest.mark.parametrize("leak", [
    CHANGE_BUILD, JOB_BEFORE, "gj-" + "synthetic-test",
    "s-" + "0123456789ab", "document:" + "0123456789abcdef" * 2, STATE_TOKEN,
    "C:" + chr(92) + "example", "/mnt" + "/c/example", "/home" + "/example/x", "Part" + "10",
    "synthetic-p" + "123-" + "a" * 8, "00000000" + "-0000" * 3 + "-" + "0" * 12,
    "someone" + "@example.com", "S-1-5-21" + "-1-2-3-4",
])
def test_privacy_refuses_shapes(report, leak):
    bad = copy.deepcopy(report)
    bad["about"] = f"see {leak}"
    assert vc.private_problems(bad)


def test_privacy_refuses_collected_values():
    secrets = set()
    vc._collect_secrets({"title": "Bracket-Left7", "id": "same-fixture", "route": "isolated-part-creation",
                         "owner": {"sessionLabel": "lab 42 x"}, "jobs": [{"id": JOB_BEFORE}],
                         "developmentExtensions": {"x": "Z:" + chr(92).join(("", "synthetic", "pkg"))}}, secrets)
    assert {"Bracket-Left7", "lab 42 x", JOB_BEFORE, "Z:" + chr(92).join(("", "synthetic", "pkg"))} <= secrets
    assert "same-fixture" not in secrets and "isolated-part-creation" not in secrets
    assert vc.private_problems({"x": "built Bracket-Left7"}, secrets)
    assert vc.private_problems({"x": "nothing private"}, secrets) == []


# -- the readers -------------------------------------------------------------------------------------------------------


def test_negative_zero_tokens_are_kept():
    found = vc.negative_zeros(vc._json_zeros(b'{"a": [0, -0, 0.0, -0.0, 1], "b": {"c": -0}}'))
    assert found == [("$.a[1]", "-0"), ("$.a[3]", "-0.0"), ("$.b.c", "-0")]
    # The plain reader is what the strict pass sees: a .NET -0 becomes an int 0 there.
    assert json.loads("-0") == 0 and isinstance(json.loads("-0"), int)


def test_ulps_and_relative():
    assert vc.ulps(26643.138525674694, 26643.13852567469) == 1
    assert vc.ulps(1.0, 1.0) == 0 and vc.ulps(-0.0, 0.0) == 0 and vc.ulps(-1.0, 1.0) is None
    assert vc.relative(26643.138525674694, 26643.13852567469) == pytest.approx(1.3654e-16, rel=1e-3)


def test_folder_roles(tmp_path):
    for name in ("a.job.json", "a.build.receipt.json", "a.read.receipt.json", "a.read.observe-1.json",
                 "a.read.observe-2.json", "a.staged-before.json", "a.timing.json"):
        (tmp_path / name).write_text("{}")
    found, ignored = vc.roles_of(str(tmp_path), vc.PRODUCTION_ROLES, [], "production")
    assert set(found) == set(vc.PRODUCTION_ROLES) and ignored == 0
    (tmp_path / "later-diagnostic.json").write_text("{}")
    with pytest.raises(vc.Refused, match="no single role"):
        vc.roles_of(str(tmp_path), vc.PRODUCTION_ROLES, [], "production")
    assert vc.roles_of(str(tmp_path), vc.PRODUCTION_ROLES, ["later-diagnostic.json"], "production")[1] == 1
    (tmp_path / "a.timing.json").unlink()
    with pytest.raises(vc.Refused, match="lacks timing"):
        vc.roles_of(str(tmp_path), vc.PRODUCTION_ROLES, ["later-diagnostic.json"], "production")


def _obs(job, stamp=139, token="state:aa", ref="document:11"):
    return {"id": job, "operation": "runQuery", "changeId": None,
            "outcome": {"ok": True, "observation": {"documentRef": ref, "configuration": "Default", "stamp": stamp,
                                                    "dirty": True, "stateToken": token}}}


def test_observations_must_bracket_the_read():
    build = {"outcome": {"document": {"documentRef": "document:11", "stamp": 139, "dirty": True,
                                      "configuration": "Default"}}}
    a, r, b = JOB_BEFORE, JOB_READ, JOB_AFTER
    checks = []
    assert vc._observations("t", build, {"id": r}, _obs(a), _obs(b), checks)["orderedBeforeReadAfter"]
    assert checks[-1]["ok"] is True
    vc._observations("t", build, {"id": r}, _obs(b), _obs(a), checks)        # taken in the wrong order
    assert checks[-1]["ok"] is False
    vc._observations("t", build, {"id": r}, _obs(a), _obs(b, stamp=140), checks)   # the part changed
    assert checks[-1]["ok"] is False
    vc._observations("t", build, {"id": r}, _obs(a), _obs(b, token="state:bb"), checks)
    assert checks[-1]["ok"] is False


def test_cleanup_records_are_read_as_they_are(tmp_path):
    changes = tmp_path / "changes"
    changes.mkdir()
    built = {"id": CHANGE_BUILD, "tool": "sw_run_snippet", "owner": {"client": "measure"}}
    refused = {"id": CHANGE_CLEANUP, "tool": "sw_cleanup_change", "owner": {"client": "other"},
               "outcome": "failed", "stages": [{"stage": s} for s in ("queued", "preflight", "backup", "done")],
               "request": {"original": {"changeId": built["id"]}},
               "approval": {"plan": {"route": "owned-untitled-part-close", "recoveryGuarantee": "manual"}},
               "report": {"stage": "backup", "actDispatched": False, "requestedWriteCompleted": False,
                          "error": {"code": "preflight_failed", "message": "does not match"},
                          "diagnostic": {"release": "2026 SP0", "revision": "34.0.0"}}}
    for record in (built, refused):
        (changes / f"{record['id']}.json").write_text(json.dumps(record))
    builds = {"production": {"outcome": {"changeId": built["id"]}},
              "isolated": {"outcome": {"changeId": CHANGE_ISOLATED}}}
    checks = []
    out = vc._cleanup(str(tmp_path), builds, checks)
    assert checks[-1]["ok"] is True
    row = out["attempts"]["production"][0]
    assert row["actDispatched"] is False and row["requestedBySameClientAsBuild"] is False
    refused["report"]["actDispatched"] = True                 # a cleanup that did act is not what is reported
    (changes / f"{refused['id']}.json").write_text(json.dumps(refused))
    vc._cleanup(str(tmp_path), builds, checks)
    assert checks[-1]["ok"] is False


def test_extract_never_writes_over_a_file(tmp_path):
    out = tmp_path / "taken.json"
    out.write_text("{}")
    assert vc.main(["extract", "--fixture", "spur_involute", "--production", str(tmp_path), "--isolated",
                    str(tmp_path), "--python-reference", str(out), "--differences", str(out), "--out",
                    str(out)]) == 2
    assert out.read_text() == "{}"
