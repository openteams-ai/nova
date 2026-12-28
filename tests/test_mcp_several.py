"""Several changes in one MCP call (#510, to settle 19): all of them are saved, or none, and every one refused says why."""
import json

import pytest

import mcp_yard as y
from mcp_yard import call, ok, refused
from nova import acting, mcp

def _writer(pack):  # an agent let write records of its own: it is still given no plan to confirm
    pack["members"].append({"id": "deck-agent", "kind": "agent", "name": "Deck agent", "sponsor": "una", "groups": ["shipwright"],
                            "profile": {"model": "standin", "max_risk": "low", "skills": ["job-estimate"], "direct_writes": True}})


PACK = y.overlay("several", change=_writer)
SEVERAL = "change_several"


def _build(hub):
    una, olive = hub.member("una"), hub.member("olive")

    def make(t, who=una, **v):
        return f"{t}/{hub.create_record(who, t, v)['id']}"
    ids = {"kestrel": make("Vessel", name="Kestrel", hull="TW-12"),
           "closed": make("Crew", olive, what="Night crew", people=["s-chen", "olive"], private=True)}
    for n in range(1, 11):
        ids[f"e{n}"] = make("Errand", what=f"Errand number {n}", doer="bo")
    return ids


@pytest.fixture
def hub_ids(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return y.yard("mcp_several", PACK, _build)


def read(hub, ref):
    return hub.records.read(*ref.split("/", 1))


def edit(ref, version="1", **fields):
    return {"tool": "update_errand", "arguments": {"id": ref.split("/")[1], **({"version": version} if version else {}), **fields}}


def make(**fields):
    return {"tool": "create_errand", "arguments": fields}


def several(hub, mid, *changes, **kw):
    return call(hub, mid, SEVERAL, {"changes": list(changes)}, **kw)


def state(hub):
    return {r["_id"]: r["data"] for r in hub.db.records.find({})}


# ------------------------------------------------------------------------------------------ all or none
@pytest.mark.parametrize("model", [False, True])
def test_one_bad_change_in_ten_writes_none(hub_ids, model):
    hub, ids = hub_ids
    before, versions = state(hub), hub.db.record_versions.count({})
    tens = [edit(ids[f"e{n}"], doer="Mel") for n in range(1, 11)]
    tens[6] = edit(ids["e7"], doer="Nobody Here")
    text = refused(several(hub, "una", *tens, model=model), "invalid")
    assert "nothing was saved" in text and "change 7 (update_errand)" in text and "change 8" not in text
    assert state(hub) == before and hub.db.record_versions.count({}) == versions
    tens[6] = edit(ids["e7"], doer="Mel")
    out = ok(several(hub, "una", *tens, model=model))
    assert [r["change"] for r in out["results"]] == list(range(1, 11))
    assert {read(hub, ids[f"e{n}"])["doer"] for n in range(1, 11)} == {"mel"}


def test_every_refused_change_is_said_at_once_and_what_follows_one_is_not_tried(hub_ids):
    hub, ids = hub_ids
    n = hub.count_records(hub.member("una"), "Errand")
    res = several(hub, "una", make(what="Look", doer="Nobody Here"), make(what="After it", about="$1"),
                  edit(ids["e1"], version="7", doer="Mel"), edit(ids["e2"], doer="Sarah"), make(what="Fine"))
    said = {c["change"]: " ".join([c["reason"], *c["problems"]]) for c in res["structuredContent"]["changes"]}
    assert set(said) == {1, 2, 3, 4}
    assert "not tried" in said[2] and "you started from version 7" in said[3] and "Sarah Chen" in said[4]
    [which] = res["structuredContent"]["matches"]  # which of two people is asked of the change it is about
    assert which["change"] == 4 and len(which["matches"]) == 2
    assert hub.count_records(hub.member("una"), "Errand") == n


def test_when_all_that_is_wrong_is_a_name_the_answer_asks_which(hub_ids):
    hub, ids = hub_ids
    refused(several(hub, "una", edit(ids["e1"], doer="Sarah"), edit(ids["e2"], doer="Bo")), "which")


def test_a_change_out_of_reach_undoes_the_rest_and_names_nothing(hub_ids):
    hub, ids = hub_ids
    before = state(hub)
    res = several(hub, "bo", edit(ids["e1"], doer="Mel"),
                  {"tool": "create_chore", "arguments": {"what": "Look", "crew": ids["closed"]}}, model=True)
    assert res["isError"] and state(hub) == before and "Night" not in json.dumps(res)


# ------------------------------------------------------------------------------------------ one builds on another
def test_a_later_change_is_about_the_record_of_an_earlier_one(hub_ids):
    hub, ids = hub_ids
    out = ok(several(hub, "una", make(what="Fetch rope", boat="Kestrel"), make(what="Coil it, for $5", about="$1"),
                     {"tool": "update_errand", "arguments": {"id": "$2", "doer": "Bo"}},
                     {"tool": "update_errand", "arguments": {"id": "$3", "mender": "Bo"}}))
    first, second = out["results"][0]["ref"], out["results"][1]["ref"]
    rec = read(hub, second)
    assert rec["about"]["reference"] == first and (rec["doer"], rec["mender"]) == ("bo", "bo")
    assert rec["what"] == "Coil it, for $5"  # a number stands for a record only where a record is asked for
    text = refused(several(hub, "una", make(what="Look", about="$2"), make(what="Fine")), "invalid")
    assert "has no change 2 before it" in text
    text = refused(several(hub, "una", {"tool": "create_vessel", "arguments": {"name": "Tern"}}, make(what="Look", about="$1")), "invalid")
    assert "is not a dispute or errand" in text


def test_a_record_changed_twice_takes_the_version_it_was_read_at_and_no_older_one(hub_ids):
    hub, ids = hub_ids
    ok(several(hub, "una", edit(ids["e1"], doer="Mel"), edit(ids["e1"], what="Second")))
    assert (read(hub, ids["e1"])["doer"], read(hub, ids["e1"])["what"]) == ("mel", "Second")
    now = read(hub, ids["e1"])["meta"]["versionId"]
    text = refused(several(hub, "una", edit(ids["e1"], version=str(now), doer="Bo"), edit(ids["e1"], version="1", what="Third")), "invalid")
    assert "change 2 (" in text and "you started from version 1" in text
    text = refused(several(hub, "una", edit(ids["e2"], version=None, doer="Mel")), "invalid")
    assert "version: is required" in text


@pytest.mark.parametrize("model", [False, True])
def test_a_plan_does_not_say_there_is_a_record_kept_from_the_caller(hub_ids, model):
    hub, ids = hub_ids
    hidden = hub.create_record(hub.member("olive"), "Chore", {"what": "Night watch", "crew": {"reference": ids["closed"]}})["id"]

    def twice(rid):  # the second change to a record takes the version it is at now, where they may know it
        change = {"tool": "update_chore", "arguments": {"id": rid, "what": "Mine"}}
        return refused(several(hub, "bo", change, change, model=model), "invalid")
    assert twice(hidden) == twice("0" * 20)


# ------------------------------------------------------------------------------------------ what it may hold
def test_a_deletion_and_a_tool_not_theirs_are_no_part_of_it(hub_ids):
    hub, ids = hub_ids
    gone = {"tool": "delete_errand", "arguments": {"id": ids["e1"].split("/")[1], "version": "1", "reason": "done"}}
    for bad in (gone, {"tool": "create_dispute", "arguments": {"what": "Look"}}, {"tool": SEVERAL, "arguments": {"changes": []}}):
        text = refused(several(hub, "una", edit(ids["e2"], doer="Mel"), bad), "invalid")
        assert "is not a tool that can be one of several changes" in text
    assert read(hub, ids["e1"]) and read(hub, ids["e2"])["doer"] == "bo"


def test_it_is_a_persons_and_their_models_and_never_an_agents(hub_ids):
    hub, _ = hub_ids

    def names(member):
        return {t["name"] for t in mcp.tools(hub, y.ORG, member)}
    agents = names(hub.member("deck-agent"))
    assert "create_errand" in agents and SEVERAL not in agents and SEVERAL in names(hub.member("una"))
    with acting.acting_for(hub, hub.member("una"), y.CLIENT) as me:
        assert SEVERAL in names(me)
    assert SEVERAL not in {t["name"] for t in mcp.tools(hub, "core", hub.member("una"))}  # nothing there it could hold


# ------------------------------------------------------------------------------------------ the track
def test_each_change_is_on_the_track_as_its_own_call(hub_ids):
    hub, ids = hub_ids
    after = y.last_seq(hub)
    out = ok(several(hub, "una", make(what="Fetch rope"), edit(ids["e1"], doer="Mel"), model=True))
    evs = y.events(hub, after)
    called = {e["data"]["tool"]: e for e in evs if e["action"] == "mcp.called"}
    whole = called.pop(SEVERAL)
    assert set(called) == {"create_errand", "update_errand"} and all(e["cause"] == whole["seq"] for e in called.values())
    made = next(e for e in evs if e["action"] == "record.created" and e["subject"] == out["results"][0]["ref"])
    assert made["cause"] == called["create_errand"]["seq"] and made["data"]["via"] == "model"
    after = y.last_seq(hub)
    several(hub, "una", make(what="Fetch rope"), edit(ids["e2"], doer="Sarah"))
    evs = y.events(hub, after)
    assert [e["action"] for e in evs if e["action"].startswith(("mcp.", "record."))] == ["mcp.refused", "mcp.called"]
    no = next(e for e in evs if e["action"] == "mcp.refused")
    assert [(c["change"], c["tool"]) for c in no["data"]["changes"]] == [(2, "update_errand")] and "Sarah" not in json.dumps(no["data"])


def test_on_the_one_address_changes_go_to_each_tools_own_server(hub_ids):
    hub, ids = hub_ids
    una = hub.member("una")
    opened = {"core": {"client": "chat"}, y.ORG: {"client": "desk"}}

    def rpc(method, **params):
        return mcp.handle(hub, mcp.ALL, una, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, opened=opened)[0]
    listed = [t["name"] for t in rpc("tools/list")["result"]["tools"] if "several" in t["name"]]
    assert listed == ["all__change_several"]  # one, not one for each server
    after = y.last_seq(hub)
    res = rpc("tools/call", name=listed[0], arguments={"changes": [
        {"tool": "organization__create_errand", "arguments": {"what": "Fetch rope"}},
        {"tool": "organization__update_errand", "arguments": {"id": ids["e1"].split("/")[1], "version": "1", "about": "$1"}}]})["result"]
    ok(res)
    called = [(e["subject"], e["data"]["tool"], e["data"].get("client")) for e in reversed(y.events(hub, after)) if e["action"] == "mcp.called"]
    assert called == [("mcp:all", "all__change_several", None), ("mcp:organization", "create_errand", "desk"),
                      ("mcp:organization", "update_errand", "desk")]
