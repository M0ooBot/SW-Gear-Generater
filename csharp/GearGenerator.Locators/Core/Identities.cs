// SW-Agent's identities as texts, held to SW-Agent 690c698's own code (AssemblyObjectReference.Encode/Decode,
// AgentWriteArguments.DocumentRef, AgentAssemblySnapshot.Token and PortableReference).
//
// The tokens are SolidWorks' private persistence bytes (IModelDocExtension.GetPersistReference3), carried as canonical
// base64 and never decoded, parsed, compared byte by byte as a proof of sameness, or made up: two different byte
// strings can name one object, so sameness is IModelDocExtension.IsSamePersistentID's to say, in the document that
// issued them. What is stable and supported is the *text* SW-Agent publishes and takes back (an assembly-object
// identity) and the part-level face or edge token W9d measured surviving a reload (findings.PERSIST_REFERENCE_SURVIVES_RELOAD:
// 5 faces and 1 circular edge, on 2026 and 2024).

namespace GearGenerator.Locators;

/// <summary>Encodes and checks SW-Agent's identity texts. Pure: no SolidWorks.</summary>
public static class Identities
{
    /// <summary>A component or a mate (AssemblyObjectReference's kinds).</summary>
    public const string Component = "component";
    public const string Mate = "mate";

    /// <summary>True when <paramref name="value"/> is "document:" and a GUID in "N" form, as SW-Agent issues one.</summary>
    public static bool IsDocumentRef(string? value) =>
        value is not null && value.StartsWith(LocatorWire.DocumentRefPrefix, StringComparison.Ordinal) &&
        value.Length == LocatorWire.DocumentRefPrefix.Length + 32 &&
        Guid.TryParseExact(value.AsSpan(LocatorWire.DocumentRefPrefix.Length), "N", out _);

    /// <summary>AssemblyObjectReference.Encode: the published identity of a component or mate.</summary>
    public static string Encode(string documentRef, string kind, string token) =>
        $"{LocatorWire.IdentityPrefix}{documentRef}:{kind}:{token}";

    /// <summary>The text a component's face or edge is kept by: "component-entity:" and its part's token.</summary>
    public static string EncodeEntity(string token) => LocatorWire.EntityPrefix + token;

    /// <summary>A token as SolidWorks' bytes give it: canonical base64, empty for no bytes.</summary>
    public static string Token(byte[]? bytes) => bytes is { Length: > 0 } ? Convert.ToBase64String(bytes) : "";

    /// <summary>
    /// True when <paramref name="token"/> is non-empty canonical base64: Convert.FromBase64String then
    /// Convert.ToBase64String give the same text back (AssemblyObjectReference.Decode's test).
    /// </summary>
    public static bool IsCanonicalToken(string? token)
    {
        if (string.IsNullOrEmpty(token))
            return false;
        try
        {
            var bytes = Convert.FromBase64String(token);
            return bytes.Length > 0 && Convert.ToBase64String(bytes) == token;
        }
        catch (FormatException)
        {
            return false;
        }
    }

    /// <summary>
    /// AssemblyObjectReference.Decode(value, documentRef, kind): the token, or a refusal naming why. Refused exactly
    /// when SW-Agent refuses it: bound to another document or kind, longer than 8,192 characters, or a token that is
    /// not non-empty canonical base64.
    /// </summary>
    public static string DecodeObject(string value, string documentRef, string kind, string what)
    {
        ArgumentNullException.ThrowIfNull(value);
        var prefix = $"{LocatorWire.IdentityPrefix}{documentRef}:{kind}:";
        if (!value.StartsWith(prefix, StringComparison.Ordinal) || value.Length > LocatorWire.MaxIdentityLength)
            throw new LocatorRefusalException($"{what} is not a {kind} identity bound to the assembly {documentRef}, so it names nothing there.");
        var token = value[prefix.Length..];
        if (!IsCanonicalToken(token))
            throw new LocatorRefusalException($"{what} does not contain a canonical native token.");
        return token;
    }

    /// <summary>A face or edge reference's token: "component-entity:" and canonical base64, at most 8,192 characters.</summary>
    public static string DecodeEntity(string value, string what)
    {
        ArgumentNullException.ThrowIfNull(value);
        if (!value.StartsWith(LocatorWire.EntityPrefix, StringComparison.Ordinal) || value.Length > LocatorWire.MaxIdentityLength)
            throw new LocatorRefusalException($"{what} is not \"component-entity:\" and its part's token, the form SW-Agent keeps for a component's face or edge.");
        var token = value[LocatorWire.EntityPrefix.Length..];
        if (!IsCanonicalToken(token))
            throw new LocatorRefusalException($"{what} does not contain a canonical native token.");
        return token;
    }
}

/// <summary>A job, a target or a pick that cannot be read, said as a full sentence.</summary>
public sealed class LocatorRefusalException(string message) : Exception(message);
