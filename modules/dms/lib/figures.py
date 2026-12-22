"""Figures drawn from source text (dms): :func:`draw` turns what an agent or a person writes into an SVG, and a PNG when
Collabora is set up, so the figure can sit in a Word document and be redrawn when its source is revised.

Three kinds of source:

* ``dot``: Graphviz DOT, drawn by the ``dot`` binary as a subprocess with a time limit, a size cap, an empty environment,
  no shell and the source on its standard input. Attributes that make ``dot`` read a file are refused in words.
* ``chart``: a small JSON spec Nova draws itself (no plotting library): ``bar`` and ``line`` (title, x labels, series, y axis
  label) and ``gantt`` (tasks with start and end as month numbers or ISO dates, optional groups and milestones).
* ``svg``: SVG cleaned of anything that runs or fetches: scripts, ``foreignObject``, event attributes, links that do not
  point inside the file, and outside ``url()`` references. A document type declaration is refused, so no entity can expand.

Every SVG that comes back, whatever its source, has been through the cleaner. Standard library only; the PNG comes from
Collabora's conversion (nova.integrations.collabora.convert)."""

import json
import math
import os
import re
import shutil
import signal
import subprocess
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from xml.sax.saxutils import escape

KINDS = ("dot", "chart", "svg")
DOT_TIMEOUT = 10.0          # seconds ``dot`` may take before it is stopped
MAX_DOT_SOURCE = 100_000    # bytes of DOT
MAX_SVG_SOURCE = 2_000_000  # bytes of SVG taken in (and of SVG ``dot`` may give back)
MAX_CHART_SOURCE = 100_000  # bytes of chart spec
MAX_POINTS = 60             # x labels in a bar or line chart, tasks in a Gantt chart
MAX_SERIES = 6

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ACCENT = "#1f5fbf"
GREYS = ["#222222", "#666666", "#999999", "#bbbbbb", "#444444"]
FONT = "Helvetica, Arial, sans-serif"


class FigureError(ValueError):
    """The source cannot be drawn; the message says why, in words a person or an agent can act on."""


# What an agent is told before it draws (generic: nothing here is about any one organization or kind of document).
GUIDE = """\
Drawing a figure

Pick the kind by what the figure shows:
- svg: a flow, an architecture or a concept. You design it yourself.
- chart: numbers (bar, line) and schedules (gantt). Nova draws it from a JSON spec:
  {"type": "bar", "x": ["North", "South"], "y_label": "Hours", "series": [{"name": "Today", "values": [12, 9]}]}
  {"type": "line", ...the same keys...}
  {"type": "gantt", "tasks": [{"name": "Trial", "start": 1, "end": 3, "group": "Phase 1"},
   {"name": "Go live", "at": 4, "milestone": true}]}   (start, end, at: month numbers or ISO dates)
- dot: only for a graph with too many nodes to place by hand.

Every figure:
- One idea per figure. Use the words of the text around it, and the same names.
- No title inside: the caption is under the figure.

An svg figure:
- 3 to 7 boxes. Canvas: viewBox="0 0 680 H", width="680", height="H"; 680 units is the page's text width.
  White background; font-family="Helvetica, Arial, sans-serif" on the <svg> element.
- Colours: ink #17324d, muted text #5b6675, blue #1f5fbf, pale blue fill #eef3fb, teal #2a8c82,
  amber #e0a030, grey #c9d1da, grid #e3e8ee.
- Text: labels 14 to 16, notes 12.5, never under 12.
- A label is about 0.56 x font-size wide for each character (bold 0.6). Leave 12 units of padding on each
  side of it inside its box. Too long: widen the box, or write a second <text> line under the first.
- Boxes: rx 8 to 10, stroke-width 1.5. One filled box (blue, white text) for the main thing.
- Arrows: muted (#5b6675), small heads, straight or with square turns, never across a box or any text.
  Leave 40 units or more between boxes that an arrow joins.
- Set sizes and places with attributes: no <style>, no dominant-baseline. To centre a line of text in a box,
  use text-anchor="middle" with y = the box's middle + 5.
- No scripts, links, images or references to anything outside the file.

Example:
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 186" width="680" height="186" font-family="Helvetica, Arial, sans-serif">
<defs><marker id="head" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="#5b6675"/></marker></defs>
<rect width="680" height="186" fill="#ffffff"/>
<g fill="#eef3fb" stroke="#1f5fbf" stroke-width="1.5"><rect x="20" y="24" width="170" height="80" rx="9"/><rect x="490" y="24" width="170" height="80" rx="9"/></g>
<rect x="255" y="24" width="170" height="80" rx="9" fill="#1f5fbf"/>
<g text-anchor="middle" font-size="15" font-weight="bold" fill="#17324d"><text x="105" y="59">Request</text><text x="575" y="59">Work plan</text><text x="340" y="59" fill="#ffffff">Triage</text></g>
<g text-anchor="middle" font-size="12.5" fill="#5b6675"><text x="105" y="83">a form or an email</text><text x="575" y="83">one owner for each job</text><text x="340" y="83" fill="#dce8fa">checked and ranked</text></g>
<g fill="none" stroke="#5b6675" stroke-width="1.5" marker-end="url(#head)"><path d="M190 64H253"/><path d="M425 64H488"/><path d="M340 104V144H105V106" stroke-dasharray="5 4"/></g>
<text x="222" y="163" text-anchor="middle" font-size="12.5" fill="#5b6675">asks for missing details</text>
</svg>
"""


