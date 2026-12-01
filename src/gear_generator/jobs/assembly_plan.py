"""One gear placed, one mesh made: the pure plans behind ``gear_place`` and ``gear_mesh`` (docs/PLAN-MCP.md §1.2,
§2.8, §3, phase M2).

The workbook builds a whole turning gearbox in one plan (``workbook.motion.motion_assembly_plan``). The gear tools
build it a step at a time, each step its own SW-Agent change: the first ``gear_place`` makes the assembly with the
layout part fixed at its origin and the gear on its shaft; each later one inserts one gear; each ``gear_mesh`` makes
one gear mate and, in the same change, runs the turn test. So this module **cuts** each step's ops from the
workbook's own planner, given just that step's gear or mesh, and never writes an op of its own: what a step sends is
exactly what the whole-gearbox plan would make for that gear or that mesh (the tests hold the two to each other).
The decisions are the workbook's too: anchor, lock or fixed (``motion.motion_plan``), where a gear goes and how far
it is turned (``workbook.geometry``, ``workbook.layout.frame``), whether a mesh works (``workbook.checks.check`` and
its fixes), which way a gear mate turns its gears (``MeshGeometry.sense``) and whether a mesh closes a loop and so
gets no gear mate (``motion_plan``'s ``unmated``).

**The first version is narrow, by the user's decision** (PLAN-MCP §1.3, §5, decision 6): parallel meshes, a pinion
in a ring included, and a bevel pair at 90°. A crossed helical pair, a bevel pair at any other angle and any other
mesh across an angle are refused by name before anything is planned, as are gears on a carrier, sliding gears,
sleeves, dogs and hubs.

**Nothing here has run on SolidWorks or through SW-Agent.** ``assembly.build`` and ``assembly.edit`` wait for
SW-Agent's assembly routes (SPEC/09 X3), and the C# library has proven none of the calls these ops lead to. Every
plan says so in ``unproven``; nothing in it is marked verified.

**No SolidWorks module is imported**, at import or at call time: not ``swbuild`` or ``swcom`` (and so never
``pythoncom``), which SW-Agent's worker alone may drive (PLAN-MCP, decisions of 2026-11-30). Where the desktop path's
rule lives in one of them, it is mirrored here and held to the original by tests: the gear mate's sense gate
(``swbuild._sense_gate`` with ``swcom.turned_refusal``), the turn of a mesh link (``motion.mesh_links``), and the
tolerances the turn test judges by (``swbuild.TRAIN_TOLERANCE``, ``POSE_TOLERANCE``).

**Which of the checks' sentences a step answers for** is decided by what the step changes, never by where a sentence
points (a workbook cell, ``Gears row 0``, or ``gear P``, which differ with where the box came from): the checks run
on the box as it stands and as the step would leave it, each with one neutral drive (:func:`_neutral`), and the step
answers for what the second says and the first does not. ``gear_mesh`` refuses on such an error; ``gear_place`` says
each one (``PlacePlan.check_errors``) and refuses none, because a gear placed to mesh but a little off its distance
shows as a clash until the mesh lists the pair, and it is ``gear_mesh`` that refuses it with the fixes (§1.5 step 8).

**What a step sends is typed and versioned.** Each plan carries ``schema`` (the job schema of ``jobs.model``) and
:meth:`MeshPlan.job_fields` / :meth:`PlacePlan.job_fields` give §2.3's fields of the job from the plan's own ops and
records (``plan``, ``senses`` as :class:`GearMateSense`, ``frames``, ``turnTest``); nothing is planned twice.

Millimetres and degrees at the boundary; ``Placement.theta`` is radians, as ``checks.Report.theta``.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .. import findings
from ..gears import base
from ..gears.base import BuildPlan, Diagnostic, Mate, NewAssembly, Rebuild, SaveAs
from ..workbook import checks, geometry, kinematics, layout, motion
from ..workbook.fixes import Fix
from ..workbook.geometry import Placed
from ..workbook.layout import Frame
from ..workbook.model import Gear, GearboxSpec, Mesh, Shaft
from ..workbook.schema import FRAME
from .model import SCHEMA
from .serialise import plan_to_data

Vec3 = Tuple[float, float, float]

HOLD_TURNING, HOLD_FIXED = "turning", "fixed"
HOLDS = (HOLD_TURNING, HOLD_FIXED)
ROLE_ANCHOR, ROLE_LOCK, ROLE_FIXED = "anchor", "lock", "fixed"
MESH_PARALLEL, MESH_RING, MESH_BEVEL = "parallel", "ring", "bevel"
JOB_ASSEMBLY_BUILD, JOB_ASSEMBLY_EDIT = "assembly.build", "assembly.edit"

MVP_BEVEL_ANGLE = 90.0          # degrees: the one shaft angle the first version meshes a bevel pair at
BEVEL_ANGLE_TOLERANCE = 1e-6    # degrees: swcom.ANGLE_SLACK
FRAME_TOLERANCE = 1e-6          # mm per origin coordinate, and per rotation entry: swbuild.POSE_TOLERANCE
TURN_TOLERANCE = 1e-5           # radians on each relation of the turn test: swbuild.TRAIN_TOLERANCE
PHASE_TOLERANCE = 0.01          # of a pitch: a tooth this far from its space is out of phase (geometry.phases)
SPACING_TOLERANCE = 1e-12       # a component of a unit vector this near 0 is 0 (geometry.CARDINAL_SNAP)

TURN_DISCRIMINATION_DEG = 1.0  # minimum separation of the expected pose from rest and from reverse
TURN_TEST_DEG = 30.0            # PLAN-MCP §2.8 step 3, the demonstration's 90° -> 120°
TURN_TEST_GLOBAL = "Turn Test Drive"
# The angles a drive mate's value has been seen at: tier 8 drove 10° -> 40° (p8_motion.DRIVE_FROM, DRIVE_TO), the
# demonstration and tier 9 90° -> 120° (findings.DEMONSTRATION_DRIVE_HOLDS; p9_turned.DRIVE_FROM, DRIVE_TO). A drive
# whose start or end falls outside is not planned: an angle mate near 0° or 180° is not a drive anyone has measured.
DRIVE_SEEN_DEG = (10.0, 120.0)
DRIVE_MEASURED_START_DEG = 90.0     # the demonstration's start, with the driven gear at its built phase (θ = 0)
GEAR_TOP_PLANE = "plane2"           # a gear part's Top plane, by tree order (swcom._component_ref)
LAYOUT_RIGHT_PLANE = f"{layout.LAYOUT_HANDLE}:plane3"

# swbuild's and swcom's sense-gate findings and routes, mirrored (no SolidWorks module is imported here); a test
# holds each to its original.
SENSE_FINDINGS = (("GEAR_MATE_SENSE_READ_BACK", "(Reverse == entities parallel) == internal"),
                  ("GEAR_MATE_READ_BACK_TELLS_SENSE", True))
SENSE_REMAKE_FINDINGS = (("GEAR_MATE_CHECK_AND_REMAKE_HOLDS", True), ("MATE_DELETE_ROUTE", "Select2 then EditDelete()"),
                         ("MATE_RENAME_ROUTE", "IFeature.Name put"))
SENSE_ROUTES = ("(Reverse == entities parallel) == internal",)
TURNED_SENSE_ROUTES = ("entity senses",)
TURNED_SENSE_FINDING = "TURNED_GEAR_MATE_SENSE_READ_BACK"
TURNED_ANGLES_FINDING = "TURNED_GEAR_MATE_SENSE_ANGLES"
TURNED_SKEW_ANGLES_FINDING = "TURNED_GEAR_MATE_SENSE_ANGLES_SKEW"
PARALLEL_TOLERANCE = 1e-9
MEET_TOLERANCE = 0.005
ANGLE_SLACK = 1e-6

LATER = "PLAN-MCP §5: after the first version"
NOT_RUN = ("Planned on Linux only: this change has not been run through SW-Agent or on SolidWorks, and the C# "
           "library has proven none of its calls.")
NEEDS_X3_BUILD = "SW-Agent has no route that creates an assembly yet (SPEC/09 X3), so this change cannot be sent."
NEEDS_X3_EDIT = "SW-Agent has no route that edits an open assembly yet (SPEC/09 X3), so this change cannot be sent."

NOTHING_TO_SEND = ("This mesh closes a loop: the gear mates already made turn its gears at its ratio, so it makes no "
                   "change and no job is sent.")

# A gear placed at a point (gear_place's atMm [x, y, z] with axis) rides a shaft of its own, added to the box's rows
# so the checks see it; the layout part has no axis for it, so it is held fixed (see place_plan).
POINT_SHAFT_SUFFIX = "-point"
POINT_SHAFT_NOTE = "gear_place at a point"

_WINDOWS_PATH = re.compile(r"^(?:[A-Za-z]:\\|\\\\[^\\]+\\[^\\]+\\)")
_CLUTCH_KINDS = ("sleeve", "dog", "hub")


class PlanRefused(ValueError):
    """Nothing is planned: ``str(exc)`` is the whole sentence. ``sentences`` holds every sentence of the checks
    behind it (without the ``Meshes row N:`` locator) and ``fixes`` the checks' fixes, which are offered, never
    applied."""

    def __init__(self, message: str, sentences: Sequence[str] = (), fixes: Sequence[Fix] = ()):
        super().__init__(message)
        self.sentences = tuple(sentences)
        self.fixes = tuple(fixes)


# -- the box ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Placement:
    """One gear as it was placed: its component ``handle`` (``gear<k>``, k its 1-based position in the box's gear
    rows, as the workbook's planner names it), its ``shaft``, ``hold`` and ``role`` (the shaft's ``anchor``, a gear
    ``lock``-ed to ``anchor``, or ``fixed``), its turn ``theta`` in radians (``turn_deg`` in degrees) and where that
    came from (``turn_from``: ``"turnDeg"``, ``"phaseTo <gear>"`` or ``"default"``), the ``frame`` it was put on, the
    saved ``part_path`` inserted, and for a bevel gear ``made_for``: the mate's teeth and the shaft angle in degrees
    its part was cut for. ``point``: for a gear placed at a point (mm, the middle of its face), that point; its
    ``shaft`` is then the one of its own the box added (``<gear>-point``). None for a gear placed on a shaft.

    A mesh made on frames that read a gear turned about its own axis (``mesh_plan``) leaves it, in the box after,
    with ``theta``, ``turn_deg`` and ``frame`` at that turn, which later read-backs are held to; ``turn_from`` keeps
    where the turn it was placed at came from."""

    gear: str
    handle: str
    shaft: str
    hold: str
    role: str
    theta: float
    turn_deg: float
    turn_from: str
    frame: Frame
    part_path: str
    anchor: str = ""
    made_for: Optional[Tuple[int, float]] = None
    point: Optional[Vec3] = None


@dataclass(frozen=True)
class MeshRecord:
    """One mesh as it was made: ``name`` (``"A meshes B"``), ``kind`` (:data:`MESH_PARALLEL`, :data:`MESH_RING`,
    :data:`MESH_BEVEL`), ``sense`` ``c`` in ``z_a·ω_a + c·z_b·ω_b = 0`` (``MeshGeometry.sense``), ``same`` the flag
    the C# rule H reads (``c == −1``: ``gearbox.mate_senses``' identity), ``ratio`` ``(z_a, z_b)``, ``mated`` False
    when the mesh closed a loop and so got no gear mate, and ``row`` its Meshes row in the box."""

    a: str
    b: str
    name: str
    kind: str
    sense: int
    same: bool
    ratio: Tuple[int, int]
    mated: bool
    row: int


@dataclass(frozen=True)
class AssemblyBox:
    """What M2's tools plan against: the gearbox as rows (``spec``: the shafts, the gear rows, the meshes listed so
    far), the saved layout part, and what has been placed and meshed, in order. Frozen: a plan returns the box as it
    is after its change, which the caller keeps only once SW-Agent says the change was made."""

    spec: GearboxSpec
    layout_path: str = ""
    placements: Tuple[Placement, ...] = ()
    meshes: Tuple[MeshRecord, ...] = ()

    @property
    def is_new(self) -> bool:
        """No gear is placed yet, so the next placement makes the assembly."""
        return not self.placements

    def placement(self, gear: str) -> Optional[Placement]:
        return next((p for p in self.placements if p.gear == gear), None)

    def handle_of(self) -> Dict[str, str]:
        """Each placed gear's component handle, by gear id."""
        return {p.gear: p.handle for p in self.placements}


