"""Pinning in the left panel in a browser (tests/test_panel_pins.py): with the mouse, with the keyboard, on a phone, and without the script. Chrome needs its
libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import json
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer

import pytest

import panel_yard as py
from chrome_helper import chrome_tab
from conftest import M
from nova.panel import view_line
from nova.web.server import App, make_handler
from test_change_in_place_in_browser import sideways
from test_workflow_editor_in_browser import _KEYS, Driven

pytestmark = pytest.mark.integration   # it needs a browser

_KEYS.update({"Home": (36, "Home", "")})
MOUSE = "--blink-settings=primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4"   # headless Chrome says it has none
TITLES = "Array.from(document.querySelectorAll('.ot-pins > li')).map((li) => li.querySelector('.ot-title').textContent)"
FOCUSED = "(document.activeElement.getAttribute('aria-label') || document.activeElement.textContent)"


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return py.a_hub(tmp_path_factory, monkeypatch)


@pytest.fixture
def y(hub):
    y = py.yard(hub)
    y["Due"] = view_line(y["due"], y["Harbour project"])
    return y


@contextmanager
def opened(hub, path: str, window=(1440, 900), args=(MOUSE,)):
    """A page as una has it, with a mouse unless said."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}{path}", cookie=("nova_as", "una"), window=window, args=args) as (chrome, tab, _):
            d = Driven(chrome, tab)
            d.until("window.PH")
            yield d
    finally:
        httpd.shutdown()
        httpd.server_close()


def button(line: str, way: str = "pin", under: str = ".ot-panel") -> str:
    return f'{under} .ot-pinner:has(input[name="{way}"][value="{line}"]) button'


def seen(d, selector: str) -> bool:
    """Whether it is drawn, and not only there."""
    return d.run(f"(() => {{ const b = document.querySelector({json.dumps(selector)}); return b.checkVisibility({{checkOpacity: true, checkVisibilityCSS: true}}); }})()")


def pinned(hub) -> list[str]:
    return hub.panel_kept(M(hub, "una"))["pins"]


def test_with_the_mouse_a_line_is_pinned_where_the_pointer_is_and_the_page_stays(hub, y):
    office = y["Office manual"]
    with opened(hub, f"/records/{y['Harbour project']}") as d:
        d.run("window.same = true")
        pin = button(office)
        assert not seen(d, pin)
        d.mouse("mouseMoved", *d.at(f'.ot-panel details[data-id="{office}"] > summary a.ot-name'))
        d.settle()
        assert seen(d, pin) and d.run(f"document.querySelector({json.dumps(pin)}).title") == "Pin Office manual to the top"
        d.click(pin)
        d.until("document.querySelector('.ot-pins')")
        assert d.run(TITLES) == ["Office manual"] and d.run(f"document.querySelectorAll('.ot-panel details[data-id=\"{office}\"]').length") == 1
        d.click(button(y["Due"]))   # the line of a view
        d.until("document.querySelectorAll('.ot-pins > li').length === 2")
        assert d.run(TITLES) == ["Office manual", "Due this month"] and pinned(hub) == [office, y["Due"]]
        d.click(button(office, "unpin"))
        d.until("document.querySelectorAll('.ot-pins > li').length === 1")
        assert d.run(TITLES) == ["Due this month"] and pinned(hub) == [y["Due"]]
        assert d.run("window.same") is True and sideways(d) <= 0   # the page was not left


def test_with_the_keyboard_the_pin_is_a_stop_of_its_row_and_the_focus_goes_with_the_line(hub, y):
    office = y["Office manual"]
    hub.panel_pin(M(hub, "una"), y["Empty shelf"])
    with opened(hub, "/") as d:
        stops = "Array.from(document.querySelectorAll('.ot-panel .ot-pin')).filter((b) => b.tabIndex === 0).map((b) => b.getAttribute('aria-label'))"
        assert len(d.run(stops)) <= 1   # of the row the keyboard is on, and of no other
        d.run(f"document.querySelector('.ot-panel details[data-id=\"{office}\"] > summary a.ot-name').focus()")
        assert d.run(stops) == ["Pin Office manual to the top"]
        for _ in range(4):
            d.key("Tab")
            if "Pin Office" in d.run(FOCUSED):
                break
        assert d.run(FOCUSED) == "Pin Office manual to the top" and seen(d, button(office))
        d.key("Enter")
        d.until("document.querySelectorAll('.ot-pins > li').length === 2")
        d.until(f"{FOCUSED} === 'Unpin Office manual'")
        assert d.run(TITLES) == ["Empty shelf", "Office manual"] and d.run(stops) == ["Unpin Office manual"]
        d.key("Enter")   # the same button takes it down, and the focus is on its line, where it was
        d.until("document.querySelectorAll('.ot-pins > li').length === 1")
        d.until(f"{FOCUSED} === 'Pin Office manual to the top'")
    assert pinned(hub) == [y["Empty shelf"]]


