"""The ``assembly.locators`` read: the Python half of ``csharp/GearGenerator.Locators`` (docs/PLAN-MCP.md §1.2
``gear_selection``, §1 *What a row is known by*, §2.3 ``locators``; phase M3).

A worker extension job of this repository's library, sent through SW-Agent's generic read-only extension route
(``runExtensionJob`` with ``effects: "read-only"`` and one explicit target), so no new SW-Agent operation is needed.
It reads, without changing anything, either the faces and circular edges the user has selected in an open assembly
(:data:`READ_SELECTION`) or ones an earlier read returned, found again by their references (:data:`READ_REFERENCES`).
Per item it returns the component as SW-Agent's snapshot publishes it, the entity's opaque reference, its record in its
part's coordinates (a face's ``Kit.Read.Faces``-shaped record; an edge's circle, this read's own record since Kit has
no edge reader, with the faces either side of it), the part configuration it was measured in, and evidence of how the
entity was tied to its part.

This module writes the job (:func:`locator_read_job`), the route (:func:`locator_read_route`), and reads the result
strictly (:func:`parse_locator_read`) into the types :mod:`.locators` already judges with: an
:class:`~.locators.Occurrence`, a :class:`~.locators.FaceReading` with its provenance (the component's file, the
configuration the part was measured in, the identity it was read through), and the reference with its producer
(:func:`locator_from_read` → :func:`~.locators.make_locator`). Finding a locator again is
:func:`recheck_locator` → :func:`~.locators.locator_status` with the fresh reading. Pure: no SolidWorks, no transport.

**Circular edges.** :mod:`.locators` holds a face as a cylinder or a plane and nothing else, and it is outside this
module's change. So an edge has its own types here, built the same way and checked by the same rules: an
:class:`EdgeReading` (the record with its provenance and the faces beside it), a :class:`Circle` in the assembly in mm
(centre, axis line, radius, whole circle or arc, and its context: the plane it opens on with that plane's outward
normal, and the cylinder it rims, concave for a hole), an :class:`EdgeLocator` (:func:`edge_locator_from_read`), found
again by the same references read and judged by :func:`recheck_locator`. The component half of that judgement is
:func:`~.locators.locator_status`'s own. What an edge locator cannot be yet is a mate target: ``locators.job_locator``
and ``attach.py`` take a face :class:`~.locators.Locator` only, so :func:`locator_from_read` refuses an edge by name.

**What is stable, and what is private.** The identity text ``assembly-object:<documentRef>:component:<token>`` is what
SW-Agent publishes and takes back; its token, and the face reference's, are SolidWorks' private persistence bytes
(``GetPersistReference3``) in base64. Nothing here decodes, builds, or compares them as proof of sameness: two
different byte strings can name one object, which only ``IsSamePersistentID`` in the issuing document can say. The C#
says when it relied on that (``identityMatch`` / ``entityMatch``: ``exact`` or ``same-persistent-id``) and echoes the
caller's text, so the row keeps the text it had.

**The documentRef is the caller's.** SW-Agent's documentRef registry is internal to its host, and a read-only job is
targeted by path or ``doc:<title>`` only (``SnippetRequest.ValidateTarget`` refuses a ``document:`` target). The job
carries the documentRef ``sw_describe_document`` gave; the read echoes it as ``documentBinding: "caller"``; and
:func:`parse_locator_read` requires that description's path (or, untitled, its title) to be the document the worker
read. That is the binding's only check, and it is said so.

**Not yet run on SolidWorks.** The routes are measured ones (W9d's r3 and its acceptance for faces and for a circular
edge; the SDK snapshot's identity read), but this read's use of them, from a selection, has not been run, and the
edge's ends, middle and adjacent faces are read by members no probe has run in C#; see the C# project's README,
*Limits*.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from ..store import same_path
from . import locators as lc
from .locators import LocatorError

# csharp/GearGenerator.Locators/Core/LocatorWire.cs; tests/test_jobs_locator_read.py holds these to that file.
LOCATOR_READ_ENTRY = "assembly.locators"
LIBRARY_NAME = "gear-generator"
LIBRARY_VERSION = "0.4.0"
SCHEMA = 1
READ_SELECTION = "selection"
READ_REFERENCES = "references"
KIND_FACE = "face"               # an item's or a reference's kind (LocatorWire.KindFace)
KIND_EDGE = "edge"               # ... an edge, measured only when its curve is a circle (LocatorWire.KindEdge)
KINDS = (KIND_FACE, KIND_EDGE)
MAX_PICKS = 16
MAX_REFERENCES = 16
ROUTE_CORRESPONDING = "r1"       # the part extension's GetCorrespondingEntity2, carried back IsSame
ROUTE_WALK = "r3"                # W9d's walk (findings.PERSIST_REFERENCE_ROUTE_FOR_FACES)
ROUTE_RESOLVE = "resolve"        # found again by GetObjectByPersistReference3 (a references read)
MATCH_EXACT = "exact"
MATCH_SAME_PERSISTENT_ID = "same-persistent-id"
BINDING_CALLER = "caller"
MAX_IDENTITY_LENGTH = lc.MAX_IDENTITY_LENGTH
WALK_CANDIDATES = 200            # swbuild.CARRY_WALK_CANDIDATES: part faces carried per pick, at most
WALK_SECONDS = 20.0              # swbuild.CARRY_WALK_SECONDS: seconds walked per pick, at most
WALK_RELATIVE = 1e-6             # swcom._WALK_RELATIVE: the area (or circle radius) prefilter, relative

# A refused item's status (LocatorWire.Status*). SolidWorks itself said the face or its component is not there:
STATUS_DELETED = "deleted"                  # GetObjectByPersistReference3: swPersistReferencedObject_Deleted
STATUS_SUPPRESSED = "suppressed"            # ... _Suppressed
STATUS_NOT_A_COMPONENT = "not-a-component"  # a face of the assembly's own, or an identity that names no component
STATUS_NOT_A_FACE = "not-a-face"            # a face reference that names something that is not a face
STATUS_NOT_AN_EDGE = "not-an-edge"          # an edge reference that names something that is not an edge
STATUS_MISMATCH = "mismatch"                # resolved Ok, to another object (IsSamePersistentID)
# ... or it could not be read, which says nothing about whether it is there:
STATUS_INVALID = "invalid"                  # ... _Invalid: SolidWorks could not interpret the token here
STATUS_UNREADABLE = "unreadable"            # the selection said face or edge and SolidWorks did not hand it over
STATUS_UNSUPPORTED = "unsupported"          # a selection that is not a face or a circular edge (named in the sentence)
STATUS_COMPONENT = "component"              # the component cannot stand for its part (locators.occurrence_refusal)
STATUS_REFUSED = "refused"                  # a rule of the read (its part, its walk, its reference)
STATUS_FAILED = "failed"                    # SolidWorks threw on this item; a lost SolidWorks fails the read instead
STATUS_NOT_CARRIED = "not-carried"          # resolved in its part, carried into no assembly face
#: The statuses by which SolidWorks itself says a locator's face or component is not there:
#: :func:`recheck_locator` calls those :data:`~.locators.GONE`, and every other refusal not proven gone.
GONE_STATUSES = frozenset({STATUS_DELETED, STATUS_SUPPRESSED, STATUS_NOT_A_COMPONENT, STATUS_NOT_A_FACE,
                           STATUS_NOT_AN_EDGE, STATUS_MISMATCH})

#: What a reference from this read is said to come from (:class:`~.locators.EntityReference`'s producer), with the
#: route that tied the face to its part after it.
PRODUCER = f"{LIBRARY_NAME} {LOCATOR_READ_ENTRY}"

RESULT_KEYS = ("schema", "job", "requestKey", "ok", "library", "read", "document", "selectionCount", "items",
               "timing")
DOCUMENT_KEYS = ("documentRef", "documentBinding", "title", "path", "configuration", "active")
# Core/Readings.cs Item (a face), EdgeItem and Refused, after the item's key ("index" or "id").
ITEM_KEYS = ("ok", "selectType", "mark", "kind", "occurrence", "topLevel", "partPath", "partConfiguration", "entity",
             "route", "identityMatch", "entityMatch", "face", "assemblyFace", "evidence")
EDGE_ITEM_KEYS = ("ok", "selectType", "mark", "kind", "occurrence", "topLevel", "partPath", "partConfiguration",
                  "entity", "route", "identityMatch", "entityMatch", "edge", "assemblyEdge", "adjacentFaces", "evidence")
REFUSED_KEYS = ("ok", "selectType", "mark", "kind", "status", "refusal", "occurrence", "evidence")
# swSelectType_e: the selection types read as a face (swSelFACES) and an edge (swSelEDGES), Readings.KindOf.
SELECT_KINDS = {2: KIND_FACE, 1: KIND_EDGE}

# Core/EdgeRecords.cs: a circular edge's record and the count of an edge on another curve. Not a Kit record (Kit has
# no edge reader at SW-Agent 690c698); metres, unit directions, {x, y, z} points, in Kit's manner.
CIRCLE_KEYS = ("radiusMetres", "centreMetres", "axisDirection", "closed", "angularExtentDegrees", "startMetres",
               "endMetres", "positiveSweep")
OTHER_EDGE_KEYS = ("curveIdentity", "count")
# swCurveTypes_e, ICurve.Identity, as SolidWorks 2024's interop declares it (EdgeRecords.CurveWord).
CURVE_NAMES = {3001: "a line", 3002: "a circle", 3003: "an ellipse", 3004: "an intersection curve",
               3005: "a B-spline curve", 3006: "a surface-parameter curve", 3008: "a constant-parameter curve",
               3009: "a trimmed curve"}
#: Two readings of one arc agree on its extent to this, degrees (each is atan2 of SolidWorks' points: ~1e-12 rad).
EXTENT_TOLERANCE_DEGREES = 1e-6
FAILURE_KEYS = ("schema", "job", "requestKey", "ok", "library", "read", "stoppedAt", "failure", "left")

_STATUS = re.compile(r"[a-z]+(?:-[a-z]+)*|status -?[0-9]{1,11}")


# -- the job and its route ------------------------------------------------------------------------------------------


def new_locator_request_key() -> str:
    """A fresh request key: ``gl-`` and 32 hex digits."""
    return "gl-" + uuid.uuid4().hex


def _check_request_key(key: object) -> str:
    """``key`` when the C# (``LocatorJob.Parse``) takes it: 1 to 200 UTF-16 code units, none a control character as
    .NET's ``char.IsControl`` says (U+0000 to U+001F and U+007F to U+009F)."""
    if not isinstance(key, str) or not key:
        raise LocatorError("A request key is 1 to 200 characters of one line.")
    units = len(key.encode("utf-16-le", "surrogatepass")) // 2
    if units > 200 or any(ord(c) <= 0x1F or 0x7F <= ord(c) <= 0x9F for c in key):
        raise LocatorError("A request key is 1 to 200 characters of one line.")
    return key