def new_box(spec: GearboxSpec, layout_path: str = "") -> AssemblyBox:
    """An empty box over ``spec``, refusing by name what the first version does not place (a carrier, a sliding
    gear, a sleeve, dog or hub) and ids that are blank or given twice. ``layout_path``, the saved layout part, may
    follow later (:func:`with_layout`)."""
    ids = [s.id for s in spec.shafts]
    for what, names in (("shaft", ids), ("gear", [g.id for g in spec.gears])):
        blank = [n for n in names if not str(n).strip()]
        if blank:
            raise PlanRefused(f"A {what} has no id; every {what} in the box needs one.")
        twice = sorted({n for n in names if names.count(n) > 1})
        if twice:
            raise PlanRefused(f"The {what} id {twice[0]} is given twice; each {what} in the box needs its own.")
    for shaft in spec.shafts:
        if shaft.mount() != FRAME:
            raise PlanRefused(f"{shaft.id} rides {shaft.mount()}: gears on a carrier come later ({LATER}).")
    for gear in spec.gears:
        if gear.kind_word() in _CLUTCH_KINDS:
            raise PlanRefused(f"{gear.id} is a {gear.kind_word()}: sleeves, dogs and hubs come later ({LATER}).")
        if gear.slides.strip():
            raise PlanRefused(f"{gear.id} slides along its shaft: sliding gears and modes come later ({LATER}).")
    if layout_path:
        _check_path(layout_path, "The layout part")
    return AssemblyBox(spec, layout_path)


def with_layout(box: AssemblyBox, layout_path: str) -> AssemblyBox:
    """The box once its layout part is saved (``gear_save`` with ``frame``)."""
    _check_path(layout_path, "The layout part")
    if box.placements and layout_path != box.layout_path:
        raise PlanRefused("The assembly already holds a layout part, so another cannot be given.")
    return replace(box, layout_path=layout_path)


def layout_part_plan(spec: GearboxSpec) -> BuildPlan:
    """``gear_assembly new``'s part: the layout part with one axis per shaft (``layout.layout_plan`` over
    ``layout.shaft_layouts``), made from the default template, its ``SaveAs`` dropped (a job never saves)."""
    new_box(spec)
    try:
        plan = layout.layout_plan(layout.shaft_layouts(spec), "", "")
    except ValueError as exc:
        raise PlanRefused(str(exc)) from None
    return replace(plan, ops=_without_save(plan.ops), path="")


# -- gear_place --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PlacePlan:
    """One ``gear_place`` change: its ``job`` (``assembly.build`` for the first gear, which makes the assembly and
    fixes the layout part in it; ``assembly.edit`` after), its ``ops`` (cut from ``motion_assembly_plan``; no
    ``SaveAs``), the components it refers to that already exist (``bound``, handle -> gear id or ``"layout"``),
    those it ``creates``, each created component's ``frames`` to read back, the ``mates`` it makes, the new
    ``placement`` and the ``box`` after the change. ``check_errors``: what the checks call an error once this gear
    is placed that they did not before (a clash, a gear reaching a ring's teeth), each a sentence; said, never
    refused here (the module's docstring says why). ``warnings`` likewise for the checks' new warnings."""

    job: str
    ops: Tuple[base.Op, ...]
    placement: Placement
    box: AssemblyBox
    mates: Tuple[motion.MatePlan, ...]
    bound: Mapping[str, str]
    creates: Tuple[str, ...]
    frames: Mapping[str, Frame]
    summary: str
    warnings: Tuple[str, ...] = ()
    unproven: Tuple[str, ...] = ()
    check_errors: Tuple[str, ...] = ()
    schema: int = SCHEMA

    def build_plan(self) -> BuildPlan:
        return BuildPlan(layout.ASSEMBLY_KIND, "", tuple(self.ops))

    def problems(self) -> List[str]:
        return _problems(self.job, self.ops, self.bound)

    def job_fields(self) -> Dict[str, Any]:
        """§2.3's fields of this change's job, as plain JSON values: ``schema``, ``job``, ``plan`` (the ops, as
        ``jobs.serialise`` writes them), ``senses`` (none: a placement makes no gear mate) and ``frames`` (each
        created component's, to read back after its put). The caller adds ``requestKey``, the components an
        earlier change named and ``locators``."""
        return {"schema": self.schema, "job": self.job, "plan": plan_to_data(self.build_plan()), "senses": {},
                "frames": {h: frame_data(f) for h, f in self.frames.items()}}


def place_plan(box: AssemblyBox, gear: str, part_path: str, *, hold: str = HOLD_TURNING,
               turn_deg: Optional[float] = None, phase_to: Optional[str] = None,
               made_for: Optional[Tuple[int, float]] = None, on_shaft: Optional[str] = None,
               at_mm: Optional[float] = None, at_point: Optional[Sequence[float]] = None,
               axis: Optional[object] = None) -> PlacePlan:
    """The change that puts ``gear`` on its shaft, or at a point (PLAN-MCP §1.2 ``gear_place``).

    ``on_shaft`` and ``at_mm`` set the gear row's Shaft and At first (At: mm along the shaft from its point to the
    middle of the face, a bevel gear's pitch apex), else the row's own are used. Or ``at_point`` (x, y, z mm: the
    middle of the face, a bevel gear's pitch apex) with ``axis`` (``"Z+"`` … or three numbers): the gear gets a shaft
    of its own there, added to the box's rows, and must be held ``"fixed"`` — the layout part holds an axis per
    shaft of ``gear_assembly`` only, and SolidWorks refuses a concentric mate between two axes
    (``findings.AXIS_CONCENTRIC_REFUSED``), so nothing the desktop path has shown would hold it turning there; held
    fixed it is the desktop path's still gear (inserted, placed, fixed). ``part_path``: the saved part (F4).
    ``hold`` ``"turning"``: the first turning gear on a shaft is its anchor (its Gear Axis on ``"<Shaft> Axis"``,
    its origin on or at a distance from the layout's plane), a later one is locked to the anchor; ``"fixed"``: placed
    and fixed. ``turn_deg``, or ``phase_to`` a gear already placed (its teeth then sit in this gear's spaces), or
    neither (0). ``made_for`` is required for a bevel gear and refused on any other. Raises :class:`PlanRefused`."""
    if hold not in HOLDS:
        raise PlanRefused(f"hold is {hold!r}; a gear is held \"turning\" or \"fixed\".")
    if turn_deg is not None and phase_to is not None:
        raise PlanRefused(f"{gear} is given both a turn and a gear to phase to; give one.")
    if not box.layout_path:
        raise PlanRefused("The layout part is not saved yet, so no gear can be placed: save it first (F4: a "
                          "component must be a saved file).")
    _check_path(part_path, f"{gear}'s part")
    row = _gear_row(box, gear)
    if box.placement(gear) is not None:
        raise PlanRefused(f"{gear} is placed already, as {box.placement(gear).handle}.")
    before = box
    changes = {}
    point: Optional[Vec3] = None
    spec = box.spec
    if at_point is not None or axis is not None:
        point, own = _point_shaft(box, gear, hold, at_point, axis, on_shaft, at_mm)
        spec = replace(spec, shafts=spec.shafts + (own,))
        changes = {"shaft": own.id, "at": "0"}
    if on_shaft is not None:
        changes["shaft"] = str(on_shaft)
    if at_mm is not None:
        changes["at"] = _number_text(at_mm, f"{gear}'s atMm")
    if changes:
        row = replace(row, **changes)
        spec = replace(spec, gears=tuple(row if g.id == gear else g for g in spec.gears))
    if spec is not box.spec:
        box = replace(box, spec=spec)
    shaft = spec.shaft(row.shaft) if row.shaft else None
    if shaft is None:
        raise PlanRefused(f"{gear} is on no shaft of the box ({row.shaft!r}); place it on one of "
                          f"{', '.join(s.id for s in spec.shafts) or 'none yet'}.")
    if hold == HOLD_TURNING:
        why = motion.motion_reason()
        if why:
            raise PlanRefused(f"{gear} cannot be placed to turn: {why}")
    bevel = row.kind_word() == "bevel"
    made_for = _made_for(gear, bevel, made_for)
    placed = _placed(box, row, made_for)
    others = [p for p in box.placements if p.shaft == shaft.id]
    if any(p.hold != hold for p in others):
        raise PlanRefused(f"{shaft.id}'s gears are held {others[0].hold}, so {gear} on it is held {others[0].hold} "
                          f"too: a shaft's gears turn together or are all fixed.")

    if phase_to is not None:
        theta, turn_from = _phase(box, placed, phase_to), f"phaseTo {phase_to}"
    elif turn_deg is not None:
        theta, turn_from = math.radians(_finite(turn_deg, f"{gear}'s turnDeg")), "turnDeg"
    else:
        theta, turn_from = 0.0, "default"
    try:
        frame = layout.frame(placed, theta)
    except ValueError as exc:
        raise PlanRefused(str(exc)) from None

    handle = f"{layout.GEAR_HANDLE}{[g.id for g in spec.gears].index(gear) + 1}"
    taken = next((p for p in box.placements if p.handle == handle), None)
    if taken is not None:
        raise PlanRefused(f"{gear}'s component would be {handle}, which {taken.gear} already is: the box's gear rows "
                          "were reordered or removed after a gear was placed, so nothing is made.")
    anchor = next((p for p in others if p.role == ROLE_ANCHOR), None)
    mates, fixed = _shaft_mates(box, shaft, row, placed, frame, hold, anchor)
    role = ROLE_FIXED if hold == HOLD_FIXED else (ROLE_LOCK if anchor is not None else ROLE_ANCHOR)
    handle_of = {gear: handle}
    if anchor is not None:
        handle_of[anchor.gear] = anchor.handle
    try:
        whole = motion.motion_assembly_plan(box.layout_path, [(handle, part_path, frame)], handle_of,
                                            motion.MotionPlan(mates=mates, fixed=fixed), "", "")
    except ValueError as exc:
        raise PlanRefused(str(exc)) from None
    first = box.is_new
    ops = _without_save(whole.ops)
    if not first:
        ops = tuple(op for op in ops if not isinstance(op, NewAssembly) and not _is_layout_insert(op))
    bound = {} if first else {layout.LAYOUT_HANDLE: layout.LAYOUT_HANDLE}
    if anchor is not None:
        bound[anchor.handle] = anchor.gear
    placement = Placement(gear, handle, shaft.id, hold, role, theta, math.degrees(theta), turn_from, frame,
                          part_path, anchor.gear if anchor is not None else "", made_for, point)
    after = replace(box, placements=box.placements + (placement,))
    errors, warnings, _ = _what_the_step_adds(_placed_spec(before, before.spec), _placed_spec(after, after.spec),
                                              None)
    creates = ((layout.LAYOUT_HANDLE,) if first else ()) + (handle,)
    frames = {handle: frame}
    if first:
        frames = {layout.LAYOUT_HANDLE: Frame(layout.IDENTITY, (0.0, 0.0, 0.0)), **frames}
    held = {ROLE_ANCHOR: f"turning on {shaft.id}", ROLE_LOCK: f"locked to {anchor.gear if anchor else ''}",
            ROLE_FIXED: "fixed"}[role]
    where = (f"at ({', '.join(_deg(v) for v in point)}) mm on an axis of its own" if point is not None else
             f"on {shaft.id}")
    summary = (f"{gear} {where} as {handle}, {held}, turned {_deg(math.degrees(theta))}° "
               f"({turn_from}){'; the assembly is made with the layout part fixed at its origin' if first else ''}.")
    if errors:
        summary += (" The checks say (said, not refused: a gear placed to mesh but off its distance shows so until "
                    "gear_mesh judges the pair and offers the fixes): " + " ".join(errors))
    unproven = (NOT_RUN, NEEDS_X3_BUILD if first else NEEDS_X3_EDIT)
    return PlacePlan(JOB_ASSEMBLY_BUILD if first else JOB_ASSEMBLY_EDIT, ops, placement, after, mates, bound,
                     creates, frames, summary, tuple(warnings), unproven, tuple(errors))


