// The assembly.locators job as Python's jobs/locators.locator_read_job writes it. Strict: an unknown key, a wrong
// type, a second key of one name or a value out of range refuses the job before anything reaches SolidWorks.
//
// {
//   "schema": 1, "job": "assembly.locators", "requestKey": "gl-…",
//   "library": { "name": "gear-generator", "minVersion": "0.4.0" },
//   "documentRef": "document:<32 hex>",              // sw_describe_document's, for the read's one target
//   "read": "selection"                               // or "references", with:
//   "references": [ { "id": "h1", "component": "assembly-object:<documentRef>:component:<token>",
//                     "entity": "component-entity:<token>", "kind": "face" } ]   // or "kind": "edge"
// }

using System.Globalization;
using System.Text.Json;

namespace GearGenerator.Locators;

/// <summary>
/// One face or edge to find again: the locator id, its component's identity and token, its entity text and token, and
/// which kind the entity is (LocatorWire.KindFace or KindEdge): the text does not say, and a token that resolves to
/// the other kind is refused by name, never measured as it.
/// </summary>
public sealed record ReferenceItem(string Id, string Component, string ComponentToken, string Entity, string EntityToken,
    string Kind = LocatorWire.KindFace);

/// <summary>An admitted assembly.locators job.</summary>
public sealed record LocatorJob(string RequestKey, string DocumentRef, string Read, IReadOnlyList<ReferenceItem> References)
{
    private static readonly string[] TopKeys = ["schema", "job", "requestKey", "library", "documentRef", "read", "references"];

    /// <summary>The job read strictly, or a <see cref="LocatorRefusalException"/> naming the first thing wrong with it.</summary>
    public static LocatorJob Parse(JsonElement job)
    {
        if (job.ValueKind != JsonValueKind.Object)
            throw new LocatorRefusalException("The locator job is not a JSON object.");
        var fields = Fields(job, "The locator job");
        foreach (var key in fields.Keys)
        {
            if (Array.IndexOf(TopKeys, key) < 0)
                throw new LocatorRefusalException($"The locator job names {Quote(key)}, which is not one of its fields.");
        }
        if (!fields.TryGetValue("schema", out var schema) || schema.ValueKind != JsonValueKind.Number ||
            !schema.TryGetInt32(out var s) || s != LocatorWire.Schema)
            throw new LocatorRefusalException($"The locator job is not schema {LocatorWire.Schema}.");
        var kind = Text(fields, "job");
        if (kind != LocatorWire.Entry)
            throw new LocatorRefusalException($"The job is {(kind.Length > 0 ? Quote(kind) : "of no kind")}, sent to the {Quote(LocatorWire.Entry)} entry, which serves {Quote(LocatorWire.Entry)} only.");
        var requestKey = Text(fields, "requestKey");
        if (requestKey.Length is 0 or > 200 || requestKey.Any(char.IsControl))
            throw new LocatorRefusalException("The locator job's requestKey is not 1 to 200 characters of one line.");
        Library(fields);
        var documentRef = Text(fields, "documentRef");
        if (!Identities.IsDocumentRef(documentRef))
            throw new LocatorRefusalException("The locator job's documentRef is not \"document:\" and a GUID's 32 hex digits, as sw_describe_document returns one.");
        var read = Text(fields, "read");
        if (read == LocatorWire.ReadSelection)
        {
            if (fields.ContainsKey("references"))
                throw new LocatorRefusalException("A selection read carries no references.");
            return new LocatorJob(requestKey, documentRef, read, []);
        }
        if (read != LocatorWire.ReadReferences)
            throw new LocatorRefusalException($"The locator job's read is {Quote(read)}; it is {Quote(LocatorWire.ReadSelection)} or {Quote(LocatorWire.ReadReferences)}.");
        if (!fields.TryGetValue("references", out var list) || list.ValueKind != JsonValueKind.Array ||
            list.GetArrayLength() is 0 or > LocatorWire.MaxReferences)
            throw new LocatorRefusalException($"A references read carries 1 to {LocatorWire.MaxReferences} references.");
        var items = new List<ReferenceItem>();
        var ids = new HashSet<string>(StringComparer.Ordinal);
        foreach (var entry in list.EnumerateArray())
        {
            if (entry.ValueKind != JsonValueKind.Object)
                throw new LocatorRefusalException("A reference is not an object.");
            var item = Fields(entry, "A reference");
            if (item.Count != 4 || !item.ContainsKey("id") || !item.ContainsKey("component") || !item.ContainsKey("entity") ||
                !item.ContainsKey("kind"))
                throw new LocatorRefusalException("A reference has exactly an id, a component, an entity and its kind.");
            var id = Text(item, "id");
            if (!IsLocatorId(id))
                throw new LocatorRefusalException($"A reference's id is 1 to {LocatorWire.MaxIdLength} letters, digits, '-' and '_', as a mate names it (ext:<id>); {Quote(id)} is not.");
            if (!ids.Add(id))
                throw new LocatorRefusalException($"Two references are both {Quote(id)}.");
            var component = Text(item, "component");
            var entity = Text(item, "entity");
            var entityKind = Text(item, "kind");
            if (entityKind is not (LocatorWire.KindFace or LocatorWire.KindEdge))
                throw new LocatorRefusalException($"The kind of {id} is {Quote(entityKind)}; a reference names a {Quote(LocatorWire.KindFace)} or an {Quote(LocatorWire.KindEdge)}.");
            var componentToken = Identities.DecodeObject(component, documentRef, Identities.Component, $"The component of {id}");
            var entityToken = Identities.DecodeEntity(entity, $"The {entityKind} reference of {id}");
            items.Add(new ReferenceItem(id, component, componentToken, entity, entityToken, entityKind));
        }
        return new LocatorJob(requestKey, documentRef, read, items);
    }

