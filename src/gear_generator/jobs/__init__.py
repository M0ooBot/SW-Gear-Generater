"""Gear jobs sent to SolidWorks through SW-Agent (docs/PLAN-MCP.md §2).

Nothing in this package opens a COM connection or imports ``pythoncom`` or ``win32com``: SW-Agent's worker is the
only SolidWorks driver (PLAN-MCP, decisions of 2026-11-30). ``transport`` carries a job to SW-Agent and brings its
result back (§2.6).
"""
