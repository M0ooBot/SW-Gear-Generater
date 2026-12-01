using System.Text.Json;
using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>
/// What the inspection jobs (PLAN-MCP §1.2 <c>gear_check</c>, §2.3 <c>assembly.turn</c>, phase M4) hold as fact, each
/// named by the Python value it mirrors in <c>src/gear_generator/jobs/inspection.py</c> or <c>findings.py</c>.
/// <para>
/// <b>Nothing here is proven in C#.</b> Interference was measured by the desktop path (pywin32, late-bound) and by
/// SW-Agent's spike 09 (experiment 6, native, not through this library); no inspection has run through SW-Agent.
/// Experiment 6 is why an inspection is never an <c>assembly.read</c>: the check cleared the selection and set the
/// assembly's save flag, so it runs as a live assembly edit whose whole change is under <c>expectNoNetChange</c>, and
/// the job puts the user's selection back itself (SPEC/09, implementation sequence step 4).
/// </para>
/// </summary>
public static class InspectionFindings
{
    /// <summary><c>inspection.INSPECTION_SCHEMA</c>: the <c>inspect</c> section's and the reading's schema.</summary>
    public const int Schema = 1;

    /// <summary><c>inspection.SCOPE_ASSEMBLY</c>: nothing selected, so SolidWorks checks every top-level component
    /// (the desktop path's runs; UNPROVEN in C#).</summary>
    public const string ScopeAssembly = "assembly";

    /// <summary><c>inspection.SCOPE_COMPONENTS</c>: exactly the named components selected (experiment 6's pair).</summary>
    public const string ScopeComponents = "components";

    /// <summary><c>inspection.AT_STATIC</c>, <c>AT_DRIVE_START</c>, <c>AT_DRIVE_STEP</c>.</summary>
    public const string AtStatic = "static";

    public const string AtDriveStart = "drive-start";
    public const string AtDriveStep = "drive-step";

    public static readonly IReadOnlyList<string> Scopes = [ScopeAssembly, ScopeComponents];
    public static readonly IReadOnlyList<string> Positions = [AtStatic, AtDriveStart, AtDriveStep];

    /// <summary><c>findings.INTERFERENCE_OPTIONS</c>, in its order: each <c>IInterferenceDetectionMgr</c> member set
    /// before counting (probe interference, SolidWorks 2026; set late-bound, never read back there).</summary>
    public static readonly IReadOnlyList<InterferenceOption> InterferenceOptions =
    [
        new("TreatCoincidenceAsInterference", false),
        new("TreatSubAssembliesAsComponents", true),
        new("IncludeMultibodyPartInterferences", true),
        new("MakeInterferingPartsTransparent", false),
        new("CreateFastenersFolder", false),
        new("IgnoreHiddenBodies", true),
        new("ShowIgnoredInterferences", false),
        new("UseTransform", false),
    ];

    /// <summary><c>IInterference.Volume</c> is in m³; the reading is in mm³ (<c>swcom.interferences</c>: × 1e9).</summary>
    public const double CubicMillimetresPerCubicMetre = 1e9;

    /// <summary><c>swComponentVisibilityState_e.swComponentVisible</c>: <c>IComponent2.Visible</c> for a shown
    /// component (0 is hidden).</summary>
    public const int ComponentVisible = 1;

    /// <summary>The request parameter (SPEC/09 X3.2) that puts the whole change in SW-Agent's restoring scope; an
    /// inspection job is admitted only with it true.</summary>
    public const string ExpectNoNetChange = "expectNoNetChange";
}

/// <summary>One <c>IInterferenceDetectionMgr</c> option, by member name, and its value.</summary>
public sealed record InterferenceOption(string Name, bool Value);

/// <summary>A box component the inspection may refer to: its plan <paramref name="Handle"/>, the <c>Name2</c> SW-Agent
/// last described it by, and the box's gear id (<c>""</c> for the layout part). For a selected or driven target,
/// <paramref name="Identity"/> identifies the exact occurrence in the live assembly before any action.
/// <paramref name="Path"/> is the expected part file when available.</summary>
public sealed record InspectComponent(string Handle, string Name, string Gear, string? Identity, string? Path);

