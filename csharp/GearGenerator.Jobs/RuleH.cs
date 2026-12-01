namespace GearGenerator.Jobs;

/// <summary>
/// Rule H (W6-PLAN §2.6): whether a made gear mate turns its gears as they mesh. A port of
/// <c>swcom.sense_reading</c> (swcom.py:285), held to Python's by the exported cases of
/// <c>tests/test_swcom_sense.py</c> (PLAN-MCP §2.7 guard 3). Pure: no finding is read here; the gates are the callers'.
/// </summary>
public static class RuleH
{
    /// <summary>The reading: <see cref="Right"/>, and each entity's sense <c>τ = sign(d·g)</c>.</summary>
    public readonly record struct Reading(bool Right, int TauA, int TauB);

    /// <summary>
    /// H: a gear mate's <c>Reverse</c> is true exactly when it turns its two gears the same way about its two
    /// entities' own directions. <paramref name="directions"/> are the two <c>MateEntity</c> directions (assembly
    /// space) in ANY order; <paramref name="axes"/> the two gears' own +Z as placed, gear a first. Each direction is
    /// matched to the gear whose axis it lies along (<c>|d·g| ≥ </c><see cref="Findings.EntityAlong"/>), never by
    /// entity order. <paramref name="sameSense"/> is <c>k &gt; 0</c>. Right exactly when
    /// <c>Reverse == (sign(k)·τa·τb &gt; 0)</c>.
    /// </summary>
    /// <param name="reverse">What SolidWorks gave for <c>Reverse</c>: anything but a <see cref="bool"/> is refused,
    /// as Python refuses a non-bool.</param>
    /// <param name="directions">The two mate entities' directions, three numbers each, in any order.</param>
    /// <param name="axes">The two gears' own +Z as placed, gear a first.</param>
    /// <param name="sameSense">Whether the mesh turns its gears the same way about their own axes (<c>k &gt; 0</c>).</param>
    /// <param name="mate">The mate's name for the sentences, or <c>""</c>.</param>
    /// <exception cref="SolidWorksRefusalException">The reading cannot be made, with Python's sentence.</exception>
    /// <exception cref="SenseUnreadableException">The directions are not one along each gear's axis.</exception>
    public static Reading SenseReading(object? reverse, IReadOnlyList<IReadOnlyList<double>> directions,
                                       IReadOnlyList<IReadOnlyList<double>> axes, bool sameSense, string mate = "")
    {
        ArgumentNullException.ThrowIfNull(directions);
        ArgumentNullException.ThrowIfNull(axes);
        var called = string.IsNullOrEmpty(mate) ? "this gear mate" : $"the gear mate {mate}";
        var calledCapital = char.ToUpperInvariant(called[0]) + called[1..];
        if (reverse is not bool reversed)
        {
            throw new SolidWorksRefusalException(
                $"SolidWorks gave {PyValue(reverse)} for whether {called} is reversed, which is not yes or no, so which " +
                "way it turns cannot be read.");
        }
        if (directions.Count != 2 || axes.Count != 2)
        {
            throw new SolidWorksRefusalException(
                $"{calledCapital} did not say how it holds its two gear axes, so which way it turns cannot be read.");
        }
        var found = directions.Select(Unit).ToList();
        if (found.Any(d => d is null))
        {
            throw new SolidWorksRefusalException(
                $"{calledCapital} holds a gear axis with no direction, so which way it turns cannot be read.");
        }
        var wanted = axes.Select(Unit).ToList();
        if (wanted.Any(a => a is null))
        {
            throw new SolidWorksRefusalException(
                $"A gear of {called} was placed with no axis, so which way it turns cannot be judged; that is a fault " +
                "in Gear Generator.");
        }
        var f0 = found[0]!.Value;
        var f1 = found[1]!.Value;
        var w0 = wanted[0]!.Value;
        var w1 = wanted[1]!.Value;

        Vec3 da, db;
        if (Math.Abs(Along(f0, w0)) >= Findings.EntityAlong && Math.Abs(Along(f1, w1)) >= Findings.EntityAlong)
        {
            (da, db) = (f0, f1);
        }
        else if (Math.Abs(Along(f0, w1)) >= Findings.EntityAlong && Math.Abs(Along(f1, w0)) >= Findings.EntityAlong)
        {
            (da, db) = (f1, f0);
        }
        else
        {
            Vec3? stray = null;
            foreach (var d in new[] { f0, f1 })
            {
                if (Math.Abs(Along(d, w0)) < Findings.EntityAlong && Math.Abs(Along(d, w1)) < Findings.EntityAlong)
                {
                    stray = d;
                    break;
                }
            }
            var why = stray is { } s
                ? $"as pointing {Text(s)}, which is not along either gear's axis ({Text(w0)} or {Text(w1)})"
                : $"as pointing {Text(f0)} and {Text(f1)}, both along one gear's axis where it should hold one along " +
                  $"each ({Text(w0)} and {Text(w1)})";
            throw new SenseUnreadableException(
                $"SolidWorks reads the axes of {called} {why}, so the mate does not hold the axes the gears were " +
                "placed on, and nothing is guessed.", [f0, f1], [w0, w1]);
        }
        var tauA = Along(da, w0) > 0 ? 1 : -1;
        var tauB = Along(db, w1) > 0 ? 1 : -1;
        var right = reversed == ((sameSense ? 1 : -1) * tauA * tauB > 0);
        return new Reading(right, tauA, tauB);
    }

    /// <summary><c>swcom._unit</c>: the vector at length 1, or null when it is not three finite numbers with a
    /// length.</summary>
    public static Vec3? Unit(IReadOnlyList<double>? vector)
    {
        if (vector is null || vector.Count != 3 || vector.Any(v => !double.IsFinite(v)))
        {
            return null;
        }
        var length = Math.Sqrt(vector[0] * vector[0] + vector[1] * vector[1] + vector[2] * vector[2]);
        if (length < Findings.NoLength)
        {
            return null;
        }
        return new Vec3(vector[0] / length, vector[1] / length, vector[2] / length);
    }

    private static double Along(Vec3 d, Vec3 g) => d.X * g.X + d.Y * g.Y + d.Z * g.Z;

    private static string Text(Vec3 v) => PyText.Vector([v.X, v.Y, v.Z]);

    /// <summary>Python's <c>repr</c> of what came back for <c>Reverse</c>, for the refusal.</summary>
    private static string PyValue(object? value) => value switch
    {
        null => "None",
        string s => PyText.Repr(s),
        double d => PyText.Repr(d),
        float f => PyText.Repr(f),
        int i => PyText.Int(i),
        long l => l.ToString(System.Globalization.CultureInfo.InvariantCulture),
        _ => Convert.ToString(value, System.Globalization.CultureInfo.InvariantCulture) ?? "None",
    };
}
