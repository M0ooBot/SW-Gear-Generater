using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;
using GearGenerator.Jobs;
using SolidWorks.Interop.sldworks;
using SwAgent.Extensions;

namespace GearGenerator.Worker.Tests;

/// <summary>
/// The worker's success guard counts what SW-Agent's QueryResultWalker counts (review of 2026-12-01: it measured
/// serialized length, which the walker's prices exceed by about 1.19 times on M0's logs, so a clean build between about
/// 3.36 M and 3.6 M serialized characters would have been refused by SW-Agent after the guard let it through).
/// <para>
/// The walker's own count is found from the walker alone (<see cref="Sdk.WalkerPrice"/>: the smallest MaxCharacters it
/// walks a value under), never from the worker's model, and the walker's verdict at its limit is read from the walker
/// with its default limits.
/// </para>
/// </summary>
public sealed class WalkerPriceTests
{
    private static long Price(object? value) =>
        GearEntry.WalkerCharacters(value) ?? throw new InvalidOperationException("the worker says the walker refuses this value");

    private static object? PlainOf(JsonNode node) => GearEntry.Plain(JsonSerializer.SerializeToElement(node));

    /// <summary>On M0's real C# call logs (both editions, both logs, and a whole decorated spur result) the worker's
    /// count is the walker's own, to the character.</summary>
    [Fact]
    public void The_worker_counts_M0s_logs_as_the_walker_does()
    {
        var output = TestContext.Current.TestOutputHelper;
        foreach (var edition in M0Logs.Editions)
        {
            var (build, read) = M0Logs.Entries(edition);
            foreach (var (name, log) in new[] { ("build", build), ("read", read) })
            {
                var value = log.Cast<object?>().ToList();
                var walker = Sdk.WalkerPrice(value);
                var worker = Price(value);
                var serialized = JsonSerializer.Serialize(value).Length;
                output?.WriteLine($"{edition} {name}: walker {walker:N0}, worker {worker:N0}, serialized {serialized:N0} ({(double)walker / serialized:F3}x)");
                Assert.Equal(walker, worker);
            }
        }
        var result = DecoratedSpur("sw2026");
        var plain = PlainOf(result);
        Assert.Equal(Sdk.WalkerPrice(plain), Price(plain));
    }

    /// <summary>Texts the JSON writer escapes (non-ASCII, a surrogate pair, quotes, angle brackets, control
    /// characters) cost their UTF-16 length plus 2 to the walker, as to the worker; and every scalar, the empty and
    /// nested containers, and keys of every kind are counted alike, whether made by Plain from JSON or directly.</summary>
    [Fact]
    public void Texts_numbers_and_nesting_are_counted_as_the_walker_does()
    {
        var odd = "é中😀'\"<>&+`\\\u0001\n\t\u2028" + new string('ä', 50);
        var value = new Dictionary<string, object?>
        {
            [""] = "",
            ["é中😀 key"] = odd,
            ["nothing"] = null,
            ["yes"] = true,
            ["no"] = false,
            ["whole"] = new List<object?> { 0L, -1L, long.MaxValue, long.MinValue, 7 },
            ["real"] = new List<object?> { 1.5, -0.0, 1e-300, double.MaxValue, double.Epsilon },
            ["empty list"] = new List<object?>(),
            ["empty object"] = new Dictionary<string, object?>(),
            ["nested"] = new List<object?>
            {
                new List<object?> { new List<object?> { odd, null }, new Dictionary<string, object?> { ["a"] = new List<object?>() } },
            },
        };
        Assert.Equal(Sdk.WalkerPrice(value), Price(value));

        var json = JsonSerializer.SerializeToNode(value)!;
        var plain = PlainOf(json);
        Assert.Equal(Sdk.WalkerPrice(plain), Price(plain));
        // The serialized length is not the walker's count, either way.
        Assert.NotEqual(JsonSerializer.Serialize(plain).Length, Sdk.WalkerPrice(plain));
    }

    /// <summary>Nesting: the walker takes 32 nested lists or objects and refuses 33; the worker says the same.</summary>
    [Theory]
    [InlineData(31)]
    [InlineData(32)]
    [InlineData(33)]
    public void Nesting_is_refused_where_the_walker_refuses_it(int levels)
    {
        object? value = 1L;
        for (var i = 0; i < levels; i++)
            value = i % 2 == 0 ? new List<object?> { value } : new Dictionary<string, object?> { ["k"] = value };
        var walkerTakes = true;
        try
        {
            Sdk.Walk(value);
        }
        catch (Exception x) when (x.GetType().Name == "QueryValueException")
        {
            walkerTakes = false;
            Assert.Contains("nested more than", x.Message, StringComparison.Ordinal);
        }
        Assert.Equal(levels <= GearEntry.WalkerMaxDepth, walkerTakes);
        Assert.Equal(walkerTakes, GearEntry.WalkerCharacters(value) is not null);
    }

