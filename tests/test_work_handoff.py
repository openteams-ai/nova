"""Work changes hands in the open: the dialog of a step a move does asks the step's own fields beside the picks for what
follows (one submit answers and moves), queued work is given to a named person, switching someone off asks who takes each
piece of their work, History and Notices tell every hand-off, work opens on its record's Work tab, and Home lists the
records a person leads or follows.

The boatyard (the neutral organization) is the test bed; Una leads the yard (the escalation role and a policy owner), Mel is
the dock office, Bo a shipwright."""

import re
import urllib.parse

import pytest

from conftest import item_for, notices_told, set_access
from nova.following import following_of
from nova.hub import Denied, Invalid
from nova.web.server import App
from test_core_is_neutral import NEUTRAL, yard  # noqa: F401  (the boatyard, built once)
from test_dms_training import dms  # noqa: F401  (document control with its test data)


def as_(who):
    return {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}


def get(app, path, who="una"):
    code, head, body = app.handle("GET", path, as_(who), b"")
    return code, head, body.decode()


def post(app, path, who="una", **form):
    code, head, body = app.handle("POST", path, {**as_(who), "content-type": "application/x-www-form-urlencoded"},
                                  urllib.parse.urlencode(form).encode())
    return code, head, body.decode()


def notices(hub, who):
    return notices_told(hub, {"kind": "notice", "assignee": who}, who=who, sort="n")


def queued(hub, ids):
    """The estimate waiting on a shipwright, with no one holding it."""
    item = hub.engine.item(ids["items"][0])
    assert hub.engine.holder(item) is None and item["role"] == "shipwright"
    return item


# -------------------------------------------------------------------------------- work in the queue goes to a named person
def test_work_waiting_in_the_queue_is_given_to_a_named_person_by_whoever_may_reassign_it(yard):  # noqa: F811
    hub, ids = yard
    eng = hub.engine
    una, mel = hub.member("una"), hub.member("mel")
    item = queued(hub, ids)
    iid = item["id"]
    assert eng.may_reassign(una, item) and not eng.may_reassign(mel, item)
    with pytest.raises(Denied):
        eng.take_over(mel, iid, "I know a man", to="bo")
    with pytest.raises(Invalid):
        eng.take_over(una, iid, "", to="bo")                      # the one who gets it will read why
    with pytest.raises(Invalid):
        eng.take_over(una, iid, "back it goes", to="queue")       # it is in the queue already
    with pytest.raises(Invalid):
        eng.take_over(una, iid, "Mel can", to="mel")              # Mel could not do an estimate
    got = eng.take_over(una, iid, "Bo knows the pump", to="bo")
    assert got["assignee"] == "bo" and got["status"] == "open" and got["claimed_by"] is None
    told = [n["title"] for n in notices(hub, "bo")]
    assert any("Una Falk gave you" in t and "Bo knows the pump" in t for t in told)
    assert following_of(hub).is_following(hub.member("bo"), eng.run(item["run_id"])["record"])


def test_the_record_page_offers_to_give_queued_work_and_the_queue_only_to_work_someone_holds(yard):  # noqa: F811
    hub, ids = yard
    app = App(hub, dev=True)
    item = queued(hub, ids)
    ref = hub.engine.run(item["run_id"])["record"]
    dialog = f'/items/{item["id"]}/take-over'                      # opened from the page's "…" menu
    assert f'href="{dialog}?' in get(app, app.record_href(ref))[2]
    page = get(app, dialog)[2]
    assert "Give it to" in page and '<select name="to" required>' in page and "Back to the queue" not in page
    hub.engine.take_over(hub.member("una"), item["id"], "Bo has the boat", to="bo")
    assert "Move it from Bo Zwicker to someone else…" in get(app, app.record_href(ref))[2]
    held = get(app, dialog)[2]
    assert "Move from Bo Zwicker to" in held and "Back to the queue (anyone who can)" in held


def test_taking_work_off_someone_and_back_to_the_queue_is_one_choice_among_the_people(yard):  # noqa: F811
    hub, ids = yard
    eng = hub.engine
    una = hub.member("una")
    item = queued(hub, ids)
    eng.take_over(una, item["id"], "Bo has it", to="bo")
    back = eng.take_over(una, item["id"], "Bo is away", to="queue")
    assert back["assignee"] is None and back["status"] == "open"


