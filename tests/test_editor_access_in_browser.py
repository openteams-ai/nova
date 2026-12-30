"""The editor's page as whoever has it open loses the document, or only the right to change it (#759), in a browser: what it says, the
file with what they had typed, and the frame, which goes or is opened again to read. Collabora is a stand-in: a page that says of itself
what Collabora's does and takes what is typed (all invented)."""
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from coedit_host import free_port
from conftest import M
from nova.limits import CHANGE
from nova.live import Live
from nova.web.server import App, make_handler
from test_editor_access import open_draft
from test_limits import yard  # noqa: F401 - yard is a fixture
from test_limits_open import keep_out
from test_office import DISCOVERY, _call, _odt, _open

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("at_a_page")]
FRAME = """<!doctype html><meta charset=utf-8><div id=paper contenteditable style="min-height:200px"></div><input id=secret type=password>
<script>window.token = %s;
const say = (id, v) => parent.postMessage(JSON.stringify({MessageId: id, Values: v || {}}), '*');
say('App_LoadingStatus', {Status: 'Document_Loaded'});
const reads = %s;   // (a view that comes later has a number of its own)
say('View_Added', {ViewId: reads ? 3 : 1, UserId: 'jo', UserName: 'Jo Tremblay', ReadOnly: reads});
say('View_Added', {ViewId: 2, UserId: 'sam', UserName: 'Sam Comeau', ReadOnly: false});
document.getElementById('paper').addEventListener('input', () => say('Doc_ModifiedStatus', {Modified: true}));</script>"""


@pytest.fixture
def cool_page():
    """The stand-in's address: its discovery, and the page it answers an opened document with, wherever it is asked."""
    class H(BaseHTTPRequestHandler):
        def _do(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            if self.path.endswith("/hosting/discovery"):
                out, kind = DISCOVERY.replace("{proof}", "").replace(":9980/browser", ":9980/cool/browser"), "text/xml"
            else:
                token = dict(urllib.parse.parse_qsl(body)).get("access_token", "")
                out, kind = FRAME % (json.dumps(token), json.dumps("permission=readonly" in self.path)), "text/html"
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(out.encode())))
            self.end_headers()
            self.wfile.write(out.encode())

        do_GET = do_POST = _do   # noqa: N815
        log_message = lambda self, *a: None   # noqa: E731
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_port
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def served(yard, cool_page, monkeypatch):  # noqa: F811
    """``serve(pod)``: Nova with the stand-in beside it (``pod``: under Nova's own address, else at its own), and Sam's draft that Jo
    writes too: ``(hub, ref, the address of its editor page)``."""
    h, _ = yard
    r, port, up = open_draft(h), free_port(), []
    for name in ("NOVA_AUTH", "NOVA_PUBLIC_URL"):
        monkeypatch.delenv(name, raising=False)

    def serve(pod: bool = True):
        at = f"http://127.0.0.1:{cool_page}"
        monkeypatch.setenv("NOVA_COLLABORA_URL", f"http://127.0.0.1:{port}/cool" if pod else at)
        monkeypatch.setenv("NOVA_COLLABORA_DISCOVERY_URL", at)
        monkeypatch.setenv("NOVA_WOPI_BASE", f"http://127.0.0.1:{port}")
        if pod:
            monkeypatch.setenv("NOVA_COLLABORA_LOCAL", f"127.0.0.1:{cool_page}")
        h._live = Live(h)
        up.append(ThreadingHTTPServer(("127.0.0.1", port), make_handler(App(h, dev=True))))
        threading.Thread(target=up[0].serve_forever, daemon=True).start()
        return h, r, f"http://127.0.0.1:{port}/records/{r}/office/file/{h.read_record(M(h, 'sam'), r)['file']['blob']}"
    yield serve
    for httpd in up:
        httpd.shutdown()
        httpd.server_close()


class Page:
    """Jo's page, once the document is open in it. ``window.went``: every address it asks for from then on."""

    def __init__(self, chrome, tab, run):
        self.chrome, self.tab, self.run = chrome, tab, run
        self.until("document.getElementById('office-users').textContent.includes('Sam Comeau')")
        run("const f = window.fetch; window.went = []; window.fetch = (...a) => { window.went.push(String(a[0])); return f(...a); }; true")

    def until(self, cond: str) -> None:
        assert self.run("new Promise(go => { const t0 = Date.now(); const look = () => { if (" + cond + ") go(true); "
                        "else if (Date.now() - t0 > 60000) go(false); else setTimeout(look, 25); }; look(); })"), (cond, self.run("document.body.innerText"))

    def press(self, key: str, code: int = 0, text: str = "") -> None:
        for kind in ("keyDown", "keyUp"):
            self.chrome.call("Input.dispatchKeyEvent", {"type": kind, "key": key, "windowsVirtualKeyCode": code,
                                                        **({"text": text} if text and kind == "keyDown" else {})}, self.tab)

    def types(self, text: str, into: str = "paper") -> None:
        self.run(f"document.getElementById('office-frame').contentWindow.focus(); document.getElementById('office-frame').contentDocument.getElementById('{into}').focus()")
        for c in text:
            self.press(c, ord(c.upper()), c)

    def asks(self) -> None:
        """Its tab is shown again, and it asks at once (unless it was just asking)."""
        self.until("(n => { document.dispatchEvent(new Event('visibilitychange')); return window.went.length > n || !document.querySelector('iframe'); })(window.went.length)")

    @property
    def says(self) -> str:
        return self.run("(document.getElementById('office-over') || {}).textContent || ''")

    def file(self, into) -> str:
        """What is in the file they are given, as the browser saves it."""
        self.run("document.getElementById('office-typed').click()")
        begun = self.chrome.event("Browser.downloadWillBegin")
        self.chrome.event("Browser.downloadProgress", lambda p: p["guid"] == begun["guid"] and p["state"] == "completed")
        return (into / begun["suggestedFilename"]).read_text()


