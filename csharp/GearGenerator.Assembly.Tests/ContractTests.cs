using System.Text.Json.Nodes;
using GearGenerator.Jobs;
using Xunit;

namespace GearGenerator.Assembly.Tests;

/// <summary>Review B2 (the C# half): <c>components</c> binds exactly <see cref="AssemblyJobReader.NeededBindings"/>,
/// and the job carries §2.3's <c>library</c> with its minVersion check, as the part jobs do.</summary>
public sealed class BindingTests
{
    public static TheoryData<string> Changes() =>
        ["session_a_place_w.job.json", "session_a_mesh.job.json", "ring_mesh.job.json", "bevel_reducer_mesh1.job.json", "bevel_reducer_mesh2.job.json"];

    [Theory]
    [MemberData(nameof(Changes))]
    public void EveryFixtureBindsExactlyTheHandlesItUsesAndDoesNotInsert(string name)
    {
        var job = Fixtures.Job(name);
        var needed = AssemblyJobReader.NeededBindings(job.Plan, job.Frames.Keys, job.TurnTest);
        Assert.Equal(needed.Order(StringComparer.Ordinal), job.Components.Keys.Order(StringComparer.Ordinal));
        foreach (var handle in needed)
        {
            var text = Fixtures.Edited(name, j => j["components"]!.AsObject().Remove(handle));
            var exc = Assert.Throws<JobRefusedException>(() => AssemblyJobReader.Read(text));
            Assert.Contains($"The job uses {handle}, which is neither inserted by this change nor one the box holds", exc.Message, StringComparison.Ordinal);
            Assert.Contains($"({string.Join(", ", needed)})", exc.Message, StringComparison.Ordinal);
        }
    }

    [Fact]
    public void AMeshBoundToItsTwoGearsAloneIsRefusedNamingTheWholeSet()
    {
        // The review's B2 case: MeshPlan.bound holds the two meshed gears only; the turn test needs the layout too.
        var text = Fixtures.Edited("session_a_mesh.job.json", j => j["components"]!.AsObject().Remove("layout"));
        var exc = Assert.Throws<JobRefusedException>(() => AssemblyJobReader.Read(text));
        Assert.EndsWith("components binds exactly the handles the job uses and does not insert (gear1, gear2, layout), and it binds gear1, gear2.",
                        exc.Message, StringComparison.Ordinal);
        Assert.Equal(["gear1", "gear2", "layout"], AssemblyJobReader.NeededBindings(Fixtures.Job("session_a_mesh.job.json").Plan,
            ["gear1", "gear2"], Fixtures.Job("session_a_mesh.job.json").TurnTest));
    }

