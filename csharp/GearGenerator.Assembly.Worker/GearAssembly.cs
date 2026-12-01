// IGearAssembly over the SolidWorks 2024 interop, early-bound (PLAN-MCP §4): the port of the swcom.Session members an
// assembly job uses. Each member says which Python member and which finding it follows; where SW-Agent's own C#
// (spike09, its X3 qualification) measured another member for the same thing, that is named too and NOT used: the
// findings this repository holds decide, and PLAN-MCP §2.7 settles any difference by an equivalence build.
//
// NONE OF THIS HAS RUN. No member below has been called from C# on SolidWorks 2024 or 2026 by this library. Under
// PLAN-MCP §2.7 each is proven on a version only when a C# build that calls it passes its equivalence there.
//
// Rules (PLAN-MCP §4): only ctx.Sw and the document SW-Agent's gate made or bound; nothing attached, launched, opened
// by path, saved or closed. No static state, no threads, no async. COM objects live in this instance for one job.
// Millimetres become metres in Frames (GearGenerator.Assembly) and here only through M(); degrees radians through
// MateRecipe.

using System.Runtime.InteropServices;
using GearGenerator.Jobs;
using SwAgent;
using GFrame = GearGenerator.Assembly.Frame;
using SwDimension = SolidWorks.Interop.sldworks.Dimension;

namespace GearGenerator.Assembly.Worker;

// The inspection members (IGearInspection, M4) are in GearAssembly.Inspection.cs.
public sealed partial class GearAssembly : IGearAssembly
{
    private const int UnitsLinear = 47;               // swUserPreferenceIntegerValue_e.swUnitsLinear (0: mm)
    private const int UnitSystem = 263;               // swUserPreferenceIntegerValue_e.swUnitSystem
    private const int UnitSystemMmgs = 5;             // swUnitSystem_e.swUnitSystem_MMGS
    private const int Mark = 1;                       // swcom._component_ref selects every mate side at mark 1

    // SW-Agent's ComErrors.IsDisconnect (SDK 690c698), HRESULT for HRESULT, and RPC_E_SERVERFAULT (ComErrors.ServerFault):
    // after one of these SolidWorks is gone or damaged, nothing more is sent to it, and the entry rethrows that COM
    // exception itself so SW-Agent reports sw_lost or marks SolidWorks faulted (the part worker's rule, Entries.cs).
    private static readonly uint[] Lost =
        [0x80010007, 0x8001000A, 0x80010108, 0x80010012, 0x800706BA, 0x800706BE, 0x800706BF, 0x80080005];
    private const uint ServerFault = 0x80010105;
    private static readonly uint[] Busy = [0x80010001, 0x8001010A];

    private readonly ISldWorks app;
    private readonly CancellationToken cancel;
    private readonly string? readTarget;
    private ModelDoc2? document;
    private IDisposable? batch;
    private string? revision;
    private int held;

    // swcom._handles, for this job: plan handle -> the component, its Name2 and its origin feature's name once read;
    // plan handle -> the name a mate kept; the AddMate5 status of each mate this job made, by its kept name.
    private readonly Dictionary<string, Component2> components = new(StringComparer.Ordinal);
    private readonly Dictionary<string, string> componentNames = new(StringComparer.Ordinal);
    private readonly Dictionary<string, string> origins = new(StringComparer.Ordinal);
    private readonly Dictionary<string, string> mates = new(StringComparer.Ordinal);
    private readonly Dictionary<string, Feature> temporaryMates = new(StringComparer.Ordinal);
    private readonly HashSet<string> unidentifiedMates = new(StringComparer.Ordinal);
    private readonly Dictionary<string, int> statuses = new(StringComparer.Ordinal);

    internal GearAssembly(ISldWorks app, ModelDoc2? document, AssemblyCallLog log, CancellationToken cancel,
                          string? readTarget = null)
    {
        this.app = app ?? throw new ArgumentNullException(nameof(app));
        this.document = document;
        Log = log ?? throw new ArgumentNullException(nameof(log));
        this.cancel = cancel;
        this.readTarget = readTarget;
    }

    internal AssemblyCallLog Log { get; }

    /// <summary>The COM exception by which SolidWorks was lost or faulted, the first time; null while it answers.</summary>
    internal Exception? SessionGone { get; private set; }

    /// <summary>The member that met <see cref="SessionGone"/>.</summary>
    internal string SessionGoneAt { get; private set; } = "";

    /// <summary>While a hold is open, no call checks the job's cancellation (IGearAssembly.HoldCancellation).</summary>
    public IDisposable HoldCancellation()
    {
        held++;
        Log.Kit("hold cancellation", $"the job's cancellation is not checked until the hold ends (depth {held})");
        return new Hold(this);
    }

    private sealed class Hold(GearAssembly owner) : IDisposable
    {
        private bool done;

        public void Dispose()
        {
            if (done)
                return;
            done = true;
            owner.held--;
            owner.Log.Kit("hold cancellation end", $"depth {owner.held}");
        }
    }

    private void CheckCancel()
    {
        if (held == 0)
            cancel.ThrowIfCancellationRequested();
    }

    private static COMException? GoneCause(Exception x)
    {
        for (var e = x; e is not null; e = e.InnerException)
        {
            if (e is COMException com && (Lost.Contains(unchecked((uint)com.HResult)) || unchecked((uint)com.HResult) == ServerFault))
                return com;
        }
        return null;
    }

    /// <summary>Refused before anything is sent once SolidWorks has been lost.</summary>
    private void RefuseWhenGone(string member)
    {
        if (SessionGone is not null)
            throw Refuse($"SolidWorks was lost or failed inside {SessionGoneAt}, so {member} was not sent to it.");
    }

    private void NoteGone(string member, Exception x)
    {
        if (SessionGone is null && GoneCause(x) is { } com)
        {
            SessionGone = com;
            SessionGoneAt = member;
        }
    }

    private ModelDoc2 Doc => document ?? throw Refuse("SW-Agent's gate gave the job no assembly (ctx.Document is null).");

    private AssemblyDoc Asm => (AssemblyDoc)Doc;

    // -- the session ----------------------------------------------------------------------------------------------

    public string Revision => revision ??= Call("RevisionNumber", () => app.RevisionNumber());

