// The wire of the assembly.locators read (docs/PLAN-MCP.md §1.2 gear_selection, §2.3 locators; phase M3): the
// constants both sides hold. src/gear_generator/jobs/locators.py reads this file as text in its tests
// (tests/test_jobs_locator_read.py), so a constant changed here and not there fails a test.

namespace GearGenerator.Locators;

/// <summary>The job's and the result's fixed words and limits.</summary>
public static class LocatorWire
{
    /// <summary>The manifest entry name (SPEC/09 X2) and the job's <c>job</c> field.</summary>
    public const string Entry = "assembly.locators";

    /// <summary>The library a job names (<c>library.name</c>) and the version this assembly serves.</summary>
    public const string LibraryName = "gear-generator";
    public const string LibraryVersion = "0.4.0";

    public const int Schema = 1;

    /// <summary>Read what the user has selected in the target assembly.</summary>
    public const string ReadSelection = "selection";

    /// <summary>Find again, by their references, faces and edges an earlier read returned.</summary>
    public const string ReadReferences = "references";

    // What an item is (its "kind", and a reference's): a face of a component's part, or an edge of one. An edge is
    // measured only when its curve is a circle (ICurve.IsCircle), the "circle" of PLAN-MCP §1.2 gear_selection.
    public const string KindFace = "face";
    public const string KindEdge = "edge";

    /// <summary>
    /// At most this many selected items are read, and at most this many references resolved, in one job. A face pick
    /// carries two persistent tokens and two face records (about 2 KB), an edge pick two edge records and its two
    /// adjacent faces' (about 3 KB), so 16 come near or past SW-Agent's 20,000-character inline cap; past it the
    /// bridge writes the whole result to its results file (ToolDispatcher), which the transport reads.
    /// </summary>
    public const int MaxPicks = 16;
    public const int MaxReferences = 16;

    /// <summary>SW-Agent's published component and mate identity (AssemblyObjectReference.Encode at 690c698).</summary>
    public const string IdentityPrefix = "assembly-object:";

    /// <summary>
    /// The form SW-Agent keeps internally for a component's face, edge or vertex (AgentAssemblySnapshot.
    /// PortableReference: "topology" is Face2, Edge or Vertex, one prefix for all three): the entity's own part's
    /// GetPersistReference3, canonical base64. The text does not say which kind it names; the job's reference does.
    /// </summary>
    public const string EntityPrefix = "component-entity:";

    /// <summary>"document:" and a GUID's 32 hex digits (AgentWriteArguments.DocumentRef, AgentDocuments).</summary>
    public const string DocumentRefPrefix = "document:";

    /// <summary>AssemblyObjectReference.Decode refuses a longer text.</summary>
    public const int MaxIdentityLength = 8192;

    /// <summary>
    /// W9d's walk caps (swbuild.CARRY_WALK_CANDIDATES, CARRY_WALK_SECONDS): part faces or edges carried into the
    /// assembly by GetCorresponding, and seconds walked (the prefilter's reads included), per pick. Past either the
    /// pick is refused, never guessed.
    /// </summary>
    public const int WalkCandidates = 200;
    public const double WalkSeconds = 20.0;

    /// <summary>
    /// W9d's prefilter, relative (swcom._WALK_RELATIVE): a face's area, a circular edge's radius (CircleParams[6]).
    /// IsSame decides; the filter only narrows.
    /// </summary>
    public const double WalkRelative = 1e-6;

    /// <summary>A locator's id as a mate names it, ext:&lt;id&gt; (locators.LOCATOR_ID).</summary>
    public const int MaxIdLength = 64;

    /// <summary>
    /// SW-Agent keeps a failure's structured result inline up to ResultJson.CapCharacters - 4000 bytes; a margin is
    /// left under that, as GearGenerator.Worker leaves it.
    /// </summary>
    public const int FailureResultBytes = 15_000;

