"""Every approval that takes a second policy owner, held to one rule (issue 121): only the person who holds the ``owner``
relation on the organization approves alone, with a reason. For each control the same story: the owner asks; their plain
approval is refused; so is approving alone by a second policy owner who is not the owner, by the owner's own agent (even one
holding the relation) and by a model acting for the owner; the owner then approves alone, and it is in force, signed, marked, and
listed. A control added later belongs in ``CONTROLS``: ``test_every_way_to_approve_alone_is_walked_here`` says so."""

import inspect
import json
import re

import pytest

from conftest import item_for, M
from frames_registry import TOKEN, Registry
from nova import acting, catalog, frames, mcp, policy, specifications
from nova import module_package as mp
from nova.hub import Denied, Hub, Invalid, member_ref
from test_connector_install import _files, _installed  # an invented connector, installed
from test_module_added import keys, trusting  # noqa: F401 - keys: what its file is signed with
from test_module_kept import _organization, shipped_modules
from test_by_space import two  # noqa: F401 - a yard and a shed, each a space
from test_core_is_neutral import yard  # noqa: F401 - the boatyard, built once
from test_data_location_edits import OPUS, api, org  # noqa: F401 - the boatyard with hosted models and internet
from test_kept_in_a_place import places  # noqa: F401 - what ``two`` is made in
from test_leave_out import modules  # noqa: F401 - the invented yard module
from test_load_order import modules_dir  # noqa: F401 - fixture
from test_module_controls import firm  # noqa: F401 - fixture
from test_not_by_earlier_passes import _barred, _running, memos  # noqa: F401 - memos: a fixture
from test_not_used_here import _yard
from test_own_actions import action
from test_propose_together import nothing_in_force, trio

WHY = "the only director"
WIDGET = 'id = "Widget"\nscheme = "workshop-service"\n[[field]]\nname = "x"\n'


# ------------------------------------------------------------------------------------------------ the controls
# each: who asks -> (approve(actor, **alone), in_force(), the action of the event that says it was approved)
def _versioned(hub, kind, did, version, approve=None):
    return (approve or (lambda actor, **kw: hub.approve(actor, kind, did, version, **kw)),
            lambda: (hub._active_row(kind, did) or {}).get("version") == version, f"{kind}.approved")


def groups(hub, who):
    hub.set_roles(M(hub, who), "liam", ["workshop-director"])
    return (lambda actor, **kw: hub.approve_roles(actor, "liam", **kw),
            lambda: hub.is_policy_owner(M(hub, "liam")), "member.roles_changed")


def switch_off(hub, who):
    hub.request_switch_off(M(hub, who), "liam", "left the yard")
    return (lambda actor, **kw: hub.approve_switch_off(actor, "liam", **kw),
            lambda: hub.member("liam")["status"] == "disabled", "member.disabled")


def profile(hub, who):
    agent = hub.members("agent")[0]["id"]
    hub.authz.write([("group:workshop-manager", "member", member_ref(who))])   # a member admin proposes what an agent may do
    v = hub.propose_agent_profile(M(hub, who), agent, {"max_risk": "high"})["version"]
    return (lambda actor, **kw: hub.approve_agent_profile(actor, agent, v, **kw),
            lambda: hub.member(agent)["profile"]["max_risk"] == "high", "agent.profile_approved")


def mcp_access(hub, who):
    mcp.ask_access(hub, M(hub, who), "organization", roles=["workshop-front-desk"], reason="front desk", acknowledged=True)
    return (lambda actor, **kw: mcp.approve_access(hub, actor, "organization", **kw),
            lambda: any(e["action"] == "mcp.enabled" for e in hub.track.list(limit=20)), "mcp.enabled")


def record_type(hub, who):
    return _versioned(hub, "type", "Widget", hub.propose("type", M(hub, who), WIDGET)["version"])


def skill(hub, who):
    sid = "workshop-intake-review"
    doc = json.loads(hub._active_row("skill", sid)["source"])
    doc["title"] = "Review the paperwork"
    return _versioned(hub, "skill", sid, hub.propose("skill", M(hub, who), json.dumps(doc), "retitled")["version"])


