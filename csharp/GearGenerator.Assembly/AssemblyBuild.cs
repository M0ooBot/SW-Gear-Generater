using System.Globalization;
using System.Text.Json.Nodes;
using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>
/// The interpreter of <c>assembly.build</c> and <c>assembly.edit</c> (PLAN-MCP §2.2): the port of <c>swbuild._run</c>'s
/// assembly runners (<c>_component</c>, <c>_fix</c>, <c>_unfix</c>, <c>_place</c>, <c>_mate</c>) and of
/// <c>_settle_sense</c>, over <see cref="IGearAssembly"/>. Every op in order inside SW-Agent's batch, stopping at the
/// first failure and leaving what was made (the job never cleans up: SW-Agent owns cleanup, §2.5); then the one
/// rebuild; then what Python judges is read (each mate's status and state, each turning gear's constrained status,
/// each frame); then, for a mesh, the turn test (<see cref="TurnTestRun"/>), judged here because it must be inside the
/// change.
/// </summary>
public static class AssemblyBuild
{
    /// <summary>Run one build or edit job. Never throws for a step that failed: that is a result that is not
    /// <see cref="AssemblyResult.Ok"/>. <see cref="OperationCanceledException"/> passes through (after the turn test's
    /// drive is put back), and so does a fault that is no refusal; <paramref name="started"/> is handed the result as
    /// soon as it exists, so a caller that receives the exception still has what was done and what failed.</summary>
    public static AssemblyResult Run(AssemblyJob job, IGearAssembly sw, CancellationToken cancel,
                                     Action<AssemblyResult>? started = null)
    {
        ArgumentNullException.ThrowIfNull(job);
        ArgumentNullException.ThrowIfNull(sw);
        var result = new AssemblyResult(job.Job, job.RequestKey);
        started?.Invoke(result);
        if (job.Hooks is { } hooks)
        {
            result.TestHooks = new JsonObject
            {
                ["wrongFlip"] = new JsonArray([.. hooks.WrongFlip.Select(n => (JsonNode)JsonValue.Create(n))]),
                ["applied"] = new JsonArray(),
                ["note"] = "DEVELOPMENT TEST HOOK: the named gear mates are left turning their gears the wrong way, so that the turn test must fail; this job cannot succeed.",
            };
        }
        sw.BeginJob();
        try
        {
            if (!Step(result, "connect", () => Gate(sw, result)) ||
                !Step(result, "the assembly", () => Adopt(sw, result, job)) ||
                !Bind(job, sw, result) ||
                !CheckFrames(job, sw, result) ||
                (job.Attachment is { } attachment && !Step(result, "the attachment faces", () => sw.BindAttachment(attachment))))
                return result;
            cancel.ThrowIfCancellationRequested();

            if (job.Plan.Ops.OfType<AddGlobalOp>().Any() &&
                !Step(result, "the Equation Manager", () => CheckEquationTargets(sw,
                    job.Plan.Ops.OfType<AddGlobalOp>().Select(op => op.Name)
                        .Concat(job.Plan.Ops.OfType<LinkDimensionOp>().Select(op => op.Dimension)))))
                return result;

            var made = new OrderedDictionary<string, string>(StringComparer.Ordinal);
            var gearOf = GearNames(job);
            var batched = Step(result, "the batch", () => sw.WithBatch(() => RunOps(job, sw, result, made, gearOf, cancel)));
            if (!batched || !result.Ok)
                return result;

            if (!Step(result, Describe.Op(new RebuildOp()), () =>
                {
                    result.Rebuilt = sw.Rebuild();
                    if (!result.Rebuilt)
                        throw new SolidWorksRefusalException("SolidWorks says the assembly did not rebuild cleanly.");
                    result.Done.Add("rebuilt");
                }))
                return result;

            if (!Step(result, "the mate check", () => ReadMates(job, sw, result, made)) ||
                !Step(result, "the frames", () => ReadFrames(job, sw, result)))
                return result;

            if (job.TurnTest is { } test)
                TurnTestRun.Run(test, sw, result, cancel);
            if (job.Hooks is not null && result.Ok)
            {
                result.Fail("the test hook", "TEST HOOK wrongFlip left " + string.Join(", ", job.Hooks.WrongFlip) +
                            " turning the gears the wrong way, and the turn test passed anyway, so it did not catch a wrong gear mate.");
            }
            return result;
        }
        finally
        {
            sw.EndJob();
        }
    }

