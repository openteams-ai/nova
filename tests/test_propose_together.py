"""``Hub.propose_together`` and ``Hub.approve_together`` (issue #448): a record type, its workflow and a view proposed as one
change, approved once, and in force all or none, on an equipment loan."""
import copy
import json

import pytest

from conftest import M
from nova.hub import Denied, Invalid
from test_check_together import FLOW, LOAN, in_force, item, loans, pair, with_field

VIEW = {"id": "loans-out", "title": "Loans out", "widget": [
    {"title": "Out", "kind": "table", "source": "records", "type": "EquipmentLoan", "columns": ["item", "due"]}]}
KEYS = [("type", "EquipmentLoan"), ("workflow", "equipment-loan"), ("view", "loans-out")]


def trio():
    """The view first: the order they are given in is not the order they are put in force in."""
    return [item("view", VIEW), *pair()]


def proposed(hub, items=None, by="jo", note="to lend tools"):
    return hub.propose_together(M(hub, by), items or trio(), note)["together"]


def statuses(hub, tid):
    return [row["status"] for _, row in hub.rows_together(tid)]


def events(hub, tid, what):
    """The set's events that end in ``what``, oldest first."""
    return [e for e in hub.track.list(limit=1000)[::-1]
            if e["data"].get("together") == tid and e["action"].endswith("." + what)]


def notices(hub, tid):
    return hub.db.items.find({"kind": "notice", "output.waits": f"together:{tid}"}, sort=[("n", 1)])


def nothing_in_force(hub):
    return hub.record_type("EquipmentLoan") is None and hub.view("loans-out") is None and \
        "equipment-loan" not in {w["workflow"].id for w in hub.workflows()}


def based_on(hub, items, tid):
    """``items`` carrying on what ``tid`` proposed of the same definitions."""
    was = {(k, r[hub.KINDS[k][1]]): r["version"] for k, r in hub.rows_together(tid)}
    return [{**x, "based_on": was[x["kind"], x["id"]]} for x in items]


# ------------------------------------------------------------------------------------------------------------- propose
def test_a_set_is_stored_as_a_version_of_each_with_one_id_and_one_notice(hub):
    got = hub.propose_together(M(hub, "jo"), [{**x, "extra": {"via": "a test"}} for x in trio()], "to lend tools")
    tid = got["together"]
    assert [(d["kind"], d["id"]) for d in got["definitions"]] == KEYS
    assert [d["version"] for d in got["definitions"]] == [1, 1, 1]
    assert [(k, r[hub.KINDS[k][1]], r["status"], r["author"], r["note"]) for k, r in hub.rows_together(tid)] == [
        (*key, "proposed", "jo", "to lend tools") for key in KEYS]
    assert nothing_in_force(hub)
    assert [(e["subject"], e["data"]["via"]) for e in events(hub, tid, "proposed")] == [
        (f"{k}:{d}", "a test") for k, d in KEYS]
    told = notices(hub, tid)
    assert sorted(n["assignee"] for n in told) == ["amara", "rana"]  # one each, not one for each definition
    assert told[0]["title"] == ("A change to the Equipment loan record type, the Lend equipment workflow and the Loans out "
                                "view waits for your approval")
    assert told[0]["output"]["where"] == f"/define/together/{tid}"


def test_a_problem_in_one_stores_none(hub):
    seq = hub.track.head()["seq"]
    with pytest.raises(Invalid, match="nothing was proposed") as exc:
        proposed(hub, pair(LOAN, with_field(FLOW, "item", "thing")))
    assert exc.value.problems and all(p.startswith("workflow equipment-loan: ") for p in exc.value.problems)
    assert not hub.db.type_versions.exists({"type_id": "EquipmentLoan"}) and hub.track.head()["seq"] == seq


def test_a_workflow_in_force_that_the_set_would_break_refuses_it(hub):
    loans(hub)
    in_force(hub, ("workflow", {**copy.deepcopy(FLOW), "id": "loan-reminder", "title": "Remind of a loan"}))
    with pytest.raises(Invalid) as exc:
        proposed(hub, pair(with_field(LOAN, "item", "thing"), with_field(FLOW, "item", "thing")))
    assert all(p.startswith("record type EquipmentLoan: Remind of a loan: ") for p in exc.value.problems)


def test_a_failure_storing_the_last_leaves_none_stored(hub, monkeypatch):
    real = hub._propose

    def fails_on_the_view(kind, *a, **how):
        if kind == "view":
            raise Invalid("the last one fails")
        return real(kind, *a, **how)
    monkeypatch.setattr(hub, "_propose", fails_on_the_view)
    with pytest.raises(Invalid, match="the last one fails"):
        proposed(hub)
    assert not hub.db.type_versions.exists({"type_id": "EquipmentLoan"})


