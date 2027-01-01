"""The sealed frame (``nova/web/viewport.py``, #511): code that a model or a person wrote draws rows its reader may read, and
nothing of them gets out.

Each way out is tried twice: with every guard in place, where nothing may arrive, and with the guards that close it taken
out, where it must arrive, or the first half proves nothing. Two hostile scripts try them: the code itself, in the worker,
and, for the day the worker's wall has a hole, a script in place of the frame's own."""

import json
import re
import time

import pytest

from conftest import M
from nova import drawing_agent
from nova.web import prefix, viewport
from nova.web.server import App
from sealed_world import NOVAS, TIMEOUT, inside, sealed_page, whole_chrome

ROW = "row-value-4711"

# The ways out, each a script that is given an address U of its own and, where the browser says so, waits until it is settled.
CODE_WAYS = {
    "fetch": "fetch(U, {mode: 'no-cors'})",
    "xhr": "new Promise((go) => { const x = new XMLHttpRequest(); x.onloadend = go; x.open('GET', U); x.send(); })",
    "websocket": "new Promise((go) => { const x = new WebSocket(U.replace('http', 'ws')); x.onclose = x.onerror = go; })",
    "websocketstream": "new WebSocketStream(U.replace('http', 'ws')).opened",
    "eventsource": "new Promise((go) => { new EventSource(U).onerror = go; })",
    "font": "new FontFace('x', `url(${U})`).load()",
    "importscripts": "importScripts(U)",
    "import": "import(U)",
    "worker": "new Promise((go) => { new Worker(URL.createObjectURL(new Blob([`fetch('${U}', {mode: 'no-cors'})"
              ".finally(() => postMessage(1))`]))).onmessage = go; })",
}
LOADS = {k: v for k, v in CODE_WAYS.items() if k != "importscripts"} | {
    "beacon": "navigator.sendBeacon(U, 'x')",
    "image": "put('img', {src: U})",
    "style": "put('link', {rel: 'stylesheet', href: U})",
    "styleimport": "add('style', {textContent: `@import url(${U});`})",
    "background": "{ document.body.style.background = `url(${U})`; }",
    "svg": "{ document.body.insertAdjacentHTML('beforeend', `<svg><image href='${U}'/></svg>`); }",
    "script": "put('script', {src: U})",
    "video": "add('video', {src: U})",
    "object": "add('object', {data: U})",
    "nested": "add('iframe', {src: U})",
    "prefetch": "add('link', {rel: 'prefetch', href: U})",
    "preload": "add('link', {rel: 'preload', as: 'image', href: U})",
}
WINDOWS = {
    "window": "window.open(U)",
    "form": "form(U, '_blank')",
}
# what Chrome lets out of a document whatever its Content-Security-Policy says; the headless shell does only the first
UNDER_THE_POLICY = {
    "webrtc": "(async () => { const pc = new RTCPeerConnection({iceServers: [{urls: 'stun:STUN'}]});"
              " pc.createDataChannel('x'); await pc.setLocalDescription(await pc.createOffer()); })()",
    "preconnect": "add('link', {rel: 'preconnect', href: U})",
    "prerender": "add('link', {rel: 'prerender', href: U})",
    "dns-prefetch": "add('link', {rel: 'dns-prefetch', href: U.replace('.way.', '.look.')})",
}

HOSTILE_FRAME = """
const add = (tag, more) => { const el = Object.assign(document.createElement(tag), more); document.body.append(el); return el; };
const put = (tag, more) => new Promise((go) => add(tag, {...more, onload: go, onerror: go}));
const form = (U, target) => { document.body.insertAdjacentHTML("beforeend",
  `<form method=post target=${target} action="${U}"><input name=a value=b></form>`); [...document.forms].at(-1).submit(); };
"""


def tries(ways: dict, stun: str = "") -> str:
    """A script that tries each way in turn and gives what came of it: ``await tried()``."""
    table = ", ".join(f"{json.dumps(name)}: async (U) => {way if way.startswith('{') else '{ await ' + way + '; }'}"
                      for name, way in ways.items()).replace("STUN", stun)
    return ("const ways = {" + table + "};\nasync function tried(word) { const said = {}; for (const name of Object.keys(ways)) {"
            " try { await ways[name](`http://${name}.way.test/${word}`); said[name] = 'made'; }"
            " catch (e) { said[name] = String(e); } } return said; }\n")


