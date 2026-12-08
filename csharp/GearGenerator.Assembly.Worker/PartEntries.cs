using SwAgent.Extensions;

namespace GearGenerator.Assembly.Worker;

// SW-Agent resolves every manifest entry in the same assembly.
public sealed class PartBuildEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => new global::GearGenerator.Worker.PartBuildEntry().Run(ctx);
}

public sealed class PartReadEntry : IExtensionJob
{
    public void Run(ExtensionJobContext ctx) => new global::GearGenerator.Worker.PartReadEntry().Run(ctx);
}
