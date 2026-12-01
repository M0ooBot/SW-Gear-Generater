using System.Text.Json;

namespace GearGenerator.Jobs;

/// <summary>
/// The library's one way in for the worker (PLAN-MCP §2.3-§2.4): a job's text in, a <see cref="JobOutcome"/> out. The
/// worker sets <see cref="JobOutcome.ToJson"/> as the job's result when <see cref="JobOutcome.Ok"/>, and otherwise
/// throws SW-Agent's job-failure exception with <see cref="JobOutcome.FailureMessage"/> and the same JSON (X2.8), so
/// SW-Agent records the change as failed and retains what it made.
/// </summary>
public static class GearJobs
{
    /// <summary>The job in <paramref name="json"/>, held to everything a part job is held to.</summary>
    /// <exception cref="JobRefusedException">It is not one.</exception>
    public static GearJob Parse(string json) => JobReader.Read(json);

    /// <summary>Read and run one job. Never throws for a refused job or a failed step: those are outcomes that are
    /// not <see cref="JobOutcome.Ok"/>. Throws <see cref="OperationCanceledException"/> when
    /// <paramref name="cancel"/> is cancelled, and <see cref="ArgumentNullException"/>.</summary>
    public static JobOutcome Run(string json, IGearSolidWorks sw, CancellationToken cancel)
    {
        ArgumentNullException.ThrowIfNull(json);
        ArgumentNullException.ThrowIfNull(sw);
        GearJob job;
        try
        {
            job = JobReader.Read(json);
        }
        catch (JobRefusedException exc)
        {
            var (kind, key) = Identify(json);
            return new RefusedOutcome(kind, key, exc.Message);
        }
        return Run(job, sw, cancel);
    }

    /// <summary>Run a job already read.</summary>
    public static JobOutcome Run(GearJob job, IGearSolidWorks sw, CancellationToken cancel)
    {
        ArgumentNullException.ThrowIfNull(job);
        ArgumentNullException.ThrowIfNull(sw);
        cancel.ThrowIfCancellationRequested();
        return job.Job switch
        {
            Findings.JobPartBuild => PartBuild.Run(job, sw, cancel),
            Findings.JobPartRead => PartRead.Run(job, sw, cancel),
            _ => new RefusedOutcome(job.Job, job.RequestKey,
                                    $"The job is {PyText.Repr(job.Job)}; this library serves part jobs only."),
        };
    }

    /// <summary>The job kind and requestKey of a refused job, where its text says them plainly; "" otherwise. Only
    /// for the refusal's result: nothing is decided on them.</summary>
    private static (string Job, string RequestKey) Identify(string json)
    {
        try
        {
            using var document = JsonDocument.Parse(json);
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object)
            {
                return ("", "");
            }
            static string Text(JsonElement root, string key) =>
                root.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() ?? "" : "";
            return (Text(root, "job"), Text(root, "requestKey"));
        }
        catch (Exception exc) when (exc is JsonException or InvalidOperationException or ArgumentException)
        {
            return ("", "");
        }
    }
}
