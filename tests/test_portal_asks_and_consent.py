"""What the core does with an organization's own types, shown in the test-only sailing school of
tests/packs/sailing-school: what anyone may send through the portal without signing in (``[portal.asks]``), consent to
commercial messages (``[consent]``, refused when an email is queued and again when it is delivered), a reference to a
record of any type, a wait another run's automation ends, the line on where the data stays, and dates moved in a
condition."""

import html
import re
from pathlib import Path

import pytest

import station

from conftest import item_for, snapshot_hub
from nova import schema
from nova import visibility
from nova.expr import shift_date
from nova.hub import Invalid, member_ref

ROOT = Path(__file__).parent.parent
PACK = str(Path(__file__).parent / "packs" / "sailing-school")


@pytest.fixture
def school(monkeypatch):
    """The sailing school: Ruth runs it, Gus is a coach, Nell is at the front desk; its portal's member files what anyone
    asks about lessons."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("sailing-school", PACK, lambda h: h.install(PACK))


def today(h):
    return h.engine.now().date().isoformat()


def morning(h):
    """09:00 today in the organization: after the daily sweeps (07:00), whatever time the tests run at."""
    return h.engine.now().replace(hour=9, minute=0, second=0, microsecond=0)


def request(h, actor, **values):
    """A lesson request as one comes in by hand, with who asked, how to reach them, what they asked and their consent."""
    t = today(h)
    rec = {"title": "Lessons for two", "name": "Avery Boudreau", "email": "avery@example.org", "received": t,
           "source": "A call", "message": "We bought a dinghy. Can you teach us to sail it?",
           "consent": "implied", "consent_date": t, "consent_source": "They called", **values}
    return f"LessonRequest/{h.create_record(actor, 'LessonRequest', rec)['id']}"


def request_run(h, ref):
    return next(r for r in h.engine.runs() if r["workflow_id"] == "sail-request" and r["record"] == ref)


def answer(h, person, ref, outcome="send", **more):
    """Read it, then answer it (``outcome``: send it by email, or another way), as its coach would on its page."""
    h.engine.complete(person, item_for(h, request_run(h, ref), "read"), {"kind": "beginner"})
    h.engine.complete(person, item_for(h, request_run(h, ref), "reply"),
                      {"outcome": outcome, "owner": person["id"], "subject": "Your lessons", "body": "Hello", **more})
    return h.engine.run(request_run(h, ref)["id"])


# ------------------------------------------------------------------------------------------- the portal's asks
def _sent(**values):
    return {"name": "Owen Fraser", "email": "owen@example.org", "phone": "902-555-0199", "boat": "Laser 2",
            "consent": "implied", "message": "I have a dinghy and want to learn to race it. Could someone call me?",
            **values}


def test_the_portal_s_ask_files_a_request_with_their_consent_while_its_member_may(school):
    """``[portal.asks.<id>]``: anyone may send it without signing in. Each one sent is a record of its type with who
    asked, how to reach them, what they asked, the day and their consent, filed as the portal's member, so its own work
    starts on it. It is offered while the portal's member may make one, and only the choices the ask offers may be
    picked (never none: they are asking for a reply)."""
    from nova.portal import Portal
    ruth = school.member("ruth")
    p = Portal(school, dev=True)
    a = p.ask_kind("lessons")
    fields = p.ask_fields(a)
    assert [f["name"] for f in fields] == ["name", "email", "phone", "boat", "message", "consent"]
    consent = next(f for f in fields if f["name"] == "consent")
    assert consent["type"] == "choice" and [c for c, _ in consent["choices"]] == ["implied", "express"]
    # each field's help is the ask's own, said to whoever asks (never the type's, written for staff)
    assert consent["help"] == "we only ever write to you about what you asked, unless you ask for our news as well"
    assert next(f for f in fields if f["name"] == "name")["help"] == ""
    assert next(f for f in fields if f["name"] == "message")["type"] == "text"
    assert next(x for x in p.public()["asks"] if x["id"] == "lessons")["label"] == "Ask about lessons"
    with pytest.raises(Invalid) as exc:
        p.ask("lessons", {"name": "Owen", "consent": "none"}, client="10.0.2.1")
    assert {"Your email: required", "What you would like to learn: required",
            "What we may email you: choose one"} <= set(exc.value.problems)
    assert len(school.records.search("LessonRequest", limit=None)) == 0
    got = p.ask("lessons", _sent(), client="10.0.2.1")
    t = today(school)
    rec = school.read_record(ruth, got["record"])
    assert (rec["title"], rec["name"], rec["email"], rec["phone"], rec["boat"]) == (
        "Lessons for Owen Fraser", "Owen Fraser", "owen@example.org", "902-555-0199", "Laser 2")
    assert (rec["received"], rec["consent"], rec["consent_date"], rec["source"]) == (
        t, "implied", t, "The portal's lesson form")
    assert rec["consent_source"] == f"They asked through the portal's lesson form on {t}"
    assert rec["status"] == "new" and school.revision_authors(got["record"]) == {"sail-portal"}
    assert request_run(school, got["record"])["steps"]["read"]["state"] == "active"
    # offered while the portal's member is on its type's Create list, whoever is on Edit
    lists = lambda relation: [t for t in school.authz.read() if t[:2] == (f"scheme:{school.record_type('LessonRequest').data_class}", relation)]  # noqa: E731
    school.authz.delete(lists("editor"))
    assert "lessons" in Portal(school, dev=True).asks()
    school.authz.delete(lists("creator"))
    assert "lessons" not in Portal(school, dev=True).asks()


def test_the_portal_s_pages_offer_the_ask_and_send_it(school):
    """The portal's home page lists what anyone may send; the form asks its fields, refuses one sent incomplete
    (saying why, keeping what was written), files one sent whole once however often it is sent, and says so."""
    from test_portal import Browser
    from nova.web.portal_app import LocalClient, PortalApp
    from nova.web.server import App
    token = school.issue_token(school.member("ruth"), "sail-portal", "portal process", scope="portal")
    b = Browser(PortalApp(LocalClient(App(school, dev=True), token), dev=True))
    status, _, page = b.go("GET", "/")
    assert status == 200 and 'href="/ask/lessons"' in page and "Ask about lessons" in page
    status, _, page = b.go("GET", "/ask/lessons")
    assert status == 200 and 'type="email"' in page and 'name="message"' in page and "<script" not in page
    submit = re.search(r'name="_submit" value="([^"]+)"', page).group(1)
    status, _, page = b.go("POST", "/ask/lessons", {"_submit": submit, **_sent(email="")})
    assert status == 422 and "Your email: required" in page and "Laser 2" in page
    form = {"_submit": submit, **_sent()}
    status, h, _ = b.go("POST", "/ask/lessons", form)
    assert status == 303 and h["Location"].startswith("/done/")
    assert b.go("POST", "/ask/lessons", form)[1]["Location"] == h["Location"]
    assert len(school.records.search("LessonRequest", limit=None)) == 1, "one request, however often sent"
    page = b.go("GET", h["Location"])[2]
    assert "a coach will reply" in page and "LessonRequest/" not in page


def test_a_portal_ask_the_portal_could_not_file_is_refused_with_a_clear_problem(school):
    """Rule (nova/portal.py): an ask names a record type the portal's member may make one of, whose own workflow
    takes in what is sent; it asks fields a person fills in (words or a choice), never one a workflow or a move
    writes, and gives or asks every field the type requires. One a module adds (``config``: the organization's own
    stays first) is offered once the organization lets its portal's member make one, so it is not a problem before
    then; the organization's own is."""
    import copy
    import dataclasses
    from types import SimpleNamespace
    from nova.portal import check_config, config
    assert check_config(school.pack) == []

    def pack_with(ask, may=True):
        members = [dict(m, roles=["sail-desk"]) if not may and m["id"] == "sail-portal" else m  # it writes sailors only
                   for m in school.pack.members]
        portal = copy.deepcopy(school.pack.portal)
        portal["asks"] = {"question": ask}
        return dataclasses.replace(school.pack, portal=portal, members=members)

    ok = {"label": "Ask us", "type": "LessonRequest", "fields": ["name", {"field": "message", "required": True}],
          "values": {"title": "From {{ask.name}} on {{today}}"}, "today": ["received"]}
    assert check_config(pack_with(ok)) == []
    for change, says in (
            ({"fields": ["name", "kind"]}, "kind is written by workflow"),
            ({"fields": ["name", "status"]}, "status is written by a move"),
            ({"fields": ["name", "became"]}, "a person fills in words or picks a choice"),
            ({"fields": ["name", "favourite"]}, "has no field 'favourite'"),
            ({"fields": [{"field": "consent", "choices": {"maybe": "Maybe"}}]}, "no choice 'maybe'"),
            ({"type": "Nope"}, "no record type"),
            ({"type": "Craft"}, "abstract"),
            ({"values": {"title": "From {{ask.phone}}"}}, "names no field the ask asks"),
            ({"values": {"title": "From {{run.today}}"}}, "only {{ask.<field>}} and {{today}}"),
            ({"values": {}}, "needs title"),
            ({"today": ["name"]}, "no date field 'name'"),
            ({"colour": "teal"}, "colour")):
        problems = check_config(pack_with({**ok, **change}))
        assert problems and any(says in p for p in problems), (change, problems)
    problems = check_config(pack_with(ok, may=False))
    assert any("may not make a record of sail-requests" in p and "in the Create list" in p for p in problems), problems
    # a module's ask joins the organization's portal, never in place of one of its own
    mod = SimpleNamespace(portal={"asks": {"question": {"label": "Theirs"}, "extra": {"label": "Added"}}})
    got = config(SimpleNamespace(portal={"member": "x", "asks": {"question": {"label": "Ours"}}}, modules=[mod]))
    assert {k: v["label"] for k, v in got["asks"].items()} == {"question": "Ours", "extra": "Added"}


