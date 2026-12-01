// -- the read-back after the build: what the comparison with the Python build of the same spec sets side by side
// (PLAN-MCP §2.7 guard 4: the Equation Manager's texts and values in order, the feature tree's names and types in
// order, each sketch's definition, the body count, the volume), and what a later change of "No. of Teeth" to 40 is
// compared against. Each reading is the swcom member that reads it (features, feature_states, equations,
// sketch_status, solid_body_count, volume_mm3); a reading that fails is named in readErrors and fails nothing.
// Its calls go to the read log, not the build's call log.
//
// Two feature readings, kept apart: "features" is Session._walk (every feature, each followed by its sub-features, so
// an absorbed sketch is listed twice); "featureStates" is Session.feature_states, the top-level walk the reference
// build's evidence uses: [name, type, GetErrorCode2, its warning flag] for each FirstFeature / GetNextFeature in order.
// "featureErrors" is the rows of featureStates whose code is not 0, [name, code, warning]. "rebuildStatus" is
// IModelDocExtension.NeedsRebuild2 (0: nothing waits for a rebuild).

var read = new Dictionary<string, object>();
var readErrors = new Dictionary<string, object>();

void Reading(string key, Func<object> take)
{
    phase = "read " + key;
    try { read[key] = take(); }
    catch (Exception x) when (!(x is OperationCanceledException)) { readErrors[key] = Said(x); }
}

// Session._walk: every feature, each followed by its sub-features (stepped with GetNextSubFeature), to depth 4.
void Walk(Feature first, int depth, List<object> into)
{
    var f = first;
    var guard = 0;
    while (f != null && guard < 5000)
    {
        guard++;
        var type = Tn(f);
        into.Add(new object[] { Nm(f), type });
        if (depth < 4)
        {
            Feature child = null;
            var current = f;
            try { child = C("GetFirstSubFeature", () => (Feature)current.GetFirstSubFeature()); }
            catch (Exception x) when (!(x is OperationCanceledException)) { child = null; }
            if (child != null)
                Walk(child, depth + 1, into);
        }
        var step = f;
        f = depth == 0 ? Next(step) : C("GetNextSubFeature", () => (Feature)step.GetNextSubFeature());
    }
}

void ReadBack()
{
    log = reads;
    Reading("equations", () => EquationList().Select(p => (object)new object[] { p.Key, p.Value }).ToList());
    Reading("globals", () =>
    {
        var values = EquationValues();
        var globals = new Dictionary<string, object>();
        foreach (var op in ops.Where(o => Str(o, "op") == "AddGlobal"))
            globals[Str(op, "name")] = values.TryGetValue(Str(op, "name"), out var v) ? v : null;
        return globals;
    });
    Reading("features", () =>
    {
        var tree = new List<object>();
        Walk(First(), 0, tree);
        return tree;
    });
    // Session.feature_states: each top-level feature's GetErrorCode2 (what the rebuild left, with SolidWorks' warning
    // flag), then its name and type, then GetNextFeature. A code that will not read is -1 (swcom.UNREAD), in error.
    Reading("featureStates", () =>
    {
        var states = new List<object>();
        var f = First();
        var guard = 0;
        while (f != null && guard < 5000)
        {
            guard++;
            var current = f;
            var warning = false;
            int code;
            try { code = C("GetErrorCode2", () => current.GetErrorCode2(out warning), false); }
            catch (Exception x) when (!(x is OperationCanceledException)) { code = -1; warning = true; }
            states.Add(new object[] { Nm(current), Tn(current), code, warning });
            f = Next(f);
        }
        return states;
    });
    Reading("featureErrors", () =>
    {
        if (!read.TryGetValue("featureStates", out var states))
            throw R("The top-level features did not read, so which are in error is not known.");
        return ((List<object>)states).Cast<object[]>().Where(s => (int)s[2] != 0)
            .Select(s => (object)new object[] { s[0], s[2], s[3] }).ToList();
    });
    Reading("rebuildStatus", () =>
    {
        var extension = C("Extension", () => doc.Extension);
        return C("NeedsRebuild2", () => extension.NeedsRebuild2);
    });
    Reading("sketches", () =>
    {
        var sketches = new Dictionary<string, object>();
        foreach (var op in ops.Where(o => Str(o, "op") == "CloseSketch"))
        {
            try { sketches[Str(op, "name")] = SketchStatus(Str(op, "name")); }
            catch (ApplicationException x) { sketches[Str(op, "name")] = x.Message; }
        }
        return sketches;
    });
    Reading("bodies", () =>
    {
        var bodies = C("GetBodies2", () => (object[])((PartDoc)doc).GetBodies2(0, true), 0, true);
        return bodies == null ? 0 : bodies.Length;
    });
    Reading("volumeMm3", () =>
    {
        var extension = C("Extension", () => doc.Extension);
        var properties = C("CreateMassProperty", () => extension.CreateMassProperty());
        if (properties == null)
            throw R("CreateMassProperty gave nothing back.");
        return C("Volume", () => properties.Volume) * 1e9;
    });
    Reading("saveFlag", () => C("GetSaveFlag", () => doc.GetSaveFlag()));
    log = calls;
}
