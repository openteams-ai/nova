"""The portal and records that are limited to some people (#682, ``nova/limits.py``): the customer it may be about is told of none of them, by a
list, a form, an answer or an address typed by hand, and signs in as before; and who sees a record there (``portal.shows``), asked before it is
limited. The sailing school of tests/packs/sailing-school and the workshop, both invented."""
import base64
import json

import pytest

import test_portal as shop
from conftest import M, notices_told
from nova import limits
from nova.hub import Invalid, NotFound
from nova.portal import Portal, Shown, shows
from nova.web.server import App
from test_limits_everywhere import asked
from test_portal_asks_and_consent import PACK
from test_portal_uploads_and_checklists import (NUMBER, PDF, api, browser_signs_in, certificates, portal_app, sailor, school,  # noqa: F401
                                                signed_in, with_portal)

NOTHING = (404, {"error": "not_found", "says": "There is nothing to show here. Start again."})   # what an address that never was is told
NOT_ONLINE = (403, {"error": "denied", "says": "This cannot be done online. Call the organization."})


def limit(h, ref: str, people=("ruth",), groups=()) -> None:
    h.write_limit(h.member(people[0]), ref, limits.SEE, list(people), list(groups))


def lift(h, ref: str) -> None:
    h.db.records.update({"_id": ref}, {"$unset": {"limits.see": ""}})
    limits.mark(h, [ref])


def enrolled(h, ref: str, season="2027", **more) -> str:
    rec = h.create_record(h.member("ruth"), "Enrolment", {"sailor": ref, "season": season, "status": "open", "still_needed": ["A waiver"], **more})
    return f"Enrolment/{rec['id']}"


def in_force(h, *types: dict) -> None:
    for t in types:
        h.approve(h.member("ruth"), "type", t["id"], h.propose("type", h.member("ruth"), json.dumps(t))["version"], alone="nobody else may")


def school_type(tid: str, *fields: dict, **more) -> dict:
    with open(f"{PACK}/types/{tid}.json") as f:
        t = json.load(f)
    return {**t, **more, "field": [*t["field"], *fields]}


def sent(h, tok: str, op: str, submit: str, **data) -> str:
    """A form sent from the person's page: the address of its answer."""
    me = api(h, "session", {"session": tok})[1]
    status, got = api(h, op, {"session": tok, "form": me["form"], "submit": submit * 20, **data})
    assert status == 200, got
    return got["done"]


# ------------------------------------------------------------------------------------ lists, forms and answers
def test_a_limited_record_is_in_no_list_of_whom_it_is_about(school):  # noqa: F811
    p, ref, tok = signed_in(school)
    before = api(school, "me", {"session": tok})
    one, other = enrolled(school, ref), enrolled(school, ref, "2028")
    limit(school, one)
    assert [c["title"] for c in p.checklists(ref)] == ["2028 enrolment"]
    limit(school, other)
    assert api(school, "me", {"session": tok}) == before   # as if there never had been one
    b = shop.Browser(portal_app(school))
    browser_signs_in(b)
    page = b.go("GET", "/me")[2]
    assert "Still needed" not in page and "enrolment" not in page and "limited" not in page
    lift(school, one)
    assert [c["title"] for c in p.checklists(ref)] == ["2027 enrolment"]


def test_the_answer_to_a_form_says_nothing_of_what_is_limited_since(school):  # noqa: F811
    p, ref, tok = signed_in(school)
    files = [{"name": n, "data": base64.b64encode(PDF).decode()} for n in ("waiver.pdf", "badge.pdf")]
    done = sent(school, tok, "upload", "u", upload="certificates", noticed=True, files=files)
    at = lambda: api(school, "done", {"session": tok, "id": done})   # noqa: E731
    told = {"what": "upload", "state": "done", "result": {"upload": "certificates", "count": 2, "names": ["waiver.pdf", "badge.pdf"]}}
    assert at() == (200, told)
    by = {c["file"]["name"]: f"Certificate/{c['id']}" for c in certificates(school, ref).values()}
    limit(school, by["waiver.pdf"])
    assert at() == (200, {**told, "result": {"upload": "certificates", "count": 1, "names": ["badge.pdf"]}})
    limit(school, by["badge.pdf"])
    assert at() == NOTHING == api(school, "done", {"session": tok, "id": "never-was"})
    assert p.sent_today(ref, "certificates") == 2   # what they may still send today says nothing either, and is no more than before


