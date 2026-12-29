"""What a person has (issue #553, phase 5 of #510): the open records they are the assignee of are in their Your work, once,
until the work on them is finished; they are told once when someone else gives them one; and past the date its type says a
record is due by, it is urgent to them (``nova/given.py``)."""

import json
import re
from dataclasses import replace
from datetime import timedelta

import pytest

from conftest import M, item_for, run_on, set_access, tree_org
from dmstree import NOVA, folder, space
from nova import schema
from nova.given import Given
from nova.live import Live
from nova.web import definitions_pages as pages
from nova.web.server import App
from test_assignee import ERRAND, HELPERS, approved, errand, in_force, leaves, walked, work
from test_assignee import has as whose
from test_mcp_model import call as chat_call
from test_mcp_model import ok
from test_subtasks import HEAD, edge, state
from test_type_form_roundtrip import _Posted

ERRAND = {**ERRAND, "due": "wanted", "lifecycle": {**ERRAND["lifecycle"], "terminal": ["done"]}, "field": [*ERRAND["field"], {"name": "wanted", "label": "Wanted by", "type": "date"}]}
BY_FIELD = {**ERRAND, "assignee": "helper"}


@pytest.fixture
def desk(hub):
    in_force(hub, ERRAND)
    hub._live = Live(hub)
    return hub


def give(hub, to, by="amara", by_date=None):
    """An errand someone makes, wanted by a day, and gives to someone."""
    ref = errand(hub, by=by, **({"wanted": by_date} if by_date else {}))
    hub.assign(M(hub, by), ref, to)
    return ref


def told(hub, who) -> list[str]:
    """The words of the open notices a person has."""
    return [i["title"] for i in hub.engine.inbox(M(hub, who)) if i["kind"] == "notice"]


def has(hub, who) -> list[str]:
    """The records in a person's Your work, of the kinds these tests make: the workshop has some of its own from the start."""
    return [g["ref"] for g in hub.given.of(M(hub, who), hub.engine.inbox(M(hub, who)))
            if g["rt"].id in ("Errand", "DocumentSpace", "DocumentFolder")]


