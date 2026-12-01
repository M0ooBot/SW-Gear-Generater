// Gear Generator, PLAN-MCP phase M0: one plain spur gear built by C# through SW-Agent's sw_run_snippet, on the new part
// the gate made for the request (newDocument "part", agent-v1, agent-managed, params.preferences
// ["swInputDimValOnCreate"]). The job is params.job: the JSON of jobs/serialise.py (PLAN-MCP §2.3), one part.build of
// the strip's own spur plan. The files of probe/csharp/spur are joined in name order by probe/csharp/join_spur.py into
// one method body (F2: a snippet declares no types, so state is locals and helpers are local functions).
//
// It is a port of swbuild.build, _run, the part runners and _verify over swcom.Session's part members, call for call,
// with three changes only, each the gate's: the document is ctx.Document (the gate made it; NewPart makes nothing),
// the dimension dialog is kept away by Kit.Prefs.With (never a raw toggle), and CommandInProgress is held by
// Kit.Batch(ctx.Document), whose disposal runs its own EditRebuild3 and restores it; the build's ForceRebuild3 comes
// after that, so the part is rebuilt twice where Python rebuilds once. It never saves, opens or closes a document.
// Every COM member reached is one entry of the call log (PLAN-MCP §2.7 guard 1, swcom.CALL_LOG_FORMAT 1).

// -- state: one job, nothing kept between jobs
var app = ctx.Sw;
var doc = ctx.Document;
var clock = System.Diagnostics.Stopwatch.StartNew();
var calls = new List<object>();
var reads = new List<object>();
var log = calls;
var logProblems = new List<string>();
var member = "";
var phase = "";
// Python's _handles: a plan id -> the name an axis kept (string), or a record (a dictionary) for a sketch, an entity
// or a feature.
var handles = new Dictionary<string, object>();
string openSketch = null;
// Whether OpenSketch has put AddToDB true / DisplayWhenAdded false on the part's SketchManager and nothing has put them
// back yet (CloseSketch, OpenSketch's own refusal, or ResetSketchSettings after a failed step).
var sketchSettingsChanged = false;
var done = new List<string>();
var failures = new List<object>();
var checks = new List<string>();
var features = new List<string>();
var dimensions = new Dictionary<string, string>();
var manual = new List<string>();
var stoppedAt = "";
var trig = "";
var title = "";
var path = "";
var rebuilt = false;
var revision = "";
var timing = new Dictionary<string, object>();
var batchNotes = new List<string>();
var ci = System.Globalization.CultureInfo.InvariantCulture;
// The job, once read and held to its schema (20_job.csx).
var ops = new List<Dictionary<string, object>>();
var expectDegrees = new List<KeyValuePair<string, double>>();
var expectRadians = new List<KeyValuePair<string, double>>();
var tolerance = 0.0;
var requestKey = "";
var planKind = "";
var planRecipe = "";