def _check_entity_text(text: str, what: str) -> str:
    """``text`` when the C# can decode it (``Identities.DecodeEntity``): ``component-entity:`` and a non-empty canonical
    base64 token, at most 8,192 characters. Checked before sending, because one reference the C# cannot decode
    refuses the whole job, not one item."""
    if not text.startswith(lc.ENTITY_PREFIX) or len(text) > MAX_IDENTITY_LENGTH:
        raise LocatorError(f"{what} is not \"{lc.ENTITY_PREFIX}\" and its part's token, the form this read produces.")
    lc._canonical_token(text[len(lc.ENTITY_PREFIX):], what)
    return text


def locator_read_job(document_ref: str, *, request_key: Optional[str] = None,
                     references: Sequence[Union[lc.Locator, "EdgeLocator"]] = ()) -> Dict[str, Any]:
    """The ``assembly.locators`` job for the assembly ``document_ref`` (``sw_describe_document``'s): a selection read
    when ``references`` is empty, else a references read of those locators' faces (a :class:`~.locators.Locator`)
    and circular edges (an :class:`EdgeLocator`), each sent with its kind, so a reference that resolves to the other
    kind is refused by name.

    A locator is found again only by a reference this read produced (its producer starts :data:`PRODUCER`): another
    producer's text is opaque here and its form is not this read's to resolve."""
    lc.check_document_ref(document_ref)
    key = _check_request_key(request_key if request_key is not None else new_locator_request_key())
    job: Dict[str, Any] = {"schema": SCHEMA, "job": LOCATOR_READ_ENTRY, "requestKey": key,
                           "library": {"name": LIBRARY_NAME, "minVersion": LIBRARY_VERSION},
                           "documentRef": document_ref}
    if not references:
        job["read"] = READ_SELECTION
        return job
    if len(references) > MAX_REFERENCES:
        raise LocatorError(f"A references read finds at most {MAX_REFERENCES} faces and edges; {len(references)} were "
                           "given.")
    items: List[Dict[str, str]] = []
    seen = set()
    for locator in references:
        if isinstance(locator, EdgeLocator):
            kind, noun = KIND_EDGE, "edge"
        elif isinstance(locator, lc.Locator):
            kind, noun = KIND_FACE, "face"
        else:
            raise LocatorError(f"{locator!r} is not a face or edge locator.")
        if locator.id in seen:
            raise LocatorError(f"Two locators are both {locator.id!r}.")
        seen.add(locator.id)
        if locator.component.document_ref != document_ref:
            raise LocatorError(f"The {noun} {locator.id} was read in another assembly "
                               f"({locator.component.document_ref}), not {document_ref}.")
        if locator.reference is None:
            raise LocatorError(lc.NO_ENTITY_REFERENCE.format(what=f"the {noun} {locator.id} of "
                                                                  f"{locator.component_name}"))
        if not _ours(locator.reference.producer):
            raise LocatorError(f"The {noun} {locator.id}'s reference came from {locator.reference.producer!r}; the "
                               f"{LOCATOR_READ_ENTRY} read finds again only the references it produced.")
        if locator.reference.component != locator.component:
            raise LocatorError(f"The {noun} reference of {locator.id} belongs to another component than its "
                               "locator's.")
        _check_entity_text(locator.reference.text, f"The {noun} reference of {locator.id}")
        items.append({"id": locator.id, "component": locator.component.text, "entity": locator.reference.text,
                      "kind": kind})
    job["read"] = READ_REFERENCES
    job["references"] = items
    return job


