"""A step that reads the web and works through a list in parts (core contract 1.90): each element has its own addresses, and starts
with none but those its own text names. The organization is the invented chandlery of ``test_web_two_agents``; the web is a fake in
memory, the model the stand-in; no test waits."""

import types

import pytest

from conftest import item_for, snapshot_hub
from nova import engine as engmod
from nova import web_access
from test_web_two_agents import FLOW, SCOUT, SCRIBE, bot, org

ITEMS: list = []
PARTS = {"over": "provider:ropes.items", "key": "name", "notes": ["found"], "calls": 40, "web_chars": 30000, "max": 6}


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    server = {"id": "docs", "title": "Library docs", "transport": "http", "url": "https://docs.example/mcp", "agents": [SCOUT],
              "tools": ["lookup"]}
    return org(tmp_path_factory.mktemp("chandlery"), [bot(SCOUT, "scout"), bot(SCRIBE, "scribe")],
               step={"internet": ["search", "fetch", "mcp:docs"], "context": ["record:desk", "provider:ropes"], "in_parts": PARTS},
               internet={"search": {"provider": "searxng", "url": "http://127.0.0.1:9"}, "mcp": [server]})


class Web:
    """The web as the clients give it: what a search finds, the pages by address, and what the outside server answers."""

    def __init__(self):
        self.hits, self.pages, self.tool = [], {}, {"text": "", "is_error": False}

    def search(self, query, cfg, limit=8):
        return [{"title": "", "url": u, "snippet": ""} for u in self.hits]

    def fetch(self, url, cfg):
        got = self.pages.get(url)
        if isinstance(got, Exception):
            raise got
        return {"url": url, "status": 200, "content_type": "text/plain", "title": "", "text": "Words.", "truncated": False, **(got or {})}

    def call_tool(self, server, name, args):
        return dict(self.tool)

    def list_tools(self, server):
        return [{"name": "lookup", "description": "Look up.", "input_schema": {"type": "object", "properties": {}}}]


@pytest.fixture
def web(monkeypatch):
    fake, real = Web(), web_access._lazy
    monkeypatch.setattr(web_access, "_lazy", lambda name: fake if name in ("internet", "mcp_client") else real(name))   # (Nova's own modules)
    web_access.forget_tools()
    yield fake
    web_access.forget_tools()


