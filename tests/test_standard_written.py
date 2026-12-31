"""Standard is written, not copied (#782, ``nova/permission_lines.py``): its lists are its own, made from the access schemes as they stood, and
nobody does more, or less, for it. It is changed on its page and approved by a second policy owner; a scheme says nothing of a record type."""
import json
import re
from pathlib import Path

import pytest

from conftest import own_access_asked_before
from conftest import as_before_782, M, tree_org
from dmstree import in_force, link, ref
from nova import approved, field_lines, permission_lines as lines, specifications, visibility
from nova.hub import Hub, Invalid
from nova.permissions import ACTIONS
from nova.web.server import App
from test_by_space import DESK, NOVA, quote, two  # noqa: F401 - two is a fixture
from test_field_lines import PRICED
from test_kept_in_a_place import QUOTE, places  # noqa: F401 - places is a fixture
from test_limit_in_overlay import HANDS, LEADS, say, upgraded, yard
from test_module_added_pages import _get
from test_permission_pages import post
from test_seed_export import cookie, exported, restore, target  # noqa: F401 - target is a fixture
from test_shipped_records import modules, write  # noqa: F401 - modules is a fixture
from test_type_hand_over import fill, mods, now, organization, to_two, upgrade  # noqa: F401 - mods is a fixture

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

ACTS = (*ACTIONS,)


@pytest.fixture
def org(hub):
    """The test organization with document control: spaces, and types that are kinds of others."""
    tree_org(hub)
    return hub


def said(h) -> list[dict]:
    return specifications.says(h, lines.STANDARD)["lines"]


def line_of(h, tid: str) -> dict | None:
    return lines.by_type_of(said(h))(h.record_type_for_reading(tid))


def table(h) -> dict:
    """Everybody and every group, and everything each may do: by type, in each space there is a record of, and the words of each class.
    Read as one request reads (nothing is written while it is made): each definition, list and member once, not once for each answer."""
    with h.db.reads_once(), h.definitions_read_once():
        return _table(h)


def _table(h) -> dict:
    types = [t for t in h.record_types() if t != lines.TYPE]
    refs = [f"{r['resourceType']}/{r['id']}" for t in types for r in h.records.search(t, limit=2)]
    out = {}
    for m in h.members():
        out.update({(m["id"], a, t): bool(h.may(m, a, t)) for a in ACTS for t in types})
        out.update({(m["id"], a, x): bool(h.may(m, a, x)) for a in ACTS for x in refs})
        out.update({(m["id"], "words", c): h.reads_class(m, c) for c in h.data_class_ids()})
    out.update({(g, t): v["can"] for g in h.group_names() for v in h.access_of_group(g)["types"] for t in [v["id"]]})
    out.update({("move", t): h.move_groups(t) for t in types})
    out.update({("reach", g): h.role_reach({g}, None).get(g, "") for g in h.group_names()})
    return out


def change(h, edit, by: str = "rana", approver: str = "amara") -> None:
    """``by`` writes a next version of Standard, whose lines are ``edit`` of those of this one, and ``approver`` approves it."""
    h.move_record(M(h, by), lines.STANDARD, approved.DRAFT)
    rec = h.read_record(M(h, by), lines.STANDARD, stored=True)
    try:
        h.update_record(M(h, by), lines.STANDARD, {**rec, "lines": edit(rec["lines"])})
    except Invalid as e:
        print(e.problems)
        raise
    h.move_record(M(h, by), lines.STANDARD, approved.REVIEW)
    h.approve_record(M(h, approver), lines.STANDARD, approved.IN_FORCE)


def problems_of(do) -> str:
    """What is wrong with what ``do`` asks, as it is refused."""
    with pytest.raises(Invalid) as e:
        do()
    return "; ".join(e.value.problems)


def give(tid: str, **lists):
    """An edit of the lines: the line of ``tid`` says ``lists``, in a line of its own."""
    def edit(rows):
        line = lines.by_type_of(rows)
        was = next(x for x in rows if tid in x["types"])
        assert line
        return [*({**x, "types": [t for t in x["types"] if t != tid]} for x in rows if x["types"] != [tid]), {**was, "types": [tid], **lists}]
    return edit


