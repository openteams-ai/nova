"""A condition's place picked on the view canvas (``placeBox`` in ``DASH_JS``, ``nova/web/assets.py``), in headless Chrome over the
running app: "is anywhere under", a place found by its name, and what the view's text says.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import contextlib
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from nova.web.server import App, make_handler
from test_view_editor_in_browser import PAGE_JS
from yardspace import basins

pytestmark = pytest.mark.integration   # a browser

ADD = """
  document.querySelector('#dz-palette [data-kind="table"]').click();
  pick([...document.querySelectorAll("#dz-panel select")].find((s) => [...s.options].some((o) => o.value === TYPE)), TYPE);
  [...document.querySelectorAll("#dz-panel button")].find((b) => b.textContent === "+ Add a condition").click();
  pick(rule("field"), FIELD);
  const how = [...rule("how").options].map((o) => o.textContent), chosen = rule("how").value;
  const box = rule("value");
  box.focus();
  box.value = "she";
  box.dispatchEvent(new Event("input", { bubbles: true }));
  const row = () => [...document.querySelectorAll("#dz-panel .link-menu [role=option]:not(.off)")].find((x) => x.textContent.includes("Shelf"));
  await until(row, "the shelf is offered");
  row().dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
  const said = box.value, where = await written();
  return JSON.stringify({ first: how[0], chosen, said, where, again: rule("value").value });
"""


@pytest.fixture
def run(monkeypatch, tmp_path):
    hub, ids = basins(monkeypatch, tmp_path)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with contextlib.ExitStack() as stack:
        stack.callback(httpd.server_close)
        stack.callback(httpd.shutdown)
        _, _, script = stack.enter_context(chrome_tab(
            f"http://127.0.0.1:{httpd.server_port}/define/views/new", cookie=("nova_as", "una"), window=(1440, 900)))
        yield ids, lambda t, f: json.loads(script(f"(async () => {{ const TYPE = '{t}', FIELD = '{f}';" + PAGE_JS + ADD + "})()"))


@pytest.mark.parametrize("rtype, field", [("Record", "place"), ("Chore", "owned_by")])
def test_a_place_is_found_by_its_name_and_the_condition_holds_its_address(run, rtype, field):
    ids, page = run
    assert page(rtype, field) == {"first": "is anywhere under", "chosen": "under", "said": "Harbour › Shelf (LKR-1)",
                                  "where": f"record.{field} under '{ids['Shelf']}'", "again": "Harbour › Shelf (LKR-1)"}
