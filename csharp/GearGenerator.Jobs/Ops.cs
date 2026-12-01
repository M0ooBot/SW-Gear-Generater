namespace GearGenerator.Jobs;

/// <summary>
/// One build step: the C# form of an op of <c>gears/base.py</c> (<c>base.OPS</c>, all 33), its fields in
/// <c>base.op_fields</c> order with the same names in the wire form (<see cref="OpCatalogue"/>). Lengths are millimetres
/// and angles degrees, as in the plan. Records hold data only; the interpreter is <see cref="PartBuild"/>.
/// </summary>
public abstract record Op
{
    /// <summary>The op's class name in <c>gears/base.py</c>, which is its <c>"op"</c> in the job.</summary>
    public abstract string Kind { get; }
}

/// <summary>An op that carries a degree and a radian form of its expression (<c>expression_for</c>).</summary>
public interface IHasExpression
{
    string Expression { get; }
    string RadianExpression { get; }
}

/// <summary>An op that defines an id other ops refer to.</summary>
public interface IHasId
{
    string Id { get; }
}

public sealed record NewPartOp(string Template) : Op
{
    public override string Kind => "NewPart";
}

public sealed record NewAssemblyOp(string Template) : Op
{
    public override string Kind => "NewAssembly";
}

public sealed record AddGlobalOp(string Name, string Expression, string RadianExpression) : Op, IHasExpression
{
    public override string Kind => "AddGlobal";
}

public sealed record LinkDimensionOp(string Dimension, string Expression, string RadianExpression) : Op, IHasExpression
{
    public override string Kind => "LinkDimension";
}

public sealed record AxisOp(string Id, string Name, PlaneRef First, PlaneRef Second) : Op, IHasId
{
    public override string Kind => "Axis";
}

public sealed record LineAxisOp(string Id, string Name, Vec3 Point, Vec3 Direction, double Length) : Op, IHasId
{
    public override string Kind => "LineAxis";

    /// <summary><c>LineAxis.sketch</c>: <c>"S3 Axis"</c> -> <c>"S3 Line"</c>.</summary>
    public string Sketch => Name.EndsWith(" Axis", StringComparison.Ordinal)
        ? string.Concat(Name.AsSpan(0, Name.Length - " Axis".Length), " Line")
        : Name + " Line";
}

public sealed record OpenSketchOp(string Id, PlaneRef Plane) : Op, IHasId
{
    public override string Kind => "OpenSketch";
}

public sealed record CircleOp(string Id, Point2 Centre, double Radius, bool Construction) : Op, IHasId
{
    public override string Kind => "Circle";
}

public sealed record ArcOp(string Id, Point2 Centre, Point2 Start, Point2 End, int Direction, bool Construction)
    : Op, IHasId
{
    public override string Kind => "Arc";
}

public sealed record LineOp(string Id, Point2 Start, Point2 End, bool Construction) : Op, IHasId
{
    public override string Kind => "Line";
}

public sealed record PointOp(string Id, Point2 At) : Op, IHasId
{
    public override string Kind => "Point";
}

public sealed record EquationCurveOp(string Id, string X, string Y, string T1, string T2, Point2 Start, Point2 End)
    : Op, IHasId
{
    public override string Kind => "EquationCurve";
}

public sealed record RelationOp(string RelationKind, IReadOnlyList<string> Refs) : Op
{
    public override string Kind => "Relation";
}

public sealed record DimensionOp(string Name, IReadOnlyList<string> Refs, Point2 At, double Value, string Unit) : Op
{
    public override string Kind => "Dimension";
}

public sealed record CloseSketchOp(string Id, string Name) : Op
{
    public override string Kind => "CloseSketch";
}

public sealed record ExtrudeOp(string Id, string Sketch, string Name, double Depth, string DepthDim) : Op, IHasId
{
    public override string Kind => "Extrude";
}

public sealed record CutOp(string Id, string Sketch, string Name) : Op, IHasId
{
    public override string Kind => "Cut";
}

public sealed record CircularPatternOp(string Id, string Name, string Axis, string Feature, int Count, string CountDim)
    : Op, IHasId
{
    public override string Kind => "CircularPattern";
}

public sealed record RefPlaneOp(string Id, string Name, int Plane, double Offset, bool Flip, string OffsetDim)
    : Op, IHasId
{
    public override string Kind => "RefPlane";
}

public sealed record SweepCutOp(string Id, string Profile, string Path, string Name, double Twist, bool Reverse,
                                string TwistDim) : Op, IHasId
{
    public override string Kind => "SweepCut";
}

public sealed record MirrorBodyOp(string Id, string Name, string Plane) : Op, IHasId
{
    public override string Kind => "MirrorBody";
}

public sealed record RefPlaneNormalOp(string Id, string Name, string Line, string Point) : Op, IHasId
{
    public override string Kind => "RefPlaneNormal";
}

public sealed record RevolveOp(string Id, string Sketch, string Name, string Axis) : Op, IHasId
{
    public override string Kind => "Revolve";
}

public sealed record LoftCutOp(string Id, string Name, IReadOnlyList<string> Profiles) : Op, IHasId
{
    public override string Kind => "LoftCut";
}

public sealed record CustomPropertyOp(string Name, string Value) : Op
{
    public override string Kind => "CustomProperty";
}

public sealed record ManualStepOp(string Cause, string Text) : Op
{
    public override string Kind => "ManualStep";
}

