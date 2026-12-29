"""The record structure page (``/define/structure``) and a type that names its owners (``owner``, one or a list): it is drawn
under the first of them and names the others, and changing what it is part of never drops one of them unsaid. On the
neutral organization (a boatyard) with a few types of its own: shelves, binders, crates and sheets."""
import contextlib
import html
import re
import threading
import urllib.parse
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import snapshot_hub
from nova import remarks
from nova.web.server import App, make_handler
from test_core_is_neutral import NEUTRAL

TITLE = [{"name": "title", "label": "Title", "type": "string", "required": True}]
SHELF = {"id": "Shelf", "label": "Shelf", "plural": "Shelves", "scheme": "yardwork", "title": "{title}", "field": TITLE}
BINDER = {**SHELF, "id": "Binder", "label": "Binder", "plural": "Binders", "owner": ["Shelf", "Binder", "Crate"]}
CRATE = {**SHELF, "id": "Crate", "label": "Crate", "plural": "Crates", "owner": ["Binder", "Shelf"]}
SHEET = {**SHELF, "id": "Sheet", "key": "SHT", "label": "Sheet", "plural": "Sheets", "owner": ["Shelf", "Binder", "Crate"]}
MEMO = {"id": "Memo", "extends": "Sheet", "label": "Memo", "plural": "Memos", "key": "MEMO"}
LOG = {**SHELF, "id": "Log", "label": "Log", "plural": "Logs", "owner": "Shelf"}
TAG = {**SHELF, "id": "Tag", "label": "Tag", "plural": "Tags", "part_of": "on", "field": TITLE + [
    {"name": "on", "label": "On", "type": "reference", "target": ["Crate", "Binder"], "required": True}]}
RACK = {**SHELF, "id": "Rack", "label": "Rack", "plural": "Racks"}


def _build(h):
    h.install(NEUTRAL)
    una, finn = h.member("una"), h.member("finn")
    plain = [{k: v for k, v in d.items() if k != "owner"} for d in (BINDER, CRATE)]   # each may own the other: made first
    for doc in (SHELF, *plain, BINDER, CRATE, SHEET, MEMO, LOG, TAG, RACK):
        h.approve(finn, "type", doc["id"], h.propose("type", una, remarks.dumps(doc), "types")["version"])


@pytest.fixture
def yard():
    return snapshot_hub("structure-owners", NEUTRAL, _build)


def page(h, method="GET", path="/define/structure", form=()):
    code, _, body = App(h, dev=True).handle(method, path, {"cookie": "nova_as=una", "sec-fetch-site": "same-origin",
                                                          "content-type": "application/x-www-form-urlencoded"},
                                            urllib.parse.urlencode(list(form)).encode())
    return code, body.decode()


def propose(h, t, op, *owners):
    """What the page's form or its drag posts: the status, and the type's text as then proposed (None when refused)."""
    code, body = page(h, "POST", form=[("type", t), ("op", op), *(("owner", o) for o in owners or [""])])
    if code != 303:
        return code, html.unescape(body)
    v = h.definition_versions("type", t)[0]
    assert v["status"] == "proposed"
    return code, {**remarks.raw(v["source"]), "note": v["note"]}


def nodes(body):
    """{type: (its indent, its box's words, what it says below itself, what a screen reader is told)}, as drawn."""
    out = {}
    for t, rest in re.findall(r'<a [^>]*class="st-node[^>]*data-type="(\w+)"(.*?)</a>', body, re.S):
        said = re.search(r'class="st-also"[^>]*>([^<]*)<', rest)
        out[t] = (int(re.search(r'<rect x="(\d+)"', rest).group(1)), said and said.group(1),
                  re.search(r'aria-label="([^"]*)"', rest).group(1))
    return out


