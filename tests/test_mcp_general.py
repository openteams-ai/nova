"""One ``search_records``, ``read_record``, ``delete_record`` and ``move_record`` for a person's chat, whatever the type (#790): the
answer is that of the tool of the type, for everybody; a record somebody may not open is as one that is not there; the names from
before are answered and not listed; an agent's list is as it was."""
import json

import pytest

import mcp_yard as y
from mcp_yard import call, ok, refused
from nova import mcp
from nova.acting import acting_for
from test_mcp_moves import REFIT, REFIT_WORK, SLIP, BERTH

WAYS = ("una", "bo", "olive", "sarah", "s-chen")
PACK = y.overlay("general", types=[REFIT, SLIP, BERTH], workflows=[REFIT_WORK])


def _build(hub):
    olive, bo, una = hub.member("olive"), hub.member("bo"), hub.member("una")

    def make(who, tid, data):
        return f"{tid}/{hub.create_record(who, tid, data)['id']}"
    crew = make(olive, "Crew", {"what": "Slip crew", "people": ["bo", "sarah", "olive"]})
    shut = make(olive, "Crew", {"what": "Night crew", "people": ["olive"], "private": True})
    return {"Crew": crew, "shut crew": shut, "Dispute": make(olive, "Dispute", {"what": "Mooring dispute"}),
            "Chore": make(bo, "Chore", {"what": "Scrape the hull", "crew": {"reference": crew}}),
            "shut": make(olive, "Chore", {"what": "Count the takings", "crew": {"reference": shut}}),
            "Errand": make(olive, "Errand", {"what": "Fetch rope"}),
            "Refit": make(bo, "Refit", {"what": "Kestrel refit", "crew": {"reference": crew}}),
            "Slip": make(una, "Slip", {"what": "North slip"}),
            "Vessel": make(una, "Vessel", {"name": "Kestrel"})}


