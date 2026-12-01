# GearGenerator.Locators — the `assembly.locators` read (PLAN-MCP M3)

A read-only worker extension job that tells the gear server **which face, or which circular edge, of which
component** the user means, in a form that can be found again: the input `gear_selection` and `gear_attach` need
(PLAN-MCP §1.2: "each selected face or edge … cylinder, plane, circle"; §1.5, §2.3). Python half:
`src/gear_generator/jobs/locator_read.py`, which turns a face into `jobs/locators.py`'s own types and an edge into its
own `Circle` and `EdgeLocator` (`locators.py` holds faces only and is outside this read's change).

Nothing here has run on SolidWorks. It is built against the SolidWorks 2024 interop (32.x, early-bound) and SW-Agent
690c698's extension API, and its pure core is tested against a wire fixture shared with Python. The first live run is
the coordinator's (see *Limits*).

## How it runs: SW-Agent's generic read-only extension route, no new host operation

`runExtensionJob` with `extension: "gear-generator"`, `entry: "assembly.locators"`, `effects: "read-only"`, one
`targets` entry, the job in `job`. SW-Agent runs it inside its verified read (`JobRunner.RunVerifiedExtensionAsync` →
`VerifiedReadExecutor.Execute`): the entry gets `ctx.Document == null` and the target as `params.targets`, and SW-Agent
fails the read if the open documents, their contents and save flags, the UI, files on disk, or the ordered selection
changed while it ran. So a member that turned out to write would fail the read, not pass unseen.

The target is the assembly's **path**, or `doc:<title>` while it is **untitled** (`ReadScope.Resolve`: a `doc:` target
must name an untitled document). A `document:` reference is not a read target (`SnippetRequest.ValidateTarget` takes
`doc:` or a model path only); `locator_read_route` refuses one with that sentence.

## The job and the result

The wire is `Core/LocatorWire.cs`; `tests/fixtures/jobs/locators/contract.json` is a full worked example of both reads
that the C# tests (`GearGenerator.Locators.Tests`) rebuild exactly and the Python tests
(`tests/test_jobs_locator_read.py`) parse; the Python tests also read `Core/*.cs` as text so a constant or a field
changed on one side only fails a test.

```json
{ "schema": 1, "job": "assembly.locators", "requestKey": "gl-…",
  "library": { "name": "gear-generator", "minVersion": "0.4.0" },
  "documentRef": "document:<32 hex>",
  "read": "selection" }
```

or `"read": "references"` with `"references": [{ "id": "h1", "component": "assembly-object:…", "entity":
"component-entity:…", "kind": "face" }]` (1 to 16; `kind` is `face` or `edge`, since the entity text does not say
which, and a token that resolves to the other kind is refused by name, never measured as it). The job is strict: an
unknown, missing or repeated key, a wrong type, an identity bound to another document, a non-canonical token, an
unknown kind, or a duplicate id refuses it before SolidWorks is touched.

The result: `document` (the caller's `documentRef`, `documentBinding: "caller"`, the title, path and active
configuration the worker read, whether it is the active document), `selectionCount` (selection read), and one item per
selected item or per reference, in order. Every item says its `kind`: `face`, `edge`, or (a selected item of another
kind, refused) null. A measured item carries:

