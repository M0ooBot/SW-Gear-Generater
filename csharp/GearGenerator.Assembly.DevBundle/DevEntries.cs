// The development bundle's entry types (extension id gear-generator-m2-dev). SW-Agent resolves an entry's type only in
// the manifest's one worker assembly, and checks there that it is public, constructible and an IExtensionJob
// (WorkerLibraryFiles.RequireEntry); so each manifest entry is a type declared here, which calls the real body in the
// library that owns it. Nothing is decided here: no retry, no fallback, no reshaping of a result.
//
// The assembly entries are the development form: they take a job's testHooks (TestHooks: wrongFlip, M2's "a mesh
// that does not turn right"), which the production entries refuse. A hook's use is written in the result
// (testHooks, library.bundle "development") and in the progress lines, and a job with a hook never succeeds.

using GearGenerator.Assembly.Worker;
using GearGenerator.Locators;
using SwAgent.Extensions;

namespace GearGenerator.Assembly.DevBundle;

/// <summary><c>assembly.build</c>: the gate's new assembly, its layout part and first gear (development form).</summary>
public sealed class AssemblyBuildEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => AssemblyEntryHost.Run(ctx, AssemblyFindings.JobAssemblyBuild, allowTestHooks: true);
}

/// <summary><c>assembly.edit</c>: a placement or a mesh with its turn test (development form: takes testHooks).</summary>
public sealed class AssemblyEditEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => AssemblyEntryHost.Run(ctx, AssemblyFindings.JobAssemblyEdit, allowTestHooks: true);
}

/// <summary><c>assembly.read</c>: frames, mates and turning state of an open assembly. Changes nothing.</summary>
public sealed class AssemblyReadEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => AssemblyEntryHost.Run(ctx, AssemblyFindings.JobAssemblyRead, allowTestHooks: true);
}

/// <summary><c>assembly.turn</c>: the turn test on demand (M4), a live edit with no net change. Takes no testHooks: the
/// reader refuses them on an inspection.</summary>
public sealed class AssemblyTurnEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => AssemblyEntryHost.Run(ctx, AssemblyFindings.JobAssemblyTurn, allowTestHooks: true);
}

/// <summary><c>part.build</c>: GearGenerator.Worker's own entry, unchanged, so one bundle can run session A.</summary>
public sealed class PartBuildEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => new GearGenerator.Worker.PartBuildEntry().Run(ctx);
}

/// <summary><c>part.read</c>: GearGenerator.Worker's own entry, unchanged.</summary>
public sealed class PartReadEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => new GearGenerator.Worker.PartReadEntry().Run(ctx);
}

/// <summary><c>assembly.locators</c>: GearGenerator.Locators' own entry, unchanged. Changes nothing.</summary>
public sealed class AssemblyLocatorsEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => LocatorEntry.Run(ctx);
}
