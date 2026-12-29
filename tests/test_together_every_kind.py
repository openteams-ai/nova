"""Definitions of every kind approved as one change (issue #623, ``CatalogMixin.TOGETHER``): what a workflow uses comes into force
with it, all or none; what one approval signs of code is what it signs of it alone; who may write a kind alone may write it with
others, and nobody else; and changes proposed one by one are made one afterwards (``Hub.join_together``). On the equipment loan of
tests/test_check_together.py."""
import copy
import json
import re

import pytest

from conftest import M
from nova import actions, blocks, typecheck
from nova.hub import Denied, Invalid
from test_check_together import FLOW, LOAN, item, kept
from test_propose_together import VIEW, events, notices, proposed, statuses
from test_web import call, server, token  # noqa: F401 - server is a fixture

SCREEN = {"id": "loan-desk", "title": "Loan desk", "tab": [{"label": "Loan", "fields": ["item", "due"]}]}
SKILL = {"id": "loan-letter", "title": "Write a loan letter", "instructions": "Write a short, kind letter about the loan.",
         "output": [{"name": "letter", "type": "text", "required": True}]}
GATE = {"id": "loan-dated", "title": "It says when it is due", "about": "record", "types": ["EquipmentLoan"],
        "must": "record.due != null", "message": "Say when it is due back first."}
BLOCK = {"id": "loan-days", "title": "Days of a loan", "runtime": "python", "summary": "How long it is lent.",
         "code": "def run(input):\n    return {'days': 7}\n",
         "input": [{"name": "item", "type": "string"}], "output": [{"name": "days", "type": "number"}]}
ACTION = {"id": "loan-note", "title": "Tidy a loan", "record": "EquipmentLoan", "params": [], "reads": ["item"],
          "writes": {"set": ["item"]}, "output": [], "code": "def run(input):\n    return {'set': {'item': 'Ladder'}}\n"}
TYPE = {**LOAN, "screens": {"create": "loan-desk"}}


def flow():
    doc = copy.deepcopy(FLOW)
    doc["start"]["do"] = [{"id": "days", "title": "Days", "block": "loan-days", "params": {"item": "{{record.item}}"}, "on_fail": "back"},
                          {"id": "tidy", "title": "Tidy", "action": "own.loan-note", "on_fail": "back"}]
    doc["edge"][0]["gates"] = [{"gate": "loan-dated"}]
    doc["state"][0]["work"][0] = {"id": "lend", "title": "Hand it over", "kind": "task", "skill": "loan-letter", "risk": "low"}
    return doc


# in the order they are put in force, which is not the one they are given in below
KEYS = [("type", "EquipmentLoan"), ("screen", "loan-desk"), ("skill", "loan-letter"), ("gate", "loan-dated"), ("block", "loan-days"),
        ("action", "loan-note"), ("workflow", "equipment-loan"), ("view", "loans-out")]


def every(**instead):
    docs = {"type": TYPE, "screen": SCREEN, "skill": SKILL, "gate": GATE, "block": BLOCK, "action": ACTION, "workflow": flow(),
            "view": VIEW, **instead}
    return [item(kind, doc) for kind, doc in reversed(docs.items()) if doc]


def in_force(hub):
    """Which of them have a version in force."""
    return [key for key in KEYS if hub.db[hub.KINDS[key[0]][0]].exists({hub.KINDS[key[0]][1]: key[1], "status": "active"})]


def alone(hub, kind, doc, by="rana"):
    """Proposed on its own; the version."""
    how = {"workflow": hub.propose_workflow, "block": hub.propose_block, "action": hub.propose_action}
    return (how[kind](M(hub, by), json.dumps(doc)) if kind in how else hub.propose(kind, M(hub, by), json.dumps(doc)))["version"]


def approve_alone(hub, kind, did, version):
    how = {"workflow": hub.approve_workflow, "block": hub.approve_block, "action": hub.approve_action}
    return how[kind](M(hub, "amara"), did, version) if kind in how else hub.approve(M(hub, "amara"), kind, did, version)


# --------------------------------------------------------------------------------------------------- all come into force, or none
def test_a_definition_of_every_kind_comes_into_force_with_the_workflow_that_uses_it(hub):
    assert sorted([*hub.TOGETHER, "setup"]) == sorted(hub.KINDS)   # Setup's own workflow, by which they all go, is proposed by itself
    tid = proposed(hub, every(), by="rana")
    assert [(k, r[hub.KINDS[k][1]]) for k, r in hub.rows_together(tid)] == KEYS and in_force(hub) == []
    hub.approve_together(M(hub, "amara"), tid)
    assert in_force(hub) == KEYS and statuses(hub, tid) == ["active"] * len(KEYS)
    assert hub.workflow("equipment-loan")[0].id == "equipment-loan" and hub.action("loan-note")[0].id == "loan-note"
    assert hub.block("loan-days")[0].id == "loan-days" and hub.verify()["ok"]