def workflow(hub, who):
    wid = "workshop-new-customer-intake"
    doc = json.loads(hub._active_row("workflow", wid)["source"])
    doc["title"] = "Take a customer on"
    v = hub.propose_workflow(M(hub, who), json.dumps(doc), "retitled")["version"]
    return _versioned(hub, "workflow", wid, v, lambda actor, **kw: hub.approve_workflow(actor, wid, v, **kw))


def block(hub, who):
    bid = "workshop-missed-appointment-fee"
    doc = json.loads(hub._active_row("block", bid)["source"])
    doc["title"] = "Fee for a missed appointment"
    v = hub.propose_block(M(hub, who), json.dumps(doc), "retitled")["version"]
    return _versioned(hub, "block", bid, v, lambda actor, **kw: hub.approve_block(actor, bid, v, **kw))


def own_action(hub, who):
    v = hub.propose_action(M(hub, who), action(), "tidy it")["version"]
    return _versioned(hub, "action", "tidy-note", v, lambda actor, **kw: hub.approve_action(actor, "tidy-note", v, **kw))


def together(hub, who):
    tid = hub.propose_together(M(hub, who), trio(), "to lend tools")["together"]
    return (lambda actor, **kw: hub.approve_together(actor, tid, **kw), lambda: not nothing_in_force(hub), "type.approved")


def retirement(hub, who):
    hub.approve(M(hub, "amara"), "type", "Widget", hub.propose("type", M(hub, "rana"), WIDGET)["version"])
    hub.retire(M(hub, who), "type", "Widget")
    return (lambda actor, **kw: hub.approve_retirement(actor, "type", "Widget", **kw),
            lambda: hub.record_type("Widget") is None, "type.retired")


def setting(hub, who):
    row = hub.propose_setting(M(hub, who), "jurisdiction", {"value": "Nova Scotia"})
    return (lambda actor, **kw: hub.approve_policy(actor, "setting", "jurisdiction", row["version"], **kw),
            lambda: hub.organization.get("jurisdiction") == "Nova Scotia", "policy.approved")


def access_list(hub, who):
    wid = "workshop-new-customer-intake"
    row = hub.propose_access(M(hub, who), ("workflow", wid), {"start": ["workshop-technician"]})
    return (lambda actor, **kw: hub.approve_policy(actor, "access", row["key"], row["version"], **kw),
            lambda: hub.policy_pending("access", row["key"]) is None, "policy.approved")


def sign_in_groups(hub, who):
    row = hub.propose_sign_in_groups(M(hub, who), {"ops": ["workshop-director"]})
    return (lambda actor, **kw: hub.approve_policy(actor, "sign_in", row["key"], row["version"], **kw),
            lambda: hub.sign_in_map() == {"ops": ["workshop-director"]}, "policy.approved")


def new_group(hub, who):
    row = hub.propose_group(M(hub, who), "Night shift", people=["liam"])
    return (lambda actor, **kw: hub.approve_policy(actor, "group", row["key"], row["version"], **kw),
            lambda: "night-shift" in M(hub, "liam")["roles"], "policy.approved")


def group_chat(hub, who):
    """Whether chats may act with a group for people only (``Hub.propose_group_chat``)."""
    hub.db.roles.insert({"_id": "night-shift", "id": "night-shift", "name": "Night shift", "description": "", "module": "",
                         "people_only": 1, "agents_only": 0, "made_by": who})
    row = hub.propose_group_chat(M(hub, who), "night-shift", True)
    return (lambda actor, **kw: hub.approve_policy(actor, "group_chat", row["key"], row["version"], **kw),
            lambda: not hub.role_shut_to_chat("night-shift"), "policy.approved")


def drawing(hub, who):
    """A record a power signs into force (``Hub.approve_record``): the code of a drawing."""
    from test_drawings import Wall
    wall = Wall(hub)
    ref = wall.drawing(by=who)
    wall.move(ref, "review", who)
    return (lambda actor, **kw: hub.approve_record(actor, ref, "in-force", **kw),
            lambda: hub.records.read(*ref.split("/"))["status"] == "in-force", "record.signed")


