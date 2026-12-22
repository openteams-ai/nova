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
import unicodedata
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
PNG_PER_UNIT = 3            # PNG pixels for each unit of the drawing: about 300 to the inch at a page's text width
MAX_PNG_SIDE = 4000         # pixels of the PNG's longer side

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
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


# ------------------------------------------------------------------------------------------------------------- text widths
# Advance widths of Helvetica/Arial in 1/1000 of the font size, for the characters 32 to 126. Charts are laid out with
# them (and problems() measures with them); a bold face is about 8 % wider.
_ADVANCE = (
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,       # space to /
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,       # 0 to ?
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,      # @ to O
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,       # P to _
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,       # ` to o
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584)            # p to ~
_BOLD_WIDER = 1.08


def _width(s: str, size: float, bold: bool = False) -> float:
    """About how wide ``s`` is in Helvetica at ``size``."""
    total = 0
    for ch in s:
        o = ord(ch)
        if 32 <= o <= 126:
            total += _ADVANCE[o - 32]
        elif unicodedata.combining(ch):
            continue
        else:
            total += 1000 if unicodedata.east_asian_width(ch) in "WF" else 600
    return total * size * (_BOLD_WIDER if bold else 1.0) / 1000


def _cut(s: str, width: float, size: float, bold: bool) -> str:
    """The longest start of ``s`` that fits ``width`` (at least one character)."""
    lo, hi = 1, len(s)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _width(s[:mid], size, bold) <= width:
            lo = mid
        else:
            hi = mid - 1
    return s[:lo]


def _lines(s: str, width: float, size: float, bold: bool = False, most: int = 3) -> tuple[list[str], bool]:
    """``s`` in at most ``most`` lines of ``width``, and whether it went in whole: a word wider than a line is broken,
    and what does not fit ends in an ellipsis."""
    out, line, whole = [], "", True
    for word in s.split():
        joined = f"{line} {word}" if line else word
        if _width(joined, size, bold) <= width:
            line = joined
            continue
        if line:
            out.append(line)
        while _width(word, size, bold) > width and len(word) > 1 and len(out) <= most:
            head = _cut(word, width, size, bold)
            out.append(head)
            word, whole = word[len(head):], False
        line = word
    if line:
        out.append(line)
    if len(out) > most:
        out, whole = out[:most], False
        last = out[-1]
        while last and _width(last + "…", size, bold) > width:
            last = last[:-1]
        out[-1] = last.rstrip() + "…"
    return out, whole


# ------------------------------------------------------------------------------------------------------------------ chart
CHART_WIDTH = 680            # units: the page's text width, so text prints at one size in every chart
_MARGIN = 12
_MAX_WORDS = 300             # characters of a name, title or label a chart draws
_MAX_MONTHS = 100_000        # the last month number a Gantt chart takes
# In an order whose greys differ too when printed in black and white (the palette of GUIDE, and a plum).
_SERIES = ("#1f5fbf", "#e0a030", "#17324d", "#c9d1da", "#2a8c82", "#6b2f5f")
_STROKES = ("#1f5fbf", "#e0a030", "#17324d", "#8a95a3", "#2a8c82", "#6b2f5f")   # thin things: the grey is darker
_WORDS_IN = ("#1f5fbf", "#8f6210", "#17324d", "#5b6675", "#1f6e66", "#6b2f5f")  # the same, dark enough for text
_DASHES = ("", "8 4", "2 4", "12 4 2 4", "5 3", "1 3")


def _num(v, where: str) -> float:
    if not isinstance(v, bool) and isinstance(v, (int, float)):
        try:
            if math.isfinite(v):
                return float(v)
        except OverflowError:
            pass
    raise FigureError(f"{where} must be a number, not {json.dumps(v)[:30]}.")


def _short(s) -> str:
    """A name or label as a chart draws it: one line, valid text, not endless."""
    s = " ".join(str(s).encode("utf-8", "replace").decode("utf-8").split())
    return s if len(s) <= _MAX_WORDS else s[:_MAX_WORDS] + "…"


