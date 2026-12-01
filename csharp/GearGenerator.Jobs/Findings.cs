namespace GearGenerator.Jobs;

/// <summary>
/// What the job library holds as fact about SolidWorks and about the build's rules (PLAN-MCP §2.7). Each constant
/// names where it came from. A constant marked <c>findings.py</c> or <c>swcom.py</c>/<c>swbuild.py</c> is the Python
/// value, and a Python test may read this file as text to hold the two together; a constant marked
/// <c>C# evidence</c> was seen in the C# build on SolidWorks (probe/results/csharp/sw2026 and sw2024, M0).
/// Routes (which interop member the worker calls) are the worker's, not this library's.
/// </summary>
public static class Findings
{
    /// <summary>The library's name in a job's <c>library</c> and in the result.</summary>
    public const string LibraryName = "gear-generator";

    /// <summary>The library's version in the result; the job's <c>library.minVersion</c> must not be above it
    /// (<see cref="JobReader"/>), and Python's <c>jobs.result</c> refuses a result whose version is below the
    /// <c>minVersion</c> it sent. The same text is in both csproj files, the worker's extension.json,
    /// <c>jobs/parts.MIN_LIBRARY_VERSION</c> and probe/csharp/m1_fixtures.py; tests/test_jobs_result.py holds all six
    /// together.</summary>
    public const string LibraryVersion = "0.4.0";

    /// <summary>The result's <c>library.form</c> for this library (M0's trial wrote <c>"snippet"</c>).</summary>
    public const string LibraryForm = "library";

    /// <summary><c>jobs/model.SCHEMA</c>.</summary>
    public const int Schema = 1;

    /// <summary><c>jobs/model.MAX_JOB_BYTES</c>: a job as UTF-8, under SW-Agent's 256 KiB service frame.</summary>
    public const int MaxJobBytes = 192 * 1024;

    /// <summary>The job kinds of PLAN-MCP §2.3. M1 serves the first two; the others are refused by name.</summary>
    public const string JobPartBuild = "part.build";
    public const string JobPartRead = "part.read";
    public static readonly IReadOnlyList<string> LaterJobs = ["assembly.build", "assembly.edit", "assembly.read", "assembly.turn"];

    /// <summary><c>equations.DEGREES</c> / <c>RADIANS</c>: the two trig units a document's Equation Manager works in.</summary>
    public const string Degrees = "degrees";
    public const string Radians = "radians";

    /// <summary><c>swbuild.VALUE_TOLERANCE</c>: a global read back is held to <c>|got − want| ≤ tol · max(1, |want|)</c>.
    /// It is also the loosest <c>expect.valueTolerance</c> a job may carry (<see cref="JobReader"/>).</summary>
    public const double ValueTolerance = 1e-6;

    /// <summary>The failure a result's JSON names when a build made no failure of its own but did not rebuild cleanly
    /// (<c>swbuild.BuildResult</c> is ok then, the job is not): Python's <c>jobs.result.REBUILD_FAILURE</c>, which it
    /// takes out again when it turns the result into a <c>BuildResult</c>.</summary>
    public const string RebuildFailureWhat = "the rebuild";
    public const string RebuildFailureWhy = "SolidWorks reported an error on the rebuild, so the part is not one to keep.";

    /// <summary>A <c>part.read</c> reading that failed is named in the result's failures as this prefix and its key
    /// (<c>"read volumeMm3"</c>), with the sentence <c>readErrors</c> holds: Python's <c>jobs.result.READ_FAILURE</c>.</summary>
    public const string ReadFailurePrefix = "read ";

    /// <summary><c>swbuild.FULLY_DEFINED</c> and the words <c>_verify</c> gives the other sketch states
    /// (<c>swConstrainedStatus_e</c>: 2 under, 3 fully, 4 over).</summary>
    public const int FullyDefined = 3;
    public const int UnderDefined = 2;
    public const int OverDefined = 4;

    /// <summary><c>swcom.MINIMUM_MAJOR</c>: SolidWorks 2024 (revision 32) or newer builds.</summary>
    public const int MinimumMajor = 32;

    /// <summary><c>swcom._YEAR_OFFSET</c>: display only (<c>release_year</c>).</summary>
    public const int YearOffset = 1992;

    /// <summary><c>swcom.DOC_PART</c> / <c>DOC_ASSEMBLY</c>: <c>GetType</c>.</summary>
    public const int DocPart = 1;
    public const int DocAssembly = 2;

    /// <summary><c>swcom.UNREAD</c>: an error code SolidWorks would not give.</summary>
    public const int Unread = -1;

    /// <summary><c>swcom.ENTITY_ALONG</c>: |cos| at or above which a mate entity lies along a gear's axis (rule H).</summary>
    public const double EntityAlong = 0.99;

    /// <summary><c>swcom._unit</c>: a vector shorter than this has no direction.</summary>
    public const double NoLength = 1e-12;

    /// <summary><c>findings.RELATIONS</c>: the sketch relation kinds with a verified constant, kind -> constant name.
    /// C# evidence: the M0 spur used coincident, tangent, symmetric, horizontal, fixed and equal on 34.0.0 and 32.5.0;
    /// vertical is findings.py's alone so far (path_sketch_relations).</summary>
    public static readonly IReadOnlyDictionary<string, string> Relations = new Dictionary<string, string>(StringComparer.Ordinal)
    {
        ["coincident"] = "sgCOINCIDENT",
        ["tangent"] = "sgTANGENT",
        ["symmetric"] = "sgSYMMETRIC",
        ["horizontal"] = "sgHORIZONTAL2D",
        ["fixed"] = "sgFIXED",
        ["equal"] = "sgSAMELENGTH",
        ["vertical"] = "sgVERTICAL2D",
    };

    /// <summary><c>base.VALUED_MATES</c>: the mate kinds that carry a value, and so a dimension.</summary>
    public static readonly IReadOnlyList<string> ValuedMates = ["distance", "angle", "axis angle", "point distance"];

    /// <summary><c>base.ORIGIN</c> and <c>base.ASSEMBLY</c>: ids every plan may use without defining them.</summary>
    public const string Origin = "origin";
    public const string Assembly = "asm";
}
