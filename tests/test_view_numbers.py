"""A view's numbers worked out in the database (``nova/views_query.py``): a measure, a date by month, one
reference followed, a line over time and the sign-offs, over the records the reader may read and no more."""

import json
import re
from decimal import Decimal

import pytest

from conftest import M, limit_field
from nova import remarks, expr
from nova import views as viewmod
from nova import views_query as vq
from nova.web import charts

ACCOUNT = '''id = "Account"
key = "ACX"
scheme = "workshop-billing"
[[field]]
name = "name"
[[field]]
name = "region"
type = "choice"
choices = ["east", "west"]
[[field]]
name = "holder"
type = "reference"
target = ["Customer"]
rel = "subject"
'''

SALE = '''id = "Sale"
key = "SLX"
scheme = "workshop-service"
[[field]]
name = "memo"
[[field]]
name = "customer"
type = "reference"
target = ["Customer"]
rel = "subject"
[[field]]
name = "account"
type = "reference"
target = ["Account"]
[[field]]
name = "amount"
type = "decimal"
scale = 2
unit = "CAD"
[[field]]
name = "qty"
type = "number"
[[field]]
name = "placed_on"
type = "date"
[[field]]
name = "status"
type = "choice"
choices = ["open", "won", "lost"]
[[field]]
name = "channel"
[[field]]
name = "flag"
type = "boolean"
[[field]]
name = "margin"
type = "decimal"
scale = 2
[[field]]
name = "lines"
type = "table"
[[field.column]]
name = "what"
[[field.column]]
name = "amount"
type = "decimal"
scale = 2
'''


ENTRY = '''id = "Entry"
key = "ENX"
scheme = "workshop-service"
[[field]]
name = "memo"
[[field]]
name = "customer"
type = "reference"
target = ["Customer"]
rel = "subject"
[[field]]
name = "on"
type = "date"
[[field]]
name = "qty"
type = "number"
[[field]]
name = "lines"
type = "table"
[[field.column]]
name = "account"
type = "reference"
target = ["Account"]
[[field.column]]
name = "amount_in"
type = "decimal"
scale = 2
unit = "CAD"
[[field.column]]
name = "amount_out"
type = "decimal"
scale = 2
unit = "CAD"
[[field.column]]
name = "count"
type = "number"
[[field.column]]
name = "note"
'''


# ---------------------------------------------------------------------------------------------- helpers
def _type(hub, src, tid):
    hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])


def _types(hub):
    _type(hub, ACCOUNT, "Account")
    _type(hub, SALE, "Sale")
    limit_field(hub, "Sale", "margin", "workshop-billing")   # its margin is billing's alone, to read and to write


def _customers(hub, n=2):
    """Customers no directive names yet, so each test says what is withheld from whom."""
    named = {(c.get("customer") or {}).get("reference") for c in hub.records.search("Consent", limit=None)}
    out = [f"Customer/{p['id']}" for p in hub.records.search("Customer", limit=None)
           if f"Customer/{p['id']}" not in named]
    assert len(out) >= n
    return out[:n]


def _lockbox(hub, ref, **data):
    """Rana, the privacy officer, records the customer's directive."""
    return hub.create_record(M(hub, "rana"), "Consent", {
        "customer": {"reference": ref}, "status": "active", "received": "2026-11-01",
        "request": "Please keep these from everyone but my own doctor.", **data})


def _account(hub, holder, region, name="An account"):
    rec = hub.create_record(M(hub, "sam"), "Account", {"name": name, "region": region,
                                                       "holder": {"reference": holder}})
    return f"Account/{rec['id']}"


def _sale(hub, who="amara", **data):
    """A sale, written by a technician (who writes service records; its margin is billing's to write)."""
    for k in ("customer", "account"):
        if isinstance(data.get(k), str):
            data[k] = {"reference": data[k]}
    rec = hub.create_record(M(hub, who), "Sale", data)
    return f"Sale/{rec['id']}"


def _entry(hub, customer, on, *lines, memo="", who="amara"):
    """An entry of ``(account, amount_in, amount_out[, note])`` lines."""
    rows = [{"account": {"reference": a}, **({"amount_in": i} if i else {}), **({"amount_out": o} if o else {}),
             **({"note": rest[0]} if rest else {})} for a, i, o, *rest in lines]
    rec = hub.create_record(M(hub, who), "Entry", {"memo": memo, "customer": {"reference": customer}, "on": on,
                                                   "lines": rows})
    return f"Entry/{rec['id']}"


def _books(hub):
    """Two accounts and three entries: cash in the east, sales in the west."""
    _types(hub)
    _type(hub, ENTRY, "Entry")
    p1, p2 = _customers(hub)
    cash, sales = _account(hub, p2, "east", "Cash"), _account(hub, p2, "west", "Sales")
    _entry(hub, p1, "2026-01-05", (cash, "10.00", None), (sales, None, "10.00"), memo="first")
    _entry(hub, p2, "2026-01-20", (cash, "2.50", None), (sales, None, "2.00"), (sales, None, "0.50"))
    _entry(hub, p2, "2026-02-03", (sales, "1.00", None, "fix"), (cash, None, "1.00"))
    return p1, p2, cash, sales


def _widget(**kw):
    kw.setdefault("source", "records")
    if kw["source"] == "records":
        kw.setdefault("type", "Sale")
    return viewmod.widget(kw, 0)


def _problems(hub, **kw):
    one, wrong = _widget(**kw)
    return wrong or hub.check_view(viewmod.View(id="t", title="T", widgets=[one]))


def _show(hub, who, **kw):
    """One widget, checked as the hub checks a view, as the member sees it."""
    one, wrong = _widget(**kw)
    assert not wrong, wrong
    view = viewmod.View(id="t", title="T", widgets=[one])
    assert hub.check_view(view) == []
    return viewmod.compute(hub, M(hub, who), view)[0]


def _norm(groups):
    return {json.dumps(g["_id"], sort_keys=True, default=str): (g["n"], g["sum"], g["c"], g["lo"], g["hi"])
            for g in groups}


