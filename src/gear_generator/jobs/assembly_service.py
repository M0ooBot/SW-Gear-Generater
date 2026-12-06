"""M2's assembly jobs through SW-Agent: the routes, the jobs, and how their receipts land in the box (docs/PLAN-MCP.md
§1 *What a row is known by*, §2.3, §2.4, §2.5, §2.8; phase M2; the C# side is ``csharp/GearGenerator.Assembly``).

Three things, each held to what SW-Agent's source at 690c698 (the SDK checkout ``Gear-SWAgent-M1SDK``) and the C#
reader actually accept, not to names guessed for them:

1. **Routes** (:func:`build_route`, :func:`edit_route`, :func:`read_route`), each a ``runExtensionJob`` input for
   :class:`~.service.ServiceTransport`:

   * ``assembly.build``: assembly creation. ``newDocument: "assembly"``, ``edits-open-document``, agent-v1,
     ``agent-managed`` (``AgentWritePreflight.RequireManualRecovery``), and the saved parts it inserts as ``targets``:
     "Only assembly creation accepts saved part targets" (``AgentWriteArguments.Bind``). Each target is a fully
     qualified ``.SLDPRT``, given once, with a stem no other target has (``AgentAssemblyCreate.InspectInputs``); no
     output folder, configuration or expected state (``AgentAssemblyCreate.Inspect``). :class:`~.service.ExtensionRoute`
     refuses targets beside a new document (right for a part), so :class:`AssemblyCreateRoute` adds them after it has
     checked everything else.
   * ``assembly.edit``: the live assembly edit. ``targets[0]`` is the assembly's **documentRef** (``document:`` and a
     GUID; ``AgentWriteArguments.Target`` takes it for a write, ``AgentDocuments.Resolve`` refuses a stale one), then
     the saved parts it inserts (``AgentAssemblyEditPreflight``: ``InspectInputs(request.Targets.Skip(1))``);
     ``agent-managed`` and no output folder; ``params`` only ``preserveExisting`` (always true) and ``mayChange``
     (SW-Agent's component identities, ``locators.live_edit_params``). Never ``discardUnsaved``; never
     ``expectNoNetChange``, which is ``assembly.turn``'s (M4).
   * ``assembly.read``: read-only, one target: the assembly's **path**, or ``doc:<title>`` while it is untitled.
     SW-Agent refuses a ``document:`` read target (``SnippetRequest.ValidateTarget``), so the target is taken from a
     fresh ``sw_describe_document`` of the documentRef the box holds (:func:`described_document`), and the read is
     bound back to that documentRef by the description's path or title (as ``locator_read._check_binding`` does).

2. **Jobs** (:func:`build_request`, :func:`edit_request`, :func:`read_request`): a plan's ``job_fields()`` with the
   request key, ``library`` (§2.3), ``components`` (handle -> ``{name, path}``: exactly the reader's
   ``NeededBindings`` for a write, :func:`needed_bindings`; every component for a read) and ``locators: []``, in the
   reader's order (``AssemblyJobReader.RequiredKeys``), and ``testHooks`` only for the development bundle. Every
   refusal of the C# reader that Python can know before sending is made here first, with the reader's reason. Nothing
   is planned here: the ops, senses, frames and turn test are ``assembly_plan``'s.

3. **Landing** (:func:`land`): SW-Agent's receipt and the job's result, into what the box keeps. The three layers of
   §2.4 are kept apart (:mod:`.result`); a failed change keeps everything it says it left (:class:`PartialChange`).
   What C# read is judged here (§2.2 "C# reads; Python judges"): :func:`mate_problems` and :func:`free_to_turn`
   mirror ``swbuild._mate_problems`` and ``_free_to_turn`` over the readings, held to the originals by tests.

**Identity, never a name** (§1). A component's authoritative identity is the text SW-Agent publishes,
``assembly-object:<documentRef>:component:<token>``, and only SW-Agent's live assembly edit publishes it, in its
receipt (``AgentWriteAct.Assembly``: ``created``, ``occurrences``, ``moved``, ``returned``). So:

* a component a **live edit** inserted takes the identity of the one component SW-Agent's receipt for that change
  says it created **from the same file** (the route refuses two inputs of one file, so the file names it), and the
  Name2 the C# kept must agree; anything else is a contradiction and fails the landing;
* a component **assembly creation** inserted has none: that receipt publishes no components (``AgentWriteAct.Create``:
  ``summary``, ``document``, ``artifacts``, ``verification``, ``openedComponentInputs``). It is known by Name2 and
  file, said so in the row (``identity`` None), and is never let move (``mayChange`` cannot name it);
* such a row is given an identity later only when a live edit's receipt lists **exactly one** occurrence from its
  file, under the Name2 the C# bound it by in that same change (:data:`IDENTITY_CORROBORATED`). Two occurrences of
  one file are never told apart by name: the row stays without;
* a row that has an identity is checked against every later receipt: its identity must be there, from its file, under
  the name the job bound it by. A component the job found by a name the box's component no longer bears (renamed, and
  the name given to another) fails the landing: the change acted on another component than the box's.

**Ownership, before and after the write** (:data:`UNSUPPORTED` ``ownership``). The C# finds a component by Name2 and
file (``GearAssembly`` binds by name, then checks the file); only SW-Agent can resolve an identity, and it publishes
its tokens again in each receipt, where the text is not proven to stay the same (SPEC/09 experiment 3 proves the old
token still *resolves* after a rename; SW-Agent compares tokens with ``SameIdentity``, never as text). So:

* **positively resolved** means the receipt lists the identity text the box holds, exactly; nothing else counts;
* **before any write** (:func:`edit_request`), an edit is refused when the box's record cannot say whose component a
  binding is: two rows of one name, one identity or an identity of another assembly; a row marked
  :attr:`ComponentRow.unresolved` (an earlier receipt did not show its identity) that the job would bind or let move;
  and, given the read just before (``observed``), a bound component missing there, or one with no identity whose file
  shows more components than the box placed from it;
* **at the receipt** (:func:`land`), a component the job bound whose identity the receipt does not show, or one with no
  identity whose file shows more components than the box placed, fails the landing: the write happened and nothing
  proves it was on the box's component, so nothing is claimed, ``made`` and the change id are kept for cleanup, and
  the row is marked so that no later edit binds it by that name until a receipt shows its identity again. Nothing is
  sent again by this module.

**Where the jobs go.** Only the development bundle's manifest (``gear-generator-m2-dev``) declares the assembly
entries, so every route and request names its extension, and anything but that id, exactly, is refused before
sending (:data:`ASSEMBLY_EXTENSIONS`); ``testHooks`` only to that id (:data:`TEST_HOOK_EXTENSIONS`).

**No COM, no SolidWorks.** This module imports neither ``swbuild`` nor ``swcom`` (a test holds it), and sends nothing:
the caller hands a request's ``job`` and ``route`` to ``ServiceTransport.run`` and the answer to :func:`land`.

**What is not supported, by the backend as it stands** (each is refused by name here, or said in a landing's
``notes``): see :data:`UNSUPPORTED`.
"""

from __future__ import annotations

import math
import ntpath
import re
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from .. import findings
from ..gears.base import VALUED_MATES
from ..store import same_path
from ..workbook import layout
from ..workbook.layout import CARRIER_ID_SUFFIX, Frame
from . import locators as lc
from .assembly_plan import (JOB_ASSEMBLY_BUILD, JOB_ASSEMBLY_EDIT, LAYOUT_RIGHT_PLANE, NOTHING_TO_SEND, MeshPlan,
                            PlacePlan, PlanRefused)
from .locators import LocatorError
from .model import SCHEMA, check_request_key
from .parts import LIBRARY_NAME, MIN_LIBRARY_VERSION
from .result import LAYER_CLEAN, LAYER_JOB, LAYER_SW_AGENT, JobOutcome, JobResult, MateReading, ResultError
from .service import ExtensionRoute, ServiceResult
from .transport import TransportError, utf16_units

# -- what the C# reader and SW-Agent take (each named by its source) --------------------------------------------------

ENTRY_BUILD = JOB_ASSEMBLY_BUILD           # AssemblyFindings.JobAssemblyBuild; the entry is named as the job kind
ENTRY_EDIT = JOB_ASSEMBLY_EDIT
ENTRY_READ = "assembly.read"
ENTRIES = (ENTRY_BUILD, ENTRY_EDIT, ENTRY_READ)
JOB_TURN = "assembly.turn"                 # M4: refused by name, here and by AssemblyJobReader
PLAN_KIND = layout.ASSEMBLY_KIND           # AssemblyFindings.AssemblyKind
JOB_KEYS = ("schema", "job", "requestKey", "library", "plan", "components", "senses", "frames",
            "locators")                     # AssemblyJobReader.RequiredKeys
# AssemblyJobReader.OptionalKeys. ``inspect`` is M4's inspection (jobs.inspection sends it); no M2 job carries it.
JOB_OPTIONAL_KEYS = ("turnTest", "testHooks", "inspect")
TEST_HOOK_KEYS = ("wrongFlip",)            # AssemblyJobReader.TestHookKeys
FIELD_KEYS = ("schema", "job", "plan", "senses", "frames")    # what PlacePlan/MeshPlan.job_fields give, + turnTest
LIBRARY = {"name": LIBRARY_NAME, "minVersion": MIN_LIBRARY_VERSION}   # §2.3; AssemblyJobReader.Library
ASSEMBLY_REF = "asm"                       # AssemblyFindings.AssemblyRef: the assembly's own planes
SW_DOC_ASSEMBLY = 2                        # swDocumentTypes_e.swDocASSEMBLY, AgentDocumentState.Type
RECOVERY = "agent-managed"                 # the only policy either assembly route admits
DEV_EXTENSION = "gear-generator-m2-dev"    # csharp/GearGenerator.Assembly.DevBundle/extension.json "id"
# The extensions whose manifest declares assembly.build, assembly.edit and assembly.read (a test holds this to the
# manifests): SW-Agent resolves an entry only in the named extension's manifest, so a job sent elsewhere is refused.
ASSEMBLY_EXTENSIONS = (DEV_EXTENSION,)
TEST_HOOK_EXTENSIONS = (DEV_EXTENSION,)    # whose entries pass allowTestHooks (DevEntries.cs); production's refuse
CREATED_COUNT_KEYS = ("documents", "components", "mates")   # ResultFit.Receipt's createdCounts
EDIT_PARAMS = ("preserveExisting", "mayChange")   # what a gear edit sends (locators.PARAM_KEYS less M4's)
MAX_SUMMARY_LINE = 240                     # ExtensionJobs.Prepare

# Where a row's identity came from.
IDENTITY_CREATED = "created"               # SW-Agent's receipt: this change created it, from this file
IDENTITY_CORROBORATED = "occurrences"      # SW-Agent's receipt: the one occurrence of its file, under the bound name

# The C# result's readings (AssemblyBuild.ReadMates / ReadFrames, AssemblyRead.Run).
READ_KEYS_EDIT = ("mateStatuses", "constrained", "frames", "turnedSincePlacedDeg")
READ_KEYS_READ = ("frames", "constrained", "occurrences", "configuration")
OCCURRENCE_READ_KEYS = ("name", "path", "fixed", "suppression", "frame")
# The turn test's report (TurnTestRun.Run): always these; the optional ones once reached (startDeg, back, gears), when
# the test was stopped by an exception (interrupted), and putBack unless ResultFit.Failure left it out (notCarried).
TURN_REPORT_KEYS = ("drive", "plannedStartDeg", "stepDeg", "driveSenseMeasured", "left", "trouble", "ok", "failures")
TURN_REPORT_OPTIONAL = ("startDeg", "back", "gears", "interrupted", "putBack")
PUT_BACK_KEYS = ("step", "ok")
PUT_BACK_FAILED_KEYS = ("step", "ok", "type", "error")
TURN_GEAR_KEYS = ("gear", "handle", "measuredDeg", "expectedDeg", "ok")
ROTATION_TOLERANCE = 1e-9                  # a frame's rotation is orthonormal to this (Frames.IsRotation)
_WINDOWS_PATH = re.compile(r"^(?:[A-Za-z]:\\|\\\\[^\\]+\\[^\\]+\\)")   # AssemblyJobReader.WindowsPath

BUILD_PUBLISHES_NO_IDENTITY = (
    "SW-Agent's assembly creation publishes no component identities (its receipt holds the document, artifacts and "
    "inputs only), so {names} {verb} known by Name2 and file until a live edit's receipt names {pronoun}, and no "
    "edit may let {pronoun} move meanwhile.")
PROTECTED_WITHOUT_IDENTITY = (
    "{names} {verb} no SW-Agent identity yet, so mayChange cannot name {pronoun}: this edit fails if {pronoun} "
    "{move}.")

