using System.Runtime.InteropServices;
using System.Text.Json;
using System.Text.Json.Nodes;
using SolidWorks.Interop.sldworks;
using SwAgent.Extensions;

namespace GearGenerator.Worker.Tests;

/// <summary>
/// Review finding 3: a SolidWorks that is lost (a disconnect) or that failed inside a call (RPC_E_SERVERFAULT) must
/// reach SW-Agent as the COMException itself, which ExtensionJobRunner.Execute rethrows unwrapped and JobRunner
/// reports as sw_lost (or a faulted SolidWorks), never as a gear failure; and nothing more is sent to it.
/// </summary>
public sealed class SessionLossTests
{
    private const uint RpcServerUnavailable = 0x800706BA;
    private const uint Disconnected = 0x80010108;
    private const uint ConnectionTerminated = 0x8001000A;
    private const uint ServerFault = 0x80010105;
    private const uint RetryLater = 0x8001010A;

    private static string SpurJob => Fixtures.Text("spur_involute.job.json");

    /// <summary>The worker's class of "SolidWorks is gone or damaged" is SW-Agent's own, HRESULT for HRESULT, over
    /// every RPC_E_ and RPC_S_ value and CO_E_SERVER_EXEC_FAILURE's range.</summary>
    [Fact]
    public void The_worker_tells_a_lost_SolidWorks_as_SwAgent_does()
    {
        var ranges = new (uint From, uint To)[] { (0x80010000, 0x800101FF), (0x80070600, 0x800706FF), (0x80080000, 0x800800FF) };
        var checkedCount = 0;
        foreach (var (from, to) in ranges)
        {
            for (var h = from; h <= to; h++)
            {
                var com = FakeCom.Raise(h);
                var swAgentSays = Sdk.IsDisconnect(unchecked((int)h)) || h == ServerFault;
                Assert.True(swAgentSays == (GearSolidWorks.SessionFault(com) is not null),
                    $"0x{h:X8}: SW-Agent says {(swAgentSays ? "gone or faulted" : "not")}, the worker the other.");
                checkedCount++;
            }
        }
        Assert.True(Sdk.IsDisconnect(unchecked((int)ConnectionTerminated)), "0x8001000A is a disconnect to SW-Agent");
        Assert.True(checkedCount > 1000);
        // Wrapped (as the worker's own refusal wraps it) it is still found.
        var wrapped = new GearGenerator.Jobs.SolidWorksRefusalException("refused", FakeCom.Raise(Disconnected));
        Assert.NotNull(GearSolidWorks.SessionFault(wrapped));
    }

    [Theory]
    [InlineData(RpcServerUnavailable)]
    [InlineData(Disconnected)]
    [InlineData(ConnectionTerminated)]
    public void A_disconnect_at_the_first_call_reaches_SwAgent_as_the_disconnect(uint hresult)
    {
        var calls = new List<string>();
        var app = FakeCom.Of<ISldWorks>("app", calls, (member, _) => member == "RevisionNumber"
            ? throw FakeCom.Raise(hresult)
            : throw new InvalidOperationException($"{member} was called after SolidWorks was lost."));
        var job = new Sdk.Job();

        var thrown = Assert.Throws<COMException>(() =>
            Sdk.Run(job, app, SpurJob, ctx => new PartBuildEntry().Run(ctx)));

        Assert.Equal(unchecked((int)hresult), thrown.HResult);
        Assert.True(Sdk.IsDisconnect(thrown), "SW-Agent's ComErrors reads the entry's exception as a disconnect");
        Assert.Equal(["app.RevisionNumber"], calls);
        Assert.False(job.Captured);
        Assert.Contains(job.Lines, line => line.StartsWith("LOST ", StringComparison.Ordinal));
    }

    /// <summary>A disconnect after the part was adopted: the build fails, and neither EndBuild nor the read-back sends
    /// one more call; the entry rethrows the disconnect.</summary>
    [Fact]
    public void After_a_disconnect_mid_build_nothing_more_reaches_SolidWorks()
    {
        var calls = new List<string>();
        var (app, part) = Session(calls, equations: (_, _) => throw new InvalidOperationException("unreached"),
            equationManager: () => throw FakeCom.Raise(Disconnected));
        var job = new Sdk.Job();

        var thrown = Assert.Throws<COMException>(() =>
            Sdk.Run(job, app, SpurJob, ctx => new PartBuildEntry().Run(ctx), part));

        Assert.Equal(unchecked((int)Disconnected), thrown.HResult);
        Assert.True(Sdk.IsDisconnect(thrown));
        Assert.Equal("part.GetEquationMgr", calls[^1]);
        Assert.Contains(job.Lines, line => line.Contains("at trig", StringComparison.Ordinal));
    }

    [Fact]
    public void A_server_fault_reaches_SwAgent_as_the_fault_and_ends_the_calls()
    {
        var calls = new List<string>();
        var (app, part) = Session(calls, equations: (_, _) => throw new InvalidOperationException("unreached"),
            equationManager: () => throw FakeCom.Raise(ServerFault, "The server threw an exception."));
        var job = new Sdk.Job();

        var thrown = Assert.Throws<COMException>(() =>
            Sdk.Run(job, app, SpurJob, ctx => new PartBuildEntry().Run(ctx), part));

        Assert.True(Sdk.IsServerFault(thrown), "SW-Agent's ComErrors reads it as RPC_E_SERVERFAULT");
        Assert.False(Sdk.IsDisconnect(thrown));
        Assert.Equal("part.GetEquationMgr", calls[^1]);
    }

