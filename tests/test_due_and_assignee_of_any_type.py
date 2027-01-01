"""When each record is due and who has it, in a widget over records of any type (``nova/any_record.py``): the date in the field its own
type names with ``"due"``, beside the assignee every record has (part of #510). The clock is at 22:30 on December 10, 2026 in Halifax."""
import json
import re
from datetime import datetime, timezone

import pytest

from nova import clock
from nova import views as viewmod
from conftest import limit_field
from yardspace import _kind, basins, html, make, names, shown, view_of

TIDE = _kind("Tide", "Tide check", key="TDE", due="by", fields=[{"name": "by", "type": "datetime"}])
SOUNDING = _kind("Sounding", "Sounding", key="SND", due="by", fields=[{"name": "by", "type": "date"}])


@pytest.fixture
def yard(monkeypatch, tmp_path):
    hub, ids = basins(monkeypatch, tmp_path)
    monkeypatch.setattr(clock, "real", lambda: datetime(2026, 12, 11, 2, 30, tzinfo=timezone.utc))
    una, finn = hub.member("una"), hub.member("finn")
    for doc in (TIDE, SOUNDING):
        hub.approve(finn, "type", doc["id"], hub.propose("type", una, json.dumps(doc), "what the tide asks for")["version"])
    # when a sounding is due is read by fewer than read the sounding: Kit, at the online desk, reads the one and not the other
    limit_field(hub, "Sounding", "by", "berths")
    ids["High water"] = make(hub, "Tide", "High water", ids["Shelf"], by="2026-12-11T02:45:00Z")      # 22:45 on the 10th in Halifax
    ids["Sound the slip"] = make(hub, "Sounding", "Sound the slip", ids["Shelf"], by="2026-12-09")
    return hub, ids


HERE = "record.type in ['Chore', 'Claim', 'Tide', 'Sounding', 'YardNote']"


def test_each_row_says_who_has_it_and_when_it_is_due_by_its_own_type(yard):
    hub, ids = yard
    hub.assign(hub.member("una"), ids["Paint the bollards"], "finn")
    d = shown(hub, "una", where=HERE, columns=["title", "assignee", "due"])
    got = {r["name"]: (d["value"](r, "assignee"), d["value"](r, "due")) for r in d["rows"]}
    una, finn = hub.member("una")["name"], hub.member("finn")["name"]
    assert got == {"Sweep the slip": (una, "2026-12-10"), "Paint the bollards": (finn, "2026-12-11"), "Prop the hull": (una, None),
                   "Settle the scrape": (una, "2026-12-10"), "High water": (una, "2026-12-11T02:45:00Z"), "Sound the slip": (una, "2026-12-09"),
                   "Tide table": (una, None)}
    assert [c["label"] for c in d["columns"]] == ["Name", "Assignee", "Due"]
    page = html(hub, "una", d)
    assert finn in page and "2026-12-10 22:45" in page                                      # a time as it is in the yard


@pytest.mark.parametrize("where, found", [
    ("record.assignee == me", {"Settle the scrape"}),
    ("record.assignee == 'finn'", {"Settle the scrape"}),
    ("record.assignee in ['finn', 'kit']", {"Settle the scrape"}),
    ("record.assignee != me and record.type == 'Claim'", set()),
    ("record.due == today", {"Sweep the slip", "Settle the scrape", "High water"}),          # its day in the yard's own time zone
    ("record.due < today", {"Sound the slip"}),
    ("record.due > today", {"Paint the bollards"}),
    ("record.due <= today + 1d and record.due >= '2026-12-10'", {"Sweep the slip", "Settle the scrape", "High water", "Paint the bollards"}),
    ("record.due == null", {"Prop the hull", "Tide table"}),
    ("not record.due == null and record.type == 'Tide'", {"High water"}),
])
def test_a_condition_asks_who_has_it_and_when_it_is_due(yard, where, found):
    hub, ids = yard
    hub.assign(hub.member("una"), ids["Settle the scrape"], "finn")
    assert set(names(shown(hub, "finn", where=f"{HERE} and ({where})"))) - {"Count the silver"} == found


