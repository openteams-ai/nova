"""A step's action that isn't done at once (``"goes_on": true``, ``nova.later``): the step stays open, the clock runs it again, each time as whoever
set it going and only while they may still do what they did then. The records are those of tests/test_reach_core.py."""
import json
from datetime import timedelta

import pytest

from conftest import M, set_access
from nova import actions, sandbox
from test_own_actions import a_problem, approved, in_force, problems
from test_reach_core import _world

CODE = """def run(input, nova):
    seen = nova.kept() or []
    seen = seen + [input['record']['fields']['title']]
    nova.keep(seen)
    if len(seen) == 2 and input['record']['fields']['title'] == 'Audit of bolt':
        raise ValueError('the second go broke')
    if len(seen) < 3:
        nova.later(5, str(len(seen)) + ' of 3 read')
        return {'comment': None}
    return {'output': {'goes': len(seen)}}
"""


def counting(**over):
    doc = {"id": "count", "title": "Count slowly", "record": "Audit", "reads": ["title"], "goes_on": True,
           "output": [{"name": "goes", "type": "number", "required": True}], "code": CODE}
    return json.dumps({**doc, **over})


def flow(wid):
    return json.dumps({"id": wid, "title": "Count", "record": "Audit", "trigger": {}, "start": {"to": "counted", "do": [
        {"id": "count", "title": "Count the audits", "action": "own.count"}]},
        "state": [{"id": "counted", "label": "Counted", "work": [{"id": "named", "title": "Named", "kind": "wait", "until": "record.title != null"}]},
                  {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "over", "label": "Over", "from": "counted", "to": "done"}]})


@pytest.fixture
def world(hub):
    refs = _world(hub)
    approved(hub, counting())
    return hub, refs


def started(hub, refs, who="liam", on="audit_cove", wid="count-it"):
    if not hub.db.workflow_versions.exists({"workflow_id": wid}):
        in_force(hub, flow(wid))
        set_access(hub, wid, start=sorted({*M(hub, "liam")["roles"], *M(hub, "amara")["roles"]}))
    clock = {"id": "clock", "kind": "automation", "name": "Nova", "status": "active"}
    return hub.engine.start(M(hub, who) if who else clock, wid, record=refs[on], via_automation=not who)["id"]


def step(hub, run):
    return hub.engine.run(run)["steps"]["count"]


def tick(hub, minutes):
    hub.engine.tick(hub.engine.instant() + timedelta(minutes=minutes))


def laters(hub, run):
    return [e for e in hub.db.events.find({"run_id": run, "action": "step.later"}, sort="seq")]


# ------------------------------------------------------------------------------------------------ going on
def test_it_goes_on_when_its_time_has_come_and_not_before_and_says_how_far_it_is(world):
    hub, refs = world
    run = started(hub, refs)
    st = step(hub, run)
    assert st["state"] == "waiting" and st["later"]["goes"] == 1 and st["later"]["words"] == "1 of 3 read", st
    line = hub.db.items.get(hub.engine.run(run)["item"])["waiting"]
    assert "Count the audits: 1 of 3 read, goes on at " in line, line
    tick(hub, 4)
    assert step(hub, run)["later"]["goes"] == 1 and len(laters(hub, run)) == 1
    tick(hub, 6)
    assert step(hub, run)["later"]["words"] == "2 of 3 read"
    tick(hub, 12)
    done = hub.engine.run(run)
    assert done["steps"]["count"]["state"] == "done" and done["status"] == "completed" and done["ctx"]["count"]["goes"] == 3


def test_the_history_of_the_record_says_how_far_it_is(world):
    hub, refs = world
    run = started(hub, refs)
    stages = hub.record_journey(M(hub, "liam"), refs["audit_cove"])["stages"]
    said = json.dumps(stages, default=str)
    assert "1 of 3 read, goes on at " in said, (run, said)
    listed = json.dumps(hub.record_activity(M(hub, "liam"), refs["audit_cove"]), default=str)
    assert "1 of 3 read, goes on at " in listed, (run, listed)


def test_a_worker_goes_on_with_it_and_it_is_still_there_after_a_restart(world, monkeypatch):
    hub, refs = world
    monkeypatch.setattr(hub, "jobs_async", True, raising=False)
    run = started(hub, refs)
    hub.engine.run_jobs()
    assert step(hub, run)["state"] == "waiting"
    again = type(hub.engine)(hub)   # what a new process has: nothing but what is kept
    again.tick(again.instant() + timedelta(minutes=6))
    assert step(hub, run)["state"] == "queued" and step(hub, run)["later"]["goes"] == 1
    again.run_jobs()
    assert step(hub, run)["later"]["goes"] == 2


def test_two_runs_at_once_keep_their_own_place(world):
    hub, refs = world
    one, two = started(hub, refs), started(hub, refs, on="audit_acme", who="amara")
    for minutes in (6, 12):
        tick(hub, minutes)
    for run in (one, two):
        assert hub.engine.run(run)["ctx"]["count"]["goes"] == 3


def test_a_failure_in_a_later_go_is_the_steps_own_and_keeps_nothing_of_that_go(world):
    hub, refs = world
    run = started(hub, refs, on="audit_bolt")
    tick(hub, 6)
    st = step(hub, run)
    assert st["state"] == "failed" and "the second go broke" in st["error"], st
    assert [json.loads(r["value"]) for r in hub.db.action_kept.find({})] == [["Audit of bolt"]]


# ------------------------------------------------------------------------------------------------ when it does not go on
def test_a_run_that_is_stopped_does_not_go_on(world):
    hub, refs = world
    run = started(hub, refs)
    hub.engine.cancel(M(hub, "liam"), run, "enough")
    tick(hub, 6)
    assert hub.engine.run(run)["status"] == "cancelled" and len(laters(hub, run)) == 1


