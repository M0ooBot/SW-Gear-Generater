using System.Text.Json;
using System.Text.Json.Nodes;
using Xunit;

namespace GearGenerator.Jobs.Tests;

/// <summary>
/// One JSON value held to another as the fixtures mean it: objects with the same keys in the same order, arrays item
/// by item, strings and booleans exactly, and numbers exactly, an integer where the fixture has one (Python's
/// <c>int</c>, written with no point or exponent) and a double where it has a <c>float</c>. Nothing is rounded: both
/// sides read the same text with the same parser, so every number must come back bit for bit.
/// </summary>
internal static class JsonSame
{
    public static void Assert(JsonNode? expected, JsonNode? actual, string where)
    {
        var problem = Difference(expected, actual, where);
        if (problem is not null)
        {
            Xunit.Assert.Fail(problem);
        }
    }

    public static string? Difference(JsonNode? expected, JsonNode? actual, string where)
    {
        if (expected is null || actual is null)
        {
            return expected is null && actual is null ? null : $"{where}: expected {Show(expected)}, got {Show(actual)}";
        }
        switch (expected)
        {
            case JsonObject e:
            {
                if (actual is not JsonObject a)
                {
                    return $"{where}: expected an object, got {Show(actual)}";
                }
                var ek = e.Select(p => p.Key).ToList();
                var ak = a.Select(p => p.Key).ToList();
                if (!ek.SequenceEqual(ak, StringComparer.Ordinal))
                {
                    return $"{where}: expected keys [{string.Join(", ", ek)}], got [{string.Join(", ", ak)}]";
                }
                foreach (var key in ek)
                {
                    var problem = Difference(e[key], a[key], $"{where}.{key}");
                    if (problem is not null)
                    {
                        return problem;
                    }
                }
                return null;
            }
            case JsonArray e:
            {
                if (actual is not JsonArray a)
                {
                    return $"{where}: expected an array, got {Show(actual)}";
                }
                if (e.Count != a.Count)
                {
                    return $"{where}: expected {e.Count} items, got {a.Count}";
                }
                for (var i = 0; i < e.Count; i++)
                {
                    var problem = Difference(e[i], a[i], $"{where}[{i}]");
                    if (problem is not null)
                    {
                        return problem;
                    }
                }
                return null;
            }
            default:
                return Value(expected.AsValue(), actual, where);
        }
    }

    private static string? Value(JsonValue expected, JsonNode actual, string where)
    {
        if (actual is not JsonValue a)
        {
            return $"{where}: expected {Show(expected)}, got {Show(actual)}";
        }
        var kind = expected.GetValueKind();
        if (kind != a.GetValueKind())
        {
            return $"{where}: expected {Show(expected)}, got {Show(actual)}";
        }
        switch (kind)
        {
            case JsonValueKind.String:
                return expected.GetValue<string>() == a.GetValue<string>() ? null
                    : $"{where}: expected {Show(expected)}, got {Show(actual)}";
            case JsonValueKind.True:
            case JsonValueKind.False:
            case JsonValueKind.Null:
                return null;
            case JsonValueKind.Number:
            {
                var raw = expected.ToJsonString();
                var integer = !raw.Contains('.', StringComparison.Ordinal) && !raw.Contains('e', StringComparison.Ordinal)
                              && !raw.Contains('E', StringComparison.Ordinal);
                if (integer)
                {
                    if (!IsInteger(a, out var got) || got != expected.GetValue<long>())
                    {
                        return $"{where}: expected the whole number {raw}, got {Show(actual)}";
                    }
                    return null;
                }
                if (!a.TryGetValue<double>(out var value) && !TryElementDouble(a, out value))
                {
                    return $"{where}: expected the float {raw}, got {Show(actual)}";
                }
                if (IsInteger(a, out _) && !a.TryGetValue<double>(out _))
                {
                    return $"{where}: expected the float {raw}, got the whole number {Show(actual)}";
                }
                return value.Equals(expected.GetValue<double>()) ? null
                    : $"{where}: expected {raw}, got {value.ToString("R", System.Globalization.CultureInfo.InvariantCulture)}";
            }
            default:
                return $"{where}: cannot compare {kind}";
        }
    }

    private static bool IsInteger(JsonValue value, out long got)
    {
        if (value.TryGetValue<int>(out var i))
        {
            got = i;
            return true;
        }
        if (value.TryGetValue<long>(out got))
        {
            return true;
        }
        if (value.TryGetValue<JsonElement>(out var element) && element.ValueKind == JsonValueKind.Number)
        {
            var raw = element.GetRawText();
            if (!raw.Contains('.', StringComparison.Ordinal) && !raw.Contains('e', StringComparison.Ordinal)
                && !raw.Contains('E', StringComparison.Ordinal) && element.TryGetInt64(out got))
            {
                return true;
            }
        }
        got = 0;
        return false;
    }

    private static bool TryElementDouble(JsonValue value, out double got)
    {
        if (value.TryGetValue<JsonElement>(out var element) && element.ValueKind == JsonValueKind.Number)
        {
            got = element.GetDouble();
            return true;
        }
        got = 0;
        return false;
    }

    private static string Show(JsonNode? node) => node is null ? "null" : node.ToJsonString();
}
