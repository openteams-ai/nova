"""What a person's chat asks that waits for one yes on a page (``nova/chat_asks.py``, #790)."""
import pytest

import test_doable_everyday as chat
from conftest import M, private
from nova import acting, chat_asks, seed
from nova.hub import Conflict, Denied, NotFound
from tasks_yard import a_yard, space, task
from test_doable import ok
from test_work_handoff import get, post
from nova.web.server import App


@pytest.fixture
def yard(tmp_path_factory, monkeypatch):
    """The yard, where whoever may see a task may limit it."""
    hub = a_yard(tmp_path_factory, monkeypatch, key="tasks-chat-asks",
                 edit=lambda doc: doc["access"]["schemes"]["tasks"].update(limit=["everyone"]))
    home = space(hub, "Website")
    return hub, home, task(hub, home, "Paint the sign")


def says_yes(hub, who, aid, yes=True):
    me = M(hub, who)
    with acting.at_a_page(me):
        return chat_asks.answer(hub, me, aid, yes)


def waiting(hub, who, about=None) -> list[str]:
    me = M(hub, who)
    with acting.at_a_page(me):
        return [r["_id"] for r in chat_asks.waiting(hub, me, about)]


def limiter(hub, ref) -> str:
    """Somebody who may limit the record, at a page."""
    return next(m["id"] for m in hub.members("person") if m["status"] == "active" and hub.limits_told(M(hub, m["id"]), ref).may)


def shut(hub, ref) -> dict:
    who = limiter(hub, ref)
    return ok(chat.do(hub, who, "record.limit", ref, kind="see", people=["bo", who] if who != "bo" else ["bo"], why="Only us"))


def test_a_limit_a_chat_asks_for_holds_only_after_a_yes_on_the_page(yard):  # noqa: F811
    hub, _, sign = yard
    who = limiter(hub, sign)
    out = shut(hub, sign)
    assert out["done"] is False and out["link"] == f"/records/{sign}" and hub.read_record(M(hub, "finn"), sign)
    aid, = waiting(hub, who, f"/records/{sign}")
    assert shut(hub, sign)["link"] == out["link"] and len(waiting(hub, who)) == 1   # the same asked again is one
    aid, = waiting(hub, who)
    with pytest.raises(Denied, match="signed in on a page"):
        chat_asks.answer(hub, M(hub, who), aid, True)   # nobody at a page: a token, a tool, the command line
    with pytest.raises(Denied):
        chat_asks.answer(hub, M(hub, who), aid, False)   # nor a no
    with acting.at_a_page(M(hub, who)), acting.acting_for(hub, M(hub, who), "desk-model") as me, pytest.raises(Denied):
        chat_asks.answer(hub, me, aid, True)
    says_yes(hub, who, aid)
    with pytest.raises(Denied):
        hub.read_record(M(hub, "finn"), sign)
    assert waiting(hub, who) == []
    assert hub.db.events.find_one({"action": "limit.set", "subject": sign})["actor"] == who
    assert hub.db.events.find_one({"action": "access.asked_in_chat", "subject": sign})["data"]["by_chat_of"] == who


def test_no_is_no_and_a_reader_without_the_record_sees_nothing(yard):  # noqa: F811
    hub, _, sign = yard
    who = limiter(hub, sign)
    shut(hub, sign)
    aid, = waiting(hub, who)
    private(hub, sign, [who])
    assert waiting(hub, "finn") == []
    with pytest.raises(NotFound):
        says_yes(hub, "finn", aid)
    with pytest.raises(Conflict):   # what it was worked out from changed
        says_yes(hub, who, aid)
    shut(hub, sign)
    aid, = waiting(hub, who)
    says_yes(hub, who, aid, False)
    assert waiting(hub, who) == [] and not hub.db.events.find_one({"action": "access.asked_in_chat"})


def test_it_dies_with_time_with_the_record_and_with_the_right(yard, monkeypatch):  # noqa: F811
    hub, home, sign = yard
    who = limiter(hub, sign)
    shut(hub, sign)
    aid, = waiting(hub, who)
    with monkeypatch.context() as m:
        m.setattr(chat_asks, "DAYS", -1)
        assert waiting(hub, who) == []
    with monkeypatch.context() as m:
        m.setattr(chat_asks, "_could", lambda h, person, kind, a: "no" if person["id"] == who else None)
        assert waiting(hub, who) == []
        with pytest.raises(NotFound):
            says_yes(hub, who, aid)
    other = task(hub, home, "Sand the hull")
    shut(hub, other)
    hub.engine.cancel(M(hub, "bo"), hub.db.runs.find_one({"record": other})["_id"], "twice")
    hub.delete_record(M(hub, who), other, why="twice", expected_version=None)
    assert not hub.db.chat_asks.find_one({"ref": other})


