"""PLAN-MCP M5, design-time half: what each tool answers, held to the app's own maths called directly (Linux).

Every figure a tool returns comes from a reused API (§3): a gear's kind, the pair solver, the workbook's checks, fixes
and kinematics. These tests ask the same API the same question and compare, so the server cannot drift from the app:
it adds field names and units, never a figure of its own. They also hold the box's JSON round trip, the refusals by
name, the grant kept out of everything, the workbook import and the record beside an assembly.
"""

import json
import math
import ntpath
import os
from dataclasses import replace

import pytest

from gear_generator.gears import kind_for, pair as pairs, span as spans, strength
from gear_generator.mcp import box as boxes, paths, schemas, tools
from gear_generator.spec import GearSpec, PairSpec
from gear_generator.store import StoreError, UnknownSchema
from gear_generator.workbook import checks, kinematics, model, xlsx
from gear_generator.workbook.model import Box, Gear, GearboxSpec, Mesh, Shaft

GRANT = "0123456789abcdef" * 4

REDUCER = {
    "name": "Reducer",
    "process": "printed",
    "nozzleMm": 0.4,
    "shafts": [
        {"id": "S1", "pointMm": [0, 0, 0], "axis": "Z+", "role": "input", "speedRpm": 1500, "torqueNm": 2},
        {"id": "S2", "pointMm": [60, 0, 0], "role": "output"},
    ],
    "gears": [
        {"id": "P", "shaft": "S1", "module": 1.5, "teeth": 20, "faceWidthMm": 10, "boreMm": 5, "drive": "D",
         "flatMm": 4.5},
        {"id": "W", "shaft": "S2", "module": 1.5, "teeth": 60, "faceWidthMm": 10, "boreMm": 8},
    ],
    "meshes": [{"a": "P", "b": "W"}],
}


def run(name, arguments, session=None):
    envelope = tools.call(session or tools.Session(), name, arguments)
    json.dumps(envelope, allow_nan=False)
    return envelope


def reducer(**changes):
    data = json.loads(json.dumps(REDUCER))
    data.update(changes)
    return data


# -- gear_describe ----------------------------------------------------------------------------------------------------


def test_describe_gives_the_kinds_own_figures_for_a_printed_spur_with_a_d_bore():
    out = run("gear_describe", {"module": 1.5, "teeth": 20, "faceWidthMm": 10, "boreMm": 5, "drive": "D",
                                "flatMm": 4.5})
    spec = GearSpec(module="1.5", teeth="20", face_width="10", bore="5", drive="flat", flat="4.5",
                    process="printed")
    kind = kind_for(spec)
    derived = kind.derive(spec)
    assert out["ok"] and out["stem"] == spec.stem() == "Gear_m1.5_N20_P"
    sizes = out["sizes"]
    assert sizes["pitchDiameterMm"] == round(derived.d, 6) == 30.0
    assert sizes["tipDiameterMm"] == round(derived.da, 6)
    assert sizes["rootDiameterMm"] == round(derived.df, 6)
    assert sizes["baseDiameterMm"] == round(derived.db, 6)
    assert sizes["boreAsCutMm"] == round(derived.bore_as_cut, 6) == 5.2
    assert sizes["boreFlatMm"] == 4.5
    assert out["globals"] == {k: round(v, 9) for k, v in derived.values().items()}
    plan = kind.plan(spec, derived, kind.recipe_for(spec), "", "")
    assert out["plan"]["globals"] == len(plan.globals())
    assert out["plan"]["features"][:3] == ["Gear Axis", "Blank Sketch", "Blank"]
    assert out["plan"]["manualSteps"] == [m.text for m in plan.manual_steps()]
    assert out["plan"]["planProblems"] == []
    rated = strength.rate(derived, "A")
    assert out["rating"]["toothForceN"] == round(strength.holds(rated, strength.ALLOWABLE_DEFAULT), 3)
    assert out["rating"]["provisional"] is True
    reading = spans.span(derived, "A")
    assert out["span"] == {"kind": "span", "teeth": reading.k, "spanMm": round(reading.w_mm, 6),
                           "transverseSpanMm": round(reading.w_t_mm, 6),
                           "contactDiameterMm": round(reading.contact_d, 6)}


def test_describe_reads_a_blank_as_the_forms_blank():
    out = run("gear_describe", {"module": 2, "teeth": 30, "faceWidthMm": 12})
    assert out["process"] == "printed" and out["flank"] == "involute"
    assert "boreMm" not in out["sizes"], "a bore left out is no bore, not GearSpec's 10 mm"
    machined = run("gear_describe", {"module": 2, "teeth": 30, "faceWidthMm": 12, "process": "machined",
                                     "flank": "arcs", "allowableMpa": 30})
    assert machined["stem"] == "Gear_m2_N30" and machined["flank"] == "arcs" and machined["plan"]["recipe"] == "B"
    assert "rating" not in machined and "span" not in machined


