"""A person taking a lesson (``nova/web/lesson_player.py``) in Chrome: real presses and keys, on the page as Nova serves it."""
import json
from contextlib import contextmanager

from chrome_helper import chrome_tab
from live_page import _serving
from nova.web.server import App, make_handler

WIDE, PHONE = (1360, 900), (390, 780)
KEYS = {"Enter": (13, "\r"), "Tab": (9, ""), "Escape": (27, ""), "ArrowDown": (40, ""), " ": (32, " ")}
ON_IT = "document.activeElement === document.querySelector('[data-lesson-here]')"
LIT = "document.getElementById('lesson-after').hidden ? stage.dataset.lit || null : 'over'"


class Person:
    def __init__(self, chrome, tab, run, asked: list):
        self.chrome, self.tab, self.run, self.asked = chrome, tab, run, asked   # asked: what the server was asked, (method, path)

    def step(self, after=None):
        """The step that is lit and waiting, once it is another than ``after``; "over" at the end."""
        after = None if after is None else str(after)
        got = self.run("new Promise((go) => { const stage = document.getElementById('lesson-stage'), end = Date.now() + 30000, look = () => {"
                       f" const n = {LIT}; if (n !== null && n !== {json.dumps(after)} || Date.now() > end) go(n); else setTimeout(look, 20); }}; look(); }})")
        assert got is not None and got != after, f"the lesson stands still after step {after}: {self.words()}"
        return got

    def words(self) -> str:
        return self.run("document.querySelector('.lesson-bar').innerText")

    def inside(self, script: str):
        """``script`` (an expression) in the page the frame shows."""
        root = self.chrome.call("DOM.getDocument", {"depth": 0}, self.tab)["root"]["nodeId"]
        frame = self.chrome.call("DOM.querySelector", {"nodeId": root, "selector": "#lesson-stage iframe.on"}, self.tab)["nodeId"]
        doc = self.chrome.call("DOM.describeNode", {"nodeId": frame}, self.tab)["node"]["contentDocument"]["backendNodeId"]
        obj = self.chrome.call("DOM.resolveNode", {"backendNodeId": doc}, self.tab)["object"]["objectId"]
        got = self.chrome.call("Runtime.callFunctionOn", {"objectId": obj, "functionDeclaration": f"async function () {{ return {script}; }}",
                                                          "awaitPromise": True, "returnByValue": True, "userGesture": True}, self.tab)
        assert "exceptionDetails" not in got, got
        return got["result"].get("value")

    def lit_as_read_out(self) -> dict:
        """The lit thing as a screen reader has it: ``name``, ``role`` and ``description``."""
        root = self.chrome.call("DOM.getDocument", {"depth": -1, "pierce": True}, self.tab)["root"]

        def find(node):
            if "data-lesson-here" in node.get("attributes", []):
                return node["backendNodeId"]
            return next((x for x in map(find, [*node.get("children", []), *filter(None, [node.get("contentDocument")])]) if x), None)
        got = self.chrome.call("Accessibility.getPartialAXTree", {"backendNodeId": find(root), "fetchRelatives": False}, self.tab)["nodes"][0]
        return {k: (got.get(k) or {}).get("value", "") for k in ("name", "role", "description")}

    def key(self, key: str) -> None:
        code, text = KEYS.get(key) or (ord(key.upper()) if key.isalnum() else 0, key)   # (a full stop's number is Delete's)
        for kind in ("keyDown", "keyUp"):
            self.chrome.call("Input.dispatchKeyEvent", {"type": kind, "key": key, "windowsVirtualKeyCode": code,
                                                        **({"text": text} if text and kind == "keyDown" else {})}, self.tab)

    def press(self, x: float, y: float, kinds=("mousePressed", "mouseReleased")) -> None:
        for kind in kinds:
            self.chrome.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1}, self.tab)

    def press_in_frame(self, selector: str, let_go: bool = True) -> tuple[float, float]:
        """The middle of ``selector`` pressed, and let go; else ``press`` does that, at the point returned."""
        # once it has stopped moving (a graph is laid out); a list that draws itself again is not there for a moment
        x, y = self.inside(f"new Promise((go, no) => {{ let was = ''; const end = Date.now() + 20000, look = () => {{"
                           f" const r = document.querySelector({json.dumps(selector)})?.getClientRects()[0], at = r ? [r.x + r.width / 2, r.y + r.height / 2] : '';"
                           " if (r && String(at) === was) go(at); else if (Date.now() > end) no(new Error('it is not there, or never still'));"
                           " else { was = String(at); setTimeout(look, 100); } }; look(); })")
        top = self.run("document.querySelector('#lesson-stage iframe.on').getBoundingClientRect().top")
        self.press(x, top + y, ("mousePressed", "mouseReleased") if let_go else ("mousePressed",))
        return x, top + y

    def choose(self, text: str) -> None:
        """``text`` chosen in the lit list by its first letters, no more of them than it takes: the next would go to the next step."""
        self.inside("(window.list = document.querySelector('[data-lesson-here]')) && 1")
        for letter in text:
            self.key(letter)
            if self.inside("window.list.selectedOptions[0]?.text.trim()") == text:
                return
        raise AssertionError(f"not in the list: {text}")

    def do(self, step: dict) -> None:
        """A step, as its words ask for it, with the mouse where it is a press."""
        if step["do"] == "read":
            self.run("document.getElementById('lesson-next').click()")
        elif step["do"] in ("press", "file"):
            self.press_in_frame("[data-lesson-here]")
        elif step["do"] == "choose":   # (the list the browser opens for a press is its own window: chosen by its first letters)
            self.choose(step["text"])
        elif step["do"] == "send":
            self.key("Enter")
        else:
            self.inside("(window.written = document.querySelector('[data-lesson-here]')) && 1")
            self.press_in_frame("[data-lesson-here]")
            for letter in step["text"]:
                self.key(letter)
            held = self.inside("window.written.isContentEditable ? window.written.textContent : window.written.value")
            assert held == step["text"], f"written beside what the field held: {held!r}"

    def do_by_keyboard(self, step: dict) -> None:
        """The same with the keys alone, from where the lesson put the focus: Tab is not needed to get to the step."""
        if step["do"] == "read":
            assert self.run("document.activeElement.id") == "lesson-next"
            self.key("Enter")
        elif step["do"] in ("type", "choose"):
            assert self.inside(ON_IT), f"the focus is not in the field: {step}"
            if step["do"] == "choose":
                self.choose(step["text"])
            else:
                for letter in step["text"]:
                    self.key(letter)
        elif self.inside("document.querySelector('[data-lesson-here]').getAttribute('role') === 'option'"):   # a list, from its field
            # its name, read once: a list that draws itself again as it is walked has no light for a moment
            wanted = self.inside("document.querySelector('[data-lesson-here]').id")
            for _ in range(40):
                if self.inside("document.activeElement.getAttribute('aria-activedescendant')") == wanted:
                    break
                self.key("ArrowDown")
            self.key("Enter")
        else:
            assert self.inside(ON_IT), f"the focus is not on it: {step}"
            self.key(" " if self.inside("['checkbox', 'radio'].includes(document.activeElement.type)") else "Enter")


@contextmanager
def taking(hub, lesson: str, who: str, window=WIDE, args: tuple = ()):
    """``who`` has the lesson open, in ``window``: yields the ``Person``."""
    app, asked = App(hub, dev=True), []
    answer = app.handle

    def noted(method, path, *rest, **kw):
        asked.append((method, path))
        return answer(method, path, *rest, **kw)
    app.handle = noted
    # the frame in the page's own process, so that the test can look into it
    with _serving(make_handler(app)) as url, chrome_tab(f"{url}/learn/{lesson}", cookie=("nova_as", who), window=window,
                                                        args=("--disable-features=IsolateSandboxedIframes", *args)) as (chrome, tab, run):
        yield Person(chrome, tab, run, asked)
