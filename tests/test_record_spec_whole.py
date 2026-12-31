"""A record specification says, for each type, its workflow and its screens, and what the left panel lists (#785): what it refuses, what a
change of it does, what becomes of the records there, and its form and page. All invented: the yard of ``tests/specs.py``."""
import re

import pytest

import specs
from conftest import M
from nova import approved, space_panel, specifications
from nova import specification_effects as effects
from nova.hub import Invalid
from specs import RECORDS, approve, browser_form, change, draft, follows, held, offers, send, space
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


def test_one_specification_says_the_workflow_the_screens_and_the_panel_of_a_space(yard):
    ref = approve(yard, draft(yard, RECORDS, **LOANS, workflows=follows(EquipmentLoan=POST), screens=SHOWN, panel=PANEL))
    shed = yard.records.read(*space(yard, "Shed", record_specification=ref).split("/"))
    rt = yard.record_type("EquipmentLoan")
    assert specifications.workflow_of(yard, rt, shed) == POST
    assert specifications.screen_of(yard, rt, "view", shed) == "loan-short"
    assert space_panel.structure(yard, shed) == space_panel.entries(PANEL)
    assert set(specifications.fields_of(yard.record_type("Space"))) == {RECORDS, specifications.PERMISSIONS}
    assert yard.record_type("WorkflowSpecification") is None and yard.record_type("ScreenSpecification") is None
    assert specifications.named_in(yard, "workflow", POST) == [ref] == specifications.named_in(yard, "screen", "loan-short")


@pytest.mark.parametrize("says, why", [
    ({"workflows": follows(EquipmentLoan=POST)}, "Equipment loan: it is given a workflow here, but the specification does not offer it"),
    ({"screens": SHOWN}, "Equipment loan: it is given a screen here, but the specification does not offer it"),
])
def test_a_workflow_or_a_screen_for_a_type_it_does_not_offer_is_refused(yard, says, why):
    with pytest.raises(Invalid) as no:
        draft(yard, RECORDS, offers="listed", types=offers("Sketch"), **says)
    assert why in "; ".join(no.value.problems)


def test_a_type_taken_out_takes_its_lines_with_it(yard):
    ref = approve(yard, draft(yard, RECORDS, **LOANS, workflows=follows(EquipmentLoan=POST)))
    with pytest.raises(Invalid) as no:
        change(yard, ref, types=offers("Sketch"))
    assert "does not offer it" in "; ".join(no.value.problems)
    yard.update_record(M(yard, "liam"), ref, {"types": offers("Sketch"), "workflows": []})
    approve_again(yard, ref)


def approve_again(hub, ref):
    hub.move_record(M(hub, "liam"), ref, approved.REVIEW)
    hub.approve_record(M(hub, "amara"), ref, approved.IN_FORCE)


def test_a_line_the_version_in_force_holds_for_a_type_it_does_not_offer_stays(yard):
    """What the upgrade brings: it is kept as it is while the rest is changed, and the form sends it back."""
    ref = approve(yard, draft(yard, RECORDS, offers="listed", types=offers("Sketch")))
    approved.put_again(yard, ref, {"screens": SHOWN}, "as the upgrade brings it")
    yard._request_forgets()
    change(yard, ref, name="Sketches")
    assert "Types it does not offer" in page(yard, ref)
    before = held(yard, ref)["screens"]
    send(yard, "liam", f"/records/{ref}/edit", browser_form(yard, "liam", f"/records/{ref}?edit=1"))
    assert held(yard, ref)["screens"] == before == SHOWN
    with pytest.raises(Invalid):   # another line for such a type is not written
        yard.update_record(M(yard, "liam"), ref, {"screens": [*SHOWN, {**SHOWN[0], "action": "edit"}]})


def test_a_change_says_what_holds_otherwise_for_each_part(yard):
    was = {"offers": "listed", "types": offers("EquipmentLoan", "LoanNote")}
    now = {**was, "workflows": follows(EquipmentLoan=POST), "screens": SHOWN, "panel": PANEL}
    got = effects.steps(yard, RECORDS, was, now)
    assert [s[0] for s in got] == ["workflow", "screen", "panel"]
    assert got[0][1:] == ("EquipmentLoan", "equipment-loan", POST) and got[1][1:3] == ("EquipmentLoan", "view")
    assert not effects.steps(yard, RECORDS, now, dict(now))
    ref = approve(yard, draft(yard, RECORDS, **was))
    change(yard, ref, workflows=follows(EquipmentLoan=POST), screens=SHOWN)
    words = re.sub(r"<[^>]+>", "", page(yard, ref))
    assert "a new one follows Lend by post instead of" in words and "shown on Loan, short instead of" in words


def test_records_that_are_there_are_mapped_and_moved_when_it_is_approved(yard):
    ref = approve(yard, draft(yard, RECORDS, **LOANS))
    shed = space(yard, "Shed", record_specification=ref)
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


def test_its_form_has_one_list_of_types_with_each_type_s_workflow_and_screens(yard):
    ref = draft(yard, RECORDS, **LOANS)
    fields = browser_form(yard, "liam", f"/records/{ref}?edit=1")
    html = page(yard, f"{ref}?edit=1")
    assert html.count('class="spec-types"') == 1 and 'class="spec-follows spec-screens"' not in html
    assert html.count('<details class="spec-of"') == len(yard.kept_in_spaces())
    flow = next(k.removesuffix(".type") for k, v in fields.items() if k.startswith("workflows.") and v == ["EquipmentLoan"])
    view = next(k.removesuffix(".action") for k, v in fields.items() if k.startswith("screens.") and k.endswith(".action") and v == ["view"]
                and fields[k.replace(".action", ".type")] == ["EquipmentLoan"])
    send(yard, "liam", f"/records/{ref}/edit", {**fields, f"{flow}.workflow": POST, f"{view}.screen": "loan-short"})
    assert held(yard, ref)["workflows"] == follows(EquipmentLoan=POST) and held(yard, ref)["screens"] == SHOWN
    # a type whose box is not ticked takes no line with it
    fields = browser_form(yard, "liam", f"/records/{ref}?edit=1")
    out = next(k for k, v in fields.items() if k.startswith("types.") and v == ["EquipmentLoan"])
    less = {k: v for k, v in fields.items() if k != out and fields.get(k) != ["LoanNote"]} | {"offers": "listed", "types.9.type": "Sketch"}
    send(yard, "liam", f"/records/{ref}/edit", less)
    assert not held(yard, ref).get("workflows") and not held(yard, ref).get("screens")


def test_the_page_says_each_type_s_workflow_and_screens_and_marks_what_differs(yard):
    ref = approve(yard, draft(yard, RECORDS, **LOANS, workflows=follows(EquipmentLoan=POST), screens=SHOWN))
    html = page(yard, ref)
    assert "Lend by post" in html and "Loan, short" in html and "Differs from Standard" in html and "Left panel" in html
