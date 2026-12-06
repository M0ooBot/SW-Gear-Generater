using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>
/// Reads an assembly job (PLAN-MCP §2.3) and refuses, before anything is made, every job this library would not build
/// as the Python planner meant it. The wire form, schema 1:
/// <code>
/// {"schema": 1, "job": "assembly.edit", "requestKey": "gj-…",
///  "library": {"name": "gear-generator", "minVersion": "0.4.0"},
///  "plan": {"kind": "assembly", "recipe": "", "ops": [ …ops as serialise.op_to_data writes them… ]},
///  "components": {"gear1": {"name": "P-1", "path": "C:\\Work\\P.SLDPRT"}},
///  "senses": {"P meshes W": {"sameSense": false, "axisA": [0,0,1], "axisB": [0,0,1], "originA": [0,0,0],
///                            "originB": [60,0,0], "meet": null}},
///  "frames": {"gear1": {"rotation": [9 numbers by rows], "at": [x, y, z]}},
///  "locators": [],
///  "turnTest": { …assembly_plan.TurnTest, camelCase… },   (optional; assembly.edit only)
///  "testHooks": {"wrongFlip": ["P meshes W"]}}            (optional; development bundle only, assembly.edit with a turn test)
/// </code>
/// <c>library</c> is §2.3's and the part reader's, held to the same rule: this library's name, and a minVersion no
/// newer than it. <c>components</c> binds exactly <see cref="NeededBindings"/>: every handle the job uses (in a step, in
/// <c>frames</c>, or in the turn test, its <c>against</c> plane's component included) that it does not insert itself;
/// one missing or one more is refused, naming the whole set, so the planner's job assembler and this reader agree on one
/// rule. Ops are read by <see cref="JobReader.OpFromData"/>, the part reader's own, so the two cannot drift.
/// </summary>
public static partial class AssemblyJobReader
{
    public static readonly IReadOnlyList<string> RequiredKeys =
        ["schema", "job", "requestKey", "library", "plan", "components", "senses", "frames", "locators"];

    public static readonly IReadOnlyList<string> OptionalKeys = ["turnTest", "testHooks", "inspect"];

    public static readonly IReadOnlyList<string> LibraryKeys = ["name", "minVersion"];

    public static readonly IReadOnlyList<string> TestHookKeys = ["wrongFlip"];

    public static readonly IReadOnlyList<string> TurnTestKeys =
    [
        "drive", "driveHandle", "drivePlane", "against", "globalName", "mateName", "startDeg", "stepDeg",
        "driveTurnDeg", "driveSenseMeasured", "gears", "handles", "ratio", "expectedDeg", "toleranceRad",
        "backToleranceMm",
    ];

    public static readonly IReadOnlyList<string> SenseKeys = ["sameSense", "axisA", "axisB", "originA", "originB", "meet"];

    /// <summary>Read the job's UTF-8 text. <paramref name="allowTestHooks"/>: the entry is the development bundle's,
    /// which alone takes <c>testHooks</c>; every other caller refuses a job that carries them.</summary>
    /// <exception cref="JobRefusedException">It is not an assembly job this library builds, with the sentence.</exception>
    public static AssemblyJob Read(string text, bool allowTestHooks = false)
    {
        ArgumentNullException.ThrowIfNull(text);
        if (Encoding.UTF8.GetByteCount(text) > Jobs.Findings.MaxJobBytes)
            throw Refuse($"The job is larger than {PyText.Int(Jobs.Findings.MaxJobBytes)} bytes.");
        JsonDocument document;
        try
        {
            document = JsonDocument.Parse(text, new JsonDocumentOptions { MaxDepth = 32 });
        }
        catch (JsonException exc)
        {
            throw Refuse($"The job is not JSON: {exc.Message}");
        }
        using (document)
            return FromData(document.RootElement, allowTestHooks);
    }

    /// <summary>Read a job already parsed.</summary>
    public static AssemblyJob FromData(JsonElement data, bool allowTestHooks = false)
    {
        try
        {
            return FromDataChecked(data, allowTestHooks);
        }
        catch (JobRefusedException exc) when (!exc.Message.StartsWith(Prefix, StringComparison.Ordinal))
        {
            throw Refuse(exc.Message);
        }
    }

