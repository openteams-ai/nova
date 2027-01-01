"""A workflow's own page: "Start now" for whoever may start it by hand, and before approval whom each way will wait for (#792; invented)."""
import json
import re

import pytest
from conftest import M, give_workflow_to, tree_org
from dmstree import space
from test_office import _page
from test_web import token

from nova import importer, setup_flow
from nova.hub import Denied, Invalid
from nova.web.server import App



def flow(place: str, **over) -> str:
    return json.dumps({
        "id": "shed-round", "title": "The shed round", "record": "Document", "trigger": {"schedule": "weekly mon 08:00"},
        "start": {"to": "draft", "makes": "make", "do": [{"id": "make", "title": "Make it", "action": "record.create",
                                                          "params": {"type": "Document", "data": {"title": "Round", "owned_by": {"reference": place}}}}]},
        "state": [{"id": "draft", "label": "Draft", "work": [{"id": "write", "title": "Write it", "kind": "task", "default_to": ["mover"],
                                                               "fields": [{"name": "said", "type": "text"}]}]},
                  {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "finish", "label": "Finish", "from": "draft", "to": "done"}], **over})


def page(hub, who: str, path: str) -> str:
    got = App(hub, dev=False).respond("GET", path, {"authorization": f"Bearer {token(hub, who)}"}, b"")
    assert int(got[0]) == 200, got[2].decode()[-1500:]
    return got[2].decode()


def put(hub, approve: bool = True) -> int:
    source = flow(f"Space/{space(hub)['id']}")
    version = hub.propose_workflow(M(hub, "sam"), source, "round")["version"]
    if approve:
        hub.approve_workflow(M(hub, "amara"), "shed-round", version)
    return version


@pytest.fixture
def org(hub):
    tree_org(hub)
    return hub


def test_start_now_is_for_whoever_may_start_it_and_a_policy_owner_is_told_where_the_list_is(org):
    put(org)
    owner = page(org, "amara", "/workflows/shed-round")
    assert "Start now" not in owner and 'Start list, on the <a href="/workflows/shed-round/access">Access tab</a>' in owner
    assert "Start list" not in page(org, "sam", "/workflows/shed-round") and "Start now" not in page(org, "sam", "/workflows/shed-round")

    give_workflow_to(org, "shed-round", "document-author")
    said = page(org, "sam", "/workflows/shed-round")
    assert 'href="/start?workflow=shed-round" data-modal>Start now</a>' in said
    assert "Start list" not in said


def test_a_proposed_version_says_whom_each_way_will_wait_for(org):
    put(org, approve=False)
    said = page(org, "amara", "/workflows/shed-round")
    part = said[said.index("<h3>Who each way will wait for</h3>"):].split("</ul></li></ul>")[0]
    wf = org.workflow("shed-round", 1)[0]
    step = wf.step("write")
    takers = org.work_takers(step, "Document")
    first = org.group_name(org.waits_under(wf, step, "Document"))
    assert takers and f"Draft, “Write it”: waits for {first}" in part
    assert f"Finish: {', '.join(org.group_name(g) for g in takers)} (who may move such records)" in part
    assert not re.search(r"Rana|Amara|Document/\w", part)


# ------------------------------------------------------------------------------------------------ who may take it, proposed with the version
def propose_lists(hub, who: str = "amara", version: int = 1, **lists):
    hub.propose_with(M(hub, who), "shed-round", version, {"start": ["document-controller"], "exits": {"finish": ["document-controller"]}, **lists})


def row(hub, version: int = 1) -> dict:
    return hub.db.workflow_versions.find_one({"workflow_id": "shed-round", "version": version})


def lists_now(hub) -> tuple:
    return hub.start_groups("shed-round"), hub.exit_groups("shed-round", "finish")


def second(hub) -> dict:
    """A policy owner who wrote neither part."""
    return M(hub, "rana")


def test_the_version_and_who_may_take_it_are_approved_together_and_not_one_alone(org):
    put(org, approve=False)
    propose_lists(org)
    assert lists_now(org) == ([], [])
    with pytest.raises(Denied):   # whoever proposed the lists
        org.approve_workflow(M(org, "amara"), "shed-round", 1, lists_seen=org.lists_digest(row(org)))
    with pytest.raises(Invalid, match="read on the workflow's page"):
        org.approve_workflow(second(org), "shed-round", 1)
    with pytest.raises(Invalid):   # the lists have no approval of their own
        org.approve_policy(second(org), "access", "workflow:shed-round", 1)
    assert lists_now(org) == ([], []) and row(org)["status"] == "proposed"
    org.approve_workflow(second(org), "shed-round", 1, lists_seen=org.lists_digest(row(org)))
    assert lists_now(org) == (["document-controller"], ["document-controller"])
    assert org.policy_history("access", "workflow:shed-round")[0]["status"] == "active"


