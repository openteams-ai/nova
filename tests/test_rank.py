"""The order of the records under one parent, arranged by hand (#556, ``nova/order.py``): every record under another has a rank
there, whatever its type, kept with its place and not with what it says. Putting one in order makes no version, touches no
signature and is one ``record.placed`` on the track; the records of a parent nobody has put in order are read by title.
Everything is invented and built in code (tests/dmstree.py)."""
import threading
from types import SimpleNamespace

import pytest

from nova import mcp, ranks
from nova.db import INDEXES
from nova.hub import Conflict, Denied, Invalid
from nova.order import OrderMixin

from conftest import M, tree_org
from dmstree import ERRAND, decide, doc, errand, folder, in_force, link, pdf, proposal_template, read, ref, release, space
from test_move_place import STAGE, answered, moves, versions
from test_seed_export import cookie, exported, restore, target  # noqa: F401 - target is a fixture
from test_web import server  # noqa: F401 - a fixture


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


@pytest.fixture
def shelf(dms):
    """A folder with four documents in it, named so that their titles are in order: ``(hub, the folder, their refs)``."""
    where = space(dms, "Manual")
    box = ref(folder(dms, "rana", "Box", where))
    return dms, box, [ref(doc(dms, "rana", t, box)) for t in ("Alpha", "Bravo", "Delta", "Echo")]


def shown(h, parent: str, who: str = "liam") -> list[str]:
    """The titles of what is directly under ``parent``, in the order the tree gives them."""
    def find(nodes):
        for n in nodes:
            if n["ref"] == parent:
                return n
            got = find(n["kids"])
            if got:
                return got
        return None
    return [h.title(k["rec"]) for k in find(h.outline(M(h, who), "DocumentSpace"))["kids"]]


def placed(h, r: str | None = None) -> list[dict]:
    return h.db.events.find({"action": "record.placed", **({"subject": r} if r else {})}, sort=[("seq", 1)])


def rank(h, r: str) -> str | None:
    return ((read(h, r)["meta"].get("rank")) or {}).get("at")


# ------------------------------------------------------------------------------------------------ the arithmetic
def test_ranks_spread_apart_leave_room_between_each_two_and_after_the_last():
    for n in (1, 2, 61, 62, 2000):
        got = ranks.spread(n)
        assert len(set(got)) == n and got == sorted(got) and all(ranks.valid(r) for r in got)
        assert all(len(ranks.between(a, b)) <= len(a) + 2 for a, b in zip(got, got[1:]))
        assert len(max(got, key=len)) <= 4
    last = ranks.spread(2000)[-1]
    for _ in range(5000):   # one more at the end, again and again: the rank stays short
        last, before = ranks.after(last), last
        assert before < last and ranks.valid(last)
    assert len(last) <= 3
    assert ranks.after("zzz") > "zzz" and ranks.after("") > ""


class Shelves(OrderMixin):
    """What ``in_order`` asks of the hub, with no hub: a page is kept at its parent, and each has a title."""
    record_type_for_reading = staticmethod(lambda t: SimpleNamespace(parent="parent", owner=None, part_of=None))
    title = staticmethod(lambda r: r["title"])


def page(title: str, parent: str | None, at: str | None = None, given: str | None = None) -> dict:
    return {"resourceType": "Page", "title": title, **({"parent": {"reference": parent}} if parent else {}),
            "meta": {"rank": {"in": given or parent, "at": at}} if at else {}}


def test_records_of_several_parents_are_put_in_order_each_under_its_own():
    order = lambda *pages, **k: [p["title"] for p in Shelves().in_order(pages, **k)]  # noqa: E731
    assert order(page("Page 10", "Box/a"), page("Page 9", "Box/a")) == ["Page 9", "Page 10"]              # nobody has: by title
    assert order(page("A", "Box/a", "Z"), page("B", "Box/a", "a"), page("C", "Box/a", "K"), page("D", "Box/a")) == ["C", "A", "B", "D"]
    # one parent has an order: its records change places among themselves, and the others stay where their titles put them
    assert order(page("A", "Box/a", "Z"), page("B", "Box/b"), page("C", "Box/a", "K"), page("D", None)) == ["C", "B", "A", "D"]
    assert order(page("A", "Box/a", "Z"), page("B", "Box/a", "K", given="Box/b")) == ["A", "B"]          # a rank given elsewhere says nothing
    assert order(page("A", "Box/a", "Z"), page("B", "Kind/a", "K", given="Box/a")) == ["B", "A"]         # the same record, named by another type of its family
    assert order(page("A", "Box/a"), page("B", "Box/a"), by=lambda r: r["title"] != "B") == ["B", "A"]
    items = [("x", page("A", "Box/a", "Z")), ("y", page("B", "Box/a", "K"))]
    assert [k for k, _ in Shelves().in_order(items, rec=lambda i: i[1])] == ["y", "x"]