    /// <summary>At SW-Agent's own limit, with its default limits: a value the worker counts at exactly 4,000,000 is
    /// taken by the walker, and one character more is refused. The value is mostly numbers, nulls and short texts,
    /// where the walker's count is far above the serialized length.</summary>
    [Fact]
    public void At_SwAgents_limit_the_walker_takes_what_the_worker_counts_as_fitting_and_no_more()
    {
        var limit = Sdk.WalkerMaxCharacters;
        Assert.Equal(4_000_000L, limit);
        var (atLimit, serialized) = ValueAt(limit);
        Assert.Equal(limit, Price(atLimit));
        Assert.True(serialized < limit * 0.9, $"the value is {serialized:N0} characters serialized; the case needs it well under the walker's count");
        Sdk.Walk(atLimit);   // taken

        var (over, _) = ValueAt(limit + 1);
        Assert.Equal(limit + 1, Price(over));
        var x = Assert.ThrowsAny<Exception>(() => Sdk.Walk(over));
        Assert.True(Sdk.IsSizeRefusal(x), x.Message);
    }

    /// <summary>The review's case: a clean result under the old guard's 3,600,000 serialized characters that the walker
    /// prices over 4,000,000. SW-Agent would refuse it whole; the guard now cuts it, says so, and the cut is taken by
    /// SW-Agent's own ScriptContext.SetResult.</summary>
    [Fact]
    public void A_result_the_walker_prices_over_its_limit_is_cut_though_its_JSON_is_short()
    {
        var result = CleanResult(entries: 0);
        var perEntry = Price(PlainOf(CleanResult(entries: 1))) - Price(PlainOf(result));
        var entries = (int)(4_050_000 / perEntry) + 1;
        result = CleanResult(entries);
        var whole = PlainOf(result);
        var serialized = JsonSerializer.Serialize(whole).Length;
        Assert.True(serialized < 3_600_000, $"{serialized:N0} serialized: the old guard would have cut it");
        Assert.True(Sdk.WalkerPrice(whole) > Sdk.WalkerMaxCharacters, "the walker does not price it over its limit");
        Assert.True(Sdk.IsSizeRefusal(Assert.ThrowsAny<Exception>(() => Sdk.Walk(whole))));

        var value = GearEntry.SuccessValue(result, out var note);

        Assert.NotNull(note);
        Assert.StartsWith("CALL LOG NOT CARRIED", note, StringComparison.Ordinal);
        var walked = ThroughSetResult(value)!.AsObject();
        Assert.False(walked["callLog"]!["complete"]!.GetValue<bool>());
        Assert.Equal(entries, walked["callLog"]!["entriesCount"]!.GetValue<long>());
        Assert.Contains("as SW-Agent's walker counts them", walked["callLog"]!["cut"]!.GetValue<string>(), StringComparison.Ordinal);
    }

    /// <summary>The worker's own guard at its boundary, with the walker's verdict on what it hands over: a result the
    /// walker prices at exactly <see cref="GearEntry.SuccessResultCharacters"/> is handed over whole (and the walker
    /// takes it, through SetResult); one character more is cut, and the cut is taken too.</summary>
    [Fact]
    public void The_guard_hands_over_whole_at_its_limit_and_cuts_one_character_past_it()
    {
        var limit = GearEntry.SuccessResultCharacters;
        foreach (var target in new[] { limit, limit + 1 })
        {
            var result = CleanResult(entries: 2_000);
            result["pad"] = "";
            var bare = Price(PlainOf(result));
            result["pad"] = new string('ü', checked((int)(target - bare)));
            var plain = PlainOf(result);
            Assert.Equal(target, Sdk.WalkerPrice(plain));

            var value = GearEntry.SuccessValue(result, out var note);

            var walked = ThroughSetResult(value)!.AsObject();
            if (target == limit)
            {
                Assert.Null(note);
                Assert.Null(SameJson.Difference(JsonNode.Parse(JsonSerializer.Serialize(result)), walked));
            }
            else
            {
                Assert.NotNull(note);
                Assert.Equal(2_000L, walked["callLog"]!["entriesCount"]!.GetValue<long>());
                Assert.True(Sdk.WalkerPrice(GearEntry.Plain(JsonSerializer.SerializeToElement(walked))) <= limit);
            }
        }
    }

