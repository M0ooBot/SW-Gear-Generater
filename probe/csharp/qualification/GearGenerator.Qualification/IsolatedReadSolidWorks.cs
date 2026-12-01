// DEV-ONLY (M1 qualification). A read-only IGearSolidWorks over the one document SW-Agent's gate made for the job
// (ctx.Document), so the in-gate readings go through the library's own public read interpreter
// (GearGenerator.Jobs.Readings.Take) and come out in exactly the shape part.read returns.
//
// Why this exists: GearGenerator.Worker's GearSolidWorks is the production reader, but its constructor is internal and
// the production manifest/API is not changed for a probe. The members below make the same early-bound calls, in the
// same order, as GearSolidWorks.Read.cs, GearSolidWorks.Document.cs (EquationRows, EquationValues) and
// GearSolidWorks.Sketch.cs (SketchStatus) at the time of writing (M0's probe/csharp/spur/70_read.csx, run on
// SolidWorks 2026 SP0 and 2024 SP5). It is never handed anything but ctx.Document: it walks no document list,
// activates nothing, selects nothing, and every member that would change the part refuses.

using GearGenerator.Jobs;

namespace GearGenerator.Qualification;

/// <summary>The read-back's members over ctx.Document; every writing member refuses.</summary>
public sealed class IsolatedReadSolidWorks : IGearSolidWorks
{
    private const int SolidBody = 0;                   // swBodyType_e.swSolidBody
    private const int Unread = -1;                     // swcom.UNREAD

    private readonly ModelDoc2 doc;
    private readonly CancellationToken cancel;

    /// <summary>Every member reached, in order: the member and how long it took (no values: a probe's own trace).</summary>
    public List<string> Calls { get; } = [];

    public IsolatedReadSolidWorks(ModelDoc2 document, CancellationToken cancel)
    {
        doc = document ?? throw new ArgumentNullException(nameof(document));
        this.cancel = cancel;
    }

    private T Call<T>(string member, Func<T> f)
    {
        cancel.ThrowIfCancellationRequested();
        Calls.Add(member);
        try
        {
            return f();
        }
        catch (Exception x) when (x is not OperationCanceledException and not SolidWorksRefusalException)
        {
            throw new SolidWorksRefusalException(
                $"SolidWorks did not complete {member}: {x.Message.Trim().TrimEnd('.')} (0x{unchecked((uint)x.HResult):X8}).", x);
        }
    }

    private static NotSupportedException ReadOnly(string member) =>
        new($"The isolated-edit probe's reader is read-only: {member} is not one of its members.");

    // -- what Readings.Take calls

    public IReadOnlyList<EquationRow> Equations()
    {
        var manager = Manager();
        var count = Call("GetCount", () => manager.GetCount());
        var list = new List<EquationRow>();
        for (var i = 0; i < count; i++)
        {
            var index = i;
            var text = Call("Equation", () => manager.get_Equation(index));
            var value = Call("Value", () => manager.get_Value(index));
            list.Add(new EquationRow(text, value));
        }
        return list;
    }

    public IReadOnlyDictionary<string, double> EquationValues()
    {
        var values = new Dictionary<string, double>(StringComparer.Ordinal);
        foreach (var row in Equations())
        {
            if (IsolatedEditRules.NameOf(row.Text) is { } name)
                values[name] = row.Value;
        }
        return values;
    }

    public IReadOnlyList<FeatureInfo> Features()
    {
        var tree = new List<FeatureInfo>();
        Walk(Call("FirstFeature", () => (Feature?)doc.FirstFeature()), 0, tree);
        return tree;
    }

