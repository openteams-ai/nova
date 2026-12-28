"""nova/webproxy.py: calls outside go through the web proxy the deployment names. The proxy here is a real one on 127.0.0.1 that
answers ``CONNECT`` and keeps what it was asked; the sites behind it are local too, reached only through the tests' own hook."""

from __future__ import annotations

import json
import shutil
import socket
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from nova import internet, mcp_client, outside, selfcheck, webproxy


class FakeProxy:
    """An HTTP proxy that answers CONNECT alone. ``to`` maps an address asked for to where it really goes; ``answer`` is sent
    instead of a tunnel."""

    def __init__(self):
        self.heads, self.to, self.answer = [], {}, None
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)   # wakes the thread that waits in accept; closing alone would leave it listening
        except OSError:
            pass
        self.sock.close()

    @property
    def asked(self) -> list[str]:
        return [h.split(" ")[1] for h in self.heads]

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn):
        with conn:
            head = b""
            while b"\r\n\r\n" not in head:
                got = conn.recv(4096)
                if not got:
                    return
                head += got
            self.heads.append(head.decode())
            if self.answer is not None:
                conn.sendall(self.answer)
                return
            host, _, port = self.asked[-1].rpartition(":")
            with socket.create_connection(self.to.get(self.asked[-1], (host.strip("[]"), int(port)))) as there:
                conn.sendall(b"HTTP/1.1 200 Connection established\r\nVia: 1.1 test\r\n\r\n")
                back = threading.Thread(target=self._pump, args=(there, conn), daemon=True)
                back.start()
                self._pump(conn, there)
                back.join()

    @staticmethod
    def _pump(a, b):
        try:
            while data := a.recv(65536):
                b.sendall(data)
            b.shutdown(socket.SHUT_WR)
        except OSError:
            pass


