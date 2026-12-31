"""The line on the page of what no space specification in force reaches (#791), and what it offers to change. All invented: the yard of
``tests/specs.py``."""
import re

import pytest

import specs
from conftest import M
from nova import approved, specifications
from specs import RECORDS, STD, WORKFLOWS, approve, change, draft, follows, offers, space_specification, written_for
from test_carried_workflow import POST
from test_module_added_pages import _get
from test_screens import put

SPEC = specifications.SPACE
UNNAMED = "No space specification names it yet."


@pytest.fixture
def yard(hub):
    return specs.lending(hub)


def line(hub, path: str, who: str = "rana") -> list[tuple[str, str]] | None:
    """The links of the page's line, each as ``(address, words)``; None where the page has no such line."""
    found = re.findall(r'<p class="unreached">(.*?)</p>', _get(hub, who, path), re.S)
    if not found:
        return None
    assert len(found) == 1 and found[0].startswith(UNNAMED), found
    return re.findall(r'<a href="([^"]+)"[^>]*>(.*?)</a>', found[0])


def test_one_of_the_four_that_is_named_by_none_offers_the_space_specifications_written_for_the_same(yard):
    post = approve(yard, draft(yard, WORKFLOWS, name="By post", workflows=follows(EquipmentLoan=POST)))
    ((href, words),) = line(yard, f"/records/{post}")   # Standard names the four Standards for good, so there is one to write
    assert words == "Write one for it" and href.startswith(f"/records/{SPEC}/new?record_specification=")
    other = approve(yard, f"{SPEC}/{yard.create_record(M(yard, 'rana'), SPEC, four(yard, 'Counter work'))['id']}", by="rana")
    assert line(yard, f"/records/{post}") == [(f"/records/{other}/move?to={approved.DRAFT}", "Add it to Counter work")]
    assert line(yard, f"/records/{post}", "noor") is None   # who may not change one is told nothing
    change(yard, other, by="rana", workflow_specification={"reference": post})
    assert line(yard, f"/records/{post}") is None   # a draft names it already: nothing is left to do but to approve it
    approve(yard, other, by="rana")
    assert line(yard, f"/records/{post}") is None
    assert line(yard, f"/records/{STD}") is None   # Standard names it


def four(hub, name: str) -> dict:
    """What a second space specification for Standard's record specification says."""
    return {"name": name, "record_specification": {"reference": STD},
            "permission_specification": {"reference": specifications.default(hub, specifications.PERMISSIONS)}}


def test_for_a_record_specification_that_none_is_written_for_one_is_offered_to_write(yard):
    loans = approve(yard, draft(yard, RECORDS, name="Loans", types=offers("EquipmentLoan")))
    ((href, words),) = line(yard, f"/records/{loans}")
    assert words == "Write one for it" and href.startswith(f"/records/{SPEC}/new?record_specification=")
    assert f'value="{loans}" selected' in _get(yard, "rana", href.replace("&amp;", "&"))
    lent = written_for(yard, loans)   # its permission specification: nothing names that either, and there is none to add it to
    ((href, words),) = line(yard, f"/records/{lent}")
    assert words == "Write one for it"
    space_specification(yard, record_specification=loans)
    assert line(yard, f"/records/{loans}") is None and line(yard, f"/records/{lent}") is None


def test_a_workflow_that_no_space_would_give_a_record_offers_the_workflow_specification_that_is_named(yard):
    page = "/workflows/lend-by-post"
    assert line(yard, "/workflows/equipment-loan") is None   # the type's usual one, which Standard's spaces follow
    ((href, words),) = line(yard, page)
    assert (href, words) == (f"/records/{WORKFLOWS}/standard/move?to={approved.DRAFT}", "Add it to Standard, the workflow specification")
    assert line(yard, page, "noor") is None
    post = approve(yard, draft(yard, WORKFLOWS, name="By post", workflows=follows(EquipmentLoan=POST)))
    assert line(yard, page) is not None   # a workflow specification that nothing names gives it to no space
    space_specification(yard, workflow_specification=post)
    assert line(yard, page) is None


def test_a_type_that_no_record_specification_of_theirs_lists_offers_to_list_it(yard):
    page = "/define/types/Sketch"
    assert line(yard, page) is None
    change(yard, STD, offers="listed", types=offers("EquipmentLoan", "LoanNote", "SpacePicture"))
    approve(yard, STD)
    ((href, words),) = line(yard, page)
    assert (href, words) == (f"/records/{STD}/move?to={approved.DRAFT}", "Add it to Standard, the record specification")
    assert line(yard, "/define/types/EquipmentLoan") is None


def test_a_shared_screen_that_nothing_shows_offers_the_screen_specification_that_is_named(yard):
    put(yard, "screen", {"id": "loan-short", "title": "Short", "shows": True, "tab": [{"label": "Loan", "fields": ["item"]}]})
    ((href, words),) = line(yard, "/define/screens/loan-short")
    assert words == "Add it to Standard, the screen specification" and href.startswith("/records/ScreenSpecification/standard")
    short = approve(yard, draft(yard, "ScreenSpecification", name="Short", screens=[{"type": "EquipmentLoan", "action": "view", "screen": "loan-short"}]))
    space_specification(yard, screen_specification=short)
    assert line(yard, "/define/screens/loan-short") is None
