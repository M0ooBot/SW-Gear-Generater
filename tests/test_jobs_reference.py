"""M0's reference build and its comparison (PLAN-MCP §2.7 guards 1 and 4, §5 M0): swcom's call log, which is off by
default, changes nothing a call does, never touches a COM object to describe it, keeps VARIANTs and every repeated call;
probe/csharp/reference.py's gates and evidence; probe/csharp/compare.py's schema, privacy and judgements. No COM."""

import ast
import copy
import importlib.util
import json
import os
import sys

import pytest

from gear_generator import swcom
from gear_generator.gears import base
from gear_generator.swcom import DocInfo

from test_swbuild import FakeSolidWorks

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = os.path.join(REPO, "probe", "csharp")


def _load(name, file):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, os.path.join(PROBE, file))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


compare = _load("m0_compare", "compare.py")
reference = _load("m0_reference", "reference.py")


@pytest.fixture
def log():
    assert swcom.active_call_log() is None
    started = swcom.start_call_log()
    yield started
    swcom.stop_call_log()


# -- fakes of COM objects ---------------------------------------------------------------------------------------------


class Spy:
    """Stands for a late-bound COM object: any attribute it does not have, and every protocol that could reach a
    member (str, repr, bool, len, iteration, comparison, hashing), is counted and refused."""

    def __init__(self):
        object.__setattr__(self, "touched", [])

    def _touch(self, what):
        object.__getattribute__(self, "touched").append(what)
        raise AssertionError(f"the log touched a COM object: {what}")

    def __getattr__(self, name):
        self._touch(f"getattr {name}")

    def __str__(self):
        self._touch("str")

    def __repr__(self):
        self._touch("repr")

    def __bool__(self):
        self._touch("bool")

    def __len__(self):
        self._touch("len")

    def __iter__(self):
        self._touch("iter")

    def __eq__(self, other):
        self._touch("eq")

    def __hash__(self):
        self._touch("hash")


class FakeVariant:
    """pywin32's VARIANT, as far as the log reads it: ``varianttype`` and ``value``."""

    def __init__(self, vt, value):
        self.varianttype = vt
        self.value = value


VT_I4, VT_DISPATCH, VT_BYREF = 3, 9, 0x4000


class Doc:
    def __init__(self, title="Part9", calls=None):
        self._title = title
        self.calls = [] if calls is None else calls

    @property
    def GetTitle(self):  # noqa: N802 - a COM member's name; late binding reads it as a property
        self.calls.append("GetTitle")
        return self._title

    def SelectByID2(self, *args):  # noqa: N802
        self.calls.append(("SelectByID2", args))
        return True

    def ActivateDoc3(self, title, silent, option, errors):  # noqa: N802
        self.calls.append("ActivateDoc3")
        errors.value = 7                     # SolidWorks writes the by-reference out parameter
        return Spy()

    def GetSaveFlag(self):  # noqa: N802 - a method late binding hands back (W9d M1)
        self.calls.append("GetSaveFlag")
        return False


# -- the call log in swcom --------------------------------------------------------------------------------------------


def test_the_log_is_off_by_default_and_a_call_is_as_before():
    doc = Doc()
    assert swcom.active_call_log() is None
    assert swcom.call(doc, "GetTitle") == "Part9"
    assert swcom.call(doc, "SelectByID2", "Plane1", "PLANE", 0.0) is True
    assert swcom.active_call_log() is None and doc.calls == ["GetTitle", ("SelectByID2", ("Plane1", "PLANE", 0.0))]


def test_a_call_is_one_entry_with_its_member_arguments_result_and_time(log):
    doc = Doc()
    assert swcom.call(doc, "SelectByID2", "Plane1", "PLANE", 0.0, 0.0, 0.0, False, 0, None, 0) is True
    [entry] = log.entries
    assert entry["seq"] == 1 and entry["op"] == "invoke" and entry["member"] == "SelectByID2"
    assert entry["args"] == ["Plane1", "PLANE", 0.0, 0.0, 0.0, False, 0, None, 0]
    assert entry["result"] is True and entry["error"] is None and entry["ms"] >= 0
    assert entry["python"] == {"via": "call"}
    assert doc.calls == [("SelectByID2", ("Plane1", "PLANE", 0.0, 0.0, 0.0, False, 0, None, 0))]


def test_every_repeated_call_is_its_own_entry(log):
    doc = Doc()
    for _ in range(3):
        swcom.call(doc, "GetTitle")
    assert [(e["seq"], e["member"]) for e in log.entries] == [(1, "GetTitle"), (2, "GetTitle"), (3, "GetTitle")]
    assert doc.calls == ["GetTitle"] * 3


def test_a_read_is_one_entry_whether_it_was_a_property_or_a_method(log):
    doc = Doc()
    assert swcom._read(doc, "GetTitle") == "Part9"
    assert swcom._read(doc, "GetSaveFlag") is False
    assert doc.calls == ["GetTitle", "GetSaveFlag"]              # the method invoked once, not twice
    assert [(e["member"], e["python"]) for e in log.entries] == [
        ("GetTitle", {"via": "read", "form": "property"}), ("GetSaveFlag", {"via": "read", "form": "method"})]
    assert log.entries[1]["result"] is False


