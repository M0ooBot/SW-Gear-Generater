// The entry points for SW-Agent's worker (SPEC/09 X2), one IExtensionJob per assembly job kind, and their one body,
// AssemblyEntryHost.Run, public so that the manifest's entry assembly may be another DLL: SW-Agent resolves an entry's
// type only inside the manifest's ONE worker.assembly (WorkerLibraryFiles.RequireEntry, ExtensionJobRunner
// .EntryAssembly), so the development bundle (csharp/GearGenerator.Assembly.DevBundle) declares its own small entry
// types that call this host. The three types below are the production form; they take no test hooks.
//
// Each run reads only ctx: the job (ctx.Job), the SolidWorks session (ctx.Sw), the document the route made or bound
// (ctx.Document) and, for a read, params.targets. It runs GearGenerator.Assembly's interpreter over GearAssembly and
// hands back, in this order of precedence:
//   - SolidWorks lost or faulted inside a call: that COMException itself, rethrown unwrapped, so SW-Agent reports
//     sw_lost or marks SolidWorks faulted (layer 1), never a gear failure (the part worker's rule, Entries.cs).
//   - the job cancelled (SW-Agent's token): the OperationCanceledException as it was, after the turn test's drive was
//     put back with cancellation held off; what was done and put back is written as progress first.
//   - a job refused or failed, or stopped by a fault that is no refusal: SW-Agent's ExtensionJobFailedException with
//     the result fitted under SW-Agent's inline failure limit (ResultFit.Failure), so SW-Agent records the change as
//     failed and keeps what it made for the cleanup the server asks for at once (PLAN-MCP §2.5, X2.8).
//   - a job that ran clean: ctx.SetResult(the result as plain data, call log included), the call log left out (and
//     said to be) when SW-Agent's walker would refuse the whole; a result too large even then is a failure.
//
// The routes, as SW-Agent at 690c698 grants them (read from its source, not run with these entries):
//   assembly.build  newDocument "assembly", effect edits-open-document; params.targets = the saved part paths the job
//                   inserts (AgentAssemblyCreate.InspectInputs). Grants Kit.Batch; NOT Kit.Assembly.Restoring, so a
//                   build never carries a turn test (the reader refuses one).
//   assembly.edit   effect edits-open-document on targets[0] = the open assembly ("doc:<title>" or its path), then the
//                   saved part paths it inserts (AgentAssemblyEditPreflight); params.preserveExisting, mayChange,
//                   transformTolerance. Grants Kit.Batch, Kit.Assembly.Restoring and ObserveMotion.
//   assembly.read   effect read-only; ctx.Document is null and the target arrives as params.targets.
//   assembly.turn   (M4) as assembly.edit, sent with params.expectNoNetChange true: the turn test on demand, the whole
//                   change in SW-Agent's restoring scope. An interference-only inspection is an assembly.edit carrying
//                   inspect, held to the same parameter (InspectionRoute); interference is never a read (SPEC/09
//                   experiment 6: it cleared the selection and set the save flag).
// NONE OF THIS HAS RUN AGAINST SOLIDWORKS: no assembly job has been sent through SW-Agent with these entries.

using System.Diagnostics;
using System.Reflection;
using System.Runtime.ExceptionServices;
using System.Text.Json;
using System.Text.Json.Nodes;
using GearGenerator.Jobs;
using SwAgent.Extensions;

namespace GearGenerator.Assembly.Worker;

/// <summary><c>assembly.build</c>, production form: no test hooks.</summary>
public sealed class AssemblyBuildEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => AssemblyEntryHost.Run(ctx, AssemblyFindings.JobAssemblyBuild, allowTestHooks: false);
}

/// <summary><c>assembly.edit</c>, production form: no test hooks.</summary>
public sealed class AssemblyEditEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => AssemblyEntryHost.Run(ctx, AssemblyFindings.JobAssemblyEdit, allowTestHooks: false);
}