def test_the_ranks_under_a_parent_are_kept_in_an_index():
    assert [ranks.IN, ranks.AT] in [x["fields"] for x in INDEXES["records"] if isinstance(x, dict)]


# ------------------------------------------------------------------------------------------------ putting one in order
def test_by_title_until_somebody_puts_one_in_order_and_then_as_they_put_it(shelf):
    h, box, (a, b, d, e) = shelf
    doc(h, "rana", "Charlie", box)
    assert shown(h, box) == ["Alpha", "Bravo", "Charlie", "Delta", "Echo"] and rank(h, a) is None
    h.place(M(h, "rana"), e, box, after=a, before=b)
    assert shown(h, box) == ["Alpha", "Echo", "Bravo", "Charlie", "Delta"]
    h.place(M(h, "rana"), a, box, after=d)                                    # last: one neighbour is enough
    h.place(M(h, "rana"), d, box, before=e)                                   # and first
    assert shown(h, box) == ["Delta", "Echo", "Bravo", "Charlie", "Alpha"]
    # each place that draws them reads the same order
    by_title = lambda recs: [h.title(r) for r in recs]  # noqa: E731
    assert by_title(h.children(M(h, "liam"), box)) == shown(h, box)
    here = lambda recs: [r for r in recs if h.order_parent(r) == box]  # noqa: E731 - (the organization has others)
    assert by_title(here(r for _, r in h.tree(M(h, "liam"), "Document"))) == shown(h, box)
    assert by_title(h.in_order(here(h.records.search("Document")))) == shown(h, box)


def test_putting_one_in_order_makes_no_version_and_the_track_says_who(shelf, frozen_clock):
    h, box, (a, b, d, e) = shelf
    before, n = {r: read(h, r) for r in (a, b, d, e)}, {r: versions(h, r) for r in (a, b, d, e)}
    at = {r: h.db.records.get(r)["updated_at"] for r in n}
    h.place(M(h, "rana"), e, box, before=a)
    bare = lambda rec: {**rec, "meta": {k: v for k, v in rec["meta"].items() if k != "rank"}}  # noqa: E731
    for r in n:
        assert bare(read(h, r)) == before[r] and versions(h, r) == n[r] and h.db.records.get(r)["updated_at"] == at[r]
    (ev,) = placed(h)
    assert ev["subject"] == e and ev["actor"] == "rana" and ev["data"] == {"in": box, "from": None, "to": rank(h, e), "first": 4}
    h.place(M(h, "rana"), e, box, before=b, after=a)
    second = placed(h, e)[1]
    assert second["data"] == {"in": box, "from": ev["data"]["to"], "to": rank(h, e)}      # the first arranging is told once
    h.place(M(h, "rana"), e, box, before=b, after=a)                                      # there already: nothing to do
    assert len(placed(h)) == 2 and h.track.verify()["ok"]


def test_a_document_in_force_is_put_in_order_with_its_signature_as_it_was(dms):
    h = dms
    where = space(h, "Policies")
    d = ref(doc(h, "sam", "Sharps", where, ("Sharps.pdf", pdf("sharps")), keeper="sam"))
    first = ref(doc(h, "sam", "Aprons", where))
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    before = read(h, d)
    signed = h._record_digest(before)
    h.place(M(h, "rana"), d, ref(where), before=first)
    now = read(h, d)
    assert shown(h, ref(where)) == ["Sharps", "Aprons"] and now["status"] == "released" and now["revision"] == before["revision"]
    assert h._record_digest(now) == signed and now["meta"]["versionId"] == before["meta"]["versionId"]


def test_the_history_tells_it_as_placed_and_two_in_a_row_as_one_line(shelf):
    h, box, (a, b, d, e) = shelf
    rana = M(h, "rana")
    h.place(rana, e, box, before=a)
    h.place(rana, e, box, after=b)
    said = [r for r in h.record_timeline(rana, e) if r["text"].startswith("Placed")]
    assert [r["text"] for r in said] == ["Placed 2 times"] and said[0]["who"] == rana["name"]
    lines = [ln for st in h.record_journey(rana, e)["stages"] for ln in st["lines"] if ln.get("placed")]
    assert [ln["placed"] for ln in lines] == [2]
    assert [r["change"] for r in h.history_rows(rana, e) if r["change"] == "Placed"] == ["Placed"] * 2


