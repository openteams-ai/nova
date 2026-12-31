"""Who approves what is asked for about people, agents, outside connections, settings and modules comes from a workflow in Setup each
(#772): with what Nova comes with, the same people approve and are refused; an organization takes a gate off; what waits keeps its rule."""
import json

import pytest

from conftest import M
from nova import approval_rules, mcp, remarks, setup_flow
from nova.credentials import CODE
from nova.hub import Denied, Invalid
from nova.setup_flow import ASKED, IN_FORCE, KIND
from nova.workflows import DefinitionError
from test_module_added_pages import _get
from test_specifications import yard  # noqa: F401  (a workshop that lends equipment: rana, its owner, and amara own policy; liam, noor and jo don't)

AGENT = "service-admin-agent"


def privileged(hub) -> str:
    """A group that approves changes."""
    return sorted(r for r in hub.privileged_roles() if r in {t for t in hub.group_names()})[0]


def ask_roles(hub, who: str, mid: str) -> None:
    hub.set_roles(M(hub, who), mid, sorted({*hub.member(mid)["roles"], privileged(hub)}))
    assert hub.role_request(mid)


def refused(go, *cases) -> None:
    for who, why, says in cases:
        with pytest.raises(Denied, match=why):
            go(who, says)


def test_who_approves_a_group_as_before(yard):  # noqa: F811
    go = lambda mid: lambda who, alone: yard.approve_roles(M(yard, who), mid, alone)   # noqa: E731
    ask_roles(yard, "amara", "jo")
    refused(go("jo"), ("amara", "other than the one who asked, and not by the member it is for", ""),
            ("amara", "only the organization's owner", "in a hurry"), ("liam", "may not", ""), (AGENT, "never an agent", ""))
    go("jo")("rana", "")
    assert privileged(yard) in yard.member("jo")["roles"]
    ask_roles(yard, "rana", "noor")
    refused(go("noor"), ("rana", "other than the one who asked", ""))
    go("noor")("rana", "nobody else is in today")
    assert yard.track.list(subject="member:noor", limit=1)[0]["data"]["alone_reason"] == "nobody else is in today"


def test_nobody_approves_a_group_for_themselves(yard):  # noqa: F811
    yard.set_roles(M(yard, "rana"), "amara", sorted({*yard.member("amara")["roles"], *yard.privileged_roles()} & set(yard.group_names())))
    if not yard.role_request("amara"):
        pytest.skip("amara holds every group that approves")
    refused(lambda who, alone: yard.approve_roles(M(yard, who), "amara", alone), ("amara", "not by the member it is for", ""),
            ("amara", "not by the member it is for", "in a hurry"))


def test_who_approves_switching_somebody_off_as_before(yard):  # noqa: F811
    go = lambda mid: lambda who, alone: yard.approve_switch_off(M(yard, who), mid, alone)   # noqa: E731
    yard.request_switch_off(M(yard, "amara"), "noor", "left")
    refused(go("noor"), ("amara", "other than the one who asked, and not by the member it is for", ""),
            ("amara", "only the organization's owner", "in a hurry"), ("liam", "may not", ""), (AGENT, "approves switching", ""))
    go("noor")("rana", "")
    assert yard.member("noor")["status"] == "disabled"
    yard.request_switch_off(M(yard, "rana"), "liam", "left")
    refused(go("liam"), ("rana", "other than the one who asked", ""))
    go("liam")("rana", "nobody else is in today")
    theirs = [m["id"] for m in yard.db.members.find({"sponsor": "amara", "status": "active"})]
    yard.request_switch_off(M(yard, "rana"), "amara", "left", stop=theirs)
    refused(go("amara"), ("amara", "not by the member it is for", ""), ("rana", "other than the one who asked", ""))


def ask_code(hub, who: str, mid: str) -> int:
    """``who`` is put in every group ``mid`` is in first: nobody gives a code for somebody who reaches further."""
    hub.authz.write([(f"group:{r}", "member", f"member:{who}") for r in set(hub.member(mid)["roles"]) - set(hub.member(who)["roles"])])
    assert hub.issue_setup_code(M(hub, who), mid)["waits"]
    return hub.policy_pending(CODE, mid)["version"]


