"""A list's filters and sort, taken from its address and run in the database (``nova/listing.py``), and a member's
saved filters (``members.prefs.filters``): shown on the list page as chips each cleared alone, never over a field the
reader may not read, kept at most twenty, and offered on the list each was saved on, or, saved on the list of what a space holds,
under that space in the left panel."""

import html
import json
import re
import urllib.parse
from decimal import Decimal

import pytest

import panel_yard as py
from conftest import M, off_the_list, private, snapshot_onto, limit_field
from nova import listing
from nova import views as viewmod
from nova.hub import Denied, Invalid, NotFound
from nova.panel import Here
from test_list_in_a_space import ask
from nova.web.server import App
from test_module_added_pages import _at
from test_view_numbers import _lockbox, _customers
from test_web import call, server, token  # noqa: F401 - server is a fixture

CHORE = """id = "Chore"
scheme = "workshop-visits"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "status"
type = "choice"
choices = ["open", "review", "done"]
[[field]]
name = "priority"
type = "choice"
choices = ["low", "medium", "high", "urgent"]
[[field]]
name = "assignee"
type = "member"
[[field]]
name = "due"
type = "date"
[[field]]
name = "seen"
type = "datetime"
[[field]]
name = "points"
type = "number"
[[field]]
name = "flag"
type = "boolean"
[[field]]
name = "labels"
type = "string"
list = true
[[field]]
name = "cost"
type = "decimal"
scale = 2
[[field]]
name = "customer"
type = "reference"
target = ["Customer"]
rel = "subject"
[[field]]
name = "memo"
type = "string"
"""

DOSSIER = """id = "Dossier"
scheme = "workshop-service"
[[field]]
name = "title"
required = true
"""


def _in_force(hub, src, tid):
    hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])


@pytest.fixture
def chores(hub):
    """Six chores, written by a technician (who reads every class here), the newest last."""
    snapshot_onto(hub, "listing-chores", _six_chores)
    return hub


def _six_chores(hub):
    _in_force(hub, CHORE, "Chore")
    limit_field(hub, "Chore", "cost", "workshop-service")
    _in_force(hub, DOSSIER, "Dossier")
    amara = M(hub, "amara")
    rows = [
        {"title": "A", "status": "open", "priority": "low", "assignee": "sam", "due": "2026-01-10", "points": 3,
         "flag": True, "labels": ["red", "blue"], "cost": "10.00", "seen": "2026-01-10T09:30:00Z"},
        {"title": "B", "status": "review", "priority": "urgent", "assignee": "jo", "due": "2026-02-01",
         "points": 8, "flag": False, "labels": ["blue"], "cost": "250.50", "seen": "2026-02-01T23:00:00Z"},
        {"title": "C", "status": "done", "priority": "high", "assignee": "sam", "due": "2026-03-15",
         "points": 5, "cost": "99.99"},
        {"title": "D", "status": "open", "priority": "medium", "due": "2026-01-31", "points": 1, "flag": True},
        {"title": "E", "status": "review", "priority": "high", "assignee": "jo", "memo": "later"},
        {"title": "F", "status": "open"},
    ]
    for r in rows:
        hub.create_record(amara, "Chore", r)


def titles(hub, who, query, rtype="Chore"):
    lst = listing.parse(hub, M(hub, who), hub.record_type(rtype), query)
    recs = hub.search_records(M(hub, who), rtype, limit=None, match=lst.match, order=lst.order)
    return [r["title"] for r in recs], lst


def found(hub, query, who="amara"):
    return sorted(titles(hub, who, query)[0])


# ------------------------------------------------------------------------------------------------- each operator
def test_a_filter_with_values_keeps_the_records_holding_any_of_them(chores):
    assert found(chores, {"f.status": "open"}) == ["A", "D", "F"]
    assert found(chores, {"f.status": "open,review"}) == ["A", "B", "D", "E", "F"]
    assert found(chores, {"f.status": "OPEN, Done"}) == ["A", "C", "D", "F"]  # no case, spaces ignored


def test_a_filter_led_by_a_bang_keeps_the_records_holding_none_of_the_values(chores):
    assert found(chores, {"f.status": "!open,review"}) == ["C"]
    assert found(chores, {"f.assignee": "!sam"}) == ["B", "D", "E", "F"]  # one with no value holds none of them


def test_none_keeps_the_records_without_a_value_and_bang_none_those_with_one(chores):
    assert found(chores, {"f.assignee": "none"}) == ["D", "F"]
    assert found(chores, {"f.assignee": "!none"}) == ["A", "B", "C", "E"]
    assert found(chores, {"f.labels": "none"}) == ["C", "D", "E", "F"]  # a list: no items
    assert found(chores, {"f.due": "none"}) == ["E", "F"]
    assert found(chores, {"f.memo": "none"}) == ["A", "B", "C", "D", "F"]


def test_a_range_has_both_ends_in_and_either_may_be_open(chores):
    assert found(chores, {"f.due": "2026-01-01..2026-02-01"}) == ["A", "B", "D"]  # the end day is in
    assert found(chores, {"f.due": "2026-02-01.."}) == ["B", "C"]
    assert found(chores, {"f.due": "..2026-01-31"}) == ["A", "D"]
    assert found(chores, {"f.points": "3..5"}) == ["A", "C"]
    assert found(chores, {"f.points": "6.."}) == ["B"]
    assert found(chores, {"f.cost": "10..100"}) == ["A", "C"]  # a decimal, by value
    assert found(chores, {"f.due": "!2026-01-01..2026-02-01"}) == ["C", "E", "F"]  # outside it, or none


def test_a_date_for_a_time_field_is_the_whole_of_that_day(chores):
    assert found(chores, {"f.seen": "2026-02-01"}) == ["B"]  # 23:00 that day
    assert found(chores, {"f.seen": "..2026-02-01"}) == ["A", "B"]
    assert found(chores, {"f.seen": "2026-02-02.."}) == []


def test_today_is_the_organization_s_date_and_me_is_the_reader(chores, frozen_clock):
    today = chores.engine.now().date().isoformat()
    chores.create_record(M(chores, "amara"), "Chore", {"title": "G", "due": today, "assignee": "liam"})
    assert found(chores, {"f.due": f"{today}..{today}"}) == ["G"]
    assert found(chores, {"f.due": "today"}) == ["G"]
    assert found(chores, {"f.assignee": "me"}, who="liam") == ["G"]
    assert found(chores, {"f.assignee": "me"}, who="sam") == ["A", "C"]
    lst = titles(chores, "sam", {"f.assignee": "me"})[1]
    assert [c.words for c in lst.chips] == ["me"]


