// -- the interpreter (swbuild: the part runners, _kept, _run, _verify; base.describe for the step's label)

string Str(Dictionary<string, object> op, string key) => (string)op[key];
double[] Pair(Dictionary<string, object> op, string key) => (double[])op[key];

// AddGlobal.expression_for / LinkDimension.expression_for.
string ExpressionFor(Dictionary<string, object> op) =>
    trig == "radians" && Str(op, "radian_expression").Length > 0 ? Str(op, "radian_expression") : Str(op, "expression");

// base.describe: one op as one log line, and the label a failed step is reported under.
string Describe(Dictionary<string, object> op)
{
    var kind = Str(op, "op");
    var construction = op.TryGetValue("construction", out var c) && (bool)c ? " construction" : "";
    switch (kind)
    {
        case "AddGlobal": return "global  " + EqText(Str(op, "name"), ExpressionFor(op));
        case "LinkDimension": return "link    " + EqText(Str(op, "dimension"), ExpressionFor(op));
        case "ManualStep": return "MANUAL  " + Str(op, "text");
        case "CustomProperty": return $"prop    {Q(Str(op, "name"))} = {Str(op, "value")}";
        case "NewPart": return "new     NewPart from " + (Str(op, "template").Length > 0 ? Str(op, "template") : "(default template)");
        case "Circle": return $"circle  {Str(op, "id")} at {Pt(Pair(op, "centre"))} r {R6((double)op["radius"])}{construction}";
        case "Arc": return $"arc     {Str(op, "id")} about {Pt(Pair(op, "centre"))} {Pt(Pair(op, "start"))} -> {Pt(Pair(op, "end"))}";
        case "Line": return $"line    {Str(op, "id")} {Pt(Pair(op, "start"))} -> {Pt(Pair(op, "end"))}{construction}";
        case "EquationCurve": return $"curve   {Str(op, "id")} x: {Str(op, "x")} | y: {Str(op, "y")} | t: {Str(op, "t1")} .. {Str(op, "t2")}";
        case "Relation": return $"relate  {Str(op, "kind")} {string.Join(" ", (string[])op["refs"])}";
        case "Dimension": return $"dim     {Str(op, "name")} = {R6((double)op["value"])} {Str(op, "unit")} on {string.Join(" ", (string[])op["refs"])}";
        case "OpenSketch": return $"sketch  {Str(op, "id")} on plane {op["plane"]}";
        case "CloseSketch": return $"close   {Str(op, "id")} as {Q(Str(op, "name"))}";
        case "Axis": return $"axis    {Q(Str(op, "name"))} through planes {((int[])op["planes"])[0]} and {((int[])op["planes"])[1]}";
        case "Extrude": return $"extrude {Q(Str(op, "name"))} from {Str(op, "sketch")}, depth {Lit((double)op["depth"])} ({Str(op, "depth_dim")})";
        case "Cut": return $"cut     {Q(Str(op, "name"))} from {Str(op, "sketch")}, through all";
        case "CircularPattern": return $"pattern {Q(Str(op, "name"))} of {Str(op, "feature")} about {Str(op, "axis")}, {op["count"]} ({Str(op, "count_dim")})";
        case "Rebuild": return "rebuild once";
    }
    return kind;
}

// _kept: a name SolidWorks kept other than the one asked for stops the build.
void Kept(string what, string wanted, string kept)
{
    if (kept != wanted)
        throw R($"SolidWorks named the {what} {Q(kept)} instead of {Q(wanted)}, so the equations that name it would break.");
    features.Add(kept);
}

