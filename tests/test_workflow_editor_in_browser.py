"""The workflow editor drawn and edited in the node graph (``editor`` in nova/web/assets.py, ``onConnect`` and
``onDelete`` of nova/web/vendor/nodegraph.js), in headless Chrome against the running app, driven by the browser's own
mouse, keyboard and touch events (``chrome_drive``): drag a way out from a stage's port, add from the popup, Delete,
undo and redo, all of it by keyboard alone, at a desk and at a phone's width. The server's check and propose are the
real ones.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import base64
import contextlib
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

import station
from chrome_helper import chrome_tab
from nova import remarks
from nova.web.server import App, make_handler
from test_flow_details import firm  # noqa: F401 - the fixture: the trail outfitter, whose trip workflow has automations
from three_states import three_states  # noqa: F401 - the fixture: a new workflow with states to work on

pytestmark = pytest.mark.integration   # a browser

_KEYS = {"Enter": (13, "Enter", "\r"), "Tab": (9, "Tab", ""), "Escape": (27, "Escape", ""), "Delete": (46, "Delete", ""),
         "Backspace": (8, "Backspace", ""), "ArrowDown": (40, "ArrowDown", ""), "ArrowUp": (38, "ArrowUp", ""),
         " ": (32, "Space", " "), "a": (65, "KeyA", "a"), "z": (90, "KeyZ", "z")}
ALT, CTRL, META, SHIFT = 1, 2, 4, 8


class Driven:
    """A tab of ``chrome_tab`` driven as a person drives it: the mouse, the keyboard and a finger are the browser's own
    events (hit-tested, trusted, with their default actions)."""

    def __init__(self, chrome, tab: str):
        self.chrome, self.tab = chrome, tab

    def call(self, method: str, **params) -> dict:
        return self.chrome.call(method, params, self.tab)

    def run(self, expression: str, leaving: bool = False):
        """The value of ``expression`` in the page (a promise is waited for). ``leaving``: the page may be left meanwhile, and then the
        next one is asked."""
        for more in range(5 if leaving else 0, -1, -1):
            got = self.chrome.call("Runtime.evaluate", {"expression": expression, "awaitPromise": True, "returnByValue": True,
                                                        "userGesture": True}, self.tab, leaving=more > 0)
            if "left" not in got:
                break
        if "exceptionDetails" in got:
            thrown = got["exceptionDetails"].get("exception", {}).get("description") or got["exceptionDetails"]
            pytest.fail(f"the page's script failed on {expression!r}: {thrown}", pytrace=False)
        return got["result"].get("value")

    def until(self, expression: str):
        """Waits until ``expression`` holds in the page."""
        self.run("new Promise((go, no) => { let n = 0; const look = () => { let v; try { v = (" + expression + "); } catch (e) "
                 "{ v = false; } if (v) go(true); else if (++n > 750) no(new Error('timed out waiting for ' + "
                 + json.dumps(expression) + ")); else setTimeout(look, 20); }; look(); })", leaving=True)

    def at(self, selector: str, dx: float = 0.5, dy: float = 0.5) -> tuple[float, float]:
        """A point of the element ``selector`` (its middle, unless said), after it is brought into sight: clear of the bar
        that sticks at the foot of the page. A person points at what is drawn: what the page has put off to its next frame (its
        tables laid out for a phone, say) is done first, or it would move from under the finger."""
        self.until(f"document.querySelector({json.dumps(selector)})")
        self.settle()
        x, y = self.run(f"(() => {{ const n = document.querySelector({json.dumps(selector)}), point = () => {{ const r = "
                        f"n.getBoundingClientRect(); return [r.left + r.width * {dx}, r.top + r.height * {dy}]; }}; "
                        "n.scrollIntoView({block: 'nearest'}); const over = document.elementFromPoint(...point()); "
                        "if (over && over.closest('.ed-bar') && !n.closest('.ed-bar')) n.scrollIntoView({block: 'center'}); "
                        "return point(); })()")
        return x, y

    def mouse(self, kind: str, x: float, y: float, held: bool = False) -> None:
        self.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left" if held or kind != "mouseMoved" else "none",
                  buttons=1 if held or kind == "mousePressed" else 0, clickCount=0 if kind == "mouseMoved" else 1)

    def settle(self) -> None:
        """Draws a frame. Headless Chrome draws none of its own, and input can wait for one (as a dialog's close event
        does), so what follows would run before the page had what was just done."""
        self.chrome.draw(self.tab)

    def click(self, selector: str | tuple) -> None:
        x, y = self.at(selector) if isinstance(selector, str) else selector
        self.mouse("mouseMoved", x, y)
        self.mouse("mousePressed", x, y)
        self.mouse("mouseReleased", x, y)
        self.settle()

    def drag(self, start: tuple, end: tuple, *, release: bool = True) -> None:
        self.mouse("mouseMoved", *start)
        self.mouse("mousePressed", *start)
        for i in range(1, 9):
            self.mouse("mouseMoved", start[0] + (end[0] - start[0]) * i / 8, start[1] + (end[1] - start[1]) * i / 8, held=True)
        if release:
            self.release(end)

    def release(self, at: tuple) -> None:
        self.mouse("mouseReleased", *at)
        self.settle()
        self.run("new Promise((go) => setTimeout(go, 50))")  # the drag's own guard against the click that ends it is let go

    def swipe(self, *path: tuple) -> None:
        """One finger down at the first point of ``path``, along through the others, and up."""
        def touch(kind, x=None, y=None):
            self.call("Input.dispatchTouchEvent", type=kind, touchPoints=[] if x is None else [{"x": x, "y": y}])
        touch("touchStart", *path[0])
        for start, end in zip(path, path[1:]):
            for i in range(1, 9):
                touch("touchMove", start[0] + (end[0] - start[0]) * i / 8, start[1] + (end[1] - start[1]) * i / 8)
        touch("touchEnd")
        self.settle()

    def key(self, key: str, modifiers: int = 0) -> None:
        code_no, code, text = _KEYS[key]
        if modifiers & (CTRL | META):
            text = ""
        sent = {"key": key, "code": code, "windowsVirtualKeyCode": code_no, "modifiers": modifiers}
        command = {"a": "selectAll", "z": "redo" if modifiers & SHIFT else "undo"}.get(key) if modifiers & (CTRL | META) else None
        commands = {"commands": [command]} if command else {}
        self.call("Input.dispatchKeyEvent", type="keyDown" if text else "rawKeyDown", text=text, unmodifiedText=text,
                  **sent, **commands)
        self.call("Input.dispatchKeyEvent", type="keyUp", **sent)
        self.settle()

    def type(self, text: str) -> None:
        """``text`` typed into the box with the focus. It may be answered before the page has it, so the box is waited for."""
        had = self.run("document.activeElement.value")
        self.call("Input.insertText", text=text)
        self.until(f"document.activeElement.value !== {json.dumps(had)} && document.activeElement.value.includes({json.dumps(text)})")

    def screenshot(self, path: str) -> None:
        with open(path, "wb") as f:
            f.write(base64.b64decode(self.call("Page.captureScreenshot", format="png")["data"]))


MODEL = """(() => { const f = document.querySelector('#wf-propose');  // what a proposal would send, without sending it
  f.addEventListener('submit', (e) => e.preventDefault(), { capture: true, once: true });
  f.dispatchEvent(new Event('submit', { cancelable: true }));
  return f.querySelector('[name=model]').value; })()"""
STATUS = "document.querySelector('#wf-status').textContent"
FOCUS = "document.activeElement"
READY = "document.querySelector('#wf-status .loz.success')"


def node(node_id):
    return f'.react-flow__node[data-id="{node_id}"]'


def out_port(node_id):
    return node(node_id) + " .ng-port.out"


def card(node_id):
    return node(node_id) + " .ng-head"


def pick(key):
    return f'#wf-canvas [data-pick="{key}"]'


@contextlib.contextmanager
def editing(hub, path="/workflows/new", who="jo", window=(1440, 900), touch=False, dark=False):
    """The editor open in a tab of its own, from a running app: the live check and the proposal are answered."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{httpd.server_port}{path}"
        with chrome_tab(url, cookie=("nova_as", who), window=window, timeout=90) as (chrome, tab, _):
            page = Driven(chrome, tab)
            page.call("Runtime.enable")
            if touch or dark:  # a phone's pointer, or the dark theme: said before the page is loaded again
                if touch:
                    page.call("Emulation.setDeviceMetricsOverride", width=window[0], height=window[1], deviceScaleFactor=1, mobile=True)
                    page.call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=2)
                if dark:
                    page.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark"}])
                chrome.events.clear()
                page.call("Page.reload")
                chrome.event("Page.loadEventFired")
            page.until("document.querySelector('#wf-canvas .ng-node')")
            page.until("document.querySelector('#wf-status .loz')")
            page.run("document.fonts.ready.then(() => 1)")  # the graph is drawn again when its font comes late
            page.settle()
            yield page
            thrown = [e for e in chrome.events if e.get("method") == "Runtime.exceptionThrown"]
            assert not thrown, f"the page threw: {thrown[0]['params']['exceptionDetails']}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def model(page):
    return json.loads(page.run(MODEL))


