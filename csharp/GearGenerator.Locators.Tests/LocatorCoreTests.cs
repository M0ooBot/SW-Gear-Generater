// The locator read's pure core against the shared wire fixture and SW-Agent 690c698's own rules.

using System.Runtime.InteropServices;
using System.Text.Json;

namespace GearGenerator.Locators.Tests;

public sealed class JobTests
{
    [Fact]
    public void TheSelectionJobIsAdmitted()
    {
        var job = LocatorJob.Parse(Contract.Get.GetProperty("jobs").GetProperty("selection"));
        Assert.Equal(LocatorWire.ReadSelection, job.Read);
        Assert.Equal(Contract.DocumentRef, job.DocumentRef);
        Assert.Equal("gl-fixture-selection", job.RequestKey);
        Assert.Empty(job.References);
    }

    [Fact]
    public void TheReferencesJobIsAdmittedWithItsTokens()
    {
        var job = LocatorJob.Parse(Contract.Get.GetProperty("jobs").GetProperty("references"));
        Assert.Equal(LocatorWire.ReadReferences, job.Read);
        Assert.Equal(["h1", "t1", "e1"], job.References.Select(r => r.Id));
        Assert.Equal("UGxhdGUtMSBvY2N1cnJlbmNl", job.References[0].ComponentToken);
        Assert.Equal("aG9sZSBmYWNl", job.References[0].EntityToken);
        Assert.Equal("component-entity:dG9wIGZhY2U=", job.References[1].Entity);
        Assert.Equal([LocatorWire.KindFace, LocatorWire.KindFace, LocatorWire.KindEdge], job.References.Select(r => r.Kind));
        Assert.Equal("cmltIGVkZ2U=", job.References[2].EntityToken);
    }

    public static TheoryData<int> RefusedJobs()
    {
        var data = new TheoryData<int>();
        for (var i = 0; i < Contract.Get.GetProperty("refusedJobs").GetArrayLength(); i++)
            data.Add(i);
        return data;
    }

