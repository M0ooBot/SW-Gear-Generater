"""Locators: the user's entities a gear is attached to, known by SW-Agent's identities and held to the geometry they
were read with (docs/PLAN-MCP.md §1 *What a row is known by*, §1.2 ``gear_selection`` and ``gear_attach``, §2.2 and
§2.3 ``locators`` and ``params.mayChange``, §2.8; phase M3).

Pure: nothing here talks to SolidWorks, imports :mod:`gear_generator.swbuild` or ``swcom``, or sends a job. It is the
Python half of three things M3 needs, each checked against what SW-Agent actually publishes at commit ``690c698``
(the SDK checkout ``Gear-SWAgent-M1SDK``), not against names guessed for it:

1. **Identities.** A component or mate is known by the text SW-Agent's live assembly edit publishes for it,
   ``assembly-object:<documentRef>:<component|mate>:<token>`` (``AssemblyObjectReference.Encode``), the token being
   the canonical base64 of ``IModelDocExtension.GetPersistReference3`` on the assembly. :func:`parse_identity` refuses
   exactly what ``AssemblyObjectReference.Decode`` refuses. A ``documentRef`` is ``document:`` and a GUID's 32 hex
   digits (``AgentWriteArguments.DocumentRef``). Two different texts can name one object: SW-Agent compares tokens
   with ``IsSamePersistentID`` (``AgentAssemblySnapshot.SameIdentity``), which Python cannot. So Python says an
   identity is *current* only on an exact match, and *gone* only on evidence (a receipt's ``removed``, or another
   document); otherwise it is *unconfirmed* and must be resolved by SW-Agent, never by a name (§1).
2. **Geometry in the assembly's frame, in millimetres.** A component's frame is the published occurrence's
   ``transform``: ``IComponent2.Transform2.ArrayData``'s 16 numbers, rotation in columns
   (``findings.TRANSFORM_ARRAY_ORDER``, read the way ``swcom.Session.component_frame`` reads it), translation in
   metres, then the scale. A face's geometry is one of ``Kit.Read.Faces``' records (``SwAgent.Kit/FaceTypes.cs``),
   in the part's own coordinates and in metres: a ``CylindricalFaceInfo`` or a ``PlanarFaceInfo`` (outward normal,
   ``KitReader.Faces.cs`` turns it by ``FaceInSurfaceSense``). Any other surface is a ``FaceSurfaceCount`` and is
   refused by name. A record alone says neither which file nor which configuration it came from, so it arrives as a
   :class:`FaceReading` that does (``FaceGeometryInfo.Path`` and ``.Configuration``: Kit reads a part in its *active*
   configuration, which need not be the one the component shows), and in which coordinates. :func:`locate_reading`
   refuses a reading of another file, another configuration, another component or another placement, and carries the
   rest into the assembly in mm; the one conversion is here.
3. **Preservation.** A live assembly edit names, in ``params``, the components that may move (§2.3).
   :func:`live_edit_params` makes those params as ``AssemblyEditOptions.Read`` reads them. SW-Agent enforces them
   itself: under ``preserveExisting`` it fails the change when anything existing was removed or changed, or moved
   without leave, matching ``mayChange`` with ``IsSamePersistentID`` (``AgentWriteAct.Assembly.cs``, the check before
   the receipt). So a receipt exists only for an edit that kept them, and :func:`judge_edit_receipt` reports it rather
   than judging moves again by exact text, which could only fail an edit SW-Agent accepted. A failed edit's
   differences arrive in the change's ``assemblyDifference`` finding, not in a receipt: :func:`edit_difference` reads
   it and :func:`describe_failed_edit` says what was created, removed, changed and moved.

**Face references are evidence the caller supplies.** At SW-Agent 690c698 no published route returns a reference to
a face of a user's component: the live edit's receipt blanks every mate endpoint's ``entity`` and ``portableEntity``
(``AssemblyObjectReference.Publish``), ``Kit.Read.Faces`` returns geometry with no reference, and the only reader of
the user's selection that returns one (``AssemblyReadBaselineJob.ActiveSelection``) is compiled ``#if DEBUG`` for
SPEC/08's fixture. A read-only extension job may produce one. Whatever produces it, the reference is **opaque** here:
Python never parses, builds or compares its insides. It is kept with its provenance (the producer, the component
identity it was read through) in an :class:`EntityReference` and passed through unchanged to the job, whose C# finds
the face by it and checks the geometry. For reference, SW-Agent's own internal form for a component's face is
``component-entity:<token>`` (:data:`ENTITY_PREFIX`), the token from the *part's* ``GetPersistReference3``
(``AgentAssemblySnapshot.PortableReference``); the desktop path measured that part-level route from a mate's entity
on 2026 and 2024 (``findings.PERSIST_REFERENCE_ROUTE_FOR_FACES``, route r3). Starting from a face the *user
selected* is unprobed (PLAN-MCP §1.3). :func:`job_locator` refuses a locator that holds no reference: finding the face
by its geometry alone would be picking the nearest face.
"""

from __future__ import annotations

import base64
import binascii
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from .. import findings
from ..gears.equations import EquationError, split_equation
from ..store import same_path
from ..workbook.layout import Frame

Vec3 = Tuple[float, float, float]


class LocatorError(ValueError):
    """An identity, reading, locator or request that cannot be used, said as a sentence."""


# -- SW-Agent's identities (690c698) ------------------------------------------------------------------------------

IDENTITY_PREFIX = "assembly-object:"          # AssemblyObjectReference.Encode
MAX_IDENTITY_LENGTH = 8192                    # AssemblyObjectReference.Decode: value.Length > 8192 is refused
COMPONENT = "component"
MATE = "mate"
IDENTITY_KINDS = (COMPONENT, MATE)
DOCUMENT_REF = re.compile(r"document:[0-9A-Fa-f]{32}")      # "document:" + Guid.TryParseExact(…, "N")
ENTITY_PREFIX = "component-entity:"           # SW-Agent's internal form (PortableReference); for reference only
LOCATOR_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")             # the <id> of a mate's ``ext:<id>`` (PLAN-MCP §2.3)
MAX_PRODUCER_LENGTH = 200

NO_ENTITY_REFERENCE = (
    "No reference to {what} was supplied, so the face cannot be found again by reference and no attach job is made "
    "for it; finding it by its geometry alone would be picking the nearest face, which PLAN-MCP §2.3 rules out. Read "
    "the face through a producer that returns a reference for it (SW-Agent 690c698 publishes none itself).")


def _canonical_token(token: object, what: str) -> str:
    """``token`` when it is non-empty canonical base64, as ``AssemblyObjectReference.Decode`` requires
    (``Convert.FromBase64String``, then ``Convert.ToBase64String`` gives the same text back)."""
    if not isinstance(token, str) or not token:
        raise LocatorError(f"{what} has no native token.")
    try:
        raw = base64.b64decode(token.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError):
        raise LocatorError(f"{what} is malformed: its token is not base64.") from None
    if not raw or base64.b64encode(raw).decode("ascii") != token:
        raise LocatorError(f"{what} does not contain a canonical native token.")
    return token


def check_document_ref(document_ref: object) -> str:
    """``document_ref`` when it is a documentRef as ``sw_describe_document`` returns one; else a sentence."""
    if not isinstance(document_ref, str) or not DOCUMENT_REF.fullmatch(document_ref):
        raise LocatorError(f"{document_ref!r} is not a documentRef: SW-Agent's are \"document:\" and a GUID's 32 "
                           "hex digits, as sw_describe_document returns them.")
    return document_ref


@dataclass(frozen=True)
class ObjectIdentity:
    """A component or a mate as SW-Agent's live assembly edit names it: bound to one assembly (``document_ref``) and
    one kind, with the assembly's persistent-reference token. :attr:`text` is what SW-Agent publishes and takes back
    (``params.mayChange``, cleanup)."""

    document_ref: str
    kind: str
    token: str

    @property
    def text(self) -> str:
        return f"{IDENTITY_PREFIX}{self.document_ref}:{self.kind}:{self.token}"


