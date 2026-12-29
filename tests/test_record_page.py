"""The record's own page is where its work is done, as an issue is in a tracker: its state beside the title, the
moves the member may make (a move that asks for something on its transition screen), the step it is at, cancelling
it, and its steps told in its history. A run's page is only for work about no record; every link to work about a
record opens the record."""

import html
import json
import re
import urllib.parse

import pytest

from conftest import M, follow_up_run, give_workflow_to, item_for, visit_run
from nova import remarks, schema
from nova.web.server import App
from test_rules import PAPER, _in_force, _jobs
from test_web import _ellen, addr, call, follow, passphrase, server, token  # noqa: F401 - server is a fixture


def _strip(page):
    """The workflow strip of a record's page: its stages, the work waiting, the other moves."""
    return page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]


def _ringed(page):
    """The words of the state the workflow strip rings as the record's own."""
    now = _strip(page).split('class="wfs-now"', 1)[1].split("</li>", 1)[0]
    return re.search(r'<span class="wfs-ring"><span class="loz[^"]*">([^<]*)</span>', now).group(1)


def _job(hub, title="Fix the autoclave"):
    _jobs(hub, walked=False)
    rec = hub.create_record(M(hub, "amara"), "Job", {"title": title})
    return f"Job/{rec['id']}"


def test_a_move_that_asks_opens_its_screen_with_the_fields_the_required_marked_and_what_was_typed_kept(hub, server):
    ref = _job(hub)
    amara = token(hub, "amara")
    url = f"/records/{ref}"
    code, _ = call(server, "POST", f"{url}/move", amara, form={"to": "doing"})  # asks nothing: made at once
    assert code == 303 and hub.records.read(*ref.split("/"))["status"] == "doing"
    page = call(server, "GET", url, amara)[1]
    assert _ringed(page) == "Doing"  # its state, the one the workflow strip rings
    moves = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    assert f'href="{url}/move?to=done" data-modal>Finish…</a>' in moves  # it asks: its screen first
    code, screen = call(server, "GET", f"{url}/move?to=done", amara)
    assert code == 200 and 'name="outcome"' in screen and 'name="hours"' in screen
    outcome = screen.split('name="outcome"', 1)[0].rsplit("<label", 1)[1]
    assert "Outcome" in outcome and ("required" in screen.split('name="outcome"', 1)[1].split(">", 1)[0]
                                     or "*" in outcome)
    # refused (the required one left empty): the same screen, saying why, with what was typed kept, nothing moved
    code, again = call(server, "POST", f"{url}/move", amara, form={"to": "done", "hours": "3", "_screen": "1"})
    assert code == 422 and 'role="alert"' in again and "Outcome" in again and 'value="3"' in again
    assert hub.records.read(*ref.split("/"))["status"] == "doing"
    code, _ = call(server, "POST", f"{url}/move", amara, form={"to": "done", "outcome": "New seal", "hours": "3",
                                                                "_screen": "1"})
    rec = hub.records.read(*ref.split("/"))
    assert code == 303 and rec["status"] == "done" and rec["outcome"] == "New seal"


def test_a_signed_move_says_what_is_signed_and_takes_the_signers_confirmation(hub, server):
    ref = _job(hub)
    amara = M(hub, "amara")
    hub.move_record(amara, ref, "doing")
    hub.move_record(amara, ref, "done", {"outcome": "Done"})
    tok, words = token(hub, "amara"), passphrase(hub, "amara")
    url = f"/records/{ref}"
    screen = call(server, "GET", f"{url}/move?to=approved", tok)[1]
    assert "“Approved”" in screen and 'name="_sign_ok"' in screen and 'name="_seen"' in screen
    seen = re.search(r'name="_seen" value="([^"]+)"', screen).group(1)
    code, page = call(server, "POST", f"{url}/move", tok, form={"to": "approved", "_screen": "1", "_seen": seen,
                                                                 "_comment": "Checked the log"})
    assert code == 422 and "Tick that you have read it" in page and "Checked the log" in page  # the comment kept
    code, page = call(server, "POST", f"{url}/move", tok, form={"to": "approved", "_screen": "1", "_seen": seen,
                                                                 "_sign_ok": "1", "passphrase": "wrong words",
                                                                 "_comment": "Checked the log"})
    assert code in (403, 422) and 'role="alert"' in page and "Checked the log" in page
    assert hub.records.read(*ref.split("/"))["status"] == "done"
    code, _ = call(server, "POST", f"{url}/move", tok, form={"to": "approved", "_screen": "1", "_seen": seen,
                                                              "_sign_ok": "1", "passphrase": words})
    assert code == 303 and hub.records.read(*ref.split("/"))["status"] == "approved"
    assert [s["meaning"] for s in hub.signatures(amara, ref)] == ["Approved"]
    hist = call(server, "GET", f"{url}?tab=history", tok)[1]
    said = html.unescape(re.sub(r"<[^>]+>", " ", hist))
    assert "Signed “Approved”" in said and "Amara Okafor, covers version" in said   # a row of its own: who, and what it covers


def test_the_sign_tab_leaves_out_a_meaning_its_not_by_keeps_you_from_and_says_why(hub, server):
    _in_force(hub, PAPER)
    rec = hub.create_record(M(hub, "jo"), "Paper", {"title": "A-1", "prepared_by": "liam", "team": ["noor"]})
    url = f"/records/Paper/{rec['id']}?tab=signatures"
    page = html.unescape(call(server, "GET", url, token(hub, "liam"))[1])
    assert "You do not sign it “Reviewed”: whoever prepared it does not also do this." in page
    assert 'value="Reviewed"' not in page and 'value="Seen"' in page  # what they may sign is still offered
    page = html.unescape(call(server, "GET", url, token(hub, "amara"))[1])
    assert 'value="Reviewed"' in page and "You do not sign it" not in page


def test_a_run_about_a_record_opens_the_record_and_one_about_none_keeps_its_page(hub, server):
    run = visit_run(hub)
    amara = token(hub, "amara")
    code, _ = call(server, "GET", f"/runs/{run['id']}", amara)
    assert code == 303
    code, page = follow(server, f"/runs/{run['id']}", amara)
    assert code == 200 and 'id="work"' in page
    from nova.web.server import App
    app = App(hub, dev=False)
    assert app.run_href(run) == f"{app.record_href(run['record'])}?tab=work#work-{run['item']}"
    assert app.run_href({"id": "run-x"}) == "/runs/run-x"
    hub.db.runs.update({"_id": run["id"]}, {"$set": {"record": None}})  # work about no record
    code, page = call(server, "GET", f"/runs/{run['id']}", amara)
    assert code == 200 and "run-head" in page


def test_no_page_links_work_about_a_record_to_the_run(hub, server):
    run = visit_run(hub)
    pid = run["subject"].split("/")[1]
    for who in ("amara", "jo", "rana"):
        tok = token(hub, who)
        for path in ("/", "/board", f"/customers/{pid}", f"/records/{run['record']}", "/schedule",
                     "/search?q=" + urllib.parse.quote("Priya")):
            code, page = call(server, "GET", path, tok)
            if code != 200:
                continue
            assert not re.search(r'href="/runs/run-', page), (who, path)
    api = call(server, "GET", f"/api/runs/{run['id']}", token(hub, "amara"))[1]
    assert f'"href": "{addr(hub, run["record"])}?tab=work#work-item-' in api.replace('":"', '": "')  # its work is a tab of the record


