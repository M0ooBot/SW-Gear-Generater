using System.Runtime.ExceptionServices;
using System.Text.Json.Nodes;
using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>
/// The turn test (PLAN-MCP §2.8), ported from probe tier 8's <c>_temporary_drive</c>, <c>_drive_measure</c> and
/// <c>_drop_drive</c> (src/gear_generator/probe/p8_motion.py:2756-2791) and judged as §2.8 says, inside the mesh's
/// change:
/// <list type="number">
/// <item>Enter SW-Agent's restoring scope (<see cref="IGearAssembly.WithRestoring"/>). Read every train gear's frame.</item>
/// <item>Add the global holding the drive's angle (the live angle between the driven gear's Top plane and the layout's
/// Right plane), and an angle mate between those planes at that angle, its dimension linked to the global: the three
/// added whole, with the job's cancellation held off between them. Rebuild; nothing may have moved.</item>
/// <item>Set the global to the start plus the step. Rebuild. Read every train gear's frame.</item>
/// <item>Set the global back. Rebuild.</item>
/// <item>Delete the drive's equations and the global, then the mate. Rebuild.</item>
/// <item>Every frame must be back to its step-1 reading; no equation naming the global and no mate named as the drive
/// may be left. Leave the scope: SW-Agent then requires the whole assembly as it was at step 0.</item>
/// </list>
/// Steps 4 to 6 run whatever happened in steps 2 and 3, with the job's cancellation held off
/// (<see cref="IGearAssembly.HoldCancellation"/>), and each catches every exception that is not fatal: SW-Agent's
/// restoring scope only checks and never repairs, and its cleanup keeps a mate an equation names and deletes no
/// equation, so a drive left behind by a cancel (a deadline, <c>sw_cancel</c>, a worker stop) could not be taken away
/// by anyone. When steps 2 or 3 stopped on something that is not a refusal of SolidWorks' (a cancellation, a fault),
/// that exception is rethrown once the drive is put back, so SW-Agent still records it as what ended the job; the
/// report, the failures and the put-back's own trace are written first, for an entry that wants them.
/// Each gear's turn is <see cref="Frames.TurnBetween"/> of its step-1 and step-3 rotations (<c>swbuild.turn_between</c>),
/// held to the kinematics by <see cref="TurnTestSpec.ToleranceRad"/>: to the expected turn itself where the drive's sense
/// was measured (<see cref="TurnTestSpec.DriveSenseMeasured"/>), else to its ratio times the drive's measured turn.
/// </summary>
public static class TurnTestRun
{
    /// <summary>The plan handle the drive mate is kept under (no op of a plan uses it).</summary>
    public const string DriveHandle = "turn-test-drive";

    /// <summary>What one run found and did, shared by its steps.</summary>
    private sealed class State
    {
        public List<string> Failures { get; } = [];
        public List<string> Left { get; } = [];
        public List<string> Trouble { get; } = [];
        public JsonArray PutBack { get; } = [];
        public bool Started { get; set; }
        public bool GlobalAdded { get; set; }
        public bool MateAttempted { get; set; }
        public string? DriveDimension { get; set; }
        public bool BackVerified { get; set; }
    }