    public void BeginJob()
    {
        Log.Step = "begin";
        components.Clear();
        componentNames.Clear();
        origins.Clear();
        mates.Clear();
        temporaryMates.Clear();
        unidentifiedMates.Clear();
        statuses.Clear();
        attachmentFaces.Clear();
    }

    /// <summary>end_build: the registry is forgotten. COM objects are dropped, not ReleaseComObject'd (the part
    /// worker's rule: an RCW is one per COM identity in the process, and SW-Agent's Kit may hold the same one).</summary>
    public void EndJob()
    {
        Log.Step = "end";
        components.Clear();
        attachmentFaces.Clear();
        if (batch is not null)
        {
            // A batch left open by a fault: SW-Agent's act fails "The Kit.Batch scope must finish inside the
            // snippet" anyway; disposing it here lets Kit restore CommandInProgress by its own journal.
            var open = batch;
            batch = null;
            try
            {
                open.Dispose();
            }
            catch (Exception x) when (x is not OperationCanceledException)
            {
                Log.KitProblems.Add("closing a batch left open: " + x.Message);
            }
        }
    }

    public DocumentInfo UseAssembly(bool created)
    {
        Log.Step = "the assembly";
        if (document is null)
            document = FindReadTarget();
        else
            Log.Kit("ctx.Document", created ? "SW-Agent's gate made the assembly (Python: NewDocument from the default template)"
                                            : "SW-Agent's gate bound the assembly");
        var type = Call("GetType", () => ((IModelDoc2)Doc).GetType());
        var title = Call("GetTitle", () => Doc.GetTitle());
        var path = Call("GetPathName", () => Doc.GetPathName()) ?? "";
        if (type == Jobs.Findings.DocAssembly && created)
            Millimetres(title);
        return new DocumentInfo(title, path, type);
    }

    public string? ReadActiveConfiguration()
    {
        var configuration = Call("GetActiveConfiguration", () => Doc.GetActiveConfiguration() as Configuration);
        return configuration is null ? null : Call("Configuration.Name", () => configuration.Name);
    }

    /// <summary>swcom._set_millimetres, as the part worker proved it in C# for a part (M0, M1); for an assembly
    /// unproven in C#.</summary>
    private void Millimetres(string title)
    {
        var extension = Call("Extension", () => Doc.Extension);
        if (Call("GetUserPreferenceInteger", () => extension.GetUserPreferenceInteger(UnitsLinear, 0), UnitsLinear, 0) == 0)
            return;
        Call("SetUserPreferenceInteger", () => extension.SetUserPreferenceInteger(UnitSystem, 0, UnitSystemMmgs), UnitSystem, 0, UnitSystemMmgs);
        if (Call("GetUserPreferenceInteger", () => extension.GetUserPreferenceInteger(UnitsLinear, 0), UnitsLinear, 0) != 0)
            throw Refuse($"{title} could not be set to millimetres, so its equations would be wrong.");
    }

    /// <summary>A read job gets no ctx.Document (SW-Agent JobRunner, M1's finding); its target is params.targets,
    /// "doc:&lt;title&gt;" or a saved path, found among the open documents as the part worker's UseDocument finds it.</summary>
    private ModelDoc2 FindReadTarget()
    {
        var target = readTarget ?? "";
        Log.Kit("params.targets", "SW-Agent's read bound the target by name, not as ctx.Document; found among the open documents");
        var untitled = target.StartsWith("doc:", StringComparison.OrdinalIgnoreCase);
        if (target.Length == 0 || (untitled && target.Length == 4))
            throw Refuse("SW-Agent gave the read no target assembly: neither ctx.Document nor one params.targets.");
        var title = untitled ? target[4..] : "";
        ModelDoc2? found = null;
        var matches = 0;
        var next = Call("GetFirstDocument", () => (ModelDoc2?)app.GetFirstDocument());
        for (var walked = 0; next is not null && walked < 100000; walked++)
        {
            var current = next;
            var path = Call("GetPathName", () => current.GetPathName()) ?? "";
            var match = untitled
                ? Call("GetTitle", () => current.GetTitle()) == title && path.Length == 0
                : path.Length > 0 && string.Equals(System.IO.Path.GetFullPath(path), System.IO.Path.GetFullPath(target), StringComparison.OrdinalIgnoreCase);
            if (match)
            {
                matches++;
                found ??= current;
            }
            next = Call("GetNext", () => (ModelDoc2?)current.GetNext());
        }
        if (matches != 1)
            throw Refuse(matches == 0 ? $"No open document is {target}, so there is nothing to read."
                                      : $"{matches} open documents are {target}, so which one to read is not known.");
        return found!;
    }

    /// <summary>SW-Agent's batch for the job's document: Kit.Batch(ModelDoc2) (Python: CommandInProgress on, one
    /// rebuild after). By SW-Agent's source its disposal runs one EditRebuild3 and fails on a new rebuild issue.
    /// Granted by assembly creation and the live assembly edit (AgentWriteAct.ExecuteInMemoryEdit); on an assembly
    /// it was exercised by SW-Agent's settings cases, not by gear mates.</summary>
    public void WithBatch(Action ops)
    {
        ArgumentNullException.ThrowIfNull(ops);
        Log.Kit("Kit.Batch", "CommandInProgress on for the ops, journaled (Python: put CommandInProgress True)");
        try
        {
            batch = Kit.Batch(Doc);
        }
        catch (Exception x) when (x is not OperationCanceledException and not SolidWorksRefusalException)
        {
            Log.KitProblems.Add(x.Message);
            NoteGone("Kit.Batch", x);
            throw Refuse("SW-Agent would not open a batch for the assembly: " + x.Message.Trim(), x);
        }
        Exception? closing = null;
        try
        {
            ops();
        }
        finally
        {
            var open = batch;
            batch = null;
            Log.Kit("Kit.Batch end", "the batch closed: SW-Agent's EditRebuild3 and CommandInProgress put back");
            closing = Close(open);
        }
        // Reached only when the ops returned: a failure of the ops' own passes through unchanged, and SW-Agent still
        // records a batch that did not close.
        if (closing is not null)
            throw Refuse("SW-Agent's batch for the assembly did not complete: " + closing.Message.Trim(), closing);
    }

