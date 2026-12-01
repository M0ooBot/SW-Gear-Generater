# M1 guard 1 on SOLIDWORKS 2026: the library's build calls against Python's

**Guard 1 does not pass for all three gears.** The library's and the Python reference's build calls were diffed one by
one with no numeric tolerance, then again by a strict pass that allows only the normalisations the differences file
declares (PLAN-MCP §2.7 guard 1). `spur_involute` and `spur_arcs` are explained call for call by seven rules.
`helical` has four unexplained differences and stays failed:
- two are a real fault in the C# port, named below
- two are signed zeros whose cause is not determined

This covers only the three gears built on SOLIDWORKS 2026 SP0 (34.0.0) on 2026-12-01. It does not prove any member in
C#: that also needs guard 4, including the rebuild after the tooth edit, which has not been shown in C#
([README](README.md)).

The rules and the declared normalisations are in [`call-differences-34-3fcfb341.json`](archive/call-differences-34-3fcfb341.json). The full
report is [`call-log-2026.json`](call-log-2026.json), written by
[`probe/csharp/m1_calllog.py`](../../../../probe/csharp/m1_calllog.py).

## Per kind

| Fixture | Change | Python build calls | C# build calls | Aligned | Results compared | Explained by rule | Unexplained | Guard 1 |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `spur_involute` | `c_01M8SH0B67KG8W4ED6SPEF8EMV` | 2111 | 2109 | 2104 | 2078 | 7 | 0 | explained |
| `helical` | `c_01M8SHD5NM3086EDB2F6KFVZ8K` | 2976 | 2974 | 2969 | 2932 | 7 | 4: 2 `csharp-rad-rounding`, 2 signed zero | **not explained** |
| `spur_arcs` | `c_01M8SHJV5EYYRXQ1YP71DN5ESC` | 2564 | 2562 | 2557 | 2521 | 7 | 0 | explained |

Each case's job ops hash to its Python reference's plan: `d8895d48…`, `cb4d07cb…` and `624279c8…`. On every case:
- each rule found exactly its one call, in its declared phase, with the result the rule gives
- no aligned pair crosses a phase
- no entry on either side carries an error
- the case reports no problem