def test_me_is_the_same_member_in_a_view_and_in_a_list_filter(chores):
    """A member field keeps the member's id (a form, a stamp and an import all write it so), and ``me`` is that id in
    both: the records a view's ``record.assignee == me`` keeps are those ``f.assignee=me`` keeps."""
    src = ('id = "mine"\ntitle = "Mine"\n\n[[widget]]\nkind = "table"\ntitle = "Mine"\ntype = "Chore"\n'
           'where = "record.assignee == me"\ncolumns = ["title"]\nlimit = 100\n')
    chores.save_view(M(chores, "rana"), src)
    chores.create_record(M(chores, "amara"), "Chore", {"title": "G", "assignee": "liam"})
    for who, mine in (("sam", ["A", "C"]), ("jo", ["B", "E"]), ("liam", ["G"])):
        in_view = viewmod.compute(chores, M(chores, who), chores.view("mine"))[0]
        assert sorted(r["title"] for r in in_view["rows"]) == mine
        assert found(chores, {"f.assignee": "me"}, who=who) == mine
        assert found(chores, {"f.assignee": who}, who="amara") == mine  # naming them is the same as me
        assert found(chores, {"f.assignee": f"member:{who}"}, who="amara") == mine  # and so is the old way of writing it


def test_a_number_boolean_and_list_field_are_filtered_as_their_type(chores):
    assert found(chores, {"f.points": "3,8"}) == ["A", "B"]
    assert found(chores, {"f.flag": "yes"}) == ["A", "D"]
    assert found(chores, {"f.flag": "false"}) == ["B"]
    assert found(chores, {"f.labels": "blue"}) == ["A", "B"]  # any item
    assert found(chores, {"f.labels": "red,green"}) == ["A"]
    assert found(chores, {"f.labels": "!blue"}) == ["C", "D", "E", "F"]


def test_filters_on_different_fields_must_all_hold(chores):
    assert found(chores, {"f.status": "open,review", "f.assignee": "sam", "f.due": "..2026-01-15"}) == ["A"]
    assert found(chores, {"f.status": "done", "f.assignee": "jo"}) == []


def test_a_sort_runs_in_the_database_with_records_lacking_a_value_last_either_way(chores):
    assert titles(chores, "amara", {"sort": "due"})[0][:4] == ["A", "D", "B", "C"]
    assert titles(chores, "amara", {"sort": "-due"})[0][:4] == ["C", "B", "D", "A"]
    assert sorted(titles(chores, "amara", {"sort": "-due"})[0][-2:]) == ["E", "F"]  # none: last either way
    assert titles(chores, "amara", {"sort": "points"})[0][:4] == ["D", "A", "C", "B"]


def test_text_sorts_with_the_numbers_in_it_by_value_not_as_letters(chores):
    amara = M(chores, "amara")
    for t in ("Stage 10", "Stage 2", "Stage 0", "stage 11", "Stage 1"):
        chores.create_record(amara, "Chore", {"title": t, "memo": t})
    stages = [t for t in titles(chores, "amara", {"sort": "title"})[0] if t.lower().startswith("stage")]
    assert stages == ["Stage 0", "Stage 1", "Stage 2", "Stage 10", "stage 11"]
    backwards = [t for t in titles(chores, "amara", {"sort": "-title"})[0] if t.lower().startswith("stage")]
    assert backwards == stages[::-1]
    # a filter on the text still means what it said: the collation is the sort's alone
    assert found(chores, {"f.memo": "Stage 2"}) == ["Stage 2"]


def test_a_choice_sorts_in_the_order_its_choices_are_listed_not_by_the_alphabet(chores):
    order = titles(chores, "amara", {"sort": "-priority", "f.priority": "!none"})[0]
    assert order[0] == "B" and set(order[1:3]) == {"C", "E"} and order[3:] == ["D", "A"]  # urgent, high, medium, low
    low_first = titles(chores, "amara", {"sort": "priority", "f.priority": "!none"})[0]
    assert low_first[0] == "A" and low_first[-1] == "B"


def test_a_filter_and_a_sort_go_together_and_with_a_search_by_words(chores):
    assert titles(chores, "amara", {"f.status": "open,review", "sort": "-points"})[0][:3] == ["B", "A", "D"]
    lst = listing.parse(chores, M(chores, "amara"), chores.record_type("Chore"), {"f.status": "review"})
    recs = chores.search_records(M(chores, "amara"), "Chore", text="later", match=lst.match, order=lst.order,
                                 limit=None)
    assert [r["title"] for r in recs] == ["E"]


# ------------------------------------------------------------------------------------------------- what is refused
def test_a_value_a_field_does_not_take_is_left_out_and_said_in_words(chores):
    rt, amara = chores.record_type("Chore"), M(chores, "amara")
    for query, words in (
            ({"f.status": "finished"}, "Status: 'finished' is not one of its choices (open, review, done)"),
            ({"f.due": "next week"}, "Due: 'next week' is not a date (write it 2026-01-31)"),
            ({"f.points": "lots"}, "Points: 'lots' is not a number"),
            ({"f.flag": "maybe"}, "Flag: 'maybe' is not yes or no"),
            ({"f.assignee": "nobody-here"}, "Assignee: there is no member 'nobody-here'"),
            ({"f.labels": "1..2"}, "Labels: only a number, date or time is filtered by a range"),
            ({"f.due": "2026-02-01..2026-01-01"}, "Due: 2026-02-01 is after 2026-01-01"),
            ({"f.status": ""}, "Status: a value is missing"),
            ({"f.colour": "red"}, "Chores have no field 'colour' to filter by (its fields:"),
            ({"sort": "colour"}, "Chores cannot be sorted by 'colour'"),
            ({"sort": "labels"}, "Chores cannot be sorted by 'labels'")):
        lst = listing.parse(chores, amara, rt, query)
        assert any(p.startswith(words) for p in lst.problems), (query, lst.problems)
        if any(k.startswith("f.") and k[2:] in {f["name"] for f in rt.fields} for k in query):
            # a value that cannot be applied: kept as a chip, and the list shows none (never every one)
            assert [c.unresolved for c in lst.chips] == [True] and lst.match == {"$literal": False}, query
            assert titles(chores, "amara", query)[0] == [], query
        else:  # a field or a sort that does not exist: left out, said in words
            assert not lst.chips and lst.match is None, query


