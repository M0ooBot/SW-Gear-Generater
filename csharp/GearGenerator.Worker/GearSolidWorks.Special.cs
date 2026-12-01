using System.Runtime.InteropServices;
using GearGenerator.Jobs;
using SwSketchPoint = SolidWorks.Interop.sldworks.SketchPoint;

namespace GearGenerator.Worker;

// The part features beyond a plain spur (PLAN-MCP M1): a plane offset from a plane, a plane square to a sketch line,
// a twisted sweep cut, a body mirrored and merged, a revolve about a sketch line, a cut lofted through sections.
// Each member is a port of the swcom.Session member of the same name, call for call, on the early-bound 2024 interop:
// the same members in the same order, the same selection marks and arguments, the same refusals as sentences. Each
// route is the one Python measured on SolidWorks 2026 (34.0.0) and confirmed on 2024 (32.5.0) by probe tier 2
// (probe/results/sw2024/latest.json, revision 32.5.0: ref_plane_offset, sweep_twist, sweep_twist_link, sweep_cut_ends,
// mirror_body_merge, revolve, loft_cut_sections, ref_plane_normal all "pass"), and by tier 5's 2024 end-to-end builds
// of the helical and herringbone kinds (helical_end_to_end) and the bevel (bevel_end_to_end), same file, all "pass".
// None of it is yet proven in C# (PLAN-MCP §2.7): each is proven on a version when a C# equivalence build that calls
// it passes there.
//
// Where early binding cannot say what pywin32 said, the difference is named where it is made:
//   - A typed null: Python passes VARIANT(VT_DISPATCH, None) for an absent component (swcom._null_dispatch). An
//     interop parameter typed object is given new DispatchWrapper(null), which marshals as that same VT_DISPATCH
//     null; a bare C# null would go as VT_EMPTY. A parameter typed as an interface (SelectByID2's Callout) takes a
//     plain null, which is a null interface pointer either way. The call log records both as a plain null, as the
//     M0 trial does, so the two logs diff equal.
//   - IPartDoc members: Python reaches GetBodies2 on the document's dispatch; early binding casts the document to
//     PartDoc (a QueryInterface), logged under the same member name.
//   - A reverse that fails after AccessSelections (the put or ModifyDefinition throws, or ModifyDefinition answers
//     false) leaves the definition's selections accessed; the C# releases them (ReleaseSelectionAccess), a call
//     Python does not make, on those failures only.
partial class GearSolidWorks
{
    // -- findings (findings.py's names; the probe each came from is in findings.py beside the Python constant)

    /// <summary>swRefPlaneReferenceConstraint_Distance (findings.REF_PLANE_DISTANCE; probe ref_plane_offset).</summary>
    private const int SpecialRefPlaneDistance = 8;
    /// <summary>swRefPlaneReferenceConstraint_OptionFlip (findings.REF_PLANE_FLIP): unflipped is +d on the plane's
    /// normal, flipped −d, on both versions.</summary>
    private const int SpecialRefPlaneFlip = 256;
    /// <summary>swRefPlaneReferenceConstraint_Perpendicular (findings.REF_PLANE_PERPENDICULAR; probe ref_plane_normal).</summary>
    private const int SpecialRefPlanePerpendicular = 2;
    /// <summary>swRefPlaneReferenceConstraint_Coincident (findings.REF_PLANE_COINCIDENT).</summary>
    private const int SpecialRefPlaneCoincident = 4;
    /// <summary>swTwistControlConstantTwistAlongPath (findings.TWIST_CONSTANT_ALONG_PATH; probe sweep_twist).</summary>
    private const int SpecialTwistConstantAlongPath = 8;
    /// <summary>swSweepDirection1 (findings.SWEEP_DIRECTION).</summary>
    private const int SpecialSweepDirection = 0;
    private const int SpecialSweepProfileMark = 1;   // findings.SWEEP_PROFILE_MARK
    private const int SpecialSweepPathMark = 4;      // findings.SWEEP_PATH_MARK
    private const int SpecialRevolveAxisMark = 16;   // findings.REVOLVE_AXIS_MARK (probe revolve)
    private const string SpecialRevolveType = "Revolution";   // findings.REVOLVE_TYPE
    private const int SpecialLoftProfileMark = 1;    // findings.LOFT_PROFILE_MARK (probe loft_cut_sections)
    private const string SpecialLoftCutType = "BlendCut";     // findings.LOFT_CUT_TYPE
    private const int SpecialMirrorPlaneMark = 2;    // findings.MIRROR_PLANE_MARK (probe mirror_body_merge)
    private const int SpecialMirrorBodyMark = 256;   // findings.MIRROR_BODY_MARK

