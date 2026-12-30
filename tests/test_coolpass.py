"""Collabora passed through Nova under the app's address (connectors/collabora/lib/coolpass.py): the refused paths in every spelling, the
headers that are not sent on, the framing a request may have, the prefix, a websocket, and the one header changed."""

import contextlib
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from dmslib import coolpass

PREFIX = "/u/owner/nova"
DOC = "http%3A%2F%2F127.0.0.1%3A8200%2Fwopi%2Ffiles%2Fabc123%3Faccess_token%3Dx"  # a document, as coolwsd names it
PUBLIC = "https://apps.example.org" + PREFIX


class Upstream:
    """A stand-in for coolwsd on a loopback port: it records each request head (and body) and answers 200 with a
    ``Referrer-Policy: no-referrer``, or 101 and an upper-casing echo to a websocket upgrade."""

    def __init__(self):
        self.heads, self.bodies, self.closed = [], [], []
        self.mode = "ok"
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.port = self.srv.getsockname()[1]
        self.waits = threading.Thread(target=self._loop, daemon=True)
        self.waits.start()

    def close(self):
        """Its thread ends with it. Left in ``accept`` on a socket that is closed, it would take the connections of whatever server is
        given the same descriptor next, as soon as the process has been stopped and continued."""
        with contextlib.suppress(OSError):   # (closed before)
            self.srv.shutdown(socket.SHUT_RDWR)
        self.srv.close()
        self.waits.join(10)
        assert not self.waits.is_alive()

    def _loop(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn):
        try:
            buf = b""
            while b"\r\n\r\n" not in buf:
                got = conn.recv(65536)
                if not got:
                    return
                buf += got
            head, _, rest = buf.partition(b"\r\n\r\n")
            text = head.decode("latin-1")
            self.heads.append(text)
            length = 0
            for ln in text.split("\r\n")[1:]:
                if ln.lower().startswith("content-length:"):
                    length = int(ln.split(":", 1)[1])
            while len(rest) < length:
                rest += conn.recv(65536)
            self.bodies.append(rest)
            if self.mode == "silent":
                time.sleep(5)
                return
            if "upgrade: websocket" in text.lower():
                conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n")
                while True:
                    data = conn.recv(65536)
                    if not data:
                        self.closed.append("by the browser's side")
                        return
                    conn.sendall(data.upper())
            conn.sendall(b"HTTP/1.1 200 OK\r\nReferrer-Policy: no-referrer\r\nX-Other: kept\r\nContent-Length: 2\r\n"
                         b"Connection: close\r\n\r\nok")
        except OSError:
            pass
        finally:
            conn.close()

    def seen(self) -> int:
        time.sleep(0.15)
        return len(self.heads)


@pytest.fixture
def upstream(monkeypatch):
    up = Upstream()
    monkeypatch.setenv("NOVA_COLLABORA_LOCAL", f"127.0.0.1:{up.port}")
    monkeypatch.delenv("NOVA_AUTH", raising=False)
    monkeypatch.delenv("NOVA_PUBLIC_URL", raising=False)
    yield up
    up.close()


@pytest.fixture
def front(upstream):
    """Nova's listener, as far as the pass-through goes: a handler that gives each request to ``pass_through``."""
    class H(BaseHTTPRequestHandler):
        timeout = 10

        def _do(self):
            if coolpass.wants(self.path.split("?", 1)[0]):
                return coolpass.pass_through(self)
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_POST = do_PUT = do_PATCH = _do

        def log_message(self, *a):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def raw(port: int, data: bytes, *, read: bool = True) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(data)
        if not read:
            return b""
        s.shutdown(socket.SHUT_WR)
        out = b""
        while True:
            got = s.recv(65536)
            if not got:
                return out
            out += got


def get(port, path, *headers, method="GET", body=b""):
    lines = [f"{method} {path} HTTP/1.1", "Host: apps.example.org", *headers]
    return raw(port, ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + body)


def status(answer: bytes) -> int:
    return int(answer.split(b" ", 2)[1])


