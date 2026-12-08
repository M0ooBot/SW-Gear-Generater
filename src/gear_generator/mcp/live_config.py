r"""What the live gear tools may build, and how they reach SW-Agent: a configuration, never a guess (PLAN-MCP §1.3, §5).

**Qualified, not merely built.** A gear kind is offered by ``gear_make`` only once a C# build of it through the
installed worker library has passed its equivalence with the Python build on SolidWorks (PLAN-MCP §2.7 guard 4, M1's
Demonstrable; ``probe/csharp/parts_qualification.py`` writes that evidence). The server does not know that by itself:
it reads it from a **capabilities file**, a JSON record the coordinator writes after a qualification run, naming for
each qualified part form the flanks and options covered, the SolidWorks revisions it passed on and the evidence.

* With no file (:data:`DEFAULT`), **no part form is qualified**. M1's runs of the worker library's ``part.build``
  entry write their evidence under ``probe/results/csharp/m1``, but evidence is not a qualification: the server reads
  none of it, and no capabilities file is committed. So ``gear_make`` refuses every gear by name until a file says
  otherwise.
* A gear the file does not cover is refused with the reason: its form, its flank, or the option not covered. There
  is no override: an unqualified kind is not sent.
* A build that ran on a revision the entry does not list is reported so (``revisionQualified: false``); SW-Agent's own
  revision gate is what admitted it, and its result is not hidden.
* **Assemblies, step by step** (``assemblies``). The pure plans for every assembly step exist (``jobs.assembly_plan``,
  ``jobs.locator_read``) and so do their routes (``jobs.assembly_service``), but a route is not a qualification: the
  manifest committed today declares only ``part.build`` and ``part.read``, and nothing of an assembly has been run
  through SW-Agent by the tools. So with no file, or a file with no ``assemblies``, **no assembly step is
  qualified**: ``gear_assembly``, ``gear_place``, ``gear_mesh`` and ``gear_selection`` are not listed and are
  refused by name. An entry names one :data:`STEPS` step and the combinations its evidence covers (the holds a
  placement was measured with; the mesh kinds and whether the turn test ran), the revisions and the evidence, and
  the worker entry the step sends must be in ``workerEntries``, or the file is refused. A combination no entry
  covers is refused by the tool with the reason, nothing sent. ``gear_check`` requires ``read`` plus one or both
  of ``interference`` and ``turn``, qualified through the development extension. ``gear_attach`` remains unavailable.

The file (``--capabilities FILE`` or ``GEAR_GENERATOR_MCP_CAPABILITIES``)::

    {"schema": "gear-generator/mcp-live-capabilities", "schemaVersion": 1,
     "parts": [{"form": "spur", "flanks": ["involute"], "options": ["printed", "dflat"],
                "revisions": ["34.0.0", "32.5.0"], "evidence": "probe/results/csharp/m1/spur_involute-..."}],
     "assemblies": [{"step": "create", "holds": ["turning"], "revisions": ["34.0.0"], "evidence": "..."},
                    {"step": "mesh", "meshes": ["parallel"], "turnTest": ["on"], "revisions": ["34.0.0"],
                     "evidence": "..."}],
     "service": {"name": "gear-generator", "extension": "gear-generator", "instance": null,
                 "ownerTokenFile": "C:\\Users\\...\\gear-generator-mcp.owner", "waitSeconds": 120},
     "workerEntries": ["part.build", "part.read", "assembly.build", "assembly.edit"]}

Forms: :data:`FORMS`. Flanks: ``involute``, ``arcs``. Options a gear can carry, each of which an entry must list to
cover it: :data:`OPTIONS`. Assembly steps and the entries they send: :data:`STEP_ENTRIES`. Nothing here talks to
SolidWorks or SW-Agent, or imports ``swcom`` or ``swbuild``.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..spec import KIND_BEVEL, RECIPE_ARCS, RECIPE_INVOLUTE, TEETH_INTERNAL, GearSpec

SCHEMA = "gear-generator/mcp-live-capabilities"
SCHEMA_VERSION = 1
ENVIRONMENT = "GEAR_GENERATOR_MCP_CAPABILITIES"

FORMS = ("spur", "helical", "herringbone", "ring", "helical_ring", "herringbone_ring", "bevel", "crown",
         "internal_bevel")
FLANKS = {RECIPE_INVOLUTE: "involute", RECIPE_ARCS: "arcs"}
OPTIONS = ("shift", "printed", "dflat", "groove", "bore")
ENTRY_BUILD = "part.build"
ENTRY_READ = "part.read"
BUILD_PREFERENCES = ("swInputDimValOnCreate",)     # what the worker's part.build entry declares (extension.json)
DEFAULT_ENTRIES = (ENTRY_BUILD, ENTRY_READ)
DEFAULT_SERVICE = "gear-generator"
DEFAULT_WAIT = 120
MAX_WAIT = 600
ASSEMBLY_TOOLS = ("gear_assembly", "gear_place", "gear_mesh", "gear_selection", "gear_attach", "gear_check")

# The assembly steps a capabilities record can qualify, and the worker entry each one sends (jobs.assembly_service,
# jobs.locator_read). "layout" is the layout part, sent as a part.build job of layout.layout_plan's ops.
STEP_LAYOUT, STEP_CREATE, STEP_PLACE, STEP_READ, STEP_MESH, STEP_SELECTION = (
    "layout", "create", "place", "read", "mesh", "selection")
STEP_ENTRIES: Dict[str, str] = {STEP_LAYOUT: ENTRY_BUILD, STEP_CREATE: "assembly.build", STEP_PLACE: "assembly.edit",
                                STEP_READ: "assembly.read", STEP_MESH: "assembly.edit",
                                STEP_SELECTION: "assembly.locators"}
STEP_INTERFERENCE, STEP_TURN = "interference", "turn"
STEP_ATTACH = "attach"
STEP_ATTACH_PHASE = "attachPhase"
STEP_ENTRIES.update({STEP_ATTACH: "assembly.edit", STEP_ATTACH_PHASE: "assembly.edit", STEP_INTERFERENCE: "assembly.edit", STEP_TURN: "assembly.turn"})
INSPECTION_STEPS = (STEP_INTERFERENCE, STEP_TURN)
INSPECTION_EXTENSION = "gear-generator-m2-dev"
STEP_SAVE = "save"
STEPS = (*STEP_ENTRIES, STEP_SAVE)
STEP_WORDS = {STEP_SAVE: "first-saving the owned assembly", STEP_LAYOUT: "building the layout part", STEP_CREATE: "making the assembly with its first gear",
              STEP_PLACE: "placing a gear in the assembly", STEP_READ: "reading the assembly's frames",
              STEP_MESH: "meshing two gears", STEP_SELECTION: "reading the user's selected faces",
              STEP_ATTACH: "attaching a gear to cylinder and planar faces",
              STEP_ATTACH_PHASE: "setting the initial phaseTo turn during a face attachment",
              STEP_INTERFERENCE: "checking the assembly for interference", STEP_TURN: "turning the assembly"}
HOLDS = ("turning", "fixed")                       # jobs.assembly_plan.HOLDS
MESHES = ("parallel", "ring", "bevel")             # jobs.assembly_plan.MESH_PARALLEL, MESH_RING, MESH_BEVEL
TURN_TESTS = ("on", "off")
# Which tools a qualified step offers.
M2_STEPS = (STEP_LAYOUT, STEP_CREATE, STEP_PLACE, STEP_READ, STEP_MESH)
M2_TOOLS = ("gear_assembly", "gear_place", "gear_mesh")
SELECTION_TOOLS = ("gear_selection",)


class CapabilityError(ValueError):
    """A capabilities file that does not read, said as a sentence."""


@dataclass(frozen=True)
class PartCapability:
    """One qualified part form: the flanks and options covered, the revisions it passed on, and the evidence."""

    form: str
    flanks: Tuple[str, ...]
    options: Tuple[str, ...]
    revisions: Tuple[str, ...]
    evidence: str

    def as_json(self) -> Dict[str, Any]:
        return {"form": self.form, "flanks": list(self.flanks), "options": list(self.options),
                "revisions": list(self.revisions), "evidence": self.evidence}


@dataclass(frozen=True)
class AssemblyCapability:
    """One qualified assembly step: the combinations its evidence covers (``holds`` for a placement, ``meshes`` and
    ``turn_tests`` for a mesh; empty where the step has none), the revisions it passed on, and the evidence."""

    step: str
    revisions: Tuple[str, ...]
    evidence: str
    holds: Tuple[str, ...] = ()
    meshes: Tuple[str, ...] = ()
    turn_tests: Tuple[str, ...] = ()

    @property
    def entry(self) -> Optional[str]:
        return STEP_ENTRIES.get(self.step)

    def as_json(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"step": self.step}
        if self.step == STEP_SAVE:
            out["route"] = "first-native-save-set"
        else:
            out["entry"] = self.entry
        if self.step in (STEP_CREATE, STEP_PLACE):
            out["holds"] = list(self.holds)
        if self.step == STEP_MESH:
            out.update(meshes=list(self.meshes), turnTest=list(self.turn_tests))
        out.update(revisions=list(self.revisions), evidence=self.evidence)
        return out


@dataclass(frozen=True)
class ServiceSettings:
    """How the live tools reach SW-Agent's service pipe. ``owner_token_file`` keeps one owner token across processes,
    so SW-Agent's ledger dedups a request key and a restarted server can poll its jobs (``jobs.service``)."""

    name: str = DEFAULT_SERVICE
    extension: str = DEFAULT_SERVICE
    instance: Optional[str] = None
    owner_token_file: Optional[str] = None
    wait_seconds: int = DEFAULT_WAIT


