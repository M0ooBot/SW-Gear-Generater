using System.Text.Json.Nodes;
using GearGenerator.Jobs;
using Xunit;

namespace GearGenerator.Assembly.Tests;

/// <summary>The reader on the jobs jobs.assembly_plan wrote, and what it refuses before anything is made.</summary>
public sealed class ReaderTests
{
    private static string AttachmentText() =>
        File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "fixtures", "m3", "attach.job.json"));

    [Fact]
    public void ReadsThePythonAttachmentOnlyInTheDevelopmentRoute()
    {
        var text = AttachmentText();
        var job = AssemblyJobReader.Read(text, allowTestHooks: true);
        var attach = Assert.IsType<AttachmentSpec>(job.Attachment);
        Assert.Equal(("h1", "t1"), (attach.Axis.Id, attach.Face.Id));
        Assert.Equal(new Vec3(100, 70, 7), job.Frames["gear1"].At);
        Assert.Throws<JobRefusedException>(() => AssemblyJobReader.Read(text));
        var fake = new FakeAssembly();
        var result = AssemblyJobs.Run(text, fake, CancellationToken.None, allowTestHooks: true);
        Assert.False(result.Ok);
        Assert.Empty(result.CreatedComponents);
        Assert.Empty(result.CreatedMates);
    }

    [Fact]
    public void FailureDuringTheSecondAttachMateLeavesKnownArtifactsForCleanup()
    {
        var fake = new FakeAssembly { AttachmentIsCurrent = true, RefuseMate = kind => kind == "point distance" };
        var result = AssemblyJobs.Run(AttachmentText(), fake, CancellationToken.None, allowTestHooks: true);
        Assert.False(result.Ok);
        Assert.Single(result.CreatedComponents);
        Assert.Equal("Mate1", Assert.Single(result.CreatedMates));
        Assert.Equal("concentric", Assert.Single(fake.Mates).Kind);
        Assert.True(fake.Calls.IndexOf("resolve attachment h1, t1") < fake.Calls.IndexOf("Kit.Batch"));
    }

    [Theory]
    [InlineData(false, false, "recorded assembly occurrence")]
    [InlineData(true, true, "moved")]
    public void AttachmentRejectsPhasePartnerSubstitutionOrMotionBeforeInsertion(
        bool exactIdentity, bool moved, string words)
    {
        const string name = "Partner-1";
        const string path = @"C:\Work\Partner.SLDPRT";
        const string identity = "assembly-object:document:0123456789abcdef0123456789abcdef:component:UGFydG5lcg==";
        var job = JsonNode.Parse(AttachmentText())!.AsObject();
        job["components"]!["partner"] = new JsonObject { ["name"] = name, ["path"] = path, ["identity"] = identity };
        job["frames"]!["partner"] = job["frames"]!["gear1"]!.DeepClone();
        var fake = new FakeAssembly { AttachmentIsCurrent = true };
        var expected = AssemblyJobReader.Read(job.ToJsonString(), allowTestHooks: true).Frames["partner"];
        fake.Parts[name] = new FakeAssembly.Comp
        {
            Name = name,
            Path = path,
            Identity = exactIdentity ? identity : null,
            Frame = moved ? expected with { At = new Vec3(99, 70, 7) } : expected,
        };
        var result = AssemblyJobs.Run(job.ToJsonString(), fake, CancellationToken.None, allowTestHooks: true);
        Assert.False(result.Ok);
        Assert.Contains(words, result.FailureMessage);
        Assert.Empty(result.CreatedComponents);
        Assert.Empty(result.CreatedMates);
        Assert.DoesNotContain("Kit.Batch", fake.Calls);
        Assert.Single(fake.Parts);
    }

    [Theory]
    [InlineData("session_a_place_p.job.json", "assembly.build", 11, 0)]
    [InlineData("session_a_place_p_face.job.json", "assembly.build", 13, 0)]
    [InlineData("session_a_place_w.job.json", "assembly.edit", 7, 1)]
    [InlineData("session_a_place_w_face.job.json", "assembly.edit", 9, 1)]
    [InlineData("session_a_mesh.job.json", "assembly.edit", 2, 3)]
    [InlineData("ring_mesh.job.json", "assembly.edit", 2, 3)]
    public void ReadsWhatPythonPlanned(string name, string kind, int ops, int components)
    {
        var job = Fixtures.Job(name);
        Assert.Equal(kind, job.Job);
        Assert.Equal(ops, job.Plan.Ops.Count);
        Assert.Equal(components, job.Components.Count);
        Assert.IsType<RebuildOp>(job.Plan.Ops[^1]);
    }

    [Fact]
    public void ReadsTheMeshesSenseAndTurnTest()
    {
        var job = Fixtures.Job("session_a_mesh.job.json");
        var sense = job.Senses["P meshes W"];
        Assert.False(sense.SameSense);
        Assert.Null(sense.Meet);
        var test = job.TurnTest!;
        Assert.Equal(("P", "gear1", 90.0, 30.0), (test.Drive, test.DriveHandle, test.StartDeg, test.StepDeg));
        Assert.Equal(-10.0, test.ExpectedDeg["W"], 12);
        Assert.Equal(MateRefKind.ComponentPlane, test.Against.Kind);
        Assert.True(Fixtures.Job("ring_mesh.job.json").Senses["Ring meshes Pin"].SameSense);
    }

    public static TheoryData<string, Action<JsonObject>, string> Refusals() => new()
    {
        { "session_a_mesh.job.json", j => j["locators"] = new JsonArray("x"), "requires the development face attachment" },
        { "session_a_mesh.job.json", j => j["job"] = "assembly.turn", "names the box's components in inspect" },
        { "session_a_mesh.job.json", j => j["surprise"] = 1, "names surprise" },
        { "session_a_mesh.job.json", j => j["turnTest"]!["against"] = "asm:plane3", "assembly's own plane" },
        { "session_a_mesh.job.json", j => j["turnTest"]!["drivePlane"] = "gear1:plane1", "only a gear's Top plane" },
        { "session_a_mesh.job.json", j => j["turnTest"]!["stepDeg"] = 45.0, "outside the 10°–120°" },
        { "session_a_mesh.job.json", j => j["turnTest"]!["expectedDeg"]!["W"] = 10.0, "is not its ratio times" },
        { "session_a_mesh.job.json", j => j["senses"] = new JsonObject(), "carries no sense" },
        { "session_a_mesh.job.json", j => j["plan"]!["ops"]![0]!["b"] = "ext:hole", "persistent reference comes with M3" },
        { "session_a_mesh.job.json", j => j["plan"]!["ops"]![0]!["a"] = "gear1:plane2", "joins two gears' axes" },
        { "session_a_mesh.job.json", j => j["components"]!["gear1"]!["path"] = "/home/x/P.SLDPRT", "not a Windows path" },
        { "session_a_mesh.job.json", j => j["plan"]!["ops"]!.AsArray().RemoveAt(1), "rebuilds once, as its last step" },
        { "session_a_mesh.job.json", j => j["senses"]!["P meshes W"]!["axisB"] = new JsonArray(0.0, 1.0, 0.0), "doesn't say" },
        { "session_a_place_p.job.json", j => j["frames"]!.AsObject().Remove("gear1"), "carries no frame to read it back" },
        { "session_a_place_p.job.json", j => j["plan"]!["ops"]![2]!["rotation"] = new JsonArray(1.0, 0.0, 0.0, 0.0, 2.0, 0.0, 0.0, 0.0, 1.0), "not a rotation" },
        { "session_a_place_p.job.json", j => j["plan"]!["ops"]![0]!["template"] = "C:\\t.asmdot", "template other than" },
        { "session_a_place_w.job.json", j => j["plan"]!["ops"]!.AsArray().Insert(0, new JsonObject { ["op"] = "NewAssembly", ["template"] = "" }), "makes no document" },
        { "session_a_place_w.job.json", j => j["components"]!.AsObject().Remove("layout"), "neither inserted by this change nor one the box holds" },
        { "session_a_place_w.job.json", j => j["turnTest"] = new JsonObject(), "has no drive" },
    };

    [Theory]
    [MemberData(nameof(Refusals))]
    public void RefusesBeforeAnythingIsMade(string name, Action<JsonObject> edit, string why)
    {
        var text = Fixtures.Edited(name, edit);
        var exc = Assert.Throws<JobRefusedException>(() => AssemblyJobReader.Read(text));
        Assert.StartsWith("The assembly job is refused and nothing is made: ", exc.Message, StringComparison.Ordinal);
        if (why != "doesn't say")
            Assert.Contains(why, exc.Message, StringComparison.Ordinal);
        var fake = new FakeAssembly();
        var result = AssemblyJobs.Run(text, fake, CancellationToken.None);
        Assert.False(result.Ok);
        Assert.Empty(fake.Calls);
    }

    [Theory]
    [InlineData("AddGlobal", "expression", "Infinity", "finite numeric literal")]
    [InlineData("AddGlobal", "name", "P Face Z@Child", "local name")]
    [InlineData("LinkDimension", "dimension", "D1@P along S1@P-1", "local dimension")]
    [InlineData("LinkDimension", "dimension", "D1@Existing Mate", "local dimension")]
    [InlineData("LinkDimension", "expression", "\"Other Global\"", "already added")]
    [InlineData("LinkDimension", "expression", "\"P Face Z\"\n", "already added")]
    public void RefusesUnsafeAssemblyEquationsBeforeMakingAnything(string op, string field, string value, string why)
    {
        var text = Fixtures.Edited("session_a_place_p_face.job.json", job =>
            job["plan"]!["ops"]!.AsArray().Single(step => step!["op"]!.GetValue<string>() == op)![field] = value);
        var fake = new FakeAssembly();
        var result = AssemblyJobs.Run(text, fake, CancellationToken.None);
        Assert.False(result.Ok);
        Assert.Contains(why, result.FailureMessage);
        Assert.Empty(fake.Calls);
    }

    [Fact]
    public void ATurnedMeshOutsideTheProbedAnglesIsRefused()
    {
        var text = Fixtures.Edited("session_a_mesh.job.json", j =>
        {
            var s = j["senses"]!["P meshes W"]!;
            s["axisB"] = new JsonArray(Math.Sin(Math.PI / 9), 0.0, Math.Cos(Math.PI / 9));
            s["meet"] = true;
        });
        var exc = Assert.Throws<JobRefusedException>(() => AssemblyJobReader.Read(text));
        Assert.Contains("at 20°, outside the 30°–150°", exc.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void RefusesADuplicateKey()
    {
        var text = Fixtures.Text("session_a_mesh.job.json").Replace("\"locators\": []", "\"locators\": [], \"locators\": []", StringComparison.Ordinal);
        Assert.Contains("twice", Assert.Throws<JobRefusedException>(() => AssemblyJobReader.Read(text)).Message, StringComparison.Ordinal);
    }
}

/// <summary>The interpreter and the turn test on the jobs jobs.assembly_plan wrote, against the fake assembly.</summary>
public sealed class RunTests
{
    private static AssemblyResult Run(string name, FakeAssembly fake, Action<JsonObject>? edit = null)
    {
        var text = edit is null ? Fixtures.Text(name) : Fixtures.Edited(name, edit);
        var result = AssemblyJobs.Run(text, fake, CancellationToken.None);
        Assert.Equal("begin", fake.Calls[0]);
        Assert.Equal("end", fake.Calls[^1]);
        Assert.Equal(0, fake.BatchDepth);
        return result;
    }

    [Fact]
    public void FirstPlacementMakesTheAssemblyWithTheLayoutFixed()
    {
        var fake = new FakeAssembly();
        var result = Run("session_a_place_p_face.job.json", fake);
        Assert.True(result.Ok, result.FailureMessage);
        Assert.Equal(["Box_Layout-1", "P-1"], result.CreatedComponents);
        Assert.Equal(["P on S1 Axis", "P along S1"], result.CreatedMates);
        Assert.True(fake.Parts["Box_Layout-1"].Fixed);
        Assert.False(fake.Parts["P-1"].Fixed);
        var batch = fake.Calls.IndexOf("Kit.Batch");
        var end = fake.Calls.IndexOf("Kit.Batch end");
        Assert.True(batch > 0 && end > batch);
        Assert.True(fake.Calls.IndexOf("AddComponent5 C:\\Work\\Box_Layout.SLDPRT") > batch);
        Assert.True(fake.Calls.LastIndexOf("ForceRebuild3") > end, "the one rebuild comes after the batch");
        Assert.Equal(0, fake.RestoringScopes);
        Assert.Equal(["\"P Face Z\"= 5", "\"D1@P along S1\"= \"P Face Z\""], fake.EquationTexts);
        Assert.Equal("D1@P along S1", result.Dimensions["D1@P along S1"]);
        Assert.True(fake.Calls.IndexOf("Add2 \"P Face Z\"= 5") > batch);
        Assert.True(fake.Calls.IndexOf("AddMate5 point distance gear1:origin ~ layout:plane1") <
                    fake.Calls.IndexOf("Add2 \"D1@P along S1\"= \"P Face Z\""));
        Assert.True(fake.Calls.IndexOf("Add2 \"D1@P along S1\"= \"P Face Z\"") < end);
        var json = result.ToJson();
        Assert.Equal("assembly.build", json["job"]!.GetValue<string>());
        Assert.Equal(new JsonArray("Assem1").ToJsonString(), json["created"]!["documents"]!.ToJsonString());
        Assert.Equal(2, json["read"]!["constrained"]!["gear1"]!.GetValue<int>());
        Assert.NotNull(json["read"]!["frames"]!["gear1"]);
    }

    [Fact]
    public void ALaterPlacementFindsTheLayoutAndPutsTheGearTurned()
    {
        const string fixture = "session_a_place_w_face.job.json";
        var job = Fixtures.Job(fixture);
        var fake = Fixtures.AssemblyFor(job);
        fake.EquationTexts.AddRange(["\"P Face Z\"= 5", "\"D1@P along S1\"= \"P Face Z\""]);
        var result = Run(fixture, fake);
        Assert.True(result.Ok, result.FailureMessage);
        Assert.Equal(["\"P Face Z\"= 5", "\"D1@P along S1\"= \"P Face Z\"",
                      "\"W Face Z\"= 5", "\"D1@W along S2\"= \"W Face Z\""], fake.EquationTexts);
        Assert.True(result.Rebuilt);
        Assert.Equal(["W-1"], result.CreatedComponents);
        Assert.Contains("find Box_Layout-1", fake.Calls);
        Assert.Equal(job.Frames["gear2"].Rotation, fake.Parts["W-1"].Frame.Rotation);
    }

    [Theory]
    [InlineData("w face z")]
    [InlineData("D1@W along S2")]
    public void PlacementRefusesExistingEquationTargetsBeforeChangingTheAssembly(string name)
    {
        const string fixture = "session_a_place_w_face.job.json";
        var fake = Fixtures.AssemblyFor(Fixtures.Job(fixture));
        var equation = PyText.EquationText(name, "42");
        fake.EquationTexts.Add(equation);
        var result = Run(fixture, fake);
        Assert.False(result.Ok);
        Assert.Contains("An existing equation already uses", result.FailureMessage);
        Assert.Equal([equation], fake.EquationTexts);
        Assert.Empty(result.CreatedComponents);
        Assert.Empty(result.CreatedMates);
        Assert.DoesNotContain("Kit.Batch", fake.Calls);
    }

    [Fact]
    public void ARefusedMateLinkLeavesCreatedObjectsForCleanupWithoutRebuilding()
    {
        var fake = new FakeAssembly
        {
            Fault = call => call == "Add2 \"D1@P along S1\"= \"P Face Z\""
                ? new SolidWorksRefusalException("The Equation Manager refused the link.") : null,
        };
        var result = Run("session_a_place_p_face.job.json", fake);
        Assert.False(result.Ok);
        Assert.StartsWith("link", result.StoppedAt, StringComparison.Ordinal);
        Assert.Contains("refused the link", result.FailureMessage);
        Assert.Equal(["Box_Layout-1", "P-1"], result.CreatedComponents);
        Assert.Equal(["P on S1 Axis", "P along S1"], result.CreatedMates);
        Assert.Equal(["\"P Face Z\"= 5"], fake.EquationTexts);
        Assert.DoesNotContain("ForceRebuild3", fake.Calls);
    }

    [Fact]
    public void SessionAsMeshTurnsWMinusTenForPsThirty()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job("session_a_mesh.job.json"));
        var result = Run("session_a_mesh.job.json", fake);
        Assert.True(result.Ok, result.FailureMessage);
        Assert.Empty(result.TurnedRound);
        var gears = result.TurnTest!["gears"]!.AsArray();
        Assert.Equal(30.0, gears[0]!["measuredDeg"]!.GetValue<double>(), 9);
        Assert.Equal(-10.0, gears[1]!["measuredDeg"]!.GetValue<double>(), 9);
        Assert.True(result.TurnTest["ok"]!.GetValue<bool>());
        Assert.Equal(1, fake.RestoringScopes);
        Assert.Empty(fake.EquationTexts);
        Assert.DoesNotContain(fake.Mates, m => m.Kind == "angle");
        Assert.Equal(["P meshes W"], result.CreatedMates);
        var order = new[] { "Add2 \"Turn Test Drive\"= 90", "AddMate5 angle gear1:plane2 ~ layout:plane3", "Add2 \"D1@Turn Test Drive P\"= \"Turn Test Drive\"" };
        var at = order.Select(c => fake.Calls.IndexOf(c)).ToList();
        Assert.All(at, i => Assert.True(i > fake.Calls.IndexOf("Kit.Assembly.Restoring")));
        Assert.Equal(at.OrderBy(i => i), at);
        Assert.Contains("Equation[0] = \"Turn Test Drive\"= 120", fake.Calls);
        Assert.Contains("Equation[0] = \"Turn Test Drive\"= 90", fake.Calls);
    }

    [Fact]
    public void ARingMeshReadWrongIsMadeAgainWithTheOtherFlipAndTurnsThePinionNinety()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job("ring_mesh.job.json"));
        fake.SameWhenUnflipped = false;
        var result = Run("ring_mesh.job.json", fake);
        Assert.True(result.Ok, result.FailureMessage);
        Assert.Equal(["Ring meshes Pin"], result.TurnedRound);
        Assert.Contains("remake mesh1 flip=True", fake.Calls);
        var pin = result.TurnTest!["gears"]!.AsArray()[1]!;
        Assert.Equal(90.0, pin["measuredDeg"]!.GetValue<double>(), 9);
    }

    [Fact]
    public void AGearMateWrongWithEitherFlipIsAMateProblemAndNoTurnTestRuns()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job("ring_mesh.job.json"));
        fake.FlipIgnored = true;
        var result = Run("ring_mesh.job.json", fake);
        Assert.False(result.Ok);
        Assert.Equal("SolidWorks turns the gears of the mate Ring meshes Pin against the way they mesh, whichever way round the mate is made.",
                     Assert.Single(result.MateProblems));
        Assert.Equal(0, fake.RestoringScopes);
        Assert.Equal(["Ring meshes Pin"], result.CreatedMates);
    }

    [Fact]
    public void AWrongRatioFailsTheTurnTestWithEachGearsTurn()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job("session_a_mesh.job.json"));
        fake.RatioScale = 1.5;
        var result = Run("session_a_mesh.job.json", fake);
        Assert.False(result.Ok);
        var (what, why) = Assert.Single(result.Failures);
        Assert.Equal("the turn test", what);
        Assert.Equal("W turned -15° where the kinematics say -10° for P's 30°.", why);
        Assert.Empty(fake.EquationTexts);
        Assert.DoesNotContain(fake.Mates, m => m.Kind == "angle");
    }

    [Fact]
    public void AGearTurnedTheWrongWaySaysSo()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job("session_a_mesh.job.json"));
        fake.RatioScale = -1.0;
        var result = Run("session_a_mesh.job.json", fake);
        Assert.Contains(result.Failures, f => f.Why == "W turned 10° where the kinematics say -10° for P's 30° (the wrong way).");
    }

    [Fact]
    public void ATrainThatCannotBeTurnedFailsAndTheDriveIsStillTakenAway()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job("session_a_mesh.job.json"));
        fake.DriveOverDefines = true;
        var result = Run("session_a_mesh.job.json", fake);
        Assert.False(result.Ok);
        Assert.Contains(result.Failures, f => f.Why.Contains("over-defines the train", StringComparison.Ordinal) &&
                                              f.Why.Contains("turnTest: false", StringComparison.Ordinal));
        Assert.Contains("delete mate turn-test-drive", fake.Calls);
        Assert.Empty(fake.EquationTexts);
    }

    [Fact]
    public void ADriveSolidWorksWillNotMakeFailsWithNothingOfItLeft()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job("session_a_mesh.job.json"));
        fake.RefuseMate = kind => kind == "angle";
        var result = Run("session_a_mesh.job.json", fake);
        Assert.False(result.Ok);
        Assert.StartsWith("The drive of the turn test could not be made", result.Failures[0].Why, StringComparison.Ordinal);
        Assert.Empty(fake.EquationTexts);
        Assert.DoesNotContain("delete mate turn-test-drive", fake.Calls);
    }

    [Fact]
    public void AGearThatDoesNotComeBackFailsTheMesh()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job("session_a_mesh.job.json"));
        fake.StuckAfterDrive = "gear2";
        var result = Run("session_a_mesh.job.json", fake);
        Assert.False(result.Ok);
        Assert.Contains(result.Failures, f => f.Why.StartsWith("W did not come back after the turn test: W has been turned about its axis", StringComparison.Ordinal));
        Assert.Contains(result.Failures, f => f.Why.StartsWith("SW-Agent found the assembly changed when the turn test ended", StringComparison.Ordinal));
        Assert.False(result.TurnTest!["back"]!["W"]!.GetValue<bool>());
    }

    [Fact]
    public void AGearMovedSinceItWasPlacedRefusesTheMeshBeforeAnythingIsMade()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job("session_a_mesh.job.json"));
        var w = fake.Parts["W-1"];
        w.Frame = w.Frame with { At = new Vec3(60.3, 0, 0) };
        var result = Run("session_a_mesh.job.json", fake);
        Assert.False(result.Ok);
        Assert.Equal("W-1 has moved 0.3 mm since it was placed, so the checks were made on a component that is not where the box put it, and nothing is made; place it again.",
                     result.Failures[0].Why);
        Assert.DoesNotContain(fake.Calls, c => c.StartsWith("AddMate5", StringComparison.Ordinal));
    }

    [Fact]
    public void AComponentRemovedSinceStopsAtFindingIt()
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job("session_a_mesh.job.json"));
        fake.Parts.Remove("W-1");
        var result = Run("session_a_mesh.job.json", fake);
        Assert.Equal("find gear2", result.StoppedAt);
        Assert.Equal(0, fake.RestoringScopes);
    }

    [Fact]
    public void AMateSolidWorksRefusesStopsThePlacementAndLeavesWhatWasMade()
    {
        var fake = new FakeAssembly();
        fake.RefuseMate = kind => kind == "point";
        var result = Run("session_a_place_p.job.json", fake);
        Assert.False(result.Ok);
        Assert.StartsWith("mate    point gear1:origin ~ layout:plane1", result.StoppedAt, StringComparison.Ordinal);
        Assert.Equal(["P on S1 Axis"], result.CreatedMates);
        Assert.Equal(["Box_Layout-1", "P-1"], result.CreatedComponents);
        Assert.DoesNotContain("ForceRebuild3", fake.Calls);
        var compact = AssemblyJobs.Compact(result, 15_000);
        Assert.Equal(["Box_Layout-1", "P-1"], compact["created"]!["components"]!.AsArray().Select(n => n!.GetValue<string>()));
    }

    [Fact]
    public void AnOldSolidWorksIsRefused()
    {
        var fake = new FakeAssembly { RevisionText = "31.5.0" };
        var result = Run("session_a_place_p.job.json", fake);
        Assert.Equal("connect", result.StoppedAt);
        Assert.DoesNotContain(fake.Calls, c => c.StartsWith("use ", StringComparison.Ordinal));
    }

    [Fact]
    public void APartIsNotAnAssembly()
    {
        var fake = new FakeAssembly { DocType = Jobs.Findings.DocPart };
        var result = Run("session_a_place_p.job.json", fake);
        Assert.Equal("the assembly", result.StoppedAt);
    }

    [Fact]
    public void AReadReturnsTheFramesMeshPlanTakes()
    {
        var mesh = Fixtures.Job("session_a_mesh.job.json");
        var text = Fixtures.Edited("session_a_mesh.job.json", j =>
        {
            j["job"] = "assembly.read";
            j["plan"]!["ops"] = new JsonArray();
            j["senses"] = new JsonObject();
            j["frames"] = new JsonObject();
            j.Remove("turnTest");
        });
        var fake = Fixtures.AssemblyFor(mesh);
        var result = AssemblyJobs.Run(text, fake, CancellationToken.None);
        Assert.True(result.Ok, result.FailureMessage);
        var frames = result.Read["frames"]!.AsObject();
        Assert.Equal(["gear1", "gear2", "layout"], frames.Select(p => p.Key));
        Assert.Equal(60.0, frames["gear2"]!["at"]![0]!.GetValue<double>());
        Assert.Equal(3, result.Read["occurrences"]!.AsArray().Count);
        Assert.Equal("Default", result.Read["configuration"]!.GetValue<string>());
        Assert.DoesNotContain(fake.Calls, c => c.StartsWith("Add", StringComparison.Ordinal) || c == "ForceRebuild3" || c.StartsWith("Kit.", StringComparison.Ordinal));
        Assert.Equal("", result.ToJson()["left"]!.GetValue<string>());

        var changed = Fixtures.AssemblyFor(mesh);
        int readCount = 0;
        changed.ActiveConfiguration = () => readCount++ == 0 ? "Default" : "Another";
        var refused = AssemblyJobs.Run(text, changed, CancellationToken.None);
        Assert.False(refused.Ok);
        Assert.Contains("configuration changed", refused.FailureMessage, StringComparison.Ordinal);
        Assert.False(refused.Read.ContainsKey("configuration"));
    }
}

