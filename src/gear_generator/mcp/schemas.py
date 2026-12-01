"""The tools this server offers, as ``tools/list`` gives them, and the check every call's arguments pass first.

PLAN-MCP §1.1's design-time tools are the only ones offered (M5's design-time half): they need no SolidWorks and are
answered in the server. The SolidWorks tools of §1.2 are not offered until the phase that builds each through SW-Agent's
worker; :data:`LATER_TOOLS` says which, and a call to one is refused with that sentence, never simulated.

Every definition keeps SW-Agent's rules for an extension's tools (SPEC/09 X4): the ``gear_`` prefix, a name of at most
32 characters, a description under 2,048 characters (DESIGN §6.2), ``readOnlyHint`` or ``destructiveHint``, and
``_meta`` saying the tool needs no SolidWorks and asks for no more than ``read-only`` effects, so SW-Agent never gives
a call to it a grant. A path argument says ``"format": "sw-path"``, so SW-Agent translates a WSL caller's path once it
routes the calls (X5.6). Lengths are millimetres and angles degrees, with the unit in the field's name (§ Context).

:func:`check` holds arguments to a schema with the standard library alone (PLAN-MCP: no runtime dependency). It reads
the keywords in :data:`KEYWORDS` and no others; a test holds every definition here to that set, so a schema cannot ask
for a check this module would skip.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Mapping, Sequence

PREFIX = "gear_"
MAX_NAME = 32
MAX_DESCRIPTION = 2047          # "under 2,048 characters"
MAX_PART_NAME = 120
MAX_ITEMS = 64                  # shafts, gears or meshes in one box
MAX_ID = 32
# A tooth count, and the solver's tooth limits. The app sets none; one is needed because a call is answered before the
# next is read, and a span reading or a solver's search grows with the count (a 10**9-tooth gear took ~1,000 s, a
# maxTeeth of 10**7 longer). Measured on 2026-12-01: at 1,000 every design-time tool answers in under 1 s (a crossed
# pair's solve is the slowest, 0.9 s); 1,000 teeth is far past any gear SolidWorks or a printer is asked for.
MAX_TEETH = 1000
GRANT_MINUTES = 10              # sw_grant_service's default lifetime; at most 60 (SPEC/09 X1)
MAX_GRANT_MINUTES = 60

# The keywords :func:`check` understands. Annotations (title, description, default, format) change no verdict.
KEYWORDS = frozenset({
    "type", "enum", "properties", "required", "additionalProperties", "items", "minItems", "maxItems", "minimum",
    "maximum", "exclusiveMinimum", "exclusiveMaximum", "minLength", "maxLength", "pattern", "anyOf",
    "title", "description", "default", "format",
})

# -- pieces the tools share --------------------------------------------------------------------------------------------

ID_PATTERN = r"^[A-Za-z0-9_-]+$"          # workbook.schema.NAME_PATTERN: a name SolidWorks and Windows can hold
KINDS = ("spur", "helical", "herringbone", "bevel")
SIDES = ("external", "internal")
DRIVES = ("round", "D", "flat")         # "D" and "flat" are one drive: a D-shaped hole for a shaft with a flat
FLANKS = ("involute", "arcs")
HANDS = ("right", "left")
PROCESSES = ("printed", "machined")
ROLES = ("input", "output", "fixed")
AXIS_WORDS = ("Z+", "Z-", "X+", "X-", "Y+", "Y-")
PAIR_MESHES = ("external", "internal", "crossed", "bevel")
PAIR_KINDS = ("spur", "helical", "herringbone")
SERIES = ("1", "1+2", "1+2+fine")
# A ratio typed as text: a number, or two with a colon ("3:1"). Letters other than an exponent's are refused here, so
# the app's parser, which quotes text it cannot read, is only ever given figures (``spec.parse_ratio``).
RATIO_PATTERN = r"^[0-9eE.,:+\s\u2212-]+$"


def _number(description: str, **extra: Any) -> Dict[str, Any]:
    return {"type": "number", "description": description, **extra}


def _word(words: Sequence[str], description: str, **extra: Any) -> Dict[str, Any]:
    return {"type": "string", "enum": list(words), "description": description, **extra}


def _id(description: str) -> Dict[str, Any]:
    return {"type": "string", "pattern": ID_PATTERN, "minLength": 1, "maxLength": MAX_ID, "description": description}


VECTOR = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}

# One gear's own fields, as the strip's form has them (spec.GearSpec), in typed numbers rather than typed text.
GEAR_FIELDS: Dict[str, Dict[str, Any]] = {
    "kind": _word(KINDS, "Blank: spur.", default="spur"),
    "side": _word(SIDES, "internal: a ring, teeth pointing in (spur, helical, herringbone). Blank: external.",
                  default="external"),
    "module": _number("Normal module, mm."),
    "teeth": {"type": "integer", "maximum": MAX_TEETH, "description": "Number of teeth."},
    "pressureAngleDeg": _number("Normal pressure angle. Blank: 20 (in a box, the box's)."),
    "faceWidthMm": _number("Face width, mm."),
    "boreMm": _number("Shaft bore, mm, the shaft's size. Blank or 0: no bore."),
    "boreAllowanceMm": _number("Added to the bore's diameter when cut, mm; negative for a press fit. Blank: 0.2 "
                               "printed, 0 machined."),
    "drive": _word(DRIVES, "D (or flat): a D-shaped bore for a shaft with a flat; give flatMm. Blank: round."),
    "flatMm": _number("With drive D: the shaft across its flat, mm."),
    "flank": _word(FLANKS, "Tooth profile: the true involute, or arcs. Blank: as the findings choose."),
    "helixAngleDeg": _number("Helical and herringbone: needed."),
    "hand": _word(HANDS, "Helical kinds. Blank: right."),
    "grooveMm": _number("Herringbone only: centre groove width, mm. Blank: none."),
    "profileShift": _number("Profile shift coefficient x (× module), external spur and helical. Blank: 0."),
    "backlashMm": _number("Blank: printed 0.3 (0.3 × module at module 1 and under); machined 0.3 × module."),
    "filletMm": _number("Root fillet radius, mm. Blank: 0.38 × module."),
    "rimMm": _number("A ring's outside diameter, mm. Blank: root + 6 × module."),
    "partName": {"type": "string", "maxLength": MAX_PART_NAME, "description": "The part's name. Blank: as the app "
                 "names it (Gear_m1.5_N20_P)."},
}
PROCESS = _word(PROCESSES, "How the gear is made. Blank: printed, the app's default.", default="printed")
NOZZLE = _number("A printed gear's line width, mm. Blank: 0.4.")
ALLOWABLE = _number("The root stress a printed tooth is rated to take once, MPa. Blank: 17, provisional.",
                    exclusiveMinimum=0)

SHAFT = {
    "type": "object",
    "properties": {
        "id": _id("A unique name: letters, digits, _ and -."),
        "pointMm": {**VECTOR, "description": "A point on the shaft's axis, [x, y, z] mm, in the assembly's frame."},
        "axis": {"anyOf": [{"type": "string", "enum": list(AXIS_WORDS)}, VECTOR],
                 "description": "Z+ … Y-, or a direction [dx, dy, dz]. Blank: Z+."},
        "role": _word(ROLES, "input (give speedRpm), output, or fixed. Blank: turns as the gears make it."),
        "speedRpm": _number("Input only. Positive turns anticlockwise seen from the tip of axis."),
        "torqueNm": _number("Input only."),
    },
    "required": ["id", "pointMm"],
    "additionalProperties": False,
}
BOX_GEAR = {
    "type": "object",
    "properties": {
        "id": _id("A unique name: letters, digits, _ and -."),
        "shaft": _id("The shaft it turns with."),
        "atMm": _number("Along the shaft's axis from its point to the middle of the face (a bevel gear: its cone "
                        "tip), mm. Blank: 0."),
        **GEAR_FIELDS,
    },
    "required": ["id", "shaft", "module", "teeth", "faceWidthMm"],
    "additionalProperties": False,
}
MESH = {
    "type": "object",
    "properties": {
        "a": _id("A gear's id."),
        "b": _id("The gear it meshes with."),
        "efficiencyPct": _number("Blank: the box's."),
    },
    "required": ["a", "b"],
    "additionalProperties": False,
}
BOX = {
    "type": "object",
    "description": "A gearbox: shafts, gears on shafts, and meshes, as gear_box get returns it.",
    "properties": {
        "schema": {"type": "integer", "description": "The box record's version, 1. Blank: 1."},
        "name": {"type": "string", "maxLength": 120, "description": "Names the assembly later."},
        "process": PROCESS,
        "nozzleMm": NOZZLE,
        "pressureAngleDeg": _number("For every gear that gives none. Blank: 20."),
        "efficiencyPct": _number("Per mesh, for every mesh that gives none. Blank: 98."),
        "allowableMpa": ALLOWABLE,
        "shafts": {"type": "array", "items": SHAFT, "maxItems": MAX_ITEMS},
        "gears": {"type": "array", "items": BOX_GEAR, "maxItems": MAX_ITEMS},
        "meshes": {"type": "array", "items": MESH, "maxItems": MAX_ITEMS},
    },
    "additionalProperties": False,
}

_DESIGN_META = {"sw-agent/needsSolidWorks": False, "sw-agent/timeoutMinutes": 2, "sw-agent/effects": "read-only"}

_WHERE = ("Diagnostics name what they are about: gear P, shaft S2, mesh P–W. A sentence that says \"Shafts rows 1 "
          "and 2\" means the box's first and second shafts, and \"the Box's Allowable stress\" the box's "
          "allowableMpa.")

BOX_DESIGN_DESCRIPTION = (
    "The session's box: one gearbox design held in memory (shafts, gears, meshes). action get returns it as "
    "JSON; load replaces it with the box given (keep the JSON get returned to carry on after a restart); "
    "fromWorkbook replaces it with the gearbox an .xlsx workbook holds (a Windows path, C:\\…), refusing "
    "what the box cannot hold yet (sleeves, dogs, hubs, sliding gears, modes, carriers)")
BOX_DESIGN_ACTIONS = ("get", "load", "fromWorkbook")

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "gear_describe",
        "title": "Describe one gear",
        "description": (
            "Work out one gear without SolidWorks: its sizes (pitch, outside, root and base diameters, tooth depth, "
            "tip thickness; a bevel gear's cone), every global the part would hold, every warning and error the app's "
            "own checks write, a printed gear's tooth rating and span over k teeth, and the build in outline "
            "(features in order, how many globals, the steps a person does by hand). Nothing is built. The server "
            "makes no design choice: it says what a gear is and what is wrong with it. A gear with an error comes "
            "back ok: false with every sentence. Millimetres and degrees. A bevel gear needs mateTeeth (the other "
            "gear's teeth) and takes shaftAngleDeg (blank 90)."),
        "inputSchema": {
            "type": "object",
            "properties": {
                **GEAR_FIELDS,
                "process": PROCESS,
                "nozzleMm": NOZZLE,
                "allowableMpa": ALLOWABLE,
                "mateTeeth": {"type": "integer", "maximum": MAX_TEETH,
                              "description": "Bevel only: the mating gear's teeth."},
                "shaftAngleDeg": _number("Bevel only: degrees between the shafts. Blank: 90."),
            },
            "required": ["module", "teeth", "faceWidthMm"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
        "_meta": dict(_DESIGN_META),
    },
    {
        "name": "gear_solve_pair",
        "title": "Solve a gear pair",
        "description": (
            "List the pairs of whole tooth counts that meet a centre distance (a bevel pair: a cone distance) and a "
            "ratio, as the app's Solve lists them, best first: module (standard or not), teeth, ratio and its error, "
            "the distance reached and its error, contact ratio, helix angles, profile shifts, undercut, a ring's "
            "clash, tip clearance where the pair has one, and a printed row's mark (too thin for the nozzle). The "
            "agent picks a row and says why; the server never picks. mesh: external (parallel shafts), internal (a "
            "pinion in a ring, ratio over 1), crossed (helical gears on crossed shafts), bevel. ratio is driven over "
            "driver: 3, or \"3:1\". maxRows caps the rows returned (blank 10); total says how many there were."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mesh": _word(PAIR_MESHES, "Blank: external.", default="external"),
                "gearKind": _word(PAIR_KINDS, "external and internal: spur, helical or herringbone; crossed: "
                                  "helical or herringbone. Blank: spur (crossed: helical)."),
                "centreDistanceMm": _number("external, internal, crossed."),
                "coneDistanceMm": _number("bevel."),
                "ratio": {"anyOf": [{"type": "number"},
                                    {"type": "string", "maxLength": 32, "pattern": RATIO_PATTERN}],
                          "description": "Driven over driver: 3 or \"3:1\"; \"1:3\" is a third."},
                "shaftAngleDeg": _number("crossed and bevel. Blank: 90."),
                "module": _number("Hold the module. Blank: any the series allows."),
                "series": _word(SERIES, "Standard modules: ISO 54 series 1, 1 and 2, or with DIN 780's fine "
                                "series. Blank: 1.", default="1"),
                "minTeeth": {"type": "integer", "maximum": MAX_TEETH, "description": "Blank: 17."},
                "maxTeeth": {"type": "integer", "maximum": MAX_TEETH, "description": "Blank: 200."},
                "pressureAngleDeg": _number("Blank: 20."),
                "helixAngleDeg": _number("Helical kinds: hold this helix angle. Blank: solved within the range."),
                "helixMinDeg": _number("Blank: 8 helical, 20 herringbone."),
                "helixMaxDeg": _number("Blank: 25 helical, 40 herringbone."),
                "hands": _word(("same", "opposite"), "crossed only. Blank: same."),
                "faceWidthMm": _number("Helical overlap ratio; a bevel pair's toe check. Blank: none."),
                "process": PROCESS,
                "nozzleMm": NOZZLE,
                "maxRows": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Blank: 10."},
            },
            "required": ["ratio"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
        "_meta": dict(_DESIGN_META),
    },
    {
        "name": "gear_box_check",
        "title": "Check a gearbox",
        "description": (
            "Check the session's box, or a box given inline, with the app's own gearbox checks: each gear's own "
            "checks, then meshing gears that agree (module, pressure angle, helix), centre distances against what "
            "the teeth make, faces that meet, gears that clash, tips that miss other shafts, bevel apexes. Returns "
            "every error and warning with what it is about; for a centre distance that is off, the fixes the app "
            "offers (move a shaft, profile-shift both gears) as field edits to the box. The server never applies a "
            "fix: change the box with gear_box load. Also per mesh the centre distance needed and placed and the "
            "contact ratio, and each gear's turn (phase) so tooth spaces meet teeth. " + _WHERE),
        "inputSchema": {
            "type": "object",
            "properties": {"box": BOX},
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
        "_meta": dict(_DESIGN_META),
    },
    {
        "name": "gear_kinematics",
        "title": "Speeds and torques",
        "description": (
            "Work out the session's box, or a box given inline: the overall ratio (first input to first output), "
            "and per shaft its speed (rpm), which way it turns and the end it is seen from, and its torque (N·m), "
            "losing each mesh's efficiency. input names the shaft driven at speedRpm (and torqueNm); blank, the "
            "box's own input. A printed box with an input torque also gets each mesh's tooth load against what its "
            "teeth are rated to take. Says why when a speed cannot be given (a shaft nothing settles, meshes that "
            "jam). Errors the checks find are returned too, since speeds through a mesh that is wrong mean little. "
            + _WHERE),
        "inputSchema": {
            "type": "object",
            "properties": {
                "box": BOX,
                "input": _id("The input shaft. Blank: the box's."),
                "speedRpm": _number("The input's speed. Positive turns anticlockwise seen from the tip of its axis."),
                "torqueNm": _number("The input's torque."),
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
        "_meta": dict(_DESIGN_META),
    },
    {
        "name": "gear_box",
        "title": "The session's box",
        "description": (
            BOX_DESIGN_DESCRIPTION + "; grant hands the "
            "server a grant from SW-Agent's sw_grant_service for its later SolidWorks jobs, held in memory only "
            "and never shown, written or logged (give minutes as you gave sw_grant_service, blank 10: get then "
            "says when it has expired); dropGrant forgets it. Nothing here touches SolidWorks or writes a file."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": _word((*BOX_DESIGN_ACTIONS, "grant", "dropGrant"), "What to do."),
                "box": BOX,
                "path": {"type": "string", "format": "sw-path", "minLength": 1, "maxLength": 260,
                         "description": "fromWorkbook: the workbook, a Windows path C:\\…\\name.xlsx."},
                "grant": {"type": "string", "minLength": 1, "maxLength": 512,
                          "description": "grant: what sw_grant_service returned."},
                "minutes": {"type": "integer", "minimum": 1, "maximum": MAX_GRANT_MINUTES,
                            "description": "grant: the minutes sw_grant_service was given. Blank: 10."},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True,
                        "openWorldHint": False},
        "_meta": dict(_DESIGN_META),
    },
]

TOOL_NAMES = tuple(t["name"] for t in TOOLS)
BY_NAME: Dict[str, Dict[str, Any]] = {t["name"]: t for t in TOOLS}


def installed_tools() -> List[Dict[str, Any]]:
    """The fixed design catalogue for SW-Agent. A routed design call never accepts a service grant."""
    box = BY_NAME["gear_box"]
    schema = box["inputSchema"]
    return [
        {**tool, "description": BOX_DESIGN_DESCRIPTION + ". Nothing here touches SolidWorks or writes a file.",
         "inputSchema": {**schema, "properties": {
             "action": _word(BOX_DESIGN_ACTIONS, "What to do."),
             "box": schema["properties"]["box"], "path": schema["properties"]["path"]}}}
        if tool is box else tool
        for tool in TOOLS
    ]

# PLAN-MCP §1.2's SolidWorks tools: not offered until the phase that builds each through SW-Agent's worker (§5). A call
# to one is refused with its sentence; nothing is simulated.
LATER_TOOLS: Dict[str, str] = {
    "gear_make": "M1, the C# library building parts through SW-Agent's worker",
    "gear_save": "M2, with SW-Agent's save of a set of new files",
    "gear_assembly": "M2, with SW-Agent's assembly creation",
    "gear_place": "M2, with SW-Agent's assembly creation and live assembly edit",
    "gear_mesh": "M2, with the turn test inside the mesh's job",
    "gear_selection": "M3, reading the user's selection through SW-Agent",
    "gear_attach": "M3, with locators and SW-Agent's live edit of the user's assembly",
    "gear_check": "M4, interference and the turn test on demand",
    "gear_discard": "M2, through SW-Agent's sw_cleanup_change",
}


def later_sentence(name: str) -> str:
    return (f"{name} is not offered by this server yet: it drives SolidWorks, and comes with phase "
            f"{LATER_TOOLS[name]} (docs/PLAN-MCP.md §5). Nothing was done.")


# -- the check --------------------------------------------------------------------------------------------------------


def _is_number(value: Any) -> bool:
    """A finite JSON number this server can work with: an integer too large for a float is not one (``math.isfinite``
    would raise on it)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _is_type(value: Any, kind: str) -> bool:
    if kind == "object":
        return isinstance(value, dict)
    if kind == "array":
        return isinstance(value, list)
    if kind == "string":
        return isinstance(value, str)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "number":
        return _is_number(value)
    if kind == "integer":
        return _is_number(value) and float(value).is_integer()
    if kind == "null":
        return value is None
    raise ValueError(f"The schema type {kind!r} is not one this check reads.")


