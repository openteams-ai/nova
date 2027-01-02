"""The upgrade after which a space names its permission specification alone (#785, ``nova/specification_pick.py``): nobody may do more, or
less, than before, or nothing is changed. All invented: the yard of ``tests/specs.py``, set up as an organization from before."""
from types import SimpleNamespace

import pytest

import specs
from conftest import M, private
from nova import actions, approved, permission_lines as lines, schema, specification_join, specification_pick, specifications
from nova.hub import Denied, Hub, Invalid, MoveAsks
from nova.web.server import App
from specs import OLD, RECORDS, add_the_field, approve, draft, offers, space
from test_permission_pages import may_now
from test_permission_spec_link import name_records
from test_record_spec_upgrade import add_the_fields as add_the_two
from test_check_together import in_force
from test_seed_export import cookie, exported, restore, target  # noqa: F401 (a fixture)

STD = f"{RECORDS}/standard"
DESK = ["document-controller"]


def permission(hub, rid: str, name: str, records: str, rows: list[dict]) -> str:
    made, = approved.put(hub, [(lines.TYPE, rid, {"name": name, lines.LINK: {"reference": records}, "lines": rows})])
    with hub._definitions_change():   # (as an approval of one ends: its lists are written)
        pass
    hub._request_forgets()
    return made


def a_space(hub, name: str, record: str, by: str = lines.STANDARD) -> str:
    return space(hub, name, record_specification=record, permission_specification=by)


@pytest.fixture
def old(hub, monkeypatch):
    """Several pairs of the two in use, and none upgraded."""
    with monkeypatch.context() as not_yet:
        not_yet.setattr(specification_pick, "join", lambda hub: False)
        specs.lending(hub)
        add_the_field(hub)
        hub.loans = approve(hub, draft(hub, RECORDS, name="Loans", types=offers("EquipmentLoan", "LoanNote")))
        hub.mail = approve(hub, draft(hub, RECORDS, name="Mail room", types=offers("Sketch", "EquipmentLoan", "LoanNote")))
        every = {a: ["everyone"] for a in ("view", "create", "edit", "move")}
        hub.desk = permission(hub, "desk", "Desk", hub.loans, [
            {"types": ["Space", "EquipmentLoan"], **every, "delete": DESK, "fields": {"EquipmentLoan": {"item": {"view": DESK, "change": DESK}}}},
            {"types": ["LoanNote", "Sketch"], **every, "create": DESK}])
        hub.nameless = permission(hub, "nameless", "Nameless", hub.loans, [{"types": ["Space", "EquipmentLoan"], "view": DESK}])
        name_records(hub, hub.nameless, None)
        hub.yard = a_space(hub, "Yard", hub.loans, hub.desk)   # names what its permission specification names
        hub.shed = a_space(hub, "Shed", hub.mail, hub.desk)
        hub.dock = a_space(hub, "Dock", hub.mail, hub.desk)
        hub.pier = a_space(hub, "Pier", hub.loans)   # Standard's lines, its own record specification
        hub.quay = a_space(hub, "Quay", hub.loans, hub.nameless)
        hub.slip = a_space(hub, "Slip", STD, hub.nameless)
        hub.gone = a_space(hub, "Gone", hub.mail)
        hub.plain = a_space(hub, "Plain", STD)
        hub.loan = f"EquipmentLoan/{hub.create_record(M(hub, 'rana'), 'EquipmentLoan', {'item': 'Drill', 'owned_by': {'reference': hub.yard}})['id']}"
        hub.other = f"EquipmentLoan/{hub.create_record(M(hub, 'rana'), 'EquipmentLoan', {'item': 'Saw', 'owned_by': {'reference': hub.shed}})['id']}"
        hub.delete_record(M(hub, "rana"), hub.gone, "Not needed")
        private(hub, hub.dock, ["rana"])
    assert not specifications.picks_one(hub)
    return hub


NAMES = ("yard", "shed", "dock", "pier", "quay", "slip", "gone", "plain")