# -------------------------------------------------------------------------------- switching someone off
def _bo_holds_work(hub, ids):
    una, bo = hub.member("una"), hub.member("bo")
    hub._create_member(una, {"id": "cam", "kind": "person", "name": "Cam Rafuse", "roles": ["shipwright"]})
    item = queued(hub, ids)
    hub.engine.claim(bo, item["id"])
    return item["id"]


def test_switching_a_person_off_asks_who_takes_each_piece_of_their_work_and_the_queue_is_a_choice(yard):  # noqa: F811
    hub, ids = yard
    app = App(hub, dev=True)
    iid = _bo_holds_work(hub, ids)
    page = get(app, "/team/bo")[2]
    assert f'name="work:{iid}"' in page and "Give it to Cam Rafuse" in page and "Back to the queue (anyone who can)" in page
    assert "Give it to Mel Tanner" not in page                    # Mel could not do it
    code, _, text = post(app, "/team/bo/disable", reason="left the yard")
    assert code >= 400 and hub.member("bo")["status"] == "active"      # a choice is asked for each piece
    assert hub.engine.item(iid)["claimed_by"] == "bo"
    code, _, _ = post(app, "/team/bo/disable", reason="left the yard", **{f"work:{iid}": "cam"})
    assert code == 303 and hub.member("bo")["status"] == "disabled"
    got = hub.engine.item(iid)
    assert got["assignee"] == "cam" and got["claimed_by"] is None and got["status"] == "open"
    assert any("cannot do" in n["title"] and "it is yours" in n["title"] for n in notices(hub, "cam"))


def test_switching_a_person_off_over_the_api_sends_what_is_not_named_back_to_the_queue(yard):  # noqa: F811
    hub, ids = yard
    iid = _bo_holds_work(hub, ids)
    una = hub.member("una")
    with pytest.raises(Invalid):
        hub.set_status(una, "bo", "disabled", "left", work={iid: "mel"})       # Mel could not take it
    assert hub.member("bo")["status"] == "active"
    hub.set_status(una, "bo", "disabled", "left")
    got = hub.engine.item(iid)
    assert got["assignee"] is None and got["claimed_by"] is None and got["status"] == "open"


def test_history_reads_a_switch_off_as_one_and_tells_each_hand_off(yard):  # noqa: F811
    hub, ids = yard
    una = hub.member("una")
    iid = _bo_holds_work(hub, ids)
    ref = hub.engine.run(hub.engine.item(iid)["run_id"])["record"]
    hub.set_status(una, "bo", "disabled", "left the yard", work={iid: "cam"})
    lines = [ln for st in hub.record_journey(una, ref)["stages"] for ln in st["lines"] if ln["kind"] == "handover"]
    kinds = [ln["what"] for ln in lines]
    assert "claimed" in kinds and "switched-off" in kinds
    off = next(ln for ln in lines if ln["what"] == "switched-off")
    assert off["from"]["name"] == "Bo Zwicker" and off["to"]["name"] == "Cam Rafuse"
    app = App(hub, dev=True)
    said = get(app, f"{app.record_href(ref)}?tab=history&hv=stages")[2]
    assert "Bo Zwicker was switched off" in said and "went to Cam Rafuse" in said and "gave it back" not in said
    flat = " | ".join(r["text"] for r in hub.record_timeline(una, ref))
    assert "taken by Bo Zwicker" in flat and "when Bo Zwicker was switched off" in flat


def test_history_tells_a_reassignment_and_the_queue(yard):  # noqa: F811
    hub, ids = yard
    una = hub.member("una")
    item = queued(hub, ids)
    ref = hub.engine.run(item["run_id"])["record"]
    hub.engine.take_over(una, item["id"], "Bo has it", to="bo")
    hub.engine.take_over(una, item["id"], "Bo is away", to="queue")
    lines = [ln for st in hub.record_journey(una, ref)["stages"] for ln in st["lines"] if ln["kind"] == "handover"]
    given, back = [ln for ln in lines if ln["what"] == "reassigned"]
    assert given["from"] is None and given["to"]["name"] == "Bo Zwicker" and given["note"] == "Bo has it"
    assert back["from"]["name"] == "Bo Zwicker" and back["to"] is None
    app = App(hub, dev=True)
    said = get(app, f"{app.record_href(ref)}?tab=history&hv=stages")[2]
    assert "Una Falk gave" in said and "to Bo Zwicker" in said and "back to the queue" in said