def test_when_one_cannot_come_into_force_none_does(hub, monkeypatch):
    tid = proposed(hub, every(), by="rana")
    before, real = kept(hub), hub._activate

    def fails(kind, *a, **kw):
        if kind == "view":   # the last of them, once the others are in force within the transaction
            raise Invalid("it cannot be put in force")
        return real(kind, *a, **kw)
    monkeypatch.setattr(hub, "_activate", fails)
    with pytest.raises(Invalid, match="cannot be put in force"):
        hub.approve_together(M(hub, "amara"), tid)
    assert in_force(hub) == [] and kept(hub) == before


@pytest.mark.parametrize("left, said", [("block", "there is no approved block 'loan-days'"), ("action", "no action 'own.loan-note'"),
                                        ("gate", "loan-dated"), ("skill", "loan-letter")])
def test_what_is_left_out_of_the_change_is_missed_by_what_uses_it(hub, left, said):
    with pytest.raises(Invalid) as e:
        proposed(hub, every(**{left: None}), by="rana")
    assert any(p.startswith("workflow equipment-loan: ") and said in p for p in e.value.problems), e.value.problems
    assert in_force(hub) == [] and not hub.db.workflow_versions.exists({"workflow_id": "equipment-loan"})


@pytest.mark.parametrize("kind, doc", [("block", {**BLOCK, "input": [{"name": "thing", "type": "string"}]}),
                                       ("action", {**ACTION, "params": [{"name": "why", "type": "string", "required": True}]})])
def test_a_change_that_breaks_a_workflow_in_force_is_refused_unless_the_workflow_changes_with_it(hub, kind, doc):
    hub.approve_together(M(hub, "amara"), proposed(hub, every(), by="rana"))
    with pytest.raises(Invalid) as e:
        proposed(hub, [item(kind, doc), item("screen", {**SCREEN, "title": "Desk"})], by="rana")
    assert any(p.startswith(f"{kind} {doc['id']}: Lend equipment: ") for p in e.value.problems), e.value.problems
    fits = flow()
    fits["start"]["do"][0 if kind == "block" else 1]["params"] = {"thing": "x"} if kind == "block" else {"why": "x"}
    hub.approve_together(M(hub, "amara"), proposed(hub, [item(kind, doc), item("workflow", fits)], by="rana"))
    assert hub.workflow("equipment-loan")[1]["version"] == 2


# ------------------------------------------------------------------------------------------------------------- what is signed
def test_one_approval_signs_the_code_as_an_approval_of_it_alone_does(hub):
    hub.approve_together(M(hub, "amara"), tid := proposed(hub, every(), by="rana"), "Fine by me")
    signed = {e["subject"].split(":")[0]: e["data"] for e in events(hub, tid, "approved")}
    ran, did = blocks.parse(json.dumps(BLOCK), hub.pack), actions.parse(json.dumps(ACTION))
    assert (signed["block"]["runtime"], signed["block"]["code_sha256"]) == ("python", ran.code_sha256)
    assert (signed["action"]["code_sha256"], signed["action"]["writes"]) == (did.code_sha256, did.declared_writes())
    words = signed["action"]["signed"]["meaning"]   # what an own action does is said whatever the approver writes
    assert did.code_sha256 in words and did.writes_in_words() in words and words.endswith("My note: Fine by me")
    assert "together with the Equipment loan record type" in words
    again = {**ACTION, "title": "Tidy one loan"}
    approve_alone(hub, "action", "loan-note", alone(hub, "action", again))
    assert set(hub.track.trusted({"action": "action.approved"}, sort=[("seq", 1)])[-1]["data"]) == set(signed["action"]) - {"together"}


# -------------------------------------------------------------------------------------------------------------- who may write what
def test_a_block_whose_types_do_not_hold_is_held_up_with_others_too(hub, monkeypatch):
    def wrong(*a):
        return typecheck.Found(((2, "a text is added to a number"),))
    said = "block loan-days: code: line 2: a text is added to a number"
    with monkeypatch.context() as now:
        now.setattr(typecheck, "check", wrong)
        with pytest.raises(Invalid) as e:
            proposed(hub, every(), by="rana")
        assert e.value.problems == [said]
    tid = proposed(hub, every(), by="rana")   # as one that was proposed where nothing checked them
    monkeypatch.setattr(typecheck, "check", wrong)
    with pytest.raises(Invalid) as e:
        hub.approve_together(M(hub, "amara"), tid)
    assert e.value.problems == [said] and in_force(hub) == []


