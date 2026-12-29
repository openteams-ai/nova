"""What an advanced search knows of every record, whatever its type calls it (``nova/query.py``, part of #510): the day it is due and
whether it is finished, beside who has it; as conditions, in order, as columns, for a chat and for a picture's data. In the yard of
``test_due_and_assignee_of_any_type.py``, at 22:30 on December 10, 2026 in Halifax, where Finn has the claim and one chore is done."""
import json
import re

import pytest

from nova import data_request, mcp, query, query_help
from nova.query import QueryError
from test_due_and_assignee_of_any_type import yard  # noqa: F401 - a fixture
from test_module_added_pages import _get
from yardspace import CHORE, make


@pytest.fixture
def hub(yard):  # noqa: F811
    hub, ids = yard
    una, finn = hub.member("una"), hub.member("finn")
    ended = {**CHORE, "lifecycle": {**CHORE["lifecycle"], "terminal": ["done"]}}   # a chore that is done may be taken up again: its end is marked
    hub.approve(finn, "type", "Chore", hub.propose("type", una, json.dumps(ended), "where a chore ends")["version"])
    hub.assign(una, ids["Settle the scrape"], "finn")
    for state in ("doing", "done"):
        hub.move_record(una, ids["Sweep the slip"], state)
    return hub


def names(hub, src, who="una") -> list[str]:
    return [r["name"] for r in query.run(hub, hub.member(who), src, limit=100).rows]


@pytest.mark.parametrize("src, found", [
    ("due < today", ["Sound the slip"]),
    ("due = today", ["High water", "Settle the scrape", "Sweep the slip"]),                  # its day in the yard's own time zone
    ("due = today AND under Shelf", ["High water", "Settle the scrape"]),
    ("due <= today AND NOT finished", ["High water", "Settle the scrape", "Sound the slip"]),
    ("finished", ["Sweep the slip"]),
    ("finished = false AND due > today", ["Paint the bollards"]),
    ("assignee = finn AND due is not empty", ["Settle the scrape"]),
    ("assignee = me AND due is not empty AND due != 2026-12-10", ["Paint the bollards", "Sound the slip"]),
    ("type in (Chore, Tide) AND DUE = today", ["High water", "Sweep the slip"]),             # one calls it so and the other doesn't
    ("type = Tide AND due >= today AND by >= 2026-12-10", ["High water"]),
    ("type = Fault AND due is empty", ["Bent cleat"]),
    ("type = Chore AND due < 2026-12-11", ["Sweep the slip"])])
def test_a_query_asks_it_of_every_type_at_once(hub, src, found):
    assert sorted(names(hub, src)) == found


def test_a_list_is_in_the_order_of_what_is_due_and_what_has_no_date_is_last(hub):
    here = "type in (Chore, Tide, Sounding, Claim, Fault)"
    got = names(hub, f"{here} ORDER BY due, key")
    assert (got[0], set(got[1:4]), got[4], set(got[5:])) == (
        "Sound the slip", {"High water", "Settle the scrape", "Sweep the slip"}, "Paint the bollards", {"Prop the hull", "Bent cleat"})
    assert names(hub, f"{here} ORDER BY due DESC")[0] == "Paint the bollards"


@pytest.mark.parametrize("src, says", [
    ("due = soon", "Due: 'soon' is not a date"), ("assignee = nobody", "there is no member 'nobody'"), ("finished = perhaps", "is not yes or no"),
    ("due = me", "`due` is compared with"), ("due ORDER BY due", "what `due` is compared with is missing"),
    ("due < today ORDER BY assignee", "`assignee` cannot be ordered by"), ("type = Fault ORDER BY due", "no type here says when it is due")])
def test_one_that_cannot_be_read_says_why(hub, src, says):
    with pytest.raises(QueryError) as no:
        names(hub, src)
    assert says in no.value.message


def test_a_types_own_field_of_that_name_is_the_one_meant(hub):
    una, own = hub.member("una"), {
        "id": "Order", "label": "Order", "key": "ORD", "scheme": "yardwork", "title": "{name}", "owner": ["Basin"], "due": "by",
        "field": [{"name": "name", "required": True}, {"name": "owned_by", "label": "Kept in"}, {"name": "by", "type": "date"},
                  {"name": "due", "label": "Owed", "type": "number"}, {"name": "finished", "type": "choice", "choices": ["matt", "gloss"]}]}
    hub.approve(hub.member("finn"), "type", "Order", hub.propose("type", una, json.dumps(own), "what is on order")["version"])
    make(hub, "Order", "Varnish", next(f"Basin/{r['id']}" for r in hub.records.search("Basin", limit=None) if r["name"] == "Harbour"),
         by="2026-12-01", due=40, finished="gloss")
    assert names(hub, "type = Order AND due > 39 AND finished = gloss") == ["Varnish"]
    assert "Varnish" in names(hub, "due < today") and "Varnish" in names(hub, "type in (Order, Chore) AND due < today")
    offered = lambda src: [(i.put.strip(), i.note) for i in query_help.suggest(hub, una, src, len(src)).items]                 # noqa: E731
    assert offered("type = Order AND du") == [("due", "Owed, number")]                       # once, as the type has it
    assert offered("type in (Order, Chore) AND du") == [("due", "when it is due")] and offered("type = Order AND finished = gl")[0][0] == "gloss"


