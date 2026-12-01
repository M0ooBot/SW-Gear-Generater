// DEV-ONLY (M1 qualification). The pure half of the isolated-edit probe: which global is edited and to what, and the
// judgements over what was read. No COM, no SolidWorks, no SW-Agent: GearGenerator.Qualification.Tests compiles this
// file on its own and runs it on any machine. The COM half is IsolatedEditEntry.cs and IsolatedReadSolidWorks.cs.
//
// Every judgement takes a reading in the shape the production read-back writes (GearGenerator.Jobs.Readings.Take:
// "equations" [[text, value]], "globals" {name: value}, "features" [[name, type]], "featureStates"
// [[name, type, code, warning]], "featureErrors", "rebuildStatus", "sketches" {name: status}, "bodies", "volumeMm3",
// "saveFlag"), so the in-gate reads and the separate production part.read are judged by one rule. The Python checker
// (probe/csharp/qualification/isolated_edit.py) holds the same rules for the production read; its tests read this
// file's constants as text.

using System.Globalization;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using GearGenerator.Jobs;

namespace GearGenerator.Qualification;

/// <summary>The edit the probe makes: one global, from the plan's own text to another.</summary>
public sealed record EditTarget(string Global, string From, string To);

/// <summary>What the gate's new document was before anything was built in it.</summary>
public sealed record FreshDocument(
    string Title,
    string Path,
    int DocType,
    int Equations,
    int SolidBodies,
    int Sketches,
    int TopLevelFeatures,
    bool SaveFlag,
    int BoundTargets);

/// <summary>One SolidWorks call the edit made, as made: "get", "put" or "call", the member, its arguments, and what it
/// returned (a property put returns nothing: null).</summary>
public sealed record EditCall(string Kind, string Member, IReadOnlyList<object?> Arguments, object? Returned);

/// <summary>The edit as IsolatedReadSolidWorks.SetGlobal made it: how many equations it searched, the index it found,
/// the text set and read back, what ForceRebuild3(false) returned, what Value(index) read after it, the search's calls
/// (GetEquationMgr, GetCount, each Equation(i) read) and the edit's own four calls (the put of Equation(index), its read
/// back, ForceRebuild3, Value(index)).</summary>
public sealed record EditMade(int Count, int Index, string Set, string Read, bool Rebuilt, double Value,
                              IReadOnlyList<EditCall> Search, IReadOnlyList<EditCall> Calls);

/// <summary>A job the probe refuses before it changes anything, or a check that failed after it did.</summary>
public sealed class IsolatedEditRefusedException : Exception
{
    public IsolatedEditRefusedException()
    {
    }

    public IsolatedEditRefusedException(string message) : base(message)
    {
    }

    public IsolatedEditRefusedException(string message, Exception innerException) : base(message, innerException)
    {
    }
}

public static partial class IsolatedEditRules
{
    /// <summary>The entry's name in the TEMP-generated development manifest (never the production manifest).</summary>
    public const string EntryName = "qualification.isolated-edit";

    /// <summary>The development extension's id (its own package; the production id is gear-generator).</summary>
    public const string ExtensionId = "gear-generator-isoedit";

    /// <summary>parts_qualification.EDIT_GLOBAL and EDIT_STEP: "No. of Teeth" + 15 (25 -> 40, as M0).</summary>
    public const string EditGlobal = "No. of Teeth";
    public const int EditStep = 15;

    /// <summary>swbuild.VALUE_TOLERANCE, and parts_qualification.VOLUME_TOLERANCE (relative).</summary>
    public const double ValueTolerance = 1e-6;
    public const double VolumeTolerance = 1e-6;

    /// <summary>swconst swConstrainedStatus_e.swFullyConstrained; swDocumentTypes_e.swDocPART.</summary>
    public const int FullyDefined = 3;
    public const int PartType = 1;

    /// <summary>The job kind the entry takes: the production part.build job, byte for byte (JobReader allows no
    /// other key, so the edit cannot be carried in the job: it is worked out from the plan, as Python's
    /// edit_target does by default).</summary>
    public const string JobKind = "part.build";

