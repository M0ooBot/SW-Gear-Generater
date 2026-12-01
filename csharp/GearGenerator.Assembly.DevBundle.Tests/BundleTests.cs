using System.Reflection;
using System.Text.Json;
using System.Text.RegularExpressions;
using GearGenerator.Assembly.Worker;
using SwAgent.Core.Extensions;
using SwAgent.Extensions;

namespace GearGenerator.Assembly.DevBundle.Tests;

/// <summary>The development bundle as SW-Agent would load it, and the production M1 manifest left as it was.</summary>
public sealed partial class BundleTests
{
    private const string Id = "gear-generator-m2-dev";
    private const string EntryDll = "GearGenerator.Assembly.DevBundle.dll";

    /// <summary>What stage-dev-bundle.ps1 copies into worker\, in its order.</summary>
    private static readonly string[] WorkerDlls =
    [
        EntryDll, "GearGenerator.Assembly.Worker.dll", "GearGenerator.Assembly.dll", "GearGenerator.Worker.dll",
        "GearGenerator.Jobs.dll", "GearGenerator.Locators.dll",
    ];

    private static readonly string[] Entries =
        ["part.build", "part.read", "assembly.build", "assembly.edit", "assembly.read", "assembly.turn", "assembly.locators"];

    private static string Out(string name) => Path.Combine(AppContext.BaseDirectory, name);

    private static ExtensionManifest Manifest(string path) =>
        JsonSerializer.Deserialize<ExtensionManifest>(File.ReadAllBytes(path), JsonSerializerOptions.Web)!;

    /// <summary>A fresh worker folder holding the six DLLs from this build.</summary>
    private static string Stage()
    {
        var root = Path.Combine(Path.GetTempPath(), "gear-m2-bundle-test-" + Guid.NewGuid().ToString("N"));
        var worker = Path.Combine(root, "worker");
        Directory.CreateDirectory(worker);
        foreach (var dll in WorkerDlls)
            File.Copy(Out(dll), Path.Combine(worker, dll));
        return worker;
    }

    private static ExtensionInvocation Invocation(string worker, ExtensionManifest manifest, string entry = "assembly.edit")
    {
        var job = JsonDocument.Parse("{}").RootElement.Clone();
        var declared = manifest.Worker.Entries.Single(e => e.Name == entry);
        return new ExtensionInvocation(manifest.Id, manifest.Name, manifest.Version, null, "unknown", declared.Name,
            declared.Type, worker, manifest.Worker.Assembly["worker/".Length..], WorkerLibraryFiles.Capture(worker), job,
            ExtensionInvocation.HashJob(job), [], true, manifest.VerifiedOn);
    }

    [Fact]
    public void TheStagedWorkerFolderPassesSwAgentsOwnInventoryAndEntryChecks()
    {
        var manifest = Manifest(Out("extension.json"));
        var worker = Stage();
        try
        {
            var invocation = Invocation(worker, manifest);
            var resolved = WorkerLibraryFiles.Resolve(invocation, manifest.Worker.Entries.Select(e => e.Type));
            Assert.Equal(WorkerDlls.Order(StringComparer.Ordinal), resolved.Values.Order(StringComparer.Ordinal));
        }
        finally
        {
            Directory.Delete(Path.GetDirectoryName(worker)!, recursive: true);
        }
    }

    [Fact]
    public void SwAgentRefusesTheFolderWithAFileTooManyAShadowOrAnEntryTypeTheDllDoesNotDeclare()
    {
        var manifest = Manifest(Out("extension.json"));
        var worker = Stage();
        try
        {
            var invocation = Invocation(worker, manifest);
            Assert.Throws<IOException>(() => WorkerLibraryFiles.Resolve(invocation, ["GearGenerator.Assembly.Worker.AssemblyEditEntry"]));

            File.Copy(Out("SwAgent.Kit.dll"), Path.Combine(worker, "SwAgent.Kit.dll"));
            var shadowed = Invocation(worker, manifest);
            Assert.Contains("shadows", Assert.Throws<IOException>(() => WorkerLibraryFiles.Resolve(shadowed)).Message, StringComparison.Ordinal);
            File.Delete(Path.Combine(worker, "SwAgent.Kit.dll"));

            File.Copy(Out("GearGenerator.Assembly.Worker.dll"), Path.Combine(worker, "Extra.dll"));
            Assert.Contains("Unexpected worker file", Assert.Throws<IOException>(() => WorkerLibraryFiles.Resolve(invocation)).Message, StringComparison.Ordinal);
        }
        finally
        {
            Directory.Delete(Path.GetDirectoryName(worker)!, recursive: true);
        }
    }

