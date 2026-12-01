using System.Text.Json.Nodes;
using Xunit;

namespace GearGenerator.Jobs.Tests;

/// <summary>
/// PLAN-MCP §2.7 guard 2: <see cref="PartBuild"/> runs each fixture's job, as the file holds it, against a fake that
/// answers from the scenario's <c>answers</c> alone (<see cref="AnswerFake"/>), and must make the trace and the result
/// Python's <c>swbuild.build</c> made of the same job on the same answers. The expected trace is never fed to the fake:
/// it is only compared with what the interpreter did.
/// <para>
/// The trace is compared call for call (member, every argument by name, what came back, what was raised), with three
/// differences that are SW-Agent's by design and are each asserted, not ignored:
/// the dimension-dialog scope (<c>Kit.Prefs.With</c>, Python's <c>begin_build</c>) must wrap exactly the ops, between
/// <c>set_rebuild_suppressed(true)</c> and <c>(false)</c>; <c>rebuild</c> carries no kind (a part's rebuild has one
/// route, <c>swcom.rebuild_call</c>); and the read-back after <c>end_build</c> is the library's, not Python's build's.
/// </para>
/// </summary>
public sealed class PartBuildFixtureTests
{
    public static TheoryData<string, string> Scenarios() => Fixtures.Scenarios();

    private static (PartBuildOutcome Outcome, AnswerFake Fake) Run(string name, string scenario)
    {
        var job = JobReader.Read(Fixtures.Text($"{name}.job.json"));
        var fake = new AnswerFake(Fixtures.Scenario(name, scenario)["answers"]!.AsObject());
        var outcome = PartBuild.Run(job, fake, TestContext.Current.CancellationToken);
        return (outcome, fake);
    }

    /// <summary>The interpreter's calls up to <c>end_build</c>, the scope marks checked and taken out.</summary>
    private static List<Call> BuildCalls(AnswerFake fake)
    {
        var calls = fake.Calls;
        var end = calls.FindIndex(c => c.Name == "end_build");
        Assert.True(end >= 0, "end_build was never called");
        Assert.All(calls.Skip(end + 1), c => Assert.StartsWith(AnswerFake.ReadPrefix, c.Name, StringComparison.Ordinal));
        Assert.DoesNotContain(calls.Take(end + 1), c => c.Name.StartsWith(AnswerFake.ReadPrefix, StringComparison.Ordinal));

        var build = calls.Take(end + 1).ToList();
        var begin = build.FindIndex(c => c.Name == AnswerFake.ScopeBegin);
        var close = build.FindIndex(c => c.Name == AnswerFake.ScopeEnd);
        Assert.True(begin > 0 && close > begin, "the dimension-dialog scope did not open and close once");
        Assert.Equal(1, build.Count(c => c.Name == AnswerFake.ScopeBegin));
        Assert.Equal(1, build.Count(c => c.Name == AnswerFake.ScopeEnd));
        var on = build[begin - 1];
        var off = build[close + 1];
        Assert.Equal("set_rebuild_suppressed", on.Name);
        Assert.True(on.Args["suppressed"]!.GetValue<bool>());
        Assert.Equal("set_rebuild_suppressed", off.Name);
        Assert.False(off.Args["suppressed"]!.GetValue<bool>());
        build.RemoveAt(close);
        build.RemoveAt(begin);
        return build;
    }

