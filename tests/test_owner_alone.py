"""The organization's owner, and what approving alone rests on (issue 121, phase 1): who holds the ``owner`` relation, the
check that lets only that person approve alone and the words it needs, the minimum of two policy owners that one owner
satisfies, and how an approval made alone shows in history."""

import json

import pytest

from conftest import M
from nova.hub import Denied, Invalid


def owner_tuples(hub) -> set[str]:
    return {t[2] for t in hub.authz.read(obj="organization:main", relation="owner")}


# ------------------------------------------------------------------------------------------------------- who is the owner
def test_the_member_the_overlay_marks_is_the_owner_and_a_director_by_group_is_not(hub):
    assert owner_tuples(hub) == {"member:rana"}
    assert hub.is_organization_owner(M(hub, "rana"))
    amara = M(hub, "amara")
    assert hub.is_policy_owner(amara) and not hub.is_organization_owner(amara)   # a policy owner by group only


def test_the_owner_alone_check_accepts_the_person_holding_the_owner_tuple(hub):
    assert hub._owner_alone(M(hub, "rana"), "no one else can sign this") == {
        "alone": "owner", "alone_reason": "no one else can sign this"}
    assert hub._owner_alone(M(hub, "rana"), "  two   words \n")["alone_reason"] == "two words"
    assert hub.may_approve_alone(M(hub, "rana"), "you asked for it") is True


def test_the_owner_alone_check_refuses_a_group_policy_owner_an_agent_a_switched_off_owner_and_no_reason(hub):
    with pytest.raises(Denied):
        hub._owner_alone(M(hub, "amara"), "a policy owner by group")
    agent = hub.members("agent")[0]
    hub.authz.write([("organization:main", "owner", f"member:{agent['id']}")])   # even holding the relation
    with pytest.raises(Denied):
        hub._owner_alone(agent, "an agent")
    for reason in ("", "   ", None):
        with pytest.raises(Denied):
            hub._owner_alone(M(hub, "rana"), reason)
    with pytest.raises(Denied):
        hub._owner_alone(M(hub, "rana"), "x" * 301)
    assert hub._owner_alone(M(hub, "rana"), "x" * 300)["alone_reason"] == "x" * 300
    assert hub.may_approve_alone(M(hub, "rana"), None) is False   # nothing refused: the plain approval is there
    assert hub.may_approve_alone(M(hub, "amara"), "you asked for it") is False
    assert hub.may_approve_alone(agent, "you asked for it") is False
    hub.db.members.set("rana", {"status": "disabled"})
    with pytest.raises(Denied):
        hub._owner_alone(hub.db.members.get("rana"), "switched off")
    assert hub.may_approve_alone(hub.db.members.get("rana"), "you asked for it") is False


def test_a_model_acting_for_the_owner_never_passes_the_check_however_it_names_them(hub):
    from nova import acting
    rana = M(hub, "rana")
    with acting.acting_for(hub, rana, "a-chat") as held:
        for actor in (held, rana, {k: v for k, v in rana.items() if k != "via_model"}):
            with pytest.raises(Denied, match="only the organization's owner"):
                hub._owner_alone(actor, "the chat says so")
        assert hub.may_approve_alone(rana, "you asked for it") is False
    assert hub.may_approve_alone(rana, "you asked for it") is True   # and is theirs again when it has done


def test_an_agent_is_told_a_group_change_is_not_for_agents_even_one_with_a_policy_owners_group(hub):
    ask_director(hub)
    agent = hub.members("agent")[0]["id"]
    hub.authz.write([("group:workshop-director", "member", f"member:{agent}")])
    for reason in ("", "I run the place"):
        with pytest.raises(Denied, match="approved by a person, never an agent"):
            hub.approve_roles(M(hub, agent), "liam", reason)
    assert hub.role_request("liam")


# ------------------------------------------------------------------------------------------- the minimum of two
def test_with_the_owner_and_one_other_director_the_other_may_lose_the_group_and_the_owner_stays_alone(hub):
    assert hub.policy_owner_count() == 2
    hub.set_roles(M(hub, "rana"), "amara", ["workshop-technician", "agent-sponsor"])   # takes the director group away
    assert hub.policy_owner_count() == 1 and hub.is_policy_owner(M(hub, "rana"))
    assert hub.track.verify()["ok"]


def test_without_an_owner_one_policy_owner_left_is_refused_and_none_is_always_refused(hub):
    hub.authz.delete([("organization:main", "owner", "member:rana")])
    assert hub.organization_owners() == [] and hub.policy_owner_count() == 2
    with pytest.raises(Invalid, match="1 active policy owner; changes need a second one"):
        hub.set_roles(M(hub, "rana"), "amara", ["workshop-technician", "agent-sponsor"])
    assert hub.is_policy_owner(M(hub, "amara"))   # nothing was applied
    with pytest.raises(Invalid, match="no active policy owner"):
        hub._keep_a_policy_owner(2, now=0)


