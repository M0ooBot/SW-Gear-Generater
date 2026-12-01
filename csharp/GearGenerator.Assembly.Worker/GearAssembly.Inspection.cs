// IGearInspection over the SolidWorks 2024 interop, early-bound (PLAN-MCP M4; jobs/inspection.py WORKER_NEEDS): the
// box's components found by Name2, the user's selection captured, cleared or chosen, put back and verified, and one
// interference check. Same rules as GearAssembly.cs: only ctx.Sw and the assembly SW-Agent bound; every call through
// Call/Invoke/Put, so it is logged and a lost SolidWorks is noted; no static state.
//
// NONE OF THIS HAS RUN. No member below has been called from C# on SolidWorks 2024 or 2026. Where it rests on a
// measurement, that measurement is named, and it was made by another route:
//   - InterferenceDetectionManager, its options, GetInterferenceCount, GetInterferences, IInterference.Volume and Done:
//     the desktop path, late-bound (findings.INTERFERENCE_CALL, INTERFERENCE_OPTIONS; probe interference on 34.1.1 and
//     32.5.0). IInterference.Components: late-bound on 34.1.1 only (findings.INTERFERENCE_NAMES_ROUTE). The options
//     were never read back there.
//   - The selection: SW-Agent's own UiSelection (SwAgent.Host, internal; read, not called) captures a pick as
//     GetSelectedObject6 / GetSelectedObjectType3 / GetSelectedObjectMark / GetPersistReference3 and compares with
//     IsSamePersistentID. Re-selecting from a persistent reference (GetObjectByPersistReference3, then Select4 /
//     Select2 / MultiSelect2 with the pick's mark) has been measured by nobody.
//   - IComponent2.Visible: never read by either path.

using System.Runtime.InteropServices;
using GearGenerator.Jobs;
using SwEntity = SolidWorks.Interop.sldworks.Entity;

namespace GearGenerator.Assembly.Worker;

public sealed partial class GearAssembly : IGearInspection
{
    private const int SelectAll = -1;   // GetSelectedObjectCount2 / GetSelectedObject6: every selection mark
    internal string? InspectionTarget { get; init; }

    // -- the box's components ------------------------------------------------------------------------------------

    /// <summary>The top-level component named <paramref name="name"/> (IAssemblyDoc.GetComponents(true), Name2),
    /// exactly one, kept under <paramref name="handle"/>; IComponent2.Visible and GetSuppression2. Not found is an
    /// answer; a found component whose state cannot be read is a refusal (it is not guessed).</summary>
    public ComponentPresence FindComponent(string handle, string name, string? identity, string? path)
    {
        Log.Step = $"find {handle} by name";
        var raw = Call("GetComponents", () => Asm.GetComponents(true) as object[], true) ?? [];
        var matches = new List<Component2>();
        foreach (var item in raw)
        {
            if (item is Component2 c && Call("Name2", () => c.Name2) == name)
                matches.Add(c);
        }
        if (matches.Count != 1)
        {
            return new ComponentPresence(false, false, 0, matches.Count == 0
                ? $"no top-level component of {Title()} is named {name}"
                : $"{matches.Count} top-level components of {Title()} are named {name}");
        }
        var found = matches[0];
        if (identity is not null && !MatchesOccurrenceIdentity(found, identity, InspectionTarget))
            return new ComponentPresence(false, false, 0, "the name does not identify the recorded assembly occurrence");
        if (path is not null && !SamePath(path, Call("GetPathName", () => found.GetPathName()) ?? ""))
            return new ComponentPresence(false, false, 0, "the part file does not match the recorded occurrence");
        var visible = Call("Visible", () => found.Visible);
        var suppression = Call("GetSuppression2", () => found.GetSuppression2());
        Keep(handle, found, name);
        return new ComponentPresence(true, visible == InspectionFindings.ComponentVisible, suppression, "");
    }

