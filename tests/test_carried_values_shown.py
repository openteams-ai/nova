"""What a run shows of its steps gives no value of a field to who may not read it: the field's name stands in its place,
on the run's page, in the track, to the tools an agent reads with and to whoever does a later step."""
from __future__ import annotations

import json
import re

import pytest
from conftest import M
from gates_yard import FIELDS, a_yard, job_type
from test_carried_values import HOURS, TELL, flow, limit, painted, refusals, said
from test_gates_asked import stored, the_item, use

from nova import visibility

HIDDEN = "Hours: not shown to you"
QUOTING = {"id": "tell", "title": "Tell", "action": "own.tell-hours", "params": {"by": "una", "spent": "{{record.hours}}"}}
COPIED = {"id": "copy", "title": "Copy", "action": "context.set", "params": {"again": "{{keep.hours}}"}}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    def edit(doc):
        doc["access"]["workflows"]["yard-watch"] = {"start": ["yard-lead"]}
    return a_yard(tmp_path_factory.getbasetemp() / "shown", monkeypatch, key="carried-shown", edit=edit)


def ran(hub, *steps, **more):
    use(hub, flow(*steps, **more))
    ref = painted(hub)
    return ref, hub.engine.run(hub.db.runs.find_one({"record": ref, "workflow_id": "yard-watch"})["_id"])


def shown(hub, who, run) -> str:
    """Everything the run says of itself to ``who``."""
    viewer = visibility.Viewer(hub, M(hub, who))
    wf = viewer.workflow_of_run(run["id"])
    return re.sub(r"[0-9a-f]{12,}", "#", json.dumps([viewer.events(hub.track.list(run_id=run["id"], limit=100)), viewer.run_steps(wf, run), viewer.input_told(run)[0],
                       [(viewer.step_output(wf, run, s), viewer.step_error(wf, run, s), viewer.step_tells(wf, run, s)) for s in run["steps"]]], default=str))   # (ids and hashes hold any digits)


@pytest.mark.parametrize("who", ["bo", "mel", "yard-agent"])
def test_who_may_not_read_a_field_reads_its_name(hub, who):
    ref, run = ran(hub, HOURS, COPIED, said("{{copy.again}}"))
    limit(hub)
    told = shown(hub, who, run)
    assert "4321" not in told and HIDDEN in told, told
    assert "Antifoul the hull" in told


def test_who_may_read_it_reads_the_value_and_it_stays_stored(hub):
    ref, run = ran(hub, HOURS)
    limit(hub)
    told = shown(hub, "una", run)
    assert "4321 hours" in told and HIDDEN not in told
    assert hub.engine.run(run["id"])["ctx"]["keep"]["hours"] == "4321 hours"


def test_what_an_action_was_given_and_gave_back(hub):
    hub.approve_action(M(hub, "finn"), "tell-hours", hub.propose_action(M(hub, "una"), TELL)["version"])
    ref, run = ran(hub, QUOTING)
    assert "booked 4321" in shown(hub, "bo", run)
    limit(hub)
    told = shown(hub, "bo", run)
    assert "4321" not in told and HIDDEN in told, told


def test_a_run_that_kept_no_names_is_read_from_its_definition(hub):
    ref, run = ran(hub, HOURS, COPIED)
    limit(hub)
    hub.db.runs.set(run["id"], {"ctx": {**run["ctx"], "run": {k: v for k, v in run["ctx"]["run"].items() if k != "carried"}}})
    told = shown(hub, "bo", hub.engine.run(run["id"]))
    assert "4321" not in told and HIDDEN in told, told


