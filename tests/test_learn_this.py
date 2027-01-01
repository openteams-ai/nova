""""Learn this" (#789): the small link to a lesson on Setup's empty lists and on the forms the lessons are about. Who is shown it,
where, that it pushes nothing out of a dialog, and that "Not now" puts it away for that person alone."""
import re

import pytest

import test_lessons   # (it puts the recorder's folder on the path)
import setup as world

from nova import learn
from nova.hub import Hub
from nova.web.server import App

SETUP_LESSONS = [x for x in learn.in_folder(learn.HERE) if x.offer]
# an address of each place the lessons name, where it has a part of its own in it
AN_ADDRESS = {"/workflows/*/edit": "/workflows/repair/edit"}
THE_SCREEN = "/define/screens/report-a-repair"


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")


def at(lid: str) -> Hub:
    """The invented community centre as the lesson ``lid`` starts."""
    hub = Hub(None, pack=str(world.PACK))
    world.build(hub, lid)
    return hub


def page(hub, path: str, who: str = "david", dialog: bool = False) -> tuple[int, str]:
    code, _, body = App(hub, dev=True).handle("GET", path, {"cookie": f"nova_as={who}", **({"x-modal": "1"} if dialog else {})}, b"")
    return code, body.decode().partition("<main")[2]


def offered(hub, path: str, who: str = "david", dialog: bool = False) -> list[str]:
    """The lessons "Learn this" opens on the page."""
    code, main = page(hub, path, who, dialog)
    assert code in (200, 403), (path, code)
    return re.findall(r'data-learn-this><a href="/learn/([\w.-]+)"', main)


def not_now(hub, lid: str, who: str = "david", **head) -> tuple[int, dict]:
    code, got, _ = App(hub, dev=True).handle("POST", f"/learn/{lid}/not-now", {
        "cookie": f"nova_as={who}", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded", **head},
        b"_back=%2Frecords%2FSpace%2Fnew")
    return code, got


@pytest.mark.parametrize("lid, place", [(x.id, p) for x in SETUP_LESSONS for p in x.offer if p != learn.APPROVAL])
def test_each_place_a_lesson_names_offers_it_to_whoever_it_is_theirs(lid, place):
    hub = at(lid)
    path = AN_ADDRESS.get(place, place)
    assert offered(hub, path) == [lid]
    assert offered(hub, path, "emily") == []
    if hub.db.members.get("michael"):   # (the caretaker is there once the lesson that adds them has been taken)
        assert offered(hub, path, "michael") == []


def test_every_setting_up_lesson_but_the_picture_is_offered_somewhere():
    assert {x.id for x in learn.of_part(learn.in_folder(learn.HERE), "setup")} - {x.id for x in SETUP_LESSONS} == {"how-nova-fits"}


def test_a_list_offers_it_only_while_nothing_of_ones_own_is_in_it():
    hub = at("make-a-record-type")
    assert offered(hub, "/records/TypeDefinition") == ["make-a-record-type"]   # (the core's types are there from the start)
    assert offered(hub, "/records/RecordSpecification") == ["say-what-a-space-holds"]   # (and Standard)
    hub = at("all")
    for lid, path in (("make-a-record-type", "/records/TypeDefinition"), ("say-what-a-space-holds", "/records/RecordSpecification"),
                      ("make-a-space", "/records/Space"), ("make-a-dashboard", "/records/View")):
        assert offered(hub, path) == [], path
        form = next(p for x in SETUP_LESSONS if x.id == lid for p in x.offer if p.endswith("/new"))
        assert offered(hub, form) == [lid], form   # the form still offers it


def test_not_now_puts_it_away_for_that_person_alone_and_leaves_the_lesson_unfinished():
    hub = at("make-a-space")
    assert offered(hub, "/records/Space/new", "sarah") == ["make-a-space"]
    code, got = not_now(hub, "make-a-space")
    assert code == 303 and got["Location"] == "/records/Space/new"
    assert offered(hub, "/records/Space/new") == [] and offered(hub, "/records/Space") == []
    assert offered(hub, "/records/Space/new", "sarah") == ["make-a-space"]
    assert "make-a-space" not in learn.finished(hub, hub.member("david"))
    assert page(hub, "/learn/make-a-space")[0] == 200
    assert not_now(hub, "make-a-space", "sarah", **{"x-modal": "1"})[0] == 200   # the script's: answered, and nowhere to go


def test_a_lesson_that_was_taken_is_offered_no_more():
    hub = at("make-a-space")
    learn.finish(hub, hub.member("david"), "make-a-space")
    assert offered(hub, "/records/Space/new") == [] and offered(hub, "/records/Space/new", "sarah") == ["make-a-space"]


def test_in_a_dialog_it_is_under_the_form_and_on_a_page_on_the_line_of_the_crumbs():
    hub = at("make-a-space")
    _, main = page(hub, "/records/Space/new", dialog=True)
    inside = main[main.index("<div data-modal-body>"):]
    assert inside.index('<button class="primary">Create</button>') < inside.index('<div class="learn-under">') and main.count("data-learn-this") == 1
    _, main = page(hub, "/records/Space/new")
    assert re.search(r'<div class="crumbs">(?:(?!</div>).)*<span class="learn-this" data-learn-this>', main, re.S) and main.count("data-learn-this") == 1
    assert "learn-under" not in main


def test_a_screen_reader_hears_which_lesson_both_times():
    hub = at("make-a-space")
    _, main = page(hub, "/records/Space/new")
    said = '<span class="visually-hidden">: the lesson “Make a space”</span>'
    assert f"Learn this{said}</a>" in main and f"<button>Not now{said}</button>" in main


def test_a_change_that_waits_offers_how_to_approve_it_to_whoever_may_read_it():
    hub = at("approve-a-change")
    assert offered(hub, THE_SCREEN, "sarah") == ["approve-a-change"]
    assert offered(hub, THE_SCREEN, "michael") == []
    not_now(hub, "approve-a-change", "sarah")
    assert offered(hub, THE_SCREEN, "sarah") == []
    assert offered(at("say-what-a-space-holds"), THE_SCREEN, "sarah") == []   # nothing waits there


def test_a_change_of_a_workflow_that_waits_offers_it_too():
    hub = at("make-a-workflow")
    hub.propose_workflow(hub.member("david"), __import__("json").dumps(world.WORKFLOW))
    assert offered(hub, "/workflows/repair", "sarah") == ["approve-a-change"]


def test_the_pages_of_a_lesson_show_none():
    import record
    for x in record.every():
        if x.id == "make-a-space":
            with record.standing_still():
                hub, _ = record.organization(x)
            assert offered(hub, "/records/Space/new", x.who) == []


@pytest.mark.parametrize("wrong", [["records/Space"], ["//example.org/x"], ["/records/Space?x=1"], "/records/Space", [1], ["approve"]])
def test_an_offer_written_wrong_says_so(wrong):
    right = {"title": "T", "summary": "S", "minutes": 1, "as": "david", "step": [{"say": "Read", "do": "read"}]}
    assert learn.problems({**right, "offer": ["/records/Space", "/workflows/*/edit", "approval"]}) == []
    assert any(p.startswith("offer is") for p in learn.problems({**right, "offer": wrong}))