    // How each pick's face was tied to its part (the result's "route").
    /// <summary>The part's IModelDocExtension.GetCorrespondingEntity2 of the assembly face (SDK PortableReference's
    /// first step; W9d measured it giving nothing for a mate's entity on 2026 and 2024).</summary>
    public const string RouteCorresponding = "r1";

    /// <summary>W9d route r3 (findings.PERSIST_REFERENCE_ROUTE_FOR_FACES and _FOR_EDGES, on 2026 and 2024): each face
    /// (or edge) of the part carried into the assembly by IComponent2.GetCorresponding, the one ISldWorks.IsSame as the
    /// selected one.</summary>
    public const string RouteWalk = "r3";

    /// <summary>A references read: the assembly's GetObjectByPersistReference3 for the component (a Component2, or a
    /// Feature whose GetSpecificFeature2 is one, as AgentAssemblySnapshot.ResolveOccurrenceReference takes it), then
    /// the part's for the face (W9d select_by_reference, no Select4).</summary>
    public const string RouteResolve = "resolve";

    // How a returned identity or entity token relates to the one read freshly (references read).
    public const string MatchExact = "exact";
    public const string MatchSamePersistentId = "same-persistent-id";

    // Why an item was refused (a refused item's "status"). Python (locator_read.recheck_locator) tells apart what
    // SolidWorks itself says is not there from what only could not be read, so these words are the wire.
    /// <summary>A face reference that resolves Ok in its part to something that is not a face.</summary>
    public const string StatusNotAFace = "not-a-face";

    /// <summary>An edge reference that resolves Ok in its part to something that is not an edge.</summary>
    public const string StatusNotAnEdge = "not-an-edge";

    /// <summary>
    /// A selected item this read does not take: not a face or an edge (a vertex, a plane, an axis, a sketch, …), or an
    /// edge whose curve is not a circle (a line, an ellipse, a spline, …). The sentence names which.
    /// </summary>
    public const string StatusUnsupported = "unsupported";

    /// <summary>The selection said "face" or "edge" and SolidWorks did not hand it, or its curve, over.</summary>
    public const string StatusUnreadable = "unreadable";

    /// <summary>A selected face or edge of the assembly's own geometry, or a component identity that resolves to no component.</summary>
    public const string StatusNotAComponent = "not-a-component";

    /// <summary>The component cannot stand for its part's faces (suppressed, lightweight, virtual, frameless).</summary>
    public const string StatusComponent = "component";

    /// <summary>A rule of this read refused the item (its part, its walk, its reference), said in the sentence.</summary>
    public const string StatusRefused = "refused";

    /// <summary>
    /// SolidWorks failed a call on this item (a COM error that is not a lost, faulted or busy SolidWorks, or an
    /// object of an unexpected kind). The other items are still read; a lost SolidWorks fails the read instead.
    /// </summary>
    public const string StatusFailed = "failed";

    /// <summary>The face or edge resolved in its part but GetCorresponding carried it into nothing of its kind in the assembly.</summary>
    public const string StatusNotCarried = "not-carried";

    /// <summary>The token resolved Ok to an object IsSamePersistentID says is another one.</summary>
    public const string StatusMismatch = "mismatch";

    // GetObjectByPersistReference3's own answers (swPersistReferencedObjectStates_e, its member name after
    // "swPersistReferencedObject_", lower-case). Another value comes as "status <n>".
    public const string StatusDeleted = "deleted";
    public const string StatusSuppressed = "suppressed";
    public const string StatusInvalid = "invalid";

    /// <summary>
    /// What the result's documentBinding says: the documentRef was given by the caller (from sw_describe_document)
    /// and echoed; an extension cannot reach SW-Agent's worker-local document registry (AgentDocuments is internal to
    /// SwAgent.Host), so the worker did not check it names the read's target. Python holds it to the target's path
    /// and title instead.
    /// </summary>
    public const string BindingCaller = "caller";
}