def test_the_input_another_run_gave(hub):
    child = {"id": "yard-tell", "title": "Tell the yard", "record": "Job", "trigger": {}, "input": [{"name": "spent", "type": "string"}],
             "start": {"label": "Go", "to": "done"}, "state": [{"id": "done", "label": "Done", "terminal": True}]}
    use(hub, child)
    start = {"id": "go", "title": "Go on", "action": "workflow.start", "params": {"workflow": "yard-tell", "input": {"spent": "{{record.hours}}"}}}
    ref, run = ran(hub, start)
    limit(hub)
    other = hub.engine.run(hub.db.runs.find_one({"record": ref, "workflow_id": "yard-tell"})["_id"])
    for r in (run, other):
        told = shown(hub, "bo", r)
        assert "4321" not in told and HIDDEN in told, told
    hub.db.runs.set(other["id"], {"ctx": {**other["ctx"], "run": {k: v for k, v in other["ctx"]["run"].items() if k != "carried"}}})
    assert "4321" not in shown(hub, "bo", hub.engine.run(other["id"]))


def test_whoever_does_a_later_step_is_given_the_name(hub):
    check = {"id": "look", "title": "Look", "kind": "task", "assign_to": "bo", "context": ["keep"], "fields": [{"name": "note", "type": "text"}]}
    walk = {"id": "yard-watch", "title": "Watch the yard", "record": "Job", "trigger": flow()["trigger"],
            "start": {"to": "looking", "do": [HOURS]},
            "state": [{"id": "looking", "label": "Looking", "work": [check]}, {"id": "done", "label": "Done", "terminal": True}],
            "edge": [{"id": "out", "from": "looking", "to": "done"}]}
    use(hub, walk)
    ref = painted(hub)
    limit(hub)
    got = hub.engine.context(M(hub, "bo"), the_item(hub, ref, "look")["id"])
    assert got["context"]["keep"] == {"hours": HIDDEN, "boat": "Antifoul the hull"}


def without_hours(hub):
    """The type as it is once an edit has taken the hours out of it."""
    rt = job_type(field=[f for f in FIELDS if f["name"] != "hours"])
    out = hub.propose("type", M(hub, "una"), json.dumps(rt), "")
    hub.approve(M(hub, "finn"), "type", "Job", out["version"])
    assert "hours" not in {f["name"] for f in hub.record_type("Job").fields}


def test_a_field_its_type_no_longer_has_is_shown_to_no_more_people(hub):
    ref, run = ran(hub, HOURS)
    limit(hub)
    without_hours(hub)
    run = hub.engine.run(run["id"])
    told = shown(hub, "bo", run)
    assert "4321" not in told and HIDDEN in told, told
    assert "4321 hours" in shown(hub, "una", run)


def test_nor_written_where_more_people_read(hub):
    check = {"id": "look", "title": "Look", "kind": "task", "assign_to": "bo", "fields": [{"name": "note", "type": "text"}]}
    walk = {"id": "yard-watch", "title": "Watch the yard", "record": "Job", "trigger": flow()["trigger"],
            "start": {"to": "looking", "do": [HOURS]},
            "state": [{"id": "looking", "label": "Looking", "work": [check]}, {"id": "done", "label": "Done", "terminal": True}],
            "edge": [{"id": "out", "from": "looking", "to": "done", "do": [said("{{keep.hours}}")]}]}
    use(hub, walk)
    ref = painted(hub)
    limit(hub)
    without_hours(hub)
    hub.engine.complete(M(hub, "bo"), the_item(hub, ref, "look")["id"], {"note": "so"})
    run = hub.db.runs.find_one({"record": ref, "workflow_id": "yard-watch"})
    assert stored(hub, ref)["what"] == "Antifoul the hull" and run["status"] != "completed"
    assert "only some may see the hours of yard jobs" in refusals(hub, run)


def test_a_run_whose_workflow_cannot_be_read(hub):
    ref, run = ran(hub, HOURS, said("{{keep.hours}}"))
    limit(hub)
    hub.db.workflow_versions.update({"workflow_id": "yard-watch"}, {"$set": {"source": "{}"}})
    hub._sealed_ok.clear()
    run = hub.engine.run(run["id"])
    told = shown(hub, "bo", run)
    assert "4321" not in told and HIDDEN in told, told
    assert "4321 hours" in shown(hub, "una", run)
