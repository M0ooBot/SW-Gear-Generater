r"""PLAN-MCP M0, step 1: one sketch with one dimension on a new part, through SW-Agent's journaled toggle (F3).

    python.exe probe\csharp\dimension_trial.py --shim C:\path\to\SwAgent.Shim.exe            (checks only)
    python.exe probe\csharp\dimension_trial.py --shim C:\path\to\SwAgent.Shim.exe --go       (runs the probe)
    python.exe probe\csharp\dimension_trial.py --print-snippet                               (prints the C#, no shim)

What it does, through ``gear_generator.jobs.transport.ShimTransport`` (the shim as an MCP subprocess, ``--caller
windows``; ``--instance NAME`` reaches a Debug build's test bridge):

1. ``sw_status``: SW-Agent ready and attached; ``writeCapabilities.isolatedPartCreation`` available with agent-v1 and
   agent-managed, granting ``swInputDimValOnCreate`` in its ``preferences`` and, for the ``scoped`` variant,
   ``batch`` true; the worker's Kit (``versions.kit``) 0.9.0 or later; the attached revision set against
   SW-Agent's qualification. ``verified`` goes on; ``unverified-revision`` stops and says so unless
   ``--allow-unverified-revision`` (PLAN-MCP M0: 32.5.0 and 34.1.1 run as unverified revisions if SW-Agent admits
   them). Anything else stops.
2. Without ``--go``, stops here and sends nothing to SolidWorks. Nothing is read before the act: a read-only snippet
   must name an explicit document (SW-Agent refuses one without), and before the act the only documents open are the
   user's, which this probe never reads.
3. With ``--go``, for each variant (``scoped``: ``Kit.Batch`` around ``Kit.Prefs.With``; ``prefs-only``: the
   preference scope alone, PLAN-MCP §2.2's "without it"), one ``sw_run_snippet`` with ``newDocument: "part"``,
   agent-v1, agent-managed, ``params.preferences: ["swInputDimValOnCreate"]``, a fresh ``requestKey`` and a one-minute
   deadline: the gate makes a new part, the snippet draws one line on its first plane and dimensions it inside the
   scope, and reads the dimension back. The snippet refuses to dimension at all unless the preference reads off
   inside the scope, so it cannot open the dialog by its own doing. The preference and ``CommandInProgress`` are
   observed by the act's own C#, in its scopes: before them, inside ``Kit.Prefs.With`` (and ``Kit.Batch``), after the
   preference scope, and at the act's end. These are the readings the judgement rests on.
4. After each act: ``sw_status`` again (no modal box; the same SolidWorks, revision and worker generation). Then, only
   when the act's created part is verified (SW-Agent's receipt names one unsaved document, its one artifact belongs
   to this change and names the same document, and the act's own C# reports the same title with no path), a
   read-only snippet targeted at ``doc:<that title>`` reads the two flags again; its C# refuses unless SW-Agent
   resolved exactly that target. Otherwise nothing is read, and the evidence says why.

It never answers a dialog, never sends a request twice (a lost answer is reported with its key), and never takes a
pending or cut answer as the result. It removes nothing: each act leaves its new, unsaved part open, retained by
SW-Agent as the change's artifact; the change id and artifact are printed. ``--request-cleanup`` passes an explicit
``sw_cleanup_change`` for each one to SW-Agent, which asks the user in its tray; nothing is closed otherwise.

Output: a summary on stdout. ``--out FILE`` (opt-in, never overwrites) writes the evidence as JSON. The file holds
the revision, the route's qualification, the readings (each labelled with what observed it) and the change and
artifact ids; the title of the part the probe itself made, no paths and no other document's name; SW-Agent's
messages only with ``--keep-messages`` (they can quote a document's title, so a file with them is private and is
not committed as it is).

Exit: 0 passed; 1 ran and did not pass; 2 not admitted or not run; 3 checks only (no ``--go``).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from gear_generator.jobs.transport import (  # noqa: E402
    ARTIFACT_REF, AcknowledgementLost, DialogHeld, NotAdmitted, ShimTransport, SnippetRoute, StillPending, ToolResult,
    TransportError, TruncatedResult, admit_part_creation,
)

PREFERENCE = "swInputDimValOnCreate"
SOURCE = Path(__file__).with_suffix(".csx")
VARIANTS = ("scoped", "prefs-only")
EXPECTED_METRES = 0.025
METRE_TOLERANCE = 1e-8
SECTION = re.compile(r"^// ==== section: ([a-z-]+) ====$", re.M)
MARKER = re.compile(r"/\*@[A-Z_]+@\*/")
IN_ACT = ("the act's own C#, in its scopes: before them, inside Kit.Prefs.With (and Kit.Batch), after the preference "
          "scope, at the act's end")


# --------------------------------------------------------------------------------------------------- the snippet

def sections(text: str) -> dict:
    """The ``// ==== section: name ====`` blocks of the C# source, by name."""
    parts = SECTION.split(text)
    found = {}
    for name, body in zip(parts[1::2], parts[2::2]):
        if name in found:
            raise ValueError(f"Section {name!r} appears twice in {SOURCE.name}.")
        found[name] = body.strip("\n") + "\n"
    return found