    private static AssemblyJob FromDataChecked(JsonElement data, bool allowTestHooks)
    {
        NoDuplicates(data, "The job");
        if (data.ValueKind != JsonValueKind.Object)
            throw Refuse("The job is not a JSON object.");
        Keys(data, RequiredKeys, OptionalKeys, "The job");
        var schema = data.GetProperty("schema");
        if (schema.ValueKind != JsonValueKind.Number || !schema.TryGetInt32(out var number) || number != Jobs.Findings.Schema)
            throw Refuse($"The job is schema {JobReader.PyRepr(schema)}; this library reads schema {Jobs.Findings.Schema}.");
        var kind = Text(data.GetProperty("job"), "job");
        var inspecting = data.TryGetProperty("inspect", out var inspectData);
        if (kind == AssemblyFindings.JobAssemblyTurn && !inspecting)
            throw Refuse("An assembly.turn job (the turn test alone, on demand, M4) names the box's components in inspect, and this one carries none.");
        if (kind is not (AssemblyFindings.JobAssemblyBuild or AssemblyFindings.JobAssemblyEdit or AssemblyFindings.JobAssemblyRead or AssemblyFindings.JobAssemblyTurn))
            throw Refuse($"The job is {PyText.Repr(kind)}; this library serves assembly.build, assembly.edit, assembly.read and assembly.turn.");
        var key = JobReader.CheckRequestKey(data.GetProperty("requestKey"));
        var minVersion = Library(data.GetProperty("library"));

        var locators = data.GetProperty("locators");
        if (locators.ValueKind != JsonValueKind.Array)
            throw Refuse("locators is not an array.");
        var plan = Plan(data.GetProperty("plan"));
        var attachment = locators.GetArrayLength() == 0 ? null : AttachmentSpec.Read(locators, kind, plan, allowTestHooks);
        var components = Components(data.GetProperty("components"));
        var senses = Senses(data.GetProperty("senses"));
        var frames = FramesOf(data.GetProperty("frames"));
        TurnTestSpec? turnTest = null;
        if (data.TryGetProperty("turnTest", out var tt) && tt.ValueKind != JsonValueKind.Null)
            turnTest = TurnTest(tt);
        TestHooks? hooks = null;
        if (data.TryGetProperty("testHooks", out var th))
        {
            if (!allowTestHooks)
            {
                throw Refuse("The job carries testHooks, which only the development bundle's entries take " +
                             "(extension gear-generator-m2-dev); a production entry never builds a deliberate fault.");
            }
            hooks = Hooks(th);
        }
        if (inspecting)
        {
            if (attachment is not null)
                throw Refuse("An inspection cannot attach a gear.");
            if (hooks is not null)
                throw Refuse("An inspection carries no testHooks: it makes nothing to leave wrong.");
            if (kind is not (AssemblyFindings.JobAssemblyEdit or AssemblyFindings.JobAssemblyTurn))
            {
                throw Refuse($"An inspection is sent as assembly.edit (interference) or assembly.turn (the turn test on demand), never as {kind}: " +
                             "interference is not a verified read (SPEC/09 experiment 6), so it runs as a live edit with no net change.");
            }
            var inspection = InspectionReader.Read(inspectData, kind, turnTest);
            var inspect = new AssemblyJob(kind, key, plan, components, senses, frames, turnTest, null, minVersion, inspection);
            CheckInspection(inspect);
            return inspect;
        }
        var job = new AssemblyJob(kind, key, plan, components, senses, frames, turnTest, hooks, minVersion, Attachment: attachment);
        if (attachment is not null)
            attachment.Check(job);
        Check(job);
        return job;
    }

    /// <summary>
    /// An inspection job (M4) in the assembly envelope (<c>inspection.InspectionRequest.to_data</c>): it makes nothing,
    /// so no ops, no senses, no frames, no locators; it binds no component by path, finding the box's components by the
    /// names <c>inspect.components</c> gives (so <c>components</c> is empty, and <see cref="NeededBindings"/> does not
    /// apply); its turn test, when it carries one, is held to the mesh's own rule over those components.
    /// </summary>
    private static void CheckInspection(AssemblyJob job)
    {
        if (job.Plan.Ops.Count != 0)
            throw Refuse("An inspection makes nothing, and this one carries ops.");
        if (job.Components.Count != 0)
            throw Refuse("An inspection finds the box's components by the names inspect.components gives, and binds none in components.");
        if (job.Senses.Count != 0 || job.Frames.Count != 0)
            throw Refuse("An inspection carries no senses and no frames.");
        if (job.TurnTest is { } test)
            CheckTurnTest(job, test, new HashSet<string>(job.Inspection!.Components.Select(c => c.Handle), StringComparer.Ordinal));
    }

    /// <summary>§2.3's <c>library</c>, held as the part reader holds it (<c>JobReader</c>): exactly a name and a
    /// minVersion; this library's name; a minVersion written as Major.Minor.Build and no newer than this library.</summary>
    private static string Library(JsonElement data)
    {
        Keys(data, LibraryKeys, [], "library");
        var name = Text(data.GetProperty("name"), "library.name");
        var minimum = Text(data.GetProperty("minVersion"), "library.minVersion");
        if (name != Jobs.Findings.LibraryName)
            throw Refuse($"The job requires library {PyText.Repr(name)}; this worker serves {PyText.Repr(Jobs.Findings.LibraryName)}.");
        if (!Version.TryParse(minimum, out var version) || version.Build < 0 || version.Revision >= 0 ||
            version.ToString() != minimum || version > Version.Parse(Jobs.Findings.LibraryVersion))
        {
            throw Refuse($"The job requires library version {PyText.Repr(minimum)}; this worker is {Jobs.Findings.LibraryVersion}.");
        }
        return minimum;
    }

