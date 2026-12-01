using System.Text.Json.Nodes;
using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>
/// The inspection's reading while the job runs, and its wire form: <c>read.inspection</c> in the result, with exactly
/// the keys <c>inspection.reading_from_data</c> reads (<c>READING_KEYS</c>, <c>COMPONENT_KEYS</c>,
/// <c>SELECTION_KEYS</c>, <c>INTERFERENCE_KEYS</c>, <c>ITEM_KEYS</c>, <c>TURN_KEYS</c>, <c>FRAME_KEYS</c>,
/// <c>REMOVED_KEYS</c>). The C# reads; Python judges (PLAN-MCP §2.2), except the turn, which
/// <see cref="TurnTestRun"/> judges inside the change as a mesh's turn test is judged.
/// <para>
/// A failed job's reading is written too, as far as it got, so the failure result shows what was read; Python never
/// judges it (<c>reading_from_result</c> refuses a result that is not ok). In such a reading a value that was not read
/// is <c>null</c> where Python's sound reading has a number (<c>selection.after</c>), never a number made up.
/// </para>
/// </summary>
public sealed class InspectionReading
{
    private readonly List<JsonObject> components = [];
    private readonly List<JsonObject> checks = [];
    private readonly HashSet<string> found = new(StringComparer.Ordinal);
    private readonly TurnTestSpec? turn;
    private JsonObject? selection;
    private JsonObject? turnRead;

    public InspectionReading(TurnTestSpec? turn) => this.turn = turn;

    /// <summary>What the result says beside the reading: names not read, values not read, counts that disagree.</summary>
    public List<string> Notes { get; } = [];

    /// <summary>Whether the job cleared the selection for a check (either scope).</summary>
    public bool ClearedForCheck { get; private set; }

    public bool Found(string handle) => found.Contains(handle);

    /// <summary>Whether the turn's drive was made (<see cref="TurnStart"/> was reached).</summary>
    public bool DriveMade => turnRead?["driveMade"]?.GetValue<bool>() == true;

    public void Component(InspectComponent component, ComponentPresence presence)
    {
        ArgumentNullException.ThrowIfNull(component);
        ArgumentNullException.ThrowIfNull(presence);
        if (presence.Found)
            found.Add(component.Handle);
        components.Add(new JsonObject
        {
            ["handle"] = component.Handle,
            ["name"] = component.Name,
            ["found"] = presence.Found,
            ["visible"] = presence.Found && presence.Visible,
            ["suppression"] = presence.Found ? presence.Suppression : 0,
        });
    }

    public void SelectionBefore(int count) =>
        selection = new JsonObject { ["before"] = count, ["clearedForCheck"] = false, ["restored"] = null, ["after"] = null };

    /// <summary>The selection after the job put it back: <paramref name="restored"/> true only when every pick was
    /// selected again and verified the same; <paramref name="after"/> null when it could not be counted.</summary>
    public void SelectionAfter(bool restored, int? after)
    {
        selection ??= new JsonObject { ["before"] = null, ["clearedForCheck"] = false };
        selection["restored"] = restored;
        selection["after"] = after;
    }

    public void AddCheck(string at, string scope, int selectedCount, IReadOnlyList<string> selected, InterferenceReading read)
    {
        ArgumentNullException.ThrowIfNull(selected);
        ArgumentNullException.ThrowIfNull(read);
        var items = new JsonArray();
        foreach (var item in read.Items)
        {
            if (!double.IsFinite(item.VolumeMm3))
                throw new SolidWorksRefusalException($"SolidWorks gave an interference at {at} a volume that is not a number ({PyText.Repr(item.VolumeMm3)}), so the check is not taken.");
            items.Add(new JsonObject
            {
                ["components"] = Strings(item.Components),
                ["volumeMm3"] = item.VolumeMm3 + 0.0,
            });
            if (item.NamesUnread.Length != 0)
                Notes.Add($"The components of a {Frames.Mm(item.VolumeMm3)} mm³ interference at {at} were not read: {item.NamesUnread.TrimEnd('.')}.");
        }
        checks.Add(new JsonObject
        {
            ["at"] = at,
            ["scope"] = scope,
            ["selectedCount"] = selectedCount,
            ["selected"] = Strings(selected),
            ["optionsSet"] = new JsonArray([.. read.OptionsSet.Select(o => (JsonNode)new JsonArray(o.Name, o.Value))]),
            ["count"] = read.Count,
            ["items"] = items,
        });
        if (read.Count != read.Items.Count)
            Notes.Add($"At {at} SolidWorks counted {read.Count} interference(s) and listed {read.Items.Count}.");
    }

