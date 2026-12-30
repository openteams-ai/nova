"""An organization whose private spaces said in their own fields who may see them (spaces 8) starts on a Nova where that is a limit, as on any
record (#682), and then takes spaces 9, which has no such fields. At each step everybody sees what they saw and nothing more, and no work goes back
to anybody: in open and in private spaces, in those that were deleted, and in those of people who have left (``old_spaces.by_fields``)."""
import pytest

import old_spaces
from conftest import M, private, private_to, workshop_overlay
from dmstree import doc, office, ref
from nova import limits, reach
from nova import pack as packmod
from nova.hub import Hub, Invalid, member_ref
from test_dms_private_spaces import KEPT, fill

pytestmark = pytest.mark.usefixtures("at_a_page")

NOVA = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}
WHY = "It was a private space."
OLD = ("private", "people", "reach_roles")


@pytest.fixture
def then(tmp_path, monkeypatch):
    """The modules of then are in place; ``then()`` puts the present ones there and opens Nova again."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    here = packmod.MODULES_DIR
    monkeypatch.setattr(packmod, "MODULES_DIR", old_spaces.by_fields(tmp_path / "modules"))

    def now() -> Hub:
        monkeypatch.setattr(packmod, "MODULES_DIR", here)
        return Hub(tmp_path / "state")
    return now


def a_space(h, name: str, who: str = "rana", **says) -> dict:
    return h.create_record(M(h, who), "Space", {**h.space_defaults("Space"), "name": name, **says})


def an_organization(tmp_path) -> tuple[Hub, dict]:
    """The workshop with document control, some of its spaces private, on the modules of then: ``(hub, spaces by name)``."""
    overlay = workshop_overlay(tmp_path / "overlay", requires=("dms",))
    h = Hub(tmp_path / "state", pack=overlay)
    h.install(overlay)
    h.authz.write([(f"group:{g}", "member", member_ref(who)) for who, groups in (
        ("rana", ["document-controller", "document-author"]), ("sam", ["document-author", "workshop-billing"]), ("jo", ["document-author"]))
        for g in groups if g not in h.member(who)["roles"]])
    rana, at = M(h, "rana"), {}
    for name, says in (
            ("Open", {}),
            ("Open, with a list", {}),
            ("Board", {"private": True, "people": ["rana", "liam"], "reach_roles": ["workshop-billing"]}),
            ("Of a group", {"private": True, "reach_roles": ["document-controller"]}),
            ("Of one who has left", {"private": True, "people": ["rana", "jo"]}),
            ("Of nobody who is here", {"private": True, "people": ["rana", "jo"]}),
            ("Put aside", {"private": True, "people": ["rana", "sam"]})):
        at[name] = fill(h, a_space(h, name, **says))
    h.update_record(rana, at["Open, with a list"]["space"], {"private": False, "people": ["liam"], "reach_roles": ["workshop-billing"]})   # who may see it is not said yet
    for name in ("Open", "Board"):   # one of each, deleted in it
        gone = at[name]["gone"] = ref(doc(h, "rana", f"{name}: an old note", at[name]["space"]))
        h.delete_record(rana, gone, "Written twice")
    made = at["Board"]["asked"] = ref(doc(h, "sam", "The accounts", at["Board"]["space"], ("Accounts.docx", office("docx", "accounts"))))
    h.move_record(M(h, "sam"), made, "review", {}, assign={"dms-document/approve": "rana"})
    h.update_record(NOVA, at["Of nobody who is here"]["space"], {"people": ["jo"]})   # (and Jo leaves)
    return h, at


def take_nine(h) -> None:
    """Spaces 9 is reviewed by one policy owner and put in force by another."""
    h.approve_module_code(M(h, "amara"), "spaces")
    h.upgrade_module(M(h, "rana"), "spaces")


def as_the_fields_said(h) -> dict[str, dict[str, bool]]:
    """Who may see each space and each thing kept in one, by the words of the fields themselves: ``{member: {ref: whether}}``."""
    out = {}
    for m in h.members():
        held, mine = set(h.roles_of(m["id"])) if m["status"] == "active" else set(), out.setdefault(m["id"], {})
        for row in h.db.records.find({"type": {"$in": list(KEPT)}}):
            space = h.records.read(*row["scope"].split("/", 1)) if row.get("scope") else {}
            on = m["status"] == "active" and (m["id"] in (space.get("people") or []) or bool(held & set(space.get("reach_roles") or [])))
            mine[row["_id"]] = m["kind"] == "automation" or not space.get("private") or on
    return out


def who_sees(h) -> dict[str, dict[str, bool]]:
    """Who may see each of them, as Nova has it: one by one, and by a condition on the rows, which have to say the same."""
    out = {}
    for m in h.members():
        me, r = M(h, m["id"]), h.reach(M(h, m["id"]))
        refs = [row["_id"] for row in h.db.records.find({"type": {"$in": list(KEPT)}})]
        out[m["id"]] = {x: not h.reach(me).keeps_from(x) for x in refs}
        flt, f = {"type": {"$in": list(KEPT)}}, r.filter()
        found = {row["_id"] for row in h.db.records.find({"$and": [flt, f]} if f else flt, fields=["_id"])}
        assert found == {x for x, yes in out[m["id"]].items() if yes}, m["id"]
    return out


def what_each_may_do(h) -> dict:
    """What each member may do with each of them, by every step Nova asks (``Hub.may``), and what a list and the tree give them."""
    out = {}
    for m in h.members():
        me = M(h, m["id"])
        out[m["id"]] = {act: sorted(x["_id"] for x in h.db.records.find({"type": {"$in": list(KEPT)}}) if h.may(me, act, x["_id"]))
                        for act in ("view", "edit", "move", "comment", "delete")}
        out[m["id"]]["lists"] = {t: sorted(ref(r) for r in h.search_records(me, t, limit=None)) if h.may_read(me, t) else None for t in KEPT}
        out[m["id"]]["counts"] = {t: h.count_records(me, t) if h.may_read(me, t) else None for t in KEPT}
        out[m["id"]]["tree"] = sorted(ref(r) for _, r in h.tree(me, "Document")) if h.may_read(me, "Document") else None
    return out


def work_of(h) -> list[tuple]:
    """The work that isn't done, who has it and what was written on it. (An upgrade adds what it did about the definitions, which is done.)"""
    return sorted((i["_id"], i["status"], str(i.get("assignee")), str(i.get("claimed_by")), str(i.get("note"))) for i in h.db.items.find({"status": {"$ne": "done"}}))


