using System.Text.Json.Nodes;
using SolidWorks.Interop.sldworks;
using GearGenerator.Jobs;

namespace GearGenerator.Worker.Tests;

/// <summary>
/// Review finding 6: part.read reads a saved part. SW-Agent's verified read binds its one target into params.targets
/// as ReadScope resolved it (SDK 690c698): <c>doc:&lt;title&gt;</c> for an untitled document, the canonical Windows
/// path for a saved one (VerifiedReadExecutor's Key). UseDocument finds exactly that document among the open ones,
/// changing nothing and logging no bystander's title or path.
/// </summary>
public sealed class ReadTargetTests
{
    private sealed record Doc(string Title, string Path, int Type = 1);

    private static (GearSolidWorks Sw, List<string> Calls, CallLog Log) Session(string? target, string revision, params Doc[] open)
    {
        var calls = new List<string>();
        var models = new ModelDoc2?[open.Length + 1];
        for (var i = open.Length - 1; i >= 0; i--)
        {
            var doc = open[i];
            var next = models[i + 1];
            models[i] = FakeCom.Of<ModelDoc2>($"doc{i}", calls, (member, _) => member switch
            {
                "GetTitle" => doc.Title,
                "GetPathName" => doc.Path,
                "GetType" => doc.Type,
                "GetNext" => next,
                _ => throw new NotSupportedException(member),
            });
        }
        var app = FakeCom.Of<ISldWorks>("app", calls, (member, _) => member switch
        {
            "RevisionNumber" => revision,
            "GetFirstDocument" => models[0],
            _ => throw new NotSupportedException(member),
        });
        var sw = new GearSolidWorks(app, null, new CallLog(), CancellationToken.None, target);
        sw.UseReadLog();
        return (sw, calls, sw.Reads);
    }

    private static readonly Doc Other = new("Housing.SLDPRT", @"C:\Users\someone\Projects\Housing.SLDPRT");
    private static readonly Doc Gear = new("Gear 25.SLDPRT", @"C:\Gears\Gear 25.SLDPRT");
    private static readonly Doc Untitled = new("Part3", "");

    [Fact]
    public void A_saved_part_is_found_by_the_path_SwAgent_binds()
    {
        var (sw, calls, log) = Session(@"C:\GEARS\gear 25.sldprt", "32.5.0", Other, Gear, Untitled);
        var info = sw.UseDocument();
        Assert.Equal("Gear 25.SLDPRT", info.Title);
        Assert.Equal(@"C:\Gears\Gear 25.SLDPRT", info.Path);
        Assert.Equal(1, info.DocType);
        // Only reads: no member but the walk's and the description's was reached.
        Assert.All(calls, c => Assert.Matches(@"\.(RevisionNumber|GetFirstDocument|GetTitle|GetPathName|GetType|GetNext)$", "." + c.Split('.')[^1]));
        // What the log says each walked document's title and path were: no bystander's, and not the target's path.
        var said = log.Entries.Where(e => (string?)e["member"] is "GetTitle" or "GetPathName").Select(e => e["result"] as string).ToList();
        Assert.DoesNotContain(said, r => r is not null && r.Contains("someone", StringComparison.Ordinal));
        Assert.DoesNotContain(said, r => r is not null && r.Contains(@"C:\Gears", StringComparison.Ordinal));
        Assert.Contains("<another document>", said);
        Assert.Contains("<the target's path>", said);
    }

    [Fact]
    public void An_untitled_part_is_found_by_its_title_and_a_saved_namesake_is_not_it()
    {
        var (sw, _, _) = Session("doc:Part3", "34.0.0", Other, new Doc("Part3", @"C:\Elsewhere\Part3"), Untitled);
        var info = sw.UseDocument();
        Assert.Equal("Part3", info.Title);
        Assert.Equal("", info.Path);
    }

