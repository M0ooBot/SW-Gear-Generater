# M1 Python references on SOLIDWORKS 2024: the nine gear fixtures, measured and edited

These are the Python desktop path's reference builds of all nine M1 gear fixtures on SOLIDWORKS 2024 (revision
32.5.0), published whole as comparison inputs for the C# library's builds of the same jobs (PLAN-MCP §2.7 guards 1
and 4, §5 M1). They are references only: **no C# build on 2024 is in this folder, and nothing here has been compared
with one yet.**

Each record is one `gear-generator/m1-part-evidence` file (version 1, side `python-reference`, provenance
`m1-reference`) written by `probe/csharp/parts_qualification.py reference`. `swbuild.build` ran the committed
fixture's plan on a `swcom.Session` with the call log on, in one attach to a SolidWorks with no document open and
SW-Agent idle throughout (checked against its status file). The part was read back measurement by measurement, then
the fixture's default edit was made through the API (`Session.set_global_variable`, a put of `Equation(i)`, then
`Session.rebuild`), the part was read again and closed by its own title. The nine ran in turn as `Part1` to `Part9`, and their
records were written on 2026-12-01 between 19:53:05 and 19:57:28 UTC.

## The fixtures

Each fixture is the committed one in `tests/fixtures/jobs/m1`. The record's job, trace and plan hashes, spec and
expected globals are those files' (checked by `verify`).

| Fixture | Kind | Spec | Plan ops | Plan sha256 | Part |
|---|---|---|---:|---|---|
| `spur_involute` | spur | m 1.5, z 25, α 20, b 10, bore 10, recipe A | 82 | `2cbcfda72d40…` | Part1 |
| `spur_arcs` | spur | m 1.5, z 25, α 20, b 10, bore 10, recipe B | 103 | `c8a34c2e1c64…` | Part2 |
| `spur_shifted` | spur | m 1.5, z 14, α 20, b 10, bore 6, x 0.2 | 83 | `06f292ba22b2…` | Part3 |
| `helical` | helical | m 1.5, z 25, α 20, b 10, bore 10, β 20, hand right | 104 | `092870018b21…` | Part4 |
| `herringbone_grooved` | herringbone | m 1.5, z 25, α 20, b 20, bore 10, β 25, hand left, groove 3 | 117 | `964a8c95ce6e…` | Part5 |
| `ring_internal` | spur | m 1.5, z 60, α 20, b 10, teeth internal | 92 | `7a58e8c8d14c…` | Part6 |
| `bevel` | bevel | m 1.5, z 20, α 20, b 8, bore 8, Σ 90, mate z 40 | 211 | `d7830957ebc2…` | Part7 |
| `crown` | bevel | m 1.5, z 40, α 20, b 8, bore 8, Σ 120, mate z 20 | 208 | `316055e802ac…` | Part8 |
| `printed_dflat` | spur | m 1.5, z 25, α 20, b 10, bore 10, process printed, nozzle 0.4, drive flat, flat 8.5 | 90 | `644281230fbd…` | Part9 |

m module, z teeth, α pressure angle (°), b face width (mm), x profile shift, β helix angle (°), Σ shaft angle (°).

## What was measured, and the edit

Each build ran clean (`ok`, rebuilt, no failures, trig measured as degrees) with no feature in error, one body and
every sketch fully defined, both after the build and after the edit. Every global the job expects read within
1e-6 of its value; the largest difference was 1.0e-15 relative. In each case the edit read back as set, the part
rebuilt, the equation count stayed the same and the volume changed. "Tree / top level" counts the whole feature tree
(sub-features included) and the top-level feature states.

