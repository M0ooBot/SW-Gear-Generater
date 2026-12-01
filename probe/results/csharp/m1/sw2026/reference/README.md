# M1 Python references on SOLIDWORKS 2026: the nine gear fixtures, measured and edited

These are the Python desktop path's reference builds of all nine M1 gear fixtures on SOLIDWORKS 2026 (revision
34.0.0), published whole as comparison inputs for the C# library's builds of the same jobs (PLAN-MCP §2.7 guards 1
and 4, §5 M1). They are the 2026 companion of [the 2024 set](../../sw2024/reference/README.md), made and checked by the
same `probe/csharp/m1_references.py`. Each file contains the desktop Python measurements before and after the tooth-count edit.

Each record is one `gear-generator/m1-part-evidence` file (version 1, side `python-reference`, provenance
`m1-reference`) written by `probe/csharp/parts_qualification.py reference`. `swbuild.build` ran the committed
fixture's plan on a `swcom.Session` with the call log on, in one attach to a SolidWorks 2026 with no document open and
SW-Agent idle throughout (checked against its status file). The part was read back measurement by measurement, then
the fixture's default edit was made through the API (`Session.set_global_variable`, a put of `Equation(i)`, then
`Session.rebuild`), the part was read again and closed by its own title. The nine ran in turn in this order, as `Part1`
to `Part9`: `spur_shifted`, `helical`, `herringbone_grooved`, `ring_internal`, `bevel`, `crown`, `printed_dflat`,
`spur_involute`, `spur_arcs`. This is not the order of the tables, so the parts' numbers there are not in sequence.
Their records were written on 2026-12-01 between 20:09:09 and 20:17:57 UTC.

## The fixtures

Each fixture is the committed one in `tests/fixtures/jobs/m1`, the same nine as the 2024 set. The record's job, trace
and plan hashes, spec and expected globals are those files' (checked by `verify`).

| Fixture | Kind | Spec | Plan ops | Plan sha256 | Part |
|---|---|---|---:|---|---|
| `spur_involute` | spur | m 1.5, z 25, α 20, b 10, bore 10, recipe A | 82 | `2cbcfda72d40…` | Part8 |
| `spur_arcs` | spur | m 1.5, z 25, α 20, b 10, bore 10, recipe B | 103 | `c8a34c2e1c64…` | Part9 |
| `spur_shifted` | spur | m 1.5, z 14, α 20, b 10, bore 6, x 0.2 | 83 | `06f292ba22b2…` | Part1 |
| `helical` | helical | m 1.5, z 25, α 20, b 10, bore 10, β 20, hand right | 104 | `092870018b21…` | Part2 |
| `herringbone_grooved` | herringbone | m 1.5, z 25, α 20, b 20, bore 10, β 25, hand left, groove 3 | 117 | `964a8c95ce6e…` | Part3 |
| `ring_internal` | spur | m 1.5, z 60, α 20, b 10, teeth internal | 92 | `7a58e8c8d14c…` | Part4 |
| `bevel` | bevel | m 1.5, z 20, α 20, b 8, bore 8, Σ 90, mate z 40 | 211 | `d7830957ebc2…` | Part5 |
| `crown` | bevel | m 1.5, z 40, α 20, b 8, bore 8, Σ 120, mate z 20 | 208 | `316055e802ac…` | Part6 |
| `printed_dflat` | spur | m 1.5, z 25, α 20, b 10, bore 10, process printed, nozzle 0.4, drive flat, flat 8.5 | 90 | `644281230fbd…` | Part7 |

m module, z teeth, α pressure angle (°), b face width (mm), x profile shift, β helix angle (°), Σ shaft angle (°).

## What was measured, and the edit

Each build ran clean (`ok`, rebuilt, no failures, trig measured as degrees) with no feature in error, one body and
every sketch fully defined, both after the build and after the edit. Every global the job expects read within 1e-6 of
its value (measured as `parts_qualification` compares, relative to the larger of 1 and the values); the largest
difference was 1.0e-15. In each case the edit read back as set, the part rebuilt, the equation count stayed the same
and the volume changed. "Tree / top level" counts the whole feature tree (sub-features included) and the top-level
feature states.

