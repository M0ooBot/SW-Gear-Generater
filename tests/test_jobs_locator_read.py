"""The ``assembly.locators`` read's Python half (jobs/locator_read.py), held to the wire fixture the C# core is also
held to (tests/fixtures/jobs/locators/contract.json; csharp/GearGenerator.Locators.Tests), and to the C# constants as
text (csharp/GearGenerator.Locators/Core). Nothing here runs SolidWorks or the C#."""

import copy
import json
import re
from dataclasses import replace
from pathlib import Path

import pytest

from gear_generator.jobs import locator_read as lr
from gear_generator.jobs import locators as lc
from gear_generator.jobs.assembly_service import AssemblyDocument, AssemblyRecord, AssemblyServiceError, DEV_EXTENSION
from gear_generator.jobs.attach import plan_attach
from gear_generator.jobs.attach_service import attach_request
from gear_generator.jobs.locators import LocatorError

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = json.loads((ROOT / "tests/fixtures/jobs/locators/contract.json").read_text(encoding="utf-8"))
CORE = ROOT / "csharp/GearGenerator.Locators/Core"
DOC = CONTRACT["documentRef"]
DESCRIBED = CONTRACT["described"]


def _selection():
    return lr.parse_locator_read(copy.deepcopy(CONTRACT["results"]["selection"]), CONTRACT["jobs"]["selection"],
                                 described=DESCRIBED)


def _references(result=None):
    data = copy.deepcopy(CONTRACT["results"]["references"]) if result is None else result
    return lr.parse_locator_read(data, CONTRACT["jobs"]["references"], described=DESCRIBED)


def _close(a, b, tol=1e-9):
    return len(a) == len(b) and all(abs(x - y) <= tol for x, y in zip(a, b))


def _attachment():
    selection = _selection()
    axis = lr.locator_from_read("h1", selection.item(1))
    face = lr.locator_from_read("t1", selection.item(2))
    plan = plan_attach("P", "gear1", axis, face, 2, document_ref=DOC, box_components=[])
    document = AssemblyDocument(DOC, DESCRIBED["title"], DESCRIBED["path"])
    return plan, AssemblyRecord(document), dict(DESCRIBED, type=2)


def _attachment_read(plan):
    read = _references()
    top = replace(_selection().item(2), key="t1", identity_match=lr.MATCH_EXACT, entity_match=lr.MATCH_EXACT,
                  requested_reference=(plan.locators[1].component.text, plan.locators[1].reference.text))
    return replace(read, items=(read.item("h1"), top))


def test_attachment_binds_the_live_document_and_declares_only_its_part():
    plan, record, described = _attachment()
    read = _attachment_read(plan)
    # A changed token is still proved equivalent by SolidWorks after a component rename.
    renamed = tuple(replace(item, occurrence=replace(item.occurrence, name="Renamed-1"),
                            identity_match=lr.MATCH_SAME_PERSISTENT_ID)
                    if item.occurrence else item for item in read.items)
    part = r"C:\Work\Pinion.SLDPRT"
    request = attach_request(plan, part, record, described, replace(read, items=renamed), "gj-attach",
                             extension=DEV_EXTENSION)
    wire = request.input()
    assert wire["targets"] == [DOC, part]
    assert wire["activeConfiguration"] == read.configuration
    assert wire["params"] == {"preserveExisting": True, "mayChange": []}
    assert [op["op"] for op in request.job["plan"]["ops"]] == [
        "AddComponent", "Unfix", "Place", "Mate", "Mate", "Rebuild"]
    assert [op["b"] for op in request.job["plan"]["ops"] if op["op"] == "Mate"] == ["ext:h1", "ext:t1"]
    assert request.job["locators"] == [lc.job_locator(locator) for locator in plan.locators]
    fixture = ROOT / "tests/fixtures/jobs/locators/attach.job.json"
    assert request.job == json.loads(fixture.read_text(encoding="utf-8"))


@pytest.mark.parametrize("change, explanation", [
    (lambda item: replace(item, top_level=False), "top-level"),
    (lambda item: replace(item, occurrence=replace(
        item.occurrence, transform=(*item.occurrence.transform[:9], 0.5, *item.occurrence.transform[10:]))), "moved"),
])
def test_attachment_blocks_nested_or_moved_faces_before_a_write(change, explanation):
    plan, record, described = _attachment()
    read = _references()
    read = replace(read, items=(change(read.item("h1")), *read.items[1:]))
    with pytest.raises(AssemblyServiceError, match=explanation):
        attach_request(plan, r"C:\Work\Pinion.SLDPRT", record, described, read, "gj-attach", extension=DEV_EXTENSION)


# -- the job and its route ------------------------------------------------------------------------------------------


def test_the_selection_job_is_the_contracts():
    assert lr.locator_read_job(DOC, request_key="gl-fixture-selection") == CONTRACT["jobs"]["selection"]


def test_the_references_job_is_built_from_locators_this_read_made():
    read = _selection()
    hole = lr.locator_from_read("h1", read.item(1))
    top = lr.locator_from_read("t1", read.item(2))
    rim = lr.edge_locator_from_read("e1", read.item(3))
    job = lr.locator_read_job(DOC, request_key="gl-fixture-references", references=[hole, top, rim])
    assert job == CONTRACT["jobs"]["references"]
    assert [r["kind"] for r in job["references"]] == ["face", "face", "edge"]
    json.dumps(job, allow_nan=False)


def test_a_fresh_request_key_is_made_when_none_is_given():
    job = lr.locator_read_job(DOC)
    assert re.fullmatch(r"gl-[0-9a-f]{32}", job["requestKey"])


@pytest.mark.parametrize("change, words", [
    (lambda locs: locs + locs[:1], "Two locators"),
    (lambda locs: [lc.Locator(**{**locs[0].__dict__, "reference": None})], "has no face reference|No reference"),
    (lambda locs: [lc.Locator(**{**locs[0].__dict__, "reference": lc.entity_reference(
        locs[0].reference.text, locs[0].component, "someone else's reader")})], "finds again only"),
    (lambda locs: [lc.Locator(**{**locs[0].__dict__, "id": f"h{i}"}) for i in range(17)], "at most 16"),
])
def test_a_references_job_refuses_what_it_cannot_find_again(change, words):
    read = _selection()
    locs = [lr.locator_from_read("h1", read.item(1))]
    with pytest.raises(LocatorError, match=words):
        lr.locator_read_job(DOC, references=change(locs))


