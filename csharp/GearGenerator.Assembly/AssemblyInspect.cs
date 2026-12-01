using System.Runtime.ExceptionServices;
using System.Text.Json.Nodes;
using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>
/// What <see cref="TurnTestRun"/> tells an inspection as the turn test runs (PLAN-MCP §2.8), so that interference is
/// checked where the train stands at the drive's start and after its step, inside the scope and before the drive is
/// set back, and the turn's frames are read into the reading. A refusal thrown from a callback is a failure of the turn
/// test (the drive is put back as for any other); nothing here may change the assembly beyond the selection.
/// </summary>
public interface ITurnTestWatch
{
    /// <summary>Step 2 done: the drive made, the assembly rebuilt, the train read where the drive holds it.</summary>
    void DriveMade(IReadOnlyDictionary<string, Frame> held);

    /// <summary>Step 3 done: the drive turned by the step, the assembly rebuilt, the train read.</summary>
    void Stepped(IReadOnlyDictionary<string, Frame> driven);

    /// <summary>Step 6: the train read back (null when it could not be), and whether the drive's global, its other
    /// equations and its mate are each gone (false where it could not be read).</summary>
    void Ended(IReadOnlyDictionary<string, Frame>? back, bool globalGone, bool equationGone, bool mateGone);
}

/// <summary>
/// The inspection jobs (PLAN-MCP §1.2 <c>gear_check</c>, §2.3, phase M4): <c>assembly.edit</c> carrying <c>inspect</c>
/// (interference only) and <c>assembly.turn</c> (the turn test on demand, with interference at its positions when
/// asked). Each runs under SW-Agent's live assembly edit with <c>expectNoNetChange</c>, so the whole change is in one
/// restoring scope (the entry refuses a job sent otherwise); the turn test opens its own nested scope as a mesh's does.
/// <list type="number">
/// <item>Find each box component by its <c>Name2</c> among the top-level ones. A train component not found, or
/// suppressed, stops the job before anything is changed.</item>
/// <item>Capture the user's selection pick by pick. One that could not be put back (no persistent reference) stops the
/// job before anything is changed: it is unsupported, not guessed.</item>
/// <item>Interference where the assembly stands; then the turn test (<see cref="TurnTestRun"/>, M2's own steps and
/// put-back), checking interference at the drive's start and after its step through <see cref="ITurnTestWatch"/>.
/// Each check clears the selection, or selects exactly the chosen components, and counts the selection again just
/// before it (SPEC/09 experiment 6: the check covers what is selected); a selection that is not what the check needs
/// fails the check instead of running it.</item>
/// <item>Whatever happened, with the job's cancellation held off: put the selection back, read it again and verify it
/// pick for pick (type, mark, same object). Not back is a failure of the job, so SW-Agent fails the change: its own
/// verification covers every other document's selection but not the edited assembly's.</item>
/// </list>
/// The C# reads and Python judges (<c>jobs/inspection.py</c>), except the turn, which is judged inside the change.
/// Nothing is made: a clean job leaves only what SolidWorks itself sets (the save flag, which SW-Agent reports).
/// </summary>
public static class AssemblyInspect
{
    /// <summary><c>swComponentSuppressionState_e.swComponentSuppressed</c>.</summary>
    public const int ComponentSuppressed = 0;