    /// <summary>Run the test inside the restoring scope; the outcome is in <paramref name="result"/>'s failures and
    /// <see cref="AssemblyResult.TurnTest"/>. A refusal by SolidWorks is a failure; any other exception that is not
    /// fatal (a cancellation above all) is rethrown after the drive is put back and the report is written.
    /// <paramref name="watch"/>: an inspection's (M4) side of the test, told at the drive's start, after its step and
    /// at the end; a refusal it throws is a failure of the test, and the drive is put back as for any other.</summary>
    public static void Run(TurnTestSpec test, IGearAssembly sw, AssemblyResult result, CancellationToken cancel,
                           ITurnTestWatch? watch = null)
    {
        ArgumentNullException.ThrowIfNull(test);
        ArgumentNullException.ThrowIfNull(sw);
        ArgumentNullException.ThrowIfNull(result);
        var report = new JsonObject
        {
            ["drive"] = test.Drive,
            ["plannedStartDeg"] = test.StartDeg,
            ["stepDeg"] = test.StepDeg,
            ["driveSenseMeasured"] = test.DriveSenseMeasured,
        };
        result.TurnTest = report;
        var state = new State();
        ExceptionDispatchInfo? primary = null;
        try
        {
            sw.WithRestoring(() => Body(test, sw, report, state, watch, cancel));
        }
        catch (RestoringScopeException exc)
        {
            state.Failures.Add($"SW-Agent found the assembly changed when the turn test ended: {exc.Message}");
        }
        catch (SolidWorksRefusalException exc)
        {
            state.Failures.Add(exc.Message);
        }
        catch (Exception exc) when (!Faults.IsFatal(exc))
        {
            primary = ExceptionDispatchInfo.Capture(exc);
        }

        if (primary is { SourceException: var stopped })
        {
            report["interrupted"] = new JsonObject { ["type"] = stopped.GetType().Name, ["message"] = stopped.Message };
            state.Failures.Insert(0, $"The turn test was interrupted ({Faults.Reason(stopped)}); {PutBackSentence(state)}.");
        }
        report["left"] = Strings(state.Left);
        report["trouble"] = Strings(state.Trouble);
        report["putBack"] = state.PutBack;
        report["ok"] = state.Failures.Count == 0;
        report["failures"] = Strings(state.Failures);
        foreach (var failure in state.Failures)
            result.Fail("the turn test", failure);
        if (state.Failures.Count == 0)
            result.Done.Add($"turn test: {test.Drive} driven {Frames.Deg(test.StepDeg)}°, every gear of its train turned as the kinematics say and came back");
        primary?.Throw();
    }

