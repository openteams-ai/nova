"""A field that a permission specification closes in one space and leaves open in another, at each kind of reader (#782): the record, a list
and its count, a search by words, a view's columns, filter, sort and group, an export, the history, the pages, the API, an agent's tool, the
record's title, words kept from a run, and a write (all invented)."""
import json

import pytest

from conftest import M
from dmstree import in_force, link, ref
from nova import export, field_lines, mcp, views_access, visibility
from nova.hub import Denied, NotFound
from test_by_space import NOVA, DESK, space, two  # noqa: F401 - two is a fixture
from test_field_lines import BILLING, PRICED, narrowed
from test_kept_in_a_place import places  # noqa: F401 - places is a fixture
from test_module_added_pages import _get

OPEN, SHUT = "Walnut", "Juniper"
TEXT = {**PRICED, "title": "{title} {price}",
        "field": [*PRICED["field"][:-1], {"name": "price", "label": "Price", "type": "string"}]}
SAID = {"view": DESK, "change": DESK}


@pytest.fixture
def shut(two):  # noqa: F811
    """``(hub, the quote in the yard, the one in the annex)``: the annex shows the price to the front desk alone, and Sam reads quotes there."""
    h, yard, _ = two
    in_force(h, TEXT)
    annex = space(h, "The annex", narrowed(h, "Annex", {"price": SAID}))
    a = ref(h.create_record(M(h, "sam"), "Quote", {"title": "Zephyr in the yard", "owned_by": link(yard), "price": OPEN}))
    b = ref(h.create_record(NOVA, "Quote", {"title": "Zephyr in the annex", "owned_by": link(annex), "price": SHUT}))
    return h, a, b


def prices(recs) -> list:
    return sorted(str(r.get("price")) for r in recs)


def test_the_record_and_a_list_hold_it_only_where_it_is_open(shut):
    h, a, b = shut
    sam = M(h, "sam")
    assert h.read_record(sam, a)["price"] == OPEN and "price" not in h.read_record(sam, b)
    assert prices(h.search_records(sam, "Quote")) == ["None", OPEN] and h.count_records(sam, "Quote") == 2


def test_a_search_by_words_finds_nothing_by_it_where_any_space_of_theirs_closes_it(shut):
    h, a, b = shut
    for who, found in (("sam", []), ("jo", [b])):
        got = [f"Quote/{r['id']}" for r in h.search_records(M(h, who), "Quote", text=SHUT)]
        assert got == found and h.count_records(M(h, who), "Quote", text=SHUT) == len(found), who
    assert not h.search_records(M(h, "sam"), "Quote", text=OPEN)   # nor where it is open: the stricter answer


def test_the_words_kept_for_a_search_hold_it_in_a_part_of_its_own(shut):
    h, _, b = shut
    parts = dict(h._search_parts(h.records.read(*b.split("/")))[0])
    assert "price" not in parts["_"] and parts[field_lines.class_of("Quote", "price")]["price"] == SHUT


def test_a_title_says_nothing_of_it(shut):
    h, a, b = shut
    for at in (a, b):
        title = h.title(h.records.read(*at.split("/")))
        assert OPEN not in title and SHUT not in title and "Zephyr" in title


def test_a_view_has_the_column_and_neither_filters_sorts_nor_groups_by_it(shut):
    h = shut[0]
    sam, rana = M(h, "sam"), M(h, "rana")
    w = {"kind": "list", "type": "Quote", "columns": [{"path": "title"}, {"path": "price"}], "sort": "price"}
    seen = views_access.seen_by(h, sam, w)
    assert seen.note is None and [c["path"] for c in seen.widget["columns"]] == ["title", "price"] and seen.widget["sort"] is None
    for more in ({"where": f"record.price == '{SHUT}'"}, {"kind": "chart", "group_by": "price"}, {"kind": "board", "group_by": "price"}):
        note = views_access.seen_by(h, sam, {**w, **more}).note
        assert note and "Price" not in note and "price" not in note, more
    assert views_access.seen_by(h, M(h, "jo"), {**w, "where": "record.price == 'x'"}).note is None


