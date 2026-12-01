// The session, the document, the feature tree, selecting, equations and the rebuild: swcom.Session's
// begin_build / end_build, new_part (through the gate), _describe, _set_millimetres, _walk, _by_name, _top_names,
// _made_since, _rename, _select_feature, select_plane_by_order, _add_equation, equations, equation_values,
// detect_trig_units, rebuild; and the two scopes SW-Agent's Kit gives a created part in place of Python's raw
// toggle and CommandInProgress put (PLAN-MCP §2.2, F3).
//
// Provenance: M0's probe/csharp/spur/30_document.csx, 50_features.csx (Rebuild) and main_build.csx (the new part,
// Kit.Batch, Kit.Prefs.With, the preference reads) at a499a81; their calls, arguments and sentences unchanged.

using System.Runtime.ExceptionServices;
using System.Text.RegularExpressions;
using GearGenerator.Jobs;
using SwAgent;

namespace GearGenerator.Worker;

public sealed partial class GearSolidWorks : IGearSolidWorks
{
    private const int PartType = 1;                   // swDocumentTypes_e.swDocPART
    private const int UnitsLinear = 47;               // swUserPreferenceIntegerValue_e.swUnitsLinear (0: mm)
    private const int UnitSystem = 263;               // swUserPreferenceIntegerValue_e.swUnitSystem
    private const int UnitSystemMmgs = 5;             // swUnitSystem_e.swUnitSystem_MMGS
    private const int InputDimValOnCreate = 10;       // swUserPreferenceToggle_e.swInputDimValOnCreate (findings.INPUT_DIM_VAL_ON_CREATE)

    private string? revision;
    private IDisposable? batch;

    /// <summary>The user's swInputDimValOnCreate as read (never set) before, inside and after Kit's scope.</summary>
    internal Dictionary<string, object?> Preference { get; } = new(StringComparer.Ordinal);

    /// <summary>What SW-Agent's batch or preference scope said when it did not complete.</summary>
    internal List<string> KitProblems { get; } = [];

    /// <summary>What failed while the build was being put away (EndBuild): never a step's failure, always reported.</summary>
    internal List<string> EndProblems { get; } = [];

    // -- the session

    public string Revision => revision ??= InReadLog("connect", () => Call("RevisionNumber", () => app.RevisionNumber()));

    public void BeginBuild()
    {
        handles.Clear();
        planeObjects.Clear();
        openSketch = null;
        sketchSettingsChanged = false;
    }

    /// <summary>
    /// end_build: the registry is forgotten. Its COM objects are dropped, not Marshal.ReleaseComObject'd: an RCW is
    /// one per COM identity in the worker process, so SW-Agent's own Kit may hold the very same wrapper.
    /// After a failed step with OpenSketch's two SketchManager settings still changed, both are put back as
    /// CloseSketch puts them (M0's ResetSketchSettings: Python leaves them; these puts are the C#'s alone, on a
    /// failed build only). The sketch itself is left as the failed step left it.
    /// </summary>
    public void EndBuild()
    {
        try
        {
            // Nothing is put back on a SolidWorks that is gone or damaged: the puts could not reach it.
            if (sketchSettingsChanged && document is not null && gone is null)
            {
                sketchSettingsChanged = false;
                var saved = log.Phase;
                log.Phase = "putting the sketch settings back";
                try
                {
                    var manager = Call("SketchManager", () => doc.SketchManager);
                    Put("AddToDB", false, () => manager.AddToDB = false);
                    Put("DisplayWhenAdded", true, () => manager.DisplayWhenAdded = true);
                }
                catch (SolidWorksRefusalException x)
                {
                    EndProblems.Add("putting the sketch settings back: " + x.Message);
                }
                finally
                {
                    log.Phase = saved;
                }
            }
        }
        finally
        {
            handles.Clear();
            planeObjects.Clear();
            openSketch = null;
            // What comes after end_build is the read-back (part.build) or nothing (part.read): the read log.
            UseReadLog();
        }
    }

    // -- the document