    private static void Body(TurnTestSpec test, IGearAssembly sw, JsonObject report, State state, ITurnTestWatch? watch,
                             CancellationToken cancel)
    {
        var names = new Dictionary<string, string>(StringComparer.Ordinal);
        for (var i = 0; i < test.Handles.Count; i++)
            names[test.Handles[i]] = test.Gears[i];

        var before = Read(test, sw);
        var layout = sw.ComponentFrame(test.Against.Handle);
        var start = DriveAngle(before[test.DriveHandle], layout, test.Against.PlaneIndex);
        report["startDeg"] = start;
        var (lo, hi) = AssemblyFindings.DriveSeenDeg;
        var end = start + test.StepDeg;
        if (start < lo - AssemblyFindings.AngleSlack || start > hi + AssemblyFindings.AngleSlack ||
            end < lo - AssemblyFindings.AngleSlack || end > hi + AssemblyFindings.AngleSlack)
        {
            state.Failures.Add($"{test.Drive}'s drive would run from {Frames.Deg(start)}° to {Frames.Deg(end)}°, outside the " +
                               $"{Frames.Deg(lo)}°–{Frames.Deg(hi)}° the probes drove at, so the train is not turned. Pass " +
                               "turnTest: false, and turn the train by hand to check it.");
            return;
        }

        CheckDriveNames(test, sw);
        ExceptionDispatchInfo? interrupted = null;
        try
        {
            // 1-2: the drive, added whole. A cancel between AddMate5 and the mate's naming would leave an angle mate
            // under a name of SolidWorks' choosing; held off, the three calls are made or refused together.
            using (sw.HoldCancellation())
            {
                state.Started = true;
                sw.AddGlobalVariable(test.GlobalName, PyText.Literal(start));
                state.GlobalAdded = true;
                state.MateAttempted = true;
                KeptWithDimension mate;
                try
                {
                    mate = sw.AddMate(DriveHandle, "angle", test.DrivePlane, test.Against, start, test.MateName, 1.0, 1.0, false);
                }
                catch (SolidWorksRefusalException exc)
                {
                    throw new SolidWorksRefusalException(
                        $"The drive of the turn test could not be made ({exc.Message.TrimEnd('.')}), so the train cannot be " +
                        "turned; a train meant to be held is meshed with turnTest: false.");
                }
                if (mate.Kept != test.MateName)
                    throw new SolidWorksRefusalException($"SolidWorks named the drive mate {PyText.Repr(mate.Kept)} instead of {PyText.Repr(test.MateName)}.");
                if (mate.Dimension.Length == 0)
                    throw new SolidWorksRefusalException($"The drive mate {mate.Kept} has no dimension with its angle, so it cannot be driven.");
                var dimension = $"{mate.Dimension}@{mate.Kept}";
                state.DriveDimension = dimension;
                sw.LinkDimension(dimension, Quoted(test.GlobalName));
            }
            cancel.ThrowIfCancellationRequested();
            Rebuild(sw, "with the drive added", "the drive could not be made, or it over-defines the train (something in the train is fixed or fully mated); a train meant to be held is meshed with turnTest: false");
            var held = Read(test, sw);
            foreach (var handle in test.Handles)
            {
                var moved = Frames.Moved(names[handle], before[handle], held[handle], test.BackToleranceMm);
                if (moved.Length != 0)
                    state.Failures.Add($"Adding the drive moved the train: {moved.Replace(" since it was placed", "", StringComparison.Ordinal)}.");
            }
            if (state.Failures.Count == 0)
            {
                watch?.DriveMade(held);
                // 3: driven by the step.
                SetGlobal(sw, test.GlobalName, end);
                Rebuild(sw, "with the drive turned", "the train would not turn by the drive");
                var driven = Read(test, sw);
                sw.ObserveMotion();
                watch?.Stepped(driven);
                Judge(test, names, held, driven, report, state.Failures);
            }
        }
        catch (SolidWorksRefusalException exc)
        {
            state.Failures.Add(exc.Message);
        }
        catch (Exception exc) when (!Faults.IsFatal(exc))
        {
            interrupted = ExceptionDispatchInfo.Capture(exc);
        }

        // 4-6, whatever happened above, cancellation held off.
        using (sw.HoldCancellation())
        {
            PutBack(test, sw, start, state);
            Verify(test, sw, names, before, report, state, watch);
        }
        interrupted?.Throw();
    }

    /// <summary>Steps 4 and 5: the drive set back, its equations and global deleted (by their text, so one added but
    /// not read back goes too), the mate deleted wherever SolidWorks made it, one rebuild. Each step is tried alone.</summary>
    private static void PutBack(TurnTestSpec test, IGearAssembly sw, double start, State state)
    {
        if (!state.Started)
            return;
        if (state.GlobalAdded)
        {
            Try(state, "set the drive back", () =>
            {
                SetGlobal(sw, test.GlobalName, start);
                Rebuild(sw, "with the drive set back", "the train would not turn back");
            });
        }
        Try(state, "delete the drive's equations", () => DeleteEquations(sw, test.GlobalName, state.DriveDimension));
        if (state.MateAttempted)
        {
            Try(state, $"delete the drive mate {test.MateName}", () =>
            {
                if (sw.KeepsMate(DriveHandle))
                    sw.DeleteMate(DriveHandle);
            });
        }
        Try(state, "rebuild with the drive taken away", () => Rebuild(sw, "with the drive taken away", "the assembly would not rebuild"));
    }

