"""Write the M4 fixtures the C# inspection jobs are tested against (PLAN-MCP §2.7 guard 2, phase M4).

Everything here is produced by the repository's own Python, never typed by hand:

* ``inspect_static.job.json``, ``inspect_chosen.job.json``, ``inspect_turn.job.json``, ``inspect_turn_only.job.json``:
  inspection jobs as ``jobs.inspection.inspection_request(...).to_text()`` sends them, for PLAN-MCP §1.4's pair (P on
  gear1, W on gear2, the layout part) in M2's assembly. The turn test is the one ``jobs.assembly_plan.mesh_plan``
  planned for that mesh, read back from ``m2/session_a_mesh.job.json`` (which ``make_m2_fixtures.py`` wrote).
  Each job is written with the ``params`` SW-Agent's change is to be sent with (``InspectionRequest.params``), under
  ``params`` beside ``job``, so a test can hold the entry's admission to what Python sends.
* ``inspection_contract.json``: the keys ``jobs.inspection.reading_from_data`` reads strictly, its scopes and
  positions, and ``findings.INTERFERENCE_OPTIONS``, for a test that holds the C# reading and options to them.

Component identities are synthetic and use SW-Agent's wire format
(``assembly-object:<documentRef>:component:<token>``). Targeted jobs carry them for the worker's read-only
binding check. Python corroborates the same identities in the resulting receipt.

Run from the repository root:  .venv/bin/python csharp/GearGenerator.Assembly.Tests/fixtures/make_m4_fixtures.py
"""

from __future__ import annotations

import base64
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path[:0] = [os.path.join(ROOT, "src")]

from gear_generator import findings  # noqa: E402
from gear_generator.jobs import inspection as ins  # noqa: E402
from gear_generator.jobs.assembly_plan import TurnTest  # noqa: E402

OUT = os.path.join(HERE, "m4")
DOC = "document:0123456789abcdef0123456789abcdef"


def _ident(seed: str) -> str:
    return f"assembly-object:{DOC}:component:{base64.b64encode(seed.encode('ascii')).decode('ascii')}"


def _turn_from_m2() -> TurnTest:
    with open(os.path.join(HERE, "m2", "session_a_mesh.job.json"), encoding="utf-8") as f:
        t = json.load(f)["turnTest"]
    return TurnTest(t["drive"], t["driveHandle"], t["drivePlane"], t["against"], t["globalName"], t["mateName"],
                    t["startDeg"], t["stepDeg"], t["driveTurnDeg"], t["driveSenseMeasured"], tuple(t["gears"]),
                    tuple(t["handles"]), dict(t["ratio"]), dict(t["expectedDeg"]), t["toleranceRad"],
                    t["backToleranceMm"])


def requests() -> dict:
    """Each fixture's request, by name, as ``jobs.inspection`` builds it."""
    layout = ins.BoxComponent("layout", _ident("layout"), "Box_Layout-1")
    p = ins.BoxComponent("gear1", _ident("gear-P"), "P-1", "P")
    w = ins.BoxComponent("gear2", _ident("gear-W"), "W-1", "W")
    box = (layout, p, w)
    turn = _turn_from_m2()
    return {
        "inspect_static": ins.inspection_request(
            "gj-m4-static", DOC, box, interference=ins.InterferenceRequest(ins.SCOPE_ASSEMBLY, (ins.AT_STATIC,))),
        "inspect_chosen": ins.inspection_request(
            "gj-m4-chosen", DOC, box,
            interference=ins.InterferenceRequest(ins.SCOPE_COMPONENTS, (ins.AT_STATIC,), ("gear1", "gear2"))),
        "inspect_turn": ins.inspection_request(
            "gj-m4-turn", DOC, box, turn=turn,
            interference=ins.InterferenceRequest(ins.SCOPE_ASSEMBLY, ins.POSITIONS)),
        "inspect_turn_only": ins.inspection_request("gj-m4-turn-only", DOC, box, turn=turn),
    }


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    for name, request in requests().items():
        data = {"job": json.loads(request.to_text()), "params": request.params()}
        with open(os.path.join(OUT, f"{name}.job.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
            f.write("\n")
    contract = {
        "schema": ins.INSPECTION_SCHEMA,
        "readingKeys": list(ins.READING_KEYS),
        "componentKeys": list(ins.COMPONENT_KEYS),
        "selectionKeys": list(ins.SELECTION_KEYS),
        "interferenceKeys": list(ins.INTERFERENCE_KEYS),
        "itemKeys": list(ins.ITEM_KEYS),
        "turnKeys": list(ins.TURN_KEYS),
        "frameKeys": list(ins.FRAME_KEYS),
        "removedKeys": list(ins.REMOVED_KEYS),
        "scopes": list(ins.SCOPES),
        "positions": list(ins.POSITIONS),
        "jobs": {"interference": ins.JOB_INTERFERENCE, "turn": ins.JOB_TURN},
        "interferenceOptions": [[n, v] for n, v in findings.INTERFERENCE_OPTIONS],
    }
    with open(os.path.join(OUT, "inspection_contract.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(contract, f, indent=1, ensure_ascii=False)
        f.write("\n")


if __name__ == "__main__":
    main()