# ------------------------------------------------------------------------------------------------ what comes under a parent later
def test_a_new_record_comes_last_where_there_is_an_order_and_by_its_title_where_there_is_none(shelf):
    h, box, (a, b, d, e) = shelf
    h.place(M(h, "rana"), e, box, before=a)
    doc(h, "rana", "Aardvark", box)
    folder(h, "rana", "Annexes", box)                                          # of any type, a folder too
    assert shown(h, box) == ["Echo", "Alpha", "Bravo", "Delta", "Aardvark", "Annexes"]
    top = h.owner_chain(read(h, a))[-1]
    folder(h, "rana", "Attic", top)
    assert shown(h, top) == ["Attic", "Box"] and rank(h, box) is None


def test_a_record_moved_to_another_parent_goes_where_it_is_dropped_or_last(shelf):
    h, box, (a, b, d, e) = shelf
    rana, top = M(h, "rana"), h.owner_chain(read(h, a))[-1]
    h.place(rana, e, box, before=a)
    one, two = ref(doc(h, "rana", "One", top)), ref(doc(h, "rana", "Two", top))
    h.place(rana, one, box, after=a, before=b)
    h.place(rana, two, box)
    assert shown(h, box) == ["Echo", "Alpha", "One", "Bravo", "Delta", "Two"]
    assert moves(h, one)[0]["data"] == {"from": top, "to": box, "field": "owned_by", "rank": rank(h, one)} and not placed(h, one)
    h.place(rana, one, top)                                                      # back where there is no order: by its title
    assert shown(h, top) == ["Box", "One"] and rank(h, one) is None
    h.place(rana, e, top, before=box)                                            # dropped among records nobody had put in order
    assert shown(h, top) == ["Echo", "Box", "One"]
    h.update_record(rana, one, {"owned_by": link(box), "parent": link(box)})   # by a write that is no drag: last too
    assert shown(h, box)[-1] == "One" and read(h, one)["meta"]["rank"]["in"] == box and rank(h, one) > rank(h, two)


def test_a_deleted_record_that_is_restored_has_its_place_again(shelf):
    h, box, (a, b, d, e) = shelf
    h.place(M(h, "rana"), e, box, before=a)
    h.delete_record(M(h, "rana"), e, "A copy")
    assert shown(h, box) == ["Alpha", "Bravo", "Delta"]
    h.restore_record(M(h, "amara"), e)
    assert shown(h, box) == ["Echo", "Alpha", "Bravo", "Delta"]


# ------------------------------------------------------------------------------------------------ whose order, and what of
def test_whoever_may_move_a_record_may_put_it_in_order_and_nobody_else(shelf):
    h, box, (a, b, d, e) = shelf
    with pytest.raises(Denied):
        h.place(M(h, "liam"), e, box, before=a)
    t = proposal_template(h)
    release(h, t["template"])
    with pytest.raises(Invalid, match="^Locked: part of the template"):       # what a released template holds stays as it was
        h.place(M(h, "rana"), t["notes"], t["vol2"], before=t["cost"])
    assert not placed(h) and rank(h, a) is None and rank(h, t["cost"]) is None


def test_a_record_of_any_type_kept_under_another_is_put_in_order(dms):
    h = dms
    in_force(h, ERRAND, STAGE)
    rana, where = M(h, "rana"), space(h, "Work")
    f, d, job = ref(folder(h, "rana", "Folder", where)), ref(doc(h, "rana", "Document", where)), ref(errand(h, "Errand", where))
    stage = ref(h.create_record(rana, "Stage", {"title": "Stage", "owned_by": link(where)}))   # one that no drag moves to another place
    assert shown(h, ref(where)) == ["Folder", "Document", "Errand", "Stage"]
    h.place(rana, stage, ref(where), before=d, after=f)
    h.place(rana, f, ref(where), after=job)
    assert shown(h, ref(where)) == ["Stage", "Document", "Errand", "Folder"]   # the folders are first no longer
    with pytest.raises(Invalid, match="does not sit under the record that owns it"):
        h.place(rana, stage, f, before=d)
    under = [ref(errand(h, t, job)) for t in ("Buy paint", "Compare prices")]
    h.place(rana, under[1], job, before=under[0])
    assert shown(h, job) == ["Compare prices", "Buy paint"]


