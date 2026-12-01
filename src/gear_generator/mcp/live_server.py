"""The gear tools' server with its live SolidWorks tools: ``python -m gear_generator.mcp --live`` (PLAN-MCP M5).

A development registration, before SW-Agent launches the server as an extension (M6): the server runs under Windows
Python, opens SW-Agent's service pipe as service ``gear-generator`` when ``gear_job {action: connect}`` asks (or a
live tool first needs it), and sends each job under the grant the agent handed over with ``gear_box {grant}``.

What it offers is the design-time tools and ``gear_make``, ``gear_save``, ``gear_discard`` and ``gear_job``
(:mod:`.live_tools`). Which gear forms ``gear_make`` may build comes from the capabilities file (:mod:`.live_config`;
none without one). The assembly tools (:mod:`.live_assembly`) are listed only when that file qualifies a step of
theirs, and are otherwise refused by name. ``gear_check`` requires evidence for the read and the requested check.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from . import live_config, server, tools
from .live_tools import Live

INSTRUCTIONS = (
    "Gear tools: work out gears, solve pairs and check a gearbox design held as the session's box, and build gear "
    "parts in SolidWorks through SW-Agent. Millimetres and degrees, units in field names. The server makes no design "
    "decision and applies no fix. Building needs SW-Agent's grant: gear_job {action: connect}, then sw_grant_service "
    "{service: \"gear-generator\", effects: \"modifies-models\"}, then gear_box {action: grant}. gear_make builds only "
    "the gear forms its capabilities file says are qualified; gear_save and gear_discard wait on the user's answer in "
    "SW-Agent's tray and come back pending until then: poll with gear_job. Assemblies (gear_place, gear_mesh, "
    "gear_attach …) are not offered yet.")
ASSEMBLY_INSTRUCTIONS = (
    " Assembly tools ({tools}) send only the steps the capabilities file says are qualified, and refuse any other "
    "by name. Session A: gear_assembly {{action: new, shafts}}, gear_save {{gears: [\"layout\"]}}, gear_make and "
    "gear_save each gear, gear_place each (the first makes the assembly), gear_mesh.")


def instructions_for(live: Live) -> str:
    if not live.assembly_offered:
        return INSTRUCTIONS
    return INSTRUCTIONS.rsplit(" Assemblies (", 1)[0] + ASSEMBLY_INSTRUCTIONS.format(
        tools=", ".join(live.assembly_offered)) + (
            " For face attachment, use gear_assembly {action: use, assembly}, then gear_selection and gear_attach."
            if "gear_attach" in live.assembly_offered else "")


def make(capabilities: Optional[live_config.Capabilities] = None,
         transport_factory: Optional[Callable[[live_config.Capabilities], Any]] = None,
         session: Optional[tools.Session] = None) -> server.Server:
    """A server with the live tools registered. ``capabilities`` defaults to :data:`live_config.DEFAULT` (nothing
    qualified); ``transport_factory`` to the production ``ServiceTransport`` (tests pass a fake bridge's)."""
    live = Live(capabilities or live_config.DEFAULT, transport_factory)
    return server.Server(session=session, live=live, instructions=instructions_for(live))
