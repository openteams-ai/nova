"""The Details tab of a record's page and its comments (#610): what the header says is not said again, "All values" has everything,
two columns where there is room and one where there is not, and the box to comment in is one line until it is wanted. What was typed
there is never folded away or lost: a refused comment comes back with its words, and a page is not left or loaded again unasked."""
import html
import json
import re

import pytest

from chrome_helper import chrome_tab
from conftest import M, visit_run
from nova.live import live_of
from nova.schema import Screen
from nova.web.record_details import LONG, RecordDetails
from nova.web.server import App
from test_record_head import KEYS, UNTIL, ask, site, words  # noqa: F401
from test_web import _ellen


def visit_of(hub):
    """The address of the visit being documented, Priya's."""
    return App(hub).record_href(hub.engine.run(visit_run(hub)["id"])["record"])


def tab_of(page):
    return page.split('<div class="rec-tab" id="tab-details">', 1)[1].split('<section class="page-comments', 1)[0]


def rows_of(table):
    """{label: value} of a table of labels and values, in words."""
    return {words(k): html.unescape(words(v)) for k, v in re.findall(r"<tr(?: class='kv-\w+')?><th>(.*?)</th><td[^>]*>(.*?)</td></tr>", table, re.S)}


def details_of(page):
    """(what the tab shows, what is under "All values")."""
    shown, _, every = tab_of(page).partition("<summary>All values</summary>")
    return rows_of(shown), rows_of(every)


def test_what_the_header_says_is_not_a_row_and_all_values_has_it(hub):
    page = ask(hub, "GET", visit_of(hub))[2]
    line = page.split('class="rec-line"', 1)[1].split("</div>", 1)[0]
    shown, every = details_of(page)
    assert "Priya Nair" in line and "Customer" not in shown and "Priya Nair" in every["Customer"]
    assert shown["Reason"] == every["Reason"] == "Noisy fan" and "Status" not in shown and every["Status"] == "Drafting"
    assert set(shown) - {"Assignee", "Reporter"} <= set(every)                                # "All values" leaves nothing out
    assert not {"Type", "Last changed", "Followers"} & set(shown) and every["Type"] == "Visit"
    assert re.search(r'<div class="kv-foot"><span>Visit, changed \d{4}-\d\d-\d\d \d\d:\d\d\.</span>', page) and "About the record" not in page


def test_a_title_made_of_several_fields_is_not_said_again_field_by_field(hub):
    ellen = _ellen(hub)
    page = ask(hub, "GET", f"/records/{ellen}", who="rana")[2]
    shown, every = details_of(page)
    title = words(page.split("<h1", 1)[1].split(">", 1)[1].split("</h1>", 1)[0])
    assert title == f"{every['Given name']} {every['Family name']}" and not {"Given name", "Family name"} & set(shown)
    assert shown["Date of birth"] == every["Date of birth"]   # the line under the title says it, the title does not: it was put on this tab
    made = RecordDetails._makes_up
    assert made("SOP-014 Handling a result", {"no": "SOP-014", "name": "Handling a result", "note": "result"}) == {"no", "name"}
    assert made("Visit on Monday; noisy fan", {"why": "noisy fan"}) == set()   # the title says more: the reason is not all of it


def test_the_followers_are_a_row_once_there_are_some(hub):
    ellen = _ellen(hub)
    page = tab_of(ask(hub, "GET", f"/records/{ellen}", who="rana")[2])
    assert "Followers" not in rows_of(page) and "No one follows" not in page
    ask(hub, "POST", f"/records/{ellen}/follow", who="rana")
    page = tab_of(ask(hub, "GET", f"/records/{ellen}", who="rana")[2])
    assert rows_of(page)["Followers"] == M(hub, "rana")["name"]
    assert {"Assignee", "Reporter"} <= set(rows_of(page)) and "/access?subject=" not in page   # (who opened it is in the menu)


def test_a_tab_of_its_screen_says_what_was_put_there_even_what_the_header_says(hub, monkeypatch):
    run = hub.engine.run(visit_run(hub)["id"])["record"]
    rt = hub.record_type("Visit")
    who, why = (next(f["name"] for f in rt.fields if f["label"] == x) for x in ("Customer", "Reason"))
    screen = Screen(id="page", tabs=[{"label": "First", "fields": [who, why]}, {"label": "Second", "fields": [who]}])
    monkeypatch.setattr(type(hub), "screen_for", lambda self, rt, name, rec=None: screen if name == "view" and rt.id == "Visit" else None)
    tab = lambda q: ask(hub, "GET", App(hub).record_href(run) + q)[2].split('class="rec-tab"', 1)[1].split('<section class="page-comments', 1)[0]  # noqa: E731
    first, _, every = tab("").partition("<summary>All values</summary>")
    assert "Customer" not in rows_of(first) and {"Customer", "Reason"} <= set(rows_of(every))
    assert "Priya Nair" in rows_of(tab("?tab=screen-second"))["Customer"]


def test_a_long_value_is_read_across_the_page():
    row = "<tr><th>Reason</th><td>{}</td></tr>"
    assert RecordDetails.wide_row(row.format("a" * LONG)) == row.format("a" * LONG)
    assert RecordDetails.wide_row(row.format("<b>" + "&amp;" * LONG + "</b>")).startswith("<tr><th>")   # as read, not as written
    assert RecordDetails.wide_row(row.format("a" * (LONG + 1))).startswith("<tr class='kv-long'><th>")