def versions(h) -> dict:
    """The version each record is at, but for those of the definitions, which an upgrade changes."""
    return {row["_id"]: row["data"]["meta"]["versionId"] for row in h.db.records.find({"type": {"$nin": list(h.definition_types())}})}


def changed(before: dict, now: dict) -> set[str]:
    """The records that are at another version, that are new or that are gone. (That of a module says which version of it is in force.)"""
    return {ref for ref in {*before, *now} if before.get(ref) != now.get(ref)}


def as_an_older_nova_left_it(h) -> None:
    """The rows as a Nova before core contract 1.238 kept them: who is in a space in columns of their own, and no limit anywhere."""
    db = h.db
    with db:
        db.records.update({}, {"$unset": {"limits": "", "limit": "", "limit_above": ""}}, many=True)
        for row in db.records.find({"type": "Space"}):
            says = row["data"]
            db.records.set(row["_id"], {"scope_members": says.get("people") or [], "scope_roles": says.get("reach_roles") or [], "scope_closed": says.get("private") is True})
        db.settings.delete({"_id": {"$in": [limits.SAID, "records_limited", limits.EVER]}})
        db.set_setting("records_scoped", reach.stamp_before(h))
    db.ensure_indexes({"records": ["scope_members", "scope_roles"]})


def indexes(h) -> set[str]:
    return set(h.db.records.c.index_information())


