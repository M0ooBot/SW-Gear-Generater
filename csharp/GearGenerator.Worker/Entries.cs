// The entry points SW-Agent's worker calls (SPEC/09 X2): one IExtensionJob per job kind, declared in extension.json.
// An entry reads nothing but ctx: the job (ctx.Job), the SolidWorks session (ctx.Sw) and the document the route made
// or bound (ctx.Document). It runs GearGenerator.Jobs' interpreter over GearSolidWorks and hands back what it found:
//   - a job that built (or read) cleanly: ctx.SetResult(the whole result, call logs included). SW-Agent records the
//     change as created and verified, and writes a result over its 20,000-character cap to its results file. A result
//     over what SW-Agent's walker takes at all (4,000,000 of its characters) is never cut silently: SuccessValue
//     carries the call logs as counts and says so, and a result too large even then is reported as a failure.
//   - a job that was refused, or ran and failed: SW-Agent's ExtensionJobFailedException, carrying a compact result
//     (PLAN-MCP §2.4, layer 2; SPEC/09 X2.8) with the calls of the step it stopped in, always within SW-Agent's inline
//     limit and its message within SW-Agent's clip, so the reason is never lost to either. A normal return is what
//     SW-Agent records as "Created and verified"; only an exception takes its retain-and-report path, so a failed
//     build never returns normally.
//   - a job in which SolidWorks was lost (a disconnect) or failed inside a call (RPC_E_SERVERFAULT): that
//     COMException itself, rethrown unwrapped, so SW-Agent reports sw_lost (layer 1) or marks the SolidWorks faulted,
//     and never a gear failure.
// Nothing here retries, falls back to another route, or skips a step: what the job cannot do is refused by name.

using System.Diagnostics;
using System.Reflection;
using System.Runtime.ExceptionServices;
using System.Text.Json;
using System.Text.Json.Nodes;
using GearGenerator.Jobs;
using SwAgent.Extensions;

namespace GearGenerator.Worker;

/// <summary>
/// <c>part.build</c>: one gear part built in the new part SW-Agent's gate made for the request (isolated part
/// creation, <c>newDocument: "part"</c>, <c>params.preferences: ["swInputDimValOnCreate"]</c>). Never saves.
/// </summary>
public sealed class PartBuildEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => GearEntry.Run(ctx, GearEntry.PartBuild);
}

/// <summary><c>part.read</c>: the read-back of a part SW-Agent bound as the read's target. Changes nothing.</summary>
public sealed class PartReadEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => GearEntry.Run(ctx, GearEntry.PartRead);
}

internal static class GearEntry
{
    internal const string PartBuild = "part.build";
    internal const string PartRead = "part.read";
    internal const string LibraryName = "gear-generator";

    // SW-Agent keeps a failure's structured result inline up to ResultJson.CapCharacters - 4000 bytes and replaces a
    // larger one with {truncated: true}; a margin is left under that.
    internal const int FailureResultBytes = 15_000;

    // SW-Agent keeps about 24 progress lines a job.
    private const int ProgressLines = 20;

    // SW-Agent's QueryResultWalker refuses a SetResult value past QueryResultLimits.MaxCharacters (4,000,000, SDK
    // 690c698), and that refusal fails the change. The walker does not count serialized JSON: it charges fixed prices
    // (WalkerCharacters), about 1.19 times the serialized length on M0's call logs. This limit is in the walker's own
    // characters, priced exactly as it prices them; the margin under 4,000,000 is only for a later SDK's prices, which
    // GearGenerator.Worker.Tests' WalkerPriceTests would catch against that SDK.
    internal const long SuccessResultCharacters = 3_900_000;

    // QueryResultLimits.MaxDepth: the walker refuses a list or object nested this deep (the top value is depth 0).
    internal const int WalkerMaxDepth = 32;

    // SW-Agent puts an entry's exception message into its own after SnippetWireLimits.Clip(message, 3500), which keeps
    // the start only. A message is shortened here first, in the middle, so its end (often the reason) is kept.
    internal const int FailureMessageCharacters = 3_000;

    // The longest requestKey there is (model.check_request_key: 1 to 128 ASCII characters). A failed result carries a
    // longer one as "" (Python compares a non-blank key with the one it sent) and says how long it was.
    internal const int RequestKeyCharacters = 128;

    // The failure step a result too large to carry even without its call logs is reported at.
    internal const string ResultStep = "the result";

    // How much of a failed result the stopped step's own entries may take; the rest of Compact's order follows.
    internal const int StoppedStepBytes = 6_000;

