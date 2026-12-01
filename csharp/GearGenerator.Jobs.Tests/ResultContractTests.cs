using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;
using Xunit;

namespace GearGenerator.Jobs.Tests;

/// <summary>
/// The result's wire, held from the C# side (PLAN-MCP §2.4): every outcome's <see cref="JobOutcome.ToJson"/> is one
/// Python's <c>jobs.result.parse</c> takes, <c>part.read</c> runs, and the reader refuses what Python's refuses.
/// <para>
/// The JSON itself is written to <c>tests/fixtures/jobs/m1-results/outcomes.json</c>: every fixture scenario as a
/// <c>part.build</c>, every fixture as a <c>part.read</c>, and the failures and refusals besides, each with what the
/// worker would do with it (set it, or throw it with <see cref="JobOutcome.FailureMessage"/>). This test holds the
/// file to what the library makes now; tests/test_jobs_result.py lands every entry through <c>jobs.result.land</c>
/// and holds each build's <c>BuildResult</c> to the trace fixture's, so the two languages meet on actual output, not
/// on a hand-written copy. Set <c>GEAR_WRITE_RESULTS=1</c> to write the file afresh after a deliberate change.
/// </para>
/// </summary>
public sealed class ResultContractTests
{
    public const int OutcomesFormat = 1;