def parse_identity(text: object, document_ref: str, kind: str) -> ObjectIdentity:
    """``text`` read as SW-Agent's ``AssemblyObjectReference.Decode(text, document_ref, kind)`` reads it: refused,
    with a sentence, when it is bound to another document or kind, longer than 8,192 characters, or its token is not
    non-empty canonical base64."""
    check_document_ref(document_ref)
    if kind not in IDENTITY_KINDS:
        raise LocatorError(f"An assembly object is a component or a mate, not a {kind!r}.")
    if not isinstance(text, str):
        raise LocatorError(f"A {kind} identity is text, not {type(text).__name__}.")
    prefix = f"{IDENTITY_PREFIX}{document_ref}:{kind}:"
    if not text.startswith(prefix) or len(text) > MAX_IDENTITY_LENGTH:
        raise LocatorError(f"The {kind} identity is not bound to the assembly {document_ref} and to a {kind}, so it "
                           "names nothing there.")
    return ObjectIdentity(document_ref, kind, _canonical_token(text[len(prefix):], f"The {kind} identity"))


def identity_document(text: object) -> Optional[str]:
    """The documentRef an identity's text is bound to, or None when it is not an assembly object's text."""
    if not isinstance(text, str) or not text.startswith(IDENTITY_PREFIX):
        return None
    match = DOCUMENT_REF.match(text, len(IDENTITY_PREFIX))
    return match.group(0) if match and text[match.end():match.end() + 1] == ":" else None


@dataclass(frozen=True)
class EntityReference:
    """A face of one component as a producer named it: ``text`` is opaque (never parsed, built or compared inside
    here; the job's C# resolves it), ``producer`` says what made it so the job can refuse a form it does not know,
    and ``component`` is the identity the producer read the face through, so the reference is never moved onto
    another component."""

    component: ObjectIdentity
    text: str
    producer: str


def _plain_text(value: object, what: str, limit: int) -> str:
    if not isinstance(value, str) or not value or len(value) > limit:
        raise LocatorError(f"{what} must be non-empty text of at most {limit} characters.")
    if value != value.strip() or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise LocatorError(f"{what} has surrounding blanks or control characters, so it is not as its producer "
                           "wrote it.")
    return value


def entity_reference(text: object, component: ObjectIdentity, producer: object) -> EntityReference:
    """A face reference of ``component``, as ``producer`` supplied it. Only its envelope is checked (text, at most
    8,192 characters as SW-Agent's identities are, no blanks or control characters round it); its form is the
    producer's."""
    if component.kind != COMPONENT:
        raise LocatorError("A face belongs to a component, and the identity given is a mate's.")
    return EntityReference(component, _plain_text(text, "A face reference", MAX_IDENTITY_LENGTH),
                           _plain_text(producer, "A face reference's producer", MAX_PRODUCER_LENGTH))


# -- the published occurrence and its frame -------------------------------------------------------------------------

MM_PER_METRE = 1000.0
TRANSFORM_TOLERANCE = 1e-9        # AgentAssemblySnapshot.DefaultTolerance: metres, and each rotation entry
LENGTH_TOLERANCE_MM = TRANSFORM_TOLERANCE * MM_PER_METRE   # 1e-6 mm, the read-back of swcom.place_component
DIRECTION_TOLERANCE = 1e-9        # |a × b| below this, two unit directions are one line (geometry.FAMILY_TOLERANCE)

# swComponentSuppressionState_e, as AgentAssemblySnapshot reads GetSuppression2 (0 to 4).
SUPPRESSED, LIGHTWEIGHT, FULLY_RESOLVED, RESOLVED, FULLY_LIGHTWEIGHT = 0, 1, 2, 3, 4

# AssemblyOccurrence's fields, as JsonSerializerDefaults.Web writes them (AgentWritePreflight.Wire): every one, nulls
# included. A test holds this to the C# record.
OCCURRENCE_KEYS = ("identity", "name", "path", "configuration", "suppression", "fixed", "virtual", "transform",
                   "documentDirty")


@dataclass(frozen=True)
class Occurrence:
    """One component as a live edit's receipt publishes it (``AssemblyOccurrence``). ``name`` is ``Name2``, for
    sentences only: it is never used to find the component. ``transform`` is the raw 16 numbers, metres."""

    identity: ObjectIdentity
    name: str
    path: str
    configuration: str
    suppression: int
    fixed: bool
    virtual: bool
    transform: Optional[Tuple[float, ...]]
    document_dirty: Optional[bool]

    @property
    def frame(self) -> Frame:
        if self.transform is None:
            raise LocatorError(f"SolidWorks gave no frame for {self.name}, so where it stands cannot be read.")
        return frame_from_transform(self.transform, self.name)


def _strict(data: object, keys: Sequence[str], what: str, optional: Sequence[str] = ()) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise LocatorError(f"{what} is not an object.")
    unknown = set(data) - set(keys) - set(optional)
    missing = [k for k in keys if k not in data]
    if unknown or missing:
        said = []
        if missing:
            said.append("lacks " + ", ".join(missing))
        if unknown:
            said.append("names " + ", ".join(sorted(unknown)))
        raise LocatorError(f"{what} {' and '.join(said)}, so it is not the record SW-Agent publishes.")
    return data


