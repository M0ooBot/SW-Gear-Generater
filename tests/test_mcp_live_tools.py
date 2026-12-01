"""The live gear tools (PLAN-MCP §1.2, M5): gear_make, gear_save, gear_discard and gear_job through the production
ServiceTransport against a fake SW-Agent bridge on the real wire (``test_mcp_live_bridge.LiveBridge``).

What is held here: only qualified gear forms are sent, and an unqualified one is refused by name with nothing sent;
the grant is the session's (none, run out, or refused by SW-Agent each said, nothing sent or recorded), travels only in
the submit frame and appears in no result; each request is what SW-Agent's routes take (part.build as an extension
job, the first-save set as runSnippet with fileNames, describeDocument, cleanupChange); a job the user has not
answered in the tray is pending, never done, and lands when polled; a stale documentRef marks the gear gone; a lost
answer is recovered by its key, never re-sent; one session cannot see or discard another's gears; the assembly tools
are refused honestly; and the design-time server is unchanged without --live. No SolidWorks, no COM.
"""

from __future__ import annotations

import io
import json
import os
import sys

import pytest

from test_mcp_live_bridge import GRANT, LiveBridge, factory

from gear_generator.mcp import __main__ as cli
from gear_generator.mcp import live_config, live_schemas, live_server, live_state, schemas, server, tools

ROUTED = "sw-agent/call"
SPUR = {"id": "P", "module": 1.5, "teeth": 25, "faceWidthMm": 10, "boreMm": 10, "process": "machined"}
WHEEL = dict(SPUR, id="W", teeth=60)


def qualified(**entry):
    part = {"form": "spur", "flanks": ["involute"], "options": ["bore"], "revisions": ["34.0.0", "32.5.0"],
            "evidence": "probe/results/csharp/m1/spur (test)"}
    part.update(entry)
    return live_config.parse({"schema": live_config.SCHEMA, "schemaVersion": 1, "parts": [part]}, "test record")


def windows(tmp_path):
    def local(path):
        return str(tmp_path / path[0] / path[3:].replace("\\", "/"))
    return local


class Rig:
    def __init__(self, tmp_path, capabilities=None, grant=True):
        self.bridge = LiveBridge()
        self.tmp = tmp_path
        session = tools.Session(local=windows(tmp_path))
        self.srv = live_server.make(qualified() if capabilities is None else capabilities, factory(self.bridge),
                                    session=session)
        self.ids = 0
        answer = self.request("initialize", {"protocolVersion": "2025-06-18"})
        assert "result" in answer
        if grant:
            assert self.call("gear_box", {"action": "grant", "grant": GRANT, "minutes": 10})["ok"]

    def request(self, method, params=None):
        self.ids += 1
        return self.srv.handle({"jsonrpc": "2.0", "id": self.ids, "method": method, "params": params or {}})

    def call(self, name, arguments=None, meta=None):
        params = {"name": name, "arguments": arguments or {}}
        if meta is not None:
            params["_meta"] = meta
        answer = self.request("tools/call", params)
        assert GRANT not in json.dumps(answer).lower()
        if "error" in answer:
            return answer
        return answer["result"]["structuredContent"]

    def folder(self, path="C:\\Work"):
        os.makedirs(windows(self.tmp)(path), exist_ok=True)
        return path

    def frames(self, operation=None):
        return [(op, key, data) for op, key, data in self.bridge.submitted if operation in (None, op)]


# -- the list -------------------------------------------------------------------------------------------------------


def test_with_live_the_list_is_the_design_tools_then_the_four_live_tools(tmp_path):
    rig = Rig(tmp_path, grant=False)
    names = [t["name"] for t in rig.request("tools/list")["result"]["tools"]]
    assert names == ["gear_describe", "gear_solve_pair", "gear_box_check", "gear_kinematics", "gear_box",
                     "gear_make", "gear_save", "gear_discard", "gear_job"]
    plain = server.Server()
    plain.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    listed = plain.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
    assert [t["name"] for t in listed] == names[:5], "without --live the server is the design-time server"