def test_a_way_the_version_has_not_is_refused_at_the_approval_and_nothing_of_either_comes_into_force(org):
    put(org, approve=False)
    propose_lists(org)
    takers = row(org)["takers"]
    takers["payload"]["exits"]["gone"] = ["document-author"]
    org.db.workflow_versions.set(row(org)["_id"], {"takers": takers})
    with pytest.raises(Invalid, match="no exit gone"):
        org.approve_workflow(second(org), "shed-round", 1, lists_seen=org.lists_digest(row(org)))
    assert row(org)["status"] == "proposed" and lists_now(org) == ([], [])


def test_a_newer_version_or_a_withdrawal_takes_the_lists_back_and_says_so(org):
    put(org, approve=False)
    propose_lists(org)
    put(org, approve=False)
    assert not row(org).get("takers")
    propose_lists(org, version=2)
    org.withdraw_workflow(M(org, "rana"), "shed-round", 2, "not now")
    assert not row(org, 2).get("takers")
    said = [r["data"]["reason"] for r in org.db.events.find({"subject": "policy:access:workflow:shed-round", "action": "policy.withdrawn"})]
    assert said == ["version 2 was proposed", "the version was withdrawn"]


def test_only_a_policy_owner_proposes_who_may_take_it_and_the_rest_are_told_who_does(org):
    put(org, approve=False)
    with pytest.raises(Denied):
        propose_lists(org, who="sam")
    assert not row(org).get("takers")
    said = page(org, "sam", "/workflows/shed-round")
    assert "A policy owner says who may start it" in said and "/takers" not in said
    owner = page(org, "amara", "/workflows/shed-round")
    assert 'action="/workflows/shed-round/1/takers"' in owner
    propose_lists(org)
    assert "Proposed with it" not in page(org, "sam", "/workflows/shed-round")
    assert "Who may take the way out from Draft: Finish: Document controller" in page(org, "amara", "/workflows/shed-round")


def test_the_page_sends_the_lists_and_the_approval(org):
    put(org, approve=False)
    app = App(org, dev=True)
    code, _, body = _page(app, "/workflows/shed-round/1/takers", "amara", "POST", b"start=document-controller&exit%3Afinish=document-author")
    assert code == 303, body.decode()[-800:]
    assert row(org)["takers"]["payload"] == {"target": "workflow", "id": "shed-round", "start": ["document-controller"],
                                             "exits": {"finish": ["document-author"]}}
    who = second(org)["id"]
    shown = _page(app, "/workflows/shed-round", who)[2].decode()
    assert "Finish: Document author" in shown   # who each way will wait for, with what is proposed
    seen = re.search(r'name="_lists" value="(\w+)"', shown)[1]
    _page(app, "/workflows/shed-round/1/approve", who, "POST", f"_lists={seen}".encode())
    assert row(org)["status"] == "active" and lists_now(org) == (["document-controller"], ["document-author"])


def test_the_lists_keep_their_second_person_where_the_version_asks_for_none_and_the_owner_alone_is_said_of_both(org):
    put(org, approve=False)
    org.db.workflow_versions.set(row(org)["_id"], {"rules": {k: [False, False] for k in row(org)["rules"]}})
    propose_lists(org, who="rana")
    seen = org.lists_digest(row(org))
    with pytest.raises(Denied):
        org.approve_workflow(M(org, "rana"), "shed-round", 1, lists_seen=seen)
    org.approve_workflow(M(org, "rana"), "shed-round", 1, lists_seen=seen, alone="Nobody else is in this week")
    said = {r["action"]: r["data"] for r in org.db.events.find({"action": {"$in": ["workflow.approved", "policy.approved"]},
                                                                "subject": {"$in": ["workflow:shed-round", "policy:access:workflow:shed-round"]}})}
    assert all("Nobody else is in this week" in json.dumps(said[a]) for a in ("workflow.approved", "policy.approved"))
    assert lists_now(org) == (["document-controller"], ["document-controller"])


