"""Two things a workflow says for a type that lists no state (#768): a state that is a step inside another (``within``), whose
records say the outer one, and an edge only an automation takes (``by_automation``). In the neutral boatyard (``tasks_yard``)."""
import json

import pytest

from conftest import M
from nova.hub import Denied, Invalid
from nova.workflows import DefinitionError
from tasks_yard import a_yard, go, reviewed, status, stored, task
from test_module_added_pages import _get
from test_moves_by_hand import put_in

NOVA = {"id": "hub", "kind": "automation", "name": "Nova"}
FLOW = {"id": "yard-check", "title": "Do and check", "record": "Task", "summary": "A job done, checked, then filed by Nova.",
        "start": {"to": "open"},
        "state": [{"id": "open", "label": "Open",
                   "work": [{"id": "do", "title": "Do it", "kind": "task", "assign_to": "{{record.meta.assignee}}", "gates": [{"gate": "a-person"}]}]},
                  {"id": "checking", "label": "Checking", "within": "open",
                   "work": [{"id": "look", "title": "Look at it", "kind": "task", "assign_to": "{{record.meta.assignee}}",
                             "gates": [{"gate": "a-person"}]}]},
                  {"id": "done", "label": "Done", "terminal": True},
                  {"id": "filed", "label": "Filed", "terminal": True}],
        "edge": [{"id": "did", "label": "Done it", "from": "open", "to": "checking"},
                 {"id": "fine", "label": "Fine", "from": "checking", "to": "done"},
                 {"id": "file", "label": "File it away", "from": "done", "to": "filed", "by_automation": True,
                  "when": "record.milestone != true", "gates": [{"gate": "field-value", "field": "due", "is": "filled"}]}]}


@pytest.fixture
def yard(tmp_path_factory, monkeypatch):
    hub = a_yard(tmp_path_factory, monkeypatch, key="tasks-steps")
    put_in(hub, FLOW)
    return hub, reviewed(hub, "Sales", workflow="yard-check")


def done_task(hub, sales, **says) -> str:
    ref = task(hub, sales, "A skiff", **says)
    go(hub, "bo", ref, "did", "fine")
    assert status(hub, ref) == "done"
    return ref


def file_by_nova(hub, ref) -> None:
    hub.update_record(NOVA, ref, {**stored(hub, ref), "status": "filed"})


def test_a_record_at_a_step_inside_a_state_says_that_state(yard):
    hub, sales = yard
    ref = task(hub, sales, "A skiff")
    go(hub, "bo", ref, "did")
    (run,) = hub.db.runs.find({"record": ref, "status": "running"})
    assert run["at"] == "checking" and status(hub, ref) == "open"
    rec = stored(hub, ref)
    rt = hub.type_for(hub.record_type("Task"), rec)
    assert "checking" not in rt.states() and rt.state_of(rec) == "open"
    assert "Checking" in _get(hub, "bo", f"/records/{ref}")
    go(hub, "bo", ref, "fine")
    assert status(hub, ref) == "done"


def test_nobody_takes_nova_s_own_edge_by_hand(yard):
    hub, sales = yard
    ref = done_task(hub, sales, due="2026-12-20")
    for who in ("bo", "una", "yard-agent"):
        with pytest.raises((Denied, Invalid)) as no:
            hub.move_record(M(hub, who), ref, "filed")
        assert "Nova makes this move" in str(no.value) or who == "yard-agent"   # (who reads no task at all here)
        with pytest.raises((Denied, Invalid)):
            hub.update_record(M(hub, who), ref, {**stored(hub, ref), "status": "filed"})
    assert status(hub, ref) == "done"
    file_by_nova(hub, ref)
    assert status(hub, ref) == "filed"


@pytest.mark.parametrize("says", [{}, {"due": "2026-12-20", "milestone": True}], ids=["its-gate", "its-condition"])
def test_nova_s_own_edge_asks_its_gates_and_its_condition(yard, says):
    hub, sales = yard
    ref = done_task(hub, sales, **says)
    with pytest.raises((Denied, Invalid)):
        file_by_nova(hub, ref)
    assert status(hub, ref) == "done"


@pytest.mark.parametrize("change, said", [
    (lambda s: s[1].update(within="nowhere"), "within names another state"),
    (lambda s: s[2].update(within="checking"), "within names another state"),
    (lambda s: s[1].update(locked=True), "says locked for it"),
], ids=["no-such-state", "two-deep", "a-mark-on-a-step"])
def test_what_a_step_inside_a_state_may_not_say(yard, change, said):
    hub, _ = yard
    doc = json.loads(json.dumps(FLOW))
    change(doc["state"])
    with pytest.raises(DefinitionError) as wrong:
        hub.check_workflow(json.dumps(doc))
    assert any(said in p for p in wrong.value.problems), wrong.value.problems
