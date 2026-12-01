using System.Reflection;
using System.Runtime.Loader;
using System.Text.Json;
using System.Text.Json.Nodes;
using SolidWorks.Interop.sldworks;
using SwAgent;
using SwAgent.Extensions;

namespace GearGenerator.Worker.Tests;

/// <summary>
/// SW-Agent's own code, reached by reflection: its internals are not this repository's to call, but the worker's
/// results must be what they accept. Everything here is the SDK's built SwAgent.Host (SwAgentHostDir), never a copy.
/// <list type="bullet">
/// <item><see cref="Walk"/>: QueryResultWalker.CaptureScriptResult, what ScriptContext.SetResult runs on a job's
/// value in the worker (JobRunner.ExecuteVerifiedScript and the agent-write act).</item>
/// <item><see cref="IsDisconnect"/> and <see cref="IsServerFault"/>: ComErrors, which ExtensionJobRunner.Execute asks
/// of what an entry throws before deciding sw_lost or a failed extension.</item>
/// <item><see cref="Context"/>: a real ExtensionJobContext over a real ScriptContext whose SetResult capture is the
/// walker, through their internal constructors.</item>
/// </list>
/// </summary>
internal static class Sdk
{
    private static readonly Lazy<Assembly> Host = new(LoadHost);

    public static string HostDirectory
    {
        get
        {
            var given = System.Environment.GetEnvironmentVariable("SwAgentHostDir");
            if (string.IsNullOrEmpty(given))
            {
                given = typeof(Sdk).Assembly.GetCustomAttributes<AssemblyMetadataAttribute>()
                    .FirstOrDefault(a => a.Key == "SwAgentHostDir")?.Value;
            }
            if (string.IsNullOrEmpty(given) || !File.Exists(Path.Combine(given, "SwAgent.Host.dll")))
            {
                throw new InvalidOperationException(
                    "Set SwAgentHostDir (environment variable, or the property at build) to a built SW-Agent worker " +
                    $"folder holding SwAgent.Host.dll; it is {(string.IsNullOrEmpty(given) ? "unset" : given)}.");
            }
            return given;
        }
    }

    private static Assembly LoadHost()
    {
        var folder = HostDirectory;
        // SwAgent.Kit, .Extensions and the interop are this test's own (the same build); the rest come from the host's
        // folder when SwAgent.Host asks for them.
        AssemblyLoadContext.Default.Resolving += (context, name) =>
        {
            var file = Path.Combine(folder, name.Name + ".dll");
            return File.Exists(file) ? context.LoadFromAssemblyPath(file) : null;
        };
        return AssemblyLoadContext.Default.LoadFromAssemblyPath(Path.Combine(folder, "SwAgent.Host.dll"));
    }

    private static Type HostType(string name) =>
        Host.Value.GetType(name, throwOnError: true)!;

    private static MethodInfo Static(Type type, string name, int parameters) =>
        type.GetMethods(BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic)
            .Single(m => m.Name == name && m.GetParameters().Length == parameters);

    private static object? Invoke(MethodInfo method, params object?[] args)
    {
        try
        {
            return method.Invoke(null, args);
        }
        catch (TargetInvocationException x) when (x.InnerException is not null)
        {
            System.Runtime.ExceptionServices.ExceptionDispatchInfo.Capture(x.InnerException).Throw();
            throw;
        }
    }

    /// <summary>The walker's JSON for <paramref name="value"/>, as a script's SetResult captures it; throws the
    /// walker's QueryValueException where SW-Agent would refuse it.</summary>
    public static JsonNode? Walk(object? value) =>
        (JsonNode?)Invoke(Static(HostType("SwAgent.Host.Query.QueryResultWalker"), "CaptureScriptResult", 4),
            value, CallerContext.Windows, CancellationToken.None, null);

