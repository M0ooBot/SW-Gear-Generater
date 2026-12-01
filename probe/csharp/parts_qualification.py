r"""M1's per-kind live qualification: the Python reference build of one M1 fixture, the C# library's build of the same
job through SW-Agent's service, and a deterministic comparison of the two (PLAN-MCP §2.7 guards 1 and 4, §5 M1).

    # Windows, live: the Python reference, on a disposable SolidWorks the operator owns, with no document open
    python.exe probe\csharp\parts_qualification.py reference --pid PID --out C:\...\folder --fixture spur_involute
                  [--fixture NAME ... | --all] [--close] [--sw-agent-status FILE | --sw-agent-not-running]
                  [--edit-global "No. of Teeth"] [--edit-to 40] [--no-edit]

    # Windows, live: the C# library through SW-Agent's service, under a grant (jobs.service.ServiceTransport). Each
    # stage is ONE caller: it connects, then takes the grant written to --grant-file AFTER it connected (consumed), and
    # observes every read before and after through its own runQuery (or --observe-via shim --shim EXE | none)
    python.exe probe\csharp\parts_qualification.py live --fixture NAME --stage build --out C:\...\folder
                  --grant-file C:\...\grant.txt --package gear-generator=C:\...\gear-m1-dev-package
                  [--owner-token-file C:\...\owner.txt] [--instance NAME]
    (operator: set the global in SolidWorks and rebuild, or have SW-Agent's live edit do it conditional on the
     baseline observation; then mint a fresh grant for the next stage)
    python.exe probe\csharp\parts_qualification.py live --fixture NAME --stage edit-read --request-key KEY
                  (--operator-attested | --edit-method sw-agent --edit-write W --edit-request Q)
                  --package gear-generator=C:\...\gear-m1-dev-package --out C:\...\folder --grant-file ... [...]
    (the in-gate edit, edit method "in-gate", is qualification/isolated_edit.py live's: it writes this module's
     C# evidence itself; the offline form is `csharp --edit-method in-gate` below)

    # anywhere, offline (no SolidWorks, no COM, no service)
    python parts_qualification.py fixtures                       # validate every M1 fixture and show its edit target
    python parts_qualification.py request --fixture NAME --out DIR [--request-key KEY] [--read-target TITLE]
    python parts_qualification.py csharp --fixture NAME --job JOB --build RECEIPT [--build-full WHOLE]
                  --read RECEIPT [--read-full WHOLE] --observations OBS
                  --edit-read RECEIPT [--edit-read-full WHOLE] --edit-observations OBS2
                  (--operator-attested | --edit-method sw-agent --edit-write W --edit-request Q) --out DIR
                  [--staged STAGED]
    python parts_qualification.py csharp --fixture NAME --job JOB --edit-method in-gate --build ISOLATED_RECEIPT
                  --edit-read RECEIPT --edit-observations OBS --staged STAGED --production-job PJOB
                  --production-build PRECEIPT [--production-build-full WHOLE] --production-read PREAD
                  [--production-read-full WHOLE] --production-observations POBS [--edit-log WORKER_LOG] --out DIR
    python parts_qualification.py import-m0 M0_REFERENCE_EVIDENCE --fixture NAME --out DIR   # the Python M0 ran on
    python parts_qualification.py compare PYTHON_EVIDENCE CSHARP_EVIDENCE --differences FILE --out REPORT
    python parts_qualification.py draft-differences PYTHON_EVIDENCE CSHARP_EVIDENCE --out FILE

What each command is for
------------------------
``reference``  The desktop app's own Python path (``swbuild.build`` on a ``swcom.Session``) builds the fixture's plan
               with swcom's call log on, in a SolidWorks given by PID that has no document open and that no SW-Agent
               bridge is using (``reference.py``'s checks, reused unchanged). It reads the part back measurement by
               measurement (a read that fails is recorded and the others still run), then sets the edit target's
               global (by default "No. of Teeth" to its value plus 15: 25 -> 40 as in M0), rebuilds and reads again.
               The edit is attempted only after a clean build; the after-edit reads run whether or not the edit's own
               calls raised. One evidence file per fixture, never over a file. With ``--close`` the part is closed by
               its exact title when it is still the untitled part this run made, which is what lets several fixtures
               run in one attach: each build needs an empty SolidWorks, so more than one fixture requires ``--close``,
               and the run stops at the first fixture that leaves anything open.
``request``    The exact data-only job (the fixture's own job, byte for byte but for a fresh request key: never made
               again here, since Windows' and WSL's Pythons work some values out a unit in the last place apart and
               both sides must build one plan) and the two ``runExtensionJob``
               requests (``part.build``: newDocument part, edits-open-document, agent-v1, agent-managed, the one
               preference the entry declares; ``part.read``: read-only, targets the built part by title). Nothing is
               sent: whoever holds the grant submits them (the service module, or by hand).
``live``       The same three jobs sent by this command through ``jobs.service.ServiceTransport`` under a grant the
               coordinator mints (``sw_grant_service`` for service "gear-generator" while this command is connected,
               written to ``--grant-file`` AFTER it connected: an older file is another caller's and is never taken;
               the file is deleted once read, so each stage needs its own grant). One caller per stage sends every job
               and observes each read before and after it (``runQuery``, ``sw_query observeDocument`` of the build's
               ``documentRef``) under that grant; ``--observe-via shim`` observes through SW-Agent's shim instead, and
               ``none`` not at all (the evidence then says the reads are tied by title only). Stage ``build`` writes
               the job, then part.build's and the baseline part.read's receipts and their observations; stage
               ``edit-read``, after the hand edit, writes the second read's receipt and observations and the evidence
               (as ``csharp`` makes it). ``--package ID=FOLDER`` packages are hashed before the build and after the
               last read. Receipts are kept whole (a cut outcome is replaced by the whole the transport read) and
               scrubbed; nothing is ever sent twice.
``csharp``     The C# side's evidence, from what the service handed back: the terminal outcome (or the job result
               itself) of the ``part.build``, of a ``part.read`` straight after it (the baseline, read independently
               of the build), and of a ``part.read`` after the operator set the edit target's global in SolidWorks and
               rebuilt (the edit, ``--edit-method "by hand" --operator-attested``, as M0 did). It checks the result is
               the job that was sent (request key, plan, expectations; a job made again on another Python may differ
               from the fixture's in the last places only, and its plan is then recorded as the one built, with how
               near it is), that the build's own read and the independent read agree, that the call log is whole, and
               that the reads hold real geometry. A cut receipt (SW-Agent's ``truncated``, the usual case for a build
               carrying its call log) is completed from its whole (``--build-full`` …, or its ``fullResultPath`` when
               this process can open it) only when that whole is the same change, job and document. Each read is tied
               to the built part by SW-Agent's ``documentRef`` and update ``stamp``: the build outcome's, against the
               read's own ``documentRef`` or, since a standalone ``part.read`` names none, against the ``sw_query
               observeDocument`` observations taken before and after it (``--observations``, ``--edit-observations``),
               which must be of that part and in one state; the baseline in the state the build left, the read after
               the edit in another (:func:`document_identity`); when the observations are service receipts, their job
               ids (ULIDs) must show them taken before and after the read (:func:`bracket_order`). The edit has three
               provenances, each recorded as what it is: ``by hand`` with ``--operator-attested`` (a person's word, as
               M0); ``sw-agent`` with SW-Agent's receipt and request (:func:`sw_agent_edit`: the live part edit,
               verified, aimed at the part's ``documentRef`` with the baseline observation's ``stateToken`` as
               ``expectedState``); or ``in-gate`` (:func:`in_gate_edit`: the DEV-ONLY isolated-edit probe built with
               the unchanged production entry and edited in the same gate-made part inside ONE verified isolated
               change, and the read after it observed that part at the stamp the change left). In-gate there is no
               read of the part before its edit, so the baseline is the build's own read, said as such
               (``baseline.source``), and it must be corroborated by a separate production build and read of the job
               on another part (:func:`corroborate`; their keys and plan recorded as submitted; that stage's receipts and
               observations under its own one session); every receipt of the run, each observation included, must name
               one agent session (:func:`session_proof`: one through the shim, or bare, shows no grant, so the evidence
               is incomplete, never complete); and the staged packages must be shown, worked out again from the
               record's stored hashes before and after the run (:func:`judge_staged`; a record of the earlier form,
               before-run hashes and a flag, fails closed). The edit's own calls (``--edit-log``, the entry's worker-log
               line; :func:`in_gate_edit_calls`) are checked when given and otherwise named in ``missingFacts``; they
               never stand in for the observed read after the edit.
               Anything missing makes the evidence incomplete, with the reason; nothing is filled in. A failed job's
               result carries its logs as counts only (the worker cuts it to SW-Agent's inline limit); that is named,
               never taken as a log.
``import-m0``  M0's own reference.py evidence (gear-generator/m0-evidence) as one fixture's Python evidence, when it is
               genuinely that fixture's: whole by M0's contract, written by reference.py, M0's spec the fixture's,
               M0's plan digest made again from that spec here (so this must run under the Python that ran the
               reference: M0's on Windows), that plan the fixture's to the last places, the edit the fixture's. M0
               never read the whole feature tree or the save flag: that is the evidence's declared limit
               (``provenance.notMeasured``), never filled in, and the comparison's verdict is then at best
               ``equivalent-within-limits``.
``compare``    One fixture's Python evidence against its C# evidence, and every call-log difference against an M1
               differences file. Deterministic: the report holds no clock reading, and the same inputs write the same
               bytes. Checks that cannot be made from incomplete evidence are reported as not made (``ok: null``),
               never as passed, and the verdict is then ``incomplete-evidence``. When every check that could be made
               passed and those not made are the Python evidence's declared limits (M0's), the verdict is
               ``equivalent-within-limits`` and ``ok`` stays false.
``draft-differences``  A differences file listing every call-log difference the comparison finds unexplained, each
               rule with an empty ``reason`` and ``evidence``: it is refused by ``compare`` until a person writes why
               each difference is right. Nothing is cleared by drafting it.

Contracts (all new, all M1's own: no M0 schema is reused, widened or relaxed; import-m0 reads M0's evidence and
writes M1's, recording that it came from M0 and what M0 did not measure)
---------------------------------------------------------------------------
* Evidence: ``schema`` "gear-generator/m1-part-evidence", ``schemaVersion`` 1, ``side`` "python-reference" or
  "csharp-library". M0's ``compare.py`` refuses it (its schema is "gear-generator/m0-evidence"), and this module
  refuses M0's evidence, so neither phase's file can pass as the other's.
* Differences: ``schema`` "gear-generator/m1-call-differences", ``schemaVersion`` 1, rules as M0's (see
  ``compare.py``), each optionally scoped by ``"fixtures": [name, ...]`` (absent: every fixture). An M0 differences file
  is refused.
* Report: ``schema`` "gear-generator/m1-part-comparison", ``schemaVersion`` 1.
* The C# result is the worker's (csharp/GearGenerator.Worker/Entries.cs): ``callLog`` holds the build's calls only and
  is diffed against Python's ``build`` phase; ``readLog`` holds the read-back; ``preference``, ``batch``, ``endBuild``
  and ``timing`` are the worker's own records and are held to here (the preference the same before and after and off
  inside; no batch or EndBuild problem).

The evidence file (both sides)
------------------------------
    schema, schemaVersion, side, complete, problems
    fixture       {"name", "jobSha256" (the fixture's), "traceSha256", "regenerated": whether the fixture's job was
                   made again from its spec here and found the same, "regeneration": {"made", "python", "exact",
                   "numbersDiffering", "largestRelative", "tolerance" (1e-12 relative)}}
    tool          {"name", "gearGenerator", "commit"}
    solidworks    {"revision"}
    spec          the fixture's spec (GearSpec.to_dict(), or the layout's own)
    plan          {"kind", "recipe", "opCount", "sha256": compare.plan_digest}
    expect        the fixture job's expected globals, {"degrees": {...}, "radians": {...}, "valueTolerance"}
    document      {"title", "path": "", "saved": false, "closedAfter"}
    build         {"ok", "rebuilt", "trig", "stoppedAt", "failures", "checks", "features", "dimensions", "doneCount"}
    baseline      {"measurements": M, "readErrors": {name: sentence}}         after the build, before the edit
    edit          {"global", "from", "to", "method", "operatorAttested", "rebuilt", "valueRead", "made",
                   "problems", "measurements": M, "readErrors"}                null when no edit was attempted
    callLog       {"format": 1, "complete", "problems", "untracedReached", "phases": {"build": [...], ...}}
    timings       {"buildSeconds", "readbackSeconds", "editSeconds", ...}; reported, never judged
    provenance    {"kind": "m1-reference"} or, from import-m0, {"kind": "m0-reference", "file", "m0Complete",
                   "m0Spec", "planDigestReproduced", "python", "notMeasured": ["features", "saveFlag"], "limit"}
    planEquivalence  when the plan built is not the fixture's byte for byte: {"to": the fixture's plan sha256, "same",
                   "exact", "numbersDiffering", "largestRelative", "tolerance"}; fixture.planSha256 is the fixture's
    python only:  preference, host, leftOpen, swAgent (reference.py's, unchanged)
    csharp only:  service {"build": envelope, "read": envelope, "editRead": envelope}, buildRead (the build's own read,
                  normalised), consistency [sentence, ...], documentIdentity {"documentRef", "title", "buildStamp",
                  "baseline", "afterEdit" (each {"readDocumentRef", "observations", "stamp", "stateToken", "stable",
                  "tiedBy", "order"}), "problems", "tied"}; edit.provenance {"kind": "operator-attested-hand-edit"},
                  {"kind": "sw-agent-conditional-edit", "verified", "via", "changeId", "route", "stage", …, "requested"}
                  or {"kind": "in-gate-isolated-edit", "verified", "extension", "changeLeft", "calls" (in_gate_edit_calls:
                  "ok", "source", "provenance", "calls", "problems"), …}; in-gate also baseline.source,
                  baselineCorroboration {"given", "corroborates", "plan", "requestKeys", "identity", "sessions",
                  "consistency", "measurements", "service", "problems"}, sessions and sessionProof {"ok", "sessions",
                  "notShown", "receipts": [{"what", "kind" (service, shim, bare, unattributed), "session"}]};
                  missingFacts [sentence, ...] (what is not shown and does not make the file incomplete)
    tool          also {"sources": {"gitHead", "files": {path: sha256}}, "staged": staged_record or null,
                  "stagedJudgement": judge_staged's or null}: what judged and what was staged, measured; Git HEAD only
                  beside them
    M (measurements), each present only when it was read:
      equations [{"text", "value"}], features [{"name", "type"}] (the whole tree, sub-features too),
      featureStates [{"name", "type", "code", "warning"}] (top level), featureErrors [{"name", "code", "warning"}]
      (derived: code != 0), sketches [{"name", "status"}] in the plan's order, bodies, volumeMm3, saveFlag, and on the
      C# side rebuildStatus (NeedsRebuild2; the Python session has no such read).

Privacy: everything written goes through :func:`scrub` (paths as ``compare.redact`` takes them out, Windows SIDs, and
the values of grant, token, nonce and session keys), and :func:`privacy_problems` refuses to call a file complete when
anything is left. Exit codes: 0 complete / equivalent; 1 incomplete, failed or not equivalent; 2 nothing started or a
wrong command line.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import importlib.util
import json
import math
import os
import re
import sys
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))

from gear_generator import __version__, swbuild, swcom  # noqa: E402
from gear_generator.gears import base  # noqa: E402
from gear_generator.gears.equations import split_equation  # noqa: E402
from gear_generator.jobs import parts  # noqa: E402
from gear_generator.jobs.model import JobError, check_request_key  # noqa: E402
from gear_generator.jobs.serialise import plan_from_data  # noqa: E402
from gear_generator.spec import GearSpec  # noqa: E402


def _load(name: str, file: str) -> Any:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


compare = _load("m0_compare", "compare.py")          # M0's: redact, plan_digest, the call-log diff; never changed here
reference = _load("m0_reference", "reference.py")    # M0's: the quiet-bridge, host and attach checks; never changed here

EVIDENCE_SCHEMA = "gear-generator/m1-part-evidence"
DIFFERENCES_SCHEMA = "gear-generator/m1-call-differences"
REPORT_SCHEMA = "gear-generator/m1-part-comparison"
SCHEMA_VERSION = 1
PYTHON, CSHARP = "python-reference", "csharp-library"
SIDES = (PYTHON, CSHARP)
TRACE_FORMAT, TRACE_FORMAT_VERSION = "gear-generator/m1-job-trace", 1
FIXTURES_DIR = os.path.join(REPO, "tests", "fixtures", "jobs", "m1")
FIXTURE_NAME = re.compile(r"[a-z0-9][a-z0-9_]{0,63}")

EDIT_GLOBAL = "No. of Teeth"
EDIT_STEP = 15                         # 25 -> 40, as M0
FULLY_DEFINED = 3
VALUE_TOLERANCE = 1e-6                 # swbuild.VALUE_TOLERANCE
VOLUME_TOLERANCE = 1e-6                # relative, §2.7 guard 4
ARGUMENT_TOLERANCE = compare.ARGUMENT_TOLERANCE
BUILD_WAIT = reference.BUILD_WAIT
SETTLE_SECONDS = reference.SETTLE_SECONDS
EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2

LIBRARY_EXTENSION = parts.LIBRARY_NAME                # "gear-generator": extension id and service name
ENTRY_BUILD, ENTRY_READ = "part.build", "part.read"
BUILD_PREFERENCES = ("swInputDimValOnCreate",)        # what the part.build entry declares (worker shape, manifest)
PART_ONLY_REFUSED = ("SaveAs", "NewAssembly", "AddComponent", "Fix", "Unfix", "Place", "Mate")
# The worker keeps two logs (csharp/GearGenerator.Worker/Entries.cs Decorate, as M0 kept them apart): "callLog", the
# build's calls only, which is what Python's "build" phase is diffed against, and "readLog", the revision, the user's
# preference and the read-back after EndBuild (a part.read's calls are all read-log calls). Each entry's "phase" is the
# worker's step label; it is kept as "step" and the entry filed under this file's own phase name.

MEASUREMENTS = ("equations", "features", "featureStates", "sketches", "bodies", "volumeMm3", "saveFlag")
COMPARED_MEASUREMENTS = ("equations", "features", "featureStates", "sketches", "bodies", "volumeMm3")

# How the edit was made, each recorded as what it is: a person in SolidWorks, on their word; SW-Agent's own live
# part edit, conditional on the state the baseline read observed, shown by its receipt and request (sw_agent_edit);
# or the DEV-ONLY isolated-edit probe (qualification/isolated_edit.py), which builds with the unchanged production entry
# and edits in the same gate-made part inside ONE isolated change, shown by that change's receipt (in_gate_edit).
EDIT_BY_HAND, EDIT_SW_AGENT, EDIT_IN_GATE = "by hand", "sw-agent", "in-gate"
EDIT_METHODS = (EDIT_BY_HAND, EDIT_SW_AGENT, EDIT_IN_GATE)
ISOEDIT_EXTENSION = "gear-generator-isoedit"           # IsolatedEditRules.ExtensionId (a development copy only)
ISOEDIT_ENTRY = "qualification.isolated-edit"          # IsolatedEditRules.EntryName
INGATE_SCHEMA = "gear-generator/m1-isolated-edit-ingate"   # IsolatedEditEntry.Schema
IN_GATE_METHOD = "in-gate: EquationMgr Equation(i) indexed put, read back, ForceRebuild3(false)"
# Where an in-gate evidence's baseline comes from: the in-gate part is never read by a separate job before its edit, so
# its baseline is the production build's own read (Readings.Take after EndBuild, in the change that made the part).
# That self-read is corroborated by a separate production part.build and part.read of the same job on another part
# (corroborate): the build's own read against an independent read, and that build against the in-gate one.
BASELINE_BUILD_READ = "the production part.build entry's own read, in the change that made the part"
# What a document state observation reads: one Kit read of the observed part only (ObservedQueryRuntime refuses any
# other document or none; SW-Agent's QueryJobTests use Read.FeatureTree("doc:…").Count). {ref} is the documentRef.
OBSERVE_CODE = 'Read.FeatureTree("{ref}").Count'

# Where the Python side's evidence came from: this module's reference command, or M0's reference.py evidence
# (gear-generator/m0-evidence) taken in by import-m0 when it built the fixture's plan. M0 read the top-level feature
# states (names and types, a code only for a feature in error, no warning) and never the whole tree or the save flag.
PROVENANCE_M1, PROVENANCE_M0 = "m1-reference", "m0-reference"
M0_TOOL = "probe/csharp/reference.py"
M0_NOT_MEASURED = ("features", "saveFlag")
M0_LIMIT = ("M0's reference.py read the top-level feature states only (names and types, a code only for a feature "
            "in error, no warnings), never the whole feature tree or the save flag")


# -- privacy --------------------------------------------------------------------------------------------------------

_SID = re.compile(r"S-1-5-21(?:-\d+){1,8}")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
SECRET_KEYS = frozenset({"grant", "ownertoken", "token", "nonce", "planhash", "sessionid", "secret", "password"})
SCRUBBED = "<scrubbed>"


def scrub(value: Any) -> Any:
    """``value`` with every path redacted (``compare.redact``), every Windows account SID and e-mail address taken
    out, and the value of every key that names a secret (a grant, a token, a nonce) replaced."""
    def inner(v: Any) -> Any:
        if isinstance(v, str):
            return _EMAIL.sub("<email>", _SID.sub("<sid>", v))
        if isinstance(v, list):
            return [inner(x) for x in v]
        if isinstance(v, dict):
            return {k: (SCRUBBED if isinstance(k, str) and k.lower() in SECRET_KEYS and v[k] not in (None, "")
                        else inner(x)) for k, x in v.items()}
        return v
    return inner(compare.redact(value))


def privacy_problems(value: Any) -> List[str]:
    """What :func:`scrub` would still have to take out of ``value``: written-out paths, SIDs, e-mail addresses."""
    out = [f"a path is written out at {where}" for where in compare.unredacted_paths(value)[:5]]

    def walk(v: Any, where: str) -> None:
        if isinstance(v, str):
            if _SID.search(v):
                out.append(f"a Windows SID is written out at {where}")
            if _EMAIL.search(v):
                out.append(f"an e-mail address is written out at {where}")
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, f"{where}[{i}]")
        elif isinstance(v, dict):
            for k, x in v.items():
                if isinstance(k, str) and k.lower() in SECRET_KEYS and x not in (None, "", SCRUBBED):
                    out.append(f"a secret is written out at {where}.{k}")
                else:
                    walk(x, f"{where}.{k}")
    walk(value, "$")
    return out


def write_new(path: str, data: Dict[str, Any], verbatim: bool = False) -> None:
    """Write ``data`` as JSON to a file that must not exist yet (never over a file): scrubbed, unless ``verbatim``
    (a job or a request to send, which must reach SW-Agent exactly as made and holds nothing personal)."""
    text = json.dumps(data if verbatim else scrub(data), indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    with open(path, "x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _new_path(folder: str, prefix: str, fixture: str, revision: str) -> str:
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    revision = re.sub(r"[^0-9A-Za-z.]+", "_", str(revision)) or "unknown"
    return os.path.join(folder, f"{prefix}-{fixture}-{stamp}-p{os.getpid()}-{uuid.uuid4().hex[:8]}-sw{revision}.json")


# -- JSON -----------------------------------------------------------------------------------------------------------


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def _strict_pairs(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"the key {key!r} appears twice")
        out[key] = value
    return out


def loads(text: str) -> Any:
    return json.loads(text, parse_constant=_no_constant, object_pairs_hook=_strict_pairs)


def load_file(path: str) -> Tuple[Any, str]:
    """A JSON file (UTF-8, a BOM allowed) and the sha256 of its bytes."""
    with open(path, "rb") as handle:
        raw = handle.read()
    return loads(raw.decode("utf-8-sig")), hashlib.sha256(raw).hexdigest()


def canonical_sha256(data: Any) -> str:
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _close(a: float, b: float, tolerance: float) -> bool:
    return abs(a - b) <= tolerance * max(1.0, abs(a), abs(b))


# -- the fixtures ---------------------------------------------------------------------------------------------------


class FixtureError(ValueError):
    """A fixture that cannot be qualified as it stands: missing, malformed, drifted from its generator, or not a part."""


@dataclass(frozen=True)
class Fixture:
    name: str
    trace: Dict[str, Any]
    job: Dict[str, Any]
    job_sha256: str
    trace_sha256: str
    plan: base.BuildPlan
    spec: Optional[GearSpec]
    spec_data: Any
    regenerated: bool
    regeneration: Dict[str, Any]

    @property
    def sketches(self) -> List[str]:
        return [op.name for op in self.plan.ops if isinstance(op, base.CloseSketch)]

    @property
    def expect(self) -> Dict[str, Any]:
        e = self.job["expect"]
        return {"degrees": dict(e["globals"]["degrees"]), "radians": dict(e["globals"]["radians"]),
                "valueTolerance": e["valueTolerance"]}

    def summary(self) -> Dict[str, Any]:
        return {"name": self.name, "jobSha256": self.job_sha256, "traceSha256": self.trace_sha256,
                "planSha256": compare.plan_digest(self.plan.ops),
                "regenerated": self.regenerated, "regeneration": dict(self.regeneration)}

    def plan_record(self) -> Dict[str, Any]:
        return {"kind": self.plan.kind, "recipe": self.plan.recipe, "opCount": len(self.plan.ops),
                "sha256": compare.plan_digest(self.plan.ops)}


def fixture_names(folder: str = FIXTURES_DIR) -> List[str]:
    """Every fixture in ``folder``: its ``index.json``'s list when there is one, else every ``*.trace.json``."""
    index = os.path.join(folder, "index.json")
    if os.path.isfile(index):
        data, _ = load_file(index)
        listed = data.get("fixtures") if isinstance(data, dict) else None
        names = [item.get("name") if isinstance(item, dict) else item for item in (listed or [])]
        if names and all(isinstance(n, str) for n in names):
            return list(names)
    if not os.path.isdir(folder):
        return []
    return sorted(f[:-len(".trace.json")] for f in os.listdir(folder) if f.endswith(".trace.json"))


def _gear_spec(data: Any) -> Optional[GearSpec]:
    """The GearSpec ``data`` is the record of, or None when it is not one (a layout's shafts). The fixtures write a
    gear's as ``{"gear": GearSpec.to_dict()}`` and a layout's as ``{"layoutShafts": [...]}``."""
    if isinstance(data, dict) and set(data) == {"gear"}:
        data = data["gear"]
    if not isinstance(data, dict) or not isinstance(data.get("kind"), str):
        return None
    try:
        spec = GearSpec.from_dict(data)
    except (TypeError, ValueError):
        return None
    return spec if spec.to_dict() == {k: str(v) for k, v in data.items()} else None


REGENERATION_TOLERANCE = 1e-12          # relative: the last places, where two Pythons' maths libraries differ
_NUMBER_TOKEN = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?")


