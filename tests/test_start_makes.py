"""A workflow about a record that is started with none, by the clock or by hand, and makes it as its first act (``start.makes``). There is no workflow before it
whose only work was to make the record."""
from datetime import datetime

import pytest
import specs
from conftest import M, give_workflow_to, notices_told
from specs import WORKFLOWS, approve, draft, follows, space
from test_subtasks import TYPE, answer, edge, open_work, state, status, task
from test_web import token

from nova.hub import Denied, Invalid, member_ref
from nova.web.server import App

DAY = datetime(2026, 12, 1, 9, 0)
NOVA = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}
FLOW = ('id = "pieces-flow"\ntitle = "The day\'s writeup"\nrecord = "Writeup"\n[trigger]\nschedule = "daily 08:00"\n[start]\nto = "draft"\nmakes = "open"\n'
        '[[start.do]]\nid = "open"\ntitle = "Open the day\'s writeup"\naction = "test.open"\n[[start.do]]\nid = "told"\ntitle = "Say so"\naction = "test.told"\n'
        'params = { ref = "{{run.record}}" }\n'
        + state("draft", task("piece", script=False)) + state("review") + edge("written", "draft", "review"))
MADE_BY = 'made_by = { workflow = "pieces-flow", says = "the day\'s own workflow opens it" }\n'
HOW: dict = {}
TOLD: list = []


def act_open(engine, run, step, params, actor):
    if HOW.get("fails"):
        raise ValueError("nobody keeps the writeups")
    if "answers" in HOW:
        return HOW["answers"]
    made = engine.hub.create_record(actor, "Writeup", {"title": "The day's writeup"}, run_id=run["id"], start_workflow=False)
    return {"reference": f"Writeup/{made['id']}"}


@pytest.fixture
def day(hub):
    HOW.clear(), TOLD.clear()
    hub.pack.actions["test.open"] = act_open
    hub.pack.actions["test.told"] = lambda engine, run, step, params, actor: TOLD.append(params["ref"])
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.approve(amara, "type", "Writeup", hub.propose("type", rana, MADE_BY + TYPE, "the day's")["version"])
    try:
        hub.approve_workflow(amara, "pieces-flow", hub.propose_workflow(rana, FLOW, "the day's")["version"])
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    give_workflow_to(hub, "pieces-flow", "workshop-technician")
    hub.engine._now = DAY
    return hub


def writeups(hub):
    return [f"Writeup/{w['id']}" for w in hub.records.search("Writeup", limit=None)]


def runs(hub):
    return [hub.engine.run(r["id"]) for r in hub.engine.runs(limit=50) if r["workflow_id"] == "pieces-flow"]


def test_a_start_by_hand_makes_the_record_and_the_run_is_about_it_from_then_on(day):
    amara = M(day, "amara")
    run = day.engine.start(amara, "pieces-flow")
    (ref,) = writeups(day)
    assert run["record"] == ref and run["ctx"]["run"]["record"] == ref and run["ctx"]["run"]["start_state"] == "draft"
    assert [r["id"] for r in runs(day)] == [run["id"]]                                    # the type's own workflow did not start a second
    assert TOLD == [ref] and open_work(day, run) == ["piece"]                             # what comes after it has the record
    assert [r["id"] for r in day.engine.runs(record=ref)] == [run["id"]]
    assert App(day, dev=False)._opened_href(amara, day.workflow("pieces-flow")[0], run) == f"/records/{ref}"      # where who started it goes next
    answer(day, run, amara, "done")
    assert status(day, ref) == "review" and day.engine.run(run["id"])["status"] == "completed"
    with pytest.raises(Denied, match="made by a workflow"):                               # still nobody makes one by hand
        day.create_record(amara, "Writeup", {"title": "By hand"})


def test_the_clock_starts_it_the_same_way_and_ends_it_there_when_nothing_is_to_be_made(day):
    day.engine.tick(DAY)
    (ref,) = writeups(day)
    (run,) = runs(day)
    assert run["record"] == ref and open_work(day, run) == ["piece"]
    for answers in ({"made": False, "reference": ref}, {"summary": "There is one today"}):
        HOW["answers"] = answers
        run = day.engine.start(M(day, "amara"), "pieces-flow")
        assert run["status"] == "completed" and not run["record"] and open_work(day, run) == [] and writeups(day) == [ref] and TOLD == [ref]
        assert {k: s["state"] for k, s in run["steps"].items() if s["state"] != "skipped"} == {"open": "done"}
        assert not day.db.items.find_one({"run_id": run["id"], "status": {"$in": ["open", "claimed", "waiting"]}})


@pytest.mark.parametrize("how, says", [({"fails": True}, "nobody keeps the writeups"), ({"answers": {"reference": "Writeup/none"}}, "which is not a"),
                                       ({"answers": {"reference": "hoist"}}, "which is not a")])
def test_one_that_cannot_make_it_waits_and_is_tried_again(day, how, says):
    HOW.update(how)
    day.engine.tick(DAY)
    (run,) = runs(day)
    assert run["steps"]["open"]["state"] == "failed" and says in run["steps"]["open"]["error"]
    assert run["status"] == "running" and not run["record"] and writeups(day) == [] and TOLD == [] and open_work(day, run) == []
    assert notices_told(day, {"title": {"$regex": "Open the day's writeup failed"}})           # told, as any script that fails
    HOW.clear()
    day.engine.retry(M(day, "amara"), run["id"], "open")
    (ref,) = writeups(day)
    run = day.engine.run(run["id"])
    assert run["record"] == ref and TOLD == [ref] and open_work(day, run) == ["piece"]


