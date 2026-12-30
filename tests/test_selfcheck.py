"""``nova selfcheck`` (nova/selfcheck.py): passes on a sound install and prints the commit; names each failed check;
never writes a secret's value; writes nothing."""

import http.server
import io
import json
import stat
import threading
import time

import pytest

from nova import selfcheck
from nova.integrations import tapas
from tests.conftest import TEST_URI


SERVED = {"status": {"tapas": False, "prefix": None, "modules_not_running": {},
                     "connectors_not_running": {}, "organization_not_running": ""},
          "root": 401, "headers": [], "paths": []}


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        SERVED["headers"].append(dict(self.headers))
        SERVED["paths"].append(self.path)
        if self.path.startswith("/search"):
            body = json.dumps({"query": "nova", "results": []}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
        elif self.path.startswith("/api/selfcheck"):
            body = json.dumps(SERVED["status"]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
        elif self.path == "/" and SERVED["root"] != 401:
            body = b"hello"
            self.send_response(SERVED["root"])
            if 300 <= SERVED["root"] < 400:
                self.send_header("Location", "/elsewhere")   # followed, it would answer 401
        else:
            body = b"sign in"
            self.send_response(401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    SERVED["headers"].clear()
    SERVED["paths"].clear()
    SERVED["root"] = 401
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def sound(server, monkeypatch):
    """An environment in which every check passes: no outside host to reach, a server that answers on a port."""
    monkeypatch.setattr(selfcheck, "OUTSIDE_HOSTS", ())
    env = {"NOVA_SECRET": "s3cret-value-1234567890", "ANTHROPIC_API_KEY": "sk-ant-secret-value-xyz",
           "NOVA_DATABASE": TEST_URI, "NOVA_SEARCH_URL": f"http://127.0.0.1:{server}", "NOVA_COMMIT": "abc123def456"}
    return env, server


def run(env, port, modules=None):
    out = io.StringIO()
    code = selfcheck.main(port=port, env=env, out=out, modules=modules)
    return code, out.getvalue()


@pytest.mark.integration   # the check opens the database by itself
def test_passes_on_a_sound_install_and_prints_the_commit(sound):
    env, port = sound
    code, text = run(env, port)
    assert code == 0, text
    assert text == "nova selfcheck: passed (commit abc123def456)\n"


def test_each_failed_check_is_named(sound):
    env, port = sound
    env["NOVA_DATABASE"] = "mongodb://127.0.0.1:1/?replicaSet=rs0&directConnection=true&serverSelectionTimeoutMS=300"
    del env["NOVA_SECRET"]
    env["NOVA_SEARCH_URL"] = "http://127.0.0.1:1"
    code, text = run(env, port)
    lines = text.splitlines()
    assert code == 1
    assert lines[0] == "nova selfcheck: failed (commit abc123def456)"
    failed = {line.split(":")[0].strip(): line for line in lines[1:] if line.startswith("  ")}
    assert set(failed) == {"mongo", "secrets", "search"}
    assert "NOVA_SECRET is not set" in failed["secrets"]


def test_nova_not_answering_is_named(sound):
    env, _ = sound
    code, text = run(env, 1)
    assert code == 1
    assert text.splitlines()[1].startswith("  nova answers: nothing answers on port 1")


def test_an_unreachable_outside_host_is_named(sound, monkeypatch):
    env, port = sound
    monkeypatch.setattr(selfcheck, "OUTSIDE_HOSTS", ("127.0.0.1",))  # nothing listens on its port 443
    monkeypatch.setattr(selfcheck, "TIMEOUT", 2.0)
    code, text = run(env, port)
    assert code == 1
    assert "  outside hosts: no TLS handshake with 127.0.0.1" in text


@pytest.mark.integration   # the check opens the database by itself
def test_a_missing_optional_key_is_a_note_not_a_failure(sound):
    env, port = sound
    del env["ANTHROPIC_API_KEY"]
    code, text = run(env, port)
    assert code == 0
    assert text.splitlines() == ["nova selfcheck: passed (commit abc123def456)",
                                 "nova selfcheck: note: secrets: ANTHROPIC_API_KEY is not set"]


def test_never_writes_a_secrets_value(sound):
    env, port = sound
    # a failing Mongo whose URL holds a password, and a check that breaks with a secret in its message
    env["NOVA_DATABASE"] = ("mongodb://nova_app:hunter2hunter2@127.0.0.1:1/nova?replicaSet=rs0&directConnection=true"
                            "&serverSelectionTimeoutMS=300")

    @selfcheck.check("leaky")
    def leaky(ctx):
        raise RuntimeError(f"cannot use {ctx.env['NOVA_SECRET']} or {ctx.env['ANTHROPIC_API_KEY']}")

    try:
        code, text = run(env, port)
    finally:
        selfcheck.CHECKS[:] = [c for c in selfcheck.CHECKS if c[0] != "leaky"]
    assert code == 1
    assert "leaky: RuntimeError" in text
    for value in ("hunter2hunter2", env["NOVA_SECRET"], env["ANTHROPIC_API_KEY"]):
        assert value not in text


def test_scrub_removes_url_passwords_and_secret_values():
    env = {"NOVA_SECRET": "abcdefghij", "OTHER": "visible-value"}
    text = selfcheck.scrub("mongodb://u:pw123@host:1/db and abcdefghij and visible-value", env)
    assert "pw123" not in text and "abcdefghij" not in text
    assert "visible-value" in text


def test_a_check_that_breaks_is_a_failed_check_not_a_crash(sound):
    env, port = sound

    @selfcheck.check("broken")
    def broken(ctx):
        raise ZeroDivisionError("x")

    try:
        code, text = run(env, port)
    finally:
        selfcheck.CHECKS[:] = [c for c in selfcheck.CHECKS if c[0] != "broken"]
    assert code == 1
    assert "  broken: ZeroDivisionError: x" in text


def test_the_commit_comes_from_the_environment_then_the_file(tmp_path):
    assert selfcheck.commit({"NOVA_COMMIT": "aaa"}) == "aaa"
    f = tmp_path / "COMMIT"
    f.write_text("bbb\n")
    assert selfcheck.commit({"NOVA_COMMIT": "unknown", "NOVA_COMMIT_FILE": str(f)}) == "bbb"
    assert selfcheck.commit({"NOVA_COMMIT_FILE": str(tmp_path / "none")}) == "unknown"


@pytest.mark.integration   # the check opens the database by itself
def test_it_writes_nothing_to_the_database(sound):
    import pymongo
    env, port = sound
    env["NOVA_DATABASE"] = TEST_URI.replace("27118/", "27118/selfcheck_probe", 1)
    client = pymongo.MongoClient(TEST_URI)
    client.drop_database("selfcheck_probe")
    code, text = run(env, port)
    assert code == 0, text
    assert client["selfcheck_probe"].list_collection_names() == []
    client.close()


# ------------------------------------------------------------------------------------------------ a real server
# The checks that ask the server (no viewer, prefix, modules), against a Nova that is served in Tapas mode on a port of
# its own.
PREFIX = "/u/owner/nova"
PUBLIC = "https://apps.example.org" + PREFIX


def serve_hub(monkeypatch, tmp_path):
    from conftest import workshop_overlay
    from nova.hub import Hub
    from nova.web import prefix as pfx
    from nova.web.server import App, make_handler
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.setenv("NOVA_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("NOVA_STATE", str(tmp_path / "state"))
    monkeypatch.setattr(selfcheck, "OUTSIDE_HOSTS", ())
    monkeypatch.delenv("NOVA_SEARCH_URL", raising=False)
    pfx.forget()
    hub = Hub(tmp_path / "state", pack=workshop_overlay())
    hub.install(workshop_overlay())
    app = App(hub)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return hub, app, httpd


@pytest.fixture
def live(monkeypatch, tmp_path, tapas_runtime):
    hub, app, httpd = serve_hub(monkeypatch, tmp_path)
    yield hub, app, httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def named(port, **kw) -> dict:
    """Every check's result, by name."""
    return {r.name: r for r in selfcheck.run_checks(None, port, **kw)}


def gateway(app, path="/board", prefix=PREFIX, peer="10.1.2.3"):
    """A request as Tapas's gateway makes it (not from this machine), for the prefix to be seen."""
    from nova.web import prefix as pfx
    return app.handle("GET", path, {pfx.HEADER: prefix, pfx.PEER_HEADER: peer}, b"")


@pytest.mark.integration   # the check opens the database by itself
def test_a_sound_tapas_install_passes_and_a_request_with_no_viewer_is_refused(live):
    hub, app, port = live
    got = named(port)
    assert all(r.ok for r in got.values()), {n: r.detail for n, r in got.items() if not r.ok}
    assert got["no viewer is refused"].ok and got["anchors"].ok and got["modules"].ok


def test_a_redirect_is_an_answer_and_is_not_followed(server, monkeypatch):
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    SERVED["root"] = 302
    got = named(server)
    assert not got["no viewer is refused"].ok and "302, not 401" in got["no viewer is refused"].detail


def test_a_server_that_answers_a_request_with_no_viewer_fails_the_check(server, monkeypatch):
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    SERVED["root"] = 200
    got = named(server)
    assert not got["no viewer is refused"].ok and "200, not 401" in got["no viewer is refused"].detail


def test_the_prefix_says_no_request_has_come_yet_then_that_it_matched_or_differs(live):
    hub, app, port = live
    assert "no request has come through the gateway yet" in named(port)["prefix"].detail
    assert gateway(app)[0] in (200, 401, 403)
    one = named(port)["prefix"]
    assert one.ok and f"its prefix {PREFIX} matches NOVA_PUBLIC_URL" in one.detail
    gateway(app, prefix="/u/other/app")
    bad = named(port)["prefix"]
    assert not bad.ok and "/u/other/app" in bad.detail and "differs from NOVA_PUBLIC_URL" in bad.detail
    assert PREFIX in bad.detail  # both the first value and the new one are named


def test_the_self_checks_own_requests_never_count_as_the_gateway(live):
    from nova.web import prefix as pfx
    hub, app, port = live
    named(port)  # every check runs, from this machine
    assert pfx.prefix_status()["seen"] is False
    assert "no request has come through the gateway yet" in named(port)["prefix"].detail


def test_only_a_request_with_this_starts_token_from_this_machine_may_ask_for_the_status(live):
    from nova.web import prefix as pfx
    hub, app, port = live
    token = app.selfcheck_token
    here, other = {pfx.PEER_HEADER: "127.0.0.1"}, "10.1.2.3"
    for peer in (other, "203.0.113.9", ""):  # not this machine, with the token
        code, _, body = app.handle("GET", "/api/selfcheck", {pfx.PEER_HEADER: peer, tapas.SELFCHECK_HEADER: token}, b"")
        assert code == 404, peer
        assert b"modules_not_running" not in body
    for sent in (None, "", "wrong", token[:-1], token + "x"):  # this machine, without the token
        head = {**here, **({} if sent is None else {tapas.SELFCHECK_HEADER: sent})}
        assert app.handle("GET", "/api/selfcheck", head, b"")[0] == 404, sent
    code, _, body = app.handle("GET", "/api/selfcheck", {**here, tapas.SELFCHECK_HEADER: token}, b"")
    assert code == 200 and json.loads(body)["tapas"] is True


def test_the_token_is_new_at_each_start_in_a_file_only_its_user_can_read(live, tmp_path):
    hub, app, port = live
    path = tmp_path / "state" / "selfcheck.token"
    assert path.read_text() == app.selfcheck_token and len(app.selfcheck_token) >= 32
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    from nova.web.server import App
    again = App(hub)
    assert again.selfcheck_token != app.selfcheck_token and path.read_text() == again.selfcheck_token
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_without_a_token_on_disk_or_with_a_stale_one_the_checks_that_ask_the_server_fail(live, tmp_path):
    hub, app, port = live
    path = tmp_path / "state" / "selfcheck.token"
    path.write_text("a-token-of-an-earlier-start")
    stale = named(port)
    assert not stale["modules"].ok and "did not take this start's token" in stale["modules"].detail
    assert not stale["prefix"].ok and app.selfcheck_token not in stale["modules"].detail
    path.unlink()
    gone = named(port)
    assert not gone["modules"].ok and "no self-check token" in gone["modules"].detail
    assert gone["nova answers"].ok and gone["anchors"].ok  # what needs no status still runs


@pytest.mark.integration   # the check opens the database by itself
def test_outside_tapas_mode_there_is_no_endpoint_and_the_checks_that_need_it_ask_nothing(server, monkeypatch, tmp_path):
    from conftest import workshop_overlay
    from nova.hub import Hub
    from nova.web import prefix as pfx
    from nova.web.server import App
    monkeypatch.delenv("NOVA_AUTH", raising=False)
    monkeypatch.setenv("NOVA_SECRET", "a-secret-for-this-test-1234")
    monkeypatch.setenv("NOVA_STATE", str(tmp_path / "state"))
    monkeypatch.setattr(selfcheck, "OUTSIDE_HOSTS", ())
    monkeypatch.delenv("NOVA_SEARCH_URL", raising=False)
    hub = Hub(tmp_path / "state", pack=workshop_overlay())
    hub.install(workshop_overlay())
    app = App(hub)
    assert app.selfcheck_token == "" and not (tmp_path / "state" / "selfcheck.token").exists()
    for token in ("", "anything"):
        code, _, _ = app.handle("GET", "/api/selfcheck", {pfx.PEER_HEADER: "127.0.0.1", tapas.SELFCHECK_HEADER: token}, b"")
        assert code == 404
    got = named(server)
    assert all(r.ok for r in got.values()), {n: r.detail for n, r in got.items() if not r.ok}
    assert not [p for p in SERVED["paths"] if p.startswith("/api/selfcheck")]  # it did not even ask


def test_a_module_that_is_not_running_fails_the_modules_check(live):
    hub, app, port = live
    hub.module_problems["shelf"] = "its files differ from what was reviewed"
    bad = named(port)["modules"]
    assert not bad.ok and "the module shelf is not running: its files differ" in bad.detail


def test_anchors_that_are_not_a_database_or_do_not_answer_are_named(live, monkeypatch):
    hub, app, port = live
    monkeypatch.setenv("NOVA_ANCHORS", "/tmp/not-a-database.anchors")
    bad = named(port)["anchors"]
    assert not bad.ok and "must be a mongodb:// address" in bad.detail
    monkeypatch.setenv("NOVA_ANCHORS", "mongodb://anchors:hunter2hunter2@127.0.0.1:1/nova_anchors?serverSelectionTimeoutMS=300")
    bad = named(port)["anchors"]
    assert not bad.ok and "hunter2hunter2" not in bad.detail


@pytest.mark.integration   # the check opens the database by itself
def test_no_check_writes_and_none_asks_as_a_person(live, server):
    """The self-check only reads: it writes no record, event, request or pick, and sends no ``X-Tapas-*`` header."""
    hub, app, port = live
    assert [n for n, _ in selfcheck.CHECKS] == ["nova answers", "mongo", "secrets", "search", "frames", "outside hosts",
                                                "no viewer is refused", "anchors", "sandbox", "prefix", "modules"]
    assert not [n for n, fn in selfcheck.CHECKS if getattr(fn, "writes", False)]
    import inspect
    assert list(inspect.signature(selfcheck.run_checks).parameters) == ["env", "port", "modules"]   # no fresh run, no hourly one
    counts = lambda: {c: hub.db[c].count({}) for c in hub.db.collections()}  # noqa: E731
    head, before = hub.track.head()["seq"], counts()
    got = named(port)
    assert all(r.ok for r in got.values()), {n: r.detail for n, r in got.items() if not r.ok}
    assert hub.track.head()["seq"] == head and counts() == before
    assert not hub.db.access_requests.find({}) and not hub.db.events.exists({"action": "demo.picked"})
    # and what it sent: against a recording server
    SERVED["status"] = {**SERVED["status"], "tapas": True, "prefix": {"seen": False, "expected": PREFIX, "matches": False,
                                                                      "others": [], "bare": False, "prefix": ""}}
    try:
        named(server)
    finally:
        SERVED["status"] = {**SERVED["status"], "tapas": False, "prefix": None}
    assert SERVED["headers"] and not [k for h in SERVED["headers"] for k in h if k.lower().startswith("x-tapas-")]
    assert not [p for p in SERVED["paths"] if p.split("?")[0] in ("/pick", "/logout", "/team", "/board", "/records")]


def test_the_status_the_server_gives_the_self_check_names_no_demo_and_no_picker(live):
    from nova.web import prefix as pfx
    hub, app, port = live
    code, _, body = app.handle("GET", "/api/selfcheck", {pfx.PEER_HEADER: "127.0.0.1",
                                                         tapas.SELFCHECK_HEADER: app.selfcheck_token}, b"")
    assert code == 200 and not {"demo", "picker"} & set(json.loads(body))


@pytest.mark.integration   # the check opens the database by itself
def test_the_checks_run_again_every_hour_with_the_same_lines(live):
    hub, app, port = live
    out = io.StringIO()
    t = selfcheck.start_hourly(port, interval=0.05, out=out)
    try:
        deadline = time.time() + 30
        while "nova selfcheck:" not in out.getvalue() and time.time() < deadline:
            time.sleep(0.1)
    finally:
        t.stop.set()  # the clock must not outlive the test: it would go on every 50 ms for the rest of the shard
        t.join(timeout=60)
    assert not t.is_alive()
    first = out.getvalue().splitlines()[0]
    assert first.startswith("nova selfcheck: passed (commit "), out.getvalue()
    assert selfcheck.start_hourly(port, interval=0) is None


# ------------------------------------------------------------------------------------------------ Collabora in the pod
_DISCOVERY = """<?xml version="1.0"?><wopi-discovery><net-zone name="external-http">
<app name="writer"><action ext="docx" name="edit" urlsrc="http://127.0.0.1:9982/u/o/nova/cool/browser/x/cool.html?"/></app>
<app name="calc">{xlsx}</app><app name="impress">{pptx}</app></net-zone><proof-key modulus="AQAB" exponent="AQAB"/></wopi-discovery>"""


@pytest.fixture
def cool_server():
    """A stand-in for coolwsd's discovery on a loopback port; ``served["xlsx"]`` and ``served["pptx"]`` are the calc and impress apps' actions."""
    served = {"xlsx": '<action ext="xlsx" name="view" urlsrc="http://127.0.0.1:9982/u/o/nova/cool/browser/x/cool.html?"/>',
              "pptx": '<action ext="pptx" name="view" urlsrc="http://127.0.0.1:9982/u/o/nova/cool/browser/x/cool.html?"/>',
              "code": 200}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = _DISCOVERY.replace("{xlsx}", served["xlsx"]).replace("{pptx}", served["pptx"]).encode()
            ok = self.path == "/u/o/nova/cool/hosting/discovery" and served["code"] == 200
            self.send_response(200 if ok else 404)
            self.send_header("Content-Length", str(len(body) if ok else 0))
            self.end_headers()
            if ok:
                self.wfile.write(body)

        def log_message(self, *a):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield served, httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def _with_cool(env, port):
    local = f"127.0.0.1:{port}"
    return {**env, "NOVA_COLLABORA_LOCAL": local, "NOVA_COLLABORA_URL": "https://apps.example.org/u/o/nova/cool",
            "NOVA_COLLABORA_DISCOVERY_URL": f"http://{local}/u/o/nova/cool"}


@pytest.fixture
def editor():
    """The part whose check this is (the office editor's connector), as the server names it to the self-check."""
    from nova import connectors, pack as packmod
    return [packmod.load_module(str(connectors.SHIPPED_DIR / "collabora"))]


@pytest.mark.integration   # the check opens the database by itself
def test_collabora_in_the_pod_is_checked_for_docx_xlsx_and_pptx_viewing(sound, cool_server, editor):
    env, port = sound
    served, cport = cool_server
    code, text = run(_with_cool(env, cport), port, editor)
    assert code == 0, text
    assert "nova selfcheck: note: collabora: coolwsd answers on 127.0.0.1:" in text
    assert ".docx, .xlsx and .pptx" in text
    assert "AQAB" not in text and "https://apps.example.org" not in text  # it prints no key and no address of the app


def test_collabora_that_does_not_answer_or_cannot_view_is_named(sound, cool_server, editor):
    env, port = sound
    served, cport = cool_server
    served["xlsx"] = ""
    code, text = run(_with_cool(env, cport), port, editor)
    assert code == 1 and "  collabora: coolwsd's discovery does not offer to view .xlsx" in text
    served["code"] = 404
    code, text = run(_with_cool(env, cport), port, editor)
    assert code == 1 and "  collabora: coolwsd does not answer on 127.0.0.1:" in text
    bad = {**_with_cool(env, cport), "NOVA_COLLABORA_LOCAL": "10.0.0.5:9982"}
    code, text = run(bad, port, editor)
    assert code == 1 and "is not a loopback address" in text


def test_collabora_whose_discovery_lacks_pptx_is_named_as_lacking_it(sound, cool_server, editor):
    env, port = sound
    served, cport = cool_server
    served["pptx"] = ""
    code, text = run(_with_cool(env, cport), port, editor)
    assert code == 1 and "  collabora: coolwsd's discovery does not offer to view .pptx\n" in text
    served["xlsx"] = ""
    code, text = run(_with_cool(env, cport), port, editor)
    assert code == 1 and "does not offer to view .xlsx and .pptx" in text


@pytest.mark.integration   # the check opens the database by itself
def test_without_collabora_nothing_is_said_unless_the_start_turned_it_off(sound, editor):
    env, port = sound
    assert run(env, port, editor)[1] == "nova selfcheck: passed (commit abc123def456)\n"
    code, text = run({**env, "NOVA_COLLABORA_OFF": "coolwsd did not answer in 90 s"}, port, editor)
    assert code == 0 and "note: collabora: Collabora is off in this pod: coolwsd did not answer in 90 s" in text
