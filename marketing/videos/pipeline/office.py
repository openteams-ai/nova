"""An office document open on a hub page, for the directions' `office`, `write` and `comment` steps and `office=` targets:
Collabora's editor is two frames down (the record page's iframe.doc-office, then its #office-frame) and draws the document
on a canvas, so its words have no elements. Found text is placed from the editor's own search, and a target is handed to the
overlay as an empty element of the hub page laid over the place (`proxy`), which a box or the cursor can go to.
"""
from __future__ import annotations

from .errors import Failed

READY = """() => window.app && app.map && app.map._docLayer && app.zoomControl && app.searchService && app.activeDocument
  && app.activeDocument.activeLayout && document.getElementById('document-canvas')"""
# The last match of a search, in the frame's own px: [x, y, width, height], or null (none, or not drawn yet)
MATCH = """words => { const d = app.map._docLayer, r = d._lastSearchResult;
  if (!r || d._searchTerm !== words) return null;
  const view = app.activeDocument.activeLayout.viewedRectangle, c = document.getElementById('document-canvas').getBoundingClientRect();
  const boxes = String(r.twipsRectangles).split(';').map(x => (x.match(/\\d+/g) || []).map(Number)).filter(x => x.length === 4);
  if (!boxes.length) return null;
  const px = v => v * app.twipsToPixels, x1 = Math.min(...boxes.map(b => b[0])), y1 = Math.min(...boxes.map(b => b[1]));
  const x2 = Math.max(...boxes.map(b => b[0] + b[2])), y2 = Math.max(...boxes.map(b => b[1] + b[3]));
  return [c.x + (px(x1) - view.pX1) / app.dpiScale, c.y + (px(y1) - view.pY1) / app.dpiScale,
          px(x2 - x1) / app.dpiScale, px(y2 - y1) / app.dpiScale]; }"""
PROXY = """([x, y, w, h]) => { const d = document.createElement('div'); d.className = 'phv-proxy';
  d.style.cssText = `position:fixed;left:${x}px;top:${y}px;width:${w}px;height:${h}px;pointer-events:none;background:none;border:0`;
  document.body.appendChild(d); return d; }"""
QUIET = ("Hide_Sidebar", "Collapse_Notebookbar", "Hide_Ruler", "Hide_StatusBar")  # the editor's furniture, by its host messages
PAD = 6  # px around found words, so a box doesn't touch them


class Office:
    """The editor open on one page."""
    def __init__(self, page, where: str):
        self.page, self.where = page, where
        self.frame = self._frame()

    def _frame(self, timeout: float = 45000):
        waited = 0
        while True:
            host = self.page.query_selector("iframe.doc-office")
            outer = host.content_frame() if host else None
            inner = outer.query_selector("#office-frame") if outer else None
            f = inner.content_frame() if inner else None
            try:
                if f and f.evaluate(READY):
                    return f
            except Exception:  # noqa: BLE001 (the frame went on to its next page while it was asked)
                pass
            if waited >= timeout:
                raise Failed(f"{self.where}: no office document is open on the page after {timeout / 1000:.0f}s")
            self.page.wait_for_timeout(250)
            waited += 250

    def post(self, message: str, values: dict | None = None):
        """One of the editor's host messages (Collabora's postMessage API), sent as the hub's page sends its own."""
        self.page.evaluate("""([id, v]) => { const o = document.querySelector('iframe.doc-office');
          o.contentWindow.document.getElementById('office-frame').contentWindow.postMessage(
            JSON.stringify({MessageId: id, SendTime: Date.now(), Values: v || {}}), '*'); }""", [message, values])

    def uno(self, command: str, args: dict | None = None):
        typed = {k: {"type": "boolean" if isinstance(x, bool) else "string", "value": x} for k, x in (args or {}).items()}
        self.post("Send_UNO_Command", {"Command": command, **({"Args": typed} if typed else {})})

    def clear(self, zoom: int | None = None):
        """Only the document: no side panel, ruler, toolbar or status bar; at the zoom asked for (10 is 100%)."""
        for m in QUIET:
            self.post(m)
        self.frame.evaluate("""() => document.querySelectorAll('[id^=modal-dialog-infobar]').forEach(d => {
          if (/^modal-dialog-infobar\\d*$/.test(d.id)) app.map.uiManager.closeModal(d.id); })""")  # its notice about a test server's limits
        if zoom:
            self.frame.evaluate("z => app.zoomControl.zoomTo(z)", zoom)
        self.page.wait_for_timeout(900)

    def find(self, words: str) -> list[float]:
        """Where the words are, on the hub page: [x, y, width, height]. The editor scrolls to them and marks them, and the
        hub page scrolls when they are past its edge (the editor can be taller than the screen). Words in a table bring the
        editor's toolbar back, so it is put away again."""
        self.frame.evaluate("w => app.searchService.search(w)", words)
        self.page.wait_for_timeout(300)
        self.post("Collapse_Notebookbar")
        self.page.wait_for_timeout(300)
        x, y, w, h = self._found(words)
        by = self.page.evaluate("""([y, h]) => { const by = y + h / 2 - innerHeight * 0.45;
          if (y >= 200 && y + h <= innerHeight - 330) return 0;
          dispatchEvent(new WheelEvent('wheel'));  // as a person: overlay.js, scrollTo
          scrollBy({top: by, behavior: 'smooth'}); return by; }""", [y, h])
        if by:
            self.page.wait_for_timeout(900)
            x, y, w, h = self._found(words)
        return [x, y, w, h]

    def _found(self, words: str) -> list[float]:
        was = None
        for _ in range(40):
            self.page.wait_for_timeout(150)
            got = self.frame.evaluate(MATCH, words)
            if got and got == was:  # found, and the view has stopped moving
                x, y = self.origin()
                return [got[0] + x - PAD, got[1] + y - PAD, got[2] + 2 * PAD, got[3] + 2 * PAD]
            was = got
        raise Failed(f"{self.where}: the document has no {words!r}")

    def origin(self) -> tuple[float, float]:
        b = self.frame.frame_element().bounding_box()
        return b["x"], b["y"]

    def element(self, selector: str, timeout: float = 15000):
        """An element of the editor's own (a comment, a button): its place on the hub page."""
        loc = self.frame.locator(selector).locator("visible=true").last
        loc.wait_for(state="visible", timeout=timeout)
        b = loc.bounding_box()
        return [b["x"] - PAD, b["y"] - PAD, b["width"] + 2 * PAD, b["height"] + 2 * PAD]

    def proxy(self, rect: list[float]):
        return self.page.evaluate_handle(PROXY, rect).as_element()

    def focus(self):
        self.frame.evaluate("() => { window.focus(); app.map.focus(); }")

    def after(self, words: str):
        """The caret at the end of the paragraph that holds the words."""
        self.find(words)
        self.focus()
        self.uno(".uno:GoToEndOfPara")
        self.page.wait_for_timeout(400)