    private void Walk(Feature? first, int depth, List<FeatureInfo> into)
    {
        var f = first;
        var guard = 0;
        while (f is not null && guard < 5000)
        {
            guard++;
            var current = f;
            var type = TypeName(current);
            into.Add(new FeatureInfo(Call("Name", () => current.Name), type));
            if (depth < 4)
            {
                Feature? child;
                try
                {
                    child = Call("GetFirstSubFeature", () => (Feature?)current.GetFirstSubFeature());
                }
                catch (SolidWorksRefusalException)
                {
                    child = null;
                }
                if (child is not null)
                    Walk(child, depth + 1, into);
            }
            f = depth == 0
                ? Call("GetNextFeature", () => (Feature?)current.GetNextFeature())
                : Call("GetNextSubFeature", () => (Feature?)current.GetNextSubFeature());
        }
    }

    public IReadOnlyList<FeatureState> FeatureStates()
    {
        var states = new List<FeatureState>();
        var f = Call("FirstFeature", () => (Feature?)doc.FirstFeature());
        var guard = 0;
        while (f is not null && guard < 5000)
        {
            guard++;
            var current = f;
            var warning = false;
            int code;
            try
            {
                code = Call("GetErrorCode2", () => current.GetErrorCode2(out warning));
            }
            catch (SolidWorksRefusalException)
            {
                code = Unread;
                warning = true;
            }
            states.Add(new FeatureState(Call("Name", () => current.Name), TypeName(current), code, warning));
            f = Call("GetNextFeature", () => (Feature?)current.GetNextFeature());
        }
        return states;
    }

    public int NeedsRebuild()
    {
        var extension = Call("Extension", () => doc.Extension);
        return Call("NeedsRebuild2", () => extension.NeedsRebuild2);
    }

    public int SketchStatus(string name)
    {
        var feature = ByName(name) ?? throw new SolidWorksRefusalException($"There is no sketch named {name} in the part.");
        var sketch = Call("GetSpecificFeature2", () => (Sketch)feature.GetSpecificFeature2());
        return Call("GetConstrainedStatus", () => sketch.GetConstrainedStatus());
    }

    public int SolidBodyCount()
    {
        var part = (PartDoc)doc;
        var bodies = Call("GetBodies2", () => (object[]?)part.GetBodies2(SolidBody, true));
        return bodies?.Length ?? 0;
    }

    public double VolumeMm3()
    {
        var extension = Call("Extension", () => doc.Extension);
        var properties = Call("CreateMassProperty", () => (MassProperty?)extension.CreateMassProperty())
            ?? throw new SolidWorksRefusalException("CreateMassProperty gave nothing back.");
        return Call("Volume", () => properties.Volume) * 1e9;
    }

    public bool HasUnsavedChanges() => Call("GetSaveFlag", () => doc.GetSaveFlag());

    // -- what the entry reads of the gate's document before the build (never through Readings)

    /// <summary>The document as the gate handed it over: title, path, type, and whether anything is in it yet.</summary>
    public FreshDocument Fresh(int boundTargets)
    {
        var title = Call("GetTitle", () => doc.GetTitle()) ?? "";
        var path = Call("GetPathName", () => doc.GetPathName()) ?? "";
        var type = Call("GetType", () => ((IModelDoc2)doc).GetType());
        if (type != IsolatedEditRules.PartType)
            return new FreshDocument(title, path, type, -1, -1, -1, -1, false, boundTargets);
        var manager = Call("GetEquationMgr", () => (EquationMgr?)doc.GetEquationMgr());
        var equations = manager is null ? 0 : Call("GetCount", () => manager.GetCount());
        var part = (PartDoc)doc;
        var bodies = Call("GetBodies2", () => (object[]?)part.GetBodies2(SolidBody, false))?.Length ?? 0;
        var sketches = 0;
        var features = 0;
        var f = Call("FirstFeature", () => (Feature?)doc.FirstFeature());
        while (f is not null && features < 5000)
        {
            features++;
            var current = f;
            if (TypeName(current) is "ProfileFeature" or "3DProfileFeature")
                sketches++;
            f = Call("GetNextFeature", () => (Feature?)current.GetNextFeature());
        }
        var saved = Call("GetSaveFlag", () => doc.GetSaveFlag());
        return new FreshDocument(title, path, type, equations, bodies, sketches, features, saved, boundTargets);
    }