def _ours(producer: str) -> bool:
    return producer == PRODUCER or producer.startswith(PRODUCER + " ")


def locator_read_route(target: str, *, purpose: Optional[str] = None, extension: Optional[str] = None):
    """The ``runExtensionJob`` route of the read (:class:`~.service.ExtensionRoute`): read-only, one target, no new
    document, no write contract. ``target`` is the assembly as SW-Agent's verified read names a target: its path, or
    ``doc:<title>`` while it is untitled. A ``document:`` reference is refused here, as SW-Agent refuses it as a
    read target. ``extension`` is the extension id when the entry is staged as its own development extension (the
    C# README, *Wiring it in*); by default the gear generator's own."""
    from .service import DEFAULT_EXTENSION, ExtensionRoute
    if not isinstance(target, str) or not target.strip():
        raise LocatorError("The read names its assembly: a path, or doc:<title> while it is untitled.")
    if target.startswith("document:"):
        raise LocatorError("A read-only job is targeted by the assembly's path, or doc:<title> while it is untitled; "
                           "SW-Agent refuses a documentRef as a read target. The documentRef goes in the job.")
    if not target.lower().startswith("doc:") and not target.lower().endswith(".sldasm"):
        raise LocatorError(f"{target!r} is not an assembly: a locator is a face or edge of a component in one.")
    return ExtensionRoute(entry=LOCATOR_READ_ENTRY, extension=extension or DEFAULT_EXTENSION,
                          purpose=purpose or "Read the faces and circular edges a gear will be attached by "
                                             "(gear_selection).",
                          summary=["Reads the selected faces and circular edges of the target assembly, or finds "
                                   "them again by reference.", "Changes nothing: no selection, rebuild, open, or save."],
                          effects="read-only", new_document=None, targets=(target,), write_contract=None,
                          recovery_policy=None)


# -- circular edges -------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Circle:
    """A circular edge (a whole circle, or an arc of one) in one frame, mm: its ``centre``, the unit ``axis`` of its
    plane (CircleParams' own; its sense is the curve's parameterisation and means nothing, as a cylinder's axis
    sense means nothing), its ``radius``, whether it is ``closed`` (a whole circle), its angular ``extent`` in degrees
    (360 when closed), and its two ends (``start``, ``end``; one point when closed).

    Its context, from the faces either side of the edge (``IEdge.GetTwoAdjacentFaces2``), when they read: ``opens_on``
    is the planar face the circle lies in, whose outward normal says which side of the circle is out; ``wall`` is the
    cylinder it rims, coaxial and of its radius, ``concave`` for a hole. Either is None when no adjacent face is that,
    or the faces were not read; the evidence says which."""

    centre: lc.Vec3
    axis: lc.Vec3
    radius: float
    closed: bool
    extent: float
    start: lc.Vec3
    end: lc.Vec3
    opens_on: Optional[lc.Plane] = None
    wall: Optional[lc.Cylinder] = None
    # From start through the measured interior point to end, relative to axis. A full circle has no sweep sense.
    positive_sweep: Optional[bool] = None

    @property
    def point(self) -> lc.Vec3:
        """A point on its axis (the centre), so an axis pair reads it as it reads a cylinder's."""
        return self.centre


@dataclass(frozen=True)
class EdgeReading:
    """One edge record with where it came from, as :class:`~.locators.FaceReading` is for a face: ``record`` is an
    edge record (metres), ``adjacent`` the face records of the faces either side of it, in the same coordinates (None
    when they were not read), and ``path``, ``configuration``, ``coordinates``, ``transform`` and ``component`` what
    they are for a face reading."""

    record: Mapping[str, Any]
    path: str
    configuration: str
    adjacent: Optional[Tuple[Mapping[str, Any], ...]] = None
    coordinates: str = lc.PART_COORDINATES
    transform: Optional[Tuple[float, ...]] = None
    component: Optional[str] = None


def classify_edge(record: object, what: str = "The edge") -> Circle:
    """One edge record (``EdgeRecords.Circle``), in its own coordinates and in mm, with no context. An edge on another
    curve (``EdgeRecords.Other``) is refused naming the curve; a record of no known shape as not one this read
    writes."""
    if isinstance(record, Mapping) and set(record) == set(OTHER_EDGE_KEYS):
        identity = record["curveIdentity"]
        name = CURVE_NAMES.get(identity, f"a curve of type {identity!r}") \
            if isinstance(identity, int) and not isinstance(identity, bool) else "an unnamed curve"
        raise LocatorError(f"{what} is on {name}; an edge is read only when it is a circle or an arc of one.")
    if not isinstance(record, Mapping) or "radiusMetres" not in record:
        raise LocatorError(f"{what} is not an edge record this read writes (a circle, or a count of another curve).")
    # Earlier readers omitted sweep sense. Their whole circles still identify a unique locus.
    data = lc._strict(record, CIRCLE_KEYS[:-1], f"{what}'s circle record", optional=("positiveSweep",))
    radius = lc._number(data["radiusMetres"], f"{what}'s radius")
    if radius <= 0:
        raise LocatorError(f"{what}'s radius is {radius!r} m, and a circle's is above nought.")
    closed = bool(lc._flag(data["closed"], f"{what}'s closed"))
    extent = lc._number(data["angularExtentDegrees"], f"{what}'s angular extent")
    if not 0 < extent <= 360 or closed != (extent == 360):
        raise LocatorError(f"{what}'s angular extent {extent!r} degrees does not go with "
                           f"{'a whole circle' if closed else 'an arc'}.")
    sweep = data.get("positiveSweep")
    if (closed and sweep is not None) or (not closed and not isinstance(sweep, bool)):
        raise LocatorError(f"{what}'s arc sweep sense is unavailable or inconsistent with its closure; read it again.")

    def mm(key: str, name: str) -> lc.Vec3:
        v = lc._vector(data[key], f"{what}'s {name}")
        return (v[0] * lc.MM_PER_METRE, v[1] * lc.MM_PER_METRE, v[2] * lc.MM_PER_METRE)

    return Circle(centre=mm("centreMetres", "centre"),
                  axis=lc._unit(lc._vector(data["axisDirection"], f"{what}'s axis"), f"{what}'s axis"),
                  radius=radius * lc.MM_PER_METRE, closed=closed, extent=extent, start=mm("startMetres", "start"),
                  end=mm("endMetres", "end"), positive_sweep=sweep)