def test_a_references_job_is_for_the_assembly_its_locators_were_read_in():
    loc = lr.locator_from_read("h1", _selection().item(1))
    with pytest.raises(LocatorError, match="another assembly"):
        lr.locator_read_job("document:fedcba9876543210fedcba9876543210", references=[loc])


def test_the_route_is_a_plain_read_of_one_assembly():
    route = lr.locator_read_route(DESCRIBED["path"])
    sent = route.input(CONTRACT["jobs"]["selection"])
    assert sent["extension"] == "gear-generator" and sent["entry"] == lr.LOCATOR_READ_ENTRY
    assert sent["effects"] == "read-only" and sent["targets"] == [DESCRIBED["path"]]
    for absent in ("newDocument", "writeContract", "recoveryPolicy", "params"):
        assert absent not in sent
    assert lr.locator_read_route("doc:Assem1").targets == ("doc:Assem1",)


def test_the_route_can_name_a_development_extension():
    route = lr.locator_read_route(DESCRIBED["path"], extension="gear-generator-locators")
    assert route.input(CONTRACT["jobs"]["selection"])["extension"] == "gear-generator-locators"


@pytest.mark.parametrize("key, ok", [
    ("gl-" + "x" * 197, True),
    ("gl-" + "x" * 198, False),                 # 201 UTF-16 units
    ("\U0001F600" * 100, True),                 # 200 UTF-16 units, 100 code points
    ("\U0001F600" * 100 + "x", False),          # 201 units: the C# counts UTF-16, not code points
    ("gl-\x85", False),                         # NEL is a control character to .NET's char.IsControl
    ("gl-\x9f", False),
    ("gl-\xa0", True),
    ("gl-\x7f", False),
    ("", False),
])
def test_a_request_key_is_held_to_the_csharps_rule(key, ok):
    if ok:
        assert lr.locator_read_job(DOC, request_key=key)["requestKey"] == key
    else:
        with pytest.raises(LocatorError, match="request key"):
            lr.locator_read_job(DOC, request_key=key)


@pytest.mark.parametrize("text, words", [
    ("component-entity:QR==", "canonical native token"),       # decodes, but does not encode back
    ("component-entity:QQ", "not base64"),
    ("component-entity:", "no native token"),
    ("component-plane:QQ==", "the form this read produces"),
])
def test_a_reference_the_csharp_cannot_decode_is_refused_before_it_refuses_the_whole_job(text, words):
    loc = lr.locator_from_read("h1", _selection().item(1))
    bad = lc.Locator(**{**loc.__dict__, "reference": lc.entity_reference(text, loc.component, loc.reference.producer)})
    with pytest.raises(LocatorError, match=words):
        lr.locator_read_job(DOC, references=[bad])


@pytest.mark.parametrize("target, words", [
    (DOC, "refuses a documentRef as a read target"),
    (r"C:\Work\Plate.SLDPRT", "not an assembly"),
    ("  ", "names its assembly"),
])
def test_the_route_refuses_a_target_sw_agent_would_not_read(target, words):
    with pytest.raises(LocatorError, match=words):
        lr.locator_read_route(target)


# -- the selection read ---------------------------------------------------------------------------------------------


def test_the_selection_read_gives_each_selected_item_in_order():
    read = _selection()
    assert read.read == lr.READ_SELECTION and read.selection_count == 6 and read.active
    assert [i.key for i in read.items] == [1, 2, 3, 4, 5, 6]
    assert [i.kind for i in read.items] == ["face", "face", "edge", "face", "edge", None]
    assert [i.usable for i in read.items] == [True, True, True, False, False, False]
    assert read.item(5).status == lr.STATUS_UNSUPPORTED and "an edge on a line" in read.item(5).refusal
    assert read.item(6).status == lr.STATUS_UNSUPPORTED and "is a vertex" in read.item(6).refusal
    cover = read.item(4)
    assert cover.status == "component" and cover.occurrence.name == "Cover-1"
    assert cover.occurrence.suppression == lc.LIGHTWEIGHT


def test_each_face_is_carried_into_the_assembly_by_its_components_frame():
    read = _selection()
    hole, top = read.item(1).surface, read.item(2).surface
    want = CONTRACT["assembly"]
    assert isinstance(hole, lc.Cylinder) and _close(hole.point, want["hole"]["pointMm"])
    assert _close(hole.axis, want["hole"]["axis"]) and hole.radius == pytest.approx(want["hole"]["radiusMm"])
    assert hole.concave is want["hole"]["concave"]
    assert isinstance(top, lc.Plane) and _close(top.normal, want["top"]["normal"])
    assert top.distance == pytest.approx(want["top"]["distanceMm"])


def test_the_reading_carries_its_provenance_for_locators():
    item = _selection().item(1)
    assert item.reading.path == CONTRACT["results"]["selection"]["items"][0]["partPath"]
    assert item.reading.path == item.occurrence.path and item.reading.configuration == "Default"
    assert item.reading.component == item.occurrence.identity.text
    assert item.reading.coordinates == lc.PART_COORDINATES and item.reading.transform is None
    assert item.route == lr.ROUTE_WALK and item.producer == "gear-generator assembly.locators r3"
    assert item.evidence["matches"] == 1


def test_the_witness_agrees_or_says_why_it_was_not_read():
    read = _selection()
    assert read.item(1).witness == ()
    assert len(read.item(2).witness) == 1 and "invalid plane bounds" in read.item(2).witness[0]


def test_a_witness_that_disagrees_is_reported_and_refuses_nothing():
    data = copy.deepcopy(CONTRACT["results"]["selection"])
    data["items"][0]["assemblyFace"]["axisPointMetres"]["x"] = 0.1001       # 0.1 mm off
    item = lr.parse_locator_read(data, CONTRACT["jobs"]["selection"], described=DESCRIBED).item(1)
    assert item.usable and any("moved 0.100000 mm off the line" in s for s in item.witness)


def test_a_selected_face_that_is_neither_cylinder_nor_plane_is_not_usable():
    data = copy.deepcopy(CONTRACT["results"]["selection"])
    data["items"][0]["face"] = {"surfaceIdentity": 4003, "count": 1}
    data["items"][0]["assemblyFace"] = None
    item = lr.parse_locator_read(data, CONTRACT["jobs"]["selection"], described=DESCRIBED).item(1)
    assert item.ok and not item.usable and "is a cone" in item.refusal
    with pytest.raises(LocatorError, match="is a cone"):
        lr.locator_from_read("h1", item)


