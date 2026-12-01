"""The box: the session's gearbox as JSON and as the workbook's model, and the record of it beside an assembly.

PLAN-MCP §1: the server holds one :class:`~gear_generator.workbook.model.GearboxSpec` per session. An agent sees and
gives it as JSON (``gear_box get`` and ``load``, the box record of version :data:`SCHEMA`), in millimetres and degrees
with the unit in each field's name; :func:`spec_from_box` turns that into the model the workbook's checks, fixes and
kinematics already read, and :func:`box_from_spec` turns a model back, which is also how a workbook comes in
(:func:`from_workbook`).

**What a diagnostic names.** A box from JSON is made with ``locator`` :data:`model.LOCATE_NAMES`, so the checks'
sentences name ``gear P``, ``shaft S2``, ``mesh P–W`` rather than a cell (PLAN-MCP §3). Each item's row is its
1-based place in its list, so the two sentences of :mod:`workbook.checks` that name rows outright ("Shafts rows 1 and
2") point at the box's first and second shafts.

**What the box holds in version 1** is what the design-time tools read: the box's settings, shafts on the frame, the
gears of the four kinds the tools offer, and meshes. Not yet: what SolidWorks built for each row (documents, components,
mates and the ids SW-Agent knows them by, §1), which the SolidWorks tools add from M2 with the record's next version;
and what the first version does not offer (sleeves, dogs, hubs, sliding gears, modes, carriers and their copies), which
:func:`from_workbook` refuses by name. A grant is never part of a box: :mod:`.tools` holds it apart, in memory.

**The record beside an assembly** (decided with the user, §8 item 10): ``<assembly>.gear-box.json``, written as
:mod:`gear_generator.store` writes its records (byte-deterministic, atomic, an unchanged record leaves the file alone,
a newer record left byte-identical). It names its assembly by **file name only**: the record sits beside the assembly,
so the folder adds nothing, and a folder under ``C:\\Users\\<name>`` would carry the user's name into any copy of the
record (the repository is public, PLAN-MCP §0). No tool writes it until an assembly has a path, which only the
SolidWorks tools give (M2); :func:`write_sidecar` and :func:`read_sidecar` are its one home until then.

Nothing here imports ``swcom``, ``swbuild`` or pywin32, or touches SolidWorks.
"""

from __future__ import annotations

import json
import math
import ntpath
import os
import tempfile
from dataclasses import replace
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .. import __version__
from ..spec import PROCESS_PRINTED
from ..store import StoreError, UnknownSchema
from ..workbook import model, xlsx
from ..workbook.model import Box, Gear, GearboxSpec, Mesh, Shaft
from ..workbook.schema import FRAME
from ..workbook.xlsx import number_text

SCHEMA = 1
SIDECAR_SUFFIX = ".gear-box.json"
WRITTEN_BY = f"Gear Generator {__version__} (MCP server)"
HELICAL = ("helical", "herringbone")

# JSON field -> the model's field, for a shaft's settings and a gear's (workbook.schema's keys).
GEAR_KEYS: Dict[str, str] = {
    "shaft": "shaft", "atMm": "at", "kind": "kind", "side": "side", "teeth": "teeth", "module": "module",
    "pressureAngleDeg": "pressure_angle", "faceWidthMm": "face_width", "boreMm": "bore", "flank": "flank",
    "helixAngleDeg": "helix_angle", "hand": "hand", "grooveMm": "groove", "profileShift": "profile_shift",
    "backlashMm": "backlash", "filletMm": "fillet", "rimMm": "rim", "boreAllowanceMm": "bore_allowance",
    "drive": "drive", "flatMm": "flat", "partName": "part_name",
}
WORD_KEYS = ("shaft", "kind", "side", "flank", "hand", "drive", "partName")
SHAFT_KEYS: Dict[str, str] = {"role": "role", "speedRpm": "speed", "torqueNm": "torque"}
BOX_KEYS: Dict[str, str] = {"name": "name", "process": "process", "nozzleMm": "nozzle",
                            "pressureAngleDeg": "pressure_angle", "efficiencyPct": "efficiency",
                            "allowableMpa": "allowable"}
DRIVE_IN = {"round": "round", "D": "flat", "flat": "flat"}
DRIVE_OUT = {"round": "round", "flat": "D"}

