"""A run's step diagram and a record's workflow map in headless Chrome, drawn by the node graph (nova/web/vendor/
nodegraph.js) from the data the server says (``_flow_graph`` in nova/web/server.py, ``lifecycle_map`` in
nova/web/work_panel.py). The pages are the app's own, their scripts fetched as a browser fetches them
(tests/live_page.py).

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import json

import pytest

from chrome_helper import app_css
from conftest import UNTIL_JS, M, run_served_page
from live_page import live
from nova.visibility import Viewer
from nova.web import assets
from nova.web.server import App
from test_journey import _visit
from test_web import run_of

BUNDLE = assets.VENDOR_DIR / "nodegraph.js"

SCRIPT = UNTIL_JS + """
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
const sideways = () => document.documentElement.scrollWidth - document.documentElement.clientWidth;
// where a thing is against its graph's box and the window: seen whole, and under none of the graph's own panels
const seen = (n) => {
  const box = n.closest(".ng"), r = n.getBoundingClientRect(), v = box.getBoundingClientRect();
  const panels = [...box.querySelectorAll(".react-flow__panel")].filter((p) => !p.classList.contains("react-flow__attribution"))
    .map((p) => p.getBoundingClientRect());
  return { inside: r.left >= v.left - 1 && r.right <= v.right + 1 && r.top >= v.top - 1 && r.bottom <= v.bottom + 1,
    covered: panels.some((q) => r.left < q.right && r.right > q.left && r.top < q.bottom && r.bottom > q.top),
    window: r.left >= 0 && r.right <= window.innerWidth + 1 && r.top >= 0 && r.bottom <= window.innerHeight + 1 };
};
const run = (body) => (async () => {
  try { await body(); } catch (e) { out.error = String(e && e.stack || e) + " | done: " + Object.keys(out); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""

RUN_PAGE = SCRIPT + """run(async () => {
  await until(() => document.querySelector(".ng-host[data-drawn] .ng-node"), "the diagram");
  await wait(200);
  const host = document.querySelector(".ng-host");
  const cards = [...host.querySelectorAll(".ng-node")];
  out.cards = cards.map((n) => ({ tag: n.tagName, href: n.getAttribute("href"), label: n.getAttribute("aria-label"),
    text: n.textContent, dim: n.classList.contains("dim"), current: n.classList.contains("current"),
    ai: !!n.querySelector(".ng-ai") }));
  out.current = cards.filter((n) => n.classList.contains("current")).map(seen)[0];
  out.cond = host.querySelectorAll("path.ng-edge.cond").length;
  out.wires = host.querySelectorAll("path.ng-edge").length;
  out.drawn = host.querySelectorAll(".ng").length;
  window.PH.wire(document);  // a part of the page redrawn after a save: nothing is drawn twice
  await wait(100);
  out.again = host.querySelectorAll(".ng").length;
  out.key = getComputedStyle(document.querySelector(".legend.ng-key")).display;
  out.page = sideways();
  // a card with a link is followed by a click, and not by the click that ends a drag of it
  const a = host.querySelector("a.ng-node"), r = a.getBoundingClientRect(), x = r.left + 20, y = r.top + 10;
  const mouse = (type, dx) => a.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, view: window,
    clientX: x + dx, clientY: y + dx, button: 0, buttons: type === "mouseup" ? 0 : 1 }));
  const followed = [];
  window.addEventListener("click", (ev) => { followed.push(!ev.defaultPrevented); ev.preventDefault(); });
  mouse("mousedown", 0); mouse("mousemove", 20); mouse("mousemove", 40); mouse("mouseup", 40);
  const dragged = new MouseEvent("click", { bubbles: true, cancelable: true, view: window });
  a.dispatchEvent(dragged);
  out.afterDrag = !dragged.defaultPrevented;
  await wait(100);
  followed.length = 0;
  a.click();
  out.afterClick = followed;
  out.draggable = a.draggable;
});"""


def _unread_type(monkeypatch):
    """A run about a record keeps a page of its own for who may not read the record's type."""
    monkeypatch.setattr(App, "_may_read", lambda self, me, rtype: False)


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width", [1440, 390])
def test_a_run_s_page_draws_its_steps_as_cards_with_links_and_the_current_one_in_view(hub, monkeypatch, width):
    run, _ = _visit(hub, upto="in-progress")
    _unread_type(monkeypatch)
    got = live(hub, f"/runs/{run['id']}", RUN_PAGE, width, 1400, who="amara")
    cards = got["cards"]
    wf = hub.workflow(run["workflow_id"], run["version"])[0]
    assert len(cards) == len(wf.steps) and got["drawn"] == got["again"] == 1
    assert got["wires"] == len(App(hub, dev=True)._flow_graph(wf)["edges"]) and got["cond"] > 0
    assert got["wires"] < sum(len(s.after) for s in wf.steps)  # not the wires the others already say
    now = [c for c in cards if c["current"]]
    assert now and all("where it is now" in c["label"] for c in now)
    assert got["current"] == {"inside": True, "covered": False, "window": True}
    # its state in words, on the card and in its name; a step not needed is dashed and says so
    end = next(c for c in cards if c["label"].startswith("Task: End the visit"))
    assert "Now" in end["text"] and "Technician" in end["text"] and end["tag"] == "A" and end["href"].startswith("/items/")
    skipped = [c for c in cards if c["dim"]]
    assert skipped and all("Not needed" in c["label"] and "Not needed" in c["text"] for c in skipped)
    assert any(c["ai"] and "an agent here could do it" in c["label"] for c in cards)
    assert {c["tag"] for c in cards} == {"A", "DIV"}  # a link where there is an item, else read, not pressed
    assert len({c["label"] for c in cards}) == len(cards)  # no two stops by one name
    assert got["key"] != "none"
    assert got["draggable"] is False and got["afterDrag"] is False and got["afterClick"] == [True]


@pytest.mark.integration   # a browser
def test_a_step_a_member_may_not_see_is_drawn_without_its_title_condition_or_state(hub, monkeypatch):
    run = run_of(hub, "workshop-reading-review")
    wf = hub.workflow(run["workflow_id"], run["version"])[0]
    jo = Viewer(hub, M(hub, "jo"))
    hidden = [s for s in wf.steps if jo.step_state(wf, run, s.id) is None]
    assert hidden
    _unread_type(monkeypatch)
    got = live(hub, f"/runs/{run['id']}", SCRIPT + """run(async () => {
      await until(() => document.querySelector(".ng-host[data-drawn] .ng-node"), "the diagram");
      const host = document.querySelector(".ng-host");
      out.cards = [...host.querySelectorAll(".ng-node")].map((n) => ({ text: n.textContent, label: n.getAttribute("aria-label"),
        id: n.dataset.node, title: n.title, tag: n.tagName, state: ["dim", "current"].filter((c) => n.classList.contains(c)) }));
      out.all = host.innerHTML + " " + document.body.textContent;
    });""", 1440, 1400, who="jo")
    kept = [c for c in got["cards"] if c["id"].startswith("hidden-")]
    assert len(kept) == len(hidden)
    for c in kept:
        assert c["text"] == "TA step you may not seeTask" and c["tag"] == "DIV" and c["state"] == []
        assert c["label"].startswith("Task: A step you may not see") and "only" not in c["label"]
    for s in hidden:
        assert s.title not in got["all"], s.id
        assert f'data-node="{s.id}"' not in got["all"], s.id


OPEN = SCRIPT + """
const link = () => document.querySelector("a.wfs-view, a.wf-link");
const dialog = () => document.querySelector("dialog.form-modal");
async function open() {
  link().click();
  await until(() => dialog() && dialog().querySelector(".ng-host[data-drawn] .ng-node.current"), "the map");
  await wait(300);
}
"""

DIALOG = OPEN + """run(async () => {
  out.before = [!!window.NovaNodeGraph, document.querySelectorAll('script[src*="nodegraph"]').length];
  await open();
  const host = dialog().querySelector(".ng-host"), ng = host.querySelector(".ng");
  out.scripts = [...document.querySelectorAll('script[src*="nodegraph"]')].map((s) => s.getAttribute("src"));
  out.widths = [ng.getBoundingClientRect().width, host.clientWidth];
  out.wide = [dialog().classList.contains("wide"), host.hasAttribute("data-wide"), dialog().getBoundingClientRect().width];
  out.focus = document.activeElement.getAttribute("aria-label");
  out.current = seen(host.querySelector(".ng-node.current"));
  out.label = ng.getAttribute("aria-label");
  out.key = [...dialog().querySelectorAll(".lc-legend")].map((p) => [getComputedStyle(p).display, p.textContent])[0];
  out.names = [...host.querySelectorAll(".ng-label")].map((n) => [n.tagName, n.getAttribute("role"), n.getAttribute("aria-label"), n.textContent]);
  // a wire says what it is when pointed at
  out.hit = [[...host.querySelectorAll("path.ng-hit title")].map((t) => t.textContent), [...host.querySelectorAll("path.ng-hit")].some((p) => {
    for (let at = 10; at < p.getTotalLength(); at += 10) {
      const q = p.getPointAtLength(at).matrixTransform(p.getScreenCTM());
      if (document.elementFromPoint(q.x, q.y) === p) return true;
    }
    return false;
  })];
  out.page = sideways();
  // Escape is left to the dialog, which closes on it; the graph goes with it
  const node = host.querySelector(".ng-node.current");
  node.focus();
  out.escape = node.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
  dialog().requestClose();
  out.closed = !dialog() || !dialog().open;
  // opened again (and put away by its button): drawn again, by the script already there
  await open();
  const again = dialog().querySelector(".ng-host");
  out.reopened = [document.querySelectorAll('script[src*="nodegraph"]').length, document.querySelectorAll(".ng").length];
  dialog().querySelector("[data-modal-close]").click();
  out.gone = [!!dialog(), again.childElementCount, again.graph];
});"""


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844)])
def test_the_map_in_its_dialog_loads_the_graph_when_opened_and_shows_where_the_record_is(hub, width, height):
    _, ref = _visit(hub)
    seen_ = []
    got = live(hub, App(hub, dev=True).record_href(ref), DIALOG, width, height, who="amara", seen=seen_)
    assert got["before"] == [False, 0]  # not on every record page
    assert len(got["scripts"]) == 1 and got["scripts"][0] == assets.vendor_url("nodegraph.js")
    assert sum("nodegraph.js" in p for p in seen_) == 1
    assert abs(got["widths"][0] - got["widths"][1]) <= 1 and got["widths"][0] > (900 if width > 640 else 250)
    assert got["wide"][0] and got["wide"][1] and (width < 640 or got["wide"][2] > 1000)
    assert got["focus"] == "Close"
    assert got["current"] == {"inside": True, "covered": False, "window": True}
    assert got["label"].startswith("How visit records move:") and got["label"].endswith("now Customer stepped out")
    assert got["key"][0] != "none" and "where it is now" in got["key"][1] and "not been there" in got["key"][1]
    assert all(tag == "SPAN" and role == "img" and label for tag, role, label, _ in got["names"])
    assert any("step 6 of the way it came" in label for _, _, label, _ in got["names"])
    assert any("a move you can make from here" in label for _, _, label, _ in got["names"])
    assert any(" to " in t and t.endswith(")") for t in got["hit"][0]) and got["hit"][1]
    assert got["page"] <= 0
    assert got["escape"] is True and got["closed"]
    assert got["reopened"] == [1, 1] and got["gone"] == [False, 0, None]


