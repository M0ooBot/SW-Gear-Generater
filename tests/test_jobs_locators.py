"""M3's pure locator and attach planning (docs/PLAN-MCP.md §1, §1.2, §2.3, §2.8): SW-Agent's identities, frames from
published transforms in assembly millimetres, Kit.Read.Faces records classified and carried, the expected-geometry
check, stale and moved locators, the live edit's preservation params and its receipt, and the attach geometry.

The tokens below are test vectors (base64 of short ASCII), not SolidWorks' tokens; the records are shaped as SW-Agent
690c698 serialises them, and the source-shape tests hold that to the C# itself when the SDK checkout is present."""

import base64
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from gear_generator.jobs import attach as at
from gear_generator.jobs import locators as lc
from gear_generator.jobs.locators import LocatorError
from gear_generator.workbook import geometry, layout

DOC = "document:0123456789abcdef0123456789abcdef"
OTHER_DOC = "document:fedcba9876543210fedcba9876543210"
SDK = Path(os.environ.get("GEAR_SWAGENT_SDK", Path(__file__).resolve().parents[2] / "SW-Agent"))


def _token(seed: str) -> str:
    return base64.b64encode(seed.encode("ascii")).decode("ascii")


def _ident(seed: str, kind: str = lc.COMPONENT, doc: str = DOC) -> str:
    return f"assembly-object:{doc}:{kind}:{_token(seed)}"


PLATE_PATH = r"C:\Work\Plate.SLDPRT"
IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
ROT_Z90 = (0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)      # rows: local +X to assembly +Y
ROT_X180 = (1.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, -1.0)


def _transform(rows=IDENTITY, at_mm=(0.0, 0.0, 0.0), scale=1.0):
    """``Transform2.ArrayData`` as SolidWorks lays it out (findings.TRANSFORM_ARRAY_ORDER "columns"): the rotation's
    columns, the translation in metres, the scale, three unused."""
    columns = [rows[i * 3 + j] for j in range(3) for i in range(3)]
    return columns + [v / 1000.0 for v in at_mm] + [scale, 0.0, 0.0, 0.0]


def _occurrence(seed="Plate", name="Plate-1", rows=IDENTITY, at_mm=(0.0, 0.0, 0.0), doc=DOC, **over):
    data = {"identity": _ident(seed, doc=doc), "name": name, "path": PLATE_PATH,
            "configuration": "Default", "suppression": lc.RESOLVED, "fixed": False, "virtual": False,
            "transform": _transform(rows, at_mm), "documentDirty": False}
    data.update(over)
    return data


def _cyl(point_m, axis, radius_m, concave=True, **query):
    record = {"radiusMetres": radius_m, "axisPointMetres": dict(zip("xyz", point_m)),
              "axisDirection": dict(zip("xyz", axis)), "angularExtentDegrees": 360.0, "axialLengthMetres": 0.006,
              "areaSquareMetres": 1e-4, "concave": concave, "axisOffsetMetres": None, "axisAngleDegrees": None}
    record.update(query)
    return record


def _plane(normal, distance_m, **query):
    record = {"normal": dict(zip("xyz", normal)), "signedDistanceMetres": distance_m, "areaSquareMetres": 2e-3,
              "minMetres": {"x": -0.02, "y": -0.02, "z": distance_m}, "maxMetres": {"x": 0.02, "y": 0.02,
                                                                                     "z": distance_m},
              "axisDistanceMetres": None}
    record.update(query)
    return record


def _reading(record, path=PLATE_PATH, configuration="Default", **over):
    """A face record with its provenance, as Kit.Read.Faces' FaceGeometryInfo gives it (Path, Configuration), in the
    part's coordinates unless ``over`` says otherwise."""
    return lc.FaceReading(record, path, configuration, **over)


def _close(a, b, tol=1e-12):
    return all(abs(x - y) <= tol for x, y in zip(a, b)) and len(a) == len(b)


# -- identities ---------------------------------------------------------------------------------------------------


def test_identity_round_trips_and_is_bound_to_its_document_and_kind():
    text = _ident("gear-P")
    identity = lc.parse_identity(text, DOC, lc.COMPONENT)
    assert identity.text == text and identity.token == _token("gear-P") and identity.kind == lc.COMPONENT
    assert lc.identity_document(text) == DOC and lc.identity_document("Plate-1") is None
    with pytest.raises(LocatorError, match="not bound to the assembly"):
        lc.parse_identity(text, OTHER_DOC, lc.COMPONENT)
    with pytest.raises(LocatorError, match="not bound to the assembly .* and to a mate"):
        lc.parse_identity(text, DOC, lc.MATE)
    with pytest.raises(LocatorError, match="component or a mate"):
        lc.parse_identity(text, DOC, "face")


@pytest.mark.parametrize("token, words", [
    ("", "no native token"),
    ("QQ", "not base64"),                 # .NET's FromBase64String refuses missing padding too
    ("QR==", "canonical"),                # decodes to b"A", which encodes back as "QQ=="
    ("QQ ==", "not base64"),
    ("@@@@", "not base64"),
])
def test_identity_token_must_be_canonical_base64(token, words):
    with pytest.raises(LocatorError, match=words):
        lc.parse_identity(f"assembly-object:{DOC}:component:{token}", DOC, lc.COMPONENT)


def test_identity_longer_than_8192_is_refused():
    long_token = base64.b64encode(b"x" * 6200).decode("ascii")
    text = f"assembly-object:{DOC}:component:{long_token}"
    assert len(text) > lc.MAX_IDENTITY_LENGTH
    with pytest.raises(LocatorError, match="not bound"):
        lc.parse_identity(text, DOC, lc.COMPONENT)


@pytest.mark.parametrize("bad", ["doc:Assem1", "document:0123", "document:01234567-89ab-cdef-0123-456789abcdef",
                                 None, "Assem1.SLDASM"])
def test_document_ref_is_sw_describe_documents_form(bad):
    with pytest.raises(LocatorError, match="not a documentRef"):
        lc.check_document_ref(bad)
    assert lc.check_document_ref(DOC.upper().replace("DOCUMENT", "document")) is not None


# -- frames in assembly millimetres ---------------------------------------------------------------------------------


def test_frame_converts_metres_to_mm_and_columns_to_rows():
    frame = lc.frame_from_transform(_transform(ROT_Z90, (100.0, -20.0, 5.5)))
    assert frame.rotation == ROT_Z90
    assert _close(frame.at, (100.0, -20.0, 5.5), 1e-12)
    # As swcom.Session.component_frame reads ArrayData (the first three numbers are the image of local +X).
    raw = _transform(ROT_Z90)
    assert tuple(raw[0:3]) == (0.0, 1.0, 0.0)


def test_frame_matches_layout_frame_for_a_turned_axis():
    """A gear on a tilted shaft, its frame as layout.frame works it out, written as SolidWorks would hold it and read
    back: the same rotation and origin."""
    axis = geometry.axis_vector("1, 2, 2")
    placed = geometry.Placed("G", "S", 0.0, 0.0, 0.0, 1, 10.0, 20, 1.0, False, None, axis=axis,
                             centre=(30.0, -4.0, 12.0))
    expected = layout.frame(placed, math.radians(17.0))
    frame = lc.frame_from_transform(_transform(expected.rotation, expected.at))
    assert _close(frame.rotation, expected.rotation, 1e-15) and _close(frame.at, expected.at, 1e-12)


@pytest.mark.parametrize("data, words", [
    (_transform()[:15], "16 finite"),
    (_transform()[:11] + [float("nan")] + _transform()[12:], "16 finite"),
    (_transform(scale=2.0), "scaled"),
    (_transform((1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, -1.0)), "mirrored"),
    (_transform((1.0, 0.1, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)), "not a rotation"),
])
def test_frame_refuses_what_no_mated_component_has(data, words):
    with pytest.raises(LocatorError, match=words):
        lc.frame_from_transform(data, "Plate-1")