@pytest.mark.parametrize("query, found", [
    ("due >= startOfMonth() AND due <= endOfMonth()", {"Sweep the slip", "Paint the bollards", "Settle the scrape", "High water", "Sound the slip"}),
    ("due > endOfMonth()", set()),
    ("due < startOfWeek() + 3d", {"Sound the slip"}),          # (that week's Monday is the 7th)
    ("due in (today, 2026-12-11)", {"Sweep the slip", "Settle the scrape", "High water", "Paint the bollards"}),
])
def test_a_search_kept_in_a_view_asks_when_each_is_due_as_it_was_typed(yard, query, found):
    hub, _ = yard
    assert set(names(shown(hub, "finn", where=HERE, query=query))) == found


def test_a_list_is_ordered_by_when_each_is_due_and_those_with_no_date_come_last(yard):
    hub, _ = yard
    for down in (False, True):
        d = shown(hub, "una", where=HERE, sort="due", descending=down)
        days = [str(d["value"](r, "due") or "") for r in d["rows"]]
        dated = ["2026-12-10" if x.startswith("2026-12-11T02") else x for x in days if x]
        assert len(days) == 7 and days[5:] == ["", ""] and dated == sorted(dated, reverse=down) and len(set(dated)) == 3


def test_a_calendar_holds_each_on_the_day_it_is_due(yard):
    hub, _ = yard
    d = shown(hub, "una", kind="calendar", date="due", where=HERE)
    assert {day[5:]: [r["name"] for r in rows] for day, rows in d["days"].items()} == {
        "12-09": ["Sound the slip"], "12-10": ["Settle the scrape", "Sweep the slip", "High water"], "12-11": ["Paint the bollards"]}
    assert d["total"] == 5 and "22:45</span>" in html(hub, "una", d)


def test_a_due_date_kept_from_the_viewer_is_neither_said_nor_asked_by(yard):
    hub, ids = yard
    assert hub.read_record(hub.member("kit"), ids["Sound the slip"])["name"] == "Sound the slip"
    d = shown(hub, "kit", where="record.type in ['Sounding', 'Chore']", columns=["title", "due"], sort="due")
    assert "Sound the slip" in names(d)[2:] and "2026-12-09" not in html(hub, "kit", d)      # among those with none, last
    assert names(shown(hub, "kit", where="record.due < today")) == [] and names(shown(hub, "una", where="record.due < today")) == ["Sound the slip"]
    assert "Sound the slip" in names(shown(hub, "kit", where="record.due == null and record.type == 'Sounding'"))
    cal = shown(hub, "kit", kind="calendar", date="due")
    assert "2026-12-09" not in cal["days"] and "Settle the scrape" not in html(hub, "kit", cal) and cal["total"] == 3


def test_a_boards_filter_leaves_each_viewer_their_own(yard):
    hub, ids = yard
    hub.assign(hub.member("una"), ids["Paint the bollards"], "finn")
    w = {"kind": "board", "where": "record.type in ['Chore', 'Fault']", "columns": ["assignee", "due"],
         "quick": [{"label": "Mine", "where": "record.assignee == me"}, {"label": "Due by today", "where": "record.due <= today"}]}
    v, wrong = view_of(hub, w)
    assert not wrong, wrong

    def chosen(who, *filters):
        me = hub.member(who)
        return viewmod.compute(hub, me, v, viewmod.context(hub, me, v, None), {1: list(filters)})[0]
    mine = chosen("finn", 0)
    assert {r["name"] for rows in mine["groups"].values() for r in rows} == {"Paint the bollards", "Count the silver"}
    both = chosen("una", 0, 1)
    assert {r["name"] for rows in both["groups"].values() for r in rows} == {"Sweep the slip"}
    assert f"{hub.member('finn')['name']} · 2026-12-11" in re.sub(r"<[^>]+>", "", html(hub, "finn", mine))   # (a date is one piece)


def test_the_view_editors_pickers_say_them():
    rules = {"rules": [{"path": "assignee", "op": "==", "me": True}, {"path": "due", "op": "<=", "today": "+7d"}]}
    where = viewmod.where_of(rules)
    assert where == "record.assignee == me and record.due <= today + 7d" and viewmod.where_parts(where)["rules"] == rules["rules"]