@pytest.mark.integration   # a browser
def test_the_graph_s_script_and_a_card_s_link_are_under_the_app_s_prefix(hub, monkeypatch):
    """A Tapas app is served under a path: the addresses the page's script loads from and links to have it in front."""
    run, ref = _visit(hub, upto="in-progress")
    seen_ = []
    prefix = ("window.NovaPrefix = { prefix: '/u/x', url: (u) => u.startsWith('/u/x') ? u : '/u/x' + u, strip: (u) => u,"
              " path: () => location.pathname, here: () => location.pathname, go: (u) => { location.href = u; } };")
    got = live(hub, App(hub, dev=True).record_href(ref), OPEN + """run(async () => {
      await open();
      out.src = document.querySelector('script[src*="nodegraph"]').getAttribute("src");
    });""", 1440, 900, who="amara", before=prefix, prefix="/u/x", seen=seen_)
    assert got["src"] == "/u/x" + assets.vendor_url("nodegraph.js")
    assert any(p.startswith("/u/x/static/vendor/nodegraph.js") for p in seen_)
    _unread_type(monkeypatch)
    got = live(hub, f"/runs/{run['id']}", SCRIPT + """run(async () => {
      await until(() => document.querySelector(".ng-host[data-drawn] a.ng-node"), "a card with a link");
      out.links = [...document.querySelectorAll(".ng-host a.ng-node")].map((a) => a.getAttribute("href"));
    });""", 1440, 900, who="amara", before=prefix, prefix="/u/x")
    assert got["links"] and all(h.startswith("/u/x/items/") for h in got["links"])


