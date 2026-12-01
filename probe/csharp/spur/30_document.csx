// -- the document, the feature tree, selecting, equations (swcom.Session: _describe, _set_millimetres, _walk,
// _by_name, _top_names, _made_since, _rename, _select_feature, select_plane_by_order, _add_equation, equations,
// detect_trig_units)

string Title() => C("GetTitle", () => doc.GetTitle());
Feature First() => C("FirstFeature", () => (Feature)doc.FirstFeature());
Feature Next(Feature f) => C("GetNextFeature", () => (Feature)f.GetNextFeature());
string Nm(Feature f) => C("Name", () => f.Name);

// _type_name: GetTypeName2, "?" when it will not say (naming a failure must not fail).
string Tn(Feature f)
{
    try { return C("GetTypeName2", () => f.GetTypeName2()); }
    catch (Exception x) when (!(x is OperationCanceledException)) { return "?"; }
}

string Rename(Feature f, string name)
{
    P("Name", name, () => f.Name = name);
    return Nm(f);
}

int Selected()
{
    var manager = C("SelectionManager", () => (SelectionMgr)doc.SelectionManager);
    return C("GetSelectedObjectCount2", () => manager.GetSelectedObjectCount2(-1), -1);
}

// _selection_context: where a refused selection happened, so the log says rather than guesses.
string Where()
{
    var active = C("ActiveDoc", () => (ModelDoc2)app.ActiveDoc);
    var activePart = active == null ? "no document" : active == doc ? "the target part" : "another document";
    return $"(in {Title()}, with {activePart} active and {Selected()} selected)";
}

// _retry_select: Select2 and Select4 now and then answered False with nothing selected just after a document was
// made; a moment later the same call worked. Judged by the count, retried briefly.
bool Retry(Func<bool> attempt, int before)
{
    for (var i = 0; i < 4; i++)
    {
        if (attempt() && Selected() > before)
            return true;
        System.Threading.Thread.Sleep(250);
    }
    return false;
}

void Clear() => V("ClearSelection2", () => doc.ClearSelection2(true), true);

void SelectFeature(Feature f, bool append, int mark)
{
    if (!append)
        Clear();
    var before = Selected();
    if (Retry(() => C("Select2", () => f.Select2(append, mark), append, mark), before))
        return;
    var type = Tn(f);
    var kind = type == "RefPlane" ? "PLANE" : type == "RefAxis" ? "AXIS" : type == "ProfileFeature" ? "SKETCH" : "BODYFEATURE";
    var name = Nm(f);
    var extension = C("Extension", () => doc.Extension);
    if (C("SelectByID2", () => extension.SelectByID2(name, kind, 0, 0, 0, append, mark, null, 0), name, kind, 0.0, 0.0, 0.0, append, mark, null, 0)
        && Selected() > before)
        return;
    throw R($"{name} ({Tn(f)}) could not be selected by Select2 or SelectByID2 {Where()}.");
}

List<Feature> Planes()
{
    var found = new List<Feature>();
    var f = First();
    while (f != null)
    {
        if (Tn(f) == "RefPlane")
            found.Add(f);
        f = Next(f);
    }
    return found;
}

// select_plane_by_order: the Nth reference plane in tree order, never by its English name.
string SelectPlane(int index, bool append, int mark)
{
    var planes = Planes();
    if (index < 1 || index > planes.Count)
        throw R($"There is no reference plane {index}; the document has {planes.Count}.");
    SelectFeature(planes[index - 1], append, mark);
    return Nm(planes[index - 1]);
}

// _by_name: a feature by name, one level under each feature too (a sketch sits under the feature that absorbed it).
Feature ByName(string name)
{
    var f = First();
    while (f != null)
    {
        if (Nm(f) == name)
            return f;
        var child = C("GetFirstSubFeature", () => (Feature)f.GetFirstSubFeature());
        while (child != null)
        {
            if (Nm(child) == name)
                return child;
            var current = child;
            child = C("GetNextSubFeature", () => (Feature)current.GetNextSubFeature());
        }
        f = Next(f);
    }
    throw R($"No feature called {Q(name)} is in {Title()}.");
}

