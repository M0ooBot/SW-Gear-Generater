using System.Globalization;
using System.Numerics;
using System.Text;
using System.Text.RegularExpressions;

namespace GearGenerator.Jobs;

/// <summary>
/// Python's text forms, so every sentence and log line the C# writes is the one <c>swbuild</c> and
/// <c>gears/base.describe</c> write: <c>repr</c> of a string and a float, <c>round(x, n)</c>, <c>f"{x:.Nf}"</c>,
/// <c>f"{x:g}"</c>, <c>equations.literal</c>, <c>equation_text</c> and <c>split_equation</c>. Rounding is done on the
/// double's exact binary value, half to even, as CPython does; nothing here goes through the current culture.
/// </summary>
public static partial class PyText
{
    private static readonly CultureInfo Invariant = CultureInfo.InvariantCulture;

    // -- strings --------------------------------------------------------------------------------------------------

    /// <summary>Python's <c>repr(str)</c>: single quotes unless the text holds a single quote and no double one;
    /// backslash, the quote, <c>\t \n \r</c> and unprintable characters escaped.</summary>
    public static string Repr(string? text)
    {
        text ??= "";
        var quote = text.Contains('\'', StringComparison.Ordinal) && !text.Contains('"', StringComparison.Ordinal)
            ? '"' : '\'';
        var b = new StringBuilder(text.Length + 2).Append(quote);
        for (var i = 0; i < text.Length; i++)
        {
            var c = text[i];
            if (c == quote || c == '\\')
            {
                b.Append('\\').Append(c);
                continue;
            }
            switch (c)
            {
                case '\t': b.Append("\\t"); continue;
                case '\n': b.Append("\\n"); continue;
                case '\r': b.Append("\\r"); continue;
            }
            int codePoint;
            var width = 1;
            if (char.IsHighSurrogate(c) && i + 1 < text.Length && char.IsLowSurrogate(text[i + 1]))
            {
                codePoint = char.ConvertToUtf32(c, text[i + 1]);
                width = 2;
            }
            else
            {
                codePoint = c;
            }
            if (Printable(codePoint, text, i))
            {
                b.Append(text, i, width);
            }
            else if (codePoint < 0x100)
            {
                b.Append("\\x").Append(codePoint.ToString("x2", Invariant));
            }
            else if (codePoint < 0x10000)
            {
                b.Append("\\u").Append(codePoint.ToString("x4", Invariant));
            }
            else
            {
                b.Append("\\U").Append(codePoint.ToString("x8", Invariant));
            }
            i += width - 1;
        }
        return b.Append(quote).ToString();
    }

    private static bool Printable(int codePoint, string text, int index)
    {
        if (codePoint == ' ')
        {
            return true;
        }
        if (codePoint < 0x20 || codePoint == 0x7f)
        {
            return false;
        }
        var category = codePoint >= 0x10000
            ? CharUnicodeInfo.GetUnicodeCategory(text, index)
            : CharUnicodeInfo.GetUnicodeCategory((char)codePoint);
        return category switch
        {
            UnicodeCategory.Control or UnicodeCategory.Format or UnicodeCategory.Surrogate
                or UnicodeCategory.PrivateUse or UnicodeCategory.OtherNotAssigned or UnicodeCategory.LineSeparator
                or UnicodeCategory.ParagraphSeparator or UnicodeCategory.SpaceSeparator => false,
            _ => true,
        };
    }

    // -- floats ---------------------------------------------------------------------------------------------------

    /// <summary>Python's <c>repr(float)</c>: the shortest text that reads back as the same double, laid out as
    /// CPython lays it out (<c>25.0</c>, <c>0.0001</c>, <c>1e-05</c>, <c>1e+16</c>, <c>inf</c>, <c>nan</c>).</summary>
    public static string Repr(double value)
    {
        if (double.IsNaN(value))
        {
            return "nan";
        }
        if (double.IsInfinity(value))
        {
            return value > 0 ? "inf" : "-inf";
        }
        // .NET's "R" is the shortest round-trip text; take its digits and decimal exponent, then lay them out.
        var (negative, digits, exponent) = Shortest(value);
        var sign = negative ? "-" : "";
        if (exponent < -4 || exponent >= 16)
        {
            var mantissa = digits.Length == 1 ? digits : digits[..1] + "." + digits[1..];
            return sign + mantissa + "e" + (exponent < 0 ? "-" : "+") + Math.Abs(exponent).ToString("00", Invariant);
        }
        return sign + Positional(digits, exponent, forceFraction: true);
    }