def test_a_value_that_cannot_be_applied_shows_no_rows_keeps_its_chip_and_stays_in_the_form(chores, server):
    tok = token(chores, "amara")
    chip = lambda page: page.split('aria-label="Filters on this list"', 1)[1].split("</nav>", 1)[0]
    for query, field, words in (("f.status=finished", "status", "'finished' is not one of its choices"),
                                ("f.due=next+week", "due", "'next week' is not a date"),
                                ("f.assignee=nobody-here", "assignee", "there is no member 'nobody-here'")):
        page = call(server, "GET", f"/records/Chore?{query}", tok)[1]
        assert "No chores match." in page and not re.search(r'<td><a href="/records/Chore/[^"]+">', page), query
        assert words.replace("'", "&#x27;") in page and 'class="chip on bad"' in chip(page), query
        assert f'<option value="{field}" selected>' in page and '<details class="addfilter" open>' in page, query
    page = call(server, "GET", "/records/Chore?f.status=open", tok)[1]  # a good value still filters
    assert 'class="chip on bad"' not in page and re.search(r'<td><a href="/records/Chore/[^"]+">', page)


def test_a_reader_never_filters_or_sorts_on_a_field_they_may_not_read(chores):
    """Jo reads visits and not service: the cost is service. Filtering by it would show which records have a high
    cost whatever is hidden of them, and sorting would show their order."""
    jo = M(chores, "jo")
    rt = chores.record_type("Chore")
    assert "cost" not in [f["name"] for f in listing.filterable(chores, jo, rt)]
    assert "cost" in [f["name"] for f in listing.filterable(chores, M(chores, "noor"), rt)]
    lst = listing.parse(chores, jo, rt, {"f.cost": "200..", "sort": "-cost"})
    assert lst.chips == [] and lst.sort is None and lst.match is None and lst.order is None
    assert lst.problems == ["You may not read Cost, so the list is not filtered by it.",
                            "You may not read Cost, so the list is not sorted by it."]
    names, _ = titles(chores, "jo", {"f.cost": "200..", "sort": "-cost"})
    assert sorted(names) == ["A", "B", "C", "D", "E", "F"]  # nothing was learned: every one is listed
    assert found(chores, {"f.cost": "200.."}, who="noor") == ["B"]


def test_a_value_a_restriction_withholds_from_the_reader_is_not_matched(chores):
    """A customer's directive withholds the records about them from everyone but one doctor: a filter reads what is
    withheld as nothing there, as a view does, so it cannot be used to find what they hold."""
    amara = M(chores, "amara")
    p1, p2 = _customers(chores)
    chores.create_record(amara, "Chore", {"title": "P1", "memo": "hers", "customer": {"reference": p1}})
    chores.create_record(amara, "Chore", {"title": "P2", "memo": "his", "customer": {"reference": p2}})
    _lockbox(chores, p1, withhold_classes=["workshop-visits"], allow_members=[{"reference": "Practitioner/amara"}])
    assert found(chores, {"f.memo": "hers"}, who="amara") == ["P1"]
    assert found(chores, {"f.memo": "hers"}, who="liam") == []
    assert found(chores, {"f.memo": "his"}, who="liam") == ["P2"]
    assert titles(chores, "liam", {"sort": "memo", "f.memo": "!none"})[0] == ["P2", "E"]  # P1 is not there to sort


# ------------------------------------------------------------------------------------------------- the page
def _page(server, hub, who, query):
    return call(server, "GET", f"/records/Chore?{urllib.parse.urlencode(query, safe=',:!.')}", token(hub, who))


def _rows(page):
    return re.findall(r'<td><a href="/records/Chore/[^"]+">([^<]+)</a></td>', page)


def test_the_list_page_filters_from_the_address_and_shows_each_filter_as_a_chip_cleared_alone(chores, server):
    code, page = _page(server, chores, "sam", {"f.status": "open,review", "f.assignee": "me", "sort": "-points"})
    assert code == 200
    assert sorted(_rows(page)) == ["A"] and 'aria-label="Filters on this list"' in page
    assert "Status: open, review" in page and "Assignee: me" in page and "Sorted by Points (high to low)" in page
    # each chip clears alone: its link keeps the others
    clear = re.findall(r'<a class="chip on" href="([^"]+)" title="Clear this filter" aria-label="Clear the filter ([^"]+)"', page)
    by = {label: href for href, label in clear}
    gone = by["Status: open, review"]
    assert "f.status" not in gone and "f.assignee=me" in gone and "sort=-points" in gone
    assert "f.assignee" not in by["Assignee: me"] and "f.status=open" in by["Assignee: me"] and "sort=-points" in by["Assignee: me"]
    # the address reproduces the list: opening it again lists the same
    again = call(server, "GET", gone.replace("&amp;", "&"), token(chores, "sam"))[1]
    assert "Status:" not in again.split('aria-label="Filters on this list"', 1)[1].split("</nav>", 1)[0]
    assert "Assignee: me" in again


def test_the_list_page_says_what_it_left_out_and_lists_all_when_a_field_may_not_be_read(chores, server):
    code, page = _page(server, chores, "jo", {"f.cost": "200.."})
    assert code == 200 and "You may not read Cost, so the list is not filtered by it." in page
    assert sorted(_rows(page)) == ["A", "B", "C", "D", "E", "F"]
    assert 'value="cost"' not in page and '<option value="cost">' not in page  # not offered either
    code, page = _page(server, chores, "noor", {"f.cost": "200.."})
    assert _rows(page) == ["B"] and "Cost: 200.." not in page and "Cost: from 200" in page


def test_the_filter_form_adds_a_filter_to_the_address(chores, server):
    import http.client
    tok = token(chores, "amara")
    host = server.removeprefix("http://")
    conn = http.client.HTTPConnection(host)
    conn.request("GET", "/records/Chore?add=status&value=done&sort=due", headers={"Authorization": f"Bearer {tok}"})
    resp = conn.getresponse()
    assert resp.status == 303 and resp.getheader("Location") == "/records/Chore?sort=due&f.status=done"
    page = call(server, "GET", resp.getheader("Location"), tok)[1]
    assert _rows(page) == ["C"] and "Status: done" in page


def test_a_list_with_no_match_says_so(chores, server):
    page = _page(server, chores, "amara", {"f.status": "done", "f.assignee": "jo"})[1]
    assert "No chores match." in page


