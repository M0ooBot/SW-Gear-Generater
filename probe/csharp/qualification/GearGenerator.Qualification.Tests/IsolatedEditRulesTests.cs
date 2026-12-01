using System.Globalization;
using System.Text.Json.Nodes;
using GearGenerator.Jobs;
using Xunit;

namespace GearGenerator.Qualification.Tests;

/// <summary>The probe's pure rules on the M1 fixtures' own jobs, with readings made in Readings.Take's shape.</summary>
public sealed class IsolatedEditRulesTests
{
    private static string FixtureFolder()
    {
        var given = Environment.GetEnvironmentVariable("GEAR_M1_FIXTURES");
        if (!string.IsNullOrEmpty(given))
            return given;
        for (var dir = new DirectoryInfo(AppContext.BaseDirectory); dir is not null; dir = dir.Parent)
        {
            var candidate = Path.Combine(dir.FullName, "tests", "fixtures", "jobs", "m1");
            if (File.Exists(Path.Combine(candidate, "index.json")))
                return candidate;
        }
        throw new InvalidOperationException("tests/fixtures/jobs/m1 was not found above the test executable; set GEAR_M1_FIXTURES.");
    }

    private static GearJob Job(string name) => GearJobs.Parse(File.ReadAllText(Path.Combine(FixtureFolder(), name + ".job.json")));

    /// <summary>A reading of the part as the job expects it built, in degrees: every global at its value.</summary>
    private static JsonObject Built(GearJob job, double volume = 1234.5)
    {
        var equations = new JsonArray();
        var globals = new JsonObject();
        foreach (var (name, value) in job.Expect.Degrees)
        {
            var global = job.Plan.Globals().Single(g => g.Name == name);
            equations.Add(new JsonArray(IsolatedEditRules.EquationText(name, global.Expression), value));
            globals[name] = value;
        }
        equations.Add(new JsonArray("\"D1@Blank\"= \"Width\"", 10.0));
        var sketches = new JsonObject();
        foreach (var close in job.Plan.Ops.OfType<CloseSketchOp>())
            sketches[close.Name] = IsolatedEditRules.FullyDefined;
        return new JsonObject
        {
            ["equations"] = equations,
            ["globals"] = globals,
            ["features"] = new JsonArray(new JsonArray("Origin", "OriginProfileFeature"), new JsonArray("Blank", "Extrusion")),
            ["featureStates"] = new JsonArray(new JsonArray("Blank", "Extrusion", 0, false)),
            ["featureErrors"] = new JsonArray(),
            ["rebuildStatus"] = 0,
            ["sketches"] = sketches,
            ["bodies"] = 1,
            ["volumeMm3"] = volume,
            ["saveFlag"] = true,
        };
    }

    /// <summary>The same part with the edit made: the edited row's text and value, a new volume.</summary>
    private static JsonObject Edited(JsonObject before, EditTarget target, double volume = 2345.6)
    {
        var after = before.DeepClone().AsObject();
        foreach (var row in after["equations"]!.AsArray())
        {
            if (IsolatedEditRules.NameOf(row![0]!.GetValue<string>()) == target.Global)
            {
                row[0] = IsolatedEditRules.EquationText(target.Global, target.To);
                row[1] = double.Parse(target.To, CultureInfo.InvariantCulture);
            }
        }
        after["volumeMm3"] = volume;
        return after;
    }

    [Theory]
    [InlineData("spur_involute", "25", "40")]
    [InlineData("spur_shifted", "14", "29")]
    [InlineData("ring_internal", "60", "75")]
    [InlineData("bevel", "20", "35")]
    [InlineData("crown", "40", "55")]
    public void The_edit_is_no_of_teeth_plus_fifteen_from_the_plans_own_text(string fixture, string from, string to)
    {
        var target = IsolatedEditRules.Target(Job(fixture).Plan);
        Assert.Equal(new EditTarget("No. of Teeth", from, to), target);
    }

