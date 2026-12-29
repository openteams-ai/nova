"""A record moved at its state in a list as a person moves it (``STATE_MENU_JS``, ``nova/web/state_menu_assets.py``), in headless
Chrome over the running app: with the mouse, the keys and a finger, one that asks for something, and one refused.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import pytest
import contextlib
import json
import threading
from http.server import ThreadingHTTPServer

from chrome_helper import chrome_tab
from nova.web.server import App, make_handler
from test_change_in_place_in_browser import sideways
from test_state_menu import SAID, _repair, _state, hub  # noqa: F401 - hub is a fixture
from test_workflow_editor_in_browser import Driven

pytestmark = pytest.mark.integration   # a browser

VIEW = {"id": "yard", "title": "Yard", "widget": [
    {**SAID, "kind": "table", "title": "Repairs", "where": "record.status != 'mended'"},
    {"kind": "count", "type": "Repair", "title": "Under way", "where": "record.status == 'mending'"}]}
MENU, SHUT = "document.querySelector('.sm-open')", "!document.querySelector('.sm-open')"
LINES = "[...document.querySelectorAll('.sm-open [role=menuitem]')].map((x) => x.firstChild.textContent.trim()).join('|')"


@contextlib.contextmanager
def opened(hub, window=(1280, 900)):  # noqa: F811
    hub.approve(hub.member("finn"), "view", "yard", hub.propose("view", hub.member("una"), json.dumps(VIEW), "the repairs")["version"])
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with contextlib.ExitStack() as stack:
        stack.callback(httpd.server_close)
        stack.callback(httpd.shutdown)
        chrome, tab, _ = stack.enter_context(chrome_tab(f"http://127.0.0.1:{httpd.server_port}/views/yard", cookie=("nova_as", "una"), window=window))
        d = Driven(chrome, tab)
        d.until("window.PH && window.PH.lists && document.querySelector('a[data-moves-of]')")
        yield d


def state(ref: str) -> str:
    return f'a[data-moves-of="{ref}"]'


def test_a_record_is_moved_at_its_state_with_the_mouse_and_the_list_follows(hub):  # noqa: F811
    ref = _repair(hub)
    with opened(hub) as d:
        d.click(state(ref))
        d.until(MENU)
        assert d.run(LINES) == "Start it"
        d.click(".sm-open button")
        d.until(f"document.querySelector({json.dumps(state(ref))}).textContent.startsWith('Being mended')")
        assert _state(hub, ref) == "mending" and d.run(SHUT)
        d.until(f"document.activeElement === document.querySelector({json.dumps(state(ref))})")
        assert "1" in d.run("[...document.querySelectorAll('main .section')].map((n) => n.textContent).find((t) => t.includes('Under way'))")


def test_the_keys_go_through_the_moves_and_leave_them(hub):  # noqa: F811
    ref = _repair(hub, "mending")
    with opened(hub) as d:
        d.run(f"document.querySelector({json.dumps(state(ref))}).focus()")
        d.key("Enter")
        d.until(MENU)
        assert d.run(LINES) == "Put it back|Finish it…|Pass it"
        d.key("ArrowDown")
        d.key("ArrowDown")
        assert "Dock office" in d.run("document.activeElement.textContent")   # one that may not be made says why
        d.key("Escape")
        d.until(SHUT)
        assert d.run("document.activeElement.dataset.movesOf") == ref and _state(hub, ref) == "mending"


def test_a_move_that_asks_for_something_asks_it_over_the_list(hub):  # noqa: F811
    ref = _repair(hub, "mending")
    with opened(hub) as d:
        d.click(state(ref))
        d.until(MENU)
        d.click(".sm-open a[data-modal]")
        d.until("document.querySelector('dialog[open] [name=cause]')")
        assert d.run(SHUT) and _state(hub, ref) == "mending"
        d.run("document.querySelector('dialog[open] [name=cause]').focus()")
        d.call("Input.insertText", text="A worn cable")
        button = d.at("dialog[open] form button:not([type=button])")
        d.chrome.events.clear()
        d.mouse("mousePressed", *button)
        d.mouse("mouseReleased", *button)
        d.chrome.event("Page.loadEventFired")   # it is made, and the page is loaded again: nothing is asked of the one that goes
        d.until(f"!document.querySelector('dialog[open]') && !document.querySelector({json.dumps(state(ref))})")   # mended: the list has it no more
        assert _state(hub, ref) == "mended"


def test_one_moved_by_someone_else_meanwhile_is_refused_and_the_list_shows_where_it_is(hub):  # noqa: F811
    ref = _repair(hub)
    with opened(hub) as d:
        d.click(state(ref))
        d.until(MENU)
        hub.move_record(hub.member("finn"), ref, "mending")
        d.click(".sm-open button")
        d.until("document.querySelector('dialog[open] [role=alert]')")
        d.until(f"document.querySelector({json.dumps(state(ref))}).textContent.startsWith('Being mended')")
        assert _state(hub, ref) == "mending"


def test_it_is_moved_with_a_finger_at_a_phone_s_width(hub):  # noqa: F811
    ref = _repair(hub, "mending")
    with opened(hub, window=(390, 844)) as d:
        d.swipe(d.at(state(ref)))
        d.until(MENU)
        left, right, bottom, least = d.run("(() => { const r = document.querySelector('.sm-open').getBoundingClientRect(); return [r.left, r.right, r.bottom, "
                                           "Math.min(...[...document.querySelectorAll('.sm-open [role=menuitem]')].map((x) => x.getBoundingClientRect().height))]; })()")
        assert left >= 0 and right <= 390 and bottom <= 844 and least >= 44 and sideways(d) <= 0
        d.swipe(d.at(".sm-open button"))
        d.until(f"document.querySelector({json.dumps(state(ref))}).textContent.startsWith('Waiting')")
        assert _state(hub, ref) == "waiting"
