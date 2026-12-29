"""A space follows its specifications (#577, phase 3): it offers the types its record specification lists, a new record there starts on the
workflow its workflow specification gives, and what is refused is refused with the reason. Walked on equipment loans, their notes and
sketches (``tests/specs.py``)."""
import json
from types import SimpleNamespace

import pytest

import specs
from conftest import M
from nova import importer, schema, specifications
from nova.hub import Invalid
from specs import RECORDS, WORKFLOWS, approve, change, draft, follows, offers, space
from test_carried_workflow import HAND, POST, POSTED, carried, followed, moves, runs
from test_check_together import in_force
from test_mcp import call
from test_module_added_pages import _get
from yardspace import html, shown

LOANS_ONLY = "Shed does not offer sketches: its record specification, Loans, lists only equipment loans."


@pytest.fixture
def yard(hub):
    return specs.lending(hub)


@pytest.fixture
def two(yard):
    """(the hub, Yard: everything, as before; Shed: equipment loans alone, lent by post)."""
    records = approve(yard, draft(yard, RECORDS, name="Loans", types=offers("EquipmentLoan")))
    flows = approve(yard, draft(yard, WORKFLOWS, name="By post", workflows=follows(EquipmentLoan=POST)))
    return yard, space(yard, "Yard"), space(yard, "Shed", record_specification=records, workflow_specification=flows)


def named(hub, home: str, kind: str) -> str:
    return specifications.followed(hub, kind, hub.records.read(*home.split("/")))


def lend(hub, home: str, what="Ladder", who="amara", **more) -> str:
    return f"EquipmentLoan/{hub.create_record(M(hub, who), 'EquipmentLoan', {'item': what, 'owned_by': {'reference': home}, **more})['id']}"


def sketch(hub, home: str, who="amara") -> str:
    return f"Sketch/{hub.create_record(M(hub, who), 'Sketch', {'words': 'The gate', 'owned_by': {'reference': home}})['id']}"


# ------------------------------------------------------------------------------------------------ the types a space offers
def test_a_space_takes_only_the_types_it_offers_whoever_writes(two):
    hub, open_, shed = two
    assert sketch(hub, open_) and lend(hub, open_) and lend(hub, shed)
    robot = {"id": "workflow:tidy", "kind": "automation", "name": "Tidy", "status": "active"}
    for who in (M(hub, "amara"), robot):
        with pytest.raises(Invalid) as no:
            hub.create_record(who, "Sketch", {"words": "The gate", "owned_by": {"reference": shed}})
        assert str(no.value) == LOANS_ONLY


def test_what_is_kept_in_a_record_of_the_space_is_asked_too(two):
    hub, open_, shed = two
    for home, taken in ((open_, True), (shed, False)):
        note = lambda: hub.create_record(M(hub, "amara"), "LoanNote", {"words": "Bent", "owned_by": {"reference": lend(hub, home)}})   # noqa: E731, B023
        if taken:
            assert note()
        else:
            with pytest.raises(Invalid, match="Shed does not offer loan notes"):
                note()


def test_what_only_a_workflow_makes_is_no_choice_of_a_space_and_is_not_refused(two):
    hub, _, shed = two
    in_force(hub, ("type", {**specs.SKETCH, "id": "Receipt", "label": "Receipt", "plural": "Receipts", "made_by": {
        "workflow": HAND, "says": "lending something makes its receipt"}}))
    assert "Receipt" not in hub.kept_in_spaces() and "Sketch" in hub.kept_in_spaces()
    lent = {"id": f"workflow:{HAND}", "kind": "automation", "name": "Lend equipment", "status": "active"}
    assert hub.create_record(lent, "Receipt", {"words": "One ladder", "owned_by": {"reference": shed}})["id"]


