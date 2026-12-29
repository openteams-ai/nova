"""A view's timeline: bars from one date field to another, in bands, with a line for today
(``nova/web/timeline.py`` draws it; ``views.timeline_of`` reads the records; ``catalog.check_view`` refuses what it
cannot draw). Its geometry needs no hub; the rest uses the workshop and its types."""

import json
import re
import urllib.parse
from datetime import date, datetime, timezone

import pytest

from conftest import M
from nova import clock
from nova import views as viewmod
from nova.web import assets, timeline
from test_view_numbers import _customers, _type
from test_web import call, server, token  # noqa: F401 - server is a fixture

BOOKING = '''id = "Window"
key = "WNX"
scheme = "workshop-service"
[[field]]
name = "memo"
[[field]]
name = "customer"
type = "reference"
target = ["Customer"]
rel = "subject"
[[field]]
name = "desk"
[[field]]
name = "opens_on"
type = "date"
[[field]]
name = "closes_on"
type = "date"
[[field]]
name = "logged_at"
type = "datetime"
'''


def D(s):
    return date.fromisoformat(s)


def _bar(title, start, end, group=""):
    return {"title": title, "ref": f"Window/{title}", "start": D(start) if start else None,
            "end": D(end) if end else None, "group": group}


# ---------------------------------------------------------------------------------------------- the geometry
def test_a_bar_runs_from_the_start_of_its_first_day_to_the_end_of_its_last():
    lay = timeline.layout([_bar("a", "2026-03-02", "2026-03-11")], D("2026-03-05"))
    sc, bar = lay["scale"], lay["bands"][0]["bars"][0]
    assert not bar["point"]
    assert bar["x0"] == sc.x(D("2026-03-02")) and bar["x1"] == sc.x(D("2026-03-11"), 1)
    assert bar["x1"] - bar["x0"] == pytest.approx(10 * sc.per_day)  # the second to the eleventh, both included
    # the range holds the bar and today, with room round it
    assert sc.lo < D("2026-03-02") and sc.hi > D("2026-03-12")
    assert sc.left == timeline.EDGE and sc.right == timeline.W - timeline.EDGE
    assert sc.x(sc.lo) == sc.left and sc.x(sc.hi) == pytest.approx(sc.right)
    # today's line is at the middle of today, inside the bar
    assert lay["today_x"] == sc.x(D("2026-03-05"), 0.5) and bar["x0"] < lay["today_x"] < bar["x1"]


def test_a_record_with_one_date_is_a_point_at_the_middle_of_that_day():
    lay = timeline.layout([_bar("from", "2026-03-02", None), _bar("to", None, "2026-03-09"),
                           _bar("span", "2026-03-02", "2026-03-09")], D("2026-03-05"))
    sc = lay["scale"]
    by = {b["title"]: b for b in lay["bands"][0]["bars"]}
    assert by["from"]["point"] and by["from"]["cx"] == sc.x(D("2026-03-02"), 0.5)
    assert by["to"]["point"] and by["to"]["cx"] == sc.x(D("2026-03-09"), 0.5)
    assert not by["span"]["point"]
    assert by["from"]["x1"] - by["from"]["x0"] == timeline.BAR  # a mark of its own size, not a day's width


def test_a_start_after_its_end_is_read_the_other_way_round_and_a_day_is_never_too_thin_to_see():
    lay = timeline.layout([_bar("back", "2026-03-09", "2026-03-02"), _bar("day", "2027-03-09", "2027-03-09")],
                          D("2026-03-05"))
    back, day = lay["bands"][0]["bars"]
    assert back["x0"] == lay["scale"].x(D("2026-03-02")) and back["x1"] == lay["scale"].x(D("2026-03-09"), 1)
    assert day["x1"] - day["x0"] == timeline.MIN_BAR  # a year away, a day is under a pixel and a half