    [Fact]
    public void AComponentTheJobDoesNotUseIsRefused()
    {
        var text = Fixtures.Edited("session_a_place_w.job.json", j =>
            j["components"]!["gear1"] = new JsonObject { ["name"] = "P-1", ["path"] = "C:\\Work\\P.SLDPRT" });
        var exc = Assert.Throws<JobRefusedException>(() => AssemblyJobReader.Read(text));
        Assert.EndsWith("components binds gear1, which the job uses nowhere: components binds exactly the handles the job uses and does not insert (layout).",
                        exc.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void TheBevelReducersFirstMeshBindsTheGearItsChecksReadThoughItsTrainDoesNotTurnIt()
    {
        var job = Fixtures.Job("bevel_reducer_mesh1.job.json");
        Assert.DoesNotContain("gear4", job.TurnTest!.Handles);
        Assert.Contains("gear4", job.Frames.Keys);
        Assert.Contains("gear4", job.Components.Keys);
    }

    public static TheoryData<Action<JsonObject>, string> LibraryRefusals() => new()
    {
        { j => j.Remove("library"), "The job has no library." },
        { j => j["library"]!["name"] = "gear-generator-m2-dev", "requires library 'gear-generator-m2-dev'" },
        { j => j["library"]!["minVersion"] = "0.5.0", "requires library version '0.5.0'; this worker is 0.4.0" },
        { j => j["library"]!["minVersion"] = "0.4", "requires library version '0.4'" },
        { j => j["library"]!["minVersion"] = "0.4.0.0", "requires library version '0.4.0.0'" },
        { j => j["library"]!["minVersion"] = 4, "library.minVersion is 4, not text" },
        { j => j["library"]!["version"] = "0.4.0", "library names version, which it does not have" },
    };

    [Theory]
    [MemberData(nameof(LibraryRefusals))]
    public void TheLibraryIsHeldAsThePartReaderHoldsIt(Action<JsonObject> edit, string why)
    {
        var text = Fixtures.Edited("session_a_mesh.job.json", edit);
        var exc = Assert.Throws<JobRefusedException>(() => AssemblyJobReader.Read(text));
        Assert.Contains(why, exc.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void AnOlderMinVersionIsTaken()
    {
        var job = AssemblyJobReader.Read(Fixtures.Edited("session_a_mesh.job.json", j => j["library"]!["minVersion"] = "0.3.9"));
        Assert.Equal("0.3.9", job.MinVersion);
    }
}

/// <summary>Review B4: M2's "a mesh that does not turn right" needs the remake switched off. The development bundle's
/// entries take <c>testHooks.wrongFlip</c>; the production entries refuse it; a hooked job never succeeds.</summary>
public sealed class HookTests
{
    private const string Ring = "ring_mesh.job.json";
    private const string Mate = "Ring meshes Pin";

    private static string Hooked(string name = Ring, string mate = Mate) =>
        Fixtures.Edited(name, j => j["testHooks"] = new JsonObject { ["wrongFlip"] = new JsonArray(mate) });

    [Fact]
    public void AProductionReaderRefusesAnyHookBeforeAnythingIsMade()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job(Ring));
        var result = AssemblyJobs.Run(Hooked(), fake, CancellationToken.None, allowTestHooks: false);
        Assert.False(result.Ok);
        Assert.Contains("only the development bundle's entries take", result.Failures[0].Why, StringComparison.Ordinal);
        Assert.Empty(fake.Calls);
    }

    [Fact]
    public void ARingMateReadWrongIsLeftWrongAndTheTurnTestFailsWithEachGearsTurn()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job(Ring));
        fake.SameWhenUnflipped = false;   // read wrong at first: normally made again (see RunTests)
        var result = AssemblyJobs.Run(Hooked(), fake, CancellationToken.None, allowTestHooks: true);
        Assert.False(result.Ok);
        Assert.DoesNotContain(fake.Calls, c => c.StartsWith("remake", StringComparison.Ordinal));
        Assert.Empty(result.TurnedRound);
        Assert.Empty(result.MateProblems);
        var (what, why) = Assert.Single(result.Failures);
        Assert.Equal("the turn test", what);
        Assert.Equal("Pin turned -90° where the kinematics say 90° for Ring's 30° (the wrong way).", why);
        var gears = result.TurnTest!["gears"]!.AsArray();
        Assert.Equal(-90.0, gears[1]!["measuredDeg"]!.GetValue<double>(), 9);
        Assert.Equal(90.0, gears[1]!["expectedDeg"]!.GetValue<double>(), 9);
        var hooks = result.ToJson()["testHooks"]!;
        Assert.False(hooks["applied"]![0]!["remade"]!.GetValue<bool>());
        Assert.Contains(result.Done, d => d.StartsWith("TEST HOOK wrongFlip: Ring meshes Pin reads against its mesh", StringComparison.Ordinal));
        // The drive is gone; the gear mate stays for SW-Agent's cleanup, as the change's created mate.
        Assert.Empty(fake.EquationTexts);
        Assert.Equal([Mate], result.CreatedMates);
    }

