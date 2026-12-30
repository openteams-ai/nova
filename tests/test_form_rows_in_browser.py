"""The rows of a form (tests/test_form_rows.py) as a person adds and takes them out, in headless Chrome over the running app
with the browser's own keys and mouse, and with scripts switched off.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import contextlib
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import after_load, app_css, chrome_json, chrome_tab
from nova.web import assets
from nova.web.server import App, make_handler
from test_form_rows import _crate, crates  # noqa: F401 - crates is a fixture
from test_workflow_editor_in_browser import Driven

pytestmark = pytest.mark.integration   # a browser


@contextlib.contextmanager
def opened(hub, path, window=(1280, 900), who="amara", script=True):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}{path}", cookie=("nova_as", who), window=window) as (chrome, tab, _):
            d = Driven(chrome, tab)
            if not script:
                d.call("Emulation.setScriptExecutionDisabled", value=True)
                chrome.events.clear()
                d.call("Page.reload")
                chrome.event("Page.loadEventFired")
            yield d
    finally:
        httpd.shutdown()
        httpd.server_close()


PARTS = '[data-grid="parts"]'
SEEN = "[...document.querySelectorAll('" + PARTS + " tbody tr')].filter((r) => r.getClientRects().length).map((r) => r.querySelector('input:not([type=hidden])').value)"
NAMES = "[...document.querySelectorAll('" + PARTS + " tbody input:not([type=hidden])')].map((c) => c.name + ': ' + c.getAttribute('aria-label'))"
ADD, FOCUS = PARTS + " [data-grid-add]", "document.activeElement.name || document.activeElement.getAttribute('aria-label') || document.activeElement.textContent"
SENT = ("[...new FormData(document.querySelector('" + PARTS + "').closest('form'))].filter(([k, v]) => k.startsWith('parts.') && k.endsWith('.part')).map(([k, v]) => k + '=' + v)")


def test_add_puts_the_cursor_in_the_new_row_and_a_full_table_stops_there(crates):  # noqa: F811
    with opened(crates, "/records/Crate/new") as d:
        assert d.run(SEEN) == [] and d.run(f"document.querySelector('{PARTS} table').getClientRects().length") == 0
        assert d.run("document.querySelector('.grid-none').getClientRects().length") == 1   # the other table: what a row holds
        d.click(ADD)
        assert d.run(FOCUS) == "parts.0.part"
        d.type("Lid")
        d.click(ADD)
        assert d.run(FOCUS) == "parts.1.part" and d.run(SEEN) == ["Lid", ""]   # nothing of the first is in it
        d.type("Seal")
        assert not d.run(f"document.querySelector('{ADD}').disabled")
        d.click(ADD)
        d.type("Strap")
        assert d.run(f"document.querySelector('{ADD}').disabled") and "At most 3 rows." in d.run(f"document.querySelector('{PARTS}').innerText")
        # one taken out: the next has the focus, the rest are numbered as they are seen, and there is room again
        d.click(PARTS + " tr:nth-child(2) [data-grid-remove]")
        assert d.run(FOCUS) == "Remove row 2" and d.run(SEEN) == ["Lid", "Strap"]
        assert d.run(NAMES) == ["parts.0.part: Part, row 1", "parts.0.checked: Checked, row 1", "parts.2.part: Part, row 2", "parts.2.checked: Checked, row 2"]
        assert not d.run(f"document.querySelector('{ADD}').disabled") and "At most" not in d.run(f"document.querySelector('{PARTS}').innerText")
        d.click(ADD)
        d.type("Hinge")
        assert d.run(SENT) == ["parts.0.part=Lid", "parts.2.part=Strap", "parts.3.part=Hinge"]
        for _ in range(3):
            d.click(PARTS + " [data-grid-remove]")
        assert d.run(FOCUS) == "Add a row" and d.run(SEEN) == [] and d.run(SENT) == []
        d.click('[data-grid="trips"] [data-grid-add]')   # a yes or no first: the cursor is in the box that is seen
        assert d.run(FOCUS) == "trips.0.checked" and d.run("document.activeElement.type") == "checkbox"


def test_a_full_table_has_no_new_row_until_one_is_taken_out(crates):  # noqa: F811
    ref = _crate(crates, parts=[{"part": "Lid"}, {"part": "Seal"}, {"part": "Strap"}])
    with opened(crates, f"/records/{ref}?edit=1") as d:
        assert d.run(SEEN) == ["Lid", "Seal", "Strap"] and d.run(f"document.querySelector('{ADD}').disabled")
        d.click(PARTS + " tr:nth-child(1) [data-grid-remove]")
        d.click(ADD)
        d.type("Hinge")
        assert d.run(SENT) == ["parts.1.part=Seal", "parts.2.part=Strap", "parts.3.part=Hinge"]


def test_without_scripts_there_is_one_empty_row(crates):  # noqa: F811
    ref = _crate(crates, parts=[{"part": "Lid"}])
    with opened(crates, f"/records/{ref}?edit=1", script=False) as d:
        assert d.run(SEEN) == ["Lid", ""] and d.run(SENT) == ["parts.0.part=Lid", "parts.1.part="]
        assert "Save, then edit again, to add another." in d.run(f"document.querySelector('{PARTS}').innerText")


def test_a_group_is_added_to_the_list_of_the_sign_in(crates):  # noqa: F811
    """Its rows are cards, not rows of a table: they are added and taken out alike."""
    cards = App(crates, dev=True)._sign_in_rows([("ops", ["workshop-front-desk"])])
    got = chrome_json(doc=(
        f"<!doctype html><meta charset=utf-8><style>{app_css()}</style><form>{cards}</form><pre id=out></pre><script>{assets.JS}</script><script>"
        + after_load("const $$ = (s) => [...document.querySelectorAll(s)], names = () => $$('input:not([type=checkbox])').map((c) => c.name);"
                     "const held = names(), add = document.querySelector('[data-grid-add]'); add.click();"
                     "const on = document.activeElement.name, two = names(), ticks = new Set($$('.card:last-child input[type=checkbox]').map((c) => c.name));"
                     "$$('[data-grid-remove]')[0].click();"
                     "document.getElementById('out').textContent = JSON.stringify({ held, add: add.textContent, on, two, ticks: [...ticks],"
                     " ticked: $$(':checked').length, left: names() });") + "</script>"))
    assert got == {"held": ["group-0"], "add": "Add a group", "on": "group-1", "two": ["group-0", "group-1"], "ticks": ["gives-1"],
                   "ticked": 0, "left": ["group-1"]}