# A fix's edit names a model key; the agent edits the box's field (workbook.fixes.Edit: sheet, item, key, value).
EDIT_FIELDS: Dict[Tuple[str, str], str] = {
    ("Shafts", "x"): "pointMm[0]", ("Shafts", "y"): "pointMm[1]", ("Shafts", "z"): "pointMm[2]",
    ("Shafts", "axis"): "axis", **{("Shafts", v): k for k, v in SHAFT_KEYS.items()},
    **{("Gears", v): k for k, v in GEAR_KEYS.items()},
}


class BoxError(ValueError):
    """A box that cannot be held, with every reason as a sentence in :attr:`problems`."""

    def __init__(self, problems: List[str]) -> None:
        super().__init__(problems[0] if problems else "The box cannot be read.")
        self.problems = list(problems)


# -- numbers as typed text, and back ----------------------------------------------------------------------------------


def typed(value: Any) -> str:
    """A JSON number as the text a person would type into the form (``20``, ``1.5``, ``0.1``), a word as itself."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return number_text(repr(float(value)))


def number(text: str) -> Any:
    """Typed text back as a JSON number: whole numbers as integers, so ``20`` stays ``20``. Raises ValueError."""
    value = float(str(text).strip().replace("\u2212", "-"))
    if not math.isfinite(value):
        raise ValueError(f"{text!r} is not a finite number.")
    return int(value) if value.is_integer() and abs(value) < 1e15 else value


# -- JSON -> model ----------------------------------------------------------------------------------------------------


def spec_from_box(data: Mapping[str, Any]) -> GearboxSpec:
    """The model of a box an agent gave, already held to :data:`schemas.BOX`. Raises :class:`BoxError` with every
    reason the box cannot be held: a name used twice, a reference to nothing, a setting on the wrong shaft."""
    version = data.get("schema", SCHEMA)
    if version != SCHEMA:
        raise BoxError([f"This box is record version {version}; this server reads version {SCHEMA}."
                        + (" It was written by a newer Gear Generator and is left as it is." if version > SCHEMA
                           else "")])
    box = Box(process=data.get("process", PROCESS_PRINTED),
              **{field: typed(data[key]) for key, field in BOX_KEYS.items() if key in data and key != "process"})
    shafts = []
    for index, raw in enumerate(data.get("shafts", ())):
        point = raw["pointMm"]
        axis = raw.get("axis", "")
        shafts.append(Shaft(
            id=raw["id"], x=typed(point[0]), y=typed(point[1]), z=typed(point[2]),
            axis=axis if isinstance(axis, str) else ", ".join(typed(v) for v in axis),
            row=index + 1, **{field: typed(raw[key]) for key, field in SHAFT_KEYS.items() if key in raw}))
    gears = []
    for index, raw in enumerate(data.get("gears", ())):
        values = {field: typed(raw[key]) for key, field in GEAR_KEYS.items() if key in raw}
        if "drive" in raw:
            values["drive"] = DRIVE_IN[raw["drive"]]
        gears.append(Gear(id=raw["id"], row=index + 1, **values))
    meshes = [Mesh(a=raw["a"], b=raw["b"], efficiency=typed(raw.get("efficiencyPct")), row=index + 1)
              for index, raw in enumerate(data.get("meshes", ()))]
    spec = GearboxSpec(box=box, shafts=tuple(shafts), gears=tuple(gears), meshes=tuple(meshes),
                       locator=model.LOCATE_NAMES)
    problems = reference_problems(spec, data)
    if problems:
        raise BoxError(problems)
    return spec


def reference_problems(spec: GearboxSpec, data: Mapping[str, Any]) -> List[str]:
    """What makes a box not a gearbox, each a sentence naming the item: the checks :func:`model.from_book` makes of a
    workbook's names and references, said of the box's fields."""
    out: List[str] = []

    def names(kind: str, items) -> None:
        seen: Dict[str, str] = {}
        for item in items:
            key = item.id.lower()
            if key == FRAME:
                out.append(f"{kind} {item.id}: frame is the housing's name and cannot name a {kind}.")
            elif key in seen:
                out.append(f"{kind} {item.id}: the name is also {kind} {seen[key]}'s; names must be unique, and S1 "
                           "and s1 are the same name to SolidWorks and Windows.")
            else:
                seen[key] = item.id
    names("shaft", spec.shafts)
    names("gear", spec.gears)

    for shaft, raw in zip(spec.shafts, data.get("shafts", ())):
        axis = raw.get("axis")
        if isinstance(axis, list) and math.sqrt(sum(float(v) ** 2 for v in axis)) < 1e-9:
            out.append(f"shaft {shaft.id}: its axis {axis} has no length, so it points nowhere.")
        if (shaft.speed or shaft.torque) and shaft.role != "input":
            out.append(f"shaft {shaft.id} has a speed or torque but is not an input; set role to input, or clear "
                       "them.")
        if shaft.role == "input" and not shaft.speed:
            out.append(f"shaft {shaft.id} is an input and needs speedRpm.")
    shaft_ids = {s.id for s in spec.shafts}
    for gear in spec.gears:
        if gear.shaft not in shaft_ids:
            out.append(f"gear {gear.id}: {gear.shaft} is not a shaft in the box.")
        if gear.kind_word() in HELICAL and not gear.helix_angle:
            out.append(f"gear {gear.id} is {gear.kind_word()} and needs helixAngleDeg.")
        if gear.kind_word() == "bevel" and gear.side == "internal":
            out.append(f"gear {gear.id}: a bevel gear's form (a cone, a crown or an internal bevel) follows from its "
                       "partner and the shafts' angle; leave its side blank.")
    gear_ids = {g.id for g in spec.gears}
    pairs: Dict[frozenset, Mesh] = {}
    for mesh in spec.meshes:
        for name in (mesh.a, mesh.b):
            if name not in gear_ids:
                out.append(f"mesh {mesh.a}\u2013{mesh.b}: {name} is not a gear in the box.")
        if mesh.a == mesh.b:
            out.append(f"mesh {mesh.a}\u2013{mesh.b}: {mesh.a} cannot mesh with itself.")
        pair = frozenset((mesh.a, mesh.b))
        if pair in pairs and mesh.a != mesh.b:
            out.append(f"mesh {mesh.a}\u2013{mesh.b}: {mesh.a} and {mesh.b} are listed twice.")
        pairs.setdefault(pair, mesh)
    return out


# -- model -> JSON ----------------------------------------------------------------------------------------------------


def _put(out: Dict[str, Any], key: str, text: str, word: bool = False) -> None:
    text = str(text).strip()
    if text:
        out[key] = text if word else number(text)


def box_from_spec(spec: GearboxSpec) -> Dict[str, Any]:
    """The box record of a model: every field that is set, blanks left out, units in the field names. Raises ValueError
    for a value that does not read as a number (a workbook cell read with an error: :func:`from_workbook` refuses
    those first)."""
    out: Dict[str, Any] = {"schema": SCHEMA}
    _put(out, "name", spec.box.name, word=True)
    out["process"] = model.checked_process(spec.box) or PROCESS_PRINTED
    for key, field in BOX_KEYS.items():
        if key not in ("name", "process"):
            _put(out, key, getattr(spec.box, field))
    shafts = []
    for shaft in spec.shafts:
        item: Dict[str, Any] = {"id": shaft.id,
                                "pointMm": [number(shaft.x or "0"), number(shaft.y or "0"), number(shaft.z or "0")]}
        axis = shaft.axis.strip()
        if axis:
            item["axis"] = axis if axis in ("Z+", "Z-", "X+", "X-", "Y+", "Y-") else \
                [number(p) for p in axis.replace(";", ",").split(",")]
        _put(item, "role", shaft.role, word=True)
        _put(item, "speedRpm", shaft.speed)
        _put(item, "torqueNm", shaft.torque)
        shafts.append(item)
    gears = []
    for gear in spec.gears:
        item = {"id": gear.id}
        for key, field in GEAR_KEYS.items():
            _put(item, key, getattr(gear, field), word=key in WORD_KEYS)
        if "drive" in item:
            item["drive"] = DRIVE_OUT.get(item["drive"], item["drive"])
        gears.append(item)
    meshes = []
    for mesh in spec.meshes:
        item = {"a": mesh.a, "b": mesh.b}
        _put(item, "efficiencyPct", mesh.efficiency)
        meshes.append(item)
    out.update(shafts=shafts, gears=gears, meshes=meshes)
    return out


def edit_field(sheet: str, key: str) -> str:
    """The box field a fix's edit sets: ``pointMm[0]`` for a shaft's x, ``profileShift`` for a gear's shift."""
    return EDIT_FIELDS.get((sheet, key), key)


