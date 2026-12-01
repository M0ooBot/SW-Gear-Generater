# M1 formal case on SOLIDWORKS 2026: `spur_involute`, 25 → 40 teeth, audited

This page and [`spur_involute.json`](spur_involute.json) were made by an
independent offline audit of the private canonical records. The tool was
[`probe/csharp/m1_verified_cases.py`](../../../../../probe/csharp/m1_verified_cases.py), and no CAD operation was
made. The audit sent nothing to SolidWorks or SW-Agent.

## What this shows, and what it does not

For one fixture on one SolidWorks, the C# library's build and the Python desktop path's build of the same committed job
agree. They agree after the build and again after each side set "No. of Teeth" from 25 to 40 and rebuilt. The
historical judge returned `equivalent` with 27 of 27 measurement checks passing. The current judge returns
`incomplete-evidence` with the same 27 measurement checks passing. It requires stronger staged-package evidence and
per-record session proof. Guard 1's strict pass explains both C# build logs call for call. All 23 of the historical
audit's own checks passed.

It does **not** show:
- the other eight M1 fixtures
- SOLIDWORKS 2024
- an edit made by hand or through SW-Agent's live-edit route
- the read and edit phases' calls diffed
- a teardown

**Cleanup was refused, and teardown is not shown.** SW-Agent refused the one cleanup asked for (of the production part)
at its independent native-backup stage, before the act was dispatched. No cleanup was asked for the isolated part. Both
builds reported their part `open, unsaved`, and nothing in these records shows either part closed.

## The case

| | |
|---|---|
| Fixture | `spur_involute`: spur, recipe A (true involute), m 1.5, z 25, α 20°, face 10 mm, bore 10 mm |
| Plan | 82 ops, sha256 `2cbcfda72d40…`; job `572ecf82278e…` (canonical), trace `38cb0c1feb52…` (bytes) |
| SolidWorks | revision 34.0.0. The release, 2026 SP0, is named only by SW-Agent's cleanup diagnostic. |
| Edit | `"No. of Teeth"` 25 → 40, read back as 40.0 on both sides |

Three runs, each named by role:

1. **Python reference** (`<python part>`). The canonical [reference](../reference/spur_involute.json.gz) has plain SHA-256 `1e4de728e9e5…`.
   `swbuild.build` on `swcom.Session` built the part with the call log on. The edit used
   `Session.set_global_variable` (put `Equation(i)`) and `Session.rebuild`.
2. **Production C#** (`<production part>`). Extension `gear-generator` 0.4.0 `part.build` (development copy) on
   SW-Agent's `isolated-part-creation` route, recorded `verified`, with bystanders preserved and no native save. A
   separate production `part.read` followed it, observed before and after.
3. **Isolated in-gate C#** (`<isolated part>`). This is the development-only extension `gear-generator-isoedit` entry
   `qualification.isolated-edit`. In **one** isolated change it ran the unchanged production `part.build` entry, then
   set the global with an `EquationMgr` `Equation(i)` indexed put, read it back and ran `ForceRebuild3(false)`. SW-Agent
   recorded the change `verified`. A separate production `part.read` of that part followed, observed before and after.

The C# side of the comparison is run 3. Its baseline is the production entry's own read inside the change. No read or
observation of the isolated part before its edit exists, because it was made and edited in one change. Run 2
corroborates that baseline: its build's own read, its independent read and run 3's build read agree.

## As measured: exact values

The exact values are the JSON numbers, shortest round-trip form. The **rounded display** row is how the comparison's
own sentences print them: volumes to six decimals, the relative difference to four significant figures.

| | Python | C# | Relative | Apart |
|---|---|---|---:|---:|
| Volume after the build (mm³) | 9717.124998915508 | 9717.124998915508 | 0.0 | bit-identical |
| Volume after the edit (mm³) | 26643.138525674694 | 26643.13852567469 | 1.3654467935847612e-16 | 1 ulp |
| *Rounded display, build* | *9717.124999* | *9717.124999* | *0.000e+00* | |
| *Rounded display, edit* | *26643.138526* | *26643.138526* | *1.365e-16* | |

The two volumes after the edit are **not** the same double. They are one unit in the last place apart, well inside the
1e-6 relative tolerance (PLAN-MCP §2.7 guard 4). The rounded display hides that, and the exact values above show it.

