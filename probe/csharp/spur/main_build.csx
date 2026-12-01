// -- the build (swbuild.build for a part, as _build_in_job reports it), then the read-back and the result

// The job first: anything this trial does not build is refused here, before a single call reaches the document.
ReadJob(ctx.Params.GetString("job"));
manual.AddRange(ops.Where(o => Str(o, "op") == "ManualStep").Select(o => Str(o, "text")));
Note($"gear job {requestKey}: spur, recipe {planRecipe}, {ops.Count} steps");

// swbuild._gate: SolidWorks 2024 (major 32) or newer. Read into the read log: Python reads it when it connects.
log = reads;
phase = "connect";
revision = C("RevisionNumber", () => app.RevisionNumber());
log = calls;
var major = int.TryParse(revision.Split('.')[0], System.Globalization.NumberStyles.Integer, ci, out var m) ? m : 0;
if (major < 32)
    throw Refuse($"building needs SolidWorks 2024 or newer, and this is revision {revision}.");

var preference = new Dictionary<string, object>();

// The user's swInputDimValOnCreate, read (never set) into the read log; a read that fails is named and stops nothing.
void ReadPreference(string when)
{
    var saved = phase;
    log = reads;
    phase = "preference";
    try { preference[when] = C("GetUserPreferenceToggle", () => app.GetUserPreferenceToggle(10), 10); }
    catch (ApplicationException x) { preference[when] = x.Message; }
    finally
    {
        log = calls;
        phase = saved;
    }
}

// Inside Kit.Prefs.With: the preference as Kit set it, then the ops.
void PreferenceThenOps()
{
    ReadPreference("inside");
    RunOps();
}

// NewPart: the gate made the part and hands it over as ctx.Document; the build describes it and sets millimetres.
var made = false;
phase = "new part";
try
{
    K("ctx.Document", "SW-Agent's gate made the part (Python: GetDocumentTemplate, NewDocument)");
    if (doc == null)
        throw R("SW-Agent's gate gave the job no new part (ctx.Document is null).");
    title = Title();
    path = C("GetPathName", () => doc.GetPathName());
    var type = C("GetType", () => ((IModelDoc2)doc).GetType());
    if (type != 1)
        throw R($"The gate's new document is of type {type}, not a part.");
    Millimetres();
    done.Add($"new part {title}");
    made = true;
}
catch (Exception x) when (!(x is OperationCanceledException))
{
    failures.Add(new object[] { "new part", Said(x) });
    stoppedAt = "new part";
}
timing["newPartMs"] = clock.ElapsedMilliseconds;

if (made)
{
    try
    {
        phase = "trig";
        trig = DetectTrig();
        done.Add($"trig units measured: {trig}");
        timing["trigMs"] = clock.ElapsedMilliseconds;
        // _run inside SW-Agent's two scopes for a created part, nested as M0's one-dimension probe proved them:
        // Kit.Batch holds CommandInProgress (Python: set_rebuild_suppressed) and, disposed, runs its own EditRebuild3 (a
        // rebuild Python does not make, before the build's ForceRebuild3) and puts it back; Kit.Prefs.With keeps swInputDimValOnCreate off, journaled, and puts it back (Python: begin_build and
        // end_build's toggle). AddDimension2 with the dialog on would hang the worker.
        // The user's swInputDimValOnCreate is read (never set) before, inside and after Kit's scope, into the read log:
        // the evidence that Kit kept the dialog away and put the preference back (Python's begin_build reads it too).
        ReadPreference("before");
        phase = "batch";
        K("Kit.Batch", "CommandInProgress on for the batch, journaled (Python: put CommandInProgress True)");
        var batch = Kit.Batch(doc);
        Exception pending = null;
        try
        {
            K("Kit.Prefs.With", "swInputDimValOnCreate off for the ops, journaled (Python: SetUserPreferenceToggle(10, False))", "swInputDimValOnCreate", false);
            Kit.Prefs.With(swUserPreferenceToggle_e.swInputDimValOnCreate, false, () => PreferenceThenOps());
            phase = "batch";
            K("Kit.Prefs.With end", "swInputDimValOnCreate put back as it was (Python: SetUserPreferenceToggle(10, previous))");
        }
        catch (Exception x) when (!(x is OperationCanceledException)) { pending = x; }
        timing["opsMs"] = clock.ElapsedMilliseconds;
        phase = "batch";
        K("Kit.Batch end", "Disposing SW-Agent's batch, which by its source runs EditRebuild3 (a rebuild Python does not make), fails on a new feature error and puts CommandInProgress back (Python: put CommandInProgress False)");
        try { batch.Dispose(); }
        catch (Exception x) when (!(x is OperationCanceledException))
        {
            batchNotes.Add(x.Message);
            failures.Add(new object[] { "the batch's rebuild", "SW-Agent's batch for the new part did not complete: " + x.Message });
            stoppedAt = stoppedAt.Length > 0 ? stoppedAt : "the batch's rebuild";
        }
        timing["batchMs"] = clock.ElapsedMilliseconds;
        ReadPreference("after");
        if (pending != null)
            System.Runtime.ExceptionServices.ExceptionDispatchInfo.Capture(pending).Throw();
        phase = "rebuild";
        rebuilt = Rebuild();
        timing["rebuildMs"] = clock.ElapsedMilliseconds;
        phase = "verify";
        Verify();
        timing["verifyMs"] = clock.ElapsedMilliseconds;
    }
    catch (Exception x) when (!(x is OperationCanceledException))
    {
        failures.Add(new object[] { "the build", Said(x) });
        stoppedAt = stoppedAt.Length > 0 ? stoppedAt : "the build";
    }
}

