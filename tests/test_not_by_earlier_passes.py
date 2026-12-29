"""A record's passes through its workflow (``run.previous``: a memo sent back to be rewritten) are one piece of work for
``not_by``: whoever did a named step in any pass before, however far back, is kept off the step that names it,
whether they did it themselves or a workflow finished the work they held for them (``record.advance``)."""

import pytest

from conftest import M, item_for, set_access
from nova.hub import Denied, member_ref
from test_advance import CLOSER

MEMO = '''id = "Memo"
scheme = "workshop-service"
title = "{title}"
{top}
[[field]]
name = "title"
required = true
[[field]]
name = "body"
[[field]]
name = "status"
type = "choice"
choices = ["draft", "review", "done"]
[lifecycle]
field = "status"
initial = "draft"
abandoned = { "draft" = "draft", "review" = "review" }
'''

MEMO_FLOW = '''id = "memo-flow"
title = "Memo"
record = "Memo"
[start]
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
not_by = ["write"]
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

WRITERS = ("ana", "bea", "cy", "di")


@pytest.fixture
def memos(hub):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    for who in WRITERS:
        hub.add_member(rana, {"id": who, "name": who.title(), "roles": []})
        hub.authz.write([("group:workshop-technician", "member", member_ref(who))])
    try:
        hub.approve(amara, "type", "Memo", hub.propose("type", rana, MEMO.replace("{top}", ""), "memos")["version"])
        hub.approve_workflow(amara, "memo-flow", hub.propose_workflow(rana, MEMO_FLOW, "memos")["version"])
        set_access(hub, "memo-flow", start=["workshop-technician"],
                   exits={"written": ["workshop-technician"], "approved": ["workshop-technician"],
                          "revise": ["workshop-technician"]})
        flow = 'workflow = { id = "memo-flow", when = "record.status in [\'draft\', \'review\']" }'
        hub.approve(amara, "type", "Memo", hub.propose("type", rana, MEMO.replace("{top}", flow), "walked")["version"])
    except Exception as bad:
        raise AssertionError(getattr(bad, "problems", bad)) from None
    hub._closers = 0
    return hub


def _running(hub, ref):
    return hub.db.runs.find_one({"workflow_id": "memo-flow", "record": ref, "status": "running"})


def _barred(hub, ref, step, who):
    ok, why = hub.engine.eligibility(M(hub, who), hub.engine.item(item_for(hub, _running(hub, ref), step)))
    return None if ok else why


def test_whoever_wrote_it_in_any_earlier_pass_may_not_approve_it_in_a_later_one(memos):
    hub = memos
    ref = f"Memo/{hub.create_record(M(hub, 'amara'), 'Memo', {'title': 'Safety round'})['id']}"
    turned = []
    for who in WRITERS[:3]:   # three passes: each writes it, and whoever reviews it sends it back
        run = _running(hub, ref)
        item = item_for(hub, run, "write")
        hub.engine.claim(M(hub, who), item)
        hub.engine.complete(M(hub, who), item, {"note": f"{who}'s words"})
        turned.append(run["id"])
        if who != WRITERS[2]:
            gate = item_for(hub, _running(hub, ref), "approve")
            hub.engine.claim(M(hub, "liam"), gate)
            hub.engine.decide(M(hub, "liam"), gate, "revise", "again")
            assert hub.records.read(*ref.split("/", 1))["status"] == "draft"
    last = _running(hub, ref)
    assert last["id"] == turned[-1] and last["ctx"]["run"]["previous"] == turned[-2]   # the third pass, after two
    assert len({r["id"] for r in hub.db.runs.find({"workflow_id": "memo-flow", "record": ref})}) == 3
    why = "whoever did 'Write it' does not also do this"
    for who in WRITERS[:3]:   # the last pass's writer, the one before and the first
        assert _barred(hub, ref, "approve", who) == why, who
    assert _barred(hub, ref, "approve", "di") is None     # who never wrote it
    assert _barred(hub, ref, "approve", "liam") is None
    gate = item_for(hub, last, "approve")
    with pytest.raises(Denied, match="does not also do this"):
        hub.engine.claim(M(hub, "ana"), gate)             # the first pass's writer, two passes back
    hub.engine.claim(M(hub, "di"), gate)


def test_whoever_held_the_work_a_workflow_finished_for_them_in_an_earlier_pass_is_kept_off_it_too(memos):
    hub = memos
    ref = f"Memo/{hub.create_record(M(hub, 'amara'), 'Memo', {'title': 'Fire drill'})['id']}"
    item = item_for(hub, _running(hub, ref), "write")
    hub.engine.claim(M(hub, "bea"), item)       # bea took it up; a workflow finishes it for her
    hub._closers += 1
    wid = "finish-memos"
    hub.approve_workflow(M(hub, "amara"), wid, hub.propose_workflow(
        M(hub, "rana"), CLOSER.replace("{wid}", wid).replace("{to}", "review").replace("{rtype}", "Memo")
        + '[start.do.params.answer]\nnote = "done for her"\n', "closer")["version"])
    set_access(hub, wid, start=["workshop-technician"])
    closer = hub.engine.run(hub.engine.start(M(hub, "amara"), wid, record=ref, inputs={"target": ref})["id"])
    assert closer["steps"]["close"]["state"] == "done", closer["steps"]["close"]
    assert hub.records.read(*ref.split("/", 1))["status"] == "review"
    gate = item_for(hub, _running(hub, ref), "approve")
    assert _barred(hub, ref, "approve", "bea") is not None    # the same pass: she held the work
    hub.engine.claim(M(hub, "cy"), gate)
    hub.engine.decide(M(hub, "cy"), gate, "revise", "again")  # sent back: the next pass
    again = _running(hub, ref)
    item = item_for(hub, again, "write")
    hub.engine.claim(M(hub, "di"), item)
    hub.engine.complete(M(hub, "di"), item, {"note": "second try"})
    assert _barred(hub, ref, "approve", "bea") is not None    # her work, finished by the workflow, two passes on
    assert _barred(hub, ref, "approve", "di") is not None
    assert _barred(hub, ref, "approve", "liam") is None
