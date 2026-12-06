namespace GearGenerator.Assembly;

/// <summary>
/// What the assembly library holds as fact about SolidWorks and about the rules it ports (PLAN-MCP §2.7). Every
/// constant is a Python value, named by where it lives; <c>tests/.../fixtures/m2/findings.json</c> is written from
/// those modules by <c>make_m2_fixtures.py</c>, and a test holds each constant here to it.
/// <para>
/// <b>None of these is proven in C#.</b> Each is what pywin32's late binding measured (findings.py) or what the
/// Python planner decided. Under PLAN-MCP §2.7 a member is proven in C# on a version only when a C# build that calls it
/// passes its equivalence there; no assembly job has run in C# on either version.
/// </para>
/// </summary>
public static class AssemblyFindings
{
    // -- swMateType_e, swMateAlign_e, swAddMateError_e (findings.py, probes gear_mate, tier 8, nonparallel_mates) -----

    /// <summary><c>findings.MATE_COINCIDENT</c>.</summary>
    public const int MateCoincident = 0;

    /// <summary><c>findings.MATE_CONCENTRIC</c>. Read only for the refusal: a concentric mate between two axes was
    /// refused by SolidWorks (<c>findings.AXIS_CONCENTRIC_REFUSED</c>) and M2 makes none.</summary>
    public const int MateConcentric = 1;

    /// <summary><c>findings.MATE_DISTANCE</c>.</summary>
    public const int MateDistance = 5;

    /// <summary><c>findings.MATE_ANGLE</c>.</summary>
    public const int MateAngle = 6;

    /// <summary><c>findings.MATE_GEAR</c>.</summary>
    public const int MateGear = 10;

    /// <summary><c>findings.MATE_LOCK</c>.</summary>
    public const int MateLock = 16;

    /// <summary><c>findings.MATE_ALIGN_CLOSEST</c>.</summary>
    public const int MateAlignClosest = 2;

    /// <summary><c>findings.ADD_MATE_NO_ERROR</c>: AddMate5's status for a sound mate.</summary>
    public const int AddMateNoError = 1;

    /// <summary><c>findings.ADD_MATE_OVER_DEFINED</c>: made, but over-defining.</summary>
    public const int AddMateOverDefined = 5;

    /// <summary><c>findings.GEAR_MATE_NUMERATOR_FIRST</c>: the ratio's numerator goes with the first selection.</summary>
    public const bool GearMateNumeratorFirst = true;

    /// <summary><c>findings.AXIS_CONCENTRIC_REFUSED</c>.</summary>
    public const bool AxisConcentricRefused = true;

    // -- IComponent2.GetConstrainedStatus, swInConfigurationOpts_e ------------------------------------------------

    public const int ComponentUnderDefined = 2;
    public const int ComponentFullyDefined = 3;
    public const int ComponentOverDefined = 4;

    /// <summary><c>findings.THIS_CONFIGURATION</c>: <c>IsSuppressed2</c>'s configuration option.</summary>
    public const int ThisConfiguration = 1;

    /// <summary><c>findings.ORIGIN_POINT</c>: a component's origin is <c>Point1@&lt;origin&gt;@&lt;component&gt;@&lt;assembly&gt;</c>.</summary>
    public const string OriginPoint = "Point1";

    /// <summary><c>findings.MATE_FOLDER_TYPE_NAME</c>: a mate folder's entries in the MateGroup walk.</summary>
    public const string MateFolderTypeName = "FtrFolder";

    // -- routes (findings.py): which member is called, named so the worker's choice can be read against them --------

    public const string ComponentFindRoute = "GetComponentByName";
    public const string MateFindRoute = "mate group";
    public const string MateDeleteRoute = "Select2 then EditDelete()";
    public const string MateRenameRoute = "IFeature.Name put";
    public const string LockSelectRoute = "Select4 with a mark-1 select data";
    public const string CompoundLockRoute = "lock alone";
    public const string MatedAssemblyRebuildRoute = "ForceRebuild3(True)";
    public const bool AssemblyRebuildTopOnly = true;
    public const string EquationAddCall = "Add2";
    public const string EquationSetRoute = "indexed put Equation(i)";
    public const string ReuseAddRoute = "opened";
    public const bool FirstComponentFixed = false;
    public const string GearMateRoute = "mates";
    public const bool GearMateCheckAndRemakeHolds = true;
    public const string GearMateSenseReadBack = "(Reverse == entities parallel) == internal";
    public const bool GearMateReadBackTellsSense = true;