def test_only_a_persons_chat_makes_one(yard):  # noqa: F811
    hub, _, sign = yard
    who = limiter(hub, sign)
    args = {"ref": sign, "kind": "see", "lift": False, "people": [who], "groups": [], "why": ""}
    with pytest.raises(Denied, match="own chat"):
        chat_asks.make(hub, M(hub, who), "limit", args)   # no chat behind it: an automation, a run
    agent = next(m for m in hub.members("agent"))
    with acting.acting_for(hub, agent, "desk-model") as me, pytest.raises(Denied, match="own chat"):
        chat_asks.make(hub, me, "limit", args)
    assert not hub.db.chat_asks.find_one({})


def test_a_members_groups_and_state_wait_for_a_yes(yard):  # noqa: F811
    hub, _, _ = yard
    boss = next(m["id"] for m in hub.members("person") if hub.can(M(hub, m["id"]), "member_admin", "organization:main"))
    other = plain(hub)
    out = ok(chat.do(hub, boss, "member.status", member=other, status="disabled"))
    assert out["link"] == f"/team/{other}" and hub.member(other)["status"] == "active"
    aid, = waiting(hub, boss, f"/team/{other}")
    says_yes(hub, boss, aid)
    assert hub.member(other)["status"] == "disabled"
    assert "member.status" not in chat.offered(hub, "bo")


def test_the_page_shows_what_waits_and_takes_the_press(yard):  # noqa: F811
    hub, _, sign = yard
    who = limiter(hub, sign)
    shut(hub, sign)
    aid, = waiting(hub, who)
    app = App(hub, dev=True)
    at = f"/records/{sign}"
    code, _, page = get(app, at, who)
    assert code == 200 and "asked in" in page and "Only us" in page and f"/asks/{aid}/yes" in page and "Who sees it, once saved" in page
    assert "a model wrote them" in page
    assert "Asked in your chat" in get(app, "/your-work", who)[2]
    with_token = app.handle("POST", f"/asks/{aid}/yes", {"authorization": f"Bearer {hub.issue_token(M(hub, who), who, 'test')}"}, b"")
    assert with_token[0] == 403 and hub.db.chat_asks.find_one({"_id": aid})
    code, head, _ = post(app, f"/asks/{aid}/yes", who)
    assert code == 303 and dict(head).get("Location") == at and not hub.db.chat_asks.find_one({})


def test_a_seed_carries_none_of_them():
    assert "chat_asks" in seed.SERVER_COLLECTIONS


def plain(hub) -> str:
    """Somebody who is no policy owner."""
    return next(m["id"] for m in hub.members("person") if not hub.is_policy_owner(M(hub, m["id"])))


def manager(hub) -> str:
    return next(m["id"] for m in hub.members("person") if hub.can(M(hub, m["id"]), "member_admin", "organization:main"))


def test_groups_and_a_new_member_wait_too(yard):  # noqa: F811
    hub, _, _ = yard
    boss, other = manager(hub), plain(hub)
    before = hub.member(other)["roles"]
    ok(chat.do(hub, boss, "member.groups", member=other, groups=[]))
    ok(chat.do(hub, boss, "member.add", name="Ned Roy", kind="person", id="ned", why="Starts Monday"))
    assert hub.member(other)["roles"] == before and hub.db.members.get("ned") is None
    app = App(hub, dev=True)
    team = get(app, "/team", boss)[2]
    assert "Adds <b>Ned Roy</b>" in team and "(a model wrote them):</p><blockquote class=\"chat-words\">Starts Monday</blockquote>" in team
    if before:
        assert "loses:" in get(app, f"/team/{other}", boss)[2]
    for aid in waiting(hub, boss):
        says_yes(hub, boss, aid)
    assert hub.member("ned")["name"] == "Ned Roy" and hub.member(other)["roles"] == []
    assert "nobody changes their own groups" in chat.refused(chat.do(hub, boss, "member.groups", member=boss, groups=[]), "denied")


def test_only_the_person_whose_chat_asked_sees_and_answers_it(yard):  # noqa: F811
    """Another who may do the same is not shown it: they would be the author of a proposal that the asker could then approve."""
    hub, _, sign = yard
    asker = limiter(hub, sign)
    other = next(m["id"] for m in hub.members("person") if m["status"] == "active" and m["id"] != asker and hub.limits_told(M(hub, m["id"]), sign).may)
    shut(hub, sign)
    aid, = waiting(hub, asker)
    app = App(hub, dev=True)
    assert waiting(hub, other) == [] and f"/asks/{aid}" in get(app, f"/records/{sign}", asker)[2] and f"/asks/{aid}" not in get(app, f"/records/{sign}", other)[2]
    for yes in (True, False):
        with pytest.raises(NotFound):
            says_yes(hub, other, aid, yes)
    assert waiting(hub, asker) == [aid]