# ------------------------------------------------------------------------------------- a reference to any record
def test_a_new_record_asks_what_is_known_and_a_reference_to_any_type_picks_by_name(school):
    """The form for a new request asks what is known when it comes in, not why it was lost or what it became (fields
    its moves write). What it became is any record (``target = ["*"]``), picked from those the member reads by name or
    key, not an address typed."""
    from nova.web.server import App
    ruth, nell = school.member("ruth"), school.member("nell")
    sailor = school.create_record(nell, "Sailor", {"name": "Avery Boudreau"})
    ref = f"Sailor/{sailor['id']}"
    app = App(school, dev=False)
    page = app.page_record_new({"me": ruth, "query": {}, "path": "/records/LessonRequest/new"}, "LessonRequest")
    asked = set(re.findall(r'name="([a-z_]+)"', page))
    assert {"title", "from", "received", "owner"} <= asked and not {"lost_reason", "became"} & asked
    became = school.record_type("LessonRequest").field("became")
    app._local.me = ruth
    out = app._input(became, None, ruth)
    assert 'data-find="/api/choices"' in out and "Avery Boudreau (Sailor) · " in out and "Type/id" not in out
    picked = next(o for o in re.findall(r'<option value="([^"]+)"', out) if o.startswith("Avery Boudreau"))
    assert app._coerce(became, picked) == app._coerce(became, ref) == app._coerce(became, "Avery Boudreau")
    assert schema.ref_of(app._coerce(became, school.key_of(ref))) == ref
    with pytest.raises(Invalid, match="no record is called"):
        app._coerce(became, "Nobody at all")