/// <summary>The bevel reducer (a 90° bevel pair, a compound gear locked to its shaft's anchor, a parallel pair), its
/// meshes sent in order to one assembly as the gear tools would send them.</summary>
public sealed class BevelReducerTests
{
    private static FakeAssembly Box()
    {
        var box = Fixtures.Node("bevel_reducer.box.json")["placed"]!.AsObject();
        var fake = new FakeAssembly();
        var layout = Fixtures.Job("bevel_reducer_mesh1.job.json").Components["layout"];
        fake.Add("layout", layout.Name, layout.Path, Frame.Identity, fixedNow: true);
        foreach (var (handle, node) in box)
        {
            var frame = AssemblyJobReader.FrameFrom(Fixtures.Element(node!["frame"]!.AsObject()), handle);
            fake.Add(handle, node["name"]!.GetValue<string>(), node["path"]!.GetValue<string>(), frame);
        }
        foreach (var (handle, node) in box)
        {
            var anchor = node!["anchor"]!.GetValue<string>();
            if (anchor.Length > 0)
                fake.Lock(anchor, handle);
        }
        return fake;
    }

    [Fact]
    public void TheBevelPairAndThenTheParallelPairEachTurnTheWholeTrainAsTheKinematicsSay()
    {
        var fake = Box();
        var meshes = Fixtures.Node("bevel_reducer.box.json")["meshes"]!.AsArray();
        Assert.Equal("bevel", meshes[0]!["kind"]!.GetValue<string>());
        var results = new List<AssemblyResult>();
        foreach (var mesh in meshes)
        {
            var result = AssemblyJobs.Run(Fixtures.Text(mesh!["job"]!.GetValue<string>()), fake, CancellationToken.None);
            Assert.True(result.Ok, result.FailureMessage);
            results.Add(result);
        }
        var first = results[0].TurnTest!;
        Assert.False(first["driveSenseMeasured"]!.GetValue<bool>());
        Assert.Equal(94.5, first["startDeg"]!.GetValue<double>(), 6);
        var last = results[^1].TurnTest!["gears"]!.AsArray()
            .ToDictionary(g => g!["gear"]!.GetValue<string>(), g => g!["measuredDeg"]!.GetValue<double>());
        Assert.Equal(-60.0, last["G1"], 9);
        Assert.Equal(30.0, last["G2"], 9);
        Assert.Equal(30.0, last["G3"], 9);
        Assert.Equal(-10.0, last["G4"], 9);
        Assert.Equal(2, fake.RestoringScopes);
        Assert.Empty(fake.EquationTexts);
        Assert.Equal(3, fake.Mates.Count);
    }

    [Fact]
    public void TheBevelMeshsSenseIsReadForAxesThatMeetAtNinetyDegrees()
    {
        var job = Fixtures.Job("bevel_reducer_mesh1.job.json");
        var sense = Assert.Single(job.Senses).Value;
        Assert.True(sense.Meet);
        Assert.Equal(90.0, Frames.AngleDeg(sense.AxisA, sense.AxisB), 9);
    }
}
