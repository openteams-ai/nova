"""An edge out of a state that holds no work, or one that says ``by_hand``, is taken by hand (#768): a plain pipeline, in the neutral
boatyard (``tasks_yard``), about its tasks."""
import json

import pytest

from conftest import M, set_access
from nova import state_moves
from nova.hub import Denied, Invalid
from nova.web.records_pages import REQ
from nova.workflows import DefinitionError
from tasks_yard import a_yard, has, reviewed, status, stored, task, work
from test_module_added_pages import _get

EDGES = [
    {"id": "quote", "label": "Quote it", "from": "lead", "to": "quoted",
     "do": [{"id": "note", "title": "Note it", "action": "record.update",
             "params": {"ref": "{{run.record}}", "set": {"description": "Quoted"}}}]},
    {"id": "miss", "label": "Lost at once", "from": "lead", "to": "lost"},
    {"id": "talk", "label": "Talk terms", "from": "quoted", "to": "negotiating",
     "gates": [{"gate": "field-value", "field": "due", "is": "filled"}]},
    {"id": "drop", "label": "Lost", "from": "quoted", "to": "lost", "when": "record.milestone != true"},
    {"id": "agree", "label": "Agreed", "from": "negotiating", "to": "won"},
    {"id": "walk", "label": "Walk away", "from": "negotiating", "to": "lost", "by_hand": True, "comment": True},
]
SALE = {"id": "yard-sale", "title": "Sell a boat", "record": "Task", "summary": "A boat, from a lead to a sale.", "start": {"to": "lead"},
        "state": [{"id": "lead", "label": "Lead"}, {"id": "quoted", "label": "Quoted"},
                  {"id": "negotiating", "label": "Negotiating",
                   "work": [{"id": "agree-terms", "title": "Agree the terms", "kind": "task", "assign_to": "{{record.meta.assignee}}", "gates": [{"gate": "a-person"}]}]},
                  {"id": "won", "label": "Won", "terminal": True}, {"id": "lost", "label": "Lost", "terminal": True}],
        "edge": EDGES}


def put_in(hub, doc) -> None:
    """``doc`` in force: finn's proposal, approved by una; records that are there are left on what they follow."""
    try:
        version = hub.propose_workflow(M(hub, "finn"), json.dumps(doc))["version"]
    except (Invalid, DefinitionError) as ex:
        raise AssertionError(ex.problems)
    row = hub.db.workflow_versions.get(f"{doc['id']}@{version}")
    if row and row["status"] == "proposed" and state_moves.of_version(hub, doc["id"], hub.workflow_of(row)[0]):
        state_moves.say_for_version(hub, M(hub, "finn"), doc["id"], version, False, {})
    hub.approve_workflow(M(hub, "una"), doc["id"], version)


@pytest.fixture
def yard(tmp_path_factory, monkeypatch):
    def edit(doc):
        doc["access"]["schemes"]["tasks"] = {**doc["access"]["schemes"]["tasks"], "move": ["shipwright", "yard-lead"]}
    hub = a_yard(tmp_path_factory, monkeypatch, edit=edit, key="tasks-pipeline")
    put_in(hub, SALE)
    set_access(hub, "yard-sale", exits={"miss": ["yard-lead"]}, by="finn", approved_by="una")
    return hub, reviewed(hub, "Sales", workflow="yard-sale")


def offered(hub, who, ref) -> dict:
    rec = stored(hub, ref)
    rt = hub.type_for(hub.record_type("Task"), rec)
    return {x["t"]["label"]: x["why"] for x in hub.move_options(M(hub, who), rt, ref, rec) if x["t"]["by"] != "workflow"}


def mine(hub, ref) -> int:
    return hub.db.items.count({"record": ref, "status": {"$in": ["open", "claimed"]}, "kind": {"$in": ["task", "gate"]}})


def test_a_state_with_no_work_waits_for_a_move_by_hand_and_nothing_is_asked_of_anybody(yard):
    hub, sales = yard
    one = task(hub, sales, "A skiff")
    assert status(hub, one) == "lead" and mine(hub, one) == 0 and not hub.db.runs.count({"record": one, "status": "running"})
    assert offered(hub, "bo", one)["Quote it"] is None and "Lost at once" in offered(hub, "bo", one)   # two ways, a button each
    assert "Quote it" in _get(hub, "bo", f"/records/{one}")
    hub.move_record(M(hub, "bo"), one, "quoted")
    assert status(hub, one) == "quoted" and stored(hub, one)["description"] == "Quoted" and mine(hub, one) == 0