    /// <summary>VARIANT(VT_DISPATCH, None): swcom._null_dispatch, for an interop parameter typed object.</summary>
    private static DispatchWrapper SpecialNullDispatch() => new(null);

    /// <summary>The document's FeatureManager, logged as Python's call(doc, "FeatureManager"). Named apart from the
    /// interface's read-back Features().</summary>
    private FeatureManager FeatureManagerOf() => Call("FeatureManager", () => doc.FeatureManager);

    // -- planes

    /// <summary>swcom.Session._select_made_plane under findings.AXIS_PLANE_SELECT_ROUTE "Select2 on the feature found
    /// by name" (probe tier 7 axis_through_named_planes: all three routes made the axis on 2026 and 2024; the finding
    /// names this one), and open_sketch's selection of a plane this build made (a RefPlane or a RefPlaneNormal, whose
    /// handle holds its kept name). The feature found by name, selected by IFeature.Select2 at the mark given (and
    /// SelectByID2 "PLANE" after it, as every feature selection falls back). Returns the plane's name.</summary>
    private string SelectMadePlane(string planeHandle, bool append, int mark)
    {
        var name = handles.TryGetValue(planeHandle, out var held) ? held as string : null;
        if (name == null)
            throw Refuse($"The plane {Q(planeHandle)} has not been made in this build.");
        SelectFeature(ByName(name), append, mark);
        return name;
    }

    /// <summary>swcom.Session.ref_plane: a plane parallel to the Nth reference plane in tree order, offset (mm) from it,
    /// by InsertRefPlane(8 | flip 256, d, 0, 0, 0, 0); renamed, and its one dimension (the offset, D1 by default)
    /// found by its value and named. Returns the kept name and the offset dimension's kept name.</summary>
    public KeptWithDimension RefPlane(string handle, string name, int plane, double offset, bool flip, string offsetDim)
    {
        Step($"ref_plane {handle}");
        var before = TopNames();
        SelectPlane(plane, false, 0);
        var metres = M(offset);
        var constraint = SpecialRefPlaneDistance | (flip ? SpecialRefPlaneFlip : 0);
        var manager = FeatureManagerOf();
        var made = Call("InsertRefPlane", () => manager.InsertRefPlane(constraint, metres, 0, 0, 0, 0),
            constraint, metres, 0, 0.0, 0, 0.0);
        Clear();
        if (made == null)
            throw Refuse($"InsertRefPlane would not make {name} {SpecialText.G(offset)} mm from plane {plane}.");
        var feature = MadeSince(before, "RefPlane", "InsertRefPlane");
        var kept = Rename(feature, name);
        var dim = NameByValue(feature, metres, offsetDim, "offset", new List<string>());
        handles[handle] = kept;
        // Kept too for AXIS_PLANE_SELECT_ROUTE "Select2 on what InsertRefPlane returned"; handles holds the name,
        // which OpenSketch, CircularPattern and MirrorBody read as a string.
        planeObjects[handle] = made;
        return new KeptWithDimension(kept, dim);
    }