# ------------------------------------------------------------------------------------------- consent (CASL)
def test_a_commercial_message_goes_only_with_consent_that_holds_checked_when_queued_and_when_delivered(school):
    """Canada's anti-spam law: a commercial message goes only to someone whose consent is recorded: express (until
    withdrawn) or implied (for as long as the type says), with its date and source, and not withdrawn. The hub refuses
    it, whatever a page or an agent does: when the message is queued, and again when it is delivered."""
    from nova.engine import act_message_send
    h = school
    h.authz.write([("scheme:messages", "viewer", member_ref("ruth"))])  # the school names no message class
    ruth = h.member("ruth")
    t = today(h)

    def sailor(**kw):
        return f"Sailor/{h.create_record(ruth, 'Sailor', {'name': 'Someone', **kw})['id']}"

    ok = sailor(consent="express", consent_date=shift_date(t, "-", 5, "y"), consent_source="Signed form",
                email="someone@example.com")
    assert h.consent_problem(ok, "commercial") is None                       # express: until withdrawn
    implied = dict(consent="implied", consent_source="Contract")
    assert h.consent_problem(sailor(**implied, consent_date=shift_date(t, "-", 23, "m")), "commercial") is None
    assert "lapsed" in h.consent_problem(sailor(**implied, consent_date=shift_date(t, "-", 2, "y")),
                                         "commercial")                      # implied: two years here, then no more
    assert "no consent" in h.consent_problem(sailor(), "commercial")
    assert "does not permit" in h.consent_problem(sailor(consent="none", consent_date=t, consent_source="x"),
                                                  "commercial")
    assert "no source" in h.consent_problem(sailor(consent="express", consent_date=t), "commercial")
    assert "no date" in h.consent_problem(sailor(consent="express", consent_source="Form"), "commercial")
    assert "after today" in h.consent_problem(
        sailor(consent="express", consent_source="Form", consent_date=shift_date(t, "+", 1, "d")), "commercial")
    assert "withdrew" in h.consent_problem(
        sailor(consent="express", consent_source="Form", consent_date=t, consent_withdrawn=t), "commercial")
    assert "not a record that holds consent" in h.consent_problem("someone@example.com", "commercial")
    assert "commercial or transactional" in h.consent_problem(ok, None)  # a message to such a record says why
    assert h.consent_problem(ok, "transactional") is None and h.consent_problem("x@example.com", None) is None
    assert "purpose" in h.consent_problem(ok, "newsletter")
    # how long each kind lasts is the type's own: a request's implied consent lasts six months
    short = request(h, ruth, consent_date=shift_date(t, "-", 7, "m"))
    assert "lapsed" in h.consent_problem(short, "commercial")
    assert h.consent_problem(request(h, ruth, consent_date=shift_date(t, "-", 5, "m")), "commercial") is None

    # queued: refused by message.send itself, so no workflow, page or agent gets around it
    run = {"id": "run-x", "workflow_id": "sail-request", "version": 1}
    step = h.workflow("sail-request", 1)[0].step("email")
    # refused with the reason in words, for the person who reads it on the record (not the action's name)
    with pytest.raises(ValueError, match="^Someone has no consent to commercial messages"):
        act_message_send(h.engine, run, step, {"to": sailor(), "purpose": "commercial", "body": "Hi"}, ruth)
    with pytest.raises(ValueError, match="commercial or transactional") as no_purpose:
        act_message_send(h.engine, run, step, {"to": ok, "body": "Hi"}, ruth)  # no purpose said
    assert "message.send" not in str(no_purpose.value)
    sent = act_message_send(h.engine, run, step, {"to": ok, "purpose": "commercial", "body": "Hi"}, ruth)
    # withdrawn before it goes: delivering it, by hand or by a connector, refuses it instead
    h.update_record(ruth, ok, {"consent_withdrawn": t})
    with pytest.raises(Invalid, match="withdrew"):
        h.outbox_delivered_by_hand(ruth, sent["message_id"], "Emailed it myself")
    row = h.db.outbox.get(sent["message_id"])
    assert row["status"] == "refused" and "withdrew" in row["note"]
    assert any(ev["action"] == "outbox.refused" for ev in h.track.list(limit=200))


