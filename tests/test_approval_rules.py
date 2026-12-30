"""Who approves what comes from the workflow (#772): the list Setup shows, the two rules Setup's workflow says as gates, and what an
organization from before has after an upgrade."""
import json

import pytest

from conftest import M
from nova import approval_rules, remarks, setup_flow
from nova.groups import HUB
from nova.hub import Denied, Invalid
from nova.setup_flow import DRAFT, FLOW, IN_FORCE, KIND, RETIRED, REVIEW, SHIPPED
from nova.workflows import DefinitionError
from test_module_added_pages import _get
from test_setup_flow import POST, ask, change, follow, said, titled
from test_specifications import yard  # noqa: F401  (a workshop that lends equipment: rana, its owner, and amara own policy; liam, noor and jo don't)


def test_setup_lists_each_rule_and_who_says_it(yard):  # noqa: F811
    page = _get(yard, "amara", "/records/Setup/setup")
    table = page[page.index('class="approval-rules"'):]
    for what, _, flow in approval_rules.listed(yard):
        assert what.replace("'", "&#x27;") in table and (f'href="/define/setup/{flow.id}"' if flow else "Nova") in table


def test_what_setup_says_follows_the_gates(yard):  # noqa: F811
    said = dict((what, rule) for what, rule, _ in approval_rules.listed(yard))
    assert said["A change of a definition"].endswith(f", {setup_flow.SECOND_WORDS}, {setup_flow.ALONE_WORDS}.")
    off(yard)
    said = dict((what, rule) for what, rule, _ in approval_rules.listed(yard))
    assert said["A change of a definition"].endswith("also the one who asked for it.") and setup_flow.ALONE_WORDS in said["Taking a definition out of use"]


# ------------------------------------------------------------------------------------------ with what Nova comes with
def kinds(hub) -> list[tuple[str, str, str]]:
    """A changed text of each kind of definition the workshop holds, as ``(kind, id, text)``."""
    out = [("workflow", POST, titled(hub, "Lend it by post")), (KIND, FLOW, said(("rename_state", {"state": REVIEW, "label": "Looked at"})))]
    for kind, (table, col) in hub.KINDS.items():
        if kind in ("view", "workflow", KIND):
            continue
        for row in sorted(hub.db[table].find({"status": "active"}), key=lambda r: r[col]):
            doc = remarks.raw(row["source"])
            key = "title" if "title" in doc else "label"
            text = json.dumps({**doc, key: f"{doc.get(key)} again"})
            if _reads(hub, kind, row[col], text):
                out.append((kind, row[col], text))
                break
    return out


def _reads(hub, kind: str, did: str, text: str) -> bool:
    """Whether it is one the organization may change (not one Nova keeps as it is)."""
    try:
        hub.check_definition(kind, text)
    except (DefinitionError, Invalid):
        return False
    return kind != "type" or did not in {*hub.fixed_types(), *hub.definition_types(), *hub.types_of_members()}


def sent(hub, kind: str, did: str, source: str, who: str) -> int:
    return hub._propose(kind, M(hub, who), did, source, "")["version"]   # (as every way of proposing ends)


def approve(hub, who: str, kind: str, did: str, version: int, **says):
    if kind in ("workflow", "block", "action"):
        return getattr(hub, f"approve_{kind}")(M(hub, who), did, version, **says)
    return hub.approve(M(hub, who), kind, did, version, **says)