def setup_code(hub, who):
    """A code for somebody who manages members (``nova/credentials.py``)."""
    hub.add_member(M(hub, "rana"), {"id": "tess", "name": "Tess Martin", "roles": []})
    hub.authz.write([("organization:main", "member_admin", member_ref(x)) for x in ("tess", who)])
    hub.issue_setup_code(M(hub, who), "tess")
    version = hub.policy_pending("code", "tess")["version"]
    return (lambda actor, **kw: hub.approve_policy(actor, "code", "tess", version, **kw),
            lambda: hub.db.setup_codes.find_one({"member": "tess"})["approved_by"] is not None, "policy.approved")


CONTROLS = [groups, switch_off, profile, mcp_access, record_type, skill, workflow, block, own_action, together, retirement,
            setting, access_list, sign_in_groups, new_group, group_chat, drawing, setup_code]


# ------------------------------------------------------------------------------------------------ the one story
def _story(hub, control, owner="rana", other="amara", waits=True):
    """The whole rule on one control, asked for by the owner. ``other``: a policy owner by their group, and by it only."""
    boss = M(hub, owner)
    hub.authz.delete([("organization:main", "owner", member_ref(other))])   # (some of the organizations here have two owners)
    assert hub.is_policy_owner(M(hub, other)) and not hub.is_organization_owner(M(hub, other))
    approve, in_force, said = control(hub, owner)

    def refused(actor, words="", **kw):
        with pytest.raises(Denied, match=words):
            approve(actor, **kw)
        assert not in_force()

    refused(boss)                                                              # the two-person rule stands
    refused(boss, alone="  ")                                                  # and no reason is no way round it
    refused(M(hub, other), "only the organization's owner", alone=WHY)         # a policy owner, not the owner
    agent = hub.members("agent")[0]["id"]
    hub.db.members.set(agent, {"sponsor": owner})
    for holds_it in (False, True):                                             # the owner's own agent, whatever it holds
        if holds_it:
            hub.authz.write([("organization:main", "owner", member_ref(agent))])
        refused(M(hub, agent))
        refused(M(hub, agent), alone=WHY)
    hub.authz.delete([("organization:main", "owner", member_ref(agent))])
    with acting.acting_for(hub, boss, "a-chat") as held:                       # a model acting for the owner
        refused(held, alone=WHY)
        refused(boss, alone=WHY)                                               # nor with the row read before it did
    if waits:
        (mine,) = hub.waiting_approvals(boss, alone=True)
        assert mine["alone"] is True and mine["by"] == owner and mine["href"].startswith("/")
        assert not hub.waiting_approvals(boss) and hub.waiting_approvals(M(hub, other), alone=True) == []
        assert [w["href"] for w in hub.waiting_approvals(M(hub, other))] == [mine["href"]]   # the other's plain list has it
    seen = hub.track.head()["seq"]
    approve(boss, alone=f" {WHY}\n")
    assert in_force()
    done = [e for e in hub.track.list(limit=200) if e["seq"] > seen and e["data"].get("alone") and e.get("signature")]
    assert done and all((e["actor"], e["data"]["alone"], e["data"]["alone_reason"]) == (owner, "owner", WHY) for e in done)
    assert said in {e["action"] for e in done}
    assert all("approved alone, as the organization's owner" in e["data"]["signed"]["meaning"] for e in done)
    assert {a["seq"] for a in hub.approved_alone()} == {e["seq"] for e in done}   # each once, in the list people read
    assert not waits or not hub.waiting_approvals(boss, alone=True)
    assert hub.track.verify()["ok"]


@pytest.mark.parametrize("control", CONTROLS)
def test_only_the_owner_approves_alone_what_they_asked_for(hub, control, monkeypatch):
    _story(hub, control)


