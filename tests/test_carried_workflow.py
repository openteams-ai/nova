"""A record carries the workflow it was made with (issue #577, phase 1): a type that names another one later changes only the
records made from then on. Walked on an equipment loan (``tests/test_check_together.py``) that is lent by hand or by post."""
import copy
import json
import re

import pytest

from conftest import M, item_for
from nova import importer, schema, views
from nova import seed as seedmod
from nova.hub import Invalid
from test_check_together import FLOW, LOAN, in_force, item, task

STATES = ["asked", "lent", "posted", "back"]
# the type says when its records start one: only as they are asked for
BY_HAND = {**LOAN, "field": [*LOAN["field"][:2], {**LOAN["field"][2], "choices": STATES}],
           "lifecycle": {**LOAN["lifecycle"], "abandoned": {"asked": "back", "lent": "back", "posted": "back"}}}
BY_POST = {**BY_HAND, "workflow": "lend-by-post"}
UNSAID = {k: v for k, v in BY_HAND.items() if k != "workflow"}
UNSAID["lifecycle"] = {**BY_HAND["lifecycle"], "labels": {"posted": "In the post"}, "transition": [
    {"from": ["asked"], "to": "lent"}, {"from": ["lent"], "to": "back"}]}
HAND = "equipment-loan"
POST = "lend-by-post"
POSTED = {**copy.deepcopy(FLOW), "id": POST, "title": "Lend by post", "state": [
    FLOW["state"][0], {"id": "posted", "label": "In the post", "tone": "active", "work": [task("arrive", "Say it came back")]},
    FLOW["state"][2]], "edge": [{"id": "sent", "from": "asked", "to": "posted"}, {"id": "came", "from": "posted", "to": "back"}]}


@pytest.fixture
def lending(hub):
    """Loans lent by hand, with the workflow for the post in force beside it."""
    in_force(hub, ("type", UNSAID), ("workflow", FLOW), ("type", BY_HAND), ("workflow", POSTED))
    return hub


def lend(hub, what="ladder") -> str:
    return f"EquipmentLoan/{hub.create_record(M(hub, 'amara'), 'EquipmentLoan', {'item': what})['id']}"


def carried(hub, ref):
    """The workflow the record's row holds, which its own data says too."""
    row = hub.db.records.get(ref)
    assert row.get("workflow") == row["data"]["meta"].get("workflow")
    return row.get("workflow")


def followed(hub, ref):
    rt = hub.record_type("EquipmentLoan")
    return hub.type_for(rt, hub.records.read(*ref.split("/")))


def moves(hub, ref) -> set:
    return {(f, t["to"]) for t in followed(hub, ref).lifecycle["transition"] if t.get("edge") and not t.get("entry")
            for f in t["from"]}


def runs(hub, ref) -> list:
    return [(r["workflow_id"], r["status"]) for r in hub.db.runs.find({"record": ref}, sort="n")]


def do(hub, ref, step):
    """The work of the run under way on the record, taken and done."""
    who = M(hub, "amara")
    it = item_for(hub, hub.db.runs.find_one({"record": ref, "status": "running"}), step)
    hub.engine.claim(who, it)
    hub.engine.complete(who, it, {})


def end(hub, ref):
    """Its run stopped and the record left where it is, as when nothing of its workflow is under way."""
    for r in hub.db.runs.find({"record": ref, "status": "running"}):
        hub.engine.stop({"id": "hub", "kind": "automation", "name": "Nova"}, r["id"], "not now", None)


def as_before(hub, ref):
    """The record as a Nova that kept no workflow on it left it."""
    hub.db.records.update({"_id": ref}, {"$unset": {"workflow": "", "data.meta.workflow": ""}})
    assert carried(hub, ref) is None


def test_a_record_keeps_its_workflow_when_its_types_default_changes(lending):
    hub = lending
    old = lend(hub)
    assert carried(hub, old) == HAND and followed(hub, old) is hub.record_type("EquipmentLoan")
    versions, at = hub.record_version(old), hub.db.records.get(old)["updated_at"]
    in_force(hub, ("type", BY_POST))
    new = lend(hub, "drill")
    assert (carried(hub, old), carried(hub, new)) == (HAND, POST)
    assert runs(hub, old) == [(HAND, "running")] and runs(hub, new) == [(POST, "running")]   # no work of it stopped
    assert moves(hub, old) == {("asked", "lent"), ("lent", "back")} and moves(hub, new) == {("asked", "posted"), ("posted", "back")}
    assert (hub.record_version(old), hub.db.records.get(old)["updated_at"]) == (versions, at)
    do(hub, old, "lend")
    do(hub, new, "lend")
    status = [hub.records.read(*ref.split("/"))["status"] for ref in (old, new)]
    assert status == ["lent", "posted"]
    do(hub, old, "return")
    assert hub.records.read(*old.split("/"))["status"] == "back" and runs(hub, old) == [(HAND, "completed")]


