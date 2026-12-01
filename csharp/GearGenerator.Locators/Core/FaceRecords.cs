// One face's geometry as Kit.Read.Faces' records give it (SwAgent.Kit/FaceTypes.cs at 690c698), measured from the
// numbers SolidWorks returned for that face: a port of KitReader.Faces' TryReadPlane and TryReadCylinder without the
// axis query (whose fields are written null), so jobs/locators.classify_face takes the record unchanged. Pure: the
// interop layer reads the numbers (ISurface.PlaneParams / CylinderParams, IFace2.FaceInSurfaceSense, GetBox,
// GetUVBounds, ISurface.Evaluate, GetArea) and hands them here.
//
// Kit measures a part's faces in the part's own coordinates; so does the locator read (the face it measures is the
// part-level face the r1/r3 route found). Metres and unit directions, the record's own units; locators.locate_face is
// the one place they become assembly millimetres.

namespace GearGenerator.Locators;

/// <summary>A face record as plain data (SW-Agent's SetResult takes dictionaries, lists and scalars).</summary>
public static class FaceRecords
{
    /// <summary>swSurfaceTypes_e: the two surfaces a record is measured for (ISurface.Identity).</summary>
    public const int PlaneSurface = 4001;
    public const int CylinderSurface = 4002;

    /// <summary>
    /// A PlanarFaceInfo: <paramref name="planeParams"/> is PlaneParams (normal, then a root point);
    /// <paramref name="box"/> GetBox (min, then max corner). The normal is turned outward when the face runs against
    /// its surface (FaceInSurfaceSense), as Kit does.
    /// </summary>
    public static Dictionary<string, object?> Plane(double[] planeParams, bool faceInSurfaceSense, double[] box, double area)
    {
        var p = Numbers(planeParams, 6, "plane parameters");
        var normal = Normalize(At(p, 0)) ?? throw Invalid("plane normal");
        if (faceInSurfaceSense)
            normal = Scale(normal, -1);
        var origin = At(p, 3);
        var signed = Finite(Dot(origin, normal), "plane offset");
        var b = Numbers(box, 6, "plane bounds");
        if (b[0] > b[3] || b[1] > b[4] || b[2] > b[5])
            throw Invalid("plane bounds");
        return new Dictionary<string, object?>(StringComparer.Ordinal)
        {
            ["normal"] = Xyz(normal),
            ["signedDistanceMetres"] = signed + 0.0,
            ["areaSquareMetres"] = Positive(area, "face area"),
            ["minMetres"] = Xyz(At(b, 0)),
            ["maxMetres"] = Xyz(At(b, 3)),
            ["axisDistanceMetres"] = null,
        };
    }

    /// <summary>
    /// A CylindricalFaceInfo: <paramref name="cylinderParams"/> is CylinderParams (axis point, axis, radius);
    /// <paramref name="uv"/> GetUVBounds; <paramref name="low"/> Evaluate(mid u, v0, 1, 0) (point, d/du, normal) and
    /// <paramref name="high"/> Evaluate(mid u, v1, 0, 0). Concave (a hole) by the surface normal against the radial
    /// direction, turned by FaceInSurfaceSense, as Kit does.
    /// </summary>
    public static Dictionary<string, object?> Cylinder(double[] cylinderParams, double[] uv, double[] low, double[] high,
        bool faceInSurfaceSense, double area)
    {
        var p = Numbers(cylinderParams, 7, "cylinder parameters");
        var axisPoint = At(p, 0);
        var axis = Normalize(At(p, 3)) ?? throw Invalid("cylinder axis");
        var radius = Positive(p[6], "cylinder radius");
        var bounds = Numbers(uv, 4, "cylinder trim bounds");
        var span = Positive(bounds[1] - bounds[0], "cylinder angular span");
        Positive(bounds[3] - bounds[2], "cylinder axial parameter span");
        var start = Numbers(low, 9, "cylinder start");
        var end = Numbers(high, 6, "cylinder end");
        var radians = Positive(span * (Length(At(start, 3)) / radius), "cylinder angular extent");
        if (radians > Math.Tau + 1e-8)
            throw Invalid("cylinder angular extent");
        var axial = Sub(At(end, 0), At(start, 0));
        var length = Positive(Math.Abs(Dot(axial, axis)), "cylinder axial length");
        var radial = Cross(axis, Cross(Sub(At(start, 0), axisPoint), axis));
        var direction = Normalize(radial) ?? throw Invalid("cylinder radial direction");
        var normal = Normalize(At(start, 6)) ?? throw Invalid("cylinder surface normal");
        var alignment = Dot(direction, normal);
        if (Math.Abs(alignment) < 1 - 1e-8)
            throw Invalid("cylinder normal alignment");
        var concave = faceInSurfaceSense ? alignment > 0 : alignment < 0;
        return new Dictionary<string, object?>(StringComparer.Ordinal)
        {
            ["radiusMetres"] = radius,
            ["axisPointMetres"] = Xyz(axisPoint),
            ["axisDirection"] = Xyz(axis),
            ["angularExtentDegrees"] = Math.Min(radians, Math.Tau) * (180 / Math.PI),
            ["axialLengthMetres"] = length,
            ["areaSquareMetres"] = Positive(area, "face area"),
            ["concave"] = concave,
            ["axisOffsetMetres"] = null,
            ["axisAngleDegrees"] = null,
        };
    }

    /// <summary>A FaceSurfaceCount for one face of any other surface: its ISurface.Identity, count 1.</summary>
    public static Dictionary<string, object?> Other(int surfaceIdentity) => new(StringComparer.Ordinal)
    {
        ["surfaceIdentity"] = surfaceIdentity,
        ["count"] = 1,
    };

    private static Dictionary<string, object?> Xyz(double[] v) => new(StringComparer.Ordinal)
    {
        ["x"] = v[0] + 0.0,
        ["y"] = v[1] + 0.0,
        ["z"] = v[2] + 0.0,
    };

    private static double[] Numbers(double[]? value, int length, string field) =>
        value is { } data && data.Length == length && data.All(double.IsFinite) ? data : throw Invalid(field);

    private static double[] At(double[] d, int i) => [d[i], d[i + 1], d[i + 2]];
    private static double[] Sub(double[] a, double[] b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
    private static double[] Scale(double[] v, double s) => [v[0] * s, v[1] * s, v[2] * s];
    private static double Dot(double[] a, double[] b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    private static double[] Cross(double[] a, double[] b) =>
        [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
    private static double Length(double[] v) => double.Hypot(double.Hypot(v[0], v[1]), v[2]);

    /// <summary>KitReader.Normalize: scaled by the largest component first, so a tiny vector normalises cleanly.</summary>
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

    private static double Finite(double value, string field) => double.IsFinite(value) ? value : throw Invalid(field);
    private static double Positive(double value, string field) => double.IsFinite(value) && value > 0 ? value : throw Invalid(field);
    private static LocatorRefusalException Invalid(string field) => new($"SolidWorks returned invalid {field} for the face.");
}