# ---------------------------------------------------------------------------------------------- the measure
def test_a_sum_is_worked_out_in_the_database_as_python_adds_it(hub, frozen_clock):
    _types(hub)
    p1, p2 = _customers(hub)
    data = [("a", "won", "12.34", 2), ("b", "won", "0.66", 1), ("c", "lost", "5.00", 3), ("d", None, "1.25", None),
            ("e", "open", None, 4)]
    for memo, status, amount, qty in data:
        _sale(hub, memo=memo, customer=p1 if memo < "c" else p2,
              **({"status": status} if status else {}), **({"amount": amount} if amount else {}),
              **({"qty": qty} if qty is not None else {}))
    w = _show(hub, "amara", kind="chart", group_by="status", measure="sum(amount)")
    assert w["computed"] and w["note"] is None
    assert w["counts"] == {"Open": Decimal("0.00"), "Won": Decimal("13.00"), "Lost": Decimal("5.00"),
                           "none": Decimal("1.25")}
    assert w["texts"]["Won"] == "13.00 CAD" and w["total"] == 5
    total = _show(hub, "amara", kind="count", measure="sum(amount)")
    assert total["number"] == sum(Decimal(a) for _, _, a, _ in data if a) and total["stat"] == "19.25 CAD"
    assert _show(hub, "amara", kind="count", measure="sum(qty)")["number"] == 10
    assert _show(hub, "amara", kind="count", measure="max(placed_on)")["number"] is None
    # each record's projected row, grouped in Python, gives the database's groups
    one, _ = _widget(kind="chart", group_by="status", measure="sum(amount)")
    rt = hub.record_type("Sale")
    cols = vq.columns_of(hub.record_type, rt, one)
    today = hub.engine.now().date().isoformat()
    rows = list(hub.db.records.aggregate(vq.Pipeline(hub, M(hub, "amara"), rt, today=today).build(
        cols, None, group=False)))
    assert len(rows) == 5 and all(set(r) == {"g", "s", "x", "m"} for r in rows)
    groups = list(hub.db.records.aggregate(vq.Pipeline(hub, M(hub, "amara"), rt, today=today).build(cols, None)))
    assert _norm(vq.group_rows(rows)) == _norm(groups)


def test_a_computed_where_holds_exactly_where_the_hub_s_condition_does(hub, frozen_clock):
    _types(hub)
    p1, _ = _customers(hub)
    rows = [dict(memo="m1", status="won", amount="0.10", qty=1, placed_on="2026-01-05", channel="web", flag=True),
            dict(memo="m2", status="lost", amount="5.00", qty=3, placed_on="2026-02-10", channel="phone", flag=False),
            dict(memo="m3", status="open", amount="7.50", qty=2, channel="web"),
            dict(memo="m4", amount="2.49", placed_on="2026-11-20", channel="shop"),
            dict(memo="m5", status="won", qty=9, placed_on="2025-12-31", flag=True),
            dict(memo="m6", status="won", amount="12.00", qty=12, placed_on="2026-11-24", channel="")]
    for r in rows:
        _sale(hub, customer=p1, **r)
    conds = ["record.status == 'won'", "record.status != 'won'", "record.status in ['won', 'lost']",
             "not (record.status in ['won'])", "record.status == null", "record.amount > 5", "record.amount >= 5.00",
             "record.amount < 2.5", "record.amount == 0.1", "record.qty > 2 and record.flag",
             "record.flag == false", "not record.flag", "record.flag", "record.channel",
             "record.placed_on >= '2026-02-01'", "record.placed_on < today - 30d",
             "record.channel == 'web' or record.qty == 3", "record.memo != ''", "'ph' in record.channel",
             "record.amount > record.qty", "record.qty <= 2 and not (record.status == 'open')",
             "record.channel in ['web', 'shop'] and record.placed_on != null"]
    amara = M(hub, "amara")
    today = hub.engine.now().date().isoformat()
    listed = hub.search_records(amara, "Sale", limit=None)
    for c in conds:
        w = _show(hub, "amara", kind="chart", group_by="memo", measure="sum(qty)", where=c)
        want = {r["memo"] for r in listed if expr.holds(c, {"record": r, "row": r, "today": today})}
        assert set(w["counts"]) == want, c


def test_a_decimal_total_is_exact_and_its_average_kept_to_its_places(hub):
    _types(hub)
    p1, _ = _customers(hub)
    for _ in range(3):
        _sale(hub, memo="dime", customer=p1, amount="0.10", qty=0.1)
    w = _show(hub, "amara", kind="count", measure="sum(amount)")
    assert w["number"] == Decimal("0.30") and str(w["number"]) == "0.30" and w["stat"] == "0.30 CAD"
    _sale(hub, memo="lines", customer=p1, lines=[{"what": "a", "amount": "0.10"}] * 3)
    w = _show(hub, "amara", kind="count", measure="sum(lines.*.amount)")
    assert str(w["number"]) == "0.30"
    _sale(hub, memo="more", customer=p1, amount="0.20")
    w = _show(hub, "amara", kind="count", measure="avg(amount)")  # 0.50 over 4: 0.125, half up
    assert str(w["number"]) == "0.13"
    assert str(_show(hub, "amara", kind="count", measure="min(amount)")["number"]) == "0.10"
    assert any("avg() over a table's column is not said" in p
               for p in _problems(hub, kind="count", measure="avg(lines.*.amount)"))
    assert any("reads a number or decimal field" in p for p in _problems(hub, kind="count", measure="sum(memo)"))


# ---------------------------------------------------------------------------------------------- who reads what
def test_a_number_the_reader_may_not_read_says_what_it_needs(hub):
    _types(hub)
    p1, _ = _customers(hub)
    acc = _account(hub, p1, "east")
    _sale(hub, memo="s", customer=p1, account=acc, amount="3.00")
    assert _show(hub, "rana", kind="count", measure="sum(amount)")["note"] == "needs access to workshop-service records"
    noor = _show(hub, "noor", kind="chart", measure="sum(amount)", group_by="account.region")
    assert noor["note"] == "needs access to workshop-billing records" and noor["counts"] == {}
    assert _show(hub, "noor", kind="count", measure="sum(margin)")["note"] == "needs access to a field that not everyone may read"
    assert _show(hub, "noor", kind="count", measure="sum(amount)",
                 where="record.margin > 1")["note"] == "needs access to a field that not everyone may read"
    assert _show(hub, "noor", kind="count", measure="sum(amount)")["number"] == Decimal("3.00")
    assert _show(hub, "amara", kind="chart", measure="sum(amount)", group_by="account.region")["counts"] == {
        "East": Decimal("3.00")}


def test_what_a_subject_withheld_is_not_added_up(hub):
    _types(hub)
    p1, p2 = _customers(hub)
    _lockbox(hub, p1, withhold_classes=["workshop-service"], allow_members=[{"reference": "Practitioner/amara"}])
    _sale(hub, memo="hers", customer=p1, amount="5.00", placed_on="2026-03-01")
    _sale(hub, memo="his", customer=p2, amount="7.00", placed_on="2026-03-02")
    assert _show(hub, "amara", kind="count", measure="sum(amount)")["number"] == Decimal("12.00")
    for who in ("noor", "liam"):
        assert _show(hub, who, kind="count", measure="sum(amount)")["number"] == Decimal("7.00"), who
        by_memo = _show(hub, who, kind="chart", measure="sum(amount)", group_by="memo")["counts"]
        assert by_memo == {"his": Decimal("7.00"), "none": Decimal("0.00")}, who  # still counted, none of it summed
        assert _show(hub, who, kind="count", measure="sum(amount)", where="record.memo == 'hers'")["number"] == 0