def _text(spec: dict, key: str, default: str = "") -> str:
    v = spec.get(key, default)
    if not isinstance(v, str):
        raise FigureError(f"The chart's {key} must be text.")
    return _short(v)


def _txt(x, y, s, size=13, anchor="start", weight="normal", fill="#17324d") -> str:
    bold = "" if weight == "normal" else f' font-weight="{weight}"'
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}"{bold} fill="{fill}">'
            f"{escape(str(s))}</text>")


def _line(x1, y1, x2, y2, colour="#e3e8ee", width=1) -> str:
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{colour}" '
            f'stroke-width="{width}"/>')


def _fmt(v: float) -> str:
    """A number as a chart writes it: six figures at most, thousands separated, millions and billions short."""
    v = float(f"{v:.6g}")
    if v == 0:
        return "0"
    if abs(v) >= 1e15 or abs(v) < 1e-6:
        return f"{v:.3g}"
    unit = ""
    for size, name in ((1e9, "B"), (1e6, "M")):
        if abs(v) >= size:
            v, unit = v / size, name
            break
    s = f"{v:,.{3 if unit else 6}f}" if not unit or abs(v) < 1000 else f"{v:,.0f}"
    return (s.rstrip("0").rstrip(".") if "." in s else s) + unit


def _axis(lo: float, hi: float) -> tuple[float, int, int]:
    """For values from ``lo`` to ``hi`` (with zero in view): the step between grid lines, and the first and last grid
    line as whole steps."""
    lo, hi = min(lo, 0.0), max(hi, 0.0)
    if hi == lo:
        hi = 1.0
    rough = (hi - lo) / 5
    step = 10.0 ** math.floor(math.log10(rough))
    for m in (1, 2, 2.5, 5, 10):
        if rough <= step * m * (1 + 1e-9):
            step *= m
            break
    return step, math.floor(lo / step + 1e-9), math.ceil(hi / step - 1e-9)


def _wrap(body: list[str], h: float) -> bytes:
    w, h = CHART_WIDTH, math.ceil(h)
    head = [f'<svg xmlns="{SVG_NS}" width="{w}" height="{h}" viewBox="0 0 {w} {h}" font-family="{FONT}">',
            f'<rect x="0" y="0" width="{w}" height="{h}" fill="#ffffff"/>']
    return "\n".join(head + body + ["</svg>"]).encode("utf-8")


def _title(body: list[str], title: str) -> float:
    """Write the chart's title, when it has one, and say where the room under it starts."""
    if not title:
        return _MARGIN
    width = CHART_WIDTH - 2 * _MARGIN
    lines, whole = _lines(title, width, 16, True)
    while whole and len(lines) > 1:      # even lines, not a full one with a word left over
        narrower, fits = _lines(title, width - 16, 16, True)
        if not fits or len(narrower) != len(lines):
            break
        lines, width = narrower, width - 16
    for i, line in enumerate(lines):
        body.append(_txt(CHART_WIDTH / 2, 26 + 20 * i, line, 16, "middle", "bold"))
    return 26 + 20 * (len(lines) - 1) + 14


def _marker(k: int, x: float, y: float, r: float) -> str:
    """The point of series ``k``: a shape of its own, so lines can be told apart without colour."""
    colour = _STROKES[k]
    shape = k % 4
    if shape == 0:
        return f'<circle class="point" cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{colour}"/>'
    if shape == 1:
        return (f'<rect class="point" x="{x - r * .9:.1f}" y="{y - r * .9:.1f}" width="{r * 1.8:.1f}" '
                f'height="{r * 1.8:.1f}" fill="{colour}"/>')
    up = 1.35 * r
    corners = ((x, y - up), (x + up, y + r), (x - up, y + r)) if shape == 2 else ((x, y - up), (x + up, y), (x, y + up), (x - up, y))
    return f'<polygon class="point" points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in corners)}" fill="{colour}"/>'


