"""PLAN-MCP M5: the one-file executable ``build.bat mcp`` makes, run offline against this source tree.

Skipped unless ``GEAR_GENERATOR_MCP_EXE`` names a built ``gear-generator-mcp.exe``. It runs under Windows Python, or
under WSL through interop (give the exe as a ``/mnt/c/...`` path). Nothing here reaches SolidWorks or SW-Agent: the design
tools need neither, and the one live call made, ``gear_make`` with no capabilities file, is refused as unqualified
before a transport exists, so no pipe is opened and no owner token is written.

What it holds the exe to:

* **Its catalogue is this tree's, as UTF-8 bytes.** ``--tools`` and ``--live --tools`` print exactly the bytes
  ``python -m gear_generator.mcp`` prints from this source (the ``tools.json`` an extension package carries, SPEC/09 X4),
  non-ASCII characters (×, –, …) included, whatever the console's code page.
* **Its package travels as one file.** The exe is copied alone into a ``frontend`` folder, as an extension package
  holds it (SPEC/09 X4), and run from there with a working folder holding nothing else, so it can use nothing beside it.
* **It serves MCP on stdio**, with and without ``--live``: a transcript of ``ping``, ``initialize``, ``tools/list`` and
  ``tools/call`` (a real ``gear_describe``) answers as the in-process server answers the same lines, numbers to a
  relative 1e-9 (Windows' maths differs from glibc's in the last bits).
* **Its arguments parse as the module's**: ``--help``; ``--capabilities`` without ``--live``; a capabilities file that
  is missing; a valid one.
* **It carries no COM and no Tk**: when PyInstaller can be imported, the archive is read and no pywin32, Tk or
  desktop SolidWorks module is in it.
"""

import io
import json
import math
import os
import shutil
import subprocess
import time

import pytest

from gear_generator.mcp import __main__ as entry
from gear_generator.mcp import live_config, live_server, schemas, server

EXE_VARIABLE = "GEAR_GENERATOR_MCP_EXE"
EXE = os.environ.get(EXE_VARIABLE, "")
NAME = "gear-generator-mcp.exe"
TIMEOUT = 120
REL = 1e-9

pytestmark = pytest.mark.skipif(not EXE, reason=f"{EXE_VARIABLE} names no built {NAME}")

FORBIDDEN = ("pythoncom", "pywintypes", "win32com", "win32api", "win32con", "tkinter", "_tkinter",
             "gear_generator.swcom", "gear_generator.swbuild", "gear_generator.gui", "gear_generator.workbook_gui")

SPUR = {"module": 1.5, "teeth": 20, "faceWidthMm": 10, "boreMm": 5}
RING = {"side": "internal", "module": 2, "teeth": 60, "faceWidthMm": 10}


def _request(ident, method, params=None):
    message = {"jsonrpc": "2.0", "id": ident, "method": method}
    if params is not None:
        message["params"] = params
    return message


def _call(ident, name, arguments):
    return _request(ident, "tools/call", {"name": name, "arguments": arguments})


def _transcript(*tail):
    return [_request(0, "ping"),
            _request(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                       "clientInfo": {"name": "test_mcp_exe", "version": "0"}}),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            _request(2, "tools/list"),
            *tail,
            _request(99, "ping")]


def _lines(messages):
    return b"".join(json.dumps(m).encode("utf-8") + b"\n" for m in messages)


def _answers(data):
    return [json.loads(line) for line in data.decode("utf-8").splitlines() if line.strip()]


def _in_process(messages, srv):
    out = io.BytesIO()
    assert server.serve(io.BytesIO(_lines(messages)), out, srv) == 0
    return _answers(out.getvalue())


def _close(a, b, where="$"):
    """Equal, floats to a relative REL; says where they first differ."""
    if isinstance(a, bool) or isinstance(b, bool) or not isinstance(a, (int, float)) \
            or not isinstance(b, (int, float)):
        assert type(a) is type(b), f"{where}: {a!r} against {b!r}"
    if isinstance(a, dict):
        assert list(a) == list(b), f"{where}: keys {list(a)} against {list(b)}"
        for key in a:
            _close(a[key], b[key], f"{where}.{key}")
    elif isinstance(a, list):
        assert len(a) == len(b), f"{where}: {len(a)} items against {len(b)}"
        for index, (x, y) in enumerate(zip(a, b)):
            _close(x, y, f"{where}[{index}]")
    elif isinstance(a, (int, float)) and not isinstance(a, bool):
        assert math.isclose(a, b, rel_tol=REL, abs_tol=1e-12), f"{where}: {a!r} against {b!r}"
    else:
        assert a == b, f"{where}: {a!r} against {b!r}"


def _same_answers(got, want):
    # The text block is the structuredContent's JSON (server.py): its numbers may differ in the last bits too, so it
    # is compared parsed, and the rest field by field.
    def parsed(answers):
        for answer in answers:
            content = answer.get("result", {}).get("content")
            if isinstance(content, list):
                for block in content:
                    if block.get("type") == "text":
                        try:
                            block["text"] = json.loads(block["text"])
                        except ValueError:
                            pass
        return answers
    _close(parsed(got), parsed(want))


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
    """The built exe copied alone into ``<scratch>/package/frontend``, as an extension package holds it."""
    assert os.path.isfile(EXE), f"{EXE_VARIABLE}={EXE} is not a file"
    assert os.path.basename(EXE).lower() == NAME, f"the front end is named {NAME} (SPEC/09 X4), not {os.path.basename(EXE)}"
    root = tmp_path_factory.mktemp("mcp-exe")
    frontend = root / "package" / "frontend"
    frontend.mkdir(parents=True)
    copy = frontend / NAME
    shutil.copy2(EXE, copy)
    os.chmod(copy, 0o755)
    work = root / "work"
    work.mkdir()
    return str(copy), str(work)


