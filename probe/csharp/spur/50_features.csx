// -- features (swcom.Session: insert_axis, _dimensions, _name_dimension_by_value, _sketch_feature, extrude,
// cut_extrude, circular_pattern, set_custom_property, rebuild)

// insert_axis: two planes selected in the order given (the order sets which way the axis points), InsertAxis2, the
// new RefAxis found and named. A plane this build made (a str in the plan) is refused by the job reader in M0.
string InsertAxis(string handle, string name, int[] planes)
{
    var before = TopNames();
    for (var i = 0; i < planes.Length; i++)
        SelectPlane(planes[i], i > 0, 0);
    var made = C("InsertAxis2", () => doc.InsertAxis2(true), true);
    Clear();
    if (!made)
        throw R($"InsertAxis2 would not make {name} from planes {planes[0]} and {planes[1]}.");
    var kept = Rename(MadeSince(before, "RefAxis", "InsertAxis2"), name);
    handles[handle] = kept;
    return kept;
}

List<Dimension> FeatureDimensions(Feature f)
{
    var found = new List<Dimension>();
    var display = C("GetFirstDisplayDimension", () => f.GetFirstDisplayDimension());
    var guard = 0;
    while (display != null && guard < 500)
    {
        guard++;
        var current = display;
        found.Add(C("GetDimension2", () => ((DisplayDimension)current).GetDimension2(0), 0));
        display = C("GetNextDisplayDimension", () => f.GetNextDisplayDimension(current), current);
    }
    return found;
}

// _name_dimension_by_value: the one dimension with this value, never assumed D1, named.
string NameByValue(Feature f, double value, string name, string what, List<string> ignore)
{
    var matches = new List<Dimension>();
    foreach (var d in FeatureDimensions(f))
    {
        if (Math.Abs(C("SystemValue", () => d.SystemValue) - value) < 1e-9 && !ignore.Contains(C("Name", () => d.Name)))
            matches.Add(d);
    }
    if (matches.Count != 1)
        throw R($"{matches.Count} dimensions of {Nm(f)} have the {what}'s value, so which one is the {what} cannot be told.");
    P("Name", name, () => matches[0].Name = name);
    return C("Name", () => matches[0].Name);
}

Feature SketchFeature(string handle)
{
    var record = Record(handle);
    if (record == null || !record.ContainsKey("name"))
        throw R($"The sketch {Q(handle)} has not been closed and named.");
    return ByName((string)record["name"]);
}

// A blind boss: FeatureExtrusion3 with the depth in metres; its depth dimension named.
string[] Extrude(string handle, string sketch, string name, double depth, string depthDim)
{
    SelectFeature(SketchFeature(sketch), false, 0);
    var metres = depth / 1000;
    var manager = C("FeatureManager", () => doc.FeatureManager);
    var feature = C("FeatureExtrusion3", () => manager.FeatureExtrusion3(true, false, false, 0, 0, metres, 0, false, false, false, false, 0, 0, false, false, false, false, true, true, true, 0, 0, false),
        true, false, false, 0, 0, metres, 0.0, false, false, false, false, 0.0, 0.0, false, false, false, false, true, true, true, 0, 0.0, false);
    Clear();
    if (feature == null)
        throw R($"FeatureExtrusion3 would not extrude {sketch} into {name}.");
    var kept = Rename(feature, name);
    var record = Record(sketch);
    var ignore = record != null && record.TryGetValue("dimensions", out var list) ? (List<string>)list : new List<string>();
    var dim = NameByValue(feature, metres, depthDim, "depth", ignore);
    handles[handle] = new Dictionary<string, object> { ["feature"] = kept };
    return new[] { kept, dim };
}

