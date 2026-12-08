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

The private design preview has no CAD verbs or verified SolidWorks revisions. Use the CAD candidate below to test native workflows and tray approvals.

## CAD extension release

Build the Windows MCP executable using a PATH limited to Windows system directories and the selected Python installation. For public distribution, filter `VCRUNTIME140.dll` and `VCRUNTIME140_1.dll` out of `a.binaries` in the generated PyInstaller spec before its `EXE` call. The frontend uses the official system x64 Visual C++ Redistributable. Inspect PyInstaller's binary inventory before packaging. The runtime notices include the CPython Windows license, PyInstaller bootloader terms, and the named OpenSSL attribution and license. Build `csharp/GearGenerator.Assembly.Worker/GearGenerator.Assembly.Worker.csproj` in Release against the SW-Agent 0.2.0 references and SolidWorks 2024 interop. The worker output provides the production assembly entries and their Gear Generator dependencies.

```powershell
python tools/package_extension.py --cad `
  --frontend dist/gear-generator-mcp.exe `
  --worker C:/path/to/production-worker-output `
  --license LICENSE `
  --third-party-notices C:/path/to/frontend-runtime-notices.txt `
  --output dist/cad-release
```

Run the 0.2.0 extension package verifier on the resulting ZIP. The Windows packager launches the staged executable and compares its 13 live tool definitions with the source catalogue. The shipped capability record cites the earlier development fixtures. Record the installed candidate's verified SolidWorks revisions only after replaying the native workflow through the tray-installed package.

### Installed beta.2 qualification

On December 7, 2026, the tray-installed `0.4.0-beta.2` ZIP passed Session A on SolidWorks 2024 SP5 (`32.5.0`) through the standard SW-Agent 0.2.0 bridge (`73033956`). The tested archive's SHA-256 was `805833340649d7d08bbc49bb4c510a76a7fea2194775dd9488930d738039e3c7`.

The extension built and first-saved the layout and two parts, placed them on the 60 mm shaft layout, and added the verified 20:60 mate. The turn test measured +30° and −10° and restored the original positions. The static check reported zero interference. The final native save verified the assembly and the extension wrote its gear-box sidecar. A separate check confirmed all three saved part references and found no SolidWorks document health problems.

The beta.1 catalogue also passed design-tool discovery in Windows Codex using `extension_call` and WSL Claude Code using direct tool refresh. The beta.2 package retained that catalogue and its worker DLLs. Its frontend fix compares Windows path and handle timestamps against their own baselines during sidecar publication.

The public `0.4.0` package retains the qualified tool catalogue, application code and five worker DLLs. Its frontend uses the installed Microsoft x64 runtime. A byte comparison checked the frozen code, embedded standard library files and all worker DLLs against beta.2. SW-Agent's 0.2.0 SDK accepted the final package.

The release ZIP's SHA-256 is `cd881844812e602d8d79d92921d5e6828fbc52def97545d33d82b4d276aab7a4`.
