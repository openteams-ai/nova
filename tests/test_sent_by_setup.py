"""Setup's workflow says who signs a specification or a drawing into force, and who approves what an upgrade proposes beside a changed
definition: with what Nova comes with, the same people; an organization takes a gate off, and what was sent keeps what was said."""
import pytest

from conftest import M
from nova import approved, remarks, setup_flow, specifications
from nova.hub import Denied, Invalid
from nova.setup_flow import DRAFT, IN_FORCE, RETIRED, REVIEW
from specs import WORKFLOWS, draft
from test_drawings import wall  # noqa: F401 - a fixture, on the workshop: rana and amara own policy
from test_module_added_pages import _get
from test_module_kept import mods  # noqa: F401 - a fixture
from test_screens_shipped import LOAN, hub as harbour, named, upgrade  # noqa: F401 - harbour: lee and kai own policy, with the module loans
from test_setup_flow import LOOK, ask, follow
from test_specifications import yard  # noqa: F401 - rana, its owner, and amara own policy
from test_upgrade_definitions import ours

ONE = "A second person is not asked: whoever wrote or changed it may approve it."
SELF = "whoever wrote or changed it does not also approve it"
WHY = "nobody else is in today"


def off(**says) -> tuple:
    """The gates of the move into force are these: none, unless said."""
    return ask(REVIEW, IN_FORCE, gates=[], **says) if "gates" not in says else ask(REVIEW, IN_FORCE, **says)


def sent(hub, ref: str, by: str) -> str:
    hub.move_record(M(hub, by), ref, REVIEW)
    return ref


def signs(hub, ref: str, who: str, *reason) -> None:
    hub.approve_record(M(hub, who), ref, IN_FORCE, alone=reason[0] if reason else "")


def waits(hub, who: str, alone: bool = False) -> list[str]:
    return [w["what"] for w in hub.waiting_approvals(M(hub, who), alone=alone)]


def one_of_amara_s(hub, name: str = "Under way") -> str:
    return draft(hub, WORKFLOWS, "amara", name=name)


# ------------------------------------------------------------------------------------------ a specification
def test_a_specification_is_signed_by_the_same_people_as_before(yard):  # noqa: F811
    ref = sent(yard, one_of_amara_s(yard), "amara")
    with pytest.raises(Denied, match=SELF):
        signs(yard, ref, "amara")
    assert ONE not in _get(yard, "rana", f"/records/{ref}/move?to={IN_FORCE}")
    signs(yard, ref, "rana")
    assert approved.in_force(yard, ref) and yard.verify()["ok"]


def test_with_the_gate_off_whoever_wrote_a_specification_signs_it_and_its_page_says_so(yard):  # noqa: F811
    before = sent(yard, one_of_amara_s(yard, "Sent before"), "amara")
    follow(yard, off())
    with pytest.raises(Denied, match=SELF):   # as it was sent
        signs(yard, before, "amara")
    ref = sent(yard, one_of_amara_s(yard), "amara")
    assert ONE in _get(yard, "amara", f"/records/{ref}/move?to={IN_FORCE}")
    assert any("Under way" in w for w in waits(yard, "amara"))
    signs(yard, ref, "amara")
    assert approved.in_force(yard, ref) and yard.verify()["ok"]
    yard.move_record(M(yard, "amara"), before, DRAFT)   # sent again, it is sent under what is said now
    signs(yard, sent(yard, before, "amara"), "amara")


def test_where_the_owner_does_not_stand_in_they_do_not_sign_their_own(yard):  # noqa: F811
    follow(yard, off(gates=[setup_flow.SECOND]))
    ref = sent(yard, draft(yard, WORKFLOWS, "rana", name="Rana's"), "rana")
    assert not any("Rana's" in w for w in waits(yard, "rana", alone=True))
    with pytest.raises(Denied):
        signs(yard, ref, "rana", WHY)
    signs(yard, ref, "amara")


# ------------------------------------------------------------------------------------------ a drawing
def test_a_drawing_goes_by_setup_s_workflow_its_groups_too(wall):  # noqa: F811
    hub = wall.hub
    theirs = wall.drawing(by="amara")
    wall.move(theirs, "review", "amara")
    with pytest.raises(Denied, match=SELF):
        wall.approve(theirs, "amara")
    only = next(g for g in hub.roles_of("rana") if g not in hub.roles_of("amara") and g in hub.group_names())
    follow(hub, off(groups=[only]))
    with pytest.raises(Denied, match=SELF):   # sent before: a second person still
        wall.approve(theirs, "amara")
    mine = wall.drawing(by="rana")
    wall.move(mine, "review", "rana")
    with pytest.raises(Denied, match="makes in Setup"):   # the move's groups, of the drawing too
        wall.approve(mine, "amara")
    wall.approve(mine, "rana")
    assert wall.runs(mine, "liam")[1] and hub.verify()["ok"]


# ------------------------------------------------------------------------------------------ what an upgrade proposes
OURS, THEIRS = named(LOAN, summary="As we lend"), named(LOAN, summary="As the module says it now")


def proposed(harbour, mods, *ops) -> int:  # noqa: F811
    """The module's next version of a type the organization changed, waiting: kai upgraded. ``ops``: of Setup's workflow, before that."""
    ours(harbour, OURS)
    if ops:
        follow(harbour, *ops, by="lee", second="kai")
    [(_, v)] = upgrade(harbour, mods, "2", [THEIRS]).items()
    return v