def test_the_move_list_and_the_edge_s_own_list_say_who_takes_it(yard):
    hub, sales = yard
    one = task(hub, sales, "A dory")
    assert offered(hub, "mel", one)["Quote it"]   # not on the Move list
    assert offered(hub, "bo", one)["Lost at once"] and offered(hub, "una", one)["Lost at once"] is None
    for who, to in (("mel", "quoted"), ("bo", "lost"), ("yard-agent", "lost")):
        with pytest.raises(Denied):
            hub.move_record(M(hub, who), one, to)
    assert status(hub, one) == "lead"
    assert not hub.db.items.count({"assignee": "yard-agent", "record": one})
    hub.move_record(M(hub, "una"), one, "lost")
    assert status(hub, one) == "lost"


def test_a_gate_keeps_the_edge_back_and_a_condition_takes_it_off_the_page(yard):
    hub, sales = yard
    one = task(hub, sales, "A punt")
    hub.move_record(M(hub, "bo"), one, "quoted")
    # what its gate wants filled in, the move's own form asks for: it is offered, and refused without it
    assert offered(hub, "bo", one)["Talk terms"] is None and 'name="due"' in _get(hub, "bo", f"/records/{one}/move?to=negotiating")
    with pytest.raises((Denied, Invalid)):
        hub.move_record(M(hub, "bo"), one, "negotiating")
    assert status(hub, one) == "quoted" and "Lost" in offered(hub, "bo", one)
    hub.update_record(M(hub, "bo"), one, {"due": "2030-05-01", "milestone": True})
    assert "Lost" not in offered(hub, "bo", one) and offered(hub, "bo", one)["Talk terms"] is None
    with pytest.raises(Denied):
        hub.move_record(M(hub, "bo"), one, "lost")


def test_an_edge_taken_by_hand_from_a_state_with_work_closes_the_work(yard):
    hub, sales = yard
    one = task(hub, sales, "A yawl", due="2030-05-01")
    hub.move_record(M(hub, "bo"), one, "quoted")
    hub.move_record(M(hub, "bo"), one, "negotiating")
    assert work(hub, one)["step_id"] == "agree-terms" and has(hub, one)
    assert offered(hub, "bo", one)["Walk away"] is None
    hub.move_record(M(hub, "bo"), one, "lost", comment="Bought elsewhere")
    assert status(hub, one) == "lost" and mine(hub, one) == 0 and not hub.db.runs.count({"record": one, "status": "running"})


def test_a_move_that_says_comment_is_refused_without_one_however_it_is_made(yard):
    hub, sales = yard
    one = task(hub, sales, "A ketch", due="2030-05-01")
    hub.move_record(M(hub, "bo"), one, "quoted")
    hub.move_record(M(hub, "bo"), one, "negotiating")
    for said in (None, "", "   "):
        with pytest.raises(Invalid, match="Walk away needs a comment: say why."):
            hub.move_record(M(hub, "bo"), one, "lost", comment=said)
    with pytest.raises(Invalid, match="Walk away needs a comment: say why."):   # as a change of its state, as the API writes it
        hub.update_record(M(hub, "bo"), one, {"status": "lost"})
    assert status(hub, one) == "negotiating"
    page = _get(hub, "bo", f"/records/{one}/move?to=lost")
    assert f'>Comment{REQ}<textarea name="_comment" rows="3" required>' in page
    hub.update_record(M(hub, "bo"), one, {"status": "lost"}, comment="Bought elsewhere")
    assert status(hub, one) == "lost"


def test_the_work_s_own_edge_is_taken_as_ever(yard):
    hub, sales = yard
    one = task(hub, sales, "A ketch", due="2030-05-01")
    hub.move_record(M(hub, "bo"), one, "quoted")
    hub.move_record(M(hub, "bo"), one, "negotiating")
    hub.engine.complete(M(hub, "bo"), work(hub, one)["id"], {})
    assert status(hub, one) == "won" and mine(hub, one) == 0


def test_a_record_made_before_the_workflow_changed_takes_the_new_edge(yard):
    hub, _ = yard
    first = {**SALE, "id": "yard-hire", "title": "Hire a boat", "edge": EDGES[:2],
             "state": [{"id": "lead", "label": "Lead"}, {"id": "quoted", "label": "Quoted", "terminal": True},
                       {"id": "lost", "label": "Lost", "terminal": True}]}
    put_in(hub, first)
    hires = reviewed(hub, "Hires", workflow="yard-hire")
    one = task(hub, hires, "A canoe")
    hub.move_record(M(hub, "bo"), one, "quoted")
    assert status(hub, one) == "quoted"
    put_in(hub, {**SALE, "id": "yard-hire", "title": "Hire a boat"})
    assert status(hub, one) == "quoted"
    hub.update_record(M(hub, "bo"), one, {"due": "2030-05-01"})
    assert status(hub, one) == "quoted"
    hub.move_record(M(hub, "bo"), one, "negotiating")
    assert status(hub, one) == "negotiating" and work(hub, one)["step_id"] == "agree-terms"
