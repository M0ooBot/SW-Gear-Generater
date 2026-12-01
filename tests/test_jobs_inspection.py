"""M4's pure half: the inspection request, the worker's reading, and the judgements (``jobs/inspection.py``;
docs/PLAN-MCP.md §1.2 ``gear_check``, §2.2, §2.3, §2.8, phase M4).

Against fakes only: nothing here has run through SW-Agent or on SolidWorks. The rules mirrored from ``swbuild`` are
held to their originals; the references are held to the probe logs they cite.
"""

import base64
import json
import math
import os
import random
import re
import subprocess
import sys
from dataclasses import replace

import pytest

from gear_generator import findings, swbuild
from gear_generator.jobs import assembly_plan as ap
from gear_generator.jobs import inspection as ins
from gear_generator.jobs import locators as lc
from gear_generator.jobs import result as jr
from gear_generator.jobs.assembly_plan import TurnTest
from gear_generator.jobs.inspection import InspectionError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = "document:0123456789abcdef0123456789abcdef"
KEY = "gj-m4-inspect-1"


def _ident(seed, doc=DOC):
    return f"assembly-object:{doc}:component:{base64.b64encode(seed.encode('ascii')).decode('ascii')}"


def rot_z(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return (c, -s, 0.0, s, c, 0.0, 0.0, 0.0, 1.0)


def rot_x(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return (1.0, 0.0, 0.0, 0.0, c, -s, 0.0, s, c)


def matmul(a, b):
    return tuple(sum(a[i * 3 + k] * b[k * 3 + j] for k in range(3)) for i in range(3) for j in range(3))


def transform(rows, at_mm=(0.0, 0.0, 0.0)):
    """``Transform2.ArrayData``: rotation in columns, metres, scale 1 (findings.TRANSFORM_ARRAY_ORDER "columns")."""
    columns = [rows[i * 3 + j] for j in range(3) for i in range(3)]
    return columns + [v / 1000.0 for v in at_mm] + [1.0, 0.0, 0.0, 0.0]


P = ins.BoxComponent("gear1", _ident("gear-P"), "P-1", "P")
W = ins.BoxComponent("gear2", _ident("gear-W"), "W-1", "W")
LAYOUT = ins.BoxComponent("layout", _ident("layout"), "Box_Layout-1")
BOX = (LAYOUT, P, W)

# PLAN-MCP §1.4: P (20) drives W (60) 30°; W turns -10°.
SESSION_A = TurnTest("P", "gear1", "gear1:plane2", "layout:plane3", ap.TURN_TEST_GLOBAL, f"{ap.TURN_TEST_GLOBAL} P",
                     90.0, 30.0, 30.0, True, ("P", "W"), ("gear1", "gear2"), {"P": 1.0, "W": -1.0 / 3.0},
                     {"P": 30.0, "W": -10.0})
W_AT = (60.0, 0.0, 5.0)


def request(interference=None, turn=SESSION_A, components=BOX):
    return ins.inspection_request(KEY, DOC, components, interference=interference, turn=turn)


def opts():
    return [[n, v] for n, v in findings.INTERFERENCE_OPTIONS]


def check(at=ins.AT_STATIC, items=(), count=None, scope=ins.SCOPE_ASSEMBLY, selected=(), options=None,
          selected_count=None):
    return {"at": at, "scope": scope,
            "selectedCount": len(selected) if selected_count is None else selected_count,
            "selected": list(selected), "optionsSet": opts() if options is None else options,
            "count": len(items) if count is None else count,
            "items": [{"components": list(c), "volumeMm3": v} for c, v in items]}


def comp(c, found=True, visible=True, suppression=lc.FULLY_RESOLVED):
    return {"handle": c.handle, "name": c.name, "found": found, "visible": visible, "suppression": suppression}


def frames(p_step=30.0, w_step=-10.0, w_back=0.0, w_rot_step=None):
    return {"gear1": {"start": transform(rot_z(0.0)), "step": transform(rot_z(p_step)), "back": transform(rot_z(0.0))},
            "gear2": {"start": transform(rot_z(0.0), W_AT),
                      "step": transform(w_rot_step or rot_z(w_step), W_AT),
                      "back": transform(rot_z(w_back), W_AT)}}


def turn_read(**over):
    data = {"driveMade": True, "driveError": "", "startReadDeg": 90.0, "stepReadDeg": 120.0, "frames": frames(),
            "removed": {"global": True, "equation": True, "mate": True}}
    data.update(over)
    return data


def reading(checks=(), components=BOX, selection=None, turn=None, **over):
    data = {"schema": 1, "components": [comp(c) for c in components],
            "selection": {"before": 0, "clearedForCheck": True, "restored": True, "after": 0}
            if selection is None else selection,
            "interference": list(checks), "turn": turn}
    data.update(over)
    return ins.reading_from_data(data)


STATIC = ins.InterferenceRequest(ins.SCOPE_ASSEMBLY, (ins.AT_STATIC,))
CONFIRMED = {"P-1": "P", "W-1": "W"}


# -- what the module imports --------------------------------------------------------------------------------------


def test_inspection_imports_nothing_that_talks_to_solidworks():
    """PLAN-MCP §3: judging an inspection pulls in neither swbuild nor swcom, nor pywin32."""
    code = ("import sys; from gear_generator.jobs import inspection as i; i.turn_status(30.0, 30.0, 1e-3); "
            "bad = sorted(m for m in sys.modules if m.split('.')[0] in ('pythoncom', 'win32com', 'pywintypes') "
            "or m in ('gear_generator.swcom', 'gear_generator.swbuild')); print(bad); sys.exit(1 if bad else 0)")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT,
                         env={**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")})
    assert run.returncode == 0, run.stdout + run.stderr


# -- the mirrors, held to their originals ---------------------------------------------------------------------------


def test_mirrored_constants_are_the_originals():
    assert ins.POSE_TOLERANCE == swbuild.POSE_TOLERANCE
    assert ap.TURN_TOLERANCE == swbuild.TRAIN_TOLERANCE and ap.FRAME_TOLERANCE == swbuild.POSE_TOLERANCE
    assert lc.LENGTH_TOLERANCE_MM == pytest.approx(ap.FRAME_TOLERANCE)


def test_turn_between_is_swbuilds():
    rng = random.Random(4)
    for _ in range(300):
        base = matmul(rot_x(rng.uniform(-180, 180)), rot_z(rng.uniform(-180, 180)))
        turned = matmul(base, rot_z(rng.uniform(-180, 180)))
        tilted = matmul(base, rot_x(rng.choice([1e-3, 5.0, 90.0])))
        for b in (turned, tilted, base):
            assert ins.turn_between(base, b) == swbuild.turn_between(base, b)


def test_merge_and_clash_line_are_swbuilds():
    items = [(("A-1", "B-1"), 1.0), (("B-1", "A-1"), 2.0), ((), 3.0), (("C-1",), 4.0), ((), 5.0), (("A-1", "B-1"), 6.0)]
    gear_of = {"A-1": "A"}
    ours = ins.merge(items, gear_of)
    theirs = swbuild._clashes(items, gear_of)        # noqa: SLF001 - the original the mirror is held to
    assert [(p.components, p.volume_mm3) for p in ours] == [(c.components, c.volume) for c in theirs]
    assert [p.regions for p in ours] == [3, 1, 1, 1]
    for p, c in zip(ours, theirs):
        gears = tuple(g or n for g, n in zip(p.gears, p.components))
        assert ins.clash_line(p) == swbuild._clash_line(swbuild.Clash(c.components, gears, c.volume))  # noqa: SLF001


# -- the request ------------------------------------------------------------------------------------------------------


def test_a_turn_with_moving_interference_is_one_assembly_turn_job_under_no_net_change():
    r = request(ins.InterferenceRequest(ins.SCOPE_ASSEMBLY, (ins.AT_STATIC, ins.AT_DRIVE_STEP)))
    data = json.loads(r.to_text())
    assert data["job"] == ins.JOB_TURN == "assembly.turn" and data["requestKey"] == KEY
    assert data["plan"] == {"kind": "assembly", "recipe": "", "ops": []}
    assert (data["components"], data["senses"], data["frames"], data["locators"]) == ({}, {}, {}, [])
    assert data["inspect"]["components"] == [
        {"handle": c.handle, "name": c.name, "gear": c.gear, "identity": c.identity} for c in BOX
    ]
    assert data["inspect"]["interference"] == {
        "scope": "assembly", "at": ["static", "drive-step"], "components": [], "restoreSelection": True,
        "options": [[n, v] for n, v in findings.INTERFERENCE_OPTIONS]}
    turn = data["turnTest"]
    assert turn == SESSION_A.to_data() and "turn" not in data["inspect"]
    assert (turn["gears"], turn["handles"]) == (["P", "W"], ["gear1", "gear2"])
    assert (turn["ratio"], turn["expectedDeg"]) == ({"P": 1.0, "W": -1.0 / 3.0}, {"P": 30.0, "W": -10.0})
    assert (turn["against"], turn["stepDeg"], turn["toleranceRad"]) == ("layout:plane3", 30.0, ap.TURN_TOLERANCE)
    assert r.params() == {"preserveExisting": True, "mayChange": [], "expectNoNetChange": True}


def test_interference_alone_is_an_edit_never_a_verified_read():
    """SPEC/09 experiment 6: the manager cleared the selection and set the save flag on 32.5.0 and 34.1.1."""
    assert ins.INTERFERENCE_IS_VERIFIED_READ is False
    r = request(STATIC, turn=None, components=(P, W))
    assert r.job == ins.JOB_INTERFERENCE == "assembly.edit" and r.job in jr.JOB_KINDS and ins.JOB_TURN in jr.JOB_KINDS
    assert "turnTest" not in r.to_data() and r.params()["expectNoNetChange"] is True


@pytest.mark.parametrize("kw, words", [
    (dict(interference=None, turn=None), "asks for neither"),
    (dict(interference=ins.InterferenceRequest(at=(ins.AT_DRIVE_STEP,)), turn=None), "does not turn the train"),
    (dict(interference=ins.InterferenceRequest(at=())), "each once"),
    (dict(interference=ins.InterferenceRequest(at=("static", "static"))), "each once"),
    (dict(interference=ins.InterferenceRequest(at=("halfway",))), "each once"),
    (dict(interference=ins.InterferenceRequest(scope="everything")), "not one of"),
    (dict(interference=ins.InterferenceRequest(ins.SCOPE_COMPONENTS)), "names them"),
    (dict(interference=ins.InterferenceRequest(ins.SCOPE_COMPONENTS, components=("gear1", "Cover-1"))),
     "'Cover-1', which is not a component of the box"),
    (dict(interference=ins.InterferenceRequest(ins.SCOPE_ASSEMBLY, components=("gear1",))), "selects nothing"),
    (dict(components=(LAYOUT, P)), "reads gear2"),
    (dict(components=(P, W)), "drives against layout:plane3"),
    (dict(components=(LAYOUT, P, replace(W, gear="X"))), "reads gear2 as W, and the box gives gear2 as X"),
    (dict(components=(LAYOUT, P, replace(W, name="P-1"))), "name 'P-1' is given for two"),
    (dict(components=(LAYOUT, P, replace(W, identity=_ident("x", "document:" + "f" * 32)))), "gear2:"),
    (dict(components=(LAYOUT, P, replace(W, handle=" "))), "has no handle"),
])
def test_requests_that_cannot_be_sent_are_refused(kw, words):
    args = dict(interference=STATIC, turn=SESSION_A, components=BOX)
    args.update(kw)
    with pytest.raises(InspectionError) as exc:
        ins.inspection_request(KEY, DOC, args["components"], interference=args["interference"], turn=args["turn"])
    assert words in str(exc.value)


def test_request_key_and_document_are_checked():
    with pytest.raises(InspectionError, match="requestKey"):
        ins.inspection_request("no spaces allowed", DOC, BOX, turn=SESSION_A)
    with pytest.raises(InspectionError):
        ins.inspection_request(KEY, "doc:Assem1", BOX, turn=SESSION_A)


# -- the reading --------------------------------------------------------------------------------------------------


def test_the_reading_lands_from_a_job_result():
    data = {"schema": 1, "job": "assembly.turn", "requestKey": KEY, "ok": True,
            "read": {"inspection": {"schema": 1, "components": [comp(c) for c in BOX],
                                    "selection": None, "interference": [], "turn": turn_read()}}}
    read = ins.reading_from_result(jr.parse(data, request_key=KEY, job="assembly.turn"), request(STATIC))
    assert read.turn.drive_made and read.turn.frames["gear2"]["step"][9:12] == (0.06, 0.0, 0.005)
    with pytest.raises(InspectionError, match="no inspection reading"):
        ins.reading_from_result(jr.parse({**data, "read": {}}), request(STATIC))


@pytest.mark.parametrize("over, words", [
    (dict(schema=2), "schema 2"),
    (dict(extra=1), "names extra"),
    (dict(interference=[check(count=True)]), "not a whole number"),
    (dict(interference=[check(items=[(("A-1",), -1.0)])]), "negative volume"),
    (dict(interference=[check(items=[(("A-1",), float("nan"))])]), "not a finite number"),
    (dict(interference=[check(at="halfway")]), "not one of"),
    (dict(interference=[{**check(), "selected": None}]), "not a list of names"),
    (dict(interference=[check(options=[["UseTransform", 0]])]), "pairs"),
    (dict(interference=[{k: v for k, v in check().items() if k != "count"}]), "lacks count"),
    (dict(selection={"before": 1, "clearedForCheck": True, "restored": "yes", "after": 0}), "not true or false"),
    (dict(turn=turn_read(frames={"gear1": {"start": [0.0] * 15, "step": None, "back": None}})), "not 16 numbers"),
    (dict(turn={**turn_read(), "removed": {"global": True, "mate": True}}), "lacks equation"),
])
def test_readings_are_read_strictly(over, words):
    with pytest.raises(InspectionError) as exc:
        reading(**over)
    assert words in str(exc.value)


# -- interference: counts against pairs, and the scope --------------------------------------------------------------


def test_no_interference_over_a_cleared_selection_is_clear():
    v = ins.judge_interference(request(STATIC), reading([check()]), reading([check()]).interference[0], CONFIRMED)
    assert v.usable and v.clear and v.count == 0 and v.pairs == ()
    assert v.lines() == ["ok      no interference between the gears"]
    assert v.summary() == "No interference where the assembly stands."


def test_four_regions_between_one_pair_are_counted_as_four_and_merged_as_one():
    """The wrong-Flip ring as gear_pairs_check counted it: four interferences, all between the same two gears."""
    r = request(ins.InterferenceRequest(ins.SCOPE_ASSEMBLY, (ins.AT_DRIVE_STEP,)))
    volumes = (40.0, 36.0, 35.64616983072452, 36.0)
    read = reading([check(ins.AT_DRIVE_STEP, [(("P-1", "W-1"), v) for v in volumes])])
    v = ins.judge_interference(r, read, read.interference[0], CONFIRMED)
    assert (v.count, v.regions, len(v.pairs)) == (4, 4, 1)
    assert v.pairs[0].gears == ("P", "W") and v.pairs[0].kind == "gears"
    assert v.pairs[0].volume_mm3 == pytest.approx(147.64616983072452)
    assert not v.clear and v.gear_clashes == v.pairs
    assert v.summary() == ("SolidWorks counted 4 interferences after the turn test's step (one per region of "
                           "contact), between 1 pair of components: P and W interfere, 147.646 mm³; look where they "
                           "meet.")
    assert v.lines() == ["CHECK   4 interference regions in 1 pair", "CHECK   P and W interfere, 147.646 mm³; look "
                         "where they meet"]
    ref = next(x for x in ins.REFERENCES if x.case == "ring pair, wrong Flip" and x.at == ins.AT_DRIVE_STEP)
    ok, said = ins.compare_with_reference(v, ref)
    assert ok and "Pairs are not compared" in " ".join(said) and "2026 only" in " ".join(said)
    assert said[-1] == ref.caveat and "not after §2.8's step" in said[-1]


def test_a_count_is_never_compared_with_pairs_nor_a_static_reading_with_a_moving_reference():
    read = reading([check(items=[(("P-1", "W-1"), 147.6)])])
    v = ins.judge_interference(request(STATIC), read, read.interference[0], CONFIRMED)
    moving = next(x for x in ins.REFERENCES if x.case == "ring pair, wrong Flip" and x.at == ins.AT_DRIVE_STEP)
    ok, said = ins.compare_with_reference(v, moving)
    assert not ok and "compared only with a reference made at its own position" in said[0]
    static = next(x for x in ins.REFERENCES if x.case == "ring pair, wrong Flip" and x.at == ins.AT_STATIC)
    assert static.count == 0          # as built, the wrong Flip showed no interference: only turning shows it
    assert ins.compare_with_reference(v, static)[0] is False
    with_pairs = replace(moving, at=ins.AT_STATIC, count=1, volume_mm3=147.6, pairs=2)
    ok, said = ins.compare_with_reference(v, with_pairs)
    assert not ok and "1 pair(s) against 2." in said and said[-1] == moving.caveat


@pytest.mark.parametrize("selection, selected, words", [
    ({"before": 2, "clearedForCheck": False, "restored": True, "after": 2}, (), "did not clear them"),
    ({"before": 0, "clearedForCheck": True, "restored": True, "after": 0}, ("Plane1",), "were selected just before"),
])
def test_a_whole_assembly_check_scoped_by_a_selection_is_refused(selection, selected, words):
    """SPEC/09 experiment 6: a marked plane gave zero interferences. A 'none' read so is no answer."""
    read = reading([check(selected=selected)], selection=selection)
    v = ins.judge_interference(request(STATIC), read, read.interference[0], CONFIRMED)
    assert not v.usable and not v.clear and words in " ".join(v.refused) and v.pairs == ()
    assert v.lines()[0].startswith("CHECK   interference could not be checked")


def test_a_check_that_does_not_say_what_was_selected_is_refused():
    read = ins.reading_from_data({"schema": 1, "components": [comp(c) for c in BOX], "selection": None,
                                  "interference": [check()], "turn": None})
    v = ins.judge_interference(request(STATIC), read, read.interference[0], CONFIRMED)
    assert not v.usable and "did not say what was selected" in v.refused[0]


@pytest.mark.parametrize("over, words", [
    (dict(count=3, items=[(("P-1", "W-1"), 1.0)]), "counted 3 interference(s) and listed 1"),
    (dict(options=[[n, not v if n == "IgnoreHiddenBodies" else v] for n, v in findings.INTERFERENCE_OPTIONS]),
     "IgnoreHiddenBodies"),
    (dict(scope=ins.SCOPE_COMPONENTS, selected=("P-1", "W-1")), "'components', and 'assembly' was asked"),
    (dict(at=ins.AT_DRIVE_START), "not asked for"),
])
def test_readings_that_disagree_with_what_was_asked_are_refused(over, words):
    read = reading([check(**over)])
    v = ins.judge_interference(request(STATIC), read, read.interference[0], CONFIRMED)
    assert not v.usable and words in " ".join(v.refused)


def test_a_chosen_components_check_must_have_selected_exactly_them():
    asked = ins.InterferenceRequest(ins.SCOPE_COMPONENTS, (ins.AT_STATIC,), ("gear1", "gear2"))
    good = reading([check(scope=ins.SCOPE_COMPONENTS, selected=("W-1", "P-1"))])
    assert ins.judge_interference(request(asked), good, good.interference[0], CONFIRMED).clear
    bad = reading([check(scope=ins.SCOPE_COMPONENTS, selected=("P-1",))])
    v = ins.judge_interference(request(asked), bad, bad.interference[0], CONFIRMED)
    assert "selected P-1 for a check of P-1 and W-1" in v.refused[0]


def test_without_names_confirmed_every_interference_may_be_a_gears():
    """A pair that looks like the user's alone may name a renamed gear, so it is never set aside unconfirmed."""
    read = reading([check(items=[(("Housing-1", "Cover-1"), 2.0)])])
    v = ins.judge_interference(request(STATIC), read, read.interference[0])
    assert not v.names_confirmed and not v.clear and v.gear_clashes == v.pairs
    assert "not confirmed by SW-Agent's receipt" in " ".join(v.notes)


def test_with_names_confirmed_the_users_own_clash_is_noted_and_a_gears_is_not_set_aside():
    read = reading([check(items=[(("Housing-1", "Cover-1"), 2.0)])])
    v = ins.judge_interference(request(STATIC), read, read.interference[0], CONFIRMED)
    assert v.clear and v.pairs[0].kind == "others" and "the assembly's own" in " ".join(v.notes)
    assert v.lines()[0].startswith("note    1 interference region")
    read = reading([check(items=[(("W-1", "Housing-1"), 2.0), ((), 0.5)])])
    v = ins.judge_interference(request(STATIC), read, read.interference[0], CONFIRMED)
    assert [p.kind for p in v.pairs] == ["gear and other", "unnamed"] and not v.clear
    assert v.pairs[0].gears == ("W", "") and "W and Housing-1 interfere" in v.summary()


@pytest.mark.parametrize("over, why", [
    (dict(visible=False), "is hidden"), (dict(found=False), "not found by its name"),
    (dict(suppression=1), "not fully resolved (suppression 1)"), (dict(suppression=0), "suppression 0"),
    (dict(suppression=3), "suppression 3"),
])
def test_a_gear_the_check_did_not_cover_is_never_reported_clear(over, why):
    data = {"schema": 1, "components": [comp(LAYOUT), comp(P), comp(W, **over)],
            "selection": {"before": 0, "clearedForCheck": True, "restored": True, "after": 0},
            "interference": [check()], "turn": None}
    read = ins.reading_from_data(data)
    v = ins.judge_interference(request(STATIC), read, read.interference[0], CONFIRMED)
    assert v.usable and v.unchecked == ("W",) and not v.clear and why in " ".join(v.notes)
    assert v.summary() == "No interference where the assembly stands, but W was not checked."
    assert v.lines() == ["CHECK   interference not checked for W"]


def test_every_asked_position_gets_a_verdict_in_order():
    r = request(ins.InterferenceRequest(ins.SCOPE_ASSEMBLY, (ins.AT_STATIC, ins.AT_DRIVE_START, ins.AT_DRIVE_STEP)))
    read = reading([check(ins.AT_DRIVE_STEP), check(ins.AT_STATIC), check(ins.AT_STATIC)])
    v = ins.judge_interferences(r, read, CONFIRMED)
    assert [x.at for x in v] == ["static", "static", "drive-start", "drive-step"]
    assert [x.usable for x in v] == [True, False, False, True]
    assert "twice" in v[1].refused[0] and "no check at drive-start" in v[2].refused[0]


# -- names, through the receipt -------------------------------------------------------------------------------------


def _occ(component, name=None, at_mm=(0.0, 0.0, 0.0)):
    return {"identity": component.identity if isinstance(component, ins.BoxComponent) else _ident(component),
            "name": name or (component.name if isinstance(component, ins.BoxComponent) else component),
            "path": r"C:\Work\x.SLDPRT", "configuration": "Default", "suppression": lc.RESOLVED, "fixed": False,
            "virtual": False, "transform": transform(rot_z(0.0), at_mm), "documentDirty": False}


def test_names_are_tied_to_gears_only_through_the_receipts_identities():
    r = request(STATIC)
    names, notes = ins.names_from_receipt(r, {"occurrences": [_occ(LAYOUT), _occ(P), _occ(W)]})
    assert names == CONFIRMED and notes == []
    names, notes = ins.names_from_receipt(r, {"occurrences": [_occ(P), _occ(W, "Wheel-1")]})
    assert names == {"P-1": "P"} and "renamed since" in notes[0]
    names, notes = ins.names_from_receipt(r, {"occurrences": [_occ(P), _occ("Cover", "W-1")]})
    assert names == {"P-1": "P"} and "not in SW-Agent's receipt" in notes[0]
    names, notes = ins.names_from_receipt(r, {"occurrences": [_occ(P), _occ(W), _occ("Copy", "P-1")]})
    assert names == {"W-1": "W"} and "borne by another component" in notes[0]
    assert ins.names_from_receipt(r, {})[0] == {}


def test_a_receipt_with_no_occurrences_confirms_nothing_and_a_gear_clash_is_not_clear():
    """Review finding 1: the empty map from a receipt with no occurrences once counted as confirmed, so the wrong-Flip
    P-1/W-1 clash was set aside as "others" and the check came back clear."""
    r = request(STATIC)
    names, notes = ins.names_from_receipt(r, {"summary": "no occurrences"})
    assert names == {} and "lists no occurrences" in notes[0]
    read = reading([check(items=[(("P-1", "W-1"), 147.6)])])
    v = ins.judge_interference(r, read, read.interference[0], names)
    assert not v.names_confirmed and not v.clear and v.gear_clashes == v.pairs
    assert v.pairs[0].gears == ("", "")
    assert "did not confirm the name of P and W" in " ".join(v.notes)
    assert v.lines()[0].startswith("CHECK   1 interference region")


def test_a_gear_the_receipt_did_not_confirm_makes_every_name_unconfirmed():
    """Review finding 2: W's identity missing from the receipt while the job still found W-1 by name. Its clash with
    a user's part was once a note beside clear=True."""
    r = request(STATIC)
    names, notes = ins.names_from_receipt(r, {"occurrences": [_occ(LAYOUT), _occ(P), _occ("Cover", "Cover-1")]})
    assert names == {"P-1": "P"} and "not in SW-Agent's receipt" in notes[0]
    read = reading([check(items=[(("W-1", "Cover-1"), 3.0)])])
    v = ins.judge_interference(r, read, read.interference[0], names)
    assert not v.names_confirmed and not v.clear and v.gear_clashes == v.pairs
    assert "did not confirm the name of W," in " ".join(v.notes)
    assert v.lines() == ["CHECK   1 interference region in 1 pair",
                         "CHECK   W-1 and Cover-1 interfere, 3.000 mm³; look where they meet"]
    # the same with a renamed W: the user's-own pair is not set aside on the old name either
    names, _ = ins.names_from_receipt(r, {"occurrences": [_occ(P), _occ(W, "Wheel-1")]})
    read = reading([check(items=[(("Housing-1", "Cover-1"), 2.0)])])
    assert not ins.judge_interference(r, read, read.interference[0], names).clear


@pytest.mark.parametrize("given, words", [
    ({"P-1": "P", "W-1": "W", "Cover-1": "W"}, "include Cover-1"),
    ({"P-1": "P", "W-1": "P"}, "did not confirm the name of W,"),
])
def test_names_given_as_confirmed_must_be_exactly_the_boxs(given, words):
    read = reading([check(items=[(("Housing-1", "Cover-1"), 2.0)])])
    v = ins.judge_interference(request(STATIC), read, read.interference[0], given)
    assert not v.names_confirmed and not v.clear and words in " ".join(v.notes)


def test_a_box_with_no_gear_confirms_nothing():
    r = request(STATIC, turn=None, components=(LAYOUT,))
    read = reading([check(items=[(("Housing-1", "Cover-1"), 2.0)])], components=(LAYOUT,))
    v = ins.judge_interference(r, read, read.interference[0], {})
    assert not v.names_confirmed and not v.clear and "no box gear is named" in " ".join(v.notes)


def test_a_check_that_did_not_cover_a_gear_agrees_with_no_reference():
    """Review finding 3: a hidden W gave "0 regions", which matched the measured "no interference" of M2's pair."""
    data = {"schema": 1, "components": [comp(LAYOUT), comp(P), comp(W, visible=False)],
            "selection": {"before": 0, "clearedForCheck": True, "restored": True, "after": 0},
            "interference": [check()], "turn": None}
    read = ins.reading_from_data(data)
    v = ins.judge_interference(request(STATIC), read, read.interference[0], CONFIRMED)
    assert v.usable and v.unchecked == ("W",)
    for ref in (x for x in ins.REFERENCES if x.at == ins.AT_STATIC and x.count == 0):
        ok, said = ins.compare_with_reference(v, ref)
        assert ok is False and said == ["The check did not cover W, so its count is not compared with a reference "
                                        "measured over every gear."]
    covered = reading([check()])
    v = ins.judge_interference(request(STATIC), covered, covered.interference[0], CONFIRMED)
    ref = next(x for x in ins.REFERENCES if x.case == "spur pair 20 / 40" and x.at == ins.AT_STATIC)
    assert ins.compare_with_reference(v, ref)[0] is True


# -- the turn ---------------------------------------------------------------------------------------------------------


def judge(test=SESSION_A, **over):
    return ins.judge_turn(test, reading(turn=turn_read(**over)).turn)


def test_session_a_turns_as_the_kinematics_say():
    v = judge()
    assert v.ok and v.drive_deg == pytest.approx(30.0)
    assert [(g.gear, g.status, g.back) for g in v.gears] == [("P", ins.RIGHT, True), ("W", ins.RIGHT, True)]
    assert v.gears[1].measured_deg == pytest.approx(-10.0) and v.gears[1].expected_deg == pytest.approx(-10.0)
    assert v.lines()[1].startswith("ok      W turned -10.000000°, expected -10.000000°: right; back")


def test_a_wrong_flip_turns_the_wheel_the_wrong_way_and_fails():
    v = judge(frames=frames(w_step=10.0))
    assert not v.ok and v.gears[1].status == ins.WRONG_WAY
    assert v.problems == ("W turned +10.000000°, the wrong way: the kinematics say -10.000000°.",)


def test_a_wrong_ratio_fails_with_both_turns():
    v = judge(frames=frames(w_step=-15.0))
    assert v.gears[1].status == ins.WRONG_RATIO and "-0.500000 of the drive's turn, not -0.333333" in v.problems[0]


def test_a_gear_tilted_or_moved_off_its_axis_is_not_a_turn():
    v = judge(frames=frames(w_rot_step=matmul(rot_z(-10.0), rot_x(2.0))))
    assert v.gears[1].status == ins.OFF_AXIS and "not a turn about its own axis" in v.problems[0]
    moved = frames()
    moved["gear2"]["step"] = transform(rot_z(-10.0), (60.0, 0.01, 5.0))
    assert judge(frames=moved).gears[1].status == ins.OFF_AXIS


def test_a_gear_that_did_not_come_back_fails_with_both_frames():
    v = judge(frames=frames(w_back=0.5))
    assert not v.ok and v.gears[1].back is False
    assert v.problems == ("W did not come back: its origin is back, and it stands +0.500000° about its axis from "
                          "where it started (a rotation entry 0.00873 from its start, held to 1e-09).",)
    moved = frames()
    moved["gear2"]["back"] = transform(rot_z(0.0), (60.0, 0.002, 5.0))
    assert judge(frames=moved).problems[0].startswith("W did not come back: at the start its origin was at "
                                                      "(60.000000, 0.000000, 5.000000) mm")
    missing = frames()
    missing["gear2"]["back"] = None
    assert "W's frame after setting back was not read" in judge(frames=missing).problems[0]


def test_a_drive_left_behind_fails_naming_what_is_left():
    v = judge(removed={"global": True, "equation": False, "mate": False})
    assert not v.ok and v.problems[0].startswith("The turn test's equation and mate are still in the assembly")


def test_a_drive_that_could_not_be_made_says_the_train_cannot_turn_and_names_turntest_false():
    v = judge(driveMade=False, driveError="the mate over-defines the assembly", frames={}, startReadDeg=None,
              stepReadDeg=None)
    assert not v.ok and all(g.status == ins.NOT_READ for g in v.gears)
    assert "could not be made (the mate over-defines the assembly)" in v.problems[0]
    assert "turnTest: false" in v.problems[0]


def test_a_turn_two_frames_cannot_tell_is_not_shown_never_passed():
    """A 1 : 6 step of 30° turns the wheel 180°: right and reversed are the same pose."""
    test = replace(SESSION_A, ratio={"P": 1.0, "W": -6.0}, expected_deg={"P": 30.0, "W": -180.0})
    v = judge(test, frames=frames(w_step=180.0))
    assert not v.ok and v.gears[1].status == ins.NOT_TOLD and "another turnTestDeg" in v.problems[0]


@pytest.mark.parametrize("measured, expected, status", [
    (-10.0, -10.0, ins.RIGHT), (10.0, -10.0, ins.WRONG_WAY), (-15.0, -10.0, ins.WRONG_RATIO),
    (350.0, -10.0, ins.RIGHT), (0.0, 0.0, ins.NOT_TOLD), (180.0, 180.0, ins.NOT_TOLD), (-180.0, 180.0, ins.NOT_TOLD),
    (90.0, 90.0, ins.RIGHT), (-90.0, 90.0, ins.WRONG_WAY), (0.5, 0.5, ins.NOT_TOLD), (179.5, 179.5, ins.NOT_TOLD),
])
def test_turn_status(measured, expected, status):
    assert ins.turn_status(measured, expected, 1e-3) == status


def test_an_unmeasured_drive_sense_judges_the_train_by_the_drives_measured_turn():
    test = replace(SESSION_A, drive_sense_measured=False)
    v = judge(test, frames=frames(p_step=-30.0, w_step=10.0))
    assert v.ok and v.drive_deg == pytest.approx(-30.0) and "not measured for this start" in v.notes[0]
    v = judge(SESSION_A, frames=frames(p_step=-30.0, w_step=10.0))
    assert not v.ok and v.gears[0].status == ins.WRONG_WAY and "against the +30.000000°" in v.problems[0]


def test_a_drive_that_moved_by_another_angle_than_the_step_fails():
    v = judge(stepReadDeg=125.0, frames=frames(p_step=35.0, w_step=-35.0 / 3))
    assert "moved 35.000000°, not the 30.000000° asked" in v.problems[0]
    assert v.gears[0].status == ins.WRONG_RATIO


def test_the_turn_test_m2_plans_for_session_a_is_judged_as_it_is_carried(monkeypatch):
    """The TurnTest M2's planner makes (PLAN-MCP §1.4) goes through the request and is judged right."""
    from test_jobs_assembly_plan import TURNED, placed_box, session_a
    from test_workbook_gearbox import SETTLED
    for name, value in {**SETTLED, **TURNED}.items():
        monkeypatch.setattr(findings, name, value)
    box = placed_box(session_a(), W={"phase_to": "P"})
    m = ap.mesh_plan(box, "P", "W", read_frames={p.handle: p.frame for p in box.placements})
    t = ap.turn_test_for(m.box, "P")
    assert t.handles == ("gear1", "gear2") and t.expected_deg == pytest.approx({"P": 30.0, "W": -10.0})
    r = request(ins.InterferenceRequest(at=(ins.AT_STATIC, ins.AT_DRIVE_STEP)), turn=t)
    sent = json.loads(r.to_text())["turnTest"]
    assert sent["mateName"] == t.mate_name and sent["drivePlane"] == "gear1:plane2"
    p0 = m.box.placement("P").frame
    w0 = m.box.placement("W").frame
    read = {h: {"start": transform(f.rotation, f.at), "step": transform(matmul(f.rotation, rot_z(d)), f.at),
                "back": transform(f.rotation, f.at)} for h, f, d in (("gear1", p0, 30.0), ("gear2", w0, -10.0))}
    assert ins.judge_turn(t, reading(turn=turn_read(frames=read)).turn).ok


def test_a_pinion_in_a_ring_turns_it_the_same_way_and_the_wrong_flip_fails():
    ring = replace(SESSION_A, ratio={"P": 1.0, "W": 1.0 / 3.0}, expected_deg={"P": 30.0, "W": 10.0})
    assert judge(ring, frames=frames(w_step=10.0)).ok
    v = judge(ring, frames=frames(w_step=-10.0))
    assert v.gears[1].status == ins.WRONG_WAY


# -- the change as a whole: no net change ---------------------------------------------------------------------------


def _receipt(**over):
    cover = _occ("Cover", "Cover-1", (60.0, 0.0, 20.0))
    data = {"summary": "Ran the live assembly edit and verified saved files.",
            "created": {"components": [], "mates": []}, "removed": {"components": [], "mates": []},
            "occurrences": [_occ(LAYOUT), _occ(P), _occ(W, at_mm=W_AT), cover],
            "changed": {"components": [], "mates": [], "equations": False, "features": None, "configurations": False},
            "nativeRebuildSamples": [], "moved": [],
            "returned": [{"before": cover, "after": cover}, {"before": _occ(W, at_mm=W_AT), "after": _occ(W, at_mm=W_AT)}],
            "unprotected": [], "dirtyComponents": [], "saveFlagSet": True, "artifacts": []}
    data.update(over)
    return data


def test_a_clean_turn_names_what_it_carried_and_that_the_flag_is_set():
    n = ins.judge_no_net_change(request(STATIC), _receipt())
    assert n.problems == () and n.carried == ("Cover-1",) and n.unclassified == ()
    assert any("marked the assembly modified" in x for x in n.notes)


def _inspection_service_request(*, turn=None, interference=None, unresolved=(), no_identity=(), observed=None,
                                configuration="Default"):
    from gear_generator.jobs import assembly_service as assembly, inspection_service as service

    path = r"C:\Work\x.SLDPRT"
    record = assembly.AssemblyRecord(assembly.AssemblyDocument(DOC, "Box"), tuple(
        (assembly.ComponentRow(c.handle, c.name, path, c.gear) if c.handle in no_identity else
         assembly.ComponentRow(c.handle, c.name, path, c.gear, c.identity, assembly.IDENTITY_CREATED, "change",
                               unresolved="previous-change" if c.handle in unresolved else ""))
        for c in BOX
    ))
    return service.build_request(record, {"documentRef": DOC, "title": "Box", "type": 2,
                                          "configuration": configuration}, KEY, extension=assembly.DEV_EXTENSION,
                                 interference=interference, turn=turn, observed=observed)


def _inspection_service_answer(req, *, occurrences=None, omit_selection=False, **over):
    from gear_generator.jobs.service import ServiceResult

    reading = {
        "schema": 1,
        "components": [comp(c) for c in BOX],
        "selection": None if omit_selection else {
            "before": 1, "after": 1, "clearedForCheck": True, "restored": True,
        },
        "interference": [],
        "turn": turn_read() if req.inspection.turn is not None else None,
    }
    interference = req.inspection.interference
    if interference is not None:
        selected = [c.name for c in BOX if c.handle in interference.components]
        reading["interference"] = [check(at=at, scope=interference.scope, selected=selected)
                                   for at in interference.at]
    rows = [_occ(c) for c in BOX] if occurrences is None else occurrences
    receipt = _receipt(ok=True, document={"documentRef": DOC, "configuration": req.document.configuration},
                       occurrences=rows, changeId="change", value={
        "schema": 1, "job": req.kind, "requestKey": KEY, "ok": True, "read": {"inspection": reading},
    })
    receipt.update(over)
    return ServiceResult("poll", {"ok": True, "state": "done", "requestKey": KEY, "outcome": receipt})


@pytest.mark.parametrize("turn, interference, kind", [
    (SESSION_A, None, "assembly.turn"),
    (None, STATIC, "assembly.edit"),
    (None, ins.InterferenceRequest(ins.SCOPE_COMPONENTS, components=("gear1", "gear2")), "assembly.edit"),
])
def test_service_inspection_uses_the_dev_live_route_and_reports_receipt(turn, interference, kind):
    from gear_generator.jobs import inspection_service as service

    req = _inspection_service_request(turn=turn, interference=interference)
    payload = req.input()
    assert payload["entry"] == payload["job"]["job"] == kind
    assert payload["effects"] == "edits-open-document"
    assert payload["targets"] == [DOC] and "newDocument" not in payload
    assert payload["activeConfiguration"] == "Default"
    assert payload["params"] == {"preserveExisting": True, "mayChange": [], "expectNoNetChange": True}
    landing = service.land(req, _inspection_service_answer(req))
    assert landing.ok and landing.no_net_change.carried == ("Cover-1",)
    assert any("marked the assembly modified" in line for line in landing.lines())


@pytest.mark.parametrize("turn, interference, distrusted", [
    (SESSION_A, None, LAYOUT),
    (SESSION_A, None, W),
    (None, ins.InterferenceRequest(ins.SCOPE_COMPONENTS, components=("layout", "gear2")), LAYOUT),
])
@pytest.mark.parametrize("mismatch", ["identity", "name", "file", "duplicate identity", "duplicate name"])
def test_service_refuses_name_based_checks_when_receipt_does_not_corroborate_target(
        turn, interference, distrusted, mismatch):
    from gear_generator.jobs import inspection_service as service

    req = _inspection_service_request(turn=turn, interference=interference)
    rows = [_occ(c) for c in BOX if c != distrusted]
    target = _occ(distrusted)
    if mismatch == "identity":
        target["identity"] = _ident("copy")
    elif mismatch == "name":
        target["name"] = "Renamed-1"
    elif mismatch == "file":
        target["path"] = r"C:\Work\replacement.SLDPRT"
    elif mismatch == "duplicate identity":
        rows.append({**target, "name": "Copy-1"})
    else:
        rows.append({**target, "identity": _ident("copy")})
    rows.append(target)
    landing = service.land(req, _inspection_service_answer(req, occurrences=rows))
    assert not landing.ok and landing.verdict is None and landing.problems


def test_service_refuses_a_wrong_document_or_unaccounted_turn_selection():
    from gear_generator.jobs import inspection_service as service

    req = _inspection_service_request(turn=SESSION_A)
    wrong_document = service.land(req, _inspection_service_answer(req, document={"documentRef": "another"}))
    missing_selection = service.land(req, _inspection_service_answer(req, omit_selection=True))
    for landing in (wrong_document, missing_selection):
        assert not landing.ok and landing.verdict is None and landing.problems


def test_service_never_judges_a_failed_turn_reading():
    from gear_generator.jobs import inspection_service as service

    req = _inspection_service_request(turn=SESSION_A)
    failed = _inspection_service_answer(req, ok=False, actDispatched=True,
                                        error={"code": "verify_failed", "message": "Assembly changed."})
    landing = service.land(req, failed)
    assert not landing.ok and landing.verdict is None
    assert landing.failed_change is not None and not landing.failed_change.known
    assert "Assembly changed." in landing.problems[0]


def test_service_pins_the_configuration_and_refuses_observation_or_receipt_drift():
    from gear_generator.jobs import assembly_service as assembly, inspection_service as service

    req = _inspection_service_request(interference=STATIC, configuration="Assembly Check")
    assert req.input()["activeConfiguration"] == "Assembly Check"
    read_result = jr.parse({"schema": 1, "job": "assembly.read", "requestKey": KEY,
                            "ok": True, "read": {"configuration": "Another"}})
    observed = assembly.AssemblyLanding("assembly.read", jr.LAYER_CLEAN, True, KEY, None, read_result, req.record)
    with pytest.raises(InspectionError, match="read did not observe"):
        _inspection_service_request(interference=STATIC, configuration="Assembly Check", observed=observed)
    with pytest.raises(InspectionError, match="did not describe"):
        _inspection_service_request(interference=STATIC, configuration=None)
    landing = service.land(req, _inspection_service_answer(
        req, document={"documentRef": DOC, "configuration": "Another"}))
    assert not landing.ok and landing.verdict is None
    assert "requested assembly configuration" in landing.problems[0]


@pytest.mark.parametrize("unknown", ["unresolved", "no_identity"])
def test_whole_assembly_scan_keeps_unknown_box_rows_without_attributing_a_namesake(unknown):
    from gear_generator.jobs import inspection_service as service

    req = _inspection_service_request(interference=STATIC, **{unknown: ("gear2",)})
    assert req.inspection.component("gear2").identity is None
    answer = _inspection_service_answer(req)
    answer.outcome["value"]["read"]["inspection"]["interference"] = [
        check(items=[(("W-1", "Cover-1"), 1.0)])
    ]
    landing = service.land(req, answer)
    report = landing.verdict.interference[0]
    assert not landing.ok and report.count == 1 and not report.names_confirmed
    assert report.pairs[0].gears == ("", "")
    assert landing.no_net_change.carried == () and "Cover-1" in landing.no_net_change.unclassified


def test_turn_requires_the_train_and_drive_reference_identities_but_keeps_unknown_bystanders():
    with pytest.raises(InspectionError, match="layout has no resolved"):
        _inspection_service_request(turn=SESSION_A, no_identity=("layout",))
    wanted = ins.InterferenceRequest(ins.SCOPE_COMPONENTS, components=("gear1", "gear2"))
    request = _inspection_service_request(interference=wanted, no_identity=("layout",))
    assert request.inspection.component("layout").identity is None


def test_failed_worker_selection_and_host_dirty_evidence_are_reported_independently():
    from gear_generator.jobs import inspection_service as service

    req = _inspection_service_request(turn=SESSION_A)
    answer = _inspection_service_answer(req)
    reading = answer.outcome["value"]["read"]["inspection"]
    reading["selection"]["restored"] = False
    reading["turn"] = "unusable reading"
    answer.outcome.update(ok=False, actDispatched=True, saveFlagSet=True, unprotected=[],
                          findings=[{"kind": "assemblyComponentDirty", "path": "", "detail": "Cover-1"}],
                          error={"code": "extension_failed", "message": "Assembly changed."},
                          extensionResult={"schema": 1, "job": req.kind, "requestKey": KEY, "ok": False,
                                           "failures": [{"what": "turn", "why": "Assembly changed."}],
                                           "read": {"inspection": reading}})
    landing = service.land(req, answer)
    assert not landing.ok and landing.verdict is None
    assert landing.selection_restored is False and landing.save_flag_set is True
    assert landing.dirty_components == ("Cover-1",) and landing.unprotected_components == ()
    assert not landing.failed_change.left_nothing


@pytest.mark.parametrize("receipt, problem", [
    ({"dirtyComponents": ["Cover-1"]}, "marked these component documents modified"),
    ({"unprotected": ["Cover-1"]}, "could not verify"),
    ({"outcome": "partial"}, "recorded the inspection change as partial"),
])
def test_service_refuses_an_unverified_component_document_or_partial_change(receipt, problem):
    from gear_generator.jobs import inspection_service as service

    req = _inspection_service_request(interference=STATIC)
    landing = service.land(req, _inspection_service_answer(req, **receipt))
    assert not landing.ok and landing.verdict is None
    assert any(problem in line for line in landing.problems)


def test_anything_left_made_or_moved_fails():
    w_back = _occ(W, at_mm=W_AT)
    w_off = _occ(W, at_mm=(60.0, 0.0, 6.0))
    cover = _occ("Cover", "Cover-1", (60.0, 0.0, 20.0))
    cover_off = _occ("Cover", "Cover-1", (60.0, 1.0, 20.0))
    mate = {k: None for k in lc.MATE_KEYS}
    mate.update(identity=f"assembly-object:{DOC}:mate:{base64.b64encode(b'drive').decode()}",
                name="Turn Test Drive P")
    n = ins.judge_no_net_change(request(STATIC), _receipt(
        created={"components": [], "mates": [mate]},
        moved=[{"before": w_back, "after": w_off}, {"before": cover, "after": cover_off}]))
    text = " ".join(n.problems)
    assert "The inspection left a mate behind, Turn Test Drive P; it was to change nothing." in n.problems
    assert "W-1 moved" in text and "Cover-1 moved" in text and len(n.problems) == 3


def test_a_receipt_that_is_not_one_is_refused():
    with pytest.raises(InspectionError, match="cannot be read"):
        ins.judge_no_net_change(request(STATIC), {k: v for k, v in _receipt().items() if k != "moved"})


# -- the references and the catalogue -------------------------------------------------------------------------------


def _json_at(path, where):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        data = json.load(f)
    for key, index in re.findall(r"([A-Za-z_0-9()]+)(?:\[(\d+)\])?", where):
        data = data[key]
        if index:
            data = data[int(index)]
    return data


def test_every_reference_is_what_its_source_says():
    """No number in REFERENCES that its cited probe log or result file does not hold, on the revision named."""
    for ref in ins.REFERENCES:
        cites = ref.source.split("; ")
        assert len(cites) == len(ref.revisions) or len(cites) == 1
        for cite in cites:
            if "#" in cite:
                path, where = cite.split("#")
                revision = _json_at(path, "meta")["revision"]
                assert revision in ref.revisions, (cite, revision)
                got = _json_at(path, where)
                if isinstance(got, dict):
                    assert (got["count"], got["volume_mm3"]) == (ref.count, ref.volume_mm3), cite
                else:
                    assert len(got) == ref.count and len({frozenset(n) for n, _ in got}) == ref.pairs, cite
                    assert sum(v for _, v in got) == pytest.approx(ref.volume_mm3, abs=1e-9), cite
                continue
            path, line = re.fullmatch(r"(\S+):(\d+)", cite).groups()
            with open(os.path.join(ROOT, path), encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
            text = lines[int(line) - 1]
            revision = re.search(r"revision ([\d.]+)", lines[0]).group(1)
            assert revision in ref.revisions, (cite, revision)
            if "clash" in text:
                angle = "10°" if ref.at == ins.AT_DESKTOP_DRIVE_FROM else "40°"
                got = re.search(rf"at {angle} \((\d+), ([\d.]+)\)", text)
                assert (int(got.group(1)), float(got.group(2))) == (ref.count, ref.volume_mm3), cite
            else:
                assert ref.count == 0 and "no interference between the gears" in text, cite
    named = [r for r in ins.REFERENCES if r.pairs is not None]
    assert [(r.count, r.pairs) for r in named] == [(4, 1)]     # the one named record: four regions, one pair


def test_a_static_half_pitch_reference_is_met_by_its_count_and_not_by_its_pairs():
    ref = next(r for r in ins.REFERENCES if r.case.startswith("spur pinion") and r.revisions == ("32.5.0",))
    vols = (60.0, 50.0, 50.0, 50.1840988108392)
    read = reading([check(items=[(("Pin-1", "Ring-1"), v) for v in vols])])
    v = ins.judge_interference(request(STATIC), read, read.interference[0], {"Pin-1": "Pin", "Ring-1": "Ring"})
    ok, said = ins.compare_with_reference(v, ref)
    assert ok and len(v.pairs) == 1 and v.count == 4 and "Pairs are not compared" in said[-1]
    w7 = next(r for r in ins.REFERENCES if r.pairs == 1)
    read = reading([check(items=[(("G1-1", "G2-1"), x) for x in (73.142, 72.704, 17.693, 17.073)])])
    v = ins.judge_interference(request(STATIC), read, read.interference[0], {})
    assert ins.compare_with_reference(v, w7) == (True, ["4 region(s) against 4 measured "
                                                        f"({w7.source}).", "180.612 mm³ against 180.612 mm³.",
                                                        "1 pair(s) against 1.", "The reference is from SolidWorks "
                                                        "2026 only."])


def test_the_wrong_flip_reference_is_the_findings_count():
    """findings.py's gear-mate comment: with Flip True the ring pair's teeth clashed, 4 interferences."""
    assert "clashed (4\ninterferences)" in open(os.path.join(ROOT, "src", "gear_generator", "findings.py"),
                                                 encoding="utf-8").read().replace("# ", "")
    moving = [r for r in ins.REFERENCES if r.case == "ring pair, wrong Flip" and r.at != ins.AT_STATIC]
    assert [(r.at, r.count) for r in moving] == [(ins.AT_DESKTOP_DRIVE_FROM, 4), (ins.AT_DRIVE_STEP, 4)]


def test_the_desktop_drives_10_degree_reading_is_not_drive_start():
    """Peer review: gear_pairs_check made its drive at 10° to the assembly's plane, which turned gear 1 from where it
    was built (static 0, 10° 4), while §2.8's drive-start is the drive made where the gear stands. A correct drive-start
    reading of the wrong Flip would match the static 0, and must not be reported as disagreeing with a 4."""
    assert not [r for r in ins.REFERENCES if r.at == ins.AT_DRIVE_START]
    assert ins.AT_DESKTOP_DRIVE_FROM not in ins.POSITIONS
    with pytest.raises(InspectionError, match="not one of"):
        reading([check(ins.AT_DESKTOP_DRIVE_FROM)])
    r = request(ins.InterferenceRequest(ins.SCOPE_ASSEMBLY, (ins.AT_DRIVE_START,)))
    read = reading([check(ins.AT_DRIVE_START)])
    v = ins.judge_interference(r, read, read.interference[0], CONFIRMED)
    ten = next(x for x in ins.REFERENCES if x.at == ins.AT_DESKTOP_DRIVE_FROM)
    ok, said = ins.compare_with_reference(v, ten)
    assert ok is False and "compared only with a reference made at its own position" in said[0]
    forty = next(x for x in ins.REFERENCES if x.case == "ring pair, wrong Flip" and x.at == ins.AT_DRIVE_STEP)
    assert "not after §2.8's step" in forty.caveat and "4 regions at 10°" in forty.caveat


def test_the_catalogue_covers_every_field_the_reading_has():
    filled = {f for need in ins.WORKER_NEEDS for f in need.fills}
    fields = {f"components[].{k}" for k in ins.COMPONENT_KEYS if k not in ("handle", "name")}
    fields |= {f"selection.{k}" for k in ins.SELECTION_KEYS}
    fields |= {"interference[].at", "interference[].selected", "interference[].selectedCount",
               "interference[].optionsSet", "interference[].count",
               "interference[].items[].components", "interference[].items[].volumeMm3"}
    fields |= {f"turn.{k}" for k in ins.TURN_KEYS}
    assert fields - filled == set()
    assert filled - fields == {"selection.clearedForCheck"} - fields
    assert {n.status for n in ins.WORKER_NEEDS} <= {ins.MEASURED_PY, ins.MEASURED_SPIKE, ins.UNPROVEN, ins.ABSENT,
                                                     ins.NOT_BUILT}
    keys = [n.key for n in ins.WORKER_NEEDS]
    assert len(keys) == len(set(keys))
    options = next(n for n in ins.WORKER_NEEDS if n.key == "options")
    assert options.calls == tuple(f"IInterferenceDetectionMgr.{n}" for n, _ in findings.INTERFERENCE_OPTIONS)
    assert next(n for n in ins.WORKER_NEEDS if n.key == "identity").status == ins.ABSENT


def _sdk(*parts):
    """A file of the SW-Agent SDK checkout named by ``GEAR_SWAGENT_SDK``. Unset: the test is skipped, and says so.
    Set: the file must be there, so a mistyped or moved checkout fails rather than passing by skipping."""
    sdk = os.environ.get("GEAR_SWAGENT_SDK")
    if not sdk:
        pytest.skip("set GEAR_SWAGENT_SDK to the SW-Agent SDK checkout to check it")
    path = os.path.join(sdk, *parts)
    assert os.path.isfile(path), f"GEAR_SWAGENT_SDK is set to {sdk!r} and {os.path.join(*parts)} is not in it"
    return path


def test_sw_agent_keeps_identity_minting_inside_the_host():
    """The catalogue's ABSENT identity need, checked against the SDK checkout."""
    ref = _sdk("src", "SwAgent.Host", "Jobs", "AssemblyObjectReference.cs")
    sdk = os.environ["GEAR_SWAGENT_SDK"]
    assert "internal static class AssemblyObjectReference" in open(ref, encoding="utf-8").read()
    kit = os.path.join(sdk, "src", "SwAgent.Kit")
    assert os.path.isdir(kit), f"{kit} is not in the SDK checkout"
    seen = 0
    for root, _, files in os.walk(kit):
        if os.sep + "obj" in root or os.sep + "bin" in root:
            continue
        for name in files:
            if name.endswith(".cs"):
                seen += 1
                assert "AssemblyObjectReference" not in open(os.path.join(root, name), encoding="utf-8").read()
    assert seen, "no C# source was found in SwAgent.Kit, so nothing was checked"


# -- review findings 4-11 (/tmp/gear-m1-assemblyreadiness.log), each held here ---------------------------------------

CSHARP = os.path.join(ROOT, "csharp")
CHOSEN = ins.InterferenceRequest(ins.SCOPE_COMPONENTS, (ins.AT_STATIC,), ("gear1", "gear2"))
BRACKET = ins.BoxComponent("bracket", _ident("bracket"), "Bracket-1")


def _csharp(*parts):
    """A C# source of this repository. It is part of the checkout, so a missing one fails: a test held to it never
    passes by skipping."""
    path = os.path.join(CSHARP, *parts)
    assert os.path.isfile(path), f"csharp/{'/'.join(parts)} is not in this checkout; the test is held to it"
    with open(path, encoding="utf-8") as f:
        return f.read()


def _cs_list(source, name):
    """The strings of a C# ``IReadOnlyList<string> Name = [ ... ];``."""
    body = re.search(rf"{name}\s*=\s*\[(.*?)\];", source, re.S).group(1)
    return re.findall(r'"([^"]*)"', body)


# finding 4: a check of chosen components says that is what it was


def test_a_chosen_components_check_says_it_looked_only_among_them():
    good = reading([check(scope=ins.SCOPE_COMPONENTS, selected=("P-1", "W-1"))])
    v = ins.judge_interference(request(CHOSEN), good, good.interference[0], CONFIRMED)
    assert v.clear and not v.whole_assembly and v.chosen == ("P", "W")
    assert v.summary() == ("No interference among the chosen components (P and W) where the assembly stands; only "
                           "those were checked, so a clash with any other component was not looked for.")
    assert v.lines() == ["ok      no interference among the chosen components (P and W); other components not checked"]
    assert "between the gears" not in " ".join(v.lines()) and "No interference where" not in v.summary()
    clash = reading([check(scope=ins.SCOPE_COMPONENTS, selected=("P-1", "W-1"), items=[(("P-1", "W-1"), 2.0)])])
    v = ins.judge_interference(request(CHOSEN), clash, clash.interference[0], CONFIRMED)
    assert v.lines()[0] == "CHECK   1 interference region among the chosen components in 1 pair"
    assert "among the chosen components (P and W) where the assembly stands" in v.summary()


def test_a_whole_assembly_check_keeps_the_desktop_paths_words():
    """swbuild._interference_lines' "ok      no interference between the gears", unchanged for the whole assembly."""
    v = ins.judge_interference(request(STATIC), reading([check()]), reading([check()]).interference[0], CONFIRMED)
    assert v.whole_assembly and v.chosen == ()
    assert v.lines() == ["ok      no interference between the gears"]
    assert "ok      no interference between the gears" in open(
        os.path.join(ROOT, "src", "gear_generator", "swbuild.py"), encoding="utf-8").read()


def test_a_chosen_components_check_agrees_with_no_reference():
    good = reading([check(scope=ins.SCOPE_COMPONENTS, selected=("P-1", "W-1"))])
    v = ins.judge_interference(request(CHOSEN), good, good.interference[0], CONFIRMED)
    ref = next(x for x in ins.REFERENCES if x.case == "spur pair 20 / 40" and x.at == ins.AT_STATIC)
    ok, said = ins.compare_with_reference(v, ref)
    assert ok is False and "only among chosen components" in said[0]


# finding 5: the selection is counted just before each check, the moving ones included


def test_planes_left_selected_by_the_drive_refuse_only_the_moving_check():
    r = request(ins.InterferenceRequest(ins.SCOPE_ASSEMBLY, (ins.AT_STATIC, ins.AT_DRIVE_STEP)))
    read = reading([check(ins.AT_STATIC), check(ins.AT_DRIVE_STEP, selected_count=2)])
    static, step = ins.judge_interferences(r, read, CONFIRMED)
    assert static.clear and not step.usable and not step.clear
    assert "2 object(s) were selected just before the whole-assembly check at drive-step" in step.refused[0]


def test_a_chosen_check_with_anything_else_selected_is_refused():
    read = reading([check(scope=ins.SCOPE_COMPONENTS, selected=("P-1", "W-1"), selected_count=3)])
    v = ins.judge_interference(request(CHOSEN), read, read.interference[0], CONFIRMED)
    assert not v.usable and "3 object(s) were selected just before the check at static, not only P-1 and W-1" in \
        v.refused[0]


@pytest.mark.parametrize("item, words", [
    ({**check(), "selectedCount": None}, "selected-object count at static is None"),
    ({k: v for k, v in check().items() if k != "selectedCount"}, "lacks selectedCount"),
    (check(scope=ins.SCOPE_COMPONENTS, selected=("P-1", "W-1"), selected_count=1), "contradicts itself"),
    (check(scope=ins.SCOPE_COMPONENTS, selected=("P-1", "P-1")), "names a component twice"),
    (check(scope="everything"), "scope 'everything'"),
])
def test_the_per_check_selection_is_read_strictly(item, words):
    with pytest.raises(InspectionError) as exc:
        reading([item])
    assert words in str(exc.value)


# finding 6: the job in the form the C# reader reads


def _cs_const(source, name):
    return re.search(rf'{name}\s*=\s*"([^"]*)";', source).group(1)


def _version(text):
    return tuple(int(x) for x in text.split("."))


def test_the_job_keeps_the_csharp_readers_envelope_and_adds_only_inspect():
    """Peer review: the reader came to require ``library`` (§2.3) and the inspection job left it out. The envelope is
    held to the reader's source, its library to the C# library's own name and version, and both to what
    assembly_service sends for M2's changes, so the three cannot drift apart unseen."""
    from gear_generator.jobs import assembly_service as asv
    from gear_generator.jobs import parts
    source = _csharp("GearGenerator.Assembly", "AssemblyJobReader.cs")
    required = _cs_list(source, "RequiredKeys")
    optional = _cs_list(source, "OptionalKeys")
    assert list(ins.JOB_KEYS) == required == list(asv.JOB_KEYS)
    assert "library" in required and _cs_list(source, "LibraryKeys") == ["name", "minVersion"]
    found = _csharp("GearGenerator.Jobs", "Findings.cs")
    name, version = _cs_const(found, "LibraryName"), _cs_const(found, "LibraryVersion")
    assert ins.LIBRARY == asv.LIBRARY == {"name": parts.LIBRARY_NAME, "minVersion": parts.MIN_LIBRARY_VERSION}
    assert ins.LIBRARY["name"] == name and _version(ins.LIBRARY["minVersion"]) <= _version(version)
    plan_keys = _cs_list(_csharp("GearGenerator.Jobs", "JobReader.cs"), "PlanKeys")
    for r in (request(ins.InterferenceRequest(at=(ins.AT_STATIC, ins.AT_DRIVE_STEP))), request(STATIC, turn=None)):
        data = json.loads(r.to_text())
        assert list(data)[:len(required)] == required          # every required key, in the reader's order
        assert data["library"] == ins.LIBRARY
        assert set(data) - set(required) <= set(ins.JOB_OPTIONAL_KEYS)
        assert "inspect" in data and set(data) - set(required) <= set(optional)
        assert "testHooks" not in data                       # the development bundle's fault, never an inspection's
        assert list(data["plan"]) == plan_keys and data["plan"]["ops"] == []
    # negative control: the envelope without library is what the reader refuses ("The job has no library.")
    assert 'Keys(data, RequiredKeys, OptionalKeys, "The job");' in source
    assert re.search(rf'AssemblyKind = "{ins.PLAN_KIND}";', _csharp("GearGenerator.Assembly", "AssemblyFindings.cs"))
    assert re.search(r"AngleSlack = 1e-6;", _csharp("GearGenerator.Assembly", "AssemblyFindings.cs"))
    assert ins.DRIVE_ANGLE_SLACK == 1e-6
    # the catalogue says the reader is not built for an inspection exactly while it is not: held both ways
    need = next(n for n in ins.WORKER_NEEDS if n.key == "job-reader")
    reads_inspect = "inspect" in optional
    turn_refused = re.search(r"kind == AssemblyFindings\.JobAssemblyTurn\)\s*throw Refuse", source) is not None
    assert need.status == (ins.NOT_BUILT if (not reads_inspect or turn_refused) else ins.UNPROVEN), \
        "update the job-reader need"
    if "NeededBindings" in source:
        assert "NeededBindings" in need.evidence    # an inspection binds no components: said, not hidden


def test_the_turn_test_is_sent_as_the_csharp_turn_test_reader_reads_it():
    """AssemblyJobReader.TurnTestKeys is read strictly: exactly TurnTest.to_data, no Python-only key."""
    keys = _cs_list(_csharp("GearGenerator.Assembly", "AssemblyJobReader.cs"), "TurnTestKeys")
    sent = json.loads(request(STATIC).to_text())["turnTest"]
    assert list(sent) == keys and sent == SESSION_A.to_data() == ins.turn_data(SESSION_A)
    assert "discriminationDeg" not in sent and isinstance(sent["ratio"], dict) and sent["gears"] == ["P", "W"]


# The turn judgement shared by the worker and the Python report


def test_the_mirrored_job_rule_is_the_csharp_source():
    """Each line job_turn_rule mirrors, as TurnTestRun.Judge has it; if one changes, so must the mirror."""
    source = _csharp("GearGenerator.Assembly", "TurnTestRun.cs")
    judge = source[source.index("internal static void Judge("):source.index("internal static double DriveAngle(")]
    for line in ("measured[handle] = off <= test.BackToleranceMm ? turn : null;",
                 "if (measured.Values.Any(v => v is null))",
                 "var step = test.StepDeg * Math.PI / 180.0;",
                 "if (!test.DriveSenseMeasured && Math.Abs(Math.Abs(drive) - Math.Abs(step)) > test.ToleranceRad)",
                 "var wantDeg = test.DriveSenseMeasured ? test.ExpectedDeg[gear] : test.Ratio[gear] * Degrees(drive);",
                 "var miss = Math.Abs(Math.IEEERemainder(got - want, 2.0 * Math.PI));",
                 "var ok = distinguishable && miss <= test.ToleranceRad;"):
        assert line in judge, line
    need = next(n for n in ins.WORKER_NEEDS if n.key == "turn-rule")
    assert need.status == ins.MEASURED_PY


# Shared vectors: (ratio, expected W, W's measured turn, sense measured) -> (the job's rule, Python's status).
TURN_VECTORS = [
    (-1.0 / 3.0, -10.0, -10.0, True, True, ins.RIGHT),
    (-1.0 / 3.0, -10.0, 10.0, True, False, ins.WRONG_WAY),
    (-1.0 / 3.0, -10.0, -15.0, True, False, ins.WRONG_RATIO),
    (-1.0 / 3.0, -10.0, -10.0 + 0.9 * math.degrees(ap.TURN_TOLERANCE), True, True, ins.RIGHT),
    (-1.0 / 3.0, -10.0, -10.0 + 1.1 * math.degrees(ap.TURN_TOLERANCE), True, False, ins.WRONG_RATIO),
    (-6.0, -180.0, 180.0, True, False, ins.NOT_TOLD),         # the reverse is the same pose
    (-6.0, -180.0, -180.0 + 1e-4, True, False, ins.NOT_TOLD),
    (12.0, 360.0, 0.0, True, False, ins.NOT_TOLD),             # a whole turn: cannot be told from standing still
    (1.0 / 3.0, 10.0, 10.0, True, True, ins.RIGHT),           # a pinion in a ring
    (1.0 / 3.0, 10.0, -10.0, True, False, ins.WRONG_WAY),
]


@pytest.mark.parametrize("ratio, expected, measured, sense, job_ok, status", TURN_VECTORS)
def test_shared_turn_vectors(ratio, expected, measured, sense, job_ok, status):
    test = replace(SESSION_A, ratio={"P": 1.0, "W": ratio}, expected_deg={"P": 30.0, "W": expected},
                   drive_sense_measured=sense)
    v = judge(test, frames=frames(w_step=measured))
    w = v.gears[1]
    assert (w.job_ok, w.status) == (job_ok, status)
    assert v.ok == (status == ins.RIGHT)
    assert v.stricter == (("W",) if job_ok and status != ins.RIGHT else ())


def test_both_judges_fail_a_wheel_expected_at_minus_180():
    test = replace(SESSION_A, ratio={"P": 1.0, "W": -6.0}, expected_deg={"P": 30.0, "W": -180.0})
    v = judge(test, frames=frames(w_step=180.0))
    assert not v.ok and not v.stricter and v.gears[1].job_ok is False
    assert "two frames cannot tell from the reverse" in v.problems[0]


def test_python_and_the_job_agree_on_the_wheels_turn():
    rng = random.Random(7)
    for _ in range(400):
        ratio = rng.choice([-6.0, -3.0, -1.0, -1.0 / 3.0, 1.0 / 3.0, 0.5, 2.0, 6.0, 12.0])
        sense = rng.random() < 0.5
        expected = ratio * 30.0
        p_step = 30.0 if sense else rng.choice([30.0, -30.0])
        want = expected if sense else ratio * p_step
        measured = want + rng.choice([0.0, 1e-4, -5e-4, 0.002, 1.0, 180.0, 2 * want, -2 * want])
        test = replace(SESSION_A, ratio={"P": 1.0, "W": ratio}, expected_deg={"P": 30.0, "W": expected},
                       drive_sense_measured=sense)
        w = judge(test, frames=frames(p_step=p_step, w_step=measured)).gears[1]
        assert w.job_ok == (w.status == ins.RIGHT), (ratio, sense, measured)


def test_with_the_sense_measured_a_gear_is_held_to_its_planned_turn_as_the_job_holds_it():
    v = judge(frames=frames(p_step=30.0 + 0.5 * math.degrees(ap.TURN_TOLERANCE)))
    assert v.gears[1].expected_deg == -10.0 and v.ok
    unmeasured = replace(SESSION_A, drive_sense_measured=False)
    v = judge(unmeasured, frames=frames(p_step=-30.0, w_step=10.0))
    assert v.gears[1].expected_deg == pytest.approx(10.0) and v.ok


def test_the_job_rule_holds_a_measured_sense_to_the_planned_turn_not_to_the_drives_measured_one():
    """A 1 : 2.5 gear, the drive 0.9 of a tolerance over its step: the plan says 75°, ratio x measured says 75° + 2.25
    tolerances. TurnTestRun.Judge takes the plan where the sense was measured, and so does Python."""
    tol = math.degrees(ap.TURN_TOLERANCE)
    test = replace(SESSION_A, ratio={"P": 1.0, "W": 2.5}, expected_deg={"P": 30.0, "W": 75.0})
    v = judge(test, frames=frames(p_step=30.0 + 0.9 * tol, w_step=75.0))
    assert v.ok and v.gears[1].job_ok is True and v.gears[1].status == ins.RIGHT
    v = judge(replace(test, drive_sense_measured=False), frames=frames(p_step=30.0 + 0.9 * tol, w_step=75.0))
    assert not v.ok and v.gears[1].job_ok is False and v.gears[1].status == ins.WRONG_RATIO


def test_a_drive_that_stood_still_is_said_without_dividing_by_its_turn():
    v = judge(frames=frames(p_step=0.0, w_step=0.0))
    assert not v.ok and any("the drive itself did not turn" in p for p in v.problems)


def test_frames_of_a_component_the_turn_test_does_not_read_fail_it():
    extra = frames()
    extra["layout"] = {k: transform(rot_z(0.0)) for k in ins.FRAME_KEYS}
    v = judge(frames=extra)
    assert not v.ok and "holds frames for layout" in v.problems[0]


# finding 8: back to 1e-9 on a rotation entry, 1e-9 m on the origin


def test_back_is_held_to_1e9_on_a_rotation_entry_and_1e9_m_on_the_origin():
    assert ins.BACK_ROTATION_TOLERANCE == lc.TRANSFORM_TOLERANCE == 1e-9
    assert SESSION_A.back_tolerance_mm == pytest.approx(1e-6)      # 1e-9 m, the plan's origin tolerance
    plan = " ".join(open(os.path.join(ROOT, "docs", "PLAN-MCP.md"), encoding="utf-8").read().split())
    assert "to 1e-9 m and 1e-9 on a rotation entry" in plan
    v = judge(frames=frames(w_back=math.degrees(5e-7)))
    assert not v.ok and v.gears[1].back is False and "held to 1e-09" in v.problems[0]
    assert judge(frames=frames(w_back=math.degrees(5e-10))).gears[1].back is True
    for dy_mm, back in ((0.9e-6, True), (1.1e-6, False)):
        f = frames()
        f["gear2"]["back"] = transform(rot_z(0.0), (60.0, dy_mm, 5.0))
        assert judge(frames=f).gears[1].back is back


def test_sw_agents_own_back_tolerance_is_1e9():
    path = _sdk("src", "SwAgent.Host", "Jobs", "AgentAssemblySnapshot.cs")
    assert "internal const double DefaultTolerance = 1e-9;" in open(path, encoding="utf-8").read()


# finding 9: a failed job's reading is never judged


def _result(**over):
    data = {"schema": 1, "job": "assembly.turn", "requestKey": KEY, "ok": True,
            "read": {"inspection": {"schema": 1, "components": [comp(c) for c in BOX], "selection": None,
                                    "interference": [], "turn": turn_read()}}}
    data.update(over)
    return jr.parse(data)


@pytest.mark.parametrize("over, words", [
    (dict(ok=False, failures=[["the turn test", "W turned -180.000000°"]], stoppedAt="the turn test"),
     "did not run clean (the turn test: W turned"),
    (dict(ok=False, refused="the job is not JSON", failures=[["refused", "the job is not JSON"]]), "was refused"),
    (dict(requestKey="gj-other-1"), "is for request 'gj-other-1'"),
    (dict(job="assembly.edit"), "for a 'assembly.edit' job"),
    (dict(document={"title": "Assem9", "path": "", "documentRef": "document:" + "f" * 32}), "another assembly"),
    (dict(readErrors={"inspection": "GetInterferenceCount threw"}), "did not give the inspection reading"),
])
def test_a_reading_is_taken_only_from_a_clean_result_for_this_request_and_assembly(over, words):
    with pytest.raises(InspectionError) as exc:
        ins.reading_from_result(_result(**over), request(STATIC))
    assert words in str(exc.value)
    same = _result(document={"title": "Assem1", "path": "", "documentRef": DOC})
    assert ins.reading_from_result(same, request(STATIC)).turn.drive_made


def test_a_failed_job_whose_turn_reads_right_is_not_reported_ok():
    """The review's case: ok false, and the readings alone would judge the turn right."""
    failed = _result(ok=False, failures=[["the turn test", "SW-Agent found the assembly changed"]])
    assert ins.judge_turn(SESSION_A, ins.reading_from_data(failed.read["inspection"]).turn).ok   # the trap
    with pytest.raises(InspectionError, match="not judged as a sound one"):
        ins.reading_from_result(failed, request(STATIC))


# finding 10: a failed change says what it left, and never claims clear


def _difference(**over):
    data = {"created": {"components": [], "mates": []}, "removed": {"components": [], "mates": []},
            "changedComponents": [], "changedMates": [], "moved": [], "equationsChanged": False,
            "featuresChanged": None, "configurationsChanged": False}
    data.update(over)
    return [{"kind": "assemblyDifference", "path": "", "detail": json.dumps(data)}]


def _drive_mate():
    mate = {k: None for k in lc.MATE_KEYS}
    mate.update(identity=f"assembly-object:{DOC}:mate:{base64.b64encode(b'drive').decode()}",
                name=SESSION_A.mate_name)
    return mate


def test_a_failed_change_that_left_the_drive_says_so_and_what_to_clean_up():
    rows = _difference(created={"components": [], "mates": [_drive_mate()]}, equationsChanged=True,
                       moved=[{"before": _occ(W, at_mm=W_AT), "after": _occ(W, at_mm=(60.0, 0.0, 6.0))}])
    f = ins.judge_failed_change(request(STATIC), rows, "SW-Agent failed the change (verify_failed): not back.")
    text = " ".join(f.problems)
    assert f.known and not f.clear and not f.left_nothing
    assert f.problems[0] == "SW-Agent failed the change (verify_failed): not back."
    assert f"left a mate behind, {SESSION_A.mate_name} (the turn test's drive)" in text
    assert f"global {SESSION_A.global_name} or its equation may be left" in text
    assert "W-1 moved and was not let move" in text
    assert [name for _, name in f.created_mates] == [SESSION_A.mate_name] and f.created_components == ()
    assert any("sw_cleanup_change" in n for n in f.notes)


def test_a_failed_change_with_no_difference_published_says_nothing_is_known():
    f = ins.judge_failed_change(request(STATIC), [], "The job stopped at the turn test.")
    assert not f.known and not f.clear and not f.left_nothing
    assert "what it left in the assembly is not known" in f.problems[1] and SESSION_A.mate_name in f.problems[1]


def test_a_failed_change_that_left_nothing_is_still_not_clear():
    f = ins.judge_failed_change(request(STATIC, turn=None), _difference(), "The job stopped at the check.")
    assert f.known and f.left_nothing and not f.clear and f.problems == ("The job stopped at the check.",)


@pytest.mark.parametrize("rows, failure, words", [
    (_difference(), "  ", "none was given"),
    ([{"kind": "assemblyDifference", "path": "", "detail": "not json"}], "failed", "cannot be read"),
    (_difference() + _difference(), "failed", "cannot be read"),
])
def test_a_failed_change_that_cannot_be_read_is_refused(rows, failure, words):
    with pytest.raises(InspectionError) as exc:
        ins.judge_failed_change(request(STATIC), rows, failure)
    assert words in str(exc.value)


# finding 11: component rows are the request's, once each


def test_a_component_reported_under_another_name_refuses_the_check():
    data = [comp(LAYOUT), comp(P), {**comp(W), "name": "Other-7"}]
    read = ins.reading_from_data({"schema": 1, "components": data, "interference": [check()], "turn": None,
                                  "selection": {"before": 0, "clearedForCheck": True, "restored": True, "after": 0}})
    v = ins.judge_interference(request(STATIC), read, read.interference[0], CONFIRMED)
    assert not v.usable and not v.clear and "reported gear2 as Other-7" in v.refused[0]


def test_a_component_reported_twice_is_refused_whatever_the_order():
    for rows in ([comp(W, found=False), comp(W)], [comp(W), comp(W, found=False)]):
        with pytest.raises(InspectionError, match="reports gear2 twice"):
            ins.reading_from_data({"schema": 1, "components": [comp(LAYOUT), comp(P)] + rows, "selection": None,
                                   "interference": [check()], "turn": None})


def test_a_component_the_request_did_not_give_refuses_the_check():
    read = reading([check()], components=BOX + (BRACKET,))
    v = ins.judge_interference(request(STATIC), read, read.interference[0], CONFIRMED)
    assert not v.usable and "reported a component bracket (Bracket-1), which the request did not give" in v.refused[0]


def test_an_item_naming_one_component_twice_is_refused():
    with pytest.raises(InspectionError, match="one component twice"):
        reading([check(items=[(("W-1", "W-1"), 1.0)])])


# the request: chosen components and the turn test, validated before anything is sent


@pytest.mark.parametrize("kw, words", [
    (dict(interference=ins.InterferenceRequest(ins.SCOPE_COMPONENTS, components=("gear1", "gear1"))),
     "names gear1 twice"),
    (dict(interference=ins.InterferenceRequest(ins.SCOPE_COMPONENTS, components=("gear1",))), "two or more"),
    (dict(interference=ins.InterferenceRequest(ins.SCOPE_COMPONENTS, components=("layout", "bracket")),
          components=BOX + (BRACKET,)), "include no gear"),
    (dict(components=(LAYOUT, P, replace(W, name="Sub-1/W-1"))), "inside a subassembly"),
    (dict(turn=replace(SESSION_A, drive="W")), "drives W as gear1"),
    (dict(turn=replace(SESSION_A, drive_plane="gear2:plane2")), "is not a plane of gear1"),
    (dict(turn=replace(SESSION_A, gears=("P", "W", "W"), handles=("gear1", "gear2", "gear2"))), "twice"),
    (dict(turn=replace(SESSION_A, gears=("P",))), "one handle per gear"),
    (dict(turn=replace(SESSION_A, step_deg=90.0, drive_turn_deg=90.0)), "less than 90°"),
    (dict(turn=replace(SESSION_A, step_deg=0.0, drive_turn_deg=0.0)), "more than 0°"),
    (dict(turn=replace(SESSION_A, drive_turn_deg=25.0)), "drive turn is not its step"),
    (dict(turn=replace(SESSION_A, expected_deg={"P": 30.0, "W": -12.0})), "not its ratio times"),
    (dict(turn=replace(SESSION_A, ratio={"P": 1.0}, expected_deg={"P": 30.0})), "no ratio or expected turn for W"),
    (dict(turn=replace(SESSION_A, ratio={"P": 2.0, "W": -1.0 / 3.0}, expected_deg={"P": 60.0, "W": -10.0})),
     "not 1"),
    (dict(turn=replace(SESSION_A, tolerance_rad=0.0)), "not above 0"),
    (dict(turn=replace(SESSION_A, step_deg=float("nan"))), "not a finite number"),
])
def test_requests_the_job_reader_would_refuse_are_refused_first(kw, words):
    args = dict(interference=STATIC, turn=SESSION_A, components=BOX)
    args.update(kw)
    with pytest.raises(InspectionError) as exc:
        ins.inspection_request(KEY, DOC, args["components"], interference=args["interference"], turn=args["turn"])
    assert words in str(exc.value)


def test_a_chosen_pair_with_the_layout_part_is_a_check_the_request_takes():
    r = request(ins.InterferenceRequest(ins.SCOPE_COMPONENTS, (ins.AT_STATIC,), ("layout", "gear1")))
    assert r.interference.components == ("layout", "gear1")


# identities: the receipt's must be this assembly's


def test_a_receipt_naming_another_assemblys_components_is_refused():
    other = {**_occ(W), "identity": _ident("gear-W", "document:" + "f" * 32)}
    with pytest.raises(InspectionError, match="cannot be read"):
        ins.names_from_receipt(request(STATIC), {"occurrences": [_occ(P), other]})
    with pytest.raises(InspectionError, match="cannot be read"):
        ins.judge_no_net_change(request(STATIC), _receipt(occurrences=[_occ(P), other]))


# -- peer review (/tmp/gear-m1-inspectpeer.log): each way a bad reading could come back good, held here --------------

SELECTION_BACK = {"before": 3, "clearedForCheck": True, "restored": True, "after": 3}


def _read_data(checks=(), selection=None, turn=None, components=BOX):
    return {"schema": 1, "components": [comp(c) for c in components],
            "selection": {"before": 0, "clearedForCheck": True, "restored": True, "after": 0}
            if selection is None else selection,
            "interference": list(checks), "turn": turn}


# a turn asked for must be read; a turn not asked for must not be


def test_a_turn_asked_for_and_not_read_refuses_the_whole_reading():
    """The review's case: assembly.turn, ``turn: null``, and a static check that reads clear."""
    r = request(STATIC)
    missing = _result(read={"inspection": _read_data([check()], turn=None)})
    with pytest.raises(InspectionError, match="asked for and the reading holds no turn"):
        ins.reading_from_result(missing, r)
    with pytest.raises(InspectionError, match="asked for and the reading holds no turn"):
        ins.judge_inspection(r, ins.reading_from_data(missing.read["inspection"]), CONFIRMED)
    # the trap it closes: the interference verdict alone would say clear
    alone = ins.reading_from_data(missing.read["inspection"])
    assert ins.judge_interference(r, alone, alone.interference[0], CONFIRMED).clear
    # control: the same result with the turn read is taken and judged clear
    whole = _result(read={"inspection": _read_data([check()], turn=turn_read())})
    assert ins.judge_inspection(r, ins.reading_from_result(whole, r), CONFIRMED).ok


def test_an_inspection_request_refuses_a_1_to_6_wheel_with_an_ambiguous_turn():
    test = replace(SESSION_A, ratio={"P": 1.0, "W": -6.0}, expected_deg={"P": 30.0, "W": -180.0})
    with pytest.raises(InspectionError, match="W's expected turn cannot be distinguished"):
        request(STATIC, turn=test)


def test_a_turn_not_asked_for_refuses_the_reading():
    r = request(STATIC, turn=None, components=(P, W))
    extra = jr.parse({"schema": 1, "job": "assembly.edit", "requestKey": KEY, "ok": True,
                      "read": {"inspection": _read_data([check()], turn=turn_read(), components=(P, W))}})
    with pytest.raises(InspectionError, match="did not ask the job to turn the train"):
        ins.reading_from_result(extra, r)
    # control: without the unasked turn the same edit's reading is taken
    clean = jr.parse({"schema": 1, "job": "assembly.edit", "requestKey": KEY, "ok": True,
                      "read": {"inspection": _read_data([check()], components=(P, W))}})
    assert ins.judge_inspection(r, ins.reading_from_result(clean, r), CONFIRMED).ok


def test_interference_not_asked_for_refuses_the_reading():
    r = request(None)
    with pytest.raises(InspectionError, match="asked for none"):
        ins.judge_inspection(r, reading([check()], turn=turn_read()))
    v = ins.judge_inspection(r, reading([], turn=turn_read()))
    assert v.ok and v.interference == () and v.turn.ok


# the user's selection: judged, and never assumed back


@pytest.mark.parametrize("selection, words", [
    ({"before": 3, "clearedForCheck": True, "restored": False, "after": 0},
     "could not put the user's selection back: 3 object(s) were selected before the inspection and 0 after"),
    ({"before": 3, "clearedForCheck": True, "restored": None, "after": 3}, "did not say whether it put"),
    ({"before": 0, "clearedForCheck": True, "restored": None, "after": 0}, "did not say whether it put"),
])
def test_a_selection_not_put_back_fails_the_inspection_though_no_clash_was_found(selection, words):
    """The review's case: restored false, 3 before and 0 after, came back clear=True with no note."""
    read = reading([check()], selection=selection, turn=turn_read())
    v = ins.judge_inspection(request(STATIC), read, CONFIRMED)
    assert v.interference[0].clear and v.turn.ok          # the clash check and the turn are fine
    assert not v.ok and not v.selection.ok and words in v.selection.problems[0]
    assert f"CHECK   {v.selection.problems[0]}" in v.lines()


def test_a_reading_with_no_account_of_the_selection_fails_an_interference_inspection():
    read = ins.reading_from_data(_read_data([check()], turn=turn_read()) | {"selection": None})
    v = ins.judge_inspection(request(STATIC), read, CONFIRMED)
    assert not v.ok and "did not account for the selection" in v.selection.problems[0]


def test_a_selection_said_back_with_other_counts_contradicts_itself():
    with pytest.raises(InspectionError, match="contradicts itself"):
        reading([check()], selection={"before": 3, "clearedForCheck": True, "restored": True, "after": 0})


def test_a_selection_put_back_is_ok_and_says_python_checked_only_the_count():
    v = ins.judge_inspection(request(STATIC), reading([check()], selection=SELECTION_BACK, turn=turn_read()),
                             CONFIRMED)
    assert v.ok and v.selection.ok and v.selection.asked
    assert v.selection.notes == ("The job says it put the user's selection back; 3 object(s) are selected after as "
                                 "before. Python checked the count, not which objects.",)
    empty = ins.judge_inspection(request(STATIC), reading([check()], turn=turn_read()), CONFIRMED)
    assert empty.ok and empty.selection.notes == ("Nothing was selected before the inspection, and nothing is after.",)


def test_a_turn_alone_notes_a_missing_selection_and_fails_one_shown_not_back():
    r = request(None)
    v = ins.judge_inspection(r, ins.reading_from_data(_read_data(turn=turn_read()) | {"selection": None}))
    assert v.ok and not v.selection.asked and "making the turn test's drive selects planes" in v.selection.notes[0]
    off = {"before": 2, "clearedForCheck": False, "restored": None, "after": 0}
    v = ins.judge_inspection(r, reading(selection=off, turn=turn_read()))
    assert not v.ok and "is not as it was: 2 object(s)" in v.selection.problems[0]
    same = {"before": 2, "clearedForCheck": False, "restored": None, "after": 2}
    v = ins.judge_inspection(r, reading(selection=same, turn=turn_read()))
    assert v.ok and "does not show they are the same ones" in v.selection.notes[0]


def test_an_inspection_that_would_leave_the_selection_cleared_is_not_sent():
    with pytest.raises(InspectionError, match="puts the user's selection back"):
        request(ins.InterferenceRequest(ins.SCOPE_ASSEMBLY, (ins.AT_STATIC,), restore_selection=False))
    assert json.loads(request(STATIC).to_text())["inspect"]["interference"]["restoreSelection"] is True


def test_a_chosen_components_inspection_is_ok_only_among_them_and_says_so():
    v = ins.judge_inspection(request(CHOSEN), reading([check(scope=ins.SCOPE_COMPONENTS, selected=("P-1", "W-1"))],
                                                      turn=turn_read()), CONFIRMED)
    assert v.ok and not v.whole_assembly and "other components not checked" in v.lines()[0]
    assert ins.judge_inspection(request(STATIC), reading([check()], turn=turn_read()), CONFIRMED).whole_assembly


# tolerances too loose for the "not told" rule, and the back tolerance


def test_a_turn_tolerance_that_lets_the_reverse_read_right_is_refused():
    """The review's case: at 2° a wheel expected at -179.2° that turned +179.2° read right."""
    loose = replace(SESSION_A, ratio={"P": 1.0, "W": -179.2 / 30.0}, expected_deg={"P": 30.0, "W": -179.2},
                    tolerance_rad=math.radians(2.0))
    # what the rule would have said: the bands meet, and the reverse lands in "right"
    assert abs(ins._wrap(179.2 - -179.2)) <= 2.0 and abs(ins._wrap(2 * -179.2)) > ins.TURN_DISCRIMINATION_DEG
    with pytest.raises(InspectionError, match="toleranceRad"):
        request(STATIC, turn=loose)
    with pytest.raises(InspectionError, match="toleranceRad"):
        ins.judge_turn(loose, reading(turn=turn_read(frames=frames(w_step=179.2))).turn)
    with pytest.raises(InspectionError, match="not under half"):
        ins.turn_status(179.2, -179.2, 2.0)
    # control: just inside the bound, the same wheel turned the reverse way is the wrong way, not right
    tight = replace(loose, tolerance_rad=math.radians(0.49))
    request(STATIC, turn=tight)
    assert ins.turn_status(179.2, -179.2, 0.49) == ins.WRONG_WAY
    v = ins.judge_turn(tight, reading(turn=turn_read(frames=frames(w_step=179.2))).turn)
    assert not v.ok and v.gears[1].status == ins.WRONG_WAY


def test_a_back_tolerance_looser_than_1e9_m_is_refused():
    loose = replace(SESSION_A, back_tolerance_mm=0.01)
    with pytest.raises(InspectionError, match="backToleranceMm"):
        request(STATIC, turn=loose)
    moved = frames()
    moved["gear2"]["back"] = transform(rot_z(0.0), (60.0, 0.005, 5.0))   # 5 µm off: inside 0.01 mm
    with pytest.raises(InspectionError, match="1e-9 m"):
        ins.judge_turn(loose, reading(turn=turn_read(frames=moved)).turn)
    assert ins.MAX_BACK_TOLERANCE_MM == ap.FRAME_TOLERANCE == SESSION_A.back_tolerance_mm
    assert judge(frames=moved).gears[1].back is False                      # control: at 1e-6 mm it is not back


# an option read back twice; a drive angle not read


@pytest.mark.parametrize("twice", [
    [["UseTransform", True], ["UseTransform", False]],
    [["UseTransform", False], ["UseTransform", True]],
])
def test_an_option_read_back_twice_is_refused_whichever_value_comes_last(twice):
    name = findings.INTERFERENCE_OPTIONS[0][0]
    rest = [[n, v] for n, v in findings.INTERFERENCE_OPTIONS if n != name]
    options = [[name, a[1]] for a in twice] + rest
    with pytest.raises(InspectionError, match=f"give {name} twice"):
        reading([check(options=options)])
    # control: once each, as findings gives them, is read and judged usable
    read = reading([check(options=opts())])
    assert ins.judge_interference(request(STATIC), read, read.interference[0], CONFIRMED).usable


@pytest.mark.parametrize("over, unread", [
    (dict(startReadDeg=None), "at the start"),
    (dict(stepReadDeg=None), "after the step"),
    (dict(startReadDeg=None, stepReadDeg=None), "at the start and after the step"),
])
def test_a_drive_angle_not_read_fails_and_is_never_skipped(over, unread):
    v = judge(**over)
    assert not v.ok and v.problems == (f"The drive's angle was not read {unread}, so that the drive was set by the "
                                       "30.000000° step is not shown.",)
    assert judge().ok                                                       # control: both read
