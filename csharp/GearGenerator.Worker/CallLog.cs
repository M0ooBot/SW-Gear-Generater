// The call log (PLAN-MCP §2.7 guard 1): swcom.CallLog's format 1, as M0's probe/csharp/spur/10_log.csx kept it.
//
// An entry is seq, phase, op ("invoke" for a call or a property read, "put" for a property set, "kit" for what
// SW-Agent's Kit does in place of a Python call), member, args as plain values taken before the call, ms, result,
// error, and out for by-reference arguments as SolidWorks left them. A COM object is {"object": "com"}; a typed null
// that Python passes as a VARIANT is a plain null here. The member is the interop member's name as Python's late
// binding spells it (Equation, not get_Equation).
//
// Provenance: M0's 10_log.csx (Plain, Entry, Ms, Err, K, Brief, FailedCalls) at a499a81, moved into a type.

using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text.Json;

namespace GearGenerator.Worker;

/// <summary>One job's log of COM members reached, in swcom.CallLog's format 1.</summary>
internal sealed class CallLog
{
    private const int MaxDepth = 16;
    private static readonly CultureInfo Invariant = CultureInfo.InvariantCulture;

    /// <param name="name">The log's key in the result: <c>callLog</c> (the build's) or <c>readLog</c>.</param>
    public CallLog(string name = "callLog") => Name = name;

    /// <summary>The log's key in the result.</summary>
    public string Name { get; }

    public List<Dictionary<string, object?>> Entries { get; } = [];

    public List<string> Problems { get; } = [];

    /// <summary>The label each new entry is filed under: a step's (the member the interpreter called), or a scope's
    /// set for a stretch (SW-Agent's batch, the sketch settings put back), which is no step of its own.</summary>
    public string Phase { get; set; } = "";

    /// <summary>The step the log is in: its label and the index of its first entry.</summary>
    public string StepLabel { get; private set; } = "";

    public int StepStart { get; private set; }

    /// <summary>A new step: its calls are the entries from here to the next step.</summary>
    public void BeginStep(string label)
    {
        Phase = label;
        StepLabel = label;
        StepStart = Entries.Count;
    }

    /// <summary>The current step, from its first entry to the last made so far.</summary>
    public StepSpan Current() => new(this, StepLabel, StepStart, Entries.Count);

    /// <summary>A new entry, before the call: its arguments are taken as plain values now.</summary>
    public Dictionary<string, object?> Entry(string op, string member, object?[]? args)
    {
        var e = new Dictionary<string, object?>
        {
            ["seq"] = Entries.Count + 1,
            ["phase"] = Phase,
            ["op"] = op,
            ["member"] = member,
            ["args"] = Plain(args ?? [null], 0),
        };
        Entries.Add(e);
        return e;
    }

    /// <summary>What SW-Agent's Kit does where the Python build made a call of its own.</summary>
    public Dictionary<string, object?> Kit(string member, string note, params object?[] args)
    {
        var e = Entry("kit", member, args);
        e["note"] = note;
        return e;
    }

    public static double Ms(long started) => Math.Round(Stopwatch.GetElapsedTime(started).TotalMilliseconds, 3);

    public static Dictionary<string, object?> Error(Exception x)
    {
        var e = new Dictionary<string, object?> { ["type"] = x.GetType().Name, ["text"] = x.Message };
        if (x is ExternalException || x.HResult < 0)
            e["hresult"] = "0x" + unchecked((uint)x.HResult).ToString("X8", Invariant);
        return e;
    }

    /// <summary>A value as plain JSON data, decided by its type alone (swcom._plain).</summary>
    public object? Plain(object? v, int depth)
    {
        if (v is null or bool or string or int or short or long)
            return v;
        if (v is double d)
            return double.IsFinite(d) ? d : new Dictionary<string, object?> { ["float"] = d.ToString(Invariant) };
        if (Marshal.IsComObject(v))
            return new Dictionary<string, object?> { ["object"] = "com" };
        if (v is Array a)
        {
            if (depth >= MaxDepth)
            {
                const string cut = "a value nested deeper than 16 was cut";
                if (!Problems.Contains(cut))
                    Problems.Add(cut);
                return new Dictionary<string, object?> { ["cut"] = v.GetType().Name };
            }
            var list = new List<object?>();
            foreach (var item in a)
                list.Add(Plain(item, depth + 1));
            return list;
        }
        return new Dictionary<string, object?> { ["object"] = v.GetType().Name };
    }

    /// <summary>The log as the result carries it.</summary>
    public Dictionary<string, object?> ToResult(bool withCompleteness) => withCompleteness
        ? new Dictionary<string, object?>
        {
            ["format"] = 1,
            ["complete"] = Problems.Count == 0,
            ["problems"] = Problems,
            // Every COM member this library reaches is an entry (GearSolidWorks.Call, Invoke, Put, or Entry for a
            // by-reference call), so nothing is reached untraced.
            ["untracedReached"] = new List<object?>(),
            ["entries"] = Entries,
        }
        : new Dictionary<string, object?> { ["format"] = 1, ["entries"] = Entries };

    private static string Clip(string s, int most) => s.Length > most ? s[..(most - 1)] + "…" : s;

    /// <summary>One entry as one progress line: the member, its arguments, its error or what it gave back.</summary>
    public static string Brief(Dictionary<string, object?> e)
    {
        var args = Clip(JsonSerializer.Serialize(e["args"]), 100);
        string said;
        if (e.GetValueOrDefault("error") is Dictionary<string, object?> error)
            said = $"error {error["type"]}{(error.TryGetValue("hresult", out var h) ? " " + h : "")}: {Clip(error["text"] as string ?? "", 120)}";
        else if ((string?)e["op"] == "put")
            said = "set";
        else
            said = "gave " + Clip(JsonSerializer.Serialize(e.GetValueOrDefault("result")), 60);
        return $"CALL    #{e["seq"]} {e["member"]} {args} -> {said}";
    }

    /// <summary>
    /// For a job that fails: the last few calls of the step it stopped in (at most <paramref name="most"/>). The calls
    /// that raised are shown; if none did (SolidWorks gave nothing back, or the interpreter refused what came back),
    /// the step's last calls, leaving out what Where() reads only to word a sentence. Empty only for a step that made
    /// no call.
    /// </summary>
    public static List<string> FailedCalls(StepSpan? span, int most = 3)
    {
        if (span is null)
            return [];
        var step = span.Entries();
        var errored = step.Where(e => e.GetValueOrDefault("error") != null).ToList();
        string[] aside = ["ActiveDoc", "GetTitle", "SelectionManager", "GetSelectedObjectCount2"];
        var shown = errored.Count > 0 ? errored : step.Where(e => !aside.Contains((string?)e["member"])).ToList();
        if (shown.Count == 0)
            shown = step;
        return shown.Skip(Math.Max(0, shown.Count - most)).Select(Brief).ToList();
    }
}

/// <summary>A stretch of one log: a step's entries from <see cref="Start"/> (inclusive) to <see cref="End"/>.</summary>
internal sealed record StepSpan(CallLog Log, string Label, int Start, int End)
{
    public List<Dictionary<string, object?>> Entries()
    {
        var end = Math.Min(End, Log.Entries.Count);
        return Start >= end ? [] : Log.Entries.GetRange(Start, end - Start);
    }
}
