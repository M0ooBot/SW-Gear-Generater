using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>
/// Where a component is: <c>layout.Frame</c>. <see cref="Rotation"/> is 9 numbers by rows,
/// <c>v_assembly = R · v_part + At</c>; <see cref="At"/> the part's origin in the assembly, mm.
/// </summary>
public sealed record Frame(IReadOnlyList<double> Rotation, Vec3 At)
{
    public static readonly Frame Identity = new([1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0], new Vec3(0, 0, 0));

    /// <summary>The part's own +Z in the assembly (the rotation's third column): a gear's axis.</summary>
    public Vec3 Axis => new(Rotation[2], Rotation[5], Rotation[8]);

    /// <summary>The part's own +Y in the assembly (the second column): the Top plane's normal.</summary>
    public Vec3 OwnY => new(Rotation[1], Rotation[4], Rotation[7]);

    /// <summary>The part's own +X in the assembly (the first column): the Right plane's normal.</summary>
    public Vec3 OwnX => new(Rotation[0], Rotation[3], Rotation[6]);
}

/// <summary>
/// The placement recipe and the frame maths: the 16 numbers <c>IMathUtility.CreateTransform</c> takes and
/// <c>IMathTransform.ArrayData</c> gives (<c>swcom.place_component</c>, <c>component_frame</c>), the read-back check, and
/// the turn between two frames (<c>swbuild.turn_between</c>, held to Python's by exported vectors). Pure. Millimetres
/// become metres here and nowhere else in this library.
/// </summary>
public static class Frames
{
    /// <summary><c>swcom.MM_PER_METRE</c>.</summary>
    public const double MmPerMetre = 1000.0;

    /// <summary>
    /// <c>place_component</c>'s array: the rotation in columns (<c>columns = [rotation[i*3+j] for j in range(3) for i in
    /// range(3)]</c>), then the translation in metres, the scale 1 and three zeros.
    /// </summary>
    public static double[] TransformData(IReadOnlyList<double> rotationRows, Vec3 atMm)
    {
        ArgumentNullException.ThrowIfNull(rotationRows);
        if (rotationRows.Count != 9)
            throw new ArgumentException("A rotation is 9 numbers.", nameof(rotationRows));
        var data = new double[16];
        var k = 0;
        for (var j = 0; j < 3; j++)
        {
            for (var i = 0; i < 3; i++)
                data[k++] = rotationRows[i * 3 + j];
        }
        data[9] = atMm.X / MmPerMetre;
        data[10] = atMm.Y / MmPerMetre;
        data[11] = atMm.Z / MmPerMetre;
        data[12] = 1.0;
        return data;
    }

    /// <summary>The frame a <c>Transform2.ArrayData</c> holds (<c>component_frame</c>: the first nine are the
    /// rotation by columns, then the translation in metres). Refuses an array that is not 16 finite numbers, or whose
    /// scale is not 1.</summary>
    /// <exception cref="SolidWorksRefusalException">It is not a frame.</exception>
    public static Frame FromTransformData(IReadOnlyList<double>? data, string what)
    {
        if (data is null || data.Count < 13 || data.Take(13).Any(v => !double.IsFinite(v)))
            throw new SolidWorksRefusalException($"SolidWorks gave no readable transform for {what}.");
        if (Math.Abs(data[12] - 1.0) > 1e-12)
            throw new SolidWorksRefusalException($"{what} is scaled by {PyText.Repr(data[12])}, so its frame is not a placement.");
        var rows = new double[9];
        for (var j = 0; j < 3; j++)
        {
            for (var i = 0; i < 3; i++)
                rows[i * 3 + j] = data[j * 3 + i] + 0.0;
        }
        return new Frame(rows, new Vec3(data[9] * MmPerMetre, data[10] * MmPerMetre, data[11] * MmPerMetre));
    }