def code(hub, who: str, mid: str, version: int, alone: str = "") -> None:
    hub.approve_policy(M(hub, who), CODE, mid, version, alone=alone)


def test_who_approves_a_way_in_as_before(yard):  # noqa: F811
    v = ask_code(yard, "rana", "amara")
    go = lambda who, alone: code(yard, who, "amara", v, alone)   # noqa: E731
    refused(go, ("rana", "whoever proposed", ""), ("amara", "your own account", ""), ("amara", "only the organization's owner", "locked out"),
            ("liam", "may not", ""), (AGENT, "never an agent", ""))
    go("rana", "nobody else is in today")
    assert not yard.policy_pending(CODE, "amara")


def test_the_one_who_gave_the_asker_a_credential_does_not_approve_their_way_in(yard):  # noqa: F811
    v = ask_code(yard, "rana", "amara")
    yard.db.tokens.insert({"_id": "t-test", "member": "rana", "issued_by": "amara", "revoked": 0})
    yard.db.members.set("amara", {"status": "active"})
    with pytest.raises(Denied, match="you issued a credential|your own account"):
        code(yard, "amara", "amara", v)


def test_the_owner_alone_approves_a_way_in_to_their_own_account_as_before(yard):  # noqa: F811
    v = ask_code(yard, "amara", "rana")
    with pytest.raises(Denied, match="your own account"):
        code(yard, "rana", "rana", v)
    code(yard, "rana", "rana", v, "I lost my passphrase")
    assert not yard.policy_pending(CODE, "rana")


# ------------------------------------------------------------------------------------------ the workflows themselves
def rewritten(hub, fid: str, **move) -> str:
    """The workflow's text as in force, with its one move changed."""
    doc = remarks.raw(hub.ask_flow(fid).source)
    doc["move"][0].update(move)
    return json.dumps(doc)


def say(hub, fid: str, **move) -> None:
    """Proposed by one policy owner and approved by the other, by Setup's workflow."""
    n = hub.propose(KIND, M(hub, "amara"), rewritten(hub, fid, **move), "as we do it")["version"]
    hub.approve(M(hub, "rana"), KIND, fid, n)


@pytest.mark.parametrize("fid", list(setup_flow.ASKS))
def test_each_comes_with_both_gates_and_changes_by_setups_workflow(yard, fid):  # noqa: F811
    assert yard.ask_rule(fid) == [True, True] and yard.db[yard.KINDS[KIND][0]].exists({"setup_id": fid, "status": "active"})
    n = yard.propose(KIND, M(yard, "amara"), rewritten(yard, fid, gates=[]), "one is enough")["version"]
    with pytest.raises(Denied, match="whoever proposed"):   # by the rule in force before it
        yard.approve(M(yard, "amara"), KIND, fid, n)
    with pytest.raises(Denied, match="never an agent"):
        yard.approve(M(yard, AGENT), KIND, fid, n)
    page = _get(yard, "rana", f"/define/setup/{fid}")
    assert "a second person is no longer asked. Whoever asks for it may approve it." in page
    yard.approve(M(yard, "rana"), KIND, fid, n)
    assert yard.ask_rule(fid) == [False, False] and yard.verify()["ok"]


@pytest.mark.parametrize("fid", list(setup_flow.ASKS))
def test_it_has_two_states_and_one_move(fid):
    doc = remarks.loads(setup_flow.shipped(fid))
    for wrong in ({**doc, "state": [*doc["state"], {"id": "looked", "label": "Looked at"}]},
                  {**doc, "move": [*doc["move"], {"from": IN_FORCE, "to": ASKED, "label": "Back"}]},
                  {**doc, "move": [{**doc["move"][0], "comment": True}]}):
        with pytest.raises(DefinitionError) as no:
            setup_flow.parse(json.dumps(wrong))
        assert "nowhere" in str(no.value.problems) or "no place to stand" in str(no.value.problems)