    /// <summary>What starts the one ctx.Log line that records the edit's own calls (parts_qualification.EDIT_CALLS_PREFIX).
    /// On success SW-Agent keeps a job's ctx.Log lines only in its worker log (script.progress), never in a receipt;
    /// on failure the same record is in the in-gate record (extensionResult).</summary>
    public const string EditCallsPrefix = "gear-m1-edit-calls 1 ";

    /// <summary>SW-Agent's ProgressMessage.MaxLine: a ctx.Log line longer than this is cut.</summary>
    public const int ProgressLineLimit = 500;

    [GeneratedRegex("^\\s*\"([^\"]+)\"\\s*=\\s*(.*)$", RegexOptions.Singleline | RegexOptions.CultureInvariant)]
    private static partial Regex EquationName();

    [GeneratedRegex("^[0-9]+\\z", RegexOptions.CultureInvariant)]
    private static partial Regex WholeNumber();

    /// <summary>parts_qualification.edit_target's default: the one AddGlobal named "No. of Teeth", whose text is a
    /// whole number, set to that number plus 15. Refused, with a sentence, for a plan with none (the layout part).</summary>
    public static EditTarget Target(BuildPlan plan)
    {
        ArgumentNullException.ThrowIfNull(plan);
        var adds = plan.Globals().Where(g => g.Name == EditGlobal).ToList();
        if (adds.Count != 1)
        {
            throw new IsolatedEditRefusedException(
                $"The plan has {adds.Count} global(s) named \"{EditGlobal}\", and the isolated edit needs exactly one; " +
                "nothing was built.");
        }
        var start = adds[0].Expression.Trim();
        if (!WholeNumber().IsMatch(start))
        {
            throw new IsolatedEditRefusedException(
                $"\"{EditGlobal}\" starts as '{start}', which is not a whole number, so the edit has no default; nothing was built.");
        }
        var to = (long.Parse(start, CultureInfo.InvariantCulture) + EditStep).ToString(CultureInfo.InvariantCulture);
        return new EditTarget(EditGlobal, start, to);
    }

    /// <summary>equations.equation_text, as the worker writes it: "Name"= expression.</summary>
    public static string EquationText(string name, string expression) => "\"" + name + "\"= " + expression;

    /// <summary>equations.split_equation's left side; null for a text that is not "name"= expression.</summary>
    public static string? NameOf(string text)
    {
        var match = EquationName().Match(text ?? "");
        return match.Success ? match.Groups[1].Value : null;
    }

    /// <summary>swcom's read-back comparison of an equation: equal with every space taken out.</summary>
    public static bool SameIgnoringSpaces(string? a, string? b) =>
        (a ?? "").Replace(" ", "", StringComparison.Ordinal) == (b ?? "").Replace(" ", "", StringComparison.Ordinal);

    /// <summary>|a − b| ≤ tolerance · max(1, |a|, |b|) (swbuild._verify's, and parts_qualification._close).</summary>
    public static bool Close(double a, double b, double tolerance) =>
        Math.Abs(a - b) <= tolerance * Math.Max(1.0, Math.Max(Math.Abs(a), Math.Abs(b)));

    // -- the edit's own calls, recorded as made

    private static JsonNode? Node(object? value) => value switch
    {
        null => null,
        bool b => JsonValue.Create(b),
        int i => JsonValue.Create(i),
        long l => JsonValue.Create(l),
        double d when double.IsFinite(d) => JsonValue.Create(d),
        double d => JsonValue.Create(d.ToString("R", CultureInfo.InvariantCulture)),
        string s => JsonValue.Create(s),
        _ => JsonValue.Create(Convert.ToString(value, CultureInfo.InvariantCulture)),
    };

    /// <summary>Calls as rows: [kind, member, [arguments], returned].</summary>
    public static JsonArray CallRows(IEnumerable<EditCall> calls)
    {
        ArgumentNullException.ThrowIfNull(calls);
        var rows = new JsonArray();
        foreach (var c in calls)
            rows.Add(new JsonArray(c.Kind, c.Member, new JsonArray(c.Arguments.Select(Node).ToArray()), Node(c.Returned)));
        return rows;
    }

