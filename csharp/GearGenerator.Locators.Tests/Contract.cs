// The shared wire fixture (tests/fixtures/jobs/locators/contract.json) and JSON helpers.

using System.Text.Json;

namespace GearGenerator.Locators.Tests;

internal static class Contract
{
    private static readonly Lazy<JsonElement> Root = new(Load);

    internal static JsonElement Get => Root.Value;

    internal static string DocumentRef => Get.GetProperty("documentRef").GetString()!;

    private static JsonElement Load()
    {
        var path = Find();
        using var document = JsonDocument.Parse(File.ReadAllBytes(path));
        return document.RootElement.Clone();
    }

    private static string Find()
    {
        var env = Environment.GetEnvironmentVariable("GEAR_LOCATOR_FIXTURES");
        if (!string.IsNullOrEmpty(env))
            return Path.Combine(env, "contract.json");
        for (var dir = new DirectoryInfo(AppContext.BaseDirectory); dir is not null; dir = dir.Parent)
        {
            var candidate = Path.Combine(dir.FullName, "tests", "fixtures", "jobs", "locators", "contract.json");
            if (File.Exists(candidate))
                return candidate;
        }
        throw new FileNotFoundException("tests/fixtures/jobs/locators/contract.json was not found above the test executable; set GEAR_LOCATOR_FIXTURES.");
    }

    /// <summary>JSON as the plain data SW-Agent's SetResult takes (dictionaries, lists, scalars).</summary>
    internal static object? Plain(JsonElement e) => e.ValueKind switch
    {
        JsonValueKind.Object => e.EnumerateObject().ToDictionary(p => p.Name, p => Plain(p.Value), StringComparer.Ordinal),
        JsonValueKind.Array => e.EnumerateArray().Select(Plain).ToList(),
        JsonValueKind.String => e.GetString(),
        JsonValueKind.Number => e.GetRawText().AsSpan().IndexOfAny(".eE") < 0 && e.TryGetInt64(out var whole) ? whole : e.GetDouble(),
        JsonValueKind.True => true,
        JsonValueKind.False => false,
        _ => null,
    };

    internal static Dictionary<string, object?>? Dict(JsonElement e) =>
        e.ValueKind == JsonValueKind.Null ? null : (Dictionary<string, object?>)Plain(e)!;

    internal static double[] Doubles(JsonElement e) => e.EnumerateArray().Select(v => v.GetDouble()).ToArray();

    internal static JsonElement ToElement(object? value) => JsonSerializer.SerializeToElement(value);

    /// <summary>
    /// Every difference between two JSON values, as paths: objects by key set and value, arrays by length and order,
    /// numbers within 1e-12 relative (1e-15 absolute), so a whole number and a double of one value agree.
    /// </summary>
    internal static List<string> Differences(JsonElement expected, JsonElement actual, string path = "$")
    {
        var out_ = new List<string>();
        if (expected.ValueKind == JsonValueKind.Number && actual.ValueKind == JsonValueKind.Number)
        {
            var a = expected.GetDouble();
            var b = actual.GetDouble();
            if (Math.Abs(a - b) > Math.Max(1e-15, 1e-12 * Math.Max(Math.Abs(a), Math.Abs(b))))
                out_.Add($"{path}: {a:R} != {b:R}");
            return out_;
        }
        if (expected.ValueKind != actual.ValueKind)
        {
            out_.Add($"{path}: {expected.ValueKind} != {actual.ValueKind}");
            return out_;
        }
        switch (expected.ValueKind)
        {
            case JsonValueKind.Object:
                var keys = expected.EnumerateObject().Select(p => p.Name).ToHashSet(StringComparer.Ordinal);
                var other = actual.EnumerateObject().Select(p => p.Name).ToHashSet(StringComparer.Ordinal);
                foreach (var k in keys.Except(other))
                    out_.Add($"{path}.{k}: missing");
                foreach (var k in other.Except(keys))
                    out_.Add($"{path}.{k}: unexpected");
                foreach (var k in keys.Intersect(other))
                    out_.AddRange(Differences(expected.GetProperty(k), actual.GetProperty(k), $"{path}.{k}"));
                break;
            case JsonValueKind.Array:
                var x = expected.EnumerateArray().ToArray();
                var y = actual.EnumerateArray().ToArray();
                if (x.Length != y.Length)
                    out_.Add($"{path}: length {x.Length} != {y.Length}");
                for (var i = 0; i < Math.Min(x.Length, y.Length); i++)
                    out_.AddRange(Differences(x[i], y[i], $"{path}[{i}]"));
                break;
            case JsonValueKind.String:
                if (expected.GetString() != actual.GetString())
                    out_.Add($"{path}: '{expected.GetString()}' != '{actual.GetString()}'");
                break;
        }
        return out_;
    }

    internal static void Same(JsonElement expected, object? actual)
    {
        var differences = Differences(expected, ToElement(actual));
        Assert.True(differences.Count == 0, string.Join("\n", differences));
    }
}