def test_one_definition_is_no_set_and_an_inactive_member_proposes_none(hub):
    with pytest.raises(Invalid, match="two definitions or more"):
        proposed(hub, [item("type", {**LOAN, "workflow": None})])
    with pytest.raises(Denied, match="inactive"):
        hub.propose_together({**M(hub, "jo"), "status": "inactive"}, trio())


def test_a_change_built_on_one_of_a_set_builds_on_them_all_and_replaces_them_all(hub):
    tid = proposed(hub, by="rana")
    items = based_on(hub, trio(), tid)
    with pytest.raises(Invalid, match="proposed together with the Lend equipment workflow and the Loans out view"):
        hub.propose("type", M(hub, "jo"), json.dumps({**LOAN, "workflow": None}), based_on=1)
    with pytest.raises(Invalid, match="was proposed together with the Loans out view"):
        proposed(hub, items[1:])
    second = proposed(hub, items)
    hub.approve_together(M(hub, "amara"), second)
    assert statuses(hub, second) == ["active"] * 3 and statuses(hub, tid) == ["withdrawn"] * 3
    assert {n["status"] for n in notices(hub, tid)} == {"done"}
    assert [e["data"]["reason"] for e in events(hub, tid, "withdrawn")] == ["replaced by version 2, which carries it"] * 3


# ------------------------------------------------------------------------------------------------------------- approve
def test_one_approval_puts_all_in_force_and_signs_an_event_for_each_naming_the_set(hub):
    tid = proposed(hub)
    got = hub.approve_together(M(hub, "amara"), tid)
    assert [(d["kind"], d["id"]) for d in got["definitions"]] == KEYS
    assert statuses(hub, tid) == ["active"] * 3
    signed = events(hub, tid, "approved")
    assert [e["subject"] for e in signed] == [f"{k}:{d}" for k, d in KEYS]
    whole = {"id": tid, "definitions": [{"kind": k, "id": d, "version": 1, "source_sha256": e["data"]["source_sha256"]}
                                        for (k, d), e in zip(KEYS, signed, strict=True)]}
    for e in signed:
        assert e["actor"] == "amara" and e["data"]["signed"]["together"] == whole and hub.track.verify_signature(e)
    assert signed[1]["data"]["signed"]["meaning"] == (
        "I approve version 1 of the Lend equipment workflow, together with the Equipment loan record type and the Loans "
        "out view")
    assert {n["status"] for n in notices(hub, tid)} == {"done"}
    assert hub.verify()["ok"], hub.verify()["problems"]
    loan = hub.create_record(M(hub, "amara"), "EquipmentLoan", {"item": "ladder"})
    (run,) = hub.db.runs.find({"record": f"EquipmentLoan/{loan['id']}"})
    assert run["workflow_id"] == "equipment-loan" and hub.view("loans-out").title == "Loans out"


def test_a_field_renamed_in_both_comes_into_force_in_one_approval(hub):
    loans(hub)
    tid = proposed(hub, pair(with_field(LOAN, "item", "thing"), with_field(FLOW, "item", "thing")))
    hub.approve_together(M(hub, "amara"), tid)
    assert hub.record_type("EquipmentLoan").field("thing") and statuses(hub, tid) == ["active", "active"]


def test_the_upgrades_run_once_after_all_of_it_is_in_force(hub, monkeypatch):
    seen = []
    monkeypatch.setattr(hub, "_upgrades_after", lambda actor: seen.append((actor["id"], hub.db.in_transaction(),
                                                                          statuses(hub, tid))))
    tid = proposed(hub)
    hub.approve_together(M(hub, "amara"), tid)
    assert seen == [("amara", False, ["active"] * 3)]


@pytest.mark.parametrize("kind", ["type", "workflow", "view"])
def test_one_of_a_set_is_not_approved_alone(hub, kind):
    tid = proposed(hub)
    did = dict(KEYS)[kind]
    with pytest.raises(Invalid, match="approved together, not one alone"):
        if kind == "workflow":
            hub.approve_workflow(M(hub, "amara"), did, 1)
        else:
            hub.approve(M(hub, "amara"), kind, did, 1)
    assert statuses(hub, tid) == ["proposed"] * 3 and nothing_in_force(hub)