    [Fact]
    public void AMateReadRightIsMadeAgainWithTheOtherFlipToLeaveItWrong()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job(Ring));
        fake.SameWhenUnflipped = true;    // read right at first
        var result = AssemblyJobs.Run(Hooked(), fake, CancellationToken.None, allowTestHooks: true);
        Assert.False(result.Ok);
        Assert.Contains("remake mesh1 flip=True", fake.Calls);
        Assert.Equal([Mate], result.TurnedRound);
        Assert.Contains(result.Failures, f => f.Why.EndsWith("(the wrong way).", StringComparison.Ordinal));
        Assert.True(result.ToJson()["testHooks"]!["applied"]![0]!["remade"]!.GetValue<bool>());
    }

    [Fact]
    public void AMateWhoseReadingDoesNotFollowFlipCannotBeLeftWrong()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job(Ring));
        fake.SameWhenUnflipped = true;
        fake.FlipIgnored = true;
        var result = AssemblyJobs.Run(Hooked(), fake, CancellationToken.None, allowTestHooks: true);
        Assert.False(result.Ok);
        Assert.Contains("TEST HOOK wrongFlip: SolidWorks reads the gear mate Ring meshes Pin as turning its gears as they mesh with either Flip",
                        result.Failures[0].Why, StringComparison.Ordinal);
        Assert.Equal(0, fake.RestoringScopes);
    }

    [Fact]
    public void AHookedJobWhoseTurnTestPassesStillFails()
    {
        // A fake that turns the ring the right way whatever the Flip: the turn test passes, so the hook was not caught.
        var fake = Fixtures.AssemblyFor(Fixtures.Job(Ring));
        fake.SameWhenUnflipped = false;
        fake.RatioScale = -1.0;
        var result = AssemblyJobs.Run(Hooked(), fake, CancellationToken.None, allowTestHooks: true);
        Assert.False(result.Ok);
        Assert.True(result.TurnTest!["ok"]!.GetValue<bool>());
        var (what, why) = Assert.Single(result.Failures);
        Assert.Equal("the test hook", what);
        Assert.Equal("TEST HOOK wrongFlip left Ring meshes Pin turning the gears the wrong way, and the turn test passed anyway, so it did not catch a wrong gear mate.", why);
    }

    public static TheoryData<string, Action<JsonObject>, string> Refusals() => new()
    {
        { Ring, j => j["testHooks"] = new JsonObject { ["wrongFlip"] = new JsonArray() }, "names no gear mate" },
        { Ring, j => j["testHooks"] = new JsonObject { ["wrongFlip"] = new JsonArray(Mate, Mate) }, "names a gear mate twice" },
        { Ring, j => j["testHooks"] = new JsonObject { ["wrongFlip"] = new JsonArray("W meshes P") }, "'W meshes P', which is no gear mate this job makes" },
        { Ring, j => j["testHooks"] = new JsonObject { ["wrongFlip"] = new JsonArray(Mate), ["skipRemake"] = true }, "testHooks names skipRemake" },
        { Ring, j => j["testHooks"] = new JsonObject { ["wrongFlip"] = Mate }, "testHooks.wrongFlip is not an array" },
        { Ring, j => { j["testHooks"] = new JsonObject { ["wrongFlip"] = new JsonArray(Mate) }; j.Remove("turnTest"); j["components"]!.AsObject().Remove("layout"); }, "taken only by an assembly.edit whose turn test must catch it" },
        { "session_a_place_p.job.json", j => j["testHooks"] = new JsonObject { ["wrongFlip"] = new JsonArray("P on S1 Axis") }, "taken only by an assembly.edit" },
    };

    [Theory]
    [MemberData(nameof(Refusals))]
    public void TheHookIsReadStrictly(string name, Action<JsonObject> edit, string why)
    {
        var exc = Assert.Throws<JobRefusedException>(() => AssemblyJobReader.Read(Fixtures.Edited(name, edit), allowTestHooks: true));
        Assert.Contains(why, exc.Message, StringComparison.Ordinal);
    }
}

/// <summary>Review should-fix 3 and 5: a clean result over SW-Agent's walker limit loses its call log and says so; a
/// failed result over the inline limit names what it left out, and always fits.</summary>
public sealed class FitTests
{
    private static AssemblyResult Failed(int done = 3, int mates = 3, string why = "SolidWorks says no.")
    {
        var result = new AssemblyResult("assembly.edit", "gj-fit");
        for (var i = 0; i < done; i++)
            result.Done.Add($"step {i} " + new string('d', 40));
        for (var i = 0; i < mates; i++)
            result.Mates.Add(new MateStateReading($"Mate{i} " + new string('m', 40), 0, false, false));
        result.CreatedComponents.Add("W-1");
        result.CreatedMates.Add("P meshes W");
        result.Read["frames"] = new JsonObject { ["gear1"] = AssemblyResult.FrameJson(Frame.Identity) };
        result.Fail("the turn test", why);
        return result;
    }