def test_the_history_tells_the_steps_and_folds_what_the_member_may_not_read(hub, server):
    run = visit_run(hub)
    url = f"/records/{run['record']}?tab=history&hv=stages"
    page = call(server, "GET", url, token(hub, "amara"))[1]
    journey = html.unescape(page.split('<section id="journey"', 1)[1].split("</section>", 1)[0])
    assert 'class="jr-strip"' in journey and journey.count('<li class="jr-stage') >= 3  # nested by stage
    assert "<b>End the visit</b>" in journey and "done" in journey
    assert 'class="jr-move jr-edge jr-done"' in journey  # a move along its workflow's edge, with what it ran
    jo = call(server, "GET", url, token(hub, "jo"))[1]
    shown = jo.split('<section id="journey"', 1)[1].split("</section>", 1)[0]
    assert "not shown to you" in shown and "Draft the note" not in shown  # a service step, folded to one line
    assert shown.count('<li class="jr-stage') == journey.count('<li class="jr-stage')  # where it went is its own


def test_work_is_cancelled_from_the_record_and_a_refusal_says_why_there(hub, server):
    run = hub.engine.start(M(hub, "jo"), "workshop-appointment-request", record=_ellen(hub),
                           inputs={"reason": "a form for my employer", "kind": "forms", "urgency": "routine"})
    run = hub.engine.run(run["id"])
    back = addr(hub, run['record']) + "#work"
    page = call(server, "GET", back.split("#")[0] + "?tab=work", token(hub, "jo"))[1]  # on its Work tab
    cancel = page.split('class="cancel-work"', 1)[1].split("</details>", 1)[0]
    assert f'action="/runs/{run["id"]}/cancel"' in cancel and f'name="_back" value="{back}"' in cancel
    refuser = next((m for m in ("sam", "noor", "liam")
                    if hub.engine.cancel_refusal(M(hub, m), run)), None)
    assert refuser
    if refuser:  # someone the work is not theirs to cancel: the record's page again, saying why
        code, page = call(server, "POST", f"/runs/{run['id']}/cancel", token(hub, refuser),
                          form={"reason": "not needed", "_back": back})
        assert code == 403 and "You may not cancel it" in page and 'id="work"' in page
        assert hub.engine.run(run["id"])["status"] == "running"
    code, _ = call(server, "POST", f"/runs/{run['id']}/cancel", token(hub, "jo"),
                   form={"reason": "booked by phone", "_back": back})
    assert code == 303 and hub.engine.run(run["id"])["status"] == "cancelled"


def test_a_step_is_done_on_the_record_and_its_verbs_return_there(hub, server):
    run = hub.engine.start(M(hub, "jo"), "workshop-appointment-request", record=_ellen(hub),
                           inputs={"reason": "a form for my employer", "kind": "forms", "urgency": "routine"})
    run = hub.engine.run(run["id"])
    iid = item_for(hub, run, "propose")
    back = addr(hub, run['record']) + "#work"
    page = call(server, "GET", back.split("#")[0], token(hub, "jo"))[1]
    step = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]            # "Assign to me", where the strip says whom it waits for
    assert f'action="/items/{iid}/claim"' in step and f'name="_back" value="{back}"' in step
    code, _ = call(server, "POST", f"/items/{iid}/claim", token(hub, "jo"), form={"_back": back})
    assert code == 303 and hub.engine.item(iid)["status"] == "claimed"


def test_a_visits_path_leads_to_its_customers_visits_and_its_move_screen_names_the_customer(hub, server):
    run = visit_run(hub)
    pid = run["subject"].split("/")[1]
    amara = token(hub, "amara")
    page = call(server, "GET", f"/records/{run['record']}", amara)[1]
    crumbs = page.split('class="crumbs"', 1)[1].split("</nav>", 1)[0] if 'class="crumbs"' in page else \
        page.split("aria-label=\"Breadcrumb\"", 1)[1].split("</nav>", 1)[0]
    assert f'href="/customers/{pid}#part-Visit"' in crumbs and "Records" not in crumbs
    assert f'<a class="rl-name" href="/customers/{pid}">' in page                    # whom it is about is said once, under the title
    screen = call(server, "GET", f"/records/{run['record']}/move?to=entered-in-error", amara)[1]
    crumbs = screen.split('class="crumbs"', 1)[1].split("</nav>", 1)[0] if 'class="crumbs"' in screen else \
        screen.split("aria-label=\"Breadcrumb\"", 1)[1].split("</nav>", 1)[0]
    assert f'href="/customers/{pid}"' in crumbs and f'href="/records/{run["record"]}"' in crumbs


def test_visits_are_listed_in_time_order_with_a_today_filter(hub, server):
    tok = token(hub, "jo")
    page = call(server, "GET", "/records/Visit", tok)[1]
    assert 'href="/records/Visit?when=today"' in page and "All, latest first" in page
    code, today = call(server, "GET", "/records/Visit?when=today", tok)
    assert code == 200 and 'aria-current=page>Today' in today
    day = hub.engine.now().date()
    shown = re.findall(r"<time datetime=\"(\d{4}-\d\d-\d\d)", today.split("<table", 1)[-1])
    assert all(d == day.isoformat() for d in shown)


def test_a_customers_meter_results_and_parts_orders_are_sections_of_their_chart(hub, server):
    pid = _ellen(hub).split("/")[1]
    page = call(server, "GET", f"/customers/{pid}", token(hub, "amara"))[1]
    # readings and parts orders are parts of the customer (Customer > Readings > Reading)
    for t in ("Reading", "PartsOrder"):
        assert page.count(f'id="part-{t}"') == 1 and f'id="link-{t}"' not in page
    own = page.split('class="subnav owner-rail"', 1)[1].split("</nav>", 1)[0].split('<div class="sec">Linked here', 1)[0]
    assert 'href="#part-Reading"' in own and 'href="#part-PartsOrder"' in own


def test_a_meter_result_is_under_its_customer_in_its_crumbs(hub, server):
    pid = _ellen(hub).split("/")[1]
    meter = next(o for o in hub.records.search("Reading", limit=None)
               if (o.get("subject") or {}).get("reference") == f"Customer/{pid}")
    page = call(server, "GET", f"/records/Reading/{meter['id']}", token(hub, "amara"))[1]
    crumbs = page.split('class="crumbs"', 1)[1].split("</nav>", 1)[0]
    assert re.findall(r">([^<>]+)</a>", crumbs) == ["Readings", hub.key_of(f"Reading/{meter['id']}")]
    assert f'href="/customers/{pid}#part-Reading"' in crumbs and f'<a class="rl-name" href="/customers/{pid}">' in page


def test_on_the_record_a_decision_leads_its_step_before_the_request_it_is_about(worked, server):
    hub = worked
    run = next(r for r in hub.engine.runs(limit=1000) if r["workflow_id"] == "workshop-parts-reorder"
               and r["steps"].get("decide", {}).get("state") == "active")
    page = call(server, "GET", f"/records/{run['record']}", token(hub, "amara"))[1]
    strip = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    assert "<h2>Decide</h2>" not in page and "Each opens what that decision signs" not in page  # the strip carries it
    assert "decide?outcome=" in strip
    step = page.split('class="rw-step"', 1)[1]
    assert "decide?outcome=" not in step  # the buttons are not in the box below the strip
    assert "<h2>The request</h2>" in step and step.index("<h2>The request</h2>") < step.index("What this step reads")
    # the request's own status is where its reorder is, said in the workflow's words and tone
    assert hub.records.read(*run["record"].split("/", 1))["status"] == "deciding" and run.get("at") is None
    head = page.split('class="wf-strip"', 1)[0]
    assert _ringed(page) == "To decide" and ">Draft</span>" not in strip + head