# ------------------------------------------------------------------------------------------------------------ the SVG cleaner
_DROP_ELEMENTS = {"script", "foreignobject", "iframe", "object", "embed", "set", "animate", "handler", "listener"}
_URL = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.I | re.S)
_IMPORT = re.compile(r"@import[^;]*;?", re.I)


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1] if name.startswith("{") else name


def _scrub_css(css: str) -> str:
    css = _IMPORT.sub("", css)
    return _URL.sub(lambda m: m.group(0) if m.group(2).strip().startswith("#") else "none", css)


def clean_svg(source: bytes | str) -> bytes:
    """``source`` as a safe SVG document (bytes), or :class:`FigureError` when it is not SVG, has a document type
    declaration, or is too large."""
    data = source.encode("utf-8") if isinstance(source, str) else bytes(source or b"")
    if not data.strip():
        raise FigureError("The SVG is empty.")
    if len(data) > MAX_SVG_SOURCE:
        raise FigureError(f"The SVG is larger than {MAX_SVG_SOURCE // 1_000_000} MB.")
    if re.search(rb"<!\s*(DOCTYPE|ENTITY)", data, re.I):
        raise FigureError("The SVG has a document type declaration or an entity, which is not accepted: remove the DOCTYPE line.")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise FigureError(f"This is not well-formed SVG: {e}.") from None
    if root.tag != f"{{{SVG_NS}}}svg":
        raise FigureError("This is not an SVG document: its top element must be <svg xmlns=\"http://www.w3.org/2000/svg\">.")
    _clean_tree(root)
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", XLINK_NS)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")


def _clean_tree(el) -> None:
    for child in list(el):
        if _local(child.tag).lower() in _DROP_ELEMENTS:
            el.remove(child)
            continue
        _clean_tree(child)
    for name in list(el.attrib):
        local = _local(name).lower()
        value = el.attrib[name]
        if local.startswith("on"):
            del el.attrib[name]
        elif local == "href" and not value.strip().startswith("#"):
            del el.attrib[name]
        elif local == "style":
            el.attrib[name] = _scrub_css(value)
        elif "url(" in value.lower() and not all(m.group(2).strip().startswith("#") for m in _URL.finditer(value)):
            del el.attrib[name]
    if _local(el.tag).lower() == "style" and el.text:
        el.text = _scrub_css(el.text)


# ------------------------------------------------------------------------------------------------------------------- dot
_FILE_ATTRS = re.compile(r"""(?<![A-Za-z0-9_])["']?\s*(image|shapefile|fontpath|imagepath|stylesheet)\s*["']?\s*=""", re.I)
_HTML_IMG = re.compile(r"<\s*img\b", re.I)


