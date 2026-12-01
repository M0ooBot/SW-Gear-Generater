# Gear Generator — the MCP server (gear tools for an agent, through SW-Agent)

Carry this out the way `docs/PLAN.md`, `PLAN-HELICAL.md`, `PLAN-BEVEL-INTERNAL.md` and `PLAN-WORKBOOK.md` were carried
out. Read PLAN.md's "For the executing agent" and `HANDOFF-WORKBOOK.md`'s *Rules carried over* first: their conventions
and stop-and-ask triggers apply here, with the changes §0 names. **The first commit is this plan.** Its companion is
SW-Agent's `SPEC/09-extensions.md` (branch `spec/extensions` of the SW-Agent repo), written the same day; where this
plan says "X1" to "X7" it means that spec's phases.

The plan was reviewed and revised on 2026-11-30. The user's answers are recorded in §8.

**Implementation status, 2026-12-01.** M0 passed on SolidWorks 2026 SP0 and 2024 SP5. The spur built twice on each
edition, matched the Python reference, and rebuilt cleanly after the operator changed the tooth count to 40.
The cached 2024 build took 41.397 s against 20.6215 s in Python. The user accepted the 2.007× result and authorized M1.
[M0 findings, timings and reproducible comparisons](FINDINGS-MCP-M0.md)

M1's C# worker builds all nine gear fixtures. On SOLIDWORKS 2026, each matched its Python reference on all
27 checks before and after the tooth edit. SW-Agent verified closure of both parts for seven fixtures. The
bevel and crown cleanup requests reached the host deadline. The live matrix records each 2024 and 2026 result,
including measured volumes, sketch counts, strict build-call comparisons and cleanup receipts.
[Live M1 results and replay commands](../probe/results/csharp/m1/LIVE-QUALIFICATION.md)

In M2 Session A, SOLIDWORKS 2024 built the layout, 20-tooth pinion and 60-tooth wheel. SW-Agent saved the
layout and stopped at its geometry check on the pinion's involute spline. The assembly build, mate, turn and
save steps await a successful first save. [Session A results](../probe/results/csharp/m2/SESSION-A.md) ·
[SW-Agent first-save issue](https://github.com/M0ooBot/SW-Agent/issues/22)

M5 serves five design tools over stdio. Claude Code called `gear_describe` and obtained a 37.5 mm pitch
diameter for a 25-tooth spur with module 1.5 mm. The development registration exposes part operations with
`--live`. Assembly tools additionally require the corresponding host capability evidence for the active
SOLIDWORKS revision. The assembly conversations in §1.4 and §1.5 still need live demonstrations.

For M6, `build.bat mcp` produces the one-file console executable. A private extension preview packages the
five design tools. The SDK verifier accepted the package offline, and the extracted executable passed routed
stdio checks with independent sessions. The live extension release, clean-profile tray installation and client qualification
remain open. [Packaging and SDK verification](M6-PACKAGING.md)

## Context

Today a gearbox reaches SolidWorks two ways: the strip's form (one gear, or a solved pair) and the workbook (a whole
gearbox typed in Excel). Both are driven by a person at this app's window. The user wants a third way: an agent
(Claude, which also has SW-Agent's general SolidWorks tools for reading the user's model) builds any gearbox from a few
primitives, including into an assembly the user already has open. "I selected two holes, put a 3 : 1 spur pair between
them" should be one short conversation.

The pieces exist. Every gear kind is a pure `GearKind` that turns a typed-text `GearSpec` into a `BuildPlan` of plain
data (`GearKind` at `gears/base.py:822`, `BuildPlan` at `:467`; 33 op kinds, `:436-441`). The gearbox model, its checks, its fixes, its phases and its
speeds and torques are pure too (`workbook/model.py`, `checks.py`, `fixes.py`, `geometry.py`, `kinematics.py`). What walks
a plan against SolidWorks is `swbuild.build` (`swbuild.py:635`) through the `SolidWorks` protocol (`swbuild.py:57-168`),
which `swcom.Session` implements over pywin32.

What is new is who drives SolidWorks. SW-Agent owns the SolidWorks connection for every agent: one worker process on
one STA thread, one queue, one write gate with backup, approval and a record of every change. A second driver beside
it is what this plan must not build.

### Decisions made with the user (2026-11-30)

| Question | Decision |
|---|---|
| What is built | **An MCP server for gears.** Its tools let an agent make, place, mesh, attach and check gears. **The agent designs; the server makes no design decision.** It works out consequences (a phase, a centre distance, a sense) and refuses what cannot work, naming the fixes. |
| The interface | **Tools over an in-memory model.** The Excel workbook is not the interface. The workbook stays one input format over the same model. |
| What is reused | The tested Python: `gears/`, the `workbook/` model, checks, fixes, kinematics, and `swbuild`'s planning. |
| Where the server lives | In this repository, in Python. Later it is packaged into SW-Agent as its first **extension**. |
| Who drives SolidWorks | **Only SW-Agent's worker.** The gear server never opens its own COM connection. So the SolidWorks layer is ported to a **C# library**; the maths and the planning stay Python. |
| The desktop app | Keeps its direct pywin32 path, unchanged. |
| How the C# reaches the worker | **Option B:** an installed, versioned library loaded into SW-Agent's worker beside Kit; a job carries **data, not code**. While that is being built, a job may carry source through today's `sw_run_snippet` (Option A). The C# is written as a library from the first day. |
| First step | **Phase 0, a trial:** only what one plain spur gear needs, in C#, through today's `sw_run_snippet` with `newDocument: "part"`. Compared with the Python build. On SolidWorks 2026, then 2024. |
| A mesh is seen to turn | **The turn test runs automatically** as part of every `gear_mesh`, in an assembly the server made and in the user's own, in the same change as the mesh and with no approval of its own. `turnTest: false` skips it (§2.8). |
| Order of work | **"Get a minimum working product through before adding in the full capabilities of the gear generator."** The first version meshes parallel gears (a ring included) and a 90° bevel pair. Every other mesh is refused by name until a later phase (§5). |
| The dimension dialog in phase 0 | SW-Agent's journaled toggle and batch scope for the part-creation route are built before phase 0. **No raw toggle.** |
| Assemblies | **Only through the gate.** SW-Agent gains assembly creation, a live assembly edit and a save of a set; `place`, `mesh` and `attach` wait for them. No second COM connection as a stopgap. |
| Out of scope | Worms, racks, spiral bevel, hypoid. |

Judgement calls (change at review if wrong):

- **A job is a whole build, not a call.** One job makes one document, or one coherent edit to one assembly, start to
  finish inside the worker. Nothing that must happen between two SolidWorks calls is decided in Python (§2).
- **The job is the `BuildPlan`.** The plan's ops already are steps as data; the job format is their JSON (§2.3). No
  second description of a build is invented.
- **The first version ports what the five verbs need and no more.** Update SolidWorks, modes and configurations, the
  user's-work carry and Print files (`swbuild.py` from about line 1300 on, most of the file) are not ported and not
  offered as tools. They stay the desktop app's.
- **No runtime dependency.** The server speaks MCP over stdio with the standard library, as `workbook/xlsx.py` reads
  `.xlsx` with it (PLAN-WORKBOOK, judgement calls). The subset is `initialize`, `ping`, `tools/list`, `tools/call`.
- **Millimetres and degrees in every tool**, with the unit in the field name (`centreDistanceMm`). SW-Agent's own reads
  are in metres (`Kit.Read.Faces`); the server never passes a number through without saying its unit.
- **Positions are in the assembly's frame**, the frame the user sees. No local frames.

### 0. What changes in the house rules

- "Every SolidWorks call is probed" keeps its 2026-11-14 form (*Rules carried over*): the full build first on
  SolidWorks 2026, then probes for what it gets wrong, and one confirming build on 2024 at a phase's end. **Added here:
  a finding proves a call in the language it was measured in.** Every member the C# library calls is proven again in
  C#, early-bound, on both versions, before a tool depends on it (§2.7). pywin32's late binding hides differences that
  early binding shows: a zero-argument method read as a property, typed nulls, by-reference results, an indexed
  property put (`swcom.py:18-25`, `_put_indexed`, `_add_mate5` at `swcom.py:2501`, `place_component`'s `CreateTransform`
  at `swcom.py:2389-2396`).
- **One SolidWorks driver at a time** now also means: while SW-Agent's worker runs a gear job, no pywin32 probe or
  desktop build runs, and the other way round. A reference build by the Python path (phase 0) runs while the bridge
  is idle, and finishes before the C# job is sent.
- This machine is shared and has crashed with two heavy SolidWorks jobs at once: one heavy job at a time, and the
  session that starts one says so first.
- Reviews: an independent Opus subagent reviews each phase's plan and its result, as before.
- Work that changes SW-Agent follows SW-Agent's `AGENTS.md`, not this file.
- **The repository is public** (*Rules carried over*). Every log, result file and kept chat transcript this plan
  commits names a user's document as `<user document N>` and holds no other personal data. That covers M3's logs of
  a user-like assembly and M5's transcripts. **Grants and user paths are replaced as well.** Before M6 a transcript
  holds the grant in its `gear_box {grant}` call, and it is replaced by `<grant>` even after it has expired. A path
  under a user's folder (`C:\Users\<name>\…`, `/home/<name>/…`, `/mnt/c/Users/<name>/…`) is replaced by
  `<user folder>\…`. The box record beside an assembly keeps the assembly's file name only, never its folder.

### Findings: what the code says that the decisions did not expect

Read on 2026-11-30 in both repositories. They are called F1 to F5 below. Each changes a phase; the user's rulings
on them are in §8.

- **F1. Today's agent write routes are for one standalone part.** Isolated creation makes a part only
   (`AgentWritePreflight.cs:35-37`: "requires a new part"); a live edit takes "exactly one independent part target"
   (`:47`), visible, writable, with no external references and referenced by no open document (`:223-243`). There is no
   route that creates an assembly, none that edits an open assembly, and a new part stays untitled until a first
   save, which is tray-approved **per file** (SW-Agent SPEC/06 §3). So `place`, `mesh` and `attach` cannot run through
   SW-Agent until it gains those routes (SPEC/09 X3). `make` can.
