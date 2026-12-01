using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace GearGenerator.Jobs;

/// <summary>
/// The job's text read strictly into a <see cref="GearJob"/>: a port of <c>jobs/serialise.py</c>'s <c>loads</c> and
/// <c>job_from_data</c> (and the <c>job_for_plan</c> they call), widened from M0's one spur to M1's every part op and
/// to <c>part.read</c>. Strict both ways, as Python is: UTF-8 text of at most <see cref="Findings.MaxJobBytes"/>, no
/// byte-order mark; no NaN or infinity; no duplicate, missing or unknown key; an <c>int</c> field never takes a
/// <c>bool</c> or a number with a fraction or an exponent, a <c>float</c> field takes an integer. Every refusal is a
/// <see cref="JobRefusedException"/> with a sentence, before anything reaches SolidWorks.
/// </summary>
public static partial class JobReader
{
    public static readonly IReadOnlyList<string> JobKeys =
        ["schema", "job", "requestKey", "library", "plan", "expect", "senses", "frames", "locators"];

    public static readonly IReadOnlyList<string> PlanKeys = ["kind", "recipe", "ops"];

    public static readonly IReadOnlyList<string> ExpectKeys = ["globals", "valueTolerance"];

    public const string OpKey = "op";

    [GeneratedRegex("^[A-Za-z0-9._-]{1,128}\\z", RegexOptions.CultureInvariant)]
    private static partial Regex RequestKeyPattern();

    [GeneratedRegex("^-?(0|[1-9][0-9]*)\\z", RegexOptions.CultureInvariant)]
    private static partial Regex IntegerPattern();

    /// <summary><c>serialise.loads</c> for M1: the job in <paramref name="text"/>.</summary>
    /// <exception cref="JobRefusedException">Anything that is not a sound part job in strict JSON.</exception>
    public static GearJob Read(string text)
    {
        ArgumentNullException.ThrowIfNull(text);
        if (text.StartsWith('﻿'))
        {
            throw Refuse("The job starts with a byte-order mark, which strict JSON does not.");
        }
        int size;
        try
        {
            size = new UTF8Encoding(false, true).GetByteCount(text);
        }
        catch (EncoderFallbackException exc)
        {
            throw Refuse($"The job is not UTF-8: {exc.Message}");
        }
        if (size > Findings.MaxJobBytes)
        {
            throw Refuse($"The job is {size} bytes as UTF-8, over the {Findings.MaxJobBytes} a job may be.");
        }
        JsonDocument document;
        try
        {
            document = JsonDocument.Parse(text, new JsonDocumentOptions
            {
                AllowTrailingCommas = false,
                CommentHandling = JsonCommentHandling.Disallow,
                MaxDepth = 64,
            });
        }
        catch (JsonException exc)
        {
            throw Refuse($"The job is not JSON: {exc.Message}");
        }
        using (document)
        {
            NoDuplicates(document.RootElement);
            return FromData(document.RootElement);
        }
    }