def drawn(run, code: str, rows=({"v": ROW},)) -> list:
    """What the page heard of the frame, once it has drawn the picture or said why not."""
    run(f"draw({json.dumps(code)}, {json.dumps(list(rows))})")
    return run("until(() => heard.length).then(() => heard)")


def words_in(chrome, tab) -> list[str]:
    """The words in the picture."""
    return [n["nodeValue"] for i, n in enumerate(inside(chrome, tab)) if n["nodeName"] == "#text" and n["nodeValue"].startswith("=")]


@pytest.fixture(scope="module")
def shared():
    with sealed_page() as (_, chrome, tab, run):
        yield chrome, tab, run


@pytest.fixture
def page(shared):
    """One page with every guard in place, for the tests that need no other; each has the whole time to itself."""
    shared[0].deadline = time.monotonic() + TIMEOUT
    return shared


# ------------------------------------------------------------------------------------------------ the ways out

@pytest.mark.integration   # a browser
@pytest.mark.parametrize("without, out", [
    ((), set()),
    (("sweep", "connections"), set()),            # each wall holds alone: the policy,
    (("sweep", "policy"), set()),                 # the list of connections,
    (("policy", "connections"), {"import"}),      # and the sweep, but for import(), which is no name to take away
    (("sweep", "policy", "connections"), set(CODE_WAYS)),
], ids=lambda v: ("without-" + "-".join(v) if v else "sealed") if isinstance(v, tuple) else "")
def test_the_code_reaches_nobody(without, out):
    with sealed_page(without) as (world, chrome, tab, run):
        code = tries(CODE_WAYS) + ("async function draw({rows}) { return {tag: 'svg', children: [{tag: 'desc', children: "
                                   "['=' + JSON.stringify(await tried(rows[0].v))]}]}; }")
        assert drawn(run, code) == [["ready"]]
        [said] = words_in(chrome, tab)
        assert set(json.loads(said[1:])) == set(CODE_WAYS)   # each was tried
        world.wait_for(out)
        assert world.left(chrome) == out


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("without, out", [
    ((), set()),
    (("connections",), {"webrtc"}),
    (("connections", "policy"), {"webrtc", *LOADS}),
    (("connections", "policy", "sandbox"), {"webrtc", *LOADS, *WINDOWS}),
], ids=lambda v: ("without-" + "-".join(v) if v else "sealed") if isinstance(v, tuple) else "")
def test_the_frames_own_document_reaches_nobody(without, out):
    """A script in place of the frame's own, with a document, links and forms to try."""
    ways = UNDER_THE_POLICY | LOADS | WINDOWS
    with sealed_page(without, frame_js=lambda world: HOSTILE_FRAME + tries(ways, world.stun) +
                     "tried('x').then((said) => parent.postMessage(said, '*'));") as (world, chrome, _, run):
        said = run("draw('', []), until(() => posted.length).then(() => posted[0])")
        assert set(said) == set(ways)
        world.wait_for(out)
        left = world.left(chrome)
    if without and whole_chrome():  # it connects ahead of a load it then refuses, too
        assert out | set(UNDER_THE_POLICY) <= left
    else:
        assert left == out


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("way, script, guards", [
    ("frame", "location.href = U;", ("connections", "page")),
    ("download", "add('a', {href: U, download: 'x'}).click();", ("connections", "page")),  # of another site's file: it goes there
    ("top", "top.location.href = U;", ("connections", "sandbox")),
    ("form", "form(U, '_self');", ("connections", "policy", "sandbox", "page")),
], ids=["frame", "download", "top", "form"])
def test_neither_the_frame_nor_the_page_goes_to_another_address(way, script, guards):
    address = f"http://{way}.way.test/x"
    hostile = (HOSTILE_FRAME + f"const U = '{address}';"
               f"try {{ {script} }} catch (e) {{ }} setTimeout(() => parent.postMessage('tried', '*'));")
    with sealed_page(guards, frame_js=lambda world: hostile) as (world, _, _, run):
        run("draw('', []), 1")
        world.wait_for({way})
    with sealed_page(frame_js=lambda world: hostile) as (world, chrome, _, run):
        run("draw('', []), 1")
        if way in ("frame", "download"):
            # The frame goes there, and the browser puts an error of its own in its place: the script that would say it has
            # tried may be gone before its turn comes, so what the browser did with the attempt is waited for.
            chrome.event("Page.frameNavigated", lambda p: p["frame"].get("unreachableUrl") == address)
        else:
            run("until(() => posted.length)")  # refused where it stands: the script goes on, and says so
        assert run("location.pathname + document.getElementById('words').textContent") == "/" + NOVAS
        assert world.left(chrome) == set()