def test_a_limited_request_is_in_nothing_they_are_told_and_counts_for_nothing(school):  # noqa: F811
    p, ref, tok = signed_in(school)
    ask = lambda c: sent(school, tok, "book", c, kind="book-lesson", answers={"crew": "2"})   # noqa: E731
    done = [ask("a"), ask("b")]
    assert len(p.open_requests(ref)) == 2 == p.limits(ref)["book-lesson"]["open"]
    assert api(school, "done", {"session": tok, "id": done[0]})[1]["result"]["requested"] is True
    for r in school.records.search("Lesson", limit=None):
        limit(school, f"Lesson/{r['id']}")
    assert p.open_requests(ref) == [] and p.limits(ref)["book-lesson"]["open"] == 0
    assert [api(school, "done", {"session": tok, "id": d}) for d in done] == [NOTHING, NOTHING]
    ask("c")
    assert len(p.open_requests(ref)) == 1


def test_a_limited_visit_is_not_coming_up_and_cannot_be_cancelled_by_its_address(hub):
    p, ref, tok = shop.signed_in(hub)
    me = lambda op, **data: shop.api(hub, op, {"session": tok, "form": p.session(tok)["form"], **data})   # noqa: E731
    done = me("book", submit="b" * 20, kind="forms", slot=shop.later_slot(p)["value"], answers={"reason": "a form for my employer"})[1]["done"]
    booked = p.upcoming(ref)[0]
    assert me("done", id=done)[1]["result"]["when"] == booked["when"]
    limit(hub, booked["ref"], ["jo"])
    assert p.upcoming(ref) == [] and p.limits(ref)["forms"]["open"] == 0 and me("me")[1]["requests"] == []
    assert me("done", id=done) == NOTHING
    assert me("cancel", submit="c" * 20, booking=booked["ref"]) == me("cancel", submit="d" * 20, booking="Visit/never-was")
    assert hub.records.read(*booked["ref"].split("/"))["status"] == "planned"
    lift(hub, booked["ref"])
    gone = me("cancel", submit="e" * 20, booking=booked["ref"])[1]["done"]
    assert me("done", id=gone) == (200, {"what": "cancel", "state": "done", "result": {"when": booked["when"], "kind": booked["kind"]}})
    limit(hub, booked["ref"], ["jo"])
    assert me("done", id=gone) == NOTHING


def test_an_answer_of_two_records_is_gone_with_either(hub):
    """A request, and the visit that its workflow booked for it: what the answer says is of both."""
    p, ref, _ = shop.signed_in(hub)
    both = [shop._condition(hub, ref, w) for w in ("Rattle", "Leak")]
    done = p.once(ref, "z" * 20, "book", lambda: {"when": "Monday", "records": both})
    assert p.answer(ref, done)["result"] == {"when": "Monday"}
    for one in both:
        limit(hub, one, ["jo"])
        with pytest.raises(NotFound, match="There is nothing to show here"):
            p.answer(ref, done)
        lift(hub, one)
    assert p.answer(ref, done)["result"] == {"when": "Monday"}


def test_the_same_request_sent_again_says_nothing_of_the_first_that_is_limited(hub):
    p, ref, tok = shop.signed_in(hub)
    slot, asked = shop.later_slot(p)["value"], {"reason": "my knee hurts", "urgency": "routine"}
    first = p.book(ref, "new-concern", slot, asked)
    limit(hub, hub.engine.run(first["run"])["record"], ["jo"])
    again = p.book(ref, "new-concern", None, asked)
    assert again == {"run": None, "kind": first["kind"], "mode": "request", "when": None, "with": None, "failed": False, "requested": True,
                     "closed": first["closed"]}


def test_a_limited_record_is_none_that_a_form_can_be_about(hub):
    p = shop._about(hub)
    _, ref, tok = shop.signed_in(hub, p)
    one, other = shop._condition(hub, ref, "Rattle"), shop._condition(hub, ref, "Leak")
    asked = lambda about: p.book(ref, "new-concern", None, {"reason": "it is worse", "urgency": "routine"}, about)   # noqa: E731
    limit(hub, one, ["jo"])
    assert [c["ref"] for c in shop.api(hub, "slots", {"session": tok, "kind": "new-concern"})[1]["about"]] == [other]
    for wrong in (one, "Fault/never-was"):
        with pytest.raises(Invalid) as exc:
            asked(wrong)
        assert exc.value.problems == [p.say("choose_about")]
    limit(hub, other, ["jo"])
    with pytest.raises(Invalid) as exc:
        asked(one)
    assert exc.value.problems == [p.say("nothing_about")]


