using System.Text.Json;
using System.Text.Json.Nodes;
using GearGenerator.Jobs;
using Xunit;

namespace GearGenerator.Assembly.Tests;

/// <summary>The M4 fixtures make_m4_fixtures.py wrote: inspection jobs as jobs.inspection sends them, and the
/// reading's contract.</summary>
internal static class M4
{
    public static string Dir => Path.Combine(AppContext.BaseDirectory, "fixtures", "m4");

    public static JsonObject Fixture(string name) => (JsonObject)JsonNode.Parse(File.ReadAllText(Path.Combine(Dir, name)))!;

    public static JsonObject Contract => Fixture("inspection_contract.json");

    /// <summary>The job of a fixture, as text, with one edit applied.</summary>
    public static string Job(string name, Action<JsonObject>? edit = null)
    {
        var job = (JsonObject)Fixture(name + ".job.json")["job"]!;
        edit?.Invoke(job);
        return job.ToJsonString();
    }

    /// <summary>M2's assembly after session A's mesh: the layout fixed at the origin, P and W where the mesh job was
    /// checked on, and the gear mate P meshes W the mesh made (made with the other Flip when <paramref name="wrongFlip"/>,
    /// so that it turns W against its mesh). No handle is bound: the inspection must find each by its name.</summary>
    public static FakeInspection SessionA(bool wrongFlip = false)
    {
        var mesh = Fixtures.Job("session_a_mesh.job.json");
        var fake = new FakeAssembly { Title = "Assem1" };
        foreach (var (handle, c) in mesh.Components)
            fake.Add(handle, c.Name, c.Path, mesh.Frames.TryGetValue(handle, out var f) ? f : Frame.Identity, fixedNow: handle == "layout");
        fake.Mates.Add(new FakeAssembly.FakeMate
        {
            Handle = "an earlier change", Name = "P meshes W", Kind = "gear", A = MateRef.Parse("gear1:Gear Axis"),
            B = MateRef.Parse("gear2:Gear Axis"), RatioA = 20, RatioB = 60, Flip = wrongFlip,
        });
        fake.Handles.Clear();
        var inspection = new FakeInspection(fake);
        foreach (var row in Fixture("inspect_turn.job.json")["job"]!["inspect"]!["components"]!.AsArray())
        {
            var name = row!["name"]!.GetValue<string>();
            inspection.Occurrences.Add(row["identity"]!.GetValue<string>(), fake.Parts[name]);
        }
        return inspection;
    }

    public static readonly FakeInspection.Thing Face = new("face:hole 1", FakeInspection.SelFaces);

    /// <summary>The user's selection: a face at mark 0 and W's component at mark 1.</summary>
    public static void UserSelects(FakeInspection fake)
    {
        fake.Selection.Add((Face, 0));
        fake.Selection.Add((FakeInspection.Component("W-1"), 1));
    }

    public static AssemblyResult Run(string name, FakeInspection fake, Action<JsonObject>? edit = null)
    {
        var result = AssemblyJobs.Run(Job(name, edit), fake, fake.Inner.Token);
        Assert.Equal("begin", fake.Inner.Calls[0]);
        Assert.Equal("end", fake.Inner.Calls[^1]);
        return result;
    }

    public static JsonObject Reading(AssemblyResult result) => (JsonObject)result.ToJson()["read"]!["inspection"]!;

    public static List<string> Keys(JsonNode? node) => [.. ((JsonObject)node!).Select(p => p.Key)];

    public static List<string> Strings(JsonNode? node) => [.. ((JsonArray)node!).Select(n => n!.GetValue<string>())];
}

/// <summary>The inspect section and the inspection envelope, as Python sends them, and what is refused before anything
/// reaches SolidWorks.</summary>
public sealed class InspectionReaderTests
{
    [Theory]
    [InlineData("inspect_static", "assembly.edit", "assembly", 1, false)]
    [InlineData("inspect_chosen", "assembly.edit", "components", 1, false)]
    [InlineData("inspect_turn", "assembly.turn", "assembly", 3, true)]
    [InlineData("inspect_turn_only", "assembly.turn", null, 0, true)]
    public void ReadsWhatPythonSends(string name, string kind, string? scope, int positions, bool turns)
    {
        var job = AssemblyJobReader.Read(M4.Job(name));
        Assert.Equal(kind, job.Job);
        Assert.Empty(job.Plan.Ops);
        Assert.Empty(job.Components);
        var spec = Assert.IsType<InspectionSpec>(job.Inspection);
        Assert.Equal(["layout", "gear1", "gear2"], spec.Components.Select(c => c.Handle));
        Assert.Equal(["Box_Layout-1", "P-1", "W-1"], spec.Components.Select(c => c.Name));
        Assert.Equal(scope, spec.Interference?.Scope);
        Assert.Equal(positions, spec.Interference?.At.Count ?? 0);
        Assert.Equal(turns, job.TurnTest is not null);
    }

