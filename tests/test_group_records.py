"""A group is a record: one of the core's ``Group`` base type for each group the organization defines, with its history and
comments, kept in step with the definitions, and its members shown on its page (nova/groups.py). The boatyard is the
organization (una and finn own policy; bo and mel do not)."""

import pytest

from conftest import M
from nova import schema
from nova.groups import GROUP_TYPE
from nova.hub import Denied
from nova.live import live_of
from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)
from test_pack_policy_edits import _group, _scratch


def test_the_core_has_a_group_base_type_and_the_hub_a_type_under_it(yard):  # noqa: F811
    hub, _ = yard
    assert "Group" in schema.bases() and schema.bases()["Group"].abstract
    rt = hub.record_type(GROUP_TYPE)
    assert rt is not None and rt.is_a("Group") and not rt.abstract and rt.label == "Group"


def test_each_group_the_organization_defines_is_one_record_with_its_words(yard):  # noqa: F811
    hub, _ = yard
    roles = {r["id"]: r for r in hub.roles()}
    assert {"yard-lead", "shipwright", "dock-office", "online-desk"} <= set(roles)
    for gid, role in roles.items():
        rec = hub.records.read(GROUP_TYPE, gid)
        assert rec is not None, gid
        assert rec["name"] == role["name"] and (rec.get("description") or "") == (role.get("description") or "")
    assert hub.records.read(GROUP_TYPE, "everyone") is None   # everyone is every person, not a group made here


def test_keeping_the_records_in_step_is_idempotent_and_follows_a_group_that_changes(tmp_path, monkeypatch):
    """A group's words and a new group come with an upgrade of the overlay (groups are the overlay's own, no longer proposed
    under Settings): the records follow."""
    hub, edit = _scratch(tmp_path, monkeypatch)
    assert hub.sync_group_records() == {"made": [], "changed": []}
    seq = hub.track.list(limit=1)[0]["seq"]
    hub.sync_group_records()
    assert hub.track.list(limit=1)[0]["seq"] == seq   # nothing written when nothing changed

    def new_words(doc):
        _group(doc, "shipwright")["description"] = "Does the work on a boat, and signs it off."
        doc["groups"].append({"id": "permit-clerk", "name": "Permit clerk", "description": "Keeps the permits",
                              "people_only": True})
    edit(new_words)
    rec = hub.records.read(GROUP_TYPE, "shipwright")
    assert rec["description"].startswith("Does the work on a boat, and signs") and rec["meta"]["versionId"] == "2"
    clerk = hub.records.read(GROUP_TYPE, "permit-clerk")
    assert clerk["name"] == "Permit clerk" and clerk["people_only"] is True


def test_a_group_nothing_defines_any_more_keeps_its_record_marked_so(yard):  # noqa: F811
    hub, _ = yard
    hub.db.roles.insert({"_id": "old-crew", "id": "old-crew", "name": "Old crew", "description": "", "module": "ghost",
                         "people_only": 0, "made_by": None})
    hub._defs_reset()
    hub.sync_group_records()
    assert hub.records.read(GROUP_TYPE, "old-crew")["retired"] is True
    assert hub.records.read(GROUP_TYPE, "yard-lead").get("retired") in (None, False)


def test_a_group_has_a_history_and_comments_and_nobody_writes_one_by_hand(yard):  # noqa: F811
    hub, _ = yard
    bo, una = M(hub, "bo"), M(hub, "una")
    ref = f"{GROUP_TYPE}/shipwright"
    assert hub.may_read(bo, GROUP_TYPE) and not hub.may_write(una, GROUP_TYPE) and not hub.may_create(una, GROUP_TYPE)
    assert hub.read_record(bo, ref)["name"] == "Shipwright"
    assert [v["version"] for v in hub.record_history(bo, ref)][-1] == 1   # its history is its versions
    comment = live_of(hub).comment(bo, ref, "Should the dock office be in this group too?")
    assert [c["id"] for c in live_of(hub).comments(una, ref)] == [comment["id"]]
    with pytest.raises(Denied):
        hub.update_record(una, ref, {"name": "Shipwrights"})   # not by hand: the definition says it


FORM = {"content-type": "application/x-www-form-urlencoded"}


def _as(mid):
    return {"cookie": f"nova_as={mid}", "sec-fetch-site": "same-origin", **FORM}


