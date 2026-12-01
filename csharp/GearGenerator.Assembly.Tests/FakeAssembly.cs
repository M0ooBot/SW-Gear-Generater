using System.Globalization;
using GearGenerator.Jobs;

namespace GearGenerator.Assembly.Tests;

/// <summary>
/// A fake SolidWorks assembly for <see cref="IGearAssembly"/>: components with frames, mates, an Equation Manager and
/// a gear train that turns. It plays SolidWorks' part only as far as the findings say SolidWorks behaves: a gear mate
/// made with Flip off imposes <see cref="SameWhenUnflipped"/> and Flip turns that round, and reads back through
/// <c>Reverse</c> as rule H expects (entities along the gears' own axes); a drive angle mate turns its gear about its own
/// +Z by the change in its global, times <see cref="DriveSense"/>, and every gear mated to it by its ratio. Knobs make
/// it fail the ways the tests need. Every call is logged by name.
/// <para>
/// Cancellation is played as GearAssembly plays it: every member but <see cref="BeginJob"/> and <see cref="EndJob"/>
/// throws <see cref="OperationCanceledException"/> before it acts once <see cref="Token"/> is cancelled, except inside
/// a <see cref="HoldCancellation"/> scope. <see cref="CancelAfter"/> cancels <see cref="Source"/> just after the call it
/// names has acted; <see cref="Fault"/> throws what it returns instead of acting.
/// </para>
/// </summary>
internal sealed class FakeAssembly : IGearAssembly
{
    internal sealed class Comp
    {
        public required string Name { get; init; }
        public required string Path { get; init; }
        public required Frame Frame { get; set; }
        public string? Identity { get; init; }
        public Frame Base { get; set; } = Frame.Identity;
        public bool Fixed { get; set; }
    }

    internal sealed class FakeMate
    {
        public required string Handle { get; set; }
        public required string Name { get; set; }
        public required string Kind { get; init; }
        public required MateRef A { get; init; }
        public required MateRef B { get; init; }
        public double Value { get; init; }
        public double RatioA { get; init; }
        public double RatioB { get; init; }
        public bool Flip { get; set; }
        public int Status { get; init; } = AssemblyFindings.AddMateNoError;
        public double DriveStart { get; init; }
    }

    public List<string> Calls { get; } = [];
    public Dictionary<string, Comp> Parts { get; } = new(StringComparer.Ordinal);
    public Dictionary<string, string> Handles { get; } = new(StringComparer.Ordinal);
    public List<FakeMate> Mates { get; } = [];
    public List<string> EquationTexts { get; } = [];
    public string Title { get; set; } = "Assem1";
    public Func<string> ActiveConfiguration { get; set; } = () => "Default";
    public int DocType { get; set; } = Jobs.Findings.DocAssembly;

    // -- knobs ------------------------------------------------------------------------------------------------------
    public string RevisionText { get; set; } = "34.0.0";
    public bool SameWhenUnflipped { get; set; }
    public bool FlipIgnored { get; set; }
    public int DriveSense { get; set; } = 1;
    public double RatioScale { get; set; } = 1.0;
    public Func<string, bool> RefuseMate { get; set; } = _ => false;
    public Func<string, string> KeptMateName { get; set; } = name => name;
    public Action<FakeMate>? AfterAddingMate { get; set; }
    public bool DriveMateUnidentified { get; set; }
    public bool DriveOverDefines { get; set; }
    public string? StuckAfterDrive { get; set; }
    public bool BatchEndThrows { get; set; }
    public bool AttachmentIsCurrent { get; set; }
    public int BatchDepth { get; private set; }
    public int RestoringScopes { get; private set; }

    /// <summary>SW-Agent's restoring scope, when its body threw: whether its exit found the assembly changed (SW-Agent
    /// records that and does not propagate it while unwinding).</summary>
    public bool? ScopeLeftChangesWhileUnwinding { get; private set; }

    public CancellationTokenSource Source { get; } = new();
    public CancellationToken Token => Source.Token;
    public Func<string, bool> CancelAfter { get; set; } = _ => false;
    public Func<string, Exception?> Fault { get; set; } = _ => null;
    public int Held { get; private set; }
    public int MaxHeld { get; private set; }

    /// <summary>The calls made while a hold was open.</summary>
    public List<string> HeldCalls { get; } = [];
    private int counter;

    /// <summary>One call: refused when cancelled outside a hold, faulted when <see cref="Fault"/> says, else logged; then
    /// cancelled after when <see cref="CancelAfter"/> says.</summary>
    private void Enter(string call, bool log = true)
    {
        if (Held == 0)
            Token.ThrowIfCancellationRequested();
        if (Fault(call) is { } fault)
            throw fault;
        if (log)
            Calls.Add(call);
        if (Held > 0)
            HeldCalls.Add(call);
        if (CancelAfter(call))
            Source.Cancel();
    }