    [Fact]
    public void PythonSendsEveryInspectionUnderTheWholeChangeNoNetChangeScope()
    {
        foreach (var name in new[] { "inspect_static", "inspect_chosen", "inspect_turn", "inspect_turn_only" })
        {
            var p = M4.Fixture(name + ".job.json")["params"]!;
            Assert.True(p[InspectionFindings.ExpectNoNetChange]!.GetValue<bool>(), name);
            Assert.Empty(p["mayChange"]!.AsArray());
        }
    }

    [Fact]
    public void TheOptionsScopesAndPositionsArePythons()
    {
        var c = M4.Contract;
        Assert.Equal(InspectionFindings.Schema, c["schema"]!.GetValue<int>());
        Assert.Equal(M4.Strings(c["scopes"]), InspectionFindings.Scopes);
        Assert.Equal(M4.Strings(c["positions"]), InspectionFindings.Positions);
        Assert.Equal(AssemblyFindings.JobAssemblyEdit, c["jobs"]!["interference"]!.GetValue<string>());
        Assert.Equal(AssemblyFindings.JobAssemblyTurn, c["jobs"]!["turn"]!.GetValue<string>());
        var options = c["interferenceOptions"]!.AsArray().Select(o => new InterferenceOption(o![0]!.GetValue<string>(), o[1]!.GetValue<bool>()));
        Assert.Equal(options, InspectionFindings.InterferenceOptions);
        var sent = M4.Fixture("inspect_turn.job.json")["job"]!["inspect"]!;
        Assert.Equal([.. InspectionReader.Keys, .. InspectionReader.OptionalKeys], M4.Keys(sent));
        Assert.Equal(InspectionReader.InterferenceKeys, M4.Keys(sent["interference"]));
        Assert.Equal([.. InspectionReader.ComponentKeys, "identity"], M4.Keys(sent["components"]![0]));
    }

    public static TheoryData<string, Action<JsonObject>, string> Refusals() => new()
    {
        { "inspect_static", j => j["plan"]!["ops"]!.AsArray().Add(new JsonObject { ["op"] = "Rebuild" }), "carries ops" },
        { "inspect_static", j => j["components"]!["gear1"] = new JsonObject { ["name"] = "P-1", ["path"] = "C:\\Work\\P.SLDPRT" }, "binds none in components" },
        { "inspect_static", j => j["job"] = "assembly.read", "never as assembly.read" },
        { "inspect_static", j => j["job"] = "assembly.build", "never as assembly.build" },
        { "inspect_static", j => j["job"] = "assembly.turn", "carries no turnTest" },
        { "inspect_static", j => j["inspect"]!.AsObject().Remove("interference"), "asks for none" },
        { "inspect_static", j => j["inspect"]!["interference"]!["at"] = new JsonArray("drive-step"), "does not turn the train" },
        { "inspect_static", j => j["inspect"]!["interference"]!["at"] = new JsonArray("static", "static"), "each once" },
        { "inspect_static", j => j["inspect"]!["interference"]!["restoreSelection"] = false, "puts it back afterwards" },
        { "inspect_static", j => j["inspect"]!["interference"]!["options"]![0]![1] = true, "differ from findings.INTERFERENCE_OPTIONS (TreatCoincidenceAsInterference)" },
        { "inspect_static", j => j["inspect"]!["interference"]!["options"]!.AsArray().Add(new JsonArray("Frobnicate", true)), "unsupported" },
        { "inspect_static", j => j["inspect"]!["interference"]!["options"]!.AsArray().RemoveAt(7), "(UseTransform)" },
        { "inspect_static", j => j["inspect"]!["interference"]!["scope"] = "selection", "not one of assembly, components" },
        { "inspect_static", j => j["inspect"]!["interference"]!["components"] = new JsonArray("gear1"), "selects nothing" },
        { "inspect_static", j => j["inspect"]!["schema"] = 2, "inspect schema 1" },
        { "inspect_static", j => j["inspect"]!["surprise"] = 1, "names surprise" },
        { "inspect_static", j => j["inspect"]!["components"]![1]!["name"] = "Sub-1/P-1", "inside a subassembly" },
        { "inspect_static", j => j["inspect"]!["components"]![2]!["name"] = "P-1", "the name 'P-1' for two components" },
        { "inspect_static", j => j["inspect"]!["components"]![2]!["gear"] = "P", "the gear 'P' for two components" },
        { "inspect_static", j => j["senses"] = new JsonObject { ["x"] = new JsonObject() }, "doesn't say" },
        { "inspect_chosen", j => j["inspect"]!["interference"]!["components"] = new JsonArray("gear1"), "names two or more" },
        { "inspect_chosen", j => j["inspect"]!["interference"]!["components"] = new JsonArray("gear1", "gear9"), "not a component of the box" },
        { "inspect_chosen", j => j["inspect"]!["interference"]!["components"] = new JsonArray("gear1", "gear1"), "twice" },
        { "inspect_turn", j => j["job"] = "assembly.edit", "is an assembly.turn job" },
        { "inspect_turn", j => j["inspect"]!["components"]!.AsArray().RemoveAt(2), "not given as a component of the box" },
        { "inspect_turn", j => j["inspect"]!["components"]!.AsArray().RemoveAt(0), "whose component is not given" },
        { "inspect_turn", j => j["inspect"]!["components"]![2]!["gear"] = "X", "and the box gives gear2 as X" },
        { "inspect_turn", j => j["inspect"]!["components"]![0]!.AsObject().Remove("identity"), "has no persistent occurrence identity" },
        { "inspect_chosen", j => j["inspect"]!["components"]![1]!.AsObject().Remove("identity"), "has no persistent occurrence identity" },
        { "inspect_turn", j => j["turnTest"]!["against"] = "asm:plane3", "assembly's own plane" },
        { "inspect_turn", j => j["turnTest"]!["stepDeg"] = 45.0, "outside the 10°–120°" },
        { "inspect_turn", j => j["turnTest"]!["expectedDeg"]!["W"] = 10.0, "is not its ratio times" },
        { "inspect_turn", j => j["testHooks"] = new JsonObject { ["wrongFlip"] = new JsonArray("P meshes W") }, "carries no testHooks" },
        { "inspect_turn", j => j.Remove("inspect"), "names the box's components in inspect" },
    };

