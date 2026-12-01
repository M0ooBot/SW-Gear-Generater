r"""M1's job fixtures: every representative part job, the trace swbuild makes of it on a fake, and rule H's vectors.

    .venv/bin/python probe/csharp/m1_fixtures.py            # write tests/fixtures/jobs/m1/
    .venv/bin/python probe/csharp/m1_fixtures.py --check    # regenerate in memory and compare; exit 1 on drift
    python.exe probe\csharp\m1_fixtures.py --check           # the same under Windows Python

PLAN-MCP §2.7, guards 2 and 3. Guard 2: "For each kind, the plan's ops as JSON, the trace the Python fake records when
``swbuild.build`` runs them, and what the fake answered each call, are written to ``tests/fixtures/jobs/``. The C#
interpreter runs the same ops against a fake that replays those answers and must produce the same trace." Guard 3:
``sense_reading``'s cases exported as JSON for the C# rule H.

What is written, under ``tests/fixtures/jobs/m1/`` (the format in full is :data:`FORMAT`, and
``/tmp/gear-m1-fixture-shape.txt`` while M1 is being built):

* ``<name>.job.json``: the ``part.build`` job exactly as it goes on the wire (``jobs.serialise.job_to_data`` plus the
  ``library`` block ``jobs.parts`` adds), its plan the strip's plan for the gear (``gears.plan_for``) with the default
  template and its terminal ``SaveAs`` dropped. Part ops only (:data:`PART_OPS`).
* ``<name>.trace.json``: per scenario, what the fake answers (``answers``: position-free, enough for a C# fake to
  answer every call), every call ``swbuild.build`` made through the ``SolidWorks`` protocol in order with its
  arguments by name and what came back (``trace``), and the ``BuildResult`` it made (``result``).
* ``sense_vectors.json``: rule H, ``swcom.sense_reading``, on every case ``tests/test_swcom_sense.py`` runs it on.
* ``index.json``: the fixtures, the ops each covers, and which part ops none covers.

The fake is ``tests/test_swbuild.py``'s ``FakeSolidWorks`` with two answers made as SolidWorks gave them in M0
(:class:`MeasuredFake`): a coincident relation between two points that are already one is answered "already one
point" by where the points were drawn, not for one named pair (M0's reference sent 12 of the spur's 20 relations on
both 2026 and 2024; this rule sends the same 12), and ``link_dimension`` answers its equation's index as ``Add2``
does. Nothing here imports pythoncom or talks to SolidWorks.

Deterministic: no time, no randomness, no path of this machine in any file; the JSON is written with LF line ends.
``--check`` compares parsed JSON, so a checkout that turned LF into CRLF still compares equal.
"""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import math
import os
import sys
from dataclasses import fields
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for _path in (os.path.join(REPO, "src"), os.path.join(REPO, "tests")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from gear_generator import findings, swbuild, swcom  # noqa: E402
from gear_generator.gears import base, kind_for, plan_for  # noqa: E402
from gear_generator.gears.equations import DEGREES, RADIANS  # noqa: E402
from gear_generator.jobs import serialise  # noqa: E402
from gear_generator.jobs.model import Job, JobError, expectations, without_save  # noqa: E402
from gear_generator.spec import GearSpec  # noqa: E402
from gear_generator.swcom import DocInfo, SolidWorksError  # noqa: E402

from test_swbuild import FakeSolidWorks  # noqa: E402  (tests/ is on the path above)

OUT = os.path.join(REPO, "tests", "fixtures", "jobs", "m1")
GENERATOR = "probe/csharp/m1_fixtures.py"
TRACE_FORMAT = "gear-generator/m1-job-trace"
VECTORS_FORMAT = "gear-generator/rule-h-vectors"
INDEX_FORMAT = "gear-generator/m1-job-fixtures"
FORMAT_VERSION = 1
LIBRARY = {"name": "gear-generator", "minVersion": "0.4.0"}      # as jobs.parts writes it; the test holds them together
REQUEST_KEY = "gj-fixture-m1-{}"

# What a part job may hold: every op but the assembly's and the save (PLAN-MCP §2.3: a job never saves).
NOT_PART_OPS = (base.NewAssembly, base.SaveAs, base.AddComponent, base.Fix, base.Unfix, base.Place, base.Mate)
PART_OPS = tuple(op for op in base.OPS if op not in NOT_PART_OPS)

# The answers' fixed rules (see FORMAT): where they are not data, they are named so a C# fake can say it follows them.
SHARED_POINTS = "location"
EQUATION_INDEX = "count"
SHARED_TOLERANCE_MM = 1e-9       # FakeRun.cs's 1e-12 m, the trial's fake (probe/csharp/spur/fake/FakeRun.cs PointAt)
ALREADY_ONE_POINT = "already one point"

FORMAT = """\
<name>.trace.json: {"format", "formatVersion", "name", "about", "job": "<name>.job.json", "jobSha256", "kind",
"recipe", "spec", "warnings", "generator", "protocol": "swbuild.SolidWorks", "scenarios": [{"name", "about",
"answers": {"revision", "document": {"title", "path", "docType"}, "trig", "rebuild", "renamed": {asked: kept},
"renamedDimensions": {asked: kept}, "sketchStatus": {"default": 3, sketch: n}, "equationValues": {name: value} or
null when never asked, "sharedPoints": "location", "relationNotes": [{"sketch", "kind", "refs", "note"}],
"equationIndex": "count", "refuse": [{"call", "when": {parameter: value}, "raise": {"type", "message"}}]},
"trace": [{"seq", "call", "args": {parameter: value}, "result": value} or {..., "raised": {"type", "message"}}],
"result": {"ok", "kind", "recipe", "document", "trig", "done", "failures": [[what, why]], "stoppedAt", "features",
"dimensions", "manual", "checks", "rebuilt"}}]}. jobSha256 is the SHA-256 of the job as canonical JSON (keys sorted,
no spaces, UTF-8)."""


# -- the representatives ------------------------------------------------------------------------------------------------


def _crown_shaft_angle() -> str:
    from gear_generator.gears.bevel import crown_shaft_angle
    angle = crown_shaft_angle(40, 20)
    assert angle is not None and abs(angle - 120.0) < 1e-9, angle
    return "120"


# name -> (about, spec). Every representative PLAN-MCP §5 M1 names, in its order.
GEARS: Tuple[Tuple[str, str, Callable[[], GearSpec]], ...] = (
    ("spur_involute", "A spur gear, recipe A (the involute): M0's gear, m 1.5 z 25, bore 10.",
     lambda: GearSpec(recipe="A")),
    ("spur_arcs", "A spur gear, recipe B (circular arcs for the flanks).",
     lambda: GearSpec(recipe="B")),
    ("spur_shifted", "A spur pinion with a positive profile shift: m 1.5 z 14, x = +0.2, bore 6.",
     lambda: GearSpec(teeth="14", profile_shift="0.2", bore="6")),
    ("helical", "A helical gear: m 1.5 z 25, helix 20° right hand, swept with a twist.",
     lambda: GearSpec(kind="helical", helix_angle="20", hand="right")),
    ("herringbone_grooved", "A herringbone gear with a 3 mm centre groove: helix 25°, left hand, face 20 mm, mirrored.",
     lambda: GearSpec(kind="herringbone", helix_angle="25", hand="left", groove="3", face_width="20")),
    ("ring_internal", "An internal spur ring: m 1.5 z 60, the rim root + 6 modules, no bore.",
     lambda: GearSpec(teeth="60", teeth_side="internal", bore="")),
    ("bevel", "A straight bevel gear, cone form: z 20 against z 40 at 90°, face 8, bore 8; revolved and lofted.",
     lambda: GearSpec(kind="bevel", teeth="20", mate_teeth="40", shaft_angle="90", face_width="8", bore="8")),
    ("crown", "A straight bevel gear, crown form (pitch cone 90°): z 40 against z 20 at 120°, face 8, bore 8.",
     lambda: GearSpec(kind="bevel", teeth="40", mate_teeth="20", shaft_angle=_crown_shaft_angle(), face_width="8",
                      bore="8")),
    ("printed_dflat", "A printed spur gear: bore 10 with the printed allowance and a D flat 8.5 mm across, nozzle 0.4.",
     lambda: GearSpec(process="printed", drive="flat", flat="8.5", bore="10", nozzle="0.4")),
)

LAYOUT = ("layout_line_axis", "A layout part of three shafts (after W6's fixture B): S1 along Z+ at x = -30 through "
          "two made planes, one flipped; S2 along X+ through two; S3 slanted on a fixed line. Covers RefPlane, an Axis "
          "through made planes, and LineAxis, which no gear plan uses.")


def layout_spec():
    """W6's fixture B (``tests/test_workbook_turned.py``, ``crossed_slant``), moved 10 mm up as ``crossed_off_base``,
    and S1 moved to x = -30 so its X plane is made flipped."""
    from gear_generator.workbook.model import Box, Gear, GearboxSpec, Mesh, Shaft
    helix = dict(helix_angle="45", hand="right")
    return GearboxSpec(
        box=Box(name="Crossed_Slant", pressure_angle="20", efficiency="98"),
        shafts=(Shaft("S1", "frame", "-30", "10", "0", "Z+", "input", "", "1000", "5"),
                Shaft("S2", "frame", "0", "94.852814", "8", "X+", ""),
                Shaft("S3", "frame", "-110", "94.852814", "8", "-1, 1.732050807569, 0", "output")),
        gears=(Gear("G1", "S1", "10", "helical", "external", "20", "2", "", "16", "6", **helix),
               Gear("G2", "S2", "0", "helical", "external", "40", "2", "", "16", "8", **helix),
               Gear("G3", "S2", "-110", "bevel", "external", "20", "2.5", "", "10", "8"),
               Gear("G4", "S3", "0", "bevel", "external", "30", "2.5", "", "10", "8")),
        meshes=(Mesh("G1", "G2"), Mesh("G3", "G4")))


def gear_plan(spec: GearSpec) -> Tuple[base.BuildPlan, List[str]]:
    """The strip's plan for ``spec`` (``gears.plan_for``) with the default template and no path, its ``SaveAs``
    dropped, and the gear's warnings. Refuses a gear that does not work out."""
    kind = kind_for(spec)
    derived = kind.derive(spec)
    said = kind.validate(spec, derived)
    errors = [d.message for d in said if d.is_error]
    if errors:
        raise JobError(f"The representative does not work out: {' '.join(errors)}")
    return without_save(plan_for(spec, derived, "", "")), [d.message for d in said if not d.is_error]


def layout_plan() -> base.BuildPlan:
    from gear_generator.workbook import layout
    return without_save(layout.layout_plan(layout.shaft_layouts(layout_spec()), "", ""))


# -- the job ------------------------------------------------------------------------------------------------------------


def part_plan_refusals(plan: base.BuildPlan) -> List[str]:
    """Why ``plan`` cannot be a ``part.build`` job's plan; empty when it can."""
    problems = []
    if plan.path:
        problems.append("A job's plan names no path: the build never saves.")
    if not plan.ops or not isinstance(plan.ops[0], base.NewPart):
        problems.append("A part job's plan starts with NewPart.")
    elif plan.ops[0].template:
        problems.append(f"The part template {plan.ops[0].template!r} is refused: SW-Agent makes the part from "
                        "SolidWorks' default template.")
    for index, op in enumerate(plan.ops):
        if not isinstance(op, PART_OPS):
            problems.append(f"Step {index} is a {type(op).__name__}, which is not a part op.")
        elif index and isinstance(op, base.NewPart):
            problems.append(f"Step {index} is a second NewPart.")
    problems.extend(plan.check())
    return problems


def job_data(name: str, plan: base.BuildPlan) -> Dict[str, Any]:
    """The wire job for ``plan``: ``serialise.job_to_data`` (§2.3's keys) and the ``library`` block."""
    problems = part_plan_refusals(plan)
    if problems:
        raise JobError(f"{name}: " + " ".join(problems))
    if plan.notes:          # plan_to_data refuses notes: they are for the person at the window, not for the job
        plan = base.BuildPlan(kind=plan.kind, recipe=plan.recipe, ops=plan.ops)
    job = Job(request_key=REQUEST_KEY.format(name), plan=plan, expect=expectations(plan))
    data = serialise.job_to_data(job)
    data["library"] = dict(LIBRARY)
    return data


def job_from_data(data: Dict[str, Any]) -> base.BuildPlan:
    """The plan a fixture's job holds, read back with ``serialise.plan_from_data`` and held to :func:`part_plan_refusals`
    and to its own expectations."""
    plan = serialise.plan_from_data(data["plan"])
    problems = part_plan_refusals(plan)
    if problems:
        raise JobError(" ".join(problems))
    expect = expectations(plan)
    if data["expect"]["globals"] != {"degrees": expect.degrees, "radians": expect.radians}:
        raise JobError("The job's expected globals are not its plan's.")
    return plan


def canonical(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def sha256(data: Any) -> str:
    return hashlib.sha256(canonical(data)).hexdigest()


# -- the fake, and the trace --------------------------------------------------------------------------------------------


class MeasuredFake(FakeSolidWorks):
    """``FakeSolidWorks`` answering two things as SolidWorks did in M0, and keeping what it answered.

    * ``add_relation``: a coincident between two refs that are one sketch point answers "already one point" (and adds
      nothing), as ``swcom.Session.add_relation`` reads it. Which refs are one point is decided by where they were
      drawn: each centre, start and end of an entity in the open sketch is one point with any drawn before it at the
      same (x, y) within :data:`SHARED_TOLERANCE_MM`; the sketch origin is never one of them (probe curve_end_points;
      FakeRun.cs's ``PointAt``). On M0's spur this sends 12 of the 20 relations, as the 2026 and 2024 references did.
      ``FakeSolidWorks`` itself names one pair only.
    * ``add_global_variable`` and ``link_dimension``: the index ``Add2`` gave the equation (the trig check's is deleted
      before the first global), as ``Session._add_equation`` returns it. ``FakeSolidWorks`` answers 0 for a link.
    * ``renamed_dimensions``: the name SolidWorks kept for a feature's own dimension (the second item ``extrude``,
      ``circular_pattern``, ``ref_plane`` and ``sweep_cut`` return), for a scenario that needs one.
    """

    def __init__(self, *, renamed_dimensions: Optional[Dict[str, str]] = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.renamed_dimensions = dict(renamed_dimensions or {})
        self.equation_count = 0
        self.sketch_id = ""
        self.points: Dict[str, Tuple[float, float]] = {}
        self.pool: List[Tuple[float, float]] = []
        self.notes: List[Dict[str, Any]] = []

    # the shared points

    def _point(self, xy: Sequence[float]) -> Tuple[float, float]:
        for known in self.pool:
            if abs(known[0] - xy[0]) < SHARED_TOLERANCE_MM and abs(known[1] - xy[1]) < SHARED_TOLERANCE_MM:
                return known
        made = (float(xy[0]), float(xy[1]))
        self.pool.append(made)
        return made

    def open_sketch(self, handle, plane):
        super().open_sketch(handle, plane)
        self.sketch_id, self.points, self.pool = handle, {}, []

    def sketch_circle(self, handle, centre, radius, construction=False):
        super().sketch_circle(handle, centre, radius, construction)
        self.points[f"{handle}.centre"] = self._point(centre)

    def sketch_arc(self, handle, centre, start, end, direction=1, construction=False):
        super().sketch_arc(handle, centre, start, end, direction, construction)
        for where, xy in (("centre", centre), ("start", start), ("end", end)):
            self.points[f"{handle}.{where}"] = self._point(xy)

    def sketch_line(self, handle, start, end, construction=False):
        super().sketch_line(handle, start, end, construction)
        for where, xy in (("start", start), ("end", end)):
            self.points[f"{handle}.{where}"] = self._point(xy)

    def sketch_point(self, handle, at):
        super().sketch_point(handle, at)
        self.points[handle] = self._point(at)

    def sketch_equation_curve(self, handle, x, y, t1, t2, start, end):
        super().sketch_equation_curve(handle, x, y, t1, t2, start, end)
        for where, xy in (("start", start), ("end", end)):
            self.points[f"{handle}.{where}"] = self._point(xy)

    def add_relation(self, kind, refs):
        self._log("add_relation", kind, *refs)
        if kind == "coincident" and len(refs) == 2:
            a, b = self.points.get(refs[0]), self.points.get(refs[1])
            if a is not None and a is b:
                self.notes.append({"sketch": self.sketch_id, "kind": kind, "refs": list(refs),
                                   "note": ALREADY_ONE_POINT})
                return ALREADY_ONE_POINT
        return ""

    # the equation indexes

    def add_global_variable(self, name, expression):
        super().add_global_variable(name, expression)
        self.equation_count += 1
        return self.equation_count - 1

    def link_dimension(self, dimension, expression):
        super().link_dimension(dimension, expression)
        self.equation_count += 1
        return self.equation_count - 1

    # a feature's own dimension, as kept

    def extrude(self, handle, sketch, name, depth, depth_dim):
        kept, dim = super().extrude(handle, sketch, name, depth, depth_dim)
        return kept, self.renamed_dimensions.get(dim, dim)

    def circular_pattern(self, handle, name, axis, feature, count, count_dim):
        kept, dim = super().circular_pattern(handle, name, axis, feature, count, count_dim)
        return kept, self.renamed_dimensions.get(dim, dim)

    def ref_plane(self, handle, name, plane, offset, flip, offset_dim):
        kept, dim = super().ref_plane(handle, name, plane, offset, flip, offset_dim)
        return kept, self.renamed_dimensions.get(dim, dim)

    def sweep_cut(self, handle, profile, path, name, twist, reverse, twist_dim):
        kept, dim = super().sweep_cut(handle, profile, path, name, twist, reverse, twist_dim)
        return kept, self.renamed_dimensions.get(dim, dim)


def protocol() -> Dict[str, inspect.Signature]:
    """Every member of ``swbuild.SolidWorks`` by name, with its signature."""
    return {name: inspect.signature(member) for name, member in vars(swbuild.SolidWorks).items()
            if callable(member) and not name.startswith("_")}


PROTOCOL = protocol()


def plain(value: Any, where: str = "value") -> Any:
    """``value`` as JSON: tuples as arrays, a ``DocInfo`` as ``{"title", "path", "docType"}``; refuses anything else
    and any number that is not finite."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{where} is {value!r}, which strict JSON cannot hold.")
        return value
    if isinstance(value, DocInfo):
        return {"title": value.title, "path": value.path, "docType": value.doc_type}
    if isinstance(value, (tuple, list)):
        return [plain(v, f"{where}[{i}]") for i, v in enumerate(value)]
    if isinstance(value, dict):
        return {str(k): plain(v, f"{where}[{k!r}]") for k, v in value.items()}
    raise ValueError(f"{where} is a {type(value).__name__}, which a trace does not carry.")


class Recorder:
    """Stands between ``swbuild.build`` and a fake: every protocol call, its arguments by parameter name (defaults
    applied) and what came back or what was raised. A member outside the protocol is refused, so the trace is every
    call ``swbuild`` made."""

    def __init__(self, sw: Any) -> None:
        self._sw = sw
        self.trace: List[Dict[str, Any]] = []

    @property
    def revision(self):
        return self._sw.revision

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_") or name not in PROTOCOL:
            raise AttributeError(f"swbuild reached {name!r}, which is not in the SolidWorks protocol.")
        member, signature = getattr(self._sw, name), PROTOCOL[name]

        def recorded(*args: Any, **kwargs: Any) -> Any:
            bound = signature.bind(None, *args, **kwargs)
            bound.apply_defaults()
            entry: Dict[str, Any] = {"seq": len(self.trace) + 1, "call": name,
                                     "args": {k: plain(v, f"{name}.{k}") for k, v in list(bound.arguments.items())[1:]}}
            self.trace.append(entry)
            try:
                out = member(*args, **kwargs)
            except Exception as exc:
                entry["raised"] = {"type": type(exc).__name__, "message": str(exc)}
                raise
            entry["result"] = plain(out, f"{name} result")
            return out

        return recorded


def result_data(result: swbuild.BuildResult) -> Dict[str, Any]:
    return {"ok": result.ok, "kind": result.kind, "recipe": result.recipe, "document": result.document,
            "trig": result.trig, "done": list(result.done), "failures": [list(f) for f in result.failures],
            "stoppedAt": result.stopped_at, "features": list(result.features), "dimensions": dict(result.dimensions),
            "manual": list(result.manual), "checks": list(result.checks), "rebuilt": result.rebuilt}


# -- the scenarios ------------------------------------------------------------------------------------------------------


class Scenario:
    """One build of a fixture's plan: the fake's settings, and the refusals it answers (call, parameter, value,
    sentence), each made through ``FakeSolidWorks.fail_on`` (raised when that call is made with that value)."""

    def __init__(self, name: str, about: str, *, trig: str = DEGREES, rename: Optional[Dict[str, str]] = None,
                 renamed_dimensions: Optional[Dict[str, str]] = None, statuses: Optional[Dict[str, int]] = None,
                 values: Optional[Dict[str, float]] = None, rebuild_ok: bool = True,
                 refuse: Sequence[Tuple[str, str, str, str]] = ()) -> None:
        self.name, self.about, self.trig = name, about, trig
        self.rename = dict(rename or {})
        self.renamed_dimensions = dict(renamed_dimensions or {})
        self.statuses = dict(statuses or {})
        self.values = dict(values or {})
        self.rebuild_ok = rebuild_ok
        self.refuse = list(refuse)

    def fake(self) -> MeasuredFake:
        if len({call for call, _, _, _ in self.refuse}) != len(self.refuse):
            raise ValueError(f"{self.name}: FakeSolidWorks.fail_on holds one refusal per call.")
        return MeasuredFake(trig=self.trig, rename=self.rename, renamed_dimensions=self.renamed_dimensions,
                            statuses=self.statuses, values=self.values, rebuild_ok=self.rebuild_ok,
                            fail_on={call: (value, message) for call, _, value, message in self.refuse})


def clean(trig: str) -> Scenario:
    if trig == DEGREES:
        return Scenario("degrees", "Every step answered as SolidWorks 2026 and 2024 answered M0: a new part in degrees, "
                        "every name kept, every sketch fully defined, the rebuild clean.")
    return Scenario("radians", "As 'degrees', in a part whose trig units are radians: each global with a radian form "
                    "is added in it, and the values read back are the radian document's.", trig=RADIANS)


def _first(plan: base.BuildPlan, kind: type) -> Any:
    return next(op for op in plan.ops if isinstance(op, kind))


def _ops(plan: base.BuildPlan, kind: type) -> List[Any]:
    return [op for op in plan.ops if isinstance(op, kind)]


def failures(name: str, plan: base.BuildPlan) -> List[Scenario]:
    """The scenarios beyond the clean two that a fixture carries: each a way a step can go that the C# must judge as
    swbuild does (stop at the first failure, rebuild once anyway, verify only a clean build, a check is not a
    failure)."""
    out: List[Scenario] = []
    if name == "spur_involute":
        cut = _ops(plan, base.Cut)[0]
        dimension = _ops(plan, base.Dimension)[2]
        bore = _ops(plan, base.Cut)[-1]
        sketch = _ops(plan, base.CloseSketch)[1]
        value = _first(plan, base.AddGlobal)
        named = [op for op in plan.globals() if op.name == "Base Diameter"][0]
        expected = plan.values(DEGREES)[named.name]
        out += [
            Scenario("renamed-feature", f"SolidWorks keeps the cut {cut.name!r} as {cut.name + '1'!r}: the build stops "
                     "there, rebuilds once and verifies nothing.", rename={cut.name: cut.name + "1"}),
            Scenario("renamed-dimension", f"SolidWorks keeps the dimension {dimension.name!r} as 'D1': the build stops "
                     "at it.", rename={dimension.name: "D1"}),
            Scenario("refused-step", f"FeatureCut4 makes nothing for {bore.name!r}: the build stops at the last cut "
                     "with SolidWorks' sentence.",
                     refuse=[("cut_extrude", "name", bore.name,
                              f"FeatureCut4 would not cut {bore.sketch} through the part as {bore.name}.")]),
            Scenario("under-defined-sketch", f"{sketch.name!r} reads under-defined (2) after the rebuild: a check, not "
                     "a failure.", statuses={sketch.name: 2}),
            Scenario("value-off", f"The Equation Manager reads {named.name!r} 0.01 mm off the maths: a failure "
                     "naming both values.", values={named.name: expected + 0.01}),
            Scenario("rebuild-false", "The rebuild answers False: the build is not rebuilt, its globals are still "
                     "read back.", rebuild_ok=False),
        ]
        assert value.name == "No. of Teeth"
    elif name == "helical":
        sweep = _first(plan, base.SweepCut)
        out.append(Scenario("renamed-twist-dimension", f"SolidWorks keeps the twist of {sweep.name!r} as 'D3' "
                            f"instead of {sweep.twist_dim!r}: the build stops at the sweep.",
                            renamed_dimensions={sweep.twist_dim: "D3"}))
    elif name == "herringbone_grooved":
        mirror = _first(plan, base.MirrorBody)
        out.append(Scenario("renamed-mirror", f"SolidWorks keeps the mirror {mirror.name!r} as "
                            f"{mirror.name + '1'!r}: the build stops there.", rename={mirror.name: mirror.name + "1"}))
    elif name == "bevel":
        loft = _first(plan, base.LoftCut)
        out.append(Scenario("refused-loft", f"InsertCutBlend makes nothing for {loft.name!r}: the build stops at the "
                            "loft.", refuse=[("loft_cut", "name", loft.name,
                                              f"InsertCutBlend would not loft a cut through "
                                              f"{', '.join(loft.profiles)} as {loft.name}.")]))
    elif name == "layout_line_axis":
        line = _first(plan, base.LineAxis)
        out.append(Scenario("renamed-line-axis", f"SolidWorks keeps the axis {line.name!r} as 'Axis1': the build "
                            "stops at it.", rename={line.name: "Axis1"}))
    return out


def run(plan: base.BuildPlan, scenario: Scenario) -> Dict[str, Any]:
    """``swbuild.build`` on the plan, on the scenario's fake, through the recorder: the scenario's entry."""
    fake = scenario.fake()
    recorder = Recorder(fake)
    result = swbuild.build(recorder, plan)
    trace = recorder.trace
    asked = [e for e in trace if e["call"] == "equation_values"]
    new_part = next(e for e in trace if e["call"] == "new_part")
    refuse = []
    for call, parameter, value, message in scenario.refuse:
        raised = [e for e in trace if e["call"] == call and "raised" in e]
        if len(raised) != 1 or raised[0]["args"][parameter] != value:
            raise AssertionError(f"{scenario.name}: the refusal of {call} {parameter}={value!r} was not met once.")
        refuse.append({"call": call, "when": {parameter: value},
                       "raise": {"type": "SolidWorksError", "message": message}})
    answers = {
        "revision": list(fake.revision),
        "document": new_part["result"],
        "trig": scenario.trig,
        "rebuild": scenario.rebuild_ok,
        "renamed": dict(scenario.rename),
        "renamedDimensions": dict(scenario.renamed_dimensions),
        "sketchStatus": {"default": swbuild.FULLY_DEFINED, **scenario.statuses},
        "equationValues": asked[0]["result"] if asked else None,
        "sharedPoints": SHARED_POINTS,
        "relationNotes": list(fake.notes),
        "equationIndex": EQUATION_INDEX,
        "refuse": refuse,
    }
    return {"name": scenario.name, "about": scenario.about, "answers": answers, "trace": trace,
            "result": result_data(result)}


# -- rule H -------------------------------------------------------------------------------------------------------------


def _number(v: float) -> Any:
    if math.isnan(v):
        return "NaN"
    if math.isinf(v):
        return "Infinity" if v > 0 else "-Infinity"
    return v


def _vector(v: Sequence[float]) -> List[Any]:
    return [_number(float(x)) for x in v]


def sense_vectors() -> List[Dict[str, Any]]:
    """Every case ``tests/test_swcom_sense.py`` runs rule H on, with what ``swcom.sense_reading`` says."""
    import itertools
    import re

    cases: List[Tuple[str, Any, Sequence[Sequence[float]], Sequence[Sequence[float]], bool, str]] = []

    def k_positive(internal: bool, sigma_a: int, sigma_b: int) -> bool:
        return -((-1 if internal else 1) * sigma_a * sigma_b) > 0

    facings = ((1, 1), (1, -1), (-1, 1), (-1, -1))
    tables = ("GEAR_MATE_FLIP_NEEDED_ON_2026", "GEAR_MATE_FLIP_NEEDED_ON_2024", "GEAR_MATE_FLIP_NEEDED_MORE_ON_2026",
              "GEAR_MATE_FLIP_NEEDED_MORE_ON_2024")
    seen = set()
    for table in tables:
        for case in getattr(findings, table):
            internal = "ring" in case or "annulus" in case
            match = re.search(r"([+-])([+-])$", case)
            for sigma_a, sigma_b in ([tuple(1 if c == "+" else -1 for c in match.groups())] if match else facings):
                if (internal, sigma_a, sigma_b) in seen:
                    continue            # the same inputs from another table or case: one vector serves
                seen.add((internal, sigma_a, sigma_b))
                axes = ((0.0, 0.0, float(sigma_a)), (0.0, 0.0, float(sigma_b)))
                for reverse, tau_a, tau_b, swapped in itertools.product((True, False), (1, -1), (1, -1),
                                                                        (False, True)):
                    d_a, d_b = tuple(tau_a * v for v in axes[0]), tuple(tau_b * v for v in axes[1])
                    cases.append(("recorded parallel case" + (" inside a ring" if internal else ""), reverse,
                                  (d_b, d_a) if swapped else (d_a, d_b), axes,
                                  k_positive(internal, sigma_a, sigma_b), ""))
    for direction in ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.6, 0.0, 0.8), (-0.5, 0.8660254037844386, 0.0)):
        for internal in (False, True):
            for sigma_a, sigma_b in facings:
                axes = (tuple(sigma_a * v for v in direction), tuple(sigma_b * v for v in direction))
                for reverse, tau_a, tau_b, swapped in itertools.product((True, False), (1, -1), (1, -1),
                                                                        (False, True)):
                    d_a, d_b = tuple(tau_a * v for v in axes[0]), tuple(tau_b * v for v in axes[1])
                    cases.append(("parallel, any family", reverse, (d_b, d_a) if swapped else (d_a, d_b), axes,
                                  k_positive(internal, sigma_a, sigma_b), ""))
    for angle in (30, 60, 90, 120, 150):
        turned = (math.sin(math.radians(angle)), 0.0, math.cos(math.radians(angle)))
        axes = ((0.0, 0.0, 1.0), turned)
        for reverse, tau_a, tau_b, same, swapped in itertools.product((True, False), (1, -1), (1, -1), (True, False),
                                                                      (False, True)):
            d_a, d_b = tuple(tau_a * v for v in axes[0]), tuple(tau_b * v for v in axes[1])
            cases.append((f"turned {angle}°", reverse, (d_b, d_a) if swapped else (d_a, d_b), axes, same, ""))
    bevel = ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    cases += [("bevel at 90°", False, bevel, bevel, False, ""), ("bevel at 90°", True, bevel, bevel, False, ""),
              ("bevel at 90°", True, ((0.0, 0.0, 1.0), (-1.0, 0.0, 0.0)), bevel, False, "")]
    mate = "G1 meshes G2 in R.SLDASM"
    for directions in (((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)), ((0.0, 0.0, 1.0), (0.0, 0.0, -2.0)),
                       ((1.0, 0.0, 0.0), (0.0, 0.2, 0.98))):
        cases.append(("refused: not one along each gear", True, directions, bevel, False, mate))
    z = (0.0, 0.0, 1.0)
    cases += [("refused: cannot be judged", None, (z, z), (z, z), True, ""),
              ("refused: cannot be judged", True, (z,), (z, z), True, ""),
              ("refused: cannot be judged", True, ((0.0, 0.0, 0.0), z), (z, z), True, ""),
              ("refused: cannot be judged", True, (z, z), (z, (0.0, 0.0, float("nan"))), True, ""),
              ("refused: cannot be judged", "yes", (z, z), (z, z), True, mate)]

    out = []
    for index, (group, reverse, directions, axes, same, mate_name) in enumerate(cases, start=1):
        entry: Dict[str, Any] = {"id": f"h{index:04d}", "group": group,
                                 "input": {"reverse": reverse, "directions": [_vector(d) for d in directions],
                                           "axes": [_vector(a) for a in axes], "sameSense": same, "mate": mate_name}}
        try:
            right, taus = swcom.sense_reading(reverse, directions, axes, same, mate=mate_name)
            entry["expect"] = {"right": right, "taus": list(taus)}
        except SolidWorksError as exc:
            entry["expect"] = {"raises": {"type": type(exc).__name__, "message": str(exc)}}
        out.append(entry)
    return out


# -- writing ------------------------------------------------------------------------------------------------------------


def _render(value: Any, level: int = 0) -> str:
    """JSON with one space of indent per level, but a trace entry or a vector on one line of its own."""
    one = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(", ", ": "))
    record = isinstance(value, dict) and (("seq" in value and "call" in value) or ("id" in value and "input" in value))
    if record or not isinstance(value, (dict, list)) or not value:
        return one
    pad, inner = " " * level, " " * (level + 1)
    if isinstance(value, list):
        return "[\n" + ",\n".join(inner + _render(v, level + 1) for v in value) + "\n" + pad + "]"
    return "{\n" + ",\n".join(f"{inner}{json.dumps(k, ensure_ascii=False)}: {_render(v, level + 1)}"
                              for k, v in value.items()) + "\n" + pad + "}"


def job_text(data: Dict[str, Any]) -> str:
    """The job file: as the M0 fixture is written (indent 1), so a reader can see each op."""
    return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=1, separators=(",", ": ")) + "\n"


def fixture(name: str, about: str, plan: base.BuildPlan, spec: Any, warnings: List[str]) -> Tuple[Dict, Dict]:
    job = job_data(name, plan)
    plan = job_from_data(job)              # the trace is of the job's plan as read back, exactly what the C# gets
    scenarios = [run(plan, clean(DEGREES)), run(plan, clean(RADIANS))] + [run(plan, s) for s in failures(name, plan)]
    trace = {"format": TRACE_FORMAT, "formatVersion": FORMAT_VERSION, "name": name, "about": about,
             "job": f"{name}.job.json", "jobSha256": sha256(job), "kind": plan.kind, "recipe": plan.recipe,
             "spec": spec, "warnings": warnings, "generator": GENERATOR, "protocol": "swbuild.SolidWorks",
             "scenarios": scenarios}
    return job, trace


def generate() -> Dict[str, Any]:
    """Every file, by its name under :data:`OUT`, as parsed JSON."""
    files: Dict[str, Any] = {}
    entries = []
    for name, about, make in GEARS:
        spec = make()
        plan, warnings = gear_plan(spec)
        job, trace = fixture(name, about, plan, {"gear": spec.to_dict()}, warnings)
        files[f"{name}.job.json"], files[f"{name}.trace.json"] = job, trace
        entries.append((name, about, job, trace))
    name, about = LAYOUT
    spec = layout_spec()
    job, trace = fixture(name, about, layout_plan(), {"layoutShafts": [
        {f.name: getattr(shaft, f.name) for f in fields(shaft)} for shaft in spec.shafts]}, [])
    files[f"{name}.job.json"], files[f"{name}.trace.json"] = job, trace
    entries.append((name, about, job, trace))

    covered: Dict[str, List[str]] = {cls.__name__: [] for cls in PART_OPS}
    listed = []
    for name, about, job, trace in entries:
        ops: Dict[str, int] = {}
        for op in job["plan"]["ops"]:
            ops[op["op"]] = ops.get(op["op"], 0) + 1
        for op in ops:
            covered[op].append(name)
        listed.append({"name": name, "about": about, "kind": job["plan"]["kind"], "recipe": job["plan"]["recipe"],
                       "job": f"{name}.job.json", "trace": f"{name}.trace.json", "jobSha256": trace["jobSha256"],
                       "ops": ops, "scenarios": [s["name"] for s in trace["scenarios"]]})
    vectors = sense_vectors()
    files["sense_vectors.json"] = {"format": VECTORS_FORMAT, "formatVersion": FORMAT_VERSION,
                                   "source": "swcom.sense_reading", "entityAlong": swcom.ENTITY_ALONG,
                                   "generator": GENERATOR, "count": len(vectors), "vectors": vectors}
    files["index.json"] = {
        "format": INDEX_FORMAT, "formatVersion": FORMAT_VERSION, "generator": GENERATOR,
        "regenerate": "python probe/csharp/m1_fixtures.py (--check to compare)",
        "traceFormat": FORMAT, "partOps": [cls.__name__ for cls in PART_OPS],
        "notPartOps": [cls.__name__ for cls in NOT_PART_OPS],
        "coverage": covered,
        "uncovered": {op: "No plan in Gear Generator makes this op (gears/, workbook/layout.py), so no fixture holds "
                          "it." for op, names in covered.items() if not names},
        "fixtures": listed, "senseVectors": "sense_vectors.json"}
    return files


def text_of(name: str, data: Any) -> str:
    return job_text(data) if name.endswith(".job.json") else _render(data) + "\n"


def write(out: str = OUT) -> List[str]:
    os.makedirs(out, exist_ok=True)
    written = []
    for name, data in generate().items():
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text_of(name, data))
        written.append(name)
    stale = sorted(set(os.listdir(out)) - set(written))
    if stale:
        print(f"note: {out} also holds {', '.join(stale)}, not written by this run", file=sys.stderr)
    return written


# Across platforms the C runtime's sin, cos and tan differ in their last bits (Windows' against glibc: 17.182694782833103
# against 17.182694782833106 for one dimension's place), so a fresh generation elsewhere is compared, number by number,
# to this relative tolerance, a few hundred units in the last place and far inside VALUE_TOLERANCE. The files themselves
# are the reference, generated once; nothing reads them through a platform's maths (the replay takes every number from
# the files).
PORTABLE_TOLERANCE = 1e-12
_NUMBER = None


def _numbers_in(text: str) -> Tuple[List[str], List[float]]:
    """``text`` split into the words between numbers, and the numbers."""
    global _NUMBER
    import re
    if _NUMBER is None:
        _NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
    return _NUMBER.split(text), [float(n) for n in _NUMBER.findall(text)]


class Comparison:
    """A held file against a fresh generation: the first difference beyond :data:`PORTABLE_TOLERANCE` (or a key, a
    type, a length or a word that differs), and how many numbers differed only in their last digits."""

    def __init__(self) -> None:
        self.problem = ""
        self.last_digits = 0

    def number(self, a: float, b: float) -> bool:
        if a == b:
            return True
        if abs(a - b) <= PORTABLE_TOLERANCE * max(1.0, abs(a), abs(b)):
            self.last_digits += 1
            return True
        return False

    def same(self, held: Any, fresh: Any, where: str = "$") -> bool:
        if isinstance(held, bool) or isinstance(fresh, bool) or held is None or fresh is None:
            ok = held is fresh or (type(held) is type(fresh) and held == fresh)
        elif isinstance(held, (int, float)) and isinstance(fresh, (int, float)):
            ok = type(held) is type(fresh) and self.number(float(held), float(fresh))
        elif isinstance(held, str) and isinstance(fresh, str):
            (words_a, numbers_a), (words_b, numbers_b) = _numbers_in(held), _numbers_in(fresh)
            ok = held == fresh or (words_a == words_b and len(numbers_a) == len(numbers_b) and
                                   all(self.number(a, b) for a, b in zip(numbers_a, numbers_b)))
        elif isinstance(held, list) and isinstance(fresh, list):
            if len(held) != len(fresh):
                self.problem = f"{where}: {len(held)} items on disk, {len(fresh)} now"
                return False
            return all(self.same(a, b, f"{where}[{i}]") for i, (a, b) in enumerate(zip(held, fresh)))
        elif isinstance(held, dict) and isinstance(fresh, dict):
            if list(held) != list(fresh):
                self.problem = f"{where}: keys {list(held)} on disk, {list(fresh)} now"
                return False
            # A job's hash is of its own numbers: held to the held job by the caller, never to a fresh one.
            return all(key == "jobSha256" or self.same(held[key], fresh[key], f"{where}.{key}") for key in held)
        else:
            ok = False
        if not ok:
            self.problem = f"{where}: {held!r} on disk, {fresh!r} now"
        return ok


def drift(out: str = OUT) -> Tuple[List[str], int]:
    """Every way the files under ``out`` differ from a fresh generation (parsed JSON, numbers to
    :data:`PORTABLE_TOLERANCE`), with each trace's and the index's ``jobSha256`` held to the job file on disk; and how
    many numbers differed in their last digits only."""
    problems: List[str] = []
    last_digits = 0
    held_files: Dict[str, Any] = {}
    fresh = generate()
    for name, data in fresh.items():
        path = os.path.join(out, name)
        if not os.path.exists(path):
            problems.append(f"{name} is missing")
            continue
        with open(path, encoding="utf-8") as handle:
            held = held_files[name] = json.load(handle)
        comparison = Comparison()
        if not comparison.same(held, data):
            problems.append(f"{name} differs: {comparison.problem}")
        last_digits += comparison.last_digits
    extra = sorted(set(os.listdir(out)) - set(fresh)) if os.path.isdir(out) else []
    problems.extend(f"{name} is not one this generator writes" for name in extra)
    index = held_files.get("index.json", {})
    for entry in index.get("fixtures", []):
        job, trace = held_files.get(entry["job"]), held_files.get(entry["trace"])
        if job is None or trace is None:
            continue
        if not entry["jobSha256"] == trace["jobSha256"] == sha256(job):
            problems.append(f"{entry['trace']}: jobSha256 is not the SHA-256 of {entry['job']} as held")
    return problems, last_digits


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="compare the files with a fresh generation; write nothing")
    parser.add_argument("--out", default=OUT, help="the folder (default tests/fixtures/jobs/m1)")
    args = parser.parse_args(argv)
    if args.check:
        problems, last_digits = drift(args.out)
        for line in problems:
            print(line)
        print(f"{'DRIFT' if problems else 'ok'}: {len(problems)} problem(s) against a fresh generation; "
              f"{last_digits} number(s) differed in their last digits only, within {PORTABLE_TOLERANCE:g} relative "
              f"(Python {sys.version.split()[0]} on {sys.platform})")
        return 1 if problems else 0
    written = write(args.out)
    print(f"wrote {len(written)} files to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
