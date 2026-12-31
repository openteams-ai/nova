"""nova/outside.py: a credentialed client for an outside service's JSON API, and ``Hub.outside``, which puts each call
on the track. The service here is a fake on 127.0.0.1 (ephemeral port), reached only through the test hooks
(``mcp_client._allow_for_tests``, which also sets ``internet._TEST_REACHABLE``): without them the address is refused,
and nothing in configuration can reach them."""

import ast
import json
import threading
import time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import station
from nova import clock
from nova import internet, mcp_client, outside
from nova.hub import Denied

READ, WRITE = "read-token-AAAA1111", "write-token-BBBB2222"
ROOT = Path(__file__).resolve().parent.parent / "nova"


class Fake:
    """A service that answers a few addresses, and keeps every request it was sent."""

    def __init__(self, other=None):
        self.hits, self.other = [], other
        self.hold = threading.Event()
        fake = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def reply(self, status, body=b"", ctype="application/json; charset=utf-8", extra=(), length=True):
                self.send_response(status)
                if body or status != 304:
                    self.send_header("Content-Type", ctype)
                if length:
                    self.send_header("Content-Length", str(len(body)))
                else:
                    self.send_header("Connection", "close")
                    self.close_connection = True
                for k, v in extra:
                    self.send_header(k, v)
                self.end_headers()
                if status != 304:
                    self.wfile.write(body)

            def seen(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                fake.hits.append({"method": self.command, "path": self.path, "headers": dict(self.headers),
                                  "body": raw})
                return raw

            def do_GET(self):
                self.seen()
                path = self.path.split("?")[0]
                if path == "/api/ok":
                    if self.headers.get("If-None-Match") == '"v1"':
                        return self.reply(304, extra=[("ETag", '"v1"')])
                    return self.reply(200, json.dumps({"ok": True, "query": self.path.partition("?")[2]}).encode(),
                                      extra=[("ETag", '"v1"')])
                if path == "/api/redirect":
                    return self.reply(302, extra=[("Location", "/api/ok")])
                if path == "/api/redirect-away":
                    return self.reply(307, extra=[("Location", fake.other.url + "/api/ok")])
                if path == "/api/missing":
                    return self.reply(404, json.dumps({"message": "Not Found"}).encode())
                if path == "/api/echo-token":  # a careless service that says the token back
                    got = self.headers.get("Authorization", "")
                    return self.reply(401, json.dumps({"message": f"Bad credentials: {got}"}).encode())
                if path == "/api/wait":
                    return self.reply(403, json.dumps({"message": "secondary rate limit"}).encode(),
                                      extra=[("Retry-After", "30")])
                if path == "/api/spent":
                    reset = int(clock.real().timestamp()) + 120
                    return self.reply(403, b"{}", extra=[("X-RateLimit-Remaining", "0"), ("X-RateLimit-Reset", str(reset))])
                if path == "/api/forbidden":
                    return self.reply(403, json.dumps({"message": "Resource not accessible"}).encode(),
                                      extra=[("X-RateLimit-Remaining", "4999")])
                if path == "/api/many":
                    return self.reply(429, b"{}")
                if path == "/api/big":
                    return self.reply(200, b'{"x":"' + b"a" * 2_100_000 + b'"}')
                if path == "/api/big-streamed":
                    return self.reply(200, b'{"x":"' + b"a" * 2_100_000 + b'"}', length=False)
                if path == "/api/html":
                    return self.reply(200, b"<html></html>", ctype="text/html")
                if path == "/api/broken":
                    return self.reply(200, b"{not json")
                if path == "/api/empty":
                    return self.reply(204, b"")
                if path == "/api/slow":
                    fake.hold.wait(5)
                    return self.reply(200, b"{}")
                self.reply(404, b"{}")

            def do_POST(self):
                self.seen()
                if self.path.split("?")[0] == "/api/things/1/comments":
                    return self.reply(201, json.dumps({"id": 9}).encode())
                if self.path.split("?")[0] == "/api/echo-token":
                    got = self.headers.get("Authorization", "")
                    return self.reply(422, json.dumps({"message": f"Invalid: {got}"}).encode())
                self.reply(404, b"{}")

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        self.netloc = f"127.0.0.1:{self.port}"
        self.url = f"http://{self.netloc}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.hold.set()
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def fake():
    f = Fake()
    yield f
    f.close()


@pytest.fixture
def other():
    f = Fake()
    yield f
    f.close()


@pytest.fixture
def reach(fake, other, monkeypatch):
    """Both servers made reachable the one way a test can, and the two tokens in the environment."""
    monkeypatch.setenv("OUTSIDE_READ", READ)
    monkeypatch.setenv("OUTSIDE_WRITE", WRITE)
    fake.other = other
    with mcp_client._allow_for_tests(fake.netloc, other.netloc):
        yield fake


def svc(fake, write="OUTSIDE_WRITE", read="OUTSIDE_READ"):
    return outside.Service(f"{fake.url}/api", read_env=read, write_env=write)


# ------------------------------------------------------------------------------------------------ the credentials
def test_the_read_token_goes_on_a_get_and_the_write_token_on_a_post_each_alone(reach):
    s = svc(reach)
    status, headers, data = s.get("/ok", {"since": "2026-01-01", "page": 2})
    assert status == 200 and data == {"ok": True, "query": "since=2026-01-01&page=2"} and headers["etag"] == '"v1"'
    status, _, data = s.post("/things/1/comments", {"body": "hello"})
    assert status == 201 and data == {"id": 9}
    get, post = reach.hits
    assert get["method"] == "GET" and get["headers"]["Authorization"] == f"Bearer {READ}"
    assert post["method"] == "POST" and post["headers"]["Authorization"] == f"Bearer {WRITE}"
    assert json.loads(post["body"]) == {"body": "hello"} and post["headers"]["Content-Type"] == "application/json"
    assert READ not in str(post["headers"]) and WRITE not in str(get["headers"])


def test_a_post_with_no_write_variable_named_is_unset_and_sends_nothing(reach):
    s = svc(reach, write=None)
    with pytest.raises(outside.Unset, match="no environment variable is named for writing"):
        s.post("/things/1/comments", {"body": "x"})
    assert reach.hits == []  # and the read token was never offered in its place


def test_a_post_whose_write_variable_is_not_set_is_unset_and_sends_nothing(reach, monkeypatch):
    monkeypatch.delenv("OUTSIDE_WRITE")
    with pytest.raises(outside.Unset, match="OUTSIDE_WRITE.*is not set"):
        svc(reach).post("/things/1/comments", {"body": "x"})
    assert reach.hits == []


def test_a_read_variable_that_is_not_set_sends_nothing_not_even_unauthenticated(reach, monkeypatch):
    monkeypatch.delenv("OUTSIDE_READ")
    with pytest.raises(outside.Unset, match="OUTSIDE_READ.*is not set"):
        svc(reach).get("/ok")
    monkeypatch.setenv("OUTSIDE_READ", "   ")
    with pytest.raises(outside.Unset):
        svc(reach).get("/ok")
    assert reach.hits == []


def test_a_token_a_header_could_not_carry_is_unset_and_never_quoted(reach, monkeypatch):
    monkeypatch.setenv("OUTSIDE_READ", "bad token\r\nX-Evil: 1")
    with pytest.raises(outside.Unset) as e:
        svc(reach).get("/ok")
    assert "bad token" not in str(e.value) and "X-Evil" not in str(e.value) and reach.hits == []


def test_a_variable_name_that_is_not_one_is_refused_in_words(reach):
    with pytest.raises(outside.Unset, match="not the name of an environment variable"):
        outside.Service(f"{reach.url}/api", read_env="not a name!")


# ------------------------------------------------------------------------------------------------------ redirects
def test_a_redirect_is_never_followed_with_a_credential(reach):
    s = svc(reach)
    with pytest.raises(outside.Failed, match="redirect"):
        s.get("/redirect")
    with pytest.raises(outside.Failed, match="redirect"):
        s.get("/redirect-away")
    assert [h["path"] for h in reach.hits] == ["/api/redirect", "/api/redirect-away"]  # the target was never asked
    assert reach.other.hits == []


# ---------------------------------------------------------------------------------------------------- addresses
def test_a_local_address_is_blocked_without_the_hook_and_nothing_is_sent(fake, monkeypatch):
    monkeypatch.setenv("OUTSIDE_READ", READ)
    with pytest.raises(outside.Blocked):  # plain http, and a loopback address
        svc(fake).get("/ok")
    with pytest.raises(outside.Blocked):  # https on its port does not help: only 443 is dialled
        outside.Service(f"https://127.0.0.1:{fake.port}/api", read_env="OUTSIDE_READ").get("/ok")
    with pytest.raises(outside.Blocked, match="loopback"):  # and on 443 the address is the problem
        outside.Service("https://127.0.0.1/api", read_env="OUTSIDE_READ").get("/ok")
    with pytest.raises(outside.Blocked):
        outside.Service("https://169.254.169.254/latest", read_env="OUTSIDE_READ").get("/meta-data")
    assert fake.hits == []


def test_the_hook_is_not_something_configuration_reaches(fake, monkeypatch):
    monkeypatch.setenv("OUTSIDE_READ", READ)
    monkeypatch.setattr(internet, "_TEST_REACHABLE", frozenset())
    assert not hasattr(outside, "_allow_for_tests") and not hasattr(outside, "_TEST_REACHABLE")
    with pytest.raises(outside.Blocked):
        svc(fake).get("/ok")


@pytest.mark.parametrize("base", ["ftp://example.com/api", "https://user:pw@example.com/api", "https://example.com/api?x=1",
                                  "https://example.com/api#top", "", "example.com/api"])
def test_a_base_that_is_not_a_plain_address_is_refused(base):
    with pytest.raises(outside.Blocked):
        outside.Service(base, read_env="OUTSIDE_READ")


@pytest.mark.parametrize("path", ["http://elsewhere.example/api/ok", "//elsewhere.example/api/ok", "/../ok", "/a/../ok",
                                  "/a/%2e%2e/ok", "/a/%2E%2E/ok", "/a/b%2fc", "/ok?x=1", "/ok#top", "/a\\b", "", "/a b",
                                  "/ok\r\nX-Evil: 1"])
def test_a_path_that_could_leave_the_base_is_refused_and_nothing_is_sent(reach, path):
    with pytest.raises(outside.Blocked):
        svc(reach).get(path)
    with pytest.raises(outside.Blocked):
        svc(reach).post(path, {})
    assert reach.hits == []


def test_a_path_is_joined_under_the_base_with_or_without_its_slash(reach):
    s = svc(reach)
    s.get("ok")
    s.get("/ok")
    assert [h["path"] for h in reach.hits] == ["/api/ok", "/api/ok"]
    assert reach.hits[0]["headers"]["Host"] == reach.netloc


def test_a_service_given_as_a_host_alone_has_its_paths_from_the_root(reach):
    for base in (reach.url, reach.url + "/"):
        status, _, data = outside.Service(base, read_env="OUTSIDE_READ").get("api/ok")
        assert status == 200 and data["ok"] is True
    assert [h["path"] for h in reach.hits] == ["/api/ok", "/api/ok"]
    with pytest.raises(outside.Blocked):  # nothing but the host in its address lets a path climb out either
        outside.Service(reach.url, read_env="OUTSIDE_READ").get("/api/../ok")


# --------------------------------------------------------------------------------------------------- etag and 304
def test_an_etag_is_sent_and_a_304_comes_back_with_no_body(reach):
    s = svc(reach)
    status, headers, data = s.get("/ok")
    etag = headers["etag"]
    assert status == 200 and data["ok"] is True and "If-None-Match" not in reach.hits[0]["headers"]
    status, headers, data = s.get("/ok", etag=etag)
    assert (status, data) == (304, None) and reach.hits[1]["headers"]["If-None-Match"] == '"v1"'
    status, _, data = s.get("/ok", etag='"v0"')  # a stale one: the whole answer
    assert status == 200 and data["ok"] is True


def test_an_empty_answer_is_none(reach):
    assert svc(reach).get("/empty")[2] is None


# ---------------------------------------------------------------------------------------- what the service says no
def test_a_refusal_is_refused_with_its_status_and_the_services_words(reach):
    with pytest.raises(outside.Refused) as e:
        svc(reach).get("/missing")
    assert e.value.status == 404 and e.value.message == "Not Found" and "404" in str(e.value)
    with pytest.raises(outside.Refused) as e:
        svc(reach).get("/forbidden")  # a 403 that says nothing about waiting is a refusal
    assert e.value.status == 403
    with pytest.raises(outside.Refused) as e:
        svc(reach).get("/nowhere-at-all")
    assert e.value.status == 404


def test_the_rate_limit_headers_say_when_to_try_again(reach):
    now = clock.real()
    with pytest.raises(outside.RateLimited) as e:
        svc(reach).get("/wait")  # Retry-After: 30
    assert now + timedelta(seconds=20) < e.value.until < now + timedelta(seconds=45) and e.value.until.tzinfo
    with pytest.raises(outside.RateLimited) as e:
        svc(reach).get("/spent")  # X-RateLimit-Remaining: 0 and X-RateLimit-Reset
    assert now + timedelta(seconds=100) < e.value.until < now + timedelta(seconds=140)
    with pytest.raises(outside.RateLimited) as e:
        svc(reach).get("/many")  # a 429 with no hint: a minute
    assert now + timedelta(seconds=40) < e.value.until < now + timedelta(seconds=90)


# ---------------------------------------------------------------------------------------------------- the reply
def test_a_reply_over_2_mb_is_refused_whether_or_not_it_says_its_length(reach):
    for path in ("/big", "/big-streamed"):
        with pytest.raises(outside.Failed, match="2 MB"):
            svc(reach).get(path)


def test_a_reply_that_is_not_json_is_a_failure(reach):
    with pytest.raises(outside.Failed, match="did not answer in JSON"):
        svc(reach).get("/html")
    with pytest.raises(outside.Failed, match="not valid JSON"):
        svc(reach).get("/broken")


def test_one_deadline_covers_the_whole_call(reach, monkeypatch):
    monkeypatch.setattr(outside, "DEADLINE", 0.6)
    began = time.monotonic()
    with pytest.raises(outside.Failed, match="timed out"):
        svc(reach).get("/slow")
    assert time.monotonic() - began < 4


def test_a_refused_connection_is_a_failure(monkeypatch):
    monkeypatch.setenv("OUTSIDE_READ", READ)
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # nothing listens there now
    with mcp_client._allow_for_tests(f"127.0.0.1:{port}"):
        with pytest.raises(outside.Failed, match="could not connect"):
            outside.Service(f"http://127.0.0.1:{port}/api", read_env="OUTSIDE_READ").get("/ok")


# ------------------------------------------------------------------------------------- the pin on where a post goes
def test_a_post_pinned_to_an_address_goes_only_there(reach):
    s = svc(reach)
    only = r"/things/\d+/comments"
    status, _, _ = s.post("/things/1/comments", {"body": "yes"}, only=only)
    assert status == 201 and len(reach.hits) == 1
    for path in ("/things/1/comments/extra", "/things/x/comments", "/other", "/things/1/comments?x=1"):
        with pytest.raises(outside.Blocked):  # the whole path must match, not a part of it
            s.post(path, {"body": "no"}, only=only)
    assert len(reach.hits) == 1  # the fake saw only the one that matched
    s.post("things/1/comments", {"body": "again"}, only=only)  # with or without the leading slash
    assert len(reach.hits) == 2
    with pytest.raises(outside.Blocked, match="not a regular expression"):
        s.post("/things/1/comments", {}, only="(")
    assert len(reach.hits) == 2


def test_the_pin_is_checked_before_the_token_is_read(reach, monkeypatch):
    monkeypatch.delenv("OUTSIDE_WRITE")
    with pytest.raises(outside.Blocked):  # not Unset: the address is refused first
        svc(reach).post("/other", {}, only=r"/things/\d+/comments")
    assert reach.hits == []


# ------------------------------------------------------------------------------------------------ nothing secret
def test_nothing_secret_is_in_an_exception_even_when_the_service_says_it_back(reach):
    with pytest.raises(outside.Refused) as e:
        svc(reach).get("/echo-token")
    for text in (str(e.value), e.value.message, repr(e.value)):
        assert READ not in text and "***" in e.value.message
    with pytest.raises(outside.Refused) as e:
        svc(reach).post("/echo-token", {"x": 1})
    assert WRITE not in str(e.value) and READ not in str(e.value)


# ------------------------------------------------------------------------------------------------- Hub.outside
def _calls(hub):
    return [e for e in hub.db.events.find({"action": "outside.called"}, sort="seq")]


def _client(hub, reach, **more):
    return hub.outside("fake", base=f"{reach.url}/api", read_env="OUTSIDE_READ", write_env="OUTSIDE_WRITE", **more)


def test_a_post_is_always_on_the_track_and_never_with_a_token_or_a_body(hub, reach):
    cli = _client(hub, reach, actor={"id": "workflow:w@v1", "kind": "automation", "name": "W"})
    cli.post("/things/1/comments", {"body": "SECRET-BODY-TEXT"})
    with pytest.raises(outside.Refused):
        cli.post("/echo-token", {"body": "SECRET-BODY-TEXT"})
    good, bad = _calls(hub)
    assert good["actor"] == "workflow:w@v1" and good["subject"] == "outside:fake"
    assert good["data"] == {"service": "fake", "method": "POST", "path": "/things/1/comments", "status": 201,
                            "actor": "workflow:w@v1"}
    assert bad["data"]["status"] == 422 and bad["data"]["error"] == "Refused"
    dump = json.dumps(list(hub.db.events.find({})), default=str)
    assert READ not in dump and WRITE not in dump and "SECRET-BODY-TEXT" not in dump


def test_a_post_that_could_not_be_sent_is_on_the_track_too(hub, reach, monkeypatch):
    monkeypatch.delenv("OUTSIDE_WRITE")
    with pytest.raises(outside.Unset):
        _client(hub, reach).post("/things/1/comments", {"body": "x"})
    [one] = _calls(hub)
    assert one["data"]["method"] == "POST" and one["data"]["error"] == "Unset" and one["data"]["status"] is None
    assert one["data"]["actor"] == "hub"  # the hub's own automation when no one is named


def test_a_get_is_on_the_track_unless_nothing_changed(hub, reach):
    cli = _client(hub, reach)
    _, headers, _ = cli.get("/ok", {"since": "2026-01-01"})
    [first] = _calls(hub)
    assert first["data"]["method"] == "GET" and first["data"]["status"] == 200
    assert first["data"]["path"] == "/ok" and "since" not in json.dumps(first["data"])  # the path, without its query
    assert cli.get("/ok", etag=headers["etag"])[0] == 304
    assert len(_calls(hub)) == 1  # an unchanged poll leaves nothing
    with pytest.raises(outside.Refused):
        cli.get("/missing")
    with pytest.raises(outside.RateLimited):
        cli.get("/wait")
    got = _calls(hub)
    assert [(c["data"]["status"], c["data"].get("error")) for c in got[1:]] == [(404, "Refused"), (None, "RateLimited")]


def test_the_outside_client_in_a_transaction_that_is_undone_still_leaves_its_event(hub, reach):
    cli = _client(hub, reach)
    with pytest.raises(RuntimeError):
        with hub.db:
            cli.post("/things/1/comments", {"body": "x"})  # the service was reached; the work around it fails
            raise RuntimeError("undone")
    assert len(_calls(hub)) == 1


def test_a_web_agent_of_a_pack_does_not_reach_the_outside(reach, monkeypatch):
    team = station.org(monkeypatch)
    scout = team.member(station.AGENT)
    assert team.is_web_agent(scout)  # the pack lists it
    with pytest.raises(Denied, match="only answers"):
        _client(team, reach, actor=scout)
    assert reach.hits == [] and _calls(team) == []
    assert _client(team, reach, actor=team.member("priya"))  # a person is not refused


# ------------------------------------------------------------------------------------------------------ the pins
def _names_used(path: Path) -> set[str]:
    """Where a file imports the outside client or calls ``.outside(...)`` (by syntax: its words in prose do not
    count, nor does a field of the same name, as a pack's ``OUTSIDE`` table read as ``pack.outside``)."""
    return _outside_uses(path.read_text())


def _outside_uses(source: str) -> set[str]:
    found = set()
    for n in ast.walk(ast.parse(source)):
        if isinstance(n, ast.ImportFrom) and ((n.module or "").split(".")[-1] == "outside"
                                              or any(a.name == "outside" for a in n.names)):
            found.add(f"import line {n.lineno}")
        elif isinstance(n, ast.Import) and any(a.name.split(".")[-1] == "outside" for a in n.names):
            found.add(f"import line {n.lineno}")
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "outside":
            found.add(f"call line {n.lineno}")
    return found


def test_the_walker_flags_a_call_an_import_and_not_a_field_of_the_same_name():
    """So the pin above cannot go vacuous: it sees ``x.outside(...)`` and the imports, and ignores ``pack.outside``."""
    assert _outside_uses("def f(hub):\n    return hub.outside()\n") == {"call line 2"}
    assert _outside_uses("x = self.hub.outside(1, a=2)\n") == {"call line 1"}
    assert _outside_uses("from .outside import Outside\n") == {"import line 1"}
    assert _outside_uses("from . import outside\n") == {"import line 1"}
    assert _outside_uses("import nova.outside\n") == {"import line 1"}
    assert _outside_uses("pack.outside = dict(getattr(mod, 'OUTSIDE', {}))\nx = {'a': pack.outside}\n") == set()


@pytest.mark.parametrize("name", ["web_access.py", "mcp.py", "sources.py", "mentions.py"])
def test_no_web_agent_path_reaches_the_outside_client(name):
    assert _names_used(ROOT / name) == set(), f"nova/{name} reaches the credentialed outside client"


# the two others that name the module, and all they use of it: neither can reach a service that has a key
BESIDES = {"asks.py": {"Service", "Blocked", "Failed", "RateLimited", "Refused"},   # an action's form, at the address its approval says
           "internet.py": {"_wait_until"}}   # one reading of what a service says about waiting


def test_only_the_hub_hands_out_the_client_and_nothing_else_in_the_core_calls_it():
    users = {p.name: _names_used(p) for p in ROOT.rglob("*.py") if p.name not in ("outside.py", "hub.py", *BESIDES)}
    assert {k: v for k, v in users.items() if v} == {}, "the outside client is reached only through Hub.outside"


def test_what_else_names_the_client_makes_public_services_alone():
    for name, may in BESIDES.items():
        tree = ast.parse((ROOT / name).read_text())
        assert not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "outside" for n in ast.walk(tree)), name
        used = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "outside" for a in n.names}
        used |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "outside"}
        assert used == may, name
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "Service":
                said = {k.arg: ast.unparse(k.value) for k in n.keywords}
                assert said.get("public") == "True" and set(said) == {"public", "forms"}, name


