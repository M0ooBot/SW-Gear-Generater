# Isolated-edit qualification probe (development only)

This probe checks M1's edit half without a hand edit or an operator's word for it. One SW-Agent isolated
part-creation change does three things in the new part the gate makes:

1. It runs the unchanged production `PartBuildEntry.Run(ctx)`.
2. It sets "No. of Teeth" to its value + 15 and rebuilds.
3. It reads the part back and checks it.

A separate production `part.read` then reads the edited part under its own receipt. It is tied to that part by
identity, not title. The same connected caller observes the part (`runQuery`, `sw_query observeDocument` of the
change's `documentRef`) just before and just after the read. Both observations must name that `documentRef`, be in one
state, carry the update stamp the isolated change's outcome says it left, and (by their job ids) bracket the read.
Without them the evidence is `incomplete-evidence`, never `verified`.

None of this is in the production manifest or API. It runs as its own development extension,
`gear-generator-isoedit`, with one entry, `qualification.isolated-edit`. The stage script writes that extension's
manifest into TEMP, starting from the staged production manifest. The probe's worker folder holds byte-identical copies
of the production `GearGenerator.Worker.dll` and `GearGenerator.Jobs.dll`.

## One caller, one grant

`live` connects ONE service caller with `runExtensionJob` and `runQuery` agreed, then waits for the grant file. Mint
the grant (`sw_grant_service`, service `gear-generator`) AFTER that line is printed and write it to `--grant-file`. A
file older than the connection is another caller's grant and is never taken. The file is deleted once read. The
isolated change, both observations and the read all run under that grant, and the evidence holds them to one agent
session: every one of those receipts must name the same session. A service receipt that names none fails the check.
`--observe-via shim --shim SwAgent.Shim.exe [--shim-instance NAME]` observes through the shim instead. Its answers
carry no job id, so the order is then only as given. They also carry no session, because the shim runs its own MCP
session, not the grant's. The one-grant check is then reported as "no same-grant proof" (not made), and the evidence
stays `incomplete-evidence`. Bare observations are treated the same way. `--observe-via none` observes nothing.

## The edit's own calls

The entry records each call of the edit with its arguments and what it returned. Those calls are the indexed put of
`Equation(i)`, its read-back, `ForceRebuild3(false)` and `Value(i)`. This is PLAN-MCP §2.7: the edit's members appear
in a C# call log. The record goes out as one `ctx.Log` line, `gear-m1-edit-calls 1 {...}`, holding the request key and
the part's title. On success, SW-Agent keeps that line only in its worker log (`script.progress`), not in any receipt:
the job's result is part.build's, and a job sets its result once. A failed change also carries the record in its in-gate
record. The worker log names the act by its own job id, and no receipt carries that id, so the line is tied to the run
by request key and title only.

`evidence --edit-log FILE` takes the worker-log lines copied after a run and checks the optional `ingate-edit-calls`
check against them. Without it, the M1 C# evidence lists the edit's calls under `missingFacts`. The calls never stand
in for the observed read after the edit, which stays required.

## Into M1's comparison

`live` and `evidence` write two files:

- `m1-isoedit-*.json`: this probe's own evidence (`gear-generator/m1-isolated-edit-evidence`).
- `m1-csharp-ingate-*.json`: M1's C# evidence (`gear-generator/m1-part-evidence`) with edit method `in-gate`, for
  `parts_qualification.py compare` against the fixture's Python reference.

The in-gate part is never read by a separate job before its edit, so its baseline is the production build's own read
(`baseline.source` says so). That baseline counts only when a separate production `part.build` and `part.read` of the
same job, on another part, corroborate it (`--production-*`). The production build's own read must agree with an
independent read of its part, observed by `documentRef` at the stamp its build left, and with the in-gate build's read.
Their request keys and plan are recorded as they were submitted. A read key not made from the build key, or a plan made
again on another Python a unit in the last place apart, is said in the record, never rewritten.

## What ran

The evidence records what was staged as measured, not as Git HEAD. `--stage-summary` (the stage script's `-Summary`
file) names the isolated-edit package and the production package it was made from; `--package ID=FOLDER` names others.
Each package's `extension.json` and `worker/*` are hashed before the first job and after the last, held unchanged, held
to the summary, and the isolated-edit copies of the two production DLLs held byte-identical to the production package's.
The staged record (`gear-generator/m1-staged-packages` version 2) keeps both measurements. Offline, the judge runs every
rule again on them and never reads the record's own `verified`. A record of the earlier form fails closed: it kept only
the hashes before the run and an `unchangedDuringRun` flag, which is what the 2026-12-01 run wrote. The judge rechecks
what those hashes show and says so. Whether the packages were unchanged cannot be rechecked, so the check is not made.
The judging Python files and the probe's C# sources are hashed too (`tool.sources`). The limit: a worker that loaded an
earlier copy and was not recycled would run that copy, and no receipt shows which bytes a worker loaded.

| File | What it is |
|---|---|
| `GearGenerator.Qualification/IsolatedEditEntry.cs` | The entry. It refuses anything but a brand-new, untitled, empty `ctx.Document`. Then it runs the unchanged production entry, makes the edit, and checks the part in the gate. |
| `GearGenerator.Qualification/IsolatedReadSolidWorks.cs` | A read-only `IGearSolidWorks` over `ctx.Document`. It feeds the library's public `Readings.Take`, with the same calls as `GearSolidWorks.Read.cs`. Writing members refuse. |
| `GearGenerator.Qualification/IsolatedEditRules.cs` | The pure rules: which global is edited, and the checks. |
| `GearGenerator.Qualification.Tests/` | xUnit tests of those rules on the M1 fixtures. They need no COM. |
| `stage-isolated-edit.ps1` | Builds the probe against the staged production worker DLLs and stages the development package; `-Summary` writes the hashes `live` holds the package to. |
| `isolated_edit.py` | `request`, `live` (Windows Python, run by the coordinator) and `evidence` (offline). |
| `test_isolated_edit.py` | Offline pytest of the evidence checks, the M1 composition, and `live` against the service tests' fake bridge. |

Commands are in `isolated_edit.py`'s docstring and in the stage script's help.
