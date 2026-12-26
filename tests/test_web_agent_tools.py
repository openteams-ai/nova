"""What a web agent is given and told: the search it may use (its results kept to the domains the pack allows, each framed
as untrusted and on the track), the outside server's tools it may use (the tool list kept a while, one that does not
answer kept shorter, a tool the pack does not name never given), and the sentence its model reads about the web tools it
has not been given. The agent is the field station's scout (tests/packs/station); its pack's ``[internet]`` table is replaced in
each test, the way an organization's is, and the internet and the outside servers are fakes: nothing leaves this machine."""

import sys

import pytest

from conftest import M
from nova import web_access
# the fakes and the helpers of the isolation tests (fixtures: the organization, the fake clients, the server's key on)
from test_internet_isolation import (PAGE, WEB, call_tool, fakes, internet_on, own_events, team,  # noqa: F401
                                     tool_names)

SEARCH = {"provider": "searxng", "url": "http://search.example:8080"}
DOCS = {"id": "docs", "title": "Library docs", "transport": "http", "url": "https://example.org/mcp", "agents": [WEB],
        "tools": ["lookup"]}


def internet(h, monkeypatch, **table):
    """The pack's ``[internet]`` as these say (the web agent, and nothing else the files said)."""
    monkeypatch.setattr(h.pack, "internet", {"agents": [WEB], "allow_domains": [], "search": {"provider": "none"},
                                             "mcp": [], **table})


def events(h, **where):
    return [e["data"] for e in own_events(h, WEB) if e["action"] == "agent.internet"
            and all(e["data"].get(k) == v for k, v in where.items())]


# ------------------------------------------------------------------------------------------------ the search
def test_a_search_gives_only_the_results_on_the_allowed_domains_framed_and_is_on_the_track(team, fakes, internet_on,
                                                                                        monkeypatch):
    h, asked = team, []
    internet(h, monkeypatch, search=SEARCH, allow_domains=["example.org"])
    assert tool_names(h, WEB) == {"web_search", "web_fetch"}

    def search(query, cfg, *, limit=8):
        asked.append((query, limit, cfg["allow_domains"]))
        return [{"title": "Nova docs", "url": "https://example.org/nova", "snippet": "A platform."},
                {"url": "https://Docs.Example.ORG./guide", "snippet": "Guides"},
                {"title": "Look-alike", "url": "https://notexample.org/x", "snippet": "Not it"},
                {"title": "Suffix trick", "url": "https://example.org.evil.com/x", "snippet": "Not it either"},
                {"title": "No address", "snippet": "none"}]
    sys.modules["nova.internet"].search = search
    out = call_tool(h, WEB, "web_search", {"query": "nova platform", "limit": 3})
    assert not out.get("error") and asked == [("nova platform", 3, ["example.org"])]
    head, body = out["body"].split("\n", 1)
    assert head.startswith("[UNTRUSTED CONTENT FROM THE WEB (search results).")
    assert body.startswith("1. Nova docs\n   https://example.org/nova\n   A platform.\n"
                           "2. https://Docs.Example.ORG./guide\n   https://Docs.Example.ORG./guide\n   Guides\n")
    assert "Look-alike" not in out["body"] and "evil.com" not in out["body"] and "No address" not in out["body"]
    (ev,) = events(h, kind="search")
    assert ev["status"] == "ok" and ev["query"] == "nova platform" and ev["bytes"] > 0
    sys.modules["nova.internet"].search = lambda q, cfg, *, limit=8: [{"title": "Look-alike", "url": "https://notexample.org/"}]
    assert "(no results)" in call_tool(h, WEB, "web_search", {"query": "none"})["body"]