def _said(hub, who, ref) -> str:
    return " | ".join(r["text"] for r in hub.record_timeline(hub.member(who), ref))


def _handovers(hub, who, ref, what):
    return [ln for st in hub.record_journey(hub.member(who), ref)["stages"] for ln in st["lines"]
            if ln["kind"] == "handover" and ln["what"] == what]


def test_history_never_tells_why_someone_was_switched_off_and_the_person_given_the_work_is(yard):  # noqa: F811
    hub, ids = yard
    una = hub.member("una")
    iid = _bo_holds_work(hub, ids)
    ref = hub.engine.run(hub.engine.item(iid)["run_id"])["record"]
    hub.set_status(una, "bo", "disabled", "on medical leave", work={iid: "cam"})
    app = App(hub, dev=True)
    for who in ("una", "mel", "cam"):                             # the one who switched them off reads it no more than a reader
        assert "when Bo Zwicker was switched off" in _said(hub, who, ref) and "medical leave" not in _said(hub, who, ref)
        assert _handovers(hub, who, ref, "switched-off")[0]["note"] is None
        assert "medical leave" not in get(app, f"{app.record_href(ref)}?tab=history&hv=stages", who)[2]
    assert any("on medical leave" in n["title"] and "it is yours" in n["title"] for n in notices(hub, "cam"))


def test_history_does_not_tell_why_work_went_back_to_the_queue_when_someone_was_switched_off(yard):  # noqa: F811
    hub, ids = yard
    iid = _bo_holds_work(hub, ids)
    ref = hub.engine.run(hub.engine.item(iid)["run_id"])["record"]
    hub.set_status(hub.member("una"), "bo", "disabled", "family emergency", work={iid: "queue"})
    for who in ("una", "mel"):
        assert "family emergency" not in _said(hub, who, ref)
        assert all(ln["note"] is None for ln in _handovers(hub, who, ref, "switched-off"))


def test_a_note_on_giving_work_to_a_person_is_read_by_its_parties_and_not_by_a_plain_reader(yard):  # noqa: F811
    hub, ids = yard
    una = hub.member("una")
    hub._create_member(una, {"id": "cam", "kind": "person", "name": "Cam Rafuse", "roles": ["shipwright"]})
    item = queued(hub, ids)
    ref = hub.engine.run(item["run_id"])["record"]
    hub.engine.take_over(una, item["id"], "Bo knows the pump", to="bo")
    for who in ("una", "bo"):                                     # who gave it, and who it was given to
        assert "Bo knows the pump" in _said(hub, who, ref)
        assert _handovers(hub, who, ref, "reassigned")[0]["note"] == "Bo knows the pump"
    for who in ("mel", "cam"):                                    # anyone else sees that it was given, not why
        assert "given to Bo Zwicker by Una Falk" in _said(hub, who, ref) and "Bo knows the pump" not in _said(hub, who, ref)
        assert _handovers(hub, who, ref, "reassigned")[0]["note"] is None
    app = App(hub, dev=True)
    assert "Bo knows the pump" in get(app, f"{app.record_href(ref)}?tab=history&hv=stages", "bo")[2]
    assert "Bo knows the pump" not in get(app, f"{app.record_href(ref)}?tab=history&hv=stages", "mel")[2]
    assert any("Bo knows the pump" in n["title"] for n in notices(hub, "bo"))       # the notice to the receiver keeps it


# -------------------------------------------------------------------------------- the person given work is told
LOOP = '''id = "loop"
title = "Write and check"
record = "Holder"
[start]
to = "write"
[[state]]
id = "write"
[[state.work]]
id = "draft"
title = "Write it up"
kind = "task"
assign_to = "bo"
[[state.work.fields]]
name = "text"
type = "text"
[[edge]]
id = "written"
from = "write"
to = "check"
[[state]]
id = "check"
[[state.work]]
id = "check-it"
title = "Check it"
kind = "gate"
signer = "person"
meaning = "I have checked it"
unsigned = ["back"]
[[edge]]
id = "ok"
from = "check"
to = "done"
[[edge]]
id = "back"
label = "Send it back"
from = "check"
to = "write"
[[state]]
id = "done"
terminal = true
'''


