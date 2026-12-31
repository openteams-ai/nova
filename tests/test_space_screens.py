"""One type is shown on different screens in two spaces (#577, phase 4): the screen specification a space names says which shared screen
each type has there, and ``Hub.screen_for`` reads it. Walked on equipment loans (``tests/specs.py``)."""
import json
import re

import pytest

import specs
from conftest import M
from nova import schema, specifications
from nova.hub import Invalid
from nova.shown import SCREEN_WORKFLOW
from specs import RECORDS, SCREENS, approve, change, draft, space
from test_carried_workflow import BY_HAND
from test_check_together import FLOW, in_force
from test_gates_asked import do
from test_module_added_pages import _get, _post
from test_spaces_follow import lend
from test_screens import asks, but, put, refused

SHORT = {"id": "loan-short", "title": "What is lent", "shows": True, "tab": [{"label": "Loan", "fields": ["item", "owned_by"]}]}
SEEN = {"id": "loan-seen", "title": "When it is due", "shows": True, "tab": [{"label": "Dates", "fields": ["due"]}]}


def shown(*rows) -> list[dict]:
    return [{"type": t, "action": op, "screen": sc} for t, op, sc in rows]


@pytest.fixture
def yard(hub):
    specs.lending(hub)
    put(hub, "screen", SHORT, SEEN)
    return hub


@pytest.fixture
def two(yard):
    """(the hub, Yard: every type on its usual screens; Shed: a new loan is asked what is lent alone, and its page shows when it is due)."""
    records = approve(yard, draft(yard, RECORDS, name="Shed's own"))
    ref = approve(yard, draft(yard, SCREENS, name="Short", record_specification={"reference": records}, screens=shown(
        ("EquipmentLoan", "create", "loan-short"), ("EquipmentLoan", "edit", "loan-short"), ("EquipmentLoan", "view", "loan-seen"))))
    return yard, space(yard, "Yard"), space(yard, "Shed", record_specification=records, screen_specification=ref)


def new_form(hub, home: str) -> str:
    return _get(hub, "amara", f"/records/EquipmentLoan/new?owned_by={home}")


# ------------------------------------------------------------------------------------------------ two spaces, one type
def test_one_type_is_shown_on_different_screens_in_two_spaces(two):
    hub, home, shed = two
    assert {"item", "due"} <= set(asks(new_form(hub, home)))
    assert "due" not in asks(new_form(hub, shed)) and "item" in asks(new_form(hub, shed))
    rt = hub.record_type("EquipmentLoan")
    here, there = (hub.records.read(*lend(hub, h, due="2026-03-02").split("/")) for h in (home, shed))
    assert hub.screens_of(rt, here) == {}
    assert {n: sc.id for n, sc in hub.screens_of(rt, there).items()} == {"create": "loan-short", "edit": "loan-short", "view": "loan-seen"}
    pages = [_get(hub, "amara", f"/records/EquipmentLoan/{r['id']}?edit=1") for r in (here, there)]
    assert ['name="due"' in p for p in pages] == [True, False]


def test_a_list_offers_to_change_what_the_screen_of_each_row_s_space_asks(two):
    hub, home, shed = two
    here, there = lend(hub, home), lend(hub, shed)
    hub.save_view(M(hub, "amara"), json.dumps({"id": "loans", "title": "Loans", "widget": [
        {"kind": "table", "title": "Loans", "type": "EquipmentLoan", "columns": ["item", "due"], "edit": True}]}))
    page = _get(hub, "amara", "/views/loans")
    assert [f"/records/{r}/field/due" in page for r in (here, there)] == [True, False]


def test_the_edit_screen_an_automation_shows_is_that_of_the_record_s_space(two):
    hub, home, shed = two
    shows = {"id": "ask", "title": "Ask more", "action": "screen.show", "params": {"screen": "edit", "to": "amara"}}
    in_force(hub, ("type", {**BY_HAND, **specs.HOME, "screens": {"edit": "loan-seen"}}),
             ("workflow", but(FLOW, edge=[{**FLOW["edge"][0], "do": [shows]}, FLOW["edge"][1]])))
    for h, want in ((home, ["due"]), (shed, ["item"])):
        ref = lend(hub, h)
        do(hub, "amara", ref, step="lend")
        run = hub.db.runs.find_one({"workflow_id": SCREEN_WORKFLOW, "record": ref})
        run, _, step = hub.engine.step_of(hub.db.items.find_one({"run_id": run["id"], "kind": "task"}))
        got = [f["name"] for t in hub.engine.screen_view(M(hub, "amara"), run, step)["tabs"] for f in t["fields"]]
        assert [n for n in got if n in ("item", "due")] == want


