"""``Hub.check_together`` (issue #448): several definitions checked as if all of them were in force, with nothing stored:
a new record type with the workflow that moves it, a field renamed in both, on an equipment loan."""
import copy
import json

import pytest

from conftest import M
from nova import state_moves
from nova.hub import Invalid
from nova.workflows import DefinitionError

LOAN = {"id": "EquipmentLoan", "label": "Equipment loan", "plural": "Equipment loans", "scheme": "workshop-service",
        "title": "{item}", "workflow": {"id": "equipment-loan", "when": "record.status == 'asked'"},
        "field": [{"name": "item", "label": "Item", "type": "string", "required": True},
                  {"name": "due", "label": "Due back", "type": "date"},
                  {"name": "status", "label": "Status", "type": "choice", "choices": ["asked", "lent", "back"]}],
        "lifecycle": {"field": "status", "initial": "asked", "abandoned": {"asked": "back", "lent": "back"}}}


def task(iid, title, reads="item"):
    return {"id": iid, "title": title, "kind": "task", "when": f"record.{reads} != 'none'",
            "fields": [{"name": "note", "type": "text"}]}


FLOW = {"id": "equipment-loan", "title": "Lend equipment", "record": "EquipmentLoan", "trigger": {},
        "start": {"to": "asked"},
        "state": [{"id": "asked", "label": "Asked for", "tone": "attention", "work": [task("lend", "Hand it over")]},
                  {"id": "lent", "label": "Lent", "tone": "active", "work": [task("return", "Take it back")]},
                  {"id": "back", "label": "Back", "tone": "done", "terminal": True}],
        "edge": [{"id": "handed", "from": "asked", "to": "lent"}, {"id": "returned", "from": "lent", "to": "back"}]}


def with_field(doc, was, now):
    """The type or workflow with the field ``was`` called ``now`` wherever it says it."""
    return json.loads(json.dumps(doc).replace(f'"name": "{was}"', f'"name": "{now}"').replace(
        f"record.{was} ", f"record.{now} ").replace("{" + was + "}", "{" + now + "}"))


def item(kind, doc):
    return {"kind": kind, "id": doc["id"], "source": json.dumps(doc)}


def pair(loan=LOAN, flow=FLOW):
    return [item("type", loan), item("workflow", flow)]


def in_force(hub, *pairs):
    """Each approved on its own, in the order given. Records that are there are left on what they follow."""
    for kind, doc in pairs:
        if kind == "type":
            hub.approve(M(hub, "amara"), kind, doc["id"], hub.propose(kind, M(hub, "rana"), json.dumps(doc))["version"])
        else:
            version = hub.propose_workflow(M(hub, "rana"), json.dumps(doc))["version"]
            row = hub.db.workflow_versions.get(f"{doc['id']}@{version}")
            if row and row["status"] == "proposed" and state_moves.of_version(hub, doc["id"], hub.workflow_of(row)[0]):
                state_moves.say_for_version(hub, M(hub, "rana"), doc["id"], version, False, {})
            hub.approve_workflow(M(hub, "amara"), doc["id"], version)


def loans(hub):
    in_force(hub, ("type", LOAN), ("workflow", FLOW))


def kept(hub):
    """All that a check could leave behind: the version tables, the track, and what is kept in memory (the texts taken as
    sealed that no table holds, the types said to be unreadable)."""
    rows, stored = {}, set()
    for kind, (table, col) in hub.KINDS.items():
        rows[kind] = sorted((r["_id"], r["status"], r["source"]) for r in hub.db[table].find({}))
        stored |= {(kind, r[col], r["version"]) for r in hub.db[table].find({})}
    return (rows, hub.track.list(limit=1)[0]["seq"], {k for k in hub._sealed_ok if k[:3] not in stored},
            dict(getattr(hub, "broken_types", {})))


def test_a_new_type_and_its_workflow_pass_together(hub):
    with pytest.raises(Invalid):  # alone, the workflow is about a type there is not
        hub.propose_workflow(M(hub, "rana"), json.dumps(FLOW))
    loan, flow = hub.check_together(pair())
    assert (loan["kind"], loan["id"], loan["problems"], loan["broken"]) == ("type", "EquipmentLoan", [], [])
    assert (flow["kind"], flow["id"], flow["problems"], flow["broken"]) == ("workflow", "equipment-loan", [], [])
    assert loan["impact"][0] == "A new record type, Equipment loan."
    assert any(x.startswith("Standard gets a line for Equipment loan: ") for x in loan["impact"])
    # worked out as if both were in force: the type names the workflow, so nothing warns that its first move is refused
    assert flow["impact"] and not [n for n in flow["impact"] if "names no workflow" in n], flow["impact"]
    assert json.loads(flow["source"]) == FLOW


