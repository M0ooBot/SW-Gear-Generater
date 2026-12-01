"""Part jobs sent to the installed Gear Generator worker library (PLAN-MCP §2.3)."""

from ..gears import KINDS, WORKBOOK_KINDS, base
from ..spec import GearSpec
from .model import M0_OPS, Job, JobError, check_request_key, expectations, gear_part_plan
from .serialise import dump_data, job_to_data


LIBRARY_NAME = "gear-generator"
MIN_LIBRARY_VERSION = "0.4.0"
PART_OPS = M0_OPS + (
    base.LineAxis, base.Point, base.RefPlane, base.SweepCut, base.MirrorBody,
    base.RefPlaneNormal, base.Revolve, base.LoftCut,
)


def _part_job(spec: GearSpec, request_key: str, operation: str) -> str:
    check_request_key(request_key)
    if spec.kind in WORKBOOK_KINDS:
        raise JobError(f"The {spec.kind} belongs to a later phase of this gear library.")
    if spec.kind not in KINDS:
        raise JobError(f"No gear part builder supports {spec.kind!r}.")
    if spec.has_bands():
        raise JobError("A gear toothed in bands belongs to a later phase of this gear library.")
    plan = gear_part_plan(spec)
    problems = list(plan.check())
    for index, op in enumerate(plan.ops):
        if not isinstance(op, PART_OPS):
            problems.append(f"Step {index} is {type(op).__name__}, which cannot run as a gear part operation.")
        elif index and isinstance(op, base.NewPart):
            problems.append(f"Step {index} would create a second part.")
    if problems:
        raise JobError("No job is made: " + " ".join(problems))
    if not plan.ops or not isinstance(plan.ops[0], base.NewPart) or plan.ops[0].template:
        raise JobError("A gear job must start with a part created from the default template.")
    job = Job(request_key=request_key, job=operation, plan=plan, expect=expectations(plan))
    data = job_to_data(job)
    data["library"] = {"name": LIBRARY_NAME, "minVersion": MIN_LIBRARY_VERSION}
    return dump_data(data)


def part_build_job(spec: GearSpec, request_key: str) -> str:
    """Create a part through the gate. Saving the result is a separate change."""
    return _part_job(spec, request_key, "part.build")


def part_read_job(spec: GearSpec, request_key: str) -> str:
    """Read the part identified by the service route using the expected build plan."""
    return _part_job(spec, request_key, "part.read")
