"""Definitions proposed and approved as one are asked what each is asked alone (#770): the checks of ``Hub.propose``,
``propose_action``, ``propose_workflow`` and of their approvals. On the equipment loan of tests/test_check_together.py."""
import copy
import json

import pytest

from conftest import M
from nova import state_moves
from nova.hub import Invalid
from test_check_together import FLOW, LOAN, in_force, item, loans
from test_propose_together import proposed
from test_web import call, server, token  # noqa: F401 - server is a fixture

SKILL = {"id": "loan-letter", "title": "Write a loan letter", "instructions": "Write a short, kind letter about the loan.",
         "output": [{"name": "letter", "type": "text", "required": True}]}
ANSWERS = "def run(input):\n    return {'ok': True}\n"
ACTION = {"id": "loan-ok", "title": "Is the loan in order", "record": "EquipmentLoan", "reads": ["item"], "code": ANSWERS}


def problems(call_) -> str:
    return "; ".join(pytest.raises(Invalid, call_).value.problems)


def test_a_field_given_a_list_of_its_own_is_refused_as_it_is_alone(hub):
    own = copy.deepcopy(LOAN)
    own["field"][1]["scheme"] = "workshop-billing"
    own.pop("workflow")
    alone = problems(lambda: hub.propose("type", M(hub, "rana"), json.dumps(own)))
    assert "given no list of its own" in alone
    assert "given no list of its own" in problems(lambda: proposed(hub, [item("type", own), item("skill", SKILL)]))


def test_a_name_another_type_had_is_refused(hub):
    with hub.db:
        hub.db.set_setting(hub.RENAMES, {"EquipmentLoan": "Loan"})
    hub._defs_reset()
    plain = {k: v for k, v in LOAN.items() if k != "workflow"}
    assert "was called here" in problems(lambda: hub.propose("type", M(hub, "rana"), json.dumps(plain)))
    assert "was called here" in problems(lambda: proposed(hub, [item("type", plain), item("skill", SKILL)]))


def test_an_action_a_gate_asks_stays_one_that_only_answers(hub):
    loans(hub)
    hub.approve_action(M(hub, "amara"), "loan-ok", hub.propose_action(M(hub, "rana"), json.dumps(ACTION))["version"])
    gate = {"id": "loan-in-order", "title": "The loan is in order", "about": "record", "types": ["EquipmentLoan"], "action": "loan-ok",
            "message": "Put the loan in order first."}
    hub.approve(M(hub, "amara"), "gate", "loan-in-order", hub.propose("gate", M(hub, "rana"), json.dumps(gate))["version"])
    writes = {**ACTION, "writes": {"set": ["item"]}}
    assert "cannot be a gate" in problems(lambda: hub.propose_action(M(hub, "rana"), json.dumps(writes)))
    assert "cannot be a gate" in problems(lambda: proposed(hub, [item("action", writes), item("skill", SKILL)]))


def test_records_in_a_final_state_keep_it_when_the_workflow_comes_with_others(hub):
    final = copy.deepcopy(FLOW)
    final["state"][2]["final"] = True
    plain = {k: v for k, v in LOAN.items() if k != "lifecycle"}   # its states are the workflow's
    plain["field"] = plain["field"][:2]
    in_force(hub, ("type", plain), ("workflow", FLOW))
    hub.approve_workflow(M(hub, "amara"), "equipment-loan", _said(hub, hub.propose_workflow(M(hub, "rana"), json.dumps(final))["version"]))
    loan = hub.create_record(M(hub, "amara"), "EquipmentLoan", {"item": "Ladder"})
    with hub.db:
        hub.db.records.update({"type": "EquipmentLoan", "id": loan["id"]}, {"$set": {"data.status": "back"}})
    hub._request_forgets()
    no_longer = copy.deepcopy(FLOW)
    no_longer["title"] = "Lend equipment again"
    tid = proposed(hub, [item("workflow", no_longer), item("skill", SKILL)])
    _said(hub, hub.db.workflow_versions.find_one({"together": tid})["version"])
    row = hub.db.workflow_versions.find_one({"together": tid})
    with pytest.raises(Invalid) as no:
        hub.approve_together(M(hub, "amara"), tid, records_seen={"equipment-loan": state_moves.seen_of(row)})
    assert "which is final" in "; ".join(no.value.problems)
    assert hub.workflow("equipment-loan")[0].title == "Lend equipment"


def _said(hub, version: int) -> int:
    """Leave the records as they are, where the version asks what becomes of them."""
    row = hub.db.workflow_versions.get(f"equipment-loan@{version}")
    if state_moves.of_version(hub, "equipment-loan", hub.workflow_of(row)[0]):
        state_moves.say_for_version(hub, M(hub, "rana"), "equipment-loan", version, False, {})
    return version


def test_the_page_of_the_change_says_what_a_step_would_fail_on(server, hub, monkeypatch):  # noqa: F811
    tid = proposed(hub, [item("type", LOAN), item("workflow", FLOW)])
    monkeypatch.setattr(hub, "action_check_notes", lambda wid, version, member: ["As things stand it would fail when it runs: no such place"])
    page = call(server, "GET", f"/define/together/{tid}", token(hub, "amara"))[1]
    assert "As things stand it would fail when it runs: no such place" in str(page)


def test_a_definition_that_does_not_read_is_said_and_the_rest_of_the_set_is_still_answered(hub):
    loans(hub)
    broken = {**SKILL, "no_such_key": True}
    said = problems(lambda: proposed(hub, [item("action", ACTION), item("skill", broken)]))
    assert "no_such_key" in said


def test_an_action_may_search_by_a_state_that_a_workflow_of_the_set_brings(hub):
    plain = {k: v for k, v in LOAN.items() if k not in ("lifecycle", "workflow")}
    plain["field"] = plain["field"][:2]
    flow = {**FLOW, "usual": True}
    finds = {"id": "loan-find", "title": "Find lent loans", "record": "EquipmentLoan", "asks": {"EquipmentLoan": ["item"]},
             "code": "def run(input, nova):\n    return {'n': len(nova.records.find('EquipmentLoan', {'status': 'lent'}) or [])}\n",
             "output": [{"name": "n", "type": "number"}]}
    tid = proposed(hub, [item("type", plain), item("workflow", flow), item("action", finds), item("skill", SKILL)])
    hub.approve_together(M(hub, "amara"), tid)
    assert hub.action_versions("loan-find")[0]["status"] == "active" and hub.record_type("EquipmentLoan").lifecycle
