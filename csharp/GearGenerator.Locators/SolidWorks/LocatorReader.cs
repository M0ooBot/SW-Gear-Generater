// The locator read over the SolidWorks 2024 interop, early-bound. It reads faces, and edges whose curve is a circle
// (PLAN-MCP §1.2 gear_selection: "each selected face or edge … cylinder, plane, circle"). Every member called here is a
// read: nothing is
// selected, cleared, rebuilt, activated, opened, closed, saved or edited, and the user's selection is read where it
// stands (its count, each item's type, mark, object and component). SW-Agent's verified read (VerifiedReadExecutor)
// runs around the entry and fails the job if the open documents, their contents, save flags, the UI or the ordered
// selection changed, so a member that turned out to write would fail the read, not pass unseen.
//
// Provenance of each route:
//   - The component's identity: AgentAssemblySnapshot.Read (690c698) — the assembly's IModelDocExtension.
//     GetPersistReference3 of the IComponent2 that IAssemblyDoc.GetComponents(false) enumerates, canonical base64,
//     and the AssemblyOccurrence fields read as it reads them. The selected item's component is matched to the
//     enumerated one by RCW identity, then by IsSamePersistentID (AgentAssemblySnapshot.SameIdentity).
//   - The face's or edge's part-level reference: SDK PortableReference's first step (r1, the part extension's
//     GetCorrespondingEntity2, which the SDK takes for a Face2, Edge or Vertex alike), accepted only when
//     IComponent2.GetCorresponding carries it back IsSame as the selected entity; else W9d's measured route r3
//     (findings.PERSIST_REFERENCE_ROUTE_FOR_FACES and _FOR_EDGES, 2026 34.0.0 and 2024 32.5.0): every face (or edge)
//     of the part's visible solid bodies (GetBodies2(swSolidBody, True), then GetFaces or GetEdges), prefiltered by a
//     face's area or a circle's radius, carried by GetCorresponding and compared by ISldWorks.IsSame, exactly one
//     match; then the part's GetPersistReference3, resolved by its GetObjectByPersistReference3 to Ok, of the same
//     kind, and IsSame as the part entity (W9d's acceptance). The SDK's own walk fallback is for faces only
//     (PortableReference: "if (reference is Face2 && child is PartDoc part)"); the edge walk is W9d's.
//   - Finding a face or edge again (read "references"): W9d's select_by_reference without its Select4: the assembly's
//     GetObjectByPersistReference3 for the component, taken as SDK ResolveOccurrenceReference takes it (status Ok; a
//     Component2, or a Feature whose GetSpecificFeature2 is one; the fresh token exact or IsSamePersistentID), the
//     part's for the entity (Ok, of the kind the reference names), carried into the assembly by GetCorresponding.
//   - The face's geometry: KitReader.Faces' reads (FaceRecords), on the part-level face, in part coordinates; the
//     same reads on the assembly-context face are returned as a witness only (assemblyFace), since in which frame
//     SolidWorks gives an assembly-context face's surface has not been measured.
//   - The edge's geometry (EdgeRecords): IEdge.GetCurve, ICurve.IsCircle and CircleParams, IEdge.GetCurveParams2 and
//     ICurve.Evaluate2 at the middle of its parameter range, on the part-level edge, in part coordinates; the same on
//     the assembly-context edge as a witness only (assemblyEdge). An edge whose curve is not a circle is refused when
//     selected and recorded by its ICurve.Identity when found again. Its context: the faces it bounds
//     (IEdge.GetTwoAdjacentFaces2 on the part-level edge), each measured as a face; unmeasured on SolidWorks, so a
//     context that will not read is null with the reason, and never refuses the edge.
// COM objects are dropped, not Marshal.ReleaseComObject'd, as GearGenerator.Worker drops them: an RCW is shared with
// SW-Agent's own references to the same document.
//
// Failures (Core/Failures.cs): an item SolidWorks will not read (a COM error, an object of an unexpected kind) is
// that item refused, status "failed", with what had been read of it; the other items are still read. A lost, faulted
// or busy SolidWorks, or a cancelled job, is rethrown untouched, so SW-Agent reports sw_lost, sw_faulted,
// sw_rejected or cancelled as it does for any job, never a face that "failed".

using System.Diagnostics;
using System.Runtime.InteropServices;
using SwAgent;

namespace GearGenerator.Locators;

internal sealed class LocatorReader(ISldWorks app, LocatorJob job, CancellationToken cancel)
{
    private const int AnyMark = -1;
    private readonly string documentRef = job.DocumentRef;
    private ModelDoc2 model = null!;
    private ModelDocExtension assemblyExtension = null!;
    private object?[]? components;

