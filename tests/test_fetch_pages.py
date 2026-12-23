"""A long page is read in parts: ``web_fetch`` takes a ``start`` (a character offset into the page's text), each part
ends saying where the next one starts while more remains, and the page is fetched once for the
step visit (a workflow), held in memory only. The address rules are the fetch's own, so a ``start`` gets nothing past
them. The page here is served on 127.0.0.1, reached the one way a test can (``internet._TEST_REACHABLE``)."""

import re
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from conftest import M
from nova import internet, mcp, web_access
from nova.engine import Engine
from test_internet_isolation import WEB as RESEARCHER, internet_on, team  # noqa: F401 - fixtures
from test_web_work import BOT, Items

PAGE = "\n".join(f"Line {n:04d} of the long plan, which says what each stage does." for n in range(320))
MORE = re.compile(r"\n\[characters (\d+)-(\d+) of (\d+); more remains: fetch again with start=(\d+)\]$")


def call_tool(h, mid, name, args, *, cid="t1", person="ethan", pages=None, room=None):
    """One internet tool call as the agent's tool list names it, run by ``web_access.run`` (the track has it as the
    agent's); ``pages`` is the step visit's held pages. The tool must be one the agent is given; its arguments are
    checked against its schema first."""
    agent = M(h, mid)
    (spec,) = [t for t in web_access.internet_tools(h, agent) if t["name"] == name]
    problems = mcp.check_args(spec["schema"], args)   # as ``Engine.internet`` checks them
    if problems:
        return {"body": "the arguments have problems: " + "; ".join(problems), "error": True}
    return web_access.run(h, agent, M(h, person), cid, spec, args, 1, room=room, pages=pages)


@pytest.fixture
def site(monkeypatch):
    """A plain text page at ``/long`` (``site.hits``: the requests it was sent), reachable for this test only."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            server.hits.append(self.path)
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.hits = []
    server.url = f"http://127.0.0.1:{server.server_address[1]}/long"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(internet, "_TEST_REACHABLE", frozenset({("127.0.0.1", server.server_address[1])}))
    monkeypatch.setitem(sys.modules, "nova.internet", internet)
    yield server
    server.shutdown()
    server.server_close()


def text_of(body: str) -> tuple[str, re.Match | None]:
    """A part's own text (inside the frame, after its heading line, before its last line) and its more-remains line."""
    inner = body.split("\n", 1)[1].rsplit("\n[END OF UNTRUSTED WEB CONTENT]", 1)[0]
    more = MORE.search(inner)
    inner = inner[:more.start()] if more else re.sub(r"\n\[characters \d+-\d+ of \d+; the end of the page\]$", "",
                                                       inner)
    return inner.split("\n", 1)[1], more


def test_a_long_page_is_read_in_order_in_parts_from_one_fetch(team, internet_on, site):
    h = team
    (tool,) = [t for t in web_access.internet_tools(h, h.member(RESEARCHER)) if t["name"] == "web_fetch"]
    assert tool["schema"]["properties"]["start"] == {"type": "integer", "minimum": 0}
    assert "fetch the same address again" in tool["description"]
    pages = {}   # the pages read so far in the visit, as the engine holds them for a step
    parts, start, said = [], None, []
    while True:
        args = {"url": site.url} | ({"start": start} if start is not None else {})
        got = call_tool(h, RESEARCHER, "web_fetch", args, pages=pages)
        assert not got.get("error") and len(got["body"]) <= web_access.LIMIT
        part, more = text_of(got["body"])
        parts.append(part)
        said.append(bool(more))
        if not more:
            assert start and f"of {len(PAGE)}; the end of the page]" in got["body"]
            break
        assert int(more[3]) == len(PAGE) and int(more[1]) == (start or 0)
        start = int(more[4])
    assert "".join(parts) == PAGE and said == [True, True, False]   # all of it, in order, and then no more-remains line
    assert site.hits == ["/long"]                                    # one fetch for three parts
    events = [e["data"] for e in h.db.events.find({"actor": RESEARCHER}, sort="seq") if e["action"] == "agent.internet"]
    assert [(d["status"], d.get("start")) for d in events] == [("ok", None), ("ok", len(parts[0])),
                                                               ("ok", len(parts[0]) + len(parts[1]))]
    assert "Line 0001" not in str(events)                            # the page itself is never on the track
    assert pages   # held for the visit, in memory


def test_a_short_page_says_nothing_of_parts(team, internet_on, site, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "PAGE", "A short page.")
    h = team
    got = call_tool(h, RESEARCHER, "web_fetch", {"url": site.url}, pages={})
    assert "A short page." in got["body"] and "[characters" not in got["body"]