def test_a_refused_comment_comes_back_with_its_words_and_why(hub):
    ellen, long = _ellen(hub), "The fan & the belt. " * 300
    code, _, page = ask(hub, "POST", f"/records/{ellen}/comments", {"body": long})
    box = page.split('id="comments"', 1)[1].split("</section>", 1)[0]
    assert code == 422 and "a comment is at most 5000 characters" in words(box.split("<form", 1)[0]).lower()
    typed = re.search(r'<textarea name="body"[^>]* autofocus>\n(.*?)</textarea>', box, re.S)
    assert html.unescape(typed.group(1)) == long and live_of(hub).comments(M(hub, "amara"), ellen) == []
    clean = ask(hub, "GET", f"/records/{ellen}")[2].split('id="comments"', 1)[1].split("</section>", 1)[0]
    assert "autofocus" not in clean and 'role="alert"' not in clean


# ---- in a browser
CELLS = """[...document.querySelectorAll('.rec-details>tbody>tr:not(.kv-long):not(.kv-wide)')].filter((r) => r.children.length === 2)
  .map((r) => [...r.children].map((c) => { const b = c.getBoundingClientRect(); return [Math.round(b.left), Math.round(b.top)]; }))"""


@pytest.mark.integration   # a browser
def test_the_details_stand_in_two_columns_where_there_is_room_and_in_one_on_a_phone(hub, site):  # noqa: F811
    at = visit_of(hub)
    for width, columns in ((1280, 2), (700, 1), (390, 1)):
        with chrome_tab(f"{site}{at}", cookie=("nova_as", "amara"), window=(width, 800)) as (chrome, tab, run):
            rows = run(CELLS)
            assert len({label[0] for label, _ in rows}) == columns, (width, rows)
            assert all(value[0] - label[0] == (112 if width < 640 else 136) and value[1] == label[1] for label, value in rows), (width, rows)   # beside its label
            assert run("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
            if columns == 2:
                chrome.call("Accessibility.enable", session=tab)
                roles = [n["role"]["value"] for n in chrome.call("Accessibility.getFullAXTree", session=tab)["nodes"] if n.get("role")]
                assert roles.count("rowheader") >= len(rows)                       # drawn as a grid, and still a table to a screen reader


BOX = "document.querySelector('.c-new textarea')"
OPEN = f"[{BOX}.getBoundingClientRect().height > 50, getComputedStyle(document.querySelector('.c-new .filters')).display !== 'none']"


@pytest.mark.integration   # a browser
def test_the_box_is_one_line_until_it_is_pressed_and_never_hides_or_loses_what_was_typed(hub, site):  # noqa: F811
    ellen = _ellen(hub)
    with chrome_tab(f"{site}/records/{ellen}", cookie=("nova_as", "amara"), window=(1280, 800)) as (chrome, tab, run):
        def press(key):
            for kind in ("keyDown", "keyUp"):
                chrome.call("Input.dispatchKeyEvent", {"type": kind, **KEYS[key]}, tab)
        assert run(OPEN) == [False, False] and run(f"{BOX}.placeholder") == "Write a comment…"
        run(f"{BOX}.focus()")
        assert run(OPEN) == [True, True]
        press("Tab")                                                               # its button is the next stop, and it stays open
        assert run("document.activeElement.textContent") == "Comment" and run(OPEN) == [True, True]
        run("document.activeElement.blur()")
        assert run(OPEN) == [False, False]                                         # nothing typed: one line again
        run(f"{BOX}.focus()")
        chrome.call("Input.insertText", {"text": "Is the belt worn?"}, tab)
        run("document.activeElement.blur()")
        assert run(OPEN) == [True, True]                                           # typed: open wherever the keyboard is
        chrome.call("Runtime.evaluate", {"expression": "setTimeout(() => location.reload(), 0)", "userGesture": True}, tab)
        assert chrome.event("Page.javascriptDialogOpening")["type"] == "beforeunload"
        chrome.call("Page.handleJavaScriptDialog", {"accept": False}, tab)         # "stay on this page"
        assert run(f"{BOX}.value") == "Is the belt worn?" and run(OPEN) == [True, True]
        run("void setTimeout(() => document.querySelector('.c-new .filters button').click(), 0)")
        chrome.event("Page.loadEventFired")                                        # sent: nothing asks
        assert "Is the belt worn?" in run("document.querySelector('.thread').textContent")
        assert run(OPEN) == [False, False]


@pytest.mark.integration   # a browser
def test_a_link_to_a_comment_opens_at_it_folded_away_or_not(hub, site):  # noqa: F811
    ellen, amara = _ellen(hub), M(hub, "amara")
    old, new = (live_of(hub).comment(amara, ellen, x)["id"] for x in ("The old belt.", "The new belt."))
    live_of(hub).resolve(amara, ellen, old, resolved=True)
    for cid in (old, new):
        with chrome_tab(f"{site}/records/{ellen}#{cid}", cookie=("nova_as", "amara"), window=(1280, 800)) as (_, _, run):
            seen = f"(() => {{ const b = document.getElementById({json.dumps(cid)}).getBoundingClientRect(); return b.height > 0 && b.top >= 0 && b.top < innerHeight; }})()"
            assert run(UNTIL % seen), cid
