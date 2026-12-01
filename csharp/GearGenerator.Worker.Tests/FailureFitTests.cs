using System.Text.Json;
using System.Text.Json.Nodes;
using SolidWorks.Interop.sldworks;
using SwAgent.Extensions;

namespace GearGenerator.Worker.Tests;

/// <summary>
/// A failed or refused job's reason survives SW-Agent whatever the job's own text holds. SW-Agent keeps an entry's
/// failure result inline only within its 16,000-byte buffer (else <c>{truncated: true}</c>, and the result is gone),
/// and clips the exception message to its first 3,500 characters. A refusal quotes the job's text, of any length
/// (a requestKey, a kind), so either could have cut away the only reason. Each case here goes through the entry
/// itself, and what SW-Agent keeps is read by SW-Agent's own ExtensionExecutionException.Limit.
/// </summary>
public sealed class FailureFitTests
{
    // Characters the JSON writer escapes to six bytes each, a surrogate pair, and plain ones.
    private const string Hostile = "é中😀'\"<>&+`";

    private static string Long(int characters) =>
        string.Concat(Enumerable.Repeat(Hostile + "abc", characters / (Hostile.Length + 3) + 1))[..characters];

    private static (ExtensionJobFailedException Thrown, JsonObject Kept, List<string> Calls) RunEntry(string job)
    {
        var calls = new List<string>();
        var app = FakeCom.Of<ISldWorks>("app", calls, (member, _) => throw new InvalidOperationException($"{member} reached SolidWorks."));
        var record = new Sdk.Job();
        var thrown = Assert.Throws<ExtensionJobFailedException>(() =>
            Sdk.Run(record, app, job, ctx => new PartBuildEntry().Run(ctx)));
        Assert.False(record.Captured);
        Assert.True(JsonSerializer.SerializeToUtf8Bytes(thrown.Result).Length <= GearEntry.FailureResultBytes,
            $"the failure result is {JsonSerializer.SerializeToUtf8Bytes(thrown.Result).Length:N0} bytes");
        var kept = Sdk.InlineFailure(thrown.Result);
        Assert.NotNull(kept);
        var keptObject = JsonNode.Parse(kept.Value.GetRawText())!.AsObject();
        Assert.Null(keptObject["truncated"]);
        // SW-Agent clips the message to 3,500 characters keeping its start; the entry's is never that long.
        Assert.True(thrown.Message.Length <= GearEntry.FailureMessageCharacters, $"the message is {thrown.Message.Length:N0} characters");
        return (thrown, keptObject, calls);
    }

    private static string Text(JsonNode? node) => node!.GetValue<string>();

    /// <summary>The entry's own refusal (a job sent to the wrong entry) with a kind and a requestKey of 60,000
    /// characters each: the sentence names the entry and what it serves, in the message and in the result.</summary>
    [Fact]
    public void A_wrong_entry_refusal_keeps_its_reason_whatever_the_job_says()
    {
        var job = new JsonObject { ["job"] = Long(60_000), ["requestKey"] = Long(60_000) }.ToJsonString();

        var (thrown, kept, calls) = RunEntry(job);

        Assert.Empty(calls);
        Assert.EndsWith("which serves 'part.build' only.", thrown.Message, StringComparison.Ordinal);
        var failure = kept["failures"]!.AsArray()[0]!.AsArray();
        Assert.Equal("the job", Text(failure[0]));
        Assert.EndsWith("which serves 'part.build' only.", Text(failure[1]), StringComparison.Ordinal);
        Assert.Equal("", Text(kept["requestKey"]));
        Assert.Contains("60,000 characters", Text(kept["requestKeyNotCarried"]), StringComparison.Ordinal);
        Assert.Equal("part.build", Text(kept["job"]));
    }