def test_an_email_refused_when_queued_takes_the_record_where_on_fail_says_and_its_page_says_why(school):
    """Send the reply: the email goes to the address they gave, as a commercial message, through the outbox. One who
    may not be written to is refused there: the step fails with why, in words, its ``on_fail`` takes the record to
    Not sent for its owner to answer another way, and its page says the email did not go through, and why."""
    from nova.web.server import App
    gus = school.member("gus")
    e = request(school, gus)
    no = request(school, gus, title="Racing", email="nomail@example.org", consent="none")
    run = answer(school, gus, e)
    row = school.db.outbox.find_one({"run_id": run["id"]})
    assert (row["recipient"], row["address"], row["purpose"]) == (e, "avery@example.org", "commercial")
    assert school.read_record(gus, e)["status"] == "contacted" and school.read_record(gus, e)["owner"] == "gus"
    run = answer(school, gus, no)
    assert school.db.outbox.find_one({"run_id": run["id"]}) is None
    assert run["steps"]["email"]["state"] == "failed"
    assert run["steps"]["email"]["error"].startswith("Racing's consent is 'none', which does not permit commercial")
    assert school.read_record(gus, no)["status"] == "not-sent" and run["status"] == "running"
    told = [i["title"] for i in school.engine.inbox(gus) if i["kind"] == "notice" and "does not permit" in i["title"]]
    assert told and all("“Not sent”" in t and "retry" not in t for t in told)  # where it went, not "try again"
    assert not any("message.send" in t or "refused:" in t for t in told), told
    item = item_for(school, run, "answer")
    assert school.engine.item(item)["assignee"] == "gus"
    app = App(school, dev=False)
    rt = school.record_type("LessonRequest")
    for who in (gus, school.member("ruth")):  # Not sent: no Stuck banner, no "Try it again", even for a policy owner
        head, body = app.record_work({"me": who}, no, rt, school.records.read(*no.split("/", 1)), "not-sent", "/x")
        assert "Stuck" not in body and "Try it again" not in body
        page = str(app.page_record({"me": who, "query": {}, "path": "/records/" + no, "headers": {}}, "LessonRequest", no.split("/", 1)[1]))
        assert "Not sent" in page and "Stuck" not in page and "Try it again" not in page   # the status is in the strip, not beside the title
    block = app._activity_html(gus, no, "/x")
    assert "Email the reply" in block and "did not go through" in block and "does not permit commercial" in block
    school.engine.complete(gus, item, {"how": "Called them back."})
    assert school.read_record(gus, no)["status"] == "contacted"


