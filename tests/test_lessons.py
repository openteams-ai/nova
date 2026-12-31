"""The lessons (``nova/learn.py``, #601): what they show is what Nova draws now, holds nothing that runs or loads, and what a person
finished is theirs alone."""
import json
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest
from conftest import dms_org, tree_org

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts" / "lessons"))
import record

from nova import definitions, learn
from nova.hub import NotFound
from nova.web import lesson_player
from nova.web.server import App
from test_assignee import errand, in_force
from test_who_has_it import ERRAND

LESSONS = {x.id: x for x in record.every() if not x.draft}   # a draft has no pages yet
every_lesson = pytest.mark.parametrize("lid", LESSONS)
AGAIN = ("{lid}: Nova does not draw this as the lesson keeps it: {what}. If the page is right as it is now, draw the lessons again:"
         " python scripts/lessons/record.py (with --walk when a page asks Nova for something else, or a step changed)")


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")


def not_as_kept(it: learn.Lesson) -> list[str]:
    """What Nova draws otherwise than the lesson keeps it."""
    kept = it.kept()
    if kept["lesson"] != it.written():
        return ["its steps were changed"]
    now = record.drawn(it, kept["asked"])["asked"]
    said = [f"{a['method']} {a['path']}, line {next((n for n, (x, y) in enumerate(zip(a.get('lines', []), b.get('lines', [])), 1) if x != y), 0)}"
            for a, b in zip(kept["asked"], now) if a != b]
    return said or ([] if len(now) == len(kept["asked"]) else ["the number of its pages"])


# ------------------------------------------------------------------------------------------------ the pages are Nova's
@every_lesson
def test_a_lesson_shows_the_pages_as_nova_draws_them(lid):
    different = not_as_kept(LESSONS[lid])
    assert not different, AGAIN.format(lid=lid, what="; ".join(different))


def test_a_page_is_drawn_the_same_whatever_was_drawn_before_it():
    it = LESSONS["do-a-piece-of-work"]   # it has a form
    first = record.drawn(it, it.kept()["asked"])
    assert record.drawn(it, it.kept()["asked"]) == first


def test_a_page_that_changed_is_seen(monkeypatch):
    real = App._me_menu
    monkeypatch.setattr(App, "_me_menu", lambda self, me: real(self, me).replace("Sign out", "Leave Nova"))
    different = not_as_kept(LESSONS["find-your-way"])
    assert len(different) == 5 and different[0].startswith("GET /, line")   # each page has that menu


def test_other_words_need_no_new_pages_and_another_step_does():
    it = LESSONS["find-your-way"]
    said = [{**s, "say": "Other words."} for s in it.steps]
    assert learn.Lesson(**{**it.__dict__, "steps": tuple(said)}).written() == it.written()
    said[3] = {**said[3], "at": {"link": "Another job"}}
    assert learn.Lesson(**{**it.__dict__, "steps": tuple(said)}).written() != it.written()


# ------------------------------------------------------------------------------------------------ they hold nothing that runs or loads
class _Reaches(HTMLParser):
    """What in a page would run, or be loaded from anywhere."""
    LOADS = {"src", "srcset", "data", "poster", "background", "ping"}

    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.found += [tag] if tag in ("link", "meta", "iframe", "object", "embed", "base") else []
        self.found += [tag] if tag == "script" and attrs.get("type") != "application/json" else []
        self.found += [f"{tag} {k}" for k, v in attrs.items() if k.startswith("on") or k in self.LOADS and not str(v).startswith("data:")]
        self.found += [f"{tag} {k}={v}" for k, v in attrs.items()
                       if k in ("href", "action", "formaction", "xlink:href") and "//" in str(v).partition("?")[0] or k == "style" and "url(" in str(v)]
        self.found += [f"{tag} {k}" for k, v in attrs.items() if str(v).strip().lower().startswith("javascript:")]


def reaches(page: str) -> list[str]:
    p = _Reaches()
    p.feed(page)
    return p.found


@every_lesson
def test_a_kept_page_runs_nothing_and_loads_nothing(lid):
    kept = LESSONS[lid].kept()["asked"]
    assert {f"{a['path']}: {r}" for a in kept for r in reaches("".join(a.get("lines", [])))} == set()
    assert any("lines" in a for a in kept)


def test_what_a_page_runs_and_loads_is_seen():
    page = ('<head><link rel="stylesheet" href="/static/app.css"><script src="/static/app.js"></script></head><p onclick="x()">'
            '<img src="https://example.org/a.png"><a href="https://example.org/">out</a><script type="application/json">{}</script>')
    assert reaches(page) == ["link", "script", "script src", "p onclick", "img src", "a href=https://example.org/"]
    assert reaches(record.without_scripts(page).partition("<p")[0]) == []
    assert record.without_scripts('<input type="file" onchange="this.form.submit()"><p>on="x"</p>') == '<input type="file"><p>on="x"</p>'
    assert reaches('<button formaction="/define/types/build">') == [] and reaches('<button formaction="https://example.org/">')


