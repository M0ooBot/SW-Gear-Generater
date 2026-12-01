"""Planning ``gear_attach`` (docs/PLAN-MCP.md §1.2, §1.5 steps 7 and 8, §2.3; phase M3): where a gear goes when it is
put on the user's cylinder and held off the user's face, which mates say so, which components the edit lets move,
and whether the frame SolidWorks reads back afterwards is that place.

Pure, and separate from the incremental assembly plans (``gear_place``, ``gear_mesh``) and from the design-time MCP
tools. :mod:`.attach_service` serializes a plain cylindrical-face and planar-face plan for the development
worker's live assembly edit after rechecking its locators.

**The geometry.** A gear's part has its origin at the centre of its front face, its own +Z along its axis and its
blank extruded from the front face along +Z (``geometry.Placed.origin``, ``findings.EXTRUDE_Z_SIGN``). Attached, its
``Gear Axis`` lies on the user's cylinder's axis and its origin, the centre of its front face, is ``offsetMm`` off the
user's face, on the face's outward side, the blank running on away from the face. So the gear's axis is the face's
outward normal, and its origin is where the cylinder's axis meets the face, moved ``offsetMm`` along that normal.
That needs the cylinder's axis square to the face; anything else is refused, as is a bevel gear (its origin is its
pitch apex, not a face, ``Placed.origin``, and nothing says where a user's face puts an apex) and a negative offset
(the gear would be inside the user's part).

**What is measured, and what is not** (:data:`UNPROVEN` says it in the plan). Probe ``shaft_axis_mates``
(``findings.py:495-516``) held the *gear's* cylindrical face concentric to the *layout part's* axis, on 2026 and on
2024 (``probe/results/sw2024/probe-results-20261114-071324.json``, 32.5.0: "face concentric" held, g5 and g6), and
SolidWorks refused a concentric mate between two axes (``findings.AXIS_CONCENTRIC_REFUSED``). An attach needs the
reverse pairing, the gear's ``Gear Axis`` to the *user's* cylindrical face, because the user's hole has no axis
feature; that pairing has not been probed. Along the axis the same probe found that the gear's Front plane at a
distance from a plane, Flip off, put the gear on the wrong side (12 and 14 mm off, on both versions), and that what
held is a distance from the gear's origin (its front-face centre) to the plane (``findings.AXIAL_MATE_ROUTE``,
"origin distance"), coincident at nought. So the attach plans that route, to the user's *face*, which no probe has
used as the plane; an offset of nought is a coincident point on it. :func:`check_attached` is what catches a gear
turned over or on the wrong side, from the frame read back. When turnDeg is explicit, the initial angle is checked
while the mate leaves the gear free to turn afterwards.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .. import findings
from ..workbook import geometry
from ..workbook.layout import Frame
from .locators import (CYLINDER, DIRECTION_TOLERANCE, LENGTH_TOLERANCE_MM, PLANE, Cylinder, Locator, LocatorError,
                       Occurrence, Plane, Vec3, live_edit_params)

GEAR_AXIS = "Gear Axis"          # the gear part's own axis feature (swcom.py:2319; motion.py's AXIS mates)
GEAR_ORIGIN = "origin"           # the gear's origin, its front-face centre (motion.py's ALONG mates: "<h>:origin")
CONCENTRIC = "concentric"        # PLAN-MCP §3: the kind base.Mate gains
POINT_DISTANCE = "point distance"   # base.Mate's kinds, as motion.py makes the ALONG mate
POINT = "point"

#: What an attach plan rests on that no probe has shown, said in every plan so a result never claims more.
UNPROVEN = (
    "The gear's Gear Axis concentric to the user's cylindrical face is unprobed: shaft_axis_mates held the reverse "
    "pairing (the gear's cylindrical face to a layout axis) on 2026 and 2024.",
    "The gear's origin at a distance from, or coincident with, the user's planar face is unprobed: shaft_axis_mates "
    "measured that route to the layout part's Front plane on 2026 and 2024, not to a face.",
    "Finding the user's faces again by their references is unprobed from a face the user selected (PLAN-MCP §1.3).",
)


@dataclass(frozen=True)
class PlannedMate:
    """One mate of an attach, as data: ``a`` the gear's reference (``<handle>:Gear Axis``, ``<handle>:origin``),
    ``b`` the user's (``ext:<locator id>``), ``value_mm`` the distance for a point distance."""

    id: str
    kind: str
    a: str
    b: str
    value_mm: float = 0.0