    /// <summary>new_part: the gate made the part and hands it over as ctx.Document; described, set to mm.</summary>
    public DocumentInfo NewPart(string template)
    {
        if (template.Length != 0)
            throw Refuse("The plan names a part template, and one other than SolidWorks' default is refused for now (PLAN-MCP §8, decision 13).");
        Step("new part");
        log.Kit("ctx.Document", "SW-Agent's gate made the part (Python: GetDocumentTemplate, NewDocument)");
        if (document is null)
            throw Refuse("SW-Agent's gate gave the job no new part (ctx.Document is null).");
        var info = Describe(type => $"The gate's new document is of type {type}, not a part.");
        Millimetres(info.Title);
        return info;
    }

    /// <summary>
    /// The read's document, described; nothing opened, activated or selected. When the route supplies ctx.Document,
    /// that. A verified read (SW-Agent's read-only route) supplies none: it binds its one target into params.targets
    /// as SW-Agent's ReadScope resolved it (SDK 690c698, ReadScope.Resolve and VerifiedReadExecutor's Key):
    ///   - doc:&lt;title&gt; for an untitled document: the one open document with that title and no path, as M0's
    ///     probe/csharp/spur/main_read.csx found it on SolidWorks 2026 SP0 and 2024 SP5 (a499a81);
    ///   - a saved part's full Windows path, canonical: the one open document whose GetPathName is that path, compared
    ///     as Windows compares paths (full path, case-insensitive). SW-Agent has already required that exactly one
    ///     loaded document is that file; this finds it among the open documents the same way, and refuses if it does not
    ///     find exactly one.
    /// The walk is GetFirstDocument / GetTitle / GetNext (M0's); a saved target adds GetPathName on each document. No
    /// call changes a document, so the read stays inside what SW-Agent's comparison of every open document before and
    /// after the read allows. The user's other documents are bystanders: their titles and paths are not logged.
    /// The SolidWorks must be one a gear build supports (2024, revision 32, or newer), as part.build requires.
    /// </summary>
    public DocumentInfo UseDocument()
    {
        ReadStep("document");
        if (!PartBuild.MeetsMinimum(Revision))
        {
            throw Refuse($"Reading a gear part needs SolidWorks {Findings.MinimumMajor + Findings.YearOffset} or newer, " +
                         $"and this SolidWorks is revision {Revision}.");
        }
        if (document is not null)
        {
            log.Kit("ctx.Document", "SW-Agent bound the read's target document (Python: use_document)");
            return Describe(type => $"The read's document is of type {type}, not a part.");
        }
        var target = readTarget ?? "";
        var untitled = target.StartsWith("doc:", StringComparison.OrdinalIgnoreCase);
        log.Kit("params.targets", "SW-Agent's verified read bound the target as " +
            (untitled ? "doc:<title> (an untitled document)" : "a saved document's path") +
            ", not as ctx.Document; it is found among the open documents", untitled ? readTarget : "<the target's path>");
        if (target.Length == 0 || (untitled && target.Length == 4))
        {
            throw Refuse("SW-Agent gave the read no target document: neither ctx.Document nor one params.targets, " +
                         "doc:<title> or a saved part's path.");
        }
        string? path = null;
        if (!untitled)
        {
            path = WindowsFullPath(target)
                ?? throw Refuse($"The read's target {target} is neither doc:<title> nor a full Windows path to a saved part.");
        }
        var title = untitled ? target[4..] : "";
        var named = untitled ? title : target;

        ModelDoc2? open = null;
        var matches = 0;
        var next = Call("GetFirstDocument", () => (ModelDoc2?)app.GetFirstDocument());
        var walked = 0;
        while (next is not null && walked < 100000)
        {
            walked++;
            var current = next;
            bool match;
            if (untitled)
            {
                var walkedTitle = Call("GetTitle", () => current.GetTitle());
                match = walkedTitle == title;
                // An untitled target has no path; a saved document that shares its title is another document.
                if (match)
                    match = (Call("GetPathName", () => current.GetPathName()) ?? "").Length == 0;
                if (!match)
                    log.Entries[^1]["result"] = "<another document>";
            }
            else
            {
                var walkedPath = Call("GetPathName", () => current.GetPathName()) ?? "";
                match = walkedPath.Length > 0 && WindowsFullPath(walkedPath) is { } full &&
                        string.Equals(full, path, StringComparison.OrdinalIgnoreCase);
                log.Entries[^1]["result"] = match ? "<the target's path>" : "<another document>";
            }
            if (match)
            {
                matches++;
                open ??= current;
            }
            next = Call("GetNext", () => (ModelDoc2?)current.GetNext());
        }
        if (matches == 0)
        {
            throw Refuse(untitled
                ? $"No open untitled document is titled {title}, so there is nothing to read."
                : $"No open document is the saved part {named}, so there is nothing to read.");
        }
        if (matches > 1)
        {
            throw Refuse(untitled
                ? $"{matches} open untitled documents are titled {title}, so which one to read is not known."
                : $"{matches} open documents are the saved part {named}, so which one to read is not known.");
        }
        document = open;
        var info = Describe(type => $"The open document {named} is not a part.");
        if (!untitled && !string.Equals(WindowsFullPath(info.Path), path, StringComparison.OrdinalIgnoreCase))
            throw Refuse($"The document found as {named} now says its path is {info.Path}, so it is not read.");
        return info;
    }

