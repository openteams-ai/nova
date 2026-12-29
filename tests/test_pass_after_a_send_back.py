"""A record sent back by its own run to a status its workflow starts inside of (a draft that a start stop prepares before a person
writes it) is walked on from that status, with its work: the pass is handed back to the person with the note that came with the
move, and what prepares the draft is not run again. (A pass that ends where the workflow starts, in the start edge's own state, is
walked from the start edge as ever: ``test_not_by_earlier_passes``.)"""

import pytest

from conftest import M, give_workflow_to, item_for
from nova.hub import member_ref
from test_not_by_earlier_passes import MEMO, WRITERS

FLOW = '''id = "memo-flow"
title = "Memo"
record = "Memo"
[start]
to = "prepare"
[[state]]
id = "prepare"
label = "Preparing"
[[state.work]]
id = "prep"
title = "Prepare the draft"
kind = "automation"
action = "context.set"
[[edge]]
id = "prepared"
from = "prepare"
to = "draft"
[[state]]
id = "draft"
label = "Draft"
[[state.work]]
id = "write"
title = "Write it"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "written"
from = "draft"
to = "review"
[[state]]
id = "review"
label = "Review"
[[state.work]]
id = "approve"
title = "Approve it"
kind = "gate"
meaning = "I approve it"
[[edge]]
id = "approved"
from = "review"
to = "done"
[[edge]]
id = "revise"
from = "review"
to = "draft"
[[state]]
id = "done"
label = "Done"
tone = "done"
terminal = true
'''


@pytest.fixture
def memos(hub):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    for who in WRITERS:
        hub.add_member(rana, {"id": who, "name": who.title(), "roles": []})
        hub.authz.write([("group:workshop-technician", "member", member_ref(who))])
    hub.approve(amara, "type", "Memo", hub.propose("type", rana, MEMO.replace("{top}", ""), "memos")["version"])
    hub.approve_workflow(amara, "memo-flow", hub.propose_workflow(rana, FLOW, "memos")["version"])
    give_workflow_to(hub, "memo-flow", "workshop-technician")
    walked = 'workflow = { id = "memo-flow", when = "record.status in [\'draft\', \'review\']" }'
    hub.approve(amara, "type", "Memo", hub.propose("type", rana, MEMO.replace("{top}", walked), "walked")["version"])
    return hub


def _running(hub, ref):
    return hub.db.runs.find_one({"workflow_id": "memo-flow", "record": ref, "status": "running"})


def _prepared(hub, ref):
    """How many times the start stop's automation ran for the record, in any pass."""
    runs = {r["id"] for r in hub.db.runs.find({"workflow_id": "memo-flow", "record": ref})}
    return len([e for e in hub.db.events.find({"action": "action.ran", "subject": "step:prep"}) if e.get("run_id") in runs])


def _written(hub, ref, who="ana"):
    item = item_for(hub, _running(hub, ref), "write")
    hub.engine.claim(M(hub, who), item)
    hub.engine.complete(M(hub, who), item, {"note": "words"})


def test_a_record_the_run_sends_back_to_the_status_its_start_stop_is_inside_of_is_walked_on_there_with_the_note(memos):
    hub = memos
    ref = f"Memo/{hub.create_record(M(hub, 'amara'), 'Memo', {'title': 'Safety round'})['id']}"
    first = _running(hub, ref)
    assert _prepared(hub, ref) == 1
    _written(hub, ref)
    gate = item_for(hub, _running(hub, ref), "approve")
    hub.engine.claim(M(hub, "liam"), gate)
    hub.engine.decide(M(hub, "liam"), gate, "revise", "Check the figures.")
    assert hub.records.read(*ref.split("/", 1))["status"] == "draft"
    second = _running(hub, ref)
    assert second["id"] != first["id"] and second["ctx"]["run"]["previous"] == first["id"]
    assert second["steps"]["prep"]["state"] == "skipped" and _prepared(hub, ref) == 1       # the draft is not prepared again
    write = hub.db.items.get(item_for(hub, second, "write"))
    assert write["note"] == f"Note from {M(hub, 'liam')['name']}: Check the figures."        # the reviewer's note is on the work
    _written(hub, ref, "bea")                                                               # and the next pass goes on as ever
    assert hub.records.read(*ref.split("/", 1))["status"] == "review"
