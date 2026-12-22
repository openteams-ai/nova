"""The vendored node graph on its own (nova/web/vendor/nodegraph.js, built from scripts/nodegraph/entry.jsx), in headless
Chrome on hand-made data: it knows nothing of workflows, so these are what any page that draws one may rely on.

The same data gives the same drawing; a box that was dragged stays where it was put (in the browser, for the same boxes
only) until "Tidy up"; a drag is never a pick; a plain wheel and a finger's upward swipe are the page's, not the
graph's; nothing can be edited; every text is text.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

from pathlib import Path

from chrome_helper import NO_FRAMES_JS, after_load, app_css
from conftest import UNTIL_JS, run_served_page
from nova.web import assets

BUNDLE = Path(assets.__file__).parent / "vendor" / "nodegraph.js"

SCRIPT = UNTIL_JS + """
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
const host = document.getElementById("host");
const small = () => ({
  label: "A test graph", selected: null, storageKey: "test.graph.v1",
  nodes: [
    { id: "in", kind: "start", w: 96, h: 40, pill: true, title: "In", pick: "in", label: "In" },
    { id: "a", kind: "state", w: 236, h: 62, title: "First", pick: "a", label: "Box: First",
      rows: [{ h: 19, mark: { t: "T", k: "task" }, lines: [{ t: "A row" }], pick: "row" }] },
    { id: "b", kind: "do", w: 200, h: 50, title: ["Second"], lines: ["a quiet line"], pick: "b", label: "Box: Second" },
    { id: "c", kind: "state", w: 236, h: 62, title: "Third", rows: [], lines: ["Nothing here"], pick: "c", label: "Box: Third" }],
  edges: [
    { id: "w0", from: "in", to: "a" },
    { id: "w1", from: "a", to: "b", text: "Go on", pick: "go", label: "Go on" },
    { id: "w2", from: "b", to: "c" },
    { id: "w3", from: "c", to: "a", back: true, text: "Back again", pick: "back", label: "Back again" }] });
const chain = (n) => ({ label: "A long graph", storageKey: null,
  nodes: Array.from({ length: n }, (_, i) => ({ id: "n" + i, kind: "do", w: 200, h: 50, title: ["Box " + i], lines: [], pick: "n" + i, label: "Box " + i })),
  edges: Array.from({ length: n - 1 }, (_, i) => ({ id: "w" + i, from: "n" + i, to: "n" + (i + 1) })) });

const picked = [];
const make = (data) => window.NovaNodeGraph.create(host, Object.assign({ onPick: (k, how) => picked.push([k, !!(how && how.keyboard)]) }, data));
const node = (id) => host.querySelector(`.react-flow__node[data-id="${id}"]`);
const view = () => host.querySelector(".react-flow__viewport").style.transform;
const zoom = () => +/scale\\(([^)]+)\\)/.exec(view())[1];
const wires = () => Object.fromEntries([...host.querySelectorAll("path.ng-edge")].map((p) => [p.dataset.wire, p.getAttribute("d")]));
const places = () => Object.fromEntries([...host.querySelectorAll(".react-flow__node")].map((n) => [n.dataset.id, n.style.transform]));
const inside = (el) => { const r = el.getBoundingClientRect(), v = host.querySelector(".ng").getBoundingClientRect();
  return r.left >= v.left - 1 && r.right <= v.right + 1 && r.top >= v.top - 1 && r.bottom <= v.bottom + 1; };
