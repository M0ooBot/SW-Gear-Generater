using System.Globalization;

namespace GearGenerator.Jobs;

/// <summary>
/// A <c>part.build</c>: the port of <c>swbuild.build</c> for a part (swbuild.py:635-755), as
/// <c>_build_in_job</c> reports it (a raise before the document exists comes back as a failed result, never thrown),
/// with <c>_run</c>, every part runner and <c>_verify</c>, over <see cref="IGearSolidWorks"/>. Three changes, each
/// SW-Agent's (PLAN-MCP §2.2-§2.4): the part is the one the gate made (<see cref="IGearSolidWorks.NewPart"/> adopts
/// it); the dimension dialog is kept away by <see cref="IGearSolidWorks.WithDimensionDialogOff"/> around the ops;
/// the build never saves (a <c>SaveAs</c> is refused by the reader). After the build, the read-back
/// (<see cref="Readings"/>) reads what the comparison and the agent need.
/// </summary>
public static class PartBuild
{
    /// <summary>Build <paramref name="job"/>'s plan. Throws only <see cref="OperationCanceledException"/>.</summary>
    public static PartBuildOutcome Run(GearJob job, IGearSolidWorks sw, CancellationToken cancel)
    {
        ArgumentNullException.ThrowIfNull(job);
        ArgumentNullException.ThrowIfNull(sw);
        if (job.Job != Findings.JobPartBuild)
        {
            throw new ArgumentException($"PartBuild runs a {Findings.JobPartBuild} job, not {job.Job}.", nameof(job));
        }
        var plan = job.Plan;
        var result = new BuildResult { Kind = plan.Kind, Recipe = plan.Recipe };
        result.Manual.AddRange(plan.ManualSteps().Select(step => step.Text));

        // swbuild._gate: SolidWorks 2024 or newer. A raise here is _build_in_job's "new part" failure.
        var revision = "";
        try
        {
            revision = sw.Revision ?? "";
            if (!MeetsMinimum(revision))
            {
                throw new SolidWorksRefusalException(
                    $"Building needs SolidWorks {Findings.MinimumMajor + Findings.YearOffset} or newer.");
            }
        }
        catch (Exception exc) when (exc is not OperationCanceledException)
        {
            return NotMade(job, result, revision, exc);
        }

        var made = false;
        try
        {
            sw.BeginBuild();
        }
        catch (Exception exc) when (exc is not OperationCanceledException)
        {
            return NotMade(job, result, revision, exc);
        }
        try
        {
            var document = sw.NewPart(((NewPartOp)plan.Ops[0]).Template);
            AdoptedPart(document);
            result.Document = document.Title;
            result.Path = document.Path;
            result.Done.Add($"new part {document.Title}");
            made = true;
            try
            {
                cancel.ThrowIfCancellationRequested();
                var trig = sw.DetectTrigUnits();
                if (trig != Findings.Degrees && trig != Findings.Radians)
                {
                    throw new SolidWorksRefusalException(
                        $"The trig units were read as {PyText.Repr(trig)}, which is neither degrees nor radians.");
                }
                result.Trig = trig;
                result.Done.Add($"trig units measured: {trig}");
                RunOps(sw, plan, result, cancel);
                result.Rebuilt = sw.Rebuild();
                Verify(sw, job, result);
            }
            catch (Exception exc) when (exc is not OperationCanceledException)
            {
                // The document is made: every problem is now a failure (swbuild.build, B1).
                result.Failures.Add(("the build", Said(exc)));
                if (result.StoppedAt.Length == 0)
                {
                    result.StoppedAt = "the build";
                }
            }
        }
        catch (Exception exc) when (exc is not OperationCanceledException && !made)
        {
            // new_part raised: _build_in_job's failed result, the document never made.
            EndBuild(sw, result);
            return NotMade(job, result, revision, exc);
        }
        catch (OperationCanceledException)
        {
            EndBuild(sw, result);
            throw;
        }
        EndBuild(sw, result);

        var readBack = Readings.Take(sw, plan, cancel);
        return new PartBuildOutcome(job, result, readBack, revision, made: true);
    }

    /// <summary><c>end_build</c>, in the place of Python's <c>finally</c>. A raise from it is not lost: it is a failure
    /// of its own (Python's would have replaced whatever was being reported).</summary>
    private static void EndBuild(IGearSolidWorks sw, BuildResult result)
    {
        try
        {
            sw.EndBuild();
        }
        catch (Exception exc) when (exc is not OperationCanceledException)
        {
            result.Failures.Add(("the end of the build", Said(exc)));
        }
    }