def _edge_context(circle: Circle, adjacent: Sequence[Mapping[str, Any]], what: str) -> Circle:
    """``circle`` with its context from the faces beside it, all in one frame: the one plane that holds the circle
    (normal along its axis, the centre on it) and the one cylinder it rims (axis along its axis through the centre,
    its radius), each to :data:`~.locators.LENGTH_TOLERANCE_MM` and :data:`~.locators.DIRECTION_TOLERANCE`. A face of
    another surface is no context; a record of no known shape refuses the reading."""
    planes: List[lc.Plane] = []
    walls: List[lc.Cylinder] = []
    for index, record in enumerate(adjacent, start=1):
        if isinstance(record, Mapping) and set(record) == set(lc.OTHER_KEYS):
            continue
        surface = lc.classify_face(record, f"{what}'s adjacent face {index}")
        if lc._norm(lc._cross(surface.normal if isinstance(surface, lc.Plane) else surface.axis, circle.axis)) \
                > lc.DIRECTION_TOLERANCE:
            continue
        if isinstance(surface, lc.Plane):
            if abs(lc._dot(surface.normal, circle.centre) - surface.distance) <= lc.LENGTH_TOLERANCE_MM:
                planes.append(surface)
        elif lc._norm(lc._cross(lc._sub(circle.centre, surface.point), surface.axis)) <= lc.LENGTH_TOLERANCE_MM \
                and abs(surface.radius - circle.radius) <= lc.LENGTH_TOLERANCE_MM:
            walls.append(surface)
    return Circle(**{**circle.__dict__, "opens_on": planes[0] if len(planes) == 1 else None,
                     "wall": walls[0] if len(walls) == 1 else None})


def _carry_circle(circle: Circle, frame) -> Circle:
    """``circle`` in its part's coordinates (mm), with its context, in the assembly's frame by the component's."""
    return Circle(centre=lc._carry(frame, circle.centre), axis=lc._unit(lc._rotate(frame, circle.axis), "The axis"),
                  radius=circle.radius, closed=circle.closed, extent=circle.extent, positive_sweep=circle.positive_sweep,
                  start=lc._carry(frame, circle.start), end=lc._carry(frame, circle.end),
                  opens_on=None if circle.opens_on is None else lc.to_assembly(circle.opens_on, frame),
                  wall=None if circle.wall is None else lc.to_assembly(circle.wall, frame))


def _check_provenance(reading: object, occurrence: lc.Occurrence, what: str, kind: type) -> None:
    """:func:`~.locators.locate_reading`'s provenance rules, held word for word for an edge reading: the component can
    stand for its part, the reading is of its file, in the configuration it shows, through its identity, in the
    part's coordinates with no transform or the assembly's with the component's transform now."""
    if not isinstance(reading, kind):
        raise LocatorError(f"{what} came as a bare edge record, with no file, configuration or coordinates to say "
                           "what it was read from; it cannot be tied to the component.")
    refusal = lc.occurrence_refusal(occurrence)
    if refusal:
        raise LocatorError(refusal)
    name = occurrence.name
    path = lc._text(reading.path, f"{what}'s path")
    if not same_path(path, occurrence.path):
        raise LocatorError(f"{what} was read from {path!r}, but {name} is an occurrence of {occurrence.path!r}.")
    configuration = lc._text(reading.configuration, f"{what}'s configuration")
    if configuration != occurrence.configuration:
        raise LocatorError(f"{what} was read in configuration {configuration!r}, but {name} shows "
                           f"{occurrence.configuration!r}; an edge reader that reads the part's active configuration "
                           "read other geometry than the component's. Read it in the component's configuration.")
    if reading.component is not None and reading.component != occurrence.identity.text:
        raise LocatorError(f"{what} was read through another component identity than {name}'s; Python compares "
                           "identities as text only, so read the component and its edge in one read.")
    if reading.coordinates == lc.PART_COORDINATES:
        if reading.transform is not None:
            raise LocatorError(f"{what} is in its part's coordinates and also names a component transform, so which "
                               "frame its numbers are in is not clear.")
    elif reading.coordinates == lc.ASSEMBLY_COORDINATES:
        if reading.transform is None:
            raise LocatorError(f"{what} is in the assembly's frame but does not say which placement of {name} it was "
                               "carried with, so a move since cannot be seen.")
        if not lc.transforms_equal(tuple(reading.transform), occurrence.transform):
            raise LocatorError(f"{what} was carried into the assembly with {name} placed elsewhere than it stands in "
                               f"this read ({lc.motion_words(tuple(reading.transform), occurrence.transform, name)}); "
                               "read them together.")
    else:
        raise LocatorError(f"{what} is in {reading.coordinates!r} coordinates; an edge is read in its part's "
                           "('part') or the assembly's ('assembly').")


def locate_edge(reading: object, occurrence: lc.Occurrence, what: str = "The edge") -> Circle:
    """``reading``'s edge (an :class:`EdgeReading`), of ``occurrence``, in the assembly's frame in mm, with its
    context. Refused as :func:`~.locators.locate_reading` refuses a face reading, and an edge that is not a circle by
    name (:func:`classify_edge`)."""
    _check_provenance(reading, occurrence, what, EdgeReading)
    circle = classify_edge(reading.record, what)
    if reading.adjacent is not None:
        circle = _edge_context(circle, reading.adjacent, what)
    return _carry_circle(circle, occurrence.frame) if reading.coordinates == lc.PART_COORDINATES else circle


def _ends(c: Circle) -> Tuple[lc.Vec3, lc.Vec3]:
    return c.start, c.end


def circle_mismatches(expected: Circle, found: Circle, what: str = "The edge", context: bool = True) -> List[str]:
    """Every way ``found`` is not the edge ``expected`` was, as sentences; empty when it is the same edge to
    :data:`~.locators.LENGTH_TOLERANCE_MM`, :data:`~.locators.DIRECTION_TOLERANCE` and
    :data:`EXTENT_TOLERANCE_DEGREES`. A circle is a locus: the same radius, its axis the same line (either sense) and
    its centre the same point; an arc also the same extent and the same two ends (either order). With ``context``, a
    plane it opens on that both readings have must face the same way (its outward sense counts, as for a face) at
    the same distance, and a cylinder it rims that both have must still be a hole, or a shaft; context only one
    reading has says nothing either way. (A wall's axis and radius are the circle's own, so the locus checks them.)"""
    out: List[str] = []
    if abs(expected.radius - found.radius) > lc.LENGTH_TOLERANCE_MM:
        out.append(f"{what}'s radius was {expected.radius:.6f} mm and is now {found.radius:.6f} mm.")
    if lc._norm(lc._cross(expected.axis, found.axis)) > lc.DIRECTION_TOLERANCE:
        out.append(f"{what}'s axis was along {lc._mm(expected.axis)} and is now along {lc._mm(found.axis)}.")
    off = lc._norm(lc._sub(found.centre, expected.centre))
    if off > lc.LENGTH_TOLERANCE_MM:
        out.append(f"{what}'s centre has moved {off:.6f} mm, from {lc._mm(expected.centre)} to "
                   f"{lc._mm(found.centre)} mm.")
    if expected.closed != found.closed:
        out.append(f"{what} was read as {'a whole circle' if expected.closed else 'an arc'} and is now "
                   f"{'a whole circle' if found.closed else 'an arc'}.")
    elif not expected.closed:
        if abs(expected.extent - found.extent) > EXTENT_TOLERANCE_DEGREES:
            out.append(f"{what} spanned {expected.extent:.6f} degrees and now spans {found.extent:.6f}.")
        a, b = _ends(expected)
        c, d = _ends(found)
        same = max(lc._norm(lc._sub(a, c)), lc._norm(lc._sub(b, d)))
        swapped = max(lc._norm(lc._sub(a, d)), lc._norm(lc._sub(b, c)))
        if min(same, swapped) > lc.LENGTH_TOLERANCE_MM:
            out.append(f"{what}'s ends were at {lc._mm(a)} and {lc._mm(b)} mm and are now at {lc._mm(c)} and "
                       f"{lc._mm(d)} mm.")
        elif expected.positive_sweep is None or found.positive_sweep is None:
            out.append(f"{what}'s sweep through the interior of the arc could not be compared.")
        else:
            # Reversing either the axis or the endpoint order reverses the sign of the same arc's sweep.
            aligned = (expected.positive_sweep == found.positive_sweep) == (lc._dot(expected.axis, found.axis) > 0)
            if (same if aligned else swapped) > lc.LENGTH_TOLERANCE_MM:
                out.append(f"{what} now sweeps through the other side of the circle between its ends.")
    if context and expected.opens_on is not None and found.opens_on is not None:
        was, now = expected.opens_on, found.opens_on
        if lc._norm(lc._sub(was.normal, now.normal)) > lc.DIRECTION_TOLERANCE:
            out.append(f"{what} opened on a plane facing {lc._mm(was.normal)} and now opens on one facing "
                       f"{lc._mm(now.normal)}.")
        elif abs(was.distance - now.distance) > lc.LENGTH_TOLERANCE_MM:
            out.append(f"The plane {what[0].lower()}{what[1:]} opens on has moved {now.distance - was.distance:+.6f} "
                       "mm along its normal.")
    if context and expected.wall is not None and found.wall is not None and expected.wall.concave != found.wall.concave:
        out.append(f"{what} rimmed {'a hole' if expected.wall.concave else 'a shaft'} and now rims "
                   f"{'a hole' if found.wall.concave else 'a shaft'}.")
    return out


