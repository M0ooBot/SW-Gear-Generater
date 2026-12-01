using System.Globalization;
using System.Text;
using GearGenerator.Jobs;

namespace GearGenerator.Assembly.Tests;

/// <summary>
/// A fake SolidWorks for <see cref="IGearInspection"/>: M2's <see cref="FakeAssembly"/> (components, mates, equations
/// and a turning train), wrapped and left as it is, plus what an inspection reads. It plays SolidWorks' part only as far
/// as the findings say SolidWorks behaves:
/// <list type="bullet">
/// <item>A selection is an ordered list of objects, each with a type, a mark and a persistent reference (SW-Agent's
/// <c>UiPick</c>). Making or deleting a mate clears it, as the worker's AddMate5 and EditDelete do.</item>
/// <item>An interference check covers what is selected, or every component when nothing is (SPEC/09 experiment 6: a
/// selected plane gave none, the selected pair gave theirs), and clears the selection.</item>
/// <item>Each equation's value is what SolidWorks would evaluate: a global its number, a linked dimension its global's.</item>
/// </list>
/// Knobs make it fail the ways the tests need. Every call is logged in <see cref="FakeAssembly.Calls"/>, in order with
/// the wrapped fake's own.
/// </summary>
internal sealed class FakeInspection(FakeAssembly inner) : IGearInspection
{
    /// <summary>swSelectType_e.swSelCOMPONENTS.</summary>
    public const int SelComponents = 20;

    /// <summary>swSelectType_e.swSelFACES.</summary>
    public const int SelFaces = 2;

    /// <summary>One selectable object: <paramref name="Id"/> stands for what its persistent reference resolves to.</summary>
    internal sealed record Thing(string Id, int Type, bool Persistable = true);

    public FakeAssembly Inner { get; } = inner;

    public List<(Thing Thing, int Mark)> Selection { get; } = [];

    // -- knobs ------------------------------------------------------------------------------------------------------
    public HashSet<string> Hidden { get; } = new(StringComparer.Ordinal);
    public Dictionary<string, int> Suppression { get; } = new(StringComparer.Ordinal);
    public Dictionary<string, FakeAssembly.Comp> Occurrences { get; } = new(StringComparer.Ordinal);

    /// <summary>Objects whose persistent reference no longer resolves when the selection is put back.</summary>
    public HashSet<string> Unresolvable { get; } = new(StringComparer.Ordinal);

    /// <summary>Every interference in the assembly as it stands, by component names; the check keeps those among
    /// the selected components when any are selected.</summary>
    public Func<FakeInspection, IReadOnlyList<InterferenceItem>> Clashes { get; set; } = _ => [];

    /// <summary>How an option reads back after it was set.</summary>
    public Func<InterferenceOption, bool> ReadBack { get; set; } = o => o.Value;

    /// <summary>Something stays selected after a clear (a stuck pick).</summary>
    public Thing? StuckAfterClear { get; set; }

    /// <summary>Selecting components also selects this (another object comes along).</summary>
    public Thing? SelectedAlong { get; set; }

    /// <summary>Restoring puts each pick back with its mark plus this.</summary>
    public int RestoreMarkShift { get; set; }

    /// <summary>The interference manager's <c>Done</c> throws.</summary>
    public bool DoneThrows { get; set; }

    /// <summary>What was selected (object ids) when each check ran, and the count the check gave.</summary>
    public List<(IReadOnlyList<string> Selected, int Count)> ChecksMade { get; } = [];

    private void Enter(string call)
    {
        if (Inner.Held == 0)
            Inner.Token.ThrowIfCancellationRequested();
        Inner.Calls.Add(call);
    }

    /// <summary>The drive's global as the fake's Equation Manager holds it, or null.</summary>
    public double? DriveDeg()
    {
        foreach (var text in Inner.EquationTexts)
        {
            if (PyText.SplitEquation(text) is { } s && s.Name == AssemblyFindings.TurnTestGlobal &&
                double.TryParse(s.Expression, NumberStyles.Float, CultureInfo.InvariantCulture, out var v))
                return v;
        }
        return null;
    }

    public static Thing Component(string name) => new("component:" + name, SelComponents);