#: What the backend does not support at this commit, each with the reason. Refused by name where a request would need
#: it; said in a landing's notes where it shapes what the landing could know.
UNSUPPORTED: Mapping[str, str] = {
    "manifest": ("The gear-generator manifest (csharp/GearGenerator.Worker/extension.json) declares only part.build "
                 "and part.read, and SW-Agent resolves an entry only in the named extension's manifest "
                 "(WorkerLibraryFiles.RequireEntry). Only the development bundle gear-generator-m2-dev "
                 "(csharp/GearGenerator.Assembly.DevBundle/extension.json) declares assembly.build, assembly.edit and "
                 "assembly.read, so an assembly job is sent to that extension id exactly, as the server's "
                 "capabilities name it, and to no other."),
    JOB_TURN: ("assembly.turn (the turn test alone, gear_check {turn}) comes with M4: AssemblyJobReader refuses it by "
               "name, so no such job is sent."),
    "interference": ("Interference is not part of assembly.read: SW-Agent's experiment 6 found "
                     "InterferenceDetectionManager clears the selection and sets the save flag, so it is no verified "
                     "read; it comes with M4 as a live edit with no net change (jobs.inspection)."),
    "locators": ("A user's entity (a locator, an ext: mate reference) comes with M3: AssemblyJobReader refuses any "
                 "locator, so none is sent."),
    "asm-drive": ("A turn test driven against the assembly's own plane (asm:planeN) is not proven as a drive reference "
                  "(PLAN-MCP §2.8 step 2; M3 probes it first): AssemblyJobReader refuses it, so it is not sent."),
    "build-turn-test": ("A turn test needs Kit.Assembly.Restoring, which only the live assembly edit grants; assembly "
                        "creation carries none."),
    "remake-hook": ("The wrong-Flip test hook (testHooks.wrongFlip, M2's \"a mesh that does not turn right\") is "
                    "taken only by the development bundle's entries (extension gear-generator-m2-dev, which pass "
                    "allowTestHooks); the production entries refuse it, so a job with hooks is made only for that "
                    "extension id exactly, and such a job never succeeds."),
    "bound-only-identity": ("An identity is taken for a component that has none only from a live edit that bound it "
                            "(the C# found it by Name2 and file in that change); an edit that does not use a "
                            "component binds nothing for it (AssemblyJobReader.NeededBindings), so a gear placed by "
                            "assembly.build has no identity until an edit uses it, and is protected (cannot move) in "
                            "every edit before that."),
    "last-resort-failure": ("A failed result too large for SW-Agent's inline limit is cut by the C# "
                            "(ResultFit.Failure), last of all to its receipt (ResultFit.Receipt): failuresCount, at "
                            "most three failures, created's lists shortened beside createdCounts {documents, "
                            "components, mates}, texts clipped, the turn test's report not carried (notCarried). It "
                            "is read as a JobResult; PartialChange.created_counts keeps the counts, and a list "
                            "shorter than its count is said, never read as all that was created. Cleanup goes by the "
                            "change id, which covers everything the change created."),
    "unreadable-failure": ("A failed change whose job result jobs.result.parse refuses lands from the raw "
                           "extensionResult and SW-Agent's receipt (PartialChange.raw), its failures, stop, created "
                           "names and createdCounts read leniently, so nothing it says it left is lost."),
    "identity-read": ("No read publishes component identities: SW-Agent's identities come only in a live edit's "
                      "receipt, and assembly.read reads Name2s. A component renamed since the last receipt is "
                      "refused by name by the C# (it finds components by Name2 and file), and if another component "
                      "was given the old name the edit acts on it, which only the edit's receipt then shows; nothing "
                      "is re-bound from a name."),
    "ownership": ("No route resolves a component identity before a write and tells Python what it resolved to: "
                  "SW-Agent resolves params.mayChange in its preflight only to refuse an absent one, and the C# finds "
                  "components by Name2 and file. So an edit is refused before it is sent when the box's record cannot "
                  "say whose component a binding is, and otherwise ownership is proven only by the edit's receipt "
                  "listing the identity text the box holds, exactly: an edit whose receipt does not prove it fails "
                  "after the write, is left for cleanup by its change id, and is never sent again from here."),
    "build-identity": BUILD_PUBLISHES_NO_IDENTITY.format(names="the components it inserts", verb="are",
                                                          pronoun="them"),
    "read-document-ref": ("A read cannot name the documentRef (SnippetRequest.ValidateTarget refuses a document: "
                          "target, and the C# read returns documentRef \"\"); it is bound to the box's documentRef only "
                          "by a fresh sw_describe_document's path or untitled title."),
    "untitled-read-title": ("An untitled assembly is read by doc:<title>, which SW-Agent matches by title "
                            "(AgentDocuments.Resolve); two open documents of one title are refused there, never "
                            "guessed between."),
}


class AssemblyServiceError(ValueError):
    """A request that cannot be sent, or an answer that cannot be taken, said as a sentence."""


# -- the box's assembly, as SW-Agent and the job last evidenced it -------------------------------------------------


@dataclass(frozen=True)
class AssemblyDocument:
    """The assembly: SW-Agent's ``documentRef`` (what every edit targets), its title and path as last described
    (the path is empty while it is untitled), and the change that made it."""

    document_ref: str
    title: str
    path: str = ""
    change_id: str = ""
    configuration: Optional[str] = None

    @property
    def read_target(self) -> str:
        """What a read is targeted by: the path, or ``doc:<title>`` while untitled."""
        return self.path if self.path else f"doc:{self.title}"


@dataclass(frozen=True)
class ComponentRow:
    """One component the box holds in the assembly: its plan ``handle`` (``layout``, ``gear1`` …), the box's ``gear``
    id (``""`` for the layout part), the Name2 and file the job last bound or kept it by, and SW-Agent's ``identity``
    (None until a live edit's receipt names it), with ``source`` (:data:`IDENTITY_CREATED` or
    :data:`IDENTITY_CORROBORATED`) and the change whose receipt gave it (``evidence``). ``unresolved``: the change whose
    receipt did not list ``identity`` by its exact text; until a later receipt lists it again, no edit binds the row
    (the name it would be found by may be another component's now) or lets it move."""

    handle: str
    name: str
    path: str
    gear: str = ""
    identity: Optional[str] = None
    source: str = ""
    evidence: str = ""
    unresolved: str = ""


@dataclass(frozen=True)
class MateRow:
    """A mate a change of the box made, by its name and, once a live edit's receipt names it, SW-Agent's identity."""

    name: str
    identity: Optional[str] = None
    change_id: str = ""


@dataclass(frozen=True)
class AssemblyRecord:
    """The box's assembly as the last landed change left it."""

    document: AssemblyDocument
    components: Tuple[ComponentRow, ...] = ()
    mates: Tuple[MateRow, ...] = ()

    def component(self, handle: str) -> Optional[ComponentRow]:
        return next((c for c in self.components if c.handle == handle), None)

    def identities(self) -> Tuple[str, ...]:
        """Every identity the box holds in this assembly, in row order."""
        return tuple(c.identity for c in self.components if c.identity)

    def unresolved(self) -> Tuple[str, ...]:
        """The handles of the rows an earlier receipt did not show by their identity
        (:attr:`ComponentRow.unresolved`)."""
        return tuple(c.handle for c in self.components if c.unresolved)


# -- the routes ---------------------------------------------------------------------------------------------------


def _part_paths(paths: Sequence[str], what: str) -> Tuple[str, ...]:
    """``AgentAssemblyCreate.InspectInputs``' rules for the parts a change inserts, as Python can check them: fully
    qualified Windows paths of saved parts (``.SLDPRT``), each file once, no two with one stem (SolidWorks' titles
    would be ambiguous). SW-Agent checks the rest (on disk, closed or open read-only, not in its private data)."""
    out: List[str] = []
    stems: Dict[str, str] = {}
    for path in paths:
        if not isinstance(path, str) or not path.strip():
            raise AssemblyServiceError(f"{what}: a part to insert is named by its path.")
        if not _WINDOWS_PATH.match(path):
            raise AssemblyServiceError(f"{what}: {path!r} is not a fully qualified Windows path, which SW-Agent "
                                       "requires of a component input.")
        if not path.lower().endswith(".sldprt"):
            raise AssemblyServiceError(f"{what}: {path!r} is not a saved part (.SLDPRT).")
        if any(same_path(path, seen) for seen in out):
            raise AssemblyServiceError(f"{what}: {path!r} is given twice; SW-Agent takes each component input once.")
        stem = ntpath.splitext(ntpath.basename(path))[0].casefold()
        if stem in stems:
            raise AssemblyServiceError(f"{what}: {path!r} and {stems[stem]!r} share the title {stem!r}, which "
                                       "SW-Agent refuses as ambiguous; save one under another name.")
        stems[stem] = path
        out.append(path)
    return tuple(out)


def _line(text: str) -> str:
    """One summary line: single-line, at most :data:`MAX_SUMMARY_LINE` UTF-16 units."""
    text = " ".join(str(text).split())
    while utf16_units(text) > MAX_SUMMARY_LINE:
        text = text[:max(1, len(text) - (utf16_units(text) - MAX_SUMMARY_LINE) - 1)].rstrip() + "…"
    return text or "-"


def check_extension(extension: Any) -> str:
    """``extension`` when its manifest declares the assembly entries (:data:`ASSEMBLY_EXTENSIONS`, compared exactly,
    as SW-Agent compares an extension id); else :class:`AssemblyServiceError` with the reason, before anything is
    sent."""
    if not isinstance(extension, str) or extension not in ASSEMBLY_EXTENSIONS:
        raise AssemblyServiceError(f"An assembly job is sent to the extension {extension!r}, which declares no "
                                   f"assembly entry; it goes to {_and(list(ASSEMBLY_EXTENSIONS))} only. "
                                   + UNSUPPORTED["manifest"])
    return extension


def check_test_hook_extension(extension: Any) -> str:
    """``extension`` when its entries take ``testHooks`` (:data:`TEST_HOOK_EXTENSIONS`, exactly); else refused."""
    if not isinstance(extension, str) or extension not in TEST_HOOK_EXTENSIONS:
        raise AssemblyServiceError("testHooks build a deliberate fault, which only the development bundle's entries "
                                   f"take ({_and(list(TEST_HOOK_EXTENSIONS))}); {extension!r} is not that "
                                   "extension, so no hook is sent to it. " + UNSUPPORTED["remake-hook"])
    return extension


@dataclass(frozen=True)
class AssemblyRoute(ExtensionRoute):
    """An assembly entry's route: :class:`~.service.ExtensionRoute`, refused unless its ``entry`` is one of
    :data:`ENTRIES` and its ``extension`` one that declares them (:func:`check_extension`), however it was made."""

    def input(self, job: Any) -> Dict[str, Any]:
        if self.entry not in ENTRIES:
            raise AssemblyServiceError(f"{self.entry!r} is not an assembly entry ({', '.join(ENTRIES)}).")
        check_extension(self.extension)
        return ExtensionRoute.input(self, job)


@dataclass(frozen=True)
class AssemblyCreateRoute(AssemblyRoute):
    """The ``assembly.build`` route: :class:`~.service.ExtensionRoute` with the saved parts as ``targets`` beside
    ``newDocument: "assembly"``, which the base refuses (it is right to, for a part)."""

    def input(self, job: Any) -> Dict[str, Any]:
        if self.entry != ENTRY_BUILD:
            raise AssemblyServiceError(f"Assembly creation is the {ENTRY_BUILD} entry, not {self.entry!r}.")
        check_extension(self.extension)
        if self.new_document != "assembly" or self.effects != "edits-open-document":
            raise AssemblyServiceError("Assembly creation is newDocument \"assembly\" with effects "
                                       "\"edits-open-document\".")
        if self.write_contract != "agent-v1" or self.recovery_policy != RECOVERY:
            raise AssemblyServiceError("Assembly creation is an agent-v1 write with recoveryPolicy agent-managed "
                                       "(SW-Agent refuses verified-only there).")
        if self.output_folder is not None or self.active_configuration is not None or self.expected_state is not None:
            raise AssemblyServiceError("Assembly creation takes no output folder, configuration or expected state: it "
                                       "is an in-memory edit of the default template's one configuration.")
        if self.params:
            raise AssemblyServiceError("Assembly creation sends no params.")
        targets = _part_paths(self.targets, "Assembly creation")
        if not targets:
            raise AssemblyServiceError("Assembly creation names the saved parts it inserts as targets.")
        out = ExtensionRoute.input(replace(self, targets=()), job)
        out["targets"] = list(targets)
        return out