def _loop(hub):
    una, finn, mel = hub.member("una"), hub.member("finn"), hub.member("mel")
    p = hub.propose_workflow(una, LOOP, "write and check")
    hub.approve_workflow(finn, "loop", p["version"])
    # the dock office starts it; a shipwright writes it up (to the named person), the yard lead checks it
    set_access(hub, "loop", start=["dock-office"], by="una", approved_by="finn",
               exits={"written": ["shipwright"], "ok": ["yard-lead"], "back": ["yard-lead"]})
    holder = hub.records.search("Holder", limit=1)[0]["id"]
    return hub.engine.start(mel, "loop", record=f"Holder/{holder}"), f"Holder/{holder}"


def test_work_given_to_a_person_by_a_move_tells_them_who_gave_it_and_they_follow_the_record(yard):  # noqa: F811
    hub, _ = yard
    eng = hub.engine
    bo, una = hub.member("bo"), hub.member("una")
    run, ref = _loop(hub)
    assert not [n for n in notices(hub, "una") if "Check it" in n["title"]]
    eng.complete(bo, item_for(hub, run, "draft"), {"text": "Rudder fitted"}, assign={"loop/check-it": "una"})
    told = [n for n in notices(hub, "una") if "Check it" in n["title"]]
    assert len(told) == 1 and "Bo Zwicker gave you" in told[0]["title"]
    assert following_of(hub).is_following(una, ref)
    assert not [n for n in notices(hub, "bo") if "Check it" in n["title"]]          # not told of what they did themselves


def test_work_sent_back_comes_back_to_the_person_with_its_reason(yard):  # noqa: F811
    hub, _ = yard
    eng = hub.engine
    bo, una = hub.member("bo"), hub.member("una")
    run, _ref = _loop(hub)
    eng.complete(bo, item_for(hub, run, "draft"), {"text": "Rudder fitted"}, assign={"loop/check-it": "una"})
    eng.decide(una, item_for(hub, run, "check-it"), "back", "Name the hull number")
    told = [n["title"] for n in notices(hub, "bo") if "Write it up" in n["title"]]
    assert len(told) == 2 and "is yours to do" in told[0]       # the first time it was theirs, the second it came back
    assert "came back to you from Una Falk" in told[1] and "Name the hull number" in told[1]


def test_the_notice_that_gave_work_is_done_once_the_work_is_no_longer_theirs(yard):  # noqa: F811
    hub, _ = yard
    eng = hub.engine
    bo, una = hub.member("bo"), hub.member("una")
    run, _ref = _loop(hub)
    state = lambda who, what: [n["status"] for n in notices(hub, who) if what in n["title"]]  # noqa: E731
    assert state("bo", "Write it up") == ["open"]                                  # theirs now: still to do
    eng.complete(bo, item_for(hub, run, "draft"), {"text": "Rudder fitted"}, assign={"loop/check-it": "una"})
    assert state("bo", "Write it up") == ["done"] and state("una", "Check it") == ["open"]
    eng.decide(una, item_for(hub, run, "check-it"), "back", "Name the hull number")
    assert state("una", "Check it") == ["done"]                                    # sent back: no longer hers
    assert state("bo", "Write it up") == ["done", "open"]                          # it is his again: told again


def test_a_person_who_stopped_following_a_record_is_not_made_to_follow_it_again_by_work(yard):  # noqa: F811
    hub, _ = yard
    eng = hub.engine
    bo, una = hub.member("bo"), hub.member("una")
    run, ref = _loop(hub)
    following_of(hub).follow(una, ref)
    following_of(hub).unfollow(una, ref)
    eng.complete(bo, item_for(hub, run, "draft"), {"text": "Done"}, assign={"loop/check-it": "una"})
    assert not following_of(hub).is_following(una, ref)
    assert [n for n in notices(hub, "una") if "Check it" in n["title"]]             # still told


# -------------------------------------------------------------------------------- work opens on the record page
def test_every_link_to_work_opens_its_records_work_tab_with_that_work_expanded(yard):  # noqa: F811
    hub, ids = yard
    app = App(hub, dev=True)
    item = queued(hub, ids)
    run = hub.engine.run(item["run_id"])
    ref = run["record"]
    want = f"{app.record_href(ref)}?tab=work#work-{run['item']}"
    assert app.run_href(run) == want and app.run_href(run["id"]) == want
    code, head, _ = get(app, f"/items/{item['id']}", "bo")
    assert (code, head["Location"]) == (303, want)
    code, head, _ = get(app, f"/runs/{run['id']}", "bo")
    assert (code, head["Location"]) == (303, want)
    for path in ("/board", "/"):                                # a board's card and Your work's row point at the record
        page = get(app, path, "bo")[2]
        assert f'href="{want}"' in page.replace("&amp;", "&") or f"?tab=work#work-{run['item']}" in page, path
    tab = get(app, f"{app.record_href(ref)}?tab=work", "bo")[2]
    assert f'<details class="work-row" id="work-{run["item"]}" ' in tab
    assert "Estimate the job" in tab and "Do it: it is at the top of this page" in tab


