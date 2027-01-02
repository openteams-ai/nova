"""A value a workflow carries on (``context.set``, an answer, an input) is written only where the people who may read the
field it came from read it, as a direct copy is."""
from __future__ import annotations

import json

import pytest
from conftest import M, say_line
from gates_yard import a_yard
from test_gates_asked import stored, the_item, use

from nova.live import live_of

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

ONLY = {"view": ["yard-lead"], "change": ["yard-lead"]}
WITH_THE_AGENT = {"view": ["yard-lead", "shipwright"], "change": ["yard-lead", "shipwright"]}
PAINTED = {"event": "record.updated:Job", "where": "record.paint == 'red' and record.what == 'Antifoul the hull'"}
HOURS = {"id": "keep", "title": "Keep", "action": "context.set", "params": {"hours": "{{record.hours}} hours", "boat": "{{record.what}}"}}


def flow(*steps, **more):
    return {"id": "yard-watch", "title": "Watch the yard", "record": "Job", "trigger": PAINTED,
            "start": {"label": "Go", "to": "done", "do": list(steps)},
            "state": [{"id": "done", "label": "Done", "terminal": True}], **more}


def said(value, **over):
    return {"id": "say", "title": "Say", "action": "record.update", "params": {"set": {"what": value}}, **over}


def noted(value):
    return {"id": "note", "title": "Note", "action": "record.comment", "params": {"body": value, "by": "una"}}


def another(value):
    return {"id": "again", "title": "Again", "action": "record.create",
            "params": {"type": "Job", "data": {"holder": "{{record.holder}}", "what": value, "stage": "dropped"}}}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    def edit(doc):
        doc["access"]["workflows"]["yard-watch"] = {"start": ["yard-lead"]}
    return a_yard(tmp_path_factory.getbasetemp() / "carried", monkeypatch, key="carried-values", edit=edit)


def limit(hub, who=ONLY):
    say_line(hub, "Job", fields={"Job": {"hours": who}})


def painted(hub) -> str:
    """A job with hours, painted red by the yard lead, which starts the workflow."""
    una = M(hub, "una")
    holder = hub.create_record(una, "Holder", {"name": "Ida Rafuse", "berth": "C14", "phone": "902 555 0142"})
    ref = "Job/" + hub.create_record(una, "Job", {"holder": {"reference": f"Holder/{holder['id']}"}, "what": "Antifoul the hull",
                                                  "stage": "asked", "hours": 4321})["id"]
    hub.update_record(una, ref, {"paint": "red"})
    return ref


def refusals(hub, run) -> str:
    return " ".join(str(ev["data"].get("error") or "") for ev in hub.db.events.find({"run_id": run["_id"]}))


def nowhere(hub, ref, why: str = "only some may see the hours of yard jobs") -> str:
    """The run stopped, saying ``why``, and the value is in no record, comment or track event of it."""
    run = hub.db.runs.find_one({"record": ref, "workflow_id": "yard-watch"})
    told = refusals(hub, run)
    assert why in told and "4321" not in told, told
    assert run["status"] != "completed"
    assert stored(hub, ref)["what"] == "Antifoul the hull"
    assert not [c for c in comments(hub, ref) if "4321" in c]
    assert not [r for r in hub.db.runs.find({"workflow_id": "yard-job"}) if "4321" in json.dumps(r["ctx"].get("input"))]
    return told


def comments(hub, ref) -> list[str]:
    return [e["text"] for e in live_of(hub).comments(M(hub, "una"), ref)]


@pytest.mark.parametrize("write", [said("{{keep.hours}}"), noted("{{keep.hours}}"), another("{{keep.hours}}"), said("{{keep}}")],
                         ids=["a field", "a comment", "a made record", "all of it"])
def test_a_value_kept_for_later_is_written_as_the_direct_copy_is(hub, write):
    use(hub, flow(HOURS, write))
    limit(hub)
    nowhere(hub, painted(hub))


def test_so_is_one_kept_twice(hub):
    again = {"id": "more", "title": "More", "action": "context.set", "params": {"told": "{{keep.hours}}"}}
    use(hub, flow(HOURS, again, said("{{more.told}}")))
    limit(hub)
    nowhere(hub, painted(hub))


def test_what_was_kept_beside_it_from_an_open_field_is_written(hub):
    use(hub, flow(HOURS, said("{{keep.boat}}, again")))
    limit(hub)
    assert stored(hub, painted(hub))["what"] == "Antifoul the hull, again"