/// <summary>The interference asked for (<c>inspection.InterferenceRequest</c>): the scope, the positions, the chosen
/// components by handle (scope <c>components</c> only), and the options to set.</summary>
public sealed record InterferenceAsk(string Scope, IReadOnlyList<string> At, IReadOnlyList<string> Components,
                                     IReadOnlyList<InterferenceOption> Options)
{
    /// <summary>Whether a check is asked for at <paramref name="position"/>.</summary>
    public bool Asks(string position) => At.Contains(position, StringComparer.Ordinal);
}

/// <summary>A job's <c>inspect</c> section, read: the box's components and the interference asked for (null for a turn
/// alone). The turn itself is the job's <see cref="AssemblyJob.TurnTest"/>, read by the assembly reader's own rule.</summary>
public sealed record InspectionSpec(IReadOnlyList<InspectComponent> Components, InterferenceAsk? Interference)
{
    public InspectComponent? Component(string handle) => Components.FirstOrDefault(c => c.Handle == handle);

    public HashSet<string> Targets(TurnTestSpec? turn)
    {
        var targets = new HashSet<string>(Interference?.Components ?? [], StringComparer.Ordinal);
        if (turn is not null)
        {
            targets.UnionWith(turn.Handles);
            if (turn.Against.Kind != MateRefKind.AssemblyPlane)
                targets.Add(turn.Against.Handle);
        }
        return targets;
    }
}

/// <summary>
/// Reads a job's <c>inspect</c> section (<c>InspectionRequest.to_data</c>) strictly, and refuses, before anything is
/// sent to SolidWorks, every inspection this library would not run as Python meant it. The wire form, schema 1:
/// <code>
/// "inspect": {"schema": 1,
///             "components": [{"handle": "gear1", "name": "P-1", "gear": "P"}, …],
///             "interference": {"scope": "assembly", "at": ["static"], "components": [],
///                              "restoreSelection": true, "options": [["TreatCoincidenceAsInterference", false], …]}}
/// </code>
/// <c>interference</c> is optional (a turn alone). The holds are <c>inspection.inspection_request</c>'s, so a job
/// Python sends is not refused here for a fault Python would have caught, and a job Python would refuse is not run.
/// </summary>
public static class InspectionReader
{
    public static readonly IReadOnlyList<string> Keys = ["schema", "components"];
    public static readonly IReadOnlyList<string> OptionalKeys = ["interference"];
    public static readonly IReadOnlyList<string> ComponentKeys = ["handle", "name", "gear"];
    public static readonly IReadOnlyList<string> InterferenceKeys = ["scope", "at", "components", "restoreSelection", "options"];

    /// <summary>Read <paramref name="data"/> for a job of kind <paramref name="kind"/> carrying
    /// <paramref name="turn"/>.</summary>
    /// <exception cref="JobRefusedException">With the assembly reader's prefix and the sentence.</exception>
    public static InspectionSpec Read(JsonElement data, string kind, TurnTestSpec? turn)
    {
        Check(data, Keys, OptionalKeys, "inspect");
        var schema = data.GetProperty("schema");
        if (schema.ValueKind != JsonValueKind.Number || !schema.TryGetInt32(out var number) || number != InspectionFindings.Schema)
            throw Refuse($"inspect is schema {JobReader.PyRepr(schema)}; this library reads inspect schema {InspectionFindings.Schema}.");
        var components = Components(data.GetProperty("components"));
        InterferenceAsk? interference = null;
        if (data.TryGetProperty("interference", out var i) && i.ValueKind != JsonValueKind.Null)
            interference = Interference(i, components, turn);

        if (kind == AssemblyFindings.JobAssemblyTurn && turn is null)
            throw Refuse("An assembly.turn job is the turn test on demand, and this one carries no turnTest.");
        if (kind == AssemblyFindings.JobAssemblyEdit && turn is not null)
            throw Refuse("An inspection that turns the train is an assembly.turn job; an assembly.edit inspection checks interference only.");
        if (kind == AssemblyFindings.JobAssemblyEdit && interference is null)
            throw Refuse("An assembly.edit inspection checks interference, and this one asks for none.");
        if (turn is not null)
            CheckTurn(turn, components);
        var spec = new InspectionSpec(components, interference);
        foreach (var handle in spec.Targets(turn))
        {
            if (string.IsNullOrWhiteSpace(spec.Component(handle)?.Identity))
                throw Refuse($"The inspection target {handle} has no persistent occurrence identity.");
        }
        return spec;
    }

