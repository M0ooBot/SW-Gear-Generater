namespace GearGenerator.Jobs;

/// <summary>
/// The slice of <c>swbuild.SolidWorks</c> (src/gear_generator/swbuild.py:57-168) that a part job uses: a
/// <c>part.build</c> (<see cref="PartBuild"/>, the port of <c>swbuild.build</c>, <c>_run</c>, the part runners and
/// <c>_verify</c>) and a <c>part.read</c> (<see cref="PartRead"/>). Each member is the Python protocol member named in
/// its summary, with the same arguments in the same order and the same units: lengths in millimetres, angles in
/// degrees, points in the sketch's own coordinates. The implementation converts to metres and radians at the one
/// place it calls SolidWorks, as <c>swcom.Session</c> does.
/// <para>
/// Errors. Every refusal by SolidWorks, and every COM call that fails, is a
/// <see cref="SolidWorksRefusalException"/> whose message is a full sentence naming the feature or entity and what
/// SolidWorks said (Python: <c>swcom.SolidWorksError</c>, <c>ComError</c> included). The interpreter stops the build
/// at that step and reports the sentence. Any other exception is a fault in the implementation and is reported as
/// "it stopped on an unexpected &lt;Type&gt;" (<c>swbuild._said</c>). <see cref="OperationCanceledException"/> is
/// never caught by the interpreter.
/// </para>
/// <para>
/// Handles. A <c>handle</c> is the plan's own id (<c>"R"</c>, <c>"blank"</c>); an entity reference is
/// <c>"R"</c>, <c>"R.start"</c>, <c>"R.end"</c>, <c>"R.centre"</c> or <c>"origin"</c>, as in <c>gears/base.py</c>.
/// The implementation keeps every object it made in a registry keyed by those ids between
/// <see cref="BeginBuild"/> and <see cref="EndBuild"/> and releases them at <see cref="EndBuild"/>
/// (<c>Session.begin_build</c> / <c>end_build</c>'s <c>_handles</c>).
/// </para>
/// <para>
/// What the implementation never does (PLAN-MCP §4): attach, launch, open by path, save or close a document. A part
/// job's document is the one SW-Agent's gate made (<see cref="NewPart"/>) or bound as the read's target
/// (<see cref="UseDocument"/>).
/// </para>
/// </summary>
public interface IGearSolidWorks
{
    // -- the session ----------------------------------------------------------------------------------------------

    /// <summary><c>Session.revision</c>: SolidWorks' <c>RevisionNumber</c> as it gives it, e.g. <c>"34.0.0"</c>. Read
    /// once by the interpreter, before anything is made, for the minimum-version gate (<c>swbuild._gate</c>).</summary>
    string Revision { get; }

    /// <summary><c>begin_build</c>: an empty handle registry. Called once, before <see cref="NewPart"/> or
    /// <see cref="UseDocument"/>. Unlike Python it does NOT touch the dimension dialog preference: that is
    /// <see cref="WithDimensionDialogOff"/>'s scope (PLAN-MCP §2.2, F3: SW-Agent's journaled toggle, never a raw
    /// one).</summary>
    void BeginBuild();

    /// <summary><c>end_build</c>: release every object in the registry and clear it. Always called, in a
    /// <c>finally</c>, when <see cref="BeginBuild"/> was.</summary>
    void EndBuild();

    // -- the document -------------------------------------------------------------------------------------------

    /// <summary><c>new_part(template)</c>. Through SW-Agent the gate has already made the part: this adopts it
    /// (<c>ctx.Document</c>) as the build's document, checks it is a part, sets millimetres as
    /// <c>Session.new_part</c> does, and describes it. It never creates a document. <paramref name="template"/> is
    /// always <c>""</c>: the job reader refuses any other (PLAN-MCP §8, decision 13).</summary>
    DocumentInfo NewPart(string template);

    /// <summary>The read job's document: the one SW-Agent bound as the job's target (<c>ctx.Document</c>), made the
    /// build's document without opening or activating anything, and described (Python's nearest is
    /// <c>use_document</c>). A refusal when no document was bound.</summary>
    DocumentInfo UseDocument();

    /// <summary><c>set_rebuild_suppressed</c>: <c>true</c> holds rebuilds off for the batch of ops, <c>false</c> lets
    /// them go again. Through SW-Agent: <c>Kit.Batch(document)</c> and its disposal (PLAN-MCP §2.2), never a raw
    /// <c>CommandInProgress</c> put. Called as a pair, the <c>false</c> in a <c>finally</c>; a refusal from the
    /// <c>false</c> (the batch's own rebuild failed) is a failure of the build.</summary>
    void SetRebuildSuppressed(bool suppressed);

    /// <summary>The ops run inside this scope with SolidWorks' dimension dialog kept away
    /// (<c>swInputDimValOnCreate</c> off), restored at its end whatever happens: SW-Agent's journaled
    /// <c>Kit.Prefs.With</c>. Python does this in <c>begin_build</c> / <c>end_build</c>; here it is a scope because
    /// Kit's is. The interpreter calls it inside <see cref="SetRebuildSuppressed"/>(true), as M0 proved the nesting.
    /// Exceptions from <paramref name="ops"/> pass through unchanged.</summary>
    void WithDimensionDialogOff(Action ops);