    // -- IGearInspection --------------------------------------------------------------------------------------------

    public ComponentPresence FindComponent(string handle, string name, string? identity, string? path)
    {
        Enter($"find by name {name}");
        if (!Inner.Parts.TryGetValue(name, out var component))
            return new ComponentPresence(false, false, 0, $"no top-level component is named {name}");
        if (identity is not null && (!Occurrences.TryGetValue(identity, out var resolved) || !ReferenceEquals(component, resolved)))
            return new ComponentPresence(false, false, 0, "the name does not identify the recorded assembly occurrence");
        if (path is not null && !string.Equals(path, component.Path, StringComparison.OrdinalIgnoreCase))
            return new ComponentPresence(false, false, 0, "the part file does not match the recorded occurrence");
        Inner.Handles[handle] = name;
        return new ComponentPresence(true, !Hidden.Contains(name), Suppression.GetValueOrDefault(name, 2), "");
    }

    public SelectionSnapshot CaptureSelection()
    {
        Enter("capture selection");
        var picks = new List<SelectionPick>();
        foreach (var (thing, mark) in Selection)
        {
            if (!thing.Persistable)
                throw new SelectionUnsupportedException($"The selected object of type {thing.Type} has no persistent reference, so it could not be put back; nothing was changed.");
            picks.Add(new SelectionPick(thing.Type, mark, Encoding.UTF8.GetBytes(thing.Id)));
        }
        return new SelectionSnapshot(picks);
    }

    public int SelectionCount()
    {
        Enter("selection count");
        return Selection.Count;
    }

    public void ClearSelection()
    {
        Enter("ClearSelection2");
        Selection.Clear();
        if (StuckAfterClear is { } stuck)
            Selection.Add((stuck, 0));
    }

    public IReadOnlyList<string> SelectComponents(IReadOnlyList<string> handles)
    {
        Enter($"select {string.Join(", ", handles)}");
        ClearSelection();
        foreach (var handle in handles)
            Selection.Add((Component(Inner.Handles[handle]), 0));
        if (SelectedAlong is { } along)
            Selection.Add((along, 0));
        return [.. Selection.Where(s => s.Thing.Type == SelComponents).Select(s => s.Thing.Id["component:".Length..])];
    }

    public string RestoreSelection(SelectionSnapshot snapshot)
    {
        Enter("restore selection");
        Selection.Clear();
        var missed = new List<string>();
        foreach (var pick in snapshot.Picks)
        {
            var id = Encoding.UTF8.GetString([.. pick.Reference]);
            if (Unresolvable.Contains(id))
            {
                missed.Add(id);
                continue;
            }
            Selection.Add((new Thing(id, pick.Type), pick.Mark + RestoreMarkShift));
        }
        return missed.Count == 0 ? "" : $"{string.Join(", ", missed)} no longer resolve{(missed.Count == 1 ? "s" : "")} from {(missed.Count == 1 ? "its" : "their")} persistent reference";
    }

    public string SelectionDifference(SelectionSnapshot expected, SelectionSnapshot actual)
    {
        Enter("compare selection");
        if (expected.Count != actual.Count)
            return $"{expected.Count} object(s) were selected and {actual.Count} are";
        for (var i = 0; i < expected.Count; i++)
        {
            var (a, b) = (expected.Picks[i], actual.Picks[i]);
            if (a.Type != b.Type || a.Mark != b.Mark || !a.Reference.SequenceEqual(b.Reference))
                return $"selection {i + 1} is not the same object with the same mark";
        }
        return "";
    }

    public InterferenceReading CheckInterference(IReadOnlyList<InterferenceOption> options)
    {
        Enter("interference");
        try
        {
            var selected = Selection.Select(s => s.Thing).ToList();
            var all = Clashes(this);
            IReadOnlyList<InterferenceItem> items;
            if (selected.Count == 0)
            {
                items = all;
            }
            else
            {
                var names = selected.Where(t => t.Type == SelComponents).Select(t => t.Id["component:".Length..]).ToHashSet(StringComparer.Ordinal);
                items = [.. all.Where(i => i.Components.Count != 0 && i.Components.All(names.Contains))];
            }
            ChecksMade.Add(([.. selected.Select(t => t.Id)], items.Count));
            // SPEC/09 experiment 6: the check cleared the selection.
            Selection.Clear();
            return new InterferenceReading([.. options.Select(o => new InterferenceOption(o.Name, ReadBack(o)))], items.Count, items);
        }
        finally
        {
            Inner.Calls.Add("Done");
            if (DoneThrows)
                throw new SolidWorksRefusalException("SolidWorks did not complete Done: E_FAIL (0x80004005).");
        }
    }