    private static List<InspectComponent> Components(JsonElement data)
    {
        if (data.ValueKind != JsonValueKind.Array)
            throw Refuse("inspect.components is not an array.");
        var out_ = new List<InspectComponent>();
        foreach (var (item, index) in data.EnumerateArray().Select((v, n) => (v, n)))
        {
            var where = $"inspect.components[{index}]";
            Check(item, ComponentKeys, ["identity", "path"], where);
            var c = new InspectComponent(Text(item.GetProperty("handle"), where + ".handle"),
                                         Text(item.GetProperty("name"), where + ".name"),
                                         Text(item.GetProperty("gear"), where + ".gear"),
                                         item.TryGetProperty("identity", out var identity) ? Text(identity, where + ".identity") : null,
                                         item.TryGetProperty("path", out var path) ? Text(path, where + ".path") : null);
            if (c.Handle.Trim().Length == 0 || c.Name.Trim().Length == 0)
                throw Refuse($"{where} has no handle or no name; each component of the box needs both.");
            if (c.Name.Contains('/', StringComparison.Ordinal))
            {
                throw Refuse($"{c.Handle} is given as {PyText.Repr(c.Name)}, the Name2 of a component inside a subassembly; " +
                             "the job finds the box's components among the top-level ones.");
            }
            out_.Add(c);
        }
        foreach (var (what, values) in new[]
                 {
                     ("handle", out_.Select(c => c.Handle).ToList()), ("name", out_.Select(c => c.Name).ToList()),
                     ("gear", out_.Select(c => c.Gear).Where(g => g.Length != 0).ToList()),
                 })
        {
            var twice = values.GroupBy(v => v, StringComparer.Ordinal).Where(g => g.Count() > 1).Select(g => g.Key).Order(StringComparer.Ordinal).FirstOrDefault();
            if (twice is not null)
                throw Refuse($"inspect.components gives the {what} {PyText.Repr(twice)} for two components of the box.");
        }
        return out_;
    }

    private static InterferenceAsk Interference(JsonElement data, IReadOnlyList<InspectComponent> components, TurnTestSpec? turn)
    {
        const string where = "inspect.interference";
        Check(data, InterferenceKeys, [], where);
        var scope = Text(data.GetProperty("scope"), where + ".scope");
        if (!InspectionFindings.Scopes.Contains(scope, StringComparer.Ordinal))
            throw Refuse($"The interference scope is {PyText.Repr(scope)}, not one of {string.Join(", ", InspectionFindings.Scopes)}.");
        var at = Texts(data.GetProperty("at"), where + ".at");
        if (at.Count == 0 || at.Any(a => !InspectionFindings.Positions.Contains(a, StringComparer.Ordinal)) ||
            at.Distinct(StringComparer.Ordinal).Count() != at.Count)
        {
            throw Refuse($"Interference is checked at one or more of {string.Join(", ", InspectionFindings.Positions)}, each once; " +
                         $"[{string.Join(", ", at.Select(PyText.Repr))}] is not that.");
        }
        if (turn is null && at.Any(a => a != InspectionFindings.AtStatic))
            throw Refuse("Interference while turning is checked at the turn test's positions, and this inspection does not turn the train.");
        var chosen = Texts(data.GetProperty("components"), where + ".components");
        if (scope == InspectionFindings.ScopeComponents)
        {
            if (chosen.Count < 2)
                throw Refuse("A check of chosen components looks only among them, so it names two or more.");
            if (chosen.FirstOrDefault(h => components.All(c => c.Handle != h)) is { } unknown)
            {
                throw Refuse($"The interference check names {PyText.Repr(unknown)}, which is not a component of the box; a user's " +
                             "component is checked through the whole assembly.");
            }
            if (chosen.Distinct(StringComparer.Ordinal).Count() != chosen.Count)
                throw Refuse("The interference check names a chosen component twice; each is selected once.");
            if (!components.Any(c => c.Gear.Length != 0 && chosen.Contains(c.Handle, StringComparer.Ordinal)))
                throw Refuse("The chosen components include no gear of the box, so the check says nothing about the gears; check the whole assembly instead.");
        }
        else if (chosen.Count != 0)
        {
            throw Refuse("A check of the whole assembly selects nothing, so it names no components.");
        }
        var restore = data.GetProperty("restoreSelection");
        if (restore.ValueKind != JsonValueKind.True)
        {
            throw Refuse("An interference check clears the user's selection (SPEC/09 experiment 6), and this job puts it back " +
                         $"afterwards; restoreSelection is {JobReader.PyRepr(restore)}, not true.");
        }
        var options = Options(data.GetProperty("options"));
        return new InterferenceAsk(scope, at, chosen, options);
    }

