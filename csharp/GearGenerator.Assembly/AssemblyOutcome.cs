using System.Globalization;
using System.Text.Json.Nodes;

namespace GearGenerator.Assembly;

/// <summary>
/// What an entry does with a job the interpreter did not finish (an exception came out of
/// <see cref="AssemblyJobs.Run(string, IGearAssembly, CancellationToken, bool, Action{AssemblyResult}?)"/>), decided
/// here so it is tested without SW-Agent. In order:
/// <list type="number">
/// <item>SolidWorks was lost or failed inside a call (the <c>sessionGone</c> argument): that COM exception is rethrown
/// as it was, so SW-Agent reports <c>sw_lost</c> or marks SolidWorks faulted (layer 1), never a gear failure.</item>
/// <item>The job was cancelled (an <see cref="OperationCanceledException"/> while SW-Agent's token says so): the
/// cancellation is rethrown as it was, so SW-Agent records the change as cancelled; the turn test has already put its
/// drive back.</item>
/// <item>Anything else: a failure SW-Agent records with a result (its job-failure exception), so what was created and
/// what failed stay attributable: the partial result, the unexpected exception added as its last failure.</item>
/// </list>
/// Each carries progress lines: what was done, what failed, and what the turn test put back.
/// </summary>
public static class AssemblyOutcome
{
    /// <summary>The entry's course: rethrow <see cref="Rethrow"/> as it was, or throw SW-Agent's job failure with
    /// <see cref="Message"/> and <see cref="Result"/>; write <see cref="Lines"/> as progress first.</summary>
    public sealed record Interruption(Exception? Rethrow, string Message, JsonObject? Result, IReadOnlyList<string> Lines);

    public static Interruption Interrupted(Exception primary, bool cancelRequested, Exception? sessionGone, string sessionGoneAt,
                                           AssemblyResult? partial, string entry, string requestKey)
    {
        ArgumentNullException.ThrowIfNull(primary);
        var lines = new List<string>();
        if (partial is not null)
            lines.AddRange(Lines(partial));
        if (sessionGone is not null)
        {
            lines.Add($"LOST    SolidWorks was lost or failed inside a call at {(sessionGoneAt.Length > 0 ? sessionGoneAt : "the start")} " +
                      $"(0x{unchecked((uint)sessionGone.HResult).ToString("X8", CultureInfo.InvariantCulture)}); nothing more was sent to it.");
            return new Interruption(sessionGone, "", null, lines);
        }
        if (primary is OperationCanceledException && cancelRequested)
        {
            lines.Add("CANCELLED the job was cancelled; " + (partial?.TurnTest is { } test
                ? $"the turn test's put-back: {PutBack(test)}"
                : "no turn test had started, so nothing of a drive was in the assembly"));
            return new Interruption(primary, "", null, lines);
        }
        var result = partial ?? new AssemblyResult(entry, requestKey);
        var sentence = $"The gear job stopped on an unexpected {primary.GetType().Name}" +
                       (primary.Message.Trim().Length > 0 ? $": {primary.Message.Trim().TrimEnd('.')}." : ".");
        result.Fail("unexpected fault", sentence);
        lines.Add("FAIL    " + sentence);
        return new Interruption(null, sentence, ResultFit.Failure(result.ToJson()), lines);
    }

    /// <summary>A result's progress lines: what was done and what failed, then the turn test's put-back trace.</summary>
    public static IReadOnlyList<string> Lines(AssemblyResult result)
    {
        ArgumentNullException.ThrowIfNull(result);
        var lines = new List<string>(result.LogLines());
        if (result.TurnTest?["putBack"] is JsonArray trace)
        {
            foreach (var step in trace.OfType<JsonObject>())
            {
                var ok = step["ok"]?.GetValue<bool>() == true;
                lines.Add(ok ? $"putback {step["step"]}" : $"PUTBACK {step["step"]} failed: {step["error"]}");
            }
        }
        return lines;
    }

    private static string PutBack(JsonObject test)
    {
        var failed = (test["putBack"] as JsonArray)?.OfType<JsonObject>().Count(s => s["ok"]?.GetValue<bool>() != true) ?? 0;
        var left = (test["left"] as JsonArray)?.Count ?? 0;
        return failed == 0 && left == 0 ? "the drive was taken away" : $"{failed} step(s) failed and {left} thing(s) of the drive remain";
    }
}
