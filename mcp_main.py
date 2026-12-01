"""Entry point for the gear tools' MCP server as one file: PyInstaller's script for ``build.bat mcp`` (PLAN-MCP M5).

The same as ``python -m gear_generator.mcp`` and the ``gear-generator-mcp`` console script: every argument
(``--tools``, ``--live``, ``--capabilities FILE``, ``--installed``) goes to :func:`gear_generator.mcp.__main__.main`
unchanged, and its return is the exit code. ``main.py`` stays the desktop app's entry; nothing here imports the GUI,
``swcom`` or pywin32.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from gear_generator.mcp.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
