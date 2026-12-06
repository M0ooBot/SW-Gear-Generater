"""M2's pure planning: one gear placed, one mesh made (``jobs/assembly_plan.py``; docs/PLAN-MCP.md §1.2, §2.8, §3, §5).

Built against fakes only: nothing here runs on SolidWorks or through SW-Agent. The plans are held to the workbook's
whole-gearbox planner (``gearbox.plan_gearbox`` -> ``motion.motion_assembly_plan``): placed and meshed a step at a
time, a gearbox sends exactly the ops, frames and gear-mate senses the whole plan holds. The rules mirrored from
``swbuild`` and ``swcom`` (which this package may not import) are held to their originals.
"""

import math
import os
import subprocess
import sys
from collections import Counter
from dataclasses import replace

import pytest

from gear_generator import findings, swbuild, swcom
from gear_generator.gears import base
from gear_generator.gears.base import AddComponent, Fix, Mate, NewAssembly, Place, Rebuild, SaveAs, Unfix
from gear_generator.jobs import assembly_plan as ap
from gear_generator.workbook import assess, checks, gearbox, geometry, kinematics, layout, link, motion
from gear_generator.workbook.layout import Frame
from gear_generator.workbook.model import Box, Gear, GearboxSpec, Mesh, Shaft
from test_workbook_gearbox import SETTLED
from test_workbook_geometry import FACINGS, outside_pair, ring_pair
from test_workbook_turned import bevel_reducer, crossed_slant
from workbook_fixtures import machined

WINDOWS = os.path.join(os.path.dirname(__file__), "fixtures", "excel-windows")
LAYOUT = "C:\\Work\\Box_Layout.SLDPRT"
TURNED = {"TURNED_GEAR_MATE_SENSE_READ_BACK": "entity senses", "TURNED_GEAR_MATE_SENSE_ANGLES": (30.0, 150.0),
          "TURNED_GEAR_MATE_SENSE_ANGLES_SKEW": (60.0, 120.0)}


@pytest.fixture(autouse=True)
def settled_findings(monkeypatch):
    """The findings a probe round may still change, pinned as the workbook's turning tests pin them; each must be
    committed (raising)."""
    for name, value in {**SETTLED, **TURNED}.items():
        monkeypatch.setattr(findings, name, value)


def part(gear):
    return f"C:\\Work\\{gear}.SLDPRT"


def session_a(**gears):
    """PLAN-MCP §1.4: P (20 teeth) on S1 at the origin, W (60) on S2 60 mm along +X, module 1.5, both Z+."""
    rows = {"P": dict(teeth="20"), "W": dict(teeth="60")}
    for k, v in gears.items():
        rows[k].update(v)
    return GearboxSpec(
        box=Box(name="Reducer"),
        shafts=(Shaft("S1", "", "0", "0", "0", "Z+", row=2), Shaft("S2", "", "60", "0", "0", "Z+", row=3)),
        gears=tuple(Gear(g, s, "5", "spur", "external", module="1.5", face_width="10", bore="5", row=i + 2,
                         **{"teeth": rows[g]["teeth"], **{k: v for k, v in rows[g].items() if k != "teeth"}})
                    for i, (g, s) in enumerate((("P", "S1"), ("W", "S2")))))


def ring_session(pinion=20, ring=60):
    """A pinion in a ring, both Z+: the pinion on P at the ring's working distance from the ring's centre."""
    centre = 1.5 * (ring - pinion) / 2
    return GearboxSpec(
        box=Box(name="Ring"),
        shafts=(Shaft("R", "", "0", "0", "0", "Z+", row=2), Shaft("P", "", str(centre), "0", "0", "Z+", row=3)),
        gears=(Gear("Ring", "R", "5", "spur", "internal", str(ring), "1.5", face_width="10", row=2),
               Gear("Pin", "P", "5", "spur", "external", str(pinion), "1.5", face_width="10", bore="5", row=3)))


def read(box):
    """What an assembly.read job would return for the box as planned: every placed gear's frame, by handle."""
    return {p.handle: p.frame for p in box.placements}


def placed_box(spec, order=None, **kw):
    box = ap.new_box(replace(spec, meshes=()), LAYOUT)
    for gear in order or [g.id for g in spec.gears]:
        box = ap.place_plan(box, gear, part(gear), **kw.get(gear, {})).box
    return box


# -- what the package imports -----------------------------------------------------------------------------------


def test_planning_a_whole_session_imports_nothing_that_talks_to_solidworks():
    """PLAN-MCP §3: no module of the server imports pythoncom or win32com; here not swbuild or swcom either, even
    once a pair, a ring and a bevel pair have been placed and meshed with their turn tests."""
    code = (
        "import sys; sys.path.insert(0, 'tests')\n"
        "from gear_generator import findings\n"
        "for k, v in {'TURNED_GEAR_MATE_SENSE_READ_BACK': 'entity senses',"
        " 'TURNED_GEAR_MATE_SENSE_ANGLES': (30.0, 150.0)}.items(): setattr(findings, k, v)\n"
        "from gear_generator.jobs import assembly_plan as ap\n"
        "from gear_generator.workbook.model import Box, Gear, GearboxSpec, Shaft\n"
        "spec = GearboxSpec(box=Box(name='T'), shafts=(Shaft('S1', '', '0', '0', '60', 'X+'),"
        " Shaft('S2', '', '0', '0', '0', 'Z+')), gears=(Gear('G1', 'S1', '0', 'bevel', 'external', '20', '3',"
        " face_width='10', row=2), Gear('G2', 'S2', '60', 'bevel', 'external', '40', '3', face_width='10', row=3)))\n"
        "box = ap.new_box(spec, 'C:\\\\W\\\\L.SLDPRT')\n"
        "box = ap.place_plan(box, 'G2', 'C:\\\\W\\\\G2.SLDPRT', made_for=(20, 90.0)).box\n"
        "box = ap.place_plan(box, 'G1', 'C:\\\\W\\\\G1.SLDPRT', made_for=(40, 90.0), phase_to='G2').box\n"
        "plan = ap.mesh_plan(box, 'G1', 'G2', read_frames={p.handle: p.frame for p in box.placements})\n"
        "assert plan.turn_test is not None and plan.job_fields()['turnTest']\n"
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in ('pythoncom', 'win32com', 'pywintypes')"
        " or m in ('gear_generator.swcom', 'gear_generator.swbuild'))\n"
        "print(bad); sys.exit(1 if bad else 0)\n")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=os.path.dirname(os.path.dirname(__file__)))
    assert run.returncode == 0, run.stdout + run.stderr


def test_the_workbook_motion_module_imports_no_solidworks_module():
    """The refactor M2 needed: motion's swbuild types are imported where they are built, not at the top."""
    code = ("import sys, gear_generator.workbook.motion; "
            "sys.exit(1 if {'gear_generator.swbuild', 'gear_generator.swcom'} & set(sys.modules) else 0)")
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


# -- the mirrored rules, held to their originals ----------------------------------------------------------------


def test_the_mirrored_constants_are_the_originals():
    assert ap.SENSE_FINDINGS == swbuild.SENSE_FINDINGS
    assert ap.SENSE_REMAKE_FINDINGS == swbuild.SENSE_REMAKE_FINDINGS
    assert (ap.SENSE_ROUTES, ap.TURNED_SENSE_ROUTES) == (swcom.SENSE_ROUTES, swcom.TURNED_SENSE_ROUTES)
    assert (ap.TURNED_SENSE_FINDING, ap.TURNED_ANGLES_FINDING, ap.TURNED_SKEW_ANGLES_FINDING) == (
        swcom.TURNED_SENSE_FINDING, swcom.TURNED_ANGLES_FINDING, swcom.TURNED_SKEW_ANGLES_FINDING)
    assert (ap.PARALLEL_TOLERANCE, ap.MEET_TOLERANCE, ap.ANGLE_SLACK) == (
        swcom.PARALLEL_TOLERANCE, swcom.MEET_TOLERANCE, swcom.ANGLE_SLACK)
    assert ap.BEVEL_ANGLE_TOLERANCE == swcom.ANGLE_SLACK
    assert (ap.FRAME_TOLERANCE, ap.TURN_TOLERANCE) == (swbuild.POSE_TOLERANCE, swbuild.TRAIN_TOLERANCE)
    assert ap.PARALLEL_TOLERANCE == geometry.FAMILY_TOLERANCE and ap.MEET_TOLERANCE == checks.CENTRE_TOLERANCE


FINDING_CASES = [
    {},
    {"TURNED_GEAR_MATE_SENSE_READ_BACK": None},
    {"TURNED_GEAR_MATE_SENSE_ANGLES": None},
    {"TURNED_GEAR_MATE_SENSE_ANGLES": (30.0, 80.0)},
    {"TURNED_GEAR_MATE_SENSE_ANGLES_SKEW": None},
    {"GEAR_MATE_SENSE_READ_BACK": None},
    {"GEAR_MATE_READ_BACK_TELLS_SENSE": False},
    {"GEAR_MATE_CHECK_AND_REMAKE_HOLDS": None},
    {"MATE_DELETE_ROUTE": "something else"},
]


@pytest.mark.parametrize("changes", FINDING_CASES)
@pytest.mark.parametrize("angle, meet", [(90.0, True), (60.0, True), (150.0, True), (160.0, True), (90.0, False),
                                         (45.0, False)])
def test_the_turned_refusal_is_swcoms_word_for_word(monkeypatch, changes, angle, meet):
    for name, value in changes.items():
        monkeypatch.setattr(findings, name, value)
    tail = "so nothing is made or changed."
    assert ap._turned_refusal("A meshes B", angle, tail, meet=meet) == swcom.turned_refusal(
        "A meshes B", angle, tail, meet=meet)