    /// <summary>The read's result parts: the document node, the selection count (selection read), the items.</summary>
    internal (Dictionary<string, object?> Document, int? SelectionCount, List<object?> Items) Run(string? target)
    {
        model = FindTarget(target);
        if (((IModelDoc2)model).GetType() != (int)swDocumentTypes_e.swDocASSEMBLY)
            throw new LocatorRefusalException($"{model.GetTitle()} is not an assembly; a locator is a face of a component in an assembly.");
        assemblyExtension = model.Extension ?? throw new LocatorRefusalException($"SolidWorks gave {model.GetTitle()} no extension to read references by.");
        var configuration = (model.GetActiveConfiguration() as Configuration)?.Name
            ?? throw new LocatorRefusalException($"The active configuration of {model.GetTitle()} is unreadable.");
        var document = Readings.Document(documentRef, model.GetTitle() ?? "", model.GetPathName() ?? "", configuration, IsActive());
        if (job.Read == LocatorWire.ReadSelection)
        {
            var (count, items) = ReadSelection();
            return (document, count, items);
        }
        return (document, null, ReadReferences());
    }

    // -- the target -----------------------------------------------------------------------------------------------

    /// <summary>
    /// The read's one target among the open documents, as SW-Agent's ReadScope names it: "doc:&lt;title&gt;" for an
    /// untitled document, else its path. Walked to the end; a target that two documents answer names neither.
    /// SW-Agent hands a path target over canonical (ReadScope.Canonical: subst and mapped drives, junctions, links and
    /// short names resolved), while SolidWorks gives each document's path as it was opened; so a path is matched as
    /// text first and, when no document matches so, again by Kit's SwPath identity (the same resolution).
    /// </summary>
    private ModelDoc2 FindTarget(string? target)
    {
        if (string.IsNullOrWhiteSpace(target))
            throw new LocatorRefusalException("SW-Agent gave the read no target: one params.targets, a path or doc:<title>.");
        var untitled = target.StartsWith("doc:", StringComparison.OrdinalIgnoreCase);
        var title = untitled ? target[4..] : null;
        var documents = new List<(ModelDoc2 Model, string Path)>();
        var next = app.GetFirstDocument() as ModelDoc2;
        for (var walked = 0; next is not null && walked < 100_000; walked++)
        {
            cancel.ThrowIfCancellationRequested();
            documents.Add((next, next.GetPathName() ?? ""));
            next = next.GetNext() as ModelDoc2;
        }
        var hits = untitled
            ? documents.Where(d => d.Path.Length == 0 && string.Equals(d.Model.GetTitle(), title, StringComparison.OrdinalIgnoreCase)).ToList()
            : documents.Where(d => d.Path.Length > 0 && SameText(d.Path, target)).ToList();
        if (!untitled && hits.Count == 0)
            hits = documents.Where(d => d.Path.Length > 0 && SameFile(d.Path, target)).ToList();
        if (hits.Count == 0)
            throw new LocatorRefusalException(untitled ? $"No untitled open document is titled {title}." : "The read's target is not open in SolidWorks.");
        if (hits.Count > 1)
            throw new LocatorRefusalException($"{hits.Count} open documents answer the read's target, so which one to read is not known.");
        return hits[0].Model;
    }

    /// <summary>Two paths as text: full, ignoring case (PathIdentity.Comparer's rule).</summary>
    private static bool SameText(string a, string b) => string.Equals(Full(a), Full(b), StringComparison.OrdinalIgnoreCase);

    /// <summary>
    /// Two paths as one file: as text, else by Kit's SwPath, whose equality resolves subst and mapped drives,
    /// junctions and links (PathCanonicalizer, the resolution ReadScope.Canonical uses). A path SwPath will not read
    /// matches nothing, so this can only fail to match, never match two different files.
    /// </summary>
    private static bool SameFile(string a, string b)
    {
        if (SameText(a, b))
            return true;
        try
        {
            return SwPath.From(a, CallerContext.Windows).Equals(SwPath.From(b, CallerContext.Windows));
        }
        catch (ArgumentException)
        {
            return false;
        }
    }

    private static string Full(string path)
    {
        try
        {
            return Path.GetFullPath(path);
        }
        catch (Exception error) when (error is ArgumentException or NotSupportedException or PathTooLongException)
        {
            return path;
        }
    }

    private bool IsActive()
    {
        var active = app.ActiveDoc;
        return active is not null && SameCom(active, model);
    }

    private static bool SameCom(object a, object b)
    {
        if (ReferenceEquals(a, b))
            return true;
        var pa = Marshal.GetIUnknownForObject(a);
        var pb = Marshal.GetIUnknownForObject(b);
        try
        {
            return pa == pb;
        }
        finally
        {
            Marshal.Release(pa);
            Marshal.Release(pb);
        }
    }

    // -- the selection --------------------------------------------------------------------------------------------

