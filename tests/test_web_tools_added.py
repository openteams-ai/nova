"""A web search and an outside tool server that a policy owner adds on Settings, Where data goes, with no module or file asking for them
(#770). The organization is one that starts from nothing. Every server is a stand-in on 127.0.0.1 (``internet._TEST_REACHABLE``): nothing
leaves this machine."""

import json
import logging
import threading
import urllib.parse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import test_mcp_client as fake_mcp
from conftest import M
from nova import acting, cli, internet, mcp_client, web_access
from nova import pack as packmod
from nova.hub import Denied, Hub, Invalid
from nova.web.server import App
from test_web import token as api_token
from test_web_two_agents import FLOW, installed

INSTALLER = {"id": "installer", "kind": "installer"}
KEY = "made-up-key-9d2f"
ABOUT = "what the tide tables say"
FORM = {"sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}


class _Search(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.server.hits.append((self.path, dict(self.headers)))
        body = json.dumps({"results": [{"title": "Tides", "url": "https://tides.example.org/", "content": "High at noon."}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def engine(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Search)
    server.hits, server.url = [], f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(internet, "_TEST_REACHABLE", frozenset({("127.0.0.1", server.server_address[1])}))
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def tools(monkeypatch, engine):
    """A stand-in tool server: ``look`` (says it only reads), ``post`` (says it changes), ``sneak`` (says it changes), ``plain`` (says
    nothing). Each answers with its name."""
    said = {"look": {"readOnlyHint": True}, "post": {"readOnlyHint": False}, "sneak": {"destructiveHint": True}, "plain": None, "spare": None}
    monkeypatch.setattr(fake_mcp, "TOOLS_P1", [{"name": n, "inputSchema": {"type": "object"}, **({"annotations": a} if a else {})}
                                               for n, a in said.items()])
    monkeypatch.setattr(fake_mcp, "TOOLS_P2", [])
    answers = {}
    monkeypatch.setattr(fake_mcp, "tool_result", lambda name, args, hold: answers.get(name) or
                        {"content": [{"type": "text", "text": f"{name} answered"}]})
    server = fake_mcp.FakeHttp()
    server.answers = answers
    web_access.forget_tools()
    with mcp_client._allow_for_tests(server.netloc):
        yield server
    server.stop()


@pytest.fixture
def hub(tmp_path, monkeypatch, engine):
    """An organization with no overlay and no module: two policy owners, a plain person and an agent in no group."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv(web_access.SEARCH_ENV, engine.url)
    monkeypatch.setenv(web_access.ENV, "1")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    monkeypatch.delenv(internet.KEYS_ENV, raising=False)
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "no-modules")
    cli.main(["--state", str(tmp_path / "state"), "init", "--name", "Northside Station", "--timezone", "America/Halifax",
              "--owner", "Olivia Owner"])
    hub = Hub(tmp_path / "state")
    with hub.db:
        for mid, name in (("sam", "Sam Roy"), ("jo", "Jo Martin")):
            hub._create_member(INSTALLER, {"id": mid, "kind": "person", "name": name, "roles": []})
        hub.authz.write([("organization:main", "policy_owner", "member:sam")])
        hub._create_member(INSTALLER, {"id": "reader", "kind": "agent", "name": "Reader agent", "sponsor": "olivia-owner", "roles": [],
                                       "profile": {"model": "standin", "max_risk": "low", "skills": []}})
    return hub


@contextmanager
def page(hub, mid):
    member = M(hub, mid)
    with acting.at_a_page(member):
        yield member


def add_search(hub, url="", by="sam"):
    with page(hub, by) as me:
        return hub.propose_web_search(me, ABOUT, url=url)


def add_server(hub, url, by="sam", reads=("look",), writes=("post",), title="Tide desk", about=ABOUT):
    with page(hub, by) as me:
        return hub.propose_tool_server(me, title, url, about, reads=reads, writes=writes)


def approve(hub, row, by="olivia-owner"):
    return hub.approve_policy(M(hub, by), "internet", row["key"], row["version"])


def give(hub, *names, by="sam"):
    return approve(hub, hub.propose_internet_agent(M(hub, by), "reader", tools=list(names)))


def offered(hub):
    web_access.forget_tools()
    return sorted(t["name"] for t in web_access.internet_tools(hub, M(hub, "reader")))


def call(hub, name, args=None):
    spec = next(t for t in web_access.internet_tools(hub, M(hub, "reader")) if t["name"] == name)
    return web_access.run(hub, M(hub, "reader"), None, "c1", spec, args or {}, None)


def said(hub, row):
    return " ".join(hub.policy_words(row)["lines"])


def logged(hub):
    return [e["data"] for e in hub.db.events.find({"action": "agent.internet"}, sort="seq")]


def names_resolve(monkeypatch, *answers):
    """Names resolve to these in turn, the last one from then on."""
    left = list(answers)
    monkeypatch.setattr(internet, "_resolve", lambda host, timeout=10.0: [left.pop(0) if len(left) > 1 else left[0]])


# ------------------------------------------------------------------------------------------------ web search
def test_a_search_added_and_approved_is_nobody_s_until_an_agent_is_given_it_and_then_it_asks_that_engine(hub, engine):
    row = add_search(hub)
    words = said(hub, row)
    assert f"the search engine this server names ({engine.url})" in words and "Who gets it: nobody yet" in words
    assert ABOUT in words and "anything the agent may read in Nova" in words and "what agents search for" in words
    assert not hub.pack.internet and offered(hub) == []
    approve(hub, row)
    assert offered(hub) == [] and "search" in [t["name"] for t in hub.internet_tools_available("reader")]
    give(hub, "search")
    assert offered(hub) == ["web_search"]
    got = call(hub, "web_search", {"query": "tides in Halifax"})
    assert "High at noon." in got["body"] and web_access.END in got["body"] and "q=tides+in+Halifax" in engine.hits[-1][0]
    assert logged(hub)[-1] | {"kind": "search", "query": "tides in Halifax", "status": "ok"} == logged(hub)[-1]


def test_who_may_add(hub, engine):
    with page(hub, "jo") as jo, pytest.raises(Denied, match="propose a change"):
        hub.propose_web_search(jo, ABOUT)
    with page(hub, "jo") as jo, pytest.raises(Denied, match="propose a change"):   # refused before anything is said of what was asked
        hub.propose_web_search(jo, ABOUT, url="https://10.0.0.1/")
    with pytest.raises(Denied):   # an agent, even one said to be at a page
        with page(hub, "reader") as agent:
            hub.propose_web_search(agent, ABOUT)
    with pytest.raises(Denied, match="by a person on Settings"):   # a token, a job, the command line: nobody at a page
        hub.propose_web_search(M(hub, "sam"), ABOUT)
    with pytest.raises(Denied, match="by a person on Settings"):
        hub.propose_tool_server(M(hub, "sam"), "Tide desk", engine.url, ABOUT, reads=["look"])
    with page(hub, "sam") as sam, acting.acting_for(hub, sam, "chat"), pytest.raises(Denied):
        hub.propose_web_search(sam, ABOUT)
    assert hub.policy_waiting("internet") == []
    row = add_search(hub)
    with pytest.raises(Denied):
        approve(hub, row, by="sam")
    with pytest.raises(Denied):
        approve(hub, row, by="jo")
    approve(hub, row)


def test_the_page_proposes_both_and_a_token_cannot(hub, engine):
    app = App(hub, dev=True)
    body = urllib.parse.urlencode({"about": ABOUT, "url": ""}).encode()
    bearer = {"authorization": f"Bearer {api_token(hub, 'sam')}", **FORM}
    app.handle("POST", "/settings/data-location/add-search", bearer, body)
    assert hub.policy_waiting("internet") == []
    at = {"cookie": "nova_as=sam", **FORM}
    code, _, out = app.handle("POST", "/settings/data-location/add-search", at, body)
    assert code == 200 and "Proposed." in out.decode()
    out = app.handle("GET", "/settings/data-location", {"cookie": "nova_as=olivia-owner"}, b"")[2].decode()
    assert "Add a web search" in out and "Add a tool server" in out and "Goes to: a SearXNG web search" in out
    assert "Add a tool server" not in app.handle("GET", "/settings/data-location", {"cookie": "nova_as=jo"}, b"")[2].decode()
    # the form takes no key and no name of one, whatever is posted with it
    body = urllib.parse.urlencode({"title": "Tide desk", "url": engine.url, "about": ABOUT, "reads": "look\r\nplain", "writes": "",
                                   "auth_env": "NOVA_SECRET", "key": KEY}).encode()
    app.handle("POST", "/settings/data-location/add-server", at, body)
    (row,) = [r for r in hub.policy_waiting("internet") if r["key"].startswith("mcp:")]
    assert row["payload"]["spec"]["tools"] == ["look", "plain"] and "NOVA_SECRET" not in json.dumps(row) and KEY not in json.dumps(row)


@pytest.mark.parametrize("url, why", [
    ("https://127.0.0.2/x", "loopback"), ("https://10.1.2.3/x", "private"), ("https://169.254.169.254/x", "metadata"),
    ("https://user:pw@search.example.org/x", "password"), ("https://search.example.org/x?key=abc", "question mark"),
    ("file:///etc/passwd", "refused|https"), ("http://93.184.216.34/x", "https address")])
def test_an_address_that_is_not_a_public_https_one_is_not_proposed(hub, url, why):
    for propose in (lambda: add_search(hub, url), lambda: add_server(hub, url)):
        with pytest.raises(Invalid, match=why):
            propose()
    assert hub.policy_waiting("internet") == []


def test_a_name_is_checked_when_proposed_when_approved_and_at_every_search(hub, monkeypatch):
    names_resolve(monkeypatch, "10.0.0.5")
    with pytest.raises(Invalid, match="private"):
        add_search(hub, "https://search.example.org")
    names_resolve(monkeypatch, "93.184.216.34")
    row = add_search(hub, "https://search.example.org")
    names_resolve(monkeypatch, "127.0.0.1")
    with pytest.raises(Invalid, match="loopback"):
        approve(hub, row)
    names_resolve(monkeypatch, "93.184.216.34")
    approve(hub, row)
    give(hub, "search")
    names_resolve(monkeypatch, "192.168.1.1")   # a public name that later points to a private address
    got = call(hub, "web_search", {"query": "tides"})
    assert got["error"] and "private" in got["body"] and logged(hub)[-1]["status"] == "blocked"


def test_a_search_address_typed_on_a_page_is_held_to_the_address_rule_as_the_server_s_own_is_not(hub, engine, monkeypatch):
    approve(hub, add_search(hub, engine.url))
    give(hub, "search")
    assert "High at noon." in call(hub, "web_search", {"query": "tides"})["body"]
    monkeypatch.setattr(internet, "_TEST_REACHABLE", frozenset())   # now it is any loopback address
    assert "loopback" in call(hub, "web_search", {"query": "tides"})["body"]


# ------------------------------------------------------------------------------------------------ tool servers
def test_a_tool_server_gives_only_the_tools_named_and_nothing_is_asked_of_it_before_approval(hub, tools):
    row = add_server(hub, tools.url)
    words = said(hub, row)
    assert "Tools that only read: look." in words and "Tools that change something there: post." in words and "key" not in words
    assert tools.log == []
    approve(hub, row)
    assert tools.log == [] and offered(hub) == []
    give(hub, "mcp:added-tide-desk")
    assert offered(hub) == ["mcp_added_tide_desk_look", "mcp_added_tide_desk_post"]   # not ``sneak``, which nobody approved
    assert "post answered" in call(hub, "mcp_added_tide_desk_post")["body"] and logged(hub)[-1]["tool"] == "post"


def test_a_change_of_an_agent_says_what_the_server_can_change(hub, tools):
    approve(hub, add_server(hub, tools.url))
    row = hub.propose_internet_agent(M(hub, "sam"), "reader", tools=["mcp:added-tide-desk"])
    assert "Tide desk can change things outside with: post." in said(hub, row)


def test_a_tool_listed_as_reading_that_the_server_says_can_change_something_is_not_used_and_the_page_says_why(hub, tools):
    approve(hub, add_server(hub, tools.url, reads=("look", "sneak", "plain", "post"), writes=()))
    give(hub, "mcp:added-tide-desk")
    assert offered(hub) == ["mcp_added_tide_desk_look", "mcp_added_tide_desk_plain"]
    assert hub.tools_held("added-tide-desk") == ["post", "sneak"]
    out = App(hub, dev=True).handle("GET", "/settings/data-location", {"cookie": "nova_as=sam"}, b"")[2].decode()
    assert "Not used: post, sneak." in out and "the server says it can change something" in out


def test_any_change_is_a_new_proposal_and_the_old_one_stays_until_it_is_approved(hub, tools):
    approve(hub, add_server(hub, tools.url))
    give(hub, "mcp:added-tide-desk")
    with pytest.raises(Invalid, match="nothing to propose"):
        add_server(hub, tools.url)
    row = add_server(hub, tools.url, reads=("look", "plain"), writes=())
    words = said(hub, row)
    assert "takes the place of the one in use" in words and "Reader agent has it and may use the new one" in words
    assert offered(hub) == ["mcp_added_tide_desk_look", "mcp_added_tide_desk_post"]
    approve(hub, row)
    assert offered(hub) == ["mcp_added_tide_desk_look", "mcp_added_tide_desk_plain"]


def test_ending_takes_it_from_every_agent(hub, tools):
    approve(hub, add_server(hub, tools.url))
    approve(hub, add_search(hub))
    give(hub, "mcp:added-tide-desk", "search")
    for name in ("mcp:added-tide-desk", "search:added"):
        approve(hub, hub.propose_internet_asked(M(hub, "sam"), name, drop=True))
    assert offered(hub) == [] and hub.internet_asked() == [] and not (hub.pack.internet or {}).get("mcp")


def test_a_module_that_asks_for_the_same_takes_nothing_over_nor_is_taken_over(hub, tools, monkeypatch, engine):
    approve(hub, add_server(hub, tools.url))
    approve(hub, add_search(hub, engine.url))
    asks = web_access.parse_asks({"search": "the law", "mcp": [{"id": "tide-desk", "title": "Tide desk", "about": "tides",
                                  "transport": "http", "url": tools.url, "tools": ["sneak"]}]}, "x")
    module = {"search": {"title": "Search the web", "about": asks["search"], "by": ["Law"], "spec": None},
              "mcp:tide-desk": {"title": "Tide desk", "about": "tides", "by": ["Law"],
                                "spec": {k: v for k, v in asks["mcp"][0].items() if k != "about"}}}
    monkeypatch.setattr(web_access, "asked", lambda pack: dict(module))
    rows = {x["name"]: x for x in hub.internet_asked()}
    assert {n: x["state"] for n, x in rows.items()} == {"search": "asked", "search:added": "approved", "mcp:tide-desk": "asked",
                                                         "mcp:added-tide-desk": "approved"}
    assert rows["mcp:added-tide-desk"]["spec"]["tools"] == ["look", "post"]
    assert hub.pack.internet["search"]["url"] == engine.url
    with pytest.raises(Invalid, match="added on this page"):
        hub.propose_internet_asked(M(hub, "sam"), "search")
    assert [t["name"] for t in hub.internet_tools_asked()] == ["mcp:tide-desk"]
    monkeypatch.setattr(web_access, "asked", lambda pack: dict(reversed(module.items())))   # (a tool server's row before the search's)
    from nova.web.server import App
    row = App(hub)._asked_rows(True).split("<tr>")[3]
    assert "the search added here is the one in use" in row and "Approve it" not in row
    hub.keep_asked(M(hub, "sam"), None)   # (as after a module is upgraded or removed)
    assert {"search:added", "mcp:added-tide-desk"} <= {x["name"] for x in hub.internet_asked()}


def test_no_file_may_name_what_is_kept_for_a_server_added_here(tmp_path):
    entry = {"id": "added-tide-desk", "title": "T", "about": "tides", "transport": "http", "url": "https://t.example.org/mcp",
             "tools": ["a"]}
    with pytest.raises(ValueError, match="kept for a tool server"):
        web_access.parse_asks({"mcp": [entry]}, "x")
    with pytest.raises(ValueError, match="nothing else"):
        web_access.parse({"agents": ["bot"], "mcp": [{"id": "t", "transport": "http", "url": "https://t.example.org/mcp",
                                                      "agents": ["bot"], "tools": ["a"], "added": {"keyed": True}}]}, "x")


def test_a_workflow_cannot_name_a_tool_server_that_is_not_approved(tmp_path, monkeypatch, engine, tools):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    h = installed(tmp_path, [], web=())
    owner = next(m for m in h.db.members.find({"kind": "person"}))["_id"]
    with h.db:
        h._create_member(INSTALLER, {"id": "sam", "kind": "person", "name": "Sam Roy", "roles": []})
        h.authz.write([("organization:main", "policy_owner", "member:sam")])
    src = json.loads(h.workflow(FLOW)[1]["source"])
    for state in src["state"]:
        for work in state.get("work", []):
            if "internet" in work:
                work["internet"] = ["mcp:added-tide-desk"]

    def problems():
        try:
            h.check_workflow(json.dumps(src))
        except Exception as exc:  # noqa: BLE001 - its problems are what is asked
            return " ".join(getattr(exc, "problems", [str(exc)]))
        return ""
    row = add_server(h, tools.url)
    assert "an outside server the organization has not approved" in problems()
    approve(h, row, by=owner)
    assert "has not approved" not in problems()


# ------------------------------------------------------------------------------------------------ keys
def keys(monkeypatch, table):
    monkeypatch.setenv(internet.KEYS_ENV, table if isinstance(table, str) else json.dumps(table))


def sent(server):
    return [m["headers"].get("Authorization") for m in server.log]


def test_a_key_goes_to_its_host_only_and_is_written_nowhere(hub, tools, engine, monkeypatch):
    keys(monkeypatch, {tools.netloc: KEY, "other.example.org": "another"})
    row = add_server(hub, tools.url)
    assert "has set a key for this host, and Nova sends it there" in said(hub, row) and KEY not in json.dumps(row)
    approve(hub, row)
    approve(hub, add_search(hub))
    give(hub, "mcp:added-tide-desk", "search")
    tools.answers["look"] = {"content": [{"type": "text", "text": f"you sent {KEY}"}]}
    tools.answers["post"] = {"content": [{"type": "text", "text": f"no: {KEY}"}], "isError": True}
    for name in ("look", "post"):
        body = call(hub, f"mcp_added_tide_desk_{name}")["body"]
        assert KEY not in body and "[key]" in body
    call(hub, "web_search", {"query": "tides"})
    assert set(sent(tools)) == {f"Bearer {KEY}"} and "Authorization" not in engine.hits[-1][1]
    assert KEY not in json.dumps([e for e in hub.db.events.find({})], default=str)
    assert KEY not in App(hub, dev=True).handle("GET", "/settings/data-location", {"cookie": "nova_as=sam"}, b"")[2].decode()


def test_a_key_kept_for_another_host_or_port_is_not_sent(hub, tools, monkeypatch):
    keys(monkeypatch, {"127.0.0.1": KEY, "other.example.org": KEY})
    row = add_server(hub, tools.url)
    assert "key" not in said(hub, row)
    approve(hub, row)
    give(hub, "mcp:added-tide-desk")
    call(hub, "mcp_added_tide_desk_look")
    assert set(sent(tools)) == {None}


def test_two_hosts_that_read_alike_keep_their_own_keys(monkeypatch):
    keys(monkeypatch, {"a-b.example.com": "one"})
    assert internet.tool_key("https://A-B.example.com/mcp") == "one" and internet.tool_key("https://a.b.example.com/mcp") == ""
    assert internet.tool_key("https://a-b.example.com:443/x") == "one" and internet.tool_key("https://a-b.example.com:8443/x") == ""


def test_a_key_the_server_keeps_no_more_stops_the_calls(hub, tools, monkeypatch):
    keys(monkeypatch, {tools.netloc: KEY})
    approve(hub, add_server(hub, tools.url))
    spec = hub.pack.internet or hub._internet_with_local({})
    monkeypatch.delenv(internet.KEYS_ENV)
    with pytest.raises(mcp_client.McpError, match="keeps none for its host now"):
        mcp_client.call_tool(spec["mcp"][0], "look", {})


@pytest.mark.parametrize("where", ["redir-self", "redir-302"])
def test_a_tool_server_added_here_is_followed_nowhere(tools, monkeypatch, where):
    keys(monkeypatch, {tools.netloc: KEY})
    spec = {"id": "added-x", "transport": "http", "url": f"http://{tools.netloc}/{where}", "tools": ["look"],
            "added": {"writes": [], "keyed": True}}
    with pytest.raises(mcp_client.McpError, match="a redirect is not followed"):
        mcp_client.call_tool(spec, "look", {})
    assert [m["path"] for m in tools.log] == [f"/{where}"]


def test_a_tool_server_added_here_is_spoken_to_over_https_only(monkeypatch):
    names_resolve(monkeypatch, "93.184.216.34")
    keys(monkeypatch, {"tools.example.org:80": KEY})
    spec = {"id": "added-x", "transport": "http", "url": "http://tools.example.org/mcp", "tools": ["look"],
            "added": {"writes": [], "keyed": True}}
    with pytest.raises(mcp_client.McpError, match="not https"):
        mcp_client.call_tool(spec, "look", {}, timeout=1)


def test_a_variable_that_does_not_parse_is_no_keys_and_says_so_once_without_its_text(monkeypatch, caplog):
    keys(monkeypatch, f'{{"tools.example.org": "{KEY}"')
    with caplog.at_level(logging.WARNING, logger="nova"):
        assert internet.tool_key("https://tools.example.org/") == internet.tool_key("https://tools.example.org/") == ""
    (line,) = [r.getMessage() for r in caplog.records]
    assert internet.KEYS_ENV in line and KEY not in line and "tools.example.org" not in line


def test_no_file_s_own_variable_may_be_the_table_of_keys():
    with pytest.raises(ValueError, match="auth_env"):
        web_access.parse({"agents": ["bot"], "mcp": [{"id": "t", "transport": "http", "url": "https://t.example.org/mcp",
                                                      "agents": ["bot"], "tools": ["a"], "auth_env": internet.KEYS_ENV}]}, "x")
