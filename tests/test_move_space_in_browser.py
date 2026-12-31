"""A task sent to another space in the tree, in headless Chrome over the running app: the server's question is shown, nothing moves on
Cancel, and with Move it is there with its new key, on a wide window and on a phone (``nova/move_space.py``, #510).

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import json
import os
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import M
from nova.web.server import App, make_handler
from tasks_yard import a_yard, go, reviewed, space, stored, task
from test_change_in_place_in_browser import sideways
from test_workflow_editor_in_browser import Driven

pytestmark = pytest.mark.integration   # it needs a browser

ASKED = "document.querySelector('dialog.ot-confirm[open]')"
# whether the question and both its buttons are whole on the screen, with nothing cut off at its side
FITS = """(() => { const d = document.querySelector('dialog.ot-confirm'), r = d.getBoundingClientRect();
  const on = (n) => { const b = n.getBoundingClientRect(); return b.width > 0 && b.left >= 0 && b.right <= innerWidth && b.top >= 0 && b.bottom <= innerHeight; };
  return [r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight, d.scrollWidth <= d.clientWidth,
    ...[...d.querySelectorAll('button')].map((b) => { b.scrollIntoView({ block: 'nearest' }); return on(b); })].join(); })()"""


@pytest.mark.parametrize("window", [(1280, 900), (390, 844)], ids=["wide", "phone"])
def test_a_task_is_sent_to_another_space_once_the_question_is_agreed_to(tmp_path_factory, monkeypatch, window):
    hub = a_yard(tmp_path_factory, monkeypatch)
    home, other = space(hub, "Website"), space(hub, "Winter storage")
    sign = task(hub, home, "Paint the sign over the door of the long shed by the water")
    task(hub, sign, "Dig the post in")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    row = f"document.querySelector('main .otree a.ot-name[data-move=\"{sign}\"]')"          # in the outline of the spaces
    beside = f"document.querySelector('.ot-panel a.ot-name[data-move=\"{sign}\"]')"           # in the left panel of its own page

    def send(d, answer, row=row):
        """*Move to…* of the task's row, by the keyboard: the other space is picked, and the question answered."""
        d.run(f"for (let n = {row}.closest('details'); n; n = n.parentElement.closest('details')) n.open = true; {row}.focus()")
        d.run(f"{row}.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'm', bubbles: true, cancelable: true }}))")
        d.until(f"document.querySelector('dialog.ot-picker[open] option[value={json.dumps(other)}]')")   # (the left panel's asks the server for the places)
        d.run(f"(() => {{ const s = document.querySelector('dialog.ot-picker select'); s.value = {json.dumps(other)}; "
              f"document.querySelector('dialog.ot-picker .ot-ok').click(); }})()")
        answer(d)
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}/records/Space", cookie=("nova_as", "bo"), window=window) as (chrome, tab, _):
            d = Driven(chrome, tab)
            d.until(row)
            if d.run("document.documentElement.classList.contains('nav-hidden')"):   # a phone opens its tree first
                d.click(".pane-toggle[data-col=nav]")

            def no(d):
                d.until(ASKED)
                d.settle()
                said = d.run(f"{ASKED}.textContent")
                assert "to the space “Winter storage”?" in said and "Its key WEB-1 becomes WS-1" in said and "What is under it goes with it: 1 record." in said
                assert d.run(FITS) == "true,true,true,true" and sideways(d) <= 0
                if shots := os.environ.get("NOVA_TEST_SHOTS"):
                    d.screenshot(f"{shots}/move-{window[0]}.png")
                d.click("dialog.ot-confirm .ot-cancel")
                d.until(f"!{ASKED}")
            send(d, no)
            assert hub.key_of(sign) == "WEB-1"

            def yes(d):
                d.until(ASKED)
                d.click("dialog.ot-confirm .ot-keep")
                d.click("dialog.ot-confirm .ot-ok")
                d.until("document.querySelector('.ot-note .ot-undo')")
            send(d, yes)
            assert hub.key_of(sign) == "WS-1" and [hub.title(x["space"]) for x in hub.spaces_listing(M(hub, "bo"), sign)[0]] == ["Website"]
            assert "to Winter storage" in d.run("document.querySelector('.ot-note').textContent")
            assert d.run(f"{row}.closest('.ot-top > li').querySelector('.ot-title').textContent.trim()") == "Winter storage"
            d.click(".ot-note .ot-undo")   # undone the same way: asked, and it has its old key again
            d.until(ASKED)
            assert "Its key WS-1 becomes WEB-1" in d.run(f"{ASKED}.textContent")
            d.click("dialog.ot-confirm .ot-ok")
            d.until("(document.querySelector('.ot-note') || {}).textContent.includes('back to Website')")
            assert hub.key_of(sign) == "WEB-1"
            # on its own page, that says where it is now too, from the left panel, and the notice is there to undo it
            d.call("Page.navigate", url=f"http://127.0.0.1:{httpd.server_port}/records/{sign}")
            d.until(f"document.readyState === 'complete' && window.PH && {beside}")
            if window[0] < 600:   # behind its button on a phone
                d.click(".menu-toggle")
            says = "[...document.querySelectorAll('#main .crumbs, #main .rec-tab')].map((n) => n.textContent)"
            assert d.run(f"{says}.map((x) => x.includes('Winter storage')).join()") == "false,false"
            send(d, yes, beside)
            assert d.run(f"{says}.map((x) => x.includes('Winter storage')).join()") == "true,true"
            assert d.run("[...document.querySelectorAll('#under .key')].map((n) => n.textContent.trim()).join()") == "WS-2"   # what is under it too
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_where_the_other_workflow_has_not_the_state_the_dialog_asks_for_it_and_move_waits_for_it(tmp_path_factory, monkeypatch):
    hub = a_yard(tmp_path_factory, monkeypatch)
    home, other = reviewed(hub, "Website"), space(hub, "Winter storage")
    sign = task(hub, home, "Paint the sign")
    go(hub, "bo", sign, "begin", "send")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    row = f"document.querySelector('main .otree a.ot-name[data-move=\"{sign}\"]')"
    pick = "document.querySelector('dialog.ot-confirm label.ot-state select')"
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}/records/Space", cookie=("nova_as", "mel"), window=(390, 844)) as (chrome, tab, _):
            d = Driven(chrome, tab)
            d.until(row)
            if d.run("document.documentElement.classList.contains('nav-hidden')"):
                d.click(".pane-toggle[data-col=nav]")
            d.run(f"for (let n = {row}.closest('details'); n; n = n.parentElement.closest('details')) n.open = true; {row}.focus()")
            d.run(f"{row}.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'm', bubbles: true, cancelable: true }}))")
            d.until(f"document.querySelector('dialog.ot-picker[open] option[value={json.dumps(other)}]')")
            d.run(f"(() => {{ const s = document.querySelector('dialog.ot-picker select'); s.value = {json.dumps(other)}; "
                  f"document.querySelector('dialog.ot-picker .ot-ok').click(); }})()")
            d.until(pick)
            d.settle()
            assert d.run(f"[...{pick}.options].map((o) => o.text).join()") == "Choose…,To do,In progress,Done,Won't do"
            assert d.run(f"{pick}.value") == "" and d.run(FITS) == "true,true,true,true" and sideways(d) <= 0
            d.click("dialog.ot-confirm .ot-ok")   # nothing is chosen: it stays open
            assert d.run(f"!!{ASKED}") and hub.key_of(sign) == "WEB-1"
            d.run(f"{pick}.value = 'in-progress'")
            d.click("dialog.ot-confirm .ot-ok")
            d.until("document.querySelector('.ot-note .ot-undo')")
            assert hub.key_of(sign) == "WS-1" and stored(hub, sign)["status"] == "in-progress"
    finally:
        httpd.shutdown()
        httpd.server_close()
