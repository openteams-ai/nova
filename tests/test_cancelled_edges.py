"""A workflow's edge with ``on`` cancelled says where Nova leaves a record whose work is cancelled (#768)."""
import copy

import pytest

from conftest import M
from nova.states import compile_states
from test_views_of_workflow_states import SALES, deal, shop  # noqa: F401 - shop is a fixture
from test_check_together import FLOW, LOAN, in_force
from test_module_workflows import open_run

BACK = {"id": "drop-back", "from": "qualified", "to": "lead", "on": "cancelled"}


def with_edges(flow: dict, *edges: dict) -> dict:
    doc = copy.deepcopy(flow)
    doc["edge"] += edges
    return doc


def cancelled(hub, ref: str) -> str:
    """Its work cancelled: the state the record is left in."""
    rec = hub.records.read(*ref.split("/", 1))
    hub.engine.cancel(M(hub, "rana"), open_run(hub, rec["meta"]["workflow"], ref)["id"], "no longer wanted")
    return hub.records.read(*ref.split("/", 1))["status"]


def test_cancelled_work_takes_the_edge_and_a_state_without_one_keeps_its_record(shop):
    hub, spaces = shop
    in_force(hub, ("workflow", with_edges(SALES, BACK)))
    one, other = (deal(hub, spaces["Yard"], who, "qualified") for who in ("Sarah Martin", "Tom Roy"))
    with pytest.raises(Exception):
        hub.update_record(M(hub, "rana"), one, {"status": "lead"})   # Nova's way, nobody's
    assert cancelled(hub, one) == "lead"
    further = deal(hub, spaces["Yard"], "Anne Roy", "qualified", "proposal")
    assert cancelled(hub, further) == "proposal"


def test_the_workflows_edge_counts_where_the_type_says_abandoned_too(hub):
    in_force(hub, ("type", LOAN), ("workflow", with_edges(FLOW, {"id": "again", "from": "lent", "to": "asked", "on": "cancelled"})))
    lc = hub.record_type("EquipmentLoan").lifecycle
    assert lc["abandoned"] == {"asked": "back", "lent": "asked"}
    assert [t["to"] for t in lc["transition"] if t.get("abandon") and "lent" in t["from"]] == ["asked"]


@pytest.mark.parametrize("edges,why", [
    ([{**BACK, "on": "lost"}], "on is what makes Nova take it"),
    ([{**BACK, "gates": [{"gate": "a-person"}]}], "takes no gates"),
    ([{**BACK, "when": "record.value > 1"}], "takes no when"),
    ([{**BACK, "by_automation": True}], "says no by_automation"),
    ([{**BACK, "to": "qualified"}], "needs no edge"),
    ([BACK, {**BACK, "id": "too", "to": "proposal"}], "one edge at most"),
])
def test_what_such_an_edge_cannot_say(edges, why):
    problems: list = []
    compile_states(with_edges(SALES, *edges), problems)
    assert any(why in str(p) for p in problems), problems