# ------------------------------------------------------------------------------------------------ the upgrade
def test_it_is_written_with_lists_of_its_own_from_the_start(org):
    assert lines.written(org) and org.permissions_not_said() == []
    assert all("lists" not in x or x["lists"] == lines.SCHEME for x in said(org)) and all("from" in x for x in said(org))
    for t, rt in org.record_types().items():
        assert org.lists_for(t).startswith(f"scheme:{lines.TYPE}/standard/") or t == lines.TYPE, t


def test_an_upgrade_gives_nobody_more_or_less_and_a_second_start_changes_nothing(two):  # noqa: F811
    h, yard_, _ = two
    quote(h, "sam", yard_, "In the yard")
    as_before_782(h)
    was = table(h)
    assert not lines.written(h) and h.lists_for("Quote") == "scheme:workshop-billing"
    h.keep_groups()
    assert lines.written(h) and h.lists_for("Quote").startswith(f"scheme:{lines.TYPE}/standard/")
    assert table(h) == was
    version, events = h.record_version(lines.STANDARD), h.db.events.count()
    Hub(None, database=h.db)
    assert (h.record_version(lines.STANDARD), h.db.events.count()) == (version, events)


def test_one_that_would_differ_changes_nothing_and_says_so(org, caplog):
    as_before_782(org)
    org.authz.write([("scheme:workshop-billing", "viewer", "member:jo")])   # one person on a list, whom no line can name
    was, held = table(org), said(org)
    org.keep_groups()
    assert not lines.written(org) and said(org) == held and table(org) == was
    named = org.permissions_not_said()
    assert named and any(r.levelname == "ERROR" and "was not written" in r.getMessage() for r in caplog.records)
    org.authz.delete([("scheme:workshop-billing", "viewer", "member:jo")])
    org.keep_groups()
    assert lines.written(org) and org.permissions_not_said() == []


# ------------------------------------------------------------------------------------------------ changing it
def test_it_is_changed_on_its_page_and_counts_after_a_second_approval(org):
    in_force(org, QUOTE)
    jo = M(org, "jo")
    assert not org.may(jo, "view", "Quote")
    org.move_record(M(org, "rana"), lines.STANDARD, approved.DRAFT)
    rec = org.read_record(M(org, "rana"), lines.STANDARD, stored=True)
    org.update_record(M(org, "rana"), lines.STANDARD, {**rec, "lines": give("Quote", view=["everyone"])(rec["lines"])})
    org.move_record(M(org, "rana"), lines.STANDARD, approved.REVIEW)
    assert not org.may(jo, "view", "Quote")
    with pytest.raises(Exception):
        org.approve_record(M(org, "rana"), lines.STANDARD, approved.IN_FORCE)   # whoever wrote it
    org.approve_record(M(org, "amara"), lines.STANDARD, approved.IN_FORCE)
    assert org.may(jo, "view", "Quote")


def test_standard_alone_names_types_that_are_kept_in_no_space_and_is_neither_deleted_nor_retired(org):
    assert "UserGroup" in lines.nameable(org, lines.STANDARD) and "UserGroup" not in lines.nameable(org)
    assert lines.TYPE not in lines.nameable(org, lines.STANDARD)
    assert not org.may(M(org, "rana"), "delete", lines.STANDARD)
    assert "records in no space" in problems_of(lambda: org.move_record(M(org, "rana"), lines.STANDARD, approved.RETIRED, comment="no"))


def test_what_nova_keeps_for_everyone_to_view_stays_so(org):
    assert "everyone views" in problems_of(lambda: change(org, give("UserGroup", view=["workshop-billing"], create=[], edit=[], move=[], delete=[])))


