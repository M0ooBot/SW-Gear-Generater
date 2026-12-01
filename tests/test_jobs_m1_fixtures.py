"""M1's job fixtures (tests/fixtures/jobs/m1/, written by probe/csharp/m1_fixtures.py): PLAN-MCP §2.7 guards 2 and 3.

What is held here, with no COM:

* the files are what the generator makes now (numbers to 1e-12 relative, so a Windows Python regenerates them too);
* every representative M1 names is there, each job holds part ops only and reads back as its own plan;
* the answers alone are enough: a fake written here from nothing but each scenario's ``answers`` (not FakeSolidWorks),
  driven by ``swbuild.build`` on the job as read back, makes the recorded trace and result call for call, so a C# fake
  that answers the same table must too;
* the relation notes are the shared-point rule worked out here independently from the job's ops, and on M0's gear
  they send exactly the relations M0's reference sent on SolidWorks 2026 and 2024;
* the traces have the shape swbuild's rules give (one rebuild, the batch closed before it, the read-back only after a
  clean run), and the failure scenarios stop where they say;
* rule H's vectors are what ``swcom.sense_reading`` says, and cover every case ``tests/test_swcom_sense.py`` runs.
"""

import importlib.util
import json
import math
import os
import re
import sys

import pytest

from gear_generator import findings, swbuild, swcom
from gear_generator.gears import base, kind_for
from gear_generator.gears.bevel import FORM_CONE, FORM_CROWN
from gear_generator.gears.equations import DEGREES, RADIANS
from gear_generator.jobs import serialise
from gear_generator.jobs.model import MAX_JOB_BYTES, expectations
from gear_generator.spec import GearSpec
from gear_generator.swcom import DocInfo, SolidWorksError

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(REPO, "tests", "fixtures", "jobs", "m1")
GENERATOR = os.path.join(REPO, "probe", "csharp", "m1_fixtures.py")


def _load_generator():
    if "m1_fixtures" in sys.modules:
        return sys.modules["m1_fixtures"]
    spec = importlib.util.spec_from_file_location("m1_fixtures", GENERATOR)
    module = importlib.util.module_from_spec(spec)
    sys.modules["m1_fixtures"] = module
    spec.loader.exec_module(module)
    return module


gen = _load_generator()


