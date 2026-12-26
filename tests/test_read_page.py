"""``Hub.read_page`` and ``nova/pagewatch.py``: reading one outside page as readable text for a record that watches it.
The page is a local server on 127.0.0.1 (ephemeral port), reached only through ``mcp_client._allow_for_tests``; no
real network is used."""

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote

import pytest

import station
from nova import internet, mcp_client, pagewatch
from nova.hub import Denied
from test_internet_fetch import Local

HTML = """<!doctype html><html><head><title>Topic X</title><style>p{color:red}</style>
<script>var nonce = '%(nonce)s';</script></head><body><nav><a href="/">MENU</a></nav>
<h1>Topic X: %(stage)s</h1><p>Closing date: %(date)s.</p><form><button>Go</button></form></body></html>"""


TEXT = "Topic X: RFI\n\nClosing date: 2026-01-31."
FINGERPRINT = "e21b283d3b5e6a6c68a0fccedc54ed7486aafa51f41a81c2532f441f0cd1500e"


class Site:
    def __init__(self):
        self.hits, self.stage, self.date, self.nonce = [], "RFI", "2026-01-31", "n1"
        site = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def send(self, status, body=b"", ctype="text/html; charset=utf-8", extra=()):
                self.send_response(status)
                if ctype:
                    self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for k, v in extra:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                site.hits.append(self.path)
                path = self.path.split("?")[0]
                if path == "/page":
                    body = HTML % {"stage": site.stage, "date": site.date, "nonce": site.nonce}
                    self.send(200, body.encode())
                elif path == "/old":
                    self.send(301, extra=[("Location", "/page/final?secret=1")])
                elif path == "/page/final":
                    self.send(200, (HTML % {"stage": "Final", "date": site.date, "nonce": "z"}).encode())
                elif path == "/image":
                    self.send(200, b"\x89PNG\r\n\x1a\n" + b"0" * 50, "image/png")
                elif path == "/to-http":  # an address on another host over http, which a https-only read must not follow
                    self.send(302, extra=[("Location", "http://93.184.216.34/x")])
                elif path == "/untyped-binary":
                    self.send(200, b"\x00\x01\x02binary" * 20, "")
                elif path == "/utf16":  # a UTF-16 page with a byte-order mark and no Content-Type
                    self.send(200, ("<html><head><title>T</title></head><body><p>Hello UTF-16</p></body></html>").encode("utf-16"), "")
                elif path == "/missing":
                    self.send(404, b"<p>Not here</p>")
                else:
                    self.send(404, b"")

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.netloc = f"127.0.0.1:{self.srv.server_address[1]}"
        self.url = f"http://{self.netloc}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def site():
    s = Site()
    with mcp_client._allow_for_tests(s.netloc):
        yield s
    s.close()


def _calls(hub):
    return list(hub.db.events.find({"action": "outside.called", "subject": "outside:page"}, sort="seq"))


def test_a_page_is_read_as_readable_text_with_a_fingerprint(hub, site):
    got = hub.read_page(site.url + "/page", actor={"id": "tick:x", "kind": "automation", "name": "X"})
    assert set(got) == {"url", "status", "content_type", "title", "text", "truncated", "fingerprint"}
    assert got["status"] == 200 and got["title"] == "Topic X" and got["truncated"] is False
    assert "Topic X: RFI" in got["text"] and "2026-01-31" in got["text"]
    assert "MENU" not in got["text"] and "nonce" not in got["text"] and "color:red" not in got["text"]
    assert got["fingerprint"] == pagewatch.readable_fingerprint(got["text"])


def test_a_redirect_is_followed_and_the_final_address_returned(hub, site):
    got = hub.read_page(site.url + "/old")
    assert got["url"] == site.url + "/page/final?secret=1" and "Final" in got["text"]
    assert site.hits == ["/old", "/page/final?secret=1"]


def test_http_is_refused_before_any_lookup(hub, monkeypatch):
    def no_lookup(*a, **k):
        raise AssertionError("looked up a name")
    monkeypatch.setattr(socket, "getaddrinfo", no_lookup)
    with pytest.raises(internet.Blocked, match="https"):
        hub.read_page("http://example.org/page")
    [one] = _calls(hub)
    assert one["data"] == {"service": "page", "method": "GET", "path": "example.org/page", "status": None,
                           "actor": "hub", "error": "Blocked"}


