"""A workflow and a screen specification are each written for one record specification (#785, ``nova/written_for.py``), and a space is set
up by the space specification that names the ones written for the same one (#791). All invented: the yard of ``tests/specs.py``."""
import pytest

import specs
from conftest import M
from nova import approved, specifications
from nova.hub import Denied, Invalid
from specs import POSTED, RECORDS, SCREENS, STD, WORKFLOWS, approve, change, draft, follows, held, offers, space
from test_screens import put
from test_space_panel import SHORT

POST = "lend-by-post"
HAND = "equipment-loan"


@pytest.fixture
def yard(hub):
    specs.lending(hub)
    put(hub, "screen", SHORT)
    hub.loans = approve(hub, draft(hub, RECORDS, name="Loans", types=offers("EquipmentLoan", "LoanNote")))
    hub.permissions = specs.written_for(hub, hub.loans)
    return hub


def refused(words: str, call, *args, **more):
    with pytest.raises((Invalid, Denied)) as no:
        call(*args, **more)
    said = "; ".join(getattr(no.value, "problems", None) or [str(no.value)])
    assert words in said, said


def link(ref: str) -> dict:
    return {"record_specification": {"reference": ref}}


def flows(hub, name: str = "By post", records: str | None = None, workflow: str = POST) -> str:
    return draft(hub, WORKFLOWS, name=name, workflows=follows(EquipmentLoan=workflow), **link(records or hub.loans))


def yard_space(hub, name: str, **by) -> str:
    return space(hub, name, permission_specification=hub.permissions, **by)


def names(hub, ref: str, kind: str) -> str:
    """The specification of a kind that the space ``ref`` follows, by reference: "" for none."""
    hub._request_forgets()
    return specifications.followed(hub, kind, held(hub, ref))


def follows_in(hub, ref: str) -> str:
    hub._request_forgets()
    return specifications.workflow_of(hub, hub.record_type("EquipmentLoan"), held(hub, ref)) or HAND


def loan(hub, space_ref: str) -> str:
    made = hub.create_record(M(hub, "amara"), "EquipmentLoan", {"item": "Ladder", "owned_by": {"reference": space_ref}})
    return f"EquipmentLoan/{made['id']}"


def test_one_is_written_for_a_record_specification_that_is_in_force(yard):
    refused("say which record specification it is written for", yard.create_record, M(yard, "liam"), WORKFLOWS, {"name": "For nothing"})
    waiting = draft(yard, RECORDS, name="Waiting", types=offers("EquipmentLoan"))
    early = flows(yard, records=waiting)   # a draft may name a draft, to be approved with it; on its own it is not sent
    refused("it is not in force", yard.move_record, M(yard, "liam"), early, approved.REVIEW)


def test_a_line_is_only_written_for_a_type_the_record_specification_lists(yard):
    sketches = approve(yard, draft(yard, RECORDS, name="Sketches", types=offers("Sketch")))
    refused("Equipment loan: the record specification doesn't list this type", draft, yard, SCREENS, name="Counter",
            screens=[{"type": "EquipmentLoan", "action": "view", "screen": "loan-short"}], **link(sketches))


def test_a_line_of_a_type_that_was_taken_out_stays(yard):
    by_post = approve(yard, flows(yard))
    change(yard, yard.loans, types=offers("Sketch"))
    approve(yard, yard.loans)
    change(yard, by_post, name="Still by post")
    assert approve(yard, by_post)
    assert [r["type"] for r in specifications.says(yard, by_post)["workflows"]] == ["EquipmentLoan"]


def test_what_it_is_written_for_does_not_change_once_it_has_been_in_force(yard):
    by_post = flows(yard)
    other = approve(yard, draft(yard, RECORDS, name="Other", types=offers("EquipmentLoan")))
    yard.update_record(M(yard, "liam"), by_post, link(other))   # (not yet approved)
    approve(yard, by_post)
    refused("does not change", change, yard, by_post, **link(yard.loans))


