"""Groups that come with a person's sign-in (``nova/sign_in_groups.py``, #516): the list of what each group people are in
where they sign in gives here, proposed and approved by two; a group given, taken away and kept beside one given by hand; the
last policy owner; an agent; a model's call; the pages."""

import json
import re

import pytest

from conftest import M
from nova import pack as packmod
from nova.hub import Denied, Invalid
from nova.integrations import tapas
from nova.sign_in_groups import check_map
from nova.web.server import App
from test_mcp_oidc import app, claims, jwt, provider, rpc  # noqa: F401
from test_owner_alone_pages import sign_in
from test_tapas_auth import ALICE, BOB, Viewer, admit_as, tapas_env, tapas_id  # noqa: F401
from test_web import server  # noqa: F401

DESK, DIRECTOR, MANAGER = "workshop-front-desk", "workshop-director", "workshop-manager"


def approve(hub, given: dict) -> dict:
    """The list ``given`` in force: proposed by one policy owner, approved by another."""
    row = hub.propose_sign_in_groups(M(hub, "rana"), given)
    return hub.approve_policy(M(hub, "liam"), "sign_in", "sign_in_groups", row["version"])


@pytest.fixture
def owners(hub):
    """Two policy owners, Rana and Liam."""
    hub.authz.write([(f"group:{DIRECTOR}", "member", "member:liam")])
    assert hub.is_policy_owner(M(hub, "liam")) and hub.is_policy_owner(M(hub, "rana"))
    return hub


def visit(hub, groups: str, who: str = ALICE) -> dict:
    assert Viewer(App(hub), who=who, **{"x-tapas-groups": groups}).get("/api/me")[0] == 200
    return hub.member_by_tapas(who)


# ------------------------------------------------------------------------------------------------ the list
def test_two_policy_owners_put_the_list_in_force(owners):
    hub = owners
    row = hub.propose_sign_in_groups(M(hub, "rana"), {"/ops": [DESK]}, "the desk is in ops there")
    assert hub.sign_in_map() == {}   # nothing yet
    with pytest.raises(Denied):
        hub.approve_policy(M(hub, "rana"), "sign_in", "sign_in_groups", row["version"])
    with pytest.raises(Denied):
        hub.propose_sign_in_groups(M(hub, "jo"), {"ops": [DESK]})
    assert any(w["href"] == "/settings/sign-in-groups" for w in hub.waiting_approvals(M(hub, "liam")))
    hub.approve_policy(M(hub, "liam"), "sign_in", "sign_in_groups", row["version"])
    assert hub.sign_in_map() == {"ops": [DESK]}
    ev = hub.db.events.find_one({"action": "policy.approved"})
    assert ev["actor"] == "liam" and ev["signature"] and hub.track.verify()["ok"]


@pytest.mark.parametrize("given, words", [
    ({"": [DESK]}, "1 to 150 characters"), ({"x" * 151: [DESK]}, "1 to 150 characters"),
    ({"ops": [DESK], "/ops": [DESK]}, "ops is listed twice"), ({"ops": []}, "which groups here ops gives"),
    ({"ops": ["no-such"]}, "there is no group no-such"), ({"ops": ["everyone"]}, "there is no group everyone"),
    ({}, "nothing to propose"), (["ops"], "name each group")])
def test_a_list_that_cannot_be_is_refused_in_words(owners, given, words):
    with pytest.raises(Invalid, match=words):
        owners.propose_sign_in_groups(M(owners, "rana"), given)


def test_a_group_for_agents_only_comes_with_no_sign_in(owners):
    hub = owners
    approve(hub, {"ops": [DESK]})
    hub.db.roles.set(DESK, {"agents_only": True})
    with pytest.raises(Invalid, match="for agents only"):
        hub.propose_sign_in_groups(M(hub, "rana"), {"crew": [DESK]})
    alice = hub.join_from_sign_in(tapas.Viewer(ALICE, name="Alice Example"))
    assert hub.follow_sign_in_groups(alice, ["ops"])["roles"] == []   # nor by a list approved before it was


def test_what_approving_does_is_said_in_words(owners):
    hub = owners
    approve(hub, {"ops": [DESK], "crew": [DESK]})
    row = hub.propose_sign_in_groups(M(hub, "rana"), {"ops": [DESK, DIRECTOR]})
    said = " ".join(hub.policy_words(row)["lines"])
    desk, director = hub.role(DESK)["name"], hub.role(DIRECTOR)["name"]
    assert f"Whoever is in ops where they sign in is given {director}, {desk} (now {desk})." in said
    assert f"crew gives nothing any more (it gives {desk})" in said
    assert f"{director} approves changes here or manages members: whoever runs the sign-in decides who that is" in said


