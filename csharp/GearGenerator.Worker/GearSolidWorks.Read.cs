// The read-back: what the comparison with the Python build of the same spec sets side by side (PLAN-MCP §2.7
// guard 4) and what a later change of "No. of Teeth" is compared against. Each reading is the swcom member that reads
// it (features, feature_states, solid_body_count, volume_mm3, has_unsaved_changes) or, for NeedsRebuild, M0's own.
// The interpreter calls these after EndBuild (part.build) or between UseDocument and EndBuild (part.read); their
// calls go to the read log, not the build's call log, as M0 kept them apart.
//
// Provenance: M0's probe/csharp/spur/70_read.csx at a499a81 (Walk, the featureStates loop, rebuildStatus, bodies,
// volumeMm3, saveFlag), run on SolidWorks 2026 SP0 and 2024 SP5; the calls are unchanged.

using GearGenerator.Jobs;

namespace GearGenerator.Worker;

public sealed partial class GearSolidWorks
{
    private const int SolidBody = 0;                   // swBodyType_e.swSolidBody
    private const int Unread = -1;                     // swcom.UNREAD: an error code that would not read

    /// <summary>From now on every call goes to the read log (part.read from its start; part.build after EndBuild).</summary>
    internal void UseReadLog()
    {
        log = Reads;
        Reads.BeginStep("read");
    }

    private void ReadStep(string key)
    {
        if (ReferenceEquals(log, Reads))
            log.BeginStep("read " + key);
    }

    /// <summary>features() (Session._walk): every feature, each followed by its sub-features, to depth 4.</summary>
    public IReadOnlyList<FeatureInfo> Features()
    {
        ReadStep("features");
        var tree = new List<FeatureInfo>();
        Walk(First(), 0, tree);
        return tree;
    }

    private void Walk(Feature? first, int depth, List<FeatureInfo> into)
    {
        var f = first;
        var guard = 0;
        while (f is not null && guard < 5000)
        {
            guard++;
            var type = Tn(f);                       // M0's order: the type is read before the name
            into.Add(new FeatureInfo(Nm(f), type));
            if (depth < 4)
            {
                Feature? child;
                var current = f;
                try
                {
                    child = Call("GetFirstSubFeature", () => (Feature?)current.GetFirstSubFeature());
                }
                catch (SolidWorksRefusalException)
                {
                    child = null;
                }
                if (child is not null)
                    Walk(child, depth + 1, into);
            }
            var step = f;
            f = depth == 0 ? Next(step) : Call("GetNextSubFeature", () => (Feature?)step.GetNextSubFeature());
        }
    }

    /// <summary>
    /// feature_states: each top-level feature's GetErrorCode2 (what the rebuild left, with SolidWorks' warning flag),
    /// then its name and type, then GetNextFeature. A code that will not read is -1 (swcom.UNREAD), in error.
    /// </summary>
    public IReadOnlyList<FeatureState> FeatureStates()
    {
        ReadStep("featureStates");
        var states = new List<FeatureState>();
        var f = First();
        var guard = 0;
        while (f is not null && guard < 5000)
        {
            guard++;
            var current = f;
            var warning = false;
            int code;
            try
            {
                code = Call("GetErrorCode2", () => current.GetErrorCode2(out warning), false);
            }
            catch (SolidWorksRefusalException)
            {
                code = Unread;
                warning = true;
            }
            states.Add(new FeatureState(Nm(current), Tn(current), code, warning));
            f = Next(f);
        }
        return states;
    }

    /// <summary>IModelDocExtension.NeedsRebuild2: 0 when nothing waits for a rebuild.</summary>
    public int NeedsRebuild()
    {
        ReadStep("rebuildStatus");
        var extension = Call("Extension", () => doc.Extension);
        return Call("NeedsRebuild2", () => extension.NeedsRebuild2);
    }

    /// <summary>solid_body_count: GetBodies2(swSolidBody, true)'s length.</summary>
    public int SolidBodyCount()
    {
        ReadStep("bodies");
        var part = (PartDoc)doc;
        var bodies = Call("GetBodies2", () => (object[]?)part.GetBodies2(SolidBody, true), SolidBody, true);
        return bodies?.Length ?? 0;
    }

    /// <summary>volume_mm3: the mass properties' volume, m³ read, mm³ returned.</summary>
    public double VolumeMm3()
    {
        ReadStep("volumeMm3");
        var extension = Call("Extension", () => doc.Extension);
        var properties = Call("CreateMassProperty", () => (MassProperty?)extension.CreateMassProperty())
            ?? throw Refuse("CreateMassProperty gave nothing back.");
        return Call("Volume", () => properties.Volume) * 1e9;
    }

    /// <summary>has_unsaved_changes: GetSaveFlag.</summary>
    public bool HasUnsavedChanges()
    {
        ReadStep("saveFlag");
        return Call("GetSaveFlag", () => doc.GetSaveFlag());
    }
}