def test_bars_stand_in_bands_by_group_in_name_order_each_on_its_own_row_and_none_last():
    bars = [_bar("c", "2026-03-20", "2026-03-22", "Back"), _bar("a", "2026-03-02", "2026-03-04", "Front"),
            _bar("b", "2026-03-01", "2026-03-03", "Front"), _bar("n", "2026-03-01", "2026-03-02", ""),
            _bar("d", "2026-03-10", "2026-03-12", "back")]
    lay = timeline.layout(bars, D("2026-03-05"), grouped=True)
    assert [b["group"] for b in lay["bands"]] == ["Back", "back", "Front", ""]
    assert [b["color"] for b in lay["bands"]] == [1, 2, 3, 4]
    front = lay["bands"][2]
    assert [b["title"] for b in front["bars"]] == ["b", "a"]  # by first day
    assert front["bars"][1]["y"] - front["bars"][0]["y"] == timeline.ROW
    assert front["height"] == 2 * timeline.BAND + 2 * timeline.ROW
    ys = [b["y"] for band in lay["bands"] for b in band["bars"]]
    assert ys == sorted(ys) and len(set(ys)) == 5  # no two bars share a row
    assert lay["bands"][0]["y"] == timeline.AXIS and lay["bands"][1]["y"] == timeline.AXIS + lay["bands"][0]["height"]
    assert lay["height"] == lay["bands"][-1]["y"] + lay["bands"][-1]["height"] + timeline.BAND
    assert lay["scale"].left == timeline.GUTTER  # room for the names
    assert timeline.layout(bars, D("2026-03-05"))["bands"][0]["color"] == 1  # ungrouped: one colour


def test_the_axis_names_weeks_then_months_then_years_and_never_more_than_a_dozen():
    weeks = timeline.layout([_bar("a", "2026-03-02", "2026-03-30")], D("2026-03-05"))["ticks"]
    assert [w for _, w in weeks][:2] == ["2 Mar", "9 Mar"] and len(weeks) >= 4
    months = timeline.layout([_bar("a", "2026-01-10", "2026-06-30")], D("2026-03-05"))["ticks"]
    assert [w for _, w in months] == ["Feb 2026", "Mar", "Apr", "May", "Jun", "Jul"]
    assert [x for x, _ in months] == sorted(x for x, _ in months)
    years = timeline.layout([_bar("a", "2010-01-10", "2026-06-30")], D("2026-03-05"))["ticks"]
    assert 2 <= len(years) <= timeline.MAX_TICKS and all(re.fullmatch(r"\d{4}", w) for _, w in years)
    long_ago = timeline.layout([_bar("a", "2026-01-10", "2027-12-30")], D("2026-03-05"))["ticks"]
    assert len(long_ago) <= timeline.MAX_TICKS


def test_a_bars_name_goes_on_the_side_with_room_and_is_cut_when_neither_has_enough():
    lay = timeline.layout([_bar("An early bar", "2026-03-01", "2026-03-02"),
                           _bar("A late bar", "2026-03-30", "2026-03-31")], D("2026-03-15"))
    early, late = lay["bands"][0]["bars"]
    sc = lay["scale"]
    assert timeline._name_at({**early, "title": "An early bar"}, sc.left, sc.right)[1] == "start"
    assert timeline._name_at({**late, "title": "A late bar"}, sc.left, sc.right)[1:] == ("end", "A late bar")
    wide = {"title": "x" * 40, "x0": 20.0, "x1": 880.0}
    x, anchor, text = timeline._name_at(wide, 16, 884)
    assert text.endswith("…") and len(text) * timeline.GLYPH <= 20 + 1  # only 14 px beside it: cut to what fits