def same_job(a: Any, b: Any, tolerance: float = REGENERATION_TOLERANCE) -> Tuple[bool, int, float]:
    """Whether two jobs are the same, numbers within ``tolerance`` relative (a number written inside a text, as in an
    expression, is compared as a number; the rest of every text exactly): ``(same, numbers that differ at all, the
    largest relative difference)``. Windows' Python and WSL's work some plan values out a unit in the last place apart
    (measured 2026-12-01: Python 3.13 on Windows against 3.14 on WSL, on the bevel's virtual radii and a dimension's
    placement), so a job made again on another machine is the same job when only that differs."""
    count, worst = 0, 0.0

    def number(x: float, y: float) -> bool:
        nonlocal count, worst
        if x == y:
            return True
        count += 1
        off = abs(x - y) / max(abs(x), abs(y), 1e-300)
        worst = max(worst, off)
        return off <= tolerance

    def walk(x: Any, y: Any) -> bool:
        if isinstance(x, bool) or isinstance(y, bool):
            return x is y
        if isinstance(x, (int, float)) and isinstance(y, (int, float)):
            return number(float(x), float(y))
        if isinstance(x, str) and isinstance(y, str):
            if x == y:
                return True
            if _NUMBER_TOKEN.split(x) != _NUMBER_TOKEN.split(y):
                return False
            xs, ys = _NUMBER_TOKEN.findall(x), _NUMBER_TOKEN.findall(y)
            return len(xs) == len(ys) and all(number(float(p), float(q)) for p, q in zip(xs, ys))
        if isinstance(x, list) and isinstance(y, list):
            return len(x) == len(y) and all([walk(p, q) for p, q in zip(x, y)])
        if isinstance(x, dict) and isinstance(y, dict):
            return list(x) == list(y) and all([walk(x[k], y[k]) for k in x])
        return x == y
    same = walk(a, b)
    return same, count, worst


def check_part_plan(plan: base.BuildPlan) -> List[str]:
    """Why ``plan`` cannot be a part job's plan: it must make one new part from the default template, never save,
    never touch an assembly, and pass its own check."""
    problems: List[str] = []
    if not plan.ops or not isinstance(plan.ops[0], base.NewPart) or plan.ops[0].template:
        problems.append("The plan does not start by making a new part from the default template.")
    for index, op in enumerate(plan.ops):
        if type(op).__name__ in PART_ONLY_REFUSED:
            problems.append(f"Step {index} is a {type(op).__name__}, which a part job never holds.")
        if index and isinstance(op, base.NewPart):
            problems.append(f"Step {index} is a second NewPart.")
    problems.extend(plan.check())
    return problems


def load_fixture(name: str, folder: str = FIXTURES_DIR) -> Fixture:
    """One M1 fixture, held to its own record: the trace's format, the job's digest, a part-only sound plan, and (for
    a gear) the job made again from the spec here the same as the one on disk (:func:`same_job`; how close is
    recorded). The job on disk is what both sides build, whatever this machine would make: the C# job is that job under
    another request key, and the Python reference builds that job's plan."""
    if not isinstance(name, str) or not FIXTURE_NAME.fullmatch(name):
        raise FixtureError(f"{name!r} is not a fixture name (lower-case letters, digits and '_').")
    trace_path = os.path.join(folder, f"{name}.trace.json")
    if not os.path.isfile(trace_path):
        raise FixtureError(f"There is no fixture {name!r}: {name}.trace.json is not in the fixtures folder.")
    try:
        trace, trace_sha = load_file(trace_path)
    except (OSError, ValueError) as exc:
        raise FixtureError(f"{name}.trace.json cannot be read as JSON: {exc}") from exc
    if not isinstance(trace, dict) or trace.get("format") != TRACE_FORMAT \
            or trace.get("formatVersion") != TRACE_FORMAT_VERSION:
        raise FixtureError(f"{name}.trace.json is not {TRACE_FORMAT} version {TRACE_FORMAT_VERSION}.")
    if trace.get("name") != name:
        raise FixtureError(f"{name}.trace.json names itself {trace.get('name')!r}.")
    job_file = trace.get("job")
    if job_file != f"{name}.job.json":
        raise FixtureError(f"{name}.trace.json names the job {job_file!r}, not {name}.job.json.")
    try:
        job, _ = load_file(os.path.join(folder, job_file))
    except (OSError, ValueError) as exc:
        raise FixtureError(f"{job_file} cannot be read as JSON: {exc}") from exc
    digest = canonical_sha256(job)
    if trace.get("jobSha256") != digest:
        raise FixtureError(f"{job_file} is not the job its trace was made for (jobSha256 differs): regenerate the "
                           "fixtures.")
    if not isinstance(job, dict) or job.get("schema") != 1 or job.get("job") != ENTRY_BUILD:
        raise FixtureError(f"{job_file} is not a schema 1 part.build job.")
    if job.get("library") != {"name": parts.LIBRARY_NAME, "minVersion": parts.MIN_LIBRARY_VERSION}:
        raise FixtureError(f"{job_file} does not name the library {parts.LIBRARY_NAME} {parts.MIN_LIBRARY_VERSION}.")
    for key, empty in (("senses", {}), ("frames", {}), ("locators", [])):
        if job.get(key) != empty:
            raise FixtureError(f"{job_file}'s {key} is not empty, which a part job's is.")
    try:
        plan = plan_from_data(job.get("plan"))
    except JobError as exc:
        raise FixtureError(f"{job_file}'s plan cannot be read: {exc}") from exc
    problems = check_part_plan(plan)
    if problems:
        raise FixtureError(f"{job_file}'s plan is not a sound part plan: " + " ".join(problems))
    spec_data = trace.get("spec")
    spec = _gear_spec(spec_data)
    regenerated = False
    regeneration: Dict[str, Any] = {"made": False, "python": sys.version.split()[0]}
    if spec is not None:
        try:
            again = loads(parts.part_build_job(spec, job["requestKey"]))
        except JobError as exc:
            raise FixtureError(f"{name}'s spec no longer makes a job: {exc}") from exc
        same, differing, worst = same_job(job, again)
        if not same:
            raise FixtureError(f"{name}'s spec makes a different job today than {job_file} holds: the fixture has "
                               "drifted from the generator; regenerate it before qualifying.")
        regenerated = True
        regeneration.update(made=True, exact=again == job, numbersDiffering=differing, largestRelative=worst,
                            tolerance=REGENERATION_TOLERANCE)
    if trace.get("kind") not in (None, plan.kind) or trace.get("recipe") not in (None, plan.recipe):
        raise FixtureError(f"{name}.trace.json's kind or recipe is not its plan's.")
    return Fixture(name=name, trace=trace, job=job, job_sha256=digest, trace_sha256=trace_sha, plan=plan, spec=spec,
                   spec_data=spec_data, regenerated=regenerated, regeneration=regeneration)


def edit_target(fixture: Fixture, global_name: Optional[str] = None, to: Optional[str] = None) -> Dict[str, str]:
    """The global the edit sets and the text it sets it to: by default "No. of Teeth", from the plan's own text to
    that number plus 15. Raises :class:`FixtureError` when the plan has no such global or no default can be made."""
    name = global_name or EDIT_GLOBAL
    adds = [op for op in fixture.plan.ops if isinstance(op, base.AddGlobal) and op.name == name]
    if len(adds) != 1:
        raise FixtureError(f"{fixture.name}'s plan has {len(adds)} global(s) named {name!r}; the edit needs exactly one "
                           "(name another with --edit-global, or run with --no-edit).")
    start = adds[0].expression.strip()
    if to is None:
        if not re.fullmatch(r"\d+", start):
            raise FixtureError(f"{name!r} starts as {start!r}, which is not a whole number: give --edit-to.")
        to = str(int(start) + EDIT_STEP)
    to = str(to).strip()
    if not to or to == start:
        raise FixtureError(f"The edit must change {name!r} from {start!r} to another value.")
    return {"global": name, "from": start, "to": to}


# -- measurements ---------------------------------------------------------------------------------------------------


def _said(exc: BaseException) -> str:
    return compare.redact(swcom._as_sentence(exc))  # noqa: SLF001


def _derive_errors(states: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{"name": s["name"], "code": s["code"], "warning": s["warning"]} for s in states if s["code"] != 0]


def _ordered_sketches(statuses: Dict[str, Any], planned: Sequence[str]) -> List[Dict[str, Any]]:
    out = [{"name": n, "status": statuses[n]} for n in planned if n in statuses]
    out += [{"name": n, "status": statuses[n]} for n in sorted(statuses) if n not in planned]
    return out


def measure_python(session: Any, sketches: Sequence[str]) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """Every measurement of the build document, each read on its own: one that raises is named in the errors with its
    sentence and the rest are still read. Nothing here changes the document."""
    values: Dict[str, Any] = {}
    errors: Dict[str, str] = {}

    def read(name: str, how: Callable[[], Any]) -> None:
        try:
            values[name] = how()
        except Exception as exc:  # noqa: BLE001 - one measurement's failure must not cost the others
            errors[name] = _said(exc)

    read("equations", lambda: [{"text": str(t), "value": float(v)} for t, v in session.equations()])
    read("features", lambda: [{"name": f.name, "type": f.type_name} for f in session.features()])
    read("featureStates", lambda: [{"name": s.name, "type": s.type_name, "code": int(s.code),
                                    "warning": bool(getattr(s, "warning", False))} for s in session.feature_states()])
    statuses: Dict[str, Any] = {}
    for name in sketches:
        try:
            statuses[name] = int(session.sketch_status(name))
        except Exception as exc:  # noqa: BLE001
            errors[f"sketch {name}"] = _said(exc)
    values["sketches"] = _ordered_sketches(statuses, sketches)
    read("bodies", lambda: int(session.solid_body_count()))
    read("volumeMm3", lambda: float(session.volume_mm3()))
    read("saveFlag", lambda: bool(session.has_unsaved_changes()))
    if "featureStates" in values:
        values["featureErrors"] = _derive_errors(values["featureStates"])
    return values, errors


def measure_csharp(read: Any, sketches: Sequence[str]) -> Tuple[Dict[str, Any], List[str]]:
    """A job result's ``read`` in the same shape as :func:`measure_python`'s; what does not have its documented shape
    is left out and named."""
    values: Dict[str, Any] = {}
    bad: List[str] = []
    if not isinstance(read, dict):
        return values, ["the result holds no read"]

    def take(key: str, ok: Callable[[Any], bool], shape: Callable[[Any], Any]) -> None:
        if key not in read:
            return
        if ok(read[key]):
            values[key] = shape(read[key])
        else:
            bad.append(f"read.{key} is not in its documented shape")

    def rows(n: int, kinds: Sequence[Callable[[Any], bool]]) -> Callable[[Any], bool]:
        return lambda v: isinstance(v, list) and all(isinstance(r, list) and len(r) == n and
                                                     all(k(x) for k, x in zip(kinds, r)) for r in v)

    is_str = lambda v: isinstance(v, str)  # noqa: E731
    take("equations", rows(2, (is_str, _number)), lambda v: [{"text": t, "value": float(x)} for t, x in v])
    take("features", rows(2, (is_str, is_str)), lambda v: [{"name": n, "type": t} for n, t in v])
    take("featureStates", rows(4, (is_str, is_str, _int, lambda w: isinstance(w, bool))),
         lambda v: [{"name": n, "type": t, "code": c, "warning": w} for n, t, c, w in v])
    take("sketches", lambda v: isinstance(v, dict) and all(isinstance(k, str) and _int(s) for k, s in v.items()),
         lambda v: _ordered_sketches(v, sketches))
    take("bodies", _int, int)
    take("volumeMm3", _number, float)
    take("saveFlag", lambda v: isinstance(v, bool), bool)
    take("rebuildStatus", _int, int)
    if "featureStates" in values:
        values["featureErrors"] = _derive_errors(values["featureStates"])
    return values, bad


def value_of(equations: Optional[Sequence[Dict[str, Any]]], name: str) -> Optional[float]:
    for row in equations or ():
        try:
            left, _ = split_equation(row["text"])
        except ValueError:
            continue
        if left == name:
            return float(row["value"])
    return None


def measurement_problems(m: Dict[str, Any], errors: Dict[str, Any], sketches: Sequence[str], what: str,
                         not_measured: Sequence[str] = ()) -> List[str]:
    """What is missing from one set of measurements; the values themselves are judged by the comparison.
    ``not_measured`` are the measurements the evidence's provenance declares it never took (M0's)."""
    out = [f"{what}: {key} was not read" + (f" ({errors[key]})" if key in errors else "")
           for key in MEASUREMENTS if key not in m and key not in not_measured]
    have = {s["name"] for s in m.get("sketches", [])}
    out += [f"{what}: sketch {n} was not read" + (f" ({errors.get('sketch ' + n)})" if f"sketch {n}" in errors else "")
            for n in sketches if n not in have]
    return out


# -- the Python reference, live -------------------------------------------------------------------------------------


class UntracedWatch:
    """Each member that reaches COM outside the call log (``swcom.CALL_LOG_UNTRACED``), wrapped once on the session:
    reaching one names it in the call log that is current then. Each member still does exactly what it did."""

    def __init__(self, session: Any) -> None:
        self.log: Optional[swcom.CallLog] = None
        for name in swcom.CALL_LOG_UNTRACED:
            original = getattr(session, name, None)
            if original is None:
                continue

            def flagged(*args: Any, _original: Callable[..., Any] = original, _name: str = name, **kw: Any) -> Any:
                if self.log is not None and _name not in self.log.untraced_reached:
                    self.log.untraced_reached.append(_name)
                return _original(*args, **kw)
            setattr(session, name, flagged)


def run_fixture(session: Any, fixture: Fixture, edit: Optional[Dict[str, str]], log: swcom.CallLog,
                close: bool = False, clock: Callable[[], float] = time.perf_counter,
                watch: Optional[UntracedWatch] = None) -> Dict[str, Any]:
    """One fixture's build, reads and edit on the worker's thread, with the host read before and after.

    Refused (``refused``, nothing made) unless the session has no document open. Once the build has started, nothing
    raised ends the job: each step's failure is a problem, the baseline is read whatever the edit does, and the host is
    read after whatever happened."""
    problems: List[str] = []
    out: Dict[str, Any] = {"problems": problems}
    with log.paused():
        before = reference.snapshot_host(session)
    if before:
        out["refused"] = reference.not_empty(len(before), getattr(session, "pid", "?"))
        return out
    with log.paused():
        try:
            out["preferenceBefore"] = reference.dimension_dialog_toggle(session)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"The dimension dialog preference could not be read before the build: {_said(exc)}")
    (watch or UntracedWatch(session)).log = log

    result: Any = None
    log.phase = "build"
    started = clock()
    try:
        result = swbuild.build(session, fixture.plan)
    except Exception as exc:  # noqa: BLE001 - kept as a problem; the host is still read after
        problems.append(f"The build raised before it handed back a result: {_said(exc)}")
    finally:
        out["buildSeconds"] = clock() - started
        log.phase = ""
    out["result"] = result

    title, path = "", None
    if result is not None and result.document:
        with log.paused():
            try:
                title, path = session.document_title(), session.document_path()
            except Exception as exc:  # noqa: BLE001
                problems.append(f"The build document's title or path could not be read: {_said(exc)}")
    ours = bool(result is not None and result.document) and title == result.document and path == "" \
        and all(t != title for t, _, _ in before)
    out["title"] = title if ours else ""
    if not ours:
        problems.append("The build document is not a new, untitled part this run made, so nothing was read or "
                        "edited in it.")
    clean = result is not None and result.ok and result.rebuilt
    if result is not None and not clean:
        problems.append("The build did not run clean to the end: " + "; ".join(f"{w}: {s}" for w, s in result.failures)
                        + ("" if result.rebuilt else " (it did not rebuild)"))
    if ours:
        log.phase = "readback"
        started = clock()
        out["baseline"], out["baselineErrors"] = measure_python(session, fixture.sketches)
        out["readbackSeconds"] = clock() - started
        log.phase = ""
        if edit is not None and clean:
            record: Dict[str, Any] = {**edit, "method": "api: Session.set_global_variable (put Equation(i)), then "
                                      "Session.rebuild", "operatorAttested": None, "made": False, "rebuilt": None,
                                      "problems": []}
            log.phase = "edit"
            started = clock()
            try:
                session.set_global_variable(edit["global"], edit["to"])
                record["made"] = True
                record["rebuilt"] = bool(session.rebuild())
            except Exception as exc:  # noqa: BLE001 - the after-edit reads still run
                record["problems"].append(f"The edit stopped: {_said(exc)}")
            log.phase = "editread"
            record["measurements"], record["readErrors"] = measure_python(session, fixture.sketches)
            record["valueRead"] = value_of(record["measurements"].get("equations"), edit["global"])
            out["editSeconds"] = clock() - started
            log.phase = ""
            out["edit"] = record
        elif edit is not None:
            problems.append("The edit was not made, because the build did not run clean.")

    closed = False
    after = None
    with log.paused():
        if close and ours:
            try:
                if session.document_title() == title and session.document_path() == "":
                    session.close_document(title)
                    closed = True
                else:
                    problems.append("The build document was no longer the untitled part this run made, so it was "
                                    "not closed.")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"Closing the new part stopped: {_said(exc)}")
        try:
            out["preferenceAfter"] = reference.dimension_dialog_toggle(session)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"The dimension dialog preference could not be read after the run: {_said(exc)}")
        try:
            after = reference.snapshot_host(session)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"The open documents could not be read after the run: {_said(exc)}")
    out["closed"] = closed
    if after is not None:
        out["host"] = reference.judge_host(before, after, title if ours else "", closed)
        out["leftOpen"] = left = reference.left_open(before, after, title if ours else "")
        out["openAfter"] = len(after)
        if left:
            problems.append(f"The run left {len(left)} new untitled document(s) open that it did not identify as its "
                            f"build document ({', '.join(left)}); each is unsaved and was not closed.")
    return out


def _build_record(result: Any) -> Optional[Dict[str, Any]]:
    if result is None:
        return None
    return {"ok": result.ok, "rebuilt": result.rebuilt, "trig": result.trig, "stoppedAt": result.stopped_at,
            "failures": [[w, s] for w, s in result.failures], "checks": list(result.checks),
            "features": list(result.features), "dimensions": dict(result.dimensions), "doneCount": len(result.done)}


def _skeleton(side: str, fixture: Fixture, revision: str) -> Dict[str, Any]:
    return {"schema": EVIDENCE_SCHEMA, "schemaVersion": SCHEMA_VERSION, "side": side, "complete": False,
            "problems": [], "createdAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "fixture": fixture.summary(),
            "tool": {"name": "probe/csharp/parts_qualification.py", "gearGenerator": __version__,
                     "commit": reference._git_head()},  # noqa: SLF001
            "solidworks": {"revision": revision}, "spec": fixture.spec_data, "plan": fixture.plan_record(),
            "expect": fixture.expect}


def python_evidence(fixture: Fixture, revision: str, job: Dict[str, Any], log: Optional[swcom.CallLog],
                    agent: Dict[str, Any], edit: Optional[Dict[str, str]],
                    extra_problems: Sequence[str] = ()) -> Dict[str, Any]:
    """The Python side's evidence for one fixture, with ``complete`` and ``problems`` worked out from what is there."""
    data = _skeleton(PYTHON, fixture, revision)
    problems = list(extra_problems) + list(job.get("problems", []))
    result = job.get("result")
    phases: Dict[str, List[Dict[str, Any]]] = {"build": [], "readback": [], "edit": [], "editread": []}
    for entry in (log.entries if log is not None else []):
        phases.setdefault(entry.get("phase") or "outside", []).append(entry)
    data.update({
        "document": {"title": job.get("title", ""), "path": "", "saved": bool(result is not None and result.saved),
                     "closedAfter": job.get("closed", False)},
        "build": _build_record(result),
        "baseline": None if "baseline" not in job else {"measurements": job["baseline"],
                                                        "readErrors": job.get("baselineErrors", {})},
        "edit": job.get("edit"),
        "callLog": {"format": swcom.CALL_LOG_FORMAT, "complete": bool(log is not None and log.complete),
                    "problems": list(log.problems) if log is not None else ["no call log was kept"],
                    "untracedReached": list(log.untraced_reached) if log is not None else [], "phases": phases},
        "timings": {k: job.get(k) for k in ("buildSeconds", "readbackSeconds", "editSeconds")},
        "preference": {"inputDimValOnCreate": {"before": job.get("preferenceBefore"),
                                               "after": job.get("preferenceAfter")}},
        "host": job.get("host"), "leftOpen": job.get("leftOpen"), "swAgent": agent,
        "provenance": {"kind": PROVENANCE_M1},
    })
    if phases.get("outside"):
        problems.append(f"{len(phases['outside'])} call(s) were logged outside the build, readback and edit")
    if edit is None:
        problems.append("No edit was asked for (--no-edit), so the edit half of the qualification is missing.")
    data["problems"] = problems
    finish(data, PYTHON, fixture.sketches)
    return data


def _plan_rows(plan: base.BuildPlan) -> List[Dict[str, Any]]:
    """The plan as compare.plan_digest hashes it (each op's class name and fields, every SaveAs left out)."""
    return loads(json.dumps([{"op": type(op).__name__, **base.op_fields(op)} for op in plan.ops
                             if not isinstance(op, base.SaveAs)]))


def _m0_measurements(source: Dict[str, Any]) -> Dict[str, Any]:
    """M0's reads in this module's shape, nothing added: its "features" were the top-level feature states (names and
    types) and its "featureErrors" the codes of those in error, so each state's code is its error's code or 0, and
    its warning, which M0 never read, is null. The whole tree and the save flag are left out (M0_NOT_MEASURED)."""
    codes = {e["name"]: int(e["code"]) for e in source.get("featureErrors") or [] if isinstance(e, dict)}
    states = [{"name": f["name"], "type": f["type"], "code": codes.get(f["name"], 0), "warning": None}
              for f in source.get("features") or [] if isinstance(f, dict)]
    out: Dict[str, Any] = {"equations": [{"text": r["text"], "value": float(r["value"])}
                                         for r in source.get("equations") or [] if isinstance(r, dict)],
                           "featureStates": states,
                           "sketches": [dict(s) for s in source.get("sketches") or [] if isinstance(s, dict)]}
    for key in ("bodies", "volumeMm3"):
        if key in source and source[key] is not None:
            out[key] = source[key]
    out["featureErrors"] = _derive_errors(states)
    return out


def import_m0(m0: Any, fixture: Fixture, source_sha256: str) -> Dict[str, Any]:
    """M0's reference.py evidence (gear-generator/m0-evidence, python-reference) as this fixture's Python evidence,
    when it is genuinely that: whole by M0's own contract, written by reference.py, its plan made again here from its
    spec with M0's very digest (so this Python works the plan out as M0's did: run this under the Python that ran
    the reference), that plan the fixture's own to the last places (:func:`same_job`), and its tooth edit the
    fixture's default edit. What M0 never read (M0_NOT_MEASURED) is declared as the evidence's limit and never
    filled in; anything else that does not hold is a problem and the evidence is incomplete."""
    problems: List[str] = []
    m0 = m0 if isinstance(m0, dict) else {}
    if m0.get("schema") != compare.EVIDENCE_SCHEMA or m0.get("side") != compare.PYTHON:
        problems.append(f"the file is not M0's Python reference evidence ({compare.EVIDENCE_SCHEMA}, "
                        f"{compare.PYTHON})")
    if (m0.get("tool") or {}).get("name") != M0_TOOL:
        problems.append(f"the file was not written by {M0_TOOL}")
    own = compare.evidence_problems(m0, compare.PYTHON) if m0 else ["it is empty"]
    if own:
        problems.append("M0's evidence is not whole by its own contract: " + "; ".join(own[:5]))
    reproduced, same, differing, worst = False, False, None, None
    digest = ""
    try:
        spec = GearSpec.from_dict(m0.get("spec") or {})
        plan = reference.reference_plan(spec)
        digest = compare.plan_digest(plan.ops)
        reproduced = digest == (m0.get("plan") or {}).get("sha256")
        same, differing, worst = same_job(_plan_rows(plan), _plan_rows(fixture.plan))
    except (TypeError, ValueError, KeyError) as exc:
        problems.append(f"M0's spec does not make a reference plan here: {exc}")
    python = sys.version.split()[0]
    if digest and not reproduced:
        problems.append(f"M0's plan digest {str((m0.get('plan') or {}).get('sha256'))[:12]} is not what Python "
                        f"{python} makes of its spec ({digest[:12]}): import it under the Python that ran the "
                        "reference, so that what M0 built is known")
    if digest and not same:
        problems.append("M0's plan is not the fixture's plan, even to the last places")
    try:
        target = edit_target(fixture)
    except FixtureError as exc:
        target = None
        problems.append(str(exc))
    teeth = m0.get("teethEdit") if isinstance(m0.get("teethEdit"), dict) else None
    if teeth is None:
        problems.append("M0's evidence holds no edit")
    elif target is not None and [str(teeth.get(k)) for k in ("global", "from", "to")] != \
            [target[k] for k in ("global", "from", "to")]:
        problems.append(f"M0's edit ({teeth.get('global')} {teeth.get('from')} -> {teeth.get('to')}) is not the "
                        f"fixture's ({target['global']} {target['from']} -> {target['to']})")
    # The spec recorded is the fixture's: M0's must be it but for a recipe M0 left to the default the plan chose.
    mine = fixture.spec.to_dict() if fixture.spec is not None else None
    theirs = m0.get("spec") if isinstance(m0.get("spec"), dict) else {}
    if mine is None or {k: v for k, v in theirs.items() if k != "recipe"} != \
            {k: v for k, v in mine.items() if k != "recipe"} or theirs.get("recipe") not in ("", mine.get("recipe")):
        problems.append("M0's spec is not the fixture's spec")
    for where, src in (("the baseline", m0), ("after the edit", teeth or {})):
        strays = [e.get("name") for e in src.get("featureErrors") or [] if isinstance(e, dict)
                  and e.get("name") not in {f.get("name") for f in src.get("features") or [] if isinstance(f, dict)}]
        if strays:
            problems.append(f"{where}: M0's featureErrors name features its feature states do not hold: {strays}")

    revision = str((m0.get("solidworks") or {}).get("revision") or "unknown")
    data = _skeleton(PYTHON, fixture, revision)
    data.update({
        "createdAt": m0.get("createdAt"), "tool": m0.get("tool"),
        "importedBy": {"name": "probe/csharp/parts_qualification.py import-m0", "gearGenerator": __version__,
                       "python": python},
        "provenance": {"kind": PROVENANCE_M0, "file": {"sha256": source_sha256, "schema": m0.get("schema"),
                                                      "schemaVersion": m0.get("schemaVersion")},
                       "m0Complete": not own and m0.get("complete") is True, "m0Spec": m0.get("spec"),
                       "planDigestReproduced": reproduced, "python": python,
                       "notMeasured": list(M0_NOT_MEASURED), "limit": M0_LIMIT},
        "plan": m0.get("plan"),
        "planEquivalence": {"to": compare.plan_digest(fixture.plan.ops), "same": same, "exact": digest ==
                            compare.plan_digest(fixture.plan.ops), "numbersDiffering": differing,
                            "largestRelative": worst, "tolerance": REGENERATION_TOLERANCE},
        "document": m0.get("document"), "build": m0.get("build"),
        "baseline": {"measurements": _m0_measurements(m0), "readErrors": {}},
        "edit": None if teeth is None else {
            "global": str(teeth.get("global")), "from": str(teeth.get("from")), "to": str(teeth.get("to")),
            "method": teeth.get("method"), "operatorAttested": None, "provenance": {"kind": "api", "by": M0_TOOL},
            "made": _number(teeth.get("valueRead")) and _close(teeth["valueRead"], _as_float(str(teeth.get("to"))),
                                                                VALUE_TOLERANCE),
            "rebuilt": teeth.get("rebuilt"), "valueRead": teeth.get("valueRead"), "problems": [],
            "measurements": _m0_measurements(teeth), "readErrors": {}},
        "callLog": m0.get("callLog"), "timings": m0.get("timings"), "preference": m0.get("preference"),
        "host": m0.get("host"), "leftOpen": m0.get("leftOpen"), "swAgent": m0.get("swAgent"),
    })
    data["problems"] = problems
    finish(data, PYTHON, fixture.sketches)
    return data


