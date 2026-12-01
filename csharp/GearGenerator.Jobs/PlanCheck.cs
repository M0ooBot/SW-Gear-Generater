namespace GearGenerator.Jobs;

/// <summary>
/// What is wrong with a plan, as sentences, before anything is made. <see cref="Ids"/> is a port of
/// <c>BuildPlan._check_ids</c> (gears/base.py:538), sentence for sentence. Of the other half of <c>BuildPlan.check</c>,
/// <c>_check_equations</c>, the structural rules are ported (<see cref="Globals"/>: no global after a sketch, none
/// twice); its evaluation of every expression needs the equation evaluator and stays Python's: the job carries the
/// values it worked out (<c>expect</c>), and SolidWorks evaluates the texts. <see cref="PartJobRefusals"/> is <c>jobs.model.plan_refusals</c>
/// widened from M0's spur to every part op.
/// </summary>
public static class PlanCheck
{
    /// <summary>Every reason <paramref name="plan"/> cannot be a part job's plan; empty when it can.</summary>
    public static IReadOnlyList<string> PartJobRefusals(BuildPlan plan)
    {
        ArgumentNullException.ThrowIfNull(plan);
        var problems = new List<string>();
        if (plan.Ops.Count == 0 || plan.Ops[0] is not NewPartOp)
        {
            problems.Add("A part job's plan starts with NewPart.");
        }
        for (var index = 0; index < plan.Ops.Count; index++)
        {
            var op = plan.Ops[index];
            if (op is SaveAsOp)
            {
                problems.Add($"Step {index} is a SaveAs, and a job never saves.");
            }
            else if (!OpCatalogue.PartOps.Contains(op.Kind))
            {
                var later = OpCatalogue.AssemblyOps.Contains(op.Kind) ? "; it comes with M2 (PLAN-MCP §5)" : "";
                problems.Add($"Step {index} is a {op.Kind}, which a part job does not build{later}.");
            }
            else if (op is NewPartOp { Template.Length: > 0 } made)
            {
                problems.Add($"The part template {PyText.Repr(made.Template)} is refused: a job's part is made by " +
                             "SW-Agent from SolidWorks' default template.");
            }
            else if (op is RelationOp relation && !Findings.Relations.ContainsKey(relation.RelationKind))
            {
                problems.Add($"Step {index} asks for a {relation.RelationKind} relation, and there is no verified " +
                             "constant for it.");
            }
            if (op is AddGlobalOp { Name: var global } && global.Contains('"', StringComparison.Ordinal))
            {
                problems.Add($"Step {index} names the global {PyText.Repr(global)}; a name in the Equation Manager " +
                             "cannot hold a double quote.");
            }
            if (op is LinkDimensionOp { Dimension: var linked } && linked.Contains('"', StringComparison.Ordinal))
            {
                problems.Add($"Step {index} links {PyText.Repr(linked)}; a name in the Equation Manager cannot hold a " +
                             "double quote.");
            }
            if (index > 0 && op is NewPartOp)
            {
                problems.Add($"Step {index} is a second NewPart.");
            }
        }
        problems.AddRange(Globals(plan));
        problems.AddRange(Ids(plan));
        return problems.Distinct(StringComparer.Ordinal).ToList();
    }

    /// <summary>The structural rules of <c>BuildPlan._check_equations</c> (gears/base.py:505-521), sentence for
    /// sentence: a global added after a sketch has been started, and a global added twice. And one Python leaves to
    /// SolidWorks: a global with no name, which no Equation Manager row can hold.</summary>
    public static IReadOnlyList<string> Globals(BuildPlan plan)
    {
        ArgumentNullException.ThrowIfNull(plan);
        var problems = new List<string>();
        var scope = new HashSet<string>(StringComparer.Ordinal);
        var sketchSeen = false;
        for (var index = 0; index < plan.Ops.Count; index++)
        {
            var op = plan.Ops[index];
            if (op is OpenSketchOp)
            {
                sketchSeen = true;
            }
            if (op is not AddGlobalOp global)
            {
                continue;
            }
            if (sketchSeen)
            {
                problems.Add($"\"{global.Name}\" is added after a sketch has been started.");
            }
            if (global.Name.Trim().Length == 0)
            {
                problems.Add($"Step {index} adds a global with no name.");
            }
            if (!scope.Add(global.Name))
            {
                problems.Add($"\"{global.Name}\" is added twice.");
            }
        }
        return problems;
    }

