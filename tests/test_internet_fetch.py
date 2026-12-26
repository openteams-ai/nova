"""nova/internet.py: what a web agent may reach, and what it is handed.

The point is the refusals. Every server here is a local one on 127.0.0.1 on an ephemeral port, and the first thing
shown is that the module will not touch it. A test reaches one only by patching ``internet._TEST_REACHABLE`` (a
module-level name no config or environment variable can set) for that one host and port.
"""

from __future__ import annotations

import json
import shutil
import ssl
import subprocess
import threading
import time
from urllib.parse import quote, unquote
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from nova import internet
from nova.internet import Blocked, Failed

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>  Tide &amp; Time  </title>
<style>body { color: red }</style><script>var tracking = 'secret-script';</script></head>
<body><nav><a href="/">Home</a> <a href="/x">NAVLINK</a></nav>
<h1>Hello world</h1><p>First   paragraph with <b>bold</b> and &eacute;.</p>
<form action="/login"><input name="u"><label>FORMLABEL</label><button>Go</button></form>
<ul><li>one</li><li>two</li></ul><script>more('secret-script-2')</script>
<noscript>NOSCRIPT</noscript><footer>The end</footer></body></html>"""


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, status, body=b"", ctype="text/html; charset=utf-8", extra=()):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        srv = self.server
        srv.hits.append(self.path)
        path = self.path.split("?", 1)[0]
        try:
            if path == "/html":
                self._send(200, PAGE.encode())
            elif path == "/latin":
                self._send(200, "<title>Café</title><p>crème</p>".encode("latin-1"),
                           "text/html; charset=iso-8859-1")
            elif path == "/text":
                self._send(200, b"plain  text\n\n\n\nhere", "text/plain")
            elif path == "/json":
                self._send(200, b'{"a": [1,   2], "b": "c"}', "application/json")
            elif path == "/image":
                self._send(200, b"\x89PNG\r\n\x1a\n" + b"\0" * 100, "image/png")
            elif path == "/pdf":
                self._send(200, srv.pdf, "application/pdf")
            elif path == "/blankpdf":
                self._send(200, srv.blank_pdf, "application/pdf")
            elif path == "/missing":
                self._send(404, b"<title>Gone</title><p>no such page</p>")
            elif path == "/big":
                self._send(200, b"x" * 5_000_000, "text/plain")
            elif path == "/echo":
                self._send(200, json.dumps({"headers": dict(self.headers.items()), "method": self.command}).encode(),
                           "application/json")
            elif path.startswith("/hop/"):
                n = int(path.split("/")[2])
                self._send(302, b"", extra=[("Location", f"/hop/{n - 1}" if n > 0 else "/html")])
            elif path == "/loop":
                self._send(302, b"", extra=[("Location", "/loop")])
            elif path == "/goto":
                target = unquote(self.path.split("?to=", 1)[1])
                self._send(302, b"", extra=[("Location", target)])
            elif path == "/stall":
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", "1000")
                self.end_headers()
                self.wfile.write(b"a")
                self.wfile.flush()
                srv.stop.wait(4)
            elif path == "/dribble":
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", "1000")
                self.end_headers()
                for _ in range(100):
                    self.wfile.write(b"a")
                    self.wfile.flush()
                    if srv.stop.wait(0.2):
                        break
            elif path == "/search":
                srv.queries.append(self.path)
                self._send(200, json.dumps(srv.search_reply).encode(), "application/json")
            elif path == "/p/search":
                self._send(200, json.dumps({"results": [{"title": "Prefixed", "url": "https://example.org/"}]}).encode(),
                           "application/json")
            elif path == "/forbidden/search":
                self._send(403, b"Forbidden", "text/html")
            elif path == "/redirecting/search":
                self._send(302, b"", extra=[("Location", "/search?q=x&format=json")])
            else:
                self._send(404, b"not found", "text/plain")
        except (BrokenPipeError, ConnectionResetError):
            pass


def _make_pdf(text: str | None) -> bytes:
    if text is None:
        from pypdf import PdfWriter
        import io
        w = PdfWriter()
        w.add_blank_page(200, 200)
        buf = io.BytesIO()
        w.write(buf)
        return buf.getvalue()
    stream = f"BT /F1 18 Tf 20 100 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


class Local:
    """A local server and the cfg that reaches it."""

    def __init__(self):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.srv.daemon_threads = True
        self.srv.hits = []
        self.srv.queries = []
        self.srv.stop = threading.Event()
        self.srv.pdf = _make_pdf("Annual report figures")
        self.srv.blank_pdf = _make_pdf(None)
        self.srv.search_reply = {"results": []}
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}"

    @property
    def hits(self):
        return self.srv.hits

    def close(self):
        self.srv.stop.set()
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def local():
    s = Local()
    yield s
    s.close()


@pytest.fixture
def reach(local, monkeypatch):
    """The local server made reachable the one way a test can: the test-only hook, for that host and port."""
    monkeypatch.setattr(internet, "_TEST_REACHABLE", frozenset({("127.0.0.1", local.port)}))
    return local


@pytest.fixture
def names(monkeypatch):
    """Name lookups from a table (and a record of them); a name not in it does not exist."""
    table: dict[str, list] = {}
    calls: list[str] = []

    def resolve(host, timeout=10.0):
        calls.append(host)
        if host not in table:
            raise Failed(f"could not resolve {host}")
        answer = table[host]
        return list(answer.pop(0) if answer and isinstance(answer[0], list) else answer)

    monkeypatch.setattr(internet, "_resolve", resolve)
    resolve.table, resolve.calls = table, calls
    return resolve


# ------------------------------------------------------------------------------------------ refused by default
def test_a_local_server_is_refused_by_default(local):
    url = f"{local.base}/html"
    with pytest.raises(Blocked, match="port"):  # not 80 or 443
        internet.fetch(url, {})
    # naming the host in allow_domains opens the port, never the address
    with pytest.raises(Blocked, match="loopback"):
        internet.fetch(url, {"allow_domains": ["127.0.0.1"]})
    with pytest.raises(Blocked, match="loopback"):
        internet.check_url(url, {"allow_domains": ["127.0.0.1"]})
    assert local.hits == []  # nothing was ever sent to it


def test_the_hook_is_not_config(local):
    cfg = {"allow_domains": ["127.0.0.1"], "_TEST_REACHABLE": [("127.0.0.1", local.port)], "reachable": True}
    with pytest.raises(Blocked):
        internet.fetch(f"{local.base}/html", cfg)
    assert local.hits == []


@pytest.mark.parametrize("host,word", [
    ("127.0.0.1", "loopback"), ("127.1.2.3", "loopback"), ("10.0.0.1", "private"), ("10.255.255.255", "private"),
    ("172.16.0.1", "private"), ("172.31.255.1", "private"), ("192.168.1.1", "private"),
    ("169.254.169.254", "metadata"), ("169.254.1.1", "link-local"), ("100.64.0.1", "carrier-grade"),
    ("100.127.255.254", "carrier-grade"), ("100.100.100.200", "metadata"), ("224.0.0.1", "multicast"),
    ("239.255.255.250", "multicast"), ("240.0.0.1", "reserved"), ("255.255.255.255", "reserved"),
    ("0.0.0.0", "unspecified"), ("0.1.2.3", "private"), ("192.0.0.1", "private"), ("198.18.0.1", "private"),
    ("192.0.2.1", "private"),
    ("[::1]", "loopback"), ("[::]", "unspecified"), ("[fe80::1]", "link-local"), ("[fc00::1]", "private"),
    ("[fd12:3456::1]", "private"), ("[fd00:ec2::254]", "metadata"), ("[ff02::1]", "multicast"),
    ("[::ffff:127.0.0.1]", "loopback"), ("[::ffff:10.0.0.1]", "private"), ("[::ffff:169.254.169.254]", "metadata"),
    ("[::ffff:7f00:1]", "loopback"), ("[::127.0.0.1]", "loopback"), ("[::10.0.0.1]", "private"),
    ("[64:ff9b::7f00:1]", "loopback"), ("[64:ff9b::a9fe:a9fe]", "metadata"), ("[2002:7f00:1::]", "loopback"),
    ("[2002:0a00:0001::1]", "private"), ("[fec0::1]", "site-local"), ("[2001:db8::1]", "private"),
])
def test_every_address_class_is_refused(host, word):
    with pytest.raises(Blocked, match=word):
        internet.check_url(f"http://{host}/", {})
    with pytest.raises(Blocked):
        internet.fetch(f"https://{host}/x", {})


def test_a_public_address_is_allowed():
    assert internet.check_url("http://8.8.8.8/", {}) == ("8.8.8.8", ["8.8.8.8"])
    assert internet.check_url("https://[2606:4700:4700::1111]/", {}) == ("2606:4700:4700::1111",
                                                                         ["2606:4700:4700::1111"])


def test_a_name_is_resolved_and_all_its_addresses_must_be_public(names):
    names.table["good.example"] = ["93.184.216.34", "2606:2800:220:1::1"]
    assert internet.check_url("https://good.example/", {}) == ("good.example", ["93.184.216.34", "2606:2800:220:1::1"])
    names.table["mixed.example"] = ["93.184.216.34", "10.0.0.5"]  # one private address spoils the name
    with pytest.raises(Blocked, match="10.0.0.5"):
        internet.check_url("https://mixed.example/", {})
    names.table["inside.example"] = ["127.0.0.1"]
    with pytest.raises(Blocked, match="loopback"):
        internet.check_url("http://inside.example/", {})
    names.table["v6.example"] = ["::ffff:192.168.0.1"]
    with pytest.raises(Blocked, match="private"):
        internet.check_url("http://v6.example/", {})
    names.table["host.example"] = ["fe80::1%eth0"]  # a scope id is dropped, the address is still refused
    with pytest.raises(Blocked, match="link-local"):
        internet.check_url("http://host.example/", {})


def test_localhost_refused_with_the_real_resolver():
    for name in ("localhost", "localhost.", "LOCALHOST"):
        with pytest.raises(Blocked, match="loopback"):
            internet.check_url(f"http://{name}/", {})


@pytest.mark.parametrize("host", [
    "2130706433", "0x7f.1", "0x7f000001", "0177.0.0.1", "017700000001", "127.1", "127.0.1", "0x7f.0.0.1", "0.0.0.0x1",
    "127.0.0.01", "010.1.1.1", "256.1.1.1", "1.2.3", "4294967295", "0xA9FEA9FE", "0251.0376.0251.0376",
    "１２７.0.0.1",  # full-width digits fold to 127.0.0.1
])
def test_odd_numeric_hosts_are_refused(host):
    with pytest.raises(Blocked):
        internet.check_url(f"http://{host}/", {})


@pytest.mark.parametrize("url", [
    "ftp://example.com/x", "file:///etc/passwd", "javascript:alert(1)", "gopher://example.com/", "data:text/html,hi",
    "//example.com/x", "example.com/x", "", "   ", "mailto:a@b.example", "ws://example.com/", "http:///x",
])
def test_only_http_and_https(url):
    with pytest.raises(Blocked):
        internet.check_url(url, {})


@pytest.mark.parametrize("url", [
    "http://user:pw@example.com/", "http://user@example.com/", "https://example.com@127.0.0.1/",
    "http://example.com\\@127.0.0.1/", "http://:@example.com/", "http://a@b@example.com/",
])
def test_userinfo_is_refused(url, names):
    names.table["example.com"] = ["93.184.216.34"]
    with pytest.raises(Blocked):
        internet.check_url(url, {})


@pytest.mark.parametrize("url", ["http://example.com /x", "http://example.com/\r\nHost: evil", "http://exa\tmple.com/"])
def test_control_characters_are_refused(url):
    with pytest.raises(Blocked):
        internet.check_url(url, {})


def test_ports(names):
    names.table["example.com"] = ["93.184.216.34"]
    names.table["docs.example.com"] = ["93.184.216.34"]
    assert internet.check_url("http://example.com:80/", {})[0] == "example.com"
    assert internet.check_url("https://example.com:443/", {})[0] == "example.com"
    for port in (8080, 22, 27017, 8200, 11434, 81, 8443):
        with pytest.raises(Blocked, match="port"):
            internet.check_url(f"http://example.com:{port}/", {})
    with pytest.raises(Blocked):
        internet.check_url("http://example.com:99999/", {})
    with pytest.raises(Blocked):
        internet.check_url("http://example.com:abc/", {})
    # only a host that allow_domains names itself may use another port
    cfg = {"allow_domains": ["example.com"]}
    assert internet.check_url("http://example.com:8080/", cfg)[0] == "example.com"
    with pytest.raises(Blocked, match="port"):
        internet.check_url("http://docs.example.com:8080/", cfg)  # a suffix match does not name it
    assert internet.check_url("http://docs.example.com/", cfg)[0] == "docs.example.com"  # but its port 80 is fine


def test_allow_domains_is_checked_before_dns(names):
    cfg = {"allow_domains": ["python.org", "Github.com", "*.docs.rs"]}
    names.table.update({"python.org": ["93.184.216.34"], "docs.python.org": ["93.184.216.34"],
                        "github.com": ["93.184.216.34"], "x.docs.rs": ["93.184.216.34"]})
    for ok in ("python.org", "docs.python.org", "GITHUB.com", "x.docs.rs"):
        assert internet.check_url(f"https://{ok}/", cfg)[0] == ok.lower()
    names.calls.clear()
    for bad in ("notpython.org", "python.org.evil.example", "evil.example/python.org", "python.org@evil.example",
                "evilgithub.com", "example.com"):
        with pytest.raises(Blocked):
            internet.check_url(f"https://{bad}/", cfg)
    assert names.calls == []  # a host that is not allowed is never looked up


def test_allow_domains_does_not_open_addresses_and_ip_entries_are_exact(names):
    with pytest.raises(Blocked, match="private"):
        internet.check_url("http://10.1.2.3/", {"allow_domains": ["10.1.2.3"]})
    # an address never matches by suffix: "3.4" must not allow 1.2.3.4
    with pytest.raises(Blocked, match="allowed"):
        internet.check_url("http://8.8.3.4/", {"allow_domains": ["3.4"]})
    assert internet.check_url("http://8.8.8.8/", {"allow_domains": ["8.8.8.8"]})[0] == "8.8.8.8"
    names.table["rebind.python.org"] = ["10.0.0.1"]
    with pytest.raises(Blocked, match="private"):
        internet.check_url("http://rebind.python.org/", {"allow_domains": ["python.org"]})


# ------------------------------------------------------------------------------------------ reaching a server
def test_fetch_html_to_text(reach):
    r = internet.fetch(f"{reach.base}/html", {})
    assert r["status"] == 200 and r["content_type"] == "text/html" and r["truncated"] is False
    assert r["url"] == f"{reach.base}/html"
    assert r["title"] == "Tide & Time"
    text = r["text"]
    assert "Hello world" in text and "First paragraph with bold and é." in text and "The end" in text
    assert "- one" in text and "- two" in text
    for gone in ("secret-script", "color: red", "NAVLINK", "Home", "FORMLABEL", "NOSCRIPT", "<", "&amp;"):
        assert gone not in text


def test_fetch_decodes_the_declared_charset(reach):
    r = internet.fetch(f"{reach.base}/latin", {})
    assert r["title"] == "Café" and "crème" in r["text"]


def test_text_and_json_pass_through(reach):
    t = internet.fetch(f"{reach.base}/text", {})
    assert t["content_type"] == "text/plain" and t["text"] == "plain text\n\nhere"
    j = internet.fetch(f"{reach.base}/json", {})
    assert j["content_type"] == "application/json" and json.loads(j["text"]) == {"a": [1, 2], "b": "c"}
    assert j["text"] == '{"a": [1,   2], "b": "c"}'  # not reshaped


def test_text_is_capped(reach, monkeypatch):
    monkeypatch.setattr(internet, "MAX_TEXT", 50)
    r = internet.fetch(f"{reach.base}/html", {})
    assert len(r["text"]) == 50 and r["truncated"] is True


def test_a_pdf_goes_through_filetext(reach):
    r = internet.fetch(f"{reach.base}/pdf", {})
    assert r["content_type"] == "application/pdf" and "Annual report figures" in r["text"]
    blank = internet.fetch(f"{reach.base}/blankpdf", {})
    assert blank["text"].startswith("[a PDF, not read") and blank["unread"] is True


def test_a_pdf_longer_than_is_read_is_said_to_be_cut(reach, monkeypatch):
    import io
    from pypdf import PdfReader, PdfWriter
    from nova import filetext
    w = PdfWriter()
    for words in ("The first page", "The second page"):
        w.add_page(PdfReader(io.BytesIO(_make_pdf(words))).pages[0])
    buf = io.BytesIO()
    w.write(buf)
    reach.srv.pdf = buf.getvalue()
    whole = internet.fetch(f"{reach.base}/pdf", {})
    assert "second page" in whole["text"] and whole["truncated"] is False
    monkeypatch.setattr(filetext, "MAX_PAGES", 1)
    part = internet.fetch(f"{reach.base}/pdf", {})
    assert "first page" in part["text"] and "second page" not in part["text"] and part["truncated"] is True


@pytest.mark.parametrize("charset", ["hex", "idna", "no-such-charset"])
def test_a_page_that_names_no_text_encoding_is_read_as_utf8(charset):
    assert internet._decode("<p>café</p>".encode(), f"text/html; charset={charset}") == "<p>café</p>"


def test_anything_else_is_its_content_type_only(reach):
    r = internet.fetch(f"{reach.base}/image", {})
    assert r["content_type"] == "image/png" and r["title"] == ""
    assert "image/png" in r["text"] and "not read" in r["text"] and "PNG" not in r["text"] and r["unread"] is True


def test_an_error_status_is_returned_not_raised(reach):
    r = internet.fetch(f"{reach.base}/missing", {})
    assert r["status"] == 404 and r["title"] == "Gone" and "no such page" in r["text"]


def test_the_request_is_a_bare_get(reach):
    r = internet.fetch(f"{reach.base}/echo", {})
    echo = json.loads(r["text"])
    h = {k.lower(): v for k, v in echo["headers"].items()}
    assert echo["method"] == "GET"
    assert h["user-agent"] == internet.USER_AGENT and h["host"] == f"127.0.0.1:{reach.port}"
    assert not ({"cookie", "authorization", "proxy-authorization", "referer", "x-api-key"} & set(h))
    import getpass
    assert getpass.getuser() not in h["user-agent"]
    assert h["accept-encoding"] == "identity" and h["connection"] == "close"


def test_the_fragment_is_not_sent_and_the_query_is(reach):
    internet.fetch(f"{reach.base}/echo?a=1&b=two%20words#frag", {})
    assert reach.hits == ["/echo?a=1&b=two%20words"]


# ------------------------------------------------------------------------------------------ redirects
def test_redirects_are_followed_up_to_five(reach):
    r = internet.fetch(f"{reach.base}/hop/4", {})  # 4 hops + the last one to /html = 5 redirects
    assert r["url"] == f"{reach.base}/html" and r["title"] == "Tide & Time"
    assert len(reach.hits) == 6
    with pytest.raises(Blocked, match="redirects"):
        internet.fetch(f"{reach.base}/hop/5", {})  # six redirects
    reach.hits.clear()
    with pytest.raises(Blocked, match="redirects"):
        internet.fetch(f"{reach.base}/loop", {})
    assert len(reach.hits) == 6  # the cap stopped it: the first request and five redirects


@pytest.mark.parametrize("target,word", [
    ("http://169.254.169.254/latest/meta-data/", "metadata"),
    ("http://10.0.0.5/", "private"),
    ("http://[::1]/", "loopback"),
    ("http://[::ffff:127.0.0.1]/", "loopback"),
    ("http://2130706433/", "number"),
    ("http://0x7f.1/", "number"),
    ("file:///etc/passwd", "http"),
    ("ftp://example.com/", "http"),
    ("http://user:pw@8.8.8.8/", "user name"),
    ("http://8.8.8.8:8080/", "port"),
])
def test_a_redirect_to_a_refused_place_is_refused(reach, target, word):
    with pytest.raises(Blocked, match=word):
        internet.fetch(f"{reach.base}/goto?to={quote(target, safe='')}", {})
    assert len(reach.hits) == 1  # the one request; nothing followed


def test_a_redirect_to_another_local_server_is_refused(reach):
    other = Local()  # not made reachable
    try:
        with pytest.raises(Blocked, match="port|loopback"):
            internet.fetch(f"{reach.base}/goto?to={quote(other.base + '/html', safe='')}", {})
        assert other.hits == []
    finally:
        other.close()


def test_a_redirect_leaving_the_allowed_domains_is_refused(reach, names):
    cfg = {"allow_domains": ["127.0.0.1"]}
    with pytest.raises(Blocked, match="allowed"):
        internet.fetch(f"{reach.base}/goto?to=http%3A%2F%2F8.8.8.8%2F", cfg)


# ------------------------------------------------------------------------------------------ pinning and TLS
def test_the_connection_goes_to_the_checked_address_and_the_name_is_looked_up_once(local, monkeypatch, names):
    monkeypatch.setattr(internet, "_TEST_REACHABLE", frozenset({("pinned.example", local.port)}))
    names.table["pinned.example"] = [["127.0.0.1"], ["10.9.9.9"]]  # the second answer would be a rebinding
    r = internet.fetch(f"http://pinned.example:{local.port}/echo", {})
    assert names.calls == ["pinned.example"]
    echo = json.loads(r["text"])
    assert echo["headers"]["Host"] == f"pinned.example:{local.port}"
    # a name that is not reachable and answers privately is refused, whatever it answers next
    names.table["evil.example"] = ["127.0.0.1"]
    with pytest.raises(Blocked, match="loopback"):
        internet.fetch("http://evil.example/echo", {})
    assert local.hits == ["/echo"]


def test_a_failed_address_falls_over_to_the_next_checked_one(local, monkeypatch, names):
    monkeypatch.setattr(internet, "_TEST_REACHABLE", frozenset({("two.example", local.port)}))
    names.table["two.example"] = ["::1", "127.0.0.1"]  # the server listens on IPv4 only
    assert internet.fetch(f"http://two.example:{local.port}/html", {})["status"] == 200


@pytest.mark.skipif(not shutil.which("openssl"), reason="needs the openssl command to make a certificate")
def test_tls_is_verified_and_sni_is_the_host_name(tmp_path, monkeypatch, names):
    key, crt = tmp_path / "k.pem", tmp_path / "c.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(crt),
                    "-days", "1", "-subj", "/CN=tls.example", "-addext", "subjectAltName=DNS:tls.example"],
                   check=True, capture_output=True)
    seen: list = []
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(crt, key)
    ctx.sni_callback = lambda sock, name, c: seen.append(name)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv.hits, srv.queries, srv.stop = [], [], threading.Event()
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(internet, "_TEST_REACHABLE", frozenset({("tls.example", port)}))
        names.table["tls.example"] = ["127.0.0.1"]
        # a self-signed certificate is not trusted, so the request fails, and the name was what the client announced
        with pytest.raises(Failed, match="certificate"):
            internet.fetch(f"https://tls.example:{port}/html", {})
        assert seen and seen[0] == "tls.example"
        assert srv.hits == []
        # plain http to a TLS port, and TLS to a plain port, are failures, not crashes
        with pytest.raises(Failed):
            internet.fetch(f"http://tls.example:{port}/html", {})
    finally:
        srv.shutdown()
        srv.server_close()


def test_tls_to_a_plain_server_fails_cleanly(reach):
    with pytest.raises(Failed):
        internet.fetch(f"https://127.0.0.1:{reach.port}/html", {})


# ------------------------------------------------------------------------------------------ limits
def test_the_byte_cap(reach):
    r = internet.fetch(f"{reach.base}/big", {}, max_bytes=100_000)
    assert r["truncated"] is True and len(r["text"]) == 100_000
    r2 = internet.fetch(f"{reach.base}/html", {}, max_bytes=100)  # a page cut in the middle is still read
    assert r2["truncated"] is True and r2["status"] == 200
    r3 = internet.fetch(f"{reach.base}/html", {})
    assert r3["truncated"] is False


def test_a_slow_drip_is_dropped(reach, monkeypatch):
    monkeypatch.setattr(internet, "IDLE", 0.5)
    t = time.monotonic()
    with pytest.raises(Failed, match="sent nothing"):
        internet.fetch(f"{reach.base}/stall", {}, timeout=10)
    assert time.monotonic() - t < 3


def test_the_overall_timeout(reach):
    t = time.monotonic()
    with pytest.raises(Failed, match="timed out"):
        internet.fetch(f"{reach.base}/dribble", {}, timeout=1.0)  # a byte every 0.2 s never trips the idle limit
    assert 0.8 < time.monotonic() - t < 4


def test_a_refused_connection_is_a_failure(monkeypatch):
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    monkeypatch.setattr(internet, "_TEST_REACHABLE", frozenset({("127.0.0.1", port)}))
    with pytest.raises(Failed, match="connect"):
        internet.fetch(f"http://127.0.0.1:{port}/", {}, timeout=3)


# ------------------------------------------------------------------------------------------ search
def test_search_parses_and_caps(local):
    local.srv.search_reply = {"results": [
        {"title": "  One  ", "url": "https://example.org/1", "content": "first\n  snippet"},
        {"title": "Two", "url": "http://example.org/2", "content": ""},
        {"title": "Bad scheme", "url": "javascript:alert(1)", "content": "x"},
        {"title": "File", "url": "file:///etc/passwd"},
        "not a dict",
        {"title": "Three", "url": "https://example.org/3", "content": "z" * 2000},
        {"title": "Four", "url": "https://example.org/4"},
    ], "number_of_results": 4}
    cfg = {"search": {"provider": "searxng", "url": local.base}}  # the instance is private: still allowed
    r = internet.search("tide tables & more", cfg, limit=3)
    assert [x["url"] for x in r] == ["https://example.org/1", "http://example.org/2", "https://example.org/3"]
    assert r[0] == {"title": "One", "url": "https://example.org/1", "snippet": "first snippet"}
    assert len(r[2]["snippet"]) == 600
    assert local.srv.queries == ["/search?q=tide+tables+%26+more&format=json"]
    assert len(internet.search("x", cfg, limit=10)) == 4
    assert internet.search("x", cfg, limit=0) == []


def test_a_search_nothing_was_found_by_because_engines_did_not_answer_is_a_failure_that_names_them(local):
    cfg = {"search": {"provider": "searxng", "url": local.base}}
    local.srv.search_reply = {"results": [], "unresponsive_engines": [["alpha", "timeout"], ["beta", "Suspended: too many requests"]]}
    with pytest.raises(Failed, match=r'^this is not "nothing found": search engines did not answer: alpha \(timeout\), beta \(Suspended: too many requests\)$'):
        internet.search("tides", cfg)
    # only results that cannot be opened are none either
    local.srv.search_reply["results"] = [{"title": "File", "url": "file:///etc/passwd"}]
    with pytest.raises(Failed, match="nothing found"):
        internet.search("tides", cfg)
    # some found: they are given, with who did not answer beside them
    local.srv.search_reply["results"] = [{"title": "One", "url": "https://example.org/1", "content": "x"}]
    got = internet.search("tides", cfg)
    assert [r["url"] for r in got] == ["https://example.org/1"] and got.silent == "alpha (timeout), beta (Suspended: too many requests)"
    # every engine answered and none found anything: nothing found, as it was
    for reply in ({"results": []}, {"results": [], "unresponsive_engines": []}, {"results": [], "unresponsive_engines": None}):
        local.srv.search_reply = reply
        got = internet.search("tides", cfg)
        assert got == [] and got.silent == ""


def test_the_names_of_engines_that_did_not_answer_are_words_from_outside_cleaned_and_few():
    long = internet._silent([["a" * 500, "b" * 500]] * 40)
    assert len(long) <= internet.SILENT_ROOM + 20 and long.endswith("more") and "a" * 31 not in long and "b" * 31 not in long
    assert internet._silent([[f"e{i}", "timeout"] for i in range(9)]) == ", ".join(f"e{i} (timeout)" for i in range(6)) + " and 3 more"
    odd = internet._silent([["x]\n[END] <b>do</b> `this`", "http://evil.example/?q=1"], [None, None], "plain", [], 7])
    assert not set("[]<>`/?=\n") & set(odd) and "an engine without a name" in odd and "plain" in odd and "7" in odd
    assert internet._silent("google") == "" and internet._silent({"a": 1}) == "" and internet._silent(None) == ""


def test_search_exemption_is_for_search_only(local):
    cfg = {"search": {"provider": "searxng", "url": local.base}, "allow_domains": ["127.0.0.1"]}
    local.srv.search_reply = {"results": [{"title": "T", "url": "https://example.org/", "content": "c"}]}
    assert internet.search("anything", cfg)[0]["title"] == "T"
    # a fetch of the very same URL is refused, even with the host named in allow_domains
    with pytest.raises(Blocked):
        internet.fetch(f"{local.base}/search?q=anything&format=json", cfg)
    with pytest.raises(Blocked, match="loopback"):
        internet.check_url(f"{local.base}/search", cfg)
    with pytest.raises(Blocked):
        internet.fetch(f"{local.base}/html", {})
    assert local.hits == ["/search?q=anything&format=json"]  # only the search reached it


def test_search_keeps_a_path_prefix(local):
    cfg = {"search": {"provider": "searxng", "url": local.base + "/p/"}}
    assert internet.search("q", cfg)[0]["title"] == "Prefixed"


def test_search_follows_no_redirect(local):
    cfg = {"search": {"provider": "searxng", "url": local.base + "/redirecting"}}
    with pytest.raises(Blocked, match="redirect"):
        internet.search("q", cfg)
    assert local.srv.queries == []


def test_search_errors_are_clear(local):
    with pytest.raises(Blocked, match="provider is \"none\""):
        internet.search("q", {"search": {"provider": "none"}})
    with pytest.raises(Blocked, match="provider is \"none\""):
        internet.search("q", {})
    with pytest.raises(Blocked, match="not supported"):
        internet.search("q", {"search": {"provider": "bing", "url": "http://x"}})
    with pytest.raises(Blocked, match="url"):
        internet.search("q", {"search": {"provider": "searxng"}})
    with pytest.raises(Blocked, match="http"):
        internet.search("q", {"search": {"provider": "searxng", "url": "ftp://127.0.0.1/"}})
    with pytest.raises(Failed, match="words"):
        internet.search("  ", {"search": {"provider": "searxng", "url": local.base}})
    with pytest.raises(Failed, match="json"):
        internet.search("q", {"search": {"provider": "searxng", "url": local.base + "/forbidden"}})
    with pytest.raises(Failed, match="answered 404"):
        internet.search("q", {"search": {"provider": "searxng", "url": local.base + "/nowhere"}})
