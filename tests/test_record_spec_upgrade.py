"""The upgrade that puts what workflow and screen specifications said into record specifications (#785, ``nova/specification_join.py``):
every space answers as it did, or nothing is changed. All invented: the yard of ``tests/specs.py``, set up as an organization from before."""
import pytest

import specs
from conftest import M
from nova import approved, remarks, schema, space_panel, specification_join, specifications
from nova.hub import Denied, Invalid
from nova.web.server import App
from specs import POSTED, RECORDS, approve, as_then, draft, follows, offers, space
from test_check_together import in_force
from test_screens import put
from test_seed_export import cookie, exported, restore, target  # noqa: F401 (a fixture)
from test_space_panel import BOARD, SHORT

WORKFLOWS, SCREENS = "WorkflowSpecification", "ScreenSpecification"
POST = "lend-by-post"
STD = f"{RECORDS}/standard"
SHOWN = [{"type": "EquipmentLoan", "action": "view", "screen": "loan-short"}]
PANEL = [{"shows": "views"}, {"shows": "kinds"}]


def add_the_fields(hub):
    """The type of spaces as it was before the record specification said workflows and screens: it names one of each."""
    doc = remarks.raw(hub._active_row("type", "Space")["source"])
    as_then(doc)
    doc["field"] += [{"name": name, "label": label, "type": "reference", "target": [kind], "required": True}
                     for name, label, kind in (("record_specification", "Record specification", RECORDS),
                                               ("workflow_specification", "Workflow specification", WORKFLOWS),
                                               ("screen_specification", "Screen specification", SCREENS))
                     if not any(f["name"] == name for f in doc["field"])]
    in_force(hub, ("type", doc))


def one(hub, kind: str, name: str, **says) -> str:
    return approve(hub, draft(hub, kind, name=name, **says))


def made(hub, name: str, record=None, flows=None, screens=None) -> str:
    by = {"record_specification": record, "workflow_specification": flows, "screen_specification": screens}
    return space(hub, name, **{k: v for k, v in by.items() if v})


@pytest.fixture
def old(hub, monkeypatch):
    """An organization with several combinations of the three, not upgraded."""
    with monkeypatch.context() as not_yet:
        not_yet.setattr(specification_join, "join", lambda hub: False)
        specs.lending(hub)
        put(hub, "screen", SHORT)
        add_the_fields(hub)
        hub.post = one(hub, WORKFLOWS, "By post", workflows=follows(EquipmentLoan=POST))
        hub.short = one(hub, SCREENS, "Counter", screens=SHOWN, panel=PANEL)
        hub.loans = one(hub, RECORDS, "Loans", offers="listed", types=offers("EquipmentLoan", "LoanNote"))
        hub.mail = one(hub, RECORDS, "Mail room", offers="listed", types=offers("Sketch", "EquipmentLoan", "LoanNote"))
        hub.yard = made(hub, "Yard")
        hub.shed = made(hub, "Shed", flows=hub.post)
        hub.pier = made(hub, "Pier", flows=hub.post, screens=hub.short)
        hub.dock = made(hub, "Dock", record=hub.loans)
        hub.slip = made(hub, "Slip", record=hub.loans, screens=hub.short)
        hub.post_room = made(hub, "Post room", record=hub.mail, flows=hub.post)
    assert not specifications.joined(hub)
    return hub


def spaces(hub) -> dict:
    return {name: getattr(hub, name) for name in ("yard", "shed", "pier", "dock", "slip", "post_room")}


def answers(hub) -> dict:
    """What each space answers, as pages and writers ask it."""
    out = {}
    for name, ref in spaces(hub).items():
        rec = hub.records.read(*ref.split("/"))
        rt = hub.record_type("EquipmentLoan")
        hub._request_forgets()
        out[name] = (specifications.in_order(hub, rec, sorted(hub.kept_in_spaces())),
                     bool(specifications.refusal(hub, hub.record_type("Sketch"), rec)),
                     specifications.workflow_of(hub, rt, rec),
                     [specifications.screen_of(hub, rt, n, rec) for n in ("create", "view", "edit")],
                     space_panel.structure(hub, rec))
    return out


def named(hub, ref: str) -> str:
    return schema.ref_of(hub.records.read(*ref.split("/"))["record_specification"])


def said(hub, ref: str) -> dict:
    return specifications.says(hub, ref)


def events(hub, action: str) -> list:
    return hub.db.events.find({"action": action})


def versions(hub) -> int:
    return hub.db.record_versions.count({})


