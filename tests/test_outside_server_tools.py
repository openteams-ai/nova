"""An outside MCP server a pack approves for a web agent names each tool the agent may use (``tools`` of
``[[internet.mcp]]``), never "every tool". A pack written for an earlier core allowed an empty list. The fixture is
OpenTeams installed from a copy of its files in a temporary directory, with an outside server declared in the copy for
its web agent, the SBIR analyst."""

import shutil
from pathlib import Path

import pytest

import defs
from conftest import M
from openteams_people import add_people
from nova import mcp_client, web_access
from nova import pack as packmod
from nova.hub import Hub

ROOT = Path(__file__).parent.parent
OVERLAY = ROOT / "overlays" / "openteams"
WEB = "sbir-analyst"
DOCS = {"id": "docs", "title": "Library docs", "transport": "http", "url": "https://example.org/mcp", "agents": [WEB],
        "tools": ["lookup"]}


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """OpenTeams installed from a copy of its files that approves the outside server ``docs`` (one tool, ``lookup``) for
    its analyst, and limits the analyst to that server: the state, and the copy's directory."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv(web_access.ENV, raising=False)
    web_access.forget_tools()
    copy = tmp_path / "overlays" / "openteams"
    shutil.copytree(OVERLAY, copy, ignore=shutil.ignore_patterns("__pycache__"))

    def declare(data):
        net = data["internet"]
        net["mcp"] = [DOCS]
        net["only"] = {WEB: ["mcp:docs"]}
    defs.edit(copy / "pack", declare)
    state = tmp_path / "state"
    seeded = Hub(state, pack=str(copy))
    seeded.install(str(copy))
    add_people(seeded)
    return state, copy


def _with_empty_tools(copy):
    def empty(data):
        assert data["internet"]["mcp"][0]["tools"]
        data["internet"]["mcp"][0]["tools"] = []
    defs.edit(copy / "pack", empty)


def test_an_old_pack_whose_server_names_no_tool_opens_gives_none_and_says_so_but_is_refused_at_review(
        installed, monkeypatch):
    """Rule: an ``[[internet.mcp]]`` with an empty or missing ``tools`` is refused when a pack is reviewed, installed,
    upgraded or checked. A hub that already has such a table in force (written for an earlier core) opens; that server
    gives no tool (never every tool), and the hub says so where a pack's problems are said."""
    state, copy = installed
    hub = Hub(state)
    assert hub.pack.internet["mcp"][0]["tools"] == ["lookup"] and not hub.pack_warnings
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]
    # the files of an old hub: pinned with the empty list, as the files said when they were put into force
    cfg = dict(hub.db.get_setting("pack_config"))
    cfg["internet"] = {**cfg["internet"], "mcp": [{**cfg["internet"]["mcp"][0], "tools": []}]}
    hub.db.set_setting("pack_config", cfg)
    opened = Hub(state)  # the open does not raise, and it is no problem: the pack is in force and runs
    assert opened.pack.internet["mcp"][0]["tools"] == [] and opened.pack_problem is None
    (warning,) = opened.pack_warnings
    assert "outside server docs: no tools are named, so it gives none" in warning
    assert "Name the tools it may use in the tools of each outside server and upgrade the pack" in warning
    (said,) = opened.db.events.find({"action": "organization.warned"})
    assert said["data"]["warnings"] == [warning] and not list(opened.db.events.find({"action": "organization.refused"}))
    assert len(list(Hub(state).db.events.find({"action": "organization.warned"}))) == 1  # said once

    _with_empty_tools(copy)
    # review and upgrade read the files as a new pack: refused, in words
    for step in (opened.review_pack, opened.upgrade_pack):
        with pytest.raises(ValueError, match="tools is the list of the tool names allowed, and is never empty"):
            step(M(opened, owners[0]))
    with pytest.raises(ValueError, match="never empty"):
        packmod.load(str(copy), run_code=False, run_modules=False)
    with pytest.raises(ValueError, match="never empty"):
        web_access.parse({"agents": ["bot"], "mcp": [{"id": "d", "transport": "http", "url": "http://x/y",
                                                      "agents": ["bot"]}]}, "x")
    assert Hub(state).pack_warnings == [warning]  # files with the empty list on disk: still opens
    # the fallback load, with the pack's code not run, does not raise either (a strict load does)
    assert packmod.load(str(copy), run_code=False, run_modules=False, in_force=True).internet["mcp"][0]["tools"] == []

    monkeypatch.setenv(web_access.ENV, "1")
    web_access.forget_tools()
    monkeypatch.setattr(web_access, "_outside_tools", lambda srv: [{"name": "lookup"}, {"name": "delete"}])
    called_out = []
    monkeypatch.setattr(mcp_client, "call_tool", lambda srv, name, args, **kw: called_out.append(name) or {"text": ""})
    assert web_access.internet_tools(opened, M(opened, WEB)) == []  # none, not every tool the server lists
    spec = {"name": "mcp_docs_delete", "kind": "mcp", "server": "docs", "tool": "delete"}
    called = web_access.run(opened, M(opened, WEB), {"id": "ann"}, "c1", spec, {}, None)
    assert called["error"] and "names no such tool" in called["body"] and called_out == []  # never reached the server
    assert len(web_access.no_tools({"mcp": [{"id": "a", "tools": ["x"]}, {"id": "b", "tools": []}, {"id": "c"}]})) == 2


def test_a_server_that_names_its_tools_gives_exactly_those(installed, monkeypatch):
    """The other side of the rule: with ``tools`` named, the web agent is given the tools named that the server offers, and
    no other tool the server lists."""
    state, _ = installed
    hub = Hub(state)
    assert hub.pack_problem is None and not hub.pack_warnings
    monkeypatch.setenv(web_access.ENV, "1")
    web_access.forget_tools()
    monkeypatch.setattr(web_access, "_outside_tools", lambda srv: [{"name": "lookup"}, {"name": "delete"}])
    assert [t["name"] for t in web_access.internet_tools(hub, M(hub, WEB))] == ["mcp_docs_lookup"]
