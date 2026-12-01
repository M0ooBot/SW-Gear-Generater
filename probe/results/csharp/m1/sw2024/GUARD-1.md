# M1 guard 1 on SOLIDWORKS revision 32.5.0 (2024 SP5 by SolidWorks numbering)

The [current 32.5.0 ledger](../call-differences-32.json) records the fixture scope of the seven host-framing
rules. The original `spur_involute` comparison below used the
[historical ledger](../archive/call-differences-32-86f8c047.json), preserved byte for byte.

## Additional canonical replays

For each fixture below, the canonical Python reference, production build receipt and isolated build receipt
all record 32.5.0. The Python reference bytes match the committed compressed reference after decompression.
The strict judge used the production job and receipt directly and verified the isolated
evidence against its raw receipt. The formal judge compared the Python reference with the isolated build
and edit evidence.

| Fixture | Python / C# / aligned build calls | Formal checks | Strict rules / unexplained / signed zeros |
|---|---:|---:|---:|
| `spur_arcs` | 2564 / 2562 / 2557 | 27/27 | 7 / 0 / 0 |
| `spur_shifted` | 2116 / 2114 / 2109 | 27/27 | 7 / 0 / 0 |
| `printed_dflat` | 2155 / 2153 / 2148 | 27/27 | 7 / 0 / 0 |
| `helical` | 2976 / 2974 / 2969 | 27/27 | 7 / 0 / 0 |
| `herringbone_grooved` | 3778 / 3776 / 3771 | 27/27 | 7 / 0 / 0 |
| `ring_internal` | 2088 / 2086 / 2081 | 27/27 | 7 / 0 / 0 |
| `bevel` | 3702 / 3700 / 3695 | 27/27 | 7 / 0 / 0 |
| `crown` | 4085 / 4083 / 4078 | 27/27 | 7 / 0 / 0 |

The strict counts hold independently for the two C# builds. Each passes with the same phases, arguments,
results and occurrence counts for the seven host-framing signatures as the historical involute fixture.
In the 2024 helical run, the sweep twist argument and its subsequent dimension read were both exactly
`0.2371339660391303` radians on all three builds. The reverse sweep in the grooved herringbone fixture
has two typed-null component arguments, one each on `AccessSelections` and `ModifyDefinition`. Production
and isolated receipts show the same null component, each call's successful return, and no other difference
in the aligned pair. For each of bevel and crown, both receipts show five null
`SelectByID2` callouts for three external sketch segments and two external sketch points.

## Historical involute spur comparison

### Inputs

- **Python reference.** The canonical 2024 reference, written by `parts_qualification.py reference` on a host whose
  `swInputDimValOnCreate` was off. It includes the edit 25 → 40 teeth through the API.
- **Production build.** A `part.build` of extension `gear-generator` 0.4.0, from a development folder, on route
  `isolated-part-creation`. It was verified, and a separate `part.read` was bracketed by two observations.
- **In-gate build and edit.** The same plan was built and edited to 40 teeth in one verified change on the same
  route. An independent read followed.
- **The plan.** It is the same on all three: `2cbcfda72d405735e631e47cbf823b06fa803374b4a346980e6d4a1b65160997`,
  82 ops.

The two C# build logs are identical call for call: 2109 entries, equal once the document title, timings and step
labels are set aside.

### Strict comparison (argument tolerance 0)

This used `m1_calllog.compare_case`, unchanged, once for each C# log. That tool reads M0-format references, so for
this offline run the M1 reference was relabelled with that schema. Its build log, plan, title, revision and tool
fields are read as they are.

| | Production | In-gate |
|---|---:|---:|
| Python / C# build calls | 2111 / 2109 | 2111 / 2109 |
| Aligned pairs | 2104 | 2104 |
| Explained by rule (each found once, in its phase, with its result) | 7 | 7 |
| Unexplained; found only by the strict pass | 0; 0 | 0; 0 |
| Object pairs (`CDispatch` / `com` only) | 884 | 884 |
| Declared variants: `Select4` arg 1; `Get6` args 2–5 | 26; 4 each | 26; 4 each |
| Python integral double against a C# integer (counted, not judged) | 117 | 117 |
| Entries with an error | 0 | 0 |