def held(hub, ref: str) -> dict:
    return hub.records.read(*ref.split("/"))


def by(hub, ref: str) -> str:
    return specifications.followed(hub, lines.TYPE, held(hub, ref))


def answers(hub) -> tuple:
    """What people and pages are answered, asked as they ask it."""
    hub._request_forgets()
    refs = [hub.loan, hub.other, hub.yard, hub.shed, hub.pier, hub.quay]
    offered = {n: specifications.in_order(hub, held(hub, getattr(hub, n)), sorted(hub.kept_in_spaces())) for n in NAMES}
    fields = {(m["id"], r): [f["name"] for f in hub.record_type("EquipmentLoan").fields if f["name"] not in hub.read_record(m, r)]
              for m in [M(hub, "rana"), M(hub, "sam")] for r in (hub.loan, hub.other) if hub.may(m, "view", r)}
    return may_now(hub, refs), offered, fields


def versions(hub) -> int:
    return hub.db.record_versions.count({})


def events(hub, action: str) -> list:
    return hub.db.events.find({"action": action})


def told(hub, title: str) -> list:
    return [i for i in hub.db.items.find({"kind": "notice"}) if title in str(i)]


def test_nobody_may_do_more_or_less_and_one_permission_specification_is_made_for_each_pair(old):
    before, table = answers(old), specification_pick.table(old)
    people = {m for m, *_ in before[0]}
    assert people and {a for _, a, _ in before[0]} >= {"view", "create", "edit", "delete"}
    assert any(k[2:] == ("field", "item") for k in table if len(k) == 4)
    assert specification_pick.join(old) and specifications.picks_one(old)
    assert answers(old) == before
    assert not specification_pick.differences(table, specification_pick.table(old))
    assert set(specifications.fields_of(old.record_type("Space"))) == {specifications.PERMISSIONS}
    assert all(OLD not in held(old, getattr(old, n)) for n in NAMES)
    assert by(old, old.yard) == old.desk and by(old, old.plain) == lines.STANDARD
    assert by(old, old.shed) == by(old, old.dock) != old.desk   # one for the pair, never two
    said = {n: specifications.says(old, by(old, getattr(old, n))) for n in ("shed", "pier", "quay", "slip", "gone")}
    assert {n: s["name"] for n, s in said.items()} == {
        "shed": "Desk for Mail room", "pier": "Standard for Loans", "quay": "Nameless for Loans", "slip": "Nameless for Standard",
        "gone": "Standard for Mail room"}
    assert said["shed"]["lines"] == specifications.says(old, old.desk)["lines"]   # all of them, as they are
    assert lines.linked(said["shed"]) == old.mail and "Desk" in said["shed"]["about"]
    assert "spaces" not in said["quay"]["about"] or "Loans" in said["quay"]["about"]
    comment = old.db.record_versions.find({"type": "Space", "id": old.shed.split("/")[1]}, sort=[("version", -1)])[0]["comment"]
    assert comment == specification_pick.WHY
    assert len(events(old, specification_pick.DONE)) == 1 and not events(old, specification_pick.NOT_DONE)
    assert "that ends" in str(told(old, specification_pick.TITLE))
    n = versions(old)
    assert specification_pick.join(old) and versions(old) == n


def test_one_line_that_is_copied_otherwise_changes_nothing_and_the_policy_owners_are_told(old, monkeypatch):
    before, n, kept = answers(old), versions(old), specification_pick._lines

    def one_group_short(hub, ref, rows):
        copy = kept(hub, ref, rows)
        return [{**copy[0], "view": DESK if ref == lines.STANDARD else []}, *copy[1:]]
    with monkeypatch.context() as wrong:
        wrong.setattr(specification_pick, "_lines", one_group_short)
        assert not specification_pick.join(old)
        assert not specification_pick.join(old)
    assert versions(old) == n and not specifications.picks_one(old) and answers(old) == before
    why, = events(old, specification_pick.NOT_DONE)   # said once, however often it is tried
    assert "would be answered otherwise" in str(why["data"]["differs"]) and old.shed not in str(why["data"])
    assert old.shed not in str(told(old, specification_pick.NOT_TITLE)) and told(old, specification_pick.NOT_TITLE)
    assert not old.db.records.find({"type": lines.TYPE, "data.name": "Desk for Mail room"})
    assert specification_pick.join(old) and answers(old) == before


