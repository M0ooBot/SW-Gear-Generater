r"""PLAN-MCP M0: one plain spur gear (m 1.5, z 25, bore 10) built by the C# trial through SW-Agent, timed, as evidence.

    python.exe probe\csharp\spur_trial.py --snippet JOINED.cs --shim C:\path\to\SwAgent.Shim.exe
                                          --expect-revision 34.0.0 --out-dir C:\path\to\new-folder          (checks only)
    ... the same with --go                                                                              (runs the trial)
    python.exe probe\csharp\spur_trial.py --read-after-edit C:\path\to\run.json --run repeat --snippet READ.cs
                                          --attest-manual-edit
                                          --shim ... --expect-revision 34.0.0 --out-dir C:\path\to\another-folder
                                                                      (reads that run's part after the by-hand edit)

The C# is the one method body ``probe/csharp/join_spur.py`` joins from ``probe/csharp/spur``; the runner sends the file
it is given and records its sha256 and size. Each new build and post-edit read must match its checkout variant. The job is
``jobs.serialise.spur_trial_job`` for the spec ``reference.py`` builds, so the two sides of ``compare.py`` are one gear.

What it does, through ``gear_generator.jobs.transport.ShimTransport`` (``--caller windows``; ``--instance NAME`` reaches
a Debug build's test bridge):

1. ``sw_status``, checked by ``admit_part_creation`` (ready, attached, no modal box, agent-v1 and agent-managed
   isolated part creation, ``requestKey``, the preference ``swInputDimValOnCreate`` granted, the revision against
   SW-Agent's qualification: ``unverified-revision`` only with ``--allow-unverified-revision``), with ``batch``:
   ``isolatedPartCreation.batch`` true and the worker's Kit new enough for the created part's scopes (the C# holds
   ``Kit.Batch(ctx.Document)`` and ``Kit.Prefs.With``); and here besides, the attached revision is exactly
   ``--expect-revision``. Any gap stops the run before anything that writes is sent.
2. Without ``--go`` it stops there.
3. With ``--go``: SolidWorks' open documents, by ``sw_query`` ``return OpenDocuments();`` (Kit.Read: each document's
   Title, Path and Dirty); then the run ``first`` and, unless ``--no-repeat`` or the first did not succeed, the run
   ``repeat``. Each is one ``ShimTransport.run``: ``sw_run_snippet``, ``newDocument: "part"``, agent-v1,
   agent-managed, ``params.preferences: ["swInputDimValOnCreate"]``, the job as ``params.job``, and a fresh
   ``requestKey`` that is the job's own ``requestKey`` too (checked before it is sent). The code is the same string
   both times, so the repeat is the run SW-Agent's compilation cache (keyed by the code's hash) should serve.
4. After each run: ``sw_status`` again (``dimension_trial.session_drift``: no modal box, the same SolidWorks, revision
   and worker generation), the open documents again, and SW-Agent's timing log read for the run's worker jobs.

It never answers a dialog, never sends a request twice and never retries: a lost answer, a job still pending at
``--wait`` or a cut result whose whole cannot be read is recorded with its key or job id, and the run stops there. It
cleans up nothing, closes nothing and saves nothing: each run's new part stays open and unsaved, retained by SW-Agent
under its change (``sw_cleanup_change`` with the change id and artifact removes one, after the user confirms it in
SW-Agent's tray; this script never asks for it).

What it records, in ``--out-dir`` (a new folder; it refuses one that exists, and never writes over a file):

* ``run.json``: everything, unredacted and private (it holds the titles and paths of the user's open documents and
  SW-Agent's paths; it is not committed as it is). The admission and the route's capability block; the open
  documents before the runs (``openDocumentsBefore``); each run's request key, the job's and the code's sha256, the
  outcome, the whole answer (``result``: the payload, and ``full`` from ``fullResultPath`` when it was cut), the
  snippet's value, ``stoppedAt`` and ``failures`` from it, the change id, the queue receipt, the artifact refs,
  ``receipt`` (SW-Agent's stage, outcome, route, verification, document, artifacts and findings), the open documents
  after it (``openDocumentsAfter``), the worker generation before and after (``engaged`` only when the two agree),
  the elapsed time the caller measured, the timing-log lines matched, and every gap as a sentence.
* ``evidence.json`` (with ``--go``): the C# side of ``compare.py``'s evidence, redacted, from the first run. Its
  ``complete`` is true only when ``compare.evidence_problems`` finds nothing to say; otherwise ``problems`` says what.

Where each timing comes from: ``bridgeSeconds`` is the caller's own clock round ``ShimTransport.run`` (submission to
settled answer). ``compileSeconds`` is the sum of ``compileMs`` over SW-Agent's timing-log lines (``<data root>\logs\
timing-<date>.jsonl``, local date; ``--timing-log`` names it) whose ``jobId`` is one of the run's worker jobs (from its
``queueReceipt``) or whose ``changeId`` is the run's. ``buildSeconds`` is the C# trial's own clock at the end of its
verify (``timing.verifyMs``, cumulative from the job's start: trig, the ops, the batch's rebuild, the rebuild, the
verify; the gate's own new part is before its clock starts, the read-back after). A timing that cannot be found is
``null`` and named in the gaps; nothing is estimated.

How the C# result (``main_build.csx``'s ``ctx.SetResult``, BuildResult-shaped, PLAN-MCP §2.4) becomes ``compare.py``'s
evidence (``carried``), one rewrite of form each, no value made up:

* ``build``: the top-level ``ok``, ``rebuilt``, ``trig``, ``failures``, ``stoppedAt``, and as the reference's
  ``build`` has them, ``checks``, ``features`` (the names the build kept), ``dimensions`` and ``doneCount``.
* ``document``: ``title`` and ``path``, ``saved`` false when the top-level ``saved`` is ``""`` (BuildResult's "saved
  to no path"), and ``closedAfter`` false (this script closes nothing).
* ``features`` and ``featureErrors`` from ``read.featureStates`` ([name, type, code, warning], the top-level walk
  ``Session.feature_states`` makes, which the reference's evidence uses). Never from BuildResult's ``features`` (the
  names kept) or ``read.features`` (``Session._walk``'s tree, sub-features included, so an absorbed sketch is listed
  twice). A value without ``featureStates`` (the C# before 2026-12-01) gives no ``features``, and says so; its
  ``read.featureErrors``, a top-level ``GetErrorCode2`` walk of its own, is still its ``featureErrors``.
* ``read.equations`` ``[[text, value]]`` and ``read.sketches`` ``{name: status}`` as lists of objects;
  ``read.bodies`` and ``read.volumeMm3`` as they are.
* ``callLog``: ``format``, ``complete``, ``problems``, ``untracedReached`` (only when the C# gives it), its ``entries``
  as phase ``build`` (its ``kit`` entries included, as compare reads them) and ``readLog.entries`` as ``readback``.
* ``preference.inputDimValOnCreate``: the bools the C# read with ``GetUserPreferenceToggle`` before, inside and after
  Kit's scope; one it could not read (its sentence in place of a bool) is left out and named in ``problems``.

Besides compare's keys: ``host`` from the open documents read here before the first run and after the last (counts,
``othersUnchanged``, each change to a document open before by placeholder only, ``<user document N>``; the parts the
runs made, as SW-Agent's receipts name them, are expected new), with ``swAgentBystandersPreserved``, SW-Agent's own
``verification.bystandersPreserved`` for each run, beside it and never in place of it; and ``swAgentReceipts``, each
run's stage, outcome, verification, findings and created part, which is where what the call log's ``kit`` entries
did (in SW-Agent's code, not traced here) is vouched for. A receipt that does not say ``bystandersPreserved`` true is
a gap.

**Gaps the trial does not fill**, which ``compare.evidence_problems`` names until they are: ``teethEdit`` (PLAN-MCP M0
makes the "No. of Teeth" 25 -> 40 edit by hand, after the runs: ``--read-after-edit`` reads it). A failed build throws
after ``SetResult``, so its value does not come back: ``stoppedAt`` is then read from the error's own sentence ("...
failed at <stoppedAt>: ..."), and the answer's ``log`` (the C#'s ``ctx.Log`` lines, when SW-Agent hands them back) is
kept.

Reading the part after the by-hand edit (``--read-after-edit RUN_JSON --run first|repeat``)
----------------------------------------------------------------------------------------------
Nothing is built and nothing is written to SolidWorks. From the saved ``run.json`` it takes the chosen run's created
part as SW-Agent's receipt names it (its one artifact's ``documentRef`` and title, which the C# value's title and the
receipt's document must both match, made untitled, from a build whose own read has "No. of Teeth" 25); the spec and
plan must be this script's. Then: ``sw_status`` (the revision expected and the run's, the run's SolidWorks process);
``sw_query`` with ``observeDocument`` the ``documentRef`` and code that reads ``doc:<title>`` (SW-Agent refuses a
reference that no longer resolves, a closed part or one replaced, and a title that is not that part's); the joined
``--variant read`` as a read-only ``sw_run_snippet`` on ``doc:<title>`` with the run's own job; the observation again,
which must be the same document at the same stamp. The read must find exactly one open document of that title, a
part, untitled, and read "No. of Teeth" 40, ``NeedsRebuild2`` 0, no top-level feature in error, every sketch fully
defined and one body; and the part's stamp must have moved since the build. The operator confirms the manual edit and
rebuild with ``--attest-manual-edit``. Without confirmation, the read is recorded and M0 stays incomplete.
``method`` records the attested edit and ``rebuilt`` stands for what was read
(``rebuiltFrom``), not a rebuild seen. Anything short of that writes no ``teethEdit`` and says why; when the part
cannot be read at all, the run's retained part (its change, artifact, documentRef, stamp) is printed and recorded.
``--out-dir`` gets ``read.json`` (private) and ``evidence.json``: the saved run's evidence again, by this version's
rules, with the ``teethEdit`` the read gave.

Exit: 0 every run succeeded and the evidence is complete; 1 a run (or the read) was sent and did not succeed, or the
evidence is incomplete; 2 not admitted, not run, refused, or stopped by the transport; 3 checks only (no ``--go``).
"""