    /// <summary><c>_build_in_job</c>'s result for a raise before the document existed: the failure named
    /// <c>"new part"</c>, the manual steps kept, nothing else.</summary>
    private static PartBuildOutcome NotMade(GearJob job, BuildResult result, string revision, Exception exc)
    {
        var failed = new BuildResult { Kind = result.Kind, Recipe = result.Recipe, StoppedAt = "new part" };
        failed.Manual.AddRange(result.Manual);
        failed.Failures.Add(("new part", Said(exc)));
        failed.Failures.AddRange(result.Failures);   // an end_build failure, if there was one
        return new PartBuildOutcome(job, failed, readBack: null, revision, made: false);
    }

    /// <summary>What the gate handed over must be a new part: a part (<c>GetType</c> 1), not yet saved.</summary>
    private static void AdoptedPart(DocumentInfo document)
    {
        if (document is null)
        {
            throw new SolidWorksRefusalException("SW-Agent's gate gave the job no new part.");
        }
        if (document.DocType != Findings.DocPart)
        {
            throw new SolidWorksRefusalException(
                $"The gate's new document {document.Title} is of type {PyText.Int(document.DocType)}, not a part.");
        }
        if (document.Path.Length > 0)
        {
            throw new SolidWorksRefusalException(
                $"The gate's document {document.Title} is already saved at {document.Path}, so it is not a new part, " +
                "and a job builds only into a new one.");
        }
    }

    /// <summary><c>swcom.meets_minimum</c> over <c>RevisionNumber</c>'s text: its first number at least
    /// <see cref="Findings.MinimumMajor"/>.</summary>
    public static bool MeetsMinimum(string revision)
    {
        var head = (revision ?? "").Split('.')[0].Trim();
        return int.TryParse(head, NumberStyles.None, CultureInfo.InvariantCulture, out var major)
               && major >= Findings.MinimumMajor;
    }

    // -- _run -----------------------------------------------------------------------------------------------------

    /// <summary><c>swbuild._run</c>: every op after <c>NewPart</c> in order, inside the rebuild hold and the
    /// dimension-dialog scope, stopping at the first refusal. <c>ManualStep</c> and <c>Rebuild</c> are counted or
    /// done around the loop. Any other exception passes out to <see cref="Run"/>'s catch ("the build").</summary>
    private static void RunOps(IGearSolidWorks sw, BuildPlan plan, BuildResult result, CancellationToken cancel)
    {
        sw.SetRebuildSuppressed(true);
        try
        {
            sw.WithDimensionDialogOff(() =>
            {
                for (var i = 1; i < plan.Ops.Count; i++)
                {
                    cancel.ThrowIfCancellationRequested();
                    var op = plan.Ops[i];
                    if (op is ManualStepOp or RebuildOp)
                    {
                        continue;
                    }
                    try
                    {
                        result.Done.Add(RunOp(sw, op, result));
                    }
                    catch (SolidWorksRefusalException exc)
                    {
                        var label = Describe.Op(op, result.Trig);
                        result.Failures.Add((label, exc.Message));
                        result.StoppedAt = label;
                        return;
                    }
                }
            });
        }
        finally
        {
            sw.SetRebuildSuppressed(false);
        }
    }