def test_whoever_loses_the_document_is_told_within_seconds_and_given_what_they_typed(served, tmp_path):
    h, r, at = served()
    with chrome_tab(at, cookie=("nova_as", "jo"), window=(1200, 800), downloads=str(tmp_path)) as opened:
        page = Page(*opened)
        page.types("By Jo")
        page.press("Enter", 13, "\r")
        page.types("herr")
        page.press("Backspace", 8)
        page.types("e")
        page.types("not this", into="secret")
        h.set_status(M(h, "rana"), "jo", "disabled", "Left", stop="all", work={})   # they can't sign in any more, and are told all the same
        page.until("document.getElementById('office-over')")   # by itself
        assert page.says.startswith("This document is not open to you any more, and nothing more is saved from this page.")
        assert page.run("[document.querySelectorAll('iframe').length, document.title, document.querySelector('.office-bar').innerText.split(/\\s*\\n\\s*/)]") == [
            0, "Nova", ["\u2190 Back to the record", "Closed"]]   # and nothing of the document
        assert page.file(tmp_path) == "By Jo\nhere\n"


def test_whoever_may_only_read_it_now_reads_on_in_the_same_page(served, tmp_path):
    h, r, at = served()
    w = h.editor
    with chrome_tab(at, cookie=("nova_as", "jo"), window=(1200, 800), downloads=str(tmp_path)) as opened:
        page = Page(*opened)
        token = "document.getElementById('office-frame').contentWindow.token"
        first = page.run(token)
        page.types("By Jo")
        keep_out(h, r, CHANGE)
        page.asks()
        page.until(f"{token} && {token} !== {json.dumps(first)}")
        claims = w._claims(page.run(token))
        assert (claims["m"], claims["w"], w._claims(first)["w"]) == ("jo", 0, 1)
        assert page.run("window.went.filter(x => x.endsWith('?view=1')).length") == 1   # the page to read, whatever they may do by then
        page.until("document.getElementById('office-users').textContent.includes('Jo Tremblay (reading)')")
        assert page.says.startswith("You can read this document, and not change it any more.")
        assert page.run("document.querySelector('.office-bar > .lozenge').textContent") == "Reading" and page.file(tmp_path) == "By Jo\n"
        page.types("more")   # nothing of it is kept
        keep_out(h, r)
        page.asks()
        page.until("!document.querySelector('iframe')")
        assert page.says.startswith("This document is not open to you any more") and not page.run("!!document.getElementById('office-typed')")


def test_what_is_in_a_version_is_not_given_back(served):
    h, r, at = served()
    fid, sams = _open(h.editor, h, r, at.rsplit("/", 1)[1], "sam")
    with chrome_tab(at, cookie=("nova_as", "jo"), window=(1200, 800)) as opened:
        page = Page(*opened)
        page.types("By Jo")
        assert _call(h.editor, "POST", fid, sams, _odt("By Jo"))[0] == 200   # saved with what Sam wrote, a while after
        page.run("const was = Date.now; Date.now = () => was() + 60000; true")
        h.db.office_drafts.update({"_id": fid}, {"$set": {"saved_at": "2999-01-01T00:00:00.000Z"}})
        page.asks(), page.asks()   # it has heard of that by the time it asks again, while the document is theirs
        keep_out(h, r)
        page.asks()
        page.until("document.getElementById('office-over')")
        assert page.says == "This document is not open to you any more, and nothing more is saved from this page."


def test_where_the_page_is_not_shown_what_is_typed_it_says_where_it_is(served):
    h, r, at = served(pod=False)
    with chrome_tab(at, cookie=("nova_as", "jo"), window=(1200, 800)) as opened:
        page = Page(*opened)
        page.run("document.getElementById('office-frame').focus()")
        page.press("Tab", 9)
        page.press("x", 88, "x")
        page.run("window.seen = 0; addEventListener('message', e => { if (String(e.data).includes('Doc_ModifiedStatus')) window.seen++; }); true")
        page.press("y", 89, "y")
        page.until("window.seen")
        keep_out(h, r)
        page.asks()
        page.until("document.getElementById('office-over')")
        assert page.says.endswith("What was typed since it was last saved is still in it, with the others who have it open.")


@pytest.mark.parametrize("lost", [False, True])
def test_a_document_that_collabora_closes_goes_back_to_the_record_or_says_why(served, lost):
    h, r, at = served()
    with chrome_tab(at, cookie=("nova_as", "jo"), window=(1200, 800)) as opened:
        page = Page(*opened)
        if lost:
            keep_out(h, r)
        page.run("document.getElementById('office-frame').contentWindow.eval(\"say('UI_Close')\"); true")
        if lost:
            page.until("document.getElementById('office-over')")
            assert page.run("location.pathname").startswith(f"/records/{r}/office/")
        else:
            opened[0].event("Page.frameNavigated", lambda p: p["frame"]["url"].endswith(f"/records/{r}"))
