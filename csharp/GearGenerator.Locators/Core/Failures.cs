// Which exceptions end the whole read and which refuse one item only. Pure: no SolidWorks.
//
// SW-Agent's runner (ExtensionJobRunner.Execute at 690c698) rethrows a cause ComErrors.IsDisconnect or
// ComErrors.IsServerFault names as itself, so JobErrors.ClassifyKnown reports sw_lost or sw_faulted; and it reports
// RPC_E_CALL_REJECTED / RPC_E_SERVERCALL_RETRYLATER as sw_rejected ("retry shortly"). A per-item catch that swallowed
// one of those would turn a lost, damaged or busy SolidWorks into a face that "failed", so they always end the read,
// as does cancellation. Anything else SolidWorks or the interop throws while one item is read (another HRESULT, an
// object of an unexpected kind, a bad SAFEARRAY) refuses that item, by name, and the others are still read.

using System.Globalization;
using System.Runtime.InteropServices;

namespace GearGenerator.Locators;

/// <summary>Tells a SolidWorks that is gone, faulted or busy apart from one item SolidWorks would not read.</summary>
public static class Failures
{
    /// <summary>RPC_E_SERVERFAULT: SolidWorks failed inside the call and keeps running, damaged (ComErrors.ServerFault).</summary>
    public const int ServerFault = unchecked((int)0x80010105);

    /// <summary>RPC_E_CALL_REJECTED and RPC_E_SERVERCALL_RETRYLATER: SolidWorks is busy (ComErrors.IsRejected).</summary>
    public const int CallRejected = unchecked((int)0x80010001);
    public const int ServerCallRetryLater = unchecked((int)0x8001010A);

    /// <summary>SW-Agent's ComErrors.IsDisconnect HRESULTs at 690c698: SolidWorks exited or its connection broke.</summary>
    public static bool IsDisconnect(int hr) => unchecked((uint)hr) is
        0x80010007u     // RPC_E_SERVERDIED
        or 0x8001000Au  // RPC_E_CONNECTION_TERMINATED
        or 0x80010108u  // RPC_E_DISCONNECTED
        or 0x80010012u  // RPC_E_SERVER_DIED_DNE
        or 0x800706BAu  // RPC_S_SERVER_UNAVAILABLE
        or 0x800706BEu  // RPC_S_CALL_FAILED
        or 0x800706BFu  // RPC_S_CALL_FAILED_DNE
        or 0x80080005u; // CO_E_SERVER_EXEC_FAILURE

    /// <summary>
    /// True when <paramref name="error"/>, or one it wraps, means the read cannot go on: SolidWorks lost, faulted
    /// inside a call, or refusing calls; the job cancelled; or a released COM wrapper (a fault of this code, which
    /// SW-Agent's ComErrors.IsDisconnect also declines to call a lost SolidWorks). Such an error is rethrown untouched.
    /// </summary>
    public static bool EndsTheRead(Exception error)
    {
        ArgumentNullException.ThrowIfNull(error);
        for (var e = error; e is not null; e = e.InnerException)
        {
            if (e is OperationCanceledException or InvalidComObjectException or OutOfMemoryException)
                return true;
            if (e is COMException com && (IsDisconnect(com.HResult) || com.HResult is ServerFault or CallRejected or ServerCallRetryLater))
                return true;
        }
        return false;
    }

    /// <summary>
    /// True when <paramref name="error"/> refuses only the item being read: a COM error or interop failure that does
    /// not end the read (<see cref="EndsTheRead"/>). A NullReferenceException or the like is a fault of this code and
    /// is not caught as an item's.
    /// </summary>
    public static bool RefusesOneItem(Exception error) =>
        error is COMException or InvalidCastException or ArgumentException or NotImplementedException or
            SafeArrayTypeMismatchException or SafeArrayRankMismatchException or InvalidOleVariantTypeException &&
        !EndsTheRead(error);

    /// <summary>What failed, for the item's sentence: the exception's kind, its HRESULT, its message cut to 200 characters.</summary>
    public static string Describe(Exception error)
    {
        ArgumentNullException.ThrowIfNull(error);
        var message = (error.Message ?? "").ReplaceLineEndings(" ").Trim();
        if (message.Length > 200)
            message = message[..200] + "…";
        var hr = "0x" + error.HResult.ToString("X8", CultureInfo.InvariantCulture);
        return message.Length == 0 ? $"{error.GetType().Name} {hr}" : $"{error.GetType().Name} {hr}: {message}";
    }
}
