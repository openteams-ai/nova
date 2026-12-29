"""A block that takes the record by what it must have (``nova/protocols.py``, #597), in an organization: used by workflows about
unrelated types, refused for one that lacks a field, and no way to learn of a field somebody may not read."""
import json

import pytest
from conftest import M, set_access
from test_core_is_neutral import yard  # noqa: F401 - the boatyard, built once

from test_own_action_withheld import SECRET, a_visit

from nova.hub import Invalid
from nova.visibility import Viewer

CODE = """class Record(Protocol):
    what: str
    asked: date | None

def run(record: Record, input):
    return {"message": f"{record.what} by {record.asked}", "given": str(record)}
"""
OUT = [{"name": "message", "type": "string"}, {"name": "given", "type": "string"}]
ERRAND = {"id": "Errand", "label": "Errand", "scheme": "berths", "title": "what", "field": [
    {"name": "what", "type": "string", "required": True}, {"name": "asked", "type": "date"}, {"name": "note", "type": "string"}]}


def block(code=CODE, bid="due-line", **more):
    return json.dumps({"id": bid, "title": "Due line", "runtime": "python", "code": code, "output": OUT, **more})


def flow(record, wid=None, block="due-line"):
    return json.dumps({"id": wid or f"say-{record.lower()}", "title": f"Say {record}", "record": record,
                       "start": {"label": "Go", "do": [{"id": "say", "block": block}]}})


@pytest.fixture
def boat(yard):  # noqa: F811
    h = yard[0]
    h.approve(M(h, "finn"), "type", "Errand", h.propose("type", M(h, "una"), json.dumps(ERRAND), "new")["version"])
    return h


def put_block(hub, source, author="una", approver="finn"):
    out = hub.propose_block(M(hub, author), source, "x")
    return hub.approve_block(M(hub, approver), out["block_id"], out["version"])


def put_flow(hub, source, author="una", approver="finn"):
    out = hub.propose_workflow(M(hub, author), source, "x")
    hub.approve_workflow(M(hub, approver), out["workflow_id"], out["version"])
    set_access(hub, out["workflow_id"], start=["yard-lead"], by=author, approved_by=approver)


def problems(call):
    with pytest.raises(Invalid) as e:
        call()
    return e.value.problems


def test_one_block_serves_two_types_with_nothing_in_common_and_is_given_only_what_it_names(boat):
    put_block(boat, block())
    holder = boat.db.records.find_one({"type": "Holder"})["_id"]
    made = {"Job": {"what": "Sand the hull", "asked": "2026-03-04", "stage": "done", "holder": {"reference": holder}},
            "Errand": {"what": "Post the bill", "note": "zebrafinch"}}
    for tid, said in (("Job", "Sand the hull by 2026-03-04"), ("Errand", "Post the bill by None")):
        put_flow(boat, flow(tid))
        rec = boat.records.create(tid, made[tid])
        run = boat.engine.start(M(boat, "una"), f"say-{tid.lower()}", record=f"{tid}/{rec['id']}")
        boat.engine.run_jobs()
        run = boat.engine.run(run["id"])
        assert run["ctx"]["say"]["message"] == said, run["steps"]
        assert run["ctx"]["say"]["given"].startswith("namespace(what=")
        assert run["ctx"]["say"]["given"].count("=") == 2
        told = json.dumps(boat.db.events.find({"run_id": run["id"]}), default=str)
        assert "zebrafinch" not in told


def test_a_type_that_lacks_a_field_is_refused_and_the_field_is_named(boat):
    put_block(boat, block())
    assert problems(lambda: boat.propose_workflow(M(boat, "una"), flow("Survey"))) == [
        "step say: the block 'due-line': a survey has no field 'what' that you may read",
        "step say: the block 'due-line': a survey has no field 'asked' that you may read"]
    nothing = json.loads(flow("Survey"))
    del nothing["record"]
    assert "step say: the block 'due-line' takes a record, and this workflow is about none" in \
        problems(lambda: boat.propose_workflow(M(boat, "una"), json.dumps(nothing)))


