// -- the call log and the sentences (swcom.call, _guarded, _put, ComError; swbuild._said)
//
// An entry is swcom.CallLog's: seq, phase, op ("invoke" for a call or a property read, "put" for a property set, and
// "kit" for what SW-Agent's Kit does in place of a Python call), member, args as plain values taken before the call,
// ms, result, error, and out for by-reference arguments as SolidWorks left them. A COM object is {"object": "com"};
// a typed null that Python passes as a VARIANT is a plain null here. The member is the interop member's name as
// Python's late binding spells it (Equation, not get_Equation).

// A value as plain JSON data, decided by its type alone (swcom._plain).
object Plain(object v, int depth)
{
    if (v == null || v is bool || v is string || v is int || v is short || v is long)
        return v;
    if (v is double d)
        return double.IsFinite(d) ? d : new Dictionary<string, object> { ["float"] = d.ToString(ci) };
    if (System.Runtime.InteropServices.Marshal.IsComObject(v))
        return new Dictionary<string, object> { ["object"] = "com" };
    if (v is Array a)
    {
        if (depth >= 16)
        {
            if (!logProblems.Contains("a value nested deeper than 16 was cut"))
                logProblems.Add("a value nested deeper than 16 was cut");
            return new Dictionary<string, object> { ["cut"] = v.GetType().Name };
        }
        var list = new List<object>();
        foreach (var item in a)
            list.Add(Plain(item, depth + 1));
        return list;
    }
    return new Dictionary<string, object> { ["object"] = v.GetType().Name };
}

Dictionary<string, object> Entry(string op, string m, object[] a)
{
    member = m;
    var e = new Dictionary<string, object>
    {
        ["seq"] = log.Count + 1, ["phase"] = phase, ["op"] = op, ["member"] = m,
        ["args"] = Plain(a ?? new object[] { null }, 0),
    };
    log.Add(e);
    return e;
}

double Ms(long started) => Math.Round(System.Diagnostics.Stopwatch.GetElapsedTime(started).TotalMilliseconds, 3);

Dictionary<string, object> Err(Exception x)
{
    var e = new Dictionary<string, object> { ["type"] = x.GetType().Name, ["text"] = x.Message };
    if (x is System.Runtime.InteropServices.ExternalException || x.HResult < 0)
        e["hresult"] = "0x" + unchecked((uint)x.HResult).ToString("X8", ci);
    return e;
}

// ComError's sentence: the member, what SolidWorks (or COM) said, the HRESULT, and what a lost or busy session means.
string ComSentence(string m, Exception x)
{
    var h = unchecked((uint)x.HResult);
    var said = (x.Message ?? "").Trim().TrimEnd('.');
    if (said.Length == 0)
        said = "no reason given";
    var lost = new uint[] { 0x800706BA, 0x800706BE, 0x800706BF, 0x80010108, 0x80010007, 0x80010012 };
    var busy = new uint[] { 0x80010001, 0x8001010A };
    var tail = lost.Contains(h) ? " SolidWorks may have closed or crashed."
        : busy.Contains(h) ? " SolidWorks was busy, perhaps with a dialog open; close it in SolidWorks and try again." : "";
    return $"SolidWorks did not complete {m}: {said} (0x{h.ToString("X8", ci)}).{tail}";
}

// A SolidWorks refusal (swcom.SolidWorksError): a sentence of ours, caught by the op loop as a step's failure.
Exception R(string sentence) => new ApplicationException(sentence);

// One member invoked (a call or a property read), logged, its failure turned into ComError's sentence.
T C<T>(string m, Func<T> f, params object[] a)
{
    var e = Entry("invoke", m, a);
    var t = System.Diagnostics.Stopwatch.GetTimestamp();
    try
    {
        var v = f();
        e["ms"] = Ms(t);
        e["result"] = Plain(v, 0);
        e["error"] = null;
        return v;
    }
    catch (Exception x) when (!(x is OperationCanceledException))
    {
        e["ms"] = Ms(t);
        e["error"] = Err(x);
        throw new ApplicationException(ComSentence(m, x), x);
    }
}

// A member with nothing back (a void call).
void V(string m, Action f, params object[] a) => C<object>(m, () => { f(); return null; }, a);

// A property put (swcom._put): op "put", the value as its one argument, "setting X" in the sentence.
void P(string m, object value, Action f)
{
    var e = Entry("put", m, new[] { value });
    var t = System.Diagnostics.Stopwatch.GetTimestamp();
    try
    {
        f();
        e["ms"] = Ms(t);
        e["error"] = null;
    }
    catch (Exception x) when (!(x is OperationCanceledException))
    {
        e["ms"] = Ms(t);
        e["error"] = Err(x);
        throw new ApplicationException(ComSentence("setting " + m, x), x);
    }
}