- **F2. A snippet is one method body of at most 65,536 characters.** The wrapper must stay "one class with one method"
   (`QuerySource.cs:355-363`), so a snippet cannot declare a class, record or interface, and the limit is
   `VerifiedScriptRequest.MaxCodeLength` (`VerifiedScriptRequest.cs:16`; the same figure in `QueryLimits.cs:27`). A
   library written as a library does not fit that shape. The whole SolidWorks layer does not fit the size either:
   `swcom.py` lines 1290 to 2200 alone are about 50,000 characters and `swbuild.py` 635 to 1200 about 34,000. Even
   the spur trial is near the limit (§4 has the estimate and what is done if it does not fit). Option A therefore
   serves phase 0 and single-call C# probes. From phase 1 the library is loaded from a development folder by the
   worker (SPEC/09 X2).
- **F3. Today the part-creation route has no allowed way to keep the dimension dialog away, and none to hold the rebuild
   off.** The Python build turns `swInputDimValOnCreate` off because `AddDimension2`'s dialog is modal and every later
   call waits on it (`swcom.py:1294-1307`), and holds rebuilds off with `CommandInProgress` (`swcom.py:1260-1266`).
   Under the gate neither has a route on a created part: `Kit.Prefs.With` (`Kit.Preferences.cs:12`) is refused there
   ("The route does not grant changes to application preferences", `AgentWriteAct.cs:297-298`), and `Kit.Batch` takes
   only a `ClosedPartEditor` or a `LivePartEditor` (`Kit.cs:404-414`), which a created document is not. A raw
   `ctx.Sw.SetUserPreferenceToggle` would run (`QueryEmitter.cs:135-142` checks queries only), but it changes the
   user's application preference with no record, and a worker that dies mid-job leaves it changed. With the toggle
   left on, the first `AddDimension2` opens a modal box while SW-Agent holds input off: the job hangs to its deadline
   and costs the worker. **Decided with the user: no raw toggle.** SW-Agent's journaled toggle and batch scope for the
   part-creation route (SPEC/09 X3.4) are built before M0. M0 still opens with a one-dimension probe through that
   toggle, because this is the one kind of call the rules probe before a full build ("a call not used before that
   could hang, raise a dialog, or leave a file or a session damaged", HANDOFF-WORKBOOK:1678-1680).
- **F4. A gear inserted into an assembly must be a saved file that is open.** `AddComponent5` refused a part saved and
   closed, and the build reads back which file the component took (`swcom.py:2202-2226`). So a gear is saved before it
   is placed, and each save is a tray approval until SW-Agent has one approval for a set of new files (X3).
- **F5. The turn test exists only in probes, and it writes to the assembly.** Driving a gear by an angle and reading
   the others is `_temporary_drive`, `_drop_drive` and `_drive_measure` in `src/gear_generator/probe/p8_motion.py`
   (`:2756-2791`) and `_drive` in `p9_turned.py` beside it. `swcom.Session` has no such member, so `check`'s turn test
   is new code in either language. The probe adds a global and an equation to the assembly and an angle mate to the
   layout part's plane, rebuilds, turns, sets back, deletes all three and compares frames. A user's assembly has no
   layout part, and turning moves whatever is mated to the gears. The user wants the test run with every mesh, in
   their own assembly too; §2.8 is how.

---

## 1. The tools

Names start with `gear_` (SPEC/09 requires one prefix per extension). Every description stays under 2,048 characters
(SW-Agent DESIGN §6.2). Results follow SW-Agent's shape: `ok`, a one-line `summary`, then fields; a failure carries
`error: {code, message}` and every sentence the checks wrote. A call that outlasts SW-Agent's 20 s window comes back
`pending` with an id and is polled with `sw_change`, as any SW-Agent tool is; what comes back then is this server's
own result, judged, not the raw job (SPEC/09 X5). Registered directly, before M6, the server holds the call and
sends progress while it waits.

The server holds **the box**: one in-memory `GearboxSpec` per session (`workbook/model.py:216`) plus what was built for
each of its rows (document, path, component and mate names). A tool that makes or places something adds a row; a tool
that checks reads the rows. `gear_box` returns the whole box as JSON and loads one back, so a session that was
compacted or restarted carries on. The box is also written beside the assembly as a sidecar once the assembly has a
path, in `store.py`'s manner.

**What a row is known by.** A title, a component's `Name2` and a mate's name are for people: the user can rename any
of them between two calls. Beside each the box keeps what SW-Agent identifies the thing by: a document's
`documentRef` and the `changeId` that made it, and for a component or a mate the identity SW-Agent's live assembly
edit reports for what a change created (SPEC/09 X3, experiment 3 decides its form). Before a job that uses a row the
server asks SW-Agent to describe it again; a reference that has gone stale refuses the call with a sentence. The
common case is a gear the user closed between `gear_make` and `gear_save`: the row is marked gone, nothing is
guessed from a title, and the tool says to make the gear again.

### 1.1 Design-time tools (no SolidWorks; answered in the server; never queued)

| Tool | Inputs | Returns | Reuses |
|---|---|---|---|
| `gear_describe` | One gear: `kind` (spur, helical, herringbone, bevel), `side` (external, internal), `module`, `teeth` (at most 1,000), `pressureAngleDeg`, `faceWidthMm`, `helixAngleDeg`, `hand`, `profileShift`, `boreMm`, `boreAllowanceMm`, `drive` (round, D; `flat` is taken as D, and the box gives it back as D), `flatMm`, `flank` (involute, arcs), `process` (printed, machined), `nozzleMm`, `allowableMpa` (more than 0), and for a bevel `mateTeeth`, `shaftAngleDeg` | Derived sizes (pitch, outside, root and base diameters, tooth depth, tip thickness, span over k teeth), every warning and error `validate` writes, the tooth rating (printed), the plan in outline (features in order, how many globals, the manual steps) | `spec.GearSpec`, `gears.kind_for`, each kind's `derive` / `validate` / `plan`, `gears/strength.rate`, `gears/span.span`; `gears/__main__.py` is this tool as a command line already |
| `gear_solve_pair` | `centreDistanceMm` (or `coneDistanceMm`), `ratio` (a number, or figures as text: `"3:1"`), `mesh` (external, internal, crossed, bevel), `gearKind` (spur, helical, herringbone; not for bevel), `shaftAngleDeg`, optional `module`, `series`, `minTeeth` and `maxTeeth` (at most 1,000), the helix angle or its range, `pressureAngleDeg`, `faceWidthMm`, `process`, `nozzleMm`, `hands`, `maxRows` | The solver's candidates in its own order: module, teeth, helix angles, profile shifts, centre distance reached, ratio error, contact ratio, tip clearance, printed marks. The agent picks. | `gears/pair.solve_spec` (`pair.py:971`), `shift_for_centre`, `bevel_candidate`, `gears/crossed.py` |
| `gear_box_check` | The box, or a box given inline (shafts with a point and a direction, gears on shafts, meshes) | The report: every error and warning with the gear, shaft or mesh it names; for a centre distance that is off, the fixes ("move shaft S2 to …", "profile-shift both gears by …"); needed and placed centre distance and contact ratio per mesh; each gear's turn (phase) | `workbook/checks.check` (`checks.py:108`), `workbook/fixes.py` (`move_fix`, `shift_fix`, `unshift_fix`), `geometry.layout` / `phases` / `mesh_geometry` |
| `gear_kinematics` | The box, with an input shaft's `speedRpm` and `torqueNm` | Overall ratio; per shaft: speed, direction seen from its plus end, torque; per mesh (printed): the tooth load against what the tooth is rated to take | `workbook/kinematics.solve` (`kinematics.py:114`), `checks.overall_ratio`, `workbook/strength.mesh_strengths` |
| `gear_box` | `get`, or `load` with a box as JSON, or `fromWorkbook` with an `.xlsx` path; until M6 also `grant` with the `minutes` it was minted for (blank 10), and `dropGrant` (§2.6) | The box; whether a grant is held and when it runs out, never the grant | `workbook/model.from_book` for the workbook; `to_sheets` is not used |

### 1.2 SolidWorks tools (each is one or more jobs through SW-Agent)

| Tool | Inputs | What it does | Returns | Gate route (SW-Agent) |
|---|---|---|---|---|
| `gear_make` | A gear as in `gear_describe`, an `id`, optional `partName` | Builds the gear as a parametric part in a new document: globals in the Equation Manager, every dimension linked, rebuilt once, every global read back against the maths | `documentRef` and title, sizes, warnings, strength, the volume read, the kept feature names, `saved: false` | Isolated part creation, exists today; no tray approval |
| `gear_save` | Gear ids, `frame`, or `assembly`; an existing `folder`, given the first time and remembered by the box | Saves the new documents under their planned stems; never over a file (`findings.SAVE_AS_OVERWRITES` is True, so the server refuses an existing path itself, as `swcom.save_as` does) | The paths | First native save: tray approval per file today; one approval for the set after X3 |
| `gear_assembly` | `new` with shafts (id, a point in mm, a direction as three numbers or `Z+` …), or `use` with the `documentRef` or path of an open assembly | New: records the shafts and builds the layout part holding one axis per shaft, as W4 and W5 build it. The assembly document itself is made by the first `gear_place`, with the layout part fixed at its origin, because that needs the layout part and the gear saved (F4). Use: records the user's assembly as the box's assembly and reads its components' frames | New: the layout part's `documentRef` and the shafts. Use: the assembly's `documentRef` and the components found | New: part creation now, assembly creation at the first place (X3). Use: a read |
| `gear_place` | Assembly, a gear id (saved), where: `onShaft` with `atMm` along it, or `atMm` [x, y, z] with `axis` [dx, dy, dz]; `turnDeg`, or `phaseTo` a partner already placed; `hold` (`fixed`, or `turning`: mated to its shaft's axis and held along it) | Inserts the component, puts it on its frame, and turns it so its tooth spaces meet the partner's teeth. In a new gearbox the first place makes the assembly | The component's name, its frame read back, the turn used and why | Live assembly edit; the first in a new gearbox, assembly creation (X3) |
| `gear_mesh` | Assembly, two placed gear ids; `turnTest` (default true), `turnTestDeg` (default 30) | **Checks first**, on the frames read back from SolidWorks: same module and pressure angle, centre distance against the needed one, face overlap, bevel apexes at one point. Refuses with the fixes, changing nothing. In the first version it makes a parallel mesh (a pinion in a ring included) or a 90° bevel pair, and refuses any other by name (§5). Then, in one change: makes the gear mate at the tooth ratio, reads which way it turns its gears, makes it again with the other Flip when it turns them against their mesh, and **runs the turn test** (§2.8): one gear is driven by an angle, every gear of the train is read against the kinematics, and everything is put back. If the test fails, or something that is not one of the box's gears moved and did not return, the mesh fails, SW-Agent removes what the change created, and the result says what moved | The mate's name, ratio, the sense read, whether it was made twice; per gear, turn measured against turn expected; what of the user's was carried along and came back | Live assembly edit (X3): one change, no tray prompt |
| `gear_selection` | Assembly; nothing else (reads what the user has selected), or entity references from an earlier call | For each selected face or edge: its component, what it is (cylinder, plane, circle), its axis or normal **in assembly space, mm**, its radius, and a reference the server can find it by again | The entities; for two cylinders, whether their axes are parallel and how far apart | Read-only job |
| `gear_attach` | Assembly, a gear id, `axis`: a cylinder entity (their hole or shaft); `face`: a planar entity with `offsetMm`; `turnDeg` or `phaseTo`; optionally `meshWith` a gear already placed, with `turnTest` | Inserts the gear; mates its Gear Axis concentric to their cylinder and its Front plane at the offset from their face; leaves it free to turn. With `meshWith`, the mesh checks are made beforehand on the cylinder's axis as read, and the gear mate and its turn test are part of the same change, as in `gear_mesh` | Component and mate names, the frame read back; with `meshWith`, what `gear_mesh` returns | Live assembly edit (X3): one change, no tray prompt |
| `gear_check` | Assembly; `interference`; `turn`: drive one gear by an angle | Interference: every clash with the two gears it is between and its volume. Turn: the turn test of §2.8 on demand, in any assembly, as its own change: after meshes made with `turnTest: false`, or after the user changed something | The clashes; per gear, turn measured against turn expected; what was carried along; that the assembly is now marked modified | Interference: a read-only job, UNPROVEN as one (§2.3). Turn: live assembly edit that must end with no net change (X3) |
| `gear_discard` | A gear id or a `changeId` | Asks SW-Agent to close an unsaved document a build left, or to remove the components and mates one edit made | What was removed, what was kept and why | `sw_cleanup_change`'s route |

A plain face attachment with `phaseTo` requires its own `attachPhase` evidence in the live capabilities
record for the running SolidWorks revision, in addition to `attach`, `read` and `selection`.
It uses the reread cylinder and planar face and checks the placed partner's exact occurrence and current frame.
The worker checks the partner's frame again before insertion, and MCP reports the attached gear's initial angle
from its read-back frame. This evidence covers the phase of a plain face attachment.

What the server never does: choose a module, a tooth count, a shift or a position; apply a fix it offered; save over
a file; close, save or edit a document it did not make, beyond the components and mates a tool call names.

### 1.3 What each kind and mesh is proven for

"Python" is the desktop path as recorded in `findings.py`, the README and HANDOFF-WORKBOOK. **Nothing is proven in C#.**

| | Python, SolidWorks 2026 | Python, SolidWorks 2024 |
|---|---|---|
| Spur, helical, herringbone, internal ring, straight bevel parts; involute and arcs; profile shift | built end to end | built end to end (README, *Driving SolidWorks*) |
| Crown and internal bevel pairs | built whole | **not built whole** (README:866-868) |
| Printed gears: bore allowance, D-flat | shown (34.1.1) | shown (32.5.0) (HANDOFF, printed row) |
| Parallel meshes, a pinion in a ring: gear mate, sense read back, remade when wrong | shown | shown |
| Turned meshes (meeting or crossing shafts) | the read-back rule measured on plain cylinders, meeting axes at 30° to 150°, skew axes at 60° to 120° between the gears' own axes (`findings.py:1127-1146`); W6's gearbox built in full | the rule's probe **not run**; W6's confirming set r1, r5, r3, r6, r8 passed (HANDOFF-WORKBOOK:974-977) |
| Crossed helical, same hand | built (README, *Crossed-axis helical pairs*) | built (README, *Driving SolidWorks*) |
| Crossed helical, **opposite hands** | maths and placement checked; **never built on SolidWorks** (README:504-505) | never built |
| A concentric mate between a cylinder face and an axis | held (probe `shaft_axis_mates`, `findings.py:504-507`); remade from a user's mate by W9d (`CARRY_REMAKE_KINDS`, `findings.py:2209`) | W9d's finding is set equal to 2026's (`findings.py:2211`); the probe's own 2024 run was not looked up for this plan |
| A concentric mate between two axes | **refused by SolidWorks** (`AXIS_CONCENTRIC_REFUSED = True`, `findings.py:510`) | not looked up for this plan |
| Finding a user's face again by a persistent reference | The route was measured on 34.0.0 by a probe that started **from a mate's entity** (`PERSIST_REFERENCE_ROUTE_FOR_FACES`, `findings.py:2174`). `swcom.entity_references` itself says "UNMEASURED as written" (`swcom.py:4019-4033`). `attach` starts from **a face the user selected**, which no probe has done | the 2024 finding is set equal to 2026's (`findings.py:2178`) |
| A turn test | probes only (F5) | probes only |

A gear's own axis and planes are named features the app made (`Gear Axis`, `Mid Plane`; `swcom.py:2319`). The user's
hole has no such name, which is why `attach` goes by a face and a persistent reference.

The user's summary of 2026-11-30 says angled meshes are shown on 2026 only. The repository records a confirming set
on 2024 for W6; what is 2026-only is the probe behind the rule. `gear_mesh` keeps the app's refusal either way: a
turned mesh outside the angles the findings cover is refused with the angle and the range (`swcom.turned_refusal`,
`swcom.py:233`).

**The first version is narrower than this table, by the user's decision** ("get a minimum working product through
before adding in the full capabilities of the gear generator"). `gear_make` builds every kind above. `gear_mesh` and
`gear_attach` mesh parallel gears, a pinion in a ring included, and a bevel pair at 90°. A crossed helical pair, a
bevel pair at another angle and any other turned mesh are refused by name, with the phase that will add them (§5).

### 1.4 Example session A: a pair in a new assembly

1. `gear_solve_pair {centreDistanceMm: 60, ratio: 3, kind: "external", process: "printed", nozzleMm: 0.4}` → rows; the
   agent takes module 1.5, 20 and 60 teeth.
2. `gear_assembly {new: {shafts: [{id: "S1", pointMm: [0, 0, 0], axis: "Z+"}, {id: "S2", pointMm: [60, 0, 0],
   axis: "Z+"}]}}` → the layout part, unsaved.
3. `gear_make {id: "P", kind: "spur", module: 1.5, teeth: 20, faceWidthMm: 10, boreMm: 5, drive: "D", flatMm: 4.5,
   process: "printed"}` and the same for `"W"` with 60 teeth → two unsaved parts, sizes, warnings, ratings.
4. `gear_save {gears: ["P", "W"], frame: true, folder: "C:\\Work\\Reducer"}` → the user approves in SW-Agent's tray:
   once for the three files after X3, three times before it.
5. `gear_place {gear: "P", onShaft: "S1", atMm: 0, hold: "turning"}` → the assembly is made, the layout part fixed in
   it, P on its shaft. Then `gear_place {gear: "W", onShaft: "S2", atMm: 0, hold: "turning", phaseTo: "P"}` → W turned
   so a tooth meets P's space.
6. `gear_mesh {a: "P", b: "W"}` → centre distance read 60.000 against 60.000 needed; gear mate 20 : 60; sense read
   right; then the turn test, in the same change: P driven 30°, W turned −10° as the kinematics say, both back where
   they were, the drive gone.
7. `gear_check {interference: true}` → no clash.
8. `gear_save {assembly: true, folder: "C:\\Work\\Reducer"}` → one more approval, for the assembly.

If SW-Agent's experiment shows an unsaved part can be a component (SPEC/09 X3, experiment 1), steps 4 and 8 become one
save at the end.

### 1.5 Example session B: "I selected two holes, put a 3 : 1 spur pair between them"

1. The agent calls `sw_status` (SW-Agent's): the user's assembly is active, two faces selected.
2. `extension_open {name: "gear-generator"}` (SPEC/09) → the gear tools and the skill.
3. `gear_assembly {use: "<the assembly's documentRef>"}`, then `gear_selection {}` → two cylinders in components
   `Plate-1`: radius 4.000 mm each, axes parallel along [0, 0, 1], 48.000 mm apart; each with the planar face its hole
   opens on.
4. `gear_solve_pair {centreDistanceMm: 48, ratio: 3, kind: "external"}` → module 1, 24 and 72 teeth reaches 48.000
   exactly; module 1.5, 16 and 48 too. The agent chooses, and says why to the user.
5. `gear_describe` for each: a bore of 8 mm with the printed allowance; no warning.
6. `gear_make` twice; `gear_save` into a folder the user names → one tray approval per file (one in all after X3).
7. `gear_attach {gear: "P", axis: <hole 1>, face: <its face>, offsetMm: 2}` and
   `gear_attach {gear: "W", axis: <hole 2>, face: <its face>, offsetMm: 2, phaseTo: "P"}` → two components in the
   user's assembly, each concentric to its hole and 2 mm off the plate, free to turn. The user's assembly is edited in
   memory and not saved.
8. `gear_mesh {a: "P", b: "W"}` → the centre distance is read from the two components as SolidWorks holds them. Had the
   holes been 48.3 mm apart, this is where the refusal comes, with both fixes: move a hole by 0.3 mm (the user's
   part, so the agent asks), or shift both profiles by the amount `fixes.shift_fix` works out. Here it is 48.000:
   the gear mate 24 : 72 is made and its sense read, and the turn test runs in the same change, with no prompt.
   P is driven 30° against the assembly's own plane, W turns −10°, both come back, the drive is removed. A cover the
   user had mated to W's face was carried round and came back too; the result names it. Had it not come back, or
   had W turned the wrong way, the mesh would have failed, SW-Agent would have removed the gear mate, and the result
   would have said what moved.
9. `gear_check {interference: true}` → no clash.

Every step that changes SolidWorks is a change in SW-Agent's record, owned by the agent's session, and can be polled
with `sw_change` and taken back the way SW-Agent says for its route.

---

## 2. The boundary: what runs in Python, what runs in C#

### 2.1 The rule

`swbuild.build` interleaves reads and decisions with writes: it measures the document's trig units before writing a
global, reads every name back before an equation may refer to it, stops at the first failure, reads a gear mate's
sense straight after making it and makes it again with the other Flip, rebuilds once, then checks (`swbuild.py:1-21`,
`:700-755`, `:840-876`, `:1030-1046`). Through SW-Agent, a round trip between two of those steps is a separate job: a
separate place in the queue, a separate gate preflight and checkpoint, and a gap in which the user can act. The sense
read-back must happen before any rebuild (`swcom.py:3036-3037`), so it cannot be a round trip at all.

So:

- **Python decides everything that needs no SolidWorks, before the job.** What to build, the plan, every refusal that
  the plan and the findings can tell (`BuildPlan.check`, `_train_gate`, `_sense_gate`: `swbuild.py:346`, `:896`; they take
  no `sw` already), and both forms of every value that depends on something only SolidWorks knows.
- **C# decides what depends on what SolidWorks just said, inside one job**, by rules that are data-driven and small.
- **Python judges afterwards**, from what the job read: whether to save, what to tell the agent, which sentence.
- **A round trip is used only between jobs that are separate changes anyway**: build, then save; place, then mesh.

### 2.2 Decision by decision

| Decision in the Python build | Where it goes | How |
|---|---|---|
| Trig units: add `sin ( 90 )`, read, delete; pick each global's degree or radian form (`swcom.py:1475-1487`; `expression_for`) | **C#** | The job carries both forms of every expression (`AddGlobal.expression`, `radian_expression`: `base.py:89-92`) and the expected values for both. C# measures and picks. |
| Millimetres: read `swUnitsLinear`, set MMGS, read again (`swcom.py:1356-1368`) | **C#** | As Python. |
| `swInputDimValOnCreate` off for the build, restored after (`swcom.py:1306-1317`) | **C#**, through SW-Agent's journaled toggle | F3. `Kit.Prefs.With`, named in the request (`params.preferences`, SPEC/09 X3.4), journaled and restored if the worker dies. Never a raw toggle (decided). |
| `CommandInProgress` on for the batch, off in `finally`; one rebuild (`swbuild._run`, `:851-876`) | **C#**, through SW-Agent's batch scope | The `Kit.Batch` overload for a created or targeted document (SPEC/09 X3.4). M0's probe also dimensions its sketch without it and records what differs. Never a raw property put. |
| A kept name differs from the one asked: stop (`swbuild._kept`, `:417`) | **C#** | The interpreter's rule; the failure names both. |
| Stop geometry at the first failure; leave the document as it is | **C#** | The result says where it stopped (`stoppedAt`). |
| A curve's ends against where they should be (`swcom.py:1781-1787`) | **C#** | The op carries `start` and `end` already (`base.py:215-216`). |
| A linked dimension named by what SolidWorks kept (`swbuild._link`, `:429`) | **C#** | The interpreter keeps the map and returns it (`dimensions`). |
| Every global's value against the maths; every sketch's definition (`swbuild._verify`, `:1171`) | **C# reads and compares; Python reports** | The job carries the expected values and the tolerance (`VALUE_TOLERANCE = 1e-6`, `swbuild.py:53`). C# returns every value it read as well, so Python can show them. |
| A gear mate's sense: read `Reverse` and the two entities' directions; judge by rule H; wrong, make again with the other Flip; wrong again, stop (`swbuild._settle_sense`, `swcom.gear_mate_sense`, `sense_reading` at `swcom.py:283`) | **C#** | The job carries, per gear mate, `sameSense`, the two planned axes and origins, and whether the axes meet. Rule H is one pure function, ported, and held to Python's by shared test vectors (§2.7). Whether the mesh's angle may be read at all is refused in Python first (`_sense_gate`). |
| Which file a component took (`swcom.py:2219-2224`) | **C#** | As Python. |
| A component's frame read back after the put (`swcom.py:2399-2404`) | **C#** | As Python; the frame is returned. |
| The train's mate check: each mate's status and state, each gear free to turn (`swbuild._check_mates`, `:1155`) | **C# reads; Python judges** | C# returns the raw readings. `_mate_problems` and `_free_to_turn` are changed to take readings, not `sw` (§3). |
| Interference: count, components, volume (`swcom.py:3509`, `:3795`) | **C# reads; Python judges** | `_clashes` and `_interference_lines` (`swbuild.py:3004`, `:3026`) already take the list. |
| Whether a mesh turns: drive one gear, read every gear's turn, compare with the kinematics, put everything back (§2.8) | **C#**, inside the mesh's job | The job carries each gear's expected turn for the step (Python: `kinematics.solve`). C# measures each turn about the gear's own axis by a port of `swbuild.turn_between` (`swbuild.py:1797`), held to Python's by shared vectors, and fails the job on a mismatch. A round trip would make the test a second change. |
| Save only a build with no failures; never over a file (`swbuild.py:750-754`) | **Round trip** | The build job never saves. Python judges the result and, when the agent asks, sends the save as its own change through SW-Agent's first-save route. |
| Mesh checks before a gear mate: centre distance, apexes, crossed angles | **Round trip, then Python** | One read job returns the frames; `checks` and `geometry` judge; only then is the mate job sent. The mate job carries the frames it was judged on, and C# refuses when the live frames differ (the user moved something between). |
| Which SolidWorks call to use where the versions or the probes gave a choice (`findings.py`: `EQUATION_ADD_CALL`, `PLANE_SELECT_ROUTE`, `COMPONENT_FIND_ROUTE` …) | **C#**, from its own findings | §2.7. The job names no route. |

### 2.3 The job

One JSON document, UTF-8, at most 192 KiB (the service frame is 256 KiB, `ServiceProtocol.MaxFrameBytes`).

```json
{
  "schema": 1,
  "job": "part.build",
  "requestKey": "gj-7f3a…",
  "library": { "name": "gear-generator", "minVersion": "0.4.0" },
  "plan": {
    "kind": "spur", "recipe": "A",
    "ops": [
      { "op": "NewPart", "template": "" },
      { "op": "AddGlobal", "name": "Module", "expression": "1.5", "radian_expression": "" },
      { "op": "OpenSketch", "id": "blank", "plane": 1 },
      { "op": "Circle", "id": "OD", "centre": [0, 0], "radius": 16.5, "construction": false },
      { "op": "EquationCurve", "id": "F", "x": "…", "y": "…", "t1": "…", "t2": "…", "start": [14.09, 0.31], "end": [16.4, 1.02] },
      { "op": "CloseSketch", "id": "blank", "name": "Blank Sketch" },
      { "op": "Extrude", "id": "B", "sketch": "blank", "name": "Blank", "depth": 10, "depth_dim": "Width" },
      { "op": "Rebuild" }
    ]
  },
  "expect": {
    "globals": { "degrees": { "Module": 1.5, "Outer Diameter": 33.0 }, "radians": { "Module": 1.5, "Outer Diameter": 33.0 } },
    "valueTolerance": 1e-6
  },
  "senses": {},
  "frames": {},
  "locators": []
}
```

- `ops` is `BuildPlan.ops`, each op as its class name and `base.op_fields` (`base.py:811`), tuples as arrays. Lengths are
  millimetres and angles degrees, as in the plan; the C# library converts to metres and radians at the one place
  SolidWorks is called, as `swcom` does. The two serialisers (Python out, C# in) are held together by fixture files
  (§2.7).
- `NewPart` and `NewAssembly` do not create: the gate makes the document and hands it to the job. A template other than
  the default is refused for now (§8). A `SaveAs` op is never sent.
- `expect` is `plan.values(trig)` for both trig modes (`base.py:483`).
- `senses`: gear mate name → `{sameSense, axisA, axisB, originA, originB, meet}` (what `_settle_sense` takes).
- `frames`: for a mate job, component → the frame the checks were made on.
- `locators`: the user's entities a mate refers to, by id: component, kind, the geometry it must have (axis point and
  direction, radius, or a plane's normal and distance, in assembly mm), and its persistent reference. A mate names
  one as `ext:<id>` beside the plan's own `handle:target` references (`swcom._component_ref`, `:2299`). C# finds the
  entity by the reference, checks the geometry, and refuses on a mismatch; it never picks "the nearest hole".
- A job never cleans up after itself. On a failed step it stops, leaves what it made, and fails (§2.4, §2.5). The one
  thing it always takes out again is the turn test's own drive (§2.8).
- An edit to an assembly names, in the request beside the job, which components may move: the gears this box
  placed (`params.mayChange`, with `params.preserveExisting`, SPEC/09 X3.2). Everything else in the assembly is asked
  to be preserved, so a user's component that the edit left somewhere else fails the change by name.
- `turnTest`, in an edit that makes a gear mate: the gear to drive, the plane it is driven against (the layout
  part's, or `asm:planeN` in a user's assembly), the step in degrees, each gear's expected turn about its own axis,
  and the tolerances. Absent when the caller passed `turnTest: false`.

Job kinds, each run under one SW-Agent route:

| `job` | Document | Route |
|---|---|---|
| `part.build` | a new part | isolated part creation (today) |
| `part.read` | a part | read-only |
| `assembly.build` | a new assembly: layout part inserted, components, mates | assembly creation (X3) |
| `assembly.edit` | an open assembly, the user's or ours: `AddComponent`, `Fix`, `Unfix`, `Place`, `Mate` only; then, when it made a gear mate and carries `turnTest`, the turn test inside SW-Agent's no-net-change scope | live assembly edit with `preserveExisting`, `mayChange` and the scope (SPEC/09 X3.2) |
| `assembly.read` | an open assembly: frames, mates, interference, the selection | read-only. UNPROVEN for interference: nobody has checked that `InterferenceDetectionManager` (options set, `Done()`: `swcom.py:3509-3530`) leaves every document, save flag and selection as SW-Agent's verified read requires. SPEC/09 X3 experiment 6 settles it; if it does not, interference runs as a live assembly edit with no net change. |
| `assembly.turn` | any open assembly with a mesh this box made: the turn test alone, on demand (§2.8) | live assembly edit with `params.expectNoNetChange` (SPEC/09 X3.2) |

### 2.4 What a job returns, and how it lands in the Python model

The result is `swbuild.BuildResult` (`swbuild.py:188-213`) field for field, plus what was read and what was created:

```json
{
  "schema": 1, "job": "part.build", "ok": true,
  "library": { "name": "gear-generator", "version": "0.4.0", "findings": "sha256:…" },
  "solidworks": { "revision": "34.0.0" },
  "document": { "title": "Part3", "path": "", "documentRef": "…" },
  "trig": "degrees",
  "done": ["new part Part3", "trig units measured: degrees", "global \"Module\""],
  "failures": [], "stoppedAt": "",
  "features": ["Gear Axis", "Blank Sketch", "Blank"],
  "dimensions": { "Width@Blank": "D1@Blank" },
  "components": {}, "mates": [], "turnedRound": [],
  "checks": [], "rebuilt": true,
  "read": { "globals": { "Module": 1.5 }, "sketches": { "Blank Sketch": 3 }, "bodies": 1, "volumeMm3": 8123.4 },
  "created": { "documents": ["…"], "components": [], "mates": [], "features": [] },
  "left": "open, unsaved"
}
```

The numbers in both examples are for shape only. `jobs.result` turns this into a `BuildResult` (and, for an assembly,
the `MateState` list), so `log_lines()`, the judging functions and the store's records work on it unchanged. SW-Agent wraps the job's result in its own: the
`changeId`, the route, the artifacts it retained, the queue receipt. The server keeps the `changeId` beside the row
it made, because cleanup and undo are asked for by it.

A result stays under SW-Agent's 20,000-character cap (`ResultText.cs:13`; `ToolDispatcher.cs:136-139` cuts past it
and writes the whole result to a file). `done` comes back as a count and its last lines, and `read.globals` only on
request, unless a step failed. A transport that still gets `truncated: true` reads `fullResultPath` and never treats
the cut text as the result.

A failure has three layers and the server keeps them apart in what it tells the agent:

1. **SW-Agent refused or lost the job** (`preflight_failed`, `user_busy`, `write_busy`, `sw_busy`, `not_confirmed`,
   `timeout`, `sw_lost`): nothing of ours ran, or SW-Agent's report says what did. Passed on with its code.
2. **The job ran and a step failed** (`ok: false`, `failures`, `stoppedAt`): SolidWorks' refusal as a sentence, as
   today. The entry does not return this result; it **throws** SW-Agent's job-failure exception carrying it
   (SPEC/09 X2.8). A normal return is what SW-Agent records as "Created and verified" (`AgentWriteAct.cs:116-135`);
   only an exception takes its retain-and-report path (`:137-151`). In M0, through `sw_run_snippet`, there is no
   such exception yet: the trial throws with a short message and puts the result's lines in `ctx.Log`.
3. **The job ran clean and Python's judgement finds a problem** (a mate over-defined, a gear not free to turn, a
   clash): the sentence `swbuild` writes today.

### 2.5 Partial failure and cleanup

**One owner of cleanup: SW-Agent.** The job removes nothing, and the server never closes a document or deletes a
feature itself. Everything is asked of `sw_cleanup_change` by the `changeId`, which removes only what that change
created and only while it is as the change left it.

- **A new document** (a gear, a layout part, a new assembly) that fails is left open and unsaved, and the result
  names it. SW-Agent retains it as the change's artifact (`artifactRetained`, reported from `Create`,
  `AgentWriteAct.cs:113`, `:127`, `:148`, `:157`). `gear_discard` asks SW-Agent to close it. Closing a created
  assembly, and a part while an assembly is open, need SPEC/09 X3.1's cleanup rule; today's refuses both
  (`AgentDocuments.Cleanup.cs:41-44`).
- **An edit to an assembly** that fails (a step, a mesh that does not turn, a component of the user's left moved)
  stops and fails. What it made so far (components, mates) is in SW-Agent's report under `created`. **Decided with
  the user:** the server asks SW-Agent at once to remove what the failed change created, in the user's assembly and
  in its own, and the tool's result says what was removed, what could not be and why, and what moved. Recovery
  beyond that is the agent's and the user's: cleanup moves nothing back, a component document that was dirty before
  the edit is named as unprotected, and SW-Agent holds the checked copy it took before the edit.
- **The save flag.** An edit that added something and was then cleaned up leaves an assembly that was clean marked
  modified, with nothing different in it; SolidWorks offers no call that clears the flag. The result says so. The
  file on disk is unchanged.
- **A job the worker lost** (deadline, crash): SW-Agent reports and recovers by its own rules. The server reads the
  assembly again (`assembly.read`) before it says anything about what exists, and never sends the job twice: it asks
  SW-Agent for the change by its `requestKey` first (SPEC/06 §2).
- **A save that was not confirmed** leaves the documents open and unsaved; the box says `saved: false` and `gear_place`
  refuses the gear with that sentence.
- **A document the user closed or renamed** between two calls: §1, *What a row is known by*.

### 2.6 Transports: only this changes between Option A and Option B

`jobs/transport.py` has one interface: `run(job, route) -> result`, `poll(id)`, `cancel(id)`.

| Transport | When | How | Whose change is it |
|---|---|---|---|
| **ShimTransport** | Phase 0, and C# probes of single calls | A script (later the server) starts SW-Agent's shim as a subprocess and is an MCP client of it: `sw_run_snippet` with the trial's source as `code` and the job as one string parameter (`params` takes strings, numbers, booleans and string arrays: `SnippetRequest.Bind`), `sw_query`, `sw_change`. A result SW-Agent cut is read from its `fullResultPath`. No change to SW-Agent. | The server's own session, not the agent's. Good enough to prove calls; not for use. |
| **ServiceTransport** | From phase 1 | The service pipe, role `app`. `runExtensionJob` names the installed library and an entry point and carries the job (SPEC/09 X1, X2). The agent's session is named by a **grant**. Once SW-Agent launches the server as an extension (M6) a grant arrives with every tool call. Before that (M1 to M5) the agent asks SW-Agent for one (`sw_grant_service`, offered only while SW-Agent's Developer extensions switch is on) and hands it over with `gear_box {grant}`; that field goes away at M6. | The agent's session, with the extension named beside it. |

The trial's C# is written as functions that take the job and the document and return the result, so moving it from
the snippet into the library is moving text, not rewriting it (§4).

**Where the server runs before M6: on Windows.** ServiceTransport opens SW-Agent's named pipe, which a WSL process
cannot; `gear_save`'s check that a path is free, the sidecar and `gear_box fromWorkbook` all read `C:\` paths. So the
server runs under Windows Python (`python.exe -m gear_generator.mcp`, as `./probe.sh` runs the probes), and a Claude
Code in WSL registers it through interop, the way SW-Agent's own WSL launcher starts its Windows shim (SW-Agent
DESIGN §6.1). ShimTransport starts `SwAgent.Shim.exe --caller windows` from that Windows process. Until SW-Agent
routes the calls (SPEC/09 X5 translates paths for a WSL caller), every path a gear tool takes or returns is a
Windows path, and one that is not is refused with a sentence saying so.

