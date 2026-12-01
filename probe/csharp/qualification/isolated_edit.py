r"""DEV-ONLY M1 qualification: the C# library's edit half proved inside ONE gate-made part, with no live-edit route and
no operator attestation.

What runs where
---------------
One SW-Agent isolated part-creation change (``newDocument: "part"``, agent-v1, agent-managed, the one preference the
production ``part.build`` entry declares) runs the development extension ``gear-generator-isoedit``'s single entry
``qualification.isolated-edit`` (``GearGenerator.Qualification.IsolatedEditEntry``, staged by
``stage-isolated-edit.ps1`` beside byte-identical copies of the production ``GearGenerator.Worker.dll`` and
``GearGenerator.Jobs.dll``). Inside that change, in the part the gate made and nowhere else:

1. the job is the fixture's own ``part.build`` job (byte for byte but its request key); the entry refuses a dry run, a
   bound target, a plan without "No. of Teeth", and a ``ctx.Document`` that is not a new, untitled, empty part;
2. the unchanged production ``PartBuildEntry.Run(ctx)`` builds it and sets the job's result (part.build's own,
   describing the part as built, before the edit);
3. the part is read through the library's public ``Readings.Take`` and judged: sound, every global at the job's value;
4. "No. of Teeth" is set by the indexed put of ``Equation(i)`` (``findings.EQUATION_SET_ROUTE``), read back, the
   part rebuilt with ``ForceRebuild3(false)`` (``swcom.rebuild_call`` for a part) and ``Value(i)`` read; each of those
   calls is recorded with its arguments and what it returned (PLAN-MCP §2.7), and goes out as ONE ``ctx.Log`` line
   (``gear-m1-edit-calls 1 {...}``, carrying the request key and the part's title) and into the in-gate record;
5. read and judged again. Any failed check throws, so SW-Agent records the change as failed, retains the part, and the
   outcome's ``extensionResult`` is the in-gate record (``gear-generator/m1-isolated-edit-ingate``).

SW-Agent lets a job set its result once and step 2 has set it, so a job that returns normally says, by returning,
that every in-gate check passed, and its result is the build's. The state after the edit is then read by a SEPARATE
production ``part.read`` (extension ``gear-generator``, read-only, ``doc:<title>``: a read takes no documentRef) under
its own receipt. That read is tied to the part by identity, not title: the SAME connected caller observes the part
(``runQuery``, ``sw_query observeDocument`` of the change's ``documentRef``) just before and just after the read, and
both observations must name that ``documentRef``, be in one state, and carry the update ``stamp`` the isolated change's
outcome says it left. Without them the evidence is incomplete, never verified.

ONE caller, ONE grant. ``live`` connects one service caller (``runExtensionJob`` and ``runQuery`` agreed), then waits
for the grant file the coordinator writes AFTER that connection (``sw_grant_service`` for service "gear-generator"); a
file older than the connection is another caller's and is never taken, and the grant is consumed (the file deleted) once
read. The isolated change, the observations and the read all run under it, and the evidence holds EVERY one of those
receipts to naming the same agent session (``parts_qualification.session_proof``): a service receipt that names none
fails the check; an observation taken through SW-Agent's shim (``--observe-via shim``), or given bare, cannot show the
grant at all, so the check is not made ("no same-grant proof") and the evidence is never verified on it.

The edit's own calls. SW-Agent lets the job set its result once, and that is part.build's, so on success the entry's
edit-call line reaches only SW-Agent's worker log (``script.progress``), never a receipt; a failed change carries the
same record in its in-gate record. ``evidence --edit-log FILE`` takes worker-log lines copied after the run and holds
the one line naming this run's request key and part to the target (the put's text, the same text read back,
``ForceRebuild3(false)`` true, ``Value(i)`` the new value): optional check ``ingate-edit-calls``, with its source and
provenance said. It never stands in for the observed read after the edit, which stays required.

What ran, worked out again. The staged record keeps each package's hashes measured before the first job AND after the
last (schema ``gear-generator/m1-staged-packages`` version 2); the judge runs every rule again on those stored hashes
(``parts_qualification.judge_staged``) and never takes the record's own ``verified``. A record of the earlier form
(before-run hashes and an ``unchangedDuringRun`` flag, as the 2026-12-01 run wrote) fails closed: what its before-run
hashes show is worked out again and said, that the packages were unchanged cannot be, and the check is not made.

Separate production receipts of the same fixture (``parts_qualification.py live --stage build``, or the coordinator's
own: a part.build and a part.read of ANOTHER part) back the in-gate build's own read as the baseline
(``parts_qualification.corroborate``): their keys and plan are recorded as they were submitted (a read key not made
from the build key, a plan made again on Windows' Python a unit in the last place apart), never rewritten. They are
kept apart from the in-gate receipt everywhere: the evidence has ``inGate``, ``independentRead`` and ``production``
sections, each with its own provenance, and the checks name which they hold.

Two files come out: this probe's own evidence (``gear-generator/m1-isolated-edit-evidence``), and the M1 C# side's
evidence (``gear-generator/m1-part-evidence``, edit method ``in-gate``, ``m1-csharp-ingate-*.json``) that
``parts_qualification.py compare`` holds to the Python reference. What ran is recorded as measured, not as Git HEAD:
the staged packages' files hashed before the first job and after the last and held to the stage script's ``-Summary``
(``--stage-summary``, ``--package``), and the judging sources' own hashes.

    # anywhere, offline (no SolidWorks, no COM, no service)
    python isolated_edit.py request --fixture NAME --out DIR [--request-key KEY]
    python isolated_edit.py evidence --fixture NAME --job JOB --isolated RECEIPT [--isolated-full WHOLE]
        --read RECEIPT [--read-full WHOLE] --read-observations OBS [--staged STAGED] [--edit-log WORKER_LOG] --out DIR
        [--production-job JOB --production-build RECEIPT [--production-build-full WHOLE]
         --production-read RECEIPT [--production-read-full WHOLE] --production-observations OBS]
        [--python-reference EVIDENCE]

    # Windows Python, LIVE (the coordinator runs it): the isolated change, the observed production read, the evidence
    python.exe isolated_edit.py live --fixture NAME --out C:\...\folder --grant-file C:\...\grant.txt
        --stage-summary C:\...\stage-summary.json [--package ID=FOLDER ...]
        [--owner-token-file C:\...\owner.txt] [--instance NAME | --pipe NAME] [--wait 900] [--grant-wait 600]
        [--observe-via service|shim|none] [--shim C:\...\SwAgent.Shim.exe [--shim-instance NAME]]
        [--production-job ... --production-build ... --production-read ... --production-observations ...]
        [--python-reference ...]

Exit codes: 0 verified; 1 sent or judged but not verified (or incomplete); 2 nothing started.
"""

from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import math
import os
import re
import sys
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
PROBE = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(PROBE))
if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))


def _load(name: str, file: str) -> Any:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, os.path.join(PROBE, file))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


pq = _load("m1_parts_qualification", "parts_qualification.py")   # M1's: fixtures, receipts, identity, the M1 evidence

from gear_generator import __version__  # noqa: E402
from gear_generator.gears.equations import split_equation  # noqa: E402
from gear_generator.jobs.model import check_request_key  # noqa: E402

