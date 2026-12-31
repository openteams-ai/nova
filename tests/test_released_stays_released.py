"""What a controlled record asks of its moves, said by a workflow alone (modules/sbir/REBUILD.md, G13): a final state keeps what was released
released, only the moves the workflow has are there, and a way out whose field is required is not taken without it. In the neutral boatyard."""
import json

import pytest

from conftest import M
from nova.hub import Denied, Invalid
from tasks_yard import a_yard, go, reviewed, status, stored, task, work
from test_moves_by_hand import put_in

FLOW = {"id": "yard-release", "title": "Release a sheet", "record": "Task", "summary": "A sheet is released, or withdrawn with a reason.",
        "start": {"to": "open"},
        "state": [{"id": "open", "label": "Open",
                   "work": [{"id": "do", "title": "Release it", "kind": "task", "assign_to": "{{record.meta.assignee}}", "gates": [{"gate": "a-person"}],
                             "fields": [{"name": "reason", "label": "Why it is withdrawn", "type": "text", "required": True, "outcomes": ["withdraw"]}]}]},
                  {"id": "done", "label": "Released", "final": True},
                  {"id": "filed", "label": "Withdrawn", "final": True}],
        "edge": [{"id": "did", "label": "Release", "from": "open", "to": "done"},
                 {"id": "withdraw", "label": "Withdraw it", "from": "open", "to": "filed"}]}


@pytest.fixture
def yard(tmp_path_factory, monkeypatch):
    hub = a_yard(tmp_path_factory, monkeypatch, key="tasks-release")
    put_in(hub, FLOW)
    return hub, reviewed(hub, "Sales", workflow="yard-release")


def test_what_is_released_stays_released_and_a_withdrawal_says_why(yard):
    hub, sales = yard
    ref = task(hub, sales, "A sheet")
    with pytest.raises(Invalid):
        hub.engine.complete(M(hub, "bo"), work(hub, ref)["id"], {"outcome": "withdraw"})
    assert status(hub, ref) == "open"
    hub.engine.complete(M(hub, "bo"), work(hub, ref)["id"], {"outcome": "withdraw", "reason": "The sheet is of the wrong boat"})
    assert status(hub, ref) == "filed"
    ref = task(hub, sales, "Another sheet")
    go(hub, "bo", ref, "did")
    assert status(hub, ref) == "done"
    for to in ("open", "filed"):
        with pytest.raises((Denied, Invalid)):
            hub.move_record(M(hub, "bo"), ref, to, comment="Think again")
        with pytest.raises((Denied, Invalid)):
            hub.update_record(M(hub, "bo"), ref, {**stored(hub, ref), "status": to})
    assert status(hub, ref) == "done"