def test_what_is_kept_deeper_in_the_space_and_what_is_in_no_space(two):
    """A loan's note follows the space the loan is in; a record in no space, and a type asked about with no record, have the usual one."""
    hub, home, shed = two
    put(hub, "screen", {"id": "words", "title": "Words", "tab": [{"label": "Said", "fields": ["words"]}]})
    ref = specifications.followed(hub, specifications.SCREENS, hub.records.read(*shed.split("/")))
    rows = hub.records.read(*ref.split("/"))["screens"]
    change(hub, ref, screens=[*rows, *shown(("LoanNote", "edit", "words"))])
    approve(hub, ref)
    rt = hub.record_type("LoanNote")
    for h, want in ((home, None), (shed, "words")):
        got = hub.screen_for(rt, "edit", {"resourceType": "LoanNote", "owned_by": {"reference": lend(hub, h)}})
        assert (got and got.id) == want
    assert hub.screen_for(rt, "edit") is None and hub.screen_for(rt, "edit", {"resourceType": "LoanNote"}) is None


def test_what_is_sent_is_read_as_the_form_that_was_shown(two):
    """The form was opened in one space and another is chosen on it: what it asked for is kept, whatever the other's screen shows."""
    hub, home, shed = two
    for opened, chosen, due in ((home, shed, "2026-03-02"), (shed, home, None)):
        page = new_form(hub, opened)
        assert re.search(rf'<input type="hidden" name="_in" value="{opened}">', page)
        code, head, said = _post(hub, "amara", "/records/EquipmentLoan", _in=opened, item=f"Ladder {opened}", owned_by=chosen, due="2026-03-02")
        assert code == 303, said[-2000:]
        made = next(r for r in hub.records.search("EquipmentLoan") if r["item"] == f"Ladder {opened}")
        assert schema.ref_of(made["owned_by"]) == chosen and made.get("due") == due


# ------------------------------------------------------------------------------------------------ what one says is checked
@pytest.mark.parametrize("rows, why", [
    (shown(("EquipmentLoan", "edit", "loan-short"), ("EquipmentLoan", "edit", "loan-seen")), "Equipment loan is listed twice for a change"),
    (shown(("EquipmentLoan", "edit", "no-such")), "'no-such' is not one of"),
    (shown(("Sketch", "view", "loan-seen")), "Sketch has no field 'due', which its view screen, When it is due, shows"),
    (shown(("EquipmentLoan", "create", "loan-seen")), "item is required on Equipment loan"),
])
def test_what_it_says_is_checked_when_it_is_saved(yard, rows, why):
    with pytest.raises(Invalid) as no:
        draft(yard, SCREENS, screens=rows)
    assert why in "; ".join(no.value.problems)


def test_a_screen_and_a_type_stay_such_that_the_type_can_show_it(two):
    hub, _, _ = two
    told = lambda reasons: "\n".join(specifications.told(hub, reasons, M(hub, "rana")))   # noqa: E731
    said = "the screen specification Short gives it to a type that can't show it: Equipment loan has no field 'words'"
    assert said in told(refused(hub, "screen", but(SHORT, tab=[{"fields": ["item", "owned_by", "words"]}])))
    loan = json.loads(hub.record_type("EquipmentLoan").source)
    loan["field"] = [f for f in loan["field"] if f["name"] != "due"]
    assert "the screen When it is due, which the screen specification Short gives it" in told(refused(hub, "type", loan))
    with pytest.raises(Invalid) as no:
        hub.retire(M(hub, "rana"), "screen", "loan-seen", "Not needed")
    assert "the screen specification Short names it" in told(no.value.problems)


def test_a_changed_screen_is_shown_in_the_space_at_once_and_its_page_says_where_it_is_used(two):
    hub, _, shed = two
    put(hub, "screen", but(SHORT, tab=[{"label": "Loan", "fields": ["item", "owned_by", "due"]}]))
    assert "due" in asks(new_form(hub, shed))
    ref, = hub.given_as("loan-short")
    used = _get(hub, "amara", "/define/screens/loan-short").partition("Where it is used</h2>")[2].partition("</div>")[0]
    assert f'href="/records/{ref}"' in used