def _point_shaft(box: AssemblyBox, gear: str, hold: str, at_point: Optional[Sequence[float]], axis: Optional[object],
                 on_shaft: Optional[str], at_mm: Optional[float]) -> Tuple[Vec3, Shaft]:
    """``gear_place``'s point form: the point, and the shaft of the gear's own the box gains for it (its point the
    given one, its axis the given one, its Role ``fixed``), or :class:`PlanRefused`."""
    if at_point is None or axis is None:
        raise PlanRefused(f"{gear} is placed at a point with an axis: give both atMm [x, y, z] and axis.")
    if on_shaft is not None or at_mm is not None:
        raise PlanRefused(f"{gear} is given a shaft and a point; place it on a shaft (onShaft, atMm along it) or at "
                          "a point with an axis, not both.")
    if hold != HOLD_FIXED:
        raise PlanRefused(f"{gear} at a point has no shaft axis in the layout part to turn on (the layout part holds "
                          "one per shaft of gear_assembly), and SolidWorks refuses a concentric mate between two "
                          "axes (findings.AXIS_CONCENTRIC_REFUSED), so it cannot be held turning there: hold it "
                          "fixed, or place it on a shaft.")
    values = tuple(at_point) if isinstance(at_point, (list, tuple)) else ()
    if len(values) != 3:
        raise PlanRefused(f"{gear}'s point is {at_point!r}; a point is three numbers, x, y and z in mm.")
    point = tuple(_finite(v, f"{gear}'s point") + 0.0 for v in values)
    if isinstance(axis, str):
        text = axis.strip()
    elif isinstance(axis, (list, tuple)) and len(axis) == 3:
        text = ", ".join(repr(_finite(v, f"{gear}'s axis") + 0.0) for v in axis)
    else:
        raise PlanRefused(f"{gear}'s axis is {axis!r}; an axis is Z+, Z-, X+, X-, Y+, Y- or three numbers.")
    try:
        geometry.axis_vector(text)
    except ValueError as exc:
        raise PlanRefused(f"{gear}'s axis: {exc}") from None
    sid = f"{gear}{POINT_SHAFT_SUFFIX}"
    if box.spec.shaft(sid) is not None:
        raise PlanRefused(f"The box has a shaft {sid} already, so {gear} cannot be given one of its own at a point; "
                          "place it on that shaft or rename it.")
    rows = [s.row for s in box.spec.shafts if s.row]
    own = Shaft(sid, "", *(repr(v) for v in point), text, "fixed", notes=POINT_SHAFT_NOTE,
                row=max(rows) + 1 if rows else 0)
    return point, own


def _shaft_mates(box: AssemblyBox, shaft: Shaft, row: Gear, placed: Placed, frame: Frame, hold: str,
                 anchor: Optional[Placement]) -> Tuple[Tuple[motion.MatePlan, ...], Tuple[str, ...]]:
    """The mates ``motion_plan`` gives this gear on its shaft: run on the shaft alone, with the anchor already
    placed first (so the anchor stays the one the box made) and the shaft's Role ``fixed`` for a fixed hold."""
    gears: List[Gear] = []
    placed_map: Dict[str, Placed] = {}
    frames: Dict[str, Frame] = {}
    if anchor is not None:
        gears.append(_gear_row(box, anchor.gear))
        placed_map[anchor.gear] = _placed(box, gears[0], anchor.made_for)
        frames[anchor.gear] = anchor.frame
    gears.append(row)
    placed_map[row.id] = placed
    frames[row.id] = frame
    sub = replace(box.spec, shafts=(replace(shaft, role="fixed" if hold == HOLD_FIXED else ""),),
                  gears=tuple(gears), meshes=(), modes=(), sliders=())
    report = checks.Report(layout=geometry.Layout(placed=placed_map), theta={}, motion=kinematics.Motion())
    try:
        plan = motion.motion_plan(sub, report, frames)
    except ValueError as exc:
        raise PlanRefused(str(exc)) from None
    mates = tuple(m for m in plan.mates if row.id in m.gears)
    fixed = tuple(g for g in plan.fixed if g == row.id)
    if hold == HOLD_FIXED and (mates or not fixed) or hold == HOLD_TURNING and (fixed or not mates):
        raise PlanRefused(f"{row.id} is held {hold}, and the workbook's planner did not plan it so; that is a fault "
                          "in Gear Generator.")
    return mates, fixed


# -- gear_mesh ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class TurnTest:
    """The turn test of PLAN-MCP §2.8, as data the C# acts on inside the mesh's change (not ops: the drive's
    dimension is found by its value, as the probe found it, never assumed).

    ``drive`` (``drive_handle``) is turned by an angle mate between its Top plane (``drive_plane``) and the layout
    part's Right plane (``against``), named ``mate_name``, its value on the assembly global ``global_name``: from
    ``start_deg`` (the angle its frame as planned gives; the C# takes the live one) by ``step_deg``, then back,
    then the drive taken away. ``drive_turn_deg`` is the drive's turn about its own +Z that the step gives, from the
    planes' geometry; ``drive_sense_measured`` is True only where that was measured (a Z+ gear from 90°,
    ``findings.DEMONSTRATION_DRIVE_SENSE``), and elsewhere the C# judges by ``ratio`` against the drive's measured
    turn. ``gears``/``handles``: every gear joined to the drive by the box's gear mates and locks; ``ratio``: each
    one's turn about its own +Z per turn of the drive about its own; ``expected_deg``: ``ratio ·
    drive_turn_deg``. ``tolerance_rad`` on each relation, ``back_tolerance_mm`` for every frame once set back."""

    drive: str
    drive_handle: str
    drive_plane: str
    against: str
    global_name: str
    mate_name: str
    start_deg: float
    step_deg: float
    drive_turn_deg: float
    drive_sense_measured: bool
    gears: Tuple[str, ...]
    handles: Tuple[str, ...]
    ratio: Mapping[str, float]
    expected_deg: Mapping[str, float]
    tolerance_rad: float = TURN_TOLERANCE
    back_tolerance_mm: float = FRAME_TOLERANCE
    notes: Tuple[str, ...] = ()

    def to_data(self) -> Dict[str, Any]:
        """The job's ``turnTest`` (§2.3): every field but ``notes``, which are for people, in camelCase."""
        return {"drive": self.drive, "driveHandle": self.drive_handle, "drivePlane": self.drive_plane,
                "against": self.against, "globalName": self.global_name, "mateName": self.mate_name,
                "startDeg": float(self.start_deg), "stepDeg": float(self.step_deg),
                "driveTurnDeg": float(self.drive_turn_deg), "driveSenseMeasured": bool(self.drive_sense_measured),
                "gears": list(self.gears), "handles": list(self.handles),
                "ratio": {k: float(v) for k, v in self.ratio.items()},
                "expectedDeg": {k: float(v) for k, v in self.expected_deg.items()},
                "toleranceRad": float(self.tolerance_rad), "backToleranceMm": float(self.back_tolerance_mm)}


