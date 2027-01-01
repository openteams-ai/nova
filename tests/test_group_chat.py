"""A group for people only that a person's own chat may act with (#790): off by default, proposed and approved as a new group
is, and adding what the group gives and nothing else. Signing, deciding and approving stay a person's."""

import json

import pytest

from conftest import at_a_page  # noqa: F401 - a limit is set at a page
from mcp_yard import CLIENT, call, ok, overlay, refused, yard
from nova import acting, mcp, mcp_reading
from nova.hub import Denied, Invalid
from nova.web.server import App
from test_view_records import page as view_page

HM = "harbour-master"


def _state(wid, sid, work):
    return {"id": sid, "label": sid, "tone": "active", "work": [{"id": wid, "title": wid, **work}]}


def _workflow(wid, work):
    ends = ("done", "dropped") if work["kind"] == "gate" else ("done",)   # (a decision chooses between two)
    return {"id": wid, "title": wid, "record": "Dispute", "summary": wid, "start": {"to": "open"},
            "state": [_state(wid, "open", work), *({"id": x, "label": x, "tone": "done", "terminal": True} for x in ends)],
            "edge": [{"id": f"{wid}-{x}", "from": "open", "to": x} for x in ends]}


NOTE = {"kind": "task", "fields": [{"name": "note", "type": "text"}]}
WORKFLOWS = (_workflow("look", NOTE), _workflow("rule", {"kind": "gate", "signer": "person", "meaning": "I rule so"}),
             _workflow("mind", {**NOTE, "persons_only": True}),
             _workflow("both", NOTE),      # two groups take it: the dock office, and the harbour master
             {**_workflow("later", NOTE), "state": [_state("first", "open", NOTE), _state("second", "next", NOTE),
                                                    {"id": "done", "label": "Done", "tone": "done", "terminal": True}],
              "edge": [{"id": "later-next", "from": "open", "to": "next"}, {"id": "later-done", "from": "next", "to": "done"}]})


def _change(pack):
    pack["requires"] = ["spaces"]
    pack["access"]["schemes"]["spaces"] = {"view": ["everyone"], "create": ["yard-lead"], "edit": [HM], "delete": [HM], "move": [HM]}
    for w in WORKFLOWS:
        pack["access"]["workflows"][w["id"]] = {"start": [HM], "exits": {e["id"]: [HM] for e in w["edge"]}}
    pack["access"]["workflows"]["both"]["exits"]["both-done"] = ["dock-office", HM]
    pack["access"]["workflows"]["later"]["exits"]["later-next"] = ["dock-office"]
    pack["members"].append({"id": "tom", "name": "Tom Gagnon", "groups": [HM]})
    pack["members"] = [{**m, "groups": [*m["groups"], "yard-lead"]} if m["id"] == "olive" else m for m in pack["members"]]


def _build(hub):
    olive = hub.member("olive")
    dispute = f"Dispute/{hub.create_record(olive, 'Dispute', {'what': 'A fender'})['id']}"
    space = f"Space/{hub.create_record(olive, 'Space', {**hub.space_defaults('Space'), 'name': 'Bay'})['id']}"
    runs = {w["id"]: hub.engine.start(olive, w["id"], record=dispute)["id"] for w in WORKFLOWS}
    holder = f"Holder/{hub.create_record(olive, 'Holder', {'name': 'R. Sall', 'berth': 'C14'})['id']}"
    return {"dispute": dispute, "space": space, "holder": holder, **runs}


@pytest.fixture
def harbour():
    return yard("group_chat", overlay("group-chat", workflows=WORKFLOWS, change=_change), _build)


def item(hub, run):
    return next(i for i in hub.db.items.find({"run_id": run, "status": "open"}))


def a_notice(hub, ids):
    """A notice addressed to the group, on a piece of work there is."""
    notice = {**item(hub, ids["both"]), "_id": "a-notice", "id": "a-notice", "kind": "notice", "role": HM, "assignee": None,
              "claimed_by": None, "given": ids["dispute"], "step_id": None, "n": 10_000}
    hub.db.items.insert(notice)


