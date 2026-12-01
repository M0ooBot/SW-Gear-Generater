namespace GearGenerator.Worker.Tests;

/// <summary>
/// Guard 1's named fault csharp-rad-rounding (probe/results/csharp/m1/CALL-LOG-2026.md): the library's one degrees-to-
/// radians conversion, <c>GearSolidWorks.Rad</c>, held bit for bit to what swcom's <c>math.radians</c> gives. Each
/// expected value is CPython's <c>repr(math.radians(degrees))</c>; tests/test_worker_radians.py reads this file and
/// holds every pair to math.radians, so the table cannot drift from Python. No SolidWorks.
/// </summary>
public sealed class RadiansTests
{
    [Theory]
    // Measured on SOLIDWORKS 2026: helical's SweepCut twist. The old arithmetic gave 0.23713396603913034.
    [InlineData(13.586775433240762, 0.2371339660391303)]
    [InlineData(-13.586775433240762, -0.2371339660391303)]
    // herringbone_grooved's SweepCut twist (the other fixture with a SweepCut; not built in C# yet).
    [InlineData(14.851402215643631, 0.2592058672009623)]
    // Where degrees * Math.PI / 180.0 and math.radians part.
    [InlineData(3.0, 0.05235987755982989)]
    [InlineData(0.42857142857142855, 0.007479982508547126)]
    [InlineData(0.8571428571428571, 0.014959965017094252)]
    [InlineData(1.2857142857142858, 0.022439947525641383)]
    [InlineData(1.7142857142857142, 0.029919930034188504)]
    [InlineData(1e-300, 1.7453292519943295e-302)]
    // Where they agree.
    [InlineData(0.0, 0.0)]
    [InlineData(20.0, 0.3490658503988659)]
    [InlineData(30.0, 0.5235987755982988)]
    [InlineData(45.0, 0.7853981633974483)]
    [InlineData(90.0, 1.5707963267948966)]
    [InlineData(180.0, 3.141592653589793)]
    [InlineData(360.0, 6.283185307179586)]
    [InlineData(0.001, 1.7453292519943296e-05)]
    [InlineData(123.456789, 2.1547274519899178)]
    public void Rad_is_math_radians_bit_for_bit(double degrees, double pythonRadians)
    {
        Assert.Equal(BitConverter.DoubleToInt64Bits(pythonRadians),
            BitConverter.DoubleToInt64Bits(GearSolidWorks.Rad(degrees)));
    }

    /// <summary>The table above can tell the two formulas apart: on the measured twist the old arithmetic is the
    /// value the 2026 run sent, one unit in the last place from Python's.</summary>
    [Fact]
    public void The_old_arithmetic_is_what_the_2026_helical_run_sent()
    {
        const double twist = 13.586775433240762;
        var old = twist * Math.PI / 180.0;
        Assert.Equal(0.23713396603913034, old);
        Assert.Equal(BitConverter.Int64BitsToDouble(BitConverter.DoubleToInt64Bits(0.2371339660391303) + 1), old);
        Assert.NotEqual(BitConverter.DoubleToInt64Bits(old), BitConverter.DoubleToInt64Bits(GearSolidWorks.Rad(twist)));
    }
}
