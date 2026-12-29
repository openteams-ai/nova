"""Pages that must read on a phone (390 px) and on a desktop (1280 px), drawn in headless Chrome with the app's own
stylesheet: a tree of records with columns (the name keeps a readable line, the columns stack beneath it, nothing scrolls
sideways) and a table field of the details (its rows stack, each cell under its column's name, a long comment has the
whole width). The tree is measured by its own box too, on part of a view's grid and in the view editor's preview.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import json

import pytest
from conftest import M
from measure_page import _measure
from nova import views as viewmod
from nova.web.server import App
from test_ui_fixes import _rows_table
from test_view_via import FOLDER, _folders, _type, _view

pytestmark = pytest.mark.integration   # a browser

TREE = """
const rows = [...document.querySelectorAll('ul.tree.cols li:not(.tree-head)')].map(li => {
  const a = li.querySelector(':scope > a').getBoundingClientRect(), cs = [...li.querySelectorAll('.tree-c:not(.none)')];
  return {name: li.querySelector(':scope > a').textContent, w: a.width, h: a.height, bottom: a.bottom,
          cellsTop: cs.length ? Math.min(...cs.map(c => c.getBoundingClientRect().top)) : null,
          cellsRight: cs.length ? Math.max(...cs.map(c => c.getBoundingClientRect().right)) : 0, row: li.getBoundingClientRect().right};
});
const head = document.querySelector('ul.tree.cols li.tree-head');
return {inner: window.innerWidth, page: document.documentElement.scrollWidth, rows, head: head ? getComputedStyle(head).display : null,
        labels: [...document.querySelectorAll('ul.tree.cols .tree-c .vh')].slice(0, 3).map(v => getComputedStyle(v).position)};
"""

WITH_COLUMNS = '''id = "below"
title = "Below"
of = "Binder"

[[widget]]
kind = "tree"
title = "All below it"
type = "Binder"
via = "up"
columns = ["name", "up"]
'''


def _tree_page(hub) -> str:
    made = _folders(hub)
    amara = M(hub, "amara")
    for name in ("Let people save a cart and come back to it on another device without signing in again",
                 "Keep the receipts for every repair a customer asked for in one place, newest first"):
        hub.create_record(amara, "Binder", {"name": name, "up": {"reference": made["Root"]}})
    _view(hub, WITH_COLUMNS)
    v, me = hub.view("below"), amara
    one = viewmod.compute(hub, me, v, viewmod.context(hub, me, v, made["Root"]))[0]
    shown = App(hub, dev=False).view_widget({"me": me, "query": {}, "path": "/views/below"}, me, one, "Below")
    return f'<!doctype html><meta charset=utf-8><link rel="stylesheet" href="/static/app.css"><body><main>{shown}</main></body>'


def test_on_a_phone_a_tree_with_columns_keeps_its_names_readable_and_stacks_the_columns_beneath(hub):
    got = _measure(_tree_page(hub), 390, TREE)
    assert got["inner"] == 390 and got["page"] <= 390, got            # nothing scrolls sideways
    assert len(got["rows"]) >= 5
    for r in got["rows"]:
        assert r["w"] >= 150, r                                       # the name has a line of its own, not a sliver
        assert r["h"] <= 20 * 4, r                                    # a long name takes a few lines, not a column of letters
        assert r["cellsTop"] is None or r["cellsTop"] >= r["bottom"] - 1, r   # the columns are beneath it
        assert r["cellsRight"] <= r["row"] + 1, r
    assert got["head"] == "none"                                     # the names above the columns say nothing now
    assert set(got["labels"]) == {"static"}                           # so each cell says its own


def test_on_a_desktop_a_tree_with_columns_keeps_them_beside_the_name_under_their_heads(hub):
    got = _measure(_tree_page(hub), 1280, TREE)
    assert got["page"] <= 1280, got
    assert len(got["rows"]) >= 5
    for r in got["rows"]:
        assert r["cellsTop"] is None or r["cellsTop"] < r["bottom"], r  # the columns share the name's row
        assert r["w"] >= 300, r
    assert got["head"] == "flex"
    assert set(got["labels"]) == {"absolute"}                         # a screen reader's, not drawn


NESTED = """
const read = (box) => {
  const edge = box.getBoundingClientRect(), rows = [...box.querySelectorAll('ul.tree.cols li:not(.tree-head)')];
  const broken = [];
  for (const a of box.querySelectorAll('ul.tree.cols li > a')) {
    const text = a.firstChild;
    for (const m of text.data.matchAll(/\\S+/g)) {
      const word = document.createRange();
      word.setStart(text, m.index); word.setEnd(text, m.index + m[0].length);
      if (new Set([...word.getClientRects()].map((r) => Math.round(r.top))).size > 1) broken.push(m[0]);
    }
  }
  const cells = [...box.querySelectorAll('ul.tree.cols li:not(.tree-head) .tree-c')];
  const wrap = box.querySelector('ul.tree.cols').parentElement;
  return {rows: rows.length, broken, cells: cells.length, scrolls: wrap.scrollWidth > wrap.clientWidth + 1,
          names: Math.min(...rows.map((li) => li.querySelector(':scope > a').getBoundingClientRect().width)),
          cut: [...cells, ...box.querySelectorAll('ul.tree.cols li > a')].filter((c) => {
            const r = c.getBoundingClientRect(); return r.right > edge.right || c.scrollWidth > c.clientWidth + 1 && c.clientWidth; }).length,
          beneath: rows.every((li) => li.querySelector('.tree-c').getBoundingClientRect().top
                                      >= li.querySelector(':scope > a').getBoundingClientRect().bottom - 1),
          lefts: new Set(cells.filter((c, i) => i % (cells.length / rows.length) === 0)
                              .map((c) => Math.round(c.getBoundingClientRect().left))).size};
};
return {page: document.documentElement.scrollWidth, live: read(document.querySelector('.dash-cell')),
        preview: read(document.querySelector('.dz-body'))};
