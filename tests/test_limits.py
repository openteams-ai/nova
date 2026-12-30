"""Limits on a single record (#682, ``nova/limits.py``): who may see it and everything under it, and who may change it. In a yard whose
documents everybody reads, Rana and Sam limit some of it; Jo is the one who is kept out (all invented)."""
import json

import pytest

import test_by_space as by_space
from builders.org import build_dms
from conftest import M, notices_told, snapshot_onto
from dmstree import doc, folder, in_force, link, ref, release_document, revise_document, space
from nova import acting, approved, limits, permission_lines, permissions, specifications
from nova.access_edit import ACTIONS
from nova.hub import Conflict, Denied, Invalid, NotFound
from nova.limits import CHANGE, SEE
from nova.reach import Reach
from nova.setup_space import SETUP_REF

pytestmark = pytest.mark.usefixtures("at_a_page")
NOVA = {"id": "hub", "kind": "automation", "name": "Nova"}
AUTHORS = "document-author"   # Sam's group: Rana and Amara control documents, Jo reads them
SLIP = {"id": "Slip", "label": "Slip", "plural": "Slips", "key": "SLP", "scheme": "documents", "title": "{name}",
        "field": [{"name": "name", "required": True}]}   # of a type that is kept in nothing
LEAF = {"id": "Leaf", "extends": "Page", "label": "Leaf", "plural": "Leaves", "key": "LEF", "scheme": "documents", "owner": ["Space", "DocumentFolder"],
        "field": [{"name": "parent", "type": "reference", "target": ["Leaf", "Bract"], "rel": "parent"}]}   # it sits under a leaf, and a folder owns it
BRACT = {**LEAF, "id": "Bract", "label": "Bract", "plural": "Bracts", "key": "BRC"}


def may_limit(h, tid: str, *groups: str) -> None:
    """These groups are on the list of who may limit records of the type."""
    h.authz.write([(h.lists_for(tid), "limiter", f"group:{g}#member") for g in groups])


def _build(h) -> dict:
    build_dms(h)
    h.set_roles(M(h, "rana"), "sam", [AUTHORS, "agent-sponsor"])
    in_force(h, SLIP, {**LEAF, "field": [{**LEAF["field"][0], "target": ["Leaf"]}]}, BRACT, LEAF)
    may_limit(h, "Document", AUTHORS, "document-controller")
    at = {"space": ref(space(h, "The yard"))}
    up = at["space"]
    for n in range(1, 8):
        up = at[f"level {n}"] = ref(folder(h, "sam", f"Zephyr level {n}", up))
    at["deep"] = ref(doc(h, "sam", "Zephyr at the bottom", up))
    at["top"] = ref(doc(h, "sam", "Zephyr at the top", at["space"]))
    return at


@pytest.fixture
def yard(hub):
    """``(hub, refs)``: a space with a folder in it, seven deep, a document at the bottom and one at the top. Sam, who writes documents, and Rana and
    Amara, who control them, may limit them. Jo and Liam read them."""
    at = snapshot_onto(hub, "limits:yard", _build, modules=["dms"])
    assert all(hub.may(M(hub, "jo"), "view", x) for x in at.values()) and hub.may(M(hub, "sam"), "limit", at["deep"])
    return hub, at


def sees(h, who: str) -> set[str]:
    """What there is of the yard for ``who``, by each way of asking: they all have to say the same."""
    me = M(h, who)
    kinds = ["Document", "DocumentFolder"]
    lists = {ref(r) for t in kinds for r in h.search_records(me, t)}
    assert {ref(r) for r in h.search_records(me, None, text="Zephyr") if r["resourceType"] in kinds} == {x for x in lists if zephyr(h, x)}
    assert sum(h.count_records(me, t) for t in kinds) == len(lists)
    every = {ref(r) for t in kinds for r in h.records.search(t, limit=None)}
    for r in every:
        shown = h.redact(me, h.records.read(*r.split("/", 1)))
        assert (r in lists) == bool(h.may(me, "view", r)) == (not h.kept_from(me, r)) == ("withheld" not in shown["meta"]), r
        if r in lists:
            h.read_record(me, r)
        else:
            assert not {"title", "owned_by"} & set(shown)
            with pytest.raises(Denied):
                h.read_record(me, r)
    return lists


def zephyr(h, r: str) -> bool:
    return "Zephyr" in h.records.read(*r.split("/", 1))["title"]


def kept(h, at: dict, who: str) -> set[str]:
    """The names of what ``who`` is not shown."""
    there = sees(h, who)
    return {n for n, r in at.items() if n != "space" and r not in there}


def leaf(h, name: str, owner: str, up: str | None = None) -> str:
    return ref(h.create_record(M(h, "sam"), "Leaf", {"title": name, "owned_by": link(owner), **({"parent": link(up)} if up else {})}))


def groups(h, who: str, *ids: str) -> None:
    h.set_roles(M(h, "rana"), who, [*ids, *({"agent-sponsor"} & {*h.roles_of(who)})])   # (who sponsors an agent there stays in that group)
    if h.role_request(who):   # whoever reaches further than they did waits for a second policy owner
        h.approve_roles(M(h, "amara"), who)


def words(e) -> str:
    return str(e.value)


# ------------------------------------------------------------------------------------------------ who sees it
def test_a_limit_covers_what_is_under_the_record_at_every_level(yard):
    h, at = yard
    h.set_limit(M(h, "sam"), at["level 2"], SEE, people=["sam", "rana"], why="Not agreed yet")
    below = {"deep", *(f"level {n}" for n in range(2, 8))}
    assert kept(h, at, "jo") == kept(h, at, "liam") == below and not kept(h, at, "sam") and not kept(h, at, "rana")
    new = ref(doc(h, "sam", "Zephyr, new", at["level 7"]))   # and what comes under it later
    assert new not in sees(h, "jo") and new in sees(h, "rana") and h.limit_marks_problems() == []
    h.lift_limit(M(h, "rana"), at["level 2"], SEE)
    assert not kept(h, at, "jo") and new in sees(h, "jo") and not h.db.records.exists({"limit": {"$gt": ""}})


