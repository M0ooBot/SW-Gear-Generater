// -- sketches (swcom.Session: open_sketch, close_sketch, sketch_circle, sketch_arc, sketch_line,
// sketch_equation_curve, _origin_point, _point_at, _entity, _select_entities, add_relation, _sketch_point_in_model,
// dimension). Lengths arrive in mm and go to SolidWorks in metres, here and nowhere else.

Dictionary<string, object> Record(string handle) =>
    handles.TryGetValue(handle, out var r) && r is Dictionary<string, object> d ? d : null;

SketchManager Sketches() => C("SketchManager", () => doc.SketchManager);

void OpenSketch(string handle, int plane)
{
    var before = TopNames();
    SelectPlane(plane, false, 0);
    var manager = C("SketchManager", () => doc.SketchManager);
    sketchSettingsChanged = true;
    P("AddToDB", true, () => manager.AddToDB = true);
    P("DisplayWhenAdded", false, () => manager.DisplayWhenAdded = false);
    V("InsertSketch", () => manager.InsertSketch(true), true);
    var sketch = C("ActiveSketch", () => manager.ActiveSketch);
    Clear();
    if (sketch == null)
    {
        P("AddToDB", false, () => manager.AddToDB = false);
        P("DisplayWhenAdded", true, () => manager.DisplayWhenAdded = true);
        sketchSettingsChanged = false;
        throw R($"InsertSketch would not open a sketch on plane {plane}.");
    }
    handles[handle] = new Dictionary<string, object> { ["before"] = before, ["sketch"] = sketch, ["dimensions"] = new List<string>() };
    openSketch = handle;
}

string CloseSketch(string handle, string name)
{
    var manager = C("SketchManager", () => doc.SketchManager);
    V("InsertSketch", () => manager.InsertSketch(true), true);
    P("AddToDB", false, () => manager.AddToDB = false);
    P("DisplayWhenAdded", true, () => manager.DisplayWhenAdded = true);
    sketchSettingsChanged = false;
    openSketch = null;
    var record = Record(handle) ?? throw new KeyNotFoundException($"The sketch {handle} was never opened.");
    var kept = Rename(MadeSince((List<string>)record["before"], "ProfileFeature", "Closing the sketch"), name);
    record["name"] = kept;
    return kept;
}

// After a step failed with OpenSketch's two SketchManager settings still changed: both put back as CloseSketch puts
// them, so the new part is not left with them changed. Python leaves them (swcom open_sketch, close_sketch), so these
// are puts the C# alone makes, on a failed build only. The sketch itself is left as the failed step left it. A put
// that fails is one more failure, after the step's own; nothing else is tried.
void ResetSketchSettings()
{
    if (!sketchSettingsChanged)
        return;
    sketchSettingsChanged = false;
    var saved = phase;
    phase = "putting the sketch settings back";
    try
    {
        var manager = C("SketchManager", () => doc.SketchManager);
        P("AddToDB", false, () => manager.AddToDB = false);
        P("DisplayWhenAdded", true, () => manager.DisplayWhenAdded = true);
    }
    catch (Exception x) when (!(x is OperationCanceledException))
    {
        failures.Add(new object[] { phase, Said(x) });
    }
    finally { phase = saved; }
}

void Keep(string handle, object entity, string what, Dictionary<string, object> meta)
{
    if (entity == null)
        throw R($"SolidWorks would not draw {what} ({handle}).");
    meta["entity"] = entity;
    handles[handle] = meta;
}

void DrawCircle(string handle, double[] centre, double radius, bool construction)
{
    var manager = Sketches();
    var entity = C("CreateCircleByRadius", () => manager.CreateCircleByRadius(centre[0] / 1000, centre[1] / 1000, 0, radius / 1000),
        centre[0] / 1000, centre[1] / 1000, 0.0, radius / 1000);
    Keep(handle, entity, "a circle", new Dictionary<string, object>());
    if (construction)
        P("ConstructionGeometry", true, () => entity.ConstructionGeometry = true);
}

// CreateArc: direction +1 is counter-clockwise from the start.
void DrawArc(string handle, double[] centre, double[] start, double[] end, int direction, bool construction)
{
    var manager = Sketches();
    var entity = C("CreateArc", () => manager.CreateArc(centre[0] / 1000, centre[1] / 1000, 0, start[0] / 1000, start[1] / 1000, 0, end[0] / 1000, end[1] / 1000, 0, (short)direction),
        centre[0] / 1000, centre[1] / 1000, 0.0, start[0] / 1000, start[1] / 1000, 0.0, end[0] / 1000, end[1] / 1000, 0.0, direction);
    Keep(handle, entity, "an arc", new Dictionary<string, object>());
    if (construction)
        P("ConstructionGeometry", true, () => entity.ConstructionGeometry = true);
}