    private (int Count, List<object?> Items) ReadSelection()
    {
        if (model.SelectionManager is not SelectionMgr selection)
            throw new LocatorRefusalException($"SolidWorks gave {model.GetTitle()} no selection to read.");
        var count = selection.GetSelectedObjectCount2(AnyMark);
        if (count < 0)
            throw new LocatorRefusalException($"The selection count of {model.GetTitle()} is unreadable.");
        if (count > LocatorWire.MaxPicks)
            throw new LocatorRefusalException($"{count} items are selected; a locator read takes at most {LocatorWire.MaxPicks}. Select only the faces the gear is attached by.");
        var items = new List<object?>(count);
        for (var index = 1; index <= count; index++)
        {
            cancel.ThrowIfCancellationRequested();
            items.Add(ReadSelected(selection, index));
        }
        return (count, items);
    }

    /// <summary>Selected item <paramref name="index"/>, measured or refused; only a read-ending failure escapes.</summary>
    private Dictionary<string, object?> ReadSelected(SelectionMgr selection, int index)
    {
        int? type = null;
        int? mark = null;
        try
        {
            type = selection.GetSelectedObjectType3(index, AnyMark);
            mark = selection.GetSelectedObjectMark(index);
            var kind = Readings.KindOf(type);
            if (kind is null)
                return Readings.Refused("index", index, type, mark, null, LocatorWire.StatusUnsupported,
                    $"Selected item {index} is {Readings.SelectionWord(type.Value)}; a gear is attached by a face (a cylinder for its axis, a plane for its side) or by a circular edge (its axis, and the plane it lies in).", null);
            var picked = selection.GetSelectedObject6(index, AnyMark);
            object? entity = kind == LocatorWire.KindFace ? picked as Face2 : picked as Edge;
            if (entity is null)
                return Readings.Refused("index", index, type, mark, kind, LocatorWire.StatusUnreadable,
                    $"Selected item {index} is {(kind == LocatorWire.KindFace ? "a face" : "an edge")} SolidWorks did not hand over.", null);
            if (entity is Edge edge)
            {
                if (edge.GetCurve() is not Curve curve)
                    return Readings.Refused("index", index, type, mark, kind, LocatorWire.StatusUnreadable,
                        $"Selected item {index} is an edge whose curve SolidWorks did not hand over, so whether it is a circle is not known.", null);
                if (!curve.IsCircle())
                    return Readings.Refused("index", index, type, mark, kind, LocatorWire.StatusUnsupported,
                        $"Selected item {index} is an edge on {EdgeRecords.CurveWord(curve.Identity())}; an edge is read only when it is a circle or an arc of one (a gear takes its axis and its plane).", null);
            }
            if (AsComponent(selection.GetSelectedObjectsComponent4(index, AnyMark)) is not { } selected)
                return Readings.Refused("index", index, type, mark, kind, LocatorWire.StatusNotAComponent,
                    $"Selected item {index} is {(kind == LocatorWire.KindFace ? "a face" : "an edge")} of the assembly's own geometry, not of a component's part.", null);
            return ReadPick(index, type.Value, mark.Value, kind, entity, selected);
        }
        catch (Exception error) when (Failures.RefusesOneItem(error))
        {
            return Readings.Refused("index", index, type ?? 0, mark ?? 0, Readings.KindOf(type), LocatorWire.StatusFailed,
                $"SolidWorks failed reading selected item {index} ({Failures.Describe(error)}); the other items are read.", null);
        }
    }

    private Dictionary<string, object?> ReadPick(int index, int type, int mark, string kind, object entity, Component2 selected)
    {
        Dictionary<string, object?>? occurrence = null;
        var evidence = new Dictionary<string, object?>(StringComparer.Ordinal);
        try
        {
            var (component, token) = Enumerated(selected);
            var reading = Reading(component, token);
            occurrence = Readings.Occurrence(reading, documentRef);
            if (Readings.OccurrenceRefusal(reading) is { } refusal)
                return Readings.Refused("index", index, type, mark, kind, LocatorWire.StatusComponent, refusal, occurrence);
            var (part, partExtension, partPath, partConfiguration) = Part(component, reading);
            var clock = Stopwatch.StartNew();
            try
            {
                var (partEntity, route) = TieToPart(component, reading.Name, kind, entity, part, partExtension, evidence, clock);
                evidence["route"] = route;
                var entityToken = PartToken(kind, partEntity, partExtension, reading.Name, evidence);
                evidence["seconds"] = Math.Round(clock.Elapsed.TotalSeconds, 3);
                evidence.Remove("route");
                if (partEntity is Edge partEdge)
                {
                    var edgeRecord = MeasureEdge(partEdge);
                    var edgeWitness = EdgeWitness((Edge)entity, evidence);
                    var adjacent = Adjacent(partEdge, evidence);
                    return Readings.EdgeItem("index", index, type, mark, occurrence, IsTopLevel(component), partPath, partConfiguration,
                        Identities.EncodeEntity(entityToken), route, null, null, edgeRecord, edgeWitness, adjacent, evidence);
                }
                var record = Measure((Face2)partEntity);
                var witness = Witness((Face2)entity, evidence);
                return Readings.Item("index", index, type, mark, occurrence, IsTopLevel(component), partPath, partConfiguration,
                    Identities.EncodeEntity(entityToken), route, null, null, record, witness, evidence);
            }
            finally
            {
                evidence.TryAdd("seconds", Math.Round(clock.Elapsed.TotalSeconds, 3));
            }
        }
        catch (LocatorRefusalException refusal)
        {
            return Readings.Refused("index", index, type, mark, kind, LocatorWire.StatusRefused, refusal.Message, occurrence, evidence);
        }
        catch (Exception error) when (Failures.RefusesOneItem(error))
        {
            return Readings.Refused("index", index, type, mark, kind, LocatorWire.StatusFailed,
                $"SolidWorks failed reading selected item {index} ({Failures.Describe(error)}); the other items are read.", occurrence, evidence);
        }
    }

