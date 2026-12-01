// Runs the joined M0 spur snippet offline, as SW-Agent's worker runs it, against a fake SolidWorks: no SolidWorks, no
// SW-Agent service. join_spur.py --run-fake builds this file as a console program in a scratch folder.
//
//   FakeRun <worker folder> <snippet> <job.json> <out.json> [--fail-at MEMBER[#N]]
//
// What is SW-Agent's own, loaded from the worker folder: the compile (QueryEmitter.Emit, Script contract), the
// ScriptContext and ScriptParams, the Kit runtime of the isolated part creation route (AgentWriteAct.Runtime, with its
// Preference and CreatedPartBatch hooks set here to record what the snippet asked for), KitRuntime.Install around the
// run, and QueryResultWalker.CaptureScriptResult for SetResult. What is fake: SolidWorks. Every interop object the
// snippet touches is a DispatchProxy over the interop interface, answering from a small model of a part (a feature
// tree, an equation list, sketches with shared points, dimensions, a selection count), as tests/test_swbuild.py's
// FakeSolidWorks answers swbuild. A member the model does not know throws, so a call the port makes that the model
// was not written for shows as a failed step, never as a silent success. --fail-at makes the named member (its Nth
// call) throw a COMException, to see a failure reported as the Python build reports it.

using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.Loader;
using System.Text.Json;
using System.Text.Json.Nodes;
using SolidWorks.Interop.sldworks;

var worker = args[0];
AssemblyLoadContext.Default.Resolving += (context, name) =>
{
    var candidate = Path.Combine(worker, name.Name + ".dll");
    return File.Exists(candidate) ? context.LoadFromAssemblyPath(candidate) : null;
};
return Harness.Run(args);

public interface IFakePart : ModelDoc2, PartDoc { }
public interface IFakeLine : SketchSegment, SketchLine { }
public interface IFakeArc : SketchSegment, SketchArc { }
public interface IFakeSpline : SketchSegment, SketchSpline { }

public class Fake : DispatchProxy
{
    public Func<string, object[], object> Handler;
    public string Kind = "";
    protected override object Invoke(MethodInfo method, object[] args) => Handler(method.Name, args ?? Array.Empty<object>());

    public static T Make<T>(string kind, Func<string, object[], object> handler)
    {
        var proxy = Create<T, Fake>();
        var fake = (Fake)(object)proxy;
        fake.Handler = handler;
        fake.Kind = kind;
        return proxy;
    }

    public static object MakeOf(Type type, Func<string, object[], object> handler)
    {
        var proxy = Create(type, typeof(Fake));
        ((Fake)proxy).Handler = handler;
        return proxy;
    }
}

public sealed class FPoint
{
    public double X, Y;
    public SketchPoint Proxy;
}

public sealed class FDim
{
    public string Name;
    public double Value;
    public Dimension Proxy;
}

public sealed class FSketch
{
    public List<FPoint> Points = new();
    public List<FDim> Dims = new();
    public Sketch Proxy;
}

public sealed class FFeature
{
    public string Name, Type;
    public List<FFeature> Subs = new();
    public FSketch Sketch;
    public List<FDim> Dims = new();
    public Feature Proxy;
    public FFeature Parent;
}

public static class Harness
{
    static readonly List<FFeature> Tree = new();
    static readonly List<string> Equations = new();
    static readonly Dictionary<string, double> Expected = new();
    static readonly Dictionary<string, string> Properties = new();
    static readonly List<string> Calls = new();
    static readonly Dictionary<string, int> Seen = new();
    static readonly Dictionary<string, int> Counters = new();
    static readonly List<JsonObject> CurveOps = new();
    static FSketch Open;
    static int Selected;
    static readonly List<FFeature> SelectedFeatures = new();
    static IFakePart Doc;
    static ISldWorks App;
    static string FailAt = "";
    static int FailAtCount = 1;
    static bool CommandInProgress;
    static bool DimDialog = true;            // the user's swInputDimValOnCreate, on as a user's SolidWorks has it
    static readonly List<string> KitEvents = new();
    static readonly List<string> Logs = new();

    static string Next(string stem) => stem + (Counters[stem] = Counters.GetValueOrDefault(stem) + 1);

