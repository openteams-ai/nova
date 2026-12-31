"""A space set up by a space specification takes the types that the record specification it names lists, and no other: not made there, and
not moved there."""
import pytest

import specs
from conftest import M
from nova import specifications
from nova.hub import Invalid
from specs import RECORDS, approve, draft, offers, space


def test_a_type_that_the_record_specification_leaves_out_is_neither_made_nor_moved_into_the_space(hub):
    specs.lending(hub)
    hub.authz.write([("group:workshop-technician", "member", "member:rana")])   # who makes sketches
    assert set(specifications.fields_of(hub.record_type("Space"))) == {specifications.SPACE}
    loans = approve(hub, draft(hub, RECORDS, name="Loans", offers="listed", types=offers("EquipmentLoan", "LoanNote")))
    yard, dock = space(hub, "Yard"), space(hub, "Dock", record_specification=loans)
    rana, said = M(hub, "rana"), "Dock does not offer sketches: its record specification, Loans, lists"
    sketch = {"words": "The ramp"}
    with pytest.raises(Invalid) as no:
        hub.create_record(rana, "Sketch", {**sketch, "owned_by": {"reference": dock}})
    assert said in str(no.value) + str(no.value.problems)
    kept = hub.create_record(rana, "Sketch", {**sketch, "owned_by": {"reference": yard}})
    with pytest.raises(Invalid) as no:
        hub.update_record(rana, f"Sketch/{kept['id']}", {"owned_by": {"reference": dock}})
    assert said in str(no.value) + str(no.value.problems)
    assert hub.records.read("Sketch", kept["id"])["owned_by"]["reference"] == yard