def test_a_long_parts_section_shows_the_latest_fifty_and_lists_every_one(hub, server):
    pid = _ellen(hub).split("/")[1]
    ref = f"Customer/{pid}"
    amara = M(hub, "amara")
    have = [o for o in hub.records.search("Reading", limit=None) if (o.get("subject") or {}).get("reference") == ref]
    tmpl = {k: v for k, v in have[0].items() if k not in ("id", "meta", "review")}
    for _ in range(51 - len(have)):
        hub.create_record(amara, "Reading", {**tmpl, "status": "final", "subject": {"reference": ref}})
    tok = token(hub, "amara")
    page = call(server, "GET", f"/customers/{pid}", tok)[1]
    q = urllib.parse.quote(ref, safe="")
    section = page.split('id="part-Reading"', 1)[1].split("</section>", 1)[0]
    assert f'href="/records/Reading?linked={q}">Show all ' in section
    code, all_ = call(server, "GET", f"/records/Reading?linked={q}", tok)
    assert code == 200 and all_.count('<tr><td class="key">') >= 51  # a row each, its key first


def test_a_decision_on_the_record_is_a_button_per_outcome_each_opening_its_own_dialog(hub, server):
    """On the record's page each outcome of a decision is a button, like a move. Each opens a dialog for that outcome
    alone: the sentence it signs, what it sets going (booking a visit books one; filing it normal tells the customer),
    a comment and the signature. Deciding from it moves the work on and comes back to the record."""
    from tests.workshop_shapes import LAB, _pat
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={**LAB, "value": "131", "flag": "abnormal"})
    hub.engine.complete(M(hub, "service-admin-agent"), item_for(hub, run, "sort"),
                        {"category": "abnormal", "rationale": "low"})
    ref = hub.engine.run(run["id"])["record"]
    tok = token(hub, "amara")
    page = call(server, "GET", f"/records/{ref}", tok)[1]
    strip = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]  # the buttons are up in the workflow strip
    assert 'name="outcome"' not in page.split('class="wf-strip"', 1)[1]  # no radios on the record: a button each
    iid = item_for(hub, run, "review")
    assert f'href="/items/{iid}/decide?outcome=file-normal' not in strip  # an edge not offered: it is abnormal
    for o in ("no-action-needed", "call-customer", "book-visit"):
        assert f'href="/items/{iid}/decide?outcome={o}' in strip
    code, book = call(server, "GET", f"/items/{iid}/decide?outcome=book-visit", tok)
    assert code == 200 and "data-modal-body" in book and "Book a visit" in book and "Tell the customer" not in book
    assert "I have reviewed this result" in book and 'name="outcome" value="book-visit"' in book
    code, fine = call(server, "GET", f"/items/{iid}/decide?outcome=no-action-needed", tok)
    assert "Tell the customer their result was reviewed" in fine and "Book a visit" not in fine
    assert call(server, "GET", f"/items/{iid}/decide?outcome=launch", tok)[0] == 422
    seen = re.search(r'name="seen" value="([0-9a-f]+)"', book).group(1)
    form = {"outcome": "book-visit", "comment": "talk it over", "seen": seen, "_dialog": "1",
            "_back": f"/records/{ref}#work"}
    code, again = call(server, "POST", f"/items/{iid}/decide", tok, form=form)  # signing asks for the passphrase
    assert code == 403 and "data-modal-body" in again and ">talk it over</textarea>" in again
    assert 'name="outcome" value="book-visit"' in again
    words = passphrase(hub, "amara")
    code, _ = call(server, "POST", f"/items/{iid}/decide", tok, form={**form, "passphrase": words})
    assert code in (200, 303) and hub.engine.item(iid)["status"] == "done"


def test_a_call_to_the_customer_ends_with_a_button_per_outcome_each_opening_its_dialog(hub, server):
    """A task leads its step as a decision does: on the record's page, a button for each way it can end (a call:
    the customer reached, or not), each opening a dialog with the step's fields and what that ending sets going; no
    answer form trails under what the step reads. Not reached goes to a technician; refused, the dialog comes back
    with what was typed."""
    from tests.workshop_shapes import LAB, _pat
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={**LAB, "value": "131", "flag": "abnormal"})
    hub.engine.complete(M(hub, "service-admin-agent"), item_for(hub, run, "sort"),
                        {"category": "abnormal", "rationale": "low"})
    amara = M(hub, "amara")
    flagged = item_for(hub, run, "review")
    hub.engine.decide(amara, flagged, "call-customer", "", seen=hub.engine.shown_digest(amara, flagged))
    run = follow_up_run(hub, run)  # the call is the follow-up's: a record of its own
    ref = run["record"]
    iid = item_for(hub, run, "call")
    tok = token(hub, "noor")
    page = call(server, "GET", f"/records/{ref}", tok)[1]
    strip = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    step = page.split('class="rw-step"', 1)[1]
    assert "Your answer" not in page and 'name="notes"' not in step  # the fields are in the dialogs
    assert 'class="rw-moves"' not in page and "<h2>Do it</h2>" not in page  # the buttons are in the strip
    assert f'href="/items/{iid}/answer?outcome=customer-reached' in strip and ">Customer reached…<" in strip
    assert f'href="/items/{iid}/answer?outcome=could-not-reach' in strip and ">Could not reach…<" in strip
    assert f"/items/{iid}/answer" not in step  # and not in the box below it
    code, dlg = call(server, "GET", f"/items/{iid}/answer?outcome=could-not-reach", tok)
    assert code == 200 and "data-modal-body" in dlg and 'name="notes"' in dlg
    assert 'name="outcome" value="could-not-reach"' in dlg and "could not be reached" in dlg  # what follows
    assert call(server, "GET", f"/items/{iid}/answer?outcome=gone-fishing", tok)[0] == 422
    form = {"outcome": "could-not-reach", "_dialog": "1", "_back": f"/records/{ref}#work"}
    code, again = call(server, "POST", f"/items/{iid}/complete", tok, form=form)  # notes are required
    assert code == 422 and "data-modal-body" in again and 'name="outcome" value="could-not-reach"' in again
    # who does the work it sets going is chosen in the dialog, one person each (here: the technician's follow-up)
    needs = hub.engine.assignments_needed(hub.engine.run(run["id"]), hub.engine.step_of(hub.engine.item(iid))[2],
                                          "could-not-reach")
    assert needs and all(f'name="assign:{n["key"]}"' in dlg for n in needs)
    form = {**form, **{f"assign:{n['key']}": n["people"][0]["id"] for n in needs}}
    code, _ = call(server, "POST", f"/items/{iid}/complete", tok, form={**form, "notes": "no answer, voicemail"})
    assert code == 303 and hub.engine.item(iid)["output"]["outcome"] == "could-not-reach"
    assert hub.engine.run(run["id"])["steps"]["not-reached"]["state"] == "active"