def test_a_record_of_theirs_is_called_nothing_of_another_that_is_not_theirs_or_is_limited(school):  # noqa: F811
    """Undo: ``shut=`` in ``Portal._title``; then each half of what ``_not_theirs`` asks."""
    in_force(school, school_type("Enrolment", {"name": "buddy", "label": "Buddy", "type": "reference", "target": ["Sailor"]},
                                 {"name": "after", "label": "After", "type": "reference", "target": ["Enrolment"], "list": True},
                                 {"name": "coach", "label": "Coach", "type": "member"}, title="{season} enrolment[ with {buddy}][ by {coach}][ after {after}]"))
    p, ref, _ = signed_in(school)
    ann = f"Sailor/{school.create_record(school.member('ruth'), 'Sailor', {'name': 'Ann Reid'})['id']}"
    first, second, hers = enrolled(school, ref, "2025", status="ready"), enrolled(school, ref, "2026", status="ready"), enrolled(school, ann, "2024")
    enrolled(school, ref, buddy=ann, coach="ruth", after=[first, hers, second])
    called = lambda: p.checklists(ref)[0]["title"]   # noqa: E731
    coach = school.member("ruth")["name"]
    assert called() == f"2027 enrolment by {coach} after 2025 enrolment, 2026 enrolment"
    limit(school, first)
    assert called() == f"2027 enrolment by {coach} after 2026 enrolment"
    limit(school, second)
    assert called() == f"2027 enrolment by {coach}"


# ------------------------------------------------------------------------------------ their own record
@pytest.mark.parametrize("by", ["a limit", "a private space"])
def test_who_may_open_their_own_record_does_not_stop_them_from_signing_in(school, monkeypatch, by):  # noqa: F811
    """A limit on a sailor's own record and a private space it is in do the same: they sign in, see nothing that is kept in it, and what they
    ask for, which the portal's member would make, is refused in words that say nothing of either."""
    if by == "a limit":
        ref = sailor(school)
        enrolled(school, ref)
        limit(school, ref)
    else:   # no paper of theirs can be in a portal then (``Hub._portal_problems``)
        monkeypatch.setattr(school, "pack", with_portal(school, lambda p: [p.pop(k) for k in ("uploads", "checklists")]))
        in_force(school, {"id": "Fleet", "label": "Fleet", "plural": "Fleets", "scheme": "sailors", "title": "{name}",
                          "members": {"field": "crew", "restricted": "closed"},
                          "field": [{"name": "name", "required": True}, {"name": "crew", "type": "member", "list": True}, {"name": "closed", "type": "boolean"}]},
                 school_type("Sailor", {"name": "fleet", "label": "Fleet", "type": "reference", "target": ["Fleet"], "required": True}, access={"scope": "fleet"}))
        fleet = school.create_record(school.member("ruth"), "Fleet", {"name": "Quiet", "closed": True, "crew": ["ruth"]})
        ref = sailor(school, fleet=f"Fleet/{fleet['id']}")
    p = Portal(school, dev=True)
    assert school.kept_from(p.member, ref)
    got = p.begin_sign_in(NUMBER, {}, client="10.0.0.9")
    tok = p.finish_sign_in(got["challenge"], got["dev_code"], client="10.0.0.9")
    assert p.session(tok)["record"] == ref
    status, me = api(school, "me", {"session": tok})
    assert (status, me["upcoming"], me["requests"], me["checklists"]) == (200, [], [], [])
    ask = {"session": tok, "form": me["form"], "submit": "a" * 20}
    assert api(school, "book", {**ask, "kind": "book-lesson", "answers": {"crew": "2"}}) == NOT_ONLINE
    assert school.db.events.exists({"action": "access.denied", "subject": ref, "actor": p.member["id"]})   # which tells the organization
    if by == "a limit":
        files = [{"name": "waiver.pdf", "data": base64.b64encode(PDF).decode()}]
        assert api(school, "upload", {**ask, "upload": "certificates", "noticed": True, "files": files}) == NOT_ONLINE
        assert not certificates(school) and p.notices_due(ref)   # nothing of it was kept, nor that they read what is said first