    /// <summary>Dispose one of SW-Agent's scopes, returning what it threw (never throwing from a finally).</summary>
    private Exception? Close(IDisposable? scope)
    {
        try
        {
            scope?.Dispose();
            return null;
        }
        catch (Exception x) when (x is not OperationCanceledException)
        {
            Log.KitProblems.Add(x.Message);
            NoteGone("closing SW-Agent's scope", x);
            return x;
        }
    }

    // -- components ---------------------------------------------------------------------------------------------

    /// <summary>findings.COMPONENT_FIND_ROUTE "GetComponentByName", then the file it took (swcom._component_path).</summary>
    public void BindComponent(string handle, ComponentBinding component)
    {
        ArgumentNullException.ThrowIfNull(component);
        Log.Step = $"find {handle}";
        var found = Call("GetComponentByName", () => (Component2?)Asm.GetComponentByName(component.Name), component.Name)
            ?? throw Refuse($"{component.Name} is not in {Title()} any more, so it cannot be used; it was removed or renamed in SolidWorks.");
        var took = ComponentPath(found);
        if (!SamePath(took, component.Path))
            throw Refuse($"{component.Name} in {Title()} is from {(took.Length > 0 ? took : "a file whose path could not be read")}, not from {component.Path}.");
        if (component.Identity is not null && !MatchesOccurrenceIdentity(found, component.Identity, null, exact: true))
            throw Refuse($"{component.Name} does not identify the recorded assembly occurrence.");
        Keep(handle, found, component.Name);
    }

    /// <summary>swcom.add_component: AddComponent5 (the part open first: findings.REUSE_ADD_ROUTE "opened", which
    /// SW-Agent's gate does by opening each declared input), its Name2, and the file it took read back.</summary>
    public string AddComponent(string handle, string path, Vec3 at)
    {
        Log.Step = $"component {handle}";
        var component = Call("AddComponent5",
            () => (Component2?)Asm.AddComponent5(path, 0, "", false, "", M(at.X), M(at.Y), M(at.Z)),
            path, 0, "", false, "", M(at.X), M(at.Y), M(at.Z))
            ?? throw Refuse($"AddComponent5 would not insert {path}.");
        var kept = Call("Name2", () => component.Name2);
        var took = ComponentPath(component);
        if (!SamePath(took, path))
        {
            throw Refuse($"AddComponent5 put {kept} into {Title()} from {(took.Length > 0 ? took : "a file whose path could not be read")}, " +
                         $"not from {path}; a document of the same file name may be open from another folder.");
        }
        Keep(handle, component, kept);
        return kept;
    }

    /// <summary>swcom.fix_component: IsFixed read first (findings.FIRST_COMPONENT_FIXED differs by install), then
    /// Select4 and FixComponent, read back.</summary>
    public void FixComponent(string handle) => SetFixed(handle, true);

    /// <summary>swcom.unfix_component.</summary>
    public void UnfixComponent(string handle) => SetFixed(handle, false);

    private void SetFixed(string handle, bool wanted)
    {
        Log.Step = $"{(wanted ? "fix" : "unfix")} {handle}";
        var component = Component(handle);
        if (Call("IsFixed", () => component.IsFixed()) == wanted)
            return;
        Clear();
        if (!Call("Select4", () => component.Select4(false, null, false), false, null, false))
            throw Refuse($"{componentNames[handle]} could not be selected to {(wanted ? "fix" : "unfix")} it.");
        if (wanted)
            Invoke("FixComponent", () => Asm.FixComponent());
        else
            Invoke("UnfixComponent", () => Asm.UnfixComponent());
        Clear();
        if (Call("IsFixed", () => component.IsFixed()) != wanted)
            throw Refuse($"{componentNames[handle]} is still {(wanted ? "floating after FixComponent" : "fixed after UnfixComponent")}.");
    }

    /// <summary>swcom.place_component (kind train): CreateTransform called as the method it is, the 16 numbers
    /// (rotation by columns, metres, scale 1), put on Transform2; ForceRebuild3(True)
    /// (findings.MATED_ASSEMBLY_REBUILD_ROUTE); the frame read back to 1e-6. pywin32 had to invoke CreateTransform by
    /// DISPATCH_METHOD; early-bound it is the method (SW-Agent's spike09 called it so).</summary>
    public void PlaceComponent(string handle, IReadOnlyList<double> rotation, Vec3 at)
    {
        Log.Step = $"place {handle}";
        var component = Component(handle);
        var data = Frames.TransformData(rotation, at);
        var utility = Call("GetMathUtility", () => (MathUtility)app.GetMathUtility());
        var transform = Call("CreateTransform", () => (MathTransform?)utility.CreateTransform(data), data)
            ?? throw Refuse("CreateTransform made no transform.");
        Put("Transform2", transform, () => component.Transform2 = transform);
        RebuildTop();
        var got = TransformOf(component);
        var (error, moved) = Frames.PutError(data, got);
        if (error > 1e-6 || moved > 1e-6)
        {
            throw Refuse($"{componentNames[handle]} did not take its frame (rotation off {Sci(error)}, origin {Sci(moved)} mm).");
        }
    }

    public int ConstrainedStatus(string handle)
    {
        Log.Step = $"constrained {handle}";
        var component = Component(handle);
        return Call("GetConstrainedStatus", () => component.GetConstrainedStatus());
    }

    public GFrame ComponentFrame(string handle)
    {
        var component = Component(handle);
        return Frames.FromTransformData(TransformOf(component), componentNames[handle]);
    }

    public IReadOnlyList<ComponentReading> Components()
    {
        Log.Step = "components";
        var raw = Call("GetComponents", () => Asm.GetComponents(true) as object[], true) ?? [];
        var out_ = new List<ComponentReading>();
        foreach (var item in raw)
        {
            if (item is not Component2 c)
                continue;
            var name = Call("Name2", () => c.Name2);
            bool isFixed;
            int suppression;
            GFrame? frame;
            try { isFixed = Call("IsFixed", () => c.IsFixed()); } catch (SolidWorksRefusalException) { isFixed = false; }
            try { suppression = Call("GetSuppression2", () => c.GetSuppression2()); } catch (SolidWorksRefusalException) { suppression = Jobs.Findings.Unread; }
            try { frame = Frames.FromTransformData(TransformOf(c), name); } catch (SolidWorksRefusalException) { frame = null; }
            out_.Add(new ComponentReading(name, ComponentPath(c), isFixed, suppression, frame));
        }
        return out_;
    }

    // -- mates ----------------------------------------------------------------------------------------------------

