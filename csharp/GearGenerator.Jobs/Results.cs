using System.Text.Json.Nodes;

namespace GearGenerator.Jobs;

/// <summary>
/// <c>swbuild.BuildResult</c> for a part, field for field (swbuild.py:188-237). <see cref="Dimensions"/> keeps
/// Python's dict order: a key re-inserted by <c>_close</c> goes to the end.
/// </summary>
public sealed class BuildResult
{
    public string Kind { get; init; } = "";
    public string Recipe { get; init; } = "";
    public string Document { get; set; } = "";
    public string Path { get; set; } = "";
    public string Trig { get; set; } = "";
    public List<string> Done { get; } = [];
    public List<(string What, string Why)> Failures { get; } = [];
    public string StoppedAt { get; set; } = "";
    public List<string> Features { get; } = [];
    public OrderedDictionary<string, string> Dimensions { get; } = new(StringComparer.Ordinal);
    public List<string> Manual { get; } = [];
    public List<string> Checks { get; } = [];
    public bool Rebuilt { get; set; }
    public string Saved { get; set; } = "";

    /// <summary><c>BuildResult.ok</c>: no failures.</summary>
    public bool Ok => Failures.Count == 0;

    /// <summary><c>BuildResult.log_lines</c> for a part (no mates, nothing turned round).</summary>
    public IReadOnlyList<string> LogLines()
    {
        var lines = new List<string>
        {
            $"build   {(Document.Length > 0 ? Document : "(no document)")} · {Kind} · recipe {Recipe} · trig {(Trig.Length > 0 ? Trig : "?")}",
        };
        lines.AddRange(Done.Select(line => $"ok      {line}"));
        lines.AddRange(Failures.Select(f => $"FAIL    {f.What}: {f.Why}"));
        if (StoppedAt.Length > 0)
        {
            lines.Add($"STOPPED at {StoppedAt}; the part is left open as it is");
        }
        lines.AddRange(Checks.Select(line => $"CHECK   {line}"));
        if (Document.Length > 0 || Rebuilt)
        {
            lines.Add(Rebuilt ? "ok      rebuilt once" : "FAIL    the rebuild reported an error");
        }
        if (Manual.Count > 0)
        {
            lines.Add($"MANUAL  {Manual.Count} step(s) to do by hand");
            lines.AddRange(Manual.Select(text => $"MANUAL  {text}"));
        }
        lines.Add(Saved.Length > 0 ? $"ok      saved {Saved}" : "not saved");
        return lines;
    }
}

/// <summary>What the read-back read (M0's <c>ReadBack</c>, 70_read.csx): each reading under its key, in a fixed
/// order, and each reading that failed under <see cref="Errors"/> with its sentence. On the wire <see cref="Errors"/>
/// is <c>readErrors</c>, a map of reading key to sentence (Python's <c>jobs.result</c> reads it so, and so do M0's
/// trial and the qualification runner). A failed reading fails nothing in a build (Python judges the read-back:
/// <c>jobs.result.read_problems</c>); it fails a <c>part.read</c>.</summary>
public sealed class ReadBack
{
    public JsonObject Read { get; } = [];
    public JsonObject Errors { get; } = [];
}

/// <summary>What a job came to: what the worker sets as the job's result, or throws with when <see cref="Ok"/> is
/// false (PLAN-MCP §2.4, layer 2: SW-Agent's <c>ExtensionJobFailedException</c>).</summary>
public abstract class JobOutcome
{
    protected JobOutcome(string job, string requestKey)
    {
        Job = job;
        RequestKey = requestKey;
    }

    /// <summary>The job kind, as read (<c>""</c> when the job was refused before its kind was read).</summary>
    public string Job { get; }

    public string RequestKey { get; }

    /// <summary>Whether the job did what it was asked, completely. A failed or refused job is never ok.</summary>
    public abstract bool Ok { get; }

    /// <summary>One sentence for the job-failure exception; <c>""</c> when <see cref="Ok"/>.</summary>
    public abstract string FailureMessage { get; }

    /// <summary>The log, as <c>BuildResult.log_lines</c> writes it.</summary>
    public abstract IReadOnlyList<string> LogLines();

    /// <summary>The result as JSON, a new object on every call; the worker may add its own sections
    /// (<c>callLog</c>, <c>document.documentRef</c>, timing) before it sets or throws it. Held to what Python's
    /// <c>jobs.result.parse</c> takes: <c>ok</c> is true exactly when <c>failures</c> is empty, so a job that is not
    /// ok always names at least one failure; <c>readErrors</c> is a map of key to sentence.</summary>
    public abstract JsonObject ToJson();