def test_transforms_equal_is_sw_agents_same_transform():
    base = _transform(ROT_Z90, (10.0, 0.0, 0.0))
    near = list(base)
    near[9] += 1e-9                                   # 1e-9 m: within
    far = list(base)
    far[9] += 1.5e-9
    assert lc.transforms_equal(base, near) and not lc.transforms_equal(base, far)
    assert lc.transforms_equal(None, None) and not lc.transforms_equal(base, None)
    assert not lc.transforms_equal(base, base[:15])


# -- occurrences ----------------------------------------------------------------------------------------------------


def test_occurrence_reads_the_published_record_strictly():
    occurrence = lc.occurrence_from_data(_occurrence(), DOC)
    assert occurrence.name == "Plate-1" and occurrence.identity.text == _ident("Plate")
    assert occurrence.document_dirty is False
    with pytest.raises(LocatorError, match="lacks documentDirty"):
        lc.occurrence_from_data({k: v for k, v in _occurrence().items() if k != "documentDirty"}, DOC)
    with pytest.raises(LocatorError, match="names extra"):
        lc.occurrence_from_data(dict(_occurrence(), extra=1), DOC)
    with pytest.raises(LocatorError, match="suppression 7"):
        lc.occurrence_from_data(_occurrence(suppression=7), DOC)
    with pytest.raises(LocatorError, match="not bound"):
        lc.occurrence_from_data(_occurrence(doc=OTHER_DOC), DOC)
    unloaded = lc.occurrence_from_data(_occurrence(documentDirty=None, transform=None, suppression=lc.SUPPRESSED), DOC)
    assert unloaded.transform is None and unloaded.document_dirty is None


# -- faces: classify and carry into the assembly --------------------------------------------------------------------


def test_cylinder_record_is_carried_into_the_assembly_in_mm():
    """A hole along the part's +X through (10, 0, 5) mm, radius 4 mm; the plate turned 90° about Z and moved 100 mm
    along X: the hole runs along the assembly's +Y through (100, 10, 5)."""
    occurrence = lc.occurrence_from_data(_occurrence(rows=ROT_Z90, at_mm=(100.0, 0.0, 0.0)), DOC)
    face = lc.locate_reading(_reading(_cyl((0.010, 0.0, 0.005), (1.0, 0.0, 0.0), 0.004)), occurrence)
    assert isinstance(face, lc.Cylinder) and face.concave
    assert _close(face.axis, (0.0, 1.0, 0.0)) and _close(face.point, (100.0, 10.0, 5.0), 1e-9)
    assert abs(face.radius - 4.0) < 1e-12


def test_plane_record_keeps_its_outward_normal_and_distance():
    occurrence = lc.occurrence_from_data(_occurrence(rows=ROT_Z90, at_mm=(0.0, 0.0, 2.0)), DOC)
    face = lc.locate_reading(_reading(_plane((0.0, 0.0, 1.0), 0.005)), occurrence)
    assert isinstance(face, lc.Plane) and _close(face.normal, (0.0, 0.0, 1.0)) and abs(face.distance - 7.0) < 1e-9
    flipped = lc.occurrence_from_data(_occurrence(rows=ROT_X180, at_mm=(0.0, 0.0, 20.0)), DOC)
    under = lc.locate_reading(_reading(_plane((0.0, 0.0, 1.0), 0.005)), flipped)
    # The part's top face, turned over at z = 20: it faces -Z at z = 15, so its signed distance along -Z is -15.
    assert _close(under.normal, (0.0, 0.0, -1.0)) and abs(under.distance + 15.0) < 1e-9
    assert _close(under.point, (0.0, 0.0, 15.0), 1e-9)


def test_face_records_with_query_fields_are_read():
    assert isinstance(lc.classify_face(_cyl((0, 0, 0), (0, 0, 1), 0.002, axisOffsetMetres=0.0,
                                            axisAngleDegrees=0.0)), lc.Cylinder)
    assert isinstance(lc.classify_face(_plane((0, 0, 1), 0.0, axisDistanceMetres=0.0)), lc.Plane)
    short = {k: v for k, v in _cyl((0, 0, 0), (0, 0, 1), 0.002).items() if not k.startswith("axisO")
             and k != "axisAngleDegrees"}
    assert isinstance(lc.classify_face(short), lc.Cylinder)


@pytest.mark.parametrize("identity, name", [(4003, "a cone"), (4004, "a sphere"), (4005, "a torus"),
                                            (4006, "a B-spline surface"), (4010, "a surface of revolution"),
                                            (4999, "a surface of type 4999")])
def test_other_surfaces_are_refused_by_name(identity, name):
    with pytest.raises(LocatorError, match=f"is {name}; a gear is attached by a cylinder"):
        lc.classify_face({"surfaceIdentity": identity, "count": 1}, "The face h1")


@pytest.mark.parametrize("record, words", [
    (dict(_cyl((0, 0, 0), (0, 0, 1), 0.002), colour="red"), "names colour"),
    (dict(_cyl((0, 0, 0), (0, 0, 1), 0.002), axisDistanceMetres=None), "names axisDistanceMetres"),
    (dict(_plane((0, 0, 1), 0.0), axisAngleDegrees=None), "names axisAngleDegrees"),
    ({k: v for k, v in _cyl((0, 0, 0), (0, 0, 1), 0.002).items() if k != "concave"}, "lacks concave"),
    (_cyl((0, 0, 0), (0, 0, 1), 0.0), "above nought"),
    (_cyl((0, 0, 0), (0, 0, 0), 0.002), "no length"),
    (_cyl((0, 0, float("inf")), (0, 0, 1), 0.002), "finite"),
    (_plane((0, 0, 0), 0.0), "no length"),
    ({"edge": 1}, "not a face record"),
    ([1, 2], "not a face record"),
])
def test_face_records_kit_does_not_write_are_refused(record, words):
    with pytest.raises(LocatorError, match=words):
        lc.classify_face(record)


@pytest.mark.parametrize("over, words", [
    ({"suppression": lc.SUPPRESSED, "transform": None, "documentDirty": None}, "suppressed"),
    ({"suppression": lc.LIGHTWEIGHT}, "lightweight"),
    ({"suppression": lc.FULLY_LIGHTWEIGHT}, "lightweight"),
    ({"virtual": True, "path": ""}, "virtual"),
    ({"transform": None}, "no frame"),
])
def test_faces_of_components_that_cannot_stand_for_their_part_are_refused(over, words):
    occurrence = lc.occurrence_from_data(_occurrence(**over), DOC)
    with pytest.raises(LocatorError, match=words):
        lc.locate_reading(_reading(_plane((0, 0, 1), 0.0)), occurrence)


def test_cylinder_pair_reports_parallel_axes_and_their_distance():
    """PLAN-MCP §1.5 step 3: two holes along Z, 48 mm apart (one read with its axis the other way)."""
    a = lc.Cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 4.0, True)
    b = lc.Cylinder((48.0, 0.0, 7.0), (0.0, 0.0, -1.0), 4.0, True)
    parallel, distance = lc.cylinder_pair(a, b)
    assert parallel and abs(distance - 48.0) < 1e-12
    skew = lc.Cylinder((48.0, 0.0, 0.0), geometry.axis_vector("0, 1, 1"), 4.0, True)
    assert lc.cylinder_pair(a, skew) == (False, None)


# -- the expected geometry ------------------------------------------------------------------------------------------


