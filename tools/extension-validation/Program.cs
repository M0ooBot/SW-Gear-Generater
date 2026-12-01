using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.Loader;
using System.Text.Json;

const string SdkRevision = "690c69813688414d2b7b12e046d3059c0be14f25";
if (args.Length != 3)
    throw new ArgumentException("Provide the pinned SDK checkout, the preview ZIP, and an existing workbook on C:.");
string sdk = Path.GetFullPath(args[0]);
string? revision = Revision(Start("git", sdk, "rev-parse", "HEAD")) ??
                   Revision(Start("wsl.exe", sdk, "--cd", sdk, "git", "rev-parse", "HEAD"));
Require(revision == SdkRevision, $"Use SDK commit {SdkRevision}.");

string bin = Path.Combine(sdk, "src/SwAgent.Bridge/bin/Debug/net10.0-windows/win-x64");
AssemblyLoadContext.Default.Resolving += (context, identity) =>
{
    string path = Path.Combine(bin, identity.Name + ".dll");
    return File.Exists(path) ? context.LoadFromAssemblyPath(path) : null;
};
Assembly bridge = AssemblyLoadContext.Default.LoadFromAssemblyPath(Path.Combine(bin, "SwAgent.Bridge.dll"));
MethodInfo Native(string type, string method) =>
    bridge.GetType("SwAgent.Bridge.Mcp." + type, throwOnError: true)!
        .GetMethod(method, BindingFlags.Static | BindingFlags.NonPublic)!;
MethodInfo verify = Native("ExtensionPackageVerifier", "Verify");
MethodInfo validate = Native("ExtensionToolPayload", "Arguments");
Type installed = verify.GetParameters()[3].ParameterType.GetGenericArguments()[0];
Type caller = validate.GetParameters()[2].ParameterType;
Type platform = caller.GetConstructors().Single().GetParameters()[0].ParameterType;
object Caller(string kind, string? distro = null, string? automount = null) =>
    Activator.CreateInstance(caller, Enum.Parse(platform, kind), distro, automount)!;

