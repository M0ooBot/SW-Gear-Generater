// IGearSolidWorks over the SolidWorks 2024 interop, early-bound (PLAN-MCP §4): the port of swcom.Session's slice a
// part build and a part read use. This file holds the state and the logged call wrappers every partial file shares;
// GearSolidWorks.Document, .Sketch, .Features and .Read hold the members, and GearSolidWorks.Special (another owner)
// the ops a plain spur does not use.
//
// Provenance: M0's probe/csharp/spur/00_state.csx and 10_log.csx at a499a81 (built and compared on SolidWorks
// 2026 SP0 and 2024 SP5, docs/FINDINGS-MCP-M0.md), moved from a snippet's locals and local functions into a type.
// The calls, their arguments, their order and their sentences are M0's; what changed is only who holds the state.
//
// Rules (PLAN-MCP §4): only ctx.Sw and the document the gate made; nothing attached, launched, opened, saved or
// closed here. No static state between jobs, no threads, no async. COM objects made in a job live in `handles` and
// go with the instance at the job's end. Millimetres become metres in M() and degrees radians in Rad(), nowhere else.

using System.Runtime.InteropServices;
using GearGenerator.Jobs;

namespace GearGenerator.Worker;

/// <summary>The SolidWorks side of a gear job, over the worker's own SolidWorks session.</summary>
public sealed partial class GearSolidWorks
{
    private static readonly CultureInfo Invariant = CultureInfo.InvariantCulture;

    // HRESULTs that mean SolidWorks is gone: SW-Agent's own class (SwAgent.Host ComErrors.IsDisconnect at SDK 690c698),
    // which is swcom.ComError's six plus RPC_E_CONNECTION_TERMINATED (0x8001000A) and CO_E_SERVER_EXEC_FAILURE
    // (0x80080005). SW-Agent reports a job that fails of one as sw_lost only when the COMException itself reaches it.
    private static readonly uint[] Lost =
        [0x80010007, 0x8001000A, 0x80010108, 0x80010012, 0x800706BA, 0x800706BE, 0x800706BF, 0x80080005];

    // RPC_E_SERVERFAULT: SolidWorks failed inside the call and kept running, damaged (SW-Agent ComErrors.ServerFault,
    // its issue #12). Not a disconnect, but SW-Agent marks that SolidWorks as needing a restart when the job fails of it.
    private const uint ServerFault = 0x80010105;

    private static readonly uint[] Busy = [0x80010001, 0x8001010A];

    // The first disconnect or server fault a call met. Once set, no further member is called on SolidWorks: every
    // wrapper refuses at once, and the entry rethrows this exception itself after the interpreter returns (SessionGone).
    private COMException? gone;

    private readonly ISldWorks app;
    private ModelDoc2? document;
    private readonly CancellationToken cancel;
    private CallLog log;

    // Python's _handles: a plan id -> the name a feature, axis or plane kept (string), or a record (a dictionary) for
    // a sketch, an entity or a feature. Records hold COM objects for this job only.
    private readonly Dictionary<string, object> handles = new(StringComparer.Ordinal);

    // A RefPlane handle -> what InsertRefPlane returned (swcom._plane_objects; GearSolidWorks.Special fills it).
    private readonly Dictionary<string, object> planeObjects = new(StringComparer.Ordinal);

    private string? openSketch;

    private readonly string? readTarget;

    // Whether OpenSketch has put AddToDB true / DisplayWhenAdded false on the part's SketchManager and nothing has put
    // them back yet (CloseSketch, OpenSketch's own refusal, or ResetSketchSettings after a failed step).
    private bool sketchSettingsChanged;

