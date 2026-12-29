"""A view's calendar: the records of a widget on the days their date falls on, a month at a time.

    {
      "kind": "calendar",
      "type": "Task",
      "date": "due",
      "where": "record.status != 'done'"
    }

``date`` is a date or a time field of the type, or when the record last changed (``meta.lastUpdated``; ``updated`` over records of any
type, which have no other date, but for one that each type its ``query`` names has). A day is the organization's: a time that says its zone, or is kept in UTC, is on the day it is in the
organization's time zone, and one that says none is the organization's already.

The month is in the address (``month<n>=2026-12``, ``n`` the widget's place among the view's), so a month is a link, shared and
kept as the page's is; with none it is this month. It is drawn in whole weeks, Monday to Sunday, so its first and last weeks hold a
few days of the months beside it, and their records too: all of these are what the widget's number counts.
``nova/web/month.py`` draws it.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

from . import clock, schema
from .natural import natural_key

MONTH = re.compile(r"(\d{4})-(\d\d)")
YEARS = range(1900, 3000)


def first_of(text) -> date | None:
    """The first day of a month as an address says it (``2026-12``), or None for what is no month."""
    m = MONTH.fullmatch(text) if isinstance(text, str) else None
    if not m or int(m[1]) not in YEARS or not 1 <= int(m[2]) <= 12:
        return None
    return date(int(m[1]), int(m[2]), 1)


def chosen(query: dict | None, view) -> dict[int, date]:
    """The months asked for in an address, by the widget's place among the view's, from 1. A place that is no calendar, or a month
    that is none, is nobody's, and ignored."""
    out = {}
    for n, w in enumerate(view.widgets, 1):
        got = (query or {}).get(f"month{n}")
        first = first_of(got[0] if isinstance(got, list) and got else got)
        if w["kind"] == "calendar" and first:
            out[n] = first
    return out


def beside(first: date, months: int) -> date:
    """The first day of the month ``months`` after (or before) the one that begins on ``first``."""
    n = first.year * 12 + first.month - 1 + months
    return date(n // 12, n % 12 + 1, 1)


def span(first: date) -> tuple[date, date]:
    """The first and last day drawn: the whole weeks, Monday to Sunday, that hold the month beginning on ``first``."""
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    return first - timedelta(days=first.weekday()), last + timedelta(days=6 - last.weekday())


def day_of(value, tz) -> date | None:
    """The day a date or a time falls on in the organization's zone; None for no whole date."""
    try:
        return date.fromisoformat(clock.shown(value, tz)[:10])
    except ValueError:
        return None


def date_path(hub, w: dict, row: dict) -> str | None:
    """Where the widget's date is in the record ``row``; None when the field is gone since."""
    from .views_query import CHANGED
    if w["date"] in (CHANGED, "updated") and (w["type"] == schema.ROOT or w["date"] == CHANGED):
        return CHANGED
    rt = hub.record_type(row.get("resourceType") if w["type"] == schema.ROOT else w["type"])
    return (rt and rt.field(w["date"]) or {}).get("path")


def month(hub, w: dict, rows: list[dict]) -> dict:
    """The widget's month from its rows: ``days``, the records of each day drawn that has some (``2026-12-10``), by their time and then their name,
    ``rows``, all of those, at most the widget's ``limit``, and ``total``, how many there are."""
    tz, (lo, hi) = hub.engine.zone(), span(w["first"])
    on = []
    for r in rows:
        path = date_path(hub, w, r)
        v = schema.first(r, path) if path else None
        d = day_of(v, tz)
        if d and lo <= d <= hi:
            on.append((clock.shown(v, tz), natural_key(hub.title(r)), d, r))
    on.sort(key=lambda x: x[:2])
    days: dict = {}
    for *_, d, r in on[: w["limit"]]:
        days.setdefault(d.isoformat(), []).append(r)
    return {"days": days, "rows": [r for rs in days.values() for r in rs], "total": len(on)}
