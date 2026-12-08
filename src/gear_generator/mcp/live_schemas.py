"""The live gear tools as ``tools/list`` gives them when the server runs with ``--live`` (PLAN-MCP §1.2, M5).

``gear_make``, ``gear_save`` and ``gear_discard`` send jobs through SW-Agent's service pipe under the agent's grant;
``gear_job`` connects that pipe, reports and polls the jobs, and recovers one whose answer was lost. Each definition
keeps the rules :mod:`.schemas` keeps (the ``gear_`` prefix, a description under 2,048 characters, only the keywords
:func:`schemas.check` reads), and its ``_meta`` says it needs SolidWorks and the most it asks of SW-Agent's gate.
"""

from __future__ import annotations

from typing import Any, Dict, List

from . import schemas
from .live_config import MAX_WAIT

WAIT = {"type": "integer", "minimum": 0, "maximum": MAX_WAIT,
        "description": "How long this call waits for SW-Agent before it answers pending with the job id, seconds. "
                       "Blank: the server's setting (120)."}
GEAR_ID = schemas._id("The gear's id in this session.")


def _meta(effects: str, minutes: int) -> Dict[str, Any]:
    return {"sw-agent/needsSolidWorks": True, "sw-agent/timeoutMinutes": minutes, "sw-agent/effects": effects}


_GRANT = ("Needs a grant: call gear_job {action: connect}, then SW-Agent's sw_grant_service {service: "
          "\"gear-generator\", effects: \"modifies-models\"} (Developer extensions on), and hand it over with gear_box "
          "{action: grant}.")

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "gear_make",
        "title": "Build one gear part",
        "description": (
            "Build one gear as a parametric part in a new, untitled SolidWorks document, through SW-Agent's "
            "isolated part creation (no tray approval) and Gear Generator's worker library: globals in the Equation "
            "Manager, every dimension linked, rebuilt once, every global read back against the maths. The gear is "
            "given as in gear_describe, with an id. Only gear forms whose C# build is qualified (equivalence evidence "
            "in the server's capabilities file) are sent; any other is refused by name, nothing sent. Returns the "
            "documentRef, title, change id, sizes, warnings, features, volume read, and saved: false. Nothing is "
            "saved: gear_save does that. A build that outlasts waitSeconds answers pending with its job id: poll it "
            "with gear_job. " + _GRANT),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": GEAR_ID,
                **schemas.GEAR_FIELDS,
                "process": schemas.PROCESS,
                "nozzleMm": schemas.NOZZLE,
                "allowableMpa": schemas.ALLOWABLE,
                "mateTeeth": {"type": "integer", "description": "Bevel only: the mating gear's teeth."},
                "shaftAngleDeg": schemas._number("Bevel only: degrees between the shafts. Blank: 90."),
                "waitSeconds": WAIT,
            },
            "required": ["id", "module", "teeth", "faceWidthMm"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False,
                        "openWorldHint": True},
        "_meta": _meta("edits-open-document", 10),
    },
    {
        "name": "gear_save",
        "title": "Save built gears",
        "description": (
            "Give gears this session built their first files, in one SW-Agent first-save set: one tray approval "
            "lists every file; the user answers it in SW-Agent's tray. Each gear is saved as <its stem>.SLDPRT in "
            "folder, an existing Windows folder (C:\\...), given the first time and remembered. A file already there "
            "is refused before anything is sent: nothing is ever saved over a file. Each gear's document is first "
            "described again by its documentRef; one SW-Agent no longer finds is marked gone, and the gear must be "
            "made again. While the user has not answered, the call answers pending with the job id: poll it with "
            "gear_job. " + _GRANT),
        "inputSchema": {
            "type": "object",
            "properties": {
                "gears": {"type": "array", "items": GEAR_ID, "minItems": 1, "maxItems": 32,
                          "description": "The ids of built, unsaved gears."},
                "folder": {"type": "string", "format": "sw-path", "minLength": 1, "maxLength": 260,
                           "description": "An existing folder, C:\\... Blank: the folder of the last save."},
                "waitSeconds": WAIT,
            },
            "required": ["gears"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False,
                        "openWorldHint": True},
        "_meta": _meta("writes-new-files", 10),
    },
    {
        "name": "gear_discard",
        "title": "Close a gear's unsaved part",
        "description": (
            "Ask SW-Agent to close the untitled document a gear_make left, by the change that made it "
            "(sw_cleanup_change): a built gear not wanted, or a build that failed and was retained. SW-Agent "
            "confirms the cleanup in its tray and closes only what that change created, and only while it is as the "
            "change left it; anything else is retained and named. Give the gear's id, or the changeId a gear_make "
            "returned. A saved gear is not discarded: its file is the user's. While the user has not answered, the "
            "call answers pending with the job id: poll it with gear_job. " + _GRANT),
        "inputSchema": {
            "type": "object",
            "properties": {
                "gear": GEAR_ID,
                "changeId": {"type": "string", "pattern": r"^c_[0-7][0-9A-HJKMNP-TV-Z]{25}$",
                             "description": "The change a gear_make returned."},
                "waitSeconds": WAIT,
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False,
                        "openWorldHint": True},
        "_meta": _meta("edits-open-document", 5),
    },
    {
        "name": "gear_job",
        "title": "Gear jobs and the SW-Agent link",
        "description": (
            "The live link to SW-Agent and this session's gear jobs. action connect opens SW-Agent's service pipe as "
            "service gear-generator, which sw_grant_service needs before it can mint a grant for it. action status "
            "(the default) with jobId polls that job, waiting up to waitSeconds, and lands its result (a gear built, "
            "saved, or closed); with no jobId it lists the link, whether a grant is held, the qualified gear forms, "
            "every gear built and every job sent. action cancel asks SW-Agent to cancel a job (poll for its end). "
            "action recover asks SW-Agent again, by its requestKey, for a job whose answer was lost: the same "
            "request, byte for byte, which SW-Agent answers with the job it recorded; nothing is ever sent twice."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": schemas._word(("status", "connect", "cancel", "recover"), "Blank: status.",
                                        default="status"),
                "jobId": {"type": "string", "pattern": r"^j_[0-7][0-9A-HJKMNP-TV-Z]{25}$",
                          "description": "status and cancel: a job id a gear tool returned."},
                "requestKey": {"type": "string", "pattern": r"^[A-Za-z0-9._-]{1,128}$",
                               "description": "recover: the request key of a job whose answer was lost."},
                "waitSeconds": WAIT,
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True,
                        "openWorldHint": True},
        "_meta": _meta("read-only", 10),
    },
]