def _gate(axes, origins, same):
    """swbuild._sense_gate on a two-gear plan placed on ``axes`` at ``origins``: its sentence, or None."""
    def rotation(axis):
        return tuple(geometry.base_frame(axis))
    ops = (NewAssembly(""), AddComponent("gear1", "C:\\a.SLDPRT"), Place("gear1", rotation(axes[0]), origins[0]),
           AddComponent("gear2", "C:\\b.SLDPRT"), Place("gear2", rotation(axes[1]), origins[1]),
           Mate("mesh1", "gear", "gear1:Gear Axis", "gear2:Gear Axis", ratio=(20.0, 40.0), name="A meshes B"))
    try:
        swbuild._sense_gate(base.BuildPlan("assembly", "", ops), {"A meshes B": same})
    except swbuild.BuildError as exc:
        return str(exc)
    return None


@pytest.mark.parametrize("changes", FINDING_CASES)
@pytest.mark.parametrize("axes, origins, same", [
    (((0, 0, 1), (0, 0, 1)), ((0, 0, 0), (60, 0, 0)), False),        # outside, alike
    (((0, 0, 1), (0, 0, -1)), ((0, 0, 0), (60, 0, 0)), True),        # outside, facing
    (((0, 0, 1), (0, 0, 1)), ((0, 0, 0), (30, 0, 0)), True),         # in a ring, alike
    (((0, 0, 1), (0, 0, -1)), ((0, 0, 0), (30, 0, 0)), False),       # in a ring, facing
    (((1, 0, 0), (0, 0, 1)), ((0, 0, 60), (0, 0, 60)), False),       # bevel at 90°
    (((1, 0, 0), (0.5, 0, 0.8660254037844386)), ((0, 0, 0), (0, 0, 0)), False),    # bevel at 60°
    (((1, 0, 0), (0, 0, 1)), ((0, 0, 0), (0, 10, 0)), True),         # crossed at 90°
])
def test_the_sense_gate_is_swbuilds_word_for_word(monkeypatch, changes, axes, origins, same):
    for name, value in changes.items():
        monkeypatch.setattr(findings, name, value)
    assert ap._sense_refusal("A meshes B", axes[0], axes[1], origins[0], origins[1], same) == _gate(
        axes, origins, same)


# -- the whole gearbox, a step at a time, against the workbook's planner -----------------------------------------


def windows(name):
    reading = link.Link(os.path.join(WINDOWS, name)).read()
    assert reading.ok, reading.error
    return machined(reading.spec), list(reading.diagnostics)


def whole(spec, diagnostics=()):
    """The workbook's own turning plan for ``spec``: (assessment, GearboxPlan)."""
    a = assess.assess(replace(spec, source_path="C:\\Books\\Box.xlsx"), list(diagnostics), "C:\\Out\\")
    assert a.lay_out_refusal() == ""
    plan = gearbox.plan_gearbox(a, None, exists=lambda p: False, read_sidecar=lambda p: None)
    assert plan.refusal == "" and plan.motion is not None, plan.refusal or plan.static_reason
    return a, plan


def step_by_step(a, plan, how="turn"):
    """Place every gear in Gears-sheet order and mesh every Meshes row in order, as the gear tools would, each gear
    turned as the workbook turns it — by its turn (``how="turn"``) or phased to the gear the workbook's phase walk
    reached it from (``how="phase"``). Returns (box, place plans, mesh plans)."""
    spec, report = a.spec, a.report
    cuts = geometry.bevel_cuts(spec)
    still = motion.still_shafts(spec, report)
    reached = _reached_from(spec, report)
    box = ap.new_box(replace(spec, meshes=()), plan.layout_path)
    places, meshes = [], []
    for gear in (g.id for g in spec.gears):
        kw = {"made_for": (cuts[gear].mate_teeth, cuts[gear].shaft_angle)} if gear in cuts else {}
        if report.layout.placed[gear].shaft in still:
            kw["hold"] = ap.HOLD_FIXED
        if how == "phase" and reached.get(gear) and box.placement(reached[gear]) is not None:
            kw["phase_to"] = reached[gear]
        else:
            kw["turn_deg"] = math.degrees(report.theta[gear])
        p = ap.place_plan(box, gear, plan.part_of[gear], **kw)
        places.append(p)
        box = p.box
    for mesh in spec.meshes:
        m = ap.mesh_plan(box, mesh.a, mesh.b, read_frames=read(box))
        meshes.append(m)
        box = m.box
    return box, places, meshes


def _reached_from(spec, report):
    """The gear each gear's turn came from in ``geometry.phases``' walk (none for a train's first gear)."""
    links = {}
    for m in spec.meshes:
        links.setdefault(m.a, []).append(m.b)
        links.setdefault(m.b, []).append(m.a)
    inputs = {s.id for s in spec.shafts if s.role == "input"}
    placed = report.layout.placed
    starts = [g for g in placed if placed[g].shaft in inputs] + list(placed)
    out, seen = {}, set()
    for start in starts:
        if start in seen:
            continue
        seen.add(start)
        queue = [start]
        while queue:
            p = queue.pop(0)
            for q in links.get(p, []):
                if q not in seen:
                    seen.add(q)
                    out[q] = p
                    queue.append(q)
    return out


def _key(op, places=None):
    """An op as the comparison takes it: a mate's id is local to the plan that makes it; with ``places``, a placed
    rotation to that many decimals (a turn given in degrees comes back through radians to the last bit or so)."""
    if isinstance(op, Mate):
        op = replace(op, id="")
    if places is not None and isinstance(op, Place):
        op = replace(op, rotation=tuple(round(v, places) + 0.0 for v in op.rotation))
    return repr(op)


FIXTURES = {
    "session A": lambda: (session_a(), ()),
    "ring": lambda: (ring_session(), ()),
    "Reducer_12to1": lambda: windows("Reducer_12to1.xlsx"),
    "Risky_Placements": lambda: windows("Risky_Placements.xlsx"),
    "Arc_Move": lambda: windows("Arc_Move.xlsx"),
    "bevel reducer": lambda: (bevel_reducer(), ()),
    **{f"outside {f}": (lambda f=f: (outside_pair("spur", f), ())) for f in FACINGS},
    **{f"ring {f}": (lambda f=f: (ring_pair("spur", f), ())) for f in FACINGS},
    "helical outside": lambda: (outside_pair("helical", ("Z+", "Z-"), hands=("right", "left"), beta="20"), ()),
    "two pairs on two shafts": lambda: (two_pairs(), ()),
}


def two_pairs():
    """Two equal pairs between the same two shafts, each second gear locked to its shaft's first: the second mesh
    closes a loop, so the workbook's planner gives it no gear mate (motion_plan's D6)."""
    return GearboxSpec(
        box=Box(name="Pairs"),
        shafts=(Shaft("S1", "", "0", "0", "0", "Z+", "input", speed="100", row=2),
                Shaft("S2", "", "30", "0", "0", "Z+", row=3)),
        gears=(Gear("G1", "S1", "5", "spur", "external", "20", "1.5", face_width="10", bore="5", row=2),
               Gear("G2", "S2", "5", "spur", "external", "20", "1.5", face_width="10", bore="5", row=3),
               Gear("G4", "S1", "20", "spur", "external", "20", "1.5", face_width="10", bore="5", row=4),
               Gear("G5", "S2", "20", "spur", "external", "20", "1.5", face_width="10", bore="5", row=5)),
        meshes=(Mesh("G1", "G2", row=2), Mesh("G4", "G5", row=3)))


def _with_meshes(make):
    """A fixture as the workbook's planner takes it: its meshes listed, and an input shaft with a speed (the gear
    tools' box needs neither; the whole-gearbox planner refuses a gearbox without them)."""
    spec, diagnostics = make()
    if not spec.meshes:
        spec = replace(spec, meshes=(Mesh(spec.gears[0].id, spec.gears[1].id, row=2),))
    if not any(s.role == "input" for s in spec.shafts):
        spec = replace(spec, shafts=(replace(spec.shafts[0], role="input", speed="100"),) + spec.shafts[1:])
    return spec, diagnostics


@pytest.mark.parametrize("how", ["turn", "phase"])
@pytest.mark.parametrize("name", list(FIXTURES))
def test_placed_and_meshed_a_step_at_a_time_a_gearbox_sends_what_the_whole_plan_holds(name, how):
    a, plan = whole(*_with_meshes(FIXTURES[name]))
    box, places, meshes = step_by_step(a, plan, how)
    full = plan.assembly.ops
    assert isinstance(full[0], NewAssembly) and isinstance(full[-2], Rebuild) and isinstance(full[-1], SaveAs)
    first = places[0]
    assert first.job == ap.JOB_ASSEMBLY_BUILD and first.ops[0] == full[0]
    assert first.build_plan().check() == [] and first.problems() == []
    assert [op for op in first.ops if ap._is_layout_insert(op)] == [op for op in full if ap._is_layout_insert(op)]
    for p in places[1:] + meshes:
        sends = getattr(p, "sends", True)
        assert p.job == (ap.JOB_ASSEMBLY_EDIT if sends else None) and p.problems() == [], (p.summary, p.problems())
        assert sends == bool(p.ops)
        assert not any(isinstance(op, (NewAssembly, SaveAs)) for op in p.ops)
    steps = [op for p in places + meshes for op in p.ops if not isinstance(op, (NewAssembly, Rebuild))]
    places_ = None if how == "phase" else 12
    assert Counter(_key(op, places_) for op in steps) == Counter(_key(op, places_) for op in full[1:-2])
    for p in places:
        if how == "phase":
            assert p.placement.frame == plan.frames[p.placement.gear]          # to the last bit
        else:
            assert p.placement.frame.rotation == pytest.approx(plan.frames[p.placement.gear].rotation, abs=1e-12)
            assert p.placement.frame.at == plan.frames[p.placement.gear].at
    assert {k: v.same_sense for m in meshes for k, v in m.senses.items()} == plan.mate_senses
    assert [m.mesh.name for m in meshes if m.mate is not None] == [
        x.name for x in plan.motion.mates if x.kind == motion.MESH]
    assert [(m.mesh.a, m.mesh.b) for m in meshes if not m.mesh.mated] == list(plan.motion.unmated)
    for p in places:
        assert p.placement.handle == {v: k for k, v in plan.handles.items()}[p.placement.gear]
        if how == "phase":
            assert p.placement.theta == pytest.approx(a.report.theta[p.placement.gear], abs=1e-12)
    assert all(ap.NOT_RUN in p.unproven for p in places + meshes)