    /// <summary><c>rebuild(kind=None)</c> on the part: the one rebuild after the batch. Whether SolidWorks says it
    /// rebuilt without error.</summary>
    bool Rebuild();

    /// <summary><c>detect_trig_units</c>: add <c>"Gear Generator Trig Check"= sin ( 90 )</c>, read it, delete it.
    /// <see cref="Findings.Degrees"/> or <see cref="Findings.Radians"/>; a refusal for anything else.</summary>
    string DetectTrigUnits();

    // -- equations --------------------------------------------------------------------------------------------------

    /// <summary><c>add_global_variable(name, expression)</c>: the equation <c>"name"= expression</c>
    /// (<see cref="PyText.EquationText"/>). The index SolidWorks gave it.</summary>
    int AddGlobalVariable(string name, string expression);

    /// <summary><c>link_dimension(dimension, expression)</c>: <c>"D@Owner"= expression</c>, refused by SolidWorks
    /// until the dimension exists. The index SolidWorks gave it.</summary>
    int LinkDimension(string dimension, string expression);

    /// <summary><c>equations()</c>: every equation's text and value, in the Equation Manager's order.</summary>
    IReadOnlyList<EquationRow> Equations();

    /// <summary><c>equation_values()</c>: each equation's left-hand name to its value, from <see cref="Equations"/>
    /// (a text that is not <c>"name"= …</c> skipped, a later name winning). <see cref="PyText.EquationValues"/> is
    /// the shared port.</summary>
    IReadOnlyDictionary<string, double> EquationValues();

    // -- reference geometry ---------------------------------------------------------------------------------------

    /// <summary><c>insert_axis(handle, name, planes)</c>: an axis where the two planes cross, selected in that order.
    /// The name SolidWorks kept.</summary>
    string InsertAxis(string handle, string name, PlaneRef first, PlaneRef second);

    /// <summary><c>line_axis(handle, name, point, direction, length)</c>: the one-line 3D sketch
    /// <c>LineAxis.Sketch</c> and the axis on it. The name the axis kept.</summary>
    string LineAxis(string handle, string name, Vec3 point, Vec3 direction, double length);

    /// <summary><c>ref_plane(handle, name, plane, offset, flip, offset_dim)</c>. The name kept, and the name its
    /// offset dimension kept.</summary>
    KeptWithDimension RefPlane(string handle, string name, int plane, double offset, bool flip, string offsetDim);

    /// <summary><c>ref_plane_normal(handle, name, line, point)</c>. The name kept.</summary>
    string RefPlaneNormal(string handle, string name, string line, string point);

    // -- sketches -------------------------------------------------------------------------------------------------

    /// <summary><c>open_sketch(handle, plane)</c>: on the Nth reference plane in tree order, or a plane made by this
    /// plan, by its id.</summary>
    void OpenSketch(string handle, PlaneRef plane);

    /// <summary><c>close_sketch(handle, name)</c>. The name the sketch kept.</summary>
    string CloseSketch(string handle, string name);

    /// <summary><c>sketch_status(name)</c>: <c>GetConstrainedStatus</c> of the named sketch (3 fully defined, 2
    /// under, 4 over: <see cref="Findings.FullyDefined"/>).</summary>
    int SketchStatus(string name);

    /// <summary><c>sketch_circle(handle, centre, radius, construction)</c>.</summary>
    void SketchCircle(string handle, Point2 centre, double radius, bool construction);

    /// <summary><c>sketch_arc(handle, centre, start, end, direction, construction)</c>; direction +1 is CCW.</summary>
    void SketchArc(string handle, Point2 centre, Point2 start, Point2 end, int direction, bool construction);

    /// <summary><c>sketch_line(handle, start, end, construction)</c>.</summary>
    void SketchLine(string handle, Point2 start, Point2 end, bool construction);

    /// <summary><c>sketch_point(handle, at)</c>.</summary>
    void SketchPoint(string handle, Point2 at);

    /// <summary><c>sketch_equation_curve(handle, x, y, t1, t2, start, end)</c>. The implementation checks the
    /// curve's ends against <paramref name="start"/> and <paramref name="end"/> (swcom.py:1781-1787) and refuses on a
    /// mismatch.</summary>
    void SketchEquationCurve(string handle, string x, string y, string t1, string t2, Point2 start, Point2 end);

    /// <summary><c>add_relation(kind, refs)</c>, refs in selection order. A note when there was nothing to add
    /// (<c>"already one point"</c>), else <c>""</c>.</summary>
    string AddRelation(string kind, IReadOnlyList<string> refs);

    /// <summary><c>dimension(name, refs, at)</c>: a driving dimension placed at <paramref name="at"/>, named. The
    /// name it kept. (The op's <c>value</c> and <c>unit</c> are not passed, as in Python: the geometry drawn already
    /// has the value.)</summary>
    string Dimension(string name, IReadOnlyList<string> refs, Point2 at);

    // -- features -----------------------------------------------------------------------------------------------

