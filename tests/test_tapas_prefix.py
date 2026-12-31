"""Nova's pages under the app's prefix (docs/plans/nova-in-tapas.md, Phase 3D, and Phase 3A's expired sessions).

On powershift the gateway takes ``/u/<owner>/<app>`` off each request and names it in ``X-Forwarded-Prefix``. In Tapas
mode every address Nova writes carries it, a small script in each page puts it on the addresses the page builds later,
and the prefix is taken from the gateway whatever the peer's address."""

import html.parser
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import M
from nova.integrations import tapas
from nova.web import prefix as pfx
from nova.web.assets import JS
from nova.web.server import App

PREFIX = "/u/owner/nova"
PUBLIC = "https://apps.example.org" + PREFIX


def sign_in(hub, who="jo") -> dict:
    """The headers of a signed-in person. The one place a test signs in: in Tapas mode, the gateway's ``X-Tapas-Id`` for
    the member (made theirs here); outside it, the dev cookie."""
    member = M(hub, who)["id"]
    if tapas.enabled():
        name = f"{member}-0a1b2c3d"
        hub.db.members.set(member, {"external_id": name})
        return {"x-tapas-id": name}
    return {"cookie": f"nova_as={member}"}


@pytest.fixture
def tapas_mode(monkeypatch, tapas_runtime):
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.setenv("NOVA_PUBLIC_URL", PUBLIC)
    pfx.forget()
    yield
    pfx.forget()


@pytest.fixture
def app(hub, request):
    """The app, made after Tapas mode is on where the test asks for it (``App`` reads the mode as it is made)."""
    if "tapas_mode" in request.fixturenames:
        request.getfixturevalue("tapas_mode")
    return App(hub, dev=True)


def get(app, hub, path, *, peer="10.1.2.3", prefix=PREFIX, method="GET", body=b"", extra=None):
    headers = {**sign_in(hub), pfx.PEER_HEADER: peer, **(extra or {})}
    if prefix is not None:
        headers[pfx.HEADER] = prefix
    return app.handle(method, path, headers, body)


