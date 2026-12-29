"""Work a person has only because they have the record it is about (``"assign_to": "{{record.meta.assignee}}"``), done for them from their
own chat: only where its step says ``"from_their_chat": true``, and for nobody else (``acting._their_own``, #510). In the yard of
``test_work_in_places.py``: a chore is Bo's to do, and Finn's to look at."""
import copy
import json

import pytest

from conftest import M
from nova import acting, workflows
from nova.hub import Denied
from test_work_in_places import CHORE, FLOW, built, chore, make, stored

ON_THE_PAGE = "only a person does this: open it in Nova"


def flow(state="todo", **step) -> dict:
    """The chore's workflow, with ``step`` said of the work in ``state``."""
    doc = copy.deepcopy(FLOW)
    next(s for s in doc["state"] if s["id"] == state)["work"][0].update(step)
    return doc


def work(hub, ref) -> dict:
    """The one piece of work under way on the record, a task or a decision."""
    (run,) = hub.db.runs.find({"record": ref, "status": "running"})
    (item,) = hub.db.items.find({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}, "kind": {"$in": ["task", "gate"]}})
    return item


def in_force(hub, doc) -> None:
    hub.approve_workflow(M(hub, "finn"), doc["id"], hub.propose_workflow(M(hub, "una"), json.dumps(doc), "who may do it")["version"])


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return built(tmp_path_factory, monkeypatch, key="from-their-chat", exits={e["id"]: ["everyone"] for e in FLOW["edge"]})   # no group's work


def refused(hub, who, ref) -> str | None:
    """Why the chat of ``who`` may not do the work on the record now, or None."""
    with acting.acting_for(hub, M(hub, who), "desk-model") as me:
        ok, why = hub.engine.eligibility(me, work(hub, ref))
    return None if ok else why


def by_chat(hub, member, ref, **answer) -> None:
    with acting.acting_for(hub, M(hub, member), "desk-model") as me:
        hub.engine.complete(me, work(hub, ref)["id"], answer)


def a_chore(hub) -> str:
    return chore(hub, make(hub, "Dock", name="Website"))


def test_the_chat_of_whoever_has_the_record_does_its_work(hub):
    in_force(hub, flow(from_their_chat=True))
    ref = a_chore(hub)
    assert refused(hub, "bo", ref) is None
    by_chat(hub, "bo", ref, who="bo", outcome="look-at")
    assert stored(hub, ref)["stage"] == "looking"
    (done,) = hub.db.events.find({"action": "item.completed", "run_id": work(hub, ref)["run_id"]})
    assert (done["actor"], done["data"]["via"]) == ("bo", "model")                                   # theirs, and marked as a model's


def test_nobody_elses_chat_does_it(hub):
    in_force(hub, flow(from_their_chat=True))
    ref = a_chore(hub)
    assert refused(hub, "una", ref) == ON_THE_PAGE
    with pytest.raises(Denied, match=ON_THE_PAGE):
        by_chat(hub, "una", ref, who="una", outcome="look-at")
    hub.assign(M(hub, "bo"), ref, "una")                                                     # given on, it is Una's chat's, no more Bo's
    assert (refused(hub, "una", ref), refused(hub, "bo", ref)) == (None, ON_THE_PAGE)


def test_without_the_key_a_chat_is_refused_as_ever(hub):
    ref = a_chore(hub)
    assert refused(hub, "bo", ref) == ON_THE_PAGE
    with pytest.raises(Denied, match=ON_THE_PAGE):
        by_chat(hub, "bo", ref, who="bo", outcome="look-at")
    assert hub.engine.eligibility(M(hub, "bo"), work(hub, ref))[0] and stored(hub, ref)["stage"] == "todo"   # on the page it is theirs


def test_an_organization_that_takes_the_key_off_is_obeyed_at_once(hub):
    in_force(hub, flow(from_their_chat=True))
    ref = a_chore(hub)
    assert refused(hub, "bo", ref) is None
    in_force(hub, flow())
    assert refused(hub, "bo", ref) == ON_THE_PAGE                                            # begun on the version that said it
    without = a_chore(hub)
    assert refused(hub, "bo", without) == ON_THE_PAGE
    in_force(hub, flow(from_their_chat=True))
    assert refused(hub, "bo", ref) is None and refused(hub, "bo", without) == ON_THE_PAGE     # that one began on a version that doesn't say it


