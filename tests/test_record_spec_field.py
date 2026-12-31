"""On the forms of the specifications the record specification is a field, first after the name, and another one chosen keeps what was
typed (#791). All invented: the yard of ``tests/specs.py``."""
import re

import pytest

import specs
from conftest import M
from nova import schema, specifications
from specs import RECORDS, SCREENS, STD, WORKFLOWS, approve, draft, offers
from test_module_added_pages import _get, _post

SPEC, PERMS = specifications.SPACE, specifications.PERMISSIONS


@pytest.fixture
def yard(hub):
    specs.lending(hub)
    hub.loans = approve(hub, draft(hub, RECORDS, name="Loans", types=offers("EquipmentLoan", "LoanNote")))
    return hub


def order(page: str, *names) -> list[str]:
    """The controls of the form, in the order they stand on the page."""
    at = {n: re.search(rf'<(input|select|textarea)[^>]* name="{n}"(?![^>]*type="hidden")', page) for n in names}
    return sorted(names, key=lambda n: at[n].start())


def chosen(page: str, field: str) -> str:
    select = page[page.index(f'<select name="{field}"'):]
    found = re.search(r'<option value="([^"]*)" selected', select[:select.index("</select>")])
    return found.group(1) if found else ""


@pytest.mark.parametrize("kind", [PERMS, WORKFLOWS, SCREENS, SPEC])
def test_it_is_a_field_right_after_the_name(yard, kind):
    page = _get(yard, "rana", f"/records/{kind}/new")
    assert order(page, "about", "record_specification", "name") == ["name", "record_specification", "about"]
    assert "For another" not in page and "Written for another" not in page
    assert re.search(r'<label>(<span>)?Record specification', page)


def test_another_one_keeps_what_was_typed_and_the_rows_that_still_fit(yard):
    typed = {"name": "Desk", "about": "For the counter.", "record_specification": yard.loans, "workflows": "lines",
             "workflows.0.type": "EquipmentLoan", "workflows.0.workflow": "equipment-loan", "_redraw": "1"}
    code, _, page = _post(yard, "rana", f"/records/{WORKFLOWS}", **typed)
    assert code == 200 and 'value="Desk"' in page and "For the counter." in page
    assert chosen(page, "record_specification") == yard.loans
    assert re.search(r'name="workflows\.0\.workflow" value="equipment-loan"[^>]* checked|<option value="equipment-loan"[^>]* selected', page)
    assert 'value="Sketch"' not in page   # (the loans' record specification has no sketches)
    assert not [r for r in yard.records.search(WORKFLOWS, limit=None) if r.get("name") == "Desk"]


def test_on_a_space_specification_the_three_below_follow_it(yard):
    lent = specs.written_for(yard, yard.loans)
    flows = approve(yard, draft(yard, WORKFLOWS, name="Desk workflows", record_specification={"reference": yard.loans}))
    typed = {"name": "Desk", "about": "For the counter.", "record_specification": yard.loans,
             "permission_specification": f"{PERMS}/standard", "workflow_specification": "", "screen_specification": "", "_redraw": "1"}
    code, _, page = _post(yard, "rana", f"/records/{SPEC}", **typed)
    assert code == 200 and 'value="Desk"' in page and "For the counter." in page
    assert chosen(page, "permission_specification") == lent and chosen(page, "workflow_specification") == flows
    assert chosen(page, "screen_specification") == ""

    made = yard.create_record(M(yard, "rana"), SPEC, {"name": "Old", "record_specification": {"reference": STD},
                                                        "permission_specification": {"reference": f"{PERMS}/standard"}})["id"]
    code, _, page = _post(yard, "rana", f"/records/{SPEC}/{made}/edit", **{**typed, "name": "Renamed"})
    assert code == 200 and 'value="Renamed"' in page and chosen(page, "permission_specification") == lent
    kept = yard.records.read(SPEC, made)
    assert kept["name"] == "Old" and schema.ref_of(kept["record_specification"]) == STD