def test_a_pinned_view_taken_down_with_the_keyboard_leaves_the_focus_in_the_panel(hub, y):
    everyone = view_line(py.view(hub, "Open work", None))
    for line in (y["Empty shelf"], everyone, y["Office manual"]):
        hub.panel_pin(M(hub, "una"), line)
    with opened(hub, "/") as d:
        d.run("document.querySelector('.ot-pins > li:nth-child(2) a.ot-name').focus()")
        d.key("Tab")
        assert d.run(FOCUSED) == "Unpin Open work"
        d.key("Enter")
        d.until("document.querySelectorAll('.ot-pins > li').length === 2")
        d.until(f"{FOCUSED} === 'Unpin Office manual'")   # it has no other line: the one that has its place


def test_the_button_of_the_page_and_the_line_s_say_the_same(hub, y):
    line = view_line(py.view(hub, "Open work", None))
    with opened(hub, "/views/open-work") as d:
        own = "document.querySelector('#main form[action$=\"/panel/pin\"] button').textContent"
        assert d.run(own) == "Pin to the left panel"
        d.click('#main form[action$="/panel/pin"] button')
        d.chrome.event("Page.loadEventFired")
        d.until("window.PH && document.querySelector('.ot-pins')")
        assert d.run("location.pathname") == "/views/open-work" and d.run(own) == "Unpin from the left panel" and pinned(hub) == [line]
        assert d.run("Array.from(document.querySelectorAll('.ot-panel a[aria-current=page]')).map((a) => a.querySelector('.ot-title').textContent)") == ["Open work"]
        d.click(button(line, "unpin"))   # from the panel, the page's own goes with it
        d.until(f"{own} === 'Pin to the left panel'")
        assert not d.run("!!document.querySelector('.ot-pins')") and pinned(hub) == []


def test_what_is_refused_is_said_and_the_panel_stays(hub, y):
    with opened(hub, "/") as d:
        d.run(f"document.querySelector({json.dumps(button(y['Office manual']).replace(' button', ' input'))}).value = 'Space/no-such'")
        d.click(button("Space/no-such"))
        d.until("document.body.innerText.includes('That is not there.')")
        assert not d.run("!!document.querySelector('.ot-pins')") and pinned(hub) == []


def test_on_a_phone_it_is_pinned_from_its_page(hub, y):
    office = y["Office manual"]
    with opened(hub, f"/records/{office}", (390, 844), args=()) as d:
        d.run("Array.from(document.querySelectorAll('#main form[action$=\"/panel/pin\"] button')).forEach((b) => { const m = b.closest('details'); if (m) m.open = true; })")
        d.click('#main form[action$="/panel/pin"] button')
        d.chrome.event("Page.loadEventFired")
        d.until("window.PH")
        assert pinned(hub) == [office] and d.run("location.pathname").endswith(office)
        d.click(".menu-toggle")
        assert d.run(TITLES) == ["Office manual"] and sideways(d) <= 0


def test_in_the_strip_of_icons_each_pin_is_a_tile_that_leads_to_it(hub, y):
    for line in (y["Office manual"], y["Due"]):
        hub.panel_pin(M(hub, "una"), line)
    with opened(hub, "/") as d:
        d.click(".pane-toggle[data-col=side]")
        d.until("document.documentElement.classList.contains('side-icons')")
        tiles = d.run("Array.from(document.querySelectorAll('.ot-pins .mono')).filter((m) => m.checkVisibility()).map((m) => m.textContent)")
        assert tiles == ["O", "D"] and not d.run("Array.from(document.querySelectorAll('.ot-panel .ot-pin')).some((b) => b.checkVisibility())")
        d.click(".ot-pins > li:last-child a.ot-name")
        d.chrome.event("Page.loadEventFired")
        assert d.run("location.href").endswith(f"/records/{y['Harbour project']}?tab=view-{y['due']}#tabs")