def test_work_for_people_only_is_done_on_the_page(hub):
    in_force(hub, flow(persons_only=True))
    assert refused(hub, "bo", a_chore(hub)) == ON_THE_PAGE


def test_work_given_by_name_or_waiting_for_a_group_is_done_on_the_page(hub):
    in_force(hub, flow(from_their_chat=True))
    ref = a_chore(hub)
    hub.db.items.set(work(hub, ref)["id"], {"role": "shipwright"})                           # a group takes its ways out too
    assert refused(hub, "bo", ref) == ON_THE_PAGE
    hub.db.items.set(work(hub, ref)["id"], {"role": None})
    by_chat(hub, "bo", ref, who="bo", outcome="look-at")
    assert work(hub, ref)["assignee"] == "finn" and refused(hub, "finn", ref) == ON_THE_PAGE


def test_a_decision_is_never_a_chats(hub):
    doc = flow(from_their_chat=True)
    doc["state"][1]["work"][0] = {"id": "look", "title": "Look at it", "kind": "gate", "signer": "person", "meaning": "I looked at it",
                                  "assign_to": "{{record.meta.assignee}}"}
    in_force(hub, doc)
    ref = a_chore(hub)
    by_chat(hub, "bo", ref, who="bo", outcome="look-at")
    assert work(hub, ref)["kind"] == "gate" and refused(hub, "bo", ref) == ON_THE_PAGE


def test_a_way_on_that_somebody_signs_is_taken_on_the_page(hub):
    in_force(hub, flow(from_their_chat=True))
    ref = a_chore(hub)
    assert refused(hub, "bo", ref) is None
    signed = {"from": ["todo"], "to": "looking", "label": "Ask for a look", "sign": "I did this"}
    kind = {**CHORE, "signature": [{"meaning": "I did this"}], "lifecycle": {**CHORE["lifecycle"], "transition": [signed, *CHORE["lifecycle"]["transition"]]}}
    hub.approve(M(hub, "finn"), "type", "Chore", hub.propose("type", M(hub, "una"), json.dumps(kind))["version"])
    assert refused(hub, "bo", ref) == ON_THE_PAGE                                            # one way out is enough: which one is taken is said last
    with pytest.raises(Denied, match=ON_THE_PAGE):
        by_chat(hub, "bo", ref, who="bo", outcome="look-at")
    assert stored(hub, ref)["stage"] == "todo"


def test_an_agent_of_its_own_never_gets_it(hub):
    in_force(hub, flow(from_their_chat=True))
    ref = a_chore(hub)
    agent = hub.member("yard-agent")
    assert agent["kind"] == "agent" and hub.engine.eligibility(agent, work(hub, ref)) == (False, "it is assigned to someone else")
    with pytest.raises(Denied):
        hub.engine.complete(agent, work(hub, ref)["id"], {"who": "bo", "outcome": "look-at"})


@pytest.mark.parametrize("state, step", [
    ("todo", {"assign_to": "bo"}), ("todo", {"assign_to": "{{record.looked_at_by}}"}), ("todo", {"persons_only": True}),
    ("todo", {"gates": [{"gate": "a-person"}]}), ("todo", {"risk": "high"}),
    ("looking", {"kind": "gate", "signer": "person", "meaning": "I looked at it", "assign_to": "{{record.meta.assignee}}"}), ("looking", {})])
def test_the_key_is_refused_where_it_would_say_more(state, step):
    doc = flow(state, from_their_chat=True, **step)
    if step.get("kind") == "gate":
        doc["state"][1]["work"][0].pop("fields")
    said = [p for p in problems(doc) if "from_their_chat" in p]
    assert len(said) == 1 and "plain work given to whoever has the record" in said[0], problems(doc)
    assert not [p for p in problems(flow(from_their_chat=True)) if "from_their_chat" in p]
    assert [p for p in problems(flow(from_their_chat="yes")) if "from_their_chat is true or false" in p]


def problems(doc) -> list[str]:
    try:
        workflows.parse(json.dumps(doc))
    except workflows.DefinitionError as exc:
        return exc.problems
    return []