# ------------------------------------------------------------------------------------------------ no other way into force
def refused(hub, call) -> str:
    with pytest.raises((Denied, Invalid)) as got:
        call()
    assert row(hub)["status"] == "proposed" and lists_now(hub) == ([], [])
    return str(got.value)


def test_a_version_with_lists_is_not_joined_into_a_set_nor_approved_as_one_of_it(org):
    put(org, approve=False)
    version = org.propose_workflow(M(org, "sam"), flow(f"Space/{space(org)['id']}", id="other-round", title="Another round"), "")["version"]
    propose_lists(org)
    both = [("workflow", "shed-round", 1), ("workflow", "other-round", version)]
    with pytest.raises(Invalid, match="who may take it"):
        org.join_together(M(org, "sam"), both)
    assert not row(org).get("together") and row(org)["takers"]
    org.db.workflow_versions.set(row(org)["_id"], {"together": "set-made"})   # (were it in one all the same)
    assert "on the workflow's page" in refused(org, lambda: org.approve_together(second(org), "set-made"))


def test_going_back_to_an_earlier_version_takes_the_lists_off_the_one_that_waits(org):
    put(org)
    put(org, approve=False)
    propose_lists(org, version=2)
    org.roll_back(M(org, "sam"), "workflow", "shed-round", 1)
    assert not row(org, 2).get("takers") and not row(org, 3).get("takers") and lists_now(org) == ([], [])


def test_another_version_in_force_takes_the_lists_off_one_that_waits_and_they_do_not_come_back(org):
    put(org, approve=False)
    put(org, approve=False)
    propose_lists(org)   # on the first, while the second waits too
    org.approve_workflow(second(org), "shed-round", 2)
    assert not row(org).get("takers") and lists_now(org) == ([], [])
    said = [r["data"]["reason"] for r in org.db.events.find({"subject": "policy:access:workflow:shed-round", "action": "policy.withdrawn"})]
    assert said == ["version 2 is in force"]
    with pytest.raises(Invalid):
        org.approve_workflow(second(org), "shed-round", 1)
    again = put(org, approve=False)
    assert not row(org, again).get("takers")
    org.approve_workflow(second(org), "shed-round", again)
    assert lists_now(org) == ([], [])


def test_a_version_put_in_force_with_no_approval_of_its_own_takes_the_lists_too(org):
    put(org)
    put(org, approve=False)
    propose_lists(org, version=2)
    source = row(org)["source"]
    org._put_version(M(org, "amara"), "workflow", "shed-round", source, "as a module installs one", "", None, "workflow.upgraded")
    assert not row(org, 2).get("takers") and lists_now(org) == ([], [])


def test_an_import_of_records_brings_no_version(org):
    put(org, approve=False)
    with pytest.raises((Denied, Invalid)):
        importer.run(org, M(org, "amara"), {"type": "Workflow", "columns": {"title": {"column": "title"}}}, b"title\nRound\n")
    assert org.db.workflow_versions.count({"workflow_id": "shed-round"}) == 1


# ------------------------------------------------------------------------------------------------ the rule of the lists
def test_who_may_approve_workflows_but_not_access_changes_approves_neither(org):
    put(org, approve=False)
    propose_lists(org, who="amara")
    text = setup_flow.changed(setup_flow.shipped(setup_flow.RULES), "set_move",
                              {"from": "asked", "to": "in-force", "groups": ["workshop-director"], "comment": False, "sign": True, "gates": []})
    version = org.propose("setup", M(org, "amara"), text)["version"]
    org.approve(M(org, "rana"), "setup", setup_flow.RULES, version)
    who = M(org, "rana")
    assert org.approve_refusal(who, "workflow", row(org)) is None and org.policy_ask_refusal(who, "access")
    seen = org.lists_digest(row(org))
    assert "approved by the" in refused(org, lambda: org.approve_workflow(who, "shed-round", 1, lists_seen=seen))
    app = App(org, dev=True)
    code, _, body = _page(app, "/workflows/shed-round/1/approve", "rana", "POST", f"_lists={seen}".encode())
    assert code == 403 and "approved by the" in body.decode()
    assert "Approve and sign" not in _page(app, "/workflows/shed-round", "rana")[2].decode()
    got = App(org, dev=False).respond("POST", "/api/v1/workflows/shed-round/1/approve",
                                      {"authorization": f"Bearer {token(org, 'rana')}", "content-type": "application/json"}, b"{}")
    assert int(got[0]) >= 400, got[2]
    assert row(org)["status"] == "proposed" and lists_now(org) == ([], [])
