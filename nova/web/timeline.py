"""A view's timeline, drawn on the server as SVG: each record a bar from one date to another, in bands by a field, with
a line across for today.

It is geometry first: ``layout`` takes days in and gives numbers out (the same every time, nothing
random), and ``draw`` writes them as SVG. Nothing in it moves a record, and it needs no script: each bar is a link to
its record (with a tooltip in words), and the dates are also in a table below the chart (``<details>``), so no date is
read from position or colour alone.

* **The days.** A bar runs from the start day to the end day, both included (it ends where the next day begins). A
  record holding only one of its two dates is a point, at the middle of that day; one holding neither is not drawn, and
  is counted in a line under the chart. A start after its end is read the other way round.
* **The range.** From the first day to the last, with today always inside it and a little room round it.
* **The bands.** One for each value of the grouping field, by name (those with none last), a bar to a row, bars in a
  band by their first day. Each band takes the next of the chart's colours (``--series-1`` to ``--series-8``, stepped
  separately for the dark theme), text is in the page's text colour.
* **Progress.** A bar that says how much of what is under it is done (``done`` of ``of``) is drawn faint, its done
  share solid from its start, and "4 of 9 done" is in its name, its tooltip and the table.
* **The axis.** Weeks (their Mondays) under about ten weeks, else months, else years, thinned to at most a dozen. A
  name at the drawing's edge is set against the edge, so none is cut off; "Today" is on a line of its own above them.
"""

from __future__ import annotations

import calendar
import html
import math
from datetime import date, timedelta

W = 900             # the drawing's width (it is scaled to its box)
GUTTER = 132        # room on the left for a band's name, when the bars are grouped
EDGE = 16           # room on the right, and on the left when there are no names
AXIS = 42           # room on top: "Today" on the top line, the days on the line below it
ROW = 24            # a bar's row
BAR = 14            # a bar's height
BAND = 8            # room above and below a band's rows
MIN_BAR = 4         # the least a bar's width: a day over a long range
MAX_TICKS = 12
GLYPH = 6.4         # what one letter of a label takes, for deciding which side of a bar it fits on
NAME = 40           # letters of a bar's name drawn
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def e(s) -> str:
    return html.escape(str(s), quote=True)


class Scale:
    """Days to places along the chart: ``x(d)`` is where day ``d`` begins, ``x(d, 0.5)`` its middle."""

    def __init__(self, lo: date, hi: date, left: float, right: float):
        self.lo, self.hi, self.left, self.right = lo, hi, left, right
        self.per_day = (right - left) / max(1, (hi - lo).days)

    def x(self, d: date, part: float = 0.0) -> float:
        return self.left + ((d - self.lo).days + part) * self.per_day


def _bar_days(b: dict) -> tuple[date, date]:
    """The first and last day a record holds (the same for a point)."""
    days = [d for d in (b.get("start"), b.get("end")) if d]
    return min(days), max(days)


def _ticks(lo: date, hi: date) -> list[tuple[date, str]]:
    """The days the axis names, with their words: Mondays, month starts or year starts, at most ``MAX_TICKS``."""
    span = (hi - lo).days
    out: list[tuple[date, str]] = []
    if span <= 70:
        d = lo + timedelta(days=(7 - lo.weekday()) % 7)
        while d <= hi:
            out.append((d, f"{d.day} {MONTHS[d.month - 1]}"))
            d += timedelta(days=7)
        return out
    if span <= 800:
        months = []
        y, m = lo.year, lo.month
        while date(y, m, 1) <= hi:
            if date(y, m, 1) >= lo:
                months.append(date(y, m, 1))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        step = next((s for s in (1, 2, 3, 6, 12) if math.ceil(len(months) / s) <= MAX_TICKS), 12)
        months = [d for d in months if (d.year * 12 + d.month) % step == 0] if step > 1 else months
        return [(d, f"{MONTHS[d.month - 1]} {d.year}" if d.month == 1 or i == 0 else MONTHS[d.month - 1])
                for i, d in enumerate(months)]
    years = list(range(lo.year + (lo.month > 1 or lo.day > 1), hi.year + 1))
    step = math.ceil(len(years) / MAX_TICKS) or 1
    return [(date(y, 1, 1), str(y)) for y in years if y % step == 0]