class Page:
    """Your work, as ``who`` opens it: its sections, its red band and the sidebar's two counts."""

    def __init__(self, hub, who):
        code, _, body = App(hub, dev=True).handle("GET", "/", {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
        assert code == 200
        self.html = body.decode() if isinstance(body, bytes) else body
        self.main = self.html.split('<main id="main"', 1)[1]
        side = self.html.split('class="side"', 1)[1].split("</nav>", 1)[0].split("Your work</span>", 1)[1].split("</a>", 1)[0]
        red = re.search(r'title="(\d+) urgent"', side)
        count = re.search(r'<span class="count(?: also)?">(\d+)</span>', side)
        self.red, self.count = int(red.group(1)) if red else 0, int(count.group(1)) if count else 0
        self.band = self.main.split('class="urgent-band"', 1)[1].split("</section>", 1)[0] if 'class="urgent-band"' in self.main else ""

    def section(self, heading) -> str:
        """What is under a heading that counts its rows, whose count says how many there are."""
        n, rest = re.search(rf"<h2>{heading} \((\d+)\)</h2>(.*?)(?=<h2|<section|<details|$)", self.main, re.S).groups()
        assert rest.count("<tr><td") == int(n), heading
        return rest


# ------------------------------------------------------------------------------------------------- given
def test_a_record_given_to_someone_is_in_their_your_work_and_they_are_told_once(desk):
    hub = desk
    before = Page(hub, "noor").count
    ref = give(hub, "noor")
    key = hub.key_of(ref)
    assert told(hub, "noor") == [f"{M(hub, 'amara')['name']} gave you {key}."]    # by its key, never what it says
    page = Page(hub, "noor")
    row = page.section("Ready for you")
    assert key in row and "Order gloves" in row and f'href="/records/{ref}"' in row and ">Errand<" in row
    assert page.count == before + 1 and page.red == 0
    assert has(hub, "amara") == [] and "Order gloves" not in Page(hub, "amara").section("Ready for you")   # not whoever gave it
    hub.update_record(M(hub, "amara"), ref, {"summary": "Order more gloves"})
    assert len(told(hub, "noor")) == 1                                             # still theirs: not told again
    assert [e["data"]["told"] for e in hub.db.events.find({"action": "given.told", "subject": ref})] == [["noor"]]


def test_a_record_under_way_is_in_progress_with_whoever_has_it(desk):
    hub = desk
    ref = give(hub, "noor")
    assert "Order gloves" not in Page(hub, "noor").section("In progress with you")
    hub.move_record(M(hub, "noor"), ref, "under-way")
    page = Page(hub, "noor")
    assert "Order gloves" in page.section("In progress with you") and "Order gloves" not in page.section("Ready for you")


def test_given_to_someone_else_it_leaves_the_first_and_tells_the_second(desk):
    hub = desk
    ref = give(hub, "noor")
    hub.assign(M(hub, "amara"), ref, "liam")
    assert has(hub, "noor") == [] and told(hub, "noor") == []                      # the notice is done with it
    assert has(hub, "liam") == [ref] and len(told(hub, "liam")) == 1
    closed = [e["data"]["why"] for e in hub.db.events.find({"action": "notice.closed"}, sort=[("seq", 1)])]
    assert closed[-1:] == ["the record is with someone else now"]


def test_given_to_yourself_or_made_by_you_it_is_in_your_work_and_nobody_is_told(desk):
    hub = desk
    mine = errand(hub, by="amara")
    assert has(hub, "amara") == [mine] and told(hub, "amara") == []
    hub.assign(M(hub, "liam"), mine, "liam")                                       # and one taken from someone
    assert has(hub, "liam") == [mine] and told(hub, "liam") == [] == told(hub, "amara")


def test_a_field_that_says_who_has_it_gives_it_too(desk):
    hub = desk
    in_force(hub, BY_FIELD)
    ref = errand(hub, helper="noor")
    assert has(hub, "noor") == [ref] and told(hub, "noor") == [f"{M(hub, 'amara')['name']} gave you {hub.key_of(ref)}."]
    hub.update_record(M(hub, "amara"), ref, {"helper": "liam"})
    assert has(hub, "noor") == [] == told(hub, "noor") and len(told(hub, "liam")) == 1


# ------------------------------------------------------------------------------------------------- shown once, told once
def test_a_workflow_step_that_gives_someone_the_work_stands_for_the_record(desk):
    hub = desk
    walked(hub, work("fetch", HELPERS), under_way=work("bring"), doc=ERRAND)
    ref = errand(hub, helper="noor")
    item = item_for(hub, run_on(hub, ref, "errand-flow"), "fetch")
    assert hub.engine.item(item)["assignee"] == "noor" == whose(hub, ref)
    assert has(hub, "noor") == [] and len(told(hub, "noor")) == 1 and "Do fetch" in told(hub, "noor")[0]
    page = Page(hub, "noor")
    assert page.section("Ready for you").count("Order gloves") == 1 == page.count
    hub.engine.complete(M(hub, "noor"), item, {"note": "12"})
    assert whose(hub, ref) == "noor" and has(hub, "noor") == []                    # still theirs, and listed once: by the next step
    assert Page(hub, "noor").section("Ready for you").count("Order gloves") == 1


def test_work_that_comes_after_the_record_was_given_leaves_one_notice(desk):
    """The step's own words say what to do, so they stay, and the first notice is done."""
    hub = desk
    walked(hub, work("price"), under_way=work("fetch", HELPERS), doc=ERRAND)
    ref = errand(hub, by="amara", helper="liam")
    run = run_on(hub, ref, "errand-flow")
    hub.given.changed(M(hub, "amara"), ref, None, None)                            # (amara has it: nothing to tell)
    assert told(hub, "amara") == []
    hub.assign(M(hub, "noor"), ref, "liam")                                        # noor may not give the waiting work, only the record
    assert hub.engine.item(item_for(hub, run, "price"))["assignee"] is None and told(hub, "liam") == [
        f"{M(hub, 'noor')['name']} gave you {hub.key_of(ref)}."]
    hub.engine.complete(M(hub, "noor"), item_for(hub, run, "price"), {"note": "12"})
    assert hub.engine.item(item_for(hub, run, "fetch"))["assignee"] == "liam" and has(hub, "liam") == []
    assert len(told(hub, "liam")) == 1 and "Do fetch" in told(hub, "liam")[0]


def test_who_follows_the_record_by_the_same_field_is_told_once_of_being_given_it(desk):
    hub = desk
    in_force(hub, {**BY_FIELD, "followers": ["helper"]})
    ref = errand(hub)
    hub.update_record(M(hub, "amara"), ref, {"helper": "noor"})
    assert told(hub, "noor") == [f"{M(hub, 'amara')['name']} gave you {hub.key_of(ref)}."]
    hub.update_record(M(hub, "amara"), ref, {"summary": "Order more gloves"})       # a change of another kind: as a follower
    assert len(told(hub, "noor")) == 2
    page = Page(hub, "noor")                                                       # and it is listed once, not among what they follow too
    assert page.section("Ready for you").count("Order more gloves") == 1 and "home-led" not in page.main


def test_an_automation_gives_it_in_the_name_of_whoever_set_it_going(desk):
    """An automation writes the field: whoever's act set it going gave it, and is told nothing of giving it to themselves."""
    hub = desk
    in_force(hub, BY_FIELD)
    set_helper = ('[[start.do]]\nid = "to-liam"\naction = "record.update"\n[start.do.params]\nref = "{{run.record}}"\n'
                  '[start.do.params.set]\nhelper = "liam"\n')
    flow = HEAD.replace("pieces-flow", "to-liam").replace("Writeup", "Errand").replace('to = "draft"\n', "")
    approved(hub, "to-liam", flow.replace("[start]\n", '[trigger]\nevent = "record.created:Errand"\n[start]\n') + set_helper)
    mine = errand(hub, by="liam")
    assert hub.records.read(*mine.split("/"))["helper"] == "liam" and has(hub, "liam") == [mine] and told(hub, "liam") == []
    theirs = errand(hub, by="amara")
    assert told(hub, "liam") == [f"{M(hub, 'amara')['name']} gave you {hub.key_of(theirs)}."]


# ------------------------------------------------------------------------------------------------- nobody else, nothing more
def test_nothing_is_sent_or_shown_about_a_record_the_person_may_not_open(desk):
    hub = desk
    in_force(hub, BY_FIELD)   # a form offers everyone for a member field: it may name someone who cannot open the record
    sam = M(hub, "sam")                                                            # billing reads no service records
    ref = errand(hub, helper="sam")
    assert not hub.following.may_read(sam, ref) and whose(hub, ref) == "sam"
    assert hub.db.items.count({"kind": "notice", "assignee": "sam"}) == 0 and has(hub, "sam") == []
    assert not hub.db.events.exists({"action": "given.told", "subject": ref}) and "Order gloves" not in Page(hub, "sam").html


def test_a_finished_or_deleted_record_is_in_nobodys_work(desk):
    hub = desk
    noor, amara = M(hub, "noor"), M(hub, "amara")
    done, deleted = give(hub, "noor"), give(hub, "noor")
    assert len(told(hub, "noor")) == 2
    hub.move_record(noor, done, "done")
    assert has(hub, "noor") == [deleted] and len(told(hub, "noor")) == 1
    hub.move_record(noor, done, "open")                                            # taken up again: theirs again
    assert set(has(hub, "noor")) == {done, deleted}
    hub.move_record(noor, done, "done")
    hub.delete_record(amara, deleted, "made twice")
    assert has(hub, "noor") == [] and told(hub, "noor") == [] and Page(hub, "noor").section("Ready for you").count("Order gloves") == 0
    hub.assign(amara, done, "liam")                                                # a finished one asks nothing of anyone
    assert has(hub, "liam") == [] and told(hub, "liam") == [] and whose(hub, done) == "liam"


def test_a_record_is_finished_by_the_workflow_it_carries(desk):
    """Its type has another one now: the state it is in is where a new errand's work ends, and not this one's."""
    hub, noor = desk, M(desk, "noor")

    def under_way(flow, step) -> str:
        ref = errand(hub, by="noor")
        item = item_for(hub, run_on(hub, ref, flow), step)
        hub.engine.claim(noor, item)
        hub.engine.complete(noor, item, {"note": "12"})
        assert hub.records.read(*ref.split("/"))["status"] == "under-way"
        return ref
    walked(hub, work("price"), under_way=work("fetch"), doc=ERRAND)
    before = under_way("errand-flow", "price")
    short = HEAD.replace("pieces-flow", "short-flow").replace("Writeup", "Errand").replace('to = "draft"', 'to = "open"')
    approved(hub, "short-flow", short + state("open", work("ask")) + state("under-way") + edge("asked", "open", "under-way"))
    set_access(hub, "short-flow", exits={"asked": ["workshop-assistant"]})
    in_force(hub, {**ERRAND, "workflow": "short-flow", "lifecycle": {"field": "status", "initial": "open", "terminal": ["done"],
                                                                     "abandoned": {"open": "open"}}})
    after = under_way("short-flow", "ask")
    theirs = [g["ref"] for g in hub.given.of(noor)]
    assert before in theirs and after not in theirs


def test_a_space_and_a_folder_are_with_someone_and_in_nobodys_work(hub):
    tree_org(hub)
    where = space(hub, "Manual")
    one = folder(hub, "rana", "One", where)
    hub.assign(M(hub, "rana"), f"DocumentSpace/{where['id']}", "amara")
    hub.assign(M(hub, "rana"), f"DocumentFolder/{one['id']}", "amara")
    assert has(hub, "amara") == [] == told(hub, "amara")


def test_a_members_own_record_is_in_nobodys_work():
    """By its base, whatever its type is called and whatever stages an organization gives it."""
    errands = schema.parse(json.dumps(ERRAND))
    assert Given.has_work(errands) and not Given.has_work(replace(errands, ancestors=(schema.MEMBER_BASE,)))


def test_an_import_tells_nobody_of_each_record_it_brings(desk):
    hub = desk
    in_force(hub, BY_FIELD)
    rec = hub.create_record(M(hub, "amara"), "Errand", {"summary": "Order gloves", "helper": "noor"}, imported={"import": "i", "row": 1})
    ref = f"Errand/{rec['id']}"
    hub.update_record(M(hub, "amara"), ref, {"helper": "liam"}, imported={"import": "i", "row": 1})
    assert has(hub, "liam") == [ref] and told(hub, "liam") == told(hub, "noor") == []


def test_what_someone_who_left_had_is_told_in_one_notice(desk):
    hub = desk
    refs = [errand(hub, by="noor") for _ in range(3)]
    hub.move_record(M(hub, "noor"), refs[0], "done")
    hub.assign(M(hub, "noor"), refs[1], "liam")                                    # handed over first
    left = errand(hub, by="noor")
    before = len(hub.given.of(M(hub, "amara")))
    leaves(hub, "noor", asks="amara", approves="rana")
    n = len(hub.given.of(M(hub, "amara"))) - before                                # with what noor had in the workshop from the start
    assert set(has(hub, "amara")) == {refs[2], left} and whose(hub, refs[0]) == "amara"   # the first who can open an errand
    assert [t for t in told(hub, "amara") if "yours now" in t] == [f"{n} open records of {hub.member('noor')['name']}'s are yours now."]
    assert not any("gave you" in t for t in told(hub, "amara"))                    # one for them all, none for each


def test_what_an_automation_makes_is_in_the_work_of_whoever_it_goes_to_and_nobody_is_told(desk):
    hub = desk
    act = hub.track.append(M(hub, "noor"), "thing.asked", "x")
    ref = f"Errand/{hub.create_record(NOVA, 'Errand', {'summary': 'Order gloves'}, cause=act)['id']}"
    assert has(hub, "noor") == [ref] and told(hub, "noor") == []
    ref = f"Errand/{hub.create_record(NOVA, 'Errand', {'summary': 'Order gloves'})['id']}"   # and with nobody behind it
    assert ref in has(hub, whose(hub, ref)) and told(hub, whose(hub, ref)) == []


# ------------------------------------------------------------------------------------------------- when it is due
def test_past_its_due_date_it_is_urgent_to_whoever_has_it_and_the_sidebar_agrees(desk, frozen_clock):
    hub = desk
    today = hub.engine.now().date()
    late = give(hub, "noor", by_date=(today - timedelta(days=1)).isoformat())
    page = Page(hub, "noor")
    assert page.red == page.band.count('class="u-row"') == 1 and hub.record_type("Errand").label in page.band
    assert f'href="/records/{late}"' in page.band and "Overdue" in page.band and "Overdue" in page.section("Ready for you")
    give(hub, "noor", by_date=today.isoformat())                                   # due by the end of today: not late
    page = Page(hub, "noor")
    assert page.red == page.band.count('class="u-row"') == 1 and "Due in" in page.section("Ready for you")
    assert has(hub, "noor")[0] == late                                             # the first due first
    assert Page(hub, "amara").band.count("Order gloves") == 0


def test_the_chats_inbox_lists_it_too(desk):
    hub = desk
    assert "records" not in ok(chat_call(hub, "noor", "list_inbox"))
    ref = give(hub, "noor", by_date="2027-01-05")
    (row,) = ok(chat_call(hub, "noor", "list_inbox"))["records"]
    assert (row["record"], row["key"], row["title"], row["state"]) == (ref, hub.key_of(ref), "Order gloves", "Open")
    assert row["due_at"].startswith("2027-01-06T")                                 # the end of that day in the organization


# ------------------------------------------------------------------------------------------------- the type says when it is due
def test_a_type_names_a_date_of_one_value_and_one_under_it_takes_it(desk):
    def problems(**said):
        with pytest.raises(schema.DefinitionError) as refused:
            schema.parse(json.dumps({**ERRAND, **said}))
        return refused.value.problems
    assert problems(due="wantd") == ["due: there is no field 'wantd' (did you mean \"wanted\"?)"]
    assert problems(due="helper") == ["due: helper is member; it is a date or a time of one value"]
    in_force(desk, {"id": "LongErrand", "label": "Long errand", "extends": "Errand"})
    assert desk.record_type("LongErrand").due == "wanted"


def form(doc, **more) -> str:
    return pages.render_builder(doc, did=doc["id"], types=[], classes=[], module_fields=[], problems=more.pop("problems", []), note="",
                                notice="", ok=False, focus="", **more)


def test_the_type_form_offers_the_dates_and_saves_the_one_chosen():
    page = form(ERRAND)
    body = re.search(r'<select name="t.due".*?</select>', page, re.S).group(0)
    assert re.findall(r'<option value="([^"]*)"( selected)?>', body) == [("", ""), ("wanted", " selected")]   # only a date, never the person
    posted = _Posted()
    posted.feed(page)
    assert pages.doc_from_form(posted.fields)["due"] == "wanted"
    posted.fields["t.due"] = [""]
    assert "due" not in pages.doc_from_form(posted.fields)
    said = "due: helper is member; it is a date or a time of one value"
    assert pages.locate(said, ERRAND) == "b-due" and 'id="b-due-err"' in form({**ERRAND, "due": "helper"}, problems=[said])