def ways(page):
    return [(e["id"], e["label"], e["from"], e.get("to")) for e in model(page)["edge"]]


def fit(page):
    """The whole graph in sight, so both ends of a drag are on the screen."""
    page.click("#wf-canvas .ng-fit")
    page.until("[...document.querySelectorAll('#wf-canvas .ng-node')].every((n) => { const r = n.getBoundingClientRect(),"
               " v = document.querySelector('#wf-canvas .ng').getBoundingClientRect(); return r.left >= v.left && r.right <= v.right; })")


def draw(page, source, target, **how):
    """A wire drawn from the port of ``source`` onto ``target``, the graph first brought to the top so both ends hold still."""
    page.run("document.querySelector('#wf-canvas').scrollIntoView()")
    page.drag(page.at(out_port(source)), page.at(target), **how)


def seen(page, selector):
    return page.run(f"(() => {{ const r = document.querySelector({json.dumps(selector)}).getBoundingClientRect(),"
                    " v = document.querySelector('#wf-canvas .ng').getBoundingClientRect();"
                    " return r.left >= v.left - 1 && r.right <= v.right + 1 && r.top >= v.top - 1 && r.bottom <= v.bottom + 1; })()")


def view(page):
    return page.run("document.querySelector('#wf-canvas .react-flow__viewport').style.transform")


