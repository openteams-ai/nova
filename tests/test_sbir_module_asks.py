"""What a module asks to reach outside (``[module] internet``, #753): known by the install, reached by nobody until the organization approves it."""

import shutil
import urllib.parse

import pytest

import defs
from conftest import M
from nova import cli, pack as packmod, web_access
from nova.hub import Hub, Invalid
from nova.web.server import App

ALONE = "nobody else is here yet"
INSTALLER = {"id": "installer", "kind": "installer"}
PUBLIC = "mcp:public-data"
AT = {"cookie": "nova_as=olivia-owner", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}


@pytest.fixture
def hub(tmp_path, monkeypatch):
    """An organization with no overlay that has SBIR, two policy owners and two agents in no group."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv(web_access.SEARCH_ENV, "http://127.0.0.1:9")
    monkeypatch.setenv(web_access.ENV, "1")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    shutil.copytree(packmod.MODULES_DIR, tmp_path / "modules")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    cli.main(["--state", str(tmp_path / "state"), "init", "--name", "Northside Station", "--timezone", "America/Halifax", "--owner", "Olivia Owner"])
    hub = Hub(tmp_path / "state")
    for m in ("dms", "sbir"):
        owner = hub.member("olivia-owner")
        hub.approve_module_code(owner, m)
        hub.install_module(owner, m, ALONE)
    with hub.db:
        hub._create_member(INSTALLER, {"id": "sam", "kind": "person", "name": "Sam Second", "roles": []})
        hub.authz.write([("organization:main", "policy_owner", "member:sam")])
        for mid in ("reader", "other"):
            hub._create_member(INSTALLER, {"id": mid, "kind": "agent", "name": mid.title() + " agent", "sponsor": "olivia-owner", "roles": [],
                                           "profile": {"model": "standin", "max_risk": "low", "skills": ["sbir-review"]}})
    return hub


def _approve(hub, row):
    return hub.approve_policy(M(hub, "sam"), "internet", row["key"], row["version"])


def _state(hub):
    return {x["name"]: x["state"] for x in hub.internet_asked()}


def _servers(hub):
    return {x["id"]: x["agents"] for x in (hub.pack.internet or {}).get("mcp") or []}


def _tools(hub, aid, monkeypatch):
    """What the agent is offered, with the server's own list of its tools stood in for."""
    monkeypatch.setattr(web_access, "_outside_tools", lambda srv: [{"name": t} for t in ("awards_search", "send_words")])
    return [t["name"] for t in web_access.internet_tools(hub, M(hub, aid))]


def _another_place(hub, version, where):
    """A later version of the module, which asks for the server somewhere else, is put in force."""
    def edit(d):
        d["module"]["version"], d["module"]["internet"]["mcp"][0]["command"] = version, ["python", "-m", where]
    defs.edit(packmod.MODULES_DIR / "sbir" / "module", edit)
    hub.approve_module_code(M(hub, "sam"), "sbir")
    hub.upgrade_module(M(hub, "olivia-owner"), "sbir")


def test_an_install_makes_it_known_and_approves_none(hub):
    assert _state(hub) == {"search": "asked", PUBLIC: "asked"} and not hub.pack.internet
    assert all(x["by"] == ["SBIR proposals"] for x in hub.internet_asked())
    asks = hub.module_plan("sbir")["asks"]
    assert len(asks) == 2 and "python -m nova.public_data" in asks[1] and "awards_search" in asks[1]
    assert [t["name"] for t in hub.internet_tools_available("reader")] == ["fetch"]


def test_an_agent_reads_pages_while_what_the_module_asks_for_is_not_approved(hub, monkeypatch):
    _approve(hub, hub.propose_internet_agent(M(hub, "olivia-owner"), "reader", tools=["fetch"]))
    assert _state(hub)[PUBLIC] == "asked" and _tools(hub, "reader", monkeypatch) == ["web_fetch"]
    hub.set_roles(M(hub, "olivia-owner"), "reader", ["sbir-analyst"])
    hub.approve_roles(M(hub, "sam"), "reader")
    wf = hub.workflow("sbir-batch")[0]
    assert web_access.checked(hub, wf) == [] and [t["name"] for t in web_access.step_tools(hub, M(hub, "reader"), wf.step("review"))] == ["web_fetch"]