def test_what_they_send_is_taken_and_not_told_of_while_the_portal_s_group_is_on_the_limit(school):  # noqa: F811
    p, ref, tok = signed_in(school)
    limit(school, ref, groups=["sail-online"])
    files = [{"name": "waiver.pdf", "data": base64.b64encode(PDF).decode()}]
    done = sent(school, tok, "upload", "u", upload="certificates", noticed=True, files=files)
    assert api(school, "done", {"session": tok, "id": done}) == (
        200, {"what": "upload", "state": "done", "result": {"upload": "certificates", "count": 1, "names": []}})
    done = sent(school, tok, "book", "b", kind="book-lesson", answers={"crew": "2"})
    told = api(school, "done", {"session": tok, "id": done})[1]["result"]
    assert (told["requested"], told["run"], told["when"]) == (True, None, None)   # it came in: they need not send it again
    assert len(certificates(school, ref)) == 1 == len(school.records.search("Lesson", subject=ref)) and p.open_requests(ref) == []


def test_a_paper_that_is_not_kept_in_their_record_is_taken_in_though_that_is_limited(school):  # noqa: F811
    loose = school_type("Certificate")
    loose.pop("part_of")
    in_force(school, loose)
    p, ref, _ = signed_in(school)
    limit(school, ref)
    got = p.upload(ref, "certificates", [("waiver.pdf", PDF)], noticed=True)
    assert (got["count"], got["names"]) == (1, []) and len(certificates(school, ref)) == 1   # it came; it is limited as their record is


# ------------------------------------------------------------------------------------ who sees a record there
def test_who_sees_a_record_in_the_portal_is_said_before_it_is_limited(school):  # noqa: F811
    ruth = school.member("ruth")
    p, ref, _ = signed_in(school)
    other = sailor(school, "S-200", name="Bo Hart")
    assert shows(school, ref, ruth) == Shown(sends=True)   # nothing there says anything of their own record, but they send by it
    one, theirs = enrolled(school, ref), enrolled(school, other)
    assert shows(school, one, ruth) == shows(school, school.records.read(*one.split("/")), ruth) == Shown(True, ("Jo Hatfield",))
    assert shows(school, ref, ruth) == Shown(True, ("Jo Hatfield",), sends=True)   # by what is kept in it
    assert shows(school, theirs, ruth).names == ("Bo Hart",)
    assert shows(school, one) == Shown(True, others=1)
    school.set_roles(ruth, "nell", [])
    assert not school.may(school.member("nell"), "view", ref) and shows(school, one, school.member("nell")) == Shown(True, others=1)
    limit(school, one)
    assert shows(school, one, ruth) == Shown() and shows(school, ref, ruth) == Shown(sends=True)
    limit(school, ref)
    assert shows(school, ref, ruth) == Shown()


def test_nobody_sees_in_the_portal_what_no_page_of_it_tells(school, monkeypatch):  # noqa: F811
    ruth = school.member("ruth")
    p, ref, tok = signed_in(school)
    one = enrolled(school, ref)
    school.update_record(ruth, one, {"status": "ready"})   # the checklist is of the open ones
    enrolled(school, ref, "2028")
    assert shows(school, one, ruth) == Shown()             # they see another of theirs, and not this one
    school.update_record(ruth, one, {"status": "open"})
    assert shows(school, one, ruth).somebody
    school.update_record(ruth, ref, {"email": ""})         # no code can be sent to them
    assert shows(school, one, ruth) == Shown() == shows(school, ref, ruth)
    school.update_record(ruth, ref, {"email": "jo@example.org"})
    monkeypatch.setattr(school, "pack", with_portal(school, lambda p: p.clear()))
    assert shows(school, one, ruth) == Shown()