@pytest.mark.parametrize("name", list(FIXTURES))
def test_every_frame_placed_is_a_right_handed_unit_frame(name):
    a, plan = whole(*_with_meshes(FIXTURES[name]))
    box, places, _ = step_by_step(a, plan)
    for p in places:
        r = p.placement.frame.rotation
        rows = [r[0:3], r[3:6], r[6:9]]
        for i in range(3):
            for j in range(3):
                assert sum(rows[i][k] * rows[j][k] for k in range(3)) == pytest.approx(float(i == j), abs=1e-12)
        det = (r[0] * (r[4] * r[8] - r[5] * r[7]) - r[1] * (r[3] * r[8] - r[5] * r[6])
               + r[2] * (r[3] * r[7] - r[4] * r[6]))
        assert det == pytest.approx(1.0, abs=1e-12)
        assert all(not (isinstance(v, float) and math.copysign(1.0, v) < 0 and v == 0.0) for v in r)


# -- session A and the ring: the plan's numbers ------------------------------------------------------------------


def test_session_a_places_p_then_w_and_meshes_them_twenty_to_sixty_with_its_turn_test():
    box = ap.new_box(session_a(), LAYOUT)
    p = ap.place_plan(box, "P", part("P"))
    assert p.job == ap.JOB_ASSEMBLY_BUILD and p.placement.handle == "gear1" and p.placement.role == ap.ROLE_ANCHOR
    assert [type(op).__name__ for op in p.ops] == [
        "NewAssembly", "AddComponent", "Place", "Fix", "AddComponent", "Place", "Fix", "Unfix", "Mate", "Mate",
        "Rebuild"]
    assert [(op.kind, op.a, op.b, op.name) for op in p.ops if isinstance(op, Mate)] == [
        ("coincident", "gear1:Gear Axis", "layout:S1 Axis", "P on S1 Axis"),
        ("point", "gear1:origin", "layout:plane1", "P along S1")]
    assert p.frames == {"layout": Frame(layout.IDENTITY, (0.0, 0.0, 0.0)), "gear1": p.placement.frame}
    w = ap.place_plan(p.box, "W", part("W"), phase_to="P")
    assert w.job == ap.JOB_ASSEMBLY_EDIT and w.bound == {"layout": "layout"} and w.creates == ("gear2",)
    assert [type(op).__name__ for op in w.ops] == ["AddComponent", "Place", "Fix", "Unfix", "Mate", "Mate", "Rebuild"]
    m = ap.mesh_plan(w.box, "P", "W", read_frames=read(w.box))
    (mate,) = [op for op in m.ops if isinstance(op, Mate)]
    assert (mate.kind, mate.a, mate.b, mate.ratio, mate.flip, mate.name) == (
        "gear", "gear1:Gear Axis", "gear2:Gear Axis", (20.0, 60.0), findings.GEAR_MATE_FLIP, "P meshes W")
    assert m.senses == {"P meshes W": ap.GearMateSense(False, (0.0, 0.0, 1.0), (0.0, 0.0, 1.0), (0.0, 0.0, 0.0),
                                                       (60.0, 0.0, 0.0), None)}
    assert m.mesh.kind == ap.MESH_PARALLEL and m.frames == {"gear1": box_frame(w.box, "P"), "gear2": box_frame(w.box, "W")}
    assert m.centre == pytest.approx((60.0, 60.0))
    t = m.turn_test
    assert (t.drive, t.drive_handle, t.drive_plane, t.against) == ("P", "gear1", "gear1:plane2", "layout:plane3")
    assert (t.start_deg, t.step_deg, t.drive_turn_deg, t.drive_sense_measured) == (90.0, 30.0, 30.0, True)
    assert t.gears == ("P", "W") and t.expected_deg == pytest.approx({"P": 30.0, "W": -10.0})
    assert (t.tolerance_rad, t.back_tolerance_mm) == (swbuild.TRAIN_TOLERANCE, swbuild.POSE_TOLERANCE)
    assert m.summary == ("P meshes W outside, gear mate 20 : 60; then P is driven 30° and every gear of its train "
                         "read against the kinematics.")


def test_a_pinion_driven_thirty_degrees_turns_its_ring_ten_the_same_way():
    """M2's demonstrable: the ring turns +10° for the pinion's 30°."""
    box = ap.place_plan(ap.new_box(ring_session(), LAYOUT), "Pin", part("Pin")).box
    box = ap.place_plan(box, "Ring", part("Ring"), phase_to="Pin").box
    m = ap.mesh_plan(box, "Pin", "Ring", read_frames=read(box))
    assert m.mesh.kind == ap.MESH_RING and {k: v.same_sense for k, v in m.senses.items()} == {"Pin meshes Ring": True}
    assert m.turn_test.drive == "Pin" and m.turn_test.expected_deg == pytest.approx({"Pin": 30.0, "Ring": 10.0})


@pytest.mark.parametrize("teeth", [120, 240])
def test_turn_test_tries_a_different_drive_when_the_preferred_one_aliases(teeth):
    box = placed_box(ring_session(ring=teeth), Pin={"phase_to": "Ring"})
    m = ap.mesh_plan(box, "Ring", "Pin", read_frames=read(box))

    assert m.turn_test.drive == "Pin"
    assert abs(m.turn_test.step_deg) == 30.0
    assert {gear: abs(turn) for gear, turn in m.turn_test.expected_deg.items()} == pytest.approx(
        {"Pin": 30.0, "Ring": 30.0 * 20 / teeth})
    with pytest.raises(ap.PlanRefused, match="final pose cannot be distinguished.*another turnTestDeg"):
        ap.turn_test_for(m.box, "Ring")
    assert ap.turn_test_for(m.box, "Ring", 25.0).drive == "Ring"


def test_turn_test_refuses_the_mesh_when_no_drive_can_distinguish_the_pose():
    box = placed_box(session_a(), W={"phase_to": "P"})
    with pytest.raises(ap.PlanRefused, match="final pose cannot be distinguished.*another turnTestDeg"):
        ap.mesh_plan(box, "P", "W", read_frames=read(box), turn_test_deg=0.5)


def test_turn_test_mesh_skips_the_test_when_asked():
    box = placed_box(session_a(), W={"phase_to": "P"})
    m = ap.mesh_plan(box, "P", "W", read_frames=read(box), turn_test=False)
    assert m.turn_test is None and m.summary.endswith("no turn test (turnTest: false).")
    assert [type(op).__name__ for op in m.ops] == ["Mate", "Rebuild"]


@pytest.mark.parametrize("name", ["Reducer_12to1", "Risky_Placements", "Arc_Move", "bevel reducer"])
def test_each_turn_test_expects_the_turns_the_kinematics_solve(name):
    a, plan = whole(*_with_meshes(FIXTURES[name]))
    box, _, meshes = step_by_step(a, plan)
    speeds = kinematics.solve(a.spec, senses={k: v.sense for k, v in a.report.meshes.items()}).speeds
    shaft = {g: p.shaft for g, p in a.report.layout.placed.items()}
    for m in meshes:
        t = m.turn_test
        if t is None:
            continue
        for gear, ratio in t.ratio.items():
            assert ratio == pytest.approx(float(speeds[shaft[gear]] / speeds[shaft[t.drive]]), rel=1e-12), gear
    last = meshes[-1].turn_test
    assert set(last.gears) == set(a.report.layout.placed)          # the last mesh joins every gear: one train


def test_a_turn_test_drives_the_first_gear_it_can_and_says_when_the_drives_sense_is_not_measured():
    a, plan = whole(bevel_reducer())
    box, _, meshes = step_by_step(a, plan, "phase")
    t = meshes[0].turn_test
    assert t.drive == "G2"                                  # G1 is on X+: only a Z± gear is driven
    assert not t.drive_sense_measured and "judge each gear by its ratio" in t.notes[0]
    assert t.expected_deg["G2"] == t.drive_turn_deg and abs(t.drive_turn_deg) == 30.0


# -- refusals, each by name and before anything is planned ---------------------------------------------------------


def test_a_crossed_helical_pair_is_refused_by_name():
    spec = crossed_slant()
    cuts = geometry.bevel_cuts(spec)
    box = ap.new_box(replace(spec, meshes=()), LAYOUT)
    box = ap.place_plan(box, "G1", part("G1")).box
    with pytest.raises(ap.PlanRefused, match="crossed helical pairs come later"):
        ap.place_plan(box, "G2", part("G2"), phase_to="G1")
    box = ap.place_plan(box, "G2", part("G2")).box
    with pytest.raises(ap.PlanRefused) as refused:
        ap.mesh_plan(box, "G1", "G2", read_frames=read(box))
    assert str(refused.value) == ("G1 and G2 are helical gears on crossed shafts at 90°; crossed helical pairs come "
                                  "later (PLAN-MCP §5: after the first version), so nothing is made.")
    assert box.meshes == () and cuts