@pytest.mark.integration   # a browser
def test_a_graph_that_does_not_arrive_is_said_so_and_leaves_no_key_to_nothing(hub):
    _, ref = _visit(hub)
    got = live(hub, App(hub, dev=True).record_href(ref), OPEN + """run(async () => {
      link().click();
      await until(() => dialog() && /could not be loaded/.test(dialog().textContent), "the words");
      out.key = getComputedStyle(dialog().querySelector(".lc-legend")).display;
      out.moves = !!dialog().querySelector("details.lc-moves table");
    });""", 1440, 900, who="amara", without="/static/vendor/nodegraph.js")
    assert got == {"key": "none", "moves": True}


WALK = """
  // every stop of the keyboard, in the order of the document (no pointer: focus is the keyboard's)
  const stops = (root) => [...root.querySelectorAll("a[href], button, summary, [tabindex]")]
    .filter((n) => n.tabIndex >= 0 && !n.disabled && n.checkVisibility() && !n.closest("details:not([open]) > :not(summary)"));
  async function walk(root) {
    const got = [];
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab", bubbles: true }));
    for (const n of stops(root)) {
      n.focus();
      await wait(150);
      const r = n.getBoundingClientRect(), box = n.closest(".react-flow__viewport") ? n.closest(".ng") : null;
      const v = box ? box.getBoundingClientRect() : { left: 0, right: window.innerWidth, top: 0, bottom: window.innerHeight };
      got.push({ name: n.getAttribute("aria-label") || n.textContent.trim(), node: !!n.closest(".react-flow__viewport"),
        on: document.activeElement === n && r.left >= Math.max(0, v.left) - 1 && r.right <= Math.min(window.innerWidth, v.right) + 1
          && r.top >= Math.max(0, v.top) - 1 && r.bottom <= Math.min(window.innerHeight, v.bottom) + 1 });
    }
    return got;
  }
"""


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844)])
def test_a_keyboard_walk_of_the_map_has_every_stop_on_the_screen(hub, width, height):
    _, ref = _visit(hub)
    got = live(hub, App(hub, dev=True).record_href(ref), OPEN + WALK + """run(async () => {
      await open();
      out.walk = await walk(dialog());
      out.states = dialog().querySelectorAll(".ng-node").length;
    });""", width, height, who="amara")
    nodes = [s for s in got["walk"] if s["node"]]
    assert len(nodes) == got["states"] > 8 and nodes[0]["name"] == "Start: where a record begins"
    assert not [s for s in got["walk"] if not s["on"]], [s["name"] for s in got["walk"] if not s["on"]]


