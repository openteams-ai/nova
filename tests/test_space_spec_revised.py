"""The page of a space specification that was in force and is being revised opens (#791). All invented: the yard of ``tests/specs.py``."""
import specs
from specs import RECORDS, approve, draft, offers, written_for
from test_module_added_pages import _get


def test_its_page_opens_while_it_is_revised(hub):
    specs.lending(hub)
    loans = approve(hub, draft(hub, RECORDS, name="Loans", types=offers("EquipmentLoan", "LoanNote")))
    written_for(hub, loans)
    space = specs.space_specification(hub, record_specification=loans)
    specs.change(hub, space, by="rana", about="For the counter.")
    assert "What this change does" in _get(hub, "rana", f"/records/{space}")