    /// <summary><c>findings.TURNED_GEAR_MATE_SENSE_ANGLES</c> (meeting axes) and <c>_SKEW</c>, degrees between the
    /// gears' own axes; a turned gear mate outside them is refused (<c>swcom.turned_refusal</c>).</summary>
    public static readonly (double Low, double High) TurnedSenseAnglesMeet = (30.0, 150.0);
    public static readonly (double Low, double High) TurnedSenseAnglesSkew = (60.0, 120.0);

    // -- the turn test (findings.DEMONSTRATION_DRIVE_*; jobs/assembly_plan.py) ------------------------------------

    /// <summary><c>findings.DEMONSTRATION_DRIVE_HOLDS</c>.</summary>
    public const bool DemonstrationDriveHolds = true;

    /// <summary><c>findings.DEMONSTRATION_DRIVE_SENSE</c>: a Z+ input turns +θ about +Z as the angle grows.</summary>
    public const int DemonstrationDriveSense = 1;

    /// <summary><c>assembly_plan.TURN_TEST_GLOBAL</c>.</summary>
    public const string TurnTestGlobal = "Turn Test Drive";

    /// <summary><c>assembly_plan.TURN_DISCRIMINATION_DEG</c>: minimum pose separation from rest and reverse.</summary>
    public const double TurnDiscriminationDeg = 1.0;

    /// <summary><c>assembly_plan.DRIVE_SEEN_DEG</c>: the angles a drive mate's value has been seen at.</summary>
    public static readonly (double Low, double High) DriveSeenDeg = (10.0, 120.0);

    /// <summary><c>assembly_plan.GEAR_TOP_PLANE</c> and <c>LAYOUT_RIGHT_PLANE</c>.</summary>
    public const string GearTopPlane = "plane2";
    public const string LayoutRightPlane = "layout:plane3";

    // -- tolerances ----------------------------------------------------------------------------------------------

    /// <summary><c>swbuild.POSE_TOLERANCE</c> (= <c>assembly_plan.FRAME_TOLERANCE</c>): mm for an origin, and per
    /// matrix entry for a rotation.</summary>
    public const double PoseTolerance = 1e-6;

    /// <summary><c>swbuild.TRAIN_TOLERANCE</c> (= <c>assembly_plan.TURN_TOLERANCE</c>): radians on each relation.</summary>
    public const double TrainTolerance = 1e-5;

    /// <summary><c>assembly_plan.ANGLE_SLACK</c> (= <c>swcom.ANGLE_SLACK</c>), degrees.</summary>
    public const double AngleSlack = 1e-6;

    /// <summary><c>swcom.PARALLEL_TOLERANCE</c>: <c>|â × b̂|</c> under this is parallel.</summary>
    public const double ParallelTolerance = 1e-9;

    /// <summary><c>swcom.MEET_TOLERANCE</c>, mm: two lines closer than this meet.</summary>
    public const double MeetTolerance = 0.005;

    /// <summary>A rotation's rows must be orthonormal to this before it is put (the job reader's own check; Python
    /// puts what the plan gives, and <c>layout.frame</c> gives rows orthonormal to a few ULP).</summary>
    public const double OrthonormalTolerance = 1e-9;

    // -- the planner's names (workbook/layout.py) -----------------------------------------------------------------

    public const string LayoutHandle = "layout";
    public const string GearHandle = "gear";
    public const string AssemblyKind = "assembly";
    public const string AssemblyRef = "asm";
    public const string ExternalRef = "ext";

    /// <summary>The mate kinds <c>swcom.Session.add_mate</c> makes, each with its <c>swMateType_e</c>.</summary>
    public static readonly IReadOnlyDictionary<string, int> MateTypes = new Dictionary<string, int>(StringComparer.Ordinal)
    {
        ["coincident"] = MateCoincident,
        ["distance"] = MateDistance,
        ["angle"] = MateAngle,
        ["point"] = MateCoincident,
        ["point distance"] = MateDistance,
        ["axis angle"] = MateAngle,
        ["gear"] = MateGear,
        ["lock"] = MateLock,
    };

    // -- the job kinds (PLAN-MCP §2.3) -----------------------------------------------------------------------------

    public const string JobAssemblyBuild = "assembly.build";
    public const string JobAssemblyEdit = "assembly.edit";
    public const string JobAssemblyRead = "assembly.read";
    public const string JobAssemblyTurn = "assembly.turn";

    /// <summary>The ops an assembly job builds, including local equations and the one rebuild.</summary>
    public static readonly IReadOnlySet<string> Ops = new HashSet<string>(StringComparer.Ordinal)
    {
        "NewAssembly", "AddComponent", "Fix", "Unfix", "Place", "Mate", "AddGlobal", "LinkDimension", "Rebuild",
    };
}
