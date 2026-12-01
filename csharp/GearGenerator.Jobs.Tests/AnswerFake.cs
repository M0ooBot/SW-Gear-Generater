using System.Globalization;
using System.Text.Json.Nodes;

namespace GearGenerator.Jobs.Tests;

/// <summary>One call the interpreter made, in the Python protocol's terms (<c>swbuild.SolidWorks</c>): its member's
/// name, its arguments by the Python parameter names, and what came back or what was raised.</summary>
internal sealed record Call(string Name, JsonObject Args)
{
    public JsonNode? Result { get; set; }
    public bool Returned { get; set; }
    public string? RaisedType { get; set; }
    public string? RaisedMessage { get; set; }
}

/// <summary>
/// A SolidWorks for one scenario that answers from the scenario's <c>answers</c> alone (index.json's
/// <c>traceFormat</c>), never from its <c>trace</c>: the fake guard 2 asks for (PLAN-MCP §2.7). It records every call
/// in the Python protocol's names, so the test can hold the record to the trace Python's <c>swbuild.build</c> made.
/// <list type="bullet">
/// <item><see cref="WithDimensionDialogOff"/> is SW-Agent's scope, which Python does inside <c>begin_build</c>: it is
/// recorded as two marks, <c>scope:dimension-dialog-off</c> and <c>scope:end</c>, which the test checks and
/// removes.</item>
/// <item>Everything after <see cref="EndBuild"/> is the read-back (<c>Readings.Take</c>), which Python's build does
/// not make: recorded as <c>read:&lt;member&gt;</c> and answered with what the answers hold, or neutrally.</item>
/// <item>For a <c>part.read</c> (<c>bindDocument</c>), every call is a read: <see cref="UseDocument"/> binds the
/// scenario's document, and a reading named in <c>failingReads</c> raises as SolidWorks would.</item>
/// </list>
/// </summary>
internal sealed class AnswerFake : IGearSolidWorks
{
    public const string ScopeBegin = "scope:dimension-dialog-off";
    public const string ScopeEnd = "scope:end";
    public const string ReadPrefix = "read:";

    private readonly JsonObject _answers;
    private readonly Dictionary<string, string> _notes = new(StringComparer.Ordinal);
    private readonly bool _bindDocument;
    private readonly HashSet<string> _failingReads;
    private readonly string? _revision;
    private int _equations;
    private string _sketch = "";
    private bool _ended;

    /// <param name="answers">The scenario's answers.</param>
    /// <param name="bindDocument">A <c>part.read</c>: the scenario's document is bound, and every call is a read.</param>
    /// <param name="failingReads">Read members (Python names, <c>volume_mm3</c>) that raise.</param>
    /// <param name="revision">The revision to give in place of the answers'.</param>
    public AnswerFake(JsonObject answers, bool bindDocument = false, IEnumerable<string>? failingReads = null,
                      string? revision = null)
    {
        _answers = answers;
        _bindDocument = bindDocument;
        _ended = bindDocument;
        _failingReads = new HashSet<string>(failingReads ?? [], StringComparer.Ordinal);
        _revision = revision;
        foreach (var note in answers["relationNotes"]!.AsArray())
        {
            _notes.Add(NoteKey(note!["sketch"]!.GetValue<string>(), note["kind"]!.GetValue<string>(),
                               note["refs"]!.AsArray().Select(r => r!.GetValue<string>())),
                       note["note"]!.GetValue<string>());
        }
    }

    public List<Call> Calls { get; } = [];

    private static string NoteKey(string sketch, string kind, IEnumerable<string> refs) =>
        string.Join('\u001f', new[] { sketch, kind }.Concat(refs));

    private string Kept(string name) =>
        _answers["renamed"]!.AsObject().TryGetPropertyValue(name, out var kept) ? kept!.GetValue<string>() : name;

    private string KeptDimension(string name) =>
        _answers["renamedDimensions"]!.AsObject().TryGetPropertyValue(name, out var kept)
            ? kept!.GetValue<string>() : name;

