"""The page of a space specification that was in force and is being revised opens, and says what the change does (#791). All invented: the
yard of ``tests/specs.py``."""
import pytest

import specs
from conftest import M
from nova import approved, permission_lines
from nova.web.server import App
from nova.web.specification_changes import AS_BEFORE, SAME
from specs import RECORDS, WORKFLOWS, approve, draft, follows, offers, written_for
from test_carried_workflow import POST
from test_module_added_pages import _get
from test_specification_changes import does, over


def test_its_page_opens_while_it_is_revised(hub):
    specs.lending(hub)
    loans = approve(hub, draft(hub, RECORDS, name="Loans", types=offers("EquipmentLoan", "LoanNote")))
    written_for(hub, loans)
    space = specs.space_specification(hub, record_specification=loans)
    specs.change(hub, space, by="rana", about="For the counter.")
    assert "What this change does" in _get(hub, "rana", f"/records/{space}")


# ------------------------------------------------------------------ what a revision does, by what it names anew
@pytest.fixture
def yard(hub):
    """A space set up by a space specification that names a workflow specification under which loans go by post, revised to name Standard's
    again and a permission specification under which nobody but the document controllers comments on a loan."""
    specs.lending(hub)
    by_post = approve(hub, draft(hub, WORKFLOWS, name="By post", workflows=follows(EquipmentLoan=POST)))
    at = specs.space(hub, "Yard", workflow_specification=by_post)
    return hub, at, hub.records.read(*at.split("/"))["space_specification"]["reference"]


def fewer_comment(hub) -> str:
    lines = [{**r, "comment": ["document-controller"]} if "EquipmentLoan" in r["types"] else r
             for r in permission_lines.copy_of(hub, permission_lines.STANDARD, specs.STD)]
    ref = draft(hub, permission_lines.TYPE, who="rana", name="Fewer comment", record_specification={"reference": specs.STD}, lines=lines)
    return approve(hub, ref, by="rana")


def usual(hub, space: str, **more) -> None:
    specs.change(hub, space, by="rana", workflow_specification={"reference": f"{WORKFLOWS}/standard"}, **more)


def test_who_revises_or_approves_it_reads_what_differs_and_how_many_spaces_name_it(yard):
    hub, _, space = yard
    usual(hub, space, permission_specification={"reference": fewer_comment(hub)})
    said = does(hub, space, "rana")
    assert "It sets up 1 space." in _get(hub, "rana", f"/records/{space}")
    assert "Workflow specification: Standard instead of By post." in said
    assert "Equipment loans: a new one follows Lend equipment instead of Lend by post." in said
    assert "Permission specification: Fewer comment instead of Standard." in said and "no longer may" in said
    assert "Screen specification:" not in said and SAME not in said
    hub.move_record(M(hub, "rana"), space, approved.REVIEW)
    signed = over(hub, space, "amara", approved.IN_FORCE)
    assert "It sets up 1 space." in signed
    assert "a new one follows Lend equipment instead of Lend by post." in signed and "no longer may" in signed
    assert AS_BEFORE not in signed


def test_only_the_name_or_what_it_is_for_changes_nothing_a_space_follows(yard):
    hub, _, space = yard
    specs.change(hub, space, by="rana", about="For the counter.")
    assert SAME in does(hub, space, "rana")


def test_what_differs_between_two_the_reader_may_not_open_is_not_said(yard, monkeypatch):
    hub, _, space = yard
    usual(hub, space)
    real = App._record_closed
    monkeypatch.setattr(App, "_record_closed", lambda self, me, ref: ref.startswith(f"{WORKFLOWS}/") or real(self, me, ref))
    said = does(hub, space, "rana")
    assert "What differs is not said: you may not open both." in said and "Lend by post" not in said


def test_one_who_may_not_review_access_is_told_only_that_it_says_otherwise(yard, monkeypatch):
    hub, _, space = yard
    specs.change(hub, space, by="rana", permission_specification={"reference": fewer_comment(hub)})
    monkeypatch.setattr(App, "_may_review_access", lambda self, me: False)
    said = does(hub, space, "rana")
    assert "It says otherwise who may do what." in said and "no longer may" not in said


def test_one_never_in_force_that_is_approved_with_it_is_said_as_it_is_written(yard):
    hub, _, _ = yard
    plain = approve(hub, draft(hub, WORKFLOWS, who="rana", name="Plain", workflows=[]))
    store = specs.space(hub, "Store", workflow_specification=plain)
    space = hub.records.read(*store.split("/"))["space_specification"]["reference"]
    unborn = draft(hub, WORKFLOWS, who="rana", name="Next", workflows=follows(EquipmentLoan=POST))
    specs.change(hub, space, by="rana", workflow_specification={"reference": unborn})
    assert "a new one follows Lend by post instead of Lend equipment." in does(hub, space, "rana")


def test_who_gains_and_loses_is_said_once_and_each_space_says_the_open_work_that_changes_hands(yard):
    hub, at, space = yard
    hub.create_record(M(hub, "amara"), "EquipmentLoan", {"item": "ladder", "owned_by": {"reference": at}})
    loan = hub.db.records.find_one({"data.resourceType": "EquipmentLoan"})["_id"]
    task = next(i for i in hub.db.items.find({"kind": "task", "status": "open"}) if hub.db.runs.find_one({"_id": i["run_id"]}).get("record") == loan)
    hub.engine.claim(M(hub, "amara"), task["_id"])
    lines = [{**r, **{act: ["workshop-front-desk"] for act in ("view", "move")}} if "EquipmentLoan" in r["types"] else r
             for r in permission_lines.copy_of(hub, permission_lines.STANDARD, specs.STD)]
    narrow = draft(hub, permission_lines.TYPE, who="rana", name="Front desk", record_specification={"reference": specs.STD}, lines=lines)
    specs.change(hub, space, by="rana", permission_specification={"reference": approve(hub, narrow, by="rana")})
    hub.move_record(M(hub, "rana"), space, approved.REVIEW)
    page = _get(hub, "amara", f"/records/{space}")
    said = page[page.index("In the spaces that use it"):]
    said = said[:said.index("</ul>")]
    assert page.count("View equipment loans:") == 1 and "keep the workflow they have" not in page
    assert f"/records/{at}" in said and "open work" in said and "may" not in said.replace("once it", "")
