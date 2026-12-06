"""Write the M2 fixtures the C# assembly library is tested against (PLAN-MCP §2.7 guards 2 and 3, phase M2).

Everything here is produced by the repository's own Python, never typed by hand:

* ``session_a_place_p.job.json`` / ``session_a_place_w.job.json`` / ``session_a_mesh.job.json``: PLAN-MCP §1.4's pair
  (P 20 teeth on S1 at the origin, W 60 on S2 at x = 60 mm, module 1.5, both Z+) planned by
  ``jobs.assembly_plan.place_plan`` and ``mesh_plan``, each op written by ``jobs.serialise.op_to_data``, with the
  senses, frames and turn test ``mesh_plan`` gives.
* ``session_a_place_p_face.job.json`` / ``session_a_place_w_face.job.json``: the placements with an explicit
  zero front-face position, as sent by the native Session A driver.
* ``ring_mesh.job.json``: a 20-tooth pinion in a 60-tooth ring, meshed the same way.
* ``bevel_reducer_mesh*.job.json`` and ``bevel_reducer.box.json``: the bevel reducer's meshes (a 90° bevel pair among
  them), in order, and where each gear was placed.
* ``turn_between.vectors.json``: ``swbuild.turn_between`` on frames ``layout.frame`` makes and on tilted ones.
* ``findings.json``: the Python findings and tolerances ``AssemblyFindings.cs`` mirrors, for a test that holds the two.

The assembly job's fields come from the plans themselves (``PlacePlan.job_fields`` / ``MeshPlan.job_fields``: schema,
job, plan, senses as ``GearMateSense``, frames, turnTest); this script adds only the request key, ``library`` (PLAN-MCP
§2.3, as the part jobs carry it), ``components`` and ``locators``. ``components`` binds exactly the handles the job
uses and does not insert (:func:`needed_bindings`, the rule ``AssemblyJobReader.NeededBindings`` holds every job to):
for a mesh, its two gears, the rest of their train the turn test reads, and the layout part the drive is made against.
Component names (``P-1`` …) stand for what an earlier change's result named.

Run from the repository root:  PYTHONPATH=src:tests .venv/bin/python csharp/GearGenerator.Assembly.Tests/fixtures/make_m2_fixtures.py
"""

from __future__ import annotations

import json
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "tests")]

from gear_generator import findings, swbuild  # noqa: E402
from gear_generator.jobs import assembly_plan as ap  # noqa: E402
from gear_generator.jobs.serialise import op_to_data  # noqa: E402
from gear_generator.workbook import layout  # noqa: E402

import test_jobs_assembly_plan as fixtures  # noqa: E402  (session_a, ring_session, LAYOUT, part)
from test_workbook_gearbox import SETTLED  # noqa: E402

for name, value in {**SETTLED, **fixtures.TURNED}.items():
    setattr(findings, name, value)

OUT = os.path.join(HERE, "m2")


LIBRARY = {"name": "gear-generator", "minVersion": "0.4.0"}   # PLAN-MCP §2.3; Findings.LibraryName / LibraryVersion


def component_names(box, layout_name: str) -> dict:
    """handle -> {name, path}: what the earlier changes' results named each component the box holds."""
    out = {layout.LAYOUT_HANDLE: {"name": layout_name, "path": box.layout_path}}
    for p in box.placements:
        out[p.handle] = {"name": f"{p.gear}-1", "path": p.part_path}
    return out


def _ref_handle(ref: str, bare: bool) -> str:
    """The component a mate side names (``swcom._component_ref``'s forms): a lock's bare handle, else the text before
    ``:``; the assembly's own planes (``asm:planeN``) name none."""
    handle = ref if bare else ref.split(":", 1)[0]
    return "" if handle == "asm" else handle


def needed_bindings(fields: dict) -> list:
    """The handles a build or edit job must bind in ``components``, in order of first use: every component a step
    uses, every handle in ``frames``, the turn test's gears and its ``against`` plane's component, less those the job
    inserts. Mirrors ``AssemblyJobReader.NeededBindings``; the C# refuses one handle more or less."""
    ops = fields["plan"]["ops"]
    inserted = {op["id"] for op in ops if op["op"] == "AddComponent"}
    used = []

    def use(handle: str) -> None:
        if handle and handle not in inserted and handle not in used:
            used.append(handle)

    for op in ops:
        if op["op"] in ("Place", "Fix", "Unfix"):
            use(op["component"])
        elif op["op"] == "Mate":
            for side in (op["a"], op["b"]):
                use(_ref_handle(side, op["kind"] == "lock"))
    for handle in fields["frames"]:
        use(handle)
    test = fields.get("turnTest")
    if test:
        for handle in test["handles"]:
            use(handle)
        use(_ref_handle(test["against"], False))
    return used