def test_a_request_and_a_paper_just_sent_are_seen_by_whom_they_are_about(school):  # noqa: F811
    ruth = school.member("ruth")
    p, ref, tok = signed_in(school)
    p.book(ref, "book-lesson", None, {"crew": "2"})
    lesson = f"Lesson/{school.records.search('Lesson', limit=1)[0]['id']}"
    assert shows(school, lesson, ruth) == Shown(True, ("Jo Hatfield",))
    p.upload(ref, "certificates", [("old.pdf", PDF)], noticed=True)
    old = next(iter(certificates(school, ref)))
    assert shows(school, f"Certificate/{old}", ruth) == Shown()   # in no list, and nobody has an answer that names it
    files = [{"name": "waiver.pdf", "data": base64.b64encode(PDF).decode()}]
    sent(school, tok, "upload", "u", upload="certificates", noticed=True, files=files)
    new = next(c for c in certificates(school, ref) if c != old)
    assert shows(school, f"Certificate/{new}", ruth).somebody


def test_a_visit_and_what_a_form_may_be_about_are_seen_by_whom_they_are_about(hub):
    p = shop._about(hub)
    _, ref, _ = shop.signed_in(hub, p)
    fault, visit = shop._condition(hub, ref, "Rattle"), shop._booked_forms(hub, p, ref)[0]["ref"]
    names = shows(hub, visit, M(hub, "jo")).names
    assert names == shows(hub, fault, M(hub, "jo")).names == (hub.short_title(hub.records.read(*ref.split("/"))),)


# ------------------------------------------------------------------------------------ what they send about a limited record (#764)
def on(h, ref: str):
    """The people and groups of the limit on a record itself, or None."""
    see = ((h.db.records.get(ref) or {}).get("limits") or {}).get("see")
    return see and (see["people"], see["groups"])


def loose_papers(h) -> None:
    """Papers that are not kept in the record of whom they are about."""
    paper = school_type("Certificate")
    paper.pop("part_of")
    in_force(h, paper)


def sends(h, p, ref, name="waiver.pdf") -> tuple[str, dict]:
    got = p.upload(ref, "certificates", [(name, PDF)], noticed=True)
    return next(f"Certificate/{i}" for i, c in certificates(h, ref).items() if c["file"]["name"] == name), got


def test_a_paper_starts_with_the_limit_on_the_record_of_whoever_sent_it(school):  # noqa: F811
    loose_papers(school)
    p, ref, _ = signed_in(school)
    one, got = sends(school, p, ref)
    assert on(school, one) is None and got["names"] == ["waiver.pdf"]
    limit(school, ref, ["ruth"], ["sail-lead"])
    two, got = sends(school, p, ref, "badge.pdf")
    assert on(school, two) == (["ruth"], ["sail-lead"]) and on(school, one) is None
    assert (got["count"], got["names"]) == (1, [])   # it came in; what is limited is not named here
    assert not school.may(school.member("gus"), "view", two) and school.may(school.member("ruth"), "view", two)
    ev = school.db.events.find_one({"action": "limit.set", "subject": two})
    assert ev["actor"] == "hub" and school.db.events.get(ev["cause"])["action"] == "record.created"


def test_a_paper_starts_with_the_limit_of_what_still_asks_for_one(school):  # noqa: F811
    """An enrolment that still needs a waiver, and is limited: the portal doesn't tell of it, and what is sent may be for it."""
    p, ref, _ = signed_in(school)
    asks = enrolled(school, ref)
    enrolled(school, ref, "2028")
    limit(school, asks)
    one, got = sends(school, p, ref)
    assert on(school, one) == (["ruth"], []) and got["names"] == []
    school.update_record(school.member("ruth"), asks, {"still_needed": []})   # it asks for nothing more
    assert on(school, sends(school, p, ref, "badge.pdf")[0]) is None


def test_what_is_sent_about_two_limited_records_is_for_who_is_on_both(school):  # noqa: F811
    p, ref, _ = signed_in(school)
    for season, people in (("2027", ["ruth", "gus"]), ("2028", ["gus", "nell"])):
        limit(school, enrolled(school, ref, season), people)
    assert on(school, sends(school, p, ref)[0]) == (["gus"], [])
    limit(school, enrolled(school, ref, "2029"), ["ruth"])
    assert on(school, sends(school, p, ref, "badge.pdf")[0]) == ([], [])   # nobody: the organization's owner opens it


def test_a_paper_kept_in_a_limited_record_needs_no_limit_of_its_own(school):  # noqa: F811
    p, ref, _ = signed_in(school)
    limit(school, ref, ["ruth"], ["sail-online"])
    one, _ = sends(school, p, ref)
    assert on(school, one) is None and limits.limited(school, [one]) == {one}