def test_a_type_with_a_rank_field_keeps_it_for_its_lists_and_neither_order_writes_the_other(dms):
    h = dms
    in_force(h, {**ERRAND, "field": [*ERRAND["field"], {"name": "turn", "rank": True}]})
    rana, where = M(h, "rana"), ref(space(h, "Work"))
    a, b, c = (ref(errand(h, t, where)) for t in ("Alpha", "Bravo", "Charlie"))
    turns = [read(h, r)["turn"] for r in (a, b, c)]
    h.place(rana, c, where, before=a)
    assert shown(h, where) == ["Charlie", "Alpha", "Bravo"] and [read(h, r)["turn"] for r in (a, b, c)] == turns
    ranked, n = [rank(h, r) for r in (a, b, c)], versions(h, a)
    h.place_record(rana, a, after=b, before=c)
    assert read(h, a)["turn"] > turns[1] and versions(h, a) == n                # a place too, so no version (tests/test_manual_order.py)
    assert [rank(h, r) for r in (a, b, c)] == ranked and shown(h, where) == ["Charlie", "Alpha", "Bravo"]


# ------------------------------------------------------------------------------------------------ two people at once
def test_two_people_who_drop_into_one_gap_both_keep_their_place(shelf):
    h, box, (a, b, d, e) = shelf
    h.place(M(h, "rana"), d, box, after=a, before=b)
    h.place(M(h, "rana"), e, box, after=a, before=b)                           # from a page read before the first was placed
    assert shown(h, box) == ["Alpha", "Echo", "Delta", "Bravo"] and len({rank(h, r) for r in (a, b, d, e)}) == 4


def test_many_who_order_at_the_same_moment_lose_nothing(shelf):
    h, box, held = shelf
    held += [ref(doc(h, "rana", f"Page {i}", box)) for i in range(1, 9)]
    a, b, *rest = held
    failed = []

    def put(r):
        try:
            h.place(M(h, "rana"), r, box, after=a, before=b)
        except Exception as exc:  # noqa: BLE001 - told below
            failed.append(exc)
    going = [threading.Thread(target=put, args=(r,)) for r in rest]
    [t.start() for t in going]
    [t.join(60) for t in going]
    assert not failed
    order = shown(h, box)
    assert order[0] == "Alpha" and order[-1] == "Bravo" and len(order) == len(held)
    assert len({rank(h, r) for r in held}) == len(held) and len(placed(h)) == len(rest)


def test_a_neighbour_moved_since_leaves_the_other_and_with_neither_there_nothing_is_changed(shelf):
    h, box, (a, b, d, e) = shelf
    rana, top = M(h, "rana"), h.owner_chain(read(h, a))[-1]
    h.place(rana, e, box, before=a)
    h.place(rana, a, top)
    h.place(rana, e, box, after=a, before=d)                                    # one of the two is still there
    assert shown(h, box) == ["Bravo", "Echo", "Delta"]
    h.place(rana, b, top)
    was, n = rank(h, e), len(placed(h))
    with pytest.raises(Conflict, match="no longer there"):
        h.place(rana, e, box, after=a, before=b)
    with pytest.raises(Conflict, match="no longer in that order"):
        c = ref(doc(h, "rana", "Charlie", box))
        h.place(rana, c, box, after=d, before=e)
    with pytest.raises(Invalid, match="not beside itself"):
        h.place(rana, e, box, after=e)
    assert rank(h, e) == was and len(placed(h)) == n


def test_a_neighbour_the_member_may_not_read_is_not_told_from_one_that_is_not_there(dms, monkeypatch):
    h = dms
    where = ref(space(h, "Work"))
    a, b, c = (ref(doc(h, "rana", t, where)) for t in ("Alpha", "Bravo", "Charlie"))
    h.place(M(h, "rana"), c, where, before=a)
    kept = type(h).kept_from
    monkeypatch.setattr(type(h), "kept_from", lambda self, m, r, *x, **k: r == b or kept(self, m, r, *x, **k))
    said = []
    for n in (b, "Document/none"):
        with pytest.raises(Conflict) as exc:
            h.place(M(h, "rana"), c, where, after=n)
        said.append(str(exc.value))
    assert said[0] == said[1] and "Bravo" not in said[0]