def spot(page, node_id):
    return page.run(f"(() => {{ const r = document.querySelector({json.dumps(node(node_id))}).getBoundingClientRect();"
                    " return [Math.round(r.left), Math.round(r.top)]; })()")


def tab_to(page, selector, back=False):
    """Tab (or Shift+Tab) until the focus is on ``selector``: the keyboard alone gets there."""
    for _ in range(150):
        if page.run(f"!!{FOCUS} && {FOCUS}.matches({json.dumps(selector)})"):
            return
        page.key("Tab", SHIFT if back else 0)
    pytest.fail(f"Tab never reached {selector}")


OPENED = "!!document.querySelector('dialog.sp[open]')"
NAMED = "document.querySelector('dialog.sp').getAttribute('aria-label')"
NAME = "dialog.sp input.sp-name"


def done(page):
    """The popup closed by its own button: back from each level, then Done."""
    for _ in range(4):
        if page.run(OPENED):
            page.click("dialog.sp [data-primary]")
    page.until(f"!{OPENED}")


def go(page, selector):
    """A click in the diagram or beside it, the popup closed with Done first."""
    done(page)
    page.click(selector)


def said(page, words):
    """A selector for the popup's button that says ``words``."""
    page.run("(() => { document.querySelectorAll('[data-press]').forEach((n) => n.removeAttribute('data-press'));"
             f" [...document.querySelectorAll('dialog.sp button')].find((b) => b.textContent === {json.dumps(words)}).dataset.press = '1'; }})()")
    return "dialog.sp [data-press]"


def add_state(page, name):
    go(page, "[data-add-state]")
    page.until(f"{FOCUS}.matches('{NAME}')")
    page.type(name)


def confirm(page):
    """The confirmation's own button, by keyboard (it opens on Cancel)."""
    page.until("document.querySelector('dialog[open]')")
    for _ in range(4):
        if page.run(f"{FOCUS}.textContent") == "Remove":
            break
        page.key("Tab")
    page.key("Enter")
    page.until("!document.querySelector('dialog[open]')")


def test_a_new_workflow_is_a_small_graph_drawn_by_the_node_graph_and_a_click_opens_each_form(hub):
    with editing(hub) as page:
        page.until(READY)
        assert page.run("!document.querySelector('svg.wf-graph') && !!document.querySelector('#wf-canvas .react-flow')")
        assert page.run("[...document.querySelectorAll('.react-flow__node-card')].map((n) => n.dataset.id)") == [
            "@start", "s:doing", "s:approving", "s:closed"]
        assert seen(page, node("@start")) and seen(page, node("s:doing"))
        assert page.run("document.querySelector('[data-undo]').disabled && document.querySelector('[data-redo]').disabled")
        page.click(card("s:doing"))
        assert page.run(NAMED).startswith("State")
        assert page.run(f"document.querySelector({json.dumps(pick('state:doing'))}).getAttribute('aria-pressed')") == "true"
        go(page, pick("work:doing:do-it"))
        assert page.run(NAMED).startswith("Work")
        go(page, pick("edge:done"))
        assert page.run(NAMED).startswith("Way out")
        page.click((5, 450))                                                            # beside the popup
        page.until(f"!{OPENED}")
        page.click("[data-settings]")
        assert page.run(NAMED) == "Workflow settings"


@pytest.mark.parametrize("window", [(1440, 900), (1280, 800)])
def test_a_new_workflow_is_seen_whole_at_once_at_a_size_that_reads(hub, window):
    with editing(hub, window=window) as page:
        assert all(seen(page, node(n)) for n in ("@start", "s:doing", "s:approving", "s:closed"))
        assert float(view(page).split("scale(")[1].rstrip(")")) >= 0.75


