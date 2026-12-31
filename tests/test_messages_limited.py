"""Messages to somebody outside the organization follow the limits of the record they are about (#764, ``nova/outbox.py``): one about a limited
record is held, whether the limit was set before it was written or after, until a person who may open that record sends it, which they can once
the limit is off, or drops it; and it isn't there for anybody else. The sailing school of tests/packs/sailing-school, invented."""
from conftest import scheme_write
import html
import urllib.parse
from datetime import timedelta

import pytest

import test_doable_everyday as chat
from nova import acting, clock, outbox
from nova.engine import NEUTRAL_WORDS_BODY, act_message_send
from nova.hub import Denied, HubError, Invalid, NotFound, member_ref
from nova.portal import Portal
from nova.visibility import Viewer
from nova.web.server import App, Redirect
from nova.workflows import Step
from test_limits_everywhere import asked, plain
from test_portal_asks_and_consent import request, request_run
from test_portal_limited_records import enrolled, in_force, lift, limit, school_type
from test_portal_uploads_and_checklists import NUMBER, PDF, sailor, school  # noqa: F401 - school is a fixture


class Desk:
    """The school with Ruth, who is on every limit; Gus and Nell, who are on none and read every message; and a connector of every channel. ``run``
    is the work on a lesson that Jo Hatfield asked for, ``ref`` their own record."""

    def __init__(self, h):
        self.h, self.ruth, self.ref = h, h.member("ruth"), sailor(h)
        h.add_member(self.ruth, {"id": "post", "kind": "service", "name": "Post", "sponsor": "ruth", "roles": []})
        self.reads()
        for c in ("portal", "email", "fax"):
            h.grant_channel(self.ruth, "post", c)
        self.post = h.member("post")
        self.lesson = f"Lesson/{h.create_record(self.ruth, 'Lesson', {'sailor': self.ref, 'stage': 'asked'})['id']}"
        self.run = h.db.runs.find_one({"record": self.lesson})

    def reads(self) -> None:
        """Each by name, which holds until Standard is next written."""
        h = self.h
        scheme_write(h, [(f"scheme:{c}", "viewer", member_ref(m)) for c in ("sailors", "sail-papers", "sail-requests", h.message_class)
                       for m in ("ruth", "gus", "nell", "post")])

    def send(self, to=None, run=None, params=None, each=None, **rendered) -> int:
        """A workflow sends a message: its number. ``params``: what its step says; ``rendered``: what that came to."""
        run = run or self.run
        words = {"channel": "portal", "purpose": "transactional", "to": to or self.ref, "subject": "Your lesson", "body": "It is on Monday", **rendered}
        step = Step(id="tell", title="Tell them", kind="automation", action="message.send", params=params or words, for_each="{{list}}" if each else None)
        if each:
            out, _ = self.h.engine._for_each(run, step, act_message_send, self.ruth, {"list": [each]})
            return out["each"][0]["message_id"]
        return act_message_send(self.h.engine, run, step, words, self.ruth)["message_id"]

    def row(self, n: int) -> dict:
        return self.h.db.outbox.get(n)

    def listed(self) -> list[int]:
        """What the connector is given to send."""
        return [m["id"] for m in self.h.outbox_pending(self.post)]

    def there(self, who: str, n: int) -> bool:
        return bool(self.h.messages_there(self.h.member(who), [self.row(n)]))

    def goes(self, n: int) -> bool:
        assert self.listed() == [n]
        self.h.outbox_claim(self.post, n)
        self.h.outbox_sent(self.post, n, "ref-1")
        return self.row(n)["status"] == "sent"


@pytest.fixture
def desk(school, frozen_clock):  # noqa: F811
    return Desk(school)


# each kind of message to somebody outside: (what sends it, the record it is about or takes its words from)
def to_a_customer(d):
    return d.send, d.lesson


def to_a_customer_about_their_own_record(d):
    d.h.db.runs.set(d.run["id"], {"record": d.ref})
    return lambda: d.send(run={**d.run, "record": d.ref}), d.ref


def to_an_address(d):
    """An outside party's own request, answered at the address they gave."""
    ref = request(d.h, d.ruth)
    return lambda: d.send(ref, request_run(d.h, ref), channel="email", purpose="transactional"), ref


def to_a_number(d):
    return lambda: d.send("+1 902 555 0100", channel="fax"), d.lesson