    // The longest a text in a last-resort failed result may be, tried in turn until the result fits; each text is
    // shortened in the middle and says how long it was (Clip).
    private static readonly int[] LastResortTexts = [int.MaxValue, 4_000, 2_000, 1_000, 500, 250, 128, 64];

    // The failures a last-resort result lists (the stopped step's among them), beside failuresCount.
    private const int LastResortFailures = 6;

    /// <summary>This assembly's version (Major.Minor.Build); it must be the version the job reader serves.</summary>
    internal static string Version => Short(typeof(GearEntry).Assembly.GetName().Version);

    internal static void Run(ExtensionJobContext ctx, string entry)
    {
        ArgumentNullException.ThrowIfNull(ctx);
        var clock = Stopwatch.StartNew();
        var requestKey = Text(ctx.Job, "requestKey");
        if (Admit(ctx, entry) is { } refusal)
            throw new ExtensionJobFailedException(Message(refusal), Refused(entry, requestKey, refusal));

        var calls = new CallLog();
        var sw = new GearSolidWorks(ctx.Sw, ctx.Document, calls, ctx.Cancel, entry == PartRead ? ReadTarget(ctx) : null);
        if (entry == PartRead)
            sw.UseReadLog();
        var outcome = GearJobs.Run(ctx.Job.GetRawText(), sw, ctx.Cancel);
        var result = outcome.ToJson();
        Decorate(result, sw, clock, entry);

        foreach (var line in Progress(outcome.LogLines()))
            Note(ctx, line);
        if (sw.SessionGone is { } gone)
        {
            // The interpreter took the lost SolidWorks for a failed step; SW-Agent must see the COM failure itself.
            Note(ctx, $"LOST    SolidWorks was lost or failed inside a call at {(sw.SessionGoneAt.Length > 0 ? sw.SessionGoneAt : "the start")} " +
                      $"(0x{unchecked((uint)gone.HResult).ToString("X8", CultureInfo.InvariantCulture)}); nothing more was sent to it.");
            ExceptionDispatchInfo.Capture(gone).Throw();
        }
        if (outcome.Ok)
        {
            // Throws SW-Agent's job failure when the result cannot be carried even without its call logs.
            var value = SuccessValue(result, out var cutNote);
            if (cutNote is not null)
                Note(ctx, cutNote);
            ctx.SetResult(value);
            return;
        }
        var (stoppedAt, sentence) = Stopped(result);
        var stopped = sw.StoppedStep(stoppedAt, sentence);
        // The failure's own calls, since a failed job's result is cut to fit (at most three lines).
        if (stopped is not null)
        {
            Note(ctx, StepLine(stopped));
            foreach (var line in CallLog.FailedCalls(stopped))
                Note(ctx, line);
        }
        var message = outcome.FailureMessage.Length > 0 ? outcome.FailureMessage : $"The gear job {requestKey} failed.";
        throw new ExtensionJobFailedException(Message(message), Compact(result, calls, stopped, stoppedAt));
    }

    /// <summary>Where the result says the job stopped, and the sentence of the failure there (the first failure when
    /// it names no step).</summary>
    internal static (string StoppedAt, string Sentence) Stopped(JsonObject result)
    {
        var at = result["stoppedAt"] is JsonValue v && v.TryGetValue<string>(out var text) ? text : "";
        string first = "", there = "";
        if (result["failures"] is JsonArray failures)
        {
            foreach (var failure in failures)
            {
                if (failure is not JsonArray { Count: >= 2 } pair || pair[1] is not JsonValue why || !why.TryGetValue<string>(out var said))
                    continue;
                if (first.Length == 0)
                    first = said;
                if (there.Length == 0 && pair[0] is JsonValue what && what.TryGetValue<string>(out var label) && label == at)
                    there = said;
            }
        }
        return (at, there.Length > 0 ? there : first);
    }

    private static string StepLine(StepSpan span)
    {
        var label = span.Label.Length > 0 ? span.Label : "(no step)";
        var range = span.End > span.Start
            ? string.Create(CultureInfo.InvariantCulture, $", #{span.Start + 1} to #{span.End}")
            : "";
        return string.Create(CultureInfo.InvariantCulture, $"CALLS   stopped in {label}: {span.End - span.Start} call(s){range}");
    }