    /// <summary>The walker's JSON for <paramref name="value"/> under a QueryResultLimits of
    /// <paramref name="maxCharacters"/> (the default depth), the walker's own type built by its constructor.</summary>
    public static JsonNode? Walk(object? value, long maxCharacters)
    {
        var limitsType = HostType("SwAgent.Host.Query.QueryResultLimits");
        var depth = (int)limitsType.GetProperty("MaxDepth")!.GetValue(
            limitsType.GetProperty("Default", BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic)!.GetValue(null))!;
        var limits = Activator.CreateInstance(limitsType, BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic,
            null, [depth, maxCharacters], null);
        return (JsonNode?)Invoke(Static(HostType("SwAgent.Host.Query.QueryResultWalker"), "CaptureScriptResult", 4),
            value, CallerContext.Windows, CancellationToken.None, limits);
    }

    /// <summary>Whether the walker's refusal is its size refusal ("makes the result larger than about …").</summary>
    public static bool IsSizeRefusal(Exception x) =>
        x.GetType().Name == "QueryValueException" && x.Message.Contains("makes the result larger than", StringComparison.Ordinal);

    /// <summary>
    /// What SW-Agent's walker itself charges for <paramref name="value"/>, found from the walker alone: the smallest
    /// MaxCharacters it walks the value under (the walker adds as it goes and refuses the moment its total passes the
    /// limit, so that is exactly its total). Throws the walker's refusal when it refuses the value at any size.
    /// </summary>
    public static long WalkerPrice(object? value)
    {
        bool Fits(long limit)
        {
            try
            {
                Walk(value, limit);
                return true;
            }
            catch (Exception x) when (IsSizeRefusal(x))
            {
                return false;
            }
        }
        long low = 0, high = 1024;
        while (!Fits(high))
        {
            low = high;
            high *= 2;
        }
        // Fits(high), and not Fits(low) unless low is 0.
        if (Fits(0))
            return 0;
        while (high - low > 1)
        {
            var mid = low + (high - low) / 2;
            if (Fits(mid))
                high = mid;
            else
                low = mid;
        }
        return high;
    }

    /// <summary>
    /// What SW-Agent keeps of an entry's failure result (ExtensionExecutionException.Limit, by reflection): the result
    /// itself when it fits the 16,000-byte inline buffer, else <c>{truncated: true, summary}</c>.
    /// </summary>
    public static JsonElement? InlineFailure(JsonElement result)
    {
        var limit = HostType("SwAgent.Host.Jobs.ExtensionExecutionException")
            .GetMethod("Limit", BindingFlags.Static | BindingFlags.NonPublic)
            ?? throw new MissingMethodException("SwAgent.Host has no ExtensionExecutionException.Limit.");
        return (JsonElement?)Invoke(limit, (JsonElement?)result);
    }

    /// <summary>The walker's limit on a value's characters (QueryResultLimits.Default.MaxCharacters).</summary>
    public static long WalkerMaxCharacters
    {
        get
        {
            var limits = HostType("SwAgent.Host.Query.QueryResultLimits");
            var value = limits.GetProperty("Default", BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic)!.GetValue(null);
            return (long)limits.GetProperty("MaxCharacters")!.GetValue(value)!;
        }
    }

    private static MethodInfo ComErrors(string name, Type parameter) =>
        HostType("SwAgent.Host.Connection.ComErrors").GetMethod(name,
            BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic, [parameter])
        ?? throw new MissingMethodException($"SwAgent.Host has no ComErrors.{name}({parameter.Name}).");

    /// <summary>ComErrors.IsDisconnect(Exception): what ExtensionJobRunner asks of an entry's exception (top level).</summary>
    public static bool IsDisconnect(Exception x) => (bool)Invoke(ComErrors("IsDisconnect", typeof(Exception)), x)!;

    /// <summary>ComErrors.IsDisconnect(int): SW-Agent's class of HRESULTs that mean SolidWorks is gone.</summary>
    public static bool IsDisconnect(int hresult) => (bool)Invoke(ComErrors("IsDisconnect", typeof(int)), hresult)!;