class Addresses(html.parser.HTMLParser):
    """The addresses a page writes, read the way a browser does (not the way the rewrite does)."""
    URL_ATTRS = {"href", "src", "action", "formaction", "poster"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found: list[tuple[str, str, str]] = []

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k in self.URL_ATTRS and v:
                self.found.append((tag, k, v))


def addresses(page: bytes) -> list[tuple[str, str, str]]:
    p = Addresses()
    p.feed(page.decode())
    return p.found


PAGES = ["/", "/board", "/records", "/settings", "/settings/organization", "/team", "/settings/connections", "/records/WorkflowDefinition", "/outbox"]


# ------------------------------------------------------------------------------------------ taking the prefix
@pytest.mark.parametrize("peer", ["10.1.2.3", "192.168.1.9", "172.20.0.4", "100.64.3.7", "100.127.255.1", "203.0.113.9",
                                  "127.0.0.1", ""])
def test_the_prefix_is_used_from_any_peer(hub, app, tapas_mode, peer):
    """100.64.0.0/10 is not private to Python: the prefix must not depend on ``_near``."""
    code, _, page = get(app, hub, "/board", peer=peer)
    assert code == 200
    links = [v for t, k, v in addresses(page) if t == "a" and v.startswith("/")]
    assert links and all(v.startswith(PREFIX + "/") for v in links), links[:5]


@pytest.mark.parametrize("bad", ["", "/", "u/owner/app", "/u/owner/app/", "/u/../app", "/u/./app", "/u//app",
                                 "/u/ow ner/app", "https://evil.example/x", "//evil.example", "/u/<script>/app",
                                 "/u/o%2e%2e/app", '/u/"onload="x', "/u/a\\b", "/u/a?b=1", "/u/a#b", "/u/o\nx",
                                 "/a" * 200])
def test_a_prefix_that_is_not_a_plain_path_is_ignored(hub, app, tapas_mode, bad):
    assert pfx.plain_path(bad) == ""
    code, _, page = get(app, hub, "/board", prefix=bad)
    assert code == 200
    body = page.decode()
    assert ("link", "href", "/static/app.css") in addresses(page) and 'var P = "";' in body
    assert not any(v.startswith("/u/") for _, _, v in addresses(page))


def test_a_plain_path_with_more_segments_is_accepted():
    for ok in ("/u/owner-1a2b3c4d/nova", "/nova", "/a/b/c/d", "/u/ali.ce_x~y/app-2"):
        assert pfx.plain_path(ok) == ok


def test_outside_tapas_mode_the_header_is_ignored(hub, app, monkeypatch):
    monkeypatch.delenv("NOVA_AUTH", raising=False)
    monkeypatch.setenv("NOVA_PUBLIC_URL", PUBLIC)
    pfx.forget()
    code, _, page = get(app, hub, "/board")
    assert code == 200
    # no prefix and no page script; the column widths' boot script may still look for one (window.NovaPrefix)
    assert 'href="/board"' in page.decode() and PREFIX not in page.decode() and b"NovaPrefix = Nova" not in page
    assert pfx.prefix_status()["seen"] is False


def test_without_a_header_nothing_changes_but_the_script(hub, app, tapas_mode):
    """Subdomain mode: no header, no prefix. The page is what it was, with the script that ends an expired session."""
    code, _, page = get(app, hub, "/board", prefix=None)
    assert code == 200
    links = [v for t, k, v in addresses(page) if v.startswith("/") and not v.startswith("//")]
    assert links and not any(v.startswith("/u/") for v in links)
    assert 'var P = "";' in page.decode()
    assert pfx.prefix_status()["bare"] is True


# ------------------------------------------------------------------------------------------ the pages
@pytest.mark.parametrize("path", PAGES)
def test_every_address_a_page_writes_carries_the_prefix(hub, app, tapas_mode, path):
    code, h, page = get(app, hub, path)
    assert code == 200 and h["Content-Type"].startswith("text/html"), (path, code)
    found = addresses(page)
    assert found
    for tag, attr, value in found:
        if value.startswith("/") and not value.startswith("//"):
            assert value.startswith(PREFIX + "/") or value == PREFIX, (path, tag, attr, value)
            assert not value.startswith(PREFIX + PREFIX), value  # never twice
    assert ("link", "href", PREFIX + "/static/app.css") in found  # the stylesheet
    assert ("script", "src", PREFIX + "/static/app.js") in found  # and the page's script
    assert ("link", "href", PREFIX + "/static/nova.svg") in found  # and the tab's icon


def test_form_actions_and_buttons_carry_the_prefix(hub, app, tapas_mode):
    seen = []
    for path in PAGES + ["/me", "/team/new", "/blocks/new"]:
        code, _, page = get(app, hub, path)
        seen += [(k, v) for t, k, v in addresses(page) if k in ("action", "formaction")]
    assert seen and all(v.startswith(PREFIX + "/") for _, v in seen), [x for x in seen if not x[1].startswith(PREFIX)]


def test_the_page_script_is_in_the_head_with_the_prefix(hub, app, tapas_mode):
    _, _, page = get(app, hub, "/board")
    text = page.decode()
    head = text[:text.index("</head>")]
    assert text.count("window.NovaPrefix = Nova") == 1
    assert f'var P = "{PREFIX}";' in head
    assert head.index("var P =") < head.index("/static/app.js")  # before the page's own script runs


def test_a_piece_of_a_page_gets_its_addresses_and_no_second_script(hub, app, tapas_mode):
    """A dialog's body, or a section the page draws again, is a piece with no head: addresses made, no script."""
    code, _, page = pfx.on_the_way_out(PREFIX, 200, {"Content-Type": "text/html; charset=utf-8"},
                                       b'<section><a href="/board">x</a></section>')
    assert page == f'<section><a href="{PREFIX}/board">x</a></section>'.encode()
    code, _, nope = get(app, hub, "/no/such/page")
    assert code == 404 and b"We could not find that page" in nope
    # a file or an export (it has a Content-Security-Policy) is not one of Nova's pages: left alone
    kept = (200, {"Content-Type": "text/html", "Content-Security-Policy": "sandbox"}, b'<head><a href="/board">')
    assert pfx.on_the_way_out(PREFIX, *kept) == kept
    kept = (200, {"Content-Type": "application/json"}, b'{"href": "/board"}')
    assert pfx.on_the_way_out(PREFIX, *kept) == kept


def test_rewriting_in_the_small():
    r = pfx.rewrite
    p = PREFIX
    assert r('<a href="/board">x</a>', p) == f'<a href="{p}/board">x</a>'
    assert r("<a href='/board?a=1&amp;b=2#x'>x</a>", p) == f"<a href='{p}/board?a=1&amp;b=2#x'>x</a>"
    assert r('<a href="/">home</a>', p) == f'<a href="{p}/">home</a>'
    assert r("<form method=post action=/team/x/token><button formaction='/a'>", p) == (
        f'<form method=post action="{p}/team/x/token"><button formaction=\'{p}/a\'>')
    assert r('<img src="/x.png" srcset="/a.png 1x, /b.png 2x">', p) == (
        f'<img src="{p}/x.png" srcset="{p}/a.png 1x, {p}/b.png 2x">')
    assert r('<meta http-equiv="refresh" content="2; url=/board">', p) == (
        f'<meta http-equiv="refresh" content="2; url={p}/board">')
    assert r('<div style="background:url(/img/a.png)">', p) == f'<div style="background:url({p}/img/a.png)">'
    assert r("<style>@import '/a.css'; a{background:url('/b.png')}</style>", p) == (
        f"<style>@import '{p}/a.css'; a{{background:url('{p}/b.png')}}</style>")
    # left alone: a scheme, //host, a relative address, an anchor, one with the prefix already, data of a script,
    # text that only looks like a tag, an attribute that only ends in href
    for same in ('<a href="https://x.example/board">', '<a href="//x.example/board">', '<a href="board">',
                 '<a href="#top">', '<a href="mailto:a@b.c">', f'<a href="{p}/board">', f'<a href="{p}">',
                 '<a href="/\\x.example">', '<a data-href="/board">', '<input value="/board">',
                 '<script>var s = \'<a href="/board">\'; fetch("/api/x")</script>',
                 '<script type="application/json">{"href": "/records/x"}</script>',
                 '<!-- <a href="/board"> -->', '<p>&lt;a href=&quot;/board&quot;&gt;</p>',
                 '<textarea>&lt;a href="/board"&gt;</textarea>'):
        assert r(same, p) == same, same
    assert r('<script src="/static/app.js" defer></script>', p) == f'<script src="{p}/static/app.js" defer></script>'
    # twice is once
    assert r(r('<a href="/board"><form action="/x">', p), p) == f'<a href="{p}/board"><form action="{p}/x">'
    assert pfx.css("a{background:url(/a.png);b:url(//cdn.example/x.png)}", p) == (
        f"a{{background:url({p}/a.png);b:url(//cdn.example/x.png)}}")


def attributes(tag: str) -> list[tuple[str, str | None]]:
    """The attributes of the one tag a browser reads in ``tag`` (the standard library's HTML tokenizer)."""
    found = []

    class One(html.parser.HTMLParser):
        def handle_starttag(self, name, attrs):
            found.extend(attrs)

    One(convert_charrefs=True).feed(tag)
    return found


EVE = "Eve href=/x autofocus onfocus=alert(document.domain)//"


@pytest.mark.parametrize("attr", ["title", "value", "placeholder", "aria-label", "data-x", "alt", "content"])
@pytest.mark.parametrize("text", [" href=/x", "/href=/x", " href=/x autofocus onfocus=alert(1)//", " src='/x' ",
                                  " action=/x formaction=/y poster=/z srcset=/a"])
def test_text_that_looks_like_an_address_inside_another_attribute_is_only_text(attr, text):
    for quote in ('"', "'"):
        value = html.escape("Eve" + text, quote=True)
        tag = f"<input name=n {attr}={quote}{value}{quote} class=c>"
        assert pfx.rewrite(tag, PREFIX) == tag
        assert attributes(pfx.rewrite(tag, PREFIX)) == attributes(tag)
        # and with a real address beside it: that one is prefixed, the text is not, and nothing else moves
        tag = f'<a {attr}={quote}{value}{quote} href="/board" id=a>'
        done = pfx.rewrite(tag, PREFIX)
        assert done == tag.replace('href="/board"', f'href="{PREFIX}/board"')
        assert dict(attributes(done)) == {**dict(attributes(tag)), "href": PREFIX + "/board"}


def test_the_name_in_an_input_cannot_grow_an_attribute():
    tag = f'<input name="name" value="{html.escape(EVE, quote=True)}">'
    done = pfx.rewrite(tag, PREFIX)
    assert done == tag
    assert attributes(done) == [("name", "name"), ("value", EVE)]  # one value, no onfocus, no autofocus


def test_only_a_real_address_attribute_is_changed_by_the_walk():
    r = pfx.rewrite
    p = PREFIX
    # a value that ends where the next attribute starts, a bare value, odd spacing, upper case, an equals sign first
    assert r('<a b="c"href="/d">', p) == f'<a b="c"href="{p}/d">'
    assert r("<a  HREF = '/d'  title=x>", p) == f"<a  HREF = '{p}/d'  title=x>"
    assert r("<a href=/d/>", p) == f'<a href="{p}/d/">'
    assert r("<a =href=/d href=/e>", p) == f'<a =href=/d href="{p}/e">'
    assert r('<a data-href="/d" xhref=/e href-x=/f>', p) == '<a data-href="/d" xhref=/e href-x=/f>'
    # an address with a quote in it keeps its value whole
    assert r('<a href="/a&quot;b" id=x>', p) == f'<a href="{p}/a&quot;b" id=x>'
    assert r("<a href=/a&quot;b id=x>", p) == f'<a href="{p}/a&quot;b" id=x>'
    # a ">" inside a quoted value does not end the tag, so what follows it is still the tag's own
    assert r('<a title="a>b" href="/d">t</a>', p) == f'<a title="a>b" href="{p}/d">t</a>'
    assert r('<a title="a>b" data-x=\'href=/q\' href="/d">', p) == f'<a title="a>b" data-x=\'href=/q\' href="{p}/d">'
    # a tag the page ends inside is left whole
    for cut in ('<a href="/d', "<a href=", '<a title="x href=/y'):
        assert r(cut, p) == cut
    # a comment is not read as tags, and an unfinished one runs to the end
    assert r('<!-- <a href="/d"> --><a href="/e">', p) == f'<!-- <a href="/d"> --><a href="{p}/e">'
    assert r('<!-- <a href="/d">', p) == '<!-- <a href="/d">'
    # script text is not tags, whatever follows it
    assert r('<script>a("<a href=/d>")</script ><a href=/e>', p) == f'<script>a("<a href=/d>")</script ><a href="{p}/e">'


def test_a_refresh_meta_and_a_style_are_only_read_in_their_own_attributes():
    r = pfx.rewrite
    p = PREFIX
    assert r('<meta content="0; url=/board" http-equiv="Refresh">', p) == (
        f'<meta content="0; url={p}/board" http-equiv="Refresh">')
    # not a refresh meta: a description, or the text of another attribute in a refresh one
    for same in ('<meta name="description" content="0; url=/board">',
                 '<meta http-equiv="refresh" content="5" data-x="url=/board" title="x url=/board">',
                 '<meta http-equiv="content-type" content="url=/board">',
                 '<input name="a" value="http-equiv=refresh url=/board" content="url=/board">'):
        assert r(same, p) == same, same
    # url(/x) in text of an attribute that is no style is only text, with or without a style beside it
    for tag in ('<a title="url(/x)" href="/d">', '<input value="url(/x)" placeholder="x url(/y)">',
                '<img alt=\'url("/x")\' src="/d">', '<div data-x="background:url(/x)" style="color:red">',
                '<div title="style=&quot;url(/x)&quot;" style="color:red">'):
        done = r(tag, p)
        assert "url(/x" in done or 'url("/x' in done, done
        assert "url(" + p not in done and 'url("' + p not in done, done
    assert r('<div title="url(/x)" style="background:url(/y)">', p) == (
        f'<div title="url(/x)" style="background:url({p}/y)">')
    assert r('<div style="background:url(&#x27;/y&#x27;)">', p) == f'<div style="background:url(&#x27;{p}/y&#x27;)">'
    # a style element's text still gets its addresses; an attribute of the style tag too
    assert r('<style media="url(/x)">a{background:url(/y)}</style>', p) == (
        f'<style media="url(/x)">a{{background:url({p}/y)}}</style>')


def test_a_requesters_name_cannot_script_the_team_page(hub, app, tapas_mode):
    """The name Tapas gives with a request is shown in an input for the admin. The prefix rewrite must not turn text in
    it into a new attribute (a stored XSS)."""
    ask = {"x-tapas-id": "eve-0a1b2c3d", "x-tapas-user": "eve", "x-tapas-email": "eve@example.org",
           "x-tapas-name": EVE, "x-tapas-groups": "staff", pfx.HEADER: PREFIX, "host": "apps.example.org",
           "x-forwarded-proto": "https"}
    hub.set_organization(M(hub, "rana"), {"ask_to_join": True})
    code, _, _ = app.handle("GET", "/", ask, b"")
    assert code == 403 and hub.db.access_requests.get("eve-0a1b2c3d")
    hub.db.members.set(M(hub, "rana")["id"], {"external_id": "rana-0a1b2c3d"})
    code, _, page = app.handle("GET", "/team", {**ask, "x-tapas-id": "rana-0a1b2c3d", "x-tapas-name": "Rana",
                                                "x-tapas-user": "rana"}, b"")
    assert code == 200
    text = page.decode()
    assert "Asking to join" in text and 'name="name"' in text
    seen = []

    class Inputs(html.parser.HTMLParser):
        def handle_starttag(self, name, attrs):
            if name == "input" and dict(attrs).get("name") == "name":
                seen.append(dict(attrs))

    Inputs().feed(text)
    assert len(seen) == 1 and seen[0]["value"] == EVE
    assert set(seen[0]) == {"name", "value"}, seen[0]  # no autofocus, no onfocus
    # the real addresses of the page still carry the prefix
    assert (("form", "action", f"{PREFIX}/team/access/eve-0a1b2c3d/admit") in addresses(page))
    # nor once they are a member, whose name is on the page for everyone
    hub.set_organization(M(hub, "rana"), {"ask_to_join": False})
    assert app.handle("GET", "/", ask, b"")[0] == 200 and hub.member_by_tapas("eve-0a1b2c3d")["name"] == EVE
    page = app.handle("GET", "/team", ask, b"")[2].decode()
    named = []

    class Named(html.parser.HTMLParser):
        def handle_starttag(self, name, attrs):
            assert not {"autofocus", "onfocus"} & set(dict(attrs)), (name, attrs)
            named.extend(v for _, v in attrs if v and EVE in v)

        def handle_data(self, data):
            named.extend([data] if EVE in data else [])
    Named().feed(page)
    assert EVE in named   # there, as words


def test_the_real_address_attributes_still_get_the_prefix():
    r = pfx.rewrite
    p = PREFIX
    for attr in ("href", "src", "action", "formaction", "poster"):
        assert r(f'<x {attr}="/a/b?c=1&amp;d=2#e">', p) == f'<x {attr}="{p}/a/b?c=1&amp;d=2#e">'
        assert r(f"<x {attr}='/a'>", p) == f"<x {attr}='{p}/a'>"
        assert r(f"<x {attr}=/a>", p) == f'<x {attr}="{p}/a">'
    assert r('<link rel="preload" imagesrcset="/a.png 1x, /b.png 2x" href="/c.css">', p) == (
        f'<link rel="preload" imagesrcset="{p}/a.png 1x, {p}/b.png 2x" href="{p}/c.css">')
    # an address written with entities is read as text, then written back escaped
    assert r('<a href="&#47;board">', p) == f'<a href="{p}/board">'
    # the prefix is escaped where it is written
    assert r('<a href="/board">', "/u/o&n") == '<a href="/u/o&amp;n/board">'


def test_put_and_take_off():
    assert pfx.put("/board", PREFIX) == PREFIX + "/board"
    assert pfx.put(PREFIX + "/board", PREFIX) == PREFIX + "/board"
    assert pfx.put(PREFIX, PREFIX) == PREFIX
    assert pfx.put(PREFIX + "x/board", PREFIX) == PREFIX + PREFIX + "x/board"  # a longer name is another path
    for same in ("https://a.example/x", "//a.example/x", "board", "", "#x", "?a=1"):
        assert pfx.put(same, PREFIX) == same
    assert pfx.take_off(PREFIX + "/board", PREFIX) == "/board"
    assert pfx.take_off(PREFIX, PREFIX) == "/"
    assert pfx.take_off("/board", PREFIX) == "/board"


def test_the_stylesheet_and_the_script_files_are_served_as_they_are(hub, app, tapas_mode):
    for path in ("/static/app.css", "/static/app.js", "/static/nova.svg"):
        code, h, body = get(app, hub, path)
        assert code == 200 and b"NovaPrefix = Nova" not in body
    assert b"url(/" not in get(app, hub, "/static/app.css")[2]


def test_a_redirect_is_left_to_the_gateway(hub, app, tapas_mode):
    """Tapas's gateway puts the prefix on a stripped app's Location, and not twice (proxy/rootroute.go prefixLocation:
    it skips one that is already under the prefix). Nova's own is the path it always was."""
    for path in ("/records/Nothing/x", "/logout", "/start/nothing"):
        code, h, _ = get(app, hub, path)
        assert "Location" not in h or not h["Location"].startswith(PREFIX), (path, h)


# ------------------------------------------------------------------------------------------ what was seen
def test_the_first_prefix_is_logged_once_and_matches(hub, app, tapas_mode, capsys):
    assert pfx.prefix_status() == {"seen": False, "prefix": "", "matches": False, "expected": PREFIX, "others": [],
                                   "bare": False}
    for _ in range(3):
        get(app, hub, "/board")
    err = capsys.readouterr().err
    assert err.splitlines() == [f"nova prefix: {PREFIX} from the gateway, matches NOVA_PUBLIC_URL"]
    assert pfx.prefix_status() == {"seen": True, "prefix": PREFIX, "matches": True, "expected": PREFIX, "others": [],
                                   "bare": False}


def test_a_prefix_that_differs_is_logged_once_with_both_and_fails(hub, app, tapas_mode, capsys):
    for _ in range(2):
        get(app, hub, "/board", prefix="/u/other/app")
    assert capsys.readouterr().err.splitlines() == [
        f"nova prefix: /u/other/app from the gateway, differs from NOVA_PUBLIC_URL ({PREFIX})"]
    st = pfx.prefix_status()
    assert st["seen"] and st["prefix"] == "/u/other/app" and st["matches"] is False
    get(app, hub, "/board")  # a second value is logged once as well, and the status stays failed
    assert capsys.readouterr().err.splitlines() == [f"nova prefix: {PREFIX} from the gateway, matches NOVA_PUBLIC_URL"]
    st = pfx.prefix_status()
    assert st["prefix"] == "/u/other/app" and st["others"] == [PREFIX] and st["matches"] is False


def test_a_request_from_this_machine_gets_the_prefix_but_is_not_the_gateway(hub, app, tapas_mode, capsys):
    """The self-check asks from 127.0.0.1."""
    code, _, page = get(app, hub, "/board", peer="127.0.0.1")
    assert code == 200 and PREFIX.encode() in page
    assert pfx.prefix_status()["seen"] is False and capsys.readouterr().err == ""
    get(app, hub, "/board", peer="::1")
    assert pfx.prefix_status()["seen"] is False


def test_the_listener_says_whose_connection_it_is(hub, tapas_mode):
    """A client cannot claim to be the loopback peer: the listener overwrites the header."""
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    from nova.web.server import make_handler
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}/board", headers={
            **sign_in(hub), pfx.HEADER: PREFIX, pfx.PEER_HEADER: "203.0.113.9"})
        with urllib.request.urlopen(req, timeout=60) as r:
            assert PREFIX.encode() in r.read()
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert pfx.prefix_status()["seen"] is False  # the peer was 127.0.0.1, whatever the client wrote