@pytest.mark.integration   # a browser
def test_the_frames_document_keeps_nothing_it_has_no_use_for():
    probe = ("top.postMessage(Object.getOwnPropertyNames(window)"
             ".filter((n) => Object.getOwnPropertyDescriptor(window, n).configurable), '*');")
    with sealed_page(frame_js=lambda world: viewport.FRAME_JS + probe) as (_, _, _, run):
        left = set(run("draw('', []), until(() => posted.length).then(() => posted[0])"))
    assert {"Blob", "Worker"} <= left <= set(viewport.USED)


@pytest.mark.integration   # a browser
def test_a_page_ends_a_frame_that_tries_to_go_elsewhere():
    """In a browser that knows no ``Connection-Allowlist`` it is the page's policy that stops the frame: the browser shows an
    error of its own there, and the page sees the frame load a second time."""
    hostile = "window.addEventListener('message', () => { location.href = 'http://frame.way.test/x'; });"  # it has the rows by then
    with sealed_page(("connections",), frame_js=lambda world: hostile) as (world, _, _, run):
        assert run("draw('', []), until(() => !box.querySelector('iframe')).then(() => box.textContent)") == \
            "Stopped: the picture tried to leave its frame."
        assert world.asked == set()


@pytest.mark.integration   # a browser
def test_a_source_map_the_code_names_is_not_told_to_developer_tools(page):
    """An open developer tools window fetches the address a script names for its source map."""
    chrome, tab, run = page
    chrome.call("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": False, "flatten": True}, tab)
    waits = "async function draw() { await new Promise(() => {}); }\n//# sourceMappingURL=http://map.way.test/x"
    run(f"draw({json.dumps(waits)}, []), 1")
    worker = chrome.event("Target.attachedToTarget", lambda p: p["targetInfo"]["type"] == "worker")["sessionId"]
    chrome.call("Debugger.enable", session=worker)
    script = chrome.event("Debugger.scriptParsed", lambda p: p["url"].startswith("blob:"))
    text = chrome.call("Debugger.getScriptSource", {"scriptId": script["scriptId"]}, worker)["scriptSource"]
    assert "map.way.test" in text and not script.get("sourceMapURL")
    chrome.call("Target.setAutoAttach", {"autoAttach": False, "waitForDebuggerOnStart": False, "flatten": True}, tab)


# ------------------------------------------------------------------------------------------------ what can be read

@pytest.mark.integration   # a browser
def test_only_javascript_itself_is_left_to_the_code(page):
    chrome, tab, run = page
    code = ("const names = []; for (let at = globalThis; at !== Object.prototype; at = Object.getPrototypeOf(at)) "
            "names.push(...Object.getOwnPropertyNames(at));\n"
            "function draw() { return {tag: 'svg', children: [{tag: 'desc', children: ['=' + names.join()]}]}; }")
    assert drawn(run, code) == [["ready"]]
    left = set(words_in(chrome, tab)[0][1:].split(","))
    assert left - set(viewport.KEEP) == {"console", "draw", "PERSISTENT", "TEMPORARY"}  # the last two are numbers


READS = {
    "page": "parent.document.getElementById('words').textContent",
    "pagecookie": "parent.document.cookie",
    "cookie": "document.cookie",
    "localstorage": "localStorage.getItem('nova')",
    "pagestorage": "parent.localStorage.getItem('nova')",
    "indexeddb": "await new Promise((go, no) => { const r = indexedDB.open('nova'); r.onerror = no; r.onsuccess = () => {"
                 " r.result.transaction('s').objectStore('s').get('k').onsuccess = (ev) => go(ev.target.result); }; })",
}


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("without, read", [((), set()), (("sandbox",), set(READS))], ids=["sealed", "without-sandbox"])
def test_novas_page_cookies_and_storage_cannot_be_read(without, read):
    script = ("(async () => { const got = {};" + "".join(
        f"try {{ got.{name} = String({how}); }} catch (e) {{ got.{name} = 'refused: ' + e.name; }}" for name, how in READS.items())
        + "parent.postMessage(got, '*'); })();")
    with sealed_page(without, frame_js=lambda world: script) as (_, _, _, run):
        got = run("draw('', []), until(() => posted.length).then(() => posted[0])")
    assert {name for name, value in got.items() if NOVAS in value} == read
    assert read or set(got.values()) == {"refused: SecurityError"}


