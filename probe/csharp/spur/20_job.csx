// -- the job (PLAN-MCP §2.3), read strictly; anything this trial does not build is refused before anything is drawn
//
// Every op the M0 trial interprets, with its fields in base.op_fields order and the JSON type each must have:
// s text, n a finite number, i a whole number, b true or false, p two numbers [x, y] in mm, i2 two whole numbers,
// sa one or more texts. tests/test_jobs_spur_source.py holds this table to gears/base.py and jobs/model.M0_OPS.
// An op not in it (SaveAs, a RefPlane, a sweep, a mate ...) is refused, never skipped.
var opFields = new Dictionary<string, string>
{
    ["NewPart"] = "template:s",
    ["AddGlobal"] = "name:s,expression:s,radian_expression:s",
    ["LinkDimension"] = "dimension:s,expression:s,radian_expression:s",
    ["Axis"] = "id:s,name:s,planes:i2",
    ["OpenSketch"] = "id:s,plane:i",
    ["Circle"] = "id:s,centre:p,radius:n,construction:b",
    ["Arc"] = "id:s,centre:p,start:p,end:p,direction:i,construction:b",
    ["Line"] = "id:s,start:p,end:p,construction:b",
    ["EquationCurve"] = "id:s,x:s,y:s,t1:s,t2:s,start:p,end:p",
    ["Relation"] = "kind:s,refs:sa",
    ["Dimension"] = "name:s,refs:sa,at:p,value:n,unit:s",
    ["CloseSketch"] = "id:s,name:s",
    ["Extrude"] = "id:s,sketch:s,name:s,depth:n,depth_dim:s",
    ["Cut"] = "id:s,sketch:s,name:s",
    ["CircularPattern"] = "id:s,name:s,axis:s,feature:s,count:i,count_dim:s",
    ["CustomProperty"] = "name:s,value:s",
    ["ManualStep"] = "cause:s,text:s",
    ["Rebuild"] = "",
};
// findings.RELATIONS: the relation kinds a spur's sketches use, with their verified constants.
var relations = new Dictionary<string, string>
{
    ["coincident"] = "sgCOINCIDENT", ["tangent"] = "sgTANGENT", ["symmetric"] = "sgSYMMETRIC",
    ["horizontal"] = "sgHORIZONTAL2D", ["fixed"] = "sgFIXED", ["equal"] = "sgSAMELENGTH", ["vertical"] = "sgVERTICAL2D",
};

Exception Refuse(string why) => new InvalidOperationException("The gear job is refused and nothing is built: " + why);

void Keys(System.Text.Json.Nodes.JsonObject o, string what, params string[] keys)
{
    var have = o.Select(p => p.Key).ToList();
    if (have.Count != keys.Length || keys.Any(k => !have.Contains(k)))
        throw Refuse($"{what} has the keys [{string.Join(", ", have)}], not [{string.Join(", ", keys)}].");
}

System.Text.Json.Nodes.JsonObject Obj(System.Text.Json.Nodes.JsonNode n, string what) =>
    n as System.Text.Json.Nodes.JsonObject ?? throw Refuse($"{what} is not an object.");

string Text(System.Text.Json.Nodes.JsonNode n, string what)
{
    if (n is System.Text.Json.Nodes.JsonValue v && v.GetValueKind() == System.Text.Json.JsonValueKind.String)
        return v.GetValue<string>();
    throw Refuse($"{what} is not text.");
}

double Number(System.Text.Json.Nodes.JsonNode n, string what)
{
    if (n is System.Text.Json.Nodes.JsonValue v && v.GetValueKind() == System.Text.Json.JsonValueKind.Number
        && v.TryGetValue<double>(out var d) && double.IsFinite(d))
        return d;
    throw Refuse($"{what} is not a finite number.");
}

int Whole(System.Text.Json.Nodes.JsonNode n, string what)
{
    if (n is System.Text.Json.Nodes.JsonValue v && v.GetValueKind() == System.Text.Json.JsonValueKind.Number
        && v.TryGetValue<int>(out var i))
        return i;
    throw Refuse($"{what} is not a whole number.");
}

System.Text.Json.Nodes.JsonArray Items(System.Text.Json.Nodes.JsonNode n, string what, int count)
{
    if (n is System.Text.Json.Nodes.JsonArray a && (count < 0 ? a.Count > 0 : a.Count == count))
        return a;
    throw Refuse($"{what} is not an array of {(count < 0 ? "one or more" : count.ToString(ci))} items.");
}

List<KeyValuePair<string, double>> Values(System.Text.Json.Nodes.JsonNode n, string what)
{
    var o = Obj(n, what);
    return o.Select(p => new KeyValuePair<string, double>(p.Key, Number(p.Value, what + "." + p.Key))).ToList();
}