@pytest.fixture
def made(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return y.yard("mcp_general", PACK, _build)


def own(hub, mid, model=True):
    """The member's tools on the organization's server."""
    if not model:
        return mcp.tools(hub, y.ORG, hub.member(mid))
    with acting_for(hub, hub.member(mid), y.CLIENT) as me:
        return mcp.tools(hub, y.ORG, me)


def searchable(hub, mid, model=True):
    return [t["_call"][1] for t in own(hub, mid, model) if t["_call"][0] == "search"]


def key(hub, ref):
    return hub.records.read(*ref.split("/"))["meta"].get("key")


def same(res):
    """A result without what only a general read adds."""
    data = {k: v for k, v in res["structuredContent"].items() if k != "moves"}
    return res["isError"], res["content"][0]["text"] if res["isError"] else None, data


@pytest.mark.parametrize("model", [False, True])
def test_the_general_call_answers_as_the_tool_of_the_type_does(made, model):
    hub, ids = made
    asked = 0
    for mid in WAYS:
        types = searchable(hub, mid, model)
        for tid in types:
            n = mcp.slug(tid)
            for args in ({}, {"text": "crew"}, {"limit": 1}, {"state": "nowhere"}):
                assert same(call(hub, mid, "search_records", {"type": tid, **args}, model=model)) == \
                    same(call(hub, mid, f"search_{n}", args, model=model)), (mid, tid, args)
            for ref in [r for r in ids.values() if r.startswith(tid + "/")]:
                for said in (ref, ref.split("/")[1]):
                    by_type = call(hub, mid, f"read_{n}", {"id": said}, model=model)
                    general = call(hub, mid, "read_record", {"id": said}, model=model)
                    if said == ref or not by_type["isError"]:
                        assert same(general) == same(by_type), (mid, ref, said)
                    else:
                        assert general["isError"], (mid, ref, said)
                    asked += 1
    assert asked > 20


def test_a_key_or_a_name_finds_the_record_whatever_its_type(made):
    hub, ids = made
    for said in (key(hub, ids["Slip"]), "North slip", "north"):
        assert ok(call(hub, "una", "read_record", {"id": said}, model=True))["ref"] == ids["Slip"], said
    assert ok(call(hub, "una", "search_records", {"type": "slips"}, model=True))["records"][0]["ref"] == ids["Slip"]
    words = refused(call(hub, "una", "search_records", {"type": "Boat"}, model=True), "invalid")
    assert "is no type you may search here" in words and "Slip" in words


def test_nothing_is_said_of_a_record_that_may_not_be_opened(made):
    hub, ids = made
    for ref, mid, model in ((ids["shut"], "bo", False), (ids["shut"], "bo", True), (ids["Dispute"], "bo", True),
                            (ids["Dispute"], "olive", True)):   # (olive's group for disputes is for people only)
        there = hub.records.read(*ref.split("/"))
        absent = f"{ref.split('/')[0]}/nothing-here"
        for said in (ref, ref.split("/")[1], there["meta"].get("key"), there["what"]):
            if not said:
                continue
            for tool, more in (("read_record", {}), ("delete_record", {"version": "1", "reason": "x"}),
                               ("move_record", {"version": "1", "to": "done"})):
                got = call(hub, mid, tool, {"id": said, **more}, model=model)
                assert got["isError"] and there["what"] not in json.dumps(got).replace(said, ""), (mid, ref, tool, said, got)
                if said == ref and tool == "read_record":   # as the tool of the type answers, where there is one
                    n = mcp.slug(ref.split("/")[0])
                    if ref.split("/")[0] in searchable(hub, mid, model):
                        assert got["content"][0]["text"] == call(hub, mid, f"read_{n}", {"id": ref}, model=model)["content"][0]["text"]
                    else:
                        other = call(hub, mid, tool, {"id": absent, **more}, model=model)["content"][0]["text"]
                        assert got["content"][0]["text"].replace(ref, "X") == other.replace(absent, "X")
                        assert got["content"][0]["text"].startswith("there is no record "), got
                if said in (there["meta"].get("key"), there["what"]):   # by a key or a title: the words for one there is not
                    other = call(hub, mid, tool, {"id": "no-such-thing", **more}, model=model)["content"][0]["text"]
                    assert got["content"][0]["text"].replace(said, "X") == other.replace("no-such-thing", "X"), (mid, tool, said)
    # a type they have no tool for is as one that does not exist
    one, other = (refused(call(hub, "bo", "search_records", {"type": t}, model=True), "invalid") for t in ("Dispute", "Nothing"))
    assert one.replace("Dispute", "X") == other.replace("Nothing", "X")


def test_who_sees_a_record_and_may_not_change_it_is_not_offered_the_change(made):
    hub, ids = made
    ref = ids["Vessel"]
    # Bo reads the boats and changes none, while Bo deletes other records: the general tool is listed, and refuses this one
    assert ok(call(hub, "bo", "read_record", {"id": ref}, model=True))["ref"] == ref
    assert "delete_vessel" not in {t["name"] for t in own(hub, "bo")}
    for tool, more in (("delete_record", {"reason": "x"}), ("move_record", {"to": "done"})):
        assert "is not one of the things Bo" in refused(call(hub, "bo", tool, {"id": ref, "version": "1", **more}, model=True), "denied")
    assert version(hub, ref) == "1" and not hub.deleted_mark(hub.records.read(*ref.split("/")))


def test_the_old_names_are_answered_and_not_listed(made):
    hub, ids = made
    shown = {t["name"] for t in mcp.listed(own(hub, "una"))}
    assert {"search_records", "read_record", "move_record"} <= shown
    assert not [n for n in shown if n.startswith(("search_", "read_", "delete_", "move_"))
                and n not in ("search_records", "read_record", "delete_record", "move_record", "move_to_place")]
    assert ok(call(hub, "una", "read_slip", {"id": ids["Slip"].split("/")[1]}, model=True))["ref"] == ids["Slip"]
    update = next(t for t in mcp.listed(own(hub, "una")) if t["name"] == "update_slip")
    assert "read_record" in update["inputSchema"]["properties"]["version"]["description"]


def test_an_agents_list_is_what_the_tools_of_each_type_are(made):
    hub, _ = made
    agents = [m for m in hub.members("agent")]
    assert agents
    for a in agents:
        member = hub.member(a["id"])
        per_type = mcp._tools(hub, y.ORG, member)
        if hub.is_answer_only(member):
            per_type = [t for t in per_type if t["_call"][0] in mcp.web_access.READ_CALLS]
        given = mcp.tools(hub, y.ORG, member)
        assert json.dumps(given, sort_keys=True, default=str) == json.dumps(per_type, sort_keys=True, default=str)
        assert mcp.listed(given) == mcp.listed(per_type)
        msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "read_record", "arguments": {"id": "x"}}}
        assert "Unknown tool" in mcp.handle(hub, y.ORG, member, msg)[0]["error"]["message"]


