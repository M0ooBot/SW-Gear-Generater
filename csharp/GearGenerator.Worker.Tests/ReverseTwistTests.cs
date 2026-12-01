using System.Reflection;
using SolidWorks.Interop.sldworks;

namespace GearGenerator.Worker.Tests;

public sealed class ReverseTwistTests
{
    [Fact]
    public void Reverse_twist_passes_a_null_component_to_both_early_bound_calls()
    {
        List<string> calls = [];
        var app = FakeCom.Of<ISldWorks>("app", calls, (member, _) => throw new InvalidOperationException(member));
        var doc = FakeCom.Of<ModelDoc2>("part", calls, (member, _) => throw new InvalidOperationException(member));
        var sweep = FakeCom.Of<ISweepFeatureData>("sweep", calls, (member, args) =>
        {
            switch (member)
            {
                case "AccessSelections":
                    Assert.Same(doc, args[0]);
                    Assert.Null(args[1]);
                    return true;
                case "set_D1ReverseTwistDir":
                    Assert.Equal(true, args[0]);
                    return null;
                default:
                    throw new InvalidOperationException(member);
            }
        });
        var feature = FakeCom.Of<Feature>("feature", calls, (member, args) =>
        {
            switch (member)
            {
                case "GetDefinition":
                    return sweep;
                case "ModifyDefinition":
                    Assert.Same(sweep, args[0]);
                    Assert.Same(doc, args[1]);
                    Assert.Null(args[2]);
                    return true;
                default:
                    throw new InvalidOperationException(member);
            }
        });
        var worker = new GearSolidWorks(app, doc, new CallLog(), CancellationToken.None);

        // Exercise only the feature edit, without mocking the sweep's sketch setup and insertion.
        var reverseTwist = typeof(GearSolidWorks).GetMethod("ReverseTwist", BindingFlags.Instance | BindingFlags.NonPublic)!;
        reverseTwist.Invoke(worker, [feature, "Tooth Space"]);

        Assert.Equal(
            ["feature.GetDefinition", "sweep.AccessSelections", "sweep.set_D1ReverseTwistDir", "feature.ModifyDefinition"],
            calls);
    }
}