# ------------------------------------------------------------------------------------------------- saved filters
def test_a_member_saves_renames_and_deletes_a_filter_kept_in_their_prefs(chores):
    sam = M(chores, "sam")
    row = chores.save_filter(sam, "  Mine,  open ", "Chore", {"f.status": "open,review", "f.assignee": "me",
                                                               "sort": "-priority", "q": "ignored"})
    assert row["name"] == "Mine, open" and row["type"] == "Chore"
    assert row["query"] == "f.status=open,review&f.assignee=me&sort=-priority"
    kept = chores.db.members.get("sam")["prefs"]["filters"]
    assert kept == [row] == chores.saved_filters("sam") and chores.preferences("sam")["theme"] == "system"
    assert chores.rename_filter(sam, row["id"], "Mine")["name"] == "Mine"
    assert [s["name"] for s in chores.saved_filters("sam")] == ["Mine"]
    assert chores.saved_filters("jo") == []  # their own: nobody else has it
    chores.delete_filter(sam, row["id"])
    assert chores.saved_filters("sam") == []
    actions = [ev["action"] for ev in chores.track.list(actor="sam")]
    assert {"member.filter_saved", "member.filter_renamed", "member.filter_deleted"} <= set(actions)
    saved = next(ev for ev in chores.track.list(actor="sam") if ev["action"] == "member.filter_saved")
    assert "open" not in str(saved["data"]) and saved["data"]["type"] == "Chore"  # which, never its values


def test_a_member_keeps_at_most_twenty_saved_filters_and_is_told_so_in_words(chores):
    sam = M(chores, "sam")
    for i in range(20):
        chores.save_filter(sam, f"List {i}", "Chore", {"f.points": str(i)})
    with pytest.raises(Invalid, match="^You already have 20 saved filters, the most there can be: delete one to "
                                      "save another.$"):
        chores.save_filter(sam, "One too many", "Chore", {"f.status": "open"})
    assert len(chores.saved_filters("sam")) == 20
    chores.delete_filter(sam, chores.saved_filters("sam")[0]["id"])
    chores.save_filter(sam, "One too many", "Chore", {"f.status": "open"})  # room again
    assert len(chores.saved_filters("sam")) == 20


def test_a_saved_filter_is_refused_for_a_type_the_member_may_not_read_and_for_nothing_to_keep(chores):
    jo = M(chores, "jo")  # reads visits, not service
    with pytest.raises(Denied, match="^Jo .* may not read dossiers, so cannot keep a filter of them$"):
        chores.save_filter(jo, "Dossiers", "Dossier", {"sort": "title"})
    with pytest.raises(Invalid, match="^there is no record type Nothing$"):
        chores.save_filter(jo, "x", "Nothing", {"f.a": "b"})
    with pytest.raises(Invalid, match="^There is nothing to save: filter or sort the list first.$"):
        chores.save_filter(jo, "Empty", "Chore", {"q": "x"})
    with pytest.raises(Invalid, match="^Status: 'finished' is not one of its choices"):
        chores.save_filter(jo, "Bad", "Chore", {"f.status": "finished"})
    with pytest.raises(Invalid, match="^You may not read Cost, so the list is not filtered by it.$"):
        chores.save_filter(jo, "Cost", "Chore", {"f.cost": "1.."})
    with pytest.raises(Invalid, match="^Give the saved filter a name.$"):
        chores.save_filter(jo, "  ", "Chore", {"f.status": "open"})
    with pytest.raises(Invalid, match="^A saved filter's name is at most 60 characters.$"):
        chores.save_filter(jo, "x" * 61, "Chore", {"f.status": "open"})
    chores.save_filter(jo, "Open", "Chore", {"f.status": "open"})
    with pytest.raises(Invalid, match="^You already have a saved filter named 'open': choose another name.$"):
        chores.save_filter(jo, "open", "Chore", {"f.status": "done"})
    assert [s["name"] for s in chores.saved_filters("jo")] == ["Open"]
    with pytest.raises(NotFound, match="^you have no such saved filter$"):
        chores.delete_filter(jo, "flt-nope")
    with pytest.raises(NotFound):
        chores.rename_filter(M(chores, "sam"), chores.saved_filters("jo")[0]["id"], "Mine now")  # not theirs


def saved_chips(page: str) -> dict[str, str]:
    """The saved filters a list offers over its records, by name, each with the address it opens."""
    got = re.findall(r'<nav class="filters" aria-label="Your saved filters of this list">(.*?)</nav>', page.split("<main", 1)[1], re.S)
    assert len(got) < 2
    return {html.unescape(name): html.unescape(href) for href, name in re.findall(r'<a class="chip" href="([^"]+)">([^<]+)</a>', "".join(got))}


def test_a_list_offers_the_filters_a_member_saved_on_it_each_opening_as_saved(chores, server):
    sam, tok = M(chores, "sam"), token(chores, "sam")
    lists = lambda who: saved_chips(call(server, "GET", "/records/Chore", token(chores, who))[1])   # noqa: E731
    assert lists("sam") == {}
    chores.save_filter(sam, "My open work", "Chore", {"f.status": "open", "f.assignee": "me"})
    chores.db.members.update({"_id": "sam"}, {"$push": {"prefs.filters": {
        "id": "flt-old", "name": "Old dossiers", "type": "Dossier", "query": "sort=title"}}})  # sam may not read them
    assert "My open work" not in call(server, "GET", "/", tok)[1]  # a filter is of its own list, not of every page
    assert lists("sam") == {"My open work": "/records/Chore?f.status=open&f.assignee=me"} and lists("jo") == {}  # nobody else's
    page = call(server, "GET", "/records/Chore", tok)[1]
    assert not chores.may_read(sam, "Dossier") and "Old dossiers" not in page  # kept, but not offered
    assert listing.links(chores, sam, "Dossier") == [] and [k["name"] for k in listing.links(chores, sam)] == ["My open work"]
    assert sorted(_rows(call(server, "GET", lists("sam")["My open work"], tok)[1])) == ["A"]  # it opens the list as it was saved


def test_the_saved_filters_page_saves_renames_and_deletes_and_says_why_it_refuses(chores, server):
    tok = token(chores, "sam")
    code, _ = call(server, "POST", "/me/filters", tok, form={"type": "Chore", "name": "Open ones",
                                                             "query": "f.status=open&sort=due"})
    assert code == 200 or code == 303
    rows = chores.saved_filters("sam")
    assert [s["name"] for s in rows] == ["Open ones"]
    page = call(server, "GET", "/me/filters", tok)[1]
    assert "Open ones" in page and f'/me/filters/{rows[0]["id"]}/rename' in page and "You have 1." in page
    code, page = call(server, "POST", f"/me/filters/{rows[0]['id']}/rename", tok, form={"name": "Open"})
    assert code == 200 and "Renamed." in page and chores.saved_filters("sam")[0]["name"] == "Open"
    code, page = call(server, "POST", "/me/filters", tok, form={"type": "Chore", "name": "x", "query": "f.status=zzz"})
    assert code == 422 and "is not one of its choices" in page
    code, page = call(server, "POST", f"/me/filters/{rows[0]['id']}/delete", tok, form={})
    assert code == 200 and "Deleted." in page and chores.saved_filters("sam") == []
    code, page = call(server, "POST", "/me/filters/flt-nope/delete", tok, form={})
    assert code == 422 and "you have no such saved filter" in page
    for i in range(20):
        chores.save_filter(M(chores, "sam"), f"L{i}", "Chore", {"f.points": str(i)})
    code, page = call(server, "POST", "/me/filters", tok, form={"type": "Chore", "name": "More", "query": "f.status=open"})
    assert code == 422 and "You already have 20 saved filters, the most there can be" in page


