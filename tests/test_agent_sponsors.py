"""Agent sponsors, the one group Nova makes itself (#773, ``nova/groups.py``): who answers for an agent or a service is somebody in it, and
nobody else, by themselves or named by somebody; how they leave it; and an organization from before it. The boatyard: Una and Finn are its
owners and in the group, Mel and Bo are not. Sarah and David are added here."""

import json

import pytest

from conftest import M, notices_told, snapshot_hub
from nova import acting, cli
from nova.groups import SPONSORS
from nova.hub import Denied, Hub, Invalid
from test_agent_skills import _app
from test_core_is_neutral import NEUTRAL
from test_groups_access import a_yard
from test_web import call, server, token  # noqa: F401

GROUP = f"/records/UserGroup/{SPONSORS}"
OUTSIDE = "Sarah Martin is not in Agent sponsors: put them in that group first"


@pytest.fixture
def hub(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("neutral-agent-sponsors", NEUTRAL, _build)


def _build(h):
    h.install(NEUTRAL)
    for mid, name in (("sarah", "Sarah Martin"), ("david", "David Wilson")):
        h.add_member(M(h, "una"), {"id": mid, "kind": "person", "name": name, "roles": []})


def agent(sponsor, mid="helper", kind="agent"):
    return {"id": mid, "kind": kind, "name": mid.title(), "sponsor": sponsor, "roles": []}


def holders(hub) -> set[str]:
    return {m["id"] for m in hub.group_members(SPONSORS)}


def put(hub, mid, on=True, by="una"):
    rest = [r for r in M(hub, mid)["roles"] if r != SPONSORS]
    return hub.set_roles(M(hub, by), mid, [*rest, SPONSORS] if on else rest)


def sponsored(hub, mid) -> set[str]:
    return {m["id"] for m in hub.members() if m["sponsor"] == mid}


# ------------------------------------------------------------------------------------------------ who may be named
def test_whoever_is_in_the_group_adds_an_agent_and_is_its_sponsor(hub):
    una = M(hub, "una")
    assert hub.add_member(una, agent("una"))["sponsor"] == "una"   # by themselves
    assert hub.add_member(una, agent("finn", "feed", "service"))["sponsor"] == "finn"
    assert hub.set_sponsor(una, "feed", "una")["sponsor"] == "una"   # and they take one over
    assert hub.authenticate(hub.issue_token(una, "helper", "its key"))["id"] == "helper"


@pytest.mark.parametrize("way", ["added", "a service", "changed", "handed over", "the web", "the api", "the command line"])
def test_nobody_outside_the_group_is_a_sponsor_however_they_are_named(hub, server, monkeypatch, capsys, way):  # noqa: F811
    una = M(hub, "una")
    if way in ("added", "a service"):
        with pytest.raises(Invalid, match=OUTSIDE):
            hub.add_member(una, agent("sarah", kind="service" if way == "a service" else "agent"))
    elif way == "changed":
        with pytest.raises(Invalid, match=OUTSIDE):
            hub.set_sponsor(una, "yard-agent", "sarah")
    elif way == "handed over":
        put(hub, "sarah")
        hub.add_member(una, agent("sarah"))
        for ask in (hub.set_status, lambda who, mid, _, why, **k: hub.request_switch_off(who, mid, why, **k)):   # by one, and as one asks another
            with pytest.raises(Invalid) as no:
                ask(una, "sarah", "disabled", "left", hand_over={"helper": "david"})
            assert any("David Wilson is not in Agent sponsors" in p for p in no.value.problems)
        assert M(hub, "sarah")["status"] == "active"
        assert hub.set_status(una, "sarah", "disabled", "left", hand_over={"helper": "una"})["handed_over"] == {"helper": "una"}   # the one who does it too
        return
    elif way == "the web":
        code, page = _app(hub, "una")("POST", "/team", {"kind": "agent", "name": "Helper", "sponsor": "sarah"})
        assert code == 422 and OUTSIDE in page
    elif way == "the api":
        code, said = call(server, "POST", "/api/members", token(hub, "una"), agent("sarah"))
        assert code >= 400 and OUTSIDE in json.dumps(said)
    else:
        monkeypatch.setattr(cli, "build_hub", lambda args, pack=None: hub)
        with pytest.raises((SystemExit, Invalid)) as no:
            cli.main(["member", "add", "helper", "Helper", "--kind", "agent", "--sponsor", "sarah", "--as", "una"])
        assert OUTSIDE in str(no.value) + capsys.readouterr().err
    assert not hub.db.members.exists({"_id": "helper"}) and not sponsored(hub, "sarah")


def test_being_put_in_it_is_an_ordinary_change_and_gives_no_access(hub):
    before = hub.reach_beyond(M(hub, "sarah"), "yard-agent")
    put(hub, "sarah")
    assert SPONSORS in M(hub, "sarah")["roles"] and not hub.role_request("sarah")   # at once: it waits for nobody
    assert before and hub.reach_beyond(M(hub, "sarah"), "yard-agent") == before
    with pytest.raises(Denied, match="does not reach what Estimating agent does"):   # a sponsor goes on needing what the agent has
        hub.set_sponsor(M(hub, "una"), "yard-agent", "sarah")
    with pytest.raises(Denied, match="nobody changes their own groups"):   # nor does anybody put themselves in it
        put(hub, "finn", by="finn")


@pytest.mark.parametrize("mid", ["yard-agent", "dock-portal"])
def test_no_agent_and_no_service_is_put_in_it(hub, mid):
    with pytest.raises(Denied, match="is not a person, and Agent sponsors is for people only"):
        put(hub, mid)
    with pytest.raises(Denied, match="for people only"):
        hub.add_member(M(hub, "una"), {**agent("una"), "roles": [SPONSORS]})
    assert mid not in holders(hub)


def test_the_forms_offer_the_people_in_it_and_say_where_to_put_somebody(hub):
    una = _app(hub, "una")
    offers = lambda page: page.split('<select name="sponsor"', 1)[1].split("</select>", 1)[0]   # noqa: E731
    new = una("GET", "/team/new")[1]
    assert 'value="una"' in offers(new) and 'value="finn"' in offers(new) and "sarah" not in offers(new) and GROUP in new
    hub.add_member(M(hub, "una"), agent("una"))   # in no group: anybody reaches what it does
    change = una("GET", "/team/helper")[1]
    assert 'value="una" selected' in offers(change) and 'value="finn"' in offers(change) and "sarah" not in offers(change) and GROUP in change
    hub.authz.delete(hub.authz.read(obj=f"group:{SPONSORS}", relation="member"))
    empty = una("GET", "/team/new")[1]
    assert "Nobody is in the group" in empty and GROUP in empty and "una" not in offers(empty)


# ------------------------------------------------------------------------------------------------ leaving it
@pytest.mark.parametrize("then", ["a new sponsor", "it stops"])
def test_whoever_sponsors_something_leaves_only_once_it_has_another_sponsor_or_stops(hub, then):
    una = M(hub, "una")
    put(hub, "sarah")
    hub.add_member(una, agent("sarah"))
    with pytest.raises(Invalid, match="Sarah Martin sponsors Helper, so stays in Agent sponsors for now: give each a new sponsor") as no:
        put(hub, "sarah", on=False)
    assert no.value.problems and SPONSORS in M(hub, "sarah")["roles"]
    with pytest.raises(Invalid, match="sponsors Helper"):   # whatever calls it: what a second policy owner approves, an upgrade
        hub._apply_roles(una, "sarah", {SPONSORS}, set())
    hub.authz.write([("organization:main", "policy_owner", "member:david")])   # who asks, and a second one approves: refused when asked
    with pytest.raises(Invalid, match="sponsors Helper"):
        hub.set_roles(M(hub, "david"), "sarah", [])
    if then == "a new sponsor":
        hub.set_sponsor(una, "helper", "finn")
    else:
        hub.set_status(una, "helper", "disabled", "no longer needed")
    put(hub, "sarah", on=False)
    assert "sarah" not in holders(hub)
    if then == "it stops":   # and it is not switched on with a sponsor who is out of the group
        with pytest.raises(Invalid, match="sponsor Sarah Martin is not in Agent sponsors"):
            hub.set_status(una, "helper", "active")


def test_a_sign_in_that_no_longer_gives_it_leaves_them_in_it_while_they_sponsor_and_tells_who_manages_members(hub):
    row = hub.propose_sign_in_groups(M(hub, "una"), {"ops": [SPONSORS, "shipwright"]})
    hub.approve_policy(M(hub, "finn"), "sign_in", "sign_in_groups", row["version"])
    sarah = hub.follow_sign_in_groups(M(hub, "sarah"), ["ops"])
    assert {SPONSORS, "shipwright"} <= set(sarah["roles"])
    hub.add_member(M(hub, "una"), agent("sarah"))
    for _ in range(2):   # the second visit says nothing again
        sarah = hub.follow_sign_in_groups(M(hub, "sarah"), [])
        assert sarah["roles"] == [SPONSORS]
    told = notices_told(hub, {"kind": "notice", "output.where": "/team/sarah"})
    assert {t["assignee"] for t in told} == {m["id"] for m in hub.member_admins()} and len(told) == len(hub.member_admins())
    assert "Helper" in told[0]["output"]["summary"] and M(hub, "helper")["status"] == "active"
    hub.set_sponsor(M(hub, "una"), "helper", "finn")
    assert hub.follow_sign_in_groups(M(hub, "sarah"), [])["roles"] == []


# ------------------------------------------------------------------------------------------------ from the start, and from before
def _overlay(tmp_path, monkeypatch, groups):
    def edit(doc):
        doc["members"] += [{"id": "sarah", "name": "Sarah Martin", "groups": groups},
                           {"id": "helper", "kind": "agent", "name": "Helper", "sponsor": "sarah", "groups": [], "profile": {"model": "standin"}}]
    return a_yard(tmp_path, monkeypatch, edit, types=())[0]


def test_an_overlay_names_a_sponsor_who_is_in_the_group_and_its_owner_is(tmp_path, monkeypatch):
    assert holders(_overlay(tmp_path, monkeypatch, [SPONSORS])) == {"una", "finn", "sarah"}


def test_an_overlay_whose_sponsor_is_not_in_the_group_is_not_installed(tmp_path, monkeypatch):
    with pytest.raises(Invalid, match=OUTSIDE):
        _overlay(tmp_path, monkeypatch, [])


@pytest.mark.parametrize("own", [False, True])
def test_an_organization_from_before_gets_the_group_with_whoever_sponsors_now_and_its_owner_in_it_once(hub, own):
    una = M(hub, "una")
    put(hub, "sarah"), put(hub, "david")
    hub.add_member(una, agent("sarah")), hub.add_member(una, agent("david", "resting"))
    hub.set_status(una, "resting", "disabled", "for the winter")
    was = {m["id"]: (m["sponsor"], m["status"]) for m in hub.members() if m["kind"] != "person"}
    # as it was before: no such group, or one of the organization's own that has its id, with an agent in it
    hub.authz.delete(hub.authz.read(obj=f"group:{SPONSORS}", relation="member"))
    hub.db.roles.delete({"_id": SPONSORS})
    if own:
        hub.db.roles.insert({"_id": SPONSORS, "id": SPONSORS, "name": "Agent sponsor", "description": "", "module": "", "people_only": 0,
                             "agents_only": 0, "made_by": "una"})
        hub.authz.write([(f"group:{SPONSORS}", "member", f"member:{m}") for m in ("bo", "yard-agent")])
    hub = Hub(None, database=hub.db)
    assert holders(hub) == {"una", "finn", "sarah"} | ({"bo"} if own else set())   # Una and Finn own it; not David: what they sponsored is off
    assert hub.role(SPONSORS)["name"] == "Agent sponsors" and hub.role_people_only(SPONSORS)
    assert hub.read_record(M(hub, "una"), f"UserGroup/{SPONSORS}")["name"] == "Agent sponsors"
    assert {m["id"]: (m["sponsor"], m["status"]) for m in hub.members() if m["kind"] != "person"} == was
    assert hub.authenticate(hub.issue_token(M(hub, "sarah"), "helper", "its key"))
    hub.set_sponsor(M(hub, "una"), "helper", "finn"), put(hub, "sarah", on=False)
    events = hub.db.events.count({"action": {"$in": ["group.made", "member.roles_changed"]}})
    again = Hub(None, database=hub.db)   # the second time changes nothing: nobody taken out since is put back
    assert again.keep_sponsors_group() == [] and "sarah" not in holders(again)
    assert again.db.events.count({"action": {"$in": ["group.made", "member.roles_changed"]}}) == events and again.track.verify()["ok"]


def test_a_model_that_works_for_somebody_in_the_group_does_not_make_them_a_sponsor(hub):
    with acting.acting_for(hub, M(hub, "una"), "a chat"):
        assert "a model that works for Una" in hub.sponsor_refusal(M(hub, "una"))
    assert hub.sponsor_refusal(M(hub, "una")) is None