# -- a workbook in --------------------------------------------------------------------------------------------------


# What a workbook can hold that the box of version 1 cannot (PLAN-MCP §3: sleeves and dogs are not offered as tools in
# the first version; §5: the first version is narrower than the app), each refused by name.
NOT_YET = "the gear tools do not offer them in the first version (docs/PLAN-MCP.md §5)"
BLANK_PROCESS = PROCESS_PRINTED     # workbook.assess.blank_process(None): no record of earlier builds is read


def workbook_refusals(spec: GearboxSpec) -> List[str]:
    """Every row of a workbook the box cannot hold yet, each a sentence naming its cell."""
    out: List[str] = []
    for gear in spec.gears:
        where = spec.cell("Gears", gear.row, "id")
        if gear.kind_word() not in ("spur", "helical", "herringbone", "bevel"):
            out.append(f"{where}: {gear.id} is a {gear.kind_word()}: sleeves, dogs and hubs wait, as {NOT_YET}.")
        if gear.slides.strip():
            out.append(f"{spec.cell('Gears', gear.row, 'slides')}: {gear.id} slides: sliding gears wait, as "
                       f"{NOT_YET}.")
        if gear.start_band.strip() or gear.end_band.strip():
            out.append(f"{spec.cell('Gears', gear.row, 'start_band')}: {gear.id} has toothed bands: banded sleeves "
                       f"wait, as {NOT_YET}.")
    for shaft in spec.shafts:
        if shaft.mount() != FRAME or shaft.copies.strip() not in ("", "1"):
            out.append(f"{spec.cell('Shafts', shaft.row, 'mounted_on')}: {shaft.id} rides another shaft: carriers "
                       f"and planets wait, as {NOT_YET}.")
    if spec.modes or spec.sliders:
        out.append(f"Modes: the workbook has modes: modes wait, as {NOT_YET}.")
    return out