    /// <summary>The interpreter's input refusal (JobReader's requestKey check, which quotes the key whole): the reason
    /// is the result's only failure and its <c>refused</c>. Both keep the sentence's start and end around a note of its
    /// length, and the message does too, so "A requestKey is 1 to 128 …" and "… is not." both reach the caller.</summary>
    [Fact]
    public void An_input_refusal_quoting_a_huge_key_keeps_its_reason()
    {
        var job = JsonNode.Parse(Fixtures.Text("spur_involute.job.json"))!.AsObject();
        job["requestKey"] = Long(20_000);

        var (thrown, kept, calls) = RunEntry(job.ToJsonString());

        Assert.Empty(calls);
        Assert.StartsWith("The gear job is refused and nothing is built: A requestKey is 1 to 128", thrown.Message, StringComparison.Ordinal);
        Assert.EndsWith("is not.", thrown.Message, StringComparison.Ordinal);
        Assert.Contains("characters, the middle cut", thrown.Message, StringComparison.Ordinal);
        var failures = kept["failures"]!.AsArray();
        Assert.Single(failures);
        foreach (var reason in new[] { Text(failures[0]![1]), Text(kept["refused"]) })
        {
            Assert.StartsWith("A requestKey is 1 to 128 ASCII letters", reason, StringComparison.Ordinal);
            Assert.EndsWith("is not.", reason, StringComparison.Ordinal);
        }
        Assert.Equal("the job", Text(kept["stoppedAt"]));
        Assert.Equal("", Text(kept["requestKey"]));
        Assert.False(kept["ok"]!.GetValue<bool>());
    }

    /// <summary>The smallest a last resort can be, against the worst a result can hold: forty failures and a stopped
    /// step whose labels and reasons are 20,000 escaped characters each, a hundred long checks, a long document title,
    /// and failed calls of long text. It fits; the stopped step's failure is listed (it is the thirty-first) with
    /// stoppedAt still naming it; each text keeps its start and end; and textsCut says how far texts were cut.</summary>
    [Fact]
    public void The_last_resort_fits_the_worst_a_result_can_hold_and_keeps_the_stopped_failure()
    {
        var log = new CallLog();
        log.BeginStep(Long(5_000));
        for (var i = 0; i < 5; i++)
        {
            log.Entry("invoke", "FeatureExtrusion3", [Long(5_000), i]);
            log.Entries[^1]["result"] = Long(5_000);
            log.Entries[^1]["error"] = Long(5_000);
        }
        var label = (int i) => $"step {i} " + Long(20_000);
        var failures = new JsonArray([.. Enumerable.Range(0, 40).Select(i => (JsonNode)new JsonArray(label(i), "because " + Long(20_000) + " ended."))]);
        var result = new JsonObject
        {
            ["schema"] = 1, ["job"] = "part.build", ["requestKey"] = "gj-worst", ["ok"] = false,
            ["document"] = new JsonObject { ["title"] = Long(20_000), ["path"] = Long(20_000), ["documentRef"] = "" },
            ["failures"] = failures, ["stoppedAt"] = label(30),
            ["checks"] = new JsonArray([.. Enumerable.Range(0, 100).Select(_ => (JsonNode)Long(5_000))]),
            ["left"] = "open, unsaved",
        };

        var element = GearEntry.Compact(result, log, log.Current(), label(30));

        Assert.True(JsonSerializer.SerializeToUtf8Bytes(element).Length <= GearEntry.FailureResultBytes,
            $"{JsonSerializer.SerializeToUtf8Bytes(element).Length:N0} bytes");
        var kept = JsonNode.Parse(Sdk.InlineFailure(element)!.Value.GetRawText())!.AsObject();
        Assert.Null(kept["truncated"]);
        Assert.Equal(40, kept["failuresCount"]!.GetValue<int>());
        Assert.Equal("gj-worst", Text(kept["requestKey"]));
        Assert.True(kept["textsCut"]!.GetValue<int>() >= 64);
        var stoppedAt = Text(kept["stoppedAt"]);
        var listed = kept["failures"]!.AsArray().Select(f => f!.AsArray()).ToList();
        Assert.Contains(listed, f => Text(f[0]) == stoppedAt);
        Assert.StartsWith("step 30 ", stoppedAt, StringComparison.Ordinal);
        Assert.All(listed, f => Assert.EndsWith(" ended.", Text(f[1]), StringComparison.Ordinal));
        Assert.All(listed, f => Assert.StartsWith("because ", Text(f[1]), StringComparison.Ordinal));
        Assert.NotEmpty(kept["callLog"]!["failedCalls"]!.AsArray());
        Assert.NotNull(kept["callLog"]!["stoppedStep"]);
        Assert.Equal("open, unsaved", Text(kept["left"]));
    }