def test_an_overlay_may_bring_a_list_and_a_wrong_one_is_refused():
    assert check_map({"/ops": ["b", "a", "a"]}) == {"ops": ["a", "b"]} and check_map(None) == {}
    assert "sign_in_groups" in packmod.CORE_ORGANIZATION_KEYS
    with pytest.raises(ValueError, match="organization.sign_in_groups: say which groups here ops gives"):
        check_map({"ops": "a"}, "organization.sign_in_groups")


# ------------------------------------------------------------------------------------------------ what a visit gives
def test_a_group_comes_and_goes_with_the_sign_in(owners, tapas_env):
    hub = owners
    approve(hub, {"/ops": [DESK]})
    alice = visit(hub, "staff,%2Fops")
    assert alice["roles"] == [DESK] and alice["sign_in"] == {"groups": ["ops", "staff"], "gave": [DESK]}
    (ev,) = hub.db.events.find({"action": "member.roles_changed", "subject": f"member:{alice['id']}"})
    assert ev["actor"] == "hub" and ev["data"] == {"added": [DESK], "removed": [], "by": "their sign-in",
                                                   "sign_in_groups": ["ops", "staff"]}
    visit(hub, "%2Fops,staff")   # the same groups: nothing is written
    assert hub.db.events.count({"action": "member.roles_changed"}) == 1
    assert visit(hub, "staff")["roles"] == []   # they left it there
    assert visit(hub, "ops")["roles"] == [DESK] and hub.track.verify()["ok"]   # by its name alone it is the same group


def test_the_request_that_takes_a_group_away_is_answered_without_it(owners, tapas_env):
    hub = owners
    approve(hub, {"ops": [DESK]})
    app, alice = App(hub), visit(hub, "ops")["id"]
    for groups, holds in (("staff", False), ("ops", True), ("staff", False)):   # (one app: what it kept from the visit before is there)
        page = Viewer(app, **{"x-tapas-groups": groups}).get(f"/team/{alice}")[1]
        said = page.split('<h2 id="groups">')[1].split("</p>")[0]
        assert (DESK in said) is holds, (groups, said)
        assert json.loads(Viewer(app, **{"x-tapas-groups": groups}).get("/api/me")[1])["roles"] == ([DESK] if holds else [])


def test_a_group_nobody_listed_gives_nothing(owners, tapas_env):
    approve(owners, {"ops": [DESK]})
    assert visit(owners, "staff,op,ops2,OPS,x%2Fops,workshop-director")["roles"] == []


def test_a_group_given_by_hand_stays_when_the_sign_in_no_longer_gives_it(owners, tapas_env):
    hub = owners
    alice = visit(hub, "ops")
    hub.set_roles(M(hub, "rana"), alice["id"], [DESK])
    hub.approve_roles(M(hub, "liam"), alice["id"])
    approve(hub, {"ops": [DESK]})
    assert visit(hub, "ops")["sign_in"]["gave"] == []   # they had it already
    assert visit(hub, "staff")["roles"] == [DESK]


def test_two_groups_there_may_give_the_same_one_here(owners, tapas_env):
    hub = owners
    approve(hub, {"ops": [DESK], "crew": [DESK]})
    assert visit(hub, "ops,crew")["roles"] == [DESK]
    assert visit(hub, "crew")["roles"] == [DESK] and visit(hub, "")["roles"] == []


def test_a_smaller_list_takes_away_at_once_and_a_larger_one_gives_at_the_next_visit(owners, tapas_env):
    hub = owners
    approve(hub, {"ops": [DESK]})
    alice = visit(hub, "ops,crew")
    approve(hub, {"crew": [DIRECTOR]})
    assert hub.member(alice["id"])["roles"] == []   # at once, and no more than that
    assert visit(hub, "ops,crew")["roles"] == [DIRECTOR]


def test_the_last_policy_owner_is_kept_and_the_reason_is_told(owners, tapas_env):
    hub = owners
    approve(hub, {"boss": [DIRECTOR]})
    alice = visit(hub, "boss")
    assert hub.is_policy_owner(alice)
    for mid in ("rana", "liam"):   # nobody else is left
        hub.db.members.set(mid, {"status": "disabled"})
    kept = visit(hub, "staff")
    assert kept["roles"] == [DIRECTOR] and kept["sign_in"]["kept"] == [DIRECTOR]
    visit(hub, "staff")
    (ev,) = hub.db.events.find({"action": "member.sign_in_group_kept"})   # said once
    assert ev["subject"] == f"member:{alice['id']}" and ev["data"]["kept"] == [DIRECTOR]
    assert "nobody left to approve" in ev["data"]["why"]
    page = Viewer(App(hub), **{"x-tapas-groups": "staff"}).get(f"/team/{alice['id']}")[1]
    assert "kept: the organization needs someone in it" in page
    for mid in ("rana", "liam"):   # others are there again: it goes
        hub.db.members.set(mid, {"status": "active"})
    gone = visit(hub, "staff")
    assert gone["roles"] == [] and "kept" not in gone["sign_in"] and hub.track.verify()["ok"]