    // -- IGearAssembly, the wrapped fake's own (mates clear the selection, as the worker's do) -------------------------

    public string Revision => Inner.Revision;
    public void BeginJob() => Inner.BeginJob();
    public void EndJob() => Inner.EndJob();
    public DocumentInfo UseAssembly(bool created) => Inner.UseAssembly(created);
    public void WithBatch(Action ops) => Inner.WithBatch(ops);
    public void BindComponent(string handle, ComponentBinding component) => Inner.BindComponent(handle, component);
    public string AddComponent(string handle, string path, Vec3 at) => Inner.AddComponent(handle, path, at);
    public void FixComponent(string handle) => Inner.FixComponent(handle);
    public void UnfixComponent(string handle) => Inner.UnfixComponent(handle);
    public void PlaceComponent(string handle, IReadOnlyList<double> rotation, Vec3 at) => Inner.PlaceComponent(handle, rotation, at);

    public KeptWithDimension AddMate(string handle, string kind, MateRef a, MateRef b, double value, string name,
                                     double ratioA, double ratioB, bool flip)
    {
        Selection.Clear();
        try
        {
            return Inner.AddMate(handle, kind, a, b, value, name, ratioA, ratioB, flip);
        }
        finally
        {
            Selection.Clear();
        }
    }

    public int? MateStatus(string name) => Inner.MateStatus(name);
    public GearMateReading ReadGearMate(string handle) => Inner.ReadGearMate(handle);
    public void RemakeGearMate(string handle, MateRef a, MateRef b, double ratioA, double ratioB, bool flip) => Inner.RemakeGearMate(handle, a, b, ratioA, ratioB, flip);

    public void DeleteMate(string handle)
    {
        Selection.Clear();
        Inner.DeleteMate(handle);
        Selection.Clear();
    }

    public bool KeepsMate(string handle) => Inner.KeepsMate(handle);
    public IDisposable HoldCancellation() => Inner.HoldCancellation();
    public IReadOnlyList<MateStateReading> MateStates() => Inner.MateStates();
    public int ConstrainedStatus(string handle) => Inner.ConstrainedStatus(handle);
    public Frame ComponentFrame(string handle) => Inner.ComponentFrame(handle);
    public bool Rebuild() => Inner.Rebuild();
    public int AddGlobalVariable(string name, string expression) => Inner.AddGlobalVariable(name, expression);
    public int LinkDimension(string dimension, string expression) => Inner.LinkDimension(dimension, expression);
    public void SetEquation(int index, string text) => Inner.SetEquation(index, text);

    /// <summary>The wrapped fake's rows, each with the value SolidWorks would evaluate it to.</summary>
    public IReadOnlyList<EquationRow> Equations()
    {
        var rows = Inner.Equations();
        var globals = new Dictionary<string, double>(StringComparer.Ordinal);
        foreach (var row in rows)
        {
            if (PyText.SplitEquation(row.Text) is { } s &&
                double.TryParse(s.Expression, NumberStyles.Float, CultureInfo.InvariantCulture, out var v))
                globals[s.Name] = v;
        }
        return [.. rows.Select(row =>
        {
            if (PyText.SplitEquation(row.Text) is not { } s)
                return row;
            if (globals.TryGetValue(s.Name, out var own))
                return row with { Value = own };
            var name = s.Expression.Trim().Trim('"');
            return globals.TryGetValue(name, out var linked) ? row with { Value = linked } : row with { Value = double.NaN };
        })];
    }

    public void DeleteEquation(int index) => Inner.DeleteEquation(index);
    public void WithRestoring(Action body) => Inner.WithRestoring(body);
    public void ObserveMotion() => Inner.ObserveMotion();
    public IReadOnlyList<ComponentReading> Components() => Inner.Components();
}