@pytest.mark.parametrize("control", CONTROLS)
def test_a_second_policy_owner_never_approves_alone_what_they_asked_for_and_the_owner_does_so_plainly(hub, control, monkeypatch):
    amara, rana = M(hub, "amara"), M(hub, "rana")
    approve, in_force, said = control(hub, "amara")
    for kw in ({}, {"alone": WHY}):
        with pytest.raises(Denied):
            approve(amara, **kw)
        assert not in_force()
    assert hub.waiting_approvals(amara) == [] == hub.waiting_approvals(amara, alone=True)
    assert hub.waiting_approvals(rana, alone=True) == [] and len(hub.waiting_approvals(rana)) == 1
    approve(rana)                                                               # a second person: nothing is marked
    assert in_force() and hub.approved_alone() == []


# ------------------------------------------------------------------------- the controls other organizations have
def test_a_hosted_model_and_an_internet_address(org):  # noqa: F811
    hub, _ = org

    def policy_change(kind, ask):
        def control(h, who):
            row = ask(M(h, who))
            return (lambda actor, **kw: h.approve_policy(actor, kind, row["key"], row["version"], **kw),
                    lambda: h.policy_pending(kind, row["key"]) is None, "policy.approved")
        return control

    _story(hub, policy_change("hosted", lambda me: hub.propose_hosted(me, "scout-agent", OPUS, stop=True)), "una", "finn")
    more = hub.propose_internet(M(hub, "una"), add=["pypi.org"])
    with pytest.raises(Denied, match="only the organization's owner"):
        hub.approve_policy(M(hub, "finn"), "internet", more["key"], more["version"], alone=WHY)
    hub.approve_policy(M(hub, "una"), "internet", more["key"], more["version"], alone=WHY)
    assert "pypi.org" in hub.pack.internet["allow_domains"] and len(hub.approved_alone()) == 2


def test_taking_the_overlays_version_of_what_was_changed_here(org):  # noqa: F811
    import defs
    hub, root = org
    una, finn = M(hub, "una"), M(hub, "finn")
    row = hub.propose_hosted(una, "scout-agent", OPUS, stop=True)
    hub.approve_policy(finn, "hosted", row["key"], row["version"])

    def upgrade(d):
        d["models"]["hosted"][0]["files"] = True
        d["organization"]["version"] = "2"
    defs.edit(root / "pack", upgrade)
    hub.review_pack(finn)
    hub.upgrade_pack(una)

    def control(h, who):
        (row,) = h.policy_waiting("overlay")
        assert row["author"] == who
        return (lambda actor, **kw: h.approve_policy(actor, "overlay", row["key"], row["version"], **kw),
                lambda: OPUS in h.hosted_models("scout-agent"), "policy.approved")
    _story(hub, control, "una", "finn")


def test_the_frames_every_agent_is_given_and_the_owner_reads_them_first(yard, monkeypatch):  # noqa: F811
    hub, registry = yard[0], Registry()
    monkeypatch.setenv(frames.URL_ENV, registry.url)
    monkeypatch.setenv(frames.TOKEN_ENV, TOKEN)
    monkeypatch.delenv(frames.TOKEN_FILE_ENV, raising=False)
    registry.publish("house-words", "1", "## Terminology\n\n- **berth**: a place at the dock\n")

    def control(h, who):
        row = h.propose_frames(M(h, who), ["house-words@1"])
        read = [f["sha256"] for f in row["payload"]["frames"]]
        with pytest.raises(Invalid, match="read the text of house-words"):   # alone is no way round reading it
            h.approve_policy(M(h, who), "frames", "everyone", row["version"], alone=WHY)
        return (lambda actor, **kw: h.approve_policy(actor, "frames", "everyone", row["version"], frames_read=read, **kw),
                lambda: bool(h.frames_for_all()), "policy.approved")
    try:
        _story(hub, control, "una", "finn")
    finally:
        registry.stop()


