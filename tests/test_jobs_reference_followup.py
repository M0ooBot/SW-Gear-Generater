"""The follow-up to M0's reference build after its first live run (SolidWorks 2026) and its review: swcom logs the two
raw puts on a part build's path (``CommandInProgress``, a dimension's ``Name``) where they are made, with nothing
synthetic and no extra call, and its untraced list is held to the source; probe/csharp/reference.py starts the log
after attaching, runs only in an empty SolidWorks no SW-Agent bridge holds, keeps partial evidence when the build
raises, never misses a late SW-Agent call or an unreadable save flag, and never writes two runs to one file. No COM."""

import ast
import importlib.util
import json
import os
import sys

import pytest

from gear_generator import swcom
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


# -- swcom: the raw puts, logged where they are made ------------------------------------------------------------------


class Boom(Exception):
    """Stands for pywintypes.com_error: what a raw put raised must come up as it was, never wrapped."""


class Recorder:
    """A late-bound COM object as far as these members go: every attribute read and set is recorded, in order."""

    def __init__(self, fail_put=None, **values):
        object.__setattr__(self, "seen", [])
        object.__setattr__(self, "values", dict(values))
        object.__setattr__(self, "fail_put", fail_put)

    def __getattr__(self, name):
        values = object.__getattribute__(self, "values")
        if name not in values:
            raise AttributeError(name)
        object.__getattribute__(self, "seen").append(("get", name))
        return values[name]

    def __setattr__(self, name, value):
        object.__getattribute__(self, "seen").append(("put", name, value))
        if object.__getattribute__(self, "fail_put") == name:
            raise Boom(f"{name} refused")
        object.__getattribute__(self, "values")[name] = value


def _session(app=None):
    session = swcom.Session.__new__(swcom.Session)
    session._app = app if app is not None else Recorder(CommandInProgress=False)
    return session


def test_the_rebuild_hold_is_one_real_put_where_it_is_made_and_the_same_put_without_the_log(log):
    app = Recorder(CommandInProgress=False)
    log.phase = "build"
    _session(app).set_rebuild_suppressed(True)
    _session(app).set_rebuild_suppressed(0)
    assert app.seen == [("put", "CommandInProgress", True), ("put", "CommandInProgress", False)]
    assert [(e["op"], e["member"], e["args"], e["python"], e["error"]) for e in log.entries] == [
        ("put", "CommandInProgress", [True], {"via": "Session.set_rebuild_suppressed"}, None),
        ("put", "CommandInProgress", [False], {"via": "Session.set_rebuild_suppressed"}, None)]
    assert all("synthetic" not in json.dumps(e) for e in log.entries) and log.complete
    swcom.stop_call_log()
    quiet = Recorder(CommandInProgress=False)
    _session(quiet).set_rebuild_suppressed(True)                   # the log off: the same one put, nothing else
    assert quiet.seen == [("put", "CommandInProgress", True)]
    swcom.start_call_log()                                         # for the fixture's stop


@pytest.mark.parametrize("logged", [False, True])
def test_a_raw_put_that_raises_raises_the_same_exception_with_or_without_the_log(logged):
    started = swcom.start_call_log() if logged else None
    try:
        with pytest.raises(Boom, match="CommandInProgress refused"):
            _session(Recorder(fail_put="CommandInProgress")).set_rebuild_suppressed(True)
    finally:
        if logged:
            swcom.stop_call_log()
    if logged:
        assert [(e["member"], e["error"]["type"]) for e in started.entries] == [("CommandInProgress", "Boom")]


class Dimension(Recorder):
    pass


def _naming(dims):
    session = _session()
    session._dimensions = lambda feature: list(dims)
    return session


def test_a_dimensions_name_is_put_in_its_place_between_the_reads_and_nothing_more(log):
    dims = [Dimension(SystemValue=0.02, Name="D1"), Dimension(SystemValue=0.01, Name="D2")]
    log.phase = "build"
    assert _naming(dims)._name_dimension_by_value(object(), 0.01, "Width", "depth") == "Width"
    assert [(e["seq"], e["op"], e["member"], e["args"]) for e in log.entries] == [
        (1, "invoke", "SystemValue", []), (2, "invoke", "SystemValue", []), (3, "invoke", "Name", []),
        (4, "put", "Name", ["Width"]), (5, "invoke", "Name", [])]
    assert log.entries[3]["python"] == {"via": "Session._name_dimension_by_value"} and log.complete
    logged_seen = [list(d.seen) for d in dims]
    swcom.stop_call_log()
    plain = [Dimension(SystemValue=0.02, Name="D1"), Dimension(SystemValue=0.01, Name="D2")]
    _naming(plain)._name_dimension_by_value(object(), 0.01, "Width", "depth")
    assert [d.seen for d in plain] == logged_seen                 # the log made no call of its own
    assert plain[1].seen == [("get", "SystemValue"), ("get", "Name"), ("put", "Name", "Width"), ("get", "Name")]
    swcom.start_call_log()