def test_a_type_is_drawn_under_the_first_of_its_owners_and_names_the_others(yard):
    got = nodes(page(yard)[1])
    top = got["Shelf"][0]
    assert got["Shelf"][1:] == (None, "Shelves")
    assert got["Binder"] == (got["Log"][0], "also part of binders and crates", "Binders, part of shelves, binders and crates")
    assert got["Sheet"][:2] == (got["Log"][0], "also part of binders and crates")
    assert got["Log"][0] > top and got["Log"][1:] == (None, "Logs, part of shelves")     # one owner, named with no list
    assert got["Memo"] == (got["Sheet"][0], got["Sheet"][1], "Memos, part of shelves, binders and crates")   # its kind's owners
    # a crate goes in a binder and a binder in a crate: each is drawn, under an owner that is not below it
    assert got["Crate"][0] > got["Binder"][0] and got["Crate"][1] == "also part of shelves"
    assert got["Tag"][0] > got["Crate"][0] and got["Tag"][1] == "also part of binders"   # the older way to say an owner
    novas = set(yard.fixed_types())                                                       # how the organization works, not what it keeps
    assert set(got) >= set(yard.record_types()) - novas and not set(got) & novas          # none is lost
    st = App(yard, dev=True)._structure()
    assert len(st["rows"]) == len(st["types"]) and st["owner"]["Sheet"] == "Shelf"
    assert not any(a["from"] == "Sheet" for a in st["arcs"])     # its owners are drawn once, not as reference fields too


def test_dragging_a_type_with_several_owners_adds_one_and_takes_none_away(yard):
    code, doc = propose(yard, "Sheet", "add-owner", "Rack")
    assert code == 303 and doc["owner"] == ["Shelf", "Binder", "Crate", "Rack"] and "part_of" not in doc
    assert doc["note"] == "Sheets are part of shelves, binders, crates and racks"
    code, doc = propose(yard, "Sheet", "add-owner", "Log")       # on top of the one waiting: nothing it added is dropped
    assert code == 303 and doc["owner"] == ["Shelf", "Binder", "Crate", "Rack", "Log"]
    assert propose(yard, "Binder", "add-owner", "Crate")[0] == 422    # it is part of crates already
    code, doc = propose(yard, "Tag", "add-owner", "Rack")
    assert code == 303 and doc["part_of"] == "on" and doc["field"][-1]["target"] == ["Crate", "Binder", "Rack"]
    code, said = propose(yard, "Shelf", "owner", "Log")
    assert code == 422 and "a type is never part of its own part" in said


def test_a_type_with_one_owner_moves_and_one_taken_away_is_said(yard):
    code, doc = propose(yard, "Log", "owner", "Rack")
    assert code == 303 and doc["owner"] == "Rack" and doc["note"] == "Logs are part of racks, no longer of shelves"
    code, doc = propose(yard, "Sheet", "owner", "Shelf", "Crate")          # the panel's list, with one no longer picked
    assert code == 303 and doc["owner"] == ["Shelf", "Crate"]
    assert doc["note"] == "Sheets are part of shelves and crates, no longer of binders"
    code, doc = propose(yard, "Binder", "owner", "")
    assert code == 303 and "owner" not in doc
    assert doc["note"] == "Binders stand alone (no longer part of shelves, binders and crates)"
    code, said = propose(yard, "Memo", "owner", "")                        # what its kind says is changed there
    assert code == 422 and "Memos are part of what sheets are part of: change it there" in said
    code, doc = propose(yard, "Memo", "owner", "Binder")                   # but it may be part of fewer
    assert code == 303 and doc["owner"] == "Binder" and "field" not in doc


def test_the_panel_shows_every_owner_picked_and_sent_as_it_stands_changes_nothing(yard):
    panel = page(yard, path="/define/structure?type=Sheet")[1].split('id="st-panel"', 1)[1]
    select = re.search(r'<select name="owner"[^>]*>.*?</select>', panel, re.S).group(0)
    picked = re.findall(r'value="(\w+)" selected', select)
    assert " multiple" in select and picked == ["Shelf", "Binder", "Crate"]
    code, said = propose(yard, "Sheet", "owner", *picked)
    assert code == 422 and "Sheets are already part of shelves, binders and crates" in said
    panel = page(yard, path="/define/structure?type=Log")[1].split('id="st-panel"', 1)[1]
    select = re.search(r'<select name="owner"[^>]*>.*?</select>', panel, re.S).group(0)
    assert " multiple" not in select and re.findall(r'value="(\w+)" selected', select) == ["Shelf"]