def a_reminder_for_each(d):
    """One for each enrolment that still needs something, sent by work that is about none of them."""
    one = enrolled(d.h, d.ref)
    return lambda: d.send(each=one), one


def of_what_a_step_named(d):
    one = enrolled(d.h, d.ref)
    ctx = {**d.run["ctx"], "look": {"found": f"Made it {one}."}}
    d.h.db.runs.set(d.run["id"], {"ctx": ctx})
    return lambda: d.send(run={**d.run, "ctx": ctx}), one


def quoting_what_its_record_refers_to(d):
    """"With Bo Hart": the name of another record, in a field of the one it is about."""
    in_force(d.h, school_type("Lesson", {"name": "buddy", "label": "Buddy", "type": "reference", "target": ["Sailor"]}))
    bo = sailor(d.h, "S-200", name="Bo Hart")
    d.h.update_record(d.ruth, d.lesson, {"buddy": bo})
    d.reads()   # (the type's new version wrote Standard)
    return lambda: d.send(params={"to": "{{run.subject}}", "body": "With {{record.buddy.display}}"}, body="With Bo Hart"), bo


def with_a_file_of_it(d):
    att = d.h.add_file(d.ruth, "Certificate", PDF, "waiver.pdf", "application/pdf")
    ref = f"Certificate/{d.h.create_record(d.ruth, 'Certificate', {'sailor': d.ref, 'status': 'received', 'file': att})['id']}"
    return lambda: d.send(files=att), ref


KINDS = [to_a_customer, to_a_customer_about_their_own_record, to_an_address, to_a_number, a_reminder_for_each, of_what_a_step_named,
         quoting_what_its_record_refers_to, with_a_file_of_it]
kinds = pytest.mark.parametrize("kind", KINDS, ids=lambda k: k.__name__)


# ------------------------------------------------------------------------------------------------ written, and sent
@kinds
def test_a_message_goes_where_nothing_is_limited(desk, kind):
    send, about = kind(desk)
    limit(desk.h, enrolled(desk.h, sailor(desk.h, "S-900")))   # (something else is)
    assert desk.goes(send())


@kinds
def test_limited_before_it_is_written_it_is_held_and_sent_once_the_limit_is_off(desk, kind):
    send, about = kind(desk)
    limit(desk.h, about)
    n = send()
    row = desk.row(n)
    assert (row["status"], row["note"], about in row["held_for"]) == ("held", outbox.WHY_HELD, True)
    assert desk.listed() == [] and desk.there("ruth", n) and not desk.there("gus", n) and not desk.there("post", n)
    with pytest.raises(Invalid, match="is still held: It is about a record that is limited"):
        desk.h.outbox_send_held(desk.ruth, n)
    lift(desk.h, about)
    assert desk.listed() == [] and desk.row(n)["status"] == "held"   # a person sends it: what it says may be old by now
    desk.h.outbox_send_held(desk.ruth, n)
    assert desk.row(n)["note"] == "" and desk.goes(n)


@kinds
def test_limited_after_it_was_written_it_is_held_when_it_would_be_sent(desk, kind):
    send, about = kind(desk)
    n = send()
    assert desk.row(n)["status"] == "queued"
    limit(desk.h, about)
    assert desk.listed() == [] and desk.row(n)["status"] == "held" and not desk.there("gus", n)


@pytest.mark.parametrize("when", ["claimed", "by hand", "the clock", "failed"])
def test_every_way_a_message_goes_asks(desk, when):
    h, n = desk.h, desk.send()
    if when == "failed":
        h.outbox_claim(desk.post, n)
    limit(h, desk.lesson)
    if when == "claimed":
        with pytest.raises(NotFound, match=f"^there is no message {n}$"):   # the words for one that never was
            h.outbox_claim(desk.post, n)
    elif when == "by hand":
        assert not h.may_deliver_by_hand(desk.ruth, desk.row(n))
        with pytest.raises(Invalid, match="is held: It is about a record that is limited"):
            h.outbox_delivered_by_hand(desk.ruth, n, "Phoned them")
    elif when == "the clock":
        assert h.outbox_tick(clock.real() + timedelta(days=2)) == []   # nobody is asked to deliver it by hand
    else:
        assert h.outbox_failed(desk.post, n, "no answer")["status"] == "failed"   # what the connector said, and no more
    row = desk.row(n)
    assert (row["status"], row["held_for"]) == ("held", [desk.lesson])
    assert not h.db.items.exists({"output.about": f"outbox:{n}"})