def test_an_item_page_that_stays_is_one_column_with_its_details_under_it(yard):  # noqa: F811
    hub, ids = yard
    item = queued(hub, ids)
    hub.engine.take_over(hub.member("una"), item["id"], "Bo has the boat", to="bo")
    notice = notices(hub, "bo")[-1]                              # a notice has no work page on a record: its own stays
    app = App(hub, dev=True)
    code, _, page = get(app, f"/items/{notice['id']}", "bo")
    assert code == 200 and 'class="issue wide"' in page and "Bo has the boat" in page


# -------------------------------------------------------------------------------- Home
def test_home_lists_the_records_a_person_follows_and_has_opened_lately(yard):  # noqa: F811
    hub, ids = yard
    app = App(hub, dev=True)
    una = hub.member("una")
    ref = f"Job/{ids['Job']}"
    led = lambda who: get(app, "/", who)[2].partition('id="home-led"')[2].partition("</section>")[0]  # noqa: E731
    assert not led("una")
    following_of(hub).follow(una, ref)
    assert "Records you lead or follow" in led("una") and "You follow it" in led("una") and "Replace the bilge pump" in led("una")
    following_of(hub).follow(hub.member("mel"), ref)
    assert "Replace the bilge pump" in get(app, "/", "mel")[2] and not led("mel")   # mel has it: in their work above, once
    get(app, app.record_href(f"Haulout/{ids['Haulout']}"), "mel")                  # opening one
    page = get(app, "/", "mel")[2]
    assert "<h2 id=\"home-recent\">Recent</h2>" in page


def test_a_new_organization_is_offered_a_get_set_up_card_and_the_yard_is_not(yard):  # noqa: F811
    hub, _ = yard
    app = App(hub, dev=True)
    assert "Get set up" not in get(app, "/", "una")[2]          # the yard has people, records and work
    assert app._get_set_up(hub.member("una")) == ""
    from conftest import snapshot_hub
    bare = snapshot_hub("work_handoff:bare", NEUTRAL, lambda h: h.install(NEUTRAL))
    for who in ("finn", "mel", "bo"):
        bare.db.members.set(who, {"status": "disabled"})
    page = get(App(bare, dev=True), "/", "una")[2]
    assert "Get set up" in page and 'href="/team/new?kind=person"' in page
    assert app._get_set_up(hub.member("mel")) == ""             # and only whoever may set it up is shown it


# -------------------------------------------------------------------------------- one submit answers the task and moves
def _file(hub):
    """The file a document needs before it is sent for review (a document is its file)."""
    from conftest import M
    return hub.add_file(M(hub, "rana"), "Document", b"The procedure, step by step.", "procedure.txt", "text/plain")


def _step_asks(hub, monkeypatch, *extra):
    """The revise step of document control asks one more thing of its own (the move itself asks the document's change
    summary): each of ``extra`` is a field of it, as the step's form shows it."""
    real = hub.engine.fields_for

    def fields_for(step, run, *a, **k):
        got = real(step, run, *a, **k)
        return [*got, *({**got[0], **x} for x in extra)] if step.id == "revise" else got
    monkeypatch.setattr(hub.engine, "fields_for", fields_for)


NOTE = {"name": "note", "label": "What changed", "type": "text", "required": False}


