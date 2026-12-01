"""Paths a gear tool takes (PLAN-MCP §2.6): Windows paths only, until SW-Agent routes the calls.

The server runs under Windows Python before M6, so every path a tool takes or returns is a Windows path, ``C:\\…``,
and one that is not is refused with a sentence saying so. A path argument's schema says ``"format": "sw-path"``, so
once SW-Agent routes the calls (SPEC/09 X5.6) a WSL caller's ``/mnt/c/…`` reaches the server as ``C:\\…``; a returned
path is written ``{"swPath": "C:\\…"}`` for SW-Agent to turn back into the caller's style (:func:`sw_path`).

:func:`default_local` opens a Windows path from wherever the server runs: as it is on Windows; under Linux on WSL, as the drive
mounted at ``/mnt/<letter>`` (the design-time tools run there too, as the tests do). Nothing here writes a file.
"""

from __future__ import annotations

import ntpath
import os
import re
from typing import Callable, Dict

from .schemas import safe_text, shown

WINDOWS_PATH = re.compile(r"^[A-Za-z]:\\")
MAX_PATH = 260


class PathRefused(ValueError):
    """A path a tool will not take, said as a sentence."""


def windows_path(text: str, what: str, suffixes=()) -> str:
    """``text`` as a Windows path, or :class:`PathRefused` with the reason: a drive-letter path (``C:\\…``), no
    ``..``, no control character, at most 260 characters, ending in one of ``suffixes`` (case aside) when given."""
    path = str(text).strip()
    if not path:
        raise PathRefused(f"{what} is empty; it needs a Windows path, C:\\…")
    if any(ord(c) < 32 for c in path):
        raise PathRefused(f"{what} holds a control character; give the path as plain text.")
    if path.startswith("/mnt/") and len(path) > 6 and path[5].isalpha() and path[6:7] in ("/", ""):
        windows = path[5].upper() + ":\\" + path[7:].replace("/", "\\")
        raise PathRefused(f"{what} must be a Windows path: the server runs on Windows and opens no WSL path "
                          f"(give {windows if safe_text(windows, MAX_PATH) else 'it from its drive letter, C:'}).")
    if not WINDOWS_PATH.match(path):
        raise PathRefused(f"{what} must be a Windows path on a drive, C:\\… (got {shown(path, MAX_PATH)}).")
    if ".." in path.replace("/", "\\").split("\\"):
        raise PathRefused(f"{what} may not step up a folder with '..'; give the full path.")
    if len(path) > MAX_PATH:
        raise PathRefused(f"{what} is {len(path)} characters long; a Windows path is at most {MAX_PATH}.")
    if suffixes and not path.lower().endswith(tuple(s.lower() for s in suffixes)):
        raise PathRefused(f"{what} must name a {' or '.join(suffixes)} file "
                          f"(got {shown(ntpath.basename(path), MAX_PATH)}).")
    return path


def wsl_local(path: str) -> str:
    """A Windows path as Linux on WSL sees it: ``C:\\Work\\R.xlsx`` -> ``/mnt/c/Work/R.xlsx``."""
    return f"/mnt/{path[0].lower()}/" + path[3:].replace("\\", "/")


def default_local() -> Callable[[str], str]:
    """How this process opens a Windows path: as it is on Windows, through ``/mnt/<drive>`` elsewhere."""
    return (lambda path: path) if os.name == "nt" else wsl_local


def sw_path(path: str) -> Dict[str, str]:
    """A returned path in SW-Agent's marker (SPEC/09 X5.6), rendered in the caller's style once SW-Agent routes it."""
    return {"swPath": path}