    public IDisposable HoldCancellation()
    {
        Held++;
        MaxHeld = Math.Max(MaxHeld, Held);
        return new Release(this);
    }

    private sealed class Release(FakeAssembly owner) : IDisposable
    {
        private bool done;

        public void Dispose()
        {
            if (!done)
            {
                done = true;
                owner.Held--;
            }
        }
    }

    public bool KeepsMate(string handle)
    {
        if (DriveMateUnidentified && handle == TurnTestRun.DriveHandle)
            throw new SolidWorksRefusalException("The drive mate's identity could not be established.");
        return Mates.Any(m => m.Handle == handle);
    }

    public string Revision
    {
        get
        {
            Enter("RevisionNumber");
            return RevisionText;
        }
    }

    public void BeginJob() => Calls.Add("begin");

    public void EndJob() => Calls.Add("end");

    public DocumentInfo UseAssembly(bool created)
    {
        Enter(created ? "use new assembly" : "use assembly");
        return new DocumentInfo(Title, "", DocType);
    }

    public string ReadActiveConfiguration() => ActiveConfiguration();

    public void WithBatch(Action ops)
    {
        Enter("Kit.Batch");
        BatchDepth++;
        try
        {
            ops();
        }
        finally
        {
            BatchDepth--;
            Calls.Add("Kit.Batch end");
        }
        if (BatchEndThrows)
            throw new SolidWorksRefusalException("SW-Agent's batch for the assembly did not complete: a rebuild error.");
    }

    public void BindComponent(string handle, ComponentBinding component)
    {
        Enter($"find {component.Name}");
        if (!Parts.TryGetValue(component.Name, out var c))
            throw new SolidWorksRefusalException($"{component.Name} is not in {Title} any more.");
        if (!string.Equals(c.Path, component.Path, StringComparison.OrdinalIgnoreCase))
            throw new SolidWorksRefusalException($"{component.Name} is from {c.Path}, not {component.Path}.");
        if (component.Identity is not null && component.Identity != c.Identity)
            throw new SolidWorksRefusalException($"{component.Name} does not identify the recorded assembly occurrence.");
        Handles[handle] = component.Name;
    }

    public void BindAttachment(AttachmentSpec attachment)
    {
        Enter($"resolve attachment {attachment.Axis.Id}, {attachment.Face.Id}");
        if (!AttachmentIsCurrent)
            throw new SolidWorksRefusalException("The attachment faces changed.");
    }

    public Comp Add(string handle, string name, string path, Frame frame, bool fixedNow = false)
    {
        var c = new Comp { Name = name, Path = path, Frame = frame, Base = frame, Fixed = fixedNow };
        Parts[name] = c;
        Handles[handle] = name;
        return c;
    }

    public string AddComponent(string handle, string path, Vec3 at)
    {
        Enter($"AddComponent5 {path}");
        var stem = System.IO.Path.GetFileNameWithoutExtension(path.Replace('\\', '/'));
        var n = 1;
        while (Parts.ContainsKey($"{stem}-{n}"))
            n++;
        var frame = new Frame([1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0], at);
        Add(handle, $"{stem}-{n}", path, frame, fixedNow: Parts.Count == 0 && AssemblyFindings.FirstComponentFixed);
        return $"{stem}-{n}";
    }

    private Comp Of(string handle) =>
        Handles.TryGetValue(handle, out var name) && Parts.TryGetValue(name, out var c)
            ? c : throw new SolidWorksRefusalException($"No component is kept as {PyText.Repr(handle)}.");

    public void FixComponent(string handle)
    {
        Enter($"fix {handle}");
        Of(handle).Fixed = true;
    }

    public void UnfixComponent(string handle)
    {
        Enter($"unfix {handle}");
        Of(handle).Fixed = false;
    }

    public void PlaceComponent(string handle, IReadOnlyList<double> rotation, Vec3 at)
    {
        Enter($"place {handle}");
        var c = Of(handle);
        c.Frame = new Frame([.. rotation], at);
        c.Base = c.Frame;
    }

