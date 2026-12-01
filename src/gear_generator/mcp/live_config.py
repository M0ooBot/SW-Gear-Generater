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
* **Assemblies.** No assembly job exists in Gear Generator's worker library (its manifest declares ``part.build`` and
  ``part.read``), so ``gear_assembly``, ``gear_place``, ``gear_mesh``, ``gear_selection``, ``gear_attach`` and
  ``gear_check`` stay refused by name whatever the file says; the file's ``workerEntries`` is only reported.

The file (``--capabilities FILE`` or ``GEAR_GENERATOR_MCP_CAPABILITIES``)::

    {"schema": "gear-generator/mcp-live-capabilities", "schemaVersion": 1,
     "parts": [{"form": "spur", "flanks": ["involute"], "options": ["printed", "dflat"],
                "revisions": ["34.0.0", "32.5.0"], "evidence": "probe/results/csharp/m1/spur_involute-..."}],
     "service": {"name": "gear-generator", "extension": "gear-generator", "instance": null,
                 "ownerTokenFile": "C:\\Users\\...\\gear-generator-mcp.owner", "waitSeconds": 120},
     "workerEntries": ["part.build", "part.read"]}

Forms: :data:`FORMS`. Flanks: ``involute``, ``arcs``. Options a gear can carry, each of which an entry must list to
cover it: :data:`OPTIONS`. Nothing here talks to SolidWorks or SW-Agent, or imports ``swcom`` or ``swbuild``.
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

    def summary(self) -> Dict[str, Any]:
        return {"source": self.source, "parts": [p.as_json() for p in self.parts],
                "workerEntries": list(self.worker_entries)}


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


def parse(data: Any, source: str = "") -> Capabilities:
    """The capabilities a record says. Raises :class:`CapabilityError` for anything it cannot take as said."""
    if not isinstance(data, Mapping) or data.get("schema") != SCHEMA:
        raise CapabilityError(f"The capabilities file is not a {SCHEMA} record.")
    if data.get("schemaVersion") != SCHEMA_VERSION:
        raise CapabilityError(f"The capabilities file is version {data.get('schemaVersion')!r}; this server reads "
                              f"{SCHEMA_VERSION}.")
    unknown = set(data) - {"schema", "schemaVersion", "parts", "service", "workerEntries", "notes"}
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
    if ENTRY_BUILD not in entries and parts:
        raise CapabilityError("parts are qualified, but workerEntries does not list part.build, the entry that builds "
                              "them.")
    return Capabilities(parts=tuple(parts), service=service, worker_entries=entries,
                        source=source or "capabilities record")


def load(path: Optional[str] = None, environ: Optional[Mapping[str, str]] = None) -> Capabilities:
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
    return parse(data, source=os.path.basename(path))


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