def test_a_type_change_that_would_break_a_block_in_use_is_refused_and_names_the_block(boat):
    put_block(boat, block())
    put_flow(boat, flow("Errand"))
    broken = json.loads(json.dumps(ERRAND))
    broken["field"][1]["type"] = "string"
    version = boat.propose("type", M(boat, "una"), json.dumps(broken), "x")["version"]
    assert problems(lambda: boat.approve(M(boat, "finn"), "type", "Errand", version)) == [
        "Say Errand: step say: the block 'due-line': 'asked' is a short text on an errand, and the block takes a date"]


def test_a_type_under_the_workflows_own_is_held_to_it_too(boat):
    """A workflow about a type runs on the records of every type under it, one made later included."""
    base = {**ERRAND, "id": "Chore", "label": "Chore", "abstract": True, "field": ERRAND["field"][:1]}
    boat.approve(M(boat, "finn"), "type", "Chore", boat.propose("type", M(boat, "una"), json.dumps(base), "x")["version"])
    under = lambda tid, *fields: json.dumps({"id": tid, "label": tid, "extends": "Chore", "field": list(fields)})  # noqa: E731
    put = lambda tid, *fields: boat.approve(M(boat, "finn"), "type", tid, boat.propose(  # noqa: E731
        "type", M(boat, "una"), under(tid, *fields), "x")["version"])
    put("Sweep", {"name": "asked", "type": "date"})
    put_block(boat, block())
    put_flow(boat, flow("Chore"))
    assert problems(lambda: put("Mop")) == ["Say Chore: step say: the block 'due-line': a mop has no field 'asked'"]
    put("Mop", {"name": "asked", "type": "date"})


def test_a_version_of_a_block_that_asks_for_more_than_a_workflow_in_force_can_give_is_not_approved(boat):
    put_block(boat, block())
    put_flow(boat, flow("Errand"))
    more = block(CODE.replace("    asked: date | None\n", "    asked: date | None\n    cost: Decimal\n"))
    assert problems(lambda: put_block(boat, more)) == [
        "Say Errand: step say: the block 'due-line': an errand has no field 'cost' that you may read"]
    assert boat.block("due-line")[1]["version"] == 1


def test_a_workflow_in_force_whose_type_no_longer_fits_stops_in_words_and_quotes_nothing(boat):
    put_block(boat, block(CODE.replace("what: str", "what: str\n    note: str | None")))
    put_flow(boat, flow("Errand"))
    rec = boat.records.create("Errand", {"note": "zebrafinch"})   # as one filed before the field was required
    run = boat.engine.start(M(boat, "una"), "say-errand", record=f"Errand/{rec['id']}")
    boat.engine.run_jobs()
    st = boat.engine.run(run["id"])["steps"]["say"]
    assert st["state"] == "failed" and st["error"] == \
        "the block 'due-line': it can't be used on this record: 'what' is empty, and the block says it never is"


# ------------------------------------------------------------------------------------------------ who may read what
def test_who_can_not_read_the_record_is_not_told_what_the_block_made_of_it(boat):
    put_block(boat, block())
    put_flow(boat, flow("Errand"))
    rec = boat.records.create("Errand", {"what": "Post the zebrafinch"})
    run = boat.engine.start(M(boat, "una"), "say-errand", record=f"Errand/{rec['id']}")
    boat.engine.run_jobs()
    run, wf = boat.engine.run(run["id"]), boat.workflow("say-errand")[0]
    assert "zebrafinch" in run["ctx"]["say"]["message"]
    outside = M(boat, "dock-portal")   # it reads the jobs, and nothing in the berths' scheme
    assert not boat.may_read(outside, "Errand")
    assert Viewer(boat, outside).step_output(wf, run, "say") is None
    assert "zebrafinch" in Viewer(boat, M(boat, "bo")).step_output(wf, run, "say")["message"]


# (the workshop: a visit's reason is in a scheme of its own, which jo, at the front desk, and rana, a policy owner, do not read)
KEPT = "reason_text"


def asks(name):
    return block(f"class Visit(Protocol):\n    {name}: str | None\n\ndef run(visit: Visit, input):\n    return {{}}\n")