    /// <summary>Run one inspection job. Never throws for a step that failed; <see cref="OperationCanceledException"/>
    /// and a fault that is no refusal pass through after the selection was put back (and, in a turn, the drive);
    /// <paramref name="started"/> is handed the result as soon as it exists.</summary>
    public static AssemblyResult Run(AssemblyJob job, IGearAssembly sw, CancellationToken cancel,
                                     Action<AssemblyResult>? started = null)
    {
        ArgumentNullException.ThrowIfNull(job);
        ArgumentNullException.ThrowIfNull(sw);
        var spec = job.Inspection ?? throw new ArgumentException("The job carries no inspect section.", nameof(job));
        var result = new AssemblyResult(job.Job, job.RequestKey);
        var reading = new InspectionReading(job.TurnTest);
        result.Read["inspection"] = reading.ToJson();
        started?.Invoke(result);
        sw.BeginJob();
        try
        {
            if (sw is not IGearInspection ins)
            {
                result.Fail("the inspection", "This worker's SolidWorks layer does not implement the inspection reads (IGearInspection), so nothing was read or changed; that is a fault in Gear Generator.");
                return result;
            }
            if (!AssemblyBuild.Step(result, "connect", () => AssemblyBuild.Gate(sw, result)) ||
                !AssemblyBuild.Step(result, "the assembly", () => Adopt(sw, result)) ||
                !AssemblyBuild.Step(result, "find the box's components", () => Find(job, spec, ins, result, reading)) ||
                !result.Ok)
            {
                NotTurned(job, reading, result);
                return result;
            }
            cancel.ThrowIfCancellationRequested();

            var before = SelectionSnapshot.Empty;
            if (!AssemblyBuild.Step(result, "the selection", () => before = ins.CaptureSelection()))
            {
                NotTurned(job, reading, result);
                return result;
            }
            reading.SelectionBefore(before.Count);
            result.Done.Add(before.Count == 0 ? "nothing selected before the inspection"
                                              : $"the user's selection held: {before.Count} object(s), each with its persistent reference");

            ExceptionDispatchInfo? primary = null;
            try
            {
                Inspect(job, spec, ins, result, reading, cancel);
            }
            catch (Exception exc) when (!Faults.IsFatal(exc))
            {
                primary = ExceptionDispatchInfo.Capture(exc);
            }
            using (sw.HoldCancellation())
                PutSelectionBack(ins, before, result, reading);
            primary?.Throw();
            return result;
        }
        finally
        {
            result.Read["inspection"] = reading.ToJson();
            if (reading.Notes.Count != 0)
                result.Read["inspectionNotes"] = new JsonArray([.. reading.Notes.Select(n => (JsonNode)JsonValue.Create(n))]);
            sw.EndJob();
        }
    }

    private static void Adopt(IGearAssembly sw, AssemblyResult result)
    {
        result.Document = sw.UseAssembly(false);
        if (result.Document.DocType != Jobs.Findings.DocAssembly)
            throw new SolidWorksRefusalException($"{result.Document.Title} is not an assembly, so it cannot be inspected as one.");
        result.Done.Add($"assembly {result.Document.Title}");
    }

    /// <summary>Step 1: every box component by its <c>Name2</c>. Not found is a reading (Python says the check did not
    /// cover it); for the turn test's train and its drive's reference it stops the job.</summary>
    private static void Find(AssemblyJob job, InspectionSpec spec, IGearInspection ins, AssemblyResult result, InspectionReading reading)
    {
        var targets = spec.Targets(job.TurnTest);
        var presences = new Dictionary<string, ComponentPresence>(StringComparer.Ordinal);
        foreach (var c in spec.Components)
        {
            var p = ins.FindComponent(c.Handle, c.Name, targets.Contains(c.Handle) ? c.Identity : null, c.Path);
            presences[c.Handle] = p;
            reading.Component(c, p);
            if (p.Found)
                result.Components[c.Handle] = c.Name;
            else
                reading.Notes.Add($"{Label(c)} was not found by its name {c.Name}: {p.Detail.TrimEnd('.')}.");
        }
        result.Done.Add($"found {presences.Values.Count(p => p.Found)} of {spec.Components.Count} component(s) of the box by name");
        foreach (var handle in spec.Interference?.Components ?? [])
        {
            var c = spec.Component(handle)!;
            if (!presences[handle].Found)
                result.Fail("find the box's components", $"{Label(c)} could not be bound for the chosen-component check ({presences[handle].Detail}).");
        }
        if (job.TurnTest is not { } test)
            return;
        var train = test.Handles.ToList();
        if (test.Against.Kind != MateRefKind.AssemblyPlane && !train.Contains(test.Against.Handle))
            train.Add(test.Against.Handle);
        foreach (var handle in train)
        {
            var c = spec.Component(handle)!;
            var p = presences[handle];
            if (!p.Found)
                result.Fail("the turn test", $"{Label(c)} is not in the assembly as {c.Name} ({p.Detail.TrimEnd('.')}), so the train cannot be turned; nothing was changed.");
            else if (p.Suppression == ComponentSuppressed)
                result.Fail("the turn test", $"{Label(c)} ({c.Name}) is suppressed, so the train cannot be turned; nothing was changed.");
        }
    }