    /// <summary>swcom.Session.ref_plane_normal: a plane square to a closed sketch's line through a point on it. The
    /// line at mark 0 ("LineN@Sketch", EXTSKETCHSEGMENT), the point by its model location at mark 1
    /// (EXTSKETCHPOINT), InsertRefPlane(perpendicular 2, 0, coincident 4, 0, 0, 0). The plane has no dimension of
    /// its own: it follows the line. Returns the kept name.</summary>
    public string RefPlaneNormal(string handle, string name, string line, string point)
    {
        Step($"ref_plane_normal {handle}");
        SelectSegment(line, false, 0);
        SelectSketchPoint(point, true, 1);
        var before = TopNames();
        var manager = FeatureManagerOf();
        var made = Call("InsertRefPlane",
            () => manager.InsertRefPlane(SpecialRefPlanePerpendicular, 0, SpecialRefPlaneCoincident, 0, 0, 0),
            SpecialRefPlanePerpendicular, 0.0, SpecialRefPlaneCoincident, 0.0, 0, 0.0);
        Clear();
        if (made == null)
            throw Refuse($"InsertRefPlane would not make {name} square to {line} through {point}.");
        var kept = Rename(MadeSince(before, "RefPlane", "InsertRefPlane"), name);
        handles[handle] = kept;
        return kept;
    }

    // -- features

    /// <summary>swcom.Session.sweep_cut: the profile sketch at mark 1 and the path sketch at mark 4,
    /// InsertCutSwept5 (22 arguments) with constant twist along the path and the twist in radians; renamed, its
    /// one dimension (the twist, in radians) found by its value and named before the definition is touched. The
    /// other hand is ISweepFeatureData.D1ReverseTwistDir through GetDefinition, AccessSelections(doc, null) and
    /// ModifyDefinition(data, doc, null): a negative twist turns the same way as a positive one (probe sweep_twist,
    /// 2026 and 2024). Returns the kept name and the twist dimension's kept name.</summary>
    public KeptWithDimension SweepCut(string handle, string profile, string path, string name, double twist, bool reverse,
        string twistDim)
    {
        Step($"sweep_cut {handle}");
        SelectFeature(SketchFeature(profile), false, SpecialSweepProfileMark);
        SelectFeature(SketchFeature(path), true, SpecialSweepPathMark);
        var angle = Rad(twist);
        var before = TopNames();
        var manager = FeatureManagerOf();
        var made = Call("InsertCutSwept5",
            () => manager.InsertCutSwept5(false, false, SpecialTwistConstantAlongPath, false, false, 0, 0, false, 0, 0,
                0, 0, true, true, angle, true, false, false, false, false, 0, SpecialSweepDirection),
            false, false, SpecialTwistConstantAlongPath, false, false, 0, 0, false, 0.0, 0.0, 0, 0, true, true, angle,
            true, false, false, false, false, 0.0, SpecialSweepDirection);
        Clear();
        if (made == null)
            throw Refuse($"InsertCutSwept5 would not sweep {profile} along {path} as {name}.");
        var feature = MadeSince(before, "SweepCut", "InsertCutSwept5");
        var kept = Rename(feature, name);
        var dim = NameByValue(feature, angle, twistDim, "twist", new List<string>());
        if (reverse)
            ReverseTwist(feature, kept);
        handles[handle] = new Dictionary<string, object> { ["feature"] = kept };
        return new KeptWithDimension(kept, dim);
    }