    /// <summary><c>testHooks</c>: exactly <c>wrongFlip</c>, a list of one or more distinct gear mate names.</summary>
    private static TestHooks Hooks(JsonElement data)
    {
        Keys(data, TestHookKeys, [], "testHooks");
        var wrong = Texts(data.GetProperty("wrongFlip"), "testHooks.wrongFlip");
        if (wrong.Count == 0)
            throw Refuse("testHooks.wrongFlip names no gear mate; send no testHooks instead.");
        if (wrong.Distinct(StringComparer.Ordinal).Count() != wrong.Count)
            throw Refuse("testHooks.wrongFlip names a gear mate twice.");
        return new TestHooks(wrong);
    }

    // -- the plan -------------------------------------------------------------------------------------------------

    private static BuildPlan Plan(JsonElement data)
    {
        Keys(data, JobReader.PlanKeys, [], "The plan");
        var planKind = Text(data.GetProperty("kind"), "plan.kind");
        if (planKind != AssemblyFindings.AssemblyKind)
            throw Refuse($"plan.kind is {PyText.Repr(planKind)}; an assembly job's plan is {PyText.Repr(AssemblyFindings.AssemblyKind)}.");
        var ops = data.GetProperty("ops");
        if (ops.ValueKind != JsonValueKind.Array)
            throw Refuse("plan.ops is not an array.");
        var read = new List<Op>();
        foreach (var item in ops.EnumerateArray())
            read.Add(JobReader.OpFromData(item));
        return new BuildPlan(planKind, Text(data.GetProperty("recipe"), "plan.recipe"), read);
    }

