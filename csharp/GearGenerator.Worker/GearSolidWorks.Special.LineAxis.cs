using GearGenerator.Jobs;

namespace GearGenerator.Worker;

// swcom.Session.line_axis (W6): a slanted shaft's axis in a layout part, made on the one line of a 3D sketch, and
// read back on its line. Python's route was first run on 2026 in W6's builds and confirmed on 2024 (32.5.0) by W6's
// confirming build (probe/results/sw2024/README.md: w6-workbook-assembly-20261114-224626-confirm, "S3's slanted axis
// read on its line after r5's build (off 0.0 mm)"). ISketchManager.Insert3DSketch(bool) is in the 2024 interop, so the
// AttributeError Python guards against cannot happen early-bound; the guard stays, for a COM refusal.
partial class GearSolidWorks
{
    /// <summary>swcom.LINE_TOLERANCE: mm, and per direction component, a line axis read back on its line.</summary>
    private const double SpecialLineTolerance = 1e-6;

    /// <summary>swcom.Session.line_axis: the 3D sketch "&lt;name without ' Axis'&gt; Line" holding one line from
    /// point to point + length·direction (model mm), the axis named name made on it, and the axis read back by
    /// GetRefAxisParams: off its line by more than 1e-6 mm, or not along it, is refused. Returns the kept name.
    /// Each failure that can be foreseen is its own sentence.</summary>
    public string LineAxis(string handle, string name, Vec3 point, Vec3 direction, double length)
    {
        Step($"line_axis {handle}");
        var unit = SpecialMaths.Unit([direction.X, direction.Y, direction.Z]);
        var start = SpecialMaths.Finite([point.X, point.Y, point.Z]);
        if (unit == null || start == null || !double.IsFinite(length) || length <= 0)
            throw Refuse($"The axis {name} was asked for with no direction or no length, so it is not made; that is a " +
                         "fault in Gear Generator.");
        var end = new[] { start[0] + length * unit[0], start[1] + length * unit[1], start[2] + length * unit[2] };
        var sketchName = name.EndsWith(" Axis", StringComparison.Ordinal)
            ? string.Concat(name.AsSpan(0, name.Length - " Axis".Length), " Line")
            : name + " Line";
        var shaft = sketchName.Substring(0, sketchName.Length - " Line".Length);
        var before = TopNames();
        var manager = Sketches();
        Put("AddToDB", true, () => manager.AddToDB = true);
        Put("DisplayWhenAdded", false, () => manager.DisplayWhenAdded = false);
        var opened = false;
        var segment = "";
        try
        {
            var called = false;
            try
            {
                Invoke("Insert3DSketch", () => manager.Insert3DSketch(true), true);
                called = true;
            }
            catch (Exception x) when (x is not OperationCanceledException && gone is null) { }
            if (called)
            {
                // Counted open once the call returns, so it is closed whatever follows; only a read that answers
                // "no sketch" says it did not open (closing then would open one instead).
                opened = true;
                try { opened = Call("ActiveSketch", () => manager.ActiveSketch) != null; }
                catch (Exception x) when (x is not OperationCanceledException && gone is null) { }
            }
            if (!opened)
                throw Refuse($"SolidWorks would not open a 3D sketch for the axis of {shaft}, so the slanted shaft " +
                             $"{shaft} is not laid out.");
            SketchSegment? line;
            try
            {
                line = Call("CreateLine", () => manager.CreateLine(M(start[0]), M(start[1]), M(start[2]), M(end[0]),
                        M(end[1]), M(end[2])),
                    M(start[0]), M(start[1]), M(start[2]), M(end[0]), M(end[1]), M(end[2]));
            }
            catch (Exception x) when (x is not OperationCanceledException && gone is null) { line = null; }
            if (line == null)
                throw Refuse($"SolidWorks would not draw the line of the axis of {shaft} in its 3D sketch, so the " +
                             $"slanted shaft {shaft} is not laid out.");
            segment = SpecialSegmentName(line);
        }
        finally
        {
            try
            {
                if (opened)
                    Invoke("Insert3DSketch", () => manager.Insert3DSketch(true), true);   // the toggle closes it
            }
            finally
            {
                Put("AddToDB", false, () => manager.AddToDB = false);
                Put("DisplayWhenAdded", true, () => manager.DisplayWhenAdded = true);
            }
        }
        if (Call("ActiveSketch", () => manager.ActiveSketch) != null)
            throw Refuse($"SolidWorks would not close the 3D sketch of the axis of {shaft}, so the slanted shaft " +
                         $"{shaft} is not laid out.");
        if (segment.Length == 0)
            throw Refuse($"SolidWorks gave the line of the axis of {shaft} no name to find it by, so the slanted shaft " +
                         $"{shaft} is not laid out.");
        var keptSketch = Rename(SpecialMadeSketch(before, shaft), sketchName);
        var full = $"{segment}@{keptSketch}";
        Clear();
        var extension = Call("Extension", () => doc.Extension);
        if (!(Call("SelectByID2", () => extension.SelectByID2(full, "EXTSKETCHSEGMENT", 0, 0, 0, false, 0, null, 0),
                  full, "EXTSKETCHSEGMENT", 0.0, 0.0, 0.0, false, 0, null, 0)
              && Selected() > 0))
            throw Refuse($"SolidWorks would not select the line {full} of the axis of {shaft}, so the slanted shaft " +
                         $"{shaft} is not laid out.");
        before = TopNames();
        var made = Call("InsertAxis2", () => doc.InsertAxis2(true), true);
        Clear();
        var seen = new HashSet<string>(before);
        var added = TopNames().Where(n => !seen.Contains(n)).ToList();
        if (!made || added.Count == 0)
            throw Refuse($"SolidWorks would not make the axis of {shaft} on its line, so the slanted shaft {shaft} is " +
                         "not laid out.");
        var kept = Rename(MadeSince(before, "RefAxis", "Making the axis"), name);
        handles[handle] = kept;
        var (at, along) = SpecialAxisParams(kept);
        var off = new[] { at[0] - start[0], at[1] - start[1], at[2] - start[2] };
        var reach = off[0] * unit[0] + off[1] * unit[1] + off[2] * unit[2];
        var miss = Math.Sqrt(Math.Max(0.0, off[0] * off[0] + off[1] * off[1] + off[2] * off[2] - reach * reach));
        var cosine = along[0] * unit[0] + along[1] * unit[1] + along[2] * unit[2];
        if (miss > SpecialLineTolerance || Math.Abs(Math.Abs(cosine) - 1.0) > SpecialLineTolerance)
            throw Refuse($"SolidWorks made the axis {kept} {SpecialText.G(miss, 2)} mm off its line, pointing " +
                         $"{SpecialText.Vector(along)} where the line points {SpecialText.Vector(unit)}, so the shaft " +
                         "would not be where the workbook puts it.");
        return kept;
    }

