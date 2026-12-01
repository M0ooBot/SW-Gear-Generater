// DEV-ONLY (M1 qualification), never in the production manifest. One SW-Agent job, one isolated part-creation change
// (newDocument "part", agent-v1, agent-managed), and inside it:
//
//   1. the job is the production part.build job itself (GearJobs.Parse, strict: no extra key), and the edit is worked
//      out from its plan: "No. of Teeth" + 15, as parts_qualification.edit_target does by default. Nothing else is
//      read from the job. A dry run, a bound target, or a plan with no such global is refused before anything is done;
//   2. ctx.Document, the part the gate made, is held to being brand new: a part, untitled (no path), no equations,
//      no solid body, no sketch. Nothing else is looked at: no document list is walked, nothing is activated or
//      selected, ctx.Sw is never asked for a document;
//   3. the unchanged production entry runs on the same ctx: new PartBuildEntry().Run(ctx). It sets the job's result
//      (the build's own result, read before the edit) or throws its own failure, which goes out unchanged;
//   4. the same part is read through the library's public read interpreter (Readings.Take over IsolatedReadSolidWorks)
//      and judged (IsolatedEditRules.BuiltProblems): sound, every global at the job's expectation in one trig unit;
//   5. the edit: Equation(i) put, read back, ForceRebuild3(false) (findings.EQUATION_SET_ROUTE; swcom.rebuild_call),
//      Value(i). Each call is recorded with its arguments and what it returned (PLAN-MCP §2.7); the four edit calls
//      go out as ONE ctx.Log line (IsolatedEditRules.EditCallsPrefix, the request key and the part's title in it) and
//      into the in-gate record. On success that line is the only place they can go: the job's result is part.build's,
//      set once, and SW-Agent keeps ctx.Log lines only in its worker log, not in the receipt. They are the entry's
//      own word for its calls; the state after the edit is still shown only by the separate observed read;
//   6. read again and judged (IsolatedEditRules.EditCallProblems, EditedProblems); the document is held to the same
//      title and no path at every step.
//
// What comes back. SW-Agent lets a job set its result once (ScriptContext.SetResult), and step 3 has set it, so on
// success the job's result is part.build's own, describing the part as built, before the edit; the job returning
// normally is the statement that every check of steps 4-6 passed. The post-edit state is then read by a SEPARATE
// production part.read of the same title (probe/csharp/qualification/isolated_edit.py sends it and judges it by the same
// rules). Any failed check after step 3 throws ExtensionJobFailedException carrying this probe's whole in-gate record
// (schema gear-generator/m1-isolated-edit-ingate), so SW-Agent records the change as failed and retains the part.

using System.Text.Json;
using System.Text.Json.Nodes;
using GearGenerator.Jobs;
using GearGenerator.Worker;
using SwAgent.Extensions;

namespace GearGenerator.Qualification;

/// <summary>DEV-ONLY: build with the unchanged part.build entry, then edit "No. of Teeth" in the same new part.</summary>
public sealed class IsolatedEditEntry : IExtensionJob
{
    /// <summary>The in-gate record's schema (a failure's extensionResult).</summary>
    public const string Schema = "gear-generator/m1-isolated-edit-ingate";

    // SW-Agent keeps a failure's structured result inline up to ResultJson.CapCharacters - 4000; the worker's own
    // margin (Entries.FailureResultBytes) is kept.
    private const int FailureResultBytes = 15_000;