    private T Record<T>(string name, JsonObject args, Func<T> answer, Func<T, JsonNode?> json)
    {
        var call = new Call(_ended ? ReadPrefix + name : name, args);
        Calls.Add(call);
        if (!_ended)
        {
            foreach (var rule in _answers["refuse"]!.AsArray())
            {
                if (rule!["call"]!.GetValue<string>() != name)
                {
                    continue;
                }
                var when = rule["when"]!.AsObject();
                if (when.All(p => args.TryGetPropertyValue(p.Key, out var v) && JsonNode.DeepEquals(v, p.Value)))
                {
                    call.RaisedType = rule["raise"]!["type"]!.GetValue<string>();
                    call.RaisedMessage = rule["raise"]!["message"]!.GetValue<string>();
                    if (call.RaisedType != "SolidWorksError")
                    {
                        throw new InvalidOperationException($"The fake raises SolidWorksError only, not {call.RaisedType}.");
                    }
                    throw new SolidWorksRefusalException(call.RaisedMessage);
                }
            }
        }
        if (_ended && _failingReads.Contains(name))
        {
            call.RaisedType = "SolidWorksError";
            call.RaisedMessage = $"The fake would not read {name}.";
            throw new SolidWorksRefusalException(call.RaisedMessage);
        }
        var value = answer();
        call.Result = json(value);
        call.Returned = true;
        return value;
    }

    private void Record(string name, JsonObject args) => Record<object?>(name, args, () => null, _ => null);

    private static JsonArray P2(Point2 p) => [p.X, p.Y];

    private static JsonArray P3(Vec3 v) => [v.X, v.Y, v.Z];

    private static JsonNode? Plane(PlaneRef plane) => plane.IsIndex ? JsonValue.Create(plane.Index!.Value) : plane.Id;

    private static JsonArray Strings(IEnumerable<string> values) => [.. values.Select(v => (JsonNode)v)];

    private static JsonArray KeptPair(KeptWithDimension kept) => [kept.Kept, kept.Dimension];

    // -- the session and the document -------------------------------------------------------------------------------

    public string Revision => _revision ??
        string.Join('.', _answers["revision"]!.AsArray().Select(
            v => v!.GetValue<int>().ToString(CultureInfo.InvariantCulture)));

    public void BeginBuild() => Record("begin_build", []);

    public void EndBuild()
    {
        Record("end_build", []);
        _ended = true;
    }

    private DocumentInfo AnsweredDocument()
    {
        var d = _answers["document"]!;
        return new DocumentInfo(d["title"]!.GetValue<string>(), d["path"]!.GetValue<string>(),
                                d["docType"]!.GetValue<int>());
    }

    private static JsonObject DocumentJson(DocumentInfo d) =>
        new() { ["title"] = d.Title, ["path"] = d.Path, ["docType"] = d.DocType };

    public DocumentInfo NewPart(string template) =>
        Record("new_part", new JsonObject { ["template"] = template }, AnsweredDocument, DocumentJson);

    public DocumentInfo UseDocument() => _bindDocument
        ? Record("use_document", [], AnsweredDocument, DocumentJson)
        : throw new InvalidOperationException("A part build never binds a document.");

    public void SetRebuildSuppressed(bool suppressed) =>
        Record("set_rebuild_suppressed", new JsonObject { ["suppressed"] = suppressed });

    public void WithDimensionDialogOff(Action ops)
    {
        ArgumentNullException.ThrowIfNull(ops);
        Calls.Add(new Call(ScopeBegin, []));
        try
        {
            ops();
        }
        finally
        {
            Calls.Add(new Call(ScopeEnd, []));
        }
    }

    public bool Rebuild() => Record("rebuild", [], () => _answers["rebuild"]!.GetValue<bool>(), v => v);

    public string DetectTrigUnits() =>
        Record("detect_trig_units", [], () => _answers["trig"]!.GetValue<string>(), v => v);

    // -- equations ------------------------------------------------------------------------------------------------

    private int NextEquation()
    {
        if (_answers["equationIndex"]!.GetValue<string>() != "count")
        {
            throw new InvalidOperationException("The fake knows the equationIndex rule \"count\" only.");
        }
        return _equations++;
    }

    public int AddGlobalVariable(string name, string expression) =>
        Record("add_global_variable", new JsonObject { ["name"] = name, ["expression"] = expression },
               NextEquation, v => v);