    /// <summary>A busy SolidWorks (a dialog open) is a failed step, not a lost one: the job fails as a gear job, with
    /// the step it stopped in and that step's calls, and the read-back still reads.</summary>
    [Fact]
    public void A_busy_SolidWorks_is_a_failed_step_with_its_calls()
    {
        var calls = new List<string>();
        var (app, part) = Session(calls, equations: (_, _) => throw new InvalidOperationException("unreached"),
            equationManager: () => throw FakeCom.Raise(RetryLater, "Call was rejected by callee."));
        var job = new Sdk.Job();

        var failed = Assert.Throws<ExtensionJobFailedException>(() =>
            Sdk.Run(job, app, SpurJob, ctx => new PartBuildEntry().Run(ctx), part));

        var result = JsonNode.Parse(failed.Result.GetRawText())!.AsObject();
        Assert.False(result["ok"]!.GetValue<bool>());
        Assert.Contains("busy", result["failures"]![0]![1]!.GetValue<string>(), StringComparison.Ordinal);
        var log = result["callLog"]!.AsObject();
        Assert.Equal("trig", log["stoppedStep"]!["step"]!.GetValue<string>());
        Assert.Contains(log["failedCalls"]!.AsArray(), line => line!.GetValue<string>().Contains("GetEquationMgr", StringComparison.Ordinal));
        Assert.True(Encoding(result) <= Entries_FailureBytes);
        // The read-back went on calling (SolidWorks is there, only busy).
        Assert.True(calls.Count(c => c == "part.GetEquationMgr") > 1);
    }

    /// <summary>Review finding 4: SolidWorks answers but refuses (Add2 gives -1). No call raised, yet the failure
    /// carries the step it stopped in and that step's calls, in the result and in the progress lines.</summary>
    [Fact]
    public void A_step_SolidWorks_refused_without_raising_still_shows_its_calls()
    {
        var calls = new List<string>();
        var (app, part) = Session(calls, equations: (member, _) => member switch
        {
            "Add2" => -1,
            "GetCount" => 0,
            _ => throw new NotSupportedException(member),
        });
        var job = new Sdk.Job();

        var failed = Assert.Throws<ExtensionJobFailedException>(() =>
            Sdk.Run(job, app, SpurJob, ctx => new PartBuildEntry().Run(ctx), part));

        var result = JsonNode.Parse(failed.Result.GetRawText())!.AsObject();
        var log = result["callLog"]!.AsObject();
        var step = log["stoppedStep"]!.AsObject();
        Assert.Equal("trig", step["step"]!.GetValue<string>());
        Assert.Equal("callLog", step["log"]!.GetValue<string>());
        var members = step["entries"]!.AsArray().Select(e => e!["member"]!.GetValue<string>()).ToList();
        Assert.Equal(["GetEquationMgr", "Add2"], members);
        var failedCalls = log["failedCalls"]!.AsArray().Select(l => l!.GetValue<string>()).ToList();
        Assert.NotEmpty(failedCalls);
        Assert.Contains(failedCalls, line => line.Contains("Add2", StringComparison.Ordinal) && line.Contains("gave -1", StringComparison.Ordinal));
        Assert.Contains(job.Lines, line => line.StartsWith("CALLS   stopped in trig", StringComparison.Ordinal));
        Assert.Contains(job.Lines, line => line.StartsWith("CALL    #", StringComparison.Ordinal) && line.Contains("Add2", StringComparison.Ordinal));
    }

    private const int Entries_FailureBytes = GearEntry.FailureResultBytes;

    private static int Encoding(JsonObject o) => JsonSerializer.SerializeToUtf8Bytes(o).Length;

    /// <summary>A SolidWorks 2026 with one new, untitled part in millimetres; its equation manager answers by
    /// <paramref name="equations"/>, or is reached by <paramref name="equationManager"/> when given. Nothing else
    /// answers.</summary>
    private static (ISldWorks App, ModelDoc2 Part) Session(List<string> calls,
        Func<string, object?[], object?> equations, Func<object?>? equationManager = null)
    {
        var app = FakeCom.Of<ISldWorks>("app", calls, (member, _) => member switch
        {
            "RevisionNumber" => "34.0.0",
            _ => throw new NotSupportedException(member),
        });
        var extension = FakeCom.Of<ModelDocExtension>("extension", calls, (member, args) => member switch
        {
            "GetUserPreferenceInteger" => 0,
            _ => throw new NotSupportedException(member),
        });
        var manager = FakeCom.Of<EquationMgr>("equations", calls, equations);
        var part = FakeCom.Of<ModelDoc2>("part", calls, (member, _) => member switch
        {
            "GetTitle" => "Part1",
            "GetPathName" => "",
            "GetType" => 1,
            "get_Extension" => extension,
            "GetEquationMgr" => equationManager is null ? manager : equationManager(),
            _ => throw new NotSupportedException(member),
        });
        return (app, part);
    }
}