def test_a_groups_page_says_who_is_in_it_and_its_history_and_comments_are_the_records(yard):  # noqa: F811
    from nova.web.server import App
    hub, _ = yard
    app = App(hub, dev=True)
    holders = [m["id"] for m in hub.group_members("yard-lead")]
    assert holders and "una" in holders
    code, _, page = app.handle("GET", "/records/UserGroup/yard-lead", _as("mel"), b"")
    assert code == 200 and b"Who is in it" in page and b'href="/records/Member/una"' in page and b"Yard lead" in page
    assert b"What this group may do" not in page          # the page of what it may do is for whoever manages access
    code, _, page = app.handle("GET", "/records/UserGroup/yard-lead", _as("una"), b"")
    assert b"What this group may do" in page and b"/settings/access?by=group" in page
    code, _, hist = app.handle("GET", "/records/UserGroup/yard-lead?tab=history", _as("una"), b"")
    assert code == 200 and b"History" in hist
    code, _, noone = app.handle("GET", "/records/UserGroup/online-desk", _as("una"), b"")
    assert code == 200 and (b"Nobody is in this group yet" in noone or b"online-desk" in noone)


# ------------------------------------------------------------------------------------------ the people page: groups, not roles
def _post(app, mid, path, pairs):
    import urllib.parse
    return app.handle("POST", path, _as(mid), urllib.parse.urlencode(pairs).encode())


def test_the_team_page_and_a_persons_page_say_groups_and_link_each_to_its_page(yard):  # noqa: F811
    from nova.web.server import App
    hub, _ = yard
    app = App(hub, dev=True)
    code, _, team = app.handle("GET", "/team", _as("una"), b"")
    assert code == 200 and b"<th>Groups</th>" in team and b"<h2>Groups</h2>" in team and b"<th>Roles</th>" not in team
    assert b'href="/records/UserGroup/yard-lead"' in team
    code, _, page = app.handle("GET", "/team/bo", _as("mel"), b"")
    assert code == 200 and b'<h2 id="groups">Groups</h2>' in page and b'href="/records/UserGroup/shipwright"' in page
    assert b"Change groups" not in page                       # only whoever manages members changes them
    code, _, page = app.handle("GET", "/team/bo", _as("una"), b"")
    assert b"Change groups" in page and b"Groups Bo Zwicker is in" in page and b"Save groups" in page
    assert b"Roles</h2>" not in page and b"Save roles" not in page


def test_a_member_admin_changes_who_is_in_a_group_and_a_privileged_group_waits_for_a_second_policy_owner(yard):  # noqa: F811
    from nova.web.server import App
    hub, _ = yard
    app = App(hub, dev=True)
    code, _, _ = _post(app, "una", "/team/mel/roles", [("roles", "dock-office"), ("roles", "shipwright")])
    assert code == 303 and sorted(M(hub, "mel")["roles"]) == ["dock-office", "shipwright"]    # an ordinary group: at once
    assert {m["id"] for m in hub.group_members("shipwright")} == {"bo", "mel", "yard-agent"}
    code, _, _ = _post(app, "una", "/team/mel/roles", [("roles", "dock-office"), ("roles", "yard-lead")])
    assert code == 303 and "yard-lead" not in M(hub, "mel")["roles"]                          # it approves changes: waits
    code, _, page = app.handle("GET", "/team/mel", _as("finn"), b"")
    assert b"Waiting for a second policy owner" in page and b"Approve these groups" in page and b"wait for a second" in page
    _post(app, "finn", "/team/mel/approve-roles", [])
    assert "yard-lead" in M(hub, "mel")["roles"] and hub.is_policy_owner(M(hub, "mel"))


def test_a_group_the_lists_make_privileged_waits_for_a_second_policy_owner_too(yard):  # noqa: F811
    from nova.web.server import App
    hub, _ = yard
    app = App(hub, dev=True)
    row = hub.propose_access(M(hub, "una"), ("organization",), {"member_admin": ["yard-lead", "dock-office"]})
    hub.approve_policy(M(hub, "finn"), "access", "organization", row["version"])
    assert "dock-office" in hub.privileged_roles()             # computed from the lists, not from the old grants
    code, _, _ = _post(app, "una", "/team/bo/roles", [("roles", "shipwright"), ("roles", "dock-office")])
    assert code == 303 and "dock-office" not in M(hub, "bo")["roles"] and hub.role_request("bo")
    hub.approve_roles(M(hub, "finn"), "bo")
    assert "dock-office" in M(hub, "bo")["roles"] and hub.can(M(hub, "bo"), "member_admin", "organization:main")
