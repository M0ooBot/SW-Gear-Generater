using System.Text.Json.Nodes;
using GearGenerator.Jobs;
using Xunit;

namespace GearGenerator.Assembly.Tests;

/// <summary>The reusable recipes held to the Python they port: findings, turn_between, the placement array, the
/// AddMate5 rows and the mate references.</summary>
public sealed class RecipeTests
{
    [Fact]
    public void FindingsMirrorPython()
    {
        var f = Fixtures.Node("findings.json").AsObject();
        int I(string k) => f[k]!.GetValue<int>();
        Assert.Equal(AssemblyFindings.MateCoincident, I("MATE_COINCIDENT"));
        Assert.Equal(AssemblyFindings.MateDistance, I("MATE_DISTANCE"));
        Assert.Equal(AssemblyFindings.MateAngle, I("MATE_ANGLE"));
        Assert.Equal(AssemblyFindings.MateGear, I("MATE_GEAR"));
        Assert.Equal(AssemblyFindings.MateLock, I("MATE_LOCK"));
        Assert.Equal(AssemblyFindings.MateConcentric, I("MATE_CONCENTRIC"));
        Assert.Equal(AssemblyFindings.MateAlignClosest, I("MATE_ALIGN_CLOSEST"));
        Assert.Equal(AssemblyFindings.AddMateNoError, I("ADD_MATE_NO_ERROR"));
        Assert.Equal(AssemblyFindings.AddMateOverDefined, I("ADD_MATE_OVER_DEFINED"));
        Assert.Equal(AssemblyFindings.ComponentUnderDefined, I("COMPONENT_UNDER_DEFINED"));
        Assert.Equal(AssemblyFindings.ComponentFullyDefined, I("COMPONENT_FULLY_DEFINED"));
        Assert.Equal(AssemblyFindings.ComponentOverDefined, I("COMPONENT_OVER_DEFINED"));
        Assert.Equal(AssemblyFindings.ThisConfiguration, I("THIS_CONFIGURATION"));
        Assert.Equal(AssemblyFindings.DemonstrationDriveSense, I("DEMONSTRATION_DRIVE_SENSE"));
        string S(string k) => f[k]!.GetValue<string>();
        bool B(string k) => f[k]!.GetValue<bool>();
        double D(string k) => f[k]!.GetValue<double>();
        Assert.Equal(AssemblyFindings.OriginPoint, S("ORIGIN_POINT"));
        Assert.Equal(AssemblyFindings.MateDeleteRoute, S("MATE_DELETE_ROUTE"));
        Assert.Equal(AssemblyFindings.MateRenameRoute, S("MATE_RENAME_ROUTE"));
        Assert.Equal(AssemblyFindings.MateFindRoute, S("MATE_FIND_ROUTE"));
        Assert.Equal(AssemblyFindings.LockSelectRoute, S("LOCK_SELECT_ROUTE"));
        Assert.Equal(AssemblyFindings.CompoundLockRoute, S("COMPOUND_LOCK_ROUTE"));
        Assert.Equal(AssemblyFindings.ComponentFindRoute, S("COMPONENT_FIND_ROUTE"));
        Assert.Equal(AssemblyFindings.MatedAssemblyRebuildRoute, S("MATED_ASSEMBLY_REBUILD_ROUTE"));
        Assert.Equal(AssemblyFindings.EquationAddCall, S("EQUATION_ADD_CALL"));
        Assert.Equal(AssemblyFindings.EquationSetRoute, S("EQUATION_SET_ROUTE"));
        Assert.Equal(AssemblyFindings.GearMateRoute, S("GEAR_MATE_ROUTE"));
        Assert.Equal(AssemblyFindings.GearMateSenseReadBack, S("GEAR_MATE_SENSE_READ_BACK"));
        Assert.Equal(AssemblyFindings.MateFolderTypeName, S("MATE_FOLDER_TYPE_NAME"));
        Assert.Equal(AssemblyFindings.ReuseAddRoute, S("REUSE_ADD_ROUTE"));
        Assert.Equal(AssemblyFindings.GearMateNumeratorFirst, B("GEAR_MATE_NUMERATOR_FIRST"));
        Assert.Equal(AssemblyFindings.AssemblyRebuildTopOnly, B("ASSEMBLY_REBUILD_TOP_ONLY"));
        Assert.Equal(AssemblyFindings.GearMateCheckAndRemakeHolds, B("GEAR_MATE_CHECK_AND_REMAKE_HOLDS"));
        Assert.Equal(AssemblyFindings.GearMateReadBackTellsSense, B("GEAR_MATE_READ_BACK_TELLS_SENSE"));
        Assert.Equal(AssemblyFindings.DemonstrationDriveHolds, B("DEMONSTRATION_DRIVE_HOLDS"));
        Assert.Equal(AssemblyFindings.AxisConcentricRefused, B("AXIS_CONCENTRIC_REFUSED"));
        Assert.Equal(AssemblyFindings.FirstComponentFixed, B("FIRST_COMPONENT_FIXED"));
        Assert.Equal(AssemblyFindings.PoseTolerance, D("swbuild.POSE_TOLERANCE"));
        Assert.Equal(AssemblyFindings.TrainTolerance, D("swbuild.TRAIN_TOLERANCE"));
        Assert.Equal(AssemblyFindings.AngleSlack, D("assembly_plan.ANGLE_SLACK"));
        Assert.Equal(AssemblyFindings.PoseTolerance, D("assembly_plan.FRAME_TOLERANCE"));
        Assert.Equal(AssemblyFindings.TurnTestGlobal, S("assembly_plan.TURN_TEST_GLOBAL"));
        Assert.Equal(AssemblyFindings.GearTopPlane, S("assembly_plan.GEAR_TOP_PLANE"));
        Assert.Equal(AssemblyFindings.LayoutRightPlane, S("assembly_plan.LAYOUT_RIGHT_PLANE"));
        var seen = f["assembly_plan.DRIVE_SEEN_DEG"]!.AsArray();
        Assert.Equal(seen[0]!.GetValue<double>(), AssemblyFindings.DriveSeenDeg.Low);
        Assert.Equal(seen[1]!.GetValue<double>(), AssemblyFindings.DriveSeenDeg.High);
        Assert.Equal(AssemblyFindings.LayoutHandle, S("layout.LAYOUT_HANDLE"));
        Assert.Equal(AssemblyFindings.GearHandle, S("layout.GEAR_HANDLE"));
        Assert.Equal(AssemblyFindings.AssemblyKind, S("layout.ASSEMBLY_KIND"));
    }

