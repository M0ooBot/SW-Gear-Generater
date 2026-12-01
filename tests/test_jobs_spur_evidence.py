"""Replay M0's published SolidWorks measurements without a live bridge."""

import importlib.util
import json
from pathlib import Path

import pytest


REPO = Path(__file__).resolve().parents[1]
PROBE = REPO / "probe" / "csharp"
RESULTS = REPO / "probe" / "results" / "csharp"
module = importlib.util.spec_from_file_location("m0_compare", PROBE / "compare.py")
compare = importlib.util.module_from_spec(module)
module.loader.exec_module(compare)


def read_inputs(year, revision):
    folder = RESULTS / f"sw{year}"
    paths = [folder / "python-reference.json", folder / "csharp-trial.json", PROBE / f"differences-{revision}.json"]
    return [json.loads(path.read_text(encoding="utf-8")) for path in paths]


@pytest.mark.parametrize("year, revision, expected_gate", [(2024, 32, True), (2026, 34, False)])
def test_measured_timings_and_full_build_trace(year, revision, expected_gate):
    python, csharp, differences = read_inputs(year, revision)
    report = compare.compare(python, csharp, differences)
    assert report["stopAndAsk"] is expected_gate
    assert [r["stopAndAsk"] for r in report["timings"]["judged"]] == [False, expected_gate]
    if not csharp.get("teethEdit"):
        assert report["verdict"] == "incomplete-evidence" and not report["ok"]
        assert report["checks"] == [] and report["callLog"] is None
    trace = compare.compare_call_logs(python["callLog"]["phases"]["build"], csharp["callLog"]["phases"]["build"],
                                      differences["rules"], python["document"]["title"], csharp["document"]["title"])
    assert trace["ok"] and trace["aligned"] == 2104
    assert trace["normalised"]["resultsCompared"] == 2078
    assert len(trace["explained"]) == len(trace["rules"]) == 7 and trace["unexplained"] == []
    assert all(r["ok"] and r["count"] == r["found"] == 1 for r in trace["rules"])


@pytest.mark.parametrize("change", [
    lambda d: d.update(side="python-reference"),
    lambda d: d["solidworks"].update(revision="34.0.0"),
    lambda d: d.update(spec={"kind": "different"}),
    lambda d: d["plan"].update(opCount=d["plan"]["opCount"] + 1),
    lambda d: d["timings"]["runs"].pop(),
    lambda d: d["timings"]["runs"].append(d["timings"]["runs"][0]),
    lambda d: d["timings"]["runs"][0].update(bridgeSeconds=-1),
    lambda d: d["timings"]["runs"][0].update(compileSeconds=float("nan")),
    lambda d: d["timings"]["runs"][0].update(buildSeconds=True),
])
def test_an_incomparable_timing_remains_unknown(change):
    python, csharp, differences = read_inputs(2024, 32)
    change(csharp)
    report = compare.compare(python, csharp, differences)
    assert report["timings"] is None and report["stopAndAsk"] is None