def test_a_bevel_pair_at_any_angle_but_ninety_is_refused_by_name():
    spec = crossed_slant()
    cuts = geometry.bevel_cuts(spec)
    box = ap.new_box(replace(spec, meshes=()), LAYOUT)
    for gear in ("G3", "G4"):
        box = ap.place_plan(box, gear, part(gear), made_for=(cuts[gear].mate_teeth, cuts[gear].shaft_angle)).box
    with pytest.raises(ap.PlanRefused) as refused:
        ap.mesh_plan(box, "G3", "G4", read_frames=read(box))
    assert str(refused.value) == ("G3 and G4 are a bevel pair on shafts at 120°; the first version meshes a bevel "
                                  "pair at 90° only, and bevel pairs at other angles come later (PLAN-MCP §5: after "
                                  "the first version), so nothing is made.")


def test_spur_gears_across_an_angle_are_refused_by_name():
    spec = replace(bevel_reducer(), gears=tuple(replace(g, kind="spur", bore="8") if g.id in ("G1", "G2") else g
                                                for g in bevel_reducer().gears))
    box = placed_box(spec, order=["G1", "G2"])
    with pytest.raises(ap.PlanRefused, match="on shafts at 90°; across an angle the first version meshes a bevel "
                                             "pair at 90° only"):
        ap.mesh_plan(box, "G1", "G2", read_frames=read(box))


def test_a_centre_distance_that_is_off_is_refused_with_the_checks_sentence_and_its_fixes():
    spec = session_a()
    spec = replace(spec, shafts=(spec.shafts[0], replace(spec.shafts[1], x="60.3")))
    box = placed_box(spec)
    with pytest.raises(ap.PlanRefused) as refused:
        ap.mesh_plan(box, "P", "W", read_frames=read(box))
    assert str(refused.value).startswith("P and W cannot be meshed as placed, so nothing is made: ")
    assert refused.value.sentences and "60.3" in refused.value.sentences[0]
    assert not refused.value.sentences[0].startswith("Meshes row")
    assert [f.title for f in refused.value.fixes] and all(f.edits for f in refused.value.fixes)
    assert box.meshes == ()                                    # nothing recorded


def test_a_gear_turned_off_its_partners_spaces_is_refused():
    box = placed_box(session_a(), W={"turn_deg": 1.5})
    with pytest.raises(ap.PlanRefused, match="W is turned 1.5° .* away from where its teeth sit in P's spaces"):
        ap.mesh_plan(box, "P", "W", read_frames=read(box))


@pytest.mark.parametrize("change, said", [
    (lambda f: Frame(f.rotation, (f.at[0] + 0.3, f.at[1], f.at[2])), "W has moved 0.3 mm since it was placed"),
    (lambda f: Frame(layout.frame(_z_minus(), 0.0).rotation, f.at), "W's axis has turned since it was placed"),
    # turned about its own axis is no move: W, meshed to nothing yet, is judged at the turn read, and is out of phase
    (lambda f: Frame(layout.frame(_turned(), math.radians(2)).rotation, f.at),
     r"W is turned 1° \(of its 6° pitch\) away from where its teeth sit in P's spaces.*turn W \+1° about its own axis"),
    (lambda f: Frame(tuple(-v if i % 3 == 0 else v for i, v in enumerate(f.rotation)), f.at),
     r"for W \(gear2\) is not the frame it was placed on turned about its own axis"),
])
def test_a_gear_read_elsewhere_than_it_was_placed_is_refused(change, said):
    box = placed_box(session_a(), W={"phase_to": "P"})
    w = box.placement("W")
    with pytest.raises(ap.PlanRefused, match=said):
        ap.mesh_plan(box, "P", "W", read_frames={**read(box), w.handle: change(w.frame)})
    assert ap.mesh_plan(box, "P", "W", read_frames={"gear1": box.placement("P").frame, "gear2": w.frame}).mate


def box_frame(box, gear):
    return box.placement(gear).frame


def _z_minus():
    return geometry.Placed("W", "S2", 60, 0, 5, -1, 10, 60, 1.5, False, None, axis=(0.0, 0.0, -1.0),
                           centre=(60.0, 0.0, 5.0))


def _turned():
    return geometry.Placed("W", "S2", 60, 0, 5, 1, 10, 60, 1.5, False, None, centre=(60.0, 0.0, 5.0))


def test_a_mesh_with_a_fixed_gear_or_on_one_shaft_or_made_twice_is_refused():
    box = placed_box(session_a(), W={"hold": ap.HOLD_FIXED})
    with pytest.raises(ap.PlanRefused, match="W is held fixed, so a gear mate to it would hold its partner still"):
        ap.mesh_plan(box, "P", "W", read_frames=read(box))
    box = placed_box(session_a(), W={"phase_to": "P"})
    box = ap.mesh_plan(box, "P", "W", read_frames=read(box)).box
    with pytest.raises(ap.PlanRefused, match=r"W and P are meshed already \(P meshes W\)"):
        ap.mesh_plan(box, "W", "P", read_frames=read(box))
    with pytest.raises(ap.PlanRefused, match="cannot mesh with itself"):
        ap.mesh_plan(box, "P", "P", read_frames=read(box))


def test_a_fixed_gear_is_inserted_placed_and_fixed_only():
    box = ap.new_box(session_a(), LAYOUT)
    box = ap.place_plan(box, "P", part("P")).box
    w = ap.place_plan(box, "W", part("W"), hold=ap.HOLD_FIXED, turn_deg=3)
    assert w.placement.role == ap.ROLE_FIXED and w.mates == ()
    assert w.ops == (AddComponent("gear2", part("W"), w.placement.frame.at), Place("gear2", *w.placement.frame.__dict__
                                                                                 .values()), Fix("gear2"), Rebuild())


def test_a_second_turning_gear_on_a_shaft_is_locked_to_its_anchor():
    spec = session_a()
    spec = replace(spec, gears=spec.gears + (Gear("Q", "S1", "20", "spur", "external", "30", "1.5", face_width="8",
                                                  bore="5", row=4),))
    box = placed_box(spec, order=["P", "W"])
    q = ap.place_plan(box, "Q", part("Q"))
    assert q.placement.role == ap.ROLE_LOCK and q.placement.anchor == "P"
    assert q.bound == {"layout": "layout", "gear1": "P"}
    assert q.ops[-3:] == (Unfix("gear3"), Mate("lock1", "lock", "gear1", "gear3", name="Q locked to P"), Rebuild())
    with pytest.raises(ap.PlanRefused, match="S1's gears are held turning, so Q on it is held turning too"):
        ap.place_plan(box, "Q", part("Q"), hold=ap.HOLD_FIXED)


@pytest.mark.parametrize("kw, said", [
    (dict(hold="spinning"), "a gear is held \"turning\" or \"fixed\""),
    (dict(turn_deg=3, phase_to="W"), "given both a turn and a gear to phase to"),
    (dict(made_for=(20, 90.0)), "P is not a bevel gear"),
    (dict(on_shaft="S9"), "P is on no shaft of the box ('S9')"),
    (dict(turn_deg=float("nan")), "not a finite number"),
])
def test_a_placement_that_cannot_be_planned_is_refused(kw, said):
    box = ap.new_box(session_a(), LAYOUT)
    with pytest.raises(ap.PlanRefused, match=said if "(" not in said else said.replace("(", r"\(").replace(")", r"\)")):
        ap.place_plan(box, "P", part("P"), **kw)


def test_paths_must_be_saved_windows_parts_and_the_layout_saved_first():
    with pytest.raises(ap.PlanRefused, match="The layout part is not saved yet"):
        ap.place_plan(ap.new_box(session_a()), "P", part("P"))
    box = ap.new_box(session_a(), LAYOUT)
    with pytest.raises(ap.PlanRefused, match="not a Windows path"):
        ap.place_plan(box, "P", "/home/u/P.SLDPRT")
    with pytest.raises(ap.PlanRefused, match=r"not a saved part \(.SLDPRT\)"):
        ap.place_plan(box, "P", "C:\\W\\P.SLDASM")
    with pytest.raises(ap.PlanRefused, match="not a Windows path"):
        ap.new_box(session_a(), "Box_Layout.SLDPRT")


def test_a_bevel_gear_must_say_what_it_was_made_for_and_be_meshed_with_that():
    spec = replace(bevel_reducer(), meshes=())
    box = ap.new_box(spec, LAYOUT)
    with pytest.raises(ap.PlanRefused, match="G1 is a bevel gear, cut for one mate's teeth and one shaft angle"):
        ap.place_plan(box, "G1", part("G1"))
    box = ap.place_plan(box, "G1", part("G1"), made_for=(40, 90.0)).box
    box = ap.place_plan(box, "G2", part("G2"), made_for=(30, 90.0), phase_to="G1").box
    with pytest.raises(ap.PlanRefused, match="G2 was made for a mate of 30 teeth at 90°, and meshing G1 it needs one "
                                             "of 20 teeth at 90°: make G2 again for G1"):
        ap.mesh_plan(box, "G1", "G2", read_frames=read(box))