    /// <summary>A fully qualified Windows path (drive letter or UNC) made full and without a trailing separator; null for
    /// any other text. Only text: no file is touched.</summary>
    internal static string? WindowsFullPath(string? text)
    {
        if (string.IsNullOrWhiteSpace(text) || text.StartsWith("doc:", StringComparison.OrdinalIgnoreCase))
            return null;
        var windows = text.Replace('/', '\\');
        if (!System.IO.Path.IsPathFullyQualified(windows))
            return null;
        try
        {
            return System.IO.Path.TrimEndingDirectorySeparator(System.IO.Path.GetFullPath(windows));
        }
        catch (Exception x) when (x is ArgumentException or NotSupportedException or System.IO.PathTooLongException)
        {
            return null;
        }
    }

    private DocumentInfo Describe(Func<int, string> notPart)
    {
        var title = Title();
        var path = Call("GetPathName", () => doc.GetPathName()) ?? "";
        // A saved part's path names a folder of the user's; the result carries it, the call log does not.
        if (path.Length > 0)
            log.Entries[^1]["result"] = "<the target's path>";
        var type = Call("GetType", () => ((IModelDoc2)doc).GetType());
        if (type != PartType)
            throw Refuse(notPart(type));
        return new DocumentInfo(title, path, type);
    }

    /// <summary>_set_millimetres: equations are in document units; MMGS set only when the part is not mm already.</summary>
    private void Millimetres(string title)
    {
        var extension = Call("Extension", () => doc.Extension);
        if (Call("GetUserPreferenceInteger", () => extension.GetUserPreferenceInteger(UnitsLinear, 0), UnitsLinear, 0) == 0)
            return;
        Call("SetUserPreferenceInteger", () => extension.SetUserPreferenceInteger(UnitSystem, 0, UnitSystemMmgs), UnitSystem, 0, UnitSystemMmgs);
        if (Call("GetUserPreferenceInteger", () => extension.GetUserPreferenceInteger(UnitsLinear, 0), UnitsLinear, 0) != 0)
            throw Refuse($"{title} could not be set to millimetres, so its equations would be wrong.");
    }

    // -- SW-Agent's two scopes for a created part (M0 proved them nested: batch outside, preference inside)

    /// <summary>
    /// set_rebuild_suppressed through Kit.Batch(document): true opens SW-Agent's batch (CommandInProgress on,
    /// journaled); false disposes it, which by SW-Agent's source runs its own EditRebuild3 (a rebuild Python does not
    /// make), fails on a new feature error and puts CommandInProgress back. Never a raw CommandInProgress put.
    /// </summary>
    public void SetRebuildSuppressed(bool suppressed)
    {
        var saved = log.Phase;
        log.Phase = "batch";
        try
        {
            if (suppressed)
            {
                if (batch is not null)
                    throw Refuse("SW-Agent's batch for the part is already open; rebuilds cannot be held off twice.");
                log.Kit("Kit.Batch", "CommandInProgress on for the batch, journaled (Python: put CommandInProgress True)");
                try
                {
                    batch = Kit.Batch(doc);
                }
                catch (Exception x) when (x is not OperationCanceledException and not SolidWorksRefusalException)
                {
                    NoteGone(x);
                    KitProblems.Add(x.Message);
                    throw Refuse("SW-Agent would not open a batch for the part: " + x.Message.Trim(), x);
                }
                return;
            }
            if (batch is null)
                return;
            log.Kit("Kit.Batch end", "Disposing SW-Agent's batch, which by its source runs EditRebuild3 (a rebuild Python does not make), fails on a new feature error and puts CommandInProgress back (Python: put CommandInProgress False)");
            var open = batch;
            batch = null;
            try
            {
                open.Dispose();
            }
            catch (Exception x) when (x is not OperationCanceledException)
            {
                NoteGone(x);
                KitProblems.Add(x.Message);
                throw Refuse("SW-Agent's batch for the new part did not complete: " + x.Message, x);
            }
        }
        finally
        {
            log.Phase = saved;
        }
    }