    /// <summary>
    /// A part.read that failed with every reading's error 20,000 escaped characters long, run through the real
    /// PartReadEntry in SW-Agent's own job context: its result reaches the last resort, and the last resort carries the
    /// fields a read has and leaves out the ones it has not. A read result has no stoppedAt and no left
    /// (PartReadOutcome.ToJson); the last resort once wrote both as null, which Python's jobs.result.parse refuses
    /// ("stoppedAt is None, not text"), so the failure's reason would have been lost to a parse error.
    /// </summary>
    [Fact]
    public void A_failed_read_cut_to_the_last_resort_leaves_out_what_a_read_never_has()
    {
        var huge = Long(20_000);
        var calls = new List<string>();
        var doc = FakeCom.Of<ModelDoc2>("doc0", calls, (member, _) => member switch
        {
            "GetTitle" => "Gear 25.SLDPRT",
            "GetPathName" => @"C:\Gears\Gear 25.SLDPRT",
            "GetType" => 1,
            "GetNext" => null,
            _ => throw new NotSupportedException($"{member} failed: {huge} ended."),
        });
        var app = FakeCom.Of<ISldWorks>("app", calls, (member, _) => member switch
        {
            "RevisionNumber" => "34.0.0",
            "GetFirstDocument" => doc,
            _ => throw new NotSupportedException($"{member} failed: {huge} ended."),
        });
        var job = Fixtures.Text("spur_involute.job.json").Replace("\"part.build\"", "\"part.read\"", StringComparison.Ordinal);
        var targets = new Dictionary<string, object?> { ["targets"] = @"C:\Gears\Gear 25.SLDPRT" };

        Sdk.Job? record = null;
        var thrown = Assert.Throws<ExtensionJobFailedException>(() => Sdk.OnSta(() =>
        {
            record = Sdk.Context(app, job, parameters: targets);
            new PartReadEntry().Run(record.Context);
        }));

        Assert.False(record!.Captured);
        var bytes = JsonSerializer.SerializeToUtf8Bytes(thrown.Result).Length;
        Assert.True(bytes <= GearEntry.FailureResultBytes, $"the failure result is {bytes:N0} bytes");
        Assert.True(thrown.Message.Length <= GearEntry.FailureMessageCharacters);
        var inline = Sdk.InlineFailure(thrown.Result);
        Assert.NotNull(inline);
        var kept = JsonNode.Parse(inline.Value.GetRawText())!.AsObject();
        Assert.Null(kept["truncated"]);
        // The last resort, of a read: its failures counted, its document named.
        Assert.True(kept["failuresCount"]!.GetValue<int>() > 1);
        Assert.Equal("part.read", Text(kept["job"]));
        Assert.False(kept["ok"]!.GetValue<bool>());
        Assert.Equal("Gear 25.SLDPRT", Text(kept["document"]!["title"]));
        Assert.All(kept["failures"]!.AsArray(), f => Assert.StartsWith("read ", Text(f![0]), StringComparison.Ordinal));
        // What a read never has is left out, not written as null; nothing at the top is null.
        Assert.False(kept.ContainsKey("stoppedAt"), "a read result has no stoppedAt");
        Assert.False(kept.ContainsKey("left"), "a read result has no left");
        Assert.False(kept.ContainsKey("checks"), "a read result has no checks");
        Assert.All(kept, p => Assert.True(p.Value is not null, $"{p.Key} is null"));
        // The call log's fields are Compact's, carried as Compact made them.
        var log = kept["callLog"]!.AsObject();
        Assert.True(log.ContainsKey("complete") && log.ContainsKey("failedCalls") && log.ContainsKey("stoppedStep"));
    }

