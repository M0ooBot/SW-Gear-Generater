namespace GearGenerator.Jobs;

/// <summary>
/// A <c>part.read</c> (PLAN-MCP §2.3): the readings of <see cref="Readings"/> on the part SW-Agent bound as the job's
/// target, changing nothing. M0's read-alone variant (main_read.csx) as a job of its own: the job carries the plan the
/// part was built from, so the globals and sketches to read are named by it.
/// <para>
/// A raw read. The job's <c>expect</c> is not compared with what is read, and no reading is judged: a part the user
/// has edited since it was built reads otherwise and is meant to (the qualification's read after the hand edit). The
/// read fails only when it could not read: no part, SolidWorks older than 2024, or a reading that would not come.
/// Python judges the readings (<c>jobs.result.read_problems</c>, given the <c>expect</c> when it should hold).
/// </para>
/// </summary>
public static class PartRead
{
    /// <summary>Read the bound part. Throws only <see cref="OperationCanceledException"/>.</summary>
    public static PartReadOutcome Run(GearJob job, IGearSolidWorks sw, CancellationToken cancel)
    {
        ArgumentNullException.ThrowIfNull(job);
        ArgumentNullException.ThrowIfNull(sw);
        if (job.Job != Findings.JobPartRead)
        {
            throw new ArgumentException($"PartRead runs a {Findings.JobPartRead} job, not {job.Job}.", nameof(job));
        }
        var failures = new List<(string What, string Why)>();
        var revision = "";
        try
        {
            revision = sw.Revision ?? "";
            if (!PartBuild.MeetsMinimum(revision))
            {
                throw new SolidWorksRefusalException(
                    $"Reading needs SolidWorks {Findings.MinimumMajor + Findings.YearOffset} or newer; this is " +
                    $"revision {PyText.Repr(revision)}.");
            }
        }
        catch (Exception exc) when (exc is not OperationCanceledException)
        {
            failures.Add(("the revision", PartBuild.Said(exc)));
        }
        if (failures.Count > 0)
        {
            return new PartReadOutcome(job, null, new ReadBack(), revision, failures);
        }

        DocumentInfo? document = null;
        var readBack = new ReadBack();
        try
        {
            sw.BeginBuild();
        }
        catch (Exception exc) when (exc is not OperationCanceledException)
        {
            failures.Add(("the read", PartBuild.Said(exc)));
            return new PartReadOutcome(job, null, readBack, revision, failures);
        }
        try
        {
            try
            {
                document = sw.UseDocument();
                if (document is null)
                {
                    throw new SolidWorksRefusalException("SW-Agent bound no document to the read.");
                }
                if (document.DocType != Findings.DocPart)
                {
                    throw new SolidWorksRefusalException(
                        $"The document {document.Title} is of type {PyText.Int(document.DocType)}, not a part.");
                }
            }
            catch (Exception exc) when (exc is not OperationCanceledException)
            {
                failures.Add(("the document", PartBuild.Said(exc)));
            }
            if (failures.Count == 0)
            {
                readBack = Readings.Take(sw, job.Plan, cancel);
            }
        }
        finally
        {
            try
            {
                sw.EndBuild();
            }
            catch (Exception exc) when (exc is not OperationCanceledException)
            {
                failures.Add(("the end of the read", PartBuild.Said(exc)));
            }
        }
        return new PartReadOutcome(job, document, readBack, revision, failures);
    }
}