@pytest.mark.parametrize("fid", list(setup_flow.ASKS))
def test_the_owner_alone_in_policy_is_locked_out_of_none(yard, fid):  # noqa: F811
    yard.db.members.set("amara", {"status": "inactive"})
    text = lambda gates: setup_flow.parse(rewritten(yard, fid, gates=gates))   # noqa: E731
    assert "nobody could approve what is asked for" in "; ".join(yard.setup_flow_problems(text([setup_flow.SECOND])))
    assert not yard.setup_flow_problems(text([setup_flow.EXCUSED])) and not yard.setup_flow_problems(text([]))


@pytest.mark.parametrize("fid", list(setup_flow.ASKS))
def test_the_second_policy_owner_stays_while_the_owner_may_not_stand_in(yard, fid):  # noqa: F811
    say(yard, fid, gates=[setup_flow.SECOND])
    with pytest.raises(Invalid, match=f"{setup_flow.title_of(fid)}'s workflow asks for a second person"):
        yard._keep_a_policy_owner(2, now=1, without="amara")
    say(yard, fid, gates=[setup_flow.EXCUSED])
    yard._keep_a_policy_owner(2, now=1, without="amara")


def test_setup_links_the_workflow_of_each_row(yard):  # noqa: F811
    page = _get(yard, "amara", "/records/Setup/setup")
    assert 'href="/define/setup/people">People and groups</a>' in page
    say(yard, "people", gates=[])
    said = {what: rule for what, rule, _ in approval_rules.listed(yard)}
    assert said["Switching someone off"] == "Approved by a policy owner, also the one who asked, and who it isn't about."


# ------------------------------------------------------------------------------------------ people, with the gate off
def test_with_it_off_one_policy_owner_asks_and_approves(yard):  # noqa: F811
    say(yard, "people", gates=[])
    ask_roles(yard, "amara", "jo")
    page = _get(yard, "amara", "/team/jo")
    assert "Waiting for a policy owner:" in page and "/team/jo/approve-roles" in page
    assert "Jo Tremblay to hold" in str(yard.waiting_approvals(M(yard, "amara")))
    refused(lambda who, alone: yard.approve_roles(M(yard, who), "jo"), ("liam", "may not", ""), (AGENT, "never an agent", ""))
    yard.approve_roles(M(yard, "amara"), "jo")
    ev = yard.track.list(subject="member:jo", limit=1)[0]
    assert ev["actor"] == ev["data"]["asked_by"] == "amara" and ev["signature"]
    yard.request_switch_off(M(yard, "amara"), "noor", "left")
    yard.approve_switch_off(M(yard, "amara"), "noor")
    assert yard.member("noor")["status"] == "disabled"
    v = ask_code(yard, "rana", "amara")
    with pytest.raises(Denied, match="your own account"):   # nobody approves a way in to their own, whatever the workflow says
        code(yard, "amara", "amara", v)
    with pytest.raises(Denied, match="only the organization's owner"):
        code(yard, "amara", "amara", v, "in a hurry")
    code(yard, "rana", "amara", v)
    mine = ask_code(yard, "amara", "rana")
    with pytest.raises(Denied, match="your own account"):   # nor the organization's owner, where no move lets them
        code(yard, "rana", "rana", mine, "I lost my passphrase")
    assert yard.verify()["ok"]


def test_with_it_off_nobody_approves_about_themselves(yard):  # noqa: F811
    say(yard, "people", gates=[])
    ask_roles(yard, "rana", "liam")
    yard.request_switch_off(M(yard, "rana"), "amara", "left", stop=[m["id"] for m in yard.db.members.find({"sponsor": "amara", "status": "active"})])
    with pytest.raises(Denied, match="not approved by the member it is for"):
        yard.approve_switch_off(M(yard, "amara"), "amara")
    yard.set_roles(M(yard, "rana"), "amara", sorted({*yard.member("amara")["roles"], *yard.privileged_roles()} & set(yard.group_names())))
    if yard.role_request("amara"):
        with pytest.raises(Denied, match="not approved by the member it is for"):
            yard.approve_roles(M(yard, "amara"), "amara")


