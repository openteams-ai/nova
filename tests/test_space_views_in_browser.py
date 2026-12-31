"""A view of a space made where a person is (tests/test_space_views.py), in headless Chrome over the running app: from the space's page to the
editor and back to the new tab, at a desktop's width and at a phone's.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import contextlib
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from nova.web.server import App, make_handler
from test_change_in_place_in_browser import sideways
from test_shipped_records import modules  # noqa: F401 - a fixture
from test_view_records import folder, hub, lists, spaces, workshop  # noqa: F401 - fixtures
from test_workflow_editor_in_browser import Driven

pytestmark = pytest.mark.integration   # it needs a browser

KIND = """(() => { const s = [...document.querySelectorAll("#dz-panel select")].find((s) => [...s.options].some((o) => o.value === "Document"));
  s.value = "Document"; s.dispatchEvent(new Event("change", { bubbles: true })); })()"""
MAIN = "document.querySelector('main').textContent"


@contextlib.contextmanager
def opened(hub, path, window, who="rana"):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}{path}", cookie=("nova_as", who), window=window) as (chrome, tab, _):
            yield Driven(chrome, tab)
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize("window", [(1280, 900), (390, 844)])
def test_a_view_is_made_from_the_space_s_page_and_is_a_tab_of_it(spaces, window):  # noqa: F811
    h, manual, _ = spaces
    with opened(h, f"/records/{manual}", window) as d:
        d.click("a.tab-new")
        d.chrome.event("Page.loadEventFired")
        d.until("document.querySelector('#dz-settings')?.textContent && window.PH")
        assert "it lists what is kept there" in d.run(MAIN) and not d.run("!!document.querySelector('#dz-nav')")   # it is in no sidebar
        d.click("#dz-settings")
        d.click("#dz-title")
        d.type("Kept here")
        d.click("dialog.sp [data-primary]")
        d.click('#dz-palette [data-kind="table"]')
        d.run(KIND)
        d.until("document.querySelector('#dz-canvas').textContent.includes('In Manual')")   # the preview is of this space already
        d.click("dialog.sp [data-primary]")
        assert "In Hidden plans" not in d.run("document.querySelector('#dz-canvas').textContent") and sideways(d) <= 0
        d.click("#dz-propose button.primary")
        d.chrome.event("Page.loadEventFired")
        assert d.run("location.search") == "?tab=view-kept-here"
        said = d.run(MAIN)
        assert "In Manual" in said and "In Hidden plans" not in said and "Some records may not be shown." in said and sideways(d) <= 0
        assert d.run("document.querySelector('nav.tabs a[aria-current]').textContent").startswith("Kept here")
        d.click(".view-acts form[action$='/earlier'] button")   # before the one there was
        d.chrome.event("Page.loadEventFired")
        assert not d.run("!!document.querySelector(\".view-acts form[action$='/earlier']\")")
    assert [v.title for v in h.views_of_space(h.member("rana"), manual)] == ["List", "Board", "Calendar", "Kept here", "Documents of Manual"]
    assert json.loads(h.view("kept-here").source)["widget"][0]["type"] == "Document"


def test_whoever_ticks_groups_they_are_not_in_puts_themselves_on_it_with_one_press(hub):  # noqa: F811
    lists(hub, create=["yard-hand"], edit=["yard-hand"])
    with opened(hub, "/define/views/new", (1280, 900), who="ada") as d:
        d.until("document.querySelector('#dz-settings')?.textContent && window.PH")
        d.click("#dz-settings")
        d.click("#dz-title")
        d.type("What the leads look at")
        d.click('#dz-panel input[type=checkbox][value="yard-lead"]')
        d.click("dialog.sp [data-primary]")
        d.click('#dz-palette [data-kind="table"]')
        d.run(KIND.replace("Document", "Checklist"))
        d.until("document.querySelector('#dz-canvas').textContent.includes('Before a launch')")
        d.click("dialog.sp [data-primary]")
        d.click("#dz-propose button.primary")
        d.chrome.event("Page.loadEventFired")
        d.until("document.querySelector('#dz-propose button[name=and_me]') && document.querySelector('#dz-settings')?.textContent")
        assert "add yourself, or a group you are in" in d.run(MAIN) and hub.view("what-the-leads-look-at") is None
        d.click("#dz-propose button[name=and_me]")
        d.chrome.event("Page.loadEventFired")
        assert d.run("location.pathname") == "/views/what-the-leads-look-at" and "Before a launch" in d.run(MAIN)
    assert hub._limited_to("View/what-the-leads-look-at") == (("ada",), ("yard-lead",))


def test_the_three_tabs_every_space_has_fit_a_phone(spaces):  # noqa: F811
    h, manual, _ = spaces
    with opened(h, f"/records/{manual}", (390, 844)) as d:
        for name in ("List", "Board", "Calendar"):
            d.run(f"[...document.querySelectorAll('nav.tabs a')].find((a) => a.textContent.trim() === '{name}').click()")
            d.chrome.event("Page.loadEventFired")
            assert d.run("document.querySelector('nav.tabs a[aria-current]').textContent").strip() == name
            assert "In Manual" in d.run(MAIN) and sideways(d) <= 0, name