### 2.7 Findings in two languages

- `findings.py` stays what the desktop path reads. It is not edited for C#.
- The C# library has `Findings.cs`: the same constants where they are facts about SolidWorks (enum values, the trig
  default, the angle ranges of a turned mate), and its own where they are routes. Each names the C# probe it came
  from. C# probe results are committed under `probe/results/csharp/sw2026/` and `sw2024/`, and a test holds
  `Findings.cs` to them, as `tests/test_findings.py` holds `findings.py` to `probe/results/latest.json`.
- A C# probe is a small snippet through ShimTransport: one call or one short sequence, on a scratch part the gate
  made, reporting what SolidWorks returned. It reuses the probe list (`src/gear_generator/probe/p1_equations.py` …
  `p4_gear_mate.py`) as its checklist, not its code.
- A constant both languages need to agree on (a mate type, a tolerance) is checked by a Python test that reads
  `Findings.cs` as text.
- **What "proven in C#" means, under the full-build-first rule.** A member is proven in C# on a version when a C#
  build that calls it passed its equivalence there (guard 4 below) with the member in its call log (guard 1). A
  member that could hang, raise a dialog or damage a document or the session is probed alone first, as the rule
  keeps for that kind; F3's dimension is the first such. Nothing else is probed before the build that uses it.