class _Site(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, status, body=b"", ctype="application/json", extra=()):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.hits.append((self.path, dict(self.headers)))
        if self.path.startswith("/away"):
            self._send(302, extra=[("Location", self.server.away)])
        elif self.path.startswith("/search"):
            self._send(200, json.dumps({"results": [{"title": "A", "url": "https://example.org/a", "content": "b"}]}).encode())
        elif self.path == "/page":
            self._send(200, b"<title>Tide</title><p>High water at noon.</p>", "text/html")
        else:
            self._send(200, b'{"ok": true}')

    def do_POST(self):
        said = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.hits.append((self.path, dict(self.headers)))
        result = ({"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "s", "version": "1"}}
                  if said.get("method") == "initialize" else {"tools": [{"name": "echo", "inputSchema": {"type": "object"}}]})
        self._send(200, json.dumps({"jsonrpc": "2.0", "id": said.get("id"), "result": result}).encode())


@pytest.fixture
def site():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    srv.daemon_threads, srv.hits, srv.away = True, [], ""
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    srv.port = srv.server_address[1]
    srv.url = f"http://127.0.0.1:{srv.port}"
    with mcp_client._allow_for_tests(f"127.0.0.1:{srv.port}"):
        yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def proxy(monkeypatch):
    p = FakeProxy()
    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{p.port}")
    monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{p.port}")
    yield p
    p.close()


# ------------------------------------------------------------------------------------------------- through it, and past it
def test_a_page_is_read_through_the_proxy(site, proxy):
    went = {}
    got = internet.fetch(f"{site.url}/page", {}, went=went)
    assert got["title"] == "Tide" and "High water at noon." in got["text"]
    assert proxy.asked == [f"127.0.0.1:{site.port}"] and went == {"via_proxy": True}


def test_with_no_proxy_named_nothing_is_different(site, proxy, monkeypatch):
    monkeypatch.delenv("HTTP_PROXY")   # HTTPS_PROXY is still there: it is for https alone
    went = {}
    assert internet.fetch(f"{site.url}/page", {}, went=went)["title"] == "Tide"
    assert proxy.asked == [] and went == {}


@pytest.mark.parametrize("said, direct", [("127.0.0.1", True), ("*", True), ("example.org, 127.0.0.1", True), ("example.org", False), ("", False)])
def test_no_proxy_names_what_is_reached_directly(site, proxy, monkeypatch, said, direct):
    monkeypatch.setenv("NO_PROXY", said)
    went = {}
    assert internet.fetch(f"{site.url}/page", {}, went=went)["title"] == "Tide"
    assert (proxy.asked == []) is direct and bool(went) is not direct


@pytest.mark.parametrize("host, direct", [("a.svc", True), ("deep.a.svc", True), ("svc.example.org", False), ("notsvc", False)])
def test_no_proxy_takes_a_whole_domain(proxy, monkeypatch, host, direct):
    monkeypatch.setenv("NO_PROXY", ".svc")
    assert (webproxy.named("https", host, 443) is None) is direct


def test_a_search_instance_beside_nova_is_never_asked_through_the_proxy(site, proxy, monkeypatch):
    monkeypatch.setattr(internet, "_TEST_REACHABLE", frozenset())   # so 127.0.0.1 is what it is: a private address
    [hit] = internet.search("tides", {"search": {"provider": "searxng", "url": site.url}})
    assert hit["url"] == "https://example.org/a" and proxy.asked == []


# ------------------------------------------------------------------------------------------------- the address checks stand
def test_the_proxy_is_given_the_checked_address_and_never_the_name(site, proxy, monkeypatch):
    looked = []
    monkeypatch.setattr(internet, "_resolve", lambda host, timeout=10: looked.append(host) or ["93.184.216.34"])
    proxy.to["93.184.216.34:80"] = ("127.0.0.1", site.port)
    assert internet.fetch("http://tide.example/page", {})["title"] == "Tide"
    assert proxy.asked == ["93.184.216.34:80"] and looked == ["tide.example"]
    assert "tide.example" not in "".join(proxy.heads) and site.hits[0][1]["Host"] == "tide.example"


def test_a_private_address_is_refused_before_the_proxy_hears_of_it(proxy, monkeypatch):
    monkeypatch.setattr(internet, "_resolve", lambda host, timeout=10: ["93.184.216.34", "10.0.0.7"])
    for url in ("https://inside.example/", "http://169.254.169.254/latest", "https://127.0.0.1/"):
        with pytest.raises(internet.Blocked):
            internet.fetch(url, {})
    assert proxy.asked == []


def test_a_redirect_is_checked_again_and_a_private_one_is_not_asked_for(site, proxy):
    site.away = "http://10.0.0.7/secret"
    with pytest.raises(internet.Blocked, match="private address"):
        internet.fetch(f"{site.url}/away", {})
    assert proxy.asked == [f"127.0.0.1:{site.port}"]


def test_the_next_address_is_tried_when_the_proxy_cannot_reach_the_first(site, proxy, monkeypatch):
    real, refused = proxy._one, []

    def first_fails(conn):
        if not refused:
            refused.append(conn.recv(4096).decode().split(" ")[1])
            conn.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            conn.close()
        else:
            real(conn)
    proxy._one = first_fails
    monkeypatch.setattr(internet, "_resolve", lambda host, timeout=10: ["2606:4700::1111", "93.184.216.34"])
    proxy.to["93.184.216.34:80"] = ("127.0.0.1", site.port)
    assert internet.fetch("http://tide.example/page", {})["title"] == "Tide"
    assert refused == ["[2606:4700::1111]:80"] and proxy.asked == ["93.184.216.34:80"]


@pytest.mark.skipif(not shutil.which("openssl"), reason="needs the openssl command to make a certificate")
def test_tls_is_with_the_real_host_and_its_certificate_is_still_checked(tmp_path, proxy, monkeypatch):
    key, crt = tmp_path / "k.pem", tmp_path / "c.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(crt), "-days", "1",
                    "-subj", "/CN=tls.example", "-addext", "subjectAltName=DNS:tls.example"], check=True, capture_output=True)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(crt, key)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    srv.daemon_threads, srv.hits = True, []
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(internet, "_resolve", lambda host, timeout=10: ["93.184.216.34"])
        proxy.to["93.184.216.34:443"] = ("127.0.0.1", srv.server_address[1])
        with pytest.raises(internet.Failed, match="certificate of tls.example is not valid"):
            internet.fetch("https://tls.example/page", {})
        trusting = ssl.create_default_context(cafile=str(crt))
        monkeypatch.setattr(internet.ssl, "create_default_context", lambda *a, **k: trusting)
        assert internet.fetch("https://tls.example/page", {})["title"] == "Tide"
        with pytest.raises(internet.Failed, match="certificate of other.example is not valid"):
            internet.fetch("https://other.example/page", {})
    finally:
        srv.shutdown()
        srv.server_close()
    assert proxy.asked == ["93.184.216.34:443"] * 3 and [p for p, _ in srv.hits] == ["/page"]