def test_a_read_under_a_probes_own_wrapped_call_is_still_one_entry(log, monkeypatch):
    raw = swcom.call
    seen = []

    def traced(obj, name, *args):                                # as probe/workbook_assembly_check.py wraps it
        seen.append(name)
        return raw(obj, name, *args)
    monkeypatch.setattr(swcom, "call", traced)
    assert swcom._read(Doc(), "GetSaveFlag") is False
    assert seen == ["GetSaveFlag"] and [e["member"] for e in log.entries] == ["GetSaveFlag"]


def test_a_zero_argument_call_that_hands_back_a_method_is_marked_unbound(log):
    swcom.call(Doc(), "GetSaveFlag")
    assert log.entries[0]["python"] == {"via": "call", "form": "unbound"}


def test_a_com_object_is_described_by_its_type_and_never_touched(log):
    spy, doc = Spy(), Doc()
    got = swcom.call(doc, "SelectByID2", spy, [spy, (1, spy)])
    assert got is True
    assert log.entries[0]["args"] == [{"object": "Spy"}, [{"object": "Spy"}, [1, {"object": "Spy"}]]]

    class Owner:
        Child = spy
    assert swcom.call(Owner(), "Child") is spy                     # passed back untouched, the same object
    assert log.entries[1]["result"] == {"object": "Spy"}
    assert object.__getattribute__(spy, "touched") == []


def test_variants_keep_their_type_and_a_by_reference_out_is_read_after_the_call(log, monkeypatch):
    monkeypatch.setattr(swcom, "VARIANT", FakeVariant)
    null = FakeVariant(VT_DISPATCH, None)
    errors = FakeVariant(VT_BYREF | VT_I4, -1)
    swcom.call(Doc(), "ActivateDoc3", "Part9", False, 0, errors)
    swcom.call(Doc(), "SelectByID2", null)
    first, second = log.entries
    assert first["args"][3] == {"variant": "VT_I4", "byref": True, "value": -1}      # as passed, before the call
    assert first["out"] == {"3": 7}                                                   # as SolidWorks left it
    assert first["result"] == {"object": "Spy"}
    assert second["args"] == [{"variant": "VT_DISPATCH", "byref": False, "value": None}] and "out" not in second


def test_odd_values_are_kept_as_plain_data(log):
    swcom.call(Doc(), "SelectByID2", float("nan"), float("-inf"), b"\x01\xff", (1.5, [2, (3,)]))
    assert log.entries[0]["args"] == [{"float": "nan"}, {"float": "-inf"}, {"bytes": "01ff"}, [1.5, [2, [3]]]]
    json.dumps(log.entries, allow_nan=False)


def test_a_value_nested_too_deep_is_cut_and_the_log_says_it_is_incomplete(log):
    deep = 1
    for _ in range(20):
        deep = [deep]
    swcom.call(Doc(), "SelectByID2", deep)
    assert not log.complete and "cut" in json.dumps(log.entries)


class com_error(Exception):  # noqa: N801 - pywin32's name
    pass


class Raising:
    def __init__(self, error):
        self.error = error

    def SaveAs3(self, *args):  # noqa: N802
        raise self.error


def test_an_error_is_logged_and_raised_as_before(log, monkeypatch):
    monkeypatch.setattr(swcom, "_COM_ERRORS", (com_error,))
    failed = com_error(-2147352567, "Exception occurred.", (0, "SolidWorks", "Bad argument", None, 0, 0), 3)
    with pytest.raises(swcom.ComError) as raised:
        swcom.call(Raising(failed), "SaveAs3", 0)
    assert raised.value.__cause__ is failed
    error = log.entries[0]["error"]
    assert error == {"type": "ComError", "text": str(raised.value), "hresult": "0x80020009"}
    other = ZeroDivisionError("no")
    with pytest.raises(ZeroDivisionError) as raised_other:
        swcom.call(Raising(other), "SaveAs3", 0)
    assert raised_other.value is other and log.entries[1]["error"] == {"type": "ZeroDivisionError", "text": "no"}
    swcom.CONNECTION.lost = False


def test_puts_are_logged_with_the_value_and_an_indexed_puts_index(log, monkeypatch):
    class Feature:
        pass

    feature = Feature()
    swcom._put(feature, "Name", "Blank")
    assert feature.Name == "Blank"

    invoked = []

    class Ole:
        def GetIDsOfNames(self, name):  # noqa: N802
            return 7

        def Invoke(self, *args):  # noqa: N802
            invoked.append(args)

    class Manager:
        _oleobj_ = Ole()

    class PyCom:
        DISPATCH_PROPERTYPUT = 4
    monkeypatch.setattr(swcom, "pythoncom", PyCom)
    swcom._put_indexed(Manager(), "Equation", 3, '"No. of Teeth"= 40')
    assert invoked == [(7, 0, 4, False, 3, '"No. of Teeth"= 40')]          # once, as before
    assert [(e["op"], e["member"], e.get("index"), e["args"], e["python"]["via"]) for e in log.entries] == [
        ("put", "Name", None, ["Blank"], "put"), ("put", "Equation", 3, ['"No. of Teeth"= 40'], "put_indexed")]
    assert all("result" not in e for e in log.entries)