def test_outside_tapas_mode_nothing_is_seen(hub, app, monkeypatch):
    monkeypatch.delenv("NOVA_AUTH", raising=False)
    pfx.forget()
    get(app, hub, "/board")
    assert pfx.prefix_status()["seen"] is False


# ------------------------------------------------------------------------------------------ links that leave the page
def test_links_that_leave_the_page_use_the_public_address(hub, app, tapas_mode):
    assert pfx.absolute_base() == PUBLIC
    assert app._base_url({"headers": {"host": "10.1.2.3:8200", "x-forwarded-proto": "http"}}) == PUBLIC
    code, _, page = get(app, hub, "/settings/connections")
    assert code == 200 and f"{PUBLIC}/mcp/".encode() in page


def test_outside_tapas_mode_links_that_leave_use_the_request(hub, app, monkeypatch):
    monkeypatch.delenv("NOVA_AUTH", raising=False)
    monkeypatch.setenv("NOVA_PUBLIC_URL", PUBLIC)
    assert pfx.absolute_base() == ""
    assert app._base_url({"headers": {"host": "nova.example.org", "x-forwarded-proto": "https"}}) == \
        "https://nova.example.org"


# ------------------------------------------------------------------------------------------ the referrer
def test_no_page_but_the_office_page_sets_a_referrer_policy(hub, app, tapas_mode):
    """While apps share an origin Tapas refuses an app's fetches whose Referer is not one of the app's own pages
    (internal/gateway/proxy/proxy.go), so a policy that drops or cuts it breaks every fetch Nova's pages make."""
    root = Path(pfx.__file__).parent
    pattern = re.compile(r"referrer-?policy|name=[\"']referrer|referrerpolicy", re.I)
    top = root.parent.parent   # the pages of what comes with Nova are Nova's too: a module's, and a connector's (the office editor's)
    parts = [*top.glob("modules/*/lib/*.py"), *top.glob("connectors/*/lib/*.py")]
    found = {f.name for f in [*root.glob("*.py"), *parts] if f.name != "prefix.py" and pattern.search(f.read_text())}
    assert found == {"office_pages.py", "portal_app.py", "coolpass.py"}, found  # the portal is a process of its own
    for path in PAGES:
        code, h, page = get(app, hub, path)
        assert not any(k.lower() == "referrer-policy" for k in h), path
        assert not pattern.search(page.decode()), path


