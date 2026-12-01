# Historical M1 progress on SOLIDWORKS 2026

The [current live qualification results](LIVE-QUALIFICATION.md) cover the 2024 involute spur and the 2026 helical and arc spur gears through a 25 → 40 tooth edit, strict build-call comparison and verified cleanup. The report below records the earlier as-built runs and their remaining gaps at that time.

**M1 is not complete.** Three of the nine M1 gear fixtures have been built by the C# library through SW-Agent's
service and read back. Each matches its standalone Python reference build in every as-built measurement compared
below. SW-Agent refused the automated tooth-count edit in these runs. These records end before the post-edit read. SW-Agent recorded three cleanup refusals before the close operation.
A subsequent [call-by-call comparison](CALL-LOG-2026.md) explains both spur logs and records four open differences
in the historical helical run.

All runs: SOLIDWORKS 2026 SP0 (revision 34.0.0), 2026-12-01. `part.build` ran as extension `gear-generator` 0.4.0,
loaded from a development folder (`development: true`), on the `isolated-part-creation` route (agent-v1, agent-managed).
A `part.read` ran on the read-only route straight after each build. The data is in
[`sw2026-progress.json`](sw2026-progress.json), written by
[`probe/csharp/m1_progress.py`](../../../../probe/csharp/m1_progress.py) from the private service records.

## Matching inputs

