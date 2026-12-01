"""The design-time tools (PLAN-MCP §1.1): answered in the server, from the app's own maths, never queued.

Each handler takes a call's arguments, already held to its schema (:mod:`.schemas`), and returns SW-Agent's result
envelope (DESIGN §10.1, SPEC/09 X5.5): ``ok``, a one-line ``summary``, then fields; a failure carries
``error: {code, message}`` and every sentence the checks wrote. ``invalid_argument`` is the code for a call the
server will not act on as given (SW-Agent's own code for it); ``extension_failed`` for a fault of the server's.

What each reuses, and nothing else (§3): one gear is the strip's form through its kind (``gears.kind_for``:
``derive``, ``validate``, ``plan``) with ``gears.strength.rate`` and ``gears.span.span``; a pair is the form's Solve
(``gears.pair.solve_spec``); a box is the workbook's model through the window's own pipeline, each gear's checks
(``workbook.build.check_gear``) and then the gearbox's (``workbook.checks.check``, which works out the fixes, the
phases, the kinematics and a printed box's tooth loads). The server makes no design decision and applies no fix.

**The grant** (§2.6, until M6) is held by :class:`Session` in memory only. It is never part of the box, never in a
result, a sentence, a ``repr`` or a file: ``gear_box get`` says only whether one is held and when it runs out
(``sw_grant_service`` mints one for 10 minutes unless told otherwise, at most 60). SW-Agent refuses a front end whose
result holds a grant (``ExtensionToolPayload.ContainsSecret``), and its acceptance case ``no_grant_text`` looks for one
everywhere. Two guards keep pieces of one out too, since SW-Agent's check finds only the whole: a sentence never quotes
a caller's text that holds eight hexadecimal digits in a row (:func:`schemas.safe_text`), and every result is scrubbed
of any eight-digit piece of a grant the session holds (:func:`scrub`) before it leaves.
"""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from ..gears import base, kind_for, pair as pairs, span as spans, strength
from ..gears.base import GeometryError
from ..spec import (HELICAL_KINDS, KIND_BEVEL, MESH_EXTERNAL, MESH_INTERNAL, SHAFTS_CROSSED, SHAFTS_PARALLEL,
                    GearSpec, InputError, PairSpec)
from ..workbook import build, checks, geometry, xlsx
from ..workbook import strength as box_strength
from ..workbook.model import GearboxSpec
from ..workbook.schema import FLANK_RECIPE
from . import box as boxes, paths, schemas

INVALID = "invalid_argument"
FAILED = "extension_failed"
MAX_SUMMARY = 400
GRANT = re.compile(r"[0-9a-fA-F]{64}")     # SW-Agent's ServiceGrants: 32 random bytes as lower-case hexadecimal
PIECE = 8                                   # the shortest piece of a grant :func:`scrub` takes out
WITHHELD = "[withheld]"
PLACES = 6                                  # mm and degrees to a millionth in a result: no more than a tool reads
FEATURE_OPS = (base.Axis, base.LineAxis, base.CloseSketch, base.Extrude, base.Cut, base.CircularPattern,
               base.RefPlane, base.SweepCut, base.MirrorBody, base.RefPlaneNormal, base.Revolve, base.LoftCut)


@dataclass
class Session:
    """What the server holds between calls for one agent session: the box and, until M6, a grant. ``local`` opens a
    Windows path from this process (:func:`paths.default_local`), ``read_book`` reads a workbook (:func:`xlsx.read`),
    ``clock`` is :func:`time.monotonic`; a test gives others.

    ``grant`` keeps the text until it is dropped or replaced, so :func:`scrub` still takes it out of a result after it
    has run out; :meth:`live_grant` is the grant to send, or ``""`` once ``grant_expires`` has passed."""

    box: Optional[GearboxSpec] = None
    grant: str = field(default="", repr=False)
    grant_expires: float = field(default=0.0, repr=False)
    local: Callable[[str], str] = field(default_factory=paths.default_local, repr=False)
    read_book: Callable[[str], Any] = field(default=xlsx.read, repr=False)
    clock: Callable[[], float] = field(default=time.monotonic, repr=False)

    def __repr__(self) -> str:          # the grant is never shown, whatever a dataclass would print
        return f"Session(box={'held' if self.box is not None else 'none'}, grant={'held' if self.grant else 'none'})"

    def hold_grant(self, grant: str, minutes: int = schemas.GRANT_MINUTES) -> None:
        self.grant = grant
        self.grant_expires = self.clock() + 60.0 * minutes

    def drop_grant(self) -> None:
        self.grant = ""
        self.grant_expires = 0.0

    def grant_left_s(self) -> float:
        """Seconds the held grant has left by the minutes it was given with; 0 when none is held or it has run out."""
        return max(0.0, self.grant_expires - self.clock()) if self.grant else 0.0

    def live_grant(self) -> str:
        return self.grant if self.grant_left_s() > 0 else ""

    def grant_state(self) -> Dict[str, Any]:
        """What a result may say about the grant: whether one is held, and when it runs out. Never the grant."""
        if not self.grant:
            return {"grantHeld": False}
        left = self.grant_left_s()
        if left <= 0:
            return {"grantHeld": False, "grantExpired": True}
        return {"grantHeld": True, "grantExpiresInS": int(left)}