    /// <summary>
    /// What the entry holds the job to before anything reaches SolidWorks; null when admitted. The job's shape, its
    /// library and minVersion are the job reader's to judge (GearGenerator.Jobs.JobReader); this is only what an
    /// entry knows: which entry this is, that a dry run builds nothing, and that this assembly is the version the
    /// reader says it serves.
    /// </summary>
    private static string? Admit(ExtensionJobContext ctx, string entry)
    {
        var job = ctx.Job;
        if (job.ValueKind != JsonValueKind.Object)
            return "The gear job is refused and nothing is built: the job is not a JSON object.";
        var kind = Text(job, "job");
        if (kind != entry)
        {
            // The kind is the job's own text, of any length: shortened, so the sentence's reason stays readable.
            return $"The gear job is refused and nothing is built: it is a {(kind.Length > 0 ? Quote(Clip(kind, 200)) : "job with no kind")} " +
                $"sent to the {Quote(entry)} entry, which serves {Quote(entry)} only.";
        }
        if (LibraryMismatch() is { } mismatch)
            return "The gear job is refused and nothing is built: " + mismatch;
        if (ctx.DryRun && entry == PartBuild)
            return "The gear job is refused and nothing is built: SW-Agent asked for a dry run, and a gear build has no dry run.";
        return null;
    }

    /// <summary>
    /// A verified read's one target, as SW-Agent binds it into params.targets (one text, or a list of one), as M0's
    /// main_read.csx read it; null when there is none, which UseDocument refuses with a sentence.
    /// </summary>
    internal static string? ReadTarget(ExtensionJobContext ctx)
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

    /// <summary>
    /// Whether the GearGenerator.Jobs this worker runs with, as loaded now, is the one it was built with. The worker's
    /// own <see cref="Findings.LibraryVersion"/> is a constant compiled into it, so comparing against it alone can never
    /// catch a mismatched GearGenerator.Jobs.dll; the loaded assembly's version and its Findings constants are read at
    /// run time (reflection over the loaded type), and all four must agree. Null when they do.
    /// </summary>
    internal static string? LibraryMismatch()
    {
        var jobs = typeof(GearJobs).Assembly;
        var findings = typeof(Findings);
        string? Runtime(string name) =>
            findings.GetField(name, BindingFlags.Public | BindingFlags.Static)?.GetRawConstantValue() as string;
        return LibraryMismatch(Version, Short(jobs.GetName().Version), Runtime(nameof(Findings.LibraryVersion)),
            Runtime(nameof(Findings.LibraryName)), Findings.LibraryVersion);
    }

    /// <summary>The check <see cref="LibraryMismatch()"/> makes, over its four readings: the worker assembly's
    /// version, the loaded Jobs assembly's version, the loaded Jobs' Findings.LibraryVersion and LibraryName, and the
    /// Findings.LibraryVersion the worker was compiled against.</summary>
    internal static string? LibraryMismatch(string worker, string jobsAssembly, string? jobsVersion, string? jobsName, string compiledWith)
    {
        if (jobsName != LibraryName)
            return $"the loaded GearGenerator.Jobs names its library {Quote(jobsName ?? "(nothing)")}, not {Quote(LibraryName)}.";
        if (jobsVersion is null)
            return "the loaded GearGenerator.Jobs says no library version (Findings.LibraryVersion), so it cannot be held to this worker.";
        if (worker == jobsAssembly && jobsAssembly == jobsVersion && jobsVersion == compiledWith)
            return null;
        return $"this worker assembly is {LibraryName} {worker}, built against GearGenerator.Jobs {compiledWith}, but the " +
               $"GearGenerator.Jobs loaded with it is assembly version {jobsAssembly} and serves {jobsVersion}; the two " +
               "were built apart. Stage GearGenerator.Worker.dll and GearGenerator.Jobs.dll from one build.";
    }

    private static string Short(Version? v)
    {
        v ??= new Version(0, 0, 0);
        return string.Create(CultureInfo.InvariantCulture, $"{v.Major}.{v.Minor}.{Math.Max(0, v.Build)}");
    }

    private static string Text(JsonElement o, string key) =>
        o.ValueKind == JsonValueKind.Object && o.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.String
            ? v.GetString() ?? ""
            : "";

    /// <summary>
    /// The log cut to what SW-Agent's progress keeps: the heading, every line that is not a plain "ok" step (a
    /// failure, a check, a manual step, where it stopped), then the last lines, in their order; a count stands for
    /// what was left out.
    /// </summary>
    internal static List<string> Progress(IReadOnlyList<string> lines)
    {
        if (lines.Count <= ProgressLines)
            return [.. lines];
        var keep = new SortedSet<int> { 0 };
        for (var i = 1; i < lines.Count && keep.Count < ProgressLines - 1; i++)
        {
            if (!lines[i].StartsWith("ok ", StringComparison.Ordinal))
                keep.Add(i);
        }
        for (var i = lines.Count - 1; i > 0 && keep.Count < ProgressLines - 1; i--)
            keep.Add(i);
        var shown = keep.Select(i => lines[i]).ToList();
        shown.Insert(1, string.Create(CultureInfo.InvariantCulture, $"...     {lines.Count - keep.Count} of {lines.Count} log lines not shown"));
        return shown;
    }