    [Theory]
    [MemberData(nameof(Refusals))]
    public void RefusesBeforeAnythingReachesSolidWorks(string name, Action<JsonObject> edit, string why)
    {
        var text = M4.Job(name, edit);
        // The development bundle's reader (allowTestHooks) is the more lenient one; each is refused there too.
        var exc = Assert.Throws<JobRefusedException>(() => AssemblyJobReader.Read(text, allowTestHooks: true));
        Assert.StartsWith("The assembly job is refused and nothing is made: ", exc.Message, StringComparison.Ordinal);
        if (why != "doesn't say")
            Assert.Contains(why, exc.Message, StringComparison.Ordinal);
        var fake = M4.SessionA();
        var result = AssemblyJobs.Run(text, fake, CancellationToken.None, allowTestHooks: true);
        Assert.False(result.Ok);
        Assert.Empty(fake.Inner.Calls);
    }

    [Fact]
    public void AMeshesTurnTestIsStillHeldToItsGearMate()
    {
        var text = Fixtures.Edited("session_a_mesh.job.json", j =>
        {
            j["plan"]!["ops"] = new JsonArray(new JsonObject { ["op"] = "Rebuild" });
            j["senses"] = new JsonObject();
        });
        var exc = Assert.Throws<JobRefusedException>(() => AssemblyJobReader.Read(text));
        Assert.Contains("the turn test alone is an assembly.turn job", exc.Message, StringComparison.Ordinal);
    }
}

/// <summary>The inspection jobs against the fake: what is read, the user's selection put back, the turn test on demand
/// with its moving checks, and every way it stops.</summary>
public sealed class InspectionRunTests
{
    [Fact]
    public void TheReadingHasExactlyThePythonReadersKeys()
    {
        var fake = M4.SessionA();
        M4.UserSelects(fake);
        var reading = M4.Reading(M4.Run("inspect_turn", fake));
        var c = M4.Contract;
        Assert.Equal(M4.Strings(c["readingKeys"]), M4.Keys(reading));
        Assert.Equal(M4.Strings(c["componentKeys"]), M4.Keys(reading["components"]![0]));
        Assert.Equal(M4.Strings(c["selectionKeys"]), M4.Keys(reading["selection"]));
        Assert.Equal(M4.Strings(c["interferenceKeys"]), M4.Keys(reading["interference"]![0]));
        Assert.Equal(M4.Strings(c["turnKeys"]), M4.Keys(reading["turn"]));
        Assert.Equal(M4.Strings(c["frameKeys"]), M4.Keys(reading["turn"]!["frames"]!["gear1"]));
        Assert.Equal(M4.Strings(c["removedKeys"]), M4.Keys(reading["turn"]!["removed"]));
        fake.Clashes = _ => [new InterferenceItem(["P-1", "W-1"], 2.5)];
        var clash = M4.Reading(M4.Run("inspect_static", fake));
        Assert.Equal(M4.Strings(c["itemKeys"]), M4.Keys(clash["interference"]![0]!["items"]![0]));
    }

