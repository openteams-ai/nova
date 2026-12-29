"""The buttons a tree row shows on hover (its "+", the box that selects it, "Move to…") never lie over its title: the row keeps
their width clear all the time, so the title reads the same with the pointer on it, and no row changes height under it."""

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


def test_in_a_very_narrow_column_the_title_comes_before_the_buttons_that_move_a_row():
    """Too narrow for both: the pointer is offered the "+" alone, and the title gets the room of the others."""
    for r in _measured(200):
        assert r["title"] >= 40, json.dumps(r)
        assert r["movable"] is (False if r["has"] in ("move", "both", "away", "folder") else None), json.dumps(r)
        if r["plus"] is not None:
            assert max(r["name"], r["dot"]) <= r["plus"], json.dumps(r)
    assert all(r["movable"] for r in _measured(340) if r["movable"] is not None)
