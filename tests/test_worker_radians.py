"""Guard 1's named fault csharp-rad-rounding (probe/results/csharp/m1/CALL-LOG-2026.md), held from Linux.

The C# library converts degrees to radians in one place, ``GearSolidWorks.Rad``. On SOLIDWORKS 2026 it computed
``degrees * Math.PI / 180.0`` and sent helical's twist one unit in the last place away from swcom's ``math.radians``.
CPython's ``math.radians`` is ``degrees * (pi / 180)``, one multiplication by one rounded constant, and the library now
says the same. These tests read the C# as text (PLAN-MCP §2.7: a value both languages must agree on is checked by a
Python test that reads the C#): the conversion's expression, and the bit-exact table that
``csharp/GearGenerator.Worker.Tests/RadiansTests.cs`` runs against the real ``Rad`` on Windows."""

import math
import os
import re
import struct

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKER = os.path.join(REPO, "csharp", "GearGenerator.Worker", "GearSolidWorks.cs")
TABLE = os.path.join(REPO, "csharp", "GearGenerator.Worker.Tests", "RadiansTests.cs")
MEASURED_TWIST, PY_ANGLE, SENT_ANGLE = 13.586775433240762, 0.2371339660391303, 0.23713396603913034
NUMBER = r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?"


def _text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _bits(x):
    return struct.unpack("<q", struct.pack("<d", x))[0]


def _as_csharp(degrees):
    """The library's Rad, ``degrees * (Math.PI / 180.0)``: C# folds the constant at compile time to the double nearest
    pi / 180, as Python's ``math.pi / 180.0`` is, and x64 .NET multiplies in IEEE double."""
    return degrees * (math.pi / 180.0)


def _table():
    return [(float(d), float(r)) for d, r in
            re.findall(rf"\[InlineData\(({NUMBER}), ({NUMBER})\)\]", _text(TABLE))]


def test_rad_is_the_one_conversion_and_multiplies_by_pi_over_180():
    text = _text(WORKER)
    found = re.findall(r"static double Rad\(double degrees\) => (.+);", text)
    assert found == ["degrees * (Math.PI / 180.0)"]
    # No other degrees-to-radians formula is in the part library's code (comments aside): Rad stays the one place.
    worker = os.path.dirname(WORKER)
    for name in sorted(os.listdir(worker)):
        if name.endswith(".cs"):
            code = re.sub(r"//[^\n]*", "", _text(os.path.join(worker, name))).replace("(Math.PI / 180.0)", "", 1 if
                                                                                     name == "GearSolidWorks.cs" else 0)
            assert re.search(r"/\s*180(\.0)?\b|180(\.0)?\s*/", code) is None, name


def test_the_csharp_table_is_math_radians_bit_for_bit():
    table = _table()
    assert len(table) >= 15
    for degrees, radians in table:
        assert _bits(math.radians(degrees)) == _bits(radians), degrees
        assert _bits(_as_csharp(degrees)) == _bits(radians), degrees


def test_the_table_tells_the_two_formulas_apart_and_holds_the_measured_twist():
    table = dict(_table())
    assert table[MEASURED_TWIST] == PY_ANGLE
    assert MEASURED_TWIST * math.pi / 180.0 == SENT_ANGLE                # what the 2026 helical run sent
    assert _bits(SENT_ANGLE) - _bits(PY_ANGLE) == 1
    parted = [d for d in table if _bits(d * math.pi / 180.0) != _bits(math.radians(d))]
    assert MEASURED_TWIST in parted and len(parted) >= 5


def test_the_python_equivalent_form_agrees_with_math_radians_widely():
    """Not only on the table: across a grid of the angles plans carry and well beyond."""
    for i in range(-20000, 20001):
        degrees = i * 0.0371
        assert _bits(_as_csharp(degrees)) == _bits(math.radians(degrees)), degrees
    for degrees in (5e-324, 1e-300, 1e300, -1e300, 720.0, 1e6 / 7):
        assert _bits(_as_csharp(degrees)) == _bits(math.radians(degrees)), degrees
