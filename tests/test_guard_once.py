"""A step's check may mark a problem as one to be fixed if possible (``nova.fields.ONCE``, core 1.84): an agent's answer is
refused for it once on a take of the work and its next answer is taken with it, while unmarked problems refuse as they did;
a person is never refused for it. Nova knows the agent was told from its own track. On the field station
(``tests/station.py``), whose scout drafts a briefing the keeper then reads."""

import threading
from http.server import ThreadingHTTPServer

import pytest

import station
from conftest import item_for
from nova.agents.runner import AgentRunner, HttpClient, LocalClient
from nova.fields import ONCE
from nova.hub import Invalid
from nova.models import ModelGateway
from nova.web.server import App, make_handler
from station import firm  # noqa: F401 - a fixture

NICE = "the chart's labels run into each other"
MUST = "the note must name the harbour"
ANSWER = {"title": "Survey", "body": "What the documents say."}


@pytest.fixture
def check(monkeypatch, firm):  # noqa: F811
    """The station, and a function that sets what the briefing's check finds wrong with any answer."""
    found = []
    monkeypatch.setitem(firm.pack.guards, "station-brief", lambda values, ctxview: list(found))

    def finds(*problems):
        found[:] = problems
    return firm, finds


def answer(hub, item, who=station.AGENT, **more):
    hub.engine.complete(hub.member(who), item, {**ANSWER, **more})


def refused(hub, item, who=station.AGENT) -> list[str]:
    with pytest.raises(Invalid) as no:
        answer(hub, item, who)
    return no.value.problems


def done(hub, run) -> bool:
    return run_step(hub, run, "review")["state"] == "done"


def run_step(hub, run, step):
    return hub.engine.run(run["id"])["steps"][step]


def on_track(hub, item) -> list[list[str]]:
    rows = hub.db.events.find({"subject": f"item:{item}", "action": "item.answer_refused"}, sort=[("seq", 1)])
    return [r["data"]["problems"] for r in rows]


def test_a_marked_problem_refuses_an_agent_once_in_words_without_the_mark_and_then_the_answer_is_taken(check):
    hub, finds = check
    run, item = station.brief_item(hub)
    finds(ONCE + NICE)
    hub.engine.claim(hub.member(station.AGENT), item)
    assert refused(hub, item) == [NICE]
    assert on_track(hub, item) == [[NICE]]
    answer(hub, item)
    assert done(hub, run)


def test_marked_and_unmarked_both_refuse_first_and_only_the_unmarked_after_that(check):
    hub, finds = check
    run, item = station.brief_item(hub)
    finds(ONCE + NICE, MUST)
    hub.engine.claim(hub.member(station.AGENT), item)
    assert refused(hub, item) == [NICE, MUST]
    assert refused(hub, item) == [MUST]
    assert refused(hub, item) == [MUST]  # an unmarked one refuses as often as it is there
    finds(ONCE + NICE)
    answer(hub, item)
    assert done(hub, run)


def test_work_released_is_told_afresh_without_being_claimed_again(check):
    hub, finds = check
    _, item = station.brief_item(hub)
    finds(ONCE + NICE)
    scout = hub.member(station.AGENT)
    hub.engine.claim(scout, item)
    assert refused(hub, item) == [NICE]
    hub.engine.release(scout, item)
    assert refused(hub, item) == [NICE]


def test_work_passed_up_to_people_and_asked_of_the_agent_again_is_told_afresh(check):
    hub, finds = check
    run, item = station.brief_item(hub)
    finds(ONCE + NICE)
    scout = hub.member(station.AGENT)
    hub.engine.claim(scout, item)
    assert refused(hub, item) == [NICE]
    hub.engine.release(scout, item, "the source is missing", escalate=True)
    hub.engine.ask_agent_again(hub.member("priya"), item, "It is filed now.")
    assert refused(hub, item) == [NICE]
    answer(hub, item)
    assert done(hub, run)


def test_claiming_the_work_begins_a_take(check):
    hub, finds = check
    _, item = station.brief_item(hub)
    finds(ONCE + NICE)
    assert refused(hub, item) == [NICE]  # answered without claiming it, as a tool may
    hub.engine.claim(hub.member(station.AGENT), item)
    assert refused(hub, item) == [NICE]


