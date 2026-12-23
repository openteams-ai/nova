"""The OpenTeams overlay's agents (the analyst, and the researcher that knows nothing of the company): what each may do on the web, the
threads one may answer, the hosted model they run on and which of them is given the organization's files on it."""

from pathlib import Path

import pytest

from builders.openteams import openteams_org
from conftest import M
from nova import pack as packmod
from nova import public_data, web_access
from nova.pack import hosted_for

OVERLAY = Path(__file__).parent.parent / "overlays" / "openteams"
WEB = "sbir-analyst"
RESEARCHER = "sbir-researcher"
OTHER_WEB = "web-reader"
SONNET = "anthropic/claude-sonnet-5-5"


def test_the_overlay_pins_its_internet_table():
    p = packmod.load(str(OVERLAY), run_code=False, run_modules=False)
    assert p.internet["agents"] == [WEB, RESEARCHER] and p.internet["allow_domains"] == []
    assert p.internet["only"] == {WEB: ["fetch"], RESEARCHER: ["fetch", "mcp:public-data", "search"]}  # the analyst cannot search with words from the company's documents
    assert p.internet["search"]["provider"] == "searxng" and not p.internet["search"].get("url")   # the server says which one answers (NOVA_SEARCH_URL)
    lists = p.access["schemes"]   # they are in no list that writes, and in none of the organization's powers
    for one in (WEB, RESEARCHER):
        assert not [(sid, a) for sid, acts in lists.items() for a, groups in acts.items() if a != "view" and one in groups]
        assert not [power for power, groups in (p.access.get("organization") or {}).items() if one in groups]
        (agent,) = [m for m in p.members if m["id"] == one]
        assert agent["roles"] == [one] and not [what for r in agent["roles"] for what in web_access.powers(p.all_parts(), r, {})]  # its groups write and administer nothing
        assert agent["kind"] == "agent" and not agent["profile"].get("direct_writes")


def test_only_the_researcher_may_search_the_public_awards_and_papers():
    """Nova's own outside server, each of its tools named, and never the analyst's, which reads the company's documents."""
    (server,) = packmod.load(str(OVERLAY), run_code=False, run_modules=False).internet["mcp"]
    assert server["command"] == ["python", "-m", public_data.__name__] and server["transport"] == "stdio"
    assert server["agents"] == [RESEARCHER] and server["tools"] == list(public_data.TOOLS)
    only = packmod.load(str(OVERLAY), run_code=False, run_modules=False).internet["only"]
    assert [a for a, tools in only.items() if f"mcp:{server['id']}" in tools] == [RESEARCHER]


@pytest.fixture
def team(monkeypatch):
    h = openteams_org(monkeypatch)
    sophie = M(h, "sophie")
    for mid in (OTHER_WEB, "plain-agent"):   # two more agents, so the analyst is shown beside others that are not let comment
        h._create_member(sophie, {"id": mid, "kind": "agent", "name": mid, "sponsor": "sophie", "roles": [],
                                  "profile": {"max_risk": "low", "skills": []}})
    h.pack.internet = {**h.pack.internet, "agents": [*h.pack.internet["agents"], OTHER_WEB]}
    return h


def test_the_openteams_overlay_lets_only_the_sbir_analyst_comment(team):
    assert team.pack.internet["comments"] == [WEB]
    assert team.web_comments(M(team, WEB))
    for other in (OTHER_WEB, "plain-agent"):
        assert not team.web_comments(M(team, other))
    assert not team.web_comments(M(team, "sophie"))  # a person is not an agent


def test_the_openteams_overlay_lists_its_agents_on_hosted_claude():
    p = packmod.load(str(OVERLAY))
    assert [(h["models"], h["agents"]) for h in p.models["hosted"]] == [([SONNET], [WEB]), ([SONNET], [RESEARCHER])]
    on = {m["id"]: (m.get("profile") or {}).get("model") for m in p.members}
    assert on[WEB] == on[RESEARCHER] == SONNET


def test_the_openteams_overlay_lets_the_sbir_analyst_read_files_on_sonnet_and_says_why():
    p = packmod.load(str(OVERLAY))
    assert p.models["hosted"] == [{"provider": "Anthropic", "region": "outside Canada", "models": [SONNET],
                                   "agents": [WEB], "files": True},
                                  {"provider": "Anthropic", "region": "outside Canada", "models": [SONNET], "agents": [RESEARCHER]}]
    assert not hosted_for(p.models, RESEARCHER)[SONNET].get("files")   # the one that searches the web is given no file
    assert hosted_for(p.models, WEB)[SONNET]["files"] is True and hosted_for(p.models, "projects-agent") == {}