    [Fact]
    public void AWholeAssemblyCheckClearsTheSelectionChecksAndPutsItBack()
    {
        var fake = M4.SessionA();
        M4.UserSelects(fake);
        var before = fake.Selection.ToList();
        var result = M4.Run("inspect_static", fake);
        Assert.True(result.Ok, result.FailureMessage);
        var reading = M4.Reading(result);
        Assert.Equal(JsonNode.Parse("""{"before": 2, "clearedForCheck": true, "restored": true, "after": 2}""")!.ToJsonString(), reading["selection"]!.ToJsonString());
        var check = reading["interference"]![0]!;
        Assert.Equal(("static", "assembly", 0, 0), (check["at"]!.GetValue<string>(), check["scope"]!.GetValue<string>(),
                                                     check["selectedCount"]!.GetValue<int>(), check["count"]!.GetValue<int>()));
        Assert.Empty(check["selected"]!.AsArray());
        Assert.Equal(8, check["optionsSet"]!.AsArray().Count);
        Assert.Equal(before, fake.Selection);
        Assert.Single(fake.ChecksMade);
        Assert.Empty(fake.ChecksMade[0].Selected);   // nothing selected when the check ran: it covered every component
        Assert.All(reading["components"]!.AsArray(), r => Assert.True(r!["found"]!.GetValue<bool>()));
        Assert.Null(reading["turn"]);
        Assert.DoesNotContain("Kit.Assembly.Restoring", fake.Inner.Calls);   // the whole change is SW-Agent's scope
        Assert.Single(fake.Inner.Mates);
        Assert.Empty(fake.Inner.EquationTexts);
        Assert.Empty(result.CreatedComponents);
        Assert.Empty(result.CreatedMates);
    }

    [Fact]
    public void AClashIsReadAndLeftForPythonToJudge()
    {
        var fake = M4.SessionA();
        fake.Clashes = _ => [new InterferenceItem(["P-1", "W-1"], 3.25), new InterferenceItem(["P-1", "W-1"], 1.0), new InterferenceItem([], 0.5, "Components could not be read")];
        var result = M4.Run("inspect_static", fake);
        Assert.True(result.Ok, result.FailureMessage);
        var check = M4.Reading(result)["interference"]![0]!;
        Assert.Equal(3, check["count"]!.GetValue<int>());
        Assert.Equal(["P-1", "W-1"], M4.Strings(check["items"]![0]!["components"]));
        Assert.Equal(3.25, check["items"]![0]!["volumeMm3"]!.GetValue<double>());
        Assert.Empty(check["items"]![2]!["components"]!.AsArray());
        Assert.Contains("were not read: Components could not be read", result.Read["inspectionNotes"]![0]!.GetValue<string>(), StringComparison.Ordinal);
    }

    [Fact]
    public void ACheckOfChosenComponentsSelectsExactlyThemAndSeesOnlyAmongThem()
    {
        var fake = M4.SessionA();
        M4.UserSelects(fake);
        fake.Clashes = _ => [new InterferenceItem(["W-1", "Box_Layout-1"], 9.0), new InterferenceItem(["P-1", "W-1"], 2.0)];
        var result = M4.Run("inspect_chosen", fake);
        Assert.True(result.Ok, result.FailureMessage);
        var check = M4.Reading(result)["interference"]![0]!;
        Assert.Equal(("components", 2, 1), (check["scope"]!.GetValue<string>(), check["selectedCount"]!.GetValue<int>(), check["count"]!.GetValue<int>()));
        Assert.Equal(["P-1", "W-1"], M4.Strings(check["selected"]).Order(StringComparer.Ordinal));
        Assert.Equal(["component:P-1", "component:W-1"], fake.ChecksMade[0].Selected);
        Assert.Equal(2, fake.Selection.Count);
        Assert.Equal(M4.Face, fake.Selection[0].Thing);
    }