def test_whoever_proposed_it_and_their_sponsor_do_not_approve_it(hub):
    tid = proposed(hub, by="amara")
    with pytest.raises(Denied, match="whoever proposed a change does not approve it"):
        hub.approve_together(M(hub, "amara"), tid)
    other = proposed(hub, by="scribe-agent")
    with pytest.raises(Denied, match="the sponsor of whoever proposed a change does not approve it"):
        hub.approve_together(M(hub, "amara"), other)
    with pytest.raises(Denied, match="may not approve type changes"):
        hub.approve_together(M(hub, "liam"), other)  # no policy owner
    assert [n["assignee"] for n in notices(hub, tid) + notices(hub, other)] == ["rana", "rana"]
    assert statuses(hub, tid) == statuses(hub, other) == ["proposed"] * 3 and nothing_in_force(hub)


def test_whoever_wrote_what_one_of_them_builds_on_approves_none(hub):
    first = hub.propose("type", M(hub, "amara"), json.dumps({k: v for k, v in LOAN.items() if k != "workflow"}))["version"]
    loan, flow = pair()
    tid = proposed(hub, [{**loan, "based_on": first}, flow])
    for kind, row in hub.rows_together(tid):  # said of each, the one that builds on nothing too
        assert "you proposed a change this one builds on" in (hub.approval_refusal(M(hub, "amara"), row) or ""), kind
    with pytest.raises(Denied, match="you proposed a change this one builds on"):
        hub.approve_together(M(hub, "amara"), tid)
    assert [n["assignee"] for n in notices(hub, tid)] == ["rana"]
    hub.approve_together(M(hub, "rana"), tid)
    assert hub.db.type_versions.get(f"EquipmentLoan@{first}")["status"] == "withdrawn"


def test_the_owner_approving_alone_gives_one_reason_kept_on_each_event(hub):
    first = hub.propose("type", M(hub, "rana"), json.dumps({k: v for k, v in LOAN.items() if k != "workflow"}))["version"]
    loan, flow = pair()
    tid = proposed(hub, [{**loan, "based_on": first}, flow])
    hub.approve_together(M(hub, "rana"), tid, alone="nobody else is in")
    signed = events(hub, tid, "approved")
    assert [(e["data"]["alone"], e["data"]["alone_reason"]) for e in signed] == [("owner", "nobody else is in")] * 2
    assert all("approved alone" in e["data"]["signed"]["meaning"] for e in signed)


def test_a_failure_in_the_last_one_leaves_nothing_in_force(hub, monkeypatch):
    tid, real = proposed(hub), hub._activate

    def fails_on_the_view(kind, *a, **how):
        if kind == "view":
            hub._defs_reset()
            assert hub.record_type("EquipmentLoan")  # the two before it are in force by now, and read as such
            raise Invalid("the last one fails")
        real(kind, *a, **how)
    monkeypatch.setattr(hub, "_activate", fails_on_the_view)
    with pytest.raises(Invalid, match="the last one fails"):
        hub.approve_together(M(hub, "amara"), tid)
    assert statuses(hub, tid) == ["proposed"] * 3 and nothing_in_force(hub) and not events(hub, tid, "approved")
    assert not [k for k in hub._sealed_ok if k[1] == "EquipmentLoan"]  # a row switched on by hand would still not run
    assert {n["status"] for n in notices(hub, tid)} == {"open"} and hub.verify()["ok"]


def test_one_changed_since_makes_the_whole_set_stale(hub):
    loans(hub)
    tid = proposed(hub, pair({**LOAN, "summary": "What is lent"}, {**FLOW, "summary": "Lend it"}))
    in_force(hub, ("workflow", {**FLOW, "summary": "Lend it, and get it back"}))
    assert hub.stale_together(tid) == [("workflow", "equipment-loan", 3)]
    with pytest.raises(Invalid, match="out of date") as exc:
        hub.approve_together(M(hub, "amara"), tid)
    assert exc.value.problems == ["version 3 of the workflow equipment-loan was approved after this was proposed"]
    assert statuses(hub, tid) == ["proposed", "proposed"]


def test_it_is_checked_again_when_it_is_approved(hub):
    loans(hub)
    tid = proposed(hub, pair(with_field(LOAN, "item", "thing"), with_field(FLOW, "item", "thing")))
    in_force(hub, ("workflow", {**copy.deepcopy(FLOW), "id": "loan-reminder", "title": "Remind of a loan"}))
    with pytest.raises(Invalid, match="no longer fit together") as exc:
        hub.approve_together(M(hub, "amara"), tid)
    assert all("Remind of a loan" in p for p in exc.value.problems) and statuses(hub, tid) == ["proposed", "proposed"]


