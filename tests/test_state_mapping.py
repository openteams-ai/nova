"""The records that are there when a workflow is changed (#768): moved by a mapping of states, or left (``nova/state_moves.py``)."""
import copy
import html
import re
from urllib.parse import urlencode

import pytest

from conftest import M, item_for
from nova import approved, closed_spaces, remarks, specification_set, specifications, state_moves
from nova.hub import Denied, Invalid, member_ref
from nova.web.server import App
from specs import HOME, NOTE, SKETCH, WORKFLOWS, approve, change, draft, follows, held, send, space, text, use
from test_carried_workflow import UNSAID
from test_check_together import FLOW, in_force
from test_module_added_pages import _at
from test_module_workflows import open_run
from test_specification_set import seen
from test_specification_changes import bare
from test_workflow_states import OWN, PLAIN, made, page, yard  # noqa: F401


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


def approve_read(hub, who: str, n: int):
    """Version ``n`` approved by ``who`` as its page sends it."""
    row = hub.db.workflow_versions.get(f"yard-flow@{n}")
    return hub.approve_workflow(M(hub, who), "yard-flow", n, records_seen=state_moves.seen_of(row))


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
    approve_read(hub, "amara", n)
    assert held(hub, one)["status"] == "sent" and held(hub, two)["status"] == before["status"]
    run = open_run(hub, "yard-flow", one)
    assert run["version"] == n and item_for(hub, run, "check")
    ev = hub.db.events.find({"action": "record.workflow_changed", "subject": one})[-1]
    assert ev["data"]["from_state"] == "waiting" and ev["data"]["to_state"] == "sent"
    assert ev["data"]["approved_by"] == approver["id"] and ev["data"]["change"] == {"workflow": "yard-flow", "version": n}
    assert hub.track.verify()["ok"]


def test_a_signature_still_covers_what_it_signed_and_nobody_is_asked_again(yard):
    hub, there, _ = yard
    one = waiting(hub, there)
    hub.engine.decide(M(hub, "amara"), item_for(hub, open_run(hub, "yard-flow", one), "check"), "approve", "")
    signed = [(s["meaning"], s["current"]) for s in hub.signatures(M(hub, "amara"), one)]
    assert signed and all(current for _, current in signed)
    n = proposed(hub, renamed(OWN, "closed", "kept", "Kept"))
    state_moves.say_for_version(hub, M(hub, "rana"), "yard-flow", n, True, {"being-done": "being-done", "waiting": "waiting", "closed": "kept"})
    approve_read(hub, "amara", n)
    assert held(hub, one)["status"] == "kept"
    assert [(s["meaning"], s["current"]) for s in hub.signatures(M(hub, "amara"), one)] == signed
    assert not hub.engine.runs(record=one, status="running")


def test_left_records_stay_as_now(yard):
    hub, there, _ = yard
    one = waiting(hub, there)
    n = proposed(hub, SENT)
    state_moves.say_for_version(hub, M(hub, "rana"), "yard-flow", n, False, {})
    approve_read(hub, "amara", n)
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
        approve_read(hub, "amara", n)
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
    assert "Amara" in moved["actor"]["name"] and "Moved as a workflow changed" in page(hub, f"/records/{one}?tab=history", "amara")


def test_a_line_of_a_specification_is_said_and_approved_on_its_pages(yard):
    hub, there, office = yard
    one = made(hub, office, "Office rota")
    at_work = open_run(hub, "dms-document", one)
    spec = approve(hub, draft(hub, WORKFLOWS, name="Office", workflows=[]))
    use(hub, office, spec)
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
    assert ev["data"]["from_state"] == "draft" and ev["data"]["approved_by"] == M(hub, "amara")["id"]
    assert ev["data"]["change"]["specification"] == spec and approved.in_force(hub, spec)
    change(hub, spec, name="Office two")
    assert not held(hub, spec).get("moves")


def test_a_record_that_came_into_an_unmapped_state_stops_the_approval(yard):
    hub, _, office = yard
    one = made(hub, office, "Office rota")
    spec = approve(hub, draft(hub, WORKFLOWS, name="Office", workflows=[]))
    use(hub, office, spec)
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


