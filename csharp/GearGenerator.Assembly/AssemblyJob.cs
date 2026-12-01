using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>A component an earlier change made, as that change's result named it: its <c>Name2</c> and the file it
/// took. The C# finds it again by <c>findings.COMPONENT_FIND_ROUTE</c> and refuses when its file differs.</summary>
public sealed record ComponentBinding(string Name, string Path, string? Identity = null);

/// <summary>One gear mate's sense record (PLAN-MCP §2.3 <c>senses</c>; <c>_settle_sense</c>'s inputs): whether the mesh
/// turns its gears the same way about their own axes (<c>k &gt; 0</c>), each gear's own +Z and origin as placed (gear a
/// is the op's <c>a</c>), and for axes that are not parallel whether they meet.</summary>
public sealed record SenseSpec(bool SameSense, Vec3 AxisA, Vec3 AxisB, Vec3 OriginA, Vec3 OriginB, bool? Meet);

/// <summary>
/// The turn test as the job carries it: <c>assembly_plan.TurnTest</c> field for field (PLAN-MCP §2.8). The drive is an
/// angle mate named <see cref="MateName"/> between <see cref="DrivePlane"/> (the driven gear's Top plane) and
/// <see cref="Against"/> (the layout part's Right plane), its value on the assembly global <see cref="GlobalName"/>;
/// <see cref="Handles"/>[i] is <see cref="Gears"/>[i]'s component; <see cref="Ratio"/> each gear's turn about its own
/// +Z per turn of the drive about its own; <see cref="ExpectedDeg"/> each gear's turn for the step.
/// </summary>
public sealed record TurnTestSpec(
    string Drive, string DriveHandle, MateRef DrivePlane, MateRef Against, string GlobalName, string MateName,
    double StartDeg, double StepDeg, double DriveTurnDeg, bool DriveSenseMeasured, IReadOnlyList<string> Gears,
    IReadOnlyList<string> Handles, IReadOnlyDictionary<string, double> Ratio,
    IReadOnlyDictionary<string, double> ExpectedDeg, double ToleranceRad, double BackToleranceMm);

/// <summary>
/// The development bundle's test hooks (PLAN-MCP §5, M2's "a mesh that does not turn right"), accepted only by an
/// entry that says so (<see cref="AssemblyJobReader.Read(string, bool)"/>); a production entry refuses a job that
/// carries any. <see cref="WrongFlip"/>: gear mates this job makes that are to be left turning their gears against
/// their mesh (made again with the other Flip when they read right, never made again when they read wrong), so that
/// the turn test must catch them. A job with a hook never succeeds: if the turn test passes, the job fails saying so.
/// </summary>
public sealed record TestHooks(IReadOnlyList<string> WrongFlip);

/// <summary>
/// One assembly job, read and held to everything <see cref="AssemblyJobReader"/> holds it to (PLAN-MCP §2.3).
/// <see cref="Components"/>: handles an earlier change made, by plan handle; exactly the handles the job uses and does
/// not insert (<see cref="AssemblyJobReader.NeededBindings"/>). <see cref="Senses"/>: by gear mate name.
/// <see cref="Frames"/>: by handle; for a component that exists before the job, the frame the checks were made on
/// (refused when the live one differs); for one the job inserts, the frame it must stand at once mated.
/// <see cref="MinVersion"/>: the library version the job requires (<c>library.minVersion</c>).
/// <see cref="Inspection"/>: the <c>inspect</c> section of an inspection job (M4: <c>assembly.edit</c> checking
/// interference, or <c>assembly.turn</c>), which makes nothing and binds no component; null for every other job.
/// </summary>
public sealed record AssemblyJob(
    string Job, string RequestKey, BuildPlan Plan, IReadOnlyDictionary<string, ComponentBinding> Components,
    IReadOnlyDictionary<string, SenseSpec> Senses, IReadOnlyDictionary<string, Frame> Frames, TurnTestSpec? TurnTest,
    TestHooks? Hooks = null, string MinVersion = "", InspectionSpec? Inspection = null, AttachmentSpec? Attachment = null)
{
    /// <summary>The handles this job inserts, in order.</summary>
    public IEnumerable<string> Inserted => Plan.Ops.OfType<AddComponentOp>().Select(op => op.Id);

    /// <summary>Whether the job makes at least one gear mate.</summary>
    public bool MakesGearMate => Plan.Ops.OfType<MateOp>().Any(op => op.MateKind == "gear");

    /// <summary>Whether the test hook leaves the gear mate named <paramref name="name"/> with the wrong Flip.</summary>
    public bool LeavesWrong(string name) => Hooks is { } hooks && hooks.WrongFlip.Contains(name, StringComparer.Ordinal);
}
