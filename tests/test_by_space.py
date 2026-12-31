"""Each space has its own permission specification (#682, ``nova/permission_lines.py``): one person, one type of record and two spaces give
two answers, the same ones wherever they ask. The yard follows Standard, where Rana and Sam read quotes and Jo does not; the shed follows
one in which Jo has them and nobody else does (all invented)."""
import json
import re

import pytest

import specs
from conftest import M, say_line, snapshot_onto
from dmstree import doc, folder, in_force, link, ref, release_document, revise_document
from nova import acting, actions, approved, export, importer, mcp, schema, store, views
from nova import permission_lines as lines
from nova import specifications
from nova.access_edit import ACTIONS
from nova.hub import Denied, HubError, Invalid, MoveAsks
from test_module_added_pages import _get
from test_kept_in_a_place import QUOTE, WORDS, everything, places, words  # noqa: F401 - places is a fixture
from test_web import call, server, token  # noqa: F401 - server is a fixture

DESK = ["workshop-front-desk"]   # Jo's group
NOVA = {"id": "hub", "kind": "automation", "name": "Nova"}


def specification(h, name: str, **types) -> str:
    """A permission specification beside Standard, in force: it says what Standard says, but for the types given."""
    rest = [{**x, "types": [t for t in x["types"] if t not in types]} for x in specifications.says(h, lines.STANDARD)["lines"]]
    own = [{"types": [t], "comment": "view", "limit": [], **said} for t, said in types.items() if said]
    r, = approved.put(h, [(lines.TYPE, name.lower().replace(" ", "-"), {"name": name, **lines.standard_link(h),
                                                               "lines": [{k: v for k, v in x.items() if k != "lists"} for x in rest if x["types"]] + own})])
    with h._definitions_change():   # (as an approval of one ends)
        pass
    return r


def space(h, name: str, by: str) -> str:
    """A space that follows ``by``. Nova makes it: nobody is shown one but Standard yet, so nobody names it."""
    from specs import picking   # (here: ``specs`` imports tests that import this)
    return ref(h.create_record(NOVA, "Space", {**h.space_defaults("Space"), **picking(h, {"permission_specification": {"reference": by}}), "name": name}))


def all_of(groups: list[str]) -> dict:
    return {a: groups for a in ACTIONS}


@pytest.fixture
def two(places):  # noqa: F811
    """``(hub, the yard, the shed)``, each a space with a folder in it."""
    h, at = places
    shed = snapshot_onto(h, "by-space-two", _shed)
    assert h.may_read(M(h, "jo"), "Quote") and h.may_read(M(h, "sam"), "Quote")   # each somewhere
    return h, at["space"], shed


def _shed(h):
    by = specification(h, "Shed", Quote=all_of(DESK))
    shed = space(h, "The shed", by)
    folder(h, "sam", "Plans of the shed", shed)
    return shed


def joins(h, who: str, groups: list[str]) -> None:
    h.set_roles(M(h, "rana"), who, [*M(h, who)["roles"], *groups])
    if h.role_request(who):   # whoever reaches further than they did waits for a second policy owner
        h.approve_roles(M(h, "amara"), who)


def quote(h, who: str, at: str, said: str) -> str:
    return ref(h.create_record(M(h, who), "Quote", {"title": said, "owned_by": link(at)}))


def below(h, at: str) -> str:
    return next(f"DocumentFolder/{r['id']}" for r in h.records.search("DocumentFolder", limit=None) if (r["owned_by"] or {}).get("reference") == at)


# ------------------------------------------------------------------------------------------------ two answers
def test_one_person_one_type_two_spaces_two_answers(two):
    h, yard, shed = two
    there, here = quote(h, "sam", yard, "Zephyr in the yard"), quote(h, "jo", shed, "Zephyr in the shed")
    assert h.create_record(M(h, "jo"), "Quote", {"title": "Zephyr below", "owned_by": link(below(h, shed))})   # at every level
    for who, theirs, not_theirs in (("jo", here, there), ("sam", there, here), ("rana", there, here)):
        me = M(h, who)
        assert h.may(me, "view", theirs) and not any(h.may(me, a, not_theirs) for a in (*ACTIONS, "comment")), who
        got = [f"Quote/{r['id']}" for r in h.search_records(me, "Quote")]
        assert theirs in got and not_theirs not in got and h.count_records(me, "Quote") == len(got) == (2 if who == "jo" else 1), who
        assert [f"Quote/{r['id']}" for r in h.search_records(me, None, text="Zephyr") if r["resourceType"] == "Quote"] == got, who
        with pytest.raises(Denied):
            h.read_record(me, not_theirs)
    for who, at in (("jo", yard), ("sam", shed), ("sam", below(h, shed))):   # and makes one only where its own list lets them
        with pytest.raises(Denied):
            quote(h, who, at, "Another")
    assert not h.may(M(h, "sam"), "create", "Quote", at=shed) and h.may(M(h, "sam"), "create", "Quote", at=yard)
    assert h.may(M(h, "jo"), "edit", here) and not h.may(M(h, "sam"), "edit", here)
    h.update_record(M(h, "jo"), here, {"title": "Zephyr, again"})
    for write in (lambda: h.update_record(M(h, "sam"), here, {"title": "Mine"}), lambda: h.move_record(M(h, "sam"), here, "sent"),
                  lambda: h.delete_record(M(h, "sam"), here, "not wanted")):
        with pytest.raises(Denied):
            write()
    h.move_record(M(h, "jo"), here, "sent")
    assert h.records.read(*here.split("/"))["status"] == "sent"