def _check_dot(source: str) -> bytes:
    data = source.encode("utf-8")
    if not source.strip():
        raise FigureError("The DOT source is empty.")
    if len(data) > MAX_DOT_SOURCE:
        raise FigureError(f"The DOT source is larger than {MAX_DOT_SOURCE // 1000} KB.")
    if "\x00" in source:
        raise FigureError("The DOT source holds a null character.")
    hit = _FILE_ATTRS.search(source) or _HTML_IMG.search(source)
    if hit:
        word = "an <img> in a label" if hit.re is _HTML_IMG else f"the attribute {hit.group(1).lower()}="
        raise FigureError(f"The DOT source uses {word}, which makes Graphviz read a file from the server and is not allowed: "
                          "draw the shapes with nodes and edges, or give the figure as SVG.")
    return data


def _draw_dot(source: str, timeout: float | None) -> bytes:
    data = _check_dot(source)
    exe = shutil.which("dot")
    if not exe:
        raise FigureError("Graphviz is not installed on this server (the dot program was not found), so a DOT figure cannot be "
                          "drawn. Give the figure as a chart spec or SVG instead, or ask an administrator to install Graphviz.")
    limit = DOT_TIMEOUT if timeout is None else timeout
    proc = subprocess.Popen([exe, "-Tsvg"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env={}, shell=False, start_new_session=True)
    try:
        out, err = proc.communicate(data, timeout=limit)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()
        raise FigureError(f"Graphviz did not finish within {limit:g} seconds and was stopped: simplify the diagram.") from None
    if proc.returncode != 0 or not out.strip():
        why = " ".join(err.decode("utf-8", "replace").split())[:300] or f"exit status {proc.returncode}"
        raise FigureError(f"Graphviz could not draw this DOT source: {why}")
    if len(out) > MAX_SVG_SOURCE:
        raise FigureError("The drawing is larger than 2 MB: simplify the diagram.")
    return re.sub(rb"<!DOCTYPE[^>]*>", b"", out, count=1, flags=re.I)   # Graphviz's own, with no internal subset


# ------------------------------------------------------------------------------------------------------------------ chart
def _num(v, where: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise FigureError(f"{where} must be a number, not {json.dumps(v)[:30]}.")
    return float(v)


def _text(spec: dict, key: str, default: str = "") -> str:
    v = spec.get(key, default)
    if not isinstance(v, str):
        raise FigureError(f"The chart's {key} must be text.")
    return v.strip()


def _txt(x, y, s, size=11, anchor="start", weight="normal", fill="#222222", extra="") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size}" text-anchor="{anchor}" '
            f'font-weight="{weight}" fill="{fill}"{extra}>{escape(str(s))}</text>')


def _nice(top: float) -> tuple[float, float]:
    """A round axis maximum at or above ``top`` and the step between ticks."""
    if top <= 0:
        return 1.0, 0.25
    step = 10 ** math.floor(math.log10(top / 4))
    for m in (1, 2, 2.5, 5, 10):
        if top / (step * m) <= 5:
            step *= m
            break
    return math.ceil(top / step) * step, step


def _fmt(v: float) -> str:
    return f"{v:g}"


def _wrap(svg_body: list[str], w: float, h: float, title: str) -> bytes:
    head = [f'<svg xmlns="{SVG_NS}" width="{w:g}" height="{h:g}" viewBox="0 0 {w:g} {h:g}">',
            f'<rect x="0" y="0" width="{w:g}" height="{h:g}" fill="#ffffff"/>']
    if title:
        head.append(_txt(w / 2, 24, title, 15, "middle", "bold"))
    return ("\n".join(head + svg_body + ["</svg>"])).encode("utf-8")


