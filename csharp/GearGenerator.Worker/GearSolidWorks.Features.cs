// Features: swcom.Session's insert_axis, _dimensions, _name_dimension_by_value, _sketch_feature, extrude,
// cut_extrude, circular_pattern and set_custom_property.
//
// Provenance: M0's probe/csharp/spur/50_features.csx at a499a81, built and compared on SolidWorks 2026 SP0 and
// 2024 SP5. One addition, ported from swcom.insert_axis and NOT yet run in C# on SolidWorks: an axis through a plane
// this build made (a PlaneRef.Id), selected by GearSolidWorks.Special's SelectMadePlane, the route
// findings.AXIS_PLANE_SELECT_ROUTE names ("Select2 on the feature found by name"); a base plane beside a made one
// is findings.AXIS_THROUGH_BASE_PLANE (True on both versions, measured by Python's probe tier 7).

using GearGenerator.Jobs;
using SwDimension = SolidWorks.Interop.sldworks.Dimension;

namespace GearGenerator.Worker;

public sealed partial class GearSolidWorks
{
    // swCustomInfoType_e.swCustomInfoText, swCustomPropertyAddOption_e.swCustomPropertyReplaceValue
    private const int CustomInfoText = 30;
    private const int CustomPropertyReplaceValue = 2;
    private const int EndThroughAllBoth = 9;        // findings.CUT_END_CONDITION: through all, both directions

    private FeatureManager FeatureMgr() => Call("FeatureManager", () => doc.FeatureManager);

    /// <summary>
    /// insert_axis: two planes selected in the order given (the order sets which way the axis points, so it is never
    /// changed here), InsertAxis2, the new RefAxis found and named.
    /// </summary>
    public string InsertAxis(string handle, string name, PlaneRef first, PlaneRef second)
    {
        Step($"insert_axis {handle}");
        var named = !first.IsIndex || !second.IsIndex;
        var before = TopNames();
        PlaneRef[] planes = [first, second];
        var labels = new List<string>();
        for (var i = 0; i < planes.Length; i++)
        {
            if (planes[i].Index is int index)
            {
                SelectPlane(index, i > 0, 0);
                labels.Add($"plane {index}");
            }
            else
            {
                labels.Add(SelectMadePlane(planes[i].Id ?? "", i > 0, 0));
            }
        }
        var made = Call("InsertAxis2", () => doc.InsertAxis2(true), true);
        Clear();
        if (!made)
        {
            throw Refuse(named
                ? $"InsertAxis2 would not make {name} from {labels[0]} and {labels[1]}."
                : $"InsertAxis2 would not make {name} from planes {first} and {second}.");
        }
        var kept = Rename(MadeSince(before, "RefAxis", "InsertAxis2"), name);
        handles[handle] = kept;
        return kept;
    }

    private List<SwDimension> FeatureDimensions(Feature f)
    {
        var found = new List<SwDimension>();
        var display = Call("GetFirstDisplayDimension", () => f.GetFirstDisplayDimension());
        var guard = 0;
        while (display is not null && guard < 500)
        {
            guard++;
            var current = display;
            found.Add(Call("GetDimension2", () => (SwDimension)((DisplayDimension)current).GetDimension2(0), 0));
            display = Call("GetNextDisplayDimension", () => f.GetNextDisplayDimension(current), current);
        }
        return found;
    }

    /// <summary>_name_dimension_by_value: the one dimension with this value, never assumed D1, named.</summary>
    private string NameByValue(Feature f, double value, string name, string what, List<string> ignore)
    {
        var matches = new List<SwDimension>();
        foreach (var d in FeatureDimensions(f))
        {
            if (Math.Abs(Call("SystemValue", () => d.SystemValue) - value) < 1e-9 && !ignore.Contains(Call("Name", () => d.Name)))
                matches.Add(d);
        }
        if (matches.Count != 1)
            throw Refuse($"{matches.Count} dimensions of {Nm(f)} have the {what}'s value, so which one is the {what} cannot be told.");
        Put("Name", name, () => matches[0].Name = name);
        return Call("Name", () => matches[0].Name);
    }

    private Feature SketchFeature(string handle)
    {
        var record = Record(handle);
        if (record is null || !record.TryGetValue("name", out var name))
            throw Refuse($"The sketch {Q(handle)} has not been closed and named.");
        return ByName((string)name);
    }

    /// <summary>extrude: a blind boss, FeatureExtrusion3 with the depth in metres; its depth dimension named.</summary>
    public KeptWithDimension Extrude(string handle, string sketch, string name, double depth, string depthDim)
    {
        Step($"extrude {handle}");
        SelectFeature(SketchFeature(sketch), false, 0);
        var metres = M(depth);
        var manager = FeatureMgr();
        var feature = Call("FeatureExtrusion3", () => (Feature?)manager.FeatureExtrusion3(true, false, false, 0, 0, metres, 0, false, false, false, false, 0, 0, false, false, false, false, true, true, true, 0, 0, false),
            true, false, false, 0, 0, metres, 0.0, false, false, false, false, 0.0, 0.0, false, false, false, false, true, true, true, 0, 0.0, false);
        Clear();
        if (feature is null)
            throw Refuse($"FeatureExtrusion3 would not extrude {sketch} into {name}.");
        var kept = Rename(feature, name);
        var record = Record(sketch);
        var ignore = record is not null && record.TryGetValue("dimensions", out var list) ? (List<string>)list : [];
        var dim = NameByValue(feature, metres, depthDim, "depth", ignore);
        handles[handle] = new Dictionary<string, object> { ["feature"] = kept };
        return new KeptWithDimension(kept, dim);
    }

