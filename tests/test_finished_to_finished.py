"""A way from one finished state to another (#768): only one that says ``by_hand``, taken as any way by hand, with no reason asked."""
import json

import pytest

from conftest import M
from nova.hub import Denied, Invalid
from specs import WORKFLOWS, approve, draft, follows, lending, space
from test_check_together import in_force
from test_workflow_of_every_type import HEADING

SHUT = {"id": "shut-away", "title": "Shut away", "record": "Record", "start": {"to": "active"},
        "state": [{"id": "active", "label": "Active"},
                  {"id": "released", "label": "Released", "locked": True, "terminal": True},
                  {"id": "archived", "label": "Archived", "locked": True, "terminal": True}],
        "edge": [{"id": "release", "label": "Release", "from": "active", "to": "released"},
                 {"id": "archive", "label": "Archive", "from": "released", "to": "archived", "by_hand": True},
                 {"id": "bring-back", "label": "Bring back", "from": "archived", "to": "released", "by_hand": True}]}


def test_it_moves_with_no_reason_and_stays_locked_in_both(hub):
    lending(hub)
    in_force(hub, ("type", HEADING), ("workflow", SHUT))
    at = space(hub, "Two", workflow_specification=approve(hub, draft(hub, WORKFLOWS, workflows=follows(Heading="shut-away"))))
    liam = M(hub, "liam")
    made = hub.create_record(liam, "Heading", {"words": "Kept", "owned_by": {"reference": at}})
    ref = f"Heading/{made['id']}"
    hub.move_record(liam, ref, "released")
    runs = len(hub.engine.runs(record=ref, limit=50, work=True))
    for to in ("archived", "released", "archived"):
        rec = hub.move_record(liam, ref, to)
        assert rec["status"] == to and rec["words"] == "Kept"
        with pytest.raises((Denied, Invalid)):
            hub.update_record(liam, ref, {"words": "Changed"})
    assert len(hub.engine.runs(record=ref, limit=50, work=True)) == runs
    told = [e["data"] for e in hub.db.events.find({"subject": ref, "action": "record.transitioned"})]
    assert not any("pulled_back" in x for x in told)
    nobody = next((m for m in hub.members("person") if not hub.listed(m, "move", rec)), None)
    if nobody is not None:
        with pytest.raises(Denied):
            hub.move_record(nobody, ref, "released")


@pytest.mark.parametrize("edge, said", [
    ({}, 'says "by_hand": true'),
    ({"by_hand": True, "do": [{"action": "record.update", "with": {}}]}, "runs no automations"),
])
def test_one_that_does_not_say_so_or_would_run_something_is_refused(hub, edge, said):
    lending(hub)
    archive = {k: v for k, v in SHUT["edge"][1].items() if k != "by_hand"}
    wf = {**SHUT, "edge": [SHUT["edge"][0], {**archive, **edge}, SHUT["edge"][2]]}
    with pytest.raises(Invalid) as no:
        hub.propose_workflow(M(hub, "rana"), json.dumps(wf))
    assert any(said in p for p in no.value.problems), no.value.problems
