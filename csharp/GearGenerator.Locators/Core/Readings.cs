// What the read returns, as plain data: one component as SW-Agent's AgentAssemblySnapshot.Read records it (the
// AssemblyOccurrence record, published as AssemblyObjectReference.Publish publishes it), the W9d walk's prefilter and
// judgement, and the result's shape. Pure: the interop layer reads, this decides and shapes.

using System.Text.Json;

namespace GearGenerator.Locators;

/// <summary>A component's readings, as AgentAssemblySnapshot.Read takes them from IComponent2.</summary>
public sealed record OccurrenceReading(string Token, string Name, string Path, string Configuration, int Suppression,
    bool Fixed, bool Virtual, double[]? Transform, bool? DocumentDirty);

/// <summary>The decisions and shapes of the read.</summary>
public static class Readings
{
    // swComponentSuppressionState_e as GetSuppression2 returns it (AgentAssemblySnapshot reads 0 to 4).
    public const int Suppressed = 0;
    public const int Lightweight = 1;
    public const int FullyResolved = 2;
    public const int Resolved = 3;
    public const int FullyLightweight = 4;

    /// <summary>
    /// The published AssemblyOccurrence (camelCase, every field, nulls included), its identity encoded against the
    /// job's documentRef as AssemblyObjectReference.Publish does. Refused as AgentAssemblySnapshot.Read refuses: a
    /// suppression outside 0 to 4, a transform that is not 16 finite numbers, or none on a resolved component.
    /// </summary>
    public static Dictionary<string, object?> Occurrence(OccurrenceReading r, string documentRef)
    {
        ArgumentNullException.ThrowIfNull(r);
        if (r.Suppression is < 0 or > 4)
            throw new LocatorRefusalException($"The suppression state of {r.Name} is unsupported ({r.Suppression}).");
        if (r.Transform is not null && (r.Transform.Length != 16 || r.Transform.Any(v => !double.IsFinite(v))) ||
            r.Transform is null && r.Suppression is FullyResolved or Resolved)
            throw new LocatorRefusalException($"The occurrence transform of {r.Name} is incomplete.");
        if (!Identities.IsCanonicalToken(r.Token))
            throw new LocatorRefusalException($"SolidWorks gave {r.Name} no persistent reference in the assembly, so it has no identity.");
        return new Dictionary<string, object?>(StringComparer.Ordinal)
        {
            ["identity"] = Identities.Encode(documentRef, Identities.Component, r.Token),
            ["name"] = r.Name,
            ["path"] = r.Path,
            ["configuration"] = r.Configuration,
            ["suppression"] = r.Suppression,
            ["fixed"] = r.Fixed,
            ["virtual"] = r.Virtual,
            ["transform"] = r.Transform?.Select(v => (object?)(v + 0.0)).ToList(),
            ["documentDirty"] = r.DocumentDirty,
        };
    }

    /// <summary>Why a face or edge of this component cannot be measured, as a sentence; null when it can.</summary>
    public static string? OccurrenceRefusal(OccurrenceReading r)
    {
        ArgumentNullException.ThrowIfNull(r);
        return r.Suppression switch
        {
            Suppressed => $"{r.Name} is suppressed, so it has no face or edge to read.",
            Lightweight or FullyLightweight =>
                $"{r.Name} is lightweight, so its part is not loaded and its faces and edges cannot be tied to the part; resolve it and read again.",
            _ when r.Virtual => $"{r.Name} is a virtual component; its faces and edges are not read (no measured route covers one).",
            _ when r.Transform is null => $"SolidWorks gave no frame for {r.Name}, so where its faces and edges are cannot be worked out.",
            _ => null,
        };
    }

    /// <summary>
    /// W9d's area prefilter (swcom._walk_matches for a face): a candidate is kept unless both areas read and differ by
    /// more than <see cref="LocatorWire.WalkRelative"/> of the selected face's. It only narrows; IsSame decides.
    /// </summary>
    public static bool AreaMayMatch(double? selected, double? candidate) => SameOrUnread(selected, candidate);

    /// <summary>
    /// W9d's edge prefilter (swcom._walk_matches for an edge, key ("circle", CircleParams[6])): a candidate whose curve
    /// reads as no circle is dropped; one whose key does not read is kept; a circle is kept unless both radii read and
    /// differ by more than <see cref="LocatorWire.WalkRelative"/> of the selected edge's. It only narrows; IsSame decides.
    /// </summary>
    public static bool RadiusMayMatch(double? selected, bool? candidateIsCircle, double? candidateRadius) =>
        candidateIsCircle is not false && SameOrUnread(selected, candidateRadius);