def build_route(part_paths: Sequence[str], *, extension: str, purpose: Optional[str] = None,
                summary: Sequence[str] = (), timeout_minutes: Optional[int] = None) -> AssemblyCreateRoute:
    """The ``assembly.build`` route inserting ``part_paths`` (in the job's order), to ``extension`` (the configured
    one; :func:`check_extension`)."""
    check_extension(extension)
    paths = _part_paths(part_paths, "Assembly creation")
    lines = list(summary) or [f"Make a new assembly holding {len(paths)} saved part(s): "
                              + ", ".join(ntpath.basename(p) for p in paths)]
    lines.append("Nothing is saved; the assembly is left open, untitled.")
    return AssemblyCreateRoute(entry=ENTRY_BUILD, purpose=purpose or "Make a gear assembly with Gear Generator's "
                               "library: the layout part fixed at its origin and the first gear on its shaft.",
                               summary=tuple(_line(s) for s in lines[:12]), extension=extension,
                               effects="edits-open-document", new_document="assembly", targets=paths,
                               write_contract="agent-v1", recovery_policy=RECOVERY, timeout_minutes=timeout_minutes)


def edit_route(document_ref: str, part_paths: Sequence[str], params: Mapping[str, Any], *, extension: str,
               purpose: Optional[str] = None, summary: Sequence[str] = (),
               timeout_minutes: Optional[int] = None) -> AssemblyRoute:
    """The ``assembly.edit`` route of the open assembly ``document_ref``, inserting ``part_paths``, with ``params``
    as :func:`edit_params` writes them, to ``extension`` (:func:`check_extension`)."""
    check_extension(extension)
    try:
        lc.check_document_ref(document_ref)
    except LocatorError as exc:
        raise AssemblyServiceError(str(exc)) from None
    paths = _part_paths(part_paths, "The assembly edit")
    params = dict(params)
    unknown = sorted(set(params) - set(EDIT_PARAMS))
    if unknown:
        raise AssemblyServiceError(f"A gear edit sends only {', '.join(EDIT_PARAMS)} as params, not "
                                   f"{', '.join(unknown)} (discardUnsaved would throw away the user's work; "
                                   "expectNoNetChange is assembly.turn's, M4).")
    if params.get("preserveExisting") is not True:
        raise AssemblyServiceError("Every gear edit is sent with preserveExisting, so SW-Agent fails it when anything "
                                   "existing is removed, changed or moved without leave.")
    may = params.get("mayChange", [])
    if not isinstance(may, list):
        raise AssemblyServiceError("params.mayChange is a list of component identities.")
    for text in may:
        try:
            lc.parse_identity(text, document_ref, lc.COMPONENT)
        except LocatorError as exc:
            raise AssemblyServiceError(f"params.mayChange: {exc}") from None
    lines = list(summary) or ["Edit the gear assembly in memory: " + (
        f"insert {', '.join(ntpath.basename(p) for p in paths)}" if paths else "make mates between its gears") + "."]
    lines.append("Existing components and mates are preserved; nothing is saved.")
    return AssemblyRoute(entry=ENTRY_EDIT, purpose=purpose or "Place or mesh gears in the open gear assembly with "
                          "Gear Generator's library.", summary=tuple(_line(s) for s in lines[:12]), extension=extension,
                          effects="edits-open-document", new_document=None, targets=(document_ref,) + paths,
                          write_contract="agent-v1", recovery_policy=RECOVERY, timeout_minutes=timeout_minutes,
                          params=params)


def read_route(target: str, *, extension: str, purpose: Optional[str] = None,
               timeout_minutes: Optional[int] = None) -> AssemblyRoute:
    """The ``assembly.read`` route: read-only, the assembly's path or ``doc:<title>`` while untitled, to ``extension``
    (:func:`check_extension`). A documentRef is refused: SW-Agent refuses it as a read target."""
    check_extension(extension)
    if not isinstance(target, str) or not target.strip():
        raise AssemblyServiceError("The read names its assembly: its path, or doc:<title> while it is untitled.")
    if target.startswith("document:"):
        raise AssemblyServiceError("A read-only job is targeted by the assembly's path, or doc:<title> while it is "
                                   "untitled; SW-Agent refuses a documentRef as a read target "
                                   "(SnippetRequest.ValidateTarget).")
    if target.lower().startswith("doc:"):
        if not target[4:].strip():
            raise AssemblyServiceError("doc: is followed by the untitled assembly's title.")
    elif not target.lower().endswith(".sldasm"):
        raise AssemblyServiceError(f"{target!r} is not an assembly (.SLDASM) or doc:<title>.")
    return AssemblyRoute(entry=ENTRY_READ, purpose=purpose or "Read the gear assembly's frames and mates for Gear "
                          "Generator's checks.", summary=("Reads the frames, mates and constrained status of the box's "
                                                          "components; changes nothing.",),
                          extension=extension, effects="read-only", new_document=None, targets=(target,),
                          write_contract=None, recovery_policy=None, timeout_minutes=timeout_minutes)


# -- the current document ---------------------------------------------------------------------------------------


def described_document(described: Any, document_ref: str) -> AssemblyDocument:
    """``sw_describe_document``'s document state for ``document_ref``, checked: the same documentRef, an assembly,
    visible; its current title and path. Raises :class:`AssemblyServiceError` (SW-Agent found another document, or
    none: nothing is guessed from a title)."""
    try:
        lc.check_document_ref(document_ref)
    except LocatorError as exc:
        raise AssemblyServiceError(str(exc)) from None
    if isinstance(described, Mapping) and isinstance(described.get("document"), Mapping) \
            and "documentRef" not in described:
        described = described["document"]
    if not isinstance(described, Mapping):
        raise AssemblyServiceError("No description of the assembly was given; describe its documentRef with "
                                   "sw_describe_document first.")
    if described.get("documentRef") != document_ref:
        raise AssemblyServiceError(f"The description is of {described.get('documentRef')!r}, not the box's assembly "
                                   f"{document_ref}; nothing is sent.")
    kind = described.get("type")
    if isinstance(kind, bool) or kind != SW_DOC_ASSEMBLY:
        raise AssemblyServiceError(f"{document_ref} is a document of type {kind!r}, not an assembly "
                                   f"({SW_DOC_ASSEMBLY}); nothing is sent.")
    if described.get("visible") is False:
        raise AssemblyServiceError(f"{document_ref} is not visible, and SW-Agent edits and reads only a visible "
                                   "assembly; show it first.")
    title, path = described.get("title"), described.get("path", "")
    if not isinstance(title, str) or not title.strip() or not isinstance(path, str):
        raise AssemblyServiceError("The description has no title, or a path that is not text.")
    if path and not path.lower().endswith(".sldasm"):
        raise AssemblyServiceError(f"{document_ref} is saved as {path!r}, which is not an assembly file.")
    configuration = described.get("configuration")
    return AssemblyDocument(document_ref, title, path,
                            configuration=configuration if isinstance(configuration, str) else None)


# -- the jobs -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class AssemblyRequest:
    """One assembly job ready to send: its ``kind``, ``request_key``, the ``job`` (the C# reader's wire form) and its
    ``route``; what landing it needs (the assembly's ``document`` as described before sending, ``inserted`` handles
    and files in op order, ``gear_of`` handle -> gear id, the ``params`` sent, the ``record`` before the change) and
    ``notes`` for the tool's result."""

    kind: str
    request_key: str
    job: Mapping[str, Any]
    route: AssemblyRoute
    document: Optional[AssemblyDocument]
    inserted: Tuple[Tuple[str, str], ...]
    gear_of: Mapping[str, str]
    params: Mapping[str, Any]
    record: Optional[AssemblyRecord]
    turn_test: bool = False
    notes: Tuple[str, ...] = ()

    def input(self) -> Dict[str, Any]:
        """``runExtensionJob``'s input, checked as SW-Agent checks it (what ``ServiceTransport.submit`` sends), and
        held to this module's rules however the request was put together: an assembly route to an extension that
        declares the entry, the job's kind that entry's, and ``testHooks`` only to the development bundle."""
        if not isinstance(self.route, AssemblyRoute):
            raise AssemblyServiceError("An assembly job goes by an assembly route (build_route, edit_route, "
                                       "read_route).")
        if self.job.get("job") != self.route.entry or self.kind != self.route.entry:
            raise AssemblyServiceError(f"The job is {self.job.get('job')!r} and its route is {self.route.entry!r}.")
        if "testHooks" in self.job:
            check_test_hook_extension(self.route.extension)
        return self.route.input(self.job)


def _refused(exc: Exception) -> AssemblyServiceError:
    return AssemblyServiceError(str(exc))


def _windows_part(path: Any, what: str) -> str:
    if not isinstance(path, str) or not _WINDOWS_PATH.match(path):
        raise AssemblyServiceError(f"{what} is {path!r}, which is not a Windows path (C:\\… or \\\\server\\share\\…); "
                                   "SolidWorks reads Windows paths only.")
    if not path.lower().endswith(".sldprt"):
        raise AssemblyServiceError(f"{what} is {path!r}, which is not a saved part (.SLDPRT).")
    return path


def needed_bindings(ops: Sequence[Mapping[str, Any]], frame_handles: Sequence[str],
                    turn: Optional[Mapping[str, Any]]) -> List[str]:
    """``AssemblyJobReader.NeededBindings``: every handle the job uses (a step's component, a mate's side but the
    assembly's own planes, ``frames``, the turn test's handles and its ``against`` plane's component) that it does not
    insert itself, in first use. ``components`` binds exactly these."""
    inserted = {op.get("id") for op in ops if op.get("op") == "AddComponent"}
    used: List[str] = []

    def use(handle: Any) -> None:
        if isinstance(handle, str) and handle and handle != ASSEMBLY_REF and handle not in inserted \
                and handle not in used:
            used.append(handle)

    for op in ops:
        kind = op.get("op")
        if kind in ("Place", "Fix", "Unfix"):
            use(op.get("component"))
        elif kind == "Mate":
            for side in (op.get("a"), op.get("b")):
                if isinstance(side, str):
                    use(side if op.get("kind") == "lock" else side.partition(":")[0])
    for handle in frame_handles:
        use(handle)
    if turn is not None:
        for handle in turn.get("handles", ()):
            use(handle)
        use(str(turn.get("against", "")).partition(":")[0])
    return used