def test_sending_a_document_for_review_asks_what_changed_in_the_same_dialog_and_one_submit_does_both(dms, monkeypatch):
    from conftest import M, make_doc
    from test_module_workflows import open_run
    hub = dms
    _step_asks(hub, monkeypatch, NOTE)
    rana = M(hub, "rana")
    d = make_doc(hub, rana, {"title": "Mooring procedure", "words": "Tie up fore and aft.", "keeper": "rana", "file": _file(hub)})
    ref = f"Document/{d['id']}"
    run = open_run(hub, "dms-document", ref)
    app = App(hub, dev=True)
    code, _, page = get(app, f"/records/Document/{d['id']}/move?to=review", "rana")
    assert code == 200 and 'name="task:note"' in page and "What changed" in page
    code, _, again = post(app, f"/records/Document/{d['id']}/move", "rana", to="review", _screen="1",
                        **{"task:note": "Fore and aft lines", "assign:dms-document/approve": "amara"})
    assert code == 303, again
    assert hub.records.read("Document", d["id"])["status"] == "review"
    assert hub.engine.run(run["id"])["steps"]["revise"]["state"] == "done"
    assert hub.engine.run(run["id"])["ctx"]["revise"]["note"] == "Fore and aft lines"


def test_the_move_dialog_keeps_what_was_typed_when_a_pick_is_missing(dms, monkeypatch):
    from conftest import M, make_doc
    from test_module_workflows import open_run
    hub = dms
    _step_asks(hub, monkeypatch, NOTE)
    d = make_doc(hub, M(hub, "rana"), {"title": "Haul-out procedure", "words": "Chock the keel.", "keeper": "rana", "file": _file(hub)})
    open_run(hub, "dms-document", f"Document/{d['id']}")
    app = App(hub, dev=True)
    code, _, page = post(app, f"/records/Document/{d['id']}/move", "rana", to="review", _screen="1", **{"task:note": "Chocks added"})
    assert code == 422 and "Chocks added" in page and 'name="assign:dms-document/approve"' in page
    assert hub.records.read("Document", d["id"])["status"] == "draft"


# -------------------------------------------------------------------------------- the reviewers' fixes
RELAY = LOOP.replace('id = "loop"', 'id = "relay"', 1).replace('assign_to = "bo"', 'assign_to = "bo"\nreassign_by = ["dock-office"]', 1)


def _relay(hub):
    """A step bo holds that only the dock office gives to someone else (``reassign_by``); una leads the yard and does not."""
    una, finn, mel = hub.member("una"), hub.member("finn"), hub.member("mel")
    hub._create_member(una, {"id": "cam", "kind": "person", "name": "Cam Rafuse", "roles": ["shipwright"]})
    p = hub.propose_workflow(una, RELAY, "relay")
    hub.approve_workflow(finn, "relay", p["version"])
    set_access(hub, "relay", start=["dock-office"], by="una", approved_by="finn",
               exits={"written": ["shipwright"], "ok": ["yard-lead"], "back": ["yard-lead"]})
    holder = hub.records.search("Holder", limit=1)[0]["id"]
    run = hub.engine.start(mel, "relay", record=f"Holder/{holder}")
    return run, item_for(hub, run, "draft")


def test_switching_someone_off_names_a_person_only_for_work_the_one_switching_them_off_may_reassign(yard):  # noqa: F811
    import json
    hub, _ = yard
    una = hub.member("una")
    run, iid = _relay(hub)
    assert not hub.engine.may_reassign(una, hub.engine.item(iid))
    app = App(hub, dev=True)
    page = get(app, "/team/bo")[2]                                # the form offers no person, and says where it goes
    assert f'<select id="work-{iid}"' not in page and "Give it to Cam Rafuse" not in page
    assert "Goes back to the queue" in page and f'name="work:{iid}" value="queue"' in page
    code, _, body = app.handle("GET", "/api/members/bo/dependents", as_("una"), b"")
    piece = json.loads(body)["work"][0]
    assert piece["may_name"] is False and piece["people"] == []
    asked = {**as_("una"), "content-type": "application/json"}
    code, _, body = app.handle("POST", "/api/members/bo/status", asked,
                               json.dumps({"status": "disabled", "reason": "left", "work": {iid: "cam"}}).encode())
    said = json.loads(body.decode())["error"]
    assert code >= 400 and "Write it up" in said and "may not reassign" in said and "dock office" in said.lower()
    assert hub.member("bo")["status"] == "active" and hub.engine.item(iid)["assignee"] == "bo"
    with pytest.raises(Invalid):                                  # asking a second policy owner to switch them off, the same
        hub.request_switch_off(una, "bo", "left", work={iid: "cam"})
    hub.set_status(una, "bo", "disabled", "left")                 # named: the queue, as it always was
    got = hub.engine.item(iid)
    assert got["assignee"] is None and got["status"] == "open"