    [Fact]
    public void AChosenCheckWithSomethingElseSelectedIsNotMade()
    {
        var fake = M4.SessionA();
        M4.UserSelects(fake);
        fake.SelectedAlong = new FakeInspection.Thing("plane:Front", 4);
        var result = M4.Run("inspect_chosen", fake);
        Assert.False(result.Ok);
        Assert.Equal("interference where the assembly stands", result.StoppedAt);
        Assert.Contains("SolidWorks holds 3 object(s) selected", result.Failures[0].Why, StringComparison.Ordinal);
        Assert.DoesNotContain("interference", fake.Inner.Calls);
        Assert.Empty(M4.Reading(result)["interference"]!.AsArray());
        Assert.True(M4.Reading(result)["selection"]!["restored"]!.GetValue<bool>());
    }

    [Fact]
    public void AWholeAssemblyCheckWithSomethingStillSelectedIsNotMade()
    {
        var fake = M4.SessionA();
        fake.StuckAfterClear = new FakeInspection.Thing("plane:Top", 4);
        var result = M4.Run("inspect_static", fake);
        Assert.False(result.Ok);
        Assert.Contains("1 object(s) were still selected after the selection was cleared", result.Failures[0].Why, StringComparison.Ordinal);
        Assert.DoesNotContain("interference", fake.Inner.Calls);
    }

    [Fact]
    public void ASelectionThatCouldNotBePutBackIsRefusedBeforeAnythingChanges()
    {
        var fake = M4.SessionA();
        fake.Selection.Add((new FakeInspection.Thing("sketch point", 11, Persistable: false), 0));
        var result = M4.Run("inspect_turn", fake);
        Assert.False(result.Ok);
        Assert.Equal("the selection", result.StoppedAt);
        Assert.Contains("no persistent reference", result.Failures[0].Why, StringComparison.Ordinal);
        foreach (var call in new[] { "ClearSelection2", "interference", "Kit.Assembly.Restoring" })
            Assert.DoesNotContain(call, fake.Inner.Calls);
        Assert.Single(fake.Selection);
        var reading = M4.Reading(result);
        Assert.Null(reading["selection"]);
        Assert.False(reading["turn"]!["driveMade"]!.GetValue<bool>());
        Assert.StartsWith("The turn test was not reached: the selection:", reading["turn"]!["driveError"]!.GetValue<string>(), StringComparison.Ordinal);
    }

    [Fact]
    public void ASelectionNotPutBackFailsTheJobSoTheGateFailsTheChange()
    {
        var fake = M4.SessionA();
        M4.UserSelects(fake);
        fake.Unresolvable.Add(M4.Face.Id);
        var result = M4.Run("inspect_static", fake);
        Assert.False(result.Ok);
        Assert.Equal(("the selection", 1), (result.Failures[^1].What, result.Failures.Count));
        Assert.Contains("face:hole 1 no longer resolves", result.Failures[0].Why, StringComparison.Ordinal);
        Assert.Contains("2 object(s) were selected before and 1 after", result.Failures[0].Why, StringComparison.Ordinal);
        Assert.Contains("SW-Agent records the change as failed", result.Failures[0].Why, StringComparison.Ordinal);
        var selection = M4.Reading(result)["selection"]!;
        Assert.Equal((false, 1), (selection["restored"]!.GetValue<bool>(), selection["after"]!.GetValue<int>()));
        Assert.Single(M4.Reading(result)["interference"]!.AsArray());    // what was read is kept, as a failure's record
    }

    [Fact]
    public void ASelectionBackWithAnotherMarkIsNotBack()
    {
        var fake = M4.SessionA();
        M4.UserSelects(fake);
        fake.RestoreMarkShift = 1;
        var result = M4.Run("inspect_static", fake);
        Assert.False(result.Ok);
        Assert.Contains("selection 1 is not the same object with the same mark", result.Failures[0].Why, StringComparison.Ordinal);
        Assert.False(M4.Reading(result)["selection"]!["restored"]!.GetValue<bool>());
    }

    [Fact]
    public void OptionsThatReadBackOtherwiseAreRecordedAndRefused()
    {
        var fake = M4.SessionA();
        fake.ReadBack = o => o.Name == "UseTransform" ? !o.Value : o.Value;
        var result = M4.Run("inspect_static", fake);
        Assert.False(result.Ok);
        Assert.Contains("not those set (UseTransform)", result.Failures[0].Why, StringComparison.Ordinal);
        Assert.Single(M4.Reading(result)["interference"]!.AsArray());
    }

    [Fact]
    public void DoneFailingIsAFailureAndTheSelectionIsStillPutBack()
    {
        var fake = M4.SessionA();
        M4.UserSelects(fake);
        fake.DoneThrows = true;
        var result = M4.Run("inspect_static", fake);
        Assert.False(result.Ok);
        Assert.Contains("did not complete Done", result.Failures[0].Why, StringComparison.Ordinal);
        Assert.Equal(2, fake.Selection.Count);
        Assert.True(M4.Reading(result)["selection"]!["restored"]!.GetValue<bool>());
    }