@dataclass(frozen=True)
class GearMateSense:
    """One gear mate's entry in the job's ``senses`` (§2.3; what ``swbuild._settle_sense`` takes and the C# rule H
    reads): ``same_sense`` (the mesh turns its gears the same way about their own axes, ``c == −1``), each gear's
    planned axis (its frame's third column) and origin in mm, in the gear mate's entity order, and ``meet``: for
    axes that are not parallel, whether they meet (``swcom.lines_meet``'s rule, mirrored), None for parallel ones."""

    same_sense: bool
    axis_a: Vec3
    axis_b: Vec3
    origin_a: Vec3
    origin_b: Vec3
    meet: Optional[bool]

    def to_data(self) -> Dict[str, Any]:
        return {"sameSense": bool(self.same_sense), "axisA": _floats(self.axis_a), "axisB": _floats(self.axis_b),
                "originA": _floats(self.origin_a), "originB": _floats(self.origin_b), "meet": self.meet}


def gear_mate_sense(same: bool, frame_a: Frame, frame_b: Frame) -> GearMateSense:
    """The :class:`GearMateSense` of a gear mate between gears placed on ``frame_a`` and ``frame_b``."""
    axis_a, axis_b = _axis_of(frame_a), _axis_of(frame_b)
    origin_a, origin_b = _floats3(frame_a.at), _floats3(frame_b.at)
    meet = None if _axes_parallel(axis_a, axis_b) else bool(_lines_meet(origin_a, axis_a, origin_b, axis_b))
    return GearMateSense(bool(same), axis_a, axis_b, origin_a, origin_b, meet)


def frame_data(frame: Frame) -> Dict[str, Any]:
    """A frame in a job (§2.3 ``frames``): ``rotation``, nine numbers by rows, and ``at`` in mm."""
    return {"rotation": [float(v) for v in frame.rotation], "at": [float(v) for v in frame.at]}


@dataclass(frozen=True)
class MeshPlan:
    """One ``gear_mesh`` change: ``job`` (``assembly.edit``, or None when the mesh closes a loop and there is
    nothing to send: :attr:`sends`), ``ops`` (the gear mate cut from ``motion_assembly_plan``, then one rebuild;
    empty for a loop), ``mesh`` and ``mate``, ``senses`` (gear mate name -> :class:`GearMateSense`), the ``frames``
    the checks were made on, every placed gear's by handle, as read (the C# refuses when the live ones differ),
    ``centre``
    (needed, placed) mm — a bevel pair (0, apex distance) —, the ``turn_test`` (None when turned off or nothing was
    made), and the ``box`` after the change, which for a loop the caller keeps at once."""

    job: Optional[str]
    ops: Tuple[base.Op, ...]
    mesh: MeshRecord
    mate: Optional[motion.MatePlan]
    senses: Mapping[str, GearMateSense]
    frames: Mapping[str, Frame]
    centre: Tuple[float, float]
    turn_test: Optional[TurnTest]
    box: AssemblyBox
    bound: Mapping[str, str]
    summary: str
    warnings: Tuple[str, ...] = ()
    unproven: Tuple[str, ...] = ()
    schema: int = SCHEMA

    @property
    def sends(self) -> bool:
        """Whether this plan is a change to send: False for a mesh that closes a loop (no gear mate, no job)."""
        return self.job is not None

    def problems(self) -> List[str]:
        return _problems(self.job or "", self.ops, self.bound)

    def build_plan(self) -> BuildPlan:
        return BuildPlan(layout.ASSEMBLY_KIND, "", tuple(self.ops))

    def job_fields(self) -> Dict[str, Any]:
        """§2.3's fields of this change's job, as plain JSON values: ``schema``, ``job``, ``plan`` (the ops, as
        ``jobs.serialise`` writes them), ``senses``, ``frames`` and, unless the test is off, ``turnTest``. The
        caller adds ``requestKey``, the components an earlier change named and ``locators``. Raises
        :class:`PlanRefused` for a plan that sends nothing."""
        if not self.sends:
            raise PlanRefused(NOTHING_TO_SEND)
        data: Dict[str, Any] = {"schema": self.schema, "job": self.job, "plan": plan_to_data(self.build_plan()),
                                "senses": {name: s.to_data() for name, s in self.senses.items()},
                                "frames": {h: frame_data(f) for h, f in self.frames.items()}}
        if self.turn_test is not None:
            data["turnTest"] = self.turn_test.to_data()
        return data


def mesh_plan(box: AssemblyBox, a: str, b: str, *, read_frames: Mapping[str, Frame], turn_test: bool = True,
              turn_test_deg: float = TURN_TEST_DEG) -> MeshPlan:
    """The change that meshes two placed gears (PLAN-MCP §1.2 ``gear_mesh``, §2.8): checks first and refuses with
    the checks' sentences and fixes, changing nothing; the first version's refusals by name; then the gear mate at
    the tooth ratio with its sense flag, and the turn test in the same change unless ``turn_test`` is False.

    ``read_frames``: what an ``assembly.read`` job read, component handle (``gear1`` …, as ``frames``) -> Frame, for
    **every** gear the box placed: the checks are made on frames read back from SolidWorks (§1.2, §2.2), so a set
    that leaves one out, names a component the box did not place, or has a gear moved or its axis tipped refuses.
    A gear may read turned about its own axis (a person turned the train by hand, as §6 item 4 asks): a turn the box's
    gear mates and locks allow is taken, every check is then made at the turns read (the new mesh's phase included),
    the job carries the frames as read (the C# holds the live ones to them), and the box after has each turned gear
    at its new turn; a gear of a train turned on its own, a fixed gear turned, or a frame that is no turn about the
    gear's axis refuses (:func:`_read_back`). A mesh that closes a loop is refused when the train's gear mates already turn its gears at another ratio (the
    gearbox would jam), and otherwise sends nothing (:attr:`MeshPlan.sends`). Raises :class:`PlanRefused`."""
    if a == b:
        raise PlanRefused(f"{a} cannot mesh with itself.")
    pa_, pb_ = (_placement(box, g) for g in (a, b))
    for p in (pa_, pb_):
        if p.hold != HOLD_TURNING:
            raise PlanRefused(f"{p.gear} is held fixed, so a gear mate to it would hold its partner still; a mesh "
                              f"with a fixed gear comes later ({LATER}). Place it turning.")
    if pa_.shaft == pb_.shaft:
        raise PlanRefused(f"{a} and {b} are on the same shaft, {pa_.shaft}; gears that mesh turn on different "
                          "shafts.")
    done = next((m for m in box.meshes if {m.a, m.b} == {a, b}), None)
    if done is not None:
        raise PlanRefused(f"{a} and {b} are meshed already ({done.name}).")
    pa, pb = _placed(box, _gear_row(box, a), pa_.made_for), _placed(box, _gear_row(box, b), pb_.made_for)
    kind, angle = _mesh_kind(pa, pb)
    moved, turns = _read_back(box, read_frames)
    if moved:
        raise PlanRefused(moved)
    box = _turned_box(box, turns)                      # every check below is made at the turns read
    pa_, pb_ = box.placement(a), box.placement(b)

    spec, row = _with_mesh_row(box, a, b)
    sub = _placed_spec(box, spec, (a, b))
    for p, other in ((pa_, pb_), (pb_, pa_)):
        if p.made_for is not None:
            cut = geometry.bevel_cuts(sub).get(p.gear)
            if cut is None or cut.problem:
                raise PlanRefused(cut.problem if cut is not None else f"{p.gear} has no bevel cut; that is a fault in "
                                  "Gear Generator.")
            if cut.mate_teeth != p.made_for[0] or abs(cut.shaft_angle - p.made_for[1]) > BEVEL_ANGLE_TOLERANCE:
                raise PlanRefused(f"{p.gear} was made for a mate of {p.made_for[0]} teeth at {_deg(p.made_for[1])}°, "
                                  f"and meshing {other.gear} it needs one of {cut.mate_teeth} teeth at "
                                  f"{_deg(cut.shaft_angle)}°: make {p.gear} again for {other.gear}.")
    try:
        early = geometry.mesh_geometry(pa, pb)
    except (ValueError, ArithmeticError, AttributeError):
        early = None                                   # the checks below say why, at the mesh
    if early is not None and not early.problem:
        jam = _loop_problem(box, a, b, early.sense, (pa.teeth, pb.teeth))
        if jam:
            raise PlanRefused(jam)
    errors, warnings, fixes = _what_the_step_adds(_placed_spec(box, spec), sub, pa_.shaft)
    if errors:
        raise PlanRefused(f"{a} and {b} cannot be meshed as placed, so nothing is made: " + " ".join(errors),
                          errors, fixes)
    report = checks.check(sub)
    laid = report.meshes.get((a, b))
    if laid is None or laid.problem:
        raise PlanRefused(f"{a} and {b} were not laid out as a mesh by the checks, so nothing is made; that is a "
                          "fault in Gear Generator.")
    phase = _phase_problem(box, pa, pa_.theta, pb, pb_.theta, laid)
    if phase:
        raise PlanRefused(phase)
    why = motion.motion_reason()
    if why:
        raise PlanRefused(f"{a} and {b} cannot be mated to turn: {why}")

    frames = {p.gear: p.frame for p in box.placements if p.gear in {g.id for g in sub.gears}}
    try:
        planned = motion.motion_plan(sub, report, frames)
    except ValueError as exc:
        raise PlanRefused(str(exc)) from None
    name = motion.mate_name(motion.MESH, (a, b))
    mate = next((m for m in planned.mates if m.kind == motion.MESH and m.gears == (a, b)), None)
    loop = (a, b) in planned.unmated
    if mate is None and not loop:
        raise PlanRefused(f"The workbook's planner makes no gear mate for {a} and {b}; that is a fault in Gear "
                          "Generator.")
    sense = mate.sense if mate is not None else laid.sense
    record = MeshRecord(a, b, name, kind, int(sense), sense == -1, (pa.teeth, pb.teeth), mate is not None, row)
    handle_of = box.handle_of()
    checked = {p.handle: read_frames[p.handle] for p in box.placements}     # as read: what the C# holds live to
    if loop != (b in _train(box, a)) or _loop_problem(box, a, b, record.sense, record.ratio):
        raise PlanRefused(f"The workbook's planner and the box's gear mates disagree on whether {name} closes a loop "
                          "at its ratio; that is a fault in Gear Generator.")
    sensed = gear_mate_sense(record.same, pa_.frame, pb_.frame)
    if mate is not None:
        refusal = _sense_refusal(name, sensed.axis_a, sensed.axis_b, sensed.origin_a, sensed.origin_b, record.same)
        if refusal:
            raise PlanRefused(refusal)
    after = replace(box, spec=spec, meshes=box.meshes + (record,))
    if mate is None:
        summary = (f"{a} and {b} mesh as placed, and their shafts already turn together at this ratio through the "
                   f"gear mates made, so no gear mate is made and nothing is sent: its ratio follows from the "
                   f"others.")
        return MeshPlan(None, (), record, None, {}, checked, _centre(laid), None, after, {}, summary,
                        tuple(warnings), (NOT_RUN,))
    try:
        whole = motion.motion_assembly_plan(box.layout_path, [], handle_of, motion.MotionPlan(mates=(mate,)), "", "")
    except ValueError as exc:
        raise PlanRefused(str(exc)) from None
    ops = tuple(op for op in whole.ops if isinstance(op, Mate)) + (Rebuild(),)
    test = None
    notes: List[str] = []
    if turn_test:
        test = _turn_test(after, (a, b), turn_test_deg)
        notes.extend(test.notes)
    bound = {pa_.handle: a, pb_.handle: b}
    word = {MESH_PARALLEL: "outside", MESH_RING: "in a ring", MESH_BEVEL: f"as a bevel pair at {_deg(angle)}°"}[kind]
    tested = (f"; then {test.drive} is driven {_deg(test.step_deg)}° and every gear of its train read against "
              "the kinematics" if test is not None else "; no turn test (turnTest: false)")
    summary = f"{name} {word}, gear mate {pa.teeth} : {pb.teeth}{tested}."
    return MeshPlan(JOB_ASSEMBLY_EDIT, ops, record, mate, {name: sensed}, checked, _centre(laid), test, after,
                    bound, summary, tuple(warnings), (NOT_RUN, NEEDS_X3_EDIT) + tuple(notes))