    private static readonly JsonSerializerOptions Written = new()
    {
        WriteIndented = true,
        IndentSize = 1,
        NewLine = "\n",
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    private static CancellationToken Cancel => TestContext.Current.CancellationToken;

    public static TheoryData<string, string> Scenarios() => Fixtures.Scenarios();

    public static TheoryData<string> Names() => Fixtures.FixtureNames();

    private static JsonObject Answers(string name, string scenario) =>
        Fixtures.Scenario(name, scenario)["answers"]!.AsObject();

    private static GearJob BuildJob(string name) => JobReader.Read(Fixtures.Text($"{name}.job.json"));

    private static JsonObject JobNode(string name) => JsonNode.Parse(Fixtures.Text($"{name}.job.json"))!.AsObject();

    private static GearJob ReadJob(string name)
    {
        var node = JobNode(name);
        node["job"] = Findings.JobPartRead;
        return JobReader.Read(node.ToJsonString());
    }

    private static PartReadOutcome Read(string name, IEnumerable<string>? failing = null, string? revision = null) =>
        PartRead.Run(ReadJob(name), new AnswerFake(Answers(name, "degrees"), bindDocument: true, failing, revision),
                     Cancel);

    // -- the wire's rules -------------------------------------------------------------------------------------------

    /// <summary>What <c>jobs.result.parse</c> refuses, checked here so a break shows in C# first.</summary>
    private static void AssertWire(JobOutcome outcome, string where)
    {
        var json = outcome.ToJson();
        Assert.True(json["schema"]!.GetValue<int>() == Findings.Schema, $"{where}: schema");
        var ok = json["ok"]!.GetValue<bool>();
        Assert.True(ok == outcome.Ok, $"{where}: ok is {ok}, the outcome's {outcome.Ok}");
        var failures = json["failures"]!.AsArray();
        Assert.True(ok == (failures.Count == 0), $"{where}: ok is {ok} with {failures.Count} failure(s)");
        Assert.All(failures, f =>
        {
            var pair = f!.AsArray();
            Assert.Equal(2, pair.Count);
            Assert.All(pair, x => Assert.Equal(JsonValueKind.String, x!.GetValueKind()));
        });
        if (json.TryGetPropertyValue("stoppedAt", out var stopped) && stopped!.GetValue<string>().Length > 0)
        {
            Assert.True(failures.Count > 0, $"{where}: stopped at {stopped} with no failure");
        }
        if (json.TryGetPropertyValue("saved", out var saved))
        {
            Assert.Equal("", saved!.GetValue<string>());
        }
        if (json.TryGetPropertyValue("readErrors", out var errors))
        {
            Assert.True(errors is JsonObject, $"{where}: readErrors is {errors?.GetValueKind()}, not a map");
            Assert.All(errors!.AsObject(), e => Assert.Equal(JsonValueKind.String, e.Value!.GetValueKind()));
        }
        var library = json["library"]!.AsObject();
        Assert.Equal(Findings.LibraryName, library["name"]!.GetValue<string>());
        Assert.Equal(Findings.LibraryVersion, library["version"]!.GetValue<string>());
        Assert.Equal(Findings.LibraryForm, library["form"]!.GetValue<string>());
        Assert.True(ok == (outcome.FailureMessage.Length == 0), $"{where}: failure message against ok");
    }

    [Theory]
    [MemberData(nameof(Scenarios))]
    public void Every_build_outcome_is_one_python_takes(string name, string scenario)
    {
        var outcome = PartBuild.Run(BuildJob(name), new AnswerFake(Answers(name, scenario)), Cancel);
        AssertWire(outcome, $"{name}/{scenario}");
        Assert.True(outcome.ToJson()["readErrors"] is JsonObject);
    }

    [Fact]
    public void A_build_that_did_not_rebuild_names_the_rebuild_on_the_wire_and_keeps_pythons_result()
    {
        var outcome = PartBuild.Run(BuildJob("spur_involute"), new AnswerFake(Answers("spur_involute", "rebuild-false")),
                                    Cancel);
        Assert.True(outcome.Result.Ok);                // swbuild.BuildResult: no failures, not rebuilt
        Assert.False(outcome.Result.Rebuilt);
        Assert.Empty(outcome.Result.Failures);
        Assert.False(outcome.Ok);
        var failures = outcome.ToJson()["failures"]!.AsArray();
        Assert.Single(failures);
        Assert.Equal(Findings.RebuildFailureWhat, failures[0]![0]!.GetValue<string>());
        Assert.Equal(Findings.RebuildFailureWhy, failures[0]![1]!.GetValue<string>());
        Assert.Equal("", outcome.ToJson()["stoppedAt"]!.GetValue<string>());
    }

    [Fact]
    public void A_build_on_solidworks_older_than_2024_makes_nothing_and_says_so()
    {
        var outcome = PartBuild.Run(BuildJob("spur_involute"),
                                    new AnswerFake(Answers("spur_involute", "degrees"), revision: "31.5.0"), Cancel);
        AssertWire(outcome, "old build");
        Assert.False(outcome.Made);
        Assert.Equal("new part", outcome.Result.StoppedAt);
        Assert.Null(outcome.ReadBack);
        Assert.Equal("as the gate made it", outcome.ToJson()["left"]!.GetValue<string>());
    }

    // -- part.read --------------------------------------------------------------------------------------------------

    [Theory]
    [MemberData(nameof(Names))]
    public void A_part_read_reads_every_reading_and_only_reads(string name)
    {
        var fake = new AnswerFake(Answers(name, "degrees"), bindDocument: true);
        var outcome = PartRead.Run(ReadJob(name), fake, Cancel);
        AssertWire(outcome, $"read {name}");
        Assert.True(outcome.Ok, outcome.FailureMessage);
        Assert.Equal(Readings.Keys, outcome.ReadBack.Read.Select(p => p.Key));
        Assert.Empty(outcome.ReadBack.Errors);
        Assert.Equal(Answers(name, "degrees")["document"]!["title"]!.GetValue<string>(), outcome.Document!.Title);
        string[] reads = ["begin_build", "use_document", "end_build", "equations", "equation_values", "features",
                          "feature_states", "needs_rebuild", "sketch_status", "solid_body_count", "volume_mm3",
                          "has_unsaved_changes"];
        Assert.All(fake.Calls, c => Assert.Contains(c.Name[AnswerFake.ReadPrefix.Length..], reads));
        Assert.All(fake.Calls, c => Assert.StartsWith(AnswerFake.ReadPrefix, c.Name, StringComparison.Ordinal));
        var globals = outcome.ReadBack.Read["globals"]!.AsObject();
        Assert.Equal(ReadJob(name).Plan.Globals().Select(g => g.Name), globals.Select(p => p.Key));
    }

    [Fact]
    public void A_reading_that_fails_fails_the_read_and_is_named_as_a_failure()
    {
        var outcome = Read("spur_involute", failing: ["volume_mm3"]);
        AssertWire(outcome, "read with a failed volume");
        Assert.False(outcome.Ok);
        var json = outcome.ToJson();
        Assert.Equal("The fake would not read volume_mm3.", json["readErrors"]!["volumeMm3"]!.GetValue<string>());
        var failure = Assert.Single(json["failures"]!.AsArray());
        Assert.Equal(Findings.ReadFailurePrefix + "volumeMm3", failure![0]!.GetValue<string>());
        Assert.Equal("The fake would not read volume_mm3.", failure[1]!.GetValue<string>());
        Assert.Contains("volumeMm3", outcome.FailureMessage, StringComparison.Ordinal);
    }

    [Fact]
    public void A_part_read_needs_solidworks_2024()
    {
        var outcome = Read("spur_involute", revision: "31.5.0");
        AssertWire(outcome, "old read");
        Assert.False(outcome.Ok);
        Assert.Equal("the revision", outcome.Failures[0].What);
        Assert.Contains("SolidWorks 2024 or newer", outcome.Failures[0].Why, StringComparison.Ordinal);
    }

    // -- the reader refuses what Python refuses -----------------------------------------------------------------------

    private static string Refusal(string text) => Assert.Throws<JobRefusedException>(() => JobReader.Read(text)).Message;

    [Fact]
    public void A_value_tolerance_looser_than_swbuilds_is_refused()
    {
        var node = JobNode("spur_involute");
        node["expect"]!["valueTolerance"] = 1e300;
        Assert.Contains("looser than the 1e-06", Refusal(node.ToJsonString()), StringComparison.Ordinal);
        node["expect"]!["valueTolerance"] = 1e-7;
        Assert.Equal(1e-7, JobReader.Read(node.ToJsonString()).Expect.ValueTolerance);
        node["expect"]!["valueTolerance"] = Findings.ValueTolerance;
        Assert.Equal(Findings.ValueTolerance, JobReader.Read(node.ToJsonString()).Expect.ValueTolerance);
    }

    [Fact]
    public void A_key_named_twice_in_the_expected_globals_is_refused_by_the_reader_and_by_from_data()
    {
        var text = Fixtures.Text("spur_involute.job.json");
        var first = JobNode("spur_involute")["expect"]!["globals"]!["degrees"]!.AsObject().First().Key;
        var marker = "\"degrees\": {";
        Assert.Contains(marker, text, StringComparison.Ordinal);
        var twice = text.Replace(marker, marker + $"\"{first}\": 1.0, ", StringComparison.Ordinal);
        var sentence = $"The key '{first}' appears twice in one object.";
        Assert.Equal(sentence, Refusal(twice));
        using var document = JsonDocument.Parse(twice);
        Assert.Equal(sentence,
                     Assert.Throws<JobRefusedException>(() => JobReader.FromData(document.RootElement)).Message);
    }

    [Fact]
    public void A_key_named_twice_anywhere_is_refused_innermost_first_as_pythons_hook_does()
    {
        var text = Fixtures.Text("spur_involute.job.json");
        var twice = text.Replace("\"schema\": 1,", "\"schema\": 1, \"schema\": 1,", StringComparison.Ordinal)
                        .Replace("\"op\": \"NewPart\",", "\"op\": \"NewPart\", \"op\": \"NewPart\",",
                                 StringComparison.Ordinal);
        Assert.Equal("The key 'op' appears twice in one object.", Refusal(twice));
    }

    private static (JsonObject Job, JsonArray Ops, int Global) WithOps(string name)
    {
        var node = JobNode(name);
        var ops = node["plan"]!["ops"]!.AsArray();
        var global = ops.Select((o, i) => (o, i)).First(p => p.o!["op"]!.GetValue<string>() == "AddGlobal").i;
        return (node, ops, global);
    }

    [Fact]
    public void A_global_added_twice_is_refused()
    {
        var (node, ops, at) = WithOps("spur_involute");
        ops.Insert(at + 1, ops[at]!.DeepClone());
        var name = ops[at]!["name"]!.GetValue<string>();
        Assert.Contains($"\"{name}\" is added twice.", Refusal(node.ToJsonString()), StringComparison.Ordinal);
    }

    [Fact]
    public void A_global_added_after_a_sketch_is_refused()
    {
        var (node, ops, at) = WithOps("spur_involute");
        var sketch = ops.Select((o, i) => (o, i)).First(p => p.o!["op"]!.GetValue<string>() == "OpenSketch").i;
        var late = ops[at]!.DeepClone().AsObject();
        late["name"] = "Late";
        ops.Insert(sketch + 1, late);
        Assert.Contains("\"Late\" is added after a sketch has been started.", Refusal(node.ToJsonString()),
                        StringComparison.Ordinal);
    }

    [Fact]
    public void A_global_with_no_name_is_refused()
    {
        var (node, ops, at) = WithOps("spur_involute");
        ops[at]!["name"] = " ";
        Assert.Contains($"Step {at} adds a global with no name.", Refusal(node.ToJsonString()),
                        StringComparison.Ordinal);
    }

    [Theory]
    [InlineData("0.3.0", true)]
    [InlineData("0.4.0", true)]
    [InlineData("0.4.1", false)]
    [InlineData("1.0.0", false)]
    [InlineData("0.4", false)]
    [InlineData("0.4.0.0", false)]
    public void A_job_asks_for_a_library_no_newer_than_this_one(string minimum, bool taken)
    {
        var node = JobNode("spur_involute");
        node["library"]!["minVersion"] = minimum;
        if (taken)
        {
            Assert.Equal("part.build", JobReader.Read(node.ToJsonString()).Job);
        }
        else
        {
            Assert.Equal($"This job requires library version '{minimum}'. The installed version is " +
                         $"{Findings.LibraryVersion}.", Refusal(node.ToJsonString()));
        }
    }

    // -- the outcomes Python lands --------------------------------------------------------------------------------------

    private static JsonObject Entry(string name, string job, string requestKey, JobOutcome outcome) => new()
    {
        ["name"] = name,
        ["sent"] = new JsonObject { ["job"] = job, ["requestKey"] = requestKey },
        ["ok"] = outcome.Ok,
        ["failureMessage"] = outcome.FailureMessage,
        ["logLines"] = new JsonArray([.. outcome.LogLines().Select(l => (JsonNode)l)]),
        ["result"] = outcome.ToJson(),
    };

    /// <summary>Every outcome the file holds, made now.</summary>
    private static JsonObject Outcomes()
    {
        var entries = new JsonArray();
        foreach (var name in Fixtures.Names)
        {
            var job = BuildJob(name);
            foreach (var scenario in Fixtures.Index["fixtures"]!.AsArray()
                         .Single(f => f!["name"]!.GetValue<string>() == name)!["scenarios"]!.AsArray()
                         .Select(s => s!.GetValue<string>()))
            {
                var outcome = PartBuild.Run(job, new AnswerFake(Answers(name, scenario)), Cancel);
                entries.Add(Entry($"build/{name}/{scenario}", job.Job, job.RequestKey, outcome));
            }
        }
        foreach (var name in Fixtures.Names)
        {
            var job = ReadJob(name);
            entries.Add(Entry($"read/{name}", job.Job, job.RequestKey, Read(name)));
        }
        var spur = BuildJob("spur_involute");
        entries.Add(Entry("build/spur_involute/older-solidworks", spur.Job, spur.RequestKey,
                          PartBuild.Run(spur, new AnswerFake(Answers("spur_involute", "degrees"), revision: "31.5.0"),
                                        Cancel)));
        var read = ReadJob("spur_involute");
        entries.Add(Entry("read/spur_involute/volume-unread", read.Job, read.RequestKey,
                          Read("spur_involute", failing: ["volume_mm3"])));
        entries.Add(Entry("read/spur_involute/older-solidworks", read.Job, read.RequestKey,
                          Read("spur_involute", revision: "31.5.0")));

        var loose = JobNode("spur_involute");
        loose["expect"]!["valueTolerance"] = 1e300;
        entries.Add(Entry("refused/loose-tolerance", spur.Job, spur.RequestKey,
                          GearJobs.Run(loose.ToJsonString(), new AnswerFake(Answers("spur_involute", "degrees")),
                                       Cancel)));
        var later = JobNode("spur_involute");
        later["job"] = "assembly.edit";
        entries.Add(Entry("refused/later-job", "assembly.edit", spur.RequestKey,
                          GearJobs.Run(later.ToJsonString(), new AnswerFake(Answers("spur_involute", "degrees")),
                                       Cancel)));
        entries.Add(Entry("refused/not-json", spur.Job, spur.RequestKey,
                          GearJobs.Run("{\"job\": ", new AnswerFake(Answers("spur_involute", "degrees")), Cancel)));
        return new JsonObject
        {
            ["format"] = OutcomesFormat,
            ["about"] = "Written by csharp/GearGenerator.Jobs.Tests/ResultContractTests.cs (GEAR_WRITE_RESULTS=1) " +
                        "from tests/fixtures/jobs/m1; landed by tests/test_jobs_result.py. Each entry is a job sent, " +
                        "and the result the library's worker sets (ok) or throws with failureMessage (not ok).",
            ["library"] = new JsonObject { ["name"] = Findings.LibraryName, ["version"] = Findings.LibraryVersion },
            ["outcomes"] = entries,
        };
    }

    private static string OutcomesPath =>
        Path.GetFullPath(Path.Combine(Fixtures.Directory, "..", "m1-results", "outcomes.json"));

    [Fact]
    public void The_outcomes_file_is_what_the_library_makes_now()
    {
        var made = Outcomes();
        foreach (var entry in made["outcomes"]!.AsArray())
        {
            var result = entry!["result"]!.AsObject();
            Assert.True(entry["ok"]!.GetValue<bool>() == result["ok"]!.GetValue<bool>());
        }
        if (Environment.GetEnvironmentVariable("GEAR_WRITE_RESULTS") == "1")
        {
            Directory.CreateDirectory(Path.GetDirectoryName(OutcomesPath)!);
            File.WriteAllText(OutcomesPath, made.ToJsonString(Written) + "\n", new System.Text.UTF8Encoding(false));
        }
        Assert.True(File.Exists(OutcomesPath), $"{OutcomesPath} is missing; run with GEAR_WRITE_RESULTS=1 to write it.");
        var held = JsonNode.Parse(File.ReadAllText(OutcomesPath));
        JsonSame.Assert(held, JsonNode.Parse(made.ToJsonString(Written)), "outcomes.json");
    }
}