    /// <summary>
    /// The ops with swInputDimValOnCreate off, through Kit.Prefs.With (journaled, restored whatever happens;
    /// PLAN-MCP §8 decision 1: never a raw toggle). The user's preference is read, never set, before, inside and
    /// after, into the read log: the evidence that Kit kept the dialog away and put the preference back. What the
    /// ops throw passes through unchanged; what Kit itself throws is a refusal naming SW-Agent.
    /// </summary>
    public void WithDimensionDialogOff(Action ops)
    {
        ArgumentNullException.ThrowIfNull(ops);
        ReadPreference("before");
        Exception? fromOps = null;
        var saved = log.Phase;
        log.Phase = "batch";
        log.Kit("Kit.Prefs.With", "swInputDimValOnCreate off for the ops, journaled (Python: SetUserPreferenceToggle(10, False))", "swInputDimValOnCreate", false);
        try
        {
            Kit.Prefs.With(swUserPreferenceToggle_e.swInputDimValOnCreate, false, () =>
            {
                var steps = log.StepStart;
                var label = log.StepLabel;
                try
                {
                    ReadPreference("inside");
                    ops();
                }
                catch (Exception x)
                {
                    fromOps = x;
                    throw;
                }
                finally
                {
                    // The last step the ops began, as they left it (StoppedStep); none when they began no step.
                    var current = log.Current();
                    if (ReferenceEquals(log, Calls) && (current.Start != steps || current.Label != label))
                        opsLast = current;
                }
            });
            log.Phase = "batch";
            log.Kit("Kit.Prefs.With end", "swInputDimValOnCreate put back as it was (Python: SetUserPreferenceToggle(10, previous))");
        }
        catch (Exception x) when (fromOps is not null)
        {
            // The ops failed; if Kit failed too while putting the preference back, that is said, and the ops'
            // own exception is what the interpreter sees.
            if (!ReferenceEquals(x, fromOps))
            {
                NoteGone(x);
                KitProblems.Add(x.Message);
            }
            ExceptionDispatchInfo.Capture(fromOps).Throw();
        }
        catch (Exception x) when (x is not OperationCanceledException)
        {
            NoteGone(x);
            KitProblems.Add(x.Message);
            throw Refuse("SW-Agent's journaled scope for swInputDimValOnCreate did not complete: " + x.Message.Trim(), x);
        }
        finally
        {
            log.Phase = saved;
            ReadPreference("after");
        }
    }

    // The user's swInputDimValOnCreate, read (never set) into the read log; a read that fails is named, stops nothing.
    private void ReadPreference(string when)
    {
        try
        {
            Preference[when] = InReadLog("preference", () => Call("GetUserPreferenceToggle", () => app.GetUserPreferenceToggle(InputDimValOnCreate), InputDimValOnCreate));
        }
        catch (SolidWorksRefusalException x)
        {
            Preference[when] = x.Message;
        }
    }

    /// <summary>rebuild: a part is ForceRebuild3(False) (swcom.rebuild_call), after the batch is closed.</summary>
    public bool Rebuild()
    {
        Step("rebuild");
        var type = Call("GetType", () => ((IModelDoc2)doc).GetType());
        if (type != PartType)
            throw Refuse($"The build's document is of type {type}, and a part job rebuilds a part only.");
        return Call("ForceRebuild3", () => doc.ForceRebuild3(false), false);
    }

    // -- the feature tree