// What SW-Agent's Kit does where the Python build made a call of its own, so the two logs can be set side by side.
Dictionary<string, object> K(string m, string note, params object[] a)
{
    var e = Entry("kit", m, a);
    e["note"] = note;
    return e;
}

// swbuild._said: a refusal as it came, anything else named, since it is not a sentence of ours.
string Said(Exception x)
{
    if (x is ApplicationException)
        return x.Message;
    var text = (x.Message ?? "").Trim().TrimEnd('.');
    return "it stopped on an unexpected " + x.GetType().Name + (text.Length > 0 ? ": " + text + "." : ".");
}

bool IsRefusal(Exception x) => x is ApplicationException;

// Python's repr of a string, as the sentences quote names.
string Q(string s)
{
    s ??= "";
    if (s.Contains('\'') && !s.Contains('"'))
        return "\"" + s.Replace("\\", "\\\\") + "\"";
    return "'" + s.Replace("\\", "\\\\").Replace("'", "\\'") + "'";
}

// Python's repr of a float.
string Repr(double v)
{
    var s = v.ToString("R", ci);
    if (s.Contains('E'))
    {
        var parts = s.Split('E');
        var exponent = int.Parse(parts[1], ci);
        s = parts[0] + "e" + (exponent < 0 ? "-" : "+") + Math.Abs(exponent).ToString("00", ci);
    }
    else if (double.IsFinite(v) && !s.Contains('.'))
        s += ".0";
    return s;
}

// equations.literal: nine decimals, trailing zeros and a negative zero dropped.
string Lit(double v)
{
    var t = v.ToString("F9", ci);
    if (t.StartsWith('-') && double.Parse(t, ci) == 0.0)
        t = t.Substring(1);
    if (t.Contains('.'))
        t = t.TrimEnd('0').TrimEnd('.');
    return t.Length == 0 || t == "-0" ? "0" : t;
}

string R6(double v) => Lit(Math.Round(v, 6, MidpointRounding.ToEven));
string Pt(double[] p) => "(" + string.Join(", ", p.Select(R6)) + ")";
string F4(double v) => v.ToString("F4", ci);

// equations.equation_text: "Name"= expression, the spacing the Equation Manager writes.
string EqText(string name, string expression) => "\"" + name + "\"= " + expression;

void Note(string line)
{
    try { ctx.Log(line); }
    catch (Exception) { }
}

string Clip(string s, int most) => s.Length > most ? s.Substring(0, most - 1) + "…" : s;

// One call-log entry as one progress line: the member, its arguments, and its error with the HRESULT, or what it set
// or gave back.
string Brief(Dictionary<string, object> e)
{
    var args = Clip(System.Text.Json.JsonSerializer.Serialize(e["args"]), 100);
    string said;
    if (e["error"] is Dictionary<string, object> error)
        said = $"error {error["type"]}{(error.TryGetValue("hresult", out var h) ? " " + h : "")}: {Clip((string)error["text"] ?? "", 120)}";
    else if ((string)e["op"] == "put")
        said = "set";
    else
        said = "gave " + Clip(System.Text.Json.JsonSerializer.Serialize(e.TryGetValue("result", out var r) ? r : null), 60);
    return $"CALL    #{e["seq"]} {e["member"]} {args} -> {said}";
}

// For a build that throws: SW-Agent keeps a throwing job's error and progress lines but not its result, so the last
// few calls of the step it stopped at go into the progress (at most three lines). The entries that failed are shown;
// if none did, the step's last calls, leaving out what Where() reads for a sentence (the active document and its
// title, the selection count), which the failure already says. A step with no entries of its own (the build, the
// batch's rebuild) shows the call log's last failed calls, if any.
List<string> FailedCalls(string at)
{
    var entries = calls.Cast<Dictionary<string, object>>().Where(e => e.ContainsKey("error")).ToList();
    var step = entries.Where(e => (string)e["phase"] == at).ToList();
    var errored = (step.Count > 0 ? step : entries).Where(e => e["error"] != null).ToList();
    var aside = new[] { "ActiveDoc", "GetTitle", "SelectionManager", "GetSelectedObjectCount2" };
    var shown = errored.Count > 0 ? errored : step.Where(e => !aside.Contains((string)e["member"])).ToList();
    return shown.Skip(Math.Max(0, shown.Count - 3)).Select(Brief).ToList();
}
