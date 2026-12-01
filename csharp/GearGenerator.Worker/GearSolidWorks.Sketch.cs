// Sketches: swcom.Session's open_sketch, close_sketch, sketch_status, sketch_circle, sketch_arc, sketch_line,
// sketch_point, sketch_equation_curve, _origin_point, _point_at, _entity, _select_entities, add_relation,
// _sketch_point_in_model and dimension. Lengths arrive in mm and go to SolidWorks in metres through M().
//
// Provenance: M0's probe/csharp/spur/40_sketch.csx and 30_document.csx (SketchStatus) at a499a81, built and compared
// on SolidWorks 2026 SP0 and 2024 SP5. Three additions, each ported from swcom and NOT yet run in C# on SolidWorks:
//   - OpenSketch on a plane this build made (PlaneRef.Id): swcom.open_sketch's _by_name + _select_feature, the same
//     members M0 proved for a base plane, on a RefPlane GearSolidWorks.Special made.
//   - SketchPoint: ISketchManager.CreatePoint (swcom.sketch_point). CreatePoint is in no C# call log yet.
//   - Entity("id.start"/"id.end"/"id.centre") on a sketch point is refused with swcom's sentence rather than cast.

using GearGenerator.Jobs;
using SwDimension = SolidWorks.Interop.sldworks.Dimension;
using SwSketchPoint = SolidWorks.Interop.sldworks.SketchPoint;

namespace GearGenerator.Worker;

public sealed partial class GearSolidWorks
{
    private const int FullyDefinedStatus = 3;

    private SketchManager Sketches() => Call("SketchManager", () => doc.SketchManager);

    /// <summary>open_sketch: on the Nth reference plane in tree order, or on a plane this build made, by its handle.</summary>
    public void OpenSketch(string handle, PlaneRef plane)
    {
        Step($"open_sketch {handle}");
        var before = TopNames();
        if (plane.Index is int index)
        {
            SelectPlane(index, false, 0);
        }
        else
        {
            var id = plane.Id ?? "";
            if (!handles.TryGetValue(id, out var kept) || kept is not string name)
                throw Refuse($"The plane {Q(id)} has not been made in this build.");
            SelectFeature(ByName(name), false, 0);
        }
        var manager = Call("SketchManager", () => doc.SketchManager);
        sketchSettingsChanged = true;
        Put("AddToDB", true, () => manager.AddToDB = true);
        Put("DisplayWhenAdded", false, () => manager.DisplayWhenAdded = false);
        Invoke("InsertSketch", () => manager.InsertSketch(true), true);
        var sketch = Call("ActiveSketch", () => (Sketch?)manager.ActiveSketch);
        Clear();
        if (sketch is null)
        {
            Put("AddToDB", false, () => manager.AddToDB = false);
            Put("DisplayWhenAdded", true, () => manager.DisplayWhenAdded = true);
            sketchSettingsChanged = false;
            throw Refuse($"InsertSketch would not open a sketch on plane {plane}.");
        }
        handles[handle] = new Dictionary<string, object> { ["before"] = before, ["sketch"] = sketch, ["dimensions"] = new List<string>() };
        openSketch = handle;
    }

    public string CloseSketch(string handle, string name)
    {
        Step($"close_sketch {handle}");
        var manager = Call("SketchManager", () => doc.SketchManager);
        Invoke("InsertSketch", () => manager.InsertSketch(true), true);
        Put("AddToDB", false, () => manager.AddToDB = false);
        Put("DisplayWhenAdded", true, () => manager.DisplayWhenAdded = true);
        sketchSettingsChanged = false;
        openSketch = null;
        // Python's self._handles[handle] raises KeyError here: a fault, not a refusal (the plan check rules it out).
        var record = Record(handle) ?? throw new KeyNotFoundException($"The sketch {handle} was never opened.");
        var kept = Rename(MadeSince((List<string>)record["before"], "ProfileFeature", "Closing the sketch"), name);
        record["name"] = kept;
        return kept;
    }