# ------------------------------------------------------------------------------------------------- a reference field
# Clients (each with a code, and a key of its own), and engagements of two kinds under one type, each of a client.
CLIENT_T = """id = "Client"
label = "Client"
plural = "Clients"
key = "CLT"
scheme = "workshop-visits"
title = "{name}"
[[field]]
name = "name"
required = true
[[field]]
name = "code"
required = true
key_code = true
"""
ENGAGEMENT_T = """id = "Engagement"
label = "Engagement"
plural = "Engagements"
abstract = true
scheme = "workshop-visits"
key = { from = "client.code" }
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "client"
label = "Client"
type = "reference"
target = "Client"
required = true
[[field]]
name = "status"
type = "choice"
choices = ["todo", "doing", "done"]
"""


@pytest.fixture
def firms(hub):
    """Four clients (two share a name) and an audit or a review for most of them."""
    hub.ids = snapshot_onto(hub, "listing-firms", _four_clients)
    return hub


def _four_clients(hub):
    for src in (CLIENT_T, ENGAGEMENT_T, 'id = "Audit"\nextends = "Engagement"\nlabel = "Audit"\nplural = "Audits"\n',
                'id = "Review"\nextends = "Engagement"\nlabel = "Review"\nplural = "Reviews"\n'):
        _in_force(hub, src, re.search(r'id = "(\w+)"', src).group(1))
    amara = M(hub, "amara")
    ids = {}
    for name, code in (("Website refresh", "WEB"), ("Operations", "OPS"), ("Twin", "TW1"), ("Twin", "TW2")):
        ids[code] = f"Client/{hub.create_record(amara, 'Client', {'name': name, 'code': code})['id']}"
    for kind, title, code in (("Audit", "Web audit", "WEB"), ("Audit", "Ops audit", "OPS"), ("Review", "Web review", "WEB"),
                              ("Review", "Twin review", "TW1")):
        hub.create_record(amara, kind, {"title": title, "client": {"reference": ids[code]}, "status": "todo"})
    return ids


def engaged(hub, query, rtype="Engagement"):
    got, lst = titles(hub, "amara", query, rtype)
    return sorted(got), lst


def test_a_reference_filter_takes_an_address_a_key_a_code_or_a_name(firms):
    web = firms.ids["WEB"]
    key = firms.key_of(web)
    assert key and key.startswith("CLT-")
    for typed in (web, key, key.lower(), "WEB", "web", "Website refresh", "website REFRESH", "refresh"):
        got, lst = engaged(firms, {"f.client": typed})
        assert got == ["Web audit", "Web review"], typed
        assert not lst.problems and [c.text for c in lst.chips] == [web]  # kept as the record's address
    assert engaged(firms, {"f.client": f"{web},{firms.ids['OPS']}"})[0] == ["Ops audit", "Web audit", "Web review"]
    assert engaged(firms, {"f.client": "!WEB"})[0] == ["Ops audit", "Twin review"]
    assert engaged(firms, {"f.client": "Website refresh, Operations"})[0] == ["Ops audit", "Web audit", "Web review"]
    assert engaged(firms, {"f.client": "WEB"}, "Audit")[0] == ["Web audit"]


def test_a_reference_filter_that_names_no_record_or_several_is_refused_in_words(firms):
    got, lst = engaged(firms, {"f.client": "Nowhere"})
    assert got == [] and [c.unresolved for c in lst.chips] == [True]  # asked for and not found: none is listed, never all
    assert lst.problems == ["Client: no client is called 'Nowhere': write its name, its key or its code, or pick one "
                            "from the list"]
    got, lst = engaged(firms, {"f.client": "Twin"})
    assert got == [] and [c.unresolved for c in lst.chips] == [True] and len(lst.problems) == 1
    assert lst.problems[0].startswith("Client: 2 clients match 'Twin' (Twin (CLT-")
    assert lst.problems[0].endswith("): write its key, or pick one from the list")
    assert engaged(firms, {"f.client": "TW2"})[0] == []  # the code picks the one the name could not
    got, lst = engaged(firms, {"f.client": "WEB,Nowhere"})  # one value that finds nothing: the whole filter shows none
    assert got == [] and lst.problems
    with pytest.raises(Invalid, match="no client is called 'Nowhere'"):  # and it cannot be saved
        firms.save_filter(M(firms, "amara"), "Lost", "Engagement", {"f.client": "Nowhere"})


def test_a_reference_filter_that_finds_nothing_shows_no_rows_keeps_its_chip_and_stays_in_the_form(firms, server):
    tok = token(firms, "amara")
    shown = lambda page: sorted(re.findall(r'<td><a href="/records/(?:Audit|Review)/[^"]+">([^<]+)</a></td>', page))
    chips = lambda page: page.split('aria-label="Filters on this list"', 1)[1].split("</nav>", 1)[0]
    # a name nobody has: the message, no rows (not every row), the chip kept, the filter in the form to correct
    page = call(server, "GET", "/records/Engagement?f.client=Nonesuch", tok)[1]
    assert shown(page) == [] and "No engagements match." in page
    assert "Client: no client is called &#x27;Nonesuch&#x27;: write its name, its key or its code, or pick one from the list" in page
    assert "Client: Nonesuch" in chips(page) and 'class="chip on bad"' in chips(page)
    assert '<details class="addfilter" open>' in page
    assert '<option value="client" selected>Client</option>' in page and 'value="Nonesuch"' in page
    assert re.search(r'<input type="hidden" name="f\.client" value="Nonesuch">', page)  # the address keeps it
    # an address with no record: the same, in words about the address
    page = call(server, "GET", "/records/Engagement?f.client=Client/zzz", tok)[1]
    assert shown(page) == []
    assert "Client: no client has the address &#x27;Client/zzz&#x27;: write its name, its key or its code" in page
    assert "Client: Client/zzz" in chips(page)
    # a good value still filters, and shows no message
    page = call(server, "GET", "/records/Engagement?f.client=Website+refresh", tok)[1]
    assert shown(page) == ["Web audit", "Web review"] and 'class="chip on bad"' not in page
    assert 'class="flash warning"' not in page
    # a good address too
    page = call(server, "GET", f"/records/Engagement?f.client={urllib.parse.quote(firms.ids['WEB'])}", tok)[1]
    assert shown(page) == ["Web audit", "Web review"]