def axis_pair(a: Union[lc.Cylinder, Circle], b: Union[lc.Cylinder, Circle]) -> Tuple[bool, Optional[float]]:
    """For two axes in one frame, each a cylinder's or a circle's (``gear_selection``'s report, PLAN-MCP §1.2):
    whether they are parallel, and if so how far apart, mm (:func:`~.locators.cylinder_pair`'s rule)."""
    return lc.cylinder_pair(a, b)  # type: ignore[arg-type]  - reads .axis and .point only, which a Circle has


@dataclass(frozen=True)
class EdgeLocator:
    """One of the user's circular edges, as a :class:`~.locators.Locator` is one of their faces: the component by
    identity, the circle (with its context) as it was in the assembly when read, the component's raw transform, file
    and configuration then, and the edge's reference with its producer. Its component is judged by
    :func:`~.locators.locator_status`'s own rules (:func:`edge_locator_status`)."""

    id: str
    component: lc.ObjectIdentity
    component_name: str
    circle: Circle
    transform: Tuple[float, ...]
    configuration: str
    reference: lc.EntityReference
    path: str

    @property
    def kind(self) -> str:
        return "circle"

    @property
    def ref(self) -> str:
        return f"ext:{self.id}"


def _component_status(locator: EdgeLocator, document_ref: str, occurrences: Sequence[lc.Occurrence]) -> lc.LocatorStatus:
    """:func:`~.locators.locator_status` on the edge locator's component (it reads only the fields a face locator and
    an edge locator share), its sentences naming the edge, not a face."""
    judged = lc.locator_status(locator, document_ref, occurrences)  # type: ignore[arg-type]
    face, edge = f"face {locator.id} of {locator.component_name}", f"edge {locator.id} of {locator.component_name}"
    return lc.LocatorStatus(judged.state, judged.sentence.replace(face, edge), judged.occurrence, judged.face_checked)


def edge_locator_status(locator: EdgeLocator, document_ref: str, occurrences: Sequence[lc.Occurrence],
                        found: Optional[Circle] = None) -> lc.LocatorStatus:
    """Whether ``locator`` still names what it was read as: its component by :func:`~.locators.locator_status`'s
    rules, then, given ``found`` (the edge as its reference resolves now, in the assembly), whether it is still the
    circle it was (:func:`circle_mismatches`); one that differs is :data:`~.locators.FACE_CHANGED`, the edge changed
    inside its part."""
    judged = _component_status(locator, document_ref, occurrences)
    if judged.state != lc.CURRENT or found is None:
        return judged
    what = f"The edge {locator.id} of {locator.component_name}"
    problems = circle_mismatches(locator.circle, found, what)
    if problems:
        return lc.LocatorStatus(lc.FACE_CHANGED, " ".join(problems) + f" {judged.occurrence.name} itself has not "
                                "moved, so the edge was changed inside its part; read it again.", judged.occurrence,
                                face_checked=True)
    if ((locator.circle.opens_on is not None and found.opens_on is None) or
            (locator.circle.wall is not None and found.wall is None)):
        return lc.LocatorStatus(lc.UNCONFIRMED, f"{what}'s adjacent face context could not be confirmed; read the "
                                "edge again.", judged.occurrence)
    return lc.LocatorStatus(lc.CURRENT, "", judged.occurrence, face_checked=True)


# -- the result -----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class FaceRead:
    """One item of the read: a selected face or edge (``key`` its 1-based place in the selection) or a reference
    found again (``key`` the locator id). ``kind`` is :data:`KIND_FACE` or :data:`KIND_EDGE` (None for a selected
    item of another kind, which is refused).

    ``ok`` is the C#'s verdict; :attr:`usable` also needs a face to be a cylinder or a plane, and an edge a circle,
    Python can carry into the assembly, of a top-level component (``refusal`` says why not). A refused item's
    ``status`` is one of the ``STATUS_*`` words (:data:`GONE_STATUSES` are SolidWorks saying it is not there) and its
    ``evidence`` what was read of it before it stopped. For a face, ``reading`` is the face with its provenance in the
    part's coordinates and ``surface`` it in the assembly, mm; for an edge, ``edge_reading`` and ``circle``.
    ``witness`` is every way SolidWorks' own reading of the assembly-context face or edge disagrees (empty when it
    agrees), or the one sentence why it was not read; it is evidence, never a refusal, since in which frame SolidWorks
    gives an assembly-context entity's geometry has not been measured."""

    key: Union[int, str]
    ok: bool
    select_type: Optional[int] = None
    mark: Optional[int] = None
    status: str = ""
    refusal: str = ""
    occurrence: Optional[lc.Occurrence] = None
    top_level: Optional[bool] = None
    part_configuration: str = ""
    entity: str = ""
    route: str = ""
    identity_match: Optional[str] = None
    entity_match: Optional[str] = None
    reading: Optional[lc.FaceReading] = None
    surface: Optional[lc.Surface] = None
    witness: Tuple[str, ...] = ()
    evidence: Mapping[str, Any] = field(default_factory=dict)
    kind: Optional[str] = KIND_FACE
    edge_reading: Optional[EdgeReading] = None
    circle: Optional[Circle] = None
    requested_reference: Optional[Tuple[str, str]] = None

    @property
    def usable(self) -> bool:
        located = self.surface if self.kind == KIND_FACE else self.circle if self.kind == KIND_EDGE else None
        return self.ok and located is not None and self.top_level is True

    @property
    def producer(self) -> str:
        return f"{PRODUCER} {self.route}"