    /// <summary>The record of the edit's own calls: the request key and part title that tie it to the run (the worker
    /// names the act by a job id no receipt carries), the global, how many equations were searched, the index found, and
    /// the four calls with their arguments and what each returned.</summary>
    public static JsonObject EditCallsRecord(string requestKey, string title, EditTarget target, EditMade edit)
    {
        ArgumentNullException.ThrowIfNull(target);
        ArgumentNullException.ThrowIfNull(edit);
        return new JsonObject
        {
            ["requestKey"] = requestKey,
            ["title"] = title,
            ["global"] = target.Global,
            ["count"] = edit.Count,
            ["index"] = edit.Index,
            ["calls"] = CallRows(edit.Calls),
        };
    }

    /// <summary>The one ctx.Log line for <paramref name="record"/>, never longer than SW-Agent keeps. A record that
    /// would not fit is not cut (cut JSON proves nothing): the line then says so, with the key and title only.</summary>
    public static string EditCallsLine(JsonObject record)
    {
        ArgumentNullException.ThrowIfNull(record);
        var line = EditCallsPrefix + record.ToJsonString();
        if (line.Length <= ProgressLineLimit)
            return line;
        var said = new JsonObject
        {
            ["requestKey"] = record["requestKey"]?.DeepClone(),
            ["title"] = record["title"]?.DeepClone(),
            ["notLogged"] = string.Create(CultureInfo.InvariantCulture,
                $"the edit-call record is {line.Length} characters, over SW-Agent's {ProgressLineLimit}-character progress line"),
        };
        return EditCallsPrefix + said.ToJsonString();
    }

    /// <summary>What the edit's own calls returned that says it did not take: the text read back is not the text set,
    /// ForceRebuild3(false) returned false, or Value(index) after the rebuild is not the target value.</summary>
    public static List<string> EditCallProblems(EditTarget target, EditMade edit)
    {
        ArgumentNullException.ThrowIfNull(target);
        ArgumentNullException.ThrowIfNull(edit);
        var problems = new List<string>();
        if (!SameIgnoringSpaces(edit.Read, edit.Set))
            problems.Add($"the equation reads '{edit.Read}' after being set to '{edit.Set}'");
        if (!edit.Rebuilt)
            problems.Add("the edit: ForceRebuild3(false) returned false");
        if (!Close(edit.Value, double.Parse(target.To, CultureInfo.InvariantCulture), ValueTolerance))
            problems.Add($"the edit: Value({edit.Index.ToString(CultureInfo.InvariantCulture)}) reads {edit.Value.ToString("R", CultureInfo.InvariantCulture)} after the rebuild, not {target.To}");
        return problems;
    }

    /// <summary>Why the document the gate handed over is not a brand-new, empty, untitled part; empty when it is.</summary>
    public static List<string> FreshProblems(FreshDocument d)
    {
        ArgumentNullException.ThrowIfNull(d);
        var problems = new List<string>();
        if (d.BoundTargets != 0)
            problems.Add($"the route bound {d.BoundTargets} target document(s); an isolated creation binds none");
        if (d.DocType != PartType)
            problems.Add($"ctx.Document is of type {d.DocType}, not a part");
        if (d.Path.Length != 0)
            problems.Add("ctx.Document has a path, so it is a saved file and not a new part");
        if (d.Title.Length == 0)
            problems.Add("ctx.Document has no title");
        if (d.Equations != 0)
            problems.Add($"ctx.Document already holds {d.Equations} equation(s)");
        if (d.SolidBodies != 0)
            problems.Add($"ctx.Document already holds {d.SolidBodies} solid body(ies)");
        if (d.Sketches != 0)
            problems.Add($"ctx.Document already holds {d.Sketches} sketch(es)");
        return problems;
    }

    // -- readings (Readings.Take's shape)

    private static double? Num(JsonNode? n)
    {
        if (n is JsonValue v)
        {
            if (v.TryGetValue<double>(out var d))
                return double.IsFinite(d) ? d : null;
            if (v.TryGetValue<long>(out var l))
                return l;
            if (v.TryGetValue<int>(out var i))
                return i;
        }
        return null;
    }