    private static void Check(AssemblyJob job)
    {
        var ops = job.Plan.Ops;
        var build = job.Job == AssemblyFindings.JobAssemblyBuild;
        if (job.Job == AssemblyFindings.JobAssemblyRead)
        {
            if (ops.Count != 0)
                throw Refuse("An assembly.read job makes nothing, and this one carries ops.");
            if (job.Senses.Count != 0 || job.TurnTest is not null || job.Frames.Count != 0)
                throw Refuse("An assembly.read job carries no senses, no frames and no turn test.");
            if (job.Hooks is not null)
                throw Refuse("An assembly.read job carries no testHooks: it makes nothing to leave wrong.");
            return;
        }
        if (ops.Count == 0)
            throw Refuse($"An {job.Job} job with no ops makes nothing; send none.");
        foreach (var op in ops)
        {
            if (!AssemblyFindings.Ops.Contains(op.Kind))
                throw Refuse($"The {op.Kind} step is not an assembly step; a part is built by part.build.");
        }
        if (build && ops[0] is not NewAssemblyOp)
            throw Refuse("An assembly.build change starts by making the assembly.");
        if (!build && ops.Any(op => op is NewAssemblyOp))
            throw Refuse("An assembly.edit change makes no document.");
        if (ops.Skip(1).Any(op => op is NewAssemblyOp))
            throw Refuse("NewAssembly is only ever the first step.");
        if (ops[0] is NewAssemblyOp first && first.Template.Length != 0)
            throw Refuse("A template other than SolidWorks' default is refused for now (PLAN-MCP §8, decision 13).");
        var rebuilds = ops.Select((op, i) => (op, i)).Where(x => x.op is RebuildOp).Select(x => x.i).ToList();
        if (rebuilds.Count != 1 || rebuilds[0] != ops.Count - 1)
            throw Refuse("A change rebuilds once, as its last step.");
        if (build && job.Components.Count != 0)
            throw Refuse("An assembly.build change makes its assembly, so no component of an earlier change can be bound.");

        var known = new HashSet<string>(job.Components.Keys, StringComparer.Ordinal);
        var inserted = new HashSet<string>(StringComparer.Ordinal);
        var mateNames = new HashSet<string>(StringComparer.Ordinal);
        var globals = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var mateDimensions = new HashSet<string>(StringComparer.Ordinal);
        var linked = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var op in ops)
        {
            switch (op)
            {
                case AddComponentOp add:
                    if (known.Contains(add.Id))
                        throw Refuse($"The component {add.Id} is inserted twice, or is one an earlier change made.");
                    CheckPartPath(add.Path, $"{add.Id}'s part");
                    known.Add(add.Id);
                    inserted.Add(add.Id);
                    break;
                case PlaceOp place:
                    Uses(job, known, place.Component, op);
                    if (!Frames.IsRotation(place.Rotation))
                        throw Refuse($"The Place step for {place.Component} gives a rotation that is not a rotation.");
                    break;
                case FixOp fix:
                    Uses(job, known, fix.Component, op);
                    break;
                case UnfixOp unfix:
                    Uses(job, known, unfix.Component, op);
                    break;
                case MateOp mate:
                    CheckMate(job, mate, known, mateNames);
                    if (Jobs.Findings.ValuedMates.Contains(mate.MateKind) && LocalEquationName(mate.Name))
                        mateDimensions.Add($"D1@{mate.Name}");
                    break;
                case AddGlobalOp global:
                    if (!LocalEquationName(global.Name) || global.RadianExpression.Length != 0 ||
                        !double.TryParse(global.Expression, NumberStyles.Float, CultureInfo.InvariantCulture, out var value) ||
                        !double.IsFinite(value) || global.Expression.Any(char.IsControl))
                        throw Refuse($"The assembly global {PyText.Repr(global.Name)} needs a local name and a finite numeric literal.");
                    if (!globals.Add(global.Name))
                        throw Refuse($"The assembly global {PyText.Repr(global.Name)} is added twice.");
                    break;
                case LinkDimensionOp link:
                    if (!mateDimensions.Contains(link.Dimension))
                        throw Refuse($"The link {PyText.Repr(link.Dimension)} must target a local dimension of a named mate this job has already made.");
                    if (link.RadianExpression.Length != 0 ||
                        link.Expression.Length < 3 || link.Expression[0] != '"' || link.Expression[^1] != '"' ||
                        !globals.Contains(link.Expression[1..^1]))
                        throw Refuse($"The link {PyText.Repr(link.Dimension)} must reference a global variable this job has already added.");
                    if (!linked.Add(link.Dimension))
                        throw Refuse($"The assembly dimension {PyText.Repr(link.Dimension)} is linked twice.");
                    break;
            }
        }
        foreach (var name in job.Senses.Keys)
        {
            if (!ops.OfType<MateOp>().Any(m => m.MateKind == "gear" && (m.Name.Length > 0 ? m.Name : m.Id) == name))
                throw Refuse($"The job carries a sense for {PyText.Repr(name)}, which is no gear mate it makes.");
        }
        foreach (var handle in job.Frames.Keys)
        {
            if (!known.Contains(handle))
            {
                CheckBindings(job);   // a binding is missing: refused with the whole set
                throw Refuse($"The job carries a frame for {handle}, which is neither inserted by this change nor one the box holds.");
            }
        }
        foreach (var handle in inserted)
        {
            if (!job.Frames.ContainsKey(handle))
                throw Refuse($"The job inserts {handle} and carries no frame to read it back against.");
        }
        if (job.TurnTest is { } test)
            CheckTurnTest(job, test, known);
        if (job.Hooks is { } hooks)
            CheckHooks(job, hooks);
        CheckBindings(job);
    }

    private static bool LocalEquationName(string name) =>
        name.Length != 0 && name == name.Trim() &&
        !name.Any(character => char.IsControl(character) || character is '"' or '@' or '=');

    /// <summary>
    /// The components a build or edit job must bind (PLAN-MCP §2.3 <c>components</c>), in order of first use: every
    /// component handle a step uses (Place, Fix, Unfix, either side of a Mate, a lock's two handles), every handle in
    /// <paramref name="frameHandles"/>, the turn test's gears and its <c>against</c> plane's component, less the handles
    /// the job inserts itself. The assembly's own planes (<c>asm:</c>) are no component. This is the one rule both the
    /// planner's job assembler and this reader hold a job to: a mesh binds its two gears, the rest of their train the
    /// turn test reads, and the layout part its drive is made against.
    /// </summary>
    public static IReadOnlyList<string> NeededBindings(BuildPlan plan, IEnumerable<string> frameHandles, TurnTestSpec? turnTest)
    {
        ArgumentNullException.ThrowIfNull(plan);
        ArgumentNullException.ThrowIfNull(frameHandles);
        var inserted = new HashSet<string>(plan.Ops.OfType<AddComponentOp>().Select(op => op.Id), StringComparer.Ordinal);
        var used = new List<string>();
        void Use(string handle)
        {
            if (handle.Length != 0 && handle != AssemblyFindings.AssemblyRef && !inserted.Contains(handle) &&
                !used.Contains(handle, StringComparer.Ordinal))
                used.Add(handle);
        }
        foreach (var op in plan.Ops)
        {
            switch (op)
            {
                case PlaceOp place:
                    Use(place.Component);
                    break;
                case FixOp fix:
                    Use(fix.Component);
                    break;
                case UnfixOp unfix:
                    Use(unfix.Component);
                    break;
                case MateOp mate:
                    var bare = mate.MateKind == "lock";
                    foreach (var side in new[] { mate.A, mate.B })
                    {
                        var reference = MateRef.Parse(side, bare, allowExternal: true);
                        if (reference.Kind != MateRefKind.AssemblyPlane && reference.Kind != MateRefKind.ExternalFace)
                            Use(reference.Handle);
                    }
                    break;
            }
        }
        foreach (var handle in frameHandles)
            Use(handle);
        if (turnTest is not null)
        {
            foreach (var handle in turnTest.Handles)
                Use(handle);
            if (turnTest.Against.Kind != MateRefKind.AssemblyPlane)
                Use(turnTest.Against.Handle);
        }
        return used;
    }

    /// <summary><c>components</c> is exactly <see cref="NeededBindings"/>: a missing handle would be refused at its
    /// first use, and one more would be looked for in the assembly with nothing to do there (and fail the change when
    /// the user renamed it).</summary>
    private static void CheckBindings(AssemblyJob job)
    {
        var needed = NeededBindings(job.Plan, job.Frames.Keys, job.TurnTest);
        var missing = needed.Where(h => !job.Components.ContainsKey(h)).ToList();
        var extra = job.Components.Keys.Where(h => !needed.Contains(h, StringComparer.Ordinal)).ToList();
        if (missing.Count == 0 && extra.Count == 0)
            return;
        var set = needed.Count == 0 ? "none" : string.Join(", ", needed);
        var bound = job.Components.Count == 0 ? "nothing" : string.Join(", ", job.Components.Keys);
        if (missing.Count != 0)
        {
            throw Refuse($"The job uses {string.Join(", ", missing)}, which {(missing.Count == 1 ? "is" : "are")} neither inserted by this change nor one the box holds: " +
                         $"components binds exactly the handles the job uses and does not insert ({set}), and it binds {bound}.");
        }
        throw Refuse($"components binds {string.Join(", ", extra)}, which the job uses nowhere: components binds exactly the handles " +
                     $"the job uses and does not insert ({set}).");
    }

    /// <summary>The wrong-Flip hook names gear mates this job makes, and needs the turn test that must catch them.</summary>
    private static void CheckHooks(AssemblyJob job, TestHooks hooks)
    {
        if (job.Job != AssemblyFindings.JobAssemblyEdit || job.TurnTest is null)
            throw Refuse("testHooks.wrongFlip leaves a gear mate turning its gears the wrong way, so it is taken only by an assembly.edit whose turn test must catch it.");
        foreach (var name in hooks.WrongFlip)
        {
            if (!job.Plan.Ops.OfType<MateOp>().Any(m => m.MateKind == "gear" && MateName(m) == name))
                throw Refuse($"testHooks.wrongFlip names {PyText.Repr(name)}, which is no gear mate this job makes.");
        }
    }

    private static void CheckMate(AssemblyJob job, MateOp mate, HashSet<string> known, HashSet<string> names)
    {
        if (!AssemblyFindings.MateTypes.ContainsKey(mate.MateKind) && !(job.Attachment is not null && mate.MateKind == "concentric"))
            throw Refuse($"There is no verified mate type for {PyText.Repr(mate.MateKind)}.");
        var bare = mate.MateKind == "lock";
        foreach (var side in new[] { mate.A, mate.B })
        {
            var reference = MateRef.Parse(side, bare, allowExternal: job.Attachment is not null);
            if (reference.Kind is not (MateRefKind.AssemblyPlane or MateRefKind.ExternalFace))
                Uses(job, known, reference.Handle, mate);
        }
        if (mate.MateKind == "gear")
        {
            if (!(mate.RatioA > 0 && mate.RatioB > 0))
                throw Refuse($"The gear mate {MateName(mate)} has the ratio {PyText.Literal(mate.RatioA)} : {PyText.Literal(mate.RatioB)}; both are tooth counts above 0.");
            var a = MateRef.Parse(mate.A);
            var b = MateRef.Parse(mate.B);
            if (a.Kind != MateRefKind.ComponentAxis || b.Kind != MateRefKind.ComponentAxis)
                throw Refuse($"The gear mate {MateName(mate)} joins {PyText.Repr(mate.A)} and {PyText.Repr(mate.B)}; a gear mate joins two gears' axes.");
            if (!job.Senses.TryGetValue(MateName(mate), out var sense))
                throw Refuse($"The gear mate {MateName(mate)} carries no sense, so which way it turns could not be read back; that is a fault in Gear Generator.");
            SenseGate(MateName(mate), sense);
        }
        if (!names.Add(MateName(mate)))
            throw Refuse($"Two mates of the job are named {PyText.Repr(MateName(mate))}.");
    }

    /// <summary><c>assembly_plan._sense_refusal</c>'s turned half (<c>swcom.turned_refusal</c>), for what reached the
    /// job: parallel axes need no angle; turned ones must say whether they meet and lie inside the angles the probes
    /// showed a turned gear mate turning right at.</summary>
    private static void SenseGate(string name, SenseSpec sense)
    {
        if (RuleH.Unit([sense.AxisA.X, sense.AxisA.Y, sense.AxisA.Z]) is null ||
            RuleH.Unit([sense.AxisB.X, sense.AxisB.Y, sense.AxisB.Z]) is null)
            throw Refuse($"The gear mate {name} carries an axis with no direction; that is a fault in Gear Generator.");
        if (Frames.Parallel(sense.AxisA, sense.AxisB))
            return;
        if (sense.Meet is not { } meet)
            throw Refuse($"The gear mate {name} joins gears on shafts at an angle and its job does not say whether they meet; that is a fault in Gear Generator.");
        var angle = Frames.AngleDeg(sense.AxisA, sense.AxisB);
        var (lo, hi) = meet ? AssemblyFindings.TurnedSenseAnglesMeet : AssemblyFindings.TurnedSenseAnglesSkew;
        if (angle < lo - AssemblyFindings.AngleSlack || angle > hi + AssemblyFindings.AngleSlack)
        {
            var shafts = meet ? "shafts that meet" : "shafts that pass each other";
            var finding = meet ? "TURNED_GEAR_MATE_SENSE_ANGLES" : "TURNED_GEAR_MATE_SENSE_ANGLES_SKEW";
            throw Refuse($"The gear mate {name} joins gears on {shafts} at {Text3(angle)}°, outside the {Text3(lo)}°–{Text3(hi)}° " +
                         $"the probes showed such a gear mate turning right at (findings.{finding}), so nothing is made or changed.");
        }
    }

    private static void CheckTurnTest(AssemblyJob job, TurnTestSpec test, HashSet<string> known)
    {
        // The turn test on demand (assembly.turn, M4) is a live assembly edit too, and makes no gear mate of its own.
        var onDemand = job.Job == AssemblyFindings.JobAssemblyTurn && job.Inspection is not null;
        if (job.Job != AssemblyFindings.JobAssemblyEdit && !onDemand)
            throw Refuse("The turn test runs inside SW-Agent's restoring scope, which only a live assembly edit grants; an assembly.build job carries none.");
        if (!job.MakesGearMate && !onDemand)
            throw Refuse("The job carries a turn test and makes no gear mate; the turn test alone is an assembly.turn job, which names the box's components in inspect.");
        if (test.Gears.Count == 0 || test.Gears.Count != test.Handles.Count)
            throw Refuse("The turn test's gears and handles are not one handle per gear.");
        if (test.Gears.Distinct(StringComparer.Ordinal).Count() != test.Gears.Count ||
            test.Handles.Distinct(StringComparer.Ordinal).Count() != test.Handles.Count)
            throw Refuse("The turn test names a gear or a handle twice.");
        foreach (var handle in test.Handles)
            Uses(job, known, handle, null);
        var index = test.Gears.ToList().IndexOf(test.Drive);
        if (index < 0 || test.Handles[index] != test.DriveHandle)
            throw Refuse($"The turn test drives {test.Drive} as {test.DriveHandle}, which is not one of its gears as named.");
        if (test.DrivePlane.Kind != MateRefKind.ComponentPlane || test.DrivePlane.Handle != test.DriveHandle)
            throw Refuse($"The turn test's drive plane {PyText.Repr(test.DrivePlane.Text)} is not a plane of {test.DriveHandle}.");
        if (test.DrivePlane.Target != AssemblyFindings.GearTopPlane)
            throw Refuse($"The turn test drives {test.Drive} by {PyText.Repr(test.DrivePlane.Text)}; only a gear's Top plane ({AssemblyFindings.GearTopPlane}) was driven by the probes.");
        if (test.Against.Kind == MateRefKind.AssemblyPlane)
            throw Refuse("The turn test is driven against the assembly's own plane, which is not proven as a drive reference yet (PLAN-MCP §2.8 step 2; M3 probes it first), so nothing is made.");
        if (test.Against.Text != AssemblyFindings.LayoutRightPlane)
            throw Refuse($"The turn test is driven against {PyText.Repr(test.Against.Text)}; in an assembly this server made it is the layout part's Right plane ({AssemblyFindings.LayoutRightPlane}).");
        Uses(job, known, test.Against.Handle, null);
        if (test.GlobalName.Length == 0 || test.GlobalName.Contains('"', StringComparison.Ordinal) ||
            test.MateName.Length == 0)
            throw Refuse("The turn test's global or mate has no usable name.");
        var step = Math.Abs(test.StepDeg);
        if (!(step > 0.0 && step < 90.0))
            throw Refuse($"turnTestDeg is {Frames.Deg(test.StepDeg)}; the turn test drives a gear by more than 0° and less than 90°.");
        var (lo, hi) = AssemblyFindings.DriveSeenDeg;
        foreach (var angle in new[] { test.StartDeg, test.StartDeg + test.StepDeg })
        {
            if (angle < lo - AssemblyFindings.AngleSlack || angle > hi + AssemblyFindings.AngleSlack)
                throw Refuse($"The turn test's drive would stand at {Frames.Deg(angle)}°, outside the {Frames.Deg(lo)}°–{Frames.Deg(hi)}° the probes drove at, so nothing is made.");
        }
        if (Math.Abs(Math.Abs(test.DriveTurnDeg) - step) > AssemblyFindings.AngleSlack)
            throw Refuse("The turn test's drive turn is not its step; that is a fault in Gear Generator.");
        foreach (var gear in test.Gears)
        {
            if (!test.Ratio.TryGetValue(gear, out var ratio) || !test.ExpectedDeg.TryGetValue(gear, out var expected))
                throw Refuse($"The turn test gives no ratio or expected turn for {gear}.");
            if (Math.Abs(ratio * test.DriveTurnDeg - expected) > 1e-9 * Math.Max(1.0, Math.Abs(expected)))
                throw Refuse($"The turn test's expected turn for {gear} is not its ratio times the drive's turn; that is a fault in Gear Generator.");
            if (!TurnTestRun.IsDiscriminating(expected) || !TurnTestRun.IsDiscriminating(ratio * test.DriveTurnDeg) ||
                !TurnTestRun.IsDiscriminating(ratio * test.StepDeg))
                throw Refuse(TurnTestRun.AmbiguousTurn(gear, expected));
        }
        if (test.Ratio.Count != test.Gears.Count || test.ExpectedDeg.Count != test.Gears.Count)
            throw Refuse("The turn test gives a ratio or an expected turn for a gear it does not name.");
        if (Math.Abs(test.Ratio[test.Drive] - 1.0) > 1e-12)
            throw Refuse("The turn test's drive does not turn once per turn of itself; that is a fault in Gear Generator.");
        if (!(test.ToleranceRad > 0 && test.BackToleranceMm > 0))
            throw Refuse("The turn test's tolerances are not above 0.");
        if (!(test.ToleranceRad < AssemblyFindings.TurnDiscriminationDeg * Math.PI / 360.0))
            throw Refuse("The turn test's toleranceRad must be less than half the minimum pose separation.");
    }

    private static void Uses(AssemblyJob job, HashSet<string> known, string handle, Op? op)
    {
        if (known.Contains(handle))
            return;
        if (!job.Plan.Ops.OfType<AddComponentOp>().Any(add => add.Id == handle))
            CheckBindings(job);   // a binding is missing: refused with the whole set
        var what = op is null ? "The turn test" : op.Kind;
        throw Refuse($"{what} uses {PyText.Repr(handle)} before this change inserts it.");
    }

    internal static string MateName(MateOp mate) => mate.Name.Length > 0 ? mate.Name : mate.Id;

    // -- the other sections -----------------------------------------------------------------------------------------

    private static Dictionary<string, ComponentBinding> Components(JsonElement data)
    {
        var out_ = new Dictionary<string, ComponentBinding>(StringComparer.Ordinal);
        foreach (var item in Object(data, "components"))
        {
            Keys(item.Value, ["name", "path"], ["identity"], $"components.{item.Name}");
            var name = Text(item.Value.GetProperty("name"), $"components.{item.Name}.name");
            var path = Text(item.Value.GetProperty("path"), $"components.{item.Name}.path");
            if (name.Length == 0)
                throw Refuse($"components.{item.Name} has no name.");
            CheckPartPath(path, $"components.{item.Name}");
            var identity = item.Value.TryGetProperty("identity", out var id) ? Text(id, $"components.{item.Name}.identity") : null;
            if (identity is not null && (identity.Length is 0 or > 8192 || !identity.StartsWith("assembly-object:document:", StringComparison.Ordinal)))
                throw Refuse($"components.{item.Name}.identity must identify an assembly occurrence.");
            out_[item.Name] = new ComponentBinding(name, path, identity);
        }
        return out_;
    }

    private static Dictionary<string, SenseSpec> Senses(JsonElement data)
    {
        var out_ = new Dictionary<string, SenseSpec>(StringComparer.Ordinal);
        foreach (var item in Object(data, "senses"))
        {
            var where = $"senses[{PyText.Repr(item.Name)}]";
            Keys(item.Value, SenseKeys, [], where);
            var meet = item.Value.GetProperty("meet");
            out_[item.Name] = new SenseSpec(
                Flag(item.Value.GetProperty("sameSense"), where + ".sameSense"),
                Vector(item.Value.GetProperty("axisA"), where + ".axisA"),
                Vector(item.Value.GetProperty("axisB"), where + ".axisB"),
                Vector(item.Value.GetProperty("originA"), where + ".originA"),
                Vector(item.Value.GetProperty("originB"), where + ".originB"),
                meet.ValueKind == JsonValueKind.Null ? null : Flag(meet, where + ".meet"));
        }
        return out_;
    }

    private static Dictionary<string, Frame> FramesOf(JsonElement data)
    {
        var out_ = new Dictionary<string, Frame>(StringComparer.Ordinal);
        foreach (var item in Object(data, "frames"))
            out_[item.Name] = FrameFrom(item.Value, $"frames.{item.Name}");
        return out_;
    }

    internal static Frame FrameFrom(JsonElement data, string where)
    {
        Keys(data, ["rotation", "at"], [], where);
        var rotation = Numbers(data.GetProperty("rotation"), where + ".rotation");
        if (!Frames.IsRotation(rotation))
            throw Refuse($"{where}.rotation is not a rotation.");
        return new Frame(rotation, Vector(data.GetProperty("at"), where + ".at"));
    }

    private static TurnTestSpec TurnTest(JsonElement data)
    {
        const string where = "turnTest";
        Keys(data, TurnTestKeys, [], where);
        string S(string key) => Text(data.GetProperty(key), $"{where}.{key}");
        double N(string key) => Number(data.GetProperty(key), $"{where}.{key}");
        var gears = Texts(data.GetProperty("gears"), $"{where}.gears");
        var handles = Texts(data.GetProperty("handles"), $"{where}.handles");
        return new TurnTestSpec(
            S("drive"), S("driveHandle"), MateRef.Parse(S("drivePlane")), MateRef.Parse(S("against")), S("globalName"),
            S("mateName"), N("startDeg"), N("stepDeg"), N("driveTurnDeg"),
            Flag(data.GetProperty("driveSenseMeasured"), $"{where}.driveSenseMeasured"), gears, handles,
            NumberMap(data.GetProperty("ratio"), $"{where}.ratio"),
            NumberMap(data.GetProperty("expectedDeg"), $"{where}.expectedDeg"), N("toleranceRad"), N("backToleranceMm"));
    }

    // -- strict JSON ---------------------------------------------------------------------------------------------

    private const string Prefix = "The assembly job is refused and nothing is made: ";

    internal static JobRefusedException Refuse(string sentence) => new(Prefix + sentence);

    private static void NoDuplicates(JsonElement data, string where)
    {
        switch (data.ValueKind)
        {
            case JsonValueKind.Object:
            {
                var seen = new HashSet<string>(StringComparer.Ordinal);
                foreach (var p in data.EnumerateObject())
                {
                    if (!seen.Add(p.Name))
                        throw Refuse($"{where} gives the key {PyText.Repr(p.Name)} twice.");
                    NoDuplicates(p.Value, $"{where}.{p.Name}");
                }
                break;
            }
            case JsonValueKind.Array:
                foreach (var item in data.EnumerateArray())
                    NoDuplicates(item, where);
                break;
        }
    }

    private static void Keys(JsonElement data, IReadOnlyList<string> required, IReadOnlyList<string> optional, string where)
    {
        if (data.ValueKind != JsonValueKind.Object)
            throw Refuse($"{where} is not an object.");
        var names = data.EnumerateObject().Select(p => p.Name).ToList();
        var missing = required.Where(k => !names.Contains(k, StringComparer.Ordinal)).ToList();
        if (missing.Count != 0)
            throw Refuse($"{where} has no {string.Join(", ", missing)}.");
        var unknown = names.Where(n => !required.Contains(n, StringComparer.Ordinal) && !optional.Contains(n, StringComparer.Ordinal)).ToList();
        if (unknown.Count != 0)
            throw Refuse($"{where} names {string.Join(", ", unknown)}, which it does not have.");
    }

    private static JsonElement.ObjectEnumerator Object(JsonElement data, string where)
    {
        if (data.ValueKind != JsonValueKind.Object)
            throw Refuse($"{where} is not an object.");
        return data.EnumerateObject();
    }

    private static string Text(JsonElement value, string where)
    {
        if (value.ValueKind != JsonValueKind.String)
            throw Refuse($"{where} is {JobReader.PyRepr(value)}, not text.");
        return value.GetString() ?? "";
    }

    private static List<string> Texts(JsonElement value, string where)
    {
        if (value.ValueKind != JsonValueKind.Array)
            throw Refuse($"{where} is not an array.");
        return value.EnumerateArray().Select((v, i) => Text(v, $"{where}[{i}]")).ToList();
    }

    private static bool Flag(JsonElement value, string where) => value.ValueKind switch
    {
        JsonValueKind.True => true,
        JsonValueKind.False => false,
        _ => throw Refuse($"{where} is {JobReader.PyRepr(value)}, not true or false."),
    };

    private static double Number(JsonElement value, string where)
    {
        if (value.ValueKind != JsonValueKind.Number || !value.TryGetDouble(out var d) || !double.IsFinite(d))
            throw Refuse($"{where} is {JobReader.PyRepr(value)}, not a finite number.");
        return d;
    }

    private static List<double> Numbers(JsonElement value, string where)
    {
        if (value.ValueKind != JsonValueKind.Array)
            throw Refuse($"{where} is not an array.");
        return value.EnumerateArray().Select((v, i) => Number(v, $"{where}[{i}]")).ToList();
    }

    private static Vec3 Vector(JsonElement value, string where)
    {
        var n = Numbers(value, where);
        if (n.Count != 3)
            throw Refuse($"{where} has {n.Count} items where 3 belong.");
        return new Vec3(n[0], n[1], n[2]);
    }

    private static Dictionary<string, double> NumberMap(JsonElement value, string where)
    {
        var out_ = new Dictionary<string, double>(StringComparer.Ordinal);
        foreach (var p in Object(value, where))
            out_[p.Name] = Number(p.Value, $"{where}.{p.Name}");
        return out_;
    }

    private static void CheckPartPath(string path, string what)
    {
        if (!WindowsPath().IsMatch(path))
            throw Refuse($"{what} is {PyText.Repr(path)}, which is not a Windows path (C:\\… or \\\\server\\share\\…); SolidWorks reads Windows paths only.");
        if (!path.EndsWith(".SLDPRT", StringComparison.OrdinalIgnoreCase))
            throw Refuse($"{what} is {PyText.Repr(path)}, which is not a saved part (.SLDPRT).");
    }

    private static string Text3(double value) => PyText.General(PyText.Round(value, 3) + 0.0);

    [GeneratedRegex(@"^(?:[A-Za-z]:\\|\\\\[^\\]+\\[^\\]+\\)", RegexOptions.CultureInvariant)]
    private static partial Regex WindowsPath();
}