def test_the_part_path_is_the_one_the_csharp_measured_in_not_the_components():
    data = copy.deepcopy(CONTRACT["results"]["selection"])
    data["items"][0]["partPath"] = r"C:\Work\Fixture\Plate-Drilled.SLDPRT"
    item = lr.parse_locator_read(data, CONTRACT["jobs"]["selection"], described=DESCRIBED).item(1)
    assert item.ok and not item.usable and "was read from" in item.refusal
    with pytest.raises(LocatorError, match="was read from"):
        lr.locator_from_read("h1", item)


def test_a_face_of_a_nested_component_is_read_but_not_used():
    data = copy.deepcopy(CONTRACT["results"]["selection"])
    data["items"][0]["topLevel"] = False
    item = lr.parse_locator_read(data, CONTRACT["jobs"]["selection"], described=DESCRIBED).item(1)
    assert item.ok and item.surface is not None and item.top_level is False
    assert not item.usable and "inside a sub-assembly" in item.refusal
    with pytest.raises(LocatorError, match="inside a sub-assembly"):
        lr.locator_from_read("h1", item)


def test_a_refused_item_keeps_its_status_and_what_was_read_of_it():
    data = copy.deepcopy(CONTRACT["results"]["selection"])
    data["items"][3].update(status="failed", evidence={"walked": 3, "seconds": 0.1},
                            refusal="SolidWorks failed reading selected item 4 (COMException 0x80004005).")
    item = lr.parse_locator_read(data, CONTRACT["jobs"]["selection"], described=DESCRIBED).item(4)
    assert item.status == lr.STATUS_FAILED and item.evidence == {"walked": 3, "seconds": 0.1}
    assert _references().item("t1").evidence == {"componentStatus": "ok", "resolveStatus": "deleted"}


def test_a_selected_face_becomes_a_job_locator_with_its_reference_unchanged():
    item = _selection().item(1)
    loc = lr.locator_from_read("h1", item)
    entry = lc.job_locator(loc)
    assert entry["reference"] == "component-entity:aG9sZSBmYWNl"
    assert entry["referenceProducer"] == "gear-generator assembly.locators r3"
    assert entry["component"] == item.occurrence.identity.text and entry["path"] == item.occurrence.path
    assert entry["geometry"]["radiusMm"] == pytest.approx(4.0)


# -- the binding of the caller's documentRef ------------------------------------------------------------------------


@pytest.mark.parametrize("described, words", [
    ({**DESCRIBED, "path": r"C:\Work\Other.SLDASM"}, "not of the assembly the documentRef names"),
    ({**DESCRIBED, "documentRef": "document:fedcba9876543210fedcba9876543210"}, "not sw_describe_document's"),
    ({**DESCRIBED, "path": "", "title": "Assem9"}, "not of the assembly the documentRef names"),
    (None, "not sw_describe_document's"),
])
def test_the_read_is_bound_to_the_documentref_only_through_its_description(described, words):
    with pytest.raises(LocatorError, match=words):
        lr.parse_locator_read(copy.deepcopy(CONTRACT["results"]["selection"]), CONTRACT["jobs"]["selection"],
                              described=described)


def test_paths_are_compared_as_windows_compares_them():
    described = {**DESCRIBED, "path": DESCRIBED["path"].upper().replace("\\", "/")}
    assert lr.parse_locator_read(copy.deepcopy(CONTRACT["results"]["selection"]), CONTRACT["jobs"]["selection"],
                                 described=described).items


def test_an_untitled_assembly_is_bound_by_its_title():
    data = copy.deepcopy(CONTRACT["results"]["selection"])
    data["document"].update(path="", title="Assem1")
    read = lr.parse_locator_read(data, CONTRACT["jobs"]["selection"],
                                 described={"documentRef": DOC, "path": "", "title": "Assem1"})
    assert read.title == "Assem1"


# -- strictness -----------------------------------------------------------------------------------------------------


def _mutated(path, value, name="selection"):
    data = copy.deepcopy(CONTRACT["results"][name])
    target = data
    for key in path[:-1]:
        target = target[key]
    if value is KeyError:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return data


@pytest.mark.parametrize("path, value, words", [
    (("extra",), 1, "names extra"),
    (("timing",), KeyError, "lacks timing"),
    (("requestKey",), "gl-other", "another request"),
    (("read",), "references", "another request"),
    (("ok",), False, "not a completed"),
    (("library", "name"), "other-lib", "not gear-generator"),
    (("document", "documentRef"), "document:fedcba9876543210fedcba9876543210", "answers for"),
    (("document", "documentBinding"), "worker", "documentBinding"),
    (("selectionCount",), 5, "one item for each selected"),
    (("items", 0, "index"), 2, "missing or out of order"),
    (("items", 0, "route"), "resolve", "route 'resolve'"),
    (("items", 0, "identityMatch"), "exact", "how its identities matched"),
    (("items", 0, "selectType"), None, "lacks a selection type"),
    (("items", 0, "entity"), " component-entity:QQ==", "surrounding blanks"),
    (("items", 0, "occurrence", "identity"), "Plate-1", "not bound"),
    (("items", 0, "evidence"), [], "evidence is not an object"),
    (("items", 4, "refusal"), KeyError, "lacks refusal"),
    (("items", 4, "evidence"), KeyError, "lacks evidence"),
    (("items", 4, "evidence"), [], "evidence is not an object"),
    (("items", 4, "status"), "Not A Face", "not a word the read writes"),
    (("items", 4, "kind"), "face", "says it is kind 'face', but it was selection type 1"),
    (("items", 5, "kind"), "edge", "says it is kind 'edge', but it was selection type 3"),
    (("items", 0, "kind"), "edge", "names assemblyFace, face"),
    (("items", 0, "kind"), "vertex", "measured as kind 'vertex'"),
    (("items", 2, "kind"), "face", "names adjacentFaces, assemblyEdge, edge"),
    (("items", 2, "face"), {}, "names face"),
    (("items", 2, "adjacentFaces"), [], "not one or two face records"),
    (("items", 2, "adjacentFaces"), [{}, {}, {}], "not one or two face records"),
    (("items", 2, "entity"), "component-entity:QR==", "edge reference"),
    (("items", 0, "status"), "x", "names status"),
    (("items", 0, "partPath"), KeyError, "lacks partPath"),
    (("items", 0, "entity"), "component-entity:QR==", "canonical native token"),
    (("items", 0, "entity"), "component-plane:QQ==", "the form this read produces"),
])
def test_a_result_that_is_not_the_contracts_is_refused(path, value, words):
    with pytest.raises(LocatorError, match=words):
        lr.parse_locator_read(_mutated(path, value), CONTRACT["jobs"]["selection"], described=DESCRIBED)