def assemble_job(fields: Mapping[str, Any], request_key: str, components: Mapping[str, Tuple[str, str]], *,
                 test_hooks: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """The whole job (``AssemblyJobReader``'s wire, schema 1) from a plan's ``job_fields()``: ``requestKey``,
    ``library`` (§2.3: this library's name and the minVersion the part jobs ask for), ``components`` and
    ``locators: []`` added, in the reader's order. ``components`` (handle -> (Name2, path), what earlier changes left)
    must hold every handle the job uses and does not insert; the job binds exactly those
    (:func:`needed_bindings`), or, for a read, every component given. ``test_hooks``: gear mate names for the
    development bundle's ``testHooks.wrongFlip``. Refuses, with the reader's reason, what the reader would refuse and
    Python can know beforehand."""
    try:
        check_request_key(request_key)
    except ValueError as exc:
        raise _refused(exc) from None
    if not isinstance(fields, Mapping):
        raise AssemblyServiceError("The job's fields are not an object.")
    missing = [k for k in FIELD_KEYS if k not in fields]
    extra = sorted(set(fields) - set(FIELD_KEYS) - {"turnTest"})
    if missing or extra:
        raise AssemblyServiceError("The plan's job fields " + "; ".join(
            (["lack " + ", ".join(missing)] if missing else []) + (["name " + ", ".join(extra)] if extra else []))
            + " (the assembler adds requestKey, library, components, locators and testHooks; no other key is read).")
    if isinstance(fields["schema"], bool) or fields["schema"] != SCHEMA:
        raise AssemblyServiceError(f"The job is schema {fields['schema']!r}; the C# reads schema {SCHEMA}.")
    kind = fields["job"]
    if kind == JOB_TURN:
        raise AssemblyServiceError(UNSUPPORTED[JOB_TURN])
    if kind not in ENTRIES:
        raise AssemblyServiceError(f"The job is {kind!r}; the library serves {', '.join(ENTRIES)}.")
    plan = fields["plan"]
    if not isinstance(plan, Mapping) or set(plan) != {"kind", "recipe", "ops"} or plan["kind"] != PLAN_KIND \
            or not isinstance(plan["ops"], list) or not all(isinstance(op, Mapping) for op in plan["ops"]):
        raise AssemblyServiceError(f"The job's plan is not an assembly plan ({{kind: {PLAN_KIND!r}, recipe, ops}}).")
    ops = plan["ops"]
    for name in ("senses", "frames"):
        if not isinstance(fields[name], Mapping):
            raise AssemblyServiceError(f"The job's {name} is not an object.")
    turn = fields.get("turnTest")
    if turn is not None and not isinstance(turn, Mapping):
        raise AssemblyServiceError("The job's turnTest is not an object.")
    given: Dict[str, Dict[str, str]] = {}
    for handle, (name, path) in components.items():
        if not isinstance(name, str) or not name.strip():
            raise AssemblyServiceError(f"components.{handle} has no name.")
        given[handle] = {"name": name, "path": _windows_part(path, f"components.{handle}")}

    if kind == ENTRY_READ:
        if ops or fields["senses"] or fields["frames"] or turn is not None:
            raise AssemblyServiceError("An assembly.read job carries no ops, senses, frames or turn test.")
        if test_hooks:
            raise AssemblyServiceError("An assembly.read job carries no testHooks: it makes nothing to leave wrong.")
        bound = given
    else:
        if not ops:
            raise AssemblyServiceError(f"An {kind} job with no ops makes nothing; send none.")
        kinds = [op.get("op") for op in ops]
        build = kind == ENTRY_BUILD
        if build and kinds[0] != "NewAssembly":
            raise AssemblyServiceError("An assembly.build change starts by making the assembly.")
        if not build and "NewAssembly" in kinds:
            raise AssemblyServiceError("An assembly.edit change makes no document.")
        if "NewAssembly" in kinds[1:]:
            raise AssemblyServiceError("NewAssembly is only ever the first step.")
        if kinds[0] == "NewAssembly" and ops[0].get("template", ""):
            raise AssemblyServiceError("A template other than SolidWorks' default is refused for now (PLAN-MCP §8, "
                                       "decision 13).")
        if [i for i, k in enumerate(kinds) if k == "Rebuild"] != [len(ops) - 1]:
            raise AssemblyServiceError("A change rebuilds once, as its last step.")
        if build and turn is not None:
            raise AssemblyServiceError(UNSUPPORTED["build-turn-test"])
        inserted: List[str] = []
        for op in ops:
            if op.get("op") == "AddComponent":
                if op.get("id") in inserted or op.get("id") in given:
                    raise AssemblyServiceError(f"The component {op.get('id')} is inserted twice, or is one an "
                                               "earlier change made.")
                _windows_part(op.get("path"), f"{op.get('id')}'s part")
                inserted.append(op["id"])
            elif op.get("op") == "Mate":
                for side in (op.get("a"), op.get("b")):
                    if not isinstance(side, str):
                        raise AssemblyServiceError("A mate names its two sides as text.")
                    if side.startswith("ext:"):
                        raise AssemblyServiceError(UNSUPPORTED["locators"])
        if turn is not None:
            against = str(turn.get("against", ""))
            if against.partition(":")[0] == ASSEMBLY_REF:
                raise AssemblyServiceError(UNSUPPORTED["asm-drive"])
            if against != LAYOUT_RIGHT_PLANE:
                raise AssemblyServiceError(f"The turn test is driven against {against!r}; in an assembly this server "
                                           f"made it is the layout part's Right plane ({LAYOUT_RIGHT_PLANE}).")
        needed = needed_bindings(ops, list(fields["frames"]), turn)
        if build and needed:
            raise AssemblyServiceError("An assembly.build change makes its assembly, so no component of an earlier "
                                       f"change can be used ({', '.join(needed)}).")
        absent = [h for h in needed if h not in given]
        if absent:
            raise AssemblyServiceError(f"The job uses {_and(absent)}, which {'is' if len(absent) == 1 else 'are'} "
                                       "neither inserted by this change nor one the box holds.")
        bound = {h: given[h] for h in needed}
        gear_mates = [(op.get("name") or op.get("id")) for op in ops
                      if op.get("op") == "Mate" and op.get("kind") == "gear"]
        for name in gear_mates:
            if name not in fields["senses"]:
                raise AssemblyServiceError(f"The gear mate {name} carries no sense; that is a fault in Gear "
                                           "Generator.")
        for name in fields["senses"]:
            if name not in gear_mates:
                raise AssemblyServiceError(f"The job carries a sense for {name!r}, which is no gear mate it makes.")
        for handle in inserted:
            if handle not in fields["frames"]:
                raise AssemblyServiceError(f"The job inserts {handle} and carries no frame to read it back against.")
        if turn is not None and not gear_mates:
            raise AssemblyServiceError("The job carries a turn test and makes no gear mate; the turn test alone comes "
                                       "with M4 (assembly.turn).")
        if test_hooks is not None:
            hooks = list(test_hooks)
            if kind != ENTRY_EDIT or turn is None:
                raise AssemblyServiceError("testHooks.wrongFlip leaves a gear mate turning its gears the wrong way, so "
                                           "it is taken only by an assembly.edit whose turn test must catch it.")
            if not hooks:
                raise AssemblyServiceError("testHooks.wrongFlip names no gear mate; send no testHooks instead.")
            if len(set(hooks)) != len(hooks):
                raise AssemblyServiceError("testHooks.wrongFlip names a gear mate twice.")
            for name in hooks:
                if name not in gear_mates:
                    raise AssemblyServiceError(f"testHooks.wrongFlip names {name!r}, which is no gear mate this job "
                                               "makes.")
    data: Dict[str, Any] = {"schema": fields["schema"], "job": kind, "requestKey": request_key,
                            "library": dict(LIBRARY), "plan": dict(plan), "components": bound,
                            "senses": dict(fields["senses"]), "frames": dict(fields["frames"]), "locators": []}
    if turn is not None:
        data["turnTest"] = turn
    if test_hooks is not None:
        data["testHooks"] = {"wrongFlip": list(test_hooks)}
    return data


def _gear_of(plan: Union[PlacePlan, MeshPlan]) -> Dict[str, str]:
    out = {layout.LAYOUT_HANDLE: ""}
    out.update({p.handle: p.gear for p in plan.box.placements})
    return out


def _inserted(fields: Mapping[str, Any]) -> Tuple[Tuple[str, str], ...]:
    return tuple((op["id"], op["path"]) for op in fields["plan"]["ops"] if op.get("op") == "AddComponent")


def _plan_problems(plan: Union[PlacePlan, MeshPlan]) -> None:
    problems = plan.problems()
    if problems:
        raise AssemblyServiceError("No job is made: " + " ".join(problems))


def _and(items: Sequence[str]) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def build_request(plan: PlacePlan, request_key: str, *, extension: str, purpose: Optional[str] = None,
                  timeout_minutes: Optional[int] = None) -> AssemblyRequest:
    """The first ``gear_place`` of a new gearbox: ``assembly.build`` with the layout part and the gear as targets,
    to ``extension`` (the configured one; :func:`check_extension`)."""
    check_extension(extension)
    if not isinstance(plan, PlacePlan) or plan.job != ENTRY_BUILD:
        raise AssemblyServiceError("assembly.build sends the first gear's placement, which makes the assembly; this "
                                   "plan is not that.")
    _plan_problems(plan)
    try:
        fields = plan.job_fields()
    except PlanRefused as exc:
        raise _refused(exc) from None
    job = assemble_job(fields, request_key, {})
    inserted = _inserted(job)
    route = build_route([p for _, p in inserted], extension=extension, purpose=purpose,
                        timeout_minutes=timeout_minutes, summary=["Make a new gear assembly: " + plan.summary])
    gear_of = _gear_of(plan)
    names = _and([h for h, _ in inserted])
    notes = (BUILD_PUBLISHES_NO_IDENTITY.format(names=names, verb="is" if len(inserted) == 1 else "are",
                                                pronoun="it" if len(inserted) == 1 else "them"),)
    request = AssemblyRequest(ENTRY_BUILD, request_key, job, route, None, inserted, gear_of, {}, None, False,
                              notes + tuple(plan.unproven))
    request.input()                       # checked now, as SW-Agent will check it
    return request


def _unresolved_sentence(row: ComponentRow, act: str) -> str:
    return (f"{row.handle} ({row.name}) is not proven to be the box's component: SW-Agent's receipt for change "
            f"{row.unresolved} did not list the identity the box holds for it, so the name {row.name} may be another "
            f"component's now, and no edit may {act}. Nothing was sent. "
            "If it was renamed, give it its name back and make any edit that does not use it (its next receipt "
            "clears this), or take it out of the box and place it again.")


def check_record(record: AssemblyRecord) -> None:
    """The box's record of its assembly, held to what makes each row one component: distinct handles, Name2s and
    identities; each identity a component of this assembly with the receipt that gave it (``source``,
    ``evidence``); a row without one claiming no source and no mark. Raises :class:`AssemblyServiceError`: a binding
    the record cannot tie to one component is never sent."""
    if not isinstance(record, AssemblyRecord) or not isinstance(record.document, AssemblyDocument):
        raise AssemblyServiceError("The box has no record of an assembly.")
    doc_ref = record.document.document_ref
    try:
        lc.check_document_ref(doc_ref)
    except LocatorError as exc:
        raise AssemblyServiceError(str(exc)) from None
    seen: Dict[str, Dict[str, str]] = {"handle": {}, "name": {}, "identity": {}}
    for row in record.components:
        if not isinstance(row, ComponentRow) or not row.handle or not isinstance(row.name, str) or not row.name:
            raise AssemblyServiceError("A component of the box's record has no handle or no name.")
        for kind, value in (("handle", row.handle), ("name", row.name), ("identity", row.identity)):
            if value is None:
                continue
            if value in seen[kind]:
                raise AssemblyServiceError(f"{seen[kind][value]} and {row.handle} share one {kind} in the box's "
                                           "record, so neither can be told for the other; read the assembly again "
                                           "and place the gear again. Nothing was sent.")
            seen[kind][value] = row.handle
        if row.identity is None:
            if row.source or row.unresolved:
                raise AssemblyServiceError(f"{row.handle} has no identity, yet its record names where one came from; "
                                           "the record is not this module's. Nothing was sent.")
            continue
        try:
            lc.parse_identity(row.identity, doc_ref, lc.COMPONENT)
        except LocatorError as exc:
            raise AssemblyServiceError(f"{row.handle}'s identity: {exc} Nothing was sent.") from None
        if row.source not in (IDENTITY_CREATED, IDENTITY_CORROBORATED) or not row.evidence:
            raise AssemblyServiceError(f"{row.handle}'s identity names no receipt that gave it, so the box cannot say "
                                       "it is SW-Agent's. Nothing was sent.")


def _observed_occurrences(observed: Any, record: AssemblyRecord) -> Tuple[Mapping[str, Any], ...]:
    """The components a clean ``assembly.read`` of this same assembly saw (``AssemblyLanding.occurrences``)."""
    if not isinstance(observed, AssemblyLanding) or observed.kind != ENTRY_READ or not observed.ok \
            or observed.record is None:
        raise AssemblyServiceError("The observation an edit is checked against is an assembly.read that ran clean.")
    if observed.record.document.document_ref != record.document.document_ref:
        raise AssemblyServiceError(f"The read is of {observed.record.document.document_ref}, not the box's assembly "
                                   f"{record.document.document_ref}. Nothing was sent.")
    return observed.occurrences


def check_ownership(record: AssemblyRecord, bound: Sequence[str], may_move: Sequence[str],
                    observed: Optional["AssemblyLanding"] = None) -> Tuple[str, ...]:
    """Before any write: can each component the job binds (``bound``, handles; the C# finds them by Name2 and file)
    or lets move be told to be the box's? Refused (:class:`AssemblyServiceError`) when the record cannot say
    (:func:`check_record`); when a row an earlier receipt did not resolve is bound or let move; and, given
    ``observed`` (a clean ``assembly.read`` just before), when a bound component is not there under its Name2 and
    file, or one with no identity shares its file with more components than the box placed from that file (the
    user's copy, or a namesake: never told apart by name). Returns notes: what only the receipt can prove."""
    check_record(record)
    rows = {c.handle: c for c in record.components}
    notes: List[str] = []
    for handle in list(bound) + [h for h in may_move if h not in bound]:
        row = rows.get(handle)
        if row is not None and row.unresolved:
            raise AssemblyServiceError(_unresolved_sentence(row, "bind it by that name" if handle in bound else
                                                            "let it move"))
    if observed is None:
        return ()
    seen = _observed_occurrences(observed, record)
    present = [rows[h] for h in bound if h in rows]
    for row in present:
        named = [o for o in seen if o.get("name") == row.name]
        if len(named) != 1 or not same_path(str(named[0].get("path", "")), row.path):
            raise AssemblyServiceError(f"The read just before shows no component {row.name} from "
                                       f"{ntpath.basename(row.path)}, which the job would find {row.handle} by; read "
                                       "the assembly again. Nothing was sent.")
    for row in present:
        handle = row.handle
        of_file = [o for o in seen if same_path(str(o.get("path", "")), row.path)]
        placed = [c for c in record.components if same_path(c.path, row.path)]
        if len(of_file) > len(placed):
            if not row.identity:
                raise AssemblyServiceError(
                    f"{handle} has no SW-Agent identity, and the assembly holds {len(of_file)} components of "
                    f"{ntpath.basename(row.path)} where the box placed {len(placed)}: the one named {row.name} cannot "
                    "be shown to be the box's (a copy, or another component given its name), so nothing is bound "
                    "by that name. Nothing was sent. The box cannot tell its gear among copies of one file until "
                    "the copies are gone, or the gear is taken out of the box and placed again.")
            notes.append(f"The assembly holds {len(of_file)} components of {ntpath.basename(row.path)} where the box "
                         f"placed {len(placed)}; {handle} is found by its name {row.name}, and only the edit's "
                         "receipt, listing the identity the box holds under that name, proves it is the box's.")
    return tuple(notes)


def edit_params(record: AssemblyRecord, may_move: Sequence[str]) -> Tuple[Dict[str, Any], Tuple[str, ...]]:
    """``params`` for an edit of ``record``'s assembly letting the components ``may_move`` (handles) move: their
    identities in ``mayChange``, every other component protected. Returns the params and a note naming those of
    ``may_move`` with no identity yet, which stay protected (stricter, never looser)."""
    allowed, blind = [], []
    for handle in may_move:
        row = record.component(handle)
        if row is None:
            raise AssemblyServiceError(f"{handle} is not a component of the box's assembly.")
        if row.unresolved:
            raise AssemblyServiceError(_unresolved_sentence(row, "let it move"))
        (allowed if row.identity else blind).append(row.identity or handle)
    try:
        params = lc.live_edit_params(record.document.document_ref, allowed, record.identities())
    except LocatorError as exc:
        raise _refused(exc) from None
    notes = ()
    if blind:
        notes = (PROTECTED_WITHOUT_IDENTITY.format(names=_and(blind), verb="has" if len(blind) == 1 else "have",
                                                   pronoun="it" if len(blind) == 1 else "they",
                                                   move="moves" if len(blind) == 1 else "move"),)
    return params, notes


def edit_request(plan: Union[PlacePlan, MeshPlan], record: AssemblyRecord, described: Any, request_key: str, *,
                 extension: str, observed: Optional["AssemblyLanding"] = None, purpose: Optional[str] = None,
                 timeout_minutes: Optional[int] = None, test_hooks: Optional[Sequence[str]] = None
                 ) -> AssemblyRequest:
    """A later ``gear_place`` or a ``gear_mesh``: ``assembly.edit`` of the box's assembly, by its documentRef,
    described again just before (``described``: ``sw_describe_document``'s document state), to ``extension`` (the
    configured one; :func:`check_extension`). The components the job uses are bound by the Name2 and file the last
    change left them with (exactly the reader's :func:`needed_bindings`), once :func:`check_ownership` finds each can be
    told to be the box's: ``observed``, the clean ``assembly.read`` made just before (a mesh's), lets it refuse more
    before the write. A placement lets nothing move; a mesh lets its turn test's train (or, without one, its two gears)
    move, by identity, as far as identities are known. ``test_hooks`` (gear mate names for ``testHooks.wrongFlip``)
    only to the development bundle (:func:`check_test_hook_extension`): production entries refuse them."""
    check_extension(extension)
    if test_hooks is not None:
        check_test_hook_extension(extension)
    if not isinstance(record, AssemblyRecord):
        raise AssemblyServiceError("An edit goes to the box's assembly; it has none yet (the first placement makes "
                                   "it with assembly.build).")
    check_record(record)
    if isinstance(plan, MeshPlan) and not plan.sends:
        raise AssemblyServiceError(NOTHING_TO_SEND)
    if not isinstance(plan, (PlacePlan, MeshPlan)) or plan.job != ENTRY_EDIT:
        raise AssemblyServiceError("assembly.edit sends a later placement or a mesh; this plan is not one.")
    document = described_document(described, record.document.document_ref)
    _plan_problems(plan)
    try:
        fields = plan.job_fields()
    except PlanRefused as exc:
        raise _refused(exc) from None
    held = {p.handle for p in plan.box.placements} | {layout.LAYOUT_HANDLE}
    inserted_handles = {op["id"] for op in fields["plan"]["ops"] if op.get("op") == "AddComponent"}
    rows = {c.handle: c for c in record.components}
    for handle in sorted(held - inserted_handles):
        if handle not in rows:
            raise AssemblyServiceError(f"The box holds {handle}, and its assembly record has no component for it, so "
                                       "the job could not bind it; read the assembly again.")
    components = {c.handle: (c.name, c.path) for c in record.components}
    job = assemble_job(fields, request_key, components, test_hooks=test_hooks)
    inserted = _inserted(job)
    if isinstance(plan, MeshPlan):
        test = plan.turn_test
        may_move = list(test.handles) if test is not None else [plan.box.placement(g).handle
                                                                for g in (plan.mesh.a, plan.mesh.b)]
    else:
        may_move = []
    owned = check_ownership(record, list(job["components"]), may_move, observed)
    params, notes = edit_params(record, may_move)
    notes = notes + owned
    route = edit_route(record.document.document_ref, [p for _, p in inserted], params, extension=extension,
                       purpose=purpose, timeout_minutes=timeout_minutes, summary=[plan.summary])
    if test_hooks is not None:
        notes = notes + (f"TEST HOOK: {', '.join(test_hooks)} {'is' if len(test_hooks) == 1 else 'are'} left with "
                         "the wrong Flip on purpose; the turn test must fail this change.",)
    request = AssemblyRequest(ENTRY_EDIT, request_key, job, route, document, inserted, _gear_of(plan), params,
                              replace(record, document=replace(record.document, title=document.title,
                                                               path=document.path)),
                              "turnTest" in job, notes + tuple(plan.unproven))
    request.input()
    return request


def read_request(record: AssemblyRecord, described: Any, request_key: str, *, extension: str,
                 gear_of: Mapping[str, str] = (), purpose: Optional[str] = None,
                 timeout_minutes: Optional[int] = None, interference: bool = False,
                 bind_handles: Optional[Sequence[str]] = None,
                 exact_handles: Sequence[str] = ()) -> AssemblyRequest:
    """Read the assembly inventory and bind the requested handles by Name2 and file. By default bind every
    recorded component. An empty handle list requests the inventory alone.
    Targeted by the path or untitled title a fresh description of its documentRef gives.
    ``interference`` is refused (M4). A read changes nothing, so a row an earlier receipt did not resolve is read
    too, by its name, and said to be unproven (its frame is not the box's gear's until a receipt resolves it)."""
    check_extension(extension)
    if interference:
        raise AssemblyServiceError(UNSUPPORTED["interference"])
    if not isinstance(record, AssemblyRecord):
        raise AssemblyServiceError("There is no assembly to read yet.")
    check_record(record)
    document = described_document(described, record.document.document_ref)
    wanted = set(bind_handles) if bind_handles is not None else {c.handle for c in record.components}
    missing = wanted - {c.handle for c in record.components}
    if missing:
        raise AssemblyServiceError(f"The read cannot bind unrecorded components: {_and(sorted(missing))}.")
    fields = {"schema": SCHEMA, "job": ENTRY_READ, "plan": {"kind": PLAN_KIND, "recipe": "", "ops": []},
              "senses": {}, "frames": {}}
    job = assemble_job(fields, request_key, {c.handle: (c.name, c.path) for c in record.components
                                             if c.handle in wanted})
    for handle in exact_handles:
        row = record.component(handle)
        if handle not in wanted or row is None or not row.identity or row.unresolved:
            raise AssemblyServiceError(f"{handle} has no current exact identity available for this assembly read.")
        job["components"][handle]["identity"] = row.identity
    route = read_route(document.read_target, extension=extension, purpose=purpose, timeout_minutes=timeout_minutes)
    gears = dict(gear_of) or {c.handle: c.gear for c in record.components}
    notes: Tuple[str, ...] = (UNSUPPORTED["read-document-ref"],)
    unresolved = [handle for handle in record.unresolved() if handle in wanted]
    if unresolved:
        notes += (f"{_and(list(unresolved))} {'is' if len(unresolved) == 1 else 'are'} read by name only and not "
                  "proven to be the box's: an earlier receipt did not list the identity the box holds, so no frame "
                  "read for it is taken as the box's gear's.",)
    request = AssemblyRequest(ENTRY_READ, request_key, job, route, document, (), gears, {},
                              replace(record, document=replace(record.document, title=document.title,
                                                               path=document.path)),
                              False, notes)
    request.input()
    return request


# -- the readings, judged (mirrors of swbuild's mate check, which this module may not import) ------------------------


def _body_name(name: str) -> str:
    """``swbuild._body_name``."""
    return f"{name[:-len(CARRIER_ID_SUFFIX)]} (the carrier)" if name.endswith(CARRIER_ID_SUFFIX) else name


def _status_sentence(name: str, status: Optional[int]) -> Optional[str]:
    """``swbuild._status_sentence``."""
    if status == findings.ADD_MATE_NO_ERROR:
        return None
    if status == findings.ADD_MATE_OVER_DEFINED:
        return f"The mate {name} over-defines the assembly."
    if status is None:
        return f"SolidWorks gave no answer when making the mate {name}."
    return f"SolidWorks answered {status} when making the mate {name}."


def mate_problems(statuses: Mapping[str, Optional[int]], states: Sequence[MateReading]) -> List[str]:
    """``swbuild._mate_problems(sw, names, statuses=True)`` over the job's readings: ``statuses`` the C#'s
    ``read.mateStatuses`` (each mate the change made, in order, its AddMate5 status), ``states`` its ``mates``."""
    problems: List[str] = []
    told = set()
    names = list(statuses)
    for name in names:
        sentence = _status_sentence(name, statuses[name])
        if sentence is None:
            continue
        told.add(name)
        problems.append(sentence)
    by_name = {state.name: state for state in states}
    for name in names:
        state = by_name.get(name)
        if state is None:
            problems.append(f"The mate {name} is missing from the assembly.")
            told.add(name)
        elif state.suppressed:
            problems.append(f"The mate {name} is suppressed in SolidWorks.")
            told.add(name)
    flagged = [state for state in states if state.code]
    for state in [s for s in flagged if not s.warning] or flagged:
        if state.name in told:
            continue
        problems.append(f"The mate {state.name} is in error in SolidWorks.")
    return problems


def free_to_turn(constrained: Mapping[str, Optional[int]], gear_of: Callable[[str], str]) -> List[str]:
    """``swbuild._free_to_turn`` over the job's ``read.constrained`` (handle -> GetConstrainedStatus, for the
    components the C# reads as meant to turn), each named by ``gear_of``."""
    problems: List[str] = []
    for handle, status in constrained.items():
        if status == findings.COMPONENT_UNDER_DEFINED:
            continue
        gear = _body_name(gear_of(handle))
        if status == findings.COMPONENT_OVER_DEFINED:
            problems.append(f"{gear} is over-defined in SolidWorks.")
        elif status == findings.COMPONENT_FULLY_DEFINED:
            problems.append(f"{gear} cannot turn: SolidWorks reads it fully defined.")
        else:
            problems.append(f"{gear} reads {status} in SolidWorks, not free to turn.")
    return problems


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise AssemblyServiceError(f"{what} is {value!r}, not a finite number.")
    return float(value)


def frame_from_data(data: Any, what: str) -> Frame:
    """A frame as the C# writes it (``AssemblyResult.FrameJson``: ``rotation`` nine numbers by rows, ``at`` mm), a
    proper rotation to :data:`ROTATION_TOLERANCE`."""
    if not isinstance(data, Mapping) or set(data) != {"rotation", "at"}:
        raise AssemblyServiceError(f"{what} is not a frame ({{rotation, at}}).")
    rotation, at = data["rotation"], data["at"]
    if not isinstance(rotation, list) or len(rotation) != 9 or not isinstance(at, list) or len(at) != 3:
        raise AssemblyServiceError(f"{what} is not nine rotation numbers and a point.")
    r = tuple(_number(v, what) + 0.0 for v in rotation)
    rows = (r[0:3], r[3:6], r[6:9])
    for i in range(3):
        for j in range(3):
            dot = sum(rows[i][k] * rows[j][k] for k in range(3))
            if abs(dot - (1.0 if i == j else 0.0)) > ROTATION_TOLERANCE:
                raise AssemblyServiceError(f"{what} is not a rotation.")
    cross = (rows[1][1] * rows[2][2] - rows[1][2] * rows[2][1], rows[1][2] * rows[2][0] - rows[1][0] * rows[2][2],
             rows[1][0] * rows[2][1] - rows[1][1] * rows[2][0])
    if sum(rows[0][k] * cross[k] for k in range(3)) < 0:
        raise AssemblyServiceError(f"{what} is mirrored.")
    return Frame(r, tuple(_number(v, what) + 0.0 for v in at))


def _status_map(value: Any, what: str) -> Dict[str, Optional[int]]:
    if not isinstance(value, Mapping):
        raise AssemblyServiceError(f"The job's {what} is not a map.")
    out: Dict[str, Optional[int]] = {}
    for k, v in value.items():
        if v is not None and (isinstance(v, bool) or not isinstance(v, int)):
            raise AssemblyServiceError(f"The job's {what} for {k} is {v!r}, not a whole number.")
        out[k] = v
    return out


@dataclass(frozen=True)
class TurnGear:
    gear: str
    handle: str
    measured_deg: float
    expected_deg: float
    ok: bool


@dataclass(frozen=True)
class TurnTestReport:
    """The turn test as the job ran it (``TurnTestRun``): judged inside the change (§2.8); passed on as read."""

    drive: str
    planned_start_deg: float
    step_deg: float
    drive_sense_measured: bool
    ok: bool
    failures: Tuple[str, ...]
    left: Tuple[str, ...]
    trouble: Tuple[str, ...]
    start_deg: Optional[float] = None
    back: Mapping[str, bool] = field(default_factory=dict)
    gears: Tuple[TurnGear, ...] = ()
    put_back: Tuple[Mapping[str, Any], ...] = ()
    interrupted: Optional[Mapping[str, str]] = None
    put_back_carried: bool = True

    @property
    def put_back_failed(self) -> Tuple[str, ...]:
        """Each put-back step that failed, as ``step: error``."""
        return tuple(f"{s['step']}: {s['error']}" for s in self.put_back if not s["ok"])


def _texts(value: Any, what: str) -> Tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise AssemblyServiceError(f"{what} is not a list of sentences.")
    return tuple(value)


def turn_report(data: Any) -> TurnTestReport:
    """The C#'s ``turnTest`` report, strictly."""
    if not isinstance(data, Mapping):
        raise AssemblyServiceError("The turn test's report is not an object.")
    missing = [k for k in TURN_REPORT_KEYS if k not in data]
    unknown = sorted(set(data) - set(TURN_REPORT_KEYS) - set(TURN_REPORT_OPTIONAL))
    if missing or unknown:
        raise AssemblyServiceError("The turn test's report " + "; ".join(
            (["lacks " + ", ".join(missing)] if missing else []) + (["names " + ", ".join(unknown)] if unknown else [])))
    for k in ("ok", "driveSenseMeasured"):
        if not isinstance(data[k], bool):
            raise AssemblyServiceError(f"The turn test's {k} is not true or false.")
    put_back = data.get("putBack", [])
    if not isinstance(put_back, list) or not all(
            isinstance(step, Mapping) and isinstance(step.get("ok"), bool) and isinstance(step.get("step"), str)
            and set(step) == set(PUT_BACK_KEYS if step["ok"] else PUT_BACK_FAILED_KEYS) for step in put_back):
        raise AssemblyServiceError("The turn test's putBack is not a list of {step, ok} (and type, error when it "
                                   "failed).")
    interrupted = data.get("interrupted")
    if interrupted is not None and (not isinstance(interrupted, Mapping) or set(interrupted) != {"type", "message"}):
        raise AssemblyServiceError("The turn test's interrupted is not {type, message}.")
    back = data.get("back", {})
    if not isinstance(back, Mapping) or not all(isinstance(v, bool) for v in back.values()):
        raise AssemblyServiceError("The turn test's back is not gear -> true or false.")
    gears = []
    for item in data.get("gears", []) or []:
        if not isinstance(item, Mapping) or set(item) != set(TURN_GEAR_KEYS) or not isinstance(item["ok"], bool):
            raise AssemblyServiceError(f"A gear in the turn test's report is {item!r}.")
        gears.append(TurnGear(str(item["gear"]), str(item["handle"]), _number(item["measuredDeg"], "measuredDeg"),
                              _number(item["expectedDeg"], "expectedDeg"), item["ok"]))
    report = TurnTestReport(str(data["drive"]), _number(data["plannedStartDeg"], "plannedStartDeg"),
                            _number(data["stepDeg"], "stepDeg"), data["driveSenseMeasured"], data["ok"],
                            _texts(data["failures"], "The turn test's failures"), _texts(data["left"], "left"),
                            _texts(data["trouble"], "trouble"),
                            None if data.get("startDeg") is None else _number(data["startDeg"], "startDeg"),
                            dict(back), tuple(gears), tuple(dict(step) for step in put_back),
                            dict(interrupted) if interrupted else None, "putBack" in data)
    if report.ok == bool(report.failures):
        raise AssemblyServiceError("The turn test's report says ok is "
                                   f"{str(report.ok).lower()} with {len(report.failures)} failure(s).")
    return report


# -- landing ----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PartialChange:
    """What a failed change says it left, from both sides, nothing dropped: the job's own record (``stopped_at``,
    ``failures``, the Name2s it created, the turn test's report when it ran), SW-Agent's (``retained_artifacts`` for
    cleanup, ``act_dispatched``, its ``difference`` from the change's ``assemblyDifference`` finding: what it created
    by identity, what it removed, changed or moved), and whether the job's own result was cut away (``raw``: the
    job's result as SW-Agent carried it, when ``jobs.result`` could not read it whole). ``created_counts``: how many
    documents, components and mates the job says it created when it cut its lists to fit (the C#'s last-resort
    receipt's ``createdCounts``); empty when the lists are whole. ``created_documents`` the documents it names."""

    change_id: Optional[str]
    act_dispatched: Optional[bool]
    stopped_at: str = ""
    failures: Tuple[Tuple[str, str], ...] = ()
    created_components: Tuple[str, ...] = ()
    created_mates: Tuple[str, ...] = ()
    retained_artifacts: Tuple[Mapping[str, str], ...] = ()
    difference: Optional[lc.EditOutcome] = None
    turn_test: Optional[TurnTestReport] = None
    result_cut: bool = False
    left: str = ""
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False)
    created_documents: Tuple[str, ...] = ()
    created_counts: Mapping[str, int] = field(default_factory=dict)

    @property
    def created_complete(self) -> bool:
        """Whether the names listed are everything the job says it created (no count above its list)."""
        listed = {"documents": len(self.created_documents), "components": len(self.created_components),
                  "mates": len(self.created_mates)}
        return all(count <= listed[key] for key, count in self.created_counts.items())

    @property
    def needs_cleanup(self) -> bool:
        """Whether SW-Agent kept something to remove (PLAN-MCP §2.5: the server asks at once, by ``change_id``), or the
        job says it created something."""
        return bool(self.retained_artifacts) or bool(self.difference and (self.difference.created_components or
                                                                            self.difference.created_mates)) \
            or any(self.created_counts.get(k, 0) for k in ("components", "mates")) \
            or bool(self.created_components or self.created_mates)