    [Fact]
    public void TheManifestIsTheBundlesOwnAndDeclaresEveryEntryItServesAndNoOther()
    {
        var manifest = Manifest(Out("extension.json"));
        Assert.Equal(Id, manifest.Id);
        Assert.True(ExtensionInvocation.IsId(manifest.Id));
        Assert.True(ExtensionInvocation.IsVersion(manifest.Version));
        Assert.Equal("gear-generator", manifest.Frontend.Service);   // the gear server that sends the M1 jobs sends these
        Assert.Equal("worker/" + EntryDll, manifest.Worker.Assembly);
        Assert.Empty(manifest.VerifiedOn);
        Assert.Equal(Entries, manifest.Worker.Entries.Select(e => e.Name));
        var bundle = typeof(DevBundle.AssemblyEditEntry).Assembly;
        foreach (var entry in manifest.Worker.Entries)
        {
            // ExtensionJobs.ValidEntry (SwAgent.Bridge, internal), mirrored.
            Assert.Matches(EntryName(), entry.Name);
            Assert.NotEmpty(entry.Effects);
            Assert.All(entry.Effects, e => Assert.Contains(e, new[] { "read-only", "writes-new-files", "modifies-models", "edits-open-document" }));
            Assert.All(entry.NewDocument ?? [], d => Assert.Contains(d, new[] { "part", "assembly" }));
            var type = bundle.GetType(entry.Type, throwOnError: true)!;
            Assert.True(type.IsPublic && !type.IsAbstract && typeof(IExtensionJob).IsAssignableFrom(type) && type.GetConstructor(Type.EmptyTypes) is not null);
        }
        var routes = manifest.Worker.Entries.ToDictionary(e => e.Name);
        Assert.Equal(["edits-open-document"], routes["assembly.build"].Effects);
        Assert.Equal(["assembly"], routes["assembly.build"].NewDocument!);
        Assert.Null(routes["assembly.build"].Preferences);
        Assert.Equal(["edits-open-document"], routes["assembly.edit"].Effects);
        Assert.Null(routes["assembly.edit"].NewDocument);
        Assert.Equal(["read-only"], routes["assembly.read"].Effects);
        Assert.Equal(["edits-open-document"], routes["assembly.turn"].Effects);   // M4: a live edit with no net change
        Assert.Null(routes["assembly.turn"].NewDocument);
        Assert.Equal(["read-only"], routes["assembly.locators"].Effects);
        Assert.Equal(["swInputDimValOnCreate"], routes["part.build"].Preferences!);
        foreach (var dll in WorkerDlls)
        {
            var v = AssemblyName.GetAssemblyName(Out(dll)).Version!;
            Assert.Equal(manifest.Version, $"{v.Major}.{v.Minor}.{v.Build}");
        }
    }

    [Fact]
    public void ThePartAndLocatorEntriesAreTheLibrariesOwnUnchanged()
    {
        // The bundle's part.build entry and the production one are both constructible and both IExtensionJob; the
        // bundle's only calls the production one (DevEntries.cs), so the M1 part path is the same code in both.
        Assert.True(typeof(IExtensionJob).IsAssignableFrom(typeof(GearGenerator.Worker.PartBuildEntry)));
        Assert.True(typeof(IExtensionJob).IsAssignableFrom(typeof(GearGenerator.Locators.AssemblyLocatorsEntry)));
        Assert.NotEqual(typeof(DevBundle.PartBuildEntry).Assembly, typeof(GearGenerator.Worker.PartBuildEntry).Assembly);
    }

    [Fact]
    public void TheProductionM1ManifestIsLeftAsItWas()
    {
        var m1 = Manifest(Out(Path.Combine("m1", "extension.json")));
        Assert.Equal("gear-generator", m1.Id);
        Assert.Equal("worker/GearGenerator.Worker.dll", m1.Worker.Assembly);
        Assert.Equal(["part.build", "part.read"], m1.Worker.Entries.Select(e => e.Name));
        Assert.All(m1.Worker.Entries, e => Assert.StartsWith("GearGenerator.Worker.", e.Type, StringComparison.Ordinal));
        Assert.NotEqual(m1.Id, Manifest(Out("extension.json")).Id);
    }

    [Fact]
    public void TheAssemblyWorkerFindsOneBuildLoadedBesideIt()
    {
        Assert.Null(AssemblyEntryHost.LibraryMismatch());
        Assert.Equal("0.4.0", AssemblyEntryHost.Version);
        Assert.Contains("built apart", AssemblyEntryHost.LibraryMismatch("0.4.0", "0.4.1", "0.4.0", "0.4.0", "gear-generator", "0.4.0"), StringComparison.Ordinal);
        Assert.Contains("built apart", AssemblyEntryHost.LibraryMismatch("0.4.0", "0.4.0", "0.4.0", "0.3.0", "gear-generator", "0.4.0"), StringComparison.Ordinal);
        Assert.Contains("names its library", AssemblyEntryHost.LibraryMismatch("0.4.0", "0.4.0", "0.4.0", "0.4.0", "other", "0.4.0"), StringComparison.Ordinal);
    }

    [Fact]
    public void AnInspectionIsAdmittedOnlyUnderTheWholeChangeNoNetChangeScope()
    {
        Assert.Null(AssemblyEntryHost.InspectionRoute(inspection: true, expectNoNetChange: true));
        Assert.Contains("params.expectNoNetChange true", AssemblyEntryHost.InspectionRoute(inspection: true, expectNoNetChange: false), StringComparison.Ordinal);
        Assert.Null(AssemblyEntryHost.InspectionRoute(inspection: false, expectNoNetChange: false));   // a mesh: the scope is the turn test's own
        Assert.True(typeof(IExtensionJob).IsAssignableFrom(typeof(AssemblyTurnEntry)));
    }

    [GeneratedRegex(@"\A[A-Za-z0-9._-]{1,150}\z")]
    private static partial Regex EntryName();
}