@pytest.mark.parametrize("who, writes, at", [("jo", "sam", 1), ("rana", "jo", 2)])
def test_a_place_says_nothing_of_what_its_own_lists_keep_from_somebody_who_reads_the_type_elsewhere(two, server, who, writes, at):  # noqa: F811
    """Everything there is to ask about the place, before the record is there and after."""
    h, place = two[0], two[at]
    before = everything(h, server, who, place)
    kept = quote(h, writes, place, f"{WORDS} space")
    key, after = h.key_of(kept), everything(h, server, who, place)
    told = {asked: [x for x in (WORDS, key, kept, kept.split("/")[1]) if x in got and x not in asked and x.split()[0] not in asked]
            for asked, (_, got) in after.items()}
    audits = {"/api/events": [kept, kept.split("/")[1]]} if h.is_policy_owner(M(h, who)) else {}   # that something happened, and nothing it says
    assert {asked: x for asked, x in told.items() if x} == audits
    plain = lambda asked, got: (got[0], words(got[1])) if asked.startswith(("page", "/records", "/search")) else got  # noqa: E731
    assert {a: (plain(a, before[a]), plain(a, after[a])) for a in before if plain(a, before[a]) != plain(a, after[a]) and "/events" not in a} == {}
    page = call(server, "GET", f"/records/{place}", token(h, writes))[1]   # who reads it there is told of it
    assert f"{WORDS} space" in page and key in page


def test_numbers_views_exports_tools_and_a_chat_say_the_same(two):
    h, yard, shed = two
    for n in range(3):
        quote(h, "sam", yard, f"Yard {n}")
    quote(h, "jo", shed, "Shed 0")
    for who, n in (("sam", 3), ("rana", 3), ("jo", 1)):
        me = M(h, who)
        w, wrong = views.widget({"source": "records", "type": "Quote", "kind": "count"}, 0)
        c, bad = views.widget({"source": "records", "type": "Quote", "kind": "chart", "group_by": "status"}, 1)
        t, worse = views.widget({"source": "records", "type": "Quote", "kind": "table"}, 2)
        assert not wrong and not bad and not worse
        got = views.compute(h, me, views.View(id="t", title="T", widgets=[w, c, t]))
        assert (got[0]["total"], sum(got[1]["counts"].values()), len(got[2]["rows"])) == (n, n, n), who
        assert export.records_list(h, me, "Quote", "csv").count == n
        for chat in (False, True):
            with acting.acting_for(h, me, "a-chat") if chat else _plain(me) as asks:
                said = json.dumps(mcp.call_tool(h, "core", asks, "query_records", {"query": "type = Quote"}))
                assert sum(f"Yard {i}" in said for i in range(3)) + ("Shed 0" in said) == n, (who, chat)


def test_an_export_of_all_there_is_says_how_many_a_space_s_own_lists_keep_from_its_reader_and_nothing_of_what_a_limit_keeps(two):
    h, yard, shed = two
    kept = [quote(h, "sam", yard, f"Yard {n}") for n in range(3)][0]
    for n in range(2):
        quote(h, "jo", shed, f"Shed {n}")
    rana, why = M(h, "rana"), "outside what you may reach"
    for left in (3, 2):   # all three of the yard, then two of them and a limit on the third
        made = export.records_list(h, rana, "Quote", "csv", every=True)
        files, manifest = export.everything(h, rana)
        said = b"".join([made.body, *files.values()]).decode()
        assert (made.count, made.left_out) == (left, 2) and "Shed" not in made.body.decode() and ("Yard 0" in said) == (left == 3)
        assert not re.search(r"Shed \d", said) and {o["type"]: o["count"] for o in manifest["output"]}["Quote"] == left
        assert [x for x in manifest["left_out"] if x["type"] == "Quote"] == [{"type": "Quote", "count": 2, "reason": why}]
        h.write_limit(NOVA, kept, "see", ["sam"], [], "Not for everybody")


class _plain:
    def __init__(self, me):
        self.me = me

    def __enter__(self):
        return self.me

    def __exit__(self, *exc):
        return False


def test_a_policy_owner_who_reads_the_type_nowhere_is_shown_none_of_it(two):
    h, yard, shed = two
    kept, amara = quote(h, "jo", shed, "Zephyr in the shed"), M(h, "amara")
    assert h.is_policy_owner(amara) and h.may_read(amara, "Quote") and not h.may(amara, "view", kept)
    page = json.dumps(h.verify()) + json.dumps(h.search_records(amara, None, text="Zephyr"))
    assert "Zephyr" not in page


def views_of(h, who: str) -> dict:
    """What the member is given of the views the two spaces have: which are listed, which they read, which are a space's tabs for them."""
    me, all_ = M(h, who), {f"View/{r['id']}": schema.ref_of(r["space"]) for r in h.records.search("View", limit=None) if r.get("space")}
    listed = {f"View/{r['id']}" for r in h.search_records(me, "View", limit=None)} & set(all_)
    assert {f"View/{r['id']}" for r in h.search_records(me, text="what there", limit=None)} & set(all_) == listed
    assert {v for v in all_ if h.may(me, "view", v)} == listed, who
    assert {v for v, at in all_.items() if v.split("/")[1] in [x.id for x in h.views_of_space(me, at)]} == listed, who
    return {all_[v] for v in listed}