"""


def _nested_page(hub, columns: list[str], wide: int) -> str:
    """A tree eight levels deep with ``columns``, ``wide`` of the grid's twelve columns, as the view shows it, and the same
    widget as the view editor previews it, on a card of the width half its canvas has."""
    extra = "".join(f'[[field]]\nname = "{c}"\n' for c in columns)
    _type(hub, FOLDER.replace('["Binder", "Sheet"]', '["Binder"]') + extra, "Binder")
    amara, under = M(hub, "amara"), None
    for n in range(8):
        rec = hub.create_record(amara, "Binder", {
            "name": f"Collect the readings from every station on the line, part {n}", **{c: "In progress" for c in columns},
            **({"up": {"reference": under}} if under else {})})
        under = f"Binder/{rec['id']}"
    _view(hub, 'id = "nested"\ntitle = "Nested"\n[[widget]]\nkind = "tree"\ntitle = "All"\ntype = "Binder"\n'
               f'columns = {columns!r}\ngrid = {{x = 0, y = 0, w = {wide}, h = 4}}\n'.replace("'", '"'))
    app, req, v = App(hub, dev=False), {"me": amara, "query": {}, "path": "/views/nested"}, hub.view("nested")
    preview = app.view_widget(req, amara, viewmod.compute(hub, amara, v)[0], live=False)
    return ('<!doctype html><meta charset=utf-8><link rel="stylesheet" href="/static/app.css"><body><main>'
            f'{app.view_widgets(req, amara, v)}'
            f'<div class="dz-w" style="position:relative;width:290px"><div class="dz-body" inert>{preview}</div></div></main></body>')


def test_a_tree_with_columns_on_half_a_views_grid_breaks_no_word_and_cuts_no_column_at_any_depth(hub):
    got = _measure(_nested_page(hub, ["stage", "keeper", "due"], 6), 1280, NESTED)   # a desktop's window, a narrow widget
    for box in (got["live"], got["preview"]):
        assert box["rows"] == 8 and box["cells"] == 24, got
        assert box["broken"] == [], box                               # a name wraps between its words, never inside one
        assert box["names"] >= 120, box
        assert box["cut"] == 0 and not box["scrolls"], box            # every column is there to read, the last one too
        assert box["beneath"], box


def test_a_tree_with_more_columns_than_its_box_holds_scrolls_and_keeps_its_names_whole(hub):
    got = _measure(_nested_page(hub, ["one", "two", "three", "four", "five", "six", "seven", "eight"], 12), 1280, NESTED)
    live = got["live"]
    assert live["rows"] == 8 and live["cells"] == 64, got
    assert live["broken"] == [] and live["names"] >= 190, live
    assert not live["beneath"] and live["lefts"] == 1, live           # beside the names, lined up at every depth
    assert live["scrolls"] and got["page"] <= 1280, got               # in the widget's own box: the page stays put


COMMENT = ("Please add a test for the long case, where the title of the pull request names a story that has since moved, "
           "and say in the description what you did about the review that asked for it. " * 2)
TABLE = """
const t = document.querySelector('table.kv table.rows'), box = t.closest('.tablewrap');
const cell = t.querySelector('td.col-long'), r = cell.getBoundingClientRect();
return {inner: window.innerWidth, page: document.documentElement.scrollWidth, boxScrolls: box.scrollWidth > box.clientWidth + 1,
        w: r.width, h: r.height, label: getComputedStyle(cell, '::before').content, thead: getComputedStyle(t.tHead).display,
        wideLabels: [...t.querySelectorAll('td')].slice(0, 5).map(td => td.getAttribute('data-label'))};