    /// <summary>swcom.add_mate / _gear_mate / _lock_mate: the two sides selected at mark 1 as _component_ref selects
    /// them (a lock's two components by Select4 with a mark-1 select data: findings.LOCK_SELECT_ROUTE), AddMate5 with
    /// MateRecipe's row, exactly one new mate in the MateGroup, renamed when the plan names it
    /// (findings.MATE_RENAME_ROUTE), its status kept; a valued mate's one dimension found by its value.</summary>
    public KeptWithDimension AddMate(string handle, string kind, MateRef a, MateRef b, double value, string name,
                                     double ratioA, double ratioB, bool flip)
    {
        ArgumentNullException.ThrowIfNull(a);
        ArgumentNullException.ThrowIfNull(b);
        Log.Step = $"mate {name}";
        var recipe = MateRecipe.For(kind, value, ratioA, ratioB, flip, b.Kind == MateRefKind.ExternalFace);
        var temporary = handle == TurnTestRun.DriveHandle;
        var before = temporary ? null : MateNames();
        if (kind == "lock")
        {
            SelectComponent(a.Handle, false, name);
            SelectComponent(b.Handle, true, name);
        }
        else
        {
            Select(a, false);
            Select(b, true);
        }
        var args = recipe.Arguments();
        int status = 0;
        var beforeDrive = temporary ? MateGroup(requireReadableGroup: true) : null;
        if (temporary)
            unidentifiedMates.Add(handle);
        object? Add() => Call("AddMate5", () => Asm.AddMate5(recipe.Type, recipe.Align, recipe.Flip, recipe.Distance, recipe.Distance,
                                                       recipe.Distance, recipe.GearNumerator, recipe.GearDenominator,
                                                       recipe.Angle, recipe.Angle, recipe.Angle, false, false, 0, out status),
                        [.. args, "<status>"]);
        object? mate = null;
        Feature? feature = null;
        try
        {
            mate = Add();
            Log.Entries[^1]["status"] = status;
            if (beforeDrive is not null)
                feature = CaptureTemporaryMate(handle, beforeDrive, mate is not null);
            Clear();
        }
        catch (Exception exc) when (beforeDrive is not null && unidentifiedMates.Contains(handle) && !Faults.IsFatal(exc))
        {
            // A write can reach SolidWorks before COM reports an error. Take one read-only inventory and preserve
            // the original failure. An unreadable or ambiguous result keeps the handle marked as unidentified.
            try
            {
                CaptureTemporaryMate(handle, beforeDrive, mate is not null);
            }
            catch (Exception readError) when (!Faults.IsFatal(readError))
            {
                Log.Entry("recovery", "identify partial drive mate", [handle])["error"] = AssemblyCallLog.Error(readError);
            }
            throw;
        }
        string madeName;
        if (before is not null)
        {
            var made = MateNames().Where(n => !before.Contains(n)).ToList();
            if (mate is null || made.Count != 1)
                throw MakeRefusal();
            madeName = made[0];
        }
        else
        {
            if (mate is null || feature is null)
                throw MakeRefusal();
            madeName = Call("Name", () => feature.Name);
        }
        mates[handle] = madeName;
        statuses[madeName] = status;
        feature ??= MateFeature(madeName);
        var kept = name.Length > 0 ? Rename(feature, name) : madeName;
        if (kept != madeName)
        {
            statuses.Remove(madeName);
            statuses[kept] = status;
            mates[handle] = kept;
        }
        var dimension = "";
        if (recipe.Wanted is { } wanted)
        {
            var matches = FeatureDimensions(feature).Where(d => Math.Abs(Call("SystemValue", () => d.SystemValue) - wanted) < 1e-9).ToList();
            dimension = matches.Count == 1 ? Call("Name", () => matches[0].Name) : "";
        }
        return new KeptWithDimension(kept, dimension);

        MateRefusedException MakeRefusal() =>
            new($"AddMate5 would not make {(kind == "gear" ? "a gear" : $"a {kind}")} mate between {a.Text} and {b.Text}.");
    }

    public int? MateStatus(string name) => statuses.TryGetValue(name, out var s) ? s : null;

    public bool KeepsMate(string handle)
    {
        if (unidentifiedMates.Contains(handle))
            throw Refuse($"SolidWorks may have added a drive mate for {PyText.Repr(handle)}. Its identity could not be established.");
        return temporaryMates.ContainsKey(handle) || mates.ContainsKey(handle);
    }

    private Feature? CaptureTemporaryMate(string handle, List<Feature> before, bool reportedCreated)
    {
        var current = MateGroup(requireReadableGroup: true);
        // This worker stays in one COM apartment. A matching RCW identifies the same feature across reads.
        var known = new HashSet<Feature>(before, ReferenceEqualityComparer.Instance);
        if (!known.IsSubsetOf(current))
            return null;
        var added = current.Where(f => !known.Contains(f)).ToList();
        if (added.Count == 0 && !reportedCreated)
            unidentifiedMates.Remove(handle);
        if (added.Count != 1 || Call("GetSpecificFeature2", () => added[0].GetSpecificFeature2()) is not Mate2)
            return null;
        temporaryMates.Add(handle, added[0]);
        unidentifiedMates.Remove(handle);
        return added[0];
    }

    /// <summary>swcom.gear_mate_sense's reads: IFeature.GetDefinition -> IGearMateFeatureData.Reverse (read only, no
    /// AccessSelections), IFeature.GetSpecificFeature2 -> IMate2.GetMateEntityCount / MateEntity(i) ->
    /// IMateEntity2.EntityParams (elements 3..5 the direction, 0..2 a point in metres). Read straight after the mate
    /// is made, before any rebuild (findings.GEAR_MATE_SENSE_READ_UNDER_COMMAND_IN_PROGRESS).</summary>
    public GearMateReading ReadGearMate(string handle)
    {
        var name = KeptMate(handle);
        Log.Step = $"sense {name}";
        var feature = MateFeature(name);
        var definition = Call("GetDefinition", () => feature.GetDefinition())
            ?? throw Refuse($"SolidWorks gave no definition for the gear mate {name} in {Title()}, so which way it turns cannot be read.");
        if (definition is not GearMateFeatureData data)
            throw Refuse($"The mate {name} in {Title()} is not a gear mate, so which way it turns cannot be read.");
        object reverse = Call("Reverse", () => data.Reverse);
        var mate = Call("GetSpecificFeature2", () => feature.GetSpecificFeature2() as Mate2);
        var count = mate is null ? 0 : Call("GetMateEntityCount", () => mate.GetMateEntityCount());
        var directions = new List<IReadOnlyList<double>>();
        var points = new List<Vec3>();
        for (var i = 0; i < count; i++)
        {
            var index = i;
            var entity = Call("MateEntity", () => mate!.MateEntity(index), index);
            var values = entity is null ? null : Call("EntityParams", () => entity.EntityParams as double[]);
            if (values is { Length: >= 6 })
            {
                directions.Add([values[3], values[4], values[5]]);
                points.Add(new Vec3(values[0] * Frames.MmPerMetre, values[1] * Frames.MmPerMetre, values[2] * Frames.MmPerMetre));
            }
        }
        return new GearMateReading(reverse, directions, points);
    }