def test_a_type_s_scheme_changed_changes_no_access(org):
    in_force(org, QUOTE)
    was, version = table(org), org.record_version(lines.STANDARD)
    other = org.record_type("Document").data_class
    in_force(org, {**QUOTE, "scheme": other})
    now = table(org)
    # (but for the words that say what a group reaches by the names of the schemes)
    assert {k: v for k, v in now.items() if not {"words", "reach"} & set(k)} == {k: v for k, v in was.items() if not {"words", "reach"} & set(k)}
    assert org.record_version(lines.STANDARD) == version
    with pytest.raises(Invalid, match="Standard"):
        org.propose_access(M(org, "rana"), ("scheme", "workshop-billing"), {"view": ["everyone"]})


# ------------------------------------------------------------------------------------------------ what comes in new
def test_a_new_type_gets_a_line_that_its_approver_is_told_of_and_the_others_stay(org):
    was = said(org)
    text = json.dumps({"id": "Berth", "extends": "Record", "label": "Berth", "scheme": "workshop-billing"})
    proposed = org.propose("type", M(org, "rana"), text)
    assert any(x.startswith("Standard gets a line for Berth: view ") for x in org.impact("type", "Berth", proposed["version"]))
    org.approve(M(org, "amara"), "type", "Berth", proposed["version"])
    assert said(org)[:len(was)] == was and line_of(org, "Berth")["types"] == ["Berth"]
    assert line_of(org, "Berth")["view"] == org.scheme_lists("workshop-billing")["view"]


def proposed(h, doc: dict) -> tuple[int, list[str]]:
    """A type proposed by Rana: its version, and what Amara is told of it."""
    version = h.propose("type", M(h, "rana"), json.dumps(doc))["version"]
    return version, h.impact("type", doc["id"], version)


@pytest.mark.parametrize("scheme", [None, "same"], ids=["names no scheme", "names the same"])
def test_a_type_under_another_with_its_scheme_goes_by_that_one_s_line(org, scheme):
    was, above = said(org), line_of(org, "Document")
    doc = {"id": "Memo", "extends": "Document", "label": "Memo", **({"scheme": org.record_type("Document").data_class} if scheme else {})}
    version, told = proposed(org, doc)
    names = org.group_names()
    of = next(x for x in told if x.startswith("Memo goes by Standard's line for "))
    for act in ACTS:
        if above.get(act) and isinstance(above[act], list) and act != "comment":
            assert f"{act} {', '.join(names.get(g, g) for g in above[act])}" in of, act
    org.approve(M(org, "amara"), "type", "Memo", version)
    assert line_of(org, "Memo") == above and said(org) == was


def test_a_type_under_another_with_a_scheme_of_its_own_gets_a_line_of_its_own(org):
    was = said(org)
    version, told = proposed(org, {"id": "Memo", "extends": "Document", "label": "Memo", "scheme": "workshop-billing"})
    names, view = org.group_names(), org.scheme_lists("workshop-billing")["view"]
    assert any(x.startswith("Standard gets a line for Memo: ") and f"view {', '.join(names.get(g, g) for g in view)}" in x for x in told)
    org.approve(M(org, "amara"), "type", "Memo", version)
    assert said(org)[:len(was)] == was and line_of(org, "Memo")["types"] == ["Memo"] and line_of(org, "Memo")["view"] == view
    kept = [m["id"] for m in org.members() if org.may(m, "view", "Document") and not org.may(m, "view", "Memo")]
    assert kept   # whoever reads documents and is on no list of the scheme


def test_a_type_taken_out_of_standard_stays_out(org):
    in_force(org, QUOTE)
    change(org, lambda rows: [y for x in rows if (y := {**x, "types": [t for t in x["types"] if t != "Quote"]})["types"]])
    in_force(org, {**QUOTE, "label": "Price"})
    assert line_of(org, "Quote") is None and not org.may(M(org, "rana"), "view", "Quote")


def test_a_version_being_written_stays_a_draft_when_a_type_arrives(org):
    org.move_record(M(org, "rana"), lines.STANDARD, approved.DRAFT)
    rec = org.read_record(M(org, "rana"), lines.STANDARD, stored=True)
    rows = give("Document", view=["everyone"])(rec["lines"])
    org.update_record(M(org, "rana"), lines.STANDARD, {**rec, "about": "Being rewritten.", "lines": rows})
    in_force(org, QUOTE)
    draft = org.records.read(*lines.STANDARD.split("/"))
    counts = approved.in_force(org, lines.STANDARD)[0]["data"]   # what else each says is its own
    assert draft["about"] == "Being rewritten." and counts.get("about") == rec.get("about")
    assert draft["status"] == approved.DRAFT and "Quote" in line_of(org, "Quote")["types"]
    assert any("Quote" in x["types"] for x in draft["lines"]) and line_of(org, "Document")["view"] != ["everyone"]
    assert lines.by_type_of(draft["lines"])(org.record_type("Document"))["view"] == ["everyone"]


