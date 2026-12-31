"""After an agent's step, an action reads and changes what the workflow names for it, where the step says ``"as": "workflow"`` (#770,
``nova/agent_writes.py``). The agent is given nothing more by it."""
import json
from types import SimpleNamespace

import pytest

from builders import agent_writes as world
from builders.agent_writes import AGENT, SKILL, drafted, drafting, rec
from conftest import M, off_the_list
from nova.hub import Invalid
from nova.web.assets import JS
from test_own_actions import a_problem, approved

FIND = ("def run(input, nova):\n"
        "    found = nova.records.find('Batch', {})\n"
        "    return {'set': {'summary': ' '.join(sorted(str(b['fields'].get('note')) + str(b['fields'].get('title')) for b in found))}}\n")
ONE = ("def run(input, nova):\n"
       "    b = nova.records.one(input['params']['body'])\n"
       "    return {'set': {'summary': str(b and b['fields'].get('note'))}}\n")
FLOW = ["Batch -> Sheet.summary"]


def gather(code=FIND, **over):
    doc = {"id": "gather", "title": "Gather", "record": "Sheet", "params": [{"name": "body", "type": "string"}],
           "asks": {"Batch": ["note"]}, "writes": {"set": ["summary"]}, "code": code}
    return json.dumps({**doc, **over})


def step(**over):
    return {"action": "own.gather", "params": {"body": "{{write.body}}"}, "reads": ["Batch"], **over}


def named(**over):
    return step(**{"as": "workflow", "tells_agent": FLOW, **over})


@pytest.fixture
def made(hub, monkeypatch):
    """The agent may not read batches."""
    refs = world.build(hub)
    off_the_list(hub, monkeypatch, {"Batch"}, AGENT)
    approved(hub, gather())
    return hub, refs


def ran(hub, refs, body="x", check=None, **over):
    over.setdefault("params", {"body": "nothing an agent said"})   # (a record an agent's answer may name is another rule: 10)
    world.in_force(hub, drafting(named(**over), check=check))
    return drafted(hub, "drafting", refs["sheet"], body)


def refused(hub, source):
    with pytest.raises(Invalid) as e:
        hub.propose_workflow(M(hub, "jo"), source, "x")
    return e.value.problems


def summary(hub, refs):
    return str(rec(hub, refs["sheet"]).get("summary") or "")


# ------------------------------------------------------------------------------------------------ 7: what both name
def test_without_the_key_the_action_is_given_what_the_agent_may_read(made):
    hub, refs = made
    world.in_force(hub, drafting(step()))
    drafted(hub, "drafting", refs["sheet"])
    assert "Paint" not in summary(hub, refs) and "Sand" not in summary(hub, refs)


def test_as_the_workflow_it_is_given_the_fields_both_name(made):
    hub, refs = made
    _, st = ran(hub, refs)
    assert st["state"] == "done", st
    assert "Paint and brooms" in summary(hub, refs) and "Sand" in summary(hub, refs)
    assert "mine" not in summary(hub, refs)                       # the action asks for the note, not the title


def test_as_the_workflow_it_is_given_no_type_the_action_does_not_ask_for(made):
    hub, refs = made
    approved(hub, gather(code="def run(input, nova):\n    return {'set': {'summary': str(nova.records.find(input['params']['body'], {}))}}\n",
                         asks={"Sheet": ["title"]}))
    _, st = ran(hub, refs, tells_agent=[], params={"body": "Batch"}, reads=["Sheet", "Batch"])
    assert "Paint" not in summary(hub, refs) and st["state"] == "failed", st


@pytest.mark.parametrize("bad, words", [({"as": "somebody"}, "as"), ({"as": "workflow", "action": "record.comment"}, "own")])
def test_the_key_is_refused_anywhere_else(made, bad, words):
    hub, _ = made
    a_problem(refused(hub, drafting(step(**bad))), words)


def test_without_an_agent_s_step_before_it_is_refused(made):
    hub, _ = made
    source = json.loads(drafting(named()))
    del source["state"][0]["work"][0]["skill"]
    source["state"][0]["work"][0]["persons_only"] = True
    a_problem(refused(hub, json.dumps(source)), "runs after a step an agent may take")