def _read(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        return json.load(handle)


INDEX = _read("index.json")
NAMES = [entry["name"] for entry in INDEX["fixtures"]]
GEAR_NAMES = [name for name, _, _ in gen.GEARS]
SCENARIOS = [(name, s["name"]) for name in NAMES for s in _read(f"{name}.trace.json")["scenarios"]]


def _job(name):
    return _read(f"{name}.job.json")


def _trace(name):
    return _read(f"{name}.trace.json")


def _scenario(name, scenario):
    return next(s for s in _trace(name)["scenarios"] if s["name"] == scenario)


def _plan(name):
    return serialise.plan_from_data(_job(name)["plan"])


def _spec(name):
    return GearSpec.from_dict(_trace(name)["spec"]["gear"])


# -- the files ----------------------------------------------------------------------------------------------------------


def test_the_files_are_what_the_generator_makes_now():
    problems, _ = gen.drift(FIXTURES)
    assert problems == [], "run: python probe/csharp/m1_fixtures.py\n" + "\n".join(problems)


def test_the_generation_is_deterministic():
    assert gen.generate() == gen.generate()


def test_the_portable_comparison_takes_last_digits_and_nothing_more():
    c = gen.Comparison()
    assert c.same({"a": [17.182694782833103, "has 35.23847327947156 where"]},
                  {"a": [17.182694782833106, "has 35.23847327947157 where"]}) and c.last_digits == 2
    for held, fresh in ((1.0, 1.0 + 1e-9), (1, 1.0), (True, 1), ("Part1", "Part2"), ("twist 13.5°", "twist 13.5 °"),
                        ([1.0], [1.0, 2.0]), ({"a": 1}, {"b": 1}), (None, 0)):
        assert not gen.Comparison().same(held, fresh), (held, fresh)


def test_no_file_holds_a_path_of_this_machine_or_a_time():
    for name in os.listdir(FIXTURES):
        with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
            text = handle.read()
        for pattern in (r"[A-Za-z]:\\\\", r"/home/", r"/mnt/", r"\\\\wsl", r"20\d\d-\d\d-\d\dT", r"Users"):
            assert not re.search(pattern, text), (name, pattern)


def test_the_index_lists_every_fixture_its_ops_and_its_scenarios():
    assert set(os.listdir(FIXTURES)) == {"index.json", "sense_vectors.json"} | {
        f"{n}.{part}.json" for n in NAMES for part in ("job", "trace")}
    assert INDEX["formatVersion"] == gen.FORMAT_VERSION and INDEX["generator"] == gen.GENERATOR
    assert INDEX["partOps"] == [cls.__name__ for cls in gen.PART_OPS]
    for entry in INDEX["fixtures"]:
        job, trace = _job(entry["name"]), _trace(entry["name"])
        ops = {}
        for op in job["plan"]["ops"]:
            ops[op["op"]] = ops.get(op["op"], 0) + 1
        assert entry["ops"] == ops and entry["kind"] == job["plan"]["kind"]
        assert entry["scenarios"] == [s["name"] for s in trace["scenarios"]]
        assert entry["jobSha256"] == trace["jobSha256"] == gen.sha256(job)


# -- the representatives ------------------------------------------------------------------------------------------------


def test_every_representative_m1_names_is_a_fixture():
    """PLAN-MCP §5 M1: spur (involute and arcs), a shifted spur, helical, herringbone with a groove, an internal ring, a
    bevel gear and a crown, a printed gear with a D-flat; and a layout part for the ops no gear makes."""
    assert NAMES == GEAR_NAMES + ["layout_line_axis"]
    plans = {name: _plan(name) for name in NAMES}
    specs = {name: _spec(name) for name in GEAR_NAMES}

    def has(name, op):
        return any(isinstance(o, op) for o in plans[name].ops)

    assert (plans["spur_involute"].kind, plans["spur_involute"].recipe) == ("spur", "A")
    assert has("spur_involute", base.EquationCurve)
    assert (plans["spur_arcs"].kind, plans["spur_arcs"].recipe) == ("spur", "B")
    assert not has("spur_arcs", base.EquationCurve)
    assert plans["spur_shifted"].kind == "spur" and specs["spur_shifted"].profile_shift_value() > 0
    assert plans["helical"].kind == "helical" and has("helical", base.SweepCut)
    assert plans["herringbone_grooved"].kind == "herringbone" and has("herringbone_grooved", base.MirrorBody)
    assert float(specs["herringbone_grooved"].groove) > 0
    assert sum(isinstance(o, base.Extrude) for o in plans["herringbone_grooved"].ops) == 2     # the blank and its groove
    assert plans["ring_internal"].kind.startswith("internal") and specs["ring_internal"].teeth_side_value() == "internal"
    for name, form in (("bevel", FORM_CONE), ("crown", FORM_CROWN)):
        spec = specs[name]
        assert plans[name].kind == "bevel" and kind_for(spec).derive(spec).form == form
        assert has(name, base.Revolve) and has(name, base.LoftCut) and has(name, base.RefPlaneNormal)
    printed = specs["printed_dflat"]
    assert printed.is_printed() and printed.drive_value() == "flat"
    assert any(op.name == "Flat" or "Flat" in op.name for op in plans["printed_dflat"].globals())
    assert has("layout_line_axis", base.LineAxis) and has("layout_line_axis", base.RefPlane)
    assert any(isinstance(o, base.RefPlane) and o.flip for o in plans["layout_line_axis"].ops)
    assert any(isinstance(o, base.Axis) and all(isinstance(p, str) for p in o.planes)
               for o in plans["layout_line_axis"].ops)


def test_every_part_op_is_held_by_a_fixture_but_point_which_no_plan_makes():
    covered = {name for entry in INDEX["fixtures"] for name in entry["ops"]}
    assert covered == {cls.__name__ for cls in gen.PART_OPS} - {"Point"}
    assert set(INDEX["uncovered"]) == {"Point"}
    source = os.path.join(REPO, "src", "gear_generator")
    for folder, _, files in os.walk(source):
        for file in files:
            if file.endswith(".py") and file != "base.py":
                with open(os.path.join(folder, file), encoding="utf-8") as handle:
                    assert not re.search(r"\bPoint\(", handle.read()), file      # no plan makes one


# -- the jobs -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_a_job_holds_part_ops_only_and_reads_back_as_its_plan(name):
    job = _job(name)
    assert list(job) == list(serialise.JOB_KEYS) + ["library"]
    assert job["schema"] == 1 and job["job"] == "part.build" and job["requestKey"] == f"gj-fixture-m1-{name}"
    assert job["library"] == gen.LIBRARY
    assert (job["senses"], job["frames"], job["locators"]) == ({}, {}, [])
    part_ops = {cls.__name__ for cls in gen.PART_OPS}
    assert {op["op"] for op in job["plan"]["ops"]} <= part_ops
    assert job["plan"]["ops"][0] == {"op": "NewPart", "template": ""}
    assert sum(op["op"] == "Rebuild" for op in job["plan"]["ops"]) == 1
    plan = serialise.plan_from_data(job["plan"])
    assert gen.part_plan_refusals(plan) == [] and plan.check() == []
    assert serialise.plan_to_data(plan) == job["plan"]                 # the op form both ways, every field
    expect = expectations(plan)            # this platform's maths: the last digits may differ from the files'
    comparison = gen.Comparison()
    assert comparison.same(job["expect"], {"globals": {"degrees": expect.degrees, "radians": expect.radians},
                                           "valueTolerance": swbuild.VALUE_TOLERANCE}), comparison.problem
    assert list(job["expect"]["globals"]["degrees"]) == [op.name for op in plan.globals()]
    with open(os.path.join(FIXTURES, f"{name}.job.json"), "rb") as handle:
        assert len(handle.read()) <= MAX_JOB_BYTES


@pytest.mark.parametrize("op, said", [(base.SaveAs(""), "SaveAs"), (base.Fix("gear1"), "Fix"),
                                      (base.Mate("m", "coincident", "a:Front", "b:Front"), "Mate")])
def test_a_plan_with_an_assembly_op_or_a_save_is_no_part_job(op, said):
    plan = _plan("spur_involute")
    bad = base.BuildPlan(kind=plan.kind, recipe=plan.recipe, ops=plan.ops[:-1] + (op, plan.ops[-1]))
    assert any(said in p for p in gen.part_plan_refusals(bad))
    with pytest.raises(Exception):
        gen.job_data("bad", bad)


def test_the_jobs_are_what_jobs_parts_sends_for_the_same_gears():
    """Held to the M1 job writer as it is (jobs.parts, another package's): the fixtures go stale if it changes."""
    parts = pytest.importorskip("gear_generator.jobs.parts")
    if not hasattr(parts, "part_build_job"):
        pytest.skip("jobs.parts has no part_build_job yet")
    for name in GEAR_NAMES:
        sent = json.loads(parts.part_build_job(_spec(name), f"gj-fixture-m1-{name}"))
        comparison = gen.Comparison()
        assert comparison.same(sent, _job(name)), (name, comparison.problem)


# -- the answers replay the traces --------------------------------------------------------------------------------------


class AnswerFake:
    """A SolidWorks for one scenario written from its ``answers`` alone (the format in index.json's traceFormat): what
    a C# fake answers, here in Python. Nothing from FakeSolidWorks or the generator's fake."""

    def __init__(self, answers):
        self.a = answers
        self.revision = tuple(answers["revision"])
        self.equations = 0
        self.sketch = ""
        notes = answers["relationNotes"]
        self.notes = {(n["sketch"], n["kind"], tuple(n["refs"])): n["note"] for n in notes}
        assert len(self.notes) == len(notes)

    def _refuse(self, call, **args):
        for rule in self.a["refuse"]:
            if rule["call"] == call and all(args.get(k) == v for k, v in rule["when"].items()):
                assert rule["raise"]["type"] == "SolidWorksError"
                raise SolidWorksError(rule["raise"]["message"])

    def _kept(self, name):
        return self.a["renamed"].get(name, name)

    def _dim(self, name):
        return self.a["renamedDimensions"].get(name, name)

    def _index(self):
        self.equations += 1
        return self.equations - 1

    def begin_build(self):
        pass

    def end_build(self):
        pass

    def set_rebuild_suppressed(self, suppressed):
        pass

    def new_part(self, template=""):
        self._refuse("new_part", template=template)
        d = self.a["document"]
        return DocInfo(title=d["title"], path=d["path"], doc_type=d["docType"])

    def detect_trig_units(self):
        return self.a["trig"]

    def add_global_variable(self, name, expression):
        self._refuse("add_global_variable", name=name)
        return self._index()

    def link_dimension(self, dimension, expression):
        self._refuse("link_dimension", dimension=dimension)
        return self._index()

    def insert_axis(self, handle, name, planes):
        self._refuse("insert_axis", name=name)
        return self._kept(name)

    def line_axis(self, handle, name, point, direction, length):
        self._refuse("line_axis", name=name)
        return self._kept(name)

    def open_sketch(self, handle, plane):
        self._refuse("open_sketch", handle=handle)
        self.sketch = handle

    def close_sketch(self, handle, name):
        self._refuse("close_sketch", name=name)
        return self._kept(name)

    def sketch_circle(self, handle, centre, radius, construction=False):
        self._refuse("sketch_circle", handle=handle)

    def sketch_arc(self, handle, centre, start, end, direction=1, construction=False):
        self._refuse("sketch_arc", handle=handle)

    def sketch_line(self, handle, start, end, construction=False):
        self._refuse("sketch_line", handle=handle)

    def sketch_point(self, handle, at):
        self._refuse("sketch_point", handle=handle)

    def sketch_equation_curve(self, handle, x, y, t1, t2, start, end):
        self._refuse("sketch_equation_curve", handle=handle)

    def add_relation(self, kind, refs):
        self._refuse("add_relation", kind=kind)
        return self.notes.get((self.sketch, kind, tuple(refs)), "")

    def dimension(self, name, refs, at):
        self._refuse("dimension", name=name)
        return self._kept(name)

    def extrude(self, handle, sketch, name, depth, depth_dim):
        self._refuse("extrude", name=name)
        return self._kept(name), self._dim(depth_dim)

    def cut_extrude(self, handle, sketch, name):
        self._refuse("cut_extrude", name=name)
        return self._kept(name)

    def circular_pattern(self, handle, name, axis, feature, count, count_dim):
        self._refuse("circular_pattern", name=name)
        return self._kept(name), self._dim(count_dim)

    def ref_plane(self, handle, name, plane, offset, flip, offset_dim):
        self._refuse("ref_plane", name=name)
        return self._kept(name), self._dim(offset_dim)

    def sweep_cut(self, handle, profile, path, name, twist, reverse, twist_dim):
        self._refuse("sweep_cut", name=name)
        return self._kept(name), self._dim(twist_dim)

    def mirror_body(self, handle, name, plane):
        self._refuse("mirror_body", name=name)
        return self._kept(name)

    def ref_plane_normal(self, handle, name, line, point):
        self._refuse("ref_plane_normal", name=name)
        return self._kept(name)

    def revolve(self, handle, sketch, name, axis):
        self._refuse("revolve", name=name)
        return self._kept(name)

    def loft_cut(self, handle, name, profiles):
        self._refuse("loft_cut", name=name)
        return self._kept(name)

    def set_custom_property(self, name, value):
        self._refuse("set_custom_property", name=name)

    def rebuild(self, kind=None):
        return self.a["rebuild"]

    def equation_values(self):
        assert self.a["equationValues"] is not None, "the scenario says its build never reads the values back"
        return dict(self.a["equationValues"])

    def sketch_status(self, name):
        return self.a["sketchStatus"].get(name, self.a["sketchStatus"]["default"])


@pytest.mark.parametrize("name, scenario", SCENARIOS)
def test_the_answers_alone_replay_the_trace_and_the_result(name, scenario):
    held = _scenario(name, scenario)
    recorder = gen.Recorder(AnswerFake(held["answers"]))
    result = swbuild.build(recorder, _plan(name))
    assert recorder.trace == held["trace"]
    # The result's sentences may hold a number swbuild worked out on this platform (_verify's "the maths says").
    comparison = gen.Comparison()
    assert comparison.same(gen.result_data(result), held["result"]), comparison.problem


# -- what the answers are -----------------------------------------------------------------------------------------------


def _one_points(plan):
    """The shared-point rule, worked out here from the ops: (sketch, refs) of every coincident whose two refs were
    drawn as one point."""
    out, sketch, points, pool = [], "", {}, []

    def at(xy):
        for known in pool:
            if math.isclose(known[0], xy[0], rel_tol=0, abs_tol=1e-9) and \
                    math.isclose(known[1], xy[1], rel_tol=0, abs_tol=1e-9):
                return known
        pool.append(tuple(xy))
        return pool[-1]

    for op in plan.ops:
        if isinstance(op, base.OpenSketch):
            sketch, points, pool = op.id, {}, []
        elif isinstance(op, base.Circle):
            points[f"{op.id}.centre"] = at(op.centre)
        elif isinstance(op, base.Arc):
            points.update({f"{op.id}.centre": at(op.centre), f"{op.id}.start": at(op.start),
                           f"{op.id}.end": at(op.end)})
        elif isinstance(op, (base.Line, base.EquationCurve)):
            points.update({f"{op.id}.start": at(op.start), f"{op.id}.end": at(op.end)})
        elif isinstance(op, base.Point):
            points[op.id] = at(op.at)
        elif isinstance(op, base.Relation) and op.kind == "coincident" and len(op.refs) == 2:
            a, b = points.get(op.refs[0]), points.get(op.refs[1])
            if a is not None and a is b:
                out.append((sketch, tuple(op.refs)))
    return out


@pytest.mark.parametrize("name", NAMES)
def test_the_relation_notes_are_the_shared_point_rule(name):
    expected = _one_points(_plan(name))
    for scenario in _trace(name)["scenarios"]:
        answers = scenario["answers"]
        assert answers["sharedPoints"] == "location" and answers["equationIndex"] == "count"
        notes = [(n["sketch"], tuple(n["refs"])) for n in answers["relationNotes"]]
        sent = [e for e in scenario["trace"] if e["call"] == "add_relation"]
        # A build that stopped early answered the notes up to where it stopped.
        assert notes == expected[:len(notes)]
        if scenario["result"]["ok"]:
            assert notes == expected
        assert all(n["note"] == "already one point" and n["kind"] == "coincident" for n in answers["relationNotes"])
        assert sum(e["result"] == "already one point" for e in sent) == len(notes)


def test_m0s_gear_sends_the_relations_m0s_reference_sent_on_both_versions():
    """M0's Python reference on SolidWorks 2026 and 2024 made 12 SketchAddConstraints for the spur's 20 relations: the
    8 others were already one point. The fixture's notes say the same 8."""
    plan = _plan("spur_involute")
    relations = sum(isinstance(op, base.Relation) for op in plan.ops)
    notes = len(_scenario("spur_involute", "degrees")["answers"]["relationNotes"])
    for year in ("sw2026", "sw2024"):
        with open(os.path.join(REPO, "probe", "results", "csharp", year, "python-reference.json"),
                  encoding="utf-8") as handle:
            build = json.load(handle)["callLog"]["phases"]["build"]
        assert sum(e["member"] == "SketchAddConstraints" for e in build) == relations - notes == 12, year


@pytest.mark.parametrize("name", NAMES)
def test_the_answers_say_what_the_trace_got(name):
    for scenario in _trace(name)["scenarios"]:
        answers, trace = scenario["answers"], scenario["trace"]
        assert answers["document"] == {"title": "Part1", "path": "", "docType": 1}
        assert answers["revision"] == [34, 0, 0] and answers["trig"] in (DEGREES, RADIANS)
        assert trace[2] == {"seq": 3, "call": "detect_trig_units", "args": {}, "result": answers["trig"]}
        indexes = [e["result"] for e in trace if e["call"] in ("add_global_variable", "link_dimension")
                   and "result" in e]
        assert indexes == list(range(len(indexes)))
        values = [e for e in trace if e["call"] == "equation_values"]
        assert (values[0]["result"] if values else None) == answers["equationValues"]
        statuses = {e["args"]["name"]: e["result"] for e in trace if e["call"] == "sketch_status"}
        assert all(v == answers["sketchStatus"].get(k, 3) for k, v in statuses.items())


# -- the traces' shape --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name, scenario", SCENARIOS)
def test_a_trace_is_swbuilds_order(name, scenario):
    held = _scenario(name, scenario)
    trace, result = held["trace"], held["result"]
    assert [e["seq"] for e in trace] == list(range(1, len(trace) + 1))
    for e in trace:
        assert e["call"] in gen.PROTOCOL
        assert list(e) in (["seq", "call", "args", "result"], ["seq", "call", "args", "raised"])
        params = list(gen.PROTOCOL[e["call"]].parameters)[1:]
        assert list(e["args"]) == params, e
    calls = [e["call"] for e in trace]
    assert calls[:4] == ["begin_build", "new_part", "detect_trig_units", "set_rebuild_suppressed"]
    assert trace[3]["args"] == {"suppressed": True} and calls[-1] == "end_build"
    assert calls.count("rebuild") == 1 and calls.count("set_rebuild_suppressed") == 2
    off = calls.index("set_rebuild_suppressed", 4)
    assert trace[off]["args"] == {"suppressed": False} and calls[off + 1] == "rebuild"
    raised = [e for e in trace if "raised" in e]
    assert len(raised) == (1 if held["answers"]["refuse"] else 0)
    if result["ok"]:
        assert not result["stoppedAt"] and calls[off + 2] == "equation_values"
        sketches = [op.name for op in _plan(name).ops if isinstance(op, base.CloseSketch)]
        assert [e["args"]["name"] for e in trace if e["call"] == "sketch_status"] == sketches
    else:
        assert "equation_values" not in calls or scenario == "value-off"
    # Each step that ran is one done line; every global and link is in the trace in the plan's order.
    plan = _plan(name)
    trig = held["answers"]["trig"]
    added = [(e["args"]["name"], e["args"]["expression"]) for e in trace if e["call"] == "add_global_variable"]
    assert added == [(op.name, op.expression_for(trig)) for op in plan.globals()][:len(added)]


@pytest.mark.parametrize("name", NAMES)
def test_radians_changes_only_the_radian_globals_and_links_and_the_values_read(name):
    degrees, radians = _scenario(name, "degrees"), _scenario(name, "radians")
    plan = _plan(name)
    radian_names = {op.name for op in plan.globals() if op.expression_for(RADIANS) != op.expression}
    radian_links = {op.dimension for op in plan.links() if op.expression_for(RADIANS) != op.expression}
    changed = [(d, r) for d, r in zip(degrees["trace"], radians["trace"]) if d != r]
    assert len(degrees["trace"]) == len(radians["trace"])
    kinds = {d["call"] for d, _ in changed}
    assert kinds <= {"detect_trig_units", "add_global_variable", "link_dimension", "equation_values"}
    assert {d["args"]["name"] for d, _ in changed if d["call"] == "add_global_variable"} == radian_names
    assert {d["args"]["dimension"] for d, _ in changed if d["call"] == "link_dimension"} == radian_links
    for d, r in changed:
        if d["call"] == "link_dimension":
            op = next(op for op in plan.links() if op.dimension == d["args"]["dimension"])
            assert (d["args"]["expression"], r["args"]["expression"]) == (op.expression, op.radian_expression)
    assert radians["result"]["trig"] == RADIANS and radians["result"]["ok"]
    for trig, scenario in ((DEGREES, degrees), (RADIANS, radians)):
        values = scenario["answers"]["equationValues"]
        for key, want in _job(name)["expect"]["globals"][trig].items():
            assert abs(values[key] - want) <= swbuild.VALUE_TOLERANCE * max(1.0, abs(want))


FAILURES = {
    ("spur_involute", "renamed-feature"): ("cut     'Tooth Space'", "SolidWorks named the cut 'Tooth Space1'"),
    ("spur_involute", "renamed-dimension"): ("dim     Fillet", "SolidWorks named the dimension 'D1' instead of"),
    ("spur_involute", "refused-step"): ("cut     'Bore'", "FeatureCut4 would not cut bore through the part as Bore."),
    ("spur_involute", "value-off"): (None, '"Base Diameter"'),
    ("helical", "renamed-twist-dimension"): ("sweep   'Tooth Space'", "The twist of Tooth Space kept the name 'D3'"),
    ("herringbone_grooved", "renamed-mirror"): ("mirror  'Mirror'", "SolidWorks named the mirror 'Mirror1'"),
    ("bevel", "refused-loft"): ("loft    'Tooth Space'", "InsertCutBlend would not loft a cut through"),
    ("layout_line_axis", "renamed-line-axis"): ("axis    'S3 Axis'", "SolidWorks named the axis 'Axis1'"),
}


@pytest.mark.parametrize("name, scenario", sorted(FAILURES))
def test_a_failure_scenario_stops_where_it_says_and_still_rebuilds_once(name, scenario):
    stop, words = FAILURES[(name, scenario)]
    result = _scenario(name, scenario)["result"]
    assert not result["ok"] and result["rebuilt"] and len(result["failures"]) == 1
    what, why = result["failures"][0]
    if stop is None:                     # a value off is found by the read-back, after a whole run
        assert what == words and not result["stoppedAt"]
    else:
        assert what.startswith(stop) and result["stoppedAt"] == what and words in why
    clean = _scenario(name, "degrees")["result"]
    assert len(result["done"]) < len(clean["done"]) or stop is None


def test_the_checks_and_the_rebuild_are_not_failures():
    under = _scenario("spur_involute", "under-defined-sketch")["result"]
    assert under["ok"] and under["checks"] == ["Tooth Space Sketch is under-defined, not fully defined"]
    unbuilt = _scenario("spur_involute", "rebuild-false")["result"]
    assert unbuilt["ok"] and not unbuilt["rebuilt"]
    assert "24 globals read back and match the maths" in unbuilt["done"]


def test_every_fixture_has_both_trig_scenarios_clean():
    for name in NAMES:
        names = [s["name"] for s in _trace(name)["scenarios"]]
        assert names[:2] == ["degrees", "radians"]
        for scenario in names[:2]:
            result = _scenario(name, scenario)["result"]
            assert result["ok"] and result["rebuilt"] and not result["checks"] and not result["stoppedAt"]


# -- rule H -------------------------------------------------------------------------------------------------------------


VECTORS = _read("sense_vectors.json")


def _number(v):
    return {"NaN": math.nan, "Infinity": math.inf, "-Infinity": -math.inf}.get(v, v) if isinstance(v, str) else v


def test_the_rule_h_vectors_are_what_sense_reading_says():
    assert VECTORS["count"] == len(VECTORS["vectors"]) and VECTORS["entityAlong"] == swcom.ENTITY_ALONG
    assert [v["id"] for v in VECTORS["vectors"]] == [f"h{i:04d}" for i in range(1, VECTORS["count"] + 1)]
    for vector in VECTORS["vectors"]:
        given = vector["input"]
        directions = [[_number(x) for x in d] for d in given["directions"]]
        axes = [[_number(x) for x in a] for a in given["axes"]]
        try:
            right, taus = swcom.sense_reading(given["reverse"], directions, axes, given["sameSense"],
                                              mate=given["mate"])
            got = {"right": right, "taus": list(taus)}
        except SolidWorksError as exc:
            got = {"raises": {"type": type(exc).__name__, "message": str(exc)}}
        assert got == vector["expect"], vector["id"]


def test_the_rule_h_vectors_cover_every_case_the_python_tests_run():
    vectors = VECTORS["vectors"]
    groups = {v["group"] for v in vectors}
    assert {"recorded parallel case", "recorded parallel case inside a ring", "parallel, any family",
            "bevel at 90°", "refused: not one along each gear", "refused: cannot be judged"} <= groups
    assert {f"turned {a}°" for a in (30, 60, 90, 120, 150)} <= groups
    raises = [v["expect"]["raises"]["type"] for v in vectors if "raises" in v["expect"]]
    assert raises.count("SenseUnreadable") == 3 and raises.count("SolidWorksError") == 5
    assert sum("right" in v["expect"] and v["expect"]["right"] for v in vectors) > 0
    assert sum("right" in v["expect"] and not v["expect"]["right"] for v in vectors) > 0
    # Every facing of every recorded case (findings.GEAR_MATE_FLIP_NEEDED_*), inside a ring and out, is in a vector.
    for table in ("GEAR_MATE_FLIP_NEEDED_ON_2026", "GEAR_MATE_FLIP_NEEDED_ON_2024", "GEAR_MATE_FLIP_NEEDED_MORE_ON_2026",
                  "GEAR_MATE_FLIP_NEEDED_MORE_ON_2024"):
        for case in getattr(findings, table):
            internal = "ring" in case or "annulus" in case
            group = "recorded parallel case" + (" inside a ring" if internal else "")
            match = re.search(r"([+-])([+-])$", case)
            facings = [tuple(1.0 if c == "+" else -1.0 for c in match.groups())] if match else \
                [(1.0, 1.0), (1.0, -1.0), (-1.0, 1.0), (-1.0, -1.0)]
            for sa, sb in facings:
                held = [v for v in vectors if v["group"] == group and
                        v["input"]["axes"] == [[0.0, 0.0, sa], [0.0, 0.0, sb]]]
                assert len(held) == 16, (table, case, sa, sb)       # every Reverse, entity sense and order
    assert any(v["input"]["axes"][1][2] == "NaN" for v in vectors)
    assert any(v["input"]["reverse"] is None for v in vectors) and any(v["input"]["reverse"] == "yes" for v in vectors)