def turn_test_for(box: AssemblyBox, drive: str, step_deg: float = TURN_TEST_DEG) -> TurnTest:
    """The turn test driving ``drive`` alone (``gear_check {turn}``, PLAN-MCP §2.8 "On demand"). Raises
    :class:`PlanRefused` for a gear that cannot be the drive."""
    _placement(box, drive)
    return _turn_test(box, (drive,), step_deg, only=True)


def turn_bindings(box: AssemblyBox, drive: str) -> Tuple[str, ...]:
    """The train's handles and component used as its drive reference."""
    _placement(box, drive)
    train = _train(box, drive)
    return tuple(p.handle for p in box.placements if p.gear in train) + (LAYOUT_RIGHT_PLANE.partition(":")[0],)


def turn_is_discriminating(expected_deg: float, margin_deg: float = TURN_DISCRIMINATION_DEG) -> bool:
    """Two frames must distinguish the expected pose from standing still and from the reverse."""
    return (math.isfinite(expected_deg) and abs(math.remainder(expected_deg, 360.0)) > margin_deg
            and abs(math.remainder(expected_deg, 180.0)) > margin_deg / 2.0)


def _turn_test(box: AssemblyBox, prefer: Sequence[str], step_deg: float, only: bool = False) -> TurnTest:
    step = _finite(step_deg, "turnTestDeg")
    if not 0.0 < abs(step) < 90.0:
        raise PlanRefused(f"turnTestDeg is {_deg(step)}; the turn test drives a gear by more than 0° and less than "
                          "90°.")
    step = abs(step)
    ratio = _train(box, prefer[0])
    order = [p.gear for p in box.placements if p.gear in ratio]
    candidates = list(prefer) + ([] if only else [g for g in order if g not in prefer])
    tried: List[str] = []
    for gear in candidates:
        p = _placement(box, gear)
        axis = _axis_of(p.frame)
        if abs(axis[0]) > SPACING_TOLERANCE or abs(axis[1]) > SPACING_TOLERANCE:
            tried.append(f"{gear} is not on a Z+ or Z- shaft")
            continue
        start = _drive_angle(p.frame)
        lo, hi = DRIVE_SEEN_DEG
        signed = step if start + step <= hi + ANGLE_SLACK else -step
        inside = [lo - ANGLE_SLACK <= angle <= hi + ANGLE_SLACK for angle in (start, start + signed)]
        if not all(inside):
            tried.append(f"{gear}'s drive would start at {_deg(start)}°")
            continue
        own = _drive_turn(p.frame, signed)
        k = Fraction(1) / ratio[gear]
        try:
            ratios = {g: float(ratio[g] * k) for g in order}
        except OverflowError:
            tried.append(f"the train's ratio to {gear} is too large")
            continue
        expected = {g: ratios[g] * own for g in order}
        ambiguous = [g for g in order if not turn_is_discriminating(expected[g])]
        if ambiguous:
            tried.append(f"driving {gear} by {_deg(signed)}° gives {ambiguous[0]} a turn whose final pose "
                         "cannot be distinguished from standing still or turning the other way")
            continue
        measured = axis[2] > 0 and abs(start - DRIVE_MEASURED_START_DEG) <= ANGLE_SLACK and \
            getattr(findings, "DEMONSTRATION_DRIVE_HOLDS", None) is True and \
            getattr(findings, "DEMONSTRATION_DRIVE_SENSE", None) == 1
        notes = []
        if not measured:
            notes.append(f"The drive on {gear} starts at {_deg(start)}° on a {'Z+' if axis[2] > 0 else 'Z-'} gear; "
                         "only a Z+ gear driven from 90° was measured (findings.DEMONSTRATION_DRIVE_HOLDS), so which "
                         "way it turns is not assumed: judge each gear by its ratio to the drive's measured turn.")
        return TurnTest(gear, p.handle, f"{p.handle}:{GEAR_TOP_PLANE}", LAYOUT_RIGHT_PLANE, TURN_TEST_GLOBAL,
                        f"{TURN_TEST_GLOBAL} {gear}", round(start, 12) + 0.0, signed, own, measured, tuple(order),
                        tuple(_placement(box, g).handle for g in order), ratios,
                        expected, notes=tuple(notes))
    raise PlanRefused("The turn test drives a gear on a Z+ or Z- shaft by an angle mate to the layout part's Right "
                      f"plane between {_deg(DRIVE_SEEN_DEG[0])}° and {_deg(DRIVE_SEEN_DEG[1])}°, the angles the "
                      f"probes drove at, and no gear of this train can be driven so ({'; '.join(tried)}); so nothing "
                      "is made. Choose another turnTestDeg if the pose is ambiguous. Pass turnTest: false to turn the train by hand.")


def _train(box: AssemblyBox, start: str) -> Dict[str, Fraction]:
    """Every gear joined to ``start`` by the box's gear mates and locks, with its turn about its own +Z per turn of
    ``start`` about its own: a mesh link ``ω_b = −c·z_a/z_b·ω_a`` (``motion.mesh_links``' k), a lock 1."""
    links: Dict[str, List[Tuple[str, Fraction]]] = {}
    for m in box.meshes:
        if not m.mated:
            continue
        k = Fraction(-m.sense * m.ratio[0], m.ratio[1])
        links.setdefault(m.a, []).append((m.b, k))
        links.setdefault(m.b, []).append((m.a, 1 / k))
    for p in box.placements:
        if p.role == ROLE_LOCK:
            links.setdefault(p.anchor, []).append((p.gear, Fraction(1)))
            links.setdefault(p.gear, []).append((p.anchor, Fraction(1)))
    out = {start: Fraction(1)}
    todo = [start]
    while todo:
        gear = todo.pop(0)
        for other, k in links.get(gear, ()):
            if other not in out:
                out[other] = out[gear] * k
                todo.append(other)
    return out


def _drive_angle(frame: Frame) -> float:
    """The angle, degrees, between a gear's Top plane and the layout's Right plane as the probe's drive mate holds
    it: between the Top plane's normal (the gear's own +Y, its frame's second column) and world +X."""
    return math.degrees(math.acos(max(-1.0, min(1.0, frame.rotation[1]))))


def _drive_turn(frame: Frame, step: float) -> float:
    """The turn about the gear's own +Z, degrees, that moves :func:`_drive_angle` by ``step`` from where it is."""
    r = frame.rotation
    # d(angle)/dθ: the own +Y turns towards −(own +X) as θ grows, so its x component changes by −r[0]·dθ.
    rate = r[0] / max(1e-12, math.sqrt(max(0.0, 1.0 - r[1] * r[1])))
    if abs(rate) < 1e-9:
        raise PlanRefused("The drive's angle does not change as the gear turns here; that is a fault in Gear "
                          "Generator.")
    return step / (1.0 if rate > 0 else -1.0)


# -- the first version's refusals and the gates ---------------------------------------------------------------


def _mesh_kind(pa: Placed, pb: Placed) -> Tuple[str, float]:
    """``(kind, shaft angle)`` of a pair the first version meshes, or :class:`PlanRefused` naming it."""
    if geometry.parallel(pa, pb):
        return (MESH_RING if pa.internal != pb.internal else MESH_PARALLEL), geometry.angle_between_axes(pa, pb)
    angle = geometry.angle_between_axes(pa, pb)
    if pa.bevel and pb.bevel:
        if abs(angle - MVP_BEVEL_ANGLE) <= BEVEL_ANGLE_TOLERANCE:
            return MESH_BEVEL, angle
        raise PlanRefused(f"{pa.gear} and {pb.gear} are a bevel pair on shafts at {_deg(angle)}°; the first version "
                          f"meshes a bevel pair at 90° only, and bevel pairs at other angles come later ({LATER}), so "
                          "nothing is made.")
    if pa.lead and pb.lead and not pa.herringbone and not pb.herringbone and not (pa.bevel or pb.bevel):
        raise PlanRefused(f"{pa.gear} and {pb.gear} are helical gears on crossed shafts at {_deg(angle)}°; crossed "
                          f"helical pairs come later ({LATER}), so nothing is made.")
    raise PlanRefused(f"{pa.gear} and {pb.gear} are on shafts at {_deg(angle)}°; across an angle the first version "
                      f"meshes a bevel pair at 90° only, and other meshes across an angle come later ({LATER}), so "
                      "nothing is made.")


def _settled(needed: Sequence[Tuple[str, object]]) -> Optional[Tuple[str, object]]:
    for name, wanted in needed:
        value = getattr(findings, name, None)
        if value is None or value != wanted:
            return name, value
    return None