    /// <summary>
    /// An object SolidWorks gave for a component, as AgentAssemblySnapshot.ResolveOccurrenceReference takes it: a
    /// Component2, or a Feature whose GetSpecificFeature2 is one; else null.
    /// </summary>
    private static Component2? AsComponent(object? found) =>
        found as Component2 ?? (found is Feature feature ? feature.GetSpecificFeature2() as Component2 : null);

    /// <summary>
    /// The component as IAssemblyDoc.GetComponents(false) enumerates it (AgentAssemblySnapshot's inventory), and its
    /// token read from that object, so the identity is the text SW-Agent's snapshot computes for it.
    /// </summary>
    private (Component2 Component, string Token) Enumerated(Component2 selected)
    {
        components ??= Inventory();
        foreach (var item in components)
        {
            if (item is Component2 c && ReferenceEquals(c, selected))
                return (c, Token(assemblyExtension, c));
        }
        var wanted = PersistBytes(assemblyExtension, selected);
        if (wanted.Length == 0)
            throw new LocatorRefusalException($"SolidWorks gave {selected.Name2} no persistent reference in the assembly, so it has no identity.");
        Component2? match = null;
        var found = 0;
        foreach (var item in components)
        {
            cancel.ThrowIfCancellationRequested();
            if (item is not Component2 c)
                continue;
            var bytes = PersistBytes(assemblyExtension, c);
            if (bytes.Length > 0 && assemblyExtension.IsSamePersistentID(wanted, bytes) == (int)swObjectEquality.swObjectSame)
            {
                found++;
                match ??= c;
            }
        }
        if (found != 1)
            throw new LocatorRefusalException($"The selected item's component {selected.Name2} is {(found == 0 ? "not" : $"{found} times")} in the assembly's component inventory, so its identity is not known.");
        return (match!, Token(assemblyExtension, match!));
    }

    private object?[] Inventory()
    {
        if (model is not AssemblyDoc assembly)
            throw new LocatorRefusalException($"{model.GetTitle()} is not an assembly.");
        var raw = Objects(assembly.GetComponents(false));
        if (raw.Length > 65_536 || assembly.GetComponentCount(false) != raw.Length)
            throw new LocatorRefusalException("SolidWorks returned an incomplete component inventory.");
        return raw;
    }

    /// <summary>AgentAssemblySnapshot.Read's readings of one component.</summary>
    private static OccurrenceReading Reading(Component2 component, string token)
    {
        var suppression = component.GetSuppression2();
        var frame = component.Transform2?.ArrayData as double[];
        var child = component.GetModelDoc2() as ModelDoc2;
        return new OccurrenceReading(token, component.Name2 ?? "", component.GetPathName() ?? "",
            component.ReferencedConfiguration ?? "", suppression, component.IsFixed(), component.IsVirtual, frame,
            child?.GetSaveFlag());
    }

    private static bool IsTopLevel(Component2 component) => component.GetParent() is null;

    /// <summary>
    /// The component's part, loaded and showing the configuration the component references, with the path and the
    /// active configuration read from the part document itself (the item's partPath and partConfiguration).
    /// </summary>
    private static (ModelDoc2 Part, ModelDocExtension Extension, string Path, string Configuration) Part(Component2 component, OccurrenceReading reading)
    {
        if (component.GetModelDoc2() is not ModelDoc2 part)
            throw new LocatorRefusalException($"The part of {reading.Name} is not loaded, so its faces and edges cannot be tied to the part.");
        if (part is not PartDoc)
            throw new LocatorRefusalException($"{reading.Name} is a sub-assembly; a locator is a face or edge of a part's component.");
        var path = part.GetPathName() ?? "";
        if (!reading.Virtual && !SameFile(path, reading.Path))
            throw new LocatorRefusalException($"{reading.Name} does not bind its recorded part file.");
        var active = (part.GetActiveConfiguration() as Configuration)?.Name ?? "";
        if (active != reading.Configuration)
            throw new LocatorRefusalException($"{reading.Name} shows configuration '{reading.Configuration}' of its part, but the part document has '{active}' active, so the entity cannot be read in the configuration the component shows.");
        var extension = part.Extension ?? throw new LocatorRefusalException($"SolidWorks gave the part of {reading.Name} no extension to read references by.");
        return (part, extension, path, active);
    }