# where each way back to a state climbs to it: the x of the wire, in the drawing's own measure, just below its port
CLIMBS = """[...document.querySelectorAll('#wf-canvas path.ng-edge[data-to="s:form-missing"]')].map((p) => {
  const end = p.getPointAtLength(p.getTotalLength());
  for (let at = p.getTotalLength(); at > 0; at -= 2) { const q = p.getPointAtLength(at); if (q.y > end.y + 60) return q.x; }
  return null; }).filter((x) => x !== null).sort((a, b) => a - b)"""


def test_the_ways_back_of_a_large_workflow_stay_apart_where_they_climb_to_one_stage(monkeypatch):
    with editing(station.org(monkeypatch), "/workflows/station-permit/edit", who="sophie") as page:
        climbs = page.run(CLIMBS)
        assert len(climbs) >= 3
        assert min(b - a for a, b in zip(climbs, climbs[1:])) >= 6, climbs


def test_a_way_out_is_drawn_from_a_stage_s_port_onto_a_stage_and_nowhere_else(hub):
    with editing(hub) as page:
        fit(page)
        before = ways(page)
        # the ports of stages take wires; the start's does not
        assert page.run(f"document.querySelector({json.dumps(out_port('s:doing'))}).classList.contains('connectable')")
        assert not page.run(f"document.querySelector({json.dumps(out_port('@start'))}).classList.contains('connectable')")
        # easy to hit: the port answers well outside its 11 px dot (14 px of the drawing from its middle)
        x, y = page.at(out_port("s:doing"))
        zoom = float(view(page).split("scale(")[1].rstrip(")"))
        assert page.run(f"document.elementFromPoint({x + 14 * zoom}, {y}).matches('.ng-port.out')")
        # let go on the drawing, or on where a record enters: nothing
        page.drag(page.at(out_port("s:doing")), page.at("#wf-canvas .react-flow__pane", 0.5, 0.2))
        page.drag(page.at(out_port("s:doing")), page.at(node("@start")))
        page.click(out_port("s:doing"))                                              # a press is not a wire
        assert ways(page) == before and page.run("document.querySelector('[data-undo]').disabled")
        # the line follows the pointer while it is drawn
        page.drag(page.at(out_port("s:doing")), page.at(card("s:closed")), release=False)
        assert page.run("!!document.querySelector('#wf-canvas .react-flow__connection-path')")
        page.release(page.at(card("s:closed")))
        page.until(f"{FOCUS}.matches('{NAME}')")
        assert ways(page) == before[:1] + [("way-1", "To Closed", "doing", "closed")] + before[1:]
        assert page.run(f"{FOCUS}.value") == "To Closed"                             # its form is open
        assert 'Added a way out from "Being done" to "Closed"' in page.run(STATUS)
        # onto itself
        done(page)
        fit(page)
        page.drag(page.at(out_port("s:approving")), page.at(node("s:approving") + " .ng-body", 0.5, 0.8))
        page.until(f"document.querySelector('{NAME}') && document.querySelector('{NAME}').value === 'Again'")
        assert ("way-2", "Again", "approving", "approving") in ways(page)


def test_an_automation_s_ports_take_no_wire(firm):  # noqa: F811
    with editing(firm, "/workflows/flows-trip/edit", "lee") as page:
        fit(page)
        auto = page.run("document.querySelector('.react-flow__node-card[data-id^=\"a:\"]').dataset.id")
        assert page.run(f"![...document.querySelectorAll({json.dumps(node(auto) + ' .ng-port')})].some((p) => p.classList.contains('connectable'))")
        before = model(page)
        stage = page.run("document.querySelector('.react-flow__node-card[data-id^=\"s:\"]').dataset.id")
        page.drag(page.at(out_port(stage)), page.at(card(auto)))
        assert model(page) == before


def test_add_offers_what_fits_and_the_new_card_is_in_view_without_the_graph_jumping(hub):
    offered = "[...document.querySelectorAll('dialog.sp .sp-adds button:not([disabled])')].map((b) => b.textContent)"
    with editing(hub) as page:
        page.click(card("s:closed"))
        assert page.run(offered) == ["Wait", "Add a pull back"]
        go(page, card("s:doing"))
        assert page.run(offered) == ["Task", "Decision", "Add a way out"]
        done(page)
        here, zoom = spot(page, "s:doing"), view(page).split("scale(")[1]
        page.click(card("s:doing"))
        page.click(said(page, "Task"))
        page.until(f"{FOCUS}.matches('{NAME}')")
        assert page.run(NAMED).startswith("Work")
        done(page)
        assert page.run(f"!!document.querySelector({json.dumps(pick('work:doing:work-1'))})")
        assert spot(page, "s:doing") == here and view(page).split("scale(")[1] == zoom
        add_state(page, "Parked")                                                      # a stage, after the one looked at
        done(page)
        page.until(f"document.querySelector({json.dumps(node('s:parked'))})")
        page.until("document.querySelector('#wf-canvas .ng-node.sel')")
        assert seen(page, node("s:parked")) and view(page).split("scale(")[1] == zoom
        go(page, pick("edge:done"))
        assert page.run(offered) == ["Add an automation"]
        page.click(said(page, "Add an automation"))
        done(page)
        page.until("document.querySelector('.react-flow__node-card[data-id=\"a:done:auto-1\"]')")
        assert seen(page, node("a:done:auto-1"))
        assert [a["id"] for e in model(page)["edge"] for a in e.get("do", [])] == ["auto-1"]
        fit(page)
        page.click(pick("start"))
        assert page.run(offered) == ["Add an automation"]


