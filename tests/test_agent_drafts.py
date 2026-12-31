"""An agent asked to write a draft beside whoever has a task (``nova/agent_drafts.py``, #510): it writes in the comments and nowhere else, gets no
right by it, and never finishes, moves or approves the task. In the yard of ``tasks_yard.py``, whose agent is let open its tasks."""
import json

import pytest

import test_doable_everyday as chat
from conftest import M, quiet
from nova import acting, mcp, schema
from nova.agents.runner import AgentRunner, LocalClient
from nova.hub import Denied, Invalid
from nova.live import live_of
from nova.models import ModelGateway
from nova.web.server import App
from tasks_yard import a_yard, go, has, reviewed, space, status, stored, task, work
from test_web import call, server, token  # noqa: F401 - server is a fixture

AGENT = "yard-agent"


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    def edit(doc):   # its group reads the spaces and the tasks, and writes neither
        for scheme in ("spaces", "tasks"):
            doc["access"]["schemes"][scheme]["view"] = ["everyone", "shipwright"]
    return a_yard(tmp_path_factory, monkeypatch, edit=edit, key="tasks-yard-agent")


@pytest.fixture
def ref(hub):
    return task(hub, space(hub))   # Bo's, made by Bo


def may(hub, member) -> dict:
    """What the member may do, by type and as a whole, and which spaces and tasks they are shown."""
    m = hub.member(member)
    return {"groups": sorted(m["roles"]), "of types": {t: [a for a in ("view", "create", "edit", "delete", "move") if hub.allowed(m, a, ("type", t))]
                                                       for t in hub.type_ids()},
            "shown": sorted(f"{t}/{r['id']}" for t in ("Space", "Task") for r in hub.search_records(m, t, limit=None))}


def answers(hub, body="First sand the cleats, then fit them.") -> list:
    """The agent's round of its own inbox, on a model that writes ``body``."""
    return AgentRunner(LocalClient(hub, AGENT), ModelGateway(hub, standins={"mention": lambda ctx: {"body": body}}, scripted=True), quiet).work_once()


def thread(hub, ref) -> list[dict]:
    [t] = live_of(hub).comments(M(hub, "bo"), ref)
    return [t, *t["replies"]]


# ------------------------------------------------------------------------------------------------ what it is
def test_whoever_has_the_task_keeps_it_and_the_agent_is_asked_in_its_comments(hub, ref):
    was = stored(hub, ref)
    hub.ask_agent(M(hub, "mel"), ref, AGENT, "List the steps.")
    now = stored(hub, ref)
    assert (has(hub, ref), work(hub, ref)["assignee"], now["meta"]["agent"]) == ("bo", "bo", AGENT)
    assert {**now, "meta": {**now["meta"], "agent": None}} == {**was, "meta": {**was["meta"], "agent": None}}               # not a word, no version
    assert [c["body"] for c in thread(hub, ref)] == [f"@{AGENT} List the steps. @bo has it and finishes it."]
    assert [i["title"] for i in hub.engine.inbox(M(hub, "bo")) if (i.get("output") or {}).get("mention")]                    # Bo is told that Mel asked
    assert "Estimating agent was asked to write a draft" in [r["text"] for r in hub.record_timeline(M(hub, "bo"), ref)]


def test_it_writes_a_draft_and_nothing_else(hub, ref):
    hub.ask_agent(M(hub, "bo"), ref, AGENT)
    was, item = stored(hub, ref), work(hub, ref)
    assert answers(hub)
    draft = thread(hub, ref)[-1]
    assert (draft["by"], draft["body"]) == (AGENT, "First sand the cleats, then fit them.")
    assert stored(hub, ref) == was and work(hub, ref) == item and status(hub, ref) == "to-do"


def test_having_a_task_gives_it_no_access(hub, ref):
    closed = task(hub, space(hub, "Vault", people=["mel"]), "Count the keys", who="mel")
    before = may(hub, AGENT)
    assert ref in before["shown"] and closed not in before["shown"] and before["of types"]["Task"] == ["view"]
    hub.ask_agent(M(hub, "bo"), ref, AGENT)
    assert may(hub, AGENT) == before
    with pytest.raises(Invalid, match="agents that can open this record"):                  # one it can't open is never given to it
        hub.ask_agent(M(hub, "mel"), closed, AGENT)
    assert "agent" not in stored(hub, closed)["meta"] and may(hub, AGENT) == before