| Fixture | Equations | Tree / top level | Sketches (status 3) | Volume after build (mm³) | Edit | Read back | Equations changed | Volume after edit (mm³) | Build calls | Build s |
|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|
| `spur_involute` | 30 | 34 / 25 | 3 of 3 → 3 of 3 | 9716.685392625912 | No. of Teeth 25 → 40 | 40.0 | 17 | 26629.144111984133 | 2111 | 18.749 |
| `spur_arcs` | 35 | 34 / 25 | 3 of 3 → 3 of 3 | 9741.254203970184 | No. of Teeth 25 → 40 | 40.0 | 22 | 26687.35925879989 | 2564 | 12.679 |
| `spur_shifted` | 31 | 34 / 25 | 3 of 3 → 3 of 3 | 3060.6116763020614 | No. of Teeth 14 → 29 | 29.0 | 17 | 14355.72640683404 | 2116 | 12.605 |
| `helical` | 41 | 37 / 27 | 4 of 4 → 4 of 4 | 11153.05959760321 | No. of Teeth 25 → 40 | 40.0 | 20 | 30340.872279824234 | 2976 | 19.778 |
| `herringbone_grooved` | 47 | 41 / 30 | 5 of 5 → 5 of 5 | 23116.113624071248 | No. of Teeth 25 → 40 | 40.0 | 22 | 63706.0876416191 | 3778 | 27.655 |
| `ring_internal` | 32 | 31 / 23 | 2 of 2 → 2 of 2 | 18158.570041365176 | No. of Teeth 60 → 75 | 75.0 | 21 | 22368.49905569278 | 2088 | 15.385 |
| `bevel` | 69 | 36 / 27 | 4 of 4 → 4 of 4 | 4006.2327118381245 | No. of Teeth 20 → 35 | 35.0 | 58 | 11980.732075776032 | 3702 | 64.503 |
| `crown` | 56 | 36 / 27 | 4 of 4 → 4 of 4 | 13274.792294067278 | No. of Teeth 40 → 55 | 55.0 | 31 | 23157.0804992673 | 4085 | 21.744 |
| `printed_dflat` | 33 | 34 / 25 | 3 of 3 → 3 of 3 | 9884.935023571623 | No. of Teeth 25 → 40 | 40.0 | 17 | 26873.331242931108 | 2155 | 13.907 |

Each record's call log is whole, with no member reached outside it, in four phases: the build, the read-back, the
edit (7 calls) and the read after the edit. Each call keeps its member, arguments, result or error and its time in
milliseconds. The dimension-input preference read `false` before and after every run. It was already off on this
host, so these runs do not exercise its suppression.

## Files

| File | What it is |
|---|---|
| `<fixture>.json.gz` | The evidence file, gzip level 9, with no file name and time stamp 0. Decompressed, it is byte for byte what `parts_qualification.write_new` wrote: the private records already passed `scrub`, and a second pass changed nothing (`source.scrubChanged: false`). |
| `index.json` | `gear-generator/m1-reference-set` version 1: per fixture the spec, plan, hashes, document, build, both sets of measurements in brief, the edit, call counts, timings, the preference, when it was written, and the sha256 and size of the compressed and plain bytes. Made from the records by `export`, and checked against them by `verify`. |

The compressed bytes depend on the zlib that wrote them. The plain evidence's sha256 (`file.json.sha256`) is the
identity to compare against. `verify` checks both.

## Verify, extract, compare (offline, no SolidWorks)

```sh
python probe/csharp/m1_references.py verify            # the folder: whole, genuine, measured, private; exit 0
python -m pytest -q tests/test_m1_references.py         # the same, and the checks' own negative cases
python probe/csharp/m1_references.py extract --out NEW_FOLDER   # the nine plain evidence files, <fixture>.json
python probe/csharp/parts_qualification.py compare NEW_FOLDER/helical.json CSHARP_EVIDENCE \
       --differences DIFFERENCES --out REPORT                    # once a C# 2024 evidence file exists
```

`python -m gzip -d helical.json.gz` gives the same plain file as `extract`.

`verify` checks the following for every record:

- **The evidence contract.** `parts_qualification.evidence_problems` finds nothing, with the fixture's own sketches.
- **Provenance.** The record was written by the reference command and was not imported from M0.
- **Revision.** The SolidWorks revision is 32.5.0.
- **The committed fixture.** The record is the committed fixture as it stands today.
- **The measured values.** These are the values described above.
- **The index and the README.** Each index entry is made again from its record, and every README table row above
  matches the index.
- **The folder.** It holds exactly these eleven files.

To publish again from the private records, write into a new folder:
`python probe/csharp/m1_references.py export <private records folder> --out NEW_FOLDER`. The result is byte-identical,
compressed files included, under the same zlib.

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
- the count of SW-Agent status files checked (`swAgent.files`), as M0's committed 2024 reference keeps it

## Limits

- **The writer is not pinned by a commit.** `tool.commit` (`recorded.headAtWrite` in the index) is the checkout's
  HEAD when each record was written. HEAD moved while the nine ran, so the records name three commits (`8955142`,
  `a339b4d`, `c6bb74d`). `parts_qualification.py` itself was not yet committed. The fixtures, though, are pinned by
  hash.
- **The job built is the committed fixture's.** The run's Windows Python (3.13.14) makes some plan numbers again one
  to a few units in the last place away from the committed job: 1 to 72 numbers, at most 1.5e-14 relative (the bevel).
  That is within the 1e-12 tolerance, and the plan built and hashed is the committed job's (`plan.sha256` = the
  fixture's).
- **The edit was made through the API** by the Python session, not by hand and not by SW-Agent.
- **These are references only.** The M1 equivalence on 2024 (§2.7 guard 4), the call-log diff (guard 1) and the
  phase's independent review are still to come.