if (made)
    ReadBack();
timing["readMs"] = clock.ElapsedMilliseconds;
timing["totalMs"] = clock.ElapsedMilliseconds;

// The result: swbuild.BuildResult field for field, plus what was read and what was created (PLAN-MCP §2.4).
var ok = failures.Count == 0;
var result = new Dictionary<string, object>
{
    ["schema"] = 1,
    ["job"] = "part.build",
    ["requestKey"] = requestKey,
    ["ok"] = ok,
    ["library"] = new Dictionary<string, object> { ["name"] = "gear-generator", ["version"] = "m0-trial", ["form"] = "snippet", ["source"] = "probe/csharp/spur" },
    ["solidworks"] = new Dictionary<string, object> { ["revision"] = revision },
    ["document"] = new Dictionary<string, object> { ["title"] = title, ["path"] = path, ["documentRef"] = "" },
    ["kind"] = planKind,
    ["recipe"] = planRecipe,
    ["trig"] = trig,
    ["done"] = done,
    ["failures"] = failures,
    ["stoppedAt"] = stoppedAt,
    ["features"] = features,
    ["dimensions"] = dimensions,
    ["manual"] = manual,
    ["checks"] = checks,
    ["rebuilt"] = rebuilt,
    ["saved"] = "",
    ["components"] = new Dictionary<string, object>(),
    ["mates"] = new List<object>(),
    ["mateProblems"] = new List<object>(),
    ["turnedRound"] = new List<object>(),
    ["read"] = read,
    ["readErrors"] = readErrors,
    ["created"] = new Dictionary<string, object>
    {
        ["documents"] = title.Length > 0 ? new List<object> { title } : new List<object>(),
        ["components"] = new List<object>(), ["mates"] = new List<object>(), ["features"] = features,
    },
    ["left"] = made ? "open, unsaved" : "as the gate made it",
    ["batch"] = new Dictionary<string, object> { ["problems"] = batchNotes },
    ["timing"] = timing,
    ["preference"] = new Dictionary<string, object> { ["inputDimValOnCreate"] = preference },
    // untracedReached is swcom.CallLog's: members that reach COM with no entry. Every COM member this C# reaches is
    // an entry (C, V, P, or Entry for Get6; tests/test_spur_trial.py holds every use of a logged member to a line that
    // logs it, and every Kit call to a kit entry before it), so it is empty.
    // A step SW-Agent's Kit takes in its own code (the gate's part, Kit.Batch and its dispose, Kit.Prefs.With) is one
    // "kit" entry: the COM calls inside it are SW-Agent's and are not entries here (Python's own are: GetDocumentTemplate,
    // NewDocument, put CommandInProgress, SetUserPreferenceToggle), so each kit entry is a difference the differences
    // file explains, and its outcome is SW-Agent's receipt.
    ["callLog"] = new Dictionary<string, object> { ["format"] = 1, ["complete"] = logProblems.Count == 0, ["problems"] = logProblems, ["untracedReached"] = new List<object>(), ["entries"] = calls },
    ["readLog"] = new Dictionary<string, object> { ["format"] = 1, ["entries"] = reads },
};
ctx.SetResult(result);

// BuildResult.log_lines, cut to what SW-Agent's progress keeps (24 lines a job).
var lines = new List<string> { $"build   {(title.Length > 0 ? title : "(no document)")} · {planKind} · recipe {planRecipe} · trig {(trig.Length > 0 ? trig : "?")}" };
lines.Add($"ok      {done.Count} steps done; {features.Count} features kept; {calls.Count} calls logged");
foreach (var f in failures.Cast<object[]>().Take(6))
    lines.Add($"FAIL    {f[0]}: {f[1]}");
if (stoppedAt.Length > 0)
    lines.Add($"STOPPED at {stoppedAt}; the part is left open as it is");
foreach (var check in checks.Take(4))
    lines.Add("CHECK   " + check);
if (made)
    lines.Add(rebuilt ? "ok      ForceRebuild3 rebuilt it, after the batch's EditRebuild3" : "FAIL    the rebuild reported an error");
lines.Add($"read    bodies {(read.TryGetValue("bodies", out var b) ? b : "?")}, volume {(read.TryGetValue("volumeMm3", out var v) ? v : "?")} mm3, {readErrors.Count} reading(s) failed");
lines.Add($"time    {clock.ElapsedMilliseconds} ms in the job");
foreach (var line in lines.Take(20))
    Note(line);

// A failed build throws (PLAN-MCP §2.4, layer 2: in M0 there is no job-failure exception yet), so SW-Agent records the
// change as failed and retains the part as its artifact rather than "Created and verified". A build that did not
// rebuild fails too: it is never one to keep.
// The throw keeps only its message, so the failed step's last calls are noted first (FailedCalls, 10_log.csx).
if (!ok || !rebuilt)
{
    foreach (var line in FailedCalls(stoppedAt.Length > 0 ? stoppedAt : ok ? "rebuild" : ""))
        Note(line);
    var first = failures.Cast<object[]>().FirstOrDefault(f => (string)f[0] == stoppedAt) ?? (ok ? null : (object[])failures[0]);
    throw new InvalidOperationException(ok
        ? $"The gear build of {title} did not rebuild cleanly; the part is left open, unsaved."
        : stoppedAt.Length > 0
            ? $"The gear build of {(title.Length > 0 ? title : "the new part")} failed at {stoppedAt}: {first[1]}"
            : $"The gear build of {(title.Length > 0 ? title : "the new part")} failed: {first[0]} {first[1]}");
}