def _draw_xy(spec: dict, kind: str) -> bytes:
    labels = spec.get("x")
    if not isinstance(labels, list) or not labels or not all(isinstance(x, (str, int, float)) and not isinstance(x, bool) for x in labels):
        raise FigureError("A bar or line chart needs \"x\": a list of labels, such as [\"Q1\", \"Q2\"].")
    if len(labels) > MAX_POINTS:
        raise FigureError(f"A chart can have at most {MAX_POINTS} x labels; this one has {len(labels)}.")
    series = spec.get("series")
    if not isinstance(series, list) or not series:
        raise FigureError("A bar or line chart needs \"series\": a list of {\"name\": ..., \"values\": [...]}.")
    if len(series) > MAX_SERIES:
        raise FigureError(f"A chart can have at most {MAX_SERIES} series; this one has {len(series)}.")
    rows = []
    for i, s in enumerate(series, 1):
        if not isinstance(s, dict) or not isinstance(s.get("values"), list):
            raise FigureError(f"Series {i} must be {{\"name\": ..., \"values\": [...]}}.")
        if len(s["values"]) != len(labels):
            raise FigureError(f"Series {i} has {len(s['values'])} values but the chart has {len(labels)} x labels: they must match.")
        rows.append((str(s.get("name") or f"Series {i}"), [_num(v, f"Every value in series {i}") for v in s["values"]]))
    ylabel, title = _text(spec, "y_label"), _text(spec, "title")
    lo = min(0.0, min(v for _, vs in rows for v in vs))
    top, step = _nice(max(0.0, max(v for _, vs in rows for v in vs)))
    if lo < 0:
        step_lo = -math.ceil(-lo / step) * step
        lo = step_lo
    n = len(labels)
    left, right, bottom_pad = 70, 20 + (130 if len(rows) > 1 else 0), 60
    pw = max(360, 36 * n * (len(rows) if kind == "bar" else 1))
    ph = 260
    top_pad = 44 if title else 20
    W, H = left + pw + right, top_pad + ph + bottom_pad
    y = lambda v: top_pad + ph * (1 - (v - lo) / (top - lo))   # noqa: E731
    body = []
    t = lo
    while t <= top + 1e-9:
        body.append(f'<line x1="{left}" y1="{y(t):.1f}" x2="{left + pw}" y2="{y(t):.1f}" stroke="#dddddd" stroke-width="1"/>')
        body.append(_txt(left - 6, y(t) + 4, _fmt(round(t, 10)), 10, "end"))
        t += step
    body.append(f'<line x1="{left}" y1="{y(0):.1f}" x2="{left + pw}" y2="{y(0):.1f}" stroke="#222222" stroke-width="1"/>')
    body.append(f'<line x1="{left}" y1="{top_pad}" x2="{left}" y2="{top_pad + ph}" stroke="#222222" stroke-width="1"/>')
    slot = pw / n
    skip = max(1, math.ceil(n * 7 / (pw / 1.0) * 1.0)) if n > 12 else 1
    for i, lab in enumerate(labels):
        if i % skip == 0:
            body.append(_txt(left + slot * (i + .5), top_pad + ph + 16, lab, 10, "middle"))
    if ylabel:
        body.append(_txt(0, 0, ylabel, 11, "middle", extra=f' transform="translate(16 {top_pad + ph / 2:.1f}) rotate(-90)"'))
    for k, (name, vs) in enumerate(rows):
        colour = ACCENT if k == 0 else GREYS[(k - 1) % len(GREYS)]
        if kind == "bar":
            bw = slot * 0.8 / len(rows)
            for i, v in enumerate(vs):
                x0 = left + slot * i + slot * 0.1 + bw * k
                body.append(f'<rect class="bar" x="{x0:.1f}" y="{min(y(v), y(0)):.1f}" width="{bw:.1f}" '
                            f'height="{abs(y(v) - y(0)):.1f}" fill="{colour}"/>')
        else:
            pts = [(left + slot * (i + .5), y(v)) for i, v in enumerate(vs)]
            dash = "" if k == 0 else f' stroke-dasharray="{"6 3" if k % 2 else "2 3"}"'
            body.append(f'<polyline class="line" points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in pts)}" fill="none" '
                        f'stroke="{colour}" stroke-width="2"{dash}/>')
            for a, b in pts:
                body.append(f'<circle class="point" cx="{a:.1f}" cy="{b:.1f}" r="3" fill="{colour}"/>')
        if len(rows) > 1:
            ly = top_pad + 14 + 18 * k
            body.append(f'<rect x="{left + pw + 14}" y="{ly - 9}" width="12" height="12" fill="{colour}"/>')
            body.append(_txt(left + pw + 32, ly + 1, name, 11))
    return _wrap(body, W, H, title)