    [Theory]
    [MemberData(nameof(RefusedJobs))]
    public void EveryRefusedJobIsRefusedWithItsSentence(int index)
    {
        var entry = Contract.Get.GetProperty("refusedJobs")[index];
        var refusal = Assert.Throws<LocatorRefusalException>(() => LocatorJob.Parse(entry.GetProperty("job")));
        Assert.Contains(entry.GetProperty("words").GetString()!, refusal.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void AKeyGivenTwiceIsRefused()
    {
        using var doc = JsonDocument.Parse("""{"schema":1,"schema":1,"job":"assembly.locators"}""");
        var refusal = Assert.Throws<LocatorRefusalException>(() => LocatorJob.Parse(doc.RootElement));
        Assert.Contains("names 'schema' twice", refusal.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void SeventeenReferencesAreRefused()
    {
        var item = """{"id":"hX","component":"assembly-object:document:0123456789abcdef0123456789abcdef:component:QQ==","entity":"component-entity:QQ==","kind":"edge"}""";
        string Job(int count) => $$"""{"schema":1,"job":"assembly.locators","requestKey":"k","library":{"name":"gear-generator","minVersion":"0.4.0"},"documentRef":"document:0123456789abcdef0123456789abcdef","read":"references","references":[{{string.Join(",", Enumerable.Range(0, count).Select(i => item.Replace("hX", $"h{i}", StringComparison.Ordinal)))}}]}""";
        using (var sixteen = JsonDocument.Parse(Job(LocatorWire.MaxReferences)))
            Assert.Equal(LocatorWire.MaxReferences, LocatorJob.Parse(sixteen.RootElement).References.Count);
        using var doc = JsonDocument.Parse(Job(LocatorWire.MaxReferences + 1));
        var refusal = Assert.Throws<LocatorRefusalException>(() => LocatorJob.Parse(doc.RootElement));
        Assert.Contains("1 to 16 references", refusal.Message, StringComparison.Ordinal);
    }
}

public sealed class IdentityTests
{
    private const string Doc = "document:0123456789abcdef0123456789abcdef";

    [Theory]
    [InlineData("QQ==", true)]
    [InlineData("UGxhdGUtMSBvY2N1cnJlbmNl", true)]
    [InlineData("", false)]
    [InlineData("QQ", false)]          // .NET's FromBase64String refuses missing padding
    [InlineData("QR==", false)]        // decodes to "A", which encodes back as "QQ=="
    [InlineData("QQ ==", false)]       // FromBase64String skips the space; it does not encode back to it
    [InlineData("@@@@", false)]
    public void ATokenIsCanonicalBase64(string token, bool canonical) => Assert.Equal(canonical, Identities.IsCanonicalToken(token));

    [Fact]
    public void AnIdentityRoundTripsAndIsBoundToItsDocumentAndKind()
    {
        var text = Identities.Encode(Doc, Identities.Component, "QQ==");
        Assert.Equal("assembly-object:document:0123456789abcdef0123456789abcdef:component:QQ==", text);
        Assert.Equal("QQ==", Identities.DecodeObject(text, Doc, Identities.Component, "it"));
        Assert.Throws<LocatorRefusalException>(() => Identities.DecodeObject(text, "document:fedcba9876543210fedcba9876543210", Identities.Component, "it"));
        Assert.Throws<LocatorRefusalException>(() => Identities.DecodeObject(text, Doc, Identities.Mate, "it"));
    }

    [Fact]
    public void AnIdentityLongerThan8192IsRefused()
    {
        var token = Convert.ToBase64String(new byte[6200]);
        var text = Identities.Encode(Doc, Identities.Component, token);
        Assert.True(text.Length > LocatorWire.MaxIdentityLength);
        Assert.Throws<LocatorRefusalException>(() => Identities.DecodeObject(text, Doc, Identities.Component, "it"));
    }

    [Theory]
    [InlineData("document:0123456789abcdef0123456789abcdef", true)]
    [InlineData("document:0123456789ABCDEF0123456789ABCDEF", true)]
    [InlineData("document:0123", false)]
    [InlineData("document:01234567-89ab-cdef-0123-456789abcdef", false)]
    [InlineData("doc:Assem1", false)]
    [InlineData(null, false)]
    public void ADocumentRefIsSwDescribeDocumentsForm(string? value, bool ok) => Assert.Equal(ok, Identities.IsDocumentRef(value));

    [Fact]
    public void AnEntityTextIsItsPrefixAndACanonicalToken()
    {
        Assert.Equal("component-entity:QQ==", Identities.EncodeEntity("QQ=="));
        Assert.Equal("QQ==", Identities.DecodeEntity("component-entity:QQ==", "it"));
        Assert.Throws<LocatorRefusalException>(() => Identities.DecodeEntity("component-plane:QQ==", "it"));
        Assert.Throws<LocatorRefusalException>(() => Identities.DecodeEntity("component-entity:QR==", "it"));
        Assert.Equal("", Identities.Token([]));
        Assert.Equal("QQ==", Identities.Token([65]));
    }
}

public sealed class FaceRecordTests
{
    public static TheoryData<int> Faces()
    {
        var data = new TheoryData<int>();
        for (var i = 0; i < Contract.Get.GetProperty("faces").GetArrayLength(); i++)
            data.Add(i);
        return data;
    }

    internal static Dictionary<string, object?> Measure(JsonElement face) => face.GetProperty("kind").GetString() switch
    {
        "plane" => FaceRecords.Plane(Contract.Doubles(face.GetProperty("planeParams")), face.GetProperty("faceInSurfaceSense").GetBoolean(),
            Contract.Doubles(face.GetProperty("box")), face.GetProperty("area").GetDouble()),
        "cylinder" => FaceRecords.Cylinder(Contract.Doubles(face.GetProperty("cylinderParams")), Contract.Doubles(face.GetProperty("uv")),
            Contract.Doubles(face.GetProperty("low")), Contract.Doubles(face.GetProperty("high")),
            face.GetProperty("faceInSurfaceSense").GetBoolean(), face.GetProperty("area").GetDouble()),
        _ => FaceRecords.Other(face.GetProperty("surfaceIdentity").GetInt32()),
    };

    [Theory]
    [MemberData(nameof(Faces))]
    public void EachFaceIsMeasuredAsKitRecordsIt(int index)
    {
        var face = Contract.Get.GetProperty("faces")[index];
        Contract.Same(face.GetProperty("record"), Measure(face));
    }

    public static TheoryData<int> InvalidFaces()
    {
        var data = new TheoryData<int>();
        for (var i = 0; i < Contract.Get.GetProperty("invalidFaces").GetArrayLength(); i++)
            data.Add(i);
        return data;
    }

    [Theory]
    [MemberData(nameof(InvalidFaces))]
    public void AFaceSolidWorksReadBadlyIsRefusedByName(int index)
    {
        var face = Contract.Get.GetProperty("invalidFaces")[index];
        var refusal = Assert.Throws<LocatorRefusalException>(() => Measure(face));
        Assert.Contains(face.GetProperty("words").GetString()!, refusal.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void APlaneRecordHasExactlyKitsFields()
    {
        var record = FaceRecords.Plane([0, 0, 1, 0, 0, 0], false, [0, 0, 0, 1, 1, 0], 1);
        Assert.Equal(["normal", "signedDistanceMetres", "areaSquareMetres", "minMetres", "maxMetres", "axisDistanceMetres"], record.Keys);
        var cylinder = Measure(Contract.Get.GetProperty("faces")[0]);
        Assert.Equal(["radiusMetres", "axisPointMetres", "axisDirection", "angularExtentDegrees", "axialLengthMetres",
            "areaSquareMetres", "concave", "axisOffsetMetres", "axisAngleDegrees"], cylinder.Keys);
    }
}

public sealed class EdgeRecordTests
{
    public static TheoryData<int> Edges()
    {
        var data = new TheoryData<int>();
        for (var i = 0; i < Contract.Get.GetProperty("edges").GetArrayLength(); i++)
            data.Add(i);
        return data;
    }

    internal static Dictionary<string, object?> Measure(JsonElement edge) => edge.GetProperty("kind").GetString() switch
    {
        "circle" => EdgeRecords.Circle(Contract.Doubles(edge.GetProperty("circleParams")), Contract.Doubles(edge.GetProperty("curveParams")),
            Contract.Doubles(edge.GetProperty("middle"))),
        _ => EdgeRecords.Other(edge.GetProperty("curveIdentity").GetInt32()),
    };

    [Theory]
    [MemberData(nameof(Edges))]
    public void EachEdgeIsMeasuredAsTheContractSays(int index)
    {
        var edge = Contract.Get.GetProperty("edges")[index];
        Contract.Same(edge.GetProperty("record"), Measure(edge));
    }

    public static TheoryData<int> InvalidEdges()
    {
        var data = new TheoryData<int>();
        for (var i = 0; i < Contract.Get.GetProperty("invalidEdges").GetArrayLength(); i++)
            data.Add(i);
        return data;
    }

    [Theory]
    [MemberData(nameof(InvalidEdges))]
    public void AnEdgeSolidWorksReadBadlyIsRefusedByName(int index)
    {
        var edge = Contract.Get.GetProperty("invalidEdges")[index];
        var refusal = Assert.Throws<LocatorRefusalException>(() => Measure(edge));
        Assert.Contains(edge.GetProperty("words").GetString()!, refusal.Message, StringComparison.Ordinal);
        Assert.EndsWith("for the edge.", refusal.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void ACircleRecordHasItsFieldsInOrder()
    {
        var circle = Measure(Contract.Get.GetProperty("edges")[0]);
        Assert.Equal(["radiusMetres", "centreMetres", "axisDirection", "closed", "angularExtentDegrees", "startMetres", "endMetres", "positiveSweep"], circle.Keys);
        Assert.Equal(["curveIdentity", "count"], EdgeRecords.Other(3001).Keys);
    }

    [Fact]
    public void ComplementarySemicirclesHaveOppositeSweepFromTheirInteriorPoints()
    {
        double[] circle = [0, 0, 0, 0, 0, 1, 0.01];
        double[] range = [0.01, 0, 0, -0.01, 0, 0, 0, Math.PI];
        var upper = EdgeRecords.Circle(circle, range, [0, 0.01, 0]);
        var lower = EdgeRecords.Circle(circle, range, [0, -0.01, 0]);
        Assert.Equal(upper["angularExtentDegrees"], lower["angularExtentDegrees"]);
        Assert.Equal(true, upper["positiveSweep"]);
        Assert.Equal(false, lower["positiveSweep"]);
    }

    [Fact]
    public void AnArcIsMeasuredHalfByHalfWithNoLinearParameterAssumed()
    {
        // The quarter arc again, with its middle at 30 degrees rather than 45: the extent is still the angle swept.
        var r = 0.01;
        var arc = EdgeRecords.Circle([0, 0, 0, 0, 0, 1, r], [r, 0, 0, 0, r, 0, 0, 7, 0, 0, 0],
            [r * Math.Cos(Math.PI / 6), r * Math.Sin(Math.PI / 6), 0]);
        Assert.Equal(90.0, (double)arc["angularExtentDegrees"]!, 9);
        Assert.Equal(false, arc["closed"]);
    }

    [Fact]
    public void APointWithinSolidWorksResolutionOfTheCircleIsOnIt()
    {
        Assert.Equal(1e-8, EdgeRecords.OnCircleTolerance(0.004));
        Assert.Equal(1e-6, EdgeRecords.OnCircleTolerance(1.0), 15);
        var r = 0.004;
        var nearly = EdgeRecords.Circle([0, 0, 0, 0, 0, 1, r], [r + 5e-9, 0, 0, r, 5e-9, 0, 0, 6.3, 0, 0, 0], [-r, 0, 0]);
        Assert.Equal(true, nearly["closed"]);
        Assert.Throws<LocatorRefusalException>(() => EdgeRecords.Circle([0, 0, 0, 0, 0, 1, r], [r + 2e-8, 0, 0, r, 0, 0, 0, 6.3, 0, 0, 0], [-r, 0, 0]));
    }

    [Fact]
    public void ACurveIsNamedByItsType()
    {
        // swCurveTypes_e as SolidWorks 2024's interop (32.5.0.48) declares it, read by reflection on 2026-12-01.
        Assert.Equal("a line", EdgeRecords.CurveWord(3001));
        Assert.Equal("a circle", EdgeRecords.CurveWord(3002));
        Assert.Equal("an ellipse", EdgeRecords.CurveWord(3003));
        Assert.Equal("a B-spline curve", EdgeRecords.CurveWord(3005));
        Assert.Equal("a trimmed curve", EdgeRecords.CurveWord(3009));
        Assert.Equal("a curve of type 3007", EdgeRecords.CurveWord(3007));
    }
}

public sealed class OccurrenceTests
{
    internal static OccurrenceReading Reading(JsonElement r) => new(
        r.GetProperty("token").GetString()!, r.GetProperty("name").GetString()!, r.GetProperty("path").GetString()!,
        r.GetProperty("configuration").GetString()!, r.GetProperty("suppression").GetInt32(), r.GetProperty("fixed").GetBoolean(),
        r.GetProperty("virtual").GetBoolean(),
        r.GetProperty("transform").ValueKind == JsonValueKind.Null ? null : Contract.Doubles(r.GetProperty("transform")),
        r.GetProperty("documentDirty").ValueKind == JsonValueKind.Null ? null : r.GetProperty("documentDirty").GetBoolean());

    [Fact]
    public void EachOccurrenceIsPublishedAsSwAgentPublishesIt()
    {
        foreach (var entry in Contract.Get.GetProperty("occurrences").EnumerateArray())
        {
            var reading = Reading(entry.GetProperty("reading"));
            Contract.Same(entry.GetProperty("published"), Readings.Occurrence(reading, Contract.DocumentRef));
            var refusal = entry.GetProperty("refusal");
            Assert.Equal(refusal.ValueKind == JsonValueKind.Null ? null : refusal.GetString(), Readings.OccurrenceRefusal(reading));
        }
    }

    [Fact]
    public void AnOccurrenceSwAgentWouldNotRecordIsRefused()
    {
        var good = Reading(Contract.Get.GetProperty("occurrences")[0].GetProperty("reading"));
        Assert.Throws<LocatorRefusalException>(() => Readings.Occurrence(good with { Suppression = 5 }, Contract.DocumentRef));
        Assert.Throws<LocatorRefusalException>(() => Readings.Occurrence(good with { Transform = new double[15] }, Contract.DocumentRef));
        Assert.Throws<LocatorRefusalException>(() => Readings.Occurrence(good with { Transform = null }, Contract.DocumentRef));
        Assert.Throws<LocatorRefusalException>(() => Readings.Occurrence(good with { Token = "" }, Contract.DocumentRef));
        var bad = new double[16];
        bad[0] = double.NaN;
        Assert.Throws<LocatorRefusalException>(() => Readings.Occurrence(good with { Transform = bad }, Contract.DocumentRef));
        // Suppressed with no frame is recorded (as AgentAssemblySnapshot records it) and refused for a face.
        var suppressed = good with { Suppression = Readings.Suppressed, Transform = null };
        Assert.NotNull(Readings.Occurrence(suppressed, Contract.DocumentRef));
        Assert.Contains("suppressed", Readings.OccurrenceRefusal(suppressed), StringComparison.Ordinal);
        Assert.Contains("virtual", Readings.OccurrenceRefusal(good with { Virtual = true }), StringComparison.Ordinal);
    }
}

public sealed class WalkTests
{
    [Theory]
    [InlineData(1.0, 1.0, true)]
    [InlineData(1.0, 1.0 + 5e-7, true)]
    [InlineData(1.0, 1.0 + 2e-6, false)]
    [InlineData(null, 3.0, true)]            // a key that does not read keeps the candidate
    [InlineData(1.0, null, true)]
    [InlineData(1.0, double.NaN, true)]
    public void TheAreaPrefilterOnlyNarrows(double? selected, double? candidate, bool kept) =>
        Assert.Equal(kept, Readings.AreaMayMatch(selected, candidate));

    [Theory]
    [InlineData(0.004, true, 0.004, true)]
    [InlineData(0.004, true, 0.004 * (1 + 5e-7), true)]
    [InlineData(0.004, true, 0.004 * (1 + 2e-6), false)]
    [InlineData(0.004, false, null, false)]      // a line or another curve: not the selected circle
    [InlineData(0.004, null, null, true)]        // a key that does not read keeps the candidate
    [InlineData(0.004, true, null, true)]
    [InlineData(null, true, 0.009, true)]        // the selected edge's radius did not read: every circle is kept
    [InlineData(null, false, null, false)]
    public void TheRadiusPrefilterOnlyNarrows(double? selected, bool? isCircle, double? radius, bool kept) =>
        Assert.Equal(kept, Readings.RadiusMayMatch(selected, isCircle, radius));

    [Fact]
    public void ExactlyOneMatchTiesAFaceOrAnEdge()
    {
        Assert.Null(Readings.WalkVerdict(1, "Plate-1"));
        Assert.Contains("No face", Readings.WalkVerdict(0, "Plate-1"), StringComparison.Ordinal);
        Assert.Contains("2 faces", Readings.WalkVerdict(2, "Plate-1"), StringComparison.Ordinal);
        Assert.Contains("No edge of Plate-1's part carries into the assembly as the selected edge", Readings.WalkVerdict(0, "Plate-1", LocatorWire.KindEdge), StringComparison.Ordinal);
        Assert.Contains("3 edges", Readings.WalkVerdict(3, "Plate-1", LocatorWire.KindEdge), StringComparison.Ordinal);
    }

    [Theory]
    [InlineData(2, LocatorWire.KindFace)]
    [InlineData(1, LocatorWire.KindEdge)]
    [InlineData(3, null)]
    [InlineData(4, null)]
    [InlineData(null, null)]
    public void ASelectionIsReadAsAFaceOrAnEdgeOnly(int? selectType, string? kind) => Assert.Equal(kind, Readings.KindOf(selectType));

    [Fact]
    public void ASelectionThatIsNotAFaceIsNamed()
    {
        // swSelectType_e as SolidWorks 2024's interop (32.x) declares it: swSelSKETCHES 9, swSelSKETCHSEGS 10,
        // swSelEXTSKETCHSEGS 24 (read from SolidWorks.Interop.swconst.dll by reflection, 2026-12-01).
        Assert.Equal("an edge", Readings.SelectionWord(1));
        Assert.Equal("a reference plane", Readings.SelectionWord(4));
        Assert.Equal("a sketch", Readings.SelectionWord(9));
        Assert.Equal("a sketch segment", Readings.SelectionWord(10));
        Assert.Equal("a segment of a sketch in another document", Readings.SelectionWord(24));
        Assert.Equal("an item of selection type 99", Readings.SelectionWord(99));
    }
}

public sealed class FailureTests
{
    [Theory]
    [InlineData(unchecked((int)0x80010108))]   // RPC_E_DISCONNECTED
    [InlineData(unchecked((int)0x800706BA))]   // RPC_S_SERVER_UNAVAILABLE
    [InlineData(unchecked((int)0x800706BE))]   // RPC_S_CALL_FAILED
    [InlineData(unchecked((int)0x80010007))]   // RPC_E_SERVERDIED
    [InlineData(unchecked((int)0x80010105))]   // RPC_E_SERVERFAULT: SolidWorks damaged, SW-Agent's sw_faulted
    [InlineData(unchecked((int)0x80010001))]   // RPC_E_CALL_REJECTED: busy, SW-Agent's sw_rejected
    [InlineData(unchecked((int)0x8001010A))]   // RPC_E_SERVERCALL_RETRYLATER
    public void ALostFaultedOrBusySolidWorksEndsTheRead(int hr)
    {
        var error = new COMException("gone", hr);
        Assert.True(Failures.EndsTheRead(error));
        Assert.False(Failures.RefusesOneItem(error));
        Assert.False(Failures.RefusesOneItem(new InvalidCastException("wrapped", error)));
    }

    [Fact]
    public void CancellationAndAReleasedWrapperEndTheRead()
    {
        Assert.False(Failures.RefusesOneItem(new OperationCanceledException()));
        Assert.False(Failures.RefusesOneItem(new InvalidComObjectException()));
        Assert.True(Failures.EndsTheRead(new OperationCanceledException()));
    }

    [Fact]
    public void AnotherSolidWorksErrorRefusesOneItemOnly()
    {
        Assert.True(Failures.RefusesOneItem(new COMException("Unspecified error", unchecked((int)0x80004005))));
        Assert.True(Failures.RefusesOneItem(new COMException("Type mismatch", unchecked((int)0x80020005))));
        Assert.True(Failures.RefusesOneItem(new InvalidCastException("not a Face2")));
        Assert.True(Failures.RefusesOneItem(new ArgumentException("E_INVALIDARG")));
        Assert.True(Failures.RefusesOneItem(new NotImplementedException()));
        Assert.True(Failures.RefusesOneItem(new SafeArrayTypeMismatchException()));
        Assert.False(Failures.RefusesOneItem(new NullReferenceException()));     // a fault of this code
        Assert.False(Failures.RefusesOneItem(new LocatorRefusalException("a rule")));   // caught by name, not here
    }

    [Fact]
    public void AFailureIsDescribedShortlyWithItsHresult()
    {
        Assert.Equal("COMException 0x80004005: Unspecified error", Failures.Describe(new COMException("Unspecified error", unchecked((int)0x80004005))));
        var text = Failures.Describe(new InvalidCastException(new string('x', 500)));
        Assert.StartsWith("InvalidCastException 0x80004002: ", text, StringComparison.Ordinal);
        Assert.True(text.Length < 260);
    }
}

public sealed class ResultTests
{
    /// <summary>
    /// The fixture's measurement vector (faces or edges) whose record is <paramref name="record"/>, measured again by
    /// the core: so each measured item's record is the builder's output, not copied from the result.
    /// </summary>
    private static Dictionary<string, object?> Remeasured(string vectors, JsonElement record, Func<JsonElement, Dictionary<string, object?>> measure)
    {
        foreach (var vector in Contract.Get.GetProperty(vectors).EnumerateArray())
        {
            if (Contract.Differences(vector.GetProperty("record"), record).Count == 0)
                return measure(vector);
        }
        throw new InvalidOperationException($"No {vectors} vector of the fixture has the record {record}.");
    }

    /// <summary>The fixture's result rebuilt by the core's own builders, from the fixture's readings and face and edge numbers.</summary>
    private static Dictionary<string, object?> Rebuild(string name)
    {
        var fixture = Contract.Get.GetProperty("results").GetProperty(name);
        var job = LocatorJob.Parse(Contract.Get.GetProperty("jobs").GetProperty(name));
        var readings = Contract.Get.GetProperty("occurrences").EnumerateArray()
            .ToDictionary(o => o.GetProperty("reading").GetProperty("name").GetString()!, o => OccurrenceTests.Reading(o.GetProperty("reading")));
        var items = new List<object?>();
        foreach (var item in fixture.GetProperty("items").EnumerateArray())
        {
            var keyName = item.TryGetProperty("index", out _) ? "index" : "id";
            object key = keyName == "index" ? item.GetProperty("index").GetInt32() : item.GetProperty("id").GetString()!;
            int? selectType = item.GetProperty("selectType").ValueKind == JsonValueKind.Null ? null : item.GetProperty("selectType").GetInt32();
            int? mark = item.GetProperty("mark").ValueKind == JsonValueKind.Null ? null : item.GetProperty("mark").GetInt32();
            var kind = item.GetProperty("kind").GetString();
            if (selectType is not null)
                Assert.Equal(Readings.KindOf(selectType), kind);
            var occurrence = item.GetProperty("occurrence");
            var published = occurrence.ValueKind == JsonValueKind.Null ? null
                : Readings.Occurrence(readings[occurrence.GetProperty("name").GetString()!], job.DocumentRef);
            if (!item.GetProperty("ok").GetBoolean())
            {
                items.Add(Readings.Refused(keyName, key, selectType, mark, kind, item.GetProperty("status").GetString()!,
                    item.GetProperty("refusal").GetString()!, published, Contract.Dict(item.GetProperty("evidence"))));
                continue;
            }
            var partPath = item.GetProperty("partPath").GetString()!;
            var partConfiguration = item.GetProperty("partConfiguration").GetString()!;
            var entity = item.GetProperty("entity").GetString()!;
            var route = item.GetProperty("route").GetString()!;
            var identityMatch = item.GetProperty("identityMatch").GetString();
            var entityMatch = item.GetProperty("entityMatch").GetString();
            var evidence = Contract.Dict(item.GetProperty("evidence"))!;
            if (kind == LocatorWire.KindEdge)
            {
                var edge = Remeasured("edges", item.GetProperty("edge"), EdgeRecordTests.Measure);
                var witness = item.GetProperty("assemblyEdge").ValueKind == JsonValueKind.Null ? null
                    : Remeasured("edges", item.GetProperty("assemblyEdge"), EdgeRecordTests.Measure);
                var adjacent = item.GetProperty("adjacentFaces").ValueKind == JsonValueKind.Null ? null
                    : item.GetProperty("adjacentFaces").EnumerateArray().Select(f => (object?)Remeasured("faces", f, FaceRecordTests.Measure)).ToList();
                items.Add(Readings.EdgeItem(keyName, key, selectType, mark, published!, item.GetProperty("topLevel").GetBoolean(),
                    partPath, partConfiguration, entity, route, identityMatch, entityMatch, edge, witness, adjacent, evidence));
                continue;
            }
            Assert.Equal(LocatorWire.KindFace, kind);
            var measured = Remeasured("faces", item.GetProperty("face"), FaceRecordTests.Measure);
            items.Add(Readings.Item(keyName, key, selectType, mark, published!, item.GetProperty("topLevel").GetBoolean(),
                partPath, partConfiguration, entity, route, identityMatch, entityMatch, measured,
                Contract.Dict(item.GetProperty("assemblyFace")), evidence));
        }
        var d = fixture.GetProperty("document");
        var document = Readings.Document(job.DocumentRef, d.GetProperty("title").GetString()!, d.GetProperty("path").GetString()!,
            d.GetProperty("configuration").GetString()!, d.GetProperty("active").GetBoolean());
        int? count = fixture.GetProperty("selectionCount").ValueKind == JsonValueKind.Null ? null : fixture.GetProperty("selectionCount").GetInt32();
        return Readings.Result(job, "GearGenerator.Locators", document, count, items, fixture.GetProperty("timing").GetProperty("totalMs").GetInt64());
    }

    [Theory]
    [InlineData("selection")]
    [InlineData("references")]
    public void TheResultIsShapedExactlyAsTheContractSays(string name) =>
        Contract.Same(Contract.Get.GetProperty("results").GetProperty(name), Rebuild(name));

    [Fact]
    public void ARefusedItemKeepsWhatWasReadOfIt()
    {
        var evidence = new Dictionary<string, object?>(StringComparer.Ordinal) { ["walked"] = 210, ["carried"] = 200 };
        var refused = Readings.Refused("index", 1, 2, 0, LocatorWire.KindFace, LocatorWire.StatusRefused, "The walk stopped at its cap.", null, evidence);
        Assert.Same(evidence, refused["evidence"]);
        Assert.Null(Readings.Refused("index", 1, 2, 0, LocatorWire.KindFace, LocatorWire.StatusRefused, "x", null, [])["evidence"]);
        Assert.Null(Readings.Refused("index", 1, 2, 0, LocatorWire.KindFace, LocatorWire.StatusRefused, "x", null)["evidence"]);
    }

    [Fact]
    public void AFailureFitsSwAgentsInlineLimitAndSaysWhereItStopped()
    {
        var failure = Readings.Failure(new string('k', 500), "selection", "GearGenerator.Locators", "the target", new string('x', 20_000));
        Assert.True(JsonSerializer.SerializeToUtf8Bytes(failure).Length <= LocatorWire.FailureResultBytes);
        Assert.False(failure.GetProperty("ok").GetBoolean());
        Assert.Equal("the target", failure.GetProperty("stoppedAt").GetString());
        Assert.Equal(LocatorWire.Entry, failure.GetProperty("job").GetString());
        Assert.Equal(200, failure.GetProperty("requestKey").GetString()!.Length);
    }
}