    /// <summary>The sweep's other hand: D1ReverseTwistDir set through the feature's definition (findings
    /// TWIST_REVERSE_ROUTE).</summary>
    private void ReverseTwist(Feature feature, string kept)
    {
        var data = Call<object?>("GetDefinition", () => feature.GetDefinition());
        if (data is not ISweepFeatureData sweep)
            throw Refuse($"The definition of {kept} ({Tn(feature)}) could not be opened to reverse its twist.");
        var accessed = Call("AccessSelections", () => sweep.AccessSelections(doc, SpecialNullDispatch()), doc, null);
        if (!accessed)
            throw Refuse($"The definition of {kept} ({Tn(feature)}) could not be opened to reverse its twist.");
        bool modified;
        try
        {
            Put("D1ReverseTwistDir", true, () => sweep.D1ReverseTwistDir = true);
            modified = Call("ModifyDefinition", () => feature.ModifyDefinition(sweep, doc, SpecialNullDispatch()),
                sweep, doc, null);
        }
        catch (SolidWorksRefusalException)
        {
            ReleaseDefinition(sweep);
            throw;
        }
        if (!modified)
        {
            ReleaseDefinition(sweep);
            throw Refuse($"ModifyDefinition would not reverse the twist of {kept} ({Tn(feature)}).");
        }
    }

    /// <summary>After the put or ModifyDefinition failed, or ModifyDefinition answered false: the definition's
    /// selections released, so the part is not left with them accessed. A C#-only call, on those failures only; a
    /// release that fails changes nothing about the step's own sentence.</summary>
    private void ReleaseDefinition(ISweepFeatureData sweep)
    {
        try { Invoke("ReleaseSelectionAccess", () => sweep.ReleaseSelectionAccess()); }
        catch (Exception x) when (x is not OperationCanceledException && gone is null) { }
    }

    /// <summary>swcom.Session.mirror_body: the part's one solid body mirrored about a plane this build made and
    /// merged. The plane at mark 2, the body at mark 256 through a SelectData, InsertMirrorFeature2(True, False,
    /// True, False, 0): one body of twice the volume (probe mirror_body_merge; the body at mark 1 mirrored nothing,
    /// on both versions). Returns the kept name.</summary>
    public string MirrorBody(string handle, string name, string plane)
    {
        Step($"mirror_body {handle}");
        var planeName = handles.TryGetValue(plane, out var held) ? held as string : null;
        if (planeName == null)
            throw Refuse($"The mirror {name} needs the plane {plane} first.");
        var bodies = SpecialObjects(Call<object?>("GetBodies2", () => ((PartDoc)doc).GetBodies2(0, true), 0, true));
        if (bodies.Length != 1)
            throw Refuse($"The mirror {name} needs exactly one solid body; the part has {bodies.Length}.");
        SelectFeature(ByName(planeName), false, SpecialMirrorPlaneMark);
        var selection = Call("SelectionManager", () => (SelectionMgr)doc.SelectionManager);
        var data = Call("CreateSelectData", () => selection.CreateSelectData());
        if (data == null)
            throw Refuse($"The body could not be selected to mirror {Where()}.");
        Put("Mark", SpecialMirrorBodyMark, () => data.Mark = SpecialMirrorBodyMark);
        var beforeCount = Selected();
        if (bodies[0] is not Body2 body
            || !Call("Select2", () => body.Select2(true, data), true, data)
            || Selected() <= beforeCount)
            throw Refuse($"The body could not be selected to mirror {Where()}.");
        var before = TopNames();
        var manager = FeatureManagerOf();
        var made = Call("InsertMirrorFeature2", () => manager.InsertMirrorFeature2(true, false, true, false, 0),
            true, false, true, false, 0);
        Clear();
        if (made == null)
            throw Refuse($"InsertMirrorFeature2 would not mirror the body about {planeName}.");
        var kept = Rename(MadeSince(before, "MirrorSolid", "InsertMirrorFeature2"), name);
        handles[handle] = new Dictionary<string, object> { ["feature"] = kept };
        return kept;
    }