@pytest.mark.parametrize("path, value, words", [
    (("items", 0, "id"), "t1", "missing or out of order"),
    (("items", 0, "entity"), "component-entity:dG9wIGZhY2U=", "another face reference"),
    (("items", 2, "entity"), "component-entity:aG9sZSBmYWNl", "another edge reference"),
    (("items", 1, "kind"), "edge", "but it was sent as 'face'"),
    (("items", 2, "kind"), "face", "names adjacentFaces, assemblyEdge, edge"),
    (("items", 0, "occurrence", "identity"),
     "assembly-object:" + DOC + ":component:Q292ZXItMSBvY2N1cnJlbmNl", "another component identity"),
    (("items", 0, "entityMatch"), None, "how its identities matched"),
    (("items", 0, "mark"), 0, "carries a selection type"),
    (("selectionCount",), 2, "one item for each reference"),
])
def test_a_references_result_must_answer_the_references_sent(path, value, words):
    with pytest.raises(LocatorError, match=words):
        _references(_mutated(path, value, "references"))


def test_a_refused_read_says_where_it_stopped():
    failure = {"schema": 1, "job": "assembly.locators", "requestKey": "k", "ok": False,
               "library": {"name": "gear-generator", "version": "0.4.0", "assembly": "GearGenerator.Locators"},
               "read": "selection", "stoppedAt": "the target", "failure": "The read's target is not open in SolidWorks.",
               "left": "nothing changed: a read-only job"}
    assert lr.parse_locator_failure(failure) == ("the target", "The read's target is not open in SolidWorks.")
    with pytest.raises(LocatorError):
        lr.parse_locator_failure({**failure, "ok": True})


# -- finding a locator again ----------------------------------------------------------------------------------------


def _hole_locator():
    return lr.locator_from_read("h1", _selection().item(1))


def test_a_locator_found_again_exactly_where_it_was_is_current_with_its_face_checked():
    data = _mutated(("items", 0, "entityMatch"), "exact", "references")
    status = lr.recheck_locator(_hole_locator(), _references(data))
    assert status.state == lc.CURRENT and status.face_checked and status.usable and status.sentence == ""


def test_a_face_reference_solidworks_matched_as_the_same_face_stays_current_and_says_so():
    status = lr.recheck_locator(_hole_locator(), _references())     # the fixture's h1: entityMatch same-persistent-id
    assert status.state == lc.CURRENT and status.face_checked and status.usable
    assert "IsSamePersistentID" in status.sentence


def test_a_component_matched_only_as_the_same_persistent_object_is_unconfirmed():
    data = _mutated(("items", 0, "identityMatch"), "same-persistent-id", "references")
    status = lr.recheck_locator(_hole_locator(), _references(data))
    assert status.state == lc.UNCONFIRMED and not status.usable and "IsSamePersistentID" in status.sentence


def test_a_locator_whose_face_is_gone_is_gone_with_the_reads_sentence():
    top = lr.locator_from_read("t1", _selection().item(2))
    status = lr.recheck_locator(top, _references())
    assert status.state == lc.GONE and "resolves deleted" in status.sentence


@pytest.mark.parametrize("status", sorted(lr.GONE_STATUSES))
def test_what_solidworks_says_is_not_there_is_gone(status):
    top = lr.locator_from_read("t1", _selection().item(2))
    data = _mutated(("items", 1, "status"), status, "references")
    assert lr.recheck_locator(top, _references(data)).state == lc.GONE


@pytest.mark.parametrize("status", ["invalid", "failed", "refused", "not-carried", "unreadable", "status 3"])
def test_a_face_that_only_could_not_be_read_is_not_called_gone(status):
    top = lr.locator_from_read("t1", _selection().item(2))
    data = _mutated(("items", 1, "status"), status, "references")
    judged = lr.recheck_locator(top, _references(data))
    assert judged.state == lc.UNCONFIRMED and not judged.usable and "does not say it is gone" in judged.sentence


def test_a_refused_face_whose_component_moved_or_changed_says_so():
    top = lr.locator_from_read("t1", _selection().item(2))
    data = _mutated(("items", 1, "status"), "refused", "references")
    data["items"][1]["occurrence"]["transform"][9] = 0.1005
    assert lr.recheck_locator(top, _references(data)).state == lc.MOVED
    data = _mutated(("items", 1, "status"), "refused", "references")
    data["items"][1]["occurrence"]["configuration"] = "Drilled"
    assert lr.recheck_locator(top, _references(data)).state == lc.CHANGED
    data = _mutated(("items", 1, "status"), "component", "references")
    data["items"][1]["occurrence"]["suppression"] = lc.LIGHTWEIGHT
    assert lr.recheck_locator(top, _references(data)).state == lc.GONE      # locators.locator_status's own rule


def test_a_component_that_could_not_be_resolved_is_unconfirmed_with_no_component():
    top = lr.locator_from_read("t1", _selection().item(2))
    data = _mutated(("items", 1, "status"), "invalid", "references")
    data["items"][1]["occurrence"] = None
    judged = lr.recheck_locator(top, _references(data))
    assert judged.state == lc.UNCONFIRMED and judged.occurrence is None


def test_a_locator_whose_component_moved_is_refused_saying_how():
    data = _mutated(("items", 0, "occurrence", "transform", 9), 0.1005, "references")
    status = lr.recheck_locator(_hole_locator(), _references(data))
    assert status.state == lc.MOVED and "has moved" in status.sentence


def test_a_locator_whose_hole_changed_in_its_part_is_face_changed():
    data = _mutated(("items", 0, "face", "radiusMetres"), 0.0045, "references")
    status = lr.recheck_locator(_hole_locator(), _references(data))
    assert status.state == lc.FACE_CHANGED and "radius was 4.000000 mm" in status.sentence