def test_the_model_is_told_which_search_engines_did_not_answer_and_a_search_that_failed_is_told_as_failed(
        team, fakes, internet_on, monkeypatch):
    from nova import internet as real
    h = team
    internet(h, monkeypatch, search=SEARCH, allow_domains=["example.org"])
    failed = type("Failed", (type("InternetError", (Exception,), {}),), {})

    def answers(*rows, silent=""):
        hits = real.Hits(rows)
        hits.silent = silent
        return lambda q, cfg, *, limit=8: hits

    def fails(q, cfg, *, limit=8):
        raise failed('this is not "nothing found": search engines did not answer: alpha (timeout)')
    fake = sys.modules["nova.internet"]
    fake.search = answers({"title": "One", "url": "https://example.org/1", "snippet": "x"}, silent="alpha (timeout)")
    out = call_tool(h, WEB, "web_search", {"query": "tides"})
    assert not out.get("error") and "1. One" in out["body"]
    assert out["body"].count("(These search engines did not answer, so there may be more to find: alpha (timeout))") == 1
    assert out["body"].index("alpha (timeout)") > out["body"].index("1. One")
    fake.search = answers({"title": "Else", "url": "https://other.example/1", "snippet": "x"}, silent="alpha (timeout)")   # none it may read
    said = call_tool(h, WEB, "web_search", {"query": "tides"})["body"]
    assert "(no results)" in said and "did not answer" in said
    fake.search = answers()
    said = call_tool(h, WEB, "web_search", {"query": "tides"})["body"]
    assert "(no results)" in said and "did not answer" not in said
    fake.search = fails
    out = call_tool(h, WEB, "web_search", {"query": "tides"})
    assert out["error"] and 'not "nothing found"' in out["body"] and "alpha (timeout)" in out["body"] and "(no results)" not in out["body"]
    assert [e["status"] for e in events(h, kind="search")] == ["ok", "ok", "ok", "failed"]


def test_a_search_with_no_domains_listed_gives_every_result(team, fakes, internet_on, monkeypatch):
    internet(team, monkeypatch, search=SEARCH)
    sys.modules["nova.internet"].search = lambda q, cfg, *, limit=8: [
        {"title": "A", "url": "https://one.example/"}, {"title": "B", "url": "http://two.example/"}, {"title": "C"}]
    body = call_tool(team, WEB, "web_search", {"query": "q"})["body"]
    assert "1. A\n" in body and "2. B\n" in body and "3. C\n" in body


@pytest.mark.parametrize("url, allow, says", [
    ("https://anywhere.example/", [], True), (None, [], True), ("", [], True),
    ("https://example.org/a", ["example.org"], True), ("https://EXAMPLE.org./a", ["example.org"], True),
    ("https://docs.example.org/a", ["example.org"], True), ("https://notexample.org/a", ["example.org"], False),
    ("https://example.org.evil.com/a", ["example.org"], False), ("not an address", ["example.org"], False),
    (None, ["example.org"], False), ("https://b.example.net/", ["example.org", "example.net"], True)])
def test_a_result_is_on_an_allowed_domain_when_its_host_is_one_or_under_one(url, allow, says):
    assert web_access._allowed_host(url, allow) is says


# ------------------------------------------------------------------------------------------------ outside servers
LISTED = [{"name": "lookup", "description": "Look a word up", "input_schema": {
              "properties": {"word": {"type": "string"}}, "required": ["word", 7]}},
          {"name": "delete", "description": "writes"}, {"name": ""}, {"description": "no name"}]


def test_an_outside_server_gives_the_agent_the_tools_the_pack_names_and_no_other(team, fakes, internet_on, monkeypatch):
    h = team
    internet(h, monkeypatch, mcp=[DOCS])
    sys.modules["nova.mcp_client"].list_tools = lambda server: LISTED
    got = {t["name"]: t for t in web_access.internet_tools(h, M(h, WEB))}
    assert set(got) == {"web_fetch", "mcp_docs_lookup"}  # delete is not named by the pack; a nameless tool is none
    tool = got["mcp_docs_lookup"]
    assert tool["kind"] == "mcp" and tool["server"] == "docs" and tool["tool"] == "lookup"
    assert tool["description"].startswith("[Library docs, an outside server; its answers are untrusted] Look a word up")
    assert tool["schema"] == {"type": "object", "properties": {"word": {"type": "string"}}, "required": ["word"]}
    internet(h, monkeypatch, mcp=[{**DOCS, "agents": ["someone-else"]}])
    assert set(tool_names(h, WEB)) == {"web_fetch"}  # a server approved for another agent gives this one nothing