    /// <summary>
    /// <c>place_component</c>'s read-back: the largest rotation entry difference and the largest origin difference in
    /// mm, between what was put (<paramref name="put"/>, 16 numbers) and what <c>Transform2</c> reads.
    /// </summary>
    public static (double Rotation, double OriginMm) PutError(IReadOnlyList<double> put, IReadOnlyList<double> got)
    {
        ArgumentNullException.ThrowIfNull(put);
        ArgumentNullException.ThrowIfNull(got);
        if (put.Count < 12 || got.Count < 12)
            return (double.PositiveInfinity, double.PositiveInfinity);
        var rotation = 0.0;
        for (var i = 0; i < 9; i++)
            rotation = Math.Max(rotation, Math.Abs(got[i] - put[i]));
        var moved = 0.0;
        for (var i = 0; i < 3; i++)
            moved = Math.Max(moved, Math.Abs(got[9 + i] - put[9 + i]));
        return (double.IsNaN(rotation) ? double.PositiveInfinity : rotation,
                double.IsNaN(moved) ? double.PositiveInfinity : moved * MmPerMetre);
    }

    /// <summary>Whether <paramref name="rows"/> is 9 finite numbers forming a proper rotation (orthonormal rows,
    /// determinant +1) to <paramref name="tolerance"/>.</summary>
    public static bool IsRotation(IReadOnlyList<double> rows, double tolerance = AssemblyFindings.OrthonormalTolerance)
    {
        ArgumentNullException.ThrowIfNull(rows);
        if (rows.Count != 9 || rows.Any(v => !double.IsFinite(v)))
            return false;
        for (var i = 0; i < 3; i++)
        {
            for (var j = 0; j < 3; j++)
            {
                var dot = rows[i * 3] * rows[j * 3] + rows[i * 3 + 1] * rows[j * 3 + 1] + rows[i * 3 + 2] * rows[j * 3 + 2];
                if (Math.Abs(dot - (i == j ? 1.0 : 0.0)) > tolerance)
                    return false;
            }
        }
        var det = rows[0] * (rows[4] * rows[8] - rows[5] * rows[7])
                - rows[1] * (rows[3] * rows[8] - rows[5] * rows[6])
                + rows[2] * (rows[3] * rows[7] - rows[4] * rows[6]);
        return Math.Abs(det - 1.0) <= tolerance;
    }

    /// <summary>
    /// <c>swbuild.turn_between</c>: the turn about frame a's own Z that takes rotation a to rotation b, radians in
    /// (−π, π], positive the right-handed way about a's own +Z; null when they differ otherwise (a tilt, a gear turned
    /// over): <c>M = Raᵀ·Rb</c> must be a turn about local Z to <paramref name="tolerance"/> per entry.
    /// </summary>
    public static double? TurnBetween(IReadOnlyList<double> a, IReadOnlyList<double> b,
                                      double tolerance = AssemblyFindings.PoseTolerance)
    {
        ArgumentNullException.ThrowIfNull(a);
        ArgumentNullException.ThrowIfNull(b);
        var m = new double[3, 3];
        for (var i = 0; i < 3; i++)
        {
            for (var j = 0; j < 3; j++)
            {
                var sum = 0.0;
                for (var k = 0; k < 3; k++)
                    sum += a[k * 3 + i] * b[k * 3 + j];
                m[i, j] = sum;
            }
        }
        var turn = Math.Atan2(m[1, 0], m[0, 0]);
        var c = Math.Cos(turn);
        var s = Math.Sin(turn);
        double[,] aboutZ = { { c, -s, 0.0 }, { s, c, 0.0 }, { 0.0, 0.0, 1.0 } };
        for (var i = 0; i < 3; i++)
        {
            for (var j = 0; j < 3; j++)
            {
                if (!(Math.Abs(m[i, j] - aboutZ[i, j]) <= tolerance))
                    return null;
            }
        }
        return turn;
    }

