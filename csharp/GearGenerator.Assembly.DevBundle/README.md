# Gear Generator M2 development bundle (`gear-generator-m2-dev`)

A development copy of Gear Generator's extension that serves the assembly jobs of PLAN-MCP phase M2 beside the part
and locator jobs, so that the coordinator can run M2's live demonstrations through SW-Agent. **Nothing in it is
qualified on SolidWorks.** No assembly job has been sent through SW-Agent with these entries; every SolidWorks member
the assembly worker calls is still unproven in C# (PLAN-MCP §2.7). It is never installed as a release.

The production M1 copy is untouched: `csharp/GearGenerator.Worker/extension.json` (id `gear-generator`) still names
`GearGenerator.Worker.dll` with `part.build` and `part.read` only, `stage-dev-package.ps1` still stages it, and its
tests still hold it. This bundle has its own id, its own manifest and its own staging folder.

## Why a separate adapter DLL

SW-Agent resolves every entry type inside the manifest's one `worker.assembly`, and checks there that the type is
public, constructible and an `IExtensionJob` (`WorkerLibraryFiles.RequireEntry`, `ExtensionJobRunner.EntryAssembly`).
`GearGenerator.Assembly.DevBundle.dll` is that DLL: six one-line entry types, each calling the real body in the library
that owns it. Its worker folder holds six IL DLLs, built together:

| DLL | What it holds |
|---|---|
| `GearGenerator.Assembly.DevBundle.dll` | the manifest's entry types |
| `GearGenerator.Assembly.Worker.dll` | `AssemblyEntryHost` and `GearAssembly` (the SolidWorks 2024 interop, early-bound) |
| `GearGenerator.Assembly.dll` | the assembly reader, interpreter, turn test and result fitting (pure .NET) |
| `GearGenerator.Worker.dll` | `part.build` / `part.read`, unchanged |
| `GearGenerator.Jobs.dll` | the part reader and interpreter (pure .NET) |
| `GearGenerator.Locators.dll` | `assembly.locators`, unchanged |