    private static string Quote(string s) => "'" + s.Replace("'", "\\'", StringComparison.Ordinal) + "'";

    private static void Note(ExtensionJobContext ctx, string line)
    {
        // A progress line is a courtesy: a report that cannot be written stops nothing.
        try
        {
            ctx.Log(line);
        }
        catch (InvalidOperationException)
        {
        }
    }

    private static JsonObject LibraryNode() => new()
    {
        ["name"] = LibraryName,
        ["version"] = Version,
        ["form"] = "library",
        ["assembly"] = typeof(GearEntry).Assembly.GetName().Name,
        ["jobs"] = typeof(GearJobs).Assembly.GetName().Name,
        ["jobsVersion"] = Short(typeof(GearJobs).Assembly.GetName().Version),
    };

    /// <summary>A job refused by the entry: the result's shape, nothing called on SolidWorks, fitted like any failed
    /// result (the requestKey and the sentence are the job's own text, of any length).</summary>
    internal static JsonElement Refused(string entry, string requestKey, string sentence) => Fit(new JsonObject
    {
        ["schema"] = 1,
        ["job"] = entry,
        ["requestKey"] = requestKey,
        ["ok"] = false,
        ["library"] = LibraryNode(),
        ["failures"] = new JsonArray(new JsonArray("the job", sentence)),
        ["stoppedAt"] = "the job",
        ["left"] = "as the gate made it",
    });

    /// <summary>An exception message SW-Agent passes on whole: shortened here, in the middle, past
    /// <see cref="FailureMessageCharacters"/> (SW-Agent would keep only its start).</summary>
    internal static string Message(string message) => Clip(message, FailureMessageCharacters);

    /// <summary>
    /// <paramref name="text"/> as it is when it has at most <paramref name="most"/> characters; otherwise its start and
    /// its end around a note of how long it was, <paramref name="most"/> characters in all (the note alone when there is
    /// no room for more). A surrogate pair is never split.
    /// </summary>
    internal static string Clip(string text, int most)
    {
        if (text.Length <= most)
            return text;
        var note = string.Create(CultureInfo.InvariantCulture, $" [... {text.Length} characters, the middle cut ...] ");
        var keep = Math.Max(0, most - note.Length);
        var head = keep / 2;
        if (head > 0 && char.IsHighSurrogate(text[head - 1]))
            head--;
        var tail = text.Length - (keep - head);
        if (tail < text.Length && char.IsLowSurrogate(text[tail]))
            tail++;
        return string.Concat(text.AsSpan(0, head), note, text.AsSpan(tail));
    }

    /// <summary>What the entry adds to the interpreter's result: the library, both call logs, Kit's evidence, time.</summary>
    internal static void Decorate(JsonObject result, GearSolidWorks sw, Stopwatch clock, string entry)
    {
        var library = result["library"] as JsonObject ?? [];
        foreach (var (key, value) in LibraryNode())
            library[key] = value?.DeepClone();
        result["library"] = library;
        result["entry"] = entry;
        result["preference"] = new JsonObject { ["inputDimValOnCreate"] = Node(sw.Preference) };
        result["batch"] = new JsonObject { ["problems"] = Node(sw.KitProblems) };
        result["endBuild"] = new JsonObject { ["problems"] = Node(sw.EndProblems) };
        result["callLog"] = Node(sw.Calls.ToResult(withCompleteness: true));
        result["readLog"] = Node(sw.Reads.ToResult(withCompleteness: false));
        result["timing"] = new JsonObject { ["totalMs"] = clock.ElapsedMilliseconds };
    }

    private static JsonNode? Node(object value) => JsonSerializer.SerializeToNode(value);

    /// <summary>
    /// JSON as plain data (a dictionary, a list, text, a whole number, a number, true/false, null), which is what
    /// SW-Agent's ScriptContext.SetResult accepts: it refuses a JSON DOM value. A number written without a fraction or
    /// exponent that fits a long stays whole; every other number is a double (<see cref="PlainNumber"/>).
    /// </summary>
    internal static object? Plain(JsonElement e) => e.ValueKind switch
    {
        JsonValueKind.Object => e.EnumerateObject().ToDictionary(p => p.Name, p => Plain(p.Value), StringComparer.Ordinal),
        JsonValueKind.Array => e.EnumerateArray().Select(Plain).ToList(),
        JsonValueKind.String => e.GetString(),
        JsonValueKind.Number => PlainNumber(e),
        JsonValueKind.True => true,
        JsonValueKind.False => false,
        _ => null,
    };

