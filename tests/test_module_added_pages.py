"""Adding a module as a signed file from the Modules page (#526): who may, what is refused before and after it is read, and what
the module's own page says of a package that waits. The organization and the packages are tests/test_module_added.py's."""

import html
import queue
import re
import socket
import threading
from urllib.parse import urlencode

import pytest

from conftest import M
from nova import module_package as mp
from nova import module_store
from nova.hub import Hub
from nova.live import live_of
from nova.web import server as web
from nova.web.server import MAX_BODY, App
from test_module_added import _add, _package, _signed, _state, keys, made, trust  # noqa: F401 - fixtures too
from test_module_kept import _copies, _events, _organization, _pump, _put_in, _says, mods  # noqa: F401 - mods is a fixture

PLACE = {"host": "nova.example.org", "origin": "http://nova.example.org"}


def _at(hub, who, **more) -> dict:
    """The headers of a page that person has open."""
    return {**PLACE, "cookie": f"nova_session={hub.start_session(M(hub, who))}", **more}


def _file(data, name="pump-2.nova-module", field="file") -> tuple:
    body = (f'--xx\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n").encode() + data + b"\r\n--xx--\r\n"
    return {"content-type": "multipart/form-data; boundary=xx"}, body


def _send(hub, headers, data, **words):
    more, body = _file(data, **words)
    code, head, said = App(hub, dev=False).handle("POST", "/modules/add", {**headers, **more}, body)
    return code, head, html.unescape(said.decode())


def _post(hub, who, path, **fields):
    code, head, said = App(hub, dev=False).handle(
        "POST", path, _at(hub, who, **{"content-type": "application/x-www-form-urlencoded"}), urlencode(fields).encode())
    return code, head, html.unescape(said.decode())


LIST = "/records/NovaModule"


def _get(hub, who, path) -> str:
    code, _, said = App(hub, dev=False).handle("GET", path, _at(hub, who), b"")
    assert code == 200, (code, said[:300])
    return html.unescape(said.decode())


def _fields(page, action) -> dict:
    """The hidden fields of the form on ``page`` that posts to ``action``, as a browser sends them."""
    form = re.search(rf'<form method="post" action="{re.escape(action)}".*?</form>', page, re.S)
    return dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', form.group(0)))


def test_a_policy_owner_adds_a_file_and_two_put_it_in_force_from_the_pages(tmp_path, mods, made, keys):
    state, hub = _organization(tmp_path, mods)
    page = _get(hub, "lee", LIST)
    assert 'action="/modules/add"' in page and 'accept=".nova-module"' in page and f'data-max-bytes="{mp.MAX_PACKAGE}"' in page
    assert "add-module" not in _get(hub, "wren", LIST)
    data = made("2")
    code, head, _ = _send(hub, _at(hub, "lee"), data)
    assert (code, head["Location"]) == (303, "/modules/pump") and _events(hub, "module.added")[0]["actor"] == "lee"
    page = _get(hub, "lee", "/modules/pump")
    for words in ("Upgrade from version 1 to version 2", "Version 2, added by Lee Fraser, signed by Acme Software, waits for review",
                  "Acme Software (acme), with the key", keys["acme"].id[:12], _package(data).sha256, "Lee Fraser", "Check who made it.",
                  "Another publisher made this version: it is signed by Acme Software (acme), and version 1, in force, is Nova's own",
                  "I have reviewed it", "Drop it", "What changed in version 2"):
        assert words in page, words
    assert keys["acme"].id not in page   # the short of it is enough to compare
    assert "Upgrade to version 2" in _get(hub, "lee", LIST)
    assert "waits" not in _get(hub, "wren", LIST) or "Manage" not in _get(hub, "wren", LIST)
    assert _post(hub, "lee", "/modules/pump/review-code", **_fields(page, "/modules/pump/review-code"))[0] == 303
    page = _get(hub, "kai", "/modules/pump")
    assert _post(hub, "kai", "/modules/pump/upgrade", **_fields(page, "/modules/pump/upgrade"))[0] == 303
    assert _says(hub) == _says(Hub(state)) == "version 2" and hub.waiting_package("pump") is None
    page = _get(hub, "lee", "/modules/pump")
    assert "Version 2 is running" in page and "Drop it" not in page


def test_a_module_that_is_not_here_is_listed_and_installed_from_its_page(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    assert _send(hub, _at(hub, "kai"), made("5", "siren"))[1]["Location"] == "/modules/siren"
    page = _get(hub, "lee", LIST)
    assert "Version 5, added by Kai Murray, signed by Acme Software, waits for review." in page and 'href="/modules/siren"' in page
    page = _get(hub, "lee", "/modules/siren")
    assert "Install version 5" in page and "type Siren" in page and "Check who made it" not in page
    _post(hub, "lee", "/modules/siren/review-code", **_fields(page, "/modules/siren/review-code"))
    page = _get(hub, "kai", "/modules/siren")
    assert _post(hub, "kai", "/modules", **_fields(page, "/modules"))[0] == 303
    assert _says(hub, "siren") == "version 5"


def test_a_page_opened_before_the_package_was_replaced_signs_for_nothing(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    _add(hub, made("2"))
    page = _get(hub, "lee", "/modules/pump")
    _add(hub, made("3"), "kai")
    code, _, said = _post(hub, "lee", "/modules/pump/review-code", **_fields(page, "/modules/pump/review-code"))
    assert code == 422 and "changed since you opened the page" in said and len(_events(hub, "module.code_approved")) == 1
    _put_in(hub, "pump")
    _add(hub, made("4"))
    hub.approve_module_code(M(hub, "lee"), "pump")
    page = _get(hub, "kai", "/modules/pump")
    _add(hub, made("5"))
    code, _, said = _post(hub, "kai", "/modules/pump/upgrade", **_fields(page, "/modules/pump/upgrade"))
    assert code == 422 and "changed since you opened the page" in said and _says(hub) == "version 3"


def test_going_back_to_an_older_version_is_called_that(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    _pump(mods, "7")
    _put_in(hub, "pump")
    _add(hub, made("6"))
    hub.approve_module_code(M(hub, "lee"), "pump")
    assert "Go back to version 6" in _get(hub, "kai", LIST)
    page = _get(hub, "kai", "/modules/pump")
    assert "Go back from version 7 to version 6" in page and "is older than the one in force" in page
    assert 'data-confirm="Go back to version 6 of pump? You sign it in.">Go back</button>' in page and "Upgrade from" not in page


def test_a_package_is_dropped_from_its_page_by_any_policy_owner(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    for mid in ("pump", "siren"):
        _add(hub, made("2", mid))
    listed = lambda: _get(hub, "lee", LIST).partition("<main")[2]   # noqa: E731 - the page, without the links beside it
    assert "siren" in listed() and "waits" in listed()
    code, head, _ = _post(hub, "wren", "/modules/pump/drop")
    assert code == 403 and hub.waiting_package("pump")
    for mid in ("pump", "siren"):
        code, head, _ = _post(hub, "kai", f"/modules/{mid}/drop")
        assert (code, head["Location"]) == (303, "/modules") and hub.waiting_package(mid) is None
    row = lambda mid: re.search(rf'<tr><td><a href="{LIST}/{mid}">.*?</tr>', listed(), re.S)[0]   # noqa: E731
    assert "Not installed" in row("siren") and "Installed" in row("pump") and not re.search("waits for|Drop it|Upgrade", row("siren") + row("pump"))
    code, _, said = _post(hub, "kai", "/modules/pump/drop")
    assert code == 422 and "No package of the module pump waits here" in said


# ------------------------------------------------------------------------------------------- refused
def test_a_file_that_is_not_taken_is_said_on_the_modules_page(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    before = _state(hub)
    for data, words in ((b"not a module", "The file is not a module package"), (b"", "Choose the module file to add"),
                        (made("2", key="stranger"), "a key this Nova does not trust")):
        code, _, page = _send(hub, _at(hub, "lee"), data)
        alert = re.search(r'<div class="flash error" role="alert">(.*?)</div>', page, re.S)
        assert code == 422 and words in alert.group(1) and 'action="/modules/add"' in page and 'href="/records/NovaModule/pump"' in page, words
    code, _, page = _send(hub, _at(hub, "lee"), made("2"), field="other")
    assert code == 422 and "Choose the module file to add" in page and _state(hub) == before


def test_who_may_not_add_or_drop_is_refused_whatever_they_send(tmp_path, mods, made):
    _, hub = _organization(tmp_path, mods)
    data, lee = made("2"), M(hub, "lee")
    _add(hub, made("9", "siren"))
    before = _state(hub)
    bearer = {**PLACE, "authorization": "Bearer " + hub.issue_token(lee, "lee", "test")}   # a policy owner's own token
    signed_in = _at(hub, "lee")
    for who, headers in {"no policy owner": _at(hub, "dale"), "a token": bearer, "nobody": PLACE,
                         "another site": {**signed_in, "origin": "http://evil.example.org"}}.items():
        for path, (more, body) in (("/modules/add", _file(data)),
                                   ("/modules/siren/drop", ({"content-type": "application/x-www-form-urlencoded"}, b""))):
            code, head, _ = App(hub, dev=False).handle("POST", path, {**headers, **more}, body)
            assert code in (401, 403) or (code == 303 and head["Location"].startswith("/login")), (who, path, code)
    assert _state(hub) == before and hub.waiting_package("siren")
    code, _, said = App(hub, dev=False).handle("POST", "/modules/add", {**bearer, **_file(data)[0]}, _file(data)[1])
    assert code == 403 and b"never with a token" in said


def test_the_page_opens_and_drops_a_package_whose_files_are_damaged(tmp_path, mods, made):
    state, hub = _organization(tmp_path, mods)
    for mid in ("pump", "siren"):
        _add(hub, made("3", mid))
        hub.db[module_store.COLLECTION].delete({"_id": f"{mid}@{hub.waiting_package(mid)['files']}"})
    page = _get(hub, "lee", LIST)
    assert page.count("is not offered, for") == 2 and 'href="/records/NovaModule/siren"' in page
    _pump(mods, "4")
    for mid, also in (("pump", "Upgrade from version 1 to version 4"), ("siren", "Version 3 was added")):
        page = _get(hub, "lee", f"/modules/{mid}")
        assert also in page and "Version 3 was added" in page and "is not offered, for" in page and page.count("Drop it") == 1
        assert _post(hub, "lee", f"/modules/{mid}/drop")[0] == 303
    assert len(_copies(hub)) == 1 and not _copies(hub, "siren")


def test_the_pages_open_on_a_package_whose_definitions_do_not_fit(tmp_path, mods, made, keys):
    """Signed, and JSON that reads, but not a type Nova can use: what it changes is only proposed, and the pages still open."""
    _, hub = _organization(tmp_path, mods)
    files = dict(_package(made("2")).files)
    _add(hub, _signed(keys, {**files, "types/Pump.json": b'{"id": "Pump", "key": "PUM", "label": "Pump", "field": 5}'}))
    assert "Drop it" in _get(hub, "lee", "/modules/pump") and "Upgrade to version 2" in _get(hub, "lee", LIST)


# ------------------------------------------------------------------------------------------- how much is read
def test_a_file_over_the_limit_is_refused_before_it_is_read(tmp_path, mods, monkeypatch):
    """Through the listener ``serve`` starts: a first chunk that says it is over the limit, and is never sent, is answered."""
    _, hub = _organization(tmp_path, mods)
    monkeypatch.setattr(Hub, "add_module_package", lambda *a: pytest.fail("the file was read"))
    limit = App.body_limit("POST", "/modules/add?x=1", {})
    assert mp.MAX_PACKAGE < limit <= mp.MAX_PACKAGE + 64 * 1024 < MAX_BODY
    assert App.body_limit("POST", "/modules", {}) == App.body_limit("POST", "/records/Pump", {}) == MAX_BODY
    up = queue.Queue()

    class Listener(web.ThreadingHTTPServer):
        def serve_forever(self, *a, **k):
            up.put(self)
            super().serve_forever(*a, **k)
    monkeypatch.setattr(web, "ThreadingHTTPServer", Listener)
    monkeypatch.setattr(type(live_of(hub)), "start_sweeper", lambda self: None)
    threading.Thread(target=web.serve, args=(hub, "127.0.0.1", 0), daemon=True).start()
    httpd = up.get(timeout=60)
    try:
        port = httpd.server_address[1]
        head = {**_at(hub, "lee"), "host": f"127.0.0.1:{port}", "origin": f"http://127.0.0.1:{port}", "accept": "text/html",
                "content-type": "multipart/form-data; boundary=xx", "transfer-encoding": "chunked"}
        got = b""
        with socket.create_connection(("127.0.0.1", port), timeout=30) as c:
            c.sendall(("POST /modules/add HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in head.items())
                       + f"\r\n{limit + 1:x}\r\n").encode())
            while chunk := c.recv(65536):
                got += chunk
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert got.split(b"\r\n", 1)[0].split()[1] == b"413"
    assert b"This file is more than 10 MB; a file may be at most 10 MB." in got