    [Fact]
    public void ASmallFailureIsCarriedWhole()
    {
        var json = ResultFit.Failure(Failed().ToJson());
        Assert.Null(json["notCarried"]);
        Assert.Equal(3, json["done"]!.AsArray().Count);
    }

    [Fact]
    public void ALargeFailureNamesWhatItLeftOutAndKeepsWhatCleanupNeeds()
    {
        var json = ResultFit.Failure(Failed(done: 400, mates: 400).ToJson());
        Assert.True(ResultFit.Bytes(json) <= ResultFit.FailureResultBytes);
        Assert.Equal(400, json["done"]!["count"]!.GetValue<int>());
        Assert.Equal(400, json["notCarried"]!["mates"]!.GetValue<int>());
        Assert.Null(json["mates"]);
        Assert.Equal(["P meshes W"], json["created"]!["mates"]!.AsArray().Select(n => n!.GetValue<string>()));
        Assert.Equal("the turn test", json["stoppedAt"]!.GetValue<string>());
    }

    [Fact]
    public void AFailureWithEnormousTextsIsClippedAndStillSaysWhy()
    {
        var json = ResultFit.Failure(Failed(why: "The drive " + new string('x', 40_000) + " ends here.").ToJson());
        Assert.True(ResultFit.Bytes(json) <= ResultFit.FailureResultBytes);
        Assert.NotNull(json["textsCut"]);
        Assert.EndsWith("ends here.", json["failures"]![0]![1]!.GetValue<string>(), StringComparison.Ordinal);
    }

    [Fact]
    public void AFailureThatCannotFitAnyOtherWayIsAReceiptOfWhatWasCreated()
    {
        var result = Failed();
        for (var i = 0; i < 3000; i++)
            result.CreatedMates.Add($"mate {i} " + new string('\u00e9', 30));
        var json = ResultFit.Failure(result.ToJson());
        Assert.True(ResultFit.Bytes(json) <= ResultFit.FailureResultBytes);
        Assert.Equal(3001, json["createdCounts"]!["mates"]!.GetValue<int>());
        Assert.Equal("gj-fit", json["requestKey"]!.GetValue<string>());
        // jobs.result.parse reads created's documents, components, mates and features, and refuses any other key.
        Assert.All(json["created"]!.AsObject(), p => Assert.Contains(p.Key, new[] { "documents", "components", "mates", "features" }));
    }

    [Fact]
    public void ACleanResultOverTheWalkersLimitLosesItsCallLogAndSaysSo()
    {
        var json = new AssemblyResult("assembly.edit", "gj-big").ToJson();
        var entries = new JsonArray();
        for (var i = 0; i < 40_000; i++)
            entries.Add(new JsonObject { ["i"] = i, ["member"] = "GetNextFeature", ["result"] = new string('r', 80) });
        json["callLog"] = new JsonObject { ["format"] = 1, ["complete"] = true, ["entries"] = entries };
        var value = (Dictionary<string, object?>)ResultFit.Success(json, out var note)!;
        Assert.NotNull(note);
        Assert.StartsWith("CALL LOG NOT CARRIED", note, StringComparison.Ordinal);
        var log = (Dictionary<string, object?>)value["callLog"]!;
        Assert.Equal(false, log["complete"]);
        Assert.Equal(40_000L, log["entriesCount"]);
        Assert.True(ResultFit.WalkerCharacters(value) <= ResultFit.SuccessResultCharacters);
    }

    [Fact]
    public void ACleanResultTooLargeEvenWithoutItsCallLogIsAFailureThatFits()
    {
        var result = new AssemblyResult("assembly.edit", "gj-huge");
        for (var i = 0; i < 50_000; i++)
            result.Done.Add($"step {i} " + new string('d', 80));
        var exc = Assert.Throws<ResultTooLargeException>(() => ResultFit.Success(result.ToJson(), out _));
        Assert.StartsWith("The job ran cleanly, but its result is", exc.Message, StringComparison.Ordinal);
        Assert.True(ResultFit.Bytes(exc.Result) <= ResultFit.FailureResultBytes);
        Assert.False(exc.Result["ok"]!.GetValue<bool>());
        Assert.Equal("the result", exc.Result["stoppedAt"]!.GetValue<string>());
    }