@dataclass(frozen=True)
class Capabilities:
    parts: Tuple[PartCapability, ...] = ()
    service: ServiceSettings = field(default_factory=ServiceSettings)
    worker_entries: Tuple[str, ...] = DEFAULT_ENTRIES
    source: str = "built-in default: no part form qualified"
    assemblies: Tuple[AssemblyCapability, ...] = ()
    installed: bool = False

    def summary(self) -> Dict[str, Any]:
        out = {"source": self.source, "parts": [p.as_json() for p in self.parts],
               "workerEntries": list(self.worker_entries)}
        if self.assemblies:
            out["assemblies"] = [a.as_json() for a in self.assemblies]
        return out

    def step(self, name: str) -> Optional[AssemblyCapability]:
        return next((a for a in self.assemblies if a.step == name), None)

    def assembly_save(self) -> Optional[AssemblyCapability]:
        if (self.installed or self.service.extension == INSPECTION_EXTENSION) and self.step(STEP_CREATE) is not None:
            return self.step(STEP_SAVE)
        return None

    def assembly_tools(self) -> Tuple[str, ...]:
        """The assembly tools this record offers, in PLAN-MCP §1.2's order: the M2 tools once any M2 step is
        qualified, gear_selection once the selection read is, and gear_check for qualified inspection modes."""
        steps = {a.step for a in self.assemblies}
        offered = (M2_TOOLS if steps & set(M2_STEPS) else ()) + (SELECTION_TOOLS if STEP_SELECTION in steps else ())
        assembly_worker = self.installed or self.service.extension == INSPECTION_EXTENSION
        if assembly_worker and {STEP_ATTACH, STEP_READ, STEP_SELECTION} <= steps:
            offered += ("gear_attach",)
        if assembly_worker and STEP_READ in steps and steps.intersection(INSPECTION_STEPS):
            offered += ("gear_check",)
        return offered