@dataclass(frozen=True)
class LocatorRead:
    """The read: the document as the worker read it, bound to the caller's documentRef, and its items."""

    document_ref: str
    read: str
    title: str
    path: str
    configuration: str
    active: bool
    selection_count: Optional[int]
    items: Tuple[FaceRead, ...]

    def item(self, key: Union[int, str]) -> FaceRead:
        for entry in self.items:
            if entry.key == key:
                return entry
        raise LocatorError(f"The read has no item {key!r}.")


def _int(value: object, what: str, nullable: bool = False) -> Optional[int]:
    if value is None and nullable:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise LocatorError(f"{what} is not a whole number.")
    return value


def _job_fields(job: Mapping[str, Any]) -> Tuple[str, str, str, List[Mapping[str, Any]]]:
    if not isinstance(job, Mapping) or job.get("job") != LOCATOR_READ_ENTRY:
        raise LocatorError(f"The job given is not an {LOCATOR_READ_ENTRY} job.")
    document_ref = lc.check_document_ref(job.get("documentRef"))
    read = job.get("read")
    if read not in (READ_SELECTION, READ_REFERENCES):
        raise LocatorError(f"The job's read is {read!r}.")
    references = list(job.get("references") or ()) if read == READ_REFERENCES else []
    return document_ref, read, lc._text(job.get("requestKey"), "The job's requestKey"), references


def _check_binding(document: Mapping[str, Any], document_ref: str, described: Mapping[str, Any]) -> None:
    """The caller's documentRef against the document the worker read, by ``sw_describe_document``'s description."""
    if document["documentRef"] != document_ref:
        raise LocatorError(f"The read answers for {document['documentRef']!r}, not the job's {document_ref}.")
    if document["documentBinding"] != BINDING_CALLER:
        raise LocatorError(f"The read's documentBinding is {document['documentBinding']!r}; this read only echoes "
                           f"the caller's documentRef ({BINDING_CALLER!r}).")
    if not isinstance(described, Mapping) or described.get("documentRef") != document_ref:
        raise LocatorError("The description given for the read's target is not sw_describe_document's for "
                           f"{document_ref}, so the read cannot be bound to that documentRef.")
    path = described.get("path") or ""
    title = described.get("title") or ""
    if not isinstance(path, str) or not isinstance(title, str):
        raise LocatorError("The description of the target has no path or title as text.")
    if path:
        if not same_path(path, document["path"]):
            raise LocatorError(f"The worker read {document['path']!r}, but {document_ref} is {path!r}; the read is "
                               "not of the assembly the documentRef names.")
    elif document["path"] or title != document["title"]:
        raise LocatorError(f"The worker read {document['title']!r}, but the untitled {document_ref} is {title!r}; "
                           "the read is not of the assembly the documentRef names.")


def parse_locator_read(result: object, job: Mapping[str, Any], *, described: Mapping[str, Any]) -> LocatorRead:
    """The read's result (what the entry passed to ``SetResult``; the transport reads a cut result from its
    ``fullResultPath`` first), strictly: every field the C# writes, no other, each of its type; the request key,
    read and documentRef the job's; the target the one ``described`` (``sw_describe_document``'s result for the
    documentRef) names; a selection read's items its selection in order, a references read's the job's ids in order,
    each echoing the job's component identity and face reference. Raises :class:`~.locators.LocatorError`."""
    document_ref, read, request_key, references = _job_fields(job)
    data = lc._strict(result, RESULT_KEYS, "The locator read's result")
    if data["schema"] != SCHEMA or data["job"] != LOCATOR_READ_ENTRY or data["ok"] is not True:
        raise LocatorError("The result is not a completed assembly.locators read.")
    if data["requestKey"] != request_key or data["read"] != read:
        raise LocatorError("The result answers another request than the job given.")
    library = lc._strict(data["library"], ("name", "version", "assembly"), "The result's library")
    if library["name"] != LIBRARY_NAME:
        raise LocatorError(f"The result is from {library['name']!r}, not {LIBRARY_NAME}.")
    document = lc._strict(data["document"], DOCUMENT_KEYS, "The result's document")
    for key in ("title", "path", "configuration"):
        lc._text(document[key], f"The read document's {key}")
    _check_binding(document, document_ref, described)
    items_data = data["items"]
    if not isinstance(items_data, list):
        raise LocatorError("The result's items are not a list.")
    count = _int(data["selectionCount"], "The selection count", nullable=True)
    items: List[FaceRead] = []
    if read == READ_SELECTION:
        if count is None or count != len(items_data) or count > MAX_PICKS:
            raise LocatorError("The selection read does not give one item for each selected item.")
        for index, item in enumerate(items_data, start=1):
            items.append(_item(item, "index", index, document_ref, read, None))
    else:
        if count is not None or len(items_data) != len(references):
            raise LocatorError("The references read does not give one item for each reference sent.")
        for item, sent in zip(items_data, references):
            items.append(_item(item, "id", sent["id"], document_ref, read, sent))
    return LocatorRead(document_ref=document_ref, read=read, title=document["title"], path=document["path"],
                       configuration=document["configuration"],
                       active=bool(lc._flag(document["active"], "The read document's active")),
                       selection_count=count, items=tuple(items))


