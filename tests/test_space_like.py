"""A new space made like one there is (#623, phase 9): its form starts with the same specification, and with nothing else of it."""
import re

import pytest

import specs
from conftest import M
from nova import approved, schema, specifications
from nova.setup_space import SETUP_REF
from nova.specifications import RECORDS, SPACE, STANDARD
from specs import WORKFLOWS, approve, draft, follows, offers, space
from test_carried_workflow import POST
from test_module_added_pages import _get, _post

FIELD = "space_specification"


@pytest.fixture
def shed(hub):
    """A space whose loans go by post, where two workflow specifications are written for its record specification."""
    hub = specs.lending(hub)
    hub.loans = approve(hub, draft(hub, RECORDS, name="Loans", types=offers("EquipmentLoan")))
    hub.by_post, hub.by_hand = (approve(hub, draft(hub, WORKFLOWS, name=name, workflows=follows(EquipmentLoan=flow),
                                                   record_specification={"reference": hub.loans}))
                                for name, flow in (("By post", POST), ("By hand", "equipment-loan")))
    hub.shed = space(hub, "Shed", record_specification=hub.loans, workflow_specification=hub.by_post)
    hub.picked = schema.ref_of(hub.records.read(*hub.shed.split("/"))[FIELD])
    return hub


def first(page: str) -> dict[str, str]:
    """What the form names as the space's specification when it opens."""
    return {FIELD: re.search(rf'<input type="radio"[^>]* name="{FIELD}" value="([^"]*)"[^>]* checked', page)[1]}


def form(hub, who: str, like: str) -> str:
    return _get(hub, who, f"/records/Space/new?kind=Space&like={like}")


def test_the_form_starts_with_the_same_specifications_and_nothing_else(shed):
    page = _get(shed, "rana", f"/records/{shed.shed}")
    link = re.search(r'<a href="([^"]+)"[^>]*>New space like this one', page)[1]
    got = _get(shed, "rana", link)
    assert "It starts with the specifications of <b>Shed</b>" in got
    says = first(got)
    assert says == {FIELD: shed.picked}
    assert not re.search(r'<input[^>]* name="name"[^>]* value="[^"]', got)
    code, _, body = _post(shed, "rana", "/records/Space", name="Annex", **says)
    assert code == 303, body[:400]
    annex = next(r for r in shed.records.search("Space", limit=None) if r["name"] == "Annex")
    assert schema.ref_of(annex[FIELD]) == shed.picked
    assert specifications.followed(shed, WORKFLOWS, annex) == shed.by_post


def test_whoever_may_not_make_one_or_open_that_one_is_not_told(shed):
    assert "New space like this one" not in _get(shed, "noor", f"/records/{shed.shed}")
    assert "like this one" not in _get(shed, "rana", f"/records/{SETUP_REF}")   # there is one Setup, and it follows no specification
    for other in (SETUP_REF, "Space/nowhere", "EquipmentLoan/x", "x"):
        page = form(shed, "rana", other)
        assert "It starts with the specifications of" not in page and f"{SPACE}/{STANDARD}" == first(page)[FIELD]


def test_one_that_no_longer_counts_is_not_taken_over(shed):
    shed.db.records.update({"_id": shed.shed}, {"$set": {"data.space_specification": {"reference": "SpaceSpecification/gone"}}})
    assert f"{SPACE}/{STANDARD}" == first(form(shed, "rana", shed.shed))[FIELD]
    assert approved.in_force(shed, shed.by_post) and M(shed, "rana")