def test_an_agent_and_someone_switched_off_get_nothing(owners, tapas_env):
    hub = owners
    approve(hub, {"ops": [DESK]})
    agent = hub.members("agent")[0]
    assert hub.follow_sign_in_groups(agent, ["ops"])["roles"] == agent["roles"] and "sign_in" not in hub.member(agent["id"])
    alice = visit(hub, "staff")
    hub.set_status(M(hub, "rana"), alice["id"], "disabled", "left")
    assert hub.follow_sign_in_groups(hub.member(alice["id"]), ["ops"])["roles"] == []


def test_a_group_that_was_kept_and_is_given_again_is_kept_no_more(owners, tapas_env):
    hub = owners
    approve(hub, {"boss": [DIRECTOR]})
    visit(hub, "boss")
    for status in ("disabled", "active"):
        for mid in ("rana", "liam"):
            hub.db.members.set(mid, {"status": status})
        if status == "disabled":
            assert visit(hub, "staff")["sign_in"]["kept"] == [DIRECTOR]
    approve(hub, {"staff": [DIRECTOR]})
    alice = hub.member_by_tapas(ALICE)
    assert alice["roles"] == [DIRECTOR] and alice["sign_in"] == {"groups": ["staff"], "gave": [DIRECTOR]}


# ------------------------------------------------------------------------------------------------ beside changes by hand
def test_a_group_from_the_sign_in_is_not_taken_away_by_hand(owners, tapas_env):
    hub, rana = owners, M(owners, "rana")
    approve(hub, {"ops": [DESK]})
    alice = visit(hub, "ops")
    with pytest.raises(Invalid, match="came with Alice Example's sign-in"):
        hub.set_roles(rana, alice["id"], [])
    assert hub.member(alice["id"])["roles"] == [DESK]


def test_a_request_approved_later_neither_undoes_nor_keeps_what_the_sign_in_gives(owners, tapas_env):
    hub, rana = owners, M(owners, "rana")
    approve(hub, {"ops": [DESK]})
    alice = visit(hub, "ops")["id"]
    hub.set_roles(rana, alice, [DESK, DIRECTOR])   # waits for Liam
    visit(hub, "staff")   # meanwhile they left ops
    hub.approve_roles(M(hub, "liam"), alice)
    assert hub.member(alice)["roles"] == [DIRECTOR]
    bob = visit(hub, "staff", who=BOB)["id"]
    hub.set_roles(rana, bob, [DIRECTOR])
    visit(hub, "ops", who=BOB)   # meanwhile they joined it
    hub.approve_roles(M(hub, "liam"), bob)
    assert hub.member(bob)["roles"] == sorted([DIRECTOR, DESK])


# ------------------------------------------------------------------------------------------------ a model's call
def test_a_token_for_a_model_takes_away_and_never_gives(owners, tapas_env):
    hub = owners
    approve(hub, {"/ops/desk": [DESK], "boss": [DIRECTOR]})
    alice = visit(hub, "%2Fops%2Fdesk")
    follow = lambda groups: hub.follow_token_groups(hub.member(alice["id"]), {"groups": groups})["roles"]  # noqa: E731
    assert follow(["/ops/desk", "boss"]) == [DESK]   # no more than they had
    assert follow(["desk", "boss"]) == [DESK]   # a client whose tokens name a group by its name alone
    assert hub.follow_token_groups(hub.member(alice["id"]), {})["roles"] == [DESK]   # a token that says nothing of groups
    assert follow(["/desk"]) == []   # another group, at the top there


def test_a_call_over_mcp_follows_the_token(owners, app):  # noqa: F811
    hub = owners
    approve(hub, {"ops": [MANAGER], "boss": [DIRECTOR]})
    hub.follow_sign_in_groups(M(hub, "jo"), ["ops"])
    held = set(hub.member("jo")["roles"])
    assert hub.sign_in_gave(hub.member("jo")) == {MANAGER} and DESK in held   # (the desk by hand)
    assert rpc(app, jwt(claims(groups=["/ops", "/boss"])))[0] == 200 and set(hub.member("jo")["roles"]) == held
    assert rpc(app, jwt(claims()))[0] == 200 and set(hub.member("jo")["roles"]) == held
    assert rpc(app, jwt(claims(groups=["/staff"])))[0] == 200
    assert set(hub.member("jo")["roles"]) == held - {MANAGER} and hub.member("jo")["sign_in"]["groups"] == []


