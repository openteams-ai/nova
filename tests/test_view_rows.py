"""A view over the rows of a table field (``nova/views_rows.py``): a line for each row, filtered, sorted, counted and
added up like records are, a column of days to a date, and only what the reader may see of any of it."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from conftest import M, limit_field
from nova import clock, remarks
from nova import views as viewmod
from test_view_numbers import _type

ORDER = '''id = "Purchase"
key = "PUR"
scheme = "workshop-service"
[[field]]
name = "title"
[[field]]
name = "due"
type = "date"
[[field]]
name = "margin"
type = "decimal"
scale = 2
[[field]]
name = "paid_on"
type = "date"
[[field]]
name = "lines"
type = "table"
[[field.column]]
name = "item"
[[field.column]]
name = "account"
type = "reference"
target = ["Ledger"]
[[field.column]]
name = "needed_by"
type = "date"
[[field.column]]
name = "buyer"
type = "member"
[[field.column]]
name = "amount"
type = "decimal"
scale = 2
'''

LEDGER = '''id = "Ledger"
key = "LDG"
scheme = "workshop-billing"
[[field]]
name = "name"
'''

FROZEN = datetime(2026, 12, 8, 17, 0, tzinfo=timezone.utc)
COLUMNS = ["title", {"path": "row.item"}, {"path": "row.needed_by"}, {"label": "Days left", "days_until": "row.needed_by"}]


def _purchase(hub, title, *lines, margin=None, **more):
    rec = hub.create_record(M(hub, "amara"), "Purchase", {"title": title, **more, "lines": [
        {"item": i, **({"needed_by": d} if d else {}), "amount": a} for i, d, a in lines]})
    if margin:   # billing's to write: put there as it is kept
        hub.records.update("Purchase", rec["id"], {**rec, "margin": margin})
    return rec


@pytest.fixture
def shop(hub, monkeypatch):
    monkeypatch.setattr(clock, "real", lambda: FROZEN)
    _type(hub, LEDGER, "Ledger")
    _type(hub, ORDER, "Purchase")
    for name in ("margin", "paid_on"):
        limit_field(hub, "Purchase", name, "workshop-billing")
    _purchase(hub, "Bench order", ("Vise", "2026-12-11", "40.00"), ("Clamp", None, "5.00"), margin="3.00", due="2026-12-10")
    _purchase(hub, "Paint order", ("Primer", "2026-12-01", "12.50"), margin="1.00")
    return hub


def _view(hub, **w):
    w = {"kind": "table", "type": "Purchase", "rows": "lines", "columns": COLUMNS, **w}
    return viewmod.parse(remarks.dumps({"id": "open-lines", "title": "Open lines", "widget": [w]}), hub)


def _show(hub, who="amara", **w):
    return viewmod.compute(hub, M(hub, who), _view(hub, **w))[0]


def _cells(hub, got):
    from nova import views_rows
    return [tuple(views_rows.cell(hub, got, r, c) for c in got["columns"]) for r in got["rows"]]


def test_each_row_is_a_line_with_its_record_s_fields_and_the_days_to_its_date(shop):
    got = _show(shop, sort="row.needed_by")
    assert got["total"] == 3
    assert _cells(shop, got) == [("Paint order", "Primer", "2026-12-01", -7), ("Bench order", "Vise", "2026-12-11", 3),
                                 ("Bench order", "Clamp", None, None)]
    assert [c["label"] for c in got["columns"]] == ["Title", "Item", "Needed by", "Days left"]
    assert len({r["id"] for r in got["rows"]}) == 2   # each line is its record's: the link goes there


def test_a_tool_is_answered_with_what_each_line_s_columns_say(shop):
    from nova import mcp
    got = _show(shop, sort="row.needed_by")
    said = mcp._row(shop, got, got["rows"][0])
    assert said == {"ref": f"Purchase/{got['rows'][0]['id']}", "Title": "Paint order", "Item": "Primer",
                    "Needed by": "2026-12-01", "Days left": -7}


def test_the_condition_reads_the_row_and_the_record_and_the_limit_and_number_are_the_lines(shop):
    got = _show(shop, where="row.needed_by != null and record.title == 'Bench order'")
    assert (got["total"], [r[1] for r in _cells(shop, got)]) == (1, ["Vise"])
    got = _show(shop, where="row.amount < 20", sort="row.amount", descending=True, limit=1)
    assert (got["total"], [r[1] for r in _cells(shop, got)]) == (2, ["Primer"])


def test_a_number_and_a_chart_count_and_add_up_the_rows(shop):
    got = _show(shop, kind="count", columns=[], measure="sum(row.amount)", where="row.needed_by != null")
    assert got["stat"] == "52.50"
    got = _show(shop, kind="chart", columns=[], group_by="row.item")
    assert got["counts"] == {"Vise": 1, "Clamp": 1, "Primer": 1}


def test_days_are_whole_days_from_today_where_the_organization_is(shop, monkeypatch):
    monkeypatch.setattr(clock, "real", lambda: datetime(2026, 12, 9, 2, 0, tzinfo=timezone.utc))   # still the 8th in Halifax
    assert shop.engine.zone().key == "America/Halifax"
    assert _cells(shop, _show(shop, sort="row.needed_by"))[1][3] == 3
    monkeypatch.setattr(clock, "real", lambda: datetime(2026, 12, 9, 5, 0, tzinfo=timezone.utc))
    assert _cells(shop, _show(shop, sort="row.needed_by"))[1][3] == 2


def test_a_record_s_date_counts_days_too(shop):
    shop_view = viewmod.parse(remarks.dumps({"id": "v", "title": "V", "widget": [
        {"kind": "table", "type": "Purchase", "columns": [{"days_until": "due"}]}]}), shop)
    got = viewmod.compute(shop, M(shop, "amara"), shop_view)[0]
    assert got["columns"][0]["label"] == "Days until due"
    assert sorted(r[0] for r in _cells(shop, got) if r[0] is not None) == [2]


def test_a_line_added_while_the_view_is_open_is_there_the_next_time_it_is_asked(shop):
    view = _view(shop)
    amara = M(shop, "amara")
    assert viewmod.compute(shop, amara, view)[0]["total"] == 3
    _purchase(shop, "Late order", ("Glue", "2026-12-20", "2.00"))
    assert viewmod.compute(shop, amara, view)[0]["total"] == 4


def test_a_record_the_reader_may_not_open_gives_no_line_to_count_or_add_up(shop, monkeypatch):
    kept = next(r for r in shop.search_records(M(shop, "amara"), "Purchase") if r["title"] == "Paint order")
    reach = type(shop.reach(M(shop, "liam")))
    keeps = reach.keeps_from
    monkeypatch.setattr(reach, "keeps_from", lambda self, rec: rec.get("id") == kept["id"] or keeps(self, rec))
    got = _show(shop, "noor", sort="row.amount")
    assert (got["total"], [r[1] for r in _cells(shop, got)]) == (2, ["Clamp", "Vise"])


def test_a_table_the_reader_may_not_read_is_not_listed_or_counted(shop):
    limit_field(shop, "Purchase", "lines", "workshop-billing")
    for kind in ("table", "count"):
        got = _show(shop, "noor", kind=kind, columns=COLUMNS if kind == "table" else [])
        assert got["note"] == "needs access to a field that not everyone may read" and not got["rows"] and not got["total"]
    assert _show(shop, "amara")["total"] == 3


def test_a_column_the_reader_may_not_read_is_left_out_and_orders_and_filters_nothing(shop):
    cols = [*COLUMNS, "margin", {"label": "Since paid", "days_until": "paid_on"}]
    theirs = _show(shop, "noor", columns=cols, sort="margin")
    assert [c["path"] for c in theirs["columns"]] == ["title", "lines.*.item", "lines.*.needed_by", "lines.*.needed_by"]
    assert theirs["sort"] is None and theirs["total"] == 3
    got = _show(shop, "noor", columns=cols, where="record.margin > 2")
    assert got["note"] == "needs access to a field that not everyone may read" and not got["rows"]
    assert [r[-2] for r in _cells(shop, _show(shop, "amara", columns=cols, sort="margin"))] == ["1.00", "3.00", "3.00"]


def test_a_row_about_a_record_the_reader_may_not_open_is_no_line_and_is_not_counted(shop):
    ledger = shop.records.create("Ledger", {"resourceType": "Ledger", "id": "held-back", "name": "Held back"})
    rec = _purchase(shop, "Wire order", ("Wire", "2026-12-09", "100.00"))
    shop.records.update("Purchase", rec["id"], {**rec, "lines": [
        {**rec["lines"][0], "account": {"reference": f"Ledger/{ledger['id']}"}}]})
    got = _show(shop, "noor", columns=["row.item", "row.account"], sort="row.amount")
    assert (got["total"], [r[0] for r in _cells(shop, got)]) == (3, ["Clamp", "Primer", "Vise"])
    assert got["aside"] == "rows about records you may not open are not counted"
    assert _show(shop, "noor", kind="count", columns=[], measure="sum(row.amount)")["stat"] == "57.50"
    assert _show(shop, "amara")["total"] == 4


def test_a_view_that_names_no_such_column_or_counts_days_to_no_date_is_told_so(shop):
    for w, said in (({"columns": ["row.colour"]}, "has no column 'colour'"),
                    ({"where": "row.colour == 'red'"}, "has no column 'colour'"),
                    ({"columns": [{"days_until": "row.item"}]}, "days_until counts to a date"),
                    ({"columns": [{"days_until": "title"}]}, "days_until counts to a date"),
                    ({"edit": True}, "edit is for a list of records"),
                    ({"kind": "board", "group_by": "title"}, "rows is for a table")):
        with pytest.raises(viewmod.DefinitionError) as err:
            _view(shop, **w)
        assert said in str(err.value.problems), (w, err.value.problems)


def test_the_form_s_pickers_write_and_read_a_row_column_s_condition():
    text = '{"id": "v", "title": "V", "widget": [{"type": "Purchase", "rows": "lines", "where": "row.amount < 20"}]}'
    doc = viewmod.doc_of(text)
    assert doc["widget"][0]["filter"] == {"match": "all", "rules": [{"path": "row.amount", "op": "<", "value": 20}]}
    assert viewmod.where_of(doc["widget"][0]["filter"]) == "row.amount < 20"


def test_no_read_is_made_for_each_row(shop, monkeypatch):
    from nova import store
    seen = []
    for name in ("find", "find_one", "aggregate"):
        real = getattr(store.Collection, name)
        monkeypatch.setattr(store.Collection, name,
                            lambda self, *a, _real=real, **k: (seen.append(self), _real(self, *a, **k))[1])
    view = _view(shop, columns=[*COLUMNS, "row.buyer"], sort="row.needed_by", where="row.amount > 0")
    amara = M(shop, "amara")

    def reads():
        seen.clear()
        with shop.definitions_read_once():   # as a page has it
            total = viewmod.compute(shop, amara, view)[0]["total"]
        return total, len(seen)
    reads()
    assert (few := reads())[0] == 3
    for r in shop.search_records(amara, "Purchase"):
        shop.records.update("Purchase", r["id"], {**r, "lines": [
            {"item": f"Nail {n}", "needed_by": "2026-12-20", "amount": Decimal("1.00"), "buyer": "amara"} for n in range(30)]})
    reads()
    assert reads() == (60, few[1])


BROWSER = """
  const pick = (box, value) => { box.value = value; box.dispatchEvent(new Event("change", { bubbles: true })); };
  const panel = (label) => document.querySelector(`#dz-panel [aria-label="${label}"]`);
  const having = (value) => [...document.querySelectorAll("#dz-panel select")].find((s) => [...s.options].some((o) => o.value === value));
  const said = (box) => [...box.options].map((o) => o.textContent);
  document.querySelector('#dz-palette [data-kind="table"]').click();
  pick(having("Purchase"), "Purchase");
  const tables = said(having("lines"));
  pick(having("lines"), "lines");
  pick(panel("Add a column"), "title");
  const offered = said(panel("Add a column")).filter((x) => x.startsWith("Lines"));
  pick(panel("Add a column"), "row.item");
  pick(panel("Add a column of days until a date"), "row.needed_by");
  [...document.querySelectorAll("#dz-panel button")].find((b) => b.textContent === "+ Add a condition").click();
  pick(panel("Condition 1: field"), "row.amount");
  pick(panel("Condition 1: how"), ">");
  const value = panel("Condition 1: value");
  value.value = "10"; value.dispatchEvent(new Event("input", { bubbles: true })); value.dispatchEvent(new Event("change", { bubbles: true }));
  await until(() => document.querySelector("#dz-canvas td")?.textContent, "the preview");
  await until(() => document.querySelectorAll("#dz-canvas tbody tr").length === 2, "two lines");
  const lines = [...document.querySelectorAll("#dz-canvas tbody tr")].map((r) => [...r.cells].slice(-3).map((c) => c.textContent.trim()));
  document.querySelector('.dz-mode [data-mode="code"]').click();
  await until(() => !document.getElementById("dz-code").hidden, "the text");
  const text = JSON.parse(document.getElementById("dz-toml").value).widget[0];
  return JSON.stringify({ tables, offered, lines, text });
"""


@pytest.mark.integration
def test_a_view_over_a_table_s_rows_is_made_in_the_form(shop):
    import contextlib
    import json
    import threading
    from http.server import ThreadingHTTPServer

    from chrome_helper import chrome_tab
    from conftest import UNTIL_JS
    from nova.web.server import App, make_handler
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(shop, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with contextlib.ExitStack() as stack:
        stack.callback(httpd.server_close)
        stack.callback(httpd.shutdown)
        _, _, script = stack.enter_context(chrome_tab(f"http://127.0.0.1:{httpd.server_port}/define/views/new",
                                                      cookie=("nova_as", "amara"), window=(1440, 900)))
        got = json.loads(script("(async () => {" + UNTIL_JS + BROWSER + "})()"))
    assert got["tables"][1:] == ["Lines"]
    assert got["offered"] == ["Lines › Item", "Lines › Account", "Lines › Needed by", "Lines › Buyer", "Lines › Amount"]
    assert sorted(got["lines"]) == [["Bench order", "Vise", "3"], ["Paint order", "Primer", "-7"]]
    assert got["text"]["rows"] == "lines" and got["text"]["where"] == "row.amount > 10"
    assert got["text"]["columns"] == ["title", "row.item", {"days_until": "row.needed_by"}]