    [Fact]
    public void TurnBetweenMatchesPython()
    {
        var cases = Fixtures.Node("turn_between.vectors.json")["cases"]!.AsArray();
        Assert.True(cases.Count >= 60);
        var tilted = 0;
        foreach (var c in cases)
        {
            var a = c!["a"]!.AsArray().Select(v => v!.GetValue<double>()).ToArray();
            var b = c["b"]!.AsArray().Select(v => v!.GetValue<double>()).ToArray();
            var want = c["turn"] is JsonValue v ? v.GetValue<double>() : (double?)null;
            var got = Frames.TurnBetween(a, b, c["tolerance"]!.GetValue<double>());
            if (want is null)
            {
                tilted++;
                Assert.Null(got);
            }
            else
            {
                Assert.NotNull(got);
                Assert.True(Math.Abs(got.Value - want.Value) <= 1e-12, $"turn {got} against Python's {want}");
            }
        }
        Assert.True(tilted > 0, "the vectors hold no tilted case");
    }

    [Fact]
    public void PlacementArrayIsColumnsThenMetres()
    {
        double[] rows = [0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0];
        var data = Frames.TransformData(rows, new Vec3(60.0, -5.0, 10.0));
        Assert.Equal([0.0, 1.0, 0.0, -1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.06, -0.005, 0.01, 1.0, 0.0, 0.0, 0.0], data);
        var back = Frames.FromTransformData(data, "gear1");
        Assert.Equal(rows, back.Rotation);
        Assert.Equal(new Vec3(60.0, -5.0, 10.0), back.At);
        Assert.Equal((0.0, 0.0), Frames.PutError(data, data));
        var off = (double[])data.Clone();
        off[9] += 2e-9;
        Assert.True(Frames.PutError(data, off).OriginMm > 1e-6);
        Assert.Throws<SolidWorksRefusalException>(() => Frames.FromTransformData([1.0, 2.0], "gear1"));
    }