# ------------------------------------------------------------------------------------------------ the refused paths
REFUSED = [
    "/cool/cool/convert-to/docx", "/cool/cool/convert-to", "/cool/cool/Convert-To/docx", "/cool/cool/CONVERT-TO",
    "/cool/cool/%63onvert-to/docx", "/cool/cool/convert%2Dto/docx", "/cool/cool%2Fconvert-to/docx",
    "/cool/cool%2fconvert-to", "/cool//cool//convert-to", "/cool/cool//convert-to", "/cool/cool/%2Fconvert-to",
    "/cool/cool/extract-document-structure", "/cool/cool/transform-document-structure",
    "/cool/cool/render-search-result", "/cool/cool/adminws", "/cool/cool/getMetrics", "/cool/cool/getmetrics",
    "/cool/cool/get-thumbnail", "/cool/cool/compare",
    "/cool/hosting/discovery", "/cool/hosting/Discovery", "/cool/hosting/wopiAccessCheck", "/cool/%68osting/discovery",
    "/cool/browser/dist/admin/admin.html", "/cool/browser/abc123/admin.html", "/cool/browser/dist/Admin/x.js",
    "/cool/browser/%61dmin/x", "/cool/browser//dist//admin/x",
    # the old spellings coolwsd still routes, and anything else the viewer does not need
    "/cool/lool/convert-to/docx", "/cool/lool/convert-to", "/cool/LOOL/getMetrics", "/cool/cool/lool/convert-to",
    "/cool/x", "/cool", "/cool/", "/cool/cool/doc/ws", "/cool/hosting/capabilities/x", "/cool/cool/clipboard/x",
    "/cool/browser", "/cool/browser/",
    # a document at another WOPI host, or one that climbs out of Nova's /wopi/
    "/cool/cool/http%3A%2F%2Fevil.org%2Fwopi%2Ffiles%2Fx/ws", "/cool/cool/http%3A%2F%2F127.0.0.1%3A9999%2Fwopi%2Fx/ws",
    "/cool/cool/http%3A%2F%2F127.0.0.1%3A8200%2Fwopi%2F..%2F..%2Fconvert-to",
    # the viewer's first websocket address with no document, another host's, one that climbs out, or two of them
    "/cool/cool/ws", "/cool/cool/ws?compat=", "/cool/cool/ws?WOPISrc=http%3A%2F%2Fevil.org%2Fwopi%2Ffiles%2Fx",
    "/cool/cool/ws?WOPISrc=http%3A%2F%2F127.0.0.1%3A8200%2Fwopi%2F..%2Fx",
    f"/cool/cool/ws?WOPISrc={DOC}&WOPISrc=http%3A%2F%2Fevil.org%2Fwopi%2Fx",
    f"/cool/cool/ws?WOPISrc={DOC}&wopisrc=http%3A%2F%2Fevil.org%2Fwopi%2Fx",
    f"/cool/cool/ws?WOPISrc={DOC}&WOPI%53rc=http%3A%2F%2Fevil.org%2Fwopi%2Fx",
    # undecodable or odd: not passed at all
    "/cool/../x", "/cool/cool/./x", "/cool/cool/../hosting/discovery", "/cool/cool/%2e%2e/x", "/cool/cool/%2E%2E%2Fx",
    "/cool/cool/%252e%252e/x", "/cool/cool/%25252e%25252e/x", "/cool/cool/x;y", "/cool/cool/x%3By", "/cool/cool/x\\y",
    "/cool/cool/x%5Cy", "/cool/cool/x%00y", "/cool/cool/x%0d%0ay", "/cool/cool/%ff", "/cool/\x01x",
]


@pytest.mark.parametrize("path", REFUSED)
def test_refused_paths_are_a_404_and_never_reach_coolwsd(front, upstream, path):
    answer = get(front, path)
    assert status(answer) in (404, 400), (path, answer[:80])
    assert upstream.seen() == 0, path


def test_the_decoding_reads_a_path_as_coolwsd_will():
    assert coolpass.decoded("/cool//cool/%43ONVERT-to") == "/cool/cool/convert-to"
    assert coolpass.decoded("/cool/cool/%252e%252e/x") is None
    assert coolpass.decoded("/cool/cool/x;y") is None
    assert coolpass.decoded("/cool/a b") is None
    deep = "%2e%2e"
    for _ in range(6):
        deep = deep.replace("%", "%25")  # seven levels of encoding: still changing after the rounds allowed
    assert coolpass.decoded(f"/cool/cool/{deep}/x") is None
    # a document's address, as coolwsd's own pages write it into the websocket path, is passed
    assert not coolpass.refused(f"/cool/cool/{DOC}/ws")
    assert not coolpass.refused(f"/cool/cool/{DOC}/42/dl/report.pdf")  # a download from the document's session
    assert not coolpass.refused("/cool/hosting/capabilities")
    assert not coolpass.refused("/cool/browser/42745e44dd/cool.html")
    assert not coolpass.refused("/cool/cool/clipboard")
    assert coolpass.refused("/cool/cool/convert-to/docx")
    # the websocket coolwsd's viewer tries first names the document in its query, which is read only there
    assert not coolpass.refused("/cool/cool/ws", f"WOPISrc={DOC}&access_token_ttl=0&compat=")
    assert coolpass.refused("/cool/cool/ws", "compat=")
    assert coolpass.refused("/cool/cool/convert-to", f"WOPISrc={DOC}")