    [Fact]
    public void A_plan_with_no_tooth_count_is_refused_before_anything_is_built()
    {
        var refused = Assert.Throws<IsolatedEditRefusedException>(() => IsolatedEditRules.Target(Job("layout_line_axis").Plan));
        Assert.Contains("nothing was built", refused.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void Only_a_new_empty_untitled_part_with_no_bound_target_is_fresh()
    {
        var fresh = new FreshDocument("Part7", "", 1, 0, 0, 0, 12, false, 0);
        Assert.Empty(IsolatedEditRules.FreshProblems(fresh));
        Assert.Single(IsolatedEditRules.FreshProblems(fresh with { Path = @"C:\work\gear.SLDPRT" }));
        Assert.Single(IsolatedEditRules.FreshProblems(fresh with { DocType = 2 }));
        Assert.Single(IsolatedEditRules.FreshProblems(fresh with { Equations = 1 }));
        Assert.Single(IsolatedEditRules.FreshProblems(fresh with { SolidBodies = 1 }));
        Assert.Single(IsolatedEditRules.FreshProblems(fresh with { Sketches = 1 }));
        Assert.Single(IsolatedEditRules.FreshProblems(fresh with { BoundTargets = 1 }));
        Assert.Single(IsolatedEditRules.FreshProblems(fresh with { Title = "" }));
    }

    [Theory]
    [InlineData("spur_involute")]
    [InlineData("helical")]
    [InlineData("bevel")]
    public void A_part_built_as_the_job_expects_passes_and_says_its_trig_units(string fixture)
    {
        var job = Job(fixture);
        var target = IsolatedEditRules.Target(job.Plan);
        var problems = IsolatedEditRules.BuiltProblems(Built(job), [], job, target, out var trig);
        Assert.Empty(problems);
        Assert.Equal("degrees", trig);
    }

    [Fact]
    public void A_built_part_that_is_off_in_any_reading_is_not_edited()
    {
        var job = Job("spur_involute");
        var target = IsolatedEditRules.Target(job.Plan);
        foreach (var damage in new Action<JsonObject>[]
                 {
                     r => r["bodies"] = 2,
                     r => r["volumeMm3"] = 0.0,
                     r => r["rebuildStatus"] = 2,
                     r => r["featureErrors"] = new JsonArray(new JsonArray("Blank", 7, false)),
                     r => r["sketches"]!.AsObject()[r["sketches"]!.AsObject().First().Key] = 2,
                     r => r["equations"]!.AsArray()[1]![1] = 999.0,
                     r => r.Remove("volumeMm3"),
                 })
        {
            var read = Built(job);
            damage(read);
            Assert.NotEmpty(IsolatedEditRules.BuiltProblems(read, [], job, target, out _));
        }
        var errors = new JsonObject { ["volumeMm3"] = "SolidWorks did not complete Volume." };
        var unread = Built(job);
        unread.Remove("volumeMm3");
        Assert.Contains(IsolatedEditRules.BuiltProblems(unread, errors, job, target, out _),
                        p => p.Contains("volumeMm3 did not read", StringComparison.Ordinal));
    }

    [Fact]
    public void An_edit_that_changed_only_the_global_and_the_geometry_passes()
    {
        var job = Job("spur_involute");
        var target = IsolatedEditRules.Target(job.Plan);
        var before = Built(job);
        Assert.Empty(IsolatedEditRules.EditedProblems(before, Edited(before, target), [], job.Plan, target, rebuilt: true));
    }

    [Fact]
    public void An_edit_is_refused_by_every_check_it_can_fail()
    {
        var job = Job("spur_involute");
        var target = IsolatedEditRules.Target(job.Plan);
        var before = Built(job);
        Assert.Contains(IsolatedEditRules.EditedProblems(before, Edited(before, target), [], job.Plan, target, rebuilt: false),
                        p => p.Contains("ForceRebuild3", StringComparison.Ordinal));
        Assert.Contains(IsolatedEditRules.EditedProblems(before, Edited(before, target, volume: 1234.5), [], job.Plan, target, true),
                        p => p.Contains("volume did not change", StringComparison.Ordinal));
        var unchanged = Edited(before, target);
        foreach (var row in unchanged["equations"]!.AsArray())
        {
            if (IsolatedEditRules.NameOf(row![0]!.GetValue<string>()) == target.Global)
                row[1] = 25.0;
        }
        Assert.Contains(IsolatedEditRules.EditedProblems(before, unchanged, [], job.Plan, target, true),
                        p => p.Contains("reads 25, not 40", StringComparison.Ordinal));
        var otherText = Edited(before, target);
        otherText["equations"]!.AsArray()[0]![0] = "\"Module\"= 2";
        Assert.Contains(IsolatedEditRules.EditedProblems(before, otherText, [], job.Plan, target, true),
                        p => p.Contains("equation 0 reads", StringComparison.Ordinal));
        var renamed = Edited(before, target);
        renamed["features"]!.AsArray()[1]![0] = "Blank2";
        Assert.Contains(IsolatedEditRules.EditedProblems(before, renamed, [], job.Plan, target, true),
                        p => p.Contains("features", StringComparison.Ordinal));
        var extra = Edited(before, target);
        extra["equations"]!.AsArray().Add(new JsonArray("\"X\"= 1", 1.0));
        Assert.Contains(IsolatedEditRules.EditedProblems(before, extra, [], job.Plan, target, true),
                        p => p.Contains("equations, where there were", StringComparison.Ordinal));
        var inError = Edited(before, target);
        inError["featureErrors"] = new JsonArray(new JsonArray("Blank", 7, false));
        Assert.NotEmpty(IsolatedEditRules.EditedProblems(before, inError, [], job.Plan, target, true));
    }

    /// <summary>The edit as SetGlobal records it for spur_involute's "No. of Teeth" at index 0 of 30.</summary>
    private static EditMade Made(EditTarget target, string? read = null, bool rebuilt = true, double? value = null)
    {
        var text = IsolatedEditRules.EquationText(target.Global, target.To);
        var calls = new List<EditCall>
        {
            new("put", "Equation", [0, text], null),
            new("get", "Equation", [0], read ?? text),
            new("call", "ForceRebuild3", [false], rebuilt),
            new("get", "Value", [0], value ?? 40.0),
        };
        var search = new List<EditCall> { new("call", "GetEquationMgr", [], "EquationMgr"), new("call", "GetCount", [], 30) };
        return new EditMade(30, 0, text, read ?? text, rebuilt, value ?? 40.0, search, calls);
    }

    [Fact]
    public void The_edit_calls_go_out_as_one_whole_line_with_each_call_and_what_it_returned()
    {
        var target = IsolatedEditRules.Target(Job("spur_involute").Plan);
        var record = IsolatedEditRules.EditCallsRecord("gj-m1e-spur-involute-b9e4bf192c43", "Part11", target, Made(target));
        var line = IsolatedEditRules.EditCallsLine(record);
        Assert.StartsWith(IsolatedEditRules.EditCallsPrefix, line, StringComparison.Ordinal);
        Assert.True(line.Length <= IsolatedEditRules.ProgressLineLimit, line);
        var parsed = JsonNode.Parse(line[IsolatedEditRules.EditCallsPrefix.Length..])!.AsObject();
        Assert.Equal("gj-m1e-spur-involute-b9e4bf192c43", parsed["requestKey"]!.GetValue<string>());
        Assert.Equal("Part11", parsed["title"]!.GetValue<string>());
        Assert.Equal(0, parsed["index"]!.GetValue<int>());
        Assert.Equal(30, parsed["count"]!.GetValue<int>());
        var calls = parsed["calls"]!.AsArray();
        Assert.Equal(["put Equation", "get Equation", "call ForceRebuild3", "get Value"],
                     calls.Select(c => c![0]!.GetValue<string>() + " " + c[1]!.GetValue<string>()).ToArray());
        Assert.Null(calls[0]![3]);                                   // a property put returns nothing
        Assert.Equal("\"No. of Teeth\"= 40", calls[0]![2]![1]!.GetValue<string>());
        Assert.False(calls[2]![2]![0]!.GetValue<bool>());
        Assert.True(calls[2]![3]!.GetValue<bool>());
        Assert.Equal(40.0, calls[3]![3]!.GetValue<double>());
        Assert.Empty(IsolatedEditRules.EditCallProblems(target, Made(target)));
    }

    [Fact]
    public void A_record_too_long_for_a_progress_line_says_so_and_is_never_cut()
    {
        var target = IsolatedEditRules.Target(Job("spur_involute").Plan);
        var record = IsolatedEditRules.EditCallsRecord(new string('k', 600), "Part11", target, Made(target));
        var line = IsolatedEditRules.EditCallsLine(record);
        var parsed = JsonNode.Parse(line[IsolatedEditRules.EditCallsPrefix.Length..])!.AsObject();
        Assert.Contains("over SW-Agent's 500-character progress line", parsed["notLogged"]!.GetValue<string>(), StringComparison.Ordinal);
        Assert.Null(parsed["calls"]);
    }

    [Fact]
    public void Edit_calls_that_returned_the_wrong_thing_are_problems()
    {
        var target = IsolatedEditRules.Target(Job("spur_involute").Plan);
        Assert.Contains(IsolatedEditRules.EditCallProblems(target, Made(target, read: "\"No. of Teeth\"= 25")),
                        p => p.Contains("after being set to", StringComparison.Ordinal));
        Assert.Contains(IsolatedEditRules.EditCallProblems(target, Made(target, rebuilt: false)),
                        p => p.Contains("ForceRebuild3(false) returned false", StringComparison.Ordinal));
        Assert.Contains(IsolatedEditRules.EditCallProblems(target, Made(target, value: 25.0)),
                        p => p.Contains("Value(0) reads 25 after the rebuild, not 40", StringComparison.Ordinal));
    }

    [Fact]
    public void Equation_texts_are_read_as_swcom_reads_them()
    {
        Assert.Equal("No. of Teeth", IsolatedEditRules.NameOf("\"No. of Teeth\" = 40"));
        Assert.Null(IsolatedEditRules.NameOf("sin ( 90 )"));
        Assert.Equal("\"No. of Teeth\"= 40", IsolatedEditRules.EquationText("No. of Teeth", "40"));
        Assert.True(IsolatedEditRules.SameIgnoringSpaces("\"No. of Teeth\" = 40", "\"No. of Teeth\"= 40"));
        Assert.True(IsolatedEditRules.Close(40.0000000001, 40, 1e-6));
        Assert.False(IsolatedEditRules.Close(40.001, 40, 1e-6));
    }
}
