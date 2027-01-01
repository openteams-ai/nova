"""The Details widget on a record's page (issue #766): many fields in one block. What is refused, what a reader is shown, what reads
a screen's fields counts those in a block, and the canvas keeps the text.

Walked on a yard's berths, whose mooring fee only some read."""
import json
import re

import pytest

import specs
from conftest import M
from nova import export, remarks, schema, schema_export, screens
from nova.web.server import App
from nova.workflows import DefinitionError
from test_module_added_pages import _get
from test_screen_canvas import BERTH, checked, in_force, mine, opened, saved_unchanged, saves, yard_of
from test_screen_layout import a_screen, at, refused
from test_screens import put

pytestmark = pytest.mark.usefixtures("field_lists_of_old")


def details(*fields, **over) -> dict:
    return {"widget": "details", "title": "At a glance", "fields": list(fields), **over}


def page_screen(*entries, **over) -> dict:
    return {"id": "berth-view", "title": "Berth", "for": "Berth", "shows": True,
            "tab": [{"label": "Main", "fields": list(entries)}], **over}


# ---------------------------------------------------------------------------------------- the text
def test_a_block_is_read_in_its_place_and_its_fields_are_counted():
    sc = screens.parse(json.dumps(page_screen("name", details("depth", "name"), "since")))
    tab = sc.tabs[0]
    assert [x if isinstance(x, str) else x["fields"] for x in schema.screen_items(tab)] == ["name", ["depth", "name"], "since"]
    assert tab["fields"] == ["name", "since"] and sc.fields == ["name", "depth", "since"]
    assert schema.entry_names(page_screen(details("depth", "name"), "name")["tab"][0]["fields"]) == ["depth", "name"]
    only = screens.parse(json.dumps(page_screen(details("depth"))))
    assert only.fields == ["depth"]


def test_a_placed_tab_reads_a_block_where_it_stands():
    sc = screens.parse(json.dumps(page_screen({"field": "since", "at": at(0, 8)}, details("depth", at=at(0, 0, 12, 6)))))
    assert sc.fields == ["depth", "since"] and schema.placed(sc.tabs)
    assert "cells something else has" in refused(page_screen({"field": "since", "at": at(0, 0)}, details("depth", at=at(0, 1))))


@pytest.mark.parametrize("entry, says", [
    ({"widget": "chart", "fields": ["name"]}, "there is no widget 'chart' (a screen has: details, list, board, number, picture)"),
    ({"widget": "details"}, "shows at least one field"),
    (details(), "shows at least one field"),
    (details("name", "name"), "has name twice"),
    (details("name", colour="red"), "has no key 'colour'"),
    (details("name", title=3), "title is text"),
    (details({"field": "name"}), "shows at least one field"),
    (details("name", width=13), "width is 1 to 12"),
])
def test_a_block_that_is_none_is_refused_in_words(entry, says):
    assert says in refused(page_screen(entry))


@pytest.mark.parametrize("over", [{"shows": False}, {}])
def test_a_screen_that_is_not_shown_takes_no_block(over):
    doc = {**a_screen(("A", [details("name")])), **over}
    assert "a screen with a widget is a record's page, which is shown, not filled in" in refused(doc)


def test_a_block_is_refused_on_a_form_of_a_type_and_on_a_type_s_own_screen(hub):
    put(hub, "type", BERTH)
    put(hub, "screen", page_screen(details("name", "depth", "since")))
    with pytest.raises(Exception) as err:
        put(hub, "type", {**BERTH, "screens": {"create": "berth-view"}})
    assert "it holds a widget, which only a record's page can" in str(getattr(err.value, "problems", err.value))
    own = {**BERTH, "screen": [{"id": "view", "on": ["view"], "fields": [details("name")]}]}
    with pytest.raises(DefinitionError) as err:
        schema.parse(json.dumps(own))
    assert "a widget is on a screen of its own" in " / ".join(err.value.problems)


def test_a_field_missing_or_renamed_in_a_block_is_found_like_any_other(hub):
    put(hub, "type", BERTH)
    put(hub, "screen", page_screen(details("name", "depth")))
    put(hub, "type", {**BERTH, "screens": {"view": "berth-view"}})
    renamed = {**BERTH, "screens": {"view": "berth-view"},
               "field": [{**f, "name": "draught"} if f["name"] == "depth" else f for f in BERTH["field"]]}
    with pytest.raises(Exception) as err:
        put(hub, "type", renamed)
    assert "Berth has no field 'depth'" in str(getattr(err.value, "problems", err.value))
    said = schema_export.schemas()["screen.json"]
    assert '"details"' in json.dumps(said)


# ---------------------------------------------------------------------------------------- the page
def page(hub, who, rec, query="") -> str:
    return str(App(hub, dev=True).page_record({"me": M(hub, who), "query": dict([query.split("=")]) if query else {}, "path": "/",
                                               "headers": {}}, "Berth", rec["id"]))


def block(html_: str) -> str:
    return "".join(re.findall(r'<div class="det">.*?</dl></div>', html_, re.S))