    static object Answer(string where, string member, Func<object> answer)
    {
        Calls.Add(where + "." + member);
        var n = Seen[member] = Seen.GetValueOrDefault(member) + 1;
        if (FailAt == member && n == FailAtCount)
            throw new COMException($"The fake was told to fail {member} (call {n}).", unchecked((int)0x80004005));
        return answer();
    }

    static object Unknown(string where, string member) =>
        throw new NotImplementedException($"The fake {where} does not model {member}.");

    static FFeature AddFeature(string name, string type, FSketch sketch = null)
    {
        var f = new FFeature { Name = name, Type = type, Sketch = sketch };
        f.Proxy = Fake.Make<Feature>("feature", (m, a) => FeatureMember(f, m, a));
        Tree.Add(f);
        return f;
    }

    static object FeatureMember(FFeature f, string m, object[] a) => Answer("Feature", m, () =>
    {
        switch (m)
        {
            case "get_Name": return f.Name;
            case "set_Name": f.Name = (string)a[0]; return null;
            case "GetTypeName2": return f.Type;
            case "GetNextFeature":
                var i = Tree.IndexOf(f);
                return i >= 0 && i + 1 < Tree.Count ? Tree[i + 1].Proxy : null;
            case "GetFirstSubFeature": return f.Subs.Count > 0 ? f.Subs[0].Proxy : null;
            case "GetNextSubFeature":
                if (f.Parent == null) return null;
                var j = f.Parent.Subs.IndexOf(f);
                return j + 1 < f.Parent.Subs.Count ? f.Parent.Subs[j + 1].Proxy : null;
            case "Select2": Selected++; SelectedFeatures.Add(f); return true;
            case "GetSpecificFeature2": return f.Sketch?.Proxy;
            case "GetFirstDisplayDimension": return f.Dims.Count > 0 ? Display(f.Dims[0]) : null;
            case "GetNextDisplayDimension":
                var current = ((Fake)a[0]).Kind;
                var k = f.Dims.FindIndex(d => current == "display#" + d.GetHashCode());
                return k >= 0 && k + 1 < f.Dims.Count ? Display(f.Dims[k + 1]) : null;
            case "GetErrorCode2": a[0] = false; return 0;
        }
        return Unknown("Feature", m);
    });

    static DisplayDimension Display(FDim d) => Fake.Make<DisplayDimension>("display#" + d.GetHashCode(), (m, a) => Answer("DisplayDimension", m, () =>
        m == "GetDimension2" ? DimensionOf(d) : Unknown("DisplayDimension", m)));

    static Dimension DimensionOf(FDim d) => d.Proxy ??= Fake.Make<Dimension>("dimension", (m, a) => Answer("Dimension", m, () =>
    {
        switch (m)
        {
            case "get_Name": return d.Name;
            case "set_Name": d.Name = (string)a[0]; return null;
            case "get_SystemValue": return d.Value;
        }
        return Unknown("Dimension", m);
    }));

    static FPoint PointAt(double x, double y)
    {
        foreach (var p in Open.Points)
            if (Math.Abs(p.X - x) < 1e-12 && Math.Abs(p.Y - y) < 1e-12)
                return p;
        var made = new FPoint { X = x, Y = y };
        made.Proxy = Fake.Make<SketchPoint>("point", (m, a) => Answer("SketchPoint", m, () =>
        {
            switch (m)
            {
                case "get_X": return made.X;
                case "get_Y": return made.Y;
                case "Select4": Selected++; return true;
            }
            return Unknown("SketchPoint", m);
        }));
        Open.Points.Add(made);
        return made;
    }

    static FSketch NewSketch()
    {
        var s = new FSketch();
        s.Proxy = Fake.Make<Sketch>("sketch", (m, a) => Answer("Sketch", m, () =>
        {
            switch (m)
            {
                case "GetSketchPoints2": return s.Points.Select(p => (object)p.Proxy).ToArray();
                case "GetConstrainedStatus": return 3;
                case "get_ModelToSketchTransform": return Transform();
            }
            return Unknown("Sketch", m);
        }));
        return s;
    }

