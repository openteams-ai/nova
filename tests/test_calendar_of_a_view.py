"""A view's calendar (``"kind": "calendar"``, ``nova/views_calendar.py``, ``nova/web/month.py``): each record on the day its date
falls on in the organization's time zone, a month at a time (part of #510)."""
import contextlib
import json
import re
import threading
from datetime import date, datetime, timezone
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from chrome_helper import chrome_tab
from nova import clock, views_calendar
from nova import views as viewmod
from nova.web import month
from nova.web.server import App, make_handler
from test_view_editor_in_browser import PAGE_JS
from yardspace import basins, html, make, shown, view_of

HALIFAX = ZoneInfo("America/Halifax")
DECEMBER = date(2026, 12, 1)


# ------------------------------------------------------------------------------------------ the days of a month
def test_a_month_is_drawn_in_whole_weeks_from_monday():
    assert views_calendar.span(DECEMBER) == (date(2026, 11, 30), date(2027, 1, 3))
    assert views_calendar.span(date(2027, 2, 1)) == (date(2027, 2, 1), date(2027, 2, 28))   # four weeks and no day beside it
    assert [views_calendar.beside(DECEMBER, n) for n in (-12, -1, 1)] == [date(2025, 12, 1), date(2026, 11, 1), date(2027, 1, 1)]


@pytest.mark.parametrize("value, day", [
    ("2026-12-10", date(2026, 12, 10)),                    # a date is its own day anywhere
    ("2026-12-10T23:30", date(2026, 12, 10)),              # a time that names no zone is the organization's
    ("2026-12-11T02:30:00Z", date(2026, 12, 10)),          # 22:30 the evening before in Halifax
    ("2026-12-10T23:30:00-08:00", date(2026, 12, 11)),     # half past three in the morning there
    ("2026-12", None), ("soon", None), (None, None),
])
def test_a_time_is_on_the_day_it_is_in_the_organizations_zone(value, day):
    assert views_calendar.day_of(value, HALIFAX) == day


def test_the_month_is_read_from_the_address_and_what_is_none_is_ignored():
    view = SimpleNamespace(widgets=[{"kind": "calendar"}, {"kind": "table"}, {"kind": "calendar"}, {"kind": "calendar"}])
    asked = {"month1": "2027-02", "month2": "2027-02", "month3": ["2026-01"], "month4": "2026-13", "month9": "2026-01"}
    assert views_calendar.chosen(asked, view) == {1: date(2027, 2, 1), 3: date(2026, 1, 1)}
    assert [views_calendar.first_of(x) for x in ("0001-01", "9999-12", "2026-1", None)] == [None] * 4


def _cells(page: str) -> dict:
    """What each day of a drawn month holds: its classes, and its text."""
    out = {}
    for cls, attrs, inner in re.findall(r'<td class="month-day([^"]*)"([^>]*)>(.*?)</td>', page, re.S):
        out[re.search(r'datetime="([^"]+)"', inner).group(1)] = (cls.split(), "aria-current" in attrs, re.sub(r"<[^>]+>", " ", inner))
    return out


def test_a_day_says_today_and_the_months_beside_it_are_named():
    cells = _cells(month.draw(DECEMBER, {"2026-12-10": ["one"]}, date(2026, 12, 10), title="Due"))
    assert len(cells) == 35 and cells["2026-12-10"][0] == ["today"] and cells["2026-12-10"][1] and "Today" in cells["2026-12-10"][2]
    assert cells["2026-11-30"][0] == ["out", "none"] and "Nov 30" in cells["2026-11-30"][2] and "Dec 1" in cells["2026-12-01"][2]
    assert sum(on for _, on, _ in cells.values()) == 1


def test_a_full_day_keeps_the_rest_a_press_away():
    page = month.draw(DECEMBER, {"2026-12-09": list("abcde"), "2026-12-10": list("abcdefg")}, DECEMBER, title="Due")
    assert page.count("<details") == 1 and "3 more" in page and "on December 10" in page   # five fit; of seven, four and "3 more"


# ------------------------------------------------------------------------------------------ the widget
@pytest.fixture
def yard(monkeypatch, tmp_path):
    hub, ids = basins(monkeypatch, tmp_path)
    monkeypatch.setattr(clock, "real", lambda: datetime(2026, 12, 11, 2, 30, tzinfo=timezone.utc))   # 22:30 on the 10th in Halifax
    return hub, ids