def _item(data: object, key_name: str, key: Union[int, str], document_ref: str, read: str,
          sent: Optional[Mapping[str, Any]]) -> FaceRead:
    if not isinstance(data, Mapping) or data.get(key_name) != key:
        raise LocatorError(f"The read's item {key!r} is missing or out of order.")
    what = f"Item {key}"
    ok = lc._flag(data.get("ok"), f"{what}'s ok")
    kind = data.get("kind")
    if ok and kind not in KINDS:
        raise LocatorError(f"{what} was measured as kind {kind!r}; the read measures a {KIND_FACE!r} or an "
                           f"{KIND_EDGE!r}.")
    keys = (key_name,) + ((ITEM_KEYS if kind == KIND_FACE else EDGE_ITEM_KEYS) if ok else REFUSED_KEYS)
    data = lc._strict(data, keys, f"{what} of the read")
    select_type = _int(data["selectType"], f"{what}'s selection type", nullable=True)
    mark = _int(data["mark"], f"{what}'s mark", nullable=True)
    if read == READ_SELECTION and (select_type is None or mark is None):
        raise LocatorError(f"{what} lacks a selection type and mark.")
    if read == READ_REFERENCES and (select_type is not None or mark is not None):
        raise LocatorError(f"{what} carries a selection type and mark, which a references read has not.")
    expected_kind = SELECT_KINDS.get(select_type) if read == READ_SELECTION else sent.get("kind")
    if kind != expected_kind:
        raise LocatorError(f"{what} says it is kind {kind!r}, but it was "
                           + (f"selection type {select_type}" if read == READ_SELECTION else f"sent as {expected_kind!r}")
                           + ".")
    occurrence = None if data["occurrence"] is None else lc.occurrence_from_data(data["occurrence"], document_ref)
    if sent is not None and occurrence is not None and occurrence.identity.text != sent["component"]:
        raise LocatorError(f"{what} came back under another component identity than the one sent.")
    evidence = data["evidence"]
    requested = (sent["component"], sent["entity"]) if sent is not None else None
    if not ok:
        status = lc._text(data["status"], f"{what}'s status")
        if not _STATUS.fullmatch(status):
            raise LocatorError(f"{what}'s status {status!r} is not a word the read writes.")
        if evidence is not None and not isinstance(evidence, Mapping):
            raise LocatorError(f"{what}'s evidence is not an object.")
        return FaceRead(key=key, ok=False, select_type=select_type, mark=mark, status=status,
                        refusal=lc._text(data["refusal"], f"{what}'s refusal"), occurrence=occurrence,
                        evidence=dict(evidence or {}), kind=kind, requested_reference=requested)
    if occurrence is None:
        raise LocatorError(f"{what} was read with no component.")
    route = data["route"]
    if route not in ((ROUTE_CORRESPONDING, ROUTE_WALK) if read == READ_SELECTION else (ROUTE_RESOLVE,)):
        raise LocatorError(f"{what} names route {route!r}, which a {read} read does not take.")
    matches = (data["identityMatch"], data["entityMatch"])
    if read == READ_SELECTION and matches != (None, None) or read == READ_REFERENCES and \
            any(m not in (MATCH_EXACT, MATCH_SAME_PERSISTENT_ID) for m in matches):
        raise LocatorError(f"{what} says how its identities matched in a way a {read} read does not.")
    entity = lc.entity_reference(data["entity"], occurrence.identity, f"{PRODUCER} {route}").text
    _check_entity_text(entity, f"{what}'s {kind} reference")
    if sent is not None and entity != sent["entity"]:
        raise LocatorError(f"{what} came back under another {kind} reference than the one sent.")
    part_path = lc._text(data["partPath"], f"{what}'s part path")
    part_configuration = lc._text(data["partConfiguration"], f"{what}'s part configuration")
    if not isinstance(evidence, Mapping):
        raise LocatorError(f"{what}'s evidence is not an object.")
    top_level = lc._flag(data["topLevel"], f"{what}'s topLevel")
    nested = (f"{occurrence.name} is inside a sub-assembly. Whether SW-Agent's live assembly edit takes a nested "
              f"component's {kind} as a mate target has not been checked, so a gear is attached only to a {kind} "
              "of a top-level component.")
    common = dict(key=key, ok=True, select_type=select_type, mark=mark, occurrence=occurrence, top_level=top_level,
                  part_configuration=part_configuration, entity=entity, route=route, identity_match=matches[0],
                  entity_match=matches[1], evidence=dict(evidence), kind=kind, requested_reference=requested)
    if kind == KIND_EDGE:
        adjacent = data["adjacentFaces"]
        if adjacent is not None and (not isinstance(adjacent, list) or not 1 <= len(adjacent) <= 2
                                     or not all(isinstance(f, Mapping) for f in adjacent)):
            raise LocatorError(f"{what}'s adjacent faces are not one or two face records.")
        edge_reading = EdgeReading(data["edge"], part_path, part_configuration,
                                   None if adjacent is None else tuple(adjacent), component=occurrence.identity.text)
        edge_what = f"The edge {key} of {occurrence.name}"
        circle: Optional[Circle] = None
        refusal = ""
        try:
            circle = locate_edge(edge_reading, occurrence, edge_what)
        except LocatorError as error:
            refusal = str(error)
        if circle is not None and not top_level:
            refusal = nested
        witness = _edge_witness(data["assemblyEdge"], evidence, occurrence, part_configuration, circle, edge_what)
        return FaceRead(refusal=refusal, witness=witness, edge_reading=edge_reading, circle=circle, **common)
    # The part document the C# measured in, as it read it (not the component's path copied), so locate_reading's
    # provenance check compares two readings.
    reading = lc.FaceReading(data["face"], part_path, part_configuration, component=occurrence.identity.text)
    face_what = f"The face {key} of {occurrence.name}"
    surface: Optional[lc.Surface] = None
    refusal = ""
    try:
        surface = lc.locate_reading(reading, occurrence, face_what)
    except LocatorError as error:
        refusal = str(error)
    if surface is not None and not top_level:
        refusal = nested
    witness = _witness(data["assemblyFace"], evidence, occurrence, part_configuration, surface, face_what)
    return FaceRead(refusal=refusal, reading=reading, surface=surface, witness=witness, **common)


def _witness(record: object, evidence: Mapping[str, Any], occurrence: lc.Occurrence, configuration: str,
             surface: Optional[lc.Surface], what: str) -> Tuple[str, ...]:
    if record is None:
        said = evidence.get("witness")
        return (f"SolidWorks' own reading of {what[4:]} in the assembly was not taken: {said}",) if said else ()
    if surface is None:
        return ()
    reading = lc.FaceReading(record, occurrence.path, configuration, lc.ASSEMBLY_COORDINATES,
                             tuple(occurrence.transform or ()), occurrence.identity.text)
    try:
        direct = lc.locate_reading(reading, occurrence, f"SolidWorks' own reading of {what[4:]}")
    except LocatorError as error:
        return (str(error),)
    return tuple(lc.geometry_mismatches(surface, direct, f"SolidWorks' own reading of {what[4:]}"))


def _edge_witness(record: object, evidence: Mapping[str, Any], occurrence: lc.Occurrence, configuration: str,
                  circle: Optional[Circle], what: str) -> Tuple[str, ...]:
    """:func:`_witness` for an edge: SolidWorks' own reading of the assembly-context edge against the circle carried
    by the component's frame, its locus only (the context is read on the part-level edge alone)."""
    if record is None:
        said = evidence.get("witness")
        return (f"SolidWorks' own reading of {what[4:]} in the assembly was not taken: {said}",) if said else ()
    if circle is None:
        return ()
    reading = EdgeReading(record, occurrence.path, configuration, None, lc.ASSEMBLY_COORDINATES,
                          tuple(occurrence.transform or ()), occurrence.identity.text)
    try:
        direct = locate_edge(reading, occurrence, f"SolidWorks' own reading of {what[4:]}")
    except LocatorError as error:
        return (str(error),)
    return tuple(circle_mismatches(circle, direct, f"SolidWorks' own reading of {what[4:]}", context=False))


def parse_locator_failure(data: object) -> Tuple[str, str]:
    """A refused read's structured failure (the job-failure exception's result): where it stopped and why."""
    data = lc._strict(data, FAILURE_KEYS, "The locator read's failure")
    if data["job"] != LOCATOR_READ_ENTRY or data["ok"] is not False:
        raise LocatorError("The failure is not an assembly.locators read's.")
    return lc._text(data["stoppedAt"], "Where the read stopped"), lc._text(data["failure"], "The read's failure")


# -- from an item to a locator, and back -----------------------------------------------------------------------------


def locator_from_read(locator_id: str, item: FaceRead) -> lc.Locator:
    """A locator for a usable face item: its component, the face as read with its provenance, and its reference with
    this read (and the route) as producer. An edge item is refused by name: :class:`~.locators.Locator` holds a face,
    and :func:`edge_locator_from_read` makes an edge's."""
    if item.kind == KIND_EDGE:
        raise LocatorError(f"Item {item.key} of the read is an edge. A face locator (locators.Locator, the one "
                           "locators.job_locator and the attach plan take) holds a cylinder or a plane; an edge's is "
                           "edge_locator_from_read's, and no attach job takes one yet.")
    if not item.usable or item.occurrence is None or item.reading is None:
        raise LocatorError(item.refusal or f"Item {item.key} of the read is not a face a gear can be attached by.")
    return lc.make_locator(locator_id, item.occurrence, item.reading, item.entity, item.producer)