    [Fact]
    public void The_title_of_a_saved_part_is_no_untitled_target()
    {
        var (sw, _, _) = Session("doc:Gear 25.SLDPRT", "34.0.0", Other, Gear);
        var x = Assert.Throws<SolidWorksRefusalException>(() => sw.UseDocument());
        Assert.Contains("No open untitled document is titled Gear 25.SLDPRT", x.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void A_path_no_open_document_has_is_refused_by_name()
    {
        var (sw, _, _) = Session(@"C:\Gears\Gear 40.SLDPRT", "34.0.0", Other, Gear);
        var x = Assert.Throws<SolidWorksRefusalException>(() => sw.UseDocument());
        Assert.Equal(@"No open document is the saved part C:\Gears\Gear 40.SLDPRT, so there is nothing to read.", x.Message);
    }

    [Fact]
    public void A_path_two_open_documents_have_is_refused()
    {
        var (sw, _, _) = Session(@"C:\Gears\Gear 25.SLDPRT", "34.0.0", Gear, Other, Gear);
        var x = Assert.Throws<SolidWorksRefusalException>(() => sw.UseDocument());
        Assert.StartsWith("2 open documents are the saved part", x.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void A_saved_target_that_is_not_a_part_is_refused()
    {
        var (sw, _, _) = Session(@"C:\Gears\Box.SLDASM", "34.0.0", new Doc("Box.SLDASM", @"C:\Gears\Box.SLDASM", Type: 2));
        var x = Assert.Throws<SolidWorksRefusalException>(() => sw.UseDocument());
        Assert.Contains("is not a part", x.Message, StringComparison.Ordinal);
    }

    [Theory]
    [InlineData("31.5.0")]
    [InlineData("")]
    public void A_SolidWorks_older_than_2024_reads_nothing(string revision)
    {
        var (sw, calls, _) = Session(@"C:\Gears\Gear 25.SLDPRT", revision, Gear);
        var x = Assert.Throws<SolidWorksRefusalException>(() => sw.UseDocument());
        Assert.StartsWith("Reading a gear part needs SolidWorks 2024 or newer", x.Message, StringComparison.Ordinal);
        Assert.Equal(["app.RevisionNumber"], calls);
    }

    [Fact]
    public void Text_that_is_neither_form_is_refused()
    {
        var (sw, calls, _) = Session(@"Gears\Gear 25.SLDPRT", "34.0.0", Gear);
        var x = Assert.Throws<SolidWorksRefusalException>(() => sw.UseDocument());
        Assert.Contains("neither doc:<title> nor a full Windows path", x.Message, StringComparison.Ordinal);
        Assert.Equal(["app.RevisionNumber"], calls);
    }

    /// <summary>The entry reads params.targets in both shapes SW-Agent binds (JobRunner.ExecuteVerifiedScript: one text
    /// for a single target, a read-only list otherwise).</summary>
    [Fact]
    public void The_entry_reads_the_target_in_either_shape_SwAgent_binds()
    {
        var app = FakeCom.Of<ISldWorks>("app", [], (member, _) => throw new NotSupportedException(member));
        var single = Sdk.Context(app, "{}", parameters: new Dictionary<string, object?> { ["targets"] = @"C:\Gears\Gear 25.SLDPRT" });
        Assert.Equal(@"C:\Gears\Gear 25.SLDPRT", GearEntry.ReadTarget(single.Context));
        var list = Sdk.Context(app, "{}", parameters: new Dictionary<string, object?> { ["targets"] = Array.AsReadOnly(new[] { "doc:Part3" }) });
        Assert.Equal("doc:Part3", GearEntry.ReadTarget(list.Context));
        var none = Sdk.Context(app, "{}");
        Assert.Null(GearEntry.ReadTarget(none.Context));
    }

    /// <summary>The fixture job as a part.read with a saved target: the interpreter runs it through UseDocument and
    /// reports the document by its path.</summary>
    [Fact]
    public void The_interpreter_reads_through_a_saved_target()
    {
        var (sw, _, _) = Session(@"C:\Gears\Gear 25.SLDPRT", "34.0.0", Gear);
        var job = GearJobs.Parse(Fixtures.Text("spur_involute.job.json").Replace("\"part.build\"", "\"part.read\"", StringComparison.Ordinal));
        var outcome = GearJobs.Run(job, sw, CancellationToken.None);
        var result = outcome.ToJson();
        var document = result["document"]!.AsObject();
        Assert.Equal(@"C:\Gears\Gear 25.SLDPRT", document["path"]!.GetValue<string>());
        // Every reading failed here (the fake answers nothing else), but none for want of a document.
        Assert.DoesNotContain(result["failures"]!.AsArray(), f => f![0]!.GetValue<string>() == "the document");
    }
}