    /// <summary>
    /// A JSON number as <see cref="Plain"/> hands it on, boxed: the bare <c>-0</c> as the double -0.0, else a number
    /// written without a fraction or exponent that fits a long as that long, else a double. No integer is negative
    /// zero, so <c>-0</c> is only ever a double: System.Text.Json writes a double's -0.0 as <c>-0</c> (as it writes
    /// 25.0 as <c>25</c>), and taken for a whole number it would become the long 0 and lose its sign before SW-Agent
    /// recorded anything. SW-Agent's walker writes the double back as <c>-0</c> and prices it as any double
    /// (<see cref="WalkerCharacters"/>). What a double written without its fraction cannot say (25.0 against 25, 0.0
    /// against 0) is not recovered here.
    /// </summary>
    internal static object PlainNumber(JsonElement e)
    {
        var raw = e.GetRawText();
        // JSON's integer grammar (-?(0|[1-9][0-9]*)) has one negative zero, written exactly so.
        if (raw == "-0")
            return -0.0;
        // Boxed apart: a conditional of long and double is a double, which would make every whole number a double.
        return raw.AsSpan().IndexOfAny(".eE") < 0 && e.TryGetInt64(out var whole) ? (object)whole : e.GetDouble();
    }

    /// <summary>
    /// What a clean job hands to ctx.SetResult, as plain data (SW-Agent's SetResult refuses a JSON DOM value): the
    /// whole result when SW-Agent's walker prices it at most <see cref="SuccessResultCharacters"/>
    /// (<see cref="WalkerCharacters"/>; every fixture's projected result is, by GearGenerator.Worker.Tests'
    /// ResultSizeTests). Past that the walker would refuse it and fail a change that built cleanly, so the call logs'
    /// entries are left out, never silently: each log says <c>complete: false</c>, how many entries it had and why, and
    /// <paramref name="cutNote"/> is a progress line saying the same, in capitals, for a person to act on (the
    /// qualification refuses an incomplete log). A result still too large, or one the walker would refuse at any size,
    /// is not handed to SetResult at all: this throws SW-Agent's ExtensionJobFailedException naming it, with the result
    /// fitted as a failed one, so the change fails with the reason instead of with the walker's refusal and no result.
    /// </summary>
    /// <exception cref="ExtensionJobFailedException">The result cannot be carried even without its call logs.</exception>
    internal static object? SuccessValue(JsonObject result, out string? cutNote)
    {
        cutNote = null;
        var whole = Plain(JsonSerializer.SerializeToElement(result));
        var priced = WalkerCharacters(whole);
        if (priced <= SuccessResultCharacters)
            return whole;
        var why = string.Create(CultureInfo.InvariantCulture,
            $"The whole result was {Priced(priced)}, over the {SuccessResultCharacters:N0} this worker sends so that SW-Agent's walker (4,000,000) does not refuse a clean build; the entries are not carried.");
        var cut = WithoutLogEntries(result, why);
        var value = Plain(JsonSerializer.SerializeToElement(cut));
        var left = WalkerCharacters(value);
        if (left <= SuccessResultCharacters)
        {
            cutNote = string.Create(CultureInfo.InvariantCulture,
                $"CALL LOG NOT CARRIED: the result was {Priced(priced)}; the call logs' entries were left out and say so.");
            return value;
        }
        var failed = (JsonObject)cut.DeepClone();
        var sentence = string.Create(CultureInfo.InvariantCulture,
            $"The job ran cleanly, but its result is {Priced(left)} even with the call logs' entries left out, over the {SuccessResultCharacters:N0} this worker sends (SW-Agent's walker refuses past 4,000,000); it is reported as a failure so that the result is not lost unsaid. {LeftText(result)}");
        failed["ok"] = false;
        if (failed["failures"] is not JsonArray failures)
            failed["failures"] = failures = [];
        failures.Add(new JsonArray(ResultStep, sentence));
        failed["stoppedAt"] = ResultStep;
        throw new ExtensionJobFailedException(Message(sentence), Fit(failed));
    }

    private static string Priced(long? characters) => characters is { } n
        ? string.Create(CultureInfo.InvariantCulture, $"{n:N0} characters as SW-Agent's walker counts them")
        : $"a value SW-Agent's walker refuses at any size (nested {WalkerMaxDepth} deep, or a number JSON cannot hold)";

    private static string LeftText(JsonObject result) =>
        result["left"] is JsonValue v && v.TryGetValue<string>(out var left) && left.Length > 0 ? $"The document is left {left}." : "";