def not_gone_on(hub, run, words):
    tick(hub, 6)
    st = step(hub, run)
    assert st["state"] == "failed" and words in st["error"], st
    assert [json.loads(r["value"]) for r in hub.db.action_kept.find({})] == [["Audit of cove"]]   # nothing ran


def test_somebody_switched_off_is_not_gone_on_for(world):
    hub, refs = world
    run = started(hub, refs)
    hub.db.members.set("liam", {"status": "inactive"})
    not_gone_on(hub, run, "may no longer do what they did then")


def test_somebody_who_may_no_longer_start_it_is_not_gone_on_for(world):
    hub, refs = world
    run = started(hub, refs)
    set_access(hub, "count-it", start=[])
    not_gone_on(hub, run, "may no longer do what they did then")


def test_somebody_who_may_no_longer_read_the_record_is_not_gone_on_for(world, monkeypatch):
    hub, refs = world
    run = started(hub, refs)
    read = hub.read_record

    def closed(member, ref, *a, **k):
        if member["id"] == "liam":
            from nova.hub import NotFound
            raise NotFound("no such record")
        return read(member, ref, *a, **k)
    monkeypatch.setattr(hub, "read_record", closed)
    not_gone_on(hub, run, "may no longer do what they did then")


def test_an_action_that_is_retired_does_not_go_on(world):
    hub, refs = world
    run = started(hub, refs)
    hub.db.action_versions.update({"action_id": "count", "status": "active"}, {"$set": {"status": "retired"}}, many=True)
    not_gone_on(hub, run, "is not an approved action any more")


def after_a_task(wid):
    """The action runs on the way out of a person's task: whoever finishes the task sets it going."""
    return json.dumps({"id": wid, "title": "Count after a look", "record": "Audit", "trigger": {}, "start": {"to": "open"},
        "state": [{"id": "open", "label": "Open", "work": [{"id": "look", "title": "Look", "kind": "task", "gates": [{"gate": "a-person"}],
                                                            "fields": [{"name": "seen", "type": "string"}]}]},
                  {"id": "counted", "label": "Counted", "work": [{"id": "named", "title": "Named", "kind": "wait", "until": "record.title != null"}]},
                  {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "on", "label": "On", "from": "open", "to": "counted",
                  "do": [{"id": "count", "title": "Count the audits", "action": "own.count"}]},
                 {"id": "over", "label": "Over", "from": "counted", "to": "done"}]})


@pytest.mark.parametrize("handed_over", [False, True])
def test_what_a_person_set_going_by_finishing_a_task_goes_on_after_the_item_has_moved_on(world, handed_over):
    hub, refs = world
    in_force(hub, after_a_task("look-then-count"))
    roles = sorted(M(hub, "liam")["roles"])
    others = sorted(set(M(hub, "amara")["roles"]) - set(roles))
    set_access(hub, "look-then-count", start=roles, exits={"on": others if handed_over else roles})
    run = hub.engine.start(M(hub, "liam"), "look-then-count", record=refs["audit_cove"])
    item = next(i for i in hub.db.items.find({"run_id": run["id"]}))
    if handed_over:   # (as an escalation leaves it: a group that takes it in place of the step's own)
        hub.db.items.set(item["id"], {"role": roles[0]})
    hub.engine.claim(M(hub, "liam"), item["id"])
    hub.engine.complete(M(hub, "liam"), item["id"], {"seen": "yes"})
    assert step(hub, run["id"])["later"]["held"]["may"] is True   # (so a later go asks that right of them again)
    for minutes in (6, 12):
        tick(hub, minutes)
    st = step(hub, run["id"])
    assert st["state"] == "done", st


@pytest.mark.parametrize("name, value, says", [("MAX_GOES", 2, "at most 2 times"), ("MAX_GOING_DAYS", 0, "for at most 0 days")])
def test_a_step_stops_at_its_limits(world, monkeypatch, name, value, says):
    hub, refs = world
    monkeypatch.setattr(actions, name, value)
    run = started(hub, refs)
    if name == "MAX_GOES":
        tick(hub, 6)
    st = step(hub, run)
    assert st["state"] == "failed" and says in st["error"], st


# ------------------------------------------------------------------------------------------------ what is named and approved
def test_only_an_action_that_says_so_goes_on_and_its_approver_reads_it(hub):
    _world(hub)
    assert actions.GOES_ON in hub._signs("action", {"version": 1, "action_id": "count", "source": counting()}, actions.parse(counting()))[0]
    a_problem(problems(hub, counting(goes_on="yes")), "goes_on: true or false")
    a_problem(problems(hub, counting(code="def run(input):\n    return {}\n")), "write `def run(input, nova):`")


@pytest.mark.parametrize("goes_on, call, says", [(False, "nova.later(5, 'x')", "does not say"), (True, "nova.later(0, 'x')", "from 1 to 1440"),
                                                 (True, "nova.later(1441, 'x')", "from 1 to 1440"), (True, "nova.later(5, ' ')", "how far it is")])
def test_what_later_takes(world, goes_on, call, says):
    from nova import asks
    hub, _ = world
    a = actions.parse(counting(goes_on=goes_on))
    ask = asks.Asks.__new__(asks.Asks)
    ask.a, ask.going = a, None
    minutes, words = {"nova.later(5, 'x')": (5, "x"), "nova.later(0, 'x')": (0, "x"), "nova.later(1441, 'x')": (1441, "x"),
                      "nova.later(5, ' ')": (5, " ")}[call]
    with pytest.raises(sandbox.Refused, match=says):
        ask.later(None, minutes, words)
