"""The assembly tools as ``tools/list`` gives them when the capabilities record qualifies a step of theirs (PLAN-MCP
§1.2, M5 over M2 and M3's plans).

``gear_assembly``, ``gear_place`` and ``gear_mesh`` are listed once any of the layout, create, place, read or mesh
steps is qualified, ``gear_selection`` once the selection read is (``live_config.Capabilities.assembly_tools``); a
listed tool still refuses, by name and before sending anything, a combination its step's evidence does not cover.
``gear_check`` requires a qualified read and at least one inspection mode. ``gear_attach`` requires qualified face attachment and reads.

Each definition keeps :mod:`.schemas`' rules (the ``gear_`` prefix, a description under 2,048 characters, only the
keywords :func:`schemas.check` reads), as :mod:`.live_schemas` does.
"""

from __future__ import annotations

from typing import Any, Dict, List

from . import schemas
from .live_schemas import GEAR_ID, WAIT, _GRANT, _meta

DOCUMENT_REF = {"type": "string", "pattern": r"^document:[0-9A-Fa-f]{32}$",
                "description": "An open assembly's documentRef, as sw_describe_document gives it. Blank: the box's "
                               "assembly."}

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "gear_assembly",
        "title": "Start a gear assembly",
        "description": (
            "The session's gear assembly. action new holds shafts (or the box's own, from gear_box) as the assembly's "
            "and builds the layout part, one axis per shaft, as a new untitled part through SW-Agent's isolated part "
            "creation; save it with gear_save {gears: [\"layout\"]} before the first gear_place, which makes the "
            "assembly with the layout part fixed at its origin. Gear rows and meshes of the box are kept. action get "
            "returns the assembly as held: shafts, what was placed and meshed, and the components and mates SW-Agent's "
            "receipts named. With qualified face attachment, action use binds an open assembly by documentRef and reports the existing components and their frames. After an edit that failed once "
            "it reached SolidWorks, or one whose answer could not be read, the assembly is held: no gear_place or "
            "gear_mesh is sent until action reconcile reads the assembly through SW-Agent (a read-only job) and finds "
            "its components, mates and placed gears as the session holds them. Only steps the capabilities file says "
            "are qualified are sent; any other is refused by name, nothing sent. " + _GRANT),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": schemas._word(("new", "get", "use", "reconcile"), "Blank: get.", default="get"),
                "shafts": {"type": "array", "items": schemas.SHAFT, "minItems": 1, "maxItems": schemas.MAX_ITEMS,
                           "description": "new: the shafts, in the assembly's frame. Blank: the box's."},
                "assembly": DOCUMENT_REF,
                "waitSeconds": WAIT,
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False,
                        "openWorldHint": True},
        "_meta": _meta("edits-open-document", 10),
    },
    {
        "name": "gear_place",
        "title": "Place a saved gear",
        "description": (
            "Insert one saved gear (gear_make, then gear_save) into the session's assembly and put it on its frame: "
            "onShaft with atMm along it (mm from the shaft's point to the middle of the face), or atPointMm with axis "
            "(held fixed: the layout part has no axis there). Turned by turnDeg, or by phaseTo a gear placed already "
            "so its teeth sit in that gear's spaces. hold turning: on its shaft's axis, free to turn; fixed: fixed. "
            "The first placement makes the assembly (SW-Agent's assembly creation), later ones edit it (SW-Agent's "
            "live assembly edit, which fails the change if anything else moved). The checks run first and what they "
            "find is said, not refused; gear_mesh refuses a mesh that does not work. Returns the component, the frame "
            "read back and the turn used. A change that fails is reported with what SW-Agent kept, and an edit's "
            "leftovers are given to sw_cleanup_change at once. " + _GRANT),
        "inputSchema": {
            "type": "object",
            "properties": {
                "gear": GEAR_ID,
                "onShaft": schemas._id("The shaft to put it on. Blank: the box's row's."),
                "atMm": schemas._number("Along the shaft from its point, mm. Blank: the box's row's, or 0."),
                "atPointMm": {**schemas.VECTOR, "description": "Or a point [x, y, z] mm: the middle of the face."},
                "axis": {"anyOf": [{"type": "string", "enum": list(schemas.AXIS_WORDS)}, schemas.VECTOR],
                         "description": "With atPointMm: Z+ … Y-, or a direction [dx, dy, dz]."},
                "turnDeg": schemas._number("Turn about its own axis, degrees. Blank: 0, or phaseTo's."),
                "phaseTo": schemas._id("A gear placed already, whose teeth this gear's spaces meet."),
                "hold": schemas._word(("turning", "fixed"), "Blank: turning.", default="turning"),
                "waitSeconds": WAIT,
            },
            "required": ["gear"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False,
                        "openWorldHint": True},
        "_meta": _meta("edits-open-document", 10),
    },
    {
        "name": "gear_mesh",
        "title": "Mesh two placed gears",
        "description": (
            "Mesh two placed gears, a and b. First the assembly is read (a read-only job) and the checks are made on "
            "the frames SolidWorks holds: same module and pressure angle, centre distance against the needed one, "
            "face overlap, phase. A mesh that does not work is refused with the checks' sentences and fixes, nothing "
            "changed. The first version meshes parallel gears (a pinion in a ring included) and a bevel pair at 90 "
            "degrees and refuses any other by name. Then, in one SW-Agent live assembly edit: the gear mate at the "
            "tooth ratio, its sense read and remade with the other Flip when wrong, and unless turnTest is false the "
            "turn test: one gear driven turnTestDeg (blank 30), every gear of its train read against the kinematics, "
            "everything put back. A mesh that fails its test fails, and what the change made is given to "
            "sw_cleanup_change at once. " + _GRANT),
        "inputSchema": {
            "type": "object",
            "properties": {
                "a": GEAR_ID,
                "b": GEAR_ID,
                "turnTest": {"type": "boolean", "default": True, "description": "Blank: true."},
                "turnTestDeg": schemas._number("The drive's step, degrees, more than 0 and under 90. Blank: 30.",
                                               exclusiveMinimum=0, maximum=89.999),
                "waitSeconds": WAIT,
            },
            "required": ["a", "b"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False,
                        "openWorldHint": True},
        "_meta": _meta("edits-open-document", 15),
    },
    {
        "name": "gear_selection",
        "title": "Read the selected faces",
        "description": (
            "Read the faces and edges the user has selected in an open assembly, changing nothing (a read-only job): "
            "for each, its component, whether it is a cylinder, a plane or a circular edge, its axis or outward "
            "normal and a point in the assembly's frame in mm, its radius, and a locator id the server keeps it by "
            "(with SolidWorks' reference to it, which is never shown). For each two axes (cylinders, circles): whether "
            "they are parallel and how far apart. assembly is the open assembly's documentRef (sw_describe_document); "
            "blank, the box's. An item that is none of those, or not of a top-level component, is listed with the "
            "reason. Qualified gear_attach uses the cylinder and plane locators. " + _GRANT),
        "inputSchema": {
            "type": "object",
            "properties": {
                "assembly": DOCUMENT_REF,
                "waitSeconds": WAIT,
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True,
                        "openWorldHint": True},
        "_meta": _meta("read-only", 5),
    },
    {
        "name": "gear_attach",
        "title": "Attach a saved gear to two faces",
        "description": (
            "Insert one saved gear into the session's open assembly. Use a cylinder face locator for axis and a "
            "planar face locator for face, both from gear_selection. The faces are reread before the edit. The gear "
            "is seated at offsetMm along the outward normal, with initial turnDeg if supplied, and left free to turn. "
            "With separate phaseTo evidence, set the initial turn from a placed gear instead of turnDeg. "
            "All existing components are protected. Circular-edge attachment, meshWith, and turnTest are unavailable. " + _GRANT),
        "inputSchema": {
            "type": "object",
            "properties": {
                "assembly": DOCUMENT_REF,
                "gear": GEAR_ID,
                "axis": schemas._id("The cylinder face locator returned by gear_selection."),
                "face": schemas._id("The planar face locator returned by gear_selection."),
                "offsetMm": schemas._number("Distance from the face along its outward normal, mm. Blank: 0."),
                "turnDeg": schemas._number("Initial turn about the axis, degrees. Blank: 0."),
                "phaseTo": GEAR_ID,
                "meshWith": GEAR_ID,
                "turnTest": {"type": "boolean"},
                "turnTestDeg": schemas._number("Drive angle in degrees."),
                "waitSeconds": WAIT,
            },
            "required": ["gear", "axis", "face"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False,
                        "openWorldHint": True},
        "_meta": _meta("edits-open-document", 10),
    },
    {
        "name": "gear_check",
        "title": "Check the recorded gear assembly",
        "description": (
            "Inspect the live assembly recorded by the session. Optionally confirm its documentRef with assembly. "
            "Set interference true to check for clashes at the starting position and report components, gears and "
            "volume. Set turn to drive one placed gear through angleDeg (default 30), compare the train's motion "
            "against its ratios, and restore it. Request either or both checks. A read verifies the live assembly "
            "first. The inspection uses a live change that must restore the assembly and its selection. SolidWorks "
            "may mark the assembly modified. The assembly is never saved. " + _GRANT),
        "inputSchema": {
            "type": "object",
            "properties": {
                "assembly": DOCUMENT_REF,
                "interference": {"type": "boolean", "description": "Check for interference at the starting position."},
                "turn": {
                    "type": "object",
                    "properties": {
                        "drive": GEAR_ID,
                        "angleDeg": schemas._number("Drive angle in degrees. Blank: 30.",
                                                    exclusiveMinimum=0, exclusiveMaximum=90),
                    },
                    "required": ["drive"],
                    "additionalProperties": False,
                },
                "waitSeconds": WAIT,
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False,
                        "openWorldHint": True},
        "_meta": _meta("edits-open-document", 15),
    },
]

TOOL_NAMES = tuple(t["name"] for t in TOOLS)
BY_NAME: Dict[str, Dict[str, Any]] = {t["name"]: t for t in TOOLS}