    [Fact]
    public void AComponentNotFoundOrHiddenIsReadAsSuchAndNotGuessed()
    {
        var fake = M4.SessionA();
        fake.Hidden.Add("P-1");
        var result = M4.Run("inspect_static", fake, j => j["inspect"]!["components"]![2]!["name"] = "W-9");
        Assert.True(result.Ok, result.FailureMessage);
        var rows = M4.Reading(result)["components"]!.AsArray();
        Assert.Equal("""{"handle":"gear1","name":"P-1","found":true,"visible":false,"suppression":2}""", rows[1]!.ToJsonString());
        Assert.Equal("""{"handle":"gear2","name":"W-9","found":false,"visible":false,"suppression":0}""", rows[2]!.ToJsonString());
        Assert.False(result.Components.ContainsKey("gear2"));
        Assert.Contains("W was not found by its name W-9", result.Read["inspectionNotes"]![0]!.GetValue<string>(), StringComparison.Ordinal);
    }

    [Fact]
    public void AWorkerWithoutTheInspectionReadsReadsNothing()
    {
        var fake = M4.SessionA().Inner;
        var result = AssemblyJobs.Run(M4.Job("inspect_static"), fake, CancellationToken.None);
        Assert.False(result.Ok);
        Assert.Contains("does not implement the inspection reads", result.Failures[0].Why, StringComparison.Ordinal);
        Assert.Equal(["begin", "end"], fake.Calls);
    }

    // -- the turn test on demand ----------------------------------------------------------------------------------

    [Fact]
    public void TheTurnOnDemandTurnsTheTrainChecksWhileTurningAndPutsEverythingBack()
    {
        var fake = M4.SessionA();
        M4.UserSelects(fake);
        var before = fake.Selection.ToList();
        var frames = fake.Inner.Parts.ToDictionary(p => p.Key, p => p.Value.Frame);
        var result = M4.Run("inspect_turn", fake);
        Assert.True(result.Ok, result.FailureMessage);
        var reading = M4.Reading(result);
        var turn = reading["turn"]!;
        Assert.True(turn["driveMade"]!.GetValue<bool>());
        Assert.Equal("", turn["driveError"]!.GetValue<string>());
        Assert.Equal((90.0, 120.0), (turn["startReadDeg"]!.GetValue<double>(), turn["stepReadDeg"]!.GetValue<double>()));
        Assert.Equal("""{"global":true,"equation":true,"mate":true}""", turn["removed"]!.ToJsonString());
        Assert.Equal(["gear1", "gear2"], M4.Keys(turn["frames"]));
        foreach (var handle in new[] { "gear1", "gear2" })
        {
            foreach (var key in new[] { "start", "step", "back" })
                Assert.Equal(16, turn["frames"]![handle]![key]!.AsArray().Count);
        }
        // W turned -10° for P's 30°, read from the raw frames as Python reads them.
        double[] Raw(string h, string k) => [.. turn["frames"]![h]![k]!.AsArray().Select(v => v!.GetValue<double>())];
        Frame At(string h, string k) => Frames.FromTransformData(Raw(h, k), h);
        Assert.Equal(-10.0, Frames.TurnBetween(At("gear2", "start").Rotation, At("gear2", "step").Rotation)!.Value * 180.0 / Math.PI, 9);
        Assert.Equal(30.0, Frames.TurnBetween(At("gear1", "start").Rotation, At("gear1", "step").Rotation)!.Value * 180.0 / Math.PI, 9);
        Assert.Equal(["static", "drive-start", "drive-step"], reading["interference"]!.AsArray().Select(c => c!["at"]!.GetValue<string>()));
        Assert.All(fake.ChecksMade, c => Assert.Empty(c.Selected));
        var selection = reading["selection"]!;
        Assert.True(selection["restored"]!.GetValue<bool>());
        Assert.Equal(before, fake.Selection);
        Assert.Empty(fake.Inner.EquationTexts);
        Assert.Equal(["P meshes W"], fake.Inner.Mates.Select(m => m.Name));
        Assert.Equal(1, fake.Inner.RestoringScopes);
        foreach (var (name, frame) in frames)
            Assert.Equal("", Frames.Moved(name, frame, fake.Inner.Parts[name].Frame, 1e-12));
        Assert.True(result.TurnTest!["ok"]!.GetValue<bool>());
        // The moving checks were made inside the turn test's scope, while the drive stood at its start and its step.
        var calls = fake.Inner.Calls;
        var checks = calls.Select((c, i) => (c, i)).Where(x => x.c == "interference").Select(x => x.i).ToList();
        Assert.True(checks[0] < calls.IndexOf("Kit.Assembly.Restoring") && checks[1] > calls.IndexOf("Kit.Assembly.Restoring") &&
                    checks[2] < calls.IndexOf("Kit.Assembly.Restoring end"));
    }

