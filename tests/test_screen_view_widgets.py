"""A list, a board and a number on a record's page (issue #766, ``nova/screen_widgets.py``): other records, said as a view's widgets
say them, the record of the page being ``of``. A reader sees in them what a view would show that reader.

Walked on orchards and the prunings made to them. A pruning's fee and a orchard's discreet site are read by some alone."""
import html
import json
import re

import pytest

import specs
from conftest import M
from nova import remarks, schema, schema_export, screen_widgets, screens
from nova.web.server import App
from test_module_added_pages import _get
from test_screen_canvas import checked, in_force, opened, saved_unchanged
from test_screens import put
from test_store_batch import Trips

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

ORCHARD = {"id": "Orchard", "label": "Orchard", "plural": "Orchards", "key": "ORCH", "scheme": "drawings", "title": "{name}",
            "field": [{"name": "name", "label": "Name", "type": "string", "required": True},
                      {"name": "site", "label": "Site", "type": "string"},
                      {"name": "quiet_site", "label": "Quiet site", "type": "string", "scheme": "correspondence"}]}
PRUNING = {"id": "Pruning", "label": "Pruning", "plural": "Prunings", "key": "PRUN", "scheme": "drawings", "title": "{name}", "date": "day",
         "field": [{"name": "name", "label": "Name", "type": "string", "required": True},
                   {"name": "orchard", "label": "Orchard", "type": "reference", "target": "Orchard"},
                   {"name": "day", "label": "Day", "type": "date"},
                   {"name": "site", "label": "Site", "type": "string"},
                   {"name": "stage", "label": "Stage", "type": "choice", "choices": ["booked", "made"]},
                   {"name": "hours", "label": "Hours", "type": "number"},
                   {"name": "fee", "label": "Fee", "type": "number", "scheme": "correspondence"}]}


def listed(**over) -> dict:
    return {"widget": "list", "title": "Prunings", "type": "Pruning", "via": "orchard", "columns": ["title", "day"], **over}


def boarded(**over) -> dict:
    return {"widget": "board", "title": "By stage", "type": "Pruning", "via": "orchard", "group_by": "stage", **over}


def numbered(**over) -> dict:
    return {"widget": "number", "title": "How many", "type": "Pruning", "via": "orchard", **over}


def page_screen(*entries, **over) -> dict:
    return {"id": "orchard-page", "title": "Orchard", "for": "Orchard", "shows": True,
            "tab": [{"label": "Main", "fields": ["name", *entries]}], **over}


def office(hub, *entries):
    assert not hub.allowed(M(hub, "rana"), "view", ("scheme", "correspondence"))
    assert hub.allowed(M(hub, "amara"), "view", ("scheme", "correspondence"))
    put(hub, "type", ORCHARD, PRUNING)
    put(hub, "screen", page_screen(*entries))
    put(hub, "type", {**ORCHARD, "screens": {"view": "orchard-page"}})


def orchard(hub, name="Gagnon Orchard", **data):
    return hub.create_record(M(hub, "amara"), "Orchard", {"name": name, "site": "North", **data})


def pruning(hub, of, name, **data):
    return hub.create_record(M(hub, "amara"), "Pruning", {"name": name, "orchard": f"Orchard/{of['id']}", "stage": "booked", **data})


def page(hub, who, rec, query="") -> str:
    return str(App(hub, dev=True).page_record({"me": M(hub, who), "query": dict([query.split("=")]) if query else {}, "path": "/",
                                               "headers": {}}, "Orchard", rec["id"]))


def blocks(html_: str) -> list[str]:
    """Each list, board or number of the page, as HTML (one stands in a row of the page's table, and holds no row of its own)."""
    return [p.split("</td></tr>")[0] for p in html_.split('<div class="scr-listed">')[1:]]