def _number(value: object, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise LocatorError(f"{what} is not a finite number.")
    return float(value)


def _text(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise LocatorError(f"{what} is not text.")
    return value


def _flag(value: object, what: str, nullable: bool = False) -> Optional[bool]:
    if value is None and nullable:
        return None
    if not isinstance(value, bool):
        raise LocatorError(f"{what} is not true or false.")
    return value


def occurrence_from_data(data: object, document_ref: str) -> Occurrence:
    """One published ``AssemblyOccurrence`` (camelCase, every field present), its identity bound to ``document_ref``.
    Raises :class:`LocatorError` for anything else."""
    data = _strict(data, OCCURRENCE_KEYS, "A component record")
    name = _text(data["name"], "A component's name")
    what = f"The record of {name}"
    suppression = data["suppression"]
    if isinstance(suppression, bool) or not isinstance(suppression, int) or not 0 <= suppression <= 4:
        raise LocatorError(f"{what} has suppression {suppression!r}, which is not one SW-Agent reads (0 to 4).")
    raw = data["transform"]
    transform = None
    if raw is not None:
        if not isinstance(raw, list) or len(raw) != 16:
            raise LocatorError(f"{what} has a transform that is not 16 numbers.")
        transform = tuple(_number(v, f"{what}'s transform") for v in raw)
    return Occurrence(identity=parse_identity(data["identity"], document_ref, COMPONENT), name=name,
                      path=_text(data["path"], f"{what}'s path"),
                      configuration=_text(data["configuration"], f"{what}'s configuration"),
                      suppression=suppression, fixed=bool(_flag(data["fixed"], f"{what}'s fixed")),
                      virtual=bool(_flag(data["virtual"], f"{what}'s virtual")), transform=transform,
                      document_dirty=_flag(data["documentDirty"], f"{what}'s documentDirty", nullable=True))


def frame_from_transform(data: Sequence[float], name: str = "the component") -> Frame:
    """A component's frame in the assembly, in mm: ``Transform2.ArrayData``'s rotation (in columns, as
    ``findings.TRANSFORM_ARRAY_ORDER`` says and ``swcom.Session.component_frame`` reads it) as 9 numbers by rows, and
    its origin, metres times 1000. A point of the part at ``p`` (mm) is at ``rotation · p + at`` in the assembly.

    Refused, with a sentence: not 16 finite numbers; a scale (entry 12) other than 1; a rotation that is not a proper
    one (orthonormal to :data:`TRANSFORM_TOLERANCE`, determinant +1), which no component placed by a mate has."""
    values = [float(v) for v in data]
    if len(values) != 16 or not all(math.isfinite(v) for v in values):
        raise LocatorError(f"The frame of {name} is not 16 finite numbers.")
    order = getattr(findings, "TRANSFORM_ARRAY_ORDER", None)
    if order == "columns":
        rotation = tuple(values[j * 3 + i] for i in range(3) for j in range(3))
    elif order == "rows":
        rotation = tuple(values[:9])
    else:
        raise LocatorError(f"How SolidWorks lays out a component's frame has not been settled "
                           f"(findings.TRANSFORM_ARRAY_ORDER is {order!r}).")
    if abs(values[12] - 1.0) > TRANSFORM_TOLERANCE:
        raise LocatorError(f"The frame of {name} is scaled by {values[12]!r}; only an unscaled component is read.")
    rows = [rotation[0:3], rotation[3:6], rotation[6:9]]
    for i in range(3):
        for j in range(3):
            if abs(_dot(rows[i], rows[j]) - (1.0 if i == j else 0.0)) > TRANSFORM_TOLERANCE:
                raise LocatorError(f"The frame of {name} is not a rotation (its rows are not orthonormal).")
    if _dot(rows[0], _cross(rows[1], rows[2])) < 0:
        raise LocatorError(f"The frame of {name} is mirrored; only a turned and moved component is read.")
    at = (values[9] * MM_PER_METRE, values[10] * MM_PER_METRE, values[11] * MM_PER_METRE)
    return Frame(tuple(r + 0.0 for r in rotation), tuple(a + 0.0 for a in at))


def transforms_equal(before: Optional[Sequence[float]], after: Optional[Sequence[float]],
                     tolerance: float = TRANSFORM_TOLERANCE) -> bool:
    """``AgentAssemblySnapshot.SameTransform``: both absent, or the same length and every entry within ``tolerance``
    (metres for the translation, plain numbers for the rest)."""
    if before is None or after is None:
        return before is None and after is None
    return len(before) == len(after) and all(abs(a - b) <= tolerance for a, b in zip(before, after))


# -- vectors --------------------------------------------------------------------------------------------------------


def _dot(u: Sequence[float], v: Sequence[float]) -> float:
    return u[0] * v[0] + u[1] * v[1] + u[2] * v[2]


def _cross(u: Sequence[float], v: Sequence[float]) -> Vec3:
    return (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])


def _norm(u: Sequence[float]) -> float:
    return math.sqrt(_dot(u, u))


def _sub(u: Sequence[float], v: Sequence[float]) -> Vec3:
    return (u[0] - v[0], u[1] - v[1], u[2] - v[2])


def _unit(u: Sequence[float], what: str) -> Vec3:
    length = _norm(u)
    if not math.isfinite(length) or length < 1e-12:
        raise LocatorError(f"{what} has no length, so it points nowhere.")
    return (u[0] / length + 0.0, u[1] / length + 0.0, u[2] / length + 0.0)


def _rotate(frame: Frame, v: Sequence[float]) -> Vec3:
    r = frame.rotation
    return (r[0] * v[0] + r[1] * v[1] + r[2] * v[2], r[3] * v[0] + r[4] * v[1] + r[5] * v[2],
            r[6] * v[0] + r[7] * v[1] + r[8] * v[2])


def _carry(frame: Frame, point_mm: Sequence[float]) -> Vec3:
    rotated = _rotate(frame, point_mm)
    return (rotated[0] + frame.at[0], rotated[1] + frame.at[1], rotated[2] + frame.at[2])


def _mm(v: Sequence[float]) -> str:
    return "(" + ", ".join(f"{x:.6f}" for x in v) + ")"


def _rotation_degrees(before: Frame, after: Frame) -> float:
    """The angle, degrees, of the rotation that takes ``before``'s orientation to ``after``'s (from the trace of
    ``Rbᵀ·Ra``)."""
    b, a = before.rotation, after.rotation
    trace = sum(b[k * 3 + i] * a[k * 3 + i] for i in range(3) for k in range(3))
    return math.degrees(math.acos(max(-1.0, min(1.0, (trace - 1.0) / 2.0))))


def motion_words(before: Optional[Sequence[float]], after: Optional[Sequence[float]], name: str) -> str:
    """How a component's transform changed, as the end of a sentence ("its origin was at … and is at …", "it turned
    …° about its origin at …", or both), from two raw ``Transform2.ArrayData`` readings."""
    if before is None or after is None:
        return "SolidWorks gave a frame for it " + ("only after" if before is None else "only before")
    was, now = frame_from_transform(before, name), frame_from_transform(after, name)
    shifted = _norm(_sub(now.at, was.at)) > LENGTH_TOLERANCE_MM
    turned = any(abs(x - y) > TRANSFORM_TOLERANCE for x, y in zip(was.rotation, now.rotation))
    angle = f"{_rotation_degrees(was, now):.6f}°"
    if shifted and turned:
        return f"its origin was at {_mm(was.at)} mm and is at {_mm(now.at)} mm, and it turned {angle}"
    if shifted:
        return f"its origin was at {_mm(was.at)} mm and is at {_mm(now.at)} mm"
    if turned:
        return f"it turned {angle} about its origin at {_mm(was.at)} mm"
    return f"its frame changed by less than {LENGTH_TOLERANCE_MM:g} mm and {TRANSFORM_TOLERANCE:g} on a rotation entry"


# -- faces: Kit.Read.Faces' records, carried into the assembly ------------------------------------------------------

CYLINDER = "cylinder"
PLANE = "plane"

# Kit.Read.Faces' records as JsonSerializerDefaults.Web writes them (FaceTypes.cs). A test holds these to the C#.
CYLINDER_KEYS = ("radiusMetres", "axisPointMetres", "axisDirection", "angularExtentDegrees", "axialLengthMetres",
                 "areaSquareMetres", "concave", "axisOffsetMetres", "axisAngleDegrees")
PLANE_KEYS = ("normal", "signedDistanceMetres", "areaSquareMetres", "minMetres", "maxMetres", "axisDistanceMetres")
OTHER_KEYS = ("surfaceIdentity", "count")
# Measured against a FaceQuery.Axis only; null (or absent) without one.
CYLINDER_QUERY_KEYS = ("axisOffsetMetres", "axisAngleDegrees")
PLANE_QUERY_KEYS = ("axisDistanceMetres",)

# swSurfaceTypes_e, ISurface.Identity: what KitReader.Faces counts under OtherSurfaces (it reads 4001 and 4002).
SURFACE_NAMES = {4001: "a plane", 4002: "a cylinder", 4003: "a cone", 4004: "a sphere", 4005: "a torus",
                 4006: "a B-spline surface", 4007: "a blend surface", 4008: "an offset surface",
                 4009: "an extruded surface", 4010: "a surface of revolution"}


@dataclass(frozen=True)
class Cylinder:
    """A cylindrical face in the assembly's frame: a point on its axis and the axis's unit direction (whose sense
    means nothing: a cylinder is the same either way), its radius, all mm; ``concave`` for a hole, not for a shaft."""

    point: Vec3
    axis: Vec3
    radius: float
    concave: bool


@dataclass(frozen=True)
class Plane:
    """A planar face in the assembly's frame: its outward unit normal and its signed distance from the assembly's
    origin along that normal, mm (``PlanarFaceInfo``'s convention, carried)."""

    normal: Vec3
    distance: float

    @property
    def point(self) -> Vec3:
        """The plane's point nearest the assembly's origin."""
        return (self.normal[0] * self.distance, self.normal[1] * self.distance, self.normal[2] * self.distance)


Surface = Union[Cylinder, Plane]


def _vector(value: object, what: str, keys: Tuple[str, str, str] = ("x", "y", "z")) -> Vec3:
    data = _strict(value, keys, what)
    return (_number(data["x"], what), _number(data["y"], what), _number(data["z"], what))


def classify_face(record: object, what: str = "The face") -> Surface:
    """One ``Kit.Read.Faces`` record, in its part's coordinates and in mm: a :class:`Cylinder` from a
    ``CylindricalFaceInfo``, a :class:`Plane` from a ``PlanarFaceInfo``. A ``FaceSurfaceCount`` (any other surface)
    is refused naming the surface; a record of no known shape is refused as not one Kit writes."""
    if isinstance(record, Mapping) and set(record) == set(OTHER_KEYS):
        identity = record["surfaceIdentity"]
        name = SURFACE_NAMES.get(identity, f"a surface of type {identity!r}") if isinstance(identity, int) else \
            "an unnamed surface"
        raise LocatorError(f"{what} is {name}; a gear is attached by a cylinder (its axis) and a plane (its face) "
                           "only.")
    if isinstance(record, Mapping) and "radiusMetres" in record:
        data = _strict(record, [k for k in CYLINDER_KEYS if k not in CYLINDER_QUERY_KEYS],
                       f"{what}'s cylinder record", optional=CYLINDER_QUERY_KEYS)
        radius = _number(data["radiusMetres"], f"{what}'s radius")
        if radius <= 0:
            raise LocatorError(f"{what}'s radius is {radius!r} m, and a cylinder's is above nought.")
        return Cylinder(point=tuple(v * MM_PER_METRE for v in _vector(data["axisPointMetres"], f"{what}'s axis "
                                                                      "point")),
                        axis=_unit(_vector(data["axisDirection"], f"{what}'s axis"), f"{what}'s axis"),
                        radius=radius * MM_PER_METRE,
                        concave=bool(_flag(data["concave"], f"{what}'s concave")))
    if isinstance(record, Mapping) and "signedDistanceMetres" in record:
        data = _strict(record, [k for k in PLANE_KEYS if k not in PLANE_QUERY_KEYS], f"{what}'s plane record",
                       optional=PLANE_QUERY_KEYS)
        return Plane(normal=_unit(_vector(data["normal"], f"{what}'s normal"), f"{what}'s normal"),
                     distance=_number(data["signedDistanceMetres"], f"{what}'s distance") * MM_PER_METRE)
    raise LocatorError(f"{what} is not a face record Kit.Read.Faces writes (a cylinder, a plane, or a count of "
                       "other surfaces).")


def to_assembly(surface: Surface, frame: Frame) -> Surface:
    """``surface``, given in its part's coordinates in mm, in the assembly's frame by ``frame`` (the component's)."""
    if isinstance(surface, Cylinder):
        return Cylinder(point=_carry(frame, surface.point), axis=_unit(_rotate(frame, surface.axis), "The axis"),
                        radius=surface.radius, concave=surface.concave)
    normal = _unit(_rotate(frame, surface.normal), "The normal")
    return Plane(normal=normal, distance=_dot(normal, _carry(frame, surface.point)))


PART_COORDINATES = "part"            # the part's own frame, metres: Kit.Read.Faces
ASSEMBLY_COORDINATES = "assembly"    # the assembly's frame, metres, carried through the component as it then stood
COORDINATES = (PART_COORDINATES, ASSEMBLY_COORDINATES)


@dataclass(frozen=True)
class FaceReading:
    """One face record with where it came from, which a bare record cannot say.

    ``record`` is a ``Kit.Read.Faces`` face record (metres). ``path`` and ``configuration`` are the file and the
    configuration it was read in (``FaceGeometryInfo.Path`` and ``.Configuration``; Kit reads the part's *active*
    configuration). ``coordinates`` is :data:`PART_COORDINATES` (Kit's) or :data:`ASSEMBLY_COORDINATES` (a producer
    that carried the face into the assembly itself); a reading in the assembly's frame names the component's
    ``transform`` it was carried with, since without it a move of the component between the reading and now could
    not be seen. ``component`` is the identity text the producer read the face through, when it says."""

    record: Mapping[str, Any]
    path: str
    configuration: str
    coordinates: str = PART_COORDINATES
    transform: Optional[Tuple[float, ...]] = None
    component: Optional[str] = None


def locate_reading(reading: object, occurrence: Occurrence, what: str = "The face") -> Surface:
    """``reading``'s face, of ``occurrence``, in the assembly's frame in mm.

    Refused, by a sentence: a component that cannot stand for its part's geometry (:func:`occurrence_refusal`); a
    bare record with no provenance; a reading of another file than the component's, or in another configuration
    than the one the component shows (Kit read the part's active one); a reading taken through another component
    identity; coordinates that are neither the part's nor the assembly's; a part-frame reading that names a
    transform, or an assembly-frame reading that names none or one other than the component's now."""
    if not isinstance(reading, FaceReading):
        raise LocatorError(f"{what} came as a bare face record, with no file, configuration or coordinates to say "
                           "what it was read from; it cannot be tied to the component.")
    refusal = occurrence_refusal(occurrence)
    if refusal:
        raise LocatorError(refusal)
    name = occurrence.name
    path = _text(reading.path, f"{what}'s path")
    if not same_path(path, occurrence.path):
        raise LocatorError(f"{what} was read from {path!r}, but {name} is an occurrence of {occurrence.path!r}.")
    configuration = _text(reading.configuration, f"{what}'s configuration")
    if configuration != occurrence.configuration:
        raise LocatorError(f"{what} was read in configuration {configuration!r}, but {name} shows "
                           f"{occurrence.configuration!r}; a face reader that reads the part's active configuration "
                           "read other geometry than the component's. Read it in the component's configuration.")
    if reading.component is not None and reading.component != occurrence.identity.text:
        raise LocatorError(f"{what} was read through another component identity than {name}'s; Python compares "
                           "identities as text only, so read the component and its face in one read.")
    surface = classify_face(reading.record, what)
    if reading.coordinates == PART_COORDINATES:
        if reading.transform is not None:
            raise LocatorError(f"{what} is in its part's coordinates and also names a component transform, so which "
                               "frame its numbers are in is not clear.")
        return to_assembly(surface, occurrence.frame)
    if reading.coordinates == ASSEMBLY_COORDINATES:
        if reading.transform is None:
            raise LocatorError(f"{what} is in the assembly's frame but does not say which placement of {name} it was "
                               "carried with, so a move since cannot be seen.")
        if not transforms_equal(tuple(reading.transform), occurrence.transform):
            raise LocatorError(f"{what} was carried into the assembly with {name} placed elsewhere than it stands in "
                               f"this read ({motion_words(tuple(reading.transform), occurrence.transform, name)}); "
                               "read them together.")
        return surface
    raise LocatorError(f"{what} is in {reading.coordinates!r} coordinates; a face is read in its part's ('part') or "
                       "the assembly's ('assembly').")


def occurrence_refusal(occurrence: Occurrence) -> str:
    """Why a face of ``occurrence`` cannot be a locator, as a sentence; ``""`` when it can."""
    if occurrence.suppression == SUPPRESSED:
        return f"{occurrence.name} is suppressed, so it has no face to attach a gear to."
    if occurrence.suppression in (LIGHTWEIGHT, FULLY_LIGHTWEIGHT):
        return (f"{occurrence.name} is lightweight; resolve it before a gear is attached to it (SW-Agent: \"Resolve "
                "lightweight occurrences before submitting a live assembly edit.\").")
    if occurrence.virtual or not occurrence.path:
        return f"{occurrence.name} is a virtual component with no file, so its faces cannot be read by Kit.Read.Faces."
    if occurrence.transform is None:
        return f"SolidWorks gave no frame for {occurrence.name}, so where its faces are cannot be worked out."
    return ""


def cylinder_pair(a: Cylinder, b: Cylinder) -> Tuple[bool, Optional[float]]:
    """For two cylinders in one frame (``gear_selection``'s report, PLAN-MCP §1.2): whether their axes are parallel
    (``|a × b|`` within :data:`DIRECTION_TOLERANCE`), and if so how far apart their axes are, mm; else None."""
    if _norm(_cross(a.axis, b.axis)) > DIRECTION_TOLERANCE:
        return False, None
    return True, _norm(_cross(_sub(b.point, a.point), a.axis))


# -- locators -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Locator:
    """One of the user's faces a mate will refer to as ``ext:<id>`` (PLAN-MCP §2.3): the component by identity, the
    face's kind and the geometry it had in the assembly when it was read, the component's raw transform, file and
    configuration then (to see it moved or changed), and its face reference when one has been supplied
    (:class:`EntityReference`)."""

    id: str
    component: ObjectIdentity
    component_name: str
    surface: Surface
    transform: Tuple[float, ...]
    configuration: str
    reference: Optional[EntityReference] = None
    path: str = ""

    @property
    def kind(self) -> str:
        return CYLINDER if isinstance(self.surface, Cylinder) else PLANE

    @property
    def ref(self) -> str:
        return f"ext:{self.id}"


def make_locator(locator_id: str, occurrence: Occurrence, reading: object, reference: Optional[str] = None,
                 producer: Optional[str] = None) -> Locator:
    """A locator for the face ``reading`` (a :class:`FaceReading`) of ``occurrence``, as it stands now, checked by
    :func:`locate_reading`. ``reference`` is the face's opaque reference and ``producer`` what supplied it, given
    together or not at all; this module never makes one."""
    if not isinstance(locator_id, str) or not LOCATOR_ID.fullmatch(locator_id):
        raise LocatorError(f"A locator's id is 1 to 64 letters, digits, '-' and '_', as a mate names it "
                           f"(ext:<id>); {locator_id!r} is not.")
    surface = locate_reading(reading, occurrence, f"The face {locator_id} of {occurrence.name}")
    if (reference is None) != (producer is None):
        raise LocatorError(f"The face {locator_id}'s reference and its producer come together: a reference whose "
                           "producer is not named cannot be resolved, and a producer with no reference names nothing.")
    entity = entity_reference(reference, occurrence.identity, producer) if reference is not None else None
    return Locator(id=locator_id, component=occurrence.identity, component_name=occurrence.name, surface=surface,
                   transform=tuple(occurrence.transform or ()), configuration=occurrence.configuration,
                   reference=entity, path=occurrence.path)


def geometry_mismatches(expected: Surface, found: Surface, what: str = "The face") -> List[str]:
    """Every way ``found`` is not the face ``expected`` was, as sentences; empty when it is the same face to
    :data:`LENGTH_TOLERANCE_MM` and :data:`DIRECTION_TOLERANCE`. Never "close enough": a hole a little off is another
    hole (PLAN-MCP §2.3: "it never picks the nearest hole").

    A cylinder is the same when its radius is, and its axis is the same line (either sense). A plane is the same when
    its outward normal is (the same sense: the other side of a plate is another face) and so is its distance."""
    if type(expected) is not type(found):
        kind = CYLINDER if isinstance(expected, Cylinder) else PLANE
        other = CYLINDER if isinstance(found, Cylinder) else PLANE
        return [f"{what} was read as a {kind} and is now a {other}."]
    out: List[str] = []
    if isinstance(expected, Cylinder):
        if abs(expected.radius - found.radius) > LENGTH_TOLERANCE_MM:
            out.append(f"{what}'s radius was {expected.radius:.6f} mm and is now {found.radius:.6f} mm.")
        if _norm(_cross(expected.axis, found.axis)) > DIRECTION_TOLERANCE:
            out.append(f"{what}'s axis was along {_mm(expected.axis)} and is now along {_mm(found.axis)}.")
        else:
            off = _norm(_cross(_sub(found.point, expected.point), expected.axis))
            if off > LENGTH_TOLERANCE_MM:
                out.append(f"{what}'s axis has moved {off:.6f} mm off the line it was read on.")
        if expected.concave != found.concave:
            out.append(f"{what} was read as a {'hole' if expected.concave else 'shaft'} and is now a "
                       f"{'hole' if found.concave else 'shaft'}.")
        return out
    if _norm(_sub(expected.normal, found.normal)) > DIRECTION_TOLERANCE:
        out.append(f"{what}'s outward normal was {_mm(expected.normal)} and is now {_mm(found.normal)}.")
    elif abs(expected.distance - found.distance) > LENGTH_TOLERANCE_MM:
        out.append(f"{what} has moved {found.distance - expected.distance:+.6f} mm along its normal since it was "
                   "read.")
    return out


# -- whether a locator still holds ----------------------------------------------------------------------------------

CURRENT = "current"            # its component found by exact identity, not moved, the same file and configuration
MOVED = "moved"                # found, and its frame differs from the one the locator was read with
CHANGED = "changed"            # found where it was, but showing another file or configuration
FACE_CHANGED = "face changed"  # the component is as it was, but the face read again is not the face read before
GONE = "gone"                  # removed by a receipt, or the locator was read in another assembly
UNCONFIRMED = "unconfirmed"    # no exact match: only SW-Agent can say (IsSamePersistentID), never a name


@dataclass(frozen=True)
class LocatorStatus:
    """``face_checked`` says whether the face itself was read again and compared. Without that, :data:`CURRENT`
    vouches for the component only: a hole edited inside its part, with the component left where it was, is caught
    by a fresh reading here or by the job's C#, which checks the geometry the locator carries."""

    state: str
    sentence: str = ""
    occurrence: Optional[Occurrence] = None
    face_checked: bool = False

    @property
    def usable(self) -> bool:
        return self.state == CURRENT


def locator_status(locator: Locator, document_ref: str, occurrences: Sequence[Occurrence],
                   removed: Sequence[str] = (), reading: Optional[FaceReading] = None) -> LocatorStatus:
    """Whether ``locator`` still names what it was read as, against the assembly ``document_ref`` as a later read or
    receipt describes it (``occurrences``; ``removed`` the component identities a receipt removed), and, given
    ``reading`` (the face as its reference resolves now), whether the face is still the one read.

    Its component is looked for by identity only. Renamed since it was read is no matter (the sentences use the
    current name). Moved or turned (any raw transform entry past :data:`TRANSFORM_TOLERANCE`, SW-Agent's rule) refuses
    it saying how: the hole is not where the gear's checks were made (PLAN-MCP M3: "A locator whose hole was moved
    since it was read is refused"). Another file or configuration, suppression or lightweight refuses it too. A face
    read again that differs (:func:`geometry_mismatches`) refuses it as :data:`FACE_CHANGED`: the hole was moved
    inside its part."""
    check_document_ref(document_ref)
    what = f"The face {locator.id} of {locator.component_name}"
    if locator.component.document_ref != document_ref:
        return LocatorStatus(GONE, f"{what} was read in another assembly ({locator.component.document_ref}), not "
                                   f"{document_ref}; read it again in this one.")
    if locator.component.text in removed:
        return LocatorStatus(GONE, f"{locator.component_name} has been removed from the assembly, so {what} is gone.")
    found = [o for o in occurrences if o.identity.text == locator.component.text]
    if len(found) > 1:
        raise LocatorError(f"Two components in one read carry the identity of {locator.component_name}; that read is "
                           "not one SW-Agent makes.")
    if not found:
        return LocatorStatus(UNCONFIRMED, f"{locator.component_name} is not in this read by the identity {what} was "
                                          "read with; SW-Agent must resolve that identity before the face is used, "
                                          "and it is not looked for by name.")
    occurrence = found[0]
    refusal = occurrence_refusal(occurrence)
    if refusal:
        return LocatorStatus(GONE, refusal, occurrence)
    if locator.path and not same_path(locator.path, occurrence.path):
        return LocatorStatus(CHANGED, f"{occurrence.name} is now an occurrence of {occurrence.path!r}, not "
                                    f"{locator.path!r} as when {what} was read; read it again.", occurrence)
    if occurrence.configuration != locator.configuration:
        return LocatorStatus(CHANGED, f"{occurrence.name} now shows configuration {occurrence.configuration!r}, not "
                                    f"{locator.configuration!r} as when {what} was read; read it again.", occurrence)
    if not transforms_equal(locator.transform, occurrence.transform):
        how = motion_words(locator.transform, occurrence.transform, occurrence.name)
        return LocatorStatus(MOVED, f"{occurrence.name} has moved since {what} was read ({how}), so the gear's checks "
                                    "no longer hold; read the face again.", occurrence)
    if reading is None:
        return LocatorStatus(CURRENT, "", occurrence)
    now = locate_reading(reading, occurrence, what)
    problems = geometry_mismatches(locator.surface, now, what)
    if problems:
        return LocatorStatus(FACE_CHANGED, " ".join(problems) + f" {occurrence.name} itself has not moved, so the face "
                             "was changed inside its part; read it again.", occurrence, face_checked=True)
    return LocatorStatus(CURRENT, "", occurrence, face_checked=True)


def job_locator(locator: Locator) -> Dict[str, Any]:
    """The ``locators`` entry of a job (PLAN-MCP §2.3): the id a mate names as ``ext:<id>``, the component's identity,
    the face's kind, the geometry it must have in the assembly in mm, the component's transform, file and
    configuration it was read with, and its face reference passed through as supplied, with its producer. Refused
    with :data:`NO_ENTITY_REFERENCE` while the locator holds no reference: the C# is to find the face by reference and
    check the geometry, never find it by the geometry."""
    if locator.reference is None:
        raise LocatorError(NO_ENTITY_REFERENCE.format(what=f"the face {locator.id} of {locator.component_name}"))
    if locator.reference.component != locator.component:
        raise LocatorError(f"The face reference of {locator.id} belongs to another component than its locator's.")
    if not locator.path:
        raise LocatorError(f"The locator {locator.id} does not say which file its face was read from.")
    surface = locator.surface
    geometry: Dict[str, Any]
    if isinstance(surface, Cylinder):
        geometry = {"pointMm": list(surface.point), "axis": list(surface.axis), "radiusMm": surface.radius,
                    "concave": surface.concave}
    else:
        geometry = {"normal": list(surface.normal), "distanceMm": surface.distance}
    return {"id": locator.id, "component": locator.component.text, "kind": locator.kind, "geometry": geometry,
            "transform": list(locator.transform), "path": locator.path, "configuration": locator.configuration,
            "reference": locator.reference.text, "referenceProducer": locator.reference.producer,
            "lengthToleranceMm": LENGTH_TOLERANCE_MM, "directionTolerance": DIRECTION_TOLERANCE}


# -- the live edit's params, and its receipt ------------------------------------------------------------------------

# SPEC/09 X3.4: the reserved keys of a live assembly edit's params. A gear job sends only these four, and never
# discardUnsaved (it confirms throwing away the user's unsaved work, which no gear tool does).
PARAM_KEYS = ("preserveExisting", "mayChange", "expectNoNetChange", "transformTolerance")


def live_edit_params(document_ref: str, may_change: Sequence[str], box_components: Sequence[str], *,
                     present: Optional[Sequence[Occurrence]] = None, expect_no_net_change: bool = False,
                     transform_tolerance: Optional[float] = None) -> Dict[str, Any]:
    """``params`` for a live assembly edit of ``document_ref`` that keeps the user's work where it is (PLAN-MCP §2.3,
    SPEC/09 X3.2): ``preserveExisting`` true, so SW-Agent fails the change when any existing item was removed, changed
    or moved, except a component in ``mayChange``; ``mayChange`` the box's gears this edit may move, as identities.
    The caller names only those the edit turns or carries (an attach that meshes: that gear train; a plain attach:
    none); the box's other gears stay protected.

    ``may_change`` must all be in ``box_components`` (the identities of the gears this box placed there): a user's
    component is never let move. Each is checked as SW-Agent's preflight reads it (a component identity bound to this
    assembly) and the list is deduplicated in order, as ``AssemblyEditOptions.Read`` does. SW-Agent refuses the whole
    edit when one of them is absent from the assembly (``AgentAssemblyEditPreflight``), so given ``present`` (the
    latest read's components) each must be there by its exact text. ``expect_no_net_change`` is for ``assembly.turn``
    (``gear_check {turn}``, §2.8), the whole change in the no-net-change scope. ``transform_tolerance`` is left to
    SW-Agent's 1e-9 unless given, and may only be tighter: a looser one would let a user's component move unseen."""
    check_document_ref(document_ref)
    box = {parse_identity(text, document_ref, COMPONENT).text for text in box_components}
    allowed: List[str] = []
    for text in may_change:
        identity = parse_identity(text, document_ref, COMPONENT)
        if identity.text not in box:
            raise LocatorError("mayChange names a component that is not one of the box's gears in this assembly; a "
                               "user's component is never let move.")
        if identity.text not in allowed:
            allowed.append(identity.text)
    if present is not None:
        texts = {o.identity.text for o in present}
        absent = [t for t in allowed if t not in texts]
        if absent:
            verb = "is" if len(absent) == 1 else "are"
            raise LocatorError(f"{len(absent)} of the gears the edit would let move {verb}"
                               " not in the latest read of the assembly under the identity the box holds, and SW-Agent "
                               "refuses the whole edit when any identity in mayChange is absent; read the assembly "
                               "again, or have SW-Agent resolve the identity, before the edit is sent.")
    params: Dict[str, Any] = {"preserveExisting": True, "mayChange": allowed}
    if expect_no_net_change:
        params["expectNoNetChange"] = True
    if transform_tolerance is not None:
        if isinstance(transform_tolerance, bool) or not isinstance(transform_tolerance, (int, float)) or \
                not math.isfinite(transform_tolerance) or transform_tolerance < 0:
            raise LocatorError("transformTolerance must be a finite non-negative number, as SW-Agent reads it.")
        if transform_tolerance > TRANSFORM_TOLERANCE:
            raise LocatorError(f"transformTolerance {transform_tolerance!r} is looser than SW-Agent's "
                               f"{TRANSFORM_TOLERANCE!r}, which would let a user's component move unseen.")
        params["transformTolerance"] = float(transform_tolerance)
    return params


def _sent_params(params: object, document_ref: str) -> Tuple[bool, List[str]]:
    """``(preserveExisting, mayChange)`` of the params an edit was sent with, checked as :func:`live_edit_params`
    writes them."""
    if not isinstance(params, Mapping) or set(params) - set(PARAM_KEYS):
        raise LocatorError("The edit's params are not the ones a gear edit sends.")
    preserve = _flag(params.get("preserveExisting", False), "params.preserveExisting")
    may = params.get("mayChange", [])
    if not isinstance(may, list):
        raise LocatorError("params.mayChange is not a list of component identities.")
    return bool(preserve), [parse_identity(t, document_ref, COMPONENT).text for t in may]


# The live edit's receipt (AgentWriteAct.Assembly.cs, the anonymous object it returns), the keys this module reads.
# Its other keys (summary, document, nativeRebuildSamples, artifacts, and what the bridge adds) are left to their
# readers.
RECEIPT_KEYS = ("created", "removed", "occurrences", "changed", "moved", "returned", "unprotected", "dirtyComponents",
                "saveFlagSet")
CHANGED_KEYS = ("components", "mates", "equations", "features", "configurations")
# AssemblyDifference (AgentAssemblySnapshot.cs) as JsonSerializerDefaults.Web writes it: the detail of the change's
# "assemblyDifference" finding, published whether or not the edit failed.
DIFFERENCE_KEYS = ("created", "removed", "changedComponents", "changedMates", "moved", "equationsChanged",
                   "featuresChanged", "configurationsChanged")
DIFFERENCE_FINDING = "assemblyDifference"
MATE_KEYS = ("identity", "name", "type", "suppressed", "error", "warning", "dimensions", "endpoints", "nativeType",
             "alignment", "flipped", "rotationLocked", "firstArcCondition", "secondArcCondition", "definition")

Pair = Tuple[Occurrence, Occurrence]


@dataclass(frozen=True)
class EditDifference:
    """What SW-Agent found differs between its read before an edit and its read after (``AssemblyDifference``,
    published). Mates are ``(identity, name)``."""

    created_components: Tuple[Occurrence, ...] = ()
    created_mates: Tuple[Tuple[str, str], ...] = ()
    removed_components: Tuple[Occurrence, ...] = ()
    removed_mates: Tuple[Tuple[str, str], ...] = ()
    changed_components: Tuple[Pair, ...] = ()
    changed_mates: Tuple[Tuple[str, str], ...] = ()
    moved: Tuple[Pair, ...] = ()
    equations: bool = False
    features: bool = False
    configurations: bool = False


@dataclass(frozen=True)
class EditOutcome:
    """What a live assembly edit did, for the tool's result (PLAN-MCP §2.4 layer 3, §2.5, §2.8's table).

    ``created_components`` and ``created_mates`` are identities (the row keeps them: cleanup and later jobs go by
    them). ``carried`` names each of the user's components the turn test carried round and that came back;
    ``unclassified`` names those that came back but cannot be told from the box's gears, because ``unresolved`` box
    identities were not found by their exact text. ``problems`` are sentences that fail the tool; ``notes`` are
    sentences the result carries."""

    created_components: Tuple[Occurrence, ...] = ()
    created_mates: Tuple[Tuple[str, str], ...] = ()
    carried: Tuple[str, ...] = ()
    unclassified: Tuple[str, ...] = ()
    unresolved: Tuple[str, ...] = ()
    problems: Tuple[str, ...] = ()
    notes: Tuple[str, ...] = ()
    occurrences: Tuple[Occurrence, ...] = field(default=(), compare=False)


def _mate(data: object, document_ref: str) -> Tuple[str, str]:
    data = _strict(data, MATE_KEYS, "A mate record")
    return parse_identity(data["identity"], document_ref, MATE).text, _text(data["name"], "A mate's name")


def _list(value: object, what: str) -> list:
    if not isinstance(value, list):
        raise LocatorError(f"{what} is not a list.")
    return value


def _pairs(value: object, document_ref: str, what: str) -> List[Pair]:
    out = []
    for item in _list(value, what):
        item = _strict(item, ("before", "after"), f"An entry of {what}")
        out.append((occurrence_from_data(item["before"], document_ref),
                    occurrence_from_data(item["after"], document_ref)))
    return out


def _object_set(value: object, document_ref: str, what: str) -> Tuple[List[Occurrence], List[Tuple[str, str]]]:
    data = _strict(value, ("components", "mates"), what)
    return ([occurrence_from_data(c, document_ref) for c in _list(data["components"], f"{what}'s components")],
            [_mate(m, document_ref) for m in _list(data["mates"], f"{what}'s mates")])


def _features(value: object, what: str) -> bool:
    if value is None:
        return False
    data = _strict(value, ("before", "after"), what)
    _list(data["before"], f"{what}'s before")
    _list(data["after"], f"{what}'s after")
    return True


def _difference(created: object, removed: object, changed_components: object, changed_mates: object, moved: object,
                equations: object, features: object, configurations: object, document_ref: str,
                where: str) -> EditDifference:
    created_components, created_mates = _object_set(created, document_ref, f"{where} created")
    removed_components, removed_mates = _object_set(removed, document_ref, f"{where} removed")
    mates = [_mate(_strict(m, ("before", "after"), "A changed mate")["before"], document_ref)
             for m in _list(changed_mates, f"{where} changed mates")]
    return EditDifference(
        created_components=tuple(created_components), created_mates=tuple(created_mates),
        removed_components=tuple(removed_components), removed_mates=tuple(removed_mates),
        changed_components=tuple(_pairs(changed_components, document_ref, f"{where} changed components")),
        changed_mates=tuple(mates), moved=tuple(_pairs(moved, document_ref, f"{where} moved")),
        equations=bool(_flag(equations, f"{where} equations")), features=_features(features, f"{where} features"),
        configurations=bool(_flag(configurations, f"{where} configurations")))


def edit_difference(detail: object, document_ref: str) -> EditDifference:
    """The detail of a change's ``assemblyDifference`` finding (JSON text, as SW-Agent writes it, or that text
    parsed), read strictly. A failed edit returns no receipt; this is where its differences are."""
    if isinstance(detail, str):
        try:
            detail = json.loads(detail)
        except ValueError:
            raise LocatorError("The assemblyDifference finding's detail is not JSON.") from None
    data = _strict(detail, DIFFERENCE_KEYS, "The assemblyDifference finding")
    return _difference(data["created"], data["removed"], data["changedComponents"], data["changedMates"],
                       data["moved"], data["equationsChanged"], data["featuresChanged"], data["configurationsChanged"],
                       document_ref, "The assemblyDifference finding's")


def difference_from_findings(findings: object, document_ref: str) -> Optional[EditDifference]:
    """The edit's difference from a tool result's ``findings`` (``{kind, path, detail}`` rows, ``JobResults``), or
    None when the change carries no ``assemblyDifference`` finding (SW-Agent could not read the assembly after the
    edit; it then reports ``assemblyCleanupEvidenceUnavailable``)."""
    rows = [_strict(row, ("kind", "path", "detail"), "A finding") for row in _list(findings, "The findings")]
    found = [row for row in rows if row["kind"] == DIFFERENCE_FINDING]
    if len(found) > 1:
        raise LocatorError("The change carries more than one assemblyDifference finding; one edit makes one.")
    return edit_difference(found[0]["detail"], document_ref) if found else None


def _difference_sentences(difference: EditDifference, *, equations_verified: bool = False) -> List[str]:
    out: List[str] = []
    for occurrence in difference.removed_components:
        out.append(f"The edit removed {occurrence.name}, which was in the assembly before it.")
    for _, name in difference.removed_mates:
        out.append(f"The edit removed the mate {name}, which was in the assembly before it.")
    for before, after in difference.changed_components:
        out.append(f"The edit changed {before.name} (its name, file, configuration, suppression or fixing): "
                   f"{_occurrence_change(before, after)}.")
    for _, name in difference.changed_mates:
        out.append(f"The edit changed the mate {name}.")
    for flag, words in ((difference.equations and not equations_verified, "the assembly's equations"),
                        (difference.features, "the assembly's own features"),
                        (difference.configurations, "the assembly's configurations")):
        if flag:
            out.append(f"The edit changed {words}.")
    return out


EquationAddition = Tuple[bool, str, str]  # global, local Equation Manager name, expression


def _verified_equation_additions(receipt: Mapping[str, Any], params: Mapping[str, Any], difference: EditDifference,
                                 expected: Sequence[EquationAddition],
                                 known_mates: Sequence[Tuple[Optional[str], str]]) -> Tuple[bool, Optional[str]]:
    if not expected:
        if "addedEquations" in receipt:
            return False, "SW-Agent reported equation additions the edit did not request."
        return False, None
    verified_route = (
        receipt.get("stage"), receipt.get("route"), receipt.get("writeContract"),
        receipt.get("recoveryPolicy"), receipt.get("outcome"),
    ) == ("verified", "live-assembly-edit", "agent-v1", "agent-managed", "success")
    if (not verified_route or receipt.get("actDispatched") is not True
            or not difference.equations or params.get("expectNoNetChange") is True):
        return False, "SW-Agent did not verify the requested assembly equation additions on the live edit route."

    rows = receipt.get("addedEquations")
    if not isinstance(rows, list) or len(rows) != len(expected):
        return False, "SW-Agent did not report exactly the requested assembly equation additions."
    if len({name.casefold() for _, name, _ in expected}) != len(expected):
        return False, "The requested assembly equations do not have unique targets."
    for row, (is_global, name, expression) in zip(rows, expected):
        if not isinstance(row, Mapping) or set(row) != {"text", "global"} or row["global"] is not is_global:
            return False, "SW-Agent reported a malformed or unexpected assembly equation addition."
        text = row["text"]
        if not isinstance(text, str) or any(ord(character) < 32 or ord(character) == 127 for character in text):
            return False, "SW-Agent reported unreadable assembly equation text."
        try:
            actual_name, actual_expression = split_equation(text)
        except EquationError:
            return False, "SW-Agent reported unreadable assembly equation text."
        if (actual_name, actual_expression.strip(" ")) != (name, expression.strip(" ")):
            return False, f"The verified assembly equation does not match the requested addition {name!r}."
        if not is_global:
            mate = name.partition("@")[2]
            matches = [(token, native) for token, native in difference.created_mates
                       if native.casefold() == mate.casefold()]
            if len(matches) != 1 or matches[0][1] != mate:
                return False, f"SW-Agent did not identify a unique new mate for the equation {name!r}."
            token = matches[0][0]
            if (sum(identity == token for identity, _ in difference.created_mates) != 1
                    or any(identity == token or native.casefold() == mate.casefold() for identity, native in known_mates)):
                return False, f"SW-Agent did not identify a unique new mate for the equation {name!r}."
    return True, None


def judge_edit_receipt(receipt: Mapping[str, Any], document_ref: str, params: Mapping[str, Any],
                       box_components: Sequence[str], *,
                       expected_equations: Sequence[EquationAddition] = (),
                       known_mates: Sequence[Tuple[Optional[str], str]] = ()) -> EditOutcome:
    """The receipt of a live assembly edit of ``document_ref`` sent with ``params`` (SW-Agent's own result, as
    ``AgentWriteAct.Assembly`` returns it), said for the tool.

    SW-Agent returns a receipt only for an edit that passed its own preservation check, which matches ``mayChange``
    by persistent id; Python can compare identity texts only. So moves are not judged again here: each is said, as
    the edit let it. What would contradict the check (an existing item removed or changed, the equations, features or
    configurations changed, or a move when ``mayChange`` was empty) is a problem. The one permitted equation delta
    is a verified native addition matching each requested equation in order, with every link on a newly created mate.
    Said in the result (``notes``): each move; every component the turn test carried round and that came back that is not a box gear or one this edit created (``returned``); box gears not found in the receipt's
    components under the identity text the box holds (``unresolved``: SW-Agent must resolve them, and until it does
    the returned components cannot be told from the box's gears, so they are ``unclassified``, not ``carried``); the
    component documents that were dirty before the edit and so are not in the checked copy (``unprotected``); those
    the edit left modified (``dirtyComponents``); and that the edit set the assembly's save flag."""
    if not isinstance(receipt, Mapping):
        raise LocatorError("The live edit's receipt is not an object.")
    missing = [k for k in RECEIPT_KEYS if k not in receipt]
    if missing:
        raise LocatorError(f"The live edit's receipt lacks {', '.join(missing)}, so it is not the receipt of "
                           "SW-Agent's live assembly edit.")
    preserve, allowed = _sent_params(params, document_ref)
    if not preserve:
        raise LocatorError("The edit was not sent with preserveExisting, as every gear edit is, so its receipt says "
                           "nothing about what of the user's was kept.")
    box = {parse_identity(t, document_ref, COMPONENT).text for t in box_components}
    changed = _strict(receipt["changed"], CHANGED_KEYS, "The receipt's changed")
    difference = _difference(receipt["created"], receipt["removed"], changed["components"], changed["mates"],
                             receipt["moved"], changed["equations"], changed["features"], changed["configurations"],
                             document_ref, "The receipt's")
    returned = _pairs(receipt["returned"], document_ref, "The receipt's returned")
    occurrences = tuple(occurrence_from_data(o, document_ref)
                        for o in _list(receipt["occurrences"], "The receipt's occurrences"))
    names: Dict[str, List[str]] = {}
    for key in ("unprotected", "dirtyComponents"):
        value = _list(receipt[key], f"The receipt's {key}")
        if not all(isinstance(n, str) for n in value):
            raise LocatorError(f"The receipt's {key} is not a list of component names.")
        names[key] = value
    save_flag_set = _flag(receipt["saveFlagSet"], "The receipt's saveFlagSet")

    contradiction = ("; SW-Agent returns a receipt only for an edit that kept everything existing, so this receipt "
                     "contradicts itself and is not taken as clean.")
    equations_verified, equation_problem = _verified_equation_additions(
        receipt, params, difference, expected_equations, known_mates)
    problems = [s[:-1] + contradiction for s in _difference_sentences(difference, equations_verified=equations_verified)]
    if equation_problem:
        problems.append(equation_problem)
    notes: List[str] = []
    for before, after in difference.moved:
        how = motion_words(before.transform, after.transform, before.name)
        if not allowed:
            problems.append(f"{before.name} moved ({how}), though the edit let nothing move{contradiction}")
        elif before.identity.text in allowed:
            notes.append(f"{before.name} moved, as the edit let it: {how}.")
        else:
            notes.append(f"{before.name} moved, as the edit let it: {how}. SW-Agent matched it to mayChange by "
                         "persistent id; its identity text is not the one the box sent.")
    present = {o.identity.text for o in occurrences}
    unresolved = tuple(t for t in sorted(box) if t not in present)
    ours = box | {o.identity.text for o in difference.created_components}
    others = [before.name for before, _ in returned if before.identity.text not in ours]
    carried, unclassified = ((), tuple(others)) if unresolved else (tuple(others), ())
    if unresolved:
        notes.append(f"{len(unresolved)} of the box's gears in this assembly {'is' if len(unresolved) == 1 else 'are'}"
                     " not among the receipt's components under the identity the box holds; SW-Agent must resolve "
                     "that identity before the box relies on it, and it is not looked for by name.")
    if carried:
        notes.append("Carried round by the turn test and back where they were: " + ", ".join(carried) + ".")
    if unclassified:
        notes.append("Turned and back where they were, not told apart from the box's gears until their identities "
                     "are resolved: " + ", ".join(unclassified) + ".")
    if names["unprotected"]:
        notes.append("These components' documents had unsaved changes before the edit, so SW-Agent's checked copy "
                     "does not hold them: " + ", ".join(names["unprotected"]) + ".")
    if names["dirtyComponents"]:
        notes.append("The edit left these components' documents with unsaved changes: "
                     + ", ".join(names["dirtyComponents"]) + ".")
    if save_flag_set:
        notes.append("The edit marked the assembly modified; SolidWorks has no call that clears that, and the file on "
                     "disk is unchanged.")
    return EditOutcome(created_components=difference.created_components, created_mates=difference.created_mates,
                       carried=carried, unclassified=unclassified, unresolved=unresolved, problems=tuple(problems),
                       notes=tuple(notes), occurrences=occurrences)


def describe_failed_edit(difference: EditDifference, document_ref: str, params: Mapping[str, Any]) -> EditOutcome:
    """What a failed live edit did, from its ``assemblyDifference`` (:func:`edit_difference`), for the result that
    reports the failure and asks SW-Agent to remove what it created (PLAN-MCP §2.5). SW-Agent's own error says why
    the change failed; this says what it left: what it created (``created_*``, which cleanup removes), and as
    ``problems`` what it removed or changed and every move not of a component ``mayChange`` named by that exact text,
    with how it moved. Cleanup moves nothing back."""
    _, allowed = _sent_params(params, document_ref)
    problems = _difference_sentences(difference)
    notes: List[str] = []
    for before, after in difference.moved:
        how = motion_words(before.transform, after.transform, before.name)
        if before.identity.text in allowed:
            notes.append(f"{before.name}, one of the gears the edit let move, moved: {how}.")
        else:
            problems.append(f"{before.name} moved and was not let move by the identity the edit sent: {how}.")
    return EditOutcome(created_components=difference.created_components, created_mates=difference.created_mates,
                       problems=tuple(problems), notes=tuple(notes))


def _occurrence_change(before: Occurrence, after: Occurrence) -> str:
    fields_ = [("name", before.name, after.name), ("path", before.path, after.path),
               ("configuration", before.configuration, after.configuration),
               ("suppression", before.suppression, after.suppression), ("fixed", before.fixed, after.fixed),
               ("virtual", before.virtual, after.virtual)]
    said = [f"{k} {a!r} to {b!r}" for k, a, b in fields_ if a != b]
    return ", ".join(said) or "its loaded state"
