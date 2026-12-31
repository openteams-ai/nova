"""A permission specification names the record specification it is written for (#785, ``nova/permission_lines.py``). The link says which
types need a line: nobody does more, or less, by it. Its page and the approver's say what follows from it, and one from before is given it."""
import re

import pytest

import specs
from conftest import M, say_access
from nova import approved, permission_lines as lines, specification_pick, specifications
from nova.hub import Hub, Invalid
from specs import RECORDS, add_the_field, approve, change, draft, offers, space
from test_by_space import specification
from test_module_added_pages import _get
from test_permission_pages import post, section
from test_seed_export import cookie, exported, restore, target  # noqa: F401 - target is a fixture
from test_standard_written import ACTS, table
from nova.web.server import App

LINK, STANDARD_RECORDS = lines.LINK, lines.STANDARD_RECORDS
ALL = {a: ["everyone"] for a in ("view", "create", "edit", "move", "delete")}
NOBODY_SAID = "No line yet: nobody may open these."
NOT_USED = "Not used: the record specification doesn't list this type"


@pytest.fixture
def yard(hub):
    return specs.lending(hub)


def records(yard, name: str = "Loans", *types: str) -> str:
    return approve(yard, draft(yard, RECORDS, name=name, types=offers(*(types or ("EquipmentLoan",)))))


def says(hub, ref: str) -> dict:
    return specifications.says(hub, ref)


def name_records(hub, ref: str, to: str | None) -> None:
    """``ref`` in force names ``to`` from now on, or nothing (as one from before), without the pages."""
    tid, _, rid = ref.partition("/")
    with hub.db:
        data = {k: v for k, v in hub.records.read(tid, rid).items() if k != LINK}
        rec = hub.records.update(tid, rid, {**data, **({LINK: {"reference": to}} if to else {})})
        hub._write_version(hub.record_type(tid), rec, approved.HUB, None, comment="said")
        hub.track.append(approved.HUB, "record.updated", ref, data={"changed": [LINK], approved.PUT: hub._record_digest(rec)})
    hub._request_forgets()


def loan(hub, at: str):
    return hub.create_record(M(hub, "rana"), "EquipmentLoan", {"item": "Drill", "owned_by": {"reference": at}})


def named(hub, ref: str) -> str | None:
    return lines.linked(says(hub, ref))


def written(yard, name: str = "Shed work", rs: str | None = STANDARD_RECORDS, rows: list | None = None, who: str = "rana") -> str:
    """A draft that ``who`` writes."""
    said = {"name": name, "lines": [*(rows if rows is not None else [{"types": ["EquipmentLoan"], "comment": "view", **ALL}]),
                                    {"types": ["Space"], "view": ["everyone"]}]}
    return f"{lines.TYPE}/{yard.create_record(M(yard, who), lines.TYPE, {**said, **({LINK: {'reference': rs}} if rs else {})})['id']}"


def refused(do) -> str:
    with pytest.raises(Invalid) as e:
        do()
    return "; ".join(getattr(e.value, "problems", None) or [str(e.value)])


def text_of(page: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))


# ------------------------------------------------------------------------------------------------ naming one
def test_standard_names_the_standard_record_specification(yard):
    assert named(yard, lines.STANDARD) == STANDARD_RECORDS
    version = yard.record_version(lines.STANDARD)
    Hub(None, database=yard.db)
    assert yard.record_version(lines.STANDARD) == version


def test_one_that_is_made_or_changed_names_one_in_force(yard):
    loans = records(yard)
    waiting = draft(yard, RECORDS, name="Later", types=offers("EquipmentLoan"))
    assert "say which record specification" in refused(lambda: written(yard, rs=None))
    early = written(yard, rs=waiting)   # two drafts are written side by side; one is not sent alone (#791)
    assert "not in force" in refused(lambda: yard.move_record(M(yard, "rana"), early, approved.REVIEW))
    spec = written(yard, rs=loans)
    assert "say which record specification" in refused(lambda: yard.update_record(M(yard, "rana"), spec, {LINK: None}))
    yard.move_record(M(yard, "rana"), lines.STANDARD, approved.DRAFT)
    assert "every type" in refused(lambda: yard.update_record(M(yard, "rana"), lines.STANDARD, {LINK: {"reference": loans}}))


def test_a_new_line_is_for_a_type_the_record_specification_lists_and_one_that_is_there_stays(yard):
    loans = records(yard)
    with_sketch = [{"types": ["EquipmentLoan"], **ALL}, {"types": ["Sketch"], **ALL}]
    assert "Sketch: the record specification doesn't list this type" in refused(lambda: written(yard, rs=loans, rows=with_sketch))
    spec = written(yard, rows=with_sketch)   # written for every type, then for loans alone: its line stays
    yard.update_record(M(yard, "rana"), spec, {LINK: {"reference": loans}})
    yard.update_record(M(yard, "rana"), spec, {"name": "Loans only", "lines": [with_sketch[0], {"types": ["Sketch"], "view": ["everyone"]}]})