# ------------------------------------------------------------------------------------------ the page script
def test_the_page_script_is_one_script_a_prefix_cannot_end():
    tag = pfx.script_tag(PREFIX)
    assert tag.startswith("<script>") and tag.endswith("</script>") and tag.count("</script>") == 1
    assert f'var P = "{PREFIX}";' in tag
    # a prefix is a plain path before it gets here; were it not, nothing in it could close the tag
    assert "</script>" not in pfx.script_tag('/a</script><b>"&')[:-9]


def test_script_files_never_assign_the_location_directly():
    """Every address change goes through ``NovaPfx.go``, which puts the prefix on."""
    assigning = r"location\.href\s*=[^=]|location\s*=[^=]|location\.(assign|replace)\("
    bare = [m.group(0) for m in re.finditer(assigning, JS)]
    shim = [m.group(0) for m in re.finditer(r"location\.href\s*=[^=]", pfx.JS_SHIM)]
    assert len(bare) == len(shim) == 1, bare
    assert "NovaPfx.url(go)" in JS  # the address a dialog's post answers with (X-Redirect)
    assert JS.startswith(pfx.JS_SHIM)


def test_a_dialog_s_answer_names_its_address_without_the_prefix():
    """The page script puts the prefix on X-Redirect (``NovaPfx.url``); the server writes the path it always did."""
    src = Path(pfx.__file__).parent.joinpath("server.py").read_text()
    assert '"X-Redirect": r.to' in src


NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="node is not installed")

HARNESS = r"""
const vm = require("vm");
const calls = [], store = {}, listeners = {};
class Element { constructor(tag) { this.tag = tag; this.attrs = {}; }
  setAttribute(n, v) { this.attrs[n] = v; calls.push(["setAttribute", n, v]); }
  getAttribute(n) { return n in this.attrs ? this.attrs[n] : null; } }
class HTMLAnchorElement extends Element {}
Object.defineProperty(HTMLAnchorElement.prototype, "href", { configurable: true, enumerable: true,
  get() { return this.attrs.href; }, set(v) { this.attrs.href = v; } });
class HTMLFormElement extends Element { submit() { calls.push(["submit", this.attrs.action]); } }
Object.defineProperty(HTMLFormElement.prototype, "action", { configurable: true, enumerable: true,
  get() { return this.attrs.action; }, set(v) { this.attrs.action = v; } });
const sb = { calls, store, listeners, Element, HTMLAnchorElement, HTMLFormElement, URL, __answer: { status: 200 } };
sb.MutationObserver = class {
  constructor(cb) { this.cb = cb; sb.__observer = this; }
  observe(t, o) { this.opts = o; }
};
sb.XMLHttpRequest = class { open(m, u) { calls.push(["xhr", m, u]); } };
sb.EventSource = class { constructor(u) { calls.push(["eventsource", u]); } };
sb.WebSocket = class { constructor(u) { calls.push(["websocket", u]); } };
sb.open = (u) => calls.push(["open", u]);
sb.fetch = (input, init) => { calls.push(["fetch", String(input), init]); return Promise.resolve(sb.__answer); };
sb.history = { pushState(s, t, u) { calls.push(["pushState", u]); },
  replaceState(s, t, u) { calls.push(["replaceState", u]); } };
sb.location = { origin: "https://apps.example.org", pathname: "@PATHNAME@", search: "?a=1",
  href: "https://apps.example.org@PATHNAME@?a=1", reload() { calls.push(["reload"]); },
  assign(u) { calls.push(["assign", u]); } };
sb.navigator = { sendBeacon(u, d) { calls.push(["beacon", u]); return true; } };
sb.sessionStorage = { getItem: (k) => store[k] || null, setItem: (k, v) => { store[k] = v; } };
sb.document = { addEventListener(n, f, c) { listeners[n] = f; } };
sb.window = sb;
vm.createContext(sb);
vm.runInContext(process.argv[1], sb);
"""


