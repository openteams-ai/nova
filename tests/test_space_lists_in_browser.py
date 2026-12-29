"""A space's page on a phone with what the space only lists (``tests/test_space_lists.py``), in headless Chrome over the running app.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import M
from nova.web.server import App, make_handler
from tasks_yard import task
from test_change_in_place_in_browser import sideways
from test_space_lists import yard  # noqa: F401 - a fixture
from test_workflow_editor_in_browser import Driven

pytestmark = pytest.mark.integration   # it needs a browser

# whether each name in the lists of the page is whole on the screen: a long one goes on in the next line
WHOLE = """['#under', '#listed'].map((x) => { const r = document.querySelector(x + ' td.t a').getBoundingClientRect();
  return r.width > 0 && r.left >= 0 && r.right <= innerWidth; }).join()"""


def test_what_a_space_lists_fits_a_phone_on_its_page_and_in_its_tabs(yard):  # noqa: F811
    hub, home, other, _ = yard
    long = "Paint the sign over the door of the long shed by the water"
    ref, _ = task(hub, home, long, due="2027-03-04"), task(hub, other, long)
    section = f"Section/{hub.create_record(M(hub, 'mel'), 'Section', {'name': 'Before the season begins', 'owned_by': {'reference': other}})['id']}"
    hub.add_to_space(M(hub, "mel"), ref, other, section=section, needed_by="2027-02-01")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}/records/{other}", cookie=("nova_as", "mel"), window=(390, 844)) as (chrome, tab, _):
            d = Driven(chrome, tab)
            d.until("document.querySelector('#listed td.t a')")
            assert d.run(WHOLE) == "true,true" and sideways(d) <= 0
            for name in ("List", "Board"):
                d.run(f"[...document.querySelectorAll('nav.tabs a')].find((a) => a.textContent.trim() === '{name}').click()")
                d.chrome.event("Page.loadEventFired")
                assert "Paint the sign" in d.run("document.querySelector('main').textContent") and sideways(d) <= 0, name
    finally:
        httpd.shutdown()
        httpd.server_close()