# ------------------------------------------------------------------------- what follows, against what was in force before
def test_a_workflow_hands_its_starting_over_to_the_type_only_when_the_type_names_it(hub):
    unnamed = {k: v for k, v in LOAN.items() if k != "workflow"}
    itself = {**copy.deepcopy(FLOW), "trigger": {"event": "record.created:EquipmentLoan"}}
    in_force(hub, ("type", unnamed), ("workflow", itself))
    tid = proposed(hub, pair(unnamed, FLOW))
    with pytest.raises(Invalid, match="approve the Equipment loan record type first"):
        hub.approve_together(M(hub, "amara"), tid)
    assert statuses(hub, tid) == ["proposed", "proposed"]  # both had been put in force by then: undone
    assert hub.workflow("equipment-loan")[1]["version"] == 1
    hub.approve_together(M(hub, "amara"), proposed(hub))
    assert hub.record_type("EquipmentLoan").workflow["id"] == "equipment-loan"


def test_a_loan_goes_on_with_the_workflow_it_was_made_with_and_a_new_one_follows_the_one_named_now(hub):
    loans(hub)

    def lend(what):
        return f"EquipmentLoan/{hub.create_record(M(hub, 'amara'), 'EquipmentLoan', {'item': what})['id']}"
    before = lend("ladder")
    other = {**copy.deepcopy(FLOW), "id": "tool-loan", "title": "Lend a tool"}
    tid = proposed(hub, pair({**LOAN, "workflow": {**LOAN["workflow"], "id": "tool-loan"}}, other))
    hub.approve_together(M(hub, "amara"), tid)
    after = lend("drill")
    for ref, wid in ((before, "equipment-loan"), (after, "tool-loan")):   # one run each: none stopped, none started beside it
        assert [(r["workflow_id"], r["status"]) for r in hub.db.runs.find({"record": ref})] == [(wid, "running")]
        assert hub.records.read(*ref.split("/"))["meta"]["workflow"] == wid


def test_records_of_a_type_that_becomes_a_scope_get_their_scope(hub):
    crew = {"id": "Crew", "label": "Crew", "scheme": "workshop-service", "title": "{name}",
            "field": [{"name": "name", "required": True}, {"name": "people", "type": "member", "list": True}]}
    in_force(hub, ("type", crew))
    rec = hub.create_record(M(hub, "amara"), "Crew", {"name": "Evening", "people": ["jo"]})
    view = {"id": "crews", "title": "Crews", "widget": [
        {"title": "Crews", "kind": "table", "source": "records", "type": "Crew", "columns": ["name"]}]}
    tid = proposed(hub, [item("type", {**crew, "members": {"field": "people"}}), item("view", view)])
    hub.approve_together(M(hub, "amara"), tid)
    assert hub.db.records.get(f"Crew/{rec['id']}")["scope_members"] == ["jo"]
    assert hub.verify()["ok"], hub.verify()["problems"]


def test_a_workflow_gets_the_start_list_the_organization_gives_it(hub, monkeypatch):
    monkeypatch.setattr(hub.pack, "access", {**(hub.pack.access or {}), "workflows": {
        **((hub.pack.access or {}).get("workflows") or {}), "equipment-loan": {"start": ["workshop-front-desk"]}}})
    hub.approve_together(M(hub, "amara"), proposed(hub))
    assert hub.start_groups("equipment-loan") == ["workshop-front-desk"]


# ------------------------------------------------------------------------------------------------ withdraw and decline
@pytest.mark.parametrize("who, kind", [("jo", "type"), ("amara", "workflow"), ("jo", "view")])
def test_withdrawing_or_declining_one_closes_all(hub, who, kind):
    tid = proposed(hub)
    with pytest.raises(Denied, match="only its author or a policy owner"):
        hub.withdraw(M(hub, "liam"), kind, dict(KEYS)[kind], 1)
    if kind == "workflow":
        hub.withdraw_workflow(M(hub, who), "equipment-loan", 1, "not now")
    else:
        hub.withdraw(M(hub, who), kind, dict(KEYS)[kind], 1, "not now")
    assert statuses(hub, tid) == ["withdrawn"] * 3
    assert [(e["subject"], e["actor"], e["data"]["reason"]) for e in events(hub, tid, "withdrawn")] == [
        (f"{k}:{d}", who, "not now") for k, d in KEYS]
    assert {n["status"] for n in notices(hub, tid)} == {"done"}
    with pytest.raises(Invalid, match="only a proposed version can be approved"):
        hub.approve_together(M(hub, "rana"), tid)