def opened(hub, flag=True):
    """The flag proposed by one policy owner and approved by another."""
    first, second = hub.policy_owners()[:2]
    p = hub.propose_group_chat(first, HM, flag)
    hub.approve_policy(second, "group_chat", HM, p["version"])


def table(hub, ids) -> set[tuple]:
    """Everything each person's chat may: the groups it stands in, the lists that let it, and the tools it is offered."""
    out = set()
    for m in hub.members("person"):
        with acting.acting_for(hub, m, CLIENT) as me:
            out |= {(m["id"], "group", g) for g in me.get("roles") or []}
            for t in hub.record_types():
                out |= {(m["id"], a, t) for a in ("view", "create", "edit", "delete", "move") if hub.is_listed(me, *hub._tuple_of(a, ("type", t)))}
            for w in hub.workflows():
                wid = w["workflow"].id
                if hub.is_listed(me, *hub._tuple_of("start", ("workflow", wid))):
                    out.add((m["id"], "start", wid))
            for i in hub.db.items.find({"run_id": {"$in": [ids[w["id"]] for w in WORKFLOWS]}, "status": "open"}):
                if not acting.hides_item(hub, me, hub.engine.item(i["_id"])):
                    out.add((m["id"], "item", i["_id"]))
            out |= {(m["id"], "notice", n["id"]) for n in acting.notices_for_model(hub, me)["notices"]}
            for w in WORKFLOWS:
                run = hub.engine.run(ids[w["id"]])
                out |= {(m["id"], "step", f"{w['id']} {r['step']}") for r in mcp_reading._one_run(hub, me, run) if r.get("step")}
            for sid in ("organization", "core", "setup"):
                out |= {(m["id"], "tool", f"{sid}.{t['name']}") for t in mcp.tools(hub, sid, me)}
    return out


# ------------------------------------------------------------------------------------------------ the flag
def test_a_chat_stands_outside_the_group_until_it_is_opened_and_then_gets_what_the_group_gives(harbour):
    hub, ids = harbour
    a_notice(hub, ids)
    before = table(hub, ids)
    assert not [r for r in before if r[0] == "olive" and r[2] == HM] and ("olive", "view", "Dispute") not in before
    opened(hub)
    after = table(hub, ids)
    assert before <= after and {who for who, _, _ in after - before} == {"olive", "tom"}   # those in it, and nothing lost
    gained = after - before
    assert ("olive", "group", HM) in gained and {(a, t) for _, a, t in gained if t == "Dispute"} == {
        (a, "Dispute") for a in ("view", "create", "edit", "delete", "move")}
    assert {t for _, a, t in gained if a == "start"} == {"look", "rule", "mind", "both", "later"}
    own = {(a, t) for t in hub.record_types() for a in ("view", "create", "edit", "delete", "move")
           if hub.is_listed(hub.member("olive"), *hub._tuple_of(a, ("type", t)))}
    assert {(a, t) for _, a, t in gained if a in ("view", "create", "edit", "delete", "move")} <= own   # no more than the person
    opened(hub, False)
    assert table(hub, ids) == before


def test_its_work_is_shown_and_done_while_a_signature_a_decision_and_work_for_people_stay_theirs(harbour):
    hub, ids = harbour
    look, rule, mind = (item(hub, ids[w]) for w in ("look", "rule", "mind"))

    def inbox():
        return {i["id"] for i in ok(call(hub, "olive", "list_inbox", sid="core", model=True))["items"]}
    assert not {look["_id"], rule["_id"], mind["_id"]} & inbox()
    assert hub.engine.item(look["_id"])["role"] == HM
    opened(hub)
    assert look["_id"] in inbox() and not {rule["_id"], mind["_id"]} & inbox()
    for gate in (rule, mind):
        refused(call(hub, "olive", "claim_item", {"item": gate["_id"]}, sid="core", model=True), "denied", "invalid")
    with acting.acting_for(hub, hub.member("olive"), CLIENT) as me:
        with pytest.raises(Denied):
            hub.engine.decide(me, rule["_id"], "rule-done")
    ok(call(hub, "olive", "complete_item", {"item": look["_id"], "output": {}}, sid="core", model=True))