| Fixture | Equations | Tree / top level | Sketches (status 3) | Volume after build (mm³) | Edit | Read back | Equations changed | Volume after edit (mm³) | Build calls | Build s |
|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|
| `spur_involute` | 30 | 34 / 25 | 3 of 3 → 3 of 3 | 9717.124998915508 | No. of Teeth 25 → 40 | 40.0 | 17 | 26643.138525674694 | 2111 | 44.093 |
| `spur_arcs` | 35 | 34 / 25 | 3 of 3 → 3 of 3 | 9741.823425042816 | No. of Teeth 25 → 40 | 40.0 | 22 | 26687.34602870862 | 2564 | 32.478 |
| `spur_shifted` | 31 | 34 / 25 | 3 of 3 → 3 of 3 | 3061.7945879237122 | No. of Teeth 14 → 29 | 29.0 | 17 | 14365.602938201726 | 2116 | 41.156 |
| `helical` | 41 | 37 / 27 | 4 of 4 → 4 of 4 | 11153.102041908507 | No. of Teeth 25 → 40 | 40.0 | 20 | 30340.914265135758 | 2976 | 34.964 |
| `herringbone_grooved` | 47 | 41 / 30 | 5 of 5 → 5 of 5 | 23116.19882870012 | No. of Teeth 25 → 40 | 40.0 | 22 | 63706.172858119666 | 3778 | 51.022 |
| `ring_internal` | 32 | 31 / 23 | 2 of 2 → 2 of 2 | 18161.98770819639 | No. of Teeth 60 → 75 | 75.0 | 21 | 22373.424274015306 | 2088 | 30.425 |
| `bevel` | 69 | 36 / 27 | 4 of 4 → 4 of 4 | 4006.232711838126 | No. of Teeth 20 → 35 | 35.0 | 58 | 11980.732075776035 | 3702 | 144.109 |
| `crown` | 56 | 36 / 27 | 4 of 4 → 4 of 4 | 13274.792294067282 | No. of Teeth 40 → 55 | 55.0 | 31 | 23157.080499267297 | 4085 | 48.946 |
| `printed_dflat` | 33 | 34 / 25 | 3 of 3 → 3 of 3 | 9885.43793071153 | No. of Teeth 25 → 40 | 40.0 | 17 | 26887.389602489282 | 2155 | 41.178 |

Each record's call log is whole, with no member reached outside it, in four phases: the build, the read-back, the
edit (7 calls) and the read after the edit. Each call keeps its member, arguments, result or error and its time in
milliseconds.

**The dimension-input preference was on in this SolidWorks, so these runs do exercise its suppression** (the 2024 runs
did not: it was already off there). In every record the preference read `true` before and after the run. The build's
first calls read it (`GetUserPreferenceToggle(10)` → `true`) and turned it off (`SetUserPreferenceToggle(10, false)`)
before the first `AddDimension2`, and its last call set it back (`SetUserPreferenceToggle(10, true)`). No other phase
touched it.

### Beside the 2024 set (an observation, not a check)

For every fixture, the equation texts after the build and the feature tree (names and types) are the same as in the
2024 record. The volumes are not all the same. The bevel and the crown agree with 2024 to within 4e-16 relative, before
and after the edit. The helical and the herringbone differ by 1e-6 to 4e-6 relative. The spur, the arc spur, the
shifted spur, the ring and the printed gear differ by 5e-7 to 7e-4 relative. These figures are measured, not
explained. `verify` checks each set against its own fixtures and revision and does not compare the two. The 2026
build times are longer than 2024's on this host, which is shared, so they are not a benchmark.

## Files

| File | What it is |
|---|---|
| `<fixture>.json.gz` | The evidence file, gzip level 9, with no file name and time stamp 0. Decompressed, it is byte for byte what `parts_qualification.write_new` wrote: the private records already passed `scrub`, and a second pass changed nothing (`source.scrubChanged: false`). |
| `index.json` | `gear-generator/m1-reference-set` version 1, header for revision 34.0.0 (`SOLIDWORKS 2026`): per fixture the spec, plan, hashes, document, build, both sets of measurements in brief, the edit, call counts, timings, the preference, when it was written, and the sha256 and size of the compressed and plain bytes. Made from the records by `export`, and checked against them by `verify`. |

