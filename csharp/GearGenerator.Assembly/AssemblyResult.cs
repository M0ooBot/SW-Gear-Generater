using System.Text.Json.Nodes;
using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>
/// One assembly job's result while it runs, and its wire form (PLAN-MCP §2.4): <c>swbuild.BuildResult</c>'s fields an
/// assembly uses, what was read, and what was created, in the keys <c>jobs/result.parse</c> reads. The C# reads and
/// the Python judges, except for the turn test, whose judgement must happen inside the change (§2.8).
/// </summary>
public sealed class AssemblyResult
{
    public AssemblyResult(string job, string requestKey)
    {
        Job = job;
        RequestKey = requestKey;
    }

    public string Job { get; }
    public string RequestKey { get; }
    public string Revision { get; set; } = "";
    public DocumentInfo? Document { get; set; }
    public List<string> Done { get; } = [];
    public List<(string What, string Why)> Failures { get; } = [];
    public string StoppedAt { get; set; } = "";
    public List<string> Features { get; } = [];
    public OrderedDictionary<string, string> Dimensions { get; } = new(StringComparer.Ordinal);

    /// <summary>handle -> the <c>Name2</c> the component kept (inserted or bound).</summary>
    public OrderedDictionary<string, string> Components { get; } = new(StringComparer.Ordinal);

    public List<MateStateReading> Mates { get; } = [];
    public List<string> MateProblems { get; } = [];
    public List<string> TurnedRound { get; } = [];
    public bool Rebuilt { get; set; }

    /// <summary>What was read for Python to judge: <c>frames</c>, <c>mateStatuses</c>, <c>constrained</c>,
    /// <c>occurrences</c>.</summary>
    public JsonObject Read { get; } = [];

    public List<string> CreatedComponents { get; } = [];
    public List<string> CreatedMates { get; } = [];
    public JsonObject? TurnTest { get; set; }

    /// <summary>The development bundle's test hooks, as asked and as applied; null for a job with none.</summary>
    public JsonObject? TestHooks { get; set; }

    public bool Ok => Failures.Count == 0;

    /// <summary>The first failure as one sentence, for SW-Agent's job-failure exception.</summary>
    public string FailureMessage => Failures.Count == 0 ? "" : $"{Failures[0].What}: {Failures[0].Why}";

    public void Fail(string what, string why)
    {
        Failures.Add((what, why));
        if (StoppedAt.Length == 0)
            StoppedAt = what;
    }

    /// <summary><c>BuildResult.log_lines</c>' shape: each step done, then each failure.</summary>
    public IReadOnlyList<string> LogLines() =>
        [.. Done.Select(d => "ok   " + d), .. Failures.Select(f => $"FAIL {f.What}: {f.Why}")];

    public JsonObject ToJson()
    {
        var document = new JsonObject
        {
            ["title"] = Document?.Title ?? "",
            ["path"] = Document?.Path ?? "",
            ["documentRef"] = "",
        };
        var result = new JsonObject
        {
            ["schema"] = Jobs.Findings.Schema,
            ["job"] = Job,
            ["requestKey"] = RequestKey,
            ["ok"] = Ok,
            ["library"] = new JsonObject { ["name"] = Jobs.Findings.LibraryName, ["version"] = Jobs.Findings.LibraryVersion },
            ["solidworks"] = new JsonObject { ["revision"] = Revision },
            ["document"] = document,
            ["kind"] = AssemblyFindings.AssemblyKind,
            ["recipe"] = "",
            ["trig"] = "",
            ["done"] = Strings(Done),
            ["failures"] = new JsonArray([.. Failures.Select(f => (JsonNode)new JsonArray(f.What, f.Why))]),
            ["stoppedAt"] = StoppedAt,
            ["features"] = Strings(Features),
            ["dimensions"] = Map(Dimensions),
            ["components"] = Map(Components),
            ["mates"] = new JsonArray([.. Mates.Select(m => (JsonNode)new JsonObject
            {
                ["name"] = m.Name, ["code"] = m.Code, ["warning"] = m.Warning, ["suppressed"] = m.Suppressed,
            })]),
            ["mateProblems"] = Strings(MateProblems),
            ["turnedRound"] = Strings(TurnedRound),
            ["checks"] = new JsonArray(),
            ["rebuilt"] = Rebuilt,
            ["read"] = Read.DeepClone(),
            ["created"] = new JsonObject
            {
                ["documents"] = Job == AssemblyFindings.JobAssemblyBuild && Document is not null
                    ? new JsonArray(Document.Title) : new JsonArray(),
                ["components"] = Strings(CreatedComponents),
                ["mates"] = Strings(CreatedMates),
                ["features"] = new JsonArray(),
            },
            ["left"] = Job == AssemblyFindings.JobAssemblyRead ? "" : "open, unsaved",
        };
        if (TurnTest is not null)
            result["turnTest"] = TurnTest.DeepClone();
        if (TestHooks is not null)
            result["testHooks"] = TestHooks.DeepClone();
        return result;
    }

    public static JsonObject FrameJson(Frame frame)
    {
        ArgumentNullException.ThrowIfNull(frame);
        return new JsonObject
        {
            ["rotation"] = new JsonArray([.. frame.Rotation.Select(v => (JsonNode)JsonValue.Create(v + 0.0))]),
            ["at"] = new JsonArray(frame.At.X + 0.0, frame.At.Y + 0.0, frame.At.Z + 0.0),
        };
    }

    private static JsonArray Strings(IEnumerable<string> items) => new([.. items.Select(s => (JsonNode)JsonValue.Create(s))]);

    private static JsonObject Map(OrderedDictionary<string, string> map)
    {
        var o = new JsonObject();
        foreach (var (k, v) in map)
            o[k] = v;
        return o;
    }
}