    /// <summary><c>serialise.job_from_data</c>, then <c>model.job_for_plan</c>'s refusals for a part job.</summary>
    public static GearJob FromData(JsonElement data)
    {
        ExactKeys(data, JobKeys, "The job");
        var schemaElement = Property(data, "schema");
        if (schemaElement.ValueKind != JsonValueKind.Number || !IntegerPattern().IsMatch(schemaElement.GetRawText())
            || schemaElement.GetRawText() != Findings.Schema.ToString(CultureInfo.InvariantCulture))
        {
            throw Refuse($"The job is schema {PyRepr(schemaElement)}; this reads schema {Findings.Schema}.");
        }
        var library = Property(data, "library");
        ExactKeys(library, ["name", "minVersion"], "library");
        var libraryName = Text(Property(library, "name"), "library.name");
        var minimum = Text(Property(library, "minVersion"), "library.minVersion");
        if (libraryName != Findings.LibraryName)
        {
            throw Refuse($"This job requires library '{libraryName}'. This worker serves '{Findings.LibraryName}'.");
        }
        if (!Version.TryParse(minimum, out var version) || version.Build < 0 || version.Revision >= 0
            || version.ToString() != minimum || version > Version.Parse(Findings.LibraryVersion))
        {
            throw Refuse($"This job requires library version '{minimum}'. The installed version is {Findings.LibraryVersion}.");
        }

        var job = Property(data, "job");
        var jobKind = job.ValueKind == JsonValueKind.String ? Text(job, "job") : null;
        if (jobKind is null || (jobKind != Findings.JobPartBuild && jobKind != Findings.JobPartRead))
        {
            var later = jobKind is not null && Findings.LaterJobs.Contains(jobKind)
                ? " It comes with M2 (PLAN-MCP §5)." : "";
            throw Refuse($"The job is {PyRepr(job)}; this library serves {PyText.Repr(Findings.JobPartBuild)} and " +
                         $"{PyText.Repr(Findings.JobPartRead)} only.{later}");
        }
        foreach (var (key, kind) in new[] { ("senses", JsonValueKind.Object), ("frames", JsonValueKind.Object),
                                            ("locators", JsonValueKind.Array) })
        {
            var value = Property(data, key);
            var empty = value.ValueKind == kind &&
                        (kind == JsonValueKind.Object ? !value.EnumerateObject().Any() : value.GetArrayLength() == 0);
            if (!empty)
            {
                throw Refuse($"A part job's {key} is {(kind == JsonValueKind.Object ? "{}" : "[]")}; this one's is " +
                             $"{PyRepr(value)}.");
            }
        }
        var requestKey = CheckRequestKey(Property(data, "requestKey"));
        var plan = PlanFromData(Property(data, "plan"));

        var expect = Property(data, "expect");
        ExactKeys(expect, ExpectKeys, "expect");
        var globals = Property(expect, "globals");
        ExactKeys(globals, ["degrees", "radians"], "expect.globals");
        var degrees = Numbers(Property(globals, "degrees"), "expect.globals.degrees");
        var radians = Numbers(Property(globals, "radians"), "expect.globals.radians");
        var tolerance = Number(Property(expect, "valueTolerance"), "expect.valueTolerance");
        if (tolerance <= 0.0)
        {
            throw Refuse($"expect.valueTolerance is {PyText.Repr(tolerance)}, not above 0.");
        }
        if (tolerance > Findings.ValueTolerance)
        {
            throw Refuse($"expect.valueTolerance is {PyText.Repr(tolerance)}, looser than the " +
                         $"{PyText.Repr(Findings.ValueTolerance)} a global read back is held to " +
                         "(swbuild.VALUE_TOLERANCE).");
        }

        var problems = PlanCheck.PartJobRefusals(plan);
        if (problems.Count > 0)
        {
            throw Refuse("No job is made: " + string.Join(" ", problems.Distinct()));
        }
        var names = plan.Globals().Select(g => g.Name).ToList();
        foreach (var (trig, values) in new[] { ("degrees", degrees), ("radians", radians) })
        {
            if (!values.Select(p => p.Key).SequenceEqual(names, StringComparer.Ordinal))
            {
                throw Refuse($"expect.globals.{trig} names {PyList(values.Select(p => p.Key))}, not the plan's " +
                             $"globals {PyList(names)} in order.");
            }
        }
        return new GearJob(jobKind, requestKey, plan, new Expect(degrees, radians, tolerance));
    }

    /// <summary><c>model.check_request_key</c>.</summary>
    public static string CheckRequestKey(JsonElement value)
    {
        if (value.ValueKind != JsonValueKind.String || !RequestKeyPattern().IsMatch(Text(value, "requestKey")))
        {
            throw Refuse("A requestKey is 1 to 128 ASCII letters, digits, '-', '_' and '.'; " +
                         $"{PyRepr(value)} is not.");
        }
        return Text(value, "requestKey");
    }

    // -- the plan ---------------------------------------------------------------------------------------------------