Phases are found from the log contents. Python and C# have open 4 / 1, document 6 / 6, trig 5 / 5, ops 1794 / 1796,
rebuild 2 / 2 and verify 300 / 299 entries. No aligned pair crosses a phase. The diff at M0's 1e-12 tolerance hides
nothing.

First, both logs were diffed with no rules and no normalisations. That pass found 7 Python-only and 5 C#-only entries
and no aligned pair that differs. These are the seven rules. Only Python's typed `Select4` null and its `Get6`
by-reference outputs needed a declared variant.

### Formal comparison

This was `parts_qualification.py compare` of the reference against the in-gate evidence with the 2024 file. The
historical report returned `equivalent` and was reproduced byte for byte with `parts_qualification.py` sha256
`658135b79895…`. The current judge returns `incomplete-evidence` with all 27 measurement checks passing. The
legacy staged records retain only before-run hashes and the writer’s unchanged flag, and the evidence format
predates per-record session proof for the in-gate receipts and observations. The raw receipts and observations
each name the same session within their run. The report is kept privately beside the in-gate run.

- **Builds.** Both built clean and rebuilt, with the same trig (degrees) and the same kept feature and dimension
  names.
- **Before the edit (baseline).** The two sides have the same 30 equations (texts and values), the same 34-entry tree
  and the same 25 top-level features, all with code 0. Three sketches are fully defined on each side and each has
  one body. Every global reads as the maths gives it on both sides. The volumes are 9716.685392625912 and
  9716.68539262591 mm³, 1.9e-16 relative.
- **After the edit to 40 teeth.** Both edits were made and rebuilt clean, and the same measurements match again. The
  volume is 26629.144111984133 mm³ on both sides, a difference of 0. The edit changed the volume on both sides.
- **C# read consistency.** The production build's own read agrees with the independent read of its part and with the
  in-gate build's read.
- **Call log.** 2104 entries aligned and 7 differences explained.

### What is specific to 2024

- **The preference starts off on this host.** The Python reference reads `GetUserPreferenceToggle(10)` → `false`,
  and its `end_build` passes back `SetUserPreferenceToggle(10, false)`. The C# read log shows false before, inside
  and after `Kit.Prefs.With`. So `dimension-dialog-read` holds the result `false` and `dimension-dialog-restore`
  holds the argument `false`.
- **The 2026 file does not fit.** The historical judge returned `not-equivalent` with `call-differences-34.json`. The read's
  result is not the rule's, and the restore rule finds nothing. `tests/test_m1_guard32.py` drives the real
  `Session.begin_build` and `end_build` with the preference off and with it on. It holds the 2024 rules to what they
  log. A 2024 host with the preference on would need this file restated.
- The other five rules have the same form as on 2026. Their evidence was taken again from the 2024 records and from
  SW-Agent's source at 690c698.

### Limits of the historical comparison

- **Other fixtures.** The current ledger lists the fixtures still awaiting a 2024 replay in its
  `notVerified` field. The historical comparison used the original involute-only scope.
- **Which SW-Agent build ran.** The records do not name it, so the rules rest on SW-Agent's source.
- **The C# citations.** They are to this tree. The run is tied to its DLLs by the staged package hashes that the
  evidence checks, not by a build from this tree. The kit notes in both logs match the strings the cited lines write.
- **CommandInProgress.** Its state before the batch is in neither record.
- **Types the record cannot show.** The C# record writes an integral double as an integer, so these runs do not show
  the C# argument types.
- **The formal comparison's revision check.** It checks that both evidence files are 32.5.0, not the differences
  file's `solidworksRevision`. The strict tool refuses a revision that does not match.
- **The `warning` flag of top-level feature states.** It differs on all 25 features (Python true, C# false). The
  formal comparison does not compare it. SolidWorks answered code 0 with IsWarning false on the Python side as well.
  Python's `_error_code` reports a warning whenever the code is 0 (`swcom.py:1354`), while the C# reader keeps
  SolidWorks' flag. The C# log does not record that out value.
- **Guard 4.** The historical run supplies method evidence for `spur_involute`. The additional replays above cover Guard 1 build call equivalence.