def test_the_one_left_must_be_the_owner_and_the_refusal_names_the_owner(hub):
    hub._keep_a_policy_owner(2, now=1, without="amara")   # Rana, the owner, is the one left
    with pytest.raises(Invalid, match="Rana Haddad") as refused:
        hub._keep_a_policy_owner(2, now=1, without="rana")   # Amara, not the owner, would be
    assert "changes need a second one" in str(refused.value)
    with pytest.raises(Invalid, match="no active policy owner"):
        hub._keep_a_policy_owner(2, now=0, without="rana")


def test_with_the_owner_switched_off_a_non_owner_director_left_alone_is_refused(hub):
    hub.set_roles(M(hub, "rana"), "liam", ["workshop-technician", "workshop-director"])   # a third director
    hub.approve_roles(M(hub, "amara"), "liam")
    hub.db.members.set("rana", {"status": "disabled"})   # the owner is out: Amara and Liam are the policy owners
    assert hub.policy_owner_count() == 2 and hub.organization_owners() == []
    with pytest.raises(Invalid, match="changes need a second one"):
        hub._keep_a_policy_owner(2, now=1, without="liam")   # Amara would be left, and she is not the owner


def test_the_two_person_minimum_stays_two_for_the_recovery_path(hub):
    assert hub.MIN_POLICY_OWNERS == 2


# ------------------------------------------------------------------------------------ phase 2: people controls
def last(hub, action):
    return next(e for e in hub.track.list(limit=500) if e["action"] == action)   # newest first


def ask_director(hub, who="liam", asker="rana"):
    hub.set_roles(M(hub, asker), who, ["workshop-technician", "workshop-director", *({"agent-sponsor"} & {*hub.roles_of(who)})])
    assert hub.role_request(who)


def test_a_sole_owner_adds_a_second_director_by_approving_alone_and_the_event_is_signed(hub):
    hub.authz.delete([("group:workshop-director", "member", "member:amara")])   # the owner is the only director
    assert hub.policy_owner_count() == 1
    ask_director(hub)
    with pytest.raises(Denied, match="other than the one who asked"):
        hub.approve_roles(M(hub, "rana"), "liam")   # a plain approval is still refused to the one who asked
    with pytest.raises(Denied, match="other than the one who asked"):
        hub.approve_roles(M(hub, "rana"), "liam", "  ")   # no reason is no "alone": the plain refusal
    hub.approve_roles(M(hub, "rana"), "liam", "no other director exists")
    assert hub.policy_owner_count() == 2 and hub.is_policy_owner(M(hub, "liam"))
    ev = last(hub, "member.roles_changed")
    assert ev["data"]["alone"] == "owner" and ev["data"]["alone_reason"] == "no other director exists"
    assert ev["data"]["signed"]["meaning"].endswith("approved alone, as the organization's owner")
    assert hub.track.verify()["ok"]


def test_a_plain_approval_by_the_owner_of_someone_elses_request_is_not_marked_alone(hub):
    ask_director(hub, asker="amara")
    hub.approve_roles(M(hub, "rana"), "liam", "an unneeded reason")   # amara asked: rana is a second person
    assert "alone" not in last(hub, "member.roles_changed")["data"]
    assert hub.is_policy_owner(M(hub, "liam"))


def test_a_policy_owner_who_is_not_the_owner_is_denied_with_alone_and_the_request_stays(hub):
    ask_director(hub, asker="amara")
    with pytest.raises(Denied, match="only the organization's owner"):
        hub.approve_roles(M(hub, "amara"), "liam", "I asked for it")
    assert hub.role_request("liam")


def test_the_owner_cannot_approve_a_change_to_their_own_groups_alone(hub):
    hub.db.set_setting("role_request:rana", {"by": "amara", "roles": ["workshop-technician"], "asked_by": ["amara"],
                                              "at": "2026-01-01T00:00:00Z"})
    with pytest.raises(Denied, match="not by the member it is for"):
        hub.approve_roles(M(hub, "rana"), "rana", "for myself")


def test_a_new_director_cannot_approve_their_own_request_and_the_owner_approves_it_plainly(hub):
    hub.authz.delete([("group:workshop-director", "member", "member:amara")])
    ask_director(hub)
    hub.approve_roles(M(hub, "rana"), "liam", "first director")
    ask_director(hub, who="amara", asker="liam")
    with pytest.raises(Denied):
        hub.approve_roles(M(hub, "liam"), "amara")
    hub.approve_roles(M(hub, "rana"), "amara")
    assert "alone" not in last(hub, "member.roles_changed")["data"]