    /// <summary>swcom._remake: the kept gear mate selected (Select2(False, 0)) and EditDelete()
    /// (findings.MATE_DELETE_ROUTE), its name read gone, the two components found again by GetComponentByName, and the
    /// gear mate made again with <paramref name="flip"/> under its old name.</summary>
    public void RemakeGearMate(string handle, MateRef a, MateRef b, double ratioA, double ratioB, bool flip)
    {
        ArgumentNullException.ThrowIfNull(a);
        ArgumentNullException.ThrowIfNull(b);
        var name = KeptMate(handle);
        Log.Step = $"remake {name}";
        var title = Title();
        DeleteFeature(MateFeature(name), name, "to make it again with the other Flip");
        var lost = $"The open {title} has lost the gear mate {name}: it was deleted to make it again with the other Flip";
        try
        {
            foreach (var h in new[] { a.Handle, b.Handle })
            {
                var componentName = componentNames[h];
                var found = Call("GetComponentByName", () => (Component2?)Asm.GetComponentByName(componentName), componentName)
                    ?? throw Refuse($"{componentName} could not be found again in {title} after the delete.");
                components[h] = found;
            }
            var (kept, _) = AddMate(handle, "gear", a, b, 0.0, name, ratioA, ratioB, flip);
            if (kept != name)
                throw Refuse($"{lost}, and SolidWorks named it {kept} when it was made again.");
        }
        catch (MateRefusedException exc)
        {
            throw new MateRefusedException($"{lost}, and SolidWorks would not make it again. {title} is not saved. {exc.Message}");
        }
        catch (SolidWorksRefusalException exc) when (exc is not MateRefusedException)
        {
            throw Refuse($"{lost}, and making it again stopped. {title} is not saved. {exc.Message}");
        }
    }

    /// <summary>swcom.delete_mate: a mate this job made, Select2 then EditDelete() (findings.MATE_DELETE_ROUTE), read
    /// gone. SW-Agent's spike09 removed its drive by IModelDocExtension.DeleteSelection2(0) instead; not used here.</summary>
    public void DeleteMate(string handle)
    {
        if (temporaryMates.TryGetValue(handle, out var feature))
        {
            Log.Step = $"delete {handle}";
            var remaining = new HashSet<Feature>(MateGroup(requireReadableGroup: true), ReferenceEqualityComparer.Instance);
            if (!remaining.Remove(feature))
                throw Refuse($"The exact temporary mate {handle} could not be read in the mate group for deletion.");
            Clear();
            if (!Call("Select2", () => feature.Select2(false, 0), false, 0) || Selected() != 1)
                throw Refuse($"SolidWorks would not select the temporary mate {handle} for deletion.");
            Invoke("EditDelete", () => Doc.EditDelete());
            Clear();
            if (!remaining.SetEquals(MateGroup(requireReadableGroup: true)))
                throw Refuse($"SolidWorks did not verify deletion of only the temporary mate {handle}.");
            temporaryMates.Remove(handle);
            mates.Remove(handle);
            return;
        }
        var name = KeptMate(handle);
        Log.Step = $"delete {name}";
        DeleteFeature(MateFeature(name), name, "");
        mates.Remove(handle);
    }

    private void DeleteFeature(Feature feature, string name, string purpose)
    {
        Clear();
        Call("Select2", () => feature.Select2(false, 0), false, 0);
        Invoke("EditDelete", () => Doc.EditDelete());
        Clear();
        if (MateNames().Contains(name))
            throw Refuse($"SolidWorks would not delete the mate {name}{(purpose.Length > 0 ? " " + purpose : "")}.");
    }

    /// <summary>swcom.mate_states: every MateGroup sub-feature that is a mate (GetTypeName2 starting "Mate", or "?"),
    /// a mate folder's entries (findings.MATE_FOLDER_TYPE_NAME) left out: GetErrorCode2 with its warning flag, and
    /// IsSuppressed2(findings.THIS_CONFIGURATION, a null dispatch), its first item.</summary>
    public IReadOnlyList<MateStateReading> MateStates()
    {
        Log.Step = "mate states";
        var out_ = new List<MateStateReading>();
        foreach (var feature in MateGroup())
        {
            var type = TypeName(feature);
            if (!(type == "?" || type.StartsWith("Mate", StringComparison.Ordinal)))
                continue;
            var name = Call("Name", () => feature.Name);
            int code;
            var warning = true;
            try
            {
                code = Call("GetErrorCode2", () => feature.GetErrorCode2(out warning), "<warning>");
            }
            catch (SolidWorksRefusalException)
            {
                code = Jobs.Findings.Unread;
            }
            var raw = Call("IsSuppressed2", () => feature.IsSuppressed2(AssemblyFindings.ThisConfiguration, new DispatchWrapper(null)),
                           AssemblyFindings.ThisConfiguration, null);
            var suppressed = raw switch
            {
                bool[] { Length: > 0 } flags => flags[0],
                object[] { Length: > 0 } items => items[0] is true,
                bool flag => flag,
                _ => false,
            };
            out_.Add(new MateStateReading(name, code, warning, suppressed));
        }
        return out_;
    }

    // -- the rebuild and the Equation Manager ------------------------------------------------------------------------

    /// <summary>rebuild(kind="train"): ForceRebuild3(True) (findings.MATED_ASSEMBLY_REBUILD_ROUTE). SW-Agent's spike09
    /// drove its angle with EditRebuild3 and EvaluateAll; not used here.</summary>
    public bool Rebuild()
    {
        Log.Step = "rebuild";
        return RebuildTop();
    }