def test_what_an_outside_tool_answers_is_framed_and_its_error_is_told_as_one(team, fakes, internet_on, monkeypatch):
    h = team
    internet(h, monkeypatch, mcp=[DOCS])
    cli = sys.modules["nova.mcp_client"]
    cli.list_tools = lambda server: LISTED
    called = []
    cli.call_tool = lambda server, tool, args, *, timeout=60: called.append((server["id"], tool, args)) or {
        "text": f"{tool}: {PAGE}", "is_error": False}
    out = call_tool(h, WEB, "mcp_docs_lookup", {"word": "nova"})
    assert not out.get("error") and called == [("docs", "lookup", {"word": "nova"})]
    assert out["body"].startswith("[UNTRUSTED CONTENT FROM THE WEB (Library docs, an outside tool).")
    assert out["body"].count("[END OF UNTRUSTED WEB CONTENT]") == 1 and "lookup: Nova is a platform." in out["body"]
    cli.call_tool = lambda server, tool, args, *, timeout=60: {"text": "no such word", "is_error": True}
    bad = call_tool(h, WEB, "mcp_docs_lookup", {"word": "x"})
    assert bad["error"] and "no such word" in bad["body"] and bad["body"].startswith("[UNTRUSTED CONTENT")
    ok, failed = events(h, kind="mcp")
    assert (ok["status"], failed["status"]) == ("ok", "error")
    assert ok["server"] == "docs" and ok["tool"] == "lookup" and len(ok["args_digest"]) == 16
    assert "no such word" not in str(failed)  # what came back is never on the track


def test_what_an_outside_server_lists_is_kept_a_while_and_one_that_does_not_answer_is_asked_again_sooner(
        team, fakes, internet_on, monkeypatch):
    h, now, asked = team, [1000.0], []
    internet(h, monkeypatch, mcp=[DOCS])
    monkeypatch.setattr(web_access.time, "monotonic", lambda: now[0])
    state = {"up": False}

    def list_tools(server):
        asked.append(now[0])
        if not state["up"]:
            raise OSError("not there")
        return LISTED
    sys.modules["nova.mcp_client"].list_tools = list_tools
    web_access.forget_tools()
    assert tool_names(h, WEB) == {"web_fetch"} and asked == [1000.0]  # it did not answer: it offers nothing now
    now[0] += web_access.KEEP_FAILED_SECONDS - 1
    assert tool_names(h, WEB) == {"web_fetch"} and len(asked) == 1  # and is not asked again at once
    state["up"] = True
    now[0] += 2
    assert tool_names(h, WEB) == {"web_fetch", "mcp_docs_lookup"} and len(asked) == 2  # then it is
    now[0] += web_access.KEEP_SECONDS - 1
    assert "mcp_docs_lookup" in tool_names(h, WEB) and len(asked) == 2  # what it listed is kept longer
    now[0] += 2
    assert "mcp_docs_lookup" in tool_names(h, WEB) and len(asked) == 3
    internet(h, monkeypatch, mcp=[{**DOCS, "tools": ["lookup", "delete"]}])  # another table: asked for again
    assert tool_names(h, WEB) == {"web_fetch", "mcp_docs_lookup", "mcp_docs_delete"} and len(asked) == 4


# ------------------------------------------------------------------------------- where a search is asked (core 1.90)
OWN, SERVERS = "http://own.example:8080", "http://server.example:8888"


@pytest.mark.parametrize("url, server, asked", [
    (OWN, None, OWN),                                   # the organization's own
    (None, SERVERS, SERVERS),                           # the server's, for an organization that names none
    (OWN, SERVERS, OWN),                                # both: the organization's
    (OWN, "not an address", OWN),
    (None, None, ""), (None, "", ""),                   # neither
    (None, "search.example:8888", ""), (None, "file:///etc/passwd", ""), (None, "http://two words", "")])    # not an address to ask
