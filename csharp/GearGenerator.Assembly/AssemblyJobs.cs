using System.Text.Json;
using System.Text.Json.Nodes;
using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>
/// The assembly library's one way in for the worker: a job's text in, an <see cref="AssemblyResult"/> out. The
/// worker sets <see cref="AssemblyResult.ToJson"/> as the job's result when <see cref="AssemblyResult.Ok"/>, and
/// otherwise throws SW-Agent's job-failure exception with <see cref="AssemblyResult.FailureMessage"/> and the same
/// JSON (SPEC/09 X2.8), so SW-Agent records the change as failed and keeps what it made for cleanup (§2.5).
/// </summary>
public static class AssemblyJobs
{
    /// <summary>Read and run one job. A refused job is a result that is not ok, never an exception;
    /// <see cref="OperationCanceledException"/> passes through, after the turn test's drive is put back, and so does a
    /// fault that is no refusal. <paramref name="allowTestHooks"/>: only the development bundle's entries pass true
    /// (<see cref="TestHooks"/>). <paramref name="started"/> is handed the result as soon as it exists, so a caller that
    /// receives an exception still has the partial result (<see cref="AssemblyOutcome"/>).</summary>
    public static AssemblyResult Run(string json, IGearAssembly sw, CancellationToken cancel, bool allowTestHooks = false,
                                     Action<AssemblyResult>? started = null)
    {
        ArgumentNullException.ThrowIfNull(json);
        ArgumentNullException.ThrowIfNull(sw);
        AssemblyJob job;
        try
        {
            job = AssemblyJobReader.Read(json, allowTestHooks);
        }
        catch (JobRefusedException exc)
        {
            var (kind, key) = Identify(json);
            var refused = new AssemblyResult(kind, key);
            started?.Invoke(refused);
            refused.Fail("the job", exc.Message);
            return refused;
        }
        return Run(job, sw, cancel, started);
    }

    public static AssemblyResult Run(AssemblyJob job, IGearAssembly sw, CancellationToken cancel,
                                     Action<AssemblyResult>? started = null)
    {
        ArgumentNullException.ThrowIfNull(job);
        cancel.ThrowIfCancellationRequested();
        if (job.Inspection is not null)
            return AssemblyInspect.Run(job, sw, cancel, started);
        return job.Job == AssemblyFindings.JobAssemblyRead
            ? AssemblyRead.Run(job, sw, cancel, started)
            : AssemblyBuild.Run(job, sw, cancel, started);
    }

    /// <summary>A failure's result cut to fit SW-Agent's inline failure limit (<see cref="ResultFit.Failure"/>): the
    /// failures, where it stopped, what was created (what cleanup removes) and the turn test's report are kept longest;
    /// whatever is left out is named in <c>notCarried</c>, never sent as an empty reading.</summary>
    public static JsonObject Compact(AssemblyResult result, int limitBytes)
    {
        ArgumentNullException.ThrowIfNull(result);
        return ResultFit.Failure(result.ToJson(), limitBytes);
    }

    private static (string Job, string RequestKey) Identify(string json)
    {
        try
        {
            using var document = JsonDocument.Parse(json);
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object)
                return ("", "");
            static string Text(JsonElement root, string key) =>
                root.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() ?? "" : "";
            return (Text(root, "job"), Text(root, "requestKey"));
        }
        catch (JsonException)
        {
            return ("", "");
        }
    }
}