    /// <summary>swcom._segment_name: GetName, or "" when the segment will not name itself (it then cannot be
    /// selected by name, which the caller says).</summary>
    private string SpecialSegmentName(SketchSegment segment)
    {
        try { return Call("GetName", () => segment.GetName()) ?? ""; }
        catch (Exception x) when (x is not OperationCanceledException && gone is null) { return ""; }
    }

    /// <summary>swcom.Session._made_sketch: the one sketch closing the 3D sketch added at the top of the tree, read
    /// as 3DProfileFeature (a 2D sketch's ProfileFeature taken too, as Python takes it).</summary>
    private Feature SpecialMadeSketch(List<string> before, string shaft)
    {
        var seen = new HashSet<string>(before);
        var made = new List<Feature>();
        var f = First();
        while (f != null)
        {
            var type = seen.Contains(Nm(f)) ? "" : Tn(f);
            if (type == "3DProfileFeature" || type == "ProfileFeature")
                made.Add(f);
            f = Next(f);
        }
        if (made.Count != 1)
            throw Refuse($"Closing the 3D sketch of the axis of {shaft} left {made.Count} new sketches in the tree " +
                         "where it should leave one, so which is the axis's cannot be told.");
        return made[0];
    }

    /// <summary>swcom.Session._axis_params: IRefAxis.GetRefAxisParams of the axis named name (two points on it, in
    /// metres) as a point in mm and the unit direction from the first point to the second.</summary>
    private (double[] PointMm, double[] Along) SpecialAxisParams(string name)
    {
        var feature = ByName(name);
        if (Tn(feature) != "RefAxis")
            throw Refuse($"{name} in {Title()} is not an axis.");
        var specific = Call<object?>("GetSpecificFeature2", () => feature.GetSpecificFeature2());
        double[] values;
        if (specific is IRefAxis axis)
            values = SpecialDoubles(Call<object?>("GetRefAxisParams", () => axis.GetRefAxisParams()));
        else
            values = Array.Empty<double>();
        var along = values.Length >= 6
            ? SpecialMaths.Unit(new[] { values[3] - values[0], values[4] - values[1], values[5] - values[2] })
            : null;
        if (along == null)
            throw Refuse($"SolidWorks did not say where the axis {name} in {Title()} lies, so it cannot be checked.");
        return (new[] { values[0] * 1000, values[1] * 1000, values[2] * 1000 }, along);
    }