    /// <summary>The result with each call log's entries left out and said to be: <c>complete: false</c>, the count,
    /// and <paramref name="why"/> in its problems and its <c>cut</c>.</summary>
    private static JsonObject WithoutLogEntries(JsonObject result, string why)
    {
        var cut = (JsonObject)result.DeepClone();
        foreach (var key in new[] { "callLog", "readLog" })
        {
            if (cut[key] is not JsonObject log)
                continue;
            var entries = (log["entries"] as JsonArray)?.Count ?? 0;
            var problems = log["problems"] as JsonArray ?? [];
            problems.Add(why);
            cut[key] = new JsonObject
            {
                ["format"] = log["format"]?.DeepClone(),
                ["complete"] = false,
                ["problems"] = problems.DeepClone(),
                ["untracedReached"] = log["untracedReached"]?.DeepClone(),
                ["entriesCount"] = entries,
                ["entries"] = new JsonArray(),
                ["cut"] = why,
            };
        }
        return cut;
    }

    /// <summary>
    /// What SW-Agent's QueryResultWalker (SDK 690c698, as ScriptContext.SetResult runs it on a job's value) charges
    /// against <c>QueryResultLimits.MaxCharacters</c> for <paramref name="value"/>, a value as <see cref="Plain"/> makes
    /// one; null when the walker refuses it at any size. Its prices, not the serialized length: null 4, true/false 5,
    /// a whole number 20, a finite double 24, a text its UTF-16 length plus 2 (however JSON would escape it), each list
    /// item 1 more and each object entry its name's length plus 4 more. A list or object nested
    /// <see cref="WalkerMaxDepth"/> deep, a nonfinite double (a script's result refuses it) and any other type are
    /// refused. GearGenerator.Worker.Tests' WalkerPriceTests hold this to the walker itself, at its limit.
    /// </summary>
    internal static long? WalkerCharacters(object? value)
    {
        long total = 0;
        return Price(value, 0, ref total) ? total : null;
    }

    private static bool Price(object? value, int depth, ref long total)
    {
        switch (value)
        {
            case null:
                total += 4;
                return true;
            case bool:
                total += 5;
                return true;
            case string text:
                total += text.Length + 2L;
                return true;
            case long or int:
                total += 20;
                return true;
            case double d:
                total += 24;
                return double.IsFinite(d);
            case Dictionary<string, object?> map:
                if (depth >= WalkerMaxDepth)
                    return false;
                foreach (var (name, item) in map)
                {
                    total += 1 + name.Length + 3L;
                    if (!Price(item, depth + 1, ref total))
                        return false;
                }
                return true;
            case List<object?> list:
                if (depth >= WalkerMaxDepth)
                    return false;
                foreach (var item in list)
                {
                    total += 1;
                    if (!Price(item, depth + 1, ref total))
                        return false;
                }
                return true;
            default:
                return false;
        }
    }

    /// <summary>
    /// A failed job's result, cut to fit SW-Agent's inline limit for a failure (<see cref="Fit"/>). The call logs become
    /// counts, the failed calls (at most three lines) and the step the job stopped in: its label, where it is in the
    /// log, and its entries, the last ones first kept, up to <see cref="StoppedStepBytes"/> (<c>entriesNotCarried</c>
    /// counts the rest).
    /// </summary>
    internal static JsonElement Compact(JsonObject result, CallLog calls, StepSpan? stopped = null, string stoppedAt = "")
    {
        var compact = (JsonObject)result.DeepClone();
        compact["callLog"] = new JsonObject
        {
            ["format"] = 1,
            ["entries"] = calls.Entries.Count,
            ["complete"] = calls.Problems.Count == 0,
            ["failedCalls"] = Node(CallLog.FailedCalls(stopped)),
            ["stoppedStep"] = StepNode(stopped, stoppedAt, StoppedStepBytes),
            ["cut"] = "A failed job's result is cut to fit SW-Agent's inline limit; only the stopped step's entries are carried.",
        };
        compact["readLog"] = new JsonObject { ["format"] = 1, ["entries"] = LogCount(result["readLog"]) };
        return Fit(compact);
    }