    public void Run(ExtensionJobContext ctx)
    {
        ArgumentNullException.ThrowIfNull(ctx);
        var record = new JsonObject
        {
            ["schema"] = Schema,
            ["schemaVersion"] = 1,
            ["ok"] = false,
            ["entry"] = IsolatedEditRules.EntryName,
            ["requestKey"] = Text(ctx.Job, "requestKey"),
            ["stage"] = "admit",
            ["buildEntry"] = new JsonObject
            {
                ["type"] = typeof(PartBuildEntry).FullName,
                ["assembly"] = typeof(PartBuildEntry).Assembly.GetName().Name,
                ["version"] = typeof(PartBuildEntry).Assembly.GetName().Version?.ToString(),
                ["jobs"] = typeof(GearJobs).Assembly.GetName().Version?.ToString(),
            },
            ["problems"] = new JsonArray(),
        };

        // 1. the job and the edit, before anything is done
        if (ctx.DryRun)
            throw Fail(record, "SW-Agent asked for a dry run, and the isolated edit builds and edits a part; nothing was done.");
        GearJob job;
        try
        {
            job = GearJobs.Parse(ctx.Job.ValueKind == JsonValueKind.Object ? ctx.Job.GetRawText() : "null");
        }
        catch (JobRefusedException exc)
        {
            throw Fail(record, "The job is not a sound part.build job, so nothing was built: " + exc.Message);
        }
        if (job.Job != IsolatedEditRules.JobKind)
            throw Fail(record, $"The job is a '{job.Job}' job; the isolated edit takes the production part.build job only. Nothing was built.");
        EditTarget target;
        try
        {
            target = IsolatedEditRules.Target(job.Plan);
        }
        catch (IsolatedEditRefusedException exc)
        {
            throw Fail(record, exc.Message);
        }
        record["target"] = new JsonObject { ["global"] = target.Global, ["from"] = target.From, ["to"] = target.To };

        // 2. the gate's new part, held to being brand new and untitled
        record["stage"] = "fresh";
        var document = ctx.Document;
        if (document is null)
            throw Fail(record, "SW-Agent's gate gave the job no new part (ctx.Document is null); nothing was built.");
        var reader = new IsolatedReadSolidWorks(document, ctx.Cancel);
        FreshDocument fresh;
        try
        {
            fresh = reader.Fresh(BoundTargets(ctx));
        }
        catch (SolidWorksRefusalException exc)
        {
            throw Fail(record, "The gate's new part could not be inspected, so nothing was built: " + exc.Message);
        }
        record["fresh"] = JsonSerializer.SerializeToNode(fresh);
        record["document"] = new JsonObject { ["title"] = fresh.Title, ["path"] = fresh.Path };
        var freshProblems = IsolatedEditRules.FreshProblems(fresh);
        if (freshProblems.Count > 0)
            throw Fail(record, "ctx.Document is not a brand-new untitled part, so nothing was built: " + string.Join("; ", freshProblems) + ".", freshProblems);
        Note(ctx, $"isolated edit: {fresh.Title} is new, untitled and empty; building it with the unchanged part.build entry, then \"{target.Global}\" {target.From} -> {target.To}.");

        // 3. the unchanged production entry, on the same ctx. Its own failure goes out as it threw it.
        record["stage"] = "build";
        new PartBuildEntry().Run(ctx);
        record["buildResultSet"] = true;

        // 4. the part as built, read and judged in the gate
        record["stage"] = "postbuild";
        Same(record, reader, fresh.Title);
        var before = Readings.Take(reader, job.Plan, ctx.Cancel);
        record["before"] = new JsonObject { ["read"] = before.Read.DeepClone(), ["errors"] = before.Errors.DeepClone() };
        var built = IsolatedEditRules.BuiltProblems(before.Read, before.Errors, job, target, out var trig);
        record["trig"] = trig;
        if (built.Count > 0)
            throw Fail(record, $"The part as built is not sound, so it was not edited: {built[0]}.", built);

        // 5. the edit, in the same part, every call recorded with what it returned
        record["stage"] = "edit";
        EditMade edit;
        try
        {
            edit = reader.SetGlobal(target);
        }
        catch (Exception exc) when (exc is SolidWorksRefusalException or IsolatedEditRefusedException)
        {
            throw Fail(record, $"The edit of \"{target.Global}\" stopped: {exc.Message}");
        }
        var calls = IsolatedEditRules.EditCallsRecord(Text(ctx.Job, "requestKey"), fresh.Title, target, edit);
        record["edit"] = new JsonObject
        {
            ["method"] = "in-gate: EquationMgr Equation(i) indexed put, read back, ForceRebuild3(false)",
            ["index"] = edit.Index,
            ["textSet"] = edit.Set,
            ["textRead"] = edit.Read,
            ["rebuilt"] = edit.Rebuilt,
            ["valueRead"] = double.IsFinite(edit.Value) ? JsonValue.Create(edit.Value) : null,
            ["calls"] = calls,
            ["search"] = IsolatedEditRules.CallRows(edit.Search),
        };
        // The edit's own calls as one progress line: on success the only place they can go (the result is part.build's,
        // set once), and SW-Agent keeps it only in its worker log. A failure carries them in this record as well.
        Note(ctx, IsolatedEditRules.EditCallsLine(calls.DeepClone().AsObject()));
        var editProblems = IsolatedEditRules.EditCallProblems(target, edit);

        // 6. the part after the edit, read and judged in the gate
        record["stage"] = "postedit";
        Same(record, reader, fresh.Title);
        var after = Readings.Take(reader, job.Plan, ctx.Cancel);
        record["after"] = new JsonObject { ["read"] = after.Read.DeepClone(), ["errors"] = after.Errors.DeepClone() };
        editProblems.AddRange(IsolatedEditRules.EditedProblems(before.Read, after.Read, after.Errors, job.Plan, target, edit.Rebuilt));
        editProblems = editProblems.Distinct(StringComparer.Ordinal).ToList();
        Same(record, reader, fresh.Title);
        if (editProblems.Count > 0)
            throw Fail(record, $"The isolated edit of \"{target.Global}\" did not verify: {editProblems[0]}.", editProblems);

        var v0 = before.Read["volumeMm3"]?.ToJsonString() ?? "?";
        var v1 = after.Read["volumeMm3"]?.ToJsonString() ?? "?";
        Note(ctx, $"isolated edit verified in {fresh.Title}: \"{target.Global}\" {target.From} -> {target.To}, rebuilt, one body, " +
                  $"no feature in error, volume {v0} -> {v1} mm3. The job's result is part.build's own, from before the edit.");
    }

