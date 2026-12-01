"""M4's pure half: what an assembly inspection asks SW-Agent's worker for, what the worker reads back, and how Python
judges it (docs/PLAN-MCP.md §1.2 ``gear_check``, §2.2 "C# reads; Python judges", §2.3 ``assembly.read`` and
``assembly.turn``, §2.8, phase M4).

Two checks, each usable on its own or together, in an assembly this server made (M2) or in the user's (M3):

* **Interference**, *static* (the assembly where it stands) or *moving* (at the turn test's start and at its step,
  inside the no-net-change scope, before the drive is set back). A gear mate made with the wrong Flip passes a static
  check: the gears were placed in phase. Only turning shows it (see :data:`REFERENCES`).
* **The turn test on demand** (``gear_check {turn}``): one gear driven by a step, every gear of its train read
  against the kinematics, everything put back. The C# judges inside the job (§2.8, ``TurnTestRun.Judge``) and Python
  reports from the same readings. :func:`job_turn_rule` mirrors the C# rule as it stands, held to its source text and
  to shared vectors by tests. The job and :func:`judge_turn` both fail a turn whose final pose cannot be
  distinguished from standing still or from turning the other way.

**Counts are not pairs.** SolidWorks gives one interference per *region of contact*, not per pair of components:
two gears turned half a pitch gave three, each between the same two components (``swcom.Session.interferences``,
gearbox_smoke 2026-11-13); the ring pair with the wrong Flip gave four (:data:`REFERENCES`). A reading therefore
keeps SolidWorks' own count (``GetInterferenceCount``), the items listed (``GetInterferences``), and the pairs they
merge into (``swbuild._clashes``' rule). A sentence names which it counts, and a reference is compared on the
quantity it measured: a region count against a region count, never against pairs.

**What has been measured, and what has not (2026-12-01).** Nothing here has run through SW-Agent or the C# library.
The interference readings behind this module were made by the desktop path (pywin32, late-bound): the static
half-pitch controls on SolidWorks 2026 and 2024, the moving readings (gear_pairs_check) on 2026 only, and the
components' names on 2026 only (:data:`REFERENCES`). SW-Agent's own experiment 6 (SPEC/09 *Measured assembly
mechanisms*; ``docs/spikes/09-assembly-edits.md``), on 32.5.0 and 34.1.1, found two things that shape everything
below:

1. **The check is scoped by the selection.** With a plane selected it returned *zero* interferences. With the two
   intersecting components selected it returned one. So a check run over whatever the user has selected can say
   "no clash" falsely. The job must clear the selection, or select exactly the components asked for, say which it
   did, and count the selection again just before each check (the drive mate selects planes on its way). A reading
   that does not say so is refused (:func:`judge_interference`). A check of chosen components looked only among
   them, and every sentence it gives says so. That an *empty* selection checks
   every top-level component rests on the desktop path's runs, whose logs did not read the selection; in C# it is
   UNPROVEN (:data:`WORKER_NEEDS`).
2. **It is not a verified read.** Both calls cleared the selection and set the assembly's save flag. So interference
   runs as a live assembly edit with ``expectNoNetChange`` (SPEC/09's implementation sequence, step 4), never as
   ``assembly.read`` (:data:`INTERFERENCE_IS_VERIFIED_READ`). The job puts the selection back itself and says
   whether it could. The save flag cannot be put back, and the result says so. PLAN-MCP M4's demonstrable asks for
   "every open document, save flag and selection as before the read". The save flag part cannot be met as written.

**Occurrence identity before targeted checks.** The worker finds top-level components by ``Name2``. Before taking
the selection or making a drive, it checks each selected or driven target and the drive-reference component against
its SW-Agent occurrence identity. The resolver follows the pinned host's reference format and SolidWorks persistent
reference comparison at 690c698. A replacement with the same name and file fails that comparison. Python verifies
the same identity, name and expected file from the change's receipt. Interferences themselves carry ``Name2``;
Python uses the receipt to attribute names to gears and treats a clash as the user's own only when that receipt
confirmed every box gear's name (:func:`judge_interference`).

**A failed job's readings are never judged.** :func:`reading_from_result` takes a reading only from a result that ran
clean, for the request's ``requestKey`` and job kind, in its assembly, and only when it answers what was asked
(:func:`check_reading`): a turn asked for and missing, or a turn or interference not asked for and present, refuses
the whole reading. :func:`judge_inspection` judges it whole, the user's selection included (:func:`judge_selection`:
put back by the job's word, its count the same after as before; Python sees counts, never which objects). A failed
change is said by
:func:`judge_failed_change` from what SW-Agent published (``assemblyDifference``): what it left made (a drive mate),
changed (a drive global) or moved, and never "clear".

No SolidWorks module is imported: not ``swbuild`` or ``swcom`` (and so never ``pythoncom``). Where the desktop path's
rule lives in one of them it is mirrored here and held to the original by tests: :func:`turn_between`
(``swbuild.turn_between``), :func:`merge` (``swbuild._clashes``), :func:`clash_line` (``swbuild._clash_line``).
Millimetres, mm³ and degrees at the boundary; the worker's raw transforms are metres and are converted in one place
(``locators.frame_from_transform``).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .. import findings
from ..store import same_path
from . import locators
from .assembly_plan import FRAME_TOLERANCE, TURN_DISCRIMINATION_DEG, TurnTest, turn_is_discriminating
from .locators import COMPONENT, LocatorError, frame_from_transform, parse_identity
from .model import MAX_JOB_BYTES, SCHEMA, check_request_key
from .parts import LIBRARY_NAME, MIN_LIBRARY_VERSION

INSPECTION_SCHEMA = 1

# SPEC/09 experiment 6, on 32.5.0 and 34.1.1: InterferenceDetectionManager cleared the selection and set the
# assembly's save flag, so it fails the verified-read contract and runs as a live edit with no net change.
INTERFERENCE_IS_VERIFIED_READ = False
JOB_INTERFERENCE = "assembly.edit"      # interference alone: a live edit whose whole change is in the scope
JOB_TURN = "assembly.turn"              # the turn test on demand, with or without interference at its positions

SCOPE_ASSEMBLY = "assembly"             # nothing selected: every top-level component (desktop path, UNPROVEN in C#)
SCOPE_COMPONENTS = "components"         # exactly the named components selected (SPEC/09 experiment 6's pair)
SCOPES = (SCOPE_ASSEMBLY, SCOPE_COMPONENTS)

AT_STATIC = "static"                    # where the assembly stands
AT_DRIVE_START = "drive-start"          # §2.8 step 2: the drive made and rebuilt, before the step
AT_DRIVE_STEP = "drive-step"            # §2.8 step 3: after the step, before setting back
POSITIONS = (AT_STATIC, AT_DRIVE_START, AT_DRIVE_STEP)
MOVING = (AT_DRIVE_START, AT_DRIVE_STEP)

POSE_TOLERANCE = 1e-6                   # swbuild.POSE_TOLERANCE: turn_between's per-entry test of "a turn about Z"
#: The IComponent2.GetSuppression2 states a component is taken as checked in: fully resolved (2), the state every
#: gear component read in (findings.COMPONENTS_RESOLVED_AFTER_REOPEN). Suppressed (0) and lightweight (1, 4) are not
#: checked; resolved (3) has not been seen on a gear, so it is not taken as checked either.
CHECKED_STATES = (locators.FULLY_RESOLVED,)
#: §2.8 step 6: back "to 1e-9 m and 1e-9 on a rotation entry". The origin is held to the turn test's
#: ``back_tolerance_mm`` (1e-6 mm, the same 1e-9 m); a rotation entry is a plain number and is held to this, SW-Agent's
#: own ``AgentAssemblySnapshot.DefaultTolerance`` (``locators.TRANSFORM_TOLERANCE``), never to a length.
BACK_ROTATION_TOLERANCE = locators.TRANSFORM_TOLERANCE
#: The loosest ``back_tolerance_mm`` a turn test is judged with: §2.8 step 6's 1e-9 m, the planner's own
#: ``assembly_plan.FRAME_TOLERANCE``.
MAX_BACK_TOLERANCE_MM = FRAME_TOLERANCE

#: The C# assembly job reader's envelope (``AssemblyJobReader.RequiredKeys``; ``JobReader.PlanKeys``), which an
#: inspection job keeps so that one reader reads both, and which ``assembly_service`` sends for M2's changes.
#: An inspection adds ``inspect`` and includes ``turnTest`` when asked. ``testHooks`` is the development bundle's
#: deliberate fault for a mesh.
JOB_KEYS = ("schema", "job", "requestKey", "library", "plan", "components", "senses", "frames", "locators")
JOB_OPTIONAL_KEYS = ("turnTest", "inspect")
#: §2.3's ``library``, as the part job (``parts``) and ``assembly_service`` send it and ``AssemblyJobReader.Library``
#: holds it: this library's name and the oldest version that may run the job.
LIBRARY = {"name": LIBRARY_NAME, "minVersion": MIN_LIBRARY_VERSION}
PLAN_KIND = "assembly"                  # AssemblyFindings.AssemblyKind
DRIVE_ANGLE_SLACK = 1e-6                # AssemblyFindings.AngleSlack: |driveTurnDeg| against |stepDeg|


class InspectionError(ValueError):
    """An inspection that cannot be asked for, or a reading that cannot be taken as one. A full sentence."""


# -- mirrors of the desktop path's rules (held to the originals by tests) -----------------------------------------


def turn_between(rotation_a: Sequence[float], rotation_b: Sequence[float],
                 tolerance: float = POSE_TOLERANCE) -> Optional[float]:
    """``swbuild.turn_between``, mirrored: the turn about frame a's own Z that takes rotation a to rotation b, in
    radians in (-π, π], or None when they differ otherwise. Rotations are 9 numbers by rows."""
    ra = [[float(rotation_a[i * 3 + j]) for j in range(3)] for i in range(3)]
    rb = [[float(rotation_b[i * 3 + j]) for j in range(3)] for i in range(3)]
    m = [[sum(ra[k][i] * rb[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    turn = math.atan2(m[1][0], m[0][0])
    c, s = math.cos(turn), math.sin(turn)
    about_z = ((c, -s, 0.0), (s, c, 0.0), (0.0, 0.0, 1.0))
    if any(abs(m[i][j] - about_z[i][j]) > tolerance for i in range(3) for j in range(3)):
        return None
    return turn


@dataclass(frozen=True)
class Pair:
    """Every interference item between the same components, merged (``swbuild.Clash`` plus what a count needs).
    ``components`` are Name2s as SolidWorks gave them (``()``: not named); ``gears`` the box's gear id for each where
    one is known, else ``""``; ``regions`` how many items merged into it; ``volume_mm3`` their sum."""

    components: Tuple[str, ...]
    gears: Tuple[str, ...]
    regions: int
    volume_mm3: float

    @property
    def kind(self) -> str:
        """``"gears"`` (every component a box gear), ``"gear and other"``, ``"others"`` (none is), or
        ``"unnamed"``."""
        if not self.components:
            return "unnamed"
        known = [g for g in self.gears if g]
        if len(known) == len(self.components):
            return "gears"
        return "gear and other" if known else "others"


def merge(items: Sequence[Tuple[Sequence[str], float]], gear_of: Mapping[str, str]) -> List[Pair]:
    """``swbuild._clashes``, mirrored, keeping the region count: items between the same set of components are one
    pair, in the order first met, volumes summed; unnamed items are kept apart (nothing says they are one pair)."""
    merged: Dict[object, Pair] = {}
    for index, (names, volume) in enumerate(items):
        names = tuple(names)
        key: object = frozenset(names) if names else index
        if key in merged:
            p = merged[key]
            merged[key] = Pair(p.components, p.gears, p.regions + 1, p.volume_mm3 + float(volume))
        else:
            merged[key] = Pair(names, tuple(gear_of.get(n, "") for n in names), 1, float(volume))
    return list(merged.values())


def clash_line(pair: Pair) -> str:
    """``swbuild._clash_line``, mirrored, over a :class:`Pair` (a gear's id where known, else its Name2)."""
    names = [g or c for g, c in zip(pair.gears, pair.components)]
    if not names:
        return (f"an interference of {pair.volume_mm3:.3f} mm³ between components SolidWorks did not name; "
                "look at each mesh")
    if len(names) == 1:
        return f"{names[0]} interferes, {pair.volume_mm3:.3f} mm³; look where it meets the others"
    listed = ", ".join(names[:-1]) + f" and {names[-1]}"
    return f"{listed} interfere, {pair.volume_mm3:.3f} mm³; look where they meet"


# -- the request ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class BoxComponent:
    """One component of the box in the assembly: ``handle`` as the box's plans name it (``gear1``, ``layout``),
    ``identity`` SW-Agent's (``assembly-object:<documentRef>:component:<token>``), ``name`` its Name2 as SW-Agent last
    described it, and ``gear`` the box's gear id (``""`` for the layout part). ``path`` is the expected part file.
    Targeted checks send the identity and path to the worker for verification."""

    handle: str
    identity: Optional[str]
    name: str
    gear: str = ""
    path: str = ""


@dataclass(frozen=True)
class InterferenceRequest:
    """``scope`` :data:`SCOPE_ASSEMBLY` (the worker clears the selection, then checks) or :data:`SCOPE_COMPONENTS`
    (the worker selects exactly ``components``, by handle, then checks); ``at`` the positions to check, from
    :data:`POSITIONS` (a moving position needs a turn in the same request); ``restore_selection``: put the user's
    selection back after and say whether it is back. It is always true: :func:`inspection_request` refuses false."""

    scope: str = SCOPE_ASSEMBLY
    at: Tuple[str, ...] = (AT_STATIC,)
    components: Tuple[str, ...] = ()
    restore_selection: bool = True


@dataclass(frozen=True)
class InspectionRequest:
    """One inspection job: its ``job`` kind (:data:`JOB_TURN` when it turns, else :data:`JOB_INTERFERENCE`), the
    assembly (``document_ref``), the box's ``components`` it may refer to, and what to check."""

    request_key: str
    document_ref: str
    components: Tuple[BoxComponent, ...]
    interference: Optional[InterferenceRequest] = None
    turn: Optional[TurnTest] = None

    @property
    def job(self) -> str:
        return JOB_TURN if self.turn is not None else JOB_INTERFERENCE

    def component(self, handle: str) -> Optional[BoxComponent]:
        return next((c for c in self.components if c.handle == handle), None)

    def gear_of_name(self) -> Dict[str, str]:
        """Each box gear's Name2 -> gear id, as the request carries it."""
        return {c.name: c.gear for c in self.components if c.gear}

    def params(self) -> Dict[str, Any]:
        """SW-Agent's ``params`` for the change: the whole change under no net change (SPEC/09 X3.2); nothing may
        move for good, the box's gears included, so ``mayChange`` is empty."""
        identities = [c.identity for c in self.components if c.identity]
        try:
            return locators.live_edit_params(self.document_ref, [], identities, expect_no_net_change=True)
        except LocatorError as exc:
            raise InspectionError(str(exc)) from None

    def to_data(self) -> Dict[str, Any]:
        """The job in the C# assembly reader's envelope (PLAN-MCP §2.3, ``AssemblyJobReader``): every key it
        requires, ``library`` as :data:`LIBRARY`, the plan with no ops (an inspection makes nothing), no component bindings, senses, frames or
        locators; ``turnTest`` exactly as ``TurnTest.to_data`` writes it for a mesh's job, so the reader's own
        ``TurnTest`` reads it; and ``inspect``, the one key it adds (the box's components by Name2, and the
        interference asked for)."""
        data: Dict[str, Any] = {
            "schema": SCHEMA, "job": self.job, "requestKey": self.request_key, "library": dict(LIBRARY),
            "plan": {"kind": PLAN_KIND, "recipe": "", "ops": []},
            "components": {}, "senses": {}, "frames": {}, "locators": [],
        }
        if self.turn is not None:
            data["turnTest"] = turn_data(self.turn)
        targets = set(target_handles(self.interference, self.turn))
        rows = []
        for c in self.components:
            row = {"handle": c.handle, "name": c.name, "gear": c.gear}
            if c.handle in targets:
                row["identity"] = c.identity
                if c.path:
                    row["path"] = c.path
            rows.append(row)
        inspect: Dict[str, Any] = {"schema": INSPECTION_SCHEMA, "components": rows}
        if self.interference is not None:
            i = self.interference
            inspect["interference"] = {
                "scope": i.scope, "at": list(i.at), "components": list(i.components),
                "restoreSelection": i.restore_selection,
                "options": [[name, value] for name, value in findings.INTERFERENCE_OPTIONS],
            }
        data["inspect"] = inspect
        return data

    def to_text(self) -> str:
        text = json.dumps(self.to_data(), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if len(text.encode("utf-8")) > MAX_JOB_BYTES:
            raise InspectionError(f"The inspection job is {len(text.encode('utf-8'))} bytes, over the "
                                  f"{MAX_JOB_BYTES} a job may be.")
        return text


def turn_data(test: TurnTest) -> Dict[str, Any]:
    """A :class:`~gear_generator.jobs.assembly_plan.TurnTest` as the job carries it (§2.3 ``turnTest``): exactly
    ``TurnTest.to_data``, the form ``AssemblyJobReader.TurnTestKeys`` reads strictly. Python's own "not told" margin
    (:data:`TURN_DISCRIMINATION_DEG`) is not sent: the reader would refuse a key it does not know."""
    return test.to_data()


def inspection_request(request_key: str, document_ref: str, components: Sequence[BoxComponent], *,
                       interference: Optional[InterferenceRequest] = None,
                       turn: Optional[TurnTest] = None) -> InspectionRequest:
    """An inspection job, checked before anything is sent. Raises :class:`InspectionError` naming the problem."""
    try:
        check_request_key(request_key)
        locators.check_document_ref(document_ref)
    except (ValueError, LocatorError) as exc:
        raise InspectionError(str(exc)) from None
    if interference is None and turn is None:
        raise InspectionError("An inspection checks interference, turns the train, or both; this one asks for "
                              "neither.")
    components = tuple(components)
    for what, values in (("handle", [c.handle for c in components]), ("name", [c.name for c in components]),
                         ("identity", [c.identity for c in components if c.identity is not None])):
        blank = [v for v in values if not str(v).strip()]
        if blank:
            raise InspectionError(f"A component of the box has no {what}; each needs one.")
        twice = sorted({v for v in values if values.count(v) > 1})
        if twice:
            raise InspectionError(f"The {what} {twice[0]!r} is given for two components of the box.")
    for c in components:
        if "/" in c.name:
            raise InspectionError(f"{c.handle} is given as {c.name!r}, the Name2 of a component inside a "
                                  "subassembly; the job finds the box's components among the top-level ones.")
    targets = set(target_handles(interference, turn))
    for c in components:
        if c.identity is None:
            if c.handle in targets:
                raise InspectionError(f"{c.handle} has no resolved SW-Agent identity for a targeted check.")
            continue
        try:
            parse_identity(c.identity, document_ref, COMPONENT)
        except LocatorError as exc:
            raise InspectionError(f"{c.handle}: {exc}") from None
    gears = [c.gear for c in components if c.gear]
    if len(set(gears)) != len(gears):
        raise InspectionError("A gear is given as two components of the box.")
    handles = {c.handle for c in components}
    if interference is not None:
        if interference.scope not in SCOPES:
            raise InspectionError(f"The interference scope is {interference.scope!r}, not one of "
                                  f"{', '.join(SCOPES)}.")
        at = tuple(interference.at)
        if not at or any(a not in POSITIONS for a in at) or len(set(at)) != len(at):
            raise InspectionError(f"Interference is checked at one or more of {', '.join(POSITIONS)}, each once; "
                                  f"{list(at)!r} is not that.")
        if any(a in MOVING for a in at) and turn is None:
            raise InspectionError("Interference while turning is checked at the turn test's positions, and this "
                                  "inspection does not turn the train.")
        if interference.scope == SCOPE_COMPONENTS:
            if not interference.components:
                raise InspectionError("A check of chosen components names them.")
            chosen = list(interference.components)
            unknown = [h for h in chosen if h not in handles]
            if unknown:
                raise InspectionError(f"The interference check names {unknown[0]!r}, which is not a component of "
                                      "the box; a user's component is checked through the whole assembly.")
            twice = sorted({h for h in chosen if chosen.count(h) > 1})
            if twice:
                raise InspectionError(f"The interference check names {twice[0]} twice; each chosen component is "
                                      "selected once.")
            # Judgement call (2026-12-01): SolidWorks checks among the selected components only (SPEC/09 experiment
            # 6), so one component alone, or none of the box's gears, is a check that cannot show a gear's clash.
            if len(chosen) < 2:
                raise InspectionError("A check of chosen components looks only among them, so it names two or more.")
            if not any(c.gear for c in components if c.handle in chosen):
                raise InspectionError("The chosen components include no gear of the box, so the check says nothing "
                                      "about the gears; check the whole assembly instead.")
        elif interference.components:
            raise InspectionError("A check of the whole assembly selects nothing, so it names no components.")
        # PLAN-MCP M4: "every open document, save flag and selection as before the read"; SPEC/09 step 4: the job
        # restores the selection and verifies it. An inspection that leaves the user's selection cleared is not sent.
        if interference.restore_selection is not True:
            raise InspectionError("An interference check puts the user's selection back afterwards (PLAN-MCP M4); "
                                  "one that leaves it cleared is not sent.")
    if turn is not None:
        _check_turn(turn, components)
    return InspectionRequest(request_key, document_ref, components, interference, turn)


def _check_turn(turn: TurnTest, components: Sequence[BoxComponent]) -> None:
    """The turn test against the box, and against what ``AssemblyJobReader.CheckTurnTest`` refuses that Python can
    know beforehand, so a job Python sends is not refused there for a fault of Python's. The drive's reference
    (the layout's Right plane, or the assembly's own plane, unproven) is the C# reader's to rule on."""
    handles = {c.handle for c in components}
    gears, hands = list(turn.gears), list(turn.handles)
    if not gears or len(gears) != len(hands):
        raise InspectionError("The turn test's gears and handles are not one handle per gear.")
    if len(set(gears)) != len(gears) or len(set(hands)) != len(hands):
        raise InspectionError("The turn test names a gear or a handle twice.")
    missing = [h for h in hands if h not in handles]
    if missing:
        raise InspectionError(f"The turn test reads {missing[0]}, which is not given as a component of the box.")
    ref = turn.against.partition(":")[0]
    if ref != "asm" and ref not in handles:
        raise InspectionError(f"The turn test drives against {turn.against}, whose component is not given.")
    for g, h in zip(gears, hands):
        given = next(c for c in components if c.handle == h)
        if given.gear != g:
            raise InspectionError(f"The turn test reads {h} as {g}, and the box gives {h} as "
                                  f"{given.gear or 'no gear'}.")
    if turn.drive not in gears or hands[gears.index(turn.drive)] != turn.drive_handle:
        raise InspectionError(f"The turn test drives {turn.drive} as {turn.drive_handle}, which is not one of its "
                              "gears as named.")
    if turn.drive_plane.partition(":")[0] != turn.drive_handle:
        raise InspectionError(f"The turn test's drive plane {turn.drive_plane!r} is not a plane of "
                              f"{turn.drive_handle}.")
    numbers = (("stepDeg", turn.step_deg), ("startDeg", turn.start_deg), ("driveTurnDeg", turn.drive_turn_deg),
               ("toleranceRad", turn.tolerance_rad), ("backToleranceMm", turn.back_tolerance_mm))
    for what, value in numbers:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise InspectionError(f"The turn test's {what} is {value!r}, not a finite number.")
    if not (0.0 < abs(turn.step_deg) < 90.0):
        raise InspectionError(f"turnTestDeg is {turn.step_deg!r}; the turn test drives a gear by more than 0° and "
                              "less than 90°.")
    if abs(abs(turn.drive_turn_deg) - abs(turn.step_deg)) > DRIVE_ANGLE_SLACK:
        raise InspectionError("The turn test's drive turn is not its step; that is a fault in Gear Generator.")
    if not (turn.tolerance_rad > 0.0 and turn.back_tolerance_mm > 0.0):
        raise InspectionError("The turn test's tolerances are not above 0.")
    loose = _tolerance_problem(turn)
    if loose:
        raise InspectionError(loose)
    for g in gears:
        if g not in turn.ratio or g not in turn.expected_deg:
            raise InspectionError(f"The turn test gives no ratio or expected turn for {g}.")
        ratio, expected = turn.ratio[g], turn.expected_deg[g]
        if abs(ratio * turn.drive_turn_deg - expected) > 1e-9 * max(1.0, abs(expected)):
            raise InspectionError(f"The turn test's expected turn for {g} is not its ratio times the drive's turn; "
                                  "that is a fault in Gear Generator.")
        if not all(turn_is_discriminating(value) for value in
                   (expected, ratio * turn.drive_turn_deg, ratio * turn.step_deg)):
            raise InspectionError(f"{g}'s expected turn cannot be distinguished from standing still or turning "
                                  "the other way. Choose another turnTestDeg.")
    if turn.ratio[turn.drive] != 1.0:
        raise InspectionError(f"The turn test gives the drive {turn.drive} the ratio {turn.ratio[turn.drive]!r} to "
                              "itself, not 1.")


def _tolerance_problem(turn: TurnTest) -> str:
    """Why the turn test's tolerances are too loose for Python to judge it, or ``""``.

    ``tolerance_rad``: a gear's turn is "right" within it of the expected turn and "the wrong way" within it of the
    reverse, and the "not told" rule keeps only turns whose expected pose and reverse pose (and standing still) are
    more than :data:`TURN_DISCRIMINATION_DEG` apart. The two bands are apart only while twice the tolerance is under
    that margin; at 2° a wheel expected at -179.2° that turned +179.2° would read as right. ``back_tolerance_mm``: §2.8
    step 6 holds every origin back to 1e-9 m (``assembly_plan.FRAME_TOLERANCE``, 1e-6 mm); a looser one would call a
    gear back that is not, and would let a gear's origin drift during the step and still be read as a turn."""
    if not 2.0 * math.degrees(turn.tolerance_rad) < TURN_DISCRIMINATION_DEG:
        return (f"The turn test's toleranceRad is {turn.tolerance_rad!r}; a turn is judged right or the wrong way "
                f"only under {math.radians(TURN_DISCRIMINATION_DEG / 2.0):.6g} rad (half the "
                f"{TURN_DISCRIMINATION_DEG:g}° that tells a turn from its reverse), so it is not judged.")
    if not turn.back_tolerance_mm <= MAX_BACK_TOLERANCE_MM:
        return (f"The turn test's backToleranceMm is {turn.back_tolerance_mm!r}; PLAN-MCP §2.8 step 6 holds every "
                f"frame back to 1e-9 m ({MAX_BACK_TOLERANCE_MM:g} mm), so it is not judged.")
    return ""


# -- the reading ----------------------------------------------------------------------------------------------------

#: The keys of the worker's reading (``read.inspection`` in the job's result), each documented in WORKER_NEEDS.
READING_KEYS = ("schema", "components", "selection", "interference", "turn")
COMPONENT_KEYS = ("handle", "name", "found", "visible", "suppression")
SELECTION_KEYS = ("before", "clearedForCheck", "restored", "after")
INTERFERENCE_KEYS = ("at", "scope", "selectedCount", "selected", "optionsSet", "count", "items")
ITEM_KEYS = ("components", "volumeMm3")
TURN_KEYS = ("driveMade", "driveError", "startReadDeg", "stepReadDeg", "frames", "removed")
FRAME_KEYS = ("start", "step", "back")
REMOVED_KEYS = ("global", "equation", "mate")


@dataclass(frozen=True)
class ComponentRead:
    """A box component as the job found it by Name2: whether it was ``found`` (exactly one top-level component of
    that name), ``visible``, and its ``suppression`` (GetSuppression2)."""

    handle: str
    name: str
    found: bool
    visible: bool
    suppression: int

    @property
    def checked(self) -> bool:
        """Whether an interference check covers it: found, shown, fully resolved. ``IgnoreHiddenBodies`` is on
        (``findings.INTERFERENCE_OPTIONS``), so a hidden one is taken as not checked."""
        return self.found and self.visible and self.suppression in CHECKED_STATES


@dataclass(frozen=True)
class SelectionRead:
    """The selection around the check: how many objects were selected ``before``; whether the job cleared it
    before a whole-assembly check (``cleared_for_check``); whether it put it back (``restored``: None when the job did
    not say, which fails a check that asked it to: :func:`judge_selection`); how many are selected ``after``. A
    ``restored`` true with ``after`` not ``before`` is refused as contradicting itself."""

    before: int
    cleared_for_check: bool
    restored: Optional[bool]
    after: int


@dataclass(frozen=True)
class InterferenceRead:
    """One interference check: where (``at``), the ``scope`` the job used; ``selected_count``, how many objects of any
    kind were selected just before *this* check (GetSelectedObjectCount2(-1), read after the job cleared or chose the
    selection and immediately before the check: making the drive mate selects planes, so a count taken once per
    reading says nothing about the moving positions); ``selected``, the components among them by Name2 (empty for a
    whole-assembly check); the options it set, as read back after setting; SolidWorks' ``count``
    (GetInterferenceCount) and each item listed (GetInterferences: its components' Name2s, ``()`` when not read, and
    its volume in mm³)."""

    at: str
    scope: str
    selected_count: int
    selected: Tuple[str, ...]
    options_set: Tuple[Tuple[str, bool], ...]
    count: int
    items: Tuple[Tuple[Tuple[str, ...], float], ...]


@dataclass(frozen=True)
class TurnRead:
    """The turn test's readings: whether the drive was made (``drive_error`` SolidWorks' refusal when not), the
    drive's angle read at the start and after the step (degrees), each component's raw 16-number transform (metres,
    as ``Transform2.ArrayData`` gives it) at ``start``, ``step`` and ``back`` by handle, and whether the drive's
    global, equation and mate were each removed."""

    drive_made: bool
    drive_error: str
    start_read_deg: Optional[float]
    step_read_deg: Optional[float]
    frames: Mapping[str, Mapping[str, Optional[Tuple[float, ...]]]]
    removed: Mapping[str, bool]


@dataclass(frozen=True)
class InspectionRead:
    components: Tuple[ComponentRead, ...]
    selection: Optional[SelectionRead]
    interference: Tuple[InterferenceRead, ...]
    turn: Optional[TurnRead]


def _strict(data: Any, keys: Sequence[str], what: str, optional: Sequence[str] = ()) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise InspectionError(f"{what} is not an object.")
    missing = [k for k in keys if k not in data]
    unknown = sorted(set(data) - set(keys) - set(optional))
    if missing or unknown:
        said = (["lacks " + ", ".join(missing)] if missing else []) + (["names " + ", ".join(unknown)] if unknown
                                                                       else [])
        raise InspectionError(f"{what} {' and '.join(said)}.")
    return data


def _whole(value: Any, what: str, low: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < low:
        raise InspectionError(f"{what} is {value!r}, not a whole number of {low} or more.")
    return value


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise InspectionError(f"{what} is {value!r}, not a finite number.")
    return float(value)


def _flag(value: Any, what: str, nullable: bool = False) -> Optional[bool]:
    if value is None and nullable:
        return None
    if not isinstance(value, bool):
        raise InspectionError(f"{what} is {value!r}, not true or false.")
    return value


def _text(value: Any, what: str) -> str:
    if not isinstance(value, str):
        raise InspectionError(f"{what} is {value!r}, not text.")
    return value


def _names(value: Any, what: str) -> Tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise InspectionError(f"{what} is not a list of names.")
    return tuple(value)


def _transform(value: Any, what: str) -> Optional[Tuple[float, ...]]:
    if value is None:
        return None
    if not isinstance(value, list) or len(value) != 16:
        raise InspectionError(f"{what} is not 16 numbers.")
    return tuple(_number(v, what) for v in value)


def reading_from_data(data: Any) -> InspectionRead:
    """The worker's reading (``read.inspection``), strictly: every key present, no other, every value its type.
    Raises :class:`InspectionError`."""
    data = _strict(data, READING_KEYS, "The inspection reading")
    if data["schema"] != INSPECTION_SCHEMA or isinstance(data["schema"], bool):
        raise InspectionError(f"The inspection reading is schema {data['schema']!r}; this reads "
                              f"{INSPECTION_SCHEMA}.")
    if not isinstance(data["components"], list):
        raise InspectionError("The inspection reading's components is not a list.")
    components = []
    for item in data["components"]:
        item = _strict(item, COMPONENT_KEYS, "A component in the inspection reading")
        components.append(ComponentRead(_text(item["handle"], "A component's handle"),
                                        _text(item["name"], "A component's name"),
                                        bool(_flag(item["found"], "A component's found")),
                                        bool(_flag(item["visible"], "A component's visible")),
                                        _whole(item["suppression"], "A component's suppression")))
    handles = [c.handle for c in components]
    twice = sorted({h for h in handles if handles.count(h) > 1})
    if twice:
        raise InspectionError(f"The inspection reading reports {twice[0]} twice, so which row holds is not known.")
    selection = selection_from_data(data["selection"])
    if not isinstance(data["interference"], list):
        raise InspectionError("The inspection reading's interference is not a list.")
    checks = []
    for item in data["interference"]:
        item = _strict(item, INTERFERENCE_KEYS, "An interference check in the reading")
        at = _text(item["at"], "An interference check's at")
        if at not in POSITIONS:
            raise InspectionError(f"An interference check was made at {at!r}, which is not one of "
                                  f"{', '.join(POSITIONS)}.")
        options = item["optionsSet"]
        if not isinstance(options, list) or not all(isinstance(o, list) and len(o) == 2 and isinstance(o[0], str)
                                                    and isinstance(o[1], bool) for o in options):
            raise InspectionError(f"The options read back at {at} are not [name, true or false] pairs.")
        option_names = [o[0] for o in options]
        twice = sorted({n for n in option_names if option_names.count(n) > 1})
        if twice:
            raise InspectionError(f"The options read back at {at} give {twice[0]} twice, so which value it was set to "
                                  "is not known.")
        items = []
        if not isinstance(item["items"], list):
            raise InspectionError(f"The interference items at {at} are not a list.")
        for entry in item["items"]:
            entry = _strict(entry, ITEM_KEYS, f"An interference item at {at}")
            names = entry["components"]
            if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
                raise InspectionError(f"An interference item at {at} names its components other than as a list of "
                                      "Name2s.")
            if len(set(names)) != len(names):
                raise InspectionError(f"An interference item at {at} names {_and(names)}, one component twice, so "
                                      "it is not an interference between components.")
            volume = _number(entry["volumeMm3"], f"An interference's volume at {at}")
            if volume < 0:
                raise InspectionError(f"An interference at {at} has a negative volume, {volume!r} mm³.")
            items.append((tuple(names), volume))
        selected = item["selected"]
        if not isinstance(selected, list):
            raise InspectionError(f"The selection at {at} is not a list of names.")
        selected = _names(selected, f"The selection at {at}") if selected else ()
        if len(set(selected)) != len(selected):
            raise InspectionError(f"The selection at {at} names a component twice.")
        selected_count = _whole(item["selectedCount"], f"The selected-object count at {at}")
        if selected_count < len(selected):
            raise InspectionError(f"At {at} {selected_count} object(s) were counted selected and {len(selected)} "
                                  "components named as selected; the reading contradicts itself.")
        scope = _text(item["scope"], f"The scope at {at}")
        if scope not in SCOPES:
            raise InspectionError(f"The check at {at} was made in the scope {scope!r}, not one of {', '.join(SCOPES)}.")
        checks.append(InterferenceRead(at, scope, selected_count, selected,
                                       tuple((o[0], o[1]) for o in options),
                                       _whole(item["count"], f"The interference count at {at}"), tuple(items)))
    turn = None
    if data["turn"] is not None:
        t = _strict(data["turn"], TURN_KEYS, "The turn reading")
        frames: Dict[str, Dict[str, Optional[Tuple[float, ...]]]] = {}
        if not isinstance(t["frames"], Mapping):
            raise InspectionError("The turn reading's frames are not a map of handles.")
        for handle, triple in t["frames"].items():
            triple = _strict(triple, FRAME_KEYS, f"The frames of {handle}")
            frames[handle] = {k: _transform(triple[k], f"The {k} frame of {handle}") for k in FRAME_KEYS}
        removed = _strict(t["removed"], REMOVED_KEYS, "The turn reading's removed")
        turn = TurnRead(bool(_flag(t["driveMade"], "The turn reading's driveMade")),
                        _text(t["driveError"], "The turn reading's driveError"),
                        None if t["startReadDeg"] is None else _number(t["startReadDeg"], "The drive's start"),
                        None if t["stepReadDeg"] is None else _number(t["stepReadDeg"], "The drive's step"),
                        frames, {k: bool(_flag(removed[k], f"Whether the drive's {k} was removed"))
                                 for k in REMOVED_KEYS})
    return InspectionRead(tuple(components), selection, tuple(checks), turn)


def selection_from_data(data: Any) -> Optional[SelectionRead]:
    """Read independently reported selection restoration, including from a failed inspection."""
    if data is None:
        return None
    s = _strict(data, SELECTION_KEYS, "The inspection reading's selection")
    selection = SelectionRead(_whole(s["before"], "The selection before"),
                              bool(_flag(s["clearedForCheck"], "The selection's clearedForCheck")),
                              _flag(s["restored"], "The selection's restored", nullable=True),
                              _whole(s["after"], "The selection after"))
    if selection.restored is True and selection.after != selection.before:
        raise InspectionError(f"The job says it put the selection back, and counted {selection.before} object(s) "
                              f"selected before and {selection.after} after; the reading contradicts itself.")
    return selection


def reading_from_result(result: Any, request: InspectionRequest) -> InspectionRead:
    """The reading inside a landed ``jobs.result.JobResult`` (its ``read["inspection"]``), taken only from a job that
    ran clean, for this request, in this assembly.

    Refused: a result that was refused, is not ok, or names a failure (a failed job's reading is partial: the drive
    may not have been set back, a check may not have run, and nothing in it is judged as if it were sound; what a
    failed change left is :func:`judge_failed_change`'s); a result for another ``requestKey`` or job kind; one whose
    document reference is another assembly's (an empty one is SW-Agent's not yet handed to the job, as
    ``JobResult.document`` allows); one where SolidWorks refused the inspection reading itself (``read_errors``)."""
    if getattr(result, "refused", ""):
        raise InspectionError(f"The job was refused, so it read nothing: {result.refused}")
    failures = tuple(getattr(result, "failures", ()) or ())
    if getattr(result, "ok", None) is not True or failures:
        said = "; ".join(f"{what}: {why}" for what, why in failures) or "no failure was named"
        raise InspectionError(f"The job did not run clean ({said}), so its reading is not judged as a sound one; "
                              "say what the failed change left instead.")
    if getattr(result, "request_key", None) != request.request_key:
        raise InspectionError(f"The result is for request {getattr(result, 'request_key', None)!r}, not "
                              f"{request.request_key!r}.")
    if getattr(result, "job", None) != request.job:
        raise InspectionError(f"The result is for a {getattr(result, 'job', None)!r} job; this inspection was sent as "
                              f"{request.job!r}.")
    document = getattr(getattr(result, "document", None), "document_ref", "")
    if document and document != request.document_ref:
        raise InspectionError("The result names another assembly than the one the inspection was sent to.")
    errors = getattr(result, "read_errors", None) or {}
    if "inspection" in errors:
        raise InspectionError(f"SolidWorks did not give the inspection reading: {errors['inspection']}")
    read = getattr(result, "read", None)
    if not isinstance(read, Mapping) or "inspection" not in read:
        raise InspectionError("The job's result holds no inspection reading (read.inspection).")
    reading = reading_from_data(read["inspection"])
    check_reading(request, reading)
    return reading


def check_reading(request: InspectionRequest, reading: InspectionRead) -> None:
    """That the reading answers what was asked and nothing else, as a whole, before any part of it is judged. Raises
    :class:`InspectionError`.

    * A turn asked for (``assembly.turn``) must be in the reading: without it the drive may never have been made, so
      no moving check ran where it was meant to, the drive may still be in the assembly, and the "not told" rule never
      sees the gear it exists for. An interference verdict beside a missing turn is not taken.
    * A turn not asked for must not be: the job turned the train when it was sent only to look.
    * Interference checks not asked for must not be there either (each asked position is judged by
      :func:`judge_interferences`, which also refuses one asked and not read)."""
    if request.turn is not None and reading.turn is None:
        raise InspectionError("The turn test was asked for and the reading holds no turn, so whether the train was "
                              "turned, checked while turning and set back is not known; nothing in it is judged.")
    if request.turn is None and reading.turn is not None:
        raise InspectionError("The reading holds a turn, and this inspection did not ask the job to turn the train; "
                              "it is not a reading of this request.")
    if request.interference is None and reading.interference:
        raise InspectionError("The reading holds interference checks, and this inspection asked for none; it is not "
                              "a reading of this request.")
    targets = target_handles(request.interference, request.turn)
    if targets:
        problems = _row_problems(request, reading)
        found = {row.handle for row in reading.components if row.found}
        problems.extend(f"The job did not find the requested component {handle}." for handle in targets
                        if handle not in found)
        if problems:
            raise InspectionError(" ".join(problems))


# -- names to gears, through SW-Agent's receipt -----------------------------------------------------------------------


def _confirm_components(request: InspectionRequest, receipt: Mapping[str, Any],
                        components: Sequence[BoxComponent]) -> Tuple[Tuple[BoxComponent, ...], List[str]]:
    """Components confirmed by SW-Agent's receipt for the same change. Its ``occurrences``
    publish identity and Name2 together, after the act. A gear whose identity is not there word for word, or is there
    under another name than the request gave, or whose name another occurrence also bears, is left out, with a
    sentence. Python compares identity texts exactly; anything else is SW-Agent's to resolve (``locators``)."""
    occurrences = receipt.get("occurrences") if isinstance(receipt, Mapping) else None
    if not isinstance(occurrences, list):
        return (), ["SW-Agent's receipt lists no occurrences, so no component can be tied to the box."]
    try:
        read = [locators.occurrence_from_data(o, request.document_ref) for o in occurrences]
    except LocatorError as exc:
        raise InspectionError(f"SW-Agent's receipt has an occurrence that cannot be read: {exc}") from None
    names = [o.name for o in read]
    out: List[BoxComponent] = []
    notes: List[str] = []
    for c in components:
        label = f"{c.gear}'s component" if c.gear else c.handle
        matching = [o for o in read if o.identity.text == c.identity]
        if not matching:
            notes.append(f"{label} is not in SW-Agent's receipt under the identity the box holds.")
        elif len(matching) > 1:
            notes.append(f"SW-Agent's receipt repeats the identity of {label}.")
        elif matching[0].name != c.name:
            notes.append(f"{label} is named {matching[0].name} in SW-Agent's receipt (renamed since). "
                         f"The job was sent with {c.name}.")
        elif names.count(c.name) > 1:
            notes.append(f"The name {c.name} of {label} is borne by another component too.")
        elif c.path and not same_path(matching[0].path, c.path):
            notes.append(f"SW-Agent's receipt lists {label} under {c.name} from a different part file.")
        else:
            out.append(c)
    return tuple(out), notes


def names_from_receipt(request: InspectionRequest, receipt: Mapping[str, Any]) -> Tuple[Dict[str, str], List[str]]:
    """Map only names whose gear identities the same change's receipt corroborates."""
    confirmed, notes = _confirm_components(request, receipt, [c for c in request.components if c.gear])
    return {c.name: c.gear for c in confirmed}, notes


def target_handles(interference: Optional[InterferenceRequest], turn: Optional[TurnTest]) -> Tuple[str, ...]:
    """The components the worker explicitly acts on, including a component used as the drive reference."""
    handles = list(interference.components) if interference is not None else []
    if turn is not None:
        handles.extend(turn.handles)
        reference = turn.against.partition(":")[0]
        if reference != "asm":
            handles.append(reference)
    return tuple(dict.fromkeys(handles))


def target_problems(request: InspectionRequest, receipt: Mapping[str, Any]) -> Tuple[str, ...]:
    """Verify every named target against the same live edit's receipt before judging its readings."""
    targets = set(target_handles(request.interference, request.turn))
    if not targets:
        return ()
    selected = [c for c in request.components if c.handle in targets]
    _, problems = _confirm_components(request, receipt, selected)
    return tuple(problems)


# -- interference: the judgement ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class InterferenceVerdict:
    """One interference check, judged. ``count`` is SolidWorks' (regions of contact), ``pairs`` what they merge
    into. ``unchecked``: box gears the check did not cover. ``refused``: why the reading cannot be taken (then it
    says nothing about clashes). ``notes``: what the result says beside it."""

    at: str
    scope: str
    count: int
    pairs: Tuple[Pair, ...]
    unchecked: Tuple[str, ...] = ()
    refused: Tuple[str, ...] = ()
    notes: Tuple[str, ...] = ()
    names_confirmed: bool = False
    chosen: Tuple[str, ...] = ()        # a check of chosen components: them (gear id, else Name2); else ()

    @property
    def usable(self) -> bool:
        return not self.refused

    @property
    def whole_assembly(self) -> bool:
        """Whether the check looked at every component. A check of chosen components looked only among them: its
        :attr:`clear` says nothing about a gear rubbing anything else."""
        return self.scope == SCOPE_ASSEMBLY

    @property
    def regions(self) -> int:
        return sum(p.regions for p in self.pairs)

    def of_kind(self, kind: str) -> Tuple[Pair, ...]:
        return tuple(p for p in self.pairs if p.kind == kind)

    @property
    def gear_clashes(self) -> Tuple[Pair, ...]:
        """Pairs a box gear is or may be in: those naming one, unnamed ones, and, while the names are not confirmed
        by SW-Agent's receipt for *every* box gear (:func:`judge_interference`), every pair (a pair that looks like
        the user's alone may name a renamed gear, or one whose identity the receipt did not hold)."""
        if not self.names_confirmed:
            return self.pairs
        return tuple(p for p in self.pairs if p.kind in ("gears", "gear and other", "unnamed"))

    @property
    def clear(self) -> bool:
        """True only when the reading is usable, covered every box gear it was to check, and found nothing a gear
        may be in. Clashes among the user's own components alone do not make it unclear; they are noted. For a check
        of chosen components it is clear *among them* only (:attr:`whole_assembly`), and its sentences say so."""
        return self.usable and not self.unchecked and not self.gear_clashes

    def summary(self) -> str:
        where = {AT_STATIC: "where the assembly stands", AT_DRIVE_START: "with the drive made, before the step",
                 AT_DRIVE_STEP: "after the turn test's step"}[self.at]
        among = "" if self.whole_assembly else f" among the chosen components ({_and(self.chosen)})"
        rest = ("" if self.whole_assembly else
                "; only those were checked, so a clash with any other component was not looked for")
        if self.refused:
            return f"Interference{among} {where} could not be judged: " + " ".join(self.refused)
        if not self.pairs:
            said = f"No interference{among} {where}"
            if self.unchecked:
                said += f", but {_and(self.unchecked)} {'was' if len(self.unchecked) == 1 else 'were'} not checked"
            return said + rest + "."
        n = self.count
        p = len(self.pairs)
        return (f"SolidWorks counted {n} interference{'s' if n != 1 else ''}{among} {where} (one per region of "
                f"contact), between {p} {'pair' if p == 1 else 'pairs'} of components: "
                + "; ".join(clash_line(pair) for pair in self.pairs) + rest + ".")

    def lines(self) -> List[str]:
        """Log lines in the desktop path's form (``swbuild._interference_lines``), with the count beside them. A
        whole-assembly check keeps the desktop path's wording; a check of chosen components says it was one."""
        if self.refused:
            return [f"CHECK   interference could not be checked: {s}" for s in self.refused]
        out = []
        if not self.pairs:
            if self.unchecked:
                out.append(f"CHECK   interference not checked for {_and(self.unchecked)}")
            elif self.whole_assembly:
                out.append("ok      no interference between the gears")
            else:
                out.append(f"ok      no interference among the chosen components ({_and(self.chosen)}); "
                           "other components not checked")
            return out
        gear = self.gear_clashes
        among = "" if self.whole_assembly else " among the chosen components"
        out.append(f"{'CHECK  ' if gear else 'note   '} {self.count} interference region"
                   f"{'s' if self.count != 1 else ''}{among} in {len(self.pairs)} "
                   f"pair{'s' if len(self.pairs) != 1 else ''}")
        out.extend(f"CHECK   {clash_line(p)}" for p in gear)
        out.extend(f"note    {clash_line(p)} (not a gear of the box)" for p in self.pairs if p not in gear)
        return out


def judge_interference(request: InspectionRequest, reading: InspectionRead, check: InterferenceRead,
                       gear_of_name: Optional[Mapping[str, str]] = None) -> InterferenceVerdict:
    """One interference check against what was asked. ``gear_of_name``: Name2 -> gear id from
    :func:`names_from_receipt`. The names count as confirmed only when it ties *every* box gear to the Name2 the
    request gave it, and nothing else (it is then exactly :meth:`InspectionRequest.gear_of_name`). Anything less,
    ``None``, an empty map from a receipt with no occurrences, or a map missing one gear the receipt could not
    confirm, leaves the names unconfirmed: every pair is then taken as one a gear may be in, so a clash is never set
    aside as the user's own on the strength of a name the receipt did not tie to its gear. The verdict says which
    gears were not confirmed. (A box with no gear has nothing to confirm, and is unconfirmed too.)

    Refused, so nothing is said about clashes: component rows that are not the request's (a handle not asked for, or
    one reported under another Name2 than the request gave: the job then found another component than the box's); a
    check made at a position not asked for, or in another scope; a whole-assembly check with anything selected just
    before it (SPEC/09 experiment 6: the selection scopes the check, and making the drive mate selects planes), or
    with no account of the selection, or one the job did not say it cleared; a chosen-components check that selected
    other components than asked, or anything beside them; options read back otherwise than
    ``findings.INTERFERENCE_OPTIONS``; SolidWorks' count against the items listed (a partial list)."""
    asked = request.interference
    refused: List[str] = list(_row_problems(request, reading))
    notes: List[str] = []
    if asked is None or check.at not in asked.at:
        refused.append(f"the job checked at {check.at}, which was not asked for.")
    elif check.scope != asked.scope:
        refused.append(f"the job checked {check.scope!r}, and {asked.scope!r} was asked for.")
    if check.scope == SCOPE_ASSEMBLY:
        if check.selected_count or check.selected:
            refused.append(f"{max(check.selected_count, len(check.selected))} object(s) were selected just before the "
                           f"whole-assembly check at {check.at}, and SolidWorks checks only what is selected then "
                           "(SPEC/09 experiment 6).")
        if reading.selection is None:
            refused.append("the job did not say what was selected, and a check over the user's selection can miss "
                           "every clash (SPEC/09 experiment 6).")
        elif reading.selection.before and not reading.selection.cleared_for_check:
            refused.append(f"{reading.selection.before} object(s) were selected before the check and the job did not "
                           "clear them, so the check covered only those (SPEC/09 experiment 6).")
    elif check.scope == SCOPE_COMPONENTS and asked is not None:
        wanted = sorted(c.name for c in request.components if c.handle in asked.components)
        if sorted(check.selected) != wanted:
            refused.append(f"the job selected {_and(check.selected) or 'nothing'} for a check of "
                           f"{_and(wanted)}.")
        elif check.selected_count != len(wanted):
            refused.append(f"{check.selected_count} object(s) were selected just before the check at {check.at}, "
                           f"not only {_and(wanted)}; SolidWorks checks among everything selected then.")
    options = dict(check.options_set)
    expected = dict(findings.INTERFERENCE_OPTIONS)
    if options != expected:
        off = sorted(k for k in set(options) | set(expected) if options.get(k) != expected.get(k))
        refused.append(f"the options read back differ from findings.INTERFERENCE_OPTIONS ({', '.join(off)}).")
    if check.count != len(check.items):
        refused.append(f"SolidWorks counted {check.count} interference(s) and listed {len(check.items)}, so the "
                       "list is not whole.")
    unchecked: List[str] = []
    by_handle = {c.handle: c for c in reading.components}
    covered = asked.components if asked is not None and asked.scope == SCOPE_COMPONENTS else \
        tuple(c.handle for c in request.components)
    for c in request.components:
        if not c.gear or c.handle not in covered:
            continue
        r = by_handle.get(c.handle)
        if r is None or not r.checked:
            unchecked.append(c.gear)
            why = ("was not reported" if r is None else "was not found by its name" if not r.found else
                   "is hidden" if not r.visible else f"is not fully resolved (suppression {r.suppression})")
            notes.append(f"{c.gear} ({c.name}) {why}, so the check does not cover it.")
    names = request.gear_of_name()
    given = dict(gear_of_name) if gear_of_name is not None else None
    confirmed = bool(names) and given == names
    proven_names = {name: gear for name, gear in names.items() if given and given.get(name) == gear}
    pairs = () if refused else tuple(merge(check.items, proven_names))
    if pairs and not confirmed:
        if given is None:
            notes.append("The components' names were not confirmed by SW-Agent's receipt, so every interference is "
                         "taken as one a gear may be in.")
        else:
            missing = [c.gear for c in request.components if c.gear and given.get(c.name) != c.gear]
            extra = sorted(n for n in given if n not in names)
            why = (f"SW-Agent's receipt did not confirm the name of {_and(missing)}" if missing else
                   "no box gear is named" if not names else
                   f"the names given as confirmed include {_and(extra)}, which the box does not give to a gear")
            notes.append(f"{why}, so every interference is taken as one a gear may be in.")
    for p in pairs:
        if p.kind == "unnamed":
            notes.append(f"SolidWorks did not name the components of a {p.volume_mm3:.3f} mm³ interference, so it may "
                         "be a gear's.")
        elif p.kind == "others" and confirmed:
            notes.append(f"{clash_line(p)}: none of them is a gear of the box, so it is the assembly's own and not "
                         "laid to the gears.")
    return InterferenceVerdict(check.at, check.scope, check.count, pairs, tuple(unchecked), tuple(refused),
                               tuple(notes), confirmed, _chosen(request))


def _chosen(request: InspectionRequest) -> Tuple[str, ...]:
    """The chosen components of a chosen-components check, as a sentence names them (gear id, else Name2)."""
    asked = request.interference
    if asked is None or asked.scope != SCOPE_COMPONENTS:
        return ()
    return tuple(c.gear or c.name for c in request.components if c.handle in asked.components)


def _row_problems(request: InspectionRequest, reading: InspectionRead) -> List[str]:
    """What is wrong with the reading's component rows against the request: a row for a handle the request did not
    give, or under another Name2 than the request gave it (the job found some other component, so its coverage says
    nothing about the box's). A handle reported twice is refused already by :func:`reading_from_data`; a requested
    one not reported is not covered (:func:`judge_interference`)."""
    given = {c.handle: c for c in request.components}
    out = []
    for r in reading.components:
        c = given.get(r.handle)
        if c is None:
            out.append(f"the job reported a component {r.handle} ({r.name}), which the request did not give.")
        elif r.name != c.name:
            out.append(f"the job reported {r.handle} as {r.name}, and the request gave it as {c.name}, so it found "
                       "another component than the box's.")
    return out


def judge_interferences(request: InspectionRequest, reading: InspectionRead,
                        gear_of_name: Optional[Mapping[str, str]] = None) -> Tuple[InterferenceVerdict, ...]:
    """Every check the reading holds, in the order asked, and a refused verdict for any asked and not read."""
    asked = request.interference
    out = []
    seen = set()
    for check in reading.interference:
        if check.at in seen:
            out.append(InterferenceVerdict(check.at, check.scope, check.count, (),
                                           refused=(f"the job checked at {check.at} twice.",),
                                           chosen=_chosen(request)))
            continue
        seen.add(check.at)
        out.append(judge_interference(request, reading, check, gear_of_name))
    for at in (asked.at if asked is not None else ()):
        if at not in seen:
            out.append(InterferenceVerdict(at, asked.scope, 0, (), refused=(f"the job made no check at {at}.",),
                                           chosen=_chosen(request)))
    order = {a: i for i, a in enumerate(asked.at if asked is not None else POSITIONS)}
    return tuple(sorted(out, key=lambda v: order.get(v.at, len(order))))


# -- the user's selection: put back? ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class SelectionVerdict:
    """Whether the user's selection is as it was before the inspection, as far as the reading shows (PLAN-MCP M4:
    "selection as before the read"; SPEC/09 step 4: the job restores the selection and verifies it). ``asked``: the
    request had the job put it back (every interference check does). ``problems`` fail the inspection; ``notes`` say
    what the reading does not show. The reading holds counts and the job's own word: Python can check that as many
    objects are selected after as before, never that they are the same ones."""

    asked: bool
    before: Optional[int]
    after: Optional[int]
    restored: Optional[bool]
    problems: Tuple[str, ...] = ()
    notes: Tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.problems


def judge_selection(request: InspectionRequest, reading: InspectionRead) -> SelectionVerdict:
    """The selection after the inspection against before it. With interference asked (the check clears or replaces
    the selection: SPEC/09 experiment 6) the job must account for the selection and say it put it back; a reading
    with no account, no word, or ``restored: false`` fails. With only a turn asked the plan does not require an
    account, but making the drive selects planes: none is a note, and an account that shows the selection not back
    fails. A ``restored: true`` whose counts differ never reaches here (:func:`reading_from_data` refuses it)."""
    asked = request.interference is not None and request.interference.restore_selection
    s = reading.selection
    if s is None:
        if asked:
            return SelectionVerdict(True, None, None, None, problems=(
                "The job did not account for the selection, so whether the user's selection was put back after the "
                "interference check is not known.",))
        return SelectionVerdict(False, None, None, None, notes=(
            "The job did not account for the selection; making the turn test's drive selects planes, so whether the "
            "user's selection is as it was is not known.",))
    problems: List[str] = []
    notes: List[str] = []
    counts = f"{s.before} object(s) were selected before the inspection and {s.after} after"
    if s.restored is False:
        problems.append(f"The job could not put the user's selection back: {counts}.")
    elif s.restored is None:
        if asked:
            problems.append(f"The job did not say whether it put the user's selection back ({counts}).")
        elif s.after != s.before:
            problems.append(f"The user's selection is not as it was: {counts}.")
        else:
            notes.append(f"The job did not say whether it put the selection back; {s.before} object(s) are selected "
                         "after as before, which does not show they are the same ones.")
    elif s.before == 0:
        notes.append("Nothing was selected before the inspection, and nothing is after.")
    else:
        notes.append(f"The job says it put the user's selection back; {s.before} object(s) are selected after as "
                     "before. Python checked the count, not which objects.")
    return SelectionVerdict(asked, s.before, s.after, s.restored, tuple(problems), tuple(notes))


# -- the inspection as a whole ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class InspectionVerdict:
    """One inspection's reading, judged whole: each interference check asked (:func:`judge_interferences`), the turn
    when asked (:func:`judge_turn`), and the user's selection (:func:`judge_selection`). It covers the reading only:
    SW-Agent's receipt for the change (anything left made or moved, the save flag) is :func:`judge_no_net_change`'s,
    and a failed change is :func:`judge_failed_change`'s."""

    interference: Tuple[InterferenceVerdict, ...]
    turn: Optional[TurnVerdict]
    selection: SelectionVerdict

    @property
    def ok(self) -> bool:
        """Every interference check clear, the turn (when asked) right, and the selection put back. A check of chosen
        components is clear among them only (:attr:`whole_assembly`)."""
        return (all(v.clear for v in self.interference) and (self.turn is None or self.turn.ok)
                and self.selection.ok)

    @property
    def whole_assembly(self) -> bool:
        """Whether every interference check looked at the whole assembly (True when none was asked)."""
        return all(v.whole_assembly for v in self.interference)

    def lines(self) -> List[str]:
        out: List[str] = []
        for v in self.interference:
            out.extend(v.lines())
        if self.turn is not None:
            out.extend(self.turn.lines())
        out.extend(f"CHECK   {p}" for p in self.selection.problems)
        out.extend(f"note    {n}" for n in self.selection.notes)
        return out


def judge_inspection(request: InspectionRequest, reading: InspectionRead,
                     gear_of_name: Optional[Mapping[str, str]] = None) -> InspectionVerdict:
    """The whole reading against the request: :func:`check_reading` first (a turn asked and not read, or read and not
    asked, raises :class:`InspectionError`), then each part judged."""
    check_reading(request, reading)
    interference = (judge_interferences(request, reading, gear_of_name) if request.interference is not None
                    else ())
    turn = judge_turn(request.turn, reading.turn) if request.turn is not None and reading.turn is not None else None
    return InspectionVerdict(interference, turn, judge_selection(request, reading))


# -- the turn: the judgement ----------------------------------------------------------------------------------------

RIGHT = "right"
WRONG_WAY = "wrong way"
WRONG_RATIO = "wrong ratio"
NOT_TOLD = "not told"
OFF_AXIS = "off its axis"
NOT_READ = "not read"


@dataclass(frozen=True)
class GearTurn:
    """One gear of the train: its turn about its own +Z ``measured_deg`` (in (-180, 180]; None when not read or not a
    turn about its axis); ``expected_deg``, what it is held to as the job's rule holds it (the planned
    ``TurnTest.expected_deg`` where the drive's sense was measured, else its ratio times the drive's measured turn);
    ``status``; whether it came ``back`` to its start frame; and ``job_ok``, whether the C# rule as it stands
    (:func:`job_turn_rule`) passes it (None when that rule judged no gear)."""

    gear: str
    handle: str
    ratio: float
    expected_deg: Optional[float]
    measured_deg: Optional[float]
    status: str
    back: Optional[bool]
    job_ok: Optional[bool] = None


@dataclass(frozen=True)
class TurnVerdict:
    """The turn test judged. ``drive_deg``: the drive's measured turn about its own +Z. ``problems`` fail the check
    (§2.8's table); ``notes`` go beside it."""

    drive: str
    drive_deg: Optional[float]
    gears: Tuple[GearTurn, ...]
    problems: Tuple[str, ...] = ()
    notes: Tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.problems

    @property
    def stricter(self) -> Tuple[str, ...]:
        """Gears this verdict rejects even though the job's frame comparison passes them."""
        return tuple(g.gear for g in self.gears if g.job_ok is True and g.status != RIGHT)

    def lines(self) -> List[str]:
        out = []
        for g in self.gears:
            m = "not read" if g.measured_deg is None else f"{g.measured_deg:+.6f}°"
            e = "?" if g.expected_deg is None else f"{g.expected_deg:+.6f}°"
            word = "ok     " if g.status == RIGHT and g.back is not False else "CHECK  "
            out.append(f"{word} {g.gear} turned {m}, expected {e}: {g.status}"
                       + ("" if g.back is None else "; back" if g.back else "; NOT back"))
        out.extend(f"CHECK   {p}" for p in self.problems)
        return out


def _wrap(deg: float) -> float:
    """``deg`` into (-180, 180]."""
    out = math.fmod(deg, 360.0)
    if out <= -180.0:
        out += 360.0
    elif out > 180.0:
        out -= 360.0
    return out


def turn_status(measured_deg: float, expected_deg: float, tolerance_deg: float,
                discrimination_deg: float = TURN_DISCRIMINATION_DEG) -> str:
    """How a gear's measured turn stands against its expected one, both about its own +Z, poses modulo 360°:
    :data:`NOT_TOLD` when the expected turn cannot be told from standing still or from the reverse by two frames
    (within ``discrimination_deg``); else :data:`RIGHT` within ``tolerance_deg``, :data:`WRONG_WAY` when it matches
    the reverse, else :data:`WRONG_RATIO`. A ``tolerance_deg`` of half ``discrimination_deg`` or more is refused
    (:class:`InspectionError`): the "right" and "wrong way" bands would meet, and a reversed gear could read right."""
    if not 2.0 * tolerance_deg < discrimination_deg:
        raise InspectionError(f"A turn is judged to {tolerance_deg!r}°, which is not under half the "
                              f"{discrimination_deg!r}° that tells a turn from its reverse.")
    if not turn_is_discriminating(expected_deg, discrimination_deg):
        return NOT_TOLD
    if abs(_wrap(measured_deg - expected_deg)) <= tolerance_deg:
        return RIGHT
    if abs(_wrap(measured_deg + expected_deg)) <= tolerance_deg:
        return WRONG_WAY
    return WRONG_RATIO


@dataclass(frozen=True)
class JobTurnRule:
    """``TurnTestRun.Judge``'s verdict (csharp/GearGenerator.Assembly/TurnTestRun.cs), mirrored. ``judged`` is
    False when it compared no gear (a turn off its axis or tilted: the C# fails that gear and returns before
    comparing). By handle: ``measured_rad`` (None: off its axis or not a turn), ``want_rad`` and ``ok``.
    ``drive_step_ok``: its one extra check, that the drive turned by the step either way where its sense was not
    measured."""

    judged: bool
    measured_rad: Mapping[str, Optional[float]]
    want_rad: Mapping[str, float]
    ok: Mapping[str, bool]
    drive_step_ok: bool

    @property
    def passed(self) -> bool:
        return self.judged and self.drive_step_ok and all(self.ok.values())


def job_turn_rule(test: TurnTest, held: Mapping[str, locators.Frame],
                  driven: Mapping[str, locators.Frame]) -> JobTurnRule:
    """The C# rule as it stands, line for line in radians: a gear's turn is ``turn_between`` of its frames with the
    drive held and driven, taken only when its origin stayed within ``back_tolerance_mm``; it is held, modulo a whole
    turn (``Math.IEEERemainder``, ``math.remainder``), to ``tolerance_rad`` of ``expected_deg`` where the drive's sense
    was measured, else of ``ratio`` times the drive's measured turn. The expected pose must also be distinguishable
    from rest and from reverse."""
    measured: Dict[str, Optional[float]] = {}
    for h in test.handles:
        a, b = held[h], driven[h]
        off = max(abs(b.at[i] - a.at[i]) for i in range(3))
        turn = turn_between(a.rotation, b.rotation)
        measured[h] = turn if off <= test.back_tolerance_mm else None
    if any(v is None for v in measured.values()):
        return JobTurnRule(False, measured, {}, {}, True)
    step = test.step_deg * math.pi / 180.0
    drive = measured[test.drive_handle]
    assert drive is not None
    drive_step_ok = test.drive_sense_measured or not abs(abs(drive) - abs(step)) > test.tolerance_rad
    want: Dict[str, float] = {}
    ok: Dict[str, bool] = {}
    for g, h in zip(test.gears, test.handles):
        got = measured[h]
        assert got is not None
        expected = test.expected_deg[g] if test.drive_sense_measured else test.ratio[g] * math.degrees(drive)
        w = expected * (math.pi / 180.0)
        want[h] = w
        ok[h] = (turn_is_discriminating(expected)
                 and abs(math.remainder(got - w, 2.0 * math.pi)) <= test.tolerance_rad)
    return JobTurnRule(True, measured, want, ok, drive_step_ok)


def judge_turn(test: TurnTest, read: TurnRead) -> TurnVerdict:
    """The turn test of §2.8, judged from the readings: the job's own rule (:func:`job_turn_rule`), and beside it the
    checks the job makes elsewhere or not at all.

    The drive must have been made, its angle read at the start and after the step and moved by the step between
    them (an angle not read fails, never skips the check), and the drive turned by the step about its own axis
    (its sense held to ``drive_turn_deg`` only where ``drive_sense_measured``). Each gear of the train turned about
    its own axis, its origin where it was, by what the job's rule expects: ``expected_deg`` where the drive's sense was
    measured, else ``ratio`` times the drive's *measured* turn. Every gear back on its start frame, the origin to
    ``back_tolerance_mm`` and each rotation entry to :data:`BACK_ROTATION_TOLERANCE` (§2.8 step 6); the drive's
    global, equation and mate all removed; frames only for the gears the test reads. A gear whose turn two frames
    cannot tell (:func:`turn_status`) fails in both judges."""
    problems: List[str] = []
    notes: List[str] = []
    tol_deg = math.degrees(test.tolerance_rad)
    if test.drive_handle not in test.handles:
        raise InspectionError(f"The turn test's drive {test.drive_handle} is not among the gears it reads.")
    loose = _tolerance_problem(test)
    if loose:
        raise InspectionError(loose)
    unknown = sorted(h for h in read.frames if h not in test.handles)
    if unknown:
        problems.append(f"The reading holds frames for {_and(unknown)}, which the turn test does not read, so the job "
                        "read another train than it was sent.")
    if not read.drive_made:
        why = read.drive_error or "SolidWorks gave no reason"
        problems.append(f"The drive on {test.drive} could not be made ({why}), so the train cannot be turned; a "
                        "train meant to be held is meshed with turnTest: false.")
    left = [k for k in REMOVED_KEYS if not read.removed.get(k, False)]
    if left:
        problems.append(f"The turn test's {_and(left)} {'is' if len(left) == 1 else 'are'} still in the assembly "
                        f"({test.global_name}, {test.mate_name}).")
    if not read.drive_made:
        gears = tuple(GearTurn(g, h, test.ratio[g], None, None, NOT_READ, None)
                      for g, h in zip(test.gears, test.handles))
        return TurnVerdict(test.drive, None, gears, tuple(problems), tuple(notes))
    if read.start_read_deg is not None and read.step_read_deg is not None:
        stepped = read.step_read_deg - read.start_read_deg
        if abs(stepped - test.step_deg) > tol_deg:
            problems.append(f"The drive's angle moved {stepped:.6f}°, not the {test.step_deg:.6f}° asked.")
    else:
        unread = _and([w for w, v in (("at the start", read.start_read_deg), ("after the step", read.step_read_deg))
                       if v is None])
        problems.append(f"The drive's angle was not read {unread}, so that the drive was set by the "
                        f"{test.step_deg:.6f}° step is not shown.")

    def frames(handle: str):
        triple = read.frames.get(handle) or {}
        out = {}
        for key in FRAME_KEYS:
            raw = triple.get(key)
            if raw is None:
                out[key] = None
                continue
            try:
                out[key] = frame_from_transform(raw, handle)
            except LocatorError as exc:
                raise InspectionError(str(exc)) from None
        return out

    def turned(f) -> Tuple[Optional[float], str]:
        if f["start"] is None or f["step"] is None:
            return None, NOT_READ
        moved = max(abs(a - b) for a, b in zip(f["start"].at, f["step"].at))
        if moved > test.back_tolerance_mm:
            return None, OFF_AXIS
        turn = turn_between(f["start"].rotation, f["step"].rotation)
        if turn is None:
            return None, OFF_AXIS
        return math.degrees(turn), ""

    read_frames = {h: frames(h) for h in test.handles}
    rule = None
    if all(read_frames[h]["start"] is not None and read_frames[h]["step"] is not None for h in test.handles):
        rule = job_turn_rule(test, {h: read_frames[h]["start"] for h in test.handles},
                             {h: read_frames[h]["step"] for h in test.handles})
    drive_deg, why = turned(read_frames[test.drive_handle])
    drive_status = RIGHT
    if drive_deg is None:
        problems.append(f"The drive's own turn could not be read ({test.drive} {why}), so no gear can be judged.")
    else:
        if abs(abs(drive_deg) - abs(test.drive_turn_deg)) > tol_deg:
            drive_status = WRONG_RATIO
            problems.append(f"{test.drive} turned {drive_deg:+.6f}° for a step of {test.step_deg:.6f}°, not "
                            f"{abs(test.drive_turn_deg):.6f}° either way.")
        elif test.drive_sense_measured and abs(_wrap(drive_deg - test.drive_turn_deg)) > tol_deg:
            drive_status = WRONG_WAY
            problems.append(f"{test.drive} turned {drive_deg:+.6f}°, against the {test.drive_turn_deg:+.6f}° the "
                            "measured drive gives.")
        elif not test.drive_sense_measured:
            notes.append(f"Which way the drive turns {test.drive} is not measured for this start; each gear is judged "
                         f"against the drive's measured {drive_deg:+.6f}°.")
    out: List[GearTurn] = []
    for g, h in zip(test.gears, test.handles):
        f = read_frames[h]
        measured, why = turned(f)
        back = None
        if f["start"] is not None and f["back"] is not None:
            off_mm = max(abs(a - b) for a, b in zip(f["start"].at, f["back"].at))
            off_rot = max(abs(a - b) for a, b in zip(f["start"].rotation, f["back"].rotation))
            back = off_mm <= test.back_tolerance_mm and off_rot <= BACK_ROTATION_TOLERANCE
            if not back:
                if off_mm > test.back_tolerance_mm:
                    problems.append(f"{g} did not come back: at the start its origin was at {_mm(f['start'].at)} mm, "
                                    f"after setting back at {_mm(f['back'].at)} mm.")
                else:
                    left_turn = turn_between(f["start"].rotation, f["back"].rotation)
                    how = ("turned otherwise than about its axis" if left_turn is None else
                           f"{math.degrees(left_turn):+.6f}° about its axis from where it started")
                    problems.append(f"{g} did not come back: its origin is back, and it stands {how} (a rotation "
                                    f"entry {off_rot:.3g} from its start, held to {BACK_ROTATION_TOLERANCE:g}).")
        if f["back"] is None:
            problems.append(f"{g}'s frame after setting back was not read.")
        ratio = test.ratio[g]
        if drive_deg is None:
            expected = None
        elif test.drive_sense_measured:
            expected = float(test.expected_deg[g])
        else:
            expected = ratio * drive_deg
        job_ok = rule.ok.get(h) if rule is not None and rule.judged else None
        if measured is None:
            status = why
            problems.append(f"{g}'s turn was {'not read' if why == NOT_READ else 'not a turn about its own axis'}.")
        elif expected is None:
            status = NOT_READ
        elif h == test.drive_handle:
            status = drive_status
        else:
            status = turn_status(measured, expected, tol_deg)
            if status == WRONG_WAY:
                problems.append(f"{g} turned {measured:+.6f}°, the wrong way: the kinematics say {expected:+.6f}°.")
            elif status == WRONG_RATIO:
                share = (f"{measured / drive_deg:+.6f} of the drive's turn, not {ratio:+.6f}"
                         if abs(drive_deg) > tol_deg else "the drive itself did not turn")
                problems.append(f"{g} turned {measured:+.6f}° where the kinematics say {expected:+.6f}° ({share}).")
            elif status == NOT_TOLD:
                still = abs(_wrap(expected)) <= TURN_DISCRIMINATION_DEG
                said = (f"{g} is expected to turn {expected:+.6f}°, which two frames cannot tell from "
                        f"{'standing still' if still else 'the reverse'}; run the turn test with another "
                        "turnTestDeg.")
                problems.append(said)
        out.append(GearTurn(g, h, ratio, expected, measured, status, back, job_ok))
    if rule is not None and rule.judged and not rule.drive_step_ok and drive_status == RIGHT:
        problems.append(f"{test.drive} did not turn by its step, as the job's rule holds it.")
    return TurnVerdict(test.drive, drive_deg, tuple(out), tuple(problems), tuple(notes))


# -- the change, judged as a whole: no net change ---------------------------------------------------------------------


@dataclass(frozen=True)
class NoNetChange:
    """SW-Agent's receipt for an inspection's change (the whole change under ``expectNoNetChange``), judged.
    ``carried``: the user's components the turn carried round that came back; ``unclassified``: components that came
    back but cannot be told from the box's gears until SW-Agent resolves their identities; ``problems``: anything
    left made, removed, changed or moved (SW-Agent fails such a change itself with ``verify_failed``, so this is the
    second guard); ``notes``: the save flag, unprotected and dirtied documents, moves."""

    carried: Tuple[str, ...]
    unclassified: Tuple[str, ...]
    problems: Tuple[str, ...]
    notes: Tuple[str, ...]


def judge_no_net_change(request: InspectionRequest, receipt: Mapping[str, Any]) -> NoNetChange:
    """The receipt (``AgentWriteAct.Assembly``'s) against "nothing changed", judged by
    ``locators.judge_edit_receipt`` with the params the change was sent with (``mayChange`` empty, so any move is a
    problem there), plus what that judgement allows and a change meant to leave nothing does not: anything created.
    Raises :class:`InspectionError` for a receipt that is not one."""
    try:
        edit = locators.judge_edit_receipt(receipt, request.document_ref, request.params(),
                                           [c.identity for c in request.components if c.identity])
    except LocatorError as exc:
        raise InspectionError(f"SW-Agent's receipt for the inspection cannot be read: {exc}") from None
    problems = [*edit.problems, *target_problems(request, receipt)]
    if receipt["dirtyComponents"]:
        problems.append("The inspection marked these component documents modified: "
                        + _and(receipt["dirtyComponents"]) + ".")
    if receipt["unprotected"]:
        problems.append("SW-Agent could not verify that these previously modified component documents "
                        "stayed unchanged: " + _and(receipt["unprotected"]) + ".")
    for o in edit.created_components:
        problems.append(f"The inspection left a component behind, {o.name}; it was to change nothing.")
    for _, name in edit.created_mates:
        problems.append(f"The inspection left a mate behind, {name}; it was to change nothing.")
    if edit.carried and any(c.identity is None for c in request.components):
        notes = tuple(note for note in edit.notes if not note.startswith("Carried round by the turn test"))
        notes += ("These components returned to their prior positions but could include unresolved box components: "
                  + _and(edit.carried) + ".",)
        return NoNetChange((), edit.unclassified + edit.carried, tuple(problems), notes)
    return NoNetChange(edit.carried, edit.unclassified, tuple(problems), edit.notes)


@dataclass(frozen=True)
class FailedChange:
    """An inspection whose change failed (the job threw, or SW-Agent failed the change, e.g. ``verify_failed`` when
    something was not back), judged from what SW-Agent published (PLAN-MCP §2.5). ``known``: whether SW-Agent
    published the change's ``assemblyDifference``; without it nothing is known of what was left. ``created_*``: what
    the change left made, by identity, for ``sw_cleanup_change`` (the drive's mate is the one an inspection makes);
    ``problems``: SW-Agent's or the job's own sentence first, then everything left made, removed, changed or moved;
    ``notes`` beside them. It never reports anything clear (:attr:`clear` is always False): a failed change's
    readings are not judged (:func:`reading_from_result`)."""

    failure: str
    known: bool
    created_components: Tuple[Tuple[str, str], ...]
    created_mates: Tuple[Tuple[str, str], ...]
    problems: Tuple[str, ...]
    notes: Tuple[str, ...]
    equations_restored: Optional[bool] = None

    @property
    def clear(self) -> bool:
        return False

    @property
    def left_nothing(self) -> bool:
        """Whether SW-Agent's difference shows nothing left: known, and no problem beyond the failure itself."""
        return self.known and len(self.problems) == 1


def judge_failed_change(request: InspectionRequest, findings_rows: Any, failure: str) -> FailedChange:
    """What a failed inspection left, from the change's ``findings`` rows (``{kind, path, detail}``, as SW-Agent's
    tool result carries them) and ``failure``, the sentence for why it failed (``JobOutcome.sentence()``). Read by
    ``locators.difference_from_findings`` and said by ``locators.describe_failed_edit`` with the params the change was
    sent with (``mayChange`` empty, so every move is a problem). A drive left behind shows here: its mate as created,
    its global and equation as the equations changed. Cleanup moves nothing back. Raises :class:`InspectionError` for
    findings that cannot be read, or no failure sentence."""
    if not isinstance(failure, str) or not failure.strip():
        raise InspectionError("A failed inspection is said with the sentence for why it failed; none was given.")
    try:
        difference = locators.difference_from_findings(findings_rows, request.document_ref)
    except LocatorError as exc:
        raise InspectionError(f"SW-Agent's findings for the failed inspection cannot be read: {exc}") from None
    problems: List[str] = [failure.strip()]
    turn = request.turn
    drive = f" (the turn test's drive mate {turn.mate_name}, global {turn.global_name} and its equation)" \
        if turn is not None else ""
    if difference is None:
        problems.append("SW-Agent published no assemblyDifference for the failed change, so what it left in the "
                        f"assembly is not known{drive}: read the assembly again (assembly.read) before saying anything "
                        "about it.")
        return FailedChange(failure.strip(), False, (), (), tuple(problems), ())
    try:
        outcome = locators.describe_failed_edit(difference, request.document_ref, request.params())
    except LocatorError as exc:
        raise InspectionError(f"The failed inspection's difference cannot be said: {exc}") from None
    for o in outcome.created_components:
        problems.append(f"The failed inspection left a component behind, {o.name}; it was to change nothing.")
    for _, name in outcome.created_mates:
        what = " (the turn test's drive)" if turn is not None and name == turn.mate_name else ""
        problems.append(f"The failed inspection left a mate behind, {name}{what}; it was to change nothing.")
    problems.extend(outcome.problems)
    if difference.equations and turn is not None:
        problems.append(f"The assembly's equations are not as they were: the turn test's global {turn.global_name} "
                        "or its equation may be left.")
    notes = list(outcome.notes)
    if outcome.created_components or outcome.created_mates:
        notes.append("SW-Agent can be asked to remove what the change left made (sw_cleanup_change); cleanup moves "
                     "nothing back.")
    return FailedChange(failure.strip(), True, tuple((o.identity.text, o.name) for o in outcome.created_components),
                        tuple(outcome.created_mates), tuple(problems), tuple(notes), not difference.equations)


# -- what has been measured: the references M4's demonstrable is compared with -----------------------------------------


@dataclass(frozen=True)
class Reference:
    """An interference measured by the desktop path. ``count`` is SolidWorks' GetInterferenceCount (regions);
    ``pairs`` None: the run did not read names, so pairs are not known and are never compared."""

    case: str
    at: str
    count: int
    volume_mm3: float
    revisions: Tuple[str, ...]
    source: str
    pairs: Optional[int] = None
    route: str = "pywin32, late-bound: InterferenceDetectionManager, GetInterferenceCount, Volume (swcom)"
    caveat: str = ""                    # said beside every comparison with it


#: A position only a reference has: gear_pairs_check's drive mate made at 10° to the assembly's plane, which turned
#: gear 1 from where it was built (its static check, before the drive, found nothing). §2.8's drive-start is the drive
#: made where the gear stands, nothing moved yet, so no reading is ever made here and nothing is compared with it.
AT_DESKTOP_DRIVE_FROM = "desktop drive at 10°"
_DESKTOP_DRIVE_CAVEAT = ("Measured with gear_pairs_check's drive mate to the assembly's plane at 40°, 30° on from "
                         "where it was made at 10°, not after §2.8's step from where the gears stood.")
_WRONG_FLIP_CAVEAT = (_DESKTOP_DRIVE_CAVEAT + " The wrong Flip gave 4 regions at 10° as well, where its static check "
                      "had found none.")


_WRONG_FLIP = "probe/results/gear-pairs-20261113-173157-ring-flip-true-before-the-fix.log"
_LATEST_2026 = "probe/results/latest.json"            # tier 8 with extras, SolidWorks 2026 34.1.1, 2026-11-14
_LATEST_2024 = "probe/results/sw2024/latest.json"     # the last full 2024 run, 32.5.0, 2026-11-03
#: The desktop path's measurements. A source is ``<log>:<line>`` or ``<json>#<path>``; a test holds every number to
#: it. The ring pair of gear_pairs_check.py is a 20-tooth pinion in a 60-tooth ring, its moving readings with gear 1
#: driven by an angle mate to the *assembly's* plane at 10° and at 40° (DRIVE_FROM, DRIVE_TO), not §2.8's drive, and
#: on 2026 only. The 10° reading is not §2.8's drive-start (nothing moved yet): making the drive at 10° turned gear 1
#: from where it was built, so it is filed under :data:`AT_DESKTOP_DRIVE_FROM`, which no reading has. The 40° readings
#: are compared with drive-step, each with its :attr:`Reference.caveat`. The half-pitch controls (p5_internal, p5_bevel) turn one gear half a pitch from its built phase and
#: count where it stands, on both editions. Only the W7 record read the components' names, so only it knows pairs.
REFERENCES = (
    Reference("ring pair, wrong Flip", AT_STATIC, 0, 0.0, ("34.0.0",), f"{_WRONG_FLIP}:421"),
    Reference("ring pair, wrong Flip", AT_DESKTOP_DRIVE_FROM, 4, 147.64405260026845, ("34.0.0",),
              f"{_WRONG_FLIP}:427"),
    Reference("ring pair, wrong Flip", AT_DRIVE_STEP, 4, 147.64616983072452, ("34.0.0",), f"{_WRONG_FLIP}:427",
              caveat=_WRONG_FLIP_CAVEAT),
    Reference("ring pair", AT_STATIC, 0, 0.0, ("34.0.0", "34.1.1"),
              "probe/results/gear-pairs-20261113-173930.log:421; probe/results/gear-pairs-20261114-055230.log:421"),
    Reference("ring pair", AT_DRIVE_STEP, 0, 0.0, ("34.0.0", "34.1.1"),
              "probe/results/gear-pairs-20261113-173930.log:427; probe/results/gear-pairs-20261114-055230.log:427",
              caveat=_DESKTOP_DRIVE_CAVEAT),
    Reference("spur pair 20 / 40", AT_STATIC, 0, 0.0, ("34.0.0", "34.1.1"),
              "probe/results/gear-pairs-20261113-173930.log:204; probe/results/gear-pairs-20261114-055230.log:204"),
    Reference("spur pair 20 / 40", AT_DRIVE_STEP, 0, 0.0, ("34.0.0", "34.1.1"),
              "probe/results/gear-pairs-20261113-173930.log:210; probe/results/gear-pairs-20261114-055230.log:210",
              caveat=_DESKTOP_DRIVE_CAVEAT),
    Reference("spur pinion in a ring, half a pitch round", AT_STATIC, 4, 210.03780148567827, ("34.1.1",),
              f"{_LATEST_2026}#records[54].facts.spur_half_pitch_interference"),
    Reference("spur pinion in a ring, half a pitch round", AT_STATIC, 4, 210.1840988108392, ("32.5.0",),
              f"{_LATEST_2024}#records[41].facts.spur_half_pitch_interference"),
    Reference("helical pinion in a ring, half a pitch round", AT_STATIC, 5, 217.07546148537384, ("34.1.1",),
              f"{_LATEST_2026}#records[54].facts.helical_half_pitch_interference"),
    Reference("helical pinion in a ring, half a pitch round", AT_STATIC, 5, 217.07546148570265, ("32.5.0",),
              f"{_LATEST_2024}#records[41].facts.helical_half_pitch_interference"),
    Reference("bevel pair, half a pitch round", AT_STATIC, 4, 482.40878390053444, ("34.1.1",),
              f"{_LATEST_2026}#records[55].facts.bevel_half_pitch_interference"),
    Reference("bevel pair, half a pitch round", AT_STATIC, 4, 482.40878390053433, ("32.5.0",),
              f"{_LATEST_2024}#records[42].facts.bevel_half_pitch_interference"),
    Reference("crossed pair, half a pitch round", AT_STATIC, 3, 102.56289208058003, ("34.1.1",),
              f"{_LATEST_2026}#records[56].facts.crossed_half_pitch_interference"),
    Reference("crossed pair, half a pitch round", AT_STATIC, 3, 102.5629162165604, ("32.5.0",),
              f"{_LATEST_2024}#records[43].facts.crossed_half_pitch_interference"),
    Reference("W7 rebuild-scope pair after a part change, names read", AT_STATIC, 4, 180.612, ("34.1.1",),
              f"{_LATEST_2026}#records[66].facts.rebuild_cases.EditRebuild3.part.interferences", pairs=1,
              route="pywin32, late-bound: GetInterferences, IInterference.Components, Volume (swcom); "
                    "volumes as the record rounds them, to 0.001 mm³"),
)


def compare_with_reference(verdict: InterferenceVerdict, reference: Reference) -> Tuple[bool, List[str]]:
    """Whether a verdict agrees with a reference, on what the reference measured: the region count (and, when it
    is not 0, the volume to 0.1 %). Pairs are compared only where the reference read them. A refused verdict, a check
    of chosen components (the references looked at the whole assembly), one that did not cover every box gear it was
    to check (a hidden or unresolved gear is not checked, so "0 regions" would say nothing about it), or one at
    another position, agrees with nothing."""
    said: List[str] = []
    if not verdict.usable:
        return False, ["The reading was refused, so it is compared with nothing."]
    if not verdict.whole_assembly:
        return False, ["The check looked only among chosen components, so it is not compared with a reference "
                       "measured over the whole assembly."]
    if verdict.unchecked:
        return False, [f"The check did not cover {_and(verdict.unchecked)}, so its count is not compared with a "
                       "reference measured over every gear."]
    if verdict.at != reference.at:
        return False, [f"The reading is {verdict.at}; the reference is {reference.at}, and a reading is compared only "
                       "with a reference made at its own position."]
    ok = verdict.count == reference.count
    said.append(f"{verdict.count} region(s) against {reference.count} measured ({reference.source}).")
    if ok and reference.count:
        volume = sum(p.volume_mm3 for p in verdict.pairs)
        close = abs(volume - reference.volume_mm3) <= 1e-3 * reference.volume_mm3
        ok = ok and close
        said.append(f"{volume:.3f} mm³ against {reference.volume_mm3:.3f} mm³.")
    if reference.pairs is None:
        said.append("Pairs are not compared: the reference run did not read the components' names.")
    else:
        ok = ok and len(verdict.pairs) == reference.pairs
        said.append(f"{len(verdict.pairs)} pair(s) against {reference.pairs}.")
    if reference.revisions and set(reference.revisions) <= {"34.0.0", "34.1.1"}:
        said.append("The reference is from SolidWorks 2026 only.")
    if reference.caveat:
        said.append(reference.caveat)
    return ok, said


# -- what the worker must do: the catalogue ----------------------------------------------------------------------------

MEASURED_PY = "measured, desktop path (pywin32, late-bound)"
MEASURED_SPIKE = "measured, SW-Agent spike 09 (native, 32.5.0 and 34.1.1); not through the gear library"
UNPROVEN = "unproven: no run has made this call or read this field"
ABSENT = "absent from SW-Agent at 690c698: needs SW-Agent work"
NOT_BUILT = "not built: the gear library's C# does not do this yet"


@dataclass(frozen=True)
class WorkerNeed:
    """One thing the C# worker must do for M4, with the SolidWorks members or SW-Agent facility it rests on, the
    reading field it fills, and how far it is proven."""

    key: str
    does: str
    calls: Tuple[str, ...]
    fills: Tuple[str, ...]
    status: str
    evidence: str


WORKER_NEEDS = (
    WorkerNeed("route", "Run every inspection as a live assembly edit whose whole change is under no net change "
               "(params from InspectionRequest.params), interference included",
               ("SW-Agent live assembly edit", "params.expectNoNetChange"), (), MEASURED_SPIKE,
               "SPEC/09 experiment 6 (not a verified read); acceptance case assembly_edit_restoring"),
    WorkerNeed("find", "Find each box component by its Name2 among the top-level components, exactly one; report "
               "found, visible, suppression", ("IAssemblyDoc.GetComponents(true)", "IComponent2.Name2",
                                               "IComponent2.Visible", "IComponent2.GetSuppression2"),
               ("components[].found", "components[].visible", "components[].suppression"), UNPROVEN,
               "GetSuppression2 measured late-bound (findings.COMPONENTS_RESOLVED_AFTER_REOPEN); Visible never read"),
    WorkerNeed("identity", "Resolve a component by SW-Agent's identity, or publish one, inside the job",
               ("AssemblyObjectReference (internal to SwAgent.Host)",), (), ABSENT,
               "Kit exposes no identity reader; until it does, names are tied to gears by the receipt's occurrences"),
    WorkerNeed("selection-read", "Count the selection before the check, and after restoring it",
               ("ISelectionMgr.GetSelectedObjectCount2(-1)",), ("selection.before", "selection.after"), UNPROVEN,
               "no gear job has read a selection"),
    WorkerNeed("selection-scope", "Whole assembly: clear the selection before the check and say so. Chosen "
               "components: select exactly them (by Name2) and report what was selected. At every check, the moving "
               "ones included (the drive mate selects planes), count the selection again just before it",
               ("IModelDoc2.ClearSelection2(true)", "IComponent2.Select4", "ISelectionMgr.GetSelectedObjectCount2(-1)"),
               ("selection.clearedForCheck", "interference[].selected", "interference[].selectedCount"), UNPROVEN,
               "experiment 6: a selected plane gave 0, the selected pair gave 1; an empty selection checking the "
               "whole assembly is the desktop path's, which never read the selection"),
    WorkerNeed("selection-restore", "Put the user's selection back after the check, and say whether it is back: "
               "restored true only when it re-selected every object, so as many are selected after as before",
               ("ISelectionMgr.GetSelectedObject6", "ISelectionMgr.GetSelectedObjectMark",
                "IModelDocExtension.GetPersistReference3", "IModelDocExtension.GetObjectFromPersistReference3",
                "ISelectionMgr.CreateSelectData", "IEntity.Select4 / IFeature.Select2"),
               ("selection.restored",), UNPROVEN,
               "experiment 6 found the selection cleared; SPEC/09 step 4: the job must restore and verify it"),
    WorkerNeed("options", "Set each findings.INTERFERENCE_OPTIONS member, then read each back",
               tuple(f"IInterferenceDetectionMgr.{name}" for name, _ in findings.INTERFERENCE_OPTIONS),
               ("interference[].optionsSet",), MEASURED_PY,
               "probe interference, 2026 (findings.INTERFERENCE_OPTIONS); never read back"),
    WorkerNeed("count", "Read SolidWorks' count, and every interference: its components' Name2s and its volume; "
               "call Done whatever happens",
               ("IAssemblyDoc.InterferenceDetectionManager", "IInterferenceDetectionMgr.GetInterferenceCount",
                "IInterferenceDetectionMgr.GetInterferences", "IInterference.Components", "IInterference.Volume (m³)",
                "IInterferenceDetectionMgr.Done"),
               ("interference[].count", "interference[].items[].components", "interference[].items[].volumeMm3"),
               MEASURED_PY, "probe interference on 34.1.1 and 32.5.0 (latest.json records[49], sw2024/latest.json "
               "records[37]: count, list and Volume read as properties, Done a method); Components on 34.1.1 "
               "(records[68], findings.INTERFERENCE_NAMES_ROUTE), which the 2024 result file does not hold; early "
               "binding untried"),
    WorkerNeed("turn-drive", "§2.8 steps 1, 2 and 4, 5: add the global, the angle mate between drivePlane and "
               "against, its equation; rebuild; set back; remove all three, whatever happened",
               ("IEquationMgr.Add2", "IAssemblyDoc.AddMate5 (swMateANGLE)", "IEquationMgr.Equation (indexed put)",
                "IEquationMgr.Delete", "IModelDocExtension.DeleteSelection2 / EditDelete",
                "the rebuild swcom.rebuild_call decides for the assembly's kind (never chosen here)"),
               ("turn.driveMade", "turn.driveError", "turn.removed"), MEASURED_PY,
               "p8_motion and gear_pairs_check (layout part's plane, and the assembly's plane); the assembly's "
               "plane also in experiment 7, native"),
    WorkerNeed("turn-read", "Read the drive's angle at the start and after the step, and every train component's "
               "Transform2.ArrayData at start, step and back",
               ("IDimension.SystemValue", "IComponent2.Transform2", "IMathTransform.ArrayData"),
               ("turn.startReadDeg", "turn.stepReadDeg", "turn.frames"), MEASURED_PY,
               "findings.TRANSFORM_ARRAY_ORDER; experiment 7 frames back within 1.11e-16"),
    WorkerNeed("turn-witness", "Report each user component carried round and back (SW-Agent's returned)",
               ("Kit.Assembly.Restoring", "Kit.Assembly.ObserveMotion"), (), MEASURED_SPIKE,
               "SW-Agent's receipt carries returned; read by judge_no_net_change, not by the worker"),
    WorkerNeed("moving-interference", "At drive-start and drive-step (inside the scope, before setting back), run "
               "the same interference check", ("as 'count' and 'selection-scope'",),
               ("interference[].at",), UNPROVEN,
               "gear_pairs_check counted after an assembly-plane drive, never inside SW-Agent's scope"),
    WorkerNeed("job-reader", "AssemblyJobReader: read assembly.turn, and the inspect key on an assembly.edit or "
               "assembly.turn with no ops",
               ("AssemblyJobReader.RequiredKeys / OptionalKeys", "AssemblyJobReader.Check"), (), UNPROVEN,
               "AssemblyJobReader accepts inspect on assembly.edit and assembly.turn; inspection components are "
               "carried in inspect, outside the top-level NeededBindings rule for assembly changes"),
    WorkerNeed("turn-rule", "TurnTestRun.Judge: fail a turn two frames cannot tell (inspection.turn_status's "
               "NOT_TOLD), so the job and Python agree", ("TurnTestRun.Judge",), (), MEASURED_PY,
               "both judges fail poses that are ambiguous at or near whole and half turns"),
)


# -- helpers ----------------------------------------------------------------------------------------------------------


def _and(names: Sequence[str]) -> str:
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + f" and {names[-1]}"


def _mm(v: Sequence[float]) -> str:
    return "(" + ", ".join(f"{float(x):.6f}" for x in v) + ")"