    public int LinkDimension(string dimension, string expression) =>
        Record("link_dimension", new JsonObject { ["dimension"] = dimension, ["expression"] = expression },
               NextEquation, v => v);

    private Dictionary<string, double> Values()
    {
        var held = _answers["equationValues"];
        if (held is null)
        {
            if (!_ended)
            {
                throw new InvalidOperationException("The scenario says its build never reads the values back.");
            }
            return [];
        }
        return held.AsObject().ToDictionary(p => p.Key, p => p.Value!.GetValue<double>(), StringComparer.Ordinal);
    }

    public IReadOnlyList<EquationRow> Equations() =>
        Record("equations", [], () => (IReadOnlyList<EquationRow>)[.. Values().Select(p => new EquationRow(
            PyText.EquationText(p.Key, p.Value.ToString("R", CultureInfo.InvariantCulture)), p.Value))], _ => null);

    public IReadOnlyDictionary<string, double> EquationValues() =>
        Record("equation_values", [], () => (IReadOnlyDictionary<string, double>)Values(), v =>
        {
            var o = new JsonObject();
            foreach (var (key, value) in v)
            {
                o[key] = value;
            }
            return o;
        });

    // -- reference geometry -------------------------------------------------------------------------------------------

    public string InsertAxis(string handle, string name, PlaneRef first, PlaneRef second) =>
        Record("insert_axis", new JsonObject
        {
            ["handle"] = handle, ["name"] = name, ["planes"] = new JsonArray(Plane(first), Plane(second)),
        }, () => Kept(name), v => v);

    public string LineAxis(string handle, string name, Vec3 point, Vec3 direction, double length) =>
        Record("line_axis", new JsonObject
        {
            ["handle"] = handle, ["name"] = name, ["point"] = P3(point), ["direction"] = P3(direction),
            ["length"] = length,
        }, () => Kept(name), v => v);

    public KeptWithDimension RefPlane(string handle, string name, int plane, double offset, bool flip,
                                      string offsetDim) =>
        Record("ref_plane", new JsonObject
        {
            ["handle"] = handle, ["name"] = name, ["plane"] = plane, ["offset"] = offset, ["flip"] = flip,
            ["offset_dim"] = offsetDim,
        }, () => new KeptWithDimension(Kept(name), KeptDimension(offsetDim)), KeptPair);

    public string RefPlaneNormal(string handle, string name, string line, string point) =>
        Record("ref_plane_normal", new JsonObject
        {
            ["handle"] = handle, ["name"] = name, ["line"] = line, ["point"] = point,
        }, () => Kept(name), v => v);

    // -- sketches -------------------------------------------------------------------------------------------------

    public void OpenSketch(string handle, PlaneRef plane)
    {
        Record("open_sketch", new JsonObject { ["handle"] = handle, ["plane"] = Plane(plane) });
        _sketch = handle;
    }

    public string CloseSketch(string handle, string name) =>
        Record("close_sketch", new JsonObject { ["handle"] = handle, ["name"] = name }, () => Kept(name), v => v);

    public int SketchStatus(string name) => Record("sketch_status", new JsonObject { ["name"] = name }, () =>
    {
        var statuses = _answers["sketchStatus"]!.AsObject();
        return (statuses.TryGetPropertyValue(name, out var s) ? s : statuses["default"])!.GetValue<int>();
    }, v => v);

    public void SketchCircle(string handle, Point2 centre, double radius, bool construction) =>
        Record("sketch_circle", new JsonObject
        {
            ["handle"] = handle, ["centre"] = P2(centre), ["radius"] = radius, ["construction"] = construction,
        });

    public void SketchArc(string handle, Point2 centre, Point2 start, Point2 end, int direction, bool construction) =>
        Record("sketch_arc", new JsonObject
        {
            ["handle"] = handle, ["centre"] = P2(centre), ["start"] = P2(start), ["end"] = P2(end),
            ["direction"] = direction, ["construction"] = construction,
        });

    public void SketchLine(string handle, Point2 start, Point2 end, bool construction) =>
        Record("sketch_line", new JsonObject
        {
            ["handle"] = handle, ["start"] = P2(start), ["end"] = P2(end), ["construction"] = construction,
        });

    public void SketchPoint(string handle, Point2 at) =>
        Record("sketch_point", new JsonObject { ["handle"] = handle, ["at"] = P2(at) });