def finish(data: Dict[str, Any], side: str, sketches: Sequence[str]) -> None:
    """Add every problem :func:`evidence_problems` finds to ``data``'s own, and set ``complete`` from them."""
    data["complete"] = True
    problems = data["problems"]
    for p in evidence_problems(scrub(dict(data, problems=[])), side, sketches):
        if p not in problems:
            problems.append(p)
    data["complete"] = not problems


def evidence_problems(data: Any, side: str, sketches: Optional[Sequence[str]] = None) -> List[str]:
    """Everything missing, partial or wrong in one M1 evidence file, as short sentences; empty when it is whole. The
    values are not judged here (that is the comparison's), except what makes a file not evidence at all."""
    if not isinstance(data, dict):
        return ["the evidence is not a JSON object"]
    p: List[str] = []

    def need(ok: bool, what: str) -> None:
        if not ok:
            p.append(what)

    need(data.get("schema") == EVIDENCE_SCHEMA and data.get("schemaVersion") == SCHEMA_VERSION
         and _int(data.get("schemaVersion")), f"schema is not {EVIDENCE_SCHEMA} version {SCHEMA_VERSION}")
    need(data.get("side") == side, f"side is {data.get('side')!r}, not {side!r}")
    need(data.get("complete") is True, "the writer marked it incomplete" +
         (f": {'; '.join(map(str, data.get('problems') or []))}" if data.get("problems") else ""))
    need(data.get("problems") == [], "problems is not an empty list")
    fixture = data.get("fixture")
    need(isinstance(fixture, dict) and isinstance(fixture.get("name"), str) and bool(fixture.get("name"))
         and isinstance(fixture.get("jobSha256"), str), "fixture {name, jobSha256} is missing")
    sw = data.get("solidworks")
    need(isinstance(sw, dict) and isinstance(sw.get("revision"), str) and bool(sw.get("revision"))
         and sw.get("revision") != "unknown", "solidworks.revision is missing")
    plan = data.get("plan")
    need(isinstance(plan, dict) and isinstance(plan.get("sha256"), str)
         and re.fullmatch(r"[0-9a-f]{64}", plan.get("sha256", "")) is not None, "plan.sha256 is missing")
    doc = data.get("document")
    need(isinstance(doc, dict) and isinstance(doc.get("title"), str) and bool(doc.get("title")),
         "document.title is missing")
    need(isinstance(doc, dict) and doc.get("path") == "" and doc.get("saved") is False,
         "document is not a new part left unsaved (path \"\", saved false)")
    build = data.get("build")
    need(isinstance(build, dict) and build.get("ok") is True and build.get("rebuilt") is True
         and build.get("failures") == [] and build.get("stoppedAt") == "",
         "build did not run to the end clean (ok, rebuilt, no failures, not stopped)")
    need(isinstance(build, dict) and build.get("trig") in ("degrees", "radians"), "build.trig is missing")
    if sketches is None:
        sketches = [s["name"] for s in ((data.get("baseline") or {}).get("measurements") or {}).get("sketches", [])
                    if isinstance(s, dict)]
    provenance = data.get("provenance") if isinstance(data.get("provenance"), dict) else {}
    kind = provenance.get("kind", PROVENANCE_M1)
    not_measured: Tuple[str, ...] = ()
    if side == PYTHON and kind == PROVENANCE_M0:
        need(provenance.get("notMeasured") == list(M0_NOT_MEASURED),
             f"provenance.notMeasured is not M0's {list(M0_NOT_MEASURED)}")
        need(provenance.get("m0Complete") is True, "M0's evidence was not whole by its own contract")
        need(provenance.get("planDigestReproduced") is True,
             "M0's plan digest was not reproduced from its spec, so what M0 built is not known")
        equivalence = data.get("planEquivalence")
        need(isinstance(equivalence, dict) and equivalence.get("same") is True
             and equivalence.get("to") == ((data.get("fixture") or {}).get("planSha256")),
             "M0's plan is not shown to be the fixture's plan")
        not_measured = M0_NOT_MEASURED
    elif kind != PROVENANCE_M1:
        p.append(f"provenance {kind!r} is not one this module writes")
    baseline = data.get("baseline")
    if not isinstance(baseline, dict) or not isinstance(baseline.get("measurements"), dict):
        p.append("baseline measurements are missing")
    else:
        p.extend(measurement_problems(baseline["measurements"], baseline.get("readErrors") or {}, sketches,
                                      "baseline", not_measured))
    edit = data.get("edit")
    if not isinstance(edit, dict):
        p.append("the edit is missing")
    else:
        need(edit.get("made") is True and not edit.get("problems"),
             "the edit was not made cleanly" + (f": {'; '.join(edit.get('problems') or [])}"
                                                 if edit.get("problems") else ""))
        need(isinstance(edit.get("rebuilt"), bool), "the edit's rebuild is not recorded")
        need(_number(edit.get("valueRead")), f"{edit.get('global')!r} was not read back after the edit")
        if side == CSHARP:
            made_by = edit.get("provenance") if isinstance(edit.get("provenance"), dict) else {}
            if edit.get("method") == EDIT_BY_HAND:
                need(edit.get("operatorAttested") is True,
                     "the operator has not confirmed the manual edit and rebuild on the C# part")
            elif edit.get("method") == EDIT_SW_AGENT:
                need(made_by.get("kind") == "sw-agent-conditional-edit" and made_by.get("verified") is True,
                     "SW-Agent's edit is not shown made on the built part, conditional on the state the baseline "
                     "read observed")
            elif edit.get("method") == EDIT_IN_GATE:
                need(made_by.get("kind") == "in-gate-isolated-edit" and made_by.get("verified") is True,
                     "the in-gate edit is not shown made inside one verified isolated change and read after it in "
                     "the state that change left")
            else:
                p.append(f"the edit's method {edit.get('method')!r} is not one of {', '.join(EDIT_METHODS)}")
        if isinstance(edit.get("measurements"), dict):
            p.extend(measurement_problems(edit["measurements"], edit.get("readErrors") or {}, sketches,
                                          "after the edit", not_measured))
        else:
            p.append("after the edit: the measurements are missing")
    log = data.get("callLog")
    if not isinstance(log, dict):
        p.append("callLog is missing")
    else:
        need(log.get("format") == 1, "callLog.format is not 1")
        need(log.get("complete") is True and log.get("problems") == [],
             f"callLog is incomplete: {log.get('problems')}")
        need(log.get("untracedReached") == [],
             f"members outside the call log were reached: {log.get('untracedReached')}")
        phases = log.get("phases")
        if not isinstance(phases, dict) or not isinstance(phases.get("build"), list) or not phases.get("build"):
            p.append("callLog.phases.build is missing or empty")
        else:
            for name, entries in phases.items():
                p.extend(compare._entry_problems(entries, name, compare.CSHARP if side == CSHARP  # noqa: SLF001
                                                 else compare.PYTHON))
    if side == PYTHON:
        pref = ((data.get("preference") or {}).get("inputDimValOnCreate")
                if isinstance(data.get("preference"), dict) else None)
        if isinstance(pref, dict) and isinstance(pref.get("before"), bool) and isinstance(pref.get("after"), bool):
            need(pref["before"] == pref["after"], "the dimension dialog preference was left changed")
        else:
            p.append("preference.inputDimValOnCreate {before, after} is missing")
        host = data.get("host")
        need(isinstance(host, dict) and host.get("othersUnchanged") is True,
             "documents open before the build were not all left as they were")
        need(data.get("leftOpen") == [], "the run left documents open that it did not identify")
        agent = data.get("swAgent")
        need(isinstance(agent, dict) and agent.get("checked") in ("status-file", "attested-not-running")
             and agent.get("idleBefore") is True and agent.get("idleAfter") is True
             and agent.get("quietThroughout") is True,
             "SW-Agent was not shown idle before, after and throughout the reference build")
    else:
        in_gate = isinstance(edit, dict) and edit.get("method") == EDIT_IN_GATE
        need(data.get("consistency") == [], "the build's own read and the independent read do not agree"
             + (f": {'; '.join(data.get('consistency') or [])}" if data.get("consistency") else
                " (no independent read was compared)" if data.get("consistency") is None else ""))
        service = data.get("service")
        receipts = ("build", "editRead") if in_gate else ("build", "read", "editRead")
        need(isinstance(service, dict) and all(isinstance(service.get(k), dict) for k in receipts),
             "the service receipts for " + ", ".join(receipts) + " are not all recorded")
        if in_gate:
            corroborated = data.get("baselineCorroboration") if isinstance(data.get("baselineCorroboration"),
                                                                           dict) else {}
            need(isinstance(baseline, dict) and baseline.get("source") == BASELINE_BUILD_READ,
                 "the in-gate baseline is not recorded as the build's own read")
            need(corroborated.get("corroborates") is True,
                 "the in-gate baseline (the build's own read) is not corroborated by a separate production build and "
                 "an independent read of the job" + (f": {'; '.join(map(str, corroborated.get('problems') or []))}"
                                                     if corroborated.get("problems") else ""))
            staged = (data.get("tool") or {}).get("staged") if isinstance(data.get("tool"), dict) else None
            judged = judge_staged(staged, IN_GATE_PACKAGES) if staged is not None else None
            need(judged is not None and judged["ok"] is True,
                 "which binaries were staged for the in-gate run is not shown (the staged packages' measurements before "
                 "and after, worked out again here)" + (f": {staged_sentence(judged)}" if judged else ""))
            for reason in _stored_receipt_problems(data.get("sessionProof"), IN_GATE_RECEIPT_ROLES, service,
                                                    "editRead", data.get("documentIdentity"), "afterEdit"):
                p.append(f"the in-gate run's receipts and observations do not prove one grant's session: {reason}")
            for reason in _stored_receipt_problems(corroborated.get("sessions"), PRODUCTION_RECEIPT_ROLES,
                                                    corroborated.get("service"), "read",
                                                    corroborated.get("identity"), "baseline"):
                p.append(f"the separate production receipts and observations do not prove one grant's session: {reason}")
        identity = data.get("documentIdentity")
        need(isinstance(identity, dict) and identity.get("tied") is True and identity.get("problems") == [],
             "the reads are not tied to the built part by documentRef and stamp")
    p.extend(privacy_problems(data))
    return p


def _connect_to(pid: int) -> Callable[[], Any]:
    return reference._connect_to(pid)  # noqa: SLF001


def main_reference(args: argparse.Namespace) -> int:
    if not swcom.is_available():
        print(f"pywin32 is not usable here ({swcom.unavailable_reason()}); run this with the Windows Python.")
        return EXIT_USAGE
    names = fixture_names(args.fixtures_dir) if args.all else list(dict.fromkeys(args.fixture or []))
    if not names:
        print("Name at least one fixture (--fixture NAME, or --all); nothing was started.")
        return EXIT_USAGE
    if len(names) > 1 and not args.close:
        print("More than one fixture needs --close: each build runs in an empty SolidWorks. Nothing was started.")
        return EXIT_USAGE
    if len(names) > 1 and (args.edit_to is not None):
        print("--edit-to applies to one fixture at a time. Nothing was started.")
        return EXIT_USAGE
    plans: List[Tuple[Fixture, Optional[Dict[str, str]]]] = []
    for name in names:
        try:
            fixture = load_fixture(name, args.fixtures_dir)
            edit = None if args.no_edit else edit_target(fixture, args.edit_global, args.edit_to)
        except FixtureError as exc:
            print(f"Not started: {exc}")
            return EXIT_USAGE
        plans.append((fixture, edit))
    if args.sw_agent_status and not os.path.isfile(args.sw_agent_status):
        print("The SW-Agent status file named is not there; nothing was started.")
        return EXIT_USAGE
    paths = reference.status_paths(args.sw_agent_status)
    first = reference.read_statuses(paths)
    why = reference.sw_agent_record(first, first, args.sw_agent_not_running, args.pid)["why"]
    if why:
        print("Not started: " + " ".join(dict.fromkeys(why)))
        return EXIT_USAGE

    def attach(s: Any) -> Tuple[str, str, int, UntracedWatch]:
        return ".".join(map(str, s.revision)), s.label, len(reference.snapshot_host(s)), UntracedWatch(s)

    worker = swcom.Worker(_connect_to(args.pid))
    outcomes: List[Tuple[str, Optional[bool]]] = []
    try:
        try:
            value, error = worker.submit(attach).wait(timeout=120)
        except Exception:  # noqa: BLE001 - queue.Empty
            print("Not started: SolidWorks did not answer within 120 s (a dialog may be open in it).")
            return EXIT_USAGE
        if error is not None:
            print(f"Not started: {compare.redact(str(error))}")
            return EXIT_USAGE
        revision, label, open_documents, watch = value
        if open_documents:
            print("Not started: " + reference.not_empty(open_documents, args.pid))
            return EXIT_USAGE
        print(f"attached to {label} (revision {revision}), PID {args.pid}, no document open; "
              f"{len(plans)} fixture(s): {', '.join(f.name for f, _ in plans)}")
        for index, (fixture, edit) in enumerate(plans):
            before = reference.read_statuses(paths)
            why = reference.sw_agent_record(before, before, args.sw_agent_not_running, args.pid)["why"]
            if why:
                print(f"{fixture.name}: not started: " + " ".join(dict.fromkeys(why)))
                outcomes.append((fixture.name, None))
                break
            log = swcom.start_call_log()
            extra: List[str] = []
            job: Dict[str, Any] = {"problems": []}
            try:
                try:
                    value, error = worker.submit(
                        lambda s, f=fixture, e=edit, lg=log: run_fixture(s, f, e, lg, close=args.close,
                                                                          watch=watch)).wait(timeout=BUILD_WAIT)
                except Exception:  # noqa: BLE001 - queue.Empty: still running in SolidWorks
                    value, error = None, None
                    extra.append(f"The job did not finish within {BUILD_WAIT:.0f} s and may still be running.")
                if error is not None:
                    extra.append(f"The job stopped on {type(error).__name__}: {compare.redact(str(error))}")
                if isinstance(value, dict):
                    job = value
            finally:
                swcom.stop_call_log()
            if job.get("refused"):
                print(f"{fixture.name}: not started: {job['refused']}")
                outcomes.append((fixture.name, None))
                break
            time.sleep(SETTLE_SECONDS)
            after = reference.read_statuses(sorted(set(paths) | set(reference.status_paths(args.sw_agent_status))))
            agent = reference.sw_agent_record(before, after, args.sw_agent_not_running, args.pid)
            extra.extend(agent["why"])
            data = python_evidence(fixture, revision, job, log, agent, edit, extra)
            path = _new_path(args.out, "m1-reference", fixture.name, revision)
            write_new(path, data)
            outcomes.append((fixture.name, data["complete"]))
            print(f"{fixture.name}: evidence written: {path}")
            print(f"{fixture.name}: complete: {data['complete']}; "
                  f"{len(data['callLog']['phases']['build'])} calls in the build")
            for problem in data["problems"]:
                print(f"  missing or failed: {compare.redact(problem)}")
            if job.get("openAfter", 1) and index + 1 < len(plans):
                print("Stopped: the run left a document open, so the next fixture cannot start in an empty "
                      "SolidWorks: " + ", ".join(f.name for f, _ in plans[index + 1:]))
                break
    finally:
        worker.shutdown()
    started = [c for _, c in outcomes if c is not None]
    if not started:
        return EXIT_USAGE
    return EXIT_OK if len(started) == len(plans) and all(started) else EXIT_FAILED


# -- the C# side: what to send, and the evidence from what came back -------------------------------------------------


def new_request_key(fixture: str) -> str:
    return check_request_key(f"gj-m1q-{fixture.replace('_', '-')}-{uuid.uuid4().hex[:12]}")


def job_for(fixture: Fixture, request_key: str) -> Dict[str, Any]:
    """The data-only job to submit: the fixture's own job, byte for byte in all but its request key. Never made again
    here: another machine's Python can work a value out a unit in the last place apart (:func:`same_job`), and the C#
    build must run exactly the plan the Python reference runs and the fixture's traces were made for."""
    check_request_key(request_key)
    return loads(json.dumps(dict(fixture.job, requestKey=request_key)))


def extension_requests(fixture: Fixture, job: Dict[str, Any], read_target: str = "") -> Dict[str, Dict[str, Any]]:
    """The two ``runExtensionJob`` requests (SW-Agent ExtensionJobs.Prepare's fields). Nothing is sent from here."""
    what = f"{fixture.plan.kind} gear, fixture {fixture.name}"
    build = {"extension": LIBRARY_EXTENSION, "entry": ENTRY_BUILD, "job": job,
             "purpose": f"M1 qualification: build the {what} with the Gear Generator library.",
             "summary": [f"Build the {what} in a new unsaved part.", "No file is saved; the part is left open."],
             "effects": "edits-open-document", "newDocument": "part", "writeContract": "agent-v1",
             "recoveryPolicy": "agent-managed", "params": {"preferences": list(BUILD_PREFERENCES)}}
    read_job = dict(job, job=ENTRY_READ)
    read = {"extension": LIBRARY_EXTENSION, "entry": ENTRY_READ, "job": read_job,
            "purpose": f"M1 qualification: read back the {what} the library built.",
            "summary": [f"Read the built {what}: equations, features, sketches, bodies, volume."],
            "effects": "read-only", "targets": [f"doc:{read_target}" if read_target else "doc:<built part title>"]}
    return {"build": build, "read": read}


DOCUMENT_REF = re.compile(r"document:[0-9a-f]{32}")
DOCUMENT_KEYS = ("documentRef", "title", "path", "configuration", "dirty", "stamp", "type")
OBSERVATION_KEYS = ("documentRef", "configuration", "stamp", "dirty", "stateToken")
_ENVELOPE_SCALARS = ("ok", "changeId", "id", "state", "outcome", "summary", "route", "stage", "jobHash",
                     "actDispatched", "requestedWriteCompleted", "writeContract", "expectedState")


def local_path(path: Any) -> Optional[str]:
    """``path`` as a file this process can open: itself, or a Windows drive path (SW-Agent writes ``fullResultPath``
    in Windows form) under WSL's ``/mnt/<drive>``. None when neither is a file."""
    if not isinstance(path, str) or not path:
        return None
    if os.path.isfile(path):
        return path
    drive = re.fullmatch(r"([A-Za-z]):[\\/](.+)", path)
    if drive and os.name != "nt":
        mapped = os.path.join("/mnt", drive.group(1).lower(), *re.split(r"[\\/]+", drive.group(2)))
        if os.path.isfile(mapped):
            return mapped
    return None


def _is_tool_result(value: Any) -> bool:
    return isinstance(value, dict) and isinstance(value.get("ok"), bool) and any(
        k in value for k in ("result", "value", "extensionResult"))


def _document_of(value: Any) -> Optional[Dict[str, Any]]:
    return {k: value[k] for k in DOCUMENT_KEYS if k in value} if isinstance(value, dict) else None


def _collect_envelope(envelope: Dict[str, Any], outcome: Dict[str, Any]) -> None:
    """What the comparison keeps of SW-Agent's outcome around the job's result: its scalars, its error, the document
    the gate saw (identity and update stamp), the retained artifacts' documents and a write's diagnostic."""
    for key in _ENVELOPE_SCALARS:
        if key in outcome and not isinstance(outcome[key], (dict, list)):
            envelope.setdefault(key, outcome[key])
    if isinstance(outcome.get("error"), dict):
        envelope.setdefault("error", {k: outcome["error"].get(k) for k in ("code", "message") if k in outcome["error"]})
    if isinstance(outcome.get("document"), dict):
        envelope.setdefault("document", _document_of(outcome["document"]))
    artifacts = outcome.get("artifacts") or outcome.get("retainedArtifacts") or []
    if isinstance(artifacts, list) and "artifacts" not in envelope:
        envelope["artifacts"] = len(artifacts)
        envelope["artifactDocumentRefs"] = sorted({str(a["document"].get("documentRef")) for a in artifacts
                                                   if isinstance(a, dict) and isinstance(a.get("document"), dict)
                                                   and a["document"].get("documentRef")})
    elif "artifacts" not in envelope:
        envelope["artifacts"] = 0
    diagnostic = outcome.get("diagnostic")
    if isinstance(diagnostic, dict):
        kept = ("kind", "attemptedRoute", "failingPrerequisite", "affectedScope", "approvalCouldProceed")
        envelope.setdefault("diagnostic", {k: diagnostic.get(k) for k in kept if k in diagnostic})
    # Which extension entry SW-Agent ran (a cut read keeps it only in its whole) and what the gate verified.
    extension = outcome.get("extension")
    if isinstance(extension, dict):
        envelope.setdefault("extension", {k: extension.get(k) for k in ("id", "version", "digest", "entry",
                                                                         "development") if k in extension})
    verification = outcome.get("verification")
    if isinstance(verification, dict):
        envelope.setdefault("verification", {k: verification[k] for k in ("bystandersPreserved", "noNativeSave")
                                             if k in verification})


def whole_mismatch(cut: Dict[str, Any], whole: Any) -> str:
    """Why ``whole`` is not the whole of the cut outcome ``cut`` (empty when nothing shows it is another's): a tool
    result must carry the same change, job hash, ``ok`` and document; a bare job result is held to its request key by
    the caller."""
    if _is_tool_result(whole):
        for key in ("changeId", "jobHash"):
            if cut.get(key) not in (None, "") and whole.get(key) not in (None, "") and cut[key] != whole[key]:
                return f"its {key} is {whole[key]!r}, the receipt's {cut[key]!r}"
        if isinstance(cut.get("ok"), bool) and cut["ok"] is not whole["ok"]:
            return f"it says ok {whole['ok']}, the receipt ok {cut['ok']}"
        a, b = _document_of(cut.get("document")) or {}, _document_of(whole.get("document")) or {}
        if a.get("documentRef") and b.get("documentRef") and a["documentRef"] != b["documentRef"]:
            return f"it names {b['documentRef']}, the receipt {a['documentRef']}"
        return ""
    if isinstance(whole, dict) and whole.get("schema") == 1 and whole.get("job") in (ENTRY_BUILD, ENTRY_READ):
        return ""
    return "it is neither SW-Agent's tool result nor a job result"


def job_result(receipt: Any, depth: int = 0, whole: Any = None
               ) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any], List[str]]:
    """The job's own result (§2.4) inside what the service handed back, the envelope around it (ok, changeId, error,
    artifacts, the document SW-Agent saw with its ``documentRef`` and ``stamp``), and why it could not be found.
    Accepts the job result itself, a terminal poll or a service receipt (``{"state": "done", "outcome": ...}``), or an
    outcome: the result is its ``result`` or ``value`` when the job succeeded and its ``extensionResult`` when it threw
    (X2.8). A cut outcome (``truncated``) is completed from ``whole`` (the content of its ``fullResultPath``, copied
    and given) or from ``fullResultPath`` itself when this process can open it (a Windows path is tried under
    ``/mnt``), and only when nothing shows the whole is another job's (:func:`whole_mismatch`); otherwise the cut text
    is never taken as the result. A receipt's request key must be its result's."""
    envelope: Dict[str, Any] = {}
    if depth > 4 or not isinstance(receipt, dict):
        return None, envelope, ["the receipt is not a JSON object"]
    if receipt.get("schema") == 1 and receipt.get("job") in (ENTRY_BUILD, ENTRY_READ):
        return receipt, envelope, []
    if isinstance(receipt.get("outcome"), dict):
        result, inner, problems = job_result(receipt["outcome"], depth + 1, whole)
        for key in ("id", "state", "changeId", "operation", "client", "requestKey"):
            if isinstance(receipt.get(key), str) and (key != "changeId" or key not in inner):
                inner[key] = receipt[key]
        if "ok" in receipt:
            inner["serviceOk"] = receipt["ok"]
        # Whose work it was: a job run under a grant names the agent's session (ServiceResult.attributed).
        inner["attributed"] = isinstance(receipt.get("sessionLabel"), str) and bool(receipt["sessionLabel"])
        if inner["attributed"]:
            inner["sessionLabel"] = receipt["sessionLabel"]
        key = receipt.get("requestKey")
        if result is not None and isinstance(key, str) and key and result.get("requestKey") != key:
            problems.append(f"the result answers request {result.get('requestKey')!r}, where the receipt is for "
                            f"{key!r}")
        return result, inner, problems
    _collect_envelope(envelope, receipt)
    if receipt.get("truncated"):
        envelope["truncated"] = True
        source, origin = whole, "given"
        if source is None:
            path = local_path(receipt.get("fullResultPath"))
            origin = "fullResultPath"
            if path is not None:
                try:
                    source, _ = load_file(path)
                except (OSError, ValueError) as exc:
                    return None, envelope, [f"the cut result's whole file could not be read ({type(exc).__name__})"]
        if source is None:
            return None, envelope, ["the service cut the result and its whole file is not here; the cut text is not "
                                    "the result (give the whole file)"]
        mismatch = whole_mismatch(receipt, source)
        if mismatch:
            return None, envelope, [f"the whole result ({origin}) is not this receipt's: {mismatch}"]
        envelope["wholeFrom"] = origin
        result, inner, problems = job_result(source, depth + 1)
        for key, value in inner.items():
            envelope.setdefault(key, value)
        return result, envelope, problems
    for key in ("result", "value", "extensionResult"):         # result.job_value's order, then a failure's
        value = receipt.get(key)
        if isinstance(value, str):
            try:
                value = loads(value)
            except ValueError:
                continue
        if isinstance(value, dict) and value.get("job") in (ENTRY_BUILD, ENTRY_READ):
            return value, envelope, []
    said = envelope.get("error", {}).get("message") if isinstance(envelope.get("error"), dict) else None
    return None, envelope, ["the receipt holds no job result" + (f" (the service said: {said})" if said else "")]


def worker_log(result: Optional[Dict[str, Any]], key: str
               ) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    """One of the worker's logs in a job result (``callLog`` or ``readLog``): the log, its entries, and why they are
    not there. A failed job's result carries counts in place of entries (Entries.Compact); that is said, not hidden."""
    log = (result or {}).get(key)
    if not isinstance(log, dict):
        return None, [], [f"the result holds no {key}"]
    entries = log.get("entries")
    if isinstance(entries, list) and all(isinstance(e, dict) for e in entries):
        return log, entries, []
    if _int(entries):
        return log, [], [f"the {key} was cut to a count ({entries} entries), as a failed job's result is: its calls "
                         "are not carried"]
    return log, [], [f"the {key} holds no entries"]