def test_the_steps_buttons_and_words_are_in_the_workflow_strip_and_stay_on_the_items_own_page(hub, server):
    """The open step the member may do is acted on in the record's workflow strip: its title under Now, each
    button beside the state it leads to (or, leading to none shown, in a group named for the step) and its words as
    a short paragraph under them. The box below keeps what the step is read with. The step's own page keeps its
    "Do it" section and its "About this step" card."""
    from tests.workshop_shapes import LAB, _pat
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={**LAB, "value": "131", "flag": "abnormal"})
    hub.engine.complete(M(hub, "service-admin-agent"), item_for(hub, run, "sort"),
                        {"category": "abnormal", "rationale": "low"})
    amara = M(hub, "amara")
    flagged = item_for(hub, run, "review")
    hub.engine.decide(amara, flagged, "call-customer", "", seen=hub.engine.shown_digest(amara, flagged))
    run = follow_up_run(hub, run)
    ref, iid = run["record"], item_for(hub, run, "call")
    tok = token(hub, "noor")
    page = call(server, "GET", f"/records/{ref}", tok)[1]
    strip = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    now = strip.split('class="wfs-now"', 1)[1].split("</li>", 1)[0]
    assert 'class="wfs-step"' not in now  # the step's title is in the sentence under the strip ("Waiting for ...: <title>"), once
    said = re.sub(r'<p class="wfs-about.*?</p>', "", strip, flags=re.S)  # the step's own words (they may open with its title) are not the title said again
    seen = re.sub(r"<[^>]+>", " ", said)  # what a person reads of the strip: the page's text, with no visually hidden copy of the title
    assert seen.count("Call the customer") == 1, seen  # the step's title shows once, not under the stage, in the sentence and over its buttons
    for o in ("customer-reached", "could-not-reach"):
        assert f'href="/items/{iid}/answer?outcome={o}' in strip
    assert 'class="btn primary"' not in strip  # two ways on, and the workflow marks neither as the main one: both outlined
    assert 'class="wfs-about' in strip  # the step's words, under the buttons
    assert "<h2>About this step</h2>" not in page and f"/items/{iid}/answer" not in page.split('class="rw-step"', 1)[1]
    # the step's own page is as before: its section and its card
    own = App(hub).page_item({"me": M(hub, "noor"), "query": {}, "path": f"/items/{iid}"}, iid)  # (its address goes to the record)
    assert "<h2>Do it</h2>" in own and 'class="rw-moves"' in own and "<h2>About this step</h2>" in own
    assert f'href="/items/{iid}/answer?outcome=customer-reached' in own and "wf-strip" not in own
    assert 'class="wfs-about' not in own


def test_every_outcome_of_the_step_is_in_one_group_named_for_it_whatever_state_it_leads_to(hub, server):
    """The step's ways to end it are together at the right of the strip, in a group named for the step, whether the state each
    leads to is shown ahead or not."""
    from tests.workshop_shapes import LAB, _pat
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={**LAB, "value": "131", "flag": "abnormal"})
    hub.engine.complete(M(hub, "service-admin-agent"), item_for(hub, run, "sort"),
                        {"category": "abnormal", "rationale": "low"})
    amara = M(hub, "amara")
    flagged = item_for(hub, run, "review")
    hub.engine.decide(amara, flagged, "call-customer", "", seen=hub.engine.shown_digest(amara, flagged))
    run = follow_up_run(hub, run)
    ref, iid = run["record"], item_for(hub, run, "call")
    app, me = App(hub), M(hub, "noor")
    rt, rec = hub.record_type(ref.split("/", 1)[0]), hub.records.read(*ref.split("/", 1))
    st = schema.first(rec, rt.lifecycle["path"])
    parts = app.record_work_parts({"me": me}, ref, rt, rec, st, f"/records/{ref}")
    strip = app.workflow_strip(me, ref, rt, rec, st, f"/records/{ref}", parts)
    assert len(parts["act"]["buttons"]) == 2 and strip.count('class="wfs-do"') == 1   # reached and not, side by side
    # a way to a state that is not next, and another way to end it that leads to no state shown (it stays here, or the workflow does not say) are with them
    parts["act"]["buttons"] = [(None, '<a class="btn primary" data-x="stay">Stay…</a>'), ("nowhere-near", '<a class="btn">Far…</a>'), *parts["act"]["buttons"]]
    strip = app.workflow_strip(me, ref, rt, rec, st, f"/records/{ref}", parts)
    group = strip.split('class="wfs-act"', 1)[1].split("</div>", 1)[0]
    assert 'role="group" aria-label="Call the customer"' in group and "<button" not in strip.split("</ol>", 1)[0]
    assert group.count("<a ") == 4 and group.count('data-x="stay"') == strip.count('data-x="stay"') == 1


def test_a_part_is_addressed_under_its_owner_layer_by_layer(hub, server):
    """A part's address is its owner's, then its kind (the pack's plural, as a slug) and its id, to any depth: a
    result is /customers/<id>/readings/<id>, a visit's note /customers/<id>/visits/<id>/notes/<id>. Its own
    address goes there; a part named under a record that does not own it is not found."""
    from tests.workshop_shapes import LAB, _pat
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={**LAB, "value": "131", "flag": "abnormal"})
    ref = hub.engine.run(run["id"])["record"]
    pid = hub.owner_of(hub.records.read(*ref.split("/", 1))).split("/", 1)[1]
    oid = ref.split("/", 1)[1]
    tok = token(hub, "amara")
    nested = f"/customers/{pid}/readings/{oid}"
    import urllib.error
    import urllib.request
    from test_web import opener
    try:
        opener.open(urllib.request.Request(server + f"/records/{ref}", headers={"Authorization": f"Bearer {tok}"}))
        raise AssertionError("its own address is not where it is shown")
    except urllib.error.HTTPError as exc:
        assert exc.code == 303 and exc.headers["Location"] == nested
    code, page = call(server, "GET", nested, tok)
    assert code == 200
    crumbs = page.split('class="crumbs"', 1)[1].split("</nav>", 1)[0]
    assert f'href="/customers/{pid}#part-Reading"' in crumbs and "Readings" in crumbs and "Records" not in crumbs
    # it is read inside its customer: the customer's sections beside it, its own kind marked; its actions nested too
    rail = page.split('class="subnav owner-rail"', 1)[1].split("</nav>", 1)[0]
    assert f'href="/customers/{pid}#part-Visit"' in rail
    assert f'href="/customers/{pid}#part-Reading" aria-current="page"' in rail
    assert f'href="{nested}/export"' in page and f'/records/{ref}/export' not in page
    assert call(server, "GET", f"{nested}/export", tok)[0] == 200
    other = next(p["id"] for p in hub.records.search("Customer", limit=None) if p["id"] != pid)
    assert call(server, "GET", f"/customers/{other}/readings/{oid}", tok)[0] == 404  # not theirs
    assert call(server, "GET", f"/customers/{pid}/visits/{oid}", tok)[0] == 404


def test_a_referral_is_linked_by_hand_on_its_page_to_its_customers_records_and_unlinked_there(hub, server):
    """A type's ``[[link]]`` is a list of its page once one is made, and in its Add until then (and after, where it takes
    several): it opens a dialog listing what it may link to (the same customer's records), and each linked record has Unlink.
    The API does the same."""
    amara = token(hub, "amara")
    pat = "Customer/" + next(iter(hub.records.search("Customer", limit=None)))["id"]
    ref = "ServiceRequest/" + hub.create_record(M(hub, "amara"), "ServiceRequest", {
        "status": "draft", "intent": "order", "subject": {"reference": pat}, "code": {"text": "Cardiology"}},
        start_workflow=False)["id"]
    rep = "InspectionReport/" + hub.create_record(M(hub, "amara"), "InspectionReport", {
        "status": "final", "code": {"text": "Echo"}, "subject": {"reference": pat}})["id"]
    url = addr(hub, ref)
    page = call(server, "GET", url, amara)[1]
    adds = page.split('class="menu-pop rec-menu rec-add"', 1)[1].split("</details>", 1)[0]
    assert f'{url}/link?rel=report' in adds and f'{url}/link?rel=sent-with' in adds and 'id="links"' not in page  # none yet: no list
    code, dialog = call(server, "GET", f"{url}/link?rel=report", amara)
    assert code == 200 and f'value="{rep}"' in dialog                # the customer's report is offered
    other = [r for r in hub.records.search("InspectionReport", limit=None)
             if (r.get("subject") or {}).get("reference") != pat]
    assert all(f'value="InspectionReport/{r["id"]}"' not in dialog for r in other)  # another customer's is not
    code, page = call(server, "POST", f"{url}/link", amara, form={"rel": "nope", "to": rep})
    assert code == 422
    code, _ = call(server, "POST", f"{url}/link", amara, form={"rel": "report", "to": rep})
    assert code == 303 and hub.hand_links(M(hub, "amara"), ref) == {"report": [rep]}
    page = call(server, "GET", url, amara)[1]
    links = page.split('id="links"', 1)[1].split("</section>", 1)[0]
    assert "Specialist&#x27;s report" in links and "Echo" in links
    assert f'{url}/link?rel=report' not in page and f'{url}/link?rel=sent-with' in page  # a single link, made: no second
    code, _ = call(server, "POST", f"{url}/unlink", amara, form={"rel": "report", "to": rep})
    assert code == 303 and hub.hand_links(M(hub, "amara"), ref) == {}
    t, _, rid = ref.partition("/")
    assert call(server, "POST", f"/api/records/{t}/{rid}/link", amara, body={"rel": "report", "to": rep})[0] == 200
    got = json.loads(call(server, "GET", f"/api/records/{t}/{rid}/links", amara)[1])
    assert {x["rel"]: x["linked"] for x in got} == {"sent-with": [], "report": [rep]}