@pytest.mark.parametrize("at", ["a space", "records in no space"])
def test_which_permission_specification_is_followed(two, at):  # noqa: F811
    from nova.space_choice import KIND, ORGANIZATION
    hub, yard, shed = two
    ref, to = yard if at == "a space" else ORGANIZATION, hub.permissions_followed(shed)
    want = to   # the lists that hold there afterwards
    if at == "a space":   # which names a space specification: the one the other space names
        to = specifications.named(hub.record_type("Space"), hub.records.read(*shed.split("/")), specifications.SPACE)

    def control(h, who):
        row = h.propose_space_permissions(M(h, who), ref, to)
        return (lambda actor, **kw: h.approve_policy(actor, KIND, ref, row["version"], **kw),
                lambda: h.permissions_followed(ref) == want, "policy.approved")
    _story(hub, control)


def test_not_using_a_workflow_here(tmp_path, modules):  # noqa: F811
    _, _, hub = _yard(tmp_path, members=[{"id": "helper-agent", "name": "Helper agent", "kind": "agent", "sponsor": "lee",
                                         "groups": []}])

    def control(h, who):
        h.propose_leave_out(M(h, who), "workflow", "yard-survey", "paper")
        return (lambda actor, **kw: h.approve_leave_out(actor, "workflow", "yard-survey", **kw),
                lambda: h._active_row("workflow", "yard-survey") is None, "workflow.left_out")
    _story(hub, control, "lee", "kai")


def test_removing_a_module(firm):  # noqa: F811
    firm.add_member(M(firm, "lee"), {"id": "helper-agent", "name": "Helper agent", "kind": "agent", "sponsor": "kai",
                                     "roles": []})

    def control(h, who):
        h.uninstall_module(M(h, who), "alpha", "not used")
        return (lambda actor, **kw: h.approve_module_removal(actor, "alpha", **kw),
                lambda: "alpha" not in h.installed_modules(), "module.removed")
    _story(firm, control, "lee", "kai")


def test_a_connectors_new_settings(tmp_path, keys, monkeypatch):  # noqa: F811
    trusting(keys, tmp_path, monkeypatch)
    _, hub = _organization(tmp_path, shipped_modules(tmp_path, monkeypatch))
    _installed(hub, mp.build(_files(tmp_path / "made"), key=keys["acme"].file, publisher="acme")[1])
    hub.authz.write([("organization:main", "owner", member_ref("lee"))])
    hub.add_member(M(hub, "lee"), {"id": "helper-agent", "name": "Helper agent", "kind": "agent", "sponsor": "kai",
                                   "roles": []})
    new = "https://halifax.example.org"

    def control(h, who):
        boss = M(h, who)
        with acting.acting_for(h, boss, "a-chat") as held:   # a model neither asks for one nor takes one back
            for actor in (held, boss, M(h, "helper-agent")):
                with pytest.raises(Denied):
                    h.set_connector_settings(actor, "relay", {"server": new})
        h.set_connector_settings(boss, "relay", {"server": new})
        with acting.acting_for(h, boss, "a-chat") as held:
            for actor in (held, boss, M(h, "helper-agent")):
                with pytest.raises(Denied):
                    h.withdraw_connector_settings(actor, "relay")
        with acting.acting_for(h, M(h, "kai"), "a-chat") as held:   # nor does a model approve for a second policy owner
            with pytest.raises(Denied):
                h.approve_connector_settings(held, "relay")
        (other,) = [w for w in h.waiting_approvals(M(h, "kai"))]
        assert "relay connector" in other["what"] and "halifax" not in json.dumps(other)
        return (lambda actor, **kw: h.approve_connector_settings(actor, "relay", **kw),
                lambda: h.connector_values("relay") == {"server": new}, "module.settings_changed")
    _story(hub, control, "lee", "kai")
    (done,) = [e for e in hub.track.list(limit=50) if e["action"] == "module.settings_changed" and e.get("signature")]
    assert done["data"]["signed"]["settings"] == {"server": new}
    assert "I approve the settings of the relay connector" in done["data"]["signed"]["meaning"]