@pytest.mark.parametrize("tool", live_schemas.TOOLS, ids=lambda t: t["name"])
def test_each_live_tool_keeps_sw_agents_rules_for_an_extensions_tools(tool):
    assert tool["name"].startswith(schemas.PREFIX) and len(tool["name"]) <= schemas.MAX_NAME
    assert len(tool["description"]) <= schemas.MAX_DESCRIPTION
    for sub in schemas.walk(tool["inputSchema"]):
        assert set(sub) <= schemas.KEYWORDS
    assert tool["_meta"]["sw-agent/needsSolidWorks"] is True
    assert tool["_meta"]["sw-agent/effects"] in ("read-only", "edits-open-document", "writes-new-files")
    assert "readOnlyHint" in tool["annotations"]


def test_the_assembly_tools_are_refused_by_name_and_honestly(tmp_path):
    rig = Rig(tmp_path)
    for name in live_config.ASSEMBLY_TOOLS:
        answer = rig.call(name, {"gear": "P"})
        message = answer["error"]["message"]
        assert answer["error"]["code"] == server.INVALID_PARAMS
        assert message.startswith(f"{name} is not offered") and "part.build, part.read" in message
        assert "Nothing was done." in message
    assert rig.bridge.pipes == [], "nothing reached SW-Agent"


def test_the_cli_lists_the_live_tools_and_refuses_a_capabilities_file_that_does_not_read(tmp_path, capsys,
                                                                                       monkeypatch):
    monkeypatch.delenv(live_config.ENVIRONMENT, raising=False)
    out = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(out, encoding="utf-8"))
    assert cli.main(["--live", "--tools"]) == 0
    sys.stdout.flush()
    assert [t["name"] for t in json.loads(out.getvalue())["tools"]][-4:] == list(live_schemas.TOOL_NAMES)
    monkeypatch.undo()
    bad = tmp_path / "caps.json"
    bad.write_text(json.dumps({"schema": live_config.SCHEMA, "schemaVersion": 1,
                               "parts": [{"form": "spur", "revisions": ["34.0.0"]}]}), encoding="utf-8")
    assert cli.main(["--live", "--capabilities", str(bad), "--tools"]) == 2
    assert "evidence" in capsys.readouterr().err


# -- gear_make: what is sent, and what is not -----------------------------------------------------------------------


def test_with_no_capabilities_file_no_gear_is_qualified_and_nothing_is_sent(tmp_path):
    rig = Rig(tmp_path, capabilities=live_config.DEFAULT)
    out = rig.call("gear_make", SPUR)
    assert not out["ok"] and out["error"]["code"] == "not_qualified"
    assert "qualified forms: none" in out["error"]["message"] and "Nothing was sent." in out["error"]["message"]
    assert out["gear"]["class"] == {"form": "spur", "flank": "involute", "options": ["bore"]}
    assert rig.bridge.pipes == []


@pytest.mark.parametrize("arguments, words", [
    (dict(SPUR, process="printed"), "does not cover printed"),
    (dict(SPUR, flank="arcs"), "with involute flanks only"),
    (dict(SPUR, side="internal", teeth=60, boreMm=0), "ring form"),
    (dict(SPUR, kind="helical", helixAngleDeg=15), "helical form"),
    (dict(SPUR, profileShift=0.3), "does not cover shift"),
])
def test_a_gear_its_qualification_does_not_cover_is_refused_by_what_is_missing(tmp_path, arguments, words):
    rig = Rig(tmp_path)
    out = rig.call("gear_make", arguments)
    assert not out["ok"] and out["error"]["code"] == "not_qualified" and words in out["error"]["message"]
    assert rig.frames() == []


def test_a_gear_that_does_not_work_out_is_refused_as_gear_describe_refuses_it(tmp_path):
    rig = Rig(tmp_path)
    out = rig.call("gear_make", dict(SPUR, teeth=4))
    assert not out["ok"] and out["error"]["code"] == "invalid_argument" and "teeth" in out["error"]["message"]
    assert rig.bridge.pipes == []


def test_no_grant_or_a_grant_that_ran_out_is_said_and_nothing_is_sent(tmp_path):
    rig = Rig(tmp_path, grant=False)
    out = rig.call("gear_make", SPUR)
    assert out["error"]["code"] == "no_grant" and "none is held" in out["error"]["message"]
    assert "sw_grant_service" in out["error"]["message"] and "gear_job {action: connect}" in out["error"]["message"]
    now = [1000.0]
    rig.srv.session.clock = lambda: now[0]
    assert rig.call("gear_box", {"action": "grant", "grant": GRANT, "minutes": 1})["ok"]
    now[0] += 61
    out = rig.call("gear_make", SPUR)
    assert out["error"]["code"] == "no_grant" and "run out" in out["error"]["message"]
    assert rig.frames() == []