def test_paused_phases_stop_and_one_log_at_a_time(log):
    doc = Doc()
    log.phase = "build"
    swcom.call(doc, "GetTitle")
    with log.paused():
        swcom.call(doc, "GetTitle")
        swcom._read(doc, "GetSaveFlag")
    assert [e["phase"] for e in log.entries] == ["build"]
    with pytest.raises(RuntimeError):
        swcom.start_call_log()
    assert swcom.stop_call_log() is log
    swcom.call(doc, "GetTitle")
    assert len(log.entries) == 1
    assert swcom.start_call_log() is not log                      # the fixture's stop ends this one


def _raw_com_members():
    """Every Session member whose body reaches COM other than through call, _read, _put or _put_indexed: a
    capitalised method called, or a capitalised attribute set, on anything but a module the file imports."""
    tree = ast.parse(open(swcom.__file__, encoding="utf-8").read())
    session = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Session")
    modules = {"findings", "pythoncom", "_dynamic", "math", "os", "re", "time", "threading", "queue", "sys", "comerr",
               "contextlib", "datetime"}
    found = set()
    for member in session.body:
        if not isinstance(member, ast.FunctionDef):
            continue
        for node in ast.walk(member):
            if isinstance(node, ast.Attribute) and node.attr[:1].isupper() and not node.attr.isupper():
                root = node.value
                while isinstance(root, ast.Attribute):
                    root = root.value
                if isinstance(root, ast.Name) and root.id in modules:
                    continue
                if isinstance(root, ast.Name) and root.id == "self" and node.value is root:
                    continue
                found.add(member.name)
            # a member reached by name: getattr(spec, "Error", 0), hasattr(raw, "ArrayData"), setattr(...)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id in ("getattr", "hasattr", "setattr") and len(node.args) >= 2 \
                    and isinstance(node.args[1], ast.Constant) and str(node.args[1].value)[:1].isupper() \
                    and not (isinstance(node.args[0], ast.Name) and node.args[0].id in modules):
                found.add(member.name)
    return found


def test_the_untraced_list_is_every_session_member_that_reaches_com_by_itself():
    assert _raw_com_members() == set(swcom.CALL_LOG_UNTRACED)
    assert all(hasattr(swcom.Session, name) for name in swcom.CALL_LOG_UNTRACED)


# -- reference.py ---------------------------------------------------------------------------------------------------


def test_the_reference_plan_makes_a_new_part_and_never_saves():
    spec = reference.reference_spec()
    assert (spec.kind, spec.module, spec.teeth, spec.bore, spec.process) == ("spur", "1.5", "25", "10", "machined")
    plan = reference.reference_plan(spec)
    assert isinstance(plan.ops[0], base.NewPart) and plan.ops[0].template == "" and plan.path == ""
    assert not any(isinstance(op, (base.SaveAs, base.NewAssembly)) for op in plan.ops) and not plan.check()
    assert reference.sketch_names(plan) == ["Blank Sketch", "Tooth Space Sketch", "Bore Sketch"]
    digest = compare.plan_digest(plan.ops)
    assert digest == compare.plan_digest(plan.ops + (base.SaveAs("C:\\x.SLDPRT"),))      # a SaveAs is not sent
    assert digest == compare.plan_digest(reference.reference_plan(reference.reference_spec()).ops)
    assert digest != compare.plan_digest(plan.ops[:-1])


IDLE = {"schema": 1, "running": None, "writeChange": None, "studyWriteChange": None, "pendingConfirmation": None,
        "currentWrite": None, "lastCallAt": "2026-12-01T10:00:00Z", "solidWorks": {"dialog": None,
                                                                                  "notResponding": False}}


@pytest.mark.parametrize("change, said", [
    ({"running": {"id": "j1", "tool": "sw_query"}}, "running"),
    ({"writeChange": {"id": "c1"}}, "writeChange"),
    ({"studyWriteChange": {"id": "c2"}}, "studyWriteChange"),
    ({"pendingConfirmation": {}}, "pendingConfirmation"),
    ({"solidWorks": {"dialog": {"title": "x"}}}, "dialog"),
    ({"solidWorks": {"notResponding": True}}, "not responding"),
    ({"schema": 2}, "schema"),
])
def test_sw_agent_must_be_idle(change, said):
    assert reference.idle_reasons(IDLE, False) == []
    busy = dict(IDLE, **change)
    why = reference.idle_reasons(busy, True)                       # a file is judged whatever is said
    assert why and said in " ".join(why)


def test_no_status_file_is_refused_unless_the_bridge_is_said_not_to_run():
    assert reference.idle_reasons(None, False) and reference.idle_reasons(None, True) == []
    assert reference.default_status_path({"LOCALAPPDATA": "C:\\L"}).endswith("status.json")
    assert reference.default_status_path({}) is None


