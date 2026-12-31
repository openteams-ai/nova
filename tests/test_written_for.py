"""A workflow and a screen specification are each written for one record specification (#785, ``nova/written_for.py``), and a space is set
up by the three that are written for the same one. All invented: the yard of ``tests/specs.py``."""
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


def names(hub, ref: str, kind: str) -> str | None:
    field = "workflow_specification" if kind == WORKFLOWS else "screen_specification"
    return (held(hub, ref).get(field) or {}).get("reference")


def follows_in(hub, ref: str) -> str | None:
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
    refused("name the workflow specification: several", yard_space, yard, "Neither")
    post, hand = yard_space(yard, "Post", workflow_specification=by_post), yard_space(yard, "Hand", workflow_specification=by_hand)
    states = [held(yard, loan(yard, s))["meta"]["workflow"] for s in (post, hand)]
    assert states == [POST, HAND]
    liam = M(yard, "liam")
    lists = [yard.lists_in(yard.record_type("EquipmentLoan"), specifications.followed(yard, specifications.PERMISSIONS, held(yard, s)))
             for s in (post, hand)]
    assert lists[0] == lists[1] and yard.may(liam, "view", loan(yard, post)) == yard.may(liam, "view", loan(yard, hand))


def test_a_new_space_is_given_the_only_one_and_none_where_there_is_none(yard):
    bare = yard_space(yard, "Bare")
    assert names(yard, bare, WORKFLOWS) is None and names(yard, bare, SCREENS) is None and follows_in(yard, bare) == HAND
    standard = space(yard, "Standard")
    assert names(yard, standard, WORKFLOWS) == f"{WORKFLOWS}/standard" and names(yard, standard, SCREENS) == f"{SCREENS}/standard"


def test_a_space_is_not_set_up_by_one_that_is_written_for_another(yard):
    refused("Workflow specification: it is not written for the record specification", yard_space, yard, "Wrong",
            workflow_specification=f"{WORKFLOWS}/standard")


def test_the_first_for_a_record_specification_is_written_into_its_spaces_and_a_second_into_none(yard):
    bare, standard = yard_space(yard, "Bare"), space(yard, "Standard")
    first = approve(yard, flows(yard))
    assert names(yard, bare, WORKFLOWS) == first and follows_in(yard, bare) == POST
    assert names(yard, standard, WORKFLOWS) == f"{WORKFLOWS}/standard"
    second = approve(yard, flows(yard, "By hand", workflow=HAND))
    assert names(yard, bare, WORKFLOWS) == first and second != first


def test_the_first_says_what_becomes_of_the_records_that_are_there(yard):
    bare = yard_space(yard, "Bare")
    there = loan(yard, bare)
    first = flows(yard)
    with pytest.raises(Invalid, match="what happens to the records"):
        yard.move_record(M(yard, "liam"), first, approved.REVIEW)
    yard.update_record(M(yard, "liam"), first, {"moves": [{"type": "EquipmentLoan", "from": f"{HAND}/asked", "to": "asked"}]})
    approve(yard, first)
    assert names(yard, bare, WORKFLOWS) == first and held(yard, there)["meta"]["workflow"] == POST


def test_it_is_approved_by_another_than_wrote_it(yard):
    bare = yard_space(yard, "Bare")
    first = flows(yard)
    yard.move_record(M(yard, "liam"), first, approved.REVIEW)
    with pytest.raises((Invalid, Denied)):
        yard.approve_record(M(yard, "liam"), first, approved.IN_FORCE)
    assert names(yard, bare, WORKFLOWS) is None


def test_what_a_space_uses_is_not_changed_by_editing_it(yard):
    bare = yard_space(yard, "Bare")
    second = approve(yard, flows(yard))   # (written into the space: the first for its record specification)
    third = approve(yard, flows(yard, "By hand", workflow=HAND))
    for to in (third, None):
        refused("not changed by editing the space", yard.update_record, M(yard, "rana"), bare,
                {**held(yard, bare), "workflow_specification": {"reference": to} if to else None})
    assert names(yard, bare, WORKFLOWS) == second


def test_a_record_specification_says_no_workflow_and_no_screen(yard):
    for said in ({"workflows": follows(EquipmentLoan=POST)}, {"panel": [{"shows": "views"}]}):
        refused("says only which types a space holds", yard.create_record, M(yard, "liam"), RECORDS, {"name": "Old way", "offers": "every", **said})