# ------------------------------------------------------------------------------------------------- when the proxy does not serve
@pytest.mark.parametrize("answer, words", [
    (b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n", r"refused the connection \(HTTP 403\)"),
    (b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n", r"refused the connection \(HTTP 407\)"),
    (b"HTTP/1.1 302 Found\r\nLocation: http://10.0.0.7/\r\n\r\n", r"refused the connection \(HTTP 302\)"),
    (b"\x05\xff", "did not answer as an HTTP proxy does"),
    (b"SSH-2.0-x\r\n\r\n", "did not answer as an HTTP proxy does"),
    (b"HTTP/1.1 200 OK\r\n" + b"X: y\r\n" * 4000, "did not answer as an HTTP proxy does"),
    (b"", "did not answer as an HTTP proxy does"),
])
def test_a_proxy_that_refuses_or_is_not_one_fails_in_words(site, proxy, answer, words):
    proxy.answer = answer
    went = {}
    with pytest.raises(internet.Failed, match=words) as e:
        internet.fetch(f"{site.url}/page", {}, went=went)
    assert f"the web proxy 127.0.0.1:{proxy.port}" in str(e.value) and site.hits == [] and went == {"via_proxy": True}


def test_a_proxy_that_is_down_is_named_and_nova_does_not_go_round_it(site, monkeypatch):
    with socket.socket() as held:   # a port that is taken and that nothing listens on: refused, every time
        held.bind(("127.0.0.1", 0))
        gone = held.getsockname()[1]
        monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{gone}")
        with pytest.raises(internet.Failed, match=f"the web proxy 127.0.0.1:{gone} did not answer"):
            internet.fetch(f"{site.url}/page", {})
    assert site.hits == []


def test_a_proxy_that_says_nothing_is_dropped_in_time(site, monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as mute:   # it takes the connection and never answers
        monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{mute.getsockname()[1]}")
        monkeypatch.setattr(internet, "IDLE", 0.3)
        start = time.monotonic()
        with pytest.raises(internet.Failed, match="did not answer"):
            internet.fetch(f"{site.url}/page", {})
        assert time.monotonic() - start < internet.MAX_REDIRECTS * 2


@pytest.mark.parametrize("value, words", [
    ("socks5://127.0.0.1:1080", "an HTTP proxy is needed"), ("https://proxy.example:443", "an HTTP proxy is needed"),
    ("http://", "not the address of a proxy"), ("http://proxy.example:port", "not the address of a proxy")])
def test_a_setting_nova_cannot_use_is_said_and_nothing_goes_out(site, monkeypatch, value, words):
    monkeypatch.setenv("HTTP_PROXY", value)
    with pytest.raises(internet.Failed, match=words):
        internet.fetch(f"{site.url}/page", {})
    assert site.hits == []


def test_a_proxys_password_is_sent_to_it_and_is_in_no_message(site, proxy, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", f"http://nova:p%40ss-WORD@127.0.0.1:{proxy.port}")
    internet.fetch(f"{site.url}/page", {})
    assert "Proxy-Authorization: Basic bm92YTpwQHNzLVdPUkQ=\r\n" in proxy.heads[0]   # nova:p@ss-WORD
    assert not any("Proxy-Authorization" in h for _, h in site.hits)
    proxy.answer = b"HTTP/1.1 407 No\r\n\r\n"
    with pytest.raises(internet.Failed) as e:
        internet.fetch(f"{site.url}/page", {})
    monkeypatch.setenv("HTTP_PROXY", f"socks5://nova:p%40ss-WORD@127.0.0.1:{proxy.port}")
    with pytest.raises(internet.Failed) as f:
        internet.fetch(f"{site.url}/page", {})
    assert not any(w in str(x.value) for x in (e, f) for w in ("p%40ss", "p@ss", "bm92"))


# ------------------------------------------------------------------------------------------------- the other clients
def _calls(hub):
    return [e["data"] for e in hub.db.events.find({"action": "outside.called"}, sort="seq")]


def test_an_outside_service_goes_by_the_proxy_and_the_track_says_so(hub, site, proxy, monkeypatch):
    monkeypatch.setenv("OUTSIDE_READ", "read-token-AAAA1111")
    svc = hub.outside("fake", base=f"{site.url}/api", read_env="OUTSIDE_READ")
    assert svc.get("/ok")[2] == {"ok": True}
    assert proxy.asked == [f"127.0.0.1:{site.port}"] and "read-token" not in "".join(proxy.heads[0])   # the head of CONNECT alone
    proxy.answer = b"HTTP/1.1 403 No\r\n\r\n"
    with pytest.raises(outside.Failed, match=r"the web proxy .* refused the connection \(HTTP 403\)"):
        svc.get("/ok")
    monkeypatch.setenv("OUTSIDE_READ", "")
    with pytest.raises(outside.Unset):   # nothing was sent, so by no proxy either, whatever the call before it did
        svc.get("/ok")
    monkeypatch.setenv("OUTSIDE_READ", "read-token-AAAA1111")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    svc.get("/ok")
    assert [(c["status"], c.get("error"), c.get("via_proxy")) for c in _calls(hub)] == [
        (200, None, True), (None, "Failed", True), (None, "Unset", None), (200, None, None)]


def test_a_watched_page_read_by_the_proxy_says_so_on_the_track(hub, site, proxy, monkeypatch):
    hub.read_page(f"{site.url}/page")
    monkeypatch.setenv("NO_PROXY", "*")
    hub.read_page(f"{site.url}/page")
    assert [c.get("via_proxy") for c in _calls(hub)] == [True, None] and len(proxy.asked) == 1


def test_an_outside_mcp_server_is_reached_by_the_proxy(site, proxy):
    got = mcp_client.list_tools({"id": "s", "transport": "http", "url": f"{site.url}/mcp"})
    assert [t["name"] for t in got] == ["echo"]
    assert proxy.asked and set(proxy.asked) == {f"127.0.0.1:{site.port}"} and len(proxy.asked) == len(site.hits)
    proxy.answer = b"HTTP/1.1 403 No\r\n\r\n"
    with pytest.raises(mcp_client.McpError, match="the web proxy .* refused the connection"):
        mcp_client.list_tools({"id": "s", "transport": "http", "url": f"{site.url}/mcp"})


def test_the_self_check_asks_for_the_outside_hosts_through_the_proxy(proxy, monkeypatch):
    monkeypatch.setattr(selfcheck, "OUTSIDE_HOSTS", ("api.example.org",))
    proxy.answer = b"HTTP/1.1 403 No\r\n\r\n"
    with pytest.raises(selfcheck.CheckFailed, match=r"no TLS handshake with api.example.org \(ProxyError\)"):
        selfcheck.outside_hosts(None)
    assert proxy.asked == ["api.example.org:443"]   # by name: the hosts Nova's own code names, as its model calls ask for them
