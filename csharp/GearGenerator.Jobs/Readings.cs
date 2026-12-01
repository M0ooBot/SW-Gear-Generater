using System.Text.Json.Nodes;

namespace GearGenerator.Jobs;

/// <summary>
/// The read-back (M0's <c>ReadBack</c>, probe/csharp/spur/70_read.csx): what the comparison with the Python build of
/// the same spec sets side by side (PLAN-MCP §2.7 guard 4: the Equation Manager's texts and values in order, the
/// feature tree, each sketch's definition, the body count, the volume) and what <c>part.read</c> returns. Each
/// reading is one <see cref="IGearSolidWorks"/> member; a reading that fails is named in
/// <see cref="ReadBack.Errors"/> with its sentence, never given a value it did not read.
/// </summary>
public static class Readings
{
    /// <summary>The readings' keys, in the order they are taken and written.</summary>
    public static readonly IReadOnlyList<string> Keys =
    [
        "equations", "globals", "features", "featureStates", "featureErrors", "rebuildStatus", "sketches", "bodies",
        "volumeMm3", "saveFlag",
    ];

    /// <summary>Every reading of the document <paramref name="sw"/> is building or reading, the globals and sketches
    /// named by <paramref name="plan"/>. Throws only <see cref="OperationCanceledException"/>.</summary>
    public static ReadBack Take(IGearSolidWorks sw, BuildPlan plan, CancellationToken cancel)
    {
        ArgumentNullException.ThrowIfNull(sw);
        ArgumentNullException.ThrowIfNull(plan);
        var back = new ReadBack();

        void Reading(string key, Func<JsonNode> take)
        {
            cancel.ThrowIfCancellationRequested();
            try
            {
                back.Read[key] = take();
            }
            catch (Exception exc) when (exc is not OperationCanceledException)
            {
                back.Errors[key] = PartBuild.Said(exc);
            }
        }

        Reading("equations", () => new JsonArray([.. sw.Equations()
            .Select(row => (JsonNode)new JsonArray(row.Text, JobOutcome.Number(row.Value)))]));
        Reading("globals", () =>
        {
            var values = sw.EquationValues();
            var globals = new JsonObject();
            foreach (var global in plan.Globals())
            {
                globals[global.Name] = values.TryGetValue(global.Name, out var v) ? JobOutcome.Number(v) : null;
            }
            return globals;
        });
        Reading("features", () => new JsonArray([.. sw.Features()
            .Select(f => (JsonNode)new JsonArray(f.Name, f.TypeName))]));
        IReadOnlyList<FeatureState>? states = null;
        Reading("featureStates", () =>
        {
            states = sw.FeatureStates();
            return new JsonArray([.. states.Select(s => (JsonNode)new JsonArray(s.Name, s.TypeName, s.Code, s.Warning))]);
        });
        Reading("featureErrors", () =>
        {
            if (states is null)
            {
                throw new SolidWorksRefusalException(
                    "The top-level features did not read, so which are in error is not known.");
            }
            return new JsonArray([.. states.Where(s => s.Code != 0)
                .Select(s => (JsonNode)new JsonArray(s.Name, s.Code, s.Warning))]);
        });
        Reading("rebuildStatus", () => JsonValue.Create(sw.NeedsRebuild()));
        Reading("sketches", () =>
        {
            var sketches = new JsonObject();
            var unread = new List<string>();
            foreach (var close in plan.Ops.OfType<CloseSketchOp>())
            {
                cancel.ThrowIfCancellationRequested();
                try
                {
                    sketches[close.Name] = sw.SketchStatus(close.Name);
                }
                catch (Exception exc) when (exc is not OperationCanceledException)
                {
                    sketches[close.Name] = null;
                    unread.Add($"{close.Name}: {PartBuild.Said(exc)}");
                }
            }
            if (unread.Count > 0)
            {
                back.Errors["sketches"] = $"{unread.Count} sketch(es) would not say how they are defined: " +
                                          string.Join(" ", unread);
            }
            return sketches;
        });
        Reading("bodies", () => JsonValue.Create(sw.SolidBodyCount()));
        Reading("volumeMm3", () =>
        {
            var volume = sw.VolumeMm3();
            if (!double.IsFinite(volume))
            {
                throw new SolidWorksRefusalException(
                    $"The volume read as {PyText.Repr(volume)}, which is not a number a part can have.");
            }
            return JsonValue.Create(volume);
        });
        Reading("saveFlag", () => JsonValue.Create(sw.HasUnsavedChanges()));
        return back;
    }
}
