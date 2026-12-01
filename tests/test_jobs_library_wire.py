import json
from dataclasses import replace

import pytest

from gear_generator.jobs import parts
from gear_generator.jobs.model import JobError
from gear_generator.jobs.serialise import spur_trial_job
from gear_generator.spec import GearSpec


@pytest.mark.parametrize("values", [
    {"kind": "spur"},
    {"kind": "spur", "teeth_side": "internal", "teeth": "60"},
    {"kind": "helical", "helix_angle": "20"},
    {"kind": "herringbone", "helix_angle": "20", "groove": "2"},
    {"kind": "bevel", "mate_teeth": "50", "face_width": "5"},
    {"kind": "spur", "process": "printed", "drive": "flat", "flat": "8"},
])
def test_gate_created_part_wire_has_both_trig_modes_and_no_save(values):
    spec = replace(GearSpec(), **values)
    build = json.loads(parts.part_build_job(spec, "part-1"))
    read = json.loads(parts.part_read_job(spec, "part-1"))
    assert dict(build, job="part.read") == read
    assert build["job"] == "part.build"
    assert build["library"] == {"name": "gear-generator", "minVersion": "0.4.0"}
    assert build["plan"]["ops"][0] == {"op": "NewPart", "template": ""}
    assert all(row["op"] != "SaveAs" for row in build["plan"]["ops"])
    assert build["expect"]["globals"]["degrees"].keys() == build["expect"]["globals"]["radians"].keys()


def test_library_spur_reuses_the_measured_plan():
    spec = GearSpec()
    actual = json.loads(parts.part_build_job(spec, "same"))
    del actual["library"]
    assert actual == json.loads(spur_trial_job(spec, "same"))


@pytest.mark.parametrize("kind", ["worm", "dog", "sleeve", "hub"])
def test_refuses_unsupported_kind_and_malformed_key(kind):
    with pytest.raises(JobError, match="supports|later phase"):
        parts.part_build_job(replace(GearSpec(), kind=kind), "part-1")
    with pytest.raises(JobError, match="requestKey"):
        parts.part_read_job(GearSpec(), "bad key")


@pytest.mark.parametrize("field", ["start_band", "end_band"])
def test_later_bands_are_refused_instead_of_silently_dropped(field):
    with pytest.raises(JobError, match="toothed in bands"):
        parts.part_build_job(replace(GearSpec(), **{field: "2"}), "part-1")
