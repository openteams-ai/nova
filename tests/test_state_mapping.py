"""The records that are there when a workflow is changed (#768): moved by a mapping of states, or left (``nova/state_moves.py``)."""
import copy
import html
import re
from urllib.parse import urlencode

import pytest

from conftest import M, item_for
from nova import approved, state_moves
from nova.hub import Invalid
from nova.web.server import App
from specs import WORKFLOWS, approve, change, draft, follows, held, send, text
from test_check_together import in_force
from test_module_added_pages import _at
from test_module_workflows import open_run
from test_specification_changes import bare
from test_workflow_states import OWN, made, page, yard  # noqa: F401


def renamed(wf: dict, old: str, new: str, label: str) -> dict:
    """``wf`` with the state ``old`` as ``new``."""
    out = copy.deepcopy(wf)
    for s in out["state"]:
        if s["id"] == old:
            s.update(id=new, label=label)
    for edge in out["edge"]:
        for end in ("from", "to"):
            if edge[end] == old:
                edge[end] = new
    if out["start"]["to"] == old:
        out["start"]["to"] = new
    return out


SENT = renamed(OWN, "waiting", "sent", "Sent in")
TO = {"being-done": "being-done", "waiting": "sent", "closed": "closed"}


def waiting(hub, there, title="Gate rota"):
    one = made(hub, there, title)
    hub.engine.complete(M(hub, "sam"), item_for(hub, open_run(hub, "yard-flow", one), "write"), {})
    return one


def proposed(hub, doc) -> int:
    return hub.propose_workflow(M(hub, "rana"), text(doc))["version"]


def test_a_new_version_moves_the_records_and_their_work(yard):
    hub, there, _ = yard
    one, two = waiting(hub, there), made(hub, there, "Other rota")
    before = held(hub, two)
    n = proposed(hub, SENT)
    approver = M(hub, "amara")
    with pytest.raises(Invalid, match="say first"):
        hub.approve_workflow(approver, "yard-flow", n)
    with pytest.raises(Invalid, match="Waiting for approval"):
        state_moves.say_for_version(hub, M(hub, "rana"), "yard-flow", n, True, {"being-done": "being-done", "closed": "closed"})
    state_moves.say_for_version(hub, M(hub, "rana"), "yard-flow", n, True, TO)
    hub.approve_workflow(approver, "yard-flow", n)
    assert held(hub, one)["status"] == "sent" and held(hub, two)["status"] == before["status"]
    run = open_run(hub, "yard-flow", one)
    assert run["version"] == n and item_for(hub, run, "check")
    ev = hub.db.events.find({"action": "record.workflow_changed", "subject": one})[-1]
    assert ev["data"]["from_state"] == "Waiting for approval" and ev["data"]["to_state"] == "Sent in"
    assert ev["data"]["approved_by"] == approver["id"] and str(n) in ev["data"]["change"]
    assert hub.track.verify()["ok"]


def test_a_signature_still_covers_what_it_signed_and_nobody_is_asked_again(yard):
    hub, there, _ = yard
    one = waiting(hub, there)
    hub.engine.decide(M(hub, "amara"), item_for(hub, open_run(hub, "yard-flow", one), "check"), "approve", "")
    signed = [(s["meaning"], s["current"]) for s in hub.signatures(M(hub, "amara"), one)]
    assert signed and all(current for _, current in signed)
    n = proposed(hub, renamed(OWN, "closed", "kept", "Kept"))
    state_moves.say_for_version(hub, M(hub, "rana"), "yard-flow", n, True, {"being-done": "being-done", "waiting": "waiting", "closed": "kept"})
    hub.approve_workflow(M(hub, "amara"), "yard-flow", n)
    assert held(hub, one)["status"] == "kept"
    assert [(s["meaning"], s["current"]) for s in hub.signatures(M(hub, "amara"), one)] == signed
    assert not hub.engine.runs(record=one, status="running")


def test_left_records_stay_as_now(yard):
    hub, there, _ = yard
    one = waiting(hub, there)
    n = proposed(hub, SENT)
    state_moves.say_for_version(hub, M(hub, "rana"), "yard-flow", n, False, {})
    hub.approve_workflow(M(hub, "amara"), "yard-flow", n)
    assert held(hub, one)["status"] == "waiting"


def test_a_failure_half_way_leaves_everything_as_it_was(yard, monkeypatch):
    hub, there, _ = yard
    one, two = waiting(hub, there), waiting(hub, there, "Second rota")
    n = proposed(hub, SENT)
    state_moves.say_for_version(hub, M(hub, "rana"), "yard-flow", n, True, TO)
    real, seen = hub._starts_handed, []

    def once(*a, **kw):
        if seen:
            raise Invalid("the second would not start")
        seen.append(1)
        return real(*a, **kw)
    monkeypatch.setattr(hub, "_starts_handed", once)
    head = hub.track.head()["seq"]
    with pytest.raises(Invalid, match="would not start"):
        hub.approve_workflow(M(hub, "amara"), "yard-flow", n)
    assert [held(hub, x)["status"] for x in (one, two)] == ["waiting", "waiting"]
    assert hub.track.head()["seq"] == head and hub.workflow("yard-flow")[1]["version"] < n
    assert open_run(hub, "yard-flow", one)["version"] < n


def test_what_the_reader_may_not_open_is_not_counted(yard, monkeypatch):
    hub, there, _ = yard
    waiting(hub, there)
    waiting(hub, there, "Second rota")
    wf = hub._active_workflow("yard-flow")
    g = next(g for g in state_moves.of_version(hub, "yard-flow", wf) if g.state == "waiting")
    assert state_moves.counts(hub, M(hub, "sam"), g) == (2, False)
    monkeypatch.setattr(hub, "count_records", lambda *a, **kw: 1)
    assert state_moves.counts(hub, M(hub, "sam"), g) == (1, True)
    n = proposed(hub, SENT)
    words = bare(page(hub, "/workflows/yard-flow", "amara"))
    assert "1 record, and some you may not open" in words