**Phases**, detected from what each log contains, the same way on both sides (Python / C#):

| Fixture | open | document | trig | ops | rebuild | verify |
|---|---|---|---|---|---|---|
| `spur_involute` | 4 / 1 | 6 / 6 | 5 / 5 | 1794 / 1796 | 2 / 2 | 300 / 299 |
| `helical` | 4 / 1 | 6 / 6 | 5 / 5 | 2542 / 2544 | 2 / 2 | 417 / 416 |
| `spur_arcs` | 4 / 1 | 6 / 6 | 5 / 5 | 2237 / 2239 | 2 / 2 | 310 / 309 |

The phase boundaries are the first `GetTitle`, the trig-check `Add2` and its `Delete`, and the build's one
`GetType` + `ForceRebuild3(false)`. The worker's own step labels are not used. In the records, `InsertCutSwept5`
carries the label `link_dimension Length@Path Sketch`: in the library that ran, `RefPlane` and `SweepCut` began no
step, so their calls carry the previous label. The run record names no digest for a development extension. The
`GearGenerator.Worker.dll` staged at 14:23:19, before the first of these builds at 14:23:47, has sha256 `a6fedcbe…`.
It contains no `ref_plane ` or `sweep_cut ` label string in either encoding. The working tree added those steps at
14:38 (`GearSolidWorks.Special.cs:83` and `:137`).

## The seven rules (each once per `part.build`, for every fixture)

| Rule | Python | C# | Phase (Python / C#) |
|---|---|---|---|
| `gate-template` | `GetDocumentTemplate(1, "", 0, 0, 0)` → a `.prtdot` | asked by SW-Agent's preflight, outside the job | open / – |
| `gate-new-part` | `NewDocument(template, 0, 0, 0)` → an object | kit `ctx.Document` (SW-Agent's act made the part with the same call) | open / open |
| `dimension-dialog-read` | `GetUserPreferenceToggle(10)` → `true` | read inside `JournaledPreferences.With` | open / – |
| `dimension-dialog-off` | `SetUserPreferenceToggle(10, false)` | kit `Kit.Prefs.With` | open / ops |
| `dimension-dialog-restore` | `SetUserPreferenceToggle(10, true)` | kit `Kit.Prefs.With end` | verify / ops |
| `batch-on` | put `CommandInProgress true` | kit `Kit.Batch` | ops / ops |
| `batch-off` | put `CommandInProgress false` | kit `Kit.Batch end` (SW-Agent also runs `EditRebuild3`) | ops / ops |

These are M0's seven rules, restated for the library and the extension route. Each rule's evidence cites lines in this
repository and in SW-Agent's source at 690c698 (`AgentWritePreflight.Template`, `AgentWriteAct` lines 164 and
396–428, `JournaledPreferences.With`, and `JournaledPartBatch.BeginInMemoryEdit` with `suppressGraphics: false`).
Those lines were checked again for this report. The run records do not name the SW-Agent build that ran, so the rules
rest on that source, not on the build. `dimension-dialog-restore` holds the argument `true` because all three
references read the preference as `true`.

## The strict pass: what is allowed, and what it found

M0's comparator, which the exact diff uses, takes several things as equal without looking at them:
- any typed variant as its value
- any two `{"object": …}` markers
- a redacted path by its extension
- two errors without an HRESULT
- numbers by `==`, so `-0.0` equals `0`

The C# log writes any non-COM value it does not know (a boxed `Single`, an enum) as `{"object": <.NET type>}`, so
M0 would take such a value as equal to a Python COM object. The strict pass runs over the same 2104, 2969 and 2557
aligned pairs and allows only what the differences file declares:

| Allowed | `spur_involute` | `helical` | `spur_arcs` |
|---|---:|---:|---:|
| Object pairs, Python `CDispatch` against C# `com` only | 884 | 1255 | 1093 |
| `Select4` argument 1, Python's typed `VT_DISPATCH` null | 26 | 32 | 54 |
| `Get6` arguments 2–5, Python's by-reference `VT_BSTR`/`VT_BOOL` (outputs compared under `out`) | 16 | 16 | 16 |
| Python double with an integral value against a C# integer (counted, see below) | 117 | 157 | 216 |

A variant anywhere else, a variant on the C# side, an object marker other than that pair, a path in an aligned pair,
an error, and two floats that are not the same bits are differences. None of the first five occurs in the three
records.

**What the record cannot show.** The C# log is written by System.Text.Json, which writes a double with an integral
value as an integer (`25.0` as `25`). So the record cannot show whether C# passed a double or an integer where Python
passed a double, or where both logs show an integer. Early binding fixes each argument's type at compile time, but
this report does not check those types.

## The fault: `csharp-rad-rounding` (helical)

| Python seq / C# seq | Member | Part | Python | C# |
|---|---|---|---|---|
| 1896 / 1894 | `InsertCutSwept5` | argument 14 (twist, rad) | 0.2371339660391303 | 0.23713396603913034 |
| 1964 / 1962 | `SystemValue` | result | 0.2371339660391303 | 0.23713396603913034 |

The two values are one unit in the last place apart. Python computes `math.radians` (`swcom.py:2288`), which CPython
evaluates as `degrees * (pi / 180)`. The library that ran computed `degrees * Math.PI / 180.0` in `Rad`, used only
by `SweepCut`. For the job's twist of 13.586775433240762°, those two formulas give exactly the two values above
(checked in CPython and in .NET 10). The `SystemValue` read returns the angle the library passed. This is not an
early-binding finding. The port does not reproduce Python's arithmetic, and guard 1 counts that as a fault. It would
apply to any plan with a `SweepCut`.

The dimension is linked to `"Twist Angle"` two calls later. The as-built equations are bit-identical, and the volumes
differ by 1.6e-16 relative ([README](README.md)).

**Fixed in source, not yet shown.** `Rad` is now `degrees * (Math.PI / 180.0)` (`GearSolidWorks.cs:166`), and the
differences file marks the fault `fixed-in-source`. What has been checked:
- `tests/test_worker_radians.py` (4 tests) holds the C# text and the `RadiansTests.cs` table to `math.radians`.
- The new expression, evaluated by .NET 10 (`dotnet fsi`), matches all 18 rows of that table bit for bit.

What has not been checked:
- `RadiansTests.cs` itself has not been run here. Its project needs SW-Agent's built host and reference DLLs.
- The fix has not been staged into a worker or run on SolidWorks.

These records were made before the fix, so `helical` stays failed until a new live build is diffed.

At M0's argument tolerance of 1e-12, these two are the only numbers normalised, and the exact diff then finds nothing.
`parts_qualification.py compare` uses that tolerance, so it would not report this fault.

## Signed zeros (helical, cause not determined)

| Python seq / C# seq | Member | Part | Python | C# |
|---|---|---|---|---|
| 1295 / 1293 | `ArrayData` | result [9], [10] | -0.0, -0.0 | 0, 0 |
| 1309 / 1307 | `ArrayData` | result [9], [10] | -0.0, -0.0 | 0, 0 |

Both are `ModelToSketchTransform().Inverse().ArrayData`, read to place a dimension on one of helical's sketches (`dimension Root` and `dimension Fillet`).
Entries 9 to 11 are the transform's translation: -0.0, -0.0, -0.0015 in Python, and 0, 0, -0.0015 in C#. The values are equal as numbers, and the `AddDimension2` placement computed from each read is the same on
both sides. The exact diff (`==`) does not see them, and the strict pass lists them as unexplained, with no rule and no
fault.

Why the sign differs is not determined:
- SW-Agent's own result record for the change already holds `0`.
- .NET 10's System.Text.Json writes `-0.0` as `-0` (`Serialize`, `SerializeToNode` and `SerializeToElement`, checked
  with `dotnet fsi`).

