using System.Text.Json.Nodes;
using GearGenerator.Jobs;
using Xunit;

namespace GearGenerator.Assembly.Tests;

/// <summary>
/// Review B3: a cancel (a deadline, <c>sw_cancel</c>, a worker stop) or a fault during the turn test must not leave its
/// drive behind, because SW-Agent's restoring scope only checks and its cleanup keeps a mate an equation names and
/// deletes no equation. The put-back runs with cancellation held off and catches every non-fatal exception; the primary
/// exception is rethrown afterwards, and the partial result keeps the failures and the put-back's trace.
/// </summary>
public sealed class CancelTests
{
    private const string Mesh = "session_a_mesh.job.json";
    private const string Link = "Add2 \"D1@Turn Test Drive P\"= \"Turn Test Drive\"";

    private static (FakeAssembly Fake, Exception Thrown, AssemblyResult Partial) Interrupt(Action<FakeAssembly> arrange, string name = Mesh)
    {
        var fake = Fixtures.AssemblyFor(Fixtures.Job(name));
        arrange(fake);
        AssemblyResult? partial = null;
        var thrown = Record.Exception(() => AssemblyJobs.Run(Fixtures.Text(name), fake, fake.Token, started: r => partial = r));
        Assert.NotNull(thrown);
        Assert.NotNull(partial);
        Assert.Equal("end", fake.Calls[^1]);
        Assert.Equal(0, fake.BatchDepth);
        Assert.Equal(0, fake.Held);
        return (fake, thrown, partial!);
    }

    private static void NothingOfTheDriveLeft(FakeAssembly fake)
    {
        Assert.Empty(fake.EquationTexts);
        Assert.DoesNotContain(fake.Mates, m => m.Kind == "angle");
        Assert.Equal(["P meshes W"], fake.Mates.Select(m => m.Name));
        foreach (var part in fake.Parts.Values)
        {
            Assert.Equal(part.Base.At, part.Frame.At);
            Assert.Equal(part.Base.Rotation, part.Frame.Rotation);
        }
        Assert.False(fake.ScopeLeftChangesWhileUnwinding);
    }

    [Theory]
    [InlineData("\"turn test drive\"= 90")]
    [InlineData("\"Other\"= \"TURN TEST DRIVE\" + 10")]
    [InlineData("\"D2@turn test drive p\"= 30")]
    [InlineData("\"Other\"= \"D1@TURN TEST DRIVE P@Assem1.SLDASM\"")]
    public void ExistingDriveEquationReferencesRefuseBeforeTheDriveChangesAnything(string equation)
    {
        var job = Fixtures.Job(Mesh);
        var fake = Fixtures.AssemblyFor(job);
        fake.EquationTexts.Add(equation);
        var result = new AssemblyResult("assembly.edit", "run");

        TurnTestRun.Run(job.TurnTest!, fake, result, fake.Token);

        Assert.Contains("already in use in the equation", result.FailureMessage, StringComparison.Ordinal);
        Assert.Equal(equation, Assert.Single(fake.EquationTexts));
        Assert.Empty(fake.Mates);
        Assert.Empty(result.TurnTest!["putBack"]!.AsArray());
        Assert.DoesNotContain(fake.Calls, call => call.StartsWith("Add", StringComparison.Ordinal));
    }