/// <summary><c>assembly.read</c>, production form.</summary>
public sealed class AssemblyReadEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => AssemblyEntryHost.Run(ctx, AssemblyFindings.JobAssemblyRead, allowTestHooks: false);
}

/// <summary><c>assembly.turn</c> (M4: the turn test on demand), production form. A live assembly edit sent with
/// <c>expectNoNetChange</c>; an interference-only inspection comes to <see cref="AssemblyEditEntry"/> instead.</summary>
public sealed class AssemblyTurnEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => AssemblyEntryHost.Run(ctx, AssemblyFindings.JobAssemblyTurn, allowTestHooks: false);
}

/// <summary>The assembly entries' body. See the file's head for what it hands back and when.</summary>
public static class AssemblyEntryHost
{
    /// <summary>SW-Agent keeps about 24 progress lines a job.</summary>
    internal const int ProgressLines = 20;

    /// <summary>SW-Agent clips an entry's exception message to its first 3,500 characters; shortened here first, in
    /// the middle, so its end (often the reason) is kept.</summary>
    internal const int FailureMessageCharacters = 3_000;

    /// <summary>This assembly's version (Major.Minor.Build).</summary>
    public static string Version => Short(typeof(AssemblyEntryHost).Assembly.GetName().Version);

    /// <summary>Run one assembly job for the entry named <paramref name="entry"/>. <paramref name="allowTestHooks"/>:
    /// true only for the development bundle's entries, which alone take a job's <c>testHooks</c>.</summary>
    public static void Run(ExtensionJobContext ctx, string entry, bool allowTestHooks)
    {
        ArgumentNullException.ThrowIfNull(ctx);
        ArgumentNullException.ThrowIfNull(entry);
        var clock = Stopwatch.StartNew();
        var requestKey = Text(ctx.Job, "requestKey");
        if (Admit(ctx, entry) is { } refusal)
        {
            var refused = new AssemblyResult(entry, requestKey);
            refused.Fail("the job", refusal);
            var json = refused.ToJson();
            Decorate(json, entry, allowTestHooks, null, clock);
            throw new ExtensionJobFailedException(Message(refusal), Element(ResultFit.Failure(json)));
        }

        var log = new AssemblyCallLog();
        var sw = new GearAssembly(ctx.Sw, ctx.Document, log, ctx.Cancel,
                                  entry == AssemblyFindings.JobAssemblyRead ? ReadTarget(ctx) : null)
        {
            InspectionTarget = ctx.Job.TryGetProperty("inspect", out _) ? ReadTarget(ctx) : null,
        };
        AssemblyResult? partial = null;
        AssemblyResult result;
        try
        {
            result = AssemblyJobs.Run(ctx.Job.GetRawText(), sw, ctx.Cancel, allowTestHooks, started => partial = started);
        }
        catch (Exception x) when (!Faults.IsFatal(x))
        {
            var course = AssemblyOutcome.Interrupted(x, ctx.Cancel.IsCancellationRequested, sw.SessionGone, sw.SessionGoneAt,
                                                     partial, entry, requestKey);
            foreach (var line in Progress(course.Lines))
                Note(ctx, line);
            foreach (var line in log.FailedCalls())
                Note(ctx, line);
            if (course.Rethrow is { } again)
            {
                if (ReferenceEquals(again, x))
                    throw;
                ExceptionDispatchInfo.Capture(again).Throw();
            }
            var failed = course.Result!;
            Decorate(failed, entry, allowTestHooks, log, clock);
            throw new ExtensionJobFailedException(Message(course.Message), Element(ResultFit.Failure(failed)));
        }

        foreach (var line in Progress(AssemblyOutcome.Lines(result)))
            Note(ctx, line);
        if (sw.SessionGone is { } gone)
        {
            // The interpreter took the lost SolidWorks for a failed step; SW-Agent must see the COM failure itself.
            var lost = AssemblyOutcome.Interrupted(gone, false, gone, sw.SessionGoneAt, null, entry, requestKey);
            Note(ctx, lost.Lines[^1]);
            ExceptionDispatchInfo.Capture(gone).Throw();
        }
        var output = result.ToJson();
        Decorate(output, entry, allowTestHooks, log, clock);
        if (result.Ok)
        {
            object? value;
            try
            {
                value = ResultFit.Success(output, out var cutNote);
                if (cutNote is not null)
                    Note(ctx, cutNote);
            }
            catch (ResultTooLargeException tooLarge)
            {
                throw new ExtensionJobFailedException(Message(tooLarge.Message), Element(tooLarge.Result));
            }
            // SW-Agent's SetResult takes plain data and refuses a JSON DOM value (QueryResultWalker; M1's finding).
            ctx.SetResult(value);
            return;
        }
        foreach (var line in log.FailedCalls())
            Note(ctx, line);
        var message = result.FailureMessage.Length > 0 ? result.FailureMessage : $"The gear job {result.RequestKey} failed.";
        throw new ExtensionJobFailedException(Message(message), Element(ResultFit.Failure(output)));
    }