    /// <summary>The failures as the result's JSON holds them: <c>[[what, why], …]</c>.</summary>
    internal static JsonArray FailureArray(IEnumerable<(string What, string Why)> failures) =>
        [.. failures.Select(f => (JsonNode)new JsonArray(f.What, f.Why))];

    internal static JsonObject Library() => new()
    {
        ["name"] = Findings.LibraryName,
        ["version"] = Findings.LibraryVersion,
        ["form"] = Findings.LibraryForm,
    };

    /// <summary>A double as JSON: a number when finite, else <c>{"float": "nan"}</c> (Python's repr), since JSON
    /// holds no NaN or infinity (swcom._plain's way).</summary>
    internal static JsonNode Number(double value) =>
        double.IsFinite(value) ? JsonValue.Create(value) : new JsonObject { ["float"] = PyText.Repr(value) };

    internal static JsonArray Texts(IEnumerable<string> items) => [.. items.Select(s => (JsonNode)JsonValue.Create(s))];
}

/// <summary>The outcome of a <c>part.build</c>: the build's result, what was read back, and the revision.</summary>
public sealed class PartBuildOutcome : JobOutcome
{
    internal PartBuildOutcome(GearJob job, BuildResult result, ReadBack? readBack, string revision, bool made)
        : base(job.Job, job.RequestKey)
    {
        Result = result;
        ReadBack = readBack;
        Revision = revision;
        Made = made;
    }

    public BuildResult Result { get; }

    /// <summary>Null when no document was made, so nothing could be read.</summary>
    public ReadBack? ReadBack { get; }

    public string Revision { get; }

    /// <summary>Whether the gate's part was adopted (<c>NewPart</c> succeeded).</summary>
    public bool Made { get; }

    /// <summary>No failure and rebuilt: a build that did not rebuild cleanly is never one to keep (M0's rule).</summary>
    public override bool Ok => Result.Ok && Result.Rebuilt;

    public override string FailureMessage
    {
        get
        {
            if (Ok)
            {
                return "";
            }
            var title = Result.Document.Length > 0 ? Result.Document : "the new part";
            if (Result.Ok)
            {
                return $"The gear build of {title} did not rebuild cleanly; the part is left open, unsaved.";
            }
            if (Result.StoppedAt.Length > 0)
            {
                var at = Result.Failures.FirstOrDefault(f => f.What == Result.StoppedAt);
                var why = at.What is null ? Result.Failures[0].Why : at.Why;
                return $"The gear build of {title} failed at {Result.StoppedAt}: {why}";
            }
            var first = Result.Failures[0];
            return $"The gear build of {title} failed: {first.What} {first.Why}";
        }
    }

    public override IReadOnlyList<string> LogLines() => Result.LogLines();

    /// <summary>The failures the result's JSON names: the build's own, and, when the build made none but did not
    /// rebuild cleanly, <see cref="Findings.RebuildFailureWhat"/>. <see cref="Result"/> is left as Python's
    /// <c>BuildResult</c> would be (the fixtures hold it so).</summary>
    public IReadOnlyList<(string What, string Why)> WireFailures =>
        Ok || !Result.Ok
            ? Result.Failures
            : [.. Result.Failures, (Findings.RebuildFailureWhat, Findings.RebuildFailureWhy)];

    public override JsonObject ToJson()
    {
        var r = Result;
        var dimensions = new JsonObject();
        foreach (var pair in r.Dimensions)
        {
            dimensions[pair.Key] = pair.Value;
        }
        return new JsonObject
        {
            ["schema"] = Findings.Schema,
            ["job"] = Job,
            ["requestKey"] = RequestKey,
            ["ok"] = Ok,
            ["library"] = Library(),
            ["solidworks"] = new JsonObject { ["revision"] = Revision },
            ["document"] = new JsonObject { ["title"] = r.Document, ["path"] = r.Path, ["documentRef"] = "" },
            ["kind"] = r.Kind,
            ["recipe"] = r.Recipe,
            ["trig"] = r.Trig,
            ["done"] = Texts(r.Done),
            ["failures"] = FailureArray(WireFailures),
            ["stoppedAt"] = r.StoppedAt,
            ["features"] = Texts(r.Features),
            ["dimensions"] = dimensions,
            ["manual"] = Texts(r.Manual),
            ["checks"] = Texts(r.Checks),
            ["rebuilt"] = r.Rebuilt,
            ["saved"] = r.Saved,
            ["components"] = new JsonObject(),
            ["mates"] = new JsonArray(),
            ["mateProblems"] = new JsonArray(),
            ["turnedRound"] = new JsonArray(),
            ["read"] = ReadBack?.Read.DeepClone() ?? new JsonObject(),
            ["readErrors"] = ReadBack?.Errors.DeepClone() ?? new JsonObject(),
            ["created"] = new JsonObject
            {
                ["documents"] = Made && r.Document.Length > 0 ? Texts([r.Document]) : new JsonArray(),
                ["components"] = new JsonArray(),
                ["mates"] = new JsonArray(),
                ["features"] = Texts(r.Features),
            },
            ["left"] = Made ? "open, unsaved" : "as the gate made it",
        };
    }
}

