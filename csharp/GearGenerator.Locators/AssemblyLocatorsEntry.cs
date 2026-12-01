// The assembly.locators entry SW-Agent's worker calls (SPEC/09 X2) under its generic read-only extension route:
// runExtensionJob with effects "read-only" and one explicit target (the assembly's path, or doc:<title> when it is
// untitled). SW-Agent runs it inside its verified read (JobRunner.RunVerifiedExtensionAsync →
// VerifiedReadExecutor): ctx.Document is null, the target arrives as params.targets, and the read fails if anything
// it observes changed. No new host operation is needed: this is an ordinary worker extension job.
//
// A read that ran returns its result by ctx.SetResult (plain data). A job refused before or while it reached its
// target throws SW-Agent's ExtensionJobFailedException with a compact result. A pick (a face, or an edge that is a
// circle) that cannot be read, including one SolidWorks threw on, is not a failure of the job: it is an item with ok
// false, its status, the sentence and what was read of it. A lost, faulted or busy SolidWorks, or a cancelled job, is never caught (Core/Failures.cs).
//
// SW-Agent resolves an entry's type in the manifest's worker.assembly only (ExtensionJobRunner: EntryAssembly().
// GetType). So this type is reached either by a manifest whose worker.assembly is this DLL, or by a one-line
// forwarding entry in GearGenerator.Worker; which one is the coordinator's choice (README.md, "Wiring it in").

using System.Diagnostics;
using System.Text.Json;
using SwAgent.Extensions;

namespace GearGenerator.Locators;

/// <summary><c>assembly.locators</c>: reads the user's selected faces and circular edges, or finds them again by reference. Changes nothing.</summary>
public sealed class AssemblyLocatorsEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => LocatorEntry.Run(ctx);
}

/// <summary>The entry's body, callable from a forwarding entry in another worker assembly.</summary>
public static class LocatorEntry
{
    private static string AssemblyName => typeof(LocatorEntry).Assembly.GetName().Name ?? "GearGenerator.Locators";

    public static void Run(ExtensionJobContext ctx)
    {
        ArgumentNullException.ThrowIfNull(ctx);
        var clock = Stopwatch.StartNew();
        var requestKey = Text(ctx.Job, "requestKey");
        var read = Text(ctx.Job, "read");
        LocatorJob job;
        try
        {
            job = LocatorJob.Parse(ctx.Job);
            if (ctx.Document is not null)
                throw new LocatorRefusalException("assembly.locators is a read: it is sent with effects read-only and a target, and this request came with a write route's document.");
        }
        catch (LocatorRefusalException refusal)
        {
            throw Failed("the job", requestKey, read, refusal.Message);
        }

        try
        {
            var reader = new LocatorReader(ctx.Sw, job, ctx.Cancel);
            var (document, count, items) = reader.Run(ReadTarget(ctx));
            var result = Readings.Result(job, AssemblyName, document, count, items, clock.ElapsedMilliseconds);
            Note(ctx, Summary(job, count, items));
            ctx.SetResult(result);
        }
        catch (LocatorRefusalException refusal)
        {
            throw Failed("the target", job.RequestKey, job.Read, refusal.Message);
        }
        catch (Exception error) when (Failures.RefusesOneItem(error))
        {
            // Reading the target itself failed (its documents, type, configuration, selection count): no item was
            // read, so the job fails with a structured result. A lost, faulted or busy SolidWorks is not caught here
            // (Failures.EndsTheRead) and reaches SW-Agent as itself.
            throw Failed("the target", job.RequestKey, job.Read, $"SolidWorks failed reading the target ({Failures.Describe(error)}).");
        }
    }

    private static ExtensionJobFailedException Failed(string stoppedAt, string requestKey, string read, string sentence) =>
        new($"The locator read is refused: {sentence}", Readings.Failure(requestKey, read, AssemblyName, stoppedAt, sentence));

    private static string Summary(LocatorJob job, int? count, List<object?> items)
    {
        var ok = items.Count(item => item is Dictionary<string, object?> d && d["ok"] is true);
        return job.Read == LocatorWire.ReadSelection
            ? $"locators: {count} selected, {ok} faces or circular edges tied to their parts, {items.Count - ok} refused"
            : $"locators: {items.Count} references, {ok} found, {items.Count - ok} refused";
    }

    /// <summary>The verified read's one target (params.targets: one text, or a list of one), as part.read takes it.</summary>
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

    private static void Note(ExtensionJobContext ctx, string line)
    {
        try
        {
            ctx.Log(line);
        }
        catch (InvalidOperationException)
        {
            // A progress line is a courtesy.
        }
    }
}
