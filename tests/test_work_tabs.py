"""The tabs of Your work (#754): the board, all work and the calendar cross all spaces, so they stand beside Your work in one row, the same on the
four pages (``nova/web/work_tabs.py``). Here: who has which of them, what the row marks, where it stands, and what the left panel lights."""
import html
import re

import pytest

import panel_yard as py
import station
from conftest import M
from nova import cli
from nova.hub import Hub
from nova.web.server import App
from test_module_added_pages import _at

ALL = {"/": "Your work", "/board": "Board", "/runs": "All work", "/schedule": "Schedule"}
INSTALLER = {"id": "installer", "kind": "installer"}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return py.a_hub(tmp_path_factory, monkeypatch)


@pytest.fixture
def start(tmp_path, monkeypatch):
    """An organization as it is made, with ``olivia-owner``, who sets it up, and Sam, who is in no group."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)

    def made(*args):
        cli.main(["--state", str(tmp_path / "state"), "init", *args, "--owner", "Olivia Owner"])
        hub = Hub(tmp_path / "state")
        add(hub, "sam", "Sam Second")
        return hub
    return made


EMPTY = ("--name", "Northside Station", "--timezone", "America/Halifax")


def add(hub, mid: str, name: str) -> None:
    """Somebody in no group."""
    with hub.db:
        hub._create_member(INSTALLER, {"id": mid, "kind": "person", "name": name, "roles": []})


def ask(hub, who: str, path: str) -> tuple[int, str]:
    code, _, said = App(hub, dev=False).handle("GET", path, _at(hub, who), b"")
    return code, said.decode()


def page(hub, who: str, path: str) -> str:
    code, said = ask(hub, who, path)
    assert code == 200, (path, said[:300])
    return said


def row(said: str) -> dict[str, str] | None:
    """The row of tabs of a page, address and name; the one marked as the page's own ends in ``*``. None: there is no row."""
    navs = re.findall(r'<nav class="tabs work-tabs" aria-label="Your work">(.*?)</nav>', said, re.S)
    assert len(navs) < 2
    return {href: html.unescape(name) + ("*" if here else "") for href, here, name in
            re.findall(r'<a href="([^"]+)" data-name="[^"]+"( aria-current=page)?>([^<]+)</a>', navs[0])} if navs else None


def lit(said: str) -> list[str]:
    """The links the left panel marks as where the page is."""
    side = re.search(r'<aside class="side".*?</aside>', said, re.S)[0]
    return re.findall(r'<a class="nav on" href="([^"]+)" aria-current="page"', side)


# ------------------------------------------------------------------------------------------------ who has which
@pytest.mark.parametrize("who", ["una", "bo", "casey"], ids=["an owner", "a member", "in no group"])
def test_whoever_works_in_the_organization_has_all_four(hub, who):
    add(hub, "casey", "Casey Fraser")
    assert App(hub, dev=False).work_tabs(M(hub, who)) == ALL
    assert row(page(hub, who, "/")) == {**ALL, "/": "Your work*"}


def test_there_is_a_tab_for_the_calendar_only_where_one_is_kept(start):
    hub = start("--overlay", station.NAME)   # it books nobody's time
    without = {h: name for h, name in ALL.items() if h != "/schedule"}
    for who in ("olivia-owner", "sam"):
        assert App(hub, dev=False).work_tabs(M(hub, who)) == without
        assert row(page(hub, who, "/board")) == {**without, "/board": "Board*"}
    assert ask(hub, "sam", "/schedule")[0] == 404


def test_whoever_has_your_work_alone_sees_no_row(start):
    hub = start(*EMPTY)
    app = App(hub, dev=False)
    assert app.work_tabs(M(hub, "sam")) == {"/": "Your work"} and app.work_tabs(M(hub, "olivia-owner")) == {"/your-work": "Your work"}
    assert row(page(hub, "sam", "/")) is None and row(page(hub, "olivia-owner", "/your-work")) is None
    assert 'class="crumbs"' in page(hub, "sam", "/board")   # by its address it opens as before, with its path in place of the row


