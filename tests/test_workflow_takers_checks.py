"""Checks a workflow keeps now that a step names no role (the removal of the step ``role``): a task given to a person that no group may take has no
``escalate_to`` or ``people_role``, ``cancel_by`` names groups the organization defines, and work no group may take is said so.

The boatyard (tests/packs/neutral): the yard job's first state is estimated (exit ``estimated``, listed for the shipwrights);
its jobs are in the ``yardwork`` scheme.
"""
import copy
import json

import pytest

import specs
from conftest import M, say_line
from nova import permission_lines as lines
from nova.workflows import DefinitionError
from test_check_together import FLOW
from test_exit_takers import a_yard


def source(hub, edit) -> str:
    doc = json.loads(hub.workflow("yard-job")[1]["source"])
    edit(doc)
    return json.dumps(doc)


def own_work(doc):
    doc["state"][0]["work"][0].update(assign_to="{{record.holder}}", due="2d", escalate_to="yard-lead")


def unlist_estimated(doc):
    doc["access"]["workflows"]["yard-job"]["exits"].pop("estimated")


def problems_of(hub, text) -> list[str]:
    with pytest.raises(DefinitionError) as exc:
        hub.check_workflow(text)
    return exc.value.problems


def test_a_task_given_to_a_person_that_no_group_may_take_has_no_escalate_to_or_people_role(tmp_path, monkeypatch):
    def nobody(doc):   # the exit lists no group and the Move list is empty: nobody takes it over
        unlist_estimated(doc)
        doc["access"]["schemes"]["yardwork"]["move"] = []
    hub, _ = a_yard(tmp_path, monkeypatch, nobody)
    bad = problems_of(hub, source(hub, own_work))
    assert any("step estimate: a task given to one person (assign_to) that no group may take (its ways out list none, and the "
               "Move list of its record type is empty): nobody takes it over, so it has no escalate_to or people_role" in p
               for p in bad), bad
    def people_role(doc):
        doc["state"][0]["work"][0].update(assign_to="{{record.holder}}", people_role="shipwright")
    assert any("has no escalate_to or people_role" in p for p in problems_of(hub, source(hub, people_role)))
    hub.check_workflow(source(hub, lambda d: d["state"][0]["work"][0].update(assign_to="{{record.holder}}")))   # on its own it is fine


def test_a_task_given_to_a_person_and_taken_by_the_move_list_may_have_an_escalation(tmp_path, monkeypatch):
    hub, _ = a_yard(tmp_path, monkeypatch, unlist_estimated)   # the exit lists none: the Move list (it has groups) takes it
    hub.check_workflow(source(hub, own_work))


def test_a_task_given_to_a_person_whose_exits_list_a_group_may_have_an_escalation(tmp_path, monkeypatch):
    hub, _ = a_yard(tmp_path, monkeypatch, lambda doc: None)   # the exit lists the shipwrights: the work is theirs too
    hub.check_workflow(source(hub, own_work))


def test_cancel_by_names_groups_the_organization_defines(tmp_path, monkeypatch):
    hub, _ = a_yard(tmp_path, monkeypatch, lambda doc: None)
    hub.check_workflow(source(hub, lambda d: d.update(cancel_by=["shipwright"])))
    bad = problems_of(hub, source(hub, lambda d: d.update(cancel_by=["wizard"])))
    assert any("cancel_by: there is no group 'wizard'" in p for p in bad), bad