def test_a_dimensions_name_put_that_raises_is_logged_and_raised_as_it_came(log):
    dims = [Dimension(fail_put="Name", SystemValue=0.01, Name="D1")]
    with pytest.raises(Boom):
        _naming(dims)._name_dimension_by_value(object(), 0.01, "Width", "depth")
    assert log.entries[-1]["op"] == "put" and log.entries[-1]["error"]["type"] == "Boom"


def test_a_call_that_hands_back_a_method_marks_the_log_incomplete(log):
    class Doc:
        def GetSaveFlag(self):  # noqa: N802
            return False
    swcom.call(Doc(), "GetSaveFlag")
    assert not log.complete and any("GetSaveFlag" in p and "not in the log" in p for p in log.problems)


def test_a_read_that_invokes_the_method_itself_keeps_the_log_complete(log):
    class Doc:
        def GetSaveFlag(self):  # noqa: N802
            return False
    assert swcom._read(Doc(), "GetSaveFlag") is False
    assert log.complete and [e["python"]["form"] for e in log.entries] == ["method"]


# -- the untraced list, held to the source -----------------------------------------------------------------------


_MODULES = {"findings", "pythoncom", "math", "os", "re", "time", "threading", "queue", "sys", "comerr", "contextlib",
            "datetime"}


def _reaches_com(node):
    """Whether one node reaches a COM member by itself: a capitalised attribute read, called or set on anything but a
    module or ``self`` (``self._app.X`` counts), ``setattr`` on anything but ``self``, or ``getattr``/``hasattr``
    with a capitalised name on anything but ``self``."""
    if isinstance(node, ast.Attribute) and node.attr[:1].isupper() and not node.attr.isupper():
        root = node.value
        while isinstance(root, ast.Attribute):
            root = root.value
        if isinstance(root, ast.Name) and root.id in _MODULES:
            return False
        return not (isinstance(root, ast.Name) and root.id == "self" and node.value is root)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.args:
        target = node.args[0]
        on_self = isinstance(target, ast.Name) and target.id in _MODULES | {"self"}
        if node.func.id == "setattr":
            return not on_self
        if node.func.id in ("getattr", "hasattr") and len(node.args) > 1:
            name = node.args[1]
            return not on_self and isinstance(name, ast.Constant) and isinstance(name.value, str) \
                and name.value[:1].isupper()
    return False


def _session_members_reaching_com():
    tree = ast.parse(open(swcom.__file__, encoding="utf-8").read())
    session = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Session")
    return {m.name for m in session.body if isinstance(m, ast.FunctionDef)
            and any(_reaches_com(n) for n in ast.walk(m))}


def test_the_untraced_list_is_every_session_member_that_reaches_com_by_itself():
    assert _session_members_reaching_com() == set(swcom.CALL_LOG_UNTRACED)
    assert {"set_rebuild_suppressed", "_name_dimension_by_value"}.isdisjoint(swcom.CALL_LOG_UNTRACED)


def test_the_scan_sees_each_form_of_a_raw_reach():
    def reaches(source):
        return any(_reaches_com(n) for n in ast.walk(ast.parse(source)))
    assert reaches("self._app.CommandInProgress = True") and reaches("dim.Name = 'x'") and reaches("doc.EditDelete()")
    assert reaches("setattr(manager, name, value)") and reaches("getattr(spec, 'Error', 0)")
    assert not reaches("self._handles = {}") and not reaches("getattr(self, '_build_doc', None)")
    assert not reaches("getattr(value, 'value', value)") and not reaches("pythoncom.VT_I4")
    assert not reaches("getattr(findings, 'COMPONENT_FIND_ROUTE', None)")


# -- reference.py: the run ------------------------------------------------------------------------------------------


class App:
    RevisionNumber = "34.0.0"
    ActiveDoc = None

    def __init__(self):
        self.toggle = True

    def GetUserPreferenceToggle(self, which):  # noqa: N802
        return self.toggle

    def GetDocumentTemplate(self, *args):  # noqa: N802
        return "C:\\ProgramData\\SOLIDWORKS\\templates\\Part.prtdot"


class HostDoc:
    def __init__(self, title, path, flag):
        self.GetTitle, self.GetPathName, self.GetSaveFlag = title, path, flag