On both sides, after the build and again after the edit:
- 30 equations: texts equal in order, and all 30 values bit-identical
- 34 features, names and types in order; 25 top-level features, with names, types and error codes in order
- 3 sketches, each fully defined (status 3)
- 1 body, and no feature in error
- the save flag `true`

The C# reads report a rebuild status of 0. The Python reference does not measure that status. Every one of the 24
globals read lies within 4.440892098500626e-16 relative of the job's expected value on both sides (tolerance 1e-6,
trig measured as degrees). On each C# build, `swInputDimValOnCreate` read `true` before, `false` inside the granted
scope and `true` after. Python read `true` before and after.

**Audit finding: the feature-state warning flag.** The two ports report the flag differently. Python records
`warning: true` for all 25 top-level features, and C# records `false`. SolidWorks returned `false` to Python as well:
the Python log's by-reference out of all 25 `GetErrorCode2` calls is `false`, in both read phases.
`swcom._error_code` (`src/gear_generator/swcom.py:1354`) reports `true` whenever the code is 0.
`GearSolidWorks.Read.cs:84-95` keeps SolidWorks' flag. `parts_qualification` compares top-level features on name, type
and code only, so the flag is outside its verdict. With every code 0 it changes nothing here, but the two ports'
`FeatureState.warning` do not mean the same thing.

## Guard 1, strict (PLAN-MCP §2.7)