`GearGenerator.Assembly.DevBundle.Tests` stages these six into a worker folder and passes them through SW-Agent's own
`WorkerLibraryFiles.Capture` and `Resolve` (the SDK's `SwAgent.Core`) for every entry in the manifest.

## Entries and routes

| Entry | Effects | newDocument | Body | Test hooks |
|---|---|---|---|---|
| `part.build` | edits-open-document | part (preference `swInputDimValOnCreate`) | `GearGenerator.Worker.PartBuildEntry` | — |
| `part.read` | read-only | — | `GearGenerator.Worker.PartReadEntry` | — |
| `assembly.build` | edits-open-document | assembly | `AssemblyEntryHost`, `assembly.build` | taken, then refused by the reader (a build has no turn test) |
| `assembly.edit` | edits-open-document | — | `AssemblyEntryHost`, `assembly.edit` | `testHooks.wrongFlip` |
| `assembly.read` | read-only | — | `AssemblyEntryHost`, `assembly.read` | refused by the reader |
| `assembly.turn` | edits-open-document | — | `AssemblyEntryHost`, `assembly.turn` (M4) | refused by the reader (an inspection) |
| `assembly.locators` | read-only | — | `GearGenerator.Locators.LocatorEntry` | — |

`frontend.service` is `gear-generator`, as in the M1 manifest. SW-Agent lets a development extension's jobs be
submitted by the service its manifest names (`ExtensionJobs.ReadInvocation`), so the gear server that sends M1's part
jobs sends these too, naming `extension: "gear-generator-m2-dev"`.

What SW-Agent's routes expect, read from its source at 690c698 and not run with these entries:

- `assembly.build`: `newDocument: "assembly"`, `targets` = the saved `.SLDPRT` paths the job inserts
  (`AgentAssemblyCreate.InspectInputs`: absolute, unique stems, not inside SW-Agent's data). **`jobs/service.py`
  today refuses `targets` beside `newDocument`**; the assembly route needs its own rule there.
- `assembly.edit`: `targets[0]` = the open assembly (`doc:<title>` or its path), then the saved parts it inserts;
  `params.preserveExisting`, `params.mayChange` (SW-Agent's component identities, never a `Name2`),
  `params.transformTolerance`. Grants `Kit.Batch`, `Kit.Assembly.Restoring` and `ObserveMotion`.
- `assembly.read`: read-only, one target; `ctx.Document` is null and the target arrives as `params.targets`.
- `assembly.turn` (M4, the turn test on demand), and an `assembly.edit` that carries `inspect` (interference): the
  live assembly edit as above, sent with `params.expectNoNetChange: true` so the whole change is in SW-Agent's
  restoring scope (`InspectionRequest.params()` sends it with `preserveExisting: true` and `mayChange: []`). The entry
  refuses an inspection sent without it (`AssemblyEntryHost.InspectionRoute`). See "Inspection jobs (M4)" below.

## The job (what the C# reader holds every job to)

```json
{"schema": 1, "job": "assembly.edit", "requestKey": "gj-…",
 "library": {"name": "gear-generator", "minVersion": "0.4.0"},
 "plan": {"kind": "assembly", "recipe": "", "ops": [ … ]},
 "components": {"gear1": {"name": "P-1", "path": "C:\\Work\\P.SLDPRT"}, …},
 "senses": { … }, "frames": { … }, "locators": [],
 "turnTest": { … },
 "testHooks": {"wrongFlip": ["Ring meshes Pin"]}}
```

- **`library`** is required, exactly `{name, minVersion}`, held as the part reader holds it: this library's name, and
  a `minVersion` written `Major.Minor.Build` and no newer than the worker.
- **`components` binds exactly `AssemblyJobReader.NeededBindings`**: every component handle a step uses (Place, Fix,
  Unfix, either side of a Mate, a lock's two handles), every handle in `frames`, the turn test's gears and the
  component of its `against` plane (the layout part), less what the job inserts. One missing or one more is refused,
  naming the whole set. A mesh therefore binds its two gears, the rest of their train the turn test reads, the gears
  its checks read in `frames`, and the layout. `MeshPlan.bound` alone (the two gears) is refused; the fixture generator's
  `needed_bindings` and `jobs/assembly_service.needed_bindings` mirror the rule. `assembly.read` binds what it reads.
- **Assembly equations** in a build or edit use `AddGlobal` with a finite numeric literal and `LinkDimension`
  to connect that global to the first dimension of a named mate created earlier in the same job.
  The worker checks for existing global names before the batch and uses the native dimension name returned
  when it makes that mate. Equation Manager refusal stops the job at the failed step.
- **`testHooks`** is taken only by this bundle's assembly entries (`AssemblyEntryHost.Run(…, allowTestHooks: true)`);
  the production entry types in `GearGenerator.Assembly.Worker` refuse a job that carries it. `wrongFlip` is a
  non-empty list of distinct gear mate names this job makes, in an `assembly.edit` with a turn test. Each named mate is
  left turning its gears against their mesh: read wrong, it is not made again; read right, it is made again with the
  other Flip and must then read wrong (else the job fails, saying the reading does not follow Flip). The turn test
  must then fail with each gear's measured and expected turn. **A hooked job never succeeds**: if its turn test
  passes, the job fails at `the test hook`. The result says so in `testHooks` (asked, applied, remade or not) and in
  `library.bundle: "development"`.

## Inspection jobs (M4)

`jobs/inspection.InspectionRequest.to_data` writes them in the envelope above with one more key, `inspect`
(`InspectionReader`): `{schema: 1, components: [{handle, name, gear, identity?, path?}], interference?: {scope, at, components,
restoreSelection, options}}`. An inspection makes nothing: no ops, no `components` bindings (it finds the box's
components by the `Name2` in `inspect.components`, among the top-level ones), no senses, frames, locators or
`testHooks`. A selected or driven component and the component used as a drive reference require a persistent
occurrence identity. Before capturing or changing the selection, the worker resolves each target's identity in
SW-Agent's bound document and compares it to the occurrence found by name and the expected part file when supplied.
The resolver follows `AssemblyObjectReference.Decode` and `AgentAssemblySnapshot.ResolveOccurrenceReference` in
SW-Agent SDK `690c698`. Python corroborates the identity, name, and expected file in the resulting receipt.
`assembly.edit` + `inspect` checks
interference only; `assembly.turn` carries `turnTest` (held to the mesh's own rule; the drive against the assembly's
own plane is still refused as unproven) and may check interference at `static`, `drive-start` and `drive-step`.
`options` must be exactly `findings.INTERFERENCE_OPTIONS`; `restoreSelection` must be true.

`AssemblyInspect` runs it: find the components; capture the user's selection pick by pick (type, mark, persistent
reference; a pick with none is refused as unsupported before anything changes); each check clears the selection, or
selects exactly the chosen components, and counts it just before checking (SPEC/09 experiment 6: the check covers what
is selected), refusing rather than running on any other selection; the turn test is M2's `TurnTestRun` with an
`ITurnTestWatch` for the moving checks and the frames; then, cancellation held off, the selection is put back and
verified pick for pick. **Not back fails the job**, so SW-Agent fails the change: its verification does not cover the
edited assembly's own selection. The reading is `read.inspection`, with exactly the keys `inspection.reading_from_data`
reads, and `read.inspectionNotes` for names and values not read. Nothing of it has run on SolidWorks.

## The result

As `AssemblyResult.ToJson`, with what the entry adds: `entry`, `library.{version, form, assembly, bundle, jobs,
jobsVersion}`, `callLog: {format, complete, entries}`, `kitProblems`, `timing`, and when present `turnTest`
(with `putBack`, `interrupted`, `trouble`, `left`, `back`) and `testHooks`.

- **A clean result** goes to `ctx.SetResult` whole when SW-Agent's walker prices it at most 3,900,000 characters.
  Past that, `callLog` becomes `{complete: false, entriesCount, entries: [], cut}` and a progress line says so; a
  result too large even then is a failure at `the result` (`ResultFit.Success`).
- **A failed result** (SW-Agent's `ExtensionJobFailedException`) always fits in 15,000 bytes (`ResultFit.Failure`).
  `callLog` becomes `{entriesCount, failedCalls, lastCalls, cut}`; then `done` becomes `{count, last}`; then
  `dimensions`, `features`, `mates` and `read`, in that order, are left out, each named in `notCarried` with its
  count (or, for `read`, its keys). **`jobs.result.parse` does not yet read `notCarried`**: a missing `mates` must not
  be taken as "no mates". Then texts are clipped in the middle (`textsCut`); last of all a receipt keeps the failures,
  where it stopped, and what was created (`created` short, `createdCounts` whole, `failuresCount`). `jobs.result.parse`
  takes all of these forms (checked on C#-written samples).

## Cancellation, a lost SolidWorks, and faults (review B3)

- The turn test's drive (global, link equation, angle mate) is added whole, with the job's cancellation held off
  between the three calls (`IGearAssembly.HoldCancellation`), so a cancel never leaves an angle mate under a name
  SolidWorks chose.
- Whatever stops steps 2 and 3 (a refusal, a cancel, a fault), the put-back (set back and rebuild, delete the drive's
  equations by their text, delete the mate wherever SolidWorks made it, rebuild) and the read-back run with
  cancellation held off. Each step catches every non-fatal exception, records it in `turnTest.putBack` and
  `turnTest.trouble`, and does not stop the others. Then the primary exception is rethrown unchanged.
- The entry decides what reaches SW-Agent, in order (`AssemblyOutcome.Interrupted`): a lost or faulted SolidWorks
  (SW-Agent's disconnect HRESULTs or `RPC_E_SERVERFAULT`): that `COMException` itself, so SW-Agent reports `sw_lost`.
  After the loss nothing more is sent to SolidWorks. A cancellation SW-Agent asked for: the
  `OperationCanceledException` itself, after the put-back, with the put-back written as progress lines. Anything else:
  a job failure carrying the partial result with the unexpected exception as its last failure, so what was created
  stays attributable.
- What this cannot change: SW-Agent's restoring scope samples poses at every native rebuild and records a cancellation
  seen there as a sticky failure, so a cancelled turn test still fails the change in SW-Agent's record. What the
  put-back guarantees is that the assembly holds no drive afterwards.

## Staging (coordinator)

```powershell
.\stage-dev-bundle.ps1 -SwAgentReferenceDir <folder with SwAgent.Extensions.dll and SwAgent.Kit.dll>
```

The script stages into `%TEMP%\gear-m2-dev-bundle` by default. It refuses the M1 package's default folder, a folder
holding another extension's `extension.json`, and a worker folder holding anything else. It checks that every DLL is
the manifest's version and prints each file's SHA-256. SW-Agent loads the bundle when Developer extensions is on and
`settings.json` maps `developmentExtensions."gear-generator-m2-dev"` to that folder. Recycle a worker that loaded an
earlier copy. The script never edits SW-Agent's settings and never touches SolidWorks.
