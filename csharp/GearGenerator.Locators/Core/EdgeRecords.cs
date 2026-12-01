// One edge's geometry, measured from the numbers SolidWorks returned for that edge. Pure: the interop layer reads the
// numbers (ICurve.IsCircle, ICurve.CircleParams, IEdge.GetCurveParams2, ICurve.Evaluate2 at the middle of the edge's
// parameter range, ICurve.Identity) and hands them here.
//
// SW-Agent's Kit has no edge reader at 690c698 (SwAgent.Kit/FaceTypes.cs and ReadTypes.cs hold face records only), so
// this record is the gear generator's own, written in Kit's manner: metres, unit directions, {x,y,z} points, and for
// a curve that is not measured a count by its type (as FaceSurfaceCount counts a surface). It is measured in the part's
// own coordinates, like the face records; jobs/locator_read.locate_edge is the one place it becomes assembly mm.
//
// What W9d measured of these members, from pywin32 on 2026 (34.0.0) and 2024 (32.5.0): IEdge.GetCurve,
// ICurve.IsCircle and CircleParams (index 6 the radius) on part edges and on a mate's assembly-context edge
// (findings.PERSIST_REFERENCE_ROUTE_FOR_EDGES, W9D-PROBES-REVIEW.md:328). GetCurveParams2's ends and parameters and
// ICurve.Evaluate2 were read by W9b's probe on 2026 only (probe/w9b_demonstration.py STEP_CALLS), never in C#.

namespace GearGenerator.Locators;

/// <summary>An edge record as plain data (SW-Agent's SetResult takes dictionaries, lists and scalars).</summary>
public static class EdgeRecords
{
    /// <summary>swCurveTypes_e as ICurve.Identity returns it (SolidWorks 2024's interop, read by reflection 2026-12-01).</summary>
    public const int LineCurve = 3001;
    public const int CircleCurve = 3002;

    /// <summary>
    /// A circular edge (a whole circle or an arc of one): <paramref name="circleParams"/> is ICurve.CircleParams
    /// (centre, axis, radius); <paramref name="curveParams"/> IEdge.GetCurveParams2 (start point, end point, start
    /// parameter, end parameter, then SolidWorks' packed values, which are not read); <paramref name="middle"/>
    /// ICurve.Evaluate2 at the middle of that parameter range (a point, then derivatives, which are not read).
    ///
    /// The axis is CircleParams' own, unit; its sense is the curve's parameterisation and says nothing about the part
    /// (the faces beside the edge say which side is out). The edge is closed (a whole circle) when its two ends are one
    /// point; else its angular extent is the angle swept from its start through its middle to its end, about the axis,
    /// each half measured on its own so no linear parameter is assumed. Every point SolidWorks gave must lie on the
    /// circle, and the parameter range must run forward, or the edge is refused rather than measured on a guess.
    /// </summary>
    public static Dictionary<string, object?> Circle(double[] circleParams, double[] curveParams, double[] middle)
    {
        var p = Numbers(circleParams, 7, 7, "circle parameters");
        var centre = At(p, 0);
        var axis = Normalize(At(p, 3)) ?? throw Invalid("circle axis");
        var radius = Positive(p[6], "circle radius");
        var e = Numbers(curveParams, 8, 64, "edge parameters");
        if (!(e[7] > e[6]))
            throw Invalid("edge parameter range");
        var start = At(e, 0);
        var end = At(e, 3);
        var mid = At(Numbers(middle, 3, 64, "edge middle"), 0);
        var tolerance = OnCircleTolerance(radius);
        OnCircle(start, centre, axis, radius, tolerance, "edge start");
        OnCircle(end, centre, axis, radius, tolerance, "edge end");
        OnCircle(mid, centre, axis, radius, tolerance, "edge middle");
        var closed = Length(Sub(end, start)) <= tolerance;
        double degrees;
        bool? positiveSweep = null;
        if (closed)
        {
            if (Length(Sub(mid, start)) <= tolerance)
                throw Invalid("edge middle");
            degrees = 360.0;
        }
        else
        {
            var first = Signed(Sub(start, centre), Sub(mid, centre), axis);
            var second = Signed(Sub(mid, centre), Sub(end, centre), axis);
            if (first == 0 || second == 0 || Math.Sign(first) != Math.Sign(second))
                throw Invalid("arc extent");
            degrees = Math.Abs(first + second) * (180 / Math.PI);
            positiveSweep = first > 0;
            if (degrees >= 360.0)
                throw Invalid("arc extent");
        }
        return new Dictionary<string, object?>(StringComparer.Ordinal)
        {
            ["radiusMetres"] = radius,
            ["centreMetres"] = Xyz(centre),
            ["axisDirection"] = Xyz(axis),
            ["closed"] = closed,
            ["angularExtentDegrees"] = degrees,
            ["startMetres"] = Xyz(start),
            ["endMetres"] = Xyz(end),
            ["positiveSweep"] = positiveSweep,
        };
    }