def filed(entries: List[Dict[str, Any]], phase: str) -> List[Dict[str, Any]]:
    """The worker's entries filed under ``phase``, each keeping its own step label as ``step``."""
    return [dict(e, step=str(e.get("phase") or ""), phase=phase) for e in entries]


def _consistency(a: Dict[str, Any], b: Dict[str, Any], what: str) -> List[str]:
    """Where two reads of one document disagree (equal texts, names and counts; values within the tolerances)."""
    out: List[str] = []
    for key in ("features", "featureStates", "sketches", "bodies"):
        if key in a and key in b and a[key] != b[key]:
            out.append(f"{what}: {key} differ")
    if "equations" in a and "equations" in b:
        x, y = a["equations"], b["equations"]
        if [r["text"] for r in x] != [r["text"] for r in y] or not all(
                _close(r["value"], s["value"], VALUE_TOLERANCE) for r, s in zip(x, y)):
            out.append(f"{what}: equations differ")
    if "volumeMm3" in a and "volumeMm3" in b and not _close(a["volumeMm3"], b["volumeMm3"], VOLUME_TOLERANCE):
        out.append(f"{what}: volumes {a['volumeMm3']!r} and {b['volumeMm3']!r} differ")
    return out


def observations_of(data: Any) -> Tuple[List[Dict[str, Any]], List[str]]:
    """SW-Agent observations of one part, in the order they were taken: ``sw_query`` results made with
    ``observeDocument`` (their ``observation``), or the observations themselves, one or a list. Each must carry
    ``documentRef``, ``configuration``, ``stamp``, ``dirty`` and ``stateToken``; one that does not is named and left
    out."""
    if data is None:
        return [], []
    items = data if isinstance(data, list) else [data]
    out: List[Dict[str, Any]] = []
    problems: List[str] = []
    for i, item in enumerate(items, start=1):
        if isinstance(item, dict) and isinstance(item.get("outcome"), dict):      # a service receipt (runQuery)
            item = item["outcome"]
        o = item.get("observation") if isinstance(item, dict) and isinstance(item.get("observation"), dict) else item
        if not (isinstance(o, dict) and isinstance(o.get("documentRef"), str)
                and DOCUMENT_REF.fullmatch(o["documentRef"]) and _int(o.get("stamp"))
                and isinstance(o.get("dirty"), bool) and isinstance(o.get("configuration"), str)
                and isinstance(o.get("stateToken"), str) and o["stateToken"]):
            problems.append(f"observation {i} is not an sw_query observeDocument observation (documentRef, "
                            "configuration, stamp, dirty, stateToken)")
            continue
        out.append({k: o[k] for k in OBSERVATION_KEYS})
    return out, problems


def document_identity(build_envelope: Dict[str, Any], built: Optional[Dict[str, Any]],
                      reads: Sequence[Tuple[str, str, Optional[Dict[str, Any]], List[Dict[str, Any]]]]
                      ) -> Dict[str, Any]:
    """Whether each read is of the part the build made, in the state it should be in, by identity and update stamp
    rather than by title (an untitled ``Part9`` is not unique over a session).

    The part is SW-Agent's ``documentRef`` from the build's outcome (the job result's own is empty: the worker has no
    reference to give). A read is tied to it by the read result's own ``documentRef`` when it has one, or by the
    observations (``sw_query observeDocument``) taken before and after it: all of that part, all in one state, so the
    read ran on that state. A standalone ``part.read`` names no ``documentRef``, so without observations it is tied
    by title only, which is said and makes the evidence incomplete. The baseline must find the part in the state the
    build left (the build outcome's ``stamp``); the read after the edit must find it in another state than the
    baseline's. ``reads`` is ``(key, what, result, observations)`` with key "baseline" or "afterEdit"."""
    problems: List[str] = []
    doc = (build_envelope or {}).get("document") or {}
    ref = doc.get("documentRef") if isinstance(doc.get("documentRef"), str) \
        and DOCUMENT_REF.fullmatch(doc.get("documentRef") or "") else ""
    record: Dict[str, Any] = {"documentRef": ref, "title": doc.get("title"), "buildStamp": doc.get("stamp"),
                              "buildDirty": doc.get("dirty"), "buildConfiguration": doc.get("configuration")}
    if built is not None and not ref:
        problems.append("part.build: SW-Agent's outcome names no documentRef for the part it made, so no read can be "
                        "tied to it")
    title = str(((built or {}).get("document") or {}).get("title") or "")
    if ref and doc.get("title") != title:
        problems.append(f"part.build: SW-Agent saw {doc.get('title')!r} where the job result names {title!r}")
    stated = [r for r in (build_envelope or {}).get("artifactDocumentRefs") or [] if r != ref]
    if ref and stated:
        problems.append(f"part.build: the retained artifacts name another document ({', '.join(stated)})")
    for key, what, result, observed in reads:
        if result is None:
            record[key] = None
            continue
        own = str(((result.get("document") or {}).get("documentRef")) or "")
        rec: Dict[str, Any] = {"readDocumentRef": own, "observations": len(observed)}
        tied: List[str] = []
        if own:
            if ref and own != ref:
                problems.append(f"{what} read {own}, not the part the build made ({ref or 'unknown'})")
            elif ref:
                tied.append("the read's documentRef")
        if observed:
            refs = sorted({o["documentRef"] for o in observed})
            states = {(o["stamp"], o["stateToken"], o["configuration"], o["dirty"]) for o in observed}
            first = observed[0]
            rec.update(stamp=first["stamp"], stateToken=first["stateToken"], configuration=first["configuration"],
                       dirty=first["dirty"], stable=len(states) == 1)
            if refs != [ref]:
                problems.append(f"{what}: the observations are of {', '.join(refs)}, not the part the build made "
                                f"({ref or 'unknown'})")
            elif len(observed) < 2:
                problems.append(f"{what}: one observation does not bracket the read: give one taken before it and "
                                "one after")
            elif len(states) != 1:
                problems.append(f"{what}: the part changed while it was read (stamps "
                                f"{', '.join(str(o['stamp']) for o in observed)})")
            else:
                tied.append("observations before and after it")
        if not tied:
            problems.append(f"{what} is tied to the built part by title only: the read names no documentRef, so give "
                            "the sw_query observeDocument observations taken before and after it")
        rec["tiedBy"] = tied
        record[key] = rec
    base, after = record.get("baseline"), record.get("afterEdit")
    if isinstance(base, dict) and _int(base.get("stamp")) and _int(record["buildStamp"]) \
            and base["stamp"] != record["buildStamp"]:
        problems.append(f"the part changed between the build and the baseline read (stamp {record['buildStamp']} "
                        f"after the build, {base['stamp']} at the read)")
    if isinstance(base, dict) and isinstance(after, dict) and base.get("stateToken") and after.get("stateToken") \
            and (base["stateToken"] == after["stateToken"] or base.get("stamp") == after.get("stamp")):
        problems.append("the read after the edit observed the part in the baseline's state: nothing was edited "
                        "between them")
    record["problems"] = problems
    record["tied"] = not problems and bool(ref) and all(
        isinstance(record.get(k), dict) and record[k]["tiedBy"] for k, _, r, _ in reads if r is not None)
    return record


def sw_agent_edit(write: Any, request: Any, identity: Dict[str, Any]) -> Dict[str, Any]:
    """The provenance of an edit SW-Agent made itself (agent-v1, ``edits-open-document``, the live part edit route),
    conditional on the state the baseline read observed: its receipt (``write``: an ``sw_run_snippet`` or service
    receipt) and the request it was sent with (``request``: ``targets``, ``expectedState``, …). It is verified when
    the request names the built part by ``documentRef`` and carries the baseline observation's ``stateToken`` as its
    ``expectedState`` (SW-Agent refuses to act on any other state: ``stale-state``, ``actDispatched`` false), SW-Agent
    acted and verified the edit on that route, and the read after the edit observed the part in the state the write
    left (its outcome's ``stamp``). What it changed is the after-edit read's to show, as for a hand edit."""
    problems: List[str] = []
    rec: Dict[str, Any] = {"kind": "sw-agent-conditional-edit", "verified": False, "problems": problems}
    ref = identity.get("documentRef") or ""
    base = identity.get("baseline") if isinstance(identity.get("baseline"), dict) else {}
    after = identity.get("afterEdit") if isinstance(identity.get("afterEdit"), dict) else {}
    if not isinstance(write, dict):
        problems.append("the SW-Agent edit's receipt was not given")
        return rec
    outcome = write.get("outcome") if isinstance(write.get("outcome"), dict) else write
    envelope: Dict[str, Any] = {}
    _collect_envelope(envelope, outcome)
    rec["via"] = "service" if isinstance(write.get("sessionLabel"), str) and write["sessionLabel"] else "mcp"
    for key in ("ok", "changeId", "outcome", "stage", "route", "actDispatched", "requestedWriteCompleted",
                "writeContract", "error", "diagnostic", "document"):
        if key in envelope:
            rec[key] = envelope[key]
    if envelope.get("ok") is not True or envelope.get("actDispatched") is not True \
            or envelope.get("stage") != "verified":
        error = envelope.get("error") or {}
        diagnostic = envelope.get("diagnostic") or {}
        problems.append("SW-Agent did not make the edit: " + (
            f"{error.get('code')}: {error.get('message')}" if error else "its receipt shows no verified act")
            + f" (stage {envelope.get('stage')!r}, route {envelope.get('route')!r}, actDispatched "
              f"{envelope.get('actDispatched')!r}"
            + (f"; failing prerequisite: {diagnostic['failingPrerequisite']}" if diagnostic.get("failingPrerequisite")
               else "") + ")")
    if envelope.get("route") not in (None, "live-edit"):
        problems.append(f"the edit ran on route {envelope.get('route')!r}, not SW-Agent's live part edit")
    if envelope.get("writeContract") not in (None, "agent-v1"):
        problems.append(f"the edit's write contract is {envelope.get('writeContract')!r}, not agent-v1")
    scope = (envelope.get("diagnostic") or {}).get("affectedScope")
    if isinstance(scope, list) and ref and scope != [ref]:
        problems.append(f"the edit's scope is {scope}, not the built part {ref}")
    doc = envelope.get("document") or {}
    if doc.get("documentRef") and doc["documentRef"] != ref:
        problems.append(f"the edit was made in {doc['documentRef']}, not the built part {ref or 'unknown'}")
    if isinstance(request, dict):
        rec["requested"] = {k: request.get(k) for k in ("targets", "expectedState", "effects", "writeContract",
                                                         "recoveryPolicy") if k in request}
        if request.get("targets") != [ref] or not ref:
            problems.append(f"the edit's request targets {request.get('targets')!r}, not the built part's documentRef "
                            f"[{ref!r}]")
        token = request.get("expectedState")
        if not (isinstance(token, str) and token):
            problems.append("the edit's request carries no expectedState, so it was not conditional on the state the "
                            "baseline read observed")
        elif token != base.get("stateToken"):
            problems.append("the edit's expectedState is not the state the baseline read observed")
        else:
            rec["conditionalOnBaseline"] = True
        if envelope.get("expectedState") not in (None, token):
            problems.append("SW-Agent's receipt echoes another expectedState than the request's")
        if request.get("effects") != "edits-open-document" or request.get("writeContract") != "agent-v1":
            problems.append("the edit's request is not an agent-v1 edits-open-document write")
    else:
        problems.append("the request the edit was sent with is not given, so what it targeted and what state it "
                        "was conditional on cannot be shown")
    if _int(doc.get("stamp")) and _int(after.get("stamp")) and doc["stamp"] != after["stamp"]:
        problems.append(f"the part changed between SW-Agent's edit (stamp {doc['stamp']}) and the read after it "
                        f"(stamp {after['stamp']})")
    elif not (_int(doc.get("stamp")) and _int(after.get("stamp"))) and envelope.get("stage") == "verified":
        problems.append("the stamp the edit left and the stamp the read after it observed are not both known, so "
                        "the read is not shown to be of the edited state")
    rec["verified"] = not problems
    return rec


def ingate_record(receipt: Any) -> Optional[Dict[str, Any]]:
    """The isolated-edit entry's own record (``extensionResult``, INGATE_SCHEMA) when its change failed after the
    entry began; None otherwise. A change that returned normally carries part.build's result instead."""
    outcome = receipt.get("outcome") if isinstance(receipt, dict) and isinstance(receipt.get("outcome"), dict) \
        else receipt if isinstance(receipt, dict) else {}
    value = outcome.get("extensionResult")
    if isinstance(value, str):
        try:
            value = loads(value)
        except ValueError:
            return None
    return value if isinstance(value, dict) and value.get("schema") == INGATE_SCHEMA else None


EDIT_CALLS_PREFIX = "gear-m1-edit-calls 1 "            # IsolatedEditRules.EditCallsPrefix
_EDIT_LOG_LINE = re.compile(r"(\S+) \[(\d+)\] script\.progress (j_[0-9A-HJKMNP-TV-Z]{26}) "
                            + re.escape(EDIT_CALLS_PREFIX) + r"(\{.*?)\s*")
EDIT_LOG_PROVENANCE = (
    "The isolated-edit entry's own record of the edit's SolidWorks calls (the indexed put of Equation(i), its read "
    "back, ForceRebuild3(false), Value(i)) with what each returned, written by ctx.Log. SW-Agent 690c698 keeps a job's "
    "ctx.Log lines on success only in its worker log (script.progress), not in any receipt and outside its "
    "verification, so these lines are copied from that log by whoever holds it. They are tied to the run by the "
    "request key and part title they carry; the worker names the act by its own job id, which no receipt names.")
EDIT_CALLS_NOT_SHOWN = (
    "the in-gate edit's own SolidWorks calls (Equation(i) put, read back, ForceRebuild3, Value) and what they returned "
    "are not in any receipt: on success SW-Agent keeps the entry's ctx.Log line only in its worker log, and none was "
    "given (--edit-log). PLAN-MCP §2.7 guard 1 (the member in a C# call log) is not shown for those calls here; the "
    "edit is shown by the independent observed read after it")


def edit_calls_from_log(text: Any) -> Tuple[List[Dict[str, Any]], List[str]]:
    """The isolated-edit entry's edit-call lines in SW-Agent worker-log text (``<UTC> [pid] script.progress <job id>
    gear-m1-edit-calls 1 {json}``): each ``{"loggedAt", "workerJob", "record"}``, and why a line that carries the
    prefix could not be read. Other lines are ignored."""
    if isinstance(text, list):
        text = "\n".join(map(str, text))
    out: List[Dict[str, Any]] = []
    problems: List[str] = []
    for n, line in enumerate(str(text or "").splitlines(), start=1):
        if EDIT_CALLS_PREFIX not in line:
            continue
        m = _EDIT_LOG_LINE.fullmatch(line)
        if not m:
            problems.append(f"line {n} carries the edit-call prefix but is not a worker-log script.progress line")
            continue
        try:
            record = loads(m.group(4))
        except ValueError:
            problems.append(f"line {n}: the edit-call record is not whole JSON (cut at SW-Agent's 500-character "
                            "progress limit?)")
            continue
        out.append({"loggedAt": m.group(1), "workerJob": m.group(3), "record": record})
    return out, problems


def in_gate_edit_calls(log_text: Any, failed_record: Optional[Dict[str, Any]], request_key: Any, title: str,
                       target: Dict[str, str]) -> Dict[str, Any]:
    """What the in-gate edit's own calls show, from the receipt's in-gate record (a failed change carries it) or
    else from worker-log lines (:func:`edit_calls_from_log`). ``ok`` is None (not shown) when neither has them; True
    when exactly one record for this request key and title shows the put of the target's text at the global's index,
    the same text read back, ``ForceRebuild3(false)`` returning true and ``Value`` reading the target value; False
    otherwise. Its ``source`` and ``provenance`` say where it came from: never a receipt, on success."""
    rec: Dict[str, Any] = {"ok": None, "source": None, "provenance": None, "problems": [], "calls": None}
    problems: List[str] = rec["problems"]
    candidates: List[Dict[str, Any]] = []
    from_receipt = ((failed_record or {}).get("edit") or {}).get("calls") \
        if isinstance((failed_record or {}).get("edit"), dict) else None
    if isinstance(from_receipt, dict):
        rec["source"], rec["provenance"] = "receipt", ("the failed isolated change's in-gate record "
                                                       "(extensionResult), inside SW-Agent's receipt")
        candidates = [{"record": from_receipt}]
    elif log_text is not None:
        rec["source"], rec["provenance"] = "worker-log", EDIT_LOG_PROVENANCE
        lines, why = edit_calls_from_log(log_text)
        problems += why
        candidates = [x for x in lines if isinstance(x["record"], dict)
                      and x["record"].get("requestKey") == request_key]
        if not candidates and not why:
            problems.append(f"no edit-call line in the log given names request {request_key!r}")
    else:
        return rec
    if len(candidates) > 1:
        problems.append(f"{len(candidates)} edit-call lines name request {request_key!r}: one change makes one edit")
    if len(candidates) == 1:
        found = candidates[0]
        r = found["record"]
        rec.update(workerJob=found.get("workerJob"), loggedAt=found.get("loggedAt"), calls=r)
        if isinstance(r.get("notLogged"), str) and not problems:
            rec["notLogged"] = r["notLogged"]          # the entry said the record did not fit: not shown, not failed
            return rec
        if r.get("requestKey") != request_key or not request_key:
            problems.append(f"the edit calls name request {r.get('requestKey')!r}, not {request_key!r}")
        if r.get("title") != title or not title:
            problems.append(f"the edit calls name part {r.get('title')!r}, the build {title!r}")
        if r.get("global") != target["global"]:
            problems.append(f"the edit calls edit {r.get('global')!r}, not {target['global']!r}")
        index = r.get("index")
        calls = r.get("calls") if isinstance(r.get("calls"), list) else []
        shaped = [c for c in calls if isinstance(c, list) and len(c) == 4 and isinstance(c[2], list)]
        want = [("put", "Equation"), ("get", "Equation"), ("call", "ForceRebuild3"), ("get", "Value")]
        if not _int(index) or index < 0:
            problems.append("the edit calls name no equation index")
        if len(shaped) != len(calls) or [(c[0], c[1]) for c in shaped] != want:
            problems.append("the edit calls are not, in order, the put of Equation(i), its read back, "
                            "ForceRebuild3 and Value(i)")
        else:
            put, got, rebuild, value = shaped
            text = equation_text_of(target)
            if put[2][:1] != [index] or len(put[2]) != 2 or str(put[2][1]).replace(" ", "") != text.replace(" ", ""):
                problems.append(f"the put set Equation{put[2]!r}, not ({index}, {text!r})")
            if put[3] is not None:
                problems.append(f"the put returned {put[3]!r}; a property put returns nothing")
            if got[2] != [index] or str(got[3]).replace(" ", "") != text.replace(" ", ""):
                problems.append(f"Equation({index}) read back {got[3]!r}, not {text!r}")
            if rebuild[2] != [False] or rebuild[3] is not True:
                problems.append(f"ForceRebuild3{tuple(rebuild[2])!r} returned {rebuild[3]!r}, not true")
            target_value = _as_float(target["to"])
            if value[2] != [index] or not (_number(value[3]) and _close(float(value[3]), target_value,
                                                                        VALUE_TOLERANCE)):
                problems.append(f"Value({index}) read {value[3]!r} after the rebuild, not {target['to']}")
    rec["ok"] = not problems
    return rec


def equation_text_of(target: Dict[str, str]) -> str:
    """IsolatedEditRules.EquationText: the equation the in-gate edit writes."""
    return f"\"{target['global']}\"= {target['to']}"


def in_gate_edit(isolated: Any, envelope: Dict[str, Any], identity: Dict[str, Any]) -> Dict[str, Any]:
    """The provenance of an edit the DEV-ONLY isolated-edit probe made: ONE SW-Agent isolated part-creation change of
    the development extension ``gear-generator-isoedit`` (entry ``qualification.isolated-edit``) ran the unchanged
    production ``part.build`` entry in the part the gate made, then set the edit target's global in that same part,
    rebuilt and checked it; a normal return says every in-gate check passed (the job sets its result once, and that is
    part.build's). It is verified when SW-Agent recorded that change as created and verified (stage ``verified``, act
    dispatched, bystanders preserved, nothing saved) under a grant, and the separate read after it observed the part
    the change made (its ``documentRef``) in the very state the change left (its outcome's update ``stamp``). What the
    edit changed is the after-edit read's to show, as for a hand edit."""
    problems: List[str] = []
    rec: Dict[str, Any] = {"kind": "in-gate-isolated-edit", "verified": False, "method": IN_GATE_METHOD,
                           "problems": problems}
    if not isinstance(isolated, dict):
        problems.append("the isolated change's receipt was not given")
        return rec
    ext = envelope.get("extension") if isinstance(envelope.get("extension"), dict) else {}
    rec["extension"] = ext or None
    for key in ("changeId", "stage", "route", "outcome", "actDispatched", "writeContract", "sessionLabel",
                "verification"):
        if key in envelope:
            rec[key] = envelope[key]
    if envelope.get("attributed") is not True:
        problems.append("the isolated change's receipt does not show it ran under a grant (no session named)")
    if not ext:
        problems.append("the isolated change's receipt names no extension, so which entry made the change is not "
                        "shown")
    elif (ext.get("id"), ext.get("entry"), ext.get("development")) != (ISOEDIT_EXTENSION, ISOEDIT_ENTRY, True):
        problems.append(f"the change was made by {ext.get('id')}:{ext.get('entry')} (development "
                        f"{ext.get('development')}), not the development {ISOEDIT_EXTENSION}:{ISOEDIT_ENTRY}")
    if envelope.get("ok") is not True or envelope.get("stage") != "verified" \
            or envelope.get("actDispatched") is not True:
        error = envelope.get("error") or {}
        failed = ingate_record(isolated)
        problems.append("SW-Agent did not record the isolated change as created and verified: "
                        + (f"{error.get('code')}: {error.get('message')}" if error else "no verified act")
                        + f" (stage {envelope.get('stage')!r}, actDispatched {envelope.get('actDispatched')!r})"
                        + (f"; in-gate stage {failed.get('stage')!r}: "
                           f"{'; '.join(map(str, failed.get('problems') or []))}" if failed else ""))
    if envelope.get("route") != "isolated-part-creation":
        problems.append(f"the change ran on route {envelope.get('route')!r}, not SW-Agent's isolated part creation")
    if envelope.get("writeContract") != "agent-v1":
        problems.append(f"the change's write contract is {envelope.get('writeContract')!r}, not agent-v1")
    verification = envelope.get("verification") if isinstance(envelope.get("verification"), dict) else {}
    if verification.get("bystandersPreserved") is not True or verification.get("noNativeSave") is not True:
        problems.append("SW-Agent's verification does not show every other document preserved and nothing saved "
                        f"({verification or 'not reported'})")
    if not CHANGE_REF.fullmatch(str(envelope.get("changeId") or "")):
        problems.append("the receipt names no change")
    doc = envelope.get("document") if isinstance(envelope.get("document"), dict) else {}
    after = identity.get("afterEdit") if isinstance(identity.get("afterEdit"), dict) else {}
    rec["changeLeft"] = {k: doc.get(k) for k in ("documentRef", "stamp", "dirty", "configuration")}
    if not _int(doc.get("stamp")):
        problems.append("SW-Agent's outcome names no update stamp for the part the change left, so no read can be "
                        "shown to be of the edited state")
    elif not _int(after.get("stamp")):
        problems.append("the read after the edit was not observed (sw_query observeDocument before and after it), so "
                        "it is tied to the edited part by title only")
    elif after["stamp"] != doc["stamp"]:
        problems.append(f"the part changed between the isolated change (stamp {doc['stamp']}) and the read after it "
                        f"(stamp {after['stamp']})")
    if isinstance(doc.get("dirty"), bool) and isinstance(after.get("dirty"), bool) and doc["dirty"] != after["dirty"]:
        problems.append("the read after the edit observed another save flag than the change left")
    if identity.get("tied") is not True:
        problems.append("the read after the edit is not tied to the part the change made by documentRef and stamp")
    rec["verified"] = not problems
    return rec


CHANGE_REF = re.compile(r"c_[0-7][0-9A-HJKMNP-TV-Z]{25}")


def _plan_nearness(job: Any, fixture: Fixture) -> Dict[str, Any]:
    """How a submitted job's plan is the fixture's, as recorded and never smoothed over: exact (byte for byte but its
    request key), or within :data:`REGENERATION_TOLERANCE` (a job made again on another Python), or not."""
    fixture_plan = compare.plan_digest(fixture.plan.ops)
    if not isinstance(job, dict):
        return {"to": fixture_plan, "same": False, "exact": False, "sha256": None}
    if dict(job, requestKey="") == dict(fixture.job, requestKey=""):
        return {"to": fixture_plan, "same": True, "exact": True, "sha256": fixture_plan, "numbersDiffering": 0,
                "largestRelative": 0.0}
    same, differing, worst = same_job(dict(job, requestKey=""), dict(fixture.job, requestKey=""))
    try:
        sha = compare.plan_digest(plan_from_data(job.get("plan")).ops)
    except JobError:
        sha, same = None, False
    return {"to": fixture_plan, "same": same, "exact": False, "sha256": sha, "numbersDiffering": differing,
            "largestRelative": worst, "tolerance": REGENERATION_TOLERANCE}