    /// <summary><c>serialise.plan_from_data</c>.</summary>
    public static BuildPlan PlanFromData(JsonElement data)
    {
        ExactKeys(data, PlanKeys, "The plan");
        var ops = Property(data, "ops");
        if (ops.ValueKind != JsonValueKind.Array)
        {
            throw Refuse($"plan.ops is {TypeWord(ops)}, not an array.");
        }
        return new BuildPlan(Text(Property(data, "kind"), "plan.kind"), Text(Property(data, "recipe"), "plan.recipe"),
                             ops.EnumerateArray().Select(OpFromData).ToList());
    }

    /// <summary><c>serialise.op_from_data</c>: the typed op <paramref name="data"/> describes.</summary>
    public static Op OpFromData(JsonElement data)
    {
        if (data.ValueKind != JsonValueKind.Object)
        {
            throw Refuse($"A step is {PyRepr(data)}, not an object.");
        }
        var nameElement = data.TryGetProperty(OpKey, out var n) ? n : default;
        var name = nameElement.ValueKind == JsonValueKind.String ? Text(nameElement, "op") : null;
        if (name is null || !OpCatalogue.Fields.TryGetValue(name, out var spec))
        {
            throw Refuse($"A step names the op {(nameElement.ValueKind == JsonValueKind.Undefined ? "None" : PyRepr(nameElement))}, " +
                         "which is not one.");
        }
        var fields = spec.Length == 0 ? [] : spec.Split(',').Select(f => f.Split(':')).ToArray();
        ExactKeys(data, [OpKey, .. fields.Select(f => f[0])], $"The {name} step");
        var f = new OpFields(data, name);
        return name switch
        {
            "NewPart" => new NewPartOp(f.S("template")),
            "NewAssembly" => new NewAssemblyOp(f.S("template")),
            "AddGlobal" => new AddGlobalOp(f.S("name"), f.S("expression"), f.S("radian_expression")),
            "LinkDimension" => new LinkDimensionOp(f.S("dimension"), f.S("expression"), f.S("radian_expression")),
            "Axis" => AxisFrom(f),
            "LineAxis" => new LineAxisOp(f.S("id"), f.S("name"), f.P3("point"), f.P3("direction"), f.N("length")),
            "OpenSketch" => new OpenSketchOp(f.S("id"), f.Plane("plane")),
            "Circle" => new CircleOp(f.S("id"), f.P2("centre"), f.N("radius"), f.B("construction")),
            "Arc" => new ArcOp(f.S("id"), f.P2("centre"), f.P2("start"), f.P2("end"), f.I("direction"),
                               f.B("construction")),
            "Line" => new LineOp(f.S("id"), f.P2("start"), f.P2("end"), f.B("construction")),
            "Point" => new PointOp(f.S("id"), f.P2("at")),
            "EquationCurve" => new EquationCurveOp(f.S("id"), f.S("x"), f.S("y"), f.S("t1"), f.S("t2"), f.P2("start"),
                                                   f.P2("end")),
            "Relation" => new RelationOp(f.S("kind"), f.Sa("refs")),
            "Dimension" => new DimensionOp(f.S("name"), f.Sa("refs"), f.P2("at"), f.N("value"), f.S("unit")),
            "CloseSketch" => new CloseSketchOp(f.S("id"), f.S("name")),
            "Extrude" => new ExtrudeOp(f.S("id"), f.S("sketch"), f.S("name"), f.N("depth"), f.S("depth_dim")),
            "Cut" => new CutOp(f.S("id"), f.S("sketch"), f.S("name")),
            "CircularPattern" => new CircularPatternOp(f.S("id"), f.S("name"), f.S("axis"), f.S("feature"),
                                                       f.I("count"), f.S("count_dim")),
            "RefPlane" => new RefPlaneOp(f.S("id"), f.S("name"), f.I("plane"), f.N("offset"), f.B("flip"),
                                         f.S("offset_dim")),
            "SweepCut" => new SweepCutOp(f.S("id"), f.S("profile"), f.S("path"), f.S("name"), f.N("twist"),
                                         f.B("reverse"), f.S("twist_dim")),
            "MirrorBody" => new MirrorBodyOp(f.S("id"), f.S("name"), f.S("plane")),
            "RefPlaneNormal" => new RefPlaneNormalOp(f.S("id"), f.S("name"), f.S("line"), f.S("point")),
            "Revolve" => new RevolveOp(f.S("id"), f.S("sketch"), f.S("name"), f.S("axis")),
            "LoftCut" => new LoftCutOp(f.S("id"), f.S("name"), f.Sa("profiles")),
            "CustomProperty" => new CustomPropertyOp(f.S("name"), f.S("value")),
            "ManualStep" => new ManualStepOp(f.S("cause"), f.S("text")),
            "Rebuild" => new RebuildOp(),
            "SaveAs" => new SaveAsOp(f.S("path")),
            "AddComponent" => new AddComponentOp(f.S("id"), f.S("path"), f.P3("at")),
            "Fix" => new FixOp(f.S("component")),
            "Unfix" => new UnfixOp(f.S("component")),
            "Place" => new PlaceOp(f.S("component"), f.Na("rotation"), f.P3("at")),
            "Mate" => MateFrom(f),
            _ => throw new InvalidOperationException($"The op {name} is in the catalogue but has no reader; that is a fault in Gear Generator."),
        };
    }