def test_what_waits_keeps_its_rule(yard):  # noqa: F811
    ask_roles(yard, "amara", "jo")
    say(yard, "people", gates=[])
    with pytest.raises(Denied, match="other than the one who asked"):
        yard.approve_roles(M(yard, "amara"), "jo")
    ask_roles(yard, "amara", "jo")   # asked again, in the place of one that waits: nothing of what that one kept is lost
    with pytest.raises(Denied, match="other than the one who asked"):
        yard.approve_roles(M(yard, "amara"), "jo")
    ask_roles(yard, "amara", "noor")
    say(yard, "people", gates=[setup_flow.EXCUSED])
    yard.approve_roles(M(yard, "amara"), "noor")


def test_a_request_from_before_asks_for_both(yard):  # noqa: F811
    say(yard, "people", gates=[])
    ask_roles(yard, "amara", "jo")
    req = yard.role_request("jo")
    yard.db.set_setting("role_request:jo", {k: v for k, v in req.items() if k != "rule"})
    with pytest.raises(Denied, match="other than the one who asked"):
        yard.approve_roles(M(yard, "amara"), "jo")
    yard.approve_roles(M(yard, "rana"), "jo")


def test_the_groups_of_the_move(yard):  # noqa: F811
    group = next(g for g in yard.group_names() if "amara" not in [m["id"] for m in yard.active_holders(g)] and yard.active_holders(g))
    yard.authz.write([(f"group:{group}", "member", "member:rana")])
    say(yard, "people", groups=[group])
    ask_roles(yard, "rana", "jo")
    with pytest.raises(Denied, match="this is approved by the"):
        yard.approve_roles(M(yard, "amara"), "jo")
    assert "Jo Tremblay" not in str(yard.waiting_approvals(M(yard, "amara"))) and "/team/jo/approve-roles" not in _get(yard, "amara", "/team/jo")
    yard.approve_roles(M(yard, "rana"), "jo", "nobody else is in today")


# ------------------------------------------------------------------------------------------ agents
def propose_profile(hub, who: str) -> int:
    if (hub.member(AGENT)["profile"] or {}).get("max_risk") == "high":   # (taking away is in force at once)
        hub.propose_agent_profile(M(hub, who), AGENT, {"max_risk": "low"}, "less")
    return hub.propose_agent_profile(M(hub, who), AGENT, {"max_risk": "high"}, "more")["version"]


def profile(hub, who: str, version: int, alone: str = "") -> None:
    hub.approve_agent_profile(M(hub, who), AGENT, version, alone=alone)


def propose_frames(hub, who: str) -> int:
    return hub._policy_propose(M(hub, who), "frames", "everyone", {"was": [], "frames": []}, "", "Frames", "Frames", "/settings/frames")["version"]


def frames(hub, who: str, version: int, alone: str = "") -> None:
    hub.approve_policy(M(hub, who), "frames", "everyone", version, alone=alone)


@pytest.mark.parametrize("propose, approve, author", [(propose_profile, profile, "whoever proposed"), (propose_frames, frames, "whoever proposed")])
def test_who_approves_what_an_agent_may_do_as_before(yard, propose, approve, author):  # noqa: F811
    sponsor = yard.member(AGENT)["sponsor"]
    v = propose(yard, "amara" if sponsor != "amara" else "rana")
    who = "amara" if sponsor != "amara" else "rana"
    refused(lambda x, alone: approve(yard, x, v, alone), (who, author, ""), ("liam", "may not", ""), (AGENT, "never an agent", ""))
    if who == "amara":
        refused(lambda x, alone: approve(yard, x, v, alone), ("amara", "only the organization's owner", "in a hurry"))
    approve(yard, "rana" if who == "amara" else "amara", v)
    v = propose(yard, "rana")
    with pytest.raises(Denied, match=author):
        approve(yard, "rana", v)
    approve(yard, "rana", v, "nobody else is in today")


