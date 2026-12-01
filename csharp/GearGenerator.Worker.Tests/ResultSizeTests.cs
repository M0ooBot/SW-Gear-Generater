using System.Text.Json;
using System.Text.Json.Nodes;
using GearGenerator.Jobs;

namespace GearGenerator.Worker.Tests;

/// <summary>
/// Review finding 7: how large is a clean job's result, for every fixture, against what SW-Agent takes (4,000,000 of
/// its walker's characters, and the worker's own limit, <see cref="GearEntry.SuccessResultCharacters"/>)? Every size
/// here is in the walker's characters (<see cref="GearEntry.WalkerCharacters"/>, which WalkerPriceTests hold to the
/// walker itself), never serialized length, which the walker's prices exceed by about 1.19 times on M0's logs.
/// <para>
/// Measured where it can be, projected where it cannot, and the projection held to the one measurement there is:
/// </para>
/// <list type="bullet">
/// <item>The interpreter's part of the result is measured exactly: GearJobs over each scenario's answers.</item>
/// <item>The call logs need SolidWorks. M0's C# logs (the same calls, on 2026 and 2024) give, per interface member,
/// the most calls a step made per top-level feature walked (a tree walk), the most it made without walking, and the
/// most characters per call. Each fixture's full trace (every interface call Python's build made) is then priced at
/// those maxima, with every walk taken over the largest tree the build can reach (every feature and sketch it makes,
/// none absorbed). Members M0 never ran (the special ops) are priced at the largest walk rate and call size seen, twice
/// over (a loft once per profile). The read-back is priced the same way from M0's. Then a quarter more.</item>
/// <item>The projection must cover M0's own measured logs for the spur, or the model is wrong and the test fails.</item>
/// </list>
/// The table is written to the test output.
/// </summary>
public sealed class ResultSizeTests
{
    private const double Margin = 1.25;

    private sealed record Rate(double PerFeature, int Flat, double CharsPerCall);

    // M0's describe-line labels, by their first word, to the interface member that made the step.
    private static readonly Dictionary<string, string> Members = new(StringComparer.Ordinal)
    {
        ["new"] = "new_part", ["trig"] = "detect_trig_units", ["batch"] = "set_rebuild_suppressed",
        ["global"] = "add_global_variable", ["link"] = "link_dimension", ["axis"] = "insert_axis",
        ["sketch"] = "open_sketch", ["close"] = "close_sketch", ["circle"] = "sketch_circle", ["arc"] = "sketch_arc",
        ["line"] = "sketch_line", ["point"] = "sketch_point", ["curve"] = "sketch_equation_curve",
        ["relate"] = "add_relation", ["dim"] = "dimension", ["extrude"] = "extrude", ["cut"] = "cut_extrude",
        ["pattern"] = "circular_pattern", ["prop"] = "set_custom_property", ["rebuild"] = "rebuild", ["verify"] = "verify",
    };

    // Interface calls that put something at the top of the tree (an upper bound: a sketch an extrusion absorbs counts).
    private static readonly HashSet<string> Makers = new(StringComparer.Ordinal)
    {
        "close_sketch", "insert_axis", "extrude", "cut_extrude", "circular_pattern", "ref_plane", "ref_plane_normal",
        "sweep_cut", "mirror_body", "revolve", "loft_cut", "line_axis",
    };

    private static readonly HashSet<string> Unmeasured = new(StringComparer.Ordinal)
    {
        "ref_plane", "ref_plane_normal", "sweep_cut", "mirror_body", "revolve", "loft_cut", "line_axis", "sketch_point",
    };

    /// <summary>What SW-Agent's walker charges for <paramref name="value"/> as the entry hands it over (plain data).</summary>
    private static long Chars(object? value) =>
        GearEntry.WalkerCharacters(GearEntry.Plain(JsonSerializer.SerializeToElement(value)))
        ?? throw new InvalidOperationException("SW-Agent's walker would refuse this value at any size.");

    /// <summary>What one call log entry adds to its log's list: its own price and the walker's 1 for a list item.</summary>
    private static long EntryChars(Dictionary<string, object?> entry) => Chars(entry) + 1;

    /// <summary>The longest run of a top-level tree walk in a step: FirstFeature, then GetNextFeature with the reads a
    /// walk makes between.</summary>
    private static int Walked(List<Dictionary<string, object?>> step)
    {
        int best = 0, run = 0;
        var walking = false;
        foreach (var member in step.Select(e => (string)e["member"]!))
        {
            if (member == "FirstFeature")
            {
                walking = true;
                run = 1;
            }
            else if (walking && member == "GetNextFeature")
            {
                run++;
            }
            else if (walking && member is not ("Name" or "GetTypeName2" or "GetFirstSubFeature" or "GetNextSubFeature"))
            {
                best = Math.Max(best, run);
                walking = false;
            }
        }
        return Math.Max(best, walking ? run : 0);
    }