    [Fact]
    public void ACleanResultUnderTheLimitIsHandedOverWhole()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job("session_a_mesh.job.json"));
        var result = AssemblyJobs.Run(Fixtures.Text("session_a_mesh.job.json"), fake, CancellationToken.None);
        Assert.True(result.Ok, result.FailureMessage);
        var value = ResultFit.Success(result.ToJson(), out var note);
        Assert.Null(note);
        Assert.Equal(result.ToJson().ToJsonString(), System.Text.Json.JsonSerializer.Serialize(value));
    }
}

public sealed class TurnDiscriminationTests
{
    private const string SessionA = "session_a_mesh.job.json";

    [Theory]
    [InlineData(-6.0, -180.0)]
    [InlineData(12.0, 360.0)]
    [InlineData(0.02, 0.6)]
    [InlineData(180.4 / 30.0, 180.4)]
    public void ADirectJobRefusesAnAmbiguousTurnBeforeMakingAnything(double ratio, double expected)
    {
        var text = Fixtures.Edited(SessionA, j =>
        {
            j["turnTest"]!["ratio"]!["W"] = ratio;
            j["turnTest"]!["expectedDeg"]!["W"] = expected;
        });
        var fake = Fixtures.AssemblyFor(Fixtures.Job(SessionA));

        var result = AssemblyJobs.Run(text, fake, CancellationToken.None);

        Assert.False(result.Ok);
        Assert.Contains("W is expected to turn", Assert.Single(result.Failures).Why, StringComparison.Ordinal);
        Assert.Contains("two frames cannot distinguish", Assert.Single(result.Failures).Why, StringComparison.Ordinal);
        Assert.Empty(fake.Calls);
    }

    [Fact]
    public void ADirectJobRefusesAToleranceLargeEnoughToOverlapTheTwoPoses()
    {
        var text = Fixtures.Edited(SessionA, j => j["turnTest"]!["toleranceRad"] = 0.01);
        var exc = Assert.Throws<JobRefusedException>(() => AssemblyJobReader.Read(text));
        Assert.Contains("toleranceRad must be less than half", exc.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void TheJudgeRefusesWhenTheMeasuredDriveMakesAPlannedTurnAmbiguous()
    {
        var job = AssemblyJobReader.Read(Fixtures.Edited(SessionA, j =>
        {
            j["turnTest"]!["driveSenseMeasured"] = false;
            j["turnTest"]!["ratio"]!["W"] = 120.034;
            j["turnTest"]!["expectedDeg"]!["W"] = 3601.02;
        }));
        var test = job.TurnTest!;
        const double measuredDrive = 29.9995;
        var names = new Dictionary<string, string> { ["gear1"] = "P", ["gear2"] = "W" };
        var held = names.Keys.ToDictionary(handle => handle, _ => TurnedFrame(0));
        var driven = new Dictionary<string, Frame>
        {
            ["gear1"] = TurnedFrame(measuredDrive),
            ["gear2"] = TurnedFrame(test.Ratio["W"] * measuredDrive),
        };
        var report = new JsonObject();
        var failures = new List<string>();

        TurnTestRun.Judge(test, names, held, driven, report, failures);

        Assert.Contains("two frames cannot distinguish", Assert.Single(failures), StringComparison.Ordinal);
        Assert.True(report["gears"]![0]!["ok"]!.GetValue<bool>());
        Assert.False(report["gears"]![1]!["ok"]!.GetValue<bool>());
    }

    private static Frame TurnedFrame(double degrees)
    {
        var angle = degrees * Math.PI / 180.0;
        var c = Math.Cos(angle);
        var s = Math.Sin(angle);
        return new Frame([c, -s, 0, s, c, 0, 0, 0, 1], new Vec3(0, 0, 0));
    }
}