class EmptyFake(FakeSolidWorks):
    """FakeSolidWorks in an empty SolidWorks (no document open), with what the reference reads besides the build. Its
    new_part asks the app for the default template through swcom, so the build phase has a logged call."""

    def __init__(self, open_docs=(), **kwargs):
        super().__init__(**kwargs)
        self._app = App()
        self.pid = 4242
        self.host = [HostDoc(*d) for d in open_docs]
        self.made_title = ""

    def new_part(self, template=""):
        swcom.call(self._app, "GetDocumentTemplate", 1, "", 0, 0.0, 0.0)
        info = super().new_part(template)
        self.made_title = info.title
        self.host.append(HostDoc(info.title, "", True))
        return info

    def _walk_documents(self):
        return list(self.host)

    def document_title(self):
        self.calls.append(("document_title", ()))
        if not self.made_title:
            raise swcom.SolidWorksError("No document is open in SolidWorks.")
        return self.made_title

    def document_path(self):
        return ""

    def solid_body_count(self):
        return 1

    def volume_mm3(self):
        return 12345.5

    def close_document(self, title):
        super().close_document(title)
        self.host = [d for d in self.host if d.GetTitle != title]


def _run(fake, close=False):
    plan = reference.reference_plan(reference.reference_spec())
    log = swcom.start_call_log()
    try:
        job = reference.run_reference(fake, plan, log, close=close)
    finally:
        swcom.stop_call_log()
    return job, log, plan


def test_a_session_with_any_document_open_is_refused_before_anything_is_made():
    fake = EmptyFake(open_docs=[("Part7", "", False)])
    job, log, _ = _run(fake)
    assert "none open" in job["refused"] and "PID 4242" in job["refused"]
    assert fake.calls == [] and log.entries == [] and "result" not in job


def test_an_empty_session_builds_reads_and_edits_its_own_part():
    fake = EmptyFake()
    job, log, plan = _run(fake, close=True)
    assert job["problems"] == [] and job["title"] == "Part1" and job["closed"] and job["leftOpen"] == []
    assert job["host"]["othersUnchanged"] and fake.host == []
    assert [e["member"] for e in log.entries if e["phase"] == "build"] == ["GetDocumentTemplate"]


def test_a_build_that_raises_after_making_its_part_still_leaves_evidence(monkeypatch):
    fake = EmptyFake()
    made = fake.new_part

    def half_made(template=""):
        made(template)
        raise RuntimeError("the part's units could not be set")
    fake.new_part = half_made
    job, log, plan = _run(fake, close=True)
    assert job["result"] is None and any("raised before it handed back a result" in p and "units" in p
                                         for p in job["problems"])
    assert not any(c[0] == "document_title" for c in fake.calls)  # no title asked of a build with no document
    assert job["leftOpen"] == ["Part1"] and [d.GetTitle for d in fake.host] == ["Part1"]   # never closed
    assert any("left 1 new untitled document(s) open" in p for p in job["problems"])
    assert job["preferenceBefore"] is True and job["preferenceAfter"] is True and job["host"] is not None
    agent = reference.sw_agent_record(None, None, True)
    data = reference.evidence(reference.reference_spec(), plan, "34.0.0", job, log, agent)
    assert not data["complete"] and data["build"] is None and data["leftOpen"] == ["Part1"]
    assert data["callLog"]["phases"]["build"][0]["member"] == "GetDocumentTemplate"


def test_a_build_that_raises_before_making_anything_leaves_nothing_open():
    fake = EmptyFake()

    def refused(template=""):
        raise swcom.SolidWorksError("SolidWorks names no default part template.")
    fake.new_part = refused
    job, _, _ = _run(fake)
    assert job["result"] is None and job["leftOpen"] == [] and fake.host == []
    assert any("no default part template" in p for p in job["problems"])


def test_reads_after_the_build_that_fail_are_problems_not_a_lost_job():
    fake = EmptyFake()
    calls = {"n": 0}

    def walk():
        calls["n"] += 1
        if calls["n"] > 1:
            raise swcom.SolidWorksError("GetFirstDocument would not answer.")
        return list(fake.host)
    fake._walk_documents = walk
    job, _, _ = _run(fake)
    assert "host" not in job and any("open documents could not be read after" in p for p in job["problems"])
    assert job["title"] == "Part1" and "edit" in job


# -- reference.py: the host and SW-Agent -------------------------------------------------------------------------------


