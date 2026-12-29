"""What a query (``nova/query.py``) says of a record that was deleted (#231, ``nova/deletion.py``): what a list and a search say of
it. A record deleted by the core's mark is never found. One its lifecycle put aside (a draft discarded, a folder removed) is found by
who asks for that state by its name, and by nothing else. Each is asked by the rows, the total, the file and a connected model, and
where a place is private also by a person who may not open it."""
import json

import pytest

from conftest import M, tree_org
from dmstree import doc, folder, link, package, pdf, read, ref, space
from nova import export, listing, mcp, owners, query, query_help, views as viewmod
from nova.query import QueryError
from test_delete_record import crate, h as crates, shelf, to  # noqa: F401 - crates is a fixture
from test_dms_private_spaces import make_space, org  # noqa: F401 - org is a fixture
from test_dms_revision import _released_then_revised
from test_query import BINDER, SHEET, refused
from test_listing import _in_force

WHY = "Made twice"


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def delete(h, *refs, who="rana"):
    for r in refs:
        h.delete_record(M(h, who), r, WHY)
        assert h.is_gone(read(h, r)), r


def asked(h, src, who="rana") -> set[str]:
    """The records ``src`` finds, which are as many as it counts."""
    with h.db.reads_once(), h.definitions_read_once():   # as one page asks
        got = query.run(h, M(h, who), src, limit=200)
    refs = [ref(r) for r in got.rows]
    assert got.total == len(refs) == len(set(refs)), src
    return set(refs)


def every_way(h, src, who="rana") -> set[str]:
    """The records ``src`` finds: the same by its rows, its total, its file and a connected model."""
    me, found = M(h, who), asked(h, src, who)
    refs = [ref(r) for r in query.run(h, me, src, limit=200).rows]
    assert set(refs) == found, src
    out = mcp.call_tool(h, "core", me, "query_records", {"query": src, "limit": 200})["structuredContent"]
    assert [r["ref"] for r in out["records"]] == refs and out["total"] == len(refs), src
    file = export.query_list(h, me, src, "csv")
    assert file.count == len(refs), src
    said = file.body.decode()
    assert all(r.split("/")[1] in said for r in refs), src
    return found


def offered(h, who, src) -> str:
    """What is offered at the end of ``src``: what would be written, and the words beside it."""
    with h.db.reads_once(), h.definitions_read_once():
        return json.dumps([[i.put, i.words, i.note] for i in query_help.suggest(h, M(h, who), src, len(src)).items])


# ------------------------------------------------------------------------------------------- the core's mark, on any type
def test_a_deleted_record_is_in_no_row_total_file_or_answer_with_words_and_without(crates):  # noqa: F811
    h = crates
    s = shelf(h, "Top shelf")
    keep, lost = crate(h, "Marigold kept", s, near=to(s), kilos=5), crate(h, "Marigold lost", s, near=to(s), kilos=7)
    key = h.key_of(lost)
    both = ["type = Crate", 'type = Crate AND text ~ "marigold"', 'text ~ "marigold"', "type = Crate AND kilos >= 5 ORDER BY kilos DESC",
            f'type = Crate AND near = "{h.key_of(s)}"', 'type = Crate AND near.title = "Top shelf"', "updated > 2020-01-01 AND type != Shelf",
            "in folder \"Top shelf\"", "under \"Top shelf\" AND text ~ \"marigold\""]
    alone = [f"key = {key}", 'text ~ "marigold lost"', "type = Crate AND NOT kilos = 5", 'type = Crate AND name = "Marigold lost"']
    for src in both:
        assert {keep, lost} <= asked(h, src, "amara"), src
    for src in alone:
        assert asked(h, src, "amara") == {lost}, src
    assert every_way(h, both[1], "amara") == {keep, lost} and every_way(h, alone[0], "amara") == {lost}
    had = {src: asked(h, src, "amara") for src in both}
    delete(h, lost, who="liam")
    for src in both:
        assert asked(h, src, "amara") == had[src] - {lost}, src
    for src in alone:
        assert asked(h, src, "amara") == set(), src
    assert every_way(h, both[1], "amara") == every_way(h, both[2], "amara") == {keep} and every_way(h, alone[0], "amara") == set()
    h.restore_record(M(h, "amara"), lost)
    assert asked(h, f"key = {key}", "amara") == {lost}


