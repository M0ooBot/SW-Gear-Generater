// -- the read-back alone (join_spur.py --variant read): a read-only sw_run_snippet whose one target is the part a build
// left open, doc:<title>, with the same params.job. It takes the same readings as the build's own read-back (70_read),
// so the part as built and the same part after "No. of Teeth" was changed to 40 and rebuilt are set side by side with
// one reader. It changes nothing: it finds the document by its title in SolidWorks' list of open documents (as
// swcom.Session.documents walks it) and reads.

ReadJob(ctx.Params.GetString("job"));
// A verified read binds its targets as one text or as a list (VerifiedScriptRequest.SingleTarget).
string target;
try
{
    var targets = ctx.Params.GetFiles("targets");
    target = targets.Count == 1 ? targets[0] : "";
}
catch (InvalidCastException) { target = ctx.Params.GetString("targets"); }
if (!target.StartsWith("doc:", StringComparison.Ordinal))
    throw Refuse("the read takes one target, the built part as doc:<title>.");
title = target.Substring(4);
log = reads;
phase = "connect";
revision = C("RevisionNumber", () => app.RevisionNumber());
phase = "find";
// The whole list, to its end: a title two open documents share names neither, and nothing is read.
ModelDoc2 open = null;
var matches = 0;
var next = C("GetFirstDocument", () => (ModelDoc2)app.GetFirstDocument());
var walked = 0;
while (next != null && walked < 100000)
{
    walked++;
    var current = next;
    var walkedTitle = C("GetTitle", () => current.GetTitle());
    // The user's other documents are bystanders: their GetTitle entries keep the call but not the title.
    if (walkedTitle != title)
        ((Dictionary<string, object>)log[log.Count - 1])["result"] = "<another document>";
    if (walkedTitle == title)
    {
        matches++;
        open ??= current;
    }
    next = C("GetNext", () => (ModelDoc2)current.GetNext());
}
if (matches != 1 || C("GetType", () => ((IModelDoc2)open).GetType()) != 1)
    throw new InvalidOperationException(matches == 0 ? $"No open document is titled {title}, so there is nothing to read."
        : matches > 1 ? $"{matches} open documents are titled {title}, so which one to read is not known."
        : $"The open document titled {title} is not a part.");
doc = open;
path = C("GetPathName", () => doc.GetPathName());
ReadBack();
log = reads;
timing["totalMs"] = clock.ElapsedMilliseconds;
ctx.SetResult(new Dictionary<string, object>
{
    ["schema"] = 1,
    ["job"] = "part.read",
    ["requestKey"] = requestKey,
    ["ok"] = readErrors.Count == 0,
    ["library"] = new Dictionary<string, object> { ["name"] = "gear-generator", ["version"] = "m0-trial", ["form"] = "snippet", ["source"] = "probe/csharp/spur" },
    ["solidworks"] = new Dictionary<string, object> { ["revision"] = revision },
    ["document"] = new Dictionary<string, object> { ["title"] = title, ["path"] = path, ["documentRef"] = "", ["titled"] = matches },
    ["read"] = read,
    ["readErrors"] = readErrors,
    ["timing"] = timing,
    ["readLog"] = new Dictionary<string, object> { ["format"] = 1, ["entries"] = reads },
});
Note($"read    {title}: bodies {(read.TryGetValue("bodies", out var bodiesRead) ? bodiesRead : "?")}, volume {(read.TryGetValue("volumeMm3", out var volumeRead) ? volumeRead : "?")} mm3, {readErrors.Count} reading(s) failed");