    private bool MatchesOccurrenceIdentity(Component2 named, string identity, string? target, bool exact = false)
    {
        // SW-Agent SDK 690c698, AssemblyObjectReference.Decode and AgentAssemblySnapshot.ResolveOccurrenceReference.
        // The gate owns ctx.Document and its documentRef target. Resolution and comparison are read-only.
        var fields = identity.Split(':');
        if (fields.Length != 5 || fields[0] != "assembly-object" || fields[1] != "document" ||
            !Guid.TryParseExact(fields[2], "N", out _) || fields[3] != "component" ||
            (target is not null && target != $"document:{fields[2]}") || (target is null && !exact))
            return false;
        if (identity.Length > 8192 || fields[4].Length == 0)
            return false;
        var token = fields[4];
        byte[] reference;
        try { reference = Convert.FromBase64String(token); }
        catch (FormatException) { return false; }
        if (reference.Length == 0 || Convert.ToBase64String(reference) != token)
            return false;

        var extension = Call("Extension", () => Doc.Extension);
        var status = -1;
        var found = Call("GetObjectByPersistReference3",
            () => extension.GetObjectByPersistReference3(reference, out status));
        if (status != (int)swPersistReferencedObjectStates_e.swPersistReferencedObject_Ok)
            return false;
        var component = found as Component2 ?? (found is Feature feature
            ? Call("GetSpecificFeature2", () => feature.GetSpecificFeature2()) as Component2 : null);
        if (component is null || Call("IsSame", () => app.IsSame(component, named)) != (int)swObjectEquality.swObjectSame)
            return false;
        var fresh = Call("GetPersistReference3", () => extension.GetPersistReference3(component) as byte[]);
        return fresh is { Length: > 0 } && (reference.SequenceEqual(fresh) ||
            !exact && Call("IsSamePersistentID", () => extension.IsSamePersistentID(reference, fresh)) == (int)swObjectEquality.swObjectSame);
    }

    // -- the selection --------------------------------------------------------------------------------------------

    /// <summary>SW-Agent's UiSelection.Read, through this library's calls: each pick's type, mark and persistent
    /// reference, read twice and compared (a selection that changed while it was read is not taken).</summary>
    public SelectionSnapshot CaptureSelection()
    {
        Log.Step = "capture the selection";
        var first = ReadSelection();
        var second = ReadSelection();
        var differs = SelectionDifference(first, second);
        if (differs.Length != 0)
            throw new SelectionUnsupportedException($"The selection in {Title()} changed while it was read ({differs}), so it could not be held to be put back; nothing was changed.");
        return second;
    }

    private SelectionSnapshot ReadSelection()
    {
        var manager = SelectionManager();
        var extension = Call("Extension", () => Doc.Extension);
        var count = Call("GetSelectedObjectCount2", () => manager.GetSelectedObjectCount2(SelectAll), SelectAll);
        if (count < 0)
            throw Refuse($"SolidWorks gave no selection count for {Title()}.");
        var picks = new List<SelectionPick>();
        for (var i = 1; i <= count; i++)
        {
            var index = i;
            var item = Call("GetSelectedObject6", () => manager.GetSelectedObject6(index, SelectAll), index, SelectAll);
            var type = Call("GetSelectedObjectType3", () => manager.GetSelectedObjectType3(index, SelectAll), index, SelectAll);
            var mark = Call("GetSelectedObjectMark", () => manager.GetSelectedObjectMark(index), index);
            var reference = item is null ? null : Call("GetPersistReference3", () => extension.GetPersistReference3(item) as byte[], "<selected object>");
            if (item is null || type <= 0 || mark < 0 || reference is not { Length: > 0 })
            {
                throw new SelectionUnsupportedException(
                    $"The selection in {Title()} holds an object (selection {index} of {count}, SolidWorks selection type {type}) that has no persistent reference, " +
                    "so it could not be put back after the inspection; it is unsupported and nothing was changed. Clear or change the selection in SolidWorks and run the check again.");
            }
            picks.Add(new SelectionPick(type, mark, reference));
        }
        return new SelectionSnapshot(picks);
    }

    public int SelectionCount()
    {
        Log.Step = "count the selection";
        return Selected();
    }

    public void ClearSelection()
    {
        Log.Step = "clear the selection";
        Clear();
    }

    /// <summary>The selection cleared, each component selected with IComponent2.Select4(append, null, false) as
    /// SetFixed selects one, then every selected object read back: the Name2 of each that is a component.</summary>
    public IReadOnlyList<string> SelectComponents(IReadOnlyList<string> handles)
    {
        ArgumentNullException.ThrowIfNull(handles);
        Log.Step = "select the chosen components";
        Clear();
        for (var i = 0; i < handles.Count; i++)
        {
            var component = Component(handles[i]);
            var append = i > 0;
            if (!Call("Select4", () => component.Select4(append, null, false), append, null, false))
                throw Refuse($"{componentNames[handles[i]]} could not be selected for the interference check.");
        }
        var manager = SelectionManager();
        var count = Call("GetSelectedObjectCount2", () => manager.GetSelectedObjectCount2(SelectAll), SelectAll);
        var names = new List<string>();
        for (var k = 1; k <= count; k++)
        {
            var index = k;
            if (Call("GetSelectedObject6", () => manager.GetSelectedObject6(index, SelectAll), index, SelectAll) is Component2 c)
                names.Add(Call("Name2", () => c.Name2));
        }
        return names;
    }