def test_every_space_answers_as_it_did_and_names_one_record_specification_for_what_it_used(old):
    before, table = answers(old), specification_join.table(old)
    assert before["shed"][2] == POST and before["yard"][2] != POST and before["pier"][3][1] == "loan-short"
    assert specification_join.join(old) and specifications.joined(old)
    assert answers(old) == before
    assert not specification_join.differences(table, specification_join.table(old))
    assert not events(old, specification_join.NOT_DONE) and len(events(old, specification_join.DONE)) == 1
    # Nova's three first ones are the one Standard; a record specification used with one combination keeps its key
    assert named(old, old.yard) == STD and named(old, old.post_room) == old.mail
    assert said(old, old.mail)["name"] == "Mail room" and said(old, old.mail)["workflows"] == follows(EquipmentLoan=POST)
    others = {name: said(old, named(old, getattr(old, name)))["name"] for name in ("shed", "pier", "dock", "slip")}
    assert others == {"shed": "Standard, By post", "pier": "Standard, By post, Counter", "dock": "Loans", "slip": "Loans, Counter"}
    assert named(old, old.dock) == old.loans != named(old, old.slip)
    assert said(old, named(old, old.slip))["types"] == offers("EquipmentLoan", "LoanNote")
    for ref in spaces(old).values():
        assert not {"workflow_specification", "screen_specification"} & set(old.records.read(*ref.split("/")))
    assert set(specifications.fields_of(old.record_type("Space"))) == {RECORDS, specifications.PERMISSIONS}   # the two picks went with the old fields


def test_the_old_records_stay_retired_and_nothing_offers_or_makes_their_kinds(old):
    assert specification_join.join(old)
    liam = M(old, "liam")
    for ref in (old.post, old.short, f"{WORKFLOWS}/standard", f"{SCREENS}/standard"):
        rec = old.read_record(liam, ref)
        assert rec["status"] == approved.RETIRED and not approved.in_force(old, ref) and old.history_rows(liam, ref)
        assert old.records.read(*ref.split("/")) is not None
    assert old.records.read(*old.post.split("/"))["workflows"] == follows(EquipmentLoan=POST)
    for kind in (WORKFLOWS, SCREENS):
        assert not old.may_create(liam, kind) and kind not in old._panel_setup_kinds(liam) and kind not in [rt.id for rt, _ in old.setup_counts(liam)]
        with pytest.raises(Denied, match="a record specification says this here"):
            old.create_record(liam, kind, {"name": "Another"})
    with pytest.raises((Denied, Invalid)):
        old.update_record(liam, old.post, {"name": "By post again"})


def test_it_is_done_when_the_hub_opens_and_once(old):
    before = answers(old)
    old.keep_own_types()   # what a start does
    assert specifications.joined(old) and answers(old) == before
    n = versions(old)
    old.keep_own_types()
    assert versions(old) == n and len(events(old, specification_join.DONE)) == 1


def test_an_upgrade_that_would_answer_otherwise_changes_nothing(old, monkeypatch):
    before, n, kept = answers(old), versions(old), specification_join._content
    with monkeypatch.context() as wrong:
        wrong.setattr(specification_join, "_content", lambda *a: {k: v for k, v in kept(*a).items() if k != "workflows"})
        assert not specification_join.join(old)
        assert not specification_join.join(old)
    assert versions(old) == n and not specifications.joined(old) and answers(old) == before
    assert old.records.read(*old.post.split("/"))["status"] == approved.IN_FORCE
    why, = events(old, specification_join.NOT_DONE)   # said once, however often it is tried
    assert f"{old.shed.partition('/')[0]} EquipmentLoan workflow would be answered otherwise (3)" in why["data"]["differs"]
    assert old.shed not in str(why["data"])   # others read the history than may open the space
    assert specification_join.without_refs(["Space/a1 is limited", "Space/b-2 is limited", "it failed"]) == ["Space is limited (2)", "it failed"]
    assert not old.db.records.find({"type": RECORDS, "data.name": "Standard, By post"})
    assert old.may_create(M(old, "liam"), WORKFLOWS)   # the two kinds are worked with as before
    with pytest.raises(Invalid) as no:
        draft(old, RECORDS, name="Early", workflows=follows(EquipmentLoan=POST))
    assert "workflow specification" in "; ".join(no.value.problems)
    assert specification_join.join(old) and answers(old) == before


def test_a_draft_goes_to_the_one_record_specification_that_took_its_own_in(old):
    alone = one(old, WORKFLOWS, "Sketching", workflows=[])
    hub = old
    hub.update_record(M(hub, "rana"), hub.post_room, {"workflow_specification": {"reference": alone}})
    specs.change(hub, alone, workflows=follows(EquipmentLoan=POST))   # written and not approved
    specs.change(hub, hub.post, name="By post, later")   # used by several: it has nowhere to go
    before = answers(hub)
    assert specification_join.join(hub) and answers(hub) == before
    rec = hub.records.read(*hub.mail.split("/"))
    assert rec["status"] == approved.DRAFT and rec["workflows"] == follows(EquipmentLoan=POST)
    assert not said(hub, hub.mail).get("workflows")
    hub.move_record(M(hub, "liam"), hub.mail, approved.REVIEW)
    assert "liam" in hub.revision_authors(hub.mail)   # whoever wrote it does not approve it
    with pytest.raises((Denied, Invalid)):
        hub.approve_record(M(hub, "liam"), hub.mail, approved.IN_FORCE)
    hub.approve_record(M(hub, "amara"), hub.mail, approved.IN_FORCE)
    assert said(hub, hub.mail)["workflows"] == follows(EquipmentLoan=POST)
    note = hub.db.record_versions.find({"type": WORKFLOWS, "id": hub.post.split("/")[1]}, sort=[("version", -1)])[0]
    assert "was not taken over" in note["comment"]
    taken = hub.db.record_versions.find({"type": WORKFLOWS, "id": alone.split("/")[1]}, sort=[("version", -1)])[0]
    assert "was not taken over" not in taken["comment"]