    /// <summary>The shortest round-trip digits (no leading or trailing zeros, "0" for zero) and the decimal exponent
    /// of the first digit.</summary>
    private static (bool Negative, string Digits, int Exponent) Shortest(double value)
    {
        var negative = value < 0 || (value == 0 && double.IsNegative(value));
        // "R" is the shortest text that reads back as the same double; normalise it whatever its layout.
        var text = Math.Abs(value).ToString("R", Invariant);
        var exponent = 0;
        var e = text.IndexOfAny(['E', 'e']);
        if (e >= 0)
        {
            exponent = int.Parse(text[(e + 1)..], NumberStyles.AllowLeadingSign, Invariant);
            text = text[..e];
        }
        var dot = text.IndexOf('.', StringComparison.Ordinal);
        var whole = dot < 0 ? text : text[..dot];
        var fraction = dot < 0 ? "" : text[(dot + 1)..];
        var all = whole + fraction;
        var pointAt = whole.Length + exponent;      // the decimal point sits after this many digits of `all`
        var lead = 0;
        while (lead < all.Length - 1 && all[lead] == '0')
        {
            lead++;
        }
        all = all[lead..];
        pointAt -= lead;
        all = all.TrimEnd('0');
        if (all.Length == 0)
        {
            return (negative, "0", 0);
        }
        return (negative, all, pointAt - 1);
    }

    /// <summary>Digits with the first at 10^exponent, written positionally; <paramref name="forceFraction"/> adds
    /// ".0" to a whole number (repr's way).</summary>
    private static string Positional(string digits, int exponent, bool forceFraction)
    {
        string whole, fraction;
        if (exponent < 0)
        {
            whole = "0";
            fraction = new string('0', -exponent - 1) + digits;
        }
        else if (digits.Length <= exponent + 1)
        {
            whole = digits + new string('0', exponent + 1 - digits.Length);
            fraction = "";
        }
        else
        {
            whole = digits[..(exponent + 1)];
            fraction = digits[(exponent + 1)..];
        }
        fraction = fraction.TrimEnd('0');
        if (fraction.Length == 0)
        {
            return forceFraction ? whole + ".0" : whole;
        }
        return whole + "." + fraction;
    }

    /// <summary>Python's <c>f"{value:.{places}f}"</c>: the exact value rounded half to even at
    /// <paramref name="places"/> decimals (<c>-0.0000</c> kept, as Python keeps it).</summary>
    public static string Fixed(double value, int places)
    {
        if (!double.IsFinite(value))
        {
            return double.IsNaN(value) ? "nan" : value > 0 ? "inf" : "-inf";
        }
        var negative = value < 0 || (value == 0 && double.IsNegative(value));
        var scaled = RoundScaled(Math.Abs(value), places);        // |value| · 10^places, rounded to an integer
        var text = scaled.ToString(Invariant);
        if (places > 0)
        {
            if (text.Length <= places)
            {
                text = new string('0', places - text.Length + 1) + text;
            }
            text = text[..^places] + "." + text[^places..];
        }
        return (negative ? "-" : "") + text;
    }

    /// <summary>Python's <c>round(value, places)</c> for a float: the double nearest the exact value rounded half to
    /// even at <paramref name="places"/> decimals.</summary>
    public static double Round(double value, int places)
    {
        if (!double.IsFinite(value))
        {
            return value;
        }
        var rounded = double.Parse(Fixed(value, places), NumberStyles.Float, Invariant);
        // round() keeps the sign of a value that rounds to zero (round(-0.0001, 3) is -0.0).
        return rounded == 0 && (value < 0 || double.IsNegative(value)) ? -0.0 : rounded;
    }

    /// <summary>Python's <c>f"{value:g}"</c>: six significant digits, half to even on the exact value, trailing zeros
    /// dropped; scientific when the exponent is below -4 or at least 6.</summary>
    public static string General(double value, int precision = 6)
    {
        if (!double.IsFinite(value))
        {
            return double.IsNaN(value) ? "nan" : value > 0 ? "inf" : "-inf";
        }
        var negative = value < 0 || (value == 0 && double.IsNegative(value));
        var sign = negative ? "-" : "";
        var magnitude = Math.Abs(value);
        if (magnitude == 0)
        {
            return sign + "0";
        }
        // The exponent after rounding to `precision` significant digits.
        var exponent = (int)Math.Floor(Math.Log10(magnitude));
        BigInteger digits;
        for (var attempt = 0; ; attempt++)
        {
            digits = RoundScaled(magnitude, precision - 1 - exponent);
            var length = digits.ToString(Invariant).Length;
            if (length == precision)
            {
                break;
            }
            exponent += length > precision ? 1 : -1;     // Log10 was off by one, or rounding carried a digit
            if (attempt > 3)
            {
                break;
            }
        }
        var text = digits.ToString(Invariant).TrimEnd('0');
        if (text.Length == 0)
        {
            text = "0";
        }
        if (exponent < -4 || exponent >= precision)
        {
            var mantissa = text.Length == 1 ? text : text[..1] + "." + text[1..];
            return sign + mantissa + "e" + (exponent < 0 ? "-" : "+") + Math.Abs(exponent).ToString("00", Invariant);
        }
        return sign + Positional(text, exponent, forceFraction: false);
    }