    /// <summary>Step 6: every gear back, nothing of the drive left. What cannot be read is a failure: whether the
    /// assembly is as it was is then not known.</summary>
    private static void Verify(TurnTestSpec test, IGearAssembly sw, Dictionary<string, string> names,
                               Dictionary<string, Frame> before, JsonObject report, State state, ITurnTestWatch? watch)
    {
        Dictionary<string, Frame>? after = null;
        if (Try(state, "read the train back", () => after = Read(test, sw)) && after is not null)
        {
            var back = new JsonObject();
            foreach (var handle in test.Handles)
            {
                var moved = Frames.Moved(names[handle], before[handle], after[handle], test.BackToleranceMm);
                back[names[handle]] = moved.Length == 0;
                if (moved.Length != 0)
                    state.Failures.Add($"{names[handle]} did not come back after the turn test: {moved.Replace(" since it was placed", "", StringComparison.Ordinal)}.");
            }
            report["back"] = back;
            state.BackVerified = back.All(p => p.Value?.GetValue<bool>() == true);
        }
        else
        {
            state.Failures.Add($"The train could not be read back after the turn test, so whether every gear came back is not known ({state.Trouble[^1]}).");
        }
        if (!state.Started)
        {
            watch?.Ended(after, true, true, true);
            return;
        }
        var known = true;
        bool globalLeft = false, equationLeft = false, mateLeft = false;
        var equationsRead = Try(state, "read the Equation Manager after the turn test", () =>
        {
            foreach (var row in sw.Equations().Where(row => UsesDriveName(row.Text, test)))
            {
                state.Left.Add($"the equation {row.Text}");
                if (PyText.SplitEquation(row.Text) is { } split && SameName(split.Name, test.GlobalName))
                    globalLeft = true;
                else
                    equationLeft = true;
            }
        });
        known &= equationsRead;
        var matesRead = Try(state, "read the mates after the turn test", () =>
        {
            if (sw.MateStates().Any(m => SameName(m.Name, test.MateName)) || sw.KeepsMate(DriveHandle))
            {
                state.Left.Add($"the drive mate {test.MateName}");
                mateLeft = true;
            }
        });
        known &= matesRead;
        // What could not be read is not reported gone.
        watch?.Ended(after, equationsRead && !globalLeft, equationsRead && !equationLeft, matesRead && !mateLeft);
        if (state.Left.Count != 0)
        {
            var why = state.Trouble.Count != 0 ? $" ({string.Join("; ", state.Trouble)})" : "";
            state.Failures.Add($"The turn test's drive was not fully taken away: {string.Join(" and ", state.Left)} remain{(state.Left.Count == 1 ? "s" : "")}{why}.");
        }
        else if (!known)
        {
            state.Failures.Add($"Whether the turn test's drive was fully taken away is not known: {string.Join("; ", state.Trouble)}.");
        }
    }

    private static string PutBackSentence(State state)
    {
        if (!state.Started)
            return "nothing of the drive had been added";
        if (state.Left.Count != 0)
            return $"the drive was put back as far as it would go, and {string.Join(" and ", state.Left)} remain{(state.Left.Count == 1 ? "s" : "")}";
        if (state.Trouble.Count != 0)
            return $"the drive was put back with trouble: {string.Join("; ", state.Trouble)}";
        return state.BackVerified
            ? "the drive was taken away and every gear of the train read back where it was"
            : "the drive was taken away";
    }