def test_other_paths_and_methods(front, upstream):
    assert status(get(front, "/cool/browser/42745e44dd/cool.html?WOPISrc=x&lang=en")) == 200
    assert upstream.heads[0].startswith("GET /cool/browser/42745e44dd/cool.html?WOPISrc=x&lang=en HTTP/1.1")
    assert status(get(front, "/cool/x", method="PUT")) == 405
    assert status(get(front, "/cool/x", method="PATCH")) == 405
    assert status(get(front, "/other")) == 404
    assert upstream.seen() == 1


# ------------------------------------------------------------------------------------------------ headers
def test_nothing_of_novas_own_goes_to_coolwsd(front, upstream):
    answer = get(front, "/cool/browser/x/cool.html", "Cookie: nova_as=jo", "Authorization: Bearer abc",
                 "X-Tapas-Id: jo-1", "X-Javo-Thing: 1", "X-Nova-Peer: 10.0.0.1", "X-Nova-Selfcheck: tok",
                 "Forwarded: for=1.2.3.4", "X-Forwarded-For: 1.2.3.4", "X-Real-Ip: 1.2.3.4",
                 "Proxy-Authorization: x", "Expect: 100-continue", "X-Forwarded-Host: apps.example.org",
                 "X-Forwarded-Proto: https", "Accept: text/html", "Origin: https://apps.example.org")
    assert status(answer) == 200
    head = upstream.heads[0].lower()
    for gone in ("cookie", "authorization", "x-tapas", "x-javo", "x-nova", "forwarded:", "x-forwarded-for", "x-real-ip",
                 "proxy-authorization", "expect"):
        assert gone not in head, gone
    assert "\r\nhost: apps.example.org" in head and "x-forwarded-proto: https" in head
    assert "accept: text/html" in head and "origin: https://apps.example.org" in head
    assert head.count("connection:") == 1 and "connection: close" in head


def test_a_header_that_would_inject_another_is_refused(front, upstream):
    folded = get(front, "/cool/browser/x", "X-Thing: a", " X-Injected: yes")  # an obsolete folded line
    assert status(folded) == 400
    assert status(get(front, "/cool/browser/x", "X-Forwarded-Host: a.org\tb")) == 400  # not a host
    assert status(get(front, "/cool/browser/x", "X-Forwarded-Host: evil.org\x00x")) == 400
    get(front, "/cool/browser/x", "Bad Name: x", "Another\x01: y")  # not headers of the parser's (dropped), never written on
    assert "bad name" not in upstream.heads[-1].lower() and "another" not in upstream.heads[-1].lower()
    upstream.heads.clear()
    assert upstream.seen() == 0


# ------------------------------------------------------------------------------------------------ framing
def test_a_request_that_could_be_smuggled_is_refused(front, upstream):
    both = get(front, "/cool/browser/x", "Content-Length: 4", "Transfer-Encoding: chunked", method="POST",
               body=b"0\r\n\r\nGET /cool/cool/convert-to HTTP/1.1\r\nHost: x\r\n\r\n")
    assert status(both) == 400
    assert status(get(front, "/cool/browser/x", "Transfer-Encoding: chunked", method="POST", body=b"0\r\n\r\n")) == 501
    assert status(get(front, "/cool/browser/x", "Content-Length: 4", "Content-Length: 4", method="POST", body=b"abcd")) == 400
    for bad in ("+4", "0x4", "4 4", "-1", "\xb2"):
        assert status(get(front, "/cool/browser/x", f"Content-Length: {bad}", method="POST", body=b"abcd")) == 400, bad
    assert status(get(front, "/cool/browser/x", f"Content-Length: {coolpass.MAX_BODY + 1}", method="POST")) == 413
    assert status(get(front, "/cool/browser/x", "Host: second.example.org", method="POST")) == 400  # two Host headers
    assert upstream.seen() == 0


def test_a_body_is_sent_to_its_length_and_no_further(front, upstream):
    answer = get(front, "/cool/cool/clipboard", "Content-Length: 5", method="POST",
                 body=b"hello" + b"GET /cool/cool/convert-to HTTP/1.1\r\nHost: x\r\n\r\n")
    assert status(answer) == 200
    assert upstream.seen() == 1 and upstream.bodies == [b"hello"]
    assert "content-length: 5" in upstream.heads[0].lower()


# ------------------------------------------------------------------------------------------------ the prefix
def _tapas(monkeypatch):
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.setenv("NOVA_PUBLIC_URL", PUBLIC)


def test_the_apps_prefix_is_coolwsds_service_root(front, upstream, monkeypatch):
    _tapas(monkeypatch)
    assert coolpass.service_root() == PREFIX + "/cool"
    answer = get(front, "/cool/browser/x/cool.html", "X-Tapas-Id: jo-1", f"X-Forwarded-Prefix: {PREFIX}")
    assert status(answer) == 200
    assert upstream.heads[0].startswith(f"GET {PREFIX}/cool/browser/x/cool.html HTTP/1.1")
    assert "x-forwarded-prefix" in upstream.heads[0].lower()  # as coolwsd gets it from any proxy