string tree = Path.Combine(Path.GetTempPath(), $"gear-preview-verify-{Guid.NewGuid():N}");
try
{
    // The native verifier calls WorkerLibraryFiles.Resolve to inspect the managed assemblies and IExtensionJob.
    object verified = verify.Invoke(null, [Path.GetFullPath(args[1]), tree, null,
        Array.CreateInstance(installed, 0), 1])!;
    var tools = ((Array)verified.GetType().GetField("Item2")!.GetValue(verified)!).Cast<object>()
        .ToDictionary(tool => (string)tool.GetType().GetProperty("Name")!.GetValue(tool)!);
    var samples = new Dictionary<string, string>
    {
        ["gear_describe"] = """{"module":1.5,"teeth":20,"faceWidthMm":10}""",
        ["gear_solve_pair"] = """{"centreDistanceMm":60,"ratio":3}""",
        ["gear_box_check"] = "{}",
        ["gear_kinematics"] = "{}",
        ["gear_box"] = """{"action":"get"}""",
    };
    Require(tools.Keys.ToHashSet().SetEquals(samples.Keys), "The SDK verified an unexpected tool catalogue.");
    Dictionary<string, object?> Arguments(string name, JsonElement payload, object origin) =>
        (Dictionary<string, object?>)validate.Invoke(null, [tools[name], payload, origin])!;
    foreach (var sample in samples)
        _ = Arguments(sample.Key, Parse(sample.Value), Caller("Windows"));

    var legacyGrant = JsonSerializer.SerializeToElement(new { action = "grant", grant = new string('0', 64) });
    try
    {
        _ = Arguments("gear_box", legacyGrant, Caller("Windows"));
        throw new InvalidOperationException("The native input schema accepted a legacy grant.");
    }
    catch (TargetInvocationException error) when (
        error.InnerException is ArgumentException inner &&
        inner.Message.Contains("do not match its input schema", StringComparison.Ordinal))
    {
    }

    string workbook = Path.GetFullPath(args[2]);
    Require(workbook.StartsWith(@"C:\", StringComparison.OrdinalIgnoreCase) && File.Exists(workbook),
        "Supply a readable workbook on the C: drive.");
    string wslPath = "/mnt/c/" + workbook[3..].Replace('\\', '/');
    var fromWorkbook = JsonSerializer.SerializeToElement(new { action = "fromWorkbook", path = wslPath });
    var translated = Arguments("gear_box", fromWorkbook, Caller("Wsl", "Ubuntu", "/mnt"));
    Require(string.Equals(translated["path"]?.ToString(), workbook, StringComparison.OrdinalIgnoreCase),
        "The SDK did not translate the WSL workbook path.");

    var manifest = Parse(File.ReadAllText(Path.Combine(tree, "extension.json")));
    string[] command = manifest.GetProperty("frontend").GetProperty("command").EnumerateArray()
        .Select(argument => argument.GetString()!).ToArray();
    var meta = new Dictionary<string, object>
    {
        ["sw-agent/call"] = new
        {
            sessionLabel = "s-000000000001",
            client = "Gear Generator native validation",
            caller = new { kind = "wsl", distro = "Ubuntu" },
            extension = new { id = manifest.GetProperty("id"), version = manifest.GetProperty("version") },
            deadline = DateTimeOffset.UtcNow.AddMinutes(2),
        }
    };
    object Call(object arguments) => new { name = "gear_box", arguments, _meta = meta };
    object Rpc(int id, string method, object? parameters = null) =>
        new { jsonrpc = "2.0", id, method, @params = parameters };
    object[] messages = [
        Rpc(1, "initialize", new { protocolVersion = "2025-11-25", capabilities = new { },
                                   clientInfo = new { name = "SW-Agent validation", version = "1" } }),
        new {jsonrpc = "2.0", method = "notifications/initialized" },
        Rpc(2, "tools/list"),
        Rpc(3, "tools/call", Call(translated)),
        Rpc(4, "tools/call", Call(legacyGrant)),
    ];
    using var frontend = Start(Path.Combine(tree, command[0]), tree, command[1..]);
    var stdout = frontend.StandardOutput.ReadToEndAsync();
    var stderr = frontend.StandardError.ReadToEndAsync();
    foreach (var message in messages)
        await frontend.StandardInput.WriteLineAsync(JsonSerializer.Serialize(message));
    frontend.StandardInput.Close();
    using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(60));
    try
    {
        await frontend.WaitForExitAsync(deadline.Token);
    }
    catch (OperationCanceledException)
    {
        frontend.Kill(entireProcessTree: true);
        await frontend.WaitForExitAsync();
        throw;
    }
    Require(frontend.ExitCode == 0, $"The packaged frontend exited with code {frontend.ExitCode}. {await stderr}");
    var replies = (await stdout).Split('\n', StringSplitOptions.RemoveEmptyEntries)
        .Select(Parse).ToDictionary(reply => reply.GetProperty("id").GetInt32());
    var packagedTools = Parse(File.ReadAllText(Path.Combine(tree, "tools.json")));
    Require(JsonElement.DeepEquals(packagedTools, replies[2].GetProperty("result")),
        "The packaged frontend catalogue differs from tools.json.");
    var outcome = replies[3].GetProperty("result").GetProperty("structuredContent");
    Require(outcome.GetProperty("ok").GetBoolean() &&
            string.Equals(outcome.GetProperty("source").GetProperty("swPath").GetString(), workbook,
                StringComparison.OrdinalIgnoreCase),
        "The frontend did not read the SDK-normalized workbook.");
    Require(replies[4].GetProperty("error").GetProperty("code").GetInt32() == -32602,
        "The frontend accepted a legacy grant.");
    Console.WriteLine("Native package, managed worker metadata, five schemas, routed WSL workbook and legacy grant checks passed.");
}
catch (TargetInvocationException error)
{
    Console.Error.WriteLine(error.InnerException);
    return 1;
}
finally
{
    if (Directory.Exists(tree))
        Directory.Delete(tree, recursive: true);
}
return 0;

static JsonElement Parse(string text)
{
    using var json = JsonDocument.Parse(text);
    return json.RootElement.Clone();
}

static void Require(bool condition, string message)
{
    if (!condition)
        throw new InvalidOperationException(message);
}

static string? Revision(Process git)
{
    using (git)
    {
        string head = git.StandardOutput.ReadToEnd();
        git.WaitForExit();
        return git.ExitCode == 0 ? head.Trim() : null;
    }
}

static Process Start(string name, string cwd, params string[] arguments)
{
    var info = new ProcessStartInfo(name)
    {
        WorkingDirectory = cwd,
        RedirectStandardInput = true,
        RedirectStandardOutput = true,
        RedirectStandardError = true,
        UseShellExecute = false,
    };
    foreach (string argument in arguments)
        info.ArgumentList.Add(argument);
    return Process.Start(info) ?? throw new InvalidOperationException($"Could not start {name}.");
}