def job(fields: dict, key: str, components=None) -> dict:
    """A whole job from a plan's ``job_fields()`` (schema, job, plan, senses, frames, turnTest), with the request key,
    the library, exactly the components it needs of those earlier changes named, and no locators, in the wire
    order."""
    known = components or {}
    needed = needed_bindings(fields)
    missing = [h for h in needed if h not in known]
    assert not missing, f"{key}: no earlier change named {missing}"
    data = {"schema": fields["schema"], "job": fields["job"], "requestKey": key, "library": dict(LIBRARY),
            "plan": fields["plan"], "components": {h: known[h] for h in needed}, "senses": fields["senses"],
            "frames": fields["frames"], "locators": []}
    if "turnTest" in fields:
        data["turnTest"] = fields["turnTest"]
    return data


def read_back(box) -> dict:
    """What an assembly.read would return for the box as planned: every placed gear's frame, by handle."""
    return {p.handle: p.frame for p in box.placements}


def mesh_job(box, plan, key: str) -> dict:
    """The mesh change: its gear mate and rebuild, each gear mate's sense record keyed by the mate's name, the frames
    the checks were made on, and the turn test."""
    return job(plan.job_fields(), key, components=component_names(box, "Box_Layout-1"))


def write(name: str, data) -> None:
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, name), "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=1, ensure_ascii=False, allow_nan=False)
        f.write("\n")


def session_a() -> None:
    box = ap.new_box(fixtures.session_a(), fixtures.LAYOUT)

    def placements(at_face, suffix):
        first = ap.place_plan(box, "P", fixtures.part("P"), **fixtures.session_a_placement("P", at_face))
        assert not first.problems(), first.problems()
        write(f"session_a_place_p{suffix}.job.json", job(first.job_fields(), "gj-m2-a-place-p"))
        second = ap.place_plan(first.box, "W", fixtures.part("W"), phase_to="P",
                               **fixtures.session_a_placement("W", at_face))
        assert not second.problems(), second.problems()
        write(f"session_a_place_w{suffix}.job.json",
              job(second.job_fields(), "gj-m2-a-place-w", components=component_names(first.box, "Box_Layout-1")))
        return second.box

    placements(True, "_face")
    centred = placements(False, "")
    mesh = ap.mesh_plan(centred, "P", "W", read_frames=read_back(centred))
    assert not mesh.problems(), mesh.problems()
    write("session_a_mesh.job.json", mesh_job(centred, mesh, "gj-m2-a-mesh"))


def ring() -> None:
    spec = fixtures.ring_session()
    box = fixtures.placed_box(spec, Pin={"phase_to": "Ring"})
    mesh = ap.mesh_plan(box, "Ring", "Pin", read_frames=read_back(box))
    assert not mesh.problems(), mesh.problems()
    write("ring_mesh.job.json", mesh_job(box, mesh, "gj-m2-ring-mesh"))


def bevel() -> None:
    """The bevel reducer (a 90° bevel pair in a four-gear train), placed and meshed a step at a time as the gear tools
    would (``test_jobs_assembly_plan.step_by_step``): every placement's frame, and one job per mesh that sends one, in
    order, so the C# replays the train's meshes on one assembly."""
    a, plan = fixtures.whole(*fixtures._with_meshes(fixtures.FIXTURES["bevel reducer"]))
    box, _, meshes = fixtures.step_by_step(a, plan)
    handle_of = {p.gear: p.handle for p in box.placements}
    placed = {p.handle: {"gear": p.gear, "name": f"{p.gear}-1", "path": p.part_path, "role": p.role,
                         "anchor": handle_of.get(p.anchor, ""),
                         "frame": {"rotation": [float(v) for v in p.frame.rotation], "at": [float(v) for v in p.frame.at]}}
              for p in box.placements}
    jobs = []
    for i, m in enumerate(meshes):
        if not m.sends:
            continue
        name = f"bevel_reducer_mesh{i + 1}.job.json"
        write(name, mesh_job(box, m, f"gj-m2-bevel-mesh{i + 1}"))
        jobs.append({"job": name, "kind": m.mesh.kind, "mesh": m.mesh.name})
    write("bevel_reducer.box.json", {"placed": placed, "meshes": jobs})