    /// <param name="app">ctx.Sw: the worker's SolidWorks.</param>
    /// <param name="document">ctx.Document: the part SW-Agent's gate made (part.build) or bound as the target
    /// (part.read); null when the route supplied none, which NewPart and UseDocument refuse with a sentence.</param>
    /// <param name="log">The build's call log; <see cref="Reads"/> takes what Python reads outside the build.</param>
    /// <param name="cancel">ctx.Cancel.</param>
    /// <param name="readTarget">A read's one target as SW-Agent's verified read binds it (params.targets:
    /// <c>doc:&lt;title&gt;</c> for an untitled part, its full Windows path for a saved one), for UseDocument when the
    /// route supplies no ctx.Document; null for a build.</param>
    internal GearSolidWorks(ISldWorks app, ModelDoc2? document, CallLog log, CancellationToken cancel, string? readTarget = null)
    {
        this.app = app ?? throw new ArgumentNullException(nameof(app));
        this.document = document;
        this.readTarget = readTarget;
        this.log = log ?? throw new ArgumentNullException(nameof(log));
        Calls = log;
        this.cancel = cancel;
    }

    /// <summary>The build's call log (what the Python build's call log is diffed against).</summary>
    internal CallLog Calls { get; }

    /// <summary>The read log: the revision, the user's preference, the read-back (M0's split, kept).</summary>
    internal CallLog Reads { get; } = new("readLog");

    /// <summary>
    /// The COM failure that ended SolidWorks' part in this job (a disconnect, or RPC_E_SERVERFAULT), or null. The
    /// interpreter catches every exception as a step's failure, so the entry rethrows this one, unwrapped, once the
    /// interpreter returns: SW-Agent tells sw_lost (and a faulted SolidWorks) from a failed step only by the
    /// COMException itself (ExtensionJobRunner.Execute, ComErrors.IsDisconnect, top level only).
    /// </summary>
    internal COMException? SessionGone => gone;

    /// <summary>The step the build was in when <see cref="SessionGone"/> was met.</summary>
    internal string SessionGoneAt { get; private set; } = "";

    /// <summary>The disconnect or server fault in <paramref name="x"/> or what it wraps, as SW-Agent's ComErrors
    /// reads one; null for every other failure.</summary>
    internal static COMException? SessionFault(Exception? x)
    {
        for (var depth = 0; x is not null && depth < 16; depth++)
        {
            if (x is COMException com)
            {
                var h = unchecked((uint)com.HResult);
                if (h == ServerFault || Lost.Contains(h))
                    return com;
            }
            x = x is AggregateException { InnerExceptions.Count: 1 } single ? single.InnerExceptions[0] : x.InnerException;
        }
        return null;
    }

    /// <summary>Notes a failure that may have ended SolidWorks' part in the job. Every catch site that does not rethrow
    /// what it caught calls this (through the wrappers, or directly for Kit's scopes).</summary>
    private void NoteGone(Exception x)
    {
        if (gone is null && SessionFault(x) is { } com)
        {
            gone = com;
            SessionGoneAt = log.Phase;
        }
    }

    /// <summary>Refuses at once when SolidWorks is gone or damaged, so nothing more is sent to it.</summary>
    private void RefuseIfGone(string member)
    {
        if (gone is not null)
        {
            throw new SolidWorksRefusalException(
                $"{member} was not called: SolidWorks was lost or failed inside an earlier call " +
                $"(0x{unchecked((uint)gone.HResult).ToString("X8", Invariant)}, at {(SessionGoneAt.Length > 0 ? SessionGoneAt : "the start")}).",
                gone);
        }
    }

    /// <summary>The document the job works in. A refusal when the gate supplied none.</summary>
    private ModelDoc2 doc => document ?? throw Refuse("SW-Agent's gate gave the job no document (ctx.Document is null).");

    /// <summary>Runs <paramref name="read"/> with its calls in the read log, then goes back to the log it was in.</summary>
    internal T InReadLog<T>(string phase, Func<T> read)
    {
        var saved = log;
        var savedPhase = Reads.Phase;
        log = Reads;
        Reads.Phase = phase;
        try
        {
            return read();
        }
        finally
        {
            Reads.Phase = savedPhase;
            log = saved;
        }
    }

    // -- units: the one place millimetres and degrees become what SolidWorks takes

    private static double M(double mm) => mm / 1000.0;