    private bool RebuildTop() => Call("ForceRebuild3", () => Doc.ForceRebuild3(AssemblyFindings.AssemblyRebuildTopOnly), AssemblyFindings.AssemblyRebuildTopOnly);

    public int AddGlobalVariable(string name, string expression)
    {
        Log.Step = $"global {name}";
        return AddEquation(PyText.EquationText(name, expression));
    }

    public int LinkDimension(string dimension, string expression)
    {
        Log.Step = $"link {dimension}";
        return AddEquation(PyText.EquationText(dimension, expression));
    }

    /// <summary>findings.EQUATION_ADD_CALL "Add2", read back without spaces (the part worker's AddEquation, M0/M1).</summary>
    private int AddEquation(string text)
    {
        var manager = Equations_();
        var index = Call("Add2", () => manager.Add2(-1, text, true), -1, text, true);
        if (index < 0)
            throw Refuse($"The Equation Manager refused {text}: Add2 returned -1.");
        var read = Call("Equation", () => manager.get_Equation(index), index);
        if (Squash(read) != Squash(text))
            throw Refuse($"The Equation Manager holds {PyText.Repr(read)} where {PyText.Repr(text)} was added.");
        return index;
    }

    /// <summary>findings.EQUATION_SET_ROUTE "indexed put Equation(i)", read back. Early-bound it is the indexed
    /// property's put, as SW-Agent's spike09 set its drive (<c>equations.Equation[global] = …</c>).</summary>
    public void SetEquation(int index, string text)
    {
        Log.Step = $"equation {index}";
        var manager = Equations_();
        Put("Equation", text, () => manager.set_Equation(index, text));
        var read = Call("Equation", () => manager.get_Equation(index), index);
        if (Squash(read) != Squash(text))
            throw Refuse($"The Equation Manager holds {PyText.Repr(read)} where {PyText.Repr(text)} was put.");
    }

    public IReadOnlyList<EquationRow> Equations()
    {
        var manager = Equations_();
        var count = Call("GetCount", () => manager.GetCount());
        var rows = new List<EquationRow>();
        for (var i = 0; i < count; i++)
        {
            var index = i;
            rows.Add(new EquationRow(Call("Equation", () => manager.get_Equation(index), index),
                                     Call("Value", () => manager.get_Value(index), index)));
        }
        return rows;
    }

    /// <summary>delete_equation: IEquationMgr.Delete(index) (probe tier 8's _drop_drive).</summary>
    public void DeleteEquation(int index)
    {
        Log.Step = $"delete equation {index}";
        var manager = Equations_();
        var said = Call("Delete", () => manager.Delete(index), index);
        if (said < 0)
            throw Refuse($"The Equation Manager would not delete equation {index}: Delete returned {said}.");
    }

    private EquationMgr Equations_() =>
        Call("GetEquationMgr", () => (EquationMgr?)Doc.GetEquationMgr()) ?? throw Refuse($"{Title()} has no equation manager.");

    // -- SW-Agent's restoring scope (SPEC/09 X3.2) --------------------------------------------------------------------

    /// <summary>Kit.Assembly.Restoring(document): granted only by the live assembly edit route
    /// (AgentWriteAct.EditAssembly). Its exit compares the native snapshot with its entry and throws when they differ;
    /// SW-Agent also records that failure on the change (a caught exit failure stays a verification failure).</summary>
    public void WithRestoring(Action body)
    {
        ArgumentNullException.ThrowIfNull(body);
        Log.Kit("Kit.Assembly.Restoring", "SW-Agent records every component's frame, the mates and the equations");
        IDisposable scope;
        try
        {
            scope = Kit.Assembly.Restoring(Doc);
        }
        catch (Exception x) when (x is not OperationCanceledException)
        {
            Log.KitProblems.Add(x.Message);
            NoteGone("Kit.Assembly.Restoring", x);
            throw Refuse("SW-Agent would not open its restoring scope for the turn test: " + x.Message.Trim(), x);
        }
        Exception? closing = null;
        try
        {
            body();
        }
        finally
        {
            Log.Kit("Kit.Assembly.Restoring end", "SW-Agent compares the assembly with the scope's entry");
            closing = Close(scope);
        }
        if (closing is not null)
            throw new RestoringScopeException(closing.Message.Trim(), closing);
    }

    public void ObserveMotion()
    {
        Log.Kit("Kit.Assembly.ObserveMotion", "SW-Agent samples the poses now");
        try
        {
            Kit.Assembly.ObserveMotion(Doc);
        }
        catch (Exception x) when (x is not OperationCanceledException)
        {
            Log.KitProblems.Add(x.Message);
            NoteGone("Kit.Assembly.ObserveMotion", x);
            throw Refuse("SW-Agent could not sample the turned train's poses: " + x.Message.Trim(), x);
        }
    }

    // -- selection (swcom._component_ref, _select_component_origin, select_plane_by_order) ----------------------------

