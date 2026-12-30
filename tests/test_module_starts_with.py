"""What an organization that has said nothing itself starts with when a module is installed: its groups and who may do what (#753)."""

import pytest

from conftest import M, private_to
from nova import acting, cli, pack as packmod
from nova.hub import Hub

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


def test_a_space_is_made_private_where_everybody_sees_and_makes_spaces_from_the_start(hub):
    """Everyone is on each list of spaces: the limit alone keeps somebody out, also of what is kept there and of changing who is on it."""
    owner = _install(hub, "tasks")
    with hub.db:
        hub._create_member(INSTALLER, {"id": "sam", "kind": "person", "name": "Sam Second", "roles": []})
    space = lambda who, name, **more: "Space/" + hub.create_record(who, "Space", {**hub.space_defaults("Space"), "name": name}, **more)["id"]   # noqa: E731
    with acting.at_a_page(owner):
        shut, open_ = space(owner, "Board papers", limit=["member:olivia-owner"]), space(owner, "Site plans")
    task = "Task/" + hub.create_record(owner, "Task", {"title": "Read the accounts", "owned_by": {"reference": shut}})["id"]
    sam = M(hub, "sam")
    assert private_to(hub, shut) == (["olivia-owner"], []) and private_to(hub, open_) is None
    assert all(hub.may(owner, act, r) for act in ("view", "edit") for r in (shut, task, open_)) and hub.may(sam, "edit", open_)
    assert not [(act, r) for act in ("view", "edit", "limit") for r in (shut, task) if hub.may(sam, act, r)]
    assert [s["name"] for s in hub.search_records(sam, "Space", limit=None) if s["name"] in ("Board papers", "Site plans")] == ["Site plans"]
    with acting.at_a_page(sam):
        assert private_to(hub, space(sam, "Mine alone", limit=["member:sam"])) == (["sam"], [])   # and so may anybody
    assert hub.verify()["problems"] == []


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
    assert _install(hub, "dms")["roles"] == ["agent-sponsor"]   # Nova's own, from the start


def test_the_groups_and_the_lists_are_told_before_the_install(hub):
    plan = hub.module_plan("dms")
    assert [x.partition(":")[0] for x in plan["roles"]] == ["Document author", "Document controller"]
    assert ["scheme:documents", "viewer", "group:everyone#member"] in plan["grants_added"]
    _install(hub, "dms")
    plan = hub.module_plan("dms")
    assert plan["roles"] == plan["grants_added"] == []


@pytest.mark.parametrize("table", [{"organization": {"policy_owner": ["everyone"]}}, {"schemes": {"tasks": {"read": ["everyone"]}}}, ["everyone"]])
def test_a_module_says_schemes_and_workflows_and_nothing_else(table):
    with pytest.raises(ValueError, match="starts_with"):
        packmod._starts_with(table, "the module matters")