    /// <summary>locators.LOCATOR_ID: [A-Za-z0-9_-]{1,64}.</summary>
    public static bool IsLocatorId(string id) =>
        id.Length is > 0 and <= LocatorWire.MaxIdLength && id.All(c => char.IsAsciiLetterOrDigit(c) || c is '-' or '_');

    private static void Library(Dictionary<string, JsonElement> fields)
    {
        if (!fields.TryGetValue("library", out var library) || library.ValueKind != JsonValueKind.Object)
            throw new LocatorRefusalException("The locator job names no library.");
        var lib = Fields(library, "The job's library");
        if (lib.Count != 2 || Text(lib, "name") != LocatorWire.LibraryName)
            throw new LocatorRefusalException($"The locator job is not for {LocatorWire.LibraryName} (its library is a name and a minVersion).");
        var wanted = Version3(Text(lib, "minVersion"));
        var have = Version3(LocatorWire.LibraryVersion)!;
        if (wanted is null)
            throw new LocatorRefusalException("The job's library minVersion is not Major.Minor.Patch.");
        if (Compare(wanted, have) > 0)
            throw new LocatorRefusalException($"The job needs {LocatorWire.LibraryName} {Text(lib, "minVersion")} or later; this worker library is {LocatorWire.LibraryVersion}.");
    }

    private static int[]? Version3(string text)
    {
        var parts = text.Split('.');
        if (parts.Length != 3)
            return null;
        var numbers = new int[3];
        for (var i = 0; i < 3; i++)
        {
            if (parts[i].Length is 0 or > 9 || !parts[i].All(char.IsAsciiDigit) ||
                !int.TryParse(parts[i], NumberStyles.None, CultureInfo.InvariantCulture, out numbers[i]))
                return null;
        }
        return numbers;
    }

    private static int Compare(int[] a, int[] b)
    {
        for (var i = 0; i < 3; i++)
        {
            if (a[i] != b[i])
                return a[i].CompareTo(b[i]);
        }
        return 0;
    }

    private static Dictionary<string, JsonElement> Fields(JsonElement o, string what)
    {
        var fields = new Dictionary<string, JsonElement>(StringComparer.Ordinal);
        foreach (var p in o.EnumerateObject())
        {
            if (!fields.TryAdd(p.Name, p.Value))
                throw new LocatorRefusalException($"{what} names {Quote(p.Name)} twice.");
        }
        return fields;
    }

    private static string Text(Dictionary<string, JsonElement> fields, string key) =>
        fields.TryGetValue(key, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() ?? "" : "";

    internal static string Quote(string s) => "'" + s.Replace("'", "\\'", StringComparison.Ordinal) + "'";
}