def test_it_never_finishes_moves_or_approves_it(hub):
    ref = task(hub, reviewed(hub))
    hub.ask_agent(M(hub, "bo"), ref, AGENT)
    agent = hub.member(AGENT)

    def refused():
        at, item = status(hub, ref), work(hub, ref)
        assert not hub.engine.eligibility(agent, item)[0]
        for way in ("begin", "finish", "send", "approve", "send-back", "drop"):
            with pytest.raises((Denied, Invalid)):
                (hub.engine.decide(agent, item["id"], way, "") if item["kind"] == "gate" else hub.engine.complete(agent, item["id"], {"outcome": way}))
        for to in hub.record_type("Task").states():
            with pytest.raises((Denied, Invalid)):
                hub.move_record(agent, ref, to, comment="It is ready.")
        with pytest.raises((Denied, Invalid)):
            hub.update_record(agent, ref, {"status": "done"})
        with pytest.raises((Denied, Invalid)):
            hub.assign(agent, ref, "una")
        for name, args in (("move_task", {"id": ref[5:], "version": stored(hub, ref)["meta"]["versionId"], "to": "done"}),
                           ("update_task", {"id": ref[5:], "version": stored(hub, ref)["meta"]["versionId"], "title": "Done"})):
            assert mcp.call_tool(hub, "tasks", agent, name, args)["isError"]
        assert (status(hub, ref), work(hub, ref)["id"], stored(hub, ref)["title"]) == (at, item["id"], "Fit the cleats")
    refused()
    go(hub, "bo", ref, "begin")
    refused()
    go(hub, "bo", ref, "send")
    assert work(hub, ref)["kind"] == "gate"                                                  # someone else's to approve
    refused()
    assert stored(hub, ref)["meta"]["agent"] == AGENT


# ------------------------------------------------------------------------------------------------ who asks, and until when
def test_only_a_person_asks_and_on_the_page(hub, ref):
    with acting.acting_for(hub, M(hub, "bo"), "desk") as me, pytest.raises(Denied, match="only a person asks an agent to write"):
        hub.ask_agent(me, ref, AGENT)
    with pytest.raises(Denied, match="only a person asks an agent to write"):
        hub.ask_agent(hub.member(AGENT), ref, AGENT)
    with pytest.raises(Invalid, match="agents that can open this record"):
        hub.ask_agent(M(hub, "bo"), ref, "una")
    assert "agent" not in stored(hub, ref)["meta"] and not live_of(hub).comments(M(hub, "bo"), ref)


def test_given_to_someone_else_or_finished_no_agent_writes_for_it(hub, ref):
    hub.ask_agent(M(hub, "bo"), ref, AGENT)
    hub.assign(M(hub, "bo"), ref, "una")
    assert "agent" not in stored(hub, ref)["meta"]                                           # Una may ask again
    hub.ask_agent(M(hub, "una"), ref, AGENT)
    hub.update_record(M(hub, "una"), ref, {"title": "Fit all the cleats"})
    assert stored(hub, ref)["meta"]["agent"] == AGENT                                        # an edit leaves it as it is
    go(hub, "una", ref, "begin", "finish")
    assert hub.draft_agent(stored(hub, ref)) is None
    with pytest.raises(Denied, match="the work on it is finished"):
        hub.ask_agent(M(hub, "una"), ref, AGENT)


def test_an_agent_that_is_switched_off_writes_for_nobody(hub, ref):
    hub.ask_agent(M(hub, "bo"), ref, AGENT)
    assert hub.draft_agent(stored(hub, ref))["id"] == AGENT
    hub.set_status(M(hub, "una"), AGENT, "disabled", "Not this week")
    assert hub.draft_agent(stored(hub, ref)) is None and hub.draft_agents(ref) == []


