"""Run the gear tools' MCP server on stdio: ``python -m gear_generator.mcp`` (or ``gear-generator-mcp``).

``--tools`` prints the tool list as ``tools/list`` gives it, the ``tools.json`` an extension package carries
(SPEC/09 X4), and exits. ``--live`` adds the live SolidWorks tools (``gear_make``, ``gear_save``, ``gear_discard``,
``gear_job``), which reach SW-Agent's service pipe under the agent's grant; ``--capabilities FILE`` (or
``GEAR_GENERATOR_MCP_CAPABILITIES``) names the record of which gear forms are qualified, and without it none is.
``--installed`` routes calls by session. With ``--capabilities FILE`` it also serves the reviewed CAD tools.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Optional, Sequence

# The first line of the docstring, kept apart so the help still reads under ``python -OO`` (a one-file exe built
# optimised), where ``__doc__`` is None.
SUMMARY = "Run the gear tools' MCP server on stdio: python -m gear_generator.mcp (or gear-generator-mcp)."


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m gear_generator.mcp", description=SUMMARY)
    parser.add_argument("--tools", action="store_true", help="print the tool list as JSON and exit")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="offer the live SolidWorks tools through SW-Agent")
    mode.add_argument("--installed", action="store_true", help="serve a routed SW-Agent extension")
    parser.add_argument("--capabilities", metavar="FILE", help="qualified capabilities for --live or --installed")
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    from . import schemas, server
    if args.capabilities and not (args.live or args.installed):
        parser.error("--capabilities requires --live or --installed")
    srv = server.Server(installed=True) if args.installed else None
    if args.live or args.capabilities:
        from . import live_config, live_server
        try:
            capabilities = live_config.load(args.capabilities, installed=args.installed)
            srv = live_server.make(capabilities, installed=args.installed, catalogue_only=args.tools)
        except live_config.CapabilityError as exc:
            print(f"gear-generator mcp: {exc}", file=sys.stderr)
            return 2
    if args.tools:
        listed = srv.tools if srv is not None else schemas.TOOLS
        # UTF-8 bytes whatever the console's code page: this is the tools.json the bridge holds the live list to
        # (SPEC/09 X5.2), and under Windows' cp1252 a text write would not be UTF-8 (the × in a description).
        out = getattr(sys.stdout, "buffer", None)
        text = json.dumps({"tools": listed}, indent=2, ensure_ascii=False) + "\n"
        if out is None:
            sys.stdout.write(text)
        else:
            sys.stdout.flush()
            out.write(text.encode("utf-8"))
            out.flush()
        return 0
    return server.serve(sys.stdin.buffer, sys.stdout.buffer, srv)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