MATTER_T = """id = "Matter"
label = "Matter"
plural = "Matters"
key = "MTR"
scheme = "workshop-visits"
title = "{name}"
[[field]]
name = "name"
required = true
[[field]]
name = "code"
required = true
key_code = true
[[field]]
name = "customer"
type = "reference"
target = ["Customer"]
rel = "subject"
"""
VAULT_T = """id = "Vault"
label = "Vault"
plural = "Vaults"
scheme = "workshop-service"
title = "{name}"
[[field]]
name = "name"
required = true
"""
BRIEF_T = """id = "Brief"
label = "Brief"
plural = "Briefs"
scheme = "workshop-visits"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "matter"
type = "reference"
target = ["Matter"]
[[field]]
name = "vault"
type = "reference"
target = ["Vault"]
"""


@pytest.fixture
def sealed(hub):
    """A matter in a file a directive withholds from all but one technician, one in an open file, a vault of a class
    the receptionist-grade reader cannot read, and a brief of each."""
    hub.ids = snapshot_onto(hub, "listing-sealed", _matters_and_briefs)
    return hub


def _matters_and_briefs(hub):
    for src in (MATTER_T, VAULT_T, BRIEF_T):
        _in_force(hub, src, re.search(r'id = "(\w+)"', src).group(1))
    amara = M(hub, "amara")
    p1, p2 = _customers(hub)
    ids = {}
    for name, code, customer in (("Sealed matter", "SEAL", p1), ("Open matter", "OPEN", p2)):
        ids[code] = f"Matter/{hub.create_record(amara, 'Matter', {'name': name, 'code': code, 'customer': {'reference': customer}})['id']}"
    ids["VAULT"] = f"Vault/{hub.create_record(amara, 'Vault', {'name': 'Strongroom'})['id']}"
    for title, code in (("Sealed brief", "SEAL"), ("Open brief", "OPEN")):
        hub.create_record(amara, "Brief", {"title": title, "matter": {"reference": ids[code]}, "vault": {"reference": ids["VAULT"]}})
    _lockbox(hub, p1, withhold_classes=["workshop-visits"], allow_members=[{"reference": "Practitioner/amara"}])
    return ids


def test_a_reference_filter_finds_no_record_the_reader_may_not_read_by_any_name_for_it(sealed):
    ids = sealed.ids
    key = sealed.key_of(ids["SEAL"])
    assert key and key.startswith("MTR-")
    for typed in (ids["SEAL"], key, key.lower(), "SEAL", "Sealed matter"):  # the one allowed to read it finds it
        got, lst = titles(sealed, "amara", {"f.matter": typed}, "Brief")
        assert got == ["Sealed brief"] and not lst.problems, typed
    gone, lst = titles(sealed, "amara", {"f.matter": "Nonesuch"}, "Brief")
    nothing = lst.problems[0]
    for typed in (ids["SEAL"], key, "SEAL", "Sealed matter"):  # to the others, it is no record, said as one that is not there
        got, lst = titles(sealed, "liam", {"f.matter": typed}, "Brief")
        assert got == [] and [c.unresolved for c in lst.chips] == [True], typed
        assert len(lst.problems) == 1 and lst.problems[0].startswith("Matter: no matter ")
        assert "SEAL" not in lst.problems[0].replace(f"'{typed}'", "")  # it names no more than what was typed
    assert titles(sealed, "liam", {"f.matter": ids["SEAL"]}, "Brief")[1].problems == \
        [f"Matter: no matter has the address {ids['SEAL']!r}: write its name, its key or its code, or pick one from the list"]
    assert titles(sealed, "liam", {"f.matter": "Nonesuch"}, "Brief")[1].problems == [nothing]
    assert titles(sealed, "liam", {"f.matter": ids["OPEN"]}, "Brief")[0] == ["Open brief"]  # an open one still works
    assert titles(sealed, "liam", {"f.matter": f"{ids['OPEN']},{ids['SEAL']}"}, "Brief")[0] == []  # one bad value: none shown
    # a record of a class they may not read is no record to them either
    assert titles(sealed, "amara", {"f.vault": ids["VAULT"]}, "Brief")[0] == ["Open brief", "Sealed brief"]
    for typed in (ids["VAULT"], "Strongroom"):
        got, lst = titles(sealed, "jo", {"f.vault": typed}, "Brief")
        assert got == [] and len(lst.problems) == 1 and lst.problems[0].startswith("Vault: no vault ")
    with pytest.raises(Invalid, match="no matter has the address"):  # and it cannot be saved
        sealed.save_filter(M(sealed, "liam"), "Peek", "Brief", {"f.matter": ids["SEAL"]})


def test_records_made_in_the_same_second_list_newest_first_every_time(sealed):
    amara = M(sealed, "amara")
    ids = sealed.ids
    for n in range(6):
        sealed.create_record(amara, "Brief", {"title": f"Later {n}", "matter": {"reference": ids["OPEN"]}, "vault": {"reference": ids["VAULT"]}})
    want = [f"Later {n}" for n in reversed(range(6))] + ["Open brief", "Sealed brief"]
    assert titles(sealed, "amara", {"f.vault": ids["VAULT"]}, "Brief")[0] == want
    assert sealed.search_records(M(sealed, "amara"), "Brief", limit=None)[0]["title"] == "Later 5"


def test_the_list_page_says_no_more_of_a_withheld_record_than_of_one_nothing_has(sealed, server):
    ids = sealed.ids
    key = sealed.key_of(ids["SEAL"])
    rows = lambda page: sorted(re.findall(r'<td><a href="/records/Brief/[^"]+">([^<]+)</a></td>', page))
    tok = token(sealed, "liam")
    page = call(server, "GET", f"/records/Brief?f.matter={urllib.parse.quote(ids['SEAL'])}", tok)[1]
    assert rows(page) == [] and f"no matter has the address &#x27;{ids['SEAL']}&#x27;" in page
    assert "Sealed" not in page and 'class="chip on bad"' in page
    for typed in (key, "SEAL", "Sealed+matter"):
        page = call(server, "GET", f"/records/Brief?f.matter={typed}", tok)[1]
        assert rows(page) == [] and "no matter is called" in page and "Sealed brief" not in page, typed
    page = call(server, "GET", f"/records/Brief?f.matter={urllib.parse.quote(ids['OPEN'])}", tok)[1]
    assert rows(page) == ["Open brief"] and 'class="chip on bad"' not in page
    page = call(server, "GET", f"/records/Brief?f.matter={urllib.parse.quote(ids['SEAL'])}", token(sealed, "amara"))[1]
    assert rows(page) == ["Sealed brief"]