def test_the_order_they_are_given_in_makes_no_difference(hub):
    assert hub.check_together(pair()[::-1]) == hub.check_together(pair())[::-1]


def test_a_field_renamed_in_both_passes_and_in_one_does_not(hub):
    loans(hub)
    renamed = pair(with_field(LOAN, "item", "thing"), with_field(FLOW, "item", "thing"))
    for alone in renamed:  # refused in either order: this is what the two together are for
        (got,) = hub.check_together([alone])
        assert got["problems"] or got["broken"], alone["kind"]
    loan, flow = hub.check_together(renamed)
    assert (loan["problems"], loan["broken"], flow["problems"]) == ([], [], [])
    assert loan["impact"][0].startswith("New field Item") and loan["impact"][1].startswith("Field Item is removed")


def test_a_misfit_between_the_two_is_named_once_on_each_it_is_wrong_with(hub):
    twice = {**LOAN, "lifecycle": {**LOAN["lifecycle"], "labels": {"lent": "Out"}}}
    said = "lifecycle.labels: 'lent' is a state of the equipment-loan workflow, which names it; leave it out"
    loan, flow = hub.check_together(pair(twice))
    assert loan["problems"] == [said] and flow["problems"] == [said]
    assert loan["impact"] == flow["impact"] == []  # nothing is said of what a text with problems would do
    loans(hub)
    loan, flow = hub.check_together(pair(with_field(LOAN, "item", "thing")))
    assert loan["problems"] == [] and any("item" in p for p in flow["problems"])
    assert loan["broken"] == []  # the workflow is one of the set: what is wrong is said there, not again as broken


def test_a_workflow_in_force_outside_the_set_that_would_break_is_named(hub):
    loans(hub)
    other = {**copy.deepcopy(FLOW), "id": "loan-reminder", "title": "Remind of a loan"}
    in_force(hub, ("workflow", other))
    loan, flow = hub.check_together(pair(with_field(LOAN, "item", "thing"), with_field(FLOW, "item", "thing")))
    assert loan["problems"] == flow["problems"] == flow["broken"] == []
    assert loan["broken"] and all(p.startswith("Remind of a loan: ") and "item" in p for p in loan["broken"])


def test_what_was_already_wrong_with_a_workflow_in_force_is_not_counted(hub, monkeypatch):
    loans(hub)
    in_force(hub, ("workflow", {**copy.deepcopy(FLOW), "id": "loan-reminder", "title": "Remind of a loan"}))
    real = hub.check_workflow

    def with_an_old_fault(source, **how):
        if json.loads(source)["id"] == "loan-reminder":
            raise DefinitionError(["an old fault"])
        return real(source, **how)
    monkeypatch.setattr(hub, "check_workflow", with_an_old_fault)
    assert [g["broken"] for g in hub.check_together(pair())] == [[], []]


def test_a_block_only_proposed_and_a_comment_are_refused_as_they_are_alone(hub):
    from test_rules import FEE_WF
    block = json.loads(hub.block("workshop-missed-appointment-fee")[1]["source"])
    hub.propose_block(M(hub, "jo"), json.dumps({**block, "id": "fee-pending"}), "waiting")
    text = FEE_WF.replace('block = "workshop-missed-appointment-fee"', 'block = "fee-pending"')
    (got,) = hub.check_together([{"kind": "workflow", "id": "fee-check", "source": text}])
    assert any("there is no approved block 'fee-pending'" in p for p in got["problems"]), got["problems"]
    (got,) = hub.check_together([{"kind": "workflow", "id": "fee-check", "source": FEE_WF + "\n# a comment\n"}])
    assert any("comment" in p for p in got["problems"]), got["problems"]


def test_a_type_that_cannot_be_read_is_all_that_is_said(hub):
    bad = {**LOAN, "field": [*LOAN["field"], {"name": "size", "type": "no-such-kind"}]}
    before = kept(hub)
    loan, flow = hub.check_together(pair(bad))
    assert len(loan["problems"]) == 1 and "size" in loan["problems"][0], loan["problems"]
    assert flow["problems"] == [] and loan["impact"] == flow["impact"] == []  # not that there is no such record type
    under = {"id": "ToolLoan", "label": "Tool loan", "extends": "EquipmentLoan"}
    tool, loan = hub.check_together([item("type", under), item("type", bad)])
    assert tool["problems"] == [] and len(loan["problems"]) == 1  # nor that the one under it extends nothing
    assert kept(hub) == before