    /// <summary><c>extrude(handle, sketch, name, depth, depth_dim)</c>. The name kept and its depth dimension's.</summary>
    KeptWithDimension Extrude(string handle, string sketch, string name, double depth, string depthDim);

    /// <summary><c>cut_extrude(handle, sketch, name)</c>, through all. The name kept.</summary>
    string CutExtrude(string handle, string sketch, string name);

    /// <summary><c>circular_pattern(handle, name, axis, feature, count, count_dim)</c>. The name kept and its
    /// count dimension's.</summary>
    KeptWithDimension CircularPattern(string handle, string name, string axis, string feature, int count,
                                      string countDim);

    /// <summary><c>sweep_cut(handle, profile, path, name, twist, reverse, twist_dim)</c>; twist in degrees. The name
    /// kept and its twist dimension's.</summary>
    KeptWithDimension SweepCut(string handle, string profile, string path, string name, double twist, bool reverse,
                               string twistDim);

    /// <summary><c>mirror_body(handle, name, plane)</c>. The name kept.</summary>
    string MirrorBody(string handle, string name, string plane);

    /// <summary><c>revolve(handle, sketch, name, axis)</c>. The name kept.</summary>
    string Revolve(string handle, string sketch, string name, string axis);

    /// <summary><c>loft_cut(handle, name, profiles)</c>. The name kept.</summary>
    string LoftCut(string handle, string name, IReadOnlyList<string> profiles);

    /// <summary><c>set_custom_property(name, value)</c>.</summary>
    void SetCustomProperty(string name, string value);

    // -- the read-back (part.build after its rebuild, and part.read) -----------------------------------------------

    /// <summary><c>features()</c> (<c>Session._walk</c>): every feature, each followed by its sub-features stepped
    /// with <c>GetNextSubFeature</c>, to depth 4. Name and <c>GetTypeName2</c> (<c>"?"</c> when it will not say).</summary>
    IReadOnlyList<FeatureInfo> Features();

    /// <summary><c>feature_states()</c>: each top-level feature in tree order with <c>GetErrorCode2</c> and its
    /// warning flag (<see cref="Findings.Unread"/>, warning true, for a code that would not read).</summary>
    IReadOnlyList<FeatureState> FeatureStates();

    /// <summary><c>solid_body_count()</c>: <c>GetBodies2(swSolidBody, true)</c>'s length.</summary>
    int SolidBodyCount();

    /// <summary><c>volume_mm3()</c>: the mass properties' volume, in mm³.</summary>
    double VolumeMm3();

    /// <summary><c>IModelDocExtension.NeedsRebuild2</c> (M0's <c>rebuildStatus</c>; no swcom member): 0 when nothing
    /// waits for a rebuild.</summary>
    int NeedsRebuild();

    /// <summary><c>has_unsaved_changes()</c>: <c>GetSaveFlag</c>.</summary>
    bool HasUnsavedChanges();
}

/// <summary>A point in a sketch's own coordinates, mm (<c>base.Point2</c>).</summary>
public readonly record struct Point2(double X, double Y);

/// <summary>A point or a direction in model or assembly space, mm (<c>base.Point3</c>, <c>swcom.Vec3</c>).</summary>
public readonly record struct Vec3(double X, double Y, double Z);

/// <summary><c>base.PlaneRef</c>: the Nth reference plane in tree order (<see cref="Index"/>), or the id of a
/// <c>RefPlane</c> made earlier in the plan (<see cref="Id"/>). Exactly one is set.</summary>
public readonly record struct PlaneRef
{
    private PlaneRef(int? index, string? id)
    {
        Index = index;
        Id = id;
    }

    public int? Index { get; }
    public string? Id { get; }
    public bool IsIndex => Index.HasValue;

    public static PlaneRef Nth(int index) => new(index, null);
    public static PlaneRef Named(string id) => new(null, id ?? throw new ArgumentNullException(nameof(id)));

    /// <summary>As Python's <c>str()</c> of the value: <c>2</c> or <c>Plane1</c>.</summary>
    public override string ToString() =>
        Index.HasValue ? Index.Value.ToString(System.Globalization.CultureInfo.InvariantCulture) : Id ?? "";
}

/// <summary><c>swcom.DocInfo</c>: a document's title, path (<c>""</c> until saved) and <c>GetType</c>
/// (<see cref="Findings.DocPart"/> for a part).</summary>
public sealed record DocumentInfo(string Title, string Path, int DocType);

/// <summary>One row of the Equation Manager: its text and value.</summary>
public sealed record EquationRow(string Text, double Value);

/// <summary>A feature's name and <c>GetTypeName2</c> (<c>swcom.FeatureInfo</c>).</summary>
public sealed record FeatureInfo(string Name, string TypeName);

/// <summary><c>swcom.FeatureState</c>: a top-level feature, its type, <c>GetErrorCode2</c> and warning flag.</summary>
public sealed record FeatureState(string Name, string TypeName, int Code, bool Warning);

/// <summary>A feature's kept name and the name its one driving dimension kept (Python's <c>(kept, dim)</c>).</summary>
public readonly record struct KeptWithDimension(string Kept, string Dimension);