# ------------------------------------------------------------------------------------------------ the moves
def version(hub, ref):
    return str(hub.records.read(*ref.split("/"))["meta"]["versionId"])


def ways(hub, mid, ref):
    return {w["label"]: w for w in ok(call(hub, mid, "read_record", {"id": ref}, model=True))["moves"]}


def test_a_read_gives_the_ways_on_and_what_each_asks(made):
    hub, ids = made
    slip = ways(hub, "una", ids["Slip"])
    assert slip["Book"]["to"] == "booked" and {(f["field"], f["argument"], f["required"]) for f in slip["Book"]["asks"]} == \
        {("booked_for", "fields", True), ("note", "fields", False)}
    assert slip["Close"]["cannot_be_taken_back"] and "asks" not in slip["Close"]
    refit = ways(hub, "bo", ids["Refit"])
    assert ("days", "answer", True) in {(f["field"], f["argument"], f["required"]) for f in refit["Send to be checked"]["asks"]}
    assert "on_the_page" not in refit["Send to be checked"]


def test_a_move_through_the_general_tool_is_the_types_own(made):
    hub, ids = made
    ref = ids["Slip"]
    args = {"id": ref, "version": version(hub, ref), "to": "booked"}
    general = call(hub, "una", "move_record", args, model=True)
    by_type = call(hub, "una", "move_slip", {**args, "id": ref.split("/")[1]}, model=True)
    assert same(general) == same(by_type) and refused(general, "missing")
    assert "fields.to: give to beside fields" in refused(call(hub, "una", "move_record", {**args, "fields": {"to": "x"}}, model=True), "invalid")
    assert "colour: is not an argument" in refused(call(hub, "una", "move_record", {**args, "fields": {"colour": "red"}}, model=True), "invalid")
    ok(call(hub, "una", "move_record", {**args, "fields": {"booked_for": "Sarah Martin", "note": "Keel"}}, model=True))
    assert hub.records.read(*ref.split("/"))["booked_for"] == "sarah"
    # what is a person's is said to be, and is refused from a chat
    assert ways(hub, "una", ref)["Approve"]["on_the_page"]
    assert "is a person's to decide" in refused(call(hub, "una", "move_record", {"id": ref, "version": version(hub, ref), "to": "approved"}, model=True), "denied")
    assert "changed this record" in refused(call(hub, "una", "move_record", {"id": ref, "version": "1", "to": "free"}, model=True), "invalid")


def test_a_deletion_and_several_changes_go_by_the_general_tools(made):
    hub, ids = made
    ref = ids["Slip"]
    out = ok(call(hub, "una", "change_several", {"changes": [
        {"tool": "move_record", "arguments": {"id": ref, "version": version(hub, ref), "to": "booked", "fields": {"booked_for": "me"}}},
        {"tool": "move_record", "arguments": {"id": "$1", "to": "free"}}]}, model=True))
    assert [r["tool"] for r in out["results"]] == ["move_record", "move_record"] and out["results"][1]["state"] == "free"
    gone = ok(call(hub, "una", "delete_record", {"id": ref, "version": version(hub, ref), "reason": "Made twice"}, model=True))
    assert gone["deleted"]


def test_one_of_each_for_all_servers(made):
    hub, ids = made
    opened = {"core": {}, y.ORG: {}}
    with acting_for(hub, hub.member("una"), y.CLIENT) as me:
        ts = mcp.all_tools(hub, me, opened)
        assert [t["name"] for t in ts if t["_call"][0] == "general" and t["_call"][1] == "read"] == ["all__read_record"]
        got = mcp.call_tool(hub, mcp.ALL, me, "all__read_record", {"id": ids["Slip"]}, opened=opened, ts=ts)
        assert ok(got)["ref"] == ids["Slip"] and ok(got)["moves"]
        # a server this connection may not open: its records are as none at all
        none = {"core": {}}
        assert not [t for t in mcp.all_tools(hub, me, none) if t["_call"][0] == "general"]
