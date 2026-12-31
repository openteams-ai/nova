"""An own action that refuses what it is given (``{"refuse": words}``): on a way out whose move comes after its automations,
and while nothing on it is out yet, the answered work is open again for whoever answered it. In the yard of
``test_way_order.py``: Finn looks at a chore, and ``Check the name`` refuses one that is "wrong"."""
import json

import pytest

from conftest import M
from nova import actions, workflows
from nova.visibility import Viewer
from nova.web.server import App
from test_way_order import MEANS, flow, hub, in_force, looking, run_of, signs, stored, told  # noqa: F401 - ``hub`` is the fixture

WORDS = "Say what the chore is"
WRITES = "def run(input):\n    return {'set': {'what': 'wrong'}}\n"
CHECK = f"def run(input):\n    return {{'refuse': '{WORDS}'}} if input['record']['fields'].get('what') == 'wrong' else {{}}\n"


def action(hub, aid="check-named", code=CHECK, **over):
    doc = {"id": aid, "title": "Note it" if aid == "note-it" else "Check the name", "record": "Chore", "reads": ["what"], "refuses": True, "code": code, **over}
    source = json.dumps({k: v for k, v in doc.items() if v is not None})
    version = hub.propose_action(M(hub, "una"), source)["version"]
    hub.approve_action(M(hub, "finn"), aid, version)
    return {"id": aid, "title": doc["title"], "action": f"own.{aid}"}


def way(hub, *steps, sign=False, **look):
    doc = flow(sign=sign)
    doc["edge"][-1]["do"] = list(steps)
    doc["state"][1]["work"][0].update(look)
    in_force(hub, doc)


def wrong(hub):
    ref = looking(hub)
    hub.update_record(M(hub, "bo"), ref, {"what": "wrong"})
    return ref


def open_task(hub, ref):
    (item,) = hub.db.items.find({"run_id": run_of(hub, ref)["id"], "status": {"$in": ["open", "claimed"]}, "kind": "task"})
    return item


def finish(hub, ref, by, **values):
    hub.engine.complete(M(hub, by), open_task(hub, ref)["_id"], values)


def test_the_work_is_open_again_for_whoever_answered_and_passes_the_second_time(hub):
    way(hub, action(hub), assign_to=None)
    ref = wrong(hub)
    finish(hub, ref, "bo", note="fine")
    run = run_of(hub, ref)
    assert stored(hub, ref)["stage"] == "looking" and run["steps"]["look"]["again"] == WORDS
    item = open_task(hub, ref)
    assert item["assignee"] == M(hub, "bo")["id"]
    assert hub.engine.context(M(hub, "bo"), item["_id"])["answered"] == {"note": "fine"}
    assert hub.engine.context(M(hub, "bo"), item["_id"])["refused"] == WORDS
    told_of_it = Viewer(hub, M(hub, "finn")).run_steps(hub.workflow_of(run)[0], run)["look"]
    assert told_of_it["again"] == WORDS and not {"kept", "back_to", "from"} & set(told_of_it)
    assert WORDS in told(hub)
    assert f"{WORDS}." in hub.engine.warnings(M(hub, "bo"), run, hub.workflow("yard-chore")[0].step("look"))
    page = str(App(hub, dev=True).page_record({"me": M(hub, "bo"), "query": {}, "path": "/" + ref}, *ref.split("/")))
    assert f"{WORDS}." in page
    said = hub.db.events.find_one({"action": "step.refused", "run_id": run["id"]})["data"]
    assert (said["error"], said["action"], said["action_version"], said["reopened"]) == (WORDS, "own.check-named", 1, "look")
    hub.update_record(M(hub, "bo"), ref, {"what": "Sweep"})
    finish(hub, ref, "bo", note="better")
    assert stored(hub, ref)["stage"] == "done"


def test_as_a_job_it_is_open_again_too(hub):
    way(hub, action(hub))
    ref = wrong(hub)
    hub.jobs_async = True
    finish(hub, ref, "finn", note="fine")
    assert hub.engine.run_jobs() == 1
    assert run_of(hub, ref)["steps"]["look"]["again"] == WORDS and open_task(hub, ref)["assignee"] == M(hub, "finn")["id"]