def from_workbook(book: xlsx.Book) -> Tuple[GearboxSpec, Dict[str, Any], List[Any], List[str]]:
    """A workbook read as the window reads it (:func:`model.from_book`), as a box: ``(model, box record, the read's
    diagnostics, notes)``. The model names items (:data:`model.LOCATE_NAMES`) from here on; the read's own diagnostics
    keep their cells. Raises :class:`BoxError` with every reason when the read has errors or holds what the box cannot
    yet. A blank Process reads as printed, a new gearbox's, since the server reads no record of earlier builds and
    reuses none of their parts (``workbook.assess.blank_process`` of no record)."""
    read, diagnostics = model.from_book(book)
    errors = [d.message for d in diagnostics if d.is_error]
    if errors:
        raise BoxError(errors)
    refusals = workbook_refusals(read)
    if refusals:
        raise BoxError(refusals)
    notes: List[str] = []
    if not str(read.box.process).strip():
        read = replace(read, box=replace(read.box, process=BLANK_PROCESS))
        notes.append("Process is blank on the Box sheet, so the box is printed, as a new gearbox is: the server reads "
                     "no record of earlier builds and reuses none of their parts.")
    dropped = [name for name, value in (("Output folder", read.box.output_folder),
                                        ("Part template", read.box.part_template),
                                        ("Assembly template", read.box.assembly_template)) if value.strip()]
    if dropped:
        notes.append(f"The Box sheet's {', '.join(dropped)} {'is' if len(dropped) == 1 else 'are'} not part of the "
                     "box: the gear tools ask for a folder when they save, and use SolidWorks' default templates.")
    if any(item.notes.strip() for item in read.shafts + read.gears + read.meshes):
        notes.append("Notes columns are not part of the box and were left out.")
    record = box_from_spec(read)
    return spec_from_box(record), record, list(diagnostics), notes


# -- the record beside an assembly -----------------------------------------------------------------------------------