def _legend(body: list[str], names: list[str], kind: str, top: float) -> float:
    """The series' names in a row above the plot (more rows when they need it); says where the room under it starts."""
    key = 14 if kind == "bar" else 26      # a swatch, or a piece of the line with its point
    x, y, deepest = _MARGIN, top, 1
    for k, name in enumerate(names):
        room = CHART_WIDTH - 2 * _MARGIN - key - 7
        lines, _ = _lines(name, room, 13)
        wide = key + 7 + max(_width(line, 13) for line in lines)
        if x > _MARGIN and x + wide > CHART_WIDTH - _MARGIN:
            x, y, deepest = _MARGIN, y + 17 * deepest + 5, 1
        if kind == "bar":
            body.append(f'<rect class="key" x="{x:.1f}" y="{y + 1:.1f}" width="12" height="12" rx="3" fill="{_SERIES[k]}"/>')
        else:
            dash = f' stroke-dasharray="{_DASHES[k]}"' if _DASHES[k] else ""
            body.append(f'<line x1="{x:.1f}" y1="{y + 7:.1f}" x2="{x + key:.1f}" y2="{y + 7:.1f}" stroke="{_STROKES[k]}" '
                        f'stroke-width="2.5"{dash}/>')
            body.append(_marker(k, x + key / 2, y + 7, 4))
        for i, line in enumerate(lines):
            body.append(_txt(x + key + 7, y + 12 + 17 * i, line, 13))
        x, deepest = x + wide + 22, max(deepest, len(lines))
    return y + 17 * deepest + 10


def _bar_path(x: float, w: float, base: float, end: float) -> str:
    """A bar from the zero line ``base`` to ``end``, its far corners slightly rounded."""
    r = min(4.0, w / 2, abs(end - base))
    back = r if end < base else -r     # towards the zero line
    return (f"M{x:.2f} {base:.2f}V{end + back:.2f}Q{x:.2f} {end:.2f} {x + r:.2f} {end:.2f}H{x + w - r:.2f}"
            f"Q{x + w:.2f} {end:.2f} {x + w:.2f} {end + back:.2f}V{base:.2f}Z")


def _x_at(labels: list[str], left: float, slot: float, step: int, most: int) -> tuple[list, bool]:
    """Every ``step``-th x label in at most ``most`` lines, ``[(centre, lines)]``, and whether each went in whole."""
    out, whole = [], True
    for i in range(0, len(labels), step):
        cx = left + slot * (i + .5)
        room = max(8.0, min(step * slot - 8, 2 * min(cx - 2, CHART_WIDTH - 2 - cx)))
        lines, ok = _lines(labels[i], room, 13, most=most)
        out.append((cx, lines))
        whole = whole and ok
    return out, whole


def _x_labels(labels: list[str], left: float, slot: float) -> tuple[int, list[tuple[float, list[str]]]]:
    """Which x labels are written and as what. Every one when they fit, wrapped; with few of them (wide slots) every one
    even if it has to be shortened; otherwise every second, third and so on. Gives the step and ``[(centre, lines)]``."""
    out, whole = _x_at(labels, left, slot, 1, 4)
    if whole or slot >= 80:
        return 1, out
    for step in range(2, len(labels) + 1):
        out, whole = _x_at(labels, left, slot, step, 3)
        # a label that does not fit even with this much room is shortened, not thinned further
        if whole or step * slot >= 170:
            return step, out
    return len(labels), out