    // -- tying a selected face or edge to its part (r1, then r3) ------------------------------------------------------

    private (object PartEntity, string Route) TieToPart(Component2 component, string name, string kind, object entity, ModelDoc2 part,
        ModelDocExtension partExtension, Dictionary<string, object?> evidence, Stopwatch clock)
    {
        if (partExtension.GetCorrespondingEntity2(entity) is { } corresponding && IsKind(corresponding, kind) &&
            CarriesBackTo(component, corresponding, entity))
        {
            evidence["walked"] = 0;
            evidence["prefiltered"] = 0;
            evidence["carried"] = 1;
            evidence["matches"] = 1;
            return (corresponding, LocatorWire.RouteCorresponding);
        }

        // W9d's prefilter key of the selected entity, read once: a face's area, an edge's circle radius.
        Func<object, bool> mayMatch;
        if (kind == LocatorWire.KindFace)
        {
            var selectedArea = Area((Face2)entity);
            mayMatch = candidate => Readings.AreaMayMatch(selectedArea, Area((Face2)candidate));
        }
        else
        {
            var (_, selectedRadius) = CircleKey((Edge)entity);
            mayMatch = candidate =>
            {
                var (circle, radius) = CircleKey((Edge)candidate);
                return Readings.RadiusMayMatch(selectedRadius, circle, radius);
            };
        }
        var bodies = Objects(((PartDoc)part).GetBodies2((int)swBodyType_e.swSolidBody, true));
        var walked = 0;
        var prefiltered = 0;
        var carried = 0;
        object? match = null;
        var matches = 0;
        foreach (var bodyObject in bodies)
        {
            if (bodyObject is not Body2 body)
                throw new LocatorRefusalException($"A body of {name}'s part is unreadable.");
            foreach (var candidate in Objects(kind == LocatorWire.KindFace ? body.GetFaces() : body.GetEdges()))
            {
                cancel.ThrowIfCancellationRequested();
                if (candidate is null || !IsKind(candidate, kind))
                    throw new LocatorRefusalException($"A{(kind == LocatorWire.KindEdge ? "n" : "")} {kind} of {name}'s part is unreadable.");
                walked++;
                // The clock bounds the prefilter's reads too: on 2024 reading an edge's key cost more than carrying it
                // (findings, the 2024 PERSIST_REFERENCE_ROUTE_FOR_EDGES note).
                if (clock.Elapsed.TotalSeconds > LocatorWire.WalkSeconds)
                    throw Capped();
                if (!mayMatch(candidate))
                    continue;
                prefiltered++;
                if (carried == LocatorWire.WalkCandidates || clock.Elapsed.TotalSeconds > LocatorWire.WalkSeconds)
                    throw Capped();
                carried++;
                if (CarriesBackTo(component, candidate, entity))
                {
                    matches++;
                    match ??= candidate;
                }
            }
        }
        Count();
        if (Readings.WalkVerdict(matches, name, kind) is { } verdict)
            throw new LocatorRefusalException(verdict);
        return (match!, LocatorWire.RouteWalk);

        void Count()
        {
            evidence["walked"] = walked;
            evidence["prefiltered"] = prefiltered;
            evidence["carried"] = carried;
            evidence["matches"] = matches;
        }

        LocatorRefusalException Capped()
        {
            Count();
            return new LocatorRefusalException($"The walk of {name}'s part stopped at its cap ({LocatorWire.WalkCandidates} {kind}s carried or {LocatorWire.WalkSeconds:0} s) before the selected {kind} was tied to it; nothing is guessed.");
        }
    }

    private static bool IsKind(object? entity, string kind) => kind == LocatorWire.KindFace ? entity is Face2 : entity is Edge;

    /// <summary>W9d r3's test: the part entity carried into the assembly by GetCorresponding is the selected one.</summary>
    private bool CarriesBackTo(Component2 component, object partEntity, object entity)
    {
        var back = component.GetCorresponding(partEntity);
        return back is not null && (ReferenceEquals(back, entity) || app.IsSame(back, entity) == (int)swObjectEquality.swObjectSame);
    }

