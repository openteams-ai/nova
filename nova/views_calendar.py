"""A view's calendar: the records of a widget on the days their date falls on, a month or a week at a time.

    {
      "kind": "calendar",
      "type": "Task",
      "date": "due",
      "where": "record.status != 'done'"
    }

``date`` is a date or a time field of the type, or when the record last changed (``meta.lastUpdated``). Over records of any type it is
``due``, the date each one's own type says it is due by, ``updated``, or a date that each type its ``query`` names has. A day is the organization's: a time that says its
zone, or is kept in UTC, is on the day it is in the organization's time zone, and one that says none is the organization's already.

The month is in the address (``month<n>=2026-12``, ``n`` the widget's place among the view's), so a month is a link, shared and
kept as the page's is; with none it is this month. It is drawn in whole weeks, Monday to Sunday, so its first and last weeks hold a
few days of the months beside it, and their records too: all of these are what the widget's number counts. A week
(``week<n>=2026-12-07``, any day of it) is its seven days (``Week``). What has no date is on no day, and is counted below.
``nova/web/month.py`` draws it.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

from . import clock, schema
from .natural import natural_key

MONTH, DAY = re.compile(r"(\d{4})-(\d\d)"), re.compile(r"\d{4}-\d\d-\d\d")
YEARS = range(1900, 3000)


class Week(date):
    """The Monday a week drawn alone begins on, where a month has its first day."""


def week_of(day: date) -> Week:
    monday = day - timedelta(days=day.weekday())
    return Week(monday.year, monday.month, monday.day)


def _week(text) -> Week | None:
    """The week of a day as an address says it (``2026-12-07``), or None for what is no day."""
    try:
        day = date.fromisoformat(text) if isinstance(text, str) and DAY.fullmatch(text) else None
    except ValueError:
        return None
    return week_of(day) if day and day.year in YEARS else None


def first_of(text) -> date | None:
    """The first day of a month as an address says it (``2026-12``), or None for what is no month."""
    m = MONTH.fullmatch(text) if isinstance(text, str) else None
    if not m or int(m[1]) not in YEARS or not 1 <= int(m[2]) <= 12:
        return None
    return date(int(m[1]), int(m[2]), 1)


def chosen(query: dict | None, view) -> dict[int, date]:
    """The months and weeks asked for in an address, by the widget's place among the view's, from 1. A place that is no calendar, or a
    month or week that is none, is nobody's, and ignored."""
    out = {}

    def said(key: str):
        got = (query or {}).get(key)
        return got[0] if isinstance(got, list) and got else got
    for n, w in enumerate(view.widgets, 1):
        first = _week(said(f"week{n}")) or first_of(said(f"month{n}"))
        if w["kind"] == "calendar" and first:
            out[n] = first
    return out


def beside(first: date, by: int) -> date:
    """The first day of the month (the week) ``by`` after, or before, the one that begins on ``first``."""
    if isinstance(first, Week):
        return first + timedelta(weeks=by)
    n = first.year * 12 + first.month - 1 + by
    return date(n // 12, n % 12 + 1, 1)


def other(first: date, today: date) -> date:
    """The same days the other way: the month most of a week is in, or the first week that begins in a month; today's, when today is in it."""
    if isinstance(first, Week):
        day = today if first <= today <= first + timedelta(days=6) else first + timedelta(days=3)
        return date(day.year, day.month, 1)
    return week_of(today if (today.year, today.month) == (first.year, first.month) else first + timedelta(days=6))


def span(first: date) -> tuple[date, date]:
    """The first and last day drawn: the whole weeks, Monday to Sunday, that hold the month beginning on ``first``; a week's own."""
    if isinstance(first, Week):
        return first, first + timedelta(days=6)
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    return first - timedelta(days=first.weekday()), last + timedelta(days=6 - last.weekday())


def day_of(value, tz) -> date | None:
    """The day a date or a time falls on in the organization's zone; None for no whole date."""
    try:
        return date.fromisoformat(clock.shown(value, tz)[:10])
    except ValueError:
        return None


def date_of(hub, w: dict):
    """What reads the widget's date in a record: ``date_of(hub, w)(record)``, None for one without it."""
    from .views_query import CHANGED
    if w["type"] == schema.ROOT and w["date"] == "due":
        from .any_record import due_of
        return lambda r: due_of(hub, r)
    if w["date"] == CHANGED or w["type"] == schema.ROOT and w["date"] == "updated":
        return lambda r: schema.first(r, CHANGED)

    def dated(r: dict):
        rt = hub.record_type(r.get("resourceType") if w["type"] == schema.ROOT else w["type"])
        path = (rt and rt.field(w["date"]) or {}).get("path")
        return schema.first(r, path) if path else None   # (no path: the field is gone since)
    return dated


def month(hub, w: dict, rows: list[dict]) -> dict:
    """The widget's month (or week) from its rows: ``days``, the records of each day drawn that has some (``2026-12-10``), by their time and then
    their name, ``rows``, all of those, at most the widget's ``limit``, ``total``, how many there are, and ``undated``, how many have no date."""
    tz, dated, (lo, hi) = hub.engine.zone(), date_of(hub, w), span(w["first"])
    on, undated = [], 0
    for r in rows:
        v = dated(r)
        d = day_of(v, tz)
        undated += d is None
        if d and lo <= d <= hi:
            on.append((clock.shown(v, tz), natural_key(hub.title(r)), d, r))
    on.sort(key=lambda x: x[:2])
    days: dict = {}
    for *_, d, r in on[: w["limit"]]:
        days.setdefault(d.isoformat(), []).append(r)
    return {"days": days, "rows": [r for rs in days.values() for r in rs], "total": len(on), "undated": undated}
