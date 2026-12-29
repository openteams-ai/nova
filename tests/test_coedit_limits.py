"""A document two people have open in Collabora as a limit comes to keep one of them out (#682), against the test Collabora
(``scripts/test-collabora.sh``) and the whole of Nova served over HTTP: what they had typed, their connection, their way back in,
and what the other goes on to save. In the yard of tests/test_limits.py (all invented). What Nova answers each request on its
own is in tests/test_limits_open.py."""
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import coedit_host as H
from chrome_helper import chrome_tab
from conftest import M
from dmslib import coedit as ce, collabora as cool, coolpass, coolws, opened
from dmstree import doc, ref
from nova import filetext
from nova.live import Live
from nova.web.server import App, make_handler
from test_limits import AUTHORS, groups, yard  # noqa: F401 - yard is a fixture
from test_limits_open import keep_out, versions

pytestmark = pytest.mark.integration   # a real Collabora


class Beside:
    """The test Collabora as Nova finds one that runs beside it: its addresses are under ``/cool`` (coolwsd's ``service_root``), which
    the test one has none of, so that is taken off each request."""

    def __init__(self):
        self.at = socket.create_server(("127.0.0.1", 0))
        self.port = self.at.getsockname()[1]
        threading.Thread(target=self._take, daemon=True).start()

    def _take(self):
        while True:
            try:
                conn, _ = self.at.accept()
            except OSError:
                return
            threading.Thread(target=self._pass, args=(conn,), daemon=True).start()

    def _pass(self, conn):
        u = urllib.parse.urlsplit(H.CODE_URL)
        up = socket.create_connection((u.hostname, u.port or 80))
        head = b""
        while b"\r\n" not in head:
            if not (got := conn.recv(65536)):
                return
            head += got
        up.sendall(head.replace(b" /cool/", b" /", 1))
        threading.Thread(target=coolpass._pump, args=(lambda: conn.recv(65536), up), daemon=True).start()
        coolpass._pump(lambda: up.recv(65536), conn)


class View(ce.CoolSocket):
    """Somebody's own view of the document, signed in to Nova as they are."""

    def __init__(self, base: str, origin: str, who: str, url: str):
        super().__init__(base, origin, deadline=time.monotonic() + 120)
        self.who, self.url = who, url

    def _load(self, docurl: str) -> str:
        src, at = urllib.parse.quote(docurl.split("?", 1)[0], safe=""), self.mark()
        try:
            self.sock = coolws.Socket(f"ws://{self.base.split('://', 1)[1]}/cool/{urllib.parse.quote(docurl, safe='')}/ws?WOPISrc={src}&compat=/ws",
                                      headers={"Origin": self.origin, "Cookie": f"nova_as={self.who}"}, timeout=30)
        except coolws.Closed as exc:
            raise ce.Stopped("socket", str(exc)) from exc
        self.send("coolclient 0.1")
        self.send(f"load url={docurl} accessibilitystate=false lang=en timezone=UTC deviceFormFactor=desktop")
        said = self.wait(lambda m: m.startswith(("status:", "error:")), 60, "the document to load", since=at)
        if said.startswith("error:") and "kind=docunloading" not in said:
            raise ce.Stopped("refused", said)
        return said


@pytest.fixture
def desk(yard, monkeypatch):  # noqa: F811
    """A draft of Sam's that Jo writes in too, and Nova with Collabora beside it: ``(hub, refs, ref, editor, join)``, where
    ``join(who)`` is who's view of it through Nova's own address, and ``join(who, around=True)`` straight at Collabora's."""
    H.require_collabora()
    h, at = yard
    sam, port, beside = M(h, "sam"), H.free_port(), Beside()
    monkeypatch.setenv("NOVA_COLLABORA_LOCAL", f"127.0.0.1:{beside.port}")
    monkeypatch.setenv("NOVA_WOPI_BASE", f"http://{H.BRIDGE}:{port}")
    monkeypatch.delenv("NOVA_AUTH", raising=False)
    monkeypatch.delenv("NOVA_PUBLIC_URL", raising=False)
    monkeypatch.setattr(coolpass, "ASK_EVERY", 0.2)
    groups(h, "jo", *M(h, "jo")["roles"], AUTHORS, "document-controller")
    r = ref(doc(h, "sam", "Zephyr in words", at["level 3"]))
    h.update_record(sam, r, {"file": h.add_file(sam, "Document", cool.blank_document("docx"), "Words.docx", cool.mime_of("docx"))})
    h._live = Live(h)
    httpd = ThreadingHTTPServer(("0.0.0.0", port), make_handler(App(h, dev=True)))
    w = opened(h, cool.Collabora(H.CODE_URL, f"http://{H.BRIDGE}:{port}"))   # (starting Nova opens the one its settings name)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    views, w.at = [], f"http://127.0.0.1:{port}"

    def address(who: str) -> str:
        me = M(h, who)
        sess = w.open(me, r, "file", h.read_record(me, r)["file"]["blob"])
        token, ttl = w.issue(me, sess["_id"], write=True, origin=w.cool.origin)
        return f"{w.cool.wopi_base}/wopi/files/{sess['_id']}?access_token={token}&access_token_ttl={ttl}"

    def join(who: str, *, around: bool = False, url: str = "") -> View:
        view = View(H.CODE_URL if around else f"http://127.0.0.1:{port}/cool", w.cool.origin, who, url or address(who))
        views.append(view)
        view.join(view.url)
        return view
    try:
        yield h, at, r, w, join
    finally:
        for view in views:
            view.leave()
        httpd.shutdown()
        httpd.server_close()
        beside.at.close()


