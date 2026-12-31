"""What a person pins to the top of the left panel (#754): spaces, views of one, and views of the whole organization (``nova/panel.py``,
``nova/web/panel.py``). Here: what stands there and in which order, what becomes of it when the person may not open it any more, what is kept, and
the buttons on the lines and on the pages. With the keyboard and the mouse: tests/test_panel_pins_in_browser.py."""
import json
import re
import urllib.parse

import pytest

import panel_yard as py
from conftest import M, private
from nova import panel as panels
from nova import space_panel
from nova.acting import at_a_page
from nova.hub import Invalid, NotFound
from nova.panel import Here, view_line
from nova.setup_space import SETUP_REF
from nova.web.server import App
from test_module_added_pages import _at
from test_panel import ask, current, listed, side


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return py.a_hub(tmp_path_factory, monkeypatch)


@pytest.fixture
def y(hub):
    y = py.yard(hub)
    y["Due"] = view_line(y["due"], y["Harbour project"])
    return y


def pin(hub, who: str, *lines: str, on: bool = True) -> None:
    for line in lines:
        hub.panel_pin(M(hub, who), line, on)


def tab(space: str, layout: str = "board") -> str:
    """One of the tabs every space has, as a line."""
    return view_line(f"base-space-{layout}-{space.partition('/')[2]}", space)


def pinned(hub, who: str, here: Here | None = None) -> list:
    """What stands at the top, as words."""
    return py.drawn(hub, hub.panel(M(hub, who), here).pins)


def opened(hub, place: str) -> None:
    """Nobody is kept out of it any more."""
    with at_a_page(M(hub, "una")):
        hub.lift_limit(M(hub, "una"), place, "see")


def whole(hub, who: str, path: str = "/") -> str:
    """The panel of a page as it is drawn, whatever is in it."""
    return App(hub).panel_html({"path": path, "query": {}}, M(hub, who))


def top(html: str) -> str:
    """The part of a panel under "Pinned"."""
    return html.partition('<ul class="ot-list ot-top ot-pins"')[2].partition('<div class="sec ot-bar">')[0]


# ------------------------------------------------------------------------------------------------ what stands there
def test_what_is_pinned_stands_at_the_top_in_the_order_it_was_pinned(hub, y):
    assert pinned(hub, "una") == [] and "Pinned" not in whole(hub, "una")
    pin(hub, "una", y["Office manual"], y["Due"], y["Empty shelf"])
    assert pinned(hub, "una") == ["Office manual+", "Due this month", "Empty shelf+"]
    html = whole(hub, "una")
    assert html.index(">Pinned<") < html.index(">Office manual<") < html.index(">Due this month<") < html.index(">Empty shelf<") < html.index('class="ot-sum"><a href="/records/Space"')   # the heading of the spaces
    pin(hub, "una", y["Office manual"])   # once more: it stays where it is, once
    assert pinned(hub, "una") == ["Office manual+", "Due this month", "Empty shelf+"]


def test_a_pinned_space_is_listed_once_and_opens_where_it_stands(hub, y):
    pin(hub, "una", y["Harbour project"])
    assert py.panel(hub, "una") == ["Setup+", "Empty shelf+", "Office manual+"]   # Setup stays the first of them
    [(name, parts)] = pinned(hub, "una", Here(ref=y["Dredge"]))
    assert name == "Harbour project" and ["Tasks", {"": ["Dredge+", "Paint"]}] in parts["Contents"]
    assert whole(hub, "una", f"/records/{y['Dredge']}").count('class="ot-title">Harbour project<') == 1
    pin(hub, "una", SETUP_REF)
    assert pinned(hub, "una") == ["Harbour project+", "Setup+"] and py.panel(hub, "una") == ["Empty shelf+", "Office manual+"]