# ------------------------------------------------------------------------------------------------ from the pages
def post(hub, who: str, path: str, **fields) -> str:
    return send(hub, who, path, fields)


def refused(hub, who: str, path: str, **fields) -> str:
    code, _, said = App(hub, dev=False).handle("POST", path, _at(hub, who, **{"content-type": "application/x-www-form-urlencoded"}),
                                               urlencode(fields).encode())
    assert code != 303, path
    return html.unescape(said.decode())


def test_a_version_is_said_and_approved_on_its_page(yard):
    hub, there, _ = yard
    one = waiting(hub, there)
    n = proposed(hub, SENT)
    at = f"/workflows/yard-flow/{n}"
    shown = page(hub, "/workflows/yard-flow", "amara")
    assert "Records that are there" in shown and "Say first what happens" in shown and f"{at}/approve" not in shown
    assert " checked" not in shown[shown.index('id="records-there"'):shown.index("</form>", shown.index('id="records-there"'))]
    said = refused(hub, "rana", f"{at}/records", records="move", **{"to:being-done": "being-done", "to:closed": "closed"})
    assert "Waiting for approval" in said
    post(hub, "rana", f"{at}/records", records="move", **{"to:being-done": "being-done", "to:waiting": "closed", "to:closed": "closed"})
    shown = page(hub, "/workflows/yard-flow", "amara")
    words = bare(shown)
    assert "Come into force without an approval of their own 1 record" in words
    seen = re.search(r'name="_records" value="(\w+)"', shown)[1]
    post(hub, "rana", f"{at}/records", records="move", **{f"to:{k}": v for k, v in TO.items()})
    assert "was changed since you read it" in refused(hub, "amara", f"{at}/approve", _records=seen)
    assert "Leave a locked state without an approval of their own None" in bare(page(hub, "/workflows/yard-flow", "amara"))
    seen = re.search(r'name="_records" value="(\w+)"', page(hub, "/workflows/yard-flow", "amara"))[1]
    post(hub, "amara", f"{at}/approve", _records=seen)
    assert held(hub, one)["status"] == "sent"
    rows = hub.history_rows(M(hub, "amara"), one)
    assert [r["kind"] for r in rows] == ["created", "move", "move"]
    moved = next(r for r in rows if r["kind"] == "move" and str(n) in (r.get("note") or ""))
    assert "Amara" in moved["actor"]["name"] and "Moved: version" in page(hub, f"/records/{one}?tab=history", "amara")


def test_a_line_of_a_specification_is_said_and_approved_on_its_pages(yard):
    hub, there, office = yard
    one = made(hub, office, "Office rota")
    at_work = open_run(hub, "dms-document", one)
    spec = approve(hub, draft(hub, WORKFLOWS, name="Office", workflows=[]))
    hub.update_record(M(hub, "rana"), office, {"workflow_specification": {"reference": spec}})
    change(hub, spec, workflows=follows(Document="yard-flow"))
    with pytest.raises(Invalid, match="say first"):
        hub.move_record(M(hub, "liam"), spec, approved.REVIEW)
    shown = page(hub, f"/records/{spec}", "liam")
    assert "Records that are there" in shown
    keys = re.findall(r'<select name="to:([^"]+)"', shown)
    assert keys == ["Document|dms-document/draft"]
    post(hub, "liam", f"/records/{spec}/records-there", records="move", **{f"to:{keys[0]}": "waiting"})
    hub.move_record(M(hub, "liam"), spec, approved.REVIEW)
    words = bare(page(hub, f"/records/{spec}", "amara"))
    assert "They are moved when this is approved" in words and "Goes to Waiting for approval" in words
    hub.approve_record(M(hub, "amara"), spec, approved.IN_FORCE)
    rec = held(hub, one)
    assert rec["status"] == "waiting" and rec["meta"]["workflow"] == "yard-flow" and rec["title"] == "Office rota"
    assert hub.engine.run(at_work["id"])["status"] == "cancelled" and open_run(hub, "yard-flow", one)
    ev = hub.db.events.find({"action": "record.workflow_changed", "subject": one})[-1]
    assert ev["data"]["from_state"] == "Draft" and ev["data"]["approved_by"] == M(hub, "amara")["id"]
    assert "Office" in ev["data"]["change"] and approved.in_force(hub, spec)
    change(hub, spec, name="Office two")
    assert not held(hub, spec).get("moves")


def test_a_record_that_came_into_an_unmapped_state_stops_the_approval(yard):
    hub, _, office = yard
    one = made(hub, office, "Office rota")
    spec = approve(hub, draft(hub, WORKFLOWS, name="Office", workflows=[]))
    hub.update_record(M(hub, "rana"), office, {"workflow_specification": {"reference": spec}})
    change(hub, spec, workflows=follows(Document="yard-flow"),
           moves=[{"type": "Document", "from": "dms-document/draft", "to": "being-done"}])
    hub.move_record(M(hub, "liam"), spec, approved.REVIEW)
    two = made(hub, office, "Later rota")
    hub.engine.complete(M(hub, "sam"), item_for(hub, open_run(hub, "dms-document", two), "revise"), {})
    state = held(hub, two)["status"]
    assert state != "draft"
    with pytest.raises(Invalid, match="cannot be moved"):
        hub.approve_record(M(hub, "amara"), spec, approved.IN_FORCE)
    assert held(hub, spec)["status"] == approved.REVIEW and held(hub, one)["status"] == "draft"