def test_a_reference_followed_shows_what_its_record_withholds_as_none(hub):
    _types(hub)
    p1, p2 = _customers(hub)
    _lockbox(hub, p1, withhold_classes=["workshop-billing"], allow_members=[{"reference": "Practitioner/amara"}])
    east, west = _account(hub, p1, "east"), _account(hub, p2, "west")
    _sale(hub, memo="one", customer=p2, account=east, amount="1.00")
    _sale(hub, memo="two", customer=p2, account=west, amount="2.00")
    w = dict(kind="chart", measure="sum(amount)", group_by="account.region")
    assert _show(hub, "amara", **w)["counts"] == {"East": Decimal("1.00"), "West": Decimal("2.00")}
    assert _show(hub, "liam", **w)["counts"] == {"West": Decimal("2.00"), "none": Decimal("1.00")}
    # a chart counting by a reference followed is worked out too
    assert _show(hub, "liam", kind="chart", group_by="account.region")["counts"] == {"West": 1, "none": 1}


# ---------------------------------------------------------------------------------------------- lines
def test_a_line_fills_the_months_between_and_says_what_it_did_not_draw(hub):
    _types(hub)
    p1, _ = _customers(hub)
    for on, amount in (("2026-01-15", "1.00"), ("2026-01-20", "2.00"), ("2026-03-05", "4.00"), (None, "8.00")):
        _sale(hub, memo="s", customer=p1, amount=amount, **({"placed_on": on} if on else {}))
    w = _show(hub, "amara", kind="line", measure="sum(amount)", x="placed_on:month")
    line = w["line"]
    assert line["x"] == ["Jan 2026", "Feb 2026", "Mar 2026"] and line["unit"] == "CAD"
    assert [s["name"] for s in line["series"]] == ["Total of amount"]
    assert line["series"][0]["values"] == [Decimal("3.00"), Decimal("0.00"), Decimal("4.00")]
    assert line["series"][0]["texts"] == ["3.00 CAD", "0.00 CAD", "4.00 CAD"]
    assert w["aside"] == "1 with no placed on is not drawn"
    avg = _show(hub, "amara", kind="line", measure="avg(amount)", x="placed_on:month")["line"]["series"][0]
    assert avg["values"] == [Decimal("1.50"), None, Decimal("4.00")] and avg["texts"][1] == "–"
    count = _show(hub, "amara", kind="line", x="placed_on:quarter")["line"]
    assert count["x"] == ["Q1 2026"] and count["series"][0] == {"name": "How many", "values": [3], "texts": ["3"]}


def test_a_line_runs_by_the_day_or_the_week_from_its_monday(hub):
    _types(hub)
    p1, _ = _customers(hub)
    # 2026-03-01 is a Sunday, so it is in the week of Monday 23 Feb; the 2nd and the 8th are one week
    for on, amount in (("2026-03-01", "1.00"), ("2026-03-02", "2.00"), ("2026-03-08", "4.00"), ("2026-03-10", "8.00")):
        _sale(hub, memo="s", customer=p1, amount=amount, placed_on=on)
    _sale(hub, memo="s", customer=p1, amount="16.00", placed_on="2026-03-10")
    week = _show(hub, "amara", kind="line", measure="sum(amount)", x="placed_on:week")["line"]
    assert week["keys"] == ["2026-02-23", "2026-03-02", "2026-03-09"]
    assert week["x"] == ["Week of 23 Feb 2026", "Week of 2 Mar 2026", "Week of 9 Mar 2026"]
    assert week["series"][0]["values"] == [Decimal("1.00"), Decimal("6.00"), Decimal("24.00")]
    day = _show(hub, "amara", kind="line", measure="sum(amount)", x="placed_on:day")["line"]
    assert day["x"][:3] == ["1 Mar 2026", "2 Mar 2026", "3 Mar 2026"] and len(day["x"]) == 10  # the empty days too
    assert day["series"][0]["values"][0] == Decimal("1.00") and day["series"][0]["values"][2] == Decimal("0.00")
    assert day["series"][0]["values"][-1] == Decimal("24.00")
    # a chart groups by them too, in time order
    chart = _show(hub, "amara", kind="chart", group_by="placed_on:week")["counts"]
    assert chart == {"Week of 23 Feb 2026": 1, "Week of 2 Mar 2026": 2, "Week of 9 Mar 2026": 2}
    assert not _problems(hub, kind="line", x="placed_on:day") and not _problems(hub, kind="line", x="placed_on:week")
    assert any("a date or time is grouped by :day, :week, :month, :quarter or :year" in p
               for p in _problems(hub, kind="line", x="placed_on:fortnight"))


@pytest.mark.parametrize("value,day,week", [
    ("2026-03-01", "2026-03-01", "2026-02-23"), ("2026-03-02", "2026-03-02", "2026-03-02"),
    ("2026-01-01T09:30", "2026-01-01", "2025-12-29"), ("2026-02-30", None, None), ("March", None, None), (7, None, None)])
def test_a_day_and_a_week_are_worked_out_in_python_as_in_the_database(value, day, week):
    assert vq.bucket_of(value, "day") == day and vq.bucket_of(value, "week") == week


@pytest.mark.parametrize("unit,keys,labels", [
    ("day", ["2026-02-27", "2026-03-02"], ["27 Feb 2026", "28 Feb 2026", "1 Mar 2026", "2 Mar 2026"]),
    ("week", ["2025-12-22", "2026-01-05"], ["Week of 22 Dec 2025", "Week of 29 Dec 2025", "Week of 5 Jan 2026"])])
def test_days_and_weeks_run_from_the_first_to_the_last(unit, keys, labels):
    assert [vq.bucket_label(k, unit) for k in vq.fill(keys, unit)] == labels


def test_a_line_draws_eight_series_at_most_the_rest_as_other(hub):
    _types(hub)
    p1, _ = _customers(hub)
    for i in range(10):
        _sale(hub, memo=f"s{i}", customer=p1, channel=f"c{i}", amount=f"{i + 1}.00", placed_on="2026-01-10")
    series = _show(hub, "amara", kind="line", measure="sum(amount)", x="placed_on:month",
                   series="channel")["line"]["series"]
    assert [s["name"] for s in series] == ["c9", "c8", "c7", "c6", "c5", "c4", "c3", "Other"]
    assert series[-1]["values"] == [Decimal("6.00")] and series[0]["values"] == [Decimal("10.00")]


def test_a_line_chart_is_drawn_with_its_numbers_in_a_table():
    one = {"x": ["Jan 2026", "Feb 2026", "Mar 2026"], "unit": "CAD", "measure": "Total of amount",
           "series": [{"name": "Total of amount", "values": [Decimal("3.00"), None, Decimal("4.00")],
                       "texts": ["3.00 CAD", "–", "4.00 CAD"]}]}
    out = charts.line_chart(one, "Billed")
    assert 'aria-label="Billed: Total of amount, Jan 2026 to Mar 2026"' in out
    assert out.count('class="vl-dot vl-s1"') == 2 and "vl-line" not in out  # a gap breaks the line: two dots
    assert "<details class='vl-data'>" in out and "<td class='num'>3.00 CAD</td>" in out
    assert "vl-legend" not in out and "<title>Feb 2026: –</title>" in out
    two = {**one, "series": [{"name": "East", "values": [1, 2, 3], "texts": ["1", "2", "3"]},
                             {"name": "West", "values": [3, 2, 1], "texts": ["3", "2", "1"]}]}
    out = charts.line_chart(two, "Billed")
    assert out.count('class="vl-line') == 2 and "<ul class='vl-legend'>" in out and "West" in out
    assert charts.line_chart({**one, "series": [{"name": "x", "values": [None] * 3, "texts": ["–"] * 3}]},
                             "Billed") == "<p class='muted'>Nothing to draw: no value in any of these.</p>"
    assert charts.line_chart({"x": [], "series": []}, "Billed") == "<p class='muted'>Nothing yet.</p>"