def test_what_a_form_s_work_makes_starts_with_the_limit_on_whoever_sent_it(school):  # noqa: F811
    """Only a form of the portal's: the same work started by staff makes what it makes as it did."""
    lesson = school_type("Lesson")
    lesson.pop("part_of")
    in_force(school, lesson)
    p, ref, _ = signed_in(school)
    limit(school, ref, ["ruth"], ["sail-online"])
    p.book(ref, "book-lesson", None, {"crew": "2"})
    made = [f"Lesson/{r['id']}" for r in school.records.search("Lesson", limit=None)]
    assert [on(school, x) for x in made] == [(["ruth"], ["sail-online"])]
    school.engine.start(school.member("ruth"), "sail-lesson", record=ref, inputs={"crew": "3"})
    assert [on(school, f"Lesson/{r['id']}") for r in school.records.search("Lesson", limit=None) if f"Lesson/{r['id']}" not in made] == [None]


def test_what_a_step_of_a_form_s_work_makes_starts_with_it_too(school):  # noqa: F811
    from nova.engine import act_record_create
    p, ref, _ = signed_in(school)
    asked = enrolled(school, ref)
    limit(school, asked)
    run = {"id": None, "record": asked, "subject": ref, "started_by": p.member["id"], "ctx": {}}
    step = type("Step", (), {"id": "make"})()
    make = lambda **more: act_record_create(school.engine, {**run, **more}, step, {"type": "Sailor", "data": {"name": "Bo Hart"}}, school.member("ruth"))["reference"]   # noqa: E731
    assert on(school, make()) == (["ruth"], []) and on(school, make(started_by="gus")) is None


def test_a_record_made_under_the_one_a_form_s_work_is_about_starts_with_it_too(school):  # noqa: F811
    child = school_type("Enrolment", {"name": "lesson", "label": "Lesson", "type": "reference", "target": ["Lesson"]})
    child.pop("part_of")
    in_force(school, child)
    p, ref, _ = signed_in(school)
    lesson = f"Lesson/{school.create_record(school.member('ruth'), 'Lesson', {'sailor': ref, 'stage': 'asked'})['id']}"
    limit(school, lesson)
    run = school.db.runs.find_one({"record": lesson})
    make = lambda who: school.engine.make_child_record(   # noqa: E731
        {**run, "started_by": who}, {"type": "Enrolment", "data": {"season": "2027", "status": "open"}}, school.member("ruth"))["reference"]
    assert on(school, make(p.member["id"])) == (["ruth"], []) and on(school, make("gus")) is None


def test_a_visit_that_a_form_s_work_books_starts_with_it_too(hub):
    from nova.engine import act_booking_book
    p = shop._about(hub)
    _, ref, _ = shop.signed_in(hub, p)
    fault = shop._condition(hub, ref, "Rattle")
    limit(hub, fault, ["jo"])
    book = lambda who, at: act_booking_book(   # noqa: E731
        hub.engine, {"id": None, "record": fault, "subject": ref, "started_by": who, "ctx": {}}, None,
        {"slot": f"2027-03-02T{at}|liam", "subject": ref}, M(hub, "jo"))["reference"]
    assert on(hub, book(p.member["id"], "09:00")) == (["jo"], []) and on(hub, book("jo", "09:30")) is None


# ------------------------------------------------------------------ what came in that nobody may open
def told(h, who: str) -> list[dict]:
    """The notices somebody has of it."""
    return notices_told(h, {"assignee": who, "title": "Something came in through the portal that nobody may open"}, who=who)