/// <summary>The outcome of a <c>part.read</c>: the readings of the document SW-Agent bound as the job's target. A raw
/// read: nothing read is compared with the job's <c>expect</c> (a part the user has edited reads otherwise, and is
/// meant to); Python judges the readings (<c>jobs.result.read_problems</c>).</summary>
public sealed class PartReadOutcome : JobOutcome
{
    internal PartReadOutcome(GearJob job, DocumentInfo? document, ReadBack readBack, string revision,
                             IReadOnlyList<(string What, string Why)> failures)
        : base(job.Job, job.RequestKey)
    {
        Document = document;
        ReadBack = readBack;
        Revision = revision;
        Failures = failures;
    }

    public DocumentInfo? Document { get; }
    public ReadBack ReadBack { get; }
    public string Revision { get; }

    /// <summary>What stopped the read before its readings (no document, not a part), as (what, why).</summary>
    public IReadOnlyList<(string What, string Why)> Failures { get; }

    /// <summary>The document was read, is a part, and every reading read.</summary>
    public override bool Ok => Failures.Count == 0 && Document is not null && ReadBack.Errors.Count == 0;

    public override string FailureMessage
    {
        get
        {
            if (Ok)
            {
                return "";
            }
            if (Failures.Count > 0)
            {
                return $"The gear read failed at {Failures[0].What}: {Failures[0].Why}";
            }
            var title = Document?.Title ?? "the part";
            if (ReadBack.Errors.Count == 0)
            {
                return $"The gear read of {title} failed.";
            }
            var first = ReadBack.Errors.First();
            return $"The gear read of {title} could not read {ReadBack.Errors.Count} of its readings, the first " +
                   $"{first.Key}: {(string?)first.Value}";
        }
    }

    /// <summary>The failures the result's JSON names: what stopped the read, then each reading that failed as
    /// <c>("read &lt;key&gt;", sentence)</c>, in the readings' order.</summary>
    public IReadOnlyList<(string What, string Why)> WireFailures
    {
        get
        {
            var failures = new List<(string What, string Why)>(Failures);
            failures.AddRange(ReadBack.Errors.Select(e => (Findings.ReadFailurePrefix + e.Key, (string?)e.Value ?? "")));
            if (!Ok && failures.Count == 0)
            {
                failures.Add(("the document", "SW-Agent bound no document to the read."));
            }
            return failures;
        }
    }

    public override IReadOnlyList<string> LogLines()
    {
        var lines = new List<string> { $"read    {Document?.Title ?? "(no document)"}" };
        lines.AddRange(Failures.Select(f => $"FAIL    {f.What}: {f.Why}"));
        lines.AddRange(ReadBack.Errors.Select(e => $"FAIL    read {e.Key}: {(string?)e.Value}"));
        if (Ok)
        {
            lines.Add($"ok      {ReadBack.Read.Count} readings");
        }
        return lines;
    }

    public override JsonObject ToJson() => new()
    {
        ["schema"] = Findings.Schema,
        ["job"] = Job,
        ["requestKey"] = RequestKey,
        ["ok"] = Ok,
        ["library"] = Library(),
        ["solidworks"] = new JsonObject { ["revision"] = Revision },
        ["document"] = new JsonObject
        {
            ["title"] = Document?.Title ?? "",
            ["path"] = Document?.Path ?? "",
            ["documentRef"] = "",
        },
        ["failures"] = FailureArray(WireFailures),
        ["read"] = ReadBack.Read.DeepClone(),
        ["readErrors"] = ReadBack.Errors.DeepClone(),
    };
}

/// <summary>A job refused before anything reached SolidWorks (its text, its shape, or its plan).</summary>
public sealed class RefusedOutcome : JobOutcome
{
    internal RefusedOutcome(string job, string requestKey, string reason) : base(job, requestKey) => Reason = reason;

    public string Reason { get; }

    public override bool Ok => false;

    public override string FailureMessage => "The gear job is refused and nothing is built: " + Reason;

    public override IReadOnlyList<string> LogLines() => [$"REFUSED {Reason}"];

    public override JsonObject ToJson() => new()
    {
        ["schema"] = Findings.Schema,
        ["job"] = Job,
        ["requestKey"] = RequestKey,
        ["ok"] = false,
        ["library"] = Library(),
        ["refused"] = Reason,
        ["failures"] = new JsonArray(new JsonArray("the job", Reason)),
        ["stoppedAt"] = "the job",
        ["left"] = "nothing was made",
    };
}
