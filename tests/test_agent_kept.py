"""``{{<work>.kept}}`` and ``{{<work>.shown}}`` (#770): what the agent kept in its scratchpad while it worked a step is given to the unread action
after that step, marked as the agent's own, and recorded nowhere else."""
import dataclasses
import json
from types import SimpleNamespace

import pytest

from builders import agent_writes as world
from builders.agent_writes import AGENT, rec, step
from conftest import M, private
from nova import agent_writes, web_access
from nova.hub import Invalid
from test_internet_isolation import internet_on  # noqa: F401 (a fixture)
from test_own_actions import a_problem, approved

SECRET = "KeptMarker-7Q: the brooms are in the back room"
CODE = ("import json\n\ndef run(input):\n    kept = json.loads(input['params']['kept'])\n"
        "    return {'set': {'summary': '; '.join(f\"{s['section']}: {s['parts']['note']}\" for s in kept)}}\n")
PARAMS = {"body": "{{write.body}}", "kept": "{{write.kept}}"}


def keep(code=CODE, **over):
    return world.keep(params=[{"name": "body", "type": "string"}, {"name": "kept", "type": "text", "max_length": 100000}], code=code, **over)


def drafting(**over):
    doc = json.loads(world.drafting(step(**{"unread": True, "params": PARAMS, **over}), web=True))
    doc["state"][0]["work"][0]["scratch"] = {}
    if not doc["edge"][0]["do"][0]["unread"]:
        del doc["edge"][0]["do"][0]["unread"]
    return json.dumps(doc)


@pytest.fixture
def made(hub, monkeypatch, internet_on):
    monkeypatch.setattr(hub.pack, "internet", world.OUTSIDE, raising=False)
    monkeypatch.setattr(web_access, "states_for", lambda *a: frozenset())
    refs = world.build(hub)
    return hub, refs


def run_it(hub, refs, note=SECRET, code=CODE, **over):
    approved(hub, keep(code))
    world.in_force(hub, drafting(**over))
    run = hub.engine.start(M(hub, "rana"), "drafting", record=refs["sheet"])
    item = world.item(hub, run, "write")["_id"]
    hub.engine.claim(M(hub, AGENT), item)
    got = hub.engine.scratch(M(hub, AGENT), item, "scratch_write", {"section": "stock", "part": "note", "text": note})
    assert not got.get("error"), got
    hub.engine.complete(M(hub, AGENT), item, {"body": "Order the brooms"})
    run = hub.engine.run(run["id"])
    return run, run["steps"]["keep"]


def said_anywhere(hub, run, marker="KeptMarker"):
    """Where the marker stands: the run, its events and the notices. The scratchpad itself and the record written are not looked in."""
    return [kind for kind, rows in (("run", [hub.engine.run(run["id"])]), ("events", list(hub.db.events.find({}))),
                                    ("notices", list(hub.db.notices.find({})))) if marker in json.dumps(rows, default=str)]


def test_the_unread_action_is_given_what_the_agent_kept_and_the_record_is_marked(made):
    hub, refs = made
    run, st = run_it(hub, refs)
    assert st["state"] == "done", st
    got = rec(hub, refs["sheet"])
    assert got["summary"] == f"stock: {SECRET}" and agent_writes.mark_of(got)
    assert said_anywhere(hub, run) == []


@pytest.mark.parametrize("code", [
    "def run(input):\n    raise ValueError(input['params']['kept'])\n",
    "def run(input):\n    print(input['params']['kept'])\n    return {}\n",
    "def run(input):\n    return {'set': {input['params']['kept']: 1}}\n"])
def test_nothing_of_it_is_said_by_a_failure_or_a_log(made, code):
    hub, refs = made
    run, st = run_it(hub, refs, code=code)
    assert said_anywhere(hub, run) == [], st


def test_only_the_unread_action_is_given_it(made):
    hub, _ = made
    approved(hub, keep())
    with pytest.raises(Invalid) as e:
        hub.propose_workflow(M(hub, "jo"), drafting(unread=False), "x")
    a_problem(e.value.problems, "given only to the action that writes that work's answer unread")