@pytest.mark.integration   # a browser
def test_the_map_s_own_page_draws_it_too_and_says_it_without_scripts(hub):
    _, ref = _visit(hub)
    path = App(hub, dev=True).record_href(ref) + "/workflow"
    got = live(hub, path, SCRIPT + """run(async () => {
      await until(() => document.querySelector("main .ng-host[data-drawn] .ng-node.current"), "the map");
      await wait(200);
      out.current = seen(document.querySelector(".ng-node.current"));
      out.table = document.querySelectorAll("main details.lc-moves table tr").length;
    });""", 1440, 1400, who="amara")
    assert got["current"]["inside"] and not got["current"]["covered"] and got["table"] > 10
    # as the server sends it, before any script: an empty box, unseen, and no key to it
    page = App(hub, dev=True).page_record_workflow({"me": M(hub, "amara"), "query": {}, "path": path, "headers": {}},
                                                   *ref.split("/", 1))
    shown = run_served_page(
        "<!doctype html><style>" + app_css() + "</style>" + str(page).split("<main", 1)[1].join(("<main", ""))
        + "<pre id=out></pre><script>const h = document.querySelector('.ng-host'); document.getElementById('out')"
        ".textContent = JSON.stringify({ box: h.getBoundingClientRect().height, style: getComputedStyle(h).borderTopWidth,"
        " key: getComputedStyle(document.querySelector('.lc-legend')).display });</script>", 1200, 800)
    assert shown == {"box": 0, "style": "0px", "key": "none"}