def test_the_chip_of_a_reference_filter_says_the_records_name_and_key(firms, server):
    tok = token(firms, "amara")
    page = call(server, "GET", "/records/Engagement?f.client=Website+refresh", tok)[1]
    key = firms.key_of(firms.ids["WEB"])
    chips = page.split('aria-label="Filters on this list"', 1)[1].split("</nav>", 1)[0]
    assert f"Client: Website refresh ({key})" in chips and "Client/" not in re.sub(r'href="[^"]*"', "", chips)  # its name
    assert sorted(re.findall(r'<td><a href="/records/(?:Audit|Review)/[^"]+">([^<]+)</a></td>', page)) == ["Web audit", "Web review"]
    # what was typed is kept as the address, so renaming the client leaves a saved list working
    clear = re.search(r'href="([^"]+)" title="Clear this filter"', page).group(1)
    assert "f.client" not in clear
    page = call(server, "GET", "/records/Engagement?f.client=Nowhere", tok)[1]
    assert "Client: no client is called &#x27;Nowhere&#x27;" in page
    assert 'class="flash warning"' in page and "Web audit" not in page and "Ops audit" not in page  # none listed, and told why
    assert '<details class="addfilter" open>' in page  # the form is open to try again
    row = firms.save_filter(M(firms, "amara"), "Web work", "Engagement", {"f.client": "WEB"})
    assert row["query"] == "f.client=" + urllib.parse.quote(firms.ids["WEB"], safe=",:!.~")  # the address, not the code


def test_the_filter_form_offers_a_reference_fields_records_and_a_choices_options_to_pick(firms, server):
    tok = token(firms, "amara")
    page = call(server, "GET", "/records/Engagement", tok)[1]
    pick = re.search(r'<label data-filter-pick="client" hidden>.*?</label>', page, re.S).group(0)
    assert 'name="value.client"' in pick
    for code in ("WEB", "OPS", "TW1", "TW2"):
        assert f'<option value="{firms.ids[code]}">' in pick
    assert f"{firms.key_of(firms.ids['WEB'])} Website refresh</option>" in pick  # a picker names a record by its key first
    status = re.search(r'<label data-filter-pick="status" hidden>.*?</label>', page, re.S).group(0)
    assert [o for o in re.findall(r'<option value="([^"]*)">', status) if o] == ["todo", "doing", "done"]
    assert 'data-filter-pick="title"' not in page  # a text field has no list: the box to type in
    assert 'name="value"' in page and "data-filter-text" in page
    # the pick is sent as value.<field>: the form turns it into the filter, as the typed value does
    import http.client
    conn = http.client.HTTPConnection(server.removeprefix("http://"))
    got = {}
    for q in (f"add=client&value.client={urllib.parse.quote(firms.ids['WEB'])}", "add=client&value=WEB&value.client=",
              "add=status&value.status=todo"):
        conn.request("GET", "/records/Engagement?" + q, headers={"Authorization": f"Bearer {tok}"})
        resp = conn.getresponse()
        resp.read()
        got[q] = resp.getheader("Location")
    assert got[f"add=client&value.client={urllib.parse.quote(firms.ids['WEB'])}"] == \
        "/records/Engagement?f.client=" + urllib.parse.quote(firms.ids["WEB"], safe=",:!.~")
    assert got["add=client&value=WEB&value.client="] == "/records/Engagement?f.client=WEB"
    assert got["add=status&value.status=todo"] == "/records/Engagement?f.status=todo"


def test_a_saved_filter_belongs_to_the_list_it_was_saved_on(firms, server):
    """Rule: a saved filter is offered on its own list, never on another type's, not on one under it nor the one above it:
    Audit and Review, both under Engagement, share nothing."""
    amara, tok = M(firms, "amara"), token(firms, "amara")
    firms.save_filter(amara, "Web audits", "Audit", {"f.client": "WEB"})
    firms.save_filter(amara, "All the work", "Engagement", {"f.status": "todo"})

    def offers(path):
        page = call(server, "GET", path, tok)[1]
        got = list(saved_chips(page))
        assert [n for n in ("Web audits", "All the work") if n in page] == got, path   # and nowhere else on the page
        return got
    assert [offers(f"/records/{t}") for t in ("Audit", "Review", "Engagement")] == [["Web audits"], [], ["All the work"]] and offers("/") == []
    assert "Web audits" in call(server, "GET", "/me/filters", tok)[1]  # their page keeps every one, with its list
    assert [k["name"] for k in listing.links(firms, amara, "Audit")] == ["Web audits"]
    assert [k["name"] for k in listing.links(firms, amara)] == ["Web audits", "All the work"]


# ------------------------------------------------------------------------------------ a filter saved in a space
NO_PLACE = "^There is no such place to keep a filter of: save it from the list of a space you may open.$"


@pytest.fixture
def berths(tmp_path_factory, monkeypatch):
    """The yard with its spaces (``panel_yard``); ``berths.y``: what is in it, by name."""
    hub = py.a_hub(tmp_path_factory, monkeypatch)
    hub.y = py.yard(hub)
    return hub


def in_spaces(hub, who: str, **here) -> dict[str, list[tuple[str, list[str]]]]:
    """The saved filters in a person's left panel: under which space, by which heading, with the last thing under the space marked ``*``."""
    out = {}
    for space in hub.panel(M(hub, who), Here(**here)).spaces:
        for i, (heading, lines) in enumerate(space.parts or [], 1):
            if any(n.what == "filter" for n in lines):
                out.setdefault(hub.title(space.rec), []).append((heading + "*" * (i == len(space.parts)), [n.saved["name"] for n in lines]))
    return out


def save_in(hub, who: str, space: str, name: str, asks: str = "f.status=to-do") -> tuple[int, str]:
    """Save a filter with the form of the list of the space's tasks, as a browser sends it."""
    query = urllib.parse.urlencode({"in": space}) + "&" + asks
    page = ask(hub, who, f"/records/Task?{query}")[1]
    sent = html.unescape(re.search(r'action="/me/filters".*?name="query" value="([^"]*)"', page, re.S)[1])
    code, _, said = App(hub, dev=False).handle("POST", "/me/filters", {**_at(hub, who), "content-type": "application/x-www-form-urlencoded"},
                                               urllib.parse.urlencode({"type": "Task", "name": name, "query": sent}).encode())
    return code, said.decode()