def test_the_views_of_a_space_are_for_who_sees_the_space_by_its_own_lists(places):  # noqa: F811
    h, at = places
    yard, rana = at["space"], M(h, "rana")
    line = h.scheme_lists(h.lists_or_none("Space"))
    attic = space(h, "The attic", specification(h, "Attic", Space={**line, "view": ["workshop-billing"]}))
    for of in (yard, attic):
        assert h.create_record(rana, "View", {"name": "What there is", "space": link(of), "widgets": [{"title": "Documents", "kind": "table", "type": "Document", "columns": ["title"]}]})
    assert views_of(h, "sam") == views_of(h, "rana") == {yard, attic} and views_of(h, "jo") == {yard}
    say_line(h, "Space", view=[g for g in line["view"] if g != "everyone"])   # and the other way round: only one of their own lets everybody see
    specification(h, "Open", Space={**line, "view": ["everyone"]})
    loft = space(h, "The loft", f"{lines.TYPE}/open")
    assert h.create_record(rana, "View", {"name": "What there is", "space": link(loft), "widgets": [{"title": "Documents", "kind": "table", "type": "Document", "columns": ["title"]}]})
    assert views_of(h, "rana") == {yard, attic, loft} and views_of(h, "jo") == {loft}


def test_who_changes_a_view_goes_by_the_space_it_is_of_and_one_of_the_organization_by_standard(places):  # noqa: F811
    h, at = places
    rest, jo = h.scheme_lists(h.lists_or_none("Space")), M(h, "jo")
    shed = space(h, "The shed", specification(h, "Shed", Space={**rest, "edit": DESK}))
    said = {"name": "What there is", "widgets": [{"title": "Documents", "kind": "table", "type": "Document", "columns": ["title"]}]}
    for who, there, may in (("jo", shed, True), ("jo", at["space"], False), ("jo", None, False), ("rana", at["space"], True), ("rana", shed, False), ("rana", None, True)):
        assert (h.view_change_refusal(M(h, who), there, "create") is None) == may, (who, there)
    kept = ref(h.create_record(jo, "View", {**said, "space": link(shed)}))
    assert h.lists_for("View", kept) == h.lists_for("View")   # a specification says nothing of views
    assert h.may(jo, "edit", kept) and h.may(jo, "delete", kept) and not h.may(M(h, "rana"), "edit", kept)
    for data in (said, {**said, "space": link(at["space"])}):
        with pytest.raises(Denied):
            h.create_record(jo, "View", data)


def test_the_records_of_a_type_that_is_retired_go_by_their_space_s_own_as_before(two):
    h, yard, shed = two
    kept = [quote(h, "sam", yard, "Zephyr in the yard"), quote(h, "jo", shed, "Zephyr in the shed"), quote(h, "jo", below(h, shed), "Zephyr below")]
    seen = lambda: {(m["id"], r): (bool(h.may(m, "view", r)), r in {f"{x['resourceType']}/{x['id']}" for x in h.search_records(m, text="Zephyr", limit=None)})  # noqa: E731
                    for m in h.members() for r in kept}
    before = seen()
    assert before["jo", kept[0]] == before["sam", kept[2]] == (False, False) and before["jo", kept[2]] == before["sam", kept[0]] == (True, True)
    h.retire(M(h, "rana"), "type", "Quote", "not used any more")
    h.approve_retirement(M(h, "amara"), "type", "Quote")
    assert h.record_type("Quote") is None and seen() == before


def test_what_is_kept_in_a_space_of_another_type_goes_by_the_one_it_names_and_by_no_list_of_people(places):  # noqa: F811
    """A type of space needs no field that says who is in it: each space names its permission specification, and is limited as any record is."""
    h, _ = places
    in_force(h, {"id": "Room", "key": "RM", "label": "Room", "plural": "Rooms", "scheme": "documents", "title": "{name}", "space": True,
                 "field": [{"name": "name", "required": True}, {"name": "goes_by", "type": "reference", "target": [lines.TYPE], "required": True}]})
    in_force(h, {"id": "Loan", "key": "LN", "label": "Loan", "plural": "Loans", "scheme": "workshop-billing", "title": "{title}", "owner": ["Room"],
                 "field": [{"name": "title", "required": True}, {"name": "owned_by", "label": "Kept in"}]})
    assert h.record_type("Room").members is None
    own = specification(h, "Shed", Loan=all_of(DESK))
    usual, other = (ref(h.create_record(NOVA, "Room", {"name": n, "goes_by": {"reference": by}})) for n, by in (("The loft", lines.STANDARD), ("The shed", own)))
    there, here = (ref(h.create_record(NOVA, "Loan", {"title": n, "owned_by": link(at)})) for n, at in (("A ladder", usual), ("A saw", other)))
    seen = lambda who: ({r for r in (there, here) if h.may(M(h, who), "view", r)}, {ref(r) for r in h.search_records(M(h, who), "Loan")})   # noqa: E731
    assert seen("jo") == ({here}, {here}) and seen("rana") == ({there}, {there})
    assert all(h.may(M(h, who), "view", at) for who in ("jo", "rana") for at in (usual, other))
    h.write_limit(NOVA, other, "see", ["sam"], [], "Not for everybody")
    assert seen("jo") == (set(), set()) and seen("rana") == ({there}, {there}) and not h.may(M(h, "jo"), "view", other)