def test_a_call_through_sw_agent_during_the_run_fails_it():
    quiet = reference.sw_agent_record(IDLE, dict(IDLE), False)
    assert quiet["idleBefore"] and quiet["idleAfter"] and quiet["quietThroughout"] and quiet["why"] == []
    moved = reference.sw_agent_record(IDLE, dict(IDLE, lastCallAt="2026-12-01T10:05:00Z"), False)
    assert not moved["quietThroughout"] and not moved["idleAfter"]
    appeared = reference.sw_agent_record(None, IDLE, True)
    assert not appeared["idleAfter"]


def test_the_host_is_judged_by_placeholder_only():
    before = [("Secret Bracket.SLDPRT", "C:\\Users\\someone\\Secret Bracket.SLDPRT", False), ("Part2", "", True)]
    same = reference.judge_host(before, before + [("Part3", "", True)], "Part3", False)
    assert same == {"openDocumentsBefore": 2, "openDocumentsAfter": 3, "othersUnchanged": True, "changes": []}
    closed = reference.judge_host(before, before, "Part3", True)
    assert closed["othersUnchanged"]
    changed = reference.judge_host(before, [before[0][:2] + (True,), ("Part3", "", True)], "Part3", False)
    assert not changed["othersUnchanged"]
    text = json.dumps(changed)
    assert "<user document 1>'s save flag went from False to True" in text and "<user document 2> is no longer open" \
        in text and "Secret" not in text and "someone" not in text


class App:
    def __init__(self):
        self.toggle = True

    def GetUserPreferenceToggle(self, which):  # noqa: N802
        return self.toggle


class HostDoc:
    def __init__(self, title, path, flag):
        self.GetTitle, self.GetPathName, self.GetSaveFlag = title, path, flag