def test_read_pages_own_gate_refuses_http_even_where_fetch_would_accept_it(hub, monkeypatch):
    def not_reached(*a, **k):
        raise AssertionError("fetch was called for an http address")
    monkeypatch.setattr(internet, "fetch", not_reached)  # the gate is read_page's own, not fetch's port rule
    for url in ("http://93.184.216.34/page", "http://93.184.216.34:80/page", "HTTP://93.184.216.34/page"):
        with pytest.raises(internet.Blocked, match="https"):
            hub.read_page(url)


def test_the_test_hook_lets_its_own_http_server_through(hub, site):
    assert hub.read_page(site.url + "/page")["status"] == 200
    with mcp_client._allow_for_tests("127.0.0.1:9"):  # another port: not this server
        with pytest.raises(internet.Blocked):
            hub.read_page(f"http://127.0.0.1:{int(site.netloc.split(':')[1]) + 1}/page")


def test_a_redirect_to_a_hop_that_is_not_https_is_refused(hub, site, monkeypatch):
    # No https server is served in a test: the start is the hooked http server (exempt), the redirect goes to an
    # http address the hook does not name, which the https-only check refuses at that hop (the same loop an https
    # start runs), so nothing is sent to it. A TEST-NET address would be refused earlier as not public and leave the
    # hop check untested, so the public-looking address stays and any connection to it fails the test.
    real = internet._Plain

    def guarded(host, *a, **k):
        assert host != "93.184.216.34", "a connection was made to the redirect's address"
        return real(host, *a, **k)
    monkeypatch.setattr(internet, "_Plain", guarded)
    with pytest.raises(internet.Blocked, match="only https"):
        hub.read_page(site.url + "/to-http")
    assert site.hits == ["/to-http"]
    [one] = _calls(hub)
    assert one["data"]["error"] == "Blocked"
    with pytest.raises(internet.Blocked, match="only https"):
        internet.fetch(site.url + "/to-http", {}, https_only=True)


def test_an_answer_with_no_type_that_is_binary_is_not_text(hub, site):
    with pytest.raises(internet.Failed, match="text"):
        hub.read_page(site.url + "/untyped-binary")
    [one] = _calls(hub)
    assert one["data"]["error"] == "NotText"


def test_a_utf16_page_with_a_byte_order_mark_and_no_type_is_still_read(hub, site):
    got = internet.fetch(site.url + "/utf16", {})
    assert got["title"] == "T" and "Hello UTF-16" in got["text"]


def test_the_fingerprint_of_a_known_page_is_fixed():
    # a change to internet._html_text or _tidy moves every watch's fingerprint: it must show here
    title, text = internet._html_text(HTML % {"stage": "RFI", "date": "2026-01-31", "nonce": "n"})
    assert (title, text) == ("Topic X", TEXT)
    assert pagewatch.readable_fingerprint(text) == FINGERPRINT


@pytest.mark.parametrize("url", ["https://127.0.0.1/page", "https://169.254.169.254/latest", "https://localhost/x"])
def test_a_private_address_is_refused_and_noted(hub, url):
    with pytest.raises(internet.Blocked):
        hub.read_page(url)
    [one] = _calls(hub)
    assert one["data"]["error"] == "Blocked" and one["data"]["status"] is None


# ---------------------------------------------------------------- the reader's own refusals hold for a watched page
@pytest.fixture
def reach(hub):
    """The server of the reader's own tests (redirects, a big page, one that stalls), the only address let through."""
    s = Local()
    with mcp_client._allow_for_tests(f"127.0.0.1:{s.port}"):
        yield s
    s.close()


@pytest.mark.parametrize("target,word", [
    ("https://10.0.0.5/", "private"),
    ("https://169.254.169.254/latest/meta-data/", "metadata"),
    ("https://[::1]/", "loopback"),
    ("https://[::ffff:127.0.0.1]/", "loopback"),
    ("https://2130706433/", "number"),
    ("https://8.8.8.8:8443/", "port"),
    ("https://user:pw@8.8.8.8/", "user name"),
    ("file:///etc/passwd", "http"),
])
def test_a_redirect_is_checked_again_and_a_refused_place_is_not_reached(hub, reach, target, word):
    with pytest.raises(internet.Blocked, match=word):
        hub.read_page(f"{reach.base}/goto?to={quote(target, safe='')}")
    assert len(reach.hits) == 1   # the one request: nothing was followed
    [one] = _calls(hub)
    assert one["data"]["error"] == "Blocked" and one["data"]["status"] is None and "pw" not in json.dumps(one["data"])