def test_work_no_group_may_take_is_warned_of_a_persons_too_and_one_that_is_taken_is_not(tmp_path, monkeypatch):
    def nobody(doc):
        doc["access"]["workflows"]["yard-job"]["exits"].pop("estimated")
        doc["access"]["schemes"]["yardwork"]["move"] = []
    hub, _ = a_yard(tmp_path, monkeypatch, nobody)
    said = hub.access_warnings()
    assert ("Nobody may take 'Estimate the job' in Yard job: none of the ways out of its state lists a group, and nobody may move "
            "yard job records.") in said, said
    assert not [w for w in said if "'Agree the estimate" in w or "'Do the work'" in w]   # their exits list groups
    wf = hub.workflow("yard-job")[0]
    assert hub.workflow_access_warnings(wf) == [w for w in said if "Yard job" in w and "Nobody may take" in w]
    # given to one person, no group may take it still: warned of like any other (naming a person is no way round the lists)
    mine = hub.check_workflow(source(hub, lambda d: d["state"][0]["work"][0].update(assign_to="{{record.holder}}")))
    assert [w for w in hub.workflow_access_warnings(mine) if "Nobody may take 'Estimate" in w]
    # and a group on the Move list takes it
    hub2, _ = a_yard(tmp_path / "again", monkeypatch, lambda doc: (nobody(doc), doc["access"]["schemes"]["yardwork"].update(move=["dock-office"])))
    assert not [w for w in hub2.access_warnings() if "Nobody may take" in w]


def a_new_workflow(hub):
    """The yard job's text under an id nothing is in force by, and which no list of ``access`` names."""
    return hub.check_workflow(source(hub, lambda d: d.update(id="yard-second")))


def nobody_notes(hub, wf) -> list[str]:
    return [n for n in hub.agent_impact_of(None, wf) if "Nobody may take" in n]


def test_a_new_workflow_is_taken_by_the_move_list_of_the_record_type_it_names(tmp_path, monkeypatch):
    hub, _ = a_yard(tmp_path, monkeypatch, lambda doc: None)
    assert hub.move_groups("Job")
    assert nobody_notes(hub, a_new_workflow(hub)) == []


def test_a_new_workflow_no_exit_list_and_no_move_list_takes_is_warned_of(tmp_path, monkeypatch):
    hub, _ = a_yard(tmp_path, monkeypatch, lambda doc: doc["access"]["schemes"]["yardwork"].update(move=[]))
    said = nobody_notes(hub, a_new_workflow(hub))
    assert ("Warning: Nobody may take 'Estimate the job' in Yard job: none of the ways out of its state lists a group, and "
            "nobody may move yard job records.") in said, said
    assert hub.move_groups("Nothing") == []   # a type the organization does not have: no group, and nothing raised


def test_a_workflow_not_yet_in_force_is_checked_against_the_move_list_of_its_record_type(tmp_path, monkeypatch):
    """An organization's own workflow is in no file and not in force while it is checked: its steps are taken by the Move list all the same."""
    hub, _ = a_yard(tmp_path, monkeypatch, lambda doc: None)   # the new id: no list of ``access`` names its exits

    def new(doc):
        doc.update(id="yard-second")
        own_work(doc)
    wf = hub.check_workflow(source(hub, new))
    assert hub.move_groups("Job") and next(s for s in wf.steps if s.id == "estimate").takers == hub.move_groups("Job")


def test_a_move_list_that_only_a_spaces_specification_gives_takes_the_work_of_a_workflow_being_checked(hub):
    specs.lending(hub)
    flow = copy.deepcopy(FLOW)
    flow.update(id="lend-again", title="Lend again")
    flow["state"][0]["work"][0].update(assign_to="{{record.meta.created_by}}", due="2d", escalate_to="workshop-technician")
    say_line(hub, "EquipmentLoan", move=[])
    assert any("no group may take" in p for p in problems_of(hub, json.dumps(flow)))
    lists = {a: ["workshop-technician"] for a in ("view", "create", "edit", "move", "delete")}
    spec = specs.approve(hub, f"{lines.TYPE}/" + hub.create_record(M(hub, "rana"), lines.TYPE, {
        "name": "Shed work", lines.LINK: {"reference": lines.STANDARD_RECORDS},
        "lines": [{"types": ["EquipmentLoan"], **lists}, {"types": ["Space"], "view": ["everyone"]}]})["id"], by="rana")
    specs.space(hub, "Shed", permission_specification=spec)
    wf = hub.check_workflow(json.dumps(flow))
    assert next(s for s in wf.steps if s.id == "lend").takers == ["workshop-technician"]