_TYPE_WORDS = {"object": "an object", "array": "a list", "string": "text", "boolean": "true or false",
               "number": "a number", "integer": "a whole number", "null": "null"}


MAX_SHOWN = 40
HEX_RUN = re.compile(r"[0-9a-fA-F]{8,}")


def safe_text(text: str, limit: int = MAX_SHOWN) -> bool:
    """Whether a caller's text may be repeated in a sentence: short, printable, and holding no run of eight or more
    hexadecimal digits, so no piece of a grant (64 hexadecimal characters, SPEC/09 X1) or a token is ever echoed,
    whatever field it was put in. SW-Agent's own check (``ExtensionToolPayload.ContainsSecret``) finds only a whole
    grant; a sentence quoting part of one would pass it."""
    return (len(text) <= limit and text.isprintable() and not HEX_RUN.search(text)
            and not any(0xD800 <= ord(c) <= 0xDFFF for c in text))


def shown(value: Any, limit: int = MAX_SHOWN) -> str:
    """A value a caller gave, as a sentence may quote it. Text is quoted only when :func:`safe_text` (up to ``limit``
    characters); otherwise only its length is said. A list or an object is described, not quoted, since either can
    hold text."""
    if isinstance(value, str):
        return repr(value) if safe_text(value, limit) else f"text of {len(value)} characters, not repeated here"
    if isinstance(value, bool) or value is None:
        return repr(value)
    if isinstance(value, int):
        text = str(value) if value.bit_length() < 200 else ""
        return text if text and len(text) <= 24 else f"a whole number of {len(str(abs(value)))} digits"
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, list):
        if len(value) <= 8 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and
                                   (not isinstance(v, int) or v.bit_length() < 64) for v in value):
            return repr(value)
        return f"a list of {len(value)} item{'s' if len(value) != 1 else ''}"
    if isinstance(value, dict):
        return f"an object with {len(value)} field{'s' if len(value) != 1 else ''}"
    return type(value).__name__