def test_a_turn_test_with_no_gear_it_can_drive_refuses_and_names_turn_test_false():
    spec = GearboxSpec(box=Box(name="T"), shafts=(Shaft("S1", "", "0", "0", "60", "X+"), Shaft("S2", "", "0", "60",
                                                                                                "0", "Y-")),
                       gears=(Gear("G1", "S1", "0", "bevel", "external", "20", "3", face_width="10", row=2),
                              Gear("G2", "S2", "0", "bevel", "external", "40", "3", face_width="10", row=3)))
    # both apexes at (0, 0, 60)? G2's shaft passes (0, 60, 0) along Y-: its At 0 puts the apex at (0, 60, 0); put
    # it at the other's apex by its At.
    spec = replace(spec, shafts=(spec.shafts[0], replace(spec.shafts[1], y="60", z="60")),
                   gears=(spec.gears[0], replace(spec.gears[1], at="60")))
    box = ap.new_box(spec, LAYOUT)
    box = ap.place_plan(box, "G1", part("G1"), made_for=(40, 90.0)).box
    box = ap.place_plan(box, "G2", part("G2"), made_for=(20, 90.0), phase_to="G1").box
    with pytest.raises(ap.PlanRefused, match="Pass turnTest: false"):
        ap.mesh_plan(box, "G1", "G2", read_frames=read(box))
    m = ap.mesh_plan(box, "G1", "G2", read_frames=read(box), turn_test=False)
    assert m.mesh.kind == ap.MESH_BEVEL and m.turn_test is None and "turnTest" not in m.job_fields()
    (sense,) = m.senses.values()
    assert list(m.senses) == ["G1 meshes G2"] and not sense.same_sense and sense.meet is True


def test_what_the_first_version_does_not_place_is_refused_by_name():
    from test_workbook_planetary import planetary_4to1
    with pytest.raises(ap.PlanRefused, match="P rides C: gears on a carrier come later"):
        ap.new_box(planetary_4to1())
    spec = session_a()
    for kind in ap._CLUTCH_KINDS:
        sleeve = Gear("X", "S1", "20", kind, teeth="20", module="1.5", face_width="8", row=4)
        with pytest.raises(ap.PlanRefused, match=f"X is a {kind}: sleeves, dogs and hubs come later"):
            ap.new_box(replace(spec, gears=spec.gears + (sleeve,)))
    with pytest.raises(ap.PlanRefused, match="P slides along its shaft: sliding gears and modes come later"):
        ap.new_box(replace(spec, gears=(replace(spec.gears[0], slides="H=-10, N=0"),) + spec.gears[1:]))
    with pytest.raises(ap.PlanRefused, match="The gear id P is given twice"):
        ap.new_box(replace(spec, gears=spec.gears + (spec.gears[0],)))


def test_a_mesh_that_closes_a_loop_gets_no_gear_mate_as_the_whole_plan_leaves_it_unmated():
    """motion_plan's D6: a second mesh between two shafts the gear mates already join makes nothing."""
    box = ap.new_box(replace(two_pairs(), meshes=()), LAYOUT)
    box = ap.place_plan(box, "G1", part("G1")).box
    box = ap.place_plan(box, "G2", part("G2"), phase_to="G1").box
    box = ap.place_plan(box, "G4", part("G4")).box
    box = ap.place_plan(box, "G5", part("G5"), phase_to="G4").box
    assert [(p.gear, p.role, p.anchor) for p in box.placements] == [
        ("G1", "anchor", ""), ("G2", "anchor", ""), ("G4", "lock", "G1"), ("G5", "lock", "G2")]
    first = ap.mesh_plan(box, "G1", "G2", read_frames=read(box))
    assert first.turn_test.gears == ("G1", "G2", "G4", "G5")           # the locks carry their gears along
    assert first.turn_test.expected_deg == pytest.approx({"G1": 30.0, "G2": -30.0, "G4": 30.0, "G5": -30.0})
    loop = ap.mesh_plan(first.box, "G4", "G5", read_frames=read(first.box))
    assert loop.ops == () and loop.mate is None and not loop.mesh.mated and loop.turn_test is None
    assert loop.job is None and not loop.sends and loop.problems() == []
    assert "no gear mate is made and nothing is sent: its ratio follows from the others" in loop.summary
    with pytest.raises(ap.PlanRefused, match="closes a loop: .* no job is sent"):
        loop.job_fields()


def test_the_layout_part_is_the_workbooks_with_no_save_and_the_default_template():
    spec = session_a()
    plan = ap.layout_part_plan(spec)
    full = layout.layout_plan(layout.shaft_layouts(spec), "", "")
    assert plan.ops == full.ops[:-1] and isinstance(full.ops[-1], SaveAs) and plan.path == ""
    assert plan.kind == layout.LAYOUT_KIND and plan.check() == []


def test_meshes_a_workbook_lists_in_another_order_keep_the_loop_the_box_made():
    """The box decides each mesh in the order it made them, not the Meshes sheet's: made G4–G5 first, the later
    G1–G2 is the one that closes the loop."""
    spec = two_pairs()
    box = ap.new_box(spec, LAYOUT)                                     # the workbook lists G1–G2, then G4–G5
    box = ap.place_plan(box, "G1", part("G1")).box
    box = ap.place_plan(box, "G2", part("G2"), phase_to="G1").box
    box = ap.place_plan(box, "G4", part("G4")).box
    box = ap.place_plan(box, "G5", part("G5"), phase_to="G4").box
    first = ap.mesh_plan(box, "G4", "G5", read_frames=read(box))
    assert first.mate is not None and first.mesh.row == 3              # its listed row, not a new one
    second = ap.mesh_plan(first.box, "G1", "G2", read_frames=read(first.box))
    assert second.mate is None and not second.mesh.mated and second.ops == ()
    assert second.box.spec.meshes == spec.meshes                       # nothing listed twice


def test_a_gear_whose_handle_another_already_has_is_refused():
    box = ap.place_plan(ap.new_box(session_a(), LAYOUT), "P", part("P")).box
    shuffled = replace(box, spec=replace(box.spec, gears=tuple(reversed(box.spec.gears))))
    with pytest.raises(ap.PlanRefused, match="W's component would be gear1, which P already is"):
        ap.place_plan(shuffled, "W", part("W"))


def test_a_gear_placed_off_the_front_plane_is_held_there_by_its_named_global():
    """on_shaft and at_mm set the row; an anchor off its plane gets W5's "<Gear> Face Z", linked to its mate."""
    box = ap.new_box(replace(session_a(), gears=tuple(replace(g, shaft="", at="") for g in session_a().gears)),
                     LAYOUT)
    p = ap.place_plan(box, "P", part("P"), on_shaft="S1", at_mm=12.5)
    assert p.box.spec.gear("P").shaft == "S1" and p.box.spec.gear("P").at == "12.5"
    assert p.placement.frame.at == (0.0, 0.0, 7.5)                    # the face's middle at 12.5, the front at 7.5
    assert [op for op in p.ops if isinstance(op, base.AddGlobal)] == [base.AddGlobal("P Face Z", "7.5")]
    assert [(op.kind, op.value, op.name) for op in p.ops if isinstance(op, Mate)][1] == (
        "point distance", 7.5, "P along S1")
    assert [op for op in p.ops if isinstance(op, base.LinkDimension)] == [
        base.LinkDimension("D1@P along S1", '"P Face Z"')]
    with pytest.raises(ap.PlanRefused, match="W is on no shaft of the box"):
        ap.place_plan(p.box, "W", part("W"))


def test_a_box_that_names_its_items_refuses_with_sentences_that_name_them_too():
    from gear_generator.workbook.model import LOCATE_NAMES as names
    spec = session_a()
    spec = replace(spec, shafts=(spec.shafts[0], replace(spec.shafts[1], x="60.3")), locator=names)
    box = placed_box(spec)
    with pytest.raises(ap.PlanRefused) as refused:
        ap.mesh_plan(box, "P", "W", read_frames=read(box))
    assert refused.value.fixes and "Meshes row" not in str(refused.value)
    assert not refused.value.sentences[0].startswith("mesh P–W")


def test_the_turn_test_on_demand_drives_the_gear_asked_for_and_refuses_one_it_cannot_drive():
    a, plan = whole(*_with_meshes(FIXTURES["bevel reducer"]))
    box, _, _ = step_by_step(a, plan)
    t = ap.turn_test_for(box, "G3", 20)
    assert t.drive == "G3" and t.step_deg == 20.0 and set(t.gears) == {"G1", "G2", "G3", "G4"}
    with pytest.raises(ap.PlanRefused,
                       match=r"no gear of this train can be driven so \(G1 is not on a Z\+ or Z- shaft\)"):
        ap.turn_test_for(box, "G1")
    with pytest.raises(ap.PlanRefused, match="more than 0° and less than 90°"):
        ap.turn_test_for(box, "G3", 90)


# -- the M2 review's findings (/tmp/gear-m1-m2review.log) ------------------------------------------------------------


def jammed_pairs(with_input):
    """Two pairs between the same two shafts at one centre distance, 20 : 20 and 16 : 24: each fits, but the shafts
    cannot turn at both ratios."""
    spec = two_pairs()
    teeth = {"G4": "16", "G5": "24"}
    spec = replace(spec, meshes=(), gears=tuple(replace(g, teeth=teeth.get(g.id, g.teeth)) for g in spec.gears))
    if not with_input:
        spec = replace(spec, shafts=tuple(replace(s, role="", speed="") for s in spec.shafts))
    return spec