def test_one_above_the_other_and_both_have_to_let_them_in(yard):
    h, at = yard
    h.set_limit(M(h, "sam"), at["level 5"], SEE, people=["sam", "jo"])   # the lower one first, then one above it
    h.set_limit(M(h, "sam"), at["level 2"], SEE, people=["sam", "liam"])
    upper, lower = {f"level {n}" for n in range(2, 5)}, {"level 5", "level 6", "level 7", "deep"}
    assert kept(h, at, "jo") == upper | lower and kept(h, at, "liam") == lower and not kept(h, at, "sam")
    assert h.db.records.get(at["level 5"])["limit_above"] == [at["level 2"]]
    h.set_limit(M(h, "sam"), at["level 2"], SEE, people=["sam", "liam", "jo"])   # who is on it is one write: nothing below is marked
    assert not kept(h, at, "jo") and kept(h, at, "liam") == lower
    h.lift_limit(M(h, "sam"), at["level 2"], SEE)
    assert not kept(h, at, "jo") and kept(h, at, "rana") == kept(h, at, "liam") == lower and "limit_above" not in h.db.records.get(at["level 5"])


def test_on_the_record_and_not_on_its_folder_opens_nothing(yard):
    h, at = yard
    h.set_limit(M(h, "sam"), at["level 7"], SEE, people=["sam"])
    h.set_limit(M(h, "sam"), at["deep"], SEE, people=["sam", "jo"])
    assert kept(h, at, "jo") == {"level 7", "deep"}


def test_a_group_on_it_lets_in_whoever_is_in_it_now(yard):
    h, at = yard
    h.set_limit(M(h, "sam"), at["top"], SEE, groups=[AUTHORS])
    assert kept(h, at, "jo") == {"top"} and not kept(h, at, "sam")
    his = M(h, "liam")["roles"]
    groups(h, "liam", *his, AUTHORS)
    assert not kept(h, at, "liam")
    groups(h, "liam", *his)
    assert kept(h, at, "liam") == {"top"}


def test_it_only_narrows(yard, monkeypatch):
    """Named on a limit, and not on the View list: nothing opens. And somebody with no account sees nothing that is limited."""
    h, at = yard
    h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam", "jo"])
    assert h.may(M(h, "jo"), "view", at["top"]) and h.reach(None).keeps_from(at["top"]) and not h.reach(None).keeps_from(at["deep"])
    lists = h.lists_for("Document")
    h.authz.delete([t for t in h.authz.read(obj=lists) if t[2] == "group:everyone#member"])
    assert not h.may(M(h, "jo"), "view", at["top"]) and h.may(M(h, "jo"), "view", at["top"]).stopped.rule == permissions.LIST


def test_of_a_type_that_is_kept_in_no_space(yard):
    h, _ = yard
    may_limit(h, "Slip", AUTHORS)
    a, b = (ref(h.create_record(M(h, "sam"), "Slip", {"name": f"Zephyr {n}"})) for n in "ab")
    h.set_limit(M(h, "sam"), a, SEE, people=["sam"])
    jo = M(h, "jo")
    assert [ref(r) for r in h.search_records(jo, "Slip")] == [b] and h.count_records(jo, "Slip") == 1 and h.kept_from(jo, a) and not h.kept_from(jo, b)
    assert [ref(r) for r in h.search_records(jo, None, text="Zephyr") if r["resourceType"] == "Slip"] == [b]
    with pytest.raises(Denied) as kept_out:
        h.read_record(jo, a)
    with pytest.raises(Denied) as not_there:
        h.reached_record(jo, "Slip/none", "open this slip")
    assert words(kept_out) == words(not_there) == "You may not open this slip: it is limited to other people. Ask someone who can open it."


def test_owned_by_one_thing_and_under_another_each_with_a_limit(yard):
    """A leaf that sits under a leaf and is owned by a folder: both limits hold for it, and for what is under it."""
    h, at = yard
    up = leaf(h, "Up", at["space"])
    both = leaf(h, "Both", at["level 1"], up)
    under = leaf(h, "Under", at["space"], both)
    h.set_limit(M(h, "sam"), up, SEE, people=["sam", "jo"])
    h.set_limit(M(h, "sam"), at["level 1"], SEE, people=["sam", "jo", "liam"])
    shown = lambda who: {ref(r) for r in h.search_records(M(h, who), "Leaf")}   # noqa: E731
    assert shown("jo") == {up, both, under} and shown("liam") == set() and h.limit_marks_problems() == []
    later = leaf(h, "Later", at["level 1"], up)
    assert h.db.records.get(later)["limit"] == h.db.records.get(both)["limit"] == limits.SEVERAL + " ".join(sorted([up, at["level 1"]]))
    h.set_limit(M(h, "sam"), up, SEE, people=["sam", "liam"])
    assert shown("jo") == set() and shown("liam") == {up, both, under, later}
    h.set_limit(M(h, "sam"), at["level 1"], SEE, people=["sam"])
    assert shown("liam") == {up}
    h.lift_limit(M(h, "sam"), up, SEE)
    assert shown("liam") == {up} and h.db.records.get(under)["limit"] == at["level 1"] and h.limit_marks_problems() == []


# ------------------------------------------------------------------------------------------------ who may set one
def test_who_may_limit_is_on_the_list_and_may_change_it(yard):
    h, at = yard
    no = lambda who, r, **on: h.limit_refusal(M(h, who), r, SEE, **(on or {"people": [who]}))   # noqa: E731
    assert no("sam", at["top"]) == [] and no("jo", at["top"]) == [f"{M(h, 'jo')['name']} is not on the list of who may limit this controlled document."]
    may_limit(h, "Document", "workshop-front-desk")
    assert no("jo", at["top"]) == ["You may not change this record, so you may not limit it."]
    for who in ("jo", "liam"):
        with pytest.raises(Denied):
            h.set_limit(M(h, who), at["top"], SEE, people=[who])
    assert h.db.events.find_one({"action": "access.denied", "subject": at["top"], "actor": "jo"}) and not limits.in_use(h)
    assert no("rana", at["space"]) == []   # a space: whoever may edit it
    assert not h.may(M(h, "jo"), "limit", at["space"])


