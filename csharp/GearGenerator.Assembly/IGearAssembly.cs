using GearGenerator.Jobs;

namespace GearGenerator.Assembly;

/// <summary>
/// The slice of <c>swbuild.SolidWorks</c> (src/gear_generator/swbuild.py:57-168) and of <c>swcom.Session</c> an
/// assembly job uses, plus SW-Agent's two scopes. Each member is the Python member its summary names, with the same
/// arguments and units: lengths in millimetres, angles in degrees. The implementation converts at the one place it
/// calls SolidWorks.
/// <para>
/// Errors are as <see cref="IGearSolidWorks"/>'s: a refusal by SolidWorks, or a COM call that failed, is a
/// <see cref="SolidWorksRefusalException"/> whose message is a whole sentence; <see cref="MateRefusedException"/> is
/// <c>swcom.MateRefused</c>; a cancelled job is <see cref="OperationCanceledException"/> before a call (never inside
/// a <see cref="HoldCancellation"/> scope); any other exception is a fault in the implementation.
/// </para>
/// <para>
/// What the implementation never does (PLAN-MCP §4): attach, launch, open by path, save or close a document. The
/// assembly is the one SW-Agent's gate made (assembly creation) or bound (a live assembly edit, a read); a component's
/// part is one the gate opened from the job's declared inputs.
/// </para>
/// </summary>
public interface IGearAssembly
{
    /// <summary><c>Session.revision</c>: SolidWorks' <c>RevisionNumber</c>.</summary>
    string Revision { get; }

    /// <summary><c>begin_build</c>: an empty handle registry.</summary>
    void BeginJob();

    /// <summary><c>end_build</c>: release every object the job holds. Always called when <see cref="BeginJob"/> was.</summary>
    void EndJob();

    /// <summary>The job's assembly (<c>ctx.Document</c>, or for a read the open document SW-Agent named as its
    /// target), adopted without opening or activating anything: refused when there is none or it is not an assembly.
    /// <paramref name="created"/>: the gate made it for this job (<c>new_assembly</c>'s nearest), and it is set to
    /// millimetres as <c>Session._new_document</c> sets every new document (equations are in document units).</summary>
    DocumentInfo UseAssembly(bool created);

    /// <summary>The active configuration of the adopted assembly, read without changing it.</summary>
    string? ReadActiveConfiguration() => null;

    /// <summary>The ops run inside SW-Agent's batch for the job's document (<c>Kit.Batch(document)</c>: rebuilds held
    /// off, one rebuild at the scope's end; Python: <c>set_rebuild_suppressed</c>). A failure at the scope's end is a
    /// <see cref="SolidWorksRefusalException"/>.</summary>
    void WithBatch(Action ops);

    /// <summary>A component an earlier change made, found again by its <c>Name2</c>
    /// (<c>findings.COMPONENT_FIND_ROUTE</c>) and held to the file it took, kept under <paramref name="handle"/>.</summary>
    void BindComponent(string handle, ComponentBinding component);

    /// <summary>Resolve and remeasure the external faces against the attach plan before any edit.</summary>
    void BindAttachment(AttachmentSpec attachment) =>
        throw new SolidWorksRefusalException("This assembly worker cannot bind external faces for an attachment.");

    /// <summary><c>add_component(handle, path, at)</c>: the <c>Name2</c> it kept, after checking the file it took.</summary>
    string AddComponent(string handle, string path, Vec3 at);

    /// <summary><c>fix_component(handle)</c>, read back.</summary>
    void FixComponent(string handle);

    /// <summary><c>unfix_component(handle)</c>, read back.</summary>
    void UnfixComponent(string handle);

    /// <summary><c>place_component(handle, rotation, at, kind="train")</c>: the frame put, the assembly rebuilt by
    /// <c>findings.MATED_ASSEMBLY_REBUILD_ROUTE</c>, the frame read back to 1e-6.</summary>
    void PlaceComponent(string handle, IReadOnlyList<double> rotation, Vec3 at);

    /// <summary><c>add_mate(handle, kind, a, b, value, name, ratio, flip)</c>: the name the mate kept and the name of
    /// its one driving dimension (<c>""</c> for a mate with none). Each mate's AddMate5 status is kept by name
    /// (<see cref="MateStatus"/>).</summary>
    KeptWithDimension AddMate(string handle, string kind, MateRef a, MateRef b, double value, string name,
                              double ratioA, double ratioB, bool flip);

    /// <summary><c>mate_status(name)</c>: AddMate5's status when this job made the mate, else null.</summary>
    int? MateStatus(string name);

    /// <summary><c>gear_mate_sense</c>'s reads, unjudged: the definition's <c>Reverse</c> as SolidWorks gave it, and
    /// each mate entity's direction and point (assembly space; points in mm), in entity order.</summary>
    GearMateReading ReadGearMate(string handle);

    /// <summary><c>remake_gear_mate(handle, a, b, ratio, flip)</c>: the kept gear mate deleted and made again with
    /// <paramref name="flip"/>, under its kept name.</summary>
    void RemakeGearMate(string handle, MateRef a, MateRef b, double ratioA, double ratioB, bool flip);