def test_a_locator_is_checked_again_by_a_references_read_only():
    with pytest.raises(LocatorError, match="references read"):
        lr.recheck_locator(_hole_locator(), _selection())


# -- circular edges -------------------------------------------------------------------------------------------------


def _rim_locator():
    return lr.edge_locator_from_read("e1", _selection().item(3))


def test_a_selected_circular_edge_is_carried_into_the_assembly_with_its_context():
    item = _selection().item(3)
    want = CONTRACT["assembly"]["rim"]
    rim = item.circle
    assert item.ok and item.usable and item.kind == lr.KIND_EDGE and item.surface is None
    assert item.route == lr.ROUTE_WALK and item.producer == "gear-generator assembly.locators r3"
    assert _close(rim.centre, want["centreMm"]) and _close(rim.axis, want["axis"])
    assert rim.radius == pytest.approx(want["radiusMm"]) and rim.closed is want["closed"]
    assert rim.extent == want["extentDegrees"] and _close(rim.point, rim.centre)
    # CircleParams' axis is -Z, the curve's own sense; the plane it opens on says out is +Z.
    assert _close(rim.opens_on.normal, want["opensOn"]["normal"])
    assert rim.opens_on.distance == pytest.approx(want["opensOn"]["distanceMm"])
    assert _close(rim.wall.point, want["wall"]["pointMm"]) and _close(rim.wall.axis, want["wall"]["axis"])
    assert rim.wall.radius == pytest.approx(want["wall"]["radiusMm"]) and rim.wall.concave is True
    assert item.witness == ()
    assert item.edge_reading.path == item.occurrence.path and item.edge_reading.component == item.occurrence.identity.text
    assert item.edge_reading.coordinates == lc.PART_COORDINATES and len(item.edge_reading.adjacent) == 2


def test_the_rim_and_its_hole_share_one_axis():
    read = _selection()
    parallel, apart = lr.axis_pair(read.item(1).surface, read.item(3).circle)
    assert parallel and apart == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize("index", range(len(CONTRACT["edges"]) - 1))
def test_each_circle_the_csharp_measures_is_read_back(index):
    vector = CONTRACT["edges"][index]
    circle = lr.classify_edge(vector["record"])
    record = vector["record"]
    assert circle.radius == pytest.approx(record["radiusMetres"] * 1000)
    assert circle.closed is record["closed"] and circle.extent == pytest.approx(record["angularExtentDegrees"])
    assert circle.opens_on is None and circle.wall is None


@pytest.mark.parametrize("record, words", [
    ({"curveIdentity": 3001, "count": 1}, "is on a line; an edge is read only when it is a circle"),
    ({"curveIdentity": 3005, "count": 1}, "is on a B-spline curve"),
    ({"curveIdentity": 3999, "count": 1}, "a curve of type 3999"),
    ({"surfaceIdentity": 4001, "count": 1}, "not an edge record this read writes"),
    ({**CONTRACT["edges"][0]["record"], "closed": False}, "does not go with an arc"),
    ({**CONTRACT["edges"][2]["record"], "angularExtentDegrees": 360.0}, "does not go with an arc"),
    ({**CONTRACT["edges"][2]["record"], "angularExtentDegrees": 0.0}, "angular extent 0.0"),
    ({**CONTRACT["edges"][0]["record"], "radiusMetres": 0.0}, "above nought"),
    ({**CONTRACT["edges"][0]["record"], "spare": 1}, "names spare"),
])
def test_an_edge_that_is_not_a_circle_is_refused_by_name(record, words):
    with pytest.raises(LocatorError, match=words):
        lr.classify_edge(record)


def test_a_selected_edge_found_on_another_curve_or_malformed_is_read_but_not_used():
    data = copy.deepcopy(CONTRACT["results"]["selection"])
    data["items"][2]["edge"] = {"curveIdentity": 3003, "count": 1}
    data["items"][2]["assemblyEdge"] = None
    item = lr.parse_locator_read(data, CONTRACT["jobs"]["selection"], described=DESCRIBED).item(3)
    assert item.ok and not item.usable and "is on an ellipse" in item.refusal
    data["items"][2]["edge"] = {"radiusMetres": 0.004}
    item = lr.parse_locator_read(data, CONTRACT["jobs"]["selection"], described=DESCRIBED).item(3)
    assert not item.usable and "lacks centreMetres" in item.refusal
    with pytest.raises(LocatorError, match="lacks centreMetres"):
        lr.edge_locator_from_read("e1", item)


@pytest.mark.parametrize("change, words", [
    (lambda i: i.update(partPath=r"C:\Work\Fixture\Plate-Drilled.SLDPRT"), "was read from"),
    (lambda i: i.update(partConfiguration="Drilled"), "was read in configuration 'Drilled'"),
    (lambda i: i["occurrence"].update(suppression=lc.LIGHTWEIGHT), "is lightweight"),
    (lambda i: i.update(topLevel=False), "inside a sub-assembly"),
])
def test_an_edge_is_held_to_its_provenance_as_a_face_is(change, words):
    data = copy.deepcopy(CONTRACT["results"]["selection"])
    change(data["items"][2])
    item = lr.parse_locator_read(data, CONTRACT["jobs"]["selection"], described=DESCRIBED).item(3)
    assert item.ok and not item.usable and words in item.refusal
    with pytest.raises(LocatorError, match=re.escape(words)):
        lr.edge_locator_from_read("e1", item)


def test_an_edge_reading_must_say_where_it_came_from():
    occurrence = _selection().item(3).occurrence
    record = CONTRACT["edges"][0]["record"]
    with pytest.raises(LocatorError, match="bare edge record"):
        lr.locate_edge(record, occurrence)
    reading = lr.EdgeReading(record, occurrence.path, "Default", component="assembly-object:" + DOC + ":component:QQ==")
    with pytest.raises(LocatorError, match="another component identity"):
        lr.locate_edge(reading, occurrence)
    with pytest.raises(LocatorError, match="also names a component transform"):
        lr.locate_edge(lr.EdgeReading(record, occurrence.path, "Default", transform=tuple(occurrence.transform)),
                       occurrence)
    with pytest.raises(LocatorError, match="does not say which placement"):
        lr.locate_edge(lr.EdgeReading(record, occurrence.path, "Default", coordinates=lc.ASSEMBLY_COORDINATES),
                       occurrence)
    with pytest.raises(LocatorError, match="'sketch' coordinates"):
        lr.locate_edge(lr.EdgeReading(record, occurrence.path, "Default", coordinates="sketch"), occurrence)