@pytest.mark.parametrize("with_input", [False, True])
def test_a_mesh_that_closes_a_loop_at_another_ratio_is_refused_as_a_jam(with_input):
    """Finding 1: the loop mesh used to be accepted as "its ratio follows from the others"."""
    box = ap.new_box(jammed_pairs(with_input), LAYOUT)
    for gear, kw in (("G1", {}), ("G2", {"phase_to": "G1"}), ("G4", {}), ("G5", {"phase_to": "G4"})):
        box = ap.place_plan(box, gear, part(gear), **kw).box
    first = ap.mesh_plan(box, "G1", "G2", read_frames=read(box))
    with pytest.raises(ap.PlanRefused) as refused:
        ap.mesh_plan(first.box, "G4", "G5", read_frames=read(first.box))
    assert str(refused.value) == (
        "G4 and G5 close a loop of meshes that cannot turn: the gear mates already made turn G5 −1 × G4's turn, and "
        "their teeth (16 : 24) would turn it −2/3 × (each about its own axis), so the gearbox would jam and nothing "
        "is made; change the tooth counts so the two agree, or mesh other gears.")
    whole_box = replace(jammed_pairs(True), meshes=two_pairs().meshes)
    assert any("jammed" in d.message for d in checks.check(whole_box).errors)      # the workbook path refuses it too


def clashing(order, locator):
    """Session A with X on S3, 50 mm from W: X and W clash; P–W is a good mesh. Gear rows in ``order``."""
    from gear_generator.workbook.model import LOCATE_CELLS
    spec = session_a()
    x = Gear("X", "S3", "5", "spur", "external", "20", "1.5", face_width="10", bore="5", row=4)
    rows = {g.id: g for g in spec.gears + (x,)}
    return replace(spec, shafts=spec.shafts + (Shaft("S3", "", "60", "50", "0", "Z+", row=4),),
                   gears=tuple(rows[g] for g in order), locator=locator or LOCATE_CELLS)


@pytest.mark.parametrize("order", [("P", "X", "W"), ("P", "W", "X"), ("X", "W", "P")])
@pytest.mark.parametrize("locator", ["", "names", "workbook"])
def test_a_clash_is_said_by_the_place_that_makes_it_and_never_decides_another_mesh(order, locator):
    """Finding 2: whether X–W's clash refused P–W hung on gear order and on where the box came from."""
    from gear_generator.workbook.model import LOCATE_NAMES
    spec = clashing(order, LOCATE_NAMES if locator == "names" else "")
    if locator == "workbook":
        spec = replace(spec, columns={"Gears": {"id": 1, "shaft": 2}, "Meshes": {"a": 1}, "Shafts": {"id": 1}})
    box = ap.new_box(spec, LAYOUT)
    said = {}
    for gear in ("P", "X", "W"):
        p = ap.place_plan(box, gear, part(gear), **({"phase_to": "P"} if gear == "W" else {}))
        said[gear] = p.check_errors
        box = p.box
    assert said["P"] == said["X"] == () and len(said["W"]) == 1 and "clash: 50 mm apart" in said["W"][0]
    m = ap.mesh_plan(box, "P", "W", read_frames=read(box))
    assert m.mate is not None and not any("clash" in w for w in m.warnings)


def test_a_place_says_the_clash_it_makes_in_its_summary_and_the_near_mesh_as_a_warning():
    box = ap.place_plan(ap.new_box(clashing(("P", "X", "W"), ""), LAYOUT), "P", part("P")).box
    box = ap.place_plan(box, "X", part("X")).box
    w = ap.place_plan(box, "W", part("W"), phase_to="P")
    assert w.check_errors and w.summary.endswith(w.check_errors[0])
    assert "The checks say (said, not refused: a gear placed to mesh but off its distance" in w.summary
    assert w.warnings == ("P and W sit where they would mesh: list them on Meshes, or move one.",)


@pytest.mark.parametrize("frames, said", [
    (lambda box: {"gear1": box.placement("P").frame}, r"leave out W \(gear2\)"),
    (lambda box: {"P": box.placement("P").frame, "W": box.placement("W").frame},
     r"name 'P', which is no component this box placed \(frames go by component handle: gear1, gear2\)"),
    (lambda box: {**read(box), "gear2": tuple(box.placement("W").frame.rotation)}, r"for W \(gear2\) is not a frame"),
    (lambda box: None, "No frames were read back"),
])
def test_the_frames_read_back_must_be_every_placed_gears_by_handle(frames, said):
    """Finding 3: read_frames was optional, a gear left out of it went unchecked, and it was keyed by gear id while
    MeshPlan.frames goes by handle."""
    box = placed_box(session_a(), W={"phase_to": "P"})
    with pytest.raises(ap.PlanRefused, match=said):
        ap.mesh_plan(box, "P", "W", read_frames=frames(box))


def test_a_gear_outside_the_mesh_that_moved_or_was_not_read_refuses_too():
    spec = session_a()
    spec = replace(spec, gears=spec.gears + (Gear("Q", "S1", "20", "spur", "external", "30", "1.5", face_width="8",
                                                  bore="5", row=4),))
    box = placed_box(spec, W={"phase_to": "P"})
    q = box.placement("Q")
    assert q.handle == "gear3"
    with pytest.raises(ap.PlanRefused, match=r"leave out Q \(gear3\)"):
        ap.mesh_plan(box, "P", "W", read_frames={k: v for k, v in read(box).items() if k != "gear3"})
    with pytest.raises(ap.PlanRefused, match="Q has moved 1 mm since it was placed"):
        ap.mesh_plan(box, "P", "W", read_frames={**read(box), "gear3": Frame(q.frame.rotation, (0.0, 1.0, 15.0))})
    m = ap.mesh_plan(box, "P", "W", read_frames=read(box))
    assert m.frames == read(box) and list(m.frames) == ["gear1", "gear2", "gear3"]


def test_the_layout_part_can_be_given_once_saved_and_not_changed_once_a_gear_is_placed():
    box = ap.new_box(session_a())
    assert box.layout_path == "" and box.is_new
    box = ap.with_layout(box, LAYOUT)
    assert box.layout_path == LAYOUT
    box = ap.with_layout(box, "C:\\Work\\Other_Layout.SLDPRT")         # nothing placed yet: still free to change
    box = ap.place_plan(box, "P", part("P")).box
    assert ap.with_layout(box, box.layout_path) == box
    with pytest.raises(ap.PlanRefused, match="already holds a layout part"):
        ap.with_layout(box, LAYOUT)
    with pytest.raises(ap.PlanRefused, match="not a Windows path"):
        ap.with_layout(ap.new_box(session_a()), "/mnt/c/Work/Box_Layout.SLDPRT")


def test_a_ring_driven_thirty_degrees_turns_its_pinion_ninety_the_same_way():
    """Finding 4: a ring as the drive gear."""
    box = placed_box(ring_session(), Pin={"phase_to": "Ring"})
    m = ap.mesh_plan(box, "Ring", "Pin", read_frames=read(box))
    t = m.turn_test
    assert (t.drive, t.drive_handle, t.start_deg, t.drive_turn_deg, t.drive_sense_measured) == (
        "Ring", "gear1", 90.0, 30.0, True)
    assert t.ratio == pytest.approx({"Ring": 1.0, "Pin": 3.0}) and t.expected_deg == pytest.approx(
        {"Ring": 30.0, "Pin": 90.0})
    (sense,) = m.senses.values()
    assert sense.same_sense and sense.meet is None and m.mesh.kind == ap.MESH_RING


def sixty_degree_bevels():
    """crossed_slant's bevel stage with S3 turned end for end: G3 and G4 meet apex to apex on shafts at 60°."""
    spec = crossed_slant()
    shafts = tuple(replace(s, axis="1, -1.732050807569, 0") if s.id == "S3" else s for s in spec.shafts)
    return replace(spec, shafts=shafts, meshes=(Mesh("G3", "G4"),))


def test_a_bevel_pair_at_sixty_degrees_is_refused_by_name_as_the_plan_names_it():
    """Finding 4: PLAN-MCP M2 names a 60° bevel pair."""
    spec = sixty_degree_bevels()
    cuts = geometry.bevel_cuts(spec)
    assert cuts["G3"].shaft_angle == pytest.approx(60.0)
    box = ap.new_box(replace(spec, meshes=()), LAYOUT)
    for gear in ("G3", "G4"):
        box = ap.place_plan(box, gear, part(gear), made_for=(cuts[gear].mate_teeth, cuts[gear].shaft_angle)).box
    with pytest.raises(ap.PlanRefused) as refused:
        ap.mesh_plan(box, "G3", "G4", read_frames=read(box))
    assert str(refused.value) == ("G3 and G4 are a bevel pair on shafts at 60°; the first version meshes a bevel "
                                  "pair at 90° only, and bevel pairs at other angles come later (PLAN-MCP §5: after "
                                  "the first version), so nothing is made.")
    assert box.meshes == ()


def _fixture(name):
    import json
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "csharp", "GearGenerator.Assembly.Tests",
                        "fixtures", "m2", name)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def session_a_placement(gear, at_face):
    """Use the native Session A driver's explicit placement options for the face fixtures."""
    if not at_face:
        return {}
    return dict(on_shaft={"P": "S1", "W": "S2"}[gear], at_mm=0, hold=ap.HOLD_TURNING)


def test_native_session_a_placement_fields_match_the_c_sharp_face_fixtures():
    p = ap.place_plan(ap.new_box(session_a(), LAYOUT), "P", part("P"), **session_a_placement("P", True))
    w = ap.place_plan(p.box, "W", part("W"), phase_to="P", **session_a_placement("W", True))
    for plan, name in ((p, "session_a_place_p_face"), (w, "session_a_place_w_face")):
        wire = _fixture(f"{name}.job.json")
        assert {k: v for k, v in wire.items() if k not in ("requestKey", "library", "components", "locators")} == plan.job_fields()