def test_a_deleted_place_is_no_folder_by_its_name_its_key_or_its_address(crates):  # noqa: F811
    """Refused in the words for a name nothing has, whoever asks: who may read shelves, and Rana, who may not."""
    h = crates
    s = shelf(h, "Lost shelf")
    names = ("Lost shelf", h.key_of(s), s)
    for name in names:
        assert asked(h, f'in folder "{name}"', "amara") == set()       # there, and empty
    delete(h, s, who="liam")
    for who in ("amara", "rana"):
        for name in names:
            other = name.replace("Lost", "Last") if name == names[0] else "SHF-999" if name == names[1] else "Shelf/none"
            for word in ("in folder", "under"):
                (said, at), (missing, _) = refused(h, f'{word} "{name}"', who), refused(h, f'{word} "{other}"', who)
                assert said == missing.replace(other, name) and at == len(word) + 1, (who, name)
    assert "Lost shelf" not in offered(h, "amara", "under Los") and "Lost shelf" not in offered(h, "amara", "in folder ")
    h.restore_record(M(h, "amara"), s)
    assert "Lost shelf" in offered(h, "amara", "under Los") and "Lost shelf" in offered(h, "amara", "in folder ")


def test_no_suggestion_offers_a_deleted_record_by_its_name_or_its_key(crates):  # noqa: F811
    h = crates
    s = shelf(h, "Lost shelf")
    key = h.key_of(s)
    srcs = ("type = Crate AND near = ", "type = Crate AND near = Los", f"type = Crate AND near = {key}", f"key = {key}", f'key = "{key}')
    for src in srcs:
        assert key in offered(h, "amara", src), src
    delete(h, s, who="liam")
    for src in srcs:
        assert key not in offered(h, "amara", src) and "Lost" not in offered(h, "amara", src), src


def test_a_field_of_a_deleted_record_that_another_still_names_is_read_as_a_view_reads_it(crates):  # noqa: F811
    """A crate near a shelf that was deleted still names it: a chart by the shelf's title reads that title, and so does a query. The
    shelf's name finds no shelf to compare with, and its key, which still opens its page, does: both as in a list's filter."""
    h = crates
    s, other = shelf(h, "Lost shelf"), shelf(h, "Other shelf")
    r, _ = crate(h, "Blue crate", near=to(s)), crate(h, "Red crate", near=to(other))

    def view():
        w, wrong = viewmod.widget({"kind": "chart", "title": "T", "type": "Crate", "group_by": "near.title"}, 0)
        assert not wrong, wrong
        return viewmod.compute(h, M(h, "amara"), viewmod.View(id="t", title="T", widgets=[w]))[0]["counts"]

    def listed(value):
        lst = listing.parse(h, M(h, "amara"), h.record_type("Crate"), {"f.near": value})
        return {ref(x) for x in h.search_records(M(h, "amara"), "Crate", match=lst.match)}, bool(lst.problems)
    for _ in range(2):   # before it is deleted, and after
        assert view() == {"Lost shelf": 1, "Other shelf": 1}
        assert asked(h, 'type = Crate AND near.title = "Lost shelf"', "amara") == {r}
        assert asked(h, f"type = Crate AND near = {h.key_of(s)}", "amara") == {r} == listed(h.key_of(s))[0]
        if not h.is_gone(read(h, s)):
            assert asked(h, 'type = Crate AND near = "Lost shelf"', "amara") == {r}
            delete(h, s, who="liam")
    assert listed("Lost shelf")[1]
    said, missing = (refused(h, f'type = Crate AND near = "{n}"')[0] for n in ("Lost shelf", "Last shelf"))
    assert said == missing.replace("Last", "Lost") and said.startswith("Near: no shelf is called")


# ------------------------------------------------------------------------------------------- a lifecycle that puts a record aside
@pytest.fixture
def library(dms):
    """A space with a folder in it; in each a draft that stays and one that is discarded, and in the folder a folder removed."""
    h = dms
    h.sp = ref(space(h, "Library"))
    h.shelf = ref(folder(h, "sam", "Papers", h.sp))
    h.kept = [ref(doc(h, "sam", "Marigold kept", h.sp, keeper="sam")), ref(doc(h, "sam", "Marigold inside", h.shelf, keeper="sam"))]
    h.lost = [ref(doc(h, "sam", "Marigold lost", h.sp, keeper="sam")), ref(doc(h, "sam", "Discarded", h.shelf, keeper="sam"))]
    h.removed = ref(folder(h, "sam", "Marigold folder", h.shelf))
    h.space_words = 'under "Library"'
    return h


