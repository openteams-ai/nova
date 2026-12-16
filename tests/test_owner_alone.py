"""The organization's owner, and what approving alone rests on (issue 121, phase 1): who holds the ``owner`` relation, the
check that lets only that person approve alone and the words it needs, the minimum of two policy owners that one owner
satisfies, and how an approval made alone shows in history."""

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


# ------------------------------------------------------------------------------------------- the minimum of two
def test_with_the_owner_and_one_other_director_the_other_may_lose_the_group_and_the_owner_stays_alone(hub):
    assert hub.policy_owner_count() == 2
    hub.set_roles(M(hub, "rana"), "amara", ["workshop-technician"])   # takes the director group away
    assert hub.policy_owner_count() == 1 and hub.is_policy_owner(M(hub, "rana"))
    assert hub.track.verify()["ok"]


def test_without_an_owner_one_policy_owner_left_is_refused_and_none_is_always_refused(hub):
    hub.authz.delete([("organization:main", "owner", "member:rana")])
    assert hub.organization_owners() == [] and hub.policy_owner_count() == 2
    with pytest.raises(Invalid, match="1 active policy owner; changes need a second one"):
        hub.set_roles(M(hub, "rana"), "amara", ["workshop-technician"])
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