    private static AxisOp AxisFrom(OpFields f)
    {
        var planes = f.Planes("planes");
        return new AxisOp(f.S("id"), f.S("name"), planes[0], planes[1]);
    }

    private static MateOp MateFrom(OpFields f)
    {
        var ratio = f.N2("ratio");
        return new MateOp(f.S("id"), f.S("kind"), f.S("a"), f.S("b"), f.N("value"), f.S("name"), ratio[0], ratio[1],
                          f.B("flip"));
    }

    /// <summary>One op's fields, each decoded as <c>serialise._decode</c> decodes its type hint, and named in its
    /// refusal as <c>"{Op}.{field}"</c>.</summary>
    private sealed class OpFields(JsonElement data, string op)
    {
        private JsonElement this[string field] => data.GetProperty(field);

        private string Where(string field) => $"{op}.{field}";

        public string S(string field) => Text(this[field], Where(field));

        public double N(string field) => Number(this[field], Where(field));

        public int I(string field) => Whole(this[field], Where(field));

        public bool B(string field)
        {
            var value = this[field];
            return value.ValueKind switch
            {
                JsonValueKind.True => true,
                JsonValueKind.False => false,
                _ => throw Refuse($"{Where(field)} is {PyRepr(value)}, not true or false."),
            };
        }

        public Point2 P2(string field)
        {
            var items = Items(this[field], Where(field), 2);
            return new Point2(Number(items[0], $"{Where(field)}[0]"), Number(items[1], $"{Where(field)}[1]"));
        }

        public Vec3 P3(string field)
        {
            var items = Items(this[field], Where(field), 3);
            return new Vec3(Number(items[0], $"{Where(field)}[0]"), Number(items[1], $"{Where(field)}[1]"),
                            Number(items[2], $"{Where(field)}[2]"));
        }

        public double[] N2(string field)
        {
            var items = Items(this[field], Where(field), 2);
            return [Number(items[0], $"{Where(field)}[0]"), Number(items[1], $"{Where(field)}[1]")];
        }

        public List<string> Sa(string field) =>
            Items(this[field], Where(field), -1).Select((v, i) => Text(v, $"{Where(field)}[{i}]")).ToList();

        public List<double> Na(string field) =>
            Items(this[field], Where(field), -1).Select((v, i) => Number(v, $"{Where(field)}[{i}]")).ToList();

        public PlaneRef Plane(string field) => PlaneFrom(this[field], Where(field));

        public PlaneRef[] Planes(string field)
        {
            var items = Items(this[field], Where(field), 2);
            return [PlaneFrom(items[0], $"{Where(field)}[0]"), PlaneFrom(items[1], $"{Where(field)}[1]")];
        }