from __future__ import annotations

import argparse
import copy
import datetime
import hashlib
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, List, Mapping, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))

from gear_generator import __version__  # noqa: E402
from gear_generator.gears.equations import split_equation  # noqa: E402
from gear_generator.jobs import serialise  # noqa: E402
from gear_generator.jobs.transport import (  # noqa: E402
    MAX_CODE_CHARACTERS, AcknowledgementLost, DialogHeld, NotAdmitted, ShimTransport, SnippetRoute, StillPending,
    TransportError, TruncatedResult, admit_part_creation, new_request_key,
)
from gear_generator.spec import KIND_SPUR, PROCESS_MACHINED, GearSpec  # noqa: E402


def _load(name: str, file: str) -> Any:
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(name, HERE / file)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


compare = _load("m0_compare", "compare.py")
dimension = _load("dimension_trial", "dimension_trial.py")
join_spur = _load("m0_join_spur", "join_spur.py")

PREFERENCE = dimension.PREFERENCE                       # swInputDimValOnCreate
RUNS = ("first", "repeat")
PURPOSE = "Gear Generator M0 trial: one plain spur gear (m 1.5, z 25, bore 10) built by C# on a new part, never saved"
READ_PURPOSE = ("Gear Generator M0 trial: read back the spur part an earlier run built, after its teeth were changed "
                "by hand (read-only)")
BUILD_KEYS = ("ok", "rebuilt", "trig", "failures", "stoppedAt")
FAILED_AT = re.compile(r"\bfailed at (.+?): ")
OPEN_DOCUMENTS = "return OpenDocuments();"              # Kit.Read.OpenDocuments: DocInfo rows, C# names
RECEIPT_KEYS = ("stage", "outcome", "route", "writeContract", "recoveryPolicy", "recoveryGuarantee", "verification",
                "document", "artifacts", "findings")
DOCUMENT_REF = re.compile(r"document:[0-9a-f]{32}")
PLAIN_TITLE = re.compile(r"[^\"\\\r\n]{1,255}")           # a title that goes into a C# string literal as it is
NO_VERIFY_MS = "The C# value has no timing.verifyMs (its build did not reach the end of verify)."
STALE_GAP = "The C# value has no timing."                # this sentence's prefix, also the first runner's own
EXIT_PASSED, EXIT_FAILED, EXIT_NOT_RUN, EXIT_CHECKS_ONLY = 0, 1, 2, 3


# --------------------------------------------------------------------------------------------------- the request

def trial_spec() -> GearSpec:
    """M0's spur, every field written out as ``reference.reference_spec`` writes it (a test holds the two together)."""
    return GearSpec(kind=KIND_SPUR, recipe="", module="1.5", teeth="25", pressure_angle="20", face_width="10",
                    bore="10", profile_shift="0", process=PROCESS_MACHINED)


def read_snippet(path: Path) -> str:
    """The joined C#, as given. Raises ``ValueError`` for an empty file or one over SW-Agent's limit."""
    code = path.read_bytes().decode("utf-8-sig")
    if not code.strip():
        raise ValueError(f"{path.name} is empty.")
    units = join_spur.code_units(code)
    if units > MAX_CODE_CHARACTERS:
        raise ValueError(f"{path.name} is {units} UTF-16 code units, over SW-Agent's {MAX_CODE_CHARACTERS}.")
    return code


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def request(spec: GearSpec, code: str, timeout_minutes: int, key: Optional[str] = None) -> tuple:
    """(key, job JSON, route) for one run: one request key, in the job and on the route. Raises ``JobError`` or
    ``ValueError`` before anything is sent when the two would disagree or the bridge would refuse the route."""
    key = key or new_request_key()
    job = serialise.spur_trial_job(spec, key)
    route = SnippetRoute(code=code, purpose=PURPOSE, params={"preferences": [PREFERENCE]},
                         timeout_minutes=timeout_minutes, request_key=key)
    sent = route.arguments(job)
    if json.loads(job)["requestKey"] != key or sent["requestKey"] != key \
            or json.loads(sent["params"]["job"])["requestKey"] != key:
        raise ValueError("The job's requestKey and the route's are not the same key; nothing is sent.")
    return key, job, route


def admit(status: Mapping[str, Any], expect_revision: str, allow_unverified: bool) -> Any:
    """``admit_part_creation`` with the preference and the batch scope (and so the worker's Kit), then the exact
    revision. Raises ``NotAdmitted`` naming every gap it finds."""
    reasons: List[str] = []
    admission = None
    try:
        admission = admit_part_creation(status, preferences=[PREFERENCE], batch=True,
                                        allow_unverified_revision=allow_unverified)
    except NotAdmitted as refused:
        reasons.extend(refused.reasons)
    revision = (status.get("solidWorks") or {}).get("revision") if isinstance(status.get("solidWorks"), Mapping) \
        else None
    if revision != expect_revision:
        reasons.append(f"The attached SolidWorks is revision {revision!r}, not the {expect_revision} expected.")
    if reasons:
        raise NotAdmitted(list(dict.fromkeys(reasons)))
    return admission


def worker_generation(status: Mapping[str, Any]) -> Optional[str]:
    caps = status.get("writeCapabilities") if isinstance(status.get("writeCapabilities"), Mapping) else {}
    value = status.get("workerGeneration", caps.get("workerGeneration"))
    return value if isinstance(value, str) else None


# --------------------------------------------------------------------------------------------------- timings