def corroborate(fixture: Fixture, ingate_measured: Dict[str, Any], ingate_ref: str, ingate_keys: Sequence[Any],
                revision: str, production: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Whether a separate production ``part.build`` and ``part.read`` of the fixture's job, on ANOTHER part, back the
    in-gate build's own read as a baseline: the production build's own read agrees with an independent read of its
    part (tied to that part by documentRef observations, in the state the build left), and with the in-gate build's
    own read. ``production`` holds ``job``, ``build``, ``read`` (service receipts), ``wholes`` (``build``, ``read``:
    the whole of a cut receipt) and ``observations`` (around the production read). The keys and the plan are recorded
    as they were submitted: a read key not made from the build's, or a plan made again elsewhere, is said, not
    hidden."""
    rec: Dict[str, Any] = {"given": False, "corroborates": False, "consistency": None, "problems": []}
    problems: List[str] = rec["problems"]
    production = production or {}
    if all(production.get(k) is None for k in ("job", "build", "read")):
        problems.append("no separate production part.build and part.read of this job were given, so the in-gate "
                        "build's own read is not corroborated by an independent read")
        return rec
    rec["given"] = True
    missing = [k for k in ("job", "build", "read") if production.get(k) is None]
    if missing:
        problems.append("the production " + ", ".join(missing) + " not given: give its job, build and read together")
    wholes = production.get("wholes") or {}
    job = production.get("job")
    key = job.get("requestKey") if isinstance(job, dict) else None
    rec["plan"] = _plan_nearness(job, fixture)
    if isinstance(job, dict) and not rec["plan"]["same"]:
        problems.append("the production job is not the fixture's job, even to the last places")
    p_built, env_b, why = job_result(production.get("build"), whole=wholes.get("build")) \
        if production.get("build") is not None else (None, {}, [])
    problems += [f"production part.build: {w}" for w in why]
    p_read, env_r, why = job_result(production.get("read"), whole=wholes.get("read")) \
        if production.get("read") is not None else (None, {}, [])
    problems += [f"production part.read: {w}" for w in why]
    read_key = (p_read or {}).get("requestKey")
    rec["requestKeys"] = {"build": key, "read": read_key,
                          "readKeyFromBuildKey": bool(key) and read_key == f"{key}-r1"}
    if key and read_key and read_key != f"{key}-r1":
        rec["requestKeys"]["note"] = ("the production read was sent under its own key, not one made from the build's: "
                                      "it is tied to the build's part by title and documentRef observations only")
    for name, k in (("production job", key), ("production read", read_key)):
        if k is not None and k in ingate_keys:
            problems.append(f"the {name} reuses request key {k!r} of the in-gate run")
    if key is not None and read_key == key:
        problems.append("the production read answers the production build's own request key")
    for name, envelope, given, entry in (("production part.build", env_b, production.get("build"), ENTRY_BUILD),
                                         ("production part.read", env_r, production.get("read"), ENTRY_READ)):
        if given is None:
            continue
        if envelope.get("attributed") is not True:
            problems.append(f"{name}: the receipt shows no grant's session: give the service's receipt itself, and "
                            "the whole of a cut outcome beside it")
        ext = envelope.get("extension") if isinstance(envelope.get("extension"), dict) else {}
        if not ext:
            problems.append(f"{name}: neither the receipt nor its whole names the extension entry that ran")
        elif (ext.get("id"), ext.get("entry")) != (LIBRARY_EXTENSION, entry):
            problems.append(f"{name}: made by {ext.get('id')}:{ext.get('entry')}, not {LIBRARY_EXTENSION}:{entry}")
    for name, result, kind in (("production part.build", p_built, ENTRY_BUILD),
                               ("production part.read", p_read, ENTRY_READ)):
        if result is None:
            continue
        library = result.get("library") if isinstance(result.get("library"), dict) else {}
        if result.get("job") != kind or result.get("ok") is not True:
            problems.append(f"{name}: the result is not a successful {kind} job's")
        if library.get("name") != LIBRARY_EXTENSION or library.get("form") != "library":
            problems.append(f"{name}: the result does not come from the {LIBRARY_EXTENSION} library")
        rev = str((result.get("solidworks") or {}).get("revision") or "")
        if rev != revision:
            problems.append(f"{name}: SolidWorks {rev or 'unknown'} answered, where the in-gate build ran on "
                            f"{revision}")
    if p_built is not None and key is not None and p_built.get("requestKey") != key:
        problems.append(f"production part.build answers request {p_built.get('requestKey')!r}, not the production "
                        f"job's {key!r}")
    p_title = str(((p_built or {}).get("document") or {}).get("title") or "")
    if p_read is not None and str(((p_read.get("document") or {}).get("title")) or "") != p_title:
        problems.append("the production read is not of the production build's part (another title)")
    p_ref = str(((env_b.get("document") or {}).get("documentRef")) or "")
    if p_ref and ingate_ref and p_ref == ingate_ref:
        problems.append(f"the production build and the in-gate change name the same part {p_ref}: they must be two "
                        "parts")
    seen, why = observations_of(production.get("observations"))
    problems += [f"the production read's {w}" for w in why]
    # The production stage is one caller under one grant too: its build, its read and the observations around it.
    proof = session_proof(PRODUCTION_RECEIPT_ROLES, production.get("build"), production.get("read"),
                          production.get("observations"))
    rec["sessions"] = {k: proof[k] for k in ("ok", "sessions", "notShown", "receipts")}
    problems += [f"production: {p}" for p in proof["problems"]]
    if proof["ok"] is None:
        problems += [f"production: {n}" for n in proof["notShown"]] or [
            "production: no receipt names the grant's session"]
    identity = document_identity(env_b, p_built, (("baseline", "production part.read", p_read, seen),))
    _hold_order(identity, (("baseline", production.get("observations"), production.get("read")),))
    rec["identity"] = identity
    problems += [f"production: {p}" for p in identity["problems"]]
    if p_built is not None and p_read is not None:
        m_build, bad_b = measure_csharp(p_built.get("read"), fixture.sketches)
        m_read, bad_r = measure_csharp(p_read.get("read"), fixture.sketches)
        problems += [f"production part.build: {b}" for b in bad_b] + [f"production part.read: {b}" for b in bad_r]
        consistency = _consistency(m_build, m_read, "the production build's own read against its independent read") \
            + _consistency(m_build, ingate_measured, "the production build's own read against the in-gate build's "
                                                     "own read")
        for what, m in (("the production build's own read", m_build), ("the production read", m_read)):
            gaps = [k for k in COMPARED_MEASUREMENTS if k not in m]
            if gaps:
                consistency.append(f"{what} lacks {', '.join(gaps)}, so it cannot corroborate them")
        if m_read.get("rebuildStatus") not in (0, None):
            consistency.append(f"the production read finds its part waiting for a rebuild (NeedsRebuild2 "
                               f"{m_read['rebuildStatus']})")
        rec["consistency"] = consistency
        rec["measurements"] = {"build": m_build, "read": m_read}
        problems += consistency
    rec["service"] = {"build": env_b, "read": env_r}
    rec["corroborates"] = not problems
    return rec


# -- document state observations, by the caller already connected -----------------------------------------------------


def observe_arguments(ref: str) -> Dict[str, Any]:
    """``sw_query`` (service ``runQuery``) arguments that observe ``ref``: one read of that part only, so SW-Agent
    returns its ``observation`` (documentRef, configuration, stamp, dirty, stateToken)."""
    if not isinstance(ref, str) or not DOCUMENT_REF.fullmatch(ref):
        raise ValueError(f"{ref!r} is not a documentRef (document:<32 hex>) to observe.")
    return {"code": OBSERVE_CODE.format(ref=ref), "observeDocument": ref, "timeoutSeconds": 60}


class ServiceObserver:
    """Observations through the service caller that is already connected and holds the grant: ``runQuery``
    (``sw_query``) with ``observeDocument`` on the same pipe, under the same grant, so every receipt of the run names
    one agent session. The transport must have agreed ``runQuery`` in its hello."""

    via = "service runQuery"

    def __init__(self, transport: Any, wait: float = 120.0):
        self.transport, self.wait = transport, wait

    def check(self) -> Optional[str]:
        """Why this observer cannot run (said before anything is sent), or None."""
        if "runQuery" not in tuple(getattr(self.transport, "operations", ()) or ()):
            return "the service caller did not agree runQuery in its hello, so it cannot observe the part"
        return None

    def observe(self, ref: str, key: str) -> Dict[str, Any]:
        return receipt_of(self.transport.run_operation("runQuery", observe_arguments(ref), request_key=key,
                                                       wait_seconds=self.wait))

    def close(self) -> None:
        """The transport is the run's; it is closed there."""


class ShimObserver:
    """Observations through SW-Agent's shim (``SwAgent.Shim.exe``) as an MCP client: ``sw_query`` with
    ``observeDocument``. For a run whose service caller cannot agree ``runQuery``. Its receipts carry no
    ``sessionLabel`` (the shim's MCP session is not the grant's), so :func:`session_proof` labels each one as no
    same-grant proof and never passes a check that needs one caller under one grant. ``factory(argv)`` makes the
    ``jobs.transport.ShimTransport`` (tests pass their own)."""

    via = "shim sw_query"

    def __init__(self, argv: Sequence[str], wait: float = 120.0, factory: Optional[Callable[..., Any]] = None):
        from gear_generator.jobs.transport import ShimTransport  # noqa: PLC0415 - only a live run starts a shim
        self.transport = (factory or (lambda a: ShimTransport(a, client_name="gear-generator-m1-observer",
                                                              client_version=__version__)))(list(argv))
        self.wait = wait
        self.started = False

    def check(self) -> Optional[str]:
        try:
            self.transport.start()
        except Exception as exc:  # noqa: BLE001 - the shim could not start: said, nothing sent
            return f"SW-Agent's shim could not be started as an observer: {scrub(str(exc))}"
        self.started = True
        return None

    def observe(self, ref: str, key: str) -> Dict[str, Any]:
        answer = self.transport.call("sw_query", observe_arguments(ref), timeout=self.wait)
        if answer.pending and isinstance(answer.payload.get("id"), str):
            answer = self.transport.settle(answer.payload["id"], wait_seconds=self.wait)
        return {"via": self.via, "requestKey": key, "outcome": dict(answer.whole())}

    def close(self) -> None:
        if self.started:
            self.transport.close()


def observe(observer: Any, ref: str, key: str, path: str) -> Optional[Dict[str, Any]]:
    """One observation of ``ref`` written to ``path`` (scrubbed, never over a file); None when it did not come."""
    try:
        receipt = observer.observe(ref, key)
    except Exception as exc:  # noqa: BLE001 - said; the read and the evidence go on without it
        print(f"observation {key}: {type(exc).__name__}: {scrub(str(exc))}")
        return None
    write_new(path, receipt)
    seen, why = observations_of(receipt)
    print(f"observation {key}: " + (f"stamp {seen[0]['stamp']}, dirty {seen[0]['dirty']}" if seen else
                                    "; ".join(why) or "none") + f" -> {path}")
    return receipt


JOB_ULID = re.compile(r"j_[0-7][0-9A-HJKMNP-TV-Z]{25}")


def bracket_order(observations: Any, read_receipt: Any) -> Tuple[Optional[bool], str]:
    """Whether the receipts show the first observation was taken before the read and the last after it: a service
    job's id is ``j_`` and a ULID, which orders by the moment SW-Agent recorded the job. ``(None, why)`` when they
    cannot show it (bare observations, or a shim's inline answers, carry no job id): then the order rests on the
    files' own order, and that is said."""
    items = observations if isinstance(observations, list) else [observations] if observations is not None else []
    ids = [o.get("id") if isinstance(o, dict) else None for o in items]
    read_id = read_receipt.get("id") if isinstance(read_receipt, dict) else None
    if len(ids) < 2 or not all(isinstance(i, str) and JOB_ULID.fullmatch(i) for i in ids) \
            or not (isinstance(read_id, str) and JOB_ULID.fullmatch(read_id)):
        return None, "not shown by job ids (the observations or the read carry none): taken in the order given"
    if ids[0][2:] < read_id[2:] < ids[-1][2:]:
        return True, f"job ids {ids[0]} < {read_id} < {ids[-1]}"
    return False, f"the observations' job ids ({ids[0]}, {ids[-1]}) do not bracket the read's ({read_id})"


def _hold_order(identity: Dict[str, Any], reads: Sequence[Tuple[str, Any, Any]]) -> None:
    """Record on each observed read of ``identity`` whether the receipts show the observations bracket it
    (:func:`bracket_order`), and untie the identity when they show they do not."""
    for key, observed, receipt in reads:
        rec = identity.get(key)
        if observed is None or receipt is None or not isinstance(rec, dict) or not rec.get("observations"):
            continue
        ordered, said = bracket_order(observed, receipt)
        rec["order"] = said
        if ordered is False:
            identity["problems"].append(f"{key}: {said}")
            identity["tied"] = False


def sessions_of(*receipts: Any) -> List[str]:
    """The agent session labels the given service receipts (or lists of them) name, in order, each once. A receipt
    that names none is skipped HERE: this lists labels only. Whether every receipt ran under one grant is
    :func:`session_proof`'s to say."""
    out: List[str] = []
    for item in receipts:
        for receipt in item if isinstance(item, list) else [item]:
            label = receipt.get("sessionLabel") if isinstance(receipt, dict) else None
            if isinstance(label, str) and label and label not in out:
                out.append(label)
    return out


SHIM_NO_GRANT = ("observed through SW-Agent's shim (sw_query over its own MCP session): no proof it ran under the "
                 "service caller's grant")
BARE_NO_GRANT = "a bare observation, not a service receipt: it names no session, so no proof it ran under the grant"


IN_GATE_RECEIPT_ROLES = ("the isolated change", "observation 1", "part.read (after the edit)", "observation 2")
PRODUCTION_RECEIPT_ROLES = ("production part.build", "production observation 1", "production part.read",
                            "production observation 2")
RECEIPT_FIELDS = ("id", "state", "operation", "requestKey")


def _receipt_row(what: str, receipt: Any, query: bool) -> Dict[str, Any]:
    receipt = receipt if isinstance(receipt, dict) else {}
    outcome = receipt.get("outcome")
    outcome = outcome if isinstance(outcome, dict) else {}
    label = receipt.get("sessionLabel")
    if receipt.get("via") == ShimObserver.via:
        kind = "shim"
    elif isinstance(receipt.get("outcome"), dict):
        kind = "service"
    elif query and ("observation" in receipt or "stateToken" in receipt):
        kind = "bare"
    else:
        kind = "unattributed"
    row = {"what": what, "kind": kind, "session": label if kind == "service" else None}
    row.update({k: receipt[k] for k in RECEIPT_FIELDS if k in receipt})
    if "ok" in receipt:
        row["serviceOk"] = receipt["ok"]
    if "ok" in outcome:
        row["outcomeOk"] = outcome["ok"]
    if query:
        observation = outcome.get("observation")
        row["observation"] = {k: observation.get(k) for k in OBSERVATION_KEYS} \
            if isinstance(observation, dict) else None
    return row


def _receipt_judgement(rows: Any, roles: Sequence[str]) -> Dict[str, Any]:
    """Judge the exact four receipt roles of a build/change and its bracketed read."""
    out = {"ok": False, "sessions": [], "problems": [], "notShown": [], "receipts": rows}
    problems, missing = out["problems"], out["notShown"]
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows) or [
            r.get("what") for r in rows] != list(roles):
        problems.append("the receipt roles must be the build or change, observation 1, read, and observation 2")
        return out
    for n, (row, role) in enumerate(zip(rows, roles)):
        query = n in (1, 3)
        kind = row.get("kind")
        if kind in ("shim", "bare") and query:
            missing.append(f"{role}: {SHIM_NO_GRANT if kind == 'shim' else BARE_NO_GRANT}")
            continue
        if kind != "service":
            missing.append(f"{role}: no service receipt was recorded")
            continue
        label = row.get("session")
        if not isinstance(label, str) or not label:
            problems.append(f"{role}: the receipt names no agent session")
        elif label not in out["sessions"]:
            out["sessions"].append(label)
        expected = {"state": "done", "operation": "runQuery" if query else "runExtensionJob",
                    "serviceOk": True, "outcomeOk": True}
        for k, v in expected.items():
            value = row.get(k)
            if k not in row:
                missing.append(f"{role}: the receipt does not show {k}")
            elif type(value) is not type(v) or value != v:
                problems.append(f"{role}: the receipt does not show a successful terminal {expected['operation']} "
                                f"({k} is {value!r})")
        for k, pattern in (("id", JOB_ULID), ("requestKey", None)):
            value = row.get(k)
            if k not in row:
                missing.append(f"{role}: the receipt does not show its {k}")
            elif not isinstance(value, str) or not value.strip() or (pattern and not pattern.fullmatch(value)):
                problems.append(f"{role}: the receipt has an invalid {k}")
        if query:
            observation = row.get("observation")
            _, bad = observations_of(observation)
            if not isinstance(observation, dict) or bad:
                problems.append(f"{role}: the successful query receipt has no valid observeDocument observation")
    if len(out["sessions"]) > 1:
        problems.append(f"the receipts name {len(out['sessions'])} agent sessions: one caller under one grant "
                        "runs them all")
    ids = [r.get("id") for r in rows]
    if all(isinstance(i, str) and JOB_ULID.fullmatch(i) for i in ids) and ids != sorted(set(ids)):
        problems.append("the service job ids do not show build or change < observation 1 < read < observation 2")
    keys = [r.get("requestKey") for r in rows if isinstance(r.get("requestKey"), str)]
    if len(set(keys)) != len(keys):
        problems.append("more than one receipt uses the same request key")
    out["ok"] = False if problems else None if missing else True
    return out


def session_proof(roles: Sequence[str], build: Any, read: Any, observations: Any) -> Dict[str, Any]:
    """Keep the terminal service fields and both observations, so the same check can run offline."""
    observed = observations if isinstance(observations, list) else [] if observations is None else [observations]
    if len(observed) > 2:
        result = _receipt_judgement([], roles)
        result["problems"].append("exactly two observations must bracket the read")
        return result
    first, second = (observed + [None, None])[:2]
    rows = [_receipt_row(role, receipt, n in (1, 3))
            for n, (role, receipt) in enumerate(zip(roles, (build, first, read, second)))]
    return _receipt_judgement(rows, roles)


def _stored_receipt_problems(proof: Any, roles: Sequence[str], service: Any, read_key: str,
                             identity: Any, identity_key: str) -> List[str]:
    """Recheck the four stored roles and bind them to the service and document records used in comparison."""
    proof = proof if isinstance(proof, dict) else {}
    judged = _receipt_judgement(proof.get("receipts"), roles)
    if judged["ok"] is not True:
        return judged["problems"] + judged["notShown"]
    rows = judged["receipts"]
    problems = []
    if proof.get("ok") is not True or proof.get("sessions") != judged["sessions"] or proof.get("notShown") != []:
        problems.append("the stored session verdict conflicts with the four receipt roles")
    service = service if isinstance(service, dict) else {}
    for key, row in (("build", rows[0]), (read_key, rows[2])):
        envelope = service.get(key)
        if not isinstance(envelope, dict) or any(envelope.get(k) != row[k] for k in RECEIPT_FIELDS) \
                or envelope.get("sessionLabel") != row["session"] or envelope.get("ok") is not True \
                or envelope.get("serviceOk") is not True:
            problems.append(f"{row['what']}: the stored receipt conflicts with or is missing from the service record")
    identity = identity if isinstance(identity, dict) else {}
    read = identity.get(identity_key)
    read = read if isinstance(read, dict) else {}
    observations = [{key: r["observation"].get(key) for key in OBSERVATION_KEYS} for r in (rows[1], rows[3])]
    if observations[0] != observations[1] or read.get("observations") != 2 or read.get("stable") is not True \
            or observations[0] != {k: identity.get(k) if k == "documentRef" else read.get(k)
                                   for k in OBSERVATION_KEYS}:
        problems.append("the two receipt observations do not agree with the document identity record")
    return problems


# -- the grant, minted for the caller already connected -------------------------------------------------------------

GRANT_CLOCK_SLACK = 2.0     # seconds: a file system's timestamp granularity (FAT keeps two)


def take_grant(path: str, seconds: float, since: float, *, consume: bool = True,
               sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic
               ) -> Tuple[Optional[str], str]:
    """The grant minted for THIS caller: the text of ``path`` once a file is there that was written at or after
    ``since`` (``time.time()`` when this caller had connected; SW-Agent mints a grant only for a connected service, and
    the first owner to present it binds it), waited for up to ``seconds``. A file written before that is another
    caller's grant and is never taken. Once read it is consumed (deleted), so no later process presents it. Returns
    the grant (None when none came) and a sentence saying what happened."""
    end = clock() + seconds
    stale = False
    while True:
        try:
            written = os.stat(path).st_mtime
            if written + GRANT_CLOCK_SLACK >= since:
                with open(path, "r", encoding="utf-8-sig") as handle:
                    text = handle.read().strip()
                if text:
                    note = "the grant file was written after this caller connected"
                    if consume:
                        try:
                            os.remove(path)
                            note += " and is consumed (deleted)"
                        except OSError as exc:
                            note += f"; it could not be deleted ({type(exc).__name__}): delete it by hand"
                    return text, note
            else:
                stale = True
        except FileNotFoundError:
            pass
        if clock() >= end:
            return None, ("the grant file there was written before this caller connected (another caller's grant), "
                          "and no new one came" if stale else "no grant file came")
        sleep(min(1.0, max(0.0, end - clock())))


# -- what ran: the staged packages and the sources, measured, not taken from Git HEAD -------------------------------

STAGE_SUMMARY_SCHEMA = "gear-generator/m1-isolated-edit-stage"     # stage-isolated-edit.ps1 -Summary
SHARED_WORKER_FILES = ("worker/GearGenerator.Worker.dll", "worker/GearGenerator.Jobs.dll")
QUALIFICATION_WORKER_FILE = "worker/GearGenerator.Qualification.dll"
STAGE_LIMIT = ("The hashes are of the package folders SW-Agent loads development copies from, read before the first "
               "job and after the last. A worker that loaded an earlier copy and was not recycled would run that copy: "
               "the receipts cannot show which bytes a worker loaded.")


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def package_hashes(folder: str) -> Dict[str, Any]:
    """A staged development package as SW-Agent loads it: SHA-256 of ``extension.json`` and of every file in
    ``worker/``, and the manifest's id, version and entries. Raises OSError or ValueError."""
    files = {"extension.json": _sha256_file(os.path.join(folder, "extension.json"))}
    worker = os.path.join(folder, "worker")
    for name in sorted(os.listdir(worker)):
        if os.path.isfile(os.path.join(worker, name)):
            files[f"worker/{name}"] = _sha256_file(os.path.join(worker, name))
    manifest, _ = load_file(os.path.join(folder, "extension.json"))
    worker_part = manifest.get("worker") if isinstance(manifest, dict) and isinstance(manifest.get("worker"), dict) \
        else {}
    return {"files": files, "manifest": {
        "id": manifest.get("id") if isinstance(manifest, dict) else None,
        "version": manifest.get("version") if isinstance(manifest, dict) else None,
        "entries": [e.get("name") for e in worker_part.get("entries") or [] if isinstance(e, dict)]}}


def measure_packages(packages: Dict[str, str]) -> Dict[str, Any]:
    """:func:`package_hashes` of each ``{extension id: folder}``; one that cannot be read is its error sentence."""
    out: Dict[str, Any] = {}
    for pid, folder in packages.items():
        try:
            out[pid] = package_hashes(folder)
        except (OSError, ValueError) as exc:
            out[pid] = f"not readable ({type(exc).__name__})"
    return out


STAGED_SCHEMA = "gear-generator/m1-staged-packages"
STAGED_SCHEMA_VERSION = 2
IN_GATE_PACKAGES = (LIBRARY_EXTENSION, ISOEDIT_EXTENSION)   # what an in-gate run must have measured, both times
SUMMARY_KEPT = ("schema", "schemaVersion", "extension", "entry", "files", "productionManifestSha256")
SHA256_HEX = re.compile(r"[0-9a-fA-F]{64}")


def _sha256(value: Any) -> bool:
    return isinstance(value, str) and SHA256_HEX.fullmatch(value) is not None


def _measured(value: Any) -> Optional[Dict[str, Any]]:
    """One package's measurement as :func:`package_hashes` makes it ({files: {name: sha256}, manifest}), or None."""
    if isinstance(value, dict) and isinstance(value.get("files"), dict) and all(
            isinstance(k, str) and isinstance(v, str) for k, v in value["files"].items()):
        return value
    return None


def _not_measured(b: Any, a: Any) -> str:
    def said(x: Any, when: str) -> str:
        return x if isinstance(x, str) else f"{when}: " + ("ok" if _measured(x) else "not measured")
    return f"({said(b, 'before')}; {said(a, 'after')})"


def _package_rules(measured: Dict[str, Any], summary: Any) -> List[str]:
    """The rules on ONE measurement of the staged packages (``{id: package_hashes}``): each manifest's id its own; the
    isolated-edit package holding exactly the qualification DLL and byte-identical copies of the production package's
    worker DLLs; and the stage summary, when given, naming the isolated-edit package's files and the production
    manifest it was made from."""
    problems: List[str] = []
    for pid, m in sorted(measured.items()):
        if _measured(m) is None:
            continue
        files = m["files"]
        needed_files = {"extension.json"}
        if pid in IN_GATE_PACKAGES:
            needed_files.update(SHARED_WORKER_FILES)
        if pid == ISOEDIT_EXTENSION:
            needed_files.add(QUALIFICATION_WORKER_FILE)
        for name in sorted(needed_files | set(files)):
            if not _sha256(files.get(name)):
                problems.append(f"{pid}: {name} has no valid SHA-256 digest")
        manifest = m.get("manifest") if isinstance(m.get("manifest"), dict) else {}
        if manifest.get("id") != pid:
            problems.append(f"{pid}: the package's manifest is {manifest.get('id')!r}")
        version, entries = manifest.get("version"), manifest.get("entries")
        needed_entries = {ISOEDIT_ENTRY} if pid == ISOEDIT_EXTENSION else {ENTRY_BUILD, ENTRY_READ} \
            if pid == LIBRARY_EXTENSION else set()
        if not isinstance(version, str) or not version.strip():
            problems.append(f"{pid}: the package's manifest has no version")
        if not isinstance(entries, list) or not all(isinstance(e, str) and e.strip() for e in entries) \
                or len(entries) != len(set(entries)) or not needed_entries.issubset(entries):
            problems.append(f"{pid}: the package's manifest has invalid entries")
    iso, prod = _measured(measured.get(ISOEDIT_EXTENSION)), _measured(measured.get(LIBRARY_EXTENSION))
    if iso is not None:
        held = sorted(k for k in iso["files"] if k.startswith("worker/"))
        if held != sorted((QUALIFICATION_WORKER_FILE,) + SHARED_WORKER_FILES):
            problems.append(f"{ISOEDIT_EXTENSION}: its worker folder holds {held}, not the qualification DLL and the "
                            "two production DLLs")
        if prod is not None and any(iso["files"].get(f) != prod["files"].get(f) for f in SHARED_WORKER_FILES):
            problems.append(f"{ISOEDIT_EXTENSION}: its GearGenerator.Worker.dll or GearGenerator.Jobs.dll is not "
                            f"byte-identical to the {LIBRARY_EXTENSION} package's")
    if summary is not None:
        s = summary if isinstance(summary, dict) else {}
        if s.get("schema") != STAGE_SUMMARY_SCHEMA or type(s.get("schemaVersion")) is not int \
                or s["schemaVersion"] != 1 or s.get("extension") != ISOEDIT_EXTENSION or s.get("entry") != ISOEDIT_ENTRY:
            problems.append(f"the stage summary is not {STAGE_SUMMARY_SCHEMA} for {ISOEDIT_EXTENSION}")
        elif iso is None:
            problems.append("the stage summary cannot be held to the package: the package was not measured")
        elif s.get("files") != iso["files"]:
            problems.append("the stage summary's files are not what the isolated-edit package held at the run")
        production_manifest = s.get("productionManifestSha256")
        if not _sha256(production_manifest):
            problems.append("the stage summary has no valid production manifest SHA-256 digest")
        elif prod is not None and production_manifest != prod["files"].get("extension.json"):
            problems.append("the stage summary was made from another production manifest than the one staged")
    return problems


def _run_rules(before: Dict[str, Any], after: Dict[str, Any], required: Sequence[str]) -> List[str]:
    """The rules on the two measurements: every package named measured before the first job AND after the last, and
    the same both times."""
    problems: List[str] = []
    for pid in sorted(set(before) | set(after) | set(required)):
        b, a = before.get(pid), after.get(pid)
        if _measured(b) is None or _measured(a) is None:
            problems.append(f"{pid}: the staged package was not measured both before the first job and after the last "
                            + _not_measured(b, a))
        elif a != b:
            problems.append(f"{pid}: the staged package changed during the run")
    return problems