def test_an_edge_whose_adjacent_faces_did_not_read_keeps_its_locus_without_context():
    data = copy.deepcopy(CONTRACT["results"]["selection"])
    data["items"][2]["adjacentFaces"] = None
    data["items"][2]["evidence"]["adjacent"] = "SolidWorks gave 0 faces beside the edge, not one or two faces."
    item = lr.parse_locator_read(data, CONTRACT["jobs"]["selection"], described=DESCRIBED).item(3)
    assert item.usable and item.circle.opens_on is None and item.circle.wall is None
    assert "0 faces beside" in item.evidence["adjacent"]


def test_only_a_face_that_holds_the_circle_is_its_context():
    data = copy.deepcopy(CONTRACT["results"]["selection"])
    bottom = CONTRACT["faces"][3]["record"]                       # z = 0: parallel, but the rim is at z = 5
    data["items"][2]["adjacentFaces"] = [bottom, {"surfaceIdentity": 4003, "count": 1}]
    item = lr.parse_locator_read(data, CONTRACT["jobs"]["selection"], described=DESCRIBED).item(3)
    assert item.usable and item.circle.opens_on is None and item.circle.wall is None
    data["items"][2]["adjacentFaces"] = [CONTRACT["faces"][1]["record"]]   # a 3 mm cylinder at the origin
    item = lr.parse_locator_read(data, CONTRACT["jobs"]["selection"], described=DESCRIBED).item(3)
    assert item.circle.wall is None


def test_an_edge_witness_that_disagrees_is_reported_and_refuses_nothing():
    data = copy.deepcopy(CONTRACT["results"]["selection"])
    data["items"][2]["assemblyEdge"]["centreMetres"]["z"] = 0.0051           # 0.1 mm along its axis
    item = lr.parse_locator_read(data, CONTRACT["jobs"]["selection"], described=DESCRIBED).item(3)
    assert item.usable and any("centre has moved 0.100000 mm" in w for w in item.witness)
    data["items"][2]["assemblyEdge"] = None
    data["items"][2]["evidence"]["witness"] = "SolidWorks returned invalid edge middle for the edge."
    item = lr.parse_locator_read(data, CONTRACT["jobs"]["selection"], described=DESCRIBED).item(3)
    assert item.usable and "invalid edge middle" in item.witness[0]


def test_a_face_locator_and_an_edge_locator_are_made_by_their_own_maker():
    read = _selection()
    with pytest.raises(LocatorError, match="is an edge.*no attach job takes one yet"):
        lr.locator_from_read("e1", read.item(3))
    with pytest.raises(LocatorError, match="not an edge"):
        lr.edge_locator_from_read("h1", read.item(1))
    with pytest.raises(LocatorError, match="1 to 64 letters"):
        lr.edge_locator_from_read("e 1", read.item(3))
    rim = _rim_locator()
    assert rim.kind == "circle" and rim.ref == "ext:e1" and rim.path == read.item(3).occurrence.path
    assert rim.reference.text == "component-entity:cmltIGVkZ2U="
    assert rim.reference.producer == "gear-generator assembly.locators r3"


def test_an_edge_locator_is_sent_as_an_edge_and_checked_as_a_face_locator_is():
    rim = _rim_locator()
    assert lr.locator_read_job(DOC, references=[rim])["references"][0]["kind"] == "edge"
    with pytest.raises(LocatorError, match="edge e1 was read in another assembly"):
        lr.locator_read_job("document:fedcba9876543210fedcba9876543210", references=[rim])
    other = lr.EdgeLocator(**{**rim.__dict__, "reference": lc.entity_reference(rim.reference.text, rim.component,
                                                                               "someone else's reader")})
    with pytest.raises(LocatorError, match="edge e1's reference came from"):
        lr.locator_read_job(DOC, references=[other])
    with pytest.raises(LocatorError, match="not a face or edge locator"):
        lr.locator_read_job(DOC, references=["e1"])


def test_an_edge_found_again_exactly_is_current_with_its_circle_checked():
    status = lr.recheck_locator(_rim_locator(), _references())
    assert status.state == lc.CURRENT and status.face_checked and status.usable and status.sentence == ""


@pytest.mark.parametrize("path, value, state, words", [
    (("items", 2, "occurrence", "transform", 9), 0.1005, lc.MOVED, "since The edge e1 of Plate-1 was read"),
    (("items", 2, "edge", "radiusMetres"), 0.0045, lc.FACE_CHANGED, "radius was 4.000000 mm"),
    (("items", 2, "edge", "centreMetres", "z"), 0.0, lc.FACE_CHANGED, "centre has moved 5.000000 mm"),
    (("items", 2, "edge", "axisDirection"), {"x": 1.0, "y": 0.0, "z": 0.0}, lc.FACE_CHANGED, "axis was along"),
    (("items", 2, "edge"), {"curveIdentity": 3001, "count": 1}, lc.FACE_CHANGED, "is on a line"),
    (("items", 2, "partPath"), r"C:\Work\Fixture\Plate-Drilled.SLDPRT", lc.UNCONFIRMED, "could not be tied"),
    (("items", 2, "identityMatch"), "same-persistent-id", lc.UNCONFIRMED, "IsSamePersistentID"),
    (("items", 2, "entityMatch"), "same-persistent-id", lc.CURRENT, "same edge (IsSamePersistentID)"),
])
def test_an_edge_found_again_is_judged_as_it_reads_now(path, value, state, words):
    data = _mutated(path, value, "references")
    if path[2] == "edge":
        data["items"][2]["assemblyEdge"] = None
    status = lr.recheck_locator(_rim_locator(), _references(data))
    assert status.state == state and words in status.sentence