    /// <summary><c>swbuild._gate</c>: SolidWorks 2024 (revision 32) or newer.</summary>
    internal static void Gate(IGearAssembly sw, AssemblyResult result)
    {
        result.Revision = sw.Revision;
        var major = result.Revision.Split('.')[0];
        if (!int.TryParse(major, NumberStyles.None, CultureInfo.InvariantCulture, out var m) || m < Jobs.Findings.MinimumMajor)
        {
            throw new JobRefusedException(
                $"SolidWorks {result.Revision} is older than SolidWorks 2024 (revision {Jobs.Findings.MinimumMajor}), which this library needs.");
        }
    }

    private static void Adopt(IGearAssembly sw, AssemblyResult result, AssemblyJob job)
    {
        result.Document = sw.UseAssembly(job.Job == AssemblyFindings.JobAssemblyBuild);
        if (result.Document.DocType != Jobs.Findings.DocAssembly)
            throw new SolidWorksRefusalException($"{result.Document.Title} is not an assembly, so the {job.Job} job cannot run on it.");
        result.Done.Add(job.Job == AssemblyFindings.JobAssemblyBuild
            ? $"new assembly {result.Document.Title}" : $"assembly {result.Document.Title}");
    }

    internal static bool Bind(AssemblyJob job, IGearAssembly sw, AssemblyResult result)
    {
        foreach (var (handle, component) in job.Components)
        {
            if (!Step(result, $"find {handle}", () =>
                {
                    sw.BindComponent(handle, component);
                    result.Components[handle] = component.Name;
                }))
                return false;
        }
        if (job.Components.Count != 0)
            result.Done.Add($"found {string.Join(", ", job.Components.Values.Select(c => c.Name))}");
        return true;
    }

    /// <summary>PLAN-MCP §2.2: "the mate job carries the frames it was judged on, and C# refuses when the live frames
    /// differ (the user moved something between)".</summary>
    private static bool CheckFrames(AssemblyJob job, IGearAssembly sw, AssemblyResult result)
    {
        foreach (var (handle, planned) in job.Frames)
        {
            if (!job.Components.TryGetValue(handle, out var component))
                continue;
            var moved = "";
            if (!Step(result, "the frames", () => moved = Frames.Moved(component.Name, planned, sw.ComponentFrame(handle))))
                return false;
            if (moved.Length != 0)
            {
                result.Fail("the frames", moved + ", so the checks were made on a component that is not where the box put it, and nothing is made; place it again.");
                return false;
            }
        }
        return true;
    }

    private static void RunOps(AssemblyJob job, IGearAssembly sw, AssemblyResult result,
                               OrderedDictionary<string, string> made, IReadOnlyDictionary<string, string> gearOf,
                               CancellationToken cancel)
    {
        foreach (var op in job.Plan.Ops)
        {
            if (op is NewAssemblyOp or RebuildOp)
                continue;
            cancel.ThrowIfCancellationRequested();
            var label = Describe.Op(op);
            try
            {
                result.Done.Add(RunOp(job, sw, op, result, made, gearOf));
            }
            catch (SolidWorksRefusalException exc)
            {
                result.Fail(label, exc.Message);
                if (op is MateOp mate)
                {
                    if (exc is SenseRefusedException)
                        result.MateProblems.Add(exc.Message);
                    else if (exc is MateRefusedException)
                        result.MateProblems.Add($"SolidWorks would not make the mate {AssemblyJobReader.MateName(mate)}.");
                }
                return;
            }
            catch (JobRefusedException exc)
            {
                result.Fail(label, exc.Message);
                return;
            }
            catch (Exception exc) when (exc is not OperationCanceledException)
            {
                result.Fail(label, Said(exc));
                return;
            }
        }
    }