const mouse = (target, type, x, y) => target.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y, button: 0, buttons: type === "mouseup" ? 0 : 1 }));
// a drag as a mouse makes it, and the click the browser sends when the button comes up over the same thing
async function drag(on, dx, dy) {
  const r = on.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
  mouse(on, "mousedown", x, y);
  for (let i = 1; i <= 4; i++) mouse(on, "mousemove", x + dx * i / 4, y + dy * i / 4);
  mouse(on, "mouseup", x + dx, y + dy);
  mouse(on, "click", x + dx, y + dy);
  await wait(100);
}
const run = (body) => (async () => {
  try { await body(); } catch (e) { out.error = String(e && e.stack || e) + " | done: " + Object.keys(out); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""


def played(script: str, *, width: int = 1000, before: str = "") -> dict:
    """``script`` run on a page that holds the graph's script and one empty box ``width`` wide."""
    page = ("<!doctype html><html><head><meta charset=utf-8><style>" + app_css() + "</style></head><body>"
            f"<div class=wf-view><div id=host style='width:{width}px'></div></div><pre id=out></pre>"
            "<script>const out = {}; window.onerror = (m, u, l) => { out.error = String(m) + ' @' + l;"
            " document.getElementById('out').textContent = JSON.stringify(out); };" + NO_FRAMES_JS + before + "</script>"
            "<script>" + BUNDLE.read_text(encoding="utf-8") + "</script>"
            "<script>" + after_load(SCRIPT + script) + "</script></body></html>")
    got = run_served_page(page, 1200, 800)
    assert got.get("error") is None, got.get("error")
    return got


def test_the_same_data_gives_the_same_drawing_and_all_of_a_small_one_is_seen():
    got = played("""run(async () => {
      let g = make(small());
      out.first = { places: places(), wires: wires(), view: view() };
      out.seen = [...host.querySelectorAll(".ng-node, .ng-label")].every(inside);
      out.zoom = zoom();
      out.height = host.querySelector(".ng").getBoundingClientRect().height;
      out.group = [host.querySelector(".ng").getAttribute("role"), host.querySelector(".ng").getAttribute("aria-label")];
      out.role = host.querySelector(".react-flow").getAttribute("role");
      out.credit = !!host.querySelector(".react-flow__attribution a[href*='reactflow.dev']");
      out.map = !!host.querySelector(".react-flow__minimap");
      out.styles = document.querySelectorAll("style[data-nodegraph]").length;
      g.destroy();
      out.emptied = host.childElementCount === 0;
      g = make(small());
      out.second = { places: places(), wires: wires(), view: view() };
      out.stylesAfter = document.querySelectorAll("style[data-nodegraph]").length;
    });""")
    assert got["first"] == got["second"] and len(got["first"]["places"]) == 4 and len(got["first"]["wires"]) == 4
    assert got["seen"] and 0.6 <= got["zoom"] <= 1 and got["height"] < 640  # a small graph makes a smaller box
    assert got["group"] == ["group", "A test graph"] and got["role"] is None and got["credit"] and got["map"]
    assert got["styles"] == got["stylesAfter"] == 1 and got["emptied"]


def test_a_long_graph_opens_at_its_start_readable_and_a_narrow_box_has_no_minimap():
    script = """run(async () => {
      make(chain(14));
      const v = host.querySelector(".ng").getBoundingClientRect(), r = node("n0").getBoundingClientRect();
      out.zoom = zoom(); out.left = r.left - v.left; out.first = inside(node("n0")); out.last = inside(node("n13"));
      out.middle = Math.abs((r.top + r.bottom) / 2 - (v.top + v.bottom) / 2); out.height = v.height;
      out.map = !!host.querySelector(".react-flow__minimap");
      host.querySelector(".ng-fit").click(); await wait(200);
      out.fit = [...host.querySelectorAll(".ng-node")].every(inside);
    });"""
    got = played(script)
    assert got["zoom"] == 0.8 and 10 <= got["left"] <= 30 and got["first"] and not got["last"]
    assert got["middle"] < 40 and got["height"] <= 640 and got["map"] and got["fit"]
    assert not played(script, width=360)["map"]


def test_a_long_and_tall_graph_takes_a_lower_box_on_a_phone():
    """At a phone's width only the start is seen: a box as tall as a desk's would be mostly empty."""
    script = """run(async () => {
      const g = chain(8);
      for (let i = 0; i < 12; i++) {
        g.nodes.push({ id: "end" + i, kind: "do", w: 200, h: 50, title: ["End " + i], lines: [], pick: "end" + i, label: "End " + i });
        g.edges.push({ id: "e" + i, from: "n7", to: "end" + i });
      }
      make(g);
      out.height = host.querySelector(".ng").getBoundingClientRect().height; out.first = inside(node("n0"));
    });"""
    desk, phone = played(script), played(script, width=360)
    assert desk["height"] > 600 and desk["first"]
    assert 320 <= phone["height"] <= 440 and phone["first"]


def test_a_dragged_box_is_not_a_pick_and_stays_put_for_the_same_boxes_until_tidy_up():
    got = played("""run(async () => {
      let g = make(small());
      out.laid = { places: places(), wires: wires() };
      await drag(node("b").querySelector("[data-pick]"), 30, 120);
      out.dragged = { places: places(), wires: wires(), picked: picked.slice(), stored: Object.keys(localStorage) };
      node("b").querySelector("[data-pick]").click();
      out.clicked = picked.slice();
      g.destroy(); g = make(small());
      out.again = places();
      g.destroy();
      const other = small(); other.nodes.push({ id: "d", kind: "do", w: 200, h: 50, title: ["New"], lines: [] });
      g = make(other);
      out.other = places();
      g.destroy(); g = make(small());
      host.querySelector(".ng-tidy").click(); await wait(100);
      out.tidied = { places: places(), wires: wires(), stored: Object.keys(localStorage) };
      g.destroy(); g = make(small());
      out.after = places();
    });""")
    laid, moved = got["laid"], got["dragged"]
    assert moved["places"]["b"] != laid["places"]["b"] and moved["places"]["a"] == laid["places"]["a"]
    assert moved["wires"]["w1"] != laid["wires"]["w1"] and moved["wires"]["w2"] != laid["wires"]["w2"]  # its wires follow
    assert moved["wires"]["w0"] == laid["wires"]["w0"]                                                 # the others stay
    assert moved["picked"] == [] and moved["stored"] == ["test.graph.v1"]
    assert got["clicked"] == [["b", False]]
    assert got["again"] == moved["places"]
    assert got["other"]["b"] != moved["places"]["b"]  # other boxes: what was kept is not for them
    assert got["tidied"]["places"] == laid["places"] == got["after"] and got["tidied"]["wires"] == laid["wires"]
    assert got["tidied"]["stored"] == []


def test_a_browser_that_keeps_nothing_still_draws_and_drags():
    got = played("""run(async () => {
      make(small());
      const was = places();
      await drag(node("b").querySelector("[data-pick]"), 30, 120);
      out.moved = places().b !== was.b;
    });""", before="Object.defineProperty(window, 'localStorage', { get() { throw new Error('no storage here'); } });")
    assert got["moved"]


def test_a_plain_wheel_is_the_page_s_and_with_ctrl_it_zooms_and_a_drag_of_the_background_pans():
    got = played("""run(async () => {
      make(small());
      const pane = host.querySelector(".react-flow__pane"), r = pane.getBoundingClientRect();
      const wheel = (ctrl) => { const e = new WheelEvent("wheel", { bubbles: true, cancelable: true, view: window, deltaY: -120,
        ctrlKey: ctrl, clientX: r.left + 40, clientY: r.top + 40 }); pane.dispatchEvent(e); return e.defaultPrevented; };
      const was = view();
      out.plain = [wheel(false)]; await wait(300); out.plain.push(view() === was);
      out.ctrl = [wheel(true)]; await wait(300); out.ctrl.push(view() !== was);
      const before = view(), at = places();
      mouse(pane, "mousedown", r.left + 40, r.top + 200);
      mouse(window, "mousemove", r.left + 100, r.top + 230);
      mouse(window, "mouseup", r.left + 100, r.top + 230);
      await wait(300);
      out.panned = view() !== before && JSON.stringify(places()) === JSON.stringify(at);
    });""")
    assert got["plain"] == [False, True] and got["ctrl"] == [True, True] and got["panned"]


def test_one_finger_up_and_down_is_left_to_the_page_and_across_it_reaches_the_graph():
    got = played("""run(async () => {
      make(small());
      const pane = host.querySelector(".react-flow__pane"), seen = [];
      pane.addEventListener("touchmove", () => seen.push(out.way));
      const touch = (type, x, y) => { const t = new Touch({ identifier: 1, target: pane, clientX: x, clientY: y });
        pane.dispatchEvent(new TouchEvent(type, { bubbles: true, cancelable: true, touches: type === "touchend" ? [] : [t], changedTouches: [t] })); };
      for (const [way, dx, dy] of [["up", 3, -40], ["across", -40, 3]]) {
        out.way = way; touch("touchstart", 200, 200); touch("touchmove", 200 + dx, 200 + dy); touch("touchend", 200 + dx, 200 + dy);
      }
      out.seen = seen;
      out.action = getComputedStyle(pane).touchAction;
      const was = places();
      await drag(node("b").querySelector("[data-pick]"), 30, 120);
      out.still = places().b === was.b;
    });""", before="const real = window.matchMedia.bind(window);"
                   "window.matchMedia = (q) => q === '(pointer: coarse)' ? { matches: true } : real(q);")
    assert got["seen"] == ["across"] and got["action"] == "pan-y"
    assert got["still"]  # a finger does not drag boxes about


def test_the_keyboard_picks_and_brings_what_it_reaches_into_sight():
    got = played("""run(async () => {
      let g = make(small());
      out.order = [...host.querySelectorAll("[data-pick]")].map((n) => n.dataset.pick);
      const b = node("b").querySelector("[data-pick]"), key = (k) => b.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true }));
      out.stops = [...host.querySelectorAll("[data-pick], .react-flow__node[tabindex], .react-flow__edge[tabindex]")].map((n) => n.tagName);
      key("Enter"); key(" ");
      out.picked = picked.slice();
      out.pressed = [b.getAttribute("aria-pressed")];
      g.update({ selected: "b" });
      out.pressed.push(node("b").querySelector("[data-pick]").getAttribute("aria-pressed"));
      out.focused = [g.focus("go"), document.activeElement.textContent, g.focus("nothing")];
      g.destroy();
      g = make(chain(14));
      const far = node("n13").querySelector("[data-pick]");
      out.before = inside(far);
      far.focus(); await wait(200);
      out.after = inside(far);
      out.scrolled = [host.querySelector(".ng").scrollLeft, host.querySelector(".react-flow").scrollLeft];
    });""")
    assert got["stops"] and set(got["stops"]) == {"BUTTON"}
    assert got["order"] == ["in", "a", "b", "c", "go", "back"]  # the boxes left to right, then the names on the wires
    assert got["picked"] == [["b", True], ["b", True]] and got["pressed"] == ["false", "true"]
    assert got["focused"] == [True, "Go on", False]
    assert not got["before"] and got["after"] and got["scrolled"] == [0, 0]


def test_every_text_is_text_and_nothing_can_be_edited():
    got = played("""run(async () => {
      const data = small();
      data.nodes[1].title = "<i id=no-title>x</i>";
      data.nodes[1].rows[0].lines = [{ t: "<i id=no-row>y</i>" }];
      data.edges[1].text = "<i id=no-wire>z</i>";
      make(data);
      out.made = document.querySelectorAll("#no-title, #no-row, #no-wire").length;
      out.said = host.textContent;
      const count = () => [host.querySelectorAll(".react-flow__node").length, host.querySelectorAll("path.ng-edge").length];
      out.counts = [count()];
      const b = node("b").querySelector("[data-pick]");
      b.click(); b.focus();
      for (const k of ["Backspace", "Delete"]) b.dispatchEvent(new KeyboardEvent("keydown", { key: k, code: k, bubbles: true }));
      await wait(200);
      const from = node("c").querySelector(".ng-port.out"), to = node("b").querySelector(".ng-port.in"), r = to.getBoundingClientRect();
      mouse(from, "mousedown", 0, 0);
      mouse(document, "mousemove", r.left + 4, r.top + 4);
      mouse(to, "mouseup", r.left + 4, r.top + 4);
      await wait(200);
      out.counts.push(count());
      out.connectable = host.querySelectorAll(".react-flow__handle.connectable, .react-flow__connectionline").length;
    });""")
    assert got["made"] == 0
    for text in ("<i id=no-title>x</i>", "<i id=no-row>y</i>", "<i id=no-wire>z</i>"):
        assert text in got["said"]
    assert got["counts"][0] == got["counts"][1] == [4, 4] and got["connectable"] == 0
