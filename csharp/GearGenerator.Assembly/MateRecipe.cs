using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>
/// The mate recipe: the fifteen arguments <c>IAssemblyDoc.AddMate5</c> is called with for each mate kind, in its own
/// order, exactly as <c>swcom.Session.add_mate</c>, <c>_gear_mate</c> and <c>_lock_mate</c> build them (the status is
/// the out parameter, not part of the row), and which dimension the made mate must carry. Pure.
/// </summary>
/// <param name="Type"><c>swMateType_e</c>.</param>
/// <param name="Align"><c>swMateAlign_e</c>: always <see cref="AssemblyFindings.MateAlignClosest"/>.</param>
/// <param name="Flip">A point distance below zero, or a gear mate's Flip.</param>
/// <param name="Distance">Metres, given three times (value, upper, lower), as Python gives it.</param>
/// <param name="GearNumerator">The gear ratio's numerator (the first selection's teeth), else 1.</param>
/// <param name="GearDenominator">The gear ratio's denominator, else 1.</param>
/// <param name="Angle">Radians, given three times.</param>
/// <param name="Wanted">The <c>SystemValue</c> the mate's one driving dimension must have (metres or radians), or
/// null for a mate with no dimension (coincident, point, gear, lock).</param>
public sealed record MateRecipe(int Type, int Align, bool Flip, double Distance, double GearNumerator,
                                double GearDenominator, double Angle, double? Wanted)
{
    /// <summary>AddMate5's arguments before its status, as plain values in its order (for the call and its log).</summary>
    public object[] Arguments() =>
    [
        Type, Align, Flip, Distance, Distance, Distance, GearNumerator, GearDenominator, Angle, Angle, Angle,
        false, false, 0,
    ];

    /// <summary>The row for one mate op (<c>kind</c>, <c>value</c> in mm or degrees, the gear <c>ratio</c> and
    /// <c>flip</c>).</summary>
    /// <exception cref="JobRefusedException">There is no verified mate type for the kind (<c>add_mate</c>'s
    /// "There is no verified mate type for …").</exception>
    public static MateRecipe For(string kind, double value, double ratioA, double ratioB, bool flip, bool externalFace = false)
    {
        ArgumentNullException.ThrowIfNull(kind);
        if (!AssemblyFindings.MateTypes.TryGetValue(kind, out var type) && !(externalFace && kind == "concentric"))
            throw new JobRefusedException($"There is no verified mate type for {PyText.Repr(kind)}.");
        if (kind == "concentric")
            type = AssemblyFindings.MateConcentric;
        const int align = AssemblyFindings.MateAlignClosest;
        switch (kind)
        {
            case "gear":
            {
                var (numerator, denominator) = AssemblyFindings.GearMateNumeratorFirst ? (ratioA, ratioB) : (ratioB, ratioA);
                return new MateRecipe(type, align, flip, 0.0, numerator, denominator, 0.0, null);
            }
            case "lock":
                return new MateRecipe(type, align, false, 0.0, 1.0, 1.0, 0.0, null);
        }
        var distance = type == AssemblyFindings.MateDistance ? Math.Abs(value) / Frames.MmPerMetre : 0.0;
        var angle = type == AssemblyFindings.MateAngle ? value * Math.PI / 180.0 : 0.0;
        // A point distance is taken along the plane's normal; a negative one is flipped (probe nonparallel_mates).
        var flipped = kind == "point distance" && value < 0;
        double? wanted = type == AssemblyFindings.MateDistance ? distance : type == AssemblyFindings.MateAngle ? angle : null;
        return new MateRecipe(type, align, flipped, distance, 1.0, 1.0, angle, wanted);
    }

    /// <summary><c>swbuild._status_sentence</c>: null for a sound AddMate5 status, else the mate check's sentence.</summary>
    public static string? StatusSentence(string name, int? status) => status switch
    {
        AssemblyFindings.AddMateNoError => null,
        AssemblyFindings.AddMateOverDefined => $"The mate {name} over-defines the assembly.",
        null => $"SolidWorks gave no answer when making the mate {name}.",
        _ => $"SolidWorks answered {PyText.Int(status.Value)} when making the mate {name}.",
    };
}