def test_the_tabs_come_with_the_first_record(start):
    hub = start(*EMPTY)
    hub.records.create("Space", {"name": "North field"})
    assert row(page(hub, "olivia-owner", "/")) == {"/": "Your work*", "/board": "Board", "/runs": "All work"}


def test_your_work_is_the_first_tab_where_it_stands_while_the_first_page_is_setup(start, monkeypatch):
    hub = start(*EMPTY)
    monkeypatch.setattr(hub, "of_base", lambda base: ["Booking"] if base == "Booking" else [])   # it keeps a calendar and nothing else yet
    assert App(hub, dev=False).work_row(M(hub, "olivia-owner")) == (
        '<nav class="tabs work-tabs" aria-label="Your work"><a href="/your-work" data-name="Your work" aria-current=page>Your work</a>'
        '<a href="/schedule" data-name="Schedule">Schedule</a></nav>')


# ------------------------------------------------------------------------------------------------ the row on each page
@pytest.mark.parametrize("path, at, title", [
    ("/", "/", "Your work"), ("/your-work", "/", "Your work"), ("/board", "/board", "Board"), ("/board?who=mine&group=workflow", "/board", "Board"),
    ("/runs", "/runs", "All work"), ("/runs?status=any&q=slip", "/runs", "All work"), ("/schedule", "/schedule", "Schedule"),
    ("/schedule?view=week&date=2030-01-07", "/schedule", "Schedule")])
def test_each_page_has_the_row_with_itself_marked_above_its_heading(hub, path, at, title):
    said = page(hub, "una", path)
    assert row(said) == {h: name + ("*" if h == at else "") for h, name in ALL.items()}
    main = said.split('<main id="main"', 1)[1]
    assert main.partition(">")[2].startswith('<nav class="tabs work-tabs"')   # first on each, so it stands in one place: nothing over it, no path
    assert re.search(r"</nav><div class=\"pagehead\"><h1[^>]*>([^<]+)</h1>", main)[1] == title and f"<title>{title} · " in said


@pytest.mark.parametrize("path, keeps", [
    ("/board?who=mine&group=workflow", ['<a class="chip on" href="?who=mine&amp;group=workflow">Only my work</a>', 'class="chip on" href="?who=mine&amp;group=workflow">Workflow</a>']),
    ("/runs?status=any&q=slip", ['name="q" value="slip"', '<option value="any" selected>']),
    ("/schedule?view=week&date=2030-01-07", ['class="btn selected" href="/schedule?view=week&amp;who=all&amp;date=2030-01-07"', "Week of January 7, 2030"])])
def test_the_filters_of_an_address_hold_as_before_under_the_row(hub, path, keeps):
    body = page(hub, "una", path).split('<nav class="tabs work-tabs"', 1)[1]
    assert [k for k in keeps if k not in body] == []


def test_no_other_page_has_the_row(hub):
    for path in ("/records", "/start", "/records/Space", "/schedule/new?with=bo&at=2030-01-07T09:00"):
        assert row(page(hub, "una", path)) is None, path


# ------------------------------------------------------------------------------------------------ the left panel
@pytest.mark.parametrize("path", ["/", "/your-work", "/board", "/runs", "/schedule", "/board?who=mine", "/schedule/new?with=bo&at=2030-01-07T09:00"])
def test_the_left_panel_lights_your_work_alone_on_all_of_them(hub, path):
    assert lit(page(hub, "una", path)) == ["/"]


def test_the_left_panel_lights_your_work_where_it_stands_beside_setup(start):
    hub = start(*EMPTY)
    assert lit(page(hub, "olivia-owner", "/your-work")) == ["/your-work"] and lit(page(hub, "olivia-owner", "/board")) == ["/your-work"]
    assert lit(page(hub, "olivia-owner", "/records/Setup/setup")) == []   # (Setup is a line of the spaces)