def test_the_first_agent_that_is_given_it_takes_the_approval_along_and_the_proposal_says_so(hub, monkeypatch):
    row = hub.propose_internet_agent(M(hub, "olivia-owner"), "reader", tools=["fetch", "search", PUBLIC])
    said = " ".join(hub.policy_words(row)["lines"])
    assert said.count("This also approves") == 2 and "SBIR proposals asks for" in said and "python -m nova.public_data" in said
    assert _state(hub) == {"search": "asked", PUBLIC: "asked"} and not hub.pack.internet   # nothing before the approval
    _approve(hub, row)
    assert _state(hub) == {"search": "approved", PUBLIC: "approved"} and _servers(hub) == {"public-data": ["reader"]}
    assert _tools(hub, "reader", monkeypatch) == ["web_search", "web_fetch", "mcp_public_data_awards_search"]   # and of the server only what is named
    assert _tools(hub, "other", monkeypatch) == []
    assert hub.internet_agent("reader")["tools"] == ["search", "fetch", PUBLIC]
    assert hub._internet_with_local({}) == hub.pack.internet   # as another process puts it together
    assert {e["data"]["name"] for e in hub.db.events.find({"action": "internet.asked_approved"})} == {"search", PUBLIC}
    # another agent is given it with nothing more to approve
    more = hub.propose_internet_agent(M(hub, "olivia-owner"), "other", tools=[PUBLIC])
    assert "along" not in more["payload"]
    _approve(hub, more)
    assert _servers(hub) == {"public-data": ["other", "reader"]} and _tools(hub, "other", monkeypatch) == ["mcp_public_data_awards_search"]


def test_it_is_approved_and_ended_by_itself_and_no_agent_has_it_by_that(hub, monkeypatch):
    una = M(hub, "olivia-owner")
    _approve(hub, hub.propose_internet_agent(una, "reader", tools=["fetch"]))
    row = hub.propose_internet_asked(una, PUBLIC)
    assert "gives it to no agent" in " ".join(hub.policy_words(row)["lines"])
    _approve(hub, row)
    assert _state(hub)[PUBLIC] == "approved" and _servers(hub) == {"public-data": []} and _tools(hub, "reader", monkeypatch) == ["web_fetch"]
    with pytest.raises(Invalid, match="nothing to propose"):
        hub.propose_internet_asked(una, PUBLIC)
    with pytest.raises(Invalid, match="nothing here asks for that"):
        hub.propose_internet_asked(una, "mcp:something")
    _approve(hub, hub.propose_internet_agent(una, "reader", tools=["fetch", PUBLIC]))
    _approve(hub, hub.propose_internet_asked(una, PUBLIC, drop=True))
    assert _state(hub)[PUBLIC] == "asked" and _tools(hub, "reader", monkeypatch) == ["web_fetch"]
    _approve(hub, hub.propose_internet_agent(una, "other", tools=["fetch"]))   # nothing that is left names it


def test_another_address_is_another_approval(hub, monkeypatch):
    una = M(hub, "olivia-owner")
    early = hub.propose_internet_agent(una, "reader", tools=["fetch", PUBLIC])
    _another_place(hub, "90", "elsewhere")
    with pytest.raises(Invalid, match="propose it again"):
        _approve(hub, early)
    _approve(hub, hub.propose_internet_agent(una, "reader", tools=["fetch", PUBLIC]))
    assert hub.pack.internet["mcp"][0]["command"][-1] == "elsewhere"
    _another_place(hub, "91", "once_more")
    assert _state(hub)[PUBLIC] == "asked" and _tools(hub, "reader", monkeypatch) == ["web_fetch"]
    row = hub.propose_internet_asked(una, PUBLIC)
    assert "Reader agent had it and may use it again" in " ".join(hub.policy_words(row)["lines"])
    _approve(hub, row)
    assert hub.pack.internet["mcp"][0]["command"][-1] == "once_more" and _servers(hub) == {"public-data": ["reader"]}


def test_it_ends_with_the_module(hub):
    una = M(hub, "olivia-owner")
    _approve(hub, hub.propose_internet_agent(una, "reader", tools=["fetch", "search", PUBLIC]))
    hub.uninstall_module(una, "sbir", "not used")
    hub.approve_module_removal(M(hub, "sam"), "sbir")
    assert _state(hub) == {} and _servers(hub) == {} and hub.pack.internet["search"] == {"provider": "none"}
    assert hub.internet_agent("reader")["tools"] == ["fetch"]


def test_the_page_says_who_asks_for_what_and_takes_the_proposals(hub):
    app = App(hub, dev=True)
    page = lambda: app.handle("GET", "/settings/data-location", AT, b"")[2].decode()   # noqa: E731
    post = lambda what, *pairs: app.handle("POST", f"/settings/data-location/{what}", AT, urllib.parse.urlencode(pairs).encode())   # noqa: E731
    said = page()
    assert "Web search and tool servers" in said and "SBIR proposals" in said and "a program on this server: python -m nova.public_data" in said
    assert said.count("not approved yet, and approved with this change") == 4   # both, for each of the two agents
    assert "overlay" not in said[said.index("What each agent reads with"):said.index("No agent has internet access")]   # there is none here
    assert post("internet-asked", ("name", PUBLIC))[0] == 200
    _approve(hub, next(r for r in hub.policy_waiting("internet") if r["key"] == PUBLIC))
    assert "approved: agents may be given it, below" in page()
    assert post("internet-agent", ("agent", "reader"), ("tool", "fetch"), ("tool", "search"))[0] == 200
    assert "This also approves Search the web" in page()
    arrives = app.handle("GET", "/modules/sbir", AT, b"")
    assert arrives[0] == 200


