"""Gates in the browser (#603), as far as plain data shows it: each gate in words, what the form of an own gate writes, and where a
problem with a gate leads in the editor. The pages are in ``test_gate_pages.py``, the editor itself in ``test_gates_in_browser.py``."""
import json
from types import SimpleNamespace

import pytest
from gates_yard import FIELDS, a_task, job_flow, job_type

from nova import gates, remarks, schema
from nova.web import workflow_editor
from nova.web.gate_pages import _SAYS, GatePages, key

JOB = schema.parse(json.dumps({k: v for k, v in job_type(field=[*FIELDS, {"name": "team", "label": "Team", "type": "string"}, {
    "name": "start", "label": "Start", "type": "date"}]).items() if k not in ("workflow", "lifecycle", "part_of")}))
GROUPS = {"yard-lead": "Yard lead", "dock-office": "Dock office"}
OWN = gates.parse(json.dumps({"id": "calm", "title": "The water is calm", "about": "record", "types": ["Job"], "must": "record.hours", "message": "Wait."}))


class Said(GatePages):
    human = staticmethod(schema.human)
    hub = SimpleNamespace(gate=lambda gid: gates.stock().get(gid) or (OWN if gid == "calm" else None), record_type=lambda t: JOB,
                          group_words=lambda r: " or ".join(GROUPS[x] for x in ([r] if isinstance(r, str) else r)),
                          role_name=lambda r: " or ".join(GROUPS[x] for x in r) + (" group" if len(r) == 1 else " groups"),
                          states_above=lambda rt: {"moored": "Moored", "away": "Away"})


def said(*listed, **over):
    flow = job_flow(list(listed), **over)
    return list(Said().gate_words(flow).values())


@pytest.mark.parametrize("gate, words", [
    ({"gate": "named-in", "fields": ["keeper"]}, "Only the keeper"),
    ({"gate": "named-in", "fields": ["keeper", "helpers"]}, "Only the keeper or someone in Helpers"),
    ({"gate": "named-in", "fields": ["assignee", "reporter.manager"]}, "Only the assignee or the reporter's manager"),
    ({"gate": "in-group", "groups": ["yard-lead"]}, "Only the Yard lead group"),
    ({"gate": "in-group", "groups": ["yard-lead", "dock-office"]}, "Only the Yard lead or Dock office groups"),
    ({"gate": "in-group", "fields": ["team"]}, "Only someone in the group named in Team"),
    ({"gate": "a-person"}, "Only a person, never an agent"), ({"gate": "may", "may": "edit"}, "Only someone who may edit it"),
    ({"gate": "not-earlier", "work": ["ask-for"]}, "Nobody who did “Ask-for”"),
    ({"gate": "not-earlier", "wrote": True, "started": True, "fields": ["keeper"], "wrote_in": ["holder"]},
     "Nobody who wrote or changed the record or started this or is named in Keeper or wrote or changed what Berth holder names"),
    ({"gate": "field-value", "field": "due", "is": "filled"}, "Due is filled in"),
    ({"gate": "field-value", "field": "hours", "is": "at-most", "value": 4}, "Hours is at most 4"),
    ({"gate": "field-value", "field": "insured", "is": "equals", "value": False}, "Insured is no"),
    ({"gate": "field-value", "field": "paint", "is": "not", "value": "red"}, "Paint is not red"),
    ({"gate": "date-compared", "field": "due", "is": "after", "than": "start", "days": 1}, "Due is at least 1 day after Start"),
    ({"gate": "date-compared", "field": "due", "is": "within", "days": 3}, "Due is within 3 days of today"),
    ({"gate": "been-in", "states": ["working"]}, "It has been in “Being worked on”"),
    ({"gate": "been-in", "states": ["working", "done"], "never": True}, "It has never been in “Being worked on” or “Done”"),
    ({"gate": "place-in-state", "states": ["moored"]}, "What it is under is in “Moored”"),
    ({"gate": "signed", "count": 2, "groups": ["yard-lead"], "meaning": "Seen"}, "It is signed by 2 people of the Yard lead group as “Seen”"),
    ({"gate": "under-finished"}, "Everything under it is finished"), ({"gate": "only-nova"}, "Nobody by hand: only Nova"),
    ({"gate": "calm"}, "The water is calm")])
def test_a_gate_with_its_settings_is_a_sentence(gate, words):
    assert said(gate) == [words]