def test_two_types_that_extend_one_another_are_refused(hub):
    a = {"id": "ToolLoan", "label": "Tool loan", "extends": "BoatLoan"}
    b = {"id": "BoatLoan", "label": "Boat loan", "extends": "ToolLoan"}
    for got in hub.check_together([item("type", a), item("type", b)]):
        assert any(f"extends: {got['id']} would be under itself" in p for p in got["problems"]), got["problems"]


def test_a_type_under_another_of_the_set_is_read_under_it(hub):
    under = {"id": "ToolLoan", "label": "Tool loan", "extends": "EquipmentLoan", "key": "TOOL"}
    got = hub.check_together([item("type", under), *pair()])
    assert [g["problems"] for g in got] == [[], [], []]


def test_a_text_that_is_no_definition_or_says_another_id_is_all_that_is_said(hub):
    loan, flow = hub.check_together([{**pair()[0], "source": "{"}, pair()[1]])
    assert "the text is not a JSON definition" in loan["problems"][0] and flow["problems"] == []
    loan, flow = hub.check_together([pair()[0], {**pair()[1], "id": "lend"}])
    assert flow["problems"] == ["the text's id is 'equipment-loan', not 'lend'"] and loan["problems"] == []


def test_a_view_is_checked_and_saved_by_itself(hub):
    """A view is a record that nobody approves (#554): it is made once the types it shows are in force."""
    view = {"id": "loans-out", "title": "Loans out", "widget": [
        {"title": "Out", "kind": "table", "source": "records", "type": "EquipmentLoan", "columns": ["item", "due"]}]}
    with pytest.raises(Invalid, match="a view is not checked with definitions"):
        hub.check_together([*pair(), item("view", view)])
    with pytest.raises(Invalid) as no:
        hub.save_view(M(hub, "rana"), json.dumps(view))
    assert "EquipmentLoan" in str(no.value.problems)
    loans(hub)
    assert hub.save_view(M(hub, "rana"), json.dumps(view))["version"] == 1 and hub.view("loans-out").title == "Loans out"


def test_a_check_against_the_type_in_force_still_finds_that_one(hub):
    """A type becoming one that limits every record to its members is refused while a record lists none: it is compared
    with the type as it was, not with itself as tried."""
    crew = {"id": "Crew", "label": "Crew", "scheme": "workshop-service", "title": "{name}",
            "field": [{"name": "name", "required": True}, {"name": "people", "type": "member", "list": True}]}
    in_force(hub, ("type", crew))
    hub.create_record(M(hub, "amara"), "Crew", {"name": "Evening", "people": []})
    (got,) = hub.check_together([item("type", {**crew, "members": {"field": "people"}})])
    assert any("1 of them list none" in p for p in got["problems"]), got


@pytest.mark.parametrize("fails", [False, True])
def test_nothing_stays_stored_or_cached(hub, monkeypatch, fails):
    loans(hub)
    hub.workflows(), hub.record_types()
    before = kept(hub)
    new = {**LOAN, "id": "ToolLoan", "label": "Tool loan", "key": "TOOL", "workflow": {"id": "tool-loan"}}
    flow = {**FLOW, "id": "tool-loan", "record": "ToolLoan"}
    items = [*pair(with_field(LOAN, "item", "thing"), with_field(FLOW, "item", "thing")), *pair(new, flow)]
    if fails:
        monkeypatch.setattr(hub, "impact_of", lambda *a: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            hub.check_together(items)
    else:
        assert not [g for g in hub.check_together(items) if g["problems"] or g["broken"]]
    assert not [k for k in hub._defs if "ToolLoan" in str(k) or "tool-loan" in str(k)]
    assert kept(hub) == before
    assert hub.record_type("ToolLoan") is None and "ToolLoan" not in hub.record_types()
    assert hub.record_type("EquipmentLoan").field("item") and not hub.record_type("EquipmentLoan").field("thing")
    assert "tool-loan" not in {w["workflow"].id for w in hub.workflows()}


def test_a_kind_there_is_not_or_one_named_twice_is_refused(hub):
    with pytest.raises(Invalid, match="there is no kind of definition 'policy'"):
        hub.check_together([*pair(), {"kind": "policy", "id": "x", "source": "{}"}])
    with pytest.raises(Invalid, match="the type EquipmentLoan is named twice"):
        hub.check_together([*pair(), pair()[0]])