# ------------------------------------------------------------------------------------------------ moving, and in no space
def test_a_record_follows_the_space_it_is_moved_to_at_once(two):
    """Whoever moves it may make one there; those who read it are those of the new space's lists, and of nothing older."""
    h, yard, shed = two
    kept = quote(h, "sam", yard, "Zephyr moves")
    def move(to):
        with pytest.raises(MoveAsks) as asks:
            h.update_record(M(h, "sam"), kept, {"owned_by": link(to)})
        h.update_record(M(h, "sam"), kept, {"owned_by": link(to)}, agreed=asks.value.ask["mark"])
    with pytest.raises(Denied):   # Sam may not make a quote in the shed, and is not asked
        h.update_record(M(h, "sam"), kept, {"owned_by": link(shed)})
    assert h.direct_owner(h.records.read(*kept.split("/"))) == yard
    joins(h, "sam", DESK)
    move(shed)
    assert h.may(M(h, "jo"), "view", kept) and not h.may(M(h, "rana"), "view", kept) and not h.search_records(M(h, "rana"), "Quote")
    move(yard)
    assert not h.may(M(h, "jo"), "view", kept) and h.may(M(h, "rana"), "view", kept) and not h.search_records(M(h, "jo"), "Quote")


def test_a_folder_that_moves_takes_what_is_in_it_along(two):
    h, yard, shed = two
    inside = below(h, yard)
    kept = quote(h, "sam", inside, "Zephyr goes along")
    assert not h.may(M(h, "jo"), "view", kept)
    joins(h, "sam", DESK)
    with pytest.raises(MoveAsks) as asks:
        h.place(M(h, "sam"), inside, shed)
    h.place(M(h, "sam"), inside, shed, agreed=asks.value.ask["mark"])
    assert h.may(M(h, "jo"), "view", kept) and not h.may(M(h, "rana"), "view", kept)


def test_whoever_may_not_make_what_a_folder_holds_there_does_not_move_it_there(two):
    h, yard, shed = two
    inside = below(h, yard)
    quote(h, "sam", inside, "Zephyr stays")
    assert h.may(M(h, "sam"), "create", "DocumentFolder", at=shed)
    with pytest.raises(Denied):
        h.place(M(h, "sam"), inside, shed)
    assert h.direct_owner(h.records.read(*inside.split("/"))) == yard


def no_space(h) -> str:
    """A tally, which no space holds. A chit is kept in a space or on a tally: on this one it is in no space."""
    loose = {**QUOTE, "id": "Tally", "key": "TLY", "label": "Tally", "plural": "Tallies"}
    in_force(h, {k: v for k, v in loose.items() if k != "owner"} | {"field": [f for f in loose["field"] if f["name"] != "owned_by"]})
    in_force(h, {**QUOTE, "id": "Chit", "key": "CHT", "label": "Chit", "plural": "Chits", "owner": ["Space", "Tally"]})
    return ref(h.create_record(M(h, "sam"), "Tally", {"title": "In no space"}))


def test_a_record_in_no_space_goes_by_standard(two):
    h, yard, shed = two
    tally = no_space(h)
    specification(h, "All", Tally=all_of(DESK), Chit=all_of(DESK))
    for t, r in (("Tally", tally), ("Chit", ref(h.create_record(M(h, "sam"), "Chit", {"title": "On the tally", "owned_by": link(tally)})))):
        assert h.lists_for(t, r).startswith(f"scheme:{lines.TYPE}/standard/") and h.may(M(h, "rana"), "view", r) and not h.may(M(h, "jo"), "view", r), t
    space(h, "The attic", f"{lines.TYPE}/all")
    assert not h.may_read(M(h, "jo"), "Tally") and h.may_read(M(h, "jo"), "Chit")   # what a space follows says nothing of a type that is kept in none


def test_the_create_list_of_the_space_is_the_whole_answer_to_who_makes_one_there(two):
    """Sam may change quotes in the yard. In the loft they may only make them, and in the attic only change them."""
    h, yard, shed = two
    billing, sam = ["workshop-billing"], M(h, "sam")
    loft = space(h, "The loft", specification(h, "Loft", Quote={**all_of(DESK), "create": billing}))
    attic = space(h, "The attic", specification(h, "Attic", Quote={**all_of(billing), "create": DESK}))
    made = quote(h, "sam", loft, "Made there")
    assert h.may(sam, "create", "Quote", at=loft) and h.may(sam, "view", made) and not h.may(sam, "edit", made)
    with pytest.raises(Denied):
        h.update_record(sam, made, {"title": "Changed"})
    assert not h.may(sam, "create", "Quote", at=attic)
    with pytest.raises(Denied, match="Front desk"):
        quote(h, "sam", attic, "Not there")
    h.update_record(sam, quote(h, "jo", attic, "Theirs"), {"title": "Changed there"})