def test_a_name_with_a_private_address_is_refused_at_the_start_and_at_a_redirect(hub, reach, monkeypatch):
    asked = []

    def addresses(host, timeout=10.0):
        asked.append(host)
        return ["93.184.216.34", "10.1.2.3"]   # one public, one private: every address a name has must be public
    monkeypatch.setattr(internet, "_resolve", addresses)
    monkeypatch.setattr(internet, "_Secure", lambda *a, **k: pytest.fail("a connection was made to a refused name"))
    with pytest.raises(internet.Blocked, match="10.1.2.3 is a private address"):
        hub.read_page("https://inside.example/page")
    with pytest.raises(internet.Blocked, match="10.1.2.3 is a private address"):
        hub.read_page(f"{reach.base}/goto?to={quote('https://inside.example/page', safe='')}")
    assert asked == ["inside.example", "inside.example"] and [c["data"]["error"] for c in _calls(hub)] == ["Blocked", "Blocked"]


def test_more_redirects_than_the_reader_follows_are_refused(hub, reach):
    assert hub.read_page(f"{reach.base}/hop/4")["url"] == f"{reach.base}/html"   # five redirects
    reach.hits.clear()
    with pytest.raises(internet.Blocked, match="more than 5 redirects"):
        hub.read_page(f"{reach.base}/loop")
    assert len(reach.hits) == 6


def test_a_page_is_read_only_up_to_the_readers_size_and_says_it_was_cut(hub, reach):
    got = hub.read_page(f"{reach.base}/big")   # 5 MB sent, of which 2 MB are taken and 200,000 characters kept
    assert got["truncated"] is True and len(got["text"]) == internet.MAX_TEXT == 200_000


def test_a_read_keeps_the_readers_time_and_size_limits(hub, reach, monkeypatch):
    real, asked = internet._get, {}

    def noted(url, cfg, **kw):
        asked.update(kw)
        return real(url, cfg, **kw)
    monkeypatch.setattr(internet, "_get", noted)
    hub.read_page(f"{reach.base}/html")
    assert (asked["timeout"], asked["max_bytes"], asked["https_only"], asked["trusted"]) == (20, 2_000_000, True, False)
    monkeypatch.setitem(internet.fetch.__kwdefaults__, "timeout", 1.0)   # the reader's own limit, made short for the test
    with pytest.raises(internet.Failed, match="timed out after 1 s"):
        hub.read_page(f"{reach.base}/dribble")   # a byte every 0.2 s for 20 s never trips the idle limit
    assert [c["data"].get("error") for c in _calls(hub)] == [None, "Failed"]


def test_a_server_that_goes_silent_is_dropped(hub, reach, monkeypatch):
    monkeypatch.setattr(internet, "IDLE", 0.5)
    with pytest.raises(internet.Failed, match="sent nothing"):
        hub.read_page(f"{reach.base}/stall")


def test_an_answer_that_was_not_read_says_why(hub, reach):
    for path, why in (("image", "image/png: not text"), ("blankpdf", "a PDF, not read: it has no text layer")):
        with pytest.raises(internet.Failed, match=why):
            hub.read_page(f"{reach.base}/{path}")
    assert [c["data"]["error"] for c in _calls(hub)] == ["NotText", "NotText"]


def test_a_web_agent_is_refused_and_nothing_is_fetched(site, monkeypatch):
    team = station.org(monkeypatch)
    scout = team.member(station.AGENT)
    assert team.is_web_agent(scout)
    with pytest.raises(Denied, match="only answers"):
        team.read_page(site.url + "/page", actor=scout)
    assert site.hits == []
    assert team.read_page(site.url + "/page", actor=team.member("priya"))["status"] == 200  # a person is not refused


def test_a_non_text_answer_is_an_error_and_noted(hub, site):
    with pytest.raises(internet.Failed, match="text"):
        hub.read_page(site.url + "/image")
    [one] = _calls(hub)
    assert one["data"]["status"] == 200 and one["data"]["error"] == "NotText"