DEFAULT = Capabilities()


# -- reading the file ---------------------------------------------------------------------------------------------


def _texts(value: Any, where: str, allowed: Optional[Sequence[str]] = None) -> Tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise CapabilityError(f"{where} is a list of names.")
    if allowed is not None:
        unknown = [v for v in value if v not in allowed]
        if unknown:
            raise CapabilityError(f"{where} names {', '.join(unknown)}; it takes {', '.join(allowed)}.")
    return tuple(value)


def parse(data: Any, source: str = "", *, installed: bool = False) -> Capabilities:
    """The capabilities a record says. Raises :class:`CapabilityError` for anything it cannot take as said."""
    if not isinstance(data, Mapping) or data.get("schema") != SCHEMA:
        raise CapabilityError(f"The capabilities file is not a {SCHEMA} record.")
    if data.get("schemaVersion") != SCHEMA_VERSION:
        raise CapabilityError(f"The capabilities file is version {data.get('schemaVersion')!r}; this server reads "
                              f"{SCHEMA_VERSION}.")
    unknown = set(data) - {"schema", "schemaVersion", "parts", "assemblies", "service", "workerEntries", "notes"}
    if unknown:
        raise CapabilityError(f"The capabilities file has fields this server does not read: {', '.join(sorted(unknown))}.")
    parts: List[PartCapability] = []
    seen = set()
    for index, raw in enumerate(data.get("parts", [])):
        where = f"parts[{index}]"
        if not isinstance(raw, Mapping) or set(raw) - {"form", "flanks", "options", "revisions", "evidence"}:
            raise CapabilityError(f"{where} is {{form, flanks, options, revisions, evidence}}.")
        form = raw.get("form")
        if form not in FORMS:
            raise CapabilityError(f"{where}.form is {form!r}; it is one of {', '.join(FORMS)}.")
        if form in seen:
            raise CapabilityError(f"{where}.form {form} is listed twice.")
        seen.add(form)
        evidence = raw.get("evidence")
        if not isinstance(evidence, str) or not evidence.strip():
            raise CapabilityError(f"{where}.evidence names the qualification that passed; a form with no evidence is "
                                  "not qualified.")
        revisions = _texts(raw.get("revisions"), f"{where}.revisions")
        if not revisions:
            raise CapabilityError(f"{where}.revisions names at least one SolidWorks revision it passed on.")
        flanks = _texts(raw.get("flanks", ["involute"]), f"{where}.flanks", tuple(FLANKS.values()))
        if form in ("bevel", "crown", "internal_bevel") and flanks != ("involute",):
            raise CapabilityError(f"{where}: a bevel gear has one flank form; list flanks as [\"involute\"].")
        parts.append(PartCapability(form=form, flanks=flanks,
                                    options=_texts(raw.get("options", []), f"{where}.options", OPTIONS),
                                    revisions=revisions, evidence=evidence.strip()))
    raw_service = data.get("service", {})
    if not isinstance(raw_service, Mapping) or set(raw_service) - {"name", "extension", "instance", "ownerTokenFile",
                                                                   "waitSeconds"}:
        raise CapabilityError("service is {name, extension, instance, ownerTokenFile, waitSeconds}.")
    wait = raw_service.get("waitSeconds", DEFAULT_WAIT)
    if isinstance(wait, bool) or not isinstance(wait, int) or not 0 <= wait <= MAX_WAIT:
        raise CapabilityError(f"service.waitSeconds is a whole number from 0 to {MAX_WAIT}.")
    for key in ("name", "extension", "instance", "ownerTokenFile"):
        value = raw_service.get(key)
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise CapabilityError(f"service.{key} is nonblank text when given.")
    service = ServiceSettings(name=raw_service.get("name", DEFAULT_SERVICE),
                              extension=raw_service.get("extension", DEFAULT_SERVICE),
                              instance=raw_service.get("instance"), owner_token_file=raw_service.get("ownerTokenFile"),
                              wait_seconds=wait)
    entries = _texts(data.get("workerEntries", list(DEFAULT_ENTRIES)), "workerEntries")
    if installed and (service.name != DEFAULT_SERVICE or service.extension != DEFAULT_SERVICE or
                      service.instance is not None or service.owner_token_file is not None):
        raise CapabilityError("The installed catalogue must use Gear Generator's SW-Agent launch and data folder.")
    if ENTRY_BUILD not in entries and parts:
        raise CapabilityError("parts are qualified, but workerEntries does not list part.build, the entry that builds "
                              "them.")
    assemblies = _assemblies(data.get("assemblies", []), entries)
    assembly_worker = installed or service.extension == INSPECTION_EXTENSION
    if any(entry.step in INSPECTION_STEPS for entry in assemblies) and not assembly_worker:
        raise CapabilityError(f"Inspection evidence must name the {INSPECTION_EXTENSION} development extension.")
    if any(entry.step == STEP_ATTACH for entry in assemblies):
        if not assembly_worker or not {STEP_READ, STEP_SELECTION} <= {a.step for a in assemblies}:
            raise CapabilityError(f"Attach evidence requires the {INSPECTION_EXTENSION} development extension and "
                                  "qualified read and selection steps.")
    if any(a.step == STEP_ATTACH_PHASE for a in assemblies) and not any(a.step == STEP_ATTACH for a in assemblies):
        raise CapabilityError("phaseTo evidence requires the qualified attach step.")
    if any(entry.step == STEP_SAVE for entry in assemblies):
        if not assembly_worker or not any(a.step == STEP_CREATE for a in assemblies):
            raise CapabilityError(f"Assembly save evidence requires the {INSPECTION_EXTENSION} development extension "
                                  "and qualified assembly creation.")
    return Capabilities(parts=tuple(parts), service=service, worker_entries=entries,
                        source=source or "capabilities record", assemblies=assemblies, installed=installed)


