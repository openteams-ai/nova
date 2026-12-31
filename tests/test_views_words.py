"""A view's columns that are worked out for each line (``nova/views_words.py``): who has the record's work, and words chosen by
condition. Nobody is told by a cell what they may not see. Everything is invented."""

from datetime import datetime, timezone

from conftest import M
from nova import remarks, views_rows, visibility
from nova import views as viewmod
from nova.workflows import DefinitionError
from test_view_rows import _view, shop  # noqa: F401 - shop is a fixture
from test_where_a_record_is import open_item, yard  # noqa: F401 - yard is a fixture

SIZE = {"label": "Size", "cases": [{"when": "count(record.lines.*) > 1", "say": "{title}: several lines", "tone": "done"},
                                   {"say": "One line"}]}
MARGIN = {"label": "Margin", "cases": [{"when": "record.margin == '3.00'", "say": "Good"}, {"say": "Thin"}]}
HOLDER = {"label": "Who has it", "holder": True}


def _cells(hub, who, columns, **w):
    got = viewmod.compute(hub, M(hub, who), _view(hub, columns=columns, **{"rows": None, "sort": "title", **w}))[0]
    return [c["label"] for c in got["columns"]], [tuple(views_rows.cell(hub, got, r, c) for c in got["columns"]) for r in got["rows"]]


def test_the_words_of_the_first_condition_that_holds_with_the_line_s_own_values_in_them(shop):  # noqa: F811
    _, rows = _cells(shop, "amara", ["title", SIZE])
    assert rows == [("Bench order", "Bench order: several lines"), ("Paint order", "One line")]
    assert rows[0][1].tone == "done" and rows[1][1].tone == ""
    said = {"label": "What", "cases": [{"when": "row.needed_by == null", "say": "{row.item}, no date"}, {"say": "{row.item}"}]}
    _, rows = _cells(shop, "amara", [said], rows="lines", sort="row.item")
    assert [r[0] for r in rows] == ["Clamp, no date", "Primer", "Vise"]


def test_a_condition_on_a_field_the_reader_may_not_see_says_nothing_not_the_later_words(shop):  # noqa: F811
    assert _cells(shop, "amara", ["title", MARGIN])[1] == [("Bench order", "Good"), ("Paint order", "Thin")]
    labels, rows = _cells(shop, "noor", ["title", MARGIN])
    assert labels == ["Title"] and rows == [("Bench order",), ("Paint order",)]


def test_a_record_told_without_some_rows_has_an_empty_cell_where_the_condition_reads_them(shop):  # noqa: F811
    ledger = shop.records.create("Ledger", {"resourceType": "Ledger", "id": "held-back", "name": "Held back"})
    rec = shop.create_record(M(shop, "amara"), "Purchase", {"title": "Valve order", "lines": [{"item": "Valve", "amount": "3.00"}, {"item": "Seal", "amount": "1.00"}]})
    shop.records.update("Purchase", rec["id"], {**rec, "lines": [rec["lines"][0], {**rec["lines"][1], "account": {"reference": f"Ledger/{ledger['id']}"}}]})
    assert _cells(shop, "amara", ["title", SIZE])[1][-1] == ("Valve order", "Valve order: several lines")
    assert _cells(shop, "noor", ["title", SIZE])[1][-1] == ("Valve order", None)


def test_who_has_the_work_is_said_by_name_and_when_it_is_past_due(yard):  # noqa: F811
    hub, job = yard
    una = M(hub, "una")

    def cell():
        view = viewmod.parse(remarks.dumps({"id": "jobs", "title": "Jobs", "widget": [{"kind": "table", "type": "Job", "columns": [HOLDER]}]}), hub)
        got = viewmod.compute(hub, una, view)[0]
        return views_rows.cell(hub, got, got["rows"][0], got["columns"][0])
    item = open_item(hub, job)
    hub.db.items.c.update_one({"_id": item["id"]}, {"$set": {"claimed_by": "bo", "status": "claimed", "due_at": "2026-12-01T12:00:00Z"}})
    hub.engine._now = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    assert cell() == f"With {hub.member('bo')['name']}"
    hub.engine._now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
    assert cell() == f"With {hub.member('bo')['name']} · this step was due 2026-12-01, 2 days ago"


def test_somebody_who_may_not_see_the_work_is_told_nothing_of_who_has_it(yard, monkeypatch):  # noqa: F811
    hub, job = yard
    view = viewmod.parse(remarks.dumps({"id": "jobs", "title": "Jobs", "widget": [{"kind": "table", "type": "Job", "columns": [HOLDER]}]}), hub)
    said = lambda: [views_rows.cell(hub, got, r, got["columns"][0]) for got in viewmod.compute(hub, M(hub, "una"), view) for r in got["rows"]]  # noqa: E731
    assert said() != [None]
    monkeypatch.setattr(visibility, "may_see_item", lambda *a, **k: False)
    assert said() == [None]


def test_what_a_worked_out_column_cannot_be_is_said_when_the_view_is_checked(shop):  # noqa: F811
    def wrong(**w):
        try:
            return " ".join(shop.check_view(_view(shop, **{"rows": None, **w})))
        except DefinitionError as exc:
            return " ".join(exc.problems)

    def case(when):
        return [{"label": "X", "cases": [{"when": when, "say": "y"}]}]
    assert "when:" in wrong(columns=case("record.due =="))
    assert "no field" in wrong(columns=case("record.nothing == 1"))
    assert "only the last case" in wrong(columns=[{"label": "X", "cases": [{"say": "a"}, {"say": "b"}]}])
    assert "$holder" in wrong(columns=["title", HOLDER], sort="$holder")