    /// <summary>
    /// A failed result as SW-Agent keeps it inline: at most <see cref="FailureResultBytes"/> (measured as SW-Agent
    /// writes it), always, whatever the job's own text holds, so SW-Agent never replaces it with <c>{truncated}</c>
    /// and the reason is never lost. A requestKey longer than any requestKey is carried as <c>""</c> with
    /// <c>requestKeyNotCarried</c> saying so. Then, only while too large: the read-back, the done list, the features,
    /// the dimensions, the created list and the manual steps are shortened to their last five beside
    /// <c>&lt;key&gt;Count</c> (a list) or left out (Python's <c>jobs.result</c> names what is missing), then the
    /// stopped step's entries. Then the last resort (<see cref="LastResort"/>): the failure's receipt, every failure up
    /// to six (the stopped step's always among them) beside <c>failuresCount</c>, the checks, the failed calls and the
    /// stopped step. If that is still too large, its texts are shortened in the middle, each saying how long it was
    /// (<see cref="Clip"/>), longest first; the checks go before a failure's text is shortened, and last of all only the
    /// stopped step's failure is listed. The requestKey is never shortened, and <c>textsCut</c> says how far the texts
    /// were.
    /// </summary>
    internal static JsonElement Fit(JsonObject compact)
    {
        if (compact["requestKey"] is JsonValue keyNode && keyNode.TryGetValue<string>(out var key) && key.Length > RequestKeyCharacters)
        {
            compact["requestKey"] = "";
            compact["requestKeyNotCarried"] = string.Create(CultureInfo.InvariantCulture,
                $"The job's requestKey is {key.Length:N0} characters, longer than any requestKey (1 to {RequestKeyCharacters}), so it is not carried.");
        }
        foreach (var name in new[] { "read", "done", "features", "dimensions", "created", "manual" })
        {
            if (Bytes(compact) <= FailureResultBytes)
                break;
            if (compact[name] is JsonArray list && list.Count > 0)
            {
                compact[name + "Count"] = list.Count;
                compact[name] = new JsonArray(list.Skip(Math.Max(0, list.Count - 5)).Select(n => n?.DeepClone()).ToArray());
            }
            else
            {
                compact.Remove(name);
            }
        }
        if (Bytes(compact) > FailureResultBytes && compact["callLog"] is JsonObject log)
            EmptyStep(log["stoppedStep"] as JsonObject);
        if (Bytes(compact) <= FailureResultBytes)
            return JsonSerializer.SerializeToElement(compact);

        JsonObject? last = null;
        foreach (var form in new[] { LastResortForm.Whole, LastResortForm.NoChecks, LastResortForm.StoppedOnly })
        {
            // Every failure's text whole, with the checks if they fit, before any text is shortened.
            var whole = LastResort(compact, form);
            foreach (var most in LastResortTexts)
            {
                if (form == LastResortForm.Whole && most < int.MaxValue)
                    break;
                last = most == int.MaxValue ? whole : Clipped(whole, most);
                if (most < int.MaxValue)
                    last["textsCut"] = most;
                if (Bytes(last) <= FailureResultBytes)
                    return JsonSerializer.SerializeToElement(last);
            }
        }
        // Not reached: the smallest form (about 25 texts of at most 64 characters, the requestKey at most 128) is under
        // 11,000 bytes even when every character is escaped to six (GearGenerator.Worker.Tests' FailureFitTests).
        return JsonSerializer.SerializeToElement(last);
    }

    private enum LastResortForm
    {
        Whole,
        NoChecks,
        StoppedOnly,
    }

    /// <summary>The last resort's receipt of a failure: what failed, where, the failed calls and the stopped step (its
    /// entries left out), and the logs' counts. <paramref name="form"/> says whether the checks and the failures other
    /// than the stopped step's are carried.</summary>
    private static JsonObject LastResort(JsonObject compact, LastResortForm form)
    {
        var failures = compact["failures"] as JsonArray ?? [];
        var at = compact["stoppedAt"] is JsonValue v && v.TryGetValue<string>(out var said) ? said : "";
        var stopped = -1;
        for (var i = 0; i < failures.Count && stopped < 0; i++)
        {
            if (failures[i] is JsonArray { Count: >= 1 } pair && pair[0] is JsonValue what && what.TryGetValue<string>(out var label) && label == at)
                stopped = i;
        }
        var shown = Enumerable.Range(0, Math.Min(failures.Count, LastResortFailures)).ToList();
        if (stopped >= LastResortFailures)
            shown[^1] = stopped;
        if (form == LastResortForm.StoppedOnly && failures.Count > 0)
            shown = [Math.Max(stopped, 0)];
        var log = compact["callLog"] as JsonObject;
        // Each field is carried as the result had it, and a field it did not have is left out, never written as null:
        // a part.read has no stoppedAt or left, and Python refuses null where it reads text.
        var last = new JsonObject();
        Carry(compact, last, "schema");
        Carry(compact, last, "job");
        Carry(compact, last, "requestKey");
        last["ok"] = false;
        Carry(compact, last, "library");
        Carry(compact, last, "document");
        Carry(compact, last, "refused");
        last["failuresCount"] = failures.Count;
        last["failures"] = new JsonArray([.. shown.Select(i => failures[i]?.DeepClone())]);
        Carry(compact, last, "stoppedAt");
        if (form == LastResortForm.Whole)
            Carry(compact, last, "checks");
        Carry(compact, last, "left");
        Carry(compact, last, "requestKeyNotCarried");
        var lastLog = new JsonObject { ["format"] = 1, ["entries"] = LogCount(log) };
        if (log is not null)
        {
            Carry(log, lastLog, "complete");
            Carry(log, lastLog, "failedCalls");
            if (Carry(log, lastLog, "stoppedStep"))
                EmptyStep(lastLog["stoppedStep"] as JsonObject);
        }
        lastLog["cut"] = "Cut to SW-Agent's inline limit: only the failed calls kept.";
        last["callLog"] = lastLog;
        last["readLog"] = new JsonObject { ["format"] = 1, ["entries"] = LogCount(compact["readLog"]) };
        return last;
    }