def test_each_kind_is_approved_and_refused_by_the_same_people_as_before(yard):  # noqa: F811
    agent, got = "service-admin-agent", kinds(yard)
    assert {"type", "workflow", "skill", KIND} <= {k for k, _, _ in got}
    for kind, did, source in got:
        if kind == KIND:
            continue
        by_amara, by_rana = sent(yard, kind, did, source, "amara"), None
        for who, why, alone in (("amara", "whoever proposed", ""), ("amara", "only the organization's owner", "in a hurry"),
                                ("liam", "may not", ""), (agent, "never an agent", "")):
            with pytest.raises(Denied, match=why):
                approve(yard, who, kind, did, by_amara, alone=alone)
        yard.withdraw(M(yard, "amara"), kind, did, by_amara)
        by_rana = sent(yard, kind, did, source, "rana")
        with pytest.raises(Denied, match="whoever proposed"):
            approve(yard, "rana", kind, did, by_rana)
        approve(yard, "rana", kind, did, by_rana, alone="nobody else is in today")
        assert yard.track.list(subject=f"{kind}:{did}", limit=1)[0]["data"]["alone_reason"] == "nobody else is in today"
        liam = sent(yard, kind, did, source, "liam")
        approve(yard, "amara", kind, did, liam)
    assert yard.verify()["ok"]


def off(hub) -> None:
    """"Not whoever asked for it" is taken off the move that approves, by the workflow in force: proposed by one, approved by the other."""
    follow(hub, ask(REVIEW, IN_FORCE, gates=[]))


def test_with_it_taken_off_one_policy_owner_proposes_and_approves(yard):  # noqa: F811
    n = yard.propose(KIND, M(yard, "amara"), said(ask(REVIEW, IN_FORCE, gates=[])), "one is enough")["version"]
    with pytest.raises(Denied, match="whoever proposed"):   # the change that takes it off goes by the rule in force before it
        yard.approve(M(yard, "amara"), KIND, FLOW, n)
    waits = change(yard, "amara", "Lend it by courier")
    yard.approve(M(yard, "rana"), KIND, FLOW, n)
    with pytest.raises(Denied, match="whoever proposed"):   # what was waiting keeps the rule it began with
        yard.approve_workflow(M(yard, "amara"), POST, waits)
    mine = change(yard, "amara")
    for who, why in (("liam", "may not"), ("service-admin-agent", "never an agent")):
        with pytest.raises(Denied, match=why):
            yard.approve_workflow(M(yard, who), POST, mine)
    yard.approve_workflow(M(yard, "amara"), POST, mine)
    assert yard.workflow(POST)[0].title == "Lend it by post" and yard.verify()["ok"]


def test_a_gate_added_again_does_not_reach_back(yard):  # noqa: F811
    off(yard)
    mine = change(yard, "amara")
    follow(yard, ask(REVIEW, IN_FORCE, gates=[setup_flow.EXCUSED]))
    yard.approve_workflow(M(yard, "amara"), POST, mine)


def test_without_the_owners_gate_the_owner_stands_in_for_nobody(yard):  # noqa: F811
    follow(yard, ask(REVIEW, IN_FORCE, gates=[setup_flow.SECOND]))
    mine = change(yard, "rana")
    with pytest.raises(Denied, match="whoever"):
        yard.approve_workflow(M(yard, "rana"), POST, mine, alone="nobody else is in today")
    yard.approve_workflow(M(yard, "amara"), POST, mine)


# ------------------------------------------------------------------------------------------ taking one out of use
def spare(hub) -> str:
    """A gate of the organization's own that nothing asks: the one thing of it that may be retired."""
    gate = {"id": "spare", "title": "Spare", "about": "record", "types": ["Record"], "must": "true", "message": "No."}
    follows_ = hub.propose("gate", M(hub, "liam"), json.dumps(gate), "")["version"]
    hub.approve(M(hub, "amara"), "gate", "spare", follows_)
    return "spare"


def test_taking_one_out_of_use_is_refused_and_approved_as_before(yard):  # noqa: F811
    gid = spare(yard)
    yard.retire(M(yard, "amara"), "gate", gid, "spare")
    with pytest.raises(Denied, match="other than the one who proposed it"):
        yard.approve_retirement(M(yard, "amara"), "gate", gid)
    with pytest.raises(Denied, match="never an agent"):
        yard.approve_retirement(M(yard, "service-admin-agent"), "gate", gid)
    with pytest.raises(Denied, match="may not"):
        yard.approve_retirement(M(yard, "liam"), "gate", gid)
    yard.withdraw_retirement(M(yard, "amara"), "gate", gid)
    yard.retire(M(yard, "rana"), "gate", gid, "spare")
    with pytest.raises(Denied, match="other than the one who proposed it"):
        yard.approve_retirement(M(yard, "rana"), "gate", gid)
    yard.approve_retirement(M(yard, "rana"), "gate", gid, alone="nobody else is in today")