    /// <summary>sketch_status: GetConstrainedStatus, 2 under, 3 fully, 4 over (probe constrained_status).</summary>
    public int SketchStatus(string name)
    {
        if (ReferenceEquals(log, Reads))
            Step("read sketches");
        else
            Step($"sketch_status {name}");
        var f = ByName(name);
        var sketch = Call("GetSpecificFeature2", () => (Sketch)f.GetSpecificFeature2());
        return Call("GetConstrainedStatus", () => sketch.GetConstrainedStatus());
    }

    public void SketchCircle(string handle, Point2 centre, double radius, bool construction)
    {
        Step($"sketch_circle {handle}");
        var manager = Sketches();
        var entity = Call("CreateCircleByRadius", () => (SketchSegment?)manager.CreateCircleByRadius(M(centre.X), M(centre.Y), 0, M(radius)),
            M(centre.X), M(centre.Y), 0.0, M(radius));
        Keep(handle, entity, "a circle", []);
        if (construction)
            Put("ConstructionGeometry", true, () => entity!.ConstructionGeometry = true);
    }

    /// <summary>CreateArc: direction +1 is counter-clockwise from the start (probe sketch_entities).</summary>
    public void SketchArc(string handle, Point2 centre, Point2 start, Point2 end, int direction, bool construction)
    {
        Step($"sketch_arc {handle}");
        var manager = Sketches();
        var entity = Call("CreateArc", () => (SketchSegment?)manager.CreateArc(M(centre.X), M(centre.Y), 0, M(start.X), M(start.Y), 0, M(end.X), M(end.Y), 0, (short)direction),
            M(centre.X), M(centre.Y), 0.0, M(start.X), M(start.Y), 0.0, M(end.X), M(end.Y), 0.0, direction);
        Keep(handle, entity, "an arc", []);
        if (construction)
            Put("ConstructionGeometry", true, () => entity!.ConstructionGeometry = true);
    }

    public void SketchLine(string handle, Point2 start, Point2 end, bool construction)
    {
        Step($"sketch_line {handle}");
        var manager = Sketches();
        var entity = Call("CreateLine", () => (SketchSegment?)manager.CreateLine(M(start.X), M(start.Y), 0, M(end.X), M(end.Y), 0),
            M(start.X), M(start.Y), 0.0, M(end.X), M(end.Y), 0.0);
        // Its segment name and its sketch, so a feature made after the sketch is closed can select it by name
        // (swcom: probes revolve and ref_plane_normal; GearSolidWorks.Special reads both).
        var segment = "";
        if (entity is not null)
        {
            try
            {
                segment = Call("GetName", () => entity.GetName());
            }
            catch (SolidWorksRefusalException)
            {
                segment = "";
            }
        }
        Keep(handle, entity, "a line", new Dictionary<string, object> { ["sketch"] = openSketch ?? "", ["segment"] = segment });
        if (construction)
            Put("ConstructionGeometry", true, () => entity!.ConstructionGeometry = true);
    }

    /// <summary>sketch_point: CreatePoint (UNPROVEN in C#: in no C# call log yet).</summary>
    public void SketchPoint(string handle, Point2 at)
    {
        Step($"sketch_point {handle}");
        var manager = Sketches();
        var entity = Call("CreatePoint", () => (SwSketchPoint?)manager.CreatePoint(M(at.X), M(at.Y), 0), M(at.X), M(at.Y), 0.0);
        Keep(handle, entity, "a point", new Dictionary<string, object> { ["point"] = true });
    }

    /// <summary>_point_at: a curve's end as a sketch point of the open sketch, found by where it is.</summary>
    private object PointAt(Point2 at)
    {
        var sketch = (Sketch)Record(openSketch ?? "")!["sketch"];
        var points = Call("GetSketchPoints2", () => (object[]?)sketch.GetSketchPoints2()) ?? [];
        object? best = null;
        var distance = 1e-3;
        foreach (var p in points)
        {
            var point = (SwSketchPoint)p;
            var x = Call("X", () => point.X);
            var y = Call("Y", () => point.Y);
            var gap = Math.Sqrt(Math.Pow((x * 1000) - at.X, 2) + Math.Pow((y * 1000) - at.Y, 2));
            if (gap <= distance)
            {
                best = p;
                distance = gap;
            }
        }
        return best ?? throw Refuse($"No sketch point sits at ({F4(at.X)}, {F4(at.Y)}) mm.");
    }