def test_the_record_structure_is_drawn_and_each_change_is_a_proposal_another_policy_owner_approves(hub, server):
    """/define/structure draws every type under the one it is part of, with its hand links as arcs; moving a type
    under another, adding a link and removing one each propose a version of that type, in force once approved."""
    amara, rana = token(hub, "amara"), token(hub, "rana")
    code, page = call(server, "GET", "/define/structure", rana)
    assert code == 200 and 'class="st-svg"' in page
    assert 'data-type="ServiceRequest"' in page and 'data-from="ServiceRequest" data-to="InspectionReport"' in page
    panel = call(server, "GET", "/define/structure?type=ServiceRequest", rana)[1].split('id="st-panel"', 1)[1]
    assert "Specialist&#x27;s report" in panel and 'value="drop-link"' in panel
    # a type is never made part of its own part
    code, page = call(server, "POST", "/define/structure", rana, form={"type": "Customer", "op": "owner",
                                                                        "owner": "Visit"})
    assert code == 422 and "its own part" in page
    code, _ = call(server, "POST", "/define/structure", rana, form={
        "type": "ServiceRequest", "op": "add-link", "label": "Follow-up visit", "to": "Visit", "help": "x"})
    assert code == 303
    ver = hub.definition_versions("type", "ServiceRequest")[0]
    assert ver["status"] == "proposed" and '"link": [' in ver["source"] and '"rel": "follow-up-visit"' in ver["source"]
    assert "A referral to a specialist" in ver["source"]  # an added link keeps the text's remarks
    assert hub.record_type("ServiceRequest").link("follow-up-visit") is None  # not before it is approved
    hub.approve(M(hub, "amara"), "type", "ServiceRequest", ver["version"])
    x = hub.record_type("ServiceRequest").link("follow-up-visit")
    assert x["to"] == ["Visit"] and x["many"] is False
    code, _ = call(server, "POST", "/define/structure", amara, form={
        "type": "ServiceRequest", "op": "drop-link", "rel": "follow-up-visit", "note": "not needed"})
    assert code == 303
    ver = hub.definition_versions("type", "ServiceRequest")[0]
    assert ver["status"] == "proposed" and "follow-up-visit" not in ver["source"]


def test_moving_a_type_under_another_proposes_a_required_reference_to_its_new_owner(hub, server):
    rana = token(hub, "rana")
    code, page = call(server, "POST", "/define/structure", rana,
                      form={"type": "Hazard", "op": "owner", "owner": "Visit"})
    assert code == 303, page
    doc = remarks.loads(hub.definition_versions("type", "Hazard")[0]["source"])
    f = next(x for x in doc["field"] if x["name"] == doc["part_of"])
    assert f["type"] == "reference" and f["required"] and "Visit" in str(f["target"])
    code, page = call(server, "POST", "/define/structure", rana,
                      form={"type": "Calibration", "op": "owner", "owner": ""})
    assert code == 303, page
    assert "part_of" not in remarks.loads(hub.definition_versions("type", "Calibration")[0]["source"])


def _called_back(hub):
    """A reading a technician sent on by "Call the customer": (its ref, the run that walked it)."""
    from tests.workshop_shapes import LAB, _pat
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={**LAB, "value": "131", "flag": "abnormal"})
    hub.engine.complete(M(hub, "service-admin-agent"), item_for(hub, run, "sort"),
                        {"category": "abnormal", "rationale": "low"})
    amara = M(hub, "amara")
    iid = item_for(hub, run, "review")
    hub.engine.decide(amara, iid, "call-customer", "", seen=hub.engine.shown_digest(amara, iid))
    return hub.engine.run(run["id"])["record"], run


def test_the_history_tells_a_move_once_with_what_it_ran_and_nothing_of_the_edges_not_taken(hub, server):
    """History tells a move once, with what the move ran and started nested under it. The automations of edges the
    record did not take are not lines ("skipped"); an automated state's own work keeps its line. The page nests
    the same history by stage (``Hub.record_journey``): the move out of a stage, then its automations."""
    ref, _ = _called_back(hub)
    rows = hub.record_timeline(M(hub, "amara"), ref)
    (moved,) = [r for r in rows if r["text"].startswith("Moved from in review to closed")]
    titles = [a["title"] for a in moved["ran"] if not a.get("hidden")]
    assert "Ask an assistant to call the customer" in titles and "Note who reviewed the result, and when" in titles
    assert "Ask an assistant to call the customer now (critical result)" not in titles  # its own when did not hold
    assert all(a["state"] == "done" for a in moved["ran"])
    assert sum(len(a.get("started") or []) for a in moved["ran"]) == 1  # the follow-up Task
    said = " | ".join(r["text"] for r in rows)
    assert "'Check the value against its range' done" in said  # the checking state's own automation
    for gone in ("Tell the customer it is normal", "Tell the customer their result was reviewed", "Ask for a visit",
                 "Move to Closed", "Page the technicians"):
        assert gone not in said, gone  # edges not taken, and the move itself, are no lines of their own
    assert sum(1 for r in rows if r.get("ran")) == 1  # the other moves ran nothing
    page = call(server, "GET", f"/records/{ref}?tab=history&hv=stages", token(hub, "amara"))[1]
    journey = html.unescape(page.split('<section id="journey"', 1)[1].split("</section>", 1)[0])
    # the move out of "In review": the edge the technician chose, where it went, and what it ran under it
    review = journey.split('<li class="jr-stage', )[-2]  # the stage before the one it is in now
    assert ">In review<" in review.split("</summary>", 1)[0]
    move = review.split('<div class="jr-move jr-edge jr-done">', 1)[1]
    assert "<b>Call the customer</b>" in move.split("</div>", 1)[0] and ">Closed<" in move.split("</div>", 1)[0]
    listed = move.split('<ul class="plain ra-list">', 1)[1].split("</details>", 1)[0]
    assert "Ask an assistant to call the customer" in listed and "Note who reviewed the result, and when" in listed
    assert 'class="plain ra-started"' in listed  # the follow-up it started, as it is now
    assert "other ways out not taken" not in move and "not needed" in move  # no fold for the edges not taken; the step not needed is told
    for gone in ("Tell the customer it is normal", "Ask for a visit", "Page the technicians"):
        assert gone not in journey, gone  # automations of the edges not taken are told nowhere
    assert "skipped" not in journey and not re.search(r'href="/runs/run-', journey)