    /// <summary>The last resort carries a field the result had as it had it, and leaves out one it had not: a build
    /// result's stoppedAt and left are carried; a result with no document, refusal or checks gets none.</summary>
    [Fact]
    public void The_last_resort_carries_only_the_fields_the_result_had()
    {
        var log = new CallLog();
        log.BeginStep("extrude B");
        log.Entry("invoke", "FeatureExtrusion3", [true, false]);
        var failures = new JsonArray([.. Enumerable.Range(0, 40).Select(i => (JsonNode)new JsonArray($"step {i}", new string('x', 600)))]);
        var result = new JsonObject
        {
            ["schema"] = 1, ["job"] = "part.build", ["requestKey"] = "gj-carry", ["ok"] = false, ["failures"] = failures,
            ["stoppedAt"] = "step 0", ["left"] = "open, unsaved",
        };

        var kept = JsonNode.Parse(GearEntry.Compact(result, log, log.Current(), "step 0").GetRawText())!.AsObject();

        Assert.Equal(40, kept["failuresCount"]!.GetValue<int>());
        Assert.Equal("step 0", Text(kept["stoppedAt"]));
        Assert.Equal("open, unsaved", Text(kept["left"]));
        foreach (var absent in new[] { "document", "library", "refused", "checks", "requestKeyNotCarried" })
            Assert.False(kept.ContainsKey(absent), $"{absent} was not in the result and is in the last resort");
        Assert.All(kept, p => Assert.True(p.Value is not null, $"{p.Key} is null"));

        // A refusal's result, with no call log at all, keeps the call log's counts and adds no null in its place.
        var refused = new JsonObject
        {
            ["schema"] = 1, ["job"] = "part.build", ["requestKey"] = "gj-refused", ["ok"] = false, ["refused"] = "no",
            ["failures"] = new JsonArray([.. Enumerable.Range(0, 40).Select(i => (JsonNode)new JsonArray("the job", new string('y', 600)))]),
            ["stoppedAt"] = "the job", ["left"] = "nothing was made",
        };
        var fitted = JsonNode.Parse(GearEntry.Fit(refused).GetRawText())!.AsObject();
        Assert.Equal(40, fitted["failuresCount"]!.GetValue<int>());
        Assert.Equal("no", Text(fitted["refused"]));
        var refusedLog = fitted["callLog"]!.AsObject();
        Assert.Equal(["format", "entries", "cut"], refusedLog.Select(p => p.Key).ToArray());
    }

    /// <summary>A last resort that fits with its texts whole keeps them whole and says nothing was cut; the checks
    /// are carried when they fit.</summary>
    [Fact]
    public void A_last_resort_that_fits_whole_cuts_no_text()
    {
        var log = new CallLog();
        log.BeginStep("extrude B");
        log.Entry("invoke", "FeatureExtrusion3", [true, false]);
        var result = new JsonObject
        {
            ["schema"] = 1, ["job"] = "part.build", ["requestKey"] = "gj-whole", ["ok"] = false,
            ["failures"] = new JsonArray([.. Enumerable.Range(0, 40).Select(i => (JsonNode)new JsonArray($"step {i}", new string('x', 600)))]),
            ["stoppedAt"] = "step 0",
            ["checks"] = new JsonArray("sketch Blank Sketch is under-defined"),
            ["done"] = new JsonArray([.. Enumerable.Range(0, 3_000).Select(i => (JsonNode)$"step {i} done")]),
            ["dimensions"] = new JsonObject([.. Enumerable.Range(0, 2_000).Select(i => KeyValuePair.Create($"D{i}", (JsonNode?)$"D{i}@Sketch"))]),
        };

        var kept = JsonNode.Parse(GearEntry.Compact(result, log, log.Current(), "step 0").GetRawText())!.AsObject();

        Assert.Equal(40, kept["failuresCount"]!.GetValue<int>());
        Assert.Null(kept["textsCut"]);
        Assert.Equal(new string('x', 600), Text(kept["failures"]![0]![1]));
        Assert.Equal("sketch Blank Sketch is under-defined", Text(kept["checks"]![0]));
    }

    [Theory]
    [InlineData(10, 64)]
    [InlineData(5_000, 64)]
    [InlineData(5_000, 3_000)]
    public void Clip_keeps_start_and_end_and_says_how_long_the_text_was(int length, int most)
    {
        var text = Long(length);
        var clipped = GearEntry.Clip(text, most);
        if (length <= most)
        {
            Assert.Equal(text, clipped);
            return;
        }
        Assert.True(clipped.Length <= most, $"{clipped.Length} > {most}");
        Assert.Contains($"[... {length} characters, the middle cut ...]", clipped, StringComparison.Ordinal);
        var note = clipped.IndexOf(" [... ", StringComparison.Ordinal);
        Assert.StartsWith(clipped[..note], text, StringComparison.Ordinal);
        var after = clipped[(clipped.IndexOf("...] ", StringComparison.Ordinal) + 5)..];
        Assert.EndsWith(after, text, StringComparison.Ordinal);
        // No surrogate is left without its pair.
        for (var i = 0; i < clipped.Length; i++)
        {
            if (char.IsHighSurrogate(clipped[i]))
                Assert.True(i + 1 < clipped.Length && char.IsLowSurrogate(clipped[i + 1]));
            else if (char.IsLowSurrogate(clipped[i]))
                Assert.True(i > 0 && char.IsHighSurrogate(clipped[i - 1]));
        }
    }
}