A case is compared only when the submitted job's ops hash exactly to the Python reference's `plan.sha256`
(`compare.plan_digest`'s canonical form). Otherwise the projector refuses the case. All three matched. The committed
Linux fixtures in `tests/fixtures/jobs/m1/` differ from the submitted jobs in 2 to 6 floats by at most four units in the last place,
because Windows maths differs in the last bits. For that reason the fixtures are not the basis of this comparison.

| Fixture | Ops | Plan sha256 | Python reference |
|---|---:|---|---|
| `spur_involute` (m 1.5, z 25, bore 10) | 82 | `d8895d48…93eb1c6` | [`../sw2026/python-reference.json`](../sw2026/python-reference.json) (`reference.py` at `86a994a`) |
| `helical` (20° right) | 104 | `cb4d07cb…1ae709f` | private, `reference.py` at `33ec42b` |
| `spur_arcs` (recipe B) | 103 | `624279c8…0ed3fa3` | private, `reference.py` at `33ec42b` |

## As built: C# against Python

| Fixture | C# part | Equations (text, value, in order) | Top-level tree (name, type) | Sketches | Bodies | Volume C# / Python (mm³) | Relative diff |
|---|---|---|---|---|---:|---|---:|
| `spur_involute` | Part9 | 30 = 30, bit-identical | 25 = 25 | 3, all fully defined | 1 / 1 | 9717.124998915508 / 9717.124998915508 | 0 |
| `helical` | Part10 | 41 = 41, bit-identical | 27 = 27 | 4, all fully defined | 1 / 1 | 11153.102041908507 / 11153.102041908509 | 1.6e-16 |
| `spur_arcs` | Part11 | 35 = 35, bit-identical | 25 = 25 | 3, all fully defined | 1 / 1 | 9741.823425042818 / 9741.823425042818 | 0 |

The C# and Python builds agree on the following measurements.

- the kept feature names and dimension names are the same
- the build's step count matches: 85, 108 and 106
- trig is measured as degrees
- there are no feature errors

The C# worker also measured a `NeedsRebuild` status of 0 for each gear. Every global it read lay within 3.6e-15 of the job’s expected value (tolerance 1e-6).

The volume tolerance is 1e-6 relative (PLAN-MCP §2.7 guard 4). The JSON lists each case's equations and top-level tree
once, because the two sides are identical.

**Independent read.** For each part, a separate `part.read` returned the same equations, the whole feature tree (34,
37 and 34 entries), sketches, bodies, volume, errors, rebuild status and save flag as the build's own read. The part's
document reference, configuration, dirty flag and stamp were the same before and after the read (stamps 139, 144 and 138).

**Scope restoration.** In every build, `swInputDimValOnCreate` read `true` before, `false` inside the granted scope
and `true` after. The batch scope and EndBuild reported no problems. The Python references read the preference `true`
before and after.

**Bystanders.** For every build, SW-Agent's gate reported `bystandersPreserved: true` and `noNativeSave: true`. The
library reported `left: open, unsaved`. Each Python reference ran with no documents open before or after, other
documents unchanged and SW-Agent idle throughout.

## Time

The Python figure is `buildSeconds` and does not include its read-back. The change execution covers preflight, the
library's build, verification and read-back, and the gate's own checks.

| Fixture | Python build | Library entry | Change execution (preflight + act) | Act outside the library | Execution / Python | Execution − Python | Read: execution / library |
|---|---:|---:|---:|---:|---:|---:|---:|
| `spur_involute` | 26.908 s | 19.193 s | 44.060 s (0.168 + 43.836) | 24.643 s | 1.637× | +17.152 s | 11.386 / 1.744 s |
| `helical` | 26.411 s | 25.806 s | 53.173 s (0.025 + 53.131) | 27.325 s | 2.013× | +26.762 s | 13.236 / 2.089 s |
| `spur_arcs` | 28.397 s | 18.552 s | 58.336 s (0.128 + 58.193) | 39.641 s | 2.054× | +29.939 s | 21.222 / 1.499 s |

The client’s end-to-end round trips were 45.732 s (involute spur), 53.427 s (helical), and 59.444 s (arc spur), recorded by the qualification driver’s monotonic clock around `ServiceTransport.run`. The table uses the gate’s execution time. Decision 8 governed admission to M1 after the M0 trial. These are separate M1 measurements.

## What was refused or failed

| What | Change | Result |
|---|---|---|
| The first `spur_involute` build | `c_01M8SGVVZ70K50F99CA85Z1HWP` | `extension_failed` at stage `acting` (outcome `partial`). `QueryValueException`: the entry returned a JSON DOM value. Part8 was retained, built but not verified. |
| Automated live edit of Part9 to 40 teeth (`sw_run_snippet`, `live-edit` route) | `c_01M8SHB0RVCDQRKWJZ8F7ESD1N` | `preflight_failed` at stage `backup`: "The sketch includes a segment type whose live geometry cannot be verified." Not dispatched (`actDispatched: false`, recovery `no-act`). |
| Cleanup of the earlier failed spur (Part8) | `c_01M8SGY5HEG2SDB5A0AAATWW6G` | The gate lacked continuous proof of unchanged content. It retained the part. |
| Cleanup of the verified helical gear (Part10) | `c_01M8SHJT5F76XKQWG0YBKQ06NF` | Same preflight refusal. |
| Cleanup of the verified arc spur (Part11) | `c_01M8SHNB7J7CKTGXS2J85VB9A4` | Same preflight refusal. |

## Open items in this historical record

- **Post-edit parity.** The Python references made their own API edits: `spur_involute` 25 → 40 teeth (26643.13852567469
  mm³), `spur_arcs` 25 → 40 (26687.346028708624 mm³) and `helical` 25 → 26 (12151.420227916778 mm³). No C# read after
  an edit exists to compare them with.
- **Call-log equivalence.** The counts are C# 2109, 2974 and 2562 against Python's build phase 2111, 2976 and 2564.
  The logs are complete, with no untraced members. The [call-by-call comparison](CALL-LOG-2026.md) reports the
  per-fixture results. One helical angle argument, one dimension value and two transform reads differ in these recorded runs.
- **Six fixtures with no C# build on record:** `spur_shifted`, `herringbone_grooved`, `ring_internal`, `bevel`,
  `crown` and `printed_dflat`. Private Python reference runs exist for all six kinds. The shifted spur used different inputs and needs a new reference. The layout fixture `layout_line_axis` has
  no C# build either.
- **Formal M1 comparison.** This report covers the as-built measurements. The full M1 comparator has not been run on these pairs. Its `import-m0` command can import the older reference format with explicit limits.
- **SOLIDWORKS 2024** confirming builds, and the phase's independent review.

## Reproduce

To regenerate the summary from the private records on the host (`<TEMP>` is the Windows user's temp folder as seen
from WSL), run the following from the repository root. The output must be a new file. It is byte-identical to the
committed one, sha256 `8476add7e60b3959013882022a444634b7ea4862425b3f9295cff03f1cfd9523`.

```sh
python3 probe/csharp/m1_progress.py \
  --case spur_involute "$TEMP_ROOT"/gear-m1-library-gearm1dev26-spur_involute-20261201-142347 \
         probe/results/csharp/sw2026/python-reference.json \
  --case helical   "$TEMP_ROOT"/gear-m1-library-gearm1dev26-helical-20261201-143047 \
         "$TEMP_ROOT"/gear-m1-reference-20261201-141111/helical/m0-reference-*.json \
  --case spur_arcs "$TEMP_ROOT"/gear-m1-library-gearm1dev26-spur_arcs-20261201-143353 \
         "$TEMP_ROOT"/gear-m1-reference-20261201-140917/spur_arcs/m0-reference-*.json \
  --failed-attempt spur_involute "$TEMP_ROOT"/gear-m1-library-gearm1dev26-spur_involute-20261201-142120 \
  --out new-progress.json
```

Without the private records, run `.venv/bin/python -m pytest -q tests/test_m1_progress.py`. It checks the projector's refusal
of mismatched plans, its detection of any measured difference, its private-data filter and its determinism, and it
pins the published values above.