def test_a_move_named_by_the_state_it_enters_says_that_word_once_in_the_history(hub, server):
    """An edge whose label is the state it enters (the visit's "Booked", into Booked) heads its move in History with
    that state once, never "Booked → Booked"; a move with words of its own still says them and where it went."""
    from test_journey import _visit
    _, ref = _visit(hub, upto="planned")  # asked for, read by an assistant, booked by the scheduling agent
    page = call(server, "GET", f"/records/{ref}?tab=history&hv=stages", token(hub, "amara"))[1]
    journey = page.split('<section id="journey"', 1)[1].split("</section>", 1)[0]
    heads = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)).strip()
             for h in re.findall(r'<div class="jr-move-head">(.*?)</div>', journey, flags=re.S)]
    (booked,) = [h for h in heads if "Booked" in h]
    assert booked.split()[:2] == ["↓", "Booked"] and booked.count("Booked") == 1 and "→" not in booked
    asked = heads[0]
    assert asked.split()[:5] == ["↓", "Asked", "for", "→", "Being"]  # its own words, then where it went


def test_a_move_summary_counts_what_ran_what_did_not_go_through_and_what_it_started():
    from nova.web.records_pages import ran_summary
    ran = [{"state": "done", "started": [{"ref": "Task/1"}]}, {"state": "done"}, {"state": "failed"},
           {"state": "held"}, {"state": "done", "hidden": True, "started": [{"ref": "Task/2"}]}]
    assert ran_summary(ran) == ("3 automations ran, 1 automation did not go through, 1 automation waiting, "
                                "1 record started")  # a hidden one counts, but names no record it started
    assert ran_summary([{"state": "done"}]) == "1 automation ran"


def _block(page: str) -> str:
    """The work section's block for the latest move (``rw-activity``), as the page has it."""
    return page.split('<section id="activity"', 1)[1].split("</section>", 1)[0]


def test_a_move_whose_name_is_not_the_readers_to_know_is_not_named_with_empty_quotes(hub, monkeypatch):
    ref, _ = _called_back(hub)
    app, me, moves = App(hub, dev=False), M(hub, "amara"), hub.record_activity(M(hub, "amara"), ref)
    named = [m for m in moves if m.get("ran")][-1]
    monkeypatch.setattr(app, "activity_of", lambda *_: [{**named, "after_person": True}, {**named, "after_person": False}])
    assert "After “Call the customer”" in app._activity_html(me, ref, "") and "Then, “Call the customer”" in app._activity_html(me, ref, "")
    monkeypatch.setattr(app, "activity_of", lambda *_: [{**named, "label": "", "after_person": True}, {**named, "label": "", "after_person": False}])
    said = app._activity_html(me, ref, "")
    assert ">After its last move</h3>" in said and ">Then</h4>" in said and "“”" not in said


def test_a_closed_result_shows_what_its_last_move_set_going_and_the_follow_up_as_it_is_now(
        hub, server):
    """The block in the work section: after "Call the customer", every automation on that edge with its outcome and
    the follow-up Task as it is now (its link, its state, who holds it), and nothing of the edges not taken. The
    result is closed, yet the section is there while the Task is open. A Task only waiting for a person is theirs to
    move on, not something the move is still doing: settled, no ``data-live``, no Refresh, before and after."""
    from test_web import addr
    ref, run = _called_back(hub)
    fu = follow_up_run(hub, run)
    tok = token(hub, "amara")
    above = call(server, "GET", f"/records/{ref}", tok)[1]
    assert 'class="rw-activity"' not in above  # the recap is the History tab's, not above the content
    page = call(server, "GET", f"/records/{ref}?tab=history", tok)[1]
    assert page.index('<nav class="tabs"') < page.index('<section id="activity" class="rw-activity"')
    block = _block(page)
    said = html.unescape(block)
    assert "After “Call the customer”" in said
    for line in ("Note who reviewed the result, and when", "File the review on the result",
                 "Ask an assistant to call the customer"):
        assert f"<b>{line}</b>: " in said, line
    assert block.count('<span class="ra-word">done</span>') == 3
    assert "did not go through" not in said and "waiting on" not in said
    for gone in ("now (critical result)", "Tell the customer", "Ask for a visit", "Page the technicians"):
        assert gone not in said, gone  # skipped by its own when, or on an edge not taken
    assert f'href="{addr(hub, fu["record"])}"' in block  # the Task, linked to its own page
    assert "1 record started" in said
    # the Task waits for an assistant: theirs to do, nothing of this move is going on, so no notice and no Refresh
    assert "data-live" not in block and "Refresh" not in block and "still going on" not in block
    assert "<details class=\"ra-fold\" open>" in block  # the record's own move, just made: open
    assert not re.search(r'href="/runs/', block)
    hub.db.runs.update({"_id": fu["id"]}, {"$set": {"status": "completed"}})  # the call made and the Task done
    block = _block(call(server, "GET", f"/records/{ref}?tab=history", tok)[1])
    assert "data-live" not in block and "Refresh" not in block
    # the Task's own state is shown beside it, so its finished run says nothing more ("Done" after "To call" would
    # contradict the state)
    assert ">Done<" not in block and "To call" in block and "Ask an assistant to call the customer" in html.unescape(block)


def test_a_record_started_by_a_move_names_that_move_and_is_listed_on_the_record_that_made_it(hub, server):
    """``workflow.start`` spawns are family: the reading lists the follow-up Task under "Started from this…"
    (beside ``record.child`` sub-records), and the Task says "Started by “Call the customer” on <the result>", the
    result linked. Neither page links work about a record to a run's own page."""
    from test_web import addr
    ref, run = _called_back(hub)
    fu = follow_up_run(hub, run)
    tok = token(hub, "noor")
    meter = call(server, "GET", f"/records/{ref}", tok)[1]
    kids = meter.split('class="started-from held"', 1)[1].split("</section>", 1)[0]
    assert f'href="{addr(hub, fu["record"])}"' in kids
    code, task = call(server, "GET", f"/records/{fu['record']}", tok)
    assert code == 200
    by = html.unescape(task.split('class="wp-parent wp-started-by"', 1)[1].split("</p>", 1)[0])
    assert "Started by" in by and "“Call the customer”" in by and f'href="{addr(hub, ref)}"' in by
    for page in (meter, task, call(server, "GET", f"/records/{ref}/activity", tok)[1]):
        assert not re.search(r'href="/runs/run-', page)


def test_a_move_that_ran_nothing_shows_no_block(hub, server):
    """A result still in its sort has moved only by the meter's filing, which ran nothing on its edges: no block, and
    the work section is as it was."""
    from tests.workshop_shapes import LAB, _pat
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={**LAB, "value": "131", "flag": "abnormal"})
    ref = hub.engine.run(run["id"])["record"]
    page = call(server, "GET", f"/records/{ref}", token(hub, "amara"))[1]
    assert 'class="rw-activity"' not in page


def test_open_work_s_own_address_goes_to_its_record_s_page_and_work_that_is_over_keeps_its_own(hub, server):
    from test_web import opener
    import urllib.error
    import urllib.request

    def get(path, who):
        req = urllib.request.Request(server + path, headers={"Authorization": f"Bearer {token(hub, who)}"})
        try:
            with opener.open(req) as r:
                return r.status, ""
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers.get("Location", "")

    run = hub.engine.start(M(hub, "jo"), "workshop-appointment-request", record=_ellen(hub),
                           inputs={"reason": "a form for my employer", "kind": "forms", "urgency": "routine"})
    run = hub.engine.run(run["id"])
    iid = item_for(hub, run, "propose")
    # the step, who has it and what it asks are on the record's page: one place for the work, not two
    assert get(f"/items/{iid}", "jo") == (303, addr(hub, run["record"]) + f"?tab=work#work-{run['item']}")
    assert get(f"/items/{iid}/answer", "jo")[0] == 200  # what the step asks for still opens by the item
    hub.engine.cancel(M(hub, "jo"), run["id"], "asked for by mistake")
    assert get(f"/items/{iid}", "jo")[0] == 200  # over: what was done with it is told on its own page