    /// <summary><c>base.ref_id</c>: <c>"R.start"</c> -> <c>"R"</c>; <c>"gear2:Front"</c> -> <c>"gear2"</c>.</summary>
    public static string RefId(string reference)
    {
        ArgumentNullException.ThrowIfNull(reference);
        var head = reference.Split(':', 2)[0];
        return head.Split('.', 2)[0];
    }

    /// <summary><c>BuildPlan._check_ids</c>: ids defined before use, every entity in an open sketch, links naming a
    /// dimension that exists, exactly one rebuild and a save (if any) last.</summary>
    public static IReadOnlyList<string> Ids(BuildPlan plan)
    {
        ArgumentNullException.ThrowIfNull(plan);
        var problems = new List<string>();
        var defined = new HashSet<string>(StringComparer.Ordinal) { Findings.Origin, Findings.Assembly };
        string? openSketch = null;
        var sketchNames = new Dictionary<string, string>(StringComparer.Ordinal);
        var featureNames = new Dictionary<string, string>(StringComparer.Ordinal);
        var dimensions = new Dictionary<string, List<string>>(StringComparer.Ordinal);
        var planes = new HashSet<string>(StringComparer.Ordinal);
        var entitySketch = new Dictionary<string, string>(StringComparer.Ordinal);
        var rebuilds = 0;

        void Use(string reference, Op op)
        {
            if (!defined.Contains(RefId(reference)))
            {
                problems.Add($"{op.Kind} uses {PyText.Repr(reference)} before it is defined.");
            }
        }

        void Define(string identifier, Op op)
        {
            if (!defined.Add(identifier))
            {
                problems.Add($"{op.Kind} defines {PyText.Repr(identifier)} a second time.");
            }
        }

        void Feature(string id, string name)
        {
            featureNames[id] = name;
        }

        for (var index = 0; index < plan.Ops.Count; index++)
        {
            var op = plan.Ops[index];
            if (index == 0 && op is not (NewPartOp or NewAssemblyOp))
            {
                problems.Add("A plan must start by making its document.");
            }
            switch (op)
            {
                case OpenSketchOp o:
                    if (openSketch is not null)
                    {
                        problems.Add($"Sketch {PyText.Repr(o.Id)} is opened while {PyText.Repr(openSketch)} is still open.");
                    }
                    if (!o.Plane.IsIndex && !planes.Contains(o.Plane.Id!))
                    {
                        problems.Add($"Sketch {PyText.Repr(o.Id)} is opened on {PyText.Repr(o.Plane.Id)}, which is not a " +
                                     "plane made earlier.");
                    }
                    Define(o.Id, op);
                    openSketch = o.Id;
                    dimensions[o.Id] = [];
                    break;
                case CircleOp or ArcOp or LineOp or PointOp or EquationCurveOp:
                {
                    var id = ((IHasId)op).Id;
                    if (openSketch is null)
                    {
                        problems.Add($"{op.Kind} {PyText.Repr(id)} is drawn with no sketch open.");
                    }
                    Define(id, op);
                    entitySketch[id] = openSketch ?? "";
                    break;
                }
                case RelationOp o:
                    if (openSketch is null)
                    {
                        problems.Add($"A {o.RelationKind} relation is added with no sketch open.");
                    }
                    foreach (var reference in o.Refs)
                    {
                        Use(reference, op);
                    }
                    break;
                case DimensionOp o:
                    if (openSketch is null)
                    {
                        problems.Add($"Dimension {PyText.Repr(o.Name)} is added with no sketch open.");
                    }
                    else
                    {
                        dimensions[openSketch].Add(o.Name);
                    }
                    foreach (var reference in o.Refs)
                    {
                        Use(reference, op);
                    }
                    break;
                case CloseSketchOp o:
                    if (openSketch != o.Id)
                    {
                        problems.Add($"Sketch {PyText.Repr(o.Id)} is closed but it is not the open one.");
                    }
                    openSketch = null;
                    sketchNames[o.Id] = o.Name;
                    break;
                case ExtrudeOp or CutOp:
                {
                    var (id, sketch, name) = op switch
                    {
                        ExtrudeOp e => (e.Id, e.Sketch, e.Name),
                        CutOp c => (c.Id, c.Sketch, c.Name),
                        _ => throw new InvalidOperationException("unreachable"),
                    };
                    Use(sketch, op);
                    Define(id, op);
                    Feature(id, name);
                    dimensions[id] = op is ExtrudeOp x ? [x.DepthDim] : [];
                    break;
                }
                case CircularPatternOp o:
                    Use(o.Axis, op);
                    Use(o.Feature, op);
                    Define(o.Id, op);
                    Feature(o.Id, o.Name);
                    dimensions[o.Id] = [o.CountDim];
                    break;
                case RefPlaneOp o:
                    if (openSketch is not null)
                    {
                        problems.Add($"Plane {PyText.Repr(o.Id)} is made while sketch {PyText.Repr(openSketch)} is open.");
                    }
                    Define(o.Id, op);
                    planes.Add(o.Id);
                    Feature(o.Id, o.Name);
                    dimensions[o.Id] = [o.OffsetDim];
                    break;
                case SweepCutOp o:
                    foreach (var sketch in new[] { o.Profile, o.Path })
                    {
                        Use(sketch, op);
                        if (!sketchNames.ContainsKey(sketch))
                        {
                            problems.Add($"Sweep {PyText.Repr(o.Id)} uses sketch {PyText.Repr(sketch)} before it is closed.");
                        }
                    }
                    Define(o.Id, op);
                    Feature(o.Id, o.Name);
                    dimensions[o.Id] = [o.TwistDim];
                    break;
                case RefPlaneNormalOp or RevolveOp:
                {
                    var line = op is RefPlaneNormalOp pn ? pn.Line : ((RevolveOp)op).Axis;
                    Use(line, op);
                    if (!(entitySketch.TryGetValue(line, out var lineSketch) && sketchNames.ContainsKey(lineSketch)))
                    {
                        problems.Add($"{op.Kind} {PyText.Repr(((IHasId)op).Id)} uses the line {PyText.Repr(line)} of a " +
                                     "sketch not yet closed.");
                    }
                    if (op is RefPlaneNormalOp normal)
                    {
                        Use(normal.Point, op);
                        if (openSketch is not null)
                        {
                            problems.Add($"Plane {PyText.Repr(normal.Id)} is made while sketch {PyText.Repr(openSketch)} is open.");
                        }
                        planes.Add(normal.Id);
                        Define(normal.Id, op);
                        Feature(normal.Id, normal.Name);
                        dimensions[normal.Id] = [];
                    }
                    else
                    {
                        var revolve = (RevolveOp)op;
                        Use(revolve.Sketch, op);
                        if (!sketchNames.ContainsKey(revolve.Sketch))
                        {
                            problems.Add($"Revolve {PyText.Repr(revolve.Id)} uses sketch {PyText.Repr(revolve.Sketch)} " +
                                         "before it is closed.");
                        }
                        if (!(entitySketch.TryGetValue(line, out var axisSketch) && axisSketch == revolve.Sketch))
                        {
                            problems.Add($"Revolve {PyText.Repr(revolve.Id)} turns about {PyText.Repr(line)}, which is " +
                                         $"not in {PyText.Repr(revolve.Sketch)}.");
                        }
                        Define(revolve.Id, op);
                        Feature(revolve.Id, revolve.Name);
                        dimensions[revolve.Id] = [];
                    }
                    break;
                }
                case LoftCutOp o:
                    if (o.Profiles.Count < 2)
                    {
                        problems.Add($"Loft {PyText.Repr(o.Id)} needs at least two profiles.");
                    }
                    foreach (var sketch in o.Profiles)
                    {
                        Use(sketch, op);
                        if (!sketchNames.ContainsKey(sketch))
                        {
                            problems.Add($"Loft {PyText.Repr(o.Id)} uses sketch {PyText.Repr(sketch)} before it is closed.");
                        }
                    }
                    Define(o.Id, op);
                    Feature(o.Id, o.Name);
                    dimensions[o.Id] = [];
                    break;
                case MirrorBodyOp o:
                    Use(o.Plane, op);
                    if (!planes.Contains(o.Plane))
                    {
                        problems.Add($"Mirror {PyText.Repr(o.Id)} is about {PyText.Repr(o.Plane)}, which is not a plane.");
                    }
                    Define(o.Id, op);
                    Feature(o.Id, o.Name);
                    break;
                case AxisOp o:
                    if (openSketch is not null)
                    {
                        problems.Add($"Axis {PyText.Repr(o.Id)} is made while sketch {PyText.Repr(openSketch)} is open.");
                    }
                    foreach (var plane in new[] { o.First, o.Second })
                    {
                        if (!plane.IsIndex && !planes.Contains(plane.Id!))
                        {
                            problems.Add($"Axis {PyText.Repr(o.Id)} is through {PyText.Repr(plane.Id)}, which is not a " +
                                         "plane made earlier.");
                        }
                    }
                    Define(o.Id, op);
                    break;
                case LineAxisOp o:
                {
                    if (openSketch is not null)
                    {
                        problems.Add($"Axis {PyText.Repr(o.Id)} is made while sketch {PyText.Repr(openSketch)} is open.");
                    }
                    var d = o.Direction;
                    var length = Math.Sqrt(0.0 + d.X * d.X + d.Y * d.Y + d.Z * d.Z);
                    if (Math.Abs(length - 1.0) > 1e-9 || double.IsNaN(length))
                    {
                        problems.Add($"Axis {PyText.Repr(o.Id)} runs along {PyText.TupleRepr([d.X, d.Y, d.Z])}, which is " +
                                     "not a direction of unit length.");
                    }
                    if (!(o.Length > 0))
                    {
                        problems.Add($"Axis {PyText.Repr(o.Id)} is drawn on a line {PyText.Repr(o.Length)} mm long; it " +
                                     "must be longer than 0.");
                    }
                    if (!o.Name.EndsWith(" Axis", StringComparison.Ordinal))
                    {
                        problems.Add($"Axis {PyText.Repr(o.Id)} is named {PyText.Repr(o.Name)}; a line axis is named " +
                                     "\"<Shaft> Axis\".");
                    }
                    Define(o.Id, op);
                    Feature(o.Id, o.Name);
                    break;
                }
                case AddComponentOp o:
                    Define(o.Id, op);
                    break;
                case FixOp o:
                    Use(o.Component, op);
                    break;
                case UnfixOp o:
                    Use(o.Component, op);
                    break;
                case PlaceOp o:
                    Use(o.Component, op);
                    break;
                case MateOp o:
                    Use(o.A, op);
                    Use(o.B, op);
                    Define(o.Id, op);
                    Feature(o.Id, o.Name.Length > 0 ? o.Name : o.Id);
                    dimensions[o.Id] = Findings.ValuedMates.Contains(o.MateKind) ? ["D1"] : [];
                    break;
                case LinkDimensionOp o:
                {
                    var at = o.Dimension.IndexOf('@', StringComparison.Ordinal);
                    var dim = at < 0 ? o.Dimension : o.Dimension[..at];
                    var owner = at < 0 ? "" : o.Dimension[(at + 1)..];
                    // {**sketch_names, **feature_names}: a feature id that is also a sketch id takes the feature's name.
                    var owners = new Dictionary<string, string>(sketchNames, StringComparer.Ordinal);
                    foreach (var pair in featureNames)
                    {
                        owners[pair.Key] = pair.Value;
                    }
                    var matches = owners.Where(p => p.Value == owner).Select(p => p.Key).ToList();
                    if (matches.Count == 0)
                    {
                        problems.Add($"{o.Dimension} is linked before anything is named {PyText.Repr(owner)}.");
                    }
                    else if (!matches.Any(key => dimensions.TryGetValue(key, out var names) && names.Contains(dim)))
                    {
                        problems.Add($"{o.Dimension} is linked but {owner} has no dimension {PyText.Repr(dim)}.");
                    }
                    break;
                }
                case RebuildOp:
                    rebuilds++;
                    if (openSketch is not null)
                    {
                        problems.Add($"The rebuild comes while sketch {PyText.Repr(openSketch)} is still open.");
                    }
                    break;
                case SaveAsOp:
                    if (index != plan.Ops.Count - 1)
                    {
                        problems.Add("SaveAs must be the last step.");
                    }
                    if (rebuilds == 0)
                    {
                        problems.Add("SaveAs comes before the rebuild.");
                    }
                    break;
            }
            if (rebuilds > 0 && IsGeometryOrEquation(op))
            {
                problems.Add($"{op.Kind} comes after the rebuild.");
            }
        }
        if (openSketch is not null)
        {
            problems.Add($"Sketch {PyText.Repr(openSketch)} is never closed.");
        }
        if (rebuilds != 1)
        {
            problems.Add($"A plan rebuilds exactly once; this one rebuilds {rebuilds} times.");
        }
        return problems.Distinct(StringComparer.Ordinal).ToList();
    }

    /// <summary><c>isinstance(op, GEOMETRY + (AddGlobal, LinkDimension))</c>.</summary>
    private static bool IsGeometryOrEquation(Op op) => op is CircleOp or ArcOp or LineOp or PointOp or EquationCurveOp
        or AxisOp or LineAxisOp or OpenSketchOp or RelationOp or DimensionOp or CloseSketchOp or ExtrudeOp or CutOp
        or CircularPatternOp or RefPlaneOp or SweepCutOp or MirrorBodyOp or RefPlaneNormalOp or RevolveOp or LoftCutOp
        or AddComponentOp or FixOp or UnfixOp or PlaceOp or MateOp or AddGlobalOp or LinkDimensionOp;
}