def _when(v, where: str):
    """A month number (a number) or an ISO date (text) from a Gantt task."""
    if isinstance(v, bool):
        raise FigureError(f"{where} must be a month number or an ISO date such as 2027-03-15.")
    if isinstance(v, (int, float)):
        if not math.isfinite(v) or v < 1 or v != int(v):
            raise FigureError(f"{where} must be a whole month number from 1, not {v}.")
        return int(v)
    if isinstance(v, str):
        try:
            return date.fromisoformat(v.strip())
        except ValueError:
            pass
    raise FigureError(f"{where} must be a month number or an ISO date such as 2027-03-15, not {json.dumps(v)[:30]}.")


def _draw_gantt(spec: dict) -> bytes:
    tasks = spec.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise FigureError("A Gantt chart needs \"tasks\": a list of {\"name\": ..., \"start\": ..., \"end\": ...}.")
    if len(tasks) > MAX_POINTS:
        raise FigureError(f"A Gantt chart can have at most {MAX_POINTS} tasks; this one has {len(tasks)}.")
    parsed = []
    for i, t in enumerate(tasks, 1):
        if not isinstance(t, dict) or not isinstance(t.get("name"), str) or not t["name"].strip():
            raise FigureError(f"Task {i} needs a \"name\".")
        mile = bool(t.get("milestone"))
        s = _when(t.get("start", t.get("at")), f"Task {i} ({t['name'].strip()[:30]}) start")
        e = s if mile else _when(t.get("end"), f"Task {i} ({t['name'].strip()[:30]}) end")
        parsed.append((t["name"].strip(), s, e, mile, str(t.get("group") or "").strip()))
    isdate = isinstance(parsed[0][1], date)
    if any(isinstance(p[1], date) != isdate or isinstance(p[2], date) != isdate for p in parsed):
        raise FigureError("Give every start and end as month numbers or every one as ISO dates, not a mix.")
    for name, s, e, *_ in parsed:
        if e < s:
            raise FigureError(f"The task {name[:30]} ends before it starts.")
    if isdate:   # a bar runs from the start day to the end of the end day
        base = min(p[1] for p in parsed)
        pos = lambda d: (d - base).days   # noqa: E731
        lo, hi = 0, max(pos(p[2]) + (0 if p[3] else 1) for p in parsed)
        hi = max(hi, 1)
        ticks = []
        d = date(base.year, base.month, 1)
        while pos(d) <= hi:
            if d >= base:
                ticks.append((pos(d), d.strftime("%Y-%m")))
            d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        if not ticks:
            ticks = [(0, base.isoformat())]
        starts = lambda p: pos(p[1])   # noqa: E731
        ends = lambda p: pos(p[2]) + (0 if p[3] else 1)   # noqa: E731
    else:        # month n runs from n-1 to n
        last = max(p[2] for p in parsed)
        lo, hi = 0, last
        ticks = [(m - 1 + .5, str(m)) for m in range(1, last + 1)]
        starts = lambda p: p[1] - 1 if not p[3] else p[1] - .5   # noqa: E731
        ends = lambda p: p[2]   # noqa: E731
    title = _text(spec, "title")
    rows, group = [], None
    for p in parsed:
        if p[4] and p[4] != group:
            rows.append(("group", p[4]))
        group = p[4] or group
        rows.append(("task", p))
    label_w = min(260, max(80, 6.2 * max(len(p[0]) + (2 if p[4] else 0) for p in parsed) + 16))
    row_h, top_pad = 24, (44 if title else 20) + 22
    pw = max(360, min(900, 28 * len(ticks)) if not isdate else 600)
    W, H = label_w + pw + 20, top_pad + row_h * len(rows) + 20
    x = lambda v: label_w + pw * (v - lo) / max(hi - lo, 1)   # noqa: E731
    body = []
    shown = max(1, math.ceil(len(ticks) / 24))
    for i, (v, lab) in enumerate(ticks):
        gx = x(v) if isdate else x(v - .5)
        body.append(f'<line x1="{gx:.1f}" y1="{top_pad - 6}" x2="{gx:.1f}" y2="{H - 20}" stroke="#dddddd" stroke-width="1"/>')
        if i % shown == 0:
            body.append(_txt(x(v) if not isdate else gx + 3, top_pad - 10, lab, 10, "middle" if not isdate else "start"))
    for r, (kind, p) in enumerate(rows):
        yy = top_pad + r * row_h
        if kind == "group":
            body.append(_txt(8, yy + 16, p, 11, weight="bold"))
            continue
        name, s, e, mile, grp = p
        body.append(_txt(8 + (12 if grp else 0), yy + 16, name, 11))
        if mile:
            cx, cy = x(starts(p)), yy + row_h / 2
            body.append(f'<polygon class="milestone" points="{cx:.1f},{cy - 7:.1f} {cx + 7:.1f},{cy:.1f} {cx:.1f},{cy + 7:.1f} '
                        f'{cx - 7:.1f},{cy:.1f}" fill="{ACCENT}"/>')
        else:
            x0, x1 = x(starts(p)), x(ends(p))
            body.append(f'<rect class="task" x="{x0:.1f}" y="{yy + 5}" width="{max(x1 - x0, 2):.1f}" height="{row_h - 10}" '
                        f'fill="{ACCENT if not grp else "#666666"}"/>')
    return _wrap(body, W, H, title)