def test_a_filter_saved_on_the_list_of_a_space_is_under_that_space_for_who_saved_it_and_nobody_else(berths):
    hub, y = berths, berths.y
    assert save_in(hub, "bo", y["Harbour project"], "To do here")[0] == 303
    hub.save_filter(M(hub, "bo"), "To do anywhere", "Task", {"f.status": "to-do"})
    row, _ = hub.saved_filters("bo")
    assert row["query"] == f"in={urllib.parse.quote(y['Harbour project'], safe='')}&f.status=to-do"
    for ref in (y["Harbour project"], y["Office manual"]):
        hub.panel_fold(M(hub, "bo"), [ref])
        for other in ("una", "mel", "yard-agent"):
            hub.panel_fold(M(hub, other), [ref])
    assert in_spaces(hub, "bo") == {"Harbour project": [("Your saved filters*", ["To do here"])]}   # last there, and in no other space
    assert [in_spaces(hub, who) for who in ("una", "mel", "yard-agent")] == [{}, {}, {}]
    assert "To do here" in ask(hub, "bo", "/")[1] and "To do here" not in ask(hub, "una", "/")[1]


def test_the_page_a_filter_of_a_space_leads_to_is_marked_as_its_line(berths):
    hub, y = berths, berths.y
    for name, asks in (("To do here", "f.status=to-do&sort=-title"), ("Under way", "f.status=in-progress")):
        assert save_in(hub, "bo", y["Harbour project"], name, asks)[0] == 303
    space = urllib.parse.quote(y["Harbour project"], safe="")
    first, second = (f"/records/Task?{s['query']}" for s in hub.saved_filters("bo"))
    lit = lambda path: [html.unescape(h) for h in py.marked(ask(hub, "bo", path)[1])]   # noqa: E731
    assert lit(first) == [first] and lit(second) == [second]
    assert lit(f"/records/Task?sort=-title&f.status=to-do&in={space}") == [first]   # whichever way round it is asked
    for path in (f"/records/Task?in={space}", f"/records/Task?in={space}&f.status=done", first + "&q=paint"):   # every task there, and another question
        assert lit(path) == [f"/records/Task?in={space}"], path
    assert lit("/records/Task?f.status=to-do&sort=-title") == []


def test_a_filter_of_a_space_is_no_chip_on_the_list_of_all_there_are(berths):
    hub, y = berths, berths.y
    save_in(hub, "bo", y["Harbour project"], "To do here")
    hub.save_filter(M(hub, "bo"), "To do anywhere", "Task", {"f.status": "to-do"})
    code, page = ask(hub, "bo", "/records/Task")
    assert code == 200 and saved_chips(page) == {"To do anywhere": "/records/Task?f.status=to-do"} and "To do here" not in page
    of_space = ask(hub, "bo", f"/records/Task?in={y['Harbour project']}")[1]
    assert "To do here" not in of_space.split("<main", 1)[1] and "To do here" in of_space   # there it is in the panel
    assert "To do anywhere" not in json.dumps(in_spaces(hub, "bo", ref=y["Harbour project"]))


def test_no_filter_is_kept_of_a_place_that_is_not_there_or_not_theirs_to_open(berths):
    hub, y = berths, berths.y
    private(hub, y["Harbour project"], people=["una"])
    asks = {"f.status": "to-do"}
    said = set()
    for place in (y["Harbour project"], y["Contracts"], "Space/no-such", "nonsense"):   # closed to them, in one that is, and none at all: one answer
        with pytest.raises(Invalid, match=NO_PLACE) as no:
            hub.save_filter(M(hub, "bo"), "Theirs", "Task", {"in": place, **asks})
        said.add(str(no.value))
        code, _, page = App(hub, dev=False).handle("POST", "/me/filters", {**_at(hub, "bo"), "content-type": "application/x-www-form-urlencoded"},
                                                   urllib.parse.urlencode({"type": "Task", "name": "Theirs", "query": f"in={place}&f.status=to-do"}).encode())
        assert code == 422 and "There is no such place to keep a filter of" in page.decode() and "Harbour project" not in page.decode()
    with pytest.raises(Invalid, match=NO_PLACE):   # nor of a kind that nothing is kept in a space of
        hub.save_filter(M(hub, "bo"), "Holders", "Holder", {"in": y["Office manual"], "f.berth": "C1"})
    assert len(said) == 1 and hub.saved_filters("bo") == []
    assert hub.save_filter(M(hub, "una"), "Mine", "Task", {"in": y["Harbour project"], **asks})["query"].startswith("in=")


def test_a_filter_of_a_space_goes_with_the_right_to_open_the_space_or_to_read_the_type(berths, monkeypatch):
    hub, y, bo = berths, berths.y, M(berths, "bo")
    for name, space in (("To do here", "Harbour project"), ("In the office", "Office manual")):
        save_in(hub, "bo", y[space], name)
        hub.panel_fold(bo, [y[space]])
    assert set(in_spaces(hub, "bo")) == {"Harbour project", "Office manual"}
    private(hub, y["Harbour project"], people=["una"])
    assert in_spaces(hub, "bo") == {"Office manual": [("Your saved filters*", ["In the office"])]}
    for path in ("/", "/records/Task", f"/records/{y['Harbour project']}"):
        page = ask(hub, "bo", path)[1]
        assert "In the office" in page and "To do here" not in page and "Harbour project" not in page, path
    gone, never = (ask(hub, "bo", f"/records/Task?in={ref}&f.status=to-do") for ref in (y["Harbour project"], "Space/no-such"))   # its old address
    assert gone[0] == never[0] == 404 and gone[1].replace(urllib.parse.quote(y["Harbour project"]), "") == never[1].replace("Space/no-such", "")
    off_the_list(hub, monkeypatch, ["Task"], "bo")
    assert in_spaces(hub, "bo") == {} and "In the office" not in ask(hub, "bo", "/")[1]
    assert "Office manual" in [hub.title(n.rec) for n in hub.panel(bo).spaces]   # the space is there as it was, with no word of what is not
    assert [s["name"] for s in hub.saved_filters("bo")] == ["To do here", "In the office"]   # kept: theirs again with the right


def test_the_filters_of_spaces_count_among_the_twenty(berths):
    hub, y, bo = berths, berths.y, M(berths, "bo")
    for i in range(20):
        hub.save_filter(bo, f"List {i}", "Task", {"f.title": f"n{i}", **({"in": y["Harbour project"]} if i % 2 else {})})
    code, page = save_in(hub, "bo", y["Harbour project"], "One too many")
    assert code == 422 and "You already have 20 saved filters, the most there can be" in page and len(hub.saved_filters("bo")) == 20
    assert in_spaces(hub, "bo", ref=y["Harbour project"]) == {"Harbour project": [("Your saved filters*", [f"List {i}" for i in range(1, 20, 2)])]}