# --------------------------------------------------------------- what is not governance: the guards of a record
def _made_owner(hub, mid):
    hub.authz.write([("organization:main", "owner", member_ref(mid))])
    assert hub._owner_alone(M(hub, mid), WHY)["alone"] == "owner"   # they may approve a governance change alone
    return M(hub, mid)


def test_only_by_holds_for_the_owner_as_for_anyone(hub):
    import test_only_by
    boss, ref = _made_owner(hub, "jo"), test_only_by._folder(hub)
    for how in (lambda: hub.move_record(boss, ref, "filed"), lambda: hub.update_record(boss, ref, {"status": "filed"})):
        with pytest.raises(Denied, match="only the owner or the Technician group may move it"):   # (the record's own owner)
            how()


def test_change_by_holds_for_the_owner_as_for_anyone(hub):
    import test_change_by
    boss, ref = _made_owner(hub, "jo"), test_change_by._folder(hub)
    with pytest.raises(Denied, match="Sharers: only the owner or a technician may change it"):
        hub.update_record(boss, ref, {"sharers": ["jo", "liam"]})


def test_not_by_holds_for_the_owner_and_a_signed_exit_takes_no_reason_to_go_alone(memos):  # noqa: F811
    hub = memos
    boss = _made_owner(hub, "ana")
    ref = f"Memo/{hub.create_record(M(hub, 'amara'), 'Memo', {'title': 'Safety round'})['id']}"
    write = item_for(hub, _running(hub, ref), "write")
    hub.engine.claim(boss, write)
    hub.engine.complete(boss, write, {"note": "the owner's words"})
    gate = item_for(hub, _running(hub, ref), "approve")
    assert _barred(hub, ref, "approve", "ana") == "whoever did 'Write it' does not also do this"
    with pytest.raises(Denied, match="does not also do this"):
        hub.engine.claim(boss, gate)
    with pytest.raises(Denied):
        hub.engine.decide(boss, gate, "approved")
    assert hub.records.read(*ref.split("/", 1))["status"] == "review"
    for part in (type(hub.engine), type(hub.records)):   # no work, decision or move is told "alone"
        assert [n for n, f in inspect.getmembers(part, inspect.isfunction) if "alone" in inspect.signature(f).parameters] == []
    assert "alone" not in inspect.signature(hub.sign_record).parameters
    assert "alone" not in inspect.signature(hub.move_record).parameters


# ------------------------------------------------------------------------------------------------ none left out
def test_every_way_to_approve_alone_is_walked_here():
    """Whatever takes ``alone`` is one of these: a new one is added to this list, and to the controls above (code put into force
    after a review, ``_review_alone``, is walked in test_owner_alone, test_connectors, test_overlay_scripts,
    test_overlay_replace and test_module_controls; Setup's own workflow put back, ``restore_setup_flow``, in test_setup_flow)."""
    named = {n for of in (Hub, catalog, mcp) for n, f in inspect.getmembers(of, callable)
             if inspect.isroutine(f) and "alone" in inspect.signature(f).parameters and not n.startswith("_")}
    assert named == {"approve", "approve_action", "approve_agent_profile", "approve_block", "approve_leave_out",
                     "approve_module_removal", "approve_policy", "approve_retirement", "approve_roles", "approve_switch_off",
                     "upgrade_all_that_waits", "not_reviewed",   # (all that waits in one step: test_upgrade_waiting)
                     "approve_connector_settings",
                     "approve_together", "approve_workflow", "approve_access", "approve_record",
                     "install_connector", "install_module", "upgrade_connector", "upgrade_module", "upgrade_overlay", "upgrade_pack",
                     "waiting_approvals", "leave_out_waiting"}
    assert set(policy.KINDS) == {"setting", "hosted", "internet", "overlay", "access", "frames", "sign_in", "group",
                                 "group_chat", "space_permissions", "code"}
    approves = {n for n, _ in inspect.getmembers(Hub, callable) if re.match(r"approve(_|$)", n)} - {"approve_refusal"}   # (it only says why not)
    plain = approves - named
    assert plain == {"approve_module_code", "approve_connector_code"}, plain   # reviews: one signature of the two, never both
