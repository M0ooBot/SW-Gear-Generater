namespace GearGenerator.Jobs;

/// <summary>
/// A refusal by SolidWorks, or a SolidWorks call that failed, said as a full sentence (Python:
/// <c>swcom.SolidWorksError</c>, <c>ComError</c> included). What <see cref="IGearSolidWorks"/> throws for every
/// failure it can name. The interpreter catches it at the step that raised it, records
/// <c>(the step's label, the sentence)</c> and stops (<c>swbuild._run</c>).
/// </summary>
public class SolidWorksRefusalException : Exception
{
    public SolidWorksRefusalException()
    {
    }

    public SolidWorksRefusalException(string message) : base(message)
    {
    }

    public SolidWorksRefusalException(string message, Exception innerException) : base(message, innerException)
    {
    }
}

/// <summary>
/// <c>swcom.SenseUnreadable</c>: a gear mate's entities are not one along each gear's axis as placed, so which way it
/// turns cannot be read and nothing is guessed (<see cref="RuleH"/>). <see cref="Directions"/> and
/// <see cref="Axes"/> are what was compared, as unit vectors.
/// </summary>
public sealed class SenseUnreadableException : SolidWorksRefusalException
{
    public SenseUnreadableException()
    {
    }

    public SenseUnreadableException(string message) : base(message)
    {
    }

    public SenseUnreadableException(string message, Exception innerException) : base(message, innerException)
    {
    }

    public SenseUnreadableException(string message, IReadOnlyList<Vec3> directions, IReadOnlyList<Vec3> axes)
        : base(message)
    {
        Directions = directions;
        Axes = axes;
    }

    public IReadOnlyList<Vec3> Directions { get; } = [];
    public IReadOnlyList<Vec3> Axes { get; } = [];
}

/// <summary>
/// The job is refused before anything is made (Python: <c>jobs.model.JobError</c> for the job's text and shape,
/// <c>swbuild.BuildError</c> for the gates). The message is a full sentence.
/// </summary>
public sealed class JobRefusedException : Exception
{
    public JobRefusedException()
    {
    }

    public JobRefusedException(string message) : base(message)
    {
    }

    public JobRefusedException(string message, Exception innerException) : base(message, innerException)
    {
    }
}