    private void Select(MateRef reference, bool append)
    {
        switch (reference.Kind)
        {
            case MateRefKind.ExternalFace:
                SelectAttachmentFace(reference, append);
                return;
            case MateRefKind.AssemblyPlane:
            {
                var planes = Planes(Doc);
                if (reference.PlaneIndex > planes.Count)
                    throw Refuse($"There is no reference plane {reference.PlaneIndex}; the document has {planes.Count}.");
                var plane = planes[reference.PlaneIndex - 1];
                SelectFeatureOrById(plane, append, () => Call("Name", () => plane.Name), "PLANE");
                return;
            }
            case MateRefKind.ComponentOrigin:
            {
                var component = Component(reference.Handle);
                if (!append)
                    Clear();
                var before = Selected();
                var full = MateRef.SelectByIdName(reference, Origin(reference.Handle, component), componentNames[reference.Handle], Title());
                var extension = Call("Extension", () => Doc.Extension);
                if (!Retry(() => Call("SelectByID2", () => extension.SelectByID2(full, "EXTSKETCHPOINT", 0, 0, 0, append, Mark, null, 0),
                                      full, "EXTSKETCHPOINT", 0.0, 0.0, 0.0, append, Mark, null, 0), before))
                    throw Refuse($"{full} could not be selected for a mate.");
                return;
            }
            case MateRefKind.ComponentPlane or MateRefKind.ComponentAxis or MateRefKind.ComponentNamedPlane:
            {
                var component = Component(reference.Handle);
                string name;
                if (reference.Kind == MateRefKind.ComponentPlane)
                {
                    var model = Call("GetModelDoc2", () => component.GetModelDoc2() as ModelDoc2)
                        ?? throw Refuse($"{componentNames[reference.Handle]} gives no part to find its plane {reference.PlaneIndex} in.");
                    var planes = Planes(model);
                    if (reference.PlaneIndex > planes.Count)
                        throw Refuse($"{componentNames[reference.Handle]} has no reference plane {reference.PlaneIndex}; its part has {planes.Count}.");
                    name = Call("Name", () => planes[reference.PlaneIndex - 1].Name);
                }
                else
                {
                    name = reference.Target;
                }
                if (!append)
                    Clear();
                var before = Selected();
                var feature = Call("FeatureByName", () => component.FeatureByName(name) as Feature, name);
                if (feature is not null && Retry(() => Call("Select2", () => feature.Select2(append, Mark), append, Mark), before))
                    return;
                var full = MateRef.SelectByIdName(reference, name, componentNames[reference.Handle], Title());
                var extension = Call("Extension", () => Doc.Extension);
                if (Call("SelectByID2", () => extension.SelectByID2(full, reference.SelectType, 0, 0, 0, append, Mark, null, 0),
                         full, reference.SelectType, 0.0, 0.0, 0.0, append, Mark, null, 0) && Selected() > before)
                    return;
                throw Refuse($"{full} could not be selected for a mate.");
            }
            default:
                throw Refuse($"{reference.Text} is not a reference a mate can be made to here.");
        }
    }

    /// <summary>The part worker's SelectFeature (swcom._select_feature): Select2 judged by the count and retried, then
    /// SelectByID2 by the plane's tree name.</summary>
    private void SelectFeatureOrById(Feature feature, bool append, Func<string> name, string type)
    {
        if (!append)
            Clear();
        var before = Selected();
        if (Retry(() => Call("Select2", () => feature.Select2(append, Mark), append, Mark), before))
            return;
        var text = name();
        var extension = Call("Extension", () => Doc.Extension);
        if (Call("SelectByID2", () => extension.SelectByID2(text, type, 0, 0, 0, append, Mark, null, 0), text, type, 0.0, 0.0, 0.0, append, Mark, null, 0)
            && Selected() > before)
            return;
        throw Refuse($"{text} could not be selected by Select2 or SelectByID2.");
    }

    /// <summary>swcom._lock_mate's selection: SelectionManager.CreateSelectData, Mark = 1, IComponent2.Select4(append,
    /// data, False), the count read back (findings.LOCK_SELECT_ROUTE).</summary>
    private void SelectComponent(string handle, bool append, string mateName)
    {
        var component = Component(handle);
        if (!append)
            Clear();
        var selection = Call("SelectionManager", () => (SelectionMgr)Doc.SelectionManager);
        var data = Call("CreateSelectData", () => selection.CreateSelectData())
            ?? throw Refuse($"{componentNames[handle]} could not be selected for the lock mate {mateName}.");
        Put("Mark", Mark, () => data.Mark = Mark);
        var before = Selected();
        if (!Retry(() => Call("Select4", () => component.Select4(append, data, false), append, data, false), before))
        {
            Clear();
            throw Refuse($"{componentNames[handle]} could not be selected for the lock mate {mateName}.");
        }
    }

    private string Origin(string handle, Component2 component)
    {
        if (origins.TryGetValue(handle, out var known))
            return known;
        var part = Call("GetModelDoc2", () => component.GetModelDoc2() as ModelDoc2)
            ?? throw Refuse($"{componentNames[handle]} has no origin to mate to.");
        for (var f = Call("FirstFeature", () => part.FirstFeature() as Feature); f is not null;)
        {
            var current = f;
            if (TypeName(current) == "OriginProfileFeature")
                return origins[handle] = Call("Name", () => current.Name);
            f = Call("GetNextFeature", () => current.GetNextFeature() as Feature);
        }
        throw Refuse($"{componentNames[handle]} has no origin to mate to.");
    }

    private List<Feature> Planes(ModelDoc2 model)
    {
        var out_ = new List<Feature>();
        for (var f = Call("FirstFeature", () => model.FirstFeature() as Feature); f is not null;)
        {
            var current = f;
            if (TypeName(current) == "RefPlane")
                out_.Add(current);
            f = Call("GetNextFeature", () => current.GetNextFeature() as Feature);
        }
        return out_;
    }

    private int Selected()
    {
        var manager = Call("SelectionManager", () => (SelectionMgr)Doc.SelectionManager);
        return Call("GetSelectedObjectCount2", () => manager.GetSelectedObjectCount2(-1), -1);
    }

    /// <summary>swcom._retry_select: a select that answered False with nothing selected just after a document was
    /// made worked a moment later; judged by the count, retried briefly.</summary>
    private bool Retry(Func<bool> attempt, int before)
    {
        for (var i = 0; i < 4; i++)
        {
            if (attempt() && Selected() > before)
                return true;
            CheckCancel();
            Thread.Sleep(250);
        }
        return false;
    }

    private void Clear() => Invoke("ClearSelection2", () => Doc.ClearSelection2(true), true);

    // -- the mate group (findings.MATE_FIND_ROUTE "mate group") --------------------------------------------------------

    private List<Feature> MateGroup(bool requireReadableGroup = false)
    {
        var out_ = new List<Feature>();
        var groups = 0;
        for (var f = Call("FirstFeature", () => Doc.FirstFeature() as Feature); f is not null;)
        {
            var current = f;
            var type = requireReadableGroup ? Call("GetTypeName2", () => current.GetTypeName2()) : TypeName(current);
            if (type == "MateGroup")
            {
                groups++;
                for (var child = Call("GetFirstSubFeature", () => current.GetFirstSubFeature() as Feature); child is not null;)
                {
                    var c = child;
                    out_.Add(c);
                    child = Call("GetNextSubFeature", () => c.GetNextSubFeature() as Feature);
                }
            }
            f = Call("GetNextFeature", () => current.GetNextFeature() as Feature);
        }
        if (requireReadableGroup && groups != 1)
            throw Refuse("SolidWorks did not return one readable mate group for the temporary drive.");
        return out_;
    }