def test_a_stage_says_that_the_work_is_finished_there_by_a_tick_and_a_new_one_with_no_way_out_asks_for_it(hub):
    tick = "dialog.sp [data-k=terminal] input"
    ticked = f"document.querySelector({json.dumps(tick)}).checked"
    with editing(hub) as page:
        page.until(READY)
        assert "The work on a record is finished in: Closed." in page.run(STATUS)
        assert "finished" in page.run(f"document.querySelector({json.dumps(node('s:closed'))}).textContent")
        page.click(card("s:closed"))
        assert page.run(ticked)
        add_state(page, "Parked")                                                       # a stage nothing leads out of
        assert not page.run(ticked)
        done(page)
        problem = "[...document.querySelectorAll('#wf-status .ed-problems button')].find((b) => b.textContent.includes('say that the work is finished there'))"
        page.until(f"!!{problem}")
        page.run(f"{problem}.click()")                                                  # the problem leads to the tick
        page.until(f"{FOCUS}.matches({json.dumps(tick)})")
        page.key(" ")
        page.until(f"!{problem}")
        done(page)
        assert [s.get("terminal") for s in model(page)["state"]] == [None, None, True, True]
        page.until(f"document.querySelector({json.dumps(node('s:parked'))}).textContent.includes('finished')")   # once its problem is off the box
        page.click(card("s:parked"))
        page.click(tick)                                                                # and taken out again, the text says nothing
        assert not page.run(ticked)
        done(page)
        page.until(f"!!{problem}")


def test_a_way_to_pull_a_record_back_is_offered_on_a_stage_the_work_is_finished_in(hub):
    button = "[...document.querySelectorAll('dialog.sp button')].find((b) => b.textContent === {})"
    with editing(hub) as page:
        page.until(READY)
        before = ways(page)
        page.click(card("s:closed"))
        assert not page.run(f"!!{button.format(json.dumps('Add a way out'))}")             # a way out of it is a pull back
        page.click(said(page, "Add a pull back"))
        page.until(f"{NAMED}.startsWith('Pull back')")
        new = [w for w in ways(page) if w not in before]
        assert len(new) == 1 and new[0][1:3] == ("Pull back", "closed")
        to = new[0][3]
        assert not next(s for s in model(page)["state"] if s["id"] == to).get("terminal")
        assert "They say why" in page.run("document.querySelector('dialog.sp').textContent")
        assert not page.run("!!document.querySelector('dialog.sp [data-k=when]')") and not page.run(f"!!{button.format(json.dumps('Add an automation'))}")
        done(page)
        page.until(READY)                                                                  # and the server takes it as it is


def test_delete_removes_the_card_the_focus_is_on_after_asking_and_never_while_typing(hub):
    asked = "!!document.querySelector('dialog[open]:not(.sp)')"
    with editing(hub) as page:
        start = model(page)
        page.click(pick("edge:rejected"))
        page.click("dialog.sp textarea")                                                 # nor in a box of several lines
        page.key("Delete")
        page.key("Backspace")
        assert not page.run(asked) and len(ways(page)) == 3
        go(page, card("s:doing"))
        page.click(NAME)                                                                 # Delete and Backspace in a text box
        page.key("a", CTRL)
        page.key("Backspace")
        page.key("Delete")
        assert not page.run(asked) and len(model(page)["state"]) == 3
        page.key("z", CTRL)                                                              # the box's own undo
        page.until(f"document.querySelector('{NAME}').value === 'Being done'")
        done(page)
        assert model(page) == start
        page.run(f"document.querySelector({json.dumps(pick('start'))}).focus()")
        page.key("Delete")
        assert not page.run(asked)
        page.run(f"document.querySelector({json.dumps(pick('edge:rejected'))}).focus()")  # focused, not yet selected
        page.key("Backspace")
        confirm(page)
        assert [w[0] for w in ways(page)] == ["done", "approved"]
        assert page.run(f"{FOCUS}.dataset.pick") == "state:approving"
        assert 'Removed the way out "Send it back"' in page.run(STATUS)
        page.run(f"document.querySelector({json.dumps(pick('work:doing:do-it'))}).focus()")
        page.key("Delete")
        confirm(page)
        assert model(page)["state"][0].get("work", []) == []
        assert page.run(f"{FOCUS}.dataset.pick") == "state:doing"
        page.key("Enter")                                                                # open: removed from the popup too
        page.until(OPENED)
        page.click("dialog.sp .sp-remove")
        page.until(f"!{OPENED}")
        assert [s["id"] for s in model(page)["state"]] == ["approving", "closed"]


