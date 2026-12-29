"""A new space made like one there is (#623, phase 9): its form starts with the same specifications, and with nothing else of it."""
import re

import pytest

import specs
from conftest import M
from nova import approved, schema
from nova.setup_space import SETUP_REF
from nova.specifications import RECORDS, STANDARD
from specs import WORKFLOWS, approve, draft, follows, space
from test_carried_workflow import POST
from test_module_added_pages import _get, _post

FIELDS = ("record_specification", "workflow_specification", "screen_specification", "permission_specification")


@pytest.fixture
def shed(hub):
    """A space whose loans go by post."""
    hub = specs.lending(hub)
    hub.by_post = approve(hub, draft(hub, WORKFLOWS, name="By post", workflows=follows(EquipmentLoan=POST)))
    hub.shed = space(hub, "Shed", workflow_specification=hub.by_post)
    return hub


def first(page: str) -> dict[str, str]:
    """What the form names as the space's specifications when it opens."""
    out = {}
    for name in FIELDS:
        if m := re.search(rf'<select[^>]* name="{name}".*?</select>', page, re.S):
            out[name] = re.search(r'<option value="([^"]*)"[^>]* selected', m[0])[1]
        else:
            tag = re.search(rf'<input[^>]* name="{name}"[^>]*>', page)[0]
            out[name] = re.search(r' value="([^"]*)"', tag)[1]
    return out


def form(hub, who: str, like: str) -> str:
    return _get(hub, who, f"/records/Space/new?kind=Space&like={like}")


def test_the_form_starts_with_the_same_specifications_and_nothing_else(shed):
    page = _get(shed, "rana", f"/records/{shed.shed}")
    link = re.search(r'<a href="([^"]+)"[^>]*>New space like this one', page)[1]
    got = _get(shed, "rana", link)
    assert "It starts with the specifications of <b>Shed</b>" in got
    says = first(got)
    assert shed.by_post in says["workflow_specification"] and f"{RECORDS}/{STANDARD}" in says["record_specification"]
    assert not re.search(r'<input[^>]* name="name"[^>]* value="[^"]', got)
    code, _, body = _post(shed, "rana", "/records/Space", name="Annex", **says)
    assert code == 303, body[:400]
    annex = next(r for r in shed.records.search("Space", limit=None) if r["name"] == "Annex")
    assert schema.ref_of(annex["workflow_specification"]) == shed.by_post


def test_whoever_may_not_make_one_or_open_that_one_is_not_told(shed):
    assert "New space like this one" not in _get(shed, "noor", f"/records/{shed.shed}")
    assert "like this one" not in _get(shed, "rana", f"/records/{SETUP_REF}")   # there is one Setup, and it follows no specification
    for other in (SETUP_REF, "Space/nowhere", "EquipmentLoan/x", "x"):
        page = form(shed, "rana", other)
        assert "It starts with the specifications of" not in page and STANDARD in first(page)["workflow_specification"]


def test_one_that_no_longer_counts_is_not_taken_over(shed):
    shed.db.records.update({"_id": shed.shed}, {"$set": {"data.workflow_specification": {"reference": f"{WORKFLOWS}/gone"}}})
    assert STANDARD in first(form(shed, "rana", shed.shed))["workflow_specification"]
    assert approved.in_force(shed, shed.by_post) and M(shed, "rana")