def test_who_may_limit_is_said_by_the_specification_of_the_space(yard):
    """The yard follows Standard; the shed one where Jo's group is on the Limit list, the barn one that lets nobody limit it, and the loft one that
    says nothing of limits: there it is as Standard has it."""
    h, at = yard
    every = {a: [AUTHORS, "document-controller", "workshop-front-desk"] for a in ACTIONS}
    managers = {a: ["workshop-manager", "workshop-director"] for a in ACTIONS}
    shed = by_space.space(h, "The shed", by_space.specification(h, "Shed", Document={**every, "limit": ["workshop-front-desk"]}, DocumentFolder=every))
    barn = by_space.space(h, "The barn", by_space.specification(h, "Barn", Space=managers))
    said = [{k: v for k, v in x.items() if k not in ("lists", "limit")} for x in specifications.says(h, permission_lines.STANDARD)["lines"]]
    bare, = approved.put(h, [(permission_lines.TYPE, "loft", {"name": "Loft", "lines": said})])
    with h._definitions_change():
        pass
    loft = by_space.space(h, "The loft", bare)
    there, up = ref(doc(h, "sam", "In the shed", shed)), ref(doc(h, "sam", "In the loft", loft))
    may = lambda who, r: bool(h.may(M(h, who), "limit", r))   # noqa: E731
    assert [may("jo", r) for r in (there, at["top"], up)] == [True, False, False] and [may("sam", r) for r in (there, at["top"], up)] == [False, True, False]
    assert [may("rana", r) for r in (at["space"], shed, barn, loft)] == [True, True, False, True] and h.may(M(h, "rana"), "edit", barn)
    h.set_limit(M(h, "jo"), there, SEE, people=["jo"])
    assert h.kept_from(M(h, "sam"), there) and not h.kept_from(M(h, "jo"), there)


def test_no_agent_no_chat_and_no_automation_sets_one(yard):
    h, at = yard
    agent = next(m for m in h.members("agent"))
    h.authz.write([(f"group:{AUTHORS}", "member", f"member:{agent['id']}"), ("group:document-controller", "member", f"member:{agent['id']}")])
    who = [M(h, agent["id"]), NOVA]
    with acting.acting_for(h, M(h, "sam"), "a-chat") as sam_by_chat:
        for me in (*who, sam_by_chat):
            assert not h.may(me, "limit", at["top"])
            for call in (lambda: h.set_limit(me, at["top"], SEE, people=["sam"]), lambda: h.lift_limit(me, at["top"], SEE)):   # noqa: B023
                with pytest.raises(Denied):
                    call()
    assert not limits.in_use(h) and h.may(M(h, "sam"), "limit", at["top"])


def test_who_is_on_it_has_to_make_sense(yard):
    h, at = yard
    sam, no = M(h, "sam"), lambda **on: h.limit_refusal(M(h, "sam"), at["top"], on.pop("kind", SEE), **on)   # noqa: E731
    agent = next(m for m in h.members("agent"))
    assert no() == ["Name at least one person or group."] and no(people=["nobody"]) == ["There is nobody here by the id nobody."]
    assert no(people=["sam"], groups=["no-such"]) == ["There is no group no-such."] and no(people=["sam"], groups=["everyone"]) == ["Everyone is no limit: lift it instead."]
    assert no(people=["sam", agent["id"]]) == [f"{agent['name']} is no person: only people are named on a limit, and anyone else by a group they are in."]
    assert no(people=["jo"]) == ["You are not on it yourself: you would no longer open it."]
    assert no(people=["jo"], kind=CHANGE) == ["You are not on it yourself: you would no longer change it."]
    h.set_status(M(h, "rana"), "liam", "disabled")
    assert no(people=["liam"]) == ["Nobody on it can sign in."] and no(people=["sam"]) == no(groups=[AUTHORS]) == []
    for kind in (SEE, CHANGE):
        with pytest.raises(Invalid) as e:
            h.set_limit(sam, at["top"], kind, people=["jo"])
        assert "not on it yourself" in words(e)
    assert not limits.in_use(h) and not limits.in_use(h, CHANGE)


def test_what_nova_keeps_itself_and_what_is_in_setup_has_none(yard):
    """Whoever asks: no limit shuts anybody out of how the organization works."""
    h, _ = yard
    person = next(ref(r) for r in h.records.search(h.member_record_type().id, limit=None))
    for r in (SETUP_REF, permission_lines.STANDARD, h.definition_ref("type", "Document"), h.definition_ref("skill", h.definitions("skill")[0]["id"]), person):
        may_limit(h, r.split("/")[0], "workshop-manager", "workshop-director")
        assert h.records.read(*r.split("/")) and h.may(M(h, "rana"), "limit", r).stopped.rule == permissions.KEPT, r
        for kind in limits.KINDS:
            with pytest.raises(Invalid):   # nor does Nova itself
                h.write_limit(NOVA, r, kind, ["rana"], [])
    assert not limits.in_use(h) and not limits.in_use(h, CHANGE)