# ------------------------------------------------------------------------------------------------ an overlay that changes a scheme's lists
def test_an_overlay_s_change_is_put_into_the_line_that_was_not_changed_here(tmp_path, modules):  # noqa: F811
    h, folder = yard(tmp_path)
    say(folder, limit=LEADS)
    upgraded(h)
    assert line_of(h, "Checklist")["limit"] == LEADS


def test_and_the_organization_s_stands_where_it_was_changed(tmp_path, modules):  # noqa: F811
    h, folder = yard(tmp_path)
    change(h, give("Checklist", limit=HANDS), by="lee", approver="kai")
    say(folder, limit=LEADS)
    h.review_pack(M(h, "lee"))
    assert any("stays as it is" in x for x in h.standard_would(h.overlay_to_review().pack))
    assert any("stays as it is" in x for x in h.upgrade_pack(M(h, "kai"))["standard"])
    assert line_of(h, "Checklist")["limit"] == HANDS


# ------------------------------------------------------------------------------------------------ the pages and an old proposal
def test_the_type_s_access_tab_shows_each_one_followed_and_changes_nothing(two):  # noqa: F811
    h, yard_, _ = two
    page = _get(h, "rana", "/define/types/Quote")
    assert f'href="/records/{lines.STANDARD}"' in page and "Shed" in page and "Propose this change" not in page


def test_a_proposal_from_before_is_shown_withdrawn_and_not_approved(org):
    in_force(org, QUOTE)
    as_before_782(org)
    row = org.propose_access(M(org, "rana"), ("scheme", "workshop-billing"), {"view": ["everyone"]})
    own = own_access_asked_before(org, "Quote")
    org.keep_groups()
    assert lines.written(org)
    page = _get(org, "amara", "/define/types/Quote")
    assert "Waiting for approval" in page and "Approve and sign" not in page and f'href="/records/{lines.STANDARD}"' in page
    with pytest.raises(Invalid, match="Standard"):
        org.approve_policy(M(org, "amara"), row["kind"], row["key"], row["version"])
    assert org.db.policy_changes.get(own["_id"])["status"] == "withdrawn"   # closed at the upgrade: none is made now
    assert not org.may(M(org, "jo"), "view", "Quote")
    org.withdraw_policy(M(org, "rana"), "access", row["key"], row["version"], "no longer")


# ------------------------------------------------------------------------------------------------ a module, installed, upgraded and removed
def test_a_module_brings_lines_and_neither_its_upgrade_nor_its_removal_changes_another(org, modules):  # noqa: F811
    was = said(org)
    org.approve_module_code(M(org, "amara"), "yard")
    org.install_module(M(org, "rana"), "yard")
    made = line_of(org, "Checklist")
    assert said(org)[:len(was)] == was and made["from"] == "yard-data"
    assert not any(made[a] for a in ("view", "create", "edit", "move", "delete"))   # its scheme names nobody: it is closed
    assert not any(org.may(m, "view", "Checklist") for m in org.members())
    change(org, give("Checklist", view=["everyone"]))
    held = said(org)
    manifest = json.loads((modules / "yard" / "module.json").read_text())
    manifest["module"]["version"] = "2"
    write(modules / "yard" / "module.json", manifest)
    write(modules / "yard" / "types" / "Buoy.json", {"id": "Buoy", "key": "BUOY", "label": "Buoy", "plural": "Buoys", "extends": "Record", "scheme": "yard-data"})
    org.approve_module_code(M(org, "amara"), "yard")
    org.upgrade_module(M(org, "rana"), "yard")
    assert said(org)[:len(held)] == held and not any(org.may(m, "view", "Buoy") for m in org.members())
    org.uninstall_module(M(org, "rana"), "yard", "not used")
    assert [x for x in said(org) if "Checklist" in x["types"]] == [x for x in held if "Checklist" in x["types"]]