def test_describe_a_typed_allowable_is_not_provisional():
    out = run("gear_describe", {"module": 1.5, "teeth": 20, "faceWidthMm": 10, "allowableMpa": 30})
    assert out["rating"]["allowableMpa"] == 30.0 and out["rating"]["provisional"] is False


@pytest.mark.parametrize("allowable", [0, -5])
def test_describe_refuses_an_allowable_stress_that_is_not_more_than_zero(allowable):
    out = run("gear_describe", {"module": 1.5, "teeth": 20, "faceWidthMm": 10, "allowableMpa": allowable})
    assert not out["ok"] and f"arguments.allowableMpa must be more than 0 (got {allowable})." in out["problems"]
    box = reducer(allowableMpa=allowable)
    assert not run("gear_box_check", {"box": box})["ok"]


def test_describe_a_ring_says_its_rim_is_its_outside():
    out = run("gear_describe", {"side": "internal", "module": 2, "teeth": 60, "faceWidthMm": 10})
    spec = GearSpec(teeth_side="internal", module="2", teeth="60", face_width="10", bore="", process="printed")
    derived = kind_for(spec).derive(spec)
    assert out["stem"] == "Ring_m2_N60_P"
    assert out["sizes"]["outsideDiameterMm"] == round(derived.rim, 6)
    assert out["sizes"]["tipDiameterMm"] == round(derived.da, 6) < out["sizes"]["pitchDiameterMm"]
    assert "undercut" not in out["sizes"]


def test_describe_a_helical_gear_and_a_bevel_gear():
    helical = run("gear_describe", {"kind": "helical", "module": 2, "teeth": 20, "helixAngleDeg": 15,
                                    "faceWidthMm": 20, "hand": "left"})
    assert helical["ok"] and helical["sizes"]["hand"] == "left" and helical["sizes"]["helixAngleDeg"] == 15.0
    assert helical["diagnostics"][0]["level"] == "warning" and helical["diagnostics"][0]["about"] == "face_width"
    assert "1 warning:" in helical["summary"]
    bevel = run("gear_describe", {"kind": "bevel", "module": 3, "teeth": 20, "mateTeeth": 40, "faceWidthMm": 20,
                                  "boreMm": 10})
    spec = GearSpec(kind="bevel", module="3", teeth="20", mate_teeth="40", face_width="20", bore="10",
                    process="printed")
    derived = kind_for(spec).derive(spec)
    assert bevel["sizes"]["coneDistanceMm"] == round(derived.cone_distance, 6)
    assert bevel["sizes"]["pitchAngleDeg"] == round(derived.delta, 6)
    assert bevel["rating"] == {"rated": False, "why": strength.WHY_BEVEL, "short": strength.SHORT_BEVEL}
    assert "LoftCut" not in bevel["plan"]["features"] and bevel["plan"]["features"]


def test_describe_a_gear_with_an_error_is_not_ok_and_says_every_sentence():
    out = run("gear_describe", {"module": 1.5, "teeth": 5, "faceWidthMm": 10})
    assert not out["ok"] and out["error"]["code"] == "invalid_argument"
    assert out["error"]["message"] == "No. of teeth must be at least 6 (got 5)."
    assert out["diagnostics"][0] == {"level": "error", "message": out["error"]["message"], "about": "teeth"}
    assert "sizes" not in out


def test_describe_refuses_what_no_kind_makes():
    out = run("gear_describe", {"kind": "bevel", "side": "internal", "module": 3, "teeth": 20, "faceWidthMm": 10})
    assert not out["ok"] and "no gear kind bevel with internal teeth" in out["error"]["message"]
    out = run("gear_describe", {"kind": "helical", "module": 2, "teeth": 20, "faceWidthMm": 10})
    assert not out["ok"] and out["error"]["message"] == "Helix angle is empty; it needs a number."
    assert run("gear_describe", {"kind": "sleeve", "module": 2, "teeth": 20, "faceWidthMm": 10})["error"]["code"] \
        == "invalid_argument"


def test_a_tools_numbers_reach_the_form_as_typed_text():
    assert boxes.typed(20) == "20" and boxes.typed(20.0) == "20" and boxes.typed(1.5) == "1.5"
    assert boxes.typed(0.1 + 0.2) == "0.3" and boxes.typed(-0.0) == "0" and boxes.typed(1e-7) == "0.0000001"
    assert boxes.number("20") == 20 and isinstance(boxes.number("20"), int) and boxes.number("1.5") == 1.5
    spec = tools.gear_spec({"module": 1.25, "teeth": 18, "faceWidthMm": 8, "profileShift": 0.1, "drive": "flat",
                            "flatMm": 3})
    assert (spec.module, spec.teeth, spec.profile_shift, spec.drive, spec.bore) == ("1.25", "18", "0.1", "flat", "")