@pytest.mark.parametrize("label, shown", [("{}", list("02469")), ("Week of {} Dec 2026", ["0", "4", "9"]), ("A" * 60 + "{}", ["9"])],
                         ids=["short", "longer", "too-long"])
def test_the_labels_under_a_line_chart_stand_clear_of_each_other(label, shown):
    xs = [label.format(i) for i in range(10)]
    out = charts.line_chart({"x": xs, "unit": "", "measure": "Number", "series": [{"name": "Number", "values": [1] * 10, "texts": ["1"] * 10}]}, "Open")
    under = re.findall(r'<text class="vl-tick" x="([\d.]+)" y="232" text-anchor="(\w+)">([^<]+)</text>', out)
    ends = [(float(x) - 6.5 * len(t) * {"start": 0, "middle": .5, "end": 1}[a], float(x) + 6.5 * len(t) * {"start": 1, "middle": .5, "end": 0}[a]) for x, a, t in under]
    assert [xs.index(t) for *_, t in under] == [int(i) for i in shown] and all(a[1] < b[0] for a, b in zip(ends, ends[1:]))


# ---------------------------------------------------------------------------------------------- sign-offs
def test_the_sign_offs_are_listed_counted_and_drawn(hub):
    _types(hub)
    p1, _ = _customers(hub)
    a, b = _sale(hub, memo="a", customer=p1), _sale(hub, memo="b", customer=p1)
    hub.sign_record(M(hub, "amara"), a, "checked")
    hub.sign_record(M(hub, "amara"), b, "checked")
    hub.sign_record(M(hub, "liam"), b, "seen")
    table = _show(hub, "amara", kind="table", source="signatures", type="Sale",
                  columns=["by", "meaning", "record", "current"])
    assert [(r["by"], r["meaning"], r["current"]) for r in table["rows"]] == [
        ("liam", "seen", True), ("amara", "checked", True), ("amara", "checked", True)]
    hub.update_record(M(hub, "amara"), b, {"memo": "b, changed"})
    table = _show(hub, "amara", kind="table", source="signatures", type="Sale", columns=["by", "current"])
    assert {(r["record"], r["by"]): r["current"] for r in table["rows"]} == {
        (b, "liam"): False, (b, "amara"): False, (a, "amara"): True}
    # one no longer current says which version was signed and what changed after it, as the record's page does
    said = {(r["record"], r["by"]): table["value"](r, "current") for r in table["rows"]}
    assert said[(a, "amara")] == "Yes" and said[(b, "liam")] == "No: signed version 1, before Memo changed"
    chart =_show(hub, "amara", kind="chart", source="signatures", type="Sale", group_by="by")
    assert chart["computed"] and chart["counts"] == {"Amara Okafor": 2, "Liam Fraser": 1}
    line = _show(hub, "amara", kind="line", source="signatures", type="Sale", x="at:month")["line"]
    assert len(line["x"]) == 1 and line["series"][0]["values"] == [3]
    assert any("measure reads the fields of records" in p
               for p in _problems(hub, kind="count", source="signatures", type="Sale", measure="sum(version)"))
    # a record it now links to is named by its key
    c = _sale(hub, memo="c")
    hub.sign_record(M(hub, "amara"), c, "checked")
    hub.update_record(M(hub, "amara"), c, {"customer": {"reference": p1}})
    sig = hub.signatures(M(hub, "amara"), c)[0]
    key = hub.key_of(p1)
    assert hub.signed_covers(M(hub, "amara"), c, sig) == (
        f"Signed version 1, before {key} was linked" if key else "Signed version 1, before Customer changed")


# ---------------------------------------------------------------------------------------------- what a view may say
def test_a_view_s_numbers_say_only_what_can_be_worked_out(hub):
    _types(hub)
    assert _problems(hub, kind="line", x="placed_on:month", measur="sum(amount)") == [
        "widget 1: a widget has no key 'measur' (did you mean 'measure'?)"]
    assert any("a view follows one reference, not two" in p
               for p in _problems(hub, kind="chart", group_by="account.holder.name"))
    assert any("only a date or a time is grouped by month" in p
               for p in _problems(hub, kind="chart", group_by="status:month"))
    assert any("a board groups by a field of its own records" in p
               for p in _problems(hub, kind="board", group_by="account.region"))
    assert any("a board groups by a field as it is" in p
               for p in _problems(hub, kind="board", group_by="placed_on:month"))
    assert any("x is a date or time by month" in p for p in _problems(hub, kind="line", x="placed_on"))
    assert any("a line chart has no group_by" in p
               for p in _problems(hub, kind="line", x="placed_on:month", group_by="status"))
    assert any("series is for a line chart" in p
               for p in _problems(hub, kind="chart", group_by="status", series="channel"))
    assert any("measure is for a number, a bar chart or a line chart" in p
               for p in _problems(hub, kind="table", measure="sum(amount)"))
    assert any("holds more than one value" in p
               for p in _problems(hub, kind="chart", group_by="lines.*.what", measure="sum(amount)"))
    assert any("compares fields with values and today" in p
               for p in _problems(hub, kind="count", measure="sum(amount)", where="record.amount > record.qty + 1"))
    assert _problems(hub, kind="line", x="placed_on:year", series="account.region", measure="sum(lines.*.amount)") == []


# ---------------------------------------------------------------------------------------------- a table's rows
CASH, SALES = "Account (ACX-1)", "Account (ACX-2)"  # the accounts by their titles, as _books makes them