    private static bool SameOrUnread(double? selected, double? candidate) =>
        selected is not { } s || candidate is not { } c || !double.IsFinite(s) || !double.IsFinite(c) ||
        Math.Abs(c - s) <= LocatorWire.WalkRelative * Math.Max(Math.Abs(s), 1e-30);

    /// <summary>The walk's verdict on how many part faces (or edges) matched the selected one: null for exactly one.</summary>
    public static string? WalkVerdict(int matches, string component, string kind = LocatorWire.KindFace) => matches switch
    {
        1 => null,
        0 => $"No {kind} of {component}'s part carries into the assembly as the selected {kind}, so it cannot be tied to its part.",
        _ => $"{matches} {kind}s of {component}'s part carry into the assembly as the selected {kind}, so which one it is is not known.",
    };

    /// <summary>The kind a selection type is read as: a face (swSelFACES 2), an edge (swSelEDGES 1), else none.</summary>
    public static string? KindOf(int? selectType) => selectType switch
    {
        2 => LocatorWire.KindFace,
        1 => LocatorWire.KindEdge,
        _ => null,
    };

    /// <summary>swSelectType_e words for a selection that is not a face (what a gear is attached by).</summary>
    public static string SelectionWord(int selectType) => selectType switch
    {
        1 => "an edge",
        2 => "a face",
        3 => "a vertex",
        4 => "a reference plane",
        5 => "a reference axis",
        6 => "a reference point",
        9 => "a sketch",
        10 => "a sketch segment",
        20 => "a component",
        24 => "a segment of a sketch in another document",
        _ => $"an item of selection type {selectType}",
    };

    /// <summary>
    /// One read item that was measured, a face. <paramref name="partPath"/> and <paramref name="partConfiguration"/> are
    /// the part document the face was measured in (its GetPathName and active configuration), read from that document,
    /// not copied from the component, so Python's provenance check (locators.locate_reading) checks something.
    /// </summary>
    public static Dictionary<string, object?> Item(string keyName, object key, int? selectType, int? mark,
        Dictionary<string, object?> occurrence, bool topLevel, string partPath, string partConfiguration, string entity, string route,
        string? identityMatch, string? entityMatch, Dictionary<string, object?> face, Dictionary<string, object?>? assemblyFace,
        Dictionary<string, object?> evidence) => new(StringComparer.Ordinal)
    {
        [keyName] = key,
        ["ok"] = true,
        ["selectType"] = selectType,
        ["mark"] = mark,
        ["kind"] = LocatorWire.KindFace,
        ["occurrence"] = occurrence,
        ["topLevel"] = topLevel,
        ["partPath"] = partPath,
        ["partConfiguration"] = partConfiguration,
        ["entity"] = entity,
        ["route"] = route,
        ["identityMatch"] = identityMatch,
        ["entityMatch"] = entityMatch,
        ["face"] = face,
        ["assemblyFace"] = assemblyFace,
        ["evidence"] = evidence,
    };

    /// <summary>
    /// One read item that was measured, an edge: as <see cref="Item"/>, with the part-level edge record
    /// (<see cref="EdgeRecords"/>), the assembly-context edge measured the same way as a witness, and the two faces the
    /// part-level edge bounds (IEdge.GetTwoAdjacentFaces2), each a face record in the part's coordinates: the context
    /// that says which side of the circle is out (the plane it lies in) and whether it rims a hole (the cylinder it
    /// bounds). <paramref name="adjacentFaces"/> is null when they would not read; the evidence says why.
    /// </summary>
    public static Dictionary<string, object?> EdgeItem(string keyName, object key, int? selectType, int? mark,
        Dictionary<string, object?> occurrence, bool topLevel, string partPath, string partConfiguration, string entity, string route,
        string? identityMatch, string? entityMatch, Dictionary<string, object?> edge, Dictionary<string, object?>? assemblyEdge,
        List<object?>? adjacentFaces, Dictionary<string, object?> evidence) => new(StringComparer.Ordinal)
    {
        [keyName] = key,
        ["ok"] = true,
        ["selectType"] = selectType,
        ["mark"] = mark,
        ["kind"] = LocatorWire.KindEdge,
        ["occurrence"] = occurrence,
        ["topLevel"] = topLevel,
        ["partPath"] = partPath,
        ["partConfiguration"] = partConfiguration,
        ["entity"] = entity,
        ["route"] = route,
        ["identityMatch"] = identityMatch,
        ["entityMatch"] = entityMatch,
        ["edge"] = edge,
        ["assemblyEdge"] = assemblyEdge,
        ["adjacentFaces"] = adjacentFaces,
        ["evidence"] = evidence,
    };

