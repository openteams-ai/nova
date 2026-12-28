"""The organization's owner approves alone the changes to definitions and settings (issue 121, phase 3): a type, workflow and block
version, a setting, a retirement, a leave-out and a module's removal. Each is proposed by the owner, refused plainly to them, and
approved alone with a reason: it is in force and the event carries ``alone`` and is signed. Another policy owner is refused with
``alone``; an owner's sponsored agent's proposal is approved alone too."""

import json

import pytest

from conftest import M
from nova.hub import Denied

WIDGET = 'id = "Widget"\nscheme = "workshop-service"\n[[field]]\nname = "x"\n'

def newest(hub, action):
    return next(e for e in hub.track.list(limit=500) if e["action"] == action)


def is_alone(ev, words="approved alone"):
    return (ev["data"]["alone"] == "owner" and ev["data"]["alone_reason"] == "the only director"
            and words in ev["data"]["signed"]["meaning"])


def type_(hub, who):
    p = hub.propose("type", who, WIDGET)
    return (lambda actor, **kw: hub.approve(actor, "type", "Widget", p["version"], **kw)), lambda: hub.record_type("Widget"), "type.approved"


def workflow(hub, who):
    row = hub.db.workflow_versions.find_one({"workflow_id": "workshop-new-customer-intake", "status": "active"})
    doc = json.loads(row["source"])
    doc["title"] = "Changed by the owner alone"
    p = hub.propose_workflow(who, json.dumps(doc), "retitled")
    return (lambda actor, **kw: hub.approve_workflow(actor, doc["id"], p["version"], **kw),
            lambda: hub._active_row("workflow", doc["id"])["version"] == p["version"], "workflow.approved")


def setting(hub, who):
    row = hub.propose_setting(who, "jurisdiction", {"value": "Nova Scotia"})
    return (lambda actor, **kw: hub.approve_policy(actor, "setting", "jurisdiction", row["version"], **kw),
            lambda: hub.organization.get("jurisdiction") == "Nova Scotia", "policy.approved")


@pytest.mark.parametrize("build", [type_, workflow, setting])
def test_the_owner_approves_a_change_they_proposed_alone_and_it_is_in_force_and_signed(hub, build):
    rana = M(hub, "rana")
    approve, in_force, action = build(hub, rana)
    assert not in_force()
    with pytest.raises(Denied, match="does not approve it"):
        approve(rana)
    approve(rana, alone="the only director")
    assert in_force()
    assert is_alone(newest(hub, action))
    assert hub.track.verify()["ok"]


@pytest.mark.parametrize("build", [type_, workflow, setting])
def test_a_policy_owner_who_is_not_the_owner_is_refused_with_alone(hub, build):
    amara = M(hub, "amara")
    approve, in_force, _ = build(hub, amara)
    with pytest.raises(Denied, match="only the organization's owner"):
        approve(amara, alone="the only director")
    assert not in_force()


@pytest.mark.parametrize("build", [type_, workflow, setting])
def test_the_owner_approving_someone_elses_change_is_plain_and_not_marked_alone(hub, build):
    approve, in_force, action = build(hub, M(hub, "amara"))
    approve(M(hub, "rana"), alone="not needed")
    assert in_force() and "alone" not in newest(hub, action)["data"]


def test_a_change_an_agent_the_owner_sponsors_proposed_is_approved_alone_by_the_owner(hub):
    agent = hub.members("agent")[0]
    hub.db.members.set(agent["id"], {"sponsor": "rana"})
    p = hub.propose("type", hub.member(agent["id"]), WIDGET)
    with pytest.raises(Denied, match="sponsor"):
        hub.approve(M(hub, "rana"), "type", "Widget", p["version"])
    hub.approve(M(hub, "rana"), "type", "Widget", p["version"], alone="the only director")
    assert is_alone(newest(hub, "type.approved"))


def test_the_owner_retires_a_definition_they_proposed_alone(hub):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    p = hub.propose("type", rana, WIDGET)
    hub.approve(amara, "type", "Widget", p["version"])
    hub.retire(rana, "type", "Widget")
    with pytest.raises(Denied, match="other than the one who proposed"):
        hub.approve_retirement(rana, "type", "Widget")
    with pytest.raises(Denied, match="only the organization's owner"):
        hub.approve_retirement(amara, "type", "Widget", alone="x")
    hub.approve_retirement(rana, "type", "Widget", alone="the only director")
    assert is_alone(newest(hub, "type.retired"))


# ---------------------------------------------------------------------------------- policy kinds, leave-out, module removal
from test_data_location_edits import OPUS, api, org  # noqa: E402,F401 - the boatyard with hosted models and internet
from test_leave_out import modules  # noqa: E402,F401 - the invented yard module
from test_load_order import modules_dir  # noqa: E402,F401 - fixture
from test_module_controls import firm  # noqa: E402,F401 - fixture
from test_not_used_here import _yard  # noqa: E402


def test_a_hosted_listing_and_an_internet_allowance_are_approved_alone_by_the_owner(org):
    hub, _ = org
    una, mel = M(hub, "una"), M(hub, "mel")
    stop = hub.propose_hosted(una, "scout-agent", OPUS, stop=True)
    more = hub.propose_internet(una, add=["pypi.org"])
    for row, kind in ((stop, "hosted"), (more, "internet")):
        with pytest.raises(Denied, match="does not approve it"):
            hub.approve_policy(una, kind, row["key"], row["version"])
        with pytest.raises(Denied, match="may not approve"):
            hub.approve_policy(mel, kind, row["key"], row["version"], alone="x")   # not even a policy owner
        hub.approve_policy(una, kind, row["key"], row["version"], alone="the only director")
    assert OPUS not in hub.hosted_models("scout-agent") and "pypi.org" in hub.pack.internet["allow_domains"]
    assert [e["data"]["alone_reason"] for e in hub.track.list(limit=100) if e["action"] == "policy.approved"
            and e["data"].get("alone")] == ["the only director"] * 2


def test_the_owner_approves_alone_leaving_a_workflow_out_and_using_it_again(tmp_path, modules):
    root, state, hub = _yard(tmp_path)
    lee = M(hub, "lee")
    hub.propose_leave_out(lee, "workflow", "yard-survey", "paper")
    with pytest.raises(Denied):
        hub.approve_leave_out(lee, "workflow", "yard-survey")
    hub.approve_leave_out(lee, "workflow", "yard-survey", alone="the only director")
    assert hub._active_row("workflow", "yard-survey") is None
    assert is_alone(newest(hub, "workflow.left_out"))


def test_the_owner_approves_alone_removing_a_module_they_asked_to_remove(firm):
    lee = M(firm, "lee")
    firm.uninstall_module(lee, "alpha", "not used")
    with pytest.raises(Denied, match="does not approve it"):
        firm.approve_module_removal(lee, "alpha")
    firm.approve_module_removal(lee, "alpha", alone="the only director")
    assert "alpha" not in firm.installed_modules()
    assert is_alone(newest(firm, "module.removed"))