# ------------------------------------------------------------------------------------------------ a field kept in a scheme of its own
def test_a_field_with_a_scheme_of_its_own_reads_as_before_782(org):
    other = org.record_type("Document").data_class
    in_force(org, {**QUOTE, "scheme": "workshop-billing", "field": [*QUOTE["field"], {"name": "margin", "type": "string", "scheme": other}]})
    as_before_782(org)
    was = {m["id"]: org.reads_class(m, other) for m in org.members()}
    lists = org.scheme_lists(other)
    org.keep_groups()
    assert lines.written(org) and {m["id"]: org.reads_class(m, other) for m in org.members()} == was
    assert org.scheme_lists(other) == lists
    row = org.propose_access(M(org, "rana"), ("scheme", other), {"view": ["everyone"]})
    held = said(org)
    org.approve_policy(M(org, "amara"), row["kind"], row["key"], row["version"])
    assert org.scheme_lists(other)["view"] == ["everyone"] and said(org) == held


# ------------------------------------------------------------------------------------------------ an export and its import
@pytest.mark.own_shapes
def test_an_export_carries_standard_s_lines_and_lists(org, tmp_path, monkeypatch, target):  # noqa: F811
    pytest.importorskip("h5py")
    in_force(org, QUOTE)
    change(org, give("Quote", view=["everyone"]))
    was, held = table(org), said(org)
    path, _ = exported(App(org, dev=True), cookie("rana"), tmp_path)
    other = restore(path, monkeypatch, tmp_path, target())
    assert lines.written(other) and said(other) == held and table(other) == was


# ------------------------------------------------------------------------------------------------ every test organization
def _settled(got: dict) -> dict:
    """The table, with each sentence of what a group reaches as its parts: in which order they are said follows the names of the lists."""
    said = r"(?:writes and reads|reads|writes|opens) .*?(?=(?:, | and )(?:writes and reads|reads|writes|opens) |$)"
    return {k: sorted(re.findall(said, v)) if k[0] == "reach" else v for k, v in got.items()}

ROOT = Path(__file__).parent.parent
# those that install by themselves: the others are built by their tests on modules those write
ORGANIZATIONS = [p for p in [*sorted(ROOT.glob("tests/packs/*/pack.json")), *sorted(ROOT.glob("overlays/*/pack.json"))]
                 if p.parent.name not in ("edit-root", "hook-root", "thin-root")]


@pytest.mark.parametrize("pack", [p.parent for p in ORGANIZATIONS], ids=lambda p: p.name)
def test_each_test_organization_holds_the_same_before_and_after_the_upgrade(tmp_path, monkeypatch, pack):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    h = Hub(tmp_path / "state", pack=str(pack))
    h.install(str(pack))
    as_before_782(h)
    was = table(h)
    h.keep_groups()
    assert lines.written(h), h.permissions_not_said()
    assert _settled(table(h)) == _settled(was)


# ------------------------------------------------------------------------------------------------ what it says of fields
def fields_of(h, tid: str) -> dict:
    return (line_of(h, tid) or {}).get("fields") or {}


def limit(tid: str, name: str, view: list[str]):
    """An edit of the lines: the line of ``tid`` says who views its field ``name``."""
    return lambda rows: [{**x, "fields": {**x.get("fields", {}), tid: {name: {"view": view}}}} if tid in x["types"] else x for x in rows]


def reads(h, who: str, ref: str, name: str) -> bool:
    return name in h.read_record(M(h, who), ref)


RATE = {"id": "Rate", "key": "RATE", "label": "Rate", "plural": "Rates", "scheme": "workshop-billing", "title": "{title}",   # kept in no space
        "field": [{"name": "title", "required": True}, {"name": "price", "label": "Price", "type": "number"}]}