    private static string RunOp(AssemblyJob job, IGearAssembly sw, Op op, AssemblyResult result,
                                OrderedDictionary<string, string> made, IReadOnlyDictionary<string, string> gearOf)
    {
        switch (op)
        {
            case AddComponentOp add:
            {
                var kept = sw.AddComponent(add.Id, add.Path, add.At);
                result.Features.Add(kept);
                result.Components[add.Id] = kept;
                result.CreatedComponents.Add(kept);
                return $"component {kept}";
            }
            case AddGlobalOp global:
                sw.AddGlobalVariable(global.Name, global.Expression);
                return Describe.Op(global);
            case LinkDimensionOp link:
                if (!result.Dimensions.TryGetValue(link.Dimension, out var dimension))
                    throw new SolidWorksRefusalException($"The mate dimension {PyText.Repr(link.Dimension)} was not found.");
                if (dimension != link.Dimension)
                    CheckEquationTargets(sw, [dimension]);
                sw.LinkDimension(dimension, link.Expression);
                return Describe.Op(link);
            case FixOp fix:
                sw.FixComponent(fix.Component);
                return $"fixed {fix.Component}";
            case UnfixOp unfix:
                sw.UnfixComponent(unfix.Component);
                return $"unfixed {unfix.Component}";
            case PlaceOp place:
                sw.PlaceComponent(place.Component, place.Rotation, place.At);
                return $"placed {place.Component}";
            case MateOp mate:
                return Mate(job, sw, mate, result, made, gearOf);
            default:
                throw new JobRefusedException($"The {op.Kind} step is not an assembly step.");
        }
    }