    /// <summary><paramref name="magnitude"/> (finite, not negative) times 10^<paramref name="places"/>, rounded half
    /// to even to an integer, on the double's exact value.</summary>
    private static BigInteger RoundScaled(double magnitude, int places)
    {
        // magnitude = mantissa · 2^shift exactly.
        var bits = BitConverter.DoubleToInt64Bits(magnitude);
        var biased = (int)((bits >> 52) & 0x7FF);
        var mantissa = bits & 0xFFFFFFFFFFFFFL;
        int shift;
        if (biased == 0)
        {
            shift = -1074;
        }
        else
        {
            mantissa |= 1L << 52;
            shift = biased - 1075;
        }
        var numerator = new BigInteger(mantissa);
        var denominator = BigInteger.One;
        if (shift >= 0)
        {
            numerator <<= shift;
        }
        else
        {
            denominator <<= -shift;
        }
        if (places >= 0)
        {
            numerator *= BigInteger.Pow(10, places);
        }
        else
        {
            denominator *= BigInteger.Pow(10, -places);
        }
        var quotient = BigInteger.DivRem(numerator, denominator, out var remainder);
        var twice = remainder * 2;
        if (twice > denominator || (twice == denominator && !quotient.IsEven))
        {
            quotient += 1;
        }
        return quotient;
    }

    // -- equations.py ------------------------------------------------------------------------------------------------

    /// <summary><c>equations.fmt9</c>: fixed point, nine decimals, no negative zero.</summary>
    public static string Fmt9(double value)
    {
        if (!double.IsFinite(value))
        {
            throw new ArgumentOutOfRangeException(nameof(value), $"Refusing to write a non-finite number ({Repr(value)}).");
        }
        var text = Fixed(value, 9);
        if (text.StartsWith('-') && text.AsSpan(1).IndexOfAnyExcept("0.") < 0)
        {
            text = text[1..];
        }
        return text;
    }

    /// <summary><c>equations.literal</c>: <see cref="Fmt9"/> without trailing zeros (<c>25</c>, <c>1.5</c>).</summary>
    public static string Literal(double value)
    {
        var text = Fmt9(value);
        if (text.Contains('.', StringComparison.Ordinal))
        {
            text = text.TrimEnd('0').TrimEnd('.');
        }
        return text is "" or "-0" ? "0" : text;
    }

    /// <summary><c>equations.equation_text</c>: <c>"Module"= 1.5</c>. A name holding a double quote is refused, as
    /// <c>equations.quote</c> refuses it.</summary>
    public static string EquationText(string name, string expression)
    {
        ArgumentNullException.ThrowIfNull(name);
        if (name.Contains('"', StringComparison.Ordinal))
        {
            throw new SolidWorksRefusalException($"A name cannot contain a double quote (got {Repr(name)}).");
        }
        return "\"" + name + "\"= " + expression;
    }

    // Python's re.match without flags: "." stops at a newline and "$" matches at the end or before a final newline,
    // which is .NET's behaviour with no options too.
    [GeneratedRegex("^\\s*\"([^\"]+)\"\\s*=\\s*(.*)$", RegexOptions.CultureInvariant)]
    private static partial Regex EquationPattern();

    /// <summary><c>equations.split_equation</c>: <c>'"Module"= 1.5'</c> -> <c>("Module", "1.5")</c>; null when the
    /// text is not of that form (Python raises <c>EquationError</c>).</summary>
    public static (string Name, string Expression)? SplitEquation(string text)
    {
        ArgumentNullException.ThrowIfNull(text);
        var match = EquationPattern().Match(text);
        return match.Success ? (match.Groups[1].Value, match.Groups[2].Value) : null;
    }

    /// <summary><c>Session.equation_values</c> over <paramref name="rows"/>: each <c>"name"= …</c> row's name to its
    /// value, a later name winning, a row of another form skipped.</summary>
    public static IReadOnlyDictionary<string, double> EquationValues(IEnumerable<EquationRow> rows)
    {
        ArgumentNullException.ThrowIfNull(rows);
        var values = new Dictionary<string, double>(StringComparer.Ordinal);
        foreach (var row in rows)
        {
            var split = SplitEquation(row.Text);
            if (split is { } pair)
            {
                values[pair.Name] = row.Value;
            }
        }
        return values;
    }

    // -- base.py and swcom.py helpers ------------------------------------------------------------------------------

    /// <summary><c>base._fmt_point</c>: <c>(x, y)</c>, each <c>literal(round(v, 6))</c>.</summary>
    public static string Point(params double[] values) =>
        "(" + string.Join(", ", values.Select(v => Literal(Round(v, 6)))) + ")";

    /// <summary><c>swcom._vector_text</c> / <c>swbuild._vector</c>: <c>(0, 0.5, -0.866)</c>, three decimals at most.</summary>
    public static string Vector(IEnumerable<double> values) =>
        "(" + string.Join(", ", values.Select(v => General(Round(v, 3) + 0.0))) + ")";

    /// <summary>Python's <c>repr(tuple_of_floats)</c>: <c>(0.0, 0.0, 1.0)</c>; one item gets its trailing comma.</summary>
    public static string TupleRepr(IReadOnlyList<double> values) =>
        values.Count == 1 ? "(" + Repr(values[0]) + ",)" : "(" + string.Join(", ", values.Select(Repr)) + ")";

    /// <summary>Python's <c>str(int)</c>.</summary>
    public static string Int(int value) => value.ToString(Invariant);
}