def test_an_unreadable_save_flag_is_a_change_not_a_match():
    before = [("A", "C:\\a.SLDPRT", None)]
    judged = reference.judge_host(before, [("A", "C:\\a.SLDPRT", None)], "", False)
    assert not judged["othersUnchanged"] and "could not be read" in judged["changes"][0]
    assert "C:\\" not in json.dumps(judged)
    assert not reference.judge_host([("A", "p", False)], [("A", "p", None)], "", False)["othersUnchanged"]


def test_left_open_names_only_new_untitled_documents_not_the_identified_part():
    after = [("Part1", "", True), ("Part2", "", True), ("Mine.SLDPRT", "C:\\x\\Mine.SLDPRT", False)]
    assert reference.left_open([], after, "Part1") == ["Part2"]
    assert reference.left_open([], after, "") == ["Part1", "Part2"]


IDLE = {"schema": 1, "asOf": "2026-12-01T13:00:00.0000000+00:00",
        "bridge": {"version": "0.1.0", "pid": 77, "start": "2026-12-01T12:00:00.1234567+00:00"},
        "solidWorks": {"state": "ready", "pid": 5000, "dialog": None, "userDialog": None, "notResponding": False},
        "running": None, "writeChange": None, "studyWriteChange": None, "pendingConfirmation": None,
        "currentWrite": None, "lastCallAt": "2026-12-01T12:59:00Z", "sessions": {"agent": 0}}

ALIVE = staticmethod(lambda pid, start: True)


def _sw(**changes):
    status = json.loads(json.dumps(IDLE))
    status["solidWorks"].update(changes)
    return status


def test_a_running_bridge_with_a_dialog_up_for_the_user_is_not_idle():
    assert reference.idle_reasons(IDLE, False, 4242, lambda pid, start: True) == []
    why = reference.idle_reasons(_sw(userDialog={"title": "Save As"}), False, 4242, lambda pid, start: True)
    assert why and "dialog up for the user" in " ".join(why)


@pytest.mark.parametrize("alive", [None, True])
def test_a_bridge_that_cannot_be_shown_gone_is_judged_as_running(alive):
    busy = dict(IDLE, running={"id": "j1"}, writeChange={"id": "c1"})
    assert len(reference.idle_reasons(busy, False, 4242, lambda pid, start: alive)) == 2


def test_a_stopped_or_gone_bridge_holds_nothing_live():
    stale = dict(_sw(pid=4242), running={"id": "j1"}, sessions={"agent": 3})
    assert reference.idle_reasons(stale, False, 4242, lambda pid, start: False) == []     # its process is gone
    stopped = dict(stale, solidWorks=dict(stale["solidWorks"], state="stopped"))
    assert reference.idle_reasons(stopped, False, 4242, lambda pid, start: True) == []
    assert reference.idle_reasons(dict(stale, schema=2), False, 4242, lambda pid, start: False)   # unreadable still


def test_the_process_check_asks_with_the_bridges_pid_and_start():
    asked = []
    reference.bridge_running(IDLE, lambda pid, start: asked.append((pid, start)))
    assert asked == [(77, "2026-12-01T12:00:00.1234567+00:00")]
    when = reference._utc("2026-12-01T12:00:00.1234567+00:00")
    assert (when.hour, when.microsecond, when.utcoffset().total_seconds()) == (12, 123456, 0)
    assert reference._utc("2026-12-01T12:00:00Z").second == 0 and reference._utc("yesterday") is None


def test_another_bridge_after_the_run_or_a_late_call_is_not_quiet():
    alive = lambda pid, start: True  # noqa: E731
    same = reference.sw_agent_record({"a": IDLE}, {"a": json.loads(json.dumps(IDLE))}, False, 4242, alive)
    assert same["quietThroughout"] and same["idleBefore"] and same["idleAfter"] and same["files"] == 1
    restarted = dict(IDLE, bridge=dict(IDLE["bridge"], pid=78))
    other = reference.sw_agent_record({"a": IDLE}, {"a": restarted}, False, 4242, alive)
    assert not other["quietThroughout"] and any("another bridge" in w for w in other["why"])
    late = reference.sw_agent_record({"a": IDLE}, {"a": dict(IDLE, lastCallAt="2026-12-01T13:00:01Z")}, False, 4242,
                                     alive)
    assert not late["quietThroughout"] and not late["idleAfter"]


def test_every_data_root_is_judged_and_named_by_its_folder_only():
    alive = lambda pid, start: True  # noqa: E731
    root = "C:\\Users\\someone\\AppData\\Local\\"
    before = {root + "SwAgentData\\status.json": IDLE, root + "SwAgentData-trial\\status.json": _sw(userDialog={"title": "x"})}
    record = reference.sw_agent_record(before, dict(before), False, 4242, alive)
    assert not record["idleBefore"] and record["checked"] == "status-file" and record["files"] == 2
    assert any(w.startswith("SwAgentData-trial: ") for w in record["why"]) and "someone" not in json.dumps(record)