The historical `m1_calllog.compare_case` ran unchanged over each C# build log against the reference's build phase. It
diffs exactly (argument tolerance 0), then makes a strict pass that allows only the normalisations
[`call-differences-34-3fcfb341.json`](../../archive/call-differences-34-3fcfb341.json) declares. That file has sha256 `3fcfb3413df9…`, 7 rules
and 1 named fault (helical's, not in scope here).

| C# log | Python build calls | C# build calls | Aligned | Explained by rule | Unexplained | Strict differences | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| isolated change | 2111 | 2109 | 2104 | 7 | 0 | 0 | explained |
| production change | 2111 | 2109 | 2104 | 7 | 0 | 0 | explained |

The script takes M0-format inputs, so an adapter was needed. The reference is relabelled `gear-generator/m0-evidence`
(the fields read are the same). Each receipt's `outcome.result` becomes a `full.json` beside its submitted `job.json`.
Nothing else changes.

In each run, every one of the seven rules (`gate-template`, `gate-new-part`, the three `dimension-dialog-*` rules,
`batch-on`, `batch-off`) found exactly its one call in its declared phase, with the result the rule gives. No aligned
pair crosses a phase, and neither side's log carries an error.

| Phase | open | document | trig | ops | rebuild | verify |
|---|---|---|---|---|---|---|
| Python / C# / aligned | 4 / 1 / 0 | 6 / 6 / 6 | 5 / 5 / 5 | 1794 / 1796 / 1792 | 2 / 2 / 2 | 300 / 299 / 299 |

What the strict pass allowed, per run:
- 884 object pairs (Python `CDispatch` against C# `com`)
- 26 `Select4` argument-1 typed `VT_DISPATCH` nulls
- 16 `Get6` by-reference `VT_BSTR`/`VT_BOOL` arguments (4 each at positions 2–5)

It also **counted** 117 Python doubles with integral values against C# integers (see the limits). At M0's 1e-12
tolerance, nothing more is normalised and nothing is hidden. The two C# build logs are the same, entry for entry, once
the document title and the per-call milliseconds are set aside.

## Per-operation counts

- **Plan ops by kind (82):**
  - AddGlobal 24, Relation 20, LinkDimension 6, CustomProperty 4, Dimension 4
  - Arc 3, CloseSketch 3, Line 3, OpenSketch 3
  - Circle 2, Cut 2, EquationCurve 2
  - Axis 1, CircularPattern 1, Extrude 1, ManualStep 1, NewPart 1, Rebuild 1
- **Build phase, by (op, member):** 70 kinds, and every difference in count is a rule's entry. Python's seven are
  `GetDocumentTemplate` 1, `NewDocument` 1, `GetUserPreferenceToggle` 1, `SetUserPreferenceToggle` 2 and put
  `CommandInProgress` 2. The C# side's five are kit `ctx.Document`, `Kit.Prefs.With`, `Kit.Prefs.With end`,
  `Kit.Batch` and `Kit.Batch end`. 2111 − 7 = 2104 = 2109 − 5. The full tables are in the JSON (`perOperation`).
- **Counted, not diffed:**

  | Phase | Python | C# |
  |---|---:|---:|
  | Read after the build | 543 | 610 |
  | Edit | 7 | not logged (the in-gate edit's calls are in no call log) |
  | Read after the edit | 543 | 617 |

  The C# read after the edit is the separate production `part.read`.

## Signed zeros

None. All 20 canonical files were read again with every integer token `-0` kept apart from `0`, because .NET writes
-0.0 as `-0` and a plain JSON reader turns that into `0`. No `-0.0` or `-0` occurs in any of them, on either side.
That covers the Python reference with all four phases, both build receipts with their call and read logs, both read
receipts, every observation, the C# and isolated-edit evidence, and the comparison. The strict pass therefore had no
signed zero to judge. Unlike the historical helical run, nothing is open on that count here.

## Observations around each read

| Read | Observations | Stamp matched the change | Save flag | Configuration | Same document and state token | Job-id order |
|---|---:|---|---|---|---|---|
| Production `part.read` | 2 | yes | dirty | Default | yes | before < read < after |
| Isolated `part.read` (after the edit) | 2 | yes | dirty | Default | yes | before < read < after |

Each observation was a read-only `sw_query`. The corroboration record included an identical copy of the production pair.

## Staged packages

| Package | File | sha256 |
|---|---|---|
| `gear-generator` 0.4.0 (`part.build`, `part.read`) | `extension.json` | `347385dce5b93d6106c03c1e0575770b5f54daea955aa8e14deb4af8d4af0515` |
| | `worker/GearGenerator.Worker.dll` | `c46ad13d22973fdc76b10b6236ec6a5698acc0f689effd9ab6145c0fac1abf44` |
| | `worker/GearGenerator.Jobs.dll` | `6941e75106e6a533ec0796c2459e44ceec86b044dd33d19c90e27f061b14fb78` |
| `gear-generator-isoedit` 0.4.0 (`qualification.isolated-edit`) | `extension.json` | `fde413ce40fc1d8f09be87ed77f6927712be45dcfdf4d0a900f58bda9036f07d` |
| | `worker/GearGenerator.Qualification.dll` | `9d2ed2e332c0d4692213d126b1f9efe506de7049d4964bd2ec769f7933d9addc` |
| | `worker/GearGenerator.Worker.dll`, `worker/GearGenerator.Jobs.dll` | the production package's, byte for byte |

The hashes measured before each run match the copies in the C# evidence. Rehashes at the audit and independent
review matched them, and staged file modification times predate both runs. The isolated writer marked
the packages unchanged, and the legacy record retains only the before-run hashes. SW-Agent settings named the
two hashed folders. Development receipts carry `digest: null`, so which bytes the process loaded remains unknown.

## Made again offline

- **The comparison.** The historical audit reproduced the recorded comparison byte for byte (sha256 `881be70ecea7…`).
- **The C# evidence.** The historical audit regenerated the recorded C# evidence from the raw receipts
  except in four fields:
  - `createdAt`: the clock
  - `tool`: the writer's provenance
  - `timings`: the live driver adds the client's times; the recorded ones equal the run's timing file
  - `fixture.regeneration`: which Python made the job again. The recorded one is Windows Python 3.13.14, with 2 numbers
    one unit or so apart (2.07e-16 relative). Both submitted jobs are the committed fixture's job exactly, apart from
    their own request keys.
- **The evidence's build log.** It is the isolated receipt's log, entry for entry, with the worker's label refiled
  under `step`.
- **The isolated-edit evidence.** Its verdict is `verified`, and all 12 of its checks pass.

## Limits recorded for M1

- **Guard 1 covers the build phase only.** Python's read and edit phases and the C# read logs are counted, not
  diffed. The in-gate edit's own calls are logged nowhere, so the edit is outside guard 1.
- **Argument types are not shown.** System.Text.Json writes 25.0 as `25`, so for 117 aligned values the record cannot
  show whether C# passed a double. The 884 object pairs and 42 typed variants are equal only as the differences file
  declares. The records name no SW-Agent build, so the seven rules rest on the SW-Agent source the differences file
  cites.
- **Scope of guard 4.** This audit covers one fixture on SOLIDWORKS 2026.
- **The edits were not made by a person or through SW-Agent's live edit.**
  - C#: by a development-only qualification entry inside the creating change.
  - Python: through the `Session` API.
  - SW-Agent's live-edit route refuses these parts: its preflight cannot verify their equation curves.
- **The isolated part's baseline is its build's own read.** It is corroborated by the production part, not by an
  independent read of the same part.
- **Two conventions differ:** the feature-state warning flag (above), and Python measures no rebuild status.
- **Provenance.**
  - The run-time `parts_qualification.py` (sha256 `282898959cea…`, checkout HEAD `c906b97`) returned `equivalent`.
    The audit reproduced it with `fe2ee8f58d3a…`, and the independent review reproduced the comparison with `658135b79895…`.
  - The current judge requires after-run staged-package hashes and per-record session proof. The legacy format holds only
    before-run hashes and the staged writer's flag, and lacks the session-proof fields. Each raw receipt and observation
    names the same session within its run. The current verdict is `incomplete-evidence` with all 27 measurement checks passing.
  - The run used `isolated_edit.py` at sha256 `097fb16654c2…`. The version checked at independent review was `6513eed13c63…`.
- **Excluded from the historical audit.** The extractor skipped two later diagnostics during the audit. Use `--ignore`
  for every later diagnostic present when replaying it.
- **Historical attestations.** The staged-folder and settings checks, cleanup and observation checks, and evidence
  regeneration depended on access to the private records and audit-time files.
- **Times are reported, not judged:**
  - Python build 44.093 s
  - isolated change 45.404 s (the client's clock), worker 21.639 s
  - production build through the bridge 37.509 s

## Cleanup and teardown

| | Production part | Isolated part |
|---|---|---|
| Cleanup asked | yes, once (`sw_cleanup_change`, route `owned-untitled-part-close`) | no |
| Stages | queued, preflight, confirming, backup, done | – |
| Stopped at | `backup` | – |
| Act dispatched | **no** | – |
| Requested write completed | no | – |
| Outcome | `failed`, `preflight_failed`: "The reopened native checkpoint does not match the observed live feature, sketch and body evidence." | – |
| Recovery guarantee | `manual-recovery-from-checked-copy`; approval could not proceed | – |
| Asked by | another SW-Agent client than the build's | – |

At its backup stage, SW-Agent reopened the native checkpoint it had taken, independently of the live part. The
checkpoint did not match the live feature, sketch and body evidence, so SW-Agent refused the cleanup before the act was
dispatched. So this is **not** a passed teardown, and nothing here implies one. The records hold three changes: the two
builds and this cleanup. Whether either part is still open is not shown.

## Reproduce

The public verifier checks the report against the committed reference, fixture and differences file, and checks
the figures on this page. Re-judging requires the privately retained run records. Historical extraction requires the audit version of `parts_qualification.py`, pinned by
sha256 prefix `fe2ee8f58d3a` above. The current checkout uses the stricter judge.

Run the historical extractor from the repository root with the private production and isolated run folders,
canonical Python reference, staged package root and SW-Agent data folder. Use a new output file and supply the
names of all later diagnostics present in either run folder. The output counts the files skipped, so that count
can differ from the historical audit.

```sh
.venv/bin/python probe/csharp/m1_verified_cases.py extract --fixture spur_involute \
  --production <PRODUCTION-RUN> --isolated <ISOLATED-RUN> \
  --python-reference <PYTHON-REFERENCE> \
  --differences probe/results/csharp/m1/archive/call-differences-34-3fcfb341.json \
  --staged-root <STAGED> --sw-agent-data <SWAGENT-DATA> --ignore <later diagnostic file names> \
  --out new-report.json
```

Without the private records:

```sh
.venv/bin/python probe/csharp/m1_verified_cases.py verify
.venv/bin/python -m pytest -q tests/test_m1_verified_cases.py
```

`verify` holds the following against what this repository commits:
- the report's 23 checks
- its privacy
- the committed reference, differences file and fixture
- this page's exact volumes and guard-1 rows

## Privacy

Withheld:
- change and job ids, request keys, session labels and ids
- `documentRef`s, state tokens, artifact and backup references, and grants
- paths, private file names, process ids, and user, device and host names
- document titles: the three parts are named by role

The report holds the content hashes of the private files, so someone who holds them can check them. The extractor
refuses to write a report that holds any value taken from the records' identity fields, or anything shaped like one.
