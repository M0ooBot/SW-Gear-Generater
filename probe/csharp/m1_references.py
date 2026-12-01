r"""M1's published SOLIDWORKS 2024 and 2026 desktop references: the Python reference evidence of the nine M1 gear
fixtures on each edition, published as reproducible comparison inputs, and checked offline for validity and privacy. No
SolidWorks, no COM, no service: this reads files only.

    # once per edition, on the private records parts_qualification.py's ``reference`` command wrote (a folder of
    # evidence files, all from one SolidWorks revision; the set's edition is that revision's)
    python probe/csharp/m1_references.py export PRIVATE_FOLDER --out probe/results/csharp/m1/sw2024/reference
    python probe/csharp/m1_references.py export PRIVATE_FOLDER --out probe/results/csharp/m1/sw2026/reference

    # anywhere, offline: everything a folder holds is whole, valid, measured and holds nothing private
    python probe/csharp/m1_references.py verify                  # both published sets, each as its own edition
    python probe/csharp/m1_references.py verify --edition 2026   # one published set
    python probe/csharp/m1_references.py verify FOLDER           # a folder, as the edition its index names

    # the plain evidence files, for ``parts_qualification.py compare PYTHON_EVIDENCE CSHARP_EVIDENCE ...``
    python probe/csharp/m1_references.py extract [FOLDER | --edition 2024|2026] --out NEW_FOLDER   # default 2024

    # the README's tables, made from the index (verify requires every row of them in the README)
    python probe/csharp/m1_references.py table [FOLDER | --edition 2024|2026]                      # default 2024

The editions (``EDITIONS``)
---------------------------
* 2024: revision 32.5.0, ``SOLIDWORKS 2024``, published in ``probe/results/csharp/m1/sw2024/reference``.
* 2026: revision 34.0.0, ``SOLIDWORKS 2026``, published in ``probe/results/csharp/m1/sw2026/reference``.

Each set's ``index.json`` header is :func:`index_head` of its revision, and differs between the sets only in the year
of ``about`` and in ``solidworks``. The 2024 set was published, and independently checked, before 2026 was added.
Its bytes are unchanged, and ``export`` makes them again exactly.

What is published
-----------------
One ``<fixture>.json.gz`` per fixture: the evidence file exactly as ``parts_qualification.write_new`` writes it
(``gear-generator/m1-part-evidence`` version 1, side ``python-reference``), passed through ``parts_qualification.scrub``
once more, gzip-compressed at level 9 with no file name and a zero time stamp. Nothing in the evidence is dropped or
summarised: the equation texts and values, the whole feature tree and the top-level states, the sketches, the body
count and volume before and after the edit, the call log of every phase with each call's arguments, result and time,
and the timings. ``python -m gzip -d`` (or ``extract``) gives back the evidence file that ``parts_qualification.py
compare`` reads. A record is renamed to its fixture: the private file name holds the writer's process id, a clock
reading and a random suffix, none of which is published.

``index.json`` (``gear-generator/m1-reference-set`` version 1) lists each record with its fixture's spec and plan, the
edit and its outcome, the measurements in brief, the call counts and timings, and the sha256 and size of both the
compressed and the plain bytes. ``source.sha256`` is the private file's, and ``source.scrubChanged`` says whether the
scrub changed anything in it (false: the plain bytes published are the private file's bytes).

What ``verify`` holds every record to (and ``export`` refuses to publish without)
-------------------------------------------------------------------------------
* The evidence contract: ``parts_qualification.evidence_problems`` finds nothing (complete, schema, the build clean,
  every measurement read before and after the edit, the call log whole with no untraced member, the dimension preference
  left as it was, no document of anyone else's changed, nothing left open, SW-Agent idle throughout), with the
  fixture's own sketches.
* Provenance: written by ``parts_qualification.py``'s reference command (``m1-reference``), never imported from M0.
* The SolidWorks revision is the set's (32.5.0 for SOLIDWORKS 2024, 34.0.0 for SOLIDWORKS 2026): every record's, and
  the index header's. ``export`` refuses records that do not all carry one published revision.
* The fixture is the committed one: its job, trace and plan hashes, spec, expectations and op count are those of
  ``tests/fixtures/jobs/m1`` today (``parts_qualification.load_fixture``).
* Measured, not just present: every global the job expects reads within its tolerance in the trig the build measured;
  every sketch fully defined (status 3) before and after the edit; one body; no feature in error; the edit is the
  fixture's default (``edit_target``), it was put through ``Equation`` in the call log, the part rebuilt, the global
  read back as set, the volume changed, and the equation count stayed.
* Privacy: ``parts_qualification.privacy_problems`` finds nothing (paths, Windows SIDs, e-mail addresses, secrets), and
  :func:`privacy_problems` here finds no key naming a process, machine, user or session, no SW-Agent reference
  (``document:``, ``state:``, ``artifact:``), no user-profile folder, temp or application-data folder, or machine
  name, no ``path`` other than empty or ``<redacted>``, and no document title but the untitled part the run made
  (``PartN``, the same everywhere in the record, nothing open before and nothing left after).
* The folder: exactly ``index.json``, ``README.md`` and the indexed ``.json.gz`` files; every index entry is what the
  record says (made again from it); every hash and size matches; the README holds every row :func:`tables` makes.

Exit codes: 0 written or verified; 1 a record refused or a check failed (``export`` writes nothing then); 2 a wrong
command line or a folder that cannot be read or written.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.util
import io
import json
import os
import re
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))


def _load(name: str, file: str) -> Any:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


pq = _load("m1_parts_qualification", "parts_qualification.py")

SET_SCHEMA = "gear-generator/m1-reference-set"
SET_SCHEMA_VERSION = 1
RESULTS = os.path.join(REPO, "probe", "results", "csharp", "m1")

# The published sets, one per SolidWorks edition: the revision every record must carry, the edition's name in the
# index, the year its header names and the folder it is published in. A set's edition is its records' revision.
EDITIONS: Dict[str, Dict[str, str]] = {
    "2024": {"revision": "32.5.0", "edition": "SOLIDWORKS 2024", "year": "2024",
             "folder": os.path.join(RESULTS, "sw2024", "reference")},
    "2026": {"revision": "34.0.0", "edition": "SOLIDWORKS 2026", "year": "2026",
             "folder": os.path.join(RESULTS, "sw2026", "reference")},
}
BY_REVISION: Dict[str, Dict[str, str]] = {e["revision"]: e for e in EDITIONS.values()}
REVISION = EDITIONS["2024"]["revision"]            # the default where a revision is not given or found
EDITION = EDITIONS["2024"]["edition"]
DEFAULT_FOLDER = EDITIONS["2024"]["folder"]
INDEX, README = "index.json", "README.md"
SUFFIX = ".json.gz"
GZIP_LEVEL = 9
TOOL = "probe/csharp/parts_qualification.py"
EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2

# The M1 gear set (PLAN-MCP §5 M1's Demonstrable), in the fixtures index's order. The layout fixture is not a gear and
# has no Python reference of this kind.
FIXTURES = ("spur_involute", "spur_arcs", "spur_shifted", "helical", "herringbone_grooved", "ring_internal", "bevel",
            "crown", "printed_dflat")

# -- privacy, beyond parts_qualification.privacy_problems ------------------------------------------------------------

PRIVATE_KEYS = frozenset({
    "pid", "processid", "hostname", "host_name", "machine", "machinename", "computername", "username",
    "user", "userprofile", "account", "domain", "sid", "email", "documentref", "statetoken", "token", "grant",
    "ownertoken", "nonce", "sessionid", "sessionlabel", "session", "backupdir", "fullresultpath", "artifactref",
    "planhash", "jobhash", "password", "secret", "credential", "credentials", "cookie", "authorization", "auth",
})
_PRIVATE_TEXT = re.compile(
    r"(?i)(?:\bdocument:[0-9a-f]|\bstate:[0-9a-z]|\bartifact:[0-9a-z]|swagentdata|appdata|\busers[\\/]|"
    r"[\\/]temp[\\/]|\b(?:desktop|laptop)-[a-z0-9]{4,}\b|\bS-1-5-\d)")
_TITLE = re.compile(r"Part\d+")
TITLE_MEMBERS = ("GetTitle",)
PATH_MEMBERS = ("GetPathName",)


def privacy_problems(data: Any) -> List[str]:
    """Everything private left in one evidence record (JSON paths only, never the text found): what
    ``parts_qualification.privacy_problems`` finds, and the keys, references, folders, machine names and document
    titles this module also refuses."""
    out = list(pq.privacy_problems(data))

    def walk(v: Any, at: str) -> None:
        if isinstance(v, dict):
            for k, x in v.items():
                low = k.lower() if isinstance(k, str) else ""
                if low in PRIVATE_KEYS:
                    out.append(f"a key naming a process, machine, user, session or secret at {at}.{k}")
                if low == "path" and x not in ("", pq.compare.REDACTED):
                    out.append(f"a path that is neither empty nor redacted at {at}.{k}")
                if isinstance(k, str) and _PRIVATE_TEXT.search(k):
                    out.append(f"a private-looking key at {at}")
                walk(x, f"{at}.{k}")
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, f"{at}[{i}]")
        elif isinstance(v, str) and _PRIVATE_TEXT.search(v):
            out.append(f"a private-looking string at {at}")
    walk(data, "$")

    if not isinstance(data, dict):
        return out
    title = (data.get("document") or {}).get("title") if isinstance(data.get("document"), dict) else None
    if not isinstance(title, str) or not _TITLE.fullmatch(title):
        out.append("document.title is not an untitled part the run made (PartN)")
    host = data.get("host") if isinstance(data.get("host"), dict) else {}
    if host.get("openDocumentsBefore") != 0 or host.get("openDocumentsAfter") != 0 or host.get("changes") != []:
        out.append("host: a document other than the run's own was open, or a change to one is recorded")
    if data.get("leftOpen") != []:
        out.append("leftOpen names documents")
    phases = ((data.get("callLog") or {}).get("phases") or {}) if isinstance(data.get("callLog"), dict) else {}
    for phase, entries in phases.items() if isinstance(phases, dict) else ():
        for i, e in enumerate(entries if isinstance(entries, list) else []):
            if not isinstance(e, dict):
                continue
            if e.get("member") in TITLE_MEMBERS and e.get("error") is None and e.get("result") != title:
                out.append(f"callLog.phases.{phase}[{i}] reads a document title other than the run's part")
            if e.get("member") in PATH_MEMBERS and e.get("error") is None and e.get("result") != "":
                out.append(f"callLog.phases.{phase}[{i}] reads a document path")
    return out


# -- validity --------------------------------------------------------------------------------------------------------


def _fixture(name: str, folder: str) -> Any:
    return pq.load_fixture(name, folder)


def _equation(rows: Sequence[Dict[str, Any]], name: str) -> Optional[Dict[str, Any]]:
    for row in rows or ():
        try:
            left, _ = pq.split_equation(row["text"])
        except (ValueError, KeyError, TypeError):
            continue
        if left == name:
            return row
    return None


def record_problems(data: Any, fixture: Any, revision: str = REVISION) -> List[str]:
    """Why ``data`` is not a whole, genuine, measured and private Python reference of ``fixture`` on ``revision``."""
    if not isinstance(data, dict):
        return ["the record is not a JSON object"]
    p: List[str] = [f"evidence: {x}" for x in pq.evidence_problems(data, pq.PYTHON, fixture.sketches)]

    def need(ok: bool, what: str) -> None:
        if not ok:
            p.append(what)

    need((data.get("provenance") or {}).get("kind") == pq.PROVENANCE_M1 and "importedBy" not in data,
         "the record was not written by parts_qualification.py's reference command (m1-reference)")
    need((data.get("tool") or {}).get("name") == TOOL, f"the record's tool is not {TOOL}")
    need((data.get("solidworks") or {}).get("revision") == revision, f"the SolidWorks revision is not {revision}")
    summary = fixture.summary()
    fx = data.get("fixture") if isinstance(data.get("fixture"), dict) else {}
    for key in ("name", "jobSha256", "traceSha256", "planSha256"):
        need(fx.get(key) == summary[key], f"fixture.{key} is not the committed fixture's")
    need(data.get("plan") == fixture.plan_record(), "the plan is not the committed fixture's (kind, recipe, ops, sha256)")
    need(data.get("spec") == fixture.spec_data, "the spec is not the committed fixture's")
    need(data.get("expect") == fixture.expect, "the expected globals are not the committed fixture's")

    build = data.get("build") if isinstance(data.get("build"), dict) else {}
    base = ((data.get("baseline") or {}).get("measurements") or {}) if isinstance(data.get("baseline"), dict) else {}
    edit = data.get("edit") if isinstance(data.get("edit"), dict) else {}
    after = edit.get("measurements") if isinstance(edit.get("measurements"), dict) else {}
    expect = data.get("expect") if isinstance(data.get("expect"), dict) else {}
    trig = build.get("trig")
    wanted = expect.get(trig) if isinstance(expect.get(trig), dict) else {}
    tolerance = expect.get("valueTolerance", pq.VALUE_TOLERANCE)
    need(bool(wanted), "no expected globals for the trig the build measured")
    for name, value in wanted.items():
        got = pq.value_of(base.get("equations"), name)
        need(got is not None and pq._close(got, float(value), tolerance),  # noqa: SLF001
             f"the global {name!r} did not read as the job expects after the build")
    for where, m in (("after the build", base), ("after the edit", after)):
        sketches = m.get("sketches") or []
        need([s.get("name") for s in sketches] == fixture.sketches and
             all(s.get("status") == pq.FULLY_DEFINED for s in sketches),
             f"{where}: not every planned sketch is fully defined")
        need(m.get("bodies") == 1, f"{where}: the part is not one body")
        need(m.get("featureErrors") == [], f"{where}: a feature is in error")
        need(pq._number(m.get("volumeMm3")) and m.get("volumeMm3") > 0, f"{where}: no volume")  # noqa: SLF001

    try:
        target = pq.edit_target(fixture)
    except pq.FixtureError as exc:
        target = None
        p.append(str(exc))
    if target is not None:
        need([edit.get(k) for k in ("global", "from", "to")] == [target[k] for k in ("global", "from", "to")],
             "the edit is not the fixture's default edit")
        need(edit.get("made") is True and edit.get("rebuilt") is True, "the edit was not made and rebuilt")
        need(pq._number(edit.get("valueRead")) and float(edit["valueRead"]) == float(target["to"]),  # noqa: SLF001
             "the edited global did not read back as set")
        row = _equation(after.get("equations") or [], target["global"])
        need(row is not None and row.get("text") == f'"{target["global"]}"= {target["to"]}',
             "the edited global's equation text after the edit is not the one set")
        puts = [e for e in ((data.get("callLog") or {}).get("phases") or {}).get("edit") or []
                if isinstance(e, dict) and e.get("op") == "put" and e.get("member") == "Equation"]
        need(any(e.get("args") == [f'"{target["global"]}"= {target["to"]}'] and e.get("error") is None for e in puts),
             "the call log does not hold the edit's put of the equation")
    need(len(base.get("equations") or []) == len(after.get("equations") or []) > 0,
         "the equation count changed with the edit")
    need(pq._number(base.get("volumeMm3")) and pq._number(after.get("volumeMm3"))  # noqa: SLF001
         and base.get("volumeMm3") != after.get("volumeMm3"), "the volume did not change with the edit")
    p.extend(f"privacy: {x}" for x in privacy_problems(data))
    return p


# -- the index -------------------------------------------------------------------------------------------------------


def _fixtures_meta(folder: str) -> Dict[str, Dict[str, Any]]:
    data, _ = pq.load_file(os.path.join(folder, "index.json"))
    return {f["name"]: f for f in data.get("fixtures") or [] if isinstance(f, dict)}


def _brief(m: Dict[str, Any]) -> Dict[str, Any]:
    return {"equations": len(m["equations"]), "features": len(m["features"]),
            "topLevelFeatures": len(m["featureStates"]),
            "sketches": [[s["name"], s["status"]] for s in m["sketches"]],
            "bodies": m["bodies"], "volumeMm3": m["volumeMm3"], "featureErrors": len(m["featureErrors"]),
            "saveFlag": m["saveFlag"]}


def entry_for(data: Dict[str, Any], about: str) -> Dict[str, Any]:
    """The index's entry for one record, made from the record alone (``file`` and ``source`` are added by export)."""
    base, edit = data["baseline"]["measurements"], data["edit"]
    after = edit["measurements"]
    changed = sum(1 for a, b in zip(base["equations"], after["equations"]) if a != b)
    return {
        "fixture": data["fixture"]["name"], "about": about,
        "spec": {k: v for k, v in (data["spec"].get("gear") or {}).items() if v != ""},
        "plan": dict(data["plan"]),
        "fixtureHashes": {"jobSha256": data["fixture"]["jobSha256"], "traceSha256": data["fixture"]["traceSha256"]},
        "document": {"title": data["document"]["title"], "saved": data["document"]["saved"],
                     "closedAfter": data["document"]["closedAfter"]},
        "build": {"ok": data["build"]["ok"], "rebuilt": data["build"]["rebuilt"], "trig": data["build"]["trig"],
                  "doneCount": data["build"]["doneCount"], "keptFeatures": len(data["build"]["features"]),
                  "linkedDimensions": len(data["build"]["dimensions"])},
        "baseline": _brief(base),
        "edit": {"global": edit["global"], "from": edit["from"], "to": edit["to"], "method": edit["method"],
                 "made": edit["made"], "rebuilt": edit["rebuilt"], "valueRead": edit["valueRead"],
                 "equationsChanged": changed, "after": _brief(after)},
        "callLog": {k: len(v) for k, v in data["callLog"]["phases"].items()},
        "timings": dict(data["timings"]),
        "preference": data["preference"]["inputDimValOnCreate"],
        "recorded": {"createdAt": data["createdAt"], "gearGenerator": data["tool"]["gearGenerator"],
                     "headAtWrite": data["tool"]["commit"]},
    }