    /// <summary>The document is still the one the gate made: the same title, no path, a part.</summary>
    private static void Same(JsonObject record, IsolatedReadSolidWorks reader, string title)
    {
        (string Title, string Path, int Type) now;
        try
        {
            now = reader.Identity();
        }
        catch (SolidWorksRefusalException exc)
        {
            throw Fail(record, "The part's title and path would not read: " + exc.Message);
        }
        if (now.Title != title || now.Path.Length != 0 || now.Type != IsolatedEditRules.PartType)
        {
            throw Fail(record, $"ctx.Document is no longer the untitled part {title} the gate made " +
                               $"(it reads '{now.Title}', type {now.Type}{(now.Path.Length != 0 ? ", with a path" : "")}).");
        }
    }

    /// <summary>How many targets the route bound (an isolated creation binds none).</summary>
    private static int BoundTargets(ExtensionJobContext ctx)
    {
        try
        {
            return ctx.Params.GetFiles("targets").Count;
        }
        catch (InvalidCastException)
        {
            try
            {
                return string.IsNullOrEmpty(ctx.Params.GetString("targets")) ? 0 : 1;
            }
            catch (InvalidCastException)
            {
                return 1;
            }
        }
        catch (KeyNotFoundException)
        {
            return 0;
        }
    }

    private static string Text(JsonElement o, string key) =>
        o.ValueKind == JsonValueKind.Object && o.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.String
            ? v.GetString() ?? ""
            : "";

    private static void Note(ExtensionJobContext ctx, string line)
    {
        try
        {
            ctx.Log(line);
        }
        catch (InvalidOperationException)
        {
        }
    }

    /// <summary>The job fails with the in-gate record as its result (SPEC/09 X2.8), cut to SW-Agent's inline limit:
    /// the full equation lists go first, then the feature trees; what failed is never cut.</summary>
    private static ExtensionJobFailedException Fail(JsonObject record, string message, IEnumerable<string>? problems = null)
    {
        var list = record["problems"] as JsonArray ?? [];
        foreach (var p in problems ?? [message])
            list.Add(p);
        record["problems"] = list;
        record["message"] = message;
        foreach (var (side, key) in new[] { ("before", "equations"), ("after", "equations"), ("before", "features"),
                                            ("after", "features"), ("before", "featureStates"), ("after", "featureStates") })
        {
            if (JsonSerializer.SerializeToUtf8Bytes(record).Length <= FailureResultBytes)
                break;
            if (record[side]?["read"] is JsonObject read && read[key] is JsonArray rows)
            {
                read[key + "Count"] = rows.Count;
                read.Remove(key);
            }
        }
        if (JsonSerializer.SerializeToUtf8Bytes(record).Length > FailureResultBytes)
        {
            record.Remove("before");
            record.Remove("after");
            record["cut"] = "The readings were removed to fit SW-Agent's inline limit for a failure.";
        }
        return new ExtensionJobFailedException(message, JsonSerializer.SerializeToElement(record));
    }
}