        /// <summary><c>Union[int, str]</c>: the int arm first, then the text arm.</summary>
        private static PlaneRef PlaneFrom(JsonElement value, string where)
        {
            if (value.ValueKind == JsonValueKind.Number && IntegerPattern().IsMatch(value.GetRawText())
                && value.TryGetInt32(out var index))
            {
                return PlaneRef.Nth(index);
            }
            if (value.ValueKind == JsonValueKind.String)
            {
                return PlaneRef.Named(Text(value, where));
            }
            throw Refuse($"{where} is {PyRepr(value)}, which is none of int or str.");
        }
    }

    // -- values ---------------------------------------------------------------------------------------------------

    private static JsonElement[] Items(JsonElement value, string where, int count)
    {
        if (value.ValueKind != JsonValueKind.Array)
        {
            throw Refuse($"{where} is {PyRepr(value)}, not an array.");
        }
        var items = value.EnumerateArray().ToArray();
        if (count >= 0 && items.Length != count)
        {
            throw Refuse($"{where} has {items.Length} items where {count} belong.");
        }
        return items;
    }

    private static string Text(JsonElement value, string where)
    {
        if (value.ValueKind != JsonValueKind.String)
        {
            throw Refuse($"{where} is {PyRepr(value)}, not text.");
        }
        string text;
        try
        {
            text = value.GetString() ?? "";
        }
        catch (InvalidOperationException exc)
        {
            throw Refuse($"{where} is not text UTF-8 can hold: {exc.Message}");
        }
        for (var i = 0; i < text.Length; i++)
        {
            if (char.IsHighSurrogate(text[i]) && i + 1 < text.Length && char.IsLowSurrogate(text[i + 1]))
            {
                i++;
            }
            else if (char.IsSurrogate(text[i]))
            {
                throw Refuse($"{where} is not text UTF-8 can hold: it holds a lone surrogate.");
            }
        }
        return text;
    }

    private static double Number(JsonElement value, string where)
    {
        if (value.ValueKind == JsonValueKind.Number &&
            double.TryParse(value.GetRawText(), NumberStyles.Float, CultureInfo.InvariantCulture, out var number) &&
            double.IsFinite(number))
        {
            return number;
        }
        throw Refuse($"{where} is {PyRepr(value)}, not a finite number.");
    }

    private static int Whole(JsonElement value, string where)
    {
        if (value.ValueKind == JsonValueKind.Number && IntegerPattern().IsMatch(value.GetRawText()))
        {
            if (value.TryGetInt32(out var whole))
            {
                return whole;
            }
            throw Refuse($"{where} is {value.GetRawText()}, a whole number too large for a job.");
        }
        throw Refuse($"{where} is {PyRepr(value)}, not a whole number.");
    }

    private static List<KeyValuePair<string, double>> Numbers(JsonElement values, string where)
    {
        if (values.ValueKind != JsonValueKind.Object)
        {
            throw Refuse($"{where} is {TypeWord(values)}, not an object.");
        }
        var seen = new HashSet<string>(StringComparer.Ordinal);
        var numbers = new List<KeyValuePair<string, double>>();
        foreach (var p in values.EnumerateObject())
        {
            if (!seen.Add(p.Name))
            {
                throw Refuse($"The key {PyText.Repr(p.Name)} appears twice in one object.");
            }
            numbers.Add(new KeyValuePair<string, double>(p.Name, Number(p.Value, $"{where}[{PyText.Repr(p.Name)}]")));
        }
        return numbers;
    }

