// ==== section: head ====
// PLAN-MCP M0, step 1 (finding F3): one sketch with one dimension on the part SW-Agent's gate created for this request,
// with the dimension dialog kept away by the journaled swInputDimValOnCreate scope. Never a raw toggle: the preference
// changes only through Kit.Prefs.With, which the request declares in params.preferences. The body is a snippet (one
// method body, no types of its own); dimension_trial.py joins these sections and fills their markers.
var model = ctx.Document ?? throw new InvalidOperationException("The gate gave the snippet no created part (ctx.Document is null).");
var toggle = swUserPreferenceToggle_e.swInputDimValOnCreate;
var promptBefore = ctx.Sw.GetUserPreferenceToggle((int)toggle);
var batchBefore = ctx.Sw.CommandInProgress;
bool? promptInside = null, batchInside = null, promptAfterScope = null, batchAfterScope = null;
long dimensionMs = -1;
ctx.Log("dimension trial /*@VARIANT@*/: swInputDimValOnCreate " + promptBefore + ", CommandInProgress " + batchBefore);

// ==== section: scoped ====
// Both created-part scopes of SPEC/09 X3.4: the batch (CommandInProgress) around the preference scope.
using (Kit.Batch(ctx.Document!))
{
    Kit.Prefs.With(toggle, false, () =>
    {
        /*@DIMENSION@*/
    });
    promptAfterScope = ctx.Sw.GetUserPreferenceToggle((int)toggle);
    batchAfterScope = ctx.Sw.CommandInProgress;
}

// ==== section: prefs-only ====
// The preference scope alone, no batch: PLAN-MCP §2.2 asks what differs without it.
Kit.Prefs.With(toggle, false, () =>
{
    /*@DIMENSION@*/
});
promptAfterScope = ctx.Sw.GetUserPreferenceToggle((int)toggle);
batchAfterScope = ctx.Sw.CommandInProgress;

// ==== section: dimension ====
promptInside = ctx.Sw.GetUserPreferenceToggle((int)toggle);
batchInside = ctx.Sw.CommandInProgress;
if (promptInside != false)
    throw new InvalidOperationException("swInputDimValOnCreate still reads on inside Kit.Prefs.With; no dimension was made, so no dialog could open.");
/*@REQUIRE_BATCH@*/
model.ClearSelection2(true);
var plane = (Feature?)model.FirstFeature();
while (plane is not null && plane.GetTypeName2() != "RefPlane")
    plane = (Feature?)plane.GetNextFeature();
if (plane is null || !plane.Select2(false, 0))
    throw new InvalidOperationException("The new part has no selectable reference plane.");
var sketches = model.SketchManager;
sketches.InsertSketch(true);
try
{
    var line = sketches.CreateLine(0.010, 0.010, 0, 0.035, 0.010, 0);
    model.ClearSelection2(true);
    if (line is null || !line.Select4(false, null))
        throw new InvalidOperationException("The sketch line could not be selected.");
    ctx.Log("dimension trial: AddDimension2 next");
    var watch = System.Diagnostics.Stopwatch.StartNew();
    var made = model.AddDimension2(0.020, 0.025, 0);
    dimensionMs = watch.ElapsedMilliseconds;
    ctx.Log("dimension trial: AddDimension2 returned after " + dimensionMs + " ms");
    if (made is not DisplayDimension)
        throw new InvalidOperationException("AddDimension2 returned no display dimension.");
}
finally
{
    model.ClearSelection2(true);
    sketches.InsertSketch(true);
}

// ==== section: require-batch ====
if (batchInside != true)
    throw new InvalidOperationException("CommandInProgress reads off inside Kit.Batch; no dimension was made.");

// ==== section: measure ====
// Read back after every scope has closed: one sketch, one display dimension, 25 mm.
var sketch = (Feature?)model.FirstFeature();
while (sketch is not null && sketch.GetTypeName2() != "ProfileFeature")
    sketch = (Feature?)sketch.GetNextFeature();
if (sketch is null)
    throw new InvalidOperationException("The sketch is not in the feature tree after the scopes closed.");
var display = (DisplayDimension?)sketch.GetFirstDisplayDimension()
    ?? throw new InvalidOperationException("The sketch has no display dimension.");
if (sketch.GetNextDisplayDimension(display) is not null)
    throw new InvalidOperationException("The sketch has more than one display dimension.");
var dimension = (Dimension?)display.GetDimension2(0)
    ?? throw new InvalidOperationException("The display dimension has no dimension.");
ctx.SetResult(new
{
    variant = "/*@VARIANT@*/",
    // The created part as the act sees it, checked by dimension_trial.py against SW-Agent's receipt before the part is
    // named as the target of the read after the act.
    document = new { title = model.GetTitle(), path = model.GetPathName() },
    sketch = sketch.Name,
    dimension = new { metres = dimension.SystemValue, name = dimension.FullName, count = 1, milliseconds = dimensionMs },
    preference = new { before = promptBefore, inside = promptInside, afterScope = promptAfterScope, end = ctx.Sw.GetUserPreferenceToggle((int)toggle) },
    batch = new { before = batchBefore, inside = batchInside, afterPreferenceScope = batchAfterScope, end = ctx.Sw.CommandInProgress }
});

// ==== section: flags ====
// A read-only snippet after the act, scoped to the act's created part alone: SW-Agent resolves "doc:Title" only to one
// open untitled document and hands the resolved target in as the "targets" parameter. The read refuses unless that is
// exactly the part dimension_trial.py verified from the act's receipt; it reads the application's flags and nothing
// in the part.
var createdPart = ctx.Params.GetString("createdPart");
var targets = ctx.Params.GetFiles("targets");
if (targets.Count != 1 || !string.Equals(targets[0], createdPart, StringComparison.Ordinal))
    throw new InvalidOperationException("The read is not scoped to the created part alone; nothing was read.");
ctx.SetResult(new
{
    target = targets[0],
    prompt = ctx.Sw.GetUserPreferenceToggle((int)swUserPreferenceToggle_e.swInputDimValOnCreate),
    batch = ctx.Sw.CommandInProgress
});