def default_timing_log(instance: Optional[str], environ: Mapping[str, str] = os.environ,
                       today: Optional[datetime.date] = None) -> Optional[Path]:
    """SW-Agent's timing log for today (local date) under Windows' LOCALAPPDATA; None elsewhere."""
    local = environ.get("LOCALAPPDATA")
    if os.name != "nt" or not local:
        return None
    day = (today or datetime.date.today()).isoformat()
    return Path(local) / ("SwAgentData" + (f"-{instance}" if instance else "")) / "logs" / f"timing-{day}.jsonl"


def receipt_job_ids(receipt: Any) -> List[str]:
    """The worker job ids a queue receipt names: its own ``jobId``, or each of a change's ``jobs``."""
    if not isinstance(receipt, Mapping):
        return []
    found = [receipt.get("jobId")] + [j.get("jobId") for j in receipt.get("jobs") or () if isinstance(j, Mapping)]
    return list(dict.fromkeys(i for i in found if isinstance(i, str) and i))


def timing_lines(path: Optional[Path], job_ids: Sequence[str], change_id: Optional[str]) -> tuple:
    """(lines, problem): the timing-log records of these jobs or this change, read once; problem is a sentence or
    None."""
    if path is None:
        return [], "No SW-Agent timing log was named (--timing-log) or found, so compileSeconds is not known."
    if not job_ids and not change_id:
        return [], "The answer named no worker job and no change, so its timing-log lines cannot be found."
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        return [], f"SW-Agent's timing log could not be read ({type(error).__name__}), so compileSeconds is not known."
    lines = []
    for raw in text.splitlines():
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        if isinstance(line, dict) and (line.get("jobId") in job_ids or (change_id and line.get("changeId") == change_id)):
            lines.append(line)
    return lines, None if lines else "SW-Agent's timing log has no line for this run's jobs or change."


def seconds_from(lines: Sequence[Mapping[str, Any]], key: str) -> Optional[float]:
    """The sum of ``key`` (milliseconds) over the lines that carry it, in seconds; None when none does."""
    values = [line[key] for line in lines if isinstance(line.get(key), (int, float)) and not isinstance(line.get(key), bool)]
    return round(sum(values) / 1000.0, 6) if values else None


def build_seconds(value: Any) -> Optional[float]:
    """The C#'s own clock at the end of its verify (``timing.verifyMs``), in seconds; None when it did not get there."""
    timing = value.get("timing") if isinstance(value, Mapping) else None
    ms = timing.get("verifyMs") if isinstance(timing, Mapping) else None
    return round(ms / 1000.0, 6) if isinstance(ms, (int, float)) and not isinstance(ms, bool) else None


# --------------------------------------------------------------------------------------------------- the host

def open_documents(transport: Any) -> tuple:
    """(rows, problem): SolidWorks' open documents now, each ``{title, path, dirty, type}``, by ``sw_query``
    ``OpenDocuments()`` (Kit.Read's DocInfo, under its C# names); (None, a sentence) when they cannot be known."""
    try:
        result = transport.call("sw_query", {"code": OPEN_DOCUMENTS})
        if result.pending:
            result = transport.settle(result.payload.get("id"), wait_seconds=60)
    except (TransportError, ValueError) as error:
        return None, f"sw_query OpenDocuments() was not answered ({type(error).__name__}), so the open documents " \
                     "are not known."
    if not result.succeeded:
        return None, f"sw_query OpenDocuments() did not succeed ({result.error_code}: {result.error_message}), so " \
                     "the open documents are not known."
    try:
        value = result.value("value")
    except TransportError:
        return None, "sw_query OpenDocuments() was cut and not read whole, so the open documents are not known."
    if not isinstance(value, list):
        return None, "sw_query OpenDocuments() gave no list, so the open documents are not known."
    rows = []
    for item in value:
        if not (isinstance(item, Mapping) and isinstance(item.get("Title"), str) and isinstance(item.get("Dirty"), bool)
                and (item.get("Path") is None or isinstance(item.get("Path"), str))):
            return None, "sw_query OpenDocuments() gave a row without Title, Path and Dirty as DocInfo names them, so " \
                         "the open documents are not known."
        rows.append({"title": item["Title"], "path": item.get("Path") or "", "dirty": item["Dirty"],
                     "type": item.get("Type")})
    return rows, None


def created_titles(runs: Sequence[Mapping[str, Any]]) -> List[str]:
    """The untitled parts the runs made, as SW-Agent's receipts name them (the document, and each artifact's)."""
    titles = []
    for run in runs:
        receipt = run.get("receipt") if isinstance(run.get("receipt"), Mapping) else {}
        docs = [receipt.get("document")] + [a.get("document") for a in receipt.get("artifacts") or ()
                                            if isinstance(a, Mapping)]
        titles += [d["title"] for d in docs if isinstance(d, Mapping) and isinstance(d.get("title"), str)
                   and d["title"] and d.get("path") == ""]
    return list(dict.fromkeys(titles))


def judge_host(before: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]],
               ours: Sequence[str]) -> dict:
    """reference.judge_host's sentences over the open documents read here: each document open before the runs is
    named only as ``<user document N>``; the runs' own untitled parts (``ours``) are the documents expected new."""
    changes: List[str] = []
    later: dict = {}
    for row in after:
        later.setdefault((row["title"], row["path"]), row["dirty"])
    for n, row in enumerate(before, start=1):
        key = (row["title"], row["path"])
        if key not in later:
            changes.append(f"<user document {n}> is no longer open")
        elif later[key] != row["dirty"]:
            changes.append(f"<user document {n}>'s unsaved-changes flag went from {row['dirty']} to {later[key]}")
    known = {(r["title"], r["path"]) for r in before}
    new = sorted(key for key in later if key not in known)
    expected = sorted({(title, "") for title in ours})
    if new != expected:
        changes.append(f"{len(new)} document(s) opened during the runs where {len(expected)} (the runs' own parts) "
                       "was expected")
    return {"openDocumentsBefore": len(before), "openDocumentsAfter": len(after), "othersUnchanged": not changes,
            "changes": changes}


def host_evidence(before: Any, runs: Sequence[Mapping[str, Any]]) -> Optional[dict]:
    """compare's ``host`` from the documents open before the first run and after the last; None when either is not
    known. SW-Agent's own ``bystandersPreserved`` for each run is beside it, never in place of it."""
    after = runs[-1].get("openDocumentsAfter") if runs else None
    if not isinstance(before, list) or not isinstance(after, list):
        return None
    host = judge_host(before, after, created_titles(runs))
    host["observedBy"] = "sw_query OpenDocuments(), before the first run and after the last"
    host["swAgentBystandersPreserved"] = {
        run["run"]: ((run.get("receipt") or {}).get("verification") or {}).get("bystandersPreserved")
        for run in runs}
    return host


# --------------------------------------------------------------------------------------------------- one run

def receipt_of(payload: Mapping[str, Any], full: Any) -> dict:
    """What SW-Agent's answer says of the change: the queue receipt (on the payload; a cut result's file leaves it
    out), the artifact refs, the C#'s log lines, and ``receipt`` (stage, outcome, route, verification, document,
    artifacts, findings), from the whole result when it was cut."""
    whole = full if isinstance(full, Mapping) and "ok" in full else payload
    return {"queueReceipt": payload.get("queueReceipt", whole.get("queueReceipt")),
            "artifactRefs": dimension.artifact_refs(whole) or dimension.artifact_refs(payload),
            "log": whole.get("log", payload.get("log")),
            "receipt": {key: whole[key] for key in RECEIPT_KEYS if key in whole}}


def receipt_gaps(record: Mapping[str, Any]) -> List[str]:
    """A receipt that does not vouch for the documents open beside the run."""
    verification = (record.get("receipt") or {}).get("verification")
    if isinstance(verification, Mapping) and verification.get("bystandersPreserved") is True:
        return []
    return ["SW-Agent's receipt does not report verification.bystandersPreserved true, so SW-Agent did not vouch "
            "that the documents open beside the run were kept as they were."]


