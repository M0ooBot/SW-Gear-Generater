using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>
/// What an inspection reads and does beyond <see cref="IGearAssembly"/> (PLAN-MCP M4; <c>inspection.WORKER_NEEDS</c>):
/// finding the box's components by <c>Name2</c>, the user's selection (captured, cleared or chosen, put back and
/// verified), and one interference check. Errors are as <see cref="IGearAssembly"/>'s: a refusal by SolidWorks is a
/// <see cref="SolidWorksRefusalException"/> whose message is a whole sentence.
/// <para>
/// <b>None of these members has been called on SolidWorks from C#.</b> The worker's implementation
/// (<c>GearAssembly.Inspection.cs</c>) follows the desktop path's late-bound findings and SW-Agent's own selection
/// witness (<c>UiSelection</c>: type, mark and persistent reference per pick); each is proven on a version only by a
/// run there (PLAN-MCP §2.7).
/// </para>
/// </summary>
public interface IGearInspection : IGearAssembly
{
    /// <summary>The top-level component whose <c>Name2</c> is <paramref name="name"/>, when there is exactly one, kept
    /// under <paramref name="handle"/> (so <see cref="IGearAssembly.ComponentFrame"/> and the turn test reach it), with
    /// whether it is shown and its <c>GetSuppression2</c>. With an identity, binds it only when it resolves to that
    /// same occurrence in the assembly. A supplied part path must match.</summary>
    ComponentPresence FindComponent(string handle, string name, string? identity, string? path);

    /// <summary>The selection of the job's assembly, pick by pick: type, mark and persistent reference.</summary>
    /// <exception cref="SelectionUnsupportedException">A pick that could not be put back (no persistent reference, no
    /// type); nothing has been changed.</exception>
    SelectionSnapshot CaptureSelection();

    /// <summary><c>ISelectionMgr.GetSelectedObjectCount2(-1)</c>: how many objects of any kind are selected now.</summary>
    int SelectionCount();

    /// <summary><c>IModelDoc2.ClearSelection2(true)</c>.</summary>
    void ClearSelection();

    /// <summary>The selection cleared, then exactly the components kept under <paramref name="handles"/> selected; the
    /// <c>Name2</c> of every component selected afterwards, as SolidWorks reads it back (not as asked).</summary>
    IReadOnlyList<string> SelectComponents(IReadOnlyList<string> handles);

    /// <summary>The selection cleared and <paramref name="snapshot"/>'s picks selected again in order, each with its
    /// mark: <c>""</c> when each was re-selected, else a sentence naming what was not. Whether the selection is then the
    /// one captured is <see cref="SelectionDifference"/>'s to say.</summary>
    string RestoreSelection(SelectionSnapshot snapshot);

    /// <summary><c>""</c> when <paramref name="actual"/> holds the same picks as <paramref name="expected"/>, in order,
    /// each of the same type and mark and the same object (<c>IModelDocExtension.IsSamePersistentID</c>); else a
    /// sentence naming the first difference.</summary>
    string SelectionDifference(SelectionSnapshot expected, SelectionSnapshot actual);

    /// <summary>One interference check of what is selected now (or of every top-level component when nothing is):
    /// <paramref name="options"/> set on <c>IInterferenceDetectionMgr</c> and each read back, SolidWorks' count, and
    /// every interference listed with its components' <c>Name2</c> and its volume in mm³; <c>Done()</c> whatever
    /// happens.</summary>
    InterferenceReading CheckInterference(IReadOnlyList<InterferenceOption> options);
}

/// <summary>A box component as the job found it by <c>Name2</c>. When <see cref="Found"/> is false,
/// <see cref="Visible"/> and <see cref="Suppression"/> are not readings (false and 0), and <see cref="Detail"/> says
/// why it was not found.</summary>
public sealed record ComponentPresence(bool Found, bool Visible, int Suppression, string Detail);

/// <summary>One selected object: <c>GetSelectedObjectType3</c>, <c>GetSelectedObjectMark</c>, and its
/// <c>GetPersistReference3</c> bytes (SW-Agent's <c>UiPick</c>).</summary>
public sealed record SelectionPick(int Type, int Mark, IReadOnlyList<byte> Reference);

/// <summary>A selection, pick by pick, in SolidWorks' order.</summary>
public sealed record SelectionSnapshot(IReadOnlyList<SelectionPick> Picks)
{
    public static readonly SelectionSnapshot Empty = new([]);

    public int Count => Picks.Count;
}

/// <summary>One interference as listed: its components' <c>Name2</c> (empty when they could not be read, with
/// <see cref="NamesUnread"/> saying why) and its volume in mm³.</summary>
public sealed record InterferenceItem(IReadOnlyList<string> Components, double VolumeMm3, string NamesUnread = "");

/// <summary>One check: the options as read back after setting them, <c>GetInterferenceCount</c>, and each item of
/// <c>GetInterferences</c>.</summary>
public sealed record InterferenceReading(IReadOnlyList<InterferenceOption> OptionsSet, int Count,
                                         IReadOnlyList<InterferenceItem> Items);

/// <summary>The user's selection holds something the job could not put back after it, so nothing was changed.</summary>
public sealed class SelectionUnsupportedException : SolidWorksRefusalException
{
    public SelectionUnsupportedException()
    {
    }

    public SelectionUnsupportedException(string message) : base(message)
    {
    }

    public SelectionUnsupportedException(string message, Exception innerException) : base(message, innerException)
    {
    }
}
