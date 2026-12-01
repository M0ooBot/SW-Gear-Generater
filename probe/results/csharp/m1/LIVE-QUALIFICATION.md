# M1 live qualification, 2026-12-01

The live C# runs on SolidWorks 2026 SP0 (34.0.0) and SolidWorks 2024 SP5 (32.5.0) use a production build, a separately built part with an isolated tooth-count edit, and an independent read of each part. The table records the observed edit, the formal comparison with the committed Python reference for the same release, and the cleanup outcome for each part. All nine fixtures on each release passed the geometry and build-call comparisons. The cleanup column records each separate outcome. [2026 Python references](sw2026/reference/README.md) · [2024 Python references](sw2024/reference/README.md)

| SolidWorks | Fixture | Teeth, as built → edited | C# volume (mm³), as built → edited | Fully defined sketches, as built → edited | Formal comparison | Strict build calls, Python / C# / aligned | Cleanup, production / edited |
|---|---|---:|---:|---:|---|---|---|
| 2026 | Involute spur (`spur_involute`) | 25 → 40 | 9717.124999 → 26643.138526 | 3 → 3 | Equivalent, 27/27 | 2111 / 2109 / 2104 | Closed / closed |
| 2026 | Arc spur (`spur_arcs`) | 25 → 40 | 9741.823425 → 26687.346029 | 3 → 3 | Equivalent, 27/27 | 2564 / 2562 / 2557 | Closed / closed |
| 2026 | Shifted spur (`spur_shifted`) | 14 → 29 | 3061.794588 → 14365.602938 | 3 → 3 | Equivalent, 27/27 | 2116 / 2114 / 2109 | Closed / closed |
| 2026 | Printed D-flat spur (`printed_dflat`) | 25 → 40 | 9885.437931 → 26887.389602 | 3 → 3 | Equivalent, 27/27 | 2155 / 2153 / 2148 | Closed / closed |
| 2026 | Helical (`helical`) | 25 → 40 | 11153.102042 → 30340.914265 | 4 → 4 | Equivalent, 27/27 | 2976 / 2974 / 2969 | Closed / closed |
| 2026 | Grooved herringbone (`herringbone_grooved`) | 25 → 40 | 23116.198829 → 63706.172858 | 5 → 5 | Equivalent, 27/27 | 3778 / 3776 / 3771 | Closed / closed |
| 2026 | Internal ring (`ring_internal`) | 60 → 75 | 18161.987708 → 22373.424274 | 2 → 2 | Equivalent, 27/27 | 2088 / 2086 / 2081 | Closed / closed |
| 2026 | Bevel (`bevel`) | 20 → 35 | 4006.232712 → 11980.732076 | 4 → 4 | Equivalent, 27/27 | 3702 / 3700 / 3695 | Timed out / timed out |
| 2026 | Crown (`crown`) | 40 → 55 | 13274.792294 → 23157.080499 | 4 → 4 | Equivalent, 27/27 | 4085 / 4083 / 4078 | Timed out / timed out |
| 2024 | Involute spur (`spur_involute`) | 25 → 40 | 9716.685393 → 26629.144112 | 3 → 3 | Equivalent, 27/27 | 2111 / 2109 / 2104 | Closed / closed |
| 2024 | Arc spur (`spur_arcs`) | 25 → 40 | 9741.254204 → 26687.359259 | 3 → 3 | Equivalent, 27/27 | 2564 / 2562 / 2557 | Closed / closed |
| 2024 | Shifted spur (`spur_shifted`) | 14 → 29 | 3060.611676 → 14355.726407 | 3 → 3 | Equivalent, 27/27 | 2116 / 2114 / 2109 | Closed / closed |
| 2024 | Printed D-flat spur (`printed_dflat`) | 25 → 40 | 9884.935024 → 26873.331243 | 3 → 3 | Equivalent, 27/27 | 2155 / 2153 / 2148 | Closed / closed |
| 2024 | Helical (`helical`) | 25 → 40 | 11153.059598 → 30340.872280 | 4 → 4 | Equivalent, 27/27 | 2976 / 2974 / 2969 | Closed / closed |
| 2024 | Grooved herringbone (`herringbone_grooved`) | 25 → 40 | 23116.113624 → 63706.087642 | 5 → 5 | Equivalent, 27/27 | 3778 / 3776 / 3771 | Closed / closed |
| 2024 | Internal ring (`ring_internal`) | 60 → 75 | 18158.570041 → 22368.499056 | 2 → 2 | Equivalent, 27/27 | 2088 / 2086 / 2081 | Closed / closed |
| 2024 | Bevel (`bevel`) | 20 → 35 | 4006.232712 → 11980.732076 | 4 → 4 | Equivalent, 27/27 | 3702 / 3700 / 3695 | Timed out / timed out |
| 2024 | Crown (`crown`) | 40 → 55 | 13274.792294 → 23157.080499 | 4 → 4 | Equivalent, 27/27 | 4085 / 4083 / 4078 | Timed out / timed out |