NOT_NAMED = ["type = Document", 'type = Document AND text ~ "marigold"', "type = Document AND status != draft", "type = Document AND state != draft",
             "type = Document AND status != discarded", "type = Document AND state != Discarded", "type = Document AND NOT status = discarded",
             "type = Document AND NOT (status = discarded OR status = draft)", "type = Document AND status not in (discarded)",
             "type = Document AND status in (draft, review, released)", "type = Document AND status is not empty",
             "type = Document AND title = discarded", 'type = Document AND title = "Discarded" AND status is not empty',
             'text ~ "discarded"', "type in (Document, DocumentFolder) AND NOT state in (removed, discarded)",
             "type = DocumentFolder", "type = DocumentFolder AND state != active", "type = Document AND (status = draft OR title = Discarded)",
             "type = Document AND ((status = discarded AND title = Nothing) OR title = Discarded)",
             # (these leave the state out, and what stands beside that names no state: it brings nothing back)
             'type = Document AND (status != discarded OR title in (Discarded, "Marigold lost"))',
             'type = Document AND (state != discarded OR title = Discarded)', 'type = Document AND (NOT status = discarded OR title = Discarded)',
             "type = Document AND (status not in (discarded) OR title = Discarded)",
             "type = Document AND NOT (status = discarded AND title != Discarded)"]


def test_nothing_put_aside_is_found_by_a_query_that_does_not_name_its_state(library):
    h = library
    first = {src: asked(h, src) for src in NOT_NAMED}
    aside = {*h.lost, h.removed}
    assert all(any(r in got for got in first.values()) for r in aside)       # (some of these found each of them before)
    delete(h, *h.lost, h.removed)
    for src, had in first.items():
        assert asked(h, src) == had - aside, src
    assert asked(h, "type = Document") >= set(h.kept)


def test_what_was_put_aside_is_found_by_the_name_of_that_state_as_a_list_filtered_by_it_finds_it(library):
    h = library
    delete(h, *h.lost, h.removed)

    def listed(rtype, *states):
        """A list that asks about those states (as ``test_dms_remove_folder.py`` has it)."""
        match = {"$in": ["$data.status", list(states)]}
        rows = h.search_records(M(h, "rana"), rtype, match=match, limit=None)
        assert h.count_records(M(h, "rana"), rtype, match=match) == len(rows)
        return {ref(r) for r in rows}
    lost = set(h.lost)
    for src in ("type = Document AND status = discarded", "type = Document AND state = Discarded", "type = Document AND state in (discarded)",
                "type = Document AND NOT status != discarded", "type = Document AND NOT state != discarded",
                "type = Document AND NOT (status != discarded OR title = Nothing)", "type = Document AND NOT (status != discarded AND title != Nothing)",
                "type = Document AND " + " AND ".join(["state = discarded", "(status = discarded OR title = Nothing)"] * 30)):
        assert asked(h, src) == lost == listed("Document", "discarded"), src
    assert asked(h, "type = DocumentFolder AND state = removed") == {h.removed} == listed("DocumentFolder", "removed")
    assert every_way(h, "state in (discarded, removed)") == {*lost, h.removed}                    # whatever the type
    assert asked(h, "type in (Document, DocumentFolder) AND state in (discarded, removed)") == {*lost, h.removed}
    assert asked(h, "type = Document AND status in (draft, discarded)") == listed("Document", "draft", "discarded") >= {*lost, *h.kept}
    assert every_way(h, 'type = Document AND status = discarded AND text ~ "marigold"') == {h.lost[0]}
    assert asked(h, 'type = Document AND status = discarded AND title != "Marigold lost"') == {h.lost[1]}
    # only what is said together with the state is said of what is put aside
    assert asked(h, 'type = Document AND ((status = discarded AND title = "Marigold lost") OR title in (Discarded, "Marigold kept"))') \
        == {h.lost[0], h.kept[0]}
    assert asked(h, 'type = Document AND (NOT (status != discarded OR title != "Marigold lost") OR title in (Discarded, "Marigold kept"))') \
        == {h.lost[0], h.kept[0]}
    first = [ref(r) for r in query.run(h, M(h, "rana"), "state in (discarded, removed) ORDER BY key", limit=2).rows]
    then = [ref(r) for r in query.run(h, M(h, "rana"), "state in (discarded, removed) ORDER BY key", limit=2, offset=2).rows]
    assert len(first) == 2 and {*first, *then} == {*lost, h.removed}                          # by pages too
    h.restore_record(M(h, "amara"), h.lost[0])
    assert asked(h, "type = Document AND status = discarded") == {h.lost[1]} and h.lost[0] in asked(h, "type = Document")