    /// <summary>
    /// What the entry holds the job to before anything reaches SolidWorks; null when admitted. The job's shape, its
    /// library and minVersion are the reader's to judge; this is what only an entry knows: which entry this is, that
    /// the libraries loaded with it are one build, that a change has no dry run, and which document SW-Agent bound.
    /// </summary>
    private static string? Admit(ExtensionJobContext ctx, string entry)
    {
        var job = ctx.Job;
        if (job.ValueKind != JsonValueKind.Object)
            return "The gear job is refused and nothing is made: the job is not a JSON object.";
        var kind = Text(job, "job");
        if (kind != entry)
        {
            return $"The gear job is refused and nothing is made: it is a {(kind.Length > 0 ? PyText.Repr(ResultFit.Clip(kind, 200)) : "job with no kind")} " +
                   $"sent to the {PyText.Repr(entry)} entry, which serves {PyText.Repr(entry)} only.";
        }
        if (LibraryMismatch() is { } mismatch)
            return "The gear job is refused and nothing is made: " + mismatch;
        if (ctx.DryRun && entry != AssemblyFindings.JobAssemblyRead)
            return "The gear job is refused and nothing is made: SW-Agent asked for a dry run, and an assembly change has no dry run.";
        if (InspectionRoute(job.TryGetProperty("inspect", out _) || entry == AssemblyFindings.JobAssemblyTurn, ExpectsNoNetChange(ctx)) is { } route)
            return "The gear job is refused and nothing is made: " + route;
        if (entry == AssemblyFindings.JobAssemblyRead ? ctx.Document is not null && ReadTarget(ctx) is not null : ctx.Document is null)
        {
            return entry == AssemblyFindings.JobAssemblyRead
                ? "The gear job is refused and nothing is read: SW-Agent bound both a document and a target."
                : "The gear job is refused and nothing is made: SW-Agent's route gave the job no assembly (ctx.Document is null).";
        }
        if (job.TryGetProperty("locators", out var locators) && locators.ValueKind == JsonValueKind.Array &&
            locators.GetArrayLength() > 0 && !AttachmentRoute(ctx, locators))
            return "The gear job is refused and nothing is made: a face attachment must target its locator's assembly by documentRef, declare the inserted part, and protect every existing component.";
        return null;
    }

    private static bool AttachmentRoute(ExtensionJobContext ctx, JsonElement locators)
    {
        try
        {
            var targets = ctx.Params.GetFiles("targets");
            if (targets.Count != 2 || !ctx.Params.GetBool("preserveExisting") || ExpectsNoNetChange(ctx) ||
                ReadParamFlag(ctx, "discardUnsaved") ||
                ctx.Params.GetFiles("mayChange").Count != 0)
                return false;
            if (locators.EnumerateArray().Any(locator => !Text(locator, "component").StartsWith(
                $"assembly-object:{targets[0]}:component:", StringComparison.Ordinal)))
                return false;
            var insert = ctx.Job.GetProperty("plan").GetProperty("ops")[0];
            return string.Equals(Text(insert, "path"), targets[1], StringComparison.OrdinalIgnoreCase);
        }
        catch (Exception error) when (error is KeyNotFoundException or InvalidCastException or InvalidOperationException or IndexOutOfRangeException)
        {
            return false;
        }
    }