    static MathTransform Transform() => Fake.Make<MathTransform>("transform", (m, a) => Answer("MathTransform", m, () =>
        m == "Inverse" ? Transform()
        : m == "get_ArrayData" ? new double[] { 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0 }
        : Unknown("MathTransform", m)));

    static object Segment(string kind, FPoint start, FPoint end, FPoint centre, string name)
    {
        var type = kind == "line" ? typeof(IFakeLine) : kind == "spline" ? typeof(IFakeSpline) : typeof(IFakeArc);
        return Fake.MakeOf(type, (m, a) => Answer("SketchSegment", m, () =>
        {
            switch (m)
            {
                case "GetName": return name;
                case "Select4": Selected++; return true;
                case "set_ConstructionGeometry": return null;
                case "GetStartPoint2": return start.Proxy;
                case "GetEndPoint2": return end.Proxy;
                case "GetCenterPoint2": return centre.Proxy;
                case "GetPoints2": return new object[] { start.Proxy, end.Proxy };
            }
            return Unknown("SketchSegment", m);
        }));
    }

    static object SketchManagerMember(string m, object[] a) => Answer("SketchManager", m, () =>
    {
        switch (m)
        {
            case "set_AddToDB": case "set_DisplayWhenAdded": return null;
            case "InsertSketch":
                if (Open == null)
                {
                    if (!SelectedFeatures.Any(f => f.Type == "RefPlane"))
                        throw new COMException("No plane was selected for the sketch.");
                    Open = NewSketch();
                }
                else
                {
                    var s = Open;
                    Open = null;
                    AddFeature(Next("Sketch"), "ProfileFeature", s).Dims.AddRange(s.Dims);
                }
                return null;
            case "get_ActiveSketch": return Open?.Proxy;
            case "CreateCircleByRadius":
            {
                var c = PointAt((double)a[0], (double)a[1]);
                return Segment("arc", c, c, c, Next("Arc"));
            }
            case "CreateArc":
            {
                var c = PointAt((double)a[0], (double)a[1]);
                var s = PointAt((double)a[3], (double)a[4]);
                var e = PointAt((double)a[6], (double)a[7]);
                return Segment("arc", s, e, c, Next("Arc"));
            }
            case "CreateLine":
                return Segment("line", PointAt((double)a[0], (double)a[1]), PointAt((double)a[3], (double)a[4]), null, Next("Line"));
            case "CreateEquationSpline2":
            {
                var op = CurveOps.FirstOrDefault(o => (string)o["x"] == (string)a[0] && (string)o["y"] == (string)a[1]);
                if (op == null)
                    return null;
                var start = op["start"].AsArray();
                var end = op["end"].AsArray();
                var s = PointAt((double)start[0] / 1000, (double)start[1] / 1000);
                var e = PointAt((double)end[0] / 1000, (double)end[1] / 1000);
                return Segment("spline", s, e, null, Next("Spline"));
            }
        }
        return Unknown("SketchManager", m);
    });

    static double EquationValue(string text)
    {
        if (text.StartsWith("\"Gear Generator Trig Check\""))
            return 1.0;
        var name = text.Substring(1, text.IndexOf('"', 1) - 1);
        return Expected.TryGetValue(name, out var v) ? v : 1.0;
    }

    static object EquationMember(string m, object[] a) => Answer("EquationMgr", m, () =>
    {
        switch (m)
        {
            case "Add2": Equations.Add((string)a[1]); return Equations.Count - 1;
            case "get_Equation": return Equations[(int)a[0]];
            case "get_Value": return EquationValue(Equations[(int)a[0]]);
            case "Delete": Equations.RemoveAt((int)a[0]); return 0;
            case "GetCount": return Equations.Count;
        }
        return Unknown("EquationMgr", m);
    });

    static FFeature Absorb(string name, string type)
    {
        var sketch = SelectedFeatures.LastOrDefault(f => f.Type == "ProfileFeature")
            ?? throw new COMException("No sketch was selected.");
        Tree.Remove(sketch);
        var made = AddFeature(Next(name), type);
        sketch.Parent = made;
        made.Subs.Add(sketch);
        made.Dims.AddRange(sketch.Dims);
        return made;
    }

