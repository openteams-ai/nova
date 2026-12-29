"""The buttons a tree row shows on hover (its "+", the box that selects it, "Move to…") never lie over its title: the row keeps
their width clear all the time, so the title reads the same with the pointer on it, and no row changes height under it. A title
deep in the tree is still read (#563)."""

import json

import pytest

from chrome_helper import NO_FRAMES_JS, after_load, app_css, chrome_json

LONG = "Quarterly review of the supplier agreements for every workshop in the region"
PLUS = '<details class="menu-pop ot-add"><summary class="ot-plus">+</summary></details>'
MOVE = '<span class="ot-tools"><input type="checkbox" class="ot-pick"><button type="button" class="ot-moveto">&gt;</button></span>'
AWAY = '<a class="ot-away" href="#">x</a>'
ALL = MOVE.replace("</span>", AWAY + "</span>")


def _row(tag: str, count: str = "") -> str:
    return (f'<{tag} class="ot-row"><span class="ot-chev"></span><a class="ot-name ot-page" href="#"><span class="ot-ico"></span>'
            f'<span class="ot-title">{LONG}</span></a><span class="ot-dot"></span>{count}</{tag}>')


def _tree(depth: int = 3) -> str:
    """Rows with each set of buttons, side by side at every level down to ``depth``."""
    leaves = "".join(f'<li class="ot-node ot-leaf" data-has="{name}">{_row("div")}{buttons}</li>'
                     for name, buttons in (("plus", PLUS), ("move", MOVE), ("both", MOVE + PLUS), ("away", ALL + PLUS), ("none", "")))
    inner = leaves
    for _ in range(depth):
        inner = (f'<li class="ot-node ot-folder" data-has="folder"><details open>{_row("summary", "<span class=ot-n>12</span>")}'
                 f'<ul class="ot-list">{inner}</ul></details>{MOVE}{PLUS}</li>{leaves}')
    return f'<div class="otree ot-nav"><ul class="ot-list ot-top">{inner}</ul></div>'


SAY = """
const out = [];
for (const node of document.querySelectorAll(".ot-node")) {
  const row = node.querySelector(".ot-row"), box = (n) => n.getBoundingClientRect();
  const buttons = Array.from(node.children).filter((c) => c.matches(".ot-add,.ot-tools")).flatMap((c) => c.matches(".ot-add") ? [c] : Array.from(c.children));
  const tools = Array.from(node.children).find((c) => c.matches(".ot-tools")), plus = Array.from(node.children).find((c) => c.matches(".ot-add"));
  const name = box(row.querySelector(".ot-name")), dot = box(row.querySelector(".ot-dot")), n = row.querySelector(".ot-n");
  out.push({ has: node.dataset.has, name: name.right, dot: dot.right, title: box(row.querySelector(".ot-title")).width,
             buttons: buttons.length ? Math.min(...buttons.map((b) => box(b).left)) : null,
             movable: tools ? getComputedStyle(tools).pointerEvents !== "none" : null, plus: plus ? box(plus).left : null,
             row: box(row).right, count: n ? box(n).right : null });
}
document.getElementById("out").textContent = JSON.stringify(out);
"""


def _measured(width: int) -> list[dict]:
    doc = (f"<!doctype html><meta charset=utf-8><style>{app_css()}</style><body><div style='width:{width}px'>{_tree()}</div>"
           f"<pre id=out></pre><script>{NO_FRAMES_JS}</script><script>{after_load(SAY)}</script></body>")
    return chrome_json(doc=doc, window=(1000, 1600), budget=4000, timeout=60)


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width", [340, 480])
def test_a_title_ends_before_the_buttons_its_row_shows_on_hover(width):
    rows = _measured(width)
    assert {r["has"] for r in rows} == {"plus", "move", "both", "away", "none", "folder"}
    for r in rows:
        if r["buttons"] is not None:
            assert max(r["name"], r["dot"]) <= r["buttons"], json.dumps(r)   # neither the title nor its state lies under one
        if r["count"] is not None:   # the count stays at the end of the row (it steps aside on hover)
            assert r["row"] - r["count"] <= 6, json.dumps(r)
    plain, moved = (next(r for r in rows if r["has"] == h) for h in ("none", "both"))
    assert plain["name"] > moved["name"] + 60   # a row with no buttons keeps its whole width for the title


@pytest.mark.integration   # a browser
def test_in_a_very_narrow_column_the_title_comes_before_the_buttons_that_move_a_row():
    """Too narrow for both: the pointer is offered the "+" alone, and the title gets the room of the others."""
    for r in _measured(200):
        assert r["title"] >= 40, json.dumps(r)
        assert r["movable"] is (False if r["has"] in ("move", "both", "away", "folder") else None), json.dumps(r)
        if r["plus"] is not None:
            assert max(r["name"], r["dot"]) <= r["plus"], json.dumps(r)
    assert all(r["movable"] for r in _measured(340) if r["movable"] is not None)


# ------------------------------------------------------------------------------------------ deep in the tree
FORTY = "Check the spare winch before crane day 2"
DEEP = """
const out = [];
for (const t of document.querySelectorAll(".ot-title")) {
  let level = 0;
  for (let n = t; (n = n.parentElement.closest(".ot-list")); ) level += 1;
  const key = t.parentElement.querySelector(".key"), r = t.getBoundingClientRect();
  out.push({ level, cut: t.scrollHeight - t.clientHeight, key: key.getBoundingClientRect().width, left: r.left, right: r.right });
}
document.getElementById("out").textContent = JSON.stringify(out);
"""


def _deep(levels: int, nav: bool) -> str:
    """A task in a task to ``levels``, each row with its key, its count and every button."""
    inner = ""
    for i in range(levels):
        row = _row("summary", "<span class=ot-n>12</span>").replace(LONG, FORTY).replace('<span class="ot-title">', '<span class="key">WORK-1284</span><span class="ot-title">')
        inner = f'<li class="ot-node ot-page"><details open>{row}<ul class="ot-list">{inner}</ul></details>{MOVE}{PLUS}</li>'
    return f'<div class="otree{" ot-nav" if nav else ""}"><ul class="ot-list ot-top">{inner}</ul></div>'


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width, nav, window", [(340, True, 1280), (366, False, 390)], ids=["the column", "the outline on a phone"])
def test_a_title_of_forty_letters_is_read_whole_at_every_level_down_to_the_seventh(width, nav, window):
    doc = (f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><style>{app_css()}</style><body style='margin:0'>"
           f"<div style='width:{width}px'>{_deep(7, nav)}</div><pre id=out></pre><script>{NO_FRAMES_JS}</script><script>{after_load(DEEP)}</script></body>")
    rows = chrome_json(doc=doc, window=(window, 1600), budget=4000, timeout=60)
    assert [r["level"] for r in rows] == [1, 2, 3, 4, 5, 6, 7]
    assert not [r for r in rows if r["cut"] > 0 or r["right"] > width], json.dumps(rows)
    assert [r["left"] for r in rows if r["level"] >= 4] == sorted(r["left"] for r in rows if r["level"] >= 4)
    assert len({r["left"] for r in rows if r["level"] >= 4}) == 4   # one level is still told from the next