@pytest.fixture
def shop(folder, web, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv(web_access.ENV, "1")
    monkeypatch.setitem(engmod.CORE_PROVIDERS, "ropes", lambda engine, run, step, member: {
        "items": [dict(i) for i in ITEMS], "note": "Prices are at https://prices.example/all"})
    ITEMS[:] = [{"name": "Hemp", "text": "As https://maker.example/hemp says.\nAsk again."},
                {"name": "Nylon", "text": "As https://maker.example/nylon says.\nAsk again."}]

    def build(h):
        h.install(folder)
        h.make_first_owner("Lena Ross")
    h = snapshot_hub("web-parts:shop", folder, build)
    q = h.create_record(h.member("lena-ross"), "Enquiry", {"title": "Which rope?", "stage": "open"})
    run = next(r for r in h.engine.runs(record=f"Enquiry/{q['id']}", limit=5) if r["workflow_id"] == FLOW)
    item = item_for(h, run, "look")
    h.engine.claim(h.member(SCOUT), item)
    return types.SimpleNamespace(
        h=h, run=run["id"], item=item, web=web,
        call=lambda name, **args: h.engine.internet(h.member(SCOUT), item, name, args),
        start=lambda n: h.engine.parts(h.member(SCOUT), item, {"status": "start", "index": n, "total": len(ITEMS)}),
        kept=lambda: h.db.items.get(item)["internet_seen"])


def refused(got) -> bool:
    return bool(got.get("refused")) and "was not in a search result" in got["body"]


def test_an_element_starts_with_the_addresses_its_own_text_names_and_none_an_earlier_one_found(shop):
    s = shop
    page = lambda u: s.call("web_fetch", url=u)  # noqa: E731
    assert refused(page("https://maker.example/hemp"))                   # no element is started: the list gives no address yet
    assert not page("https://prices.example/all")["error"]               # what the step is given besides the list is every element's
    assert not s.start(1).get("spent")
    s.web.hits = ["https://found.example/a"]
    assert not s.call("web_search", query="hemp")["error"]
    assert not page("https://maker.example/hemp")["error"] and not page("https://found.example/a")["error"]
    assert refused(page("https://maker.example/nylon"))                  # the other element's text is not this one's
    assert "https://maker.example/nylon" not in s.h.engine.context(s.h.member(SCOUT), s.item)["internet"]["seen"]
    s.start(2)
    assert s.kept()["urls"] == [] and s.kept()["calls"] == 0
    assert refused(page("https://found.example/a")) and refused(page("https://maker.example/hemp"))
    assert not page("https://maker.example/nylon")["error"] and not page("https://prices.example/all")["error"]
    seen = s.h.engine.context(s.h.member(SCOUT), s.item)["internet"]["seen"]
    assert "https://maker.example/nylon" in seen and "https://maker.example/hemp" not in seen


def test_a_start_past_the_bound_gives_the_element_neither_a_count_nor_its_addresses(shop):
    s = shop
    for _ in range(PARTS["max"] + 2):
        assert not s.start(1).get("spent")
    assert s.start(2)["spent"]
    assert not s.call("web_fetch", url="https://maker.example/hemp")["error"]
    assert refused(s.call("web_fetch", url="https://maker.example/nylon"))


def test_an_element_reads_as_many_characters_of_the_web_as_the_step_says_and_the_hub_holds_it_to_them(shop):
    s = shop
    s.start(1)
    s.web.pages["https://maker.example/hemp"] = {"text": "x" * 7000}
    got = [s.call("web_fetch", url="https://maker.example/hemp") for _ in range(7)]
    assert sum(len(g["body"]) for g in got if not g["error"]) == s.kept()["chars"] == 30000 > web_access.MAX_TOTAL
    last = [g for g in got if g["error"]]
    assert last and all(g["spent"] and "read as much as this step allows" in g["body"] for g in last)
    s.start(2)                                                            # the next element has as many of its own
    assert not s.call("web_fetch", url="https://maker.example/nylon")["error"]
    notes = s.h.agent_impact_of(None, s.h.workflow(FLOW)[0])
    assert any("at most 30,000 characters of the web" in n for n in notes)
    assert s.h.engine._web_most(types.SimpleNamespace(internet=["fetch"], in_parts=None)) == web_access.MAX_TOTAL


# ------------------------------------------------------------------------------------------------ the pages read
def opened(s, step="look"):
    return s.h.engine.web_opened(s.h.engine.run(s.run), step)


def test_the_pages_read_with_success_are_told_in_order_across_the_elements_and_nothing_else_is(shop):
    s = shop
    assert opened(s) == []
    pages = {"https://maker.example/hemp": {"url": "https://maker.example/ropes/hemp", "title": "  Hemp\n rope ", "text": "x" * 9000},
             "https://found.example/gone": {"status": 404, "text": "No such page."}, "https://found.example/blank": {"text": " \n "},
             "https://found.example/scan": {"text": "[a PDF, not read: it has no text layer]", "unread": True},
             "https://found.example/down": web_access_failed()}
    s.web.pages.update(pages)
    s.web.hits = [*list(pages)[1:], "https://found.example/only-named", "https://found.example/good"]
    s.start(1)
    s.call("web_search", query="hemp")
    for u in list(pages):
        s.call("web_fetch", url=u)
    assert refused(s.call("web_fetch", url="https://never.example/x"))
    s.call("web_fetch", url="https://maker.example/hemp", start=5000)     # another part of a page already told
    hemp = {"url": "https://maker.example/hemp", "final": "https://maker.example/ropes/hemp", "title": "Hemp rope"}
    assert opened(s) == [hemp]
    s.call("web_fetch", url="https://found.example/good")
    s.start(2)                                                            # the next element's start keeps what was read
    s.call("web_fetch", url="https://maker.example/nylon")
    want = [hemp, {"url": "https://found.example/good", "final": "https://found.example/good", "title": ""},
            {"url": "https://maker.example/nylon", "final": "https://maker.example/nylon", "title": ""}]
    assert opened(s) == want
    opened(s)[0]["url"] = "changed"
    assert opened(s) == want and opened(s, "write") == [] and opened(s, "gone") == []
    assert s.h.engine.web_opened({"steps": {"write": {"item": s.item}}}, "write") == []      # the item is at another step


def web_access_failed():
    return type("InternetError", (Exception,), {})("it did not answer")


def test_the_addresses_an_outside_server_s_successful_result_names_are_told_with_its_id(shop):
    s = shop
    s.start(1)
    s.web.tool = {"text": "Failed: https://docs.example/failed", "is_error": True}
    s.call("mcp_docs_lookup")
    assert opened(s) == []
    s.web.tool = {"text": "See https://docs.example/a and https://docs.example/b. " + "x" * 8000 + " https://docs.example/cut-off", "is_error": False}
    s.call("mcp_docs_lookup")
    s.call("web_fetch", url="https://docs.example/a")
    via = lambda x: {"url": x, "final": x, "title": "", "via": "docs"}  # noqa: E731
    assert opened(s) == [via("https://docs.example/a"), via("https://docs.example/b"),
                         {"url": "https://docs.example/a", "final": "https://docs.example/a", "title": ""}]


def test_a_page_the_limit_left_no_words_of_is_not_told_and_the_oldest_go_past_the_bound(shop, monkeypatch):
    s = shop
    s.start(1)
    monkeypatch.setattr(web_access, "MAX_OPENED", 2)
    s.web.hits = [f"https://found.example/{n}" for n in range(5)]
    s.call("web_search", query="x")
    for n in range(3):
        s.call("web_fetch", url=f"https://found.example/{n}")
    s.call("web_fetch", url="https://found.example/2")                     # read again: told once, and nothing goes for it
    assert [r["url"][-1] for r in opened(s)] == ["1", "2"]
    s.web.tool = {"text": " ".join(f"https://docs.example/{n}" for n in range(9)), "is_error": False}
    s.call("mcp_docs_lookup")                                             # what a server names never pushes a page read out
    assert [r["url"] for r in opened(s)] == ["https://found.example/1", "https://found.example/2", "https://docs.example/7", "https://docs.example/8"]
    left = 30000 - s.kept()["chars"]
    s.h.db.items.update({"_id": s.item}, {"$inc": {"internet_seen.chars": left - 150}})       # room for the frame of a page alone
    s.web.pages["https://found.example/3"] = {"text": "y" * 3000}
    assert len(s.call("web_fetch", url="https://found.example/3")["body"]) == 150
    assert "https://found.example/3" not in [r["url"] for r in opened(s)]


def test_a_new_visit_to_the_step_begins_with_no_page_read(shop):
    s = shop
    s.start(1)
    s.call("web_fetch", url="https://maker.example/hemp")
    assert len(opened(s)) == 1
    s.h.db.items.update({"_id": s.item}, {"$set": {"step_started_at": "2099-01-01T00:00:00+00:00"}})
    assert opened(s) == []