    /// <summary>cut_extrude: through all, both directions (from the blank's own plane the default removed nothing).</summary>
    public string CutExtrude(string handle, string sketch, string name)
    {
        Step($"cut_extrude {handle}");
        SelectFeature(SketchFeature(sketch), false, 0);
        var manager = FeatureMgr();
        var feature = Call("FeatureCut4", () => (Feature?)manager.FeatureCut4(false, false, false, EndThroughAllBoth, EndThroughAllBoth, 0.01, 0.01, false, false, false, false, 0, 0, false, false, false, false, false, true, true, true, true, false, 0, 0, false, false),
            false, false, false, EndThroughAllBoth, EndThroughAllBoth, 0.01, 0.01, false, false, false, false, 0.0, 0.0, false, false, false, false, false, true, true, true, true, false, 0, 0.0, false, false);
        Clear();
        if (feature is null)
            throw Refuse($"FeatureCut4 would not cut {sketch} through the part as {name}.");
        var kept = Rename(feature, name);
        handles[handle] = new Dictionary<string, object> { ["feature"] = kept };
        return kept;
    }

    /// <summary>circular_pattern: the axis at mark 1, the feature at mark 4, 360 degrees equal; its count named.</summary>
    public KeptWithDimension CircularPattern(string handle, string name, string axis, string feature, int count, string countDim)
    {
        Step($"circular_pattern {handle}");
        var axisName = handles.TryGetValue(axis, out var a) ? a as string : null;
        var seedRecord = Record(feature);
        var seed = seedRecord is not null && seedRecord.TryGetValue("feature", out var s) ? s as string : null;
        if (axisName is null || string.IsNullOrEmpty(seed))
            throw Refuse($"The pattern {name} needs the axis {axis} and the feature {feature} first.");
        SelectFeature(ByName(axisName), false, 1);
        SelectFeature(ByName(seed), true, 4);
        var manager = FeatureMgr();
        var fullTurn = 2 * Math.PI;   // swcom passes 2 * math.pi, in radians already
        var made = Call("FeatureCircularPattern5", () => (Feature?)manager.FeatureCircularPattern5(count, fullTurn, false, "NULL", false, true, false, false, false, false, 1, 0, "NULL", false),
            count, fullTurn, false, "NULL", false, true, false, false, false, false, 1, 0.0, "NULL", false);
        Clear();
        if (made is null)
            throw Refuse($"FeatureCircularPattern5 would not pattern {seed} {count} times about {axisName}.");
        var kept = Rename(made, name);
        var dim = NameByValue(made, count, countDim, "count", []);
        handles[handle] = new Dictionary<string, object> { ["feature"] = kept };
        return new KeptWithDimension(kept, dim);
    }

    /// <summary>
    /// set_custom_property: a text custom property, added or replaced (Add3, swCustomInfoText 30,
    /// swCustomPropertyReplaceValue 2) and read back with Get6, whose four by-reference results are logged as "out".
    /// </summary>
    public void SetCustomProperty(string name, string value)
    {
        Step($"set_custom_property {name}");
        var extension = Call("Extension", () => doc.Extension);
        var manager = Call("CustomPropertyManager", () => (CustomPropertyManager?)extension.get_CustomPropertyManager(""), "")
            ?? throw Refuse($"{Title()} has no custom property manager.");
        Call("Add3", () => manager.Add3(name, CustomInfoText, value, CustomPropertyReplaceValue), name, CustomInfoText, value, CustomPropertyReplaceValue);
        string? kept = null;
        string? resolved = null;
        bool wasResolved = false, linked = false;
        cancel.ThrowIfCancellationRequested();
        RefuseIfGone("Get6");
        var entry = log.Entry("invoke", "Get6", [name, false, "", "", false, false]);
        var started = System.Diagnostics.Stopwatch.GetTimestamp();
        try
        {
            entry["result"] = manager.Get6(name, false, out kept, out resolved, out wasResolved, out linked);
            entry["ms"] = CallLog.Ms(started);
            entry["error"] = null;
            entry["out"] = new Dictionary<string, object?> { ["2"] = kept, ["3"] = resolved, ["4"] = wasResolved, ["5"] = linked };
        }
        catch (Exception x) when (x is not OperationCanceledException)
        {
            entry["ms"] = CallLog.Ms(started);
            entry["error"] = CallLog.Error(x);
            NoteGone(x);
            throw Refuse(ComSentence("Get6", x), x);
        }
        if (kept != value)
            throw Refuse($"The custom property {Q(name)} reads back {Q(kept)}, not {Q(value)}.");
    }
}