def test_a_record_specification_that_one_in_force_names_is_not_retired(yard):
    loans = records(yard)
    spec = approve(yard, written(yard, rs=loans), by="rana")
    retire = lambda: yard.move_record(M(yard, "rana"), loans, approved.RETIRED, comment="done")   # noqa: E731
    assert "1 permission specification names it: give it another one first" in refused(retire)
    name_records(yard, spec, STANDARD_RECORDS)
    retire()


# ------------------------------------------------------------------------------------------------ access
def whole(h, spaces: list[str]) -> dict:
    """What a link could move: the lists that hold for each type in each space and in none, who is on every list, which specification a
    space follows, and what each member may do to the records there and make there."""
    with h.definitions_read_once():   # read as a request reads: each row once, not once for every question (the same answers)
        types = [t for t in h.record_types() if t != lines.TYPE]
        out = {"on the lists": frozenset(h.authz.read())}
        out.update({("no space", t): h.lists_for(t) for t in types})
        for ref in spaces:
            at = h.records.read(*ref.split("/"))
            out[ref] = at.get("space_specification"), specifications.followed(h, lines.TYPE, at)
            for t in types:
                under = {"resourceType": t, "owned_by": {"reference": ref}}
                out[ref, t] = h.lists_for(t, under)
                if h.record_type(t).owner:
                    out.update({(ref, m["id"], t): bool(h.may(m, "create", t, at=under)) for m in h.members()})
        there = [*spaces, *(f"{t}/{r['id']}" for t in ("EquipmentLoan", "Sketch") for r in h.records.search(t, limit=None))]
        out.update({(m["id"], a, x): bool(h.may(m, a, x)) for m in h.members() for a in ACTS for x in there})
    return out


def everything(h) -> dict:
    """:func:`test_standard_written.table`: what else of the organization says who may do what, by type, group and data class."""
    with h.definitions_read_once():
        return table(h)


def test_nobody_does_more_or_less_when_the_link_is_set_changed_or_cleared(yard):
    loans, sketches = records(yard), records(yard, "Sketches", "Sketch")
    spec = approve(yard, written(yard, rows=[{"types": ["EquipmentLoan"], "comment": "view", **ALL},
                                            {"types": ["Sketch"], **{a: ["workshop-manager"] for a in ALL}}]), by="rana")
    shed, home = space(yard, "Shed", permission_specification=spec), space(yard)
    for at in (shed, home):
        yard.create_record({"id": "hub", "kind": "automation", "name": "Nova"}, "EquipmentLoan", {"item": "Drill", "owned_by": {"reference": at}})
        yard.create_record({"id": "hub", "kind": "automation", "name": "Nova"}, "Sketch", {"words": "The gate", "owned_by": {"reference": at}})
    name_records(yard, spec, None)
    name_records(yard, lines.STANDARD, None)
    was, all_of_it = whole(yard, [shed, home]), everything(yard)   # the second once before and once after: neither link says any of it
    assert any(v is True for v in was.values()) and any(v is False for v in was.values())
    for to in (STANDARD_RECORDS, loans, sketches, None):
        name_records(yard, spec, to)
        assert whole(yard, [shed, home]) == was, to
    name_records(yard, lines.STANDARD, STANDARD_RECORDS)
    assert whole(yard, [shed, home]) == was
    yard.move_record(M(yard, "rana"), spec, approved.DRAFT)   # and by an approval, as anybody changes it
    # its space specification names Standard's record specification beside it, so it cannot be linked to another one (#791)
    assert "names it beside another one" in refused(lambda: yard.update_record(M(yard, "rana"), spec, {LINK: {"reference": loans}}))
    assert whole(yard, [shed, home]) == was
    yard.update_record(M(yard, "rana"), spec, {LINK: {"reference": STANDARD_RECORDS}})   # linked to the one named beside it
    assert whole(yard, [shed, home]) == was
    approve(yard, spec, by="rana")
    assert whole(yard, [shed, home]) == was
    assert everything(yard) == all_of_it


# ------------------------------------------------------------------------------------------------ its page
def test_the_page_lists_the_types_in_order_each_with_its_line(yard):
    both = records(yard, "Both", "Sketch", "EquipmentLoan")
    loans = records(yard)
    spec = written(yard, rs=both, rows=[{"types": ["EquipmentLoan"], **ALL}])
    page = _get(yard, "rana", f"/records/{spec}")
    said = section(page, "who-may")
    assert said.index("Sketch") < said.index("Equipment loan") and NOBODY_SAID in said and NOT_USED not in said
    assert re.search(r"Written for the record specification \S+ Both ", said)
    add = re.search(r'href="(/settings/permissions/[^"]+/line\?types=Sketch)"', page).group(1)
    form = _get(yard, "rana", add)
    assert 'value="Sketch" checked' in form and form.index('value="Sketch"') < form.index('value="EquipmentLoan"')
    yard.update_record(M(yard, "rana"), spec, {LINK: {"reference": loans}, "lines": [{"types": ["EquipmentLoan"], **ALL}]})
    name_records(yard, loans, None)


