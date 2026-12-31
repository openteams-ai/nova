"""The upgrade that writes what record specifications say of workflows, screens and the left panel into a workflow and a screen
specification written for each (#785, ``nova/specification_split.py``): every space answers as it did, or nothing is changed. All invented:
the yard of ``tests/specs.py``, set up as an organization from before."""
import pytest

import specs
from conftest import M
from nova import approved, specification_join, specification_pick, specification_split, specifications, written_for
from nova.hub import Denied, Invalid
from specs import POSTED, RECORDS, SCREENS, STD, WORKFLOWS, follows, space
from test_record_spec_upgrade import POST, answers, events, old, spaces, versions   # noqa: F401 (``old``: a fixture)

FIELD = {WORKFLOWS: "workflow_specification", SCREENS: "screen_specification"}
OWN = {"workflows", "moves", "screens", "panel"}


@pytest.fixture
def before(old):   # noqa: F811
    """One whose record specifications say workflows and screens: as the last group left an organization."""
    assert specification_join.join(old) and specification_pick.join(old)
    assert specifications.joined(old)
    return old


def data(hub, ref: str) -> dict:
    return hub.records.read(*ref.split("/"))


def said(hub, ref: str) -> dict:
    hub._request_forgets()
    return specifications.says(hub, ref) or {}


def followed(hub, kind: str, name: str) -> str:
    hub._request_forgets()
    return specifications.followed(hub, kind, data(hub, spaces(hub)[name]))


def test_every_space_answers_as_before_by_specifications_written_for_its_record_specification(before):
    hub = before
    was, table = answers(hub), specification_pick.table(hub)
    records = {name: followed(hub, RECORDS, name) for name in spaces(hub)}
    rows = {ref: said(hub, ref) for ref in set(records.values())}
    assert specification_split.split_out(hub) and specifications.split(hub)
    assert answers(hub) == was and not specification_join.differences(table, specification_pick.table(hub))
    for name, record in records.items():
        assert followed(hub, RECORDS, name) == record
        assert not OWN & set(said(hub, record))
        wrote = record == STD or any(rows[record].get(f) for f in OWN)
        for kind in (WORKFLOWS, SCREENS):
            if not wrote:
                assert followed(hub, kind, name) == ""
                continue
            mine = said(hub, followed(hub, kind, name))
            assert written_for.linked(mine) == record and mine["name"] == ("Standard" if record == STD else rows[record]["name"])
            assert {f: mine.get(f) or None for f in specification_join.FIELDS[kind]} == {f: rows[record].get(f) or None for f in specification_join.FIELDS[kind]}
    assert not OWN & {f["name"] for f in hub.record_type(RECORDS).fields}
    assert not events(hub, specification_split.NOT_DONE) and len(events(hub, specification_split.DONE)) == 1


def test_standard_gets_standard_of_each_and_one_that_says_none_gets_none(before):
    hub = before
    bare = specs.approve(hub, specs.draft(hub, RECORDS, name="Bare", types=specs.offers("EquipmentLoan")))
    shed = space(hub, "Bare shed", record_specification=bare)
    assert specification_split.split_out(hub)
    for kind in (WORKFLOWS, SCREENS):
        assert approved.in_force(hub, f"{kind}/standard") and written_for.linked(said(hub, f"{kind}/standard")) == STD
        assert not written_for.written_against(hub, kind, bare) and not data(hub, shed).get(FIELD[kind])


def test_it_is_done_once(before):
    assert specification_split.split_out(before)
    n = versions(before)
    assert specification_split.split_out(before)
    before.keep_own_types()
    assert versions(before) == n and len(events(before, specification_split.DONE)) == 1


def test_one_difference_changes_nothing(before, monkeypatch):
    hub = before
    was, n, kept = answers(hub), versions(hub), specification_split._content
    with monkeypatch.context() as wrong:
        wrong.setattr(specification_split, "_content", lambda kind, d: {k: v for k, v in kept(kind, d).items() if k != "workflows"})
        assert not specification_split.split_out(hub) and not specification_split.split_out(hub)
    assert versions(hub) == n and specifications.joined(hub) and answers(hub) == was
    assert OWN - {"moves"} <= {f["name"] for f in hub.record_type(RECORDS).fields} | {"moves"}
    assert not hub.records.read(WORKFLOWS, hub.mail.split("/")[1])
    why, = events(hub, specification_split.NOT_DONE)
    assert "workflow would be answered otherwise" in str(why["data"]["differs"]) and hub.shed not in str(why["data"])
    assert specification_split.split_out(hub) and answers(hub) == was


def test_a_change_that_waits_is_split_the_same_way_and_its_writer_stays(before):
    hub = before
    specs.change(hub, hub.mail, workflows=[], name="Mail room, both doors")
    was = answers(hub)
    assert specification_split.split_out(hub) and answers(hub) == was
    mine = f"{WORKFLOWS}/{hub.mail.split('/')[1]}"
    assert said(hub, mine)["workflows"] == follows(EquipmentLoan=POST)
    waits = data(hub, mine)
    assert waits["status"] == approved.DRAFT and not waits.get("workflows") and written_for.linked(waits) == hub.mail
    assert "liam" in hub.revision_authors(mine)
    hub.move_record(M(hub, "liam"), mine, approved.REVIEW)
    with pytest.raises((Denied, Invalid)):
        hub.approve_record(M(hub, "liam"), mine, approved.IN_FORCE)
    record = data(hub, hub.mail)
    assert record["status"] == approved.DRAFT and record["name"] == "Mail room, both doors" and not OWN & set(record)


def test_a_record_specification_that_was_never_approved_leaves_drafts(before):
    hub = before
    new = specs.draft(hub, RECORDS, name="Coming", types=specs.offers("EquipmentLoan"), workflows=follows(EquipmentLoan=POST))
    assert specification_split.split_out(hub)
    mine = f"{WORKFLOWS}/{new.split('/')[1]}"
    assert data(hub, mine)["status"] == approved.DRAFT and data(hub, mine)["workflows"] == follows(EquipmentLoan=POST)
    assert not approved.in_force(hub, mine) and "liam" in hub.revision_authors(mine)
    assert not OWN & set(data(hub, new))