def _assemblies(raw_list: Any, entries: Sequence[str]) -> Tuple[AssemblyCapability, ...]:
    """The ``assemblies`` section: each step once, with its evidence, revisions and the combinations it covers given
    explicitly (no default stands for a measurement), and the worker entry it sends declared in ``workerEntries``."""
    if not isinstance(raw_list, list):
        raise CapabilityError("assemblies is a list of qualified assembly steps.")
    out: List[AssemblyCapability] = []
    for index, raw in enumerate(raw_list):
        where = f"assemblies[{index}]"
        if not isinstance(raw, Mapping):
            raise CapabilityError(f"{where} is {{step, revisions, evidence, …}}.")
        step = raw.get("step")
        if step not in STEPS:
            raise CapabilityError(f"{where}.step is {step!r}; it is one of {', '.join(STEPS)}.")
        if any(a.step == step for a in out):
            raise CapabilityError(f"{where}.step {step} is listed twice.")
        takes = {"step", "revisions", "evidence"} | ({"holds"} if step in (STEP_CREATE, STEP_PLACE) else set()) \
            | ({"meshes", "turnTest"} if step == STEP_MESH else set())
        unknown = sorted(set(raw) - takes)
        if unknown:
            raise CapabilityError(f"{where} ({step}) takes {', '.join(sorted(takes))}, not {', '.join(unknown)}.")
        evidence = raw.get("evidence")
        if not isinstance(evidence, str) or not evidence.strip():
            raise CapabilityError(f"{where}.evidence names the run that qualified {step}; a step with no evidence is "
                                  "not qualified.")
        revisions = _texts(raw.get("revisions"), f"{where}.revisions")
        if not revisions:
            raise CapabilityError(f"{where}.revisions names at least one SolidWorks revision it passed on.")
        entry = STEP_ENTRIES.get(step)
        if entry is not None and entry not in entries:
            raise CapabilityError(f"{where}: {step} sends the worker entry {entry}, and workerEntries does not list "
                                  "it; a step is qualified only through an entry the installed library declares.")
        holds = meshes = turn_tests = ()
        if step in (STEP_CREATE, STEP_PLACE):
            if "holds" not in raw:
                raise CapabilityError(f"{where}.holds names the holds ({', '.join(HOLDS)}) its evidence placed gears "
                                      "with.")
            holds = _texts(raw["holds"], f"{where}.holds", HOLDS)
        if step == STEP_MESH:
            for key in ("meshes", "turnTest"):
                if key not in raw:
                    raise CapabilityError(f"{where}.{key} is required: say which mesh kinds ({', '.join(MESHES)}) and "
                                          f"turn tests ({', '.join(TURN_TESTS)}) its evidence ran.")
            meshes = _texts(raw["meshes"], f"{where}.meshes", MESHES)
            turn_tests = _texts(raw["turnTest"], f"{where}.turnTest", TURN_TESTS)
        for name, value in (("holds", holds), ("meshes", meshes), ("turnTest", turn_tests)):
            if name in raw and not value:
                raise CapabilityError(f"{where}.{name} is empty; leave the step out instead.")
        out.append(AssemblyCapability(step=step, revisions=revisions, evidence=evidence.strip(), holds=holds,
                                      meshes=meshes, turn_tests=turn_tests))
    return tuple(out)