def summary(harbour) -> str:  # noqa: F811
    return remarks.meaning(harbour._active_row("type", "Loan")["source"])["summary"]


def test_what_an_upgrade_proposes_is_approved_by_the_same_people_as_before(harbour, mods):  # noqa: F811
    v = proposed(harbour, mods)
    with pytest.raises(Denied, match="does not approve it"):
        harbour.approve(M(harbour, "kai"), "type", "Loan", v)
    harbour.approve(M(harbour, "lee"), "type", "Loan", v)
    assert summary(harbour) == THEIRS["summary"]


def test_with_the_gate_off_whoever_upgraded_approves_it(harbour, mods):  # noqa: F811
    v = proposed(harbour, mods, off())
    harbour.approve(M(harbour, "kai"), "type", "Loan", v)
    assert summary(harbour) == THEIRS["summary"] and harbour.verify()["ok"]


def test_what_an_upgrade_proposes_asks_what_the_move_asks(harbour, mods):  # noqa: F811
    v = proposed(harbour, mods, *LOOK, ask(REVIEW, IN_FORCE, comment=True))
    with pytest.raises(Denied, match="nothing comes into force from there"):
        harbour.approve(M(harbour, "lee"), "type", "Loan", v)
    harbour.move_version(M(harbour, "lee"), "type", "Loan", v, REVIEW)
    with pytest.raises(Denied, match="comment"):
        harbour.approve(M(harbour, "lee"), "type", "Loan", v)
    harbour.approve(M(harbour, "lee"), "type", "Loan", v, comment="as it came")


# ------------------------------------------------------------------------------------------ taking one out of force
def test_a_specification_is_retired_by_two_where_setup_s_move_asks_a_second_person(yard):  # noqa: F811
    ref = sent(yard, one_of_amara_s(yard), "amara")
    signs(yard, ref, "rana")
    yard.move_record(M(yard, "liam"), ref, RETIRED, comment="no longer lent")
    assert approved.in_force(yard, ref)
    yard.move_record(M(yard, "amara"), ref, RETIRED, comment="agreed")
    assert approved.in_force(yard, ref) is None and yard.verify()["ok"]


def test_a_drawing_is_retired_by_two_the_same_way(wall):  # noqa: F811
    ref = wall.approved()
    wall.move(ref, "retired", "amara", comment="old")
    assert wall.runs(ref, "liam")
    wall.move(ref, "retired", "rana", comment="agreed")
    assert not wall.runs(ref, "noor") and wall.hub.verify()["ok"]


def test_what_is_in_force_is_not_deleted_round_its_retirement(wall):  # noqa: F811
    ref = wall.approved()
    with pytest.raises((Denied, Invalid)):
        wall.hub.delete_record(M(wall.hub, "liam"), ref, "gone")


def test_a_retirement_that_was_asked_for_waits_and_can_be_taken_back(yard):  # noqa: F811
    ref = sent(yard, one_of_amara_s(yard), "amara")
    signs(yard, ref, "rana")
    page = f"/records/{ref}/move?to={RETIRED}"
    assert "making this move asks for that" in _get(yard, "liam", page)
    with pytest.raises(Denied, match="retired by its Retire move"):
        yard.update_record(M(yard, "rana"), ref, {approved.STATUS: RETIRED}, comment="old")
    yard.move_record(M(yard, "amara"), ref, RETIRED, comment="no longer lent")
    assert any(w.startswith("Retiring") for w in waits(yard, "rana")) and not waits(yard, "amara")
    with pytest.raises(Denied, match="you asked to retire it"):
        yard.move_record(M(yard, "amara"), ref, RETIRED, comment="now")
    assert "Making this move agrees to it" in _get(yard, "rana", page)
    assert "Withdraw the ask to retire" in _get(yard, "amara", page)
    with pytest.raises(Denied):
        yard.withdraw_retire_ask(M(yard, "liam"), ref)
    yard.withdraw_retire_ask(M(yard, "amara"), ref)
    assert not any(w.startswith("Retiring") for w in waits(yard, "rana")) and approved.in_force(yard, ref)


def test_the_owner_retires_alone_with_a_reason(yard):  # noqa: F811
    ref = sent(yard, one_of_amara_s(yard), "amara")
    signs(yard, ref, "rana")
    yard.move_record(M(yard, "rana"), ref, RETIRED, comment="no longer lent")
    assert [w["what"] for w in yard.waiting_approvals(M(yard, "rana"), alone=True) if w["what"].startswith("Retiring")]
    yard.approve_record(M(yard, "rana"), ref, RETIRED, alone=WHY)
    assert approved.in_force(yard, ref) is None and yard.verify()["ok"]
    assert yard.approved_alone()[0]["reason"] == WHY


def test_with_the_gate_off_one_policy_owner_retires(yard):  # noqa: F811
    ref = sent(yard, one_of_amara_s(yard), "amara")
    signs(yard, ref, "rana")
    follow(yard, ask(IN_FORCE, RETIRED, gates=[]))
    yard.move_record(M(yard, "liam"), ref, RETIRED, comment="old")   # not a policy owner: asked for
    assert approved.in_force(yard, ref)
    yard.move_record(M(yard, "amara"), ref, RETIRED, comment="old")
    assert approved.in_force(yard, ref) is None
