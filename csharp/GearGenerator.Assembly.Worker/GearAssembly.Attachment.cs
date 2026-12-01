using GearGenerator.Jobs;
using GearGenerator.Locators;

namespace GearGenerator.Assembly.Worker;

public sealed partial class GearAssembly
{
    private readonly Dictionary<string, AttachmentFace> attachmentFaces = new(StringComparer.Ordinal);

    public void BindAttachment(AttachmentSpec attachment)
    {
        attachmentFaces.Clear();
        foreach (var face in new[] { attachment.Axis, attachment.Face })
        {
            _ = ResolveAttachmentFace(face);
            attachmentFaces.Add(face.Id, face);
        }
    }

    private Face2 ResolveAttachmentFace(AttachmentFace locator) =>
        Call("resolve and measure persistent face", () => ReadAttachmentFace(locator));

    private Face2 ReadAttachmentFace(AttachmentFace locator)
    {
        Log.Step = $"resolve attachment face {locator.Id}";
        var extension = Call("Extension", () => Doc.Extension);
        var occurrence = ResolvePersistent(extension, locator.Component, locator.Id);
        var component = occurrence as Component2 ?? (occurrence as Feature)?.GetSpecificFeature2() as Component2;
        if (component is null || !SamePersistent(extension, locator.Component, component) ||
            Call("GetParent", () => component.GetParent()) is not null || component.IsVirtual ||
            component.GetSuppression2() is not ((int)swComponentSuppressionState_e.swComponentFullyResolved or
                                                (int)swComponentSuppressionState_e.swComponentResolved))
            throw Refuse($"Locator {locator.Id} no longer resolves to its top-level resolved component.");
        if (!SamePath(component.GetPathName(), locator.Path) || component.ReferencedConfiguration != locator.Configuration ||
            component.GetModelDoc2() is not ModelDoc2 part || part is not PartDoc ||
            !SamePath(part.GetPathName(), locator.Path) || (part.GetActiveConfiguration() as Configuration)?.Name != locator.Configuration)
            throw Refuse($"The part or configuration of locator {locator.Id} has changed.");

        var frame = Frames.FromTransformData(component.Transform2?.ArrayData as double[], locator.Id);
        if (!Frames.IsRotation(frame.Rotation) ||
            frame.Rotation.Zip(locator.Frame.Rotation).Any(pair => Math.Abs(pair.First - pair.Second) > AttachmentSpec.DirectionTolerance) ||
            AttachmentSpec.Norm(AttachmentSpec.Sub(frame.At, locator.Frame.At)) > AttachmentSpec.LengthToleranceMm)
            throw Refuse($"The component of locator {locator.Id} moved since the locator was read.");

        var partExtension = part.Extension;
        if (ResolvePersistent(partExtension, locator.Entity, locator.Id) is not Face2 partFace ||
            !SamePersistent(partExtension, locator.Entity, partFace) ||
            component.GetCorresponding(partFace) is not Face2 assemblyFace)
            throw Refuse($"Locator {locator.Id} no longer resolves to the same face in its assembly occurrence.");
        try
        {
            CheckAttachmentGeometry(locator, frame, LocatorReader.Measure(partFace));
        }
        catch (LocatorRefusalException error)
        {
            throw Refuse($"The face of locator {locator.Id} could not be measured again. {error.Message}");
        }
        return assemblyFace;
    }

    private object? ResolvePersistent(ModelDocExtension extension, byte[] reference, string id)
    {
        var status = 0;
        var found = Call("GetObjectByPersistReference3", () => extension.GetObjectByPersistReference3(reference, out status));
        if (status != (int)swPersistReferencedObjectStates_e.swPersistReferencedObject_Ok)
            throw Refuse($"Locator {id} did not resolve (persistent-reference status {status}).");
        return found;
    }

    private bool SamePersistent(ModelDocExtension extension, byte[] reference, object value)
    {
        var fresh = Call("GetPersistReference3", () => extension.GetPersistReference3(value)) as byte[];
        return fresh is { Length: > 0 } && (reference.SequenceEqual(fresh) ||
            Call("IsSamePersistentID", () => extension.IsSamePersistentID(reference, fresh)) == (int)swObjectEquality.swObjectSame);
    }

    private void SelectAttachmentFace(MateRef reference, bool append)
    {
        if (!attachmentFaces.TryGetValue(reference.Target, out var locator) || ResolveAttachmentFace(locator) is not Entity face)
            throw Refuse($"The attachment face {reference.Target} was not bound in this edit.");
        var selection = Call("SelectionManager", () => (SelectionMgr)Doc.SelectionManager);
        var data = Call("CreateSelectData", () => selection.CreateSelectData())
            ?? throw Refuse("SolidWorks gave no selection data for the attachment face.");
        data.Mark = Mark;
        var before = Selected();
        if (!Call("Select4", () => face.Select4(append, data), append, Mark) || Selected() != before + 1 ||
            Call("GetSelectedObject6", () => selection.GetSelectedObject6(before + 1, -1)) is not Face2 selected ||
            Call("IsSame", () => app.IsSame(face, selected)) != (int)swObjectEquality.swObjectSame ||
            Call("GetSelectedObjectsComponent4", () => selection.GetSelectedObjectsComponent4(before + 1, -1)) is not Component2 component ||
            !SamePersistent(Call("Extension", () => Doc.Extension), locator.Component, component))
            throw Refuse($"SolidWorks could not select the exact face of locator {reference.Target}.");
    }

    private static void CheckAttachmentGeometry(AttachmentFace locator, Frame frame, Dictionary<string, object?> record)
    {
        var r = frame.Rotation;
        Vec3 Rotate(Vec3 v) => new(r[0] * v.X + r[1] * v.Y + r[2] * v.Z, r[3] * v.X + r[4] * v.Y + r[5] * v.Z,
            r[6] * v.X + r[7] * v.Y + r[8] * v.Z);
        static Vec3 ReadVector(object? value)
        {
            var v = (Dictionary<string, object?>)value!;
            return new((double)v["x"]!, (double)v["y"]!, (double)v["z"]!);
        }
        const double mm = Frames.MmPerMetre;
        if (locator.Kind == "cylinder" && record.TryGetValue("radiusMetres", out var radius))
        {
            var axis = Rotate(ReadVector(record["axisDirection"]));
            var point = Rotate(ReadVector(record["axisPointMetres"]));
            var carried = new Vec3(mm * point.X + frame.At.X, mm * point.Y + frame.At.Y, mm * point.Z + frame.At.Z);
            if ((bool)record["concave"]! == locator.Concave && Math.Abs((double)radius! * mm - locator.Size) <= AttachmentSpec.LengthToleranceMm &&
                AttachmentSpec.Norm(AttachmentSpec.Cross(axis, locator.Direction)) <= AttachmentSpec.DirectionTolerance &&
                AttachmentSpec.Norm(AttachmentSpec.Cross(AttachmentSpec.Sub(carried, locator.Point), locator.Direction)) <= AttachmentSpec.LengthToleranceMm)
                return;
        }
        if (locator.Kind == "plane" && record.TryGetValue("signedDistanceMetres", out var distance))
        {
            var normal = Rotate(ReadVector(record["normal"]));
            var signed = (double)distance! * mm + AttachmentSpec.Dot(normal, frame.At);
            if (AttachmentSpec.Norm(AttachmentSpec.Sub(normal, locator.Direction)) <= AttachmentSpec.DirectionTolerance &&
                Math.Abs(signed - locator.Size) <= AttachmentSpec.LengthToleranceMm)
                return;
        }
        throw Refuse($"The geometry of attachment locator {locator.Id} changed since it was read.");
    }
}