@dataclass(frozen=True)
class AssemblyLanding:
    """One assembly job landed. ``ok``: it ran clean and Python's judgement found nothing (§2.4 layer 3).
    ``record``: the box's assembly as the change left it (clean), or as it was before (anything else: the change is to
    be cleaned up, not kept), with what a clean receipt proved of the components the box already held (renames
    followed by identity; identities it did not list marked :attr:`ComponentRow.unresolved`), which the caller keeps
    even when the change is not, so the next edit is refused before it writes; ``made`` the assembly as a write left
    it, kept or not. ``frames`` what the job read back, by handle (``mesh_plan(read_frames=…)`` takes those of
    the box's gears); ``problems`` the judgement's sentences; ``notes`` sentences the result carries; ``partial`` what
    a failed change left."""

    kind: str
    layer: str
    ok: bool
    request_key: str
    change_id: Optional[str]
    result: Optional[JobResult]
    record: Optional[AssemblyRecord]
    frames: Mapping[str, Frame] = field(default_factory=dict)
    constrained: Mapping[str, Optional[int]] = field(default_factory=dict)
    occurrences: Tuple[Mapping[str, Any], ...] = ()
    problems: Tuple[str, ...] = ()
    notes: Tuple[str, ...] = ()
    turn_test: Optional[TurnTestReport] = None
    receipt: Optional[lc.EditOutcome] = None
    partial: Optional[PartialChange] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    outcome: Optional[JobOutcome] = field(default=None, repr=False)
    made: Optional[AssemblyRecord] = None

    def read_frames(self, box: Any) -> Dict[str, Frame]:
        """The frames ``assembly_plan.mesh_plan`` checks a mesh on: every gear the box placed, by its handle, as this
        read gave them. Refused unless the read ran clean."""
        if not self.ok or self.kind not in (ENTRY_READ,):
            raise AssemblyServiceError("Frames for a mesh's checks come from an assembly.read that ran clean.")
        handles = [p.handle for p in box.placements]
        missing = [h for h in handles if h not in self.frames]
        if missing:
            raise AssemblyServiceError(f"The read has no frame for {_and(missing)}; read the assembly again.")
        return {h: self.frames[h] for h in handles}

    def sentence(self) -> str:
        if self.ok:
            return (self.result.done[-1] if self.result and self.result.done else "The job ran clean.")
        if self.layer == LAYER_CLEAN:
            return "The job ran, and the checks of what it read found: " + " ".join(self.problems)
        if self.outcome is not None:
            return self.outcome.sentence()
        if self.partial is not None and self.partial.failures:
            why = "; ".join(f"{what}: {reason}" for what, reason in self.partial.failures)
            return f"The job stopped at {self.partial.stopped_at or 'a step'}. {why}"
        return f"SW-Agent did not run the job ({self.error_code}): {self.error_message or 'no reason given'}"