    /// <summary>The options as sent, held to <see cref="InspectionFindings.InterferenceOptions"/>: the same members with
    /// the same values (in any order), each once. A member this library does not know is unsupported, and is refused
    /// rather than skipped.</summary>
    private static List<InterferenceOption> Options(JsonElement data)
    {
        const string where = "inspect.interference.options";
        if (data.ValueKind != JsonValueKind.Array)
            throw Refuse($"{where} is not an array.");
        var out_ = new List<InterferenceOption>();
        foreach (var (item, index) in data.EnumerateArray().Select((v, n) => (v, n)))
        {
            if (item.ValueKind != JsonValueKind.Array || item.GetArrayLength() != 2 || item[0].ValueKind != JsonValueKind.String ||
                item[1].ValueKind is not (JsonValueKind.True or JsonValueKind.False))
                throw Refuse($"{where}[{index}] is not a [name, true or false] pair.");
            out_.Add(new InterferenceOption(item[0].GetString() ?? "", item[1].GetBoolean()));
        }
        var known = InspectionFindings.InterferenceOptions;
        if (out_.FirstOrDefault(o => known.All(k => k.Name != o.Name)) is { } unsupported)
        {
            throw Refuse($"The interference option {PyText.Repr(unsupported.Name)} is not one this library sets " +
                         $"({string.Join(", ", known.Select(k => k.Name))}), so it is unsupported and nothing is checked.");
        }
        if (out_.Select(o => o.Name).Distinct(StringComparer.Ordinal).Count() != out_.Count)
            throw Refuse($"{where} gives an option twice, so which value it is set to is not known.");
        var differ = known.Where(k => !out_.Contains(k)).Select(k => k.Name).ToList();
        if (differ.Count != 0)
        {
            throw Refuse($"The interference options differ from findings.INTERFERENCE_OPTIONS ({string.Join(", ", differ)}), the " +
                         "only settings the desktop path measured interference with, so nothing is checked.");
        }
        return out_;
    }

    /// <summary>The turn test against the box (<c>inspection._check_turn</c>'s first half): every gear it reads, and the
    /// component of the plane it drives against, given as a component of the box, each as the gear the box gives it.
    /// The rest of the turn test is the assembly reader's own rule (<c>CheckTurnTest</c>).</summary>
    private static void CheckTurn(TurnTestSpec turn, IReadOnlyList<InspectComponent> components)
    {
        if (turn.Gears.Count != turn.Handles.Count)
            throw Refuse("The turn test's gears and handles are not one handle per gear.");
        for (var i = 0; i < turn.Handles.Count; i++)
        {
            var given = components.FirstOrDefault(c => c.Handle == turn.Handles[i])
                ?? throw Refuse($"The turn test reads {turn.Handles[i]}, which is not given as a component of the box.");
            if (given.Gear != turn.Gears[i])
                throw Refuse($"The turn test reads {given.Handle} as {turn.Gears[i]}, and the box gives {given.Handle} as {(given.Gear.Length != 0 ? given.Gear : "no gear")}.");
        }
        if (turn.Against.Kind != MateRefKind.AssemblyPlane && components.All(c => c.Handle != turn.Against.Handle))
            throw Refuse($"The turn test drives against {turn.Against.Text}, whose component is not given as a component of the box.");
    }

    // -- strict JSON (the assembly reader's rules, for this section) --------------------------------------------------

    private static JobRefusedException Refuse(string sentence) => AssemblyJobReader.Refuse(sentence);

    private static void Check(JsonElement data, IReadOnlyList<string> required, IReadOnlyList<string> optional, string where)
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

    private static string Text(JsonElement value, string where) =>
        value.ValueKind == JsonValueKind.String ? value.GetString() ?? "" : throw Refuse($"{where} is {JobReader.PyRepr(value)}, not text.");

    private static List<string> Texts(JsonElement value, string where)
    {
        if (value.ValueKind != JsonValueKind.Array)
            throw Refuse($"{where} is not an array.");
        return value.EnumerateArray().Select((v, i) => Text(v, $"{where}[{i}]")).ToList();
    }
}