    /// <summary><paramref name="from"/>'s <paramref name="key"/> copied into <paramref name="to"/> as it is (an
    /// explicit null included) when <paramref name="from"/> has it; nothing when it has not. Whether it had it.</summary>
    private static bool Carry(JsonObject from, JsonObject to, string key)
    {
        if (!from.TryGetPropertyValue(key, out var value))
            return false;
        to[key] = value?.DeepClone();
        return true;
    }

    /// <summary>A copy of <paramref name="node"/> with every text value shortened to <paramref name="most"/> characters
    /// (<see cref="Clip"/>), except the top level's requestKey, which Python compares whole.</summary>
    private static JsonObject Clipped(JsonObject node, int most)
    {
        JsonNode? Copy(JsonNode? n) => n switch
        {
            JsonObject o => new JsonObject(o.Select(p => KeyValuePair.Create(p.Key, Copy(p.Value)))),
            JsonArray a => new JsonArray([.. a.Select(Copy)]),
            JsonValue v when v.TryGetValue<string>(out var text) => JsonValue.Create(Clip(text, most)),
            _ => n?.DeepClone(),
        };
        var copy = (JsonObject)Copy(node)!;
        if (node["requestKey"] is { } key)
            copy["requestKey"] = key.DeepClone();
        return copy;
    }

    /// <summary>A log's entry count, as a result carries it: <c>entriesCount</c> (a success result cut), a number in
    /// <c>entries</c> (a failed result's), or the length of its <c>entries</c> list.</summary>
    private static int LogCount(JsonNode? log) => log switch
    {
        JsonObject o when o["entriesCount"] is JsonValue c && c.TryGetValue<int>(out var n) => n,
        JsonObject o when o["entries"] is JsonValue c && c.TryGetValue<int>(out var n) => n,
        JsonObject o when o["entries"] is JsonArray list => list.Count,
        _ => 0,
    };

    /// <summary>The stopped step's entries left out of <paramref name="step"/>, added to its count of those not carried.</summary>
    private static void EmptyStep(JsonObject? step)
    {
        if (step?["entries"] is not JsonArray { Count: > 0 } entries)
            return;
        var before = step["entriesNotCarried"] is JsonValue n && n.TryGetValue<int>(out var count) ? count : 0;
        step["entriesNotCarried"] = before + entries.Count;
        step["entries"] = new JsonArray();
    }

    /// <summary>The stopped step as a failed result carries it: which step, where in which log, and its last entries up
    /// to <paramref name="bytes"/> (none for 0), with a count of those not carried.</summary>
    internal static JsonObject? StepNode(StepSpan? span, string stoppedAt, int bytes)
    {
        if (span is null)
            return null;
        var entries = span.Entries();
        var kept = new List<JsonNode?>();
        var used = 0;
        for (var i = entries.Count - 1; i >= 0 && bytes > 0; i--)
        {
            var node = JsonSerializer.SerializeToNode(entries[i]);
            var size = JsonSerializer.SerializeToUtf8Bytes(entries[i]).Length;
            if (used + size > bytes)
                break;
            used += size;
            kept.Insert(0, node);
        }
        return new JsonObject
        {
            ["at"] = stoppedAt,
            ["step"] = span.Label,
            ["log"] = span.Log.Name,
            ["firstSeq"] = span.Start + 1,
            ["lastSeq"] = span.End,
            ["calls"] = span.End - span.Start,
            ["entries"] = new JsonArray([.. kept]),
            ["entriesNotCarried"] = entries.Count - kept.Count,
        };
    }

    private static int Bytes(JsonObject o) => JsonSerializer.SerializeToUtf8Bytes(o).Length;
}