# -- gear_solve_pair --------------------------------------------------------------------------------------------------


def _direct(**fields):
    gear = GearSpec(kind=fields.pop("kind", "spur"), pressure_angle="20", face_width=fields.pop("face_width", ""),
                    process="printed")
    return pairs.solve_spec(PairSpec(gear_a=gear, gear_b=gear, **fields))


@pytest.mark.parametrize("arguments, direct", [
    ({"centreDistanceMm": 60, "ratio": 3},
     dict(centre_distance="60", ratio="3")),
    ({"centreDistanceMm": 48, "ratio": "3:1", "module": 1},
     dict(centre_distance="48", ratio="3:1", module="1")),
    ({"mesh": "internal", "centreDistanceMm": 30, "ratio": 4},
     dict(centre_distance="30", ratio="4", mesh="internal")),
    ({"mesh": "external", "gearKind": "helical", "centreDistanceMm": 50, "ratio": 2, "faceWidthMm": 20},
     dict(centre_distance="50", ratio="2", kind="helical", face_width="20")),
    ({"mesh": "crossed", "centreDistanceMm": 40, "ratio": 2},
     dict(centre_distance="40", ratio="2", kind="helical", shafts="crossed")),
    ({"mesh": "bevel", "coneDistanceMm": 50, "ratio": 2},
     dict(cone_distance="50", ratio="2", kind="bevel")),
])
def test_solve_pair_lists_the_solvers_rows_in_its_order(arguments, direct):
    out = run("gear_solve_pair", {**arguments, "maxRows": 50})
    rows = _direct(**direct)
    assert out["ok"] and out["total"] == len(rows) > 0
    shown = out["candidates"]
    assert len(shown) == min(50, len(rows))
    for got, row in zip(shown, rows):
        assert got["teeth"] == [row.teeth_driver, row.teeth_driven]
        assert got["moduleMm"] == round(row.module, 6)
        assert got["exact"] is row.exact
        key = "coneDistanceMm" if row.cone else "centreDistanceMm"
        assert got[key] == round(row.centre_distance, 6)
        assert got["contactRatio"] == round(row.contact_ratio, 4)


def test_solve_pair_session_a_finds_module_1_5_20_and_60_with_its_clearance():
    out = run("gear_solve_pair", {"centreDistanceMm": 60, "ratio": 3, "nozzleMm": 0.4})
    row = next(c for c in out["candidates"] if c["moduleMm"] == 1.5 and c["teeth"] == [20, 60])
    assert row["exact"] and row["standard"] and not row["undercut"]
    assert row["tipClearanceMm"] == round(pairs.tip_clearance(1.5, 20, 60, 20.0), 6)
    assert len(out["candidates"]) == 10 and out["shown"] == 10


def test_solve_pair_refuses_what_it_cannot_solve_by_name():
    assert "coneDistanceMm" in run("gear_solve_pair", {"mesh": "bevel", "ratio": 2})["error"]["message"]
    assert "leave coneDistanceMm out" in run("gear_solve_pair", {"centreDistanceMm": 60, "coneDistanceMm": 5,
                                                                 "ratio": 2})["error"]["message"]
    assert "helical" in run("gear_solve_pair", {"mesh": "crossed", "gearKind": "spur", "centreDistanceMm": 40,
                                                "ratio": 2})["error"]["message"]
    assert run("gear_solve_pair", {"centreDistanceMm": 60, "ratio": "three"})["error"]["message"] == \
        "arguments.ratio is not one of the forms it takes (got 'three')."
    assert run("gear_solve_pair", {"centreDistanceMm": 60, "ratio": "3:"})["error"]["message"] == \
        "Ratio is empty; it needs a number."
    assert "gearKind" in run("gear_solve_pair", {"mesh": "bevel", "gearKind": "spur", "coneDistanceMm": 50,
                                                 "ratio": 2})["error"]["message"]
    none = run("gear_solve_pair", {"centreDistanceMm": 60, "ratio": 3, "module": 7})
    assert none["ok"] and none["total"] == 0 and none["candidates"] == []
    assert none["summary"].startswith("No pair of whole tooth counts fits")
    assert run("gear_solve_pair", {"centreDistanceMm": 60, "ratio": 3, "maxTeeth": 10})["error"]["message"] == \
        "Max teeth (10) is below the smallest gear the solver offers (12)."


# -- the box: JSON and the model -------------------------------------------------------------------------------------


def test_a_box_round_trips_through_load_and_get():
    session = tools.Session()
    loaded = run("gear_box", {"action": "load", "box": REDUCER}, session)
    got = run("gear_box", {"action": "get"}, session)
    assert loaded["ok"] and got["ok"]
    assert got["box"] == loaded["box"] == {"schema": 1, **REDUCER}
    again = run("gear_box", {"action": "load", "box": got["box"]}, tools.Session())
    assert again["box"] == got["box"]


