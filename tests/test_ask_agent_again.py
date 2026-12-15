"""A person who holds work an agent passed up to people may send it back to the agents, with a note."""

import pytest

from conftest import M, item_for, quiet
from test_web import server  # noqa: F401 - fixture
from nova.agents.runner import AgentRunner, LocalClient
from nova.hub import Denied, Invalid
from nova.models import ModelGateway, build_prompt

STEP = "propose"  # the workshop's slot proposal: a task an agent may do (skill workshop-slot-proposal)


def _escalated(hub, reason="customer asked for a doctor not here", seen=None):
    """A run whose agent passed its step up to people: (run, item id, jo, the agent)."""
    jo = M(hub, "jo")
    pat = hub.records.search("Customer")[0]
    run = hub.engine.start(jo, "workshop-appointment-request", record=f"Customer/{pat['id']}",
                           inputs={"reason": "annual check-up", "urgency": "routine"})
    answers = {"escalate": True}

    def standin(ctx):
        if seen is not None:
            seen.append(ctx)
        return ({"answer": {}, "escalate": True, "reason": reason} if answers["escalate"] else
                {"answer": {}, "escalate": True, "reason": "still unsure"})
    gw = ModelGateway(hub, standins={"workshop-slot-proposal": standin})
    AgentRunner(LocalClient(hub, "scheduling-agent"), gw, quiet).work_once()
    iid = item_for(hub, run, STEP)
    assert hub.engine.item(iid)["persons_only"]
    return run, iid, jo, gw


def test_a_person_sends_passed_up_work_back_and_the_agent_is_given_their_words(hub):
    seen = []
    run, iid, jo, gw = _escalated(hub, seen=seen)
    eng = hub.engine
    step = eng.step_of(eng.item(iid))[2]
    assert eng.ask_again_refusal(jo, eng.item(iid)) is None
    hub.agents_wanted.clear()
    got = eng.ask_agent_again(jo, iid, "  The doctor is now on the team: try again.  ")
    assert got["status"] == "open" and got["claimed_by"] is None and got["persons_only"] == int(bool(step.persons_only))
    assert got["role"] == step.role and got["note"] == "The doctor is now on the team: try again."
    assert hub.agents_wanted.is_set()
    ev = hub.db.events.find_one({"action": "item.asked_again", "subject": f"item:{iid}"})
    assert ev["actor"] == "jo" and ev["data"]["note"] == got["note"]
    # nobody can ask twice: the agent has it again
    assert eng.ask_again_refusal(jo, got)
    # the agent takes it again, and its context holds what the person said and what it said itself
    scheduling = M(hub, "scheduling-agent")
    assert eng.eligibility(scheduling, got)[0]
    AgentRunner(LocalClient(hub, "scheduling-agent"), gw, quiet).work_once()
    said = seen[-1]["sent_back"]
    assert said["note"] == got["note"] and said["by"] == jo["name"] and "not here" in said["agent_note"]
    _, prompt = build_prompt(scheduling, seen[-1])
    assert "sent this work back to you" in prompt and "The doctor is now on the team" in prompt \
        and "not here" in prompt
    # it passed it up once more: a person may ask again, and the earlier note is replaced
    again = eng.item(iid)
    assert again["persons_only"] and eng.ask_again_refusal(jo, again) is None
    assert eng.ask_agent_again(jo, iid, "Second try")["asked_again"]["note"] == "Second try"


def test_a_person_holding_the_work_may_ask_again_after_taking_it(hub):
    run, iid, jo, _ = _escalated(hub)
    hub.engine.claim(jo, iid)
    assert hub.engine.ask_agent_again(jo, iid, "Try once more")["claimed_by"] is None


