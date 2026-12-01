"""The gear tools as an MCP server (docs/PLAN-MCP.md §1, phase M5's design-time half).

``schemas`` is the tool list and the check of a call's arguments; ``tools`` the design-time tools over the app's own
maths (one gear, a pair, a box's checks, fixes and kinematics) and the session's box; ``box`` the box as JSON, as the
workbook's model and as the record beside an assembly; ``paths`` the Windows paths a tool takes; ``server`` the stdio
protocol. Run it with ``python -m gear_generator.mcp``.

With ``--live`` the server also offers the SolidWorks tools that have a route today (M5's live half): ``live_tools``
(``gear_make``, ``gear_save``, ``gear_discard``, ``gear_job``) through SW-Agent's service pipe under the agent's grant
(``gear_generator.jobs.service``), ``live_schemas`` their definitions, ``live_config`` the record of which gear forms
are qualified (none without one), ``live_state`` what each agent session built and sent, and ``live_server`` the wiring.
Only the live modules reach ``gear_generator.jobs``.

Nothing in this package opens a COM connection or imports ``pythoncom``, ``win32com``, ``swcom`` or ``swbuild``
(PLAN-MCP §3; ``tests/test_mcp_design_imports.py``): SW-Agent's worker is the only SolidWorks driver. The assembly
tools of §1.2 are not offered until the phases that build them through it.
"""