def test_taken_down_it_is_where_it_was(hub, y):
    before = whole(hub, "una")
    pin(hub, "una", y["Office manual"], y["Due"])
    pin(hub, "una", y["Office manual"], on=False)
    assert pinned(hub, "una") == ["Due this month"] and listed(hub, "una") == ["Empty shelf+", "Harbour project+", "Office manual+"]
    pin(hub, "una", y["Due"], on=False)
    pin(hub, "una", y["Due"], "Space/no-such", on=False)   # what isn't pinned is taken down already
    assert whole(hub, "una") == before


def test_a_pinned_space_is_listed_whatever_its_name_is(hub, y, monkeypatch):
    monkeypatch.setattr(panels, "SPACES", 1)
    pin(hub, "una", y["Office manual"])
    assert pinned(hub, "una") == ["Office manual+"] and listed(hub, "una") == ["Empty shelf+"]
    pin(hub, "una", y["Office manual"], on=False)
    pin(hub, "una", tab(y["Office manual"]))   # a view of it is pinned: that is no reason to list the space
    assert pinned(hub, "una") == ["Board"] and listed(hub, "una") == ["Empty shelf+"] and hub.panel(M(hub, "una")).more


def test_a_pinned_view_leads_to_its_tab_and_stays_under_its_space(hub, y):
    pin(hub, "una", y["Due"])
    assert "Due this month" in listed(hub, "una", Here(ref=y["Harbour project"]))[1][1]["Views"]
    html = top(whole(hub, "una"))
    assert f'href="/records/{y["Harbour project"]}?tab=view-{y["due"]}#tabs" title="Due this month · Harbour project"' in html
    assert "<details" not in html and html.count("<li") == 1


def test_two_pinned_views_of_one_name_say_which_space_each_is_of(hub, y):
    pin(hub, "una", tab(y["Harbour project"]), y["Due"])
    assert "ot-in" not in whole(hub, "una")
    pin(hub, "una", tab(y["Office manual"]))
    html = top(whole(hub, "una"))
    assert re.findall(r'class="ot-title">([^<]*)</span>(?:<span class="ot-in">([^<]*)<)?', html) == [
        ("Board", "Harbour project"), ("Due this month", ""), ("Board", "Office manual")]
    assert 'aria-label="Unpin Board (Office manual)"' in html and 'aria-label="Unpin Due this month"' in html


def test_a_view_of_the_whole_organization_is_pinned_from_its_page(hub, y):
    vid = py.view(hub, "Open work", None)
    line = view_line(vid)
    assert current(whole(hub, "una", f"/views/{vid}")) == []
    code, page = ask(hub, "una", f"/views/{vid}")
    assert code == 200 and f'name="pin" value="{line}"' in page and "Pin to the left panel" in page
    pin(hub, "una", line)
    assert pinned(hub, "una") == ["Open work"] and f'href="/views/{vid}"' in top(whole(hub, "una"))
    page = ask(hub, "una", f"/views/{vid}")[1]
    assert f'name="unpin" value="{line}"' in page and "Unpin from the left panel" in page
    assert current(whole(hub, "una", f"/views/{vid}")) == ["Open work"]


# ------------------------------------------------------------------------------------------------ the line the page is on
def test_one_line_is_marked_the_view_s_own_where_it_is_drawn_and_else_its_pin(hub, y, monkeypatch):
    pin(hub, "una", y["Due"])
    app, req = App(hub), {"path": f"/records/{y['Harbour project']}", "query": {"tab": f"view-{y['due']}"}}
    html = app.panel_html(req, M(hub, "una"))
    assert current(html) == ["Due this month"] and "aria-current" not in top(html)
    # a space whose structure lists no views
    monkeypatch.setattr(space_panel, "structure", lambda hub, space: space_panel.entries([{"shows": space_panel.OUTLINE}]))
    html = app.panel_html(req, M(hub, "una"))
    assert current(html) == ["Due this month"] and "aria-current" in top(html)
    pin(hub, "una", y["Due"], on=False)
    assert current(app.panel_html(req, M(hub, "una"))) == ["Harbour project"]