def test_with_it_taken_off_retiring_takes_one_policy_owner(yard):  # noqa: F811
    gid = spare(yard)
    follow(yard, ask(IN_FORCE, RETIRED, gates=[]))
    yard.retire(M(yard, "amara"), "gate", gid, "spare")
    assert "approve-retire" in _get(yard, "amara", f"/define/gates/{gid}")
    assert [w for w in yard.waiting_approvals(M(yard, "amara")) if "Spare" in w["what"] or gid in w["what"]]
    yard.approve_retirement(M(yard, "amara"), "gate", gid)


def test_without_the_owners_gate_the_owner_retires_nothing_alone(yard):  # noqa: F811
    gid = spare(yard)
    follow(yard, ask(IN_FORCE, RETIRED, gates=[setup_flow.SECOND]))
    yard.retire(M(yard, "rana"), "gate", gid, "spare")
    with pytest.raises(Denied, match="other than the one who proposed it"):
        yard.approve_retirement(M(yard, "rana"), "gate", gid, alone="nobody else is in today")
    yard.approve_retirement(M(yard, "amara"), "gate", gid)


def test_leaving_one_out_goes_by_the_move_that_retires(yard):  # noqa: F811
    kind, did = next((k, x) for k in ("workflow", "type") for x in sorted(r[yard.KINDS[k][1]] for r in yard.db[yard.KINDS[k][0]].find({"status": "active"}))
                     if yard.module_of(k, x) and not yard.leave_out_refusal([(k, x)], "leave"))
    yard.propose_leave_out(M(yard, "amara"), kind, did, "not ours")
    with pytest.raises(Denied, match="whoever proposed"):
        yard.approve_leave_out(M(yard, "amara"), kind, did)
    yard.withdraw_leave_out(M(yard, "amara"), kind, did)
    follow(yard, ask(IN_FORCE, RETIRED, gates=[]))
    yard.propose_leave_out(M(yard, "amara"), kind, did, "not ours")
    yard.approve_leave_out(M(yard, "amara"), kind, did)


def test_without_the_owners_gate_the_owner_leaves_nothing_out_alone(yard):  # noqa: F811
    follow(yard, ask(IN_FORCE, RETIRED, gates=[setup_flow.SECOND]))
    kind, did = next((k, x) for k in ("workflow", "type") for x in sorted(r[yard.KINDS[k][1]] for r in yard.db[yard.KINDS[k][0]].find({"status": "active"}))
                     if yard.module_of(k, x) and not yard.leave_out_refusal([(k, x)], "leave"))
    yard.propose_leave_out(M(yard, "rana"), kind, did, "not ours")
    with pytest.raises(Denied, match="whoever proposed"):
        yard.approve_leave_out(M(yard, "rana"), kind, did, alone="nobody else is in today")


# ------------------------------------------------------------------------------------------ an organization from before
def before(hub, *ops) -> None:
    """Setup's workflow is the organization's own, as one from before the gates said who approves would have it."""
    follow(hub, *ops)
    row = hub._active_row(KIND, FLOW)
    doc = remarks.raw(row["source"])
    del doc["approvals"]
    for m in doc["move"]:
        m["gates"] = [x for x in m.get("gates", []) if not setup_flow.excused(x)]
        if not m["gates"]:
            del m["gates"]
    hub.db[hub.KINDS[KIND][0]].update({"_id": row["_id"]}, {"$set": {"source": remarks.dumps(doc)}})
    hub.db[hub.KINDS[KIND][0]].update({"status": "proposed"}, {"$unset": {"rules": ""}}, many=True)
    hub._defs_reset()