    /// <summary>One op, as swbuild's runner for it: what it did, as one line of the log.</summary>
    internal static string RunOp(IGearSolidWorks sw, Op op, BuildResult result)
    {
        var trig = result.Trig;
        switch (op)
        {
            case AddGlobalOp o:
                sw.AddGlobalVariable(o.Name, Describe.ExpressionFor(o, trig));
                return $"global \"{o.Name}\"";
            case LinkDimensionOp o:
            {
                // A dimension SolidWorks named for itself (a mate's D1) is linked by what it kept.
                var dimension = result.Dimensions.TryGetValue(o.Dimension, out var kept) ? kept : o.Dimension;
                sw.LinkDimension(dimension, Describe.ExpressionFor(o, trig));
                return $"link \"{dimension}\"";
            }
            case AxisOp o:
                Kept(result, "axis", o.Name, sw.InsertAxis(o.Id, o.Name, o.First, o.Second));
                return $"axis {o.Name}";
            case LineAxisOp o:
                Kept(result, "axis", o.Name, sw.LineAxis(o.Id, o.Name, o.Point, o.Direction, o.Length));
                return $"axis {o.Name} on {o.Sketch}";
            case OpenSketchOp o:
                sw.OpenSketch(o.Id, o.Plane);
                return $"sketch {o.Id} opened on plane {o.Plane}";
            case CircleOp o:
                sw.SketchCircle(o.Id, o.Centre, o.Radius, o.Construction);
                return $"circle {o.Id}";
            case ArcOp o:
                sw.SketchArc(o.Id, o.Centre, o.Start, o.End, o.Direction, o.Construction);
                return $"arc {o.Id}";
            case LineOp o:
                sw.SketchLine(o.Id, o.Start, o.End, o.Construction);
                return $"line {o.Id}";
            case PointOp o:
                sw.SketchPoint(o.Id, o.At);
                return $"point {o.Id}";
            case EquationCurveOp o:
                sw.SketchEquationCurve(o.Id, o.X, o.Y, o.T1, o.T2, o.Start, o.End);
                return $"curve {o.Id}";
            case RelationOp o:
            {
                var note = sw.AddRelation(o.RelationKind, o.Refs) ?? "";
                return $"{o.RelationKind} {string.Join(" ", o.Refs)}" + (note.Length > 0 ? $" ({note})" : "");
            }
            case DimensionOp o:
            {
                var kept = sw.Dimension(o.Name, o.Refs, o.At);
                if (kept != o.Name)
                {
                    throw new SolidWorksRefusalException(
                        $"SolidWorks named the dimension {PyText.Repr(kept)} instead of {PyText.Repr(o.Name)}.");
                }
                result.Dimensions[o.Name] = kept;
                return $"dimension {o.Name}";
            }
            case CloseSketchOp o:
            {
                var kept = sw.CloseSketch(o.Id, o.Name);
                Kept(result, "sketch", o.Name, kept);
                foreach (var planned in result.Dimensions.Keys.Where(k => !k.Contains('@', StringComparison.Ordinal)).ToList())
                {
                    var value = result.Dimensions[planned];
                    result.Dimensions.Remove(planned);
                    result.Dimensions[$"{planned}@{kept}"] = $"{value}@{kept}";
                }
                return $"sketch {o.Name}";
            }
            case ExtrudeOp o:
            {
                var (kept, dim) = sw.Extrude(o.Id, o.Sketch, o.Name, o.Depth, o.DepthDim);
                Kept(result, "extrusion", o.Name, kept);
                DimensionKept(result, "depth", kept, dim, o.DepthDim, o.Name);
                return $"extrude {o.Name}";
            }
            case CutOp o:
                Kept(result, "cut", o.Name, sw.CutExtrude(o.Id, o.Sketch, o.Name));
                return $"cut {o.Name}";
            case CircularPatternOp o:
            {
                var (kept, dim) = sw.CircularPattern(o.Id, o.Name, o.Axis, o.Feature, o.Count, o.CountDim);
                Kept(result, "pattern", o.Name, kept);
                DimensionKept(result, "count", kept, dim, o.CountDim, o.Name);
                return $"pattern {o.Name} × {PyText.Int(o.Count)}";
            }
            case RefPlaneOp o:
            {
                var (kept, dim) = sw.RefPlane(o.Id, o.Name, o.Plane, o.Offset, o.Flip, o.OffsetDim);
                Kept(result, "plane", o.Name, kept);
                DimensionKept(result, "offset", kept, dim, o.OffsetDim, o.Name);
                return $"plane {o.Name}";
            }
            case SweepCutOp o:
            {
                var (kept, dim) = sw.SweepCut(o.Id, o.Profile, o.Path, o.Name, o.Twist, o.Reverse, o.TwistDim);
                Kept(result, "sweep", o.Name, kept);
                DimensionKept(result, "twist", kept, dim, o.TwistDim, o.Name);
                return $"sweep {o.Name}, twist {PyText.Fixed(o.Twist, 4)}°" + (o.Reverse ? " reversed" : "");
            }
            case MirrorBodyOp o:
                Kept(result, "mirror", o.Name, sw.MirrorBody(o.Id, o.Name, o.Plane));
                return $"mirror {o.Name}";
            case RefPlaneNormalOp o:
                Kept(result, "plane", o.Name, sw.RefPlaneNormal(o.Id, o.Name, o.Line, o.Point));
                return $"plane {o.Name}";
            case RevolveOp o:
                Kept(result, "revolve", o.Name, sw.Revolve(o.Id, o.Sketch, o.Name, o.Axis));
                return $"revolve {o.Name}";
            case LoftCutOp o:
                Kept(result, "loft", o.Name, sw.LoftCut(o.Id, o.Name, o.Profiles));
                return $"loft {o.Name}";
            case CustomPropertyOp o:
                sw.SetCustomProperty(o.Name, o.Value);
                return $"property {PyText.Repr(o.Name)}";
        }
        // The reader refuses every other op before anything is made; reaching here is a fault in this library, and is
        // reported as one ("the build"), never skipped.
        throw new InvalidOperationException($"A part build has no runner for the op {op.Kind}.");
    }