"""


def _comment_page() -> str:
    """The record page's own structure for a table field: the details table, its wide row, the table in its box."""
    table, *_ = _rows_table([("when", "date"), ("by", "string"), ("kind", "string"), ("comment", "text")], [
        {"when": "2026-12-01", "by": "Kim Fraser", "kind": "review", "comment": COMMENT},
        {"when": "2026-12-02", "by": "Lee Ashford", "kind": "note", "comment": "Done."}])
    return ('<!doctype html><meta charset=utf-8><link rel="stylesheet" href="/static/app.css"><body><main>'
            '<table class="kv"><tr class="kv-wide"><th colspan=2 scope=colgroup>Comments</th></tr>'
            f'<tr class="kv-wide"><td colspan=2>{table}</td></tr></table></main></body>')


def test_on_a_phone_a_table_field_stacks_its_rows_so_a_long_comment_has_the_whole_width():
    got = _measure(_comment_page(), 390, TABLE)
    assert got["inner"] == 390 and got["page"] <= 390, got
    assert not got["boxScrolls"], got                                 # no table wider than its box to scroll
    assert got["w"] >= 250, got                                       # the comment reads at the width of the card, not 1-2 letters
    assert got["h"] <= 20 * 14, got
    assert got["label"] == '"Comment"' and got["thead"] == "none", got   # each cell names its column once heads are gone


def test_on_a_desktop_a_table_field_stays_a_table_with_its_heads():
    got = _measure(_comment_page(), 1280, TABLE)
    assert got["page"] <= 1280 and got["thead"] != "none" and got["label"] in ("none", "normal"), got
    assert got["wideLabels"][0] == "When", got


def test_on_a_phone_the_cards_of_a_board_on_a_record_s_tab_stand_apart(hub):
    _folders(hub)
    _view(hub, json.dumps({"id": "cards", "title": "Cards", "widget": [{"kind": "board", "title": "By place", "type": "Binder", "group_by": "up"}]}))
    amara, v = M(hub, "amara"), hub.view("cards")
    shown = App(hub, dev=False).view_widget({"me": amara, "query": {}, "path": "/views/cards"}, amara, viewmod.compute(hub, amara, v)[0], "Cards")
    page = '<!doctype html><meta charset=utf-8><link rel="stylesheet" href="/static/app.css"><body><main class="record"><div class="rec-tab">' + shown + "</div></main></body>"
    got = _measure(page, 390, """return [...document.querySelectorAll('.board .col')].map(c => [...c.children].map(x => { const r = x.getBoundingClientRect(); return [r.top, r.bottom]; }));""")
    assert max(map(len, got)) >= 3, got   # its head and two cards at least
    for col in got:
        assert all(below[0] >= above[1] for above, below in zip(col, col[1:])), got


def test_the_shade_at_a_table_s_edge_is_the_ground_it_stands_on():
    boxes = "".join(f'<div class="{c}"><div class="tablewrap"><table><tr><td>One</table></div></div>' for c in ("card", "dash-cell", "dz-w"))
    page = f'<!doctype html><html data-theme="dark"><meta charset=utf-8><link rel="stylesheet" href="/static/app.css"><body><main>{boxes}</main></body></html>'
    got = _measure(page, 390, """const probe = document.body.appendChild(document.createElement('i'));
return [...document.querySelectorAll('.tablewrap')].map(t => { probe.style.color = getComputedStyle(t).getPropertyValue('--cover');
  return [t.parentElement.className, getComputedStyle(probe).color, getComputedStyle(t.parentElement).backgroundColor]; });""")
    assert len(got) == 3 and all(cover == ground for _, cover, ground in got), got


def test_what_a_record_s_page_says_under_its_title_stands_apart_from_the_buttons_beside_it():
    page = ('<!doctype html><meta charset=utf-8><link rel="stylesheet" href="/static/app.css"><body><main class="record"><div class="pagehead"><h1>Due</h1>'
            '<div class="actions"><a class="btn">Edit</a></div></div><div class="flash info"><p>It has 1 widget. <a class="btn">Open the view</a></p></div></main></body>')
    for wide in (390, 1280):
        got = _measure(page, wide, "return [document.querySelector('.pagehead').getBoundingClientRect().bottom, document.querySelector('.flash p').getBoundingClientRect().top];")
        assert got[1] - got[0] >= 8, (wide, got)
