using System.Text.Json;
using System.Text.Json.Nodes;
using Xunit;

namespace GearGenerator.Jobs.Tests;

/// <summary>
/// PLAN-MCP §2.7 guard 3: <see cref="RuleH.SenseReading"/> on every vector of
/// tests/fixtures/jobs/m1/sense_vectors.json, which holds what <c>swcom.sense_reading</c> says on every case
/// <c>tests/test_swcom_sense.py</c> runs: the reading, or the refusal's type and its sentence word for word.
/// </summary>
public sealed class RuleHVectorTests
{
    private static readonly JsonObject Vectors = Fixtures.Json("sense_vectors.json").AsObject();

    private static double Number(JsonNode? node)
    {
        var value = node!.AsValue();
        if (value.GetValueKind() == JsonValueKind.String)
        {
            return value.GetValue<string>() switch
            {
                "NaN" => double.NaN,
                "Infinity" => double.PositiveInfinity,
                "-Infinity" => double.NegativeInfinity,
                var other => throw new InvalidOperationException($"{other} is not a number the vectors write."),
            };
        }
        return value.GetValue<double>();
    }

    private static List<IReadOnlyList<double>> Vectors3(JsonNode? node) =>
        [.. node!.AsArray().Select(v => (IReadOnlyList<double>)[.. v!.AsArray().Select(Number)])];

    private static object? Reverse(JsonNode? node) => node is null ? null : node.GetValueKind() switch
    {
        JsonValueKind.True => true,
        JsonValueKind.False => false,
        JsonValueKind.String => node.GetValue<string>(),
        _ => throw new InvalidOperationException($"reverse is {node.ToJsonString()}"),
    };

    [Fact]
    public void Every_vector_reads_as_python_reads_it()
    {
        var vectors = Vectors["vectors"]!.AsArray();
        Assert.Equal(Vectors["count"]!.GetValue<int>(), vectors.Count);
        Assert.Equal(Findings.EntityAlong, Vectors["entityAlong"]!.GetValue<double>());
        var failures = new List<string>();
        foreach (var vector in vectors)
        {
            var id = vector!["id"]!.GetValue<string>();
            var input = vector["input"]!;
            var expect = vector["expect"]!.AsObject();
            string got;
            try
            {
                var reading = RuleH.SenseReading(Reverse(input["reverse"]), Vectors3(input["directions"]),
                                                 Vectors3(input["axes"]), input["sameSense"]!.GetValue<bool>(),
                                                 input["mate"]!.GetValue<string>());
                got = new JsonObject { ["right"] = reading.Right, ["taus"] = new JsonArray(reading.TauA, reading.TauB) }
                    .ToJsonString();
            }
            catch (SolidWorksRefusalException exc)
            {
                var type = exc is SenseUnreadableException ? "SenseUnreadable"
                    : exc.GetType() == typeof(SolidWorksRefusalException) ? "SolidWorksError" : exc.GetType().Name;
                got = new JsonObject { ["raises"] = new JsonObject { ["type"] = type, ["message"] = exc.Message } }
                    .ToJsonString();
            }
            var want = expect.ToJsonString();
            if (JsonNode.Parse(got) is var parsed && JsonSame.Difference(expect, parsed, id) is { } problem)
            {
                failures.Add($"{problem}\n  want {want}\n  got  {got}");
            }
        }
        Assert.True(failures.Count == 0, $"{failures.Count} of {vectors.Count} vectors differ:\n" +
                                         string.Join("\n", failures.Take(10)));
    }

    [Fact]
    public void The_vectors_hold_both_readings_and_every_refusal()
    {
        var expects = Vectors["vectors"]!.AsArray().Select(v => v!["expect"]!.AsObject()).ToList();
        Assert.Contains(expects, e => e.ContainsKey("right") && e["right"]!.GetValue<bool>());
        Assert.Contains(expects, e => e.ContainsKey("right") && !e["right"]!.GetValue<bool>());
        var raises = expects.Where(e => e.ContainsKey("raises")).Select(e => e["raises"]!["type"]!.GetValue<string>())
            .ToList();
        Assert.Equal(3, raises.Count(t => t == "SenseUnreadable"));
        Assert.Equal(5, raises.Count(t => t == "SolidWorksError"));
    }
}