def test_who_may_see_what_is_the_same_before_and_after(tmp_path, then):
    """Every member against every record: by the fields' own words, on the Nova that was started on them, with spaces 9 in force, and once Nova is
    started again. What was marked private is limited to the very people and groups its fields named, and says of itself that it was a private space."""
    h, at = an_organization(tmp_path)
    as_an_older_nova_left_it(h)
    h.db.members.set("jo", {"status": "disabled"})
    before, work, said, stamps = as_the_fields_said(h), work_of(h), what_each_may_do(Hub(tmp_path / "state")), versions(h)
    assert before["sam"][at["Board"]["deep"]] and not before["amara"][at["Board"]["deep"]] and before["amara"][at["Open"]["deep"]]
    assert before["liam"][at["Board"]["gone"]] and not before["amara"][at["Board"]["gone"]] and before["amara"][at["Open"]["gone"]]
    assert not any(before[who][at["Of nobody who is here"]["space"]] for who in before if h.member(who)["kind"] != "automation")

    h = then()   # the new Nova: spaces 8 is still in force
    assert h.record_type("Space").field("private") and who_sees(h) == before and what_each_may_do(h) == said
    assert not [r for r in h.db.records.find({}) if set(r) & set(reach.BEFORE)] and not {"scope_members_1", "scope_roles_1"} & indexes(h)
    assert work_of(h) == work and h.verify()["problems"] == [] and h.scope_problems() == []
    was = {name: private_to(h, refs["space"]) for name, refs in at.items()}
    assert was == {"Open": None, "Open, with a list": None, "Board": (["liam", "rana"], ["workshop-billing"]), "Of a group": ([], ["document-controller"]),
                   "Of one who has left": (["jo", "rana"], []), "Of nobody who is here": (["jo"], []), "Put aside": (["rana", "sam"], [])}

    take_nine(h)
    for hub in (h, Hub(tmp_path / "state")):
        assert hub.module_version("spaces") == packmod.load_module("spaces", run_code=False).version
        assert [f for f in OLD if hub.record_type("Space").field(f)] == [] and hub.record_type("Space").members is None
        assert who_sees(hub) == before and what_each_may_do(hub) == said and work_of(hub) == work and changed(stamps, versions(hub)) == {"NovaModule/spaces"}
        assert {name: private_to(hub, refs["space"]) for name, refs in at.items()} == was
        assert hub.verify()["problems"] == [] and hub.scope_problems() == []
    for name, on in was.items():
        told = hub.limits_told(M(hub, "rana"), at[name]["space"]).see if on and who_sees(hub)["rana"][at[name]["space"]] else None
        assert told is None or (told.why, told.by) == (WHY, "hub"), name
    # and from then on it is a limit like any other
    private(hub, at["Board"]["space"], ["rana"])
    assert not hub.reach(M(hub, "liam")).keeps_from(at["Open"]["deep"]) and hub.reach(M(hub, "liam")).keeps_from(at["Board"]["deep"])


def test_a_limit_that_was_set_on_a_space_beside_its_fields_goes_on_holding_with_them(tmp_path, then, monkeypatch):
    """A Nova before had both: who was let in by the fields of a space, and who was on a limit set on its page. Somebody had to be let in by each. That is one
    limit now, which stays until the fields that still say who may see the space say something else."""
    h, at = an_organization(tmp_path)
    as_an_older_nova_left_it(h)
    beside = {"Open": (["rana", "noor"], []), "Board": (["rana", "amara"], ["workshop-billing"]), "Of a group": (["liam", "rana"], ["workshop-director"])}
    with monkeypatch.context() as m:
        m.setattr(Hub, "fields_say_who", lambda self, ref: False)
        for name, on in beside.items():
            h.write_limit(M(h, "rana"), at[name]["space"], "see", *on, "Only for now")
    on_both = lambda who, name, by: by and (name not in beside or who in beside[name][0] or bool(set(beside[name][1]) & set(h.roles_of(who))))   # noqa: E731
    name_of = {r: name for name, refs in at.items() for r in refs.values()}
    before = {who: {r: on_both(who, name_of[r], yes) if h.member(who)["kind"] != "automation" else True for r, yes in seen.items() if r in name_of}
              for who, seen in as_the_fields_said(h).items()}
    kept = lambda h: {who: {r: yes for r, yes in seen.items() if r in name_of} for who, seen in who_sees(h).items()}   # noqa: E731
    h = then()
    assert kept(h) == before and h.verify()["problems"] == []
    assert private_to(h, at["Open"]["space"]) == (["noor", "rana"], []) and private_to(h, at["Board"]["space"]) == (["rana"], ["workshop-billing"])
    rana = M(h, "rana")
    for name in ("Open", "Board"):   # a write of something else leaves it as it is
        h.update_record(rana, at[name]["space"], {"description": "What is in it."})
    assert kept(h) == before
    h.update_record(rana, at["Board"]["space"], {"people": ["rana", "jo"]})   # and one that says who may see the space is what it says
    assert private_to(h, at["Board"]["space"]) == (["jo", "rana"], ["workshop-billing"])
    h.update_record(rana, at["Board"]["space"], {"people": ["rana"]})
    take_nine(h)
    assert kept(h) == before and private_to(h, at["Open"]["space"]) == (["noor", "rana"], []) and h.verify()["problems"] == []
    assert "until" not in h.db.records.get(at["Open"]["space"])["limits"]["see"]