def _sense_refusal(name: str, axis_a: Sequence[float], axis_b: Sequence[float], origin_a: Sequence[float],
                   origin_b: Sequence[float], same: bool) -> Optional[str]:
    """``swbuild._sense_gate`` for one gear mate, mirrored: the sentence it refuses with, or None."""
    if not _axes_parallel(axis_a, axis_b):
        refusal = _turned_refusal(name, _own_axes_angle(axis_a, axis_b), "so nothing is made or changed.",
                                  meet=_lines_meet(origin_a, axis_a, origin_b, axis_b))
        if refusal is not None:
            return refusal
    missing = _settled(SENSE_FINDINGS)
    if missing is not None:
        ring = _axes_parallel(axis_a, axis_b) and bool(same) == (sum(p * q for p, q in zip(axis_a, axis_b)) > 0)
        if ring:
            return (f"The gear mate {name} meshes inside a ring, and which way a gear mate turns a ring cannot be "
                    f"told on SolidWorks yet (findings.{missing[0]} is {missing[1]!r}), so nothing is made or "
                    "changed; run probe ring_mate_sense first.")
        return None
    missing = _settled(SENSE_REMAKE_FINDINGS)
    if missing is not None:
        return (f"A gearbox built to turn needs findings.{missing[0]} settled on SolidWorks (it is {missing[1]!r}), "
                "so nothing is made or changed; run probe tier 8 first.")
    return None


def _turned_refusal(mate: str, angle: float, tail: str, *, meet: bool) -> Optional[str]:
    """``swcom.turned_refusal``, mirrored."""
    shafts = "shafts that meet" if meet else "shafts that pass each other"
    finding = TURNED_ANGLES_FINDING if meet else TURNED_SKEW_ANGLES_FINDING
    missing = None
    for name, wanted in (("GEAR_MATE_SENSE_READ_BACK", SENSE_ROUTES), ("GEAR_MATE_READ_BACK_TELLS_SENSE", (True,)),
                         (TURNED_SENSE_FINDING, TURNED_SENSE_ROUTES)):
        value = getattr(findings, name, None)
        if not any(value is w or (not isinstance(w, bool) and value == w) for w in wanted):
            missing = (name, value)
            break
    span = _turned_angles(meet)
    if missing is None and span is None:
        missing = (finding, getattr(findings, finding, None))
    if missing is not None:
        return (f"The gear mate {mate} joins gears on {shafts} at an angle, and which way such a gear mate turns "
                f"cannot be told on SolidWorks yet (findings.{missing[0]} is {missing[1]!r}), {tail}")
    lo, hi = span
    if lo - ANGLE_SLACK <= angle <= hi + ANGLE_SLACK:
        return None
    return (f"The gear mate {mate} joins gears on {shafts} at {_text3(angle)}°, outside the "
            f"{_text3(lo)}°–{_text3(hi)}° the probes showed such a gear mate turning right at "
            f"(findings.{finding}), {tail}")


def _turned_angles(meet: bool) -> Optional[Tuple[float, float]]:
    value = getattr(findings, TURNED_ANGLES_FINDING if meet else TURNED_SKEW_ANGLES_FINDING, None)
    try:
        lo, hi = (float(v) for v in value)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lo) and math.isfinite(hi) and 0.0 <= lo <= hi <= 180.0):
        return None
    return lo, hi


def _unit(v: Sequence[float]) -> Tuple[float, float, float]:
    n = math.sqrt(sum(float(x) * float(x) for x in v))
    return (float(v[0]) / n, float(v[1]) / n, float(v[2]) / n)


def _cross(u: Sequence[float], v: Sequence[float]) -> Tuple[float, float, float]:
    return (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])


def _axes_parallel(a: Sequence[float], b: Sequence[float]) -> bool:
    return math.sqrt(sum(c * c for c in _cross(_unit(a), _unit(b)))) < PARALLEL_TOLERANCE


def _own_axes_angle(a: Sequence[float], b: Sequence[float]) -> float:
    ua, ub = _unit(a), _unit(b)
    return math.degrees(math.acos(max(-1.0, min(1.0, sum(p * q for p, q in zip(ua, ub))))))


def _lines_meet(pa: Sequence[float], a: Sequence[float], pb: Sequence[float], b: Sequence[float]) -> bool:
    n = _cross(_unit(a), _unit(b))
    size = math.sqrt(sum(c * c for c in n))
    w = tuple(float(pb[i]) - float(pa[i]) for i in range(3))
    return abs(sum(w[i] * n[i] for i in range(3))) / size <= MEET_TOLERANCE


def _text3(value: float) -> str:
    return f"{round(float(value), 3) + 0.0:g}"


# -- helpers ----------------------------------------------------------------------------------------------------


def _check_path(path: str, what: str) -> None:
    text = str(path or "")
    if not _WINDOWS_PATH.match(text):
        raise PlanRefused(f"{what} is {text!r}, which is not a Windows path (C:\\… or \\\\server\\share\\…); "
                          "SolidWorks reads Windows paths only.")
    if not text.lower().endswith(layout.PART_EXTENSION.lower()):
        raise PlanRefused(f"{what} is {text!r}, which is not a saved part ({layout.PART_EXTENSION}).")


def _finite(value: object, what: str) -> float:
    try:
        number = float(value)          # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise PlanRefused(f"{what} is {value!r}, which is not a number.") from None
    if not math.isfinite(number):
        raise PlanRefused(f"{what} is {value!r}, which is not a finite number.")
    return number


def _number_text(value: object, what: str) -> str:
    return repr(_finite(value, what) + 0.0)


