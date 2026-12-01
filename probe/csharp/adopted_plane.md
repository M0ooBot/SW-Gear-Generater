# Assembly-owned plane turn probe

This experiment exercises PLAN-MCP §2.8 step 2. It uses the live assembly edit gate for one temporary angle mate between the pinion's Top plane and the assembly's third root reference plane by feature-tree order. The supported fixture uses the standard assembly Right plane, normal to world +X. The probe expects a 30° pinion turn and a −10° wheel turn on a 20:60 external mesh.

## Build and load

Use Windows Python from the repository root with the matching SW-Agent SDK and SolidWorks 2024 interop. This command builds into a new directory without contacting SolidWorks.

```powershell
python probe/csharp/adopted_plane.py stage --folder C:\scratch\gear-asm-plane-probe --sdk C:\path\to\sdk --interop 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS (2)\api\redist'
```

Enable Developer extensions and map `developmentExtensions."gear-generator-asm-plane-dev"` to `C:\scratch\gear-asm-plane-probe\package` in the intended SW-Agent instance's settings. The package exposes only `assembly.turn`. It compiles copies of the checkout's C# sources. The reader admits `asm:plane3` for an on-demand turn, and the turn's starting-angle calculation uses the assembly frame when that reference is selected. The probe derives new temporary names from the request key. Before creating anything, the overlay refuses an existing mate with the probe's name or any equation mentioning either temporary name. The native selection, mate creation, equation linking, motion sampling, cleanup, and restoration checking are the existing worker code. Keep the package out of release configurations.

## Run one fixture

Use the disposable saved assembly from a successful [M2 Session A run](m2_session_a.py). Leave it open in the same SolidWorks instance with resolved direct part occurrences, the standard unmodified assembly planes, the same active configuration, and the pinion at its Session A pose. The evidence log supplies the saved path and live document and gear identities. A closed and reopened copy would have a different identity and needs fresh receipts.

For a carried-component trial, use a separate Session A scratch run. Add a resolved, under-defined user occurrence referencing a clean saved part. Mate it so it follows the pinion's rotation without restricting the two-gear train, and leave the assembly dirty. Use a top-level selection before submitting if you want to exercise nonempty selection restoration. Pass the added occurrence's exact `Name2` to `--expect-carried`. The ordinary Session A run without this addition is initial evidence of the plane route.

Capture fresh full `sw_status` for the same attachment. Run the probe serially, with no other SolidWorks jobs or user interactions while the change runs. Use a new private JSONL path for evidence.

```powershell
python probe/csharp/adopted_plane.py live --confirm-disposable-assembly --instance <instance> --owner-token-file <owner.token> --grant-file <new-grant-file> --status <status.json> --package-pin C:\scratch\gear-asm-plane-probe\package-sha256.json --session-a <session-a.jsonl> --assembly <absolute-Session-A.sldasm> --evidence <new-private-result.jsonl>
```

After the driver reports its connection, mint a service grant for `gear-generator` covering `edits-open-document` from the owning MCP session. Put it in the driver's grant file. The driver verifies and records the staged manifest and worker DLL hashes from `--package-pin`. These are hashes of the files on disk. Point the development extension mapping at that exact staged folder, and recycle the qualification worker if it already loaded a previous package. The service receipt identifies the extension and entry but does not attest to the loaded DLL bytes. It requires the active configuration from Session A's saved-assembly read. It uses the ordinary `agent-v1`, `agent-managed` live edit with `expectNoNetChange`, `preserveExisting` and an empty `mayChange`. It cancels if a tray confirmation is observed and records every receipt it polls. Never approve a tray request for this probe.

A passing receipt corroborates the two signed turns, original frames, equations, mates and selection, the unchanged saved files checked by SW-Agent, the expected assembly save-flag transition, and document health. The carried-component trial also requires the named occurrence in SW-Agent's returned-motion evidence. The file stays unsaved. The probe logs failures and gate findings while leaving the checked copy and any recovery decisions with the coordinator. If a request times out, its log names the pending job or request to recover before starting another live job.

The experiment still needs real SolidWorks evidence for both qualified revisions and the dirty carried-component fixture. It covers standard plane 3 and an on-demand edit. Enabling the user assembly mesh path, testing a fixed train and wrong Flip, and qualifying the complete Session B attach workflow remain separate work.