    /// <summary>The pure vector maths of swcom (_unit, _unit_free), held to Python's by the same cases.</summary>
    internal static class SpecialMaths
    {
        /// <summary>swcom._unit_free: three finite numbers, or null.</summary>
        public static double[]? Finite(IReadOnlyList<double>? point)
        {
            if (point == null || point.Count != 3)
                return null;
            foreach (var v in point)
                if (!double.IsFinite(v))
                    return null;
            return new[] { point[0], point[1], point[2] };
        }

        /// <summary>swcom._unit: the vector of length 1, or null when it is not three finite numbers with a
        /// length.</summary>
        public static double[]? Unit(IReadOnlyList<double>? vector)
        {
            var v = Finite(vector);
            if (v == null)
                return null;
            var length = Math.Sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
            if (!double.IsFinite(length) || length == 0)
                return null;
            return new[] { v[0] / length, v[1] / length, v[2] / length };
        }
    }

    /// <summary>Python's number formats where a sentence of swcom uses them, so the two say the same.</summary>
    internal static class SpecialText
    {
        /// <summary>Python's format(v, "g") at a precision (6 by default): the precision's significant figures,
        /// scientific when the exponent is below −4 or at least the precision, trailing zeros dropped.</summary>
        public static string G(double v, int precision = 6)
        {
            var ci = CultureInfo.InvariantCulture;
            if (double.IsNaN(v))
                return "nan";
            if (double.IsInfinity(v))
                return v > 0 ? "inf" : "-inf";
            var p = Math.Max(1, precision);
            if (v == 0)
                return double.IsNegative(v) ? "-0" : "0";
            var scientific = v.ToString("E" + (p - 1).ToString(ci), ci);   // "-1.23450E+004"
            var mark = scientific.IndexOf('E');
            var exponent = int.Parse(scientific.AsSpan(mark + 1), NumberStyles.AllowLeadingSign, ci);
            if (exponent < -4 || exponent >= p)
            {
                var mantissa = Trim(scientific.Substring(0, mark));
                return mantissa + "e" + (exponent < 0 ? "-" : "+") + Math.Abs(exponent).ToString("00", ci);
            }
            return Trim(v.ToString("F" + (p - 1 - exponent).ToString(ci), ci));
        }

        /// <summary>swcom._vector_text: "(0, 0.5, -0.866)", each component rounded to three decimals and shown as
        /// :g, a negative zero shown as 0.</summary>
        public static string Vector(IReadOnlyList<double> vector) =>
            "(" + string.Join(", ", vector.Select(v => G(Round(v, 3) + 0.0))) + ")";

        /// <summary>Python's round(v, digits): the binary value's exact decimal expansion rounded half to even at
        /// that many decimals, read back as the nearest double. Math.Round differs: it scales first, so 0.0005 (a
        /// hair above the tie in binary) goes to 0, where Python gives 0.001.</summary>
        public static double Round(double v, int digits)
        {
            if (!double.IsFinite(v) || digits < 0)
                return v;
            var ci = CultureInfo.InvariantCulture;
            var exact = Math.Abs(v).ToString("F" + (digits + 1100).ToString(ci), ci);   // every digit of a double
            var point = exact.IndexOf('.', StringComparison.Ordinal);
            var whole = exact.Substring(0, point);
            var kept = exact.Substring(point + 1, digits);
            var rest = exact.AsSpan(point + 1 + digits).TrimEnd('0');
            var digitsKept = (whole + kept).ToCharArray();
            var up = rest.Length > 0 && (rest[0] > '5' || (rest[0] == '5' && rest.Length > 1));
            if (rest.Length == 1 && rest[0] == '5')
                up = (digitsKept[^1] - '0') % 2 == 1;   // an exact tie: to even
            if (up)
            {
                var i = digitsKept.Length - 1;
                while (i >= 0 && digitsKept[i] == '9')
                    digitsKept[i--] = '0';
                if (i >= 0)
                    digitsKept[i]++;
                else
                    digitsKept = ("1" + new string(digitsKept)).ToCharArray();
            }
            var text = new string(digitsKept);
            var number = digits == 0 ? text : text.Insert(text.Length - digits, ".");
            var rounded = double.Parse(number, NumberStyles.Float, ci);
            return double.IsNegative(v) ? -rounded : rounded;
        }

        private static string Trim(string s) => s.Contains('.') ? s.TrimEnd('0').TrimEnd('.') : s;
    }
}