def _end_labels(wanted: list[float], top: float, bottom: float, gap: float = 16.0) -> list[float]:
    """Where to write the labels that want to stand at the heights ``wanted`` (in rising order): each as near its own as
    the others allow, ``gap`` apart, and between ``top`` and ``bottom``. Labels that would meet move as one block,
    centred on where they wanted to be."""
    blocks: list[list[float]] = []      # [sum of the heights each would put the block's first label at, how many]
    for i, y in enumerate(wanted):
        blocks.append([y, 1])
        while len(blocks) > 1:
            (s0, n0), (s1, n1) = blocks[-2], blocks[-1]
            if s0 / n0 + gap * n0 <= s1 / n1:
                break
            blocks[-2:] = [[s0 + s1 - gap * n0 * n1, n0 + n1]]
    out: list[float] = []
    for total, n in blocks:
        first = min(max(total / n, top), bottom - gap * (n - 1))
        out += [first + gap * j for j in range(int(n))]
    return out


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
        rows.append((_short(s.get("name") or f"Series {i}"), [_num(v, f"Every value in series {i}") for v in s["values"]]))
    ylabel, title = _text(spec, "y_label"), _text(spec, "title")

    # Very large and very small values are drawn divided by a power of ten, which each number then says.
    largest = max(abs(v) for _, vs in rows for v in vs)
    power = math.floor(math.log10(largest)) if largest > 1e-300 else 0
    power = power if power > 14 or power < -6 else 0
    scale, suffix = 10.0 ** power, f"e{power}" if power else ""
    rows = [(name, [v / scale if largest > 1e-300 else 0.0 for v in vs]) for name, vs in rows]
    said = lambda v: _fmt(v) + suffix if v else "0"   # noqa: E731
    lowest, highest = min(v for _, vs in rows for v in vs), max(v for _, vs in rows for v in vs)
    step, first, last = _axis(lowest, highest)
    lo, hi = first * step, last * step
    ticks = [(i * step, said(i * step)) for i in range(first, last + 1)]

    n, count = len(labels), len(rows)
    body: list[str] = []
    y_at = _title(body, title)
    if count > 1:
        y_at = _legend(body, [name for name, _ in rows], kind, y_at + 2)
    if ylabel:
        lines, _ = _lines(ylabel, CHART_WIDTH - 2 * _MARGIN, 13)
        for i, line in enumerate(lines):
            body.append(_txt(_MARGIN, y_at + 13 + 17 * i, line, 13, fill="#5b6675"))
        y_at += 17 * len(lines) + 4

    left = _MARGIN + max(_width(t, 12.5) for _, t in ticks) + 8
    end_room = 0.0
    if kind == "line":
        widest = max(_width(said(vs[-1]), 13, True) for _, vs in rows)
        pw = CHART_WIDTH - _MARGIN - left
        over = widest + 9 - pw / n / 2       # how far the last value reaches past the last slot
        if over > 0:
            end_room = over * n / (n - .5)
    pw = CHART_WIDTH - _MARGIN - left - end_room
    slot = pw / n

    gap = 0.0
    bar = 0.0
    valued = False
    if kind == "bar":
        gap = 3.0 if slot * .76 / count > 14 else 0.0
        bar = min(64.0, (slot * .76 - gap * (count - 1)) / count)
        bar = max(bar, .8)
        widest = max(_width(said(v), 12.5) for _, vs in rows for v in vs)
        valued = widest <= (bar + gap - 3 if count > 1 else slot - 6)

    top = y_at + (22 if valued else 10)
    ph = 250
    bottom = top + ph
    y = lambda v: top + ph * (hi - v) / (hi - lo)   # noqa: E731
    base = y(0)
    for v, t in ticks:
        body.append(_line(left, y(v), CHART_WIDTH - _MARGIN, y(v)))
        body.append(_txt(left - 8, y(v) + 4.5, t, 12.5, "end", fill="#5b6675"))

    if kind == "bar":
        group = bar * count + gap * (count - 1)
        notes = []
        for k, (_, vs) in enumerate(rows):
            for i, v in enumerate(vs):
                x0 = left + slot * i + (slot - group) / 2 + k * (bar + gap)
                body.append(f'<path class="bar" d="{_bar_path(x0, bar, base, y(v))}" fill="{_SERIES[k]}"/>')
                if valued:
                    notes.append(_txt(x0 + bar / 2, y(v) + (15 if v < 0 else -6), said(v), 12.5, "middle"))
        body.append(_line(left, base, CHART_WIDTH - _MARGIN, base, "#8a95a3"))
        body += notes
    else:
        if lo < 0 < hi:
            body.append(_line(left, base, CHART_WIDTH - _MARGIN - end_room, base, "#8a95a3"))
        radius = 3.6 if n <= 24 else 2.2
        ends = []
        for k, (_, vs) in enumerate(rows):
            pts = [(left + slot * (i + .5), y(v)) for i, v in enumerate(vs)]
            dash = f' stroke-dasharray="{_DASHES[k]}"' if _DASHES[k] else ""
            body.append(f'<polyline class="line" points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in pts)}" fill="none" '
                        f'stroke="{_STROKES[k]}" stroke-width="2.5" stroke-linejoin="round"{dash}/>')
            body += [_marker(k, a, b, radius) for a, b in pts]
            ends.append(pts[-1][1])
        # lines that end at the same value share one label, in ink
        together: dict = {}
        for k, (_, vs) in enumerate(rows):
            together.setdefault(said(vs[-1]), []).append((ends[k], k))
        labels_at = sorted((sum(y for y, _ in at) / len(at), _WORDS_IN[at[0][1]] if len(at) == 1 else "#17324d", text)
                           for text, at in together.items())
        x_end = left + slot * (n - .5) + 9
        for where, (_, fill, text) in zip(_end_labels([y for y, _, _ in labels_at], top - 4, bottom), labels_at):
            body.append(_txt(x_end, where + 4.5, text, 13, weight="bold", fill=fill))

    under = max(bottom, y(lowest) + 19) if valued and lowest < 0 else bottom    # room for the value under the lowest bar
    skipped, written = _x_labels([_short(x) for x in labels], left, slot)
    deepest = 1
    for cx, lines in written:
        if skipped > 1:
            body.append(_line(cx, under, cx, under + 4, "#8a95a3"))
        for i, line in enumerate(lines):
            body.append(_txt(cx, under + 19 + 16 * i, line, 13, "middle"))
        deepest = max(deepest, len(lines))
    return _wrap(body, under + 19 + 16 * (deepest - 1) + _MARGIN)