def _splice(text: str, marker: str, block: str) -> str:
    """``text`` with the line holding only ``marker`` replaced by ``block``, indented to the marker's column."""
    lines = text.split("\n")
    places = [i for i, line in enumerate(lines) if line.strip() == marker]
    if len(places) != 1:
        raise ValueError(f"Expected {marker} alone on one line, found it on {len(places)}.")
    at = places[0]
    indent = lines[at][: len(lines[at]) - len(lines[at].lstrip())]
    inserted = [indent + line if line.strip() else "" for line in block.strip("\n").split("\n")]
    return "\n".join(lines[:at] + inserted + lines[at + 1:])


def snippet(variant: str, source: Optional[str] = None) -> str:
    """The method body for one variant, every marker filled."""
    if variant not in VARIANTS:
        raise ValueError(f"The variant is one of {', '.join(VARIANTS)}, not {variant!r}.")
    parts = sections(source if source is not None else SOURCE.read_text(encoding="utf-8"))
    dimension = _splice(parts["dimension"], "/*@REQUIRE_BATCH@*/",
                        parts["require-batch"] if variant == "scoped" else "// (no batch in this variant)\n")
    body = parts["head"] + _splice(parts[variant], "/*@DIMENSION@*/", dimension) + parts["measure"]
    body = body.replace("/*@VARIANT@*/", variant)
    left = MARKER.findall(body)
    if left:
        raise ValueError(f"Markers left unfilled: {', '.join(sorted(set(left)))}.")
    return body


def act_route(variant: str, source: Optional[str] = None) -> SnippetRoute:
    """The isolated part creation request for one variant (the transport adds the request key)."""
    return SnippetRoute(
        code=snippet(variant, source),
        purpose=f"Gear Generator M0 probe ({variant}): one sketch with one dimension on a new part, with the "
                "dimension dialog kept away by the journaled swInputDimValOnCreate scope",
        params={"preferences": [PREFERENCE]}, timeout_minutes=1)


def flags_code(source: Optional[str] = None) -> str:
    """The read-only flags snippet (the ``flags`` section)."""
    return sections(source if source is not None else SOURCE.read_text(encoding="utf-8"))["flags"]


def flags_route(target: str, source: Optional[str] = None) -> SnippetRoute:
    """The read after an act, scoped to the created part ``target`` (``doc:<title>``) alone."""
    if not isinstance(target, str) or not target.startswith("doc:") or not target[4:].strip():
        raise ValueError("The flags read names the created part as doc:<title>.")
    return SnippetRoute(code=flags_code(source), purpose="Read swInputDimValOnCreate and CommandInProgress after the "
                        "act, scoped to the part it created (Gear Generator M0 probe)", effects="read-only",
                        new_document=None, write_contract=None, recovery_policy=None, targets=(target,),
                        params={"createdPart": target})


# --------------------------------------------------------------------------------------------------- judging

def snippet_value(result: ToolResult) -> tuple:
    """The snippet's ``ctx.SetResult`` value and the field it came in: ``result`` as SW-Agent's X3.4 acceptance
    script reads a write's, else ``value``. (None, None) when neither is there."""
    for name in ("result", "value"):
        value = result.value(name)
        if value is not None:
            return value, name
    return None, None


