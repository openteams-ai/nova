"""The settings and the lists of Setup as a person uses them, in headless Chrome over the running app (#588, #755): Settings fits on one screen
and is opened from the menu under a person's name, no page scrolls sideways, and no bar covers a field.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import contextlib
import sys
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from nova import frames
from nova import pack as packmod
from nova.web.server import App, make_handler
from test_settings_policy import SCHEMA

pytestmark = pytest.mark.integration   # a browser

PAGES = ["/settings", "/settings/organization", "/team", "/modules", "/workflows", "/blocks", "/define/gates", "/define/views", "/define/types", "/define/types/Customer",
         "/define/structure", "/settings/data-location", "/settings/connections", "/track", "/settings/access", "/outbox", "/records/Setup/setup"]
OVER = "document.documentElement.scrollWidth - document.documentElement.clientWidth"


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


@pytest.mark.parametrize("width", [1440, 390])
def test_no_page_of_setup_or_of_the_settings_scrolls_sideways(hub, width):
    with tab(hub, "/", width) as (run, go):
        over = {path: go(path, OVER) for path in PAGES}
    assert over == dict.fromkeys(PAGES, 0)


def test_the_settings_fit_on_one_screen_with_everything_an_organization_may_have(hub, monkeypatch):
    """Frames, groups from signing in and settings of its own beside the three that are always there, in the window of a small laptop."""
    monkeypatch.setattr(frames, "is_set", lambda: True)
    hub.pack.settings = packmod.settings_schema(SCHEMA, "the organization")
    app = App(hub, dev=True)
    app.signed_in_by = "the gateway"
    monkeypatch.setattr(sys.modules[__name__], "App", lambda h, dev: app)
    with tab(hub, "/settings", 1280, 720) as (run, go):
        assert run("document.querySelectorAll('.settings-all tbody tr').length") == 6
        assert run("document.documentElement.scrollHeight <= innerHeight") and run(OVER) == 0


def test_the_settings_are_opened_from_the_name_by_keyboard_alone(hub):
    with tab(hub, "/", 1440) as (run, go):
        run("document.querySelector('.avatar-menu button, .avatar-menu summary').focus()")
        open_ = """(async () => { const press = (k) => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true }));
          document.activeElement.click(); const seen = [];
          for (let n = 0; n < 12 && document.activeElement.getAttribute("href") !== "/settings"; n++) { press("ArrowDown"); seen.push(document.activeElement.textContent); }
          return [document.activeElement.textContent.trim(), document.activeElement.offsetParent !== null]; })()"""
        assert run(open_) == ["Organization settings", True]
        assert go(None, "location.pathname", by="document.activeElement.click()") == "/settings"


def test_on_a_phone_no_bar_covers_a_field_that_takes_the_keyboard(hub):
    with tab(hub, "/", 390, 500) as (run, go):
        assert go("/settings/organization", """(() => { const f = document.querySelector("main [name=phone]");
          scrollTo(0, f.getBoundingClientRect().top + scrollY - 10); f.focus();
          const b = f.getBoundingClientRect(); return document.elementFromPoint(b.left + b.width / 2, b.top + 2) === f; })()""")