def _pieces(grant: str) -> frozenset:
    grant = grant.lower()
    return frozenset(grant[i:i + PIECE] for i in range(len(grant) - PIECE + 1))


def scrub(value: Any, grants: Sequence[str]) -> Any:
    """``value`` with every run of hexadecimal digits that shares an eight-digit piece with one of ``grants`` replaced
    by :data:`WITHHELD`, in every string and object key at any depth. A result that never held a grant comes back
    equal to what went in."""
    pieces = frozenset().union(*(_pieces(g) for g in grants if g))
    if not pieces:
        return value

    def text(s: str) -> str:
        def one(match: "re.Match[str]") -> str:
            run = match.group(0).lower()
            return WITHHELD if any(run[i:i + PIECE] in pieces for i in range(len(run) - PIECE + 1)) else match.group(0)
        return schemas.HEX_RUN.sub(one, s)

    def walk(v: Any) -> Any:
        if isinstance(v, str):
            return text(v)
        if isinstance(v, dict):
            return {text(k) if isinstance(k, str) else k: walk(item) for k, item in v.items()}
        if isinstance(v, (list, tuple)):
            return [walk(item) for item in v]
        return v
    return walk(value)


# -- the envelope -----------------------------------------------------------------------------------------------------


def one_line(text: str) -> str:
    """A summary SW-Agent takes: one nonblank line (``ExtensionToolPayload``), short."""
    line = " ".join(str(text).split()) or "Done."
    return line if len(line) <= MAX_SUMMARY else line[:MAX_SUMMARY - 1] + "…"


def ok(summary: str, **fields: Any) -> Dict[str, Any]:
    return {"ok": True, "summary": one_line(summary), **fields}


def failed(code: str, message: str, summary: str = "", **fields: Any) -> Dict[str, Any]:
    return {"ok": False, "summary": one_line(summary or message), "error": {"code": code, "message": message},
            **fields}


def _r(value: Any, places: int = PLACES) -> Any:
    if value is None:
        return None
    value = float(value)
    if not math.isfinite(value):
        return None
    out = round(value, places)
    return 0.0 if out == 0 else out


def call(session: Session, name: str, arguments: Mapping[str, Any]) -> Dict[str, Any]:
    """One tool call: the arguments held to the tool's schema, then its handler, then the result scrubbed of the
    session's grant (:func:`scrub`). Never raises."""
    return scrub(_call(session, name, arguments), [session.grant])


def _call(session: Session, name: str, arguments: Mapping[str, Any]) -> Dict[str, Any]:
    try:
        definition = schemas.BY_NAME[name]
        problems = schemas.check(definition["inputSchema"], arguments)
    except Exception as exc:  # noqa: BLE001 - a fault in the check is the server's, said as one
        return failed(FAILED, f"{name}'s arguments could not be checked: {type(exc).__name__}.")
    if problems:
        return failed(INVALID, problems[0], f"{name} was not run: {problems[0]}", problems=problems)
    try:
        return HANDLERS[name](session, dict(arguments))
    except (InputError, GeometryError) as exc:
        return failed(INVALID, str(exc))
    except Exception as exc:  # noqa: BLE001 - a tool answers with a sentence, never a traceback
        return failed(FAILED, f"{name} failed unexpectedly: {type(exc).__name__}: {exc}")


# -- one gear ----------------------------------------------------------------------------------------------------------


def _t(args: Mapping[str, Any], key: str, blank: str = "") -> str:
    return boxes.typed(args[key]) if key in args else blank