- **Two interpreters of one plan must not drift.** Four guards:
  0. *What each guard covers.* The Python build has two layers: `swbuild` (the rules, over the `SolidWorks`
     protocol) and `swcom.Session` (the COM calls). Guards 2 and 3 hold the first layer's port; they say nothing
     about the second, which is where late and early binding differ. Guard 1 holds the second.
  1. *The call log.* `swcom.call`, `_read`, `_put` and `_put_indexed` (`swcom.py:664-811`) gain an optional log, off
     by default: each COM member reached, with its arguments as plain values. The C# layer's one wrapper logs the
     same. The reference build and the C# build of one spec are diffed call by call, in M0 and at every
     equivalence build. A difference is either a finding with its reason (early binding needs a different
     member or argument) or a fault.
  2. *Fixtures.* For each kind, the plan's ops as JSON, the trace the Python fake records when `swbuild.build` runs
     them (`FakeSolidWorks`, `tests/test_swbuild.py:116`; its `_log`, `:370`), **and what the fake answered each call**
     (the kept names, dimension names and statuses it returns, as `add_mate` at `:783-787`) are written to
     `tests/fixtures/jobs/`. The C# interpreter runs the same ops against a fake that replays those answers and
     must produce the same trace. Without the answers the two fakes could differ and the traces prove nothing.
  3. *Vectors.* `sense_reading`'s cases (`tests/test_swcom_sense.py`) are exported as JSON and run against the C# rule H.
  4. *Equivalence on SolidWorks.* For each kind, once on 2026 and once on 2024: the C# build and the Python build of
     one spec agree in the Equation Manager (texts and values in order), the feature tree (names and types in
     order), each sketch's definition, the body count and the volume (to 1e-6 relative, tightened if the first runs allow),
     and both rebuild clean
     after `"No. of Teeth"` is changed in SolidWorks.