def test_the_job_fields_are_versioned_typed_and_the_c_sharp_fixtures_own():
    """Finding 5: senses carry §2.3's {sameSense, axisA, axisB, originA, originB, meet}; the job fields come from the
    plan itself, and are what the C# assembly fixtures were written from."""
    p = ap.place_plan(ap.new_box(session_a(), LAYOUT), "P", part("P"))
    w = ap.place_plan(p.box, "W", part("W"), phase_to="P")
    m = ap.mesh_plan(w.box, "P", "W", read_frames=read(w.box))
    for plan, name in ((p, "session_a_place_p"), (w, "session_a_place_w"), (m, "session_a_mesh")):
        fields = plan.job_fields()
        assert fields["schema"] == plan.schema == 1
        wire = _fixture(f"{name}.job.json")
        assert {k: v for k, v in wire.items() if k not in ("requestKey", "library", "components", "locators")} == fields
    assert m.job_fields()["senses"] == {"P meshes W": {
        "sameSense": False, "axisA": [0.0, 0.0, 1.0], "axisB": [0.0, 0.0, 1.0], "originA": [0.0, 0.0, 0.0],
        "originB": [60.0, 0.0, 0.0], "meet": None}}


def test_a_ninety_degree_bevel_pairs_sense_says_its_axes_meet():
    a, plan = whole(*_with_meshes(FIXTURES["bevel reducer"]))
    _, _, meshes = step_by_step(a, plan)
    bevel = next(m for m in meshes if m.mesh.kind == ap.MESH_BEVEL)
    (sense,) = bevel.senses.values()
    assert sense.meet is True and sense.axis_a == (1.0, 0.0, 0.0) and sense.axis_b == (0.0, 0.0, 1.0)
    assert sense.origin_a == sense.origin_b == (0.0, 0.0, 60.0)


def point_box():
    spec = session_a()
    return ap.new_box(replace(spec, gears=spec.gears + (Gear("X", "", "", "spur", "external", "20", "1.5",
                                                             face_width="10", bore="5", row=4),)), LAYOUT)


def test_a_gear_placed_at_a_point_gets_an_axis_of_its_own_and_is_held_fixed():
    box = ap.place_plan(point_box(), "P", part("P")).box
    x = ap.place_plan(box, "X", part("X"), hold=ap.HOLD_FIXED, at_point=(0, -60, 5), axis="Z-", turn_deg=4)
    shaft = x.box.spec.shaft("X-point")
    assert (shaft.x, shaft.y, shaft.z, shaft.axis, shaft.role, shaft.notes, shaft.row) == (
        "0.0", "-60.0", "5.0", "Z-", "fixed", ap.POINT_SHAFT_NOTE, 4)
    assert x.box.spec.gear("X").shaft == "X-point" and x.box.spec.gear("X").at == "0"
    pl = x.placement
    assert (pl.handle, pl.shaft, pl.role, pl.point) == ("gear3", "X-point", ap.ROLE_FIXED, (0.0, -60.0, 5.0))
    assert pl.frame.at == pytest.approx((0.0, -60.0, 10.0)) and ap._axis_of(pl.frame) == (0.0, 0.0, -1.0)
    assert x.ops == (AddComponent("gear3", part("X"), pl.frame.at), Place("gear3", pl.frame.rotation, pl.frame.at),
                     Fix("gear3"), Rebuild())
    assert x.mates == () and x.problems() == [] and x.check_errors == ()
    assert x.summary.startswith("X at (0, -60, 5) mm on an axis of its own as gear3, fixed, turned 4°")
    v = ap.place_plan(box, "X", part("X"), hold=ap.HOLD_FIXED, at_point=[10, -60, 5], axis=[0, 0.6, 0.8])
    assert v.box.spec.shaft("X-point").axis == "0.0, 0.6, 0.8"
    assert ap._axis_of(v.placement.frame) == pytest.approx((0.0, 0.6, 0.8), abs=1e-12)
    with pytest.raises(ap.PlanRefused, match="X is held fixed, so a gear mate to it would hold its partner still"):
        ap.mesh_plan(x.box, "P", "X", read_frames=read(x.box))


def test_a_gear_placed_at_a_point_that_clashes_says_so():
    box = placed_box(session_a(), W={"phase_to": "P"})
    box = replace(box, spec=point_box().spec)
    x = ap.place_plan(box, "X", part("X"), hold=ap.HOLD_FIXED, at_point=(60, 50, 5), axis="Z+")
    assert len(x.check_errors) == 1 and "W and X clash: 50 mm apart" in x.check_errors[0]


def test_the_first_gear_placed_at_a_point_makes_the_assembly():
    x = ap.place_plan(point_box(), "X", part("X"), hold=ap.HOLD_FIXED, at_point=(0, -60, 5), axis="Z+")
    assert x.job == ap.JOB_ASSEMBLY_BUILD and x.build_plan().check() == [] and x.problems() == []
    assert [type(op).__name__ for op in x.ops] == ["NewAssembly", "AddComponent", "Place", "Fix", "AddComponent",
                                                   "Place", "Fix", "Rebuild"]


@pytest.mark.parametrize("kw, said", [
    (dict(at_point=(0, -60, 5), axis="Z+"), r"refuses a concentric mate between two axes \(findings\."
                                             r"AXIS_CONCENTRIC_REFUSED\), so it cannot be held turning there: hold it "
                                             "fixed, or place it on a shaft"),
    (dict(at_point=(0, -60, 5), hold="fixed"), "give both atMm \\[x, y, z\\] and axis"),
    (dict(axis="Z+", hold="fixed"), "give both atMm \\[x, y, z\\] and axis"),
    (dict(at_point=(0, -60, 5), axis="Z+", hold="fixed", on_shaft="S1"), "given a shaft and a point"),
    (dict(at_point=(0, -60, 5), axis="Z+", hold="fixed", at_mm=3), "given a shaft and a point"),
    (dict(at_point=(0, -60), axis="Z+", hold="fixed"), "a point is three numbers"),
    (dict(at_point=(0, float("inf"), 5), axis="Z+", hold="fixed"), "not a finite number"),
    (dict(at_point=(0, -60, 5), axis="W+", hold="fixed"), "X's axis: An axis must be Z\\+"),
    (dict(at_point=(0, -60, 5), axis=(0, 0, 0), hold="fixed"), "has no length"),
    (dict(at_point=(0, -60, 5), axis=(0, 1), hold="fixed"), "an axis is Z\\+, Z-, X\\+, X-, Y\\+, Y- or three numbers"),
])
def test_a_placement_at_a_point_that_cannot_be_planned_is_refused(kw, said):
    assert findings.AXIS_CONCENTRIC_REFUSED is True                 # the desktop finding the turning refusal cites
    with pytest.raises(ap.PlanRefused, match=said):
        ap.place_plan(point_box(), "X", part("X"), **kw)


def test_a_point_shaft_never_takes_a_name_the_box_has():
    box = point_box()
    box = replace(box, spec=replace(box.spec, shafts=box.spec.shafts + (Shaft("X-point", "", "0", "0", "0", "Z+"),)))
    with pytest.raises(ap.PlanRefused, match="The box has a shaft X-point already"):
        ap.place_plan(box, "X", part("X"), hold=ap.HOLD_FIXED, at_point=(0, -60, 5), axis="Z+")


def test_the_motion_modules_swbuild_annotations_resolve_for_a_type_checker():
    """Finding 6: the swbuild types motion annotates with are named under TYPE_CHECKING, and resolve in swbuild's
    namespace (motion still imports no swbuild at run time: the test above)."""
    import typing
    for fn in (motion.mate_ref, motion.modes_plan, motion.mesh_links, motion.lock_links, motion.carrier_links):
        typing.get_type_hints(fn, localns=vars(swbuild))
    source = open(motion.__file__, encoding="utf-8").read()
    assert "if TYPE_CHECKING:" in source and "from ..swbuild import CarrierLink, LockLink, MateRef" in source


# -- the M2/M3 final review's finding (/tmp/gear-m1-m23final.log): a train turned by hand ------------------------------


def spin(frame, turn_deg):
    """``frame`` turned ``turn_deg`` about the gear's own +Z: ``R · rot_z(δ)``, the origin where it was."""
    c, s = math.cos(math.radians(turn_deg)), math.sin(math.radians(turn_deg))
    r, rz = frame.rotation, (c, -s, 0.0, s, c, 0.0, 0.0, 0.0, 1.0)
    return Frame(tuple(sum(r[i * 3 + k] * rz[k * 3 + j] for k in range(3)) for i in range(3) for j in range(3)),
                 frame.at)


def turned(box, **turns):
    """``read(box)`` with each named gear turned so many degrees about its own axis."""
    frames = read(box)
    for gear, deg in turns.items():
        p = box.placement(gear)
        frames[p.handle] = spin(p.frame, deg)
    return frames


def three_in_a_row():
    """Session A with X (20 teeth) on S3, 60 mm from W along +Y: P–W, then W–X. W's pitch is 6°, X's 18°."""
    spec = session_a()
    return replace(spec, shafts=spec.shafts + (Shaft("S3", "", "60", "60", "0", "Z+", row=4),),
                   gears=spec.gears + (Gear("X", "S3", "5", "spur", "external", "20", "1.5", face_width="10", bore="5",
                                            row=4),))


def meshed_p_w():
    box = placed_box(three_in_a_row(), order=["P", "W", "X"], W={"phase_to": "P"}, X={"phase_to": "W"})
    return ap.mesh_plan(box, "P", "W", read_frames=read(box)).box