List<string> TopNames()
{
    var names = new List<string>();
    var f = First();
    while (f != null)
    {
        names.Add(Nm(f));
        f = Next(f);
    }
    return names;
}

Feature MadeSince(List<string> before, string type, string what)
{
    var seen = new HashSet<string>(before);
    var made = new List<Feature>();
    var f = First();
    while (f != null)
    {
        if (!seen.Contains(Nm(f)) && Tn(f) == type)
            made.Add(f);
        f = Next(f);
    }
    if (made.Count != 1)
        throw R($"{what} added {made.Count} {type} features, so which one it is cannot be told.");
    return made[0];
}

EquationMgr Equations()
{
    var manager = C("GetEquationMgr", () => doc.GetEquationMgr());
    if (manager == null)
        throw R($"{Title()} has no equation manager.");
    return manager;
}

// _add_equation: Add2 (Add3 returned -1 on a one-configuration part), then read back with the spaces taken out.
int AddEquation(string text)
{
    var manager = Equations();
    var index = C("Add2", () => manager.Add2(-1, text, true), -1, text, true);
    if (index < 0)
        throw R($"The Equation Manager refused {text}: Add2 returned -1.");
    var read = C("Equation", () => manager.get_Equation(index), index);
    if (read.Replace(" ", "") != text.Replace(" ", ""))
        throw R($"The Equation Manager holds {Q(read)} where {Q(text)} was added.");
    return index;
}

// equations(): every equation's text and value, in order.
List<KeyValuePair<string, double>> EquationList()
{
    var manager = Equations();
    var count = C("GetCount", () => manager.GetCount());
    var list = new List<KeyValuePair<string, double>>();
    for (var i = 0; i < count; i++)
    {
        var index = i;
        var text = C("Equation", () => manager.get_Equation(index), index);
        var value = C("Value", () => manager.get_Value(index), index);
        list.Add(new KeyValuePair<string, double>(text, value));
    }
    return list;
}

// equation_values: by name, with equations.split_equation; a text that is not "name"= expression is passed over.
Dictionary<string, double> EquationValues()
{
    var values = new Dictionary<string, double>();
    foreach (var pair in EquationList())
    {
        var match = System.Text.RegularExpressions.Regex.Match(pair.Key, "^\\s*\"([^\"]+)\"\\s*=\\s*(.*)$", System.Text.RegularExpressions.RegexOptions.Singleline);
        if (match.Success)
            values[match.Groups[1].Value] = pair.Value;
    }
    return values;
}

// detect_trig_units: add sin ( 90 ), read it, delete it.
string DetectTrig()
{
    var index = AddEquation("\"Gear Generator Trig Check\"= sin ( 90 )");
    var manager = Equations();
    double value;
    try { value = C("Value", () => manager.get_Value(index), index); }
    finally { C("Delete", () => manager.Delete(index), index); }
    if (Math.Abs(value - 1.0) < 1e-9)
        return "degrees";
    if (Math.Abs(value - Math.Sin(90.0)) < 1e-9)
        return "radians";
    throw R($"sin ( 90 ) came to {Repr(value)}, which is neither degrees nor radians.");
}

// _set_millimetres: equations are in document units; set MMGS only when the part is not millimetres already.
void Millimetres()
{
    var extension = C("Extension", () => doc.Extension);
    if (C("GetUserPreferenceInteger", () => extension.GetUserPreferenceInteger(47, 0), 47, 0) == 0)
        return;
    C("SetUserPreferenceInteger", () => extension.SetUserPreferenceInteger(263, 0, 5), 263, 0, 5);
    if (C("GetUserPreferenceInteger", () => extension.GetUserPreferenceInteger(47, 0), 47, 0) != 0)
        throw R($"{title} could not be set to millimetres, so its equations would be wrong.");
}

int SketchStatus(string name)
{
    var f = ByName(name);
    var sketch = C("GetSpecificFeature2", () => (Sketch)f.GetSpecificFeature2());
    return C("GetConstrainedStatus", () => sketch.GetConstrainedStatus());
}