def test_the_box_model_is_the_workbooks_with_names_for_cells():
    spec = boxes.spec_from_box(REDUCER)
    built = GearboxSpec(
        box=Box(name="Reducer", process="printed", nozzle="0.4"),
        shafts=(Shaft("S1", x="0", y="0", z="0", axis="Z+", role="input", speed="1500", torque="2", row=1),
                Shaft("S2", x="60", y="0", z="0", role="output", row=2)),
        gears=(Gear("P", shaft="S1", module="1.5", teeth="20", face_width="10", bore="5", drive="flat", flat="4.5",
                    row=1),
               Gear("W", shaft="S2", module="1.5", teeth="60", face_width="10", bore="8", row=2)),
        meshes=(Mesh("P", "W", row=1),))
    assert spec == built and spec.locator == model.LOCATE_NAMES
    assert spec.cell("Gears", 2, "teeth") == "gear W"
    assert spec.cell("Shafts", 1, "x") == "shaft S1"
    assert spec.cell("Meshes", 1, "a") == "mesh P\u2013W"
    assert spec.cell("Gears", 9, "id") == "Gears row 9"


def test_a_gearbox_built_in_code_or_read_from_a_workbook_still_names_cells():
    plain = GearboxSpec(gears=(Gear("P", row=3),))
    assert plain.locator == model.LOCATE_CELLS and plain.cell("Gears", 3, "id") == "Gears row 3"
    columns = GearboxSpec(gears=(Gear("P", row=3),), columns={"Gears": {"id": 1}})
    assert columns.cell("Gears", 3, "id") == "Gears!A3"
    assert replace(plain, locator=model.LOCATE_NAMES) == plain, "where a diagnostic points is not what the box is"


def test_a_vector_axis_and_every_gear_field_round_trip():
    data = {"schema": 1, "process": "machined", "pressureAngleDeg": 25, "efficiencyPct": 97, "allowableMpa": 30,
            "shafts": [{"id": "A", "pointMm": [1.5, -2, 3], "axis": [0, 1, 1]}],
            "gears": [{"id": "G", "shaft": "A", "atMm": 4, "kind": "herringbone", "side": "external", "teeth": 20,
                       "module": 2, "pressureAngleDeg": 20, "faceWidthMm": 40, "boreMm": 10, "flank": "arcs",
                       "helixAngleDeg": 30, "hand": "left", "grooveMm": 8, "profileShift": 0.1, "backlashMm": 0.2,
                       "filletMm": 0.5, "rimMm": 0, "boreAllowanceMm": -0.1, "drive": "round", "partName": "G1"}],
            "meshes": []}
    assert schemas.check(schemas.BOX, data, "box") == []
    assert boxes.box_from_spec(boxes.spec_from_box(data)) == data


@pytest.mark.parametrize("change, sentence", [
    (lambda d: d["shafts"].append({"id": "s1", "pointMm": [5, 5, 0]}),
     "shaft s1: the name is also shaft S1's; names must be unique"),
    (lambda d: d["shafts"].append({"id": "frame", "pointMm": [5, 5, 0]}),
     "shaft frame: frame is the housing's name and cannot name a shaft."),
    (lambda d: d["gears"][0].update(shaft="S9"), "gear P: S9 is not a shaft in the box."),
    (lambda d: d["gears"][0].update(kind="helical"), "gear P is helical and needs helixAngleDeg."),
    (lambda d: d["gears"][0].update(kind="bevel", side="internal"), "gear P: a bevel gear's form"),
    (lambda d: d["meshes"].append({"a": "W", "b": "P"}), "mesh W\u2013P: W and P are listed twice."),
    (lambda d: d["meshes"].append({"a": "P", "b": "P"}), "mesh P\u2013P: P cannot mesh with itself."),
    (lambda d: d["meshes"].append({"a": "P", "b": "X"}), "mesh P\u2013X: X is not a gear in the box."),
    (lambda d: d["shafts"][1].update(speedRpm=10), "shaft S2 has a speed or torque but is not an input"),
    (lambda d: d["shafts"][0].pop("speedRpm"), "shaft S1 is an input and needs speedRpm."),
    (lambda d: d["shafts"][1].update(axis=[0, 0, 0]), "shaft S2: its axis [0, 0, 0] has no length"),
    (lambda d: d.update(schema=2), "This box is record version 2; this server reads version 1. It was written by"),
])
def test_a_box_that_is_not_a_gearbox_is_refused_by_name(change, sentence):
    data = reducer()
    change(data)
    session = tools.Session(box=boxes.spec_from_box(REDUCER))
    before = session.box
    out = run("gear_box", {"action": "load", "box": data}, session)
    assert not out["ok"] and any(p.startswith(sentence) for p in out["problems"]), out["problems"]
    assert session.box is before, "a refused load leaves the session's box as it was"


