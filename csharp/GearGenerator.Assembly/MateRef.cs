using System.Globalization;
using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>What a mate reference names (<c>swcom.Session._component_ref</c>'s cases).</summary>
public enum MateRefKind
{
    /// <summary><c>asm:planeN</c>: the assembly's own Nth reference plane in tree order.</summary>
    AssemblyPlane,

    /// <summary><c>gearK:planeN</c>: the component's part's Nth reference plane in tree order.</summary>
    ComponentPlane,

    /// <summary><c>gearK:Gear Axis</c>, <c>layout:S1 Axis</c>: a named axis feature of the component's part (a target
    /// ending in "Axis").</summary>
    ComponentAxis,

    /// <summary><c>gearK:Mid Plane</c>: a named plane feature of the component's part.</summary>
    ComponentNamedPlane,

    /// <summary><c>gearK:origin</c>: the component's origin point (<c>findings.ORIGIN_POINT</c>).</summary>
    ComponentOrigin,

    /// <summary>A bare handle: the whole component (a lock mate's two sides).</summary>
    Component,

    /// <summary><c>ext:&lt;locator id&gt;</c>: a face bound in the same attachment edit.</summary>
    ExternalFace,
}

/// <summary>
/// The plane / axis / origin recipe: one side of a mate (<c>base.Mate.a</c> or <c>.b</c>) read into what it names and
/// how SolidWorks is asked for it, as <c>swcom.Session._component_ref</c> and <c>_select_component_origin</c> select it.
/// Pure: it decides the selection, the worker makes it.
/// </summary>
/// <param name="Text">The reference as the plan wrote it.</param>
/// <param name="Kind">What it names.</param>
/// <param name="Handle">The component's plan handle (<c>gear1</c>, <c>layout</c>), or <c>asm</c>.</param>
/// <param name="Target">The part after the colon (<c>plane2</c>, <c>Gear Axis</c>, <c>origin</c>), or "" for a bare
/// component.</param>
/// <param name="PlaneIndex">For a plane by order, its 1-based index; else 0.</param>
public sealed record MateRef(string Text, MateRefKind Kind, string Handle, string Target, int PlaneIndex)
{
    /// <summary>The SelectByID2 type <c>_component_ref</c> uses for a named feature: <c>"AXIS"</c> for a target ending
    /// in "Axis", else <c>"PLANE"</c>; <c>"EXTSKETCHPOINT"</c> for an origin.</summary>
    public string SelectType => Kind switch
    {
        MateRefKind.ComponentAxis => "AXIS",
        MateRefKind.ComponentOrigin => "EXTSKETCHPOINT",
        MateRefKind.Component => "COMPONENT",
        _ => "PLANE",
    };

    /// <summary>
    /// Read one side of a mate. <paramref name="bare"/> is true for a lock mate, whose sides are bare handles. Refuses,
    /// with <c>swcom</c>'s sentence where it has one, an assembly reference that is not a plane by order, an empty
    /// handle or target, and (M3, PLAN-MCP §2.3) a user's entity by <c>ext:</c>.
    /// </summary>
    /// <exception cref="JobRefusedException">It is not a reference this library makes a mate to.</exception>
    public static MateRef Parse(string text, bool bare = false, bool allowExternal = false)
    {
        ArgumentNullException.ThrowIfNull(text);
        if (bare)
        {
            if (text.Length == 0 || text.Contains(':', StringComparison.Ordinal))
                throw new JobRefusedException($"A lock mate takes two components, and {PyText.Repr(text)} is not one.");
            return new MateRef(text, MateRefKind.Component, text, "", 0);
        }
        var colon = text.IndexOf(':', StringComparison.Ordinal);
        var handle = colon < 0 ? text : text[..colon];
        var target = colon < 0 ? "" : text[(colon + 1)..];
        if (handle.Length == 0 || target.Length == 0)
            throw new JobRefusedException($"The mate reference {PyText.Repr(text)} is not component:plane-or-feature.");
        if (handle == AssemblyFindings.ExternalRef)
        {
            if (allowExternal)
                return new MateRef(text, MateRefKind.ExternalFace, handle, target, 0);
            throw new JobRefusedException(
                $"The mate reference {PyText.Repr(text)} names a user's entity, and finding one by its persistent " +
                "reference comes with M3 (PLAN-MCP §5), so nothing is made.");
        }
        var index = PlaneNumber(target);
        if (handle == AssemblyFindings.AssemblyRef)
        {
            if (index is null)
                throw new JobRefusedException($"The assembly's own {PyText.Repr(target)} is not a plane this tool can select.");
            return new MateRef(text, MateRefKind.AssemblyPlane, handle, target, index.Value);
        }
        if (index is { } n)
            return new MateRef(text, MateRefKind.ComponentPlane, handle, target, n);
        if (target == Jobs.Findings.Origin)
            return new MateRef(text, MateRefKind.ComponentOrigin, handle, target, 0);
        return target.EndsWith("Axis", StringComparison.Ordinal)
            ? new MateRef(text, MateRefKind.ComponentAxis, handle, target, 0)
            : new MateRef(text, MateRefKind.ComponentNamedPlane, handle, target, 0);
    }

    /// <summary><c>planeN</c> with N a positive whole number (Python: <c>target.startswith("plane") and
    /// target[5:].isdigit()</c>, and N ≥ 1 by <c>select_plane_by_order</c>'s range), else null.</summary>
    public static int? PlaneNumber(string target)
    {
        ArgumentNullException.ThrowIfNull(target);
        if (!target.StartsWith("plane", StringComparison.Ordinal) || target.Length == 5)
            return null;
        var digits = target[5..];
        if (!digits.All(char.IsAsciiDigit))
            return null;
        return int.TryParse(digits, NumberStyles.None, CultureInfo.InvariantCulture, out var n) && n >= 1 ? n : null;
    }

    /// <summary>
    /// The SelectByID2 name <c>_component_ref</c> falls back to for a named feature or a plane found by order:
    /// <c>"&lt;feature&gt;@&lt;component Name2&gt;@&lt;assembly title without extension&gt;"</c>; for an origin,
    /// <c>"Point1@&lt;origin feature&gt;@&lt;component&gt;@&lt;assembly&gt;"</c> (<c>_select_component_origin</c>).
    /// </summary>
    /// <param name="reference">The reference being selected.</param>
    /// <param name="feature">The feature's name in the part: the target itself for a named feature, the Nth plane's
    /// name for a plane by order, the origin feature's name for an origin.</param>
    /// <param name="component">The component's <c>Name2</c>.</param>
    /// <param name="assemblyTitle">The assembly's <c>GetTitle</c>, with or without its extension.</param>
    public static string SelectByIdName(MateRef reference, string feature, string component, string assemblyTitle)
    {
        ArgumentNullException.ThrowIfNull(reference);
        var stem = TitleStem(assemblyTitle);
        return reference.Kind == MateRefKind.ComponentOrigin
            ? $"{AssemblyFindings.OriginPoint}@{feature}@{component}@{stem}"
            : $"{feature}@{component}@{stem}";
    }

    /// <summary><c>os.path.splitext(title)[0]</c>: the title less a final extension.</summary>
    public static string TitleStem(string title)
    {
        ArgumentNullException.ThrowIfNull(title);
        var dot = title.LastIndexOf('.');
        var slash = Math.Max(title.LastIndexOf('\\'), title.LastIndexOf('/'));
        return dot > slash + 1 ? title[..dot] : title;
    }
}