def test_a_gap_split_until_no_room_is_left_is_given_room_again(shelf):
    h, box, (a, b, d, e) = shelf
    rana = M(h, "rana")
    h.place(rana, e, box, before=a)
    tight = ranks.DIGITS[1] * ranks.MAX_LENGTH
    h.records.rank({a: {"in": box, "at": tight}, b: {"in": box, "at": tight[:-1] + ranks.DIGITS[2]}})
    order = shown(h, box)
    h.place(rana, d, box, after=a, before=b)
    order.remove("Delta")
    order.insert(order.index("Bravo"), "Delta")
    assert shown(h, box) == order and max(len(rank(h, r)) for r in (a, b, d, e)) < 8


# ------------------------------------------------------------------------------------------------ what it lives through
def test_a_folder_whose_kind_is_changed_keeps_its_place_and_the_order_of_what_is_in_it(dms):
    h = dms
    in_force(h, ERRAND, {**ERRAND, "id": "Chore", "extends": "Errand", "label": "Chore", "plural": "Chores"})
    rana, where = M(h, "rana"), ref(space(h, "Work"))
    a, b = (ref(errand(h, t, where)) for t in ("Alpha", "Bravo"))
    under = [ref(errand(h, t, b)) for t in ("One", "Two")]
    h.place(rana, b, where, before=a)
    h.place(rana, under[1], b, before=under[0])
    now = ref(h.change_kind(M(h, "amara"), b, "Chore", {}))
    assert now.startswith("Chore/") and shown(h, where) == ["Bravo", "Alpha"] and shown(h, now) == ["Two", "One"]
    errand(h, "Three", now)
    errand(h, "Four", now)
    assert shown(h, now) == ["Two", "One", "Three", "Four"]                     # what comes later is last there too


def test_a_field_in_a_write_does_not_reach_the_rank(shelf):
    h, box, (a, b, d, e) = shelf
    h.place(M(h, "rana"), e, box, before=a)
    was = rank(h, e)
    h.update_record(M(h, "rana"), e, {"title": "Echoes", "meta": {"rank": {"in": box, "at": "zz"}}})
    assert rank(h, e) == was and shown(h, box)[0] == "Echoes" and versions(h, e) == 2


@pytest.mark.own_shapes
def test_an_export_carries_the_order_and_the_loaded_one_goes_on_from_it(shelf, monkeypatch, tmp_path, target):  # noqa: F811
    from nova.web.server import App
    h, box, (a, b, d, e) = shelf
    h.place(M(h, "rana"), e, box, before=a)
    path, _ = exported(App(h, dev=True), cookie("rana"), tmp_path)
    there = restore(path, monkeypatch, tmp_path, target())
    assert shown(there, box) == ["Echo", "Alpha", "Bravo", "Delta"] and there.verify()["ok"]
    doc(there, "rana", "Aardvark", box)
    assert shown(there, box)[-1] == "Aardvark"


def test_the_page_names_the_two_it_goes_between_and_is_told_why_not(shelf, server):  # noqa: F811
    h, box, (a, b, d, e) = shelf
    code, got = answered(server, h, e, box, after=a, before=b)
    assert code == 200 and got["ok"] and got["from"] == got["to"] == box and shown(h, box) == ["Alpha", "Echo", "Bravo", "Delta"]
    code, got = answered(server, h, d, box, after="Document/none")
    assert code == 409 and not got["ok"] and "no longer there" in got["error"] and shown(h, box)[-1] == "Delta"


def test_the_chat_puts_one_in_order_with_the_tool_that_moves_it(shelf):
    h, box, (a, b, d, e) = shelf
    rana = M(h, "rana")
    said = {t["name"]: t for t in mcp.tools(h, "dms", rana)}["move_to_place"]["inputSchema"]
    assert {"after", "before"} <= set(said["properties"]) and set(said["required"]) == {"ref", "to"}
    out = mcp.call_tool(h, "dms", rana, "move_to_place", {"ref": e, "to": box, "after": "Alpha"})
    assert not out["isError"] and out["structuredContent"]["version"] == "1", out
    assert shown(h, box) == ["Alpha", "Echo", "Bravo", "Delta"]
    gone = mcp.call_tool(h, "dms", rana, "move_to_place", {"ref": e, "to": box, "after": "Document/none"})
    assert gone["isError"] and "no longer there" in str(gone) and shown(h, box)[1] == "Echo"