def test_a_date_kept_from_the_reader_is_neither_asked_by_nor_shown(hub):
    assert names(hub, "due < today", "kit") == [] and names(hub, "type = Sounding AND due is empty", "kit") == ["Sound the slip"]
    got = mcp._query(hub, hub.member("kit"), {"query": "type = Sounding", "columns": ["due", "assignee"]})
    assert got["records"][0]["fields"] == {"assignee": hub.member("una")["name"]}
    assert got["notes"] == ["no field `due` on Sounding: that column is left out"]              # as of a field there is none of
    assert "2026-12-09" not in _get(hub, "kit", "/search/advanced?q=type+%3D+Sounding&cols=due,assignee")
    (one,) = data_request.run(hub, hub.member("kit"), data_request.parse([{"place": "everywhere", "query": "type = Sounding", "columns": "record, due"}]), None)
    assert one.rows == [{"record": "Sound the slip", "due": None}]


def test_a_chat_is_told_what_is_late_and_who_has_it_whatever_the_type(hub):
    una, finn = (hub.member(m)["name"] for m in ("una", "finn"))
    got = mcp._query(hub, hub.member("una"), {"query": "due <= today AND NOT finished ORDER BY due, key", "columns": ["assignee", "due"]})
    said = {r["title"]: (r["fields"]["assignee"], r["fields"]["due"]) for r in got["records"]}
    assert said == {"Sound the slip": (una, "2026-12-09"), "High water": (una, "2026-12-11T02:45:00Z"), "Settle the scrape": (finn, "2026-12-10")}
    assert "notes" not in got                                                                # (a time is given whole, as any time is to a chat)


def test_the_search_page_shows_them_and_its_form_offers_them(hub):
    page = _get(hub, "una", "/search/advanced?q=due+%3C%3D+today+AND+NOT+finished&cols=assignee,due")
    heads = lambda page: re.findall(r"<th>(.*?)</th>", page)                                                                        # noqa: E731
    assert heads(page)[-2:] == ["Assignee", "Due"] and hub.member("finn")["name"] in page and "2026-12-09" in page
    form = _get(hub, "una", "/search/advanced?q=assignee+%3D+me+AND+finished+%3D+false")
    assert '<option value="finn"' in form or f'>{hub.member("finn")["name"]}</option>' in form
    assert all(f'<option value="{n}"' in form for n in ("assignee", "due", "finished"))
    plain = _get(hub, "una", "/search/advanced?q=due+%3D+today")                             # without being asked for, no more columns than before
    assert heads(plain)[-1] == "Updated" and "Assignee" not in heads(plain)


def test_they_are_offered_as_a_query_is_typed(hub):
    put = lambda src: [i.put.strip() for i in query_help.suggest(hub, hub.member("una"), src, len(src)).items]                # noqa: E731
    assert {"assignee", "due", "finished"} <= set(put("")) and put("type = Chore AND du") == ["due"]   # once, where the type has its own
    assert put("assignee = ")[0] == "me" and put("due <= ")[0] == "today" and put("finished = ") == ["true", "false"]
    assert "due" in put("due < today ORDER BY ") and "assignee" not in put("due < today ORDER BY ")


def test_a_pictures_data_has_them_as_values_and_groups(hub):
    una, finn = (hub.member(m)["name"] for m in ("una", "finn"))
    asked = lambda **r: data_request.run(hub, hub.member("una"), data_request.parse([{"place": "everywhere", **r}]), None)[0]   # noqa: E731
    rows = asked(query="due = today ORDER BY key", columns="record, assignee, due, finished").rows
    assert {r["record"]: (r["assignee"], r["due"], r["finished"]) for r in rows} == {
        "Sweep the slip": (una, "2026-12-10", True), "High water": (una, "2026-12-10", False), "Settle the scrape": (finn, "2026-12-10", False)}
    by = asked(query="due is not empty", by="assignee", totals="count")
    assert {tuple(r.values()) for r in by.rows} == {(una, 4), (finn, 1)}
    assert [tuple(r.values()) for r in asked(query="due is not empty", by="due", totals="count").rows] == [("2026-12-09", 1), ("2026-12-10", 3), ("2026-12-11", 1)]