So either the early-bound call returned +0.0, or a step between the library and SW-Agent's record dropped the sign. No
other signed zero occurs in the three Python build logs.

## Identities and scrubbing

Each side's document is named by its first `GetTitle` result, and in every log that title appears only there:
- The public `spur_involute` reference holds it scrubbed as `<user document 1>`.
- The two private references hold raw untitled names, which this report does not write. They appear here as
  `<python document>`, and the test holds that the only part names in the report are the C# parts'.
- The C# titles are `Part9`, `Part10` and `Part11`, the parts these runs made.

Both titles become `<document>` before the diff. Python's template path is redacted where it appears: the
`GetDocumentTemplate` result and `NewDocument` argument 0. Both are covered by rules. `<not specified>` is part of
SolidWorks' feature name `Material <not specified>`, and it is equal on both sides. The report holds no path, document
or artifact reference, backup folder or user name. The change IDs and C# titles are already published in
[`sw2026-progress.json`](sw2026-progress.json).

## What this does not cover

- Python's `readback` and `edit` phases (404/411, 529/536 and 414/421 calls) and the C# `readLog` (610, 769 and 630)
  are counted, not diffed.
- Argument types where the C# record writes an integer (above).
- The other six M1 kinds, any 2024 build, and anything after a tooth edit.

## Rerun

From the repository root, offline. `<TEMP>` is the Windows user's temp folder as seen from WSL. The output must be a
new file. With the committed differences file (sha256 `3fcfb341…`) it is byte-identical to the committed report
(sha256 `2048eee6365872ab2b6ff78e13bf2669ce786656ffa2f6bc245173309cee2a77`). Exit code 1 means a case is not
explained, which `helical` is.

```sh
python3 probe/csharp/m1_calllog.py --differences probe/results/csharp/m1/archive/call-differences-34-3fcfb341.json \
  --case spur_involute <TEMP>/gear-m1-library-gearm1dev26-spur_involute-20261201-142347 \
         probe/results/csharp/sw2026/python-reference.json \
  --case helical   <TEMP>/gear-m1-library-gearm1dev26-helical-20261201-143047 \
         <TEMP>/gear-m1-reference-20261201-141111/helical/m0-reference-*.json \
  --case spur_arcs <TEMP>/gear-m1-library-gearm1dev26-spur_arcs-20261201-143353 \
         <TEMP>/gear-m1-reference-20261201-140917/spur_arcs/m0-reference-*.json \
  --out new-call-log.json
```

Without the private records, `.venv/bin/python -m pytest -q tests/test_m1_calllog.py` checks the tool on synthetic
logs against the committed rules, and pins the published values.