def test_the_state_of_a_record_that_is_only_named_brings_nothing_back(library):
    """``replaced_by.status = discarded`` is about the other record: a document that is itself put aside is not found by it."""
    h = library
    (one, other), aside = h.kept, h.lost[1]
    for r in (one, aside):
        h.db.records.update({"_id": r}, {"$set": {"data.replaced_by": {"reference": h.lost[0]}}})
    delete(h, *h.lost)
    assert asked(h, "type = Document AND replaced_by.status = discarded") == {one}
    assert asked(h, "type = Document AND replaced_by.status = discarded AND status = discarded") == {aside}
    assert other in asked(h, "type = Document")


def test_a_draft_no_reader_is_shown_is_not_brought_back_by_the_words_read_by_hand(library):
    """Liam is shown Sharps as it is in force, so its words are read by the hub and not by the index: beside such a record, and
    for that record itself, what is put aside stays out."""
    h = library
    d, _, _ = _released_then_revised(h)
    h.update_record(M(h, "sam"), d, {"title": "Zebra gloves"})
    lost = ref(doc(h, "sam", "Sharps list", h.sp, ("Sharps.pdf", pdf("sharps")), keeper="sam"))
    member = M(h, "liam")
    assert h._search_as_seen(member, ["Document"], "sharps", None)["by_hand"][0] == {d}
    assert asked(h, 'text ~ "sharps"', "liam") >= {d, lost}
    delete(h, lost)
    got = every_way(h, 'text ~ "sharps"', "liam")
    assert d in got and lost not in got
    assert asked(h, 'type = Document AND status = discarded AND text ~ "sharps"', "liam") == {lost}
    h.records.set_deleted(*d.split("/"), {"at": "2026-01-01T00:00:00Z", "by": "rana", "why": WHY})
    assert h._search_as_seen(member, ["Document"], "sharps", None)["by_hand"][0] == {d}      # (it would be, if nothing left it out)
    assert d not in asked(h, 'text ~ "sharps"', "liam") | asked(h, "type = Document", "liam") | asked(h, 'state = discarded', "liam")


# ------------------------------------------------------------------------------------------- folders
def test_a_folder_leaves_out_what_was_deleted_in_it_unless_its_state_is_named(library):
    h = library
    inside = {h.shelf, *h.kept, *h.lost, h.removed}
    assert asked(h, "under Library") == inside and asked(h, "in folder Papers") == {h.kept[1], h.lost[1], h.removed}
    delete(h, *h.lost, h.removed)
    assert asked(h, "under Library") == {h.shelf, *h.kept} and asked(h, "in folder Papers") == {h.kept[1]}
    assert asked(h, 'under Library AND text ~ "marigold"') == set(h.kept)
    assert asked(h, "under Library AND state in (discarded, removed)") == {*h.lost, h.removed}
    assert every_way(h, "in folder Papers AND type = Document AND status = discarded") == {h.lost[1]}
    assert asked(h, "type = Document AND status = discarded AND NOT in folder Papers") == {h.lost[0]}


def test_a_folder_that_was_removed_is_neither_found_nor_walked_through(library):
    """Deleting asks that a folder is empty, so nothing should be left in one: what is there all the same is not said to be under it."""
    h = library
    below = ref(folder(h, "sam", "Deep", h.removed))
    stray = ref(doc(h, "sam", "Stray", below, keeper="sam"))
    assert {below, stray} <= asked(h, "under Papers")
    h.db.records.update({"_id": h.removed}, {"$set": {"data.status": "removed"}})
    assert asked(h, "under Papers") == {h.kept[1], h.lost[1]}
    assert asked(h, "under Papers AND state = removed") == {h.removed}
    for name in ("Marigold folder", h.key_of(h.removed), h.removed):
        if name:
            said, missing = refused(h, f'in folder "{name}"', "rana")[0], refused(h, 'in folder "Marigold folter"', "rana")[0]
            assert said == missing.replace("Marigold folter", name) or "/" in name and "has the address" in said, name
    assert "Marigold folder" not in offered(h, "rana", "under Mari") and "Papers" in offered(h, "rana", "under Pap")