// Through all, both directions (findings.CUT_END_CONDITION 9: from the blank's own plane the default removed nothing).
string CutExtrude(string handle, string sketch, string name)
{
    SelectFeature(SketchFeature(sketch), false, 0);
    var manager = C("FeatureManager", () => doc.FeatureManager);
    var feature = C("FeatureCut4", () => manager.FeatureCut4(false, false, false, 9, 9, 0.01, 0.01, false, false, false, false, 0, 0, false, false, false, false, false, true, true, true, true, false, 0, 0, false, false),
        false, false, false, 9, 9, 0.01, 0.01, false, false, false, false, 0.0, 0.0, false, false, false, false, false, true, true, true, true, false, 0, 0.0, false, false);
    Clear();
    if (feature == null)
        throw R($"FeatureCut4 would not cut {sketch} through the part as {name}.");
    var kept = Rename(feature, name);
    handles[handle] = new Dictionary<string, object> { ["feature"] = kept };
    return kept;
}

// The axis at mark 1, the feature at mark 4, 360 degrees equal; its count dimension named.
string[] CircularPattern(string handle, string name, string axis, string seedHandle, int count, string countDim)
{
    var axisName = handles.TryGetValue(axis, out var a) ? a as string : null;
    var seedRecord = Record(seedHandle);
    var seed = seedRecord != null && seedRecord.TryGetValue("feature", out var s) ? s as string : null;
    if (axisName == null || string.IsNullOrEmpty(seed))
        throw R($"The pattern {name} needs the axis {axis} and the feature {seedHandle} first.");
    SelectFeature(ByName(axisName), false, 1);
    SelectFeature(ByName(seed), true, 4);
    var manager = C("FeatureManager", () => doc.FeatureManager);
    var made = C("FeatureCircularPattern5", () => manager.FeatureCircularPattern5(count, 2 * Math.PI, false, "NULL", false, true, false, false, false, false, 1, 0, "NULL", false),
        count, 2 * Math.PI, false, "NULL", false, true, false, false, false, false, 1, 0.0, "NULL", false);
    Clear();
    if (made == null)
        throw R($"FeatureCircularPattern5 would not pattern {seed} {count} times about {axisName}.");
    var kept = Rename(made, name);
    var dim = NameByValue(made, count, countDim, "count", new List<string>());
    handles[handle] = new Dictionary<string, object> { ["feature"] = kept };
    return new[] { kept, dim };
}

// A text custom property, added or replaced (Add3, swCustomInfoText 30, swCustomPropertyReplaceValue 2) and read
// back with Get6.
void SetProperty(string name, string value)
{
    var extension = C("Extension", () => doc.Extension);
    var manager = C("CustomPropertyManager", () => extension.get_CustomPropertyManager(""), "");
    if (manager == null)
        throw R($"{Title()} has no custom property manager.");
    C("Add3", () => manager.Add3(name, 30, value, 2), name, 30, value, 2);
    string kept = null, resolved = null;
    bool wasResolved = false, linked = false;
    var entry = Entry("invoke", "Get6", new object[] { name, false, "", "", false, false });
    var started = System.Diagnostics.Stopwatch.GetTimestamp();
    try
    {
        entry["result"] = manager.Get6(name, false, out kept, out resolved, out wasResolved, out linked);
        entry["ms"] = Ms(started);
        entry["error"] = null;
        entry["out"] = new Dictionary<string, object> { ["2"] = kept, ["3"] = resolved, ["4"] = wasResolved, ["5"] = linked };
    }
    catch (Exception x) when (!(x is OperationCanceledException))
    {
        entry["ms"] = Ms(started);
        entry["error"] = Err(x);
        throw new ApplicationException(ComSentence("Get6", x), x);
    }
    if (kept != value)
        throw R($"The custom property {Q(name)} reads back {Q(kept)}, not {Q(value)}.");
}

// rebuild: a part is ForceRebuild3(False) (swcom.rebuild_call), after CommandInProgress is restored.
bool Rebuild()
{
    var type = C("GetType", () => ((IModelDoc2)doc).GetType());
    if (type != 1)
        throw R($"The build's document is of type {type}, and the M0 trial rebuilds a part only.");
    return C("ForceRebuild3", () => doc.ForceRebuild3(false), false);
}