@pytest.mark.parametrize("further_back", [(), ("two",), ("two", "link")], ids=["before this", "before two", "before one"])
def test_it_is_done_in_one_start_and_the_next_changes_nothing(old, monkeypatch, further_back):
    if "two" in further_back:
        with monkeypatch.context() as not_yet:
            not_yet.setattr(specification_join, "join", lambda hub: False)
            add_the_two(old)
    if "link" in further_back:
        name_records(old, lines.STANDARD, None)
    before = answers(old)
    hub = Hub(None, database=old.db)
    for name in (*NAMES, "loan", "other"):
        setattr(hub, name, getattr(old, name))
    assert specifications.split(hub) and specifications.picks_one(hub) and answers(hub) == before
    n = versions(hub)
    Hub(None, database=old.db)
    assert versions(hub) == n


def test_an_export_from_before_is_upgraded_where_it_is_loaded(old, monkeypatch, tmp_path, target):  # noqa: F811
    before = answers(old)[1]
    path, _ = exported(App(old, dev=True), cookie("rana"), tmp_path)
    hub = restore(path, monkeypatch, tmp_path, target())
    for name in NAMES:
        setattr(hub, name, getattr(old, name))
    assert specifications.picks_one(hub)
    assert {n: specifications.in_order(hub, held(hub, getattr(hub, n)), sorted(hub.kept_in_spaces())) for n in NAMES} == before


def test_a_write_that_still_names_a_record_specification(old):
    assert specification_pick.join(old)
    rana = M(old, "rana")
    old.keep_own_types()

    def made(**says):
        rec = old.create_record(rana, "Space", {"name": "Loft", **{k: {"reference": v} for k, v in says.items()}})
        return f"Space/{rec['id']}"
    sole = approve(old, draft(old, RECORDS, name="Sketching", types=offers("Sketch")))
    with pytest.raises(Invalid, match="none in force is written for"):
        made(record_specification=sole)
    only = permission(old, "only", "Only", sole, [{"types": ["Space", "Sketch"], "view": ["everyone"], "edit": ["everyone"]}])
    at = made(record_specification=sole)
    assert by(old, at) == only and OLD not in held(old, at)
    with pytest.raises(Invalid, match="several in force are written for"):
        made(record_specification=old.loans)
    assert by(old, made(record_specification=old.loans, permission_specification=old.desk)) == old.desk   # a pair that fits
    with pytest.raises(Invalid, match="is written for another"):
        made(record_specification=old.mail, permission_specification=old.desk)
    old.update_record(rana, at, {OLD: {"reference": sole}})   # what it follows already
    with pytest.raises(Invalid, match="This space follows another one"):
        old.update_record(rana, at, {OLD: {"reference": old.loans}})


def test_a_record_specification_counts_its_spaces_through_the_permission_specifications(old):
    assert specification_pick.join(old)
    old._request_forgets()
    mail = specifications.spaces_using(old, old.mail)
    assert mail == sorted([old.shed, old.dock]) and old.gone in specifications.spaces_using(old, old.mail, gone_too=True)
    assert specifications.in_use_words(old, old.mail).startswith("2 permission specifications name it")


