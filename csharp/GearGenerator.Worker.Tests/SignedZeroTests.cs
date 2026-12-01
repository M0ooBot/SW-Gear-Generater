using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;
using SolidWorks.Interop.sldworks;
using GearGenerator.Jobs;

namespace GearGenerator.Worker.Tests;

/// <summary>
/// A double's -0.0 keeps its sign from the worker's result to what SW-Agent records. System.Text.Json writes -0.0 as the
/// bare <c>-0</c>, and the entry's <see cref="GearEntry.Plain"/> once read that as a whole number, so the long 0 reached
/// ctx.SetResult and SW-Agent's results file held <c>0</c> (the helical ArrayData rows of 2026-12-01). Each case goes
/// through SW-Agent's own ScriptContext.SetResult and QueryResultWalker, or its own inline failure check, from the SDK's
/// built SwAgent.Host. Python reads the same <c>-0</c> token back as -0.0 (tests/test_jobs_transport.py).
/// </summary>
public sealed class SignedZeroTests
{
    private static object? PlainOf(JsonNode node) => GearEntry.Plain(JsonSerializer.SerializeToElement(node));

    private static JsonNode? ThroughSetResult(object? value)
    {
        var app = FakeCom.Of<ISldWorks>("app", [], (member, _) => throw new InvalidOperationException(member));
        var job = new Sdk.Job();
        Sdk.Run(job, app, "{}", ctx => ctx.SetResult(value));
        Assert.True(job.Captured, "SW-Agent's ScriptContext captured no value");
        return job.Value;
    }

    private static void NegativeZero(object? value)
    {
        var d = Assert.IsType<double>(value);
        Assert.True(d == 0 && double.IsNegative(d), $"{d.ToString("R", System.Globalization.CultureInfo.InvariantCulture)} is not -0.0");
    }

    private static void NegativeZero(JsonNode? node)
    {
        var value = Assert.IsAssignableFrom<JsonValue>(node);
        Assert.True(value.TryGetValue<double>(out var d), $"{value.ToJsonString()} is not held as a double");
        Assert.True(d == 0 && double.IsNegative(d), $"{value.ToJsonString()} is not -0.0");
        Assert.Equal("-0", value.ToJsonString());
    }

    private static void WholeZero(JsonNode? node)
    {
        var value = Assert.IsAssignableFrom<JsonValue>(node);
        Assert.True(value.TryGetValue<long>(out var n) && n == 0, $"{value.ToJsonString()} is not the whole number 0");
        Assert.Equal("0", value.ToJsonString());
    }

    /// <summary>The premise, and the token: System.Text.Json writes a double's -0.0 as <c>-0</c>, so the element Plain
    /// reads cannot tell it from a whole number by its fraction; Plain hands it on as the double -0.0. Every other
    /// spelling of a negative zero is a double already; 0 stays the whole number 0, -1 stays whole, and a number with a
    /// fraction or exponent is a double as before.</summary>
    [Fact]
    public void Plain_reads_the_bare_negative_zero_as_a_double_and_every_whole_number_as_before()
    {
        var element = JsonSerializer.SerializeToElement(new JsonArray(-0.0, 0, 0L, -1, 25, 1.5));
        Assert.Equal("[-0,0,0,-1,25,1.5]", element.GetRawText());

        var plain = Assert.IsType<List<object?>>(GearEntry.Plain(element));

        NegativeZero(plain[0]);
        Assert.Equal(0L, Assert.IsType<long>(plain[1]));
        Assert.Equal(0L, Assert.IsType<long>(plain[2]));
        Assert.Equal(-1L, Assert.IsType<long>(plain[3]));
        Assert.Equal(25L, Assert.IsType<long>(plain[4]));
        Assert.Equal(1.5, Assert.IsType<double>(plain[5]));

        using var spelled = JsonDocument.Parse("[-0, -0.0, -0e0, -0E+2, 0, 0.0, 9007199254740993, -9223372036854775808, 1e2]");
        var read = Assert.IsType<List<object?>>(GearEntry.Plain(spelled.RootElement));
        foreach (var i in new[] { 0, 1, 2, 3 })
            NegativeZero(read[i]);
        Assert.Equal(0L, Assert.IsType<long>(read[4]));
        var positive = Assert.IsType<double>(read[5]);
        Assert.True(positive == 0 && !double.IsNegative(positive));
        Assert.Equal(9_007_199_254_740_993L, Assert.IsType<long>(read[6]));
        Assert.Equal(long.MinValue, Assert.IsType<long>(read[7]));
        Assert.Equal(100.0, Assert.IsType<double>(read[8]));
    }

    /// <summary>The walker's budget: -0 is now a double, which SW-Agent's walker prices at 24 against a whole number's
    /// 20, and the worker's count is the walker's own for both, so the success guard still counts what SW-Agent
    /// counts.</summary>
    [Fact]
    public void A_negative_zero_is_priced_as_the_walker_prices_a_double()
    {
        var negative = PlainOf(new JsonArray(-0.0));
        var whole = PlainOf(new JsonArray(0));
        Assert.Equal(Sdk.WalkerPrice(negative), GearEntry.WalkerCharacters(negative));
        Assert.Equal(Sdk.WalkerPrice(whole), GearEntry.WalkerCharacters(whole));
        Assert.Equal(4L, GearEntry.WalkerCharacters(negative) - GearEntry.WalkerCharacters(whole));

        var mixed = PlainOf(new JsonObject
        {
            ["z"] = -0.0, ["n"] = 0, ["rows"] = new JsonArray(1.0, 0.0, -0.0, -0.0015, -0.0),
            ["nested"] = new JsonObject { ["at"] = new JsonArray(-0.0, 0, -0.0) },
        });
        Assert.Equal(Sdk.WalkerPrice(mixed), GearEntry.WalkerCharacters(mixed));
    }