    private static List<(string Label, List<Dictionary<string, object?>> Calls)> Steps(List<Dictionary<string, object?>> entries)
    {
        var steps = new List<(string, List<Dictionary<string, object?>>)>();
        foreach (var e in entries)
        {
            var label = (string)e["phase"]!;
            if (steps.Count == 0 || steps[^1].Item1 != label)
                steps.Add((label, []));
            steps[^1].Item2.Add(e);
        }
        return steps;
    }

    /// <summary>The rates M0 measured, the larger of the two editions', per interface member; relations kept apart
    /// as those that walk to find the origin and those that do not.</summary>
    private static (Dictionary<string, Rate> Rates, int StartTree) Measure()
    {
        var rates = new Dictionary<string, Rate>(StringComparer.Ordinal);
        var startTree = 0;
        foreach (var edition in M0Logs.Editions)
        {
            var (build, _) = M0Logs.Entries(edition);
            foreach (var (label, calls) in Steps(build))
            {
                var word = label.Split(' ', 2)[0];
                if (!Members.TryGetValue(word, out var member))
                    throw new InvalidOperationException($"M0's step {label} names no interface member this test knows.");
                var tree = Walked(calls);
                if (member == "insert_axis" && startTree == 0)
                    startTree = tree;
                if (member == "add_relation")
                    member = tree > 0 ? "add_relation origin" : "add_relation";
                var perFeature = tree > 0 ? (double)calls.Count / tree : 0;
                var flat = tree > 0 ? 0 : calls.Count;
                var perCall = (double)calls.Sum(EntryChars) / calls.Count;
                rates[member] = rates.TryGetValue(member, out var had)
                    ? new Rate(Math.Max(had.PerFeature, perFeature), Math.Max(had.Flat, flat), Math.Max(had.CharsPerCall, perCall))
                    : new Rate(perFeature, flat, perCall);
            }
        }
        return (rates, startTree);
    }

    /// <summary>The read-back's calls in M0, by its read step: (calls, characters, the tree it walked).</summary>
    private static Dictionary<string, (int Calls, long Chars)> ReadSteps(string edition)
    {
        var (_, read) = M0Logs.Entries(edition);
        return read.GroupBy(e => (string)e["phase"]!)
            .ToDictionary(g => g.Key, g => (g.Count(), g.Sum(EntryChars)), StringComparer.Ordinal);
    }

    private sealed record Projection(string Name, string Scenario, long Interpreter, long Build, long Read, long Total);