    /// <summary>swcom.Session.revolve: a closed sketch revolved a full turn about one of its own lines, merged. The
    /// sketch, then the line at mark 16 ("LineN@Sketch", EXTSKETCHSEGMENT), FeatureRevolve2 (20 arguments, the
    /// angle 2π radians). With a second centreline in the sketch the one meant must be selected (probe revolve, both
    /// versions). Returns the kept name.</summary>
    public string Revolve(string handle, string sketch, string name, string axis)
    {
        Step($"revolve {handle}");
        SelectFeature(SketchFeature(sketch), false, 0);
        SelectSegment(axis, true, SpecialRevolveAxisMark);
        var before = TopNames();
        var manager = FeatureManagerOf();
        var turn = 2.0 * Math.PI;
        var made = Call("FeatureRevolve2",
            () => manager.FeatureRevolve2(true, true, false, false, false, false, 0, 0, turn, 0, false, false, 0, 0, 0,
                0, 0, true, true, true),
            true, true, false, false, false, false, 0, 0, turn, 0.0, false, false, 0.0, 0.0, 0, 0.0, 0.0, true, true,
            true);
        Clear();
        if (made == null)
            throw Refuse($"FeatureRevolve2 would not revolve {sketch} about {axis} into {name}.");
        var kept = Rename(MadeSince(before, SpecialRevolveType, "FeatureRevolve2"), name);
        handles[handle] = new Dictionary<string, object> { ["feature"] = kept };
        return kept;
    }

    /// <summary>swcom.Session.loft_cut: a cut lofted through closed sketches, each at mark 1 in order,
    /// InsertCutBlend (12 arguments). Probe loft_cut_sections removed the frustum to 1e-4 and left one body, on both
    /// versions. Returns the kept name.</summary>
    public string LoftCut(string handle, string name, IReadOnlyList<string> profiles)
    {
        Step($"loft_cut {handle}");
        for (var position = 0; position < profiles.Count; position++)
            SelectFeature(SketchFeature(profiles[position]), position > 0, SpecialLoftProfileMark);
        var before = TopNames();
        var manager = FeatureManagerOf();
        var made = Call("InsertCutBlend",
            () => manager.InsertCutBlend(false, false, false, 1.0, 0, 0, false, 0, 0, 0, true, true),
            false, false, false, 1.0, 0, 0, false, 0.0, 0.0, 0, true, true);
        Clear();
        if (made == null)
            throw Refuse($"InsertCutBlend would not loft a cut through {string.Join(", ", profiles)} as {name}.");
        var kept = Rename(MadeSince(before, SpecialLoftCutType, "InsertCutBlend"), name);
        handles[handle] = new Dictionary<string, object> { ["feature"] = kept };
        return kept;
    }

    // -- selecting a closed sketch's line and a point of it (the bevel's sections)

    /// <summary>swcom.Session._select_segment: a line of a closed sketch by "LineN@Sketch" (the segment's GetName
    /// kept when it was drawn, and the sketch's kept name), SelectByID2 EXTSKETCHSEGMENT at the mark given, judged
    /// by the selection count.</summary>
    private void SelectSegment(string reference, bool append, int mark)
    {
        var record = Record(reference);
        var segment = record != null && record.TryGetValue("segment", out var s) ? s as string : null;
        var owner = record != null && record.TryGetValue("sketch", out var o) ? o as string : null;
        var ownerRecord = owner == null ? null : Record(owner);
        var sketch = ownerRecord != null && ownerRecord.TryGetValue("name", out var n) ? n as string : null;
        if (string.IsNullOrEmpty(segment) || string.IsNullOrEmpty(sketch))
            throw Refuse($"The line {Q(reference)} is not a line of a closed sketch this build made.");
        var before = append ? Selected() : 0;
        if (!append)
            Clear();
        var full = $"{segment}@{sketch}";
        var extension = Call("Extension", () => doc.Extension);
        if (!(Call("SelectByID2", () => extension.SelectByID2(full, "EXTSKETCHSEGMENT", 0, 0, 0, append, mark, null, 0),
                  full, "EXTSKETCHSEGMENT", 0.0, 0.0, 0.0, append, mark, null, 0)
              && Selected() > before))
            throw Refuse($"{full} could not be selected {Where()}.");
    }

