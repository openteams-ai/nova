"""A view's calendar, drawn on the server: a table of weeks, each day a cell with the records on it (``nova/views_calendar.py``).

It needs no script: a record is a link, the months beside it are links, and the records a full day has no room for are in a
``<details>``. Today and the days of the months beside it are told by more than their colour. Where its box is narrow (a phone, a
small widget) the same table reads as a list of the days that hold something, each with its weekday.
"""

from __future__ import annotations

import calendar
import html
from datetime import date, timedelta

from ..views_calendar import Week, span

A_DAY, A_DAY_OF_A_WEEK = 4, 24   # records a day shows before "3 more"


def e(s) -> str:
    return html.escape(str(s), quote=True)


def name_of(first: date) -> str:
    if isinstance(first, Week):
        return f"Week of {calendar.month_name[first.month]} {first.day}, {first.year}"
    return f"{calendar.month_name[first.month]} {first.year}"


def _cell(day: date, first: date, today: date, entries: list[str]) -> str:
    week = isinstance(first, Week)
    out = not week and day.month != first.month
    said = f"{calendar.month_abbr[day.month]} {day.day}" if out or week or day.day == 1 else str(day.day)
    most = A_DAY_OF_A_WEEK if week else A_DAY
    room = most if len(entries) > most + 1 else most + 1   # (never "1 more", which takes the room of the one)
    more = len(entries) - room
    kept = "".join(f"<li>{x}</li>" for x in entries[:room])
    rest = (f'<details class="month-more"><summary>{more} more<span class="vh"> on {calendar.month_name[day.month]} {day.day}</span></summary>'
            f'<ul>{"".join(f"<li>{x}</li>" for x in entries[room:])}</ul></details>') if more > 0 else ""
    cls = "month-day" + (" out" if out else "") + (" today" if day == today else "") + ("" if entries else " none")
    return (f'<td class="{cls}"{" aria-current=" + chr(34) + "date" + chr(34) if day == today else ""}><time datetime="{day.isoformat()}">'
            f'<span class="month-wd">{calendar.day_abbr[day.weekday()]} </span>{said}</time>'
            + ('<span class="month-now">Today</span>' if day == today else "") + (f"<ul>{kept}</ul>{rest}" if entries else "") + "</td>")


def draw(first: date, days: dict[str, list[str]], today: date, *, title: str, nav: str = "", empty: str = "", cut: str = "") -> str:
    """The month (or the week) beginning on ``first``. ``days``: each day's records, as drawn. ``nav``: the links to the months beside it;
    ``empty``: what it says when no day holds any; ``cut``: that there are more than it draws."""
    lo, hi = span(first)
    heads = "".join(f'<th scope="col"><abbr title="{calendar.day_name[i]}">{calendar.day_abbr[i]}</abbr></th>' for i in range(7))
    all_days = [lo + timedelta(days=i) for i in range((hi - lo).days + 1)]
    rows = "".join("<tr>" + "".join(_cell(d, first, today, days.get(d.isoformat()) or []) for d in all_days[i:i + 7]) + "</tr>"
                   for i in range(0, len(all_days), 7))
    return (f'<div class="month"><div class="month-head"><h3>{e(name_of(first))}</h3>{nav}</div>'
            f'<table class="month-grid nostack"><caption class="vh">{e(title)}, {e(name_of(first))}</caption><thead><tr>{heads}</tr></thead>'
            f"<tbody>{rows}</tbody></table>{'' if days else empty}{cut}</div>")