def test_a_line_for_a_type_that_is_no_longer_listed_is_marked_and_left_in_the_dialog(yard):
    loans = records(yard)
    spec = written(yard, rows=[{"types": ["EquipmentLoan"], **ALL}, {"types": ["Sketch"], **ALL}])
    yard.update_record(M(yard, "rana"), spec, {LINK: {"reference": loans}})
    page = _get(yard, "rana", f"/records/{spec}")
    said = section(page, "who-may")
    assert f"Sketch {NOT_USED}" in text_of(said) or NOT_USED in said
    assert said.index("Equipment loan") < said.index("Sketch")
    assert not re.search(r"(Equipment loan|Sketch) Add a line", said)   # (a part of a loan may have none, and says so)
    n = next(i for i, x in enumerate(yard.records.read(*spec.split("/"))["lines"]) if x["types"] == ["Sketch"])
    at = f"/settings/permissions/{spec.partition('/')[2]}/line"
    assert "not used:" in _get(yard, "rana", f"{at}?n={n}")
    assert 'value="Sketch"' not in _get(yard, "rana", at)


def test_the_page_names_no_record_specification_its_reader_may_not_open(yard):
    loans = records(yard)
    spec = written(yard, rs=loans)
    say_access(yard, specifications.SCHEME, {k: ["workshop-manager"] for k in ("view", "create", "edit", "delete", "move")})
    reader = next(m["id"] for m in yard.members() if yard.may(m, "view", spec) and not yard.may(m, "view", loans))
    said = section(_get(yard, reader, f"/records/{spec}"), "who-may")
    assert "Record specification you may not open" in said and "Loans" not in said and NOT_USED not in said
    assert "Copy the lines" not in said   # (what it would fill in says what that one lists)


def test_one_that_names_none_says_so_and_goes_on_working(yard):
    spec = specification(yard, "Shed work", EquipmentLoan=ALL)
    name_records(yard, spec, None)
    shed = space(yard, "Shed", permission_specification=spec)
    assert "Names no record specification yet" in section(_get(yard, "rana", f"/records/{spec}"), "who-may")
    assert loan(yard, shed)


# ------------------------------------------------------------------------------------------------ copying lines
def test_the_form_for_a_new_one_copies_the_lines_for_the_types_both_have(yard):
    loans = records(yard)
    both = specification(yard, "Both", EquipmentLoan=ALL, Sketch=ALL)
    form = _get(yard, "rana", f"/records/{lines.TYPE}/new")
    assert "Record specification" in form and "Copy the lines of" in form and f'value="{loans}"' in form
    code, to, said = post(yard, "rana", "/settings/permissions", name="Mine", like=both, record_specification=loans)
    assert code == 303, said[:300]
    made = yard.records.read(*to.removeprefix("/records/").split("/"))
    types = {t for x in made["lines"] for t in x["types"]}
    assert "EquipmentLoan" in types and "Sketch" not in types and lines.linked(made) == loans


def test_copying_into_a_draft_keeps_its_own_lines_for_the_other_types(yard):
    both = specification(yard, "Both", EquipmentLoan=ALL, Sketch={"view": ["workshop-manager"]})
    spec = written(yard, rows=[{"types": ["EquipmentLoan"], "view": ["everyone"]}, {"types": ["LoanNote"], "view": ["everyone"]}])
    at = f"/settings/permissions/{spec.partition('/')[2]}/copy"
    assert "Copy the lines of another" in _get(yard, "rana", f"/records/{spec}")
    code, _, said = post(yard, "rana", at, like=both)
    assert code == 303, said[:300]
    now = yard.records.read(*spec.split("/"))
    of = lambda t: lines.by_type_of(now["lines"])(yard.record_type(t))   # noqa: E731
    assert of("EquipmentLoan")["view"] == ["everyone"] and of("Sketch")["view"] == ["workshop-manager"] and of("LoanNote")