    /// <summary><c>delete_mate(handle)</c> for a mate this job made (<c>findings.MATE_DELETE_ROUTE</c>), read back.</summary>
    void DeleteMate(string handle);

    /// <summary>Whether a mate made by this job is kept under <paramref name="handle"/>: true from the moment SolidWorks
    /// made it and it was identified, even when naming it afterwards failed. Throws when a write may have made the
    /// mate but its identity could not be established.</summary>
    bool KeepsMate(string handle);

    /// <summary>
    /// Until the returned scope is disposed, no member checks the job's cancellation (the implementation otherwise
    /// throws <see cref="OperationCanceledException"/> before each SolidWorks call once the job is cancelled). Used to
    /// make a short sequence atomic (the turn test's drive is added whole or not at all) and to put back, after a
    /// cancellation, what the job added only for a while (the turn test's drive): SW-Agent's cleanup keeps any mate an
    /// equation names and deletes no equation, so nothing else would take them out. Scopes nest; disposing twice is
    /// harmless. A lost SolidWorks still fails every call.
    /// </summary>
    IDisposable HoldCancellation();

    /// <summary><c>mate_states()</c>: every mate in tree order (a folder's own entries left out).</summary>
    IReadOnlyList<MateStateReading> MateStates();

    /// <summary><c>constrained_status(handle)</c>.</summary>
    int ConstrainedStatus(string handle);

    /// <summary><c>component_frame(handle)</c>: its <c>Transform2</c>, as a frame in mm.</summary>
    Frame ComponentFrame(string handle);

    /// <summary><c>rebuild(kind="train")</c> on the assembly: whether SolidWorks says it rebuilt.</summary>
    bool Rebuild();

    /// <summary><c>add_global_variable(name, expression)</c> in the assembly's Equation Manager: its index.</summary>
    int AddGlobalVariable(string name, string expression);

    /// <summary><c>link_dimension(dimension, expression)</c> in the assembly: its index.</summary>
    int LinkDimension(string dimension, string expression);

    /// <summary>The equation at <paramref name="index"/> replaced by <paramref name="text"/>
    /// (<c>findings.EQUATION_SET_ROUTE</c>), read back.</summary>
    void SetEquation(int index, string text);

    /// <summary><c>equations()</c> of the assembly.</summary>
    IReadOnlyList<EquationRow> Equations();

    /// <summary><c>delete_equation(index)</c>.</summary>
    void DeleteEquation(int index);

    /// <summary>The body run inside SW-Agent's restoring scope for the assembly
    /// (<c>Kit.Assembly.Restoring(document)</c>, SPEC/09 X3.2): SW-Agent records every component's frame, the mates
    /// and the equations at entry, and on exit requires them back. A difference found at the exit is a
    /// <see cref="RestoringScopeException"/>; an exception from <paramref name="body"/> passes through, after the
    /// scope has been left.</summary>
    void WithRestoring(Action body);

    /// <summary><c>Kit.Assembly.ObserveMotion</c>: SW-Agent records the poses now, for a move that issued no rebuild.</summary>
    void ObserveMotion();

    /// <summary>Every top-level component of the assembly (<c>swcom.Session.components</c>, for a read).</summary>
    IReadOnlyList<ComponentReading> Components();
}

/// <summary><c>swcom.MateRefused</c>: AddMate5 would not make the mate.</summary>
public sealed class MateRefusedException : SolidWorksRefusalException
{
    public MateRefusedException()
    {
    }

    public MateRefusedException(string message) : base(message)
    {
    }

    public MateRefusedException(string message, Exception innerException) : base(message, innerException)
    {
    }
}

/// <summary>SW-Agent's restoring scope found the assembly otherwise than at its entry, or could not verify it.</summary>
public sealed class RestoringScopeException : SolidWorksRefusalException
{
    public RestoringScopeException()
    {
    }

    public RestoringScopeException(string message) : base(message)
    {
    }

    public RestoringScopeException(string message, Exception innerException) : base(message, innerException)
    {
    }
}

/// <summary>A gear mate as read, unjudged (<c>gear_mate_sense</c> before <c>sense_reading</c>): <see cref="Reverse"/>
/// as SolidWorks gave it (rule H refuses anything but a bool), each entity's direction, and each entity's point in
/// mm.</summary>
public sealed record GearMateReading(object? Reverse, IReadOnlyList<IReadOnlyList<double>> Directions,
                                     IReadOnlyList<Vec3> Points);

/// <summary><c>swcom.MateState</c>: a mate's name, <c>GetErrorCode2</c>, its warning flag and whether it is suppressed
/// in this configuration.</summary>
public sealed record MateStateReading(string Name, int Code, bool Warning, bool Suppressed);

/// <summary><c>swcom.ComponentInfo</c> and its frame: <c>Name2</c>, its file, <c>IsFixed</c>,
/// <c>GetSuppression2</c> (<see cref="Jobs.Findings.Unread"/> when it will not say), and its frame (null when it
/// will not read).</summary>
public sealed record ComponentReading(string Name, string Path, bool Fixed, int Suppression, Frame? Frame);
