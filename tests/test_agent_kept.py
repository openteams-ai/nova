"""``{{<work>.kept}}`` and ``{{<work>.shown}}`` (#770): what the agent kept in its scratchpad while it worked a step is given to the unread action
after that step, marked as the agent's own, and recorded nowhere else."""
import dataclasses
import json
from types import SimpleNamespace

import pytest

from builders import agent_writes as world
from builders.agent_writes import AGENT, rec, step
from conftest import M, private, set_access
from nova import acting, agent_writes, web_access
from nova.hub import Invalid
import test_through_unread as theirs
from dmstree import read
from test_dms_required_fields import dlib, dms, file_of  # noqa: F401 - dms is a fixture
from test_dms_templates import fake  # noqa: F401 - fake is a fixture
from test_internet_isolation import internet_on  # noqa: F401 (a fixture)
from test_through_unread import made_  # noqa: F401 (a fixture)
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


def checked_draft(hub, refs):
    """A run whose agent's work has a skill with a check, the note kept: ``(the work item, the run)``."""
    approved(hub, json.dumps({"id": "look", "title": "Look", "record": "Sheet", "params": [], "code": CHECK}))
    source = json.dumps({**json.loads(hub.skill(world.SKILL).source), "check": "look"})
    hub.approve(M(hub, "amara"), "skill", world.SKILL, hub.propose("skill", M(hub, "rana"), source, world.SKILL)["version"])
    approved(hub, keep())
    world.in_force(hub, drafting())
    run = hub.engine.start(M(hub, "rana"), "drafting", record=refs["sheet"])
    item = world.item(hub, run, "write")["_id"]
    hub.engine.claim(M(hub, AGENT), item)
    hub.engine.scratch(M(hub, AGENT), item, "scratch_write", {"section": "stock", "part": "note", "text": SECRET})
    return item, run


def test_the_skill_s_check_is_given_it_and_what_it_says_of_it_is_not_recorded(made):
    hub, refs = made
    item, run = checked_draft(hub, refs)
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


def test_a_person_s_own_chat_answering_the_step_gives_the_check_nothing_kept(made):
    hub, refs = made
    item, run = checked_draft(hub, refs)
    hub.engine.release(M(hub, AGENT), item)
    me = M(hub, "noor")
    people, agent = M(hub, "amara")["roles"], M(hub, AGENT)["roles"]
    set_access(hub, "drafting", start=people, exits={"to-check": [*agent, *me["roles"]], "finish": people})
    before = hub.db.events.count({"action": "item.answer_refused"})
    with acting.acting_for(hub, me, "a chat"), pytest.raises(Invalid) as e:
        hub.engine.complete(me, item, {"body": "no"})
    assert any(p.endswith("none") for p in e.value.problems) and not any(SECRET in p for p in e.value.problems), e.value.problems
    assert hub.db.events.count({"action": "item.answer_refused"}) == before


# ------------------------------------------------------------------------------------------------ through an action into a document
def filling(letter, **through_over):
    way = {"action": "own.work-out", "params": {"kept": "{{write.kept}}", "doc": letter}, "as": "workflow"}
    return theirs.writing(letter, {**way, **through_over})


WORK = ("def run(input):\n    import json\n    p = input['params']\n    words = json.loads(p['kept'])[0]['parts']['note']\n"
        "    return {'output': {'document': p['doc'], 'values': json.dumps({'client': words})}}\n")


def fill_drafting(step):
    doc = json.loads(theirs.drafting(step))
    doc["state"][0]["work"][0]["scratch"] = {}
    return json.dumps(doc)


def work_out(code=WORK, **over):
    return theirs.work_out(code=code, params=[{"name": "kept", "type": "text", "max_length": 100000}, {"name": "doc", "type": "string"}], **over)