    private static int? Int(JsonNode? n) => n is JsonValue v && v.TryGetValue<int>(out var i) ? i
        : n is JsonValue w && w.TryGetValue<long>(out var l) && l is >= int.MinValue and <= int.MaxValue ? (int)l : null;

    /// <summary>The equation rows of a reading as (text, value); null when they did not read in their shape.</summary>
    public static List<(string Text, double Value)>? Rows(JsonObject read)
    {
        ArgumentNullException.ThrowIfNull(read);
        if (read["equations"] is not JsonArray rows)
            return null;
        var list = new List<(string, double)>();
        foreach (var row in rows)
        {
            if (row is not JsonArray pair || pair.Count != 2 || pair[0] is not JsonValue t || !t.TryGetValue<string>(out var text)
                || Num(pair[1]) is not { } value)
                return null;
            list.Add((text, value));
        }
        return list;
    }

    /// <summary>A global's value in a reading's equation rows, by name; null when it is not there.</summary>
    public static double? ValueOf(JsonObject read, string name)
    {
        foreach (var (text, value) in Rows(read) ?? [])
        {
            if (NameOf(text) == name)
                return value;
        }
        return null;
    }

    private static List<string>? Pairs(JsonObject read, string key, int width)
    {
        if (read[key] is not JsonArray rows)
            return null;
        var list = new List<string>();
        foreach (var row in rows)
        {
            if (row is not JsonArray cells || cells.Count != width)
                return null;
            list.Add(string.Join("\u001f", cells.Take(2).Select(c => c?.ToJsonString() ?? "null")));
        }
        return list;
    }

    /// <summary>What every reading of a finished part must show: every reading read, nothing waiting for a rebuild,
    /// no feature in error, one body with a volume, every sketch of the plan fully defined.</summary>
    public static List<string> SoundPart(JsonObject read, JsonObject errors, BuildPlan plan, string what)
    {
        ArgumentNullException.ThrowIfNull(read);
        ArgumentNullException.ThrowIfNull(errors);
        ArgumentNullException.ThrowIfNull(plan);
        var problems = new List<string>();
        foreach (var (key, said) in errors)
            problems.Add($"{what}: {key} did not read ({said?.ToString()})");
        foreach (var key in Readings.Keys)
        {
            if (!read.ContainsKey(key) && !errors.ContainsKey(key))
                problems.Add($"{what}: {key} is missing");
        }
        if (read.ContainsKey("rebuildStatus") && Int(read["rebuildStatus"]) != 0)
            problems.Add($"{what}: the part waits for a rebuild (NeedsRebuild2 {read["rebuildStatus"]?.ToJsonString()})");
        if (read["featureErrors"] is JsonArray inError && inError.Count > 0)
            problems.Add($"{what}: {inError.Count} feature(s) in error: " + string.Join(", ", inError.Select(e => (e as JsonArray)?[0]?.ToString())));
        if (read.ContainsKey("bodies") && Int(read["bodies"]) != 1)
            problems.Add($"{what}: {read["bodies"]?.ToJsonString()} solid bodies, where one is built");
        if (read.ContainsKey("volumeMm3") && !(Num(read["volumeMm3"]) is { } v && v > 0))
            problems.Add($"{what}: the volume reads {read["volumeMm3"]?.ToJsonString()}, not a positive number");
        var sketches = read["sketches"] as JsonObject;
        foreach (var close in plan.Ops.OfType<CloseSketchOp>())
        {
            var status = sketches is null ? null : Int(sketches[close.Name]);
            if (sketches is not null && status != FullyDefined)
                problems.Add($"{what}: sketch {close.Name} is in state {status?.ToString(CultureInfo.InvariantCulture) ?? "unread"}, not fully defined");
        }
        if (read.ContainsKey("equations") && Rows(read) is null)
            problems.Add($"{what}: the equations did not read in their shape");
        return problems;
    }