def _run(exe, args, stdin=b""):
    path, work = exe
    env = {k: v for k, v in os.environ.items() if k not in (live_config.ENVIRONMENT, "PYTHONPATH", "PYTHONHOME")}
    started = time.monotonic()
    done = subprocess.run([path, *args], input=stdin, capture_output=True, cwd=work, env=env, timeout=TIMEOUT)
    return done, time.monotonic() - started


def _source_tools(argv):
    """What ``python -m gear_generator.mcp`` writes for ``argv`` from this source tree, as bytes."""
    listed = live_server.make().tools if "--live" in argv else schemas.TOOLS
    return (json.dumps({"tools": listed}, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


@pytest.mark.parametrize("argv", [["--tools"], ["--live", "--tools"]], ids=["design", "live"])
def test_the_catalogue_is_this_trees_in_utf8_bytes(exe, argv):
    done, _ = _run(exe, argv)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert done.stderr == b""
    want = _source_tools(argv)
    assert any(byte > 0x7F for byte in want), "the catalogue is expected to carry non-ASCII text (×, –, …)"
    done.stdout.decode("utf-8")                                    # strict: not cp1252
    assert done.stdout == want
    names = [t["name"] for t in json.loads(want)["tools"]]
    assert all(len(t.get("description", "")) < 2048 for t in json.loads(want)["tools"])
    assert ("gear_make" in names) == ("--live" in argv)


def test_design_session_answers_as_the_source_does(exe):
    messages = _transcript(_call(3, "gear_describe", SPUR), _call(4, "gear_describe", RING),
                           _call(5, "gear_solve_pair", {"centreDistanceMm": 60, "ratio": 3}),
                           _call(6, "gear_make", {}))
    done, _ = _run(exe, [], _lines(messages))
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert done.stderr == b""
    done.stdout.decode("ascii")                                    # the server writes ASCII lines (server.py)
    got = _answers(done.stdout)
    want = _in_process(messages, server.Server())
    assert [a.get("id") for a in got] == [0, 1, 2, 3, 4, 5, 6, 99]
    described = got[3]["result"]["structuredContent"]
    assert described["ok"] is True and got[3]["result"].get("isError") is not True
    assert "error" in got[6]                                       # gear_make is not offered without --live
    _same_answers(got, want)


def test_live_session_lists_the_live_tools_and_refuses_an_unqualified_make(exe):
    messages = _transcript(_call(3, "gear_describe", SPUR), _call(4, "gear_make", {"id": "P", **SPUR}),
                           _call(5, "gear_box", {"action": "get"}))
    done, _ = _run(exe, ["--live"], _lines(messages))
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert done.stderr == b""
    got = _answers(done.stdout)
    want = _in_process(messages, live_server.make())
    names = [t["name"] for t in got[2]["result"]["tools"]]
    assert names[-4:] == ["gear_make", "gear_save", "gear_discard", "gear_job"]
    made = got[4]["result"]
    assert made.get("isError") is True
    assert made["structuredContent"]["error"]["code"] == want[4]["result"]["structuredContent"]["error"]["code"]
    assert "Nothing was sent." in made["structuredContent"]["error"]["message"]
    _same_answers(got, want)


def test_help_and_argument_refusals_parse_as_the_module_does(exe, tmp_path):
    done, _ = _run(exe, ["--help"])
    assert done.returncode == 0
    text = " ".join(done.stdout.decode("utf-8").split())         # argparse wraps the summary to the console's width
    assert text.startswith("usage:") and "--live" in text and "--capabilities" in text and entry.SUMMARY in text

    done, _ = _run(exe, ["--capabilities", "x.json"])
    assert done.returncode == 2
    assert b"--capabilities is for --live" in done.stderr

    done, _ = _run(exe, ["--no-such-flag"])
    assert done.returncode == 2
    assert b"unrecognized arguments" in done.stderr

    missing = os.path.join(exe[1], "missing-capabilities.json")
    done, _ = _run(exe, ["--live", "--capabilities", missing])
    assert done.returncode == 2
    assert done.stdout == b""
    assert done.stderr.decode("utf-8", "replace").startswith("gear-generator mcp: ")


def test_a_valid_capabilities_file_is_read(exe):
    record = {"schema": live_config.SCHEMA, "schemaVersion": live_config.SCHEMA_VERSION,
              "parts": [{"form": "spur", "flanks": ["involute"], "options": [], "revisions": ["34.0.0"],
                         "evidence": "test_mcp_exe"}]}
    path = os.path.join(exe[1], "capabilities.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(record, handle)
    loaded = live_config.load(path)                              # the source reads it: the test's file is valid
    assert [p.form for p in loaded.parts] == ["spur"]
    done, _ = _run(exe, ["--live", "--capabilities", "capabilities.json", "--tools"])
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert done.stdout == _source_tools(["--live"])


def test_the_archive_carries_no_com_no_tk_and_no_desktop_solidworks():
    readers = pytest.importorskip("PyInstaller.archive.readers")
    archive = readers.CArchiveReader(EXE)
    names = set(archive.toc)
    pyz = archive.open_embedded_archive("PYZ.pyz")
    modules = set(pyz.toc)
    assert "gear_generator.mcp.server" in modules and "gear_generator.jobs.service" in modules
    carried = sorted(m for m in modules if m in FORBIDDEN or m.split(".")[0] in FORBIDDEN)
    assert carried == []
    binaries = sorted(n for n in names if any(word in n.lower() for word in ("pywintypes", "pythoncom", "tcl", "tk")))
    assert binaries == []