Dictionary<string, object> ReadOp(System.Text.Json.Nodes.JsonNode n, int index)
{
    var o = Obj(n, $"plan.ops[{index}]");
    var kind = o.TryGetPropertyValue("op", out var k) ? Text(k, $"plan.ops[{index}].op") : "";
    if (!opFields.TryGetValue(kind, out var spec))
        throw Refuse($"step {index} is a {(kind.Length > 0 ? kind : "step with no op")}, which the M0 spur trial does not build (it comes with M1, PLAN-MCP §5).");
    var fields = spec.Length == 0 ? new string[0] : spec.Split(',');
    Keys(o, $"The {kind} step {index}", new[] { "op" }.Concat(fields.Select(f => f.Split(':')[0])).ToArray());
    var op = new Dictionary<string, object> { ["op"] = kind };
    foreach (var field in fields)
    {
        var name = field.Split(':')[0];
        var what = $"{kind}.{name} (step {index})";
        var value = o[name];
        switch (field.Split(':')[1])
        {
            case "s": op[name] = Text(value, what); break;
            case "n": op[name] = Number(value, what); break;
            case "i": op[name] = Whole(value, what); break;
            case "b":
                if (value is System.Text.Json.Nodes.JsonValue b && b.TryGetValue<bool>(out var flag))
                    op[name] = flag;
                else
                    throw Refuse($"{what} is not true or false.");
                break;
            case "p": op[name] = Items(value, what, 2).Select(x => Number(x, what)).ToArray(); break;
            case "i2": op[name] = Items(value, what, 2).Select(x => Whole(x, what)).ToArray(); break;
            case "sa": op[name] = Items(value, what, -1).Select(x => Text(x, what)).ToArray(); break;
        }
    }
    return op;
}

void ReadJob(string text)
{
    System.Text.Json.Nodes.JsonNode root;
    try { root = System.Text.Json.Nodes.JsonNode.Parse(text); }
    catch (Exception x) { throw Refuse("params.job is not JSON: " + x.Message); }
    var job = Obj(root, "The job");
    Keys(job, "The job", "schema", "job", "requestKey", "plan", "expect", "senses", "frames", "locators");
    if (Whole(job["schema"], "schema") != 1)
        throw Refuse("the job is not schema 1.");
    if (Text(job["job"], "job") != "part.build")
        throw Refuse($"the job is {Q(Text(job["job"], "job"))}; the M0 trial serves 'part.build' only.");
    requestKey = Text(job["requestKey"], "requestKey");
    // jobs/model.REQUEST_KEY, held whole: \z, since $ would let a trailing newline through.
    if (!System.Text.RegularExpressions.Regex.IsMatch(requestKey, @"^[A-Za-z0-9._-]{1,128}\z"))
        throw Refuse("requestKey is not 1 to 128 ASCII letters, digits, '-', '_' and '.'.");
    if (Obj(job["senses"], "senses").Count != 0 || Obj(job["frames"], "frames").Count != 0
        || !(job["locators"] is System.Text.Json.Nodes.JsonArray locators) || locators.Count != 0)
        throw Refuse("a part job carries no senses, frames or locators.");
    var plan = Obj(job["plan"], "plan");
    Keys(plan, "The plan", "kind", "recipe", "ops");
    planKind = Text(plan["kind"], "plan.kind");
    planRecipe = Text(plan["recipe"], "plan.recipe");
    if (planKind != "spur" || planRecipe != "A")
        throw Refuse($"the plan is a {planKind} gear, recipe {planRecipe}; the M0 trial builds a spur gear, recipe A, only.");
    var list = plan["ops"] as System.Text.Json.Nodes.JsonArray ?? throw Refuse("plan.ops is not an array.");
    for (var i = 0; i < list.Count; i++)
        ops.Add(ReadOp(list[i], i));
    if (ops.Count == 0 || (string)ops[0]["op"] != "NewPart")
        throw Refuse("the plan does not start with NewPart.");
    if ((string)ops[0]["template"] != "")
        throw Refuse("the plan names a part template, and one other than SolidWorks' default is refused for now (PLAN-MCP §8, decision 13).");
    if (ops.Skip(1).Any(o => (string)o["op"] == "NewPart"))
        throw Refuse("the plan makes more than one document.");
    if (ops.Count(o => (string)o["op"] == "Rebuild") != 1)
        throw Refuse("the plan does not hold exactly one rebuild.");
    foreach (var o in ops)
    {
        var kind = (string)o["op"];
        if (kind == "Relation" && !relations.ContainsKey((string)o["kind"]))
            throw Refuse($"there is no verified constant for a {o["kind"]} relation.");
        if (kind == "Dimension" && (string)o["unit"] != "mm")
            throw Refuse($"the dimension {o["name"]} is in {o["unit"]}; the M0 trial dimensions lengths in mm only.");
        if ((kind == "AddGlobal" && ((string)o["name"]).Contains('"')) || (kind == "LinkDimension" && ((string)o["dimension"]).Contains('"')))
            throw Refuse("a name in the Equation Manager cannot hold a double quote.");
    }
    var expect = Obj(job["expect"], "expect");
    Keys(expect, "expect", "globals", "valueTolerance");
    var globals = Obj(expect["globals"], "expect.globals");
    Keys(globals, "expect.globals", "degrees", "radians");
    expectDegrees = Values(globals["degrees"], "expect.globals.degrees");
    expectRadians = Values(globals["radians"], "expect.globals.radians");
    var names = ops.Where(o => (string)o["op"] == "AddGlobal").Select(o => (string)o["name"]).ToList();
    if (!expectDegrees.Select(p => p.Key).SequenceEqual(names) || !expectRadians.Select(p => p.Key).SequenceEqual(names))
        throw Refuse("expect.globals does not name the plan's globals in order.");
    tolerance = Number(expect["valueTolerance"], "expect.valueTolerance");
    if (tolerance <= 0)
        throw Refuse("expect.valueTolerance is not above 0.");
}