def test_a_start_past_the_end_or_not_a_whole_number_is_refused_in_words(team, internet_on, site):
    h = team
    pages = {}

    def fetch(start):
        return call_tool(h, RESEARCHER, "web_fetch", {"url": site.url, "start": start}, pages=pages)
    past = fetch(len(PAGE))
    assert past["error"] and past["body"] == (f"the page has only {len(PAGE)} characters, so there is nothing from "
                                              f"{len(PAGE)}")
    assert fetch(-1)["error"] and "arguments have problems" in fetch(-1)["body"]
    assert fetch("10")["error"] and fetch(True)["error"]
    assert site.hits == ["/long"]   # the bad starts fetched nothing; the one past the end fetched the page once
    (ev,) = [e["data"] for e in h.db.events.find({"actor": RESEARCHER}) if e["action"] == "agent.internet"]
    assert ev["status"] == "refused" and ev["start"] == len(PAGE) and "has only" in ev["reason"]


def test_a_start_on_an_address_the_agent_may_not_fetch_is_refused_as_any_fetch_is(team, internet_on, site):
    h = team
    pages = {}
    for url in ("http://10.0.0.1/plan", "http://127.0.0.1:1/long"):   # a private address; a port that is not open
        got = call_tool(h, RESEARCHER, "web_fetch", {"url": url, "start": 24000}, pages=pages)
        assert got["error"] and got["body"].startswith("refused:")
    assert pages == {} and site.hits == []
    events = [e["data"] for e in h.db.events.find({"actor": RESEARCHER}) if e["action"] == "agent.internet"]
    assert [(d["status"], d["start"]) for d in events] == [("blocked", 24000), ("blocked", 24000)]


# ------------------------------------------------------------------------------------------------ a workflow step
@pytest.fixture
def step(monkeypatch):
    """An engine without a database, reading for one step visit with the real ``web_access.run`` and a fake web."""
    rows = {"i1": {"id": "i1", "status": "claimed", "claimed_by": "bot", "step_id": "write", "step_started_at": "t0",
                   "cause": None}}
    eng = SimpleNamespace(
        hub=SimpleNamespace(is_web_agent=lambda m: True, db=SimpleNamespace(items=Items(rows)), pack=None),
        item=lambda i: rows[i], step_of=lambda item: ({}, None, SimpleNamespace(internet=["fetch"])),
        context=lambda m, i: {"context": {"input": {"note": "read https://plan.example/long"}}})
    for name in ("_internet_state", "_internet_reserve", "_internet_keep", "internet", "_pages_of"):
        setattr(eng, name, types.MethodType(getattr(Engine, name), eng))
    eng._web_most = Engine._web_most
    fetched = []
    net = types.ModuleType("nova.internet")

    def fetch(url, cfg, **kw):
        fetched.append(url)
        return {"url": url, "status": 200, "content_type": "text/plain", "title": "", "text": PAGE[:7000],
                "truncated": False}
    net.fetch = fetch
    monkeypatch.setattr(web_access, "_lazy", lambda name: net)
    monkeypatch.setattr(web_access, "work_barred", lambda *a, **kw: None)
    monkeypatch.setattr(web_access, "step_tools", lambda *a, **kw: [{**web_access.FETCH_TOOL, "kind": "fetch"}])
    monkeypatch.setattr(web_access, "server_allows", lambda: True)
    monkeypatch.setattr(web_access, "tool_allowed", lambda *a: True)
    monkeypatch.setattr(web_access, "config", lambda pack: {})
    monkeypatch.setattr(web_access, "track", lambda *a, **kw: 0)
    monkeypatch.setattr(web_access, "LIMIT", 3000)   # small parts, so three fit in what a step may read
    return eng, rows, fetched


def test_a_step_reads_a_long_page_in_parts_with_one_fetch_for_its_visit(step):
    eng, rows, fetched = step
    url, parts, start = "https://plan.example/long", [], 0
    while True:
        got = eng.internet(BOT, "i1", "web_fetch", {"url": url, "start": start})
        assert not got["error"]
        part, more = text_of(got["body"])
        parts.append(part)
        if not more:
            break
        start = int(more[4])
    assert "".join(parts) == PAGE[:7000] and len(parts) == 3 and fetched == [url]
    assert eng.internet(BOT, "i1", "web_fetch", {"url": url, "start": 7000})["body"].startswith("the page has only")
    rows["i1"]["step_started_at"] = "t1"   # the step visited again starts afresh: its pages are fetched again
    assert not eng.internet(BOT, "i1", "web_fetch", {"url": url})["error"] and fetched == [url, url]