# ------------------------------------------------------------------------------------------------ who, how, and what is named
@pytest.mark.parametrize("move", [True, False], ids=["moved", "left"])
def test_whoever_said_last_what_becomes_of_the_records_does_not_approve_it(yard, monkeypatch, move):
    hub, there, _ = yard
    waiting(hub, there)
    n = proposed(hub, SENT)
    state_moves.say_for_version(hub, M(hub, "amara"), "yard-flow", n, move, TO if move else {})
    with pytest.raises(Denied, match="whoever proposed a change does not approve it"):
        approve_read(hub, "amara", n)
    row = hub.db.workflow_versions.get(f"yard-flow@{n}")
    assert hub.approval_refusal(M(hub, "amara"), row) == "whoever proposed a change does not approve it"
    monkeypatch.setattr(hub, "is_organization_owner", lambda member: member["id"] == "amara")
    hub.approve_workflow(M(hub, "amara"), "yard-flow", n, alone="nobody else is here", records_seen=state_moves.seen_of(row))


def test_whoever_said_it_on_a_specification_s_draft_does_not_approve_it(yard):
    hub, _, office = yard
    made(hub, office, "Office rota")
    spec = approve(hub, draft(hub, WORKFLOWS, name="Office", workflows=[]))
    use(hub, office, spec)
    change(hub, spec, workflows=follows(Document="yard-flow"))
    post(hub, "amara", f"/records/{spec}/records-there", records="leave")
    hub.move_record(M(hub, "liam"), spec, approved.REVIEW)
    with pytest.raises(Denied, match="does not also approve"):
        hub.approve_record(M(hub, "amara"), spec, approved.IN_FORCE)


def test_a_version_that_moves_records_is_approved_only_as_read(yard):
    hub, there, _ = yard
    one = waiting(hub, there)
    n = proposed(hub, SENT)
    state_moves.say_for_version(hub, M(hub, "rana"), "yard-flow", n, True, TO)
    with pytest.raises(Invalid, match="approved on its page"):
        hub.approve_workflow(M(hub, "amara"), "yard-flow", n)
    assert held(hub, one)["status"] == "waiting"


def test_proposed_together_each_workflow_is_approved_as_read(yard):
    hub, there, _ = yard
    one = waiting(hub, there)
    tid = hub.propose_together(M(hub, "rana"), [{"kind": "workflow", "id": d["id"], "source": text(d)} for d in (SENT, PLAIN)])["together"]
    row = next(r for _, r in hub.rows_together(tid) if r["workflow_id"] == "yard-flow")
    state_moves.say_for_version(hub, M(hub, "rana"), "yard-flow", row["version"], True, TO)
    with pytest.raises(Invalid, match="approved on its page"):
        hub.approve_together(M(hub, "amara"), tid)
    shown = page(hub, f"/define/together/{tid}", "amara")
    seen = re.search(r'name="_records:yard-flow" value="(\w+)"', shown)[1]
    post(hub, "amara", f"/define/together/{tid}/approve", **{"_records:yard-flow": seen})
    assert held(hub, one)["status"] == "sent"


def test_a_workflow_the_reader_may_not_open_is_not_named(yard, monkeypatch):
    hub, there, _ = yard
    one = waiting(hub, there)
    n = proposed(hub, SENT)
    with monkeypatch.context() as m:
        m.setattr(state_moves, "shut", lambda *a: True)
        with pytest.raises(Invalid) as no:
            state_moves.say_for_version(hub, M(hub, "rana"), "yard-flow", n, True, {"being-done": "gone-away"})
    said = " ".join(no.value.problems)
    assert "a workflow you may not open" in said and "Keep a yard note" not in said and "Waiting for approval" not in said
    state_moves.say_for_version(hub, M(hub, "rana"), "yard-flow", n, True, TO)
    approve_read(hub, "amara", n)
    app, amara = App(hub, dev=False), M(hub, "amara")
    ev = hub.db.events.find({"action": "record.workflow_changed", "subject": one})[-1]
    words = bare(app._event_words(ev, amara))
    assert "Waiting for approval, in Keep a yard note" in words and "Sent in, in Keep a yard note" in words   # a dropped state too
    monkeypatch.setattr(app, "_shut_definition", lambda *a: True)
    words = bare(app._event_words(ev, amara, raw=False))
    assert "a state of it, in a workflow you may not open" in words and "Keep a yard note" not in words