def _draw_chart(source: str) -> bytes:
    if len(source.encode("utf-8")) > MAX_CHART_SOURCE:
        raise FigureError(f"The chart spec is larger than {MAX_CHART_SOURCE // 1000} KB.")
    try:
        spec = json.loads(source)
    except ValueError as e:
        raise FigureError(f"The chart spec is not valid JSON: {e}.") from None
    if not isinstance(spec, dict):
        raise FigureError("The chart spec must be a JSON object with a \"type\" of bar, line or gantt.")
    kind = spec.get("type")
    if kind in ("bar", "line"):
        return _draw_xy(spec, kind)
    if kind == "gantt":
        return _draw_gantt(spec)
    raise FigureError(f"The chart's \"type\" must be bar, line or gantt, not {json.dumps(kind)[:30]}.")


# ------------------------------------------------------------------------------------------------------------------- draw
def _converter(hub_or_collabora):
    """The object whose ``convert(data, ext, fmt)`` makes the PNG: the one given (Collabora's module, or anything with a
    ``convert``), else Nova's Collabora integration."""
    if hub_or_collabora is not None and callable(getattr(hub_or_collabora, "convert", None)):
        return hub_or_collabora
    from nova.integrations import collabora
    return collabora


def draw(kind: str, source, *, hub_or_collabora=None, timeout: float | None = None) -> dict:
    """Draw a figure: ``{svg: bytes, png: bytes | None, note: str}``. ``kind`` is dot, chart or svg; ``source`` is its text
    (a chart spec may also be a dict). Raises :class:`FigureError` when the source cannot be drawn. ``png`` is None, and
    ``note`` says why, when Collabora is not set up or does not convert the SVG."""
    kind = str(kind or "").strip().lower()
    if kind not in KINDS:
        raise FigureError(f"A figure's kind must be one of {', '.join(KINDS)}, not {kind[:30] or 'empty'}.")
    if isinstance(source, (bytes, bytearray)):
        source = bytes(source).decode("utf-8", "replace")
    if kind == "chart" and isinstance(source, dict):
        source = json.dumps(source)
    if not isinstance(source, str):
        raise FigureError("A figure's source must be text.")
    if kind == "dot":
        svg = clean_svg(_draw_dot(source, timeout))
    elif kind == "chart":
        svg = clean_svg(_draw_chart(source))
    else:
        svg = clean_svg(source)
    conv = _converter(hub_or_collabora)
    png = None
    note = ""
    has = getattr(conv, "convert_url", None)
    if callable(has) and not has():
        note = "Collabora is not set up, so there is no PNG: the figure is the SVG alone."
    else:
        png = conv.convert(svg, "svg", "png")
        if not png:
            note = "Collabora did not convert the SVG to a PNG: the figure is the SVG alone."
    return {"svg": svg, "png": png, "note": note}