def of_visit(hub, name, who):
    """What ``who`` is told of a workflow whose block asks a visit for the field ``name``."""
    put_block(hub, asks(name), "jo", "amara")
    return problems(lambda: hub.propose_workflow(M(hub, who), flow("Visit")))


def test_a_refusal_does_not_tell_that_a_hidden_field_exists(hub):
    for who in ("jo", "rana"):
        told = of_visit(hub, KEPT, who)
        assert told == [p.replace("reason_txet", KEPT) for p in of_visit(hub, "reason_txet", who)], who
        assert told == [f"step say: the block 'due-line': a visit has no field '{KEPT}' that you may read"]


def test_a_field_kept_from_some_of_the_records_readers_never_goes_into_code(hub):
    assert of_visit(hub, KEPT, "amara") == [   # who may read it is told why
        f"step say: the block 'due-line': a visit keeps '{KEPT}' in scheme workshop-service, and what the block answers is read in "
        "scheme workshop-visits: a value kept in scheme workshop-service goes only to workshop-service"]


def test_a_type_that_comes_to_keep_a_field_apart_no_longer_gives_it_to_a_block(boat):
    """The rule holds when the block runs too, whatever was approved before."""
    put_block(boat, block())
    b, rt = boat.block("due-line")[0], boat.record_type("Errand")
    assert boat.block_lacks(b, rt) == []
    rt.field("asked")["data_class"] = "yardwork"
    assert boat.block_lacks(b, rt) == ["an errand keeps 'asked' in scheme yardwork, and what the block answers is read in scheme berths: "
                                       "a value kept in scheme yardwork goes only to yardwork"]
    rec = boat.records.create("Errand", {"what": "Post the bill", "asked": "2026-03-04"})
    with pytest.raises(ValueError, match="keeps 'asked' in scheme yardwork"):
        boat.engine._block_record({"record": f"Errand/{rec['id']}"}, b)


def asked_of_a_person(context):
    """A workflow about a visit with a prompt block for a person or an agent, whose step reads ``context``."""
    return json.dumps({
        "id": "say-visit", "title": "Say Visit", "record": "Visit", "trigger": {}, "start": {"to": "asking"},
        "state": [{"id": "asking", "label": "Asking", "work": [
            {"id": "say", "title": "Say why", "kind": "task", "block": "due-line", "context": context}]},
            {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "ok", "from": "asking", "to": "done", "label": "Go on"}]})


def test_a_prompt_is_given_a_hidden_field_only_where_the_step_says_it_reads_it(hub):
    put_block(hub, json.dumps({"id": "due-line", "title": "Due line", "runtime": "prompt", "prompt": "Say it again: {{record.reason_text}}",
                               "record": [{"name": KEPT, "type": "string"}], "output": OUT[:1]}), "jo", "amara")
    assert problems(lambda: hub.propose_workflow(M(hub, "liam"), asked_of_a_person([]))) == [
        "step say: the block 'due-line' takes fields of a visit kept in scheme workshop-service; add 'record:workshop-service' to the "
        "step's context, so the rules about who may read them apply"]
    whole = asked_of_a_person(["record:workshop-service"])
    told = [f"step say: the block 'due-line': a visit has no field '{KEPT}' that you may read"]
    assert problems(lambda: hub.propose_workflow(M(hub, "jo"), whole)) == told
    version = hub.propose_workflow(M(hub, "liam"), whole, "x")["version"]
    assert problems(lambda: hub.approve_workflow(M(hub, "rana"), "say-visit", version)) == told      # who approves must read it
    hub.approve_workflow(M(hub, "amara"), "say-visit", version)
    set_access(hub, "say-visit", start=["workshop-technician"], exits={"ok": ["workshop-technician"]})
    run = hub.engine.start(M(hub, "liam"), "say-visit", record=a_visit(hub))
    item = hub.db.items.find_one({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}})
    given = hub.engine.context(M(hub, "liam"), item["id"])
    assert given["context"][f"block-record.{KEPT}"] == f"{SECRET} cough"
    said = given["step"]["instructions"]
    assert SECRET not in said and f"see block-record.{KEPT}" in said