    /// <summary><c>swbuild._kept</c>: a kept name other than the one asked for stops the build before an equation
    /// refers to it.</summary>
    private static void Kept(BuildResult result, string what, string wanted, string kept)
    {
        if (kept != wanted)
        {
            throw new SolidWorksRefusalException(
                $"SolidWorks named the {what} {PyText.Repr(kept)} instead of {PyText.Repr(wanted)}, so the equations " +
                "that name it would break.");
        }
        result.Features.Add(kept);
    }

    /// <summary>A feature's one dimension: kept under the planned name, or the build stops; recorded as
    /// <c>"Planned@Feature" -> "Kept@KeptFeature"</c>.</summary>
    private static void DimensionKept(BuildResult result, string what, string kept, string dim, string planned,
                                      string feature)
    {
        if (dim != planned)
        {
            throw new SolidWorksRefusalException(
                $"The {what} of {kept} kept the name {PyText.Repr(dim)} instead of {PyText.Repr(planned)}.");
        }
        result.Dimensions[$"{planned}@{feature}"] = $"{dim}@{kept}";
    }

    // -- _verify --------------------------------------------------------------------------------------------------

    /// <summary><c>swbuild._verify</c>: every global's value against the maths for the trig units measured (the
    /// job's <c>expect</c>, <c>plan.values(trig)</c>), and every sketch's definition. Only when nothing failed.</summary>
    private static void Verify(IGearSolidWorks sw, GearJob job, BuildResult result)
    {
        if (!result.Ok)
        {
            return;
        }
        var expected = job.Expect.For(result.Trig);
        var got = sw.EquationValues();
        foreach (var (name, value) in expected)
        {
            if (!got.TryGetValue(name, out var read))
            {
                result.Failures.Add(($"\"{name}\"", "is not in the Equation Manager after the rebuild."));
            }
            else if (!(Math.Abs(read - value) <= job.Expect.ValueTolerance * Math.Max(1.0, Math.Abs(value))))
            {
                result.Failures.Add(($"\"{name}\"",
                                     $"SolidWorks has {PyText.Repr(read)} where the maths says {PyText.Repr(value)}."));
            }
        }
        if (expected.Count > 0 && result.Ok)
        {
            result.Done.Add($"{expected.Count} globals read back and match the maths");
        }
        foreach (var close in job.Plan.Ops.OfType<CloseSketchOp>())
        {
            var status = sw.SketchStatus(close.Name);
            if (status != Findings.FullyDefined)
            {
                var word = status switch
                {
                    Findings.UnderDefined => "under-defined",
                    Findings.OverDefined => "over-defined",
                    _ => $"in state {PyText.Int(status)}",
                };
                result.Checks.Add($"{close.Name} is {word}, not fully defined");
            }
            else
            {
                result.Done.Add($"{close.Name} is fully defined");
            }
        }
    }

    // -- sentences ---------------------------------------------------------------------------------------------------

    /// <summary><c>swbuild._said</c>: a SolidWorks refusal as it came, anything else named, since it is not a
    /// sentence of ours.</summary>
    public static string Said(Exception exc)
    {
        ArgumentNullException.ThrowIfNull(exc);
        if (exc is SolidWorksRefusalException)
        {
            return exc.Message;
        }
        var text = (exc.Message ?? "").Trim().TrimEnd('.');
        return $"it stopped on an unexpected {exc.GetType().Name}" + (text.Length > 0 ? $": {text}." : ".");
    }
}