# ------------------------------------------------------------------------------------------------ the pages
@pytest.fixture
def admin(owners, tapas_env):
    who = tapas_id("rana", "sub-rana")
    admit_as(owners, "rana", who)
    return Viewer(App(owners), who=who, **{"x-tapas-name": "Rana Haddad", "x-tapas-email": "", "x-tapas-groups": ""})


def test_the_list_is_proposed_and_approved_on_its_page(owners, admin):
    hub = owners
    visit(hub, "ops,crew", who=BOB)
    assert "/settings/sign-in-groups" in admin.get("/settings")[1]
    page = admin.get("/settings/sign-in-groups")[1]
    assert "No group gives anything yet" in page and '<option value="crew">' in page   # offered: people are in it there
    form = page.split("Change the list")[1]
    assert form.count('<div class="card stack"') == 1 and '<div class="card stack" data-grid-new="0">' in form   # one to fill in, no more
    assert 'class="none" data-grid="groups" id="setting-sign_in_group"' in form and 'id="setting-sign_in_gives"' in form   # where the search opens
    code, page, _ = admin.post("/settings/sign-in-groups", {"group-0": "ops", "gives-0": [DESK], "group-1": "", "gives-1": [DIRECTOR],
                                                            "group-2": "boss", "gives-2": [DIRECTOR, DESK], "note": "as in ops"})
    assert code == 200 and "Waiting for approval" in page and "Whoever is in boss" in page
    # another proposal replaces the one that waits, so the form starts from that one: no row of it is lost unseen
    form = page.split("Change the list")[1]
    assert "and replaces it" in form and 'value="boss" maxlength' in form and 'value="ops" maxlength' in form
    assert form.count('<div class="card stack"') == 3 and '<div class="card stack" data-grid-new="2">' in form and form.count('id="setting-sign_in_group"') == 1
    liam = Viewer(admin.app, who=tapas_id("liam", "sub-liam"), **{"x-tapas-name": "", "x-tapas-email": "", "x-tapas-groups": ""})
    admit_as(hub, "liam", liam.who)
    version = hub.policy_pending("sign_in", "sign_in_groups")["version"]
    code, _, out = liam.post("/settings/policy/approve", {"kind": "sign_in", "key": "sign_in_groups", "version": version})
    assert code == 303 and "/settings/sign-in-groups?done=approved" in out["Location"]
    assert hub.sign_in_map() == {"boss": sorted([DIRECTOR, DESK]), "ops": [DESK]}
    # what is wrong is said, with what was typed kept
    code, page, _ = admin.post("/settings/sign-in-groups", {"group-0": "ops", "gives-0": [DESK], "group-3": "crew"})   # (the ones between were taken out)
    assert code == 422 and "say which groups here crew gives" in page and 'value="crew" maxlength' in page
    # who is no policy owner reads it, and is offered no form and no names of groups there
    page = Viewer(admin.app, who=BOB).get("/settings/sign-in-groups")[1]
    assert "boss" in page and "Propose the" not in page and "groups-seen" not in page


def test_a_members_page_says_what_came_with_the_sign_in(owners, admin):
    hub = owners
    approve(hub, {"ops": [DESK]})
    alice = visit(hub, "ops")["id"]
    page, desk = admin.get(f"/team/{alice}")[1], hub.role(DESK)["name"]
    assert f"From their sign-in: {desk} (ops)." in page
    box = re.search(rf'<label class="radio multi"><input type="hidden" name="roles" value="{DESK}"><input[^>]*>', page).group(0)
    assert "checked disabled" in box   # shown, sent along, and not changed here
    other = Viewer(admin.app, who=BOB).get(f"/team/{alice}")[1]
    assert "From their sign-in" not in other   # what they are in there is between them and who manages members
    assert "From their sign-in" in Viewer(admin.app, **{"x-tapas-groups": "ops"}).get(f"/team/{alice}")[1]


def test_without_a_gateway_the_page_is_in_no_menu_and_only_decides_what_waits(hub, server):  # noqa: F811
    """A database that comes from behind a gateway may hold a list that waits: its link on the home page leads somewhere."""
    hub.propose_sign_in_groups(M(hub, "rana"), {"ops": [DESK]})
    assert not any("sign-in-groups" in link[0] for link in App(hub).settings_links(M(hub, "rana")))
    page, _ = sign_in(hub, server, "rana")
    code, said = page("GET", "/settings/sign-in-groups")
    assert code == 200 and "This Nova signs people in itself" in said and "Waiting for approval" in said
    assert "Propose the change" not in said and page("POST", "/settings/sign-in-groups", {"group-0": "crew"})[0] in (404, 405)