    /// <summary>
    /// An inspection (M4: a job carrying <c>inspect</c>, or any <c>assembly.turn</c>) changes nothing, and is admitted
    /// only on SW-Agent's confirmed whole-change path: <c>params.expectNoNetChange</c> true, which puts the entire act in
    /// one restoring scope (AgentWriteAct.EditAssembly: <c>options.ExpectNoNetChange ? scopes.Begin()</c>), so a drive
    /// left behind or a component not back fails the change. Null when admitted.
    /// </summary>
    internal static string? InspectionRoute(bool inspection, bool expectNoNetChange) =>
        inspection && !expectNoNetChange
            ? "an inspection changes nothing, so it is sent as a live assembly edit with params.expectNoNetChange true " +
              "(SW-Agent's whole-change no-net-change scope), and this one was not; without it SW-Agent would not verify that " +
              "the assembly is as it was."
            : null;

    /// <summary><c>params.expectNoNetChange</c> as SW-Agent handed it to the job: false when absent or not a boolean.</summary>
    private static bool ExpectsNoNetChange(ExtensionJobContext ctx) =>
        ReadParamFlag(ctx, InspectionFindings.ExpectNoNetChange);

    private static bool ReadParamFlag(ExtensionJobContext ctx, string name)
    {
        try
        {
            return ctx.Params.GetBool(name);
        }
        catch (Exception x) when (x is KeyNotFoundException or InvalidCastException)
        {
            return false;
        }
    }

    /// <summary>
    /// Whether GearGenerator.Jobs and GearGenerator.Assembly, as loaded now beside this assembly, are the ones it was
    /// built with: <see cref="Jobs.Findings.LibraryVersion"/> is a constant compiled into this assembly, so comparing
    /// against it alone can never catch a mismatched DLL. The loaded assemblies' versions and the loaded Findings'
    /// constants are read at run time, and all must agree. Null when they do (the part worker's check, for three DLLs).
    /// </summary>
    internal static string? LibraryMismatch()
    {
        var findings = typeof(Jobs.Findings);
        string? Runtime(string name) =>
            findings.GetField(name, BindingFlags.Public | BindingFlags.Static)?.GetRawConstantValue() as string;
        return LibraryMismatch(Version, Short(typeof(AssemblyJobs).Assembly.GetName().Version),
                               Short(typeof(GearJobs).Assembly.GetName().Version), Runtime(nameof(Jobs.Findings.LibraryVersion)),
                               Runtime(nameof(Jobs.Findings.LibraryName)), Jobs.Findings.LibraryVersion);
    }

    internal static string? LibraryMismatch(string worker, string assembly, string jobsAssembly, string? jobsVersion,
                                            string? jobsName, string compiledWith)
    {
        if (jobsName != Jobs.Findings.LibraryName)
            return $"the loaded GearGenerator.Jobs names its library {PyText.Repr(jobsName ?? "(nothing)")}, not {PyText.Repr(Jobs.Findings.LibraryName)}.";
        if (jobsVersion is null)
            return "the loaded GearGenerator.Jobs says no library version (Findings.LibraryVersion), so it cannot be held to this worker.";
        if (worker == assembly && assembly == jobsAssembly && jobsAssembly == jobsVersion && jobsVersion == compiledWith)
            return null;
        return $"this worker assembly is {Jobs.Findings.LibraryName} {worker}, built against GearGenerator.Jobs {compiledWith}, but the " +
               $"GearGenerator.Assembly loaded with it is {assembly} and the GearGenerator.Jobs is assembly version {jobsAssembly} serving " +
               $"{jobsVersion}; they were built apart. Stage the worker folder's DLLs from one build.";
    }

