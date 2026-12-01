"""PLAN-MCP §3 and M5's Demonstrable: the server imports no COM. SW-Agent's worker is the only SolidWorks driver.

On Linux ``pythoncom`` cannot be imported at all, so a test that only looks at ``sys.modules`` would pass whatever the
server did. These tests record every *attempt* to import a forbidden module, a ``try: import pythoncom`` included,
while every tool runs, a workbook read among them; and they read the package's own import statements. The way to
pywin32 on Windows is ``swcom`` (``swbuild`` imports it), so both are forbidden too, as are Tk and the windows.
"""

import ast
import json
import os
import subprocess
import sys

from gear_generator import swbuild
from gear_generator.workbook import model

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
PACKAGE = os.path.join(SRC, "gear_generator", "mcp")

FORBIDDEN_ROOTS = ("pythoncom", "pywintypes", "win32com", "win32api", "win32con", "tkinter", "_tkinter")
FORBIDDEN = ("gear_generator.swcom", "gear_generator.swbuild", "gear_generator.gui", "gear_generator.workbook_gui",
             "gear_generator.ui_text", "gear_generator.widgets", "gear_generator.theme", "gear_generator.preview",
             "gear_generator.printout", "gear_generator.workbook.assess", "gear_generator.workbook.motion",
             "gear_generator.workbook.update")

PROBE = r"""
import importlib.abc, json, sys
roots, names = set(json.loads(sys.argv[1])), set(json.loads(sys.argv[2]))
tried = []

class Watch(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in roots or name in names:
            tried.append(name)
        return None

sys.meta_path.insert(0, Watch())

from gear_generator.workbook import model, xlsx
from gear_generator.workbook.model import Box, Gear, GearboxSpec, Mesh, Shaft
from gear_generator.mcp import server

book = sys.argv[3]
xlsx.write_new(book, model.to_sheets(GearboxSpec(
    box=Box(name="R", process="printed"),
    shafts=(Shaft("S1", x="0", y="0", role="input", speed="100", torque="1"), Shaft("S2", x="60", y="0")),
    gears=(Gear("P", shaft="S1", teeth="20", module="1.5", face_width="10"),
           Gear("W", shaft="S2", teeth="60", module="1.5", face_width="10")),
    meshes=(Mesh("P", "W"),))))

srv = server.Server()
srv.session.local = lambda path: book
srv.handle({"jsonrpc": "2.0", "id": "init", "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
calls = [
    ("gear_describe", {"module": 1.5, "teeth": 20, "faceWidthMm": 10, "boreMm": 5}),
    ("gear_describe", {"kind": "bevel", "module": 3, "teeth": 20, "mateTeeth": 40, "faceWidthMm": 20}),
    ("gear_describe", {"side": "internal", "module": 2, "teeth": 60, "faceWidthMm": 10}),
    ("gear_solve_pair", {"centreDistanceMm": 60, "ratio": 3}),
    ("gear_solve_pair", {"mesh": "bevel", "coneDistanceMm": 50, "ratio": 2}),
    ("gear_box", {"action": "fromWorkbook", "path": "C:\\Work\\R.xlsx"}),
    ("gear_box_check", {}),
    ("gear_kinematics", {}),
    ("gear_box", {"action": "get"}),
    ("gear_make", {}),
]
answers = []
for index, (name, arguments) in enumerate(calls):
    answer = srv.handle({"jsonrpc": "2.0", "id": index, "method": "tools/call",
                         "params": {"name": name, "arguments": arguments}})
    result = answer.get("result", {}).get("structuredContent")
    answers.append(result["ok"] if result else "error")
loaded = sorted(m for m in sys.modules if m.split(".")[0] in roots or m in names)
print(json.dumps({"tried": tried, "loaded": loaded, "answers": answers}))
"""


def test_running_every_tool_tries_to_import_no_com_and_no_window(tmp_path):
    done = subprocess.run(
        [sys.executable, "-c", PROBE, json.dumps(FORBIDDEN_ROOTS), json.dumps(FORBIDDEN), str(tmp_path / "R.xlsx")],
        capture_output=True, cwd=ROOT, env={**os.environ, "PYTHONPATH": SRC}, timeout=120)
    assert done.returncode == 0, done.stderr.decode()
    found = json.loads(done.stdout)
    assert found["answers"] == [True] * 9 + ["error"], "every tool ran, and gear_make was refused"
    assert found["tried"] == [] and found["loaded"] == []


def _imports(path):
    """Every module a file imports, at any depth, resolved against the package for a relative import."""
    tree = ast.parse(open(path, encoding="utf-8").read(), path)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = ["gear_generator", "mcp"][: 2 - (node.level - 1)]
                module = ".".join(base + ([node.module] if node.module else []))
                out.extend([module] + [f"{module}.{alias.name}" for alias in node.names])
            else:
                out.append(node.module)
    return out


def test_the_package_imports_no_com_and_no_solidworks_layer():
    files = [os.path.join(PACKAGE, f) for f in sorted(os.listdir(PACKAGE)) if f.endswith(".py")]
    assert {os.path.basename(f) for f in files} >= {"__init__.py", "__main__.py", "server.py", "tools.py",
                                                    "box.py", "schemas.py", "paths.py"}
    for path in files:
        # The live tools (live*.py, run with --live) send jobs through gear_generator.jobs.service by design
        # (PLAN-MCP §2.6); the design-time modules never reach the jobs layer. Every file keeps the COM bans.
        live = os.path.basename(path).startswith("live")
        for module in _imports(path):
            assert module.split(".")[0] not in FORBIDDEN_ROOTS, (path, module)
            assert not any(module == f or module.startswith(f + ".") for f in FORBIDDEN), (path, module)
            assert live or not module.startswith("gear_generator.jobs"), (path, module)


def test_reading_a_workbook_no_longer_imports_swbuild():
    """``from_book`` compared mode names through ``swbuild.on_in``, so a workbook read imported ``swcom``; ``on_in``
    now lives in the model and ``swbuild`` imports it from there, so it is one function either way."""
    assert swbuild.on_in is model.on_in
    assert model.on_in((), "Default") and model.on_in(("2H",), "2h") and not model.on_in(("2H",), "1L")
    code = ("import sys; from gear_generator.workbook import model, xlsx; "
            "print(any(m in sys.modules for m in ('gear_generator.swbuild', 'gear_generator.swcom')))")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, cwd=ROOT,
                          env={**os.environ, "PYTHONPATH": SRC}, timeout=60)
    assert done.stdout.strip() == b"False", done.stderr.decode()