def test_an_edit_of_a_specification_keeps_what_it_says_of_the_records(yard):
    hub, _, office = yard
    made(hub, office, "Office rota")
    spec = approve(hub, draft(hub, WORKFLOWS, name="Office", workflows=[]))
    use(hub, office, spec)
    change(hub, spec, workflows=follows(Document="yard-flow"))
    post(hub, "amara", f"/records/{spec}/records-there", records="leave")
    said = hub.read_record(M(hub, "amara"), spec)["moves"]
    form = page(hub, f"/records/{spec}?edit=1", "liam")
    assert said and 'name="moves' not in form
    app = App(hub, dev=True)
    assert app._from_form(hub.record_type(WORKFLOWS), {"name": "Office"}, partial=True, before=hub.read_record(M(hub, "liam"), spec)).get("moves") is None


def test_a_line_taken_out_asks_where_the_records_go_on_the_usual_workflow(yard):
    hub, there, _ = yard
    one = waiting(hub, there)
    spec = f"{WORKFLOWS}/" + next(s.partition("/")[2] for s in specifications.in_force_of(hub, WORKFLOWS) if not s.endswith("/standard"))
    change(hub, spec, workflows=[])
    with pytest.raises(Invalid, match="say first"):
        hub.move_record(M(hub, "liam"), spec, approved.REVIEW)
    keys = re.findall(r'<select name="to:([^"]+)"', page(hub, f"/records/{spec}", "liam"))
    assert keys == ["Document|yard-flow/waiting"]
    post(hub, "liam", f"/records/{spec}/records-there", records="move", **{f"to:{keys[0]}": "draft"})
    hub.move_record(M(hub, "liam"), spec, approved.REVIEW)
    hub.approve_record(M(hub, "amara"), spec, approved.IN_FORCE)
    rec = held(hub, one)
    assert rec["status"] == "draft" and rec["meta"]["workflow"] == "dms-document"


# ------------------------------------------------------------------------------------------------ a space specification
def named_by(hub, at: str) -> str:
    return held(hub, at)["space_specification"]["reference"]


def names_standard_workflows(hub, ref: str) -> None:
    change(hub, ref, by="rana", workflow_specification={"reference": f"{WORKFLOWS}/standard"})


def test_a_space_specification_that_names_other_workflows_asks_once_and_moves_in_every_space(yard):
    hub, there, _ = yard
    ref = named_by(hub, there)
    second = space(hub, "Second", space_specification=ref)
    one, two = waiting(hub, there), waiting(hub, second, "Second rota")
    at_work = open_run(hub, "yard-flow", one)
    names_standard_workflows(hub, ref)
    with pytest.raises(Invalid, match="say first"):
        hub.move_record(M(hub, "rana"), ref, approved.REVIEW)
    shown = page(hub, f"/records/{ref}", "rana")
    assert "keep the workflow they have" not in shown and shown.count('id="records-there"') == 1
    keys = re.findall(r'<select name="to:([^"]+)"', shown)
    assert keys == ["Document|yard-flow/waiting"]
    post(hub, "rana", f"/records/{ref}/records-there", records="move", **{f"to:{keys[0]}": "draft"})
    hub.move_record(M(hub, "rana"), ref, approved.REVIEW)
    words = bare(page(hub, f"/records/{ref}", "amara"))
    assert "They are moved when this is approved" in words and "2 records" in words and "Come into force without" in words
    assert "keep the workflow they have" not in words
    hub.approve_record(M(hub, "amara"), ref, approved.IN_FORCE)
    assert [(r["status"], r["meta"]["workflow"]) for r in (held(hub, one), held(hub, two))] == [("draft", "dms-document")] * 2
    assert hub.engine.run(at_work["id"])["status"] == "cancelled" and open_run(hub, "dms-document", one)
    ev = hub.db.events.find({"action": "record.workflow_changed", "subject": one})[-1]
    assert ev["data"]["change"]["specification"] == ref and ev["data"]["approved_by"] == M(hub, "amara")["id"]
    assert "Moved as a space specification changed" in page(hub, f"/records/{one}?tab=history", "amara")
    assert hub.track.verify()["ok"]