def test_a_pick_the_approver_may_not_make_goes_back_to_the_queue_when_the_switch_off_is_approved(yard):  # noqa: F811
    hub, _ = yard
    una = hub.member("una")
    run, iid = _relay(hub)
    hub.engine.take_over(hub.member("mel"), iid, "Cam can", to="cam")    # the dock office may: it is cam's now
    assert hub.engine.item(iid)["assignee"] == "cam"
    plan = hub._work_plan(hub.member("cam"), {iid: "bo"}, actor=una, strict=False)
    assert plan == {iid: "queue"}                                 # una may not name a person for it: the queue


NOTE_FIELD = {"name": "note", "label": "What changed", "type": "text", "required": False}


def _move_to_review(hub, who="rana", **answer):
    from conftest import M, make_doc
    d = make_doc(hub, M(hub, "rana"), {"title": "Slipway procedure", "words": "Wedge the cradle.", "keeper": "rana", "file": _file(hub)})
    ref = f"Document/{d['id']}"
    return ref, lambda: hub.move_record(M(hub, who), ref, "review", {}, answer=answer,
                                        assign={"dms-document/approve": "amara"}, assign_required=True)


def test_a_move_that_does_the_step_is_refused_when_a_field_it_requires_is_empty_and_nothing_changes(dms, monkeypatch):
    from test_module_workflows import open_run, step_state
    hub = dms
    _step_asks(hub, monkeypatch, {**NOTE, "required": True})
    ref, move = _move_to_review(hub, note="")
    run = open_run(hub, "dms-document", ref)
    with pytest.raises(Invalid, match="What changed is required"):
        move()
    assert hub.records.read(*ref.split("/", 1))["status"] == "draft" and step_state(hub, run, "revise") == "active"
    app = App(hub, dev=True)                                      # on its page: the dialog again, what was typed kept
    code, _, page = post(app, f"/records/{ref}/move", "rana", to="review", _screen="1",
                         **{"task:note": "", "assign:dms-document/approve": "amara"})
    assert code == 422 and "What changed is required" in page and 'name="task:note"' in page
    assert hub.records.read(*ref.split("/", 1))["status"] == "draft" and step_state(hub, run, "revise") == "active"


def test_a_move_that_does_the_step_refuses_a_value_the_field_does_not_take(dms, monkeypatch):
    from test_module_workflows import open_run, step_state
    hub = dms
    _step_asks(hub, monkeypatch, {**NOTE, "type": "choice", "choices": ["minor", "major"]})
    ref, move = _move_to_review(hub, note="huge")
    run = open_run(hub, "dms-document", ref)
    with pytest.raises(Invalid, match="not one of the allowed values"):
        move()
    assert hub.records.read(*ref.split("/", 1))["status"] == "draft" and step_state(hub, run, "revise") == "active"
    _, ok = _move_to_review(hub, note="minor")
    ref2, ok = _move_to_review(hub, note="minor")
    ok()
    assert hub.engine.run(open_run(hub, "dms-document", ref2)["id"])["ctx"]["revise"]["note"] == "minor"


def test_a_move_that_does_the_step_takes_no_outcome_and_no_field_the_step_does_not_ask(dms, monkeypatch):
    from test_module_workflows import open_run
    hub = dms
    _step_asks(hub, monkeypatch, NOTE, {"name": "outcome", "label": "Outcome", "type": "text"})
    ref, move = _move_to_review(hub, note="Wedges added", outcome="approve", hacked="yes")
    run = open_run(hub, "dms-document", ref)
    move()
    ctx = hub.engine.run(run["id"])["ctx"]["revise"]
    assert ctx["note"] == "Wedges added" and "outcome" not in ctx and "hacked" not in ctx


def test_an_answer_given_with_a_move_is_for_that_records_steps_alone(yard):  # noqa: F811
    hub, _ = yard
    eng = hub.engine
    with eng.answering({"note": "Wedges added"}, "Document/a"):
        assert eng.answer_for({"record": "Document/a"}) == {"note": "Wedges added"}
        assert eng.answer_for({"record": "Document/b"}) == {}      # another record's step moved in the same transaction
    assert eng.answer_for({"record": "Document/a"}) == {}