    /// <summary>The measured turn of each gear against the kinematics (PLAN-MCP §2.8, "The judgement is inside the
    /// job").</summary>
    internal static void Judge(TurnTestSpec test, IReadOnlyDictionary<string, string> names,
                               IReadOnlyDictionary<string, Frame> held, IReadOnlyDictionary<string, Frame> driven,
                               JsonObject report, List<string> failures)
    {
        var measured = new Dictionary<string, double?>(StringComparer.Ordinal);
        foreach (var handle in test.Handles)
        {
            var a = held[handle];
            var b = driven[handle];
            var off = Math.Max(Math.Abs(b.At.X - a.At.X), Math.Max(Math.Abs(b.At.Y - a.At.Y), Math.Abs(b.At.Z - a.At.Z)));
            var turn = Frames.TurnBetween(a.Rotation, b.Rotation);
            measured[handle] = off <= test.BackToleranceMm ? turn : null;
            if (turn is null)
                failures.Add($"{names[handle]} tilted when the train was driven, so it did not turn about its own axis.");
            else if (!(off <= test.BackToleranceMm))
                failures.Add($"{names[handle]} moved {Frames.Mm(off)} mm off its axis when the train was driven.");
        }
        var gears = new JsonArray();
        report["gears"] = gears;
        if (measured.Values.Any(v => v is null))
            return;
        var step = test.StepDeg * Math.PI / 180.0;
        var drive = measured[test.DriveHandle]!.Value;
        if (!test.DriveSenseMeasured && Math.Abs(Math.Abs(drive) - Math.Abs(step)) > test.ToleranceRad)
        {
            failures.Add($"{test.Drive} turned {Frames.Deg(Degrees(drive))}° for a drive of {Frames.Deg(test.StepDeg)}°, so the drive did not turn it by its step.");
        }
        foreach (var handle in test.Handles)
        {
            var gear = names[handle];
            var got = measured[handle]!.Value;
            var wantDeg = test.DriveSenseMeasured ? test.ExpectedDeg[gear] : test.Ratio[gear] * Degrees(drive);
            var want = wantDeg * (Math.PI / 180.0);
            var miss = Math.Abs(Math.IEEERemainder(got - want, 2.0 * Math.PI));
            var distinguishable = IsDiscriminating(wantDeg);
            var ok = distinguishable && miss <= test.ToleranceRad;
            gears.Add(new JsonObject
            {
                ["gear"] = gear,
                ["handle"] = handle,
                ["measuredDeg"] = Degrees(got),
                ["expectedDeg"] = double.IsFinite(wantDeg) ? wantDeg : (double?)null,
                ["ok"] = ok,
            });
            if (!distinguishable)
                failures.Add(AmbiguousTurn(gear, wantDeg));
            else if (!ok)
            {
                var way = Math.Sign(got) != Math.Sign(want) && Math.Abs(want) > test.ToleranceRad ? " (the wrong way)" : "";
                failures.Add($"{gear} turned {Frames.Deg(Degrees(got))}° where the kinematics say {Frames.Deg(Degrees(want))}° " +
                             $"for {test.Drive}'s {Frames.Deg(test.StepDeg)}°{way}.");
            }
        }
    }

    // Two frames cannot tell a near-whole turn from standing still or a near-half turn from its reverse.
    internal static bool IsDiscriminating(double expectedDeg) =>
        double.IsFinite(expectedDeg) &&
        Math.Abs(Math.IEEERemainder(expectedDeg, 360.0)) > AssemblyFindings.TurnDiscriminationDeg &&
        Math.Abs(Math.IEEERemainder(expectedDeg, 180.0)) > AssemblyFindings.TurnDiscriminationDeg / 2.0;

    internal static string AmbiguousTurn(string gear, double expectedDeg) =>
        $"{gear} is expected to turn {Frames.Deg(expectedDeg)}°, which two frames cannot distinguish from standing " +
        "still or turning the other way. Choose another turnTestDeg.";

    /// <summary>The angle, degrees, between the driven gear's Top plane and the layout's Nth plane, as the drive mate
    /// holds it: between the gear's own +Y and the layout plane's normal (<c>assembly_plan._drive_angle</c>, which reads
    /// the layout at the assembly's origin: its Right plane's normal is world +X). The layout's planes in tree order
    /// are Front, Top, Right (+Z, +Y, +X).</summary>
    internal static double DriveAngle(Frame gear, Frame layout, int plane)
    {
        var normal = plane switch
        {
            1 => layout.Axis,
            2 => layout.OwnY,
            3 => layout.OwnX,
            _ => throw new SolidWorksRefusalException($"The layout part's plane {plane} is not one of its three standard planes, so the drive's angle cannot be read."),
        };
        var y = gear.OwnY;
        var dot = Math.Clamp(y.X * normal.X + y.Y * normal.Y + y.Z * normal.Z, -1.0, 1.0);
        return Math.Acos(dot) * 180.0 / Math.PI;
    }

    private static Dictionary<string, Frame> Read(TurnTestSpec test, IGearAssembly sw)
    {
        var out_ = new Dictionary<string, Frame>(StringComparer.Ordinal);
        foreach (var handle in test.Handles)
            out_[handle] = sw.ComponentFrame(handle);
        return out_;
    }