    [Theory]
    [InlineData("original", "turn test drive p")]
    [InlineData(TurnTestRun.DriveHandle, "Another mate")]
    public void AnExistingDriveMateNameOrHandleRefusesWithoutChangingIt(string handle, string name)
    {
        var job = Fixtures.Job(Mesh);
        var fake = Fixtures.AssemblyFor(job);
        var test = job.TurnTest!;
        fake.AddMate(handle, "angle", test.DrivePlane, test.Against, test.StartDeg, name, 1, 1, false);
        fake.Calls.Clear();
        var result = new AssemblyResult("assembly.edit", "run");

        TurnTestRun.Run(test, fake, result, fake.Token);

        Assert.Contains("drive mate name", result.FailureMessage, StringComparison.Ordinal);
        Assert.Equal(name, Assert.Single(fake.Mates).Name);
        Assert.Empty(fake.EquationTexts);
        Assert.Empty(result.TurnTest!["putBack"]!.AsArray());
        Assert.DoesNotContain(fake.Calls, call => call.StartsWith("Add", StringComparison.Ordinal));
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public void Add2ThatWritesBeforeRefusingHasOnlyItsOwnRowsRemoved(bool link)
    {
        var job = Fixtures.Job(Mesh);
        var fake = Fixtures.AssemblyFor(job);
        var unrelated = new[] { "\"Turn Test Drive Backup\"= 42", "\"D2@Turn Test Drive P Backup\"= 30" };
        fake.EquationTexts.AddRange(unrelated);
        const string global = "Add2 \"Turn Test Drive\"= 90";
        var failed = link ? Link : global;
        fake.Fault = call =>
        {
            if (call != failed)
                return null;
            fake.EquationTexts.Add(call["Add2 ".Length..]);
            return new SolidWorksRefusalException("Add2 read-back failed.");
        };
        var result = new AssemblyResult("assembly.edit", "run");

        TurnTestRun.Run(job.TurnTest!, fake, result, fake.Token);

        Assert.Contains("Add2 read-back failed", result.FailureMessage, StringComparison.Ordinal);
        Assert.Equal(unrelated, fake.EquationTexts);
        Assert.Empty(fake.Mates);
        Assert.Empty(result.TurnTest!["left"]!.AsArray());
    }

    [Fact]
    public void ADriveMateGivenADifferentNameIsRemovedWithoutDeletingItsNamesakesEquation()
    {
        var job = Fixtures.Job(Mesh);
        var fake = Fixtures.AssemblyFor(job);
        fake.KeptMateName = _ => "Angle1";
        const string unrelated = "\"D2@Angle1\"= 30";
        fake.EquationTexts.Add(unrelated);
        var result = new AssemblyResult("assembly.edit", "run");

        TurnTestRun.Run(job.TurnTest!, fake, result, fake.Token);

        Assert.Contains("SolidWorks named the drive mate", result.FailureMessage, StringComparison.Ordinal);
        Assert.Equal(unrelated, Assert.Single(fake.EquationTexts));
        Assert.Empty(fake.Mates);
        Assert.Empty(result.TurnTest!["left"]!.AsArray());
        Assert.DoesNotContain(Link, fake.Calls);
    }

    [Theory]
    [InlineData("AddMate5")]
    [InlineData("ClearSelection2")]
    [InlineData("Name read-back")]
    public void ADriveMateIsRemovedEvenWhenTheWorkerCannotFinishAddingIt(string failedCall)
    {
        var job = Fixtures.Job(Mesh);
        var fake = Fixtures.AssemblyFor(job);
        fake.Lock("gear1", "gear2");
        var original = Assert.Single(fake.Mates);
        fake.AfterAddingMate = made =>
        {
            made.Name = failedCall == "Name read-back" ? job.TurnTest!.MateName : "Angle1";
            throw new SolidWorksRefusalException($"{failedCall} failed after the mate was written.");
        };
        var result = new AssemblyResult("assembly.edit", "run");

        TurnTestRun.Run(job.TurnTest!, fake, result, fake.Token);

        Assert.Contains($"{failedCall} failed after the mate was written", result.FailureMessage, StringComparison.Ordinal);
        Assert.Same(original, Assert.Single(fake.Mates));
        Assert.Empty(fake.EquationTexts);
        Assert.Empty(result.TurnTest!["left"]!.AsArray());
        Assert.Contains("delete mate turn-test-drive", fake.Calls);
    }

    [Fact]
    public void AnUnidentifiedDriveMateIsReportedWithoutAttemptingToDeleteIt()
    {
        var job = Fixtures.Job(Mesh);
        var fake = Fixtures.AssemblyFor(job);
        fake.AfterAddingMate = made =>
        {
            made.Name = "Angle1";
            fake.DriveMateUnidentified = true;
            throw new SolidWorksRefusalException("AddMate5 failed after the mate was written.");
        };
        var result = new AssemblyResult("assembly.edit", "run");

        TurnTestRun.Run(job.TurnTest!, fake, result, fake.Token);

        Assert.Empty(fake.EquationTexts);
        Assert.Equal("Angle1", Assert.Single(fake.Mates).Name);
        Assert.DoesNotContain("delete mate turn-test-drive", fake.Calls);
        var failures = result.TurnTest!["failures"]!.AsArray().Select(node => node!.GetValue<string>());
        Assert.Contains(failures, text => text.Contains("identity could not be established", StringComparison.Ordinal));
        Assert.Contains(failures, text => text.Contains("SW-Agent found the assembly changed", StringComparison.Ordinal));
    }

    [Fact]
    public void ACancelRightAfterTheDriveIsAddedTakesItAwayAndRethrowsTheCancellation()
    {
        // The review's case: the cancellation is seen at the first check after the drive is whole.
        var (fake, thrown, partial) = Interrupt(f => f.CancelAfter = c => c == Link);
        Assert.IsType<OperationCanceledException>(thrown, exactMatch: false);
        Assert.True(fake.Token.IsCancellationRequested);
        NothingOfTheDriveLeft(fake);
        Assert.Contains("delete mate turn-test-drive", fake.HeldCalls);
        Assert.Contains("Delete 1", fake.HeldCalls);
        Assert.Contains("Delete 0", fake.HeldCalls);
        var test = partial.TurnTest!;
        Assert.Equal("OperationCanceledException", test["interrupted"]!["type"]!.GetValue<string>());
        Assert.False(test["ok"]!.GetValue<bool>());
        Assert.Equal("The turn test was interrupted (the job was cancelled); the drive was taken away and every gear of the train read back where it was.",
                     partial.Failures[0].Why);
        Assert.All(test["putBack"]!.AsArray(), step => Assert.True(step!["ok"]!.GetValue<bool>()));
        Assert.Equal(["P meshes W"], partial.CreatedMates);
    }

    [Fact]
    public void ACancelWhileTheTrainStandsTurnedTurnsItBackFirst()
    {
        var turned = false;
        var (fake, thrown, partial) = Interrupt(f => f.CancelAfter = c =>
        {
            if (c == "Equation[0] = \"Turn Test Drive\"= 120")
                turned = true;
            return turned && c == "ForceRebuild3";
        });
        Assert.IsType<OperationCanceledException>(thrown, exactMatch: false);
        NothingOfTheDriveLeft(fake);
        var back = fake.HeldCalls.IndexOf("Equation[0] = \"Turn Test Drive\"= 90");
        Assert.True(back >= 0 && fake.HeldCalls.IndexOf("ForceRebuild3", back) > back, "set back and rebuilt before the drive is deleted");
        Assert.True(partial.TurnTest!["back"]!["W"]!.GetValue<bool>());
    }

    [Fact]
    public void ACancelDuringTheDrivesThreeCallsIsHeldUntilTheDriveIsWhole()
    {
        // Cancelled between AddMate5 and the link: the link is still made (the add is atomic), then the drive goes.
        var (fake, thrown, _) = Interrupt(f => f.CancelAfter = c => c.StartsWith("AddMate5 angle", StringComparison.Ordinal));
        Assert.IsType<OperationCanceledException>(thrown, exactMatch: false);
        Assert.Contains(Link, fake.Calls);
        NothingOfTheDriveLeft(fake);
    }

    [Fact]
    public void APutBackStepThatFaultsDoesNotStopTheOthersAndTheCancellationStaysPrimary()
    {
        var (fake, thrown, partial) = Interrupt(f =>
        {
            f.CancelAfter = c => c == Link;
            f.Fault = c => c == "Equation[0] = \"Turn Test Drive\"= 90" ? new InvalidOperationException("the equation would not take") : null;
        });
        Assert.IsType<OperationCanceledException>(thrown, exactMatch: false);
        NothingOfTheDriveLeft(fake);
        var steps = partial.TurnTest!["putBack"]!.AsArray();
        var setBack = steps.Single(s => s!["step"]!.GetValue<string>() == "set the drive back")!;
        Assert.False(setBack["ok"]!.GetValue<bool>());
        Assert.Equal("InvalidOperationException", setBack["type"]!.GetValue<string>());
        Assert.Contains("could not set the drive back: it stopped on an unexpected InvalidOperationException: the equation would not take",
                        partial.TurnTest["trouble"]!.AsArray().Select(t => t!.GetValue<string>()));
        Assert.True(steps.Single(s => s!["step"]!.GetValue<string>() == "delete the drive mate Turn Test Drive P")!["ok"]!.GetValue<bool>());
    }

    [Fact]
    public void AFaultThatIsNoRefusalIsRethrownAfterThePutBackAndBecomesAnAttributableFailure()
    {
        var turned = false;
        var (fake, thrown, partial) = Interrupt(f => f.Fault = c =>
        {
            if (c == "Equation[0] = \"Turn Test Drive\"= 120")
                turned = true;
            return turned && c == "frame gear2" && f.Held == 0 ? new NullReferenceException("a reading came back empty") : null;
        });
        Assert.IsType<NullReferenceException>(thrown);
        NothingOfTheDriveLeft(fake);
        var course = AssemblyOutcome.Interrupted(thrown, false, null, "", partial, "assembly.edit", "gj-m2-a-mesh");
        Assert.Null(course.Rethrow);
        Assert.Equal("The gear job stopped on an unexpected NullReferenceException: a reading came back empty.", course.Message);
        var json = course.Result!;
        Assert.False(json["ok"]!.GetValue<bool>());
        Assert.Equal("the turn test", json["stoppedAt"]!.GetValue<string>());
        var failures = json["failures"]!.AsArray().Select(f => f![0]!.GetValue<string>()).ToList();
        Assert.Equal(["the turn test", "unexpected fault"], failures);
        Assert.Equal(["P meshes W"], json["created"]!["mates"]!.AsArray().Select(n => n!.GetValue<string>()));
        Assert.Contains(course.Lines, l => l.StartsWith("putback delete the drive mate", StringComparison.Ordinal));
    }

    [Fact]
    public void ACancelDuringTheOpsClosesTheBatchAndRunsNoTurnTest()
    {
        var (fake, thrown, partial) = Interrupt(f => f.CancelAfter = c => c.StartsWith("AddMate5 gear", StringComparison.Ordinal));
        Assert.IsType<OperationCanceledException>(thrown, exactMatch: false);
        Assert.Contains("Kit.Batch end", fake.Calls);
        Assert.Equal(0, fake.RestoringScopes);
        Assert.Null(partial.TurnTest);
        var course = AssemblyOutcome.Interrupted(thrown, true, null, "", partial, "assembly.edit", "gj-m2-a-mesh");
        Assert.Same(thrown, course.Rethrow);
        Assert.Equal("CANCELLED the job was cancelled; no turn test had started, so nothing of a drive was in the assembly", course.Lines[^1]);
    }

    [Fact]
    public void ACancelBeforeTheRestoringScopeOpensAddsNothing()
    {
        var (fake, thrown, partial) = Interrupt(f => f.CancelAfter = c => c == "constrained gear2");
        Assert.IsType<OperationCanceledException>(thrown, exactMatch: false);
        Assert.Equal(0, fake.RestoringScopes);
        Assert.Empty(fake.EquationTexts);
        Assert.Null(partial.TurnTest);
    }

    [Fact]
    public void TheOutcomePutsALostSolidWorksFirstThenTheCancellation()
    {
        var cancelled = new OperationCanceledException();
        var lost = new System.Runtime.InteropServices.COMException("The RPC server is unavailable.", unchecked((int)0x800706BA));
        var partial = new AssemblyResult("assembly.edit", "gj-1");
        partial.Done.Add("assembly Assem1");

        var gone = AssemblyOutcome.Interrupted(cancelled, true, lost, "ForceRebuild3", partial, "assembly.edit", "gj-1");
        Assert.Same(lost, gone.Rethrow);
        Assert.Equal("LOST    SolidWorks was lost or failed inside a call at ForceRebuild3 (0x800706BA); nothing more was sent to it.", gone.Lines[^1]);
        Assert.Equal("ok   assembly Assem1", gone.Lines[0]);

        var stop = AssemblyOutcome.Interrupted(cancelled, true, null, "", partial, "assembly.edit", "gj-1");
        Assert.Same(cancelled, stop.Rethrow);

        // A cancellation exception SW-Agent did not ask for is a fault, carried with its result.
        var stray = AssemblyOutcome.Interrupted(cancelled, false, null, "", partial, "assembly.edit", "gj-1");
        Assert.Null(stray.Rethrow);
        Assert.StartsWith("The gear job stopped on an unexpected OperationCanceledException", stray.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void WithoutTheHoldTheCancelWouldHaveLeftTheDrive()
    {
        // The fake honours cancellation exactly as the worker does; this shows the put-back ran only because of the
        // hold: every put-back call was made while a hold was open, after the token was cancelled.
        var (fake, _, _) = Interrupt(f => f.CancelAfter = c => c == Link);
        var putBack = new[] { "Equation[0] = \"Turn Test Drive\"= 90", "Delete 1", "Delete 0", "delete mate turn-test-drive" };
        Assert.All(putBack, c => Assert.Contains(c, fake.HeldCalls));
        Assert.True(fake.MaxHeld >= 1);
    }
}