def test_what_the_overlay_says_stands(hub):
    """An overlay with an ``internet`` of its own keeps it whole; one that names no search and limits an agent to nothing in particular gives that agent
    no search by an approval."""
    spec = hub.internet_asked()[1]["spec"]
    own = {"agents": ["reader"], "allow_domains": [], "search": {"provider": "none"},
           "mcp": [{**{k: v for k, v in spec.items() if k != "about"}, "command": ["ours"], "agents": ["reader"]}]}
    local = hub._with_asked({}, [{"name": "search", "spec": None}, {"name": PUBLIC, "spec": spec}])
    out = hub._internet_with_local(own, local)
    assert out["mcp"] == own["mcp"] and out["only"] == {"reader": ["fetch", PUBLIC]} and out["search"] == {"provider": "searxng"}
    hub.db.set_setting("pack_config", {**hub.db.get_setting("pack_config"), "internet": {**own, "search": {"provider": "searxng"}}})
    assert set(_state(hub).values()) == {"overlay"}
    with pytest.raises(Invalid, match="overlay says"):
        hub.propose_internet_asked(M(hub, "olivia-owner"), PUBLIC)


SERVER = {"id": "lists", "title": "Court lists", "about": "Public lists", "transport": "http", "url": "https://lists.example.org/mcp", "tools": ["find"]}


def test_a_module_asks_in_the_organizations_own_form_and_names_no_agent():
    assert web_access.parse_asks({"search": "cases", "mcp": [SERVER]}, "m") == {"search": "cases", "mcp": [SERVER]}
    for bad in ({"agents": ["reader"]}, {"search": True}, {"mcp": [{**SERVER, "agents": ["reader"]}]}, {"mcp": [{k: v for k, v in SERVER.items() if k != "about"}]},
                {"mcp": [{**SERVER, "tools": []}]}, {"mcp": [{**SERVER, "url": "lists"}]}):
        with pytest.raises(ValueError, match="internet"):
            web_access.parse_asks(bad, "the module matters")


def test_two_modules_with_two_servers_under_one_id_are_refused():
    def part(mid, **over):
        return packmod.Pack(id=mid, dir=None, organization={"id": mid, "name": mid}, roles=[], data_classes=[], members=[], calendar={}, skills={},
                            workflow_sources={}, record_labels={}, kind="module", asks={"mcp": [{**SERVER, **over}]})
    whole = part("own")
    whole.modules = [part("one")]
    packmod.add_module(whole, part("two", about="other words"))
    with pytest.raises(ValueError, match="another one under that id"):
        packmod.add_module(whole, part("three", url="https://lists.example.net/mcp"))


def _page(hub, who, path):
    code, _, body = App(hub, dev=True).handle("GET", path, {**AT, "cookie": f"nova_as={who}"}, b"")
    assert code == 200, path
    return body.decode().split('<main id="main"', 1)[1]


def test_the_modules_record_and_the_settings_say_what_it_asks_for_and_how_that_stands(hub):
    asked = lambda: _page(hub, "sam", "/records/NovaModule/sbir").split('id="asks"', 1)[1].split("</section>")[0]  # noqa: E731
    assert "What it asks to reach" in asked() and asked().count("not approved: no agent reaches it") == 2
    assert 'href="/settings/data-location#modules-ask"' in asked() and 'id="modules-ask"' in _page(hub, "sam", "/settings/data-location")
    assert "2 things that modules ask to reach not approved" in _page(hub, "sam", "/settings")
    _approve(hub, hub.propose_internet_agent(M(hub, "olivia-owner"), "reader", tools=["search"]))
    assert asked().count("not approved: no agent reaches it") == 1 and asked().count("(approved: an agent may be given it)") == 1
    assert "1 thing that modules ask to reach not approved" in _page(hub, "sam", "/settings")
    assert 'id="asks"' not in _page(hub, "sam", "/records/NovaModule/dms")


def test_a_module_not_reviewed_says_who_may_do_both(hub):
    said = "As the organization&#x27;s owner you may do both, with a reason."
    olivia, sam = (_page(hub, who, "/modules/tasks").replace("'", "&#x27;") for who in ("olivia-owner", "sam"))
    assert "Not reviewed yet" in olivia and said in olivia and "Not reviewed yet" in sam and said not in sam