    /// <summary>
    /// The entity's part-level token, accepted only when it resolves Ok in the part to an entity of the same kind that
    /// is the same one (W9d's acceptance, swcom.entity_references: "Ok (0), its own kind and IsSame").
    /// </summary>
    private string PartToken(string kind, object partEntity, ModelDocExtension partExtension, string name, Dictionary<string, object?> evidence)
    {
        var bytes = PersistBytes(partExtension, partEntity);
        if (bytes.Length == 0)
            throw new LocatorRefusalException($"SolidWorks gave the {kind} of {name} no persistent reference in its part.");
        var resolved = partExtension.GetObjectByPersistReference3(bytes, out var status);
        evidence["resolveStatus"] = StatusWord(status);
        if (status != (int)swPersistReferencedObjectStates_e.swPersistReferencedObject_Ok || !IsKind(resolved, kind) ||
            !(ReferenceEquals(resolved, partEntity) || app.IsSame(resolved, partEntity) == (int)swObjectEquality.swObjectSame))
            throw new LocatorRefusalException($"The {kind} of {name} does not resolve back to itself by its part reference ({StatusWord(status)}), so it cannot be found again.");
        return Identities.Token(bytes);
    }

    // -- finding faces and edges again by reference ----------------------------------------------------------------

    private List<object?> ReadReferences()
    {
        var items = new List<object?>(job.References.Count);
        foreach (var item in job.References)
        {
            cancel.ThrowIfCancellationRequested();
            items.Add(ReadReference(item));
        }
        return items;
    }

    /// <summary>
    /// One reference found again, or refused with a status that says whether SolidWorks itself answered "not there"
    /// (deleted, suppressed, another object or another kind) or it only could not be read; only a read-ending failure
    /// escapes.
    /// </summary>
    private Dictionary<string, object?> ReadReference(ReferenceItem item)
    {
        Dictionary<string, object?>? occurrence = null;
        var evidence = new Dictionary<string, object?>(StringComparer.Ordinal);
        var kind = item.Kind;
        try
        {
            var given = Convert.FromBase64String(item.ComponentToken);
            var found = assemblyExtension.GetObjectByPersistReference3(given, out var status);
            evidence["componentStatus"] = StatusWord(status);
            if (status != (int)swPersistReferencedObjectStates_e.swPersistReferencedObject_Ok)
                return Readings.Refused("id", item.Id, null, null, kind, StatusWord(status),
                    $"The component of {item.Id} resolves {StatusWord(status)} in the assembly, so the {kind} is not there to find.", null, evidence);
            if (AsComponent(found) is not { } component)
                return Readings.Refused("id", item.Id, null, null, kind, LocatorWire.StatusNotAComponent,
                    $"The component identity of {item.Id} resolves to something that is not a component.", null, evidence);
            var identityMatch = Match(assemblyExtension, given, PersistBytes(assemblyExtension, component));
            if (identityMatch is null)
                return Readings.Refused("id", item.Id, null, null, kind, LocatorWire.StatusMismatch,
                    $"The component identity of {item.Id} resolved to another component.", null, evidence);
            var reading = Reading(component, item.ComponentToken);
            occurrence = Readings.Occurrence(reading, documentRef);
            if (Readings.OccurrenceRefusal(reading) is { } refusal)
                return Readings.Refused("id", item.Id, null, null, kind, LocatorWire.StatusComponent, refusal, occurrence, evidence);
            var (_, partExtension, partPath, partConfiguration) = Part(component, reading);
            var entity = Convert.FromBase64String(item.EntityToken);
            var resolved = partExtension.GetObjectByPersistReference3(entity, out var entityStatus);
            evidence["resolveStatus"] = StatusWord(entityStatus);
            if (entityStatus != (int)swPersistReferencedObjectStates_e.swPersistReferencedObject_Ok)
                return Readings.Refused("id", item.Id, null, null, kind, StatusWord(entityStatus),
                    $"The {kind} {item.Id} of {reading.Name} resolves {StatusWord(entityStatus)} in its part, so it is not there to find.", occurrence, evidence);
            if (resolved is null || !IsKind(resolved, kind))
                return Readings.Refused("id", item.Id, null, null, kind,
                    kind == LocatorWire.KindFace ? LocatorWire.StatusNotAFace : LocatorWire.StatusNotAnEdge,
                    $"The reference of {item.Id} resolves in {reading.Name}'s part to something that is not {(kind == LocatorWire.KindFace ? "a face" : "an edge")}.", occurrence, evidence);
            var entityMatch = Match(partExtension, entity, PersistBytes(partExtension, resolved));
            if (entityMatch is null)
                return Readings.Refused("id", item.Id, null, null, kind, LocatorWire.StatusMismatch,
                    $"The {kind} reference of {item.Id} resolved to another {kind}.", occurrence, evidence);
            var inAssembly = component.GetCorresponding(resolved);
            if (inAssembly is null || !IsKind(inAssembly, kind))
                return Readings.Refused("id", item.Id, null, null, kind, LocatorWire.StatusNotCarried,
                    $"The {kind} {item.Id} of {reading.Name} cannot be carried into the assembly (GetCorresponding gave no {kind}).", occurrence, evidence);
            if (resolved is Edge partEdge)
            {
                var edgeRecord = MeasureEdge(partEdge);
                var edgeWitness = EdgeWitness((Edge)inAssembly, evidence);
                var adjacent = Adjacent(partEdge, evidence);
                return Readings.EdgeItem("id", item.Id, null, null, occurrence, IsTopLevel(component), partPath, partConfiguration, item.Entity,
                    LocatorWire.RouteResolve, identityMatch, entityMatch, edgeRecord, edgeWitness, adjacent, evidence);
            }
            var record = Measure((Face2)resolved);
            var witness = Witness((Face2)inAssembly, evidence);
            return Readings.Item("id", item.Id, null, null, occurrence, IsTopLevel(component), partPath, partConfiguration, item.Entity,
                LocatorWire.RouteResolve, identityMatch, entityMatch, record, witness, evidence);
        }
        catch (LocatorRefusalException refusal)
        {
            return Readings.Refused("id", item.Id, null, null, kind, LocatorWire.StatusRefused, refusal.Message, occurrence, evidence);
        }
        catch (Exception error) when (Failures.RefusesOneItem(error))
        {
            return Readings.Refused("id", item.Id, null, null, kind, LocatorWire.StatusFailed,
                $"SolidWorks failed finding {item.Id} again ({Failures.Describe(error)}); the other references are read.", occurrence, evidence);
        }
    }