def test_one_made_before_records_held_one_is_given_the_workflow_it_follows_and_no_version(lending):
    hub = lending
    ref = lend(hub)
    as_before(hub, ref)
    assert followed(hub, ref) is hub.record_type("EquipmentLoan")   # until it is given one: what its type names
    row, said = hub.db.records.get(ref), hub.record_history(M(hub, "amara"), ref)
    digest, last = hub._own_digest(row["data"]), hub.db.events.max("seq")
    assert hub.walk_unwalked() == {}   # as the hub opens: nothing is started that is under way
    now = hub.db.records.get(ref)
    assert carried(hub, ref) == HAND and now.pop("workflow") == now["data"]["meta"].pop("workflow")
    assert now == row and hub.db.events.max("seq") == last   # no version, no event, no other time it was changed
    assert hub._own_digest(hub.db.records.get(ref)["data"]) == digest and hub.record_history(M(hub, "amara"), ref) == said


@pytest.mark.parametrize("together", [False, True])
def test_one_that_holds_none_is_given_what_it_follows_before_its_type_names_another(lending, together):
    hub = lending
    ref = lend(hub)
    as_before(hub, ref)
    if together:   # the type with another version of a workflow, approved once
        tid = hub.propose_together(M(hub, "rana"), [item("type", BY_POST), item("workflow", {**POSTED, "title": "By parcel"})],
                                   "by post")["together"]
        hub.approve_together(M(hub, "amara"), tid)
    else:
        in_force(hub, ("type", BY_POST))
    assert carried(hub, ref) == HAND and runs(hub, ref) == [(HAND, "running")]
    assert carried(hub, lend(hub, "drill")) == POST


def test_a_type_that_names_none_any_more_leaves_its_records_theirs_and_gives_a_new_one_none(lending):
    hub = lending
    old = lend(hub)
    in_force(hub, ("type", UNSAID))
    new = lend(hub, "drill")
    assert (carried(hub, old), carried(hub, new)) == (HAND, None)
    assert runs(hub, old) == [(HAND, "running")] and runs(hub, new) == []
    do(hub, old, "lend")
    assert hub.records.read(*old.split("/"))["status"] == "lent"
    in_force(hub, ("type", BY_POST))   # and one that held none follows the first its type names, taken up where it is
    assert (carried(hub, old), carried(hub, new)) == (HAND, POST) and runs(hub, new) == [(POST, "running")]


def test_a_new_version_of_its_workflow_is_the_records_too(lending):
    hub = lending
    under_way, idle = lend(hub), lend(hub, "drill")
    end(hub, idle)
    in_force(hub, ("type", BY_POST))
    in_force(hub, ("workflow", {**POSTED, "id": HAND, "title": "Lend equipment"}))   # which now goes by post as well
    assert moves(hub, idle) == {("asked", "posted"), ("posted", "back")}   # the version in force
    assert moves(hub, under_way) == {("asked", "lent"), ("lent", "back")}   # its run finishes on the version it began on


def test_it_starts_again_as_the_type_said_when_it_named_that_workflow(lending):
    hub = lending
    ref = lend(hub)
    in_force(hub, ("type", BY_POST))   # which says no `when`: a loan by post is started wherever it is
    rec = hub.records.read(*ref.split("/"))
    assert schema.starts_workflow(followed(hub, ref), rec) == HAND
    assert schema.starts_workflow(followed(hub, ref), {**rec, "status": "lent"}) is None
    end(hub, ref)
    in_force(hub, ("workflow", {**FLOW, "title": "Lend across the desk"}))   # a version that never walked it: taken up by its own
    assert runs(hub, ref) == [(HAND, "cancelled"), (HAND, "running")]


def test_a_board_and_a_lists_picker_have_the_states_of_the_workflows_the_records_carry(lending):
    hub = lending
    amara, rt = M(hub, "amara"), hub.record_type("EquipmentLoan")
    hub.may_read = lambda who, t, real=hub.may_read: t == "EquipmentLoan" or real(who, t)   # its group is not what is asked here
    assert views.list_states(hub, rt, amara) == ["asked", "lent", "back"]
    old = lend(hub)
    in_force(hub, ("type", BY_POST))
    rt, new = hub.record_type("EquipmentLoan"), lend(hub, "drill")
    cards = [hub.records.read(*ref.split("/")) for ref in (old, new)]
    assert views.list_states(hub, rt, amara) == STATES
    assert views.card_states(hub, rt, cards) == STATES
    assert views.card_states(hub, rt, cards[1:]) == ["asked", "posted", "back"]
    assert hub.own_workflows(rt) == {HAND, POST}