def test_a_field_nobody_limits_is_carried_as_before(hub):
    use(hub, flow(HOURS, said("{{keep.hours}}")))
    assert stored(hub, painted(hub))["what"] == "4321 hours"


def test_the_run_keeps_the_name_of_the_field_and_not_what_it_holds(hub):
    use(hub, flow(HOURS))
    limit(hub)
    ref = painted(hub)
    kept = hub.db.runs.find_one({"record": ref, "workflow_id": "yard-watch"})["ctx"]["run"]["carried"]
    assert kept == {"keep": {"hours": ["Job.hours"]}}


TELL = json.dumps({"id": "tell-hours", "title": "Tell the hours", "record": "Job", "summary": "Says them.",
                   "params": [{"name": "by", "type": "member", "required": True}, {"name": "spent", "type": "string"}], "writes": {},
                   "output": [{"name": "said", "type": "string"}],
                   "code": "def run(input):\n    return {'output': {'said': 'booked ' + input['params']['spent']}}\n"})


def test_what_an_action_gives_back_counts_as_what_it_was_given(hub):
    hub.approve_action(M(hub, "finn"), "tell-hours", hub.propose_action(M(hub, "una"), TELL)["version"])
    tell = {"id": "tell", "title": "Tell", "action": "own.tell-hours", "params": {"by": "una", "spent": "{{record.hours}}"}}
    use(hub, flow(tell, said("{{tell.said}}")))
    limit(hub)
    ref = painted(hub)
    # the action's answer is itself written on the job, so it is refused there, before the comment that would quote it
    nowhere(hub, ref, "not everybody who may read a yard job may read all that the action was given of a yard job: nothing was written")
    run = hub.db.runs.find_one({"record": ref, "workflow_id": "yard-watch"})
    assert hub.engine.run(run["_id"])["steps"]["tell"]["state"] == "failed"
    assert "booked" not in json.dumps(run["ctx"], default=str) and not [c for c in comments(hub, ref) if "booked" in c]


def test_an_input_filled_from_the_field_is_written_as_the_field_is(hub):
    use(hub, flow(said("{{input.spent}}"), input=[{"name": "spent", "type": "string", "default": "{{record.hours}}"}]))
    limit(hub)
    nowhere(hub, painted(hub))


def estimate(who):
    return {"id": "guess", "title": "Guess", "kind": "task", "skill": "job-estimate", "assign_to": who,
            "fields": [{"name": "note", "type": "text", "default": "{{record.hours}}"}]}


def answered(hub, who) -> str:
    walk = {"id": "yard-watch", "title": "Watch the yard", "record": "Job", "trigger": PAINTED, "start": {"to": "guessing"},
            "state": [{"id": "guessing", "label": "Guessing", "work": [estimate(who)]}, {"id": "done", "label": "Done", "terminal": True}],
            "edge": [{"id": "out", "from": "guessing", "to": "done", "do": [said("{{guess.note}}")]}]}
    use(hub, walk)
    limit(hub, WITH_THE_AGENT)
    ref = painted(hub)
    hub.engine.complete(M(hub, who), the_item(hub, ref, "guess")["id"], {"note": "about 4321 hours"})
    return ref


def test_an_agents_answer_is_written_only_where_what_it_was_shown_may_be(hub):
    nowhere(hub, answered(hub, "yard-agent"))


def test_a_persons_own_answer_is_theirs(hub):
    assert stored(hub, answered(hub, "mel"))["what"] == "about 4321 hours"


def test_a_run_started_by_another_is_held_to_what_it_was_given(hub):
    child = {"id": "yard-tell", "title": "Tell the yard", "record": "Job", "trigger": {}, "input": [{"name": "spent", "type": "string"}],
             "start": {"label": "Go", "to": "done", "do": [said("{{input.spent}}")]},
             "state": [{"id": "done", "label": "Done", "terminal": True}]}
    use(hub, child)
    start = {"id": "go", "title": "Go on", "action": "workflow.start", "params": {"workflow": "yard-tell", "input": {"spent": "{{record.hours}}"}}}
    use(hub, flow(start))
    limit(hub)
    ref = painted(hub)
    run = hub.db.runs.find_one({"record": ref, "workflow_id": "yard-tell"})
    told = refusals(hub, run)
    assert "only some may see the hours of yard jobs" in told and "4321" not in told, told
    assert stored(hub, ref)["what"] == "Antifoul the hull"