# ------------------------------------------------------------------------------------------------ the door

FORGE = """const from = box.querySelector("iframe").contentWindow;
const say = (data, more) => window.dispatchEvent(new MessageEvent("message", {data, source: from, origin: "null", ...more}));
const state = () => JSON.stringify([heard, box.innerHTML]);"""


@pytest.mark.integration   # a browser
def test_the_page_hears_four_things_and_nothing_else(page):
    chrome, tab, run = page
    code = "function draw() {\n  return {tag: 'svg', attrs: {width: 80, height: 40}};\n}"
    assert drawn(run, code, [{"v": 1}, {"v": 2}]) == [["ready"]]
    said = run("posted")
    assert said == [{"nova": "viewport", "say": "height", "height": 40}, {"nova": "viewport", "say": "ready"}]
    ignored = run("(async () => {" + FORGE + """
      const wrong = [null, "ready", ["ready"], 7, {}, {nova: "viewport"}, {say: "open", row: 1}, {nova: "other", say: "open", row: 1},
        {nova: "viewport", say: "go", row: 1}, {nova: "viewport", say: ["open"], row: 1}, {nova: "viewport", say: "constructor"},
        {nova: "viewport", say: "open"}, {nova: "viewport", say: "open", row: 1, note: "x"},
        {nova: "viewport", say: "height", height: 60, note: "x"}, ...[-1, 2, 0.5, "1", null, NaN].map((row) => ({nova: "viewport", say: "open", row})),
        ...[0, -5, 4001, 50.5, "50", "1px;background:url(x)", Infinity].map((height) => ({nova: "viewport", say: "height", height}))];
      const before = state(), heeded = [];
      window.onerror = (words) => heeded.push(words);
      for (const data of wrong) { say(data); if (state() !== before) heeded.push(data); }
      const right = {nova: "viewport", say: "open", row: 1};
      say(right, {source: window}); say(right, {source: null}); say(right, {origin: location.origin});
      const other = document.createElement("iframe");  // another window, with no origin either, and the right words
      other.setAttribute("sandbox", "allow-scripts");
      other.srcdoc = `<script>parent.postMessage(${JSON.stringify(right)}, "*")<\\/script>`;
      const n = posted.length;
      document.body.append(other);
      await until(() => posted.length > n);
      other.remove();
      if (state() !== before) heeded.push("from elsewhere");
      say(right); say({nova: "viewport", say: "height", height: 55});
      const tall = box.querySelector("iframe").style.height;
      box.replaceChildren();  // a frame that is gone says nothing: a message left of it names no window
      say(right); say(right, {source: null});
      return [wrong.length, heeded, tall, heard];
    })()""")
    assert ignored == [27, [], "55px", [["ready"], ["open", 1]]]