    public void SketchEquationCurve(string handle, string x, string y, string t1, string t2, Point2 start,
                                    Point2 end) =>
        Record("sketch_equation_curve", new JsonObject
        {
            ["handle"] = handle, ["x"] = x, ["y"] = y, ["t1"] = t1, ["t2"] = t2, ["start"] = P2(start),
            ["end"] = P2(end),
        });

    public string AddRelation(string kind, IReadOnlyList<string> refs) =>
        Record("add_relation", new JsonObject { ["kind"] = kind, ["refs"] = Strings(refs) },
               () => _notes.TryGetValue(NoteKey(_sketch, kind, refs), out var note) ? note : "", v => v);

    public string Dimension(string name, IReadOnlyList<string> refs, Point2 at) =>
        Record("dimension", new JsonObject { ["name"] = name, ["refs"] = Strings(refs), ["at"] = P2(at) },
               () => Kept(name), v => v);

    // -- features -------------------------------------------------------------------------------------------------

    public KeptWithDimension Extrude(string handle, string sketch, string name, double depth, string depthDim) =>
        Record("extrude", new JsonObject
        {
            ["handle"] = handle, ["sketch"] = sketch, ["name"] = name, ["depth"] = depth, ["depth_dim"] = depthDim,
        }, () => new KeptWithDimension(Kept(name), KeptDimension(depthDim)), KeptPair);

    public string CutExtrude(string handle, string sketch, string name) =>
        Record("cut_extrude", new JsonObject { ["handle"] = handle, ["sketch"] = sketch, ["name"] = name },
               () => Kept(name), v => v);

    public KeptWithDimension CircularPattern(string handle, string name, string axis, string feature, int count,
                                             string countDim) =>
        Record("circular_pattern", new JsonObject
        {
            ["handle"] = handle, ["name"] = name, ["axis"] = axis, ["feature"] = feature, ["count"] = count,
            ["count_dim"] = countDim,
        }, () => new KeptWithDimension(Kept(name), KeptDimension(countDim)), KeptPair);

    public KeptWithDimension SweepCut(string handle, string profile, string path, string name, double twist,
                                      bool reverse, string twistDim) =>
        Record("sweep_cut", new JsonObject
        {
            ["handle"] = handle, ["profile"] = profile, ["path"] = path, ["name"] = name, ["twist"] = twist,
            ["reverse"] = reverse, ["twist_dim"] = twistDim,
        }, () => new KeptWithDimension(Kept(name), KeptDimension(twistDim)), KeptPair);

    public string MirrorBody(string handle, string name, string plane) =>
        Record("mirror_body", new JsonObject { ["handle"] = handle, ["name"] = name, ["plane"] = plane },
               () => Kept(name), v => v);

    public string Revolve(string handle, string sketch, string name, string axis) =>
        Record("revolve", new JsonObject
        {
            ["handle"] = handle, ["sketch"] = sketch, ["name"] = name, ["axis"] = axis,
        }, () => Kept(name), v => v);

    public string LoftCut(string handle, string name, IReadOnlyList<string> profiles) =>
        Record("loft_cut", new JsonObject { ["handle"] = handle, ["name"] = name, ["profiles"] = Strings(profiles) },
               () => Kept(name), v => v);

    public void SetCustomProperty(string name, string value) =>
        Record("set_custom_property", new JsonObject { ["name"] = name, ["value"] = value });

    // -- the read-back: not in Python's build, answered neutrally -------------------------------------------------------

    public IReadOnlyList<FeatureInfo> Features() => Record("features", [], () => (IReadOnlyList<FeatureInfo>)[], _ => null);

    public IReadOnlyList<FeatureState> FeatureStates() =>
        Record("feature_states", [], () => (IReadOnlyList<FeatureState>)[], _ => null);

    public int SolidBodyCount() => Record("solid_body_count", [], () => 1, v => v);

    public double VolumeMm3() => Record("volume_mm3", [], () => 1.0, v => v);

    public int NeedsRebuild() => Record("needs_rebuild", [], () => 0, v => v);

    public bool HasUnsavedChanges() => Record("has_unsaved_changes", [], () => true, v => v);
}
