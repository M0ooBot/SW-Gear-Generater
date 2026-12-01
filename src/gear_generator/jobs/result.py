"""What a gear job returns, and how it lands in the Python model (docs/PLAN-MCP.md §2.4).

The C# interpreter returns one JSON object: ``swbuild.BuildResult`` field for field, plus what it read and what it
created. SW-Agent wraps it in its own tool result (the *outcome*). This module reads both, strictly, and keeps
PLAN-MCP §2.4's three layers of failure apart:

1. ``sw-agent``: SW-Agent refused or lost the job (``preflight_failed``, ``user_busy``, ``write_busy``, ``sw_busy``,
   ``not_confirmed``, ``timeout``, ``sw_lost`` …). No job result exists, or none of ours: the code is passed on. When
   the change had crossed into its act (``actDispatched``, ``outcome: "partial"``), SW-Agent's report says what it
   kept (``retainedArtifacts``), and :attr:`JobOutcome.ran` says the job did reach SolidWorks.
2. ``job``: the job ran and a step failed. The entry throws ``ExtensionJobFailedException`` with the result (SPEC/09
   X2.8); SW-Agent reports ``extension_failed`` and keeps that result as ``extensionResult``, or ``{truncated,
   summary}`` in its place when it was over the inline limit (:attr:`JobOutcome.result_cut`). The C# cuts a large
   failed result itself first (``Entries.Compact``): :attr:`JobResult.shortened` and :attr:`JobResult.left_out`.
3. ``clean``: the job ran clean. Python's own judgement (a mate over-defined, a clash) is ``swbuild``'s, after this.

:func:`parse` reads the C# result into a :class:`JobResult`; :func:`land` reads SW-Agent's outcome around it into a
:class:`JobOutcome`. :meth:`JobResult.build_fields` gives the keyword arguments of ``swbuild.BuildResult`` and
:meth:`JobResult.to_build_result` makes one, so ``log_lines()``, the judging functions and the store's records work on
it unchanged.

Nothing here imports :mod:`gear_generator.swbuild` or :mod:`gear_generator.swcom` at module level: ``swcom`` imports
``pythoncom`` on Windows, and the jobs package must not (PLAN-MCP §3). Only :meth:`JobResult.to_build_result` called
with no types imports ``swbuild``, at the call; a caller that must stay clear of pywin32 passes its own types, or uses
:meth:`JobResult.build_fields`.

A result is refused (:class:`ResultError`, a full sentence) rather than guessed at when it is cut, contradicts itself
(``ok`` against its failures, a stop with no failure), says it saved (a job never saves, §2.3), names another
request key or job kind than the one sent, or reports a library older than the ``minVersion`` the job asked for.

The wire is the C# library's (csharp/GearGenerator.Jobs/Results.cs), held to this module by the outcomes the C#
tests write to tests/fixtures/jobs/m1-results/outcomes.json, which tests/test_jobs_result.py lands one by one:

* ``ok`` is true exactly when ``failures`` is empty. A build that made no failure but did not rebuild is not ok, and
  names :data:`REBUILD_FAILURE`; a ``part.read`` names each reading that failed as ``("read <key>", sentence)``
  (:data:`READ_FAILURE`). :meth:`JobResult.build_fields` takes the rebuild line out again, so the ``BuildResult`` is
  the one ``swbuild.build`` makes of the same answers.
* ``readErrors`` is a map of reading key to the sentence SolidWorks' refusal gave, as M0's trial and the
  qualification runner read it.
* A job refused before it was read (``refused``) may name no job kind, when its text did not say one.

The read-back is read, never judged, by the job (a failed reading fails nothing in a build, and ``part.read`` is a raw
read): :func:`read_problems` is Python's judgement of it (§2.1, "Python judges afterwards").
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from ..gears.equations import DEGREES, RADIANS
from .parts import LIBRARY_NAME, MIN_LIBRARY_VERSION

RESULT_SCHEMA = 1
JOB_KINDS = ("part.build", "part.read", "assembly.build", "assembly.edit", "assembly.read", "assembly.turn")
TRIG_MODES = ("", DEGREES, RADIANS)

# The three layers of PLAN-MCP §2.4.
LAYER_SW_AGENT = "sw-agent"
LAYER_JOB = "job"
LAYER_CLEAN = "clean"

# SW-Agent's code for an entry that threw (ErrorCode.ExtensionFailed); with ``extensionResult`` it is layer 2.
EXTENSION_FAILED = "extension_failed"

# The library's own results say ``library.form`` "library"; M0's trial said "snippet" with version "m0-trial", which
# is not held to a minimum (Findings.LibraryForm).
LIBRARY_FORM = "library"
SNIPPET_FORM = "snippet"

# Findings.RebuildFailureWhat / RebuildFailureWhy: the failure a build that did not rebuild names on the wire.
REBUILD_FAILURE = ("the rebuild", "SolidWorks reported an error on the rebuild, so the part is not one to keep.")
# Findings.ReadFailurePrefix: a part.read's failed reading, named as this and its key.
READ_FAILURE = "read "

# Readings.Keys: what the read-back reads, in its order.
READINGS = ("equations", "globals", "features", "featureStates", "featureErrors", "rebuildStatus", "sketches",
            "bodies", "volumeMm3", "saveFlag")
FULLY_DEFINED = 3                       # swbuild.FULLY_DEFINED; a test holds the two together
SKETCH_STATES = {2: "under-defined", 4: "over-defined"}

# The fields this module reads. Any other field the C# adds (``timing``, ``callLog``, ``batch`` …) is kept in
# ``JobResult.extra`` untouched, so the M0 trial's own diagnostics survive the trip.
_KNOWN = frozenset({
    "schema", "job", "requestKey", "ok", "library", "solidworks", "document", "kind", "recipe", "trig", "done",
    "failures", "stoppedAt", "features", "dimensions", "manual", "checks", "rebuilt", "saved", "components", "mates",
    "mateProblems", "turnedRound", "read", "readErrors", "created", "left", "refused",
})


class ResultError(ValueError):
    """A job result or outcome that cannot be taken as one. The message is a full sentence."""


# --------------------------------------------------------------------------------------------------- the data

@dataclass(frozen=True)
class MateReading:
    """One mate as the job read it after the rebuild: ``swcom.MateState`` field for field (name, error code, whether
    the code is a warning, suppressed). The number is logged, never interpreted (``findings.MATE_ERROR_2024``)."""

    name: str
    code: int = 0
    warning: bool = True
    suppressed: bool = False


@dataclass(frozen=True)
class DocumentRead:
    """The document the job made or edited, as the job named it. ``document_ref`` is SW-Agent's opaque reference,
    empty until SW-Agent hands one to the job."""

    title: str = ""
    path: str = ""
    document_ref: str = ""


@dataclass(frozen=True)
class Created:
    """What the job made, by name: what ``sw_cleanup_change`` would be asked to remove (§2.5)."""

    documents: Tuple[str, ...] = ()
    components: Tuple[str, ...] = ()
    mates: Tuple[str, ...] = ()
    features: Tuple[str, ...] = ()


@dataclass(frozen=True)
class JobResult:
    """One gear job's result, read and checked. Lengths are millimetres and angles degrees, as the job's are."""

    schema: int
    job: str
    ok: bool
    request_key: str = ""
    library: Mapping[str, Any] = field(default_factory=dict)
    revision: str = ""
    document: DocumentRead = DocumentRead()
    kind: str = ""
    recipe: str = ""
    trig: str = ""
    done: Tuple[str, ...] = ()
    done_count: int = 0                         # how many steps were done; more than ``len(done)`` when cut (§2.4)
    failures: Tuple[Tuple[str, str], ...] = ()
    stopped_at: str = ""
    features: Tuple[str, ...] = ()
    dimensions: Mapping[str, str] = field(default_factory=dict)
    manual: Tuple[str, ...] = ()
    checks: Tuple[str, ...] = ()
    rebuilt: bool = False
    saved: str = ""
    components: Mapping[str, str] = field(default_factory=dict)
    mates: Tuple[MateReading, ...] = ()
    mate_problems: Tuple[str, ...] = ()
    turned_round: Tuple[str, ...] = ()
    read: Mapping[str, Any] = field(default_factory=dict)
    read_errors: Mapping[str, str] = field(default_factory=dict)    # reading key -> SolidWorks' sentence
    created: Created = Created()
    left: str = ""
    refused: str = ""                   # the reason, when the job was refused before anything reached SolidWorks
    extra: Mapping[str, Any] = field(default_factory=dict)
    # A failed job's result cut to fit inline (Entries.Compact; see _compaction): each list shortened, with how many
    # it had, and each field left out. Empty for a whole result.
    shortened: Mapping[str, int] = field(default_factory=dict)
    left_out: Tuple[str, ...] = ()

    @property
    def done_complete(self) -> bool:
        """Whether every step done is listed (the result was not shortened to its last lines, nor left them out)."""
        return self.done_count == len(self.done) and "done" not in self.left_out

    @property
    def cut(self) -> bool:
        """Whether the job cut its own result to fit SW-Agent's inline limit: some field is short or missing."""
        return bool(self.shortened or self.left_out or self.done_count != len(self.done))

    def cut_lines(self) -> List[str]:
        """What the cut left out, as lines for a log: empty for a whole result. ``done`` is said by
        :meth:`to_build_result`'s first line, so it is named here only when it was left out whole."""
        lines = []
        for key, count in self.shortened.items():
            if key != "done":
                shown = len(self.failures) if key == "failures" else len(getattr(self, key))
                lines.append(f"({key}: {shown} of {count} listed; the job's result was cut to fit SW-Agent's limit)")
        if self.left_out:
            lines.append(f"(not carried in the job's result, cut to fit SW-Agent's limit: {', '.join(self.left_out)})")
        return lines

    def build_fields(self) -> Dict[str, Any]:
        """``swbuild.BuildResult``'s keyword arguments. ``mates`` holds :class:`MateReading`; pass ``mate_state`` to
        :meth:`to_build_result` for ``swcom.MateState``. ``path`` is the document's (empty: a job never saves).

        :data:`REBUILD_FAILURE`, which the wire adds to a build that did not rebuild, is taken out again: ``swbuild``
        says that with ``rebuilt`` false alone, and its log's "the rebuild reported an error" line."""
        failures = [tuple(f) for f in self.failures]
        if not self.rebuilt and REBUILD_FAILURE in failures:
            failures.remove(REBUILD_FAILURE)
        return {
            "kind": self.kind, "recipe": self.recipe, "document": self.document.title, "path": self.document.path,
            "trig": self.trig, "done": list(self.done), "failures": failures,
            "stopped_at": self.stopped_at, "features": list(self.features), "dimensions": dict(self.dimensions),
            "manual": list(self.manual), "checks": list(self.checks), "rebuilt": self.rebuilt, "saved": self.saved,
            "components": dict(self.components), "mate_problems": list(self.mate_problems), "mates": list(self.mates),
            "turned_round": list(self.turned_round),
        }

    def to_build_result(self, build_result: Optional[Callable[..., Any]] = None,
                        mate_state: Optional[Callable[..., Any]] = None) -> Any:
        """A ``swbuild.BuildResult`` (or ``build_result(**fields)``), its mates as ``swcom.MateState`` (or
        ``mate_state``). With no types given this imports ``swbuild`` now, and with it ``swcom`` and, on Windows,
        pywin32; the MCP server passes its own types or reads :meth:`build_fields`.

        When the job shortened ``done`` to its last lines, the first line says how many were left out, so
        ``log_lines()`` never reads as if the list were whole; any other field the cut shortened or left out is
        named on the lines after it (:meth:`cut_lines`)."""
        if build_result is None or mate_state is None:
            from .. import swbuild           # deferred: see the module's docstring
            build_result = build_result or swbuild.BuildResult
            mate_state = mate_state or swbuild.MateState
        fields = self.build_fields()
        fields["mates"] = [mate_state(name=m.name, code=m.code, warning=m.warning, suppressed=m.suppressed)
                           for m in self.mates]
        head = []
        if self.done_count != len(self.done):
            left_out = self.done_count - len(self.done)
            head.append(f"({left_out} earlier step(s) done, not listed in the job's result)")
        fields["done"] = head + self.cut_lines() + fields["done"]
        return build_result(**fields)