@contextlib.contextmanager
def tab(h):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(h, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}/define/structure", cookie=("nova_as", "una"),
                        window=(1400, 1400)) as (chrome, tab_, run):
            yield chrome, tab_, run
    finally:
        httpd.shutdown()
        httpd.server_close()


DROP = """(() => {
  const box = (sel) => { const r = document.querySelector(sel + " rect").getBoundingClientRect(); return [r.left + 20, r.top + r.height / 2]; };
  const from = document.querySelector('.st-node[data-type="%s"]'), [x0, y0] = box('.st-node[data-type="%s"]'), [x1, y1] = box('%s');
  const at = (kind, x, y, on) => on.dispatchEvent(new PointerEvent(kind, { clientX: x, clientY: y, button: 0, bubbles: true }));
  at("pointerdown", x0, y0, from);
  for (let i = 1; i <= 4; i++) at("pointermove", x0 + (x1 - x0) * i / 4, y0 + (y1 - y0) * i / 4, window);
  at("pointerup", x1, y1, window);
  const dlg = document.getElementById("st-move"), f = dlg.querySelector("form");
  const got = dlg.open ? { op: f.elements.op.value, type: f.elements.type.value, owner: f.elements.owner.value,
                           words: document.getElementById("st-move-what").textContent } : null;
  if (dlg.open) dlg.close();
  return got;
})()"""


@pytest.mark.integration   # a browser
def test_a_drag_says_what_it_adds_or_ends_before_it_is_proposed(yard):
    """In a browser: the words a drop asks with, and what its form sends; what a type says below itself stays clear of the
    drawing beside it."""
    def drop(run, t, on):
        return run(DROP % (t, t, f'.st-node[data-type="{on}"]' if on else ".st-root"))
    with tab(yard) as (chrome, page_, run):
        got = drop(run, "Sheet", "Rack")
        assert (got["op"], got["type"], got["owner"]) == ("add-owner", "Sheet", "Rack")
        assert got["words"].startswith("Let Sheets be part of Racks as well? They stay part of shelves, binders and crates.")
        assert drop(run, "Sheet", "Crate") is None                        # it is part of crates already: nothing to ask
        got = drop(run, "Sheet", "")
        assert (got["op"], got["owner"]) == ("owner", "")
        assert got["words"].endswith("part of nothing? They will no longer be part of shelves, binders and crates.")
        got = drop(run, "Log", "Rack")
        assert got["op"] == "owner" and got["words"].endswith("They will no longer be part of shelves.")
        # sent as the dialog sends it, the proposal keeps the owners there were
        run(DROP.replace("if (dlg.open) dlg.close();", "") % ("Sheet", "Sheet", '.st-node[data-type="Rack"]'))
        run("document.querySelector('#st-move button.primary').click()")
        chrome.event("Page.loadEventFired")
        assert remarks.raw(yard.definition_versions("type", "Sheet")[0]["source"])["owner"] == ["Shelf", "Binder", "Crate", "Rack"]
        over = run("""(() => {
          const also = [...document.querySelectorAll(".st-also")].map((t) => t.getBoundingClientRect());
          const boxes = [...document.querySelectorAll(".st-node rect")].map((r) => r.getBoundingClientRect());
          return { drawn: also.length, hit: also.filter((a) => boxes.some((b) =>
            a.left < b.right && b.left < a.right && a.top + 1 < b.bottom && b.top < a.bottom - 1)).length };
        })()""")
        assert over["drawn"] >= 5 and over["hit"] == 0, over