def test_gear_make_sends_the_part_build_job_and_lands_the_gear_by_sw_agents_identities(tmp_path):
    rig = Rig(tmp_path)
    out = rig.call("gear_make", SPUR)
    assert out["ok"], out
    [(operation, key, data)] = rig.frames()
    assert operation == "runExtensionJob"
    assert data["extension"] == "gear-generator" and data["entry"] == "part.build"
    assert data["newDocument"] == "part" and data["effects"] == "edits-open-document"
    assert data["writeContract"] == "agent-v1" and data["recoveryPolicy"] == "agent-managed"
    assert data["params"] == {"preferences": ["swInputDimValOnCreate"]}
    assert data["job"]["requestKey"] == key and data["job"]["job"] == "part.build"
    assert data["job"]["plan"]["kind"] == "spur" and data["job"]["plan"]["ops"][0]["op"] == "NewPart"
    assert not any(op["op"] == "SaveAs" for op in data["job"]["plan"]["ops"])
    assert all(1 <= len(line) <= 240 for line in data["summary"])
    frame_grants = [json.loads(w[4:]) for p in rig.bridge.pipes for w in p.writes if w[:1] != b"{"]
    assert any(f.get("grant") == GRANT for f in frame_grants), "the grant travels in the frame's grant field"
    gear = out["gear"]
    assert gear["state"] == "built" and gear["saved"] is False and out["saved"] is False
    assert gear["documentRef"].startswith("document:") and gear["artifactRef"].startswith("artifact:")
    assert out["changeId"] == "c_" + rig.bridge.dispatched[0][2:] and out["title"] == "Part1"
    assert out["revision"] == "34.0.0" and out["revisionQualified"] is True
    assert out["volumeMm3"] == pytest.approx(9717.124999) and out["bodies"] == 1
    assert out["session"] == "s-0123456789ab" and "sizes" in out and "plan" in out
    assert out["qualification"]["evidence"] == "probe/results/csharp/m1/spur (test)"


def test_a_build_on_a_revision_the_form_was_not_qualified_on_is_said(tmp_path):
    rig = Rig(tmp_path, capabilities=qualified(revisions=["32.5.0"]))
    out = rig.call("gear_make", SPUR)
    assert out["ok"] and out["revisionQualified"] is False
    assert "34.0.0 is not among the revisions" in out["summary"]


def test_an_id_still_built_is_not_made_again(tmp_path):
    rig = Rig(tmp_path)
    assert rig.call("gear_make", SPUR)["ok"]
    again = rig.call("gear_make", SPUR)
    assert not again["ok"] and "built already" in again["error"]["message"]
    assert len(rig.frames()) == 1


def test_a_build_still_running_is_pending_not_done_and_lands_when_polled(tmp_path):
    rig = Rig(tmp_path)
    rig.bridge.done_after["runExtensionJob"] = 3
    out = rig.call("gear_make", dict(SPUR, waitSeconds=0))
    assert out["ok"] and out["pending"] is True and out["stage"] == "acting"
    job_id = out["jobId"]
    assert "It is not done" in out["summary"] and job_id in out["summary"]
    status = rig.call("gear_job", {})
    assert status["gears"][0]["state"] == "building" and status["jobs"][0]["state"] == "pending"
    still = rig.call("gear_job", {"jobId": job_id, "waitSeconds": 0})
    assert still["pending"] is True
    done = rig.call("gear_job", {"jobId": job_id, "waitSeconds": 60})
    assert done["ok"] and done["gear"]["state"] == "built" and done.get("pending") is None
    again = rig.call("gear_job", {"jobId": job_id})
    assert again["landedEarlier"] is True and again["gear"]["state"] == "built"
    assert len(rig.frames()) == 1, "polling never sends the job again"