    /// <summary>Step 3: interference where the assembly stands, then the turn test with its moving checks.</summary>
    private static void Inspect(AssemblyJob job, InspectionSpec spec, IGearInspection ins, AssemblyResult result,
                                InspectionReading reading, CancellationToken cancel)
    {
        if (spec.Interference is { } ask && ask.Asks(InspectionFindings.AtStatic) &&
            !AssemblyBuild.Step(result, "interference where the assembly stands",
                                () => Check(ask, InspectionFindings.AtStatic, spec, ins, result, reading)))
        {
            NotTurned(job, reading, result);
            return;
        }
        if (job.TurnTest is not { } test)
            return;
        cancel.ThrowIfCancellationRequested();
        var watch = new Watch(test, spec, ins, result, reading);
        try
        {
            TurnTestRun.Run(test, ins, result, cancel, watch);
        }
        finally
        {
            if (!reading.DriveMade)
            {
                var why = result.Failures.Where(f => f.What == "the turn test").Select(f => f.Why).FirstOrDefault();
                reading.DriveNotMade(why ?? "the turn test stopped before its drive was made");
            }
        }
    }

    /// <summary>A turn asked for and never reached: the reading says so, with why, and that nothing of a drive was
    /// added.</summary>
    private static void NotTurned(AssemblyJob job, InspectionReading reading, AssemblyResult result)
    {
        if (job.TurnTest is null)
            return;
        var why = result.Failures.Count != 0 ? $"{result.Failures[0].What}: {result.Failures[0].Why}" : "the job stopped first";
        reading.DriveNotMade("The turn test was not reached: " + why);
    }

    /// <summary>One interference check at <paramref name="at"/>, its selection made and counted just before it. A
    /// selection that is not what the check needs is a refusal: the check is not run on it (SPEC/09 experiment 6).</summary>
    internal static void Check(InterferenceAsk ask, string at, InspectionSpec spec, IGearInspection ins, AssemblyResult result,
                               InspectionReading reading)
    {
        IReadOnlyList<string> selected = [];
        ins.ClearSelection();
        reading.MarkCleared();
        List<string> wanted = [];
        if (ask.Scope == InspectionFindings.ScopeComponents)
        {
            var missing = ask.Components.Where(h => !reading.Found(h)).Select(h => Label(spec.Component(h)!)).ToList();
            if (missing.Count != 0)
            {
                throw new SolidWorksRefusalException(
                    $"{string.Join(" and ", missing)} {(missing.Count == 1 ? "was" : "were")} not found by name, so the chosen components cannot be selected for the check {Where(at)}.");
            }
            wanted = [.. ask.Components.Select(h => spec.Component(h)!.Name)];
            selected = ins.SelectComponents(ask.Components);
        }
        var count = ins.SelectionCount();
        if (ask.Scope == InspectionFindings.ScopeAssembly && (count != 0 || selected.Count != 0))
        {
            throw new SolidWorksRefusalException(
                $"{count} object(s) were still selected after the selection was cleared, and SolidWorks checks only what is selected (SPEC/09 experiment 6), so the whole-assembly check {Where(at)} was not made.");
        }
        if (ask.Scope == InspectionFindings.ScopeComponents &&
            (!selected.Order(StringComparer.Ordinal).SequenceEqual(wanted.Order(StringComparer.Ordinal), StringComparer.Ordinal) || count != wanted.Count))
        {
            throw new SolidWorksRefusalException(
                $"SolidWorks holds {count} object(s) selected ({(selected.Count == 0 ? "no component" : string.Join(", ", selected))}) where exactly {string.Join(", ", wanted)} were to be, so the check of the chosen components {Where(at)} was not made.");
        }
        var read = ins.CheckInterference(ask.Options);
        reading.AddCheck(at, ask.Scope, count, selected, read);
        var off = ask.Options.Where(o => !read.OptionsSet.Contains(o)).Select(o => o.Name).ToList();
        if (off.Count != 0 || read.OptionsSet.Count != ask.Options.Count)
        {
            throw new SolidWorksRefusalException(
                $"The interference options read back {Where(at)} are not those set ({(off.Count != 0 ? string.Join(", ", off) : "a different list")}), so the check is not taken.");
        }
        result.Done.Add($"interference {Where(at)}: SolidWorks counted {read.Count}, listed {read.Items.Count}" +
                        (ask.Scope == InspectionFindings.ScopeComponents ? $", among {string.Join(", ", wanted)}" : ", over the whole assembly"));
    }