def test_a_folder_is_not_too_large_for_what_was_deleted_in_it(hub, monkeypatch):
    h = hub
    for src, t in ((BINDER, "Binder"), (SHEET, "Sheet")):
        _in_force(h, src, t)
    amara = M(h, "amara")
    b = ref(h.create_record(amara, "Binder", {"name": "Papers"}))
    made = [ref(h.create_record(amara, "Sheet", {"title": f"s{i}", "owned_by": link(b)})) for i in range(3)]
    monkeypatch.setattr(owners, "MAX_PLACES", 3)   # Papers itself, and the sheets, each of which may hold others
    assert refused(h, "under Papers")[0] == "'Papers' has more than 3 places below it: say a folder further down"
    h.db.records.update({"_id": made[0]}, {"$set": {"data.meta.deleted": {"at": "2026-01-01T00:00:00Z", "by": "amara", "why": WHY}}})
    assert asked(h, "under Papers", "amara") == asked(h, "in folder Papers", "amara") == set(made[1:])


def test_what_a_deleted_pattern_holds_stays_out_of_a_list(dms):
    from dmstree import proposal_template
    h = dms
    t = proposal_template(h)
    delete(h, t["notes"])
    listed = asked(h, "type = Document")
    assert t["notes"] not in listed and t["cover"] not in listed
    held = asked(h, f'type = Document AND under "{t["template"]}"')
    assert held == {t["cover"], t["tech"], t["annex"], t["cost"]}
    assert asked(h, f'type = Document AND status = discarded AND under "{t["template"]}"') == {t["notes"]}
    assert t["cover"] not in asked(h, "type = Document AND status in (draft, discarded)")


# ------------------------------------------------------------------------------------------- a private place
def test_who_may_not_open_a_private_space_learns_nothing_from_a_query_of_what_was_deleted_in_it(org):  # noqa: F811
    """Amara owns policy and Noor reads documents: Board papers lists neither, before and after what is in it is deleted."""
    h = org
    mine = make_space(h, "Board papers", private=True, people=["rana", "liam"])
    papers = ref(folder(h, "rana", "Merger papers", mine))
    memo = ref(doc(h, "rana", "Merger memo", papers))
    pkg = ref(package(h, "Merger file", mine, who="rana"))
    keys = {r: h.key_of(r) for r in (papers, memo, pkg)}

    def told(who) -> dict:
        """What each query says to ``who``: the rows and the total, or the error with its place; and what is offered."""
        out = {}
        for src in ("state in (discarded, removed)", "type = Document AND status = discarded", "type = DocumentFolder AND state = removed",
                    "type = DocumentFolder", 'text ~ "merger"', *(f"key = {k}" for k in keys.values() if k), 'under "Merger papers"',
                    'in folder "Board papers"', f'in folder "{papers}"', f'under "{pkg}"', f'type = Document AND replaced_by = "{memo}"',
                    'type = Document AND replaced_by = "Merger memo"', f'under "{keys[pkg]}"'):
            try:
                out[src] = asked(h, src, who)
            except QueryError as exc:
                out[src] = (exc.message, exc.pos)
        for src in ("under Mer", "under ", "type = Document AND replaced_by = Mer", *(f"key = {k}" for k in keys.values() if k)):
            out["offered " + src] = offered(h, who, src)
        return out
    never = {who: told(who) for who in ("amara", "noor")}
    was = told("liam")
    assert was["type = DocumentFolder"] >= {papers} and was['text ~ "merger"'] == {papers, memo, pkg} and "Merger" in was["offered under Mer"]
    for run in h.db.runs.find({"record": pkg, "status": "running"}):
        h.engine.cancel(M(h, "rana"), run["id"], "Not wanted")
    delete(h, memo, papers, pkg)
    for who, first in never.items():
        now = told(who)
        assert now == first, who                                      # not a word, a row or a number is different
        assert not {papers, memo, pkg} & every_way(h, "state in (discarded, removed) OR type = DocumentPackage", who)
        assert now["state in (discarded, removed)"] == set() and "Merger" not in str({k: v for k, v in now.items() if k.startswith("offered")})
        assert not {papers, memo, pkg} & {r for v in now.values() if isinstance(v, set) for r in v}
    now = told("liam")
    assert now["state in (discarded, removed)"] == {papers, memo} and now['text ~ "merger"'] == set() and "Merger" not in now["offered under Mer"]
    assert now['under "Merger papers"'] == never["amara"]['under "Merger papers"']      # said as to who never could open it