    public KeptWithDimension AddMate(string handle, string kind, MateRef a, MateRef b, double value, string name,
                                     double ratioA, double ratioB, bool flip)
    {
        Enter($"AddMate5 {kind} {a.Text} ~ {b.Text}" + (kind == "gear" ? $" flip={flip}" : ""));
        if (RefuseMate(kind))
            throw new MateRefusedException($"AddMate5 would not make a {kind} mate between {a.Text} and {b.Text}.");
        foreach (var r in new[] { a, b })
        {
            if (r.Kind is not (MateRefKind.AssemblyPlane or MateRefKind.ExternalFace))
                _ = Of(r.Handle);
        }
        counter++;
        var kept = name.Length > 0 ? KeptMateName(name) : $"Mate{counter}";
        var drive = 0.0;
        if (kind == "angle")
            drive = value;
        var made = new FakeMate
        {
            Handle = handle, Name = kept, Kind = kind, A = a, B = b, Value = value, RatioA = ratioA, RatioB = ratioB,
            Flip = flip, DriveStart = drive,
        };
        Mates.Add(made);
        AfterAddingMate?.Invoke(made);
        var dim = Jobs.Findings.ValuedMates.Contains(kind) ? "D1" : "";
        return new KeptWithDimension(kept, dim);
    }

    /// <summary>A lock mate an earlier change made (a compound gear held to its anchor).</summary>
    public void Lock(string anchor, string follower) => Mates.Add(new FakeMate
    {
        Handle = $"lock-{follower}", Name = $"{follower} locked to {anchor}", Kind = "lock",
        A = MateRef.Parse(anchor, bare: true), B = MateRef.Parse(follower, bare: true),
    });

    public int? MateStatus(string name) => Mates.FirstOrDefault(m => m.Name == name)?.Status;

    private FakeMate Kept(string handle) =>
        Mates.LastOrDefault(m => m.Handle == handle) ?? throw new SolidWorksRefusalException($"No mate is kept as {handle}.");

    /// <summary>The sense a gear mate imposes: same when unflipped XOR flipped (unless the fake ignores Flip).</summary>
    private bool Same(FakeMate m) => FlipIgnored ? SameWhenUnflipped : SameWhenUnflipped ^ m.Flip;

    public GearMateReading ReadGearMate(string handle)
    {
        Enter($"read gear mate {handle}");
        var m = Kept(handle);
        var axisA = Of(m.A.Handle).Frame.Axis;
        var axisB = Of(m.B.Handle).Frame.Axis;
        return new GearMateReading(Same(m), [[axisA.X, axisA.Y, axisA.Z], [axisB.X, axisB.Y, axisB.Z]],
                                   [Of(m.A.Handle).Frame.At, Of(m.B.Handle).Frame.At]);
    }

    public void RemakeGearMate(string handle, MateRef a, MateRef b, double ratioA, double ratioB, bool flip)
    {
        Enter($"remake {handle} flip={flip}");
        Kept(handle).Flip = flip;
    }

    public void DeleteMate(string handle)
    {
        Enter($"delete mate {handle}");
        var m = Kept(handle);
        Mates.Remove(m);
        if (m.Kind == "angle" && StuckAfterDrive is { } stuck)
        {
            var c = Of(stuck);
            c.Frame = new Frame(Mul(c.Frame.Rotation, Rz(5.0 * Math.PI / 180.0)), c.Frame.At);
        }
    }

    public IReadOnlyList<MateStateReading> MateStates()
    {
        Enter("mate states");
        return [.. Mates.Select(m => new MateStateReading(m.Name, 0, false, false))];
    }

    public int ConstrainedStatus(string handle)
    {
        Enter($"constrained {handle}");
        return Of(handle).Fixed ? AssemblyFindings.ComponentFullyDefined : AssemblyFindings.ComponentUnderDefined;
    }

    public Frame ComponentFrame(string handle)
    {
        Enter($"frame {handle}");
        return Of(handle).Frame;
    }

    /// <summary>The rebuild: every drive mate sets its gear's turn from its global; the turn runs down the gear mates.</summary>
    public bool Rebuild()
    {
        Enter("ForceRebuild3");
        var drives = Mates.Where(m => m.Kind == "angle" && m.Name.StartsWith(AssemblyFindings.TurnTestGlobal, StringComparison.Ordinal)).ToList();
        if (drives.Count == 0)
            return true;
        if (DriveOverDefines)
            return false;
        foreach (var drive in drives)
        {
            var value = GlobalValue(AssemblyFindings.TurnTestGlobal);
            var turn = (value - drive.DriveStart) * Math.PI / 180.0 * DriveSense;
            var turns = new Dictionary<string, double>(StringComparer.Ordinal) { [drive.A.Handle] = turn };
            var todo = new Queue<string>([drive.A.Handle]);
            while (todo.Count > 0)
            {
                var h = todo.Dequeue();
                foreach (var m in Mates.Where(m => m.Kind is "gear" or "lock"))
                {
                    var k = m.Kind == "lock" ? 1.0 : (Same(m) ? 1.0 : -1.0) * m.RatioA / m.RatioB * RatioScale;
                    if (m.A.Handle == h && !turns.ContainsKey(m.B.Handle))
                    {
                        turns[m.B.Handle] = turns[h] * k;
                        todo.Enqueue(m.B.Handle);
                    }
                    else if (m.B.Handle == h && !turns.ContainsKey(m.A.Handle))
                    {
                        turns[m.A.Handle] = turns[h] / k;
                        todo.Enqueue(m.A.Handle);
                    }
                }
            }
            foreach (var (h, t) in turns)
            {
                var c = Of(h);
                c.Frame = new Frame(Mul(c.Base.Rotation, Rz(t)), c.Base.At);
            }
        }
        return true;
    }

