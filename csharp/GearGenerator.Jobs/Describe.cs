namespace GearGenerator.Jobs;

/// <summary>
/// <c>base.describe</c> (gears/base.py:727): one op as one log line, and the label a failed step is reported under
/// (<c>swbuild._run</c>). Text-equal to Python's for every op.
/// </summary>
public static class Describe
{
    /// <summary><c>AddGlobal.expression_for</c> / <c>LinkDimension.expression_for</c>.</summary>
    public static string ExpressionFor(IHasExpression op, string trig)
    {
        ArgumentNullException.ThrowIfNull(op);
        return trig == Findings.Radians && op.RadianExpression.Length > 0 ? op.RadianExpression : op.Expression;
    }

    public static string Op(Op op, string trig = Findings.Degrees)
    {
        ArgumentNullException.ThrowIfNull(op);
        static string R(string s) => PyText.Repr(s);
        static string L6(double v) => PyText.Literal(PyText.Round(v, 6));
        static string P(Point2 p) => PyText.Point(p.X, p.Y);
        static string P3(Vec3 p) => PyText.Point(p.X, p.Y, p.Z);
        switch (op)
        {
            case AddGlobalOp o:
                return "global  " + SafeEquation(o.Name, ExpressionFor(o, trig));
            case LinkDimensionOp o:
                return "link    " + SafeEquation(o.Dimension, ExpressionFor(o, trig));
            case ManualStepOp o:
                return "MANUAL  " + o.Text;
            case CustomPropertyOp o:
                return $"prop    {R(o.Name)} = {o.Value}";
            case NewPartOp o:
                return $"new     NewPart from {(o.Template.Length > 0 ? o.Template : "(default template)")}";
            case NewAssemblyOp o:
                return $"new     NewAssembly from {(o.Template.Length > 0 ? o.Template : "(default template)")}";
            case CircleOp o:
                return $"circle  {o.Id} at {P(o.Centre)} r {L6(o.Radius)}{(o.Construction ? " construction" : "")}";
            case ArcOp o:
                return $"arc     {o.Id} about {P(o.Centre)} {P(o.Start)} -> {P(o.End)}";
            case LineOp o:
                return $"line    {o.Id} {P(o.Start)} -> {P(o.End)}{(o.Construction ? " construction" : "")}";
            case PointOp o:
                return $"point   {o.Id} {P(o.At)}";
            case EquationCurveOp o:
                return $"curve   {o.Id} x: {o.X} | y: {o.Y} | t: {o.T1} .. {o.T2}";
            case RelationOp o:
                return $"relate  {o.RelationKind} {string.Join(" ", o.Refs)}";
            case DimensionOp o:
                return $"dim     {o.Name} = {L6(o.Value)} {o.Unit} on {string.Join(" ", o.Refs)}";
            case OpenSketchOp o:
                return $"sketch  {o.Id} on plane {o.Plane}";
            case CloseSketchOp o:
                return $"close   {o.Id} as {R(o.Name)}";
            case LineAxisOp o:
                return $"axis    {R(o.Name)} on the line of {R(o.Sketch)} from {P3(o.Point)} along {P3(o.Direction)}, " +
                       $"{L6(o.Length)} mm";
            case AxisOp o:
                if (o.First.IsIndex && o.Second.IsIndex)
                {
                    return $"axis    {R(o.Name)} through planes {o.First} and {o.Second}";
                }
                static string Through(PlaneRef p) => p.IsIndex ? $"plane {p}" : p.Id!;
                return $"axis    {R(o.Name)} through {Through(o.First)} and {Through(o.Second)}";
            case RefPlaneOp o:
                return $"plane   {R(o.Name)} {L6(o.Offset)} mm from plane {o.Plane}{(o.Flip ? ", flipped" : "")} ({o.OffsetDim})";
            case SweepCutOp o:
                return $"sweep   {R(o.Name)} of {o.Profile} along {o.Path}, twist {L6(o.Twist)}°" +
                       $"{(o.Reverse ? ", reversed" : "")} ({o.TwistDim})";
            case MirrorBodyOp o:
                return $"mirror  {R(o.Name)} the body about {o.Plane}";
            case RefPlaneNormalOp o:
                return $"plane   {R(o.Name)} square to {o.Line} through {o.Point}";
            case RevolveOp o:
                return $"revolve {R(o.Name)} from {o.Sketch} about {o.Axis}, a full turn";
            case LoftCutOp o:
                return $"loft    {R(o.Name)} cut through {string.Join(" -> ", o.Profiles)}";
            case ExtrudeOp o:
                return $"extrude {R(o.Name)} from {o.Sketch}, depth {PyText.Literal(o.Depth)} ({o.DepthDim})";
            case CutOp o:
                return $"cut     {R(o.Name)} from {o.Sketch}, through all";
            case CircularPatternOp o:
                return $"pattern {R(o.Name)} of {o.Feature} about {o.Axis}, {PyText.Int(o.Count)} ({o.CountDim})";
            case RebuildOp:
                return "rebuild once";
            case SaveAsOp o:
                return $"save    {o.Path}";
            case AddComponentOp o:
                return $"insert  {o.Id} {o.Path} at {P3(o.At)}";
            case FixOp o:
                return $"fix     {o.Component}";
            case UnfixOp o:
                return $"unfix   {o.Component}";
            case PlaceOp o:
                return $"place   {o.Component} at {P3(o.At)} turned {PyText.Point([.. o.Rotation])}";
            case MateOp o:
            {
                var value = Findings.ValuedMates.Contains(o.MateKind) ? " " + PyText.Literal(PyText.Round(o.Value, 9)) : "";
                if (o.MateKind == "gear")
                {
                    value = $" {PyText.Literal(o.RatioA)}:{PyText.Literal(o.RatioB)}" + (o.Flip ? ", flipped" : "");
                }
                return $"mate    {o.MateKind}{value} {o.A} ~ {o.B}" + (o.Name.Length > 0 ? $" as {R(o.Name)}" : "");
            }
        }
        return op.Kind;
    }

    /// <summary><c>equations.equation_text</c> for a label: Python raises on a name with a double quote, and the job
    /// reader never lets one reach here; should one, the label is still written rather than lost.</summary>
    private static string SafeEquation(string name, string expression)
    {
        try
        {
            return PyText.EquationText(name, expression);
        }
        catch (SolidWorksRefusalException)
        {
            return "\"" + name + "\"= " + expression;
        }
    }
}
