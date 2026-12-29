"""A workflow's page in headless Chrome: its graph opens the details of what is clicked (nova/web/flow_details.py, the
graph's data in nova/web/assets.py, drawn by nova/web/vendor/nodegraph.js). The page is the real one, served by the app over a hub with the trail outfitter's workflows and the dms ones (and, for
where the wires run and how a large workflow is read, over the invented field station and its permit application,
tests/packs/station/workflows/station-permit.json: many states, automations and ways back, long names); the test script
drives the graph as a person would, by a click and by the keyboard.

What it holds to: the graph marks the states an agent works in (the agent's name on hover), a way out that is taken with
no one's click (dotted, "auto"), and one that runs automations; a click on a state or a way out opens its details under
the graph, marked as selected, with the words the hub says; Enter and Space open them from the keyboard and give focus
to them; Escape puts them away and gives focus back; the proposed version drawn under the active one does the same;
and at a phone's width nothing scrolls sideways and the details sit under the graph.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import contextlib
import json
import re
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import station
from chrome_helper import NO_FRAMES_JS, after_load, app_css, chrome_tab
from conftest import UNTIL_JS, run_served_page as _run
from nova.web import assets
from nova.web.server import App, make_handler
from nova.workflows import parse
from test_flow_details import firm  # noqa: F401 - the fixture: the trail outfitter (tests/packs/flows) with documents

BUNDLE = assets.VENDOR_DIR / "nodegraph.js"

SCRIPT = UNTIL_JS + """
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
const click = (n) => n.dispatchEvent(new MouseEvent("click", { bubbles: true }));
const key = (n, k) => n.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true }));
const sideways = () => document.documentElement.scrollWidth - document.documentElement.clientWidth;
"""

BREAKDOWN = SCRIPT + """
(async () => {
  try {
    await until(() => document.querySelector("[data-wf-view] .wf-canvas .ng-node"), "the graph");
    const view = document.querySelector("[data-wf-view]"), panel = view.querySelector(".wf-detail");
    const pick = (k) => view.querySelector(`[data-pick="${k}"]`) || (() => { throw new Error("nothing to pick: " + k + " among " + [...view.querySelectorAll("[data-pick]")].map((n) => n.dataset.pick)); })();
    out.start = { hidden: panel.hidden, hint: !!view.querySelector(".wf-hint"), legend: view.querySelector(".legend").textContent };
    const fold = view.querySelector(".legend-fold");
    out.key = [fold.open, getComputedStyle(fold.querySelector("summary")).display !== "none"];
    out.widths = [...view.querySelectorAll('.react-flow__node[data-id^="s:"]')].map((n) => n.offsetWidth);
    // what is focusable: each state, each way out, each automation, where a record enters; with a role and a label
    out.pickable = [...view.querySelectorAll("[data-pick]")].map((n) => ({ k: n.dataset.pick, role: n.getAttribute("role"),
      tab: n.getAttribute("tabindex"), label: n.getAttribute("aria-label") }));
    // the AI mark names the agent that could take the work
    out.ai = [...view.querySelectorAll(".ng-row[title]")].map((t) => t.title).filter((t) => /agent here could/.test(t));
    out.aiMark = view.querySelectorAll(".ng-row .ai").length;
    // a way out that runs automations carries the automation mark, with how many
    const edge = pick("edge:approved").closest(".ng-label");
    out.marks = { n: edge.querySelector(".n-t").textContent, a: !!edge.querySelector(".ki-t"), title: edge.title };

    // a click on a state opens its details under the graph, and marks the state
    click(pick("state:drafting-legs"));
    await until(() => !panel.hidden, "the panel");
    out.state = { title: panel.querySelector("h3").textContent, text: panel.textContent, pressed: pick("state:drafting-legs").getAttribute("aria-pressed"),
      marked: !!pick("state:drafting-legs").closest(".ng-node.sel"), region: panel.getAttribute("role"), named: !!panel.getAttribute("aria-labelledby"),
      says: view.querySelector("[data-wf-say]").textContent, beside: panel.getBoundingClientRect().left >= view.querySelector(".wf-canvas").getBoundingClientRect().right - 2,
      graphStill: !!view.querySelector(".wf-canvas .ng-node"), agentTag: [...panel.querySelectorAll(".wf-tag.ai")].map((x) => x.textContent) };

    // a click on a way out: its automations in order, in words, with the action ids small
    click(pick("edge:approved"));
    await until(() => panel.querySelector("h3").textContent === "Make the legs and start", "the way out");
    out.edge = { text: panel.textContent, items: [...panel.querySelectorAll(".wf-item.do")].map((li) => li.textContent),
      marked: !!pick("edge:approved").closest(".ng-label.sel"), stateUnmarked: !pick("state:drafting-legs").closest(".ng-node.sel"),
      links: [...panel.querySelectorAll("button.wf-link")].map((b) => b.textContent) };

    // a link in the panel goes to what it names
    const toState = [...panel.querySelectorAll("button.wf-link")].find((b) => /^To: /.test(b.textContent));
    click(toState);
    await until(() => panel.querySelector("h3").textContent === "In progress", "the state the way out leads to");
    out.followed = panel.querySelector("h3").textContent;

    // a click on an automation box opens its way out with that automation marked
    const doBox = [...view.querySelectorAll("[data-pick^='do:approved:']")][0];
    click(doBox);
    await until(() => panel.querySelector("h3").textContent === "Make the legs and start" && panel.querySelector(".wf-item.hl"), "the automation");
    out.doBox = { marked: panel.querySelector(".wf-item.hl").dataset.anchor, key: doBox.dataset.pick };

    // the keyboard: Enter on a state, Space on a way out; focus goes to the details; Escape puts them away and focus returns
    const start = pick("start");
    start.focus(); key(start, "Enter");
    await until(() => panel.querySelector("h3").textContent === "Raised" && document.activeElement === panel.querySelector("h3"), "Enter");
    out.enter = { focus: document.activeElement.tagName, text: panel.textContent };
    const s2 = pick("state:reviewing-legs");
    s2.focus(); key(s2, " ");
    await until(() => panel.querySelector("h3").textContent === "Reviewing legs", "Space");
    out.space = { title: panel.querySelector("h3").textContent, text: panel.textContent, focus: document.activeElement === panel.querySelector("h3") };
    key(document.activeElement, "Escape");
    await until(() => panel.hidden, "Escape");
    out.escape = { hidden: panel.hidden, emptied: panel.textContent === "", focusBack: document.activeElement.dataset.pick, unmarked: !view.querySelector(".ng-node.sel, .ng-label.sel, .ng-row.sel, path.ng-edge.sel"),
      says: view.querySelector("[data-wf-say]").textContent };
    // the Close button does the same
    click(pick("state:reviewing-legs")); await until(() => !panel.hidden, "reopened");
    click(panel.querySelector("button[aria-label='Close the details']")); await until(() => panel.hidden, "Close");
    out.close = { hidden: panel.hidden, focusBack: document.activeElement.dataset.pick };
    // a click on the same again puts it away
    click(pick("state:drafting-legs")); await until(() => !panel.hidden, "again"); click(pick("state:drafting-legs")); await until(() => panel.hidden, "toggled");
    out.toggled = true;
    out.page = sideways();
    out.under = null;
    click(pick("state:drafting-legs")); await until(() => !panel.hidden, "for the layout");
    out.layout = { panelTop: panel.getBoundingClientRect().top, canvasBottom: view.querySelector(".wf-canvas").getBoundingClientRect().bottom,
      panelRight: panel.getBoundingClientRect().right, viewport: document.documentElement.clientWidth, page: sideways() };
  } catch (e) { out.error = String(e) + " | done: " + Object.keys(out) + " | " + JSON.stringify(out.edge && out.edge.links); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""

DMS = SCRIPT + """
(async () => {
  try {
    await until(() => document.querySelector("[data-wf-view] .wf-canvas .ng-node"), "the graph");
    const view = document.querySelector("[data-wf-view]"), panel = view.querySelector(".wf-detail");
    const pick = (k) => view.querySelector(`[data-pick="${k}"]`) || (() => { throw new Error("nothing to pick: " + k + " among " + [...view.querySelectorAll("[data-pick]")].map((n) => n.dataset.pick)); })();
    // ways out of an automated state are dotted and say auto; a person's way out says neither
    const said = (g) => g.textContent;  // what is drawn, not its hover title
    const autos = [...view.querySelectorAll(".ng-label.auto")].map(said);
    out.autos = autos;
    out.dotted = view.querySelectorAll("path.ng-edge.auto").length;
    out.plain = [...view.querySelectorAll(".ng-label:not(.auto):not(.muted)")].map(said);
    out.legend = view.querySelector(".legend").textContent;
    click(pick("edge:revised"));
    await until(() => !panel.hidden, "the panel");
    out.auto = { title: panel.querySelector("h3").textContent, chips: [...panel.querySelectorAll(".wf-chip")].map((c) => c.textContent), text: panel.textContent };
    click(pick("state:review"));
    await until(() => panel.querySelector("h3").textContent === "In review", "the decision");
    out.gate = { text: panel.textContent, ways: [...panel.querySelectorAll("button.wf-link")].map((b) => b.textContent) };
  } catch (e) { out.error = String(e) + " | done: " + Object.keys(out) + " | " + JSON.stringify(out.edge && out.edge.links); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""

PROPOSED = SCRIPT + """
(async () => {
  try {
    await until(() => [...document.querySelectorAll("[data-wf-view]")].filter((v) => v.querySelector(".wf-canvas .ng-node")).length === 2, "both graphs");
    const views = [...document.querySelectorAll("[data-wf-view]")];
    out.ids = views.map((v) => v.dataset.wfView);
    const view = views[1], panel = view.querySelector(".wf-detail");
    const pick = (k) => view.querySelector(`[data-pick="${k}"]`) || (() => { throw new Error("nothing to pick: " + k + " among " + [...view.querySelectorAll("[data-pick]")].map((n) => n.dataset.pick)); })();
    click(pick("edge:drafted"));
    await until(() => !panel.hidden, "the proposed way out");
    out.proposed = { text: panel.textContent, activeOpen: !views[0].querySelector(".wf-detail").hidden };
    key(document.activeElement.isConnected ? document.activeElement : panel, "Escape");
    await until(() => panel.hidden, "Escape on the proposed graph");
    out.closed = true;
  } catch (e) { out.error = String(e) + " | done: " + Object.keys(out) + " | " + JSON.stringify(out.edge && out.edge.links); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""


SCRIPT_TAG = re.compile(r'<script src="/static/vendor/nodegraph\.js\?v=[0-9a-f]+" defer></script>')


def served(hub, path, script, width, height, *, who="lee", graph=True):
    """The page at ``path`` as the app gives it to ``who``, with its stylesheet and scripts inline, and ``script`` run on
    load. ``graph=False``: the graph's script does not arrive."""
    app = App(hub, dev=True)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}{path}", headers={"Cookie": f"nova_as={who}"})
        page = urllib.request.urlopen(req, timeout=60).read().decode()
    finally:
        httpd.shutdown()
        httpd.server_close()
    page = page.replace('<link rel="stylesheet" href="/static/app.css">', "<style>" + app_css() + "</style>")
    page = page.replace('<script src="/static/app.js" defer></script>', "")
    page, drawn = SCRIPT_TAG.subn("", page)
    graphed = "data-wf-view" in page or 'id="wf-editor"' in page
    assert drawn == graphed, "a page with a graph to read or edit asks for the graph's script, and no other does"
    bundle = BUNDLE.read_text(encoding="utf-8") if drawn and graph else ""
    assert "</script" not in bundle and "<!--" not in bundle  # it can stand in a page as it is
    out = ("<pre id=out></pre><script>const out = {}; window.onerror = (m, u, l) => { out.error = String(m) + ' @' + l;"
           " document.getElementById('out').textContent = JSON.stringify(out); };" + NO_FRAMES_JS + "</script>"
           "<script>" + bundle + "</script>"
           "<script>" + assets.JS.replace("</script", "<\\/script") + "</script>"
           "<script>" + after_load(script) + "</script></body>")
    return _run(page.replace("</body>", out), width, height, path)


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844)])
def test_a_click_or_a_key_on_a_state_or_a_way_out_opens_its_details_under_the_graph(firm, width, height):  # noqa: F811
    got = served(firm, "/workflows/flows-trip", BREAKDOWN, width, height)
    assert got.get("error") is None, got.get("error")
    assert got["start"]["hidden"] and got["start"]["hint"]
    assert got["key"] == ([False, True] if width < 700 else [True, False])  # the key: folded on a phone, else just there
    assert set(got["widths"]) == {236}  # a page that is only read keeps its cards as wide as ever
    for words in ("agent here could do", "taken with no one", "runs 2 automations"):
        assert words in got["start"]["legend"]
    # what can be reached: states, ways out, automations and where a record enters, each a button with a name
    picks = {p["k"]: p for p in got["pickable"]}
    assert {"start", "state:drafting-legs", "state:reviewing-legs", "state:in-progress", "edge:drafted", "edge:approved", "edge:dropped"} <= set(picks)
    assert all(p["role"] == "button" and p["tab"] == "0" and p["label"] for p in picks.values())
    assert any(k.startswith("do:approved:") for k in picks)
    # the AI mark says which agent
    assert got["aiMark"] == 1 and got["ai"] and "Planning agent" in got["ai"][0]
    assert got["marks"]["n"] == "5" and got["marks"]["a"] and "runs 5 automations" in got["marks"]["title"]
    # a state: the work, the agent by name with its skill, model, thinking and risk; marked; the graph stays
    st = got["state"]
    assert st["title"] == "Drafting legs" and st["region"] == "region" and st["named"] and st["marked"] and st["pressed"] == "true"
    assert st["graphStill"] and "Details of Drafting legs are open" in st["says"]
    for words in ("Draft the legs of the trip", "Planning agent", "Skill: Break a trip into legs", "Thinking: medium",
                  "Highest risk it may take: low", "Due: in 1 day", "Ways out", "Drafted"):
        assert words in st["text"], words
    assert st["agentTag"] == ["AI"]
    # a way out: its automations in order, in plain English, with the raw action id small
    ed = got["edge"]
    assert ed["marked"] and ed["stateUnmarked"]
    assert len(ed["items"]) == 5
    assert "Makes one Leg for each row of Draft legs." in ed["items"][0] and "action: record.create" in ed["items"][0]
    assert "clears Draft legs" in ed["items"][1] and "Waits for" in ed["items"][1]
    assert "Whoever does the work in Reviewing legs" in ed["text"] and "Then the record moves to In progress" in ed["text"]
    assert got["followed"] == "In progress"
    assert got["doBox"]["marked"] == "make" and got["doBox"]["key"] == "do:approved:make"
    # the keyboard
    assert got["enter"]["focus"] == "H3" and "No one starts it by hand" in got["enter"]["text"]
    assert got["space"]["title"] == "Reviewing legs" and got["space"]["focus"] and "Keep, change or drop the drafted legs" in got["space"]["text"]
    assert got["escape"]["hidden"] and got["escape"]["emptied"] and got["escape"]["focusBack"] == "state:reviewing-legs"
    assert got["escape"]["unmarked"] and got["escape"]["says"] == "Details closed."
    assert got["close"] == {"hidden": True, "focusBack": "state:reviewing-legs"} and got["toggled"]
    # the layout: the page never scrolls sideways; the page has no side column, so the details open under the graph at every width
    lay = got["layout"]
    assert got["page"] <= 0 and lay["page"] <= 0 and lay["panelRight"] <= lay["viewport"] + 1
    assert not st["beside"] and lay["panelTop"] >= lay["canvasBottom"] - 1


@pytest.mark.integration   # a browser
def test_a_way_out_taken_with_no_click_is_dotted_and_says_auto_and_a_decision_says_who_signs(firm):  # noqa: F811
    got = served(firm, "/workflows/dms-document", DMS, 1440, 900)
    assert got.get("error") is None, got.get("error")
    assert got["autos"] and all(a.startswith("auto") for a in got["autos"]) and got["dotted"] >= len(got["autos"])
    assert not any(p.startswith("auto") for p in got["plain"])
    assert "taken with no one" in got["legend"]
    a = got["auto"]
    assert a["title"] == "Revise" and "automatic" in a["chips"]
    assert "No one clicks it" in a["text"] and "of 4 ways out" in a["text"] and "Number the new revision" in a["text"]
    g = got["gate"]["text"]
    for words in ("A decision that is signed", "Signed by", "A person, with their passphrase", "Signing says", "Decides between",
                  "Approve and Return to the author"):
        assert words in g, words
    assert got["gate"]["ways"] and "Approve" in got["gate"]["ways"][0]


@pytest.mark.integration   # a browser
def test_the_proposed_version_is_drawn_the_same_and_opens_its_details(firm):  # noqa: F811
    source = firm.workflow("flows-trip")[1]["source"].replace("Put the drafted legs on the trip",
                                                                      "Put the drafted rows on the trip")
    firm.propose_workflow(firm.member("lee"), source, "Say it differently")
    got = served(firm, "/workflows/flows-trip", PROPOSED, 1440, 900)
    assert got.get("error") is None, got.get("error")
    assert got["ids"] == ["wf-boot", "v2-boot"]
    assert "Put the drafted rows on the trip" in got["proposed"]["text"] and not got["proposed"]["activeOpen"] and got["closed"]


# the picture's wires: sampled along each path, against the boxes drawn, by what the page itself says (data-from,
# data-to, data-node), so a wire that runs through a box is found whatever way it is built
ROUTES = SCRIPT + """
(async () => {
  try {
    await until(() => document.querySelector("[data-wf-view] .wf-canvas path.ng-edge"), "the graph");
    const view = document.querySelector("[data-wf-view]");
    const zoom = +/scale\\(([^)]+)\\)/.exec(view.querySelector(".react-flow__viewport").style.transform)[1];
    const boxes = [...view.querySelectorAll(".ng-node[data-node]")].map((n) => ({ id: n.dataset.node, r: n.getBoundingClientRect(),
      words: [...n.querySelectorAll(".ng-mark, .ng-l, .ng-note")].map((t) => t.textContent).join(" ") }));
    const IN = 3 * zoom;  // a point is inside a box when it is this far in from every side
    out.boxes = boxes.length;
    const paths = [...view.querySelectorAll("path.ng-edge[data-from]")], cells = [];  // where each wire goes up or down
    out.lines = paths.map((p) => {
      const from = p.dataset.from, to = p.dataset.to, len = p.getTotalLength(), m = p.getScreenCTM(), through = [], cell = new Set();
      for (let at = 0; at <= len; at += 2) {
        const q = p.getPointAtLength(at), pt = q.matrixTransform(m), on = p.getPointAtLength(Math.min(len, at + 1));
        if (Math.abs(on.y - q.y) > 3 * Math.abs(on.x - q.x)) cell.add(Math.round(q.x / 2) + ":" + Math.round(q.y / 2));
        for (const b of boxes) if (pt.x > b.r.left + IN && pt.x < b.r.right - IN && pt.y > b.r.top + IN && pt.y < b.r.bottom - IN && !through.includes(b.id)) through.push(b.id);
      }
      cells.push(cell);
      return { from, to, through };
    });
    // no two wires go up or down on top of each other, whatever ends they have in common
    out.shared = [];
    for (let i = 0; i < paths.length; i++) for (let j = i + 1; j < paths.length; j++) {
      const a = out.lines[i], b = out.lines[j];
      const n = [...cells[i]].filter((c) => cells[j].has(c)).length;
      if (n > 15) out.shared.push([a.from, a.to, b.from, b.to, n]);
    }
    // a name lies on no box and on no other name
    const names = [...view.querySelectorAll(".ng-label")].map((n) => [n.textContent, n.getBoundingClientRect()]);
    const over = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > zoom && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > zoom;
    out.names = names.length;
    out.covered = [];
    names.forEach(([t, r], i) => {
      for (const b of boxes) if (over(r, b.r)) out.covered.push([t, b.id]);
      for (const [u, q] of names.slice(i + 1)) if (over(r, q)) out.covered.push([t, u]);
    });
    // words are not cut off: every line of a box is inside it
    out.spilt = [...view.querySelectorAll(".ng-node[data-node]")].filter((n) => [...n.querySelectorAll(".ng-l, .ng-mark, .ng-row")]
      .some((t) => t.getBoundingClientRect().bottom > n.getBoundingClientRect().bottom + zoom / 2)).map((n) => n.dataset.node);
    out.words = Object.fromEntries(boxes.map((b) => [b.id, b.words]));
  } catch (e) { out.error = String(e) + " | done: " + Object.keys(out); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""


def assert_the_drawing_is_clean(got):
    assert got.get("error") is None, got.get("error")
    assert got["lines"] and got["boxes"] > 10 and got["names"] > 3
    through = {f'{ln["from"]} > {ln["to"]}': [got["words"][b] for b in ln["through"]] for ln in got["lines"] if ln["through"]}
    assert not through, through
    assert not got["shared"], got["shared"]
    assert not got["covered"], got["covered"]
    assert not got["spilt"], [got["words"][b] for b in got["spilt"]]


@pytest.mark.integration   # a browser
def test_no_arrow_of_the_trip_workflow_runs_through_a_box_and_the_way_back_goes_round_the_automations(firm):  # noqa: F811
    """"Draft again" goes back to Drafting legs from an automation beside "Make a leg for each row": a line through
    that box read as if making the legs sent the trip back to drafting. A way back runs along a lane of its own under
    the graph, and no wire runs through a box."""
    got = served(firm, "/workflows/flows-trip", ROUTES, 1440, 900)
    assert_the_drawing_is_clean(got)
    words = got["words"]
    back = [ln for ln in got["lines"] if ln["to"] == "s:drafting-legs" and ln["from"].startswith("a:")]
    assert back, "the way back to Drafting legs, from the automation that says what to change"
    assert "Say what to change" in words[back[0]["from"]]
    assert any("Make a leg for each row" in w for w in words.values())  # the box it used to run through is there


def drawn_clear_with_its_ways_back(hub, workflow, who, missing):
    """``workflow`` is drawn with no line through a box or along another, and the automations' ways back to the state
    ``missing`` with it."""
    got = served(hub, f"/workflows/{workflow}", ROUTES, 1440, 900, who=who)
    assert_the_drawing_is_clean(got)
    assert got["boxes"] > 40 and got["names"] > 20
    assert sum(ln["to"] == f"s:{missing}" and ln["from"].startswith("a:") for ln in got["lines"]) >= 3  # its ways back


@pytest.mark.integration   # a browser
def test_a_large_workflow_s_many_automations_and_ways_back_are_drawn_clear_of_each_other(monkeypatch):
    drawn_clear_with_its_ways_back(station.org(monkeypatch), "station-permit", "sophie", "form-missing")


EVERY_STOP = SCRIPT + """
(async () => {
  try {
    await until(() => document.querySelector("[data-wf-view] .wf-canvas .ng-node"), "the graph");
    const stops = [...document.querySelectorAll("[data-wf-view] .ng [data-pick]")], header = document.querySelector("header.top").offsetHeight;
    out.stops = stops.length; out.lost = [];
    for (const n of stops) {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab", bubbles: true }));
      n.focus();  // as Tab does it: the page scrolls to it
      await wait(20);
      const r = n.getBoundingClientRect(), v = n.closest(".ng").getBoundingClientRect();
      if (r.top < Math.max(header, v.top) - 1 || r.bottom > Math.min(window.innerHeight, v.bottom) + 1 || r.right <= v.left || r.left >= v.right)
        out.lost.push([n.getAttribute("aria-label"), Math.round(r.top), Math.round(r.bottom)]);
    }
  } catch (e) { out.error = String(e); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""


def every_stop_is_reached_on_a_phone(hub, workflow, who):
    got = served(hub, f"/workflows/{workflow}", EVERY_STOP, 390, 844, who=who)
    assert got.get("error") is None, got.get("error")
    assert got["stops"] > 60 and not got["lost"], got["lost"]


@pytest.mark.integration   # a browser
def test_every_stop_of_a_large_workflow_is_on_a_phone_s_screen_when_the_keyboard_reaches_it(monkeypatch):
    every_stop_is_reached_on_a_phone(station.org(monkeypatch), "station-permit", "sophie")


NO_GRAPH = SCRIPT + """
(async () => {
  try {
    await until(() => document.querySelector("[data-wf-view] .wf-canvas").textContent, "what the page says");
    out.said = document.querySelector("[data-wf-view] .wf-canvas").textContent;
    out.panel = document.querySelector("[data-wf-view] .wf-detail").hidden;
  } catch (e) { out.error = String(e); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""


@pytest.mark.integration   # a browser
def test_a_graph_whose_script_did_not_arrive_says_so_in_plain_words(firm):  # noqa: F811
    got = served(firm, "/workflows/flows-trip", NO_GRAPH, 1440, 900, graph=False)
    assert got.get("error") is None, got.get("error")
    assert got["said"] == "The graph could not be loaded. Reload the page to try again." and got["panel"]


MOVED = SCRIPT + """
(async () => {
  try {
    await until(() => document.querySelector("[data-wf-view] .wf-canvas .ng-node"), "the graph");
    const view = document.querySelector("[data-wf-view]"), box = view.querySelector('.ng-node[data-node="s:drafting-legs"]');
    const head = box.querySelector("[data-pick]"), r = head.getBoundingClientRect();
    const top = () => view.querySelector('.ng-node[data-node="s:drafting-legs"]').getBoundingClientRect().top - view.querySelector(".ng").getBoundingClientRect().top;
    const was = top();
    const mouse = (on, type, x, y) => on.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y }));
    mouse(head, "mousedown", r.left + 20, r.top + 10);
    mouse(head, "mousemove", r.left + 40, r.top + 55);  // past the threshold: the drag begins
    mouse(head, "mousemove", r.left + 60, r.top + 100);
    mouse(head, "mouseup", r.left + 60, r.top + 100);
    mouse(head, "click", r.left + 60, r.top + 100);
    await wait(100);
    out.moved = top() - was;
    out.open = !view.querySelector(".wf-detail").hidden;
    out.kept = Object.keys(localStorage);
  } catch (e) { out.error = String(e); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""


@pytest.mark.integration   # a browser
def test_a_stage_dragged_on_the_page_is_kept_under_the_workflow_and_its_version(firm):  # noqa: F811
    got = served(firm, "/workflows/flows-trip", MOVED, 1440, 900)
    assert got.get("error") is None, got.get("error")
    version = firm.workflow("flows-trip")[1]["version"]
    assert got["moved"] > 40 and not got["open"] and got["kept"] == [f"nova.graph.flows-trip.v{version}"]


# ------------------------------------------------------------- what is read, in what order, and what is seen at first
READ = SCRIPT + """
(async () => {
  try {
    await until(() => document.querySelector("[data-wf-view] .wf-canvas path.ng-edge"), "the graph");
    const view = document.querySelector("[data-wf-view]"), g = view.querySelector(".ng"), v = g.getBoundingClientRect();
    const box = (r) => [r.left, r.top, r.right, r.bottom];
    // every Tab stop of the graph, in the order of the document (which is Tab's: nothing has a tabindex above 0)
    out.stops = [...g.querySelectorAll("a[href], button, [tabindex]")].filter((n) => n.tabIndex >= 0).map((n) => ({
      tag: n.tagName, pick: n.dataset.pick || "", name: n.getAttribute("aria-label") || n.textContent || n.title, at: box(n.getBoundingClientRect()) }));
    out.positive = [...g.querySelectorAll("[tabindex]")].filter((n) => n.tabIndex > 0).length;
    out.view = box(v);
    out.zoom = +/scale\\(([^)]+)\\)/.exec(view.querySelector(".react-flow__viewport").style.transform)[1];
    out.cards = [...view.querySelectorAll(".ng-node[data-node]")].map((n) => ({ id: n.dataset.node, at: box(n.getBoundingClientRect()),
      note: (n.querySelector(".ng-note") || {}).textContent || "", says: [...n.querySelectorAll(".ng-empty")].map((t) => t.textContent) }));
    out.wires = Math.max(...[...view.querySelectorAll("path.ng-edge")].map((p) => p.getBoundingClientRect().bottom));
    out.page = sideways();
    // a key's letter stands in the middle of its badge
    out.keys = [...document.querySelectorAll(".legend .ki")].map((k) => {
      const range = document.createRange(); range.selectNodeContents(k);
      const t = range.getBoundingClientRect(), b = k.getBoundingClientRect();
      return { letter: k.textContent, off: [(t.left + t.right - b.left - b.right) / 2, (t.top + t.bottom - b.top - b.bottom) / 2] };
    });
  } catch (e) { out.error = String(e) + " | done: " + Object.keys(out); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""

# dms-document as Tab goes through it: the start; each stage, the names of its ways out left to right and top to bottom,
# then the automations on them, way by way; the stage no way leads to, last
DMS_ORDER = [
    "start", "do:start:from-review", "do:start:from-released", "do:start:from-retiring",   # and where else a document may enter
    "state:draft", "edge:send",
    "state:review", "edge:return", "edge:approve", "do:return:returned", "do:return:tell-author", "do:approve:first-number",
    "do:approve:publish", "do:approve:ask-trainees",
    "state:released", "edge:sent-back", "edge:proposed-retirement", "edge:revised", "edge:revision-asked",
    "do:revised:next-revision", "do:revision-asked:open-revision",
    "state:retiring", "do:keep:keep-draft", "edge:keep", "edge:supersede", "do:supersede:withdraw-training",
    "do:supersede:out-of-use", "do:supersede:tell-readers",
    "state:superseded", "state:discarded"]
SIZES = [(1440, 900, 1, 560), (390, 844, 0.8, 440)]  # the window, the zoom it opens at, the most the box is high


def read(hub, workflow, who, width, height):
    """The page of ``workflow``, as ``who`` is given it, and the workflow."""
    got = served(hub, f"/workflows/{workflow}", READ, width, height, who=who)
    assert got.get("error") is None, got.get("error")
    return got, json.loads(hub.workflow(workflow)[1]["source"])


def reads_in_order(got, flow):
    """Skip link; then by stage: the stage, the names of its ways out, the automations on those ways in their order."""
    stops = got["stops"]
    assert stops[0]["tag"] == "A" and stops[0]["name"] == "Skip the graph" and got["positive"] == 0
    names = [p["name"] for p in stops]
    assert all(names) and len(names) == len(set(names)), sorted({n for n in names if names.count(n) > 1})
    picked = [p for p in stops if p["pick"]]
    assert picked[0]["pick"] == "start" and picked[0]["name"] == "Where a record enters"
    edges = {e["id"]: e for e in flow["edge"]}
    labels = {s["id"]: s["label"] for s in flow["state"]}
    action = {(e["id"], a["id"]): a for e in flow["edge"] for a in e.get("do", [])}
    enters = [f"do:start:{a['id']}" for a in flow["start"].get("do", [])]  # read first, as written: what runs, and where else a record may enter
    assert [p["pick"] for p in picked[1:1 + len(enters)]] == enters
    assert all(", on the way a record enters" in p["name"] for p in picked[1:1 + len(enters)])
    stage, ways, names_at, last, seen = None, [], [], (-1, -1), []
    for p in picked[1 + len(enters):]:
        kind, *ids = p["pick"].split(":")
        rerouting = kind == "do" and set(action.get((ids[0], ids[1]), {})) >= {"when", "to"} and not {"action", "block"} & set(action[ids[0], ids[1]])
        if kind == "state":
            stage, ways, names_at, last = ids[0], [], [], (-1, -1)
            seen.append(p["pick"])
            continue
        edge = edges[ids[0]]
        assert edge["from"] == stage, (p["pick"], "read after", stage)
        a, b = labels[edge["from"]], labels[edge["to"]]
        ran = [i for i, x in enumerate(edge["do"][:[x["id"] for x in edge["do"]].index(ids[1])]) if {"action", "block"} & set(x)] if rerouting else []
        if ran:  # another state after an automation has run: read right after the automation its line leaves
            assert last == (ways.index(ids[0]), ran[-1]), (p["pick"], "not read after what it follows")
            seen.append(p["pick"])
            continue
        if kind == "edge" or rerouting:  # a name on a wire: left to right, then top to bottom
            assert last == (-1, -1), (p["pick"], "a way's name after the automations began")
            centre = ((p["at"][0] + p["at"][2]) / 2, (p["at"][1] + p["at"][3]) / 2)
            if names_at:
                x, y = names_at[-1]
                assert centre[0] > x + 2 or (abs(centre[0] - x) <= 2 and centre[1] > y), (p["pick"], centre, names_at)
            names_at.append(centre)
        if kind == "edge":
            ways.append(ids[0])
            assert f"{edge['label']}, from {a} to {b}" in p["name"], p["name"]
        elif not rerouting:
            here = (ways.index(ids[0]), [x["id"] for x in edge["do"]].index(ids[1]))
            assert here > last, (p["pick"], "out of the order of its ways")
            last = here
            assert p["name"].startswith("Automation: ") and p["name"].endswith(f", on {edge['label']} from {a}"), p["name"]
        seen.append(p["pick"])
    wanted = {f"state:{s['id']}" for s in flow["state"]} | {f"edge:{e}" for e in edges} | {f"do:{e}:{a}" for e, a in action}
    assert set(seen) == wanted and len(seen) == len(wanted)


def opens_readable_and_whole_at_the_left(got, zoom, most):
    left, top, right, bottom = got["view"]
    assert got["zoom"] == zoom and bottom - top <= most and got["page"] <= 0
    assert 10 <= min(c["at"][0] for c in got["cards"]) - left <= 30, "no box is cut at the left"


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width,height,zoom,most", SIZES)
def test_dms_document_is_read_stage_by_stage_and_opens_with_no_box_cut(monkeypatch, width, height, zoom, most):
    got, flow = read(station.org(monkeypatch), "dms-document", "sophie", width, height)
    reads_in_order(got, flow)
    opens_readable_and_whole_at_the_left(got, zoom, most)
    assert [p["pick"] for p in got["stops"] if p["pick"]] == DMS_ORDER
    names = {p["pick"]: p["name"] for p in got["stops"]}
    assert names["do:keep:keep-draft"].startswith(
        "Keep the draft, from Proposed for withdrawal to Draft instead of Released, on Keep it, when ")
    cards = {c["id"]: c for c in got["cards"]}
    # Discarded, which no way leads to and none leaves, stands under the flow and every wire, at its left
    alone, rest = cards["s:discarded"], [c for k, c in cards.items() if k != "s:discarded"]
    assert alone["at"][1] > max(c["at"][3] for c in rest) and alone["at"][1] > got["wires"]
    assert abs(alone["at"][0] - min(c["at"][0] for c in rest)) < 1
    # a stage with no work and no way out does not also say it waits
    assert alone["note"] == "finished" and alone["says"] == ["No work here"] == cards["s:superseded"]["says"]
    assert not [c for c in got["cards"] if c["note"] == "finished" and any("waits" in t for t in c["says"])]
    # the keys' letters
    assert {"T", "D", "A"} <= {k["letter"] for k in got["keys"]}
    assert all(abs(k["off"][0]) <= 1 and abs(k["off"][1]) <= 1.5 for k in got["keys"]), got["keys"]


def read_stage_by_stage(hub, workflow, who, width, height, zoom, most):
    """``workflow``'s page reads in order and opens whole at the left; each stop's name by what it picks."""
    got, flow = read(hub, workflow, who, width, height)
    reads_in_order(got, flow)
    opens_readable_and_whole_at_the_left(got, zoom, most)
    return {p["pick"]: p["name"] for p in got["stops"]}


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width,height,zoom,most", SIZES)
def test_a_large_workflow_is_read_stage_by_stage_with_every_stop_named_apart(monkeypatch, width, height, zoom, most):
    names = read_stage_by_stage(station.org(monkeypatch), "station-permit", "sophie", width, height, zoom, most)
    assert names["edge:withdraw"] == "Withdraw the application, from With the surveyor to Withdrawn; runs 3 automations on the way"
    assert names["do:start:no-form"].startswith("Wait for a permit form, to Permit form missing instead of Finding the permit form, on the way a record enters, when ")
    assert names["do:withdraw:withdraw-said"] == "Automation: Say why it was withdrawn, on Withdraw the application from With the surveyor"


@pytest.mark.integration   # a browser
def test_two_automations_that_would_go_by_one_name_are_told_apart(firm):  # noqa: F811
    source = firm.workflow("flows-trip")[1]["source"]
    assert '"Make a leg for each row"' in source
    twice = source.replace('"Make a leg for each row"', '"Tidy"').replace('"Clear the draft"', '"Tidy"')  # both changed
    firm.propose_workflow(firm.member("lee"), twice, "Twice the same")
    got = served(firm, "/workflows/flows-trip", TWICE, 1440, 900)
    assert got.get("error") is None, got.get("error")
    said = "Automation: Tidy, changed, on Make the legs and start from Reviewing legs"
    assert got["names"][:2] == [said, said + " (2)"]


TWICE = SCRIPT + """
(async () => {
  try {
    await until(() => [...document.querySelectorAll("[data-wf-view]")].filter((v) => v.querySelector(".wf-canvas .ng-node")).length === 2, "both graphs");
    const view = document.querySelectorAll("[data-wf-view]")[1];
    out.names = ["do:approved:make", "do:approved:clear"].map((k) => view.querySelector(`[data-pick="${k}"]`).getAttribute("aria-label"));
  } catch (e) { out.error = String(e); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""


# ---------------------------------------------------------------------------------- the editor's typed form for an action
ACTION_FORM = SCRIPT + """
const fire = (n, type) => n.dispatchEvent(new Event(type, { bubbles: true }));
(async () => {
  try {
    await until(() => document.querySelector("#wf-visual [data-pick=start]"), "the editor's graph");
    click(document.querySelector("#wf-visual [data-pick=start]"));
    const panel = document.getElementById("wf-panel");
    await until(() => [...panel.querySelectorAll("button")].find((b) => /Automation on the way in/.test(b.textContent)), "the start panel");
    click([...panel.querySelectorAll("button")].find((b) => /Automation on the way in/.test(b.textContent)));
    const form = () => panel.querySelector("[data-action-form]");
    await until(form, "the automation");
    out.first = { kind: form().dataset.actionForm, params: [...form().querySelectorAll("[data-param]")].map((l) => l.dataset.param) };
    // choose record.update: its declared parameters are the form
    const action = [...form().querySelectorAll("select")].find((s) => [...s.options].some((o) => o.value === "record.update"));
    action.value = "record.update"; fire(action, "change");
    await until(() => form().querySelector("[data-param=set]"), "the record.update form");
    out.update = { params: [...form().querySelectorAll("[data-param]")].map((l) => l.dataset.param), json: !!form().querySelector("textarea[aria-label='Parameters (JSON)']") };
    // fill set from the form: a name picked from the record's fields, and a value read from the run
    click([...form().querySelectorAll("[data-param=set] button")].find((b) => b.textContent === "+ Add"));
    const names = () => form().querySelectorAll("[data-param=set] input[aria-label=name]");
    await until(() => names().length === 1, "a row");
    out.keys = [...form().querySelectorAll("[data-param=set] datalist option")].map((o) => o.value);
    const key = names()[0]; key.value = out.keys[0]; fire(key, "change");
    await until(() => form().querySelector("[data-param=set] input[aria-label='value of " + out.keys[0] + "']"), "the renamed row");
    const val = form().querySelector("[data-param=set] input[aria-label='value of " + out.keys[0] + "']");
    val.value = "Planned: "; fire(val, "input");
    const ins = form().querySelector("[data-param=set] select[aria-label='Insert from the run']");
    out.refs = [...ins.options].map((o) => o.value);
    ins.value = "run.today"; fire(ins, "change");
    await wait(0);
    const refParam = form().querySelector("[data-param=ref] input"); refParam.value = "{{run.record}}"; fire(refParam, "input");
    // the JSON shows what the form wrote; a name the form does not know is kept when the JSON is edited and the form comes back
    click(form().querySelector("[data-params-toggle]"));
    await until(() => form().querySelector("textarea[aria-label='Parameters (JSON)']"), "the JSON");
    const box = form().querySelector("textarea[aria-label='Parameters (JSON)']");
    out.json = JSON.parse(box.value);
    const edited = Object.assign({}, out.json, { future_key: { kept: [1, 2] } });
    box.value = JSON.stringify(edited); fire(box, "input");
    click(form().querySelector("[data-params-toggle]"));
    await until(() => form().querySelector("[data-param=set]"), "the form again");
    out.kept = form().textContent;
    out.back = { set: [...form().querySelectorAll("[data-param=set] input[aria-label='value of " + out.keys[0] + "']")].map((i) => i.value) };
    // saved: what the page sends is the model with every one of them
    const sent = document.querySelector("#wf-propose");
    sent.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));  // the page's own handler writes the model into the form
    out.model = JSON.parse(sent.querySelector("input[name=model]").value);
    out.params = out.model.start.do[out.model.start.do.length - 1].params;
  } catch (e) { out.error = String(e) + " | done: " + Object.keys(out); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""


@pytest.mark.integration   # a browser
def test_an_action_s_settings_are_a_typed_form_that_writes_the_params_and_keeps_what_it_does_not_know(firm):  # noqa: F811
    got = served(firm, "/workflows/flows-trip/edit", ACTION_FORM, 1440, 900)
    assert got.get("error") is None, got.get("error")
    assert got["first"]["kind"] == "typed" and "to" in got["first"]["params"]          # message.send, declared
    assert got["update"]["params"] == ["ref", "set", "increment", "decrement", "append", "by_signature"]
    assert not got["update"]["json"]
    assert got["keys"] and all(isinstance(k, str) for k in got["keys"])                  # the record's fields to pick from
    assert {"run.record", "run.today"} <= set(got["refs"]) and any(r.startswith("record.") for r in got["refs"]) and any(r.endswith(".outcome") for r in got["refs"])
    key = got["keys"][0]
    assert got["json"] == {"set": {key: "Planned: {{run.today}}"}, "ref": "{{run.record}}"} or got["json"] == {"ref": "{{run.record}}", "set": {key: "Planned: {{run.today}}"}}
    assert "future_key" in got["kept"] and got["back"]["set"] == ["Planned: {{run.today}}"]
    assert got["params"] == {"set": {key: "Planned: {{run.today}}"}, "ref": "{{run.record}}", "future_key": {"kept": [1, 2]}}


# ------------------------------------------------------------------------- the form changes nothing that is not typed over
KEEPING = SCRIPT + """
const fire = (n, type) => n.dispatchEvent(new Event(type, { bubbles: true }));
(async () => {
  try {
    await until(() => document.querySelector("#wf-visual [data-pick=start]"), "the editor's graph");
    click(document.querySelector("#wf-visual [data-pick=start]"));
    const panel = document.getElementById("wf-panel");
    await until(() => [...panel.querySelectorAll("button")].find((b) => /Automation on the way in/.test(b.textContent)), "the start panel");
    click([...panel.querySelectorAll("button")].find((b) => /Automation on the way in/.test(b.textContent)));
    const form = () => panel.querySelector("[data-action-form]");
    await until(form, "the automation");
    const choose = async (id, ready) => {
      const action = [...form().querySelectorAll("select")].find((s) => [...s.options].some((o) => o.value === id));
      action.value = id; fire(action, "change");
      await until(() => form() && ready(), id);
    };
    const jsonBox = () => form().querySelector("textarea[aria-label='Parameters (JSON)']");
    const toggle = () => click(form().querySelector("[data-params-toggle]"));
    const write = async (params) => { toggle(); await until(jsonBox, "the JSON"); jsonBox().value = JSON.stringify(params); fire(jsonBox(), "input"); };
    await choose("record.update", () => form().querySelector("[data-param=set]"));
    const given = { set: { title: "kept", nested: { a: 1 }, nul: null, num: 5, flag: true, list: [1, "a"], text5: "5" },
      append: { x: [{ y: 2 }] }, increment: 3 };
    await write(given);
    toggle(); await until(() => form().querySelector("[data-param=set] input"), "the form");
    for (const i of form().querySelectorAll("input[aria-label^='value of']")) { i.focus(); fire(i, "input"); fire(i, "change"); }
    toggle(); await until(jsonBox, "the JSON again");
    out.untouched = JSON.parse(jsonBox().value);
    // typed over, a value stays of its kind
    toggle(); await until(() => form().querySelector("[data-param=set] input"), "the form");
    const type = (key, text) => { const i = form().querySelector("[data-param=set] input[aria-label='value of " + key + "']"); i.value = text; fire(i, "input"); };
    type("num", "7"); type("nested", '{"a":2}'); type("flag", "false"); type("text5", "6"); type("nul", "{{run.record}}");
    toggle(); await until(jsonBox, "the JSON again");
    out.typed = JSON.parse(jsonBox().value).set;
    // bad JSON is not dropped by going back to the form
    jsonBox().value = "{ not json"; fire(jsonBox(), "input"); toggle();
    out.stayed = !!jsonBox() && /Put the JSON right/.test(form().textContent);
    jsonBox().value = "{}"; fire(jsonBox(), "input"); toggle();
    await until(() => form().querySelector("[data-param=set]"), "the form");
    // a number where a table goes is shown, and a yes/no holding a placeholder is shown
    await write({ set: 4 }); toggle(); await until(() => form().querySelector("[data-param=set]"), "the form");
    out.number = form().querySelector("[data-param=set] textarea").value;
    // a list box takes a bare placeholder
    await choose("notice.send", () => form().querySelector("[data-param=to]"));
    const to = form().querySelector("[data-param=to] textarea");
    to.value = "{{run.record}}"; fire(to, "input");
    out.toInsert = !!form().querySelector("[data-param=to] select[aria-label='Insert from the run']");
    out.toBad = to.classList.contains("bad-json");
    toggle(); await until(jsonBox, "the JSON");
    out.to = JSON.parse(jsonBox().value).to;
    toggle(); await until(() => form().querySelector("[data-param=to]"), "the form");
    await choose("workflow.start", () => form().querySelector("[data-param=optional]"));
    await write({ optional: "{{run.today}}" }); toggle(); await until(() => form().querySelector("[data-param=optional]"), "the form");
    out.optional = form().querySelector("[data-param=optional] select").value;
    // data takes its names from the type the step names, not from the run's record
    await choose("record.create", () => form().querySelector("[data-param=data]"));
    const typed = form().querySelector("[data-param=type] input"); typed.value = "Leg"; fire(typed, "input"); fire(typed, "change");
    await until(() => form().querySelector("[data-param=data] datalist"), "the names");
    out.dataKeys = [...form().querySelectorAll("[data-param=data] datalist option")].map((o) => o.value);
    // text held for a number or yes/no field stays text while it is not typed over
    await write({ type: "Leg", data: { days: "3", walked: "true" } }); toggle(); await until(() => form().querySelector("[data-param=data] input"), "the data rows");
    for (const i of form().querySelectorAll("[data-param=data] input[aria-label^='value of']")) fire(i, "input");
    toggle(); await until(jsonBox, "the JSON"); out.held = JSON.parse(jsonBox().value).data;
    toggle(); await until(() => form().querySelector("[data-param=data]"), "the form");
    // an action that keeps any name (context.set) has the JSON box
    await choose("context.set", () => jsonBox());
    out.context = { json: !!jsonBox(), form: !!form().querySelector("[data-param]"), toggle: !!form().querySelector("[data-params-toggle]") };
  } catch (e) { out.error = String(e) + " | done: " + Object.keys(out); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""


@pytest.mark.integration   # a browser
def test_the_form_changes_no_value_it_was_not_typed_over_and_types_one_as_it_was(firm):  # noqa: F811
    got = served(firm, "/workflows/flows-trip/edit", KEEPING, 1440, 900)
    assert got.get("error") is None, got.get("error")
    set_ = {"title": "kept", "nested": {"a": 1}, "nul": None, "num": 5, "flag": True, "list": [1, "a"], "text5": "5"}
    assert got["untouched"] == {"set": set_, "append": {"x": [{"y": 2}]}, "increment": 3}
    assert got["untouched"]["set"]["num"] is not True and type(got["untouched"]["set"]["num"]) is int
    assert got["typed"] == {**set_, "num": 7, "nested": {"a": 2}, "flag": False, "text5": "6", "nul": "{{run.record}}"}
    assert got["stayed"]
    assert got["number"] == "4"
    assert got["toInsert"] and not got["toBad"] and got["to"] == "{{run.record}}"
    assert got["optional"] == "{{run.today}}"
    leg = {f["path"] for f in firm.record_type("Leg").fields}
    trip = {f["path"] for f in firm.record_type("Trip").fields}
    assert got["dataKeys"] and set(got["dataKeys"]) <= leg and set(got["dataKeys"]) != trip
    assert got["held"] == {"days": "3", "walked": "true"}
    assert got["context"] == {"json": True, "form": False, "toggle": False}


# ------------------------------------------------------------------------- a person's work: when it is due, who gets it
DUE = SCRIPT + """
const out = {};
const fire = (n, type) => n.dispatchEvent(new Event(type, { bubbles: true }));
(async () => {
  try {
    await until(() => document.querySelector("#wf-visual .ng-node"), "the editor's graph");
    const panel = document.getElementById("wf-panel"), form = document.querySelector("#wf-propose");
    const sent = () => { delete form.dataset.sending;  // the page lets a form be sent once: ask it again
      form.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
      return JSON.parse(form.querySelector("input[name=model]").value); };
    const work = (id) => sent().state.flatMap((s) => s.work || []).find((w) => w.id === id);
    const open = async (title) => {
      click(document.querySelector(`#wf-visual [aria-label^="Task: ${title}"]`));  // its name may say it has a problem
      await until(() => [...panel.querySelectorAll("input")].some((i) => i.value === title), title);
    };
    const set = (name) => [...panel.querySelectorAll("fieldset")].find((f) => f.querySelector("legend").textContent === name);
    const control = (words) => [...panel.querySelectorAll("label")].find((l) => l.firstChild.textContent === words).querySelector("input, select");
    const pick = (words, v) => { const s = control(words); s.value = v; fire(s, "change"); };
    const type = (words, v) => { const i = control(words); i.value = v; fire(i, "input"); };
    const insert = (words, v) => { const s = panel.querySelector(`select[aria-label='${words}']`); s.value = v; fire(s, "change"); };
    const options = (s) => [...s.options].map((o) => o.value);
    const shown = () => Object.fromEntries(["Give it to", "Or offer first, in order", "Due", "Priority", "When it is overdue, tell"]
      .map((w) => [w, control(w).value]));
    await open("Draft the legs of the trip");
    out.sets = [!!set("Who gets it"), !!set("When it is due")];
    out.first = shown();
    out.people = options(control("Give it to"));
    out.dates = options(panel.querySelector("select[aria-label='Use a date from the run']"));
    out.before = work("draft");
    insert("Use a date from the run", "run.today");
    pick("Priority", "urgent"); pick("Give it to", "{{record.assignee}}");
    pick("An agent's work that comes back goes to", "guide");
    out.written = work("draft");
    // emptied, each control takes its key away
    type("Due", ""); pick("Priority", ""); pick("When it is overdue, tell", ""); pick("Give it to", "");
    pick("An agent's work that comes back goes to", "");
    insert("Add a person to offer", "mover"); insert("Add a person to offer", "record.reporter");
    out.offered = work("draft").default_to;
    type("Or offer first, in order", "");
    out.cleared = work("draft");
    // what the form does not offer is shown as it is written, and nothing but what is touched changes
    const tab = (t) => click(document.querySelector(`.ed-tabs [data-tab=${t}]`));
    tab("toml");
    const box = document.querySelector("#wf-toml");
    await until(() => !document.querySelector("#wf-text").hidden && box.value, "the text");
    const doc = JSON.parse(box.value);
    const odd = { due: "{{input.begins + 1y}} - 2d", priority: "high", escalate_to: "nobody", assign_to: "someone-by-id",
      default_to: "mover", people_role: "nobody" };
    Object.assign(doc.state.flatMap((s) => s.work || []).find((w) => w.id === "draft"), odd);
    doc.input = [{ name: "begins", type: "date", label: "Begins" }, { name: "helper", type: "member", label: "Helper" },
      { name: "crew", type: "member", label: "Crew", list: true }];
    box.value = JSON.stringify(doc); fire(box, "input"); tab("visual");
    await until(() => !document.querySelector("#wf-visual").hidden, "the diagram");
    await open("Draft the legs of the trip");
    out.odd = shown();
    out.later = { people: options(control("Give it to")), dates: options(panel.querySelector("select[aria-label='Use a date from the run']")) };
    type("Title", "Draft the legs");
    out.kept = work("draft");
    await until(() => /priority is normal or urgent/.test(document.querySelector("#wf-status").textContent), "the check");
    // a decision has the same controls, but none for an agent's work coming back
    pick("Kind", "gate");
    await until(() => set("Decision and signature"), "the decision");
    out.gate = { sets: [!!set("Who gets it"), !!set("When it is due")], back: /comes back/.test(panel.textContent) };
    pick("Priority", "urgent"); type("Due", "2d"); pick("Give it to", "{{run.started_by}}");
    out.gateWork = work("draft");
  } catch (e) { out.error = String(e) + " | done: " + Object.keys(out); }
  return out;
})();
"""


@contextlib.contextmanager
def editing(hub, wid):
    """``wid``'s editor open for Lee in a tab of its own, from a running app: what it asks of the hub (the live check,
    a proposal) is answered, and its keys are real ones."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}/workflows/{wid}/edit", cookie=("nova_as", "lee"),
                        window=(1440, 900)) as tab:
            yield tab
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.integration   # a browser
def test_the_due_date_and_assignee_controls_write_their_keys_and_keep_what_they_do_not_offer(firm):  # noqa: F811
    with editing(firm, "flows-trip") as (_, _, run):
        got = run(DUE)
    assert got.get("error") is None, got.get("error")
    assert got["sets"] == [True, True]
    assert got["first"]["Due"] == "1d" and got["first"]["When it is overdue, tell"] == "trip-lead"
    assert {"{{run.started_by}}", "{{record.assignee}}", "{{record.reporter}}"} <= set(got["people"])
    assert got["dates"] == ["", "run.today"]          # a trip holds no date; what the starter gives is offered by type
    assert got["later"]["dates"] == ["", "run.today", "input.begins"]
    assert "{{input.helper}}" in got["later"]["people"] and "{{input.begins}}" not in got["later"]["people"]
    assert "{{input.crew}}" not in got["later"]["people"]                  # a list of people names no one person
    keys = ("due", "priority", "escalate_to", "assign_to", "default_to", "people_role")
    mine = lambda w: {k: w[k] for k in keys if k in w and w[k] != ""}  # noqa: E731 - "" is left out of the text
    assert mine(got["before"]) == {"due": "1d", "escalate_to": "trip-lead", "people_role": "trip-lead"}
    assert mine(got["written"]) == {"due": "{{run.today}}", "priority": "urgent", "escalate_to": "trip-lead",
                                    "assign_to": "{{record.assignee}}", "people_role": "guide"}
    assert got["offered"] == ["mover", "{{record.reporter}}"]
    assert mine(got["cleared"]) == {}
    odd = {"due": "{{input.begins + 1y}} - 2d", "priority": "high", "escalate_to": "nobody",
           "assign_to": "someone-by-id", "default_to": "mover", "people_role": "nobody"}
    assert list(got["odd"].values()) == ["someone-by-id", "mover", "{{input.begins + 1y}} - 2d", "high", "nobody"]
    assert mine(got["kept"]) == odd
    assert got["gate"] == {"sets": [True, True], "back": False}
    assert {k: got["gateWork"][k] for k in ("due", "priority", "assign_to")} == {
        "due": "2d", "priority": "urgent", "assign_to": "{{run.started_by}}"}


KEYS = {"Tab": 9, "Enter": 13, "ArrowDown": 40}


@pytest.mark.integration   # a browser
def test_a_due_date_and_an_assignee_are_set_by_keyboard_and_the_workflow_is_proposed(firm):  # noqa: F811
    had = len(firm.versions("flows-trip"))
    with editing(firm, "flows-trip") as (chrome, tab, run):
        def wait(cond):
            run("new Promise((go) => { const look = () => { if (" + cond + ") go(true); else setTimeout(look, 20); };"
                " look(); })")

        def press(key):
            for kind in ("keyDown", "keyUp"):
                chrome.call("Input.dispatchKeyEvent", {"type": kind, "key": key, "code": key,
                                                       "windowsVirtualKeyCode": KEYS[key],
                                                       **({"text": "\r"} if key == "Enter" else {})}, tab)

        def tab_to(cond):
            for _ in range(80):
                press("Tab")
                if run(f"(() => {{ const at = document.activeElement; return !!({cond}); }})()"):
                    return
            pytest.fail("Tab never reached " + cond)

        def write(text):
            chrome.call("Input.insertText", {"text": text}, tab)

        labelled = "at.closest('label') && at.closest('label').firstChild.textContent === "
        wait("document.querySelector('#wf-visual .ng-node')")
        run("document.querySelector('#wf-visual [aria-label=\"Task: Keep, change or drop the drafted legs\"]').focus()")
        press("Enter")
        run("document.querySelector('#wf-panel h2 button').focus()")
        tab_to(labelled + "'Give it to'")
        press("ArrowDown")                                      # the next in the list, after "the record: ..."
        chosen = run("document.activeElement.value")
        tab_to(labelled + "'Due'")
        run("document.activeElement.select()")
        write("{{run.today}} + 2d")
        wait("/Nova accepts this workflow/.test(document.querySelector('#wf-status').textContent)")
        tab_to("at.getAttribute('aria-label') === 'What changes, and why'")
        write("due before the trip begins")
        press("Enter")
        chrome.event("Page.loadEventFired")                     # the proposal is sent, and its page is shown
    assert len(firm.versions("flows-trip")) == had + 1
    proposed = firm.versions("flows-trip")[0]
    work = parse(proposed["source"]).step("review")
    assert proposed["status"] == "proposed" and work.due == "{{run.today}} + 2d"
    assert work.assign_to == chosen and chosen.startswith("{{") and chosen != "{{record.reporter}}"