def _days(d) -> dict:
    return {day[5:]: [r["name"] for r in rows] for day, rows in d["days"].items()}


def test_records_are_on_the_day_of_their_date(yard):
    hub, ids = yard
    for name, seen in (("Late in the day", "2026-12-11T02:30:00Z"), ("First thing", "2026-12-10T06:15"), ("Next morning", "2026-12-10T23:30:00-08:00"),
                       ("Long ago", "2026-10-02T10:00")):
        make(hub, "Fault", name, ids["Shelf"], seen=seen)
    d = shown(hub, "una", kind="calendar", type="Fault", date="seen")
    assert _days(d) == {"12-10": ["First thing", "Late in the day"], "12-11": ["Next morning"]} and d["total"] == 3
    cells = _cells(html(hub, "una", d))
    assert cells["2026-12-10"][1] and re.search(r"06:15\s+FLT-\d+\s+First thing\s+22:30\s+FLT-\d+\s+Late in the day", cells["2026-12-10"][2])


def test_records_of_any_type_are_on_the_day_they_last_changed_each_in_its_own_words(yard):
    hub, ids = yard
    make(hub, "Chore", "Bail the skiff", ids["Harbour"])
    make(hub, "Claim", "Dented bow", ids["Shelf"])
    d = shown(hub, "una", kind="calendar", date="updated", where="record.updated == today or record.key == 'CHR-1'")
    assert _days(d)["12-10"] == ["Bail the skiff", "Dented bow"]
    assert "Chore · To do" in _cells(html(hub, "una", d))["2026-12-10"][2]
    kit = shown(hub, "kit", kind="calendar", date="updated", where="record.updated == today")
    assert _days(kit) == {"12-10": ["Bail the skiff"]} and kit["total"] == 1 and "bow" not in html(hub, "kit", kit)


def test_a_month_is_a_link_and_the_months_beside_it_too(yard):
    hub, _ = yard
    v, wrong = view_of(hub, {"kind": "calendar", "type": "Chore", "date": "due", "title": "Due"})
    assert not wrong
    una = hub.member("una")

    def drawn(first):
        return viewmod.compute(hub, una, v, None, None, {1: first} if first else None)[0]
    now, later = drawn(None), drawn(date(2027, 1, 1))
    assert _days(now) == {"12-10": ["Sweep the slip"], "12-11": ["Paint the bollards"]} and later["days"] == {}
    page = html(hub, "una", now)
    assert re.findall(r'href="(/views/t[^"]*)" aria-label="([^"]+)"', page) == [
        ("/views/t?month1=2026-11", "November 2026"), ("/views/t", "This month, December 2026"), ("/views/t?month1=2027-01", "January 2027"),
        ("/views/t?week1=2026-12-07", "As a week, Week of December 7, 2026")]
    assert "Nothing in January 2027." in html(hub, "una", later) and "month1" not in html(hub, "una", now, live=False)


def test_a_week_is_a_link_of_its_own(yard):
    hub, _ = yard
    v, _ = view_of(hub, {"kind": "calendar", "type": "Chore", "date": "due", "title": "Due"})
    months = views_calendar.chosen({"week1": "2026-12-10", "month1": "2027-02", "week2": "2026-12-10"}, v)
    assert months == {1: date(2026, 12, 7)} and views_calendar.span(months[1]) == (date(2026, 12, 7), date(2026, 12, 13))
    d = viewmod.compute(hub, hub.member("una"), v, None, None, months)[0]
    page = html(hub, "una", d)
    assert _days(d) == {"12-10": ["Sweep the slip"], "12-11": ["Paint the bollards"]} and len(_cells(page)) == 7
    assert re.findall(r'href="(/views/t[^"]*)" aria-label="([^"]+)"', page) == [
        ("/views/t?week1=2026-11-30", "Week of November 30, 2026"), ("/views/t?week1=2026-12-07", "This week, Week of December 7, 2026"),
        ("/views/t?week1=2026-12-14", "Week of December 14, 2026"), ("/views/t", "As a month, December 2026")]
    for first in (DECEMBER, date(2026, 11, 1), date(2027, 2, 1), date(2025, 6, 1)):   # there and back is the same month
        week = views_calendar.other(first, date(2026, 12, 1))
        assert views_calendar.other(week, date(2026, 12, 1)) == first
    assert views_calendar.chosen({"week1": "2026-02-30"}, v) == views_calendar.chosen({"week1": "0001-01-01"}, v) == {}