def staged_record(before: Dict[str, Any], after: Dict[str, Any], summary: Any = None,
                  required: Sequence[str] = ()) -> Dict[str, Any]:
    """What was staged, measured before the first job and after the last (:func:`measure_packages`), and held to the
    stage script's ``-Summary`` when one is given. BOTH measurements are kept (``packages[id].before`` and ``.after``)
    so that :func:`judge_staged` can run every rule again on them offline; ``files``, ``manifest`` and
    ``unchangedDuringRun`` beside them are derived for a reader and are themselves held to the measurements there.
    ``verified`` when every package named in ``required`` was measured both times, unchanged, its manifest id its own;
    for the isolated-edit package, holding exactly the qualification DLL and byte-identical copies of the production
    package's worker DLLs; and the summary, when given, saying so too."""
    packages: Dict[str, Any] = {}
    for pid in sorted(set(before) | set(after) | set(required)):
        b, a = before.get(pid), after.get(pid)
        packages[pid] = {"before": b, "after": a,
                         "files": b.get("files") if _measured(b) else None,
                         "manifest": b.get("manifest") if _measured(b) else None,
                         "unchangedDuringRun": _measured(a) is not None and _measured(b) is not None and a == b}
    problems = _run_rules(before, after, required) + _package_rules(
        {pid: b for pid, b in before.items() if _measured(b)}, summary)
    kept_summary = None
    if summary is not None:
        s = summary if isinstance(summary, dict) else {}
        kept_summary = {k: s.get(k) for k in SUMMARY_KEPT}
    return {"schema": STAGED_SCHEMA, "schemaVersion": STAGED_SCHEMA_VERSION, "packages": packages,
            "summary": kept_summary, "required": list(required), "problems": problems,
            "verified": not problems and all(pid in packages for pid in required), "limit": STAGE_LIMIT}


LEGACY_STAGED_LIMIT = (
    "An earlier staged record (before schema gear-generator/m1-staged-packages version 2) keeps each package's hashes "
    "as measured BEFORE the first job, and only a true/false flag for whether they were the same after the last. The "
    "measurement after the run was not kept, so whether the packages were unchanged during the run cannot be worked "
    "out again offline, and that record's own 'verified' is not taken.")


def judge_staged(staged: Any, required: Sequence[str] = ()) -> Dict[str, Any]:
    """Every staged-package rule run again on what ``staged`` stored, never on its own ``verified`` or ``problems``.

    ``required`` is added to the record's own ``required`` (an in-gate run passes :data:`IN_GATE_PACKAGES`). Returns
    ``{"form", "ok", "problems", "recomputed", "notShown", "limit"}``: ``ok`` True only for a version-2 record whose
    measurements before and after pass every rule and whose derived fields and own verdict agree with them; False when
    any rule fails or the record contradicts itself; None (never passed) when the record is of an earlier form that
    cannot be checked again, in which case ``recomputed`` says what WAS checked again from its before-run hashes, and
    ``notShown`` what cannot be."""
    out: Dict[str, Any] = {"form": None, "ok": False, "problems": [], "recomputed": [], "notShown": [],
                           "limit": STAGE_LIMIT}
    problems: List[str] = out["problems"]
    if not isinstance(staged, dict) or not isinstance(staged.get("packages"), dict):
        out["form"] = "not a staged record"
        problems.append("the staged record is not a JSON object with its packages")
        return out
    packages = staged["packages"]
    stored_required = [r for r in staged.get("required") or [] if isinstance(r, str)]
    need = sorted(set(stored_required) | set(required))
    summary = staged.get("summary")
    said_verified = staged.get("verified") is True and not staged.get("problems")
    if staged.get("schema") == STAGED_SCHEMA and type(staged.get("schemaVersion")) is int \
            and staged["schemaVersion"] == STAGED_SCHEMA_VERSION:
        out["form"] = "measured before the first job and after the last (schema version 2)"
        before = {pid: p.get("before") for pid, p in packages.items() if isinstance(p, dict) and "before" in p}
        after = {pid: p.get("after") for pid, p in packages.items() if isinstance(p, dict) and "after" in p}
        problems += _run_rules(before, after, need)
        problems += _package_rules({pid: b for pid, b in before.items() if _measured(b)}, summary)
        for pid, p in sorted(packages.items()):
            b, a = (p.get("before"), p.get("after")) if isinstance(p, dict) else (None, None)
            derived = {"files": b.get("files") if _measured(b) else None,
                       "manifest": b.get("manifest") if _measured(b) else None,
                       "unchangedDuringRun": _measured(a) is not None and _measured(b) is not None and a == b}
            if not isinstance(p, dict) or any(p.get(k) != v for k, v in derived.items()):
                problems.append(f"{pid}: the record's files, manifest or unchangedDuringRun are not what its own "
                                "measurements before and after give")
        if not problems and not said_verified:
            problems.append("the record's writer did not call it verified, where its measurements pass every rule: "
                            "it contradicts itself")
        if not problems:
            out["recomputed"].append(
                "every package measured before the first job and after the last, the same both times; manifests their "
                "own; the isolated-edit package exactly the qualification DLL and byte-identical production DLLs"
                + ("; held to the stage summary" if summary is not None else ""))
        out["ok"] = not problems
        return out
    if "schema" in staged or "schemaVersion" in staged or any(
            isinstance(p, dict) and ("before" in p or "after" in p) for p in packages.values()):
        out["form"] = "unrecognized staged record"
        problems.append("the staged record does not have the expected schema and version")
        return out
    # An earlier record: what it kept is the measurement before the run, and a flag.
    out["form"] = "an earlier record: before-run hashes and an unchangedDuringRun flag only"
    out["limit"] = LEGACY_STAGED_LIMIT
    before = {pid: {"files": p.get("files"), "manifest": p.get("manifest")} for pid, p in packages.items()
              if isinstance(p, dict) and isinstance(p.get("files"), dict)}
    for pid in need:
        if _measured(before.get(pid)) is None:
            problems.append(f"{pid}: the staged package's hashes before the run are not in the record")
    rules = _package_rules(before, summary)
    problems += rules
    for pid, p in sorted(packages.items()):
        if isinstance(p, dict) and p.get("unchangedDuringRun") is not True:
            problems.append(f"{pid}: the record itself says the package was not shown unchanged during the run")
    if staged.get("verified") is not True or staged.get("problems"):
        problems.append("the record's writer did not call it verified: "
                        + "; ".join(map(str, staged.get("problems") or ["no reason kept"])))
    if not rules:
        out["recomputed"].append(
            "from the hashes before the run: " + ", ".join(sorted(before)) + " measured; manifests their own; "
            "the isolated-edit package exactly the qualification DLL and byte-identical production DLLs"
            + ("; held to the stage summary" if summary is not None else ""))
    out["notShown"].append("whether the staged packages were unchanged from before the first job to after the last: "
                           "the record keeps no measurement after the run, only a flag that cannot be checked again")
    out["ok"] = False if problems else None
    return out


def staged_sentence(judged: Dict[str, Any]) -> str:
    """One line for a check's detail: what was recomputed, what failed, what cannot be shown."""
    parts = list(judged.get("problems") or [])
    parts += [f"recomputed {r}" for r in judged.get("recomputed") or []] if judged.get("ok") is not True else []
    parts += [f"not shown: {n}" for n in judged.get("notShown") or []]
    return f"{judged.get('form')}: " + "; ".join(parts) if parts else str(judged.get("form"))


def source_hashes() -> Dict[str, Any]:
    """SHA-256 of the files that judge the evidence and of the probe's C# sources, as they are on disk when the evidence
    is written. Git HEAD is recorded beside them, never in their place: it says nothing of an untracked or changed
    file, and the probe's files may be both."""
    names = ["probe/csharp/parts_qualification.py", "probe/csharp/compare.py", "probe/csharp/reference.py",
             "probe/csharp/qualification/isolated_edit.py", "probe/csharp/qualification/stage-isolated-edit.ps1",
             "csharp/GearGenerator.Worker/extension.json"]
    folder = os.path.join(REPO, "probe", "csharp", "qualification", "GearGenerator.Qualification")
    if os.path.isdir(folder):
        names += [f"probe/csharp/qualification/GearGenerator.Qualification/{n}" for n in sorted(os.listdir(folder))
                  if n.endswith((".cs", ".csproj"))]
    files: Dict[str, Optional[str]] = {}
    for name in names:
        try:
            files[name] = _sha256_file(os.path.join(REPO, *name.split("/")))
        except OSError:
            files[name] = None
    return {"gitHead": reference._git_head(), "files": files,  # noqa: SLF001
            "note": "Git HEAD is recorded only beside the files' own hashes: the probe's files may be uncommitted."}


def csharp_evidence(fixture: Fixture, submitted: Dict[str, Any], build_receipt: Any, read_receipt: Any,
                    edit_receipt: Any, edit: Optional[Dict[str, str]], method: str, attested: bool,
                    timings: Optional[Dict[str, Any]] = None, *, wholes: Optional[Dict[str, Any]] = None,
                    observations: Any = None, edit_observations: Any = None, edit_write: Any = None,
                    edit_request: Any = None, corroboration: Optional[Dict[str, Any]] = None,
                    staged: Optional[Dict[str, Any]] = None, edit_calls: Any = None) -> Dict[str, Any]:
    """The C# side's evidence for one fixture from the service's receipts. Nothing missing is filled in.

    ``wholes`` holds the whole outcome of a cut receipt, by "build", "read" and "editRead" (the content of its
    ``fullResultPath``). ``observations`` and ``edit_observations`` are the SW-Agent observations of the part taken
    before and after the baseline read and the read after the edit (:func:`document_identity`). The edit is made
    either ``"by hand"`` with ``attested`` (the operator says so), or by ``"sw-agent"`` with ``edit_write`` (its
    receipt) and ``edit_request`` (:func:`sw_agent_edit`), or ``"in-gate"`` by the isolated-edit probe: three
    provenances, each recorded as what it is.

    In-gate, ``build_receipt`` is the isolated change's receipt (its result is the production part.build's), there is
    no baseline read of that part (``read_receipt`` is None): the baseline is the build's own read, and
    ``corroboration`` (:func:`corroborate`'s ``production``) must back it with a separate production build and read of
    the job; the edit's provenance is :func:`in_gate_edit`; every receipt of the run, each observation included, names
    one agent session (:func:`session_proof`: an observation through the shim, or bare, cannot, and the evidence is
    then incomplete, never complete); and ``staged`` (:func:`staged_record`) must show which binaries were staged, as
    :func:`judge_staged` works it out again from the stored measurements. ``edit_calls`` is worker-log text holding the
    in-gate entry's edit-call line (:func:`in_gate_edit_calls`); without it, that the edit's own calls are not shown is
    a missing fact, and the edit rests on the observed read after it. Off the in-gate path a missing or unverified
    ``staged`` is named in ``missingFacts`` and does not make the evidence incomplete."""
    problems: List[str] = []
    missing_facts: List[str] = []
    in_gate = method == EDIT_IN_GATE
    if in_gate and read_receipt is not None:
        problems.append("An in-gate edit has no baseline read of its own part: give a separate production build and "
                        "read as the corroboration, not as the baseline read.")
        read_receipt = None
    wholes = wholes or {}
    plan_record, plan_equivalence = fixture.plan_record(), None
    if dict(submitted, requestKey="") != dict(fixture.job, requestKey=""):
        # A job made again on another Python (Windows') can differ from the fixture's in the last places only: the
        # C# side then built that plan, which is recorded as built, beside how near it is to the fixture's.
        same, differing, worst = same_job(dict(submitted, requestKey=""), dict(fixture.job, requestKey=""))
        try:
            sent_plan = plan_from_data(submitted.get("plan"))
        except JobError:
            sent_plan, same = None, False
        if same and sent_plan is not None:
            plan_record = {"kind": sent_plan.kind, "recipe": sent_plan.recipe, "opCount": len(sent_plan.ops),
                           "sha256": compare.plan_digest(sent_plan.ops)}
            plan_equivalence = {"to": compare.plan_digest(fixture.plan.ops), "same": True, "exact": False,
                                "numbersDiffering": differing, "largestRelative": worst,
                                "tolerance": REGENERATION_TOLERANCE, "of": "the job submitted"}
        else:
            problems.append("The job submitted is not the fixture's job (plan, expectations or library differ).")
    sent_key = submitted.get("requestKey")
    built, build_env, why = job_result(build_receipt, whole=wholes.get("build"))
    problems += [f"part.build: {w}" for w in why]
    read, read_env, why = job_result(read_receipt, whole=wholes.get("read")) if read_receipt is not None \
        else (None, {}, [] if in_gate else ["not given"])
    problems += [f"part.read (baseline): {w}" for w in why]
    after, edit_env, why = job_result(edit_receipt, whole=wholes.get("editRead")) if edit_receipt is not None \
        else (None, {}, ["not given"])
    problems += [f"part.read (after the edit): {w}" for w in why]
    for name, envelope, given, whole in (
            ("part.build", build_env, build_receipt is not None, "build"),
            ("part.read (baseline)", read_env, read_receipt is not None, "read"),
            ("part.read (after the edit)", edit_env, edit_receipt is not None, "editRead")):
        if given and envelope.get("attributed") is not True:
            problems.append(f"{name}: the receipt does not show the job ran through SW-Agent's service under a grant "
                            "(no session named): give the service's receipt, not the bare result")
        if wholes.get(whole) is not None and envelope.get("wholeFrom") != "given":
            problems.append(f"{name}: a whole result was given for a receipt that was not cut, or it was not used")
    keys = [(n, r.get("requestKey")) for n, r in (("part.build", built), ("part.read (baseline)", read),
                                                    ("part.read (after the edit)", after)) if r is not None]
    seen: Dict[Any, str] = {}
    for name, key in keys:
        if key in seen:
            problems.append(f"{name} answers request {key!r}, as {seen[key]} does: each job needs its own key")
        seen.setdefault(key, name)
    revision = str(((built or {}).get("solidworks") or {}).get("revision") or "unknown")
    data = _skeleton(CSHARP, fixture, revision)
    data["plan"] = plan_record
    if plan_equivalence is not None:
        data["planEquivalence"] = plan_equivalence

    for name, result, kind in (("part.build", built, ENTRY_BUILD), ("part.read (baseline)", read, ENTRY_READ),
                               ("part.read (after the edit)", after, ENTRY_READ)):
        if result is None:
            continue
        if result.get("job") != kind:
            problems.append(f"{name}: the result is a {result.get('job')!r} job's")
        if result.get("requestKey") != sent_key and kind == ENTRY_BUILD:
            problems.append(f"{name}: the result answers request {result.get('requestKey')!r}, not the job sent")
        library = result.get("library") if isinstance(result.get("library"), dict) else {}
        if library.get("name") != parts.LIBRARY_NAME or library.get("form") != "library":
            problems.append(f"{name}: the result does not come from the installed {parts.LIBRARY_NAME} library "
                            "(library.form \"library\"): no snippet carries the library")
        rev = str((result.get("solidworks") or {}).get("revision") or "")
        if rev and rev != revision:
            problems.append(f"{name}: SolidWorks {rev} answered, where the build ran on {revision}")

    title = str(((built or {}).get("document") or {}).get("title") or "")
    path = str(((built or {}).get("document") or {}).get("path") or "")
    for name, result in (("part.read (baseline)", read), ("part.read (after the edit)", after)):
        other = str(((result or {}).get("document") or {}).get("title") or "")
        if result is not None and other != title:
            problems.append(f"{name} read a document other than the one the build made")
    done = (built or {}).get("done")
    data["document"] = {"title": title, "path": path, "saved": (built or {}).get("saved") not in ("", False, None),
                        "closedAfter": False}
    data["build"] = None if built is None else {
        "ok": built.get("ok"), "rebuilt": built.get("rebuilt"), "trig": built.get("trig"),
        "stoppedAt": built.get("stoppedAt"), "failures": built.get("failures"), "checks": built.get("checks"),
        "features": built.get("features"), "dimensions": built.get("dimensions"),
        "doneCount": done if _int(done) else len(done) if isinstance(done, list) else None}

    build_read, bad = measure_csharp((built or {}).get("read"), fixture.sketches)
    data["buildRead"] = {"measurements": build_read, "readErrors": (built or {}).get("readErrors") or {}}
    problems += [f"part.build: {b}" for b in bad] if built is not None else []
    if in_gate:
        # No separate job read this part before its edit: the baseline is the build's own read, said as such, and
        # backed (or not) by a separate production build and read of the job on another part.
        data["baseline"] = None if built is None else {"measurements": build_read,
                                                       "readErrors": built.get("readErrors") or {},
                                                       "source": BASELINE_BUILD_READ}
        ref = str(((build_env.get("document") or {}).get("documentRef")) or "")
        corroborated = corroborate(fixture, build_read, ref, [sent_key] + [k for _, k in keys], revision,
                                   corroboration)
        data["baselineCorroboration"] = corroborated
        data["consistency"] = corroborated["consistency"]
        problems += [f"baseline corroboration: {p}" for p in corroborated["problems"]]
        if built is not None and built.get("entry") != ENTRY_BUILD:
            problems.append(f"part.build (in gate): the result was made by entry {built.get('entry')!r}, not the "
                            "production part.build entry")
        if after is not None and (edit_env.get("extension") or {}).get("id") not in (None, LIBRARY_EXTENSION):
            problems.append("part.read (after the edit): read by another extension than the production "
                            f"{LIBRARY_EXTENSION}")
        proof = session_proof(IN_GATE_RECEIPT_ROLES, build_receipt, edit_receipt, edit_observations)
        data["sessions"] = proof["sessions"]
        data["sessionProof"] = {k: proof[k] for k in ("ok", "sessions", "notShown", "receipts")}
        problems += [f"one caller, one grant: {p}" for p in proof["problems"]]
        if proof["ok"] is None:
            problems += [f"one caller, one grant: {n}" for n in proof["notShown"]] or [
                "one caller, one grant: no receipt names the grant's session"]
    else:
        baseline, bad = measure_csharp((read or {}).get("read"), fixture.sketches)
        problems += [f"part.read (baseline): {b}" for b in bad] if read is not None else []
        data["baseline"] = None if read is None else {"measurements": baseline,
                                                      "readErrors": read.get("readErrors") or {}}
        consistency = _consistency(build_read, baseline, "the build's read against the baseline read") \
            if read is not None and built is not None else []
        if read is not None and baseline.get("rebuildStatus") not in (0, None):
            consistency.append(f"the baseline read finds the part waiting for a rebuild (NeedsRebuild2 "
                               f"{baseline['rebuildStatus']})")
        data["consistency"] = consistency

    seen_base, why = observations_of(None if in_gate else observations)
    problems += [f"the baseline read's {w}" for w in why]
    seen_after, why = observations_of(edit_observations)
    problems += [f"the after-edit read's {w}" for w in why]
    identity = document_identity(build_env, built, (() if in_gate else (
        ("baseline", "part.read (baseline)", read, seen_base),)) + (
        ("afterEdit", "part.read (after the edit)", after, seen_after),))
    _hold_order(identity, (("baseline", None if in_gate else observations, read_receipt),
                           ("afterEdit", edit_observations, edit_receipt)))
    if in_gate:
        identity["baseline"] = {"readDocumentRef": "", "observations": 0, "tiedBy": [BASELINE_BUILD_READ]}
    data["documentIdentity"] = identity
    problems += identity["problems"]

    if edit is None:
        data["edit"] = None
        problems.append("No edit was asked for (--no-edit), so the edit half of the qualification is missing.")
    else:
        measured, bad = measure_csharp((after or {}).get("read"), fixture.sketches)
        problems += [f"part.read (after the edit): {b}" for b in bad] if after is not None else []
        status = measured.get("rebuildStatus")
        value = value_of(measured.get("equations"), edit["global"])
        if method == EDIT_SW_AGENT:
            provenance = sw_agent_edit(edit_write, edit_request, identity)
            attested_by = None
        elif in_gate:
            provenance = in_gate_edit(build_receipt, build_env, identity)
            attested_by = None
            if edit != edit_target(fixture):
                problems.append(f"The in-gate entry edits {edit_target(fixture)}, not the edit asked for here "
                                f"({edit}).")
            calls = in_gate_edit_calls(edit_calls, ingate_record(build_receipt), sent_key, title, edit)
            provenance["calls"] = calls
            if calls["ok"] is None:
                missing_facts.append(EDIT_CALLS_NOT_SHOWN if not calls.get("notLogged") else
                                     f"the in-gate edit's own calls were not logged: {calls['notLogged']}")
            elif calls["ok"] is False:
                problems += [f"in-gate edit calls ({calls['source']}): {p}" for p in calls["problems"]]
        else:
            provenance = {"kind": "operator-attested-hand-edit", "attested": bool(attested)}
            attested_by = bool(attested)
        data["edit"] = {**edit, "method": method, "operatorAttested": attested_by, "provenance": provenance,
                        "made": after is not None and value is not None and _close(value, _as_float(edit["to"]),
                                                                                   VALUE_TOLERANCE),
                        "rebuilt": None if after is None else bool(status == 0 and not measured.get("featureErrors")),
                        "problems": [] if after is not None else ["the after-edit read was not given"],
                        "valueRead": value, "measurements": measured,
                        "readErrors": (after or {}).get("readErrors") or {}}
        if method == EDIT_SW_AGENT:
            data["edit"]["problems"] += [f"SW-Agent edit: {p}" for p in provenance["problems"]]
        elif in_gate:
            data["edit"]["problems"] += [f"in-gate edit: {p}" for p in provenance["problems"]]
        if after is not None and value is not None and not data["edit"]["made"]:
            data["edit"]["problems"].append(f"{edit['global']!r} reads {value!r} after the edit, not {edit['to']}")

    log, entries, why = worker_log(built, "callLog")
    log_problems = list((log or {}).get("problems") or [])
    if built is not None:
        log_problems += why
    _, back, why = worker_log(built, "readLog")
    phases = {"build": filed(entries, "build"), "readback": filed(back, "readback")}
    for name, what, result in (("read", "part.read (baseline)", read), ("editread", "part.read (after the edit)", after)):
        if result is None:
            continue
        _, calls, _ = worker_log(result, "callLog")
        _, reads, why = worker_log(result, "readLog")
        log_problems += [f"{what}: {w}" for w in why]
        phases[name] = filed(calls + reads, name)
    data["callLog"] = {"format": (log or {}).get("format"),
                       "complete": bool(log) and log.get("complete") is True and not log_problems,
                       "problems": log_problems if log else ["the part.build result holds no callLog"],
                       "untracedReached": list((log or {}).get("untracedReached") or []),
                       "stepLabels": sorted({str(e.get("phase") or "") for e in entries}),
                       "phases": phases}
    preference = ((built or {}).get("preference") or {}).get("inputDimValOnCreate") \
        if isinstance((built or {}).get("preference"), dict) else None
    data["preference"] = {"inputDimValOnCreate": preference}
    if built is not None:
        if not (isinstance(preference, dict) and isinstance(preference.get("before"), bool)
                and preference.get("before") == preference.get("after")):
            problems.append("The user's dimension dialog preference is not shown the same before and after the build.")
        elif preference.get("inside") is not False:
            problems.append("The dimension dialog preference is not shown off inside the build.")
        for key in ("batch", "endBuild"):
            said = ((built.get(key) or {}).get("problems") if isinstance(built.get(key), dict) else None)
            if said:
                problems.append(f"The worker's {key} reported: {'; '.join(map(str, said))}")
    worker_ms = ((built or {}).get("timing") or {}).get("totalMs") if isinstance((built or {}).get("timing"),
                                                                                 dict) else None
    data["timings"] = dict(timings or {}, **({"workerSeconds": worker_ms / 1000.0} if _number(worker_ms) else {}))
    data["service"] = {"build": build_env, "read": None if in_gate else read_env, "editRead": edit_env,
                       "requestKey": sent_key}
    data["tool"]["sources"] = source_hashes()
    data["tool"]["staged"] = staged
    if staged is None:
        data["tool"]["stagedJudgement"] = None
        (problems if in_gate else missing_facts).append(
            "which binaries were staged is not shown: no staged package was measured (give the package folders, or "
            "the stage summary, to the live run)")
    else:
        # Worked out again from the record's own measurements; its 'verified' is never taken.
        judged = judge_staged(staged, IN_GATE_PACKAGES if in_gate else ())
        data["tool"]["stagedJudgement"] = judged
        if judged["ok"] is not True:
            (problems if in_gate else missing_facts).append(
                "the staged packages are not shown to be what ran: " + staged_sentence(judged))
    data["missingFacts"] = missing_facts
    data["problems"] = problems
    finish(data, CSHARP, fixture.sketches)
    return data