_shown = shown


def check(schema: Mapping[str, Any], value: Any, where: str = "arguments") -> List[str]:
    """Every way ``value`` breaks ``schema``, each a sentence naming where (``gears[1].teeth``); empty when it holds."""
    problems: List[str] = []
    _check(schema, value, where, problems)
    return problems


def _check(schema: Mapping[str, Any], value: Any, where: str, problems: List[str]) -> None:
    unknown = set(schema) - KEYWORDS
    if unknown:
        raise ValueError(f"The schema at {where} uses {', '.join(sorted(unknown))}, which this check does not read.")
    if "anyOf" in schema:
        if not any(not check(option, value, where) for option in schema["anyOf"]):
            problems.append(f"{where} is not one of the forms it takes (got {_shown(value)}).")
            return
    kinds = schema.get("type")
    if kinds is not None:
        kinds = [kinds] if isinstance(kinds, str) else list(kinds)
        if not any(_is_type(value, k) for k in kinds):
            words = " or ".join(_TYPE_WORDS[k] for k in kinds)
            if isinstance(value, float) and not math.isfinite(value):
                problems.append(f"{where} must be a finite number (got {_shown(value)}).")
            elif isinstance(value, int) and not isinstance(value, bool) and not _is_number(value):
                problems.append(f"{where} is too large to be a number (got {_shown(value)}).")
            else:
                problems.append(f"{where} must be {words} (got {_shown(value)}).")
            return
    if "enum" in schema and value not in schema["enum"]:
        problems.append(f"{where} must be {', '.join(map(str, schema['enum']))} (got {_shown(value)}).")
        return
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            problems.append(f"{where} must not be empty." if schema["minLength"] == 1
                            else f"{where} must be at least {schema['minLength']} characters long.")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            problems.append(f"{where} must be at most {schema['maxLength']} characters long (got {len(value)}).")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            problems.append(f"{where} may use letters, digits, _ and - only (got {_shown(value)})."
                            if schema["pattern"] == ID_PATTERN else f"{where} is not in the form it takes.")
    if _is_number(value):
        if "minimum" in schema and value < schema["minimum"]:
            problems.append(f"{where} must be at least {schema['minimum']} (got {_shown(value)}).")
        if "maximum" in schema and value > schema["maximum"]:
            problems.append(f"{where} must be at most {schema['maximum']} (got {_shown(value)}).")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            problems.append(f"{where} must be less than {schema['exclusiveMaximum']} (got {_shown(value)}).")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            problems.append(f"{where} must be more than {schema['exclusiveMinimum']} (got {_shown(value)}).")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            problems.append(f"{where} must hold at least {schema['minItems']} items (got {len(value)}).")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            problems.append(f"{where} must hold at most {schema['maxItems']} items (got {len(value)}).")
        if "items" in schema:
            for index, item in enumerate(value):
                _check(schema["items"], item, f"{where}[{index}]", problems)
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", ()):
            if name not in value:
                problems.append(f"{where}.{name} is needed.")
        if schema.get("additionalProperties", True) is False:
            for name in value:
                if name not in properties:
                    named = f"field {name!r}" if safe_text(name) else f"field named by {_shown(name)}"
                    problems.append(f"{where} has no {named}; it takes {', '.join(properties) or 'none'}.")
        for name, item in value.items():
            if name in properties:
                _check(properties[name], item, f"{where}.{name}", problems)


def walk(schema: Mapping[str, Any]):
    """Every sub-schema of ``schema``, itself first, for the tests that hold definitions to :data:`KEYWORDS`."""
    yield schema
    for child in schema.get("properties", {}).values():
        yield from walk(child)
    if isinstance(schema.get("items"), Mapping):
        yield from walk(schema["items"])
    for option in schema.get("anyOf", ()):
        yield from walk(option)