    /// <summary>The part straight after the unchanged part.build entry returned, before the edit: sound, every global
    /// the job expects at its value in one of the two trig units (which one is <paramref name="trig"/>), and the edited
    /// global at its starting value.</summary>
    public static List<string> BuiltProblems(JsonObject read, JsonObject errors, GearJob job, EditTarget target, out string trig)
    {
        ArgumentNullException.ThrowIfNull(job);
        ArgumentNullException.ThrowIfNull(target);
        var problems = SoundPart(read, errors, job.Plan, "after the build");
        trig = "";
        var misses = new Dictionary<string, List<string>>(StringComparer.Ordinal);
        foreach (var units in new[] { Findings.Degrees, Findings.Radians })
        {
            var miss = new List<string>();
            foreach (var (name, want) in job.Expect.For(units))
            {
                var got = ValueOf(read, name);
                if (got is null)
                    miss.Add($"\"{name}\" is not in the Equation Manager");
                else if (!Close(got.Value, want, job.Expect.ValueTolerance))
                    miss.Add($"\"{name}\" reads {got.Value.ToString("R", CultureInfo.InvariantCulture)}, the maths gives {want.ToString("R", CultureInfo.InvariantCulture)}");
            }
            misses[units] = miss;
            if (miss.Count == 0 && trig.Length == 0)
                trig = units;
        }
        if (trig.Length == 0)
        {
            problems.Add("after the build: the globals match neither trig unit's expectations (degrees: " +
                     string.Join("; ", misses[Findings.Degrees].Take(3)) + ")");
        }
        var start = ValueOf(read, target.Global);
        if (start is null || !Close(start.Value, double.Parse(target.From, CultureInfo.InvariantCulture), ValueTolerance))
            problems.Add($"after the build: \"{target.Global}\" reads {start?.ToString("R", CultureInfo.InvariantCulture) ?? "nothing"}, not {target.From}");
        return problems;
    }

    /// <summary>The part after the edit and its rebuild, against the part before it: sound; the edited global at its
    /// new value; every other equation's text as it was and the edited one's the text set; the feature tree and the
    /// top-level features unchanged in name and type; the volume changed (so the edit reached the geometry).</summary>
    public static List<string> EditedProblems(JsonObject before, JsonObject after, JsonObject errors, BuildPlan plan,
                                              EditTarget target, bool rebuilt)
    {
        ArgumentNullException.ThrowIfNull(before);
        ArgumentNullException.ThrowIfNull(after);
        ArgumentNullException.ThrowIfNull(target);
        var problems = SoundPart(after, errors, plan, "after the edit");
        if (!rebuilt)
            problems.Add("the edit: ForceRebuild3(false) returned false");
        var value = ValueOf(after, target.Global);
        if (value is null || !Close(value.Value, double.Parse(target.To, CultureInfo.InvariantCulture), ValueTolerance))
            problems.Add($"after the edit: \"{target.Global}\" reads {value?.ToString("R", CultureInfo.InvariantCulture) ?? "nothing"}, not {target.To}");
        var a = Rows(before);
        var b = Rows(after);
        if (a is not null && b is not null)
        {
            if (a.Count != b.Count)
                problems.Add($"after the edit: {b.Count} equations, where there were {a.Count}");
            else
            {
                var wanted = EquationText(target.Global, target.To);
                for (var i = 0; i < a.Count; i++)
                {
                    var edited = NameOf(a[i].Text) == target.Global;
                    if (edited ? !SameIgnoringSpaces(b[i].Text, wanted) : a[i].Text != b[i].Text)
                        problems.Add($"after the edit: equation {i} reads '{b[i].Text}', where '{(edited ? wanted : a[i].Text)}' was expected");
                }
            }
        }
        foreach (var (key, width) in new[] { ("features", 2), ("featureStates", 4) })
        {
            var x = Pairs(before, key, width);
            var y = Pairs(after, key, width);
            if (x is not null && y is not null && !x.SequenceEqual(y))
                problems.Add($"after the edit: the {key} (names and types) are not those before it");
        }
        if (Num(before["volumeMm3"]) is { } v0 && Num(after["volumeMm3"]) is { } v1 &&
            Math.Abs(v1 - v0) / Math.Max(Math.Max(Math.Abs(v0), Math.Abs(v1)), 1e-300) <= VolumeTolerance)
            problems.Add("after the edit: the volume did not change, so the edit did not reach the geometry");
        return problems;
    }
}