def load(path: Optional[str] = None, environ: Optional[Mapping[str, str]] = None, *,
         installed: bool = False) -> Capabilities:
    """The capabilities in ``path``, else in the file ``GEAR_GENERATOR_MCP_CAPABILITIES`` names, else
    :data:`DEFAULT`. A file named and missing, or one that does not read, raises :class:`CapabilityError`: the server
    does not start on a guess."""
    environ = os.environ if environ is None else environ
    path = path or environ.get(ENVIRONMENT) or None
    if path is None:
        return DEFAULT
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        raise CapabilityError(f"The capabilities file {path} cannot be read: {exc.strerror or exc}.") from None
    try:
        data = json.loads(text, parse_constant=lambda name: (_ for _ in ()).throw(ValueError(name)))
    except ValueError as exc:
        raise CapabilityError(f"The capabilities file {path} is not JSON: {exc}.") from None
    return parse(data, source=os.path.basename(path), installed=installed)


# -- what a gear is, and whether it is covered --------------------------------------------------------------------


@dataclass(frozen=True)
class GearClass:
    """What qualification is judged on: the part's form, its flank and the options it carries."""

    form: str
    flank: str
    options: Tuple[str, ...]

    def as_json(self) -> Dict[str, Any]:
        return {"form": self.form, "flank": self.flank, "options": list(self.options)}

    def words(self) -> str:
        extra = f" with {', '.join(self.options)}" if self.options else ""
        return f"a {self.form.replace('_', ' ')} gear, {self.flank} flank{extra}"