def test_two_people_at_once_do_not_undo_each_other(yard):
    h, at = yard
    first = h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam", "rana"], seen="")
    then = h.set_limit(M(h, "rana"), at["top"], SEE, people=["sam", "rana", "jo"], seen=first.at)
    for call in (lambda: h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam"], seen=first.at), lambda: h.lift_limit(M(h, "sam"), at["top"], SEE, seen=first.at),
                 lambda: h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam"], seen="")):
        with pytest.raises(Conflict):
            call()
    assert then.by == "rana" and set(h.limits_told(M(h, "sam"), at["top"]).see.people) == {"sam", "rana", "jo"}
    h.lift_limit(M(h, "sam"), at["top"], SEE, seen=then.at)
    with pytest.raises(Invalid):
        h.lift_limit(M(h, "sam"), at["top"], SEE)


# ------------------------------------------------------------------------------------------------ it is beside the record
def test_no_new_version_the_signature_holds_and_history_has_it(yard):
    h, at = yard
    release_document(h, at["top"])
    before, versions = h.records.read(*at["top"].split("/")), h.db.record_versions.count({"type": "Document"})
    h.sign_record(M(h, "sam"), at["top"], "I have read and understood this document")
    a = h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam", "rana"], why="  Not agreed\nyet ")
    h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam", "rana"])   # the same people: nothing happened
    h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam"], groups=["document-controller"])
    h.set_limit(M(h, "sam"), at["top"], CHANGE, people=["sam"])
    h.lift_limit(M(h, "sam"), at["top"], SEE, "Agreed")
    assert h.records.read(*at["top"].split("/")) == before and h.db.record_versions.count({"type": "Document"}) == versions
    signed = [s for s in h.signatures(M(h, "sam"), at["top"]) if s["by"] == "sam"]
    assert signed and all(s["current"] for s in signed) and a.why == "Not agreed yet"
    said = [(e["action"], {k: v for k, v in e["data"].items() if k != "ip"}) for e in h.db.events.find({"subject": at["top"], "action": {"$in": list(limits.EVENTS)}}, sort=[("seq", 1)])]
    on, then = {"people": ["sam", "rana"], "groups": []}, {"people": ["sam"], "groups": ["document-controller"]}
    assert said == [("limit.set", {"kind": SEE, **on, "why": "Not agreed yet"}), ("limit.changed", {"kind": SEE, **then, "was": on, "why": ""}),
                    ("limit.set", {"kind": CHANGE, "people": ["sam"], "groups": [], "why": ""}),
                    ("limit.lifted", {"kind": SEE, "people": [], "groups": [], "was": then, "why": "Agreed"})]


def test_an_older_version_put_back_brings_no_limit_and_a_change_keeps_it(yard):
    h, at = yard
    h.set_limit(M(h, "sam"), at["level 1"], SEE, people=["sam"])
    h.update_record(M(h, "sam"), at["level 1"], {"title": "Zephyr, renamed"})
    h.update_record(M(h, "sam"), at["level 1"], {"title": "Zephyr level 1"})
    assert "level 1" in kept(h, at, "jo") and h.limit_marks_problems() == []


def test_deleted_and_restored(yard):
    h, at = yard
    low, leaf_ = ref(doc(h, "sam", "Zephyr, to go", at["level 2"])), leaf(h, "Zephyr", at["level 2"])   # (a document is put aside by its state, a leaf by a mark)
    h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam", "rana"])
    for r in (low, leaf_, at["top"]):
        h.delete_record(M(h, "rana"), r, "not wanted")
    with pytest.raises(Denied):
        h.set_limit(M(h, "sam"), low, SEE, people=["sam"])
    h.set_limit(M(h, "sam"), at["level 1"], SEE, people=["sam", "rana"])   # while it is deleted
    jo = M(h, "jo")
    assert all(h.kept_from(jo, r) and not h.kept_from(M(h, "rana"), r) for r in (low, leaf_, at["top"]))
    for r in (low, leaf_, at["top"]):
        h.restore_record(M(h, "rana"), r)
        assert h.kept_from(jo, r)
    assert not {low, at["top"]} & sees(h, "jo") and {low, at["top"]} <= sees(h, "rana")
    assert h.limit_marks_problems() == []


# ------------------------------------------------------------------------------------------------ moved
def test_moved_it_leaves_the_limits_above_and_comes_under_the_others_with_its_own(yard):
    h, at = yard
    other = ref(folder(h, "sam", "Zephyr, the other", at["space"]))
    h.set_limit(M(h, "sam"), at["level 2"], SEE, people=["sam", "liam"])
    h.set_limit(M(h, "sam"), other, SEE, people=["sam", "jo"])
    h.set_limit(M(h, "sam"), at["level 6"], SEE, people=["sam", "liam", "jo"])
    assert {"level 4", "level 6"} <= kept(h, at, "jo") and not kept(h, at, "liam")
    h.place(M(h, "sam"), at["level 4"], other)
    low = {f"level {n}" for n in range(4, 8)} | {"deep"}
    assert kept(h, at, "liam") == low and kept(h, at, "jo") == {"level 2", "level 3"} and h.limit_marks_problems() == []
    assert h.db.records.get(at["level 6"])["limit_above"] == [other]
    h.place(M(h, "sam"), at["level 4"], at["level 1"])   # out of every limit but its own below it
    assert kept(h, at, "rana") == {"level 2", "level 3", "level 6", "level 7", "deep"} and h.limit_marks_problems() == []


def test_nothing_is_put_where_they_may_not_look(yard):
    h, at = yard
    h.set_limit(M(h, "rana"), at["level 1"], SEE, people=["rana"])
    mine = ref(folder(h, "sam", "Zephyr of Sam", at["space"]))
    said = set()
    for call in (lambda: h.place(M(h, "sam"), mine, at["level 1"]), lambda: h.update_record(M(h, "sam"), mine, {"owned_by": link(at["level 1"]), "parent": link(at["level 1"])}),
                 lambda: h.place(M(h, "sam"), mine, "DocumentFolder/none")):
        with pytest.raises(Denied) as e:
            call()
        said.add(words(e))
    assert len(said) == 1, said   # it does not say which of them is there
    for where in (at["level 1"], "DocumentFolder/none"):
        with pytest.raises(Denied) as e:
            doc(h, "sam", "Another", where)
        said.add(words(e))
    assert len(said) == 2, said


# ------------------------------------------------------------------------------------------------ who may change it
def test_a_limit_on_changing_is_on_that_record_alone(yard):
    h, at = yard
    h.set_limit(M(h, "sam"), at["level 1"], CHANGE, people=["sam"])
    rana, r = M(h, "rana"), at["level 1"]
    assert not any(h.may(rana, a, r) for a in ("edit", "move", "delete", "limit")) and h.may(rana, "view", r) and h.may(rana, "comment", r)
    assert h.may(rana, "edit", at["level 2"]) and h.may(M(h, "sam"), "edit", r) and not kept(h, at, "jo")
    assert h.those(rana, "edit", [h.records.read(*x.split("/")) for x in (r, at["level 2"])]) == {at["level 2"]}
    for call in (lambda: h.update_record(rana, r, {"title": "Mine"}), lambda: h.place(rana, r, at["level 7"]), lambda: h.delete_record(rana, r, "no"),
                 lambda: h.assign(rana, r, "rana"), lambda: h.set_limit(rana, r, SEE, people=["rana"]), lambda: h.lift_limit(rana, r, CHANGE)):
        with pytest.raises(Denied):
            call()
    assert h.records.read(*r.split("/"))["title"] == "Zephyr level 1"
    h.update_record(rana, at["level 2"], {"title": "Zephyr, changed"})   # nothing of what is under it
    doc(h, "rana", "One more", r)                                        # and something may be added to it
    raw = h.records.read(*r.split("/"))
    assert "limited to some people" in h.edit_refusal(rana, h.record_type("DocumentFolder"), r, raw) and h.edit_refusal(M(h, "sam"), h.record_type("DocumentFolder"), r, raw) is None
    h.update_record(NOVA, r, {"title": "Zephyr by a workflow"})
    h.update_record(M(h, "sam"), r, {"title": "Zephyr level 1"})
    h.lift_limit(M(h, "sam"), r, CHANGE)
    h.update_record(rana, r, {"title": "Zephyr by Rana"})


def test_a_draft_is_shown_to_who_may_change_the_record(yard):
    """Whoever a limit on changing keeps from a document that is being revised is shown the one in force, in a list and a search as on its page."""
    h, at = yard
    for r in (at["top"], at["deep"]):
        release_document(h, r)
        revise_document(h, r, "rana", title="What is not agreed yet")
    sam, both = M(h, "sam"), sorted([at["top"], at["deep"]])
    found = lambda who, text: sorted(ref(r) for r in h.search_records(M(h, who), "Document", text=text))   # noqa: E731
    assert found("sam", "agreed") == both == h.revising_refs(sam, "Document") and h.may_everywhere(sam, "edit", "Document")
    h.set_limit(M(h, "rana"), at["top"], CHANGE, people=["rana"])
    assert h.read_record(sam, at["top"])["title"] == "Zephyr at the top" and not h.may_everywhere(sam, "edit", "Document")
    assert found("sam", "agreed") == h.revising_refs(sam, "Document") == [at["deep"]] and list(h.faces(sam, ["Document"])) == [at["top"]]
    assert h.count_records(sam, "Document", text="agreed") == 1 and h.count_records(M(h, "rana"), "Document", text="agreed") == 2
    assert found("sam", "Zephyr") == [at["top"]] and found("rana", "agreed") == h.revising_refs(M(h, "rana"), "Document") == both
    assert h.may_everywhere(sam, "view", "Document")   # it says nothing of who reads it


def test_no_move_of_it_is_offered_to_who_may_not_change_it(yard):
    h, at = yard
    said = lambda who: [o["why"] or "" for o in h.move_options(M(h, who), h.record_type("Document"), at["top"], h.records.read(*at["top"].split("/")))]   # noqa: E731
    assert "" in said("sam")
    h.set_limit(M(h, "rana"), at["top"], CHANGE, people=["rana"])
    assert "" not in said("sam") and any("may not move this controlled document: who may change it is limited" in x for x in said("sam"))


def test_a_deleted_one_is_restored_by_who_may_change_it(yard):
    h, at = yard
    h.set_limit(M(h, "sam"), at["top"], CHANGE, people=["sam", "amara"])
    assert "limited to some people" in h.delete_refusal(M(h, "rana"), at["top"]) and h.delete_refusal(M(h, "amara"), at["top"]) is None
    h.delete_record(M(h, "amara"), at["top"], "no")
    assert "limited to some people" in h.restore_refusal(M(h, "rana"), at["top"]) and h.restore_refusal(M(h, "amara"), at["top"]) is None
    with pytest.raises(Denied):
        h.restore_record(M(h, "rana"), at["top"])
    h.restore_record(M(h, "amara"), at["top"])


# ------------------------------------------------------------------------------------------------ why, and what a page says of it
def test_the_steps_say_which_limit(yard):
    h, at = yard
    h.set_limit(M(h, "sam"), at["level 2"], SEE, people=["sam", "liam"])
    h.set_limit(M(h, "sam"), at["level 5"], SEE, people=["sam"])
    h.set_limit(M(h, "sam"), at["deep"], SEE, people=["sam", "jo"])
    h.set_limit(M(h, "sam"), at["deep"], CHANGE, people=["sam"])
    on = lambda who, act="view", r="deep": [(s.of, s.ok) for s in h.may(M(h, who), act, at[r], every=True).steps if s.rule == permissions.LIMIT]   # noqa: E731
    assert on("jo") == [(at["deep"], True), (at["level 5"], False), (at["level 2"], False)] and on("sam", r="top") == []
    assert on("liam") == [(at["deep"], False), (at["level 5"], False), (at["level 2"], True)] and on("liam", r="level 3") == [(at["level 2"], True)]
    assert h.may(M(h, "jo"), "view", at["deep"]).stopped == permissions.Step(permissions.LIMIT, False, at["level 5"])
    assert h.may(M(h, "jo"), "edit", at["deep"], every=True).steps[-1] == permissions.Step(permissions.CHANGE_LIMIT, False, at["deep"])
    assert permissions.CHANGE_LIMIT not in [s.rule for s in h.may(M(h, "jo"), "comment", at["deep"], every=True).steps]
    assert h.reach(M(h, "jo")).kept_by(at["deep"]) == "limit" and h.reach(M(h, "jo")).kept_by(at["top"]) is None
    steps = h.may(M(h, "sam"), "limit", at["deep"], every=True).steps
    assert all(s.ok for s in steps) and [s.act for s in steps if s.rule == permissions.LIST] == ["limit", "edit", "view"]


def test_what_a_page_is_told(yard, monkeypatch):
    h, at = yard
    assert h.limits_told(M(h, "jo"), at["deep"]) == limits.Told() and h.limits_told(M(h, "sam"), at["deep"]).may
    low = h.set_limit(M(h, "sam"), at["deep"], SEE, people=["sam", "jo"], groups=["document-controller"], why="A draft")
    h.set_limit(M(h, "sam"), at["deep"], CHANGE, people=["sam"])
    up = h.set_limit(M(h, "sam"), at["level 3"], SEE, people=["sam", "jo", "liam", "rana"])
    told = h.limits_told(M(h, "jo"), at["deep"])
    assert told.see == low and told.above == (up,) and told.above_unnamed == 0 and not told.may and told.limited and told.change.people == ("sam",)
    assert told.people == {"sam", "jo", "rana"}   # (Amara is on one of them, and Liam on the other)
    assert h.limits_told(M(h, "rana"), at["level 5"]).see is None and h.limits_told(M(h, "rana"), at["level 5"]).above == (up,)
    may = h.may
    monkeypatch.setattr(h, "may", lambda m, a, w, **kw: permissions.Answer((permissions.Step(permissions.LIST, False),))
                        if a == "view" and m["id"] == "jo" and permissions.about(w)[0] == "DocumentFolder" else may(m, a, w, **kw))
    told = h.limits_told(M(h, "jo"), at["deep"])   # it is on something of a type that is closed to them
    assert told.above == () and told.above_unnamed == 1 and told.limited
    recs = [h.records.read(*at[n].split("/")) for n in ("deep", "level 2", "level 5", "top")]
    assert h.limits_told_of(M(h, "sam"), recs) == {at["deep"]: at["deep"], at["level 2"]: "", at["level 5"]: at["level 3"], at["top"]: ""}
    for r in (at["deep"], "Document/none"):
        with pytest.raises((Denied, NotFound)):
            h.limits_told(M(h, "amara"), r)


def test_who_loses_it_and_who_gains_it_before_it_is_saved(yard):
    h, at = yard
    name = lambda *ids: sorted(M(h, x)["name"] for x in ids)   # noqa: E731
    everybody = [m["id"] for m in h.members("person") if m["status"] == "active" and h.may(m, "view", at["top"])]
    said = h.newly_kept_out(M(h, "sam"), at["top"], SEE, people=["sam", "jo"])
    assert said["loses"] == name(*(x for x in everybody if x not in ("sam", "jo"))) and said["gains"] == [] and not limits.in_use(h)
    h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam", "jo"])
    said = h.newly_kept_out(M(h, "sam"), at["top"], SEE, people=["sam", "rana"])
    assert (said["loses"], said["gains"]) == (name("jo"), name("rana"))
    said = h.newly_kept_out(M(h, "sam"), at["top"], SEE)   # lifted
    assert said["gains"] == name(*(x for x in everybody if x not in ("sam", "jo"))) and said["loses"] == []
    h.lift_limit(M(h, "sam"), at["top"], SEE)
    assert set(h.newly_kept_out(M(h, "sam"), at["top"], CHANGE, people=["sam"])["loses"]) >= set(name("rana", "amara"))
    with pytest.raises(Denied):
        h.newly_kept_out(M(h, "jo"), at["top"], SEE, people=["jo"])


# ------------------------------------------------------------------------------------------------ nobody left on one
def test_the_owner_opens_only_what_nobody_on_it_can(yard):
    h, at = yard
    owner = next(m for m in h.organization_owners())
    assert owner["id"] == "rana"
    h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam", "liam"], why="A draft")
    h.set_limit(M(h, "sam"), at["level 7"], SEE, people=["sam"])
    assert h.stuck_limits(owner) == [] and at["top"] not in sees(h, "rana")
    with pytest.raises(Denied):
        h.open_limit(owner, at["top"], SEE, "rana", "I want to look")
    h.set_status(owner, "sam", "disabled", stop="all")
    stuck, = h.stuck_limits(owner)   # (Liam can still open the other)
    assert (stuck.limit.on, stuck.label, stuck.key, stuck.limit.by) == (at["level 7"], h.record_type("DocumentFolder").label.lower(), h.key_of(at["level 7"]), "sam")
    assert "Zephyr" not in repr(stuck) and M(h, "sam")["name"] in stuck.was
    h.set_status(owner, "liam", "disabled")
    assert {s.limit.on for s in h.stuck_limits(owner)} == {at["top"], at["level 7"]}
    amara = M(h, "amara")
    assert h.stuck_limits(amara) == []   # a policy owner is not the owner
    for me, r, who, why, err in ((amara, "top", "amara", "Sam left", Denied), (owner, "top", "rana", " ", Invalid), (owner, "top", "sam", "Sam left", Invalid),
                                 (owner, "deep", "rana", "Sam left", Denied)):
        with pytest.raises(err):
            h.open_limit(me, at[r], SEE, who, why)
    got = h.open_limit(owner, at["top"], SEE, "jo", "Sam and Liam left")
    assert set(got.people) == {"sam", "liam", "jo"} and at["top"] in sees(h, "jo") and at["top"] not in sees(h, "rana")
    e = h.db.events.find_one({"action": "limit.opened", "subject": at["top"]})
    assert (e["actor"], e["data"]["person"], e["data"]["why"], e["data"]["kind"]) == ("rana", "jo", "Sam and Liam left", SEE)
    told = next(iter(notices_told(h, {"kind": "notice", "assignee": "amara", "cause": e["seq"]})), None)
    assert h.key_of(at["top"]) in told["output"]["summary"] and "Zephyr" not in json.dumps(told, default=str)
    with pytest.raises(Denied):   # it is not stuck any more
        h.open_limit(owner, at["top"], SEE, "rana", "Me too")
    assert h.limit_marks_problems() == []


# ------------------------------------------------------------------------------------------------ kept right
def test_verify_finds_a_mark_and_a_limit_that_somebody_changed_by_hand(yard):
    h, at = yard
    h.set_limit(M(h, "sam"), at["level 2"], SEE, people=["sam"])
    assert h.limit_marks_problems() == []
    h.db.records.update({"_id": at["deep"]}, {"$unset": {"limit": ""}})
    bad, = h.limit_marks_problems()
    assert at["deep"] in bad
    assert limits.give(h) == 1 and h.limit_marks_problems() == []
    h.db.records.update({"_id": at["deep"]}, {"$unset": {"limit": ""}})
    h.db.set_setting("records_limited", "as an older Nova kept them")
    h._scopes_ready()   # as it opens
    assert h.limit_marks_problems() == []
    h.db.records.update({"_id": at["level 2"]}, {"$set": {"limits.see.people": ["sam", "jo"]}})
    bad, = h.limit_marks_problems()
    assert at["level 2"] in bad and "track" in bad


def test_a_record_that_becomes_another_keeps_its_limit(yard):
    """Its kind is changed, or its type gets another id: its limit goes with it, and holds for what is under it."""
    h, at = yard
    old, sam, jo = leaf(h, "Zephyr", at["space"]), M(h, "sam"), M(h, "jo")
    under = leaf(h, "Under", at["space"], old)
    h.set_limit(sam, old, SEE, people=["sam"])
    h.set_limit(sam, old, CHANGE, people=["sam"])
    h.set_limit(sam, under, SEE, people=["sam", "jo"])
    data = {k: v for k, v in h.records.read(*old.split("/")).items() if k not in ("resourceType", "id", "meta")}
    h.convert_record(NOVA, old, "Bract", data)
    new = f"Bract/{old.partition('/')[2]}"
    row = h.db.records.get(new)
    assert row["limit"] == new and {k: v["people"] for k, v in row["limits"].items()} == {SEE: ["sam"], CHANGE: ["sam"]}
    assert h.db.records.get(under)["limit_above"] == [new] and h.kept_from(jo, new) and h.kept_from(jo, under) and not h.kept_from(sam, under)
    assert not h.db.records.exists({"limit": old}) and h.limit_marks_problems() == []
    twig = {"to": "Twig", "type": "Leaf"}
    with h.db:   # its type gets another id
        limits.renamed(h, {under: f"Twig/{under.partition('/')[2]}"})
        assert h.db.records.exists({"limit": f"Twig/{under.partition('/')[2]}"}) and twig
        limits.give(h)
    assert h.limit_marks_problems() == []


def test_a_type_that_says_otherwise_what_its_records_are_kept_under(yard):
    """A field that only named a record says from now on what owns it: the limits on that hold, from the change on."""
    h, at = yard
    chit = {"id": "Chit", "label": "Chit", "plural": "Chits", "key": "CHT", "scheme": "documents", "title": "{name}"}
    name, owner = {"name": "name", "required": True}, {"name": "owned_by", "label": "Kept in"}
    in_force(h, {**chit, "field": [name, {**owner, "type": "reference", "target": ["Leaf"]}]})
    up = leaf(h, "Up", at["space"])
    r = ref(h.create_record(M(h, "sam"), "Chit", {"name": "Zephyr", "owned_by": link(up)}))
    h.set_limit(M(h, "sam"), up, SEE, people=["sam"])
    assert not h.kept_from(M(h, "jo"), r)
    in_force(h, {**chit, "owner": ["Leaf"], "field": [name, owner]})
    assert h.kept_from(M(h, "jo"), r) and h.search_records(M(h, "jo"), "Chit") == [] and h.limit_marks_problems() == []


def test_a_list_asks_the_database_once_whatever_is_limited(yard):
    """No row by itself: with limits on half of what is listed, a page asks a few questions more than with none, however long it is: one of these
    for all that the rows refer to."""
    h, at = yard
    docs = [ref(doc(h, "sam", f"Zephyr {n}", at["level 1"])) for n in range(12)]

    def reads(limit: int) -> int:
        n, coll = [0], type(h.db.records)
        with pytest.MonkeyPatch.context() as mp, h.definitions_read_once():
            h.read_as(M(h, "jo"))
            for name in ("find", "get", "get_many", "distinct"):
                was = getattr(coll, name)
                mp.setattr(coll, name, lambda self, *a, _was=was, **k: (n.__setitem__(0, n[0] + (self.name == "records")), _was(self, *a, **k))[1])
            assert len(h.search_records(M(h, "jo"), "Document", limit=limit)) == limit
        return n[0]
    few, many = reads(3), reads(12)
    for r in docs[::2]:
        h.set_limit(M(h, "sam"), r, SEE, people=["sam", "jo"])
    more = reads(3) - few
    assert 0 < more == reads(12) - many <= 7, (few, many, reads(3), reads(12))


# ------------------------------------------------------------------------------------------------ the groups on one
def test_a_group_on_a_limit_that_keeps_the_giver_out_waits_for_a_second_policy_owner(yard):
    h, at = yard
    h.authz.delete([("group:document-author", "member", "member:rana")])
    rana = M(h, "rana")
    assert "document-author" not in [*rana["roles"], *h.beyond_roles(rana)]
    h.set_limit(M(h, "sam"), at["level 2"], SEE, people=["sam"], groups=["document-author"])
    assert "document-author" in h.beyond_roles(rana) and "document-author" not in h.beyond_roles(M(h, "sam"))
    h.set_roles(rana, "jo", [*M(h, "jo")["roles"], "document-author"])
    assert h.role_request("jo") and "document-author" not in M(h, "jo")["roles"] and at["deep"] not in sees(h, "jo")
    h.set_limit(M(h, "sam"), at["level 2"], SEE, people=["sam", "rana"], groups=["document-author"])
    assert "document-author" not in h.beyond_roles(rana)
    h.set_limit(M(h, "sam"), at["top"], CHANGE, people=["sam"], groups=["document-author"])   # who may change it, too
    assert "document-author" in h.beyond_roles(rana)
    h.lift_limit(M(h, "sam"), at["top"], CHANGE)
    assert "document-author" not in h.beyond_roles(rana)


def asked_of_limits(mp) -> list:
    """From now on: each time something is looked up to answer for limits, whether there is any, what a row says or what one is kept under."""
    asked = []
    for where, name in ((limits, "_any_of"), (limits, "_row"), (Reach, "_limits_of")):
        mp.setattr(where, name, lambda *a, _was=getattr(where, name), _name=name: (asked.append((_name, *a[1:])), _was(*a))[1])
    return asked


def test_where_nobody_ever_set_a_limit_nothing_is_asked_of_any(yard):
    """Neither by who reads nor by who writes; from the first one on they are looked for."""
    h, at = yard
    sam, jo = M(h, "sam"), M(h, "jo")
    with pytest.MonkeyPatch.context() as mp:
        asked = asked_of_limits(mp)
        assert h.read_record(jo, at["top"]) and h.search_records(jo, "Document") and h.count_records(jo, "Document") and h.may(sam, "edit", at["top"]) and asked == []
        mp.setattr(h, "resolve_record", lambda up: pytest.fail(f"it read {up}"))
        assert h._shut_to(sam, h.record_type("Document"), h.records.read(*at["deep"].split("/"))) is None
        mp.undo()
        asked = asked_of_limits(mp)
        doc(h, "sam", "Zephyr beside it", at["level 1"])
        h.update_record(sam, at["top"], {"title": "Zephyr at the very top"})
        assert h.those(sam, "edit", h.records.search("Document", limit=None))
        assert asked == []
        h.set_limit(sam, at["top"], SEE, people=["sam"])
        assert h.kept_from(jo, at["top"]) and asked


def test_where_nobody_ever_set_a_limit_a_change_of_groups_asks_for_none(yard):
    """Neither who may give a group, nor what somebody who leaves one could open, looks for limits; from the first one on both do."""
    h, at = yard
    asked, find = [], type(h.db.records).find

    def seen(self, flt=None, *a, **k):
        if any(str(f).startswith("limits.") for f in flt or {}):
            asked.append(flt)
        return find(self, flt, *a, **k)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(type(h.db.records), "find", seen)
        h.beyond_roles(M(h, "sam"))
        h.left_groups(M(h, "sam"), "jo", ["document-author"])
        assert asked == []
        h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam"])
        asked.clear()
        h.beyond_roles(M(h, "sam"))
        assert len(asked) == 2
        h.left_groups(M(h, "sam"), "jo", ["document-author"])
        assert len(asked) == 4


def test_a_limit_that_came_by_another_way_is_found_as_nova_opens(yard):
    h, at = yard
    h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam"])
    h.db.set_setting(limits.EVER, False)
    h.__dict__.pop("_limit_set", None)
    h._defs_reset()
    assert "says no" in h.limit_marks_problems()[0]
    h._scopes_ready()   # as it opens
    assert h.limit_marks_problems() == []
    assert h.db.get_setting(limits.EVER) is True and h.kept_from(M(h, "jo"), at["top"])
    h.lift_limit(M(h, "sam"), at["top"], SEE)
    h._scopes_ready()
    assert h.db.get_setting(limits.EVER) is True and not h.kept_from(M(h, "jo"), at["top"])


def test_many_records_are_not_asked_one_by_one_once_every_limit_is_lifted(yard):
    h, at = yard
    h.set_limit(M(h, "sam"), at["top"], SEE, people=["sam"])
    h.lift_limit(M(h, "sam"), at["top"], SEE)
    with pytest.MonkeyPatch.context() as mp:
        asked, reach = asked_of_limits(mp), h.reach(M(h, "jo"))
        assert not any(reach.keeps_from(r) or reach.change_kept_from(r) for r in at.values())
        assert len({a for a in asked if a[0] == "_limits_of"}) == 1 and len({*asked}) == 3, asked   # one row, and one look for each kind


def test_one_record_is_opened_without_reading_every_limit_the_member_is_on(yard):
    """What its own row says is all that is asked: neither whether anything else is limited, nor what else they may open."""
    h, at = yard
    h.set_limit(M(h, "sam"), at["level 1"], SEE, people=["sam", "jo"])
    h.set_limit(M(h, "sam"), at["deep"], SEE, people=["sam"])
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(limits, "open_to", lambda *a: pytest.fail("it read them all"))
        assert h.read_record(M(h, "sam"), at["deep"])
        mp.setattr(limits, "_any_of", lambda *a: pytest.fail("it looked whether anything is limited"))
        assert h.may(M(h, "jo"), "view", at["level 1"]) and h.may(M(h, "sam"), "edit", at["top"]) and h.kept_from(M(h, "jo"), at["deep"])


def test_novas_own_automation_is_kept_from_nothing(yard):
    h, at = yard
    h.set_limit(M(h, "sam"), at["deep"], SEE, people=["sam"])
    assert at["deep"] in {ref(r) for r in h.search_records(NOVA, "Document", limit=None)} and h.reach_filter(NOVA, ["Document"]) is None
    assert not h.kept_from(NOVA, at["deep"]) and h.count_records(NOVA, "Document") == h.count_records(M(h, "sam"), "Document")