def test_two_spaces_on_the_same_permissions_follow_their_own_workflows(yard):
    by_post = approve(yard, flows(yard))
    by_hand = approve(yard, flows(yard, "By hand", workflow=HAND))
    post, hand = yard_space(yard, "Post", workflow_specification=by_post), yard_space(yard, "Hand", workflow_specification=by_hand)
    states = [held(yard, loan(yard, s))["meta"]["workflow"] for s in (post, hand)]
    assert states == [POST, HAND]
    liam = M(yard, "liam")
    lists = [yard.lists_in(yard.record_type("EquipmentLoan"), specifications.followed(yard, specifications.PERMISSIONS, held(yard, s)))
             for s in (post, hand)]
    assert lists[0] == lists[1] and yard.may(liam, "view", loan(yard, post)) == yard.may(liam, "view", loan(yard, hand))


def test_a_space_follows_what_its_space_specification_names_and_a_new_one_told_nothing_follows_standard(yard):
    by_post = approve(yard, flows(yard))
    bare, posting = yard_space(yard, "Bare"), yard_space(yard, "Post", workflow_specification=by_post)
    assert names(yard, bare, WORKFLOWS) == names(yard, bare, SCREENS) == "" and follows_in(yard, bare) == HAND
    assert names(yard, posting, WORKFLOWS) == by_post and follows_in(yard, posting) == POST
    told_nothing = space(yard, "Standard")
    assert names(yard, told_nothing, specifications.SPACE) == f"{specifications.SPACE}/standard"
    assert names(yard, told_nothing, WORKFLOWS) == f"{WORKFLOWS}/standard"


def test_a_workflow_specification_that_comes_into_force_changes_what_no_space_follows(yard):
    bare = yard_space(yard, "Bare")
    there = loan(yard, bare)
    approve(yard, flows(yard))   # (nothing is asked of the records there: no space follows it until a space specification names it)
    assert names(yard, bare, WORKFLOWS) == "" and follows_in(yard, bare) == HAND and held(yard, there)["meta"]["workflow"] == HAND


# ------------------------------------------------------------------ an organization whose spaces still name the three (before #791)
@pytest.fixture
def old(yard):
    specs.as_before_791(yard)
    return yard


def test_the_first_for_a_record_specification_is_written_into_its_spaces_and_a_second_into_none(old):
    bare, standard = yard_space(old, "Bare"), space(old, "Standard")
    first = approve(old, flows(old))
    assert names(old, bare, WORKFLOWS) == first and follows_in(old, bare) == POST
    assert names(old, standard, WORKFLOWS) == f"{WORKFLOWS}/standard"
    second = approve(old, flows(old, "By hand", workflow=HAND))
    assert names(old, bare, WORKFLOWS) == first and second != first


def test_the_first_says_what_becomes_of_the_records_that_are_there(old):
    bare = yard_space(old, "Bare")
    there = loan(old, bare)
    first = flows(old)
    with pytest.raises(Invalid, match="what happens to the records"):
        old.move_record(M(old, "liam"), first, approved.REVIEW)
    old.update_record(M(old, "liam"), first, {"moves": [{"type": "EquipmentLoan", "from": f"{HAND}/asked", "to": "asked"}]})
    approve(old, first)
    assert names(old, bare, WORKFLOWS) == first and held(old, there)["meta"]["workflow"] == POST


def test_it_is_approved_by_another_than_wrote_it(yard):
    bare = yard_space(yard, "Bare")
    first = flows(yard)
    yard.move_record(M(yard, "liam"), first, approved.REVIEW)
    with pytest.raises((Invalid, Denied)):
        yard.approve_record(M(yard, "liam"), first, approved.IN_FORCE)
    assert approved.in_force(yard, first) is None and names(yard, bare, WORKFLOWS) == ""


def test_what_a_space_uses_is_not_changed_by_editing_it(yard):
    by_post, by_hand = approve(yard, flows(yard)), approve(yard, flows(yard, "By hand", workflow=HAND))
    at = yard_space(yard, "Post", workflow_specification=by_post)
    other = names(yard, yard_space(yard, "Hand", workflow_specification=by_hand), specifications.SPACE)
    for to in (other, None):
        refused("not changed by editing the space", yard.update_record, M(yard, "rana"), at,
                {**held(yard, at), "space_specification": {"reference": to} if to else None})
    assert names(yard, at, WORKFLOWS) == by_post


def test_a_record_specification_says_no_workflow_and_no_screen(yard):
    for said in ({"workflows": follows(EquipmentLoan=POST)}, {"panel": [{"shows": "views"}]}):
        refused("says only which types a space holds", yard.create_record, M(yard, "liam"), RECORDS, {"name": "Old way", "offers": "every", **said})