EVIDENCE_SCHEMA = "gear-generator/m1-isolated-edit-evidence"
INGATE_SCHEMA = pq.INGATE_SCHEMA                                   # IsolatedEditEntry.Schema
SCHEMA_VERSION = 1
EXTENSION = pq.ISOEDIT_EXTENSION                                   # IsolatedEditRules.ExtensionId
ENTRY = pq.ISOEDIT_ENTRY                                           # IsolatedEditRules.EntryName
PRODUCTION_EXTENSION = pq.LIBRARY_EXTENSION                        # "gear-generator"
EDIT_GLOBAL, EDIT_STEP = pq.EDIT_GLOBAL, pq.EDIT_STEP              # IsolatedEditRules.EditGlobal / EditStep
VALUE_TOLERANCE, VOLUME_TOLERANCE = pq.VALUE_TOLERANCE, pq.VOLUME_TOLERANCE
FULLY_DEFINED, PART_TYPE = pq.FULLY_DEFINED, 1
READ_KEYS = ("equations", "globals", "features", "featureStates", "featureErrors", "rebuildStatus", "sketches",
             "bodies", "volumeMm3", "saveFlag")                    # Readings.Keys
EDIT_METHOD = pq.IN_GATE_METHOD
EXIT_OK, EXIT_FAILED, EXIT_USAGE = pq.EXIT_OK, pq.EXIT_FAILED, pq.EXIT_USAGE

PROVENANCE = {
    "inGate": ("One SW-Agent isolated part-creation change of development extension gear-generator-isoedit, entry "
               "qualification.isolated-edit: the unchanged production PartBuildEntry built the fixture's job in the "
               "gate's new part, then the entry edited No. of Teeth in that same part, rebuilt and verified it. The "
               "result is part.build's own, read before the edit."),
    "independentRead": ("A separate production part.read (extension gear-generator, read-only) of the same untitled "
                        "part, after the isolated change, observed by documentRef just before and just after it: the "
                        "state after the edit."),
    "production": ("Separate production part.build and part.read receipts (extension gear-generator) of the same "
                   "fixture job under another request key: another part, never edited. They corroborate the in-gate "
                   "build's own read as the baseline."),
}


# -- the rules (IsolatedEditRules.cs, for the production read) --------------------------------------------------------


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def _int(v: Any) -> Optional[int]:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def close(a: float, b: float, tolerance: float) -> bool:
    return abs(a - b) <= tolerance * max(1.0, abs(a), abs(b))


def name_of(text: Any) -> Optional[str]:
    try:
        left, _ = split_equation(str(text))
    except ValueError:
        return None
    return left


def equation_text(name: str, expression: str) -> str:
    return f"\"{name}\"= {expression}"


def same_ignoring_spaces(a: Any, b: Any) -> bool:
    return str(a or "").replace(" ", "") == str(b or "").replace(" ", "")


def rows(read: Dict[str, Any]) -> Optional[List[Tuple[str, float]]]:
    """The equation rows of a reading as (text, value); None when they are not in their shape."""
    raw = read.get("equations")
    if not isinstance(raw, list):
        return None
    out = []
    for row in raw:
        if not (isinstance(row, list) and len(row) == 2 and isinstance(row[0], str) and _num(row[1]) is not None):
            return None
        out.append((row[0], float(row[1])))
    return out


def value_in(read: Dict[str, Any], name: str) -> Optional[float]:
    for text, value in rows(read) or []:
        if name_of(text) == name:
            return value
    return None


def target_for(fixture: Any) -> Dict[str, str]:
    """IsolatedEditRules.Target: parts_qualification.edit_target's default. Raises pq.FixtureError."""
    return pq.edit_target(fixture)


def sound_part(read: Dict[str, Any], errors: Dict[str, Any], sketches: Sequence[str], what: str) -> List[str]:
    """IsolatedEditRules.SoundPart."""
    out = [f"{what}: {k} did not read ({v})" for k, v in (errors or {}).items()]
    out += [f"{what}: {k} is missing" for k in READ_KEYS if k not in read and k not in (errors or {})]
    if "rebuildStatus" in read and _int(read["rebuildStatus"]) != 0:
        out.append(f"{what}: the part waits for a rebuild (NeedsRebuild2 {read['rebuildStatus']!r})")
    if isinstance(read.get("featureErrors"), list) and read["featureErrors"]:
        out.append(f"{what}: {len(read['featureErrors'])} feature(s) in error: "
                   + ", ".join(str(e[0]) if isinstance(e, list) and e else "?" for e in read["featureErrors"]))
    if "bodies" in read and _int(read["bodies"]) != 1:
        out.append(f"{what}: {read['bodies']!r} solid bodies, where one is built")
    if "volumeMm3" in read and not ((_num(read["volumeMm3"]) or 0.0) > 0):
        out.append(f"{what}: the volume reads {read['volumeMm3']!r}, not a positive number")
    if isinstance(read.get("sketches"), dict):
        for name in sketches:
            status = _int(read["sketches"].get(name))
            if status != FULLY_DEFINED:
                out.append(f"{what}: sketch {name} is in state {status if status is not None else 'unread'}, "
                           "not fully defined")
    if "equations" in read and rows(read) is None:
        out.append(f"{what}: the equations did not read in their shape")
    return out


def built_problems(read: Dict[str, Any], errors: Dict[str, Any], fixture: Any, target: Dict[str, str]
                   ) -> Tuple[List[str], str]:
    """IsolatedEditRules.BuiltProblems: sound, every expected global at its value in one trig unit, and the edited
    global at its starting value. Returns the problems and the trig units the globals matched ("" for neither)."""
    out = sound_part(read, errors, fixture.sketches, "after the build")
    expect, trig, misses = fixture.expect, "", {}
    for units in ("degrees", "radians"):
        miss = []
        for name, want in expect[units].items():
            got = value_in(read, name)
            if got is None:
                miss.append(f"{name!r} is not in the Equation Manager")
            elif not close(got, float(want), float(expect["valueTolerance"])):
                miss.append(f"{name!r} reads {got!r}, the maths gives {want!r}")
        misses[units] = miss
        if not miss and not trig:
            trig = units
    if not trig:
        out.append("after the build: the globals match neither trig unit's expectations (degrees: "
                   + "; ".join(misses["degrees"][:3]) + ")")
    start = value_in(read, target["global"])
    if start is None or not close(start, float(target["from"]), VALUE_TOLERANCE):
        out.append(f"after the build: {target['global']!r} reads {start!r}, not {target['from']}")
    return out, trig


def _pairs(read: Dict[str, Any], key: str, width: int) -> Optional[List[Tuple[Any, Any]]]:
    raw = read.get(key)
    if not isinstance(raw, list) or not all(isinstance(r, list) and len(r) == width for r in raw):
        return None
    return [(r[0], r[1]) for r in raw]