    /// <summary>ComErrors.IsServerFault(Exception): RPC_E_SERVERFAULT anywhere in the chain.</summary>
    public static bool IsServerFault(Exception x) => (bool)Invoke(ComErrors("IsServerFault", typeof(Exception)), x)!;

    /// <summary>
    /// A job's context as the worker makes one: a ScriptContext (its SetResult captured by the walker) inside an
    /// ExtensionJobContext carrying <paramref name="job"/>. <see cref="Job"/> holds what the entry logged and set.
    /// </summary>
    public static Job Context(ISldWorks sw, string job, ModelDoc2? document = null,
        IReadOnlyDictionary<string, object?>? parameters = null)
    {
        var record = new Job();
        var kit = typeof(ScriptContext).Assembly;
        var reporterType = kit.GetType("SwAgent.IScriptReporter", throwOnError: true)!;
        var reporter = DispatchProxy.Create(reporterType, typeof(Reporter));
        ((Reporter)reporter).Lines = record.Lines;
        var paramsCtor = typeof(ScriptParams).GetConstructors(BindingFlags.Instance | BindingFlags.NonPublic).Single();
        var scriptParams = (ScriptParams)paramsCtor.Invoke([parameters ?? new Dictionary<string, object?>()]);
        Func<object?, JsonNode?> capture = value =>
        {
            record.Captured = true;
            return record.Value = Walk(value);
        };
        var scriptCtor = typeof(ScriptContext).GetConstructors(BindingFlags.Instance | BindingFlags.NonPublic).Single();
        var script = (ScriptContext)scriptCtor.Invoke([sw, scriptParams, false, document, reporter, capture, CancellationToken.None]);
        var jobCtor = typeof(ExtensionJobContext).GetConstructors(BindingFlags.Instance | BindingFlags.NonPublic).Single();
        using var parsed = JsonDocument.Parse(job);
        record.Context = (ExtensionJobContext)jobCtor.Invoke([script, parsed.RootElement.Clone()]);
        return record;
    }

    /// <summary>
    /// Makes the job's context and runs <paramref name="body"/> on it on one STA thread, as SW-Agent's worker does (a
    /// ScriptContext belongs to the thread that made it, and SetResult refuses any other), rethrowing what it threw.
    /// <paramref name="record"/> keeps the progress lines and the captured value either way.
    /// </summary>
    public static void Run(Job record, ISldWorks sw, string job, Action<ExtensionJobContext> body, ModelDoc2? document = null)
    {
        OnSta(() =>
        {
            var made = Context(sw, job, document);
            record.Context = made.Context;
            try
            {
                body(made.Context);
            }
            finally
            {
                record.Lines.AddRange(made.Lines);
                record.Captured = made.Captured;
                record.Value = made.Value;
            }
        });
    }

    /// <summary>Runs <paramref name="body"/> on an STA thread, as SW-Agent's worker runs a job (SetResult refuses any
    /// other), and rethrows what it threw.</summary>
    public static void OnSta(Action body)
    {
        Exception? thrown = null;
        var thread = new Thread(() =>
        {
            try
            {
                body();
            }
            catch (Exception x)
            {
                thrown = x;
            }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        if (thrown is not null)
            System.Runtime.ExceptionServices.ExceptionDispatchInfo.Capture(thrown).Throw();
    }

    internal sealed class Job
    {
        public ExtensionJobContext Context { get; set; } = null!;
        public List<string> Lines { get; } = [];
        public bool Captured { get; set; }
        public JsonNode? Value { get; set; }
    }

    /// <summary>IScriptReporter (internal to SwAgent.Kit): progress lines kept, file reports refused.</summary>
    public class Reporter : DispatchProxy
    {
        public List<string> Lines { get; set; } = [];

        protected override object? Invoke(MethodInfo? targetMethod, object?[]? args)
        {
            if (targetMethod?.Name == "Log")
            {
                Lines.Add((string)args![0]!);
                return null;
            }
            throw new InvalidOperationException($"A gear job reported a file ({targetMethod?.Name}); it never should.");
        }
    }
}