def test_one_that_a_connector_is_sending_is_left_to_it_and_given_to_it_no_more(desk):
    h, n = desk.h, desk.send()
    h.outbox_claim(desk.post, n)
    limit(h, desk.lesson)
    assert desk.listed() == [] and h.outbox_tick() == [] and desk.row(n)["status"] == "sending"
    assert h.outbox_sent(desk.post, n)["status"] == "sent"   # it went: that is what happened


def test_a_claim_that_ran_out_is_held(desk, monkeypatch):
    n = desk.send()
    desk.h.outbox_claim(desk.post, n)
    limit(desk.h, desk.lesson)
    later = clock.real() + timedelta(minutes=11)
    monkeypatch.setattr(clock, "real", lambda: later)
    desk.h.outbox_tick()
    assert desk.row(n)["status"] == "held" and desk.row(n)["claimed_by"] is None


def test_the_work_of_delivering_it_by_hand_is_over_once_it_is_held(desk):
    h, n = desk.h, desk.send()
    assert h.outbox_tick(clock.real() + timedelta(days=1)) == [n]
    open_ = lambda: h.db.items.exists({"output.about": f"outbox:{n}", "status": "open"})   # noqa: E731
    assert open_()
    limit(h, desk.lesson)
    h.outbox_tick()
    assert not open_()
    lift(h, desk.lesson)
    h.db.outbox.set(n, {"at": "2026-01-05T12:00:00+00:00"})   # written long ago
    h.outbox_send_held(desk.ruth, n)
    assert h.outbox_tick(clock.real() + timedelta(minutes=1)) == []   # its time runs from now
    assert h.outbox_tick(clock.real() + timedelta(days=1)) == [n]


# ------------------------------------------------------------------------------------------------ what a limit says nothing of
def test_a_limit_on_their_own_record_holds_nothing_about_what_is_not_kept_in_it(desk):
    """As the portal does: who among the staff may open a customer's record says nothing of the customer."""
    ref = request(desk.h, desk.ruth)
    run = request_run(desk.h, ref)
    limit(desk.h, desk.ref)
    n = desk.send(desk.ref, run)
    assert desk.row(n)["status"] == "queued" and desk.goes(n)
    assert desk.row(desk.send(desk.ref))["status"] == "held"   # (a lesson is kept in their record)


def test_a_sign_in_code_goes_whoever_may_open_their_record(desk):
    limit(desk.h, desk.ref)
    Portal(desk.h, dev=True).begin_sign_in(NUMBER, {}, client="10.0.0.9")
    row = desk.h.db.outbox.find_one({"purpose": "sign-in"})
    assert row["status"] == "queued" and desk.listed() == [row["id"]]


# ------------------------------------------------------------------------------------------------ who sends or drops it, and who is told
def test_who_may_open_the_record_drops_it_and_that_is_the_end_of_it(desk):
    h = desk.h
    limit(h, desk.lesson)
    n, before = desk.send(), h.db.outbox.count({})
    for who, said in (("gus", NotFound), ("post", NotFound)):
        for call in (h.outbox_send_held, h.outbox_drop):
            with pytest.raises(said, match=f"^there is no message {n}$"):
                call(h.member(who), n)
    for call in (h.outbox_claim, h.outbox_sent, lambda post, n: h.outbox_failed(post, n, "no answer")):   # what a connector does with one
        with pytest.raises(NotFound, match=f"^there is no message {n}$"):
            call(desk.post, n)
    h.outbox_drop(desk.ruth, n)
    row = desk.row(n)
    assert (row["status"], row["done_by"], row["note"]) == ("dropped", "ruth", outbox.WHY_HELD) and h.db.outbox.count({}) == before
    lift(h, desk.lesson)
    for call in (h.outbox_send_held, h.outbox_drop):
        with pytest.raises(Invalid, match="is not held"):
            call(desk.ruth, n)
    with pytest.raises(NotFound, match=f"^there is no message {n}$"):
        h.outbox_claim(desk.post, n)
    assert desk.listed() == []


