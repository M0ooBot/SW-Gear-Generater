# M6 private design package

This package exercises the SW-Agent extension contract with the fixed design catalogue. `--installed` uses the bridge's `params._meta["sw-agent/call"].sessionLabel` to isolate the box per chat. The process keeps up to 64 routed boxes in memory and evicts the least recently used one when a new session exceeds the limit. Save the JSON returned by `gear_box get` when a design needs to survive eviction or a process restart. The five tools use no service grant. The SDK mandates a managed worker declaration, so the manifest carries the existing read-only `part.read` entry and its managed dependency. No design tool can submit it.

Build the front end with `build.bat mcp` on Windows. Build and review the M1 worker with the SDK and SolidWorks interop inputs described in `csharp/GearGenerator.Worker/GearGenerator.Worker.csproj`. Provide the folder containing `GearGenerator.Worker.dll` and `GearGenerator.Jobs.dll`. The packager includes those two DLLs, plus an explicitly supplied file for the SDK's required `LICENSE` slot. Use a clearly marked validation fixture notice for a private offline verifier run. Distribution requires a licence supplied by the owner.

```powershell
python tools/package_extension.py `
  --frontend dist/gear-generator-mcp.exe `
  --worker C:/path/to/reviewed/worker `
  --license C:/path/to/PRIVATE-FIXTURE-NOTICE.txt `
  --output dist/private-preview
```

The output contains a `gear-generator-0.4.0-dev.1` directory with `gear-generator-0.4.0-dev.1.swext.zip` and its `.sha256` sidecar. Repeated packaging of identical inputs with the same Python and zlib produces identical bytes. The archive records the SHA-256 of every payload file. The script checks both files in a temporary sibling directory and publishes that directory in one atomic move. An existing destination, including an empty directory, is preserved. Use Windows Python with a Windows output path, or use WSL Python with an ext4 output path and the executable on a Windows drive. WSL's mounted Windows drive does not support the required atomic no-replace operation from Linux.

The script starts the actual executable using its manifest command, obtains `tools.json` from `tools/list`, compares it with the current source catalogue, and verifies the routed box state and grant refusal.

## Required offline validation

Treat the archive as validated only after the native SDK check passes. On Windows, use a build from SW-Agent SDK commit `690c69813688414d2b7b12e046d3059c0be14f25` with .NET SDK 10.0.404, Debug configuration and the `win-x64` runtime. The SDK checkout should have the built bridge at `src/SwAgent.Bridge/bin/Debug/net10.0-windows/win-x64`. Place a test workbook on the C: drive so the harness can form its `/mnt/c/…` path. The repository has one at `tests/fixtures/excel-windows/Reducer_12to1.xlsx`.

```powershell
dotnet run --project tools/extension-validation/Validate.csproj --artifacts-path dist/validator-build -- `
  C:/path/to/pinned-sw-agent-sdk `
  dist/private-preview/gear-generator-0.4.0-dev.1/gear-generator-0.4.0-dev.1.swext.zip `
  C:/path/to/Reducer_12to1.xlsx
```

The harness calls `SwAgent.Bridge.Mcp.ExtensionPackageVerifier.Verify`, the tray's actual package verifier. It verifies the archive hashes, the managed worker DLL metadata and declared job type, and the reviewed tool metadata. The harness also calls `SwAgent.Bridge.Mcp.ExtensionToolPayload.Arguments` on all five schemas, uses it to translate the WSL `fromWorkbook` argument, and sends the result to the extracted executable over routed stdio. It checks legacy grant refusal at both boundaries. These checks run offline without launching or changing an SW-Agent profile.

Full M6 still requires a qualified installed SolidWorks catalogue, authenticated service submission under each routed call's grant, and the Session A release run. The private preview has no CAD verbs or verified SolidWorks revisions. The release, clean-profile tray approval and lifecycle, client refresh and fallback qualification, and an approval naming Gear Generator remain open.