@pytest.mark.parametrize("first", ["own", "core"])
def test_after_a_step_that_wrote_it_is_a_failed_step_with_the_words(hub, first):
    one = action(hub, "note-it", WRITES, refuses=None, writes={"set": ["what"]}) \
        if first == "own" else {"id": "note-it", "title": "Note it", "action": "record.comment", "params": {"by": "finn", "body": "looked"}}
    way(hub, one, action(hub))
    ref = wrong(hub)
    finish(hub, ref, "finn", note="fine")
    steps = run_of(hub, ref)["steps"]
    assert (steps["check-named"]["state"], steps["check-named"]["error"], steps["look"]["state"]) == ("failed", WORDS, "done")
    assert stored(hub, ref)["stage"] == "looking"


def test_after_a_step_that_only_looked_every_step_of_the_way_runs_again(hub):
    way(hub, action(hub, "look-only", "def run(input):\n    return {}\n", refuses=None), action(hub))
    ref = wrong(hub)
    finish(hub, ref, "finn", note="fine")
    steps = run_of(hub, ref)["steps"]
    assert (steps["look-only"]["state"], steps["check-named"]["state"]) == ("pending", "pending") and steps["look"]["again"] == WORDS
    hub.update_record(M(hub, "bo"), ref, {"what": "Sweep"})
    finish(hub, ref, "finn", note="better")
    assert stored(hub, ref)["stage"] == "done"
    assert len(list(hub.db.events.find({"action": "action.ran", "subject": "step:look-only"}))) == 2


def test_a_signature_given_for_a_refused_answer_counts_no_longer(hub):
    way(hub, action(hub), sign=True)
    ref = looking(hub)
    hub.update_record(M(hub, "bo"), ref, {"what": "wrong"})
    signs(hub, ref)
    assert stored(hub, ref)["stage"] == "looking" and "signed" not in run_of(hub, ref)["steps"]["look"]
    assert [s["current"] for s in hub.signatures(M(hub, "finn"), ref)] == [False]
    hub.update_record(M(hub, "bo"), ref, {"what": "Sweep"})
    signs(hub, ref)
    assert stored(hub, ref)["stage"] == "done"
    assert [s["current"] for s in hub.signatures(M(hub, "finn"), ref)] == [True, False]


def test_an_action_that_does_not_say_it_may_refuse_fails_the_step(hub):
    way(hub, action(hub, refuses=None))
    ref = wrong(hub)
    finish(hub, ref, "finn", note="fine")
    step = run_of(hub, ref)["steps"]["check-named"]
    assert step["state"] == "failed" and "does not say it may" in step["error"]


@pytest.mark.parametrize("answer", [{"refuse": "no", "comment": "x"}, {"refuse": ""}, {"refuse": 3}])
def test_a_refusal_is_words_and_nothing_else(answer):
    a = actions.parse(json.dumps({"id": "a", "title": "A", "record": "Chore", "refuses": True, "code": "def run(input):\n    return {}\n"}))
    with pytest.raises(ValueError, match="nothing else beside it") as got:
        actions.check_writes(None, a, answer)
    assert not isinstance(got.value, actions.Refusal)


def test_its_words_are_one_line_of_at_most_300_characters_and_the_approver_reads_that_it_may():
    a = actions.parse(json.dumps({"id": "a", "title": "A", "record": "Chore", "refuses": True, "code": "def run(input):\n    return {}\n"}))
    with pytest.raises(actions.Refusal) as got:
        actions.check_writes(None, a, {"refuse": "a\n" + "b" * 400})
    assert str(got.value).startswith("a b") and len(str(got.value)) == 300
    assert a.writes_in_words() == f"writes nothing; {actions.REFUSES_WORDS}"


def test_the_check_says_to_put_the_refusing_action_first(hub):
    note = action(hub, "note-it", WRITES, refuses=None, writes={"set": ["what"]})
    check = action(hub)
    doc = flow()
    doc["edge"][-1]["do"] = [note, check]
    said = hub.refuses_late(workflows.parse(json.dumps(doc)))
    assert said == ["“Check the name” may refuse, but “Note it” writes before it on the way “Good”: put it first"]
    doc["edge"][-1]["do"] = [check, note]
    assert hub.refuses_late(workflows.parse(json.dumps(doc))) == []