def test_the_owner_approves_a_switch_off_they_asked_for_alone_and_it_is_signed(hub):
    hub.request_switch_off(M(hub, "rana"), "liam", "left the yard")
    with pytest.raises(Denied, match="other than the one who asked"):
        hub.approve_switch_off(M(hub, "rana"), "liam")
    hub.approve_switch_off(M(hub, "rana"), "liam", "no other director")
    assert hub.member("liam")["status"] == "disabled"
    ev = last(hub, "member.disabled")
    assert ev["data"]["alone"] == "owner" and ev["data"]["signed"]["meaning"].startswith("I switch")


def test_nobody_switches_themselves_off_alone(hub):
    hub.db.set_setting("off_request:rana", {"by": "rana", "reason": "x", "hand_over": {}, "stop": [], "work": {},
                                            "at": "2026-01-01T00:00:00Z"})
    with pytest.raises(Denied, match="not by the member it is for"):
        hub.approve_switch_off(M(hub, "rana"), "rana", "myself")


def test_a_non_owner_is_denied_alone_on_a_switch_off(hub):
    hub.request_switch_off(M(hub, "amara"), "liam", "left the yard")
    with pytest.raises(Denied, match="only the organization's owner"):
        hub.approve_switch_off(M(hub, "amara"), "liam", "I asked")


def test_the_owner_approves_a_profile_they_proposed_alone_and_the_hosted_listing_says_so(hub):
    agent = hub.members("agent")[0]["id"]
    prop = hub.propose_agent_profile(M(hub, "rana"), agent, {"max_risk": "high"})
    assert prop["status"] == "proposed"
    with pytest.raises(Denied, match="whoever proposed"):
        hub.approve_agent_profile(M(hub, "rana"), agent, prop["version"])
    with pytest.raises(Denied, match="only the organization's owner"):
        hub.approve_agent_profile(M(hub, "amara"), agent, prop["version"], alone="x")
    hub.approve_agent_profile(M(hub, "rana"), agent, prop["version"], alone="the only director")
    ev = last(hub, "agent.profile_approved")
    assert ev["data"]["alone"] == "owner" and ev["data"]["signed"]["meaning"].endswith("as the organization's owner")
    assert hub.member(agent)["profile"]["max_risk"] == "high"


def test_the_owner_approves_an_mcp_access_they_asked_for_alone(hub):
    from nova import mcp
    mcp.ask_access(hub, M(hub, "rana"), "organization", roles=["workshop-front-desk"], reason="front desk",
                   acknowledged=True)
    with pytest.raises(Denied, match="other than the one who asked"):
        mcp.approve_access(hub, M(hub, "rana"), "organization")
    with pytest.raises(Denied, match="only the organization's owner"):
        mcp.approve_access(hub, M(hub, "amara"), "organization", alone="x")
    mcp.approve_access(hub, M(hub, "rana"), "organization", alone="only director")
    ev = last(hub, "mcp.enabled")
    assert ev["data"]["alone"] == "owner" and "approved alone" in ev["data"]["signed"]["meaning"]


def test_the_command_line_approves_alone_for_the_owner_and_the_event_says_how(hub, monkeypatch, capsys):
    from nova import cli
    monkeypatch.setattr(cli, "build_hub", lambda args, pack=None: hub)
    ask_director(hub)
    with pytest.raises(SystemExit):
        cli.main(["member", "approve-groups", "liam", "--as", "rana"])
    cli.main(["member", "approve-groups", "liam", "--as", "rana", "--alone", "no other director"])
    assert hub.is_policy_owner(M(hub, "liam"))
    assert last(hub, "member.roles_changed")["data"]["via"] == "command line"


def test_a_review_counts_for_putting_code_into_force_only_as_the_owners_own_with_a_reason(hub):
    rana, amara, both = M(hub, "rana"), M(hub, "amara"), (True, True)
    assert hub._review_alone(rana, ["amara"], "", both) == {}               # another owner reviewed it: plain
    assert hub._review_alone(rana, ["rana"], "", both) is None              # only their own review, no reason: refused
    assert hub._review_alone(rana, ["rana"], "away", both)["alone"] == "owner"   # their own review, a reason: alone
    assert hub._review_alone(rana, [], "away", both) is None                # nobody reviewed it: never
    with pytest.raises(Denied, match="only the organization's owner"):
        hub._review_alone(amara, ["amara"], "away", both)                   # a director who is not the owner
    assert hub._review_alone(rana, ["rana"], "away", (True, False)) is None  # no move lets the owner stand in
    assert hub._review_alone(amara, ["amara"], "", (False, False)) == {}     # no second person is asked
    assert hub._review_alone(amara, [], "", (False, False)) is None          # still reviewed first


