"""Gear jobs sent to SolidWorks through SW-Agent (docs/PLAN-MCP.md §2).

Nothing in this package opens a COM connection or imports ``pythoncom`` or ``win32com``: SW-Agent's worker is the
only SolidWorks driver (PLAN-MCP, decisions of 2026-11-30). ``transport`` (the shim, Option A) and ``service`` (the
service pipe, Option B) carry a job to SW-Agent and bring its answer back (§2.6); ``result`` lands that answer in the
Python model (§2.4).
"""