    /// <summary>What the entry adds to a result: which library and entry ran it, the call log and Kit's evidence, the
    /// time it took.</summary>
    private static void Decorate(JsonObject result, string entry, bool allowTestHooks, AssemblyCallLog? log, Stopwatch clock)
    {
        var library = result["library"] as JsonObject ?? [];
        library["name"] = Jobs.Findings.LibraryName;
        library["version"] = Version;
        library["form"] = "library";
        library["assembly"] = typeof(AssemblyEntryHost).Assembly.GetName().Name;
        library["bundle"] = allowTestHooks ? "development" : "production";
        library["jobs"] = typeof(GearJobs).Assembly.GetName().Name;
        library["jobsVersion"] = Short(typeof(GearJobs).Assembly.GetName().Version);
        result["library"] = library;
        result["entry"] = entry;
        if (log is not null)
        {
            result["kitProblems"] = new JsonArray([.. log.KitProblems.Select(p => (JsonNode)JsonValue.Create(p))]);
            result["callLog"] = new JsonObject
            {
                ["format"] = 1,
                ["complete"] = true,
                ["entries"] = JsonSerializer.SerializeToNode(log.Entries),
            };
        }
        result["timing"] = new JsonObject { ["jobMs"] = clock.Elapsed.TotalMilliseconds };
    }

    /// <summary>The read's one target (the part worker's ReadTarget): params.targets as a list of one, or text.</summary>
    private static string? ReadTarget(ExtensionJobContext ctx)
    {
        try
        {
            var targets = ctx.Params.GetFiles("targets");
            return targets.Count == 1 ? targets[0] : null;
        }
        catch (InvalidCastException)
        {
            try
            {
                return ctx.Params.GetString("targets");
            }
            catch (InvalidCastException)
            {
                return null;
            }
        }
        catch (KeyNotFoundException)
        {
            return null;
        }
    }

    private static string Text(JsonElement o, string key) =>
        o.ValueKind == JsonValueKind.Object && o.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.String
            ? v.GetString() ?? ""
            : "";

    private static string Short(Version? v)
    {
        v ??= new Version(0, 0, 0);
        return string.Create(CultureInfo.InvariantCulture, $"{v.Major}.{v.Minor}.{Math.Max(0, v.Build)}");
    }

    private static string Message(string message) => ResultFit.Clip(message, FailureMessageCharacters);

    private static JsonElement Element(JsonObject json) => JsonSerializer.SerializeToElement(json);

    /// <summary>The heading, every line that is not a plain "ok" step, then the last lines, with a count of what was
    /// left out (the part worker's Progress).</summary>
    internal static List<string> Progress(IReadOnlyList<string> lines)
    {
        if (lines.Count <= ProgressLines)
            return [.. lines];
        var keep = new SortedSet<int> { 0 };
        for (var i = 1; i < lines.Count && keep.Count < ProgressLines - 1; i++)
        {
            if (!lines[i].StartsWith("ok ", StringComparison.Ordinal) && !lines[i].StartsWith("putback ", StringComparison.Ordinal))
                keep.Add(i);
        }
        for (var i = lines.Count - 1; i > 0 && keep.Count < ProgressLines - 1; i--)
            keep.Add(i);
        var shown = keep.Select(i => lines[i]).ToList();
        shown.Insert(1, string.Create(CultureInfo.InvariantCulture, $"...     {lines.Count - keep.Count} of {lines.Count} log lines not shown"));
        return shown;
    }

    /// <summary>A progress line is a courtesy: one that cannot be written (after a cancel, too) stops nothing.</summary>
    private static void Note(ExtensionJobContext ctx, string line)
    {
        try
        {
            ctx.Log(line);
        }
        catch (Exception x) when (!Faults.IsFatal(x))
        {
            // Nothing to do: the line is lost, the job's outcome is not.
        }
    }
}