def test_no_service_and_nobody_who_does_not_read_its_words_decides(desk):
    h = desk.h
    limit(h, desk.lesson, groups=["sail-coach"])
    n = desk.send()
    h.db.outbox.set(n, {"classes": ["another"]})
    assert desk.there("gus", n)
    for who in ("gus", "ruth"):
        for call in (h.outbox_send_held, h.outbox_drop):
            with pytest.raises(Denied, match="reads what it says"):
                call(h.member(who), n)
    lift(h, desk.lesson)
    h.add_member(desk.ruth, {"id": "scan", "kind": "service", "name": "Scan", "sponsor": "ruth", "roles": []})   # it reads messages, and carries none
    scheme_write(h, [(f"scheme:{c}", "viewer", "member:scan") for c in ("sailors", "sail-requests", h.message_class)])
    h.db.outbox.set(n, {"classes": [h.message_class]})
    assert desk.there("scan", n) and h.may_read_message(h.member("scan"), desk.row(n))
    for call in (h.outbox_send_held, h.outbox_drop):
        with pytest.raises(Denied, match="by a person"):
            call(h.member("scan"), n)
    assert desk.row(n)["status"] == "held"


def test_the_track_tells_of_one_that_is_held_only_to_whom_it_is_there_for(desk):
    """Also where its work is about something they may open: only the words come from the limited record."""
    send, about = of_what_a_step_named(desk)
    limit(desk.h, about)
    n = send()
    ev = desk.h.db.events.find_one({"action": "outbox.held", "subject": f"outbox:{n}"})
    assert ev["data"].keys() == {"message", "channel", "classes"}
    told = lambda who: Viewer(desk.h, desk.h.member(who)).in_reach(ev)   # noqa: E731
    assert desk.h.may(desk.h.member("gus"), "view", desk.lesson) and (told("ruth"), told("gus")) == (True, False)
    desk.h.outbox_drop(desk.ruth, n)
    ev = desk.h.db.events.find_one({"action": "outbox.dropped"})
    assert (told("ruth"), told("gus")) == (True, False)


def test_work_says_that_its_message_is_held_only_to_whom_it_is_there_for(desk):
    send, about = of_what_a_step_named(desk)
    limit(desk.h, about)
    out = {"message_id": send()}
    ruth, gus = (desk.h._message_of(desk.h.member(who), out) for who in ("ruth", "gus"))
    assert (ruth["status"], ruth["why"]) == ("held", outbox.WHY_HELD) and gus is None


def test_what_it_was_held_for_holds_it_also_once_the_work_names_that_no_more(desk):
    send, about = of_what_a_step_named(desk)
    limit(desk.h, about)
    n = send()
    desk.h.db.runs.set(desk.run["id"], {"ctx": desk.run["ctx"]})
    assert desk.there("ruth", n) and not desk.there("gus", n)
    with pytest.raises(Invalid, match="is still held"):
        desk.h.outbox_send_held(desk.ruth, n)


def test_staff_who_may_not_open_what_its_words_come_from_are_told_that_there_is_one(desk):
    """A message to somebody here is never held: whom a limit keeps out gets it without its words."""
    one = enrolled(desk.h, desk.ref)
    assert desk.row(desk.send("member:gus", each=one))["body"] == "It is on Monday"
    limit(desk.h, one)
    for who, body in (("gus", NEUTRAL_WORDS_BODY), ("ruth", "It is on Monday")):
        row = desk.row(desk.send(f"member:{who}", each=one))
        assert (row["status"], row["body"]) == ("queued", body)


def test_a_record_that_became_another_one_still_holds_it(desk):
    """What it is held for is named by the ref that the record has now."""
    limit(desk.h, desk.lesson)
    n = desk.send()
    desk.h.repoint_work({desk.lesson: "Lesson/another"})
    assert desk.row(n)["held_for"] == ["Lesson/another"]
    with pytest.raises(Invalid, match="is still held"):   # there is none by that ref: whether it is limited cannot be said
        desk.h.outbox_send_held(desk.ruth, n)


# ------------------------------------------------------------------------------------------------ the page
def page(app, who: str, where: str = "/outbox") -> str:
    return " ".join(html.unescape(asked(app, who, where)[1]).split())


def pressed(app, d, who: str, n: int, verb: str, **form) -> str:
    """Where a button of the page leads, or the words that refuse it."""
    req = {"me": d.h.member(who), "body": urllib.parse.urlencode(form).encode(), "query": {}, "path": "/outbox", "headers": {}}
    try:
        app.post_outbox_delivered(req, str(n)) if verb == "delivered" else app.post_outbox_held(req, str(n), verb)
    except Redirect as went:
        return went.to
    except HubError as no:
        return f"{type(no).__name__}: {no}"


