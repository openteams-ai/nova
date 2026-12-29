"""How often the runner asks a model for a step's answer: twice in the ordinary case (an answer refused comes back with why), once
more when an answer ran out of room, in words that say what to leave out, and once more when the first was refused only for
what an agent is told of once (``nova.fields.ONCE``). Never more than three times, whatever goes wrong
with them. On the field station's briefing (``tests/station.py``), over both of the runner's clients."""

import pytest

import station
from nova import models
from nova.agents.runner import AgentRunner
from nova.fields import ONCE
from nova.hub import Invalid
from nova.models import ModelError, ModelGateway, OutOfRoom
from station import firm  # noqa: F401 - a fixture
from test_guard_once import ANSWER, MUST, NICE, answer, check, client, done  # noqa: F401 - check and client are fixtures

ROOM = OutOfRoom("the model ran out of tokens before finishing its answer")
RAN_OUT = "ran out of room before it was finished"
CLEAN = ()


@pytest.fixture
def scout(check, client):  # noqa: F811
    """The scout with a briefing to draft, and a function that has it work through ``script``: for each time its model is asked,
    what the model raises, or what the step's check finds wrong with the answer it gives. It gives back the instructions each
    call was given; a call past the end of the script fails the test."""
    hub, finds = check
    run, item = station.brief_item(hub)

    def works(*script):
        given = []

        def drafts(ctx):
            given.append(ctx["step"].get("instructions") or "")
            assert len(given) <= len(script), "asked once more than it should be"
            now = script[len(given) - 1]
            if isinstance(now, Exception):
                raise now
            finds(*now)
            return {"answer": {**ANSWER, "title": f"Draft {len(given)}"}, "escalate": False, "reason": "drafted"}
        standins = {**hub.pack.standins, "station-brief": drafts,
                    "research:station-brief": lambda ctx: {"text": "", "calls": []}}  # it reads nothing first
        AgentRunner(client, ModelGateway(hub, standins=standins), lambda *a: None).work_once()
        assert len(given) == len(script)
        return given
    works.hub, works.run, works.item = hub, run, item
    return works


def note(scout) -> str:
    """Why the work went to a person."""
    row = scout.hub.db.items.get(scout.item)
    assert row["persons_only"] and not done(scout.hub, scout.run)
    return row["note"]


def test_an_answer_that_ran_out_of_room_is_asked_for_once_more_and_told_what_it_may_leave_out(scout):
    first, second = scout(ROOM, CLEAN)
    assert done(scout.hub, scout.run)
    assert RAN_OUT not in first and second.startswith(first)
    said = second.removeprefix(first)
    assert RAN_OUT in said and "Answer more briefly." in said
    assert "Still answer every required field: title, body." in said     # what the step requires is never what to leave out
    assert "These are optional: gaps. Leave empty any of them" in said
    assert "not accepted" not in said                                    # nothing was refused


def test_an_answer_that_runs_out_of_room_twice_goes_to_a_person(scout):
    scout(ROOM, ROOM)
    assert note(scout) == f"model failed: {ROOM}"


def test_any_other_error_of_the_model_goes_to_a_person_at_once(scout):
    scout(ModelError("the model did not return JSON"))
    assert note(scout) == "model failed: the model did not return JSON"


@pytest.mark.parametrize("script, state", [((ModelError("connection refused"),), "failed"), (([MUST], [MUST]), "passed")])
def test_a_model_that_gave_no_answer_failed_and_one_whose_answers_were_refused_passed_it_on(scout, script, state):
    scout(*script)   # it thought nothing, so there is no thinking that says how it ended
    assert scout.hub.agent_work_state(scout.hub.db.items.get(scout.item))["state"] == state


def test_an_ordinary_refusal_is_answered_twice(scout):
    _, second = scout([MUST], [MUST])
    assert note(scout) == f"answer refused twice: {MUST}" and RAN_OUT not in second


def test_a_refusal_and_an_answer_out_of_room_together_end_at_the_third_answer(scout):
    _, second, third = scout([MUST], ROOM, [MUST])
    assert note(scout) == f"answer refused twice: {MUST}"
    assert "Draft 1" in second and "Draft 1" in third and RAN_OUT in third   # what was refused is still there to be put right
    assert third.count("Your previous answer was not accepted") == 1


def test_what_ran_out_of_room_is_still_said_after_the_shorter_answer_is_refused(scout):
    _, _, third = scout(ROOM, [MUST], CLEAN)
    assert done(scout.hub, scout.run)
    assert "Draft 2" in third and MUST in third and third.count(RAN_OUT) == 1


def test_a_refusal_only_for_what_is_told_once_leaves_the_real_retry(scout):
    _, second, third = scout([ONCE + NICE], [ONCE + NICE, MUST], CLEAN)
    assert done(scout.hub, scout.run)
    assert f"not accepted: {NICE}\n" in second and f"not accepted: {MUST}\n" in third
    assert "Draft 2" in third and "Draft 1" not in third     # only the last answer and what was wrong with it


def test_after_it_the_third_answer_refused_goes_to_a_person(scout):
    scout([ONCE + NICE], [MUST], [MUST])
    assert note(scout) == f"answer refused three times: {MUST}"


