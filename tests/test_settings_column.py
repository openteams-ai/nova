"""The settings' own sidebar as a person uses it, in headless Chrome over the running app (#588): it folds and is made wider on
its own, apart from the work's; a phone opens it as a menu; the lit link is in sight; no settings page scrolls sideways.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import contextlib
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from nova.web.server import App, make_handler

pytestmark = pytest.mark.integration   # a browser

PAGES = ["/settings", "/settings/organization", "/team", "/modules", "/workflows", "/define/types", "/define/types/Customer",
         "/define/structure", "/settings/data-location", "/settings/connections", "/track", "/settings/access", "/outbox"]
OVER = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
SIDE = """(() => { const s = document.getElementById("side"), r = document.documentElement;
  return { nav: s.querySelector("nav").getAttribute("aria-label"), wide: Math.round(s.getBoundingClientRect().width),
           rail: r.classList.contains("side-icons"), kept: Object.keys(localStorage).filter((k) => k.startsWith("nova.cols.")).sort() }; })()"""
LIT = """(() => { const s = document.getElementById("side").getBoundingClientRect(), a = document.querySelector("#side a.nav.on"),
  b = a.getBoundingClientRect(), at = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
  return { words: a.textContent, inside: b.top >= s.top && b.bottom <= s.bottom, seen: a.contains(at), page: scrollY }; })()"""


@contextlib.contextmanager
def tab(h, path, width, height=900, who="rana"):
    """``go(path, script)`` opens a page in the tab and returns what ``run`` gives for a script in it; ``by``: the script that
    opens it (a press of a link), in place of the address. ``who`` is signed in."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(h, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}{path}", cookie=("nova_as", who),
                        window=(width, height)) as (chrome, _, run):
            def go(to, script, by=None):
                run(f"{by}; 0" if by else f"location.href = {to!r}")
                chrome.event("Page.loadEventFired")
                return run(script)
            yield run, go
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_the_settings_sidebar_folds_and_is_made_wider_apart_from_the_works(hub):
    fold = "document.querySelector('.pane-toggle[data-col=side]').click()"
    wider = "document.querySelector('.col-resizer[data-col=side]').dispatchEvent(new KeyboardEvent('keydown'," \
            " {key: 'ArrowRight', shiftKey: true, bubbles: true}))"
    with tab(hub, "/settings", 1440) as (run, go):
        assert run(SIDE) == {"nav": "Settings", "wide": 280, "rail": False, "kept": []}
        run(wider)
        assert run(SIDE)["wide"] == 344
        assert go("/", SIDE) == {"nav": "Main", "wide": 280, "rail": False, "kept": ["nova.cols./.settings.side"]}
        run(fold)                                                      # the work's is folded, the settings' stays as it was
        assert run(SIDE)["rail"] and run(SIDE)["wide"] == 56
        assert go("/workflows", SIDE) == {"nav": "Settings", "wide": 344, "rail": False,
                                          "kept": ["nova.cols./.settings.side", "nova.cols./.side.hidden"]}
        run(fold)
        assert run(SIDE)["wide"] == 56
        assert go("/define/types", SIDE)["wide"] == 56                 # the same column on every settings page


@pytest.mark.parametrize("width", [1440, 390])
def test_no_settings_page_scrolls_sideways(hub, width):
    with tab(hub, "/", width) as (run, go):
        over = {path: go(path, OVER) for path in PAGES}
    assert over == dict.fromkeys(PAGES, 0)


def test_on_a_phone_the_settings_are_a_menu_and_no_bar_covers_the_page(hub):
    shown = "getComputedStyle(document.getElementById('side')).display"
    press = "document.querySelector('.menu-toggle').click()"
    with tab(hub, "/outbox", 390, 500) as (run, go):
        assert run(shown) == "none"
        run(press)
        lit = run(LIT)                                                 # the last of a list longer than the screen
        assert run(shown) == "block" and lit == {"words": "Outbox", "inside": True, "seen": True, "page": 0}
        run(press)
        assert run(shown) == "none"
        # a field that takes the keyboard where the top bar covers it is moved clear of the bar, the one bar there is
        clear = go("/settings/organization", """(() => { const f = document.querySelector("main [name=phone]");
          scrollTo(0, f.getBoundingClientRect().top + scrollY - 10); f.focus();
          const b = f.getBoundingClientRect(); return document.elementFromPoint(b.left + b.width / 2, b.top + 2) === f; })()""")
        assert clear


def test_the_lit_setting_is_in_sight_in_a_window_shorter_than_the_list(hub):
    with tab(hub, "/", 1440, 500) as (run, go):
        assert go("/outbox", LIT) == {"words": "Outbox", "inside": True, "seen": True, "page": 0}
        assert go("/modules", LIT) == {"words": "Modules", "inside": True, "seen": True, "page": 0}
