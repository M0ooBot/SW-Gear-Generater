using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;
using SolidWorks.Interop.sldworks;
using GearGenerator.Jobs;

namespace GearGenerator.Worker.Tests;

/// <summary>
/// What a clean job hands to ctx.SetResult goes through SW-Agent's own ScriptContext.SetResult and QueryResultWalker
/// (the SDK's built SwAgent.Host) and comes out as the same data. The result is the interpreter's real one for each
/// fixture (GearJobs over the fixture's answers), decorated by the entry's own Decorate with M0's measured C# call
/// logs, then made plain by the entry's own SuccessValue: the functions PartBuildEntry.Run calls, in its order.
/// </summary>
public sealed class WalkerTests
{
    public static TheoryData<string, string> Scenarios() => Fixtures.Scenarios();

    private static JsonObject Decorated(JobOutcome outcome, string entry, string edition)
    {
        var calls = new List<string>();
        var app = FakeCom.Of<ISldWorks>("app", calls, (member, _) => throw new InvalidOperationException($"{member} reached SolidWorks."));
        var sw = new GearSolidWorks(app, null, new CallLog(), CancellationToken.None);
        var (build, read) = M0Logs.Entries(edition);
        sw.Calls.Entries.AddRange(build);
        sw.Reads.Entries.AddRange(read);
        var result = outcome.ToJson();
        GearEntry.Decorate(result, sw, Stopwatch.StartNew(), entry);
        Assert.Empty(calls);
        return result;
    }

    private static JsonNode? ThroughSwAgent(object? value)
    {
        var app = FakeCom.Of<ISldWorks>("app", [], (member, _) => throw new InvalidOperationException(member));
        var job = new Sdk.Job();
        Sdk.Run(job, app, "{}", ctx => ctx.SetResult(value));
        Assert.True(job.Captured, "SW-Agent's ScriptContext captured no value");
        return job.Value;
    }

    [Theory]
    [MemberData(nameof(Scenarios))]
    public void Every_fixture_build_result_passes_SwAgents_walker_unchanged(string name, string scenario)
    {
        var job = GearJobs.Parse(Fixtures.Text($"{name}.job.json"));
        var fake = new GearGenerator.Jobs.Tests.AnswerFake(Fixtures.Scenario(name, scenario)["answers"]!.AsObject());
        var outcome = GearJobs.Run(job, fake, CancellationToken.None);
        foreach (var edition in M0Logs.Editions)
        {
            var result = Decorated(outcome, GearEntry.PartBuild, edition);
            var value = GearEntry.SuccessValue(result, out var cutNote);
            Assert.Null(cutNote);
            var walked = ThroughSwAgent(value);
            var expected = JsonNode.Parse(JsonSerializer.Serialize(result));
            Assert.Null(SameJson.Difference(expected, walked));
        }
    }

    [Fact]
    public void A_part_read_result_passes_SwAgents_walker_unchanged()
    {
        var name = "spur_involute";
        var job = GearJobs.Parse(Fixtures.Text($"{name}.job.json").Replace("\"part.build\"", "\"part.read\"", StringComparison.Ordinal));
        var scenario = Fixtures.Trace(name)["scenarios"]!.AsArray()[0]!["answers"]!.AsObject();
        var outcome = GearJobs.Run(job, new GearGenerator.Jobs.Tests.AnswerFake(scenario, bindDocument: true), CancellationToken.None);
        var result = Decorated(outcome, GearEntry.PartRead, "sw2026");
        var walked = ThroughSwAgent(GearEntry.SuccessValue(result, out _));
        Assert.Null(SameJson.Difference(JsonNode.Parse(JsonSerializer.Serialize(result)), walked));
    }

    /// <summary>The walker is SW-Agent's strict one: the JSON DOM value M1's first Entries passed is refused, so the
    /// tests above prove something.</summary>
    [Fact]
    public void SwAgents_walker_refuses_a_JSON_DOM_value()
    {
        var x = Assert.ThrowsAny<Exception>(() => Sdk.Walk(JsonSerializer.SerializeToElement(new { ok = true })));
        Assert.Contains("JSON DOM", x.Message, StringComparison.Ordinal);
    }

    /// <summary>Review finding 7: a result past what SW-Agent takes is not refused and not cut silently. Its logs say
    /// they are incomplete, how many entries they had and why; the progress note says it for a person; and what is
    /// left passes the walker.</summary>
    [Fact]
    public void A_result_over_the_limit_carries_its_logs_as_counts_and_says_so()
    {
        var entry = new Dictionary<string, object?>
        {
            ["seq"] = 1, ["phase"] = "pattern", ["op"] = "invoke", ["member"] = "GetNextFeature",
            ["args"] = new List<object?>(), ["ms"] = 1.5, ["result"] = new string('x', 200), ["error"] = null,
        };
        var big = new List<Dictionary<string, object?>>();
        for (var i = 0; i < 18_000; i++)
            big.Add(new Dictionary<string, object?>(entry) { ["seq"] = i + 1 });
        var result = new JsonObject
        {
            ["schema"] = 1, ["job"] = "part.build", ["ok"] = true,
            ["callLog"] = JsonSerializer.SerializeToNode(new Dictionary<string, object?>
            {
                ["format"] = 1, ["complete"] = true, ["problems"] = new List<string>(),
                ["untracedReached"] = new List<object?>(), ["entries"] = big,
            }),
            ["readLog"] = JsonSerializer.SerializeToNode(new Dictionary<string, object?> { ["format"] = 1, ["entries"] = big.Take(4_000).ToList() }),
        };
        var whole = GearEntry.Plain(JsonSerializer.SerializeToElement(result));
        Assert.True(Sdk.IsSizeRefusal(Assert.ThrowsAny<Exception>(() => Sdk.Walk(whole))), "the test result is not over SW-Agent's limit");

        var value = GearEntry.SuccessValue(result, out var note);

        Assert.NotNull(note);
        Assert.StartsWith("CALL LOG NOT CARRIED", note, StringComparison.Ordinal);
        var walked = ThroughSwAgent(value)!.AsObject();
        var log = walked["callLog"]!.AsObject();
        Assert.False(log["complete"]!.GetValue<bool>());
        Assert.Equal(18_000L, log["entriesCount"]!.GetValue<long>());
        Assert.Empty(log["entries"]!.AsArray());
        Assert.Contains("not carried", log["cut"]!.GetValue<string>(), StringComparison.Ordinal);
        Assert.Contains(log["problems"]!.AsArray(), p => p!.GetValue<string>().Contains("as SW-Agent's walker counts them", StringComparison.Ordinal));
        Assert.Equal(4_000L, walked["readLog"]!["entriesCount"]!.GetValue<long>());
        Assert.False(walked["readLog"]!["complete"]!.GetValue<bool>());
    }

    /// <summary>The worker's limit sits under SW-Agent's own, read from SwAgent.Host; both are in the walker's
    /// characters (WalkerPriceTests).</summary>
    [Fact]
    public void The_success_margin_is_under_SwAgents_limit()
    {
        Assert.True(GearEntry.SuccessResultCharacters < Sdk.WalkerMaxCharacters,
            $"{GearEntry.SuccessResultCharacters} is not under SW-Agent's {Sdk.WalkerMaxCharacters}");
    }
}