    /// <summary>
    /// Exact when the fresh token is the given text; else same-persistent-id when SolidWorks' IsSamePersistentID says
    /// so (AgentAssemblySnapshot.SameIdentity's rule); else null: the token resolved to another object.
    /// </summary>
    private static string? Match(ModelDocExtension extension, byte[] given, byte[] fresh)
    {
        if (fresh.Length > 0 && Identities.Token(fresh) == Identities.Token(given))
            return LocatorWire.MatchExact;
        if (fresh.Length > 0 && extension.IsSamePersistentID(given, fresh) == (int)swObjectEquality.swObjectSame)
            return LocatorWire.MatchSamePersistentId;
        return null;
    }

    // -- measuring a face ------------------------------------------------------------------------------------------

    /// <summary>The face as a Kit.Read.Faces record (FaceRecords), from KitReader.Faces' own reads.</summary>
    internal static Dictionary<string, object?> Measure(Face2 face)
    {
        if (face.GetSurface() is not Surface surface)
            throw new LocatorRefusalException("SolidWorks returned invalid surface for the face.");
        var identity = surface.Identity();
        switch (identity)
        {
            case FaceRecords.PlaneSurface:
                return FaceRecords.Plane(Doubles(surface.PlaneParams), face.FaceInSurfaceSense(), Doubles(face.GetBox()), face.GetArea());
            case FaceRecords.CylinderSurface:
                var uv = Doubles(face.GetUVBounds());
                if (uv.Length != 4 || !uv.All(double.IsFinite) || uv[1] <= uv[0] || uv[3] <= uv[2])
                    throw new LocatorRefusalException("SolidWorks returned invalid cylinder trim bounds for the face.");
                var u = uv[0] + (uv[1] - uv[0]) / 2;
                var low = Doubles(surface.Evaluate(u, uv[2], 1, 0));
                var high = Doubles(surface.Evaluate(u, uv[3], 0, 0));
                return FaceRecords.Cylinder(Doubles(surface.CylinderParams), uv, low, high, face.FaceInSurfaceSense(), face.GetArea());
            default:
                return FaceRecords.Other(identity);
        }
    }

    /// <summary>
    /// The assembly-context face measured the same way, as a witness; null with the reason when it will not read. The
    /// witness is unmeasured evidence and refuses nothing, so no failure of its own (but a read-ending one) escapes it.
    /// </summary>
    private static Dictionary<string, object?>? Witness(Face2 face, Dictionary<string, object?> evidence)
    {
        try
        {
            evidence["witness"] = null;
            return Measure(face);
        }
        catch (LocatorRefusalException refusal)
        {
            evidence["witness"] = refusal.Message;
            return null;
        }
        catch (Exception error) when (Failures.RefusesOneItem(error))
        {
            evidence["witness"] = $"SolidWorks failed measuring the assembly face ({Failures.Describe(error)}).";
            return null;
        }
    }

    // -- measuring an edge ------------------------------------------------------------------------------------------