# ---------------------------------------------------------------------------------------------- the widget's words
def test_a_timeline_names_its_two_dates_and_nothing_else_does():
    for kind, extra in (("timeline", {}), ("table", {"start": "opens_on"}), ("chart", {"end": "closes_on",
                                                                                          "group_by": "desk"})):
        _, wrong = viewmod.widget({"kind": kind, "type": "Window", **extra}, 0)
        if kind == "timeline":
            assert wrong == ["widget 1: a timeline needs start: the date field its bars begin at",
                             "widget 1: a timeline needs end: the date field its bars end at"]
        else:
            assert wrong and all("is for a timeline" in p for p in wrong), wrong
    _, wrong = viewmod.widget({"kind": "timeline", "type": "Window", "start": 3, "end": ""}, 0)
    assert len(wrong) == 2 and all(p.startswith("widget 1: a timeline needs ") for p in wrong)
    _, wrong = viewmod.widget({"kind": "timeline", "type": "Window", "start": "a", "end": "b",
                               "group_by": "opens_on:month"}, 0)
    assert wrong == ["widget 1: group_by: a timeline groups by a field as it is; a date by month is for a number, "
                     "a bar chart or a line chart of records or sign-offs"]
    _, wrong = viewmod.widget({"kind": "timeline", "source": "items", "start": "a", "end": "b"}, 0)
    assert wrong == ["widget 1: a timeline shows records"]
    one, wrong = viewmod.widget({"kind": "timeline", "type": "Window", "start": "a", "end": "b"}, 0)
    assert not wrong and one["start"] == "a" and one["end"] == "b" and one["limit"] == 500


def _problems(hub, **kw):
    one, wrong = viewmod.widget({"kind": "timeline", "type": "Window", "start": "opens_on", "end": "closes_on", **kw}, 0)
    return wrong or hub.check_view(viewmod.View(id="t", title="T", widgets=[one]))


def test_a_view_refuses_a_timeline_whose_dates_or_groups_the_type_does_not_have(hub):
    _type(hub, BOOKING, "Window")
    assert _problems(hub) == [] and _problems(hub, end="logged_at", group_by="desk") == []
    assert _problems(hub, start="nope") == [
        "widget 1: start: Window has no field 'nope' (its date fields: opens_on, closes_on, logged_at)"]
    assert _problems(hub, end="memo") == [
        "widget 1: end: Memo is not a date or a time (string): a timeline's start and end are date fields "
        "(its date fields: opens_on, closes_on, logged_at)"]
    assert _problems(hub, start="customer") and "is not a date or a time (reference)" in _problems(hub, start="customer")[0]
    assert _problems(hub, group_by="nope") == [
        "widget 1: Window has no field 'nope' (its fields: memo, customer, desk, opens_on, closes_on, logged_at)"]
    assert _problems(hub, group_by="customer.name") == [
        "widget 1: a timeline groups by a field of its own records, not one a reference reaches (customer.name)"]
    one, _ = viewmod.widget({"kind": "timeline", "type": "Nothing", "start": "a", "end": "b"}, 0)
    assert hub.check_view(viewmod.View(id="t", title="T", widgets=[one])) == [
        "widget 1: there is no record type 'Nothing'"]


def test_every_date_the_editor_offers_a_timeline_is_one_the_checker_takes(hub, server):
    _type(hub, BOOKING, "Window")
    code, page = call(server, "GET", "/define/views/new", token(hub, "rana"))
    boot = json.loads(re.search(r'id="dz-boot">(.*?)</script>', page, re.S).group(1))
    offered = {t["id"]: [f["name"] for f in t["fields"] if f["type"].startswith("date") and f["filter"]]  # as its script picks them
               for t in boot["catalog"]["types"] if "timeline" in t.get("kinds", ["timeline"])}  # (any type of record is for other widgets)
    assert code == 200 and offered["Window"] == ["opens_on", "closes_on", "logged_at", "meta.lastUpdated"]
    refused = {(tid, name): wrong for tid, names in offered.items() for name in names
               if (wrong := _problems(hub, type=tid, start=name, end=name))}
    assert refused == {}
    assert _problems(hub, end="meta.versionId") == [  # no other part of what is kept about a record is a date
        "widget 1: end: Window has no field 'meta.versionId' (its date fields: opens_on, closes_on, logged_at)"]


def test_the_editor_writes_a_timeline_and_reads_it_back_the_same():
    doc = {"id": "plan", "title": "Plan", "widget": [{"kind": "timeline", "title": "When", "type": "Window",
                                                       "start": "opens_on", "end": "closes_on", "group_by": "desk",
                                                       "grid": {"x": 0, "y": 0, "w": 12, "h": 5}}]}
    text = viewmod.to_text(doc)
    assert '"start": "opens_on"' in text and '"end": "closes_on"' in text
    assert viewmod.to_text(viewmod.doc_of(text)) == text
    assert viewmod.editor_spec()["kinds"]["timeline"]["options"] == ["filter", "group_by", "start", "end", "limit"]