def test_gear_box_takes_only_its_actions_fields():
    session = tools.Session()
    assert "needs box" in run("gear_box", {"action": "load"}, session)["error"]["message"]
    assert "not box" in run("gear_box", {"action": "get", "box": REDUCER}, session)["error"]["message"]
    empty = run("gear_box", {"action": "get"}, session)
    assert empty["ok"] and empty["box"] is None and empty["grantHeld"] is False


# -- gear_box_check: the workbook's checks and fixes on a box ---------------------------------------------------------


def test_box_check_of_session_a_is_clean_and_gives_each_mesh_and_phase():
    session = tools.Session(box=boxes.spec_from_box(reducer(shafts=[
        {"id": "S1", "pointMm": [0, 0, 0], "role": "input", "speedRpm": 1500},
        {"id": "S2", "pointMm": [60, 0, 0]}])))
    out = run("gear_box_check", {}, session)
    report = checks.check(session.box)
    assert out["ok"] and out["checked"]
    assert [d["message"] for d in out["diagnostics"] if d["level"] == "error"] == []
    assert out["meshes"] == [{"a": "P", "b": "W", "kind": "parallel", "sense": 1, "neededCentreMm": 60.0,
                              "placedCentreMm": 60.0, "contactRatio": round(report.contact[("P", "W")], 4)}]
    assert out["turnDeg"] == {g: round(math.degrees(t), 6) for g, t in report.theta.items()}


def test_box_check_says_a_centre_distance_that_is_off_with_the_apps_fixes_as_box_edits():
    off = reducer()
    off["shafts"][1]["pointMm"] = [60.3, 0, 0]
    session = tools.Session(box=boxes.spec_from_box(off))
    out = run("gear_box_check", {}, session)
    errors = [d for d in out["diagnostics"] if d["level"] == "error"]
    assert out["ok"] and out["errors"] == len(errors) == 1
    assert errors[0]["about"] == "mesh P\u2013W"
    assert errors[0]["message"].startswith("mesh P\u2013W: P and W are 60.3 apart; their teeth make 60 (+0.3 mm).")
    report = checks.check(session.box)
    direct = report.fixes["mesh P\u2013W"]
    assert [f["title"] for f in out["fixes"]] == [f.title for f in direct]
    move, shift = out["fixes"]
    assert move["edits"] == [{"item": "shaft S2", "field": "pointMm[0]", "value": 60}]
    assert [e["field"] for e in shift["edits"]] == ["profileShift", "profileShift"]
    assert session.box == boxes.spec_from_box(off), "the server offers fixes and applies none"
    moved = json.loads(json.dumps(off))
    moved["shafts"][1]["pointMm"][0] = move["edits"][0]["value"]
    again = run("gear_box_check", {"box": moved})
    assert again["errors"] == 0


def test_box_check_gives_each_gears_own_checks_and_leaves_an_unbuildable_gear_out():
    bad = reducer()
    bad["gears"][0]["teeth"] = 4
    out = run("gear_box_check", {"box": bad})
    gear_errors = [d for d in out["diagnostics"] if d["about"] == "gear P" and d["level"] == "error"]
    assert gear_errors and gear_errors[0]["message"].startswith("gear P: No. of teeth must be at least 6")
    assert not any("gear P: P:" in d["message"] for d in out["diagnostics"]), "the gear is named once"
    assert "P" in out["leftOut"]


def test_box_check_and_kinematics_need_a_box():
    for name in ("gear_box_check", "gear_kinematics"):
        out = run(name, {})
        assert not out["ok"] and out["error"]["message"].startswith("The session has no box yet")


# -- gear_kinematics ------------------------------------------------------------------------------------------------


def test_kinematics_gives_the_apps_speeds_torques_and_tooth_loads():
    session = tools.Session(box=boxes.spec_from_box(REDUCER))
    out = run("gear_kinematics", {}, session)
    report = checks.check(session.box)
    motion = report.motion
    assert out["ok"] and out["settled"] and out["ratio"] == 3.0 and out["between"] == "S1 to S2"
    assert out["shafts"] == [
        {"id": "S1", "speedRpm": 1500.0, "turns": "anticlockwise", "seenFrom": "+Z", "torqueNm": 2.0},
        {"id": "S2", "speedRpm": float(motion.speeds["S2"]), "turns": "clockwise", "seenFrom": "+Z",
         "torqueNm": round(motion.torques["S2"], 6)}]
    assert out["shafts"][1]["torqueNm"] == round(2 * 3 * 0.98, 6)
    (load,) = out["toothLoads"]
    row = report.strength[0]
    assert load["toothLoadN"] == round(row.force, 3) and load["weaker"] == row.weaker
    assert out["allowableProvisional"] is True and out["errors"] == []


