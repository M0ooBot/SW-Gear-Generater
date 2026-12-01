r"""Join the M0 spur trial's C# pieces into one sw_run_snippet body (docs/PLAN-MCP.md §4, phase M0).

    python probe/csharp/join_spur.py                      size report only
    python probe/csharp/join_spur.py --print              the snippet on stdout
    python probe/csharp/join_spur.py --out FILE           the snippet written to FILE (never over a file)
    python probe/csharp/join_spur.py --compile --worker DIR
                                                          compile it as SW-Agent's worker does (Windows .NET 10 SDK)
    ... --variant read                                    the read-back alone, for a read-only snippet

The pieces are ``probe/csharp/spur/*.csx``: the shared ones (``00_state`` to ``70_read``), joined in name order, then
one main, ``main_build.csx`` (the ``part.build`` the trial sends with ``newDocument: "part"``) or ``main_read.csx``
(``--variant read``: the same read-back as a read-only snippet whose one target is the built part as ``doc:<title>``,
taken before and after "No. of Teeth" is changed to 40 so the two are compared with one reader). A snippet is one method body (F2: SW-Agent wraps it
in ``public static void Run(ScriptContext ctx)`` of one generated class, so it declares no types of its own), and
SW-Agent takes at most :data:`MAX_CODE_UNITS` UTF-16 code units of it (``VerifiedScriptRequest.MaxCodeLength``,
``QueryLimits.MaxCodeLength``). So the join drops every comment line, blank line and indent, checks the shape a
snippet must have (no type declarations, no ``async``/``await``, no preprocessor lines, no comment after code,
no block comment), prints the size, and refuses to emit past the limit. It never drops code: PLAN-MCP §4, "the trial
is never made to fit by dropping a check".

``--compile`` builds a small console program in a scratch folder (``--work``, default the Windows temp folder) that
loads ``SwAgent.Host.dll`` from the worker folder given (an installed or staged SW-Agent's ``app\worker``) and runs
its own ``QueryEmitter.Emit`` with ``CompileContract.Script`` and ``QueryLimits.Default``: the shape check, the limits,
the synchronous-script check and the compilation against the .NET 10 reference assemblies, that worker's
``SwAgent.Kit`` and its SolidWorks 2024 interop, exactly as the worker compiles ``sw_run_snippet`` code. It then
loads the emitted assembly and finds ``SwAgentScript.Run(ScriptContext)``. Nothing reaches SolidWorks or SW-Agent's
service. Exit: 0 compiled; 1 refused by the compiler; 2 the snippet does not fit or is not a method body; 3 the
compile could not be run.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PureWindowsPath
from typing import List, Optional, Sequence

HERE = Path(__file__).resolve().parent
PIECES = HERE / "spur"
MAX_CODE_UNITS = 65_536        # SW-Agent VerifiedScriptRequest.MaxCodeLength = QueryLimits.MaxCodeLength (64 * 1024)
JOB_PARAM = "job"              # ctx.Params.GetString("job"): jobs.transport.JOB_PARAM
PREFERENCES = ("swInputDimValOnCreate",)   # what the snippet's Kit.Prefs.With changes, for params.preferences

# Declarations a method body cannot hold, and tokens SW-Agent's script contract refuses.
# A keyword followed by a name declares a type; ``record["name"]`` or ``record = …`` (a variable) does not.
_DECLARATION = re.compile(r"^(?:(?:public|private|internal|protected|static|sealed|abstract|partial|readonly|unsafe|"
                          r"file)\s+)*(?:class|struct|interface|record|enum|namespace|delegate)\s+[A-Za-z_@]")
_REFUSED_TOKEN = re.compile(r"\b(?:async|await)\b")


class JoinError(ValueError):
    """The pieces do not make a snippet SW-Agent would take, said as a sentence."""


VARIANTS = ("build", "read")


def pieces(folder: Path = PIECES, variant: str = "build") -> List[Path]:
    """The shared pieces in name order, then ``main_<variant>.csx``."""
    if variant not in VARIANTS:
        raise JoinError(f"{variant!r} is not a variant; the variants are {', '.join(VARIANTS)}.")
    shared = sorted(p for p in folder.glob("*.csx") if not p.name.startswith("main_"))
    main = folder / f"main_{variant}.csx"
    if not shared or not main.is_file():
        raise JoinError(f"{folder} does not hold the shared pieces and main_{variant}.csx.")
    return shared + [main]


def code_outside_strings(line: str) -> str:
    """The line with every string and char literal blanked, so what is left is code: "…" with escapes, @"…" with
    doubled quotes, $"…" and $@"…" (an interpolation hole's own strings are blanked as strings too), '…'."""
    out = []
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if ch == '"' or (ch in "@$" and line[i:i + 3] in ('$@"', '@$"')) or (ch in "@$" and i + 1 < n and line[i + 1] == '"'):
            start = i
            verbatim = False
            while line[i] != '"':
                verbatim = verbatim or line[i] == "@"
                i += 1
            i += 1
            while i < n:
                if verbatim and line[i] == '"' and i + 1 < n and line[i + 1] == '"':
                    i += 2
                    continue
                if not verbatim and line[i] == "\\":
                    i += 2
                    continue
                if line[i] == '"':
                    break
                i += 1
            if i >= n:
                raise JoinError(f"A string is not closed on its line: {line.strip()!r}.")
            i += 1
            out.append(" " * (i - start))
            continue
        if ch == "'":
            end = i + 1
            while end < n and line[end] != "'":
                end += 2 if line[end] == "\\" else 1
            if end >= n:
                raise JoinError(f"A char literal is not closed on its line: {line.strip()!r}.")
            out.append(" " * (end + 1 - i))
            i = end + 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def strip_piece(text: str, name: str) -> List[str]:
    """One piece's code lines: comment lines, blank lines and indents dropped, the shape checked."""
    kept: List[str] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        where = f"{name}:{number}"
        if not line or line.startswith("//"):
            continue
        if line.startswith("#"):
            raise JoinError(f"{where} is a preprocessor line, which SW-Agent's script contract refuses.")
        code = code_outside_strings(line)
        if "//" in code:
            raise JoinError(f"{where} has a comment after code; put it on its own line, so the join can drop it.")
        if "/*" in code or "*/" in code:
            raise JoinError(f"{where} has a block comment; use // lines.")
        if _DECLARATION.match(code):
            raise JoinError(f"{where} declares a type, and a snippet is one method body (PLAN-MCP F2).")
        if _REFUSED_TOKEN.search(code):
            raise JoinError(f"{where} uses async or await; SW-Agent's scripts run synchronously.")
        kept.append(line)
    return kept


def join(folder: Path = PIECES, variant: str = "build") -> str:
    """The snippet body: every piece's code lines, in order, joined with newlines."""
    lines: List[str] = []
    for piece in pieces(folder, variant):
        lines.extend(strip_piece(piece.read_text(encoding="utf-8"), piece.name))
    body = "\n".join(lines) + "\n"
    return body


def code_units(text: str) -> int:
    """UTF-16 code units, as C#'s ``string.Length`` counts the limit."""
    return len(text.encode("utf-16-le")) // 2


def source_units(folder: Path = PIECES, variant: str = "build") -> int:
    return sum(code_units(p.read_text(encoding="utf-8")) for p in pieces(folder, variant))


def checked(folder: Path = PIECES, variant: str = "build") -> str:
    """:func:`join`, refused past :data:`MAX_CODE_UNITS`."""
    body = join(folder, variant)
    size = code_units(body)
    if size > MAX_CODE_UNITS:
        raise JoinError(f"The joined snippet is {size:,} UTF-16 code units, over SW-Agent's {MAX_CODE_UNITS:,}; it is "
                        "not emitted. PLAN-MCP §4 says what is done instead (two jobs on one document, or the "
                        "library loaded from a development folder), never a check dropped.")
    return body


# -- compiling as the worker does ---------------------------------------------------------------------------------

HARNESS_PROJECT = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net10.0</TargetFramework>
    <Nullable>disable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <SatelliteResourceLanguages>en</SatelliteResourceLanguages>
  </PropertyGroup>
</Project>
"""

# Loads the worker's own SwAgent.Host.dll and runs QueryEmitter.Emit (internal) by reflection: the compile the worker
# runs for sw_run_snippet code, nothing reimplemented. Writes one JSON object.
HARNESS_PROGRAM = r"""
using System.Reflection;
using System.Runtime.Loader;
using System.Text.Json;

var worker = args[0];
var code = File.ReadAllText(args[1]);
AssemblyLoadContext.Default.Resolving += (context, name) =>
{
    var candidate = Path.Combine(worker, name.Name + ".dll");
    return File.Exists(candidate) ? context.LoadFromAssemblyPath(candidate) : null;
};
var report = new Dictionary<string, object> { ["codeUnits"] = code.Length };
try
{
    var host = AssemblyLoadContext.Default.LoadFromAssemblyPath(Path.Combine(worker, "SwAgent.Host.dll"));
    var all = BindingFlags.Instance | BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic;
    var emitterType = host.GetType("SwAgent.Host.Query.QueryEmitter", true);
    var limitsType = host.GetType("SwAgent.Host.Query.QueryLimits", true);
    var contractType = host.GetType("SwAgent.Host.Query.CompileContract", true);
    var limits = limitsType.GetProperty("Default", all).GetValue(null);
    report["maxCodeLength"] = limitsType.GetProperty("MaxCodeLength", all).GetValue(limits);
    var emitter = Activator.CreateInstance(emitterType, nonPublic: true);
    var emit = emitterType.GetMethod("Emit", all, new[] { typeof(string), typeof(string), limitsType, contractType, typeof(CancellationToken) });
    var started = System.Diagnostics.Stopwatch.StartNew();
    var outcome = emit.Invoke(emitter, new object[] { code, "gear-m0-spur-check", limits, Enum.Parse(contractType, "Script"), CancellationToken.None });
    report["compileMs"] = started.ElapsedMilliseconds;
    var image = (byte[])outcome.GetType().GetProperty("Image", all).GetValue(outcome);
    var error = outcome.GetType().GetProperty("Error", all).GetValue(outcome);
    if (error != null)
    {
        var problems = new List<string>();
        foreach (var problem in (System.Collections.IEnumerable)error.GetType().GetProperty("Problems", all).GetValue(error))
            problems.Add(problem.ToString());
        report["ok"] = false;
        report["error"] = error.GetType().GetProperty("Message", all).GetValue(error)?.ToString();
        report["problems"] = problems;
    }
    else
    {
        report["ok"] = true;
        report["imageBytes"] = image.Length;
        var check = new AssemblyLoadContext("gear-m0-spur-check", isCollectible: true);
        var script = check.LoadFromStream(new MemoryStream(image));
        var run = script.GetType("SwAgentScript")?.GetMethod("Run", BindingFlags.Public | BindingFlags.Static);
        report["entry"] = run == null ? null : $"{run.DeclaringType.Name}.{run.Name}({string.Join(", ", run.GetParameters().Select(p => p.ParameterType.FullName))})";
        report["references"] = script.GetReferencedAssemblies().Select(a => a.Name).OrderBy(n => n).ToList();
        check.Unload();
    }
}
catch (Exception x)
{
    report["ok"] = false;
    report["harnessError"] = x.ToString();
}
Console.WriteLine(JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
"""


def _on_wsl() -> bool:
    return os.name != "nt" and "microsoft" in os.uname().release.lower()


def _windows_path(path: Path) -> str:
    if os.name == "nt":
        return str(path)
    return subprocess.run(["wslpath", "-w", str(path)], check=True, capture_output=True, text=True).stdout.strip()


def _posix_path(text: str) -> Path:
    if os.name == "nt":
        return Path(text)
    return Path(subprocess.run(["wslpath", "-u", text], check=True, capture_output=True, text=True).stdout.strip())


def _dotnet(explicit: Optional[str]) -> str:
    if explicit:
        return explicit
    found = shutil.which("dotnet.exe" if _on_wsl() else "dotnet")
    if found:
        return found
    default = Path("/mnt/c/Program Files/dotnet/dotnet.exe") if _on_wsl() else Path(r"C:\Program Files\dotnet\dotnet.exe")
    if default.exists():
        return str(default)
    raise JoinError("No .NET SDK was found; give --dotnet.")


def _scratch(explicit: Optional[str], name: str = "gear-m0-spur-compile") -> Path:
    if explicit:
        if _on_wsl() and PureWindowsPath(explicit).drive:
            return _posix_path(explicit)
        return Path(explicit)
    if _on_wsl():
        temp = subprocess.run(["cmd.exe", "/c", "echo %TEMP%"], check=True, capture_output=True, text=True,
                              cwd="/mnt/c").stdout.strip()
        return _posix_path(temp) / name
    return Path(tempfile.gettempdir()) / name


def _worker_dir(worker: str) -> Path:
    folder = _posix_path(worker) if _on_wsl() and re.match(r"^[A-Za-z]:\\", worker) else Path(worker)
    if not (folder / "SwAgent.Host.dll").is_file():
        raise JoinError(f"{worker} holds no SwAgent.Host.dll; give an SW-Agent worker folder (app\\worker).")
    return folder


def _harness_output(done: "subprocess.CompletedProcess[str]") -> dict:
    text = done.stdout
    start = text.find("{")
    if done.returncode != 0 or start < 0:
        raise JoinError(f"The harness did not run (exit {done.returncode}):\n{done.stdout}\n{done.stderr}")
    return json.loads(text[start:])


def compile_with_worker(body: str, worker: str, *, dotnet: Optional[str] = None, work: Optional[str] = None,
                        timeout: float = 600.0) -> dict:
    """Compile ``body`` through ``worker``'s own ``QueryEmitter`` (see the module's head); the harness's report."""
    worker_dir = _worker_dir(worker)
    folder = _scratch(work)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SpurCompileCheck.csproj").write_text(HARNESS_PROJECT, encoding="utf-8")
    (folder / "Program.cs").write_text(HARNESS_PROGRAM, encoding="utf-8")
    snippet = folder / "snippet.csx"
    snippet.write_text(body, encoding="utf-8")
    command = [_dotnet(dotnet), "run", "--project", _windows_path(folder / "SpurCompileCheck.csproj"), "--",
               _windows_path(worker_dir), _windows_path(snippet)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                          cwd="/mnt/c" if _on_wsl() else None)
    return _harness_output(done)


# -- running offline against a fake SolidWorks ---------------------------------------------------------------------

FAKE_SOURCE = PIECES / "fake" / "FakeRun.cs"

# References the worker's own Kit and 2024 interop at compile time (not copied: the program loads them, and
# SwAgent.Host, from the worker folder at run time, so the snippet, Kit and the fake share one set of types).
FAKE_PROJECT = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net10.0</TargetFramework>
    <Nullable>disable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <SatelliteResourceLanguages>en</SatelliteResourceLanguages>
    <NoWarn>CS8632;CS0649</NoWarn>
  </PropertyGroup>
  <ItemGroup>
    <Reference Include="SwAgent.Kit"><HintPath>{worker}\\SwAgent.Kit.dll</HintPath><Private>false</Private></Reference>
    <Reference Include="SolidWorks.Interop.sldworks"><HintPath>{worker}\\SolidWorks.Interop.sldworks.dll</HintPath><Private>false</Private></Reference>
    <Reference Include="SolidWorks.Interop.swconst"><HintPath>{worker}\\SolidWorks.Interop.swconst.dll</HintPath><Private>false</Private></Reference>
  </ItemGroup>
</Project>
"""


def run_fake(body: str, worker: str, job: Path, *, fail_at: str = "", dotnet: Optional[str] = None,
             work: Optional[str] = None, timeout: float = 600.0) -> dict:
    """Run ``body`` on ``job`` (a part.build job's JSON) offline: SW-Agent's compile, ScriptContext, Kit runtime and
    result walker from ``worker``, against fake/FakeRun.cs's fake SolidWorks. The harness's report: what the
    snippet set as its result, whether it threw and with what, Kit's scopes as it used them, the fake's tree."""
    worker_dir = _worker_dir(worker)
    folder = _scratch(work, "gear-m0-spur-fake")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SpurFakeRun.csproj").write_text(FAKE_PROJECT.replace("{worker}", _windows_path(worker_dir)),
                                               encoding="utf-8")
    shutil.copyfile(FAKE_SOURCE, folder / "Program.cs")
    snippet = folder / "snippet.csx"
    snippet.write_text(body, encoding="utf-8")
    job_copy = folder / "job.json"
    shutil.copyfile(job, job_copy)
    out = folder / "report.json"
    if out.exists():
        out.unlink()
    command = [_dotnet(dotnet), "run", "--project", _windows_path(folder / "SpurFakeRun.csproj"), "--",
               _windows_path(worker_dir), _windows_path(snippet), _windows_path(job_copy), _windows_path(out)]
    if fail_at:
        command += ["--fail-at", fail_at]
    done = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                          cwd="/mnt/c" if _on_wsl() else None)
    if done.returncode not in (0, 1) or not out.is_file():
        raise JoinError(f"The fake run did not run (exit {done.returncode}):\n{done.stdout}\n{done.stderr}")
    return json.loads(out.read_text(encoding="utf-8-sig"))


# -- the command line ---------------------------------------------------------------------------------------------

def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="join_spur.py", description=__doc__.splitlines()[0])
    parser.add_argument("--variant", choices=VARIANTS, default="build",
                        help="build (the part.build job, default) or read (the read-back alone)")
    parser.add_argument("--print", action="store_true", help="write the snippet to stdout")
    parser.add_argument("--out", help="write the snippet to this file (refused if it exists)")
    parser.add_argument("--compile", action="store_true", help="compile it as the worker does (needs --worker)")
    parser.add_argument("--worker", default=os.environ.get("GEAR_SWAGENT_WORKER", ""),
                        help="an SW-Agent worker folder holding SwAgent.Host.dll (or GEAR_SWAGENT_WORKER)")
    parser.add_argument("--dotnet", help="the dotnet executable (default: found on PATH or in Program Files)")
    parser.add_argument("--work", help="scratch folder for the harness")
    parser.add_argument("--run-fake", metavar="JOB", help="run the build on this job's JSON against a fake SolidWorks")
    parser.add_argument("--fail-at", default="", metavar="MEMBER[#N]",
                        help="with --run-fake: make the fake fail this member (its Nth call)")
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))

    try:
        body = join(variant=args.variant)
        size = code_units(body)
        report = (f"{args.variant}: {len(pieces(variant=args.variant))} pieces, "
                  f"{source_units(variant=args.variant):,} UTF-16 units as written, {size:,} joined "
                  f"({size / MAX_CODE_UNITS:.1%} of {MAX_CODE_UNITS:,}), {body.count(chr(10)):,} lines")
        print(report, file=sys.stderr)
        body = checked(variant=args.variant)
    except JoinError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2

    if args.out:
        out = Path(args.out)
        if out.exists():
            print(f"refused: {out} already exists, and the join never writes over a file.", file=sys.stderr)
            return 2
        out.write_text(body, encoding="utf-8", newline="\n")
    if args.print:
        sys.stdout.write(body)
    if args.compile:
        if not args.worker:
            print("refused: --compile needs --worker (an SW-Agent worker folder) or GEAR_SWAGENT_WORKER.",
                  file=sys.stderr)
            return 3
        try:
            result = compile_with_worker(body, args.worker, dotnet=args.dotnet, work=args.work)
        except (JoinError, OSError, subprocess.SubprocessError) as exc:
            print(f"could not compile: {exc}", file=sys.stderr)
            return 3
        print(json.dumps(result, indent=2), file=sys.stderr if args.print else sys.stdout)
        if not result.get("ok"):
            return 1
    if args.run_fake:
        if not args.worker:
            print("refused: --run-fake needs --worker (an SW-Agent worker folder) or GEAR_SWAGENT_WORKER.",
                  file=sys.stderr)
            return 3
        try:
            result = run_fake(body, args.worker, Path(args.run_fake), fail_at=args.fail_at, dotnet=args.dotnet,
                              work=args.work)
        except (JoinError, OSError, subprocess.SubprocessError) as exc:
            print(f"could not run: {exc}", file=sys.stderr)
            return 3
        print(json.dumps(result, indent=2, ensure_ascii=False), file=sys.stderr if args.print else sys.stdout)
        return 0 if result.get("compiled") else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