def test_a_pinned_space_is_marked_as_any_other(hub, y):
    pin(hub, "una", y["Harbour project"], y["Due"])
    html = whole(hub, "una", f"/records/{y['Harbour project']}")
    assert current(html) == ["Harbour project"] and "aria-current" in top(html)


# ------------------------------------------------------------------------------------------------ who sees what
def test_what_a_person_is_kept_out_of_is_not_there_and_comes_back(hub, y):
    everyone = view_line(py.view(hub, "Open work", None))
    ref = f"{hub.view_type()}/open-work"
    before = whole(hub, "bo")
    pin(hub, "bo", y["Harbour project"], y["Due"], tab(y["Harbour project"]), everyone)
    there = whole(hub, "bo")
    assert pinned(hub, "bo") == ["Harbour project+", "Due this month", "Board", "Open work"]
    for place in (y["Harbour project"], ref):
        private(hub, place, people=["una"])
    assert pinned(hub, "bo") == [] and listed(hub, "bo") == ["Empty shelf+", "Office manual+"]
    out = whole(hub, "bo")
    pin(hub, "bo", y["Harbour project"], y["Due"], tab(y["Harbour project"]), everyone, on=False)
    assert whole(hub, "bo") == out and "Pinned" not in out   # to the letter the panel of somebody who pinned nothing
    # and back again, in the order they were pinned
    hub.db.panels.set("bo", {"pins": [y["Harbour project"], y["Due"], tab(y["Harbour project"]), everyone]})
    for place in (y["Harbour project"], ref):
        opened(hub, place)
    assert whole(hub, "bo") == there != before


def test_a_view_that_is_gone_or_not_for_them_is_not_there(hub, y):
    pin(hub, "bo", y["Office manual"], y["Due"])
    view = f"{hub.view_type()}/{y['due']}"
    private(hub, view, people=["una"])   # the view alone
    assert pinned(hub, "bo") == ["Office manual+"]
    opened(hub, view)
    assert pinned(hub, "bo") == ["Office manual+", "Due this month"]
    hub.delete_record(M(hub, "una"), view, "not used")
    assert pinned(hub, "bo") == ["Office manual+"] and "Due this month" not in whole(hub, "bo")


def test_a_view_is_pinned_where_it_is_and_nowhere_else(hub, y):
    everyone = view_line(py.view(hub, "Open work", None))
    for line in (view_line(y["due"]), view_line(y["due"], y["Office manual"]), view_line("open-work", y["Office manual"]),
                 view_line(tab(y["Office manual"]).partition(":")[2], y["Harbour project"])):
        with pytest.raises(NotFound):
            pin(hub, "una", line)
    pin(hub, "una", everyone)


def test_the_views_of_a_space_that_was_deleted_are_not_there(hub, y):
    shelf = view_line(py.view(hub, "Shelves", y["Empty shelf"]), y["Empty shelf"])
    pin(hub, "bo", y["Empty shelf"], shelf, tab(y["Empty shelf"]), y["Due"])
    assert pinned(hub, "bo") == ["Empty shelf+", "Shelves", "Board", "Due this month"]
    hub.delete_record(M(hub, "una"), y["Empty shelf"], "not used")
    assert pinned(hub, "bo") == ["Due this month"]
    with pytest.raises(NotFound):
        pin(hub, "bo", shelf)


def test_of_a_space_only_the_views_that_are_pinned_are_asked_for(hub, y):
    una, harbour, office = M(hub, "una"), y["Harbour project"], y["Office manual"]
    got = hub.views_of_spaces(una, [office], {harbour: {y["due"]}, office: {"no-such"}})
    assert {space: [v.title for v in views] for space, views in got.items()} == {harbour: ["Due this month"], office: ["List", "Board", "Calendar"]}