def test_a_final_record_offers_reverse_it_and_the_form_holds_a_copy(hub, server):
    """A final record's page says nothing changes it and offers "Reverse it" (for a type with ``reverses``): the new
    record's form holds the record's values and the reference, never its state."""
    from test_rules import POSTING, _posted, _type
    _type(hub, POSTING, "Posting")
    ref = _posted(hub, M(hub, "amara"), memo="Consulting fees")
    amara = token(hub, "amara")
    page = call(server, "GET", f"/records/{ref}", amara)[1]
    assert "is <b>posted</b> is final: nothing changes it." in page
    link = f'/records/Posting/new?reversal_of={urllib.parse.quote(ref, safe="")}'
    assert html.escape(link) in page
    form = call(server, "GET", link, amara)[1]
    assert 'value="Consulting fees"' in form and 'value="120"' in form and html.escape(ref) in form


def test_reverse_it_leaves_out_a_unique_keys_optional_fields(hub, server):
    """A copy that reverses a record would repeat its unique key, and be refused as it: a key's fields that are not
    required (a key from elsewhere, say) are left empty in the copy; the rest are copied."""
    from test_rules import POSTING, _posted, _type
    src = POSTING.replace('reverses = "reversal_of"\n', 'reverses = "reversal_of"\nunique = [["memo", "theirs"]]\n')
    src += '[[field]]\nname = "theirs"\ntype = "string"\n'
    _type(hub, src.replace('name = "memo"\ntype = "string"', 'name = "memo"\ntype = "string"\nrequired = true'),
          "Posting")
    ref = _posted(hub, M(hub, "amara"), memo="Consulting fees", theirs="gl-0001")
    amara = token(hub, "amara")
    form = call(server, "GET", f'/records/Posting/new?reversal_of={urllib.parse.quote(ref, safe="")}', amara)[1]
    assert 'value="Consulting fees"' in form and 'value="120"' in form and "gl-0001" not in form


def test_a_pin_behind_its_record_offers_use_version_m(hub, server):
    """A pinned reference shows the version it keeps; once its record has changed, the version now and a button that
    moves the pin on."""
    from test_rules import _packet
    amara_m, chit, ref = _packet(hub)
    amara = token(hub, "amara")
    assert "version 1</span>" in call(server, "GET", f"/records/{ref}", amara)[1]
    hub.update_record(amara_m, chit, {"amount": 11})
    page = call(server, "GET", f"/records/{ref}", amara)[1]
    assert "version 1 (now 2)" in page and "Use version 2</button>" in page
    code, _ = call(server, "POST", f"/records/{ref}/repin", amara, form={"field": "counted", "target": chit})
    assert code == 303 and hub.read_record(amara_m, ref)["counted"][0]["version"] == 2


def test_a_pin_names_its_record_s_own_version_number(hub, server):
    """A pin to a record whose type numbers its versions (``version``: a document's revision) says that number as
    the pin keeps it, "edition 3", not the hub's count of the record's writes; behind, the number now and "Use
    edition 4", or, where the number is the same, "(changed since)" and "Use it as it is now"."""
    from test_rules import CHIT, FILE, _type
    _type(hub, CHIT.replace('key = "CHT"\n', 'key = "CHT"\nversion = "edition"\n')
          + '[[field]]\nname = "edition"\ntype = "number"\n', "Chit")
    _type(hub, FILE.replace('covers = ["Entry"]\n', ''), "Packet")
    amara_m = M(hub, "amara")
    chit = f"Chit/{hub.create_record(amara_m, 'Chit', {'amount': 10, 'edition': 3})['id']}"
    hub.update_record(amara_m, chit, {"amount": 11})  # the hub's count is 2
    ref = f"Packet/{hub.create_record(amara_m, 'Packet', {'title': '2025', 'counted': [chit]})['id']}"
    amara = token(hub, "amara")
    page = call(server, "GET", f"/records/{ref}", amara)[1]
    assert "edition 3</span>" in page and "version 2" not in page
    hub.update_record(amara_m, chit, {"amount": 12})
    page = call(server, "GET", f"/records/{ref}", amara)[1]
    assert "edition 3 (changed since)</span>" in page and "Use it as it is now</button>" in page
    hub.update_record(amara_m, chit, {"edition": 4})
    page = call(server, "GET", f"/records/{ref}", amara)[1]
    assert "edition 3 (now 4)</span>" in page and "Use edition 4</button>" in page


def _posted_to(server, path, tok, form):  # noqa: F811
    """Where a form posted to ``path`` sends the browser back to."""
    import urllib.error
    import urllib.request
    from test_web import opener
    req = urllib.request.Request(server + path, data=urllib.parse.urlencode(form).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {tok}",
                                          "Content-Type": "application/x-www-form-urlencoded"})
    try:
        opener.open(req)
    except urllib.error.HTTPError as exc:
        assert exc.code == 303, exc.read().decode()
        return exc.headers["Location"]
    raise AssertionError("a comment's form goes back to a page")


def test_every_record_page_has_its_comments_and_a_comment_comes_back_to_that_page(hub, server):
    """Any record's page, not only a page of text, has its comments: a plain record's, a part's under its owner and
    a subject's own page. Anyone who reads it comments there, mentioning a person or an agent, and comes back to the
    page they were on, at the thread."""
    from tests.workshop_shapes import LAB, _pat
    tok = token(hub, "amara")
    job = _job(hub)
    url = f"/records/{job}"
    page = call(server, "GET", url, tok)[1]
    assert 'class="page-comments record-comments"' in page and f'action="{url}/comments"' in page
    assert f'data-at="{job}"' in page  # the @ picker, for this record
    back = _posted_to(server, f"{url}/comments", tok, {"body": "Parts are on order, @amara."})
    c = hub.db.live_comments.find_one({"ref": job})
    assert back == f"{url}#{c['id']}" and c["mentions"] == ["amara"]
    page = call(server, "GET", url, tok)[1]
    assert f'id="{c["id"]}"' in page and "Parts are on order" in page
    assert _posted_to(server, f"{url}/comments/{c['id']}/reply", tok, {"body": "Thanks."}) == f"{url}#{c['id']}"
    # a part: read under its owner, and back there
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub),
                           inputs={**LAB, "value": "131", "flag": "abnormal"})
    meter = hub.engine.run(run["id"])["record"]
    pid = hub.owner_of(hub.records.read(*meter.split("/", 1))).split("/", 1)[1]
    nested = f"/customers/{pid}/readings/{meter.split('/', 1)[1]}"
    assert 'class="page-comments record-comments"' in call(server, "GET", nested, tok)[1]
    back = _posted_to(server, f"/records/{meter}/comments", tok, {"body": "Repeat in a week."})
    assert back.split("#", 1)[0] == nested
    # a subject's own page
    pref = f"Customer/{pid}"
    assert 'class="page-comments record-comments"' in call(server, "GET", f"/customers/{pid}", tok)[1]
    back = _posted_to(server, f"/records/{pref}/comments", tok, {"body": "Prefers mornings."})
    assert back.split("#", 1)[0] == f"/customers/{pid}"
    assert "Prefers mornings." in call(server, "GET", f"/customers/{pid}", tok)[1]