| Field | What it is |
|---|---|
| `occurrence` | The component exactly as SW-Agent's `AgentAssemblySnapshot.Read` records an `AssemblyOccurrence` and `AssemblyObjectReference.Publish` publishes it: `identity`, `name` (`Name2`), `path`, `configuration` (`ReferencedConfiguration`), `suppression` (`GetSuppression2`), `fixed`, `virtual`, `transform` (`Transform2.ArrayData`, raw 16 numbers), `documentDirty` (the part's `GetSaveFlag`). |
| `entity` | The face's or edge's reference, `component-entity:<token>`: SW-Agent's internal form for a component's face, edge or vertex alike (`PortableReference`). |
| `face` (a face) | A `Kit.Read.Faces` record (`CylindricalFaceInfo`, `PlanarFaceInfo`, or a `FaceSurfaceCount`) of the **part-level** face, in the part's coordinates, metres, measured by a port of `KitReader.Faces` (`Core/FaceRecords.cs`). |
| `edge` (an edge) | A circular edge carries `radiusMetres`, `centreMetres`, `axisDirection`, `closed`, `angularExtentDegrees`, `startMetres`, and `endMetres` in the part's frame. For an arc, `positiveSweep` gives the turn from start through the measured interior point to end about that axis. A whole circle has a 360-degree extent and a null sweep sense. Other curves carry `{curveIdentity, count}`. |
| `adjacentFaces` (an edge) | The faces the part-level edge bounds (`IEdge.GetTwoAdjacentFaces2`), each a face record as above, in part coordinates: the circle's context. Python takes from it the plane the circle lies in (its outward normal says which side is out) and the cylinder it rims (concave: a hole). Null, with `evidence.adjacent` saying why, when they will not read; never a refusal. |
| `partPath`, `partConfiguration` | The part document the face or edge was measured in, read from that document (`GetPathName`, its active configuration), not copied from the component; the read refuses a part whose file is not the component's or whose active configuration is not the one the component shows, and Python's `locate_reading` (`locate_edge`) checks both again. |
| `route` | `r1`, `r3` (selection) or `resolve` (references): how the face or edge was tied to its part. |
| `identityMatch`, `entityMatch` | References read only: `exact` (the fresh token is the text sent) or `same-persistent-id` (SolidWorks' `IsSamePersistentID` said so). The texts sent are echoed either way; `recheck_locator` calls a component matched only by `IsSamePersistentID` *unconfirmed*, never *current*. |
| `assemblyFace`, `assemblyEdge` | The same measurement of the assembly-context face or edge, **a witness only** (see *Limits*). |
| `evidence` | Faces (or edges) walked, kept by the prefilter, carried, matched; the resolve status; seconds; why the witness was not read; for an edge, why its adjacent faces were not read (`adjacent`). |

A face or edge that cannot be read is an item with `ok: false`, a `status`, a full sentence, the component when it was
read, and `evidence`: what had been learned of it before it stopped (the walk's counts, the resolve statuses), or null.
That holds for a SolidWorks error on one item too (`status: "failed"`, the exception's kind and HRESULT in the
sentence): the other items are still read. The job fails (SW-Agent's `ExtensionJobFailedException`, a result under
15,000 bytes) only when the job or its target is refused, or reading the target itself fails.

**What ends the read instead** (`Core/Failures.cs`): a COM error SW-Agent's `ComErrors.IsDisconnect` names (SolidWorks
exited or its connection broke), `RPC_E_SERVERFAULT` (SolidWorks failed inside a call and runs on damaged),
`RPC_E_CALL_REJECTED` / `RPC_E_SERVERCALL_RETRYLATER` (busy), cancellation, or a released COM wrapper, anywhere in the
exception's chain. These are never caught as an item's: they reach SW-Agent's runner as themselves, which reports
`sw_lost`, `sw_faulted`, `sw_rejected` or `cancelled` (`ExtensionJobRunner.Execute`, `JobErrors.ClassifyKnown`). A
lost SolidWorks is never reported as a face or edge that failed.

**The statuses**, and what `recheck_locator` makes of them (Python: `GONE_STATUSES`):

| Status | Meaning | Recheck |
|---|---|---|
| `deleted`, `suppressed` | `GetObjectByPersistReference3` answered so, for the component or the entity | gone |
| `not-a-component`, `not-a-face`, `not-an-edge` | A selected face or edge of the assembly's own geometry; or the token resolved Ok to something that is not a component (nor a feature of one), or not of the kind the reference names | gone |
| `unsupported` | A selection read only: the item is not a face or an edge (a vertex, a plane, an axis, a sketch, …), or an edge whose curve is not a circle; the sentence names which (`EdgeRecords.CurveWord`) | (not a references status) |
| `mismatch` | Resolved Ok to an object `IsSamePersistentID` says is another | gone |
| `invalid` | `swPersistReferencedObject_Invalid`: SolidWorks could not interpret the token here | unconfirmed |
| `component` | The component cannot stand for its part (suppressed, lightweight, virtual, frameless) | `locator_status` on the component |
| `refused` | A rule of this read: the part not loaded or not in the component's configuration, the walk at its cap, … | moved or changed when the component says so, else unconfirmed |
| `failed` | SolidWorks threw on this item | as `refused` |
| `not-carried`, `unreadable` | An entity that resolved but would not carry into the assembly, or was not handed over (nor its curve) | as `refused` |

Another `GetObjectByPersistReference3` answer comes as `status <n>` and is unconfirmed.

## Stable handles and private persistence bits

| Thing | Stable, supported handle | What is private |
|---|---|---|
| The assembly | The `documentRef` SW-Agent issues (`sw_describe_document`) | — |
| A component | The **text** `assembly-object:<documentRef>:component:<token>`, which SW-Agent publishes and takes back (`params.mayChange`, cleanup) | The token: base64 of the assembly's `IModelDocExtension.GetPersistReference3` bytes |
| A face or an edge | The **text** `component-entity:<token>`, with its kind beside it | The token: base64 of the *part's* `GetPersistReference3` bytes |

The bytes are SolidWorks' database persistence data. Nothing in this repository decodes them, builds them, reads
meaning into them, or treats unequal bytes as different objects: two different byte strings can name one object, and
only `IsSamePersistentID` in the document that issued them can say so (`AgentAssemblySnapshot.SameIdentity`). A token
is only ever copied from what SolidWorks returned, checked to be canonical base64 (`AssemblyObjectReference.Decode`'s
rule), and handed back to SolidWorks. Python keeps the texts opaque (`locators.EntityReference`), with the producer
(`gear-generator assembly.locators <route>`) that made them.

## Binding the documentRef

An extension cannot reach SW-Agent's document registry: `AgentDocuments` is `internal` to `SwAgent.Host`
(`src/SwAgent.Host/Jobs/AgentDocuments.cs:19`), and `ExtensionJobContext` exposes only the job, `Sw`, `Params`,
`DryRun`, `Document`, `Cancel` and the reporting calls (`src/SwAgent.Extensions/ExtensionJobContext.cs`). So the
worker cannot say which `documentRef` its target has. The job carries the one `sw_describe_document` returned; the
read echoes it (`documentBinding: "caller"`) and encodes component identities with it, as `Publish` does; and
`parse_locator_read` requires the described path (or, untitled, the title) to be the document the worker read. That
is the only check of the binding.

## Selection, occurrence, and the frame

0. **The target.** The open document whose path is the target's, or the untitled one titled so. SW-Agent hands a
   path target over canonical (`ReadScope.Canonical`: subst and mapped drives, junctions, links resolved), while
   SolidWorks gives each document's path as it was opened. So a path is matched as text first (full, ignoring case)
   and, only when no document matches so, by Kit's `SwPath` equality, which resolves the same way
   (`PathCanonicalizer`); the part file check in step 2 uses the same rule. A path `SwPath` cannot read matches
   nothing, so the fallback can fail to match but never match two files.
1. **Selection.** The target's `SelectionManager`: `GetSelectedObjectCount2(-1)`, then per item
   `GetSelectedObjectType3`, `GetSelectedObjectMark`, `GetSelectedObject6`, `GetSelectedObjectsComponent4`. Read
   where it stands; nothing is selected, cleared or reordered. More than 16 selected items refuses the read (select only
   the faces and edges the gear is attached by). A face (`swSelFACES`) and an edge (`swSelEDGES`) are read; an edge only
   when its curve is a circle (`IEdge.GetCurve`, `ICurve.IsCircle`, read on the selected edge before anything else, as
   W9d read a mate's edge key). Any other item, an edge on another curve (named by `ICurve.Identity`), or a face or edge
   of the assembly's own geometry is an item refused by name.
2. **Occurrence.** The selection's component is matched to the one `IAssemblyDoc.GetComponents(false)` enumerates (the
   snapshot's inventory, count checked by `GetComponentCount(false)`), by RCW identity, else by `IsSamePersistentID`,
   exactly one; its token is read from that enumerated object, the same call on the same object the snapshot makes.
   Suppressed, lightweight, virtual, frameless components are refused (`Readings.OccurrenceRefusal`); so is a part
   whose file is not the component's or whose active configuration is not the one the component shows (as the SDK's
   `ResolveMateSource` refuses it).
3. **Tying the selected face or edge to its part.** First the SDK's own first step (r1): the part extension's
   `GetCorrespondingEntity2` of the selected entity (the SDK takes it for a `Face2`, `Edge` or `Vertex` alike),
   accepted only when it is of the same kind and `IComponent2.GetCorresponding` carries it back `ISldWorks.IsSame` as
   the selected entity. Otherwise W9d's measured route r3 (`findings.PERSIST_REFERENCE_ROUTE_FOR_FACES` and
   `_FOR_EDGES`, 2026 34.0.0 and 2024 32.5.0): each face (`GetFaces`) or edge (`GetEdges`) of the part's visible solid
   bodies (`GetBodies2(swSolidBody, true)`), prefiltered (a face by area; an edge by W9d's key, a circle of the
   selected radius from `CircleParams[6]`, relative 1e-6; a key that does not read kept), carried by
   `GetCorresponding`, compared by `IsSame`; exactly one match, within W9d's caps (200 carried, 20 s, the clock also
   bounding the prefilter's reads), else the item is refused, never guessed. The SDK's own walk fallback is for faces
   only; the edge walk is W9d's. Then W9d's acceptance: the part's `GetPersistReference3`, resolved by its
   `GetObjectByPersistReference3` to `Ok`, of the same kind, and `IsSame` as the part entity.