def widgets(html_: str) -> list[str]:
    """What each says, in words."""
    return [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", p)).split()) for p in blocks(html_)]


def number(html_: str) -> str:
    return re.search(r"<p class='stat'>(.*?)</p>", html_).group(1)


# ---------------------------------------------------------------------------------------- drawn
def test_each_is_drawn_with_the_records_that_point_at_this_one(hub):
    office(hub, listed(), boarded(), numbered(), numbered(title="Hours", measure="sum(hours)"))
    ours, theirs = orchard(hub), orchard(hub, "Roy Farm")
    pruning(hub, ours, "First call", hours=2)
    pruning(hub, ours, "Second call", hours=3, stage="made")
    pruning(hub, theirs, "Elsewhere", hours=50)
    got = page(hub, "amara", ours)
    lst, board, many, hours = widgets(got)
    assert lst.startswith("Prunings 2") and "First call" in lst and "Second call" in lst
    assert "By stage 2" in board and "Booked 1" in board and "Made 1" in board
    assert many.startswith("How many 2") and "Hours 5" in hours
    assert all("Elsewhere" not in w for w in (lst, board)) and got.count("Some records may not be shown.") == 1


def test_the_record_of_the_page_is_named_in_where_and_its_fields_are_compared_with(hub):
    office(hub, listed(where="record.site == of.site"))
    ours = orchard(hub, site="North")
    pruning(hub, ours, "At home", site="North")
    pruning(hub, ours, "Away", site="South")
    got = widgets(page(hub, "amara", ours))[0]
    assert "At home" in got and "Away" not in got


def test_one_with_nothing_says_so(hub):
    office(hub, listed(), listed(title="Own words", empty="No pruning yet."))
    first, second = widgets(page(hub, "amara", orchard(hub)))
    assert "Nothing yet." in first and "No pruning yet." in second


def test_twenty_lines_and_then_all_of_them(hub):
    office(hub, listed())
    ours = orchard(hub)
    for i in range(23):
        pruning(hub, ours, f"Call {i:02}")
    got = page(hub, "amara", ours)
    assert len(re.findall(r">Call \d\d<", blocks(got)[0])) == screen_widgets.LINES
    assert f'<a href="/records/Pruning?f.orchard=Orchard%2F{ours["id"]}">All of them' in got


def test_where_a_list_s_filters_can_t_say_it_the_rest_are_counted(hub):
    office(hub, listed(where="record.site == of.site or record.stage == 'made'"))
    ours = orchard(hub)
    for i in range(22):
        pruning(hub, ours, f"Call {i:02}", site="North")
    got = page(hub, "amara", ours)
    assert "2 more are not shown here." in got and "All of them" not in got


# ---------------------------------------------------------------------------------------- who may see what
def test_a_record_a_reader_may_not_open_is_in_no_line_column_or_number(hub):
    office(hub, listed(), boarded(), numbered(), numbered(title="Hours", measure="sum(hours)"))
    ours = orchard(hub)
    pruning(hub, ours, "Open call", hours=2)
    shut = pruning(hub, ours, "Closed call", hours=40, stage="made")
    with hub.db:   # only amara sees it from here on
        hub.write_limit(M(hub, "amara"), f"Pruning/{shut['id']}", "see", [M(hub, "amara")["id"]], [], "")
    got = page(hub, "rana", ours)
    lst, board, many, hours = widgets(got)
    assert lst.startswith("Prunings 1") and "Closed call" not in got and "made" not in board.lower()
    assert "By stage 1" in board
    assert many.startswith("How many 1") and "Hours 2" in hours
    assert widgets(page(hub, "amara", ours))[2].startswith("How many 2")


def test_a_field_a_reader_may_not_read_is_no_column_total_or_order(hub):
    office(hub, listed(columns=["title", "fee"], sort="fee"), numbered(title="Fees", measure="sum(fee)"),
           boarded(where="record.fee > 10"), listed(title="Plain", columns=["title"]))
    ours = orchard(hub)
    pruning(hub, ours, "Dear call", fee=7913, day="2026-05-09")
    pruning(hub, ours, "Cheap call", fee=6529, day="2026-05-02")
    mine = widgets(page(hub, "amara", ours))
    assert "7913" in mine[0] and mine[0].index("Cheap call") < mine[0].index("Dear call") and "14,442" in mine[1]
    got = page(hub, "rana", ours)
    lst, total, board, plain = widgets(got)
    assert not any(x in w for w in widgets(got) for x in ("7913", "6529", "14,442", "Fee "))
    assert re.findall("Dear call|Cheap call", lst) == re.findall("Dear call|Cheap call", plain) == ["Dear call", "Cheap call"]   # not by the fee
    assert "Not shown: needs access to correspondence records." in total and "Not shown" in board and "Cheap call" not in board


def test_the_page_s_own_field_a_reader_may_not_read_filters_nothing_for_them(hub):
    office(hub, listed(where="record.site == of.quiet_site"), numbered(where="record.site == of.quiet_site"))
    ours = orchard(hub, quiet_site="Cellar")
    pruning(hub, ours, "Below", site="Cellar")
    assert "Below" in widgets(page(hub, "amara", ours))[0]
    for said in widgets(page(hub, "rana", ours)):
        assert "Below" not in said and "Cellar" not in said
        assert "Not shown: needs access to correspondence records." in said


def test_the_canvas_names_no_field_of_the_page_s_record_that_its_reader_may_not_read(hub):
    office(hub, listed(where="record.site == of.quiet_site"))
    got = opened(hub, "orchard-page")
    assert "quiet" not in json.dumps(got).lower()
    assert saved_unchanged(hub, "orchard-page", "Orchard") == in_force(hub, "screen", "orchard-page")
    held = got["doc"]
    held["block"][1]["said"]["columns"] = ["title"]
    source = checked(hub, held, "orchard-page", "Orchard")["source"]
    assert "quiet" not in source and "of.~" in source


# ---------------------------------------------------------------------------------------- what is refused
@pytest.mark.parametrize("entry, says", [
    (listed(type=None), 'say which record type it shows ("type")'),
    (listed(colour="red"), "has no key 'colour'"),
    (listed(measure="sum(hours)"), "has no key 'measure'"),
    (boarded(group_by=None), "needs group_by"),
    (listed(where="record.site =="), "where:"),
    (numbered(width=13), "width is 1 to 12"),
])
def test_one_that_is_said_wrongly_is_refused_in_words(entry, says):
    from test_screen_layout import refused
    assert says in refused(page_screen({k: v for k, v in entry.items() if v is not None}))


@pytest.mark.parametrize("entry, says", [
    ({k: v for k, v in listed().items() if k != "via"}, 'say which field of Pruning points at the Orchard of the page ("via")'),
    (listed(via="day"), "not a reference"),
    (listed(type="Errand"), "there is no record type 'Errand'"),
    (listed(columns=["title", "weight"]), "Pruning has no field 'weight'"),
    (numbered(measure="sum(weight)"), "weight"),
])
def test_one_the_types_cannot_answer_is_refused_at_approval(hub, entry, says):
    put(hub, "type", ORCHARD, PRUNING)
    with pytest.raises(Exception) as err:
        put(hub, "screen", page_screen(entry))
    assert says in " / ".join(getattr(err.value, "problems", [str(err.value)]))


@pytest.mark.parametrize("over", [{"shows": False}, {}])
def test_a_screen_that_is_filled_in_takes_none(over):
    from test_screen_layout import a_screen, refused
    doc = {**a_screen(("A", [listed()])), **over}
    assert "a screen with a widget is a record's page, which is shown, not filled in" in refused(doc)


@pytest.mark.parametrize("name", ["create", "edit"])
def test_a_create_or_edit_screen_refuses_one(hub, name):
    office(hub, listed())
    with pytest.raises(Exception) as err:
        put(hub, "type", {**ORCHARD, "screens": {name: "orchard-page"}})
    assert "it holds a widget, which only a record's page can" in " / ".join(err.value.problems)


def test_the_schema_has_them():
    said = json.dumps(schema_export.schemas()["screen.json"])
    for name in screen_widgets.KINDS:
        assert f'"enum": ["{name}"]' in said


# ---------------------------------------------------------------------------------------- the page holds up
def test_one_that_cannot_be_drawn_says_so_and_the_page_is_there(hub, monkeypatch):
    office(hub, listed(), numbered())
    ours = orchard(hub)

    def broken(*a):
        raise KeyError("secret words")
    monkeypatch.setattr(screen_widgets, "drawn", broken)
    got = page(hub, "amara", ours)
    assert got.count("This part of the page can&#x27;t be shown.".replace("&#x27;", "'")) == 2
    assert "secret words" not in got and "Gagnon Orchard" in got


def test_the_page_asks_the_database_no_more_for_more_records(hub, monkeypatch):
    office(hub, listed(), boarded(), numbered())
    ours = orchard(hub)

    at = f"/records/Orchard/{ours['id']}"

    def asked() -> int:
        """The reads made while the three are worked out and drawn."""
        _get(hub, "rana", at)   # (what is kept between requests is read)
        trips, spent, real = Trips(monkeypatch), [], App._listing_block

        def counted(*args):
            before = trips.reads()
            out = real(*args)
            spent.append(trips.reads() - before)
            return out
        monkeypatch.setattr(App, "_listing_block", counted)
        _get(hub, "rana", at)
        monkeypatch.undo()
        assert len(spent) == 3
        return sum(spent)
    pruning(hub, ours, "Call 0")
    pruning(hub, ours, "Call 1")
    few = asked()
    for i in range(2, 18):
        pruning(hub, ours, f"Call {i}")
    assert asked() == few


# ---------------------------------------------------------------------------------------- the canvas
def test_a_screen_saved_unchanged_keeps_its_text_and_each_is_drawn_for_an_example(hub):
    office(hub, listed(), boarded(), numbered(measure="sum(hours)", width=6))
    ours = orchard(hub)
    pruning(hub, ours, "First call", hours=4)
    got = opened(hub, "orchard-page")
    drawn = checked(hub, got["doc"], "orchard-page", "Orchard")
    assert all("As on the page of Gagnon Orchard." in w["html"] and "First call" in w["html"] for w in drawn["widgets"][1:3])
    assert "<p class='stat'>4</p>" in drawn["widgets"][3]["html"]
    assert saved_unchanged(hub, "orchard-page", "Orchard") == in_force(hub, "screen", "orchard-page")
    prunings = next(t for t in got["lists"] if t["id"] == "Pruning")
    assert prunings["via"] == [["orchard", "Orchard"]] and ["fee", "Fee"] not in prunings["columns"]
    assert ["sum(hours)", "Total of hours"] in prunings["totals"] and "sum(fee)" not in json.dumps(prunings)
    held = got["doc"]
    held["block"][1]["said"] = {"type": "Pruning", "via": "orchard", "where": "", "columns": []}
    entry = remarks.raw(checked(hub, held, "orchard-page", "Orchard")["source"])["tab"][0]["fields"][1]
    assert entry == {"widget": "list", "title": "Prunings", "type": "Pruning", "via": "orchard"}