def test_a_widget_counts_a_tables_rows_and_nets_two_of_its_columns(hub, frozen_clock):
    _books(hub)
    rows = dict(type="Entry", rows="lines")
    net = "sum(lines.*.amount_in - lines.*.amount_out)"
    assert _show(hub, "amara", kind="count", **rows)["number"] == 7
    assert _show(hub, "amara", kind="count", type="Entry")["total"] == 3  # without rows: the records
    w = _show(hub, "amara", kind="chart", group_by="lines.*.account", measure=net, **rows)
    assert w["counts"] == {CASH: Decimal("11.50"), SALES: Decimal("-11.50")} and w["aside"] is None
    assert w["texts"][CASH] == "11.50 CAD" and w["total"] == 7
    by_region = _show(hub, "amara", kind="chart", group_by="lines.*.account.region", measure=net, **rows)
    assert by_region["counts"] == {"East": Decimal("11.50"), "West": Decimal("-11.50")}
    assert _show(hub, "amara", kind="count", measure=net, **rows)["number"] == Decimal("0.00")  # it balances
    assert _show(hub, "amara", kind="count", measure="sum(lines.*.amount_in)", where="record.on >= '2026-02-01'",
                 **rows)["number"] == Decimal("1.00")
    assert _show(hub, "amara", kind="count", where="it.note == 'fix'", **rows)["number"] == 1
    assert _show(hub, "amara", kind="count", where="it.amount_out > 1 and record.memo == 'first'",
                 **rows)["number"] == 1
    assert _show(hub, "amara", kind="count", measure="avg(lines.*.amount_in)", **rows)["number"] == \
        Decimal("4.50")  # of the three rows with an amount in
    line = _show(hub, "amara", kind="line", x="on:month", series="lines.*.account", measure=net, **rows)["line"]
    assert line["x"] == ["Jan 2026", "Feb 2026"]
    assert {s["name"]: s["values"] for s in line["series"]} == {
        CASH: [Decimal("12.50"), Decimal("-1.00")], SALES: [Decimal("-12.50"), Decimal("1.00")]}
    # each row's projection, grouped in Python, gives the database's groups
    one, _ = _widget(kind="chart", group_by="lines.*.account.region", measure=net, **rows)
    rt = hub.record_type("Entry")
    cols = vq.columns_of(hub.record_type, rt, one)
    today = hub.engine.now().date().isoformat()

    def pipe(**kw):
        return vq.Pipeline(hub, M(hub, "amara"), rt, today=today, rows=cols["rows"]).build(cols, None, **kw)
    each = list(hub.db.records.aggregate(pipe(group=False)))
    assert len(each) == 7 and all(set(r) == {"g", "s", "x", "m", "h"} for r in each)
    assert _norm(vq.group_rows(each)) == _norm(list(hub.db.records.aggregate(pipe())))


def test_the_rows_of_a_record_withheld_are_not_counted_and_the_widget_says_so(hub):
    p1, _, _, _ = _books(hub)
    _lockbox(hub, p1, withhold_classes=["workshop-service"], allow_members=[{"reference": "Practitioner/amara"}])
    rows = dict(type="Entry", rows="lines", measure="sum(lines.*.amount_in - lines.*.amount_out)")
    assert _show(hub, "amara", kind="count", **rows)["aside"] is None
    noor = _show(hub, "noor", kind="chart", group_by="lines.*.account", **rows)  # who reads no accounts, and so none of the rows about one
    assert noor["counts"] == {} and noor["total"] == 0
    assert noor["aside"] == "1 record withheld from you at its subject's request is not counted; " \
        "rows about records you may not open are not counted"
    # what the condition reads of a withheld record is not shown either: it is still said, not counted
    assert _show(hub, "liam", kind="count", where="record.memo == 'first'", **rows)["number"] == Decimal("0.00")
    assert _show(hub, "noor", kind="chart", group_by="lines.*.account.region", **rows)["note"] == \
        "needs access to workshop-billing records"


def test_a_view_counts_the_rows_of_a_table_that_the_record_s_page_shows_its_reader(hub, frozen_clock):
    """A row about a record the reader may not open (one it refers to, or names whole in words) is no part of what a view lists, counts,
    adds up or tests, however the view is worked out; the rows beside it are."""
    p1, p2, cash, sales = _books(hub)
    lines = [{"note": "sundry", "amount_in": "3.00", "count": 1}, {"note": cash, "amount_in": "40.00", "count": 5},
             {"account": {"reference": sales}, "note": "sundry", "amount_in": "500.00", "count": 7}]
    mixed = hub.create_record(M(hub, "amara"), "Entry", {"memo": "mixed", "customer": {"reference": p2}, "on": "2026-01-25", "lines": lines})["id"]
    assert hub.may_read(M(hub, "noor"), "Entry") and not hub.may_read(M(hub, "noor"), "Account")
    rows, total = dict(type="Entry", rows="lines"), "sum(lines.*.amount_in)"

    def said(who):
        """Each number a view makes of the rows, and what it tells of the ones it leaves out."""
        made = [_show(hub, who, **kw) for kw in (
            dict(kind="count", **rows), dict(kind="count", measure=total, **rows), dict(kind="count", measure=total, type="Entry"),
            dict(kind="count", where="it.note == 'sundry'", **rows), dict(kind="count", where=f"it.note == '{cash}'", **rows),
            dict(kind="chart", group_by="lines.*.note", measure="sum(lines.*.count)", **rows))]
        return [w.get("number", w["counts"]) for w in made], {w["aside"] for w in made}
    assert said("amara") == ([10, Decimal("556.50"), Decimal("556.50"), 2, 1, {"none": 0, "fix": 0, "sundry": 8, cash: 5}], {None})
    assert said("noor") == ([1, Decimal("3.00"), Decimal("3.00"), 1, 0, {"sundry": 1}], {"rows about records you may not open are not counted"})

    def finds(who, where):
        """The records a condition over their rows finds, listed and over time."""
        listed = _show(hub, who, kind="table", type="Entry", where=where)["rows"]
        return [r["memo"] for r in listed], _show(hub, who, kind="history", type="Entry", where=where, days=2)["total"]
    for where, amara, noor in (("sum(record.lines.*.amount_in) > 100", ["mixed"], []), ("count(record.lines.*) == 1", [], ["mixed"]),
                               ("count(record.lines.*, it.note == 'sundry') == 2", ["mixed"], [])):
        assert finds("amara", where) == (amara, len(amara)) and finds("noor", where) == (noor, len(noor)), where
    for kw in (dict(kind="count"), dict(kind="chart", group_by="memo"), dict(kind="history", days=2)):   # said beside a number that goes by them
        aside = lambda who, where: _show(hub, who, type="Entry", where=where, **kw).get("aside")   # noqa: E731, B023
        assert aside("noor", "count(record.lines.*) == 1") == "rows about records you may not open are not counted", kw
        assert aside("noor", "record.memo == 'mixed'") is None and aside("amara", "count(record.lines.*) == 1") is None, kw
    (row,) = [r for r in _show(hub, "noor", kind="table", type="Entry")["rows"] if r["memo"] == "mixed"]
    assert [x["note"] for x in row["lines"]] == ["sundry"] and len(hub.records.read("Entry", mixed)["lines"]) == 3


def test_a_row_about_a_record_its_subject_keeps_from_the_reader_is_not_counted(hub, frozen_clock):
    p1, p2, cash, _ = _books(hub)
    rows = dict(kind="count", type="Entry", rows="lines")
    assert _show(hub, "liam", **rows)["number"] == _show(hub, "amara", **rows)["number"] == 7
    _lockbox(hub, p2, withhold_classes=["workshop-billing"], allow_members=[{"reference": "Practitioner/amara"}])
    assert hub.kept_from(M(hub, "liam"), cash) and not hub.kept_from(M(hub, "amara"), cash)
    assert _show(hub, "liam", **rows)["number"] == 0 and _show(hub, "amara", **rows)["number"] == 7


