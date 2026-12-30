"""Giving a record to someone over MCP (``assign_record``, part of #510): the record page's own Change beside its assignee, by plain
names, for a record of any type, alone or as one of several changes."""
import json

import pytest

import mcp_yard as y
from conftest import notices_told
from mcp_yard import call, ok, refused
from nova import acting, mcp
from nova.web.server import App
from test_module_added_pages import _at


def _posted(pack):  # everyone reads a posting, and only the leads write one
    pack["schemes"].append({"id": "posted", "name": "Posted", "record_types": ["Posting"]})
    pack["access"]["schemes"]["posted"] = {"view": ["everyone"], **{a: ["yard-lead"] for a in ("create", "edit", "delete", "move")}}


POSTING = y._type("Posting", "posted", [])
LOCKER = y._type("Locker", "yardwork", [{"name": "keeper", "label": "Keeper", "type": "member"}], assignee="keeper")   # its own field says who has it
ROUND = y._type("Round", "yardwork", [{"name": "stage", "type": "choice", "choices": ["open", "done"]}],    # it has stages, so one of them is work
                lifecycle={"field": "stage", "initial": "open", "terminal": ["done"], "transition": [{"from": ["open"], "to": "done", "label": "Finish"}]})
PACK = y.overlay("assign", types=[POSTING, LOCKER, ROUND], change=_posted)


def _build(hub):
    una, olive = hub.member("una"), hub.member("olive")

    def make(t, who=una, **v):
        return f"{t}/{hub.create_record(who, t, v)['id']}"
    crew = make("Crew", olive, what="Night crew", people=["bo", "sarah", "olive"], private=True)
    return {"errand": make("Errand", what="Fetch the winch"), "crew": crew, "posting": make("Posting", what="Slip closed"),
            "chore": make("Chore", olive, what="Clean the bilge", crew={"reference": crew}), "locker": make("Locker", what="Locker four", keeper="una"),
            "rounds": [make("Round", what="Walk the slips") for _ in range(2)], "dispute": make("Dispute", olive, what="Berth 4")}