    [Theory]
    [MemberData(nameof(Scenarios))]
    public void The_interpreter_makes_pythons_trace_from_the_answers_alone(string name, string scenario)
    {
        var (_, fake) = Run(name, scenario);
        var actual = BuildCalls(fake);
        var expected = Fixtures.Scenario(name, scenario)["trace"]!.AsArray();
        for (var i = 0; i < Math.Min(actual.Count, expected.Count); i++)
        {
            var e = expected[i]!.AsObject();
            var a = actual[i];
            var where = $"{name}/{scenario} call {i + 1}";
            Assert.True(e["call"]!.GetValue<string>() == a.Name,
                        $"{where}: Python called {e["call"]}, the interpreter {a.Name}");
            if (a.Name == "rebuild")
            {
                Assert.Empty(a.Args);                 // Python's carries the assembly kind, which a part ignores
            }
            else
            {
                JsonSame.Assert(e["args"], a.Args, $"{where} ({a.Name}) args");
            }
            if (e.TryGetPropertyValue("raised", out var raised))
            {
                Assert.True(a.RaisedType == raised!["type"]!.GetValue<string>() &&
                            a.RaisedMessage == raised["message"]!.GetValue<string>(),
                            $"{where}: expected {a.Name} to raise {raised.ToJsonString()}");
            }
            else
            {
                Assert.True(a.Returned, $"{where}: {a.Name} raised {a.RaisedMessage}");
                JsonSame.Assert(e["result"], a.Result, $"{where} ({a.Name}) result");
            }
        }
        Assert.Equal(expected.Count, actual.Count);
    }

    [Theory]
    [MemberData(nameof(Scenarios))]
    public void The_interpreter_makes_pythons_build_result(string name, string scenario)
    {
        var (outcome, _) = Run(name, scenario);
        var expected = Fixtures.Scenario(name, scenario)["result"]!.AsObject();
        var r = outcome.Result;
        var actual = new JsonObject
        {
            ["ok"] = r.Ok,
            ["kind"] = r.Kind,
            ["recipe"] = r.Recipe,
            ["document"] = r.Document,
            ["trig"] = r.Trig,
            ["done"] = new JsonArray([.. r.Done.Select(d => (JsonNode)d)]),
            ["failures"] = new JsonArray([.. r.Failures.Select(f => (JsonNode)new JsonArray(f.What, f.Why))]),
            ["stoppedAt"] = r.StoppedAt,
            ["features"] = new JsonArray([.. r.Features.Select(f => (JsonNode)f)]),
            ["dimensions"] = new JsonObject(r.Dimensions.Select(p => new KeyValuePair<string, JsonNode?>(p.Key, p.Value))),
            ["manual"] = new JsonArray([.. r.Manual.Select(m => (JsonNode)m)]),
            ["checks"] = new JsonArray([.. r.Checks.Select(c => (JsonNode)c)]),
            ["rebuilt"] = r.Rebuilt,
        };
        JsonSame.Assert(expected, actual, $"{name}/{scenario} result");
        Assert.True(outcome.Made);
        Assert.Equal("", r.Saved);
    }

    [Theory]
    [MemberData(nameof(Scenarios))]
    public void The_read_back_comes_after_the_build_and_reads_only(string name, string scenario)
    {
        var (outcome, fake) = Run(name, scenario);
        var after = fake.Calls.SkipWhile(c => c.Name != "end_build").Skip(1).Select(c => c.Name).ToList();
        string[] reads = ["equations", "equation_values", "features", "feature_states", "needs_rebuild",
                          "sketch_status", "solid_body_count", "volume_mm3", "has_unsaved_changes"];
        Assert.NotEmpty(after);
        Assert.All(after, n => Assert.Contains(n[AnswerFake.ReadPrefix.Length..], reads));
        Assert.NotNull(outcome.ReadBack);
    }

    [Fact]
    public void Every_fixture_and_both_trig_scenarios_are_run()
    {
        var all = Fixtures.Index["fixtures"]!.AsArray()
            .SelectMany(f => f!["scenarios"]!.AsArray().Select(s => (f["name"]!.GetValue<string>(), s!.GetValue<string>())))
            .ToList();
        Assert.Equal(all.Count, Fixtures.Scenarios().Count());
        Assert.Equal(10, Fixtures.Names.Count());
        foreach (var name in Fixtures.Names)
        {
            Assert.Contains((name, "degrees"), all);
            Assert.Contains((name, "radians"), all);
        }
        Assert.Contains(("spur_involute", "refused-step"), all);
        Assert.Contains(("bevel", "refused-loft"), all);
    }
}