def edited_problems(before: Dict[str, Any], after: Dict[str, Any], errors: Dict[str, Any], sketches: Sequence[str],
                    target: Dict[str, str], rebuilt: Optional[bool] = None) -> List[str]:
    """IsolatedEditRules.EditedProblems. ``rebuilt`` is what the in-gate ForceRebuild3 returned when it is known (the
    production read cannot know it; it reads NeedsRebuild2, which sound_part holds to 0)."""
    out = sound_part(after, errors, sketches, "after the edit")
    if rebuilt is False:
        out.append("the edit: ForceRebuild3(false) returned false")
    value = value_in(after, target["global"])
    if value is None or not close(value, float(target["to"]), VALUE_TOLERANCE):
        out.append(f"after the edit: {target['global']!r} reads {value!r}, not {target['to']}")
    a, b = rows(before), rows(after)
    if a is not None and b is not None:
        if len(a) != len(b):
            out.append(f"after the edit: {len(b)} equations, where there were {len(a)}")
        else:
            wanted = equation_text(target["global"], target["to"])
            for i, ((t0, _), (t1, _)) in enumerate(zip(a, b)):
                edited = name_of(t0) == target["global"]
                if (not same_ignoring_spaces(t1, wanted)) if edited else t0 != t1:
                    out.append(f"after the edit: equation {i} reads {t1!r}, where {wanted if edited else t0!r} was "
                               "expected")
    for key, width in (("features", 2), ("featureStates", 4)):
        x, y = _pairs(before, key, width), _pairs(after, key, width)
        if x is not None and y is not None and x != y:
            out.append(f"after the edit: the {key} (names and types) are not those before it")
    v0, v1 = _num(before.get("volumeMm3")), _num(after.get("volumeMm3"))
    if v0 is not None and v1 is not None and abs(v1 - v0) / max(abs(v0), abs(v1), 1e-300) <= VOLUME_TOLERANCE:
        out.append("after the edit: the volume did not change, so the edit did not reach the geometry")
    return out


def reads_agree(a: Dict[str, Any], b: Dict[str, Any], what: str) -> List[str]:
    """Two reads of parts built from one job agree: equation texts in order and values within the tolerance, the
    feature tree and top-level features (with codes), the sketches, the bodies and the volume."""
    out: List[str] = []
    x, y = rows(a), rows(b)
    if x is None or y is None:
        out.append(f"{what}: equations not read on both")
    elif [t for t, _ in x] != [t for t, _ in y] \
            or not all(close(p, q, VALUE_TOLERANCE) for (_, p), (_, q) in zip(x, y)):
        out.append(f"{what}: the equations differ")
    for key in ("features", "featureStates", "sketches", "bodies"):
        if a.get(key) != b.get(key):
            out.append(f"{what}: {key} differ")
    v0, v1 = _num(a.get("volumeMm3")), _num(b.get("volumeMm3"))
    if v0 is None or v1 is None or abs(v0 - v1) / max(abs(v0), abs(v1), 1e-300) > VOLUME_TOLERANCE:
        out.append(f"{what}: volumes {a.get('volumeMm3')!r} and {b.get('volumeMm3')!r} differ")
    return out


# -- what to send ---------------------------------------------------------------------------------------------------


def new_request_key(fixture: str) -> str:
    return check_request_key(f"gj-m1e-{fixture.replace('_', '-')}-{uuid.uuid4().hex[:12]}")


def requests(fixture: Any, job: Dict[str, Any], read_target: str = "") -> Dict[str, Dict[str, Any]]:
    """The two runExtensionJob requests: the isolated change (development extension) and the production read."""
    what = f"{fixture.plan.kind} gear, fixture {fixture.name}"
    target = target_for(fixture)
    isolated = {"extension": EXTENSION, "entry": ENTRY, "job": job,
                "purpose": f"M1 qualification (development only): build the {what} with the unchanged library entry, "
                           f"then set {target['global']} {target['from']} -> {target['to']} in the same new part.",
                "summary": [f"Build the {what} in a new unsaved part with the gear-generator part.build entry.",
                            f"Then set \"{target['global']}\" from {target['from']} to {target['to']} in that part and "
                            "rebuild.",
                            "The result is the build's own, read before the edit; nothing is saved."],
                "effects": "edits-open-document", "newDocument": "part", "writeContract": "agent-v1",
                "recoveryPolicy": "agent-managed", "params": {"preferences": list(pq.BUILD_PREFERENCES)}}
    read = {"extension": PRODUCTION_EXTENSION, "entry": pq.ENTRY_READ,
            "job": dict(job, job=pq.ENTRY_READ, requestKey=job["requestKey"] + "-r1"),
            "purpose": f"M1 qualification: read the {what} after the isolated edit.",
            "summary": [f"Read the edited {what}: equations, features, sketches, bodies, volume."],
            "effects": "read-only", "targets": [f"doc:{read_target}" if read_target else "doc:<built part title>"]}
    return {"isolated": isolated, "read": read}


# -- evidence -------------------------------------------------------------------------------------------------------


def _without_key(job: Any) -> str:
    return json.dumps(dict(job, requestKey=""), sort_keys=True, ensure_ascii=False) if isinstance(job, dict) else ""


def _envelope(receipt: Any, whole: Any = None) -> Dict[str, Any]:
    """What a receipt says about the job itself, as parts_qualification keeps it (job_result's envelope): its state,
    change, session, extension, job hash, the gate's verification, and the document SW-Agent saw, with its
    ``documentRef``, update ``stamp``, save flag and configuration."""
    if not isinstance(receipt, dict):
        return {}
    _, env, _ = pq.job_result(receipt, whole=whole)
    if isinstance(receipt.get("outcome"), dict) and receipt["outcome"].get("wasCut"):
        env["wasCut"] = True
    return env


def _result_checks(name: str, result: Optional[Dict[str, Any]], kind: str, key: str) -> List[str]:
    out = []
    if result is None:
        return [f"{name}: no job result"]
    if result.get("job") != kind:
        out.append(f"{name}: the result is a {result.get('job')!r} job's, not {kind}'s")
    if result.get("requestKey") != key:
        out.append(f"{name}: the result answers request {result.get('requestKey')!r}, not {key!r}")
    library = result.get("library") if isinstance(result.get("library"), dict) else {}
    if library.get("name") != PRODUCTION_EXTENSION or library.get("form") != "library" \
            or library.get("assembly") != "GearGenerator.Worker":
        out.append(f"{name}: the result does not come from the gear-generator library's GearGenerator.Worker "
                   "(library.form \"library\")")
    if result.get("entry") != kind:
        out.append(f"{name}: the result was made by entry {result.get('entry')!r}, not the production {kind} entry")
    if result.get("ok") is not True:
        out.append(f"{name}: the job did not report ok")
    return out