def test_a_chat_approves_nothing_whatever_it_is_opened_to(harbour):
    hub, _ = harbour
    opened(hub)
    first, second = hub.policy_owners()[:2]
    p = hub.propose_group_chat(first, HM, False)
    with acting.acting_for(hub, second, CLIENT) as me:
        with pytest.raises(Denied, match="only a person does this"):
            hub.approve_policy(me, "group_chat", HM, p["version"])
    assert hub.db.roles.get(HM)["chat_may_act"] == 1


def test_every_kind_of_approval_refuses_a_chat(harbour):
    """Not only those of policies: a person's groups, switching somebody off, an agent's profile, who connects, and a retirement too."""
    hub, _ = harbour
    opened(hub)
    first, second = hub.policy_owners()[:2]
    other = next(m for m in hub.members("person") if m["id"] not in (first["id"], second["id"]))
    agent = hub.members("agent")[0]
    hub.db.set_setting(f"role_request:{other['id']}", {"by": first["id"], "roles": [*other["roles"]], "reason": "", "at": "2026-01-01T00:00:00Z"})
    hub.request_switch_off(first, other["id"], "leaves")
    mcp.ask_access(hub, first, "core", roles=[HM], reason="to try", acknowledged=True)
    hub.db.set_setting(f"retire_request:workflow:{WORKFLOWS[0]['id']}", {"version": 1, "by": first["id"], "reason": "old", "at": "2026-01-01T00:00:00Z"})
    v = hub.propose_agent_profile(first, agent["id"], {"max_risk": "medium", "thinking": "high"})["version"]
    with acting.acting_for(hub, second, CLIENT) as me:
        for approve in (lambda: hub.approve_roles(me, other["id"]), lambda: hub.approve_switch_off(me, other["id"]), lambda: mcp.approve_access(hub, me, "core"),
                        lambda: hub.approve_retirement(me, "workflow", WORKFLOWS[0]["id"]), lambda: hub.approve_agent_profile(me, agent["id"], v)):
            with pytest.raises(Denied, match="only a person does this"):
                approve()


def test_who_proposes_and_approves_it(harbour):
    hub, _ = harbour
    first, second = hub.policy_owners()[:2]
    with pytest.raises(Denied):
        hub.propose_group_chat(hub.member("sarah"), HM, True)
    with pytest.raises(Invalid, match="does not act with this group"):
        hub.propose_group_chat(first, HM, False)
    with pytest.raises(Invalid, match="only a group for people only"):
        hub.propose_group_chat(first, "shipwright", True)
    with pytest.raises(Invalid, match="agent sponsors"):
        hub.propose_group_chat(first, "agent-sponsor", True)
    p = hub.propose_group_chat(first, HM, True)
    assert "Signing, deciding and approving stay theirs." in " ".join(hub.policy_words(p)["lines"])
    with pytest.raises(Denied):
        hub.approve_policy(first, "group_chat", HM, p["version"])   # not who proposed it
    assert not hub.db.roles.get(HM).get("chat_may_act")


def test_a_newer_definition_that_changes_who_the_group_is_for_closes_it(harbour):
    hub, _ = harbour
    opened(hub)
    for people_only in (False, True):
        hub._sync_people_only(hub.member("olive"), [{"id": HM, "people_only": people_only}])
    assert hub.role_shut_to_chat(HM)


def test_the_groups_page_says_what_it_opens_and_takes_the_proposal(harbour, at_a_page):  # noqa: F811
    hub, _ = harbour
    app = App(hub, dev=True)
    first = hub.policy_owners()[0]

    def page(gid):
        return view_page(app, f"/records/UserGroup/{gid}", first["id"])
    assert "own chat may act with this group" not in page("shipwright") and "own chat may act with this group" in page(HM)
    assert "Signing, deciding and approving stay theirs." in page(HM)
    assert "what a chat reads goes to the model it runs on" in page(HM)
    with acting.acting_for(hub, first, CLIENT) as me:
        ok(mcp.call_tool(hub, "core", me, "do_it", {"action": "group.chat", "with": {"group": HM, "chats": "may"}}))
    assert [r["key"] for r in hub.policy_waiting("group_chat")] == [HM] and "Let chats act" in page(HM)