    /// <summary>
    /// The edge as an EdgeRecords record: a circle (CircleParams, the edge's ends and parameter range by
    /// GetCurveParams2, its middle by Evaluate2), or the curve's ICurve.Identity when it is not a circle.
    /// </summary>
    private static Dictionary<string, object?> MeasureEdge(Edge edge)
    {
        if (edge.GetCurve() is not Curve curve)
            throw new LocatorRefusalException("SolidWorks returned invalid curve for the edge.");
        if (!curve.IsCircle())
            return EdgeRecords.Other(curve.Identity());
        var ends = Doubles(edge.GetCurveParams2());
        if (ends.Length < 8 || !double.IsFinite(ends[6]) || !double.IsFinite(ends[7]) || !(ends[7] > ends[6]))
            throw new LocatorRefusalException("SolidWorks returned invalid edge parameter range for the edge.");
        var middle = Doubles(curve.Evaluate2(ends[6] + (ends[7] - ends[6]) / 2, 0));
        return EdgeRecords.Circle(Doubles(curve.CircleParams), ends, middle);
    }

    /// <summary>The assembly-context edge measured the same way, a witness only (as <see cref="Witness"/> for a face).</summary>
    private static Dictionary<string, object?>? EdgeWitness(Edge edge, Dictionary<string, object?> evidence)
    {
        try
        {
            evidence["witness"] = null;
            return MeasureEdge(edge);
        }
        catch (LocatorRefusalException refusal)
        {
            evidence["witness"] = refusal.Message;
            return null;
        }
        catch (Exception error) when (Failures.RefusesOneItem(error))
        {
            evidence["witness"] = $"SolidWorks failed measuring the assembly edge ({Failures.Describe(error)}).";
            return null;
        }
    }

    /// <summary>
    /// The faces the part-level edge bounds (IEdge.GetTwoAdjacentFaces2; a null entry, an open edge's missing side,
    /// dropped), each measured as a face in the part's coordinates: the edge's context. Null when they will not read,
    /// with the reason in the evidence ("adjacent"); unmeasured on SolidWorks, so it never refuses the edge.
    /// </summary>
    private static List<object?>? Adjacent(Edge edge, Dictionary<string, object?> evidence)
    {
        try
        {
            var faces = Objects(edge.GetTwoAdjacentFaces2()).Where(f => f is not null).ToArray();
            if (faces.Length is < 1 or > 2 || faces.Any(f => f is not Face2))
            {
                evidence["adjacent"] = $"SolidWorks gave {faces.Length} faces beside the edge, not one or two faces.";
                return null;
            }
            var records = faces.Select(f => (object?)Measure((Face2)f!)).ToList();
            evidence["adjacent"] = null;
            return records;
        }
        catch (LocatorRefusalException refusal)
        {
            evidence["adjacent"] = refusal.Message;
            return null;
        }
        catch (Exception error) when (Failures.RefusesOneItem(error))
        {
            evidence["adjacent"] = $"SolidWorks failed reading the faces beside the edge ({Failures.Describe(error)}).";
            return null;
        }
    }

    /// <summary>
    /// W9d's edge key (swcom._walk_key for an edge): whether the curve is a circle, and its radius (CircleParams[6]);
    /// (null, null) when it does not read, which keeps the candidate. A lost SolidWorks escapes.
    /// </summary>
    private static (bool? Circle, double? Radius) CircleKey(Edge edge)
    {
        try
        {
            if (edge.GetCurve() is not Curve curve)
                return (null, null);
            if (!curve.IsCircle())
                return (false, null);
            var p = Doubles(curve.CircleParams);
            return (true, p.Length == 7 && double.IsFinite(p[6]) ? p[6] : null);
        }
        catch (Exception error) when (Failures.RefusesOneItem(error))
        {
            return (null, null);
        }
    }

    private static double? Area(Face2 face)
    {
        try
        {
            var area = face.GetArea();
            return double.IsFinite(area) ? area : null;
        }
        catch (Exception error) when (Failures.RefusesOneItem(error))
        {
            return null;          // a key that does not read keeps the candidate (W9d's prefilter); a lost SolidWorks escapes
        }
    }

    // -- small reads -----------------------------------------------------------------------------------------------

    private static byte[] PersistBytes(ModelDocExtension extension, object entity) =>
        extension.GetPersistReference3(entity) as byte[] ?? [];

    private static string Token(ModelDocExtension extension, object entity) => Identities.Token(PersistBytes(extension, entity));

    private static string StatusWord(int status)
    {
        var name = Enum.GetName(typeof(swPersistReferencedObjectStates_e), status);
        const string prefix = "swPersistReferencedObject_";
        return name is null ? $"status {status}" : (name.StartsWith(prefix, StringComparison.Ordinal) ? name[prefix.Length..] : name).ToLowerInvariant();
    }

    private static object?[] Objects(object? value) => value switch
    {
        null => [],
        object?[] list => list,
        Array array => array.Cast<object?>().ToArray(),
        _ => [value],
    };

    private static double[] Doubles(object? value) => value switch
    {
        double[] d => d,
        object?[] list when list.All(v => v is double) => list.Select(v => (double)v!).ToArray(),
        _ => [],
    };
}