def test_a_record_goes_to_another_space_with_all_it_holds_or_not_at_all(two):
    hub, open_, shed = two
    amara, plain, noted = M(hub, "amara"), lend(hub, open_), lend(hub, open_, "Drill")
    hub.create_record(amara, "LoanNote", {"words": "Bent", "owned_by": {"reference": noted}})
    drawn = sketch(hub, open_)
    for ref, why in ((drawn, "Shed does not offer sketches"), (noted, "It holds loan notes, which Shed does not offer")):
        with pytest.raises(Invalid) as no:
            hub.update_record(amara, ref, {"owned_by": {"reference": shed}})
        assert why in str(no.value)
        assert schema.ref_of(hub.records.read(*ref.split("/"))["owned_by"]) == open_
    hub.update_record(amara, plain, {"owned_by": {"reference": shed}})
    assert schema.ref_of(hub.records.read(*plain.split("/"))["owned_by"]) == shed


def test_a_record_that_is_there_stays_and_is_changed_when_its_type_is_offered_no_more(two):
    hub, _, shed = two
    ref = lend(hub, shed)
    approve(hub, change(hub, named(hub, shed, RECORDS), types=offers("Sketch")))
    hub.update_record(M(hub, "amara"), ref, {"item": "Long ladder"})
    with pytest.raises(Invalid, match="Shed does not offer equipment loans"):
        lend(hub, shed)
    assert sketch(hub, shed)


def test_a_change_of_a_shared_specification_changes_every_space_that_uses_it_once_it_is_approved(two):
    hub, _, shed = two
    ref = named(hub, shed, RECORDS)
    other = space(hub, "Barn", record_specification=ref)
    change(hub, ref, types=offers("EquipmentLoan", "Sketch"))
    for home in (shed, other):
        with pytest.raises(Invalid):
            sketch(hub, home)
    approve(hub, ref)
    assert sketch(hub, shed) and sketch(hub, other)


def test_the_pages_offer_what_the_space_offers_in_its_order(two):
    hub, open_, shed = two
    page = _get(hub, "amara", "/records/Space")
    add = lambda home: [t for t in ("EquipmentLoan", "Sketch") if f"/records/{t}/new?owned_by={home.replace('/', '%2F')}" in page  # noqa: E731
                        or f"/records/{t}/new?owned_by={home}" in page]
    assert (add(open_), add(shed)) == (["EquipmentLoan", "Sketch"], ["EquipmentLoan"])
    form = _get(hub, "amara", "/records/Sketch/new")   # where a new one may be kept
    assert f'<option value="{open_}"' in form and shed not in form
    said = lambda *types: {"resourceType": "Space", "id": "x", "record_specification": {"reference": approve(  # noqa: E731
        hub, draft(hub, RECORDS, name="-".join(types), offers="every", types=offers(*types)))}}
    kinds = ["EquipmentLoan", "LoanNote", "Sketch"]
    assert specifications.in_order(hub, said("Sketch"), kinds) == ["Sketch", "EquipmentLoan", "LoanNote"]
    assert specifications.in_order(hub, None, kinds) == kinds


def test_what_a_space_offers_no_more_is_not_offered_beside_what_is_kept_there(two):
    hub, _, shed = two
    ref = named(hub, shed, RECORDS)
    approve(hub, change(hub, ref, types=offers("EquipmentLoan", "LoanNote")))
    lent = lend(hub, shed)
    hub.create_record(M(hub, "amara"), "LoanNote", {"words": "Bent", "owned_by": {"reference": lent}})
    page = lambda: _get(hub, "amara", f"/records/{lent}")   # noqa: E731
    offered = ("New loan note", "Add a loan note under this one")
    assert all(x in page() for x in offered)
    approve(hub, change(hub, ref, types=offers("EquipmentLoan")))
    assert "Bent" in page() and not any(x in page() for x in offered)


