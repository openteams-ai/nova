"""A record sent back by an automation that failed (``on_fail`` naming the state it was moving from) is walked on from
that state by the next pass of its workflow, with the work of that state, and not from where the workflow starts."""

import pytest

from conftest import M, give_workflow_to, item_for
from nova.hub import member_ref
from test_not_by_earlier_passes import MEMO, MEMO_FLOW, WRITERS, _barred

APPROVED = '[[edge]]\nid = "approved"\nfrom = "review"\nto = "done"\n'
PUBLISH = ('[[edge.do]]\nid = "publish"\ntitle = "Publish it"\naction = "record.update"\non_fail = "review"\n'
           '[edge.do.params]\nref = "Memo/not-there"\nset = { body = "published" }\n')


@pytest.fixture
def memos(hub, monkeypatch):
    monkeypatch.setattr("nova.hub.leads_back", lambda shape: [])   # in force since before a way out had to change the state: it runs on
    rana, amara = M(hub, "rana"), M(hub, "amara")
    for who in WRITERS:
        hub.add_member(rana, {"id": who, "name": who.title(), "roles": []})
        hub.authz.write([("group:workshop-technician", "member", member_ref(who))])
    flow = MEMO_FLOW.replace(APPROVED, APPROVED + PUBLISH)
    assert flow != MEMO_FLOW
    walked = 'workflow = { id = "memo-flow", when = "record.status in [\'draft\', \'review\']" }'
    hub.approve(amara, "type", "Memo", hub.propose("type", rana, MEMO.replace("{top}", ""), "memos")["version"])
    hub.approve_workflow(amara, "memo-flow", hub.propose_workflow(rana, flow, "memos")["version"])
    give_workflow_to(hub, "memo-flow", "workshop-technician")
    hub.approve(amara, "type", "Memo", hub.propose("type", rana, MEMO.replace("{top}", walked), "walked")["version"])
    return hub


def test_a_record_sent_back_to_a_decision_by_a_failed_automation_is_asked_to_that_decision_again(memos):
    hub = memos
    ref = f"Memo/{hub.create_record(M(hub, 'amara'), 'Memo', {'title': 'Fire plan'})['id']}"
    first = hub.db.runs.find_one({"workflow_id": "memo-flow", "record": ref})
    write = item_for(hub, first, "write")
    hub.engine.claim(M(hub, "ana"), write)
    hub.engine.complete(M(hub, "ana"), write, {"note": "drafted"})
    gate = item_for(hub, first, "approve")
    hub.engine.claim(M(hub, "liam"), gate)
    hub.engine.decide(M(hub, "liam"), gate, "approved", "good")          # publishing it fails: back to the decision
    assert hub.engine.run(first["id"])["steps"]["publish"].get("failed_over") is True
    assert hub.records.read(*ref.split("/", 1))["status"] == "review"
    again = [r for r in hub.db.runs.find({"workflow_id": "memo-flow", "record": ref}) if r["id"] != first["id"]]
    (second,) = again
    assert second["status"] == "running" and second["ctx"]["run"]["previous"] == first["id"]
    assert hub.engine.run(second["id"])["steps"]["approve"]["state"] == "active"      # asked at the decision
    assert hub.engine.run(second["id"])["steps"]["write"]["state"] != "active"        # not from the first stop
    assert hub.db.items.exists({"run_id": second["id"], "step_id": "approve", "status": "open"})
    assert not hub.db.items.exists({"run_id": second["id"], "step_id": "write", "status": "open"})
    assert _barred(hub, ref, "approve", "ana") is not None                            # and who wrote it still may not
    assert _barred(hub, ref, "approve", "bea") is None