def test_a_move_between_spaces_that_shared_one_asks_no_more_than_before_while_the_copy_says_the_same(old):
    every = {a: ["everyone"] for a in ("view", "edit", "move")}
    shared = permission(old, "hatch", "Hatch", old.loans, [{"types": ["Space", "EquipmentLoan"], **every, "create": ["everyone"]},
                                                           {"types": ["LoanNote"], **every, "create": DESK}])
    here, there = a_space(old, "Hatch", old.loans, shared), a_space(old, "Loft", old.mail, shared)
    loan = f"EquipmentLoan/{old.create_record(M(old, 'rana'), 'EquipmentLoan', {'item': 'Rope', 'owned_by': {'reference': here}})['id']}"
    old.create_record(M(old, "rana"), "LoanNote", {"words": "Frayed", "owned_by": {"reference": loan}})
    far = f"EquipmentLoan/{old.create_record(M(old, 'rana'), 'EquipmentLoan', {'item': 'Oar', 'owned_by': {'reference': there}})['id']}"

    note_there = f"LoanNote/{old.create_record(M(old, 'rana'), 'LoanNote', {'words': 'Seen', 'owned_by': {'reference': far}})['id']}"

    def automation_writes_a_note_there() -> None:
        """An own action at work on the loan here, making a note on the one there."""
        old._request_forgets()
        block = SimpleNamespace(asks=None, follows=old.reach(None).follows(loan), limits=set(), given=[], given_limits=set(), beyond=False, said=[],
                                action=SimpleNamespace(reads=["item"]), when_read=lambda own: {},
                                quoted={})
        old.engine._own_scope_kept({"record": loan}, block, {"type": "LoanNote", "data": {"owned_by": {"reference": far}}}, note_there)
    automation_writes_a_note_there()
    noor = M(old, "noor")   # on the Create list for loans and not for what the loan holds

    def move() -> None:
        old._request_forgets()
        old.update_record(noor, loan, {"owned_by": {"reference": there}})
    with pytest.raises(MoveAsks):   # nothing refuses it: it is asked first, as any move that takes something along is
        move()
    assert specification_pick.join(old) and by(old, there) != by(old, here) == shared
    with pytest.raises(MoveAsks):
        move()
    automation_writes_a_note_there()
    with old._definitions_change():
        rows = specifications.says(old, by(old, there))["lines"]
        approved.put_again(old, by(old, there), {"lines": [rows[0], {**rows[1], "edit": DESK}]}, "Fewer may change notes there")
    with pytest.raises(Denied, match="holds something they may not add there"):
        move()
    automation_writes_a_note_there()   # (who may read a note there may still read the loan here: that is all an action is asked)
    with old._definitions_change():
        rows = specifications.says(old, by(old, here))["lines"]
        approved.put_again(old, by(old, here), {"lines": [{**rows[0], **dict.fromkeys(("view", "create", "edit", "move"), DESK)}, rows[1]]}, "Fewer may see loans here")
    with pytest.raises(actions.KeptApart, match="another permission specification"):
        automation_writes_a_note_there()


BERTH = {"id": "Berth", "key": "BRTH", "label": "Berth", "plural": "Berths", "scheme": "spaces", "title": "{name}", "space": True,
         "field": [{"name": "name", "type": "string", "required": True},
                   {"name": OLD, "label": "Record specification", "type": "reference", "target": [RECORDS], "required": True}]}


def test_a_type_of_spaces_with_no_field_for_a_permission_specification_goes_on_naming_its_record_specification(old):
    in_force(old, ("type", BERTH))
    berth = f"Berth/{old.create_record(M(old, 'rana'), 'Berth', {'name': 'North berth', OLD: {'reference': old.loans}})['id']}"
    before = answers(old)
    assert specification_pick.join(old) and specifications.picks_one(old) and answers(old) == before
    assert schema.ref_of(held(old, berth)[OLD]) == old.loans and old.record_type("Berth").field(OLD) is not None
    assert specifications.followed(old, RECORDS, held(old, berth)) == old.loans
    assert specifications.followed(old, specifications.PERMISSIONS, held(old, berth)) == lines.STANDARD
    assert old.record_type("Space").field(OLD) is None and not events(old, specification_pick.NOT_DONE)