def test_the_players_frame_runs_one_script_and_loads_nothing():
    headers, body = lesson_player.frame()
    page = body.decode()
    assert page.count("<script") == page.lower().count("</script") == 1 and "url(fonts/" not in page and "<!--" not in page
    policy = dict(p.strip().partition(" ")[::2] for p in headers["Content-Security-Policy"].split(";"))
    assert policy["default-src"] == policy["form-action"] == "'none'" and policy["sandbox"] == "allow-scripts allow-forms"
    assert policy["script-src"].startswith("'sha256-") and policy["img-src"] == policy["font-src"] == "data:"


# ------------------------------------------------------------------------------------------------ how a lesson is written
@pytest.mark.parametrize("change, said", [
    ({"title": None}, "it says no title"),
    ({"colour": "red"}, "colour is no part of a lesson"),
    ({"for": {"exit": "approve"}}, "for is"),
    ({"step": []}, "the last step is one to read"),
    ({"step": [{"say": "Go", "do": "press"}]}, "step 1 does not say where (at)"),
    ({"step": [{"say": "Go", "do": "press", "at": {"link": "a", "button": "b"}}]}, "step 1: at names one"),
    ({"step": [{"say": "Go", "do": "type", "at": {"field": "a"}}]}, "step 1: text goes with type, choose and file"),
    ({"step": [{"say": " ", "do": "jump"}]}, "step 1 says nothing"),
])
def test_a_lesson_written_wrong_says_what_is_wrong(change, said):
    right = {"title": "T", "summary": "S", "minutes": 1, "as": "sarah", "step": [{"say": "Read", "do": "read"}]}
    assert learn.problems(right) == []
    wrong = {k: v for k, v in {**right, **change}.items() if v is not None}
    assert any(said in p for p in learn.problems(wrong)), learn.problems(wrong)


def test_a_lesson_without_its_pages_is_not_offered(tmp_path):
    (tmp_path / "learn.json").write_text(json.dumps({"title": "T", "summary": "S", "minutes": 1, "as": "sarah",
                                                     "step": [{"say": "Read", "do": "read"}]}))
    assert learn.in_folder(tmp_path) == []
    (tmp_path / "pages").mkdir()
    (tmp_path / "pages" / "learn.json").write_text("{}")
    assert [x.id for x in learn.in_folder(tmp_path)] == ["learn"]
    assert [x.id for x in learn.in_folder(tmp_path, "boats")] == ["boats.learn"]


# ------------------------------------------------------------------------------------------------ whose lesson it is
def test_a_modules_lessons_come_with_the_module(hub):
    core = [x.id for x in learn.lessons(hub)]
    assert [x.id for x in learn.lessons(hub) if not x.part] == ["find-your-way", "do-a-piece-of-work", "comment-and-mention"]
    assert "document" not in seen(App(hub, dev=True), "amara", "/learn").partition("<main")[2].rpartition("</ul>")[0].lower()
    for x in [x for x in learn.lessons(hub) if not x.part]:   # nor does what they show (setting up says what a module may bring)
        assert "document" not in x.file.read_text().lower() and "document" not in x.pages_file.read_text().lower()
    dms_org(hub)
    assert [x.id for x in learn.lessons(hub)] == [*core, "dms.write-and-send", "dms.approve-or-return", "dms.read-and-sign"]


def test_the_lessons_for_what_you_may_do_come_first_and_none_is_hidden(hub):
    tree_org(hub)
    mine, _, more = seen(App(hub, dev=True), "sam", "/learn").partition("<h2>More</h2>")   # sam writes documents and approves none
    assert "/learn/dms.write-and-send" in mine and "/learn/find-your-way" in mine
    assert "/learn/dms.approve-or-return" in more and "/learn/dms.approve-or-return" not in mine
    for x in ("find-your-way", "do-a-piece-of-work", "comment-and-mention"):
        learn.finish(hub, hub.member("sam"), x)
    assert learn.offered(hub, hub.member("sam")).id == "dms.write-and-send"
    learn.finish(hub, hub.member("sam"), "dms.write-and-send")
    assert learn.offered(hub, hub.member("sam")).id != "dms.approve-or-return"


def test_an_organization_that_left_a_part_out_has_no_lesson_about_it(hub, monkeypatch):
    dms_org(hub)
    real = hub.workflow

    def without_training(wid, version=None):
        if wid == "dms-training":
            raise NotFound(wid)
        return real(wid, version)
    monkeypatch.setattr(hub, "workflow", without_training)
    assert [x.id for x in learn.lessons(hub) if x.module] == ["dms.write-and-send", "dms.approve-or-return"]


