"""Comments over MCP (#510, phase 4): a person's chat comments as they would on the page, tells people by name, never names one
who is out of sight, and never sets an agent to work."""
import json

import pytest

import mcp_yard as y
from mcp_yard import call, ok, refused
from nova import mcp
from nova.hub import Invalid
from nova.live import live_of
from nova.mentions import mentions_of

AGENT = "yard-agent"
QUOTE = {**y._type("Quote", "yardwork", [{"name": "margin", "label": "Margin", "type": "string", "scheme": "disputes"}])}
PACK = y.overlay("comments", types=[QUOTE])


def _build(hub):
    una, olive = hub.member("una"), hub.member("olive")

    def make(t, who=una, **v):
        return f"{t}/{hub.create_record(who, t, v)['id']}"
    crew = make("Crew", olive, what="Night crew", people=["bo", "sarah", "olive"], private=True)
    return {"errand": make("Errand", what="Fetch the winch"), "crew": crew, "quote": make("Quote", what="Refit price"),
            "chore": make("Chore", olive, what="Clean the bilge", crew={"reference": crew}), "dispute": make("Dispute", olive, what="Berth 4")}


@pytest.fixture
def hub_ids(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return y.yard("mcp_comments", PACK, _build)


def comment(hub, mid, ref, body, *, model=True, **args):
    return call(hub, mid, "add_comment", {"record": ref, "body": body, **args}, sid=mcp.CORE, model=model)


def notices(hub, mid):
    return [m for m in hub.db.mentions.find({"member": mid})]


def threads(hub, ref):
    return list(hub.db.live_comments.find({"ref": ref}))


# ------------------------------------------------------------------------------------------ writing one
def test_a_comment_tells_the_person_named_and_says_a_chat_wrote_it(hub_ids):
    from nova.web.live_pages import LivePages
    hub, ids = hub_ids
    after = y.last_seq(hub)
    out = ok(comment(hub, "una", "Fetch the winch", "It is on the quay.", tell=["Olive", "Sarah Martin"]))
    [c] = threads(hub, ids["errand"])
    assert (c["by"], c["body"], c["mentions"], c["model"]) == ("una", "@olive @sarah It is on the quay.", ["olive", "sarah"], True)
    assert (out["comment"], out["told"], out["link"]) == (c["id"], ["Olive Ash", "Sarah Martin"], f"/records/{ids['errand']}#{c['id']}")
    assert len(notices(hub, "olive")) == len(notices(hub, "sarah")) == 1
    evs = {e["action"]: e for e in y.events(hub, after)}
    assert evs["comment.added"]["cause"] == evs["mcp.called"]["seq"] and evs["comment.added"]["data"]["via"] == "model"
    assert "in a chat" in LivePages._agent_mark(None, c)
    ok(comment(hub, "una", ids["errand"], "Mine.", model=False))
    assert "model" not in threads(hub, ids["errand"])[1]


def test_two_of_a_name_are_both_given_back_and_nothing_is_written(hub_ids):
    hub, ids = hub_ids
    res = comment(hub, "una", ids["errand"], "Ready.", tell=["Olive", "Sarah"])
    refused(res, "which")
    assert {m["id"] for m in res["structuredContent"]["matches"][0]["matches"]} == {"member:sarah", "member:s-chen"}
    assert not threads(hub, ids["errand"]) and not notices(hub, "olive")


def test_one_who_may_not_read_the_record_is_never_named(hub_ids):
    hub, ids = hub_ids

    def words(who, body):
        out = refused(comment(hub, "bo", ids["chore"], body, tell=[who] if who else []), "invalid")
        return out.replace(who or body.split()[0], "WHO")
    assert words("s-chen", "Ready.") == words("nemo", "Ready.")  # she is not on the crew
    text = words("", "@s-chen ready?")  # nor by her id, written in the words
    assert text == words("", "@nemo ready?") and "Chen" not in text
    assert not threads(hub, ids["chore"])
    ok(comment(hub, "bo", ids["chore"], "Ready.", tell=["Sarah"]))  # the one Sarah who is


@pytest.mark.parametrize("model", [True, False])
def test_a_member_who_is_switched_off_is_told_of_no_comment_and_no_answer(hub_ids, model):
    """In both ways of commenting, by name and by an ``@id`` in the words: refused as a name nobody has is, nothing written."""
    hub, ids = hub_ids
    c = live_of(hub).comment(hub.member("olive"), ids["errand"], "Who has it, @sarah?")
    hub.set_status(hub.member("finn"), "sarah", "disabled", "left the yard")
    for more in ({}, {"thread": c["id"]}):
        def words(who, body):
            out = refused(comment(hub, "una", ids["errand"], body, tell=[who] if who else [], model=model, **more), "invalid")
            return out.replace(who or body.split()[0], "WHO")
        assert words("Sarah Martin", "Ready.") == words("Nemo Nobody", "Ready.")
        assert words("", "@sarah ready?") == words("", "@nemo ready?")
        assert [(x["id"], len(x["replies"])) for x in threads(hub, ids["errand"])] == [(c["id"], 0)] and len(notices(hub, "sarah")) == 1
        with pytest.raises(Invalid, match="Sarah Martin is no longer active here"):  # nor past the tool, on the page's own way
            live_of(hub).reply(hub.member("una"), ids["errand"], c["id"], "@sarah ready?") if more else \
                live_of(hub).comment(hub.member("una"), ids["errand"], "@sarah ready?")
    ok(comment(hub, "una", ids["errand"], "Ready.", tell=["Olive"], thread=c["id"], model=model))


def test_a_record_out_of_sight_is_not_there(hub_ids):
    hub, ids = hub_ids
    for ref in (ids["chore"], ids["dispute"]):  # a private crew's, a type she may not read
        for tool, args in (("add_comment", {"body": "Hello.", "tell": ["Olive"]}), ("read_comments", {})):
            text = refused(call(hub, "s-chen", tool, {"record": ref, **args}, sid=mcp.CORE, model=True), "not_found")
            assert "Olive" not in text and text.endswith(f"there is no {ref}")
    assert not threads(hub, ids["chore"])


# ------------------------------------------------------------------------------------------ agents
def test_a_chat_asks_no_agent_and_an_agent_comments_as_before(hub_ids):
    hub, ids = hub_ids
    una = hub.member("una")
    assert "an agent" in refused(comment(hub, "una", ids["errand"], f"@{AGENT} price it"), "invalid")
    refused(comment(hub, "una", ids["errand"], "Price it.", tell=["Estimating agent"]), "invalid")
    assert not threads(hub, ids["errand"])
    c = live_of(hub).comment(una, ids["errand"], f"@{AGENT} price it")  # the person asks it on the page
    [row] = notices(hub, AGENT)
    mentions_of(hub).reply(hub.member(AGENT), row["id"], "It is 40.")
    ok(comment(hub, "una", ids["errand"], "Are you sure?", thread=c["id"]))
    assert len(notices(hub, AGENT)) == 1  # her chat's words in its thread do not bring it back
    live_of(hub).reply(una, ids["errand"], c["id"], "Are you sure?")
    assert len(notices(hub, AGENT)) == 2  # hers do
    said = mentions_of(hub).thread(ids["errand"], c["id"], hub.member(AGENT))["replies"]
    assert said[1]["body"].startswith("[WRITTEN BY A MODEL IN A PERSON'S CHAT") and said[2]["body"] == "Are you sure?"
    assert not {"add_comment", "read_comments"} & {t["name"] for t in mcp.tools(hub, mcp.CORE, hub.member(AGENT))}


# ------------------------------------------------------------------------------------------ reading them, and several at once
def test_the_comments_are_read_and_one_is_answered(hub_ids):
    hub, ids = hub_ids
    live = live_of(hub)
    c = live.comment(hub.member("olive"), ids["quote"], "Too low?", quote="Refit")
    live.comment(hub.member("olive"), ids["quote"], "The margin is 4%", quote="4%", field="margin")
    out = ok(call(hub, "bo", "read_comments", {"record": "Refit price"}, sid=mcp.CORE, model=True))
    [got] = out["comments"]  # not the one on a field he may not read
    assert (got["id"], got["by"], got["words"], got["on"], got["replies"]) == (c["id"], "Olive Ash", "Too low?", "Refit", [])
    ok(comment(hub, "bo", ids["quote"], "It covers the paint.", thread=got["id"]))
    [got] = ok(call(hub, "bo", "read_comments", {"record": ids["quote"]}, sid=mcp.CORE, model=True))["comments"]
    assert got["replies"][0]["by"] == "Bo Zwicker" and "It covers the paint." in got["replies"][0]["words"]


def test_a_comment_is_part_of_a_plan(hub_ids):
    hub, ids = hub_ids
    una, opened = hub.member("una"), {"core": {"client": "chat"}, y.ORG: {"client": "desk"}}

    def plan(*changes):
        return mcp.handle(hub, mcp.ALL, una, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "all__change_several", "arguments": {"changes": list(changes)}}}, opened=opened)[0]["result"]
    make = {"tool": "organization__create_errand", "arguments": {"what": "Fetch rope"}}
    say = {"tool": "core__add_comment", "arguments": {"record": "$1", "body": "For Friday.", "tell": ["Olive"]}}
    before = hub.db.records.count({})
    refused(plan(make, say, {"tool": "organization__create_errand", "arguments": {"what": "Two", "doer": "Sarah"}}), "which")
    assert hub.db.records.count({}) == before and not notices(hub, "olive") and not hub.db.live_comments.count({})
    out = ok(plan(make, say))["results"]
    assert [c["ref"] for c in hub.db.live_comments.find({})] == [out[0]["ref"]] and len(notices(hub, "olive")) == 1
    assert "change_several" not in json.dumps([t["name"] for t in mcp.tools(hub, mcp.CORE, una)])