def test_a_build_that_failed_names_the_step_and_the_retained_document(tmp_path):
    rig = Rig(tmp_path)
    rig.bridge.outcomes["runExtensionJob"] = rig.bridge.failed_build
    out = rig.call("gear_make", SPUR)
    assert not out["ok"] and out["error"]["code"] == "extension_failed" and out["layer"] == "job"
    message = out["error"]["message"]
    assert message.startswith("The job stopped at Cut. Cut: SolidWorks refused the cut.")
    assert "Before it stopped: 1 step done." in message and "The job left the part open, unsaved." in message
    assert message.endswith("SW-Agent kept the part the change made as a retained artifact; gear_discard asks "
                            "SW-Agent to close it.")
    assert out["gear"]["state"] == "failed" and out["gear"]["artifactRef"].startswith("artifact:")
    assert out["stoppedAt"] == "Cut" and out["done"] == 1
    assert out["ran"] is True and out["partial"] is True and out["retained"] == 1
    discarded = rig.call("gear_discard", {"gear": "P"})
    assert discarded["ok"] and discarded["gear"]["state"] == "discarded", "the retained part is closed by its change"


def test_sw_agent_refusing_the_grant_is_its_own_sentence_and_nothing_is_recorded(tmp_path):
    rig = Rig(tmp_path)
    rig.bridge.grants[GRANT]["expired"] = True
    out = rig.call("gear_make", SPUR)
    assert out["error"]["code"] == "grant_refused" and "The grant expired." in out["error"]["message"]
    assert rig.bridge.dispatched == []
    assert rig.call("gear_job", {})["gears"][0]["state"] == "refused"
    rig.bridge.grants[GRANT]["expired"] = False
    assert rig.call("gear_make", SPUR)["ok"], "a refused id may be made again"


def test_a_grant_whose_ceiling_is_below_the_save_is_refused_by_sw_agent(tmp_path):
    rig = Rig(tmp_path)
    rig.bridge.grants[GRANT]["ceiling"] = "edits-open-document"
    assert rig.call("gear_make", SPUR)["ok"]
    out = rig.call("gear_save", {"gears": ["P"], "folder": rig.folder()})
    assert out["error"]["code"] == "grant_refused" and "effect ceiling" in out["error"]["message"]
    assert rig.frames("runSnippet") == []
    assert rig.call("gear_job", {})["gears"][0]["state"] == "built"


def test_a_lost_answer_is_recovered_by_its_key_and_never_sent_again(tmp_path):
    rig = Rig(tmp_path)
    rig.bridge.drop_after = 1
    out = rig.call("gear_make", SPUR)
    assert out["error"]["code"] == "acknowledgement_lost" and "recover" in out["error"]["message"]
    key = out["requestKey"]
    assert rig.call("gear_job", {})["gears"][0]["state"] == "lost"
    again = rig.call("gear_make", SPUR)
    assert not again["ok"] and "lost already" in again["error"]["message"]
    recovered = rig.call("gear_job", {"action": "recover", "requestKey": key})
    assert recovered["ok"] and recovered["gear"]["state"] == "built"
    assert len(rig.bridge.dispatched) == 1, "SW-Agent's ledger answered the identical frame with the job it held"


def test_a_build_whose_answer_was_cut_and_unreadable_is_not_called_refused_nor_sent_again(tmp_path):
    rig = Rig(tmp_path)

    def cut(record):
        whole = rig.bridge.outcome_runExtensionJob(record)
        return {"ok": True, "summary": whole["summary"], "changeId": whole["changeId"], "truncated": True,
                "artifacts": whole["artifacts"], "document": whole["document"]}       # no fullResultPath
    rig.bridge.outcomes["runExtensionJob"] = cut
    out = rig.call("gear_make", SPUR)
    assert not out["ok"] and out["error"]["code"] == "result_unreadable"
    assert "never taken as the result" in out["error"]["message"]
    gear = rig.call("gear_job", {})["gears"][0]
    assert gear["state"] == "building" and gear["jobId"] == rig.bridge.dispatched[0]
    assert gear["artifactRef"].startswith("artifact:") and gear["documentRef"].startswith("document:")
    assert rig.call("gear_job", {})["jobs"][0]["state"] == "unreadable"
    again = rig.call("gear_make", SPUR)
    assert not again["ok"] and "building already" in again["error"]["message"]
    assert len(rig.bridge.dispatched) == 1


# -- gear_save -------------------------------------------------------------------------------------------------------