@dataclass(frozen=True)
class AttachPlan:
    """Everything ``gear_attach`` decides before its job: where the gear goes (``frame``: rotation by rows and origin
    in mm, the frame it is put at before it is mated), its axis and origin as the mates will hold them, the mates, the
    locators they name, the live edit's ``params``, and what of it no probe has shown (:data:`UNPROVEN`)."""

    gear: str
    handle: str
    frame: Frame
    axis: Vec3
    origin: Vec3
    mates: Tuple[PlannedMate, ...]
    locators: Tuple[Locator, ...]
    params: Dict[str, Any]
    unproven: Tuple[str, ...] = UNPROVEN


def _dot(u: Sequence[float], v: Sequence[float]) -> float:
    return u[0] * v[0] + u[1] * v[1] + u[2] * v[2]


def _cross(u: Sequence[float], v: Sequence[float]) -> Vec3:
    return (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])


def _norm(u: Sequence[float]) -> float:
    return math.sqrt(_dot(u, u))


def _mm(v: Sequence[float]) -> str:
    return "(" + ", ".join(f"{x:.6f}" for x in v) + ")"


def attach_frame(cylinder: Cylinder, face: Plane, offset_mm: float, turn_deg: float = 0.0) -> Tuple[Frame, Vec3, Vec3]:
    """``(frame, axis, origin)`` of a gear on ``cylinder``'s axis with its front face ``offset_mm`` off ``face``, in
    the assembly's frame, mm. ``frame`` is ``geometry.base_frame(axis) · rot_z(turn)`` at ``origin``, the way
    ``layout.frame`` places a gear. Refused, by a sentence, unless the cylinder's axis is square to the face (to
    :data:`DIRECTION_TOLERANCE`) and the offset is a finite number of no less than nought."""
    if isinstance(offset_mm, bool) or not isinstance(offset_mm, (int, float)) or not math.isfinite(offset_mm):
        raise LocatorError(f"offsetMm must be a number of millimetres, not {offset_mm!r}.")
    if offset_mm < 0:
        raise LocatorError(f"offsetMm is {offset_mm!r}: a negative offset would put the gear inside the part whose "
                           "face it is held off.")
    if isinstance(turn_deg, bool) or not isinstance(turn_deg, (int, float)) or not math.isfinite(turn_deg):
        raise LocatorError(f"turnDeg must be a number of degrees, not {turn_deg!r}.")
    if findings.EXTRUDE_Z_SIGN != 1:
        raise LocatorError("findings.EXTRUDE_Z_SIGN is not 1, so a gear's blank does not run along its own +Z and the "
                           "side of the face it would sit on cannot be worked out.")
    off_square = _norm(_cross(cylinder.axis, face.normal))
    if off_square > DIRECTION_TOLERANCE:
        tilt = math.degrees(math.asin(min(1.0, off_square)))
        raise LocatorError(f"The cylinder's axis is {tilt:.6f}° off square to the face, so a gear on that axis cannot "
                           "lie flat off that face; choose a face square to the hole or shaft.")
    axis = face.normal
    # The cylinder's axis meets the face where n·(p + t·u) = d; u is ±n, so n·u is ±1.
    t = (face.distance - _dot(face.normal, cylinder.point)) / _dot(face.normal, cylinder.axis)
    meet = tuple(p + t * u for p, u in zip(cylinder.point, cylinder.axis))
    origin = tuple(m + offset_mm * n + 0.0 for m, n in zip(meet, axis))
    b = geometry.base_frame(axis)
    theta = math.radians(turn_deg)
    c, s = math.cos(theta), math.sin(theta)
    rz = (c, -s, 0.0, s, c, 0.0, 0.0, 0.0, 1.0)
    rows = tuple(b[i * 3] * rz[j] + b[i * 3 + 1] * rz[3 + j] + b[i * 3 + 2] * rz[6 + j] + 0.0
                 for i in range(3) for j in range(3))
    return Frame(rows, (origin[0], origin[1], origin[2])), (axis[0], axis[1], axis[2]), \
        (origin[0], origin[1], origin[2])


