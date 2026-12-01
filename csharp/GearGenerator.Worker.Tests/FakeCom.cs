using System.Reflection;
using System.Runtime.InteropServices;

namespace GearGenerator.Worker.Tests;

/// <summary>
/// A stand-in for one SolidWorks interop object (ISldWorks, ModelDoc2, ModelDocExtension …): every member the worker
/// reaches comes to <see cref="Answer"/> by its interop name (a property read is <c>get_X</c>), and every call is
/// counted in the shared <see cref="Calls"/>. A member with no answer raises, so a test sees any call it did not
/// expect. Nothing here is COM; SolidWorks is never reached.
/// </summary>
public class FakeCom : DispatchProxy
{
    public Func<string, object?[], object?> Answer { get; set; } = (member, _) =>
        throw new NotSupportedException($"The fake has no answer for {member}.");

    public List<string> Calls { get; set; } = [];

    public string Name { get; set; } = "";

    protected override object? Invoke(MethodInfo? targetMethod, object?[]? args)
    {
        var member = targetMethod?.Name ?? "?";
        Calls.Add(Name.Length > 0 ? $"{Name}.{member}" : member);
        return Answer(member, args ?? []);
    }

    /// <summary>A fake <typeparamref name="T"/> (an interop interface) answering by <paramref name="answer"/>.</summary>
    public static T Of<T>(string name, List<string> calls, Func<string, object?[], object?> answer) where T : class
    {
        var proxy = Create<T, FakeCom>();
        var fake = (FakeCom)(object)proxy;
        fake.Name = name;
        fake.Calls = calls;
        fake.Answer = answer;
        return proxy;
    }

    /// <summary>The COMException SolidWorks' proxy raises for <paramref name="hresult"/>.</summary>
    public static COMException Raise(uint hresult, string message = "The RPC server is unavailable.") =>
        new(message, unchecked((int)hresult));
}