def test_a_page_under_a_page_is_made_by_the_create_list_of_the_space_that_page_is_in(places):  # noqa: F811
    """Only the page it goes under is given, so the space is not known before that one is its owner. Sam reads the leaves of the shed."""
    h, at = places
    in_force(h, {**QUOTE, "id": "Leaf", "key": "LEF", "label": "Leaf", "plural": "Leaves", "owner": ["Space", "Leaf"], "parent": "under",
                 "field": [*QUOTE["field"], {"name": "under", "label": "Under", "type": "reference", "target": ["Leaf"]}]})
    billing, jo, sam = ["workshop-billing"], M(h, "jo"), M(h, "sam")
    shed = space(h, "The shed", specification(h, "Shed", Leaf={**all_of(DESK), "view": [*DESK, *billing]}))
    top, yards = (ref(h.create_record(m, "Leaf", {"title": "The first", "owned_by": link(s)})) for m, s in ((jo, shed), (sam, at["space"])))
    assert not h.listed(jo, "create", "Leaf", at=at["space"]) and not h.may(sam, "create", "Leaf", at=shed)
    made = h.create_record(jo, "Leaf", {"title": "Under it", "under": link(top)})
    assert made["owned_by"]["reference"] == top and h.may(jo, "edit", ref(made)) and not h.may(sam, "edit", ref(made))
    with pytest.raises(Denied, match="Front desk"):
        h.create_record(sam, "Leaf", {"title": "Not there", "under": link(top)})
    with pytest.raises(Denied):
        h.create_record(jo, "Leaf", {"title": "Nor there", "under": link(yards)})
    spec = json.dumps({"type": "Leaf", "format": "csv", "columns": {"title": "title", "under": "under"}})   # and a row of a file as well
    rows = lambda who: importer.run(h, who, spec, f"title,under\nBy a file,{top}\n".encode())   # noqa: E731
    assert "Front desk" in rows(sam)["problems"][0] and rows(jo)["written"]


# ------------------------------------------------------------------------------------------------ closed
def test_a_type_that_the_space_s_own_does_not_name_is_closed_there_to_everybody(places):  # noqa: F811
    h, at = places
    shed = space(h, "The shed", specification(h, "Shed", Quote={}))
    assert not [m["id"] for m in h.members() if h.may(m, "create", "Quote", at=shed)]
    with pytest.raises(Denied):
        quote(h, "sam", shed, "Another")
    assert h.may(M(h, "sam"), "create", "Quote", at=at["space"])


def test_a_space_whose_own_is_no_longer_in_force_is_closed(two):
    h, yard, shed = two
    kept = quote(h, "jo", shed, "Zephyr in the shed")
    h.db.record_versions.update({"type": lines.TYPE, "id": "shed"}, {"$set": {"data.name": "Not what was approved"}}, many=True)
    with h._definitions_change():
        pass
    assert not [(m["id"], a) for m in h.members() for a in ACTIONS if h.may(m, a, kept)]
    with pytest.raises(Denied):   # it was the one place Jo had them
        h.search_records(M(h, "jo"), "Quote")
    assert h.may(M(h, "sam"), "create", "Quote", at=yard)


# ------------------------------------------------------------------------------------------------ which one a space follows
def test_whoever_makes_a_space_chooses_one_in_force_and_no_edit_changes_it(places, server):  # noqa: F811
    h, at = places
    by = specification(h, "Shed", Quote=all_of(DESK))
    rana, spec, field = M(h, "rana"), specifications.SPACE, "space_specification"
    standard = {"reference": f"{spec}/standard"}
    picked = lambda r: h.records.read(*r.split("/"))[field]   # noqa: E731
    follows = lambda r: specifications.followed(h, lines.TYPE, h.records.read(*r.split("/")))   # noqa: E731
    assert picked(at["space"]) == standard and h.space_defaults("Space")[field] == standard and follows(at["space"]) == lines.STANDARD
    draft = ref(h.create_record(rana, lines.TYPE, {"name": "Not approved", **lines.standard_link(h), "lines": lines.copy_of(h, by)}))
    unapproved = ref(h.create_record(rana, spec, {"name": "Not approved", "record_specification": {"reference": f"{specs.RECORDS}/standard"},
                                                  "permission_specification": {"reference": by}}))
    named = [{"permission_specification": {"reference": x}} for x in (draft, f"{lines.TYPE}/not-there")]
    for says in (*named, {field: {"reference": unapproved}}, {field: {"reference": f"{spec}/not-there"}}):
        with pytest.raises(Invalid) as no:
            h.create_record(rana, "Space", {**(h.space_defaults("Space") if field in says else {}), "name": "The shed", **says})
        assert no.value.problems, says
    shed = specs.space(h, "The shed", permission_specification=by)
    theirs = picked(shed)["reference"]
    assert follows(shed) == by
    other_of = {shed: standard["reference"], at["space"]: theirs}
    for at_, other in other_of.items():
        was = picked(at_)
        for who in (rana, M(h, "amara"), NOVA):   # nobody by an edit, a workflow's no more than a person's
            with pytest.raises((Denied, Invalid)):
                h.update_record(who, at_, {field: {"reference": other}})
        with pytest.raises((Denied, Invalid)):
            h.update_record(rana, at_, {field: None})
        assert picked(at_) == was
        h.update_record(rana, at_, {"description": "What we mend"})   # the rest of it is edited as before
    tk = token(h, "rana")
    form, new = call(server, "GET", f"/records/{shed}?edit=1", tk)[1], call(server, "GET", "/records/Space/new", tk)[1]
    assert 'value="The shed"' in form and f'name="{field}"' not in form
    offered = re.findall(rf'value="({spec}/[^"]+)"', new)
    assert offered == [standard["reference"], theirs] and unapproved not in new and draft not in new