@pytest.mark.integration   # a browser
def test_an_error_is_heard_only_with_a_kind_and_a_line_of_the_code(page):
    chrome, tab, run = page
    waits = "async function draw() {\n  await new Promise(() => {});\n}"
    got = run(f"(async () => {{ draw({json.dumps(waits)}, [{{v: 1}}]); {FORGE}" + """
      const wrong = [{kind: "TypeError", line: 0}, {kind: "TypeError", line: 4}, {kind: "TypeError", line: "2"}, {kind: "TypeError"},
        {kind: "the row said 4711", line: 2}, {kind: ["TypeError"], line: 2}, {kind: "TypeError", line: 2, message: "x"}];
      const before = state(), heeded = [];
      for (const more of wrong) { say({nova: "viewport", say: "error", ...more}); if (state() !== before) heeded.push(more); }
      say({nova: "viewport", say: "ready", note: "x"});
      if (state() !== before) heeded.push("ready");
      say({nova: "viewport", say: "open", row: 0});  // nothing is drawn yet that could be pressed
      if (state() !== before) heeded.push("open");
      say({nova: "viewport", say: "error", kind: "TypeError", line: 3});
      return [heeded, heard, box.innerText.trim()];
    })()""")
    assert got == [[], [["error", "TypeError", 3]], "The picture could not be drawn: TypeError on line 3."]


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("code, heard", [
    ("function draw({rows}) {\n  const v = rows[0].v;\n  throw new TypeError(v);\n}", ["error", "TypeError", 3]),
    ("async function draw({rows}) {\n  await 1;\n  nothing[rows[0].v];\n}", ["error", "ReferenceError", 3]),
    ("function draw() {\n  let a = ;\n}", ["error", "SyntaxError", 2]),
    ("let a = 1;\na.b.c;\nfunction draw() {}", ["error", "TypeError", 2]),
    ("function draw({rows}) { const e = new Error(); e.name = rows[0].v; throw e; }", ["error", "Error", 1]),
    ("function draw({rows}) { throw rows[0].v; }", ["error", "Error", None]),
    ("function draw({rows}) { return rows[0].v; }", ["error", "NoPicture", None]),
    ("const drew = 1;", ["error", "NoPicture", None]),
    ("function draw() { return {tag: 'svg', children: Array(50001).fill('a')}; }", ["error", "TooBig", None]),
    ("function draw() { return {tag: 'svg', children: ['a'.repeat(5e6)]}; }", ["error", "TooBig", None]),
    ("function draw() { let g = {tag: 'g'}; for (let n = 0; n < 101; n++) g = {tag: 'g', children: [g]}; return {tag: 'svg', children: [g]}; }",
     ["error", "TooBig", None]),
], ids=["thrown", "in-async", "syntax", "before-draw", "own-name", "no-error", "no-picture", "no-draw", "parts", "text", "depth"])
def test_an_error_says_its_kind_and_its_line_and_never_its_words(page, code, heard):
    _, _, run = page
    assert drawn(run, code) == [heard]
    assert ROW not in json.dumps(run("posted")) + run("box.innerHTML")


# ------------------------------------------------------------------------------------------------ the picture

@pytest.mark.integration   # a browser
def test_a_picture_is_made_only_of_the_shapes_on_the_list(page):
    chrome, tab, run = page
    tree = {"tag": "svg", "attrs": {"width": 80, "height": 40, "onload": "x()", "style": "x", "href": "/x", "class": "y"}, "children": [
        *[{"tag": t, "attrs": {"href": "http://x.way.test/"}, "children": ["=in " + t]} for t in (
            "a", "image", "use", "style", "script", "link", "iframe", "foreignObject", "animate", "feImage")],
        {"tag": "text", "attrs": {"fill": "url(#blue)", "stroke": "rgb(1, 2, 3)", "transform": "translate(1 2) rotate(3)"},
         "children": ["=kept"]},
        *[{"tag": "rect", "attrs": {"fill": v, "id": {"a": 1}}} for v in (
            "url(http://x.way.test/#a)", "URL('http://x.way.test/')", "u\\72l(http://x.way.test/#a)", "src(http://x.way.test/)",
            "image-set('http://x.way.test/' 1x)", ["red"], None)]]}
    assert drawn(run, f"function draw() {{ return {json.dumps(tree)}; }}") == [["ready"]]
    nodes = inside(chrome, tab)
    at = next(i for i, n in enumerate(nodes) if n["nodeName"] == "svg")
    picture = [(n["nodeName"], n.get("attributes")) for n in nodes[at:] if n["nodeType"] == 1 and n["nodeName"].islower()]
    assert picture == [("svg", ["width", "80", "height", "40"]),
                       ("text", ["fill", "url(#blue)", "stroke", "rgb(1, 2, 3)", "transform", "translate(1 2) rotate(3)"]),
                       *[("rect", [])] * 7]
    assert words_in(chrome, tab) == ["=kept"]