def test_pages_drawn_again_ask_nobody_to_review_the_module(tmp_path):
    (tmp_path / "types").mkdir()
    (tmp_path / "types" / "Boat.json").write_text('{"id": "Boat"}')
    before = definitions.meaning_digest(tmp_path), definitions.byte_digest(tmp_path)
    (tmp_path / "lessons" / "pages").mkdir(parents=True)
    (tmp_path / "lessons" / "sail.json").write_text("{}")
    (tmp_path / "lessons" / "pages" / "sail.json").write_text('{"asked": []}')
    assert (definitions.meaning_digest(tmp_path), definitions.byte_digest(tmp_path)) == before
    (tmp_path / "lessons" / "sail.py").write_text("")   # code there is code, and reviewed
    assert definitions.meaning_digest(tmp_path) != before[0] and definitions.byte_digest(tmp_path) != before[1]


# ------------------------------------------------------------------------------------------------ what a person finished
def test_a_finished_lesson_is_kept_for_that_person_and_is_no_event(hub):
    app, me = App(hub, dev=True), hub.member("amara")
    before = hub.db.events.count({})
    sent = {"cookie": "nova_as=amara", "sec-fetch-site": "same-origin"}
    assert app.handle("POST", "/learn/find-your-way/finished", sent, b"")[0] == 200
    assert app.handle("POST", "/learn/find-your-way/finished", sent, b"")[0] == 200   # again: once
    assert learn.finished(hub, me) == {"find-your-way"}
    assert learn.finished(hub, hub.member("rana")) == set()
    assert hub.db.events.count({}) == before
    assert app.handle("POST", "/learn/no-such/finished", sent, b"")[0] == 404
    assert app.handle("GET", "/learn/no-such", sent, b"")[0] == 404


# ------------------------------------------------------------------------------------------------ the offer, and the list
SENT = {"sec-fetch-site": "same-origin"}


@pytest.fixture
def newcomers(hub):
    """Two people nothing waits for, in the organization of the tests."""
    for mid, name in (("james", "James Campbell"), ("laura", "Laura Bennett")):
        hub._create_member({"id": "pack:workshop", "kind": "installer"}, {"id": mid, "name": name, "kind": "person", "roles": []})
    return App(hub, dev=True)


def seen(app, who: str, path: str) -> str:
    status, _, body = app.handle("GET", path, {"cookie": f"nova_as={who}"}, b"")
    assert status == 200
    return body.decode()


def test_a_lesson_is_offered_to_a_person_nothing_waits_for(hub, worked, newcomers):
    first, *_ = learn.lessons(hub)
    assert f'href="/learn/{first.id}"' in seen(newcomers, "james", "/")
    busy = next(m["id"] for m in hub.members("person") if hub.engine.inbox(m))
    assert "lesson-offer" not in seen(newcomers, busy, "/")   # there is work: no offer
    for x in learn.lessons(hub):
        learn.finish(hub, hub.member("james"), x.id)
    assert "lesson-offer" not in seen(newcomers, "james", "/")   # all done


def test_a_person_who_has_a_record_is_offered_no_lesson(hub, newcomers):
    in_force(hub, ERRAND)
    hub._create_member({"id": "pack:workshop", "kind": "installer"},
                       {"id": "karen", "name": "Karen Mitchell", "kind": "person", "roles": list(hub.member("amara")["roles"])})
    assert "lesson-offer" in seen(newcomers, "karen", "/")
    errand(hub, by="karen")
    assert not hub.engine.inbox(hub.member("karen")) and "lesson-offer" not in seen(newcomers, "karen", "/")


def test_putting_the_offer_away_lasts_and_is_that_persons_alone(hub, newcomers):
    events = hub.db.events.count({})
    status, headers, _ = newcomers.handle("POST", "/learn/not-now", {"cookie": "nova_as=james", **SENT}, b"")
    assert (status, headers["Location"]) == (303, "/")
    assert "lesson-offer" not in seen(newcomers, "james", "/") and "lesson-offer" not in seen(App(hub, dev=True), "james", "/")
    assert "lesson-offer" in seen(newcomers, "laura", "/")
    assert hub.db.events.count({}) == events and learn.finished(hub, hub.member("james")) == set()
    assert 'role="menuitem" href="/learn"' in seen(newcomers, "james", "/")   # Learn Nova is in their menu all the same


def test_the_list_shows_every_lesson_and_what_you_finished_to_you_alone(hub, newcomers):
    learn.finish(hub, hub.member("james"), "find-your-way")
    page = seen(newcomers, "james", "/learn")
    assert [x.id for x in learn.lessons(hub) if f'href="/learn/{x.id}"' not in page] == []
    assert page.count("Finished</span>") == 1
    for who, path in (("laura", "/learn"), ("amara", "/learn"), ("amara", "/team/james"), ("amara", "/track")):
        assert "Finished</span>" not in seen(newcomers, who, path) and "find-your-way finished" not in seen(newcomers, who, path)