def test_another_prefix_is_a_421(front, upstream, monkeypatch):
    _tapas(monkeypatch)
    for given in ("/u/other/app", "/u/owner/nova/extra", "/u/owner/../x", "/", "u/owner/nova", "/u/owner/nova/"):
        assert status(get(front, "/cool/browser/x", "X-Tapas-Id: jo-1", f"X-Forwarded-Prefix: {given}")) == 421, given
    assert upstream.seen() == 0
    # no prefix at all (subdomain mode) is passed under the service root
    assert status(get(front, "/cool/browser/x", "X-Tapas-Id: jo-1")) == 200


def test_in_tapas_mode_only_a_viewer_is_passed(front, upstream, monkeypatch):
    _tapas(monkeypatch)
    assert status(get(front, "/cool/browser/x", f"X-Forwarded-Prefix: {PREFIX}")) == 401
    assert status(get(front, "/cool/browser/x", "X-Tapas-Id:  ", f"X-Forwarded-Prefix: {PREFIX}")) == 401
    assert upstream.seen() == 0


def test_outside_tapas_mode_the_header_is_not_read(front, upstream):
    assert status(get(front, "/cool/browser/x", "X-Forwarded-Prefix: /anything")) == 200
    assert upstream.heads[0].startswith("GET /cool/browser/x HTTP/1.1")


# ------------------------------------------------------------------------------------------------ the answer
def test_only_the_referrer_policy_of_the_answer_is_changed(front, upstream):
    answer = get(front, "/cool/browser/x/cool.html")
    head, _, body = answer.partition(b"\r\n\r\n")
    assert b"Referrer-Policy: same-origin" in head and b"no-referrer" not in head
    assert b"X-Other: kept" in head and body == b"ok"


def test_coolwsd_that_is_down_or_silent_is_an_error_not_a_hang(front, upstream, monkeypatch):
    monkeypatch.setattr(coolpass, "HEAD_TIMEOUT", 0.5)
    upstream.mode = "silent"
    t = time.monotonic()
    assert status(get(front, "/cool/browser/x")) == 504
    assert time.monotonic() - t < 4
    upstream.close()
    monkeypatch.setenv("NOVA_COLLABORA_LOCAL", "127.0.0.1:1")
    assert status(get(front, "/cool/browser/x")) == 502


# ------------------------------------------------------------------------------------------------ a websocket
def _upgrade(port, path=f"/cool/cool/{DOC}/ws"):
    s = socket.create_connection(("127.0.0.1", port), timeout=10)
    s.sendall((f"GET {path} HTTP/1.1\r\nHost: apps.example.org\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\nCookie: nova_as=jo\r\n\r\n").encode())
    return s


def _read_head(s) -> bytes:
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += s.recv(4096)
    return buf


def test_a_websocket_upgrade_is_piped_both_ways_and_closed_with_the_browser(front, upstream):
    s = _upgrade(front)
    head = _read_head(s)
    assert head.startswith(b"HTTP/1.1 101")
    h = upstream.heads[0].lower()
    assert "upgrade: websocket" in h and "connection: upgrade" in h and "sec-websocket-key: dgh" in h
    assert "cookie" not in h
    s.sendall(b"frame one")
    assert s.recv(100) == b"FRAME ONE"
    s.sendall(b"frame two")
    assert s.recv(100) == b"FRAME TWO"
    s.close()  # the browser goes: the upstream connection must end too
    for _ in range(300):  # a condition, with room for a loaded machine
        if upstream.closed:
            break
        time.sleep(0.1)
    assert upstream.closed


def test_the_viewers_first_websocket_address_is_passed_for_a_document_at_nova(front, upstream):
    s = _upgrade(front, f"/cool/cool/ws?WOPISrc={DOC}&compat=")
    assert _read_head(s).startswith(b"HTTP/1.1 101")
    assert upstream.heads[0].startswith(f"GET /cool/cool/ws?WOPISrc={DOC}&compat= HTTP/1.1")
    s.close()
    assert status(get(front, f"/cool/cool/ws?WOPISrc={DOC}")) == 404  # only ever a websocket
    assert upstream.seen() == 1


def test_a_websocket_upgrade_that_is_not_one_is_refused(front, upstream):
    assert status(get(front, "/cool/browser/x", "Upgrade: h2c", "Connection: Upgrade")) == 400
    assert status(get(front, "/cool/browser/x", "Upgrade: websocket", "Content-Length: 3", method="POST", body=b"abc")) == 400
    assert status(get(front, "/cool/cool/convert-to", "Upgrade: websocket", "Connection: Upgrade")) == 404
    assert upstream.seen() == 0