    private List<string> MateNames() => [.. MateGroup().Select(f => Call("Name", () => f.Name))];

    private Feature MateFeature(string name) =>
        MateGroup().FirstOrDefault(f => Call("Name", () => f.Name) == name)
        ?? throw Refuse($"The mate \"{name}\" is not in {Title()} any more: it was renamed or deleted in SolidWorks.");

    private string KeptMate(string handle) =>
        mates.TryGetValue(handle, out var name) ? name
            : throw Refuse($"No mate is kept as {PyText.Repr(handle)}, so it cannot be changed; that is a fault in Gear Generator, not in SolidWorks.");

    private List<SwDimension> FeatureDimensions(Feature f)
    {
        var found = new List<SwDimension>();
        var display = Call("GetFirstDisplayDimension", () => f.GetFirstDisplayDimension());
        for (var guard = 0; display is not null && guard < 500; guard++)
        {
            var current = display;
            found.Add(Call("GetDimension2", () => (SwDimension)((DisplayDimension)current).GetDimension2(0), 0));
            display = Call("GetNextDisplayDimension", () => f.GetNextDisplayDimension(current), current);
        }
        return found;
    }

    private string Rename(Feature feature, string name)
    {
        Put("Name", name, () => feature.Name = name);
        return Call("Name", () => feature.Name);
    }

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

    // -- helpers --------------------------------------------------------------------------------------------------

    private void Keep(string handle, Component2 component, string name)
    {
        components[handle] = component;
        componentNames[handle] = name;
        origins.Remove(handle);
    }

    private Component2 Component(string handle) =>
        components.TryGetValue(handle, out var c) ? c
            : throw Refuse($"No component is kept as {PyText.Repr(handle)}; that is a fault in Gear Generator, not in SolidWorks.");

    private double[] TransformOf(Component2 component)
    {
        var transform = Call("Transform2", () => component.Transform2);
        return Call("ArrayData", () => transform?.ArrayData as double[]) ?? [];
    }

    /// <summary>swcom._component_path: IComponent2.GetModelDoc2 then IModelDoc2.GetPathName, else
    /// IComponent2.GetPathName; "" when it cannot be read.</summary>
    private string ComponentPath(Component2 component)
    {
        try
        {
            if (Call("GetModelDoc2", () => component.GetModelDoc2() as ModelDoc2) is { } model &&
                Call("GetPathName", () => model.GetPathName()) is { Length: > 0 } path)
                return path;
        }
        catch (SolidWorksRefusalException)
        {
        }
        try
        {
            return Call("GetPathName", () => component.GetPathName()) ?? "";
        }
        catch (SolidWorksRefusalException)
        {
            return "";
        }
    }

    /// <summary>store.same_path: one file, by its full path, ignoring case.</summary>
    private static bool SamePath(string a, string b)
    {
        if (a.Length == 0 || b.Length == 0)
            return false;
        try
        {
            return string.Equals(System.IO.Path.GetFullPath(a), System.IO.Path.GetFullPath(b), StringComparison.OrdinalIgnoreCase);
        }
        catch (Exception x) when (x is ArgumentException or NotSupportedException or System.IO.PathTooLongException)
        {
            return false;
        }
    }

    private string Title() => Call("GetTitle", () => Doc.GetTitle());

    private static double M(double mm) => mm / Frames.MmPerMetre;

    private static string Squash(string? s) => (s ?? "").Replace(" ", "", StringComparison.Ordinal);

    /// <summary>Python's <c>f"{v:.1e}"</c>.</summary>
    private static string Sci(double v) => v.ToString("0.0e+00", CultureInfo.InvariantCulture);

    // -- the call wrappers (swcom.call, _read, _put; the part worker's Call, Invoke, Put) --------------------------------

    private static SolidWorksRefusalException Refuse(string sentence) => new(sentence);

    private static SolidWorksRefusalException Refuse(string sentence, Exception inner) => new(sentence, inner);

    private static string ComSentence(string member, Exception x)
    {
        var h = unchecked((uint)x.HResult);
        var said = (x.Message ?? "").Trim().TrimEnd('.');
        if (said.Length == 0)
            said = "no reason given";
        var tail = Lost.Contains(h) ? " SolidWorks may have closed or crashed."
            : h == ServerFault ? " SolidWorks failed inside the call."
            : Busy.Contains(h) ? " SolidWorks was busy, perhaps with a dialog open; close it in SolidWorks and try again." : "";
        return $"SolidWorks did not complete {member}: {said} (0x{h.ToString("X8", CultureInfo.InvariantCulture)}).{tail}";
    }

    private T Call<T>(string member, Func<T> f, params object?[] args)
    {
        CheckCancel();
        RefuseWhenGone(member);
        var e = Log.Entry("invoke", member, args);
        var t = System.Diagnostics.Stopwatch.GetTimestamp();
        try
        {
            var v = f();
            e["ms"] = AssemblyCallLog.Ms(t);
            e["result"] = AssemblyCallLog.Plain(v, 0);
            e["error"] = null;
            return v;
        }
        catch (Exception x) when (x is not OperationCanceledException and not SolidWorksRefusalException)
        {
            e["ms"] = AssemblyCallLog.Ms(t);
            e["error"] = AssemblyCallLog.Error(x);
            NoteGone(member, x);
            throw new SolidWorksRefusalException(ComSentence(member, x), x);
        }
    }

    private void Invoke(string member, Action f, params object?[] args) => Call<object?>(member, () =>
    {
        f();
        return null;
    }, args);

    private void Put(string member, object? value, Action f)
    {
        CheckCancel();
        RefuseWhenGone("setting " + member);
        var e = Log.Entry("put", member, [value]);
        var t = System.Diagnostics.Stopwatch.GetTimestamp();
        try
        {
            f();
            e["ms"] = AssemblyCallLog.Ms(t);
            e["error"] = null;
        }
        catch (Exception x) when (x is not OperationCanceledException and not SolidWorksRefusalException)
        {
            e["ms"] = AssemblyCallLog.Ms(t);
            e["error"] = AssemblyCallLog.Error(x);
            NoteGone("setting " + member, x);
            throw new SolidWorksRefusalException(ComSentence("setting " + member, x), x);
        }
    }
}
