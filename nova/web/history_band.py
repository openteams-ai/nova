"""The stage band above a record's History table: one segment for each stage the record was in, as wide as the time it spent
there, with a tick on it for each change, shaped by its kind.

Like ``timeline.py`` it is geometry first: ``layout`` takes stages and changes in (with times as datetimes) and gives numbers out,
the same every time, and ``draw`` writes them as SVG. It needs no script. Nothing is told by colour or position alone: every
segment and tick has its words in a ``<title>`` (and the segment its label, when it fits), the SVG is labelled, the stages are
also written out in a ``<details>``, and on a narrow screen the band gives way to the same stages as a strip of lozenges.

* **Widths.** A segment is as wide as the time the stage lasted (the last, as far as ``now``), but never narrower than
  ``MIN_SEG``: those that would be are held at it and the rest share what is left, in proportion. When no time passed at all,
  they share the width equally.
* **Ticks.** A tick stands where its change happened, in the segment of the stage then. Changes of one kind that fall on the
  same place are one tick, its words counting them. Where changes of two kinds fall so close that their shapes would lie on
  each other (a move, its signature and what it wrote), the later one goes down a row, so each shape is seen whole.
"""

from __future__ import annotations

import html
from datetime import datetime

W = 900          # the drawing's width (it is scaled to its box)
EDGE = 8         # room at either side
BAND_Y = 18      # the band's top (the dates above it)
BAND_H = 30      # the band's height
TICK_Y = BAND_Y + BAND_H + 12   # the middle of the row of ticks under it
MARK = 5         # a tick's half-size
ROW_H = 14       # from one row of ticks to the next
LEGEND_DY = 22   # from the last row of ticks to the legend
MIN_SEG = 28.0   # the least a segment's width
GLYPH = 6.4      # what one letter takes, for deciding whether a label fits in its segment
SHAPES = {"created": "diamond", "field": "circle", "move": "triangle", "signature": "square", "file": "cross", "comment": "ring", "package": "frame"}

e = html.escape


def _widths(spans: list[float], room: float) -> list[float]:
    """Each stage's width: in proportion to its seconds, held to ``MIN_SEG`` where that would be less (the rest sharing what
    is left, in proportion)."""
    n = len(spans)
    if not n:
        return []
    if room <= n * MIN_SEG:
        return [room / n] * n
    held: set[int] = set()
    while True:
        free = [i for i in range(n) if i not in held]
        left = room - len(held) * MIN_SEG
        total = sum(spans[i] for i in free)
        if not total:
            out = [MIN_SEG if i in held else left / len(free) for i in range(n)]
            return out
        out = [MIN_SEG if i in held else spans[i] / total * left for i in range(n)]
        small = [i for i in free if out[i] < MIN_SEG]
        if not small:
            return out
        held.update(small)


def layout(stages: list[dict], ticks: list[dict], width: int = W) -> dict:
    """Where each segment and tick goes. ``stages``: ``{"label", "tone", "start", "end", "now"}`` (datetimes, aware or not alike),
    oldest first. ``ticks``: ``{"at", "kind", "words"}``. Returns ``segments`` (each stage with ``x``, ``w`` and ``seconds``),
    ``ticks`` (``{"x", "row", "kind", "shape", "words", "count"}``, left to right), how many ``rows`` they take, and the drawing's
    ``width`` and ``height``."""
    spans = [max((s["end"] - s["start"]).total_seconds(), 0.0) for s in stages]
    widths = _widths(spans, width - 2 * EDGE)
    segs, x = [], float(EDGE)
    for s, w, secs in zip(stages, widths, spans):
        segs.append({**s, "x": x, "w": w, "seconds": secs})
        x += w
    placed: dict[tuple, dict] = {}
    for t in sorted(ticks, key=lambda t: (t["at"], t["kind"], t["words"])):
        seg = next((g for g in reversed(segs) if g["start"] <= t["at"]), segs[0] if segs else None)
        if seg is None:
            continue
        inside = min(max((t["at"] - seg["start"]).total_seconds(), 0.0), seg["seconds"])
        tx = seg["x"] + (inside / seg["seconds"] * seg["w"] if seg["seconds"] else seg["w"] / 2)
        key = (t["kind"], round(tx))
        if key in placed:
            placed[key]["count"] += 1
            placed[key]["words"] = f"{placed[key]['count']} changes: {placed[key]['first']}, and more"
        else:
            placed[key] = {"x": tx, "kind": t["kind"], "shape": SHAPES.get(t["kind"], "circle"), "words": t["words"],
                           "first": t["words"], "count": 1}
    order = list(SHAPES)
    out = sorted(placed.values(), key=lambda t: (round(t["x"]), order.index(t["kind"]) if t["kind"] in order else len(order), t["kind"]))
    rows: list[list[dict]] = []   # each row's ticks so far: only those near enough to touch the next one matter
    for t in out:
        near = [[p for p in r if t["x"] - p["x"] < 2 * MARK + 3] for r in rows]
        t["row"] = next((n for n, r in enumerate(near) if all(p["kind"] == t["kind"] for p in r)), len(rows))
        rows = near + ([[]] if t["row"] == len(rows) else [])
        rows[t["row"]].append(t)
    return {"segments": segs, "ticks": out, "rows": len(rows), "width": width,
            "height": TICK_Y + max(len(rows) - 1, 0) * ROW_H + LEGEND_DY + 14}