def test_kinematics_drives_the_named_shaft_without_changing_the_box():
    session = tools.Session(box=boxes.spec_from_box(REDUCER))
    out = run("gear_kinematics", {"input": "S1", "speedRpm": 300, "torqueNm": 1}, session)
    assert [s["speedRpm"] for s in out["shafts"]] == [300.0, -100.0]
    assert session.box == boxes.spec_from_box(REDUCER)
    out = run("gear_kinematics", {"speedRpm": 600}, session)
    assert out["shafts"][0]["speedRpm"] == 600.0 and out["shafts"][0]["torqueNm"] == 2.0


def test_kinematics_input_names_the_one_driven_shaft_so_another_input_does_not_jam_it():
    session = tools.Session(box=boxes.spec_from_box(REDUCER))       # S1 is the box's input
    out = run("gear_kinematics", {"input": "S2", "speedRpm": 100}, session)
    assert out["ok"] and "jammed" not in out and out["settled"]
    assert [s["speedRpm"] for s in out["shafts"]] == [-300.0, 100.0]
    assert out["inputInsteadOf"] == ["S1"]
    assert session.box == boxes.spec_from_box(REDUCER), "the box keeps its own input"
    same = run("gear_kinematics", {"input": "S1", "speedRpm": 300}, session)
    assert "inputInsteadOf" not in same


def test_kinematics_refuses_without_an_input_and_says_why_a_ratio_cannot_be_given():
    plain = reducer(shafts=[{"id": "S1", "pointMm": [0, 0, 0]}, {"id": "S2", "pointMm": [60, 0, 0]}])
    out = run("gear_kinematics", {"box": plain})
    assert not out["ok"] and "no input shaft" in out["error"]["message"]
    assert "needs speedRpm" in run("gear_kinematics", {"box": plain, "input": "S1"})["error"]["message"]
    assert "not a shaft" in run("gear_kinematics", {"box": plain, "input": "S7", "speedRpm": 5})["error"]["message"]
    out = run("gear_kinematics", {"box": plain, "input": "S1", "speedRpm": 100})
    assert out["ok"] and out["ratio"] is None and out["ratioWhy"]
    assert out["ratioWhy"] == checks.overall_ratio(
        replace(boxes.spec_from_box(plain), shafts=(Shaft("S1", x="0", y="0", z="0", role="input", speed="100",
                                                          row=1), Shaft("S2", x="60", y="0", z="0", row=2))),
        checks.check(replace(boxes.spec_from_box(plain), shafts=(
            Shaft("S1", x="0", y="0", z="0", role="input", speed="100", row=1),
            Shaft("S2", x="60", y="0", z="0", row=2)))))[2]


# -- the grant ------------------------------------------------------------------------------------------------------


def test_a_grant_is_held_and_never_shown_written_or_echoed(tmp_path):
    session = tools.Session(box=boxes.spec_from_box(REDUCER))
    held = run("gear_box", {"action": "grant", "grant": GRANT.upper()}, session)
    assert held["ok"] and held["grantHeld"] is True and session.grant == GRANT
    results = [held, run("gear_box", {"action": "get"}, session), run("gear_box_check", {}, session),
               run("gear_kinematics", {}, session)]
    for result in results:
        assert GRANT not in json.dumps(result).lower()
    assert results[1]["grantHeld"] is True
    assert GRANT not in repr(session).lower() and "grant=held" in repr(session)
    path = tmp_path / "Reducer.gear-box.json"
    boxes.write_sidecar(session.box, "C:\\Work\\Reducer.SLDASM", str(path))
    assert GRANT not in path.read_text(encoding="utf-8").lower()
    dropped = run("gear_box", {"action": "dropGrant"}, session)
    assert dropped["grantHeld"] is False and session.grant == ""


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_a_grant_runs_out_after_the_minutes_it_was_minted_for():
    clock = Clock()
    session = tools.Session(clock=clock)
    held = run("gear_box", {"action": "grant", "grant": GRANT}, session)
    assert held["grantHeld"] is True and held["grantExpiresInS"] == 600 and "10 minutes" in held["summary"]
    clock.now += 599
    got = run("gear_box", {"action": "get"}, session)
    assert got["grantHeld"] is True and got["grantExpiresInS"] == 1 and session.live_grant() == GRANT
    clock.now += 1
    got = run("gear_box", {"action": "get"}, session)
    assert got["grantHeld"] is False and got["grantExpired"] is True and "grantExpiresInS" not in got
    assert "run out" in got["summary"] and session.live_grant() == ""
    assert GRANT not in json.dumps(got)
    named = run("gear_describe", {"module": 1.5, "teeth": 20, "faceWidthMm": 10, "partName": GRANT}, session)
    assert GRANT[:8] not in json.dumps(named), "a grant that ran out is still scrubbed"
    longer = run("gear_box", {"action": "grant", "grant": GRANT, "minutes": 60}, session)
    assert longer["grantExpiresInS"] == 3600 and "60 minutes" in longer["summary"]
    for minutes in (0, 61):
        assert not run("gear_box", {"action": "grant", "grant": GRANT, "minutes": minutes}, session)["ok"]
    assert "takes nothing else, not minutes" in run("gear_box", {"action": "get", "minutes": 5})["error"]["message"]


