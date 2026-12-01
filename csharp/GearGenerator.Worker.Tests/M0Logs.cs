using System.Text.Json;
using System.Text.Json.Nodes;

namespace GearGenerator.Worker.Tests;

/// <summary>
/// M0's measured C# call logs (probe/results/csharp/sw2026 and sw2024/csharp-trial.json, committed at a499a81): the
/// spur built by the same calls the worker makes (GearSolidWorks' provenance), on SolidWorks 2026 SP0 and 2024 SP5.
/// The only real C# call logs there are; the walker and size tests use them as the logs a result carries.
/// </summary>
internal static class M0Logs
{
    private static readonly Lazy<string> Folder = new(Find);

    public static IReadOnlyList<string> Editions { get; } = ["sw2026", "sw2024"];

    public static JsonObject Trial(string edition) =>
        JsonNode.Parse(File.ReadAllText(Path.Combine(Folder.Value, edition, "csharp-trial.json")))!.AsObject();

    /// <summary>The build's and the read-back's entries as the worker's CallLog holds them (plain data).</summary>
    public static (List<Dictionary<string, object?>> Build, List<Dictionary<string, object?>> Read) Entries(string edition)
    {
        var phases = Trial(edition)["callLog"]!["phases"]!.AsObject();
        return (Plain(phases["build"]!.AsArray()), Plain(phases["readback"]!.AsArray()));
    }

    private static List<Dictionary<string, object?>> Plain(JsonArray entries) =>
        [.. entries.Select(e => (Dictionary<string, object?>)GearEntry.Plain(JsonSerializer.SerializeToElement(e))!)];

    private static string Find()
    {
        var given = Environment.GetEnvironmentVariable("GEAR_M0_RESULTS");
        if (!string.IsNullOrEmpty(given))
            return given;
        for (var at = new DirectoryInfo(AppContext.BaseDirectory); at is not null; at = at.Parent)
        {
            var candidate = Path.Combine(at.FullName, "probe", "results", "csharp");
            if (File.Exists(Path.Combine(candidate, "sw2026", "csharp-trial.json")))
                return candidate;
        }
        throw new InvalidOperationException(
            $"No probe/results/csharp/sw2026/csharp-trial.json above {AppContext.BaseDirectory}; set GEAR_M0_RESULTS.");
    }
}

/// <summary>Two JSON values the same as data: numbers by value (a walker may write 1.0 as 1), all else exactly.</summary>
internal static class SameJson
{
    public static string? Difference(JsonNode? a, JsonNode? b, string at = "$")
    {
        if (a is null || b is null)
            return a is null && b is null ? null : $"{at}: one is null";
        if (a is JsonObject oa && b is JsonObject ob)
        {
            if (oa.Count != ob.Count)
                return $"{at}: {oa.Count} keys against {ob.Count}";
            foreach (var (key, value) in oa)
            {
                if (!ob.TryGetPropertyValue(key, out var other))
                    return $"{at}.{key}: missing";
                if (Difference(value, other, $"{at}.{key}") is { } d)
                    return d;
            }
            return null;
        }
        if (a is JsonArray la && b is JsonArray lb)
        {
            if (la.Count != lb.Count)
                return $"{at}: {la.Count} items against {lb.Count}";
            for (var i = 0; i < la.Count; i++)
            {
                if (Difference(la[i], lb[i], $"{at}[{i}]") is { } d)
                    return d;
            }
            return null;
        }
        if (a is JsonValue va && b is JsonValue vb)
        {
            var ka = va.GetValueKind();
            var kb = vb.GetValueKind();
            // A zero's sign counts: double.Equals takes -0.0 for 0.0, and a lost sign is what Plain once did.
            if (ka == JsonValueKind.Number && kb == JsonValueKind.Number)
                return Number(va).Equals(Number(vb)) && double.IsNegative(Number(va)) == double.IsNegative(Number(vb))
                    ? null
                    : $"{at}: {va.ToJsonString()} against {vb.ToJsonString()}";
            return ka == kb && va.ToJsonString() == vb.ToJsonString() ? null : $"{at}: {va.ToJsonString()} against {vb.ToJsonString()}";
        }
        return $"{at}: {a.GetValueKind()} against {b.GetValueKind()}";
    }

    private static double Number(JsonValue v) =>
        double.Parse(v.ToJsonString(), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture);
}
