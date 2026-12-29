"""What an organization that has said nothing itself starts with when a module is installed: its groups and who may do what (#753)."""

import json
from pathlib import Path

import pytest

from nova import cli, pack as packmod
from nova.hub import Hub, Invalid

ALONE = "nobody else is here yet"
INSTALLER = {"id": "installer", "kind": "installer"}


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    cli.main(["--state", str(tmp_path / "state"), "init", "--name", "Northside Station", "--timezone", "America/Halifax", "--owner", "Olivia Owner"])
    return Hub(tmp_path / "state")


def _install(hub, *modules):
    for m in modules:
        owner = hub.member("olivia-owner")
        hub.approve_module_code(owner, m)
        hub.install_module(owner, m, ALONE)
    return hub.member("olivia-owner")


def _lists(hub, wid):
    return {x["id"]: sorted(x["groups"]) for x in hub.workflow_lists(wid)["exits"] if x["groups"]}


def test_spaces_and_tasks_are_everybody_s_from_the_start(hub):
    owner = _install(hub, "tasks")
    for scheme in ("spaces", "tasks"):
        said = hub.scheme_lists(scheme)
        assert all(said[a] == ["everyone"] for a in ("view", "create", "edit", "move")), scheme
    assert hub.may(owner, "create", "Space") and hub.may(owner, "create", "Task")


def test_one_person_alone_gets_document_control_and_sbir_as_an_overlay_would_give_them(hub):
    owner = _install(hub, "dms", "sbir")
    groups = {r["id"]: r for r in hub.roles()}
    assert set(groups) == {"document-author", "document-controller", "sbir-lead", "sbir-manager", "sbir-sme", "sbir-analyst", "sbir-researcher", "sbir-reviewer"}
    assert sorted(owner["roles"]) == ["document-author", "document-controller", "sbir-lead", "sbir-manager", "sbir-sme"]   # not the agents' groups
    said = json.loads((Path(packmod.__file__).parent.parent / "overlays/openteams/pack.json").read_text())["access"]
    for wid in ("sbir-batch", "sbir-solicitation", "sbir-submission", "sbir-page-changed"):
        assert _lists(hub, wid) == {k: sorted(v) for k, v in said["workflows"][wid]["exits"].items()}, wid
    assert _lists(hub, "dms-document") == {k: ["document-controller"] for k in ("approve", "return", "supersede", "keep")}
    view = hub.scheme_lists("documents")["view"]
    assert sorted(view) == ["everyone", "sbir-analyst", "sbir-reviewer"]   # what dms started with, and the groups SBIR made
    assert all(hub.may(owner, "create", t) for t in ("Document", "Template", "Agency"))
    assert hub.track.verify()["ok"]


def test_what_the_organization_has_said_stays(hub):
    hub.db.roles.insert({"_id": "editors", "id": "editors", "name": "Editors", "description": "", "module": "", "people_only": 0, "agents_only": 0,
                         "made_by": "olivia-owner"})
    hub.db.set_setting("access_local", {"schemes": {"documents": {a: ["editors"] for a in ("view", "create", "edit", "move")}},
                                        "workflows": {"dms-use-template": {"start": ["editors"]}}})
    hub.keep_access_lists()
    _install(hub, "dms")
    said = hub.scheme_lists("documents")
    assert said["view"] == ["editors"]                                    # everyone is not put on a list that is there
    assert said["create"] == ["document-author", "document-controller", "editors"]   # a group that came with the module is
    assert said["delete"] == []                                           # nor is a list begun that the organization left empty
    assert hub.start_groups("dms-use-template") == ["document-author", "editors"]


def test_whoever_installs_it_is_put_in_no_group_while_somebody_else_manages_members(hub):
    with hub.db:
        hub._create_member(INSTALLER, {"id": "sam", "kind": "person", "name": "Sam Second", "roles": []})
        hub.authz.write([("organization:main", "member_admin", "member:sam")])
    assert _install(hub, "dms")["roles"] == []


def test_the_groups_and_the_lists_are_told_before_the_install(hub):
    plan = hub.module_plan("dms")
    assert [x.partition(":")[0] for x in plan["roles"]] == ["Document author", "Document controller"]
    assert ["scheme:documents", "viewer", "group:everyone#member"] in plan["grants_added"]
    _install(hub, "dms")
    plan = hub.module_plan("dms")
    assert plan["roles"] == plan["grants_added"] == []


def test_a_group_of_another_kind_than_the_module_needs_is_refused(hub):
    hub.db.roles.insert({"_id": "sbir-lead", "id": "sbir-lead", "name": "Leads", "description": "", "module": "", "people_only": 0, "agents_only": 0,
                         "made_by": "olivia-owner"})
    _install(hub, "dms")
    with pytest.raises(Invalid, match="another kind"):
        _install(hub, "sbir")


@pytest.mark.parametrize("table", [{"organization": {"policy_owner": ["everyone"]}}, {"schemes": {"tasks": {"read": ["everyone"]}}}, ["everyone"]])
def test_a_module_says_schemes_and_workflows_and_nothing_else(table):
    with pytest.raises(ValueError, match="starts_with"):
        packmod._starts_with(table, "the module matters")