def test_a_workflow_a_record_carries_is_not_retired_and_one_taken_away_is_followed_to_the_end_of_its_run(lending):
    hub = lending
    under_way, idle, written = lend(hub), lend(hub, "drill"), lend(hub, "saw")
    end(hub, idle)
    end(hub, written)
    in_force(hub, ("type", BY_POST))
    with pytest.raises(Invalid) as no:
        hub.retire(M(hub, "amara"), "workflow", HAND, "by post from now on")
    assert "3 records follow it" in str(no.value)
    hub._retire_now(M(hub, "amara"), "workflow", HAND, "the module has it no more", by_module=True)   # a module's own change does
    assert followed(hub, under_way).workflow["id"] == HAND and followed(hub, idle) is hub.record_type("EquipmentLoan")
    hub.update_record(M(hub, "amara"), written, {"due": "2026-10-01"})   # given its type's when it is next written
    assert (carried(hub, written), carried(hub, idle)) == (POST, HAND) and runs(hub, written)[-1] == (POST, "running")
    hub.walk_unwalked()   # and the others when the hub opens
    assert (carried(hub, under_way), carried(hub, idle)) == (HAND, POST)
    assert runs(hub, idle) == [(HAND, "cancelled"), (POST, "running")]


def test_the_workflow_its_type_names_now_is_not_started_on_a_record_that_follows_another(lending):
    hub = lending
    ref = lend(hub)
    in_force(hub, ("type", BY_POST))
    wf = hub.workflow(POST)[0]
    assert hub.engine.start_over_refusal(wf, ref) == ("this equipment loan follows Lend equipment, the workflow it was made with: "
                                                      "Lend by post is not started on it")
    assert hub.engine.start_over_refusal(wf, lend(hub, "drill")) is None


def test_a_record_changed_to_another_kind_that_names_the_same_workflow_keeps_the_one_it_carries(hub):
    kinds = [{"id": k, "label": label, "plural": f"{label}s", "extends": "EquipmentLoan"}
             for k, label in (("ToolLoan", "Tool loan"), ("BookLoan", "Book loan"))]
    in_force(hub, ("type", {**UNSAID, "abstract": True}), ("workflow", FLOW), ("workflow", POSTED),
             ("type", {**BY_HAND, "abstract": True}), *(("type", k) for k in kinds))
    amara = M(hub, "amara")
    old = hub.create_record(amara, "ToolLoan", {"item": "ladder"})["id"]
    in_force(hub, ("type", {**BY_POST, "abstract": True}))
    new = hub.create_record(amara, "ToolLoan", {"item": "drill"})["id"]
    for rid in (old, new):
        end(hub, f"ToolLoan/{rid}")
        hub.change_kind(amara, f"ToolLoan/{rid}", "BookLoan", {})
    assert (carried(hub, f"BookLoan/{old}"), carried(hub, f"BookLoan/{new}")) == (HAND, POST)
    in_force(hub, ("type", {**kinds[0], "workflow": HAND}))   # a kind that names one of its own: a record of it follows that
    end(hub, f"BookLoan/{new}")
    hub.change_kind(amara, f"BookLoan/{new}", "ToolLoan", {})
    assert carried(hub, f"ToolLoan/{new}") == HAND


def test_an_import_gives_a_new_record_its_types_and_leaves_one_it_changes_its_own(lending):
    hub = lending
    amara, old = M(hub, "amara"), lend(hub)
    in_force(hub, ("type", {**BY_POST, "unique": ["item"]}))
    spec = {"type": "EquipmentLoan", "format": "csv", "match": ["item"], "on_match": "update",
            "columns": {"item": "Item", "due": "Due"}}
    got = importer.run(hub, amara, json.dumps(spec), b"Item,Due\nladder,2026-10-01\ndrill,2026-10-02\n")
    assert got["updated"] == [old] and len(got["created"]) == 1 and not got["problems"]
    assert (carried(hub, old), carried(hub, got["created"][0])) == (HAND, POST)


def test_an_export_of_the_organization_carries_it(lending, tmp_path):
    hub = lending
    ref = lend(hub)
    seedmod._write(hub.db, tmp_path / "seed", False)
    text = "\n".join(p.read_text() for p in (tmp_path / "seed").rglob("records*.jsonl"))
    (row,) = [r for r in map(json.loads, filter(None, text.splitlines())) if r["_id"] == ref]
    assert row["workflow"] == row["data"]["meta"]["workflow"] == HAND


def test_whoever_approves_reads_that_only_new_records_follow_the_other_workflow(lending):
    hub = lending
    lend(hub)
    old, new = hub.record_type("EquipmentLoan"), hub.draft_type(json.dumps(BY_POST))
    assert hub._workflow_impact(old, new) == [
        "New equipment loans follow the lend-by-post workflow instead of the equipment-loan workflow. The one equipment loan there "
        "is keeps equipment-loan, and any open work goes on."]
    lend(hub, "drill")
    (said,) = hub._workflow_impact(old, hub.draft_type(json.dumps(UNSAID)))
    assert re.fullmatch(r"New equipment loans follow no workflow instead .* The 2 equipment loans there are keep equipment-loan, .*", said)
    in_force(hub, ("type", BY_POST))
    assert hub._unnamed_by_type(hub.workflow(HAND)[0]) == [
        "2 equipment loans made with it follow it; new ones follow the lend-by-post workflow."]