- What a C# probe proves that the database does not hold is written back to SW-Macro-Database as a C# recipe with its
  evidence, in its own commit, by that repository's rules.

### 2.8 The turn test: run with every mesh

**Decided with the user (2026-11-30).** A mesh is not reported made until it has been seen to turn. The turn test
runs automatically as the last part of every `gear_mesh`, and of a `gear_attach` that makes a mesh, in an assembly
this server made and in the user's own alike. `turnTest: false` skips it; the default is true. It asks for no
approval of its own: it is part of the same job, and so the same SW-Agent change, as the mesh it checks, and a live
assembly edit has no tray prompt (SPEC/09 X3.2).

**The steps**, ported from the probe (`p8_motion.py:2756-2791`), run inside the mesh's job after the gear mate is
made, its sense settled, and the assembly rebuilt:

0. Enter SW-Agent's no-net-change scope (SPEC/09 X3.2). It records every component's frame, every mate and the
   equations as they stand now, the new gear mate included.
1. Add a global to the assembly's Equation Manager, holding the drive's angle.
2. Add an angle mate between the driven gear's Top plane and a plane that does not turn, its angle linked to that
   global by an equation. Rebuild.
   - In an assembly this server made, the plane is the **layout part's** Right plane, as the probe measured.
   - In a user's assembly, it is **the assembly's own plane** (`asm:planeN`; the assembly's own planes are selected
     by tree order, `swcom.py:2306-2309`). UNPROVEN as a drive reference: M3 probes it before it builds on it
     (SPEC/09 X3, experiment 7).