def test_a_list_adds_only_what_the_space_it_is_of_offers(two):
    """By a title typed at its end (a sketch), or by a link to the form of a type whose title is not typed alone (a plan)."""
    hub, open_, shed = two
    in_force(hub, ("type", {**specs.SKETCH, "id": "Plan", "label": "Plan", "plural": "Plans", "title": "Plan: {words}"}))
    page = lambda home, t: html(hub, "amara", shown(  # noqa: E731
        hub, "amara", of=home, kind="list", type=t, where="record.owned_by under of", add=t))
    for t, add in (("Sketch", 'action="/records/Sketch/add"'), ("Plan", ">Add a plan</a>")):
        assert add in page(open_, t) and add not in page(shed, t)


def test_an_import_and_the_chat_are_refused_with_the_reason(two):
    hub, _, shed = two
    spec = {"type": "Sketch", "columns": {"words": "Words"}, "set": {"owned_by": shed}}
    got = importer.run(hub, M(hub, "amara"), spec, b"Words\nThe gate\n", dry_run=True)
    assert LOANS_ONLY in got["problems"][0] and not got["created"]
    said = call(hub, "organization", "amara", "create_sketch", {"words": "The gate", "owned_by": shed})
    assert LOANS_ONLY in json.dumps(said)


# ------------------------------------------------------------------------------------------------ the workflow a new record starts on
def test_a_new_record_starts_on_the_workflow_its_space_gives_and_keeps_it(two):
    hub, open_, shed = two
    usual, posted = lend(hub, open_), lend(hub, shed)
    assert (carried(hub, usual), carried(hub, posted)) == (HAND, POST)
    assert runs(hub, usual) == [(HAND, "running")] and runs(hub, posted) == [(POST, "running")]
    assert moves(hub, usual) == {("asked", "lent"), ("lent", "back")} and moves(hub, posted) == {("asked", "posted"), ("posted", "back")}
    assert followed(hub, posted).state_label("posted") == "In the post"
    hub.update_record(M(hub, "amara"), usual, {"owned_by": {"reference": shed}})   # to a space with another workflow: it keeps its own
    assert carried(hub, usual) == HAND and runs(hub, usual) == [(HAND, "running")]
    approve(hub, change(hub, named(hub, shed, WORKFLOWS), workflows=[]))   # the space gives none now: its usual one, for new records
    assert carried(hub, lend(hub, shed)) == HAND and carried(hub, posted) == POST


def test_a_workflow_a_specification_gives_stays_in_force_and_fits_the_type(two):
    hub = two[0]
    assert POST in hub.own_workflows(hub.record_type("EquipmentLoan"))
    assert "the workflow specification By post names it: change that first" in [w for w, _ in hub.retire_blockers("workflow", POST)]
    stray = json.loads(json.dumps(POSTED).replace('"posted"', '"lent-out"'))
    with pytest.raises(Invalid) as no:
        in_force(hub, ("workflow", stray))
    assert any("the workflow specification By post gives it to Equipment loan" in p for p in no.value.problems), no.value.problems
    loan = json.loads(hub.db.type_versions.find_one({"type_id": "EquipmentLoan", "status": "active"})["source"])
    loan["field"][2]["choices"].remove("posted")
    loan["lifecycle"]["abandoned"].pop("posted")
    with pytest.raises(Invalid) as no:
        in_force(hub, ("type", loan))
    assert any("the workflow Lend by post, which the workflow specification By post gives it" in p for p in no.value.problems), no.value.problems


def test_a_workflow_that_makes_its_record_itself_is_refused_where_the_space_gives_another(two):
    hub, open_, shed = two
    wf = lambda home: SimpleNamespace(id=HAND, record="EquipmentLoan", title="Lend equipment", new_record={"owned_by": home})   # noqa: E731
    make = lambda home: hub.engine._make_record(wf(home), {"version": 1}, "run-1", {"name": "item"}, "Ladder", {"run": {}, "input": {}}, None)   # noqa: E731
    assert carried(hub, make(open_)) == HAND
    with pytest.raises(Invalid, match="An equipment loan there follows Lend by post, not Lend equipment: start that one instead"):
        make(shed)