def test_what_has_no_date_is_counted_below(yard):
    hub, ids = yard
    before = shown(hub, "una", kind="calendar", type="Chore", date="due")["undated"]
    make(hub, "Chore", "Some day", ids["Harbour"])
    d = shown(hub, "una", kind="calendar", type="Chore", date="due")
    search = shown(hub, "una", kind="calendar", date="due", query="type = Chore")
    assert d["undated"] == search["undated"] == before + 1 and _days(search) == _days(d)
    assert f"{before + 1} with no date." in html(hub, "una", d) and "Some day" not in html(hub, "una", d)
    assert "with no date" not in html(hub, "una", shown(hub, "una", kind="calendar", date="updated"))


def test_a_month_of_more_than_it_draws_says_how_many(yard):
    hub, ids = yard
    for n in range(3):
        make(hub, "Chore", f"Coil line {n}", ids["Harbour"], due="2026-12-24")
    for w in ({"type": "Chore", "date": "due"}, {"date": "updated", "where": "record.type == 'Chore' and record.updated == today"}):
        d = shown(hub, "una", kind="calendar", limit=2, **w)
        assert len(d["rows"]) == 2 and d["total"] == {"due": 5, "updated": 3}[w["date"]]
        assert f"Only the first 2 of {d['total']} are drawn." in html(hub, "una", d)


@pytest.mark.parametrize("widget, words", [
    ({"kind": "calendar", "type": "Chore"}, "a calendar needs date"),
    ({"kind": "table", "type": "Chore", "date": "due"}, "date is for a calendar"),
    ({"kind": "calendar", "type": "Chore", "date": "name"}, "a calendar's date is a date field (its date fields: due)"),
    ({"kind": "calendar", "type": "Chore", "date": "seen"}, "Chore has no field 'seen' (its date fields: due)"),
    ({"kind": "calendar", "date": "cause"}, "a record of any type has no date 'cause' (its dates: due, updated)"),
])
def test_a_calendar_of_no_date_is_refused(yard, widget, words):
    _, wrong = view_of(yard[0], widget)
    assert any(words in x for x in wrong), wrong


# ------------------------------------------------------------------------------------------ in a browser
@pytest.mark.integration   # a browser
def test_a_calendar_put_on_a_view_takes_the_types_first_date_and_reads_as_a_list_on_a_phone(yard):
    """In the view editor the date follows the type; a month drawn narrow hides the days that hold nothing."""
    hub, ids = yard
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with contextlib.ExitStack() as stack:
        stack.callback(httpd.server_close)
        stack.callback(httpd.shutdown)
        _, _, run = stack.enter_context(chrome_tab(f"http://127.0.0.1:{httpd.server_port}/define/views/new", cookie=("nova_as", "una"), window=(1440, 900)))
        got = json.loads(run("(async () => {" + PAGE_JS + """
  const said = () => JSON.parse(document.getElementById("dz-toml").value).widget[0].date;
  const type = (t) => pick([...document.querySelectorAll("#dz-panel select")].find((s) => [...s.options].some((o) => o.value === t)), t);
  document.querySelector('#dz-palette [data-kind="calendar"]').click();
  const out = [];
  for (const t of ["Fault", "Chore", "Record"]) { type(t); await written(); out.push([said(), [...document.getElementById("dz-date").options].map((o) => o.textContent)]); }
  const month = () => document.querySelector("#dz-canvas .month");
  await until(month, "the month is drawn");
  const narrow = document.createElement("div");
  narrow.style.width = "360px"; narrow.append(month().cloneNode(true)); document.body.append(narrow);
  const shown = (box) => [...box.querySelectorAll("td")].filter((x) => x.getClientRects().length).length;
  out.push([shown(narrow) > 0 && shown(narrow) < 8, getComputedStyle(narrow.querySelector("thead")).display]);
  pick([...document.querySelectorAll("#dz-panel select")].find((s) => [...s.options].some((o) => o.value === "timeline")), "table");
  await written(); out.push(said() === undefined);   // another kind of widget has no date
  return JSON.stringify(out);
})()"""))
    assert [d for d, _ in got[:3]] == ["seen", "due", "due"] and got[2][1][1:] == ["Due", "Last changed"], got
    assert got[3] == [True, "none"] and got[4] is True