def test_what_somebody_may_not_open_is_refused_as_what_never_was(hub, y):
    py.view(hub, "Open work", None)
    for place in (y["Harbour project"], f"{hub.view_type()}/open-work"):
        private(hub, place, people=["una"])

    def said(line: str) -> tuple:
        """What each way to pin it answers, the script's and the form's, without what differs by the address alone."""
        form = App(hub, dev=False).handle("POST", "/panel/pin", {**_at(hub, "bo"), "referer": "/"}, urllib.parse.urlencode({"pin": line}).encode())
        return ask(hub, "bo", "/api/panel", "POST", json.dumps({"pin": line}).encode()), form[0], re.search(r'<main.*</main>', form[2].decode(), re.S)[0]
    never = said("Space/no-such")
    assert never[0][0] == never[1] == 404
    for line in (y["Harbour project"], y["Due"], tab(y["Harbour project"]), view_line("open-work"), view_line("no-such"), y["Notes"], y["Dredge"],
                 f"{y['Office manual']}#Task", "Space", "-", "not a line", "x" * 500):
        assert said(line) == never, line
    assert hub.db.panels.get("bo") is None
    for line in (y["Harbour project"], "Space/no-such"):   # nor does taking one down say whether there is one
        assert ask(hub, "bo", "/api/panel", "POST", json.dumps({"unpin": line}).encode()) == ask(hub, "bo", "/api/panel", "POST", b"{}")


def test_somebody_else_s_panel_is_as_it_was(hub, y):
    finn = whole(hub, "finn")
    events = hub.db.events.count()
    pin(hub, "una", y["Office manual"], y["Due"])
    assert whole(hub, "finn") == finn and hub.panel_kept(M(hub, "finn"))["pins"] == []
    assert hub.db.events.count() == events   # and the track says nothing of it


def test_an_agent_pins_for_itself_what_it_may_open(hub, y):
    pin(hub, "yard-agent", y["Office manual"], tab(y["Office manual"], "list"))
    assert pinned(hub, "yard-agent") == ["Office manual+", "List"] and pinned(hub, "una") == []
    private(hub, y["Harbour project"], people=["una"])
    with pytest.raises(NotFound):
        pin(hub, "yard-agent", y["Harbour project"])
    with pytest.raises(NotFound):
        pin(hub, "dock-portal", y["Office manual"])   # which reads no space


# ------------------------------------------------------------------------------------------------ what is kept
def test_no_more_than_so_many_and_no_word_of_one_that_is_not_seen(hub, y, monkeypatch):
    monkeypatch.setattr(panels, "PINS", 3)
    pin(hub, "bo", y["Harbour project"], y["Office manual"], tab(y["Office manual"]))
    with pytest.raises(Invalid, match="unpin one first"):
        pin(hub, "bo", y["Empty shelf"])
    code, said = ask(hub, "bo", "/api/panel", "POST", json.dumps({"pin": y["Empty shelf"]}).encode())
    assert code == 422 and "You have pinned 3 things" in said
    private(hub, y["Harbour project"], people=["una"])   # they see two, so there is room for a third
    pin(hub, "bo", y["Empty shelf"])
    assert pinned(hub, "bo") == ["Office manual+", "Board", "Empty shelf+"] and len(hub.panel_kept(M(hub, "bo"))["pins"]) == 3


def test_folding_and_pinning_leave_each_other_alone(hub, y, monkeypatch):
    una, kept = M(hub, "una"), hub.panel_kept
    pin(hub, "una", y["Office manual"])
    hub.panel_fold(una, [y["Harbour project"]], [SETUP_REF])
    pin(hub, "una", y["Empty shelf"])
    assert kept(una) == {"open": [y["Harbour project"]], "shut": [SETUP_REF], "pins": [y["Office manual"], y["Empty shelf"]]}

    def meanwhile(member):   # another tab pins between what this one reads and what it writes
        now = kept(member)
        monkeypatch.setattr(hub, "panel_kept", kept)
        pin(hub, "una", y["Due"])
        return now
    monkeypatch.setattr(hub, "panel_kept", meanwhile)
    hub.panel_fold(una, shut=[y["Harbour project"]])
    assert kept(una) == {"open": [], "shut": [SETUP_REF, y["Harbour project"]], "pins": [y["Office manual"], y["Empty shelf"], y["Due"]]}