def test_undo_and_redo_take_each_kind_of_change_back_to_the_very_model_it_started_with(hub):
    disabled = "[document.querySelector('[data-undo]').disabled, document.querySelector('[data-redo]').disabled]"
    with editing(hub) as page:
        fit(page)
        start = page.run(MODEL)
        steps = [start]

        def did():
            done(page)
            now = page.run(MODEL)
            assert now != steps[-1], "nothing changed"
            steps.append(now)

        page.click(card("s:doing"))                                                      # a popup's typing is one step
        page.click(NAME)
        page.key("a", CTRL)
        page.type("Under")
        page.type(" way")
        did()
        page.click(card("s:doing"))                                                      # one of a few
        page.click("dialog.sp [data-key='tone:waiting'] + span")
        did()
        page.click(card("s:doing"))                                                      # a switch
        page.click("dialog.sp [data-k=locked] input")
        did()
        draw(page, "s:doing", card("s:closed"))                                           # a drag
        page.until(f"{FOCUS}.matches('{NAME}')")
        did()
        add_state(page, "Parked")                                                        # an add
        did()
        page.click(card("s:parked"))                                                     # a rename
        page.click("dialog.sp details.sp-more summary")
        page.click("dialog.sp [data-k=id] input")
        page.key("a", CTRL)
        page.type("held")
        page.key("Tab")
        did()
        page.run(f"document.querySelector({json.dumps(pick('state:approving'))}).focus()")
        page.key("Delete")                                                                # a removal
        confirm(page)
        now = page.run(MODEL)
        assert now != steps[-1]
        steps.append(now)
        assert page.run(disabled) == [False, True]
        for n, want in enumerate(reversed(steps[:-1])):
            page.key("z", CTRL) if n % 2 else page.click("[data-undo]")
            assert page.run(MODEL) == want, n
        assert page.run(disabled) == [True, False] and page.run(FOCUS + " !== document.body")
        assert "Undone." in page.run(STATUS)
        for n, want in enumerate(steps[1:]):
            page.key("z", META | SHIFT) if n % 2 else page.click("[data-redo]")
            assert page.run(MODEL) == want, n
        assert page.run(disabled) == [False, True]
        # what is selected is the restored object: typing in its form changes the model
        page.click("[data-undo]")
        page.click(card("s:approving"))
        page.click(NAME)
        page.key("a", CTRL)
        page.type("Checked")
        done(page)
        assert [s["label"] for s in model(page)["state"] if s["id"] == "approving"] == ["Checked"]
        assert page.run(disabled) == [False, True]                                       # a new change drops what was undone
        # to the text and back with nothing changed there: no step, the history and the view as they were
        def to_text():
            page.click("[data-tab=toml]")
            page.until("!document.querySelector('#wf-text').hidden")

        def back():
            page.click("[data-tab=visual]")
            page.until("!document.querySelector('#wf-visual').hidden && document.querySelector('#wf-canvas .ng-node')")

        here, seen_at = page.run(MODEL), view(page)
        to_text()
        back()
        assert page.run(MODEL) == here and view(page) == seen_at and page.run(disabled) == [False, True]
        # a changed text is one step, taken back like any other; the steps before it are still there
        to_text()
        page.run("const box = document.querySelector('#wf-toml'); box.value = box.value.replace('My workflow', 'Retitled')")
        back()
        retitled = page.run(MODEL)
        assert json.loads(retitled)["title"] == "Retitled"
        page.click("[data-undo]")
        assert page.run(MODEL) == here
        page.click("[data-redo]")
        assert page.run(MODEL) == retitled
        page.click("[data-undo]")
        page.click("[data-undo]")
        assert page.run(MODEL) not in (here, retitled)


def test_undo_takes_back_when_a_step_is_due_and_its_priority(hub):
    with editing(hub) as page:
        start = page.run(MODEL)
        page.click(pick("work:doing:do-it"))
        page.run("document.querySelector('dialog.sp [data-k=priority] select').focus()")
        page.key("ArrowDown")
        done(page)
        chosen = page.run(MODEL)
        assert chosen != start
        page.click(pick("work:doing:do-it"))
        page.click("dialog.sp [data-k=due] input[type=number]")
        page.type("2")
        done(page)
        assert model(page)["state"][0]["work"][0]["due"] == "2d"
        page.click("[data-undo]")
        assert page.run(MODEL) == chosen
        page.click("[data-undo]")
        assert page.run(MODEL) == start