def _job_document(outcome: Mapping[str, Any]) -> Dict[str, Any]:
    document = outcome.get("document")
    return dict(document) if isinstance(document, Mapping) else {}


def _bind_created(request: AssemblyRequest, result: JobResult, receipt: lc.EditOutcome, change_id: str
                  ) -> Tuple[List[ComponentRow], List[str]]:
    """Each component this edit inserted, with the identity SW-Agent's receipt gives the one component it says the
    change created from that file; the Name2 the C# kept must agree."""
    rows, problems = [], []
    created = list(receipt.created_components)
    if len(created) != len(request.inserted):
        problems.append(f"SW-Agent's receipt says the change created {len(created)} component(s) and the job "
                        f"inserted {len(request.inserted)}; the two records of one change disagree, so no component "
                        "is tied to an identity.")
        created = []
    for handle, path in request.inserted:
        name = result.components.get(handle, "")
        if not name:
            problems.append(f"The job's result does not say what {handle} was kept as.")
            continue
        identity, source = None, ""
        if created:
            same = [o for o in created if same_path(o.path, path)]
            if len(same) != 1:
                problems.append(f"SW-Agent's receipt lists {len(same)} created component(s) from "
                                f"{ntpath.basename(path)}, where the job inserted one; {handle} is not tied to an "
                                "identity.")
            elif same[0].name != name:
                problems.append(f"SW-Agent's receipt names the component created from {ntpath.basename(path)} "
                                f"{same[0].name}, and the job kept {name}; the two records of one change disagree.")
            else:
                identity, source = same[0].identity.text, IDENTITY_CREATED
        rows.append(ComponentRow(handle, name, path, request.gear_of.get(handle, ""), identity, source,
                                 change_id if identity else ""))
    return rows, problems