def classify(spec: GearSpec, recipe: str, derived: Any) -> GearClass:
    """The class of a gear that already works out (``kind.derive`` and ``validate`` passed)."""
    if spec.kind == KIND_BEVEL:
        from ..gears.bevel import FORM_CROWN, FORM_INTERNAL
        form = {FORM_CROWN: "crown", FORM_INTERNAL: "internal_bevel"}.get(getattr(derived, "form", ""), "bevel")
    elif spec.teeth_side_value() == TEETH_INTERNAL:
        form = {"spur": "ring", "helical": "helical_ring", "herringbone": "herringbone_ring"}[spec.kind]
    else:
        form = spec.kind
    options = []
    if spec.profile_shift_value() != 0.0:
        options.append("shift")
    if spec.is_printed():
        options.append("printed")
    if spec.has_flat():
        options.append("dflat")
    if spec.groove_mm():
        options.append("groove")
    if spec.has_bore():
        options.append("bore")
    return GearClass(form=form, flank=FLANKS.get(recipe, recipe), options=tuple(options))


def coverage(capabilities: Capabilities, gear: GearClass) -> Tuple[Optional[PartCapability], str]:
    """``(entry, "")`` when a qualified entry covers the gear, else ``(None, the reason as a sentence)``."""
    entry = next((p for p in capabilities.parts if p.form == gear.form), None)
    where = f"({capabilities.source})"
    if entry is None:
        qualified = ", ".join(p.form for p in capabilities.parts) or "none"
        return None, (f"{gear.words().capitalize()} is not qualified for building through SW-Agent: no C# "
                      f"equivalence evidence lists the {gear.form.replace('_', ' ')} form {where}; qualified forms: "
                      f"{qualified}.")
    if gear.flank not in entry.flanks:
        return None, (f"{gear.words().capitalize()} is not qualified: the {gear.form.replace('_', ' ')} form is "
                      f"qualified with {', '.join(entry.flanks)} flanks only {where}.")
    missing = [o for o in gear.options if o not in entry.options]
    if missing:
        return None, (f"{gear.words().capitalize()} is not qualified: the {gear.form.replace('_', ' ')} form's "
                      f"evidence does not cover {', '.join(missing)} {where}.")
    return entry, ""


def step_coverage(capabilities: Capabilities, step: str, *, hold: Optional[str] = None, mesh: Optional[str] = None,
                  turn_test: Optional[bool] = None) -> Tuple[Optional[AssemblyCapability], str]:
    """``(entry, "")`` when a qualified entry covers this assembly step in this combination, else ``(None, the reason
    as a sentence)``. ``hold`` for a placement, ``mesh`` and ``turn_test`` for a mesh."""
    where = f"({capabilities.source})"
    entry = capabilities.step(step)
    if entry is None:
        qualified = ", ".join(a.step for a in capabilities.assemblies) or "none"
        words = STEP_WORDS[step]
        return None, (f"{words[0].upper() + words[1:]} is not qualified through SW-Agent: no evidence lists the "
                      f"{step} step {where}; qualified assembly steps: {qualified}.")
    if hold is not None and hold not in entry.holds:
        return None, (f"{STEP_WORDS[step].capitalize()} held {hold} is not qualified: the {step} step's evidence "
                      f"covers {', '.join(entry.holds)} only {where}.")
    if mesh is not None and mesh not in entry.meshes:
        return None, (f"A {mesh} mesh is not qualified: the mesh step's evidence covers {', '.join(entry.meshes)} "
                      f"meshes only {where}.")
    if turn_test is not None and ("on" if turn_test else "off") not in entry.turn_tests:
        said = "with its turn test" if turn_test else "without its turn test (turnTest: false)"
        return None, (f"A mesh {said} is not qualified: the mesh step's evidence ran it "
                      f"{' and '.join('with' if t == 'on' else 'without' for t in entry.turn_tests)} the turn test "
                      f"only {where}.")
    return entry, ""