def rotation_about(axis, angle):
    x, y, z = axis
    n = math.sqrt(x * x + y * y + z * z)
    x, y, z = x / n, y / n, z / n
    c, s, t = math.cos(angle), math.sin(angle), 1 - math.cos(angle)
    return (t * x * x + c, t * x * y - s * z, t * x * z + s * y,
            t * x * y + s * z, t * y * y + c, t * y * z - s * x,
            t * x * z - s * y, t * y * z + s * x, t * z * z + c)


def mul(a, b):
    return tuple(sum(a[i * 3 + k] * b[k * 3 + j] for k in range(3)) for i in range(3) for j in range(3))


def turn_vectors() -> None:
    rng = random.Random(20261201)
    cases = []
    for _ in range(60):
        base = rotation_about((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1)), rng.uniform(-math.pi, math.pi))
        turn = rng.uniform(-math.pi, math.pi)
        rz = rotation_about((0, 0, 1), turn)
        b = mul(base, rz)
        tilted = rng.random() < 0.25
        if tilted:
            b = mul(b, rotation_about((1, 0, 0), rng.choice((1e-3, 0.2, math.pi / 2))))
        got = swbuild.turn_between(base, b)
        cases.append({"a": list(base), "b": list(b), "tolerance": swbuild.POSE_TOLERANCE, "turn": got})
    for theta in (0.0, math.pi, -math.pi / 2, 1e-7):
        a = layout.IDENTITY
        b = rotation_about((0, 0, 1), theta)
        cases.append({"a": list(a), "b": list(b), "tolerance": swbuild.POSE_TOLERANCE,
                      "turn": swbuild.turn_between(a, b)})
    write("turn_between.vectors.json", {"source": "gear_generator.swbuild.turn_between", "cases": cases})


def findings_data() -> None:
    names = ("MATE_COINCIDENT", "MATE_DISTANCE", "MATE_ANGLE", "MATE_GEAR", "MATE_LOCK", "MATE_CONCENTRIC",
             "MATE_ALIGN_CLOSEST", "ADD_MATE_NO_ERROR", "ADD_MATE_OVER_DEFINED", "COMPONENT_UNDER_DEFINED",
             "COMPONENT_FULLY_DEFINED", "COMPONENT_OVER_DEFINED", "THIS_CONFIGURATION", "ORIGIN_POINT",
             "GEAR_MATE_NUMERATOR_FIRST", "GEAR_MATE_ROUTE", "MATE_DELETE_ROUTE", "MATE_RENAME_ROUTE",
             "MATE_FIND_ROUTE", "LOCK_SELECT_ROUTE", "COMPOUND_LOCK_ROUTE", "COMPONENT_FIND_ROUTE",
             "ASSEMBLY_REBUILD_ROUTE", "ASSEMBLY_REBUILD_TOP_ONLY", "MATED_ASSEMBLY_REBUILD_ROUTE",
             "GEAR_MATE_CHECK_AND_REMAKE_HOLDS", "GEAR_MATE_SENSE_READ_BACK", "GEAR_MATE_READ_BACK_TELLS_SENSE",
             "EQUATION_ADD_CALL", "EQUATION_SET_ROUTE", "DEMONSTRATION_DRIVE_HOLDS", "DEMONSTRATION_DRIVE_SENSE",
             "AXIS_CONCENTRIC_REFUSED", "MATE_FOLDER_TYPE_NAME", "FIRST_COMPONENT_FIXED", "REUSE_ADD_ROUTE")
    data = {n: getattr(findings, n) for n in names}
    data.update({"swbuild.POSE_TOLERANCE": swbuild.POSE_TOLERANCE, "swbuild.TRAIN_TOLERANCE": swbuild.TRAIN_TOLERANCE,
                 "assembly_plan.TURN_TEST_GLOBAL": ap.TURN_TEST_GLOBAL, "assembly_plan.DRIVE_SEEN_DEG": list(ap.DRIVE_SEEN_DEG),
                 "assembly_plan.GEAR_TOP_PLANE": ap.GEAR_TOP_PLANE, "assembly_plan.LAYOUT_RIGHT_PLANE": ap.LAYOUT_RIGHT_PLANE,
                 "assembly_plan.ANGLE_SLACK": ap.ANGLE_SLACK, "assembly_plan.FRAME_TOLERANCE": ap.FRAME_TOLERANCE,
                 "layout.LAYOUT_HANDLE": layout.LAYOUT_HANDLE, "layout.GEAR_HANDLE": layout.GEAR_HANDLE,
                 "layout.ASSEMBLY_KIND": layout.ASSEMBLY_KIND})
    write("findings.json", data)


if __name__ == "__main__":
    session_a()
    ring()
    bevel()
    turn_vectors()
    findings_data()
    print("wrote", sorted(os.listdir(OUT)))