    /// <summary>The selection cleared, then each pick found again by IModelDocExtension.GetObjectByPersistReference3
    /// and selected with its mark (a select data made by ISelectionMgr.CreateSelectData): a component by
    /// IComponent2.Select4, a feature by IFeature.Select2, an entity by IEntity.Select4, anything else by
    /// IModelDocExtension.MultiSelect2. What could not be found or selected is named; the caller verifies the result.</summary>
    public string RestoreSelection(SelectionSnapshot snapshot)
    {
        ArgumentNullException.ThrowIfNull(snapshot);
        Log.Step = "put the selection back";
        Clear();
        if (snapshot.Count == 0)
            return "";
        var manager = SelectionManager();
        var extension = Call("Extension", () => Doc.Extension);
        var missed = new List<string>();
        for (var i = 0; i < snapshot.Count; i++)
        {
            var pick = snapshot.Picks[i];
            var bytes = pick.Reference.ToArray();
            var error = 0;
            var item = Call("GetObjectByPersistReference3", () => extension.GetObjectByPersistReference3(bytes, out error), $"<reference of selection {i + 1}>", "<error>");
            if (item is null)
            {
                missed.Add($"selection {i + 1} (type {pick.Type}) no longer resolves from its persistent reference (error {error})");
                continue;
            }
            var data = Call("CreateSelectData", () => manager.CreateSelectData());
            if (data is null)
            {
                missed.Add($"selection {i + 1} could not be given its mark {pick.Mark} (no select data)");
                continue;
            }
            var mark = pick.Mark;
            Put("Mark", mark, () => data.Mark = mark);
            var selected = item switch
            {
                Component2 component => Call("Select4", () => component.Select4(true, data, false), true, "<select data>", false),
                Feature feature => Call("Select2", () => feature.Select2(true, mark), true, mark),
                SwEntity entity => Call("Select4", () => entity.Select4(true, data), true, "<select data>"),
                _ => Call("MultiSelect2", () => extension.MultiSelect2(new[] { new DispatchWrapper(item) }, true, data), "<object>", true, "<select data>") == 1,
            };
            if (!selected)
                missed.Add($"selection {i + 1} (type {pick.Type}) was found again and would not be selected");
        }
        return missed.Count == 0 ? "" : string.Join("; ", missed);
    }

    /// <summary>SW-Agent's UiSelection.Matches: the same count, and pick by pick the same type, the same mark and the
    /// same object (IModelDocExtension.IsSamePersistentID is swObjectSame).</summary>
    public string SelectionDifference(SelectionSnapshot expected, SelectionSnapshot actual)
    {
        ArgumentNullException.ThrowIfNull(expected);
        ArgumentNullException.ThrowIfNull(actual);
        if (expected.Count != actual.Count)
            return $"{expected.Count} object(s) were selected and {actual.Count} are";
        if (expected.Count == 0)
            return "";
        var extension = Call("Extension", () => Doc.Extension);
        for (var i = 0; i < expected.Count; i++)
        {
            var (a, b) = (expected.Picks[i], actual.Picks[i]);
            if (a.Type != b.Type || a.Mark != b.Mark)
                return $"selection {i + 1} is of type {b.Type} with mark {b.Mark}, where it was of type {a.Type} with mark {a.Mark}";
            var (x, y) = (a.Reference.ToArray(), b.Reference.ToArray());
            var same = Call("IsSamePersistentID", () => extension.IsSamePersistentID(x, y), "<reference>", "<reference>");
            if (same != (int)swObjectEquality.swObjectSame)
                return $"selection {i + 1} is not the same object (IsSamePersistentID gave {same})";
        }
        return "";
    }

    private SelectionMgr SelectionManager() =>
        Call("SelectionManager", () => Doc.SelectionManager as SelectionMgr) ?? throw Refuse($"{Title()} gives no selection manager.");

    // -- interference ---------------------------------------------------------------------------------------------