def run_once(transport: ShimTransport, label: str, spec: GearSpec, code: str, admitted: Mapping[str, Any], args,
             runs: list) -> dict:
    """One submission and what came of it. The record is in ``runs`` before anything is sent, so what is known
    survives a failure part-way."""
    key, job, route = request(spec, code, args.timeout_minutes)
    record: dict = {"run": label, "requestKey": key, "jobSha256": sha256(job), "codeSha256": sha256(code),
                    "outcome": "not-sent", "succeeded": False, "gaps": []}
    runs.append(record)
    print(f"\nRun {label}: request {key}. SW-Agent makes a new part and the C# builds the gear in it.")
    record["sentAt"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")
    started = time.monotonic()
    result = None
    try:
        result = transport.run(job, route, wait_seconds=args.wait)
    except DialogHeld as held:
        record.update(outcome="modal-dialog", jobId=held.job_id, result={"payload": held.payload})
        print(f"  STOPPED: SolidWorks shows {held.dialog.get('title')!r}. Nothing answers it; the user does, then "
              f"sw_change {held.job_id} gives the result.")
    except StillPending as pending:
        record.update(outcome="still-pending", jobId=pending.job_id, result={"payload": pending.payload})
        print(f"  NOT SETTLED after {args.wait:g} s: job {pending.job_id}. It is not sent again; poll it.")
    except AcknowledgementLost as lost:
        record.update(outcome="acknowledgement-lost", error=str(lost))
        print(f"  NO ANSWER: request {lost.request_key} may have run. It is not sent again; ask SW-Agent for it by "
              "that key.")
    except TruncatedResult as cut:
        record.update(outcome="truncated-unread", error=str(cut))
        record["gaps"].append("The answer was cut and its whole could not be read, so it is not here.")
        print(f"  NOT READ: {cut}")
    except TransportError as error:
        record.update(outcome="transport-error", error=f"{type(error).__name__}: {error}")
        print(f"  STOPPED: {error}")
    finally:
        record["bridgeSeconds"] = round(time.monotonic() - started, 3)
    if result is not None:
        _answered(record, result)
    _after(transport, record, admitted, args)
    return record


def _answered(record: dict, result: Any) -> None:
    payload = dict(result.payload)
    record["result"] = {"payload": payload, **({"full": result.full} if result.truncated else {})}
    record.update(outcome="answered" if result.succeeded else "failed", ok=result.ok, succeeded=result.succeeded,
                  errorCode=result.error_code, errorMessage=result.error_message, changeId=result.change_id,
                  **receipt_of(payload, result.full))
    value, field = dimension.snippet_value(result) if result.ok else (None, None)
    record["value"], record["valueField"] = value, field
    if isinstance(value, Mapping):
        record["stoppedAt"], record["failures"] = value.get("stoppedAt"), value.get("failures")
    elif result.error_message and FAILED_AT.search(result.error_message):
        record["stoppedAt"] = FAILED_AT.search(result.error_message).group(1)
        record["stoppedAtFrom"] = "errorMessage"
    if isinstance(value, Mapping):
        if value.get("ok") is False or value.get("stoppedAt"):
            record["succeeded"] = False
            record["outcome"] = "failed"
    elif result.ok:
        record["gaps"].append("The answer was ok and carried no value from the C#.")
    if not record["changeId"]:
        record["gaps"].append("The answer named no change id, so the part it may have made is not tied to a change.")
    record["gaps"].extend(receipt_gaps(record))
    word = "SUCCEEDED" if record["succeeded"] else "DID NOT SUCCEED"
    print(f"  {word}: change {record['changeId']}, retained {', '.join(record['artifactRefs']) or 'nothing named'}")
    if not result.ok:
        print(f"  {result.error_code}: {result.error_message}")
    if record.get("stoppedAt"):
        print(f"  stopped at {record['stoppedAt']}: {record.get('failures')}")


def _after(transport: ShimTransport, record: dict, admitted: Mapping[str, Any], args) -> None:
    before = admitted.get("workerGeneration")
    generation = {"before": before, "after": None, "engaged": None}
    record["workerGeneration"] = generation
    try:
        status = transport.status().payload
    except TransportError as error:
        record["gaps"].append(f"sw_status could not be read after the run ({type(error).__name__}), so the worker "
                              "that ran it is not known.")
        status = None
    if status is not None:
        generation["after"] = worker_generation(status)
        record["drift"] = dimension.session_drift(admitted, status)
        if before is not None and before == generation["after"]:
            generation["engaged"] = before
        else:
            record["gaps"].append(f"The worker generation was {before!r} before the run and {generation['after']!r} "
                                  "after it, so which worker ran it is not known.")
    record["openDocumentsAfter"], problem = open_documents(transport)
    if problem:
        record["gaps"].append(problem)
    lines, problem = timing_lines(args.timing_log, receipt_job_ids(record.get("queueReceipt")), record.get("changeId"))
    record["timingLog"] = lines
    if problem:
        record["gaps"].append(problem)
    record["compileSeconds"] = seconds_from(lines, "compileMs")
    record["workerSeconds"] = seconds_from(lines, "workerMs")
    record["buildSeconds"] = build_seconds(record.get("value"))
    if lines and record["compileSeconds"] is None:
        record["gaps"].append("SW-Agent's timing-log lines for this run carry no compileMs.")
    if record.get("value") is not None and record["buildSeconds"] is None:
        record["gaps"].append(NO_VERIFY_MS)
    for line in record.get("drift") or ():
        print(f"  problem: {line}")
    print(f"  {record['bridgeSeconds']} s through the bridge; compile {record['compileSeconds']} s, build "
          f"{record['buildSeconds']} s; worker generation {generation['engaged'] or 'not known'}")


def refreshed(record: Mapping[str, Any]) -> dict:
    """A run as a saved ``run.json`` holds it, with what this version derives from its raw answer taken again: the
    receipt fields (the first runner read the queue receipt from a cut result's file, which leaves it out),
    ``buildSeconds`` from ``timing.verifyMs`` (the first runner looked for ``timing.buildSeconds``, which the C# never
    gave, and its gap sentence goes), and the receipt's bystander gap. Nothing it did not record is added."""
    out = copy.deepcopy(dict(record))
    result = out.get("result") if isinstance(out.get("result"), Mapping) else {}
    if isinstance(result.get("payload"), Mapping):
        for key, value in receipt_of(result["payload"], result.get("full")).items():
            if out.get(key) in (None, [], {}):
                out[key] = value
    out["gaps"] = [g for g in out.get("gaps") or () if not g.startswith(STALE_GAP)]
    out["buildSeconds"] = build_seconds(out.get("value"))
    if out.get("value") is not None and out["buildSeconds"] is None:
        out["gaps"].append(NO_VERIFY_MS)
    if "result" in out:
        out["gaps"].extend(g for g in receipt_gaps(out) if g not in out["gaps"])
    return out


# --------------------------------------------------------------------------------------------------- evidence

def _rows(items: Any, names: Sequence[str]) -> Any:
    """``[[a, b], ...]`` as ``[{names[0]: a, ...}, ...]``; anything else (compare's own form included) as it is."""
    if isinstance(items, list) and all(isinstance(i, list) and len(i) == len(names) for i in items):
        return [dict(zip(names, i)) for i in items]
    return items


def carried(value: Any) -> dict:
    """compare.py's evidence keys from a C# value (a build's, or main_read's), each rewritten in form only (the
    module's head lists them); None for a key the value does not give."""
    value = value if isinstance(value, Mapping) else {}
    read = value.get("read") if isinstance(value.get("read"), Mapping) else {}
    out: dict = dict.fromkeys(("document", "build", "equations", "features", "featureErrors", "sketches", "bodies",
                               "volumeMm3", "callLog", "preference"))
    if any(key in value for key in BUILD_KEYS):
        out["build"] = {key: value.get(key) for key in BUILD_KEYS}
        for key in ("checks", "features", "dimensions"):
            if key in value:
                out["build"][key] = value[key]
        if isinstance(value.get("done"), list):
            out["build"]["doneCount"] = len(value["done"])
    document = value.get("document")
    if isinstance(document, Mapping):
        out["document"] = {"title": document.get("title"), "path": document.get("path"),
                           **({"saved": False} if value.get("saved") == "" else {})}
    if "equations" in read:
        out["equations"] = _rows(read["equations"], ("text", "value"))
    states = read.get("featureStates")
    if isinstance(states, list) and all(isinstance(s, list) and len(s) == 4 for s in states):
        out["features"] = [{"name": s[0], "type": s[1]} for s in states]
        out["featureErrors"] = [{"name": s[0], "code": s[2], "warning": s[3]} for s in states if s[2] != 0]
    elif "featureErrors" in read:
        out["featureErrors"] = _rows(read["featureErrors"], ("name", "code", "warning"))
    sketches = read.get("sketches")
    out["sketches"] = [{"name": n, "status": s} for n, s in sketches.items()] if isinstance(sketches, Mapping) \
        else sketches
    out["bodies"], out["volumeMm3"] = read.get("bodies"), read.get("volumeMm3")
    log = value.get("callLog")
    if isinstance(log, Mapping) and "phases" not in log and "entries" in log:
        rewritten = {key: log[key] for key in log if key != "entries"}
        rewritten["phases"] = {"build": log["entries"]}
        reads = value.get("readLog")
        if isinstance(reads, Mapping) and isinstance(reads.get("entries"), list):
            rewritten["phases"]["readback"] = reads["entries"]
        out["callLog"] = rewritten
    elif isinstance(log, Mapping):
        out["callLog"] = log
    seen = (value.get("preference") or {}).get("inputDimValOnCreate") if isinstance(value.get("preference"), Mapping) \
        else None
    if isinstance(seen, Mapping):
        out["preference"] = {"inputDimValOnCreate": {k: v for k, v in seen.items() if isinstance(v, bool)}}
    return out


def value_problems(value: Any) -> List[str]:
    """What a C# value does not give that compare's evidence needs, said where the reason is known."""
    value = value if isinstance(value, Mapping) else {}
    read = value.get("read") if isinstance(value.get("read"), Mapping) else {}
    problems = []
    if value and "featureStates" not in read:
        problems.append("The C# read gave no top-level features (read.featureStates); its read.features is "
                        "Session._walk's tree, sub-features included, and its top-level features are the names the "
                        "build kept, so neither is compare's feature list and none is given.")
    seen = (value.get("preference") or {}).get("inputDimValOnCreate") if isinstance(value.get("preference"), Mapping) \
        else None
    if value and not isinstance(seen, Mapping):
        problems.append("The C# value has no preference readings (the C# before 2026-12-01 read none).")
    for when, said in (seen or {}).items():
        if not isinstance(said, bool):
            problems.append(f"The C# could not read the dimension dialog preference {when} Kit's scope: {said}")
    for key, said in (value.get("readErrors") or {}).items() if isinstance(value.get("readErrors"), Mapping) else ():
        problems.append(f"The C# read of {key} failed: {said}")
    return problems


def receipt_summary(run: Mapping[str, Any]) -> dict:
    """One run's receipt as the evidence keeps it: SW-Agent's account of the change and the part it made."""
    receipt = run.get("receipt") if isinstance(run.get("receipt"), Mapping) else {}
    document = receipt.get("document") if isinstance(receipt.get("document"), Mapping) else {}
    findings = [f for f in receipt.get("findings") or () if isinstance(f, Mapping)]
    return {"run": run.get("run"), "changeId": run.get("changeId"),
            **{key: receipt.get(key) for key in ("stage", "outcome", "route", "writeContract", "recoveryPolicy",
                                                  "verification")},
            "document": {key: document.get(key) for key in ("title", "path", "stamp", "dirty") if key in document},
            "artifacts": len(run.get("artifactRefs") or ()),
            "findings": [f.get("kind") for f in findings],
            "rebuildWarnings": sum(1 for f in findings if f.get("kind") == "rebuildWarning"),
            "batchProblems": ((run.get("value") or {}).get("batch") or {}).get("problems")
            if isinstance(run.get("value"), Mapping) else None}


def evidence(spec: GearSpec, plan: Any, revision: str, snippet: Mapping[str, Any], runs: Sequence[Mapping[str, Any]],
             extra: Sequence[str] = (), host: Optional[dict] = None, teeth_edit: Optional[dict] = None) -> dict:
    """``compare.py``'s C#-side evidence from the first run's value; ``complete`` only when nothing is missing."""
    first = runs[0] if runs else {}
    problems = list(extra)
    for run in runs:
        if not run.get("succeeded"):
            problems.append(f"Run {run['run']} did not succeed ({run.get('outcome')}).")
        problems.extend(f"Run {run['run']}: {line}" for line in list(run.get("drift") or ()) + list(run.get("gaps") or ()))
    problems.extend(value_problems(first.get("value")))
    rows = carried(first.get("value"))
    if isinstance(rows["document"], dict):
        rows["document"]["closedAfter"] = False
    data = {
        "schema": compare.EVIDENCE_SCHEMA, "schemaVersion": compare.SCHEMA_VERSION, "side": compare.CSHARP,
        "complete": False, "problems": problems,
        "createdAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "tool": {"name": "probe/csharp/spur_trial.py", "gearGenerator": __version__, "commit": None},
        "solidworks": {"revision": revision},
        "spec": spec.to_dict(),
        "plan": {"kind": plan.kind, "recipe": plan.recipe, "opCount": len(plan.ops),
                 "sha256": compare.plan_digest(plan.ops)},
        **rows,
        "teethEdit": teeth_edit,
        "host": host,
        "swAgentReceipts": [receipt_summary(run) for run in runs],
        "timings": {"buildSeconds": first.get("buildSeconds"),
                    "runs": [{"run": r["run"], "compileSeconds": r.get("compileSeconds"),
                              "buildSeconds": r.get("buildSeconds"), "bridgeSeconds": r.get("bridgeSeconds")}
                             for r in runs]},
        "snippet": {"characters": snippet.get("characters"), "limit": compare.SNIPPET_LIMIT,
                    "sha256": snippet.get("sha256")},
    }
    data["complete"] = True
    model = dict(data, problems=[])
    first_gaps = compare.evidence_problems(compare.redact(model), compare.CSHARP)
    for line in first_gaps:
        if line not in problems:
            problems.append(line)
    for run in runs[1:]:
        repeat = carried(run.get("value"))
        repeat_gaps = compare.evidence_problems(compare.redact(dict(model, **repeat)), compare.CSHARP)
        # The manual edit, host inventory and timing records belong to the trial as a whole.
        # Their shared gaps are already recorded against the first run.
        gaps = value_problems(run.get("value")) + [g for g in repeat_gaps if g not in first_gaps]
        if repeat["bodies"] != 1 or repeat["featureErrors"] != []:
            gaps.append("The repeated build did not report one body with no feature errors.")
        if isinstance(repeat["sketches"], list) and any(
            not isinstance(s, Mapping) or s.get("status") != compare.FULLY_DEFINED for s in repeat["sketches"]
        ):
            gaps.append("The repeated build did not report every sketch fully defined.")
        problems.extend(f"Run {run['run']}: {g}" for g in gaps)
    data["complete"] = not problems
    return data


def _git_head() -> Optional[str]:
    reference = _load("m0_reference", "reference.py") if (HERE / "reference.py").exists() else None
    return reference._git_head() if reference is not None else None


# --------------------------------------------------------------------------------------------------- after the edit

def teeth_value(equations: Any) -> Optional[float]:
    """"No. of Teeth"'s value in the Equation Manager's rows; None when no row names it."""
    for row in equations if isinstance(equations, list) else ():
        try:
            name, _ = split_equation(row["text"])
        except (ValueError, KeyError, TypeError):
            continue
        if name == compare.TEETH_GLOBAL and isinstance(row.get("value"), (int, float)):
            return float(row["value"])
    return None


def retained_states(saved: Mapping[str, Any]) -> List[dict]:
    """Each run's part as SW-Agent's receipt says it retained it: change, artifacts, document and its findings."""
    out = []
    for run in saved.get("runs") or ():
        if not isinstance(run, Mapping):
            continue
        run = refreshed(run)
        receipt = run.get("receipt") or {}
        out.append({"run": run.get("run"), "changeId": run.get("changeId"), "artifactRefs": run.get("artifactRefs"),
                    "document": receipt.get("document"),
                    "retained": [f.get("detail") for f in receipt.get("findings") or ()
                                 if isinstance(f, Mapping) and f.get("kind") == "artifactRetained"]})
    return out


def edit_target(saved: Mapping[str, Any], label: str) -> tuple:
    """(target, the run refreshed, reasons): the chosen run's created part as its receipt and its C# value both name
    it. Reasons say why it cannot be the part read."""
    runs = {r.get("run"): r for r in saved.get("runs") or () if isinstance(r, Mapping)}
    if label not in runs:
        return None, None, [f"The saved run.json has no run {label!r}."]
    run = refreshed(runs[label])
    reasons: List[str] = []
    if not run.get("succeeded"):
        reasons.append(f"Run {label} did not succeed ({run.get('outcome')}), so its part is not one to edit.")
    receipt = run.get("receipt") or {}
    artifacts = [a for a in receipt.get("artifacts") or () if isinstance(a, Mapping)]
    document = receipt.get("document") if isinstance(receipt.get("document"), Mapping) else {}
    made = artifacts[0].get("document") if len(artifacts) == 1 and isinstance(artifacts[0].get("document"), Mapping) \
        else {}
    if len(artifacts) != 1 or not made:
        reasons.append(f"Run {label}'s receipt names {len(artifacts)} artifacts, not the one part it made.")
    reference_ = document.get("documentRef")
    if not (isinstance(reference_, str) and DOCUMENT_REF.fullmatch(reference_)) or made.get("documentRef") != reference_:
        reasons.append(f"Run {label}'s receipt does not name its part by one documentRef.")
    title = document.get("title")
    value = run.get("value") if isinstance(run.get("value"), Mapping) else {}
    built_title = (value.get("document") or {}).get("title") if isinstance(value.get("document"), Mapping) else None
    if not isinstance(title, str) or title != made.get("title") or title != built_title:
        reasons.append(f"Run {label}'s receipt and its C# do not name one title for the part ({title!r}, "
                       f"{made.get('title')!r}, {built_title!r}).")
    elif not PLAIN_TITLE.fullmatch(title):
        reasons.append(f"Run {label}'s part has a title this script does not put into a read ({title!r}).")
    if document.get("path") != "":
        reasons.append(f"Run {label}'s part was not an untitled part when SW-Agent returned it.")
    if artifacts and artifacts[0].get("changeId") not in (None, run.get("changeId")):
        reasons.append(f"Run {label}'s artifact is held under another change.")
    built = teeth_value(carried(value).get("equations"))
    if built is None or abs(built - float(compare.TEETH_FROM)) > compare.VALUE_TOLERANCE:
        reasons.append(f"Run {label}'s own read has {compare.TEETH_GLOBAL} {built!r}, not {compare.TEETH_FROM}.")
    target = {"run": label, "changeId": run.get("changeId"), "revision": (saved.get("admission") or {}).get("revision"),
              "artifactRef": (run.get("artifactRefs") or [None])[0], "documentRef": reference_, "title": title,
              "stampAtBuild": document.get("stamp"), "dirtyAtBuild": document.get("dirty"),
              "requestKey": run.get("requestKey"), "jobSha256": run.get("jobSha256")}
    return (None if reasons else target), run, reasons


def observe(transport: Any, target: Mapping[str, Any], wait: float) -> tuple:
    """(observation, problem): SW-Agent's state of the part by its documentRef, through a read of ``doc:<title>``
    that SW-Agent scopes to that one document (so the reference must resolve and the title must be its)."""
    arguments = {"code": f'return Configurations("doc:{target["title"]}");', "observeDocument": target["documentRef"]}
    try:
        result = transport.call("sw_query", arguments)
        if result.pending:
            result = transport.settle(result.payload.get("id"), wait_seconds=wait)
    except (TransportError, ValueError) as error:
        return None, f"SW-Agent did not answer the observation of {target['title']} ({type(error).__name__})."
    if not result.succeeded:
        return None, (f"SW-Agent could not observe {target['documentRef']} as {target['title']} ({result.error_code}: "
                      f"{result.error_message}): a part closed, replaced or renamed since the run is not read.")
    seen = result.payload.get("observation")
    if not (isinstance(seen, Mapping) and seen.get("documentRef") == target["documentRef"]
            and isinstance(seen.get("stamp"), int) and isinstance(seen.get("dirty"), bool)):
        return None, f"SW-Agent's observation of {target['title']} does not name its documentRef with a stamp."
    return {key: seen.get(key) for key in ("documentRef", "configuration", "stamp", "dirty")}, None


def edit_reading(value: Any, target: Mapping[str, Any], before: Mapping[str, Any],
                 after: Optional[Mapping[str, Any]], *, operator_attested: bool = False) -> tuple:
    """(teethEdit or None, problems): what main_read read of the part after the by-hand edit, held to M0's "rebuilds
    clean with No. of Teeth 40"; nothing is written into teethEdit that the read did not give."""
    problems: List[str] = []
    if not isinstance(value, Mapping) or value.get("job") != "part.read":
        return None, ["The read gave no part.read value."]
    if not target.get("requestKey") or value.get("requestKey") != target["requestKey"]:
        problems.append("The read returned a different request key than the saved build.")
    if not target.get("revision") or (value.get("solidworks") or {}).get("revision") != target["revision"]:
        problems.append("The read returned a different SolidWorks revision than the saved build.")
    document = value.get("document") if isinstance(value.get("document"), Mapping) else {}
    if document.get("title") != target["title"] or document.get("path") != "" or document.get("titled") != 1:
        problems.append(f"The read did not find one untitled part titled {target['title']} (it read "
                        f"{document.get('title')!r}, path {'set' if document.get('path') else 'none'}, "
                        f"{document.get('titled')!r} so titled).")
    for key, said in (value.get("readErrors") or {}).items():
        problems.append(f"The read of {key} failed: {said}")
    if after is None or any(after.get(k) != before.get(k) for k in ("documentRef", "stamp", "dirty", "configuration")):
        problems.append("The part was not the same document at the same stamp after the read as before it.")
    if before.get("stamp") == target.get("stampAtBuild"):
        problems.append(f"The part's stamp is {before.get('stamp')}, the one SW-Agent returned it with: it has not "
                        "changed since the build.")
    rows = carried(value)
    teeth = teeth_value(rows["equations"])
    if teeth is None or abs(teeth - float(compare.TEETH_TO)) > compare.VALUE_TOLERANCE:
        problems.append(f"{compare.TEETH_GLOBAL} reads {teeth!r}, not {compare.TEETH_TO}.")
    status = (value.get("read") or {}).get("rebuildStatus")
    if status != 0:
        problems.append(f"SolidWorks says the part waits for a rebuild (NeedsRebuild2 {status!r}), so it was not "
                        "rebuilt clean.")
    if not isinstance(rows["features"], list) or not rows["features"]:
        problems.append("The read gave no top-level features.")
    if rows["featureErrors"] != []:
        problems.append(f"Features in error after the edit: {rows['featureErrors']!r}.")
    if not isinstance(rows["sketches"], list) or not rows["sketches"] \
            or any(s.get("status") != compare.FULLY_DEFINED for s in rows["sketches"]):
        problems.append(f"Not every sketch is fully defined after the edit: {rows['sketches']!r}.")
    if rows["bodies"] != 1:
        problems.append(f"The part has {rows['bodies']!r} bodies after the edit, not one.")
    if not operator_attested:
        problems.append("The read records the part's state. The operator has not confirmed the manual edit and rebuild.")
    if problems:
        return None, problems
    return {"global": compare.TEETH_GLOBAL, "from": compare.TEETH_FROM, "to": compare.TEETH_TO,
            "method": "by hand", "operatorAttested": True,
            "valueRead": teeth, "rebuilt": True,
            "rebuiltFrom": "NeedsRebuild2 0 and no top-level feature in error, read after the edit; the rebuild was "
                           "confirmed by the operator",
            "run": target["run"], "document": target["title"],
            "stamp": {"atBuild": target.get("stampAtBuild"), "atRead": before.get("stamp")},
            **{key: rows[key] for key in ("equations", "features", "featureErrors", "sketches", "bodies",
                                          "volumeMm3")}}, []


def read_after_edit(args) -> int:
    """``--read-after-edit``: the module's head says what it does and refuses."""
    try:
        code = read_snippet(args.snippet)
        saved = json.loads(args.read_after_edit.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(f"Not read: {error}")
        return EXIT_NOT_RUN
    spec = trial_spec()
    plan = serialise.loads(serialise.spur_trial_job(spec, "gj-plan-digest")).plan
    args.out_dir.mkdir(parents=True)                                     # reserved now; refuses one that exists
    record: dict = {"probe": "PLAN-MCP M0 spur trial, read after the by-hand edit", "fromRun": args.run,
                    "savedRun": {"started": saved.get("started"), "sha256": hashlib.sha256(
                        args.read_after_edit.read_bytes()).hexdigest()},
                    "started": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                    "snippet": {"file": args.snippet.name, "characters": join_spur.code_units(code), "sha256": sha256(code)},
                    "refused": [], "problems": []}
    exit_code = EXIT_NOT_RUN

    def refuse(reasons: Sequence[str]) -> int:
        record["refused"].extend(reasons)
        record["retainedStates"] = retained_states(saved)
        print("Not read:\n" + "\n".join(f"  {r}" for r in reasons))
        for state in record["retainedStates"]:
            document = state.get("document") or {}
            print(f"  run {state['run']}: change {state['changeId']}, {', '.join(state['artifactRefs'] or []) or 'no artifact'}"
                  f", {document.get('title')} ({document.get('documentRef')}, stamp {document.get('stamp')}, dirty "
                  f"{document.get('dirty')}) as SW-Agent retained it")
        return EXIT_NOT_RUN

    try:
        if code != join_spur.checked(variant="read"):
            return refuse([f"{args.snippet.name} does not match this checkout's join_spur.py --variant read."])
        if saved.get("spec") != spec.to_dict():
            return refuse(["The saved run built another spec than this script's."])
        if saved.get("planSha256") != compare.plan_digest(plan.ops):
            # The digest holds each coordinate's repr, and two dimension positions differ by one ulp between Windows'
            # Python 3.13 and WSL's 3.14 (2026-12-01): read with the Python the trial ran under.
            return refuse([f"The saved run's plan is {saved.get('planSha256')}, this script's here is "
                           f"{compare.plan_digest(plan.ops)}: another plan, or this Python's arithmetic differs from "
                           "the one the run was made with in the last digit (run the read with the trial's Python)."])
        target, run, reasons = edit_target(saved, args.run)
        if reasons:
            return refuse(reasons)
        record["target"] = target
        record["operatorAttested"] = args.attest_manual_edit
        if not run.get("codeSha256") or run["codeSha256"] != (saved.get("snippet") or {}).get("sha256"):
            return refuse(["The chosen build's source SHA-256 differs from its saved snippet."])
        if not target.get("requestKey"):
            return refuse(["The saved build has no request key to bind to the read."])
        job = serialise.spur_trial_job(spec, target["requestKey"])
        record["jobMatchesRun"] = sha256(job) == target.get("jobSha256")
        if not record["jobMatchesRun"]:
            return refuse(["The regenerated job does not match the saved build's SHA-256."])
        admitted = saved.get("admission") if isinstance(saved.get("admission"), Mapping) else {}
        shim = [args.shim, "--caller", "windows"] + (["--instance", args.instance] if args.instance else [])
        with ShimTransport(shim, client_name="gear-generator-m0-spur-trial", client_version="1",
                           path_mapper=(lambda p: p) if os.name == "nt" else _wsl_path) as transport:
            status = transport.status().payload
            solidworks = status.get("solidWorks") if isinstance(status.get("solidWorks"), Mapping) else {}
            reasons = []
            if solidworks.get("revision") != args.expect_revision or admitted.get("revision") != args.expect_revision:
                reasons.append(f"SolidWorks is revision {solidworks.get('revision')!r} and the run's was "
                               f"{admitted.get('revision')!r}; {args.expect_revision} is expected of both.")
            if admitted.get("pid") is not None and solidworks.get("pid") != admitted.get("pid"):
                reasons.append("SW-Agent is attached to another SolidWorks process than the run's, so the run's "
                               "part is not open in it.")
            if status.get("dialog") or status.get("userDialog"):
                reasons.append("SolidWorks shows a modal box.")
            if reasons:
                return refuse(reasons)
            before, problem = observe(transport, target, args.wait)
            record["observedBefore"] = before
            if problem:
                return refuse([problem])
            route = SnippetRoute(code=code, purpose=READ_PURPOSE, effects="read-only", new_document=None,
                                 write_contract=None, recovery_policy=None, targets=(f"doc:{target['title']}",))
            print(f"Reading {target['title']} (run {args.run}, {target['documentRef']}, stamp {before['stamp']}; "
                  f"{target['stampAtBuild']} when SW-Agent returned it).")
            exit_code = EXIT_FAILED
            started = time.monotonic()
            try:
                result = transport.call("sw_run_snippet", route.arguments(job))
                if result.pending:
                    result = transport.settle(result.payload.get("id"), wait_seconds=args.wait)
            except (TransportError, ValueError) as error:
                record["readError"] = f"{type(error).__name__}: {error}"
                record["problems"].append(f"The read was not answered: {error}")
                result = None
            record["readSeconds"] = round(time.monotonic() - started, 3)
            value = None
            if result is not None:
                record["read"] = {"payload": dict(result.payload), **({"full": result.full} if result.truncated else {})}
                if result.succeeded:
                    value, record["valueField"] = dimension.snippet_value(result)
                else:
                    record["problems"].append(f"The read did not succeed ({result.error_code}: {result.error_message}).")
            record["value"] = value
            after, problem = observe(transport, target, args.wait)
            record["observedAfter"] = after
            if problem:
                record["problems"].append(problem)
        teeth_edit, problems = edit_reading(value, target, before, after,
                                           operator_attested=args.attest_manual_edit) if value is not None else (None, [])
        record["problems"].extend(problems)
        record["teethEdit"] = teeth_edit is not None
        runs = [refreshed(r) for r in saved.get("runs") or () if isinstance(r, Mapping)]
        extra = [] if teeth_edit else [f"No teethEdit: {p}" for p in record["problems"]]
        if len(runs) < 2:
            extra.append("The saved trial has no repeat run.")
        data = evidence(spec, plan, admitted.get("revision"), saved.get("snippet") or {}, runs, extra,
                        host=host_evidence(saved.get("openDocumentsBefore"), runs), teeth_edit=teeth_edit)
        data["tool"]["commit"] = _git_head()
        compare.write_new(str(args.out_dir / "evidence.json"), data)
        record["evidenceComplete"] = data["complete"]
        print(f"  teethEdit {'written' if teeth_edit else 'NOT written'}.")
        for line in data["problems"]:
            print(f"  gap: {line}")
        exit_code = EXIT_PASSED if data["complete"] else EXIT_FAILED
        return exit_code
    except TransportError as error:
        record["transportError"] = f"{type(error).__name__}: {error}"
        print(f"Stopped: {error}")
        return exit_code
    finally:
        record["exit"] = exit_code
        write_new(args.out_dir / "read.json", record)
        print(f"\nRecorded in {args.out_dir}.")


# --------------------------------------------------------------------------------------------------- the command

def _wsl_path(path: str) -> str:
    return dimension._wsl_path(path)


def parse(argv) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--snippet", type=Path, required=True,
                        help="The C# method body join_spur.py wrote (--variant read with --read-after-edit)")
    parser.add_argument("--shim", required=True, help="SwAgent.Shim.exe to start (a Windows path under Windows Python)")
    parser.add_argument("--expect-revision", required=True, help="The exact SolidWorks revision to run on (34.0.0)")
    parser.add_argument("--out-dir", type=Path, required=True, help="A new folder for what is recorded")
    parser.add_argument("--instance", help="A Debug build's test instance name, passed to the shim")
    parser.add_argument("--go", action="store_true", help="Send the runs; without it only the checks run")
    parser.add_argument("--no-repeat", action="store_true", help="Send the first run only (the evidence then lacks "
                                                                     "the repeat's timings)")
    parser.add_argument("--allow-unverified-revision", action="store_true",
                        help="Go on when SW-Agent admits this revision for the route but has not verified it")
    parser.add_argument("--wait", type=float, default=900.0, help="Seconds to wait for each run to settle")
    parser.add_argument("--timeout-minutes", type=int, default=10, help="SW-Agent's deadline for each run")
    parser.add_argument("--timing-log", type=Path, help="SW-Agent's timing-<date>.jsonl (read only)")
    parser.add_argument("--read-after-edit", type=Path, metavar="RUN_JSON",
                        help="Read the part a saved run made, after the by-hand edit; builds nothing")
    parser.add_argument("--attest-manual-edit", action="store_true",
                        help="Confirm the operator changed the chosen part's tooth count from 25 to 40 and rebuilt it by hand")
    parser.add_argument("--run", choices=RUNS, help="With --read-after-edit: whose part (first or repeat)")
    args = parser.parse_args(argv)
    if args.read_after_edit is not None:
        if args.go or args.no_repeat:
            parser.error("--read-after-edit builds nothing: --go and --no-repeat belong to the trial")
        if args.run is None:
            parser.error("--read-after-edit needs --run first or --run repeat: the run whose part was edited")
        if not args.read_after_edit.is_file():
            parser.error(f"{args.read_after_edit} is not a file")
    elif args.run is not None:
        parser.error("--run belongs to --read-after-edit")
    elif args.attest_manual_edit:
        parser.error("--attest-manual-edit belongs to --read-after-edit")
    if args.out_dir.exists():
        parser.error(f"{args.out_dir} exists; results are never written over")
    if not args.snippet.is_file():
        parser.error(f"{args.snippet} is not a file")
    if args.timing_log is None:
        args.timing_log = default_timing_log(args.instance)
    return args


def write_new(path: Path, data: Any) -> None:
    with open(path, "x", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def main(argv=None) -> int:
    args = parse(argv)
    if args.read_after_edit is not None:
        return read_after_edit(args)
    try:
        code = read_snippet(args.snippet)
        SnippetRoute(code=code, purpose=PURPOSE).arguments()          # the bridge's own limits, before anything starts
        if code != join_spur.checked(variant="build"):
            raise ValueError("the source differs from this checkout's join_spur.py --variant build")
    except (OSError, ValueError) as error:
        print(f"Not run: the snippet is not one SW-Agent takes ({error}).")
        return EXIT_NOT_RUN
    spec = trial_spec()
    plan = serialise.loads(serialise.spur_trial_job(spec, "gj-plan-digest")).plan
    args.out_dir.mkdir(parents=True)                                     # reserved now; refuses one that exists
    record: dict = {"probe": "PLAN-MCP M0 spur trial", "go": args.go, "expectRevision": args.expect_revision,
                    "started": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                    "snippet": {"file": args.snippet.name, "characters": join_spur.code_units(code), "sha256": sha256(code)},
                    "spec": spec.to_dict(), "planSha256": compare.plan_digest(plan.ops), "runs": []}
    shim = [args.shim, "--caller", "windows"] + (["--instance", args.instance] if args.instance else [])
    exit_code = EXIT_NOT_RUN
    try:
        with ShimTransport(shim, client_name="gear-generator-m0-spur-trial", client_version="1",
                           path_mapper=(lambda p: p) if os.name == "nt" else _wsl_path) as transport:
            print("Checking SW-Agent and the part creation route.")
            status = transport.status().payload
            record["route"] = ((status.get("writeCapabilities") or {}).get("isolatedPartCreation")
                               if isinstance(status.get("writeCapabilities"), Mapping) else None)
            try:
                admission = admit(status, args.expect_revision, args.allow_unverified_revision)
            except NotAdmitted as refused:
                record["notAdmitted"] = list(refused.reasons)
                print("Not admitted; nothing was sent:\n" + "\n".join(f"  {r}" for r in refused.reasons))
                return exit_code
            admitted = admission.as_dict()
            record["admission"] = admitted
            print(f"  SolidWorks {admission.revision}: isolated part creation {admission.qualification}, batch, "
                  f"grants {', '.join(admission.preferences)}; worker generation {admission.worker_generation}")
            if not args.go:
                print("\nChecks only: nothing that writes was sent (pass --go to run the trial).")
                exit_code = EXIT_CHECKS_ONLY
                return exit_code
            record["openDocumentsBefore"], problem = open_documents(transport)
            extra = [problem] if problem else []
            print(f"  {len(record['openDocumentsBefore']) if record['openDocumentsBefore'] is not None else 'unknown'} "
                  "document(s) open before the runs.")
            for label in RUNS[:1] if args.no_repeat else RUNS:
                run = run_once(transport, label, spec, code, admitted, args, record["runs"])
                if not run["succeeded"]:
                    break
            if args.no_repeat:
                extra.append("The repeat run was not asked for (--no-repeat).")
            data = evidence(spec, plan, admission.revision, record["snippet"], record["runs"], extra,
                            host=host_evidence(record["openDocumentsBefore"], record["runs"]))
            data["tool"]["commit"] = _git_head()
            compare.write_new(str(args.out_dir / "evidence.json"), data)
            record["evidenceComplete"] = data["complete"]
            succeeded = len(record["runs"]) == (1 if args.no_repeat else 2) and all(r["succeeded"] for r in record["runs"])
            exit_code = EXIT_PASSED if succeeded and data["complete"] else EXIT_FAILED
            print("\nNothing was closed, saved or cleaned up. Each new part stays open and unsaved under its change.")
            for line in data["problems"]:
                print(f"  gap: {line}")
            print(f"\nThe trial {'SUCCEEDED with complete evidence' if exit_code == EXIT_PASSED else 'DID NOT PASS'}.")
            return exit_code
    except TransportError as error:
        record["transportError"] = f"{type(error).__name__}: {error}"
        print(f"Stopped: {error}")
        return exit_code
    finally:
        record["exit"] = exit_code
        write_new(args.out_dir / "run.json", record)
        print(f"\nRecorded in {args.out_dir}.")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