@dataclass(frozen=True)
class JobOutcome:
    """SW-Agent's outcome for one job, landed: which layer it is (§2.4), SW-Agent's code and sentence when it failed,
    the job's own result when there is one, and SW-Agent's receipt fields the server keeps (``changeId``).

    From the change report around it (``WriteAdmission.FinishScopedAct``): ``act_dispatched``, whether the change
    crossed into its act (None when the report does not say, as a refusal before any change does not);
    ``change_outcome``, SW-Agent's word for how the change ended (``success``, ``partial`` after the act, ``failed``
    or ``cancelled`` before it); ``retained_artifacts``, what it kept for cleanup. ``result_cut`` is a structured
    failure SW-Agent replaced with ``{truncated, summary}`` because it was over its inline limit, so ``result`` is
    None though the job threw one. ``session_label`` is the agent session the receipt names (whose work it was)."""

    layer: str
    result: Optional[JobResult]
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    change_id: Optional[str] = None
    summary: str = ""
    # The whole report and the refs can name files and documents of the user's (backupDir, artifact paths, titles):
    # kept for the server, left out of repr so a log of the object does not carry them.
    outcome: Mapping[str, Any] = field(default_factory=dict, repr=False)
    act_dispatched: Optional[bool] = None
    change_outcome: str = ""
    retained_artifacts: Tuple[Mapping[str, str], ...] = field(default=(), repr=False)
    result_cut: bool = False
    session_label: Optional[str] = None

    @property
    def ok(self) -> bool:
        """The job ran clean and SW-Agent recorded it so. Python's own judgement comes after this."""
        return self.layer == LAYER_CLEAN

    @property
    def ran(self) -> bool:
        """Whether the job reached SolidWorks: it ran clean, its entry threw, or SW-Agent says the act was dispatched
        (a ``timeout``, ``sw_lost``, ``verify_incomplete`` or ``cancelled`` after the act is not "did not run")."""
        return self.layer != LAYER_SW_AGENT or self.act_dispatched is True or self.change_outcome == "partial"

    @property
    def partial(self) -> bool:
        """Failed after reaching SolidWorks: something it made may be left, and SW-Agent's report says what."""
        return not self.ok and self.ran

    @property
    def attributed(self) -> bool:
        """Whether the receipt names the agent session the job ran for (a gear job runs only under a grant)."""
        return self.session_label is not None

    def sentence(self) -> str:
        """What happened, in one sentence a person reads: SW-Agent's refusal with its code, or the step that failed;
        when SW-Agent stopped the job after it reached SolidWorks, that it did. What SW-Agent kept is the caller's to
        word (``retained_artifacts``, with its own next step); the refs, which may be paths, are never put here."""
        if self.layer == LAYER_SW_AGENT:
            why = self.error_message or "no reason given"
            if not self.ran:
                return f"SW-Agent did not run the job ({self.error_code}): {why}"
            return f"SW-Agent stopped the job after it reached SolidWorks ({self.error_code}): {why}"
        if self.layer == LAYER_JOB:
            if self.result is None and self.result_cut:
                return ("The job stopped at a step; its result was too large for SW-Agent to keep. "
                        f"{self.error_message or 'No failure was named.'}")
            where = self.result.stopped_at if self.result is not None and self.result.stopped_at else "a step"
            why = "; ".join(f"{what}: {reason}" for what, reason in (self.result.failures if self.result else ()))
            return f"The job stopped at {where}. {why or self.error_message or 'No failure was named.'}"
        return self.summary or "The job ran clean."