    /// <summary>swcom.interference_count and swcom.interferences in one: IAssemblyDoc.InterferenceDetectionManager,
    /// each option put and read back, GetInterferenceCount, GetInterferences with each IInterference's Volume (m³, to
    /// mm³) and Components' Name2 (findings.INTERFERENCE_NAMES_ROUTE "Components (property)"; unread names are said,
    /// never guessed), and Done whatever happens. A Done that fails after a clean read is a refusal; after another
    /// failure it is logged and the first failure stands.</summary>
    public InterferenceReading CheckInterference(IReadOnlyList<InterferenceOption> options)
    {
        ArgumentNullException.ThrowIfNull(options);
        Log.Step = "interference";
        var manager = Call("InterferenceDetectionManager", () => Asm.InterferenceDetectionManager as InterferenceDetectionMgr)
            ?? throw Refuse($"{Title()} gives no interference detection manager, so interference cannot be checked.");
        var clean = false;
        try
        {
            foreach (var option in options)
                SetOption(manager, option);
            var set = options.Select(o => new InterferenceOption(o.Name, GetOption(manager, o.Name))).ToList();
            var count = Call("GetInterferenceCount", () => manager.GetInterferenceCount());
            var raw = Call("GetInterferences", () => manager.GetInterferences() as object[]) ?? [];
            var items = new List<InterferenceItem>();
            foreach (var entry in raw)
            {
                if (entry is not Interference item)
                    throw Refuse("GetInterferences listed something that is not an interference, so the list is not taken.");
                var volume = Call("Volume", () => item.Volume) * InspectionFindings.CubicMillimetresPerCubicMetre;
                var names = new List<string>();
                var unread = "";
                try
                {
                    foreach (var c in Call("Components", () => item.Components as object[]) ?? [])
                    {
                        if (c is Component2 component)
                            names.Add(Call("Name2", () => component.Name2));
                        else
                            throw Refuse("IInterference.Components listed something that is not a component.");
                    }
                }
                catch (SolidWorksRefusalException exc)
                {
                    names.Clear();
                    unread = exc.Message;
                }
                items.Add(new InterferenceItem(names, volume, unread));
            }
            clean = true;
            return new InterferenceReading(set, count, items);
        }
        finally
        {
            try
            {
                Invoke("Done", () => manager.Done());
            }
            catch (SolidWorksRefusalException exc) when (!clean)
            {
                Log.KitProblems.Add("IInterferenceDetectionMgr.Done after a failed check: " + exc.Message);
            }
        }
    }

    /// <summary>One findings.INTERFERENCE_OPTIONS member put, by its name. A name not listed here is unsupported (the
    /// job reader refuses it first).</summary>
    private void SetOption(InterferenceDetectionMgr m, InterferenceOption o)
    {
        var v = o.Value;
        Action put = o.Name switch
        {
            "TreatCoincidenceAsInterference" => () => m.TreatCoincidenceAsInterference = v,
            "TreatSubAssembliesAsComponents" => () => m.TreatSubAssembliesAsComponents = v,
            "IncludeMultibodyPartInterferences" => () => m.IncludeMultibodyPartInterferences = v,
            "MakeInterferingPartsTransparent" => () => m.MakeInterferingPartsTransparent = v,
            "CreateFastenersFolder" => () => m.CreateFastenersFolder = v,
            "IgnoreHiddenBodies" => () => m.IgnoreHiddenBodies = v,
            "ShowIgnoredInterferences" => () => m.ShowIgnoredInterferences = v,
            "UseTransform" => () => m.UseTransform = v,
            _ => throw Refuse($"The interference option {o.Name} is not one this library sets."),
        };
        Put(o.Name, v, put);
    }

    private bool GetOption(InterferenceDetectionMgr m, string name) => name switch
    {
        "TreatCoincidenceAsInterference" => Call(name, () => m.TreatCoincidenceAsInterference),
        "TreatSubAssembliesAsComponents" => Call(name, () => m.TreatSubAssembliesAsComponents),
        "IncludeMultibodyPartInterferences" => Call(name, () => m.IncludeMultibodyPartInterferences),
        "MakeInterferingPartsTransparent" => Call(name, () => m.MakeInterferingPartsTransparent),
        "CreateFastenersFolder" => Call(name, () => m.CreateFastenersFolder),
        "IgnoreHiddenBodies" => Call(name, () => m.IgnoreHiddenBodies),
        "ShowIgnoredInterferences" => Call(name, () => m.ShowIgnoredInterferences),
        "UseTransform" => Call(name, () => m.UseTransform),
        _ => throw Refuse($"The interference option {name} is not one this library reads."),
    };
}