def test_gear_save_describes_each_document_again_then_sends_one_first_save_set(tmp_path):
    rig = Rig(tmp_path)
    assert rig.call("gear_make", SPUR)["ok"] and rig.call("gear_make", WHEEL)["ok"]
    rig.bridge.done_after["runSnippet"] = 2
    out = rig.call("gear_save", {"gears": ["P", "W"], "folder": rig.folder(), "waitSeconds": 0})
    assert out["ok"] and out["pending"] is True and out["stage"] == "confirming"
    assert "waiting for the user's answer in SW-Agent's tray" in out["summary"]
    describes = rig.frames("describeDocument")
    refs = [g["documentRef"] for g in rig.call("gear_job", {})["gears"]]
    assert [d["target"] for _, _, d in describes] == refs
    [(_, key, data)] = rig.frames("runSnippet")
    assert data["effects"] == "writes-new-files" and data["targets"] == refs and data["outputFolder"] == "C:\\Work"
    assert data["params"] == {"fileNames": ["Gear_m1.5_N25.SLDPRT", "Gear_m1.5_N60.SLDPRT"], "overwrite": False}
    assert data["writeContract"] == "agent-v1" and data["recoveryPolicy"] == "agent-managed"
    assert data["code"].splitlines() == [
        f'Kit.Docs.FirstSaveOwned("{refs[0]}", SwPath.FromString("C:\\\\Work\\\\Gear_m1.5_N25.SLDPRT"));',
        f'Kit.Docs.FirstSaveOwned("{refs[1]}", SwPath.FromString("C:\\\\Work\\\\Gear_m1.5_N60.SLDPRT"));']
    assert [g["state"] for g in rig.call("gear_job", {})["gears"]] == ["saving", "saving"]
    done = rig.call("gear_job", {"jobId": out["jobId"], "waitSeconds": 30})
    assert done["ok"] and [s["path"]["swPath"] for s in done["saved"]] == [
        "C:\\Work\\Gear_m1.5_N25.SLDPRT", "C:\\Work\\Gear_m1.5_N60.SLDPRT"]
    status = rig.call("gear_job", {})
    assert [g["state"] for g in status["gears"]] == ["saved", "saved"] and status["folder"] == {"swPath": "C:\\Work"}


def test_gear_save_refuses_a_missing_folder_and_an_existing_file_before_sending_anything(tmp_path):
    rig = Rig(tmp_path)
    assert rig.call("gear_make", SPUR)["ok"]
    out = rig.call("gear_save", {"gears": ["P"]})
    assert "needs folder the first time" in out["error"]["message"]
    out = rig.call("gear_save", {"gears": ["P"], "folder": "C:\\Nowhere"})
    assert "does not exist" in out["error"]["message"]
    out = rig.call("gear_save", {"gears": ["P"], "folder": "/mnt/c/Work"})
    assert "Windows path" in out["error"]["message"]
    folder = rig.folder()
    open(windows(tmp_path)(folder + "\\Gear_m1.5_N25.SLDPRT"), "w").close()
    out = rig.call("gear_save", {"gears": ["P"], "folder": folder})
    assert "never saves over a file" in out["error"]["message"]
    out = rig.call("gear_save", {"gears": ["Q"], "folder": folder})
    assert "no gear Q" in out["error"]["message"]
    assert rig.frames("describeDocument") == [] and rig.frames("runSnippet") == []


def test_a_document_sw_agent_no_longer_finds_marks_the_gear_gone_and_nothing_is_saved(tmp_path):
    rig = Rig(tmp_path)
    assert rig.call("gear_make", SPUR)["ok"]
    rig.bridge.docs.clear()                                  # the user closed the part
    out = rig.call("gear_save", {"gears": ["P"], "folder": rig.folder()})
    assert not out["ok"] and "no longer finds gear P's document" in out["error"]["message"]
    assert "make the gear again" in out["error"]["message"] and out["gear"]["state"] == "gone"
    assert rig.frames("runSnippet") == []
    assert rig.call("gear_make", SPUR)["ok"], "a gone gear's id may be made again"


def test_a_save_the_user_declined_leaves_the_gears_built(tmp_path):
    rig = Rig(tmp_path)
    assert rig.call("gear_make", SPUR)["ok"]
    rig.bridge.outcomes["runSnippet"] = lambda record: {
        "ok": False, "summary": "The user declined.", "changeId": "c_" + record["id"][2:],
        "error": {"code": "not_confirmed", "message": "The user declined the write in the tray."}}
    out = rig.call("gear_save", {"gears": ["P"], "folder": rig.folder()})
    assert not out["ok"] and out["error"]["code"] == "not_confirmed"
    assert "did not approve the save" in out["error"]["message"] and out["saved"] == []
    assert rig.call("gear_job", {})["gears"][0]["state"] == "built"