def kept_from_some(hub):
    """Berths anybody reads, with a mooring fee that ``rana`` may not, their page two Details blocks. Who may read the fee."""
    scheme = "correspondence"
    assert not hub.allowed(M(hub, "rana"), "view", ("scheme", scheme)) and hub.allowed(M(hub, "amara"), "view", ("scheme", scheme))
    kept = {**BERTH, "scheme": "drawings",
            "field": [*BERTH["field"], {"name": "mooring_fee", "label": "Mooring fee", "type": "number", "scheme": scheme, "empty": "No fee"},
                      {"name": "crane", "label": "Crane", "type": "string", "empty": "No crane"},
                      {"name": "note", "label": "Note", "type": "string"}]}
    put(hub, "type", kept)
    put(hub, "screen", page_screen(details("name", "mooring_fee", "depth", "crane", "note"),
                                   {"widget": "details", "title": "Money", "fields": ["mooring_fee"]}))
    put(hub, "type", {**kept, "screens": {"view": "berth-view"}})
    return "amara"


def test_a_reader_without_a_field_sees_neither_its_name_nor_a_gap_and_an_empty_block_is_not_there(hub):
    reader = kept_from_some(hub)
    rec = hub.create_record(M(hub, reader), "Berth", {"name": "North 4", "depth": 3, "mooring_fee": 850})
    theirs, ranas = page(hub, reader, rec), page(hub, "rana", rec)
    assert "Mooring fee" in block(theirs) and "Money" in block(theirs) and "850" in block(theirs)
    for words in ("Mooring fee", "mooring", "850", "Money"):
        assert words not in ranas, words
    labels = re.findall(r"<dt>(.*?)</dt>", block(ranas))
    assert labels == ["Name", "Depth", "Crane"]   # no place kept for the fee, and the empty note is left out
    assert "No crane" in block(ranas)


def test_the_block_holds_what_the_header_says_and_the_export_has_its_fields(hub):
    yard = {**BERTH, "screens": {"view": "berth-view"}}
    put(hub, "type", BERTH)
    put(hub, "screen", page_screen(details("name", "depth"), {"field": "since", "width": 6}))
    put(hub, "type", yard)
    rec = hub.create_record(M(hub, "amara"), "Berth", {"name": "North 4", "depth": 3})
    html_ = page(hub, "amara", rec)
    assert re.findall(r"<dt>(.*?)</dt>", block(html_)) == ["Name", "Depth"]
    assert "At a glance" in block(html_) and "<input" not in block(html_)
    rows = export.record_rows(hub, M(hub, "amara"), hub.record_type("Berth"), rec)
    assert [label for label, _ in rows[:2]] == ["Name", "Depth"]


def test_a_block_on_a_second_tab_is_there_and_a_tab_with_nothing_to_show_is_not(hub):
    reader = kept_from_some(hub)
    doc = page_screen("name", id="berth-view")
    doc["tab"] = [{"label": "Main", "fields": ["name"]}, {"label": "Money", "fields": [details("mooring_fee", title="")]}]
    put(hub, "screen", doc)
    rec = hub.create_record(M(hub, reader), "Berth", {"name": "North 4", "mooring_fee": 850})
    assert "850" in block(page(hub, reader, rec, "tab=screen-money"))
    ranas = page(hub, "rana", rec, "tab=screen-money")
    assert "screen-money" not in ranas and "850" not in ranas


# ---------------------------------------------------------------------------------------- the canvas
TABS = page_screen("name", details("depth", "since", width=6), {"field": "since", "width": 6})


def test_a_block_saved_unchanged_keeps_its_text_and_is_drawn_as_the_page_draws_it(hub):
    yard_of(hub, TABS, {**BERTH, "screens": {"view": "berth-view"}})
    got = opened(hub, "berth-view")
    assert got["doc"]["block"][1]["fields"] == ["depth", "since"]
    drawn = checked(hub, got["doc"], "berth-view")
    assert re.findall(r"<dt>(.*?)</dt>", drawn["widgets"][1]["html"]) == ["Depth", "Since"]
    assert saved_unchanged(hub, "berth-view") == in_force(hub, "screen", "berth-view")
    held = got["doc"]
    held["block"][1].update(title="", fields=["since", "depth"])
    source = checked(hub, held, "berth-view")["source"]
    assert remarks.raw(source)["tab"][0]["fields"][1] == {"widget": "details", "fields": ["since", "depth"], "width": 6}


@pytest.mark.parametrize("sent", [["name"], []], ids=["the block is sent", "the block is taken off"])
def test_a_field_the_person_may_not_read_is_not_named_on_the_canvas_and_stays_in_its_block(hub, sent):
    kept_from_some(hub)
    got = opened(hub, "berth-view")
    for words in ("mooring_fee", "Mooring fee"):
        assert words not in json.dumps(got)
    assert got["doc"]["block"][0]["fields"] == ["name", "~0", "depth", "crane", "note"]
    said = checked(hub, got["doc"], "berth-view")
    assert "mooring" not in json.dumps(said).lower() and "A field you can&#x27;t see" in said["widgets"][0]["html"]
    assert saved_unchanged(hub, "berth-view") == in_force(hub, "screen", "berth-view")
    held = got["doc"]
    if sent:
        held["block"][0]["fields"] = sent
    else:
        held["block"] = []
    source = checked(hub, held, "berth-view")["source"]
    assert "mooring" not in source
    assert saves(hub, screen="berth-view", **{"for": "Berth"}, source=source, keep="1")[0] == 303
    entries = remarks.raw(mine(hub, "berth-view")["source"])["tab"][0]["fields"]
    assert [x["fields"] for x in entries] == ([["name", "mooring_fee"], ["mooring_fee"]] if sent else [["mooring_fee"], ["mooring_fee"]])