def test_an_organization_that_changed_its_own_gets_the_gates_added(yard):  # noqa: F811
    before(yard, ask(REVIEW, IN_FORCE, comment=True))
    for _ in range(2):   # at each start, and only the first changes anything
        yard._definition_types_ready(HUB)
    doc = remarks.raw(yard._active_row(KIND, FLOW)["source"])
    move = next(m for m in doc["move"] if (m["from"], m["to"]) == (REVIEW, IN_FORCE))
    assert doc["approvals"] == "gates" and move["comment"] and move["gates"] == [setup_flow.EXCUSED]
    upgraded = [e_ for e_ in yard.track.list(subject=f"{KIND}:{FLOW}", limit=20) if e_["action"] == f"{KIND}.upgraded"]
    assert len(upgraded) == 1 and setup_flow.SECOND_WORDS in upgraded[0]["data"]["note"]
    mine = change(yard, "amara")
    with pytest.raises(Denied, match="whoever proposed"):
        yard.approve_workflow(M(yard, "amara"), POST, mine, comment="mine")
    yard.approve_workflow(M(yard, "rana"), POST, mine, comment="fine")


def test_a_text_from_before_that_is_put_back_still_asks_for_a_second_person(yard):  # noqa: F811
    old = remarks.raw(SHIPPED)
    del old["approvals"]
    for m in old["move"]:
        m.pop("gates", None)
    flow = setup_flow.parse(json.dumps(old))
    assert setup_flow.rule(flow.move(REVIEW, IN_FORCE)) == setup_flow.rule(flow.move(IN_FORCE, RETIRED)) == (True, True)


@pytest.mark.parametrize("to, gates, why", [
    (IN_FORCE, [setup_flow.ALONE], "say it in \"any\""),
    (IN_FORCE, [{"any": [setup_flow.ALONE, {"gate": "a-person"}]}], "say it in \"any\""),
    (DRAFT, [setup_flow.EXCUSED], "only on a move that approves or retires"),
])
def test_the_owner_stands_in_only_for_that_gate(to, gates, why):
    with pytest.raises(DefinitionError) as no:
        setup_flow.parse(said(ask(REVIEW, to, gates=gates)))
    assert why in "; ".join(no.value.problems)


# ------------------------------------------------------------------------------------------ the one policy owner is the owner
def alone_in_policy(hub) -> None:
    hub.db.members.set("amara", {"status": "inactive"})
    assert [m["id"] for m in hub.policy_owners()] == ["rana"]


def problems(hub, *gates) -> str:
    text = said(ask(REVIEW, IN_FORCE, gates=list(gates)), ask(IN_FORCE, RETIRED, gates=list(gates)))
    return "; ".join(hub.setup_flow_problems(setup_flow.parse(text)))


def test_the_owner_alone_counts_only_where_the_move_says_so(yard):  # noqa: F811
    alone_in_policy(yard)
    said_ = problems(yard, setup_flow.SECOND)
    assert "nobody could approve what they write" in said_ and f'Add "{setup_flow.ALONE_WORDS}" to this move' in said_
    assert not problems(yard, setup_flow.EXCUSED) and not problems(yard)


def test_two_policy_owners_may_ask_for_a_second_person_without_the_owner(yard):  # noqa: F811
    assert not problems(yard, setup_flow.SECOND)


def test_the_second_policy_owner_stays_while_the_owner_may_not_stand_in(yard):  # noqa: F811
    follow(yard, ask(REVIEW, IN_FORCE, gates=[setup_flow.SECOND]))
    with pytest.raises(Invalid, match="only policy owner"):
        yard._keep_a_policy_owner(2, now=1, without="amara")
    follow(yard, ask(REVIEW, IN_FORCE, gates=[setup_flow.EXCUSED]))
    yard._keep_a_policy_owner(2, now=1, without="amara")


def test_whoever_approves_reads_that_no_second_person_is_asked(yard):  # noqa: F811
    n = yard.propose(KIND, M(yard, "amara"), said(ask(REVIEW, IN_FORCE, gates=[])), "one is enough")["version"]
    page = _get(yard, "rana", f"/define/setup/{FLOW}")
    assert "a second person is no longer asked. Whoever asks for it may approve it." in page and n
