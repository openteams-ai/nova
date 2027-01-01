"""A task for an agent with one way out needs no field (#792): its answer is taking the way. The skill's check is still asked of that
answer, and what comes after reads it as any answer. On the invented boatyard of ``gates_yard``."""
import json

import pytest

from conftest import M
from gates_yard import a_task, a_yard, job_flow
from nova.agents.runner import AgentRunner, LocalClient
from nova.models import ModelGateway
from test_gates_asked import FILES, do, stored, the_item, the_job, the_yard, to_checking, use

CHECK = '''def run(input):
    if input["answer"] == {} and "Not this one" in str(input["inputs"]):
        return {"ok": False, "message": "This job is not the agent's to finish."}
    return {"ok": True}
'''
SKILL = {"id": "job-estimate", "title": "Look the job over", "instructions": "Look the job over.", "check": "sane"}


def flow():
    doc = job_flow(on="finish")
    doc["state"][2]["work"] = [{"id": "work", "title": "Work", "kind": "task", "skill": "job-estimate", "context": ["record:yardwork"]}]
    doc["state"][3] = {"id": "done", "label": "Done", "work": [a_task("see", context=["work"], persons_only=True)]}
    doc["state"].append({"id": "closed", "label": "Closed", "tone": "done", "terminal": True})
    doc["edge"] = [e for e in doc["edge"] if e["id"] != "drop"] + [{"id": "close", "label": "Close", "from": "done", "to": "closed"}]
    return doc


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    h = a_yard(tmp_path_factory.getbasetemp() / "takes-way", monkeypatch, key="takes-the-way", job=the_job(), files=FILES, edit=the_yard)
    action = {"id": "sane", "title": "A sane answer", "record": "Job", "code": CHECK}
    v = h.propose_action(M(h, "una"), json.dumps(action))["version"]
    h.approve_action(M(h, "finn"), "sane", v)
    v = h.propose("skill", M(h, "una"), json.dumps(SKILL))["version"]
    h.approve(M(h, "finn"), "skill", "job-estimate", v)
    use(h, flow())
    return h


def agents_turn(hub, **data):
    ref = to_checking(hub, **data)
    do(hub, "bo", ref, "pass")
    item = the_item(hub, ref)["id"]
    asked = []

    def looks(ctx):
        asked.append(ctx["schema"]["properties"])
        return {"answer": {}, "escalate": False, "reason": "looked over"}
    gateway = ModelGateway(hub, standins={"job-estimate": looks, "research:job-estimate": lambda ctx: {"text": "", "calls": []}})
    AgentRunner(LocalClient(hub, "yard-agent"), gateway, lambda *a: None).work_once()
    return ref, item, asked


def test_an_agent_with_nothing_to_fill_in_takes_the_way_and_the_next_step_reads_its_answer(hub):
    ref, item, asked = agents_turn(hub)
    assert asked == [{}]
    assert stored(hub, ref)["stage"] == "done"
    see = the_item(hub, ref)   # the run's one item walks on to the next work
    assert see["step_id"] == "see" and hub.engine.run(see["run_id"])["steps"]["work"]["by"] == "yard-agent" and "work" in hub.engine.context(M(hub, "bo"), see["id"])["context"]


def test_the_skills_check_is_still_asked_of_an_answer_with_nothing_in_it(hub):
    ref, item, _ = agents_turn(hub, what="Not this one")
    assert stored(hub, ref)["stage"] == "working"
    row = hub.db.items.get(item)
    assert row["persons_only"] and "This job is not the agent's to finish." in row["note"]
