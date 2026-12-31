"""A view open on a screen follows the records (``VIEW_LIVE_JS``, ``nova/web/view_live_assets.py``), in headless Chrome over the
running app: a second person writes, the count and the chart change by themselves, and a box being typed in is left alone.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import contextlib
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from nova.web.server import App, make_handler
from test_add_in_place import ERRAND
from yardspace import make
from test_workflow_editor_in_browser import Driven
from yardspace import basins

PAGE = [{"kind": "count", "type": "Errand", "title": "How many"},
        {"kind": "chart", "type": "Errand", "title": "By size", "group_by": "size"},
        {"kind": "list", "type": "Errand", "title": "Errands", "add": "Errand"}]


def shelf(monkeypatch, tmp_path):
    hub, ids = basins(monkeypatch, tmp_path)
    una, finn = hub.member("una"), hub.member("finn")
    hub.approve(finn, "type", ERRAND["id"], hub.propose("type", una, json.dumps(ERRAND), "to add")["version"])
    hub.save_view(una, json.dumps({"id": "tally", "title": "Tally", "widget": PAGE}), "to follow")
    return hub, ids["Shelf"]


@contextlib.contextmanager
def opened(hub, window=(1280, 900), scheme=None):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with contextlib.ExitStack() as stack:
        stack.callback(httpd.server_close)
        stack.callback(httpd.shutdown)
        chrome, tab, _ = stack.enter_context(chrome_tab(f"http://127.0.0.1:{httpd.server_port}/views/tally", cookie=("nova_as", "una"), window=window))
        d = Driven(chrome, tab)
        d.until("window.PH && window.PH.lists && document.querySelector('form.aip')")
        yield d


STAT = "document.querySelector('.stat').textContent"
CHART = "document.querySelector('table.chart').textContent"
ASKED = "performance.getEntriesByType('resource').filter((e) => e.name.endsWith('/changed')).length"
# the tab is told it is shown again: it asks at once
SHOWN = "document.dispatchEvent(new Event('visibilitychange'))"


@pytest.mark.integration   # a browser
def test_what_another_person_writes_comes_by_itself_and_a_box_being_typed_in_is_left_alone(monkeypatch, tmp_path):
    hub, shed = shelf(monkeypatch, tmp_path)
    make(hub, "Errand", "Sweep", shed, "una", size="small")
    with opened(hub) as d:
        assert d.run(STAT) == "1"
        make(hub, "Errand", "Mow", shed, "finn", size="large")
        d.until(f"{STAT} === '2' && /large/i.test({CHART})")
        assert d.run("document.querySelector('.stat').classList.contains('just-changed')")
        assert not d.run("document.querySelector('[data-view-live] [aria-live]')")
        d.click("form.aip input:not([type=hidden])")
        d.call("Input.insertText", text="Half typed")
        make(hub, "Errand", "Rake", shed, "finn", size="small")
        before = d.run(ASKED)
        d.run(SHOWN)
        d.until(f"{ASKED} > {before}")
        d.run(SHOWN)
        d.until(f"{ASKED} > {before + 1}")   # asked twice since the write: the first answer has been acted on
        assert d.run(STAT) == "2" and d.run("document.activeElement.value") == "Half typed"
        d.run("document.activeElement.value = ''; document.activeElement.blur()")
        d.run(SHOWN)
        d.until(f"{STAT} === '3'")


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("scheme,width", [("light", 1440), ("dark", 390)])
def test_pictures(monkeypatch, tmp_path, scheme, width):
    import base64
    hub, shed = shelf(monkeypatch, tmp_path)
    make(hub, "Errand", "Sweep", shed, "una", size="small")
    with opened(hub, window=(width, 900)) as d:
        d.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])
        make(hub, "Errand", "Mow", shed, "finn", size="large")
        d.until(f"{STAT} === '2'")
        shot = d.call("Page.captureScreenshot")
        open(f"views-live-{scheme}-{width}.png", "wb").write(base64.b64decode(shot["data"]))