void DrawLine(string handle, double[] start, double[] end, bool construction)
{
    var manager = Sketches();
    var entity = C("CreateLine", () => manager.CreateLine(start[0] / 1000, start[1] / 1000, 0, end[0] / 1000, end[1] / 1000, 0),
        start[0] / 1000, start[1] / 1000, 0.0, end[0] / 1000, end[1] / 1000, 0.0);
    // Its segment name and its sketch, as swcom keeps them for a feature that selects the line by name later.
    var segment = "";
    if (entity != null)
    {
        try { segment = C("GetName", () => entity.GetName()); }
        catch (Exception x) when (!(x is OperationCanceledException)) { segment = ""; }
    }
    Keep(handle, entity, "a line", new Dictionary<string, object> { ["sketch"] = openSketch, ["segment"] = segment });
    if (construction)
        P("ConstructionGeometry", true, () => entity.ConstructionGeometry = true);
}

// _point_at: a curve's end as a sketch point, found by where it is.
object PointAt(double[] at)
{
    var sketch = (Sketch)Record(openSketch)["sketch"];
    var points = C("GetSketchPoints2", () => (object[])sketch.GetSketchPoints2()) ?? new object[0];
    object best = null;
    var distance = 1e-3;
    foreach (var p in points)
    {
        var point = (SketchPoint)p;
        var x = C("X", () => point.X);
        var y = C("Y", () => point.Y);
        var gap = Math.Sqrt(Math.Pow(x * 1000 - at[0], 2) + Math.Pow(y * 1000 - at[1], 2));
        if (gap <= distance)
        {
            best = p;
            distance = gap;
        }
    }
    if (best == null)
        throw R($"No sketch point sits at ({F4(at[0])}, {F4(at[1])}) mm.");
    return best;
}

// CreateEquationSpline2 with both ends locked, checked against where it should end: a broken expression makes
// nothing and raises nothing, so the ends are checked rather than the call trusted.
void DrawCurve(string handle, string x, string y, string t1, string t2, double[] start, double[] end)
{
    var manager = Sketches();
    var entity = C("CreateEquationSpline2", () => manager.CreateEquationSpline2(x, y, "", t1, t2, false, 0, 0, 0, true, true),
        x, y, "", t1, t2, false, 0.0, 0.0, 0.0, true, true);
    if (entity == null)
        throw R($"SolidWorks would not make the curve {handle} from x = {x}, y = {y}.");
    var points = C("GetPoints2", () => (object[])entity.GetPoints2()) ?? new object[0];
    if (points.Length == 0)
        throw R($"The curve {handle} has no points.");
    var ends = new List<double[]>();
    foreach (var p in new[] { points[0], points[points.Length - 1] })
    {
        var point = (SketchPoint)p;
        var px = C("X", () => point.X);
        var py = C("Y", () => point.Y);
        ends.Add(new[] { px * 1000, py * 1000 });
    }
    var labels = new[] { "start", "end" };
    var wanted = new[] { start, end };
    for (var i = 0; i < 2; i++)
    {
        if (Math.Sqrt(Math.Pow(wanted[i][0] - ends[i][0], 2) + Math.Pow(wanted[i][1] - ends[i][1], 2)) > 1e-3)
            throw R($"The curve {handle} {labels[i]}s at ({F4(ends[i][0])}, {F4(ends[i][1])}) mm, not at ({F4(wanted[i][0])}, {F4(wanted[i][1])}) mm.");
    }
    // Its ends as sketch points, captured now: a line drawn later from the same spot has a point there too.
    var startPoint = PointAt(start);
    var endPoint = PointAt(end);
    handles[handle] = new Dictionary<string, object> { ["entity"] = entity, ["start"] = startPoint, ["end"] = endPoint, ["curve"] = true };
}

object Origin()
{
    var f = First();
    while (f != null)
    {
        if (Tn(f) == "OriginProfileFeature")
        {
            var origin = f;
            var sketch = C("GetSpecificFeature2", () => (Sketch)origin.GetSpecificFeature2());
            var points = C("GetSketchPoints2", () => (object[])sketch.GetSketchPoints2());
            if (points != null && points.Length > 0)
                return points[0];
        }
        f = Next(f);
    }
    throw R("The part's origin has no sketch point to relate to.");
}

