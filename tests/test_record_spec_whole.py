"""A record specification says which types a space holds; a workflow specification and a screen specification written for it say each type's
workflow, its screens and what the left panel lists (#785): what each refuses, what a change of it does, what becomes of the records there, and
its form and page. All invented: the yard of ``tests/specs.py``."""
import html
import re

import pytest

import specs
from conftest import M
from nova import approved, space_panel, specifications
from nova import specification_effects as effects
from nova.hub import Invalid
from specs import RECORDS, SCREENS, WORKFLOWS, approve, browser_form, change, draft, follows, held, offers, send, space
from test_module_added_pages import _get
from test_screens import put
from test_space_panel import SHORT

POST = "lend-by-post"
LOANS = {"offers": "listed", "types": offers("EquipmentLoan", "LoanNote")}
SHOWN = [{"type": "EquipmentLoan", "action": "view", "screen": "loan-short"}]
PANEL = [{"shows": "views"}, {"shows": "kinds"}]


@pytest.fixture
def yard(hub):
    specs.lending(hub)
    put(hub, "screen", SHORT)
    return hub


def page(hub, ref: str, who: str = "liam") -> str:
    return _get(hub, who, f"/records/{ref}")


def written(hub, kind: str, records: str, **says) -> str:
    """A specification of ``kind`` written for ``records``, not yet in force."""
    return draft(hub, kind, record_specification={"reference": records}, **says)


def loans(hub) -> str:
    return approve(hub, draft(hub, RECORDS, **LOANS))


def approve_again(hub, ref):
    hub.move_record(M(hub, "liam"), ref, approved.REVIEW)
    hub.approve_record(M(hub, "amara"), ref, approved.IN_FORCE)


def test_the_three_say_the_types_the_workflow_the_screens_and_the_panel_of_a_space(yard):
    records = loans(yard)
    flows = approve(yard, written(yard, WORKFLOWS, records, workflows=follows(EquipmentLoan=POST)))
    screens = approve(yard, written(yard, SCREENS, records, screens=SHOWN, panel=PANEL))
    shed = yard.records.read(*space(yard, "Shed", record_specification=records, workflow_specification=flows,
                                    screen_specification=screens).split("/"))
    rt = yard.record_type("EquipmentLoan")
    assert specifications.workflow_of(yard, rt, shed) == POST
    assert specifications.screen_of(yard, rt, "view", shed) == "loan-short"
    assert space_panel.structure(yard, shed) == space_panel.entries(PANEL)
    assert specifications.named_in(yard, "workflow", POST) == [flows] and specifications.named_in(yard, "screen", "loan-short") == [screens]


@pytest.mark.parametrize("says", [{"workflows": follows(EquipmentLoan=POST)}, {"screens": SHOWN}, {"panel": PANEL}])
def test_the_record_specification_says_the_types_alone(yard, says):
    with pytest.raises(Invalid, match="says only which types a space holds"):
        draft(yard, RECORDS, **LOANS, **says)


@pytest.mark.parametrize("kind, says", [(WORKFLOWS, {"workflows": follows(EquipmentLoan=POST)}), (SCREENS, {"screens": SHOWN})])
def test_a_line_for_a_type_the_record_specification_does_not_list_is_refused(yard, kind, says):
    records = approve(yard, draft(yard, RECORDS, offers="listed", types=offers("Sketch")))
    with pytest.raises(Invalid) as no:
        written(yard, kind, records, **says)
    assert "Equipment loan: the record specification doesn't list this type" in "; ".join(no.value.problems)


@pytest.mark.parametrize("kind, field, says", [(WORKFLOWS, "workflows", follows(EquipmentLoan=POST)), (SCREENS, "screens", SHOWN)])
def test_a_line_of_a_type_that_was_taken_out_stays_and_the_form_sends_it_back(yard, kind, field, says):
    records = loans(yard)
    ref = approve(yard, written(yard, kind, records, **{field: says}))
    change(yard, records, types=offers("Sketch"))
    approve_again(yard, records)
    change(yard, ref, name="Sketches")
    assert "Not used: the record specification doesn't list this type" in html.unescape(page(yard, ref))
    send(yard, "liam", f"/records/{ref}/edit", browser_form(yard, "liam", f"/records/{ref}?edit=1"))
    assert held(yard, ref)[field] == says