def test_the_sponsor_of_an_agent_may_approve_its_profile_as_before(yard):  # noqa: F811
    yard.set_sponsor(M(yard, "rana"), AGENT, "amara")
    profile(yard, "amara", propose_profile(yard, "rana"))


def test_with_it_off_one_policy_owner_changes_what_an_agent_may_do(yard):  # noqa: F811
    waits = propose_profile(yard, "rana")
    say(yard, "agents", gates=[])
    with pytest.raises(Denied, match="whoever proposed"):   # what waited keeps the rule it began with
        profile(yard, "rana", waits)
    mine = propose_profile(yard, "rana")   # in the place of that one: nothing of its rule is lost
    with pytest.raises(Denied, match="whoever proposed"):
        profile(yard, "rana", mine)
    profile(yard, "amara", mine)
    mine = propose_profile(yard, "rana")
    with pytest.raises(Denied, match="never an agent"):
        profile(yard, AGENT, mine)
    page = _get(yard, "rana", f"/team/{AGENT}")
    assert "Waiting for a policy owner:" in page and f"/team/{AGENT}/approve-profile" in page
    profile(yard, "rana", mine)
    ev = next(x for x in yard.track.list(subject=f"member:{AGENT}", limit=5) if x["action"] == "agent.profile_approved")
    assert ev["actor"] == "rana" and ev["signature"]
    frames(yard, "rana", propose_frames(yard, "rana"))
    assert yard.verify()["ok"]


def test_a_profile_from_before_asks_for_both(yard):  # noqa: F811
    say(yard, "agents", gates=[])
    mine = propose_profile(yard, "rana")
    yard.db.agent_profile_versions.update({"agent_id": AGENT, "version": mine}, {"$unset": {"rule": ""}})
    with pytest.raises(Denied, match="whoever proposed"):
        profile(yard, "rana", mine)
    profile(yard, "amara", mine)


# ------------------------------------------------------------------------------------------ outside connections
def ask_server(hub, who: str, more: int = 1) -> None:
    groups = sorted(hub.group_names())[:more]
    assert mcp.ask_access(hub, M(hub, who), mcp.SETUP, roles=groups, reason="for the chat", acknowledged=True)["waiting"]


def server(hub, who: str, alone: str = "") -> None:
    mcp.approve_access(hub, M(hub, who), mcp.SETUP, alone)


def test_who_approves_an_outside_service_as_before(yard):  # noqa: F811
    ask_server(yard, "amara")
    refused(lambda x, alone: server(yard, x, alone), ("amara", "other than the one who asked", ""),
            ("amara", "only the organization's owner", "in a hurry"), ("liam", "may not", ""), (AGENT, "a person approves", ""))
    server(yard, "rana")
    ask_server(yard, "rana", 2)
    with pytest.raises(Denied, match="other than the one who asked"):
        server(yard, "rana")
    server(yard, "rana", "nobody else is in today")


@pytest.mark.parametrize("kind, key", [("internet", "allow_domains"), ("hosted", "nobody|none")])
def test_who_approves_outside_reach_as_before(yard, kind, key):  # noqa: F811
    row = lambda who: yard._policy_propose(M(yard, who), kind, key, {}, "", "Reach", "Reach", "/settings/data-location")   # noqa: E731
    row("amara")
    # (nothing of it to apply: who is refused is what is asked here)
    go = lambda who, alone: yard._second_person(M(yard, who), "amara", alone=alone, row=yard.policy_pending(kind, key))   # noqa: E731
    refused(go, ("amara", "whoever proposed", ""), ("amara", "only the organization's owner", "in a hurry"), ("liam", "may not", ""),
            (AGENT, "never an agent", ""))
    go("rana", "")