def judge(variant: str, value: Any, *, after: Optional[Mapping] = None) -> tuple:
    """(problems, notes) for one act's value against what step 1 must show. The preference is judged on what the act's
    own C# observed in its scopes; ``after`` is the read-only reading of the flags after the act, scoped to its created
    part, when one was made."""
    problems, notes = [], []
    if not isinstance(value, Mapping):
        return ["The act returned no readings."], notes
    if value.get("variant") != variant:
        problems.append(f"The act reports variant {value.get('variant')!r}, not {variant!r}.")
    dimension = value.get("dimension") if isinstance(value.get("dimension"), Mapping) else {}
    metres = dimension.get("metres")
    if dimension.get("count") != 1:
        problems.append("The sketch does not hold exactly one dimension.")
    if not isinstance(metres, (int, float)) or isinstance(metres, bool) \
            or not math.isclose(metres, EXPECTED_METRES, abs_tol=METRE_TOLERANCE):
        problems.append(f"The dimension reads {metres!r} m, not {EXPECTED_METRES} m.")
    prompt = value.get("preference") if isinstance(value.get("preference"), Mapping) else {}
    initial = prompt.get("before")
    if not isinstance(initial, bool):
        problems.append("The act did not read the preference before its scope.")
    if prompt.get("inside") is not False:
        problems.append(f"{PREFERENCE} read {prompt.get('inside')!r} inside Kit.Prefs.With, not off.")
    if prompt.get("afterScope") != initial:
        problems.append(f"{PREFERENCE} read {prompt.get('afterScope')!r} after its scope, not {initial!r} as before.")
    if prompt.get("end") != initial:
        problems.append(f"{PREFERENCE} read {prompt.get('end')!r} at the act's end, not {initial!r} as before.")
    if initial is False:
        notes.append(f"The user's {PREFERENCE} was already off, so the scope's restore of an on value was not "
                     "exercised by this run.")
    batch = value.get("batch") if isinstance(value.get("batch"), Mapping) else {}
    if batch.get("end") != batch.get("before"):
        problems.append(f"CommandInProgress read {batch.get('end')!r} at the act's end, not "
                        f"{batch.get('before')!r} as at its start.")
    if variant == "scoped":
        if batch.get("inside") is not True:
            problems.append("CommandInProgress was not on inside Kit.Batch.")
        if batch.get("afterPreferenceScope") is not True:
            problems.append("CommandInProgress was not still on after the preference scope closed inside the batch.")
    else:
        notes.append(f"Without the batch, CommandInProgress read {batch.get('inside')!r} inside the preference scope.")
    milliseconds = dimension.get("milliseconds")
    if isinstance(milliseconds, (int, float)) and not isinstance(milliseconds, bool):
        notes.append(f"AddDimension2 returned after {milliseconds} ms.")
    if after is None:
        notes.append("The flags were not read after the act; the act's own readings stand alone.")
    else:
        if after.get("prompt") != initial:
            problems.append(f"{PREFERENCE} reads {after.get('prompt')!r} after the act, not {initial!r} as the act "
                            "read it before its scopes.")
        if after.get("batch") is not False:
            problems.append("CommandInProgress reads on after the act.")
    return problems, notes


def created_target(receipt: Mapping, change_id: Optional[str], value: Any) -> tuple:
    """(``doc:<title>``, None) for the part the act created, when SW-Agent's receipt and the act agree on it;
    (None, why) otherwise. Nothing is guessed: no title is taken from anywhere but the receipt, and it is used only
    when the receipt's document, its one artifact and the act's own report all name the same unsaved part."""
    document = receipt.get("document")
    if not isinstance(document, Mapping):
        return None, "SW-Agent's receipt names no created document."
    title, path, ref = document.get("title"), document.get("path"), document.get("documentRef")
    if not isinstance(title, str) or not title.strip() or any(ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F for c in title):
        return None, "SW-Agent's receipt names the created document with no usable title."
    if path != "":
        return None, "SW-Agent's receipt names a document with a path, not an unsaved created part."
    if not isinstance(ref, str) or not ref.startswith("document:"):
        return None, "SW-Agent's receipt gives the created document no documentRef."
    artifacts = receipt.get("artifacts")
    if not isinstance(artifacts, list) or len(artifacts) != 1 or not isinstance(artifacts[0], Mapping):
        return None, "SW-Agent's receipt does not name exactly one retained artifact."
    artifact = artifacts[0]
    owned = artifact.get("document") if isinstance(artifact.get("document"), Mapping) else {}
    if not isinstance(artifact.get("artifactRef"), str) or not ARTIFACT_REF.fullmatch(artifact["artifactRef"]):
        return None, "The retained artifact has no artifact reference."
    if change_id is None or artifact.get("changeId") != change_id:
        return None, "The retained artifact does not belong to this change."
    if owned.get("documentRef") != ref or owned.get("title") != title:
        return None, "The retained artifact names another document than the receipt's."
    reported = value.get("document") if isinstance(value, Mapping) and isinstance(value.get("document"), Mapping) \
        else None
    if reported is None:
        return None, "The act did not report its document."
    if reported.get("title") != title or reported.get("path") != "":
        return None, "The act reports another document than SW-Agent's receipt."
    return "doc:" + title, None