    [Fact]
    public void MateRowsAreAddMate5sArguments()
    {
        var coincident = MateRecipe.For("coincident", 0, 1, 1, false);
        Assert.Equal(new object[] { 0, 2, false, 0.0, 0.0, 0.0, 1.0, 1.0, 0.0, 0.0, 0.0, false, false, 0 }, coincident.Arguments());
        Assert.Null(coincident.Wanted);

        var distance = MateRecipe.For("point distance", -12.5, 1, 1, false);
        Assert.Equal(AssemblyFindings.MateDistance, distance.Type);
        Assert.True(distance.Flip);
        Assert.Equal(0.0125, distance.Distance, 15);
        Assert.Equal(0.0125, distance.Wanted!.Value, 15);

        var angle = MateRecipe.For("angle", 90.0, 1, 1, true);
        Assert.Equal(AssemblyFindings.MateAngle, angle.Type);
        Assert.False(angle.Flip);
        Assert.Equal(Math.PI / 2, angle.Angle, 15);

        var gear = MateRecipe.For("gear", 0, 20, 60, true);
        Assert.Equal(new object[] { 10, 2, true, 0.0, 0.0, 0.0, 20.0, 60.0, 0.0, 0.0, 0.0, false, false, 0 }, gear.Arguments());

        var lockMate = MateRecipe.For("lock", 0, 1, 1, true);
        Assert.Equal(AssemblyFindings.MateLock, lockMate.Type);
        Assert.False(lockMate.Flip);

        Assert.Throws<JobRefusedException>(() => MateRecipe.For("concentric", 0, 1, 1, false));
        Assert.Null(MateRecipe.StatusSentence("M", 1));
        Assert.Equal("The mate M over-defines the assembly.", MateRecipe.StatusSentence("M", 5));
        Assert.Equal("SolidWorks answered 3 when making the mate M.", MateRecipe.StatusSentence("M", 3));
        Assert.Equal("SolidWorks gave no answer when making the mate M.", MateRecipe.StatusSentence("M", null));
    }

    [Fact]
    public void MateReferencesAreReadAsSwcomSelectsThem()
    {
        var axis = MateRef.Parse("gear1:Gear Axis");
        Assert.Equal((MateRefKind.ComponentAxis, "gear1", "Gear Axis", "AXIS"), (axis.Kind, axis.Handle, axis.Target, axis.SelectType));
        var plane = MateRef.Parse("layout:plane3");
        Assert.Equal((MateRefKind.ComponentPlane, 3), (plane.Kind, plane.PlaneIndex));
        Assert.Equal(MateRefKind.ComponentNamedPlane, MateRef.Parse("gear2:Mid Plane").Kind);
        Assert.Equal(MateRefKind.ComponentOrigin, MateRef.Parse("gear1:origin").Kind);
        Assert.Equal((MateRefKind.AssemblyPlane, 2), (MateRef.Parse("asm:plane2").Kind, MateRef.Parse("asm:plane2").PlaneIndex));
        Assert.Equal(MateRefKind.Component, MateRef.Parse("gear3", bare: true).Kind);
        Assert.Throws<JobRefusedException>(() => MateRef.Parse("asm:Top Plane"));
        Assert.Throws<JobRefusedException>(() => MateRef.Parse("ext:hole1"));
        Assert.Throws<JobRefusedException>(() => MateRef.Parse("gear1"));
        Assert.Throws<JobRefusedException>(() => MateRef.Parse("gear1:x", bare: true));
        Assert.Null(MateRef.PlaneNumber("plane0"));
        Assert.Null(MateRef.PlaneNumber("plane"));
        Assert.Null(MateRef.PlaneNumber("plane٣"));
        Assert.Equal("Gear Axis@P-1@Assem1", MateRef.SelectByIdName(axis, "Gear Axis", "P-1", "Assem1.SLDASM"));
        Assert.Equal("Point1@Origin@P-1@Assem1",
                     MateRef.SelectByIdName(MateRef.Parse("gear1:origin"), "Origin", "P-1", "Assem1"));
    }

    [Fact]
    public void DriveAngleIsTopPlaneAgainstLayoutRight()
    {
        var gear = new Frame(FakeAssembly.Rz(Math.PI / 6), new Vec3(0, 0, 0));
        Assert.Equal(90.0 + 30.0, TurnTestRun.DriveAngle(gear, Frame.Identity, 3), 9);
        Assert.Equal(90.0, TurnTestRun.DriveAngle(Frame.Identity, Frame.Identity, 3), 12);
    }
}