def _deg(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _gear_row(box: AssemblyBox, gear: str) -> Gear:
    row = box.spec.gear(gear)
    if row is None:
        raise PlanRefused(f"There is no gear {gear!r} in the box.")
    return row


def _placement(box: AssemblyBox, gear: str) -> Placement:
    _gear_row(box, gear)
    p = box.placement(gear)
    if p is None:
        raise PlanRefused(f"{gear} is not placed yet; place it first.")
    return p


def _made_for(gear: str, bevel: bool, made_for: Optional[Tuple[int, float]]) -> Optional[Tuple[int, float]]:
    if not bevel:
        if made_for is not None:
            raise PlanRefused(f"{gear} is not a bevel gear, so it was not made for a mate.")
        return None
    if made_for is None or len(tuple(made_for)) != 2:
        raise PlanRefused(f"{gear} is a bevel gear, cut for one mate's teeth and one shaft angle: give the two it was "
                          "made with (mateTeeth, shaftAngleDeg).")
    teeth, angle = tuple(made_for)
    count = _finite(teeth, f"{gear}'s mateTeeth")
    if count != int(count) or count <= 0:
        raise PlanRefused(f"{gear}'s mateTeeth is {teeth!r}, which is not a whole number above 0.")
    return int(count), _finite(angle, f"{gear}'s shaftAngleDeg")


def _placed(box: AssemblyBox, row: Gear, made_for: Optional[Tuple[int, float]]) -> Placed:
    """The gear where its row puts it, as ``geometry.layout`` places it (``geometry._place``); a bevel gear cut as
    it was made (``made_for``), which the mesh's check holds to its partner."""
    shaft = box.spec.shaft(row.shaft)
    if shaft is None:
        raise PlanRefused(f"{row.id} is on no shaft of the box ({row.shaft!r}).")
    cut = None if made_for is None else geometry.BevelCut(made_for[0], made_for[1], ())
    try:
        return geometry._place(box.spec, row, shaft, cut)
    except (ValueError, TypeError, ArithmeticError) as exc:
        raise PlanRefused(f"{row.id} could not be placed: {exc}") from None


def attachment_phase(box: AssemblyBox, gear: str, seat: Frame, partner: str, partner_frame: Frame) -> float:
    """Initial turn in radians for a face attachment, from its fresh seat and the observed partner frame."""
    other = _placement(box, partner)
    problem, turn = _frame_turn(other, partner_frame)
    if problem:
        raise PlanRefused(problem)
    row, partner_row = _gear_row(box, gear), _gear_row(box, partner)
    if partner_row.kind_word() == "bevel":
        raise PlanRefused("phaseTo for a face attachment requires a parallel-axis gear pair.")
    me = _placed_at_front(box, row, seat)
    them = _placed_at_front(box, partner_row, partner_frame)
    _mesh_kind(them, me)
    if not geometry.parallel(them, me):
        raise PlanRefused("phaseTo for a face attachment requires parallel axes.")
    report = checks.Report()
    checks._check_mesh(report, box.spec, Mesh(partner, gear), them, me, f"phaseTo {partner}")
    errors = [diagnostic.message for diagnostic in report.diagnostics if diagnostic.is_error]
    if errors:
        raise PlanRefused(" ".join(errors), errors)
    return geometry.place_against(them, other.theta + turn, me)


def _placed_at_front(box: AssemblyBox, row: Gear, frame: Frame) -> Placed:
    """Workbook geometry uses the face midpoint, whereas a SolidWorks frame is at the front face."""
    axis = _axis_of(frame)
    point = tuple(at + direction * float(row.face_width) / 2 for at, direction in zip(frame.at, axis))
    return geometry._place(box.spec, replace(row, at="0"), box.spec.shaft(row.shaft), point=point, axis=axis)


def _phase(box: AssemblyBox, me: Placed, partner: str) -> float:
    """The turn that puts ``me``'s teeth in ``partner``'s spaces (``geometry.phases``' step for one mesh)."""
    other = _placement(box, partner)
    if other.shaft == me.shaft:
        raise PlanRefused(f"{me.gear} and {partner} are on one shaft, so one cannot be phased to the other's teeth.")
    them = _placed(box, _gear_row(box, partner), other.made_for)
    _mesh_kind(them, me)
    if geometry.parallel(them, me):
        return geometry.place_against(them, other.theta, me)
    laid = geometry.mesh_geometry(them, me)
    if laid.problem:
        raise PlanRefused(f"{me.gear} cannot be phased to {partner}: the two are not laid out as a bevel pair "
                          f"({laid.problem}).")
    return geometry.turned_against(them, other.theta, me, laid)


def _phase_problem(box: AssemblyBox, pa: Placed, theta_a: float, pb: Placed, theta_b: float,
                   laid: geometry.MeshGeometry) -> str:
    """``""``, or the sentence when ``b`` is not turned so its teeth stand in ``a``'s spaces (to a hundredth of a
    pitch, as ``geometry.phases`` judges a loop). ``theta_a``, ``theta_b``: the turns the frames read give. The
    sentence says by how much to turn a gear the box lets turn alone (:func:`_turned_alone`), else its train."""
    wanted = _wanted(pa, theta_a, pb, laid)
    pitch = 2.0 * math.pi / pb.teeth
    signed = (wanted - theta_b + pitch / 2.0) % pitch - pitch / 2.0
    off = abs(signed)
    if off <= pitch * PHASE_TOLERANCE:
        return ""
    head = (f"{pb.gear} is turned {_deg(math.degrees(off))}° (of its {_deg(math.degrees(pitch))}° pitch) away from "
            f"where its teeth sit in {pa.gear}'s spaces, so a gear mate would hold them clashing and nothing is made; ")
    if pa.gear in _train(box, pb.gear):
        return head + (f"{pa.gear} and {pb.gear} already turn together through the gear mates made, so no turn by hand "
                       "brings their teeth into step.")
    if not _turned_alone(box, pb.gear) and _turned_alone(box, pa.gear):
        # a turned t moves b's wanted turn by k·t, k = −c·z_a/z_b (the mesh's own relation), so t = −signed / k,
        # taken to the nearest, modulo a's pitch.
        k = -laid.sense * pa.teeth / pb.teeth
        pitch_a = 2.0 * math.pi / pa.teeth
        turn_a = (-signed / k + pitch_a / 2.0) % pitch_a - pitch_a / 2.0
        return head + (f"turn {pa.gear} {_signed_deg(turn_a)} about its own axis in SolidWorks (no gear mate holds "
                       "it yet), read the assembly and mesh again.")
    how = ("no gear mate holds it yet" if _turned_alone(box, pb.gear) else
           "its train turns with it through the gear mates made")
    return head + (f"turn {pb.gear} {_signed_deg(signed)} about its own axis in SolidWorks ({how}), read the assembly "
                   "and mesh again.")


def _wanted(pa: Placed, theta_a: float, pb: Placed, laid: geometry.MeshGeometry) -> float:
    """``b``'s turn that puts its teeth in ``a``'s spaces with ``a`` turned ``theta_a``."""
    if laid.kind == geometry.PARALLEL:
        return geometry.place_against(pa, theta_a, pb)
    return geometry.turned_against(pa, theta_a, pb, laid)


def _signed_deg(turn: float) -> str:
    """A turn about a gear's own +Z as ``+1.5°`` or ``−1.5°`` (U+2212), radians in."""
    deg = math.degrees(turn)
    return f"{'−' if deg < 0 else '+'}{_deg(abs(deg))}°"


def _read_back(box: AssemblyBox, read_frames: Mapping[str, Frame]) -> Tuple[str, Dict[str, float]]:
    """The frames read back, judged against the box: ``("", turns)`` when ``read_frames`` holds a frame for every
    gear the box placed, by its handle, each where the box last had it but for a turn about the gear's own axis,
    and those turns are ones the box's gear mates and locks allow (:func:`_train_turn_problem`). ``turns``: each
    gear's turn about its own +Z since the box last had it, radians in (−π, π], 0.0 for one read where it was. Else
    ``(sentence, {})``: the first thing wrong."""
    if not isinstance(read_frames, Mapping):
        return ("No frames were read back, and the mesh is checked on frames read back from SolidWorks (PLAN-MCP "
                "§2.2), so nothing is made; read the assembly first."), {}
    by_handle = {p.handle: p for p in box.placements}
    unknown = [h for h in read_frames if h not in by_handle]
    if unknown:
        return (f"The frames read back name {unknown[0]!r}, which is no component this box placed (frames go by "
                f"component handle: {', '.join(by_handle) or 'none yet'}), so nothing is made."), {}
    missing = [p for p in box.placements if p.handle not in read_frames]
    if missing:
        return (f"The frames read back leave out {_and([f'{p.gear} ({p.handle})' for p in missing])}, and the mesh is "
                "checked on every placed gear's frame as read from SolidWorks (PLAN-MCP §2.2), so nothing is made; "
                "read the assembly again."), {}
    turns: Dict[str, float] = {}
    for p in box.placements:
        moved, turn = _frame_turn(p, read_frames[p.handle])
        if moved:
            return moved, {}
        turns[p.gear] = turn
    problem = _train_turn_problem(box, turns)
    return (problem, {}) if problem else ("", turns)


def _frame_turn(p: Placement, read: object) -> Tuple[str, float]:
    """``("", δ)`` when the frame read is the one the box has for ``p`` turned ``δ`` radians about the gear's own +Z
    (``R_read = R_box · rot_z(δ)``, every entry to :data:`FRAME_TOLERANCE`; ``δ`` in (−π, π], exactly 0.0 when no
    entry differs by more than that), else ``(sentence, 0.0)``: the gear moved, its axis tipped, the frame is not a
    turn of it about that axis, or a fixed gear turned."""
    if not isinstance(read, Frame) or len(read.rotation) != 9 or len(read.at) != 3:
        return (f"What was read back for {p.gear} ({p.handle}) is not a frame (nine rotation numbers and a point), "
                "so nothing is made; read the assembly again."), 0.0
    off = max(abs(float(x) - float(y)) for x, y in zip(read.at, p.frame.at))
    if not off <= FRAME_TOLERANCE:
        return (f"{p.gear} has moved {_deg(off)} mm since it was placed, so the checks would be made on a gear that "
                "is not where the box put it, and nothing is made; place it again."), 0.0
    if not max(abs(x - y) for x, y in zip(_axis_of(read), _axis_of(p.frame))) <= FRAME_TOLERANCE:
        return (f"{p.gear}'s axis has turned since it was placed, so it is off its shaft and nothing is made; place "
                "it again."), 0.0
    r, q = tuple(float(v) for v in p.frame.rotation), tuple(float(v) for v in read.rotation)
    if max(abs(x - y) for x, y in zip(q, r)) <= FRAME_TOLERANCE:
        return "", 0.0
    # rot_z(δ) = R_boxᵀ · R_read; its first column is (cos δ, sin δ, 0).
    cos = sum(r[k * 3] * q[k * 3] for k in range(3))
    sin = sum(r[k * 3 + 1] * q[k * 3] for k in range(3))
    turn = math.atan2(sin, cos)
    if not max(abs(x - y) for x, y in zip(_spun(r, turn), q)) <= FRAME_TOLERANCE:
        return (f"What was read back for {p.gear} ({p.handle}) is not the frame it was placed on turned about its own "
                "axis (its rotation is not a turn about that axis, or not a rotation), so its teeth cannot be "
                "told and nothing is made; read the assembly again."), 0.0
    if p.role == ROLE_FIXED:
        return (f"{p.gear} is held fixed and has turned {_deg(math.degrees(turn))}° about its axis since it was "
                "placed, so it is not where the box fixed it and nothing is made; place it again."), 0.0
    return "", turn


def _train_turn_problem(box: AssemblyBox, turns: Mapping[str, float]) -> str:
    """``""`` when the turns read (gear -> radians about its own +Z since the box last had it) are ones the box's
    gear mates and locks allow: for each train (the gears they join), one turn ``Δ`` of its fastest gear that turns
    every gear of it ``k·Δ`` (``k`` its ratio to that gear, exact, :func:`_train`) to within
    :data:`TURN_TOLERANCE` of what was read, modulo a whole turn of each. A gear joined to nothing may turn alone.
    Else the sentence: some gear of a train turned on its own (a gear mate suppressed or broken, a gear dragged off
    its mate), so the checks would not be made on the train the box holds.

    Exact over the turns no frame can tell apart: the fastest gear read at ``δ₀`` may have turned ``δ₀ + 2πn`` for
    any whole ``n``, so a gear with ``k = p/q`` (lowest terms) reads ``k·δ₀ + 2π·(p·n mod q)/q``; each gear gives
    ``n`` modulo its ``q``, and the train turned together when one ``n`` meets them all (the Chinese remainder
    theorem, with common factors). A gear whose ``2π/q`` is within four tolerances cannot tell ``n``; that train is
    refused unless no gear of it turned at all, never guessed."""
    seen: set = set()
    for first in (p.gear for p in box.placements):
        if first in seen:
            continue
        ratio = _train(box, first)
        seen.update(ratio)
        if len(ratio) < 2:
            continue
        order = [p.gear for p in box.placements if p.gear in ratio]
        root = max(order, key=lambda g: abs(ratio[g]))          # first of the fastest: every |k| <= 1 below
        d0 = turns[root]
        n, modulus = 0, 1
        blind: List[str] = []
        for gear in order:
            if gear == root:
                continue
            k = ratio[gear] / ratio[root]
            p_, q_ = k.numerator, k.denominator
            spacing = 2.0 * math.pi / q_
            r = (turns[gear] - float(k) * d0) / spacing
            m = round(r)
            if spacing <= 4.0 * TURN_TOLERANCE:
                blind.append(gear)
                continue
            if not abs(r - m) * spacing <= TURN_TOLERANCE:
                return _out_of_step(gear, root, k, turns)
            residue = (m * pow(p_ % q_, -1, q_)) % q_ if q_ > 1 else 0
            joined = _congruence(n, modulus, residue, q_)
            if joined is None:
                return _out_of_step(gear, root, k, turns)
            n, modulus = joined
        if blind:
            still = all(abs(turns[g]) <= TURN_TOLERANCE for g in order)
            if not still:
                gear = blind[0]
                return (f"The train of {_and(order)} has turned since the box last had it, and {gear} turns "
                        f"{_times(ratio[gear] / ratio[root])} {root}'s turn, so finely divided that the angles read "
                        f"cannot tell whether the train turned together or {gear} on its own; nothing is made. Turn "
                        f"the train back to where it was meshed, and read the assembly again.")
            continue
        for gear in order:                                      # what the n found turns each gear to, checked
            k = ratio[gear] / ratio[root]
            want = float(k) * d0 + 2.0 * math.pi * ((k.numerator * n) % k.denominator) / k.denominator
            if not abs(_wrap_pi(want - turns[gear])) <= TURN_TOLERANCE:
                return _out_of_step(gear, root, k, turns)
    return ""


def _congruence(a1: int, m1: int, a2: int, m2: int) -> Optional[Tuple[int, int]]:
    """``n ≡ a1 (mod m1)`` and ``n ≡ a2 (mod m2)`` as one ``(a, lcm)``, or None when no ``n`` meets both."""
    g = math.gcd(m1, m2)
    if (a2 - a1) % g:
        return None
    step = m1 // g
    t = ((a2 - a1) // g * pow(step % (m2 // g), -1, m2 // g)) % (m2 // g) if m2 // g > 1 else 0
    lcm = step * m2
    return (a1 + m1 * t) % lcm, lcm


def _out_of_step(gear: str, root: str, k: Fraction, turns: Mapping[str, float]) -> str:
    return (f"{gear} has turned {_deg(math.degrees(turns[gear]))}° and {root} {_deg(math.degrees(turns[root]))}° about "
            f"their axes since the box last had them, and the gear mates and locks made turn {gear} {_times(k)} "
            f"{root}'s turn, which no turn of their train gives: one of them was turned on its own (a gear mate "
            "suppressed or broken, or a gear dragged off it), so the checks would not be made on the train the box "
            "holds, and nothing is made. Check the train's gear mates in SolidWorks, turn it so its gears are in step "
            "again, and read the assembly again.")


def _wrap_pi(angle: float) -> float:
    """``angle`` in radians, into (−π, π]."""
    return math.atan2(math.sin(angle), math.cos(angle))


def _turned_box(box: AssemblyBox, turns: Mapping[str, float]) -> AssemblyBox:
    """The box with each gear that turned (``turns``, radians, non-zero) at its new turn: ``theta`` and ``turn_deg``
    moved by it, ``frame`` the box's frame for it turned so about its own +Z (``R · rot_z(δ)``, the origin where it
    was). The box itself when nothing turned."""
    if not any(turns.get(p.gear, 0.0) for p in box.placements):
        return box
    out = []
    for p in box.placements:
        turn = turns.get(p.gear, 0.0)
        if turn:
            theta = _wrap_pi(p.theta + turn)
            frame = Frame(tuple(v + 0.0 for v in _spun(p.frame.rotation, turn)), tuple(p.frame.at))
            p = replace(p, theta=theta, turn_deg=math.degrees(theta), frame=frame)
        out.append(p)
    return replace(box, placements=tuple(out))


def _spun(rotation: Sequence[float], turn: float) -> Tuple[float, ...]:
    """``rotation`` (nine numbers by rows) times ``rot_z(turn)``: the frame turned ``turn`` radians about its own
    +Z, as ``layout.frame`` turns a gear."""
    r = tuple(float(v) for v in rotation)
    c, s = math.cos(turn), math.sin(turn)
    return tuple(r[i * 3] * col[0] + r[i * 3 + 1] * col[1] + r[i * 3 + 2] * col[2]
                 for i in range(3) for col in ((c, s, 0.0), (-s, c, 0.0), (0.0, 0.0, 1.0)))


def _turned_alone(box: AssemblyBox, gear: str) -> bool:
    """Whether ``gear`` can be turned by hand without turning another gear's teeth: no gear mate the box made holds
    a gear of its train (itself and the gears locked with it)."""
    train = set(_train(box, gear))
    return not any(m.mated and (m.a in train or m.b in train) for m in box.meshes)


def _loop_problem(box: AssemblyBox, a: str, b: str, sense: int, ratio: Tuple[int, int]) -> str:
    """For a mesh whose gears the box's gear mates and locks already join (it closes a loop, and gets no gear mate):
    ``""`` when they already turn ``b`` at exactly this mesh's ratio (``ω_b = −c·z_a/z_b·ω_a``, about each gear's
    own axis), else the sentence. Exact, in fractions: a loop that is out by any amount jams. ``""`` too for a mesh
    that closes no loop."""
    have = _train(box, a).get(b)
    if have is None:
        return ""
    want = Fraction(-int(sense) * ratio[0], ratio[1])
    if have == want:
        return ""
    return (f"{a} and {b} close a loop of meshes that cannot turn: the gear mates already made turn {b} "
            f"{_times(have)} {a}'s turn, and their teeth ({ratio[0]} : {ratio[1]}) would turn it {_times(want)} "
            "(each about its own axis), so the gearbox would jam and nothing is made; change the tooth counts so "
            "the two agree, or mesh other gears.")


def _times(k: Fraction) -> str:
    """``−1 ×`` or ``2/3 ×``: a turn relation as an exact signed fraction (U+2212 for minus)."""
    return f"{'−' if k < 0 else ''}{abs(k)} ×"


def _and(items: Sequence[str]) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _neutral(spec: GearboxSpec, drive_shaft: Optional[str]) -> GearboxSpec:
    """``spec`` with one drive the checks can turn the box from and no other: every shaft's Role, Speed and Torque
    cleared but a fixed shaft's Role, and ``drive_shaft`` (if any) an input at speed 1. A box being built a step at
    a time has trains no input reaches yet, and the tools' box has no input at all (§1.4): the checks' sentences
    about that are not what a step answers for, while a jam the step makes is said from the one drive."""
    shafts = []
    for s in spec.shafts:
        role = "fixed" if s.role == "fixed" else ("input" if drive_shaft and s.id == drive_shaft else "")
        shafts.append(replace(s, role=role, speed="1" if role == "input" else "", torque=""))
    return replace(spec, shafts=tuple(shafts))


def _what_the_step_adds(before: GearboxSpec, after: GearboxSpec,
                        drive_shaft: Optional[str]) -> Tuple[List[str], List[str], Tuple[Fix, ...]]:
    """What the checks say of ``after`` that they do not of ``before``, both under :func:`_neutral`'s one drive:
    ``(errors, warnings, fixes)``, each sentence without its locator, and the fixes the checks offer for those
    errors. A sentence is matched with its locator, level and all, so where a diagnostic points (a cell, a row, an
    item's name) never decides whether the step answers for it."""
    was = checks.check(_neutral(before, drive_shaft))
    now = checks.check(_neutral(after, drive_shaft))
    said = Counter((d.level, d.message, d.field) for d in was.diagnostics)
    new: List[Diagnostic] = []
    for d in now.diagnostics:
        key = (d.level, d.message, d.field)
        if said[key]:
            said[key] -= 1
        else:
            new.append(d)
    errors = [_unlocated(d.message, d.field) for d in new if d.is_error]
    warnings = [_unlocated(d.message, d.field) for d in new if not d.is_error]
    fixes: List[Fix] = []
    for d in new:
        for f in now.fixes.get(d.field, ()) if d.is_error else ():
            if f not in fixes:
                fixes.append(f)
    return list(dict.fromkeys(errors)), list(dict.fromkeys(warnings)), tuple(fixes)


def _axis_of(frame: Frame) -> Vec3:
    rotation = frame.rotation
    return (float(rotation[2]), float(rotation[5]), float(rotation[8]))


def _floats(v: Sequence[float]) -> List[float]:
    return [float(x) for x in v]


def _floats3(v: Sequence[float]) -> Vec3:
    return (float(v[0]), float(v[1]), float(v[2]))


def _centre(laid: geometry.MeshGeometry) -> Tuple[float, float]:
    return (float(laid.needed), float(laid.placed))


def _with_mesh_row(box: AssemblyBox, a: str, b: str) -> Tuple[GearboxSpec, int]:
    """The box's spec with the mesh listed (a new row after the last), and the row it is on."""
    spec = box.spec
    listed = next((m for m in spec.meshes if (m.a, m.b) == (a, b)), None)
    if listed is not None and listed.row:
        return spec, listed.row
    if next((m for m in spec.meshes if (m.a, m.b) == (b, a)), None) is not None:
        raise PlanRefused(f"The box lists the mesh as {b}–{a}; mesh it in that order.")
    rows = [m.row for m in spec.meshes] + [g.row for g in spec.gears] + [s.row for s in spec.shafts]
    row = max([r for r in rows if r] + [1]) + 1
    meshes = tuple(m for m in spec.meshes if (m.a, m.b) != (a, b)) + (Mesh(a, b, row=row),)
    return replace(spec, meshes=meshes), row


def _placed_spec(box: AssemblyBox, spec: GearboxSpec, new: Optional[Tuple[str, str]] = None) -> GearboxSpec:
    """The gearbox as it stands in the assembly: the placed gears (in row order); the meshes the box made, in the
    order it made them, then ``new`` if given — so ``motion_plan`` decides each earlier mesh as the box did (a mesh
    that closed a loop stays unmated) whatever order a workbook lists them in; each fixed hold's shaft as a fixed
    shaft."""
    placed = {p.gear for p in box.placements}
    fixed = {p.shaft for p in box.placements if p.hold == HOLD_FIXED}
    listed = {(m.a, m.b): m for m in spec.meshes}
    order = [(m.a, m.b) for m in box.meshes] + ([new] if new is not None else [])
    return replace(spec, gears=tuple(g for g in spec.gears if g.id in placed),
                   shafts=tuple(replace(s, role="fixed") if s.id in fixed else
                                replace(s, role="" if s.role == "fixed" else s.role) for s in spec.shafts),
                   meshes=tuple(listed[pair] for pair in order if pair in listed))


def _unlocated(message: str, where: str) -> str:
    prefix = f"{where}: "
    return message[len(prefix):] if message.startswith(prefix) else message


def _without_save(ops: Sequence[base.Op]) -> Tuple[base.Op, ...]:
    ops = tuple(ops)
    if ops and isinstance(ops[-1], SaveAs):
        ops = ops[:-1]
    if any(isinstance(op, SaveAs) for op in ops):
        raise PlanRefused("The plan saves before its last step, and a change never saves; that is a fault in Gear "
                          "Generator.")
    return ops


def _is_layout_insert(op: base.Op) -> bool:
    if isinstance(op, base.AddComponent):
        return op.id == layout.LAYOUT_HANDLE
    if isinstance(op, (base.Place, base.Fix, base.Unfix)):
        return op.component == layout.LAYOUT_HANDLE
    return False


def _problems(job: str, ops: Sequence[base.Op], bound: Mapping[str, str]) -> List[str]:
    """What is wrong with one change's ops, as sentences: a component used before it is inserted and not bound to
    one that exists; a document made in an edit; not exactly one rebuild, last; any save."""
    problems: List[str] = []
    known = set(bound) | {"asm"}
    if job == JOB_ASSEMBLY_BUILD:
        if not ops or not isinstance(ops[0], NewAssembly):
            problems.append("An assembly.build change starts by making the assembly.")
        problems.extend(BuildPlan(layout.ASSEMBLY_KIND, "", tuple(ops)).check())
    elif any(isinstance(op, (NewAssembly, base.NewPart)) for op in ops):
        problems.append("An assembly.edit change makes no document.")
    if ops and [i for i, op in enumerate(ops) if isinstance(op, Rebuild)] != [len(ops) - 1]:
        problems.append("A change rebuilds once, as its last step.")
    for op in ops:
        if isinstance(op, SaveAs):
            problems.append("A change never saves.")
        if isinstance(op, base.AddComponent):
            known.add(op.id)
            continue
        used: Tuple[str, ...] = ()
        if isinstance(op, (base.Place, base.Fix, base.Unfix)):
            used = (op.component,)
        elif isinstance(op, Mate):
            used = tuple(ref.partition(":")[0] for ref in (op.a, op.b))
        for handle in used:
            if handle not in known:
                problems.append(f"{type(op).__name__} uses {handle!r}, which is neither inserted by this change nor "
                                "one the box holds.")
    return list(dict.fromkeys(problems))
