using System.Text.Json;
using System.Text.Json.Nodes;
using GearGenerator.Jobs;

namespace GearGenerator.Assembly.Tests;

/// <summary>The M2 fixtures make_m2_fixtures.py wrote, copied beside the test executable.</summary>
internal static class Fixtures
{
    public static string Dir
    {
        get
        {
            var env = Environment.GetEnvironmentVariable("GEAR_M2_FIXTURES");
            if (!string.IsNullOrEmpty(env))
                return env;
            return Path.Combine(AppContext.BaseDirectory, "fixtures", "m2");
        }
    }

    public static string Text(string name) => File.ReadAllText(Path.Combine(Dir, name));

    public static JsonNode Node(string name) => JsonNode.Parse(Text(name))!;

    public static AssemblyJob Job(string name) => AssemblyJobReader.Read(Text(name));

    /// <summary>A fixture with one edit applied to its JSON, as text.</summary>
    public static string Edited(string name, Action<JsonObject> edit)
    {
        var node = (JsonObject)Node(name);
        edit(node);
        return node.ToJsonString();
    }

    /// <summary>A fake assembly holding what session A's earlier changes made: the layout at the origin, fixed, and
    /// each placed gear on the frame the job says it was checked on (or identity).</summary>
    public static FakeAssembly AssemblyFor(AssemblyJob job)
    {
        var fake = new FakeAssembly { Title = "Assem1" };
        foreach (var (handle, component) in job.Components)
        {
            var frame = job.Frames.TryGetValue(handle, out var f) ? f : Frame.Identity;
            fake.Add(handle, component.Name, component.Path, frame, fixedNow: handle == AssemblyFindings.LayoutHandle);
        }
        return fake;
    }

    public static JsonElement Element(JsonObject o) => JsonSerializer.SerializeToElement(o);
}