def test_an_action_that_says_things_is_not_given_it(made):
    hub, _ = made
    approved(hub, keep(writes={"set": ["summary"]}, output=[{"name": "words", "type": "string"}]))
    with pytest.raises(Invalid) as e:
        hub.propose_workflow(M(hub, "jo"), drafting(), "x")
    a_problem(e.value.problems, "so it may not have output words")


def test_the_approver_reads_that_the_action_is_given_it(made):
    hub, _ = made
    approved(hub, keep())
    got = hub.propose_workflow(M(hub, "jo"), drafting(), "x")
    wf = hub.workflow("drafting", got["version"])[0]
    from nova import context_actions
    assert any("what the agent kept in its scratchpad" in line for line in context_actions.said_to_approver(hub, wf))


CHECK = ("def run(input):\n    kept = input['kept']\n    return {'ok': input['answer']['body'] != 'no', "
         "'message': kept[0]['parts']['note'] if kept else 'none'}\n")


CHECK = ("def run(input):\n    kept = input['kept']\n    return {'ok': input['answer']['body'] != 'no', "
         "'message': kept[0]['parts']['note'] if kept else 'none'}\n")


def test_the_skill_s_check_is_given_it_and_what_it_says_of_it_is_not_recorded(made):
    hub, refs = made
    approved(hub, json.dumps({"id": "look", "title": "Look", "record": "Sheet", "params": [], "code": CHECK}))
    source = json.dumps({**json.loads(hub.skill(world.SKILL).source), "check": "look"})
    hub.approve(M(hub, "amara"), "skill", world.SKILL, hub.propose("skill", M(hub, "rana"), source, world.SKILL)["version"])
    approved(hub, keep())
    world.in_force(hub, drafting())
    run = hub.engine.start(M(hub, "rana"), "drafting", record=refs["sheet"])
    item = world.item(hub, run, "write")["_id"]
    hub.engine.claim(M(hub, AGENT), item)
    hub.engine.scratch(M(hub, AGENT), item, "scratch_write", {"section": "stock", "part": "note", "text": SECRET})
    with pytest.raises(Invalid) as e:
        hub.engine.complete(M(hub, AGENT), item, {"body": "no"})
    assert any(SECRET in p for p in e.value.problems)   # the agent is told
    assert said_anywhere(hub, run) == []
    assert any(agent_writes.CHECK_NOT_SAID in str(x) for x in hub.db.events.find({"action": "item.answer_refused"}))


def test_it_is_shown_only_the_references_everybody_who_reads_the_record_may_open(made, monkeypatch):
    hub, refs = made
    limited = refs["other"]
    private(hub, limited, [M(hub, "rana")["id"]])
    approved(hub, keep())
    world.in_force(hub, drafting())
    wf, _ = hub.workflow("drafting", None)
    step = SimpleNamespace(unread=True, params={"seen": "{{write.shown}}"})
    monkeypatch.setattr(hub.engine, "sources_shown", lambda run, sid: [{"ref": refs["mine"]}, {"ref": limited}])
    run = {"record": refs["sheet"], "steps": {}}
    got = agent_writes.with_kept(hub.engine, run, wf, step, {"write": {"body": "x"}})
    assert got["write"]["shown"] == [refs["mine"]]
    assert agent_writes.with_kept(hub.engine, run, wf, SimpleNamespace(unread=False, params=step.params), {}) == {}


def test_what_the_agent_was_shown_counts_for_the_action_given_only_what_it_kept(made, monkeypatch):
    """As for the answer: what the action writes is held to what everybody who opens the record may read of those documents."""
    hub, refs = made
    run, _ = run_it(hub, refs)
    monkeypatch.setattr(hub.engine, "sources_shown", lambda run, sid: [{"ref": refs["other"]}])
    step = hub.workflow_of(run)[0].step("keep")
    for name in ("kept", "shown"):
        alone = dataclasses.replace(step, params={name: f"{{{{write.{name}}}}}"})
        assert refs["other"] in hub.engine._own_given(run, alone, {name: [refs["mine"]]})