HOLE = _cyl((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.004)
TOP = _plane((0.0, 0.0, 1.0), 0.006)


PRODUCER = "gear-generator face read (test vector)"


def _locator(locator_id="h1", record=HOLE, reference=None, producer=None, **occ):
    if reference is not None and producer is None:
        producer = PRODUCER
    return lc.make_locator(locator_id, lc.occurrence_from_data(_occurrence(**occ), DOC), _reading(record), reference,
                           producer)


def test_the_same_face_read_again_matches():
    loc = _locator()
    again = lc.locate_reading(_reading(HOLE), lc.occurrence_from_data(_occurrence(), DOC))
    assert lc.geometry_mismatches(loc.surface, again) == []
    reversed_axis = lc.classify_face(_cyl((0.0, 0.0, 0.003), (0.0, 0.0, -1.0), 0.004))
    assert lc.geometry_mismatches(loc.surface, reversed_axis) == []


@pytest.mark.parametrize("found, words", [
    (_cyl((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.004 + 1e-8), "radius was 4.000000 mm and is now 4.000010 mm"),
    (_cyl((0.0003, 0.0, 0.0), (0.0, 0.0, 1.0), 0.004), "moved 0.300000 mm off the line"),
    (_cyl((0.0, 0.0, 0.0), (0.0, 0.01, 1.0), 0.004), "axis was along"),
    (_cyl((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.004, concave=False), "was read as a hole and is now a shaft"),
    (TOP, "was read as a cylinder and is now a plane"),
])
def test_a_different_hole_is_refused_never_taken_as_nearest(found, words):
    loc = _locator()
    problems = lc.geometry_mismatches(loc.surface, lc.classify_face(found), "The face h1")
    assert problems and any(words in p for p in problems), problems


def test_tolerance_is_sw_agents_transform_tolerance_in_mm():
    loc = _locator()
    within = lc.classify_face(_cyl((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.004 + 5e-13))
    assert lc.geometry_mismatches(loc.surface, within) == []
    assert lc.LENGTH_TOLERANCE_MM == pytest.approx(1e-6) and lc.TRANSFORM_TOLERANCE == 1e-9


def test_a_plane_on_the_other_side_or_moved_is_another_face():
    loc = _locator("f1", TOP)
    assert lc.geometry_mismatches(loc.surface, lc.classify_face(TOP)) == []
    underside = lc.classify_face(_plane((0.0, 0.0, -1.0), -0.006))
    assert "outward normal" in lc.geometry_mismatches(loc.surface, underside)[0]
    lifted = lc.classify_face(_plane((0.0, 0.0, 1.0), 0.0063))
    assert "+0.300000 mm along its normal" in lc.geometry_mismatches(loc.surface, lifted)[0]


@pytest.mark.parametrize("bad", ["", "h 1", "ext:h1", "x" * 65, None])
def test_locator_ids_are_what_ext_references_can_carry(bad):
    with pytest.raises(LocatorError, match="locator's id"):
        _locator(bad)


# -- stale and moved ------------------------------------------------------------------------------------------------


def _read(**over):
    return lc.occurrence_from_data(_occurrence(**over), DOC)


def test_current_when_found_by_identity_even_renamed():
    loc = _locator()
    status = lc.locator_status(loc, DOC, [_read(name="Base plate-1")])
    assert status.state == lc.CURRENT and status.usable and status.occurrence.name == "Base plate-1"


def test_a_namesake_with_another_identity_is_not_taken():
    loc = _locator()
    status = lc.locator_status(loc, DOC, [_read(seed="Someone else", name="Plate-1")])
    assert status.state == lc.UNCONFIRMED and not status.usable
    assert "not looked for by name" in status.sentence


def test_a_hole_moved_since_it_was_read_is_refused():
    loc = _locator()
    status = lc.locator_status(loc, DOC, [_read(at_mm=(0.3, 0.0, 0.0))])
    assert status.state == lc.MOVED and not status.usable
    assert "(0.000000, 0.000000, 0.000000) mm and is at (0.300000, 0.000000, 0.000000) mm" in status.sentence
    turned = lc.locator_status(loc, DOC, [_read(rows=ROT_Z90)])
    assert turned.state == lc.MOVED
    assert "it turned 90.000000° about its origin at (0.000000, 0.000000, 0.000000) mm" in turned.sentence
    assert "is at (0.000000, 0.000000, 0.000000)" not in turned.sentence
    both = lc.locator_status(loc, DOC, [_read(rows=ROT_Z90, at_mm=(1.0, 0.0, 0.0))])
    assert "is at (1.000000, 0.000000, 0.000000) mm, and it turned 90.000000°" in both.sentence
    still = lc.locator_status(loc, DOC, [_read(at_mm=(0.0000009, 0.0, 0.0))])     # 0.9e-9 m
    assert still.state == lc.CURRENT


@pytest.mark.parametrize("args, state, words", [
    (dict(document_ref=OTHER_DOC, occurrences=[]), lc.GONE, "another assembly"),
    (dict(removed=[_ident("Plate")]), lc.GONE, "removed from the assembly"),
    (dict(occurrences=[_read(suppression=lc.SUPPRESSED, transform=None, documentDirty=None)]), lc.GONE,
     "suppressed"),
    (dict(occurrences=[_read(suppression=lc.LIGHTWEIGHT)]), lc.GONE, "lightweight"),
    (dict(occurrences=[_read(configuration="Drilled")]), lc.CHANGED, "configuration 'Drilled'"),
    (dict(occurrences=[_read(path=r"C:\Work\Plate rev B.SLDPRT")]), lc.CHANGED, "Plate rev B.SLDPRT"),
])
def test_stale_locators_refuse_with_a_sentence(args, state, words):
    loc = _locator()
    call = dict(document_ref=DOC, occurrences=[_read()], removed=())
    call.update(args)
    status = lc.locator_status(loc, call["document_ref"], call["occurrences"], call["removed"])
    assert status.state == state and words in status.sentence and not status.usable


def test_current_vouches_for_the_component_and_a_fresh_reading_for_the_face():
    """PLAN-MCP M3: a hole moved inside its part, the component left where it was. The component alone reads as
    current, without claiming the face; the face as its reference resolves now shows the move."""
    loc = _locator()
    status = lc.locator_status(loc, DOC, [_read()])
    assert status.state == lc.CURRENT and not status.face_checked
    same = lc.locator_status(loc, DOC, [_read()], reading=_reading(HOLE))
    assert same.state == lc.CURRENT and same.face_checked and same.usable
    moved_in_part = _reading(_cyl((0.0003, 0.0, 0.0), (0.0, 0.0, 1.0), 0.004))
    changed = lc.locator_status(loc, DOC, [_read()], reading=moved_in_part)
    assert changed.state == lc.FACE_CHANGED and changed.face_checked and not changed.usable
    assert "moved 0.300000 mm off the line" in changed.sentence and "inside its part" in changed.sentence
    with pytest.raises(LocatorError, match="configuration 'Drilled'"):
        lc.locator_status(loc, DOC, [_read()], reading=_reading(HOLE, configuration="Drilled"))


def test_two_components_with_one_identity_is_not_a_read():
    with pytest.raises(LocatorError, match="Two components"):
        lc.locator_status(_locator(), DOC, [_read(), _read(name="Plate-2")])


# -- the job's locator entry ----------------------------------------------------------------------------------------


def test_no_job_locator_without_a_face_reference():
    """A locator holding no reference makes no job entry, and nothing finds the face by its geometry instead."""
    with pytest.raises(LocatorError, match="No reference to the face h1 of Plate-1 was supplied"):
        lc.job_locator(_locator())


@pytest.mark.parametrize("reference", [
    "component-entity:" + _token("hole face"),                 # SW-Agent's internal form
    "gear-face:v1:" + _token("selected") + ":body0:face12",     # any producer's own form: opaque here
    "x" * lc.MAX_IDENTITY_LENGTH,
])
def test_job_locator_passes_a_supplied_reference_through_unchanged(reference):
    """Whatever produced the reference (SW-Agent later, or a read-only extension job), Python neither parses nor
    rewrites it: the job carries it as given, with its producer and the provenance it was read with."""
    entry = lc.job_locator(_locator(reference=reference, producer="extension read v0"))
    assert entry["reference"] == reference and entry["referenceProducer"] == "extension read v0"
    assert entry["id"] == "h1" and entry["component"] == _ident("Plate") and entry["kind"] == lc.CYLINDER
    assert entry["path"] == PLATE_PATH and entry["configuration"] == "Default"
    assert entry["geometry"]["radiusMm"] == pytest.approx(4.0)
    assert entry["lengthToleranceMm"] == pytest.approx(1e-6)
    json.dumps(entry, allow_nan=False)


@pytest.mark.parametrize("text, producer, kind, words", [
    ("", PRODUCER, lc.COMPONENT, "non-empty"),
    ("x" * (lc.MAX_IDENTITY_LENGTH + 1), PRODUCER, lc.COMPONENT, "at most 8192"),
    (" component-entity:QQ==", PRODUCER, lc.COMPONENT, "surrounding blanks"),
    ("component-entity:\nQQ==", PRODUCER, lc.COMPONENT, "control characters"),
    (b"component-entity:QQ==", PRODUCER, lc.COMPONENT, "non-empty text"),
    ("component-entity:QQ==", "", lc.COMPONENT, "producer must be"),
    ("component-entity:QQ==", PRODUCER, lc.MATE, "a mate's"),
])
def test_entity_reference_envelopes_are_checked_not_their_insides(text, producer, kind, words):
    owner = lc.parse_identity(_ident("Plate", kind), DOC, kind)
    with pytest.raises(LocatorError, match=words):
        lc.entity_reference(text, owner, producer)


def _pick(part_configuration="Default", entity="component-entity:" + _token("bore 1"), **occurrence):
    """A selection read's item in the shape the read-only producer being written in csharp/GearGenerator.Locators
    emits (Core/Readings.cs ``Item``: occurrence, partConfiguration, entity, route, face). Only what a locator needs
    is used, and the shape is not pinned here: that producer is still being written."""
    return {"ok": True, "selectType": 2, "occurrence": _occurrence(**occurrence), "topLevel": True,
            "partConfiguration": part_configuration, "entity": entity, "route": "r3", "face": HOLE,
            "assemblyFace": None, "evidence": {}}


def _locator_from_pick(pick, locator_id="h1"):
    occurrence = lc.occurrence_from_data(pick["occurrence"], DOC)
    reading = lc.FaceReading(pick["face"], pick["occurrence"]["path"], pick["partConfiguration"],
                             component=pick["occurrence"]["identity"])
    return lc.make_locator(locator_id, occurrence, reading, pick["entity"], f"gear-generator assembly.locators "
                           f"{pick['route']}")


def test_a_producers_pick_becomes_a_job_locator_with_its_reference_unchanged():
    pick = _pick(entity="component-entity:" + _token("bore 1 of the user's plate"))
    entry = lc.job_locator(_locator_from_pick(pick))
    assert entry["reference"] == pick["entity"]
    assert entry["referenceProducer"] == "gear-generator assembly.locators r3"
    assert entry["component"] == pick["occurrence"]["identity"] and entry["configuration"] == "Default"
    with pytest.raises(LocatorError, match="read in configuration 'Default', but Plate-1 shows 'Drilled'"):
        _locator_from_pick(_pick(configuration="Drilled"))


def test_a_reference_and_its_producer_come_together():
    occurrence = lc.occurrence_from_data(_occurrence(), DOC)
    with pytest.raises(LocatorError, match="come together"):
        lc.make_locator("h1", occurrence, _reading(HOLE), "component-entity:QQ==", None)
    with pytest.raises(LocatorError, match="come together"):
        lc.make_locator("h1", occurrence, _reading(HOLE), None, PRODUCER)


# -- provenance: which file, configuration, component and frame a face was read in -------------------------------


def test_a_bare_face_record_is_not_tied_to_a_component():
    with pytest.raises(LocatorError, match="bare face record"):
        lc.make_locator("h1", lc.occurrence_from_data(_occurrence(), DOC), HOLE)


def test_a_face_read_in_another_configuration_is_refused():
    """Kit.Read.Faces reads the part in its active configuration. A component showing "Drilled" whose part is
    active in "Default" would give the wrong geometry; the reading says "Default", so it is refused."""
    drilled = lc.occurrence_from_data(_occurrence(configuration="Drilled"), DOC)
    with pytest.raises(LocatorError, match="read in configuration 'Default', but Plate-1 shows 'Drilled'"):
        lc.make_locator("h1", drilled, _reading(HOLE))
    loc = lc.make_locator("h1", drilled, _reading(HOLE, configuration="Drilled"))
    assert loc.configuration == "Drilled"


def test_a_face_read_from_another_file_is_refused_and_paths_compare_as_windows_does():
    occurrence = lc.occurrence_from_data(_occurrence(), DOC)
    with pytest.raises(LocatorError, match="read from .*Bracket.SLDPRT.*occurrence of"):
        lc.make_locator("h1", occurrence, _reading(HOLE, path=r"C:\Work\Bracket.SLDPRT"))
    loc = lc.make_locator("h1", occurrence, _reading(HOLE, path="c:/work/plate.sldprt"))
    assert loc.path == PLATE_PATH


def test_a_face_read_through_another_component_identity_is_refused():
    occurrence = lc.occurrence_from_data(_occurrence(), DOC)
    with pytest.raises(LocatorError, match="another component identity"):
        lc.make_locator("h1", occurrence, _reading(HOLE, component=_ident("Plate-2")))
    assert lc.make_locator("h1", occurrence, _reading(HOLE, component=_ident("Plate"))).component.text == \
        _ident("Plate")


def test_a_reading_already_in_the_assembly_frame_is_not_carried_twice():
    """A producer that carries the face into the assembly itself says so, and with which placement: the numbers are
    taken as they are, in mm, and the component turned and moved is not applied again."""
    rows, at_mm = ROT_Z90, (100.0, 0.0, 0.0)
    occurrence = lc.occurrence_from_data(_occurrence(rows=rows, at_mm=at_mm), DOC)
    in_part = lc.locate_reading(_reading(_cyl((0.010, 0.0, 0.005), (1.0, 0.0, 0.0), 0.004)), occurrence)
    in_assembly = _cyl((0.100, 0.010, 0.005), (0.0, 1.0, 0.0), 0.004)
    face = lc.locate_reading(_reading(in_assembly, coordinates=lc.ASSEMBLY_COORDINATES,
                                      transform=tuple(_transform(rows, at_mm))), occurrence)
    assert lc.geometry_mismatches(in_part, face) == []


@pytest.mark.parametrize("over, words", [
    (dict(coordinates=lc.ASSEMBLY_COORDINATES), "does not say which placement"),
    (dict(coordinates=lc.ASSEMBLY_COORDINATES, transform=tuple(_transform(at_mm=(0.0, 0.3, 0.0)))),
     "placed elsewhere .*origin was at \\(0.000000, 0.300000, 0.000000\\) mm and is at \\(0.000000, 0.000000"),
    (dict(transform=tuple(_transform())), "also names a component transform"),
    (dict(coordinates="world"), "'world' coordinates"),
])
def test_readings_whose_frame_is_unclear_or_stale_are_refused(over, words):
    with pytest.raises(LocatorError, match=words):
        lc.locate_reading(_reading(HOLE, **over), lc.occurrence_from_data(_occurrence(), DOC))


# -- the live edit's params -----------------------------------------------------------------------------------------


GEARS = [_ident("gear-P"), _ident("gear-W")]


def test_params_preserve_the_users_work_and_let_only_the_box_gears_move():
    params = lc.live_edit_params(DOC, [GEARS[1], GEARS[0], GEARS[1]], GEARS)
    assert params == {"preserveExisting": True, "mayChange": [GEARS[1], GEARS[0]]}
    assert set(params) <= set(lc.PARAM_KEYS) and "discardUnsaved" not in params
    turn = lc.live_edit_params(DOC, GEARS, GEARS, expect_no_net_change=True, transform_tolerance=1e-10)
    assert turn["expectNoNetChange"] is True and turn["transformTolerance"] == 1e-10
    json.dumps(turn, allow_nan=False)


@pytest.mark.parametrize("may, tol, words", [
    ([_ident("Plate")], None, "never let move"),
    ([_ident("gear-P", doc=OTHER_DOC)], None, "not bound"),
    ([_ident("gear-P", lc.MATE)], None, "not bound"),
    (GEARS, 1e-6, "looser"),
    (GEARS, -1.0, "non-negative"),
    (GEARS, float("nan"), "non-negative"),
    (GEARS, True, "non-negative"),
])
def test_params_refuse_what_would_let_the_users_work_move(may, tol, words):
    with pytest.raises(LocatorError, match=words):
        lc.live_edit_params(DOC, may, GEARS, transform_tolerance=tol)


def test_params_refuse_a_gear_absent_from_the_latest_read():
    """SW-Agent refuses the whole edit when one mayChange identity is absent, so it is caught before sending."""
    present = [lc.occurrence_from_data(_occurrence("gear-P", "P-1"), DOC)]
    assert lc.live_edit_params(DOC, GEARS[:1], GEARS, present=present)["mayChange"] == GEARS[:1]
    with pytest.raises(LocatorError, match="1 of the gears the edit would let move is not in the latest read"):
        lc.live_edit_params(DOC, GEARS, GEARS, present=present)
    assert lc.live_edit_params(DOC, [], GEARS, present=[]) == {"preserveExisting": True, "mayChange": []}


# -- the receipt ----------------------------------------------------------------------------------------------------


def _mate(seed, name):
    """A mate as the receipt publishes it: endpoints with entity "" and portableEntity null."""
    return {"identity": _ident(seed, lc.MATE), "name": name, "type": "MateConcentric", "suppressed": False,
            "error": 0, "warning": False, "dimensions": [], "nativeType": 1, "alignment": 0, "flipped": None,
            "rotationLocked": False, "firstArcCondition": None, "secondArcCondition": None,
            "definition": "{\"LockRotation\":false,\"MateAlignment\":0}",
            "endpoints": [{"component": "P-1", "entity": "", "type": 2, "portableEntity": None},
                          {"component": "Plate-1", "entity": "", "type": 2, "portableEntity": None}]}


GEAR_P = _occurrence("gear-P", "P-1", at_mm=(0.0, 0.0, 8.0))
W_BEFORE = _occurrence("gear-W", "W-1", at_mm=(48.0, 0.0, 8.0))
W_AFTER = _occurrence("gear-W", "W-1", rows=ROT_Z90, at_mm=(48.0, 0.0, 8.0))
COVER = _occurrence("Cover", "Cover-1", at_mm=(48.0, 0.0, 20.0))


def _receipt(**over):
    """An attach of P that meshes with W, in the receipt's shape: P created with three mates, W turned by the mesh's
    settling (moved, as mayChange let it), and the turn test carrying W and the user's cover round and back."""
    receipt = {"summary": "Ran the live assembly edit and verified saved files.",
               "created": {"components": [GEAR_P], "mates": [_mate("m1", "Concentric12"), _mate("m2", "Distance3"),
                                                              _mate("m3", "GearMate1")]},
               "removed": {"components": [], "mates": []},
               "occurrences": [GEAR_P, W_AFTER, COVER, _occurrence()],
               "changed": {"components": [], "mates": [], "equations": False, "features": None,
                           "configurations": False},
               "nativeRebuildSamples": [], "moved": [{"before": W_BEFORE, "after": W_AFTER}],
               "returned": [{"before": COVER, "after": COVER}, {"before": W_BEFORE, "after": W_BEFORE},
                            {"before": GEAR_P, "after": GEAR_P}],
               "unprotected": ["Plate-1"], "dirtyComponents": [], "saveFlagSet": True, "artifacts": []}
    receipt.update(over)
    return receipt


SENT = {"preserveExisting": True, "mayChange": [GEARS[1]]}      # the train P joins: W


def test_receipt_of_a_clean_attach_with_its_turn_test():
    outcome = lc.judge_edit_receipt(_receipt(), DOC, SENT, GEARS[1:])
    assert outcome.problems == () and outcome.unresolved == () and outcome.unclassified == ()
    assert [o.identity.text for o in outcome.created_components] == [_ident("gear-P")]
    assert [name for _, name in outcome.created_mates] == ["Concentric12", "Distance3", "GearMate1"]
    assert outcome.carried == ("Cover-1",)                    # not W (a box gear), not P (created by this edit)
    notes = " ".join(outcome.notes)
    assert "W-1 moved, as the edit let it: it turned 90.000000° about its origin at (48.000000, 0.000000, " \
           "8.000000) mm." in notes
    assert "Carried round by the turn test and back where they were: Cover-1." in notes
    assert "Plate-1" in notes and "marked the assembly modified" in notes
    assert len(outcome.occurrences) == 4


def test_receipt_moves_are_sw_agents_to_judge_not_by_identity_text():
    """The review's drift case: SW-Agent matched W to mayChange with IsSamePersistentID under another token text and
    let it move. Python must not fail an edit SW-Agent accepted (§2.5 would then remove a good mesh)."""
    other = "gear-W-other-token"
    before = _occurrence(other, "W-1", at_mm=(48.0, 0.0, 8.0))
    after = _occurrence(other, "W-1", rows=ROT_Z90, at_mm=(48.0, 0.0, 8.0))
    receipt = _receipt(moved=[{"before": before, "after": after}], returned=[{"before": COVER, "after": COVER},
                                                                             {"before": before, "after": before}],
                       occurrences=[GEAR_P, after, COVER, _occurrence()])
    outcome = lc.judge_edit_receipt(receipt, DOC, SENT, GEARS[1:])
    assert outcome.problems == ()
    assert "SW-Agent matched it to mayChange by persistent id" in " ".join(outcome.notes)
    # W is not found by the text the box holds, so what came back cannot be told from the box's gears: not claimed
    # as the user's.
    assert outcome.unresolved == (GEARS[1],) and outcome.carried == ()
    assert outcome.unclassified == ("Cover-1", "W-1")
    assert "is not among the receipt's components under the identity the box holds" in " ".join(outcome.notes)


def test_a_move_in_a_receipt_of_an_edit_that_let_nothing_move_is_a_contradiction():
    cover_left = _occurrence("Cover", "Cover-1", at_mm=(48.0, 3.0, 20.0))
    outcome = lc.judge_edit_receipt(_receipt(moved=[{"before": COVER, "after": cover_left}], returned=[]), DOC,
                                    {"preserveExisting": True, "mayChange": []}, GEARS[1:])
    assert outcome.problems == ("Cover-1 moved (its origin was at (48.000000, 0.000000, 20.000000) mm and is at "
                                "(48.000000, 3.000000, 20.000000) mm), though the edit let nothing move; SW-Agent "
                                "returns a receipt only for an edit that kept everything existing, so this receipt "
                                "contradicts itself and is not taken as clean.",)


def test_receipt_listing_removed_or_changed_existing_work_is_not_taken_as_clean():
    changed = {"components": [{"before": _occurrence(), "after": _occurrence(suppression=lc.SUPPRESSED,
                                                                              transform=None, documentDirty=None)}],
               "mates": [{"before": _mate("old", "Coincident1"), "after": _mate("old", "Coincident1")}],
               "equations": True, "features": {"before": [], "after": []}, "configurations": False}
    outcome = lc.judge_edit_receipt(_receipt(removed={"components": [], "mates": [_mate("cov", "Distance1")]},
                                             changed=changed, moved=[]), DOC, SENT, GEARS[1:])
    text = " ".join(outcome.problems)
    assert "removed the mate Distance1" in text and "changed Plate-1" in text and "suppression 3 to 0" in text
    assert "changed the mate Coincident1" in text and "equations" in text and "own features" in text
    assert all(p.endswith("contradicts itself and is not taken as clean.") for p in outcome.problems)


def test_even_verified_equation_additions_do_not_pass_a_restoring_scope():
    receipt = _receipt(
        stage="verified", route="live-assembly-edit", writeContract="agent-v1", recoveryPolicy="agent-managed",
        outcome="success", actDispatched=True, moved=[],
        changed={"components": [], "mates": [], "equations": True, "features": None, "configurations": False},
        addedEquations=[{"text": '"Extra"= 9', "global": True}],
    )
    restoring = {**SENT, "expectNoNetChange": True}
    without_expectation = lc.judge_edit_receipt(receipt, DOC, restoring, GEARS)
    assert "SW-Agent reported equation additions the edit did not request." in without_expectation.problems
    with_expectation = lc.judge_edit_receipt(receipt, DOC, restoring, GEARS, expected_equations=[(True, "Extra", "9")])
    assert any("did not verify" in problem for problem in with_expectation.problems)


@pytest.mark.parametrize("known", [(_ident("new", lc.MATE), "Old Mate"), (None, "w along s2")])
def test_equation_additions_cannot_reuse_a_known_mate(known):
    receipt = _receipt(
        stage="verified", route="live-assembly-edit", writeContract="agent-v1", recoveryPolicy="agent-managed",
        outcome="success", actDispatched=True, moved=[],
        created={"components": [], "mates": [_mate("new", "W along S2")]},
        changed={"components": [], "mates": [], "equations": True, "features": None, "configurations": False},
        addedEquations=[{"text": '"W Face Z"= 5', "global": True},
                        {"text": '"D1@W along S2"= "W Face Z"', "global": False}],
    )
    expected = [(True, "W Face Z", "5"), (False, "D1@W along S2", '"W Face Z"')]
    accepted = lc.judge_edit_receipt(receipt, DOC, SENT, GEARS, expected_equations=expected)
    assert not accepted.problems
    refused = lc.judge_edit_receipt(receipt, DOC, SENT, GEARS, expected_equations=expected, known_mates=[known])
    assert any("unique new mate" in problem for problem in refused.problems)


def test_receipt_names_components_the_edit_left_dirty():
    outcome = lc.judge_edit_receipt(_receipt(dirtyComponents=["Cover-1"]), DOC, SENT, GEARS[1:])
    assert "The edit left these components' documents with unsaved changes: Cover-1." in outcome.notes


@pytest.mark.parametrize("drop", lc.RECEIPT_KEYS)
def test_a_receipt_lacking_a_key_is_not_a_live_edit_receipt(drop):
    receipt = {k: v for k, v in _receipt().items() if k != drop}
    with pytest.raises(LocatorError, match=f"lacks {drop}"):
        lc.judge_edit_receipt(receipt, DOC, SENT, GEARS)


@pytest.mark.parametrize("over, sent, words", [
    (dict(changed={"components": [], "mates": [], "equations": "no", "features": None, "configurations": False}),
     SENT, "equations is not true or false"),
    (dict(changed={"components": [], "mates": [], "equations": False, "features": None, "configurations": 0}),
     SENT, "configurations is not true or false"),
    (dict(changed={"components": [], "mates": [], "equations": False, "features": [], "configurations": False}),
     SENT, "features is not an object"),
    (dict(created={"components": [], "mates": [{"identity": _ident("m1", lc.MATE), "name": "Concentric12"}]}),
     SENT, "A mate record lacks"),
    (dict(dirtyComponents=[1]), SENT, "dirtyComponents is not a list of component names"),
    ({}, {"mayChange": []}, "not sent with preserveExisting"),
    ({}, {"preserveExisting": True, "mayChange": [], "discardUnsaved": True}, "not the ones a gear edit sends"),
])
def test_receipt_fields_are_read_strictly(over, sent, words):
    with pytest.raises(LocatorError, match=words):
        lc.judge_edit_receipt(_receipt(**over), DOC, sent, GEARS)


# -- a failed edit: its assemblyDifference finding ----------------------------------------------------------------


def _difference(**over):
    data = {"created": {"components": [GEAR_P], "mates": [_mate("m1", "Concentric12")]},
            "removed": {"components": [], "mates": []}, "changedComponents": [], "changedMates": [],
            "moved": [{"before": COVER, "after": _occurrence("Cover", "Cover-1", at_mm=(48.0, 3.0, 20.0))},
                      {"before": W_BEFORE, "after": W_AFTER}],
            "equationsChanged": False, "featuresChanged": None, "configurationsChanged": False}
    data.update(over)
    return data


def test_a_failed_edit_says_what_it_created_and_what_it_left_moved():
    """PLAN-MCP M3's failure demonstrations: no receipt comes back; the change's assemblyDifference finding says what
    was created (for cleanup) and what moved, with both frames."""
    findings = [{"kind": "checkpointRetained", "path": r"C:\Work\Assem1.SLDASM", "detail": "ck_1"},
                {"kind": "assemblyDifference", "path": r"C:\Work\Assem1.SLDASM", "detail": json.dumps(_difference())}]
    difference = lc.difference_from_findings(findings, DOC)
    assert [o.name for o in difference.created_components] == ["P-1"]
    outcome = lc.describe_failed_edit(difference, DOC, SENT)
    assert [name for _, name in outcome.created_mates] == ["Concentric12"]
    assert outcome.problems == ("Cover-1 moved and was not let move by the identity the edit sent: its origin was at "
                                "(48.000000, 0.000000, 20.000000) mm and is at (48.000000, 3.000000, 20.000000) mm.",)
    assert outcome.notes == ("W-1, one of the gears the edit let move, moved: it turned 90.000000° about its origin "
                             "at (48.000000, 0.000000, 8.000000) mm.",)


def test_a_failed_edit_with_no_difference_finding_and_malformed_ones():
    assert lc.difference_from_findings([{"kind": "assemblyCleanupEvidenceUnavailable", "path": "x",
                                         "detail": "read failed"}], DOC) is None
    with pytest.raises(LocatorError, match="not JSON"):
        lc.edit_difference("{", DOC)
    with pytest.raises(LocatorError, match="lacks moved"):
        lc.edit_difference({k: v for k, v in _difference().items() if k != "moved"}, DOC)
    two = [{"kind": "assemblyDifference", "path": "x", "detail": json.dumps(_difference())}] * 2
    with pytest.raises(LocatorError, match="more than one"):
        lc.difference_from_findings(two, DOC)
    changed = lc.edit_difference(_difference(equationsChanged=True, moved=[],
                                             featuresChanged={"before": [], "after": []}), DOC)
    assert lc.describe_failed_edit(changed, DOC, SENT).problems == (
        "The edit changed the assembly's equations.", "The edit changed the assembly's own features.")


# -- attach ---------------------------------------------------------------------------------------------------------


def _attach_locators(rows=IDENTITY, at_mm=(0.0, 0.0, 0.0), hole=HOLE, top=TOP):
    occ = dict(rows=rows, at_mm=at_mm)
    return _locator("h1", hole, **occ), _locator("f1", top, **occ)


def test_session_b_attach_plan():
    """PLAN-MCP §1.5 step 7: P on hole 1, 2 mm off the plate's top face (z = 6 mm). A plain attach lets none of the
    box's gears already there move; the axial mate is the measured route (the gear's origin at a distance)."""
    hole, top = _attach_locators()
    plan = at.plan_attach("P", "gear1", hole, top, 2.0, document_ref=DOC, box_components=GEARS)
    assert _close(plan.axis, (0.0, 0.0, 1.0)) and _close(plan.origin, (0.0, 0.0, 8.0), 1e-9)
    assert plan.frame.rotation == IDENTITY
    assert [(m.kind, m.a, m.b, m.value_mm) for m in plan.mates] == [
        ("concentric", "gear1:Gear Axis", "ext:h1", 0.0), ("point distance", "gear1:origin", "ext:f1", 2.0)]
    assert plan.params == {"preserveExisting": True, "mayChange": []}
    assert at.check_attached(plan, plan.frame) == []


def test_an_attach_that_meshes_lets_only_its_train_move():
    hole, top = _attach_locators()
    plan = at.plan_attach("P", "gear1", hole, top, 2.0, document_ref=DOC, box_components=GEARS,
                          mesh_train=GEARS[1:])
    assert plan.params == {"preserveExisting": True, "mayChange": GEARS[1:]}
    with pytest.raises(LocatorError, match="never let move"):
        at.plan_attach("P", "gear1", hole, top, 2.0, document_ref=DOC, box_components=GEARS,
                       mesh_train=[_ident("Plate")])
    present = [lc.occurrence_from_data(_occurrence(), DOC)]
    with pytest.raises(LocatorError, match="refuses the whole edit"):
        at.plan_attach("P", "gear1", hole, top, 2.0, document_ref=DOC, box_components=GEARS,
                       mesh_train=GEARS[1:], present=present)


def test_attach_at_no_offset_is_a_coincident_point_and_says_what_is_unproven():
    hole, top = _attach_locators()
    plan = at.plan_attach("P", "gear1", hole, top, 0.0, document_ref=DOC, box_components=[])
    assert [(m.kind, m.a, m.b) for m in plan.mates][1] == ("point", "gear1:origin", "ext:f1")
    assert _close(plan.origin, (0.0, 0.0, 6.0), 1e-9)
    said = " ".join(plan.unproven)
    assert plan.unproven == at.UNPROVEN and "Gear Axis concentric to the user's cylindrical face is unprobed" in said
    assert "planar face is unprobed" in said and "user selected" in said


def test_attach_plans_only_the_measured_axial_route(monkeypatch):
    hole, top = _attach_locators()
    monkeypatch.setattr(at.findings, "AXIAL_MATE_ROUTE", "front plane distance")
    with pytest.raises(LocatorError, match="'front plane distance'; the attach plans only the measured route"):
        at.plan_attach("P", "gear1", hole, top, 2.0, document_ref=DOC, box_components=[])


def test_attach_on_a_turned_plate_matches_layout_frame():
    """The plate turned so its top faces (0, -1, 0), at y = 40 - 6: the gear's frame is layout.frame's for a gear on
    that axis turned 30°, its centre half a face width beyond its origin."""
    rows = (1.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 1.0, 0.0)      # local +Z to assembly -Y
    hole, top = _attach_locators(rows, (5.0, 40.0, -3.0))
    plan = at.plan_attach("W", "gear2", hole, top, 1.5, document_ref=DOC, box_components=[], turn_deg=30.0)
    assert _close(plan.axis, (0.0, -1.0, 0.0))
    assert _close(plan.origin, (5.0, 40.0 - 6.0 - 1.5, -3.0), 1e-9)
    face = 10.0
    placed = geometry.Placed("W", "S", 0.0, 0.0, 0.0, 1, face, 60, 1.0, False, None, axis=plan.axis,
                             centre=tuple(o + a * face / 2 for o, a in zip(plan.origin, plan.axis)))
    expected = layout.frame(placed, math.radians(30.0))
    assert _close(plan.frame.rotation, expected.rotation, 1e-15) and _close(plan.frame.at, expected.at, 1e-9)
    assert plan.params == {"preserveExisting": True, "mayChange": []}


def test_attach_does_not_care_which_way_the_hole_was_read():
    hole, top = _attach_locators(hole=_cyl((0.0, 0.0, 0.002), (0.0, 0.0, -1.0), 0.004))
    plan = at.plan_attach("P", "gear1", hole, top, 2.0, document_ref=DOC, box_components=[])
    assert _close(plan.origin, (0.0, 0.0, 8.0), 1e-9) and _close(plan.axis, (0.0, 0.0, 1.0))


@pytest.mark.parametrize("kwargs, words", [
    (dict(offset_mm=-0.5), "inside the part"),
    (dict(offset_mm=float("nan")), "offsetMm must be"),
    (dict(offset_mm=True), "offsetMm must be"),
    (dict(turn_deg=float("inf")), "turnDeg must be"),
    (dict(bevel=True), "bevel gear"),
    (dict(document_ref=OTHER_DOC), "another assembly"),
])
def test_attach_refusals(kwargs, words):
    hole, top = _attach_locators()
    call = dict(offset_mm=2.0, document_ref=DOC, box_components=[])
    call.update(kwargs)
    offset = call.pop("offset_mm")
    with pytest.raises(LocatorError, match=words):
        at.plan_attach("P", "gear1", hole, top, offset, **call)


def test_attach_refuses_a_hole_not_square_to_the_face_and_swapped_or_repeated_locators():
    tilted = _cyl((0.0, 0.0, 0.0), (0.0, math.sin(math.radians(2)), math.cos(math.radians(2))), 0.004)
    hole, top = _attach_locators(hole=tilted)
    with pytest.raises(LocatorError, match=r"2\.000000° off square"):
        at.plan_attach("P", "gear1", hole, top, 2.0, document_ref=DOC, box_components=[])
    hole, top = _attach_locators()
    with pytest.raises(LocatorError, match="is a plane; a gear is put on a cylinder"):
        at.plan_attach("P", "gear1", top, hole, 2.0, document_ref=DOC, box_components=[])
    with pytest.raises(LocatorError, match="is a cylinder; a gear is held off a planar face"):
        at.plan_attach("P", "gear1", hole, hole, 2.0, document_ref=DOC, box_components=[])
    other_hole = _locator("h1", _cyl((0.02, 0.0, 0.0), (0.0, 0.0, 1.0), 0.004))
    with pytest.raises(LocatorError, match="one locator"):
        at.plan_attach("P", "gear1", other_hole, lc.Locator("h1", top.component, "Plate-1", top.surface,
                                                             top.transform, "Default", path=PLATE_PATH),
                       2.0, document_ref=DOC, box_components=[])
    with pytest.raises(LocatorError, match="not bound"):
        at.plan_attach("P", "gear1", hole, top, 2.0, document_ref=DOC,
                       box_components=[_ident("gear-W", doc=OTHER_DOC)])
    with pytest.raises(LocatorError, match="not bound"):
        at.plan_attach("P", "gear1", hole, top, 2.0, document_ref=DOC, box_components=[],
                       mesh_train=[_ident("gear-W", doc=OTHER_DOC)])


def test_check_attached_finds_a_gear_turned_over_off_axis_or_off_the_face():
    hole, top = _attach_locators()
    plan = at.plan_attach("P", "gear1", hole, top, 2.0, document_ref=DOC, box_components=[])
    spun = layout.Frame((0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0), plan.origin)
    assert at.check_attached(plan, spun) == []                     # free to turn: not checked
    over = layout.Frame(ROT_X180, plan.origin)
    assert "turned over" in at.check_attached(plan, over)[0]
    tilted = layout.Frame(geometry.base_frame(geometry.axis_vector("0, 0.01, 1")), plan.origin)
    assert "not along" in at.check_attached(plan, tilted)[0]
    lifted = layout.Frame(IDENTITY, (0.0, 0.0, 8.01))
    assert "0.010000 mm from" in at.check_attached(plan, lifted)[0]


def test_locators_and_attach_import_nothing_that_talks_to_solidworks():
    """PLAN-MCP §3: the server's modules import no pythoncom or win32com; these not swbuild or swcom either."""
    code = ("import sys\n"
            "from gear_generator.jobs import attach, locators\n"
            "bad = sorted(m for m in sys.modules if m.split('.')[0] in ('pythoncom', 'win32com', 'pywintypes')"
            " or m in ('gear_generator.swcom', 'gear_generator.swbuild'))\n"
            "print(bad); sys.exit(1 if bad else 0)\n")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=os.path.dirname(os.path.dirname(__file__)))
    assert run.returncode == 0, run.stdout + run.stderr


# -- the shapes, held to SW-Agent's own source (690c698) ------------------------------------------------------------

needs_sdk = pytest.mark.skipif(not (SDK / "src" / "SwAgent.Host" / "Jobs").is_dir(),
                               reason="the SW-Agent SDK checkout is not here (GEAR_SWAGENT_SDK)")


def _source(relative: str) -> str:
    return (SDK / relative).read_text(encoding="utf-8-sig")


def _record_fields(text: str, record: str):
    match = re.search(rf"record {record}\((.*?)\)\s*[;{{]", text, re.S)
    assert match, record
    names = []
    for parameter in match.group(1).split(","):
        parameter = parameter.split("=")[0].strip()
        parameter = re.sub(r"\[[^\]]*\]\s*", "", parameter) if parameter.startswith("[") else parameter
        names.append(parameter.split()[-1])
    return tuple(n[0].lower() + n[1:] for n in names)      # JsonSerializerDefaults.Web: camelCase


@needs_sdk
def test_identity_form_is_assembly_object_references():
    text = _source("src/SwAgent.Host/Jobs/AssemblyObjectReference.cs")
    assert '$"assembly-object:{documentRef}:{kind}:{nativeToken}"' in text
    assert "value.Length > 8192" in text and "Convert.ToBase64String(bytes) != native" in text
    assert 'Encode(document, "component", item.Identity)' in text and 'Encode(document, "mate", item.Identity)' in text
    # The reason no face reference is published: the receipt blanks every endpoint's entity.
    assert 'Entity = "", PortableEntity = null' in text


@needs_sdk
def test_record_fields_are_sw_agents():
    snapshot = _source("src/SwAgent.Host/Jobs/AgentAssemblySnapshot.cs")
    assert _record_fields(snapshot, "AssemblyOccurrence") == lc.OCCURRENCE_KEYS
    assert set(_record_fields(snapshot, "AssemblyMate")) == set(lc.MATE_KEYS)
    assert "internal const double DefaultTolerance = 1e-9;" in snapshot
    assert '"component-entity:" + nativeToken' in snapshot
    faces = _source("src/SwAgent.Kit/FaceTypes.cs")
    assert _record_fields(faces, "CylindricalFaceInfo") == lc.CYLINDER_KEYS
    assert _record_fields(faces, "PlanarFaceInfo") == lc.PLANE_KEYS
    assert _record_fields(faces, "FaceSurfaceCount") == lc.OTHER_KEYS
    assert _record_fields(_source("src/SwAgent.Kit/ReadTypes.cs"), "PointMetres") == ("x", "y", "z")
    reader = _source("src/SwAgent.Kit/Internal/KitReader.Faces.cs")
    assert "PlaneSurface = 4001;" in reader and "CylinderSurface = 4002;" in reader
    assert "if (face.FaceInSurfaceSense())\n            normal = Scale(normal, -1);" in reader.replace("\r\n", "\n")


@needs_sdk
def test_params_and_receipt_are_the_live_edits():
    options = _source("src/SwAgent.Host/Jobs/AgentAssemblyEditPreflight.cs")
    for key in lc.PARAM_KEYS:
        assert f'"{key}"' in options
    assert 'AssemblyObjectReference.Decode(identity, resolved.State.DocumentRef, "component")' in options
    # One absent mayChange identity refuses the whole edit (live_edit_params' ``present``).
    assert "params.mayChange contains a component identity absent from the assembly." in options
    act = _source("src/SwAgent.Host/Jobs/AgentWriteAct.Assembly.cs")
    # The older host returns the serialized receipt directly. The newer host adds optional proof to it first.
    serialized = re.search(r'(return|var receipt =)\s+JsonSerializer\.SerializeToNode\(new\s*\{\s*summary = '
                           r'"Ran the live assembly edit and verified saved files\."', act)
    assert serialized, "The verified live assembly edit receipt was not found."
    body, end, after_body = act[serialized.start():].partition("}, Wire)")
    assert end, "The live assembly edit receipt must use the public Wire serialization."
    for key in ("published.Created", "published.Removed", "changed = new { components", "published.Moved",
                "returned =", "unprotected =", "dirtyComponents =", "saveFlagSet =", "occurrences ="):
        assert key in body, key
    assert "equations = published.EquationsChanged, features = published.FeaturesChanged, configurations =" in body
    # Why judge_edit_receipt does not judge moves again: SW-Agent's own check, before any receipt, fails the change
    # on a removal, a change or a move outside the identities it resolved for mayChange.
    guard_start = act.index("if (options.PreserveExisting &&")
    guard = act[guard_start:serialized.start()]
    assert "difference.Moved.Any(motion => !allowedMoves.Contains(motion.Before.Identity))" in guard
    assert "throw new IOException" in guard
    # A failed edit's differences are the "assemblyDifference" finding, written before that check.
    assert act.index('report(new("assemblyDifference", target.Path, JsonSerializer.Serialize(published, Wire)));') \
        < guard_start
    if serialized.group(1) != "return":
        preservation = _source("src/SwAgent.Host/Jobs/AssemblyEquationPreservation.cs")
        assert _record_fields(preservation, "AddedAssemblyEquation") == ("text", "global")
        assert "options.PreserveExisting && difference.EquationsChanged && failure is null" in act[:guard_start]
        assert "out addedEquations)" in act[:guard_start] and "equationBlocker is not null" in guard
        assert re.match(r'!\.AsObject\(\);\s*if \(!options\.ExpectNoNetChange && addedEquations\.Length != 0\)\s*'
                        r'receipt\["addedEquations"\] = JsonSerializer\.SerializeToNode\(addedEquations, Wire\);\s*'
                        r'return receipt;', after_body)
    else:
        assert '"addedEquations"' not in act
    preflight = _source("src/SwAgent.Host/Jobs/AgentWritePreflight.cs")
    assert "Wire = new(JsonSerializerDefaults.Web)" in preflight


@needs_sdk
def test_difference_and_finding_shapes_are_sw_agents():
    snapshot = _source("src/SwAgent.Host/Jobs/AgentAssemblySnapshot.cs")
    assert _record_fields(snapshot, "AssemblyDifference") == lc.DIFFERENCE_KEYS
    assert _record_fields(snapshot, "AssemblyObjectSet") == ("components", "mates")
    assert _record_fields(snapshot, "AssemblyFeatureDifference") == ("before", "after")
    assert _record_fields(_source("src/SwAgent.Core/Ipc/Messages.cs"), "JobFinding") == ("kind", "path", "detail")
    results = _source("src/SwAgent.Bridge/Jobs/JobResults.cs")
    assert '["kind"] = finding.Kind' in results and 'result.WithField("findings", rows)' in results


@needs_sdk
def test_face_readings_carry_kits_provenance():
    """Kit.Read.Faces reads the active configuration and says which (FaceReading's path and configuration)."""
    faces = _source("src/SwAgent.Kit/FaceTypes.cs")
    fields = _record_fields(faces, "FaceGeometryInfo")
    assert fields[:2] == ("path", "configuration")
    assert "The active configuration that was read." in faces and "in part coordinates" in faces


def _sdk_head() -> str:
    try:
        return subprocess.run(["git", "-C", str(SDK), "rev-parse", "HEAD"], capture_output=True, text=True,
                              timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


@needs_sdk
def test_sw_agent_690c698_publishes_no_reader_of_a_selected_face():
    """A dated fact about SW-Agent itself, not a limit on producers: at 690c698 the only reader that returns a
    selected entity's persistent reference is the SPEC/08 debug fixture. A reference from any other producer is
    passed through (test_job_locator_passes_a_supplied_reference_through_unchanged)."""
    if not _sdk_head().startswith("690c698"):
        pytest.skip("the SDK checkout is not at 690c698, which this fact is about")
    baseline = _source("src/SwAgent.Host/Jobs/AssemblyReadBaselineJob.cs")
    assert baseline.lstrip().startswith("#if DEBUG") and "persistentRef" in baseline
    publishers = [p for p in (SDK / "src").rglob("*.cs")
                  if "AssemblyObjectReference.Publish" in p.read_text(encoding="utf-8-sig", errors="replace")]
    assert sorted(p.name for p in publishers) == ["AgentWriteAct.Assembly.cs", "AssemblyRestoringScopes.cs"]