    static object FeatureManagerMember(string m, object[] a) => Answer("FeatureManager", m, () =>
    {
        switch (m)
        {
            case "FeatureExtrusion3":
            {
                var made = Absorb("Boss-Extrude", "Extrusion");
                made.Dims.Add(new FDim { Name = "D1", Value = (double)a[5] });
                return made.Proxy;
            }
            case "FeatureCut4": return Absorb("Cut-Extrude", "Cut").Proxy;
            case "FeatureCircularPattern5":
            {
                var made = AddFeature(Next("CirPattern"), "CirPattern");
                made.Dims.Add(new FDim { Name = "D3", Value = (double)a[1] });
                made.Dims.Add(new FDim { Name = "D1", Value = (int)a[0] });
                return made.Proxy;
            }
        }
        return Unknown("FeatureManager", m);
    });

    static object ExtensionMember(string m, object[] a) => Answer("ModelDocExtension", m, () =>
    {
        switch (m)
        {
            case "GetUserPreferenceInteger": return 0;
            case "get_NeedsRebuild2": return 0;
            case "SelectByID2": Selected++; return true;
            case "get_CustomPropertyManager":
                return Fake.Make<CustomPropertyManager>("properties", (pm, pa) => Answer("CustomPropertyManager", pm, () =>
                {
                    if (pm == "Add3") { Properties[(string)pa[0]] = (string)pa[2]; return 0; }
                    if (pm == "Get6") { pa[2] = Properties.GetValueOrDefault((string)pa[0], ""); pa[3] = pa[2]; pa[4] = false; pa[5] = false; return 0; }
                    return Unknown("CustomPropertyManager", pm);
                }));
            case "CreateMassProperty":
                return Fake.Make<MassProperty>("mass", (pm, pa) => Answer("MassProperty", pm, () =>
                    pm == "get_Volume" ? 7.5e-6 : Unknown("MassProperty", pm)));
        }
        return Unknown("ModelDocExtension", m);
    });

    static object DocMember(string m, object[] a) => Answer("ModelDoc2", m, () =>
    {
        switch (m)
        {
            case "GetTitle": return "Part1";
            case "GetPathName": return "";
            case "GetType": return 1;
            case "get_Extension": return Fake.Make<ModelDocExtension>("extension", ExtensionMember);
            case "GetEquationMgr": return Fake.Make<EquationMgr>("equations", EquationMember);
            case "FirstFeature": return Tree.Count > 0 ? Tree[0].Proxy : null;
            case "ClearSelection2": Selected = 0; SelectedFeatures.Clear(); return null;
            case "get_SelectionManager":
                return Fake.Make<SelectionMgr>("selection", (sm, sa) => Answer("SelectionMgr", sm, () =>
                    sm == "GetSelectedObjectCount2" ? Selected : Unknown("SelectionMgr", sm)));
            case "InsertAxis2":
                if (SelectedFeatures.Count(f => f.Type == "RefPlane") != 2) return false;
                AddFeature(Next("Axis"), "RefAxis");
                return true;
            case "get_SketchManager": return Fake.Make<SketchManager>("sketches", SketchManagerMember);
            case "SketchAddConstraints": return Selected > 0 ? null : throw new COMException("Nothing is selected to relate.");
            case "AddDimension2":
            {
                if (Open == null || Selected == 0) return null;
                var d = new FDim { Name = Next("D"), Value = 0.001 };
                Open.Dims.Add(d);
                return Display(d);
            }
            case "get_FeatureManager": return Fake.Make<FeatureManager>("features", FeatureManagerMember);
            case "ForceRebuild3": return true;
            case "EditRebuild3": return true;
            case "GetBodies2": return new object[] { new object() };
            case "GetSaveFlag": return true;
            case "GetNext": return null;
        }
        return Unknown("ModelDoc2", m);
    });

    static object AppMember(string m, object[] a) => Answer("SldWorks", m, () =>
    {
        switch (m)
        {
            case "RevisionNumber": return "34.0.0";
            case "get_ActiveDoc": return Doc;
            case "GetFirstDocument": return Doc;
            case "GetUserPreferenceToggle": return (int)a[0] == 10 ? DimDialog : throw new COMException("Only toggle 10 is modelled.");
        }
        return Unknown("SldWorks", m);
    });