    /// <summary>A clean result too large even without its call logs is not handed to SetResult (where the walker would
    /// refuse it and the change would fail with no result): the entry throws SW-Agent's job failure naming it, its
    /// message within SW-Agent's clip, and its result kept inline by SW-Agent's own check.</summary>
    [Fact]
    public void A_result_too_large_without_its_logs_is_a_failure_that_says_so()
    {
        var result = CleanResult(entries: 100);
        result["done"] = new JsonArray([.. Enumerable.Range(0, 120_000).Select(i => (JsonNode)$"global \"Global {i}\" set to {i}.5 mm")]);
        Assert.True(Price(PlainOf(result)) > GearEntry.SuccessResultCharacters);

        var x = Assert.Throws<ExtensionJobFailedException>(() => GearEntry.SuccessValue(result, out _));

        Assert.True(x.Message.Length <= GearEntry.FailureMessageCharacters);
        Assert.Contains("even with the call logs' entries left out", x.Message, StringComparison.Ordinal);
        Assert.True(JsonSerializer.SerializeToUtf8Bytes(x.Result).Length <= GearEntry.FailureResultBytes);
        var kept = Sdk.InlineFailure(x.Result);
        Assert.NotNull(kept);
        var failed = JsonNode.Parse(kept.Value.GetRawText())!.AsObject();
        Assert.Null(failed["truncated"]);
        Assert.False(failed["ok"]!.GetValue<bool>());
        Assert.Equal(GearEntry.ResultStep, failed["stoppedAt"]!.GetValue<string>());
        var last = failed["failures"]!.AsArray()[^1]!.AsArray();
        Assert.Equal(GearEntry.ResultStep, last[0]!.GetValue<string>());
        Assert.Contains("left open, unsaved", last[1]!.GetValue<string>(), StringComparison.Ordinal);
        Assert.Equal(120_000, failed["doneCount"]!.GetValue<int>());
    }

    /// <summary>A clean result shaped as the entry's: the interpreter's fields and a call log of
    /// <paramref name="entries"/> entries that are mostly numbers, nulls and short texts.</summary>
    private static JsonObject CleanResult(int entries)
    {
        var log = new JsonArray();
        for (var i = 0; i < entries; i++)
        {
            log.Add(new JsonObject
            {
                ["seq"] = i + 1, ["phase"] = "p", ["op"] = "get", ["member"] = "X",
                ["args"] = new JsonArray(1.5, 2, null, true, 0.25, 3, null), ["ms"] = 0.5, ["result"] = 3, ["error"] = null,
            });
        }
        return new JsonObject
        {
            ["schema"] = 1, ["job"] = "part.build", ["requestKey"] = "gj-walker", ["ok"] = true,
            ["failures"] = new JsonArray(), ["stoppedAt"] = "", ["left"] = "open, unsaved",
            ["done"] = new JsonArray("new part Part1"),
            ["callLog"] = new JsonObject
            {
                ["format"] = 1, ["complete"] = true, ["problems"] = new JsonArray(), ["untracedReached"] = new JsonArray(),
                ["entries"] = log,
            },
            ["readLog"] = new JsonObject { ["format"] = 1, ["entries"] = new JsonArray() },
        };
    }

    /// <summary>A value of numbers, nulls and short texts padded to exactly <paramref name="price"/> by the worker's
    /// count, and its serialized length.</summary>
    private static (object Value, long Serialized) ValueAt(long price)
    {
        var items = new List<object?>();
        for (var i = 0; i < 25_000; i++)
        {
            items.Add(new Dictionary<string, object?>
            {
                ["d"] = 1.5 + i, ["n"] = (long)i, ["z"] = null, ["b"] = true, ["s"] = "é", ["l"] = new List<object?> { 0.5, null },
            });
        }
        var value = new Dictionary<string, object?> { ["items"] = items, ["pad"] = "" };
        var bare = Price(value);
        value["pad"] = new string('x', checked((int)(price - bare)));
        return (value, JsonSerializer.Serialize(value).Length);
    }

    private static JsonObject DecoratedSpur(string edition)
    {
        var name = "spur_involute";
        var job = GearJobs.Parse(Fixtures.Text($"{name}.job.json"));
        var scenario = Fixtures.Trace(name)["scenarios"]!.AsArray()[0]!["name"]!.GetValue<string>();
        var outcome = GearJobs.Run(job, new GearGenerator.Jobs.Tests.AnswerFake(Fixtures.Scenario(name, scenario)["answers"]!.AsObject()),
            CancellationToken.None);
        var app = FakeCom.Of<ISldWorks>("app", [], (member, _) => throw new InvalidOperationException($"{member} reached SolidWorks."));
        var sw = new GearSolidWorks(app, null, new CallLog(), CancellationToken.None);
        var (build, read) = M0Logs.Entries(edition);
        sw.Calls.Entries.AddRange(build);
        sw.Reads.Entries.AddRange(read);
        var result = outcome.ToJson();
        GearEntry.Decorate(result, sw, Stopwatch.StartNew(), GearEntry.PartBuild);
        return result;
    }

    private static JsonNode? ThroughSetResult(object? value)
    {
        var app = FakeCom.Of<ISldWorks>("app", [], (member, _) => throw new InvalidOperationException(member));
        var job = new Sdk.Job();
        Sdk.Run(job, app, "{}", ctx => ctx.SetResult(value));
        Assert.True(job.Captured, "SW-Agent's ScriptContext captured no value");
        return job.Value;
    }
}