def test_a_row_that_only_links_to_a_record_is_counted_as_one_without_the_link(hub, frozen_clock):
    """Undo: ``links`` in ``Pipeline.table``; then ``all_about`` in ``views_access.open_rows``."""
    p1, p2, cash, sales = _books(hub)
    _type(hub, ENTRY.replace('name = "account"\n', 'name = "account"\nrow_link = true\n'), "Entry")
    hub.create_record(M(hub, "amara"), "Entry", {"memo": "plain", "customer": {"reference": p2}, "on": "2026-02-10", "lines": [{"count": 1}]})
    _lockbox(hub, p2, withhold_classes=["workshop-billing"], allow_members=[{"reference": "Practitioner/amara"}])
    e, rows = dict(type="Entry"), dict(type="Entry", rows="lines")
    amara, liam = ({by: _show(hub, who, kind="chart", group_by=f"lines.*.{by}", **rows)["counts"] for by in ("account", "account.region")} for who in ("amara", "liam"))
    (empty,) = {k for k, n in amara["account.region"].items() if n == 1}   # what a row that has no account is under
    assert amara["account.region"] == {"East": 3, "West": 4, empty: 1} and sorted(amara["account"].values()) == [1, 3, 4]
    assert liam == {"account": {empty: 8}, "account.region": {empty: 8}}
    for who, one, records in (("amara", 3, 3), ("liam", 0, 0)):
        where = f"count(record.lines.*, it.account == '{cash}') > 0"
        made = [_show(hub, who, kind="count", **rows), _show(hub, who, kind="count", where=f"it.account == '{cash}'", **rows),
                _show(hub, who, kind="count", where=where, **e), _show(hub, who, kind="history", days=2, where=where, **e)]
        assert [w.get("number", w.get("total")) for w in made] == [8, one, records, records], who
        assert not any(w.get("aside") for w in made), who                                    # nothing says that there is a link
        listed = _show(hub, who, kind="table", where=where, **e)
        assert len(listed["rows"]) == records and not listed.get("aside")
    first = next(r for r in _show(hub, "liam", kind="table", **e)["rows"] if r["memo"] == "first")
    assert [{k: str(v) for k, v in x.items()} for x in first["lines"]] == [{"amount_in": "10.00"}, {"amount_out": "10.00"}]
    _type(hub, ENTRY.replace('name = "account"\n', 'name = "account"\nrow_link = true\n').replace('name = "count"', 'name = "of"\ntype = "reference"\ntarget = ["Account"]\n[[field.column]]\nname = "count"'), "Entry")
    hub.create_record(M(hub, "amara"), "Entry", {"memo": "about", "customer": {"reference": p1}, "on": "2026-02-11",
                                                 "lines": [{"account": {"reference": cash}, "of": {"reference": cash}, "count": 9}, {"account": {"reference": cash}}]})
    got = _show(hub, "liam", kind="chart", group_by="lines.*.account", **rows)               # a row that is about the record too goes, and that is said
    assert got["counts"] == {empty: 9} and got["aside"] == "rows about records you may not open are not counted"


def test_what_a_view_asks_to_leave_rows_out_does_not_grow_with_them(hub, monkeypatch):
    p1, p2, cash, sales = _books(hub)
    asked, real = [], hub.db.records.aggregate
    monkeypatch.setattr(hub.db.records, "aggregate", lambda *a, **k: asked.append(1) or real(*a, **k))

    def costs():
        asked.clear()
        assert _show(hub, "noor", kind="count", type="Entry", rows="lines", measure="sum(lines.*.amount_in)")["number"] == Decimal("0.00")
        return len(asked)
    before = costs()
    for n in range(12):
        _entry(hub, p2, "2026-01-21", *[(cash if n % 2 else sales, "1.00", None)] * 4)
    assert costs() == before


def test_a_widget_over_rows_says_what_it_cannot_count(hub):
    _books(hub)
    e = dict(type="Entry")
    cases = [
        (dict(kind="timeline", rows="lines", start="on", end="on"), "rows is for a table, a list, a number, a bar chart or a line chart of records"),
        (dict(kind="count", rows=["lines"]), "rows is the name of one of the type's tables"),
        (dict(kind="count", rows="memo"), "rows: Entry has no table 'memo' (its tables: lines)"),
        (dict(kind="count", rows="lines", measure="sum(qty)"), "each row of Lines is counted once"),
        (dict(kind="count", rows="lines", measure="avg(lines.*.amount_in - lines.*.amount_out)"),
         "a net of two fields is summed"),
        (dict(kind="count", rows="lines", measure="sum(lines.*.amount_in - lines.*.count)"),
         "a net is of two decimal fields or two number fields"),
        (dict(kind="count", measure="sum(lines.*.amount_in - lines.*.amount_out)"),
         "a net of a table's columns is worked out row by row: say \"rows\": \"lines\""),
        (dict(kind="chart", group_by="lines.*.account.region"), "followed to the record it names row by row"),
        (dict(kind="chart", rows="lines", group_by="lines.*.nothing"), "Lines has no column 'nothing'"),
        (dict(kind="chart", rows="lines", group_by="lines.*.note.x"), "is a string column, not a reference"),
        (dict(kind="count", where="it.note == 'x'"), "this widget counts no rows"),
    ]
    for kw, says in cases:
        problems = _problems(hub, **e, **kw)
        assert any(says in p for p in problems), (kw, problems)
    assert _problems(hub, kind="line", rows="lines", x="lines.*.account", measure="sum(lines.*.count)", **e)
    assert _problems(hub, kind="count", rows="lines", measure="sum(lines.*.count)", where="it.count > 1", **e) == []
    src = '''id = "books"
title = "Books"

[[widget]]
kind = "chart"
type = "Entry"
where = "it.note != 'fix'"
rows = "lines"
measure = "sum(lines.*.amount_in - lines.*.amount_out)"
group_by = "lines.*.account"
'''
    assert remarks.loads(viewmod.to_text(viewmod.doc_of(src))) == remarks.loads(src)
    assert viewmod.parse(src, hub).widgets[0]["rows_of"] == "lines"


# ---------------------------------------------------------------------------------------------- one record, a period
BOOKS_OF = '''id = "customer-books"
title = "Books"
of = "Customer"
period = true

[[widget]]
kind = "chart"
title = "Balances"
type = "Entry"
where = "record.on <= period.through"
rows = "lines"
measure = "sum(lines.*.amount_in - lines.*.amount_out)"
group_by = "lines.*.account"

[[widget]]
kind = "count"
title = "In before it"
type = "Entry"
where = "record.on <= period.before"
rows = "lines"
measure = "sum(lines.*.amount_in)"

[[widget]]
kind = "table"
title = "Entries"
type = "Entry"
where = "record.on >= period.from and record.on <= period.through and record.memo != of.name"

[[widget]]
kind = "table"
title = "Signed"
source = "signatures"
type = "Entry"
'''