def _text(data: Dict[str, Any]) -> bytes:
    """The evidence as parts_qualification.write_new writes it."""
    return (json.dumps(pq.scrub(data), indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def _gzip(raw: bytes) -> bytes:
    buffer = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", compresslevel=GZIP_LEVEL, fileobj=buffer, mtime=0) as handle:
        handle.write(raw)
    return buffer.getvalue()


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def edition_of(revision: str) -> Dict[str, str]:
    """The published edition whose records carry ``revision``; ValueError for one no set is published for."""
    if revision not in BY_REVISION:
        raise ValueError(f"no reference set is published for SolidWorks revision {revision!r}")
    return BY_REVISION[revision]


def index_head(revision: str = REVISION) -> Dict[str, Any]:
    edition = edition_of(revision)
    return {
        "schema": SET_SCHEMA, "schemaVersion": SET_SCHEMA_VERSION,
        "about": f"The Python desktop path's reference builds of the nine M1 gear fixtures on SolidWorks "
                 f"{edition['year']}, each measured after the build and after its tooth-count edit, published whole "
                 f"as comparison inputs for the C# library's builds of the same jobs (PLAN-MCP §2.7 guards 1 and 4).",
        "solidworks": {"revision": edition["revision"], "edition": edition["edition"]},
        "evidence": {"schema": pq.EVIDENCE_SCHEMA, "schemaVersion": pq.SCHEMA_VERSION, "side": pq.PYTHON,
                     "writer": TOOL + " reference"},
        "fixturesFolder": "tests/fixtures/jobs/m1",
        "encoding": {"compression": "gzip", "level": GZIP_LEVEL, "mtime": 0, "fileName": "",
                     "text": "UTF-8 JSON, indent 2, non-ASCII kept, newline at the end (parts_qualification.write_new)"},
        "verify": "python probe/csharp/m1_references.py verify",
    }


# -- export, verify, extract -----------------------------------------------------------------------------------------


def _records(folder: str) -> List[Tuple[str, Any, bytes]]:
    out = []
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(folder, name)
        with open(path, "rb") as handle:
            raw = handle.read()
        data = pq.loads(raw.decode("utf-8-sig"))
        if isinstance(data, dict) and data.get("schema") == pq.EVIDENCE_SCHEMA:
            out.append((name, data, raw))
    return out


def build_set(records: Sequence[Tuple[str, Any, bytes]], fixtures_folder: str = pq.FIXTURES_DIR,
              revision: str = REVISION) -> Tuple[Dict[str, Any], Dict[str, bytes], List[str]]:
    """The index and the compressed files for ``records`` ((label, data, raw bytes) each), and every reason not to
    publish them. Labels are only used in the reasons; they are never published."""
    problems: List[str] = []
    meta = _fixtures_meta(fixtures_folder)
    by_name: Dict[str, Tuple[str, Any, bytes]] = {}
    for label, data, raw in records:
        name = (data.get("fixture") or {}).get("name") if isinstance(data, dict) else None
        if name not in FIXTURES:
            problems.append(f"record {len(by_name) + 1}: fixture {name!r} is not one of the nine M1 gear fixtures")
            continue
        if name in by_name:
            problems.append(f"{name}: more than one record")
            continue
        by_name[name] = (label, data, raw)
    for name in FIXTURES:
        if name not in by_name:
            problems.append(f"{name}: no record")
    entries, files = [], {}
    for name in FIXTURES:
        if name not in by_name:
            continue
        _, data, raw = by_name[name]
        clean = pq.scrub(data)
        problems.extend(f"{name}: {x}" for x in record_problems(clean, _fixture(name, fixtures_folder), revision))
        text = _text(clean)
        packed = _gzip(text)
        entry = entry_for(clean, (meta.get(name) or {}).get("about", ""))
        entry["file"] = {"name": name + SUFFIX, "bytes": len(packed), "sha256": _sha(packed),
                         "json": {"bytes": len(text), "sha256": _sha(text)}}
        entry["source"] = {"sha256": _sha(raw), "scrubChanged": text != raw}
        entries.append(entry)
        files[name + SUFFIX] = packed
    index = dict(index_head(revision), references=entries)
    problems.extend(f"index: {x}" for x in privacy_problems_of_index(index))
    return index, files, problems


def privacy_problems_of_index(index: Any) -> List[str]:
    out = list(pq.privacy_problems(index))

    def walk(v: Any, at: str) -> None:
        if isinstance(v, dict):
            for k, x in v.items():
                if isinstance(k, str) and k.lower() in PRIVATE_KEYS:
                    out.append(f"a private key at {at}.{k}")
                walk(x, f"{at}.{k}")
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, f"{at}[{i}]")
        elif isinstance(v, str) and _PRIVATE_TEXT.search(v):
            out.append(f"a private-looking string at {at}")
    walk(index, "$")
    return out


def dumps_index(index: Dict[str, Any]) -> bytes:
    return (json.dumps(index, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def tables(index: Dict[str, Any]) -> List[str]:
    """The README's two tables, one row per line: the fixtures' specs, and what was measured and edited."""
    spec_rows = ["| Fixture | Kind | Spec | Plan ops | Plan sha256 | Part |", "|---|---|---|---:|---|---|"]
    keys = ("module", "teeth", "pressure_angle", "face_width", "bore", "profile_shift", "helix_angle", "hand", "groove",
            "teeth_side", "shaft_angle", "mate_teeth", "process", "nozzle", "drive", "flat", "recipe")
    short = {"module": "m", "teeth": "z", "pressure_angle": "α", "face_width": "b", "bore": "bore",
             "profile_shift": "x", "helix_angle": "β", "hand": "hand", "groove": "groove", "teeth_side": "teeth",
             "shaft_angle": "Σ", "mate_teeth": "mate z", "process": "process", "nozzle": "nozzle", "drive": "drive",
             "flat": "flat", "recipe": "recipe"}
    outcome_rows = ["| Fixture | Equations | Tree / top level | Sketches (status 3) | Volume after build (mm³) "
                    "| Edit | Read back | Equations changed | Volume after edit (mm³) | Build calls | Build s |",
                    "|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|"]
    for e in index["references"]:
        s = e["spec"]
        shown = []
        for k in keys:
            if k not in s or k == "kind":
                continue
            v = s[k]
            if k == "profile_shift" and v == "0":
                continue
            if k == "hand" and "helix_angle" not in s:
                continue
            if k == "teeth_side" and v == "external":
                continue
            if k in ("shaft_angle",) and s.get("kind") != "bevel":
                continue
            shown.append(f"{short[k]} {v}")
        spec_rows.append(f"| `{e['fixture']}` | {s.get('kind', '')} | {', '.join(shown)} | {e['plan']['opCount']} | "
                         f"`{e['plan']['sha256'][:12]}…` | {e['document']['title']} |")
        b, ed = e["baseline"], e["edit"]
        a = ed["after"]
        outcome_rows.append(
            f"| `{e['fixture']}` | {b['equations']} | {b['features']} / {b['topLevelFeatures']} | "
            f"{sum(1 for _, st in b['sketches'] if st == 3)} of {len(b['sketches'])} → "
            f"{sum(1 for _, st in a['sketches'] if st == 3)} of {len(a['sketches'])} | {b['volumeMm3']!r} | "
            f"{ed['global']} {ed['from']} → {ed['to']} | {ed['valueRead']!r} | {ed['equationsChanged']} | "
            f"{a['volumeMm3']!r} | {e['callLog']['build']} | {e['timings']['buildSeconds']:.3f} |")
    return spec_rows + [""] + outcome_rows


def verify(folder: str, fixtures_folder: str = pq.FIXTURES_DIR, revision: Optional[str] = None) -> List[str]:
    """Every reason the published folder is not what export would make of genuine, whole, private records.

    ``revision`` is the edition the folder must be (each published folder is verified against its own); left out, it
    is the one the index names, which must be a published edition, and every record and the header must then agree."""
    problems: List[str] = []
    try:
        index_raw = open(os.path.join(folder, INDEX), "rb").read()
        index = pq.loads(index_raw.decode("utf-8"))
    except (OSError, ValueError) as exc:
        return [f"{INDEX} cannot be read: {type(exc).__name__}"]
    if not isinstance(index, dict) or index.get("schema") != SET_SCHEMA or index.get("schemaVersion") != \
            SET_SCHEMA_VERSION:
        return [f"{INDEX} is not {SET_SCHEMA} version {SET_SCHEMA_VERSION}"]
    if revision is None:
        revision = (index.get("solidworks") or {}).get("revision") if isinstance(index.get("solidworks"), dict) \
            else None
    if revision not in BY_REVISION:
        return [f"{INDEX} names no SolidWorks revision a reference set is published for "
                f"({', '.join(sorted(BY_REVISION))})"]
    entries = index.get("references") if isinstance(index.get("references"), list) else []
    names = [e.get("fixture") for e in entries if isinstance(e, dict)]
    if names != list(FIXTURES):
        problems.append(f"{INDEX} does not list the nine M1 gear fixtures in order")
    expected_files = {INDEX, README} | {f"{n}{SUFFIX}" for n in FIXTURES}
    present = set(os.listdir(folder))
    for extra in sorted(present - expected_files):
        problems.append(f"the folder holds a file the index does not account for: {extra}")
    for missing in sorted(expected_files - present):
        problems.append(f"the folder is missing {missing}")
    records = []
    for e in entries:
        if not isinstance(e, dict) or e.get("fixture") not in FIXTURES:
            continue
        name = e["fixture"]
        file = e.get("file") or {}
        path = os.path.join(folder, f"{name}{SUFFIX}")
        if file.get("name") != f"{name}{SUFFIX}" or not os.path.isfile(path):
            problems.append(f"{name}: its compressed file is not {name}{SUFFIX}")
            continue
        packed = open(path, "rb").read()
        if _sha(packed) != file.get("sha256") or len(packed) != file.get("bytes"):
            problems.append(f"{name}: the compressed file's sha256 or size is not the index's")
        try:
            raw = gzip.decompress(packed)
        except (OSError, EOFError) as exc:
            problems.append(f"{name}: the file does not decompress ({type(exc).__name__})")
            continue
        if _sha(raw) != (file.get("json") or {}).get("sha256") or len(raw) != (file.get("json") or {}).get("bytes"):
            problems.append(f"{name}: the evidence's sha256 or size is not the index's")
        if (e.get("source") or {}).get("scrubChanged") is False and (e.get("source") or {}).get("sha256") != _sha(raw):
            problems.append(f"{name}: the source is said to be published unchanged, but its sha256 differs")
        try:
            data = pq.loads(raw.decode("utf-8"))
        except ValueError as exc:
            problems.append(f"{name}: the evidence is not strict JSON ({exc})")
            continue
        if raw != _text(data):
            problems.append(f"{name}: the evidence is not in write_new's form or is not scrubbed")
        records.append((name, data, raw))
    # Everything export would make of these records, and the same reasons it would refuse them.
    again, files, refused = build_set(records, fixtures_folder, revision)
    problems.extend(refused)
    for mine, theirs in zip(again["references"], entries):
        name = mine["fixture"]
        for key in [k for k in mine if k not in ("file", "source")]:
            if theirs.get(key) != mine[key]:
                problems.append(f"{name}: index entry {key!r} is not what the record says")
        if theirs.get("file", {}).get("json") != mine["file"]["json"]:
            problems.append(f"{name}: index entry 'file.json' is not the evidence's")
    head = {k: v for k, v in index.items() if k != "references"}
    if head != index_head(revision):
        problems.append(f"{INDEX}'s header is not this module's")
    problems.extend(f"index: {x}" for x in privacy_problems_of_index(index))
    try:
        readme = open(os.path.join(folder, README), encoding="utf-8").read()
    except OSError:
        readme = ""
    for row in tables(index):
        if row and row not in readme.splitlines():
            problems.append(f"{README} lacks the table row: {row[:60]}…")
    problems.extend(f"{README}: {x}" for x in privacy_problems_of_index({"readme": readme}))
    return problems


def records_revision(records: Sequence[Tuple[str, Any, bytes]]) -> Tuple[Optional[str], List[str]]:
    """The one published SolidWorks revision every record carries, or the reason there is none."""
    found = sorted({str((d.get("solidworks") or {}).get("revision")) if isinstance(d, dict) and
                    isinstance(d.get("solidworks"), dict) else "None" for _, d, _ in records})
    if len(found) != 1:
        return None, [f"the records do not all carry one SolidWorks revision ({', '.join(found) or 'no records'})"]
    if found[0] not in BY_REVISION:
        return None, [f"no reference set is published for SolidWorks revision {found[0]!r} "
                      f"({', '.join(sorted(BY_REVISION))})"]
    return found[0], []


def export(source: str, out: str, fixtures_folder: str = pq.FIXTURES_DIR,
           revision: Optional[str] = None) -> List[str]:
    """Publish the records in ``source`` into ``out``: the compressed records and the index, each a new file. Writes
    nothing when any record is refused. The set's edition is ``revision`` if given, else the one all records carry."""
    records = _records(source)
    if revision is None:
        revision, problems = records_revision(records)
        if problems:
            return problems
    elif revision not in BY_REVISION:
        return [f"no reference set is published for SolidWorks revision {revision!r}"]
    index, files, problems = build_set(records, fixtures_folder, revision)
    if problems:
        return problems
    os.makedirs(out, exist_ok=True)
    taken = [n for n in list(files) + [INDEX] if os.path.exists(os.path.join(out, n))]
    if taken:
        return [f"{n} exists in the output folder; nothing is written over" for n in taken]
    for name, packed in files.items():
        with open(os.path.join(out, name), "xb") as handle:
            handle.write(packed)
    with open(os.path.join(out, INDEX), "xb") as handle:
        handle.write(dumps_index(index))
    return []


def extract(folder: str, out: str) -> List[str]:
    """Each published record as its plain evidence file ``<fixture>.json`` in ``out`` (new files only), checked
    against the index."""
    index, _ = pq.load_file(os.path.join(folder, INDEX))
    os.makedirs(out, exist_ok=True)
    problems = []
    for e in index["references"]:
        raw = gzip.decompress(open(os.path.join(folder, e["file"]["name"]), "rb").read())
        if _sha(raw) != e["file"]["json"]["sha256"]:
            problems.append(f"{e['fixture']}: the evidence's sha256 is not the index's; not extracted")
            continue
        with open(os.path.join(out, e["fixture"] + ".json"), "xb") as handle:
            handle.write(raw)
    return problems


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    editions = sorted(EDITIONS)
    e = sub.add_parser("export", help="publish the private records")
    e.add_argument("source")
    e.add_argument("--out", required=True)
    e.add_argument("--edition", choices=editions, help="the set's edition (default: the one the records carry)")
    v = sub.add_parser("verify", help="check a published folder (default: every published set)")
    v.add_argument("folder", nargs="?")
    v.add_argument("--edition", choices=editions,
                   help="the edition the folder must be (default: the published folder of each edition, or the "
                        "edition a given folder's index names)")
    t = sub.add_parser("table")
    t.add_argument("folder", nargs="?")
    t.add_argument("--edition", choices=editions, default="2024", help="whose published folder (default 2024)")
    x = sub.add_parser("extract", help="write the plain evidence files")
    x.add_argument("folder", nargs="?")
    x.add_argument("--edition", choices=editions, default="2024", help="whose published folder (default 2024)")
    x.add_argument("--out", required=True)
    return p


def _verify_command(folder: Optional[str], edition: Optional[str]) -> List[str]:
    if folder is not None:
        return verify(folder, revision=EDITIONS[edition]["revision"] if edition else None)
    problems = []
    for year in [edition] if edition else sorted(EDITIONS):
        found = verify(EDITIONS[year]["folder"], revision=EDITIONS[year]["revision"])
        problems.extend(f"{year}: {x}" for x in found)
        if not found:
            print(f"verify {year}: ok")
    return problems


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        args = parser().parse_args(argv)
    except SystemExit as exc:
        return EXIT_USAGE if exc.code else EXIT_OK
    try:
        if args.command == "export":
            problems = export(args.source, args.out,
                              revision=EDITIONS[args.edition]["revision"] if args.edition else None)
        elif args.command == "verify":
            problems = _verify_command(args.folder, args.edition)
        elif args.command == "extract":
            problems = extract(args.folder or EDITIONS[args.edition]["folder"], args.out)
        else:
            index, _ = pq.load_file(os.path.join(args.folder or EDITIONS[args.edition]["folder"], INDEX))
            print("\n".join(tables(index)))
            return EXIT_OK
    except (OSError, ValueError, KeyError, pq.FixtureError) as exc:
        print(f"refused: {type(exc).__name__}: {pq.compare.redact(str(exc))}", file=sys.stderr)
        return EXIT_USAGE
    for problem in problems:
        print(f"  {pq.compare.redact(problem)}")
    if problems:
        print(f"{args.command}: {len(problems)} problem(s)")
        return EXIT_FAILED
    print(f"{args.command}: ok")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