def gear_spec(args: Mapping[str, Any]) -> GearSpec:
    """The strip's form for a tool's gear fields: numbers as the text a person would type, a blank as the form's
    blank. A bore left out is no bore (the workbook's blank), not ``GearSpec``'s 10 mm; Process left out is printed,
    the app's default since 2026-11-19."""
    return GearSpec(
        kind=args.get("kind", "spur"), teeth_side=args.get("side", "external"),
        recipe=FLANK_RECIPE.get(args.get("flank", ""), ""),
        module=_t(args, "module"), teeth=_t(args, "teeth"), pressure_angle=_t(args, "pressureAngleDeg", "20"),
        face_width=_t(args, "faceWidthMm"), bore=_t(args, "boreMm"), backlash=_t(args, "backlashMm"),
        fillet=_t(args, "filletMm"), profile_shift=_t(args, "profileShift", "0"),
        helix_angle=_t(args, "helixAngleDeg"), hand=args.get("hand", "right"), groove=_t(args, "grooveMm"),
        rim=_t(args, "rimMm"), shaft_angle=_t(args, "shaftAngleDeg", "90"), mate_teeth=_t(args, "mateTeeth"),
        name=args.get("partName", ""), process=args.get("process", "printed"), nozzle=_t(args, "nozzleMm"),
        bore_allowance=_t(args, "boreAllowanceMm"), drive=boxes.DRIVE_IN[args.get("drive", "round")],
        flat=_t(args, "flatMm"),
    )


def _diagnostic(d: base.Diagnostic) -> Dict[str, Any]:
    out = {"level": d.level, "message": d.message}
    if d.field:
        out["about"] = d.field
    return out


def sizes(derived: Any) -> Dict[str, Any]:
    """The sizes a person reads off the form, by what the derived gear is."""
    from ..gears.bevel import BevelDerived
    from ..gears.helical import HelicalDerived
    from ..gears.internal import InternalDerived
    section = getattr(derived, "section", None)
    ring = isinstance(derived, InternalDerived) or isinstance(section, InternalDerived)
    out: Dict[str, Any] = {"pitchDiameterMm": _r(derived.d), "tipDiameterMm": _r(derived.da),
                           "toothDepthMm": _r(derived.h)}
    if isinstance(derived, BevelDerived):
        out.update(outsideDiameterMm=_r(derived.da), coneDistanceMm=_r(derived.cone_distance),
                   pitchAngleDeg=_r(derived.delta), faceAngleDeg=_r(derived.face_angle),
                   rootAngleDeg=_r(derived.root_angle), addendumMm=_r(derived.addendum),
                   dedendumMm=_r(derived.dedendum), crownToApexMm=_r(derived.crown_to_apex), form=derived.form,
                   virtualTeeth=_r(derived.virtual_teeth))
    else:
        out.update(rootDiameterMm=_r(derived.df), baseDiameterMm=_r(derived.db),
                   outsideDiameterMm=_r(getattr(derived, "rim", None) if ring else derived.da))
        thickness = getattr(derived, "tip_thickness", None)
        if thickness is not None:
            out["tipThicknessMm"] = _r(thickness)
    if isinstance(derived, HelicalDerived):
        out.update(helixAngleDeg=_r(derived.helix_angle_deg), hand=derived.hand,
                   transverseModuleMm=_r(derived.transverse_module), leadMm=_r(derived.lead),
                   overlapRatio=_r(derived.overlap), normalPressureAngleDeg=_r(derived.normal_pressure_angle_deg),
                   transversePressureAngleDeg=_r(derived.section.pressure_angle_deg))
    if not ring:
        out["undercut"] = bool(derived.undercut)
        out["undercutBelowTeeth"] = _r(derived.undercut_limit)
    bore = getattr(derived, "bore", 0.0) or 0.0
    if bore > 0:
        out.update(boreMm=_r(bore), boreAsCutMm=_r(derived.bore_as_cut))
        if getattr(derived, "bore_flat", None) is not None:
            out["boreFlatMm"] = _r(derived.bore_flat)
    backlash = getattr(derived, "backlash", None)
    if backlash is not None:
        out["backlashMm"] = _r(backlash)
    return out


def rating(derived: Any, recipe: str, allowable: float, provisional: bool) -> Dict[str, Any]:
    """A printed gear's tooth, rated or not (``gears.strength.rate``), with what one tooth is rated to take once."""
    rated = strength.rate(derived, recipe)
    if not rated.rated:
        return {"rated": False, "why": rated.why, "short": rated.short}
    force = strength.holds(rated, allowable)
    return {"rated": True, "allowableMpa": _r(allowable), "provisional": provisional,
            "toothForceN": _r(force, 3), "torqueNm": _r(strength.torque_held(rated, force), 4),
            "yF": _r(rated.y_f), "yS": _r(rated.y_s), "criticalSectionMm": _r(rated.s_fn),
            "bendingArmMm": _r(rated.h_f), "pastIsoRange": bool(rated.past_range)}