def test_two_tabs_that_pin_at_once_both_have_it(hub, y, monkeypatch):
    una, rows = M(hub, "una"), hub.db.panels
    pin(hub, "una", y["Empty shelf"])
    read = rows.get

    def meanwhile(_id):
        now = read(_id)
        monkeypatch.setattr(rows, "get", read)
        pin(hub, "una", y["Due"])
        return now
    monkeypatch.setattr(rows, "get", meanwhile)
    pin(hub, "una", y["Office manual"])
    assert hub.panel_kept(una)["pins"] == [y["Empty shelf"], y["Due"], y["Office manual"]]


# ------------------------------------------------------------------------------------------------ the buttons
def test_a_space_and_a_view_have_a_button_that_says_what_it_does_and_nothing_else_has(hub, y):
    pin(hub, "una", y["Office manual"])
    html = side(hub, "una", f"/records/{y['Harbour project']}")
    said = re.findall(r'<button class="ot-pin( on)?" title="([^"]*)" aria-label="([^"]*)">', html)
    assert all(title == label for _, title, label in said)
    assert [(bool(on), title) for on, title, _ in said] == [
        (True, "Unpin Office manual"), (False, "Pin Setup to the top"), (False, "Pin Empty shelf to the top"),
        *((False, f"Pin {v} to the top") for v in ("List", "Board", "Calendar", "Due this month")), (False, "Pin Harbour project to the top")]


def test_without_the_script_the_button_comes_back_to_the_page_it_was_on(hub, y):
    app, at = App(hub, dev=False), _at(hub, "una")

    def press(way: str, line: str, **more) -> tuple[int, str | None]:
        code, h, _ = app.handle("POST", "/panel/pin", {**at, **more}, urllib.parse.urlencode({way: line}).encode())
        return code, h.get("Location")
    page = f"/records/{y['Harbour project']}?tab=view-{y['due']}"
    assert press("pin", y["Due"], referer=f"http://nova.example.org{page}") == (303, page) and pinned(hub, "una") == ["Due this month"]
    assert press("unpin", y["Due"], origin="http://elsewhere.example") == (403, None) and pinned(hub, "una") == ["Due this month"]
    assert press("unpin", y["Due"], referer="http://elsewhere.example/records") == (303, "/") and pinned(hub, "una") == []   # never to another site


def test_the_page_of_a_space_offers_it_and_that_of_a_view_in_it(hub, y):
    page = ask(hub, "una", f"/records/{y['Harbour project']}?tab=view-{y['due']}")[1]
    main = page[page.index("<main"):]
    assert re.findall(r'name="pin" value="([^"]*)">', main) == [y["Harbour project"], y["Due"]]
    pin(hub, "una", y["Harbour project"])
    page = ask(hub, "una", f"/records/{y['Harbour project']}")[1]
    assert re.findall(r'name="(\w+)" value="([^"]*)"><button class="btn subtle">([^<]*)', page[page.index("<main"):]) == [
        ("unpin", y["Harbour project"], "Unpin from the left panel")]
    page = ask(hub, "una", f"/records/{y['Dredge']}")[1]   # a record that is no space
    assert "/panel/pin" not in page[page.index("<main"):]


def test_in_the_strip_of_icons_a_pin_is_its_first_letters(hub, y):
    pin(hub, "una", y["Office manual"], y["Due"])
    app = App(hub, dev=False)
    html = app._sidebar({"path": "/", "query": {}, "me": M(hub, "una")}, M(hub, "una"))
    assert re.findall(r'class="ot-title">([^<]*)</span><span class="mono" aria-hidden="true">([^<]*)<', html) == [
        ("Office manual", "O"), ("Due this month", "D"), ("Empty shelf", "E"), ("Harbour project", "H")]