    /// <summary>
    /// One read item that could not be measured: why (<paramref name="status"/>, one of LocatorWire's Status words or
    /// "status &lt;n&gt;", and the sentence), and what had been read of it when it stopped: its component, and the
    /// evidence gathered so far (the walk's counts, the resolve status), null when none was. <paramref name="kind"/> is
    /// the item's kind when it is known (a selected face or edge, a reference's), null for a selection of another kind.
    /// </summary>
    public static Dictionary<string, object?> Refused(string keyName, object key, int? selectType, int? mark, string? kind,
        string status, string sentence, Dictionary<string, object?>? occurrence, Dictionary<string, object?>? evidence = null) => new(StringComparer.Ordinal)
    {
        [keyName] = key,
        ["ok"] = false,
        ["selectType"] = selectType,
        ["mark"] = mark,
        ["kind"] = kind,
        ["status"] = status,
        ["refusal"] = sentence,
        ["occurrence"] = occurrence,
        ["evidence"] = evidence is { Count: > 0 } ? evidence : null,
    };

    /// <summary>The library node every result carries.</summary>
    public static Dictionary<string, object?> Library(string assembly) => new(StringComparer.Ordinal)
    {
        ["name"] = LocatorWire.LibraryName,
        ["version"] = LocatorWire.LibraryVersion,
        ["assembly"] = assembly,
    };

    /// <summary>The whole result of a read that ran.</summary>
    public static Dictionary<string, object?> Result(LocatorJob job, string assembly, Dictionary<string, object?> document,
        int? selectionCount, List<object?> items, long totalMs)
    {
        ArgumentNullException.ThrowIfNull(job);
        return new(StringComparer.Ordinal)
        {
            ["schema"] = LocatorWire.Schema,
            ["job"] = LocatorWire.Entry,
            ["requestKey"] = job.RequestKey,
            ["ok"] = true,
            ["library"] = Library(assembly),
            ["read"] = job.Read,
            ["document"] = document,
            ["selectionCount"] = selectionCount,
            ["items"] = items,
            ["timing"] = new Dictionary<string, object?>(StringComparer.Ordinal) { ["totalMs"] = totalMs },
        };
    }

    /// <summary>The document node: the caller's documentRef, how it is bound, and what the worker read.</summary>
    public static Dictionary<string, object?> Document(string documentRef, string title, string path, string configuration,
        bool active) => new(StringComparer.Ordinal)
    {
        ["documentRef"] = documentRef,
        ["documentBinding"] = LocatorWire.BindingCaller,
        ["title"] = title,
        ["path"] = path,
        ["configuration"] = configuration,
        ["active"] = active,
    };

    /// <summary>
    /// A refused job's result for SW-Agent's job-failure exception: what the job was, where it stopped, the sentence,
    /// cut to <see cref="LocatorWire.FailureResultBytes"/> (SW-Agent replaces a larger one with {truncated:true}).
    /// </summary>
    public static JsonElement Failure(string requestKey, string read, string assembly, string stoppedAt, string sentence)
    {
        var clipped = sentence.Length > 4000 ? sentence[..4000] + "…" : sentence;
        var result = new Dictionary<string, object?>(StringComparer.Ordinal)
        {
            ["schema"] = LocatorWire.Schema,
            ["job"] = LocatorWire.Entry,
            ["requestKey"] = requestKey.Length > 200 ? requestKey[..200] : requestKey,
            ["ok"] = false,
            ["library"] = Library(assembly),
            ["read"] = read.Length > 40 ? read[..40] : read,
            ["stoppedAt"] = stoppedAt,
            ["failure"] = clipped,
            ["left"] = "nothing changed: a read-only job",
        };
        var element = JsonSerializer.SerializeToElement(result);
        if (JsonSerializer.SerializeToUtf8Bytes(element).Length > LocatorWire.FailureResultBytes)
            throw new InvalidOperationException("A locator failure result outgrew its limit.");
        return element;
    }
}