def test_a_grant_that_does_not_read_is_refused_without_being_echoed():
    session = tools.Session()
    secretish = "s3cr3t-" * 10
    out = run("gear_box", {"action": "grant", "grant": secretish}, session)
    assert not out["ok"] and secretish not in json.dumps(out) and session.grant == ""
    assert "(got 70 characters)" in out["error"]["message"]
    out = run("gear_box", {"action": "grant", "grant": GRANT + "0"}, session)
    assert not out["ok"] and GRANT not in json.dumps(out)


# -- gear_box fromWorkbook -------------------------------------------------------------------------------------------


def _workbook(tmp_path, spec, name="Reducer.xlsx"):
    path = tmp_path / name
    xlsx.write_new(str(path), model.to_sheets(spec))
    return path


def _from(tmp_path, spec, windows="C:\\Work\\Reducer.xlsx"):
    path = _workbook(tmp_path, spec, ntpath.basename(windows))
    session = tools.Session(local=lambda p: str(tmp_path / ntpath.basename(p)))
    return run("gear_box", {"action": "fromWorkbook", "path": windows}, session), session, path


WORKBOOK_BOX = GearboxSpec(
    box=Box(name="Reducer", process="printed", nozzle="0.4", output_folder="C:\\Gears"),
    shafts=(Shaft("S1", x="0", y="0", role="input", speed="1500", torque="2"),
            Shaft("S2", x="60", y="0", notes="the output")),
    gears=(Gear("P", shaft="S1", teeth="20", module="1.5", face_width="10", bore="5"),
           Gear("W", shaft="S2", teeth="60", module="1.5", face_width="10", bore="8", drive="flat", flat="7")),
    meshes=(Mesh("P", "W"),))


def test_from_workbook_holds_the_gearbox_a_workbook_holds(tmp_path):
    out, session, _path = _from(tmp_path, WORKBOOK_BOX)
    assert out["ok"], out
    assert out["source"] == {"swPath": "C:\\Work\\Reducer.xlsx"}
    assert out["box"]["gears"][1]["drive"] == "D" and out["box"]["gears"][1]["flatMm"] == 7
    assert out["box"]["shafts"][0] == {"id": "S1", "pointMm": [0, 0, 0], "role": "input", "speedRpm": 1500,
                                       "torqueNm": 2}
    assert any("Output folder" in n for n in out["notes"]) and any("Notes" in n for n in out["notes"])
    assert session.box.locator == model.LOCATE_NAMES
    read, _ = model.from_book(xlsx.read(str(tmp_path / "Reducer.xlsx")))
    assert checks.check(session.box).motion.speeds == checks.check(read).motion.speeds
    assert run("gear_box", {"action": "get"}, session)["box"] == out["box"]


def test_from_workbook_reads_a_blank_process_as_a_new_gearbox_does(tmp_path):
    from gear_generator.workbook import assess
    out, session, _ = _from(tmp_path, replace(WORKBOOK_BOX, box=replace(WORKBOOK_BOX.box, process="")))
    assert out["ok"] and out["box"]["process"] == "printed" == boxes.BLANK_PROCESS == assess.blank_process(None)
    assert any(n.startswith("Process is blank") for n in out["notes"])


@pytest.mark.parametrize("change, sentence", [
    (lambda s: replace(s, gears=s.gears + (Gear("D1", shaft="S1", kind="dog", teeth="20", module="1.5",
                                                     face_width="5"),)), "D1 is a dog: sleeves, dogs and hubs wait"),
    (lambda s: replace(s, gears=(replace(s.gears[0], slides="H=-5, N=0"),) + s.gears[1:]), "P slides"),
    (lambda s: replace(s, shafts=s.shafts + (Shaft("C", x="0", y="0", mounted_on="S1"),)), "C rides another shaft"),
    (lambda s: replace(s, box=replace(s.box, name="")), "Name is needed: it names the assembly"),
])
def test_from_workbook_refuses_what_the_box_cannot_hold_by_name(tmp_path, change, sentence):
    out, session, _ = _from(tmp_path, change(WORKBOOK_BOX))
    assert not out["ok"] and any(sentence in p for p in out["problems"]), out["problems"]
    assert session.box is None, "a refused workbook holds no box"