@pytest.mark.parametrize("kind, doc, said", [
    ("action", ACTION, "an agent never proposes an action"),
    ("block", BLOCK, "only a person may propose a python block")])
def test_an_agent_proposes_no_code_with_others_either(hub, kind, doc, said):
    before = kept(hub)
    with pytest.raises(Denied, match=said):
        alone(hub, kind, doc, by="scribe-agent")
    with pytest.raises(Denied, match=said):
        proposed(hub, every(), by="scribe-agent") if kind == "action" else proposed(hub, [item(kind, doc), item("view", VIEW)], by="scribe-agent")
    assert kept(hub) == before


def test_an_agent_does_not_change_what_it_is_told_to_do_with_others_either(hub):
    alone_version = alone(hub, "skill", SKILL)
    approve_alone(hub, "skill", "loan-letter", alone_version)
    agent = hub.db.members.get("scribe-agent")
    hub.db.members.update({"_id": "scribe-agent"}, {"$set": {"profile": {**agent["profile"], "skills": ["loan-letter"]}}})
    changed = {**SKILL, "instructions": "Write whatever you like."}
    with pytest.raises(Denied, match="on its own profile"):
        proposed(hub, [item("skill", changed), item("gate", {**GATE, "types": ["Customer"], "must": "record.id != null"})], by="scribe-agent")
    assert not hub.db.skill_versions.exists({"skill_id": "loan-letter", "status": "proposed"})


# ---------------------------------------------------------------------------------------------- made one after they were proposed
def test_changes_that_wait_one_by_one_are_made_one(hub):
    a, b = {**SKILL, "title": "Write a loan note"}, {**SCREEN, "title": "Desk", "tab": [{"label": "All", "fields": ["name"]}]}
    first, second = alone(hub, "skill", a), alone(hub, "screen", b)
    assert [(k, r["_id"]) for k, r in hub.joinable(M(hub, "rana"), "skill", hub.db.skill_versions.get("loan-letter@1"))] == [("screen", "loan-desk@1")]
    tid = hub.join_together(M(hub, "rana"), [("skill", "loan-letter", first), ("screen", "loan-desk", second)])["together"]
    assert statuses(hub, tid) == ["proposed"] * 2 and [n["assignee"] for n in notices(hub, tid)] == ["amara"]
    assert not hub.db.items.exists({"kind": "notice", "status": "open", "output.waits": {"$in": ["skill:loan-letter@1", "screen:loan-desk@1"]}})
    with pytest.raises(Invalid, match="approved together, not one alone"):
        approve_alone(hub, "skill", "loan-letter", first)
    hub.approve_together(M(hub, "amara"), tid)
    assert in_force(hub) == [("screen", "loan-desk"), ("skill", "loan-letter")]
    assert [e["subject"] for e in events(hub, tid, "joined")] == ["skill:loan-letter", "screen:loan-desk"]


def test_only_who_proposed_all_of_them_makes_them_one_and_only_while_they_wait(hub):
    mine, theirs = alone(hub, "skill", SKILL), alone(hub, "skill", {**SKILL, "id": "loan-poem"}, by="amara")
    pair = [("skill", "loan-letter", mine), ("skill", "loan-poem", theirs)]
    for who in ("rana", "amara", "jo"):
        with pytest.raises(Denied, match="was proposed by somebody else"):
            hub.join_together(M(hub, who), pair)
    assert hub.joinable(M(hub, "rana"), "skill", hub.db.skill_versions.get("loan-letter@1")) == []
    more = alone(hub, "skill", {**SKILL, "id": "loan-song"})
    for given, said in (([pair[0], ("skill", "loan-letter", 9)], "no longer waits"), ([pair[0], ("policy", "x", 1)], "no longer waits"),
                        ([pair[0], pair[0]], "choose what it is approved together with")):
        with pytest.raises(Invalid, match=said):
            hub.join_together(M(hub, "rana"), given)
    hub.join_together(M(hub, "rana"), [pair[0], ("skill", "loan-song", more)])
    last = alone(hub, "skill", {**SKILL, "id": "loan-tale"})
    with pytest.raises(Invalid, match="part of a larger change already"):
        hub.join_together(M(hub, "rana"), [pair[0], ("skill", "loan-tale", last)])