def _mark(shape: str, x: float, y: float) -> str:
    r = MARK
    if shape == "diamond":
        return f'<polygon points="{x:.1f},{y - r - 1:.1f} {x + r + 1:.1f},{y:.1f} {x:.1f},{y + r + 1:.1f} {x - r - 1:.1f},{y:.1f}"/>'
    if shape == "triangle":
        return f'<polygon points="{x:.1f},{y - r:.1f} {x + r + 1:.1f},{y + r:.1f} {x - r - 1:.1f},{y + r:.1f}"/>'
    if shape == "square":
        return f'<rect x="{x - r:.1f}" y="{y - r:.1f}" width="{2 * r}" height="{2 * r}"/>'
    if shape == "cross":
        return (f'<path d="M{x - r:.1f} {y:.1f}H{x + r:.1f}M{x:.1f} {y - r:.1f}V{y + r:.1f}" class="hist-line"/>')
    if shape == "frame":
        return f'<rect x="{x - r:.1f}" y="{y - r:.1f}" width="{2 * r}" height="{2 * r}" class="hist-ring"/>'
    if shape == "ring":
        return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" class="hist-ring"/>'
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}"/>'


def draw(lay: dict, *, say, kinds: list[tuple[str, str, str]], title: str) -> str:
    """The band as SVG. ``say(datetime)`` is a time as the page shows it; ``kinds``: ``(kind, icon, word)`` for the legend."""
    out = []
    for g in lay["segments"]:
        end = "now" if g.get("now") else say(g["end"])
        words = f"{g['label']}: {say(g['start'])} to {end}"
        out.append(f'<g class="hist-seg {e(g["tone"])}{" now" if g.get("now") else ""}"><rect x="{g["x"]:.1f}" y="{BAND_Y}" '
                   f'width="{g["w"]:.1f}" height="{BAND_H}"/>')
        if g["w"] >= len(g["label"]) * GLYPH + 12:
            out.append(f'<text x="{g["x"] + g["w"] / 2:.1f}" y="{BAND_Y + BAND_H / 2 + 4:.1f}" text-anchor="middle">{e(g["label"])}</text>')
        out.append(f'<title>{e(words)}</title></g>')
    if lay["segments"]:
        first, last = lay["segments"][0], lay["segments"][-1]
        out.append(f'<text class="hist-date" x="{EDGE}" y="{BAND_Y - 6}" text-anchor="start">{e(say(first["start"]))}</text>'
                   f'<text class="hist-date" x="{lay["width"] - EDGE}" y="{BAND_Y - 6}" text-anchor="end">'
                   f'{"Now" if last.get("now") else e(say(last["end"]))}</text>')
    for t in lay["ticks"]:
        out.append(f'<g class="hist-tick {t["kind"]}">{_mark(t["shape"], t["x"], TICK_Y + t["row"] * ROW_H)}'
                   f'<title>{e(t["words"])}</title></g>')
    present = {t["kind"] for t in lay["ticks"]}
    legend = lay["height"] - 14
    x = float(EDGE)
    for kind, icon, word in kinds:
        if kind not in present:
            continue
        out.append(f'<g class="hist-tick hist-key {kind}">{_mark(SHAPES.get(kind, "circle"), x + MARK + 1, legend)}'
                   f'<text x="{x + 2 * MARK + 8:.1f}" y="{legend + 4}">{e(word)}</text></g>')
        x += 2 * MARK + 8 + len(word) * GLYPH + 18
    return (f'<svg class="hist-svg" viewBox="0 0 {lay["width"]} {lay["height"]}" role="img" aria-label="{e(title)}" '
            f'preserveAspectRatio="xMinYMin meet"><title>{e(title)}</title>{"".join(out)}</svg>')