def test_work_two_groups_take_a_notice_of_the_group_and_a_step_not_reached(harbour):
    hub, ids = harbour
    both = item(hub, ids["both"])
    assert both["role"] == "dock-office"
    a_notice(hub, ids)
    run = hub.engine.run(ids["later"])

    def seen():
        with acting.acting_for(hub, hub.member("tom"), CLIENT) as tom:
            return (both["_id"] in {i["id"] for i in ok(mcp.call_tool(hub, "core", tom, "list_inbox", {}))["items"]},
                    "a-notice" in {n["id"] for n in acting.notices_for_model(hub, tom)["notices"]},
                    "second" in {r.get("step") for r in mcp_reading._one_run(hub, tom, run)},
                    "a group for people only" in hub.restore_in_words(tom, ids["dispute"]))
    assert seen() == (False, False, False, True)
    opened(hub)
    assert seen() == (True, True, True, False)


def test_a_chat_of_somebody_not_in_the_group_is_shown_nothing_more(harbour):
    """Also what is handed to that person by name, on a record they may open."""
    hub, ids = harbour
    a_notice(hub, ids)
    hub.db.runs.set(ids["both"], {"record": ids["holder"], "subject": None})   # its work is about a record sarah may open
    hub.db.items.set("a-notice", {"assignee": "sarah", "given": ids["holder"]})
    work = {"kind": "task", "role": HM, "step_id": None, "run_id": "none"}

    def told(who):
        with acting.acting_for(hub, hub.member(who), CLIENT) as me:
            return (not acting.hides_item(hub, me, work, {"version": 1, "record": ids["holder"]}),
                    "a-notice" in {n["id"] for n in acting.notices_for_model(hub, me)["notices"]})
    assert told("sarah") == (False, False) and told("olive")[0] is False
    opened(hub)
    assert told("sarah") == (False, False) and told("olive")[0] is True


def test_a_chat_takes_nothing_out_of_force_and_reviews_no_code(harbour):
    hub, _ = harbour
    opened(hub)
    first, second = hub.policy_owners()[:2]
    hub.db.set_setting("retire_ask:Dispute/x", {"by": first["id"], "at": "2026-01-01T00:00:00Z", "reason": "old", "rule": [True, False]})
    assert hub.retires_now(second, "Dispute/x")
    with acting.acting_for(hub, second, CLIENT) as me:
        assert not hub.retires_now(me, "Dispute/x")
        for review in (hub.approve_module_code, hub.approve_connector_code):
            with pytest.raises(Denied, match="only a person does this"):
                review(me, "anything")


# ------------------------------------------------------------------------------------------------ a view
LINKS = [{"kind": "links", "title": "Go to", "links": [{"label": "The calendar", "href": "/schedule"}]}]


def test_a_view_the_space_takes_from_people_alone_is_kept_outside_it_for_its_person(harbour):
    hub, ids = harbour
    said = call(hub, "olive", "create_view", {"name": "Boats here", "space": ids["space"], "widgets": LINKS}, model=True)
    assert "saved outside the space" in said["content"][0]["text"] and "choose the space" in said["content"][0]["text"]
    proposed = call(hub, "olive", "propose_change", {"kind": "view", "id": "other", "space": ids["space"],
                                                          "text": json.dumps({"id": "other", "title": "Other", "widget": LINKS})},
                       sid="setup", model=True)
    assert "saved outside the space" in proposed["content"][0]["text"]
    sarah = hub.member("sarah")
    for vid in ("boats-here", "other"):
        v = hub.view(vid)
        assert not v.space and hub.view_out_of_sight(sarah, v) and not hub.view_out_of_sight(hub.member("olive"), v)
    assert hub.copy_view(hub.member("olive"), "boats-here", ids["space"])["ref"]   # the person puts it in
    assert "Copy to another space" in view_page(App(hub, dev=True), "/views/boats-here", "olive")


def test_a_view_goes_into_the_space_once_the_group_is_opened(harbour):
    hub, ids = harbour
    opened(hub)
    said = call(hub, "olive", "create_view", {"name": "Boats there", "space": ids["space"], "widgets": LINKS}, model=True)
    assert "outside" not in said["content"][0]["text"] and hub.view("boats-there").space == ids["space"]