def _when(v, where: str):
    """A month number (a number) or an ISO date (text) from a Gantt task."""
    if isinstance(v, bool):
        raise FigureError(f"{where} must be a month number or an ISO date such as 2027-03-15.")
    if isinstance(v, (int, float)):
        if (isinstance(v, float) and not math.isfinite(v)) or v < 1 or v != int(v):
            raise FigureError(f"{where} must be a whole month number from 1, not {str(v)[:30]}.")
        if v > _MAX_MONTHS:
            raise FigureError(f"{where} must be a month number up to {_MAX_MONTHS}: give ISO dates for a plan that long.")
        return int(v)
    if isinstance(v, str):
        try:
            return date.fromisoformat(v.strip())
        except ValueError:
            pass
    raise FigureError(f"{where} must be a month number or an ISO date such as 2027-03-15, not {json.dumps(v)[:30]}.")


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _date_axis(base: date, days: int, plot: float) -> tuple[list, list, list]:
    """For a date plan of ``days`` days from ``base`` on ``plot`` units: ``(grid, under, over)``, the days a grid line
    stands at, and the words of the header's two rows as ``[(day, text)]``."""
    per_day = plot / days
    if days <= 100:     # days or weeks
        step = 1 if days * 34 <= plot else max(7, math.ceil(46 / per_day / 7) * 7)
        grid = list(range(0, days + 1, step))
        found = [(n, base + timedelta(days=n)) for n in grid if n < days]
        under = [(n, str(d.day) if step == 1 else f"{d.day} {_MONTHS[d.month - 1]}") for n, d in found]
        over = []
        for i, (n, d) in enumerate(found):
            if not i or d.month != found[i - 1][1].month:
                over.append((n, f"{_MONTHS[d.month - 1]} {d.year}" if step == 1 else str(d.year)))
        if step > 1:
            over = [p for i, p in enumerate(over) if not i or p[1] != over[i - 1][1]]
        return grid, under, over
    months = next((m for m in (1, 2, 3, 6) if per_day * 30.4 * m >= 34), None)
    if months is None:
        years = next(y for y in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000) if per_day * 365.25 * y >= 42)
        months = 12 * years
    start = base.year * 12 + base.month - 1
    index = start - start % months
    found = [(0, base)]
    while True:
        index += months
        if index > 9999 * 12 + 11:
            break
        d = date(index // 12, index % 12 + 1, 1)
        if (d - base).days > days:
            break
        found.append(((d - base).days, d))
    grid = [n for n, _ in found]
    found = [(n, d) for n, d in found if n < days]
    if months >= 12:
        return grid, [(n, str(d.year)) for n, d in found], []
    over = [(n, str(d.year)) for i, (n, d) in enumerate(found) if not i or d.year != found[i - 1][1].year]
    return grid, [(n, _MONTHS[d.month - 1]) for n, d in found], over


def _header_words(body: list[str], words: list, x, right: float, y: float, fill: str) -> None:
    """A row of the Gantt header: each word starts just after its day; one that would meet the word before it or leave
    the picture is left out."""
    free = 0.0
    for i, (at, word) in enumerate(words):
        gx, wide = x(at) + 4, _width(word, 12.5)
        after = x(words[i + 1][0]) if i + 1 < len(words) else right
        # the first is what is left of a month or year begun before the plan: left out when the next is in its way
        if gx < free or gx + wide > right + _MARGIN - 2 or (not i and gx + wide + 4 > after):
            continue
        body.append(_txt(gx, y, word, 12.5, fill=fill))
        free = gx + wide + 8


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
        parsed.append((_short(t["name"]), s, e, mile, _short(t.get("group") or "")))
    isdate = isinstance(parsed[0][1], date)
    if any(isinstance(p[1], date) != isdate or isinstance(p[2], date) != isdate for p in parsed):
        raise FigureError("Give every start and end as month numbers or every one as ISO dates, not a mix.")
    for name, s, e, *_ in parsed:
        if e < s:
            raise FigureError(f"The task {name[:30]} ends before it starts.")
    title = _text(spec, "title")

    groups = list(dict.fromkeys(p[4] for p in parsed if p[4]))
    colour = {g: _STROKES[i % len(_STROKES)] for i, g in enumerate(groups)}
    colour[""] = "#8a95a3" if groups else _STROKES[0]
    rows, group = [], None
    for p in parsed:
        if p[4] and p[4] != group:
            rows.append(("group", p[4]))
        group = p[4] or group
        rows.append(("task", p))

    indent = 12 if groups else 0
    widest = max(max(_width(p[0], 13) + (indent if p[4] else 0) for p in parsed),
                 max((_width(g, 13, True) for g in groups), default=0))
    left = min(250.0, max(110.0, widest + _MARGIN + 16))
    right = CHART_WIDTH - _MARGIN - 4
    plot = right - left

    if isdate:   # a bar runs from the start day to the end of the end day
        base = min(p[1] for p in parsed)
        pos = lambda d: (d - base).days   # noqa: E731
        starts = lambda p: pos(p[1])   # noqa: E731
        ends = lambda p: pos(p[2]) + (0 if p[3] else 1)   # noqa: E731
        span = max(1, max(ends(p) for p in parsed))
        grid, under, over = _date_axis(base, span, plot)
    else:        # month n runs from n-1 to n
        starts = lambda p: p[1] - 1 if not p[3] else p[1] - .5   # noqa: E731
        ends = lambda p: p[2]   # noqa: E731
        span = max(p[2] for p in parsed)
    x = lambda v: left + plot * v / span   # noqa: E731

    body: list[str] = []
    y_at = _title(body, title) + 2
    head = 36 if isdate and over else 20
    top = y_at + head + 4
    placed, yy = [], top + 2
    for kind, p in rows:
        if kind == "group":
            lines, _ = _lines(p, left - _MARGIN - 8, 13, True)
            height = 16 * len(lines) + 14
        else:
            lines, _ = _lines(p[0], left - _MARGIN - 8 - (indent if p[4] else 0), 13)
            height = 16 * len(lines) + 11
        placed.append((kind, p, lines, yy, height))
        yy += height
    foot = yy + 2
    height_all = foot + _MARGIN

    if isdate:
        for at in grid:
            body.append(_line(x(at), top, x(at), foot))
        if over:
            _header_words(body, over, x, right, y_at + 13, "#17324d")
        _header_words(body, under, x, right, top - 9, "#5b6675")
    else:
        cell = plot / span
        wide = _width(str(span), 12.5) + 8
        every = next(k for k in (1, 2, 3, 6, 12, 24, 60, 120, 600, 1200, 6000, 12000, 60000) if k * cell >= wide)
        fine = 1 if cell >= 9 else every
        for m in range(0, span + 1, fine):
            body.append(_line(x(m), top, x(m), foot))
        body.append(_txt(_MARGIN, top - 9, "Month", 12.5, fill="#5b6675"))
        for m in range(1, span + 1, every):
            half = _width(str(m), 12.5) / 2
            body.append(_txt(min(x(m - .5), CHART_WIDTH - 2 - half), top - 9, m, 12.5, "middle", fill="#5b6675"))
    body.append(_line(_MARGIN, top, right, top, "#c9d1da"))
    body.append(_line(left, top, left, foot, "#c9d1da"))

    for i, (kind, p, lines, yy, height) in enumerate(placed):
        mid = yy + height / 2
        if kind == "task" and not p[4] and i and placed[i - 1][0] == "task" and placed[i - 1][1][4]:
            body.append(_line(_MARGIN, yy, right, yy, "#c9d1da"))     # it belongs to no group above it
        if kind == "group":
            if i:
                body.append(_line(_MARGIN, yy + 3, right, yy + 3, "#c9d1da"))
            for j, line in enumerate(lines):
                body.append(_txt(_MARGIN, yy + 21 + 16 * j, line, 13, weight="bold"))
            continue
        _, s, e, mile, grp = p
        for j, line in enumerate(lines):
            body.append(_txt(_MARGIN + (indent if grp else 0), mid - 8 * (len(lines) - 1) + 16 * j + 4.5, line, 13))
        if mile:
            cx = x(starts(p))
            body.append(f'<polygon class="milestone" points="{cx:.1f},{mid - 8:.1f} {cx + 8:.1f},{mid:.1f} '
                        f'{cx:.1f},{mid + 8:.1f} {cx - 8:.1f},{mid:.1f}" fill="{colour[grp]}"/>')
            when = f"{s.day} {_MONTHS[s.month - 1]} {s.year}" if isdate else f"Month {s}"
            wide = _width(when, 12.5)
            after = cx + 13 + wide <= right
            start = cx + 13 if after else cx - 13 - wide
            body.append(f'<rect x="{start - 3:.1f}" y="{mid - 9:.1f}" width="{wide + 6:.1f}" height="18" fill="#ffffff"/>')
            body.append(_txt(start, mid + 4.5, when, 12.5, fill="#5b6675"))
        else:
            x0 = x(starts(p))
            wide = max(x(ends(p)) - x0, 3.0)
            body.append(f'<rect class="task" x="{x0:.1f}" y="{mid - 7:.1f}" width="{wide:.1f}" height="14" '
                        f'rx="{min(4.0, wide / 2):.1f}" fill="{colour[grp]}"/>')
    return _wrap(body, height_all)


def _draw_chart(source: str) -> bytes:
    if len(source.encode("utf-8", "replace")) > MAX_CHART_SOURCE:
        raise FigureError(f"The chart spec is larger than {MAX_CHART_SOURCE // 1000} KB.")
    try:
        spec = json.loads(source)
    except (ValueError, RecursionError) as e:
        raise FigureError(f"The chart spec is not valid JSON: {e}.") from None
    if not isinstance(spec, dict):
        raise FigureError("The chart spec must be a JSON object with a \"type\" of bar, line or gantt.")
    kind = spec.get("type")
    if kind in ("bar", "line"):
        return _draw_xy(spec, kind)
    if kind == "gantt":
        return _draw_gantt(spec)
    raise FigureError(f"The chart's \"type\" must be bar, line or gantt, not {json.dumps(kind)[:30]}.")


# ------------------------------------------------------------------------------------------------------- the drawing's size
_UNITS = {"": 1.0, "px": 1.0, "pt": 4 / 3, "pc": 16.0, "in": 96.0, "cm": 96 / 2.54, "mm": 96 / 25.4}
_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
_LENGTH = re.compile(rf"\s*({_NUMBER})\s*(px|pt|pc|in|cm|mm)?\s*")
_HUGE = 1e7      # no drawing is measured in more units than this


def _number(s) -> float | None:
    """``s`` as a number a drawing can hold, or None."""
    try:
        v = float(str(s).strip())
    except ValueError:
        return None
    return v if abs(v) < _HUGE else None      # not nan, not infinite


def _length(s) -> float | None:
    """A width or height in pixels; None for a share (``100%``) or anything else not known."""
    m = _LENGTH.fullmatch(s or "")
    v = _number(m.group(1)) if m else None
    return v * _UNITS[m.group(2) or ""] if v is not None and v > 0 else None


def _view_box(root) -> tuple[float, float, float, float] | None:
    got = [_number(v) for v in (root.get("viewBox") or "").replace(",", " ").split()]
    if len(got) != 4 or None in got or got[2] <= 0 or got[3] <= 0:
        return None
    return tuple(got)


def _print_copy(svg: bytes) -> bytes:
    """A copy of the cleaned ``svg`` for the converter, sized so that its PNG has :data:`PNG_PER_UNIT` pixels for each unit
    of the drawing (of its viewBox, when it has one), at most :data:`MAX_PNG_SIDE` on a side. ``svg`` itself when its size
    cannot be known."""
    root = ET.fromstring(svg)
    box, w, h = _view_box(root), _length(root.get("width")), _length(root.get("height"))
    if box and w and h:
        k = PNG_PER_UNIT * max(box[2] / w, box[3] / h)
        wide, high = w * k, h * k
    elif box:
        wide, high = box[2] * PNG_PER_UNIT, box[3] * PNG_PER_UNIT
    elif w and h:
        root.set("viewBox", f"0 0 {w:g} {h:g}")
        wide, high = w * PNG_PER_UNIT, h * PNG_PER_UNIT
    else:
        return svg
    cap = min(1.0, MAX_PNG_SIDE / max(wide, high))
    root.set("width", str(max(1, round(wide * cap))))
    root.set("height", str(max(1, round(high * cap))))
    if root.get("style"):     # a size said in the style would win over the attributes
        root.set("style", ";".join(d for d in root.get("style").split(";")
                                   if d.split(":")[0].strip().lower() not in ("width", "height")))
    return ET.tostring(root, encoding="utf-8")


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
    (a chart spec may also be a dict). Raises :class:`FigureError` when the source cannot be drawn. The SVG has the
    drawing's own size; the PNG is made for print (:data:`PNG_PER_UNIT`). ``png`` is None, and ``note`` says why, when
    Collabora is not set up or does not convert the SVG."""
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
        png = conv.convert(_print_copy(svg), "svg", "png")
        if not png:
            note = "Collabora did not convert the SVG to a PNG: the figure is the SVG alone."
    return {"svg": svg, "png": png, "note": note}