@pytest.mark.parametrize("path, sentence", [
    ("/mnt/c/Work/R.xlsx", "path must be a Windows path: the server runs on Windows and opens no WSL path (give "
                           "C:\\Work\\R.xlsx)."),
    ("Work\\R.xlsx", "path must be a Windows path on a drive, C:\\… (got 'Work\\\\R.xlsx')."),
    ("\\\\server\\share\\R.xlsx", "path must be a Windows path on a drive"),
    ("C:\\Work\\..\\R.xlsx", "path may not step up a folder with '..'; give the full path."),
    ("C:\\Work\\R.xls", "path must name a .xlsx file (got 'R.xls')."),
])
def test_from_workbook_takes_a_windows_path_only(path, sentence):
    out = run("gear_box", {"action": "fromWorkbook", "path": path})
    assert not out["ok"] and out["error"]["message"].startswith(sentence)


def test_from_workbook_says_a_file_that_is_not_there(tmp_path):
    session = tools.Session(local=lambda p: str(tmp_path / "absent.xlsx"))
    out = run("gear_box", {"action": "fromWorkbook", "path": "C:\\Work\\absent.xlsx"}, session)
    assert not out["ok"] and out["error"]["message"].startswith("The workbook could not be read:")
    assert str(tmp_path) not in json.dumps(out), "said of the path given, not where this process opened it"
    assert "C:\\Work\\absent.xlsx" in out["error"]["message"]

    def denied(_path):
        raise PermissionError(13, "Permission denied", str(tmp_path / "secret" / "R.xlsx"))
    out = run("gear_box", {"action": "fromWorkbook", "path": "C:\\Work\\R.xlsx"},
              tools.Session(local=lambda p: p, read_book=denied))
    assert out["error"]["message"] == "The workbook could not be read: Permission denied."


def test_a_windows_path_opens_through_wsls_mount_off_windows():
    assert paths.wsl_local("C:\\Work\\Reducer.xlsx") == "/mnt/c/Work/Reducer.xlsx"
    assert paths.wsl_local("d:\\a b\\c.xlsx") == "/mnt/d/a b/c.xlsx"
    if os.name != "nt":
        assert paths.default_local()("C:\\x\\y.xlsx") == "/mnt/c/x/y.xlsx"


# -- the record beside an assembly ----------------------------------------------------------------------------------


def test_the_record_is_named_after_the_assembly_and_round_trips(tmp_path):
    assert boxes.sidecar_path("C:\\Work\\Reducer.SLDASM") == "C:\\Work\\Reducer.gear-box.json"
    with pytest.raises(StoreError, match="never been saved"):
        boxes.sidecar_path("")
    spec = boxes.spec_from_box(REDUCER)
    target = str(tmp_path / "Reducer.gear-box.json")
    assert boxes.write_sidecar(spec, "C:\\Work\\Reducer.SLDASM", target) is True
    assert boxes.write_sidecar(spec, "C:\\Work\\Reducer.SLDASM", target) is False, "unchanged: left alone"
    back, assembly = boxes.read_sidecar(target)
    assert back == spec and back.locator == model.LOCATE_NAMES and assembly == "Reducer.SLDASM"
    raw = json.loads(open(target, encoding="utf-8").read())
    assert raw["boxSchema"] == 1 and raw["box"] == {"schema": 1, **REDUCER}
    assert raw["assembly"] == "Reducer.SLDASM", "the file name only: the record sits beside it"


def test_the_record_keeps_no_folder_and_so_no_users_name(tmp_path):
    target = str(tmp_path / "Reducer.gear-box.json")
    boxes.write_sidecar(boxes.spec_from_box(REDUCER), "C:\\Users\\Someone\\Work\\Reducer.SLDASM", target)
    text = open(target, encoding="utf-8").read()
    assert "Users" not in text and "Someone" not in text and "\\" not in text
    held = json.loads(text)
    held["assembly"] = "C:\\Users\\Someone\\Work\\Reducer.SLDASM"     # a record written before this rule
    _back, assembly = boxes.parse_sidecar(json.dumps(held))
    assert assembly == "Reducer.SLDASM"
    assert boxes.read_sidecar(str(tmp_path / "none.gear-box.json")) is None


@pytest.mark.parametrize("held, error", [
    ('{"boxSchema": 2, "box": {}}', UnknownSchema),
    ("{broken", StoreError),
    ('{"something": "else"}', StoreError),
    ('{"boxSchema": 1, "box": {"gears": [{"id": "P"}]}}', StoreError),
])
def test_the_server_writes_over_its_own_record_only(tmp_path, held, error):
    target = tmp_path / "Reducer.gear-box.json"
    target.write_text(held, encoding="utf-8")
    with pytest.raises(error):
        boxes.write_sidecar(boxes.spec_from_box(REDUCER), "C:\\Work\\Reducer.SLDASM", str(target))
    assert target.read_text(encoding="utf-8") == held, "left byte-identical"
    with pytest.raises(error):
        boxes.read_sidecar(str(target))
    assert target.read_text(encoding="utf-8") == held, "reading moves nothing"