def _check_bound(request: AssemblyRequest, result: JobResult, occurrences: Sequence[lc.Occurrence],
                 created: Sequence[lc.Occurrence], change_id: str) -> Tuple[List[ComponentRow], List[str], List[str]]:
    """Each component the box held, against SW-Agent's receipt for this change, led by identity (positively resolved:
    the receipt lists the identity text the box holds, exactly):

    * one with an identity the receipt lists: when the job bound it (found it by Name2 and file in this change), it
      must be there from its file and under that name, else the change acted on another component than the box's (a
      problem); either way a new Name2 under the same identity is SW-Agent's word for a rename, and the row follows it
      (a row marked :attr:`ComponentRow.unresolved` is cleared);
    * one with an identity the receipt does not list is marked unresolved by this change; when the job bound it, the
      change acted on whatever bears its name now, and nothing proves that is the box's: a problem;
    * one without an identity that the job bound must be the only component of its file beside those the box placed
      from it, or nothing proves the one bearing its name is the box's (a problem); it is given an identity only when
      the receipt shows exactly one occurrence from its file, under the name it was bound by
      (:data:`IDENTITY_CORROBORATED`).

    ``created``: the receipt's components this change created, which are no one's namesakes."""
    rows, problems, notes = [], [], []
    by_identity = {o.identity.text: o for o in occurrences}
    new = {o.identity.text for o in created}
    blind = []
    for row in request.record.components:
        bound = result.components.get(row.handle)
        if bound is not None and bound != row.name:
            problems.append(f"The job found {row.handle} as {bound}, and the box sent {row.name}; the result does not "
                            "answer the job.")
        if row.identity:
            o = by_identity.get(row.identity)
            if o is None:
                row = replace(row, unresolved=change_id or "?")
                if bound is not None:
                    problems.append(f"The job found {row.handle} by the name {row.name}, and SW-Agent's receipt does "
                                    "not list the identity the box holds for it, so nothing proves the change acted "
                                    f"on the box's {row.handle} and not on another component now named {row.name}; "
                                    "what it made is left for cleanup by its change id, and no later edit binds "
                                    f"{row.handle} until a receipt lists its identity again.")
                else:
                    notes.append(f"{row.handle} ({row.name}) is not among SW-Agent's occurrences under the identity "
                                 "the box holds; no later edit binds it or lets it move until a receipt lists that "
                                 "identity again.")
                rows.append(row)
                continue
            row = replace(row, unresolved="")
            if bound is not None and (o.name != row.name or not same_path(o.path, row.path)):
                problems.append(f"The job found {row.handle} by the name {row.name}, but the box's component "
                                f"({row.handle}) is now {o.name} from {ntpath.basename(o.path)}: it was renamed or "
                                "replaced, so the change acted on another component than the box's.")
            if not same_path(o.path, row.path):
                notes.append(f"{row.handle} ({row.name}) now shows {ntpath.basename(o.path)} under the identity the "
                             "box holds; the box keeps the file it placed, and a later edit that uses it is refused "
                             "by the C# until it is placed again.")
            elif o.name != row.name:
                notes.append(f"{row.handle} was renamed {row.name} to {o.name} (SW-Agent's receipt, same identity); "
                             "the box follows the identity.")
                row = replace(row, name=o.name, evidence=change_id)
            rows.append(row)
            continue
        same = [o for o in occurrences if same_path(o.path, row.path) and o.identity.text not in new]
        placed = [c for c in request.record.components if same_path(c.path, row.path)]
        if bound is not None and len(same) > len(placed):
            problems.append(f"The job found {row.handle}, which has no SW-Agent identity, by the name {row.name}, and "
                            f"the assembly holds {len(same)} components of {ntpath.basename(row.path)} where the box "
                            f"placed {len(placed)}: nothing proves the change acted on the box's {row.handle} and not "
                            "on a copy given its name; what it made is left for cleanup by its change id.")
            blind.append(row.handle)
            rows.append(row)
        elif bound is not None and not any(o.name == row.name for o in same):
            problems.append(f"The job found {row.handle} by the name {row.name}, and SW-Agent's receipt lists no "
                            f"component of that name from {ntpath.basename(row.path)}; the two records of one change "
                            "disagree.")
            blind.append(row.handle)
            rows.append(row)
        elif bound is not None and len(same) == 1 and same[0].identity.text not in request.record.identities():
            rows.append(replace(row, identity=same[0].identity.text, source=IDENTITY_CORROBORATED,
                                evidence=change_id))
        else:
            blind.append(row.handle)
            rows.append(row)
    if blind:
        notes.append(f"{_and(blind)} {'is' if len(blind) == 1 else 'are'} still known by Name2 and file only: an "
                     "identity is taken only for a component this edit bound, from the one occurrence of its file "
                     "under the bound name, and two occurrences of one file are never told apart by name.")
    return rows, problems, notes


def _bind_mates(result: JobResult, receipt: lc.EditOutcome, change_id: str) -> Tuple[List[MateRow], List[str]]:
    names = list(result.created.mates)
    created = list(receipt.created_mates)
    if sorted(n for _, n in created) != sorted(names) or len(set(names)) != len(names):
        return [MateRow(n, None, change_id) for n in names], [
            "SW-Agent's receipt and the job do not name the same mates as created, so no mate is tied to an identity."]
    return [MateRow(n, next(i for i, m in created if m == n), change_id) for n in names], []


def _readings(request: AssemblyRequest, result: JobResult) -> Tuple[Dict[str, Frame], Dict[str, Optional[int]],
                                                                     List[str]]:
    """The C#'s readings: frames by handle, constrained by handle, and the judgement's sentences."""
    read = result.read
    frames = {h: frame_from_data(f, f"The frame read for {h}") for h, f in (read.get("frames") or {}).items()}
    constrained = _status_map(read.get("constrained") or {}, "constrained readings")
    gear = request.gear_of
    problems: List[str] = []
    if request.kind != ENTRY_READ:
        for key in ("mateStatuses", "constrained", "frames"):
            if key not in read:
                problems.append(f"The job ran clean and its result holds no {key} reading, so the mate check cannot "
                                "be made.")
        statuses = _status_map(read.get("mateStatuses") or {}, "mate statuses")
        states = result.mates
        if request.job.get("locators"):
            # The edit receipt checks that existing mates are preserved. Judge only the two mates made here.
            created = set(result.created.mates)
            states = tuple(mate for mate in states if mate.name in created)
            if set(statuses) != created or len(states) != len(created):
                problems.append("The worker did not read each new attachment mate exactly once.")
            warnings = [mate for mate in states if mate.code and mate.warning]
            for mate in warnings:
                problems.append(f"The new mate {mate.name} has a SolidWorks warning (code {mate.code}).")
            states = tuple(replace(mate, code=0) if mate in warnings else mate for mate in states)
        problems += mate_problems(statuses, states)
        problems += free_to_turn(constrained, lambda h: gear.get(h) or result.components.get(h) or h)
    return frames, constrained, problems


def _turn(request: AssemblyRequest, result: Optional[JobResult]) -> Tuple[Optional[TurnTestReport], List[str]]:
    data = result.extra.get("turnTest") if result is not None else None
    if data is None:
        if request.turn_test and result is not None and result.ok:
            return None, ["The job carried a turn test and its result has no report of it."]
        return None, []
    report = turn_report(data)
    if not request.turn_test:
        return report, ["The job's result reports a turn test the job did not carry."]
    return report, []


def land(request: AssemblyRequest, answer: ServiceResult) -> AssemblyLanding:
    """SW-Agent's answer to ``request`` (``ServiceTransport.run``'s settled result), landed.

    Clean (§2.4 layer 3): the job's result read and held to the request (its kind and key; for a build, SW-Agent's
    new untitled assembly and the title the job made; for an edit, the same documentRef; for a read, the described
    path or untitled title); the box's record as the change left it (identities as the module's docstring says); the
    frames and readings, the mate check and the turn test's report. A clean landing with a problem is ``ok`` False and
    keeps the record before the change, marked with what the receipt proved (:class:`AssemblyLanding`); an edit whose
    receipt does not prove it acted on the box's components is such a landing (module docstring, *Ownership*).

    Failed: SW-Agent's code and sentence, and :class:`PartialChange` with everything either side says the change left
    (``created_counts`` when the job cut its lists to fit).
    Raises :class:`AssemblyServiceError` for an answer that is not done, or one that cannot be read as a whole."""
    if answer.outcome is None:
        if answer.pending:
            raise AssemblyServiceError(f"Job {answer.job_id} has not finished; poll it, never send it again.")
        return AssemblyLanding(request.kind, LAYER_SW_AGENT, False, request.request_key, answer.change_id, None,
                               request.record, error_code=answer.error_code, error_message=answer.error_message,
                               notes=("SW-Agent refused the job before it recorded anything, so nothing ran.",))
    try:
        outcome = answer.landed(request_key=request.request_key, job=request.kind)
    except ResultError as exc:
        return _land_raw_failure(request, answer, str(exc))
    except TransportError as exc:
        raise AssemblyServiceError(f"SW-Agent's answer cannot be taken: {exc}") from None
    whole = dict(outcome.outcome)
    change_id = outcome.change_id or answer.change_id
    notes = list(request.notes)
    if outcome.layer == LAYER_CLEAN:
        return _land_clean(request, outcome, whole, change_id, notes)
    report, _ = _turn(request, outcome.result)
    ran = outcome.ran
    difference = _failed_difference(request, whole, ran, notes)
    result = outcome.result
    problems = list(difference.problems) if difference else []
    counts: Dict[str, int] = {}
    cut = False
    if result is not None:
        counts, count_problems, count_notes = _created_counts(result.extra.get("createdCounts"), result.created)
        problems += count_problems
        cut_notes = _cut_notes(result.extra, request, report)
        notes += count_notes + cut_notes
        cut = bool(cut_notes) or "createdCounts" in result.extra
    partial = PartialChange(
        change_id=change_id,
        act_dispatched=outcome.act_dispatched if outcome.act_dispatched is not None else
        (True if outcome.layer == LAYER_JOB else None),
        stopped_at=result.stopped_at if result else "", failures=tuple(result.failures) if result else (),
        created_components=tuple(result.created.components) if result else (),
        created_mates=tuple(result.created.mates) if result else (),
        retained_artifacts=tuple(outcome.retained_artifacts), difference=difference, turn_test=report,
        result_cut=outcome.result_cut or bool(result and result.cut) or cut, left=result.left if result else "",
        created_documents=tuple(result.created.documents) if result else (), created_counts=counts)
    if request.kind == ENTRY_BUILD and ran:
        notes.append("The assembly the failed creation made is left open and unsaved, and SW-Agent keeps it for "
                     "cleanup by the change's id.")
    return AssemblyLanding(request.kind, outcome.layer, False, request.request_key, change_id, result,
                           request.record, problems=tuple(problems),
                           notes=tuple(dict.fromkeys(notes)), turn_test=report, partial=partial,
                           error_code=outcome.error_code, error_message=outcome.error_message, outcome=outcome)


def _created_counts(value: Any, created: Any) -> Tuple[Dict[str, int], List[str], List[str]]:
    """The C#'s ``createdCounts`` (``ResultFit.Receipt``) beside the names it kept (``created``: a
    :class:`~.result.Created`, or the raw ``created`` object): ``(counts, problems, notes)``. Absent: nothing. A count
    above its list is said (the rest were cut, never read as not made); one below it, or a malformed object, is a
    problem and no count is kept, so nothing is claimed of how much was made but what SW-Agent recorded."""
    if value is None:
        return {}, [], []
    if isinstance(created, Mapping):
        listed = {k: len(_raw_names(created.get(k))) for k in CREATED_COUNT_KEYS}
    else:
        listed = {k: len(getattr(created, k, ()) or ()) for k in CREATED_COUNT_KEYS}
    if not isinstance(value, Mapping) or set(value) != set(CREATED_COUNT_KEYS) or not all(
            isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in value.values()):
        return {}, [f"The job's createdCounts is {value!r}, not {{documents, components, mates}} as whole numbers, so "
                    "how much the change made is known only from SW-Agent's record of it."], []
    counts = {k: value[k] for k in CREATED_COUNT_KEYS}
    short = [k for k in CREATED_COUNT_KEYS if counts[k] < listed[k]]
    if short:
        return {}, [f"The job's createdCounts gives fewer {_and(short)} than its result names; the result contradicts "
                    "itself, so how much the change made is known only from SW-Agent's record of it."], []
    notes = [f"The job created {counts[k]} {k}, of which {listed[k]} {'is' if listed[k] == 1 else 'are'} named in its "
             "result (the rest were cut to fit SW-Agent's limit); cleanup by the change id covers them all."
             for k in CREATED_COUNT_KEYS if counts[k] > listed[k]]
    return counts, [], notes


def _cut_notes(extra: Mapping[str, Any], request: AssemblyRequest, report: Optional[TurnTestReport]) -> List[str]:
    """What a failed result cut to fit (``ResultFit.Failure``) says it left out, as sentences: ``notCarried``,
    clipped texts (``textsCut``; the last-resort receipt clips every name it lists), and the turn test's report when
    the job carried one and its report did not come."""
    notes: List[str] = []
    not_carried = extra.get("notCarried")
    if isinstance(not_carried, Mapping) and not_carried:
        notes.append("The job's result was cut to fit SW-Agent's limit and does not carry: "
                     + ", ".join(sorted(str(k) for k in not_carried)) + ".")
    elif isinstance(not_carried, str) and not_carried:
        notes.append(f"The job's result was cut to fit SW-Agent's limit: {not_carried}")
    clipped = extra.get("textsCut")
    if "createdCounts" in extra or (isinstance(clipped, int) and not isinstance(clipped, bool)):
        notes.append("The texts in the job's result were clipped to fit, so a long name in it may be cut short; "
                     "cleanup goes by the change id, never by those names.")
    if request.turn_test and report is None and notes:
        notes.append("The turn test's report was not carried in the job's result; SW-Agent's record of the change "
                     "says what it left.")
    return notes


def _failed_difference(request: AssemblyRequest, whole: Mapping[str, Any], ran: bool,
                       notes: List[str]) -> Optional[lc.EditOutcome]:
    """What SW-Agent recorded a failed edit changed (its ``assemblyDifference`` finding), said."""
    if request.kind != ENTRY_EDIT or not ran or "findings" not in whole:
        return None
    try:
        diff = lc.difference_from_findings(whole["findings"], request.record.document.document_ref)
    except LocatorError as exc:
        notes.append(f"SW-Agent's record of what the failed edit changed could not be read: {exc}")
        return None
    if diff is None:
        notes.append("SW-Agent could not read the assembly after the failed edit, so what it created is known only "
                     "from the job's result and SW-Agent's retained artifacts.")
        return None
    return lc.describe_failed_edit(diff, request.record.document.document_ref, request.params)


def _raw_names(value: Any) -> Tuple[str, ...]:
    return tuple(v for v in value if isinstance(v, str)) if isinstance(value, list) else ()