    // The Python setter for the batch's Preference hook: (PreferenceType, int, JsonElement, Action).
    public static void Preference(object type, int id, JsonElement value, Action action)
    {
        KitEvents.Add($"Prefs.With {type} {id} = {value.GetRawText()}: begin");
        var old = DimDialog;
        DimDialog = value.GetBoolean();
        try { action(); }
        finally { DimDialog = old; }
        KitEvents.Add($"Prefs.With {type} {id}: restored");
    }

    sealed class Batch : IDisposable
    {
        public void Dispose()
        {
            KitEvents.Add("Batch: rebuild (EditRebuild3), CommandInProgress restored");
            CommandInProgress = false;
        }
    }

    // ScriptContext.SetResult must be called on the STA thread the context was made on, as the worker's job thread is.
    public static int Run(string[] args)
    {
        var code = 3;
        Exception failed = null;
        var sta = new Thread(() =>
        {
            try { code = RunOnSta(args); }
            catch (Exception x) { failed = x; }
        });
        sta.SetApartmentState(ApartmentState.STA);
        sta.Start();
        sta.Join();
        if (failed != null)
        {
            Console.Error.WriteLine(failed);
            return 3;
        }
        return code;
    }

    static int RunOnSta(string[] args)
    {
        var worker = args[0];
        var code = File.ReadAllText(args[1]);
        var jobText = File.ReadAllText(args[2]);
        var outPath = args[3];
        for (var i = 4; i < args.Length; i++)
        {
            if (args[i] == "--fail-at" && i + 1 < args.Length)
            {
                var parts = args[++i].Split('#');
                FailAt = parts[0];
                FailAtCount = parts.Length > 1 ? int.Parse(parts[1]) : 1;
            }
        }
        var job = JsonNode.Parse(jobText)!.AsObject();
        foreach (var pair in job["expect"]!["globals"]!["degrees"]!.AsObject())
            Expected[pair.Key] = (double)pair.Value!;
        foreach (var op in job["plan"]!["ops"]!.AsArray())
            if ((string)op!["op"]! == "EquationCurve")
                CurveOps.Add(op.AsObject());
        foreach (var name in new[] { "Front Plane", "Top Plane", "Right Plane" })
            AddFeature(name, "RefPlane");
        var origin = AddFeature("Origin", "OriginProfileFeature", NewSketch());
        Open = origin.Sketch;
        PointAt(0, 0);
        Open = null;
        Doc = Fake.Make<IFakePart>("part", DocMember);
        App = Fake.Make<ISldWorks>("app", AppMember);

        var report = new Dictionary<string, object>();
        var all = BindingFlags.Instance | BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic;
        var host = AssemblyLoadContext.Default.LoadFromAssemblyPath(Path.Combine(worker, "SwAgent.Host.dll"));
        var kit = typeof(SwAgent.ScriptContext).Assembly;

        // The worker's compile.
        var emitterType = host.GetType("SwAgent.Host.Query.QueryEmitter", true);
        var limitsType = host.GetType("SwAgent.Host.Query.QueryLimits", true);
        var contractType = host.GetType("SwAgent.Host.Query.CompileContract", true);
        var limits = limitsType.GetProperty("Default", all).GetValue(null);
        var emitter = Activator.CreateInstance(emitterType, nonPublic: true);
        var emit = emitterType.GetMethod("Emit", all, new[] { typeof(string), typeof(string), limitsType, contractType, typeof(CancellationToken) });
        var outcome = emit.Invoke(emitter, new object[] { code, "gear-m0-spur-fake", limits, Enum.Parse(contractType, "Script"), CancellationToken.None });
        var image = (byte[])outcome.GetType().GetProperty("Image", all).GetValue(outcome);
        if (image == null)
        {
            var error = outcome.GetType().GetProperty("Error", all).GetValue(outcome);
            report["compiled"] = false;
            report["compileError"] = error?.GetType().GetProperty("Message", all).GetValue(error)?.ToString();
            File.WriteAllText(outPath, JsonSerializer.Serialize(report));
            return 1;
        }
        report["compiled"] = true;
        var script = AssemblyLoadContext.Default.LoadFromStream(new MemoryStream(image));
        var run = script.GetType("SwAgentScript").GetMethod("Run", BindingFlags.Public | BindingFlags.Static);

        // SW-Agent's runtime of the isolated part creation route, its two hooks recording.
        var runtimeType = host.GetType("SwAgent.Host.Jobs.AgentWriteAct", true).GetNestedType("Runtime", all);
        var runtime = Activator.CreateInstance(runtimeType, all, null, new object[] { App, SwAgent.CallerContext.Windows, CancellationToken.None }, null);
        var preference = runtimeType.GetProperty("Preference", all);
        var parameters = preference.PropertyType.GetGenericArguments().Select(t => System.Linq.Expressions.Expression.Parameter(t)).ToArray();
        var call = System.Linq.Expressions.Expression.Call(typeof(Harness).GetMethod(nameof(Preference)),
            System.Linq.Expressions.Expression.Convert(parameters[0], typeof(object)), parameters[1], parameters[2], parameters[3]);
        preference.SetValue(runtime, System.Linq.Expressions.Expression.Lambda(preference.PropertyType, call, parameters).Compile());
        runtimeType.GetProperty("CreatedPartBatch", all).SetValue(runtime, new Func<ModelDoc2, IDisposable>(document =>
        {
            if (!ReferenceEquals(document, Doc)) throw new IOException("The isolated creation route grants one batch for ctx.Document.");
            KitEvents.Add("Batch: CommandInProgress on");
            CommandInProgress = true;
            return new Batch();
        }));

        // SW-Agent's ScriptContext and ScriptParams, its reporter recording, its result walker capturing.
        var reporterType = kit.GetType("SwAgent.IScriptReporter", true);
        var reporter = DispatchProxy.Create(reporterType, typeof(Fake));
        ((Fake)reporter).Handler = (m, a) => { Logs.Add(m + ": " + string.Join(" | ", a)); return null; };
        var walker = host.GetType("SwAgent.Host.Query.QueryResultWalker", true).GetMethod("CaptureScriptResult", all);
        Func<object, JsonNode> capture = value => (JsonNode)walker.Invoke(null, new[] { value, SwAgent.CallerContext.Windows, CancellationToken.None, null });
        var values = new Dictionary<string, object>
        {
            ["job"] = jobText,
            ["preferences"] = Array.AsReadOnly(new[] { "swInputDimValOnCreate" }),
            ["targets"] = Array.AsReadOnly(new[] { "doc:Part1" }),
        };
        var scriptParams = Activator.CreateInstance(typeof(SwAgent.ScriptParams), all, null, new object[] { (IReadOnlyDictionary<string, object>)values }, null);
        var context = (SwAgent.ScriptContext)Activator.CreateInstance(typeof(SwAgent.ScriptContext), all, null,
            new object[] { App, scriptParams, false, Doc, reporter, capture, CancellationToken.None }, null);
        var install = kit.GetType("SwAgent.KitRuntime", true).GetMethod("Install", all);
        var scope = (IDisposable)install.Invoke(null, new[] { runtime });
        try
        {
            run.Invoke(null, new object[] { context });
            report["threw"] = null;
        }
        catch (TargetInvocationException x)
        {
            report["threw"] = x.InnerException?.GetType().Name + ": " + x.InnerException?.Message;
        }
        finally
        {
            scope.Dispose();
        }
        var tryGet = typeof(SwAgent.ScriptContext).GetMethod("TryGetResult", all);
        var got = new object[] { null };
        report["resultSet"] = (bool)tryGet.Invoke(context, got);
        report["result"] = got[0];
        report["kit"] = KitEvents;
        report["logs"] = Logs;
        report["fakeCalls"] = Calls.Count;
        report["denied"] = runtimeType.GetProperty("Denied", all).GetValue(runtime);
        report["commandInProgressAfter"] = CommandInProgress;
        report["tree"] = Tree.Select(f => new[] { f.Name, f.Type, string.Join(",", f.Subs.Select(s => s.Name)) }).ToList();
        report["equations"] = Equations;
        File.WriteAllText(outPath, JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
        return 0;
    }
}
