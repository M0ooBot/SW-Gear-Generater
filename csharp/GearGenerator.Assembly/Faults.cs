using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>How the assembly library treats an exception it did not expect, in one place.</summary>
public static class Faults
{
    /// <summary>An exception after which nothing may be attempted, not even a put-back: the process itself is
    /// failing. Everything else is caught where something must still be put back, and rethrown afterwards.</summary>
    public static bool IsFatal(Exception exception) =>
        exception is OutOfMemoryException or StackOverflowException or AccessViolationException
            or InsufficientExecutionStackException;

    /// <summary>An exception as the clause of a sentence: a sentence of ours as it is, a cancellation as such,
    /// anything else as <c>swbuild._said</c> words it.</summary>
    public static string Reason(Exception exception)
    {
        ArgumentNullException.ThrowIfNull(exception);
        return exception switch
        {
            SolidWorksRefusalException or JobRefusedException => exception.Message.TrimEnd('.'),
            OperationCanceledException => "the job was cancelled",
            _ => AssemblyBuild.Said(exception).TrimEnd('.'),
        };
    }
}