# ------------------------------------------------------------------------------------------------ the page
def test_the_dialog_of_who_has_it_asks_an_agent_and_takes_it_off(hub, server, ref):  # noqa: F811
    bo = token(hub, "bo")
    code, page = call(server, "GET", f"/records/{ref}/assign", bo)
    assert code == 200 and "An agent writes a draft" in page and "Estimating agent" in page and "Take Estimating agent off" not in page
    call(server, "POST", f"/records/{ref}/assign/agent", bo, form={"do": "ask", "agent": AGENT, "ask": "Say what to buy."})
    assert stored(hub, ref)["meta"]["agent"] == AGENT and thread(hub, ref)[0]["body"] == f"@{AGENT} Say what to buy."
    page = call(server, "GET", f"/records/{ref}", bo)[1]
    assert "Estimating agent</a> writes a draft" in page
    history = call(server, "GET", f"/records/{ref}?tab=history&hv=stages", bo)[1]
    assert "Estimating agent was asked to write a draft" in history
    assert [(r["before"], r["after"]) for r in hub.history_rows(M(hub, "bo"), ref) if r["change"] == "Writes a draft"] == [("—", "Estimating agent")]
    page = call(server, "GET", f"/records/{ref}/assign?_back=/records/Task", bo)[1]          # opened from a list, both forms go back to it
    assert "Take Estimating agent off" in page and page.count('name="_back" value="/records/Task"') == 2
    seen = hub.record_journey_token(M(hub, "bo"), ref)
    call(server, "POST", f"/records/{ref}/assign/agent", bo, form={"do": "drop"})
    assert hub.record_journey_token(M(hub, "bo"), ref) != seen                               # a page left open asks for the news
    assert "agent" not in stored(hub, ref)["meta"] and "writes a draft" not in call(server, "GET", f"/records/{ref}", bo)[1]
    code, page = call(server, "POST", f"/records/{ref}/assign/agent", bo, form={"do": "ask", "agent": "una", "ask": "Write it."})
    assert code == 422 and "agents that can open this record" in page and "Write it." in page


def test_a_type_that_does_not_say_so_has_none_of_it(hub, server):  # noqa: F811
    at = space(hub)
    assert "An agent writes a draft" not in call(server, "GET", f"/records/{at}/assign", token(hub, "mel"))[1]
    with pytest.raises(Denied, match="no agent is asked to write for spaces"):
        hub.ask_agent(M(hub, "mel"), at, AGENT)


def test_a_type_with_its_own_field_for_who_has_it_cannot_say_so():
    doc = {"id": "Repair", "label": "Repair", "scheme": "yardwork", "title": "{name}", "agent_drafts": True, "assignee": "keeper",
           "field": [{"name": "name", "required": True}, {"name": "keeper", "type": "member"}]}
    with pytest.raises(schema.DefinitionError) as no:
        schema.parse(json.dumps(doc))
    assert "agent_drafts: an agent is asked beside the assignee the core keeps" in str(no.value.problems)
    with pytest.raises(schema.DefinitionError) as no:
        schema.parse(json.dumps({**doc, "agent_drafts": "yes", "assignee": None}))
    assert "agent_drafts: true or false" in str(no.value.problems)


def test_a_chat_fills_in_the_question_for_an_agent_and_the_person_sends_it(hub, ref):
    can = chat.offered(hub, "bo", ref)
    assert AGENT in can["record.agent"]["needs"][0]["choices"] and "record.agent_stop" not in can
    out = chat.ok(chat.do(hub, "bo", "record.agent", ref, agent=AGENT, ask="List the steps."))
    assert out["done"] is False and out["link"] == f"/records/{ref}/assign"
    assert not live_of(hub).comments(M(hub, "bo"), ref) and "agent" not in stored(hub, ref)["meta"]   # nothing is asked
    assert hub.prepared_ask(M(hub, "bo"), ref)["ask"] == "List the steps." and hub.prepared_ask(M(hub, "mel"), ref) is None
    assert "Choose one of the agents" in chat.refused(chat.do(hub, "bo", "record.agent", ref, agent="nobody"), "invalid")
    with acting.acting_for(hub, M(hub, "bo"), "desk-model") as me, pytest.raises(Denied, match="only a person asks"):
        hub.ask_agent(me, ref, AGENT)
    page = App(hub, dev=True).page_assign({"me": M(hub, "bo"), "query": {}, "headers": {}, "path": "", "method": "GET"}, *ref.split("/"))
    assert "List the steps." in page and "Your chat filled this in: check it before you send it" in page
    hub.ask_agent(M(hub, "bo"), ref, AGENT, "List the steps.")
    assert hub.prepared_ask(M(hub, "bo"), ref) is None
    assert hub.db.events.find_one({"subject": ref, "action": "record.ask_written_in_chat"})
    chat.ok(chat.do(hub, "bo", "record.agent_stop", ref, "remove_it"))
    assert "agent" not in stored(hub, ref)["meta"]
    closed = task(hub, space(hub, "Vault", people=["mel"]), "Survey the keel", who="mel")
    chat.kept_out(chat.do(hub, "bo", "record.agent", closed, agent=AGENT))
    chat.kept_out(chat.do(hub, "bo", "record.agent_stop", closed, "remove_it"))
