"""An overlay upgrade that brings a new workflow using an action its new code adds: the definitions it brings are checked
against what the reviewed code names, not against the older code still in force (which does not have the action)."""

import shutil

import defs
from conftest import M
from nova import pack as packmod
from nova.hub import Hub

JO = {"id": "jo", "name": "Jo Fraser", "groups": ["partner"]}
HELLO = '''id = "hello"
title = "Say hello"
summary = "A workflow whose one step is an action the overlay's new code brings."

[start]
[[start.do]]
id = "greet"
title = "Greet"
action = "office.hello"
'''
NEW_CODE = '''

def act_hello(engine, run, step, params, actor):
    return {"summary": "Hello"}


ACTIONS = {"office.hello": act_hello}
'''


def test_a_pack_upgrade_checks_a_new_workflow_against_the_actions_of_the_reviewed_code(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    copy = tmp_path / "overlays" / "office"
    shutil.copytree("tests/packs/office", copy,
                    ignore=shutil.ignore_patterns("__pycache__"))
    defs.edit(copy / "pack", lambda d: d["members"].append(JO))  # a second policy owner, to review and to upgrade
    state = tmp_path / "state"
    hub = Hub(state, pack=str(copy))
    hub.install(str(copy))
    assert "office.hello" not in hub.pack.actions
    # the overlay's next version: code with a new action, and a workflow that uses it
    code = copy / "scripts" / "standins.py"
    code.write_text(code.read_text() + NEW_CODE)
    (copy / "workflows" / "hello.toml").write_text(HELLO)
    defs.edit(copy / "pack", lambda d: d["access"]["workflows"].update(hello={"start": ["partner"]}))   # who may start it
    hub = Hub(state)
    assert hub.pack_problem is None and "office.hello" not in hub.pack.actions  # the code on disk is not run until upgraded to
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]
    hub.review_pack(M(hub, owners[0]))
    out = hub.upgrade_pack(M(hub, owners[1]))
    assert "workflow hello" in out["added"]
    # this process goes on with the code it started with; the new code runs after the restart
    assert "office.hello" not in hub.pack.actions
    hub = Hub(state)
    assert hub.pack_problem is None and "office.hello" in hub.pack.actions
    assert hub.workflow("hello")[0].steps[0].action == "office.hello"


def test_a_table_the_pack_drops_from_its_organization_settings_is_not_in_force_after_the_upgrade(tmp_path, monkeypatch):
    """Rule: only a pack writes the ``organization`` setting (a policy owner's changes are kept apart and stay on top), so
    a reviewed pack upgrade replaces it: a sub-table removed from ``[organization]`` stops being read, and an owner's
    change to the name is kept."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    copy = tmp_path / "overlays" / "office"
    shutil.copytree("tests/packs/office", copy, ignore=shutil.ignore_patterns("__pycache__"))
    defs.edit(copy / "pack", lambda d: d["members"].append(JO))
    kept = defs.load(copy / "pack")
    defs.edit(copy / "pack", lambda d: d["organization"].update(shop={"open": "yes"}))
    state = tmp_path / "state"
    hub = Hub(state, pack=str(copy))
    hub.install(str(copy))
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]
    assert hub.organization["shop"] == {"open": "yes"}
    hub.set_organization(M(hub, owners[0]), {"name": "Northwind Advisory"})
    defs.write(copy / "pack", kept)  # the next version has no [organization.shop]
    hub = Hub(state)
    assert hub.organization["shop"] == {"open": "yes"}  # in force until a reviewed upgrade
    hub.review_pack(M(hub, owners[0]))
    hub.upgrade_pack(M(hub, owners[1]))
    hub = Hub(state)
    assert "shop" not in hub.organization and "shop" not in hub.db.get_setting("organization")
    assert hub.organization["name"] == "Northwind Advisory"