def session_drift(admitted: Mapping, status: Mapping) -> list:
    """What changed in the attachment across an act (a different SolidWorks, revision or worker, a modal box)."""
    problems = []
    for key in ("dialog", "userDialog"):
        if status.get(key):
            problems.append("SolidWorks shows a modal box after the act.")
    solidworks = status.get("solidWorks") or {}
    if solidworks.get("pid") != admitted.get("pid"):
        problems.append("SW-Agent is attached to a different SolidWorks process after the act.")
    if solidworks.get("revision") != admitted.get("revision"):
        problems.append(f"The attached revision is {solidworks.get('revision')!r} after the act.")
    generation = (status.get("writeCapabilities") or {}).get("workerGeneration")
    if admitted.get("workerGeneration") is not None and generation != admitted.get("workerGeneration"):
        problems.append("SW-Agent's worker generation changed across the act (the worker was replaced).")
    if status.get("state") != "ready":
        problems.append(f"SW-Agent's worker is {status.get('state')!r} after the act.")
    return problems


def artifact_refs(payload: Mapping) -> list:
    """The ``artifact:`` references a change retained, from ``artifacts`` or ``retainedArtifacts``."""
    items = payload.get("artifacts") or payload.get("retainedArtifacts") or []
    refs = [item.get("artifactRef") for item in items if isinstance(item, Mapping)]
    return list(dict.fromkeys(ref for ref in refs if isinstance(ref, str) and ARTIFACT_REF.fullmatch(ref)))


# --------------------------------------------------------------------------------------------------- running

def _wsl_path(path: str) -> str:
    return subprocess.run(["wslpath", "-u", path], capture_output=True, text=True, check=True, timeout=10).stdout.strip()


def read_flags(transport: ShimTransport, evidence: dict, label: str, target: Optional[str], why: Optional[str],
               keep_messages: bool) -> Optional[dict]:
    """The preference and the batch flag after an act, by a read-only snippet scoped to the act's created part
    ``target``; None, with the reason recorded under ``label``, when there is no verified target or the read fails."""
    if target is None:
        evidence[label] = {"read": False, "why": why or "No verified created part to scope the read to."}
        print(f"  {label}: not read ({evidence[label]['why']})")
        return None
    entry: dict = {"target": target, "observedBy": "a read-only snippet after the act, scoped to the created part"}
    try:
        result = transport.call("sw_run_snippet", flags_route(target).arguments())
        if result.pending:
            result = transport.settle(result.payload["id"], wait_seconds=60)
    except (TransportError, ValueError) as error:
        evidence[label] = {"read": False, **entry, "error": type(error).__name__}
        print(f"  {label}: not read ({error})")
        return None
    value, _ = snippet_value(result) if result.succeeded else (None, None)
    if not isinstance(value, Mapping) or value.get("target") != target or not isinstance(value.get("prompt"), bool) \
            or not isinstance(value.get("batch"), bool):
        evidence[label] = {"read": False, **entry, "errorCode": result.error_code,
                           **({"message": result.error_message} if keep_messages else {})}
        print(f"  {label}: not read ({result.error_code}: {result.error_message})")
        return None
    reading = {"prompt": value["prompt"], "batch": value["batch"]}
    evidence[label] = {"read": True, **entry, **reading}
    print(f"  {label} ({target}): {PREFERENCE} {reading['prompt']}, CommandInProgress {reading['batch']}")
    return reading