def _land_raw_failure(request: AssemblyRequest, answer: ServiceResult, why: str) -> AssemblyLanding:
    """A failed change whose job result ``jobs.result.parse`` refuses (:data:`UNSUPPORTED` ``unreadable-failure``;
    the C#'s last-resort receipt itself parses, see ``last-resort-failure``): SW-Agent's receipt read as ``land``
    reads it, and the job's ``extensionResult`` kept raw (``PartialChange.raw``), its failures, stop, created names and
    ``createdCounts`` read leniently, so nothing it says it left is lost. A clean answer that cannot be read is never
    taken."""
    try:
        whole = dict(answer.whole_outcome())
    except TransportError as exc:
        raise AssemblyServiceError(f"SW-Agent's answer cannot be taken: {exc}") from None
    if whole.get("ok") is not False:
        raise AssemblyServiceError(f"SW-Agent's answer cannot be taken: {why}")
    error = whole.get("error") if isinstance(whole.get("error"), Mapping) else {}
    raw = whole.get("extensionResult") if isinstance(whole.get("extensionResult"), Mapping) else {}
    if raw.get("requestKey") not in (None, "", request.request_key) or raw.get("job") not in (None, "", request.kind):
        raise AssemblyServiceError("The failed job's result names another request or job than the one sent.")
    try:
        retained = tuple({"artifactRef": a["artifactRef"], "detail": a.get("detail") if isinstance(a.get("detail"), str)
                          else ""} for a in whole.get("retainedArtifacts") or ()
                         if isinstance(a, Mapping) and isinstance(a.get("artifactRef"), str))
    except TypeError:
        retained = ()
    dispatched = whole.get("actDispatched") if isinstance(whole.get("actDispatched"), bool) else None
    code = error.get("code") if isinstance(error.get("code"), str) else None
    ran = dispatched is True or whole.get("outcome") == "partial" or code == "extension_failed"
    notes = list(request.notes) + [f"The job's result could not be read whole ({why}); it is kept as SW-Agent carried "
                                   "it, and what it names is reported as it stands."]
    difference = _failed_difference(request, whole, ran, notes)
    created = raw.get("created") if isinstance(raw.get("created"), Mapping) else {}
    failures = tuple((str(f[0]), str(f[1])) for f in raw.get("failures") or ()
                     if isinstance(f, list) and len(f) == 2)
    report = None
    if isinstance(raw.get("turnTest"), Mapping):
        try:
            report = turn_report(raw["turnTest"])
        except AssemblyServiceError as exc:
            notes.append(f"The turn test's report could not be read: {exc}")
    counts, count_problems, count_notes = _created_counts(raw.get("createdCounts"), created)
    notes += count_notes + _cut_notes(raw, request, report)
    partial = PartialChange(change_id=answer.change_id, act_dispatched=dispatched if dispatched is not None else
                            (True if ran else None), stopped_at=str(raw.get("stoppedAt") or ""), failures=failures,
                            created_components=_raw_names(created.get("components")),
                            created_mates=_raw_names(created.get("mates")), retained_artifacts=retained,
                            difference=difference, turn_test=report, result_cut=True,
                            left=str(raw.get("left") or ""), raw=dict(raw),
                            created_documents=_raw_names(created.get("documents")), created_counts=counts)
    return AssemblyLanding(request.kind, LAYER_JOB if code == "extension_failed" else LAYER_SW_AGENT, False,
                           request.request_key, answer.change_id, None, request.record,
                           problems=(tuple(difference.problems) if difference else ()) + tuple(count_problems),
                           notes=tuple(dict.fromkeys(notes)), turn_test=report, partial=partial, error_code=code,
                           error_message=error.get("message") if isinstance(error.get("message"), str) else None)


def _expected_edit_equations(request: AssemblyRequest, result: JobResult) -> Tuple[List[lc.EquationAddition], List[str]]:
    """Join planned links to the actual dimension names of this job's newly made mates."""
    rows: List[lc.EquationAddition] = []
    globals_added = set()
    local_mates = set()
    for op in request.job["plan"]["ops"]:
        if op["op"] == "Mate":
            if op["name"] in result.created.mates and op["kind"] in VALUED_MATES:
                local_mates.add(op["name"])
        elif op["op"] == "AddGlobal":
            globals_added.add(op["name"])
            rows.append((True, op["name"], op["expression"]))
        elif op["op"] == "LinkDimension":
            logical = op["dimension"]
            _, _, mate = logical.partition("@")
            native = result.dimensions.get(logical, "")
            if (logical != f"D1@{mate}" or mate not in local_mates
                    or not re.fullmatch(r"D[1-9][0-9]*@" + re.escape(mate), native)):
                return [], [f"The worker did not identify a local dimension on a newly made mate for {logical!r}."]
            expression = op["expression"]
            if not (expression.startswith('"') and expression.endswith('"') and expression[1:-1] in globals_added):
                return [], [f"The requested mate link {logical!r} does not refer to a global this edit added."]
            rows.append((False, native, expression))
    return rows, []


def _land_clean(request: AssemblyRequest, outcome: JobOutcome, whole: Mapping[str, Any], change_id: Optional[str],
                notes: List[str]) -> AssemblyLanding:
    result = outcome.result
    problems: List[str] = []
    document = _job_document(whole)
    record: Optional[AssemblyRecord] = None
    kept: Optional[AssemblyRecord] = None
    receipt = None
    occurrences: Tuple[Mapping[str, Any], ...] = ()
    if request.kind != ENTRY_EDIT and "addedEquations" in whole:
        problems.append("SW-Agent reported live-edit equation additions for a different route.")
    if request.kind == ENTRY_BUILD:
        ref = document.get("documentRef")
        try:
            lc.check_document_ref(ref)
        except LocatorError:
            raise AssemblyServiceError("SW-Agent's receipt for the new assembly names no documentRef, so the box "
                                       "could not find it again; nothing is kept.") from None
        if document.get("type") not in (None, SW_DOC_ASSEMBLY):
            problems.append(f"SW-Agent made a document of type {document.get('type')!r}, not an assembly.")
        if document.get("path"):
            problems.append("SW-Agent's new assembly has a file already, where creation never saves.")
        if document.get("title") != result.document.title:
            problems.append(f"The job made {result.document.title!r} and SW-Agent's receipt is for "
                            f"{document.get('title')!r}: the job did not run on the document the gate made.")
        rows = []
        for handle, path in request.inserted:
            name = result.components.get(handle, "")
            if not name or name not in result.created.components:
                problems.append(f"The job's result does not say what {handle} was kept as.")
            rows.append(ComponentRow(handle, name, path, request.gear_of.get(handle, "")))
        record = AssemblyRecord(AssemblyDocument(ref, document.get("title") or result.document.title, "",
                                                 change_id or ""), tuple(rows),
                                tuple(MateRow(n, None, change_id or "") for n in result.created.mates))
    elif request.kind == ENTRY_EDIT:
        doc_ref = request.record.document.document_ref
        if document.get("documentRef") != doc_ref:
            raise AssemblyServiceError(f"SW-Agent's receipt is for {document.get('documentRef')!r}, not the box's "
                                       f"assembly {doc_ref}; nothing is kept.")
        wanted_configuration = request.route.active_configuration
        same_configuration = wanted_configuration is None or document.get("configuration") == wanted_configuration
        if not same_configuration:
            problems.append(f"SW-Agent's receipt does not identify the requested assembly configuration "
                            f"{wanted_configuration!r}.")
        if result.document.title and document.get("title") and result.document.title != document.get("title"):
            problems.append(f"The job edited {result.document.title!r} and SW-Agent's receipt is for "
                            f"{document.get('title')!r}.")
        equations, equation_problems = _expected_edit_equations(request, result)
        problems += equation_problems
        try:
            receipt = lc.judge_edit_receipt(whole, doc_ref, request.params, request.record.identities(),
                                            expected_equations=equations,
                                            known_mates=[(mate.identity, mate.name) for mate in request.record.mates])
        except LocatorError as exc:
            raise AssemblyServiceError(f"SW-Agent's receipt for the edit cannot be read: {exc}") from None
        problems += receipt.problems
        notes += receipt.notes
        bound, bound_problems, bound_notes = _check_bound(request, result, receipt.occurrences,
                                                          receipt.created_components, change_id or "")
        created, created_problems = _bind_created(request, result, receipt, change_id or "")
        mates, mate_notes = _bind_mates(result, receipt, change_id or "")
        problems += bound_problems + created_problems
        if request.job.get("locators"):
            if len(mates) != 2 or any(mate.identity is None for mate in mates):
                problems.append("The attach receipt does not identify both new mates.")
            for mate in whole["created"]["mates"]:
                if type(mate["error"]) is not int or mate["error"] != 0 or mate["suppressed"] is not False:
                    problems.append(f"SW-Agent did not confirm that the new mate {mate['name']} is active and clean.")
        notes += bound_notes + mate_notes
        now = replace(request.record.document, title=document.get("title") or request.record.document.title,
                      path=document.get("path") or "")
        record = AssemblyRecord(now, tuple(bound) + tuple(created), request.record.mates + tuple(mates))
        # What the receipt proved of the components the box already held (renames followed by identity, identities
        # it did not list marked), kept even when the change is not, so the next edit is refused before it writes. No
        # identity is newly taken from a change that is not kept: corroboration trusts the change's own binding.
        kept = AssemblyRecord(now, tuple(after if before.identity else before
                                         for before, after in zip(request.record.components, bound)),
                              request.record.mates)
        if not same_configuration:
            kept = request.record
    else:
        described = request.document
        read_doc = result.document
        if described.path:
            if not same_path(described.path, read_doc.path):
                raise AssemblyServiceError(f"The worker read {read_doc.path!r}, but {described.document_ref} is "
                                           f"{described.path!r}; the read is not of the box's assembly.")
        elif read_doc.path or read_doc.title != described.title:
            raise AssemblyServiceError(f"The worker read {read_doc.title!r}, but the untitled "
                                       f"{described.document_ref} is {described.title!r}; the read is not of the "
                                       "box's assembly.")
        sent = {h: c["name"] for h, c in request.job["components"].items()}
        if dict(result.components) != sent:
            problems.append("The read's components are not the ones the job named.")
        raw = result.read.get("occurrences") or []
        if not isinstance(raw, list) or not all(isinstance(o, Mapping) and set(o) == set(OCCURRENCE_READ_KEYS)
                                                for o in raw):
            raise AssemblyServiceError("The read's occurrences are not {name, path, fixed, suppression, frame} "
                                       "records.")
        occurrences = tuple(dict(o) for o in raw)
        notes.append("The read's occurrences are named by Name2 only; no identity is taken from them.")
        record = request.record
    frames, constrained, judged = _readings(request, result)
    problems += judged
    report, turn_problems = _turn(request, result)
    problems += turn_problems
    if report is not None and not report.ok:
        problems.append("The job ran clean and its turn test's report says it failed; the two contradict.")
    if "testHooks" in result.extra or "testHooks" in request.job:
        problems.append("The job carried a development test hook, and a job with a hook never succeeds; its clean "
                        "result is not taken.")
    if "createdCounts" in result.extra or "notCarried" in result.extra:
        problems.append("The job's clean result carries what only a failure cut to fit carries (createdCounts or "
                        "notCarried); it is not taken.")
    ok = not problems
    if not ok and request.kind != ENTRY_READ:
        notes.append("The change ran, and what it read is refused above, so the box keeps the assembly as it was "
                     "before it; what the change made is in made, to be removed by its change id.")
    if ok or request.kind == ENTRY_READ:
        landed = record
    else:
        landed = kept if request.kind == ENTRY_EDIT else request.record
    return AssemblyLanding(request.kind, LAYER_CLEAN, ok, request.request_key, change_id, result,
                           landed, frames, constrained,
                           occurrences, tuple(problems), tuple(dict.fromkeys(notes)), report, receipt, None,
                           outcome=outcome, made=record if request.kind != ENTRY_READ else None)


__all__ = [
    "ASSEMBLY_EXTENSIONS", "AssemblyCreateRoute", "AssemblyDocument", "AssemblyLanding", "AssemblyRecord",
    "AssemblyRequest", "AssemblyRoute", "AssemblyServiceError", "ComponentRow", "DEV_EXTENSION", "ENTRIES",
    "ENTRY_BUILD", "ENTRY_EDIT", "ENTRY_READ", "MateRow", "PartialChange", "TEST_HOOK_EXTENSIONS", "TurnTestReport",
    "UNSUPPORTED", "assemble_job", "build_request", "build_route", "check_extension", "check_ownership",
    "check_record", "check_test_hook_extension", "described_document", "edit_params", "edit_request", "edit_route",
    "frame_from_data", "free_to_turn", "land",
    "mate_problems", "read_request", "read_route", "turn_report",
]