# ---------------------------------------------------------------------------------------------- the records
def _window(hub, customer, memo, desk="", opens=None, closes=None, logged=None):
    data = {"memo": memo, "customer": {"reference": customer}, **({"desk": desk} if desk else {}),
            **({"opens_on": opens} if opens else {}), **({"closes_on": closes} if closes else {}),
            **({"logged_at": logged} if logged else {})}
    return f"Window/{hub.create_record(M(hub, 'amara'), 'Window', data)['id']}"


def _show(hub, **kw):
    one, wrong = viewmod.widget({"kind": "timeline", "type": "Window", "start": "opens_on", "end": "closes_on", **kw}, 0)
    assert not wrong, wrong
    view = viewmod.View(id="t", title="T", widgets=[one])
    assert hub.check_view(view) == []
    return viewmod.compute(hub, M(hub, "amara"), view)[0]


def test_a_timeline_reads_each_record_as_a_span_a_point_or_nothing_and_counts_what_it_does_not_draw(hub):
    _type(hub, BOOKING, "Window")
    p1, _ = _customers(hub)
    a = _window(hub, p1, "span", "Front", "2026-03-02", "2026-03-11")
    b = _window(hub, p1, "opens only", "Back", "2026-04-01")
    c = _window(hub, p1, "closes only", "Back", closes="2026-05-01")
    _window(hub, p1, "dateless one", "Front")
    _window(hub, p1, "dateless two")
    w = _show(hub, group_by="desk")
    assert w["total"] == 5 and w["undated"] == 2 and w["cut"] == 0
    got = {x["ref"]: x for x in w["bars"]}
    assert set(got) == {a, b, c}
    assert (got[a]["start"], got[a]["end"], got[a]["group"]) == (D("2026-03-02"), D("2026-03-11"), "Front")
    assert (got[b]["start"], got[b]["end"]) == (D("2026-04-01"), None)
    assert (got[c]["start"], got[c]["end"], got[c]["group"]) == (None, D("2026-05-01"), "Back")
    assert got[a]["title"] == hub.title(hub.records.read("Window", a.split("/")[1]))
    # a time is read as its day; with no group_by every bar has none
    t = _show(hub, start="logged_at", end="closes_on")
    assert t["undated"] == 3 and len(t["bars"]) == 2  # no record holds a logged time yet: only closes_on draws
    d = _window(hub, p1, "logged", "Front", logged="2026-06-15T09:30:00")
    assert {x["ref"]: x["start"] for x in _show(hub, start="logged_at", end="closes_on")["bars"]}[d] == D("2026-06-15")
    assert {x["group"] for x in _show(hub)["bars"]} == {""}
    # a condition filters as it does on any widget
    only = _show(hub, where="record.desk == 'Back'")
    assert {x["ref"] for x in only["bars"]} == {b, c} and only["undated"] == 0 and only["total"] == 2
    # a widget draws at most its limit, and counts the rest
    few = _show(hub, limit=1)
    assert len(few["bars"]) == 1 and few["cut"] == 2 and few["undated"] == 3


def test_a_timeline_draws_when_a_record_last_changed_on_its_day_in_the_organizations_zone(hub):
    _type(hub, BOOKING, "Window")
    p1, _ = _customers(hub)
    with clock.back_dated(datetime(2026, 6, 16, 1, 30, tzinfo=timezone.utc)):  # 22:30 on the 15th in Halifax
        a = _window(hub, p1, "opened", opens="2026-06-02")
        b = _window(hub, p1, "dateless")
    ends = {x["ref"]: (x["start"], x["end"]) for x in _show(hub, end="meta.lastUpdated")["bars"]}
    assert ends == {a: (D("2026-06-02"), D("2026-06-15")), b: (None, D("2026-06-15"))}
    w = _show(hub, start="meta.lastUpdated", end="closes_on")
    assert {x["start"] for x in w["bars"]} == {D("2026-06-15")} and w["undated"] == 0  # every record has last changed