    private double GlobalValue(string name)
    {
        foreach (var text in EquationTexts)
        {
            if (PyText.SplitEquation(text) is { } s && s.Name == name)
                return double.Parse(s.Expression, CultureInfo.InvariantCulture);
        }
        throw new SolidWorksRefusalException($"No global {name}.");
    }

    public int AddGlobalVariable(string name, string expression)
    {
        Enter($"Add2 \"{name}\"= {expression}");
        EquationTexts.Add(PyText.EquationText(name, expression));
        return EquationTexts.Count - 1;
    }

    public int LinkDimension(string dimension, string expression)
    {
        Enter($"Add2 \"{dimension}\"= {expression}");
        EquationTexts.Add(PyText.EquationText(dimension, expression));
        return EquationTexts.Count - 1;
    }

    public void SetEquation(int index, string text)
    {
        Enter($"Equation[{index}] = {text}");
        EquationTexts[index] = text;
    }

    public IReadOnlyList<EquationRow> Equations()
    {
        Enter("equations", log: false);
        return [.. EquationTexts.Select(t => new EquationRow(t, 0.0))];
    }

    public void DeleteEquation(int index)
    {
        Enter($"Delete {index}");
        EquationTexts.RemoveAt(index);
    }

    /// <summary>SW-Agent's restoring scope, played: frames, mates and equations at entry must be back at exit.</summary>
    public void WithRestoring(Action body)
    {
        Enter("Kit.Assembly.Restoring");
        RestoringScopes++;
        var frames = Parts.ToDictionary(c => c.Key, c => c.Value.Frame);
        var mates = Mates.Select(m => m.Name).ToList();
        var equations = EquationTexts.ToList();
        List<string> Moved() => [.. Parts.Where(c => Off(frames[c.Key], c.Value.Frame) > 1e-9).Select(c => c.Key)];
        bool Changed() => Moved().Count != 0 || !mates.SequenceEqual(Mates.Select(m => m.Name)) || !equations.SequenceEqual(EquationTexts);
        try
        {
            body();
        }
        catch
        {
            // SW-Agent observes the exit even after a cancel or a body exception, records it, and does not propagate.
            Calls.Add("Kit.Assembly.Restoring end");
            ScopeLeftChangesWhileUnwinding = Changed();
            throw;
        }
        Calls.Add("Kit.Assembly.Restoring end");
        if (Changed())
            throw new RestoringScopeException($"The assembly restoring scope left changes ({string.Join(", ", Moved())} moved).");
    }

    public void ObserveMotion() => Enter("Kit.Assembly.ObserveMotion");

    public IReadOnlyList<ComponentReading> Components() =>
        [.. Parts.Values.Select(c => new ComponentReading(c.Name, c.Path, c.Fixed, 2, c.Frame))];

    private static double Off(Frame a, Frame b)
    {
        var off = Math.Max(Math.Abs(a.At.X - b.At.X), Math.Max(Math.Abs(a.At.Y - b.At.Y), Math.Abs(a.At.Z - b.At.Z)));
        for (var i = 0; i < 9; i++)
            off = Math.Max(off, Math.Abs(a.Rotation[i] - b.Rotation[i]));
        return off;
    }

    internal static double[] Rz(double t) => [Math.Cos(t), -Math.Sin(t), 0.0, Math.Sin(t), Math.Cos(t), 0.0, 0.0, 0.0, 1.0];

    internal static double[] Mul(IReadOnlyList<double> a, IReadOnlyList<double> b)
    {
        var r = new double[9];
        for (var i = 0; i < 3; i++)
        {
            for (var j = 0; j < 3; j++)
                r[i * 3 + j] = a[i * 3] * b[j] + a[i * 3 + 1] * b[3 + j] + a[i * 3 + 2] * b[6 + j];
        }
        return r;
    }
}