    /// <summary>Title and path, to hold the document to the one the gate made at each step.</summary>
    public (string Title, string Path, int Type) Identity() =>
        (Call("GetTitle", () => doc.GetTitle()) ?? "", Call("GetPathName", () => doc.GetPathName()) ?? "",
         Call("GetType", () => ((IModelDoc2)doc).GetType()));

    /// <summary>
    /// The edit: the indexed put of Equation(i) (findings.EQUATION_SET_ROUTE, probe equation_set; swcom
    /// set_global_variable's route), read back without spaces, then ForceRebuild3(false) (swcom.rebuild_call for a
    /// part), then Value(i) (the member Readings.Take reads every value with). Every call is recorded as made, with its
    /// arguments and what it returned (PLAN-MCP §2.7: the edit's members in a C# call log): the search's calls in
    /// <see cref="EditMade.Search"/>, the edit's own four in <see cref="EditMade.Calls"/>. A global that is not there
    /// exactly once is refused before anything is written. Nothing here judges the part: the entry reads it again
    /// through Readings.Take, and a separate observed part.read reads it after the change.
    /// </summary>
    public EditMade SetGlobal(EditTarget target)
    {
        ArgumentNullException.ThrowIfNull(target);
        var search = new List<EditCall>();
        var manager = Manager();
        search.Add(new EditCall("call", "GetEquationMgr", [], "EquationMgr"));
        var count = Call("GetCount", () => manager.GetCount());
        search.Add(new EditCall("call", "GetCount", [], count));
        var found = new List<int>();
        for (var i = 0; i < count; i++)
        {
            var index = i;
            var seen = Call("Equation", () => manager.get_Equation(index));
            search.Add(new EditCall("get", "Equation", [index], seen));
            if (IsolatedEditRules.NameOf(seen) == target.Global)
                found.Add(i);
        }
        if (found.Count != 1)
            throw new IsolatedEditRefusedException($"The part holds {found.Count} equation(s) for \"{target.Global}\", so the edit was not made.");
        var at = found[0];
        var text = IsolatedEditRules.EquationText(target.Global, target.To);
        var calls = new List<EditCall>();
        Call<object?>("set Equation", () =>
        {
            manager.set_Equation(at, text);
            return null;
        });
        calls.Add(new EditCall("put", "Equation", [at, text], null));
        var read = Call("Equation", () => manager.get_Equation(at));
        calls.Add(new EditCall("get", "Equation", [at], read));
        var rebuilt = Call("ForceRebuild3", () => doc.ForceRebuild3(false));
        calls.Add(new EditCall("call", "ForceRebuild3", [false], rebuilt));
        var value = Call("Value", () => manager.get_Value(at));
        calls.Add(new EditCall("get", "Value", [at], value));
        return new EditMade(count, at, text, read, rebuilt, value, search, calls);
    }

    private EquationMgr Manager() => Call("GetEquationMgr", () => (EquationMgr?)doc.GetEquationMgr())
        ?? throw new SolidWorksRefusalException("The part has no equation manager.");

    private string TypeName(Feature f)
    {
        try
        {
            return Call("GetTypeName2", () => f.GetTypeName2());
        }
        catch (SolidWorksRefusalException)
        {
            return "?";
        }
    }

    private Feature? ByName(string name)
    {
        var f = Call("FirstFeature", () => (Feature?)doc.FirstFeature());
        while (f is not null)
        {
            var current = f;
            if (Call("Name", () => current.Name) == name)
                return current;
            var child = Call("GetFirstSubFeature", () => (Feature?)current.GetFirstSubFeature());
            while (child is not null)
            {
                var sub = child;
                if (Call("Name", () => sub.Name) == name)
                    return sub;
                child = Call("GetNextSubFeature", () => (Feature?)sub.GetNextSubFeature());
            }
            f = Call("GetNextFeature", () => (Feature?)current.GetNextFeature());
        }
        return null;
    }

