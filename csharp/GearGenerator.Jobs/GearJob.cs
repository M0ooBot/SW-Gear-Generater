namespace GearGenerator.Jobs;

/// <summary><c>jobs.model.Expect</c>: each global's value in a degree and in a radian document, by name, in the order
/// the plan adds them, and the relative tolerance <c>swbuild._verify</c> uses.</summary>
public sealed record Expect(
    IReadOnlyList<KeyValuePair<string, double>> Degrees,
    IReadOnlyList<KeyValuePair<string, double>> Radians,
    double ValueTolerance)
{
    /// <summary>The values for the trig units the document was measured to use.</summary>
    public IReadOnlyList<KeyValuePair<string, double>> For(string trig) =>
        trig == Findings.Radians ? Radians : Degrees;
}

/// <summary><c>jobs.model.Job</c>, schema 1, read and held to everything <see cref="JobReader"/> holds a part job
/// to. <see cref="Plan"/> holds no <c>SaveAs</c> and names no template.</summary>
public sealed record GearJob(string Job, string RequestKey, BuildPlan Plan, Expect Expect);