    /// <summary>Step 4: the selection selected again, read again and held to what was captured.</summary>
    private static void PutSelectionBack(IGearInspection ins, SelectionSnapshot before, AssemblyResult result, InspectionReading reading)
    {
        var trouble = "";
        int? after = null;
        var restored = false;
        try
        {
            var said = ins.RestoreSelection(before);
            var now = ins.CaptureSelection();
            after = now.Count;
            var differs = ins.SelectionDifference(before, now);
            restored = said.Length == 0 && differs.Length == 0;
            trouble = said.Length != 0 ? said : differs;
        }
        catch (Exception exc) when (!Faults.IsFatal(exc))
        {
            trouble = Faults.Reason(exc);
            try
            {
                after = ins.SelectionCount();
            }
            catch (Exception again) when (!Faults.IsFatal(again))
            {
                trouble += $"; the selection could not be counted either ({Faults.Reason(again)})";
            }
        }
        reading.SelectionAfter(restored, after);
        if (restored)
        {
            result.Done.Add(before.Count == 0 ? "nothing is selected after the inspection, as before"
                                              : $"the user's selection put back and verified: {before.Count} object(s), the same objects with the same marks, in order");
            return;
        }
        var counted = after is { } n ? $"{n}" : "an unknown number";
        result.Fail("the selection",
            $"The user's selection could not be put back after the inspection ({trouble.TrimEnd('.')}): {before.Count} object(s) were selected before and {counted} after. " +
            "The inspection is failed so that SW-Agent records the change as failed, not as one that changed nothing: its own check does not cover the edited assembly's selection.");
    }

    private static string Where(string at) => at switch
    {
        InspectionFindings.AtStatic => "where the assembly stands",
        InspectionFindings.AtDriveStart => "with the drive made, before the step",
        _ => "after the turn test's step",
    };

    private static string Label(InspectComponent c) => c.Gear.Length != 0 ? c.Gear : c.Handle;

    /// <summary>The inspection's side of the turn test.</summary>
    private sealed class Watch(TurnTestSpec test, InspectionSpec spec, IGearInspection ins, AssemblyResult result,
                               InspectionReading reading) : ITurnTestWatch
    {
        public void DriveMade(IReadOnlyDictionary<string, Frame> held)
        {
            reading.TurnStart(held, DriveAngle());
            if (spec.Interference is { } ask && ask.Asks(InspectionFindings.AtDriveStart))
                Check(ask, InspectionFindings.AtDriveStart, spec, ins, result, reading);
        }

        public void Stepped(IReadOnlyDictionary<string, Frame> driven)
        {
            reading.TurnStep(driven, DriveAngle());
            if (spec.Interference is { } ask && ask.Asks(InspectionFindings.AtDriveStep))
                Check(ask, InspectionFindings.AtDriveStep, spec, ins, result, reading);
        }

        public void Ended(IReadOnlyDictionary<string, Frame>? back, bool globalGone, bool equationGone, bool mateGone) =>
            reading.TurnEnd(back, globalGone, equationGone, mateGone);

        /// <summary>The drive's angle, degrees, as the Equation Manager evaluates the equation linking the drive mate's
        /// dimension to the global (<c>"D1@&lt;mate&gt;" = "&lt;global&gt;"</c>): what SolidWorks applied to the mate, not
        /// the number the job wrote. Null, with a note, when it cannot be read; the reading then says so and Python
        /// fails the turn as not shown.</summary>
        private double? DriveAngle()
        {
            var quoted = "\"" + test.GlobalName + "\"";
            try
            {
                foreach (var row in ins.Equations())
                {
                    if (PyText.SplitEquation(row.Text) is { } split && split.Name != test.GlobalName &&
                        row.Text.Contains(quoted, StringComparison.Ordinal))
                    {
                        if (double.IsFinite(row.Value))
                            return row.Value + 0.0;
                        reading.Notes.Add($"The drive's equation {row.Text} evaluated to {PyText.Repr(row.Value)}, which is not a number.");
                        return null;
                    }
                }
                reading.Notes.Add($"No equation links the drive mate to {quoted}, so the drive's angle was not read.");
            }
            catch (SolidWorksRefusalException exc)
            {
                reading.Notes.Add($"The drive's angle was not read: {exc.Message.TrimEnd('.')}.");
            }
            return null;
        }
    }
}