    /// <summary>swcom.Session._select_sketch_point: an end of a closed sketch's line, selected by its location in
    /// model space (EXTSKETCHPOINT): the point's sketch coordinates taken through the sketch's
    /// ModelToSketchTransform.Inverse (probe ref_plane_normal).</summary>
    private void SelectSketchPoint(string reference, bool append, int mark)
    {
        var dot = reference.IndexOf('.');
        var handle = dot < 0 ? reference : reference.Substring(0, dot);
        var record = Record(handle);
        var owner = record != null && record.TryGetValue("sketch", out var o) ? o as string : null;
        var ownerRecord = owner == null ? null : Record(owner);
        var sketch = ownerRecord != null && ownerRecord.TryGetValue("sketch", out var k) ? k as Sketch : null;
        if (sketch == null)
            throw Refuse($"{Q(reference)} is not a point of a sketch this build made.");
        if (Entity(reference) is not SwSketchPoint point)
            throw Refuse($"{Q(reference)} is not a point of a sketch this build made.");
        var x = Call("X", () => point.X);
        var y = Call("Y", () => point.Y);
        var model = SpecialSketchToModel(sketch, x, y);
        var before = Selected();
        var extension = Call("Extension", () => doc.Extension);
        if (!(Call("SelectByID2",
                  () => extension.SelectByID2("", "EXTSKETCHPOINT", model[0], model[1], model[2], append, mark, null, 0),
                  "", "EXTSKETCHPOINT", model[0], model[1], model[2], append, mark, null, 0)
              && Selected() > before))
            throw Refuse($"The point {reference} could not be selected at its place {Where()}.");
    }

    /// <summary>A point of a sketch (metres, in the sketch's own frame) in model metres, through
    /// ModelToSketchTransform.Inverse's ArrayData: rotation rows 0–8, translation 9–11, scale 12.</summary>
    private double[] SpecialSketchToModel(Sketch sketch, double x, double y)
    {
        var transform = Call("ModelToSketchTransform", () => sketch.ModelToSketchTransform);
        if (transform == null)
            throw Refuse($"The sketch's transform could not be read {Where()}.");
        var inverse = Call("Inverse", () => transform.Inverse() as MathTransform);
        if (inverse == null)
            throw Refuse($"The sketch's transform could not be inverted {Where()}.");
        var d = SpecialDoubles(Call<object?>("ArrayData", () => inverse.ArrayData));
        if (d.Length < 12)
            throw Refuse($"The sketch's transform read {d.Length} numbers, not 13, {Where()}.");
        var scale = d.Length > 12 && d[12] != 0 ? d[12] : 1.0;
        return new[]
        {
            scale * (d[0] * x + d[3] * y) + d[9],
            scale * (d[1] * x + d[4] * y) + d[10],
            scale * (d[2] * x + d[5] * y) + d[11],
        };
    }

    // -- what COM hands back as an array

    /// <summary>A SAFEARRAY of objects as an array, an absent one as empty (Python: len(bodies or ())).</summary>
    private static object[] SpecialObjects(object? value) => value switch
    {
        null => Array.Empty<object>(),
        object[] objects => objects,
        Array array => array.Cast<object>().ToArray(),
        _ => new[] { value },
    };

    /// <summary>A SAFEARRAY of numbers as doubles; what is not a number makes the array empty, so the caller's own
    /// sentence says it could not be read.</summary>
    private static double[] SpecialDoubles(object? value)
    {
        if (value is double[] doubles)
            return doubles;
        if (value is not Array array)
            return Array.Empty<double>();
        var list = new List<double>();
        foreach (var item in array)
        {
            if (item is double or float or int or short or long or decimal)
                list.Add(Convert.ToDouble(item, CultureInfo.InvariantCulture));
            else
                return Array.Empty<double>();
        }
        return list.ToArray();
    }
}