    [Fact]
    public void ATurnAloneNeedsNoCheckAndStillPutsBackTheSelectionTheDriveCleared()
    {
        var fake = M4.SessionA();
        M4.UserSelects(fake);
        var before = fake.Selection.ToList();
        var result = M4.Run("inspect_turn_only", fake);
        Assert.True(result.Ok, result.FailureMessage);
        var reading = M4.Reading(result);
        Assert.Empty(reading["interference"]!.AsArray());
        Assert.Equal("""{"before":2,"clearedForCheck":false,"restored":true,"after":2}""", reading["selection"]!.ToJsonString());
        Assert.Equal(before, fake.Selection);
        Assert.DoesNotContain("interference", fake.Inner.Calls);
    }

    [Fact]
    public void AClashWhileTurningIsReadAtItsPosition()
    {
        var fake = M4.SessionA();
        fake.Clashes = f => f.DriveDeg() is > 119.0 ? [new InterferenceItem(["P-1", "W-1"], 5.0)] : [];
        var result = M4.Run("inspect_turn", fake);
        Assert.True(result.Ok, result.FailureMessage);
        Assert.Equal([0, 0, 1], M4.Reading(result)["interference"]!.AsArray().Select(c => c!["count"]!.GetValue<int>()));
    }

    [Fact]
    public void AWrongWayTrainFailsItsTurnAndIsPutBack()
    {
        var fake = M4.SessionA(wrongFlip: true);
        M4.UserSelects(fake);
        var before = fake.Selection.ToList();
        var result = M4.Run("inspect_turn", fake);
        Assert.False(result.Ok);
        Assert.Equal("the turn test", result.StoppedAt);
        Assert.Contains("W turned 10° where the kinematics say -10°", result.Failures[0].Why, StringComparison.Ordinal);
        var turn = M4.Reading(result)["turn"]!;
        Assert.True(turn["driveMade"]!.GetValue<bool>());
        Assert.Equal("""{"global":true,"equation":true,"mate":true}""", turn["removed"]!.ToJsonString());
        Assert.Equal(before, fake.Selection);
        Assert.Empty(fake.Inner.EquationTexts);
        Assert.Single(fake.Inner.Mates);
        Assert.Equal(3, M4.Reading(result)["interference"]!.AsArray().Count);
    }

    [Fact]
    public void ADriveThatOverDefinesIsNotMadeAndSaysWhy()
    {
        var fake = M4.SessionA();
        fake.Inner.DriveOverDefines = true;
        var result = M4.Run("inspect_turn", fake);
        Assert.False(result.Ok);
        var turn = M4.Reading(result)["turn"]!;
        Assert.False(turn["driveMade"]!.GetValue<bool>());
        Assert.Contains("did not rebuild with the drive added", turn["driveError"]!.GetValue<string>(), StringComparison.Ordinal);
        Assert.Equal(["static"], M4.Reading(result)["interference"]!.AsArray().Select(c => c!["at"]!.GetValue<string>()));
        Assert.Empty(fake.Inner.EquationTexts);
        Assert.Single(fake.Inner.Mates);
    }

    [Theory]
    [InlineData("W-9", 2, "is not in the assembly as W-9")]
    [InlineData("W-1", AssemblyInspect.ComponentSuppressed, "is suppressed")]
    public void ATrainComponentNotThereStopsTheJobBeforeAnythingChanges(string name, int suppression, string why)
    {
        var fake = M4.SessionA();
        fake.Suppression["W-1"] = suppression;
        M4.UserSelects(fake);
        var result = M4.Run("inspect_turn", fake, j => j["inspect"]!["components"]![2]!["name"] = name);
        Assert.False(result.Ok);
        Assert.Contains(why, result.Failures[0].Why, StringComparison.Ordinal);
        foreach (var call in new[] { "capture selection", "ClearSelection2", "interference", "Kit.Assembly.Restoring" })
            Assert.DoesNotContain(call, fake.Inner.Calls);
        Assert.Equal(2, fake.Selection.Count);
        Assert.False(M4.Reading(result)["turn"]!["driveMade"]!.GetValue<bool>());
    }

