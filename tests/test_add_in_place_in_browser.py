"""A record added at the end of a list as a person adds one (``ADD_HERE_JS``, ``nova/web/add_here_assets.py``), in headless Chrome
over the running app: a title and Enter, several in a row, one that needs more, one refused, and all of it at a phone's width.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import contextlib
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from nova import schema
from nova.web.server import App, make_handler
from test_add_in_place import ERRAND, WARRANT
from test_change_in_place_in_browser import sideways
from test_workflow_editor_in_browser import Driven
from yardspace import basins

pytestmark = pytest.mark.integration   # a browser

PAGE = [
    {"kind": "list", "type": "Errand", "title": "Errands", "where": "record.owned_by under of", "order": "rank", "add": "Errand"},
    {"kind": "board", "type": "Errand", "title": "How far", "where": "record.owned_by under of", "group_by": "status", "add": "Errand"},
    {"kind": "table", "type": "Errand", "title": "Large ones", "where": "record.owned_by under of and record.size == 'large'", "add": "Errand"},
    {"kind": "list", "type": "Warrant", "title": "Warrants", "where": "record.owned_by under of", "add": "Warrant"},
]


@pytest.fixture
def shelf(monkeypatch, tmp_path):
    hub, ids = basins(monkeypatch, tmp_path)
    una, finn = hub.member("una"), hub.member("finn")
    for doc in (ERRAND, WARRANT):
        hub.approve(finn, "type", doc["id"], hub.propose("type", una, json.dumps(doc), "to add")["version"])
    view = {"id": "shelf", "title": "On the shelf", "of": "Locker", "widget": PAGE}
    hub.save_view(una, json.dumps(view), "to add in")
    return hub, ids["Shelf"]


@contextlib.contextmanager
def opened(hub, shelf, window=(1280, 900)):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with contextlib.ExitStack() as stack:
        stack.callback(httpd.server_close)
        stack.callback(httpd.shutdown)
        chrome, tab, _ = stack.enter_context(chrome_tab(f"http://127.0.0.1:{httpd.server_port}/views/shelf?of={shelf}", cookie=("nova_as", "una"), window=window))
        d = Driven(chrome, tab)
        d.until("window.PH && window.PH.lists && document.querySelector('form.aip')")
        yield d


def box(title: str) -> str:
    """The box of the list called ``title``, as a selector of what is typed in."""
    return f'form.aip input[aria-label$=" to {title}"]'


def typed(d, title: str, *names) -> None:
    d.click(box(title))
    for name in names:
        d.call("Input.insertText", text=name)
        d.key("Enter")


def names(hub, rtype) -> list[str]:
    return sorted(schema.first(r, "name") for r in hub.records.search(rtype, limit=None))


def rows(title: str) -> str:
    """The titles the list called ``title`` shows, in order, in the page's words."""
    return (f"[...document.querySelector({json.dumps(box(title))}).closest('.section').querySelectorAll('a[href]')]"
            ".map((a) => a.textContent.trim()).filter((t) => t).join('|')")


def test_titles_typed_in_a_row_are_added_in_order_with_the_box_kept_ready(shelf):
    hub, ref = shelf
    with opened(hub, ref) as d:
        typed(d, "Errands", "Buy rope", "Sort nails", "Oil the winch")
        d.until(f"{rows('Errands')} === 'Buy rope|Sort nails|Oil the winch'")
        d.until("!document.querySelector('.aip-wait')")
        assert names(hub, "Errand") == ["Buy rope", "Oil the winch", "Sort nails"]
        # the keyboard is still in the box, empty, for the next; the other lists of the page follow
        assert d.run(f"document.activeElement === document.querySelector({json.dumps(box('Errands'))}) && !document.activeElement.value")
        assert "Oil the winch" in d.run(rows("To do"))


def test_what_is_being_typed_stays_while_the_lists_are_drawn_again(shelf):
    hub, ref = shelf
    with opened(hub, ref) as d:
        typed(d, "To do", "Buy rope")
        d.call("Input.insertText", text="Sort na")
        d.until(f"{rows('Errands')} === 'Buy rope'")
        d.until("!document.querySelector('.aip-wait')")
        d.call("Input.insertText", text="ils")
        d.key("Enter")
        d.until(f"{rows('Errands')} === 'Buy rope|Sort nails'")
        assert names(hub, "Errand") == ["Buy rope", "Sort nails"]


def test_one_the_list_does_not_show_is_said_with_a_way_to_it(shelf):
    hub, ref = shelf
    with opened(hub, ref) as d:
        typed(d, "Large ones", "Buy rope")
        d.until("document.querySelector('.aip-said')")
        said = d.run("[document.querySelector('.aip-said').textContent, document.querySelector('.aip-said a').getAttribute('href')]")
        made = hub.records.search("Errand", limit=None)[0]
        assert said == ["Added. This list does not show it. Open Buy rope", f"/records/Errand/{made['id']}"]