def _read_of(result: Optional[Dict[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    read = (result or {}).get("read")
    errors = (result or {}).get("readErrors")
    return (read if isinstance(read, dict) else {}), (errors if isinstance(errors, dict) else {})


def _measurements(read: Dict[str, Any], fixture: Any) -> Dict[str, Any]:
    m, _ = pq.measure_csharp(read, fixture.sketches)
    return m


def _python_side(python: Any, fixture: Any, before: Dict[str, Any], after: Dict[str, Any],
                 target: Dict[str, str]) -> List[str]:
    """The in-gate build's read and the read after the edit against the Python reference's baseline and edit."""
    out = list(pq.evidence_problems(python, pq.PYTHON, fixture.sketches))
    if not isinstance(python, dict):
        return out or ["the Python reference evidence is not a JSON object"]
    if (python.get("fixture") or {}).get("jobSha256") != fixture.job_sha256:
        out.append("the Python reference built another job")
    edit = python.get("edit") if isinstance(python.get("edit"), dict) else {}
    if any(edit.get(k) != target[k] for k in ("global", "from", "to")):
        out.append(f"the Python reference edited {edit.get('global')!r} {edit.get('from')}->{edit.get('to')}")
    for stage, mine, theirs in (("before the edit", _measurements(before, fixture),
                                 ((python.get("baseline") or {}).get("measurements") or {})),
                                ("after the edit", _measurements(after, fixture), edit.get("measurements") or {})):
        a, b = theirs, mine
        if [r["text"] for r in a.get("equations", [])] != [r["text"] for r in b.get("equations", [])] or not all(
                close(r["value"], s["value"], VALUE_TOLERANCE) for r, s in zip(a.get("equations", []),
                                                                                b.get("equations", []))):
            out.append(f"{stage}: the equations differ from the Python reference's")
        if a.get("features") != b.get("features"):
            out.append(f"{stage}: the feature tree differs from the Python reference's")
        strip = lambda states: [(s["name"], s["type"], s["code"]) for s in states or []]  # noqa: E731
        if strip(a.get("featureStates")) != strip(b.get("featureStates")):
            out.append(f"{stage}: the top-level features or their codes differ from the Python reference's")
        if a.get("sketches") != b.get("sketches"):
            out.append(f"{stage}: the sketches' states differ from the Python reference's")
        if a.get("bodies") != b.get("bodies"):
            out.append(f"{stage}: {b.get('bodies')} bodies against the Python reference's {a.get('bodies')}")
        v0, v1 = _num(a.get("volumeMm3")), _num(b.get("volumeMm3"))
        if v0 is None or v1 is None or abs(v0 - v1) / max(abs(v0), abs(v1), 1e-300) > VOLUME_TOLERANCE:
            out.append(f"{stage}: volume {b.get('volumeMm3')!r} mm3 against the Python reference's "
                       f"{a.get('volumeMm3')!r}")
    return out


def production_inputs(production_job: Any = None, production_build: Any = None, production_read: Any = None,
                      wholes: Optional[Dict[str, Any]] = None, observations: Any = None) -> Optional[Dict[str, Any]]:
    """The separate production receipts as :func:`parts_qualification.corroborate` takes them; None when none given."""
    if all(x is None for x in (production_job, production_build, production_read)):
        return None
    return {"job": production_job, "build": production_build, "read": production_read, "wholes": dict(wholes or {}),
            "observations": observations}


def evidence(fixture: Any, job: Any, isolated: Any, read: Any, production_job: Any = None,
             production_build: Any = None, production_read: Any = None, python: Any = None,
             timings: Optional[Dict[str, Any]] = None, *, read_observations: Any = None,
             isolated_whole: Any = None, read_whole: Any = None, production_wholes: Optional[Dict[str, Any]] = None,
             production_observations: Any = None, staged: Optional[Dict[str, Any]] = None,
             edit_log: Any = None) -> Dict[str, Any]:
    """The evidence from the isolated change's receipt, the production read's receipt after it and the observations
    around that read, and optionally separate production receipts and the Python reference. Every check is made when
    its inputs are there (``ok`` true or false) and reported as not made (``ok`` null) when they are not; nothing
    missing is filled in. ``staged`` is worked out again from its stored measurements (:func:`pq.judge_staged`), and
    an earlier record that kept no measurement after the run fails closed (not made, never passed). Every receipt and
    observation must name the one grant's session (:func:`pq.session_proof`). ``edit_log`` is worker-log text with the
    entry's edit-call line (optional check ``ingate-edit-calls``). ``data["m1Csharp"]`` is the M1 C# side's evidence
    made from the same inputs (edit method ``in-gate``), for ``parts_qualification.py compare``."""
    target = target_for(fixture)
    checks: List[Dict[str, Any]] = []

    def check(identifier: str, problems: Optional[List[str]], passed: str, missing: str = "",
              required: bool = True) -> None:
        entry = {"id": identifier, "required": required}
        if problems is None:
            entry.update(ok=None, detail="not made: " + (missing or "evidence missing"))
        else:
            entry.update(ok=not problems, detail="; ".join(problems) if problems else passed)
        checks.append(entry)

    key = job.get("requestKey") if isinstance(job, dict) else None
    nearness = pq._plan_nearness(job, fixture)  # noqa: SLF001
    check("same-original-job-ingate", [] if nearness.get("exact") else [
        "the isolated change's job is not the fixture's job byte for byte (plan, expectations or library differ"
        + (f"; within {nearness.get('tolerance')!r} relative: {nearness.get('numbersDiffering')} number(s), at most "
           f"{nearness.get('largestRelative')!r}" if nearness.get("same") else "") + ")"],
        f"the fixture's job {fixture.job_sha256[:12]} under request key {key}")

    # -- the isolated change
    result, _, why = pq.job_result(isolated, whole=isolated_whole) if isolated is not None \
        else (None, {}, ["not given"])
    env = _envelope(isolated, isolated_whole)
    failed_record = pq.ingate_record(isolated)
    receipt_problems: Optional[List[str]] = None
    if isolated is not None:
        receipt_problems = []
        if env.get("attributed") is not True:
            receipt_problems.append("the receipt does not show the change ran under a grant (no session named)")
        ext = env.get("extension") or {}
        if not ext:
            receipt_problems.append("the receipt names no extension, so which entry made the change is not shown")
        elif (ext.get("id"), ext.get("entry"), ext.get("development")) != (EXTENSION, ENTRY, True):
            receipt_problems.append(f"the change was made by {ext.get('id')}:{ext.get('entry')} (development "
                                    f"{ext.get('development')}), not the development {EXTENSION}:{ENTRY}")
        if not pq.CHANGE_REF.fullmatch(str(env.get("changeId") or "")):
            receipt_problems.append("the receipt names no change")
        if env.get("ok") is not True:
            said = (env.get("error") or {}).get("message") if isinstance(env.get("error"), dict) else None
            receipt_problems.append("the isolated change failed" + (f": {said}" if said else "")
                                    + (f" (in-gate stage {failed_record.get('stage')!r}: "
                                       f"{'; '.join(map(str, failed_record.get('problems') or []))})"
                                       if failed_record else ""))
        else:
            if env.get("stage") != "verified" or env.get("actDispatched") is not True:
                receipt_problems.append(f"SW-Agent's change is at stage {env.get('stage')!r} (actDispatched "
                                        f"{env.get('actDispatched')!r}), not verified")
            if env.get("route") != "isolated-part-creation":
                receipt_problems.append(f"the change ran on route {env.get('route')!r}, not isolated part creation")
            verification = env.get("verification") or {}
            if verification.get("bystandersPreserved") is not True or verification.get("noNativeSave") is not True:
                receipt_problems.append("SW-Agent's verification does not show every other document preserved and "
                                        f"nothing saved ({verification or 'not reported'})")
    check("ingate-change-verified", receipt_problems, "SW-Agent recorded the isolated change as created and verified "
          "(bystanders preserved, nothing saved); its normal return states every in-gate check passed",
          "the isolated receipt was not given")
    check("ingate-build-result", None if isolated is None else
          (_result_checks("part.build (in gate)", result, pq.ENTRY_BUILD, key) + [f"part.build (in gate): {w}"
                                                                                for w in why]),
          "the unchanged production part.build entry built the job sent", "the isolated receipt was not given")
    built = result if isinstance(result, dict) and result.get("job") == pq.ENTRY_BUILD else None
    before, before_errors = _read_of(built)
    trig = ""
    if built is None:
        check("ingate-build-read", None, "", "the build's result is not there")
    else:
        problems, trig = built_problems(before, before_errors, fixture, target)
        if built.get("rebuilt") is not True or built.get("failures"):
            problems.append(f"the build did not run clean: rebuilt {built.get('rebuilt')}, failures "
                            f"{built.get('failures')}")
        pref = (built.get("preference") or {}).get("inputDimValOnCreate") if isinstance(built.get("preference"),
                                                                                         dict) else None
        if not (isinstance(pref, dict) and isinstance(pref.get("before"), bool) and pref.get("before") == pref.get(
                "after") and pref.get("inside") is False):
            problems.append("the user's dimension dialog preference is not shown the same before and after and off "
                            "inside")
        for part in ("batch", "endBuild"):
            said = (built.get(part) or {}).get("problems") if isinstance(built.get(part), dict) else None
            if said:
                problems.append(f"the worker's {part} reported: {'; '.join(map(str, said))}")
        if trig and built.get("trig") != trig:
            problems.append(f"the build measured {built.get('trig')!r}, its globals read as {trig!r}")
        check("ingate-build-read", problems, f"the part as built is sound and every global reads as the maths gives "
              f"it ({trig}); {target['global']!r} {target['from']}")
    title = str(((built or {}).get("document") or {}).get("title") or "")
    gate_doc = env.get("document") if isinstance(env.get("document"), dict) else {}
    ref = str(gate_doc.get("documentRef") or "")
    if built is not None:
        # The part is known by SW-Agent's documentRef and the stamp the change left, never by its title alone.
        problems = []
        if not pq.DOCUMENT_REF.fullmatch(ref):
            problems.append(f"SW-Agent's outcome names {ref or 'no documentRef'!s}, not a documentRef "
                            "(document:<32 hex>) for the part it made")
        if not pq._int(gate_doc.get("stamp")):  # noqa: SLF001
            problems.append("SW-Agent's outcome names no update stamp for the part the change left")
        if gate_doc.get("title") != title or not title:
            problems.append(f"the build names {title!r}, the gate's record {gate_doc.get('title')!r}")
        if (built.get("document") or {}).get("path") or gate_doc.get("path"):
            problems.append("the built part has a path")
        strays = [r for r in env.get("artifactDocumentRefs") or [] if r != ref]
        if strays:
            problems.append(f"the change's artifacts name another document ({', '.join(strays)})")
        check("ingate-same-document", problems, f"untitled part {title}, {ref}, stamp {gate_doc.get('stamp')} as the "
              "change left it")

    # -- the production read after it, observed by documentRef around it
    after_result, _, why = pq.job_result(read, whole=read_whole) if read is not None else (None, {}, ["not given"])
    read_env = _envelope(read, read_whole)
    read_key = read_env.get("requestKey")
    read_problems: Optional[List[str]] = None
    if read is not None:
        read_problems = _result_checks("part.read (after)", after_result, pq.ENTRY_READ,
                                       read_key if read_key is not None else (after_result or {}).get("requestKey")) \
            + [f"part.read (after): {w}" for w in why]
        if read_env.get("attributed") is not True:
            read_problems.append("part.read (after): the receipt does not show a grant's session")
        ext = read_env.get("extension") or {}
        if not ext:
            read_problems.append("part.read (after): the receipt names no extension")
        elif (ext.get("id"), ext.get("entry")) != (PRODUCTION_EXTENSION, pq.ENTRY_READ):
            read_problems.append(f"part.read (after): read by {ext.get('id')}:{ext.get('entry')}, not the production "
                                 f"{PRODUCTION_EXTENSION}:{pq.ENTRY_READ}")
        other = str(((after_result or {}).get("document") or {}).get("title") or "")
        if not title or other != title or ((after_result or {}).get("document") or {}).get("path"):
            read_problems.append(f"part.read (after): read {other!r}, not the untitled part {title!r} the isolated "
                                 "change made")
        rev_a = ((built or {}).get("solidworks") or {}).get("revision")
        rev_b = ((after_result or {}).get("solidworks") or {}).get("revision")
        if rev_a != rev_b:
            read_problems.append(f"part.read (after): SolidWorks {rev_b} answered, where the build ran on {rev_a}")
    check("independent-read-receipt", read_problems, "a separate production part.read of the same untitled part",
          "the read receipt was not given")
    after_ok = isinstance(after_result, dict) and after_result.get("job") == pq.ENTRY_READ
    seen, why_seen = pq.observations_of(read_observations)
    identity = pq.document_identity(env, built, (("afterEdit", "part.read (after the edit)",
                                                 after_result if after_ok else None, seen),))
    pq._hold_order(identity, (("afterEdit", read_observations, read),))  # noqa: SLF001
    if built is None or not after_ok:
        check("independent-read-identity", None, "", "the build's result or the read after the edit is not there")
    elif not seen and not why_seen:
        check("independent-read-identity", None, "", "the read after the edit was not observed (sw_query "
              "observeDocument of the part's documentRef just before and just after it), so it is tied to the edited "
              "part by its title only")
    else:
        made = pq.in_gate_edit(isolated, env, identity)
        problems = [f"the observations: {w}" for w in why_seen] + list(identity["problems"]) + [
            p for p in made["problems"] if "stamp" in p or "save flag" in p]
        after_seen = identity.get("afterEdit") or {}
        check("independent-read-identity", list(dict.fromkeys(problems)),
              f"observed {after_seen.get('observations')} times around the read: {ref}, stamp "
              f"{after_seen.get('stamp')}, the state the isolated change left; order "
              f"{after_seen.get('order', 'not shown')}")
    after, after_errors = _read_of(after_result if after_ok else None)
    if built is None or not after:
        check("post-edit-read", None, "", "the build's read or the read after the edit is not there")
    else:
        problems = edited_problems(before, after, after_errors, fixture.sketches, target)
        check("post-edit-read", problems, f"{target['global']!r} {target['from']} -> {target['to']}: the only "
              "equation text changed, the same features, nothing in error, nothing waiting for a rebuild, one body, "
              f"volume {before.get('volumeMm3')!r} -> {after.get('volumeMm3')!r} mm3")

    # Every receipt and observation must name the one grant's session; one through the shim, or bare, cannot, and
    # the check is then not made (never passed): no same-grant proof.
    proof = pq.session_proof(pq.IN_GATE_RECEIPT_ROLES, isolated, read, read_observations)
    sessions = proof["sessions"]
    if isolated is None or read is None:
        check("one-caller-one-grant", None, "", "the isolated change or the read is not there")
    elif proof["ok"] is None:
        check("one-caller-one-grant", None, "", "no same-grant proof: " + "; ".join(proof["notShown"]))
    else:
        check("one-caller-one-grant", proof["problems"], f"the isolated change, the read and its "
              f"{sum(r['what'].startswith('observation') for r in proof['receipts'])} observation(s) each name one "
              f"agent session ({sessions[0] if sessions else '?'})")
    # Worked out again from the record's stored measurements before and after; its own 'verified' is never taken.
    judged = pq.judge_staged(staged, pq.IN_GATE_PACKAGES) if staged is not None else None
    if judged is None:
        check("staged-binaries", None, "", "no staged package was measured (give --stage-summary, or --package "
              "ID=FOLDER, to live)")
    elif judged["ok"] is None:
        check("staged-binaries", None, "", "fails closed on " + pq.staged_sentence(judged))
    else:
        check("staged-binaries", judged["problems"],
              "worked out again from the measurements before the first job and after the last: unchanged"
              + (", held to the stage summary" if (staged or {}).get("summary") else "") + ": "
              + ", ".join(f"{pid} ({len((p.get('files') or {}))} files)"
                          for pid, p in ((staged or {}).get("packages") or {}).items()))
    # The edit's own calls, logged by the entry: in the receipt only when the change failed; on success in the worker's
    # log, copied (--edit-log). Optional: the observed read after the edit is what shows the edit.
    calls = pq.in_gate_edit_calls(edit_log, failed_record, key, title, target) if isolated is not None \
        else {"ok": None, "problems": [], "source": None}
    if calls["ok"] is None:
        check("ingate-edit-calls", None, "", pq.EDIT_CALLS_NOT_SHOWN if not calls.get("notLogged") else
              f"the entry did not log its edit calls: {calls['notLogged']}", required=False)
    else:
        index = (calls.get("calls") or {}).get("index")
        check("ingate-edit-calls", calls["problems"],
              f"from the {calls['source']} ({'inside' if calls['source'] == 'receipt' else 'outside'} SW-Agent's "
              f"receipt): Equation({index}) put {pq.equation_text_of(target)!r} and read back the same, "
              f"ForceRebuild3(false) returned true, Value({index}) read {target['to']}", required=False)

    # -- separate production receipts of the same fixture (optional here; the M1 C# evidence needs them)
    production = production_inputs(production_job, production_build, production_read, production_wholes,
                                   production_observations)
    revision = str(((built or {}).get("solidworks") or {}).get("revision") or "unknown")
    corroborated = None
    if production is not None:
        keys = [key, read_key]
        corroborated = pq.corroborate(fixture, _measurements(before, fixture), ref, keys, revision, production)
        plan = corroborated.get("plan") or {}
        keys_seen = corroborated.get("requestKeys") or {}
        check("production-corroboration", list(corroborated["problems"]),
              f"keys as submitted: build {keys_seen.get('build')}, read {keys_seen.get('read')}"
              + (f" ({keys_seen['note']})" if keys_seen.get("note") else "") + "; plan "
              + ("the fixture's exactly" if plan.get("exact") else
                 f"within {plan.get('tolerance')!r} relative of the fixture's ({plan.get('numbersDiffering')} "
                 f"number(s), at most {plan.get('largestRelative')!r})")
              + "; its own read agrees with an independent observed read and with the in-gate build's read",
              required=False)

    # -- the Python reference (optional)
    if python is not None:
        check("python-reference", None if built is None or not after else
              _python_side(python, fixture, before, after, target),
              "the in-gate build and the read after the edit match the Python reference's baseline and edit",
              "the build's read or the read after the edit is not there", required=False)

    required = [c for c in checks if c["required"]]
    if any(c["ok"] is False for c in checks):
        verdict = "not-verified"
    elif any(c["ok"] is None for c in required):
        verdict = "incomplete-evidence"
    else:
        verdict = "verified"
    m1 = pq.csharp_evidence(fixture, job if isinstance(job, dict) else {}, isolated, None, read, target,
                            pq.EDIT_IN_GATE, False, timings,
                            wholes={"build": isolated_whole, "editRead": read_whole},
                            edit_observations=read_observations, corroboration=production, staged=staged,
                            edit_calls=edit_log) \
        if isolated is not None else None
    data: Dict[str, Any] = {
        "schema": EVIDENCE_SCHEMA, "schemaVersion": SCHEMA_VERSION, "verdict": verdict, "ok": verdict == "verified",
        "createdAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "fixture": fixture.summary(), "spec": fixture.spec_data, "plan": fixture.plan_record(),
        "expect": fixture.expect, "target": dict(target, method=EDIT_METHOD, operatorAttested=None),
        "tool": {"name": "probe/csharp/qualification/isolated_edit.py", "gearGenerator": __version__,
                 "sources": pq.source_hashes(), "staged": staged, "stagedJudgement": judged},
        "solidworks": {"revision": revision},
        "inGate": {"provenance": PROVENANCE["inGate"], "requestKey": key, "receipt": env,
                   "document": {"title": title, "path": "", "documentRef": ref or None,
                                "stamp": gate_doc.get("stamp"), "dirty": gate_doc.get("dirty"),
                                "configuration": gate_doc.get("configuration")},
                   "build": None if built is None else {
                       k: built.get(k) for k in ("ok", "rebuilt", "trig", "stoppedAt", "failures", "checks",
                                                 "features", "dimensions", "entry", "library", "preference")},
                   "buildRead": {"read": before, "readErrors": before_errors, "trigMatched": trig,
                                 "measurements": _measurements(before, fixture)},
                   "failure": failed_record, "editCalls": calls},
        "independentRead": {"provenance": PROVENANCE["independentRead"],
                            "requestKey": read_key, "receipt": read_env,
                            "document": ((after_result or {}).get("document") if isinstance(after_result, dict)
                                         else None),
                            "identity": identity.get("afterEdit"), "observations": seen,
                            "read": after, "readErrors": after_errors,
                            "measurements": _measurements(after, fixture) if after else {}},
        "sessions": sessions,
        "sessionProof": {k: proof[k] for k in ("ok", "sessions", "notShown", "receipts")},
        "production": None if corroborated is None else dict(corroborated, provenance=PROVENANCE["production"]),
        "pythonReference": None if python is None else {
            "fixture": (python.get("fixture") or {}) if isinstance(python, dict) else None,
            "solidworks": (python.get("solidworks") or {}) if isinstance(python, dict) else None},
        "m1Csharp": None if m1 is None else {"complete": m1["complete"], "problems": m1["problems"],
                                             "missingFacts": m1.get("missingFacts") or []},
        "checks": checks, "timings": dict(timings or {}),
    }
    data["problems"] = [f"{c['id']}: {c['detail']}" for c in checks if c["ok"] is not True]
    leaks = pq.privacy_problems(pq.scrub(data))
    if leaks:
        data["problems"] += leaks
        data["verdict"], data["ok"] = "incomplete-evidence", False
    data["_m1"] = m1
    return data


def evidence_path(folder: str, fixture: str, key: str, revision: str) -> str:
    os.makedirs(folder, exist_ok=True)
    revision = re.sub(r"[^0-9A-Za-z.]+", "_", str(revision)) or "unknown"
    return os.path.join(folder, f"m1-isoedit-{fixture}-{key}-sw{revision}.json")


def write_evidence(folder: str, fixture: Any, key: str, data: Dict[str, Any]) -> Tuple[str, Optional[str]]:
    """Both files, never over a file: this probe's evidence, and the M1 C# evidence (``m1-csharp-ingate-*``) beside
    it. Raises FileExistsError for the first when it is there."""
    m1 = data.pop("_m1", None)
    path = evidence_path(folder, fixture.name, key, data["solidworks"]["revision"])
    pq.write_new(path, data)
    m1_path = None
    if m1 is not None:
        m1_path = pq._new_path(folder, "m1-csharp-ingate", fixture.name, m1["solidworks"]["revision"])  # noqa: SLF001
        pq.write_new(m1_path, m1)
    return path, m1_path


def _print(data: Dict[str, Any]) -> None:
    for c in data["checks"]:
        mark = {True: "ok  ", False: "FAIL", None: "n/a "}[c["ok"]]
        print(f"  {mark} {c['id']}{'' if c['required'] else ' (optional)'}: {pq.compare.redact(c['detail'])}")
    print(f"  verdict: {data['verdict']}")
    m1 = data.get("m1Csharp")
    if m1 is not None:
        print(f"  M1 C# evidence (edit method in-gate): complete {m1['complete']}")
        for p in m1["problems"]:
            print(f"    missing or failed: {pq.compare.redact(p)}")
        for fact in m1["missingFacts"]:
            print(f"    not shown: {pq.compare.redact(fact)}")


# -- commands -------------------------------------------------------------------------------------------------------


def _fixture(name: str, folder: str) -> Any:
    fixture = pq.load_fixture(name, folder)
    target_for(fixture)
    return fixture


def main_request(args: argparse.Namespace) -> int:
    try:
        fixture = _fixture(args.fixture, args.fixtures_dir)
        key = check_request_key(args.request_key) if args.request_key else new_request_key(fixture.name)
    except (pq.FixtureError, ValueError) as exc:
        print(f"Nothing written: {exc}")
        return EXIT_USAGE
    job = pq.job_for(fixture, key)
    made = requests(fixture, job, args.read_target or "")
    os.makedirs(args.out, exist_ok=True)
    stem = os.path.join(args.out, f"{fixture.name}-{key}")
    try:
        pq.write_new(stem + ".job.json", job, verbatim=True)
        pq.write_new(stem + ".isolated-request.json", made["isolated"], verbatim=True)
        pq.write_new(stem + ".read-request.json", made["read"], verbatim=True)
    except FileExistsError as exc:
        print(f"Stopped: {exc.filename} exists already; nothing is written over a file.")
        return EXIT_USAGE
    target = target_for(fixture)
    print(f"{fixture.name}: {stem}.job.json, .isolated-request.json, .read-request.json; the edit in the gate: "
          f"{target['global']!r} {target['from']} -> {target['to']}")
    return EXIT_OK


def _load_optional(path: Optional[str]) -> Any:
    return None if not path else pq.load_file(path)[0]


def _production_args(args: argparse.Namespace) -> Dict[str, Any]:
    return {"production_job": _load_optional(args.production_job),
            "production_build": _load_optional(args.production_build),
            "production_read": _load_optional(args.production_read),
            "production_wholes": {"build": _load_optional(args.production_build_full),
                                  "read": _load_optional(args.production_read_full)},
            "production_observations": pq.load_observations(args.production_observations)}


def main_evidence(args: argparse.Namespace) -> int:
    try:
        fixture = _fixture(args.fixture, args.fixtures_dir)
        job = pq.load_file(args.job)[0]
        isolated = pq.load_file(args.isolated)[0]
        inputs = dict(_production_args(args), read_observations=pq.load_observations(args.read_observations),
                      isolated_whole=_load_optional(args.isolated_full), read_whole=_load_optional(args.read_full),
                      staged=_load_optional(args.staged), edit_log=pq.read_text(args.edit_log))
        read = _load_optional(args.read)
        python = _load_optional(args.python_reference)
    except (pq.FixtureError, OSError, ValueError) as exc:
        print(f"Nothing written: {exc}")
        return EXIT_USAGE
    production = [inputs.pop(k) for k in ("production_job", "production_build", "production_read")]
    data = evidence(fixture, job, isolated, read, *production, python=python, **inputs)
    try:
        path, m1_path = write_evidence(args.out, fixture, str(job.get("requestKey") or "nokey"), data)
    except FileExistsError:
        print("Stopped: the evidence for this key and revision exists already; nothing is written over a file.")
        return EXIT_USAGE
    print(f"{fixture.name}: evidence written: {path}" + (f"; M1 C# evidence: {m1_path}" if m1_path else ""))
    _print(data)
    return EXIT_OK if data["ok"] else EXIT_FAILED


def run_live(args: argparse.Namespace, transport_factory: Optional[Callable[[], Any]] = None,
             clock: Callable[[], float] = time.perf_counter,
             observer_factory: Optional[Callable[[Any], Any]] = None) -> int:
    """``live``: ONE connected service caller takes the grant minted for it after it connected (consumed), measures the
    staged packages, sends the isolated change, then (only when it was verified) observes the part by its documentRef,
    sends the production read of it, and observes it again; measures the packages again; writes each receipt and
    observation as it comes (scrubbed, never over a file), then both evidence files. Nothing is ever sent twice.
    ``observer_factory(transport)`` replaces the observer (an owner transport of the caller's own; tests)."""
    from gear_generator.jobs import service  # noqa: PLC0415 - only this command talks to SW-Agent
    try:
        fixture = _fixture(args.fixture, args.fixtures_dir)
        inputs = _production_args(args)
        python = _load_optional(args.python_reference)
        summary = _load_optional(args.stage_summary)
        packages = pq.packages_of(args, summary)
    except (pq.FixtureError, OSError, ValueError) as exc:
        print(f"Nothing started: {exc}")
        return EXIT_USAGE
    key = check_request_key(args.request_key) if args.request_key else new_request_key(fixture.name)
    os.makedirs(args.out, exist_ok=True)
    stem = os.path.join(args.out, f"{fixture.name}-{key}")
    files = {"job": stem + ".job.json", "isolated": stem + ".isolated.receipt.json",
             "read": stem + ".read.receipt.json", "timing": stem + ".timing.json", "staged": stem + ".staged.json",
             "observed": [stem + f".read.observe-{n}.json" for n in (1, 2)]}
    if any(os.path.exists(p) for p in [v for v in files.values() if isinstance(v, str)] + files["observed"]):
        print(f"Nothing started: files for request {key} are already in {args.out}.")
        return EXIT_USAGE
    if not packages:
        print("Note: no staged package is named (--stage-summary or --package), so the evidence cannot show which "
              "binaries ran and will be incomplete.")
    job = pq.job_for(fixture, key)
    made = requests(fixture, job)
    pq.write_new(files["job"], job, verbatim=True)

    def factory() -> Any:
        owner = service.load_owner_token(args.owner_token_file) if args.owner_token_file else None
        return service.ServiceTransport(instance=args.instance, pipe_name=args.pipe, owner_token=owner,
                                        operations=pq.service_operations(args))

    timing: Dict[str, Any] = {}
    receipts: Dict[str, Any] = {"isolated": None, "read": None}
    observed: List[Any] = []
    before = after = None
    transport = observer = None
    try:
        transport, observer, why = pq.connect_and_take_grant(args, transport_factory or factory, observer_factory)
        if why:
            print(f"Nothing sent: {why}.")
            return EXIT_USAGE
        before = pq.measure_packages(packages)

        def send(what: str, job_data: Dict[str, Any], route: Any) -> Optional[Dict[str, Any]]:
            started = clock()
            try:
                result = transport.run(job_data, route, wait_seconds=args.wait)
            except Exception as exc:  # noqa: BLE001 - said, and the run stops; nothing is sent again
                print(f"{what}: {type(exc).__name__}: {pq.scrub(str(exc))}")
                return None
            timing[what + "Seconds"] = clock() - started
            receipt = pq.receipt_of(result)
            pq.write_new(files[what], receipt)
            print(f"{what}: {result!r} in {timing[what + 'Seconds']:.3f} s -> {files[what]}")
            return receipt

        iso = made["isolated"]
        receipts["isolated"] = send("isolated", job, service.ExtensionRoute(
            entry=iso["entry"], extension=iso["extension"], purpose=iso["purpose"], summary=iso["summary"],
            params=iso["params"]))
        result, envelope, _ = pq.job_result(receipts["isolated"]) if receipts["isolated"] else (None, {}, [])
        ok = bool(receipts["isolated"]) and (receipts["isolated"].get("outcome") or {}).get("ok") is True
        title = str(((result or {}).get("document") or {}).get("title") or "")
        ref = str(((envelope.get("document") or {}).get("documentRef")) or "")
        if ok and title:
            rd = requests(fixture, job, title)["read"]
            if observer is not None and ref:
                observed.append(pq.observe(observer, ref, f"{key}-o1", files["observed"][0]))
            elif observer is not None:
                print("SW-Agent named no documentRef for the part, so the read cannot be observed.")
            receipts["read"] = send("read", rd["job"], service.ExtensionRoute(
                entry=rd["entry"], extension=rd["extension"], purpose=rd["purpose"], summary=rd["summary"],
                effects="read-only", new_document=None, targets=rd["targets"], write_contract=None,
                recovery_policy=None))
            if observer is not None and ref:
                observed.append(pq.observe(observer, ref, f"{key}-o2", files["observed"][1]))
        else:
            print("The isolated change was not verified, so no read was sent; its in-gate record (if any) is in the "
                  "receipt's extensionResult.")
    finally:
        if observer is not None:
            observer.close()
        if transport is not None:
            transport.close()
        if before is not None:
            after = pq.measure_packages(packages)
    staged = None
    if before is not None and packages:
        staged = pq.staged_record(before, after or {}, summary, required=sorted(packages))
        pq.write_new(files["staged"], staged)
    pq.write_new(files["timing"], timing)
    production = [inputs.pop(k) for k in ("production_job", "production_build", "production_read")]
    data = evidence(fixture, job, receipts["isolated"], receipts["read"], *production, python=python, timings=timing,
                    read_observations=[o for o in observed if o is not None] or None, staged=staged, **inputs)
    path, m1_path = write_evidence(args.out, fixture, key, data)
    print(f"{fixture.name}: evidence written: {path}" + (f"; M1 C# evidence: {m1_path}" if m1_path else ""))
    _print(data)
    if receipts["isolated"] is not None:
        print(f"The edit's own calls are in SW-Agent's worker log only (script.progress, '{pq.EDIT_CALLS_PREFIX.strip()}'"
              f" with request key {key}): copy that line into a file and give it to `evidence --edit-log`.")
    return EXIT_OK if data["ok"] else EXIT_FAILED


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="isolated_edit.py", description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--fixtures-dir", default=pq.FIXTURES_DIR)
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("request", help="write the job and the two runExtensionJob requests; nothing is sent")
    r.add_argument("--fixture", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--request-key")
    r.add_argument("--read-target", help="the isolated change's part title, for the read request")

    def optional_inputs(q: argparse.ArgumentParser) -> None:
        q.add_argument("--production-job", help="a separate production part.build job of the same fixture, exactly as "
                                                "it was submitted")
        q.add_argument("--production-build", help="its part.build service receipt")
        q.add_argument("--production-build-full", help="the whole of that receipt when it was cut")
        q.add_argument("--production-read", help="a part.read service receipt of its part (any key; recorded as it is)")
        q.add_argument("--production-read-full", help="the whole of that receipt when it was cut")
        q.add_argument("--production-observations", nargs="+", metavar="OBS",
                       help="sw_query observeDocument observations of the production part before and after that read: "
                            "files in order (parts_qualification live --stage build's read.observe-1 and -2), or one "
                            "JSON list")
        q.add_argument("--python-reference", help="the fixture's Python reference evidence (m1-part-evidence)")

    e = sub.add_parser("evidence", help="judge the receipts offline and write both evidence files")
    e.add_argument("--fixture", required=True)
    e.add_argument("--job", required=True, help="the job the isolated change was sent (as request/live wrote it)")
    e.add_argument("--isolated", required=True, help="the isolated change's receipt")
    e.add_argument("--isolated-full", help="the whole of the isolated receipt when it was cut")
    e.add_argument("--read", help="the production part.read receipt after it")
    e.add_argument("--read-full", help="the whole of the read receipt when it was cut")
    e.add_argument("--read-observations", nargs="+", metavar="OBS",
                   help="the observations of the part just before and just after that read: files in order (live's "
                        ".read.observe-1 and -2), or one JSON list")
    e.add_argument("--staged", help="the staged record live wrote (<stem>.staged.json)")
    e.add_argument("--edit-log", help="SW-Agent worker-log lines holding the entry's edit-call line "
                                      f"('{pq.EDIT_CALLS_PREFIX.strip()} {{...}}'), copied from the worker's log after "
                                      "the run: on success they are in no receipt")
    e.add_argument("--out", required=True)
    optional_inputs(e)

    v = sub.add_parser("live", help="Windows: send the isolated change and the observed read through SW-Agent's "
                                    "service, as one caller under one grant")
    v.add_argument("--fixture", required=True)
    v.add_argument("--out", required=True)
    v.add_argument("--grant-file", required=True, help="where the coordinator writes the grant minted AFTER this "
                                                       "caller connected (read once, then deleted)")
    v.add_argument("--owner-token-file")
    where = v.add_mutually_exclusive_group()
    where.add_argument("--instance")
    where.add_argument("--pipe")
    v.add_argument("--request-key")
    v.add_argument("--wait", type=float, default=900.0)
    v.add_argument("--grant-wait", type=float, default=600.0)
    pq.live_args(v)
    optional_inputs(v)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    if args.command == "request":
        return main_request(args)
    if args.command == "evidence":
        return main_evidence(args)
    return run_live(args)


if __name__ == "__main__":
    sys.exit(main())