def test_a_first_refusal_with_any_other_problem_keeps_two_answers(scout):
    scout([ONCE + NICE, MUST], [MUST])
    assert note(scout) == f"answer refused twice: {MUST}"


@pytest.mark.parametrize("script, why", [
    ((ROOM, [ONCE + NICE], [MUST]), f"answer refused twice: {MUST}"),
    (([ONCE + NICE], ROOM, [MUST]), f"answer refused twice: {MUST}"),
    (([ONCE + NICE], [MUST], ROOM), f"model failed: {ROOM}")])
def test_both_together_still_end_at_the_third_answer(scout, script, why):
    scout(*script)
    assert note(scout) == why


def test_the_hub_says_which_refusal_was_only_for_what_is_told_once(check):  # noqa: F811
    """By the check's mark, not by the words; an answer whose fields are wrong is refused as any."""
    hub, finds = check
    _, item = station.brief_item(hub)

    def once(*problems, **values) -> bool:
        hub.engine.claim(hub.member(station.AGENT), item)
        finds(*problems)
        with pytest.raises(Invalid) as no:
            answer(hub, item, **values)
        hub.engine.release(hub.member(station.AGENT), item)
        return no.value.once
    assert once(ONCE + NICE) is True and once(ONCE + NICE, ONCE + MUST) is True
    assert once(NICE) is False and once(ONCE + NICE, MUST) is False and once(ONCE + NICE, title="") is False


def test_an_answer_out_of_room_counts_as_an_attempt_on_the_track(check, client, monkeypatch):  # noqa: F811
    """With a real local backend whose server says it stopped at its limit: both calls are on the track, numbered."""
    hub, _ = check
    run, _ = station.brief_item(hub)
    agent = hub.member(station.AGENT)
    hub.db.members.set(agent["id"], {"profile": {**agent["profile"], "model": "ollama/words"}})
    said = [('{"answer": {"title": "Sur', "length"),
            ('{"answer": {"title": "Survey", "body": "Short."}, "escalate": false, "reason": "drafted"}', "stop")]

    def stream(url, body, headers, timeout):
        if body.get("tools"):  # it reads nothing first
            yield {"message": {"content": "Nothing to look up."}, "done": True, "done_reason": "stop"}
            return
        words, why = said.pop(0)
        yield {"message": {"content": words}, "done": True, "done_reason": why}
    monkeypatch.setattr(models, "_stream", stream)
    AgentRunner(client, ModelGateway(hub), lambda *a: None).work_once()
    assert done(hub, run) and not said
    told = [e["data"] for e in hub.db.events.find({"action": "item.model_used"}, sort=[("seq", 1)])]
    assert [(d["attempt"], d["outcome"]) for d in told if d["attempt"]] == [(1, "failed"), (2, "answered")]


def test_nothing_is_sent_again_when_the_track_does_not_take_what_was_sent(check, client, monkeypatch):  # noqa: F811
    """A call off the premises whose use could not be written goes to a person, out of room or not."""
    hub, _ = check
    _, item = station.brief_item(hub)
    asked = []

    class Gateway(ModelGateway):
        def answer(self, *a, audit=None, **kw):
            asked.append(1)
            audit({"spec": "anthropic/words", "what": "answer", "outcome": "failed"})
            raise ROOM

    def no(*a, **kw):
        raise RuntimeError("not written")
    monkeypatch.setattr(client, "model_used", no)
    standins = {**hub.pack.standins, "research:station-brief": lambda ctx: {"text": "", "calls": []}}
    AgentRunner(client, Gateway(hub, standins=standins), lambda *a: None).work_once()
    assert len(asked) == 1 and hub.db.items.get(item)["persons_only"]


def streamed(words: str, why: str):
    """A local model's server that answers ``words`` in one piece and says ``why`` it stopped."""
    def stream(*_):
        yield {"message": {"content": words}, "done": True, "done_reason": why}
    return stream


@pytest.mark.parametrize("reply, room", [
    (('{"answer": {"a": "wor', "length"), True), (('', "length"), True), (('{"answer": {"a": "wor', "stop"), False)])
def test_only_a_server_that_says_it_stopped_at_its_limit_ran_out_of_room(monkeypatch, reply, room):
    words, why = reply
    monkeypatch.setattr(models, "_stream", streamed(words, why))
    monkeypatch.setattr(models, "_post", lambda *a: {"choices": [{"message": {"content": words}, "finish_reason": why}]})
    for backend in (models.Ollama(url="http://ollama.invalid"), models.LiteLLM(url="http://litellm.invalid", key="")):
        with pytest.raises(ModelError) as exc:
            backend("words", "sys", "prompt", {}, {"step": {"id": "s"}})
        assert isinstance(exc.value, OutOfRoom) is room


def test_a_whole_answer_is_taken_though_the_server_says_it_stopped_at_its_limit(monkeypatch):
    whole = '{"answer": {"a": "words"}, "escalate": false, "reason": "r"}' + " " * 50
    monkeypatch.setattr(models, "_stream", streamed(whole, "length"))
    assert models.Ollama(url="http://ollama.invalid")("words", "sys", "prompt", {}, {})["answer"] == {"a": "words"}