def test_every_read_is_on_the_track_without_its_query_or_a_body(hub, site):
    actor = {"id": "tick:dms.watch", "kind": "automation", "name": "Page watch"}
    hub.read_page(site.url + "/page?token=SECRET-QUERY#frag", actor=actor)
    with pytest.raises(internet.Failed):
        hub.read_page(site.url + "/image")
    got = hub.read_page(site.url + "/missing")  # a 404 is an answer: its status is on the track, not an error
    assert got["status"] == 404
    first, second, third = _calls(hub)
    assert first["data"] == {"service": "page", "method": "GET", "path": site.netloc + "/page", "status": 200,
                             "actor": "tick:dms.watch"}
    assert first["actor"] == "tick:dms.watch"
    assert second["data"]["error"] == "NotText" and third["data"]["status"] == 404
    dump = json.dumps([c["data"] for c in _calls(hub)])
    assert "SECRET-QUERY" not in dump and "frag" not in dump and "Closing date" not in dump


def test_a_refused_connection_is_a_failure_and_noted(hub):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    netloc = f"127.0.0.1:{s.getsockname()[1]}"
    s.close()  # nothing listens now
    with mcp_client._allow_for_tests(netloc):
        with pytest.raises(internet.Failed):
            hub.read_page(f"http://{netloc}/page")
    [one] = _calls(hub)
    assert one["data"]["error"] == "Failed"


def test_a_read_in_a_transaction_that_is_undone_still_leaves_its_event(hub, site):
    with pytest.raises(RuntimeError):
        with hub.db:
            hub.read_page(site.url + "/page")
            raise RuntimeError("undone")
    assert len(_calls(hub)) == 1


def test_a_bad_address_is_refused_and_noted(hub):
    for url in ("", "https://", "https://[::1", "ftp://example.org/x", "https:user:pass@example.org/x",
                "user:pass@example.org/x"):
        with pytest.raises(internet.Blocked):
            hub.read_page(url)
    calls = _calls(hub)
    assert len(calls) == 6
    assert "pass" not in json.dumps([c["data"] for c in calls]) and "user" not in json.dumps([c["data"] for c in calls])


def test_params_of_a_path_are_not_on_the_track(hub, site):
    hub.read_page(site.url + "/page;jsessionid=SECRETID")
    [one] = _calls(hub)
    assert one["data"]["path"] == site.netloc + "/page" and "SECRETID" not in json.dumps(one["data"])


# -------------------------------------------------------------------------------------------------- pagewatch
def test_the_same_words_with_other_spacing_or_tags_give_the_same_fingerprint(hub, site):
    first = hub.read_page(site.url + "/page")
    site.nonce = "n2"  # a script's token changes at every load
    assert hub.read_page(site.url + "/page")["fingerprint"] == first["fingerprint"]
    a = pagewatch.readable_fingerprint("Closing   date:\n\n2026-01-31  is firm")
    assert a == pagewatch.readable_fingerprint("Closing date: 2026-01-31 is firm")
    assert pagewatch.readable_fingerprint("ＡBC") == pagewatch.readable_fingerprint("ABC")  # NFKC


def test_one_changed_word_or_date_changes_the_fingerprint(hub, site):
    base = hub.read_page(site.url + "/page")["fingerprint"]
    site.date = "2026-02-28"
    assert hub.read_page(site.url + "/page")["fingerprint"] != base
    site.date = "2026-01-31"
    site.stage = "Draft RFP"
    assert hub.read_page(site.url + "/page")["fingerprint"] != base


def test_the_diff_shows_what_changed_and_nothing_for_spacing():
    old = "Topic X: RFI\nClosing date: 2026-01-31.\nSame line"
    new = "Topic X: Draft RFP\n\nClosing date:   2026-01-31.\nSame line\nNew requirement"
    out = pagewatch.diff(old, new)
    assert "-Topic X: RFI" in out and "+Topic X: Draft RFP" in out and "+New requirement" in out
    assert "-Closing" not in out and "+Closing" not in out  # spacing alone is no change
    assert pagewatch.diff(old, "Topic X: RFI\n\n\nClosing   date: 2026-01-31.\nSame line") == ""


def test_a_long_diff_is_cut_with_a_note():
    out = pagewatch.diff("a", "\n".join(f"line {i}" for i in range(2000)), limit=500)
    assert len(out) < 600 and out.endswith("[the rest of the difference is not shown]")
