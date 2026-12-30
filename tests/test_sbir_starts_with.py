"""What an organization that has said nothing itself starts with when this module is installed (#753): tests/test_module_starts_with.py, for SBIR."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from builders.sbir import sbir_code
from conftest import M, private_to
from nova import web_access
from nova.hub import Invalid
from nova.web.server import App
from test_module_starts_with import INSTALLER, _install, _lists, hub  # noqa: F401 - hub is the fixture


def test_one_person_alone_gets_document_control_and_sbir_as_an_overlay_would_give_them(hub):  # noqa: F811
    owner = _install(hub, "dms", "sbir")
    groups = {r["id"]: r for r in hub.roles()}
    assert set(groups) == {"agent-sponsor", "document-author", "document-controller", "sbir-lead", "sbir-manager", "sbir-sme", "sbir-analyst", "sbir-researcher", "sbir-reviewer"}
    assert sorted(owner["roles"]) == ["agent-sponsor", "document-author", "document-controller", "sbir-lead", "sbir-manager", "sbir-sme"]   # not the agents' groups
    said = json.loads((Path(__file__).parent / "packs/dunmarrow/pack.json").read_text())["access"]
    for wid in ("sbir-batch", "sbir-solicitation", "sbir-submission", "sbir-page-changed"):
        assert _lists(hub, wid) == {k: sorted(v) for k, v in said["workflows"][wid]["exits"].items()}, wid
    assert _lists(hub, "dms-document") == {k: ["document-controller"] for k in ("approve", "return", "supersede", "keep")}
    view = hub.scheme_lists("documents")["view"]
    assert sorted(view) == ["everyone", "sbir-analyst", "sbir-reviewer"]   # what dms started with, and the groups SBIR made
    assert all(hub.may(owner, "create", t) for t in ("Document", "Template", "Agency"))
    assert hub.track.verify()["ok"]


def test_its_own_space_is_private_where_everybody_sees_spaces_from_the_start(hub):  # noqa: F811
    owner = _install(hub, "dms", "sbir")
    with hub.db:
        hub._create_member(INSTALLER, {"id": "sam", "kind": "person", "name": "Sam Second", "roles": []})
    code = sbir_code(hub)
    work = code.pages.ensure_space(hub, owner, code.config.settings(hub))
    assert private_to(hub, work) == ([], sorted(code.pages.space_roles(False)))
    assert hub.may(owner, "view", f"Space/{work['id']}") and not hub.may(M(hub, "sam"), "view", f"Space/{work['id']}")


def test_a_group_of_another_kind_than_the_module_needs_is_refused(hub):  # noqa: F811
    hub.db.roles.insert({"_id": "sbir-lead", "id": "sbir-lead", "name": "Leads", "description": "", "module": "", "people_only": 0, "agents_only": 0,
                         "made_by": "olivia-owner"})
    _install(hub, "dms")
    with pytest.raises(Invalid, match="another kind"):
        _install(hub, "sbir")


def test_the_agents_are_put_in_their_groups_one_at_a_time(hub):  # noqa: F811
    """The analyst's group and the researcher's have work that reads the web in one workflow. The first agent finds the other group empty."""
    _install(hub, "dms", "sbir")
    names = ("reader", "searcher")
    with hub.db:
        for mid in names:
            hub._create_member(INSTALLER, {"id": mid, "kind": "agent", "name": mid.title() + " agent", "sponsor": "olivia-owner", "roles": []})
    hub.pack.internet = {"agents": list(names), "allow_domains": [], "search": {"provider": "none"}, "mcp": [
        {"id": "public-data", "title": "Public data", "transport": "stdio", "command": ["none"], "tools": ["find"], "agents": list(names)}]}
    batch = hub.workflow("sbir-batch")[0]
    for mid, group in zip(names, ("sbir-analyst", "sbir-researcher")):
        hub._refuse_web_roles(M(hub, mid), [group])
        assert web_access.checked(hub, batch, {group}) == []
    bare = SimpleNamespace(**{**vars(hub.pack), "modules": []})   # a group no module names for agents, with nobody in it, is still said
    assert any("no agent with internet access is in a group" in p for p in web_access.work_problems(batch, {"sbir-analyst"}, bare))


def test_which_topics_a_batch_takes_is_said_in_the_browser_and_the_start_says_when_nobody_has(hub):  # noqa: F811
    owner = _install(hub, "dms", "sbir")
    app, at, config = App(hub, dev=True), {"cookie": "nova_as=olivia-owner"}, sbir_code(hub).config
    form = lambda: app.handle("GET", "/start/sbir-batch", at, b"")[2].decode()   # noqa: E731
    said = form()
    assert "takes the new topics of every agency, up to 30." in said
    assert 'href="/records/Agency/new"' in said and 'href="/settings/declared/sbir"' in said
    row = hub.propose_setting(owner, "sbir", {"keywords": "river gauge\nflood", "programs": ["STTR"], "max_topics": "5"})
    hub.approve_policy(owner, "setting", "sbir", row["version"], alone="nobody else is here yet")
    now = config.settings(hub)
    assert (now["keywords"], now["programs"], now["max_topics"]) == (["river gauge", "flood"], ["STTR"], 5)
    assert "of every agency that name one of the words it asks for, up to 5." in form()
    page = app.handle("GET", "/settings/declared/sbir", at, b"")[2].decode()
    assert page.count("said here") == 3 and "overlay" not in page[page.index('<table class="kv">'):page.index("</table>")]
    for bad in ("0", "201"):
        with pytest.raises(Invalid, match="from 1 to 200"):
            hub.propose_setting(owner, "sbir", {"max_topics": bad})
    hub.create_record(owner, "Agency", {"name": "River Survey", "identifier": "RS"})
    assert "every agency" not in form()