    [Theory]
    [InlineData("inspect_turn", "W-1")]
    [InlineData("inspect_turn", "Box_Layout-1")]
    [InlineData("inspect_chosen", "W-1")]
    public void AReplacementWithTheSameNameAndPartFileCannotBeOperatedOn(string job, string name)
    {
        var fake = M4.SessionA();
        M4.UserSelects(fake);
        var before = fake.Selection.ToList();
        var original = fake.Inner.Parts[name];
        fake.Inner.Parts[name] = new FakeAssembly.Comp { Name = name, Path = original.Path, Frame = original.Frame };

        var result = M4.Run(job, fake);
        Assert.False(result.Ok);
        Assert.Contains("recorded assembly occurrence", result.Failures[0].Why, StringComparison.Ordinal);
        foreach (var call in new[] { "capture selection", "ClearSelection2", "interference", "Kit.Assembly.Restoring" })
            Assert.DoesNotContain(call, fake.Inner.Calls);
        Assert.Equal(before, fake.Selection);
        Assert.Empty(fake.Inner.EquationTexts);
        Assert.Single(fake.Inner.Mates);
    }

    [Fact]
    public void ACancelWhileTurningPutsTheDriveAndTheSelectionBackThenPassesThrough()
    {
        var fake = M4.SessionA();
        M4.UserSelects(fake);
        var before = fake.Selection.ToList();
        fake.Inner.CancelAfter = c => c == "Kit.Assembly.ObserveMotion";
        AssemblyResult? partial = null;
        Assert.ThrowsAny<OperationCanceledException>(() =>
            AssemblyJobs.Run(M4.Job("inspect_turn"), fake, fake.Inner.Token, started: r => partial = r));
        Assert.Empty(fake.Inner.EquationTexts);
        Assert.Single(fake.Inner.Mates);
        Assert.Equal(before, fake.Selection);
        Assert.Equal("end", fake.Inner.Calls[^1]);
        var reading = (JsonObject)partial!.Read["inspection"]!;
        Assert.True(reading["selection"]!["restored"]!.GetValue<bool>());
        Assert.True(reading["turn"]!["driveMade"]!.GetValue<bool>());
        Assert.Equal("""{"global":true,"equation":true,"mate":true}""", reading["turn"]!["removed"]!.ToJsonString());
    }

    [Fact]
    public void AFailedInspectionFitsSWAgentsFailureLimitWithItsReadingOrSaysItIsNotCarried()
    {
        var fake = M4.SessionA();
        fake.Unresolvable.Add(M4.Face.Id);
        M4.UserSelects(fake);
        var result = M4.Run("inspect_turn", fake);
        Assert.False(result.Ok);
        var fitted = ResultFit.Failure(result.ToJson());
        Assert.True(JsonSerializer.SerializeToUtf8Bytes(fitted).Length <= ResultFit.FailureResultBytes);
        Assert.True(fitted["read"]?["inspection"] is JsonObject || fitted["notCarried"]?["read"] is not null);
    }

    /// <summary>The results above, written for Python's own reader and judgement when GEAR_M4_OUT names a folder
    /// (probe-free round trip: <c>jobs.result.parse</c>, <c>inspection.reading_from_result</c>, <c>judge_inspection</c>).</summary>
    [Fact]
    public void WritesResultsForPythonsReader()
    {
        var folder = Environment.GetEnvironmentVariable("GEAR_M4_OUT");
        if (string.IsNullOrEmpty(folder))
            Assert.Skip("GEAR_M4_OUT is not set; the Python round trip is run by the build script.");
        Directory.CreateDirectory(folder);
        void Write(string file, AssemblyResult r) => File.WriteAllText(Path.Combine(folder, file), r.ToJson().ToJsonString());
        foreach (var name in new[] { "inspect_static", "inspect_chosen", "inspect_turn", "inspect_turn_only" })
        {
            var fake = M4.SessionA();
            M4.UserSelects(fake);
            Write(name + ".clean.json", M4.Run(name, fake));
        }
        var clash = M4.SessionA();
        clash.Clashes = f => f.DriveDeg() is > 119.0 ? [new InterferenceItem(["P-1", "W-1"], 5.0), new InterferenceItem(["P-1", "W-1"], 1.5)] : [];
        Write("inspect_turn.moving-clash.json", M4.Run("inspect_turn", clash));
        var wrong = M4.SessionA(wrongFlip: true);
        Write("inspect_turn.wrong-flip.json", M4.Run("inspect_turn", wrong));
        var lost = M4.SessionA();
        M4.UserSelects(lost);
        lost.Unresolvable.Add(M4.Face.Id);
        Write("inspect_static.selection-lost.json", M4.Run("inspect_static", lost));
    }
}