// _entity: "origin", an entity by its plan id, or "id.start", "id.end", "id.centre".
object Entity(string reference)
{
    if (reference == "origin")
        return Origin();
    var dot = reference.IndexOf('.');
    var handle = dot < 0 ? reference : reference.Substring(0, dot);
    var part = dot < 0 ? "" : reference.Substring(dot + 1);
    var record = Record(handle);
    if (record == null || !record.ContainsKey("entity"))
        throw R($"Nothing called {Q(handle)} has been drawn in this build.");
    var entity = record["entity"];
    if (part.Length == 0)
        return entity;
    if (record.ContainsKey("curve") && (part == "start" || part == "end"))
        return record[part];
    if (part == "start")
        return C("GetStartPoint2", () => entity is SketchLine line ? line.GetStartPoint2() : ((SketchArc)entity).GetStartPoint2());
    if (part == "end")
        return C("GetEndPoint2", () => entity is SketchLine line ? line.GetEndPoint2() : ((SketchArc)entity).GetEndPoint2());
    if (part == "centre")
        return C("GetCenterPoint2", () => ((SketchArc)entity).GetCenterPoint2());
    throw R($"{Q(reference)} names no part of an entity this build knows.");
}

bool SameObject(object a, object b)
{
    if (ReferenceEquals(a, b))
        return true;
    try
    {
        var pa = System.Runtime.InteropServices.Marshal.GetIUnknownForObject(a);
        var pb = System.Runtime.InteropServices.Marshal.GetIUnknownForObject(b);
        var same = pa == pb;
        System.Runtime.InteropServices.Marshal.Release(pa);
        System.Runtime.InteropServices.Marshal.Release(pb);
        return same;
    }
    catch (Exception) { return false; }
}

void SelectEntities(string[] references)
{
    Clear();
    for (var i = 0; i < references.Length; i++)
    {
        var entity = Entity(references[i]);
        var before = Selected();
        var append = i > 0;
        if (Retry(() => C("Select4", () => entity is SketchSegment segment ? segment.Select4(append, null) : ((SketchPoint)entity).Select4(append, null), append, null), before))
            continue;
        if (entity is SketchPoint point)
        {
            var x = C("X", () => point.X);
            var y = C("Y", () => point.Y);
            var extension = C("Extension", () => doc.Extension);
            if (C("SelectByID2", () => extension.SelectByID2("", "SKETCHPOINT", x, y, 0, append, 0, null, 0), "", "SKETCHPOINT", x, y, 0.0, append, 0, null, 0)
                && Selected() > before)
                continue;
        }
        throw R($"{references[i]} could not be selected by Select4 or SelectByID2 {Where()}.");
    }
}

// add_relation: SketchAddConstraints on the selection. A coincident between one point and itself already holds (an
// entity drawn from another's end shares that point), so it is skipped, not attempted.
string Relate(string kind, string[] references)
{
    if (!relations.TryGetValue(kind, out var constant))
        throw R($"There is no verified constant for a {kind} relation.");
    if (kind == "coincident" && references.Length == 2)
    {
        var a = Entity(references[0]);
        var b = Entity(references[1]);
        if (SameObject(a, b))
            return "already one point";
    }
    SelectEntities(references);
    V("SketchAddConstraints", () => doc.SketchAddConstraints(constant), constant);
    Clear();
    return "";
}

// _sketch_point_in_model: a point of the open sketch, in model metres, through the sketch's own transform.
double[] SketchToModel(double[] at)
{
    var record = openSketch == null ? null : Record(openSketch);
    var x = at[0] / 1000;
    var y = at[1] / 1000;
    if (record == null)
        return new[] { x, y, 0.0 };
    var sketch = (Sketch)record["sketch"];
    var transform = C("ModelToSketchTransform", () => sketch.ModelToSketchTransform);
    var inverse = C("Inverse", () => (MathTransform)transform.Inverse());
    var d = C("ArrayData", () => (double[])inverse.ArrayData);
    var scale = d.Length > 12 && d[12] != 0 ? d[12] : 1.0;
    return new[] { scale * (d[0] * x + d[3] * y) + d[9], scale * (d[1] * x + d[4] * y) + d[10], scale * (d[2] * x + d[5] * y) + d[11] };
}

// dimension: AddDimension2 at a point given in the model's coordinates, then named and read back.
string AddDimension(string name, string[] references, double[] at)
{
    SelectEntities(references);
    var w = SketchToModel(at);
    var display = C("AddDimension2", () => (DisplayDimension)doc.AddDimension2(w[0], w[1], w[2]), w[0], w[1], w[2]);
    Clear();
    if (display == null)
        throw R($"AddDimension2 would not dimension {string.Join(" and ", references)} as {name}.");
    var dimension = C("GetDimension2", () => display.GetDimension2(0), 0);
    P("Name", name, () => dimension.Name = name);
    var kept = C("Name", () => dimension.Name);
    if (openSketch != null)
        ((List<string>)Record(openSketch)["dimensions"]).Add(kept);
    return kept;
}