def test_with_it_off_one_policy_owner_opens_a_connection(yard):  # noqa: F811
    ask_server(yard, "amara")
    say(yard, "outside", gates=[])
    with pytest.raises(Denied, match="other than the one who asked"):   # what waited keeps the rule it began with
        server(yard, "amara")
    server(yard, "rana")
    ask_server(yard, "amara", 2)
    with pytest.raises(Denied, match="a person approves"):
        server(yard, AGENT)
    page = _get(yard, "amara", "/settings/connections")
    assert "waiting for a policy owner." in page and f"/settings/connections/{mcp.SETUP}/approve" in page
    server(yard, "amara")
    assert mcp.access(yard)[mcp.SETUP]["approved_by"] == "amara" and mcp.access(yard)[mcp.SETUP]["asked_by"] == ["amara"]
    ask_server(yard, "amara", 3)
    yard.db.set_setting(mcp.REQUEST_SETTING.format(mcp.SETUP), {k: v for k, v in mcp.request_of(yard, mcp.SETUP).items() if k != "rule"})
    with pytest.raises(Denied, match="other than the one who asked"):
        server(yard, "amara")


@pytest.mark.parametrize("kind", ["internet", "hosted"])
def test_with_it_off_one_policy_owner_approves_outside_reach(yard, kind):  # noqa: F811
    say(yard, "outside", gates=[])
    row = yard._policy_propose(M(yard, "amara"), kind, "one", {}, "", "Reach", "Reach", "/settings/data-location")
    assert yard._second_person(M(yard, "amara"), "amara", row=row) == {}
    with pytest.raises(Denied, match="never an agent"):
        yard._second_person(M(yard, AGENT), "amara", row=row)


# ------------------------------------------------------------------------------------------ access and settings
def law(hub, who: str, said: str = "PIPA") -> int:
    return hub.propose_setting(M(hub, who), "privacy_law", {"value": said})["version"]


def settle(hub, who: str, version: int, alone: str = "") -> None:
    hub.approve_policy(M(hub, who), "setting", "privacy_law", version, alone=alone)


def test_who_approves_a_setting_as_before(yard):  # noqa: F811
    v = law(yard, "amara")
    refused(lambda x, alone: settle(yard, x, v, alone), ("amara", "whoever proposed", ""), ("amara", "only the organization's owner", "in a hurry"),
            ("liam", "may not", ""), (AGENT, "never an agent", ""))
    settle(yard, "rana", v)
    v = law(yard, "rana", "PIPEDA")
    with pytest.raises(Denied, match="whoever proposed"):
        settle(yard, "rana", v)
    settle(yard, "rana", v, "nobody else is in today")


KINDS_OF_ACCESS = ["access", "own_access", "space_permissions", "group", "sign_in", "setting", "overlay"]


def waiting_row(hub, kind: str) -> dict:
    hub._policy_propose(M(hub, "amara"), kind, "one", {}, "", "A change", "A change", "/settings")
    return hub.policy_pending(kind, "one")


@pytest.mark.parametrize("kind", KINDS_OF_ACCESS)
def test_who_approves_each_kind_of_access_and_settings_as_before(yard, kind):  # noqa: F811
    row = waiting_row(yard, kind)   # (nothing of it to apply: who is refused is what is asked here)
    go = lambda who, alone: yard._second_person(M(yard, who), "amara", alone=alone, row=row)   # noqa: E731
    refused(go, ("amara", "whoever proposed", ""), ("amara", "only the organization's owner", "in a hurry"), ("liam", "may not", ""),
            (AGENT, "never an agent", ""))
    assert go("rana", "") == {}


@pytest.mark.parametrize("kind", KINDS_OF_ACCESS)
def test_with_it_off_one_policy_owner_approves_access_and_settings(yard, kind):  # noqa: F811
    say(yard, "rules", gates=[])
    row = waiting_row(yard, kind)
    assert yard._second_person(M(yard, "amara"), "amara", row=row) == {}
    with pytest.raises(Denied, match="never an agent"):
        yard._second_person(M(yard, AGENT), "amara", row=row)