def test_an_email_refused_at_delivery_shows_on_the_record_linked_to_the_outbox(school):
    """Consent withdrawn after the email was queued: delivering it by hand is refused, the outbox page says so at
    its row (not an error page), and the record shows its email's outcome, linked to the message."""
    from nova.web.server import App, Redirect
    gus = school.member("gus")
    ref = request(school, gus, consent="express", consent_source="They asked for our news")
    run = answer(school, gus, ref)
    row = school.db.outbox.find_one({"run_id": run["id"]})
    assert row["status"] == "queued" and school.read_record(gus, ref)["status"] == "contacted"
    school.update_record(gus, ref, {"consent_withdrawn": today(school)})
    # the school names no message class: Gus reads what the message holds, and the outbox
    school.authz.write([(f"scheme:{c}", "viewer", member_ref("gus")) for c in {*row["classes"], "messages"}])
    gus = school.member("gus")
    app = App(school, dev=False)
    with pytest.raises(Redirect) as went:
        app.post_outbox_delivered({"me": gus, "body": b"note=phoned+them", "query": {}}, str(row["id"]))
    assert went.value.to == f"/outbox?refused={row['id']}#msg-{row['id']}"
    assert school.db.outbox.get(row["id"])["status"] == "refused"
    page = app.page_outbox({"me": gus, "query": {"refused": str(row["id"])}, "path": "/outbox", "headers": {}})
    assert "was not delivered: it is refused" in page and "withdrew consent" in page
    assert "Refused: no consent" in page and "Lessons for two" in page  # worded, and the one written to named
    email = next(r for m in school.record_activity(gus, ref) for r in m["ran"] if r["step"] == "email")
    assert email["message"] == "refused" and email["message_id"] == row["id"] and "withdrew" in email["message_why"]
    block = app._activity_html(gus, ref, "/x")
    assert "Email the reply" in block and "refused, not delivered" in block
    assert f'href="/outbox?msg={row["id"]}#msg-{row["id"]}"' in block