@pytest.fixture
def hub_ids(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return y.yard("mcp_assign", PACK, _build)


def give(hub, mid, record, to, *, model=True):
    return call(hub, mid, "assign_record", {"record": record, "to": to}, sid=mcp.CORE, model=model)


def has(hub, ref):
    return hub.assignee_of(hub.records.read(*ref.split("/", 1)))


def on_all(hub, mid, *changes):
    """Several changes, by a chat connected to the core's server and the organization's at one address."""
    with acting.acting_for(hub, hub.member(mid), y.CLIENT) as me:
        return mcp.call_tool(hub, mcp.ALL, me, "all__change_several", {"changes": [{"tool": t, "arguments": a} for t, a in changes]},
                             ts=mcp.all_tools(hub, me, [mcp.CORE, y.ORG]))


# ------------------------------------------------------------------------------------------ one record
def test_a_record_of_any_type_goes_to_the_person_named(hub_ids):
    hub, ids = hub_ids
    key = hub.records.read(*ids["errand"].split("/"))["meta"]["key"]
    after = y.last_seq(hub)
    out = ok(give(hub, "una", key.lower(), "Olive"))
    assert has(hub, ids["errand"]) == "olive"
    assert (out["ref"], out["assignee"], out["version"], out["link"]) == (
        ids["errand"], {"id": "member:olive", "name": "Olive Ash"}, "1", f"/records/{ids['errand']}")     # no new version, as on its page
    evs = {e["action"]: e for e in y.events(hub, after)}
    assert evs["record.assigned"]["cause"] == evs["mcp.called"]["seq"] and evs["record.assigned"]["data"]["to"] == "olive"
    ok(give(hub, "olive", "Clean the bilge", "bo", model=False))
    ok(give(hub, "una", "Locker four", "Émilie"))
    assert (has(hub, ids["chore"]), has(hub, ids["locker"])) == ("bo", "e-roy")
    assert hub.records.read(*ids["locker"].split("/"))["keeper"] == "e-roy"


def test_whoever_is_given_it_from_a_chat_is_told_as_they_are_from_the_page(hub_ids):
    hub, ids = hub_ids
    told = []
    for n, ref in enumerate(ids["rounds"]):
        if n:
            ok(give(hub, "una", ref, "Olive"))
        else:
            assert App(hub, dev=False).handle("POST", f"/records/{ref}/assign", _at(hub, "una", **{"content-type": "application/x-www-form-urlencoded"}), b"to=olive")[0] == 303
        key = hub.key_of(ref)
        [notice] = [i for i in notices_told(hub, {"kind": "notice", "assignee": "olive"}) if key in json.dumps(i, default=str)]
        told.append((notice["title"].replace(key, "KEY"), notice["priority"], notice["status"]))
    assert told[0] == told[1] and hub.member("una")["name"] in told[0][0]


def test_a_model_gives_with_the_persons_rights_and_no_more(hub_ids):
    hub, ids = hub_ids
    ok(give(hub, "olive", ids["dispute"], "me", model=False))                                       # Olive's own, by a group for people only
    gone = [refused(give(hub, "olive", ref, "me"), "not_found").replace(ref, "X") for ref in (ids["dispute"], "Dispute/none")]
    assert len(set(gone)) == 1                                                                      # a model acting for Olive does not hold it
    refused(give(hub, "mel", "Slip closed", "me"), "denied")                                        # nor does it get what Mel may not do
    assert (has(hub, ids["dispute"]), has(hub, ids["posting"])) == ("olive", "una")


def test_two_of_a_name_are_both_given_back_and_nothing_changes(hub_ids):
    hub, ids = hub_ids
    res = give(hub, "una", "Fetch the winch", "Sarah")
    refused(res, "which")
    assert {m["id"] for m in res["structuredContent"]["matches"][0]["matches"]} == {"member:sarah", "member:s-chen"} and has(hub, ids["errand"]) == "una"
    ok(give(hub, "una", "Fetch the winch", "member:s-chen"))
    assert has(hub, ids["errand"]) == "s-chen"


def test_only_one_who_can_open_it_can_have_it_and_the_others_are_not_told_apart_from_nobody(hub_ids):
    hub, ids = hub_ids
    said = [refused(give(hub, "olive", ids["chore"], who), "invalid").replace(who, "X") for who in ("Mel", "Nobody Here", "yard-agent")]
    assert len(set(said)) == 1 and "is nobody who may be chosen here" in said[0] and has(hub, ids["chore"]) == "olive"
    gone = [refused(give(hub, "s-chen", ref, "me"), "not_found").replace(ref, "X") for ref in (ids["chore"], "Chore/none")]
    assert len(set(gone)) == 1                                                                      # nor is a record they may not open told from none


def test_one_who_may_not_say_who_has_it_is_refused_in_the_pages_words_and_named_nobody(hub_ids):
    hub, ids = hub_ids
    text = refused(give(hub, "mel", "Slip closed", "Sarah"), "denied")
    code, _, page = App(hub, dev=False).handle("GET", f"/records/{ids['posting']}/assign", _at(hub, "mel"), b"")
    assert code == 200 and text.rstrip(".") in page.decode() and text.startswith("You cannot say who has this: ") and "Martin" not in text
    assert has(hub, ids["posting"]) == "una"


def test_it_is_a_persons_tool_and_never_an_agents(hub_ids):
    hub, _ = hub_ids
    [t] = [t for t in mcp.tools(hub, mcp.CORE, hub.member("bo")) if t["name"] == "assign_record"]
    assert t["annotations"]["destructiveHint"] is False
    for mid in ("yard-agent", "dock-portal"):
        assert "assign_record" not in {t["name"] for t in mcp.tools(hub, mcp.CORE, hub.member(mid))}


# ------------------------------------------------------------------------------------------ one of several
def test_a_plan_makes_a_record_gives_it_to_someone_and_changes_another_in_one_go(hub_ids):
    hub, ids = hub_ids
    out = ok(on_all(hub, "una", ("organization__create_errand", {"what": "Paint the mast"}), ("core__assign_record", {"record": "$1", "to": "Olive"}),
                    ("core__assign_record", {"record": "Fetch the winch", "to": "s-chen"}),
                    ("organization__update_errand", {"id": "Fetch the winch", "version": "1", "what": "Fetch the big winch"})))
    assert has(hub, out["results"][0]["ref"]) == "olive" and has(hub, ids["errand"]) == "s-chen"
    before = len(hub.records.search("Errand", limit=None))
    refused(on_all(hub, "una", ("organization__create_errand", {"what": "Scrape the hull"}), ("core__assign_record", {"record": "$1", "to": "Sarah"})), "which")
    assert len(hub.records.search("Errand", limit=None)) == before                                  # who is not settled: nothing is made either


def test_a_change_after_it_goes_by_the_version_that_was_read(hub_ids):
    hub, ids = hub_ids
    ref = ids["locker"]

    def then(version, what):
        args = {"id": ref, "what": what, **({"version": version} if version else {})}
        return on_all(hub, "una", ("core__assign_record", {"record": ref, "to": "bo"}), ("organization__update_locker", args))
    ok(then("1", "Locker five"))                                                                    # giving it wrote version 2 itself
    now = hub.records.read(*ref.split("/"))
    assert (now["what"], now["keeper"], now["meta"]["versionId"]) == ("Locker five", "bo", "3")
    ok(give(hub, "una", ref, "olive"))
    refused(then("3", "Locker six"), "conflict", "invalid")                                         # read before somebody gave it to another
    assert "version: is required" in refused(then(None, "Locker six"), "invalid")
    now = hub.records.read(*ref.split("/"))
    assert (now["what"], now["keeper"]) == ("Locker five", "olive")
