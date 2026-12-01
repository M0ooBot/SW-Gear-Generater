// The assembly worker's call log (PLAN-MCP §2.7 guard 1): every COM member reached, its arguments as plain values,
// its result or its error, so a C# run can be diffed call by call against swcom's call log of the same change. The
// part worker's CallLog is internal to GearGenerator.Worker; this is the same shape, kept small.

using System.Diagnostics;
using System.Runtime.InteropServices;

namespace GearGenerator.Assembly.Worker;

internal sealed class AssemblyCallLog
{
    public List<Dictionary<string, object?>> Entries { get; } = [];

    /// <summary>What happened at SW-Agent's Kit (scopes opened and closed) and what Kit said when it refused.</summary>
    public List<string> KitProblems { get; } = [];

    public string Step { get; set; } = "";

    public Dictionary<string, object?> Entry(string op, string member, object?[]? args)
    {
        var e = new Dictionary<string, object?>
        {
            ["i"] = Entries.Count,
            ["step"] = Step,
            ["op"] = op,
            ["member"] = member,
            ["args"] = args is null ? new List<object?>() : args.Select(a => Plain(a, 0)).ToList(),
        };
        Entries.Add(e);
        return e;
    }

    public void Kit(string member, string note) => Entry("kit", member, null)["note"] = note;

    public static double Ms(long started) => Math.Round(Stopwatch.GetElapsedTime(started).TotalMilliseconds, 3);

    public static Dictionary<string, object?> Error(Exception x) => new()
    {
        ["type"] = x.GetType().Name,
        ["hresult"] = "0x" + unchecked((uint)x.HResult).ToString("X8", System.Globalization.CultureInfo.InvariantCulture),
        ["message"] = x.Message,
    };

    /// <summary>A value as plain data: numbers, text, flags and arrays of them; a COM object as its kind.</summary>
    public static object? Plain(object? v, int depth) => v switch
    {
        null => null,
        string or bool or int or long or double or float => v,
        DispatchWrapper => null,
        double[] d => d.ToList(),
        Array a when depth < 2 => a.Cast<object?>().Select(x => Plain(x, depth + 1)).ToList(),
        _ when v.GetType().IsCOMObject => "<COM object>",
        _ => v.ToString(),
    };

    /// <summary>The last calls that failed, briefly, for a failed job's progress lines.</summary>
    public IEnumerable<string> FailedCalls(int most = 3) =>
        Entries.Where(e => e.TryGetValue("error", out var x) && x is not null)
               .TakeLast(most)
               .Select(e => $"{e["member"]} failed in {e["step"]}: {((Dictionary<string, object?>)e["error"]!)["message"]}");
}
