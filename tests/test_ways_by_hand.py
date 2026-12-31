"""Ways out said ``by_hand``: the one a state's only task takes, those a run only waits for, and asking what a gate says has to be
filled (#768)."""
import pytest

from conftest import M, tree_org
from specs import WORKFLOWS, approve, draft, follows, space
from test_check_together import in_force
from test_module_workflows import open_run

DEAL = {"id": "Deal", "extends": "Page", "scheme": "documents", "owner": ["Space"], "key": "DEAL", "label": "Deal", "plural": "Deals",
        "field": [{"name": "customer", "type": "string", "required": True}, {"name": "why", "type": "string"}]}
FILLED = {"gate": "field-value", "field": "why", "is": "filled"}
FLOW = {"id": "quote-flow", "title": "Quote", "record": "Deal", "summary": "A quote, sent and held until it is taken up again.",
        "start": {"to": "draft"},
        "state": [{"id": "draft", "label": "Draft", "tone": "active", "work": [
                      {"id": "write", "title": "Write it", "kind": "task", "default_to": ["mover"], "moves": ["sent"], "gates": [{"gate": "a-person"}]}]},
                  {"id": "sent", "label": "Sent", "tone": "done", "terminal": True, "work": [
                      {"id": "held", "title": "Held", "kind": "wait", "until": "record.status != 'sent'"}]},
                  {"id": "dropped", "label": "Dropped", "tone": "waiting", "terminal": True}],
        "edge": [{"id": "send", "from": "draft", "to": "sent", "label": "Send", "by_hand": True},
                 {"id": "drop", "from": "draft", "to": "dropped", "label": "Drop it", "by_hand": True, "gates": [FILLED]},
                 {"id": "again", "from": "sent", "to": "draft", "label": "Take it up again", "by_hand": True, "gates": [FILLED],
                  "when": "record.status == 'draft'"}]}


@pytest.fixture
def quote(hub):
    tree_org(hub)
    in_force(hub, ("type", DEAL), ("workflow", FLOW))
    where = space(hub, "Yard", workflow_specification=approve(hub, draft(hub, WORKFLOWS, workflows=follows(Deal="quote-flow"))))
    made = hub.create_record(M(hub, "rana"), "Deal", {"title": "Sarah Martin", "customer": "Sarah Martin",
                                                      "owned_by": {"reference": where}})
    return hub, f"Deal/{made['id']}"


def rec(hub, ref: str) -> dict:
    return hub.records.read(*ref.split("/", 1))


def row(hub, ref: str, to: str) -> dict:
    rt = hub.type_for(hub.record_type("Deal"), rec(hub, ref))
    return next(t for t in rt.lifecycle["transition"] if t["to"] == to and rec(hub, ref)["status"] in t["from"])


def test_the_tasks_own_way_said_by_hand_does_the_task(quote):
    hub, ref = quote
    run = open_run(hub, "quote-flow", ref)["id"]
    hub.update_record(M(hub, "rana"), ref, {"status": "sent"})
    hub.engine.tick()
    assert rec(hub, ref)["status"] == "sent"
    assert not [i for i in hub.db.work_items.find({"run_id": run, "step_id": "write"}) if i["status"] in ("open", "claimed")]


def test_the_way_out_of_a_wait_said_by_hand_is_offered_and_the_run_takes_it(quote):
    hub, ref = quote
    hub.update_record(M(hub, "rana"), ref, {"status": "sent"})
    back = row(hub, ref, "draft")
    assert (back["by"], back["asks"], back["requires"]) == ("anyone", ["why"], ["why"])
    with pytest.raises(Exception):
        hub.update_record(M(hub, "rana"), ref, {"status": "draft"})
    assert rec(hub, ref)["status"] == "sent"
    run = open_run(hub, "quote-flow", ref)["id"]
    hub.update_record(M(hub, "rana"), ref, {"status": "draft", "why": "The price changed."})
    hub.engine.tick()
    assert rec(hub, ref)["status"] == "draft" and hub.engine.run(run)["status"] == "completed"


def test_a_way_by_hand_requires_what_its_gate_says_is_filled(quote):
    hub, ref = quote
    assert row(hub, ref, "dropped")["requires"] == ["why"]
    with pytest.raises(Exception):
        hub.update_record(M(hub, "rana"), ref, {"status": "dropped"})
    assert rec(hub, ref)["status"] == "draft"
    hub.update_record(M(hub, "rana"), ref, {"status": "dropped", "why": "Not wanted."})
    assert rec(hub, ref)["status"] == "dropped"
