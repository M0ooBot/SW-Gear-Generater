using System.Text.Json;
using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>A persistent reference and the occurrence and face geometry it must still represent.</summary>
public sealed record AttachmentFace(string Id, string DocumentRef, byte[] Component, byte[] Entity, string Kind,
    string Path, string Configuration, Frame Frame, Vec3 Point, Vec3 Direction, double Size, bool Concave);

/// <summary>The development attachment admits one inserted gear, one cylindrical face and one planar face.</summary>
public sealed record AttachmentSpec(AttachmentFace Axis, AttachmentFace Face)
{
    public const double DirectionTolerance = 1e-9;
    public const double LengthToleranceMm = DirectionTolerance * Frames.MmPerMetre;

    internal static AttachmentSpec Read(JsonElement locators, string kind, BuildPlan plan, bool development)
    {
        if (!development || kind != AssemblyFindings.JobAssemblyEdit || plan.Recipe != "attach" || locators.GetArrayLength() != 2)
            throw new JobRefusedException("A user's entity locator requires the development face attachment on a live assembly edit.");
        var cylinder = ReadFace(locators[0], "cylinder");
        var plane = ReadFace(locators[1], "plane");
        if (cylinder.DocumentRef != plane.DocumentRef || cylinder.Id == plane.Id)
            throw new JobRefusedException("An attachment needs distinct references to faces of the same assembly.");
        if (plan.Ops.Count != 6 ||
            plan.Ops[0] is not AddComponentOp add || plan.Ops[1] is not UnfixOp unfix || unfix.Component != add.Id ||
            plan.Ops[2] is not PlaceOp place || place.Component != add.Id ||
            plan.Ops[3] is not MateOp axis || axis.MateKind != "concentric" || axis.A != $"{add.Id}:Gear Axis" ||
            axis.B != $"ext:{cylinder.Id}" || axis.Value != 0 ||
            plan.Ops[4] is not MateOp face || face.A != $"{add.Id}:origin" || face.B != $"ext:{plane.Id}" ||
            (face.MateKind == "point" ? face.Value != 0 : face.MateKind != "point distance" || !(face.Value > 0)) ||
            plan.Ops[5] is not RebuildOp)
            throw new JobRefusedException("An attachment must insert, unfix and place one gear, mate its axis and origin to the two faces, then rebuild.");
        return new(cylinder, plane);
    }

    internal void Check(AssemblyJob job)
    {
        var place = (PlaceOp)job.Plan.Ops[2];
        if (job.Components.Count > 1 || job.Components.Any(c => c.Value.Identity is null ||
            !c.Value.Identity.StartsWith($"assembly-object:{Axis.DocumentRef}:component:", StringComparison.Ordinal) ||
            !job.Frames.ContainsKey(c.Key)) || job.Senses.Count != 0 || job.Hooks is not null || job.TurnTest is not null ||
            job.Frames.Count != 1 + job.Components.Count || !job.Frames.TryGetValue(place.Component, out var frame) ||
            frame.At != place.At || !frame.Rotation.SequenceEqual(place.Rotation))
            throw new JobRefusedException("An attachment carries the inserted gear frame and may check one existing phase partner by identity and frame.");
        var distance = ((MateOp)job.Plan.Ops[4]).Value;
        var origin = PlaneAxisIntersection(Axis.Point, Axis.Direction, Face.Direction, Face.Size, distance);
        if (Norm(Sub(origin, frame.At)) > LengthToleranceMm || Norm(Sub(Face.Direction, frame.Axis)) > DirectionTolerance)
            throw new JobRefusedException("The gear's placement does not match the cylinder and the offset from the planar face.");
    }