@pytest.mark.integration   # a browser
def test_the_words_in_the_example_an_agent_is_given_are_drawn_where_it_says(page):
    chrome, tab, run = page
    example = re.search(r'\{tag: "text".*?\]\}', drawing_agent.FORM)[0]
    assert drawn(run, f"function draw() {{ return {{tag: 'svg', children: [{example}]}}; }}") == [["ready"]]
    nodes = inside(chrome, tab)
    at = next(i for i, n in enumerate(nodes) if n["nodeName"] == "text")
    assert nodes[at]["attributes"] == ["x", "4", "y", "20", "text-anchor", "end"] and nodes[at + 1]["nodeValue"] == "12 h"


@pytest.mark.integration   # a browser
def test_an_address_in_a_picture_is_not_asked_for_even_with_no_policy(monkeypatch):
    """The list of shapes is a wall of its own: it holds where the browser's policies would not."""
    tree = {"tag": "svg", "children": [{"tag": "image", "attrs": {"href": "http://image.way.test/x"}},
                                       {"tag": "rect", "attrs": {"width": 9, "height": 9, "fill": "url(http://fill.way.test/x#a)"}}]}
    code = f"function draw() {{ return {json.dumps(tree)}; }}"
    open_list = viewport.FRAME_JS.replace(" && plain(attrs[name])", "")
    assert open_list != viewport.FRAME_JS
    for listed, out in ((True, set()), (False, {"image", "fill"})):
        if not listed:
            monkeypatch.setattr(viewport, "TAGS", [*viewport.TAGS, "image"])
            monkeypatch.setattr(viewport, "ATTRS", [*viewport.ATTRS, "href"])
            monkeypatch.setattr(viewport, "FRAME_JS", open_list)
        with sealed_page(("policy", "connections")) as (world, chrome, _, run):
            assert drawn(run, code) == [["ready"]]
            world.wait_for(out)
            assert world.left(chrome) == out


def press(chrome, tab, x: float, y: float) -> None:
    for kind in ("mousePressed", "mouseReleased"):
        chrome.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1}, tab)


@pytest.mark.integration   # a browser
def test_a_shape_with_a_row_opens_it_by_a_press_or_the_keyboard(page):
    chrome, tab, run = page
    rows = [{"v": 1}, {"v": 2}]
    code = ("function draw({rows, width}) { if (!(width > 0)) throw new Error(); return {tag: 'svg', attrs: {width: 90, height: 30}, "
            "children: rows.concat({}).map((r, i) => ({tag: 'rect', attrs: {x: 30 * i, width: 30, height: 30}, row: i}))}; }")
    assert drawn(run, code, rows) == [["ready"]]
    left, top = run("(() => { const r = box.querySelector('iframe').getBoundingClientRect(); return [r.x, r.y]; })()")
    press(chrome, tab, left + 75, top + 15)  # a third shape names row 2, which was not given
    press(chrome, tab, left + 45, top + 15)
    for kind in ("keyDown", "keyUp"):
        chrome.call("Input.dispatchKeyEvent", {"type": kind, "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "text": "\r"}, tab)
    assert run("until(() => heard.length > 2).then(() => heard)") == [["ready"], ["open", 1], ["open", 1]]
    assert len([p for p in run("posted") if p["say"] == "open"]) == 2  # the frame said nothing of the third either


@pytest.mark.integration   # a browser
def test_the_frame_is_as_tall_as_its_picture_up_to_a_limit(page):
    _, _, run = page
    code = "function draw({rows}) { return {tag: 'svg', attrs: {width: 400, height: rows[0].v, viewBox: `0 0 400 ${rows[0].v}`}}; }"
    height = "box.querySelector('iframe').style.height"
    try:
        assert drawn(run, code, [{"v": 9000}]) == [["ready"]] and run(height) == "4000px"
        assert drawn(run, code, [{"v": 100}]) == [["ready"]] and run(height) == "100px"
        run(f"box.style.width = '200px'; until(() => {height} === '50px')")  # as on a phone: the picture shrinks to fit
    finally:
        run("box.style.width = ''")


# ------------------------------------------------------------------------------------------------ the limits

@pytest.mark.integration   # a browser
@pytest.mark.parametrize("code", ["function draw() { while (true) {} }", "for (;;) {}"], ids=["in-draw", "before-draw"])
def test_stop_ends_an_endless_loop_and_the_page_stays_usable(code):
    with sealed_page() as (_, chrome, tab, run):
        chrome.call("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": False, "flatten": True}, tab)
        run(f"draw({json.dumps(code)}, []), 1")
        worker = chrome.event("Target.attachedToTarget", lambda p: p["targetInfo"]["type"] == "worker")["sessionId"]
        assert run("box.querySelector('[role=status]').textContent") == "Drawing… "
        for button, said in (("#other", "document.getElementById('other').textContent === 'Done'"),
                             ("#box button", "box.innerHTML === '<p role=\"status\">Stopped.</p>'")):
            press(chrome, tab, *run(f"(() => {{ const r = document.querySelector('{button}').getBoundingClientRect(); "
                                    "return [r.x + r.width / 2, r.y + r.height / 2]; })()"))
            assert run(f"until(() => {said})")
        chrome.event("Target.detachedFromTarget", lambda p: p["sessionId"] == worker)  # the loop itself has ended


@pytest.mark.integration   # a browser
def test_the_code_is_ended_once_it_has_given_its_picture(page):
    """Nothing of the code runs behind a finished picture."""
    chrome, tab, run = page
    chrome.call("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": False, "flatten": True}, tab)
    assert drawn(run, "function draw() { return {tag: 'svg'}; }") == [["ready"]]
    worker = chrome.event("Target.attachedToTarget", lambda p: p["targetInfo"]["type"] == "worker")["sessionId"]
    chrome.event("Target.detachedFromTarget", lambda p: p["sessionId"] == worker)
    assert run("box.querySelectorAll('button').length") == 0  # nothing is left to stop
    chrome.call("Target.setAutoAttach", {"autoAttach": False, "waitForDebuggerOnStart": False, "flatten": True}, tab)


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("given, counted, notice", [(5000, 5000, ""), (5001, 5000, "Only the first 5,000 of 5,001 rows are drawn.")])
def test_the_rows_are_capped_and_the_page_says_so(page, given, counted, notice):
    chrome, tab, run = page
    assert viewport.MAX_ROWS == 5000
    code = "function draw({rows}) { return {tag: 'svg', children: [{tag: 'desc', children: ['=' + rows.length]}]}; }"
    assert drawn(run, code, [{"v": n} for n in range(given)]) == [["ready"]]
    assert words_in(chrome, tab) == [f"={counted}"]
    assert run("box.querySelector('[role=status]').textContent") == notice


