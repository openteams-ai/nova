"""Nova's own Standard screen specification counts wherever no other is said (#766): for a record in no space, for a space that
names none, and for a question that is about no record. A type whose text names no screen has the ones Standard names. Walked on the
equipment loans of ``tests/specs.py``."""
import pytest

import specs
from conftest import M
from nova import approved, specification_effects as effects, specifications
from nova.hub import Invalid
from specs import RECORDS, SCREENS, approve, change, draft, space
from test_check_together import in_force
from test_module_added_pages import _get
from test_screens import but, put
from test_space_named_screens import BACK, NEEDED, RETURNED, asked, lent, signed_off, stored, way_back
from test_space_screens import SEEN, shown, yard  # noqa: F401 - yard is a fixture
from test_spaces_follow import lend

STANDARD = f"{SCREENS}/standard"


def say(hub, *rows) -> None:
    """Standard says ``rows``, written by one policy owner and approved by another."""
    change(hub, STANDARD, screens=shown(*rows))
    approve(hub, STANDARD)


def shown_on(hub, rec=None) -> str | None:
    got = hub.screen_for(hub.record_type("EquipmentLoan"), "view", rec)
    return got and got.id


def test_standard_holds_where_no_other_specification_is_said(yard):  # noqa: F811
    records = approve(yard, draft(yard, RECORDS, name="Shed's own"))
    own = approve(yard, draft(yard, SCREENS, name="Bare", record_specification={"reference": records}))
    home, shed = space(yard, "Yard"), space(yard, "Shed", record_specification=records, screen_specification=own)
    say(yard, ("EquipmentLoan", "view", "loan-seen"))
    here, there = (yard.records.read(*lend(yard, h).split("/")) for h in (home, shed))
    assert shown_on(yard) == "loan-seen"                     # asked about no record
    assert shown_on(yard, {"resourceType": "EquipmentLoan"}) == "loan-seen"   # a record in no space
    assert shown_on(yard, here) == "loan-seen"
    assert shown_on(yard, there) is None                     # its specification names none: the type's fields in their order
    loft = space(yard, "Loft", record_specification=records)   # names no screen specification at all
    assert shown_on(yard, yard.records.read(*lend(yard, loft).split("/"))) == "loan-seen"


def test_a_type_lets_go_of_a_screen_that_standard_names(two_ways):
    hub, home = two_ways
    say(hub, ("EquipmentLoan", "sign-off", "loan-back"))
    put(hub, "type", but(NEEDED, screens={}))
    assert hub.record_type("EquipmentLoan").shared_screens == {}
    assert hub.screen_names(hub.record_type("EquipmentLoan")) == ["sign-off"]
    assert asked(hub, lent(hub, home)) == (["condition"], ["condition"])


def test_a_name_nothing_asks_for_and_no_specification_gives_is_not_one(two_ways):
    hub, _ = two_ways
    with pytest.raises(Invalid) as no:
        say(hub, ("EquipmentLoan", "second-look", "loan-back"))
    assert "'second-look' is not one of" in "; ".join(no.value.problems)


@pytest.fixture
def two_ways(hub):
    """(the hub with the loan's sign-off, which its workflow's way back asks, a space)."""
    specs.lending(hub)
    put(hub, "screen", BACK)
    put(hub, "type", RETURNED)
    in_force(hub, ("workflow", signed_off()))
    put(hub, "type", NEEDED)
    return hub, space(hub, "Yard")


def test_a_name_a_move_asks_for_is_looked_for_in_standard_when_the_space_names_none(two_ways):
    hub, _ = two_ways
    records = approve(hub, draft(hub, RECORDS, name="Shed's own"))
    own = approve(hub, draft(hub, SCREENS, name="Bare", record_specification={"reference": records}))
    shed = space(hub, "Shed", record_specification=records, screen_specification=own)
    say(hub, ("EquipmentLoan", "sign-off", "loan-back"))
    put(hub, "type", but(NEEDED, screens={}))
    assert asked(hub, lent(hub, shed)) == (["condition"], ["condition"])


def test_a_screen_that_is_missing_stops_no_move_and_the_approver_of_the_workflow_reads_of_it(two_ways):
    hub, home = two_ways
    put(hub, "type", but(NEEDED, screens={}))   # nothing names one for the sign-off: not refused
    wf = hub._workflow_in_force(signed_off()["id"])
    assert hub.screens_missing(wf) == [
        "the screen “sign-off” is missing for equipment loan: the way out returned asks only what it names itself"]
    assert any("is missing for equipment loan" in x for x in hub.agent_impact_of(wf, wf))
    ref = lent(hub, home)
    assert way_back(hub, stored(hub, ref)) == ["condition"]   # what the move needs


def test_the_approver_of_standard_reads_that_a_screen_would_be_missing(two_ways):
    hub, _ = two_ways
    say(hub, ("EquipmentLoan", "sign-off", "loan-back"))
    put(hub, "type", but(NEEDED, screens={}))
    change(hub, STANDARD, screens=[])
    hub.move_record(M(hub, "liam"), STANDARD, approved.REVIEW)
    page = _get(hub, "amara", f"/records/{STANDARD}")
    assert "is then missing for equipment loan" in page


def test_a_move_s_screen_that_only_standard_names_is_not_unlike_standard(two_ways):
    hub, _ = two_ways
    say(hub, ("EquipmentLoan", "sign-off", "loan-back"))
    put(hub, "type", but(NEEDED, screens={}))
    assert effects.unlike_standard(hub, SCREENS, {"screens": []}) == set()


def test_what_is_read_once_is_read_anew_when_a_specification_is_written(two_ways):
    hub, _ = two_ways
    with specifications.given_once():
        assert not [g for g in specifications.screens_given(hub) if g["screen"] == "loan-back"]
        say(hub, ("EquipmentLoan", "sign-off", "loan-back"))
        assert [g["type"] for g in specifications.screens_given(hub) if g["screen"] == "loan-back"] == ["EquipmentLoan"]