def _before(after: dict) -> dict:
    """``{step: every step that comes before it}`` of ``{step: [the steps before it]}``, by walking the chains."""
    out = {}
    for sid in after:
        todo, got = list(after[sid]), set()
        while todo:
            a = todo.pop()
            if a in after and a not in got:
                got.add(a)
                todo += after[a]
        out[sid] = got
    return out


def test_a_diagram_draws_only_the_wires_the_others_do_not_say(hub):
    """Every step still comes after what it came after, by a chain of wires; and no wire is one such a chain says."""
    app = App(hub, dev=False)
    flows = [w["workflow"] for w in hub.workflows()]
    assert len(flows) > 5
    drawn = written = 0
    for wf in flows:
        after = {s.id: list(s.after) for s in wf.steps}
        left = {s.id: [] for s in wf.steps}
        for w in app._flow_graph(wf)["edges"]:
            left[w["to"]].append(w["from"])
        before = _before(left)
        assert before == _before(after), wf.id
        for sid, names in left.items():
            assert set(names) <= set(after[sid]) and len(names) == len(set(names)), (wf.id, sid)
            for a in names:
                assert not any(a in before[b] for b in names if b != a), (wf.id, a, sid)
        drawn += sum(map(len, left.values()))
        written += sum(map(len, after.values()))
    assert 0 < drawn < written


def test_a_wire_from_no_step_is_not_drawn():
    from types import SimpleNamespace as Step
    from nova.web.server import step_wires
    steps = [Step(id="a", after=[]), Step(id="b", after=["a", "gone"]), Step(id="c", after=["a", "b", "b", "gone"])]
    assert step_wires(steps) == {"a": [], "b": ["a"], "c": ["b"]}