def test_ask_again_is_refused_in_words(hub, monkeypatch):
    jo, eng = M(hub, "jo"), hub.engine
    pat = hub.records.search("Customer")[1]  # another customer than the one the escalated run below is about
    fresh = eng.start(jo, "workshop-appointment-request", record=f"Customer/{pat['id']}",
                      inputs={"reason": "annual check-up", "urgency": "routine"})
    fresh_id = item_for(hub, fresh, STEP)
    with pytest.raises(Invalid, match="no agent passed this work up"):  # nothing was passed up
        eng.ask_agent_again(jo, fresh_id, "please")
    run, iid, jo, _ = _escalated(hub)
    with pytest.raises(Invalid, match="say what changed"):
        eng.ask_agent_again(jo, iid, "   ")
    with pytest.raises(Denied, match="only a person"):  # the agent cannot send it back to itself
        eng.ask_agent_again(M(hub, "scheduling-agent"), iid, "again")
    outsider = next(m for m in hub.members("person") if not eng.eligibility(m, eng.item(iid))[0])
    with pytest.raises(Denied):  # a person the item does not reach
        eng.ask_agent_again(outsider, iid, "again")
    monkeypatch.setattr(eng, "_agent_capability", lambda step: None)  # a step that admits no agent
    with pytest.raises(Invalid, match="not work an agent may do"):
        eng.ask_agent_again(jo, iid, "again")
    monkeypatch.undo()
    hub.db.members.set("scheduling-agent", {"status": "disabled"})  # no agent holds the role now
    with pytest.raises(Invalid, match="no agent that can do"):
        eng.ask_agent_again(jo, iid, "again")
    hub.db.members.set("scheduling-agent", {"status": "active"})
    eng.ask_agent_again(jo, iid, "now it can")
    done = {"status": "done"}
    hub.db.items.set(iid, done)
    with pytest.raises(Invalid, match="finished"):
        eng.ask_agent_again(jo, iid, "too late")


def test_the_button_is_for_whoever_holds_the_passed_up_work_and_the_dialog_sends_it_back(hub, server):
    from test_web import addr, call, token
    run, iid, jo, _ = _escalated(hub)
    eng = hub.engine
    chart = addr(hub, run["record"])
    shown = call(server, "GET", chart, token(hub, "jo"))[1]
    assert "Ask the agent again…" in shown and f'href="/items/{iid}/ask-again' in shown
    # not for a person the work does not reach, nor on work nobody passed up
    other = next(m for m in hub.members("person") if not eng.eligibility(m, eng.item(iid))[0] and m["id"] != "jo"
                 and hub.may_read(m, "Customer"))
    assert "Ask the agent again" not in call(server, "GET", chart, token(hub, other["id"]))[1]
    # the dialog says what the agent said, and needs words
    status, dialog = call(server, "GET", f"/items/{iid}/ask-again?_back={chart}", token(hub, "jo"))
    assert status == 200 and "not here" in dialog and "<textarea" in dialog and "data-modal-body" in dialog
    assert 'differently <span class="req" aria-hidden="true">*</span>' in dialog and 'rows="4" required>' in dialog  # its required field has the asterisk
    assert call(server, "GET", f"/items/{iid}/ask-again", token(hub, other["id"]))[0] in (403, 404)
    status, said = call(server, "POST", f"/items/{iid}/ask-again", token(hub, "jo"), form={"note": " ", "_back": chart})
    assert status == 422 and "say what changed" in said and eng.item(iid)["persons_only"]
    status, _ = call(server, "POST", f"/items/{iid}/ask-again", token(hub, other["id"]), form={"note": "me too"})
    assert status == 403 and eng.item(iid)["persons_only"]
    status, _ = call(server, "POST", f"/items/{iid}/ask-again", token(hub, "jo"),
                     form={"note": "It is fixed now", "_back": chart})
    assert status == 303  # back to the record's page
    back = eng.item(iid)
    assert back["note"] == "It is fixed now" and not back["persons_only"] and back["status"] == "open"
    assert "Ask the agent again" not in call(server, "GET", chart, token(hub, "jo"))[1]