def test_a_view_of_one_customer_is_a_tab_on_their_file_and_its_own_page_asks_which(hub, server):
    from test_view_numbers import BOOKS_OF, _books
    p1, p2, cash, sales = _books(hub)
    hub.save_view(M(hub, "rana"), BOOKS_OF)
    amara, pid = token(hub, "amara"), p2.split("/")[1]
    page = call(server, "GET", f"/customers/{pid}", amara)[1]
    assert 'href="?view=customer-books"' in page and ">Books</a>" in page  # a tab on the file
    assert 'href="/views/customer-books"' not in page  # and in no sidebar
    q = urllib.parse.urlencode({"view": "customer-books", "from": "2026-02-01", "through": "2026-02-28"})
    code, page = call(server, "GET", f"/customers/{pid}?{q}", amara)
    assert code == 200 and 'name="from" value="2026-02-01"' in page and 'name="through" value="2026-02-28"' in page
    assert 'name="view" value="customer-books"' in page and 'name="of"' not in page  # the period, kept on the file
    assert "1.50" in page and "2.50" in page and "10.00" not in page  # p2's February; p1's January is not theirs
    code, page = call(server, "GET", f"/customers/{pid}?view=customer-books&from=2026-03-01&through=2026-02-01", amara)
    assert code == 200 and "a period runs from a day to one on or after it" in html.unescape(page)
    # on its own page it asks which customer, and shows the one chosen
    code, page = call(server, "GET", "/views/customer-books", amara)
    assert code == 200 and '<select name="of"' in page and "Choose a customer to see it." in page
    q = urllib.parse.urlencode({"of": p1, "from": "2026-01-01", "through": "2026-01-31"})
    code, page = call(server, "GET", f"/views/customer-books?{q}", amara)
    assert code == 200 and f'<option value="{p1}" selected' in page and "10.00" in page
    code, page = call(server, "GET", f"/views/customer-books?of={cash}", amara)
    assert code == 200 and "this view is of one customer, and" in html.unescape(page)


# ------------------------------------------------------------------------------------------- words and flags
def test_a_value_naming_a_member_says_their_name_and_text_keeps_its_lines_and_its_dates_whole(hub):
    """Who a notice or an event is about, by or for is said by name (never the member's id); a text of several lines
    keeps them in the page's own type; a text its own label leads loses that label beside it; a date in a title is
    never broken across lines."""
    from nova import schema
    from nova.web.records_pages import keep_dates, lines_html
    app = App(hub, dev=False)
    said = html.unescape(app._values({"about": "scribe-agent", "by": "amara", "summary": "amara"}, hub.member("rana")))
    assert hub.member("scribe-agent")["name"] in said and hub.member("amara")["name"] in said
    text = re.sub(r"<[^>]+>", " ", said)  # (the words read, not a link's address)
    assert "scribe-agent" not in text and "<td>amara</td>" in said  # (a summary that says "amara" is its words)
    assert lines_html("First line\nsecond <line>") == '<div class="lines">First line\nsecond &lt;line&gt;</div>'
    assert lines_html("one line") == "one line"
    assert schema.unlabelled("Not yet known: the reporter's contact.", "Not yet known") == "The reporter's contact."
    assert schema.unlabelled("Known: the lot.", "Not yet known") == "Known: the lot."
    assert schema.unlabelled("Not yet known", "Not yet known") == "Not yet known"
    assert keep_dates("Report <FDA>, due 2026-12-26") == 'Report &lt;FDA&gt;, due <span class="nobr">2026-12-26</span>'


GAUGE = ('id = "Gauge"\nscheme = "workshop-service"\nflag = "{flag}"\n[[field]]\nname = "level"\ntype = "choice"\n'
         'choices = ["normal", "high", "odd"]\n{tones}[[field]]\nname = "note"\n{note}')


def test_a_flag_is_drawn_in_its_tone_and_a_tone_that_is_not_one_is_refused(hub):
    """A result's own words keep the flag (high is critical, normal is quiet), and so does free text written there. A
    choice its field gives a tone (``tones``) is drawn in it. A tone that is not one, for a value that is not one of
    the choices or on a field with none is refused."""
    from nova import schema
    from nova.workflows import DefinitionError
    app = App(hub, dev=False)
    gauge, noted = (schema.parse(GAUGE.format(flag=f, tones="", note="")) for f in ("level", "note"))
    assert [app._flag_of(gauge, {"level": v}) for v in ("high", "normal", "odd")] == [
        '<span class="flag flag-critical">High</span>', '<span class="flag flag-normal">Normal</span>',
        '<span class="loz default">Odd</span>']
    assert app._flag_of(noted, {"note": "Over the risk line"}) == \
        '<span class="flag flag-abnormal">Over the risk line</span>'
    toned = schema.parse(GAUGE.format(flag="level", tones='tones = { high = "done" }\n', note=""))
    assert app._flag_of(toned, {"level": "high"}) == '<span class="loz success">High</span>'  # its own tone first
    for tones, note, said in (
            ('tones = { odd = "loud" }\n', "", "field level: tones: odd is 'loud', not one of waiting, active, "
                                                "attention, done, ended"),
            ('tones = { gone = "done" }\n', "", "field level: tones: 'gone' is not one of its choices"),
            ("", 'tones = { a = "done" }\n', "field note: tones say how its choices read; it has none")):
        with pytest.raises(DefinitionError) as exc:
            schema.parse(GAUGE.format(flag="level", tones=tones, note=note))
        assert said in exc.value.problems


HELPER_FLOW = """id = "job-check"
title = "Check the job"
record = "Job"
[start]
to = "checking"
[[state]]
id = "checking"
label = "Being checked"
tone = "waiting"
[[state.work]]
id = "look"
title = "Look the job over"
kind = "task"
context = ["record:workshop-service"]
[[state.work.fields]]
name = "seen"
type = "boolean"
[[edge]]
id = "looked"
from = "checking"
to = "checked"
[[state]]
id = "checked"
label = "Checked"
tone = "done"
terminal = true
"""


def test_a_record_reads_its_own_status_while_work_about_it_shows_where_it_is_apart(hub, server):
    """The status lozenge is the record's own: what its type's workflow (the one the type names) says. Work about the
    record that is not that workflow (a check of it, a draft) never takes it: its stop shows as that work's name and
    where it is, beside the status, so a record reads Open while its check waits to be looked at."""
    _jobs(hub)
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.approve_workflow(amara, "job-check", hub.propose_workflow(rana, HELPER_FLOW, "helper")["version"])
    give_workflow_to(hub, "job-check", "workshop-technician")
    ref = "Job/" + hub.create_record(amara, "Job", {"title": "Fix the autoclave"})["id"]
    helper = hub.engine.start(amara, "job-check", record=ref)
    assert hub.engine.run(helper["id"])["at"] == "checking"  # a stop the record's own field has no value for
    tok = token(hub, "amara")

    def head():
        """The state the strip rings, and the words of what it says beside it (the check, apart)."""
        page = call(server, "GET", f"/records/{ref}", tok)[1]
        also = _strip(page).split('class="wfs-also', 1)[1].split("</p>", 1)[0] if 'class="wfs-also' in _strip(page) else ""
        return [_ringed(page)], html.unescape(re.sub(r"<[^>]+>", " ", also))
    lozenges, said = head()
    assert lozenges == ["Open"]  # the record's own status, not "Being checked"
    assert "Check the job:" in said and "Being checked" in said  # the check, apart
    assert hub.records.read(*ref.split("/"))["status"] == "open"
    # the check done, nothing of it is left beside the status
    hub.engine.complete(amara, item_for(hub, hub.engine.run(helper["id"]), "look"), {"seen": True})
    assert hub.engine.run(helper["id"])["status"] == "completed"
    assert head()[0] == ["Open"] and "Check the job" not in head()[1]  # the check is over: nothing of it left