    /// <summary>
    /// CreateEquationSpline2 with both ends locked, checked against where it should end: a broken expression makes
    /// nothing and raises nothing, so the ends are checked rather than the call trusted (probe curve_literal).
    /// </summary>
    public void SketchEquationCurve(string handle, string x, string y, string t1, string t2, Point2 start, Point2 end)
    {
        Step($"sketch_equation_curve {handle}");
        var manager = Sketches();
        var entity = Call("CreateEquationSpline2", () => (SketchSegment?)manager.CreateEquationSpline2(x, y, "", t1, t2, false, 0, 0, 0, true, true),
            x, y, "", t1, t2, false, 0.0, 0.0, 0.0, true, true)
            ?? throw Refuse($"SolidWorks would not make the curve {handle} from x = {x}, y = {y}.");
        var spline = (SketchSpline)entity;
        var points = Call("GetPoints2", () => (object[]?)spline.GetPoints2()) ?? [];
        if (points.Length == 0)
            throw Refuse($"The curve {handle} has no points.");
        var ends = new List<Point2>();
        foreach (var p in new[] { points[0], points[^1] })
        {
            var point = (SwSketchPoint)p;
            var px = Call("X", () => point.X);
            var py = Call("Y", () => point.Y);
            ends.Add(new Point2(px * 1000, py * 1000));
        }
        string[] labels = ["start", "end"];
        Point2[] wanted = [start, end];
        for (var i = 0; i < 2; i++)
        {
            if (Math.Sqrt(Math.Pow(wanted[i].X - ends[i].X, 2) + Math.Pow(wanted[i].Y - ends[i].Y, 2)) > 1e-3)
                throw Refuse($"The curve {handle} {labels[i]}s at ({F4(ends[i].X)}, {F4(ends[i].Y)}) mm, not at ({F4(wanted[i].X)}, {F4(wanted[i].Y)}) mm.");
        }
        // Its ends as sketch points, captured now: a line drawn later from the same spot has a point there too.
        var startPoint = PointAt(start);
        var endPoint = PointAt(end);
        handles[handle] = new Dictionary<string, object> { ["entity"] = entity, ["start"] = startPoint, ["end"] = endPoint, ["curve"] = true };
    }

    /// <summary>_origin_point: the part origin's sketch point, to relate to.</summary>
    private object Origin()
    {
        var f = First();
        while (f is not null)
        {
            if (Tn(f) == "OriginProfileFeature")
            {
                var origin = f;
                var sketch = Call("GetSpecificFeature2", () => (Sketch)origin.GetSpecificFeature2());
                var points = Call("GetSketchPoints2", () => (object[]?)sketch.GetSketchPoints2());
                if (points is { Length: > 0 })
                    return points[0];
            }
            f = Next(f);
        }
        throw Refuse("The part's origin has no sketch point to relate to.");
    }

    /// <summary>_entity: "origin", an entity by its plan id, or "id.start", "id.end", "id.centre".</summary>
    private object Entity(string reference)
    {
        if (reference == "origin")
            return Origin();
        var dot = reference.IndexOf('.', StringComparison.Ordinal);
        var handle = dot < 0 ? reference : reference[..dot];
        var part = dot < 0 ? "" : reference[(dot + 1)..];
        var record = Record(handle);
        if (record is null || !record.TryGetValue("entity", out var entity))
            throw Refuse($"Nothing called {Q(handle)} has been drawn in this build.");
        if (part.Length == 0)
            return entity;
        if (record.ContainsKey("curve") && part is "start" or "end")
            return record[part];
        if (part is not ("start" or "end" or "centre") || entity is SwSketchPoint)
            throw Refuse($"{Q(reference)} names no part of an entity this build knows.");
        if (part == "start")
            return Call("GetStartPoint2", () => entity is SketchLine line ? line.GetStartPoint2() : ((SketchArc)entity).GetStartPoint2());
        if (part == "end")
            return Call("GetEndPoint2", () => entity is SketchLine line ? line.GetEndPoint2() : ((SketchArc)entity).GetEndPoint2());
        return Call("GetCenterPoint2", () => ((SketchArc)entity).GetCenterPoint2());
    }