# ------------------------------------------------------------------------------------------------ work
def test_a_move_with_no_list_of_its_own_is_for_the_move_list_of_the_space(two):
    h, yard, shed = two
    assert h.move_groups("Quote") == ["workshop-billing"] and h.move_groups("Quote", under=specifications.followed(h, lines.TYPE, h.records.read(*shed.split("/")))) == DESK
    here, there = quote(h, "jo", shed, "Here"), quote(h, "sam", yard, "There")
    why = lambda who, r: next(o["why"] for o in h.move_options(M(h, who), h.record_type("Quote"), r, h.records.read(*r.split("/"))) if o["t"]["to"] == "sent")   # noqa: E731
    assert why("jo", here) is why("sam", there) is None and "Front desk" in why("sam", here) and "Front desk" not in why("jo", there)
    with pytest.raises(Denied):
        h.move_record(M(h, "jo"), there, "sent")
    h.move_record(M(h, "sam"), there, "sent")
    h.move_record(M(h, "jo"), here, "sent")


def test_work_whose_way_out_lists_nobody_is_for_the_move_list_of_the_space(two):
    h, yard, _ = two
    in_force(h, {"id": "Job", "key": "JB", "label": "Job", "plural": "Jobs", "scheme": "workshop-billing", "title": "{title}", "owner": ["Space"],
                 "workflow": {"id": "job", "when": "record.stage == 'open'"},
                 "field": [{"name": "title", "required": True}, {"name": "owned_by", "label": "Kept in"}, {"name": "stage", "type": "choice", "choices": ["open", "done"]}],
                 "lifecycle": {"field": "stage", "initial": "open", "abandoned": {"open": "done"}}})
    h.approve_workflow(M(h, "amara"), "job", h.propose_workflow(M(h, "rana"), json.dumps({
        "id": "job", "title": "Job", "record": "Job", "start": {"to": "open"},
        "state": [{"id": "open", "label": "Open", "tone": "active", "work": [{"id": "look", "title": "Look at it", "kind": "task", "fields": [{"name": "note", "type": "text"}]}]},
                  {"id": "done", "label": "Done", "tone": "done", "terminal": True}],
        "edge": [{"id": "looked", "from": "open", "to": "done"}]}))["version"])
    dock = space(h, "The dock", specification(h, "Dock", Job=all_of(DESK)))
    for at, by, other in ((yard, "sam", "jo"), (dock, "jo", "sam")):
        r = ref(h.create_record(M(h, by), "Job", {"title": "Mend it", "owned_by": link(at)}))
        run = h.db.runs.find_one({"record": r})
        item = h.db.items.find_one({"run_id": run["id"], "kind": "task"})
        holders = [m["id"] for m in h.step_holders(h.workflow_of(run)[0].step("look"))]
        assert by in holders and other not in holders, (by, holders)
        with pytest.raises(Denied):
            h.engine.complete(M(h, other), item["id"], {"note": "Done"})
        h.engine.complete(M(h, by), item["id"], {"note": "Done"})
        assert h.records.read(*r.split("/"))["stage"] == "done"


def test_work_in_a_space_for_some_types_of_a_class_is_not_closed_by_the_types_it_does_not_hold(two):
    """A step that reads an access class reads what stands in its space: a type the space's specification does not name counts there only
    once a record of it does."""
    h, _, shed = two
    in_force(h, {"id": "Job", "key": "JB", "label": "Job", "plural": "Jobs", "scheme": "documents", "title": "{title}", "owner": ["Space"],
                 "workflow": {"id": "job", "when": "record.stage == 'open'"},
                 "field": [{"name": "title", "required": True}, {"name": "owned_by", "label": "Kept in"}, {"name": "stage", "type": "choice", "choices": ["open", "done"]}],
                 "lifecycle": {"field": "stage", "initial": "open", "abandoned": {"open": "done"}}})
    h.approve_workflow(M(h, "amara"), "job", h.propose_workflow(M(h, "rana"), json.dumps({
        "id": "job", "title": "Job", "record": "Job", "start": {"to": "open"},
        "state": [{"id": "open", "label": "Open", "tone": "active", "work": [{"id": "look", "title": "Look at it", "kind": "task", "context": ["record:documents"], "fields": [{"name": "note", "type": "text"}]}]},
                  {"id": "done", "label": "Done", "tone": "done", "terminal": True}],
        "edge": [{"id": "looked", "from": "open", "to": "done"}]}))["version"])

    def only(name: str, **types) -> str:   # it names these types and no other
        r, = approved.put(h, [(lines.TYPE, name.lower(), {"name": name, **lines.standard_link(h),
                                                          "lines": [{"types": [t], "comment": "view", "limit": [], **said} for t, said in types.items()]})])
        with h._definitions_change():
            pass
        return r
    jobs, neither = only("Jobs", Job=all_of(DESK), Space=all_of(DESK)), only("Neither", Space=all_of(DESK))
    dock = space(h, "The dock", jobs)
    joins(h, "jo", ["document-author"])   # (what is kept in no space, a training record, goes by Standard, and is of the class too)
    job = ref(h.create_record(M(h, "jo"), "Job", {"title": "Mend it", "owned_by": link(dock)}))
    item = h.db.items.find_one({"run_id": h.db.runs.find_one({"record": job})["id"], "kind": "task"})
    may = lambda who, **k: h.reads_class(M(h, who), "documents", **k)   # noqa: E731
    assert may("jo", under=jobs) and may("jo", where=job) and not may("sam", under=jobs)
    assert not any(may(who, under=neither) for who in ("jo", "sam", "rana"))   # none of the class's types is named: nobody
    takes = lambda who: h.engine.eligibility(M(h, who), item)   # noqa: E731
    assert takes("jo")[0] and not takes("sam")[0]
    # a folder that stands there is read by nobody, and what was taken from the class there may be from it
    moved = below(h, shed)
    h.db.records.update({"_id": moved}, {"$set": {"scope": dock}})
    assert not may("jo", under=jobs) and takes("jo") == (False, "it needs to read documents records")
    h.db.records.update({"_id": moved}, {"$set": {"scope": shed}})
    h.engine.complete(M(h, "jo"), item["id"], {"note": "Done"})
    assert h.records.read(*job.split("/"))["stage"] == "done"