def test_the_keyboard_alone_builds_from_an_empty_workflow_a_proposal_the_server_accepts(hub):
    with editing(hub) as page:
        def press(selector):
            tab_to(page, selector)
            page.key("Enter")

        def add(name):
            press("[data-add-state]")
            page.until(f"{FOCUS}.matches('{NAME}')")
            page.type(name)
            page.key("Enter")
            page.until(f"!{OPENED}")

        for stage in ("doing", "approving", "closed"):
            tab_to(page, f'[data-pick="state:{stage}"]')
            page.key("Delete")
            confirm(page)
        assert model(page)["state"] == [] and model(page)["edge"] == []
        add("Inbox")
        add("Filed away")                                                                # with a way into it
        assert ways(page) == [("way-1", "To Filed away", "inbox", "filed-away")]
        press('[data-pick="state:inbox"]')                                               # choose a stage: work in it
        press(said(page, "Task"))
        page.until(f"{FOCUS}.matches('{NAME}')")
        press("dialog.sp [data-primary]")
        press(said(page, "Add a way out"))                                               # another way out: From, then To
        page.until(f"{FOCUS}.matches('{NAME}')")
        tab_to(page, "dialog.sp [data-k=to] select")
        page.key("ArrowUp")
        assert page.run(f"{FOCUS}.matches('dialog.sp select') && {FOCUS}.value") == "inbox"   # the focus stays on it
        press("dialog.sp [data-primary]")
        press("dialog.sp [data-primary]")
        page.until(f"!{OPENED}")
        assert [w[2:] for w in ways(page)] == [("inbox", "filed-away"), ("inbox", "inbox")]
        tab_to(page, '[data-pick="edge:way-2"]')                                         # remove it
        page.key("Delete")
        confirm(page)
        assert len(ways(page)) == 1
        page.key("z", CTRL)                                                              # and undo
        assert len(ways(page)) == 2
        page.key("z", CTRL | SHIFT)                                                      # and redo: gone again
        assert len(ways(page)) == 1
        tab_to(page, '[data-pick="work:inbox:work-1"]')                                  # a stage's work is a stop too
        page.key("Enter")
        assert page.run(NAMED).startswith("Work")
        page.key("Escape")
        page.until(f"!{OPENED}")
        press('[data-pick="state:filed-away"]')                                          # the stage its work ends in
        tab_to(page, "dialog.sp [data-k=terminal] input")
        page.key(" ")
        press("dialog.sp [data-primary]")
        page.until(f"!{OPENED}")
        page.until(READY)
        tab_to(page, "#wf-propose input[name=note]")
        page.type("built by keyboard")
        page.key("Enter")
        page.chrome.event("Page.loadEventFired")                                         # sent, and its page is shown
        assert page.run("location.pathname") == "/workflows/my-workflow", page.run("document.body.innerText.slice(0, 1500)")
    proposed = hub.versions("my-workflow")[0]
    doc = remarks.raw(proposed["source"])
    assert proposed["status"] == "proposed" and [(s["label"], s.get("terminal")) for s in doc["state"]] == [("Inbox", None), ("Filed away", True)]


def test_typing_keeps_the_focus_the_view_and_what_was_dragged_under_the_editor_s_own_key(hub):
    with editing(hub) as page:
        fit(page)
        x, y = page.at(card("s:approving"))
        page.drag((x, y), (x, y + 120))
        page.click(card("s:approving"))
        page.click(NAME)
        seen_at = view(page)
        page.key("a", CTRL)
        for letter in "Waiting on a signature from someone":
            page.type(letter)
        assert page.run(f"{FOCUS}.value") == "Waiting on a signature from someone"
        done(page)
        where = spot(page, "s:approving")
        assert page.run(f"document.querySelector({json.dumps(card('s:approving'))}).textContent").startswith("Waiting on")
        assert view(page) == seen_at
        assert page.run("Object.keys(localStorage).filter((k) => k.startsWith('nova.graph'))") == ["nova.graph-edit."]
        # a card added elsewhere: what was dragged, and what is looked at, stay where they are
        page.click(card("s:approving"))
        page.click(said(page, "Task"))                                                   # work in it: it grows
        done(page)
        assert spot(page, "s:approving") == where and view(page).split("scale(")[1] == seen_at.split("scale(")[1]