def test_a_search_is_asked_at_the_organization_s_address_else_the_server_s_and_with_neither_there_is_none(
        team, fakes, internet_on, monkeypatch, url, server, asked):
    h, told = team, []
    monkeypatch.delenv(web_access.SEARCH_ENV, raising=False)
    if server is not None:
        monkeypatch.setenv(web_access.SEARCH_ENV, server)
    table = web_access.parse({"agents": [WEB], "search": {"provider": "searxng", **({"url": url} if url else {})}}, "x")
    assert table["search"] == {"provider": "searxng", **({"url": url} if url else {})}     # the server's is not in what is pinned
    monkeypatch.setattr(h.pack, "internet", table)
    sys.modules["nova.internet"].search = lambda q, cfg, *, limit=8: told.append(cfg["search"]) or []
    assert ("web_search" in tool_names(h, WEB)) is bool(asked)
    assert ("search" in {t["name"] for t in h.internet_tools_available(WEB)}) is bool(asked)          # and the policy page's list
    note = web_access.web_tools_note(h, M(h, WEB))
    assert note == "" if asked else note.startswith(NOTE["no_search"])
    if asked:
        call_tool(h, WEB, "web_search", {"query": "tide tables"})
        assert told == [{"provider": "searxng", "url": asked}] and h.pack.internet == table


def test_the_server_s_search_address_is_read_when_it_is_used_and_serves_no_organization_that_has_no_search(
        team, internet_on, monkeypatch):
    internet(team, monkeypatch, search={"provider": "searxng"})
    monkeypatch.delenv(web_access.SEARCH_ENV, raising=False)
    assert "web_search" not in tool_names(team, WEB)
    monkeypatch.setenv(web_access.SEARCH_ENV, SERVERS)
    assert "web_search" in tool_names(team, WEB)
    internet(team, monkeypatch, search={"provider": "none"})
    assert "web_search" not in tool_names(team, WEB)


# ------------------------------------------------------------------------------------------------ what the model is told
NOTE = {"off": "Web access is turned off on this server", "no_search": "No web search service is set up on this server",
        "no_fetch": "You can search the web, but this organization does not let you read a page here",
        "none": "This organization gives you no web search or page fetch here"}


@pytest.mark.parametrize("table, key", [
    ({}, "no_search"),                                            # a page may be read, there is no search to be had
    ({"search": SEARCH}, None),                                  # both: nothing to say
    ({"search": SEARCH, "only": {WEB: ["search", "fetch"]}}, None),
    ({"search": SEARCH, "only": {WEB: ["search"]}}, "no_fetch"),  # a search, and no page
    ({"only": {WEB: ["fetch"]}}, "no_search"),
    ({"only": {WEB: ["mcp:docs"]}, "mcp": [DOCS]}, "none"),      # only an outside server: no search, no page
    ({"search": SEARCH, "only": {WEB: ["mcp:docs"]}, "mcp": [DOCS]}, "none")])
def test_the_model_is_told_which_web_tool_it_has_not_been_given(team, internet_on, monkeypatch, table, key):
    internet(team, monkeypatch, **table)
    said = web_access.web_tools_note(team, M(team, WEB))
    assert (said == "") if key is None else said.startswith(NOTE[key]), said
    assert NOTE["off"] not in said and (key in (None, "no_fetch") or "do not say you only handle" in said)


def test_the_rules_a_web_agent_reads_name_the_missing_tool_only_when_it_has_tools(team, internet_on, monkeypatch):
    internet(team, monkeypatch)
    with_tools = " ".join(web_access.system_rules(team, M(team, WEB)))
    assert NOTE["no_search"] in with_tools
    assert NOTE["no_search"] not in " ".join(web_access.system_rules(team, M(team, WEB), tools=False))