The compressed bytes depend on the zlib that wrote them. The plain evidence's sha256 (`file.json.sha256`) is the
identity to compare against. `verify` checks both.

## Verify, extract, compare (offline, no SolidWorks)

```sh
python probe/csharp/m1_references.py verify --edition 2026     # this folder: whole, genuine, measured, private; exit 0
python probe/csharp/m1_references.py verify                    # both published sets, 2024 and 2026
python -m pytest -q tests/test_m1_references.py                 # the same, and the checks' own negative cases
python probe/csharp/m1_references.py extract --edition 2026 --out NEW_FOLDER   # the nine plain evidence files
python probe/csharp/parts_qualification.py compare NEW_FOLDER/helical.json CSHARP_EVIDENCE \
       --differences DIFFERENCES --out REPORT                    # with a C# 2026 evidence file of the same fixture
```

`python -m gzip -d helical.json.gz` gives the same plain file as `extract`.

`verify` checks the following for every record:

- **The evidence contract.** `parts_qualification.evidence_problems` finds nothing, with the fixture's own sketches.
- **Provenance.** The record was written by the reference command and was not imported from M0.
- **Revision.** The SolidWorks revision is 34.0.0, in every record and in the index header.
- **The committed fixture.** The record is the committed fixture as it stands today.
- **The measured values.** These are the values described above.
- **The index and the README.** Each index entry is made again from its record, and every README table row above
  matches the index.
- **The folder.** It holds exactly these eleven files.

To publish again from the private records, write into a new folder:
`python probe/csharp/m1_references.py export <private records folder> --out NEW_FOLDER`. The edition is taken from
the records' revision, and the records must all carry the same one. The result is byte-identical, compressed files
included, under the same zlib.

## Privacy

The records hold no path (the one template path is `<redacted>` with its extension kept), user, account, SID, e-mail
address, machine name, process id, grant, token, session or SW-Agent reference. They name no document but the part
each run made. Nothing else was open before any run, and nothing was left open after. The private file names (the
writer's process id, a clock reading and a random suffix) and the run's console log (the SolidWorks process id and
the private folder) are not published. `verify` refuses any of these, and the test feeds each kind in to show that
it does.

These are kept because they are part of the measurement:

- `createdAt` and every timing
- the document titles `PartN`
- the regenerating Python's version (`fixture.regeneration.python`)
- the count of SW-Agent status files checked (`swAgent.files`), as the 2024 set keeps it

## Limits

- **The writer is not pinned by a commit.** `tool.commit` (`recorded.headAtWrite` in the index) is the checkout's
  HEAD when each record was written. HEAD moved while the nine ran, so the records name three commits: `ddb2e67` for
  the first four, `cd512dc` for the bevel and `c906b97` for the last four. `parts_qualification.py` itself was not
  yet committed. The fixtures, though, are pinned by hash.
- **The job built is the committed fixture's.** The run's Windows Python (3.13.14) makes some plan numbers again one
  to a few units in the last place away from the committed job: 1 to 72 numbers, at most 1.5e-14 relative (the bevel).
  That is within the 1e-12 tolerance, and the plan built and hashed is the committed job's (`plan.sha256` = the
  fixture's).
- **The edit was made through the API** by the Python session, not by hand and not by SW-Agent.
- **The SolidWorks service pack is not recorded.** The records carry the revision, 34.0.0, and nothing finer.
- **C# comparison.** The three historical C# builds in the [M1 progress report](../../README.md) used earlier
  desktop references. A subsequent 2026 run of the C# involute spur matched this set before and after the 25-to-40
  tooth edit. The full comparison returned `equivalent`. Observations before and after an independent read identified the same edited part and update stamp.
  On the helical fixture, the C# build and the 40-tooth edit also matched the desktop geometry. The edited part had four fully defined sketches, one solid body and a volume of 30340.914265 mm³. The strict call-log check for this run remains open.