    private static AttachmentFace ReadFace(JsonElement item, string kind)
    {
        try
        {
            var id = Text(item, "id");
            var component = Text(item, "component").Split(':');
            if (id.Length > 64 || !id.All(c => char.IsAsciiLetterOrDigit(c) || c == '-' || c == '_') ||
                component.Length != 5 || component[0] != "assembly-object" || component[1] != "document" ||
                !Guid.TryParseExact(component[2], "N", out _) || component[3] != "component" ||
                Text(item, "kind") != kind ||
                !Text(item, "referenceProducer").StartsWith($"{Jobs.Findings.LibraryName} assembly.locators ", StringComparison.Ordinal) ||
                Number(item.GetProperty("lengthToleranceMm")) != LengthToleranceMm ||
                Number(item.GetProperty("directionTolerance")) != DirectionTolerance)
                throw new FormatException();
            var frame = Frames.FromTransformData(Numbers(item.GetProperty("transform"), 16), id);
            if (!Frames.IsRotation(frame.Rotation))
                throw new FormatException();
            var values = item.GetProperty("geometry");
            var cylinder = kind == "cylinder";
            var axis = Vector(values.GetProperty(cylinder ? "axis" : "normal"));
            var size = Number(values.GetProperty(cylinder ? "radiusMm" : "distanceMm"));
            if (Math.Abs(Norm(axis) - 1) > DirectionTolerance || (cylinder && size <= 0))
                throw new FormatException();
            const string entityPrefix = "component-entity:";
            var entity = Text(item, "reference");
            if (!entity.StartsWith(entityPrefix, StringComparison.Ordinal))
                throw new FormatException();
            return new AttachmentFace(id, $"document:{component[2]}", Bytes(component[4]), Bytes(entity[entityPrefix.Length..]),
                kind, Text(item, "path"), Text(item, "configuration"), frame,
                cylinder ? Vector(values.GetProperty("pointMm")) : default, axis, size,
                cylinder && values.GetProperty("concave").GetBoolean());
        }
        catch (Exception error) when (error is FormatException or InvalidOperationException or KeyNotFoundException or SolidWorksRefusalException)
        {
            throw new JobRefusedException($"The attachment's {kind} face locator has an invalid reference, frame or geometry.");
        }
    }

    private static string Text(JsonElement data, string name) => data.GetProperty(name).GetString() is { Length: > 0 } text
        ? text : throw new FormatException();
    private static byte[] Bytes(string text)
    {
        var bytes = Convert.FromBase64String(text);
        return bytes.Length > 0 && Convert.ToBase64String(bytes) == text ? bytes : throw new FormatException();
    }
    private static double Number(JsonElement value) => value.GetDouble() is var number && double.IsFinite(number)
        ? number : throw new FormatException();
    private static double[] Numbers(JsonElement value, int count) => value.GetArrayLength() == count
        ? value.EnumerateArray().Select(Number).ToArray() : throw new FormatException();
    private static Vec3 Vector(JsonElement value)
    {
        var data = Numbers(value, 3);
        return new(data[0], data[1], data[2]);
    }

    public static Vec3 Sub(Vec3 a, Vec3 b) => new(a.X - b.X, a.Y - b.Y, a.Z - b.Z);
    public static Vec3 Cross(Vec3 a, Vec3 b) => new(a.Y * b.Z - a.Z * b.Y, a.Z * b.X - a.X * b.Z, a.X * b.Y - a.Y * b.X);
    public static double Dot(Vec3 a, Vec3 b) => a.X * b.X + a.Y * b.Y + a.Z * b.Z;
    public static double Norm(Vec3 a) => Math.Sqrt(Dot(a, a));
    private static Vec3 PlaneAxisIntersection(Vec3 point, Vec3 axis, Vec3 normal, double plane, double offset)
    {
        if (Norm(Cross(axis, normal)) > DirectionTolerance)
            throw new JobRefusedException("The cylinder axis is not square to the planar face.");
        var t = (plane - Dot(normal, point)) / Dot(normal, axis);
        return new(point.X + t * axis.X + offset * normal.X, point.Y + t * axis.Y + offset * normal.Y,
            point.Z + t * axis.Z + offset * normal.Z);
    }
}