def test_every_gate_nova_brings_has_its_words():
    assert set(_SAYS) == {g.code for g in gates.stock().values()}


def test_gates_together_are_said_with_what_is_in_them():
    either = {"any": [{"gate": "named-in", "fields": ["keeper"]}, {"all": [{"gate": "a-person"}, {"gate": "in-group", "groups": ["yard-lead"]}]}]}
    whole = said(either)
    assert whole[0] == "Any one of these: Only the keeper; All of these: Only a person, never an agent; Only the Yard lead group"
    assert whole[1:] == ["Only the keeper", "All of these: Only a person, never an agent; Only the Yard lead group", "Only a person, never an agent",
                         "Only the Yard lead group"]


@pytest.mark.parametrize("gate, words", [
    ({"gate": "named-in"}, gates.stock()["named-in"].title), ({"gate": "field-value", "field": "hours", "is": "above"}, gates.stock()["field-value"].title),
    ({"gate": "in-group"}, gates.stock()["in-group"].title), ({"gate": "gone"}, "Gone"), ({"any": []}, "Any one of these"),
    ({"gate": "named-in", "fields": 7}, gates.stock()["named-in"].title), ({"gate": 7}, "7"), ({}, "A gate")])
def test_a_gate_that_is_not_set_yet_is_said_by_what_it_is(gate, words):
    assert said(gate) == [words]


def test_the_editor_looks_a_gate_up_by_how_its_own_script_writes_it():
    """``JSON.stringify`` puts no blanks in, and leaves a letter as it is."""
    assert key({"gate": "signed", "count": 2, "meaning": "Vérifié"}) == '{"gate":"signed","count":2,"meaning":"Vérifié"}'


def test_the_gates_of_work_are_said_too():
    flow = job_flow()
    flow["state"][2]["work"] = [a_task("work", gates=[{"gate": "not-earlier", "work": ["check"]}])]
    assert Said().gate_words(flow) == {'{"gate":"not-earlier","work":["check"]}': "Nobody who did “Check it”"}
    flow["state"][2]["work"] = [a_task("work", persons_only=True, not_by=["check", "run"])]   # the older words for it
    assert Said().gate_words(flow) == {'{"gate":"a-person"}': "Only a person, never an agent",
                                       '{"gate":"not-earlier","work":["check"],"started":true}': "Nobody who did “Check it” or started this"}
    for wrong in ({"edge": 3, "state": [None]}, {"state": [{"id": [], "work": [{"id": {}, "not_by": 3}]}]}, {"record": 4}, None):
        assert Said().gate_words(wrong) == {}


# ------------------------------------------------------------------------------------------------------ the editor's text
def test_a_problem_with_a_gate_leads_to_that_gate():
    flow = job_flow([{"gate": "named-in"}])
    where = workflow_editor.places(flow, ["edge pass: gate named-in: fields: say a field", "edge back: there is no gate 'x'", "edge gone: gate y: no"])
    assert where == [{"at": ["edge", 1], "field": "gates", "gate": "named-in"}, {"at": ["edge", 2], "field": "gates"}, None]


def test_a_group_of_gates_with_none_in_it_is_kept_for_the_check_to_name():
    text = workflow_editor.editor_text(job_flow([{"any": []}, {"gate": "in-group", "groups": []}]))
    assert remarks.loads(text)["edge"][1]["gates"] == [{"any": []}, {"gate": "in-group"}]


# --------------------------------------------------------------------------------------------------- an own gate's form
def test_the_form_writes_a_gate_and_keeps_what_it_has_no_control_for():
    f = {"title": "The keeper agrees ", "id": "", "summary": "", "types": "Job", "about": "person", "must": "record.keeper == me",
         "message": "Only its keeper may.", "kept": json.dumps({"remark": "Asked for in March", "must": "true"})}
    doc = Said().gate_from_form(f)
    assert doc == {"id": "the-keeper-agrees", "title": "The keeper agrees", "about": "person", "types": ["Job"], "must": "record.keeper == me",
                   "message": "Only its keeper may.", "remark": "Asked for in March"}
    assert gates.parse(json.dumps(doc)).must == "record.keeper == me"
    again = Said().gate_from_form({**f, "did": "keeper-only", "id": "other", "types": ["Job", "Record"], "kept": "nonsense"})
    assert (again["id"], again["types"]) == ("keeper-only", ["Job", "Record"])
    assert Said().gate_from_form({})["types"] == []