3. Set the global to the start angle plus the step (30° unless `turnTestDeg` says otherwise). Rebuild. Read the
   frame of every gear in the train: every gear joined to the driven one through the box's meshes.
4. Set the global back. Rebuild.
5. Delete the equation and the global, then the mate. Rebuild. Steps 4 and 5 run whatever happened in step 3.
6. Leave the scope. SW-Agent reads again and requires that nothing was created, removed or changed since step 0,
   that the equations are equal, and that every component's frame is back where it was, to 1e-9 m and 1e-9 on a
   rotation entry (the 1e-6 mm `place_component` reads back to, `swcom.py:2399-2402`).

**The judgement is inside the job.** The job carries each gear's expected turn about its own axis for the step,
worked out by `kinematics.solve`. C# measures each turn from the frames of steps 0 and 3 (the port of
`swbuild.turn_between`) and compares ratio and direction. A round trip to Python here would end the change before the
test was judged.

**What can happen:**

| Outcome | What the tool does |
|---|---|
| Every gear turned as the kinematics say, and everything came back | The mesh is made. The result lists each gear's turn, measured against expected. |
| A component that is not one of the box's gears was carried round and came back | Not a failure. The result names it (SW-Agent reports it as `returned`), so the user learns what is tied to the gear. |
| The drive could not be made, or it over-defines the train (something in the train is fixed or fully mated) | The mesh fails, saying the train cannot be turned and by what, where SolidWorks says. The sentence names `turnTest: false` for a train that is meant to be held. |
| A gear turned by the wrong ratio or the wrong way | The mesh fails, with the measured and expected turn of each gear. |
| The drive was not fully removed, or a gear did not come back | The mesh fails, naming what is left. |
| A component that is not one of the box's gears moved and did not come back | The mesh fails, naming it with both frames. |

On any failure the job fails, so SW-Agent's change fails, and the server asks SW-Agent at once to remove what the
change created: the gear mate, and for an attach that meshes, its component and mates (§2.5). The result says what
was removed and what moved. **Cleanup moves nothing back.** A component of the user's that did not return stays where
the test left it; it is named, and SW-Agent holds the checked copy from before the change.

**The save flag is outside the promise.** The mesh itself marks the assembly modified; the test adds nothing to that.
A `gear_check {turn}` run alone on a clean assembly leaves it marked modified with nothing different in it, because
SolidWorks has no call that clears the flag, and the result says so.

**On demand.** `gear_check {turn}` runs the same steps as a change of its own, with the whole change under
`expectNoNetChange`: after several meshes made with `turnTest: false`, or after the user changed something.

**Cost.** Three more rebuilds per mesh, and the whole train turns each time. An agent building a long train can
pass `turnTest: false` on all but the last mesh, or run `gear_check {turn}` once at the end.

---

## 3. Reuse map