def test_a_draft_is_shown_to_who_may_edit_it_where_it_is_kept(two):
    """A document being revised: whoever edits documents in one space and only reads them in another is shown there what is in force."""
    h, yard, _ = two
    rest = h.scheme_lists(h.lists_or_none("Document"))
    attic = space(h, "The attic", specification(h, "Attic", Document={**rest, "create": ["document-controller"], "edit": ["document-controller"],
                                                                      "move": ["document-controller"], "delete": []}))
    a, b = ref(doc(h, "sam", "A plan of the yard", yard)), ref(doc(h, "rana", "A plan of the attic", attic))
    for r in (a, b):
        release_document(h, r)
        revise_document(h, r, "rana", title="What is not agreed yet")
    sam = M(h, "sam")
    assert h.may(sam, "edit", a) and not h.may(sam, "edit", b) and h.may(sam, "view", b)
    assert h.may_write(sam, "Document") and not h.may_everywhere(sam, "edit", "Document") and h.may_everywhere(M(h, "rana"), "edit", "Document")
    assert (h.read_record(sam, a)["title"], h.read_record(sam, b)["title"]) == ("What is not agreed yet", "A plan of the attic")
    listed = {f"Document/{r['id']}": r["title"] for r in h.search_records(sam, "Document", limit=None)}
    assert (listed[a], listed[b]) == ("What is not agreed yet", "A plan of the attic")
    assert [f"Document/{r['id']}" for r in h.search_records(sam, "Document", text="agreed")] == [a]
    assert h.revising_refs(sam, "Document") == [a] and h.revising_refs(M(h, "rana"), "Document") == sorted([a, b])


def test_what_an_own_action_makes_is_where_the_same_specification_holds(two):
    """It was approved by somebody who was shown who reads each type: a space with a specification of its own says otherwise."""
    h, yard, shed = two
    kept, block = quote(h, "jo", shed, "Zephyr in the shed"), actions.OwnBlock(type("A", (), {"key": "own.copy", "code": "", "code_sha256": "", "reads": ["title"]})(), 1)
    block.follows = h.reach(None).follows(kept)

    def made(at):
        data = {"title": "Again", "owned_by": link(at)}
        h.engine._own_scope_kept({"record": kept}, block, {"type": "Quote", "data": data}, ref(h.create_record({"id": "hub", "kind": "automation", "name": "Nova"}, "Quote", data)))
    made(shed)
    made(below(h, shed))
    with pytest.raises(ValueError, match="another permission specification"):
        made(yard)
    block.follows = lines.STANDARD
    made(yard)
    with pytest.raises(ValueError, match="another permission specification"):   # it was read under the one followed then, too
        made(shed)


def test_a_message_from_work_in_a_space_is_read_by_who_reads_there_whoever_it_is_sent_to(two, monkeypatch):
    """A customer is in no space; what is written to them in the work on a quote is read by who may read that quote, and what is taken from the
    customer's own record by who may read that too."""
    h, yard, shed = two
    customer, sam, rows = f"Customer/{h.records.search('Customer', limit=1)[0]['id']}", M(h, "sam"), {}
    for who, at in (("jo", shed), ("sam", yard)):
        h.db.runs.insert({"_id": f"run {at}", "id": f"run {at}", "record": quote(h, who, at, "Zephyr")})
        rows[at] = {"id": at, "channel": "message", "recipient": customer, "run_id": f"run {at}", "classes": ["workshop-billing"]}
        assert h.message_about(rows[at]) == customer
    assert h.may_read_message(sam, rows[yard]) and not h.may_read_message(sam, rows[shed])
    assert h.message_missing(sam, rows[shed]) == ["workshop-billing"]
    asked, kept = set(), h.db.runs.get(f"run {shed}")["record"]
    monkeypatch.setattr(h, "reads_class", lambda member, cls, where=None, **k: asked.add((cls, where)) or True)
    h.message_missing(sam, {**rows[shed], "classes": ["workshop-billing", "workshop-demographics"]})   # (the second is what a customer's record is in)
    assert asked == {("workshop-billing", kept), ("workshop-demographics", kept), ("workshop-demographics", customer)}