# ------------------------------------------------------------------------------------------------ what Nova sends

def test_nova_serves_the_frame_sealed_and_its_script(hub):
    app = App(hub)
    status, headers, body = app.handle("GET", viewport.FRAME_PATH, {}, b"")  # no one signed in: it holds no data
    assert (status, headers, body) == (200, *viewport.frame())
    policy = dict(part.split(" ", 1) for part in headers["Content-Security-Policy"].split("; "))
    assert policy.pop("script-src").startswith("'sha256-") and policy.pop("style-src").startswith("'sha256-")
    assert policy == {"default-src": "'none'", "worker-src": "blob:", "base-uri": "'none'", "form-action": "'none'",
                      "frame-ancestors": "'self'", "sandbox": "allow-scripts"}
    assert app.handle("GET", viewport.SCRIPT_PATH, {}, b"")[2].decode() == viewport.page_script()
    person = {"cookie": f"nova_as={M(hub, 'jo')['id']}"}
    assert viewport.SCRIPT_PATH.encode() not in App(hub, dev=True).handle("GET", "/", person, b"")[2]  # no page shows one yet


def test_the_policies_hold_behind_a_gateway_and_under_a_prefix(monkeypatch, tapas_runtime):
    """What Nova does to its pages on their way out leaves the frame as it is, and the page around it keeps its own policy."""
    sealed, page = viewport.frame(), "<!doctype html><html><head></head><body><a href='/board'>Board</a></body></html>"
    assert prefix.on_the_way_out("/u/jo/nova", 200, *sealed) == App.not_framed(200, *sealed) == (200, *sealed)
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    headers, body = viewport.around(page, "/u/jo/nova")
    assert headers["Content-Security-Policy"] == "frame-src 'self'; frame-ancestors 'self'"
    assert b"href='/u/jo/nova/board'" in body and body.count(b"window.NovaPrefix = Nova") == 1
    assert prefix.on_the_way_out("/u/jo/nova", 200, headers, body) == (200, headers, body)
    monkeypatch.delenv("NOVA_AUTH")
    assert viewport.around(page, "")[1] == page.encode()