def test_an_edge_whose_plane_flipped_is_changed():
    data = copy.deepcopy(CONTRACT["results"]["references"])
    data["items"][2]["adjacentFaces"][0] = CONTRACT["faces"][3]["record"]       # nothing holds it now: no context
    assert lr.recheck_locator(_rim_locator(), _references(data)).state == lc.UNCONFIRMED
    flipped = copy.deepcopy(CONTRACT["faces"][2]["record"])
    flipped["normal"]["z"], flipped["signedDistanceMetres"] = -1.0, -0.005
    data["items"][2]["adjacentFaces"][0] = flipped
    status = lr.recheck_locator(_rim_locator(), _references(data))
    assert status.state == lc.FACE_CHANGED and "opened on a plane facing (0.000000, 0.000000, 1.000000)" in status.sentence
    wall = copy.deepcopy(CONTRACT["faces"][0]["record"])
    wall["concave"] = False
    data = copy.deepcopy(CONTRACT["results"]["references"])
    data["items"][2]["adjacentFaces"][1] = wall
    status = lr.recheck_locator(_rim_locator(), _references(data))
    assert status.state == lc.FACE_CHANGED and "The edge e1 of Plate-1 rimmed a hole and now rims a shaft" in status.sentence


@pytest.mark.parametrize("status, state", [("not-an-edge", lc.GONE), ("deleted", lc.GONE), ("invalid", lc.UNCONFIRMED),
                                           ("failed", lc.UNCONFIRMED), ("not-carried", lc.UNCONFIRMED)])
def test_an_edge_refused_on_its_way_back_is_gone_only_on_solidworks_word(status, state):
    data = copy.deepcopy(CONTRACT["results"]["references"])
    edge = data["items"][2]
    data["items"][2] = {"id": "e1", "ok": False, "selectType": None, "mark": None, "kind": "edge", "status": status,
                        "refusal": "The reference of e1 resolves in Plate-1's part to something that is not an edge.",
                        "occurrence": edge["occurrence"], "evidence": {"componentStatus": "ok", "resolveStatus": "ok"}}
    judged = lr.recheck_locator(_rim_locator(), _references(data))
    assert judged.state == state
    if state == lc.UNCONFIRMED:
        assert "The edge e1 of Plate-1 could not be checked again" in judged.sentence


def test_a_locator_is_rechecked_against_an_item_of_its_own_kind():
    data = copy.deepcopy(CONTRACT["results"]["references"])
    hole = lr.locator_from_read("e1", _selection().item(1))
    with pytest.raises(LocatorError, match="is an edge, but the locator e1 is a face's"):
        lr.recheck_locator(hole, _references(data))


def test_an_arc_is_the_same_arc_by_its_ends_in_either_order_and_its_extent():
    quarter = lr.classify_edge(CONTRACT["edges"][2]["record"])
    swapped = lr.Circle(**{**quarter.__dict__, "start": quarter.end, "end": quarter.start, "axis": (0.0, 0.0, -1.0)})
    assert lr.circle_mismatches(quarter, swapped) == []
    wider = lr.Circle(**{**quarter.__dict__, "extent": 180.0, "end": (-10.0, 0.0, 0.0)})
    said = " ".join(lr.circle_mismatches(quarter, wider, "The edge e2"))
    assert "spanned 90.000000 degrees and now spans 180.000000" in said and "ends were at" in said
    whole = lr.Circle(**{**quarter.__dict__, "closed": True, "extent": 360.0})
    assert lr.circle_mismatches(quarter, whole, "The edge e2") == ["The edge e2 was read as an arc and is now a whole circle."]
    lifted = lr.Circle(**{**quarter.__dict__, "opens_on": lc.Plane((0.0, 0.0, 1.0), 0.0)})
    moved = lr.Circle(**{**quarter.__dict__, "opens_on": lc.Plane((0.0, 0.0, 1.0), 0.5)})
    assert lr.circle_mismatches(lifted, moved, "The edge e2") == [
        "The plane the edge e2 opens on has moved +0.500000 mm along its normal."]
    assert lr.circle_mismatches(lifted, moved, "The edge e2", context=False) == []


def test_a_face_found_again_on_another_surface_is_changed_not_an_error():
    data = _mutated(("items", 0, "face"), {"surfaceIdentity": 4003, "count": 1}, "references")
    data["items"][0]["assemblyFace"] = None
    status = lr.recheck_locator(_hole_locator(), _references(data))
    assert status.state == lc.FACE_CHANGED and "is a cone" in status.sentence and status.face_checked


@pytest.mark.parametrize("locator", [
    lambda: _rim_locator(), lambda: _hole_locator(), lambda: lr.locator_from_read("t1", _selection().item(2)),
])
def test_recheck_for_a_different_reference_with_the_same_row_id_is_unconfirmed(locator):
    saved = locator()
    saved = replace(saved, reference=replace(saved.reference, text="component-entity:QQ=="))
    status = lr.recheck_locator(saved, _references())
    assert status.state == lc.UNCONFIRMED and not status.usable


@pytest.mark.parametrize("name, pick", [("h1", 1), ("t1", 2)])
@pytest.mark.parametrize("changed", ["document", "component", "producer", "reference-component"])
def test_recheck_matches_the_held_references_full_ownership_before_success_or_deletion(name, pick, changed):
    saved = lr.locator_from_read(name, _selection().item(pick))
    component = saved.component
    if changed == "document":
        component = replace(component, document_ref="document:fedcba9876543210fedcba9876543210")
    elif changed in ("component", "reference-component"):
        component = replace(component, token="QQ==")
    reference = replace(saved.reference, component=component)
    if changed == "producer":
        reference = replace(reference, producer="another-reader")
    saved = replace(saved, component=saved.component if changed == "reference-component" else component,
                    reference=reference)
    assert lr.recheck_locator(saved, _references()).state == lc.UNCONFIRMED


@pytest.mark.parametrize("name,source", [("h1", _hole_locator), ("e1", _rim_locator)])
def test_a_reference_recheck_of_a_nested_component_preserves_its_refusal(name, source):
    data = copy.deepcopy(CONTRACT["results"]["references"])
    next(item for item in data["items"] if item["id"] == name)["topLevel"] = False
    read = _references(data)
    judged = lr.recheck_locator(source(), read)
    assert judged.state == lc.UNCONFIRMED and judged.sentence == read.item(name).refusal


def test_an_edge_with_previously_measured_but_now_unreadable_adjacent_faces_is_unconfirmed():
    data = _mutated(("items", 2, "adjacentFaces"), None, "references")
    status = lr.recheck_locator(_rim_locator(), _references(data))
    assert status.state == lc.UNCONFIRMED and "adjacent face" in status.sentence