def test_a_setting_waits_and_a_secret_is_none_of_them(yard):  # noqa: F811
    hub, _, _ = yard
    owner = next(m["id"] for m in hub.members("person") if hub.is_policy_owner(M(hub, m["id"])))
    key = next(k for k in hub.organization_editable() if k == "name")
    out = ok(chat.do(hub, owner, "organization.settings", setting=key, value="Harbour Yard"))
    assert out["link"] == "/settings/organization" and hub.organization.get("name") != "Harbour Yard"
    assert "Harbour Yard" in get(App(hub, dev=True), "/settings/organization", owner)[2]
    aid, = waiting(hub, owner)
    says_yes(hub, owner, aid)
    assert hub.organization.get("name") == "Harbour Yard"
    assert chat.do(hub, owner, "organization.settings", setting="tapas_secret", value="x")["isError"]
    for action, link in (("organization.export", "/settings/organization"), ("connection.ask", "/settings/connections")):
        assert ok(chat.do(hub, owner, action))["link"] == link
    assert not {"organization.settings", "organization.export", "organization.pages", "connection.ask"} & set(chat.offered(hub, plain(hub)))


def test_a_group_is_proposed_as_on_the_page(yard):  # noqa: F811
    hub, _, _ = yard
    owner = next(m["id"] for m in hub.members("person") if hub.is_policy_owner(M(hub, m["id"])))
    assert chat.do(hub, plain(hub), "group.new", name="Riggers")["isError"]
    ok(chat.do(hub, owner, "group.new", name="Riggers", people=[plain(hub)]))
    assert not any(n == "Riggers" for n in hub.group_names().values()) and hub.policy_waiting()
    can = chat.offered(hub, owner)["policy.withdraw"]["needs"][0]["choices"]
    ok(chat.do(hub, owner, "policy.withdraw", change=next(iter(can))))
    assert not hub.policy_waiting()


def test_a_new_group_is_for_whoever_the_chat_says_as_on_the_page(yard):  # noqa: F811
    hub, _, _ = yard
    owners = [m["id"] for m in hub.members("person") if m["status"] == "active" and hub.is_policy_owner(M(hub, m["id"]))]
    owner, mate = owners[0], plain(hub)
    assert set(chat.offered(hub, owner)["group.new"]["needs"][3]["choices"]) == {"anyone", "people", "agents"}
    assert chat.do(hub, owner, "group.new", name="Riggers", who_can="robots")["isError"]
    refused = chat.do(hub, owner, "group.new", name="Riggers", who_can="agents", people=[mate])
    assert refused["isError"] and "only agents can be in this group" in refused["content"][0]["text"]
    for name, who, words in (("Riggers", "people", "Only people may be in it"), ("Bots", "agents", "Only agents and services can be in it"),
                             ("Crewmates", None, "An agent or a service may be put in it too")):
        ok(chat.do(hub, owner, "group.new", name=name, **({"who_can": who} if who else {}), **({"people": [mate]} if who != "agents" else {})))
        row = next(r for r in hub.policy_waiting("group") if r["payload"]["name"] == name)
        assert any(words in line for line in hub.policy_words(row)["lines"])
        assert words in get(App(hub, dev=True), "/settings/access?by=group", owner)[2]
    row = next(r for r in hub.policy_waiting("group") if r["payload"]["name"] == "Riggers")
    hub.approve_policy(M(hub, owners[1]), "group", row["key"], row["version"])
    assert hub.role_people_only(row["key"]) and row["key"] in M(hub, mate)["roles"]
    with acting.acting_for(hub, M(hub, mate), "desk-model") as held:
        assert row["key"] not in held["roles"]   # a group for people only is not their chat's


def test_a_limit_nobody_can_open_is_only_a_link_and_the_chat_is_not_told_there_is_one(yard, monkeypatch):  # noqa: F811
    hub, _, ref = yard
    owner = next(m["id"] for m in hub.members("person") if hub.is_organization_owner(M(hub, m["id"])))
    asked = []
    monkeypatch.setattr(hub, "stuck_limits", lambda who: asked.append(who) or [])
    line = chat.offered(hub, owner)["organization.limit"]
    out = ok(chat.do(hub, owner, "organization.limit"))
    assert out["link"] == "/settings/limits" and not line.get("needs") and not asked and ref not in str((line, out))
    assert "organization.limit" not in chat.offered(hub, plain(hub))