# ------------------------------------------------------------------------------------------------ 8: every other guard holds
def test_it_still_writes_only_the_fields_the_action_says(made):
    hub, refs = made
    approved(hub, gather(code="def run(input, nova):\n    return {'set': {input['params']['body']: 'x'}}\n"))
    _, st = ran(hub, refs, params={"body": "title"})
    assert st["state"] == "failed" and rec(hub, refs["sheet"])["title"] == "Sheet"


# ------------------------------------------------------------------------------------------------ 9a: a later step of the agent
def two_agents(wid, second=None):
    source = json.loads(drafting(named(params={"body": "nothing an agent said"}), wid, check={"context": ["write"]}))
    source["state"][1]["work"] = [{"id": "again", "title": "Again", "kind": "task", "skill": SKILL, "risk": "low", "context": ["keep"],
                                   "fields": [{"name": "ok", "label": "Ok", "type": "string", "required": False}], **(second or {})}]
    source["edge"][1]["id"] = "finish"
    return json.dumps(source)


def test_an_agent_that_may_not_read_what_was_read_may_not_take_a_step_that_reads_the_answer(made):
    from nova import agent_writes
    hub, refs = made
    world.seat(hub, second=True)
    wid = world.in_force(hub, two_agents("drafting"))
    run, st = drafted(hub, wid, refs["sheet"])
    assert st["state"] == "done", st
    wf = hub.workflow_of(run)[0]
    again = next(s for s in wf.steps if s.id == "again")
    assert agent_writes.answer_closed(hub, M(hub, AGENT), wf, again, run)
    with pytest.raises(Exception, match="may not"):
        hub.engine.complete(M(hub, AGENT), world.item(hub, run, "again")["_id"], {})
    assert not agent_writes.answer_closed(hub, M(hub, "amara"), wf, again, run)


def test_no_automation_copies_the_answer_on(made):
    hub, _ = made
    source = json.loads(drafting(named()))
    source["edge"][0]["do"].append({"id": "tell", "title": "Tell", "action": "record.comment", "params": {"body": "{{keep.body}}", "by": "amara"}})
    a_problem(refused(hub, json.dumps(source)), "keep")


# ------------------------------------------------------------------------------------------------ 9b: what it writes where the agent reads
def test_a_flow_the_step_does_not_name_is_refused_at_approval(made):
    hub, _ = made
    a_problem(refused(hub, drafting(step(**{"as": "workflow"}))), "may not read")
    a_problem(refused(hub, drafting(named(tells_agent=["Batch -> Sheet.title"]))), "may not read")


def test_the_approver_reads_a_line_for_each_flow(made):
    from nova import agent_writes
    hub, _ = made
    hub.propose_workflow(M(hub, "jo"), drafting(named()), "x")
    said = " | ".join(agent_writes.told(hub, hub.check_workflow(drafting(named()))))
    assert "may not read, and writes" in said and "reads as the workflow" in said


def test_a_flow_the_step_does_not_name_is_refused_when_it_runs(made, monkeypatch):
    from nova import agent_writes
    hub, refs = made
    world.in_force(hub, drafting(named()))
    keep = next(s for s in hub.workflow("drafting")[0].steps if s.id == "keep")
    monkeypatch.setattr(keep, "tells_agent", [])
    block = SimpleNamespace(action=hub.written_action("own.gather"), given=[refs["mine"]], asks=SimpleNamespace(read_for={refs["mine"]: {"note"}}))
    with pytest.raises(Exception, match="may not read"):
        agent_writes.flows_kept(hub, {"record": refs["sheet"]}, block, keep, {refs["sheet"]: ["summary"]}, [])


def shut(monkeypatch, fields, wheres):
    """``fields`` of a type are closed to the agent where ``wheres(where)`` says, as a space's specification would close them."""
    from nova import visibility
    may = visibility.may_field

    def asked(hub, member, rt, f, *, write=False, where=None):
        if (member or {}).get("id") == AGENT and f"{rt.id}.{f['name']}" in fields and wheres(where):
            return False
        return may(hub, member, rt, f, write=write, where=where)
    monkeypatch.setattr(visibility, "may_field", asked)


