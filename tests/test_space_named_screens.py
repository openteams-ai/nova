"""A space chooses the screens its records have under any name, not only for a new one, a change and the page (issue #592, phase 5): two
spaces, one type, one workflow, and each its own sign-off. Walked on the equipment loans of ``tests/specs.py``: a loan is lent, and whoever
takes it back says what it came back like."""
import copy

import pytest

import specs
from conftest import M
from nova import schema, specifications
from nova.hub import Invalid
from specs import HOME, RECORDS, SCREENS, approve, change, draft, space
from test_carried_workflow import BY_HAND
from test_check_together import FLOW, in_force
from test_gates_asked import do, the_item
from test_module_added_pages import _get
from test_screens import but, put
from test_space_screens import shown
from test_spaces_follow import lend

BACK = {"id": "loan-back", "title": "Taken back", "tab": [{"label": "Loan", "fields": ["condition"]}]}
CHECKED = {"id": "loan-checked", "title": "Taken back and checked", "tab": [
    {"label": "Loan", "fields": ["condition"]}, {"label": "Repairs", "fields": ["repairs"]}]}
BARE = {"id": "loan-bare", "title": "Repairs alone", "tab": [{"label": "Repairs", "fields": ["repairs"]}]}
RETURNED = {**BY_HAND, **HOME, "screens": {"sign-off": "loan-back"}, "field": [
    *BY_HAND["field"], {"name": "condition", "label": "Condition", "type": "string"}, {"name": "repairs", "label": "Repairs", "type": "string"}]}
NEEDED = {**RETURNED, "lifecycle": {**RETURNED["lifecycle"], "transition": [
    {"from": ["lent"], "to": "back", "by": "workflow", "requires": ["condition"]}]}}


def signed_off(**way) -> dict:
    """The loan's workflow, whose way back asks the record's sign-off."""
    doc = copy.deepcopy(FLOW)
    next(e for e in doc["edge"] if e["id"] == "returned").update({"screen": "sign-off", **way})
    return doc


@pytest.fixture
def yard(hub):
    specs.lending(hub)
    put(hub, "screen", BACK, CHECKED, BARE)
    put(hub, "type", RETURNED)
    in_force(hub, ("workflow", signed_off()))
    put(hub, "type", NEEDED)
    return hub


@pytest.fixture
def two(yard):
    """(the hub, Yard: a loan's usual sign-off; Shed: one that asks for the repairs too)."""
    records = approve(yard, draft(yard, RECORDS, name="Shed's own"))
    ref = approve(yard, draft(yard, SCREENS, name="Checked", record_specification={"reference": records}, screens=shown(("EquipmentLoan", "sign-off", "loan-checked"))))
    return yard, space(yard, "Yard"), space(yard, "Shed", record_specification=records, screen_specification=ref)


def stored(hub, ref) -> dict:
    return hub.records.read(*ref.split("/"))


def refused(hub, kind, doc) -> list[str]:
    """Why it cannot be put in force: what would break a workflow in force is refused as it is approved."""
    with pytest.raises(Invalid) as no:
        put(hub, kind, doc)
    return no.value.problems


def lent(hub, home) -> str:
    ref = lend(hub, home)
    do(hub, "amara", ref)
    assert stored(hub, ref)["status"] == "lent"
    return ref


def asked(hub, ref) -> tuple[list, list]:
    """What the way back asks: of whoever does the work, and of a move by hand."""
    run = hub.db.runs.find_one({"record": ref, "status": "running"})
    step = hub.workflow(run["workflow_id"], run["version"])[0].step(the_item(hub, ref)["step_id"])
    return list(hub.engine.screen_asked(run, step, "returned")[2]), way_back(hub, stored(hub, ref))


def way_back(hub, rec) -> list:
    """What the move back asks of whoever is shown ``rec``."""
    moves = hub.type_for(hub.record_type("EquipmentLoan"), rec).lifecycle["transition"]
    return list(next(t for t in moves if t.get("edge") == "returned")["asks"])


# ------------------------------------------------------------------------------------------------ two spaces, one type, two screens
def test_one_type_has_a_sign_off_of_its_own_in_each_space_and_a_move_swaps_it(two):
    hub, home, shed = two
    here, there = lent(hub, home), lent(hub, shed)
    assert asked(hub, here) == (["condition"],) * 2
    assert asked(hub, there) == (["condition", "repairs"],) * 2
    with pytest.raises(Invalid, match="repairs"):
        do(hub, "amara", here, record={"condition": "Good", "repairs": "A new rung"})
    assert stored(hub, here)["status"] == "lent"
    hub.update_record(M(hub, "amara"), here, {"owned_by": {"reference": shed}}, agreed=True)   # (what it asks first: tests/test_move_space.py)
    assert asked(hub, here) == (["condition", "repairs"],) * 2
    do(hub, "amara", here, record={"condition": "Good", "repairs": "A new rung"})
    got = stored(hub, here)
    assert (got["status"], got["condition"], got["repairs"]) == ("back", "Good", "A new rung")