def test_no_mcp_tool_approves_and_no_mcp_code_gives_a_reason_to_approve_alone(hub):
    """Issue 121: the owner approves alone from a page or the command line, never through a chat's tools."""
    import re
    from pathlib import Path
    from nova import mcp
    rana, seen = M(hub, "rana"), 0
    for s in mcp.servers(hub):
        for t in mcp.tools(hub, s["id"], rana):
            seen += 1
            assert "approve" not in t["name"] and "alone" not in t["name"], (s["id"], t["name"])
            assert not re.search(r"approve|alone", json.dumps(t["_call"], default=str)), (s["id"], t["name"])
    assert seen
    root = Path(mcp.__file__).parent
    for name in ("mcp_setup.py", "mcp_bridge.py", "mcp_client.py"):
        text = (root / name).read_text()
        assert not re.search(r"\.approve\w*\(|_owner_alone|alone\s*=", text), name


@pytest.mark.parametrize("who, gone, says, not_says", [
    ("rana", "amara", "the organization's owner approves changes alone", "nothing can be approved"),
    ("amara", "rana", "so nothing can be approved: nova owners recover", "approves changes alone")])
def test_the_server_holder_is_told_what_is_left_after_a_switch_off(hub, monkeypatch, capsys, who, gone, says, not_says):
    """One policy owner left is enough to go on when it is the organization's owner, who approves alone; any other is not."""
    from nova import cli
    monkeypatch.setattr(cli, "build_hub", lambda args, pack=None: hub)
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    hub.request_switch_off(M(hub, who), gone, "left the yard", stop=[m["id"] for m in hub.members() if m["sponsor"] == gone])
    cli.main(["owners", "approve-switch-off", "--member", gone])
    out = capsys.readouterr().out
    assert says in out and not_says not in out
    assert ("nova member approve-disable <member> --as rana --alone" in out) is (who == "rana")   # they need not have asked


def test_the_command_line_names_the_owners_way_where_it_asks_for_another_policy_owner(hub, monkeypatch, capsys):
    """Every command that ends by asking for another policy owner says what the organization's owner may do instead."""
    from nova import cli
    monkeypatch.setattr(cli, "build_hub", lambda args, pack=None: hub)

    def said(*argv) -> str:
        cli.main([*argv, "--as", "rana"])
        return " ".join(capsys.readouterr().out.split())
    alone = "the organization's owner may approve it alone instead, with --alone \"<reason>\""
    out = said("member", "groups", "liam", "--group", "workshop-director")
    assert "nova member approve-groups liam --as <another policy owner>; " + alone in out
    out = said("member", "ask-disable", "liam", "--reason", "left the workshop", "--stop-all")
    assert "nova member approve-disable liam --as <another policy owner>; " + alone in out
    agent = next(a for a in hub.members("agent") if (a["profile"] or {}).get("max_risk") == "low")["id"]
    out = said("member", "profile", agent, "--max-risk", "medium")
    assert f"nova member approve-profile {agent} 2 --as <policy owner>; " + alone in out
    monkeypatch.setattr(hub, "propose_frames", lambda actor, frames, note: {"version": 3})   # no registry in this test
    out = said("frames", "propose", "house-words@1")
    assert "nova frames approve 3 --as <policy owner>; " + alone in out
    review = "the organization's owner may on their own review, with --alone \"<reason>\""
    assert "another policy owner can install or upgrade it now; " + review in said("module", "review", "dms")
    monkeypatch.setattr(cli, "cmd_pack_review", lambda args: None)   # the overlay's own review is not what is read here
    monkeypatch.setattr(cli, "_need_overlay", lambda args: None)
    monkeypatch.setattr(hub, "connector_status", lambda: [{"id": "mail", "changed": True, "digest": "d" * 64}])
    monkeypatch.setattr(hub, "approve_connector_code",
                        lambda actor, cid: {"connector": cid, "version": "2", "digest": "d" * 64})
    assert "another policy owner can upgrade to it now; " + review in said("overlay", "review")


def test_the_server_holder_is_told_the_owners_way_where_the_recovery_path_does_not_apply(hub):
    with pytest.raises(Denied, match="approves .*the organization's owner may approve alone, with --alone"):
        hub.recover_policy_owner("liam", "we want a third")
    assert not hub.is_policy_owner(M(hub, "liam"))