def test_the_policy_owners_are_told_once_that_something_came_in_that_nobody_may_open(school, frozen_clock):  # noqa: F811
    """When it came and what to do; nothing of the paper, of who sent it, or of the records it was sent about."""
    h = school
    h.authz.write([("organization:main", "policy_owner", "member:nell")])
    p, ref, _ = signed_in(h)
    asks = [enrolled(h, ref, "Spring"), enrolled(h, ref, "Summer")]   # words: digits could stand in an id of what is looked through
    limit(h, asks[0], ["ruth"])
    limit(h, asks[1], ["gus"])
    p.upload(ref, "certificates", [("waiver.pdf", PDF), ("badge.pdf", PDF + b"2")], noticed=True)
    papers = [f"Certificate/{i}" for i in certificates(h, ref)]
    assert len(papers) == 2 and not any(h.may(m, "view", x) for m in h.members("person") for x in papers)
    for who, where in (("ruth", "/settings/limits"), ("nell", "/team/ruth")):
        (one,) = told(h, who)
        assert "It came in at 2026-12-08 13:00." in one["output"]["summary"] and "“Limits nobody can open”" in one["output"]["summary"]
        assert one["output"]["where"] == where and one["cause"] is None
        all_of_it = json.dumps([one, list(h.db.items.find({"kind": "notice", "assignee": who})), h.db.runs.get(one["run_id"]), h.db.events.find_one({"action": "approval.owners_told"})], default=str)
        for x in (ref, *asks, *papers):
            assert x not in all_of_it and x.partition("/")[2] not in all_of_it and h.key_of(x) not in all_of_it
        assert not [w for w in ("waiver", "badge", "Hatfield", NUMBER, "Spring", "Summer", "Certificate", "Enrolment") if w in all_of_it]
    assert told(h, "gus") == []


def test_nobody_is_told_where_somebody_may_open_what_came_in(school):  # noqa: F811
    p, ref, _ = signed_in(school)
    for season, people in (("2027", ["ruth", "gus"]), ("2028", ["gus", "nell"])):
        limit(school, enrolled(school, ref, season), people)
    sends(school, p, ref)
    assert told(school, "ruth") == []


@pytest.mark.usefixtures("at_a_page")
def test_the_owner_puts_somebody_on_it_who_may_open_it_then(school):  # noqa: F811
    """Also where one of the limits is that of what it is kept in: its own names nobody then, so that the owner finds it on their page."""
    p, ref, _ = signed_in(school)
    limit(school, ref, ["ruth"], ["sail-online"])
    limit(school, enrolled(school, ref), ["gus"])
    one, _ = sends(school, p, ref)
    ruth = school.member("ruth")
    assert on(school, one) == ([], []) and len(told(school, "ruth")) == 1 and [x.limit.on for x in school.stuck_limits(ruth)] == [one]
    page = asked(App(school, dev=True), "ruth", "/settings/limits")[1]
    assert "Nobody is on its limit: it came in about records that no one person may open all of." in page
    assert school.key_of(one) in page and "waiver" not in page and "Hatfield" not in page
    school.open_limit(ruth, one, limits.SEE, "ruth", "A paper came in")
    assert school.may(ruth, "view", one) and not school.may(school.member("gus"), "view", one) and school.stuck_limits(ruth) == []


def test_they_are_told_also_where_the_only_limit_is_that_of_what_it_is_kept_in(school):  # noqa: F811
    p, ref, _ = signed_in(school)
    limit(school, ref, ["nell"], ["sail-online"])
    school.db.members.set("nell", {"status": "disabled"})
    one, _ = sends(school, p, ref)
    (it,) = told(school, "ruth")
    assert on(school, one) is None and it["output"]["where"] == "/team"
    assert "Whoever is on one of these limits changes who is on it." in it["output"]["summary"] and "Limits nobody can open" not in it["output"]["summary"]


def test_a_record_whose_own_fields_say_who_may_see_it_is_for_who_is_on_both(school):  # noqa: F811
    from nova.engine import act_record_create
    boat = {"id": "Outing", "label": "Outing", "plural": "Outings", "scheme": "sailors", "title": "{name}", "members": {"field": "people", "restricted": "private"},
            "field": [{"name": "name", "required": True}, {"name": "people", "label": "People", "type": "member", "list": True}, {"name": "private", "type": "boolean"}]}
    in_force(school, boat)
    p, ref, _ = signed_in(school)
    asked_for = enrolled(school, ref)
    limit(school, asked_for, ["ruth", "nell"])
    run = {"id": None, "record": asked_for, "subject": ref, "started_by": p.member["id"], "ctx": {}}
    made = act_record_create(school.engine, run, type("Step", (), {"id": "make"})(), {"type": "Outing", "data": {
        "name": "Round the bay", "people": ["ruth", "gus"], "private": True}}, school.member("ruth"))["reference"]
    assert on(school, made) == (["ruth"], [])
    school.update_record(school.member("ruth"), made, {"name": "Round the islands"})   # a write that says nothing of who is in it
    assert on(school, made) == (["ruth"], [])