def test_the_record_and_item_pages_say_an_agent_passed_the_work_up_and_why(hub, server):
    import html
    from test_web import addr, call, token
    run, iid, jo, _ = _escalated(hub, reason="customer asked for <b>a doctor</b> not here")
    eng = hub.engine
    chart = addr(hub, run["record"])
    agent = M(hub, "scheduling-agent")
    for path in (chart, f"/items/{iid}"):
        page = call(server, "GET", path, token(hub, "jo"))[1]
        assert "passed this to people" in page and e_name(agent) in page, path
        assert "customer asked for &lt;b&gt;a doctor&lt;/b&gt; not here" in page and "<b>a doctor</b>" not in page
        assert "Ask the agent again" in html.unescape(page)  # (the button, and the card's words)
    # someone who may see the record but whom the work does not reach is told too, with no way to act on it
    other = next(m for m in hub.members("person") if not eng.eligibility(m, eng.item(iid))[0] and m["id"] != "jo"
                 and hub.may_read(m, "Customer"))
    seen = call(server, "GET", chart, token(hub, other["id"]))[1]
    assert "passed this to people" in seen and "ask-again" not in seen
    # once sent back, the card goes
    eng.ask_agent_again(jo, iid, "Try again")
    assert 'class="card hand-note passed-up"' not in call(server, "GET", chart, token(hub, "jo"))[1]
    # a person who may not see the work does not get the agent's words
    hidden = next((m for m in hub.members("person") if not hub.may_read(m, "Customer")), None)
    if hidden is not None:
        eng.release(agent, eng.claim(agent, iid)["id"], "second reason", escalate=True)
        assert "second reason" not in call(server, "GET", chart, token(hub, hidden["id"]))[1]


def e_name(agent):
    import html
    return html.escape(agent["name"])


def test_the_history_tells_the_hand_up_and_the_ask_again_and_keeps_both_attempts_of_thinking(hub, server):
    """The agent's hand-up and the person's ask-again are in the record's History in their place in time, with their
    notes; the agent's second take of the work keeps its thinking beside the first take's, not over it."""
    import html
    from test_web import addr, call, token
    eng, jo, agent = hub.engine, M(hub, "jo"), M(hub, "scheduling-agent")
    pat = hub.records.search("Customer")[0]
    run = eng.start(jo, "workshop-appointment-request", record=f"Customer/{pat['id']}",
                    inputs={"reason": "annual check-up", "urgency": "routine"})
    iid = item_for(hub, run, STEP)
    eng.claim(agent, iid)
    eng.think(agent, iid, 1, "First take: no doctor here", end="escalated")
    eng.release(agent, iid, "customer asked for <b>a doctor</b> not here", escalate=True)
    eng.ask_agent_again(jo, iid, "The doctor is now on the team & ready")
    eng.claim(agent, iid)
    eng.think(agent, iid, 1, "Second take, still going")
    eng.think(agent, iid, 1, "Second take: the doctor is here", end="answered")
    rows = list(hub.db.thoughts.find({"item": iid}, sort=[("attempt", 1)]))
    assert [(t["attempt"], t["end"], t["text"]) for t in rows] == [
        (1, "escalated", "First take: no doctor here"), (2, "answered", "Second take: the doctor is here")]
    with pytest.raises(Invalid, match="ended"):  # an attempt that has ended is still not written again
        eng.think(agent, iid, 1, "late")
    assert [t["text"] for t in hub.db.thoughts.find({"item": iid}, sort=[("attempt", 1)])][0] == "First take: no doctor here"
    chart = addr(hub, run["record"])
    page = call(server, "GET", f"{chart}?tab=history&hv=stages", token(hub, "rana"))[1]  # a policy owner reads a hand-off's note
    text = html.unescape(page)
    assert "Scheduling agent passed this to people" in text and "customer asked for &lt;b&gt;a doctor&lt;/b&gt; not here" in page
    assert "<b>a doctor</b>" not in page
    assert f"{jo['name']} asked the agent again" in text and "The doctor is now on the team &amp; ready" in page
    assert text.index("passed this to people") < text.index("asked the agent again")
    assert "Attempt 1:" in text and "Attempt 2:" in text and "First take" in text and "Second take: the doctor is here" in text
    # someone who may not see the work is told neither the notes nor the thinking
    hidden = next((m for m in hub.members("person") if not hub.may_read(m, "Customer")), None)
    if hidden is not None:
        other = call(server, "GET", f"{chart}?tab=history&hv=stages", token(hub, hidden["id"]))
        assert "ready" not in other[1] and "a doctor" not in other[1]
