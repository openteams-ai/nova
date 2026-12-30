"""An agent's work queue (#87): what it is at, what waits for it in the order its worker takes it, and what it passed to people,
as each member may see it (``Hub.agent_queue``)."""

from datetime import timedelta

import pytest

from conftest import dms_org, item_for, M, make_doc, scheme_write
from nova import clock
from nova.hub import member_ref
from nova.live import Live
from test_journey import _visit

AGENT = "scheduling-agent"


@pytest.fixture
def asked(hub):
    """Three visits whose next work is the scheduling agent's: (hub, the open items, oldest first, the first one's record)."""
    made = [_visit(hub, upto="requested", family=f) for f in ("MacLeod", "Nair", "Haddad")]
    return hub, [item_for(hub, run, "propose") for run, _ in made], made[0][1]


def ids(rows):
    return [x["item"]["id"] for x in rows]


def queue(hub, who="amara", agent=AGENT):
    return hub.agent_queue(M(hub, who), agent)


def test_what_waits_is_in_the_order_its_worker_takes_it_urgent_then_due_then_age(asked):
    hub, (first, second, third), ref = asked
    for iid, due in ((first, None), (second, "2027-03-02T09:00:00Z"), (third, "2027-03-01T09:00:00Z")):
        hub.db.items.set(iid, {"due_at": due, "priority": None})
    inbox = lambda: [i["id"] for i in hub.engine.inbox(M(hub, AGENT), titles=False) if i["kind"] == "task"]   # noqa: E731
    assert [i for i in ids(queue(hub)["waiting"]) if i in (first, second, third)] == [third, second, first]
    hub.db.items.set(first, {"priority": "urgent"})
    got = queue(hub)
    assert ids(got["waiting"]) == inbox() and got["waiting"][0]["item"]["id"] == first
    assert got["now"] == got["passed"] == [] and got["hidden"] == 0
    row = got["waiting"][0]
    assert (row["ref"], row["title"], row["state"]) == (ref, "Propose a slot", "no-worker") and row["since"]


def test_what_it_took_is_under_now_and_what_it_could_not_do_or_gave_to_people_apart_with_its_words(asked):
    hub, (first, second, third), _ = asked
    agent = M(hub, AGENT)
    hub.note_worker(AGENT)
    hub.engine.claim(agent, first)
    hub.engine.claim(agent, second)
    hub.engine.think(agent, second, 1, "No slot fits.", end="failed", model="ollama/thinker")
    hub.engine.release(agent, second, "no slot fits what was asked", escalate=True)
    got = queue(hub)
    assert ids(got["now"]) == [first] and got["now"][0]["state"] == "running" and ids(got["waiting"]) == [third]
    assert [(x["item"]["id"], x["state"], x["why"]) for x in got["failed"]] == [(second, "failed", "no slot fits what was asked")]
    assert got["passed"] == [] and hub.agent_queue_counts()[AGENT] == {"now": 1, "waiting": 1, "failed": 1, "passed": 0}
    hub.engine.claim(agent, third)
    hub.engine.release(agent, third, "two slots fit", escalate=True)
    got = queue(hub)
    assert (ids(got["failed"]), ids(got["passed"])) == ([second], [third])


def test_what_it_passed_on_is_said_for_two_weeks(asked, monkeypatch):
    hub, (first, *_), _ = asked
    agent = M(hub, AGENT)
    hub.engine.claim(agent, first)
    hub.engine.release(agent, first, "no slot fits what was asked", escalate=True)
    real = clock.instant()
    for days, there in ((13, True), (15, False)):
        monkeypatch.setattr(clock, "instant", lambda d=days: real + timedelta(days=d))
        assert (first in ids(queue(hub)["passed"])) is there, days


def test_work_a_person_does_is_in_no_queue(hub):
    _visit(hub, upto="reading")
    assert all(not any(n.values()) for a, n in hub.agent_queue_counts().items() if a == AGENT)


@pytest.fixture
def questions(hub):
    dms_org(hub)
    rana = M(hub, "rana")
    at = "Document/" + make_doc(hub, rana, {"title": "Visitors", "number": "SOP-021", "status": "draft"})["id"]
    scheme_write(hub, [("scheme:documents", "viewer", member_ref("scribe-agent"))])
    hub._live = Live(hub)
    for said in ("@scribe-agent who signs visitors in?", "@scribe-agent and who signs them out?"):
        hub._live.comment(rana, at, said)
    return hub, at, list(hub.db.mentions.find({"ref": at, "member": "scribe-agent"}, sort=[("at", 1), ("_id", 1)]))


def test_a_question_that_names_it_is_there_until_it_is_answered(questions):
    hub, at, (one, two) = questions
    asked = lambda group: [x["mention"]["id"] for x in queue(hub, "rana", "scribe-agent")[group] if x["mention"]]   # noqa: E731
    assert sorted(asked("waiting")) == sorted([one["id"], two["id"]]) and queue(hub, "rana", "scribe-agent")["waiting"][-1]["ref"] == at
    hub._live.mentions.context(M(hub, "scribe-agent"), one["id"])
    assert asked("now") == [one["id"]] and asked("waiting") == [two["id"]]
    hub._live.mentions.reply(M(hub, "scribe-agent"), one["id"], "The front desk does.")
    assert asked("now") == [] and asked("waiting") == [two["id"]]
    hub.db.mentions.set(two["id"], {"declined": True, "declined_at": two["at"]})
    assert asked("failed") == [two["id"]] and asked("waiting") == []


def test_work_out_of_a_reader_s_reach_is_counted_and_not_listed(questions, monkeypatch):
    hub, at, _ = questions
    groups = ("now", "waiting", "failed", "passed")
    before, mine = queue(hub, "rana", "scribe-agent"), queue(hub, "scribe-agent", "scribe-agent")
    assert mine["hidden"] == 0                                              # the agent sees all of its own; a person the same but for the count
    assert sum(len(before[g]) for g in groups) + before["hidden"] == sum(len(mine[g]) for g in groups)
    assert sum(x["ref"] == at for x in before["waiting"]) == 2
    real = type(hub).kept_from
    monkeypatch.setattr(type(hub), "kept_from", lambda self, member, ref, **kw: True if ref == at and member["id"] == "rana"
                        else real(self, member, ref, **kw))   # the document's space is kept from them
    got = queue(hub, "rana", "scribe-agent")
    assert got["hidden"] == before["hidden"] + 2 and all(x["ref"] != at for g in groups for x in got[g])
    assert hub.agent_queue_counts()["scribe-agent"]["waiting"] == len(mine["waiting"])   # what is hidden is counted there too


def test_a_step_a_reader_may_not_see_is_counted_and_not_listed(hub):
    run, _ = _visit(hub, upto="in-progress")
    hub.engine.complete(M(hub, "amara"), item_for(hub, run, "end"), {"transcript": "x" * 50, "visit_type": "minor", "minutes": 10})
    draft = item_for(hub, run, "draft")
    seen, unseen = queue(hub, "amara", "scribe-agent"), queue(hub, "jo", "scribe-agent")
    assert draft in ids(seen["waiting"]) and draft not in ids(unseen["waiting"])
    assert unseen["hidden"] - seen["hidden"] == len(seen["waiting"]) - len(unseen["waiting"]) > 0