def test_one_that_another_was_built_on_stays_out_for_it_would_be_taken_out_of_the_change(hub):
    first, other = alone(hub, "skill", SKILL), alone(hub, "skill", {**SKILL, "id": "loan-song"})
    later = hub.propose("skill", M(hub, "rana"), json.dumps({**SKILL, "title": "Write a longer letter"}), based_on=first)["version"]
    with pytest.raises(Invalid, match=f"version {later} of the .* was built on this one and waits too"):
        hub.join_together(M(hub, "rana"), [("skill", "loan-letter", first), ("skill", "loan-song", other)])
    song = hub.db.skill_versions.get("loan-song@1")
    assert [r["_id"] for _, r in hub.joinable(M(hub, "rana"), "skill", song)] == [f"loan-letter@{later}"]
    tid = hub.join_together(M(hub, "rana"), [("skill", "loan-letter", later), ("skill", "loan-song", other)])["together"]
    hub.approve_together(M(hub, "amara"), tid)
    assert hub.db.skill_versions.get("loan-letter@1")["status"] == "withdrawn" and statuses(hub, tid) == ["active"] * 2


def test_one_that_was_replaced_since_is_not_put_with_others(hub):
    old, other = alone(hub, "skill", SKILL), alone(hub, "skill", {**SKILL, "id": "loan-song"})
    newer = alone(hub, "skill", {**SKILL, "title": "Write a longer letter"})
    approve_alone(hub, "skill", "loan-letter", newer)
    with pytest.raises(Invalid, match=f"version {newer} of the .* was approved after this was proposed"):
        hub.join_together(M(hub, "rana"), [("skill", "loan-letter", old), ("skill", "loan-song", other)])


# ------------------------------------------------------------------------------------------------------------------- the pages
def page(hub, server, path, who="amara"):  # noqa: F811
    code, html = call(server, "GET", path, token(hub, who))
    assert code == 200, html
    return html[html.index("<main"):]


def test_the_page_of_the_change_shows_all_the_code_its_approval_signs(hub, server):  # noqa: F811
    tid = proposed(hub, every(), by="rana")
    html = page(hub, server, f"/define/together/{tid}")
    part = {k: html[html.index(f'<section class="section" id="{k}-{d}">'):] for k, d in KEYS}
    assert "Tidy a loan action" in part["action"] and f"SHA-256 {actions.parse(json.dumps(ACTION)).code_sha256}" in part["action"].split('id="workflow-')[0]
    assert "read every line" in part["block"].split('id="action-')[0] and "days" in part["block"].split('id="action-')[0]
    assert "It will run on this organization&#x27;s data" in part["action"].split('id="workflow-')[0]
    assert html.count("Approve and sign") == 1
    code, _ = call(server, "POST", f"/define/together/{tid}/approve", token(hub, "amara"), form={})
    html = page(hub, server, f"/define/together/{tid}")
    own = {"type": "/define/types/", "screen": "/define/screens/", "skill": "/define/skills/", "gate": "/define/gates/", "block": "/blocks/",
           "action": "/actions/", "workflow": "/workflows/", "view": "/define/views/"}
    assert code == 303 and all(f'href="{own[k]}{d}#v1"' in html for k, d in KEYS)


@pytest.mark.parametrize("kind, where", [("block", "/blocks/loan-days"), ("action", "/actions/loan-note")])
def test_a_block_and_an_action_of_a_larger_change_are_not_decided_on_their_own_page(hub, server, kind, where):  # noqa: F811
    tid = proposed(hub, every(), by="rana")
    html = page(hub, server, where)
    assert f'href="/define/together/{tid}"' in html and "Approve and sign" not in html and "/withdraw" not in html


def test_who_proposed_changes_makes_them_one_on_the_page_of_one_of_them(hub, server):  # noqa: F811
    alone(hub, "block", BLOCK), alone(hub, "skill", SKILL)
    for where in ("/blocks/loan-days", "/define/skills/loan-letter"):
        assert "Approve it together with other changes" in page(hub, server, where, "rana")
        assert "Approve it together with other changes" not in page(hub, server, where, "amara")
    html = page(hub, server, "/blocks/loan-days", "rana")
    form = html[html.index('action="/define/together"'):].split("</form>")[0]
    this, other = re.search(r'name="this" value="([^"]+)"', form)[1], re.search(r'type="checkbox" name="([^"]+)"', form)[1]
    assert call(server, "POST", "/define/together", token(hub, "rana"), form={"this": this})[0] == 422   # nothing chosen
    assert call(server, "POST", "/define/together", token(hub, "rana"), form={"this": this, other: "on"})[0] == 303
    tid = hub.db.block_versions.get("loan-days@1")["together"]
    assert [k for k, _ in hub.rows_together(tid)] == ["skill", "block"]
    assert "Approve and sign" in page(hub, server, f"/define/together/{tid}")