# --------------------------------------------------------------------------- a wait another run's automation ends
def test_a_wait_another_run_ends_by_changing_the_record_names_that_runs_workflow(school, monkeypatch):
    """Rule: a wait ended by a change another run's automation made, with no person, agent or service making it (the
    daily sail-follow-up-due sweep marking a request's follow-up as asked for, which the request's own run waits on),
    names that run's workflow by its title (``ActivityMixin._set_off``, ``workflow``), never "... when it was
    changed." as if a person had; a viewer from whom that run is withheld is told what they were."""
    from nova.web.server import App
    gus = school.member("gus")
    ref = request(school, gus, follow_up=today(school))
    answer(school, gus, ref, outcome="another-way")
    assert request_run(school, ref)["steps"]["due"]["state"] == "waiting"
    school.engine.tick(morning(school))
    assert school.read_record(gus, ref)["status"] == "follow-up"
    asked = [m for m in school.record_activity(gus, ref) if m["edge"] == "asked"][-1]
    assert asked["after_person"] is True and asked["who"].startswith("workflow:sail-request@"), asked
    so = asked["set_off"]
    assert (so["wait"], so["ref"], so["change"], so["by"], so["via"]) == \
        ("Wait for the follow-up date", ref, "updated", None, None)
    assert so["workflow"] == "Follow-up dates that have come"
    sweep = next(r for r in school.engine.runs() if r["workflow_id"] == "sail-follow-up-due" and r["record"] == ref)
    moved = school.db.events.find_one({"action": "record.transitioned", "subject": ref, "data.to": "follow-up"})
    assert moved["run_id"] == request_run(school, ref)["id"] != sweep["id"]  # moved by its own run, never the sweep
    app = App(school, dev=False)
    said = "“Wait for the follow-up date” was over when it was changed"
    assert f"{said} by “Follow-up dates that have come”.</p>" in html.unescape(app._activity_html(gus, ref, "/x"))
    monkeypatch.setattr(visibility.Viewer, "run_withheld",  # the sweep's run kept from him: not named
                        lambda self, run: "withheld" if run.get("workflow_id") == "sail-follow-up-due" else None)
    assert [m for m in school.record_activity(gus, ref) if m["edge"] == "asked"][-1]["set_off"]["workflow"] is None
    assert f"{said}.</p>" in html.unescape(app._activity_html(gus, ref, "/x"))
    # won, with what it became picked: the request points at it
    sailor = f"Sailor/{school.create_record(school.member('ruth'), 'Sailor', {'name': 'Avery Boudreau'})['id']}"
    school.engine.complete(gus, item_for(school, request_run(school, ref), "win"), {"became": sailor})
    rec = school.read_record(gus, ref)
    assert rec["status"] == "won" and schema.ref_of(rec["became"]) == sailor