def edge_locator_from_read(locator_id: str, item: FaceRead) -> EdgeLocator:
    """A locator for a usable circular-edge item: its component, the circle (and its context) as read, in the
    assembly, the component's frame, file and configuration, and its reference with this read (and the route) as
    producer. Refused for a face item, and for an edge that is not usable, by the item's own sentence."""
    if not isinstance(locator_id, str) or not lc.LOCATOR_ID.fullmatch(locator_id):
        raise LocatorError(f"A locator's id is 1 to 64 letters, digits, '-' and '_', as a mate names it "
                           f"(ext:<id>); {locator_id!r} is not.")
    if item.kind != KIND_EDGE:
        raise LocatorError(f"Item {item.key} of the read is not an edge; locator_from_read makes a face's locator.")
    if not item.usable or item.occurrence is None or item.circle is None:
        raise LocatorError(item.refusal or f"Item {item.key} of the read is not a circular edge a gear can be "
                                           "attached by.")
    occurrence = item.occurrence
    return EdgeLocator(id=locator_id, component=occurrence.identity, component_name=occurrence.name,
                       circle=item.circle, transform=tuple(occurrence.transform or ()),
                       configuration=occurrence.configuration,
                       reference=lc.entity_reference(item.entity, occurrence.identity, item.producer),
                       path=occurrence.path)


def recheck_locator(locator: Union[lc.Locator, EdgeLocator], read: LocatorRead, *,
                    allow_equivalent_component: bool = False) -> lc.LocatorStatus:
    """Whether ``locator`` (a face's or a circular edge's) still holds, by a references read that included it.

    A refused item is :data:`~.locators.GONE` only when SolidWorks itself said the entity or its component is not
    there (:data:`GONE_STATUSES`: deleted, suppressed, resolved to no component, to something not of its kind, or to
    another object). Otherwise, when the component was read, :func:`~.locators.locator_status` judges it (moved,
    another file or configuration, suppressed or lightweight); and when that finds nothing wrong, or no component was
    read, the locator is :data:`~.locators.UNCONFIRMED`: its entity could not be checked (SolidWorks threw on it, its
    token was invalid here, its part is not in the component's configuration), which says nothing about whether it
    is there.

    An entity found again is judged with its geometry as it reads now: a face by :func:`~.locators.locator_status`
    with the fresh reading, an edge by :func:`edge_locator_status` with the fresh circle. One that resolved and is no
    longer a cylinder, plane or circle is :data:`~.locators.FACE_CHANGED`; one whose reading could not be tied to the
    component (another part file than the component's) is UNCONFIRMED. The C# echoes the identity text sent, so a
    :data:`~.locators.CURRENT` there is held to ``identityMatch``: one SolidWorks matched only by
    ``IsSamePersistentID`` (its token text has changed) is :data:`~.locators.UNCONFIRMED`, since CURRENT means the
    exact identity and later receipts are compared by text. A reference matched by ``IsSamePersistentID`` stays
    CURRENT, with a sentence saying so: its text is opaque, SolidWorks resolved it Ok to the same entity, and the
    entity was measured again."""
    if read.read != READ_REFERENCES:
        raise LocatorError("A locator is checked again by a references read, not by the selection.")
    edge = isinstance(locator, EdgeLocator)
    noun = KIND_EDGE if edge else KIND_FACE
    item = read.item(locator.id)
    if item.kind != noun:
        raise LocatorError(f"Item {locator.id} of the read is {'an' if item.kind == KIND_EDGE else 'a'} {item.kind}, "
                           f"but the locator {locator.id} is {'an' if edge else 'a'} {noun}'s.")
    what = f"The {noun} {locator.id} of {locator.component_name}"
    reference = locator.reference
    if (read.document_ref != locator.component.document_ref or reference is None
            or reference.component != locator.component or not _ours(reference.producer)
            or item.requested_reference != (locator.component.text, reference.text)):
        return lc.LocatorStatus(lc.UNCONFIRMED, f"The references read did not query the reference held by "
                                f"{what[4:]}.", item.occurrence)
    if not item.ok:
        if item.status in GONE_STATUSES:
            return lc.LocatorStatus(lc.GONE, item.refusal, item.occurrence)
        if item.occurrence is not None:
            judged = _component_status(locator, read.document_ref, [item.occurrence]) if edge else \
                lc.locator_status(locator, read.document_ref, [item.occurrence])
            if judged.state != lc.CURRENT:
                return judged
        return lc.LocatorStatus(lc.UNCONFIRMED, f"{what} could not be checked again ({item.status}): {item.refusal} "
                                "That does not say it is gone; it is not used until a read finds it.", item.occurrence)
    if item.occurrence is None or (item.edge_reading if edge else item.reading) is None:
        raise LocatorError(f"Item {locator.id} of the read has no component or {noun}.")
    if item.top_level is not True:
        return lc.LocatorStatus(lc.UNCONFIRMED, item.refusal or f"{what} is outside a top-level component.",
                                item.occurrence)
    located = item.circle if edge else item.surface
    if located is None:
        judged = _component_status(locator, read.document_ref, [item.occurrence]) if edge else \
            lc.locator_status(locator, read.document_ref, [item.occurrence])
        if judged.state != lc.CURRENT:
            return judged
        record = item.edge_reading.record if edge else item.reading.record
        other = OTHER_EDGE_KEYS if edge else lc.OTHER_KEYS
        if isinstance(record, Mapping) and set(record) == set(other):
            return lc.LocatorStatus(lc.FACE_CHANGED, f"{item.refusal} {item.occurrence.name} itself has not moved, so "
                                    f"the {noun} was changed inside its part; read it again.", item.occurrence,
                                    face_checked=True)
        return lc.LocatorStatus(lc.UNCONFIRMED, f"{what} was found again but could not be tied to "
                                f"{item.occurrence.name}: {item.refusal} That does not say it is gone; it is not used "
                                "until a read finds it.", item.occurrence)
    if edge:
        judged = edge_locator_status(locator, read.document_ref, [item.occurrence], found=item.circle)
    else:
        judged = lc.locator_status(locator, read.document_ref, [item.occurrence], reading=item.reading)
    if judged.state != lc.CURRENT:
        return judged
    if item.identity_match != MATCH_EXACT and not (allow_equivalent_component and item.identity_match == MATCH_SAME_PERSISTENT_ID):
        return lc.LocatorStatus(lc.UNCONFIRMED, f"SolidWorks found {item.occurrence.name} again only as the same "
                                "persistent object (IsSamePersistentID), not by the identity text the locator holds; "
                                f"read {what[4:]} again from the selection before it is used.", item.occurrence,
                                face_checked=judged.face_checked)
    if item.entity_match != MATCH_EXACT:
        return lc.LocatorStatus(lc.CURRENT, f"{what}'s reference now reads as other text that SolidWorks says is the "
                                f"same {noun} (IsSamePersistentID); it resolved to that {noun} and was measured again.",
                                item.occurrence, face_checked=judged.face_checked)
    return judged