4. **Finding a face or edge again** (references read): the assembly's `GetObjectByPersistReference3` for the component, taken
   as SW-Agent's `AgentAssemblySnapshot.ResolveOccurrenceReference` takes it: `Ok`, a `Component2` or a `Feature`
   whose `GetSpecificFeature2` is one, and the fresh token exact or `IsSamePersistentID`. Then the part's for the
   entity (`Ok`, a `Face2` or an `Edge` as the reference's kind says, the same match rule); carried into the assembly by
   `GetCorresponding` (W9d's `select_by_reference` without its `Select4`), to the same kind. The identity and reference texts sent are echoed, so a row keeps the
   text it had; `identityMatch` and `entityMatch` say how they matched. A selected face's or edge's component is taken the same
   way (`Component2`, or a `Feature` of one).
5. **The frame.** Geometry leaves the worker in part coordinates and metres with the raw transform beside it. The one
   conversion to the assembly's frame in millimetres is Python's (`locators.locate_reading` for a face,
   `locator_read.locate_edge` for an edge, its provenance rules held word for word): the rotation from `ArrayData` in
   columns (`findings.TRANSFORM_ARRAY_ORDER`), point `R·p + t`, normal `R·n`, refusing a scaled or mirrored frame.

## Wiring it in (the coordinator's)

SW-Agent looks an entry's type up in the manifest's `worker.assembly` only
(`ExtensionJobRunner.Execute`: `loader.EntryAssembly().GetType(invocation.Type, throwOnError: true)`), and other
DLLs in the worker folder load as its dependencies. The production manifest and `GearGenerator.Worker` are not
changed here. Either:

- add to `GearGenerator.Worker` a project reference to this project and a forwarding entry,
  `public sealed class AssemblyLocatorsEntry : IExtensionJob { public void Run(ExtensionJobContext ctx) =>
  GearGenerator.Locators.LocatorEntry.Run(ctx); }`, an `extension.json` entry
  `{ "name": "assembly.locators", "type": "GearGenerator.Worker.AssemblyLocatorsEntry", "effects": ["read-only"] }`,
  and `GearGenerator.Locators.dll` in `stage-dev-package.ps1`'s list; or
- stage a separate **development** extension (an id such as `gear-generator-locators`) whose manifest's
  `worker.assembly` is `worker/GearGenerator.Locators.dll`, with the entry type
  `GearGenerator.Locators.AssemblyLocatorsEntry`, `effects: ["read-only"]`, and `frontend.service: "gear-generator"`.
  For a development copy SW-Agent checks only that the submitting service is the manifest's `frontend.service`, not
  the id (`ExtensionJobs.ReadInvocation`: `manifest.Frontend.Service != service || !development &&
  authenticatedExtensionId != id`), so the gear server's service and grant can drive it with no production change.
  `locator_read_route` then needs that id as its `extension`.

The output is one IL DLL with no dependency of its own beyond SW-Agent's and SolidWorks' shared assemblies, so it
satisfies `WorkerLibraryFiles.Resolve`.

## Build and test

From a Windows copy (as `GearGenerator.Worker`): `dotnet build GearGenerator.Locators.csproj -c Release
-p:SwAgentReferenceDir=<folder with SwAgent.Extensions.dll and SwAgent.Kit.dll>` (and `-p:SwInteropDir=` if
SolidWorks 2024's `api\redist` is elsewhere). The tests compile `Core/` from source, need neither SolidWorks nor
SW-Agent, and run as an xUnit v3 executable; they find the fixture by walking up to `tests/fixtures/jobs/locators`
(or `GEAR_LOCATOR_FIXTURES`).

## Limits, with evidence

- **Not run on SolidWorks.** r3 and its acceptance are W9d's measured route, but measured from a *mate's* entity, not
  from a *selected* face or edge (PLAN-MCP §1.3: "`attach` starts from a face the user selected, which no probe has
  done").
  r1 is not a measured route at all: W9d saw it give nothing, and accepting an answer from it has never been
  observed. The compile against the 2024 interop proves the members exist with these signatures, nothing about their
  answers.
- **r1 may never fire.** W9d found `GetCorrespondingEntity2` gives nothing for a mate's entity on both versions
  (`findings.py`, the W9d 2026 block: "r1 … gives nothing"); it is tried because the SDK tries it first, and only an
  answer carried back `IsSame` is used. `evidence` and `route` will say which route answered.
- **r3's cost.** On 2026 the same 163-face walk grew from 0.26 s to 8.1 s within a session; on 2024 it held at about
  2.3 s (`findings.py`, both W9d blocks). The caps bound one pick (200 faces carried, 20 s), not the read: 16 picks
  could take minutes. SW-Agent's job deadline applies.
- **The area prefilter.** A part face's area has never been compared with its assembly face's (`swcom._WALK_RELATIVE`'s
  note). A prefilter that drops the true face gives "no face … carries" — a refusal, never a wrong face.
- **The witness frame.** In which frame SolidWorks gives an assembly-context face's surface parameters has not been
  measured, so `assemblyFace` is reported against the transform-carried geometry and never refuses anything. The first
  live run settles it, and with it whether `TRANSFORM_ARRAY_ORDER` holds for a user's component.
- **Identity text across calls.** A selection read's identity is a fresh `GetPersistReference3` of the enumerated
  component. That a later snapshot computes the same text is expected (the same call on the same object) but not
  shown; Python calls a non-exact match *unconfirmed*, and SW-Agent's own preflight matches `mayChange` by
  `IsSamePersistentID`.
- **The documentRef binding** is caller-asserted and checked by path or title only (above).
- **A component in a sub-assembly** is read with its identity and `topLevel: false`, and Python does not use it:
  `FaceRead.usable` needs a top-level component, so `locator_from_read` refuses it with a sentence. Whether SW-Agent's
  live edit takes a nested component as a mate target has not been looked up; lifting this waits for that.
- **The `SwPath` fallback** (step 0) is Kit's own lookup identity, not SW-Agent's gate probe (`ResolveForGate`,
  internal to `SwAgent.Core`, which an extension cannot load). They resolve the same things; they have not been
  compared on a junction, `subst` drive or short name. Python's `same_path` compares `partPath` with the component's
  path as text, so a part opened through such a path is refused there, safely.
- **`concave`** follows Kit's own rule (`FaceInSurfaceSense` and the surface normal), ported as written, not
  re-derived.
- **What is read, against PLAN-MCP §1.2.** Faces (a cylinder, a plane; any other surface is recorded and refused in
  Python by name) and edges whose curve is a circle, whole or an arc. Refused by name: an edge on any other curve (a
  line, an ellipse, a spline, …), a vertex, a reference plane or axis, a sketch, anything else. SW-Agent's own
  `component-plane:` form for a reference plane is not produced. A vertex has no measured route
  (`findings.PERSIST_REFERENCE_ROUTE_FOR_VERTICES_ON_2026 = None`).
- **An edge's measured ground is narrower than a face's.** W9d's r3 found **one** circular edge per version, from a
  *mate's* entity (`-2.log:90`, `p24:87`), and that edge's reference survived a reload (`PERSIST_REFERENCE_SURVIVES_RELOAD`,
  5 faces and 1 edge). Read from pywin32 there: `GetCurve`, `IsCircle`, `CircleParams` (on part edges, and on the
  assembly-context mate edge as the prefilter's key, which lost no match on 2024, `p24:97`), `GetEdges`, `GetCorresponding`, `IsSame`,
  `GetPersistReference3`, `GetObjectByPersistReference3`. **Never read on SolidWorks in this form:**
  `IEdge.GetCurveParams2` and `ICurve.Evaluate2` (W9b's probe read them on 2026 only, never 2024), `ICurve.Identity`
  on an edge's curve, and `IEdge.GetTwoAdjacentFaces2` (no probe in this repository has called it). None of them has
  run early-bound in C#. A wrong answer from the first two refuses the edge with a sentence (every point must lie on
  the circle, the parameter range must run forward); from the last only the context goes missing.
- **The edge walk's cost on 2024.** W9d's 2024 run read an edge's key at about 16.7 ms and carried one at about
  10.5 ms (`W9D-PROBES-REVIEW.md:328`): 482 edges took 8 s to prefilter and 5 s to walk whole. Here the 20 s clock
  covers the prefilter's reads, so a part with many more edges is refused at the cap ("nothing is guessed") rather
  than waited on; selecting a cylindrical face instead then gives the same axis.
- **What an edge's numbers mean.** The circle's axis sense is CircleParams', the curve's parameterisation: Python
  treats the axis as a line, and takes which side is out only from the adjacent plane. A whole circle is told from
  an arc by its two ends being one point within 1e-8 m (SolidWorks' resabs) or a millionth of the radius; the arc's
  extent is the angle from start to middle plus middle to end, so it assumes only that the middle of the parameter
  range lies on the edge, and refuses an edge whose two halves turn opposite ways.
- **An edge locator cannot be a mate target yet.** `locators.Locator`, `locators.job_locator` and `jobs/attach.py`
  take a cylinder or a plane, and they are outside this change; `locator_read.locator_from_read` refuses an edge by
  name, and `edge_locator_from_read` makes an `EdgeLocator` that the references read finds again and
  `recheck_locator` judges. Whether SW-Agent's live assembly edit takes a component's circular edge as a mate target
  has not been looked up. The plan's narrowing record (PLAN-MCP, the coordinator's file) should say: faces and
  circular edges are read; edges are not yet attached by.