def test_a_limit_said_on_its_page_holds_at_once_in_a_space_on_it_and_in_none(two):  # noqa: F811
    h, yard_, _ = two
    in_force(h, PRICED)
    in_force(h, RATE)
    refs = [ref(h.create_record(M(h, "sam"), "Quote", {"title": "In the yard", "owned_by": link(yard_), "price": 4111})),
            ref(h.create_record(NOVA, "Rate", {"title": "In no space", "price": 7222}))]
    assert all(reads(h, "sam", x, "price") for x in refs)
    h.move_record(M(h, "rana"), lines.STANDARD, approved.DRAFT)
    assert "Limit a field" in _get(h, "rana", f"/records/{lines.STANDARD}")
    for t in ("Quote", "Rate"):
        n = next(i for i, x in enumerate(h.records.read(*lines.STANDARD.split("/"))["lines"]) if t in x["types"])
        assert post(h, "rana", "/settings/permissions/standard/field", n=str(n), field=f"{t}.price", view=DESK, change_as="1")[0] == 303
    h.move_record(M(h, "rana"), lines.STANDARD, approved.REVIEW)
    assert all(reads(h, "sam", x, "price") for x in refs)   # not yet approved
    h.approve_record(M(h, "amara"), lines.STANDARD, approved.IN_FORCE)
    assert not any(reads(h, "sam", x, "price") for x in refs) and all(reads(h, "sam", x, "title") for x in refs)


def test_a_new_type_leaves_what_it_says_of_fields(org):
    in_force(org, RATE)
    change(org, limit("Rate", "price", DESK))
    proposed_ = org.propose("type", M(org, "rana"), json.dumps({"id": "Berth", "extends": "Record", "label": "Berth", "scheme": "workshop-billing"}))
    org.approve(M(org, "amara"), "type", "Berth", proposed_["version"])
    assert line_of(org, "Berth") and fields_of(org, "Rate") == {"Rate": {"price": {"view": DESK}}}
    q = ref(org.create_record(NOVA, "Rate", {"title": "Quay", "price": 4111}))
    assert not reads(org, "rana", q, "price") and reads(org, "rana", q, "title")   # not on the front desk


def test_an_overlay_s_changed_lists_leave_what_it_says_of_fields(tmp_path, modules):  # noqa: F811
    h, folder = yard(tmp_path)
    change(h, limit("Checklist", "see", HANDS), by="lee", approver="kai")
    said_ = fields_of(h, "Checklist")
    say(folder, limit=LEADS)
    upgraded(h)
    assert line_of(h, "Checklist")["limit"] == LEADS and fields_of(h, "Checklist") == said_ == {"Checklist": {"see": {"view": HANDS}}}


def test_a_renamed_type_takes_what_it_says_of_its_fields(tmp_path, mods):  # noqa: F811
    h = organization(tmp_path)
    refs = fill(h)
    change(h, limit("Den", "colour", ["keepers"]), by="lee", approver="kai")
    to_two(mods)
    upgrade(h)
    for hub in (h, Hub(tmp_path / "state")):
        rt = hub.record_type("Room")
        assert fields_of(hub, "Room") == {"Room": {"colour": {"view": ["keepers"]}}}
        assert not visibility.may_field(hub, M(hub, "mia"), rt, rt.field("colour"), where=now(refs["open"]))
        assert visibility.may_field(hub, M(hub, "lee"), rt, rt.field("colour"), where=now(refs["open"]))


def test_what_is_gone_since_stays_sayable(org):
    was = [{"types": ["Quote"], "view": ["staff"], "fields": {"Quote": {"wharfage": {"view": ["gone-since"]}}}}]
    assert not field_lines.problems(org, was, was)
    assert field_lines.problems(org, was)


def test_the_upgrade_keeps_what_was_said_of_fields(org):
    in_force(org, RATE)
    as_before_782(org)
    with org._definitions_change():   # which ends by writing Standard, as an upgrade does
        approved.put_again(org, lines.STANDARD, {"lines": limit("Rate", "price", DESK)(said(org))}, "said of a field")
    assert lines.written(org) and fields_of(org, "Rate") == {"Rate": {"price": {"view": DESK}}}
