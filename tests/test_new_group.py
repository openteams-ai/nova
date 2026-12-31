"""A group made in the browser (issue 414): a policy owner proposes it with a name and its people, another approves it, signed
(nova/groups.py ``propose_group``, a policy change of the kind ``group``), and only then is it there. It may do nothing until a list
names it. The boatyard is the organization (una, its owner, and finn own policy; bo and mel do not; yard-agent is an agent)."""

import pytest

from conftest import M, say_access, scheme_write
from nova.hub import Denied, Invalid
from test_access_tabs import _app, _get, _post
from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)
from test_pack_policy_edits import _scratch

PAGE, FORM = "/settings/access?by=group", "/settings/groups/new"


def _propose(hub, who="una", name="Riggers", people=("bo",), **kw):
    return hub.propose_group(M(hub, who), name, "Masts and rigging", people, **kw)


def _approve(hub, row, who="finn", **kw):
    return hub.approve_policy(M(hub, who), "group", row["key"], row["version"], **kw)


def test_a_new_group_waits_for_a_second_policy_owner_and_then_holds_its_people(yard):  # noqa: F811
    hub, _ = yard
    before = hub.authz.read(subject="group:riggers#member")
    row = _propose(hub, people_only=True, note="we rig in house now")
    assert (row["key"], row["status"]) == ("riggers", "proposed") and "riggers" not in hub.group_names()
    assert M(hub, "bo")["roles"] == ["shipwright"]                              # nothing is in force until another approves
    (waiting,) = hub.waiting_approvals(M(hub, "finn"))
    assert waiting["what"] == "A new group, Riggers" and waiting["href"] == PAGE
    with pytest.raises(Denied):
        _approve(hub, row, "una")                                               # not by who proposed it
    _approve(hub, row)
    assert hub.group_name("riggers") == "Riggers" and hub.role_people_only("riggers")
    assert M(hub, "bo")["roles"] == ["riggers", "shipwright"] and [m["id"] for m in hub.group_members("riggers")] == ["bo"]
    assert hub.records.read("UserGroup", "riggers")["name"] == "Riggers"        # its page, as any group's
    assert hub.authz.read(subject="group:riggers#member") == before == []       # and it may do nothing yet
    signed = hub.db.events.find_one({"action": "policy.approved", "subject": "policy:group:riggers"})
    assert signed["actor"] == "finn" and signed["data"]["asked_by"] == "una" and signed["signature"]
    given = hub.db.events.find_one({"action": "member.roles_changed", "data.added": "riggers"})
    assert given["subject"] == "member:bo" and given["data"]["asked_by"] == "una"
    say_access(hub, "berths", {"view": ["riggers"]}, by="una", approver="finn")   # a list may name it, a change of its own
    types = hub.access_of_group("riggers")["types"]
    berth = next(t for t, rt in hub.record_types().items() if rt.data_class == "berths")
    assert types and "riggers" in hub.scheme_viewers(hub.lists_or_none(berth))


@pytest.mark.parametrize("who", ["bo", "mel", "yard-agent"])
def test_whoever_does_not_own_policy_neither_proposes_a_group_nor_approves_one(yard, who):  # noqa: F811
    hub, _ = yard
    for name, people in (("Riggers", ()), ("Shipwright", ("finn",))):     # refused before anything is said of what was asked for
        with pytest.raises(Denied):
            _propose(hub, who, name, people)
    row = _propose(hub, people=())
    with pytest.raises(Denied):
        _approve(hub, row, who)
    assert "riggers" not in hub.group_names() and hub.policy_pending("group", "riggers")
    app = _app(hub)
    if who != "yard-agent":
        assert _get(app, who, FORM)[0] == 403
        assert _post(app, who, FORM, [("name", "Sailmakers")])[0] == 403
        assert _post(app, who, "/settings/policy/approve", [("kind", "group"), ("key", "riggers"), ("version", "1")])[0] == 403
        assert b"New group" not in _get(app, who, "/team")[2]
    assert len(hub.policy_changes("group")) == 1 and "riggers" not in hub.group_names()


def test_a_declined_group_is_not_there_and_leaves_nobody_in_it(yard):  # noqa: F811
    hub, _ = yard
    row = _propose(hub)
    hub.withdraw_policy(M(hub, "finn"), "group", "riggers", row["version"], "not this year")
    with pytest.raises(Invalid, match="only a proposed change"):
        _approve(hub, row)
    assert "riggers" not in hub.group_names() and M(hub, "bo")["roles"] == ["shipwright"]


def test_nobody_proposes_or_approves_a_group_they_are_put_in_themselves(yard):  # noqa: F811
    hub, _ = yard
    for mine in ("una", "finn"):     # whoever approves changes is put in on their own page, by another
        with pytest.raises(Invalid, match="approves changes here"):
            _propose(hub, people=[mine])
    row = _propose(hub, people=["mel"])
    hub.authz.write([("group:yard-lead", "member", "member:mel")])              # they became one since
    for kw in ({}, {"alone": "nobody else is in"}):
        with pytest.raises(Denied):
            _approve(hub, row, "mel", **kw)
    with pytest.raises(Invalid, match="approves changes here"):
        _approve(hub, row)
    assert "riggers" not in hub.group_names()