def test_the_client_is_pure_it_imports_no_hub():
    tree = ast.parse((ROOT / "outside.py").read_text())
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            mods.add("." * n.level + (n.module or "") + "|" + ",".join(a.name for a in n.names))
        elif isinstance(n, ast.Import):
            mods.update(a.name for a in n.names)
    assert not [m for m in mods if "hub" in m or "engine" in m or "track" in m], mods
    assert ".|internet" in mods


# ------------------------------------------------------------------------------------------- a public service
def test_a_public_get_sends_no_authorization_header_and_reads_no_variable(reach, monkeypatch):
    monkeypatch.delenv("OUTSIDE_READ")
    s = outside.Service(f"{reach.url}/api", public=True)
    status, headers, data = s.get("/ok", {"since": "2026-01-01"}, etag=None)
    assert status == 200 and data["ok"] is True
    [hit] = reach.hits
    assert not any(k.lower() == "authorization" for k in hit["headers"])
    assert s.get("/ok", etag=headers["etag"])[0] == 304  # the etag still works
    with pytest.raises(outside.Refused):
        s.get("/missing")


def test_a_public_post_is_blocked_and_sends_nothing(reach):
    s = outside.Service(f"{reach.url}/api", public=True)
    with pytest.raises(outside.Blocked, match="read only"):
        s.post("/things/1/comments", {"body": "x"})
    assert reach.hits == []