The seven spur, helical, herringbone and ring fixtures on each release completed the live checks through verified closure of both test parts. Bevel and crown passed the geometry and build-call checks on both releases.

Each strict result shown records seven differences explained by the ledger, zero unexplained differences and zero signed-zero differences. For equivalent rows the counts apply independently to the production and isolated build logs. Guard 1 compares the build phase. The independent reads and the tooth edit supply separate measurements. [32.5.0 ledger](call-differences-32.json) · [34.0.0 ledger](call-differences-34.json)

## Initial three-run sample

The initial 2024 involute spur and 2026 helical and arc spur runs all used a 25 → 40 tooth edit. Their plan digests and operation counts are below.

| SolidWorks and fixture | Plan |
|---|---|
| 2024 involute spur | 82 ops, `2cbcfda72d405735e631e47cbf823b06fa803374b4a346980e6d4a1b65160997` |
| 2026 helical | 104 ops, `092870018b2119375b34b25b4699f65d5aabcb58e1f997da2a09cb3e0e824b7e` |
| 2026 arc spur | 103 ops, `c8a34c2e1c640fc65b5684c634fd7f00af18c257ec0c496f019df7ba91b8fd6d` |

Both sides had one solid body at each tooth count. Equation texts and values, feature names and types in order, and feature error codes agreed with Python. The as-built volumes differed from Python by at most 1.872e-16 relative. The post-edit volumes were equal. The edited C# parts read back 40 teeth with no feature errors or pending rebuild. The dimension-input toggle read off → off → off on 2024 and on → off → on on 2026.

Each independent read was bracketed by two observations of the same document identity, state and update stamp left by the change. The isolated change, its read and both observations shared one grant. The production build's internal read agreed with its independent read and corroborated the isolated build's baseline. All six build receipts report bystander preservation and no native save. Each cleanup receipt matched its original change and artifact, reached `verified` on the `owned-untitled-part-close` route after a checked recovery copy, and recorded the artifact closed.

| Fixture | Python build (s) | C# production build via bridge (s) | C# isolated change via bridge (s) | C# independent post-edit read via bridge (s) | C# isolated build worker (s) |
|---|---:|---:|---:|---:|---:|
| Involute spur, 2024 | 18.749 | 47.529 | 45.398 | 11.268 | 13.325 |
| Helical, 2026 | 34.964 | 79.622 | 95.590 | 21.297 | 35.919 |
| Arc spur, 2026 | 32.478 | 63.451 | 73.500 | 25.345 | 24.052 |

The bridge times are client wall-clock measurements. M1 sets no timing threshold.

## Staged provenance

The 2024 involute spur and the 2026 helical, arc spur, shifted spur and printed D-flat runs used the earlier development packages. The other runs used the packages identified below by worker source revision `d3f67c2`. The Jobs and Worker DLLs were byte-identical across the production and isolated-edit packages in each group. The file measurements identify the staged bytes. Development receipts do not attest to the bytes loaded by the worker.

| Staged file | Earlier SHA-256 | SHA-256 with worker source at `d3f67c2` |
|---|---|---|
| Production manifest | `347385dce5b93d6106c03c1e0575770b5f54daea955aa8e14deb4af8d4af0515` | `30871fdb5c133b18c7a6172243e04d4bbeefd7273c596efb9f44f6bd823b3930` |
| Isolated-edit manifest | `61146018cb4c871a7eafc519705ef571495a2fcbc11b4193c40031036639ca18` | `61146018cb4c871a7eafc519705ef571495a2fcbc11b4193c40031036639ca18` |
| `GearGenerator.Jobs.dll` | `a00f0648d107d21ce4318991c791eaddd4ab46de9bdb84ed2efcef148ae72b3a` | `f75c4c655863eaf726586241d7e03c89d0af87ab99b7213585ef0147b97e4dc1` |
| `GearGenerator.Worker.dll` | `f206aa519e3fe63fb2351242d08998ca6ac9cbef8da9ad141d92d91bc2053467` | `c6690602b358eccb0a47a691a2ae2b182846f629c5420a180adad900c4d4c6d2` |
| `GearGenerator.Qualification.dll` | `726c9f68dfd81bc0634291690ac110207e5fbf00fb8a8df9e4cd191ad9e2cdd9` | `083d9f11765d5e5edcc00c946c5610a474c5d66deb5875c292a3a8d43da5bbbc` |