public sealed record RebuildOp : Op
{
    public override string Kind => "Rebuild";
}

public sealed record SaveAsOp(string Path) : Op
{
    public override string Kind => "SaveAs";
}

public sealed record AddComponentOp(string Id, string Path, Vec3 At) : Op, IHasId
{
    public override string Kind => "AddComponent";
}

public sealed record FixOp(string Component) : Op
{
    public override string Kind => "Fix";
}

public sealed record UnfixOp(string Component) : Op
{
    public override string Kind => "Unfix";
}

public sealed record PlaceOp(string Component, IReadOnlyList<double> Rotation, Vec3 At) : Op
{
    public override string Kind => "Place";
}

public sealed record MateOp(string Id, string MateKind, string A, string B, double Value, string Name,
                            double RatioA, double RatioB, bool Flip) : Op, IHasId
{
    public override string Kind => "Mate";
}

/// <summary>The plan a job carries (<c>base.BuildPlan</c> as the wire holds it: no path, no notes).</summary>
public sealed record BuildPlan(string Kind, string Recipe, IReadOnlyList<Op> Ops)
{
    /// <summary><c>BuildPlan.globals()</c>: the AddGlobal ops in order.</summary>
    public IEnumerable<AddGlobalOp> Globals() => Ops.OfType<AddGlobalOp>();

    /// <summary><c>BuildPlan.manual_steps()</c>.</summary>
    public IEnumerable<ManualStepOp> ManualSteps() => Ops.OfType<ManualStepOp>();
}

/// <summary>Each op's wire fields in <c>base.op_fields</c> order, and the JSON type each must have. The reader holds
/// every op to this table; a test on the Python side can read it as text.</summary>
public static class OpCatalogue
{
    // s text, n a finite number, i a whole number, b true or false, p2 [x, y], p3 [x, y, z], pr an int or a text
    // (base.PlaneRef), pr2 two PlaneRefs, sa any number of texts, na any number of numbers, n2 two numbers.
    public static readonly IReadOnlyDictionary<string, string> Fields = new Dictionary<string, string>(StringComparer.Ordinal)
    {
        ["NewPart"] = "template:s",
        ["NewAssembly"] = "template:s",
        ["AddGlobal"] = "name:s,expression:s,radian_expression:s",
        ["LinkDimension"] = "dimension:s,expression:s,radian_expression:s",
        ["Axis"] = "id:s,name:s,planes:pr2",
        ["LineAxis"] = "id:s,name:s,point:p3,direction:p3,length:n",
        ["OpenSketch"] = "id:s,plane:pr",
        ["Circle"] = "id:s,centre:p2,radius:n,construction:b",
        ["Arc"] = "id:s,centre:p2,start:p2,end:p2,direction:i,construction:b",
        ["Line"] = "id:s,start:p2,end:p2,construction:b",
        ["Point"] = "id:s,at:p2",
        ["EquationCurve"] = "id:s,x:s,y:s,t1:s,t2:s,start:p2,end:p2",
        ["Relation"] = "kind:s,refs:sa",
        ["Dimension"] = "name:s,refs:sa,at:p2,value:n,unit:s",
        ["CloseSketch"] = "id:s,name:s",
        ["Extrude"] = "id:s,sketch:s,name:s,depth:n,depth_dim:s",
        ["Cut"] = "id:s,sketch:s,name:s",
        ["CircularPattern"] = "id:s,name:s,axis:s,feature:s,count:i,count_dim:s",
        ["RefPlane"] = "id:s,name:s,plane:i,offset:n,flip:b,offset_dim:s",
        ["SweepCut"] = "id:s,profile:s,path:s,name:s,twist:n,reverse:b,twist_dim:s",
        ["MirrorBody"] = "id:s,name:s,plane:s",
        ["RefPlaneNormal"] = "id:s,name:s,line:s,point:s",
        ["Revolve"] = "id:s,sketch:s,name:s,axis:s",
        ["LoftCut"] = "id:s,name:s,profiles:sa",
        ["CustomProperty"] = "name:s,value:s",
        ["ManualStep"] = "cause:s,text:s",
        ["Rebuild"] = "",
        ["SaveAs"] = "path:s",
        ["AddComponent"] = "id:s,path:s,at:p3",
        ["Fix"] = "component:s",
        ["Unfix"] = "component:s",
        ["Place"] = "component:s,rotation:na,at:p3",
        ["Mate"] = "id:s,kind:s,a:s,b:s,value:n,name:s,ratio:n2,flip:b",
    };

    /// <summary>The ops a part job builds (PLAN-MCP §5, M1: every part op).</summary>
    public static readonly IReadOnlySet<string> PartOps = new HashSet<string>(StringComparer.Ordinal)
    {
        "NewPart", "AddGlobal", "LinkDimension", "Axis", "LineAxis", "OpenSketch", "Circle", "Arc", "Line", "Point",
        "EquationCurve", "Relation", "Dimension", "CloseSketch", "Extrude", "Cut", "CircularPattern", "RefPlane",
        "SweepCut", "MirrorBody", "RefPlaneNormal", "Revolve", "LoftCut", "CustomProperty", "ManualStep", "Rebuild",
    };

    /// <summary>The ops an assembly job builds, refused by name in a part job until M2.</summary>
    public static readonly IReadOnlySet<string> AssemblyOps = new HashSet<string>(StringComparer.Ordinal)
    {
        "NewAssembly", "AddComponent", "Fix", "Unfix", "Place", "Mate",
    };
}