# ------------------------------------------------------------------------------------------------ what a list costs
@pytest.fixture
def database(monkeypatch):
    """What the database is asked, each time it is (what is kept in memory is not asked for again)."""
    said, was, sums = [], store.Collection._read, store.Collection.aggregate
    monkeypatch.setattr(store.Collection, "_read", lambda self, key, load, gets=False: was(self, key, lambda: (said.append((self.name, key)), load())[1], gets))
    monkeypatch.setattr(store.Collection, "aggregate", lambda self, *a, **k: (said.append((self.name, "aggregate")), sums(self, *a, **k))[1])
    return said


def test_a_list_asks_the_database_no_more_with_more_specifications_or_more_rows(two, server, database):  # noqa: F811
    h, yard, shed = two
    quote(h, "jo", shed, "The first")
    quote(h, "sam", yard, "The other")

    def asks() -> dict[str, int]:
        out = {}
        for who in ("jo", "sam"):
            me, tk = M(h, who), token(h, who)
            for what, do in (("list", lambda: h.search_records(me, "Quote", limit=None)), ("count", lambda: h.count_records(me, "Quote")),
                             ("search", lambda: h.search_records(me, text="first")), ("page", lambda: call(server, "GET", "/records/Quote", tk))):
                for _ in range(2):   # the second time nothing is asked that is kept from one request to the next
                    database.clear()
                    with h.db.reads_once(), h.definitions_read_once():   # as a page is made
                        do()
                out[f"{what} of {who}'s"] = len(database)
        return out
    few = asks()
    assert all(few.values())   # (what is counted is what is asked)
    for n, groups in enumerate((["workshop-manager"], [*DESK, "workshop-manager"], ["workshop-billing"], DESK)):   # each with another answer for someone
        space(h, f"Shed {n}", specification(h, f"Another {n}", Quote=all_of(groups)))
    assert asks() == few
    for n in range(6):
        quote(h, "jo", shed, f"One more {n}")
        quote(h, "sam", yard, f"And one more {n}")
    assert asks() == few


def test_a_tool_that_reads_asks_the_database_no_more_with_more_specifications(two, database):
    h, yard, shed = two
    first = quote(h, "jo", shed, "The first")
    key = h.records.read(*first.split("/"))["meta"]["key"]

    def asks() -> list[int]:
        out = []
        for sid, name, args in (("organization", "search_quote", {"text": "first"}), ("organization", "read_quote", {"id": first}), ("core", "find_by_key", {"key": key})):
            for _ in range(2):
                database.clear()
                assert not (got := mcp.call_tool(h, sid, M(h, "jo"), name, args))["isError"], got
            out.append(len(database))
        return out
    few = asks()
    assert all(few)
    for n, groups in enumerate((["workshop-manager"], DESK, ["workshop-billing"])):
        space(h, f"Shed {n}", specification(h, f"Another {n}", Quote=all_of(groups)))
    assert asks() == few


def test_a_space_is_made_and_opened_also_while_standard_cannot_be_made(places, monkeypatch):  # noqa: F811
    """It goes by the access lists until Standard is there, and by Standard from then on."""
    h, at = places
    real, now = lines.standard, {(m["id"], a): bool(h.may(m, a, at["space"])) for m in h.members("person") for a in ACTIONS}
    for coll, which in (("records", {"type": lines.TYPE}), ("record_versions", {"type": lines.TYPE}), ("links", {"from_ref": lines.STANDARD})):
        assert h.db[coll].delete(which)
    h.db.data_classes.update({"_id": lines.SCHEME}, {"$set": {"written": False}})
    h._defs_reset()
    monkeypatch.setattr(lines, "standard", lambda x: [line for line in real(x) if "Quote" not in line["types"]])
    h.keep_groups()
    assert h.records.read(*lines.STANDARD.split("/")) is None and "Quote" in h.permissions_not_said()
    page = _get(h, "rana", "/records/Space/new")
    assert 'name="name"' in page
    starts = h.space_defaults("Space")
    made = {"by its form": ref(h.create_record(M(h, "rana"), "Space", {**starts, "name": "The loft"})),
            "by code": ref(h.create_record(NOVA, "Space", {**starts, "name": "The cellar"}))}
    for how, s in made.items():
        assert {(m["id"], a): bool(h.may(m, a, s)) for m in h.members("person") for a in ACTIONS} == now, how
        assert quote(h, "sam", s, "In it")
    h.update_record(M(h, "rana"), made["by its form"], {"description": "Under the roof"})
    monkeypatch.undo()
    h.keep_groups()
    for how, s in made.items():
        assert specifications.followed(h, lines.TYPE, h.records.read(*s.split("/"))) == lines.STANDARD, how
        assert {(m["id"], a): bool(h.may(m, a, s)) for m in h.members("person") for a in ACTIONS} == now, how