def test_a_timeline_for_a_reader_who_may_not_read_the_type_says_so_and_draws_nothing(hub):
    _type(hub, BOOKING, "Window")
    p1, _ = _customers(hub)
    _window(hub, p1, "span", "Front", "2026-03-02", "2026-03-11")
    one, _ = viewmod.widget({"kind": "timeline", "type": "Window", "start": "opens_on", "end": "closes_on"}, 0)
    view = viewmod.View(id="t", title="T", widgets=[one])
    got = viewmod.compute(hub, M(hub, "sam"), view)[0]  # the front desk reads no service record
    assert got["note"] and "needs access" in got["note"] and got["rows"] == []


# ---------------------------------------------------------------------------------------------- the page
VIEW = '''id = "windows-over-time"
title = "Windows over time"

[[widget]]
kind = "timeline"
title = "Desks"
type = "Window"
start = "opens_on"
end = "closes_on"
group_by = "desk"
'''

VIEW_OF = '''id = "customer-windows"
title = "Windows"
of = "Customer"

[[widget]]
kind = "timeline"
title = "Their windows"
type = "Window"
start = "opens_on"
end = "closes_on"
'''


def test_a_timeline_page_draws_the_bars_the_today_line_and_a_count_of_the_rest(hub, server):
    _type(hub, BOOKING, "Window")
    p1, _ = _customers(hub)
    a = _window(hub, p1, "A fortnight", "Front", "2026-03-02", "2026-03-16")
    b = _window(hub, p1, "A point", "Back <i>", "2026-04-01")
    _window(hub, p1, "No date", "Back <i>")
    p = hub.propose("view", M(hub, "rana"), VIEW)
    hub.approve(M(hub, "amara"), "view", "windows-over-time", p["version"])
    code, page = call(server, "GET", "/views/windows-over-time", token(hub, "amara"))
    assert code == 200 and "<svg class=\"tl-svg\"" in page and 'class="tl-today"' in page and ">Today</text>" in page
    assert f'href="/records/{a}"' in page and f'href="/records/{b}"' in page  # each bar opens its record
    assert page.count('class="tl-bar') == 2 and "<polygon" in page and "<rect class=\"tl-mark\"" in page
    assert "1 record has no dates and is not drawn." in page
    assert ">Front<" in page and ">Back &lt;i&gt;<" in page and "Back <i>" not in page  # the bands, named; never markup
    assert "<summary>The dates</summary>" in page and "2026-03-16" in page
    assert "<form" not in page.split("class='tl-wrap'", 1)[1].split("</figure>", 1)[0]  # read-only: nothing to press


def test_a_timeline_in_a_view_of_one_record_draws_only_the_records_about_it(hub, server):
    _type(hub, BOOKING, "Window")
    p1, p2 = _customers(hub)
    mine = _window(hub, p1, "theirs", "Front", "2026-03-02", "2026-03-16")
    other = _window(hub, p2, "not theirs", "Front", "2026-03-03", "2026-03-04")
    p = hub.propose("view", M(hub, "rana"), VIEW_OF)
    hub.approve(M(hub, "amara"), "view", "customer-windows", p["version"])
    q = urllib.parse.urlencode({"of": p1})
    code, page = call(server, "GET", f"/views/customer-windows?{q}", token(hub, "amara"))
    assert code == 200 and f'href="/records/{mine}"' in page and f'href="/records/{other}"' not in page


def test_a_timeline_is_drawn_in_the_charts_colours_for_both_themes():
    css = assets.CSS
    rules = [r for r in re.findall(r"[^{}]*\.tl-[^{}]*\{[^}]*\}", css)]
    assert any(".tl-today" in r for r in rules) and any(".tl-mark" in r for r in rules)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", "".join(rules))  # every colour is a token, which each theme sets
    assert "color:var(--series-1)" in css and "stroke:var(--danger-fg)" in css
    dark = css.split("--series-1:#7498ff", 1)  # the dark theme steps the series colours separately
    assert len(dark) == 2