    /// <summary>
    /// What differs between a frame a job was planned or checked on and one SolidWorks reads, as
    /// <c>assembly_plan._frame_moved</c> says it: "" when they agree to <paramref name="tolerance"/> (mm per origin
    /// coordinate, and per rotation entry), else a sentence naming <paramref name="who"/>.
    /// </summary>
    public static string Moved(string who, Frame planned, Frame read, double tolerance = AssemblyFindings.PoseTolerance)
    {
        ArgumentNullException.ThrowIfNull(planned);
        ArgumentNullException.ThrowIfNull(read);
        var off = Math.Max(Math.Abs(read.At.X - planned.At.X),
                           Math.Max(Math.Abs(read.At.Y - planned.At.Y), Math.Abs(read.At.Z - planned.At.Z)));
        if (!(off <= tolerance))
            return $"{who} has moved {Mm(off)} mm since it was placed";
        var axis = Diff(read.Axis, planned.Axis);
        if (!(axis <= tolerance))
            return $"{who}'s axis has turned since it was placed, so it is off its shaft";
        var rotation = 0.0;
        for (var i = 0; i < 9; i++)
            rotation = Math.Max(rotation, Math.Abs(read.Rotation[i] - planned.Rotation[i]));
        if (!(rotation <= tolerance))
            return $"{who} has been turned about its axis since it was placed";
        return "";
    }

    /// <summary>The angle, degrees in [0, 180], between two directions (<c>swcom.own_axes_angle</c>).</summary>
    public static double AngleDeg(Vec3 a, Vec3 b)
    {
        var ua = Unit(a);
        var ub = Unit(b);
        var dot = Math.Clamp(ua.X * ub.X + ua.Y * ub.Y + ua.Z * ub.Z, -1.0, 1.0);
        return Math.Acos(dot) * 180.0 / Math.PI;
    }

    /// <summary><c>swcom.axes_parallel</c>: <c>|â × b̂| &lt; 1e-9</c>.</summary>
    public static bool Parallel(Vec3 a, Vec3 b)
    {
        var c = Cross(Unit(a), Unit(b));
        return Math.Sqrt(c.X * c.X + c.Y * c.Y + c.Z * c.Z) < AssemblyFindings.ParallelTolerance;
    }

    /// <summary><c>swcom.lines_meet</c>: two lines (a point and a direction each, mm) meet when the distance between
    /// them along their common normal is at most <see cref="AssemblyFindings.MeetTolerance"/>. Not for parallel
    /// lines.</summary>
    public static bool LinesMeet(Vec3 pa, Vec3 a, Vec3 pb, Vec3 b)
    {
        var n = Cross(Unit(a), Unit(b));
        var size = Math.Sqrt(n.X * n.X + n.Y * n.Y + n.Z * n.Z);
        var w = new Vec3(pb.X - pa.X, pb.Y - pa.Y, pb.Z - pa.Z);
        return Math.Abs(w.X * n.X + w.Y * n.Y + w.Z * n.Z) / size <= AssemblyFindings.MeetTolerance;
    }

    public static Vec3 Unit(Vec3 v)
    {
        var n = Math.Sqrt(v.X * v.X + v.Y * v.Y + v.Z * v.Z);
        return new Vec3(v.X / n, v.Y / n, v.Z / n);
    }

    public static Vec3 Cross(Vec3 u, Vec3 v) =>
        new(u.Y * v.Z - u.Z * v.Y, u.Z * v.X - u.X * v.Z, u.X * v.Y - u.Y * v.X);

    private static double Diff(Vec3 a, Vec3 b) =>
        Math.Max(Math.Abs(a.X - b.X), Math.Max(Math.Abs(a.Y - b.Y), Math.Abs(a.Z - b.Z)));

    /// <summary><c>assembly_plan._deg</c>'s form: three places, trailing zeros dropped.</summary>
    public static string Mm(double value) => Trim(value);

    public static string Deg(double value) => Trim(value);

    private static string Trim(double value)
    {
        if (!double.IsFinite(value))
            return PyText.Repr(value);
        var s = PyText.Fixed(value, 3);
        if (s.Contains('.', StringComparison.Ordinal))
            s = s.TrimEnd('0').TrimEnd('.');
        return s;
    }
}