def test_a_space_that_said_its_people_in_its_fields_is_saved_as_it_is_and_no_field_changes_who_sees_it(tmp_path, then):
    """What the old fields said stays in the versions that say it. A change of something else leaves it there; one that says something else is refused."""
    h, at = an_organization(tmp_path)
    h = then()
    take_nine(h)
    rana, board = M(h, "rana"), at["Board"]["space"]
    h.update_record(rana, board, {"description": "What the board reads."})
    rec = h.records.read(*board.split("/", 1))
    assert (rec["description"], rec["private"], rec["people"]) == ("What the board reads.", True, ["rana", "liam"])
    assert private_to(h, board) == (["liam", "rana"], ["workshop-billing"])
    for change in ({"private": False}, {"people": ["rana", "noor"]}, {"reach_roles": []}):
        with pytest.raises(Invalid) as no:
            h.update_record(rana, board, change)
        assert next(iter(change)) in str(no.value.problems)
    assert private_to(h, board) == (["liam", "rana"], ["workshop-billing"])


def test_while_its_fields_still_say_it_each_change_of_them_is_its_limit_and_the_page_changes_none(tmp_path, then):
    """Between the start of the new Nova and the module's update a space's own fields go on saying who sees it."""
    h, at = an_organization(tmp_path)
    h = then()
    rana, board = M(h, "rana"), at["Board"]["space"]
    h.update_record(rana, board, {"people": ["rana", "noor"]})
    assert private_to(h, board) == (["noor", "rana"], ["workshop-billing"])
    assert h.reach(M(h, "liam")).keeps_from(at["Board"]["deep"]) and not h.reach(M(h, "noor")).keeps_from(at["Board"]["deep"])
    assert h.limit_refusal(rana, board, "see", ["rana"]) == [limits.OWN_FIELDS]
    h.update_record(rana, board, {"private": False})
    assert private_to(h, board) is None and not h.reach(M(h, "liam")).keeps_from(at["Board"]["deep"])
    h.update_record(rana, board, {"private": True})
    take_nine(h)
    assert private_to(h, board) == (["noor", "rana"], ["workshop-billing"]) and h.limit_refusal(rana, board, "see", ["rana"]) == []
    assert h.verify()["problems"] == []


def test_a_space_type_that_begins_to_say_it_in_fields_is_refused_while_spaces_are_limited_to_others(tmp_path, then):
    """Going back to the version before is refused in words, as it would give away a limit set since; and allowed where every limit is what the fields say."""
    h, at = an_organization(tmp_path)
    before = h.definition_versions("type", "Space")[0]["source"]
    h = then()
    take_nine(h)
    h.set_limit(M(h, "rana"), at["Open"]["space"], "see", ["rana"])
    back = lambda: h.approve(M(h, "amara"), "type", "Space", h.propose("type", M(h, "rana"), before, "as it was")["version"])   # noqa: E731
    with pytest.raises(Invalid) as no:
        back()
    assert no.value.problems == [f"members: 1 of its records is limited to others than its fields would say ({at['Open']['space']}): lift these limits first"]
    assert private_to(h, at["Open"]["space"]) == (["rana"], [])
    h.lift_limit(M(h, "rana"), at["Open"]["space"], "see")
    back()
    assert private_to(h, at["Board"]["space"]) == (["liam", "rana"], ["workshop-billing"]) and h.verify()["problems"] == []
    assert h.limit_refusal(M(h, "rana"), at["Board"]["space"], "see", ["rana"]) == [limits.OWN_FIELDS]