# ------------------------------------------------------------------------------------ on the record's pages
def test_a_member_field_with_roles_offers_only_the_people_who_hold_one(school):
    """A ``member`` field with ``roles`` (a lesson request's owner: a coach) offers on the new record's page only the
    people who hold one of them: never someone without it, nor an agent that holds it."""
    import threading
    from http.server import ThreadingHTTPServer
    from test_web import call, token
    from nova.web.server import App, make_handler
    ruth = school.member("ruth")
    school._create_member(ruth, {"id": "coach-agent", "kind": "agent", "name": "Coach agent", "sponsor": "ruth",
                                 "roles": ["sail-coach"], "profile": {"model": "standin", "max_risk": "low"}})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(school, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        page = call(f"http://127.0.0.1:{httpd.server_port}", "GET", "/records/LessonRequest/new", token(school, "ruth"))[1]
    finally:
        httpd.shutdown()
        httpd.server_close()
    select = page.split('name="owner"', 1)[1].split("</select>", 1)[0]
    owners = [v for v in re.findall(r'<option value="([^"]*)"', select) if v]
    assert owners == ["gus"], owners
    assert {"ruth", "nell"} <= {m["id"] for m in school.members("person")}


def test_a_date_in_a_view_is_never_broken_across_lines(school):
    """A view's dates and times are kept whole, in its tables, lists and cards alike: a narrow first column once broke
    a follow-up date at its hyphen ("2026-11-" over "30")."""
    from nova import views as viewmod
    from nova.web.server import App
    gus, day = school.member("gus"), today(school)
    request(school, gus, follow_up=day, called=f"{day}T08:00:00")
    app = App(school, dev=False)
    req = {"me": gus, "query": {}, "path": "/views/x"}
    for kind, more in (("table", {}), ("list", {}), ("board", {"group_by": "status"})):
        one, wrong = viewmod.widget({"kind": kind, "type": "LessonRequest", "columns": ["follow_up", "called"], **more}, 0)
        assert not wrong, wrong
        shown = app.view_widget(req, gus, viewmod.compute(school, gus, viewmod.View(id="t", title="T", widgets=[one]))[0],
                                live=False)
        assert f'<span class="nobr">{day}</span>' in shown and f'<span class="nobr">{day} 08:00</span>' in shown, shown


# ------------------------------------------------------------------------------------ where the data stays
def test_the_hub_says_where_its_data_stays_or_who_works_on_it():
    """Beside the hub (the sidebar's legal line, from the pack's [[models.hosted]]): with no model off the premises,
    its data stays where the organization says; an organization whose agents run on a hosted model says the data is
    kept there (the line makes no claim of an organization that names no place), and its own sentence names who gets
    some of it."""
    from types import SimpleNamespace
    from nova.pack import load
    from nova.web.server import App

    def app_of(pack):
        app = App.__new__(App)  # the line is the policy's, which the hub (the one place that knows the pack's list and
        # what a second policy owner approved) hands over: the stub's is the pack's alone, and the line does not guess
        app.hub = SimpleNamespace(pack=pack, hosted_policy=lambda: list((pack.models or {}).get("hosted") or []))
        return app
    pack = load(PACK)
    app = app_of(pack)
    assert app._residency_line(pack.organization) == "data stays in Canada" and app._residency_notice() == ""
    pack = load(str(station.OVERLAY))
    app = app_of(pack)
    assert app._residency_line(pack.organization) == ""   # it names no place, so it claims none
    assert app._residency_line({"data_residency": "Canada"}) == "data is kept in Canada"   # a hosted model is listed
    assert app._residency_notice().startswith("Some data goes to Anthropic")


def test_a_condition_moves_a_date_by_days_weeks_months_or_years():
    from nova import expr
    ctx = {"run": {"today": "2026-11-21"}, "record": {"given": "2024-12-10", "none": None}}
    assert expr.holds("record.given + 2y > run.today and record.given + 2y <= run.today + 30d", ctx)
    assert not expr.holds("record.given + 2y <= run.today", ctx)
    assert not expr.holds("record.none + 2y <= run.today", ctx)  # no date: no comparison holds
    assert expr.holds("run.today - 1w == '2026-11-14' and run.today + 3m == '2027-02-21'", ctx)
    assert expr.holds("-3 < 2", ctx)  # a minus sign before a number is still a number