class ReferenceFake(FakeSolidWorks):
    """FakeSolidWorks with what the reference reads besides the build: the disposable session's documents, the
    dimension-dialog preference, the title, the bodies and the volume."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._app = App()
        self.host = []
        self.made_title = ""
        self.path_now = ""

    def new_part(self, template=""):
        info = super().new_part(template)
        self.made_title = info.title
        self.host.append(HostDoc(info.title, "", True))
        return info

    def set_rebuild_suppressed(self, suppressed):
        super().set_rebuild_suppressed(suppressed)
        swcom._put_plain(self._app, "CommandInProgress", bool(suppressed), "Session.set_rebuild_suppressed")

    def _walk_documents(self):
        return list(self.host)

    def document_title(self):
        return self.made_title

    def document_path(self):
        return self.path_now

    def solid_body_count(self):
        return 1

    def volume_mm3(self):
        return 12345.5

    def close_document(self, title):
        super().close_document(title)
        self.host = [d for d in self.host if d.GetTitle != title]


def _reference_run(fake, close=False):
    plan = reference.reference_plan(reference.reference_spec())
    log = swcom.start_call_log()
    try:
        job = reference.run_reference(fake, plan, log, close=close)
    finally:
        swcom.stop_call_log()
    agent = reference.sw_agent_record(IDLE, dict(IDLE), False)
    return reference.evidence(reference.reference_spec(), plan, "34.0.0", job, log, agent), job, log


def test_a_reference_run_on_the_fake_makes_one_part_saves_nothing_and_edits_only_it():
    fake = ReferenceFake()
    data, job, log = _reference_run(fake)
    names = [c[0] for c in fake.calls]
    assert names.count("new_part") == 1 and "save_as" not in names and "open_document" not in names
    assert ("set_global_variable", ("No. of Teeth", "40")) in fake.calls
    assert job["result"].ok and job["title"] == "Part1" and data["document"] == {
        "title": "Part1", "path": "", "saved": False, "closedAfter": False}
    assert data["host"]["othersUnchanged"] and data["host"]["openDocumentsAfter"] == 1
    puts = [e for e in data["callLog"]["phases"]["build"] if e["member"] == "CommandInProgress"]
    assert [p["args"] for p in puts] == [[True], [False]]          # the rebuild hold, logged by _put_plain
    assert all(p["python"] == {"via": "Session.set_rebuild_suppressed"} for p in puts)
    assert data["callLog"]["untracedReached"] == [] and data["teethEdit"]["rebuilt"] is True
    assert data["preference"] == {"inputDimValOnCreate": {"before": True, "after": True}}
    # the fake answers every global as 0.0, so the evidence is complete in shape and the comparison judges values
    assert compare.evidence_problems(compare.redact(data), compare.PYTHON) == [] and data["complete"]
    written = json.dumps(compare.redact(data))
    assert "Secret" not in written and "someone" not in written


def test_closing_takes_only_the_new_part_by_its_title():
    fake = ReferenceFake()
    data, _, _ = _reference_run(fake, close=True)
    assert ("close_document", ("Part1",)) in fake.calls and data["document"]["closedAfter"]
    assert fake.host == [] and data["host"]["othersUnchanged"]


def test_a_build_document_that_is_not_the_new_untitled_part_is_neither_read_nor_edited():
    fake = ReferenceFake()
    fake.path_now = "C:\\Users\\someone\\Secret Bracket.SLDPRT"
    data, job, _ = _reference_run(fake, close=True)
    assert not any(c[0] in ("set_global_variable", "close_document") for c in fake.calls)
    assert not data["complete"] and "read" not in job and data["teethEdit"] is None
    assert any("not a new, untitled part" in p for p in data["problems"])


def test_a_failed_read_keeps_what_was_read_and_says_where_it_stopped():
    fake = ReferenceFake()

    def broken():
        raise swcom.SolidWorksError("Volume would not come.")
    fake.volume_mm3 = broken
    data, job, _ = _reference_run(fake)
    assert not data["complete"] and any("readback step stopped: Volume would not come." in p
                                        for p in data["problems"])
    assert not any(c[0] == "set_global_variable" for c in fake.calls)


def test_an_untraced_member_reached_makes_the_log_incomplete_and_still_runs():
    log = swcom.CallLog()

    class Session:
        def __init__(self):
            self.deleted = []

        def delete_mate(self, handle):
            self.deleted.append(handle)

    session = Session()
    reference.watch_untraced(session, log)
    session.delete_mate("m")
    session.delete_mate("n")
    assert session.deleted == ["m", "n"]
    assert log.untraced_reached == ["delete_mate"] and not log.complete


def test_a_plain_put_is_logged_and_raises_untouched_as_the_assignment_did(log, monkeypatch):
    class App:
        pass

    app = App()
    swcom._put_plain(app, "CommandInProgress", True, "Session.set_rebuild_suppressed")
    assert app.CommandInProgress is True
    assert [(e["op"], e["member"], e["args"], e["python"]) for e in log.entries] == [
        ("put", "CommandInProgress", [True], {"via": "Session.set_rebuild_suppressed"})]
    monkeypatch.setattr(swcom, "_COM_ERRORS", (com_error,))
    refused = com_error(-2147418111, "Call was rejected by callee.", None, None)

    class Refusing:
        def __setattr__(self, name, value):
            raise refused
    with pytest.raises(com_error) as raised:                     # not turned into a ComError: as before
        swcom._put_plain(Refusing(), "Name", "Width", "Session._name_dimension_by_value")
    assert raised.value is refused and log.entries[1]["error"]["type"] == "com_error"
    swcom.stop_call_log()
    swcom._put_plain(app, "CommandInProgress", False, "Session.set_rebuild_suppressed")     # off: just the assignment
    assert app.CommandInProgress is False and len(log.entries) == 2
    swcom.start_call_log()                                       # the fixture's stop ends this one


def test_evidence_is_written_redacted_and_never_over_a_file(tmp_path):
    fake = ReferenceFake()
    data, _, _ = _reference_run(fake)
    data["callLog"]["phases"]["build"][0]["args"] = ["C:\\ProgramData\\SOLIDWORKS\\templates\\Part.prtdot"]
    path = reference.write_evidence(str(tmp_path), data, "34.0.0")
    text = open(path, encoding="utf-8").read()
    assert "ProgramData" not in text and '"ext": ".prtdot"' in text
    with pytest.raises(FileExistsError):
        compare.write_new(path, data)


# -- compare.py -------------------------------------------------------------------------------------------------------


def _entry(seq, member, args=(), op="invoke", **extra):
    return {"seq": seq, "phase": "build", "op": op, "member": member, "args": list(args), "error": None, "ms": 0.1,
            **extra}


EQUATIONS = [{"text": '"Module"= 1.5', "value": 1.5}, {"text": '"No. of Teeth"= 25', "value": 25.0}]
EDITED = [{"text": '"Module"= 1.5', "value": 1.5}, {"text": '"No. of Teeth"= 40', "value": 40.0}]
SKETCHES = [{"name": "Blank Sketch", "status": 3}, {"name": "Tooth Space Sketch", "status": 3}]


def evidence_of(side, title="Part1"):
    data = {
        "schema": compare.EVIDENCE_SCHEMA, "schemaVersion": 1, "side": side, "complete": True, "problems": [],
        "createdAt": "2026-12-01T10:00:00+00:00",
        "tool": {"name": "x", "gearGenerator": "0.3.2", "commit": None},
        "solidworks": {"revision": "34.0.0"},
        "spec": {"kind": "spur", "module": "1.5", "teeth": "25"},
        "plan": {"kind": "spur", "recipe": "A", "opCount": 82, "sha256": "a" * 64},
        "document": {"title": title, "path": "", "saved": False},
        "build": {"ok": True, "rebuilt": True, "trig": "degrees", "failures": [], "stoppedAt": ""},
        "equations": copy.deepcopy(EQUATIONS),
        "features": [{"name": "Front Plane", "type": "RefPlane"}, {"name": "Blank", "type": "Extrusion"}],
        "featureErrors": [],
        "sketches": copy.deepcopy(SKETCHES),
        "bodies": 1, "volumeMm3": 8123.4,
        "teethEdit": {"global": "No. of Teeth", "from": "25", "to": "40", "method": "api", "valueRead": 40.0,
                      "rebuilt": True, "featureErrors": [], "sketches": copy.deepcopy(SKETCHES), "bodies": 1,
                      "volumeMm3": 9000.0, "equations": copy.deepcopy(EDITED)},
        "callLog": {"format": 1, "complete": True, "problems": [], "untracedReached": [], "phases": {"build": [
            _entry(1, "NewDocument", [{"path": "<redacted>", "ext": ".prtdot"}, 0, 0.0, 0.0]),
            _entry(2, "GetTitle"),
            _entry(3, "SelectByID2", [f"Plane1@{title}", "PLANE", 0.0]),
            _entry(4, "Name", ["Blank"], op="put"),
        ]}},
        "timings": {"buildSeconds": 10.0},
        "preference": {"inputDimValOnCreate": {"before": True, "after": True}},
        "host": {"openDocumentsBefore": 1, "openDocumentsAfter": 2, "othersUnchanged": True, "changes": []},
    }
    if side == compare.PYTHON:
        data["swAgent"] = {"checked": "status-file", "idleBefore": True, "idleAfter": True, "quietThroughout": True,
                           "why": []}
    else:
        data["document"]["title"] = title
        data["teethEdit"].update(method="by hand", operatorAttested=True)
        data["timings"]["runs"] = [{"run": "first", "compileSeconds": 3.0, "buildSeconds": 9.0, "bridgeSeconds": 15.0},
                                   {"run": "repeat", "compileSeconds": 0.1, "buildSeconds": 9.0, "bridgeSeconds": 12.0}]
        data["snippet"] = {"characters": 52000, "limit": 65536}
    return data


def rules(*items):
    return {"schema": compare.DIFFERENCES_SCHEMA, "schemaVersion": 1, "rules": list(items)}


@pytest.mark.parametrize("method, attested", [("api", True), ("by hand", False), ("by hand", None)])
def test_a_csharp_read_requires_confirmation_of_the_manual_edit(method, attested):
    data = evidence_of(compare.CSHARP)
    data["teethEdit"].update(method=method, operatorAttested=attested)
    assert any("operator has not confirmed" in p for p in compare.evidence_problems(data, compare.CSHARP))


def rule(identifier, kind, member, count=1, op="invoke", **extra):
    return {"id": identifier, "kind": kind, "op": op, "member": member, "count": count,
            "reason": "Early binding reads this differently, as probe C1 found.", "evidence": "probe C1", **extra}


def pair():
    return evidence_of(compare.PYTHON, "Part1"), evidence_of(compare.CSHARP, "Part4")


def test_two_matching_builds_are_equivalent_with_each_sides_title_set_aside():
    python, csharp = pair()
    report = compare.compare(python, csharp, rules())
    assert report["verdict"] == "equivalent" and report["ok"] and not report["stopAndAsk"], report
    assert report["callLog"]["aligned"] == 4 and report["callLog"]["unexplained"] == []
    assert {c["id"] for c in report["checks"]} >= {"equations", "features", "sketches", "bodies", "volume",
                                                    "teeth-edit", "call-log", "same-spec", "same-plan"}


@pytest.mark.parametrize("side, damage, said", [
    ("python", lambda d: d.pop("equations"), "equations"),
    ("python", lambda d: d.update(complete=False, problems=["the edit stopped"]), "incomplete"),
    ("python", lambda d: d["callLog"].update(untracedReached=["fix_component"]), "outside the call log"),
    ("python", lambda d: d["callLog"].update(complete=False, problems=["cut"]), "callLog is incomplete"),
    ("python", lambda d: d["callLog"]["phases"].update(build=[]), "build is missing or empty"),
    ("python", lambda d: d["callLog"]["phases"]["build"][1].pop("error"), "error is missing"),
    ("python", lambda d: d["callLog"]["phases"]["build"][1].update(seq=1), "seq"),
    ("python", lambda d: d.update(teethEdit=None), "teethEdit"),
    ("python", lambda d: d["teethEdit"].pop("volumeMm3"), "teethEdit"),
    ("python", lambda d: d["swAgent"].update(quietThroughout=False), "SW-Agent"),
    ("python", lambda d: d["document"].update(saved=True), "unsaved"),
    ("python", lambda d: d["host"].update(othersUnchanged=False, changes=["<user document 1> is no longer open"]),
     "<user document 1>"),
    ("python", lambda d: d["preference"]["inputDimValOnCreate"].update(after=False), "left changed"),
    ("python", lambda d: d["build"].update(ok=False), "clean"),
    ("python", lambda d: d["equations"].append({"text": "C:\\Users\\someone\\x.txt", "value": 1.0}), "redact"),
    ("csharp", lambda d: d["timings"]["runs"].pop(), "repeat"),
    ("csharp", lambda d: d.pop("snippet"), "snippet"),
    ("csharp", lambda d: d["snippet"].update(characters=70000), "over 65536"),
    ("csharp", lambda d: d.update(side="python-reference"), "side"),
])
def test_missing_or_partial_evidence_is_never_compared(side, damage, said):
    python, csharp = pair()
    damage(python if side == "python" else csharp)
    report = compare.compare(python, csharp, rules())
    assert report["verdict"] == "incomplete-evidence" and not report["ok"] and report["checks"] == []
    assert said in " ".join(report["evidenceProblems"][side])


def test_a_differences_file_without_reasons_or_counts_is_refused():
    python, csharp = pair()
    bad = rules({"id": "x", "kind": "python-only", "op": "invoke", "member": "GetTitle", "count": 0, "reason": "",
                 "evidence": ""})
    report = compare.compare(python, csharp, bad)
    assert report["verdict"] == "incomplete-evidence"
    assert {"count", "reason", "evidence"} <= {w for p in report["evidenceProblems"]["differences"]
                                               for w in ("count", "reason", "evidence") if w in p}


@pytest.mark.parametrize("damage, check", [
    (lambda d: d["equations"][1].update(text='"No. of Teeth" = 25'), "equations"),
    (lambda d: d["equations"][1].update(value=25.001), "equations"),
    (lambda d: d["equations"].pop(), "equations"),
    (lambda d: d["features"].reverse(), "features"),
    (lambda d: d["features"][1].update(type="Cut"), "features"),
    (lambda d: d["sketches"][0].update(status=2), "sketches"),
    (lambda d: d.update(bodies=2), "bodies"),
    (lambda d: d.update(volumeMm3=8123.5), "volume"),
    (lambda d: d["featureErrors"].append({"name": "Blank", "code": 1}), "feature-errors"),
    (lambda d: d["teethEdit"].update(rebuilt=False), "teeth-edit"),
    (lambda d: d["teethEdit"].update(valueRead=25.0), "teeth-edit"),
    (lambda d: d["teethEdit"]["sketches"][1].update(status=4), "teeth-edit"),
    (lambda d: d["teethEdit"].update(volumeMm3=9000.1), "teeth-edit"),
    (lambda d: d.update(spec={"kind": "spur", "teeth": "26"}), "same-spec"),
    (lambda d: d["plan"].update(sha256="b" * 64), "same-plan"),
    (lambda d: d["solidworks"].update(revision="32.5.0"), "same-solidworks"),
    (lambda d: d["build"].update(trig="radians"), "same-trig"),
])
def test_each_difference_in_the_part_fails_its_check(damage, check):
    python, csharp = pair()
    damage(csharp)
    report = compare.compare(python, csharp, rules())
    failed = [c["id"] for c in report["checks"] if not c["ok"]]
    assert report["verdict"] == "not-equivalent" and failed == [check], report["checks"]


def test_a_volume_within_tolerance_passes():
    python, csharp = pair()
    csharp["volumeMm3"] = 8123.4 * (1 + 5e-7)
    assert compare.compare(python, csharp, rules())["ok"]


def test_an_extra_or_repeated_call_must_be_explained_with_its_exact_count():
    python, csharp = pair()
    python["callLog"]["phases"]["build"].insert(2, _entry(3, "GetTitle"))
    for i, e in enumerate(python["callLog"]["phases"]["build"], start=1):
        e["seq"] = i
    report = compare.compare(python, csharp, rules())
    [extra] = report["callLog"]["unexplained"]                   # one of the two GetTitles, whichever aligned
    assert not report["ok"] and extra["python"]["member"] == "GetTitle" and set(extra) == {"python"}
    assert compare.compare(python, csharp, rules(rule("t", "python-only", "GetTitle")))["ok"]
    two = compare.compare(python, csharp, rules(rule("t", "python-only", "GetTitle", count=2)))
    assert not two["ok"] and two["callLog"]["rules"] == [{"id": "t", "count": 2, "found": 1, "ok": False}]
    wrong_side = compare.compare(python, csharp, rules(rule("t", "csharp-only", "GetTitle")))
    assert not wrong_side["ok"]


def test_a_csharp_only_call_and_a_renamed_member():
    python, csharp = pair()
    csharp["callLog"]["phases"]["build"][1] = _entry(2, "get_Title")
    report = compare.compare(python, csharp, rules())
    assert not report["ok"] and len(report["callLog"]["unexplained"]) == 2
    renamed = {"id": "r", "kind": "renamed", "python": {"op": "invoke", "member": "GetTitle"},
               "csharp": {"op": "invoke", "member": "get_Title"}, "count": 1,
               "reason": "The interop names the property accessor.", "evidence": "probe C2"}
    assert compare.compare(python, csharp, rules(renamed))["ok"]
    csharp["callLog"]["phases"]["build"].append(_entry(5, "CommandInProgress", [True], op="put"))
    assert compare.compare(python, csharp, rules(renamed, rule("b", "csharp-only", "CommandInProgress",
                                                                  op="put")))["ok"]


def test_arguments_are_compared_after_documented_normalisation():
    python, csharp = pair()
    log_py, log_cs = python["callLog"]["phases"]["build"], csharp["callLog"]["phases"]["build"]
    log_py[2]["args"][2] = {"variant": "VT_R8", "byref": False, "value": 0.0}       # a typed argument
    log_py[0]["args"][1] = {"variant": "VT_I4", "byref": False, "value": 0}
    log_cs[2]["args"].append({"object": "IFeature"})
    log_py[2]["args"].append({"object": "CDispatch"})
    report = compare.compare(python, csharp, rules())
    assert report["ok"], report["callLog"]
    assert report["callLog"]["normalised"]["variantsUnwrapped"] == 2
    assert report["callLog"]["normalised"]["objectsTakenAsEqual"] == 1
    log_cs[2]["args"][2] = 0.5
    bad = compare.compare(python, csharp, rules())
    assert bad["callLog"]["unexplained"] == [{"python": {"seq": 3, "op": "invoke", "member": "SelectByID2"},
                                              "csharp": {"seq": 3, "op": "invoke", "member": "SelectByID2"},
                                              "differing": ["2"]}]
    assert compare.compare(python, csharp, rules(rule("a", "arguments", "SelectByID2", argIndexes=[2])))["ok"]
    assert not compare.compare(python, csharp, rules(rule("a", "arguments", "SelectByID2", argIndexes=[0])))["ok"]
    log_cs[2]["args"][2] = True                              # a bool is not the number 1 or 0
    log_py[2]["args"][2] = 1
    assert not compare.compare(python, csharp, rules())["ok"]


def test_by_reference_outs_are_compared():
    python, csharp = pair()
    python["callLog"]["phases"]["build"][1]["out"] = {"3": 0}
    csharp["callLog"]["phases"]["build"][1]["out"] = {"3": 1}
    report = compare.compare(python, csharp, rules())
    assert report["callLog"]["unexplained"][0]["differing"] == ["out:3"]


def test_decision_eight_says_stop_and_ask_when_the_bridge_is_too_slow():
    python, csharp = pair()
    report = compare.compare(python, csharp, rules())
    assert [j["stopAndAsk"] for j in report["timings"]["judged"]] == [False, False]
    csharp["timings"]["runs"][0]["bridgeSeconds"] = 20.5                          # more than twice 10 s
    assert compare.compare(python, csharp, rules())["stopAndAsk"]
    python["timings"]["buildSeconds"], csharp["timings"]["runs"][0]["bridgeSeconds"] = 100.0, 161.0
    assert compare.compare(python, csharp, rules())["stopAndAsk"]                # a minute longer, under twice


def test_redaction_takes_out_every_kind_of_path():
    assert compare.redact("C:\\ProgramData\\SOLIDWORKS\\templates\\Part.prtdot") == {"path": "<redacted>",
                                                                                     "ext": ".prtdot"}
    assert compare.redact("\\\\wsl.localhost\\Ubuntu\\home\\x\\a.json") == {"path": "<redacted>", "ext": ".json"}
    assert compare.redact("There is no part template at C:\\Users\\x\\Part.prtdot.") == \
        "There is no part template at <path>"
    assert compare.redact({"a": ["/home/x/y.py", "Plane1@Part1", '"Module"= 1.5']}) == {
        "a": [{"path": "<redacted>", "ext": ".py"}, "Plane1@Part1", '"Module"= 1.5']}
    assert compare.unredacted_paths({"k": ["fine", "D:/x"]}) == ["$.k[1]"]


def test_the_command_line_writes_a_redacted_report_once_and_exits_by_verdict(tmp_path):
    python, csharp = pair()
    paths = {}
    for name, data in (("py", python), ("cs", csharp), ("diff", rules())):
        paths[name] = str(tmp_path / f"{name}.json")
        with open(paths[name], "w", encoding="utf-8") as handle:
            json.dump(data, handle)
    out = str(tmp_path / "report.json")
    assert compare.main([paths["py"], paths["cs"], "--differences", paths["diff"], "--out", out]) == compare.EXIT_OK
    report = json.load(open(out, encoding="utf-8"))
    assert report["verdict"] == "equivalent" and report["inputs"]["python"]["side"] == compare.PYTHON
    assert str(tmp_path) not in open(out, encoding="utf-8").read()
    assert compare.main([paths["py"], paths["cs"], "--differences", paths["diff"], "--out", out]) == compare.EXIT_USAGE
    csharp["timings"]["runs"][1]["bridgeSeconds"] = 80.0
    with open(paths["cs"], "w", encoding="utf-8") as handle:
        json.dump(csharp, handle)
    assert compare.main([paths["py"], paths["cs"], "--differences", paths["diff"], "--out",
                         str(tmp_path / "r2.json")]) == compare.EXIT_ASK
    csharp["bodies"] = 2
    with open(paths["cs"], "w", encoding="utf-8") as handle:
        json.dump(csharp, handle)
    assert compare.main([paths["py"], paths["cs"], "--differences", paths["diff"], "--out",
                         str(tmp_path / "r3.json")]) == compare.EXIT_FAILED


def test_the_reference_refuses_to_start_without_pywin32():
    assert reference.main(["--pid", "1", "--out", "unused", "--sw-agent-not-running"]) == reference.EXIT_NOT_STARTED