The earlier development packages were built with .NET SDK 10.0.404. Their staged source inventory includes these file digests.

| Source file | SHA-256 |
|---|---|
| `Entries.cs` | `260de7ee4509c6ffa39b12cf6287c4d3e1bc1918e20628b90480a61aa28a6c17` |
| `IsolatedEditEntry.cs` | `7f49015d53b37c9fd1f4cf8ea55f4463eeba0e571bb7573d6a77d8a853e26798` |
| `IsolatedEditRules.cs` | `3c2870e25965de635695b87e8c0286009252a4e95f64773cecb90b2af15854d7` |
| `IsolatedReadSolidWorks.cs` | `90900e6bd69554bc112e0939567f5336c93f92ceca442579446c7617a7a4dc98` |

## Reviewed revisions and cleanup

The runs staged from worker revision `d3f67c2` used SW-Agent cleanup host `068ed72`. The worker revision passes a native null component when reversing sweep twist in a part. The 2026 ledger adds rules for the exact herringbone sweep signatures at `71755d6` and the bevel and crown null selection callouts at `f80a46e`. [Worker revision](https://github.com/M0ooBot/SW-Gear-Generater/commit/d3f67c2) · [Herringbone ledger revision](https://github.com/M0ooBot/SW-Gear-Generater/commit/71755d6) · [Bevel and crown ledger revision](https://github.com/M0ooBot/SW-Gear-Generater/commit/f80a46e)

On the earlier cleanup host at `77dc58d`, the edited 2026 involute spur was retained when cleanup could not prove that the solid occupied its original native region. Two fresh captures of that same solid each had 323 faces, 962 edges and 640 vertices. SolidWorks returned no coincidence transform in either direction. Both directed cuts returned empty and each intersection returned one solid with matching topology. A fresh run with the revised owned-part cleanup host at `068ed72` verified closure of both parts. The table records this later run. The 2024 confirmation on the reviewed earlier host also verified closure of both parts. [Earlier cleanup host](https://github.com/M0ooBot/SW-Agent/commit/77dc58d) · [Revised cleanup host](https://github.com/M0ooBot/SW-Agent/commit/068ed72) · [SW-Agent cleanup issue #21](https://github.com/M0ooBot/SW-Agent/issues/21)

Eight cleanup requests reached SW-Agent's 120-second deadline. On SOLIDWORKS 2026, all four bevel and crown receipts recorded a partial outcome during the action. On SOLIDWORKS 2024, both bevel requests failed during backup and both crown requests recorded a partial outcome during the action. None of the eight receipts verified closure. After the final 2024 request, the host was ready and idle with its seven original documents and the four test parts still open. The geometry and call comparisons use the separate build and read receipts.

## Offline replay

Run these commands from the repository root with a new output location and the private receipts and staged measurements for one row. Use the fixture ID in the table. For 2024 use `edition=2024` and `major=32`. For 2026 use `edition=2026` and `major=34`.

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

The plain Python reference SHA-256 hashes for the initial sample are `e71d472e58717817968be90e065e85d333078bdc0d504ef240b2e10fde902305` (2024 involute spur), `a8b3236d7b91dc699768463ea31868fcec9322df05bb92fd8ef82677eafd63bd` (2026 helical), and `2c075bd21548fa0c651bf2deedf1af14da421f9a02484eae9ceec4292b9c4965` (2026 arc spur). Keep the raw receipt JSON for the strict comparison so the reader can preserve signed zeros. To check teardown, match each cleanup request's original change and artifact to the creating receipt and verify the final outcome and artifact disposition in the cleanup report.

The successful edit's four COM calls are in the worker's `script.progress` line. It records the indexed equation write and read-back, `ForceRebuild3(false)` returning true, and the evaluated tooth count after the edit. SW-Agent's receipt carries the production build result. The worker line is linked by request key and document title, because the worker's act-job identity is absent from the receipt. The separately receipted and observed post-edit read establishes the resulting state. See the [isolated-edit probe](../../../csharp/qualification/README.md).