def test_what_is_still_needed_is_asked_over_the_list_and_nothing_else(shelf):
    hub, ref = shelf
    with opened(hub, ref) as d:
        typed(d, "Warrants", "Seize the hull")
        d.until("document.querySelector('dialog.form-modal[open] form[data-aip-rest]')")
        assert d.run("[...document.querySelectorAll('dialog[open] form [name]:not([type=hidden])')].map((n) => n.name + '=' + n.value).join()") \
            == "name=Seize the hull,reason=" and names(hub, "Warrant") == []
        d.run("document.querySelector('dialog[open] [name=reason]').focus()")
        d.call("Input.insertText", text="Unpaid")
        d.click("dialog[open] form button.primary")
        d.until(f"{rows('Warrants')} === 'Seize the hull' && !document.querySelector('dialog[open]')")
        assert d.run(f"document.activeElement === document.querySelector({json.dumps(box('Warrants'))})")
        assert [r["reason"] for r in hub.records.search("Warrant", limit=None)] == ["Unpaid"]


def test_one_refused_says_why_and_its_title_is_back_in_the_box(shelf):
    hub, ref = shelf
    with opened(hub, ref) as d:
        d.run("document.querySelector('form.aip [name=_in]').value = 'Basin/none'")
        typed(d, "Errands", "Buy rope")
        d.until("document.querySelector('.aip-said.error')")
        assert "Buy rope was not added. An errand is not added there now." in d.run("document.querySelector('.aip-said').textContent")
        assert d.run(f"document.querySelector({json.dumps(box('Errands'))}).value") == "Buy rope" and names(hub, "Errand") == []


def of_any_kind(hub):
    hub.save_view(hub.member("una"), json.dumps({"id": "shelf", "title": "On the shelf", "of": "Locker", "widget": [
        {"kind": "table", "type": "Record", "title": "Here", "where": "record.place under of", "add": "Record"}]}), "of any kind")


def test_the_box_stays_under_the_finger_and_names_what_was_added_out_of_sight(shelf):
    """A list of the latest first, on a phone: each new record is at its top, and the box at its end."""
    hub, ref = shelf
    of_any_kind(hub)
    una = hub.member("una")
    for i in range(12):
        hub.create_record(una, "Errand", {"name": f"Errand {i}", "owned_by": ref})
    with opened(hub, ref, window=(390, 844)) as d:
        line = f"document.querySelector({json.dumps(box('Here'))})"
        top = f"Math.round({line}.getBoundingClientRect().top)"
        assert d.run(f"{line}.getBoundingClientRect().top - {line}.form.elements._kind.getBoundingClientRect().bottom") >= 0   # the words have a line of their own
        d.run(f"{line}.form.elements._kind.value = 'Errand'; {line}.scrollIntoView({{ block: 'center' }})")
        was = d.run(top)
        typed(d, "Here", "Buy rope")
        d.until("document.querySelector('.aip-said')")
        assert d.run("document.querySelector('.aip-said').textContent") == "Added: Buy rope"
        assert abs(d.run(top) - was) <= 1 and sideways(d) <= 0


def test_two_titles_entered_while_the_page_was_busy_are_both_added(shelf):
    """The keys of a fast typist come at once when the page was held up: no Enter is taken for a second press on the same button."""
    hub, ref = shelf
    of_any_kind(hub)
    with opened(hub, ref) as d:
        d.run(f"""(() => {{ const i = document.querySelector({json.dumps(box('Here'))}); i.form.elements._kind.value = 'Errand';
          for (const t of ['Buy rope', 'Sort nails']) {{ i.value = t; i.form.requestSubmit(); }} return true; }})()""")
        d.until(f"['Buy rope', 'Sort nails'].every((t) => {rows('Here')}.split('|').includes(t))")
        assert names(hub, "Errand") == ["Buy rope", "Sort nails"]


def test_the_kind_picked_once_stays_picked_for_the_next_titles(shelf):
    hub, ref = shelf
    of_any_kind(hub)
    with opened(hub, ref) as d:
        pick = f"document.querySelector({json.dumps(box('Here'))}).form.elements._kind"
        assert d.run(f"{pick}.options.length") > 1
        d.run(f"{pick}.value = 'Errand'")
        typed(d, "Here", "Buy rope", "Sort nails")
        d.until(f"['Buy rope', 'Sort nails'].every((t) => {rows('Here')}.split('|').includes(t))")
        d.until("!document.querySelector('.aip-wait')")
        assert d.run(f"{pick}.value") == "Errand" and names(hub, "Errand") == ["Buy rope", "Sort nails"]
        assert d.run(f"document.activeElement === document.querySelector({json.dumps(box('Here'))})")
        assert d.run("[...document.querySelectorAll('[role=status]')].some((p) => /^Added /.test(p.textContent))")


def test_one_is_added_with_a_finger_at_a_phone_s_width(shelf):
    hub, ref = shelf
    with opened(hub, ref, window=(390, 844)) as d:
        x, y = d.at(box("Errands"))
        assert d.run(f"document.querySelector({json.dumps(box('Errands'))}).getBoundingClientRect().height") >= 44
        d.swipe((x, y))
        d.until(f"document.activeElement === document.querySelector({json.dumps(box('Errands'))})")
        d.call("Input.insertText", text="Buy rope")
        d.click('form.aip[data-aip$="at=Errands"] button')
        d.until(f"{rows('Errands')} === 'Buy rope'")
        assert sideways(d) <= 0 and names(hub, "Errand") == ["Buy rope"]