    private static void Rebuild(IGearAssembly sw, string when, string why)
    {
        if (!sw.Rebuild())
            throw new SolidWorksRefusalException($"SolidWorks says the assembly did not rebuild {when}: {why}.");
    }

    private static void CheckDriveNames(TurnTestSpec test, IGearAssembly sw)
    {
        if (sw.KeepsMate(DriveHandle) || sw.MateStates().Any(m => SameName(m.Name, test.MateName)))
            throw new SolidWorksRefusalException($"The turn test's drive mate name {PyText.Repr(test.MateName)} is already in use.");
        foreach (var row in sw.Equations())
        {
            if (UsesDriveName(row.Text, test))
                throw new SolidWorksRefusalException($"The turn test's drive names are already in use in the equation {row.Text}.");
        }
    }

    private static bool UsesDriveName(string equation, TurnTestSpec test)
    {
        var fields = equation.Split('"');
        for (var i = 1; i + 1 < fields.Length; i += 2)
        {
            var name = fields[i];
            if (SameName(name, test.GlobalName) || SameName(name, test.MateName))
                return true;
            // A qualified dimension is named dimension@feature, optionally followed by @document.
            var separator = name.IndexOf('@');
            if (separator >= 0)
            {
                var featureAndDocument = name[(separator + 1)..];
                if (SameName(featureAndDocument, test.MateName) ||
                    featureAndDocument.StartsWith(test.MateName + "@", StringComparison.OrdinalIgnoreCase))
                    return true;
            }
        }
        return false;
    }

    /// <summary>The global's equation replaced (<c>findings.EQUATION_SET_ROUTE</c>), found by its name.</summary>
    private static void SetGlobal(IGearAssembly sw, string name, double value)
    {
        var rows = sw.Equations();
        for (var i = 0; i < rows.Count; i++)
        {
            if (PyText.SplitEquation(rows[i].Text) is { } split && SameName(split.Name, name))
            {
                sw.SetEquation(i, PyText.EquationText(name, PyText.Literal(value)));
                return;
            }
        }
        throw new SolidWorksRefusalException($"The global {PyText.Repr(name)} is not in the assembly's Equation Manager any more, so the drive cannot be set.");
    }

    /// <summary>Remove the two rows the drive can add, link first. Match the left sides even if Add2 wrote a row
    /// and its read back threw. Equations that only refer to the drive are not ours to delete.</summary>
    private static void DeleteEquations(IGearAssembly sw, string name, string? dimension)
    {
        var rows = sw.Equations();
        for (var i = rows.Count - 1; i >= 0; i--)
        {
            if (PyText.SplitEquation(rows[i].Text) is { } split &&
                (SameName(split.Name, name) || SameName(split.Name, dimension)))
                sw.DeleteEquation(i);
        }
    }

    private static bool SameName(string a, string? b) => string.Equals(a, b, StringComparison.OrdinalIgnoreCase);

    /// <summary>One put-back or read-back step, alone: true when it ran; false, with the trouble and its trace
    /// written, when anything that is not fatal stopped it (a refusal, a fault, even a cancellation).</summary>
    private static bool Try(State state, string what, Action step)
    {
        try
        {
            step();
            state.PutBack.Add(new JsonObject { ["step"] = what, ["ok"] = true });
            return true;
        }
        catch (Exception exc) when (!Faults.IsFatal(exc))
        {
            var reason = Faults.Reason(exc);
            state.Trouble.Add($"could not {what}: {reason}");
            state.PutBack.Add(new JsonObject { ["step"] = what, ["ok"] = false, ["type"] = exc.GetType().Name, ["error"] = reason });
            return false;
        }
    }

    private static JsonArray Strings(IEnumerable<string> items) => new([.. items.Select(l => (JsonNode)JsonValue.Create(l))]);

    private static string Quoted(string name) => "\"" + name + "\"";

    private static double Degrees(double radians) => radians * 180.0 / Math.PI + 0.0;
}