def outline(plan: base.BuildPlan) -> Dict[str, Any]:
    """The build in outline: the features in order, how many globals, what a person does by hand."""
    ops = [op for op in plan.ops if not isinstance(op, base.SaveAs)]
    return {"recipe": plan.recipe, "steps": len(ops), "globals": len(plan.globals()),
            "features": [op.name for op in ops if isinstance(op, FEATURE_OPS)],
            "customProperties": sum(isinstance(op, base.CustomProperty) for op in ops),
            "manualSteps": [op.text for op in plan.manual_steps()], "planProblems": plan.check()}


def describe(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    spec = gear_spec(args)
    kind = kind_for(spec)
    if kind is None:
        return failed(INVALID, f"There is no gear kind {spec.kind} with {spec.teeth_side} teeth; a bevel gear's form "
                               "follows from mateTeeth and shaftAngleDeg, so leave its side blank.")
    recipe = kind.recipe_for(spec)
    diagnostics = kind.validate(spec)
    said = [_diagnostic(d) for d in diagnostics]
    errors = [d for d in diagnostics if d.is_error]
    stem = spec.stem()
    if errors:
        return failed(INVALID, errors[0].message, f"{stem} is not a gear: {errors[0].message}", stem=stem,
                      diagnostics=said)
    derived = kind.derive(spec)
    plan = kind.plan(spec, derived, recipe, "", "")
    out = {"stem": stem, "kind": spec.kind, "side": spec.teeth_side_value(), "process": spec.process_value(),
           "flank": {v: k for k, v in FLANK_RECIPE.items()}.get(recipe, recipe), "sizes": sizes(derived),
           "globals": {name: _r(value, 9) for name, value in derived.values().items()}, "diagnostics": said,
           "plan": outline(plan)}
    if spec.is_printed():
        allowable = args.get("allowableMpa")         # more than 0 by its schema; blank is the provisional default
        out["rating"] = rating(derived, recipe,
                               float(allowable) if allowable is not None else strength.ALLOWABLE_DEFAULT,
                               provisional=allowable is None)
        reading = spans.span(derived, recipe)
        out["span"] = {"kind": reading.kind, **({"teeth": reading.k, "spanMm": _r(reading.w_mm),
                                                  "transverseSpanMm": _r(reading.w_t_mm),
                                                  "contactDiameterMm": _r(reading.contact_d)}
                                                 if reading.kind == spans.KIND_SPAN else {}),
                       **({"neededFaceMm": _r(reading.needed_face_mm)} if reading.needed_face_mm else {})}
    warnings = [d for d in diagnostics if not d.is_error]
    summary = (f"{stem}: pitch diameter {_r(derived.d, 3)} mm, tip {_r(derived.da, 3)} mm; "
               + (f"{len(warnings)} warning{'s' if len(warnings) != 1 else ''}: {warnings[0].message}" if warnings
                  else "no warnings."))
    return ok(summary, **out)


# -- a pair ---------------------------------------------------------------------------------------------------------


def _tip_clearance(row: pairs.Candidate, mesh: str, pressure_angle: float) -> Optional[float]:
    """The pair's smaller tip-to-root gap where the form says one: an outside pair at its working centre distance, a
    pinion in a ring, a crossed pair unshifted (as the form judges a printed one); None for a bevel pair."""
    try:
        if mesh == "bevel":
            return None
        if mesh == "internal":
            return pairs.ring_tip_clearance(row.module, row.teeth_driver, row.teeth_driven, pressure_angle,
                                            row.helix_angle, row.shift_1, row.shift_2)
        if mesh == "crossed":
            return pairs.tip_clearance(row.module, row.teeth_driver, row.teeth_driven, pressure_angle)
        return pairs.tip_clearance(row.module, row.teeth_driver, row.teeth_driven, pressure_angle, row.helix_angle,
                                   row.shift_1, row.shift_2)
    except (ValueError, ArithmeticError):
        return None


def candidate(row: pairs.Candidate, mesh: str, pressure_angle: float) -> Dict[str, Any]:
    distance = "coneDistanceMm" if row.cone else "centreDistanceMm"
    out: Dict[str, Any] = {
        "moduleMm": _r(row.module), "standard": row.standard, "teeth": [row.teeth_driver, row.teeth_driven],
        "ratio": _r(row.ratio), "ratioErrorPct": _r(row.ratio_error * 100.0, 4), distance: _r(row.centre_distance),
        "distanceErrorMm": _r(row.centre_error), "exact": row.exact, "contactRatio": _r(row.contact_ratio, 4),
        "undercut": row.undercut,
    }
    if row.helix_angle:
        out["helixAngleDeg"] = _r(row.helix_angle)
        if not math.isnan(row.overlap):
            out["overlapRatio"] = _r(row.overlap, 4)
    if row.crossed:
        out.update(helixAngleDeg=[_r(row.helix_angle), _r(row.helix_angle_b)], shaftAngleDeg=_r(row.shaft_angle),
                   oppositeHands=row.opposite)
    if row.cone:
        out.update(shaftAngleDeg=_r(row.shaft_angle),
                   forms=list(pairs.bevel_forms(row.teeth_driver, row.teeth_driven, row.shaft_angle)))
    if row.shifted:
        out["profileShift"] = [_r(row.shift_1), _r(row.shift_2)]
    if row.mesh == MESH_INTERNAL:
        out["clashMm"] = _r(row.clash)
    if row.mark:
        out["mark"] = row.mark
    clearance = _tip_clearance(row, mesh, pressure_angle)
    if clearance is not None:
        out["tipClearanceMm"] = _r(clearance)
    return out


def solve_pair(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    mesh = args.get("mesh", "external")
    kind = KIND_BEVEL if mesh == "bevel" else args.get("gearKind", "helical" if mesh == "crossed" else "spur")
    if mesh == "bevel" and "gearKind" in args:
        return failed(INVALID, "A bevel pair is bevel gears: leave gearKind out.")
    if mesh == "crossed" and kind not in HELICAL_KINDS:
        return failed(INVALID, "Crossed shafts take helical or herringbone gears; set gearKind to helical.")
    need, other = ("coneDistanceMm", "centreDistanceMm") if mesh == "bevel" else ("centreDistanceMm", "coneDistanceMm")
    if need not in args:
        return failed(INVALID, f"A {mesh} pair is solved for {need}; give it.")
    if other in args:
        return failed(INVALID, f"A {mesh} pair is solved for {need}, not {other}; leave {other} out.")
    if "hands" in args and mesh != "crossed":
        return failed(INVALID, "hands is for a crossed pair only.")
    pressure_angle = float(args.get("pressureAngleDeg", 20.0))
    gear_a = GearSpec(kind=kind, pressure_angle=_t(args, "pressureAngleDeg", "20"), face_width=_t(args, "faceWidthMm"),
                      process=args.get("process", "printed"), nozzle=_t(args, "nozzleMm"))
    ratio = args["ratio"]
    pair = PairSpec(
        centre_distance=_t(args, "centreDistanceMm"), cone_distance=_t(args, "coneDistanceMm"),
        ratio=ratio if isinstance(ratio, str) else boxes.typed(ratio), module=_t(args, "module"),
        series=args.get("series", "1"), min_teeth=_t(args, "minTeeth", "17"), max_teeth=_t(args, "maxTeeth", "200"),
        helix_angle=_t(args, "helixAngleDeg"), helix_min=_t(args, "helixMinDeg"), helix_max=_t(args, "helixMaxDeg"),
        mesh=MESH_INTERNAL if mesh == "internal" else MESH_EXTERNAL,
        shafts=SHAFTS_CROSSED if mesh == "crossed" else SHAFTS_PARALLEL, shaft_angle=_t(args, "shaftAngleDeg", "90"),
        hands=args.get("hands", "same"), gear_a=gear_a, gear_b=replace(gear_a))
    try:
        rows = pairs.solve_spec(pair)
    except ValueError as exc:
        return failed(INVALID, str(exc))
    limit = int(args.get("maxRows", 10))
    clean = [r for r in rows if r.exact and r.standard and not r.undercut and not r.mark]
    shown = [candidate(r, mesh, pressure_angle) for r in rows[:limit]]
    if not rows:
        summary = "No pair of whole tooth counts fits; widen the series, minTeeth or maxTeeth."
    else:
        first = rows[0]
        summary = (f"{len(rows)} candidate{'s' if len(rows) != 1 else ''}, {len(clean)} exact, standard and clean; "
                   f"first m{_r(first.module, 4)} {first.teeth_driver}:{first.teeth_driven}"
                   + (" exact." if first.exact else f", off by {_r(first.centre_error, 4)} mm."))
    return ok(summary, mesh=mesh, gearKind=kind, total=len(rows), shown=len(shown), exactClean=len(clean),
              candidates=shown)


# -- a box ----------------------------------------------------------------------------------------------------------


def _box_of(session: Session, args: Mapping[str, Any]) -> Tuple[Optional[GearboxSpec], Optional[Dict[str, Any]]]:
    """The box a call is about: the one given inline (the session's is left as it is), else the session's."""
    if "box" in args:
        try:
            return boxes.spec_from_box(args["box"]), None
        except boxes.BoxError as exc:
            return None, failed(INVALID, exc.problems[0], f"The box cannot be held: {exc.problems[0]}",
                                problems=exc.problems)
    if session.box is None:
        return None, failed(INVALID, "The session has no box yet: give one inline as box, or hold one with gear_box "
                                     "(action load or fromWorkbook).")
    return session.box, None


def run_checks(spec: GearboxSpec) -> Tuple[List[base.Diagnostic], checks.Report]:
    """The window's pipeline on a box (``workbook.assess.assess`` without a workbook's bookkeeping): each gear's own
    checks, then the gearbox's on every gear with no error of its own."""
    cuts = geometry.bevel_cuts(spec)
    said: List[base.Diagnostic] = []
    bad = set()
    for gear in spec.gears:
        _spec, _derived, diagnostics = build.check_gear(spec, gear, cuts)
        said.extend(diagnostics)
        if any(d.is_error for d in diagnostics):
            bad.add(gear.id)
    report = checks.check(spec, bad)
    return [_once_named(d) for d in said + [d for d in report.diagnostics if d not in said]], report


_NAMED_TWICE = re.compile(r"^gear ([A-Za-z0-9_-]+): \1: ")


def _once_named(d: base.Diagnostic) -> base.Diagnostic:
    """``gear P: P: No. of teeth…`` as ``gear P: No. of teeth…``. ``check_gear`` puts the gear's id after where it
    points, which reads well after a cell (``Gears!B3: P: …``) and twice after a name."""
    message = _NAMED_TWICE.sub(lambda m: f"gear {m.group(1)}: ", d.message, count=1)
    return d if message == d.message else replace(d, message=message)


def _count(diagnostics: List[base.Diagnostic]) -> Tuple[int, int, str]:
    errors = [d for d in diagnostics if d.is_error]
    warnings = [d for d in diagnostics if not d.is_error]
    first = (errors or warnings or [None])[0]
    words = (f"{len(errors)} error{'s' if len(errors) != 1 else ''}, {len(warnings)} "
             f"warning{'s' if len(warnings) != 1 else ''}")
    return len(errors), len(warnings), words + (f": {first.message}" if first else ".")


def _edit_value(text: str) -> Any:
    try:
        return boxes.number(text)
    except ValueError:
        return text


def box_check(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    spec, refusal = _box_of(session, args)
    if refusal:
        return refusal
    diagnostics, report = run_checks(spec)
    fixes = [{"about": about, "title": fix.title, "detail": fix.detail,
              "edits": [{"item": f"{'shaft' if e.sheet == 'Shafts' else 'gear'} {e.item}",
                         "field": boxes.edit_field(e.sheet, e.key), "value": _edit_value(e.value)}
                        for e in fix.edits]}
             for about, found in report.fixes.items() for fix in found]
    meshes = []
    for (a, b), laid in report.meshes.items():
        item: Dict[str, Any] = {"a": a, "b": b, "kind": laid.kind, "sense": laid.sense}
        if laid.kind == geometry.BEVEL:
            item.update(shaftAngleDeg=_r(laid.shaft_angle), apexGapMm=_r(laid.placed))
        else:
            needed, placed = report.centres.get((a, b), (laid.needed, laid.placed))
            item.update(neededCentreMm=_r(needed), placedCentreMm=_r(placed))
            if laid.kind == geometry.CROSSED:
                item["shaftAngleDeg"] = _r(laid.shaft_angle)
        contact = report.contact.get((a, b))
        if contact is not None:
            item["contactRatio"] = _r(contact, 4)
        if laid.problem:
            item["problem"] = laid.problem
        meshes.append(item)
    errors, warnings, words = _count(diagnostics)
    out = {"checked": report.checked, "errors": errors, "warnings": warnings,
           "diagnostics": [_diagnostic(d) for d in diagnostics], "fixes": fixes, "meshes": meshes,
           "turnDeg": {gear: _r(math.degrees(theta)) for gear, theta in report.theta.items()},
           "leftOut": dict(report.layout.left_out)}
    if report.unchecked:
        out["unchecked"] = report.unchecked
        return ok(f"Not checked: {report.unchecked}", **out)
    return ok("Clean: no errors or warnings." if not diagnostics else words, **out)


def kinematics(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    spec, refusal = _box_of(session, args)
    if refusal:
        return refusal
    inputs = [s.id for s in spec.shafts if s.role == "input"]
    name = args.get("input")
    replaced: List[str] = []
    if name is None and ("speedRpm" in args or "torqueNm" in args):
        if len(inputs) != 1:
            return failed(INVALID, "speedRpm and torqueNm are for one shaft: name it as input (the box has "
                                   f"{len(inputs) or 'no'} input shaft{'s' if len(inputs) != 1 else ''}).")
        name = inputs[0]
    if name is not None:
        shaft = spec.shaft(name)
        if shaft is None:
            return failed(INVALID, f"{name} is not a shaft in the box.")
        speed = _t(args, "speedRpm", shaft.speed if shaft.role == "input" else "")
        if not speed:
            return failed(INVALID, f"{name} needs speedRpm to be the input.")
        torque = _t(args, "torqueNm", shaft.torque if shaft.role == "input" else "")
        driven = replace(shaft, role="input", speed=speed, torque=torque)
        # input names the driven shaft: in this copy it is the only one, so a box driven at S1 asked about S2 does not
        # read as two inputs that jam. The box itself is left as it is.
        replaced = [s.id for s in spec.shafts if s.role == "input" and s.id != name]
        spec = replace(spec, shafts=tuple(driven if s.id == name else
                                          replace(s, role="", speed="", torque="") if s.id in replaced else s
                                          for s in spec.shafts))
    elif not inputs:
        return failed(INVALID, "The box has no input shaft: name one as input, with speedRpm.")
    diagnostics, report = run_checks(spec)
    motion = report.motion
    ratio, between, why = checks.overall_ratio(spec, report)
    past = set(motion.past_split or ())
    shafts = []
    for shaft in spec.shafts:
        speed = motion.speeds.get(shaft.id)
        torque = motion.torques.get(shaft.id)
        item: Dict[str, Any] = {"id": shaft.id, "speedRpm": _r(speed) if speed is not None else None,
                                "turns": motion.turns(shaft.id) or None,
                                "seenFrom": motion.seen_from.get(shaft.id, "+Z")}
        if shaft.id in motion.held and torque is None:
            item["heldTorqueNm"] = _r(motion.held[shaft.id])
        else:
            item["torqueNm"] = _r(torque) if torque is not None and shaft.id not in past else None
        if shaft.id in motion.shared:
            item["note"] = f"shared with {', '.join(motion.shared[shaft.id])}; the share depends on the loads"
        elif shaft.id in past:
            item["note"] = "past a split: no torque is given"
        elif shaft.id in motion.free:
            item["note"] = "nothing settles its speed"
        shafts.append(item)
    loads = []
    for row in report.strength:
        item = {"mesh": row.name, "state": row.state}
        if row.force is not None:
            item.update(toothLoadN=_r(row.force, 3), widthMm=_r(row.width), weaker=row.weaker or None,
                        sharePct=_r(row.share * 100.0, 2) if row.share is not None else None)
        item["sides"] = [{"gear": s.gear, "rated": s.rating.rated,
                          **({"ratedN": _r(s.held, 3)} if s.held is not None else {}),
                          **({"why": s.rating.why} if not s.rating.rated else {}), "twoWay": s.two_way}
                         for s in row.sides]
        loads.append(item)
    errors = [_diagnostic(d) for d in diagnostics if d.is_error]
    out: Dict[str, Any] = {"settled": motion.settled, "ratio": _r(ratio), "between": between or None,
                           "shafts": shafts, "errors": errors}
    if name is not None and replaced:
        out["inputInsteadOf"] = replaced
    if why:
        out["ratioWhy"] = why
    for key, value in (("jammed", motion.jammed), ("later", motion.later or report.unchecked),
                       ("torqueNote", motion.torque_note)):
        if value:
            out[key] = value
    if motion.free:
        out["free"] = list(motion.free)
    if loads:
        allowable, typed = box_strength.allowable_of(spec)
        out.update(toothLoads=loads, allowableMpa=_r(allowable), allowableProvisional=not typed)
    if ratio is not None:
        summary = f"Ratio {_r(ratio, 4)} : 1, {between}."
    else:
        summary = f"No overall ratio: {why}."
    if errors:
        summary += f" {len(errors)} error{'s' if len(errors) != 1 else ''}: {errors[0]['message']}"
    return ok(summary, **out)


# -- the session's box ------------------------------------------------------------------------------------------------


def _counted(spec: GearboxSpec) -> str:
    def n(count: int, word: str) -> str:
        return f"{count} {word}{'s' if count != 1 else ''}"
    return f"{n(len(spec.shafts), 'shaft')}, {n(len(spec.gears), 'gear')}, {n(len(spec.meshes), 'mesh')}".replace(
        "meshs", "meshes")


ACTION_FIELDS = {"get": (), "load": ("box",), "fromWorkbook": ("path",), "grant": ("grant",), "dropGrant": ()}
ACTION_OPTIONAL = {"grant": ("minutes",)}


def gear_box(session: Session, args: Dict[str, Any]) -> Dict[str, Any]:
    action = args["action"]
    wanted = ACTION_FIELDS[action]
    takes = wanted + ACTION_OPTIONAL.get(action, ())
    extra = [k for k in args if k != "action" and k not in takes]
    if extra:
        return failed(INVALID, f"gear_box {action} takes {', '.join(takes) or 'nothing else'}, not "
                               f"{', '.join(extra)}.")
    missing = [k for k in wanted if k not in args]
    if missing:
        return failed(INVALID, f"gear_box {action} needs {', '.join(missing)}.")
    if action == "get":
        grant = session.grant_state()
        said = (" The grant has run out: ask sw_grant_service for a new one." if grant.get("grantExpired") else "")
        if session.box is None:
            return ok("The session has no box yet." + said, box=None, **grant)
        return ok(f"The box: {_counted(session.box)}." + said, box=boxes.box_from_spec(session.box), **grant)
    if action == "load":
        spec, refusal = _box_of(session, args)
        if refusal:
            return refusal
        session.box = spec
        return ok(f"Box held: {_counted(spec)}. Check it with gear_box_check.", box=boxes.box_from_spec(spec))
    if action == "fromWorkbook":
        try:
            path = paths.windows_path(args["path"], "path", (".xlsx",))
        except paths.PathRefused as exc:
            return failed(INVALID, str(exc))
        local = session.local(path)
        try:
            book = session.read_book(local)
        except OSError as exc:      # its strerror alone: the message would repeat the path, as this process opens it
            return failed(INVALID, f"The workbook could not be read: {exc.strerror or type(exc).__name__}.")
        except xlsx.XlsxError as exc:   # said of the path the caller gave, not of where this process opened it
            return failed(INVALID, f"The workbook could not be read: {str(exc).replace(local, path)}")
        try:
            spec, record, diagnostics, notes = boxes.from_workbook(book)
        except boxes.BoxError as exc:
            return failed(INVALID, exc.problems[0], f"The workbook was not loaded: {exc.problems[0]}",
                          problems=exc.problems, source=paths.sw_path(path))
        session.box = spec
        return ok(f"Box held from the workbook: {_counted(spec)}. Check it with gear_box_check.", box=record,
                  source=paths.sw_path(path), readWarnings=[_diagnostic(d) for d in diagnostics], notes=notes)
    if action == "grant":
        grant = args["grant"].strip()
        if not GRANT.fullmatch(grant):
            # Never echo it: a grant is not shown anywhere but where SW-Agent minted it.
            return failed(INVALID, f"grant must be the 64 hexadecimal characters sw_grant_service returned (got "
                                   f"{len(grant)} characters); it was not kept.")
        minutes = int(args.get("minutes", schemas.GRANT_MINUTES))
        session.hold_grant(grant.lower(), minutes)
        return ok(f"Grant held for this session's SolidWorks jobs for {minutes} minute{'s' if minutes != 1 else ''}, "
                  "as sw_grant_service was asked; it is never shown, written or logged.", **session.grant_state())
    session.drop_grant()
    return ok("Grant forgotten.", grantHeld=False)


HANDLERS: Dict[str, Callable[[Session, Dict[str, Any]], Dict[str, Any]]] = {
    "gear_describe": describe,
    "gear_solve_pair": solve_pair,
    "gear_box_check": box_check,
    "gear_kinematics": kinematics,
    "gear_box": gear_box,
}
