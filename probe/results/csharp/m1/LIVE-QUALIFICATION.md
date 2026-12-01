# M1 live qualification, 2026-12-01

The first three C# fixture and SolidWorks revision pairs passed the formal M1 comparison against the corresponding committed Python reference. Each pair includes a production build and independent read, a second build with an isolated 25 → 40 tooth edit and an independent read, and verified cleanup of both C# parts. The full M1 matrix remains open.

| SolidWorks and fixture | Plan | C# volume at 25 → 40 teeth (mm³) | Fully defined sketches at 25 → 40 | Formal comparison | Strict build calls, Python / C# / aligned | Cleanup |
|---|---|---:|---:|---|---|---|
| 2024 (32.5.0), [involute spur](sw2024/reference/README.md) | 82 ops, `2cbcfda72d405735e631e47cbf823b06fa803374b4a346980e6d4a1b65160997` | 9716.68539262591 → 26629.144111984133 | 3 → 3 | equivalent, 27/27 | 2111 / 2109 / 2104 | 2/2 closed |
| 2026 (34.0.0), [helical](sw2026/reference/README.md) | 104 ops, `092870018b2119375b34b25b4699f65d5aabcb58e1f997da2a09cb3e0e824b7e` | 11153.102041908509 → 30340.914265135758 | 4 → 4 | equivalent, 27/27 | 2976 / 2974 / 2969 | 2/2 closed |
| 2026 (34.0.0), [arc spur](sw2026/reference/README.md) | 103 ops, `c8a34c2e1c640fc65b5684c634fd7f00af18c257ec0c496f019df7ba91b8fd6d` | 9741.823425042818 → 26687.34602870862 | 3 → 3 | equivalent, 27/27 | 2564 / 2562 / 2557 | 2/2 closed |

Both sides had one solid body at each tooth count. Equation texts and values, feature names and types in order, and feature error codes agreed with Python. The as-built volumes differed from Python by at most 1.872e-16 relative. The post-edit volumes were equal. The edited C# parts read back 40 teeth with no feature errors or pending rebuild. The dimension-input toggle read off → off → off on 2024 and on → off → on on 2026.

Each independent read was bracketed by two observations of the same document identity, state and update stamp left by the change. The isolated change, its read and both observations shared one grant. The production build's internal read agreed with its independent read and corroborated the isolated build's baseline. All six build receipts report bystander preservation and no native save. Each cleanup receipt matched its original change and artifact, reached `verified` on the `owned-untitled-part-close` route after a checked recovery copy, and recorded the artifact closed.

Each row's call counts apply to both the production build receipt and the isolated build log. At zero argument tolerance the strict ledger explained seven differences per log, with zero unexplained differences and zero signed-zero differences. See the [32.5.0 ledger](call-differences-32.json) and [34.0.0 ledger](call-differences-34.json). Guard 1 compares the build phase. The read and edit phases supply separate measurements.

| Fixture | Python build (s) | C# production build via bridge (s) | C# isolated change via bridge (s) | C# independent post-edit read via bridge (s) | C# isolated build worker (s) |
|---|---:|---:|---:|---:|---:|
| Involute spur, 2024 | 18.749 | 47.529 | 45.398 | 11.268 | 13.325 |
| Helical, 2026 | 34.964 | 79.622 | 95.590 | 21.297 | 35.919 |
| Arc spur, 2026 | 32.478 | 63.451 | 73.500 | 25.345 | 24.052 |

The bridge times are client wall-clock measurements. M1 sets no timing threshold.

## Staged provenance

All three rows used the same development packages built with .NET SDK 10.0.404. The before- and after-run file measurements agreed with each other and the stage summary. The Jobs and Worker DLLs were byte-identical across the two packages. These measurements establish the staged bytes. Development receipts do not attest to the bytes loaded by the worker.

| Staged file | SHA-256 |
|---|---|
| Production manifest | `347385dce5b93d6106c03c1e0575770b5f54daea955aa8e14deb4af8d4af0515` |
| Isolated-edit manifest | `61146018cb4c871a7eafc519705ef571495a2fcbc11b4193c40031036639ca18` |
| `GearGenerator.Jobs.dll` | `a00f0648d107d21ce4318991c791eaddd4ab46de9bdb84ed2efcef148ae72b3a` |
| `GearGenerator.Worker.dll` | `f206aa519e3fe63fb2351242d08998ca6ac9cbef8da9ad141d92d91bc2053467` |
| `GearGenerator.Qualification.dll` | `726c9f68dfd81bc0634291690ac110207e5fbf00fb8a8df9e4cd191ad9e2cdd9` |

The staged source inventory includes these files, which changed from the preceding package. The digests identify the files directly because checkout HEAD by itself does not pin a staged source tree.

| Source file | SHA-256 |
|---|---|
| `Entries.cs` | `260de7ee4509c6ffa39b12cf6287c4d3e1bc1918e20628b90480a61aa28a6c17` |
| `IsolatedEditEntry.cs` | `7f49015d53b37c9fd1f4cf8ea55f4463eeba0e571bb7573d6a77d8a853e26798` |
| `IsolatedEditRules.cs` | `3c2870e25965de635695b87e8c0286009252a4e95f64773cecb90b2af15854d7` |
| `IsolatedReadSolidWorks.cs` | `90900e6bd69554bc112e0939567f5336c93f92ceca442579446c7617a7a4dc98` |