# ------------------------------------------------------------------------------------------------ the approver
def test_who_approves_a_permission_specification_sees_what_it_is_written_for(yard):
    loans, sketches = records(yard), records(yard, "Sketches", "Sketch")
    spec = written(yard, rs=loans)
    yard.move_record(M(yard, "rana"), spec, approved.REVIEW)
    over = _get(yard, "amara", f"/records/{spec}/move?to={approved.IN_FORCE}")
    assert "written for the record specification" in over and "Until now" not in over
    yard.approve_record(M(yard, "amara"), spec, approved.IN_FORCE)
    yard.move_record(M(yard, "rana"), spec, approved.DRAFT)
    yard.update_record(M(yard, "rana"), spec, {LINK: {"reference": sketches}})
    yard.move_record(M(yard, "rana"), spec, approved.REVIEW)
    said = text_of(_get(yard, "amara", f"/records/{spec}/move?to={approved.IN_FORCE}"))
    assert re.search(r"written for the record specification \S+ Sketches ?\. Until now it was written for \S+ Loans ?\.", said)


def test_who_approves_an_added_type_sees_which_have_no_line_for_it(yard):
    loans = records(yard)
    spec = approve(yard, written(yard, rs=loans), by="rana")
    change(yard, loans, types=offers("EquipmentLoan", "Sketch"))
    yard.move_record(M(yard, "liam"), loans, approved.REVIEW)
    over = text_of(_get(yard, "amara", f"/records/{loans}/move?to={approved.IN_FORCE}"))
    assert "Nobody may open such records until a line is approved." in over and "Shed work has no line for sketches." in over
    say_access(yard, lines.SCHEME, {})   # (who reads permission specifications is Nova's own to say)
    hidden = text_of(_get(yard, "liam", f"/records/{loans}"))
    assert "1 permission specification you may not open has no line for one of them." in hidden and "Shed work" not in hidden


# ------------------------------------------------------------------------------------------------ the upgrade
def before_the_link(yard, monkeypatch) -> tuple[str, str, str]:
    """Three specifications that name nothing: one whose spaces all use one record specification, one whose spaces use two, one unused."""
    monkeypatch.setattr(specification_pick, "join", lambda hub: False)   # (what comes after it, at a start)
    add_the_field(yard)   # as it was when a space named a record specification too
    loans = records(yard)
    one, two, none = (specification(yard, n, EquipmentLoan=ALL, Sketch=ALL) for n in ("One", "Two", "None"))
    space(yard, "A", permission_specification=one, record_specification=loans)
    space(yard, "B", permission_specification=one, record_specification=loans)
    space(yard, "C", permission_specification=two, record_specification=loans)
    space(yard, "D", permission_specification=two)
    for ref in (one, two, none, lines.STANDARD):
        name_records(yard, ref, None)
    return one, two, none


def test_the_upgrade_names_the_one_all_its_spaces_use_and_changes_nothing_else(yard, monkeypatch):
    one, two, none = before_the_link(yard, monkeypatch)
    was, access = says(yard, one), table(yard)
    yard.move_record(M(yard, "rana"), one, approved.DRAFT)
    yard.update_record(M(yard, "rana"), one, {"about": "Being written."})
    lines.name_record_specifications(yard)
    yard._request_forgets()
    got = says(yard, one)
    assert named(yard, one) != STANDARD_RECORDS and named(yard, one).startswith(RECORDS) and named(yard, two) is None and named(yard, none) is None
    assert named(yard, lines.STANDARD) == STANDARD_RECORDS
    assert {k: v for k, v in got.items() if k not in ("meta", LINK)} == {k: v for k, v in was.items() if k not in ("meta", LINK)}
    draft_ = yard.records.read(*one.split("/"))
    assert draft_["status"] == approved.DRAFT and draft_["about"] == "Being written." and lines.linked(draft_) == named(yard, one)
    assert table(yard) == access
    assert any(ev["data"].get("upgrade") for ev in yard.db.events.find({"subject": one, "action": "record.updated"}))
    versions, events = [yard.record_version(r) for r in (one, lines.STANDARD)], yard.db.events.count()
    lines.name_record_specifications(yard)
    assert [yard.record_version(r) for r in (one, lines.STANDARD)] == versions and yard.db.events.count() == events


def test_it_is_done_for_an_older_export(yard, tmp_path, monkeypatch, target):  # noqa: F811
    one, two, _ = before_the_link(yard, monkeypatch)
    path, _ = exported(App(yard, dev=True), cookie("rana"), tmp_path)
    other = restore(path, monkeypatch, tmp_path, target())
    assert named(other, one) and named(other, two) is None and named(other, lines.STANDARD) == STANDARD_RECORDS


def test_it_is_done_when_nova_opens(yard, monkeypatch):
    one, _, _ = before_the_link(yard, monkeypatch)
    Hub(None, database=yard.db)
    yard._request_forgets()
    assert named(yard, lines.STANDARD) == STANDARD_RECORDS and named(yard, one)


def test_the_upgrade_says_why_it_could_not_and_never_stops_the_start(yard, monkeypatch, caplog):
    before_the_link(yard, monkeypatch)
    monkeypatch.setattr(lines, "_to_name", lambda hub, ref: 1 / 0)
    lines.name_record_specifications(yard)
    assert "not given their record specification" in caplog.text