def sidecar_path(assembly_path: str) -> str:
    """``C:\\Work\\Reducer.SLDASM`` -> ``C:\\Work\\Reducer.gear-box.json``, beside the assembly it describes."""
    if not str(assembly_path).strip():
        raise StoreError("This assembly has never been saved, so there is nowhere to keep its box.")
    stem, _ = os.path.splitext(assembly_path)
    return stem + SIDECAR_SUFFIX


def assembly_name(assembly_path: str) -> str:
    """The assembly's file name, ``Reducer.SLDASM``, from a Windows path or a bare name: all the record keeps."""
    return ntpath.basename(str(assembly_path).replace("/", "\\"))


def sidecar_text(spec: GearboxSpec, assembly_path: str) -> str:
    """The record as written: byte-deterministic, so an unchanged box is an unchanged file. Holds no grant (a box has
    none: :mod:`.tools` keeps it apart) and no folder (:func:`assembly_name`)."""
    payload = {"boxSchema": SCHEMA, "writtenBy": WRITTEN_BY, "assembly": assembly_name(assembly_path),
               "box": box_from_spec(spec)}
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _strict(text: str) -> Any:
    def refuse(name: str) -> Any:
        raise ValueError(f"{name} is not a number JSON holds.")
    return json.loads(text, parse_constant=refuse)


def parse_sidecar(text: str) -> Tuple[GearboxSpec, str]:
    """``(model, assembly file name)`` from a record's text. Raises :class:`UnknownSchema` for a newer record and
    :class:`StoreError` for one that does not read, each a sentence."""
    from . import schemas
    try:
        raw = _strict(text)
    except ValueError as exc:
        raise StoreError(f"The box record could not be read: {exc}") from None
    if not isinstance(raw, dict) or not isinstance(raw.get("boxSchema"), int) or not isinstance(raw.get("box"), dict):
        raise StoreError("The file is not a Gear Generator box record.")
    if raw["boxSchema"] > SCHEMA:
        raise UnknownSchema(f"This box record was written by a newer Gear Generator (version {raw['boxSchema']}, this "
                            f"one reads {SCHEMA}). It is being left alone rather than overwritten.")
    problems = schemas.check(schemas.BOX, raw["box"], "box")
    if problems:
        raise StoreError(f"The box record does not read: {problems[0]}")
    try:
        return spec_from_box(raw["box"]), assembly_name(raw.get("assembly", ""))
    except BoxError as exc:
        raise StoreError(f"The box record does not read: {exc.problems[0]}") from None


def read_sidecar(path: str) -> Optional[Tuple[GearboxSpec, str]]:
    """The record at ``path``, or None when there is none. **Never moves or writes a file**: a record that does not
    read, or a newer one, raises and is left where it is."""
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise StoreError(f"The box record {os.path.basename(path)} cannot be read: {exc}") from None
    return parse_sidecar(text)


def write_sidecar(spec: GearboxSpec, assembly_path: str, path: Optional[str] = None, *,
                  create_only: bool = False, before_publish: Optional[Callable[[], None]] = None) -> bool:
    """Write the record beside the assembly, atomically; False when it was already so. A file there that is not a box
    record this server reads (a newer one, a broken one, anything else) raises and is left byte-identical: the server
    writes over its own record only. With create_only, any existing target is preserved and the publication fails.
    before_publish runs after the complete temporary record is ready, directly before publishing the new path."""
    target = path or sidecar_path(assembly_path)
    text = sidecar_text(spec, assembly_path)
    if create_only:
        # The completed temporary record is published without replacing a file created during approval.
        handle = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                             dir=os.path.dirname(target) or ".", delete=False)
        try:
            with handle:
                handle.write(text)
            if before_publish is not None:
                before_publish()
            os.link(handle.name, target)
        finally:
            os.unlink(handle.name)
        return True
    if os.path.exists(target):
        with open(target, "r", encoding="utf-8", errors="replace") as handle:
            held = handle.read()
        if held == text:
            return False
        parse_sidecar(held)                     # raises for a record that is not ours to write over
    temporary = target + ".tmp"
    try:
        with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            try:
                os.remove(temporary)
            except OSError:
                pass
    return True