def run_variant(transport: ShimTransport, variant: str, admitted: dict, args, steps: list) -> dict:
    """One act and its judgement. The step is in ``steps`` before anything is sent, so what is known survives a
    transport failure part-way."""
    step: dict = {"variant": variant, "passed": False, "outcome": "not-sent", "preferenceObservedBy": IN_ACT}
    steps.append(step)
    route = act_route(variant)
    step["snippetCharacters"] = len(route.code)
    print(f"\nStarting one act ({variant}): SW-Agent makes a new part; one line, one dimension. Nothing else is touched.")
    sent = len(transport.submitted)
    started = time.monotonic()
    try:
        result = transport.run(None, route, wait_seconds=args.wait)
    except DialogHeld as held:
        step.update(outcome="modal-dialog", jobId=held.job_id)
        if args.keep_messages:
            step["dialogTitle"] = held.dialog.get("title")
        print(f"  FAILED: a modal box is up ({held.dialog.get('title')!r}). SW-Agent does not answer it and nor does "
              f"this. The user answers it; then sw_change {held.job_id} gives the result.")
        return step
    except StillPending as pending:
        step.update(outcome="still-pending", jobId=pending.job_id, stage=pending.payload.get("stage"))
        print(f"  NOT SETTLED after {args.wait:g} s: job {pending.job_id} at {pending.payload.get('stage')!r}. "
              "It is not sent again; poll it.")
        return step
    except AcknowledgementLost as lost:
        step.update(outcome="acknowledgement-lost", requestKey=lost.request_key)
        print(f"  NO ANSWER: request {lost.request_key} may have run. It is not sent again; ask SW-Agent for it by "
              "that key before anything else.")
        return step
    except TruncatedResult as cut:
        step.update(outcome="truncated-unread")
        print(f"  NOT JUDGED: {cut}")
        return step
    finally:
        step["seconds"] = round(time.monotonic() - started, 3)
        if len(transport.submitted) > sent:
            step["requestKey"] = transport.submitted[-1]
    receipt = result.full if result.truncated and isinstance(result.full, Mapping) and "ok" in result.full \
        else result.payload
    step.update(outcome="answered", ok=result.ok, changeId=result.change_id, errorCode=result.error_code,
                artifactRefs=artifact_refs(receipt))
    if args.keep_messages and result.error_message:
        step["message"] = result.error_message
    value, field = snippet_value(result) if result.ok else (None, None)
    step["value"], step["valueField"] = value, field
    if not result.succeeded:
        step["outcome"] = "failed"
        print(f"  FAILED: {result.error_code}: {result.error_message}")
    status = transport.status().payload
    drift = session_drift(admitted, status)
    target, why = created_target(receipt, result.change_id, value) if result.succeeded \
        else (None, "The act did not succeed, so no created part is verified to read.")
    if drift:
        target, why = None, "The attachment changed or a dialog appeared before the independent read."
    after = read_flags(transport, step, "flagsAfter", target, why, args.keep_messages)
    problems, notes = judge(variant, value, after=after) if result.succeeded else ([], [])
    problems = drift + problems
    step.update(problems=problems, notes=notes)
    step["passed"] = result.succeeded and not problems
    if step["outcome"] == "answered":
        step["outcome"] = "passed" if step["passed"] else "did-not-pass"
    for line in problems:
        print(f"  problem: {line}")
    for line in notes:
        print(f"  note: {line}")
    print(f"  change {step['changeId']}, request {step['requestKey']}, retained {', '.join(step['artifactRefs']) or 'nothing named'}")
    print(f"  {variant}: {'PASSED' if step['passed'] else 'DID NOT PASS'} in {step['seconds']} s")
    return step


def request_cleanup(transport: ShimTransport, steps: list, keep_messages: bool) -> None:
    for step in steps:
        for ref in step.get("artifactRefs") or ():
            if not step.get("changeId"):
                continue
            print(f"\nAsking SW-Agent to close {ref} of change {step['changeId']}; confirm it in SW-Agent's tray.")
            try:
                result = transport.cleanup(step["changeId"], ref)
            except (TransportError, ValueError) as error:
                step.setdefault("cleanup", []).append({"artifactRef": ref, "error": type(error).__name__})
                print(f"  cleanup not settled: {error}")
                continue
            entry = {"artifactRef": ref, "ok": result.ok, "errorCode": result.error_code}
            if keep_messages and result.error_message:
                entry["message"] = result.error_message
            step.setdefault("cleanup", []).append(entry)
            print(f"  cleanup: {'closed' if result.succeeded else f'{result.error_code}: {result.error_message}'}")