HOUSEHOLD = '''id = "Household"
extends = "Subject"
key = "HHX"
scheme = "workshop-service"
[[field]]
name = "name"
'''
NOTE = '''id = "Note"
key = "NTX"
scheme = "workshop-service"
[[field]]
name = "text"
[[field]]
name = "about"
type = "reference"
target = ["Household"]
rel = "subject"
'''
NOTES_OF = '''id = "household-notes"
title = "Notes"
of = "Household"

[[widget]]
kind = "count"
type = "Note"

[[widget]]
kind = "chart"
type = "Note"
group_by = "text"
'''


def test_a_view_of_one_record_counts_what_is_about_it_over_its_period(hub, frozen_clock):
    p1, p2, cash, sales = _books(hub)
    amara = M(hub, "amara")
    feb = [e for e in hub.search_records(amara, "Entry", limit=None) if e["on"] == "2026-02-03"][0]
    jan = [e for e in hub.search_records(amara, "Entry", limit=None) if e["on"] == "2026-01-05"][0]
    hub.sign_record(amara, f"Entry/{feb['id']}", "checked")
    hub.sign_record(amara, f"Entry/{jan['id']}", "checked")
    v = viewmod.parse(BOOKS_OF, hub)
    assert (v.of, v.period, v.nav) == ("Customer", True, False)  # it opens on a customer, in no sidebar
    ctx = viewmod.context(hub, amara, v, p2, "2026-02-01", "2026-02-28")
    assert ctx["period"] == {"from": "2026-02-01", "through": "2026-02-28", "before": "2026-01-31"}
    bal, before, entries, signed = viewmod.compute(hub, amara, v, ctx)
    assert bal["computed"] and bal["counts"] == {CASH: Decimal("1.50"), SALES: Decimal("-1.50")}  # p2's alone
    assert before["number"] == Decimal("2.50")  # what came in before February
    assert [r["on"] for r in entries["rows"]] == ["2026-02-03"]  # a table, filtered in Python, agrees
    assert [r["record"] for r in signed["rows"]] == [f"Entry/{feb['id']}"]  # sign-offs on what is about p2
    jan_bal = viewmod.compute(hub, amara, v, viewmod.context(hub, amara, v, p1, "2026-01-01", "2026-01-31"))[0]
    assert jan_bal["counts"] == {CASH: Decimal("10.00"), SALES: Decimal("-10.00")}
    # a view of a type is opened on a record of a type under it, named by either, in the database and in Python
    _type(hub, HOUSEHOLD, "Household")
    _type(hub, 'id = "Family"\nextends = "Household"\n', "Family")
    fam, other = (f"Family/{hub.create_record(amara, 'Family', {'name': n})['id']}" for n in ("Okafor", "Fraser"))
    _type(hub, NOTE, "Note")
    for text, about in (("a", fam), ("b", fam), ("c", other)):
        hub.create_record(amara, "Note", {"text": text, "about": {"reference": about}})
    notes = viewmod.parse(NOTES_OF, hub)
    ctx = viewmod.context(hub, amara, notes, "Household/" + fam.split("/")[1])  # named by the type above it
    assert ctx["ref"] == fam and ctx["about"] == [fam, "Household/" + fam.split("/")[1], "Subject/" + fam.split("/")[1]]
    listed, counted = viewmod.compute(hub, amara, notes, ctx)
    assert listed["total"] == 2 and counted["counts"] == {"a": 1, "b": 1}
    # opened for no record, each widget says to choose one; a record it is not of, or a day that is none, is refused
    assert {w["note"] for w in viewmod.compute(hub, amara, v)} == {"it is of one customer: open it from that "
                                                                  "customer's page"}
    for of, a, b, says in [(cash, None, None, "this view is of one customer, and"),
                           ("Customer/nobody", None, None, "there is no Customer/nobody"),
                           (p1, "2026-02-30", None, "a period's days are dates"),
                           (p1, "2026-03-01", "2026-02-01", "a period runs from a day to one on or after it")]:
        with pytest.raises(ValueError, match=says):
            viewmod.context(hub, amara, v, of, a, b)
    year = viewmod.context(hub, amara, v, p1)["period"]  # left out: the year so far
    today = hub.engine.now().date()
    assert year == {"from": f"{today.year}-01-01", "through": today.isoformat(), "before": f"{today.year - 1}-12-31"}


def test_a_view_of_one_record_says_what_it_cannot_show(hub):
    _books(hub)
    head = 'id = "x"\ntitle = "X"\n'
    entry = '\n[[widget]]\nkind = "count"\ntype = "Entry"\n'
    cases = [
        (head + 'of = "Customer"\nnav = true\n' + entry, "nav: a view of one record opens on that record's page"),
        (head + 'of = "Customer"\n\n[[widget]]\nkind = "count"\nsource = "items"\n',
         "a view of one Customer shows records and sign-offs about it, not work items or runs"),
        (head + entry + 'where = "of.name == record.memo"\n',
         "of is the record a view is of, and this view is of none"),
        (head + entry + 'where = "record.on >= period.from"\n', "period is the view's period, and this view has none"),
        (head + 'period = true\n' + entry + 'where = "record.on >= period.start"\n',
         "a period is read as period.from, period.through or period.before"),
        (head + 'of = "Account"\n' + entry, "of: a view is of a record work is about (Customer); Account is not "
                                            "one"),
        (head + 'of = "Nothing"\n' + entry, "of: there is no record type 'Nothing'"),
        (head + 'of = "Customer"\n' + entry + 'measure = "sum(qty)"\nwhere = "of"\n',
         "compares of's fields with values, not of itself"),
        (head + 'period = "yes"\n' + entry, "period: true or false"),
    ]
    for src, says in cases:
        with pytest.raises(viewmod.DefinitionError) as exc:
            viewmod.parse(src, hub)
        assert any(says in p for p in exc.value.problems), (src, exc.value.problems)
    assert remarks.loads(viewmod.to_text(viewmod.doc_of(BOOKS_OF))) == remarks.loads(BOOKS_OF)  # read and written back, it reads the same


@pytest.mark.parametrize("unit,keys,labels", [
    ("month", ["2025-11", "2026-02"], ["Nov 2025", "Dec 2025", "Jan 2026", "Feb 2026"]),
    ("quarter", ["2025-Q4", "2026-Q2"], ["Q4 2025", "Q1 2026", "Q2 2026"]),
    ("year", ["2024", "2026"], ["2024", "2025", "2026"])])
def test_buckets_run_from_the_first_to_the_last_with_none_left_out(unit, keys, labels):
    assert [vq.bucket_label(k, unit) for k in vq.fill(keys, unit)] == labels


# ---------------------------------------------------------------------------------------------- a board's quick filters
QUICK = '''id = "sales-board"
title = "Sales"

[[widget]]
kind = "board"
type = "Sale"
group_by = "status"
columns = ["memo"]
where = "record.channel != 'void'"

[[widget.quick]]
label = "Won"
where = "record.status == 'won'"

[[widget.quick]]
label = "Big"
where = "record.qty >= 3"

[[widget.quick]]
label = "Web"
where = "record.channel == 'web'"
'''