TOOL_NAMES = tuple(t["name"] for t in TOOLS)
BY_NAME: Dict[str, Dict[str, Any]] = {t["name"]: t for t in TOOLS}


def save_definition(*, assembly: bool, frame: bool) -> dict:
    """Advertise only the qualified first-save selectors."""
    base = BY_NAME["gear_save"]
    if not (assembly or frame):
        return base
    schema = base["inputSchema"]
    description = base["description"]
    properties = dict(schema["properties"])
    selectors = [{"required": ["gears"]}]
    if frame:
        properties["frame"] = {"type": "boolean", "enum": [True]}
        selectors.append({"required": ["frame"]})
        description += " Include frame: true to first-save this session's layout part, alone or with gears."
    if assembly:
        properties["assembly"] = {"type": "boolean", "enum": [True]}
        selectors.append({"required": ["assembly"]})
        description += (" Use assembly: true by itself to first-save this session's newly created untitled assembly. "
                        "The file uses the box name as its stem (Assembly when blank). A verified assembly save "
                        "creates a gear-box sidecar beside it.")
    return {**base, "description": description, "title": "First-save owned documents",
            "inputSchema": {**schema, "required": [], "properties": properties, "anyOf": selectors}}


def installed_definition(definition: Dict[str, Any]) -> Dict[str, Any]:
    if definition["name"] != "gear_job":
        return {**definition, "description": definition["description"].replace(_GRANT, "").strip()}
    schema = definition["inputSchema"]
    return {
        **definition,
        "description": (
            "List this chat's gear jobs and qualified CAD tools. With jobId, status waits for the job and "
            "applies its result to this chat's box. Use cancel with jobId to ask SW-Agent to stop a job."
        ),
        "inputSchema": {**schema, "properties": {
            "action": schemas._word(("status", "cancel"), "Blank: status.", default="status"),
            "jobId": schema["properties"]["jobId"],
            "waitSeconds": WAIT,
        }},
    }