    private void SelectEntities(IReadOnlyList<string> references)
    {
        Clear();
        for (var i = 0; i < references.Count; i++)
        {
            var entity = Entity(references[i]);
            var before = Selected();
            var append = i > 0;
            if (Retry(() => Call("Select4", () => entity is SketchSegment segment ? segment.Select4(append, null) : ((SwSketchPoint)entity).Select4(append, null), append, null), before))
                continue;
            if (entity is SwSketchPoint point)
            {
                var x = Call("X", () => point.X);
                var y = Call("Y", () => point.Y);
                var extension = Call("Extension", () => doc.Extension);
                if (Call("SelectByID2", () => extension.SelectByID2("", "SKETCHPOINT", x, y, 0, append, 0, null, 0), "", "SKETCHPOINT", x, y, 0.0, append, 0, null, 0)
                    && Selected() > before)
                    continue;
            }
            throw Refuse($"{references[i]} could not be selected by Select4 or SelectByID2 {Where()}.");
        }
    }

    /// <summary>
    /// add_relation: SketchAddConstraints on the selection. A coincident between one point and itself already holds
    /// (an entity drawn from another's end shares that point), so it is skipped, not attempted.
    /// </summary>
    public string AddRelation(string kind, IReadOnlyList<string> refs)
    {
        Step($"add_relation {kind}");
        if (!Relations.TryGetValue(kind, out var constant))
            throw Refuse($"There is no verified constant for a {kind} relation.");
        if (kind == "coincident" && refs.Count == 2)
        {
            var a = Entity(refs[0]);
            var b = Entity(refs[1]);
            if (SameObject(a, b))
                return "already one point";
        }
        SelectEntities(refs);
        Invoke("SketchAddConstraints", () => doc.SketchAddConstraints(constant), constant);
        Clear();
        return "";
    }

    // findings.RELATIONS: the relation kinds a part's sketches use, with their verified constants.
    private static readonly Dictionary<string, string> Relations = new(StringComparer.Ordinal)
    {
        ["coincident"] = "sgCOINCIDENT",
        ["tangent"] = "sgTANGENT",
        ["symmetric"] = "sgSYMMETRIC",
        ["horizontal"] = "sgHORIZONTAL2D",
        ["fixed"] = "sgFIXED",
        ["equal"] = "sgSAMELENGTH",
        ["vertical"] = "sgVERTICAL2D",
    };

    /// <summary>_sketch_point_in_model: a point of the open sketch, in model metres, through the sketch's transform.</summary>
    private double[] SketchToModel(Point2 at)
    {
        var record = openSketch is null ? null : Record(openSketch);
        var x = M(at.X);
        var y = M(at.Y);
        if (record is null)
            return [x, y, 0.0];
        var sketch = (Sketch)record["sketch"];
        var transform = Call("ModelToSketchTransform", () => sketch.ModelToSketchTransform);
        var inverse = Call("Inverse", () => (MathTransform)transform.Inverse());
        var d = Call("ArrayData", () => (double[])inverse.ArrayData);
        var scale = d.Length > 12 && d[12] != 0 ? d[12] : 1.0;
        return
        [
            (scale * ((d[0] * x) + (d[3] * y))) + d[9],
            (scale * ((d[1] * x) + (d[4] * y))) + d[10],
            (scale * ((d[2] * x) + (d[5] * y))) + d[11],
        ];
    }

    /// <summary>dimension: AddDimension2 at a point given in the model's coordinates, then named and read back.</summary>
    public string Dimension(string name, IReadOnlyList<string> refs, Point2 at)
    {
        Step($"dimension {name}");
        SelectEntities(refs);
        var w = SketchToModel(at);
        var display = Call("AddDimension2", () => (DisplayDimension?)doc.AddDimension2(w[0], w[1], w[2]), w[0], w[1], w[2]);
        Clear();
        if (display is null)
            throw Refuse($"AddDimension2 would not dimension {string.Join(" and ", refs)} as {name}.");
        var dimension = Call("GetDimension2", () => (SwDimension)display.GetDimension2(0), 0);
        Put("Name", name, () => dimension.Name = name);
        var kept = Call("Name", () => dimension.Name);
        if (openSketch is not null)
            ((List<string>)Record(openSketch)!["dimensions"]).Add(kept);
        return kept;
    }
}