def test_a_space_specification_s_records_may_be_left_and_a_state_left_out_is_refused(yard):
    hub, there, _ = yard
    ref = named_by(hub, there)
    one = waiting(hub, there)
    names_standard_workflows(hub, ref)
    said = refused(hub, "rana", f"/records/{ref}/records-there", records="move")
    assert "say where the controlled documents in" in said
    post(hub, "rana", f"/records/{ref}/records-there", records="leave")
    said = held(hub, ref)["moves"]
    form = page(hub, f"/records/{ref}?edit=1", "rana")
    assert 'name="about"' in form and 'name="moves' not in form and "Records that are there</label>" not in form
    app = App(hub, dev=True)
    assert app._from_form(hub.record_type("SpaceSpecification"), {"name": "Yard"}, partial=True, before=hub.read_record(M(hub, "rana"), ref)).get("moves") is None
    assert said
    hub.move_record(M(hub, "rana"), ref, approved.REVIEW)
    hub.approve_record(M(hub, "amara"), ref, approved.IN_FORCE)
    assert held(hub, one)["status"] == "waiting" and held(hub, one)["meta"]["workflow"] == "yard-flow"
    assert held(hub, made(hub, there, "Later rota"))["status"] == "draft"


def test_a_space_specification_that_names_one_not_yet_in_force_asks_by_what_it_says(yard):
    hub, _, _ = yard
    plain = approve(hub, draft(hub, WORKFLOWS, who="rana", name="Plain", workflows=[]))
    store = space(hub, "Store", workflow_specification=plain)
    ref, one = named_by(hub, store), made(hub, store, "Store rota")
    unborn = draft(hub, WORKFLOWS, who="rana", name="Next", workflows=follows(Document="yard-flow"))
    change(hub, ref, by="rana", workflow_specification={"reference": unborn})
    with pytest.raises(Invalid, match="say first"):
        specification_set.send(hub, M(hub, "rana"), ref)
    post(hub, "rana", f"/records/{ref}/records-there", records="move", **{"to:Document|dms-document/draft": "being-done"})
    specification_set.send(hub, M(hub, "rana"), ref)
    specification_set.approve(hub, M(hub, "amara"), ref, seen(hub, ref))
    rec = held(hub, one)
    assert rec["status"] == "being-done" and rec["meta"]["workflow"] == "yard-flow" and open_run(hub, "yard-flow", one)


def test_a_type_with_no_usual_workflow_is_said_to_have_none_once_its_line_is_taken_out(hub):
    in_force(hub, ("type", {**UNSAID, **HOME}), ("workflow", FLOW), ("type", NOTE), ("type", SKETCH))
    hub.authz.write([("group:document-controller", "member", member_ref("rana"))])
    spec = approve(hub, draft(hub, WORKFLOWS, name="Loans", workflows=follows(EquipmentLoan="equipment-loan")))
    yard_ = space(hub, "Yard", workflow_specification=spec)
    one = f"EquipmentLoan/{hub.create_record(M(hub, 'amara'), 'EquipmentLoan', {'item': 'ladder', 'owned_by': {'reference': yard_}})['id']}"
    change(hub, spec, workflows=[])
    words = "New equipment loans will have no workflow; the one you may open there keeps Lend equipment."
    assert words in bare(page(hub, f"/records/{spec}", "liam"))
    hub.move_record(M(hub, "liam"), spec, approved.REVIEW)
    assert words in bare(page(hub, f"/records/{spec}", "amara"))
    hub.approve_record(M(hub, "amara"), spec, approved.IN_FORCE)
    assert held(hub, one)["meta"]["workflow"] == "equipment-loan"


def test_nothing_of_a_space_nobody_can_open_is_asked_by_a_change_of_its_specification(yard, monkeypatch):
    hub, there, _ = yard
    ref = named_by(hub, there)
    waiting(hub, there)
    names_standard_workflows(hub, ref)
    new = hub.read_record(M(hub, "rana"), ref)
    assert state_moves.of_specification(hub, ref, new)
    monkeypatch.setattr(closed_spaces, "why", lambda h, s: "its permission specification is not in force")
    assert not state_moves.of_specification(hub, ref, new)


def test_an_organization_s_own_type_of_space_specifications_with_no_field_for_it_asks_nothing(yard):
    hub, there, _ = yard
    ref = named_by(hub, there)
    one = waiting(hub, there)
    own = remarks.raw(hub._active_row("type", "SpaceSpecification")["source"])
    own["field"] = [f for f in own["field"] if f["name"] != "moves"]
    in_force(hub, ("type", own))
    names_standard_workflows(hub, ref)
    hub.move_record(M(hub, "rana"), ref, approved.REVIEW)
    hub.approve_record(M(hub, "amara"), ref, approved.IN_FORCE)
    assert held(hub, one)["meta"]["workflow"] == "yard-flow"