def layout(bars: list[dict], today: date, *, grouped: bool = False, width: int = W) -> dict:
    """Where each bar goes. ``bars``: dicts with ``start`` and ``end`` (days, one of them may be None; not both) and
    ``group`` (text; "" for none); any other key is kept. Returns ``scale`` (a ``Scale``), ``today_x``, ``ticks``
    (``(x, words)``), ``bands`` (``{group, color, y, height, bars}``, each bar given ``x0``, ``x1``, ``y`` (its top),
    ``point``, and for a point ``cx`` and ``cy``) and the drawing's ``width`` and ``height``."""
    left = GUTTER if grouped else EDGE
    right = width - EDGE
    spans = [_bar_days(b) for b in bars]
    first = min([a for a, _ in spans] + [today])
    last = max([b for _, b in spans] + [today]) + timedelta(days=1)
    pad = max(2, math.ceil((last - first).days * 0.03))
    scale = Scale(first - timedelta(days=pad), last + timedelta(days=pad), left, right)
    groups = sorted({b["group"] for b in bars}, key=lambda g: (g == "", g.casefold(), g))
    bands, y = [], float(AXIS)
    for k, g in enumerate(groups):
        mine = sorted((b for b in bars if b["group"] == g), key=lambda b: (*_bar_days(b), str(b.get("title", ""))))
        placed = []
        for i, b in enumerate(mine):
            a, z = _bar_days(b)
            top = y + BAND + i * ROW + (ROW - BAR) / 2
            if b.get("start") and b.get("end"):  # a span: from the start of its first day to the end of its last
                x0, x1 = scale.x(a), scale.x(z, 1)
                if x1 - x0 < MIN_BAR:
                    x0, x1 = (x0 + x1) / 2 - MIN_BAR / 2, (x0 + x1) / 2 + MIN_BAR / 2
                placed.append({**b, "x0": x0, "x1": x1, "y": top, "point": False})
            else:
                cx = scale.x(a, 0.5)
                placed.append({**b, "x0": cx - BAR / 2, "x1": cx + BAR / 2, "y": top, "point": True,
                               "cx": cx, "cy": top + BAR / 2})
        height = 2 * BAND + len(mine) * ROW
        bands.append({"group": g, "color": k % 8 + 1 if grouped else 1, "y": y, "height": height, "bars": placed})
        y += height
    return {"scale": scale, "today_x": scale.x(today, 0.5), "bands": bands, "width": width, "height": y + BAND,
            "ticks": [(scale.x(d), words) for d, words in _ticks(scale.lo, scale.hi)]}


def _short(s: str, n: int) -> str:
    return s if len(s) <= n else s[: max(1, n - 1)] + "…"


def _said(b: dict) -> str:
    a, z = b.get("start"), b.get("end")
    return f"{a.isoformat()} to {z.isoformat()}" if a and z and a != z else (a or z).isoformat()


def _done(b: dict) -> str:
    """How much of what is under a bar is done, in words ("4 of 9 done"); "" for a bar that does not say."""
    return f"{b['done']} of {b['of']} done" if b.get("of") is not None else ""


def _name_at(b: dict, left: float, right: float) -> tuple[float, str, str]:
    """Where a bar's name goes and how: beside it on the right when it fits there, else on the left, else on the side
    with more room, cut short (its name is cut and its progress, when it has one, kept whole while there is room for
    it and a few letters of the name)."""
    done = f" ({_done(b)})" if _done(b) else ""
    name = _short(str(b.get("title", "")), NAME)
    text = name + done
    need = len(text) * GLYPH

    def fit(room):
        n = int(room / GLYPH)
        return text if need <= room else (_short(name, n - len(done)) + done if n - len(done) >= 4 else _short(text, n))
    room_r, room_l = right - (b["x1"] + 6), (b["x0"] - 6) - left
    if need <= room_r or (need > room_l and room_r >= room_l):
        return b["x1"] + 6, "start", fit(room_r)
    return b["x0"] - 6, "end", fit(room_l)