    /// <summary><c>serialise.loads</c>' <c>object_pairs_hook</c>: no object anywhere in the job names a key twice.
    /// Python's hook sees an object when it closes, so an inner object is checked before the one holding it, and the
    /// first key repeated in that object is the one named.</summary>
    private static void NoDuplicates(JsonElement value)
    {
        switch (value.ValueKind)
        {
            case JsonValueKind.Object:
            {
                var seen = new HashSet<string>(StringComparer.Ordinal);
                string? twice = null;
                foreach (var property in value.EnumerateObject())
                {
                    NoDuplicates(property.Value);
                    if (!seen.Add(property.Name) && twice is null)
                    {
                        twice = property.Name;
                    }
                }
                if (twice is not null)
                {
                    throw Refuse($"The key {PyText.Repr(twice)} appears twice in one object.");
                }
                break;
            }
            case JsonValueKind.Array:
                foreach (var item in value.EnumerateArray())
                {
                    NoDuplicates(item);
                }
                break;
        }
    }

    private static JsonElement Property(JsonElement data, string key) => data.GetProperty(key);

    /// <summary><c>serialise._exact_keys</c>, and the JSON hook's refusal of a key that appears twice.</summary>
    private static void ExactKeys(JsonElement data, IReadOnlyList<string> keys, string what)
    {
        if (data.ValueKind != JsonValueKind.Object)
        {
            throw Refuse($"{what} is {TypeWord(data)}, not an object.");
        }
        var seen = new HashSet<string>(StringComparer.Ordinal);
        var have = new List<string>();
        foreach (var property in data.EnumerateObject())
        {
            if (!seen.Add(property.Name))
            {
                throw Refuse($"The key {PyText.Repr(property.Name)} appears twice in one object.");
            }
            have.Add(property.Name);
        }
        var missing = keys.Where(k => !seen.Contains(k)).ToList();
        var unknown = have.Where(k => !keys.Contains(k)).ToList();
        if (missing.Count > 0 || unknown.Count > 0)
        {
            var parts = new List<string>();
            if (missing.Count > 0)
            {
                parts.Add("has no " + string.Join(", ", missing));
            }
            if (unknown.Count > 0)
            {
                parts.Add("has unknown " + string.Join(", ", unknown.Select(PyText.Repr)));
            }
            throw Refuse($"{what} {string.Join(" and ", parts)}.");
        }
    }

    // -- Python's words for JSON values -------------------------------------------------------------------------------

    /// <summary><c>type(value).__name__</c> of what Python's json would have made.</summary>
    private static string TypeWord(JsonElement value) => value.ValueKind switch
    {
        JsonValueKind.Object => "dict",
        JsonValueKind.Array => "list",
        JsonValueKind.String => "str",
        JsonValueKind.Number => IntegerPattern().IsMatch(value.GetRawText()) ? "int" : "float",
        JsonValueKind.True or JsonValueKind.False => "bool",
        _ => "NoneType",
    };

    /// <summary><c>repr()</c> of what Python's json would have made of <paramref name="value"/>.</summary>
    public static string PyRepr(JsonElement value) => value.ValueKind switch
    {
        JsonValueKind.String => PyText.Repr(SafeString(value)),
        JsonValueKind.Number => IntegerPattern().IsMatch(value.GetRawText())
            ? System.Numerics.BigInteger.Parse(value.GetRawText(), CultureInfo.InvariantCulture).ToString(CultureInfo.InvariantCulture)
            : double.TryParse(value.GetRawText(), NumberStyles.Float, CultureInfo.InvariantCulture, out var d)
                ? PyText.Repr(d) : value.GetRawText(),
        JsonValueKind.True => "True",
        JsonValueKind.False => "False",
        JsonValueKind.Null => "None",
        JsonValueKind.Array => "[" + string.Join(", ", value.EnumerateArray().Select(PyRepr)) + "]",
        JsonValueKind.Object => "{" + string.Join(", ", value.EnumerateObject()
            .Select(p => PyText.Repr(p.Name) + ": " + PyRepr(p.Value))) + "}",
        _ => "None",
    };

    private static string SafeString(JsonElement value)
    {
        try
        {
            return value.GetString() ?? "";
        }
        catch (InvalidOperationException)
        {
            return value.GetRawText();
        }
    }

    private static string PyList(IEnumerable<string> items) => "[" + string.Join(", ", items.Select(PyText.Repr)) + "]";

    private static JobRefusedException Refuse(string sentence) => new(sentence);
}