    // Degrees to radians the way swcom's math.radians computes them. CPython multiplies by one rounded constant,
    // degrees * (pi / 180) (Modules/mathmodule.c, degToRad); degrees * Math.PI / 180.0 rounds twice and can land one
    // unit in the last place away. It did on SOLIDWORKS 2026: helical's 13.586775433240762° twist reached
    // InsertCutSwept5 as 0.23713396603913034 against Python's 0.2371339660391303 (guard 1's named fault
    // csharp-rad-rounding, probe/results/csharp/m1/CALL-LOG-2026.md). Internal so GearGenerator.Worker.Tests can hold
    // it to math.radians bit for bit (RadiansTests).
    internal static double Rad(double degrees) => degrees * (Math.PI / 180.0);

    // -- the call wrappers (swcom.call, _read, _put; M0's C, V, P)

    /// <summary>
    /// A SolidWorks refusal (swcom.SolidWorksError): the step fails with this sentence. The refusal is remembered
    /// with the step it was made in and the calls made so far, so a failed job can show that step's calls
    /// (<see cref="StoppedStep"/>), also when no call errored and SolidWorks simply gave nothing back.
    /// </summary>
    private SolidWorksRefusalException Refuse(string sentence)
    {
        Remember(sentence);
        return new SolidWorksRefusalException(sentence);
    }

    /// <summary>A refusal of a call that raised: <see cref="Refuse(string)"/>, with what SolidWorks raised inside.</summary>
    private SolidWorksRefusalException Refuse(string sentence, Exception raised)
    {
        Remember(sentence);
        return new SolidWorksRefusalException(sentence, raised);
    }

    /// <summary>swcom.ComError's sentence: the member, what SolidWorks said, the HRESULT, what lost or busy means.</summary>
    private static string ComSentence(string member, Exception x)
    {
        var h = unchecked((uint)x.HResult);
        var said = (x.Message ?? "").Trim().TrimEnd('.');
        if (said.Length == 0)
            said = "no reason given";
        var tail = Lost.Contains(h) ? " SolidWorks may have closed or crashed."
            : h == ServerFault ? " SolidWorks failed inside the call and may be damaged; nothing more is sent to it in this job."
            : Busy.Contains(h) ? " SolidWorks was busy, perhaps with a dialog open; close it in SolidWorks and try again." : "";
        return $"SolidWorks did not complete {member}: {said} (0x{h.ToString("X8", Invariant)}).{tail}";
    }

    /// <summary>One member invoked (a call or a property read), logged; its failure becomes ComError's sentence.</summary>
    private T Call<T>(string member, Func<T> f, params object?[] args)
    {
        cancel.ThrowIfCancellationRequested();
        RefuseIfGone(member);
        var e = log.Entry("invoke", member, args);
        var t = System.Diagnostics.Stopwatch.GetTimestamp();
        try
        {
            var v = f();
            e["ms"] = CallLog.Ms(t);
            e["result"] = log.Plain(v, 0);
            e["error"] = null;
            return v;
        }
        catch (Exception x) when (x is not OperationCanceledException and not SolidWorksRefusalException)
        {
            e["ms"] = CallLog.Ms(t);
            e["error"] = CallLog.Error(x);
            NoteGone(x);
            throw Refuse(ComSentence(member, x), x);
        }
    }

    /// <summary>A member with nothing back (a void call).</summary>
    private void Invoke(string member, Action f, params object?[] args) => Call<object?>(member, () =>
    {
        f();
        return null;
    }, args);

    /// <summary>A property put (swcom._put): op "put", the value as its one argument, "setting X" in the sentence.</summary>
    private void Put(string member, object? value, Action f)
    {
        cancel.ThrowIfCancellationRequested();
        RefuseIfGone("setting " + member);
        var e = log.Entry("put", member, [value]);
        var t = System.Diagnostics.Stopwatch.GetTimestamp();
        try
        {
            f();
            e["ms"] = CallLog.Ms(t);
            e["error"] = null;
        }
        catch (Exception x) when (x is not OperationCanceledException and not SolidWorksRefusalException)
        {
            e["ms"] = CallLog.Ms(t);
            e["error"] = CallLog.Error(x);
            NoteGone(x);
            throw Refuse(ComSentence("setting " + member, x), x);
        }
    }

    // -- steps: which calls belong to the step a failed job stopped at (review finding 4)

    // Each refusal made, newest last: its sentence and the step span it was made in, up to the call before it.
    private readonly List<(string Sentence, StepSpan Span)> refusals = [];