def draw(bars: list[dict], today: date, *, title: str, href, grouped: bool = False, undated: int = 0, cut: int = 0,
         limit: int = 0, none_name: str = "None") -> str:
    """The timeline as HTML: the chart (when anything is dated), the line counting what it leaves out, and the dates in
    a table. ``bars`` as ``layout`` takes them, with ``ref`` and ``title``; ``href`` turns a bar's ``ref`` into the
    address of its record."""
    notes = []
    if undated:
        notes.append(f"{undated} record{' has' if undated == 1 else 's have'} no dates and "
                     f"{'is' if undated == 1 else 'are'} not drawn.")
    if cut:
        notes.append(f"{cut} more dated record{'' if cut == 1 else 's'} {'is' if cut == 1 else 'are'} past the "
                     f"limit of {limit} and not drawn.")
    note = f"<p class='muted tl-undated'>{e(' '.join(notes))}</p>" if notes else ""
    if not bars:
        return f"<p class='muted'>Nothing to draw: no record here has a date.</p>{note}"
    lay = layout(bars, today, grouped=grouped)
    sc, left, right, height = lay["scale"], lay["scale"].left, lay["scale"].right, lay["height"]
    out = []
    for x, words in lay["ticks"]:
        half = len(words) * GLYPH / 2  # a name that would run past the drawing's edge is set against the edge
        edge = "start" if x - half < 0 else "end" if x + half > lay["width"] else "middle"
        out.append(f'<line class="tl-grid" x1="{x:.1f}" x2="{x:.1f}" y1="{AXIS - 4}" y2="{height:.1f}"/>'
                   f'<text class="tl-tick" x="{x:.1f}" y="{AXIS - 10}" text-anchor="{edge}">{e(words)}</text>')
    for band in lay["bands"]:
        if band["y"] > AXIS:
            out.append(f'<line class="tl-sep" x1="{EDGE}" x2="{right:.1f}" y1="{band["y"]:.1f}" y2="{band["y"]:.1f}"/>')
        if grouped:
            out.append(f'<text class="tl-band" x="{EDGE}" y="{band["y"] + BAND + ROW / 2 + 4:.1f}">'
                       f'<title>{e(band["group"] or none_name)}</title>'
                       f'{e(_short(band["group"] or none_name, 16))}</text>')
        for b in band["bars"]:
            tip = f"{b.get('title', '')}: {_said(b)}" + (f", {_done(b)}" if _done(b) else "")
            if b["point"]:
                cx, cy, r = b["cx"], b["cy"], BAR / 2
                mark = (f'<polygon class="tl-mark" points="{cx:.1f},{cy - r:.1f} {cx + r:.1f},{cy:.1f} '
                        f'{cx:.1f},{cy + r:.1f} {cx - r:.1f},{cy:.1f}"/>')
            elif b.get("of"):  # faint, its done share solid
                share = (b["x1"] - b["x0"]) * b["done"] / b["of"]
                mark = (f'<rect class="tl-mark tl-part" x="{b["x0"]:.1f}" y="{b["y"]:.1f}" '
                        f'width="{b["x1"] - b["x0"]:.1f}" height="{BAR}" rx="3"/>'
                        + (f'<rect class="tl-done" x="{b["x0"]:.1f}" y="{b["y"]:.1f}" width="{share:.1f}" '
                           f'height="{BAR}" rx="3"/>' if share else ""))
            else:
                mark = (f'<rect class="tl-mark" x="{b["x0"]:.1f}" y="{b["y"]:.1f}" width="{b["x1"] - b["x0"]:.1f}" '
                        f'height="{BAR}" rx="3"/>')
            nx, anchor, text = _name_at(b, left, right)
            out.append(f'<a class="tl-bar vl-s{band["color"]}" href="{e(href(b["ref"]))}">{mark}'
                       f'<text class="tl-name" x="{nx:.1f}" y="{b["y"] + BAR - 3:.1f}" text-anchor="{anchor}">'
                       f'{e(text)}</text><title>{e(tip)}</title></a>')
    tx = lay["today_x"]
    side = "start" if tx < left + 24 else "end" if tx > right - 24 else "middle"
    out.append(f'<line class="tl-today" x1="{tx:.1f}" x2="{tx:.1f}" y1="{AXIS - 2}" y2="{height:.1f}"/>'
               f'<text class="tl-todaylabel" x="{tx:.1f}" y="11" text-anchor="{side}">Today</text>')
    span = f"{sc.lo.isoformat()} to {sc.hi.isoformat()}"
    svg = (f'<svg class="tl-svg" viewBox="0 0 {lay["width"]} {height:.0f}" role="group" '
           f'aria-label="{e(f"{title}: {len(bars)} drawn, {span}")}" preserveAspectRatio="xMinYMin meet">'
           f'{"".join(out)}</svg>')
    legend = ""
    if grouped and len(lay["bands"]) > 1:
        legend = "<ul class='vl-legend'>" + "".join(
            f"<li><span class='vl-key vl-s{b['color']}'></span>{e(b['group'] or none_name)}</li>"
            for b in lay["bands"]) + "</ul>"
    progress = any(b.get("of") is not None for b in bars)
    rows = "".join(
        f"<tr><th scope='row'><a href=\"{e(href(b['ref']))}\">{e(b.get('title', ''))}</a></th>"
        + (f"<td>{e(b['group'] or none_name)}</td>" if grouped else "")
        + f"<td>{e(b['start'].isoformat() if b.get('start') else '')}</td>"
        f"<td>{e(b['end'].isoformat() if b.get('end') else '')}</td>"
        + (f"<td>{e(_done(b))}</td>" if progress else "") + "</tr>"
        for band in lay["bands"] for b in band["bars"])
    heads = "<th scope='col'>Record</th>" + ("<th scope='col'>Group</th>" if grouped else "") \
        + "<th scope='col'>Start</th><th scope='col'>End</th>" + ("<th scope='col'>Done</th>" if progress else "")
    table = (f"<details class='vl-data'><summary>The dates</summary><div class='tablewrap'><table><thead><tr>{heads}"
             f"</tr></thead><tbody>{rows}</tbody></table></div></details>")
    return f"<figure class='vl tl'>{legend}<div class='tl-wrap'>{svg}</div></figure>{note}{table}"