def test_no_status_file_needs_the_operators_word():
    assert reference.sw_agent_record({}, {}, False)["why"]
    record = reference.sw_agent_record({"x": None}, {"x": None}, True)
    assert record["checked"] == "attested-not-running" and record["idleBefore"] and record["quietThroughout"]
    appeared = reference.sw_agent_record({"x": None}, {"x": IDLE}, True, 4242, lambda pid, start: True)
    assert not appeared["quietThroughout"] and not appeared["idleAfter"]


def test_status_paths_take_the_one_named_or_every_data_root(tmp_path):
    for name in ("SwAgentData", "SwAgentData-gearm0trial26a", "Other"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "status.json").write_text("{}")
    found = reference.status_paths(None, {"LOCALAPPDATA": str(tmp_path)})
    assert sorted(os.path.basename(os.path.dirname(p)) for p in found) == ["SwAgentData", "SwAgentData-gearm0trial26a"]
    assert reference.status_paths("C:\\named.json", {}) == ["C:\\named.json"] and reference.status_paths(None, {}) == []
    (tmp_path / "SwAgentData" / "status.json").write_text("not json")
    broken = next(p for p in found if os.path.basename(os.path.dirname(p)) == "SwAgentData")
    assert reference.read_statuses(found)[broken] == {"schema": None}


# -- reference.py: the evidence file and the command line ---------------------------------------------------------


def test_two_runs_in_one_second_write_two_files(tmp_path):
    first = reference.write_evidence(str(tmp_path), {"a": 1}, "34.0.0")
    second = reference.write_evidence(str(tmp_path), {"a": 2}, "34.0.0")
    assert first != second and len(os.listdir(tmp_path)) == 2
    assert f"-p{os.getpid()}-" in os.path.basename(first) and first.endswith("-sw34.0.0.json")


class SyncWorker:
    """swcom.Worker on the calling thread: connects on the first job, as the real one does."""

    def __init__(self, connect):
        self._connect, self._session = connect, None

    def submit(self, work):
        try:
            if self._session is None:
                self._session = self._connect()
            answer = (work(self._session), None)
        except BaseException as exc:  # noqa: BLE001
            answer = (None, exc)

        class Done:
            def wait(self, timeout=None):
                return answer
        return Done()

    def shutdown(self, timeout=5.0):
        pass


def _main(monkeypatch, tmp_path, fake):
    def connect():
        swcom.call(fake._app, "RevisionNumber")                   # as find_candidates reads each session
        swcom.call(fake._app, "ActiveDoc")
        return fake
    monkeypatch.setattr(swcom, "is_available", lambda: True)
    monkeypatch.setattr(swcom, "Worker", SyncWorker)
    monkeypatch.setattr(reference, "_connect_to", lambda pid: connect)
    monkeypatch.setattr(reference, "SETTLE_SECONDS", 0.0)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    fake.label = "SolidWorks 2026"
    out = tmp_path / "out"
    code = reference.main(["--pid", "4242", "--out", str(out), "--sw-agent-not-running"])
    return code, out


def test_the_attach_is_not_in_the_log_and_the_build_is(monkeypatch, tmp_path):
    fake = EmptyFake()
    code, out = _main(monkeypatch, tmp_path, fake)
    assert code in (reference.EXIT_COMPLETE, reference.EXIT_INCOMPLETE) and swcom.active_call_log() is None
    (written,) = os.listdir(out)
    data = json.loads((out / written).read_text(encoding="utf-8"))
    members = [e["member"] for entries in data["callLog"]["phases"].values() for e in entries]
    assert "RevisionNumber" not in members and "ActiveDoc" not in members and "outside" not in data["callLog"]["phases"]
    assert members[0] == "GetDocumentTemplate" and not any("outside the build" in p for p in data["problems"])
    assert "ProgramData" not in json.dumps(data)


def test_the_command_line_refuses_a_solidworks_with_a_document_open(monkeypatch, tmp_path):
    fake = EmptyFake(open_docs=[("Bracket.SLDPRT", "C:\\Users\\someone\\Bracket.SLDPRT", False)])
    code, out = _main(monkeypatch, tmp_path, fake)
    assert code == reference.EXIT_NOT_STARTED and not out.exists() and fake.calls == []
    assert swcom.active_call_log() is None
