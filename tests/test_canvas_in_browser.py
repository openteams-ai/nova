"""The canvas (``nova/web/canvas_pages.py``, ``CANVAS_JS``), in headless Chrome over the running app: a view opened and
saved unchanged has the text it had (with a place for each widget that had none), and a second kind of document, made up here, whose blocks have an order and no
positions, is opened, rearranged with the keyboard and saved.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import contextlib
import json
import re
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import UNTIL_JS
from nova import remarks, schema
from nova.web.canvas_pages import CanvasKind, canvas_draft, canvas_html
from nova.web.server import App, make_handler

pytestmark = pytest.mark.integration   # a browser


@contextlib.contextmanager
def served(app, path):
    """A signed-in tab on ``path`` of ``app``: yields ``(go, run)``, ``go`` opening another of its pages in the tab."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    with contextlib.ExitStack() as stack:
        stack.callback(httpd.server_close)
        stack.callback(httpd.shutdown)
        chrome, tab, run = stack.enter_context(chrome_tab(base + path, cookie=("nova_as", "rana"), window=(1440, 900)))

        def go(to):
            chrome.call("Page.navigate", {"url": base + to}, tab)
            chrome.event("Page.loadEventFired")

        def loaded():
            chrome.event("Page.loadEventFired")
        yield go, run, loaded


def script(run, js):
    return json.loads(run("(async () => {" + UNTIL_JS + js + "})()"))


# What the Code side shows: the text that Save would send.
TEXT = """
  document.querySelector('.dz-mode [data-mode="code"]').click();
  await until(() => !document.getElementById("dz-code").hidden, "the text");
  return JSON.stringify(document.getElementById("dz-toml").value);
"""


def _without_places_given(text, was):
    """``text`` without the grid places the canvas gave widgets that had none in ``was``: it shows those placed, and says
    where on saving."""
    doc = remarks.raw(text)
    for w, old in zip(doc["widget"], remarks.raw(was)["widget"], strict=True):
        if "grid" not in old:
            del w["grid"]
    return remarks.dumps(doc).strip()


def test_every_view_opened_and_saved_unchanged_has_the_same_text(hub):
    views = {v: hub.view(v) for v in hub.view_ids()}
    views = {v: schema.own_text(one.source).strip() for v, one in views.items() if one.source}
    assert views
    got = {}
    with served(App(hub, dev=True), "/") as (go, run, _):
        for vid in views:
            go(f"/define/views/{vid}/edit")
            got[vid] = _without_places_given(script(run, TEXT), views[vid])
    assert got == views


DOC = {"id": "shop-intake", "title": "Intake", "remark": "kept as written", "odd": {"a": 1},
       "block": [{"kind": "note", "title": "Name", "remark": "first"},
                 {"kind": "note", "title": "Date", "width": 6},
                 {"kind": "note", "title": "Memo"}]}


class Ordered(CanvasKind):
    """Blocks one after another."""

    root, blocks, drawn, save_path = "shop-editor", "block", "shown", "/shop/save"
    words = dict.fromkeys(("palette", "palette_help", "canvas", "empty", "code", "noscript"), "Shop")

    def read(self, source):
        return json.loads(source)

    def write(self, doc):
        return json.dumps(doc)

    def check(self, req, source, space):
        return []

    def draw(self, req, source, space):
        return [{"html": f"<p>{b['title']} as drawn</p>"} for b in json.loads(source)["block"]]


SCRIPT = """<script>document.addEventListener("DOMContentLoaded", () => window.PH.canvas(
  document.getElementById("shop-editor"), (c) => ({
    blocks: "block", drawn: "shown", draft: "/api/shop/draft", extra: () => ({}), grid: null,
    palette: [{ id: "note", label: "Note", about: "a note", glyph: "N" }],
    make: (k) => ({ kind: k, title: "New" }), of: (w) => w.kind, label: () => "Note",
    panelWhole: (panel) => panel.append(c.field("Title", c.input(c.doc.title, (v) => c.set(c.doc, "title", v)))),
    panelBlock: (panel, w) => panel.append(c.field("Words", c.input(w.title, (v) => c.set(w, "title", v)))),
    problem: (x) => x, count: () => "", reread: () => {},
    words: { untitled: "Untitled", whole: "The form", remove: "Take off", start: "Start", unreachable: "Away" },
  })));</script>"""


def test_a_kind_whose_blocks_have_an_order_is_opened_moved_by_keyboard_and_saved(hub):
    app, saved = App(hub, dev=True), []

    def page(req):
        return app.layout(req, "Shop", canvas_html(Ordered(), boot={"doc": DOC}, text_link="/shop") + SCRIPT)

    def save(req):
        saved.append(app.form(req)["source"])
        return app.layout(req, "Saved", "<p>Saved.</p>")

    auth = app.routes[0][3]
    app.routes[:0] = [(m, re.compile(p + "$"), fn, auth) for m, p, fn in (
        ("GET", "/shop", page), ("POST", "/shop/save", save),
        ("POST", "/api/shop/draft", lambda req: canvas_draft(Ordered(), req, app.body_json(req))))]
    with served(app, "/shop") as (_, run, loaded):
        got = script(run, """
          const cards = () => [...document.querySelectorAll("#dz-canvas .dz-w")];
          const names = () => cards().map((v) => v.querySelector(".dz-title").textContent);
          await until(() => cards().length === 3 && cards()[0].textContent.includes("as drawn"), "the blocks");
          const before = names();
          cards()[2].focus();
          document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowUp", bubbles: true }));
          await until(() => document.querySelector("#dz-status .done") && cards()[1].textContent.includes("Memo as drawn"), "the check");
          const tops = cards().map((v) => v.getBoundingClientRect().top);
          const focused = document.activeElement === cards()[1];
          cards()[1].click();
          return JSON.stringify({ before, after: names(), said: cards()[1].getAttribute("aria-label"),
            focused, downwards: tops[0] < tops[1] && tops[1] < tops[2],
            grips: document.querySelectorAll(".dz-resize").length, place: !!document.querySelector(".dz-place"),
            buttons: [...document.querySelectorAll("dialog.sp[open] .sp-foot button")].map((b) => b.textContent) });""")
        assert got == {"before": ["Name", "Date", "Memo"], "after": ["Name", "Memo", "Date"], "said": "Note: Memo. 2 of 3.",
                       "focused": True, "downwards": True, "grips": 0, "place": False, "buttons": ["Take off", "Cancel", "Done"]}
        run('document.querySelector("dialog.sp [data-primary]").click()')
        run('document.querySelector("#dz-propose button.primary").click()')
        loaded()
    name, date, memo = DOC["block"]
    assert [json.loads(s) for s in saved] == [{**DOC, "block": [name, memo, date]}]