def test_an_agent_that_never_claims_is_told_once_and_afresh_after_the_work_was_completed(check):
    hub, finds = check
    run, item = station.brief_item(hub)
    finds(ONCE + NICE)
    assert refused(hub, item) == [NICE]
    answer(hub, item)
    assert done(hub, run)
    finds()
    hub.engine.complete(hub.member("priya"), item_for(hub, run, "look"), {"outcome": "redraft", "changes": "Shorter."})
    finds(ONCE + NICE)
    assert item_for(hub, run, "redo") == item  # the same piece of work, taken again
    assert refused(hub, item) == [NICE]


def test_one_agent_being_told_does_not_stand_for_another(check, monkeypatch):
    hub, finds = check
    # a second agent beside the scout: listed for the internet, as the step's sources ask
    monkeypatch.setitem(hub.pack.internet, "agents", [station.AGENT, "drafter"])
    hub._create_member({"id": f"pack:{hub.pack.id}", "kind": "installer"}, {
        "id": "drafter", "kind": "agent", "name": "Drafting agent", "title": "Drafts", "sponsor": "sophie",
        "roles": [station.AGENT],
        "profile": {"model": "standin", "max_risk": "low", "skills": ["station-brief"]}})
    _, item = station.brief_item(hub)
    finds(ONCE + NICE)
    assert refused(hub, item) == [NICE]
    assert refused(hub, item, "drafter") == [NICE]


def keepers_turn(hub, finds):
    """A briefing drafted and now with its keeper to read: ``(run, item)``, a step for people whose check is the same."""
    run, item = station.brief_item(hub)
    answer(hub, item)
    return run, item_for(hub, run, "look")


def keep(hub, item, member=None):
    hub.engine.complete(member or hub.member("priya"), item, {"outcome": "keep"})


def test_a_person_is_never_refused_for_a_marked_problem(check):
    hub, finds = check
    run, item = keepers_turn(hub, finds)
    finds(ONCE + NICE, MUST)
    with pytest.raises(Invalid) as no:
        keep(hub, item)
    assert no.value.problems == [MUST]
    finds(ONCE + NICE)
    keep(hub, item)
    assert run_step(hub, run, "look")["state"] == "done"


def test_a_person_s_checked_decision_is_not_refused_for_one(check):
    hub, finds = check
    run, item = keepers_turn(hub, finds)
    priya = hub.member("priya")
    keep(hub, item)
    step = hub.workflow("station-brief")[0].step("close")
    step.checked, step.skill = True, "station-brief"
    close = item_for(hub, run, "close")
    finds(ONCE + NICE, MUST)
    with pytest.raises(Invalid) as no:
        hub.engine.decide(priya, close, "close")
    assert no.value.problems == [MUST]
    finds(ONCE + NICE)
    hub.engine.decide(priya, close, "close")
    assert hub.db.items.get(close)["status"] not in ("open", "claimed")


@pytest.fixture(params=["local", "http"])
def client(request, check):
    """The scout's client, in the process or over the served API with its own token."""
    hub, _ = check
    if request.param == "local":
        yield LocalClient(hub, station.AGENT)
        return
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    token = hub.issue_token(hub.member("sophie"), station.AGENT, "test")
    yield HttpClient(f"http://127.0.0.1:{httpd.server_port}", token)
    httpd.shutdown()
    httpd.server_close()


@pytest.mark.parametrize("found, told", [((ONCE + NICE,), NICE), ((ONCE + NICE, MUST), f"{NICE}; {MUST}")])
def test_the_runner_gives_the_model_the_words_without_the_mark(check, client, found, told):
    """The first answer comes back to the model with what was wrong; the second still has it. With only the marked problem
    the second is taken; with an unmarked one too, the work goes to a person for that one alone."""
    hub, finds = check
    run, item = station.brief_item(hub)
    finds(*found)
    given = []

    def drafts(ctx):
        given.append(ctx["step"].get("instructions") or "")
        return {"answer": dict(ANSWER), "escalate": False, "reason": "drafted"}
    standins = {**hub.pack.standins, "station-brief": drafts,
                "research:station-brief": lambda ctx: {"text": "", "calls": []}}  # it reads nothing first
    AgentRunner(client, ModelGateway(hub, standins=standins), lambda *a: None).work_once()
    assert len(given) == 2
    assert f"Your previous answer was not accepted: {told}\n" in given[1] and ONCE not in given[1]
    if MUST in found:
        row = hub.db.items.get(item)
        assert row["persons_only"] and row["note"] == f"answer refused twice: {MUST}"
    else:
        assert done(hub, run)