def types(w, view, text: str, *seen_by) -> None:
    """``text`` is typed at the end of the document, and is in it for ``view`` and each of ``seen_by``."""
    view.send_uno(".uno:GoToEndOfDoc")
    view.send_uno(".uno:InsertText", {"Text": {"type": "string", "value": text}})
    for one in (view, *seen_by):
        end = time.monotonic() + 60
        while text.strip() not in ce.Coedit(w)._words(one):
            assert time.monotonic() < end, "what was typed is not in the document"


def cut_off(view) -> str:
    """The view's connection ends, by itself."""
    with pytest.raises(ce.Stopped) as e:
        view.wait(lambda m: False, 60, "that it is closed")
    assert e.value.kind == "socket", e.value.why
    return e.value.why


def saves(w, view, r: str) -> dict:
    """They save, and Nova has answered it: what it said."""
    n = int(w.db.find_one({"ref": r}).get("saves") or 0)
    view.save()
    end = time.monotonic() + 60
    while int((sess := w.db.find_one({"ref": r})).get("saves") or 0) <= n:
        assert time.monotonic() < end, "the save did not reach Nova"
        view.pump(0.05)
    return sess["save_result"]


def closed(w, r: str) -> None:
    end = time.monotonic() + 60
    while w.db.find_one({"ref": r}).get("lock"):
        assert time.monotonic() < end, "the document was not closed"
        time.sleep(0.1)


def words(h, r: str) -> str:
    me = M(h, "sam")
    f = h.read_record(me, r)["file"]
    return filetext.document_words(h.read_file(me, r, f["blob"])[0], "Words.docx", cool.mime_of("docx"))


def last(h, r: str) -> str:
    return h.db.record_versions.find_one({"type": "Document", "id": r.partition("/")[2]}, sort=[("version", -1)])["actor"]


def answers(url: str) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(url.replace(H.BRIDGE, "127.0.0.1"), timeout=30) as got:
            return got.status, got.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_somebody_kept_out_is_cut_off_and_the_other_goes_on_and_saves(desk):
    h, at, r, w, join = desk
    jo, sam = join("jo"), join("sam")
    types(w, jo, "By Jo. ", sam)
    was = versions(h, r)
    keep_out(h, at["level 2"])
    cut_off(jo)
    types(w, sam, "By Sam. ")
    assert saves(w, sam, r)["ok"] and versions(h, r) == was + 1 and last(h, r) == "sam"
    assert "By Jo. By Sam." in words(h, r)
    assert answers(jo.url) == (404, b'{"error": "no such file"}')
    with pytest.raises(ce.Stopped) as e:
        join("jo", url=jo.url)
    assert e.value.kind == "refused", e.value.why


def test_where_nova_does_not_carry_the_connection_what_they_save_is_not_taken_and_the_others_is(desk):
    h, at, r, w, join = desk
    jo, sam = join("jo", around=True), join("sam", around=True)
    was = versions(h, r)
    keep_out(h, at["level 2"])
    types(w, jo, "By Jo. ", sam)
    jo.wait(lambda m: m.startswith("tokenexpired"), 60, "that it was not saved", since=jo.save())
    assert versions(h, r) == was
    types(w, sam, "By Sam. ")
    assert saves(w, sam, r)["ok"] and versions(h, r) == was + 1 and last(h, r) == "sam" and "By Sam." in words(h, r)


def test_what_the_last_one_in_it_leaves_unsaved_is_in_no_version_and_the_next_may_write(desk):
    """Collabora saves as they are cut off, is refused, and does not release its lock: held on, the next would only read."""
    h, at, r, w, join = desk
    jo = join("jo")
    types(w, jo, "By Jo. ")
    was = versions(h, r)
    keep_out(h, at["level 2"])
    cut_off(jo)
    closed(w, r)
    assert versions(h, r) == was
    sam = join("sam")
    types(w, sam, "By Sam. ")
    assert saves(w, sam, r)["ok"] and versions(h, r) == was + 1 and last(h, r) == "sam"
    assert "By Sam." in words(h, r) and "By Jo" not in words(h, r)


@pytest.mark.parametrize("how", ["they save", "they are cut off"])
def test_the_page_says_that_nothing_more_is_saved_and_not_why(desk, how):
    h, at, r, w, _ = desk
    blob = h.read_record(M(h, "jo"), r)["file"]["blob"]
    with chrome_tab(f"{w.at}/records/{r}/office/file/{blob}", cookie=("nova_as", "jo"), window=(1200, 800)) as (chrome, tab, run):
        def until(cond: str) -> None:
            assert run("new Promise(go => { const t0 = Date.now(); const look = () => { if (" + cond + ") go(true); "
                       "else if (Date.now() - t0 > 60000) go(false); else setTimeout(look, 25); }; look(); })"), run("document.body.innerText")

        def ask(script: str, frame: int):
            return chrome.call("Runtime.evaluate", {"expression": script, "contextId": frame, "returnByValue": True}, tab)["result"].get("value")
        until("document.getElementById('office-users').textContent.includes('Jo')")   # the document is open
        chrome.call("Runtime.enable", session=tab)
        frame = 0
        while not frame or ask("typeof app", frame) != "object":   # (Collabora's page has small frames of its own beside the editor)
            frame = chrome.event("Runtime.executionContextCreated", lambda p: p["context"]["origin"] == H.CODE_URL)["context"]["id"]
        keep_out(h, at["level 2"])
        if how == "they save":
            assert ask("app.socket.sendMessage('uno .uno:InsertText ' + JSON.stringify({Text: {type: 'string', value: 'By Jo.'}})); true", frame)
            assert ask("app.socket.sendMessage('save dontTerminateEdit=1 dontSaveIfUnmodified=0'); true", frame)
        else:
            assert ask("app.socket.socket.close(); true", frame)
        until("document.getElementById('office-over')")
        assert run("document.getElementById('office-over').textContent").startswith("What you change here is not saved any more.")
