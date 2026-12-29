"""Deleting a record as a person does it, in headless Chrome over the running app (#231): Delete… in the "…" menu opens the dialog
over the page, the reason is typed, and the record is gone from the tree; an administrator restores it from Settings. At a
desktop's width and at a phone's, where nothing scrolls sideways.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import contextlib
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import UNTIL_JS, M, tree_org
from dmstree import doc, folder, read, ref, space
from nova.web.server import App, make_handler

pytestmark = pytest.mark.integration   # a browser


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


@contextlib.contextmanager
def tab(h, who, path, width):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(h, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}{path}", cookie=("nova_as", who), window=(width, 900)) as (chrome, page, run):
            yield chrome, page, run
    finally:
        httpd.shutdown()
        httpd.server_close()


OPEN = "(async () => {" + UNTIL_JS + """
  const link = document.querySelector('a[href$="/delete"][data-modal]');
  if (!link) return { link: false };
  document.querySelector('summary[aria-label="More actions"]').click();
  const at = link.getBoundingClientRect(), seen = document.elementFromPoint(at.left + at.width / 2, at.top + at.height / 2) === link;
  link.click();
  const dlg = await until(() => document.querySelector("dialog.form-modal[open] textarea[name=reason]"), "the dialog");
  const d = document.querySelector("dialog.form-modal"), box = d.getBoundingClientRect();
  return { link: true, seen, words: d.textContent, over: location.pathname, wide: document.documentElement.scrollWidth - document.documentElement.clientWidth,
           inside: box.left >= 0 && box.right <= innerWidth + 1 };
})()"""
SEND = "(() => { const d = document.querySelector('dialog.form-modal'); d.querySelector('textarea[name=reason]').value = 'Made twice';" \
       " d.querySelector('button.danger').click(); return true; })()"


@pytest.mark.parametrize("width", [1440, 390])
def test_a_folder_is_deleted_from_its_menu_and_restored_from_the_settings(dms, width):
    h = dms
    sp = ref(space(h, "Projects"))
    f, d = ref(folder(h, "sam", "Drafts", sp)), ref(doc(h, "sam", "Field notes", sp))
    with tab(h, "rana", f"/records/{f}", width) as (chrome, page, run):
        got = run(OPEN)
        assert got["link"] and got["seen"] and "Nothing is erased" in got["words"] and "Why it is deleted" in got["words"]
        assert got["over"] == f"/records/{f}" and got["wide"] <= 0 and got["inside"]
        run(SEND)
        chrome.event("Page.loadEventFired")
        assert run("location.pathname") == f"/records/{sp}"
        tree = run("document.body.innerHTML")
        assert f'href="/records/{d}"' in tree and f'href="/records/{f}"' not in tree
    assert read(h, f)["status"] == "removed"
    with tab(h, "amara", "/settings/deleted", width) as (chrome, page, run):
        assert "Made twice" in run("document.querySelector('.deleted-list').textContent")
        assert run("document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0
        run("document.querySelector('.deleted-list form button').click()")
        chrome.event("Page.loadEventFired")
        assert "Nothing is deleted." in run("document.body.textContent")
    assert read(h, f)["status"] == "active"
    with tab(h, "liam", f"/records/{f}", width) as (chrome, page, run):   # he may not delete: nothing offers it
        assert run(OPEN) == {"link": False} and M(h, "liam")