def test_a_field_written_is_one_the_agent_reads_when_any_of_its_spaces_opens_it(made, monkeypatch):
    hub, _ = made
    shut(monkeypatch, {"Sheet.summary"}, lambda where: where is None)   # (closed in one space, open in another)
    a_problem(refused(hub, drafting(step(**{"as": "workflow"}))), "may not read")


def test_a_field_of_the_run_s_record_the_agent_may_not_read_is_a_flow_too(made, monkeypatch):
    hub, _ = made
    approved(hub, gather(reads=["title"], asks={}, code="def run(input):\n    return {'set': {'summary': input['record']['fields']['title']}}\n"))
    shut(monkeypatch, {"Sheet.title"}, lambda where: True)
    a_problem(refused(hub, drafting(named(tells_agent=[], reads=[]))), "Sheet.title -> Sheet.summary")


def test_what_is_closed_on_the_record_given_is_a_flow_when_it_runs(made, monkeypatch):
    from nova import agent_writes
    hub, refs = made
    off_the_list(hub, monkeypatch, {"Batch"}, AGENT, on=True)   # (the agent reads batches, but not this one's note)
    world.in_force(hub, drafting(step(**{"as": "workflow"})))
    shut(monkeypatch, {"Batch.note"}, lambda where: where == refs["mine"])
    keep = next(s for s in hub.workflow("drafting")[0].steps if s.id == "keep")
    block = SimpleNamespace(action=hub.written_action("own.gather"), asks=SimpleNamespace(read_for={refs["mine"]: {"note"}}))
    with pytest.raises(Exception, match="may not read"):
        agent_writes.flows_kept(hub, {"record": refs["sheet"]}, block, keep, {refs["sheet"]: ["summary"]}, [])


# ------------------------------------------------------------------------------------------------ 10: a record the answer names
def test_a_record_an_agent_s_answer_names_is_given_only_if_the_run_s_record_belongs_to_it(made):
    hub, refs = made
    approved(hub, gather(code=ONE))
    _, st = ran(hub, refs, body=refs["mine"], params={"body": "{{write.body}}"})
    assert st["state"] == "done" and summary(hub, refs) == "Paint and brooms", st
    refs["sheet"] = world.sheet(hub, refs)
    _, st = drafted(hub, "drafting", refs["sheet"], refs["other"])
    assert st["state"] == "failed" and "an agent's answer may have named" in st["error"] and not summary(hub, refs), st


def test_who_is_related_to_whom(made):
    from nova import agent_writes
    hub, refs = made
    assert agent_writes.related(hub, refs["mine"], refs["sheet"]) and agent_writes.related(hub, refs["sheet"], refs["mine"])
    assert not agent_writes.related(hub, refs["other"], refs["sheet"])


# ------------------------------------------------------------------------------------------------ 11: the editor's form
def test_the_editor_has_both_as_switches_under_more():
    assert "before anybody has read it" in JS and "Read and change as the workflow" in JS


def test_a_run_s_page_shows_no_answer_worked_out_from_a_record_the_viewer_may_not_read(made, monkeypatch):
    from nova.visibility import Viewer
    hub, refs = made
    approved(hub, gather(code=FIND.replace("return {'set': {'summary': ", "return {'set': {'summary': 'kept'}, 'output': {'found': ")
                         .replace("for b in found))}}", "for b in found))}}"), output=[{"name": "found", "type": "string"}]))
    run, st = ran(hub, refs)
    assert st["state"] == "done", st
    off_the_list(hub, monkeypatch, {"Batch"}, AGENT, on=True)   # (batches are open to the agent by class, but one field of one of them is not)
    shut(monkeypatch, {"Batch.note"}, lambda where: where == refs["mine"])
    wf = hub.workflow_of(run)[0]
    agent, person = Viewer(hub, M(hub, AGENT)), Viewer(hub, M(hub, "amara"))
    assert "Paint" in person.step_output(wf, run, "keep")["found"] and not agent.step_output(wf, run, "keep")
    assert "output" not in agent.run_steps(wf, run).get("keep", {})
    told = [agent.event(e) for e in hub.track.list(limit=200) if e["action"] == "action.ran" and e.get("run_id") == run["id"]]
    assert told and all("Paint" not in json.dumps(e, default=str) for e in told if e)
