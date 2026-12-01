using System.Text.Json;
using System.Text.Json.Nodes;
using GearGenerator.Jobs;

namespace GearGenerator.Worker.Tests;

/// <summary>Review finding 7 (the version check reads the loaded GearGenerator.Jobs) and finding 4 (a failed result
/// carries its stopped step's calls within SW-Agent's inline limit).</summary>
public sealed class LibraryAndCompactTests
{
    [Fact]
    public void The_worker_and_the_loaded_jobs_library_are_one_build()
    {
        Assert.Null(GearEntry.LibraryMismatch());
        // The loaded assembly, read at run time, not the constant compiled into the worker.
        Assert.Equal(GearEntry.Version, typeof(GearJobs).Assembly.GetName().Version!.ToString(3));
    }

    [Theory]
    [InlineData("0.4.0", "0.4.1", "0.4.0", "gear-generator", "0.4.0", "assembly version 0.4.1")]
    [InlineData("0.4.0", "0.4.0", "0.5.0", "gear-generator", "0.4.0", "serves 0.5.0")]
    [InlineData("0.4.0", "0.4.0", "0.4.0", "gear-generator", "0.3.9", "built against GearGenerator.Jobs 0.3.9")]
    [InlineData("0.4.0", "0.4.0", "0.4.0", "other", "0.4.0", "names its library 'other'")]
    [InlineData("0.4.0", "0.4.0", null, "gear-generator", "0.4.0", "says no library version")]
    public void A_jobs_library_from_another_build_is_refused(string worker, string assembly, string? version, string name,
        string compiled, string said)
    {
        var mismatch = GearEntry.LibraryMismatch(worker, assembly, version, name, compiled);
        Assert.NotNull(mismatch);
        Assert.Contains(said, mismatch, StringComparison.Ordinal);
    }

    [Fact]
    public void A_jobs_library_of_this_build_is_admitted()
    {
        Assert.Null(GearEntry.LibraryMismatch("0.4.0", "0.4.0", "0.4.0", "gear-generator", "0.4.0"));
    }

    /// <summary>M0's largest step (the circular pattern, about 170 calls and 31 KB) as the stopped step of a failed
    /// result that carries everything else too: the result stays under the worker's 15,000-byte target, the step's
    /// last calls and the failed calls are carried, and the count of the rest says what was left out.</summary>
    [Fact]
    public void A_failed_result_carries_its_stopped_step_under_the_inline_limit()
    {
        var (build, read) = M0Logs.Entries("sw2026");
        var log = new CallLog();
        log.Entries.AddRange(build);
        var pattern = build.FindIndex(e => ((string)e["phase"]!).StartsWith("pattern", StringComparison.Ordinal));
        var end = build.FindIndex(pattern, e => !((string)e["phase"]!).StartsWith("pattern", StringComparison.Ordinal));
        var span = new StepSpan(log, "circular_pattern pattern", pattern, end);
        var trial = M0Logs.Trial("sw2026");
        var result = new JsonObject
        {
            ["schema"] = 1, ["job"] = "part.build", ["requestKey"] = "gj-test", ["ok"] = false,
            ["failures"] = new JsonArray(new JsonArray("pattern 'Teeth' of space_cut", "FeatureCircularPattern5 would not pattern Tooth Space.")),
            ["stoppedAt"] = "pattern 'Teeth' of space_cut",
            ["done"] = new JsonArray([.. Enumerable.Range(0, 120).Select(i => (JsonNode)$"global \"Global {i}\"")]),
            ["read"] = new JsonObject { ["equations"] = trial["equations"]?.DeepClone() },
            ["callLog"] = JsonSerializer.SerializeToNode(log.ToResult(withCompleteness: true)),
            ["readLog"] = JsonSerializer.SerializeToNode(new Dictionary<string, object?> { ["format"] = 1, ["entries"] = read }),
        };

        var compact = JsonNode.Parse(GearEntry.Compact(result, log, span, "pattern 'Teeth' of space_cut").GetRawText())!.AsObject();

        Assert.True(JsonSerializer.SerializeToUtf8Bytes(compact).Length <= GearEntry.FailureResultBytes);
        var step = compact["callLog"]!["stoppedStep"]!.AsObject();
        Assert.Equal("circular_pattern pattern", step["step"]!.GetValue<string>());
        Assert.Equal(pattern + 1, step["firstSeq"]!.GetValue<int>());
        Assert.Equal(end, step["lastSeq"]!.GetValue<int>());
        var carried = step["entries"]!.AsArray();
        Assert.NotEmpty(carried);
        Assert.Equal(end - pattern, carried.Count + step["entriesNotCarried"]!.GetValue<int>());
        // The last calls are the ones carried.
        Assert.Equal(Convert.ToInt64(build[end - 1]["seq"], System.Globalization.CultureInfo.InvariantCulture), carried[^1]!["seq"]!.GetValue<long>());
        Assert.Equal(3, compact["callLog"]!["failedCalls"]!.AsArray().Count);
        Assert.Equal("pattern 'Teeth' of space_cut", compact["stoppedAt"]!.GetValue<string>());
    }

    /// <summary>When nothing else fits, the last resort still names the stopped step and its failed calls.</summary>
    [Fact]
    public void The_last_resort_keeps_the_failed_calls()
    {
        var log = new CallLog();
        log.BeginStep("extrude B");
        log.Entry("invoke", "FeatureExtrusion3", [true, false]);
        log.Entries[^1]["result"] = null;
        log.Entries[^1]["error"] = null;
        var failures = new JsonArray([.. Enumerable.Range(0, 40).Select(i => (JsonNode)new JsonArray($"step {i}", new string('x', 600)))]);
        var result = new JsonObject
        {
            ["schema"] = 1, ["job"] = "part.build", ["ok"] = false, ["failures"] = failures, ["stoppedAt"] = "step 0",
        };
        var compact = JsonNode.Parse(GearEntry.Compact(result, log, log.Current(), "step 0").GetRawText())!.AsObject();
        Assert.Equal(40, compact["failuresCount"]!.GetValue<int>());
        Assert.Equal("extrude B", compact["callLog"]!["stoppedStep"]!["step"]!.GetValue<string>());
        Assert.Contains("FeatureExtrusion3", compact["callLog"]!["failedCalls"]![0]!.GetValue<string>(), StringComparison.Ordinal);
    }
}

/// <summary>The entry's plain data keeps a whole number whole (SW-Agent's walker writes a long as a long) and a
/// number with a fraction or exponent a double.</summary>
public sealed class PlainTests
{
    [Fact]
    public void Whole_numbers_stay_whole()
    {
        var plain = (Dictionary<string, object?>)GearEntry.Plain(JsonSerializer.SerializeToElement(new JsonObject
        {
            ["schema"] = 1, ["big"] = 9_007_199_254_740_993L, ["ms"] = 1.5, ["one"] = 1.0, ["tiny"] = 1e-7,
        }))!;
        Assert.IsType<long>(plain["schema"]);
        Assert.Equal(9_007_199_254_740_993L, plain["big"]);
        Assert.IsType<double>(plain["ms"]);
        // 1.0 is written "1" by System.Text.Json, so on the wire, and here, it is whole.
        Assert.IsType<long>(plain["one"]);
        Assert.IsType<double>(plain["tiny"]);
        var walked = Sdk.Walk(plain)!.AsObject();
        Assert.Equal(9_007_199_254_740_993L, walked["big"]!.GetValue<long>());
        Assert.Equal(1L, walked["schema"]!.GetValue<long>());
    }
}
