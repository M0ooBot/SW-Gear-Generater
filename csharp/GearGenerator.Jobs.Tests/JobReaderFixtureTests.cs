using System.Text.Json.Nodes;
using Xunit;

namespace GearGenerator.Jobs.Tests;

/// <summary>Every fixture job, as the file holds it, is a part job <see cref="JobReader"/> takes: the plan it reads is
/// the file's op for op, and its expectations are the file's, in the plan's order.</summary>
public sealed class JobReaderFixtureTests
{
    public static TheoryData<string> Names() => Fixtures.FixtureNames();

    [Theory]
    [MemberData(nameof(Names))]
    public void A_fixture_job_reads_as_the_file_holds_it(string name)
    {
        var text = Fixtures.Text($"{name}.job.json");
        var file = JsonNode.Parse(text)!.AsObject();
        var job = JobReader.Read(text);
        Assert.Equal("part.build", job.Job);
        Assert.Equal($"gj-fixture-m1-{name}", job.RequestKey);
        Assert.Equal(file["plan"]!["kind"]!.GetValue<string>(), job.Plan.Kind);
        Assert.Equal(file["plan"]!["recipe"]!.GetValue<string>(), job.Plan.Recipe);
        var ops = file["plan"]!["ops"]!.AsArray().Select(o => o!["op"]!.GetValue<string>()).ToList();
        Assert.Equal(ops, job.Plan.Ops.Select(o => o.Kind).ToList());
        Assert.IsType<NewPartOp>(job.Plan.Ops[0]);
        Assert.Equal("", ((NewPartOp)job.Plan.Ops[0]).Template);
        foreach (var (trig, values) in new[] { ("degrees", job.Expect.Degrees), ("radians", job.Expect.Radians) })
        {
            var held = file["expect"]!["globals"]![trig]!.AsObject();
            Assert.Equal(held.Select(p => p.Key), values.Select(p => p.Key));
            Assert.Equal(held.Select(p => p.Value!.GetValue<double>()), values.Select(p => p.Value));
        }
        Assert.Equal(job.Plan.Globals().Select(g => g.Name), job.Expect.Degrees.Select(p => p.Key));
    }

    [Fact]
    public void Every_part_op_the_fixtures_hold_is_read_and_point_is_the_one_no_plan_makes()
    {
        var covered = Fixtures.Names
            .SelectMany(n => JobReader.Read(Fixtures.Text($"{n}.job.json")).Plan.Ops.Select(o => o.Kind))
            .ToHashSet(StringComparer.Ordinal);
        var partOps = Fixtures.Index["partOps"]!.AsArray().Select(o => o!.GetValue<string>()).ToHashSet();
        Assert.Equal(partOps.Except(["Point"]).OrderBy(o => o, StringComparer.Ordinal),
                     covered.OrderBy(o => o, StringComparer.Ordinal));
    }
}