| Module | Reused as it is | Changed for this plan | Not used by the server |
|---|---|---|---|
| `spec.py` | `GearSpec`, `PairSpec`, the parsers, `default_stem`, `sanitize_stem` | A function from a tool's typed fields to `GearSpec`'s typed text (numbers to the text a person would type) | — |
| `gears/` (`spur`, `helical`, `internal`, `bevel`, `crossed`, `clutch`, `equations`, `landing`, `standards`, `properties`, `span`, `strength`) | Everything: `kind_for`, `derive`, `validate`, `variables`, `plan`, `outline` | — | Sleeves and dogs (`clutch`) are not offered as tools in the first version |
| `gears/base.py` | Every op, `BuildPlan`, `check`, `values`, `describe`, `op_fields` | A JSON form of an op and back, with a test over `OPS` so a new op cannot be left out; `Mate` gains the kinds `concentric` and `face distance` and the `ext:` reference (§2.3) | — |
| `gears/pair.py` | `solve`, `solve_spec`, `shift_for_centre`, `split_shift`, `mesh_angle`, `internal_mesh_angle`, `mesh_warnings`, `tip_clearance`, the three `*_assembly_plan` | The assembly plans take paths and a template and end in `SaveAs`; the server drops the save and the template (§2.3) | — |
| `workbook/model.py` | `Box`, `Shaft`, `Gear`, `Mesh`, `GearboxSpec`, `Gear.gear_spec` | **Where a diagnostic points.** `GearboxSpec.cell` names a workbook cell (`model.py:228`), and without columns falls back to `Gears row 0`. The model gains a locator that is a cell when the box came from a workbook and `gear P` / `shaft S2` / `mesh P–W` when it did not. `from_book` sets the first, the server the second. The workbook's sentences must not change (its tests pin them). | `from_book`'s reader internals, `to_sheets`, `template` |
| `workbook/geometry.py` | `axis_vector`, `family`, `base_frame`, `layout`, `phases`, `place_against`, `turned_against`, `mesh_geometry`, `centre_distance`, `bevel_cuts`, the cylinder gaps | A way in for a gear whose frame was **read from SolidWorks** (attached to the user's hole) rather than worked out from a shaft row: a `Placed` built from a frame | — |
| `workbook/checks.py` | `check` and everything under it, `overall_ratio` | Only through the locator above | — |
| `workbook/fixes.py` | `move_fix`, `shift_fix`, `unshift_fix`, `apply`. An `Edit` already names a shaft or a gear and a key, never a row (`fixes.py:31-39`) | Nothing. `Report.fixes` is keyed by the diagnostic's cell (`checks.py:62`) and follows the locator above. The server returns fixes and never applies one. | — |
| `workbook/kinematics.py`, `workbook/strength.py`, `workbook/planetary.py` | `solve`, `mesh_strengths`, stages and their refusals | — | — |
| `workbook/layout.py`, `workbook/motion.py` | `shaft_layouts`, `layout_plan`, `frame`, `assembly_plan`, `motion_plan`, `motion_assembly_plan`, `mate_name`, `mesh_links`, `parallel_sense` | A plan for **one** placed gear and **one** mesh, cut from `motion_assembly_plan`'s whole-gearbox plan, so `gear_place` and `gear_mesh` send only their own ops | `modes_plan`, sliders, carriers' Update paths |
| `workbook/build.py`, `assess.py`, `gearbox.py` | `check_gear`, `plan_parts`' naming rules | — | Reuse of saved parts, the journal, `_r<n>` revisions, `finish_build`: the workbook's bookkeeping |
| `workbook/xlsx.py`, `schema.py`, `export.py`, `link.py`, `update.py`, `modes.py` | `xlsx` and `schema` only inside `gear_box fromWorkbook` | — | The rest |
| `swbuild.py`, lines 1 to about 1300 | The result types; the gates that take no `sw` (`_train_gate`, `_sense_gate`, `_assembly_rebuild_gate`); `_planned_axes`, `_planned_origins`, `_mated_handles`; `_clashes`, `_interference_lines`; `turn_between` (the reference for the turn test's port) | `_mate_problems`, `_free_to_turn` and `_check_mates` split into a read (stays in `swbuild` for the desktop path) and a judgement over readings (shared). `build`, `_run`, the runners and `_verify` are **ported**, not called. | — |
| `swbuild.py`, the rest | — | — | Update, modes, user's work, carry, Print files |
| `swcom.py` | The pure functions: `axes_parallel`, `own_axes_angle`, `lines_meet`, `turned_refusal`, `sense_reading` (the reference for the port), `rebuild_call` | — | `Session`, `Worker`, `connect`: the server imports none of them. A test fails if `gear_generator.mcp` or `gear_generator.jobs` imports `pythoncom` or `win32com`. |
| `findings.py` | Read by the gates above | — | §2.7 |
| `store.py` | `same_path`, the sidecar's manner | A box record (version 1), separate from the workbook's link record | The link record |
| GUI, `ui_text`, `preview`, `printout`, `theme`, `widgets` | — | — | All |

**The desktop path must not change behaviour.** The third column changes modules the desktop app runs: `swbuild`'s
mate judgement, `model`, `geometry`, `motion`, `layout`, `base`, and `swcom`'s call log. Each change is a refactor or
an addition: the existing suite passes unchanged (its pinned sentences included), and the dry run
(`python -m gear_generator.gears`) is byte-identical before and after for every kind, as PLAN-HELICAL's H0 required.
`_check_mates` and the call log are on the path that talks to SolidWorks, which the fake cannot vouch for, so the
phase that lands them (M2 for the judgement, M0 for the log) ends with one desktop build of a turning gearbox on
SolidWorks 2026, and 2024's confirming build with the phase.

Counted roughly: of `swcom.py`'s 4,537 lines, about 1,300 serve a part build (documents, equations, selecting, sketches,
features) and about 1,500 an assembly with mates (components, frames, mates, gear mates, the sense, interference);
the remainder serves configurations, the user's work, the carry and Print, and is not ported. Of `swbuild.py`'s 10,605
lines, about 500 are the interpreter and its checks, which are ported.

---

## 4. The C# library

`csharp/` in this repository:

| Project | Holds | References | Tested |
|---|---|---|---|
| `GearGenerator.Jobs` | The job and result types; the interpreter over an interface `IGearSolidWorks` (the slice of `swbuild.SolidWorks` the jobs use); the verify rules; rule H; `Findings.cs` | nothing but .NET | On any machine: against a recording fake, the fixtures and the vectors of §2.7 |
| `GearGenerator.Worker` | `IGearSolidWorks` over the SolidWorks interop: the port of `swcom.Session`'s slice; the entry points SW-Agent calls | `GearGenerator.Jobs`, SW-Agent's published `Kit` reference assembly and extension API, the SolidWorks **2024** interop, not embedded (SW-Agent DESIGN §4.1: `EmbedInteropTypes = false`, so `ISldWorks` is one type everywhere) | On Windows with SolidWorks: the C# probes and the equivalence builds |

Rules for the port:

- Early-bound against the 2024 interop. A member newer than 2024 is called late-bound and gated by the running
  revision, as SW-Agent does (DESIGN §3).
- One place converts millimetres and degrees to metres and radians.
- Every refusal is a full sentence naming the feature and what SolidWorks said, as in `swcom`.
- No static state between jobs, no threads, no `async`: a job runs on the worker's STA thread and the library may be
  unloaded after any job.
- Only `ctx.Sw`: the library never attaches, launches, opens by path, saves or closes. Saving is the gate's.
- COM objects made in a job live in a registry keyed by the plan's ids and are released at the job's end, as
  `begin_build` and `end_build` clear `_handles`.

**The phase 0 trial inside this layout.** The trial's code is written in `GearGenerator.Worker`'s style but as
functions with no types of their own (a snippet cannot declare any, F2): the job arrives as a JSON string and
is read with `System.Text.Json.Nodes`, handles live in a dictionary. A small script joins the trial's files into one
snippet body. In phase 1 the same functions become the first methods of the library and gain their types.

**Will it fit?** The Python one plain spur gear exercises is about 37,000 characters of `swcom.py` (lines 1294 to
1995; about 29,000 without docstrings and comments) and about 11,000 of `swbuild.py` (the part runners, `build`,
`_run`, `_verify`). C# says the same in more characters; at 1.3 to 1.5 times that is 50,000 to 60,000 without
comments, against a limit of 65,536. It is at the limit, not safely under it. So:

- The join script strips comments, documentation and blank lines, leaves out everything a plain spur does not call,
  prints the size, and refuses to emit past the limit.
- If it does not fit, in this order: (1) two jobs on one document: a creation job (globals, the blank) and then a
  live edit of the same new part, named by its `doc:` title (the tooth space, the cut, the pattern, the read-back).
  UNPROVEN that the live-edit route takes an untitled part the first job made. (2) SPEC/09 X2's development-folder
  loading brought forward, and the trial run as a library.
- The trial is never made to fit by dropping a check.

---

## 5. Phases

A phase is done when its **Demonstrable** has been seen, on SolidWorks 2026 in full and by one confirming build on
2024, its logs and result files are committed under `probe/results/`, and an independent Opus subagent has reviewed
the phase's plan and its result. "Fake" means this repository's test suite, on Linux.

**A minimum working product first** (the user, 2026-11-30: "get a minimum working product through before adding in
the full capabilities of the gear generator"). M0 to M6 carry one narrow path to the end: every gear kind as a part,
parallel meshes (a pinion in a ring included) and a 90° bevel pair, in a new assembly and in the user's, checked,
served as tools, installed as an extension. What the desktop app can also do is added after that, a phase at a time
(below the table), and is refused by name until then.

| Phase | Deliverable | Demonstrable (the definition of done) | Needs from SW-Agent | Size |
|---|---|---|---|---|
| **M0 trial** | **Step 1, alone:** a probe of one sketch with one dimension on a new part, through SW-Agent's journaled toggle, which shows that the dimension dialog stays away and whether the build needs the batch scope (F3). **Then:** the C# for one plain spur gear: globals with trig-unit detection, a sketch, arcs, the equation-driven involute curve, relations and dimensions, extrude, cut, circular pattern, one rebuild, the read-back. The call log in `swcom` and in the C# wrapper (§2.7). ShimTransport. The job serialiser for those ops. The join script with its size check (§4). A comparison script. | **Before anything:** `sw_status.writeCapabilities.isolatedPartCreation` reads available on each SolidWorks the trial uses, and the running revision is set against SW-Agent's qualification (the route is verified on 34.0.0; 32.5.0 and a 34.1.1 run as unverified revisions if SW-Agent admits them, and the trial stops and says so if it does not). **Step 1** passes with no modal box, and the user's preference reads afterwards as it did before. **Then**, through today's `sw_run_snippet`, `newDocument: "part"`, agent-v1, agent-managed, **no tray approval**: a spur m 1.5 z 25 (bore 10) is built by the C#, and beside the Python build of the same spec it has the same globals with the same texts and values, the same feature names in order, fully defined sketches, one body, the same volume, and it rebuilds clean after `"No. of Teeth"` is set to 40 by hand; the two call logs are diffed and every difference explained. Recorded: compile time and build time through the bridge, first run and a repeat (the worker caches a compilation by its code's hash), against the Python build's time; the snippet's size against 65,536; every C# call's finding. On 2026, then 2024. **If the trial fails,** what is committed is this plan, the trial's source, the probe and comparison results, and a findings note naming the call or the limit that stopped it; no library and no server. **The times** go to the user before M1 starts, and the plan stops and asks if the bridge route took more than twice the Python build's time or more than a minute longer (§8, decision 8). | **X3.4's part-creation half** (the journaled toggle and the batch scope), built in SW-Agent before M0 starts (decided, §8). Otherwise nothing new: an installed SW-Agent with agent-v1 isolated part creation on both versions. | M |
| **M1 the library, parts** | `GearGenerator.Jobs` and `.Worker` for every part op (`Axis`, `LineAxis`, sketches, `RefPlane`, `SweepCut`, `MirrorBody`, `RefPlaneNormal`, `Revolve`, `LoftCut`, `CustomProperty`); the fixtures and vectors; `Findings.cs` and its test; ServiceTransport; `part.build` and `part.read` | Fake: every kind's fixture trace equal in both interpreters. SolidWorks: the equivalence of §2.7 for spur (involute and arcs), a shifted spur, helical, herringbone with a groove, an internal ring, a bevel gear and a crown, a printed gear with a D-flat. No snippet carries the library. | **X1** (a service submits jobs for a session), **X2** (the worker loads the library from a development folder; a job fails by throwing with its result, X2.8) and **X3.4**'s part-creation half, which M0 already has. | L |
| **M2 place and mesh, new assembly** | `assembly.build`, `assembly.edit`, `assembly.read` for our own assembly; the layout part; one gear's and one mesh's plan; the judgement split of `_check_mates`; **the turn test inside the mesh's job** (§2.8: the drive against the layout part's plane, the port of `turn_between` and its vectors); the refusal by name of every mesh the first version does not make; saving as its own step | Fake: the plans and judgements. SolidWorks: session A of §1.4 from a script calling the transport: two parts saved, an assembly with the layout part, both gears turning on their shafts, the gear mate 20 : 60 with the sense read right, and its turn test in the same change: P driven 30° turns W −10°, every frame back, no equation or mate of the drive left. Then a pinion in a ring, where one Flip is wrong and the remake is seen, and the ring turns +10° for the pinion's 30°. Then a bevel pair at 90°. Each compared with the Python build of the same pair (mates, frames, no interference). **A mesh that does not turn right:** with the remake switched off by a test hook, the ring pair made with the wrong Flip fails its turn test, SW-Agent removes the gear mate, and the result gives each gear's measured and expected turn. A crossed pair and a 60° bevel pair are each refused by name before anything is made. | **X3**: assembly creation; live assembly edit with its no-net-change scope and cleanup; one approval for a set of new files. | L |
| **M3 attach, the user's assembly** | **First, a probe:** the turn test's drive against the assembly's own plane (§2.8, step 2). Then `gear_selection`'s read, starting from a face the user selected (no probe has; §1.3); locators and `ext:` references; the concentric and face-distance mates; `mayChange`; `gear_attach`'s plan with `meshWith`; cleanup asked of SW-Agent at once on a failure | On a disposable copy of a small assembly with two holes, opened as a user would have it, dirty, **holding an under-defined component of the user's mated to where a gear will sit**: session B of §1.5 from a script. Afterwards the assembly holds exactly two more components, their mates and the gear mate; every earlier component and mate is as it was (frames, names, suppression, error codes); the Equation Manager reads as before; the assembly's file on disk is unchanged; nothing was saved; no tray prompt was shown for the mesh or its test. The turn test ran in the mesh's change: P 30°, W −10°, the user's component carried round, back, and named in the result. **Failures, each ending with the gear mate removed by SW-Agent and the result saying what was removed and what moved:** a test hook leaves the user's component moved; a component of the user's that fixes the train makes the drive impossible; the wrong Flip with the remake off. A forced failure after the first attach mate: SW-Agent's report lists what was created and cleanup removes exactly that. **The same failure on a clean, saved copy:** afterwards the assembly is marked modified, the result says the edit set the flag, and the file on disk is unchanged. A locator whose hole was moved since it was read is refused. A component the user renamed between two calls is still found by its identity. Committed logs name the fixture's documents by placeholder. | **X3**'s live assembly edit on a user-owned assembly: its checked copy, `preserveExisting` and `mayChange`, the no-net-change scope, its cleanup; experiment 7. | L |
| **M4 check** | Interference as a read job (or, if experiment 6 says it is not one, as an edit with no net change); `gear_check {turn}` on demand (`assembly.turn`: §2.8's steps as a change of their own) | Interference: none in M2's pair; four in the ring pair made with the wrong Flip, as `gear_pairs_check.py` counted (`findings.py:316-321`); every open document, save flag and selection as before the read. Turn on demand, in M2's assembly and in M3's: after two meshes made with `turnTest: false`, one `gear_check {turn}` turns the whole train as the kinematics say; afterwards no equation and no mate of the drive remain, every frame is back within tolerance, and the result says the assembly is marked modified (the flag cannot be put back). | **X3**: the whole-change form of no net change; experiment 6. | M |
| **M5 the MCP server** | `gear_generator/mcp/`: the stdio server, the tools of §1, the box, the sidecar; tool schemas and descriptions; a console entry point and a one-file exe (`build.bat`'s way). The design-time tools need no SolidWorks and can be written beside M1. | Fake: every tool's schema, refusals and sentences; no import of pywin32. Claude Code with the server registered directly (a development registration, not the extension): sessions A and B end to end from a chat, with the transcript kept (document titles replaced by placeholders before it is committed). Every tool description under 2,048 characters. | **X1** for attribution to the chat's session; the grant SPEC/09 gives a service that was not launched by the bridge. | M |
| **M6 the first extension** | `extension.json`, the package (worker library, the server's exe, the skill, the tool list), a release with its checksum; the skill text | Installed from the release through SW-Agent's tray on a clean profile: the publisher and effects shown, confirmed by the user. Claude Code and Codex, Windows and WSL: one catalogue line; `extension_open` shows the tools without a restart where the client honours it; `extension_tools` and `extension_call` run session A where it does not. An approval dialog names Gear Generator. Disable hides it; uninstall removes it. | **X4** to **X7**. | M |

Order and what can run side by side: M0 first and alone. Then M1's C# and M5's design-time half beside SW-Agent's X1
and X2. M2, M3 and M4 can be written and tested on the fake at any time, and shown on SolidWorks only once X3 is in.
M6 last.

**After M6, each its own phase with its own probes, in an order the user sets:** crossed helical pairs of the same
hand; bevel pairs at other shaft angles and the other turned meshes the findings cover; opposite-hand crossed pairs
(never yet built on SolidWorks by either path); sleeves, dogs and modes; changing a built gear's values through its
globals (Update). Until its phase, each is refused by name with a sentence saying it comes later.

Stop and ask the user when: a C# call behaves otherwise than its Python finding and no route in the findings covers
it; a phase needs a SolidWorks that is not running, or needs the one another session is using; SW-Agent refuses a
route this plan assumes; or a decision in the table above would have to change.

## 6. Verification

1. **Linux:** `.venv/bin/python -m pytest` green, with the new `tests/test_jobs_*.py`, `test_mcp_*.py`, the fixture
   round trip, and the test that the server's modules import no COM. `dotnet test` on `GearGenerator.Jobs` green where
   .NET is installed.
2. **M0 on Windows:** the comparison script's report for 2026 and for 2024, committed; the timing table.
3. **Each kind:** the equivalence report, committed per version.
4. **Sessions A and B:** from the script (M2, M3) and from a chat (M5), with SW-Agent's change ids in the log, and a
   look at the result in SolidWorks by a person: the teeth mesh, the pair turns by hand.
5. **Nothing of the user's is touched:** before and after every run on a user-like assembly, the open documents, their
   save flags and their files' hashes are recorded and compared. The one expected difference is the edited
   assembly's own save flag (§2.5), and the report must name it.
6. **Nothing personal is committed:** every committed log, result file and transcript has document titles as
   `<user document N>`.

## 7. Risks

- **The gate has no assembly routes yet.** Three of the five verbs wait on SW-Agent work that is itself new ground
  (checkpointing and verifying a live assembly edit, and the no-net-change scope the turn test needs). The user has
  decided they wait. If that work slips, the server ships `make`, `save` and the design-time tools first; that is
  still useful, and nothing is worked around with a second COM connection.
- **Early binding may differ from what the findings say.** Each difference found costs a probe round. The trial is
  placed first to find the common ones (by-reference results, nulls, arrays, indexed properties) on the cheapest
  build.
- **Two SolidWorks layers.** The desktop path and the C# library can drift. The fixtures, vectors and equivalence
  builds are the guard; they cost a build per kind per version whenever either interpreter changes.
- **Approvals.** Until a set of files has one approval, a five-gear gearbox is five or six tray confirmations.
- **Time.** A snippet's first compile and each job's gate preflight add to every build. M0 measures it; if one gear
  costs much more through the bridge than directly, the user is told the figure before M1 starts.
- **The user in the way.** SW-Agent holds input off during an act and refuses when the user is in a sketch or a
  command (`user_busy`). A build of a twisted, patterned gear can hold SolidWorks for a while; the tool says how long
  the same build took last time.
- **Selection.** Reading "what the user selected" is only true at the moment it is read. `gear_attach` takes entity
  references, never "the current selection", and checks each against its geometry.
- **The turn test writes to the user's assembly on every mesh** (a global, an equation, a mate) and takes them out
  again; the user chose that over being asked to drag. If the removal fails, what is left is named, the mesh fails
  and SW-Agent holds the checked copy. A component of the user's that the turn moved and that did not come back is
  named but not put back.
- **A good mesh can fail its turn test** in an assembly whose train is meant to be held (something fixed, a locked
  shaft). The failure says so and names `turnTest: false`; the mesh is removed in the meantime.
- **The drive against the assembly's own plane is unproven.** If SolidWorks will not hold it, the turn test has no
  reference in a user's assembly and M3 stops and asks.
- **Each mesh costs three more rebuilds**, with the whole train turning. On a large assembly of the user's that is
  time with their input held off.
- **The snippet limit.** The trial is estimated at 50,000 to 60,000 characters against 65,536 (§4). The fallbacks are
  named; the first of them is itself unproven.
- **A hang in M0.** A dimension made with the dialog on holds SolidWorks until the job's deadline and costs the
  worker (F3). The one-dimension probe, through the journaled toggle, exists to find that on a scratch part, in a
  SolidWorks nobody else is using.
- **Opposite-hand crossed pairs** have never been built on SolidWorks by either path. `gear_mesh` refuses one until a
  build has been seen, as the README says today.
- **A second driver by accident.** The hook SW-Agent installs warns about direct COM; this repository's probes are
  direct COM by design. The plan keeps them apart in time (§0).

## 8. Decided with the user (2026-11-30), and what is still open

### Decided

The first six are the user's own answers. The rest were put to the user as recommendations with the offer "the
other 21 I'd settle as recommended" and not objected to: **accepted by default; the user may overrule.**

1. **The dimension dialog in M0.** SW-Agent's journaled toggle and batch scope for the part-creation route are built
   before M0 (SPEC/09 X3.4). No raw toggle. (F3, §2.2, M0.)
2. **Assemblies only through the gate.** SW-Agent gains assembly creation, a live assembly edit and a save of a set
   (SPEC/09 X3). `place`, `mesh` and `attach` wait for them. No second COM connection as a stopgap. (F1, §5.)
3. **Approvals when saving.** One dialog for each set of files saved together, naming each. No standing approval
   for a folder. (§1.2 `gear_save`.)
4. **A failed edit in the user's assembly.** The server asks SW-Agent at once to remove what the failed change
   created, and reports what was removed. Agent-managed recovery is accepted: dirty components are named as
   unprotected, and the assembly is left marked modified. (§2.5.)
5. **The turn test runs automatically**, not refused in the user's assembly: after every `gear_mesh`, and a
   `gear_attach` that makes a mesh, in the same change as the mesh, with no approval of its own; against the
   assembly's own plane in a user's assembly; a failure, or a component that is not a gear left moved, fails the
   mesh and removes it; the save flag is outside the promise; `turnTest: false` skips it. (§2.8.)
6. **A minimum working product first.** M2 stops at parallel meshes (a ring included) and the 90° bevel pair;
   every other mesh is refused by name until a later phase. (§1.3, §5.)
7. **Option A's reach.** *Accepted by default.* The snippet route serves the trial and single-call probes only; the
   worker loads the library from a development folder from M1 on; a trial too big for one snippet is split into two
   jobs before X2 is brought forward. (F2, §4.)
8. **How slow is too slow.** *Accepted by default.* The user sees M0's figures either way; the plan stops and asks
   if the bridge route takes more than twice the Python build's time or more than a minute longer. (M0.)
9. **The desktop app and the C# library.** *Accepted by default.* It keeps pywin32; whether it moves onto the C#
   library is decided after M4, with the drift guards' cost known.
10. **The box on disk.** *Accepted by default.* A sidecar beside the assembly.
11. **Where built gears go.** *Accepted by default.* `gear_save` takes a folder the first time and the box
    remembers it.
12. **A layout part in the user's own assembly.** *Accepted by default.* Not in the first version; a gear in the
    user's assembly mates to their geometry.
13. **A part template other than SolidWorks' default.** *Accepted by default.* Refused until someone needs one.
14. **The MCP subset.** *Accepted by default.* Written by hand, no dependency.

SPEC/09 records the decisions that are SW-Agent's (its own list, same date).

### Still open

Nothing of this plan's own. One question is open in SPEC/09 and touches M6 only: whether Codex acts on
`notifications/tools/list_changed`. Its X6 `codex` case answers it, and the design does not depend on the answer.

## Critical files

- **New:** `docs/PLAN-MCP.md`; `src/gear_generator/jobs/{__init__,model,serialise,result,transport,judge}.py`;
  `src/gear_generator/mcp/{__init__,__main__,server,tools,box,schemas}.py`; `csharp/GearGenerator.Jobs/`,
  `csharp/GearGenerator.Worker/`, `csharp/GearGenerator.Jobs.Tests/`; `probe/csharp/` (the C# probes and the comparison
  script) and `probe/results/csharp/`; `tests/fixtures/jobs/`; `tests/test_jobs_*.py`, `tests/test_mcp_*.py`; later
  `extension/` (the manifest, the skill, the packaging script).
- **Changed:** `gears/base.py` (the JSON form; two mate kinds; `ext:`); `workbook/model.py`, `checks.py`, `fixes.py` (the
  locator); `workbook/geometry.py` (a `Placed` from a frame); `workbook/motion.py` and `layout.py` (plans for one gear and
  one mesh); `swbuild.py` (judgements over readings); `swcom.py` (the optional call log in `call`, `_read`, `_put`,
  `_put_indexed`; nothing else); `store.py` (the box record); `pyproject.toml` (the server's entry
  point); `build.bat`; `README.md`.
- **Reused unchanged:** everything §3 lists in its first column.
- **Not touched:** `swcom.Session`'s members, the GUI, the workbook window, Update, modes, the carry, Print.