def _as_float(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        return math.nan


# -- the comparison -------------------------------------------------------------------------------------------------


def differences_problems(data: Any) -> List[str]:
    """An M1 differences file's problems: its own schema, then every rule held to M0's rule format, and each optional
    ``fixtures`` scope a list of fixture names."""
    if not isinstance(data, dict) or data.get("schema") != DIFFERENCES_SCHEMA \
            or data.get("schemaVersion") != SCHEMA_VERSION or not isinstance(data.get("rules"), list):
        return [f"the differences file is not {DIFFERENCES_SCHEMA} version {SCHEMA_VERSION} with a rules list"]
    out = compare.differences_problems(dict(data, schema=compare.DIFFERENCES_SCHEMA,
                                            schemaVersion=compare.SCHEMA_VERSION))
    for i, rule in enumerate(data["rules"]):
        if isinstance(rule, dict) and "fixtures" in rule and not (
                isinstance(rule["fixtures"], list) and rule["fixtures"]
                and all(isinstance(n, str) and FIXTURE_NAME.fullmatch(n) for n in rule["fixtures"])):
            out.append(f"rules[{i}].fixtures is not a list of fixture names")
    return out


def rules_for(differences: Dict[str, Any], fixture: str) -> List[Dict[str, Any]]:
    return [r for r in differences.get("rules", []) if isinstance(r, dict)
            and ("fixtures" not in r or fixture in r["fixtures"])]


def _m(data: Dict[str, Any], part: str) -> Optional[Dict[str, Any]]:
    holder = data.get(part)
    if not isinstance(holder, dict):
        return None
    m = holder.get("measurements")
    return m if isinstance(m, dict) else None


def _equations_differ(a: List[Dict[str, Any]], b: List[Dict[str, Any]], edited: Optional[Dict[str, str]],
                      counted: Dict[str, int]) -> List[str]:
    out = [] if len(a) == len(b) else [f"{len(a)} equations against {len(b)}"]
    for i, (x, y) in enumerate(zip(a, b)):
        if x["text"] != y["text"]:
            # The one text a person types by hand may keep spaces either side of '='; only that literal assignment
            # of the edited global is set aside, and it is counted in the report.
            literal = edited is not None and all(
                re.fullmatch(rf'"{re.escape(edited["global"])}" *= *{re.escape(edited["to"])}', r["text"])
                for r in (x, y))
            if literal:
                counted["editedAssignmentSpacing"] = counted.get("editedAssignmentSpacing", 0) + 1
            else:
                spacing = x["text"].replace(" ", "") == y["text"].replace(" ", "")
                out.append(f"equation {i + 1}: {x['text']!r} against {y['text']!r}"
                           + (" (spacing only)" if spacing else ""))
        if not _close(float(x["value"]), float(y["value"]), VALUE_TOLERANCE):
            out.append(f"equation {i + 1} ({x['text']!r}): {x['value']!r} against {y['value']!r}")
    return out


def _listed_differ(a: List[Dict[str, Any]], b: List[Dict[str, Any]], what: str, keys: Sequence[str]) -> List[str]:
    out = [] if len(a) == len(b) else [f"{len(a)} {what} against {len(b)}"]
    out += [f"{what} {i + 1}: {[x[k] for k in keys]} against {[y[k] for k in keys]}"
            for i, (x, y) in enumerate(zip(a, b)) if [x[k] for k in keys] != [y[k] for k in keys]]
    return out


def _expected_globals(m: Dict[str, Any], expect: Dict[str, Any], trig: Any) -> List[str]:
    """Every global the job expects, against the value this side's Equation Manager reads (the maths, §2.2)."""
    want = expect.get(trig) if trig in ("degrees", "radians") else None
    if not isinstance(want, dict):
        return [f"no expectations for trig units {trig!r}"]
    tolerance = float(expect.get("valueTolerance", VALUE_TOLERANCE))
    out = []
    for name, value in want.items():
        got = value_of(m.get("equations"), name)
        if got is None:
            out.append(f"{name!r} is not in the Equation Manager")
        elif not _close(got, float(value), tolerance):
            out.append(f"{name!r} reads {got!r}, the maths gives {value!r}")
    return out


def _volume_off(a: float, b: float) -> float:
    return abs(a - b) / max(abs(a), abs(b), 1e-300)


def _nearness(data: Dict[str, Any]) -> str:
    """How one side's plan is the fixture's: "exact", "within T relative (N numbers, at most R)", or "" when it is
    not shown to be."""
    fixture_plan = (data.get("fixture") or {}).get("planSha256") if isinstance(data.get("fixture"), dict) else None
    plan = data.get("plan") if isinstance(data.get("plan"), dict) else {}
    eq = data.get("planEquivalence") if isinstance(data.get("planEquivalence"), dict) else {}
    if fixture_plan and plan.get("sha256") == fixture_plan:
        return "exact"
    if fixture_plan and eq.get("same") is True and eq.get("to") == fixture_plan:
        return (f"within {eq.get('tolerance')!r} relative ({eq.get('numbersDiffering')} number(s), at most "
                f"{eq.get('largestRelative')!r})")
    return ""


def compare_evidence(python: Any, csharp: Any, differences: Any, volume_tolerance: float = VOLUME_TOLERANCE,
                     argument_tolerance: float = ARGUMENT_TOLERANCE) -> Dict[str, Any]:
    """One fixture's comparison. Every check is made when both sides hold what it needs (``ok`` true or false) and
    reported as not made (``ok`` null, with the reason) when either does not. The verdict is ``equivalent`` only when
    both files are whole and every check passed; ``incomplete-evidence`` whenever either file is not whole, whatever the
    checks found; otherwise ``not-equivalent``. Nothing in the report depends on the clock."""
    report: Dict[str, Any] = {
        "schema": REPORT_SCHEMA, "schemaVersion": SCHEMA_VERSION, "fixture": None,
        "verdict": "incomplete-evidence", "ok": False,
        "evidenceProblems": {"python": evidence_problems(python, PYTHON),
                             "csharp": evidence_problems(csharp, CSHARP),
                             "differences": differences_problems(differences)},
        "tolerances": {"value": VALUE_TOLERANCE, "volume": volume_tolerance, "argument": argument_tolerance},
        "normalised": {}, "checks": [], "callLog": None, "timings": None,
    }
    py = python if isinstance(python, dict) else {}
    cs = csharp if isinstance(csharp, dict) else {}
    checks: List[Dict[str, Any]] = report["checks"]
    counted: Dict[str, int] = report["normalised"]

    def check(identifier: str, problems: Optional[List[str]], passed: str, missing: str = "") -> None:
        if problems is None:
            checks.append({"id": identifier, "ok": None, "detail": "not made: " + (missing or "evidence missing")})
        else:
            checks.append({"id": identifier, "ok": not problems, "detail": "; ".join(problems) if problems else passed})

    name_py = (py.get("fixture") or {}).get("name") if isinstance(py.get("fixture"), dict) else None
    name_cs = (cs.get("fixture") or {}).get("name") if isinstance(cs.get("fixture"), dict) else None
    report["fixture"] = name_py if name_py == name_cs else None
    check("same-fixture", [] if name_py and name_py == name_cs and py["fixture"].get("jobSha256")
          == cs["fixture"].get("jobSha256") else [f"fixture {name_py!r} against {name_cs!r} (or another job)"],
          f"fixture {name_py}")
    plan_py = py.get("plan") if isinstance(py.get("plan"), dict) else {}
    plan_cs = cs.get("plan") if isinstance(cs.get("plan"), dict) else {}
    # A plan made again on another Python (M0's reference, or a job a coordinator made on Windows) is the fixture's
    # when it differs from it in the last places only (same_job), as its evidence measured and recorded.
    nearness = [_nearness(d) for d in (py, cs)]
    near = bool(plan_py and plan_cs) and all(nearness) and \
        (py.get("fixture") or {}).get("planSha256") == (cs.get("fixture") or {}).get("planSha256") and \
        all(plan_py.get(k) == plan_cs.get(k) for k in ("kind", "recipe", "opCount"))
    check("same-spec-and-plan", [] if py.get("spec") == cs.get("spec") and plan_py
          and (plan_py == plan_cs or near) else ["the two sides built different specs or plans"],
          f"plan {plan_py.get('sha256', '')[:12]} on both" if plan_py == plan_cs else
          f"plan {plan_py.get('sha256', '')[:12]} against {plan_cs.get('sha256', '')[:12]}, each the fixture's "
          f"plan: python {nearness[0]}, csharp {nearness[1]}")
    provenance = py.get("provenance") if isinstance(py.get("provenance"), dict) else {}
    limited = set(M0_NOT_MEASURED) if provenance.get("kind") == PROVENANCE_M0 else set()
    report["provenance"] = {"python": provenance.get("kind", PROVENANCE_M1),
                            "csharpEdit": ((cs.get("edit") or {}).get("provenance") or {}).get("kind")
                            if isinstance(cs.get("edit"), dict) else None}
    if isinstance(cs.get("baseline"), dict) and cs["baseline"].get("source"):
        report["provenance"]["csharpBaseline"] = cs["baseline"]["source"]
    limits: List[str] = []
    report["limits"] = limits
    rev_py = (py.get("solidworks") or {}).get("revision")
    rev_cs = (cs.get("solidworks") or {}).get("revision")
    check("same-solidworks", [] if rev_py and rev_py == rev_cs and rev_py != "unknown"
          else [f"revision {rev_py} against {rev_cs}"], f"SolidWorks {rev_py}")
    b_py, b_cs = py.get("build"), cs.get("build")
    both_built = isinstance(b_py, dict) and isinstance(b_cs, dict)
    check("builds-clean", None if not both_built else
          [f"{side}: ok {b['ok']}, rebuilt {b['rebuilt']}, stopped at {b.get('stoppedAt')!r}, failures "
           f"{b.get('failures')}" for side, b in (("python", b_py), ("csharp", b_cs))
           if not (b.get("ok") is True and b.get("rebuilt") is True and not b.get("failures"))],
          "both built clean and rebuilt", "a build record is missing")
    check("same-trig", None if not both_built else
          ([] if b_py.get("trig") == b_cs.get("trig") else [f"{b_py.get('trig')} against {b_cs.get('trig')}"]),
          str(b_py.get("trig") if both_built else ""), "a build record is missing")
    if both_built:
        check("same-kept-names", [] if b_py.get("features") == b_cs.get("features")
              and b_py.get("dimensions") == b_cs.get("dimensions")
              else ["the features or linked dimensions the builds kept differ"], "the same kept names")

    def compared(stage: str, a: Optional[Dict[str, Any]], b: Optional[Dict[str, Any]],
                 edited: Optional[Dict[str, str]]) -> None:
        for key, problems_of, passed in (
                ("equations", lambda x, y: _equations_differ(x, y, edited, counted), "the same texts and values"),
                ("features", lambda x, y: _listed_differ(x, y, "features", ("name", "type")),
                 "the same tree, names and types in order"),
                ("featureStates", lambda x, y: _listed_differ(x, y, "top-level features", ("name", "type", "code")),
                 "the same top-level features and error codes"),
        ):
            if a is not None and key in limited and key not in a:
                check(f"{stage}-{key}", None, "", f"a limit of the Python evidence: {M0_LIMIT}")
                limits.append(f"{stage}-{key}")
            elif a is None or b is None or key not in a or key not in b:
                check(f"{stage}-{key}", None, "", f"{key} not read on both sides")
            else:
                check(f"{stage}-{key}", problems_of(a[key], b[key]), passed)
        if a is None or b is None or "featureErrors" not in a or "featureErrors" not in b:
            check(f"{stage}-feature-errors", None, "", "feature states not read on both sides")
        else:
            check(f"{stage}-feature-errors", [f"{side}: {[e['name'] for e in m['featureErrors']]}"
                                              for side, m in (("python", a), ("csharp", b)) if m["featureErrors"]],
                  "none in error")
        if a is None or b is None or not a.get("sketches") or not b.get("sketches"):
            check(f"{stage}-sketches", None, "", "sketches not read on both sides")
        else:
            bad = [f"{side}: {s['name']} is in state {s['status']}, not fully defined"
                   for side, m in (("python", a), ("csharp", b)) for s in m["sketches"] if s["status"] != FULLY_DEFINED]
            if [s["name"] for s in a["sketches"]] != [s["name"] for s in b["sketches"]]:
                bad.append("the sketches read are not the same")
            check(f"{stage}-sketches", bad, f"{len(a['sketches'])} sketches, each fully defined on both")
        if a is None or b is None or "bodies" not in a or "bodies" not in b:
            check(f"{stage}-bodies", None, "", "bodies not read on both sides")
        else:
            check(f"{stage}-bodies", [] if a["bodies"] == b["bodies"] == 1 else
                  [f"{a['bodies']} bodies against {b['bodies']}, where one is built"], "one body each")
        if a is None or b is None or "volumeMm3" not in a or "volumeMm3" not in b:
            check(f"{stage}-volume", None, "", "volume not read on both sides")
        else:
            off = _volume_off(a["volumeMm3"], b["volumeMm3"])
            check(f"{stage}-volume", [] if off <= volume_tolerance and a["volumeMm3"] > 0 else
                  [f"{a['volumeMm3']!r} mm3 against {b['volumeMm3']!r} mm3 ({off:.3e} relative, tolerance "
                   f"{volume_tolerance:g})"], f"{a['volumeMm3']:.6f} and {b['volumeMm3']:.6f} mm3 ({off:.3e} relative)")

    base_py, base_cs = _m(py, "baseline"), _m(cs, "baseline")
    compared("baseline", base_py, base_cs, None)
    for side, m, d in (("python", base_py, py), ("csharp", base_cs, cs)):
        trig = (d.get("build") or {}).get("trig") if isinstance(d.get("build"), dict) else None
        check(f"baseline-globals-{side}", None if m is None or "equations" not in m or not isinstance(
            d.get("expect"), dict) else _expected_globals(m, d["expect"], trig),
              "every global reads as the maths gives it", "equations or expectations missing")
    in_gate = isinstance(cs.get("edit"), dict) and cs["edit"].get("method") == EDIT_IN_GATE
    if isinstance(cs.get("consistency"), list):
        check("csharp-read-consistency", list(cs["consistency"]),
              "the in-gate baseline is the build's own read; a separate production build's own read agrees with an "
              "independent read of its part and with the in-gate build's read" if in_gate else
              "the build's own read and the independent read agree")
    else:
        check("csharp-read-consistency", None, "", "no separate production build and read corroborate the in-gate "
              "build's own read" if in_gate else "the C# evidence records no consistency")

    e_py, e_cs = py.get("edit"), cs.get("edit")
    both_edited = isinstance(e_py, dict) and isinstance(e_cs, dict)
    edited = None
    if both_edited:
        same = all(e_py.get(k) == e_cs.get(k) for k in ("global", "from", "to"))
        check("edit-same-target", [] if same else [f"{e_py.get('global')} {e_py.get('from')}->{e_py.get('to')} "
                                                   f"against {e_cs.get('global')} {e_cs.get('from')}->{e_cs.get('to')}"],
              f"{e_py.get('global')} {e_py.get('from')} -> {e_py.get('to')} on both")
        edited = {"global": str(e_py.get("global")), "to": str(e_py.get("to"))} if same else None
        bad = []
        for side, e in (("python", e_py), ("csharp", e_cs)):
            if e.get("made") is not True:
                bad.append(f"{side}: the edit was not made" + (f" ({'; '.join(e.get('problems') or [])})"
                                                                if e.get("problems") else ""))
            if e.get("rebuilt") is not True:
                bad.append(f"{side}: the part did not rebuild clean after the edit")
            if not (_number(e.get("valueRead")) and _close(e["valueRead"], _as_float(str(e.get("to"))),
                                                           VALUE_TOLERANCE)):
                bad.append(f"{side}: {e.get('global')!r} reads {e.get('valueRead')!r} after it was set to "
                           f"{e.get('to')}")
        check("edit-made-and-rebuilt", bad, f"made by {e_py.get('method')} (python) and {e_cs.get('method')} (csharp), "
                                            "each rebuilt clean")
    else:
        check("edit-same-target", None, "", "an edit is missing")
        check("edit-made-and-rebuilt", None, "", "an edit is missing")
    after_py = e_py.get("measurements") if isinstance(e_py, dict) and isinstance(e_py.get("measurements"), dict) else None
    after_cs = e_cs.get("measurements") if isinstance(e_cs, dict) and isinstance(e_cs.get("measurements"), dict) else None
    compared("edit", after_py, after_cs, edited)
    changed = []
    for side, before, after in (("python", base_py, after_py), ("csharp", base_cs, after_cs)):
        if before is None or after is None or "volumeMm3" not in before or "volumeMm3" not in after:
            changed = None
            break
        if _volume_off(before["volumeMm3"], after["volumeMm3"]) <= volume_tolerance:
            changed.append(f"{side}: the volume did not change with the edit, so the edit did not reach the geometry")
    check("edit-changed-geometry", changed, "the edit changed the part's volume on both sides",
          "volumes before and after the edit not read on both sides")

    log_py = ((py.get("callLog") or {}).get("phases") or {}).get("build") if isinstance(py.get("callLog"), dict) \
        else None
    log_cs = ((cs.get("callLog") or {}).get("phases") or {}).get("build") if isinstance(cs.get("callLog"), dict) \
        else None
    whole_logs = all(isinstance(d.get("callLog"), dict) and d["callLog"].get("complete") is True
                     and d["callLog"].get("untracedReached") == [] for d in (py, cs))
    if isinstance(log_py, list) and isinstance(log_cs, list) and log_py and log_cs \
            and not report["evidenceProblems"]["differences"] and report["fixture"]:
        log = compare.compare_call_logs(log_py, log_cs, rules_for(differences, report["fixture"]),
                                        (py.get("document") or {}).get("title", ""),
                                        (cs.get("document") or {}).get("title", ""), argument_tolerance)
        report["callLog"] = log
        problems = ([] if log["ok"] else ([log["notAligned"]] if "notAligned" in log else [])
                    + [f"{len(log['unexplained'])} differences unexplained"]
                    + [f"rule {r['id']} expects {r['count']} and found {r['found']}" for r in log["rules"] if not r["ok"]])
        if not whole_logs:
            problems.append("a call log is incomplete or reached members it does not trace, so its diff proves "
                            "nothing")
        check("call-log", problems, f"{log['aligned']} entries aligned, {len(log['explained'])} differences "
                                    "explained by rule")
    else:
        check("call-log", None, "", "both build logs, a valid differences file and one fixture are needed")

    report["timings"] = {"python": py.get("timings"), "csharp": cs.get("timings"), "judged": False,
                         "note": "Reported for the record; M1 sets no time limit (decision 8 was M0's)."}
    # What the evidence says it could not show without being incomplete for it (which binaries ran, on the paths
    # that do not require it), carried into the report so that it is seen.
    report["missingFacts"] = {side: list(d.get("missingFacts") or []) for side, d in (("python", py), ("csharp", cs))
                              if isinstance(d.get("missingFacts"), list) and d.get("missingFacts")}
    if any(report["evidenceProblems"].values()):
        report["verdict"], report["ok"] = "incomplete-evidence", False
    else:
        report["ok"] = all(c["ok"] is True for c in checks)
        within = limits and all(c["ok"] is True or (c["ok"] is None and c["id"] in limits) for c in checks)
        # Every check that could be made passed, and the ones not made are the Python evidence's declared limits:
        # said as such, and not "equivalent" (ok stays false), since guard 4 asks for what was not read.
        report["verdict"] = "equivalent" if report["ok"] else "equivalent-within-limits" if within \
            else "not-equivalent"
    return report


def draft_differences(report: Dict[str, Any], python: Dict[str, Any], csharp: Dict[str, Any]) -> Dict[str, Any]:
    """A differences file holding one rule per kind of unexplained call-log difference in ``report``, each with an
    empty reason and evidence, which :func:`differences_problems` refuses until a person writes them."""
    log = report.get("callLog") or {}
    fixture = report.get("fixture")
    py = {e["seq"]: e for e in python["callLog"]["phases"]["build"]}
    cs = {e["seq"]: e for e in csharp["callLog"]["phases"]["build"]}
    title_py, title_cs = python["document"]["title"], csharp["document"]["title"]
    grouped: Dict[str, Dict[str, Any]] = {}
    for item in log.get("unexplained", []):
        if "differing" in item:
            e = compare._replace_title(py[item["python"]["seq"]], title_py)  # noqa: SLF001
            rule = {"kind": "arguments", "op": e["op"], "member": e["member"], "args": e.get("args", []),
                    "argIndexes": [int(d) if d.isdigit() else d for d in item["differing"]]}
        elif "python" in item:
            e = compare._replace_title(py[item["python"]["seq"]], title_py)  # noqa: SLF001
            rule = {"kind": "python-only", "op": e["op"], "member": e["member"], "args": e.get("args", [])}
        else:
            e = compare._replace_title(cs[item["csharp"]["seq"]], title_cs)  # noqa: SLF001
            rule = {"kind": "csharp-only", "op": e["op"], "member": e["member"], "args": e.get("args", [])}
        key = json.dumps(rule, sort_keys=True)
        grouped.setdefault(key, dict(rule, count=0))["count"] += 1
    rules = []
    for n, rule in enumerate(grouped.values(), start=1):
        rules.append({"id": f"{fixture}-{n:03d}-{rule['member']}", **rule, "fixtures": [fixture] if fixture else [],
                      "reason": "", "evidence": ""})
    return {"schema": DIFFERENCES_SCHEMA, "schemaVersion": SCHEMA_VERSION, "draft": True,
            "note": "Every reason and evidence is empty: compare refuses this file until each is written.",
            "rules": rules}


# -- the command line -----------------------------------------------------------------------------------------------


def _print_problems(problems: Sequence[str], facts: Sequence[str] = ()) -> None:
    for p in problems:
        print(f"  missing or failed: {compare.redact(p)}")
    for fact in facts:
        print(f"  not shown: {compare.redact(fact)}")


def main_fixtures(args: argparse.Namespace) -> int:
    names = fixture_names(args.fixtures_dir)
    if not names:
        print("No M1 fixtures are in the fixtures folder yet.")
        return EXIT_FAILED
    bad = 0
    for name in names:
        try:
            fixture = load_fixture(name, args.fixtures_dir)
        except FixtureError as exc:
            bad += 1
            print(f"{name}: REFUSED: {exc}")
            continue
        try:
            target = edit_target(fixture)
            edit = f"edit {target['global']!r} {target['from']} -> {target['to']}"
        except FixtureError as exc:
            edit = f"no default edit ({exc})"
        made = fixture.regeneration
        again = ("made again here: exact" if made.get("exact") else
                 f"made again here: {made['numbersDiffering']} number(s) differ, at most {made['largestRelative']:.1e} "
                 "relative") if made.get("made") else "not made again (no gear spec)"
        print(f"{name}: {fixture.plan.kind} recipe {fixture.plan.recipe}, {len(fixture.plan.ops)} ops, "
              f"{len(fixture.sketches)} sketches, {again}; {edit}")
    return EXIT_OK if not bad else EXIT_FAILED


def main_request(args: argparse.Namespace) -> int:
    try:
        fixture = load_fixture(args.fixture, args.fixtures_dir)
        key = args.request_key or new_request_key(fixture.name)
        job = job_for(fixture, key)
    except (FixtureError, JobError) as exc:
        print(f"Nothing written: {exc}")
        return EXIT_USAGE
    requests = extension_requests(fixture, job, args.read_target or "")
    os.makedirs(args.out, exist_ok=True)
    written = []
    for suffix, data in (("job", job), ("build-request", requests["build"]), ("read-request", requests["read"])):
        path = os.path.join(args.out, f"{fixture.name}-{key}.{suffix}.json")
        try:
            write_new(path, data, verbatim=True)
        except FileExistsError:
            print(f"Nothing more written: {path} exists (a file is never written over).")
            return EXIT_USAGE
        written.append(path)
    print(f"{fixture.name}: request key {key}")
    for path in written:
        print(f"  {path}")
    if not args.read_target:
        print("  the read request's target is a placeholder: write the built part's title there, or run again with "
              "--read-target TITLE --request-key " + key)
    return EXIT_OK


def load_observations(paths: Any) -> Optional[List[Any]]:
    """Observations from one or more files, in the order given: a file holding a list adds its items, one holding a
    single observation or receipt adds it (a live run writes each observation to its own ``.observe-N.json``). None
    when no file is named. Raises OSError or ValueError."""
    if not paths:
        return None
    out: List[Any] = []
    for path in [paths] if isinstance(paths, str) else paths:
        data, _ = load_file(path)
        out.extend(data if isinstance(data, list) else [data])
    return out


def read_text(path: Optional[str]) -> Optional[str]:
    """A text file's content (UTF-8, a BOM taken off); None when no path is named. Raises OSError or ValueError."""
    if not path:
        return None
    with open(path, "r", encoding="utf-8-sig", errors="strict") as handle:
        return handle.read()


def _side_files(args: argparse.Namespace) -> Dict[str, Any]:
    """The optional files beside the receipts (whole results, observations, SW-Agent's edit, the production
    corroboration of an in-gate baseline, the staged record a live run wrote), loaded, as :func:`csharp_evidence`'s
    keyword arguments. Raises OSError or ValueError on one that cannot be read."""
    def opt(name: str) -> Any:
        path = getattr(args, name, None)
        if name.endswith("observations"):
            return load_observations(path)
        return load_file(path)[0] if path else None
    out = {"wholes": {k: opt(n) for k, n in (("build", "build_full"), ("read", "read_full"),
                                              ("editRead", "edit_read_full"))},
           "observations": opt("observations"), "edit_observations": opt("edit_observations"),
           "edit_write": opt("edit_write"), "edit_request": opt("edit_request"), "staged": opt("staged"),
           "edit_calls": read_text(getattr(args, "edit_log", None))}
    production = {"job": opt("production_job"), "build": opt("production_build"), "read": opt("production_read"),
                  "wholes": {"build": opt("production_build_full"), "read": opt("production_read_full")},
                  "observations": opt("production_observations")}
    if any(production[k] is not None for k in ("job", "build", "read")):
        out["corroboration"] = production
    return out


def main_import_m0(args: argparse.Namespace) -> int:
    try:
        fixture = load_fixture(args.fixture, args.fixtures_dir)
        m0, sha = load_file(args.m0_evidence)
    except (FixtureError, OSError, ValueError) as exc:
        print(f"Nothing written: {exc}")
        return EXIT_USAGE
    data = import_m0(m0, fixture, sha)
    path = _new_path(args.out, "m1-reference-from-m0", fixture.name, data["solidworks"]["revision"])
    write_new(path, data)
    print(f"{fixture.name}: M0's reference evidence taken in: {path}")
    print(f"{fixture.name}: complete: {data['complete']}; limit: {M0_LIMIT}")
    _print_problems(data["problems"])
    return EXIT_OK if data["complete"] else EXIT_FAILED


def main_csharp(args: argparse.Namespace) -> int:
    if args.edit_method == EDIT_IN_GATE and args.read:
        print("--edit-method in-gate takes no --read: the in-gate part is not read before its edit. Give the "
              "separate production build and read as --production-job/--production-build/--production-read.")
        return EXIT_USAGE
    try:
        fixture = load_fixture(args.fixture, args.fixtures_dir)
        edit = None if args.no_edit else edit_target(fixture, args.edit_global, args.edit_to)
        submitted, _ = load_file(args.job)
        receipts = [load_file(p)[0] if p else None for p in (args.build, args.read, args.edit_read)]
        extra = _side_files(args)
    except (FixtureError, OSError, ValueError) as exc:
        print(f"Nothing written: {exc}")
        return EXIT_USAGE
    timings = {k: v for k, v in (("buildSeconds", args.build_seconds), ("bridgeSeconds", args.bridge_seconds))
               if v is not None}
    data = csharp_evidence(fixture, submitted, *receipts, edit=edit, method=args.edit_method,
                           attested=args.operator_attested, timings=timings, **extra)
    prefix = "m1-csharp-ingate" if args.edit_method == EDIT_IN_GATE else "m1-csharp"
    path = _new_path(args.out, prefix, fixture.name, data["solidworks"]["revision"])
    write_new(path, data)
    print(f"{fixture.name}: evidence written: {path}")
    print(f"{fixture.name}: complete: {data['complete']}; {len(data['callLog']['phases']['build'])} calls in the build; "
          f"step labels {data['callLog']['stepLabels'][:6]}{' …' if len(data['callLog']['stepLabels']) > 6 else ''}")
    _print_problems(data["problems"], data.get("missingFacts") or [])
    return EXIT_OK if data["complete"] else EXIT_FAILED


# -- the C# side, live through SW-Agent's service (jobs.service.ServiceTransport) ------------------------------------


def receipt_of(result: Any) -> Dict[str, Any]:
    """A ``service.ServiceResult`` as the receipt file keeps it: the receipt's own fields (never the grant, which no
    reply carries) and the whole outcome; a cut outcome is replaced by its whole, read from ``fullResultPath`` by the
    transport, and the path itself is not kept. An outcome whose whole could not be read says so."""
    from gear_generator.jobs.service import _is_tool_result  # noqa: PLC0415 - a Windows-run command's own import
    payload = dict(result.payload)
    out = {k: payload[k] for k in ("ok", "id", "state", "changeId", "requestKey", "operation", "client",
                                   "sessionLabel", "sessionClient", "error") if k in payload}
    outcome = dict(result.outcome or {})
    if result.truncated:
        whole = result.outcome_full
        if _is_tool_result(whole):
            outcome = dict(whole)
        elif whole is not None:
            outcome = {k: v for k, v in outcome.items() if k not in ("truncated", "fullResultPath")}
            outcome["extensionResult" if outcome.get("ok") is False else "result"] = whole
        else:
            outcome = {k: v for k, v in outcome.items() if k != "fullResultPath"}
            outcome["unread"] = "SW-Agent cut the outcome and its whole copy was not read."
        outcome["wasCut"] = True
    if result.outcome is not None:
        out["outcome"] = outcome
    return out


def _wait_for_file(path: str, seconds: float, sleep: Callable[[float], None] = time.sleep,
                   clock: Callable[[], float] = time.monotonic) -> Optional[str]:
    """The text of ``path`` once it exists and is not empty, waiting up to ``seconds``; None when it never came.
    (A grant is taken with :func:`take_grant`, which also holds it to this caller's connection and consumes it.)"""
    end = clock() + seconds
    while True:
        try:
            with open(path, "r", encoding="utf-8-sig") as handle:
                text = handle.read().strip()
            if text:
                return text
        except FileNotFoundError:
            pass
        if clock() >= end:
            return None
        sleep(min(1.0, max(0.0, end - clock())))


def _files(folder: str, fixture: str, key: str) -> Dict[str, Any]:
    stem = os.path.join(folder, f"{fixture}-{key}")
    return {"job": stem + ".job.json", "build": stem + ".build.receipt.json", "read": stem + ".read.receipt.json",
            "editread": stem + ".editread.receipt.json", "timing": stem + ".timing.json",
            "readObserved": [stem + f".read.observe-{n}.json" for n in (1, 2)],
            "editreadObserved": [stem + f".editread.observe-{n}.json" for n in (1, 2)],
            "stagedBefore": stem + ".staged-before.json", "staged": stem + ".staged.json"}


def shim_argv(shim: str, instance: Optional[str] = None) -> List[str]:
    """The command that starts SW-Agent's shim for this Windows caller (``--instance`` reaches a Debug build's test
    bridge, as the coordinator's ``gearproof24``)."""
    return [shim, "--caller", "windows"] + (["--instance", instance] if instance else [])


def packages_of(args: argparse.Namespace, summary: Any = None) -> Dict[str, str]:
    """The staged packages to measure, ``{extension id: folder}``: each ``--package ID=DIR``, and from a stage summary
    its isolated-edit package and the production package it was made from, when not named."""
    out: Dict[str, str] = {}
    for item in getattr(args, "package", None) or []:
        pid, sep, folder = item.partition("=")
        if not sep or not pid or not folder:
            raise ValueError(f"--package takes ID=FOLDER, not {item!r}")
        out[pid] = folder
    if isinstance(summary, dict):
        for pid, key in ((ISOEDIT_EXTENSION, "package"), (LIBRARY_EXTENSION, "productionPackage")):
            if isinstance(summary.get(key), str) and summary[key]:
                out.setdefault(pid, summary[key])
    return out


def make_observer(args: argparse.Namespace, transport: Any) -> Any:
    """The run's observer (``--observe-via``): ``service`` (default) is this connected caller itself, ``shim`` starts
    SW-Agent's shim named by ``--shim``, ``none`` observes nothing (the evidence then says the reads are tied by title
    only)."""
    how = getattr(args, "observe_via", "service")
    if how == "none":
        return None
    if how == "shim":
        if not getattr(args, "shim", None):
            raise ValueError("--observe-via shim needs --shim (SwAgent.Shim.exe)")
        return ShimObserver(shim_argv(args.shim, getattr(args, "shim_instance", None)), wait=args.wait)
    return ServiceObserver(transport, wait=args.wait)


def service_operations(args: argparse.Namespace) -> Tuple[str, ...]:
    """What the caller asks SW-Agent to agree: runExtensionJob, and runQuery when it observes through itself."""
    return ("runExtensionJob", "runQuery") if getattr(args, "observe_via", "service") == "service" \
        else ("runExtensionJob",)


def connect_and_take_grant(args: argparse.Namespace, transport_factory: Callable[[], Any],
                           observer_factory: Optional[Callable[[Any], Any]]) -> Tuple[Any, Any, Optional[str]]:
    """Connect ONE service caller, then take the grant minted for it (:func:`take_grant`) and its observer: the
    transport (connected, the grant set), the observer (or None), and why nothing can be sent (None when all is set).
    The transport is returned whenever it was made, for the caller to close."""
    try:
        transport = transport_factory()
        transport.start()
    except Exception as exc:  # noqa: BLE001 - ServiceUnavailable and the like: nothing was sent
        return None, None, f"SW-Agent's service could not be reached: {scrub(str(exc))}"
    since = time.time()
    try:
        observer = (observer_factory or (lambda t: make_observer(args, t)))(transport)
    except ValueError as exc:
        return transport, None, str(exc)
    why = observer.check() if observer is not None else None
    if why:
        return transport, observer, why
    print(f"connected to SW-Agent as service {transport.service_name!r}; observing reads by "
          f"{getattr(observer, 'via', 'nothing')}; waiting up to {args.grant_wait:.0f} s for the grant file (mint it "
          "with sw_grant_service for this service NOW, while this caller is connected)")
    if getattr(observer, "via", None) == ShimObserver.via:
        print(f"Note: reads {SHIM_NO_GRANT}; evidence that needs one caller under one grant (the in-gate run's) will "
              "be incomplete, never verified.")
    grant, note = take_grant(args.grant_file, args.grant_wait, since)
    print(note)
    if grant is None:
        return transport, observer, "no grant came"
    try:
        transport.set_grant(grant)
    except ValueError as exc:
        return transport, observer, str(exc)
    return transport, observer, None


def run_live(args: argparse.Namespace, transport_factory: Optional[Callable[[], Any]] = None,
             clock: Callable[[], float] = time.perf_counter,
             observer_factory: Optional[Callable[[Any], Any]] = None) -> int:
    """``live``: the C# library's jobs through SW-Agent's service, under a grant, in two stages.

    Each stage connects ONE service caller, takes the grant minted for it after it connected (consumed, never reused),
    and sends everything under it. ``--stage build``: the fixture's job under a fresh key (written first, verbatim),
    ``part.build`` (a new part the gate makes, nothing saved), then ``part.read`` of that part by title: the baseline,
    read independently of the build, observed before and after (``sw_query observeDocument`` of the build's
    ``documentRef``, through this caller's ``runQuery`` unless ``--observe-via`` says otherwise). ``--stage edit-read``
    (after the operator set the edit target's global in SolidWorks and rebuilt): ``part.read`` again, observed the same
    way, then the evidence from all three receipts and both pairs of observations. The staged packages named
    (``--package``, ``--stage-summary``) are measured before the build and after the last read. Every receipt and
    observation is written as it comes (scrubbed), never over a file, so a stage that stops part way leaves what it
    had. ``observer_factory(transport)`` replaces the observer (an owner transport of the caller's own)."""
    from gear_generator.jobs import service  # noqa: PLC0415 - only this command talks to SW-Agent
    try:
        fixture = load_fixture(args.fixture, args.fixtures_dir)
        edit = None if args.no_edit else edit_target(fixture, args.edit_global, args.edit_to)
    except FixtureError as exc:
        print(f"Nothing started: {exc}")
        return EXIT_USAGE
    if args.stage == "edit-read" and not args.request_key:
        print("--stage edit-read needs the build's --request-key, to find its job and receipts.")
        return EXIT_USAGE
    if args.stage == "edit-read" and args.edit_method == EDIT_BY_HAND and not args.operator_attested:
        print("--stage edit-read needs --operator-attested: set the global in SolidWorks and rebuild first (or give "
              "SW-Agent's edit with --edit-method sw-agent --edit-write --edit-request).")
        return EXIT_USAGE
    if args.stage == "edit-read" and args.edit_method == EDIT_SW_AGENT and not (args.edit_write and args.edit_request):
        print("--edit-method sw-agent needs --edit-write (SW-Agent's receipt) and --edit-request (what was sent).")
        return EXIT_USAGE
    if args.edit_method == EDIT_IN_GATE:
        print("--edit-method in-gate is the isolated-edit probe's (qualification/isolated_edit.py live), not this "
              "command's.")
        return EXIT_USAGE
    try:
        extra = _side_files(args) if args.stage == "edit-read" else {}
        summary = load_file(args.stage_summary)[0] if getattr(args, "stage_summary", None) else None
        packages = packages_of(args, summary)
    except (OSError, ValueError) as exc:
        print(f"Nothing started: a side file or --package cannot be read ({type(exc).__name__}: {scrub(str(exc))}).")
        return EXIT_USAGE
    os.makedirs(args.out, exist_ok=True)
    key = args.request_key or new_request_key(fixture.name)
    files = _files(args.out, fixture.name, key)
    if args.stage == "build":
        if any(os.path.exists(files[k]) for k in ("job", "build", "read")):
            print(f"Nothing started: files for request {key} are already in {args.out}.")
            return EXIT_USAGE
        job = job_for(fixture, key)
        write_new(files["job"], job, verbatim=True)
    else:
        try:
            job, _ = load_file(files["job"])
            build_receipt, _ = load_file(files["build"])
        except (OSError, ValueError) as exc:
            print(f"Nothing started: the build stage's files for {key} cannot be read ({type(exc).__name__}).")
            return EXIT_USAGE
        if os.path.exists(files["editread"]):
            print(f"Nothing started: {files['editread']} exists already.")
            return EXIT_USAGE

    def factory() -> Any:
        owner = service.load_owner_token(args.owner_token_file) if args.owner_token_file else None
        return service.ServiceTransport(instance=args.instance, pipe_name=args.pipe, owner_token=owner,
                                        operations=service_operations(args))

    transport = observer = None
    after = None
    try:
        transport, observer, why = connect_and_take_grant(args, transport_factory or factory, observer_factory)
        if why:
            print(f"Nothing sent: {why}.")
            return EXIT_USAGE
        if args.stage == "build" and packages:
            write_new(files["stagedBefore"], {"packages": measure_packages(packages), "summary": summary})

        def read_route(title: str) -> Any:
            return service.ExtensionRoute(
                entry=ENTRY_READ, purpose=f"M1 qualification: read back fixture {fixture.name}.",
                summary=[f"Read the built {fixture.plan.kind} gear ({fixture.name}): equations, features, sketches, "
                         "bodies, volume."],
                effects="read-only", new_document=None, targets=[f"doc:{title}"], write_contract=None,
                recovery_policy=None)

        def send(job_data: Dict[str, Any], route: Any, path: str, what: str) -> Optional[Dict[str, Any]]:
            started = clock()
            try:
                result = transport.run(job_data, route, wait_seconds=args.wait)
            except Exception as exc:  # noqa: BLE001 - said, and the stage stops; nothing is sent again
                print(f"{what}: {type(exc).__name__}: {scrub(str(exc))}")
                return None
            seconds = clock() - started
            receipt = receipt_of(result)
            write_new(path, receipt)
            print(f"{what}: {result!r} in {seconds:.3f} s -> {path}")
            return dict(receipt, _seconds=seconds)

        def observed_read(job_data: Dict[str, Any], title: str, ref: str, path: str, seen: List[str], first: int,
                          what: str) -> Optional[Dict[str, Any]]:
            if observer is not None and ref:
                observe(observer, ref, f"{key}-o{first}", seen[0])
            elif observer is not None:
                print(f"{what}: SW-Agent named no documentRef for the part, so the read is not observed")
            receipt = send(job_data, read_route(title), path, what)
            if observer is not None and ref:
                observe(observer, ref, f"{key}-o{first + 1}", seen[1])
            return receipt

        if args.stage == "build":
            route = service.ExtensionRoute(
                entry=ENTRY_BUILD, purpose=f"M1 qualification: build fixture {fixture.name} with the library.",
                summary=[f"Build the {fixture.plan.kind} gear of fixture {fixture.name} in a new part.",
                         "Nothing is saved; the part is left open, untitled."],
                params={"preferences": list(BUILD_PREFERENCES)})
            built = send(job, route, files["build"], "part.build")
            if built is None:
                return EXIT_FAILED
            write_new(files["timing"], {"bridgeSeconds": built["_seconds"]})
            result, envelope, why = job_result(built)
            title = str(((result or {}).get("document") or {}).get("title") or "")
            if not title:
                print("The build named no document, so there is nothing to read: " + "; ".join(why))
                return EXIT_FAILED
            ref = str(((envelope.get("document") or {}).get("documentRef")) or "")
            read = observed_read(dict(job, job=ENTRY_READ, requestKey=key + "-r1"), title, ref, files["read"],
                                 files["readObserved"], 1, "part.read")
            if read is None:
                return EXIT_FAILED
            if edit is not None:
                print(f"Next: set {edit['global']!r} to {edit['to']} in {title} (from {edit['from']}) by hand and "
                      "rebuild, or through SW-Agent's live edit conditional on the baseline observation; then run "
                      f"this command again with --stage edit-read --request-key {key} and --operator-attested, or "
                      "--edit-method sw-agent --edit-write --edit-request (a fresh grant: this one is consumed)")
            return EXIT_OK
        result, envelope, _ = job_result(build_receipt)
        title = str(((result or {}).get("document") or {}).get("title") or "")
        ref = str(((envelope.get("document") or {}).get("documentRef")) or "")
        if title:
            after = observed_read(dict(job, job=ENTRY_READ, requestKey=key + "-r2"), title, ref, files["editread"],
                                  files["editreadObserved"], 3, "part.read after the edit")
    finally:
        if observer is not None:
            observer.close()
        if transport is not None:
            transport.close()
    try:
        read_receipt = load_file(files["read"])[0]
    except (OSError, ValueError):
        read_receipt = None

    def loaded(paths: Sequence[str]) -> Optional[List[Any]]:
        got = [load_file(p)[0] for p in paths if os.path.isfile(p)]
        return got or None
    if extra.get("observations") is None:
        extra["observations"] = loaded(files["readObserved"])
    if extra.get("edit_observations") is None:
        extra["edit_observations"] = loaded(files["editreadObserved"])
    if extra.get("staged") is None and os.path.isfile(files["stagedBefore"]):
        before = load_file(files["stagedBefore"])[0]
        named = {pid: folder for pid, folder in packages.items()}
        record = staged_record(before.get("packages") or {}, measure_packages(named) if named else {},
                               summary if summary is not None else before.get("summary"),
                               required=sorted(before.get("packages") or {}))
        write_new(files["staged"], record)
        extra["staged"] = record
    timing = load_file(files["timing"])[0] if os.path.isfile(files["timing"]) else {}
    data = csharp_evidence(fixture, job, build_receipt, read_receipt, after, edit, args.edit_method,
                           args.operator_attested, timing, **extra)
    path = _new_path(args.out, "m1-csharp", fixture.name, data["solidworks"]["revision"])
    write_new(path, data)
    print(f"{fixture.name}: evidence written: {path}; complete: {data['complete']}")
    _print_problems(data["problems"], data.get("missingFacts") or [])
    return EXIT_OK if data["complete"] else EXIT_FAILED


def _inputs(paths: Sequence[str]) -> Tuple[List[Any], List[str]]:
    loaded = [load_file(p) for p in paths]
    return [d for d, _ in loaded], [s for _, s in loaded]


def main_compare(args: argparse.Namespace) -> int:
    if os.path.exists(args.out):
        print("The report's path is taken; nothing was written (a report is never written over another).")
        return EXIT_USAGE
    try:
        (python, csharp, diffs), shas = _inputs((args.python_evidence, args.csharp_evidence, args.differences))
    except (OSError, ValueError) as exc:
        print(f"An input could not be read as JSON: {type(exc).__name__}.")
        return EXIT_FAILED
    report = compare_evidence(python, csharp, diffs, args.volume_tolerance, args.argument_tolerance)
    report["inputs"] = {"python": {"sha256": shas[0]}, "csharp": {"sha256": shas[1]},
                        "differences": {"sha256": shas[2], "rules": len(diffs.get("rules") or [])
                                        if isinstance(diffs, dict) else 0}}
    write_new(args.out, report)
    print(f"{report['fixture']}: verdict {report['verdict']}")
    for side, problems in report["evidenceProblems"].items():
        for problem in problems:
            print(f"  {side}: {compare.redact(problem)}")
    for c in report["checks"]:
        mark = "ok  " if c["ok"] is True else "FAIL" if c["ok"] is False else "--  "
        print(f"  {mark} {c['id']}: {compare.redact(c['detail'])}")
    for side, facts in report["missingFacts"].items():
        for fact in facts:
            print(f"  not shown ({side}): {compare.redact(fact)}")
    return EXIT_OK if report["ok"] else EXIT_FAILED


def main_draft(args: argparse.Namespace) -> int:
    if os.path.exists(args.out):
        print("The draft's path is taken; nothing was written.")
        return EXIT_USAGE
    try:
        (python, csharp), _ = _inputs((args.python_evidence, args.csharp_evidence))
    except (OSError, ValueError) as exc:
        print(f"An input could not be read as JSON: {type(exc).__name__}.")
        return EXIT_FAILED
    empty = {"schema": DIFFERENCES_SCHEMA, "schemaVersion": SCHEMA_VERSION, "rules": []}
    report = compare_evidence(python, csharp, empty)
    if report["callLog"] is None:
        print("The call logs could not be diffed: " + next(c["detail"] for c in report["checks"] if c["id"] == "call-log"))
        return EXIT_FAILED
    draft = draft_differences(report, python, csharp)
    write_new(args.out, draft)
    print(f"{len(draft['rules'])} draft rule(s) for {sum(r['count'] for r in draft['rules'])} difference(s) written "
          f"to {args.out}; each needs its reason and evidence before compare accepts it.")
    return EXIT_OK


def live_args(p: argparse.ArgumentParser) -> None:
    """A live run's options for how it observes its reads and what it records of the staged packages."""
    p.add_argument("--observe-via", choices=("service", "shim", "none"), default="service",
                   help="how each read is observed before and after (sw_query observeDocument of the part's "
                        "documentRef): service = this connected caller's own runQuery under its grant (default); "
                        "shim = SW-Agent's shim started from --shim (its own MCP session: NO proof the observations ran "
                        "under the grant, so in-gate evidence stays incomplete); none = not observed (the evidence "
                        "says so)")
    p.add_argument("--shim", default=None, help="SwAgent.Shim.exe, for --observe-via shim")
    p.add_argument("--shim-instance", default=None, help="the shim's --instance (a Debug build's test bridge)")
    p.add_argument("--package", action="append", default=[], metavar="ID=FOLDER",
                   help="a staged development package to hash before the first job and after the last "
                        "(e.g. gear-generator=%%TEMP%%\\gear-m1-dev-package); repeat for each")
    p.add_argument("--stage-summary", default=None,
                   help="stage-isolated-edit.ps1's -Summary file: its hashes are held to the package measured, and "
                        "its package and production package are measured when --package does not name them")


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description="M1's per-kind qualification of the C# library against the Python path.")
    sub = top.add_subparsers(dest="command", required=True)

    def fixtures_dir(p: argparse.ArgumentParser) -> None:
        p.add_argument("--fixtures-dir", default=FIXTURES_DIR, help="the M1 fixtures (default tests/fixtures/jobs/m1)")

    def edit_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--edit-global", default=None, help=f"the global the edit sets (default {EDIT_GLOBAL!r})")
        p.add_argument("--edit-to", default=None, help=f"the text it is set to (default: its number plus {EDIT_STEP})")
        p.add_argument("--no-edit", action="store_true", help="make no edit (the evidence is then incomplete)")

    def side_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--edit-method", choices=EDIT_METHODS, default=EDIT_BY_HAND,
                       help="who made the edit: a person in SolidWorks (with --operator-attested), SW-Agent's "
                            "conditional live edit (with --edit-write and --edit-request), or (csharp only) the "
                            "isolated-edit probe in the gate (--build is its isolated change's receipt; no --read; "
                            "--production-* corroborate the baseline)")
        p.add_argument("--build-full", default=None, help="the whole outcome of a cut build receipt "
                                                          "(its fullResultPath's content)")
        p.add_argument("--read-full", default=None, help="the whole outcome of a cut baseline read receipt")
        p.add_argument("--edit-read-full", default=None, help="the whole outcome of a cut after-edit read receipt")
        p.add_argument("--observations", default=None, nargs="+", metavar="OBS",
                       help="sw_query observeDocument observations of the part before and after the baseline read: "
                            "files in order, each one observation or receipt or a JSON list (live: read.observe-1 and "
                            "-2)")
        p.add_argument("--edit-observations", default=None, nargs="+", metavar="OBS",
                       help="the same, before and after the read after the edit")
        p.add_argument("--edit-write", default=None, help="SW-Agent's receipt of the edit (--edit-method sw-agent)")
        p.add_argument("--edit-request", default=None,
                       help="the request the SW-Agent edit was sent with: targets, expectedState, effects, …")

    r = sub.add_parser("reference", help="Windows, live: the Python reference build of one or more fixtures")
    # (live_args is module-level: isolated_edit.py's live command takes the same options.)
    r.add_argument("--pid", type=int, required=True, help="the disposable SolidWorks to attach to (no document open)")
    r.add_argument("--out", required=True, help="the folder the evidence files go to (new files)")
    r.add_argument("--fixture", action="append", help="a fixture name; repeat for several (needs --close)")
    r.add_argument("--all", action="store_true", help="every fixture in the folder (needs --close)")
    who = r.add_mutually_exclusive_group()
    who.add_argument("--sw-agent-status", help="SW-Agent's status.json (default: every one under %%LOCALAPPDATA%%)")
    who.add_argument("--sw-agent-not-running", action="store_true",
                     help="no SW-Agent bridge is running (taken only when there is no status file)")
    r.add_argument("--close", action="store_true", help="close each new part afterwards (never saved)")
    fixtures_dir(r)
    edit_args(r)

    f = sub.add_parser("fixtures", help="offline: validate every fixture and show its edit target")
    fixtures_dir(f)

    q = sub.add_parser("request", help="offline: the data-only job and the two runExtensionJob requests")
    q.add_argument("--fixture", required=True)
    q.add_argument("--out", required=True)
    q.add_argument("--request-key", default=None)
    q.add_argument("--read-target", default=None, help="the built part's title, for the read request")
    fixtures_dir(q)

    c = sub.add_parser("csharp", help="offline: the C# side's evidence from the service's receipts")
    c.add_argument("--fixture", required=True)
    c.add_argument("--job", required=True, help="the job exactly as it was submitted (request's .job.json)")
    c.add_argument("--build", required=True, help="the part.build receipt (terminal outcome, or the job result)")
    c.add_argument("--read", default=None, help="the part.read receipt straight after the build")
    c.add_argument("--edit-read", default=None, help="the part.read receipt after the operator's edit and rebuild")
    c.add_argument("--operator-attested", action="store_true",
                   help="the operator set the edit target's global in SolidWorks and rebuilt, before --edit-read")
    c.add_argument("--build-seconds", type=float, default=None, help="the build's time, as measured (reported only)")
    c.add_argument("--bridge-seconds", type=float, default=None, help="the round trip, as measured (reported only)")
    c.add_argument("--out", required=True)
    c.add_argument("--production-job", default=None,
                   help="in-gate: a separate production part.build job of the fixture, exactly as it was submitted")
    c.add_argument("--production-build", default=None, help="in-gate: its part.build service receipt")
    c.add_argument("--production-build-full", default=None, help="in-gate: the whole of that receipt when it was cut")
    c.add_argument("--production-read", default=None, help="in-gate: the service receipt of a part.read of its part "
                                                           "(whatever key it was sent under; recorded as it is)")
    c.add_argument("--production-read-full", default=None, help="in-gate: the whole of that receipt when it was cut")
    c.add_argument("--production-observations", default=None, nargs="+", metavar="OBS",
                   help="in-gate: sw_query observeDocument observations of the production part before and after "
                        "that read: files in order (live --stage build's read.observe-1 and -2), or one JSON list")
    c.add_argument("--staged", default=None, help="the staged record a live run wrote (<stem>.staged.json)")
    c.add_argument("--edit-log", default=None,
                   help="in-gate: SW-Agent worker-log lines holding the isolated-edit entry's edit-call line "
                        f"('{EDIT_CALLS_PREFIX.strip()} {{...}}'), copied from the worker's log: on success they are "
                        "in no receipt")
    side_args(c)
    fixtures_dir(c)
    edit_args(c)

    i = sub.add_parser("import-m0", help="offline: M0's reference.py evidence as a fixture's Python evidence, when it "
                                         "built that fixture's plan (run under the Python that ran the reference)")
    i.add_argument("m0_evidence", help="a gear-generator/m0-evidence python-reference file")
    i.add_argument("--fixture", required=True)
    i.add_argument("--out", required=True, help="the folder the evidence goes to (a new file)")
    fixtures_dir(i)

    v = sub.add_parser("live", help="Windows, live: the C# library's part.build and part.read through SW-Agent's "
                                    "service under a grant, in two stages")
    v.add_argument("--fixture", required=True)
    v.add_argument("--stage", required=True, choices=("build", "edit-read"))
    v.add_argument("--out", required=True, help="the folder for the job, the receipts and the evidence (new files)")
    v.add_argument("--grant-file", required=True,
                   help="a file the grant from sw_grant_service is written to (waited for; never written here)")
    v.add_argument("--grant-wait", type=float, default=600.0, help="seconds to wait for the grant file")
    v.add_argument("--owner-token-file", default=None,
                   help="the service's owner token (service.load_owner_token): keep one across both stages")
    where = v.add_mutually_exclusive_group()
    where.add_argument("--instance", default=None, help="the SW-Agent bridge instance (a test bridge's)")
    where.add_argument("--pipe", default=None, help="the agent pipe's full name")
    v.add_argument("--wait", type=float, default=900.0, help="seconds to wait for each job to finish")
    v.add_argument("--request-key", default=None, help="edit-read: the build stage's request key")
    v.add_argument("--operator-attested", action="store_true",
                   help="edit-read: the operator set the edit target's global in SolidWorks and rebuilt")
    live_args(v)
    side_args(v)
    fixtures_dir(v)
    edit_args(v)

    k = sub.add_parser("compare", help="offline: one fixture's Python evidence against its C# evidence")
    k.add_argument("python_evidence")
    k.add_argument("csharp_evidence")
    k.add_argument("--differences", required=True, help=f"an {DIFFERENCES_SCHEMA} file")
    k.add_argument("--out", required=True, help="the report to write; must not exist")
    k.add_argument("--volume-tolerance", type=float, default=VOLUME_TOLERANCE)
    k.add_argument("--argument-tolerance", type=float, default=ARGUMENT_TOLERANCE)

    d = sub.add_parser("draft-differences", help="offline: a differences file to fill in, from the unexplained diffs")
    d.add_argument("python_evidence")
    d.add_argument("csharp_evidence")
    d.add_argument("--out", required=True)
    return top


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        args = parser().parse_args(argv)
    except SystemExit:
        return EXIT_USAGE
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    return {"reference": main_reference, "fixtures": main_fixtures, "request": main_request, "csharp": main_csharp,
            "live": run_live, "compare": main_compare, "draft-differences": main_draft,
            "import-m0": main_import_m0}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