    // The last step begun inside WithDimensionDialogOff's ops, as the ops left it. The interpreter returns from the
    // ops at the first refused op (swbuild._run), so a refusal the interpreter makes itself after a member returned (a
    // kept name that differs) belongs to this step.
    private StepSpan? opsLast;

    /// <summary>A step label: the member the interpreter called, filed on every call it makes.</summary>
    private void Step(string label) => log.BeginStep(label);

    private void Remember(string sentence)
    {
        refusals.Add((sentence, log.Current()));
        if (refusals.Count > 256)
            refusals.RemoveAt(0);
    }

    /// <summary>
    /// The step a failed job stopped in, with its calls up to where it stopped: the step whose refusal is the failure's
    /// sentence; else, for a refusal the interpreter made after an op's member returned, the last op's step; else the
    /// step the log was last in. Null when no call was logged at all.
    /// A build's failures are all made before its read-back, which can meet the same refusal again (a busy SolidWorks
    /// refuses every reading with the same sentence), so the build log's refusals are searched first, newest first,
    /// and the read log's only after them (a part.read has only the read log).
    /// </summary>
    internal StepSpan? StoppedStep(string stoppedAt, string sentence)
    {
        if (sentence.Length > 0)
        {
            foreach (var inBuild in new[] { true, false })
            {
                for (var i = refusals.Count - 1; i >= 0; i--)
                {
                    if (ReferenceEquals(refusals[i].Span.Log, Calls) == inBuild && refusals[i].Sentence == sentence)
                        return refusals[i].Span;
                }
            }
        }
        if (stoppedAt is not ("" or "the build" or "new part" or "the job") && opsLast is { } op)
            return op;
        // The build's last step (a build has moved on to its read-back by now); a part.read's, which has only reads.
        var last = Calls.Entries.Count > 0 ? Calls : log.Entries.Count > 0 ? log : null;
        return last?.Current();
    }

    // -- sentences (Python's repr and number formats, as swcom's sentences quote them)

    /// <summary>Python's repr of a string.</summary>
    private static string Q(string? s)
    {
        s ??= "";
        if (s.Contains('\'', StringComparison.Ordinal) && !s.Contains('"', StringComparison.Ordinal))
            return "\"" + s.Replace("\\", "\\\\", StringComparison.Ordinal) + "\"";
        return "'" + s.Replace("\\", "\\\\", StringComparison.Ordinal).Replace("'", "\\'", StringComparison.Ordinal) + "'";
    }

    /// <summary>Python's repr of a float.</summary>
    private static string Repr(double v)
    {
        var s = v.ToString("R", Invariant);
        if (s.Contains('E', StringComparison.Ordinal))
        {
            var parts = s.Split('E');
            var exponent = int.Parse(parts[1], Invariant);
            s = parts[0] + "e" + (exponent < 0 ? "-" : "+") + Math.Abs(exponent).ToString("00", Invariant);
        }
        else if (double.IsFinite(v) && !s.Contains('.', StringComparison.Ordinal))
        {
            s += ".0";
        }
        return s;
    }

    /// <summary>Python's {:.4f}.</summary>
    private static string F4(double v) => v.ToString("F4", Invariant);

    // -- the handle registry

    private Dictionary<string, object>? Record(string handle) =>
        handles.TryGetValue(handle, out var r) && r is Dictionary<string, object> d ? d : null;

    private void Keep(string handle, object? entity, string what, Dictionary<string, object> meta)
    {
        if (entity is null)
            throw Refuse($"SolidWorks would not draw {what} ({handle}).");
        meta["entity"] = entity;
        handles[handle] = meta;
    }

    /// <summary>Whether two COM references are one object (IUnknown identity).</summary>
    private static bool SameObject(object a, object b)
    {
        if (ReferenceEquals(a, b))
            return true;
        try
        {
            var pa = Marshal.GetIUnknownForObject(a);
            var pb = Marshal.GetIUnknownForObject(b);
            var same = pa == pb;
            Marshal.Release(pa);
            Marshal.Release(pb);
            return same;
        }
        catch (ArgumentException)
        {
            return false;
        }
    }
}