def test_a_setting_with_the_gate_off_and_what_waits(yard):  # noqa: F811
    waits = law(yard, "amara")
    say(yard, "rules", gates=[])
    with pytest.raises(Denied, match="whoever proposed"):   # what waited keeps the rule it began with
        settle(yard, "amara", waits)
    newer = law(yard, "amara", "PIPEDA")   # in the place of that one: nothing of its rule is lost
    with pytest.raises(Denied, match="whoever proposed"):
        settle(yard, "amara", newer)
    settle(yard, "rana", newer)
    mine = law(yard, "amara", "the law")
    settle(yard, "amara", mine)
    ev = next(x for x in yard.track.list(subject="policy:setting:privacy_law", limit=3) if x["action"] == "policy.approved")
    assert ev["actor"] == ev["data"]["asked_by"] == "amara" and ev["signature"]
    mine = law(yard, "amara", "once more")
    yard.db.policy_changes.update({"kind": "setting", "key": "privacy_law", "version": mine}, {"$unset": {"rule": ""}})
    with pytest.raises(Denied, match="whoever proposed"):   # one from before the upgrade asks for both
        settle(yard, "amara", mine)
    assert yard.verify()["ok"]


def test_one_question_says_who_is_a_second_person_of_what_is_asked_for(yard):  # noqa: F811
    yard.request_switch_off(M(yard, "rana"), "noor", "left")
    yard.db.setup_codes.insert({"_id": "amara-for-rana", "member": "rana", "issued_by": "amara", "code_hash": "amara-for-rana", "used_at": None,
                                "expires_at": "2099-01-01T00:00:00Z"})
    with pytest.raises(Denied, match="other than the one who asked"):
        yard.approve_switch_off(M(yard, "amara"), "noor")
    assert "/team/noor" not in [w["href"] for w in yard.waiting_approvals(M(yard, "amara"))]
    assert "approve-disable" not in _get(yard, "amara", "/team/noor")


def signs_in_with_a_code_of(hub, who: str, giver: str) -> None:
    """``who`` has the passphrase they set with the code ``giver`` gave them."""
    hub._store_passphrase(M(hub, who), who, "a first long passphrase", how="with a setup code", issued_by=giver)


def test_nobody_is_a_second_person_beside_who_holds_a_way_in_as_them(yard):  # noqa: F811
    """A new organization: rana, its owner, gave amara the code. What rana asks for waits for amara's own passphrase."""
    signs_in_with_a_code_of(yard, "amara", "rana")
    yard.request_switch_off(M(yard, "rana"), "noor", "left")
    said = "Your passphrase was set with a code from Rana"
    with pytest.raises(Denied, match=said):
        yard.approve_switch_off(M(yard, "amara"), "noor")
    assert said in _get(yard, "amara", "/team/noor") and "approve-disable" not in _get(yard, "amara", "/team/noor")
    yard.set_passphrase(M(yard, "amara"), "amara", "one of my own, long enough", current="a first long passphrase")
    yard.approve_switch_off(M(yard, "amara"), "noor")
    assert yard.member("noor")["status"] == "disabled"


def test_a_credential_or_an_unused_code_of_the_asker_stands_in_the_way_too(yard):  # noqa: F811
    yard.request_switch_off(M(yard, "rana"), "noor", "left")
    yard.db.tokens.insert({"_id": "t1", "token_hash": "t1", "member": "amara", "issued_by": "rana", "revoked": 0, "label": "",
                           "created_at": "2026-01-01T00:00:00Z", "scope": "api"})
    with pytest.raises(Denied, match="still in use. Revoke it"):
        yard.approve_switch_off(M(yard, "amara"), "noor")
    yard.db.tokens.set("t1", {"revoked": 1})
    yard.db.setup_codes.insert({"_id": "c1", "code_hash": "c1", "member": "amara", "issued_by": "rana", "used_at": None,
                                "expires_at": "2099-01-01T00:00:00Z"})
    with pytest.raises(Denied, match="not used yet"):
        yard.approve_switch_off(M(yard, "amara"), "noor")
    yard.db.setup_codes.set("c1", {"expires_at": "2000-01-01T00:00:00Z"})
    yard.approve_switch_off(M(yard, "amara"), "noor")