def test_complementary_semicircles_and_reversed_parameterizations():
    arc = replace(lr.classify_edge(CONTRACT["edges"][2]["record"]), extent=180, end=(-10.0, 0, 0))
    other = replace(arc, positive_sweep=False)
    assert lr.circle_mismatches(arc, other)
    assert not lr.circle_mismatches(arc, replace(other, axis=(0, 0, -1)))
    assert not lr.circle_mismatches(arc, replace(other, start=arc.end, end=arc.start))
    assert lr.circle_mismatches(arc, replace(other, start=arc.end, end=arc.start, axis=(0, 0, -1)))


def test_old_closed_circle_record_is_still_readable_and_old_open_arc_needs_a_new_read():
    closed, arc = (dict(CONTRACT["edges"][i]["record"]) for i in (0, 2))
    del closed["positiveSweep"], arc["positiveSweep"]
    assert lr.classify_edge(closed).closed
    with pytest.raises(LocatorError, match="sweep sense"):
        lr.classify_edge(arc)


# -- held to the C# as text -----------------------------------------------------------------------------------------


def _const(name, text):
    match = re.search(rf"\bconst (?:string|int|double) {name} = (.+?);", text)
    assert match, name
    return json.loads(match.group(1)) if match.group(1).startswith('"') else float(match.group(1).replace("_", ""))


def test_python_and_the_csharp_wire_agree():
    wire = (CORE / "LocatorWire.cs").read_text(encoding="utf-8")
    pairs = {"Entry": lr.LOCATOR_READ_ENTRY, "LibraryName": lr.LIBRARY_NAME, "LibraryVersion": lr.LIBRARY_VERSION,
             "ReadSelection": lr.READ_SELECTION, "ReadReferences": lr.READ_REFERENCES, "IdentityPrefix":
             lc.IDENTITY_PREFIX, "EntityPrefix": lc.ENTITY_PREFIX, "RouteCorresponding": lr.ROUTE_CORRESPONDING,
             "RouteWalk": lr.ROUTE_WALK, "RouteResolve": lr.ROUTE_RESOLVE, "MatchExact": lr.MATCH_EXACT,
             "MatchSamePersistentId": lr.MATCH_SAME_PERSISTENT_ID, "BindingCaller": lr.BINDING_CALLER,
             "MaxPicks": lr.MAX_PICKS, "MaxReferences": lr.MAX_REFERENCES, "Schema": lr.SCHEMA,
             "MaxIdentityLength": lc.MAX_IDENTITY_LENGTH, "KindFace": lr.KIND_FACE, "KindEdge": lr.KIND_EDGE}
    for name, value in pairs.items():
        assert _const(name, wire) == value, name
    assert lc.LOCATOR_ID.pattern == "[A-Za-z0-9_-]{1,64}" and _const("MaxIdLength", wire) == 64


def test_the_walk_limits_are_the_desktop_paths():
    from gear_generator import swbuild, swcom
    wire = (CORE / "LocatorWire.cs").read_text(encoding="utf-8")
    assert _const("WalkCandidates", wire) == lr.WALK_CANDIDATES == swbuild.CARRY_WALK_CANDIDATES
    assert _const("WalkSeconds", wire) == lr.WALK_SECONDS == swbuild.CARRY_WALK_SECONDS
    assert _const("WalkRelative", wire) == lr.WALK_RELATIVE == swcom._WALK_RELATIVE


def test_the_refusal_statuses_are_the_csharps():
    wire = (CORE / "LocatorWire.cs").read_text(encoding="utf-8")
    written = dict(re.findall(r'\bconst string Status(\w+) = "([^"]+)";', wire))
    python = {name: value for name, value in vars(lr).items() if name.startswith("STATUS_")}
    assert sorted(written.values()) == sorted(python.values())
    assert lr.GONE_STATUSES < set(python.values())
    reader = (CORE.parent / "SolidWorks/LocatorReader.cs").read_text(encoding="utf-8")
    assert not re.search(r'Refused\([^;]*?, "[a-z-]+",', reader), "a status written as a literal, not LocatorWire's"


def test_python_reads_exactly_the_fields_the_csharp_writes():
    readings = (CORE / "Readings.cs").read_text(encoding="utf-8")

    def keys(method):
        body = readings[readings.index(f" {method}("):]
        body = body[:body.index("};")]
        return tuple(re.findall(r'\["(\w+)"\]', body))

    assert keys("Item") == lr.ITEM_KEYS and keys("Refused") == lr.REFUSED_KEYS     # after [keyName], the item's key
    assert keys("EdgeItem") == lr.EDGE_ITEM_KEYS
    assert keys("Result") == lr.RESULT_KEYS + ("totalMs",)        # the last is timing's own field
    assert keys("Document") == lr.DOCUMENT_KEYS
    assert keys("Failure") == lr.FAILURE_KEYS
    assert keys("Occurrence") == lc.OCCURRENCE_KEYS
    faces = (CORE / "FaceRecords.cs").read_text(encoding="utf-8")
    plane = faces[faces.index(" Plane("):faces.index(" Cylinder(")]
    cylinder = faces[faces.index(" Cylinder("):faces.index(" Other(")]
    assert tuple(re.findall(r'\["(\w+)"\] =', plane)) == lc.PLANE_KEYS
    assert tuple(re.findall(r'\["(\w+)"\] =', cylinder)) == lc.CYLINDER_KEYS
    edges = (CORE / "EdgeRecords.cs").read_text(encoding="utf-8")
    circle = edges[edges.index(" Circle("):edges.index(" Other(")]
    other = edges[edges.index(" Other("):edges.index(" CurveWord(")]
    assert tuple(re.findall(r'\["(\w+)"\] =', circle)) == lr.CIRCLE_KEYS
    assert tuple(re.findall(r'\["(\w+)"\] =', other)) == lr.OTHER_EDGE_KEYS


def test_the_curve_names_are_the_csharps():
    edges = (CORE / "EdgeRecords.cs").read_text(encoding="utf-8")
    start = edges.index(" CurveWord(")
    words = edges[start:edges.index(" OnCircleTolerance(", start)]
    written = {int(n): w for n, w in re.findall(r'(\d{4}) => "([^"]+)"', words)}
    written.update({3001: "a line", 3002: "a circle"})          # LineCurve, CircleCurve by name
    assert written == lr.CURVE_NAMES