def test_the_work_tab_does_not_name_a_wait_the_member_may_not_see(yard, monkeypatch):  # noqa: F811
    hub, ids = yard
    app = App(hub, dev=True)
    item = queued(hub, ids)
    ref = hub.engine.run(item["run_id"])["record"]
    hub.db.items.set(item["id"], {"status": "waiting", "waiting": "waiting: Secret clearance"})

    def row(who):
        page = get(app, f"{app.record_href(ref)}?tab=work", who)[2]
        return page[page.index('<details class="work-row"'):].split("</details>")[0]
    assert "Secret clearance" in row("una")
    monkeypatch.setattr(App, "may_see_item", lambda self, me, item, run, reach=None: False)
    hidden = row("una")
    assert "Secret clearance" not in hidden and "Waiting at a step you may not see" in hidden


def test_the_switch_off_screen_names_work_by_the_title_its_reader_may_see(yard, monkeypatch):  # noqa: F811
    import json
    hub, ids = yard
    iid = _bo_holds_work(hub, ids)
    una = hub.member("una")
    run = hub.engine.run(hub.engine.item(iid)["run_id"])
    assert hub.switch_off_work("bo", una)[0]["about"] == hub.run_title(una, run)
    monkeypatch.setattr(type(hub), "run_title", lambda self, member, run, reach=None: f"as {member['id']} may read it")
    assert hub.switch_off_work("bo", una)[0]["about"] == "as una may read it"
    app = App(hub, dev=True)
    assert "as una may read it" in get(app, "/team/bo")[2]
    code, _, body = app.handle("GET", "/api/members/bo/dependents", as_("una"), b"")
    assert json.loads(body)["work"][0]["about"] == "as una may read it"


def test_the_switch_off_screen_builds_each_persons_reach_once_for_all_their_work(yard, monkeypatch):  # noqa: F811
    hub, ids = yard
    _bo_holds_work(hub, ids)
    _loop_run, _ = _loop(hub)                                     # a second piece, assigned to bo
    una = hub.member("una")
    assert len(hub.switch_off_work("bo", una)) == 2
    built: list[str] = []
    real = hub.reach
    monkeypatch.setattr(hub, "reach", lambda m, *a, **k: (built.append(m["id"]), real(m, *a, **k))[1])
    hub.switch_off_work("bo", una)
    assert built and max(built.count(who) for who in set(built)) == 1


def test_a_follow_made_by_giving_work_is_on_the_track_as_made_by_whoever_gave_it(yard):  # noqa: F811
    hub, _ = yard
    eng = hub.engine
    bo, una = hub.member("bo"), hub.member("una")
    run, _ref = _loop(hub)                                        # the workflow gave bo the first step
    eng.complete(bo, item_for(hub, run, "draft"), {"text": "Rudder fitted"}, assign={"loop/check-it": "una"})
    follows = lambda who: [ev for ev in hub.db.events.find({"action": "follow.added", "data.member": who})]  # noqa: E731
    assert [(ev["actor"], ev["data"]["how"]) for ev in follows("una")] == [("bo", "assigned")]
    assert [ev["actor"].split("@")[0] for ev in follows("bo")] == ["workflow:loop"]
    assert follows("bo")[0]["actor_kind"] == "automation"


def test_home_lists_the_record_someone_leads_in_a_type_with_hundreds_of_records(dms):
    from conftest import M, a_document_space
    hub = dms
    rana, amara = M(hub, "rana"), M(hub, "amara")
    space = {"owned_by": {"reference": a_document_space(hub)}, "start_workflow": False}
    mine = hub.create_record(rana, "Document", {"title": "Rana's oldest procedure", "keeper": "rana",
                                                **{k: v for k, v in space.items() if k != "start_workflow"}},
                             start_workflow=False)
    for n in range(205):                                          # newer, and kept by someone else
        hub.create_record(amara, "Document", {"title": f"Procedure {n}", "keeper": "amara",
                                              **{k: v for k, v in space.items() if k != "start_workflow"}},
                          start_workflow=False)
    app = App(hub, dev=True)
    work, _, rest = get(app, "/", "rana")[2].partition('id="home-')
    assert "Rana&#x27;s oldest procedure" in work and "Rana&#x27;s oldest procedure" not in rest   # rana has it: in their work, once
    # and among what someone leads that no work above is about
    led = app._home_records(rana)
    assert "Records you lead or follow" in led and "Rana&#x27;s oldest procedure" in led and "You lead it" in led
    amaras = app._home_records(amara)
    assert amaras.count("You lead it") == app.HOME_RECORDS and "oldest procedure" not in amaras   # the cap holds