def _quick_sales(hub):
    _types(hub)
    p1, _ = _customers(hub)
    for memo, status, qty, channel in [("a", "won", 5, "web"), ("b", "won", 1, "phone"), ("c", "lost", 4, "web"),
                                       ("d", "open", 9, "phone"), ("e", "won", 3, "void")]:
        _sale(hub, customer=p1, memo=memo, status=status, qty=qty, channel=channel)


def _board(hub, quick=None, who="amara"):
    v = viewmod.parse(QUICK, hub)
    w = viewmod.compute(hub, M(hub, who), v, quick=quick)[0]
    return sorted(r["memo"] for rows in w["groups"].values() for r in rows), w


def test_a_board_s_quick_filters_each_keep_what_their_condition_holds_and_together_keep_what_all_hold(hub):
    _quick_sales(hub)
    assert _board(hub)[0] == ["a", "b", "c", "d"]  # its own where alone ("e" is void)
    assert _board(hub, {1: [0]})[0] == ["a", "b"]  # Won
    assert _board(hub, {1: [1]})[0] == ["a", "c", "d"]  # Big
    assert _board(hub, {1: [0, 1]})[0] == ["a"]  # Won and Big: chips combine with AND
    assert _board(hub, {1: [0, 1, 2]})[0] == ["a"]
    assert _board(hub, {1: [1, 2]})[0] == ["a", "c"]
    rows, w = _board(hub, {1: [0, 2]})
    assert rows == ["a"] and w["quick_on"] == [0, 2] and w["place"] == 1 and w["total"] == 1
    assert w["counts"] == {"won": 1}  # the columns count what is kept


def test_a_board_s_quick_filters_still_show_only_what_the_reader_may_read(hub):
    _types(hub)
    p1, p2 = _customers(hub)
    _lockbox(hub, p1, withhold_classes=["workshop-service"], allow_members=[{"reference": "Practitioner/amara"}])
    _sale(hub, memo="hers", customer=p1, status="won", qty=5)
    _sale(hub, memo="his", customer=p2, status="won", qty=5)
    assert _board(hub, {1: [0]})[0] == ["hers", "his"]
    assert _board(hub, {1: [0, 1]}, who="liam")[0] == ["his"]  # a chip does not bring back what is withheld


def test_the_chips_switched_on_are_in_the_address_and_each_chip_toggles_its_own(hub):
    from nova.web.server import App
    _quick_sales(hub)
    app, amara = App(hub, dev=False), M(hub, "amara")
    v = viewmod.parse(QUICK, hub)

    def page(query):
        req = {"me": amara, "query": query, "path": "/views/sales-board"}
        return req, app.view_widgets(req, amara, v)
    req, html = page({})
    chips = re.findall(r'<a class="chip( on)?" href="([^"]*)" aria-pressed="(\w+)" role="button">(\w+)</a>', html)
    assert [(c[3], c[2]) for c in chips] == [("Won", "false"), ("Big", "false"), ("Web", "false")]
    assert [c[1] for c in chips] == ["/views/sales-board?quick1=0", "/views/sales-board?quick1=1",
                                     "/views/sales-board?quick1=2"]
    assert html.index('class="filters quick"') < html.index("<div class='board'>")  # above the board
    _, html = page({"quick1": "0,2", "other": "kept"})
    chips = re.findall(r'<a class="chip( on)?" href="([^"]*)" aria-pressed="(\w+)" role="button">(\w+)</a>', html)
    assert [(c[3], c[2]) for c in chips] == [("Won", "true"), ("Big", "false"), ("Web", "true")]
    assert [c[1] for c in chips] == ["/views/sales-board?other=kept&amp;quick1=2",
                                     "/views/sales-board?other=kept&amp;quick1=0%2C1%2C2",
                                     "/views/sales-board?other=kept&amp;quick1=0"]
    _, html = page({"quick1": "0"})
    assert 'href="/views/sales-board"' in html  # switching the last chip off leaves a plain address
    assert viewmod.quick_chosen({"quick1": "0,9,x", "quick2": "0"}, v) == {1: [0]}  # a place that is nobody's is ignored


def test_a_view_says_what_is_wrong_with_a_quick_filter(hub):
    _types(hub)
    head = 'id = "x"\ntitle = "X"\n\n[[widget]]\nkind = "board"\ntype = "Sale"\ngroup_by = "status"\n'
    cases = [
        ('[[widget.quick]]\nwhere = "record.qty > 1"\n', "widget 1: quick filter 1: give it a label, the words on its chip"),
        ('[[widget.quick]]\nlabel = "Big"\n', "widget 1: quick filter 1: give it a where, the condition it keeps as a "
                                              "widget's own where reads"),
        ('[[widget.quick]]\nlabel = "Big"\nwhere = "record.qty >"\n', "widget 1: quick filter 1: where: "),
        ('[[widget.quick]]\nlabel = "Big"\nwhere = "record.size > 1"\n',
         "widget 1: quick filter 1: where: Sale has no field 'size'"),
        ('[[widget.quick]]\nlabel = "Big"\nwhere = "record.qty > 1"\n[[widget.quick]]\nlabel = " Big "\n'
         'where = "record.qty > 2"\n',
         "widget 1: quick filter 2: another quick filter is labelled 'Big'; each chip needs its own words"),
        ('[[widget.quick]]\nlabel = "Big"\nwhere = "record.qty > 1"\nsort = "x"\n',
         "widget 1: quick filter 1: a quick filter has no key 'sort' (its keys: label, where)"),
        ('[[widget.quick]]\nlabel = "Mine"\nwhere = "of.name == record.memo"\n',
         "widget 1: where: of is the record a view is of, and this view is of none"),
        ("".join(f'[[widget.quick]]\nlabel = "L{i}"\nwhere = "record.qty > {i}"\n' for i in range(9)),
         "widget 1: a board has at most 8 quick filters"),
    ]
    for tail, says in cases:
        with pytest.raises(viewmod.DefinitionError) as exc:
            viewmod.parse(head + tail, hub)
        assert any(says in p for p in exc.value.problems), (tail, exc.value.problems)
    table = 'id = "x"\ntitle = "X"\n\n[[widget]]\nkind = "table"\ntype = "Sale"\n'
    with pytest.raises(viewmod.DefinitionError) as exc:
        viewmod.parse(table + '[[widget.quick]]\nlabel = "Big"\nwhere = "record.qty > 1"\n', hub)
    assert "widget 1: quick filters are for a board ([[widget.quick]] is the chips above it)" in exc.value.problems
    assert len(remarks.loads(viewmod.to_text(viewmod.doc_of(QUICK)))["widget"]) == 1
    assert [q["label"] for q in viewmod.parse(viewmod.to_text(viewmod.doc_of(QUICK)), hub).widgets[0]["quick"]] == [
        "Won", "Big", "Web"]  # the editor writes them back