    private static Projection Project(string name, string scenario, Dictionary<string, Rate> rates, int startTree)
    {
        var trace = Fixtures.Scenario(name, scenario)["trace"]!.AsArray().Select(c => c!.AsObject()).ToList();
        var job = GearJobs.Parse(Fixtures.Text($"{name}.job.json"));
        var outcome = GearJobs.Run(job, new GearGenerator.Jobs.Tests.AnswerFake(Fixtures.Scenario(name, scenario)["answers"]!.AsObject()),
            CancellationToken.None);
        var interpreter = Chars(outcome.ToJson()) + 4_000;   // + the entry's own fields (library, timing …)

        var tree = startTree + trace.Count(c => Makers.Contains(c["call"]!.GetValue<string>()))
                   + trace.Count(c => c["call"]!.GetValue<string>() == "line_axis");
        var walkRate = rates.Values.Max(r => r.PerFeature);
        var flatMost = rates.Values.Max(r => r.Flat);
        var widest = rates.Values.Max(r => r.CharsPerCall);
        var equations = trace.Count(c => c["call"]!.GetValue<string>() is "add_global_variable" or "link_dimension") + 1;
        var sketches = Math.Max(1, trace.Count(c => c["call"]!.GetValue<string>() == "close_sketch"));

        double build = 0;
        foreach (var call in trace)
        {
            var member = call["call"]!.GetValue<string>();
            switch (member)
            {
                case "begin_build" or "end_build":
                    continue;
                case "equation_values" or "sketch_status":
                    continue;   // priced with the verify below
                case "add_relation":
                {
                    var refs = call["args"]!["refs"]!.AsArray().Select(r => r!.GetValue<string>());
                    var rate = refs.Any(r => r.Contains("origin", StringComparison.Ordinal)) ? rates["add_relation origin"] : rates["add_relation"];
                    build += (rate.PerFeature * tree + rate.Flat) * rate.CharsPerCall;
                    continue;
                }
            }
            if (Unmeasured.Contains(member) || !rates.TryGetValue(member, out var known))
            {
                var times = member == "loft_cut" ? call["args"]!["profiles"]!.AsArray().Count + 1 : 2;
                build += times * (walkRate * tree + flatMost) * widest;
                continue;
            }
            build += (known.PerFeature * tree + known.Flat) * known.CharsPerCall;
        }

        // The verify (equation_values and every sketch_status) and the read-back, scaled from M0's by tree, sketches
        // and equations (M0's spur: its own tree, three sketches, its own equations).
        var verify = rates["verify"];
        build += verify.PerFeature * tree * verify.CharsPerCall * Math.Max(1.0, sketches / 3.0)
                 + 3.0 * equations * verify.CharsPerCall;
        double read = 0;
        foreach (var edition in M0Logs.Editions)
        {
            var steps = ReadSteps(edition);
            var m0Equations = steps.TryGetValue("read equations", out var eq) ? Math.Max(1, (eq.Calls - 2) / 2) : 1;
            double total = 0;
            foreach (var (label, (calls, chars)) in steps)
            {
                var scale = label switch
                {
                    "read sketches" => (double)tree / startTree * sketches / 3.0,
                    "read features" or "read featureStates" => 1.5 * tree / startTree,
                    "read equations" or "read globals" => (double)equations / m0Equations,
                    _ => 1.0,
                };
                total += chars * Math.Max(1.0, scale);
            }
            read = Math.Max(read, total);
        }
        var buildChars = (long)(build * Margin);
        var readChars = (long)(read * Margin);
        return new Projection(name, scenario, interpreter, buildChars, readChars, interpreter + buildChars + readChars);
    }

    [Fact]
    public void Every_fixtures_clean_result_is_projected_under_what_SwAgent_takes()
    {
        var (rates, startTree) = Measure();
        Assert.True(startTree > 0, "M0's first tree walk was not found");
        var rows = new List<Projection>();
        foreach (var name in Fixtures.Names)
        {
            foreach (var scenario in Fixtures.Trace(name)["scenarios"]!.AsArray().Select(s => s!["name"]!.GetValue<string>()))
                rows.Add(Project(name, scenario, rates, startTree));
        }
        var output = TestContext.Current.TestOutputHelper;
        output?.WriteLine($"SW-Agent's limit {Sdk.WalkerMaxCharacters:N0}; the worker's margin {GearEntry.SuccessResultCharacters:N0}; start tree {startTree}");
        output?.WriteLine($"{"fixture",-22} {"scenario",-28} {"interpreter",12} {"build log",12} {"read log",12} {"total",12}");
        foreach (var r in rows.OrderByDescending(r => r.Total))
            output?.WriteLine($"{r.Name,-22} {r.Scenario,-28} {r.Interpreter,12:N0} {r.Build,12:N0} {r.Read,12:N0} {r.Total,12:N0}");

        Assert.NotEmpty(rows);
        Assert.All(rows, r => Assert.True(r.Total < GearEntry.SuccessResultCharacters,
            $"{r.Name}/{r.Scenario} is projected at {r.Total:N0} characters, over {GearEntry.SuccessResultCharacters:N0}."));
    }

    /// <summary>The model must cover the one real measurement: M0's spur, whose plan is the spur_involute fixture's.</summary>
    [Fact]
    public void The_projection_covers_M0s_measured_spur_logs()
    {
        var (rates, startTree) = Measure();
        var projected = Project("spur_involute", Fixtures.Trace("spur_involute")["scenarios"]!.AsArray()[0]!["name"]!.GetValue<string>(), rates, startTree);
        foreach (var edition in M0Logs.Editions)
        {
            var (build, read) = M0Logs.Entries(edition);
            var measuredBuild = Chars(build);
            var measuredRead = Chars(read);
            TestContext.Current.TestOutputHelper?.WriteLine(
                $"{edition}: measured build {measuredBuild:N0}, read {measuredRead:N0}; projected build {projected.Build:N0}, read {projected.Read:N0}");
            Assert.True(projected.Build >= measuredBuild, $"{edition}: the build log projected {projected.Build:N0} < measured {measuredBuild:N0}");
            Assert.True(projected.Read >= measuredRead, $"{edition}: the read log projected {projected.Read:N0} < measured {measuredRead:N0}");
        }
    }
}