def test_a_column_that_every_space_of_theirs_closes_is_not_there(two):  # noqa: F811
    h = two[0]
    in_force(h, TEXT)
    space(h, "The annex", narrowed(h, "Annex", {"price": SAID}, (*DESK, BILLING, "agent-sponsor")))
    w = {"kind": "list", "type": "Quote", "columns": [{"path": "title"}, {"path": "price"}]}
    assert [c["path"] for c in views_access.seen_by(h, M(h, "sam"), w).widget["columns"]] == ["title", "price"]   # the yard shows it
    h.set_roles(M(h, "rana"), "jo", ["agent-sponsor"])   # Jo reads quotes in the annex and nowhere else
    if h.role_request("jo"):
        h.approve_roles(M(h, "amara"), "jo")
    narrow = views_access.seen_by(h, M(h, "jo"), w)
    assert narrow.note is None and [c["path"] for c in narrow.widget["columns"]] == ["title"]


def test_an_export_holds_it_only_where_it_is_open(shut):
    h, a, b = shut
    sam = M(h, "sam")
    rt = h.record_type("Quote")
    header, rows = export.list_table(h, sam, rt, h.search_records(sam, "Quote"))
    assert "Price" in header and sorted(r[header.index("Price")] for r in rows) == ["", OPEN]
    one = export.record(h, sam, b, "print").body.decode()
    assert SHUT not in one and "Price" not in one


def test_the_history_the_pages_and_the_api_hold_it_only_where_it_is_open(shut):
    h, a, b = shut
    sam = M(h, "sam")
    h.update_record(M(h, "jo"), b, {"price": "Sumac"})
    said = json.dumps(h.record_history(sam, b))
    assert SHUT not in said and "Sumac" not in said
    for page in (f"/records/{b}", f"/records/{b}?tab=history", f"/records/{b}?edit=1", f"/api/records/{b}", "/records/Quote",
                 "/records/Quote?q=Zephyr", "/api/records/Quote/%24export"):
        got = _get(h, "sam", page)
        assert SHUT not in got and "Sumac" not in got, page
    assert OPEN in _get(h, "sam", f"/records/{a}") and "Sumac" in _get(h, "jo", f"/records/{b}")


def test_an_agents_tool_holds_it_only_where_it_is_open(shut):
    h = shut[0]
    said = json.dumps(mcp.call_tool(h, "core", M(h, "sam"), "query_records", {"query": "type = Quote"}))
    assert SHUT not in said and "annex" in said
    asked = json.dumps(mcp.call_tool(h, "core", M(h, "sam"), "query_records", {"query": f"price = {SHUT}"}))
    assert "annex" not in asked


def test_words_kept_from_it_are_read_by_the_records_space(shut):
    h, a, b = shut
    cls = field_lines.class_of("Quote", "price")
    sam, jo = M(h, "sam"), M(h, "jo")
    assert h.reads_class(sam, cls, a) and not h.reads_class(sam, cls, b) and h.reads_class(jo, cls, b)
    viewer = visibility.Viewer(h, sam)
    assert viewer.missing({cls}, viewer.under(b)) == [cls] and not viewer.missing({cls}, viewer.under(a))
    assert h._class_label(cls) == "Price of quotes"


def test_a_change_is_refused_where_it_is_closed(shut):
    h, a, b = shut
    sam = M(h, "sam")
    h.update_record(sam, a, {"price": "Larch"})
    with pytest.raises(Denied):
        h.update_record(sam, b, {"price": "Larch"})
    h.update_record(M(h, "jo"), b, {"price": "Larch"})
    before = h.records.read(*a.split("/"))   # a change that also takes the record where the field is closed to its writer
    after = {**before, "price": "Cedar", "owned_by": h.records.read(*b.split("/"))["owned_by"]}
    with pytest.raises(Denied):
        visibility.guard_write(h, sam, h.record_type("Quote"), before, after)


def test_a_file_in_it_is_not_downloaded_where_it_is_closed(two):  # noqa: F811
    h, yard, _ = two
    in_force(h, {**TEXT, "field": [*TEXT["field"], {"name": "drawing", "label": "Drawing", "type": "attachment"}]})
    annex = space(h, "The annex", narrowed(h, "Annex", {"drawing": SAID}))
    got = {}
    for at in (yard, annex):
        held = h.add_file(NOVA, "Quote", f"plan of {at}".encode(), "plan.txt", "text/plain")
        rec = ref(h.create_record(NOVA, "Quote", {"title": "Zephyr", "owned_by": link(at), "drawing": held}))
        got[at] = rec, h.records.read(*rec.split("/"))["drawing"]["blob"]
    sam = M(h, "sam")
    assert h.may_read_file(sam, *got[yard]) and h.read_file(sam, *got[yard])
    assert not h.may_read_file(sam, *got[annex]) and h.may_read_file(M(h, "jo"), *got[annex])
    with pytest.raises(NotFound):
        h.read_file(sam, *got[annex])
