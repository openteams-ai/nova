"""Answering work takes as long as it takes to write the answer, not to draw pages (what a walk showed: an answer
in a dialog took six to eleven seconds, the move itself under two). A dialog's own post is told where to go
(204, ``X-Redirect``), and not sent there as a 303 that a fetch follows, which drew the whole next page for nothing before the
browser asked for it again. And inside one request the same definition rows (a type's, a workflow's) are read from the
database once, not once for each record, notice and menu entry the page names."""

import threading
from http.server import ThreadingHTTPServer

import pytest

from conftest import M, item_for, quiet, visit_run
from nova.web.server import App, make_handler
from test_web import browser, passphrase


@pytest.fixture
def web(hub):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


NOTE = {"subjective": "Noisy fan 4 days", "objective": "", "assessment": "Worn fan bearing", "plan": "Fluids, rest",
        "fault_codes": "462", "assign:workshop-appointment-request/sign": "amara"}


def sign_in(hub, web):
    from nova.agents.runner import run_all_local
    run_all_local(hub, log=quiet)
    page = browser(web)
    assert page("POST", "/login", {"member": "amara", "passphrase": passphrase(hub, "amara")})[0] == 303
    return page


def post_answer(hub, web, extra):
    """Amara answers the visit note's step with a form, as a browser posts it: nothing followed, what came back."""
    import urllib.error
    import urllib.parse
    import urllib.request
    page = sign_in(hub, web)
    edit = item_for(hub, visit_run(hub), "edit")
    req = urllib.request.Request(
        f"{web}/items/{edit}/complete", method="POST", data=urllib.parse.urlencode(NOTE).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded", "Origin": web, "Cookie": page.jar["cookie"], **extra})

    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        with urllib.request.build_opener(Stay).open(req, timeout=60) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


def test_a_dialog_s_answer_is_told_where_to_go_not_sent_there(hub, web):
    code, headers, body = post_answer(hub, web, {"X-Modal": "1"})  # the modal's fetch says so
    assert code == 204 and body == b"" and "Location" not in headers
    assert headers["X-Redirect"].startswith("/")
    assert item_for(hub, visit_run(hub), "sign")  # and the answer was taken: the next step is open


def test_a_post_that_is_not_a_dialog_s_is_sent_on_as_before(hub, web):
    code, headers, body = post_answer(hub, web, {})
    assert code == 303 and headers["Location"].startswith("/") and "X-Redirect" not in headers


def test_the_script_asks_for_the_redirect_and_stays_busy_till_the_page_moves_on():
    from nova.web.assets import JS
    assert 'headers: { "X-Modal": "1" }' in JS and 'res.headers.get("X-Redirect")' in JS
    assert "function sayWorking" in JS and "Working…" in JS and 'class="jr-spin"' in JS
    assert "if (!f.dataset.posted) setTimeout" in JS  # a dialog's form is not freed by the old fifteen-second guard


def test_definition_rows_are_read_once_in_a_request_and_a_change_in_it_ends_the_keeping(hub, monkeypatch):
    from nova import store
    reads = []
    real = store.Collection.find

    def counting(self, *a, **k):
        if self.name in ("type_versions", "workflow_versions"):
            reads.append(self.name)
        return real(self, *a, **k)
    monkeypatch.setattr(store.Collection, "find", counting)
    first = list(hub.record_types())
    reads.clear()
    for _ in range(5):
        hub.record_types()
    outside = len(reads)
    assert outside >= 5  # outside a request every read asks the database, so a change made elsewhere is in force at once
    reads.clear()
    with hub.definitions_read_once():
        for _ in range(5):
            assert list(hub.record_types()) == first
        with hub.definitions_read_once():  # a request inside it (a page that draws another) shares it
            hub.record_types()
        inside = len(reads)
        assert inside * 3 <= outside, (inside, outside)
        # a definition's table written in this request (what a rollback puts back counts too): what is read from then
        # on is the database's, every time
        hub.db.type_versions.update({"_id": "no-such-type@1"}, {"$set": {"note": "x"}})
        reads.clear()
        hub.record_types()
        once = len(reads)
        hub.record_types()
        assert once > 0 and len(reads) == 2 * once
    reads.clear()
    hub.record_types()
    assert len(reads) == once  # and the next request starts from the database again


def test_the_roles_and_classes_made_under_settings_are_read_once_in_a_request_and_read_again_once_one_is_written(hub, monkeypatch):
    """Every write of a record asks which record types there are (a hundred times in a move that makes a package of documents),
    and that asked the database for the roles and access classes made under Settings each time: a third of a minute's work."""
    from nova import store
    reads = []
    real = store.Collection.find

    def counting(self, *a, **k):
        if self.name in ("roles", "data_classes"):
            reads.append(self.name)
        return real(self, *a, **k)
    monkeypatch.setattr(store.Collection, "find", counting)
    for _ in range(5):
        hub.record_types()
    assert reads.count("roles") >= 5 and reads.count("data_classes") >= 5   # outside a request: the database every time
    reads.clear()
    with hub.definitions_read_once():
        for _ in range(5):
            hub.record_types()
            hub.family("Document")
        assert reads.count("roles") <= 1 and reads.count("data_classes") <= 1, reads
        # one is made in this request: it is in the next read of them, and the keeping ends for the rest of the request
        hub.db.data_classes.insert({"_id": "made-here", "id": "made-here", "name": "Made here", "description": "", "module": "",
                                    "record_types": [], "made_by": "someone"})
        assert "made-here" in {d["id"] for d in hub.pack.all_data_classes()}
    assert "made-here" in {d["id"] for d in hub.pack.all_data_classes()}   # outside, as before
    hub.db.data_classes.delete({"_id": "made-here"})


def test_a_browser_that_went_away_before_the_answer_is_no_traceback_in_the_log(hub, monkeypatch):
    """A move that takes a minute is given up on by the browser: writing the answer then fails with a broken pipe, which is the
    client's doing and not a fault of Nova's. It used to reach ``handle_error``, which prints the traceback."""
    import socket
    gone, answering, faults = threading.Event(), threading.Event(), []

    class Slow:
        def handle(self, method, path, headers, body):
            answering.set()
            gone.wait(10)
            return 200, {"Content-Type": "text/plain"}, b"x" * (16 * 1024 * 1024)   # more than the socket's buffers hold

    class Quiet(ThreadingHTTPServer):
        daemon_threads = False   # so that closing the server waits for the thread that was answering

        def handle_error(self, request, client_address):
            faults.append(client_address)
    httpd = Quiet(("127.0.0.1", 0), make_handler(Slow()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        c = socket.create_connection(("127.0.0.1", httpd.server_port))
        c.sendall(b"GET /records/Slow/1 HTTP/1.1\r\nHost: x\r\n\r\n")
        assert answering.wait(10)
        c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")   # closed with a reset, as a browser's tab does
        c.close()
        gone.set()
        httpd.shutdown()
        httpd.server_close()   # waits for the thread answering the one that went away
    finally:
        gone.set()
    assert faults == []