    private static void CheckEquationTargets(IGearAssembly sw, IEnumerable<string> targets)
    {
        var existing = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var row in sw.Equations())
        {
            if (PyText.SplitEquation(row.Text) is { } equation)
                existing.Add(equation.Name);
        }
        foreach (var target in targets)
        {
            if (existing.Contains(target))
                throw new SolidWorksRefusalException($"An existing equation already uses {PyText.Repr(target)}.");
        }
    }

    /// <summary><c>swbuild._mate</c>, then <c>_settle_sense</c> for a gear mate.</summary>
    private static string Mate(AssemblyJob job, IGearAssembly sw, MateOp op, AssemblyResult result,
                               OrderedDictionary<string, string> made, IReadOnlyDictionary<string, string> gearOf)
    {
        var bare = op.MateKind == "lock";
        var a = MateRef.Parse(op.A, bare, allowExternal: job.Attachment is not null);
        var b = MateRef.Parse(op.B, bare, allowExternal: job.Attachment is not null);
        var (kept, dim) = sw.AddMate(op.Id, op.MateKind, a, b, op.Value, op.Name, op.RatioA, op.RatioB, op.Flip);
        result.CreatedMates.Add(kept);
        made[op.Id] = kept;
        if (op.Name.Length > 0)
        {
            if (kept != op.Name)
            {
                throw new SolidWorksRefusalException(
                    $"SolidWorks named the mate {PyText.Repr(kept)} instead of {PyText.Repr(op.Name)}, so the equations that name it would break.");
            }
            result.Features.Add(kept);
        }
        else
        {
            result.Features.Add(kept);
        }
        if (Jobs.Findings.ValuedMates.Contains(op.MateKind))
        {
            if (dim.Length == 0)
                throw new SolidWorksRefusalException($"The {op.MateKind} mate {kept} has no dimension with its value.");
            result.Dimensions[$"D1@{AssemblyJobReader.MateName(op)}"] = $"{dim}@{kept}";
        }
        if (op.MateKind == "gear")
            SettleSense(job, sw, op, a, b, kept, result, gearOf);
        return $"mate {op.MateKind} {op.A} ~ {op.B}" + (op.Name.Length > 0 ? $" as {kept}" : "");
    }

    /// <summary><c>swbuild._settle_sense</c>: the gear mate just made read where probe ring_mate_sense read it (before
    /// any rebuild); wrong, made again with the other Flip and read again; wrong again, a mate problem naming it.</summary>
    internal static void SettleSense(AssemblyJob job, IGearAssembly sw, MateOp op, MateRef a, MateRef b, string kept,
                                     AssemblyResult result, IReadOnlyDictionary<string, string> gearOf)
    {
        if (!job.Senses.TryGetValue(AssemblyJobReader.MateName(op), out var sense) && !job.Senses.TryGetValue(kept, out sense))
            throw new SenseRefusedException($"The gear mate {kept} carries no sense, so which way it turns cannot be read; that is a fault in Gear Generator.");
        var ga = gearOf.GetValueOrDefault(a.Handle) ?? result.Components.GetValueOrDefault(a.Handle) ?? a.Handle;
        var gb = gearOf.GetValueOrDefault(b.Handle) ?? result.Components.GetValueOrDefault(b.Handle) ?? b.Handle;
        var title = result.Document?.Title ?? "";
        if (job.LeavesWrong(AssemblyJobReader.MateName(op)))
        {
            LeaveWrong(sw, op, a, b, kept, title, sense, ga, gb, result);
            return;
        }
        if (SenseRight(sw, op.Id, kept, title, sense, ga, gb))
        {
            result.Done.Add($"{kept} turns its gears as they mesh");
            return;
        }
        sw.RemakeGearMate(op.Id, a, b, op.RatioA, op.RatioB, !op.Flip);
        result.TurnedRound.Add(kept);
        if (!SenseRight(sw, op.Id, kept, title, sense, ga, gb))
        {
            throw new SenseRefusedException(
                $"SolidWorks turns the gears of the mate {kept} against the way they mesh, whichever way round the mate is made.");
        }
        result.Done.Add($"{kept} made again with the other Flip, and now turns its gears as they mesh");
    }

    /// <summary>
    /// The development bundle's wrong-Flip hook (<see cref="TestHooks"/>): the gear mate read as <see cref="SettleSense"/>
    /// reads it, and left turning its gears against their mesh. Read right, it is made again with the other Flip and
    /// must then read wrong (else the reading does not follow Flip, and the hook cannot do what it says: refused). Read
    /// wrong, it is not made again. Either way it is recorded, and no mate problem is written: the turn test must find it.
    /// </summary>
    private static void LeaveWrong(IGearAssembly sw, MateOp op, MateRef a, MateRef b, string kept, string title,
                                   SenseSpec sense, string gearA, string gearB, AssemblyResult result)
    {
        var remade = false;
        if (SenseRight(sw, op.Id, kept, title, sense, gearA, gearB))
        {
            sw.RemakeGearMate(op.Id, a, b, op.RatioA, op.RatioB, !op.Flip);
            result.TurnedRound.Add(kept);
            remade = true;
            if (SenseRight(sw, op.Id, kept, title, sense, gearA, gearB))
            {
                throw new SenseRefusedException(
                    $"TEST HOOK wrongFlip: SolidWorks reads the gear mate {kept} as turning its gears as they mesh with either Flip, so it cannot be left wrong.");
            }
        }
        var flip = remade ? !op.Flip : op.Flip;
        result.Done.Add(remade
            ? $"TEST HOOK wrongFlip: {kept} read right, made again with the other Flip and left turning its gears against their mesh"
            : $"TEST HOOK wrongFlip: {kept} reads against its mesh and is left so, not made again");
        if (result.TestHooks?["applied"] is JsonArray applied)
            applied.Add(new JsonObject { ["mate"] = kept, ["remade"] = remade, ["flip"] = flip });
    }

    /// <summary><c>swbuild._sense_read</c> over the reading: rule H (<see cref="RuleH.SenseReading"/>), a reading whose
    /// entities are not one along each gear's axis refused with the gears named (<c>_unreadable</c>).</summary>
    private static bool SenseRight(IGearAssembly sw, string handle, string name, string title, SenseSpec sense,
                                   string gearA, string gearB)
    {
        var reading = sw.ReadGearMate(handle);
        IReadOnlyList<IReadOnlyList<double>> axes =
            [[sense.AxisA.X, sense.AxisA.Y, sense.AxisA.Z], [sense.AxisB.X, sense.AxisB.Y, sense.AxisB.Z]];
        try
        {
            return RuleH.SenseReading(reading.Reverse, reading.Directions, axes, sense.SameSense,
                                      title.Length > 0 ? $"{name} in {title}" : name).Right;
        }
        catch (SenseUnreadableException exc)
        {
            throw new SenseRefusedException(Unreadable(name, exc, gearA, gearB));
        }
    }

    /// <summary><c>swbuild._unreadable</c>.</summary>
    private static string Unreadable(string name, SenseUnreadableException exc, string gearA, string gearB)
    {
        if (exc.Directions.Count != 2 || exc.Axes.Count != 2)
            return exc.Message;
        static bool Along(Vec3 d, Vec3 g) => Math.Abs(d.X * g.X + d.Y * g.Y + d.Z * g.Z) >= Jobs.Findings.EntityAlong;
        static string V(Vec3 v) => PyText.Vector([v.X, v.Y, v.Z]);
        var wanted = exc.Axes;
        var stray = exc.Directions.Where(d => !wanted.Any(g => Along(d, g))).Select(d => (Vec3?)d).FirstOrDefault();
        if (stray is { } s)
        {
            return $"SolidWorks reads an axis of the gear mate {name} as pointing {V(s)}, which is not along " +
                   $"{gearA}'s axis {V(wanted[0])} or {gearB}'s {V(wanted[1])}, so the mate does not hold the axes the " +
                   "gears were placed on, and nothing is guessed.";
        }
        var (gear, axis) = exc.Directions.All(d => Along(d, wanted[0])) ? (gearA, wanted[0]) : (gearB, wanted[1]);
        return $"SolidWorks reads both axes of the gear mate {name} as along {gear}'s axis {V(axis)}, where it should " +
               $"hold one along {gearA}'s and one along {gearB}'s, so the mate does not hold the axes the gears were " +
               "placed on, and nothing is guessed.";
    }

    /// <summary>The readings <c>swbuild._check_mates</c> judges (PLAN-MCP §2.2: C# reads, Python judges): each made
    /// mate's AddMate5 status, every mate's state, and the constrained status of each gear meant to turn.</summary>
    private static void ReadMates(AssemblyJob job, IGearAssembly sw, AssemblyResult result,
                                  OrderedDictionary<string, string> made)
    {
        var statuses = new JsonObject();
        foreach (var (_, name) in made)
        {
            var status = sw.MateStatus(name);
            statuses[name] = status is { } s ? JsonValue.Create(s) : null;
        }
        result.Read["mateStatuses"] = statuses;
        result.Mates.AddRange(sw.MateStates());
        var constrained = new JsonObject();
        foreach (var handle in TurningHandles(job))
            constrained[handle] = sw.ConstrainedStatus(handle);
        result.Read["constrained"] = constrained;
        result.Done.Add($"read {made.Count} mate status(es), {result.Mates.Count} mate state(s)");
    }

    /// <summary><c>swbuild._mated_handles</c> over the job's ops, then the gears a gear mate or the turn test names
    /// (which in an edit were unfixed by an earlier change): the components meant to turn.</summary>
    internal static List<string> TurningHandles(AssemblyJob job)
    {
        var last = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach (var op in job.Plan.Ops)
        {
            if (op is FixOp f)
                last[f.Component] = "fix";
            else if (op is UnfixOp u)
                last[u.Component] = "unfix";
        }
        var out_ = new List<string>();
        foreach (var mate in job.Plan.Ops.OfType<MateOp>())
        {
            var refs = mate.MateKind == "lock"
                ? new[] { mate.A, mate.B }
                : new[] { MateRef.Parse(mate.A, allowExternal: job.Attachment is not null).Handle,
                          MateRef.Parse(mate.B, allowExternal: job.Attachment is not null).Handle };
            foreach (var handle in refs)
            {
                var turning = last.TryGetValue(handle, out var state) ? state == "unfix"
                    : mate.MateKind == "gear" && job.Components.ContainsKey(handle);
                if (handle != AssemblyFindings.AssemblyRef && turning && !out_.Contains(handle))
                    out_.Add(handle);
            }
        }
        if (job.TurnTest is { } test)
        {
            foreach (var handle in test.Handles.Where(h => !out_.Contains(h)))
                out_.Add(handle);
        }
        return out_;
    }

    /// <summary>Each inserted component's frame after the rebuild, against the frame it was placed on: it must stand
    /// where it was put, up to a turn about its own axis (W5's <c>train_check</c> reads a mated train so); the turn is
    /// recorded for Python. Every component the job names is read and returned.</summary>
    private static void ReadFrames(AssemblyJob job, IGearAssembly sw, AssemblyResult result)
    {
        var frames = new JsonObject();
        var turns = new JsonObject();
        foreach (var (handle, planned) in job.Frames)
        {
            var read = sw.ComponentFrame(handle);
            frames[handle] = AssemblyResult.FrameJson(read);
            if (job.Components.ContainsKey(handle))
                continue;
            var name = result.Components.GetValueOrDefault(handle) ?? handle;
            if (job.Attachment is not null)
            {
                var distance = AttachmentSpec.Norm(AttachmentSpec.Sub(read.At, planned.At));
                var tilt = AttachmentSpec.Norm(AttachmentSpec.Cross(read.Axis, planned.Axis));
                if (!(distance <= AttachmentSpec.LengthToleranceMm) || !(tilt <= AttachmentSpec.DirectionTolerance) ||
                    !(AttachmentSpec.Dot(read.Axis, planned.Axis) > 0))
                {
                    result.Fail("the frames", $"{name} does not stand on the selected cylinder at the requested offset and orientation.");
                    return;
                }
            }
            var off = Math.Max(Math.Abs(read.At.X - planned.At.X), Math.Max(Math.Abs(read.At.Y - planned.At.Y), Math.Abs(read.At.Z - planned.At.Z)));
            var turn = Frames.TurnBetween(planned.Rotation, read.Rotation);
            if (!(off <= AssemblyFindings.PoseTolerance) || turn is null)
            {
                result.Fail("the frames", turn is null
                    ? $"{name} was tilted off its axis by its mates, so it does not stand where it was placed."
                    : $"{name} moved {Frames.Mm(off)} mm from where it was placed when it was mated.");
                continue;
            }
            turns[handle] = turn.Value * 180.0 / Math.PI + 0.0;
        }
        result.Read["frames"] = frames;
        result.Read["turnedSincePlacedDeg"] = turns;
    }

    /// <summary>handle -> gear id, where the job says it (the turn test's gears), for the sense sentences.</summary>
    private static Dictionary<string, string> GearNames(AssemblyJob job)
    {
        var out_ = new Dictionary<string, string>(StringComparer.Ordinal);
        if (job.TurnTest is { } test)
        {
            for (var i = 0; i < test.Handles.Count; i++)
                out_[test.Handles[i]] = test.Gears[i];
        }
        return out_;
    }

    /// <summary>One step outside the ops: true when it ran; false, with the failure recorded, when SolidWorks refused
    /// it (<c>swbuild._said</c> for anything that is not a sentence of ours).</summary>
    internal static bool Step(AssemblyResult result, string what, Action step)
    {
        try
        {
            step();
            return true;
        }
        catch (SolidWorksRefusalException exc)
        {
            result.Fail(what, exc.Message);
        }
        catch (JobRefusedException exc)
        {
            result.Fail(what, exc.Message);
        }
        catch (Exception exc) when (exc is not OperationCanceledException)
        {
            result.Fail(what, Said(exc));
        }
        return false;
    }

    /// <summary><c>swbuild._said</c> for an exception that is not a sentence of ours.</summary>
    internal static string Said(Exception exc)
    {
        var text = (exc.Message ?? "").Trim().TrimEnd('.');
        return $"it stopped on an unexpected {exc.GetType().Name}" + (text.Length > 0 ? $": {text}." : ".");
    }
}

/// <summary><c>swbuild._SenseRefused</c>: a gear mate SolidWorks turns against its mesh with either Flip, or whose
/// axes it reads otherwise than the plan placed them. A mate problem as well as the failure.</summary>
public sealed class SenseRefusedException : SolidWorksRefusalException
{
    public SenseRefusedException()
    {
    }

    public SenseRefusedException(string message) : base(message)
    {
    }

    public SenseRefusedException(string message, Exception innerException) : base(message, innerException)
    {
    }
}