def test_a_name_taken_a_stranger_and_an_agent_are_refused_and_a_new_id_is_one_nothing_names(yard):  # noqa: F811
    hub, _ = yard
    for name, words in (("", "needs a name"), ("Shipwright", "already"), ("everyone", "already"), ("x" * 81, "80")):
        with pytest.raises(Invalid, match=words):
            _propose(hub, name=name)
    for mid in ("yard-agent", "nobody-here"):
        with pytest.raises(Invalid, match="is not a person who is switched on"):
            _propose(hub, people=[mid])
    # something here still names a group that is gone: a new one of its name takes nothing over from it
    scheme_write(hub, [("scheme:berths", "editor", "group:riggers#member"), ("group:sailmakers", "member", "member:bo")])
    row = _propose(hub)
    assert row["key"] == "riggers-2" and _propose(hub, name="Sailmakers", people=())["key"] == "sailmakers-2"
    _approve(hub, row)
    assert hub.authz.read(subject="group:riggers-2#member") == []
    scheme_write(hub, [("scheme:berths", "editor", "group:sailmakers-2#member")])  # named since it was proposed
    with pytest.raises(Invalid, match="propose this again"):
        hub.approve_policy(M(hub, "finn"), "group", "sailmakers-2", 1)


def test_the_form_proposes_and_the_page_shows_it_to_the_one_who_approves(yard):  # noqa: F811
    hub, _ = yard
    app = _app(hub)
    assert b'href="/settings/groups/new" data-modal>New group</a>' in _get(app, "una", PAGE)[2]
    assert b'href="/settings/groups/new" data-modal>New group</a>' in _get(app, "una", "/team")[2]
    form = _get(app, "una", FORM)[2].decode()
    assert 'value="bo"' in form and 'value="yard-agent"' not in form and 'value="finn"' not in form
    code, _, page = _post(app, "una", FORM, [("name", "Shipwright"), ("people", "bo")])
    assert code == 422 and b"there is a group called Shipwright already" in page and b'value="bo" checked' in page
    code, headers, _ = _post(app, "una", FORM, [("name", "Riggers"), ("description", "Masts"), ("people", "bo"), ("people", "mel")])
    assert code == 303 and headers["Location"] == PAGE + "&done=proposed"
    page = _get(app, "finn", PAGE)[2].decode()
    assert "A new group, Riggers" in page and "Approve and sign" in page and "What it is for: Masts" in page
    code, headers, _ = _post(app, "finn", "/settings/policy/approve", [("kind", "group"), ("key", "riggers"), ("version", "1")])
    assert code == 303 and headers["Location"] == PAGE + "&done=approved"
    page = _get(app, "finn", PAGE)[2].decode()
    assert "Approve and sign" not in page and ">Riggers</a>" in page
    assert sorted(m["id"] for m in hub.group_members("riggers")) == ["bo", "mel"]


def test_an_upgrade_of_the_overlay_leaves_a_group_made_here_as_it_is(tmp_path, monkeypatch):
    hub, edit = _scratch(tmp_path, monkeypatch)
    _approve(hub, _propose(hub))
    row = hub.db.roles.get("riggers")
    edit(lambda doc: doc["groups"][0].update(description="Runs the yard"))
    assert hub.db.roles.get("riggers") == row and M(hub, "bo")["roles"] == ["riggers", "shipwright"]
    assert "riggers" not in hub.undefined_role_ids() and hub.records.read("UserGroup", "riggers")["retired"] is False


@pytest.mark.parametrize("who, people_only, agents_only, said", [
    ("people", True, False, "Only people may be in it"),
    ("agents", False, True, "Only agents and services can be in it"),
    ("", False, False, "may be put in it too")])
def test_the_form_asks_who_can_be_in_it_and_the_group_holds_to_it(yard, who, people_only, agents_only, said):  # noqa: F811
    hub, _ = yard
    app = _app(hub)
    page = _get(app, "una", FORM)[2].decode()
    assert "Only agents can be in it" in page and "Only people can be in it" in page
    assert _post(app, "una", FORM, [("name", "Riggers"), ("who", who)])[0] == 303
    (row,) = hub.policy_changes("group")
    assert said in " ".join(hub._group_words(row)["lines"])
    _approve(hub, row)
    assert (hub.role_people_only("riggers"), hub.role_agents_only("riggers")) == (people_only, agents_only)


def test_a_group_only_agents_can_be_in_starts_with_no_people(yard):  # noqa: F811
    hub, _ = yard
    with pytest.raises(Invalid, match="choose no people"):
        _propose(hub, agents_only=True)
    status, _, body = _post(_app(hub), "una", FORM, [("name", "Riggers"), ("who", "agents"), ("people", "bo")])
    assert status == 422 and b"choose no people" in body and b'value="agents" checked' in body
    assert hub.policy_changes("group") == []