    /// <summary>§2.8 step 2 done: the drive made, rebuilt and the train read (the frames the turn is measured from),
    /// and the drive's angle as the Equation Manager evaluates it (null: not read).</summary>
    public void TurnStart(IReadOnlyDictionary<string, Frame> held, double? angleDeg)
    {
        ArgumentNullException.ThrowIfNull(held);
        var read = Turn();
        read["driveMade"] = true;
        read["driveError"] = "";
        read["startReadDeg"] = angleDeg;
        Put(read, held, "start");
    }

    /// <summary>§2.8 step 3 done: the train read after the step.</summary>
    public void TurnStep(IReadOnlyDictionary<string, Frame> driven, double? angleDeg)
    {
        ArgumentNullException.ThrowIfNull(driven);
        var read = Turn();
        read["stepReadDeg"] = angleDeg;
        Put(read, driven, "step");
    }

    /// <summary>§2.8 step 6: the train read back (null: it could not be), and whether each of the drive's three
    /// things is gone.</summary>
    public void TurnEnd(IReadOnlyDictionary<string, Frame>? back, bool globalGone, bool equationGone, bool mateGone)
    {
        var read = Turn();
        if (back is not null)
            Put(read, back, "back");
        read["removed"] = new JsonObject { ["global"] = globalGone, ["equation"] = equationGone, ["mate"] = mateGone };
    }

    /// <summary>The drive was not made: <paramref name="why"/> is the sentence (a refusal of SolidWorks', or why the
    /// test was not reached).</summary>
    public void DriveNotMade(string why)
    {
        var read = Turn();
        if (read["driveMade"]?.GetValue<bool>() == true)
            return;
        read["driveError"] = why;
    }

    public JsonObject ToJson() => new()
    {
        ["schema"] = InspectionFindings.Schema,
        ["components"] = new JsonArray([.. components.Select(c => (JsonNode)c.DeepClone())]),
        ["selection"] = selection?.DeepClone(),
        ["interference"] = new JsonArray([.. checks.Select(c => (JsonNode)c.DeepClone())]),
        ["turn"] = turnRead?.DeepClone(),
    };

    internal void MarkCleared()
    {
        ClearedForCheck = true;
        if (selection is not null)
            selection["clearedForCheck"] = true;
    }

    private JsonObject Turn()
    {
        if (turnRead is null)
        {
            if (turn is null)
                throw new InvalidOperationException("The inspection carries no turn test, so it has no turn to read.");
            turnRead = new JsonObject
            {
                ["driveMade"] = false,
                ["driveError"] = "",
                ["startReadDeg"] = null,
                ["stepReadDeg"] = null,
                ["frames"] = new JsonObject(),
                ["removed"] = new JsonObject { ["global"] = true, ["equation"] = true, ["mate"] = true },
            };
        }
        return turnRead;
    }

    /// <summary>Each train gear's frame as the raw <c>Transform2.ArrayData</c> it was read from: 16 numbers, metres,
    /// the rotation by columns (<see cref="Frames.TransformData"/>, the inverse of the read). Only the gears the turn
    /// test reads.</summary>
    private void Put(JsonObject read, IReadOnlyDictionary<string, Frame> frames, string key)
    {
        var map = (JsonObject)read["frames"]!;
        foreach (var handle in turn!.Handles)
        {
            if (!frames.TryGetValue(handle, out var frame))
                continue;
            if (map[handle] is not JsonObject triple)
                map[handle] = triple = new JsonObject { ["start"] = null, ["step"] = null, ["back"] = null };
            triple[key] = new JsonArray([.. Frames.TransformData(frame.Rotation, frame.At).Select(v => (JsonNode)JsonValue.Create(v + 0.0))]);
        }
    }

    private static JsonArray Strings(IEnumerable<string> items) => new([.. items.Select(s => (JsonNode)JsonValue.Create(s))]);
}
