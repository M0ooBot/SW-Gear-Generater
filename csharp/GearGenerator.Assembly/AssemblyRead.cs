using System.Text.Json.Nodes;
using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>
/// <c>assembly.read</c> (PLAN-MCP §2.3): the frames, mates and turning state of an open assembly, for Python to judge
/// before a mesh (§2.2: "one read job returns the frames; <c>checks</c> and <c>geometry</c> judge"). Reads only: it
/// selects, puts, rebuilds and makes nothing. <c>read.frames</c> holds each component the job names, by handle, in
/// the form <c>assembly_plan.mesh_plan</c>'s <c>read_frames</c> takes; <c>read.occurrences</c> every top-level
/// component. Interference (M4) and the user's selection (M3) are not read here.
/// </summary>
public static class AssemblyRead
{
    public static AssemblyResult Run(AssemblyJob job, IGearAssembly sw, CancellationToken cancel,
                                     Action<AssemblyResult>? started = null)
    {
        ArgumentNullException.ThrowIfNull(job);
        ArgumentNullException.ThrowIfNull(sw);
        var result = new AssemblyResult(job.Job, job.RequestKey);
        string? configuration = null;
        started?.Invoke(result);
        sw.BeginJob();
        try
        {
            if (!AssemblyBuild.Step(result, "connect", () => AssemblyBuild.Gate(sw, result)) ||
                !AssemblyBuild.Step(result, "the assembly", () =>
                {
                    result.Document = sw.UseAssembly(false);
                    if (result.Document.DocType != Jobs.Findings.DocAssembly)
                        throw new SolidWorksRefusalException($"{result.Document.Title} is not an assembly, so it cannot be read as one.");
                    configuration = sw.ReadActiveConfiguration();
                    result.Done.Add($"assembly {result.Document.Title}");
                }) ||
                !AssemblyBuild.Bind(job, sw, result))
                return result;
            cancel.ThrowIfCancellationRequested();
            AssemblyBuild.Step(result, "the read", () =>
            {
                var frames = new JsonObject();
                var constrained = new JsonObject();
                foreach (var (handle, _) in job.Components)
                {
                    frames[handle] = AssemblyResult.FrameJson(sw.ComponentFrame(handle));
                    constrained[handle] = sw.ConstrainedStatus(handle);
                }
                result.Read["frames"] = frames;
                result.Read["constrained"] = constrained;
                result.Mates.AddRange(sw.MateStates());
                var occurrences = new JsonArray();
                foreach (var c in sw.Components())
                {
                    occurrences.Add(new JsonObject
                    {
                        ["name"] = c.Name,
                        ["path"] = c.Path,
                        ["fixed"] = c.Fixed,
                        ["suppression"] = c.Suppression,
                        ["frame"] = c.Frame is null ? null : AssemblyResult.FrameJson(c.Frame),
                    });
                }
                result.Read["occurrences"] = occurrences;
                if (configuration != sw.ReadActiveConfiguration())
                    throw new SolidWorksRefusalException("The active assembly configuration changed during the read.");
                if (configuration is not null)
                    result.Read["configuration"] = configuration;
                result.Done.Add($"read {job.Components.Count} named component(s), {occurrences.Count} occurrence(s), {result.Mates.Count} mate(s)");
            });
            return result;
        }
        finally
        {
            sw.EndJob();
        }
    }
}