def test_lines_only_standard_may_have_are_taken_out_of_another_that_was_given_them(old):
    assert specification_join.join(old)
    may = specifications.screened(old)
    standard, own = said(old, STD)["screens"], said(old, old.mail).get("screens") or []
    line = next(r for r in standard if not may(r["type"]))   # as the upgrade once gave it
    approved.put_again(old, old.mail, {"screens": [*own, line]}, "as the upgrade once wrote it")
    liam = M(old, "liam")
    old.move_record(liam, old.mail, approved.DRAFT)   # a change of it is begun, and cannot be sent on
    with pytest.raises(Invalid) as no:
        old.update_record(liam, old.mail, {"name": "Mail room, both doors"})
        old.move_record(liam, old.mail, approved.REVIEW)
    assert "is not a type of record a space may hold" in "; ".join(no.value.problems)
    old.keep_own_types()   # what a start does
    waiting = old.records.read(*old.mail.split("/"))
    assert waiting["status"] == approved.DRAFT and waiting.get("screens", []) == own
    assert said(old, old.mail).get("screens", []) == own and said(old, STD)["screens"] == standard
    event = old.db.events.find({"action": "record.updated", "subject": old.mail}, sort="seq")[-1]
    assert "screens" in event["data"]["changed"] and event["actor"] == "hub"
    n = versions(old)
    old.keep_own_types()
    assert versions(old) == n
    old.update_record(liam, old.mail, {"name": "Mail room, both doors"})
    old.move_record(liam, old.mail, approved.REVIEW)
    assert old.records.read(*old.mail.split("/"))["status"] == approved.REVIEW


def test_the_line_of_every_record_is_taken_in_once_and_left_there(old):
    line = {"type": "Record", "action": "beside", "screen": "dms-beside"}
    for ref in (f"{SCREENS}/standard", old.short):
        approved.put_again(old, ref, {"screens": [*(said(old, ref).get("screens") or []), line]}, "as a module brought it")
    assert specification_join.join(old)
    old.keep_own_types()
    for name in ("yard", "pier"):
        ref = specifications.followed(old, specifications.RECORDS, old.records.read(*getattr(old, name).split("/")))
        assert said(old, ref)["screens"].count(line) == 1
    n = versions(old)
    old.keep_own_types()
    assert versions(old) == n


def test_a_change_of_a_record_specification_that_waits_still_waits(old):
    specs.change(old, old.mail, name="Mail room, both doors")
    assert specification_join.join(old)
    rec = old.records.read(*old.mail.split("/"))
    assert (rec["status"], rec["name"]) == (approved.DRAFT, "Mail room, both doors")
    assert said(old, old.mail)["name"] == "Mail room" and rec["workflows"] == follows(EquipmentLoan=POST)
    assert "liam" in old.revision_authors(old.mail)


def test_an_export_from_before_is_upgraded_where_it_is_loaded(old, monkeypatch, tmp_path, target):
    before = answers(old)
    path, _ = exported(App(old, dev=True), cookie("rana"), tmp_path)
    hub = restore(path, monkeypatch, tmp_path, target())
    for name, ref in spaces(old).items():
        setattr(hub, name, ref)
    # opened once, it has been through all the upgrades: what the two said is said by specifications written for a record specification
    assert specifications.split(hub) and answers(hub) == before
    assert len(events(hub, specification_join.DONE)) == 1 and not events(hub, specification_join.NOT_DONE)
    assert len(events(hub, "organization.specifications_split")) == 1 and not events(hub, "organization.specifications_not_split")
    assert hub.records.read(*old.post.split("/"))["status"] == approved.RETIRED


def test_standard_from_before_the_left_panel_was_said_says_it_first_and_the_one_record_specification_has_it(old, monkeypatch):
    ref = f"{SCREENS}/standard"
    rec = old.records.read(*ref.split("/"))
    # (it had no lines either: Nova puts the shipped screens' lines into it only since after it said the panel)
    old.records.update(*ref.split("/"), {k: v for k, v in rec.items() if k not in ("panel", "screens")})
    approved.put_again(old, ref, {}, "as it was")
    assert not space_panel.rows_of(said(old, ref))
    old.keep_own_types()
    assert old.records.read(*ref.split("/"))["panel"] == list(space_panel.STANDARD) == said(old, STD)["panel"]