def test_remarks_and_keys_the_editor_does_not_know_survive_edits_and_undo(hub):
    with editing(hub) as page:
        page.click("[data-tab=toml]")
        page.until("!document.querySelector('#wf-text').hidden && document.querySelector('#wf-toml').value")
        source = json.loads(page.run("document.querySelector('#wf-toml').value"))
        source["remark"] = "keep me"
        source["state"][0]["remark"] = "and me"
        source["state"][0]["x-later"] = {"kept": [1, 2]}
        source["edge"][0]["x-later"] = True
        page.run(f"document.querySelector('#wf-toml').value = {json.dumps(json.dumps(source))}")
        page.click("[data-tab=visual]")
        page.until("!document.querySelector('#wf-visual').hidden && document.querySelector('#wf-canvas .ng-node')")
        given = model(page)
        assert given["remark"] == "keep me" and given["state"][0]["x-later"] == {"kept": [1, 2]}
        page.click(card("s:doing"))
        page.click(NAME)
        page.type("!")
        done(page)
        page.click("[data-undo]")
        assert model(page) == given
        page.click("[data-redo]")
        now = model(page)
        assert now["state"][0]["remark"] == "and me" and now["state"][0]["x-later"] == {"kept": [1, 2]} and now["edge"][0]["x-later"] is True


def test_at_a_phone_s_width_a_finger_pans_draws_a_wire_and_adds_and_nothing_scrolls_sideways(hub):
    sideways = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    with editing(hub, window=(390, 844), touch=True) as page:
        assert page.run(sideways) <= 0
        # the key to the marks waits under one line: a finger or a key opens it
        fold = "document.querySelector('#wf-visual .legend-fold')"
        assert not page.run(f"{fold}.open")
        x, y = page.at("#wf-visual .legend-fold summary")
        page.swipe((x, y))
        page.until(f"{fold}.open && {fold}.querySelector('.legend').offsetHeight > 0")
        page.run(f"{fold}.querySelector('summary').focus()")
        page.key("Enter")
        page.until(f"!{fold}.open")
        before = view(page)
        page.run("document.querySelector('#wf-canvas').scrollIntoView()")              # clear of the bar that sticks below
        x, y = page.at("#wf-canvas .react-flow__pane", 0.8, 0.85)                        # across the drawing: it pans
        page.swipe((x, y), (x - 150, y))
        page.until(f"document.querySelector('#wf-canvas .react-flow__viewport').style.transform !== {json.dumps(before)}")
        fit(page)
        n = len(ways(page))
        x, y = page.at(out_port("s:doing"))                                              # from a port: a wire, even one
        scrolled = page.run("scrollY")                                                   # that sets off straight down
        page.swipe((x, y), (x, y + 60), page.at(card("s:closed")))
        assert page.run("scrollY") == scrolled
        page.until(f"{FOCUS}.matches('{NAME}')")
        assert len(ways(page)) == n + 1 and ways(page)[1][2:] == ("doing", "closed")
        assert page.run(sideways) <= 0
        add_state(page, "Parked")
        done(page)
        assert page.run(sideways) <= 0
        page.run("document.querySelector('#wf-canvas').scrollIntoView()")
        page.until("document.querySelector('#wf-canvas .ng-node.sel')")
        assert seen(page, "#wf-canvas .ng-node.sel")


def test_a_new_workflows_id_is_made_from_its_title_until_it_is_saved(hub):
    """"My workflow" is no id to keep: a second one would propose a new version of the first. One typed by hand is left."""
    title = '[placeholder="Name the workflow"]'
    with editing(hub) as page:
        def name(words):
            page.run(f"(() => {{ const i = document.querySelector('{title}'); i.focus(); i.select(); }})()")
            page.type(words)
            page.until(f"{MODEL}.includes({json.dumps(words)})")
        page.click("[data-settings]")
        name("Équipement: lend & return")
        assert model(page)["id"] == "equipement-lend-return"
        name("Plain")   # there is a workflow of that id: never its id, or this would be a new version of it
        assert hub.versions("plain") and model(page)["id"] == "plain-2"


def test_an_id_made_from_the_title_takes_the_next_number_where_one_kept_from_the_writer_has_it(hub):
    """Somebody else's draft has the id the title makes: the editor can't know, so the server numbers it, without saying why."""
    sam = next(m for m in hub.members() if m["kind"] == "person" and m["id"] != "jo" and hub.is_policy_owner(m))
    hub.keep_draft(sam, "workflow", json.dumps({"id": "lending", "title": "Lending", "record": "", "start": {"label": "Begun"}}))
    with editing(hub) as page:
        page.click("[data-settings]")
        page.run("(() => { const i = document.querySelector('[placeholder=\"Name the workflow\"]'); i.focus(); i.select(); })()")
        page.type("Lending")
        page.until(f"{MODEL}.includes('\"lending\"')")
        page.key("Enter")   # the popup is done, and what was typed stays
        page.until(f"!{OPENED}")
        page.click("#wf-propose [name=keep]")
        page.until("location.pathname === '/workflows/lending-2'")
    assert [v["author"] for v in hub.versions("lending-2")] == ["jo"] and len(hub.versions("lending")) == 1