    /// <summary>An edge whose curve is not a circle: its ICurve.Identity (swCurveTypes_e), count 1.</summary>
    public static Dictionary<string, object?> Other(int curveIdentity) => new(StringComparer.Ordinal)
    {
        ["curveIdentity"] = curveIdentity,
        ["count"] = 1,
    };

    /// <summary>What an edge's curve is, for a sentence: swCurveTypes_e as the 2024 interop declares it.</summary>
    public static string CurveWord(int curveIdentity) => curveIdentity switch
    {
        LineCurve => "a line",
        CircleCurve => "a circle",
        3003 => "an ellipse",
        3004 => "an intersection curve",
        3005 => "a B-spline curve",
        3006 => "a surface-parameter curve",
        3008 => "a constant-parameter curve",
        3009 => "a trimmed curve",
        _ => $"a curve of type {curveIdentity}",
    };

    /// <summary>
    /// How far a point SolidWorks gave may lie off the circle: 1e-8 m (SolidWorks' own linear resolution, its
    /// "resabs"), or one millionth of the radius on a large circle.
    /// </summary>
    public static double OnCircleTolerance(double radius) => Math.Max(1e-8, 1e-6 * radius);

    private static void OnCircle(double[] point, double[] centre, double[] axis, double radius, double tolerance, string field)
    {
        var d = Sub(point, centre);
        var along = Dot(d, axis);
        var across = Length(Sub(d, Scale(axis, along)));
        if (Math.Abs(along) > tolerance || Math.Abs(across - radius) > tolerance)
            throw Invalid(field);
    }

    /// <summary>The angle from <paramref name="a"/> to <paramref name="b"/> about <paramref name="axis"/>, radians, in (-π, π].</summary>
    private static double Signed(double[] a, double[] b, double[] axis) => Math.Atan2(Dot(Cross(a, b), axis), Dot(a, b));

    private static Dictionary<string, object?> Xyz(double[] v) => new(StringComparer.Ordinal)
    {
        ["x"] = v[0] + 0.0,
        ["y"] = v[1] + 0.0,
        ["z"] = v[2] + 0.0,
    };

    private static double[] Numbers(double[]? value, int least, int most, string field) =>
        value is { } data && data.Length >= least && data.Length <= most && data.Take(least).All(double.IsFinite) ? data : throw Invalid(field);

    private static double[] At(double[] d, int i) => [d[i], d[i + 1], d[i + 2]];
    private static double[] Sub(double[] a, double[] b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
    private static double[] Scale(double[] v, double s) => [v[0] * s, v[1] * s, v[2] * s];
    private static double Dot(double[] a, double[] b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    private static double[] Cross(double[] a, double[] b) =>
        [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
    private static double Length(double[] v) => double.Hypot(double.Hypot(v[0], v[1]), v[2]);

    /// <summary>KitReader.Normalize, as FaceRecords ports it.</summary>
    private static double[]? Normalize(double[] v)
    {
        if (!v.All(double.IsFinite))
            return null;
        var scale = Math.Max(Math.Abs(v[0]), Math.Max(Math.Abs(v[1]), Math.Abs(v[2])));
        if (scale == 0)
            return null;
        var scaled = Scale(v, 1 / scale);
        return Scale(scaled, 1 / Length(scaled));
    }

    private static double Positive(double value, string field) => double.IsFinite(value) && value > 0 ? value : throw Invalid(field);
    private static LocatorRefusalException Invalid(string field) => new($"SolidWorks returned invalid {field} for the edge.");
}