    private string Title() => Call("GetTitle", () => doc.GetTitle());

    private Feature? First() => Call("FirstFeature", () => (Feature?)doc.FirstFeature());

    private Feature? Next(Feature f) => Call("GetNextFeature", () => (Feature?)f.GetNextFeature());

    private string Nm(Feature f) => Call("Name", () => f.Name);

    /// <summary>_type_name: GetTypeName2, "?" when it will not say (naming a failure must not fail).</summary>
    private string Tn(Feature f)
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

    private string Rename(Feature f, string name)
    {
        Put("Name", name, () => f.Name = name);
        return Nm(f);
    }

    private int Selected()
    {
        var manager = Call("SelectionManager", () => (SelectionMgr)doc.SelectionManager);
        return Call("GetSelectedObjectCount2", () => manager.GetSelectedObjectCount2(-1), -1);
    }

    /// <summary>_selection_context: where a refused selection happened, so the log says rather than guesses.</summary>
    private string Where()
    {
        var active = Call("ActiveDoc", () => (ModelDoc2?)app.ActiveDoc);
        var activePart = active is null ? "no document" : SameObject(active, doc) ? "the target part" : "another document";
        return $"(in {Title()}, with {activePart} active and {Selected()} selected)";
    }

    /// <summary>
    /// _retry_select: Select2 and Select4 now and then answered False with nothing selected just after a document
    /// was made; a moment later the same call worked. Judged by the count, retried briefly.
    /// </summary>
    private bool Retry(Func<bool> attempt, int before)
    {
        for (var i = 0; i < 4; i++)
        {
            if (attempt() && Selected() > before)
                return true;
            cancel.ThrowIfCancellationRequested();
            Thread.Sleep(250);
        }
        return false;
    }

    private void Clear() => Invoke("ClearSelection2", () => doc.ClearSelection2(true), true);

    private void SelectFeature(Feature f, bool append, int mark)
    {
        if (!append)
            Clear();
        var before = Selected();
        if (Retry(() => Call("Select2", () => f.Select2(append, mark), append, mark), before))
            return;
        var type = Tn(f);
        var kind = type switch
        {
            "RefPlane" => "PLANE",
            "RefAxis" => "AXIS",
            "ProfileFeature" => "SKETCH",
            _ => "BODYFEATURE",
        };
        var name = Nm(f);
        var extension = Call("Extension", () => doc.Extension);
        if (Call("SelectByID2", () => extension.SelectByID2(name, kind, 0, 0, 0, append, mark, null, 0), name, kind, 0.0, 0.0, 0.0, append, mark, null, 0)
            && Selected() > before)
            return;
        throw Refuse($"{name} ({Tn(f)}) could not be selected by Select2 or SelectByID2 {Where()}.");
    }

    private List<Feature> Planes()
    {
        var found = new List<Feature>();
        var f = First();
        while (f is not null)
        {
            if (Tn(f) == "RefPlane")
                found.Add(f);
            f = Next(f);
        }
        return found;
    }

    /// <summary>select_plane_by_order: the Nth reference plane in tree order, never by its English name.</summary>
    private string SelectPlane(int index, bool append, int mark)
    {
        var planes = Planes();
        if (index < 1 || index > planes.Count)
            throw Refuse($"There is no reference plane {index}; the document has {planes.Count}.");
        SelectFeature(planes[index - 1], append, mark);
        return Nm(planes[index - 1]);
    }

    /// <summary>_by_name: a feature by name, one level under each feature too (an absorbed sketch sits there).</summary>
    private Feature ByName(string name)
    {
        var f = First();
        while (f is not null)
        {
            if (Nm(f) == name)
                return f;
            var parent = f;
            var child = Call("GetFirstSubFeature", () => (Feature?)parent.GetFirstSubFeature());
            while (child is not null)
            {
                if (Nm(child) == name)
                    return child;
                var current = child;
                child = Call("GetNextSubFeature", () => (Feature?)current.GetNextSubFeature());
            }
            f = Next(f);
        }
        throw Refuse($"No feature called {Q(name)} is in {Title()}.");
    }

    private List<string> TopNames()
    {
        var names = new List<string>();
        var f = First();
        while (f is not null)
        {
            names.Add(Nm(f));
            f = Next(f);
        }
        return names;
    }