    // -- every member that would change the part, or reach beyond it: refused

    public string Revision => throw ReadOnly(nameof(Revision));
    public void BeginBuild() => throw ReadOnly(nameof(BeginBuild));
    public void EndBuild() => throw ReadOnly(nameof(EndBuild));
    public DocumentInfo NewPart(string template) => throw ReadOnly(nameof(NewPart));
    public DocumentInfo UseDocument() => throw ReadOnly(nameof(UseDocument));
    public void SetRebuildSuppressed(bool suppressed) => throw ReadOnly(nameof(SetRebuildSuppressed));
    public void WithDimensionDialogOff(Action ops) => throw ReadOnly(nameof(WithDimensionDialogOff));
    public bool Rebuild() => throw ReadOnly(nameof(Rebuild));
    public string DetectTrigUnits() => throw ReadOnly(nameof(DetectTrigUnits));
    public int AddGlobalVariable(string name, string expression) => throw ReadOnly(nameof(AddGlobalVariable));
    public int LinkDimension(string dimension, string expression) => throw ReadOnly(nameof(LinkDimension));
    public string InsertAxis(string handle, string name, PlaneRef first, PlaneRef second) => throw ReadOnly(nameof(InsertAxis));
    public string LineAxis(string handle, string name, Vec3 point, Vec3 direction, double length) => throw ReadOnly(nameof(LineAxis));
    public KeptWithDimension RefPlane(string handle, string name, int plane, double offset, bool flip, string offsetDim) => throw ReadOnly(nameof(RefPlane));
    public string RefPlaneNormal(string handle, string name, string line, string point) => throw ReadOnly(nameof(RefPlaneNormal));
    public void OpenSketch(string handle, PlaneRef plane) => throw ReadOnly(nameof(OpenSketch));
    public string CloseSketch(string handle, string name) => throw ReadOnly(nameof(CloseSketch));
    public void SketchCircle(string handle, Point2 centre, double radius, bool construction) => throw ReadOnly(nameof(SketchCircle));
    public void SketchArc(string handle, Point2 centre, Point2 start, Point2 end, int direction, bool construction) => throw ReadOnly(nameof(SketchArc));
    public void SketchLine(string handle, Point2 start, Point2 end, bool construction) => throw ReadOnly(nameof(SketchLine));
    public void SketchPoint(string handle, Point2 at) => throw ReadOnly(nameof(SketchPoint));
    public void SketchEquationCurve(string handle, string x, string y, string t1, string t2, Point2 start, Point2 end) => throw ReadOnly(nameof(SketchEquationCurve));
    public string AddRelation(string kind, IReadOnlyList<string> refs) => throw ReadOnly(nameof(AddRelation));
    public string Dimension(string name, IReadOnlyList<string> refs, Point2 at) => throw ReadOnly(nameof(Dimension));
    public KeptWithDimension Extrude(string handle, string sketch, string name, double depth, string depthDim) => throw ReadOnly(nameof(Extrude));
    public string CutExtrude(string handle, string sketch, string name) => throw ReadOnly(nameof(CutExtrude));
    public KeptWithDimension CircularPattern(string handle, string name, string axis, string feature, int count, string countDim) => throw ReadOnly(nameof(CircularPattern));
    public KeptWithDimension SweepCut(string handle, string profile, string path, string name, double twist, bool reverse, string twistDim) => throw ReadOnly(nameof(SweepCut));
    public string MirrorBody(string handle, string name, string plane) => throw ReadOnly(nameof(MirrorBody));
    public string Revolve(string handle, string sketch, string name, string axis) => throw ReadOnly(nameof(Revolve));
    public string LoftCut(string handle, string name, IReadOnlyList<string> profiles) => throw ReadOnly(nameof(LoftCut));
    public void SetCustomProperty(string name, string value) => throw ReadOnly(nameof(SetCustomProperty));
}