def test_the_notice_of_a_first_act_that_failed_names_a_few_of_what_waits_and_speaks_of_no_record(day):
    """The whole workflow waits on it: here six names, "Move to Review" for two ways there."""
    longer = (FLOW.replace(state("review"), state("again", task("more", script=False)) + state("review"))
              + edge("later", "draft", "again") + edge("filed", "again", "review"))
    day.approve_workflow(M(day, "amara"), "pieces-flow", day.propose_workflow(M(day, "rana"), longer, "two ways")["version"])
    HOW["fails"] = True
    day.engine.tick(DAY)
    (run,) = runs(day)
    (notice,) = notices_told(day, {"run_id": run["id"], "kind": "notice"})
    assert notice["title"] == (
        "Open the day's writeup failed: nobody keeps the writeups. Waiting on it: Do piece; Do more; Say so and 3 more. Other steps go on. "
        "Fix the cause, then try it again from the work's page, where it shows as Stopped.")


def test_the_page_of_work_at_no_step_says_what_stopped_and_not_that_it_is_hidden(day):
    HOW["fails"] = True
    day.engine.tick(DAY)
    (run,) = runs(day)
    page = App(day, dev=False).respond("GET", f"/runs/{run['id']}", {"authorization": f"Bearer {token(day, 'amara')}"}, b"")[2].decode()
    head = page.split('class="run-now"', 1)[1].split("</dl>", 1)[0]
    assert "<dt>Now</dt><dd><b>Open the day&#x27;s writeup</b>" in head and "Stopped" in head and "a step you may not see" not in head
    assert "Nobody, until it is tried again" in head and "waits for stopped" not in head


def test_a_run_nova_starts_on_a_record_there_is_passes_it_over(day):
    ref = f"Writeup/{day.create_record(NOVA, 'Writeup', {'title': 'Brought in'})['id']}"
    (run,) = runs(day)
    with pytest.raises(Invalid, match="not started on one there is"):                     # a person never starts it on one, nor is offered to
        day.engine.start(M(day, "amara"), "pieces-flow", record=ref)
    assert day.engine.start_on(day.workflow("pieces-flow")[0]) == []
    assert run["record"] == ref and run["steps"]["open"]["state"] == "skipped" and writeups(day) == [ref] and TOLD == [ref] and open_work(day, run) == ["piece"]


# ------------------------------------------------------------------------------------------------ what a ``record.create`` makes there
OWN = next(line for line in TYPE.splitlines(True) if line.startswith("workflow = "))
OTHER = ('id = "other-flow"\ntitle = "Another way"\nrecord = "Writeup"\n[start]\nto = "draft"\n'
         + state("draft", task("look", script=False)) + state("review") + edge("seen", "draft", "review"))


@pytest.mark.parametrize("usual, given", [(True, None), (False, "pieces-flow"), (True, "pieces-flow"), (False, None), (True, "other-flow")],
                         ids=["its own", "the space's", "both", "neither", "the space gives another"])
def test_the_record_the_clock_s_run_makes_with_record_create_is_that_run_s(hub, usual, given):
    hub.authz.write([("group:document-controller", "member", member_ref("rana"))])
    rana, amara = M(hub, "rana"), M(hub, "amara")
    kept = 'owner = ["Space"]\n' + TYPE.replace(OWN, "")
    hub.approve(amara, "type", "Writeup", hub.propose("type", rana, (OWN if usual else "") + kept, "the day's")["version"])
    hub.pack.actions["test.open"] = act_open
    hub.pack.actions["test.told"] = lambda *a: None
    for wid, flow in (("pieces-flow", FLOW), ("other-flow", OTHER)):   # the type and the specification name it before it makes by record.create
        hub.approve_workflow(amara, wid, hub.propose_workflow(rana, flow, "the day's")["version"])
    by = {"workflow_specification": approve(hub, draft(hub, WORKFLOWS, workflows=follows(Writeup=given)))} if given else {}
    at = space(hub, **by)
    create = f'action = "record.create"\nparams = {{ type = "Writeup", data = {{ title = "Weekly", owned_by = "{at}" }} }}\n'
    hub.approve_workflow(amara, "pieces-flow", hub.propose_workflow(rana, FLOW.replace('action = "test.open"\n', create), "made by Nova")["version"])
    hub.engine.tick(DAY)
    (ref,) = writeups(hub)
    (run,) = runs(hub)
    assert run["record"] == ref and run["status"] == "running" and run["steps"]["open"]["state"] == "done" and open_work(hub, run) == ["piece"]
    follows_now = given or ("pieces-flow" if usual else None)
    assert hub.records.read(*ref.split("/"))["meta"].get("workflow") == follows_now
    others = [r["workflow_id"] for r in hub.engine.runs(record=ref) if r["id"] != run["id"]]
    assert others == (["other-flow"] if given == "other-flow" else [])


@pytest.mark.parametrize("was, now, says", [
    ('makes = "open"', 'makes = "told"', "makes names the first of its automations"),
    ('makes = "open"', 'makes = "nothing"', "makes names the first of its automations"),
    ('action = "test.open"\n', 'action = "test.open"\nwhen = "run.now != null"\n', "makes names the first of its automations"),
    ('action = "test.open"\n', 'action = "test.open"\non_fail = "review"\n', "makes names the first of its automations"),
    ('[trigger]\n', '[new_record]\ntitle = "Another"\n[trigger]\n', "in place of new_record"),
])
def test_a_start_that_could_go_on_without_its_record_is_refused(day, was, now, says):
    with pytest.raises(Invalid) as refused:
        day.propose_workflow(M(day, "rana"), FLOW.replace(was, now, 1), "a change")
    assert any(says in p for p in refused.value.problems), refused.value.problems