    private Feature MadeSince(List<string> before, string type, string what)
    {
        var seen = new HashSet<string>(before, StringComparer.Ordinal);
        var made = new List<Feature>();
        var f = First();
        while (f is not null)
        {
            if (!seen.Contains(Nm(f)) && Tn(f) == type)
                made.Add(f);
            f = Next(f);
        }
        if (made.Count != 1)
            throw Refuse($"{what} added {made.Count} {type} features, so which one it is cannot be told.");
        return made[0];
    }

    // -- equations

    private EquationMgr EquationManager()
    {
        var manager = Call("GetEquationMgr", () => (EquationMgr?)doc.GetEquationMgr());
        return manager ?? throw Refuse($"{Title()} has no equation manager.");
    }

    /// <summary>_add_equation: Add2 (Add3 returned -1 on a one-configuration part), read back without spaces.</summary>
    private int AddEquation(string text)
    {
        var manager = EquationManager();
        var index = Call("Add2", () => manager.Add2(-1, text, true), -1, text, true);
        if (index < 0)
            throw Refuse($"The Equation Manager refused {text}: Add2 returned -1.");
        var read = Call("Equation", () => manager.get_Equation(index), index);
        if (read.Replace(" ", "", StringComparison.Ordinal) != text.Replace(" ", "", StringComparison.Ordinal))
            throw Refuse($"The Equation Manager holds {Q(read)} where {Q(text)} was added.");
        return index;
    }

    // equations.equation_text: "Name"= expression, the spacing the Equation Manager writes.
    private static string EqText(string name, string expression) => "\"" + name + "\"= " + expression;

    public int AddGlobalVariable(string name, string expression)
    {
        Step($"add_global_variable {name}");
        return AddEquation(EqText(name, expression));
    }

    public int LinkDimension(string dimension, string expression)
    {
        Step($"link_dimension {dimension}");
        return AddEquation(EqText(dimension, expression));
    }

    /// <summary>equations(): every equation's text and value, in order.</summary>
    public IReadOnlyList<EquationRow> Equations()
    {
        if (ReferenceEquals(log, Reads))
            ReadStep("equations");
        else
            Step("equations");
        return EquationRows();
    }

    private List<EquationRow> EquationRows()
    {
        var manager = EquationManager();
        var count = Call("GetCount", () => manager.GetCount());
        var list = new List<EquationRow>();
        for (var i = 0; i < count; i++)
        {
            var index = i;
            var text = Call("Equation", () => manager.get_Equation(index), index);
            var value = Call("Value", () => manager.get_Value(index), index);
            list.Add(new EquationRow(text, value));
        }
        return list;
    }

    /// <summary>equation_values: by name, with equations.split_equation; a text not "name"= expression passed over.</summary>
    public IReadOnlyDictionary<string, double> EquationValues()
    {
        if (ReferenceEquals(log, Reads))
            ReadStep("globals");
        else
            Step("equation_values");
        var values = new Dictionary<string, double>(StringComparer.Ordinal);
        foreach (var row in EquationRows())
        {
            var match = EquationName().Match(row.Text);
            if (match.Success)
                values[match.Groups[1].Value] = row.Value;
        }
        return values;
    }

    [GeneratedRegex("^\\s*\"([^\"]+)\"\\s*=\\s*(.*)$", RegexOptions.Singleline | RegexOptions.CultureInvariant)]
    private static partial Regex EquationName();

    /// <summary>detect_trig_units: add sin ( 90 ), read it, delete it.</summary>
    public string DetectTrigUnits()
    {
        Step("trig");
        var index = AddEquation("\"Gear Generator Trig Check\"= sin ( 90 )");
        var manager = EquationManager();
        double value;
        try
        {
            value = Call("Value", () => manager.get_Value(index), index);
        }
        finally
        {
            Call("Delete", () => manager.Delete(index), index);
        }
        if (Math.Abs(value - 1.0) < 1e-9)
            return "degrees";
        if (Math.Abs(value - Math.Sin(90.0)) < 1e-9)
            return "radians";
        throw Refuse($"sin ( 90 ) came to {Repr(value)}, which is neither degrees nor radians.");
    }
}