def plan_attach(gear: str, handle: str, axis: Locator, face: Locator, offset_mm: float, *, document_ref: str,
                box_components: Sequence[str], mesh_train: Sequence[str] = (),
                present: Optional[Sequence[Occurrence]] = None, turn_deg: float = 0.0,
                bevel: bool = False) -> AttachPlan:
    """The plan for attaching the gear ``gear`` (component ``handle`` in the job) to the user's cylinder ``axis`` and
    face ``face`` in the assembly ``document_ref``.

    Refused, by a sentence: a bevel gear; ``axis`` not a cylinder or ``face`` not a plane; the two locators the same,
    or read in another assembly; anything :func:`attach_frame` refuses; an axial route other than the measured one.

    The edit's ``params`` (:func:`~.locators.live_edit_params`) let move only what the edit turns: nothing for a plain
    attach, and for an attach that meshes, ``mesh_train``, the box's gears in the train it joins (each one of
    ``box_components``). The gear being attached is created by the edit, so it is not an existing component and needs
    no leave. Given ``present`` (the latest read's components), each of ``mesh_train`` must be in it by exact
    identity, since SW-Agent refuses the whole edit when one is absent."""
    if bevel:
        raise LocatorError(f"{gear} is a bevel gear, whose origin is its pitch apex and not a face, so where the "
                           "user's face puts it is not defined; a bevel gear is placed on a shaft, not attached.")
    if axis.kind != CYLINDER:
        raise LocatorError(f"The axis given for {gear} ({axis.ref}) is a {axis.kind}; a gear is put on a cylinder: a "
                           "hole or a shaft.")
    if face.kind != PLANE:
        raise LocatorError(f"The face given for {gear} ({face.ref}) is a {face.kind}; a gear is held off a planar "
                           "face.")
    if axis.id == face.id:
        raise LocatorError(f"The axis and the face given for {gear} are one locator, {axis.ref}.")
    for locator in (axis, face):
        if locator.component.document_ref != document_ref:
            raise LocatorError(f"{locator.ref} was read in another assembly ({locator.component.document_ref}), not "
                               f"{document_ref}.")
    route = getattr(findings, "AXIAL_MATE_ROUTE", None)
    if route != "origin distance":
        raise LocatorError(f"How a gear is held along its axis is findings.AXIAL_MATE_ROUTE = {route!r}; the attach "
                           "plans only the measured route, 'origin distance'.")
    frame, gear_axis, origin = attach_frame(axis.surface, face.surface, offset_mm, turn_deg)
    along = (PlannedMate("face", POINT_DISTANCE, f"{handle}:{GEAR_ORIGIN}", face.ref, float(offset_mm)) if offset_mm
             else PlannedMate("face", POINT, f"{handle}:{GEAR_ORIGIN}", face.ref))
    mates = (PlannedMate("axis", CONCENTRIC, f"{handle}:{GEAR_AXIS}", axis.ref), along)
    params = live_edit_params(document_ref, mesh_train, box_components, present=present)
    return AttachPlan(gear=gear, handle=handle, frame=frame, axis=gear_axis, origin=origin, mates=mates,
                      locators=(axis, face), params=params)


def turn_read_deg(plan: AttachPlan, read: Frame, turn_deg: float) -> float:
    """Read the gear's actual turn about its planned axis, in degrees modulo a whole turn."""
    r = read.rotation
    planned = plan.frame.rotation
    read_x = (r[0], r[3], r[6])
    cos = _dot((planned[0], planned[3], planned[6]), read_x)
    sin = _dot((planned[1], planned[4], planned[7]), read_x)
    return math.remainder(turn_deg + math.degrees(math.atan2(sin, cos)), 360.0)


def check_attached(plan: AttachPlan, read: Frame, *, turn_deg: Optional[float] = None,
                   turn_from: str = "turnDeg") -> List[str]:
    """Every way the frame SolidWorks read back for the attached gear is not where ``plan`` puts it, as sentences;
    empty when its own +Z is the planned axis (to :data:`DIRECTION_TOLERANCE`) and its origin the planned origin (to
    :data:`LENGTH_TOLERANCE_MM`). An explicit ``turn_deg`` also holds the read-back to the requested initial turn."""
    r = read.rotation
    own_z = (r[2], r[5], r[8])
    out: List[str] = []
    if _norm(_cross(own_z, plan.axis)) > DIRECTION_TOLERANCE or _dot(own_z, plan.axis) < 0:
        if _dot(own_z, plan.axis) < 0 and _norm(_cross(own_z, plan.axis)) <= DIRECTION_TOLERANCE:
            out.append(f"{plan.gear} sits turned over: its axis points {_mm(own_z)}, against the face's outward "
                       f"normal {_mm(plan.axis)}.")
        else:
            out.append(f"{plan.gear}'s axis points {_mm(own_z)}, not along {_mm(plan.axis)} as planned.")
    gap = _norm(tuple(a - b for a, b in zip(read.at, plan.origin)))
    if gap > LENGTH_TOLERANCE_MM:
        out.append(f"{plan.gear}'s origin is at {_mm(read.at)} mm, {gap:.6f} mm from {_mm(plan.origin)} mm where the "
                   "mates should hold it.")
    if turn_deg is not None and not out:
        actual = turn_read_deg(plan, read, turn_deg)
        requested = math.remainder(turn_deg, 360.0)
        if abs(math.radians(math.remainder(actual - requested, 360.0))) > DIRECTION_TOLERANCE:
            out.append(f"{plan.gear}'s initial turn reads {actual:.6f}°, expected {requested:.6f}° from {turn_from}.")
    return out
