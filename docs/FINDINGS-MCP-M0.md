# M0 spur trial on SOLIDWORKS 2026 and 2024

The same 82-operation plan made a module 1.5 spur gear with 25 teeth, a 10 mm bore and a 10 mm face. On each edition, both C# builds matched the Python reference on all 30 equations in order, 25 top-level feature names and types, three fully defined sketches and one solid body. Both retained repeat parts rebuilt cleanly after the operator changed the tooth count to 40. The user accepted the 2024 timing and authorized M1.

| SOLIDWORKS | Python build | C# first, end to end | C# repeat, end to end | First / repeat compile | First / repeat C# build through verify | Volume at 25 teeth |
|---|---:|---:|---:|---:|---:|---:|
| 2026 SP0 | 26.908 s | 23.898 s | 24.419 s | 1.366 / 0.000 s | 15.997 / 15.475 s | 9,717.124999 mm³ |
| 2024 SP5 | 20.621 s | 36.345 s | 41.397 s | 0.923 / 0.000 s | 16.707 / 16.463 s | 9,716.685393 mm³ |

Python timing covers the instrumented desktop build. End-to-end C# timing covers submission through the bridge, the write gate, the build and its verification readback. The 2024 repeat took 2.007× the Python time. The worker spent 41.179 s in the write stage, of which 18.118 s ran inside the snippet including readback. The measurements leave 23.061 s in that stage outside the snippet. The 2024 repeat began with three fixture gears already open and the 2026 repeat began with one. These recordings do not time individual gate checks.

## What ran

The prerequisite dimension trial read back exactly one 25 mm dimension on both editions. On 2026 the dimension prompt began enabled, was suppressed inside the granted scope and was restored afterwards. On 2024 it began disabled. The companion tests also observed recovery after worker loss. The bridge marked the isolated-part route verified on revision 34.0.0 and admitted revision 32.5.0 with an explicit unverified-revision override. [SW-Agent qualification](https://github.com/M0ooBot/SW-Agent/blob/52d8981/docs/spikes/phaseE-created-part-preferences.md) · [SW-Macro-Database evidence PR](https://github.com/M0ooBot/SW-Macro-Database/pull/17)

Both editions used the same C# source, 54,540 UTF-16 units against a 65,536-unit limit. The Python build logged 2,111 entries and the C# build logged 2,109. The comparison aligned 2,104 entries, compared 2,078 results and accounted for the remaining entries with seven narrowly matched differences on each edition. The difference files distinguish observable calls from the work SW-Agent performs inside a Kit scope. Each desktop regression also exercised the 14/36-tooth ring gearbox. A 30° pinion rotation produced the expected ring rotation on each edition, and the interference check detected the deliberately reversed mate.

| Edition | Measured builds | Source-call differences | Comparator inputs and result |
|---|---|---|---|
| 2026 | [First and repeat](../probe/results/csharp/spur-2026.json) | [34.0.0](../probe/csharp/differences-34.json) | [Evidence and smoke log](../probe/results/csharp/sw2026/) |
| 2024 | [First and repeat](../probe/results/csharp/spur-2024.json) | [32.5.0](../probe/csharp/differences-32.json) | [Evidence and smoke log](../probe/results/csharp/sw2024/) |

Run the comparator from the repository root. The output file must be new. For 2024, substitute `sw2024` and `differences-32.json`.

```sh
python probe/csharp/compare.py \
  probe/results/csharp/sw2026/python-reference.json \
  probe/results/csharp/sw2026/csharp-trial.json \
  --differences probe/csharp/differences-34.json --out comparison-2026.json
```

To replay both full build traces and the tooth-count comparisons, run `python -m pytest -q tests/test_jobs_spur_evidence.py`. The test checks the published call counts, return values and difference rules. The comparison reports evaluate timing independently.

## Manual tooth-count acceptance

The operator changed **No. of Teeth** from 25 to 40 in the repeat part on each edition and rebuilt. Each read-only job resolved its original document reference before and after the read and used the matching saved job hash. Both parts retained one solid body, three fully defined sketches and zero feature errors.

| SOLIDWORKS | Build stamp → edited stamp | Python volume at 40 teeth | C# volume at 40 teeth |
|---|---|---:|---:|
| 2026 SP0 | 139 → 147 | 26,643.138526 mm³ | 26,643.138526 mm³ |
| 2024 SP5 | 139 → 148 | 26,629.144112 mm³ | 26,629.144112 mm³ |

On 2026, the hand-entered text was `"No. of Teeth" = 40` and the desktop API wrote `"No. of Teeth"= 40`. The comparator allows spaces surrounding the assignment operator in this one literal post-edit equation. It checks the numerical value and preserves the exact original strings. All as-built equation texts and all other post-edit equations matched exactly. Both reports return `equivalent`. The 2024 report retains its measured timing flag and the user accepted proceeding on December 1, 2026.