// One op, as swbuild's runner for it: what it did as one line of the log.
string RunOp(Dictionary<string, object> op)
{
    var kind = Str(op, "op");
    switch (kind)
    {
        case "AddGlobal":
            AddEquation(EqText(Str(op, "name"), ExpressionFor(op)));
            return $"global \"{Str(op, "name")}\"";
        case "LinkDimension":
        {
            // A dimension SolidWorks named for itself is linked by what it kept.
            var dimension = dimensions.TryGetValue(Str(op, "dimension"), out var keptName) ? keptName : Str(op, "dimension");
            AddEquation(EqText(dimension, ExpressionFor(op)));
            return $"link \"{dimension}\"";
        }
        case "Axis":
            Kept("axis", Str(op, "name"), InsertAxis(Str(op, "id"), Str(op, "name"), (int[])op["planes"]));
            return $"axis {Str(op, "name")}";
        case "OpenSketch":
            OpenSketch(Str(op, "id"), (int)op["plane"]);
            return $"sketch {Str(op, "id")} opened on plane {op["plane"]}";
        case "Circle":
            DrawCircle(Str(op, "id"), Pair(op, "centre"), (double)op["radius"], (bool)op["construction"]);
            return $"circle {Str(op, "id")}";
        case "Arc":
            DrawArc(Str(op, "id"), Pair(op, "centre"), Pair(op, "start"), Pair(op, "end"), (int)op["direction"], (bool)op["construction"]);
            return $"arc {Str(op, "id")}";
        case "Line":
            DrawLine(Str(op, "id"), Pair(op, "start"), Pair(op, "end"), (bool)op["construction"]);
            return $"line {Str(op, "id")}";
        case "EquationCurve":
            DrawCurve(Str(op, "id"), Str(op, "x"), Str(op, "y"), Str(op, "t1"), Str(op, "t2"), Pair(op, "start"), Pair(op, "end"));
            return $"curve {Str(op, "id")}";
        case "Relation":
        {
            var refs = (string[])op["refs"];
            var note = Relate(Str(op, "kind"), refs);
            return $"{Str(op, "kind")} {string.Join(" ", refs)}" + (note.Length > 0 ? $" ({note})" : "");
        }
        case "Dimension":
        {
            var kept = AddDimension(Str(op, "name"), (string[])op["refs"], Pair(op, "at"));
            if (kept != Str(op, "name"))
                throw R($"SolidWorks named the dimension {Q(kept)} instead of {Q(Str(op, "name"))}.");
            dimensions[Str(op, "name")] = kept;
            return $"dimension {Str(op, "name")}";
        }
        case "CloseSketch":
        {
            var kept = CloseSketch(Str(op, "id"), Str(op, "name"));
            Kept("sketch", Str(op, "name"), kept);
            foreach (var planned in dimensions.Keys.Where(k => !k.Contains('@')).ToList())
            {
                var value = dimensions[planned];
                dimensions.Remove(planned);
                dimensions[$"{planned}@{kept}"] = $"{value}@{kept}";
            }
            return $"sketch {Str(op, "name")}";
        }
        case "Extrude":
        {
            var made = Extrude(Str(op, "id"), Str(op, "sketch"), Str(op, "name"), (double)op["depth"], Str(op, "depth_dim"));
            Kept("extrusion", Str(op, "name"), made[0]);
            if (made[1] != Str(op, "depth_dim"))
                throw R($"The depth of {made[0]} kept the name {Q(made[1])} instead of {Q(Str(op, "depth_dim"))}.");
            dimensions[$"{Str(op, "depth_dim")}@{Str(op, "name")}"] = $"{made[1]}@{made[0]}";
            return $"extrude {Str(op, "name")}";
        }
        case "Cut":
            Kept("cut", Str(op, "name"), CutExtrude(Str(op, "id"), Str(op, "sketch"), Str(op, "name")));
            return $"cut {Str(op, "name")}";
        case "CircularPattern":
        {
            var made = CircularPattern(Str(op, "id"), Str(op, "name"), Str(op, "axis"), Str(op, "feature"), (int)op["count"], Str(op, "count_dim"));
            Kept("pattern", Str(op, "name"), made[0]);
            if (made[1] != Str(op, "count_dim"))
                throw R($"The count of {made[0]} kept the name {Q(made[1])} instead of {Q(Str(op, "count_dim"))}.");
            dimensions[$"{Str(op, "count_dim")}@{Str(op, "name")}"] = $"{made[1]}@{made[0]}";
            return $"pattern {Str(op, "name")} × {op["count"]}";
        }
        case "CustomProperty":
            SetProperty(Str(op, "name"), Str(op, "value"));
            return $"property {Q(Str(op, "name"))}";
    }
    // The job reader refuses every other op before anything is drawn; reaching here is a fault in this trial.
    throw new InvalidOperationException($"The M0 trial has no runner for {kind}.");
}

// _run: every op after NewPart in order, stopping at the first refusal; ManualStep and Rebuild are counted or done
// around the loop.
void RunOps()
{
    for (var i = 1; i < ops.Count; i++)
    {
        ctx.Cancel.ThrowIfCancellationRequested();
        var op = ops[i];
        var kind = Str(op, "op");
        if (kind == "ManualStep" || kind == "Rebuild")
            continue;
        phase = Describe(op);
        try { done.Add(RunOp(op)); }
        catch (Exception x) when (IsRefusal(x))
        {
            failures.Add(new object[] { phase, Said(x) });
            stoppedAt = phase;
            ResetSketchSettings();
            return;
        }
        catch (Exception x) when (!(x is OperationCanceledException) && sketchSettingsChanged)
        {
            ResetSketchSettings();
            throw;
        }
    }
}

// _verify: every global's value against the maths for the trig units measured, and every sketch's definition.
void Verify()
{
    if (failures.Count > 0)
        return;
    var expected = trig == "radians" ? expectRadians : expectDegrees;
    var got = EquationValues();
    foreach (var pair in expected)
    {
        if (!got.TryGetValue(pair.Key, out var value))
            failures.Add(new object[] { $"\"{pair.Key}\"", "is not in the Equation Manager after the rebuild." });
        else if (Math.Abs(value - pair.Value) > tolerance * Math.Max(1.0, Math.Abs(pair.Value)))
            failures.Add(new object[] { $"\"{pair.Key}\"", $"SolidWorks has {Repr(value)} where the maths says {Repr(pair.Value)}." });
    }
    if (expected.Count > 0 && failures.Count == 0)
        done.Add($"{expected.Count} globals read back and match the maths");
    foreach (var op in ops.Where(o => Str(o, "op") == "CloseSketch"))
    {
        var name = Str(op, "name");
        var status = SketchStatus(name);
        if (status != 3)
        {
            var word = status == 2 ? "under-defined" : status == 4 ? "over-defined" : $"in state {status}";
            checks.Add($"{name} is {word}, not fully defined");
        }
        else
            done.Add($"{name} is fully defined");
    }
}
