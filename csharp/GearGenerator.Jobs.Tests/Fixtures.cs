using System.Text.Json.Nodes;
using Xunit;

namespace GearGenerator.Jobs.Tests;

/// <summary>
/// tests/fixtures/jobs/m1/, as probe/csharp/m1_fixtures.py writes it (the format: index.json's <c>traceFormat</c>).
/// Read as the files are, never regenerated here: the files are the reference both interpreters are held to.
/// </summary>
internal static class Fixtures
{
    private static readonly Lazy<string> Folder = new(Find);

    public static string Directory => Folder.Value;

    public static string Text(string name) => File.ReadAllText(Path.Combine(Directory, name));

    public static JsonNode Json(string name) =>
        JsonNode.Parse(Text(name)) ?? throw new InvalidOperationException($"{name} holds no JSON.");

    public static JsonObject Index => Json("index.json").AsObject();

    public static IEnumerable<string> Names =>
        Index["fixtures"]!.AsArray().Select(f => f!["name"]!.GetValue<string>());

    public static JsonObject Trace(string name) => Json($"{name}.trace.json").AsObject();

    public static JsonObject Scenario(string name, string scenario) =>
        Trace(name)["scenarios"]!.AsArray().Select(s => s!.AsObject())
            .Single(s => s["name"]!.GetValue<string>() == scenario);

    /// <summary>Every (fixture, scenario) the index lists, for a theory.</summary>
    public static TheoryData<string, string> Scenarios()
    {
        var data = new TheoryData<string, string>();
        foreach (var entry in Index["fixtures"]!.AsArray())
        {
            foreach (var scenario in entry!["scenarios"]!.AsArray())
            {
                data.Add(entry["name"]!.GetValue<string>(), scenario!.GetValue<string>());
            }
        }
        return data;
    }

    public static TheoryData<string> FixtureNames()
    {
        var data = new TheoryData<string>();
        foreach (var name in Names)
        {
            data.Add(name);
        }
        return data;
    }

    private static string Find()
    {
        var given = Environment.GetEnvironmentVariable("GEAR_M1_FIXTURES");
        if (!string.IsNullOrEmpty(given))
        {
            return Checked(given);
        }
        for (var at = new DirectoryInfo(AppContext.BaseDirectory); at is not null; at = at.Parent)
        {
            var candidate = Path.Combine(at.FullName, "tests", "fixtures", "jobs", "m1");
            if (File.Exists(Path.Combine(candidate, "index.json")))
            {
                return candidate;
            }
        }
        throw new InvalidOperationException(
            $"No tests/fixtures/jobs/m1/index.json above {AppContext.BaseDirectory}; set GEAR_M1_FIXTURES.");
    }

    private static string Checked(string folder) =>
        File.Exists(Path.Combine(folder, "index.json"))
            ? folder
            : throw new InvalidOperationException($"GEAR_M1_FIXTURES is {folder}, which holds no index.json.");
}