# --------------------------------------------------------------------------------------------------- reading

def _text(value: Any, where: str, *, blank: bool = True) -> str:
    if not isinstance(value, str) or (not blank and not value.strip()):
        raise ResultError(f"The job result's {where} is {value!r}, not {'text' if blank else 'nonblank text'}.")
    return value


def _texts(value: Any, where: str) -> Tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ResultError(f"The job result's {where} is not a list of text.")
    return tuple(value)


def _flag(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise ResultError(f"The job result's {where} is {value!r}, not true or false.")
    return value


def _whole(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        if isinstance(value, float) and math.isfinite(value) and value == int(value):
            return int(value)
        raise ResultError(f"The job result's {where} is {value!r}, not a whole number.")
    return value


def _names(value: Any, where: str) -> Dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, Mapping) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
        raise ResultError(f"The job result's {where} is not a map of names to names.")
    return dict(value)


def _object(value: Any, where: str) -> Dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ResultError(f"The job result's {where} is not an object.")
    return dict(value)


def _failures(value: Any) -> Tuple[Tuple[str, str], ...]:
    """``[[what, why], …]`` as ``swbuild._run`` records them; an object ``{what, why}`` is read too."""
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ResultError("The job result's failures are not a list.")
    out = []
    for item in value:
        if isinstance(item, Mapping) and set(item) == {"what", "why"}:
            item = [item["what"], item["why"]]
        if not (isinstance(item, list) and len(item) == 2 and all(isinstance(x, str) for x in item)):
            raise ResultError(f"A failure in the job result is {item!r}, not a step and its reason.")
        out.append((item[0], item[1]))
    return tuple(out)


def _done(value: Any, count: Any = None) -> Tuple[Tuple[str, ...], int]:
    """Every step's line; or, shortened under SW-Agent's inline limit, the last lines and how many there were. The C#
    library writes that as a list beside ``doneCount`` (``Entries.Compact``); PLAN-MCP §2.4 drew it as
    ``{count, last}``, which is read too. Both at once is refused."""
    if isinstance(value, Mapping):
        if count is not None:
            raise ResultError("The job result gives done as {count, last} and a doneCount beside it.")
        if set(value) != {"count", "last"}:
            raise ResultError("The job result's done is an object other than {count, last}.")
        last = _texts(value["last"], "done.last")
        count = _whole(value["count"], "done.count")
        if count < len(last):
            raise ResultError(f"The job result says {count} steps were done and lists {len(last)}.")
        return last, count
    lines = _texts(value, "done")
    if count is None:
        return lines, len(lines)
    total = _whole(count, "doneCount")
    if total < len(lines):
        raise ResultError(f"The job result says {total} steps were done and lists {len(lines)}.")
    return lines, total


def _mates(value: Any) -> Tuple[MateReading, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ResultError("The job result's mates are not a list.")
    out = []
    for item in value:
        if not isinstance(item, Mapping) or not set(item) <= {"name", "code", "warning", "suppressed"} \
                or "name" not in item:
            raise ResultError(f"A mate in the job result is {item!r}, not {{name, code, warning, suppressed}}.")
        out.append(MateReading(name=_text(item["name"], "mate's name", blank=False),
                               code=_whole(item.get("code", 0), "mate's error code"),
                               warning=_flag(item.get("warning", True), "mate's warning"),
                               suppressed=_flag(item.get("suppressed", False), "mate's suppressed")))
    return tuple(out)


def _read_errors(value: Any) -> Dict[str, str]:
    """``readErrors``: reading key -> the sentence it failed with (Results.cs ``ReadBack.Errors``)."""
    if value is None:
        return {}
    if not isinstance(value, Mapping) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
        raise ResultError("The job result's readErrors is not a map of readings to sentences.")
    return dict(value)


def _version(text: str) -> Optional[Tuple[int, int, int]]:
    """``"0.4.0"`` as (0, 4, 0): three whole numbers, as JobReader reads ``minVersion``; None for anything else."""
    parts = text.split(".")
    if len(parts) != 3 or not all(p.isdigit() and p.isascii() and str(int(p)) == p for p in parts):
        return None
    return int(parts[0]), int(parts[1]), int(parts[2])


def _library(value: Any, min_version: str) -> Dict[str, Any]:
    """``library``: the library that ran the job. The library's own results are held to ``min_version``, what the job
    asked for (``jobs.parts.MIN_LIBRARY_VERSION``); M0's snippet trial names no version to hold. A result that names
    no library is taken as it is (results made before the library existed name none)."""
    data = _object(value, "library")
    if not data:
        return data
    name = _text(data.get("name"), "library.name", blank=False)
    if name != LIBRARY_NAME:
        raise ResultError(f"The job result is from library {name!r}; the job was sent to {LIBRARY_NAME!r}.")
    form = _text(data.get("form", LIBRARY_FORM), "library.form")
    if form == SNIPPET_FORM:
        return data
    if form != LIBRARY_FORM:
        raise ResultError(f"The job result's library.form is {form!r}, not {LIBRARY_FORM!r} or {SNIPPET_FORM!r}.")
    version = _text(data.get("version"), "library.version", blank=False)
    have, want = _version(version), _version(min_version)
    if want is None:
        raise ValueError(f"The minimum library version {min_version!r} is not three whole numbers.")
    if have is None:
        raise ResultError(f"The job result's library.version is {version!r}, not three whole numbers.")
    if have < want:
        raise ResultError(f"The job result is from library version {version}; the job asked for {min_version} or "
                          "newer, so the worker should have refused it.")
    return data


def _created(value: Any) -> Created:
    data = _object(value, "created")
    unknown = set(data) - {"documents", "components", "mates", "features"}
    if unknown:
        raise ResultError(f"The job result's created names {', '.join(sorted(unknown))}, which no job makes.")
    return Created(documents=_texts(data.get("documents"), "created.documents"),
                   components=_texts(data.get("components"), "created.components"),
                   mates=_texts(data.get("mates"), "created.mates"),
                   features=_texts(data.get("features"), "created.features"))


def parse(data: Any, *, request_key: Optional[str] = None, job: Optional[str] = None,
          min_version: str = MIN_LIBRARY_VERSION) -> JobResult:
    """Read the C# job's result (PLAN-MCP §2.4) and check it. ``request_key`` and ``job``, when given, are what was
    sent: a result naming another key or kind is refused. ``min_version`` is the job's ``library.minVersion``; a
    library result reporting an older version is refused. Raises :class:`ResultError`."""
    if not isinstance(data, Mapping):
        raise ResultError("The job returned no result object.")
    if data.get("truncated") is True:
        raise ResultError("The job result was cut; a cut result is never taken as the result.")
    schema = data.get("schema")
    if isinstance(schema, bool) or schema != RESULT_SCHEMA:
        raise ResultError(f"The job result is schema {schema!r}; this reads schema {RESULT_SCHEMA}.")
    refused = _text(data.get("refused", ""), "refused")
    if "refused" in data and not refused.strip():
        raise ResultError("The job result says it was refused and gives no reason.")
    # A refusal names the kind its text said, or none when the text said none (GearJobs.Identify).
    kind = _text(data.get("job"), "job", blank=bool(refused))
    if kind and kind not in JOB_KINDS:
        raise ResultError(f"The job result is for job {kind!r}, which is not one of {', '.join(JOB_KINDS)}.")
    if job is not None and kind and kind != job:
        raise ResultError(f"The job result is for {kind!r}; the job sent was {job!r}.")
    if refused and _flag(data.get("ok"), "ok"):
        raise ResultError("The job result says it was refused and that it is ok.")
    key = _text(data.get("requestKey", ""), "requestKey")
    if request_key is not None and key and key != request_key:
        raise ResultError(f"The job result names request {key!r}; the job sent was {request_key!r}.")
    ok = _flag(data.get("ok"), "ok")
    failures = _failures(data.get("failures"))
    if ok == bool(failures):
        raise ResultError(f"The job result says ok is {str(ok).lower()} with {len(failures)} failure(s); "
                          "a result is ok exactly when nothing failed.")
    stopped_at = _text(data.get("stoppedAt", ""), "stoppedAt")
    if stopped_at and not failures:
        raise ResultError(f"The job result stopped at {stopped_at!r} and names no failure.")
    saved = _text(data.get("saved", ""), "saved")
    if saved:
        raise ResultError(f"The job result says it saved {saved!r}; a job never saves (saving is its own change).")
    trig = _text(data.get("trig", ""), "trig")
    if trig not in TRIG_MODES:
        raise ResultError(f"The job result's trig is {trig!r}, not {DEGREES} or {RADIANS}.")
    document = _object(data.get("document"), "document")
    unknown = set(document) - {"title", "path", "documentRef"}
    if unknown:
        raise ResultError(f"The job result's document names {', '.join(sorted(unknown))}, which it does not have.")
    solidworks = _object(data.get("solidworks"), "solidworks")
    done, done_count = _done(data.get("done"), data.get("doneCount"))
    shortened, left_out = _compaction(data, kind or (job or ""), ok)
    return JobResult(
        schema=RESULT_SCHEMA, job=kind or (job or ""), ok=ok, request_key=key,
        library=_library(data.get("library"), min_version),
        revision=_text(solidworks.get("revision", ""), "solidworks.revision"),
        document=DocumentRead(title=_text(document.get("title", ""), "document.title"),
                              path=_text(document.get("path", ""), "document.path"),
                              document_ref=_text(document.get("documentRef", ""), "document.documentRef")),
        kind=_text(data.get("kind", ""), "kind"), recipe=_text(data.get("recipe", ""), "recipe"), trig=trig,
        done=done, done_count=done_count, failures=failures, stopped_at=stopped_at,
        features=_texts(data.get("features"), "features"), dimensions=_names(data.get("dimensions"), "dimensions"),
        manual=_texts(data.get("manual"), "manual"), checks=_texts(data.get("checks"), "checks"),
        rebuilt=_flag(data.get("rebuilt", False), "rebuilt"), saved=saved,
        components=_names(data.get("components"), "components"), mates=_mates(data.get("mates")),
        mate_problems=_texts(data.get("mateProblems"), "mateProblems"),
        turned_round=_texts(data.get("turnedRound"), "turnedRound"), read=_object(data.get("read"), "read"),
        read_errors=_read_errors(data.get("readErrors")),
        created=_created(data.get("created")), left=_text(data.get("left", ""), "left"), refused=refused,
        extra={k: v for k, v in data.items() if k not in _KNOWN},
        shortened=shortened, left_out=left_out,
    )


# --------------------------------------------------------------------------------------------------- judging

def _close(got: float, want: float, tolerance: float) -> bool:
    """``swbuild._verify``'s rule: ``|got - want| <= tol · max(1, |want|)``."""
    return abs(got - want) <= tolerance * max(1.0, abs(want))


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _global_problems(read: Mapping[str, Any], trig: str, expect: Mapping[str, Any]) -> List[str]:
    """Each global read against the job's ``expect`` (its JSON: ``{"globals": {"degrees": …, "radians": …},
    "valueTolerance": …}``), in the trig units the build measured, or, for a read that measured none, in whichever
    units every global agrees with."""
    globals_read = read.get("globals")
    if not isinstance(globals_read, Mapping):
        return []                       # not read: readErrors says so
    tolerance = float(expect.get("valueTolerance", 1e-6))
    wanted = expect.get("globals") or {}
    trigs = [trig] if trig in (DEGREES, RADIANS) else [DEGREES, RADIANS]

    def off(units: str) -> List[str]:
        out = []
        for name, want in (wanted.get(units) or {}).items():
            got = _number(globals_read.get(name))
            if got is None:
                out.append(f"\"{name}\" did not read back as a number ({globals_read.get(name)!r}).")
            elif not _close(got, float(want), tolerance):
                out.append(f"\"{name}\" reads {got!r} where the maths says {float(want)!r} ({units}).")
        return out

    found = [off(units) for units in trigs]
    return [] if any(not problems for problems in found) else found[0]


def read_problems(result: JobResult, expect: Optional[Mapping[str, Any]] = None) -> List[str]:
    """What the read-back says is wrong with the part, as sentences; empty when nothing is. The job reads and does
    not judge (Readings.cs, PartRead.cs); this is the judgement, §2.1's "Python judges afterwards".

    Judged: every reading that would not read; a top-level feature in error or with a warning; SolidWorks saying the
    part still needs a rebuild; a solid body count other than one; a volume that is not above zero; for a
    ``part.read``, every sketch not fully defined (a build's own verify already reports those in ``checks``); and,
    when ``expect`` (the job's ``expect`` as sent) is given, every global against it. Not judged: ``saveFlag``,
    which a new, unsaved part always sets. A result with no read-back (nothing was made) has nothing to judge."""
    read, errors = result.read, result.read_errors
    if not read and not errors:
        return []
    problems = [f"The read-back could not read {key}: {why}" for key, why in errors.items()]
    problems += [f"The read-back has no {key}." for key in READINGS if key not in read and key not in errors]
    for item in read.get("featureErrors") or ():
        if isinstance(item, list) and len(item) == 3:
            name, code, warning = item
            problems.append(f"The feature {name!r} has {'a warning' if warning else 'an error'} (code {code}).")
    status = read.get("rebuildStatus")
    if isinstance(status, int) and not isinstance(status, bool) and status != 0:
        problems.append(f"SolidWorks says the part still needs a rebuild (NeedsRebuild2 status {status}).")
    bodies = read.get("bodies")
    if "bodies" in read and bodies != 1:
        problems.append(f"The part has {bodies!r} solid bodies, where a gear has one.")
    volume = _number(read.get("volumeMm3"))
    if "volumeMm3" in read and (volume is None or volume <= 0):
        problems.append(f"The part's volume reads {read.get('volumeMm3')!r} mm3, which a solid gear cannot have.")
    if result.job == "part.read":
        for name, status in (read.get("sketches") or {}).items():
            if status is not None and status != FULLY_DEFINED:
                state = SKETCH_STATES.get(status, f"in state {status!r}")
                problems.append(f"The sketch {name!r} is {state}.")
    if expect is not None:
        problems += _global_problems(read, result.trig, expect)
    return problems


# --------------------------------------------------------------------------------------------------- compaction

# Entries.Compact (csharp/GearGenerator.Worker/Entries.cs): a failed job's result over SW-Agent's inline limit has its
# call logs made counts (``callLog.cut`` says so); then, while still too large, each of these in turn is shortened to
# its last five entries beside ``<key>Count`` (a list) or left out (an object, or an empty list).
_COMPACTED = ("read", "done", "features", "dimensions", "created", "manual")
# Its last resort (Entries.LastResort) keeps only the failure's receipt: at most six failures beside
# ``failuresCount``, the stopped step's always among them (in the sixth place when it is later), or, smallest of all,
# the stopped step's alone; the checks only while they fit. Each of these it does not carry is then left out.
_LAST_RESORT_DROPS = ("solidworks", "kind", "recipe", "trig", "done", "checks", "features", "dimensions", "manual",
                      "rebuilt", "components", "mates", "mateProblems", "turnedRound", "read", "readErrors", "created")
_SHORTENED = ("done", "features", "manual", "failures")
# The fields a ``part.read`` result has at all (PartReadOutcome.ToJson in csharp/GearGenerator.Jobs/Results.cs): a
# field it never had is not one a cut left out. A build's result has every field the two lists above name.
_JOB_FIELDS = {
    "part.read": frozenset({"schema", "job", "requestKey", "ok", "library", "solidworks", "document", "failures",
                            "read", "readErrors"}),
}


def _compaction(data: Mapping[str, Any], job: str, ok: bool) -> Tuple[Dict[str, int], Tuple[str, ...]]:
    """What the C# left out of a failed job's result to fit it inline: ``({field: how many it had}, (fields left
    out, …))``, both empty for a whole result. A field left out is not "nothing": ``created`` left out does not say
    the job made nothing (SW-Agent's ``retainedArtifacts`` does), and ``done`` left out does not say nothing was done.
    Only a field ``job`` has at all is named (:data:`_JOB_FIELDS`): a ``part.read`` never has ``done``.
    A ``<key>Count`` is held to the list it stands beside; a count on a result that was not cut is refused.

    A clean result (``ok``) is never compacted: past SW-Agent's walker limit ``Entries.SuccessValue`` leaves out only
    the call logs' entries, and each log says so itself (``complete: false``, ``entriesCount``, ``cut``), kept in
    :attr:`JobResult.extra`. Its ``callLog.cut`` is not Compact's, so nothing is named left out, and a ``<key>Count``
    on it is refused."""
    if ok:
        for name in [key + "Count" for key in _SHORTENED]:
            if name in data:
                raise ResultError(f"The job result gives {name} and is ok; only a failed result is cut to fit.")
        return {}, ()
    last_resort = "failuresCount" in data
    call_log = data.get("callLog")
    compacted = last_resort or (isinstance(call_log, Mapping) and "cut" in call_log)
    shortened: Dict[str, int] = {}
    for key in _SHORTENED:
        name = key + "Count"
        if name not in data:
            continue
        if not compacted:
            raise ResultError(f"The job result gives {name} and says nothing of being cut.")
        count = _whole(data[name], name)
        listed = data.get(key)
        shown = len(listed) if isinstance(listed, list) else len(listed.get("last") or ()) \
            if isinstance(listed, Mapping) else 0
        if count < shown:
            raise ResultError(f"The job result's {name} is {count} and it lists {shown}.")
        if count > shown:
            shortened[key] = count
    if not compacted:
        return shortened, ()
    order = _LAST_RESORT_DROPS if last_resort else _COMPACTED
    carried = _JOB_FIELDS.get(job)
    return shortened, tuple(key for key in order if key not in data and (carried is None or key in carried))


def _artifacts(value: Any) -> Tuple[Mapping[str, str], ...]:
    """SW-Agent's ``retainedArtifacts`` (``WriteAdmission.FinishScopedAct``): ``[{artifactRef, detail}, …]``, what a
    change that crossed into its act kept for cleanup. A ref may be a document reference or a file path; it is kept
    for cleanup and never put in a sentence."""
    if value is None:
        return ()
    if not isinstance(value, list) or not all(
            isinstance(item, Mapping) and isinstance(item.get("artifactRef"), str) and item["artifactRef"]
            for item in value):
        raise ResultError("SW-Agent's retainedArtifacts is not a list of {artifactRef, detail}.")
    return tuple({"artifactRef": item["artifactRef"],
                  "detail": item["detail"] if isinstance(item.get("detail"), str) else ""} for item in value)


def job_value(outcome: Mapping[str, Any]) -> Any:
    """The entry's ``ctx.SetResult`` value in SW-Agent's outcome: ``result`` in a write's report, ``value`` in a
    read's (``JobResults.FromWorkerValue``), in that order, as M0's trial reads it. None when neither is there."""
    for name in ("result", "value"):
        if outcome.get(name) is not None:
            return outcome[name]
    return None


def _envelope(outcome: Mapping[str, Any], session_label: Optional[str]) -> Dict[str, Any]:
    """The receipt fields of SW-Agent's change report that every layer keeps (see :class:`JobOutcome`)."""
    dispatched = outcome.get("actDispatched")
    if dispatched is not None and not isinstance(dispatched, bool):
        raise ResultError(f"SW-Agent's actDispatched is {dispatched!r}, not true or false.")
    ended = outcome.get("outcome", "")
    if not isinstance(ended, str):
        raise ResultError(f"SW-Agent's outcome names how the change ended as {ended!r}, not a word.")
    if session_label is not None and (not isinstance(session_label, str) or not session_label.strip()):
        raise ResultError(f"The receipt's session label is {session_label!r}, not nonblank text.")
    change = outcome.get("changeId")
    message = (outcome.get("error") or {}).get("message") if isinstance(outcome.get("error"), Mapping) else None
    return {
        "error_message": message if isinstance(message, str) else None,
        "change_id": change if isinstance(change, str) and change else None,
        "summary": outcome.get("summary") if isinstance(outcome.get("summary"), str) else "",
        "outcome": dict(outcome), "act_dispatched": dispatched, "change_outcome": ended,
        "retained_artifacts": _artifacts(outcome.get("retainedArtifacts")), "session_label": session_label,
    }


def land(outcome: Any, *, request_key: Optional[str] = None, job: Optional[str] = None,
         min_version: str = MIN_LIBRARY_VERSION, session_label: Optional[str] = None) -> JobOutcome:
    """Land SW-Agent's outcome for a gear job in one of §2.4's three layers. ``outcome`` is the whole tool result
    (``ServiceResult.whole_outcome()``; never a cut one). ``min_version`` is the job's ``library.minVersion``;
    ``session_label`` the receipt's ``sessionLabel`` (``ServiceResult.session_label``), kept as whose work it was.

    A failure that crossed into its act is still layer 1 when SW-Agent stopped it (``timeout``, ``sw_lost``,
    ``verify_incomplete`` …), but :attr:`JobOutcome.ran` says so and its sentence does not say "did not run". A
    structured failure SW-Agent cut to ``{truncated, summary}`` is layer 2 with no result and ``result_cut``: the
    code, the sentence and the ``changeId`` are kept, and the cut text is never read as the result.

    Raises :class:`ResultError` when the outcome is cut, when it and the job's result disagree about success, when a
    receipt field is malformed, or when the result is from a library older than ``min_version``."""
    if not isinstance(outcome, Mapping) or not isinstance(outcome.get("ok"), bool):
        raise ResultError("SW-Agent's outcome has no ok field.")
    if outcome.get("truncated") is True:
        raise ResultError("SW-Agent's outcome was cut; read its whole from fullResultPath first.")
    error = outcome.get("error") if isinstance(outcome.get("error"), Mapping) else {}
    code = error.get("code")
    kept = _envelope(outcome, session_label)
    if outcome["ok"]:
        if error:
            raise ResultError("SW-Agent's outcome is ok and carries an error.")
        value = job_value(outcome)
        if value is None:
            raise ResultError("SW-Agent's outcome is ok and holds no job result (neither result nor value).")
        result = parse(value, request_key=request_key, job=job, min_version=min_version)
        if not result.ok:
            raise ResultError("The job returned a result that says it failed instead of throwing it; SW-Agent "
                              "recorded the change as verified (SPEC/09 X2.8), so the result is not taken.")
        kept["error_message"] = None
        return JobOutcome(LAYER_CLEAN, result, **kept)
    if not isinstance(code, str) or not code:
        raise ResultError("SW-Agent's outcome failed and names no error code.")
    if code == EXTENSION_FAILED:
        # The entry ran and threw. With our result (ExtensionJobFailedException) it is read whole; an exception of
        # any other kind leaves only SW-Agent's sentence, which names the exception's type and message. A result
        # over SW-Agent's inline limit arrives as {truncated, summary} (ExtensionExecutionException.Limit): there is
        # no result to read, and the failure is still the job's.
        structured = outcome.get("extensionResult")
        result, cut = None, False
        if isinstance(structured, Mapping) and structured.get("truncated") is True:
            cut = True
        elif structured is not None:
            result = parse(structured, request_key=request_key, job=job, min_version=min_version)
            if result.ok:
                raise ResultError("The job threw with a result that says it succeeded.")
        return JobOutcome(LAYER_JOB, result, error_code=code, result_cut=cut, **kept)
    return JobOutcome(LAYER_SW_AGENT, None, error_code=code, **kept)