# -- gear_discard -----------------------------------------------------------------------------------------------------


def test_gear_discard_asks_sw_agent_to_clean_up_the_change_and_lands_when_confirmed(tmp_path):
    rig = Rig(tmp_path)
    made = rig.call("gear_make", SPUR)
    rig.bridge.done_after["cleanupChange"] = 1
    out = rig.call("gear_discard", {"changeId": made["changeId"], "waitSeconds": 0})
    assert out["pending"] is True and out["stage"] == "confirming"
    [(_, _, data)] = rig.frames("cleanupChange")
    assert data == {"changeId": made["changeId"], "artifactRefs": [made["gear"]["artifactRef"]]}
    done = rig.call("gear_job", {"jobId": out["jobId"], "waitSeconds": 30})
    assert done["ok"] and done["gear"]["state"] == "discarded" and done["removed"] == [made["gear"]["artifactRef"]]
    assert rig.call("gear_make", SPUR)["ok"], "a discarded id may be made again"


def test_gear_discard_refuses_a_saved_gear_and_a_change_it_did_not_make(tmp_path):
    rig = Rig(tmp_path)
    assert rig.call("gear_make", SPUR)["ok"]
    assert rig.call("gear_save", {"gears": ["P"], "folder": rig.folder()})["ok"]
    out = rig.call("gear_discard", {"gear": "P"})
    assert "its file is the user's" in out["error"]["message"]
    out = rig.call("gear_discard", {"changeId": "c_01M8RX36V6NKBXKDDWCVXTA15R"})
    assert "did not make a gear in this session" in out["error"]["message"]
    out = rig.call("gear_discard", {})
    assert "a gear or a changeId" in out["error"]["message"]
    assert rig.frames("cleanupChange") == []


# -- gear_job and sessions --------------------------------------------------------------------------------------------


def test_gear_job_connect_greets_with_every_operation_the_tools_send(tmp_path):
    rig = Rig(tmp_path, grant=False)
    out = rig.call("gear_job", {"action": "connect"})
    assert out["ok"] and out["serviceVersion"] == 2
    assert rig.bridge.hello["service"]["operations"] == ["runExtensionJob", "runSnippet", "describeDocument",
                                                         "cleanupChange"]
    assert "sw_grant_service" in out["summary"]
    status = rig.call("gear_job", {})
    assert status["connected"] is True and status["grantHeld"] is False
    assert status["capabilities"]["parts"][0]["form"] == "spur"


def test_a_job_another_session_sent_is_neither_seen_nor_landed_nor_discarded(tmp_path):
    rig = Rig(tmp_path)
    first = {ROUTED: {"sessionLabel": "s-aaaaaaaaaaaa"}}
    second = {ROUTED: {"sessionLabel": "s-bbbbbbbbbbbb"}}
    assert rig.call("gear_box", {"action": "grant", "grant": GRANT}, meta=first)["ok"]
    rig.bridge.done_after["runExtensionJob"] = 2
    made = rig.call("gear_make", dict(SPUR, waitSeconds=0), meta=first)
    assert made["pending"] is True
    other = rig.call("gear_job", {}, meta=second)
    assert other["gears"] == [] and other["jobs"] == []
    out = rig.call("gear_job", {"jobId": made["jobId"]}, meta=second)
    assert "was not sent by this server in this session" in out["error"]["message"]
    assert rig.call("gear_job", {"jobId": made["jobId"], "waitSeconds": 30}, meta=first)["gear"]["state"] == "built"
    out = rig.call("gear_discard", {"gear": "P"}, meta=second)
    assert "no gear P built in this session" in out["error"]["message"]


def test_nothing_the_live_tools_return_holds_the_grant_or_a_piece_of_it(tmp_path):
    rig = Rig(tmp_path)
    answers = [rig.call("gear_make", SPUR), rig.call("gear_save", {"gears": ["P"], "folder": rig.folder()}),
               rig.call("gear_job", {})]
    text = json.dumps(answers).lower()
    assert GRANT not in text and all(GRANT[i:i + 8] not in text for i in range(0, 57))
    live = rig.srv.live
    assert GRANT not in repr(live.transport).lower() and GRANT not in repr(live.state_for(rig.srv.session)).lower()


def test_the_states_a_gear_takes_are_the_ones_listed():
    assert set(live_state.REUSABLE) <= set(live_state.STATES)