def test_a_changed_specification_is_asked_at_once_and_a_record_in_no_space_has_the_usual_one(two):
    hub, _, shed = two
    there, rt = lent(hub, shed), hub.record_type("EquipmentLoan")
    ref = specifications.followed(hub, specifications.SCREENS, stored(hub, shed))
    change(hub, ref, screens=[])
    assert asked(hub, there) == (["condition", "repairs"],) * 2   # (a draft of the next version counts for nothing)
    approve(hub, ref)
    assert asked(hub, there) == (["condition"],) * 2
    assert hub.screen_for(rt, "sign-off").id == hub.screen_for(rt, "sign-off", {"resourceType": rt.id}).id == "loan-back"


def test_who_is_not_told_what_a_record_is_kept_in_is_asked_its_space_s_screen_too(two):
    hub, _, shed = two
    rec = stored(hub, lent(hub, shed))
    assert rec.pop("owned_by") == {"reference": shed}   # as a page has it for a reader who may not read that field
    assert way_back(hub, rec) == ["condition", "repairs"]


def test_what_an_automation_shows_is_the_screen_of_the_record_s_space(two):
    hub, home, shed = two
    doc = signed_off()
    doc["edge"][0]["do"] = [{"id": "ask", "title": "Ask what it is like", "action": "screen.show", "params": {"screen": "sign-off", "to": "liam"}}]
    in_force(hub, ("workflow", doc))
    for at, want in ((home, ["condition"]), (shed, ["condition", "repairs"])):
        ref = lend(hub, at)
        do(hub, "amara", ref)
        run = next(r for r in hub.db.runs.find({"record": ref, "status": "running"}) if r["workflow_id"] == "show-screen")
        step = hub.workflow(run["workflow_id"], run["version"])[0].steps[0]
        assert list(hub.engine.screen_asked(run, step)[2]) == want


# ------------------------------------------------------------------------------------------------ what is checked, whichever changes
@pytest.mark.parametrize("row, why", [
    (("Sketch", "sign-off", "loan-back"), "Sketch has no screen named 'sign-off'"),
    (("EquipmentLoan", "triage", "loan-back"), "'triage' is not one of"),
    (("EquipmentLoan", "sign-off", "loan-seen"), "Equipment loan needs condition to move to 'back'"),
])
def test_a_specification_gives_only_a_screen_that_does_for_what_asks_it(yard, row, why):
    put(yard, "screen", but(BARE, id="loan-seen", title="Seen"))
    with pytest.raises(Invalid) as no:
        draft(yard, SCREENS, screens=shown(row))
    assert why in "; ".join(no.value.problems)


def test_a_screen_a_type_and_a_workflow_stay_such_that_the_space_s_screen_does(two):
    hub, _, _ = two
    by = "the screen specification Checked"
    told = lambda *a: specifications.told(hub, refused(*a), M(hub, "rana"))   # noqa: E731
    gone = told(hub, "screen", but(CHECKED, tab=BARE["tab"]))
    assert any(by in p and "needs condition to move to 'back'" in p for p in gone), gone
    kept = told(hub, "type", but(NEEDED, screens={}))
    assert any(f"{by} gives it a screen under this name" in p for p in kept), kept
    more = {**NEEDED["lifecycle"], "transition": [{**NEEDED["lifecycle"]["transition"][0], "requires": ["condition", "due"]}]}
    put(hub, "screen", but(BACK, tab=[{"fields": ["condition", "due"]}]))
    needs = told(hub, "type", but(NEEDED, lifecycle=more))   # its usual screen shows it, the one Shed has does not
    assert any(by in p and "needs due to move to 'back'" in p for p in needs), needs


# ------------------------------------------------------------------------------------------------ on the record
def test_its_details_name_its_screens_for_whoever_may_change_them_and_say_which_its_space_chose(two):
    hub, home, shed = two
    here, there = lend(hub, home), lend(hub, shed)
    row = {r: _get(hub, "amara", f"/records/{r}") for r in (here, there)}
    assert 'sign-off: <a href="/define/screens/loan-back">Taken back</a></li>' in row[here]
    assert 'sign-off: <a href="/define/screens/loan-checked">Taken back and checked</a> <span class=muted>(chosen by its space)' in row[there]
    assert not hub.is_policy_owner(M(hub, "liam"))
    assert "/define/screens/loan-checked" not in _get(hub, "liam", f"/records/{there}")