@pytest.mark.integration   # a browser
def test_no_installed_type_s_map_draws_one_box_on_another(hub):
    """In every state: the current box is taller, so each state of each type is a drawing of its own."""
    app = App(hub, dev=False)
    types = [rt for rt in hub.record_types().values() if rt.lifecycle and rt.lifecycle.get("states")]
    maps = [app.lifecycle_map(rt, st) for rt in types for st in rt.lifecycle["states"]]
    assert len(types) >= 10 and len(maps) > 40
    data = json.dumps(maps).replace("</", "<\\/")
    page = ("<!doctype html><meta charset=utf-8><style>" + app_css() + "</style><div id=host style='width:1000px'></div>"
            "<pre id=out></pre><script>window.requestAnimationFrame = (f) => setTimeout(() => f(performance.now()), 0);</script>"
            "<script>" + BUNDLE.read_text(encoding="utf-8") + "</script><script>"
            "const out = { over: [], drawn: 0 }, host = document.getElementById('host');"
            f"for (const [i, data] of {data}.entries()) {{"
            "  const g = window.NovaNodeGraph.create(host, data);"
            "  const boxes = [...host.querySelectorAll('.ng-node')].map((n) => n.getBoundingClientRect());"
            "  boxes.forEach((a, k) => boxes.slice(k + 1).forEach((b) => {"
            "    if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.5 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5) out.over.push([i, data.label]); }));"
            "  out.drawn += boxes.length === data.nodes.length ? 1 : 0; g.destroy(); }"
            "document.getElementById('out').textContent = JSON.stringify(out);</script>")
    got = run_served_page(page, 1200, 800)
    assert got == {"over": [], "drawn": len(maps)}


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width", [1000, 360])
def test_the_first_view_shows_the_current_box_however_far_along_it_is(width):
    """The component on its own: a long graph opens where its current box is, not at its start."""
    from test_nodegraph_in_browser import played
    got = played("""run(async () => {
      const g = chain(14);
      g.nodes[11].current = true; g.nodes[3].dim = true; g.edges[2].num = "1"; g.edges[2].text = "Went"; g.edges[2].label = "Went, step 1";
      g.nodes[12].href = "/x"; g.nodes[13].pick = null; g.nodes[13].href = null;
      make(g);
      out.current = inside(node("n11"));
      out.first = inside(node("n0"));
      const covered = [...host.querySelectorAll(".react-flow__minimap")].some((p) => {
        const a = p.getBoundingClientRect(), b = node("n11").getBoundingClientRect();
        return a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top; });
      out.covered = covered;
      out.kinds = ["n3", "n11", "n12", "n13"].map((id) => { const n = node(id).querySelector(".ng-node");
        return [n.tagName, n.getAttribute("role"), n.classList.contains("dim"), n.classList.contains("current"), getComputedStyle(n).borderTopStyle, getComputedStyle(n).borderTopWidth]; });
      const num = host.querySelector(".ng-label[data-wire=w2]");
      out.num = [num.querySelector(".ng-num").textContent, num.getAttribute("aria-label"), num.tagName];
      out.trail = host.querySelector("path.ng-edge[data-wire=w2]").classList.contains("trail");
    });""", width=width)
    assert got["current"] and not got["first"] and not got["covered"]
    dim, current, link, still = got["kinds"]
    assert dim[2] and dim[4] == "dashed" and current[3] and current[5] == "3px" and link[0] == "A"
    assert still[:2] == ["BUTTON", None] or still[:2] == ["DIV", "group"]
    assert got["num"][:2] == ["1", "Went, step 1"] and got["trail"]


@pytest.mark.integration   # a browser
def test_the_overview_never_lies_on_the_current_box():
    """A current box low in the first column would sit under the overview, bottom left: the view is moved up."""
    from test_nodegraph_in_browser import played
    got = played("""run(async () => {
      const boxes = Array.from({ length: 6 }, (_, i) => ({ id: "f" + i, kind: "do", w: 200, h: 90, title: ["From " + i], label: "From " + i }));
      boxes.push({ id: "to", kind: "do", w: 200, h: 90, title: ["To"], label: "To" });
      boxes[0].current = true;  // dagre puts the first lowest
      boxes.push({ id: "on", kind: "do", w: 200, h: 90, title: ["On"], label: "On" }, { id: "end", kind: "do", w: 200, h: 90, title: ["End"], label: "End" });
      const edges = boxes.slice(0, 6).map((b) => ({ id: "w" + b.id, from: b.id, to: "to" }));
      edges.push({ id: "w-on", from: "to", to: "on" }, { id: "w-end", from: "on", to: "end" });  // wide enough to reach the left edge
      make({ label: "A fan", nodes: boxes, edges });
      const a = host.querySelector(".react-flow__minimap").getBoundingClientRect(), b = node("f0").getBoundingClientRect();
      out.under = a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
      out.across = a.left < b.right && a.right > b.left;  // it is in the overview's part of the width
      out.seen = inside(node("f0"));
    });""")
    assert got == {"under": False, "across": True, "seen": True}