def test_a_meshed_pair_turned_by_hand_meshes_on_at_the_turns_read():
    """The finding: P–W turned by hand as its gear mate turns them (P +30°, W −10°) left W–X refused for good ("P has
    been turned … place it again", and nothing unplaces a gear). Now the turns are taken: X, which nothing turned, is
    out of step with W by W's −10° (X's wanted turn moved 3 × 10° = 30°, 12° of an 18° pitch), and the sentence says
    the turn that brings it back; X turned so, the mesh is made at the turns read."""
    box = meshed_p_w()
    with pytest.raises(ap.PlanRefused) as refused:
        ap.mesh_plan(box, "W", "X", read_frames=turned(box, P=30, W=-10))
    assert str(refused.value) == (
        "X is turned 6° (of its 18° pitch) away from where its teeth sit in W's spaces, so a gear mate would hold "
        "them clashing and nothing is made; turn X −6° about its own axis in SolidWorks (no gear mate holds it yet), "
        "read the assembly and mesh again.")
    frames = turned(box, P=30, W=-10, X=-6)
    m = ap.mesh_plan(box, "W", "X", read_frames=frames)
    assert m.mate is not None and m.frames == frames                 # the job carries the frames as read
    assert m.job_fields()["frames"] == {h: ap.frame_data(f) for h, f in frames.items()}
    after = {p.gear: p for p in m.box.placements}
    for gear, deg in (("P", 30), ("W", -10), ("X", -6)):
        was = box.placement(gear)
        assert after[gear].turn_deg == pytest.approx(math.degrees(ap._wrap_pi(was.theta + math.radians(deg))))
        assert after[gear].turn_from == was.turn_from
        assert max(abs(x - y) for x, y in zip(after[gear].frame.rotation, frames[was.handle].rotation)) < 1e-12
    assert ap._read_back(m.box, frames) == ("", {"P": 0.0, "W": 0.0, "X": 0.0})    # the box now holds the turns
    t = m.turn_test
    assert (t.drive, t.start_deg) == ("W", pytest.approx(ap._drive_angle(frames["gear2"])))
    assert t.expected_deg == pytest.approx({g: t.ratio[g] * t.drive_turn_deg for g in ("P", "W", "X")})


@pytest.mark.parametrize("p, w", [(30, -10), (30 + 360, -130), (30, -130), (30, 110), (-725, 725 / 3 - 720)])
def test_a_train_turned_together_is_taken_whatever_whole_turns_it_made(p, w):
    """P read at 30° may have turned 390° or 750°, which turn W −130° or −250° (110°): a frame cannot tell them
    apart, and each is a turn of the train."""
    box = meshed_p_w()
    moved, turns = ap._read_back(box, turned(box, P=p, W=w))
    assert moved == "" and math.degrees(turns["P"]) == pytest.approx(ap._wrap_pi(math.radians(p)) * 180 / math.pi)


@pytest.mark.parametrize("p, w", [(30, -4), (30, -16), (0, 6), (0, 20), (30, 10), (30, -10.01)])
def test_a_gear_of_a_train_turned_on_its_own_is_refused_even_by_a_whole_tooth(p, w):
    """No independent turn is taken: W one tooth (6°) off its train's turn still has its teeth in P's spaces, so the
    phase check alone would pass it, but no turn of the train puts it there (P 20 : W 60 lets W be off by 20 teeth
    only, a third of a turn). Nor 0.01° past the tolerance."""
    box = meshed_p_w()
    with pytest.raises(ap.PlanRefused, match="which no turn of their train gives: one of them was turned on its own"):
        ap.mesh_plan(box, "W", "X", read_frames=turned(box, P=p, W=w, X=-6))


def test_a_gear_and_the_gear_locked_to_it_turn_as_one():
    spec = three_in_a_row()
    spec = replace(spec, gears=spec.gears + (Gear("Q", "S1", "20", "spur", "external", "30", "1.5", face_width="8",
                                                  bore="5", row=5),))
    box = placed_box(spec, order=["P", "W", "X", "Q"], W={"phase_to": "P"}, X={"phase_to": "W"})
    assert box.placement("Q").role == ap.ROLE_LOCK
    box = ap.mesh_plan(box, "P", "W", read_frames=read(box)).box
    assert ap._read_back(box, turned(box, P=30, W=-10, Q=30))[0] == ""
    assert ap._read_back(box, turned(box, Q=12))[0].startswith("Q has turned 12° and P 0° about their axes")
    assert ap._read_back(box, turned(box, P=360 + 30, W=-130, Q=30))[0] == ""
    with pytest.raises(ap.PlanRefused, match="Q has turned 0° and P 30°"):
        ap.mesh_plan(box, "W", "X", read_frames=turned(box, P=30, W=-10, X=-6))


def test_a_fixed_gear_turned_is_refused():
    box = placed_box(three_in_a_row(), order=["P", "W", "X"], W={"phase_to": "P"}, X={"hold": ap.HOLD_FIXED})
    with pytest.raises(ap.PlanRefused, match="X is held fixed and has turned 5° about its axis since it was placed"):
        ap.mesh_plan(box, "P", "W", read_frames=turned(box, X=5))


def test_a_gear_turned_a_whole_tooth_before_it_is_meshed_is_in_step_and_otherwise_told_how_far():
    box = placed_box(three_in_a_row(), order=["P", "W", "X"], W={"phase_to": "P"}, X={"phase_to": "W"})
    assert ap.mesh_plan(box, "P", "W", read_frames=turned(box, W=6)).mate is not None       # one of W's 6° pitches
    with pytest.raises(ap.PlanRefused, match=r"W is turned 2°.*turn W −2° about its own axis in SolidWorks \(no gear "
                                             r"mate holds it yet\)"):
        ap.mesh_plan(box, "P", "W", read_frames=turned(box, W=2))


def test_the_turn_offered_to_the_gear_no_mate_holds_brings_it_into_step():
    """X–W, X first: W's train is held by P–W's gear mate and X is held by none, so the sentence turns X, by the
    mesh's own relation (X turned t moves W's wanted turn by −z_X/z_W·t)."""
    box = meshed_p_w()
    frames = turned(box, P=30, W=-10)
    with pytest.raises(ap.PlanRefused) as refused:
        ap.mesh_plan(box, "X", "W", read_frames=frames)
    said = str(refused.value)
    assert said.startswith("W is turned ") and "about its own axis in SolidWorks (no gear mate holds it yet)" in said
    turn = said.split("turn X ")[1].split("°")[0].replace("−", "-")
    assert ap.mesh_plan(box, "X", "W", read_frames=turned(box, P=30, W=-10, X=float(turn))).mate is not None


def test_a_loop_out_of_step_says_no_turn_by_hand_mends_it():
    box = ap.new_box(replace(two_pairs(), meshes=()), LAYOUT)
    for gear, kw in (("G1", {}), ("G2", {"phase_to": "G1"}), ("G4", {}), ("G5", {"turn_deg": 4.5})):
        box = ap.place_plan(box, gear, part(gear), **kw).box
    box = ap.mesh_plan(box, "G1", "G2", read_frames=read(box)).box
    with pytest.raises(ap.PlanRefused, match="G4 and G5 already turn together through the gear mates made, so no turn "
                                             "by hand brings their teeth into step"):
        ap.mesh_plan(box, "G4", "G5", read_frames=read(box))


@pytest.mark.parametrize("name", ["session A", "ring", "Reducer_12to1", "Risky_Placements", "Arc_Move",
                                  "bevel reducer", "two pairs on two shafts"])
def test_every_train_of_a_gearbox_turned_together_is_taken_and_one_gear_off_its_train_is_not(name):
    """Every mated train of the fixtures, turned 1234.5° of its first gear (each gear k times that about its own
    axis, k exact), reads as a turn of the box; one gear then turned 0.37 of its pitch more is refused."""
    a, plan = whole(*_with_meshes(FIXTURES[name]))
    box, _, _ = step_by_step(a, plan)
    trains, seen = [], set()
    for p in box.placements:
        if p.gear not in seen and p.role != ap.ROLE_FIXED:
            ratio = ap._train(box, p.gear)
            seen.update(ratio)
            trains.append(ratio)
    degs = {g: float(k) * 1234.5 for ratio in trains for g, k in ratio.items()}
    moved, turns = ap._read_back(box, turned(box, **degs))
    assert moved == "" and set(turns) == {p.gear for p in box.placements}
    longest = max(trains, key=len)
    assert len(longest) >= 2
    last = [p.gear for p in box.placements if p.gear in longest][-1]
    teeth = int(box.spec.gear(last).teeth)
    moved, _ = ap._read_back(box, turned(box, **{**degs, last: degs[last] + 0.37 * 360.0 / teeth}))
    assert "which no turn of their train gives" in moved


def test_a_train_too_finely_divided_to_tell_is_refused_unless_it_did_not_turn():
    """A ratio whose 2π/q is within four tolerances cannot tell the whole turns of the fastest gear apart: refused
    once turned, never guessed; taken when nothing turned."""
    box = meshed_p_w()
    box = replace(box, meshes=tuple(replace(m, ratio=(400_001, 400_000)) for m in box.meshes))
    assert ap._read_back(box, read(box)) == ("", {"P": 0.0, "W": 0.0, "X": 0.0})
    moved, _ = ap._read_back(box, turned(box, P=30, W=-30))
    assert "cannot tell whether the train turned together" in moved


def test_whole_turn_congruences_join_with_common_factors():
    assert ap._congruence(0, 1, 2, 3) == (2, 3)
    assert ap._congruence(2, 3, 1, 4) == (5, 12)
    assert ap._congruence(1, 4, 3, 6) == (9, 12)
    assert ap._congruence(1, 4, 2, 6) is None