def test_a_change_says_what_holds_otherwise_for_each_part(yard):
    got = effects.steps(yard, WORKFLOWS, {}, {"workflows": follows(EquipmentLoan=POST)})
    assert got == [("workflow", "EquipmentLoan", "equipment-loan", POST)]
    now = {"screens": SHOWN, "panel": PANEL}
    got = effects.steps(yard, SCREENS, {}, now)
    assert [s[0] for s in got] == ["screen", "panel"] and got[0][1:3] == ("EquipmentLoan", "view")
    assert not effects.steps(yard, SCREENS, now, dict(now))
    records = loans(yard)
    flows, screens = approve(yard, written(yard, WORKFLOWS, records)), approve(yard, written(yard, SCREENS, records))
    change(yard, flows, workflows=follows(EquipmentLoan=POST))
    change(yard, screens, screens=SHOWN)
    words = lambda ref: re.sub(r"<[^>]+>", "", page(yard, ref))   # noqa: E731
    assert "a new one follows Lend by post instead of" in words(flows) and "shown on Loan, short instead of" in words(screens)


def test_records_that_are_there_are_mapped_and_moved_when_a_workflow_specification_is_approved(yard):
    records = loans(yard)
    ref = approve(yard, written(yard, WORKFLOWS, records))
    shed = space(yard, "Shed", record_specification=records, workflow_specification=ref)
    loan = f"EquipmentLoan/{yard.create_record(M(yard, 'amara'), 'EquipmentLoan', {'item': 'Ladder', 'owned_by': {'reference': shed}})['id']}"
    change(yard, ref, workflows=follows(EquipmentLoan=POST))
    with pytest.raises(Invalid, match="say first"):
        yard.move_record(M(yard, "liam"), ref, approved.REVIEW)
    state = held(yard, loan)["status"]
    keys = re.findall(r'<select name="to:([^"]+)"', page(yard, ref))
    assert len(keys) == 1 and keys[0].startswith("EquipmentLoan|") and keys[0].endswith(state)
    yard.update_record(M(yard, "liam"), ref, {"moves": [{"type": "EquipmentLoan", "from": keys[0].partition("|")[2], "to": "posted"}]})
    approve_again(yard, ref)
    rec = held(yard, loan)
    assert (rec["status"], rec["meta"]["workflow"]) == ("posted", POST)


def place(fields: dict, table: str, end: str, value: str) -> str:
    return next(k.removesuffix(end) for k, v in fields.items() if k.startswith(f"{table}.") and k.endswith(end) and v == [value])


def test_each_form_has_its_own_list_of_types_with_the_workflow_or_the_screens(yard):
    records = loans(yard)
    flows, screens = written(yard, WORKFLOWS, records), written(yard, SCREENS, records)
    for ref in (flows, screens):
        assert page(yard, f"{ref}?edit=1").count('<li class="spec-line">') == 2
    fields = browser_form(yard, "liam", f"/records/{flows}?edit=1")
    assert not any(k.startswith("screens.") for k in fields)
    send(yard, "liam", f"/records/{flows}/edit", {**fields, f"{place(fields, 'workflows', '.type', 'EquipmentLoan')}.workflow": POST})
    assert held(yard, flows)["workflows"] == follows(EquipmentLoan=POST)
    fields = browser_form(yard, "liam", f"/records/{screens}?edit=1")
    assert not any(k.startswith("workflows.") for k in fields)
    view = next(k.removesuffix(".action") for k, v in fields.items() if k.startswith("screens.") and k.endswith(".action") and v == ["view"]
                and fields[k.replace(".action", ".type")] == ["EquipmentLoan"])
    send(yard, "liam", f"/records/{screens}/edit", {**fields, f"{view}.screen": "loan-short"})
    assert held(yard, screens)["screens"] == SHOWN


def test_the_form_of_the_record_specification_has_the_types_and_nothing_of_the_other_two(yard):
    ref = draft(yard, RECORDS, **LOANS)
    fields = browser_form(yard, "liam", f"/records/{ref}?edit=1")
    assert page(yard, f"{ref}?edit=1").count('class="spec-types"') == 1
    assert not any(k.startswith(("workflows", "screens", "panel")) for k in fields)


def test_each_page_marks_what_differs_from_standard(yard):
    records = loans(yard)
    flows = approve(yard, written(yard, WORKFLOWS, records, workflows=follows(EquipmentLoan=POST)))
    screens = approve(yard, written(yard, SCREENS, records, screens=SHOWN))
    said = page(yard, flows)
    assert "Lend by post" in said and "Differs from Standard" in said
    said = page(yard, screens)
    assert "Loan, short" in said and "Differs from Standard" in said and "Left panel" in said