def write_evidence(path: Optional[Path], evidence: dict) -> None:
    if path is None:
        return
    with open(path, "x", encoding="utf-8") as handle:       # never over an existing file
        json.dump(evidence, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    print(f"\nEvidence written to {path}.")


def parse(argv) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--shim", help="SwAgent.Shim.exe to start (a Windows path under Windows Python)")
    parser.add_argument("--instance", help="A Debug build's test instance name, passed to the shim")
    parser.add_argument("--variant", choices=(*VARIANTS, "both"), default="both")
    parser.add_argument("--go", action="store_true", help="Send the acts; without it only the checks run")
    parser.add_argument("--allow-unverified-revision", action="store_true",
                        help="Go on when SW-Agent says this revision is admitted but unverified for the route")
    parser.add_argument("--revision-major", help="Require this major revision (34 for 2026, 32 for 2024)")
    parser.add_argument("--wait", type=float, default=150.0, help="Seconds to wait for each act to settle")
    parser.add_argument("--out", type=Path, help="Write the evidence JSON here (never overwritten)")
    parser.add_argument("--keep-messages", action="store_true",
                        help="Keep SW-Agent's messages in the evidence (private: they can name documents)")
    parser.add_argument("--request-cleanup", action="store_true",
                        help="Ask SW-Agent (tray-confirmed) to close each part this run made")
    parser.add_argument("--print-snippet", action="store_true", help="Print each variant's C# and stop")
    args = parser.parse_args(argv)
    if not args.print_snippet and not args.shim:
        parser.error("--shim is required unless --print-snippet")
    if args.out is not None and args.out.exists():
        parser.error(f"{args.out} exists; the evidence is never written over a file")
    return args


def main(argv=None) -> int:
    args = parse(argv)
    variants = list(VARIANTS) if args.variant == "both" else [args.variant]
    if args.print_snippet:
        for variant in variants:
            code = snippet(variant)
            print(f"// ---- {variant}: {len(code)} characters\n{code}")
        return 0
    shim = [args.shim, "--caller", "windows"] + (["--instance", args.instance] if args.instance else [])
    evidence: dict = {"probe": "PLAN-MCP M0 step 1, dimension trial", "started": datetime.now(timezone.utc).isoformat(
        timespec="seconds"), "variants": variants, "go": args.go, "passed": False, "steps": []}
    code = 2
    try:
        with ShimTransport(shim, client_name="gear-generator-m0-dimension-trial", client_version="1",
                           path_mapper=(lambda p: p) if os.name == "nt" else _wsl_path) as transport:
            print("Checking SW-Agent and the part creation route.")
            try:
                admission = admit_part_creation(transport.status().payload, preferences=[PREFERENCE],
                                                batch="scoped" in variants,
                                                allow_unverified_revision=args.allow_unverified_revision,
                                                revision_major=args.revision_major)
            except NotAdmitted as refused:
                evidence["notAdmitted"] = list(refused.reasons)
                print("Not admitted; nothing was sent:\n" + "\n".join(f"  {r}" for r in refused.reasons))
                return 2
            admitted = admission.as_dict()
            evidence["admission"] = admitted
            print(f"  SolidWorks revision {admission.revision}: isolated part creation {admission.qualification}"
                  f" (verified on {', '.join(admission.verified_on) or 'none'}); grants {', '.join(admission.preferences)}"
                  f"; batch {admission.batch}; Kit {admission.kit}")
            if admission.qualification == "unverified-revision":
                print("  This is an unverified revision for the route; going on because --allow-unverified-revision.")
            if not args.go:
                print("\nChecks only: no act was sent (pass --go to run the probe).")
                code = 3
                return code
            for variant in variants:
                step = run_variant(transport, variant, admitted, args, evidence["steps"])
                if not step["passed"]:
                    break
            evidence["passed"] = len(evidence["steps"]) == len(variants) and all(s["passed"] for s in evidence["steps"])
            if args.request_cleanup:
                request_cleanup(transport, evidence["steps"], args.keep_messages)
            else:
                print("\nNothing was closed. Each new part stays open, retained by SW-Agent under its change; "
                      "sw_cleanup_change with the change id and artifact closes one after the user confirms.")
            code = 0 if evidence["passed"] else 1
            print(f"\nStep 1 {'PASSED' if evidence['passed'] else 'DID NOT PASS'}.")
            return code
    except TransportError as error:
        evidence["transportError"] = type(error).__name__
        print(f"Stopped: {error}")
        return 2
    finally:
        evidence["exit"] = code
        write_evidence(args.out, evidence)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
