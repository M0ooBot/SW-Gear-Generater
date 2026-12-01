# M0 spur trial on SOLIDWORKS 2026 and 2024

The same 82-operation plan made a module 1.5 spur gear with 25 teeth, a 10 mm bore and a 10 mm face. On each edition, both C# builds matched the Python reference on all 30 equations in order, 25 top-level feature names and types, three fully defined sketches and one solid body. The manual tooth-count change remains open. The 2024 repeat also crossed the performance threshold in §5 of the plan.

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

To replay the two full build traces while the manual edit is pending, run `python -m pytest -q tests/test_jobs_spur_evidence.py`. The test checks the published call counts, return values and difference rules. The comparison reports evaluate timing independently.

## Remaining acceptance checks

Python changed its reference parts to 40 teeth and rebuilt cleanly. To finish C# equivalence, change **No. of Teeth** from 25 to 40 by hand in each retained C# test part, rebuild, and leave both parts open and unsaved. The runner's `--read-after-edit` command binds the readback to the original change and document. Use the [measured source](https://github.com/M0ooBot/SW-Gear-Generater/tree/a499a81/probe/csharp) and the same Windows Python as the original build so the reader and the reconstructed job match the trial. A live read-only check on each edition found the original 25 teeth and the original document stamp. The comparator checks the edited equations, feature errors, sketch status, body count and volume. The reports record `incomplete-evidence` until those measurements are available. M1 also requires the user's decision on the 2024 timing.