def filled(h, refs, step, note=SECRET):
    try:
        world.in_force(h, fill_drafting(step))
    except Invalid as e:
        raise AssertionError(e.problems) from None
    run = h.engine.start(M(h, "rana"), theirs.WID, record=refs["run"])
    item = world.item(h, run, "write")["_id"]
    h.engine.claim(M(h, AGENT), item)
    h.engine.scratch(M(h, AGENT), item, "scratch_write", {"section": "stock", "part": "note", "text": note})
    h.engine.complete(M(h, AGENT), item, {"body": "Fill it"})
    run = h.engine.run(run["id"])
    return run, run["steps"]["keep"]


@pytest.mark.parametrize("made_", [None], indirect=True)
def test_what_was_kept_goes_through_an_own_action_into_the_draft(made_):
    h, refs, letter = made_
    approved(h, work_out())
    run, st = filled(h, refs, filling(letter))
    assert st["state"] == "done", st
    assert any("KeptMarker" in str(f) for f in dlib(h).package_fields.held_words(file_of(h, letter), "docx").values())
    assert agent_writes.mark_of(read(h, letter))["words"] is True
    assert (read(h, letter).get("meta") or {}).get("kept", {}).get("outside") is True
    assert said_anywhere(h, run) == []
    assert "KeptMarker" not in json.dumps(list(h.db.items.find({})), default=str)


@pytest.mark.parametrize("code", [
    "def run(input):\n    raise ValueError(input['params']['kept'])\n",
    "def run(input):\n    print(input['params']['kept'])\n    return {'output': {'document': 'Nothing/1', 'values': input['params']['kept']}}\n"])
def test_a_failure_on_the_way_through_says_none_of_it(made_, code):
    h, refs, letter = made_
    approved(h, work_out(code=code))
    run, st = filled(h, refs, filling(letter))
    assert st["state"] == "failed", st
    assert said_anywhere(h, run) == []


def test_the_action_between_says_nothing_to_anybody(made_):
    h, _, letter = made_
    params = [{"name": "kept", "type": "text", "max_length": 100000}, {"name": "doc", "type": "string"}, {"name": "by", "type": "member"}]
    approved(h, theirs.work_out(code=WORK, params=params, writes={"comment": True}))
    with pytest.raises(Invalid) as e:
        h.propose_workflow(M(h, "jo"), fill_drafting(filling(letter)), "x")
    a_problem(e.value.problems, "so it may not have comments")


def test_a_person_finishing_the_work_leaves_what_the_agent_kept_the_agent_s(made):
    hub, refs = made
    approved(hub, keep())
    world.in_force(hub, drafting())
    people, agent = M(hub, "amara")["roles"], M(hub, AGENT)["roles"]
    set_access(hub, "drafting", start=people, exits={"to-check": [*agent, *people], "finish": people})
    run = hub.engine.start(M(hub, "rana"), "drafting", record=refs["sheet"])
    item = world.item(hub, run, "write")["_id"]
    hub.engine.claim(M(hub, AGENT), item)
    hub.engine.scratch(M(hub, AGENT), item, "scratch_write", {"section": "stock", "part": "note", "text": SECRET})
    hub.engine.release(M(hub, AGENT), item)
    hub.engine.claim(M(hub, "amara"), item)
    hub.engine.complete(M(hub, "amara"), item, {"body": "Order the brooms"})
    run = hub.engine.run(run["id"])
    assert run["steps"]["keep"]["state"] == "done", run["steps"]["keep"]
    assert agent_writes.mark_of(rec(hub, refs["sheet"]))["by"] == M(hub, AGENT)["name"]
    # what asks whether a step's values quote an agent agrees
    step = SimpleNamespace(params={"values": "{{write.kept}}"}, for_each=None, through=None)
    hub.engine._local.quoting = (run, step)
    try:
        wf = hub.workflow_of(run)[0]
        assert agent_writes.of_an_agent(hub.engine, run, step) and hub.engine.quotes_an_agent(("values",)), wf.id
    finally:
        hub.engine._local.quoting = None