def run_node(script: str, steps: str, pathname: str = PREFIX + "/board") -> list:
    """Run the page script in a bare context of stubs (a window with no browser), then ``steps`` there; the calls the
    stubs saw come back."""
    run = json.dumps("(async () => {\n" + steps + "\n})()")
    code = (HARNESS.replace("@PATHNAME@", pathname) + f"\nvm.runInContext({run}, sb)"
            ".then(() => console.log(JSON.stringify(calls)));")
    out = subprocess.run([NODE, "-e", code, script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def inline(prefix=PREFIX) -> str:
    tag = pfx.script_tag(prefix)
    return JSON_SCRIPT(tag)


def JSON_SCRIPT(tag: str) -> str:
    return tag[len("<script>"):-len("</script>")]


@needs_node
def test_the_page_script_prefixes_what_the_page_builds():
    steps = r"""
      await fetch("/api/links/suggest?q=a"); await fetch("/api/x"); await fetch("https://other.example/api");
      await fetch("//cdn.example/x"); await fetch("relative/x"); await fetch(PFX + "/api/already");
      const x = new XMLHttpRequest(); x.open("POST", "/api/xhr", true);
      new EventSource("/api/stream"); new WebSocket("/ws"); new WebSocket("wss://other.example/ws");
      history.pushState({}, "", "/records/Bug/r1"); history.replaceState({}, "", "/records?new=1");
      history.pushState({}, "", "?x=1");
      history.pushState({}, "", PFX + "/records/Bug/r2");
      navigator.sendBeacon("/api/live/x/leave", "{}"); window.open("/records/x");
      const a = new HTMLAnchorElement(); a.href = "/board"; a.setAttribute("href", "/team");
      a.setAttribute("title", "/no");
      const b = new HTMLAnchorElement(); b.href = "https://x.example/"; calls.push(["abs", b.href]);
      b.setAttribute("href", PFX + "/team");
      const f = new HTMLFormElement(); f.action = "/records/x/move"; f.submit();
      NovaPrefix.go("/records/Bug/r3"); NovaPrefix.go(PFX + "/board"); NovaPrefix.go("https://a.example/x");
      calls.push(["values", a.href, b.href, NovaPrefix.here(), NovaPrefix.path(), NovaPrefix.strip(PFX + "/x?y=1"),
                  NovaPrefix.strip("/x"), NovaPrefix.strip(PFX), NovaPrefix.url("/x"), NovaPrefix.url(PFX + "x")]);
    """.replace("PFX", json.dumps(PREFIX))
    calls = run_node(inline(), steps)
    by = {}
    for c in calls:
        by.setdefault(c[0], []).append(c[1:])
    assert [c[0] for c in by["fetch"]] == [
        PREFIX + "/api/links/suggest?q=a", PREFIX + "/api/x", "https://other.example/api", "//cdn.example/x",
        "relative/x", PREFIX + "/api/already"]
    assert by["xhr"] == [["POST", PREFIX + "/api/xhr"]]
    assert by["eventsource"] == [[PREFIX + "/api/stream"]]
    assert by["websocket"] == [[PREFIX + "/ws"], ["wss://other.example/ws"]]
    assert [c[0] for c in by["pushState"]] == [PREFIX + "/records/Bug/r1", "?x=1", PREFIX + "/records/Bug/r2"]
    assert by["replaceState"] == [[PREFIX + "/records?new=1"]]
    assert by["beacon"] == [[PREFIX + "/api/live/x/leave"]] and by["open"] == [[PREFIX + "/records/x"]]
    assert by["submit"] == [[PREFIX + "/records/x/move"]] and by["abs"] == [["https://x.example/"]]
    assert by["assign"] == [[PREFIX + "/records/Bug/r3"], [PREFIX + "/board"], ["https://a.example/x"]]
    # a.href as it was set, the address as the page sees it, then the helpers
    assert by["values"][0] == [PREFIX + "/team", PREFIX + "/team", "/board?a=1", "/board", "/x?y=1", "/x", "/",
                               PREFIX + "/x", PREFIX + PREFIX + "x"]  # a longer name is another path, not the prefix
    assert [c[1] for c in by["setAttribute"] if c[0] == "href"] == [PREFIX + "/team", PREFIX + "/team"]


@needs_node
def test_the_page_script_does_not_prefix_in_subdomain_mode():
    steps = r"""
      await fetch("/api/x"); history.pushState({}, "", "/records"); NovaPrefix.go("/board");
      calls.push(["values", NovaPrefix.here(), NovaPrefix.url("/x")]);
    """
    calls = run_node(inline(""), steps, pathname="/board")
    got = {c[0]: c[1:] for c in calls}
    assert got["fetch"][0] == "/api/x" and got["pushState"] == ["/records"] and got["assign"] == ["/board"]
    assert got["values"] == ["/board?a=1", "/x"]


@needs_node
def test_html_put_in_by_script_is_made_and_a_form_sent_by_script_too():
    steps = r"""
      const a = new Element("a"); a.attrs.href = "/board";
      const inner = new Element("a"); inner.attrs.href = PFX + "/team";
      const box = new Element("div"); box.querySelectorAll = () => [a, inner];
      __observer.cb([{ type: "childList", addedNodes: [Object.assign(box, { nodeType: 1 })] }]);
      const form = new Element("form"); form.attrs.action = "/records/x/move";
      listeners.submit({ target: form, submitter: null });
      calls.push(["attrs", a.attrs.href, inner.attrs.href, form.attrs.action, JSON.stringify(__observer.opts)]);
    """.replace("PFX", json.dumps(PREFIX))
    calls = run_node(inline(), steps)
    attrs = next(c for c in calls if c[0] == "attrs")
    assert attrs[1:4] == [PREFIX + "/board", PREFIX + "/team", PREFIX + "/records/x/move"]
    assert json.loads(attrs[4])["subtree"] is True


@needs_node
@pytest.mark.parametrize("prefix", [PREFIX, ""])
def test_a_fetch_that_finds_the_session_over_reloads_the_page_once(prefix):
    steps = r"""
      const outside = prefix ? "https://apps.example.org/u/owner/other/sign-in" : "https://signin.example.org/login";
      const inside = (prefix || "") + "/records/x";
      __answer = { status: 200, redirected: true, url: "https://apps.example.org" + inside };
      await fetch("/api/ok");                               // redirected inside the app: fine
      __answer = { status: 200, redirected: false, url: "x" }; await fetch("/api/ok");
      __answer = { status: 401 }; await fetch("/api/a");   // the session ended
      await fetch("/api/b");                                    // again at once: not reloaded again
      __answer = { status: 200, redirected: true, url: outside }; await fetch("/api/c");
      store["nova-expired"] = "1"; await fetch("/api/d");       // long ago: reload again
      __answer = { type: "opaqueredirect", status: 0 }; store["nova-expired"] = "1"; await fetch("/api/e");
    """.replace("prefix ?", json.dumps(prefix) + " ?").replace('(prefix || "")', json.dumps(prefix))
    calls = run_node(inline(prefix), steps, pathname=prefix + "/board")
    assert [c[0] for c in calls].count("reload") == 3


@needs_node
def test_the_whole_script_parses():
    from nova.web.assets import CSS  # noqa: F401  (the script and the sheet are one module)
    out = subprocess.run([NODE, "--check", "-"], input=JS, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    out = subprocess.run([NODE, "--check", "-"], input=JSON_SCRIPT(pfx.script_tag(PREFIX)), capture_output=True,
                         text=True, timeout=60)
    assert out.returncode == 0, out.stderr


def test_a_vendored_script_a_page_asks_for_carries_the_prefix_and_is_served_as_it_is(hub, app, tapas_mode):
    """A page that asks for the code editor (``layout(scripts=...)``) names it under the app's prefix; the file itself
    is the bundle, with no address of the app's written into it."""
    page = app.layout({}, "Editor", "<p>x</p>", scripts=("codemirror.js",))
    code, _, out = pfx.on_the_way_out(PREFIX, 200, {"Content-Type": "text/html; charset=utf-8"}, page.encode())
    srcs = [v for t, k, v in addresses(out) if t == "script" and k == "src"]
    assert PREFIX + "/static/app.js" in srcs
    vendored = [v for v in srcs if "/static/vendor/" in v]
    assert len(vendored) == 1 and vendored[0].startswith(PREFIX + "/static/vendor/codemirror.js?v=")
    status, headers, body = get(app, hub, "/static/vendor/codemirror.js", prefix=None)
    assert status == 200 and b"NovaCodeMirror" in body and PREFIX.encode() not in body