def test_a_public_service_that_names_a_variable_is_refused(reach):
    for more in ({"read_env": "OUTSIDE_READ"}, {"write_env": "OUTSIDE_WRITE"}):
        with pytest.raises(outside.Blocked, match="no key"):
            outside.Service(f"{reach.url}/api", public=True, **more)


def test_a_public_service_keeps_the_other_rules(reach):
    s = outside.Service(f"{reach.url}/api", public=True)
    for bad in ("/../ok", "http://example.com/x", "//example.com/x"):
        with pytest.raises(outside.Blocked):
            s.get(bad)
    with pytest.raises(outside.Failed, match="redirect"):
        s.get("/redirect")
    with pytest.raises(outside.Blocked, match="https"):
        outside.Service("http://203.0.113.9/api", public=True).get("/ok")
    assert [h["path"] for h in reach.hits] == ["/api/redirect"]


def test_hub_outside_public_is_keyless_and_on_the_track(hub, reach):
    cli = hub.outside("open", base=f"{reach.url}/api", public=True)
    assert cli.get("/ok")[0] == 200
    [hit] = reach.hits
    assert not any(k.lower() == "authorization" for k in hit["headers"])
    [one] = _calls(hub)
    assert one["data"] == {"service": "open", "method": "GET", "path": "/ok", "status": 200, "actor": "hub"}
    with pytest.raises(outside.Blocked):
        cli.post("/things/1/comments", {"body": "x"})
    assert len(reach.hits) == 1 and _calls(hub)[-1]["data"]["error"] == "Blocked"
    with pytest.raises(outside.Blocked):
        hub.outside("open", base=f"{reach.url}/api", read_env="OUTSIDE_READ", public=True)