## Further runs with the reviewed cleanup build

Three additional fixtures passed all 27 geometry, edit, and evidence checks on SolidWorks 2026 SP0 (34.0.0). For each fixture the production and isolated build logs independently matched the same Python reference. Seven differences per log were explained by the 34.0.0 ledger. Both comparisons recorded zero unexplained differences and zero signed-zero differences. The cleanup results below come from the separate SW-Agent change receipts for the same artifacts.

| 2026 fixture | C# volume at 25 → 40 teeth (mm³) | Strict build calls, Python / C# / aligned | 25-tooth part | Edited 40-tooth part |
|---|---:|---:|---|---|
| Shifted spur | 3061.794588 → 14365.602938 | 2116 / 2114 / 2109 | Closed | Closed |
| Printed D-flat spur | 9885.437931 → 26887.389602 | 2155 / 2153 / 2148 | Closed | Closed |
| Involute spur | 9717.124999 → 26643.138526 | 2111 / 2109 / 2104 | Closed | Retained |

All three edited parts contained one solid and three fully defined sketches. The involute spur's cleanup stopped in preflight when SW-Agent could not prove that the edited solid occupied its original native region. The geometry comparison with Python passed independently. The creating worker retained that particular artifact. [SW-Agent cleanup build](https://github.com/M0ooBot/SW-Agent/commit/77dc58d) · [Cleanup issue](https://github.com/M0ooBot/SW-Agent/issues/21)

### Involute spur retests

On 2024 SP5 the reviewed cleanup host at `77dc58d` built and read both tooth counts, passed all 27 comparisons and closed both parts. On 2026 SP0 the original 40-tooth refusal reproduced on two fresh captures of the same untouched solid. Each had 323 faces, 962 edges and 640 vertices. SolidWorks returned no coincidence transform in either direction. The two directed cuts both returned empty and each intersection returned one solid with matching topology.

A fresh 2026 run using the [owned-part cleanup change](https://github.com/M0ooBot/SW-Agent/commit/068ed72) built and read the 25-tooth gear, independently rebuilt and edited the second gear to 40 teeth, and closed both through SW-Agent. It passed all 27 comparisons and both strict call logs had zero unexplained differences. This run used the [gear worker at d3f67c2](https://github.com/M0ooBot/SW-Gear-Generater/commit/d3f67c2).

## Offline replay

The commands below use the private receipts and staged measurements, with the variables set to the corresponding inputs for one row. Run them from the repository root with a new output location. For 2024 use `edition=2024`, `fixture=spur_involute`, `major=32`. For 2026 use `edition=2026`, `major=34`, and `fixture=helical` or `fixture=spur_arcs`.

```sh
python probe/csharp/m1_references.py extract --edition "$edition" --out "$out/reference"
ref="$out/reference/$fixture.json"
ledger="probe/results/csharp/m1/call-differences-$major.json"
python probe/csharp/qualification/isolated_edit.py evidence --fixture "$fixture" \
  --job "$isolated_job" --isolated "$isolated_receipt" --read "$edited_read" \
  --read-observations "$edited_before" "$edited_after" \
  --staged "$staged_measurements" --edit-log "$edit_worker_line" \
  --production-job "$production_job" --production-build "$production_build" \
  --production-read "$production_read" --production-observations "$production_before" "$production_after" \
  --python-reference "$ref" --out "$out"
python probe/csharp/m1_calllog.py --differences "$ledger" \
  --evidence "$fixture" "$ref" "$out"/m1-csharp-ingate-*.json \
  --wire "$fixture" "$isolated_receipt" \
  --receipt "$fixture" "$ref" "$production_job" "$production_build" --out "$out/strict.json"
python probe/csharp/parts_qualification.py compare "$ref" "$out"/m1-csharp-ingate-*.json \
  --differences "$ledger" --out "$out/comparison.json"
```

The plain Python reference SHA-256 hashes are `e71d472e58717817968be90e065e85d333078bdc0d504ef240b2e10fde902305` (2024 involute spur), `a8b3236d7b91dc699768463ea31868fcec9322df05bb92fd8ef82677eafd63bd` (2026 helical), and `2c075bd21548fa0c651bf2deedf1af14da421f9a02484eae9ceec4292b9c4965` (2026 arc spur). Keep the raw receipt JSON for the strict comparison so the reader can preserve signed zeros. To check teardown, match each cleanup request's original change and artifact to the creating receipt and verify the final outcome and artifact disposition in the cleanup report.

The successful edit's four COM calls are in the worker's `script.progress` line. It records the indexed equation write and read-back, `ForceRebuild3(false)` returning true, and the evaluated value 40. SW-Agent's receipt carries the production build result. The worker line is linked by request key and document title, because the worker's act-job identity is absent from the receipt. The separately receipted and observed post-edit read establishes the resulting state. See the [isolated-edit probe](../../../csharp/qualification/README.md).