    /// <summary>What SW-Agent records: a value Plain made from -0 goes through SW-Agent's ScriptContext.SetResult and
    /// comes out the double -0.0, written <c>-0</c>; the whole number 0 comes out the whole number 0.</summary>
    [Fact]
    public void SwAgents_SetResult_keeps_the_sign_of_a_negative_zero_and_a_whole_zero_whole()
    {
        var value = PlainOf(new JsonObject { ["z"] = -0.0, ["n"] = 0, ["rows"] = new JsonArray(-0.0, 0, -0.0015) });

        var walked = ThroughSetResult(value)!.AsObject();

        NegativeZero(walked["z"]);
        WholeZero(walked["n"]);
        NegativeZero(walked["rows"]![0]);
        WholeZero(walked["rows"]![1]);
        Assert.Equal("""{"z":-0,"n":0,"rows":[-0,0,-0.0015]}""", walked.ToJsonString());
    }

    /// <summary>The path a real job takes: the interpreter's part.read result, decorated by the entry with a call log
    /// whose entry holds an ArrayData-like double[] as CallLog.Plain records it (1, 0, -0.0, -0.0015), made plain by
    /// the entry's own SuccessValue and walked by SW-Agent's SetResult. The -0.0 arrives signed. 1.0 and 0.0 arrive as
    /// the whole numbers 1 and 0: System.Text.Json wrote them without a fraction, and that is not recovered.</summary>
    [Fact]
    public void A_clean_jobs_call_log_keeps_a_negative_zero_through_the_entry_and_SwAgent()
    {
        var name = "spur_involute";
        var job = GearJobs.Parse(Fixtures.Text($"{name}.job.json").Replace("\"part.build\"", "\"part.read\"", StringComparison.Ordinal));
        var answers = Fixtures.Trace(name)["scenarios"]!.AsArray()[0]!["answers"]!.AsObject();
        var outcome = GearJobs.Run(job, new GearGenerator.Jobs.Tests.AnswerFake(answers, bindDocument: true), CancellationToken.None);
        Assert.True(outcome.Ok);
        var app = FakeCom.Of<ISldWorks>("app", [], (member, _) => throw new InvalidOperationException($"{member} reached SolidWorks."));
        var sw = new GearSolidWorks(app, null, new CallLog(), CancellationToken.None);
        var entry = sw.Calls.Entry("get", "ArrayData", []);
        entry["result"] = sw.Calls.Plain(new[] { 1.0, 0.0, -0.0, -0.0015 }, 0);
        var result = outcome.ToJson();
        GearEntry.Decorate(result, sw, Stopwatch.StartNew(), GearEntry.PartRead);

        var value = GearEntry.SuccessValue(result, out var cutNote);
        Assert.Null(cutNote);
        Assert.Equal(Sdk.WalkerPrice(value), GearEntry.WalkerCharacters(value));
        var walked = ThroughSetResult(value)!.AsObject();

        var rows = walked["callLog"]!["entries"]!.AsArray()[^1]!["result"]!.AsArray();
        Assert.Equal("[1,0,-0,-0.0015]", rows.ToJsonString());
        NegativeZero(rows[2]);
        WholeZero(rows[1]);
        // The rest of the result is what the entry made, sign for sign (SameJson counts a zero's sign).
        Assert.Null(SameJson.Difference(JsonNode.Parse(JsonSerializer.Serialize(result)), walked));
    }

    /// <summary>A failed job's result keeps a -0.0 too: Compact hands SW-Agent a JSON element, which writes it
    /// <c>-0</c>, and SW-Agent's own inline check keeps it as it is.</summary>
    [Fact]
    public void A_failed_jobs_result_keeps_a_negative_zero_through_SwAgents_inline_check()
    {
        var log = new CallLog();
        log.BeginStep("read");
        log.Entry("get", "ArrayData", []);
        var result = new JsonObject
        {
            ["schema"] = 1, ["job"] = "part.read", ["requestKey"] = "gj-signed", ["ok"] = false,
            ["failures"] = new JsonArray(new JsonArray("read volume", "GetMassProperties2 returned nothing.")),
            ["read"] = new JsonObject { ["axis"] = new JsonArray(-0.0, 0, 1.0) },
            ["readErrors"] = new JsonObject { ["volume"] = "GetMassProperties2 returned nothing." },
        };

        var element = GearEntry.Compact(result, log, log.Current(), "");
        var kept = Sdk.InlineFailure(element);

        Assert.NotNull(kept);
        var axis = JsonNode.Parse(kept.Value.GetRawText())!["read"]!["axis"]!.AsArray();
        Assert.Equal("[-0,0,1]", axis.ToJsonString());
        Assert.True(double.IsNegative(axis[0]!.GetValue<double>()));
    }
}