def test_the_page_says_that_one_is_held_and_why_and_who_may_open_the_record_sends_it(desk):
    app, h = App(desk.h, dev=True), desk.h
    limit(h, desk.lesson)
    n = desk.send()
    got = page(app, "ruth")
    assert f'id="msg-{n}"' in got and "Held: not sent" in got and f"Why: {outbox.WHY_HELD}" in got and "It is on Monday" in got
    assert "Drop it" in got and "Send it" not in got and "it can be sent here" in got and "Mark delivered by hand" not in got
    assert pressed(app, desk, "ruth", n, "send") == f"Invalid: message {n} is still held: {outbox.WHY_HELD}"
    lift(h, desk.lesson)
    got = page(app, "ruth")
    assert "Send it" in got and "Drop it" in got and "That record is not limited any more" in got and "it can be sent here" not in got
    assert pressed(app, desk, "ruth", n, "send") == f"/outbox#msg-{n}" and "Waiting for the connector" in page(app, "ruth")
    limit(h, desk.lesson)
    assert "Mark delivered by hand" not in page(app, "ruth")   # (also in the minute before the clock comes by)
    assert pressed(app, desk, "ruth", n, "delivered", note="Phoned them") == f"/outbox?refused={n}#msg-{n}"
    assert f"was not delivered: it is held: {outbox.WHY_HELD}" in page(app, "ruth", f"/outbox?refused={n}")
    assert pressed(app, desk, "ruth", n, "drop") == f"/outbox#msg-{n}" and "Dropped: not sent" in page(app, "ruth")


@pytest.mark.parametrize("about", [to_a_customer, of_what_a_step_named], ids=lambda k: k.__name__)
def test_the_page_of_whoever_is_kept_out_is_as_if_there_were_none(desk, about):
    """Not in the list, by its address, nor by a button pressed by hand: each answers as for a message that never was."""
    app = App(desk.h, dev=True)
    send, ref = about(desk)
    limit(desk.h, ref)

    def gus(where="/outbox"):
        return plain(asked(app, "gus", where)[1])
    was = gus()
    n, never = send(), 99999
    assert gus() == was and f'id="msg-{n}"' in page(app, "ruth") and f"msg-{n}" not in page(app, "gus")
    for where in ("/outbox?msg={}", "/outbox?refused={}"):
        assert gus(where.format(n)) == gus(where.format(never)) == was
    for verb in ("send", "drop", "delivered"):
        assert pressed(app, desk, "gus", n, verb, note="Phoned") == f"NotFound: there is no message {n}"
    desk.h.outbox_drop(desk.ruth, n)
    assert gus() == was


def test_a_chat_marks_a_message_delivered_or_drops_a_held_one(desk, monkeypatch):
    hub = desk.h
    first, held = desk.send(), desk.send()
    hub.db.outbox.set(held, {"status": "held"})
    with monkeypatch.context() as m:   # what the chat may not be told of has no message for it
        m.setattr(acting, "may_see_ref", lambda h, who, ref: ref != desk.lesson)
        assert "outbox.delivered" not in chat.offered(hub, "gus")
        assert "there is no message" in chat.refused(chat.do(hub, "gus", "outbox.delivered", message=str(first), note="x"), "not_found")
    can = chat.offered(hub, "gus")
    assert set(can["outbox.delivered"]["needs"][0]["choices"]) == {str(first)}
    assert set(can["outbox.drop"]["needs"][0]["choices"]) == {str(held)}
    assert "is held" in chat.refused(chat.do(hub, "gus", "outbox.delivered", message=str(held), note="Phoned them"), "invalid")
    assert "not held" in chat.refused(chat.do(hub, "gus", "outbox.drop", tool="remove_it", message=str(first)), "invalid")
    hub.add_member(desk.ruth, {"id": "ned", "name": "Ned Roy", "kind": "person", "roles": []})
    who = "ned"
    assert "outbox.delivered" not in chat.offered(hub, who)
    for action, tool, more in (("outbox.delivered", "do_it", {"note": "x"}), ("outbox.drop", "remove_it", {})):
        assert "read by members who read" in chat.refused(chat.do(hub, who, action, tool=tool, message=str(first), **more), "denied")
    chat.ok(chat.do(hub, "gus", "outbox.delivered", message=str(first), note="Phoned them"))
    chat.ok(chat.do(hub, "gus", "outbox.drop", tool="remove_it", message=str(held)))
    assert (desk.row(first)["status"], desk.row(held)["status"]) == ("delivered", "dropped")
