"""The series' two looks, side by side, in one place: "dark" (the series' night ground, the default) and "light".

A video's directions file picks one (`theme = "light"`; theme_of() reads it). Everything the pipeline draws takes its
colours from here: the story cards and the map (storycards.py), the closing (closing.py), the recorder's own cards
(recorder.py) and the overlay on the hub's pages (overlay.js: callouts, lower thirds, the stage strip, insets). The
code reads a palette by key; it never asks which theme it is.

    python3 marketing/videos/pipeline/themes.py     both palettes' contrast on their ground (also run with storycards.py)

The actors keep their colours in both (an agent violet, a person teal, the hub blue, a rule amber). On the dark ground
`fill` (a mark) and `tint` (type) are the callouts' colours one step lighter; on the light ground `fill` is the
callout's own colour and `tint` is one step darker, for type and thin strokes. The dataviz rules: type 4.5:1, a mark
3:1, the glyph on a mark 3:1. Anything that fails is adjusted here, never in the drawing's code.
"""
from __future__ import annotations

THEMES = ("dark", "light")
DEFAULT = "dark"

# --------------------------------------------------------------------------------------------------------- cards
# The story cards, the recorder's cards and the closing's words. `ground` is what everything is drawn on.
#   ink     the main text           soft   a list's text         muted   a sub-head, a "does" line
#   quiet   the brand, small print  line   a path's line, a bridge's border   tick   a dial's unlit ticks
#   divide  a rule under a list     chip   a chip's border       chip_bg  its wash       cta   the call to action
CARDS = {
    "dark": {
        "ground": "#0f1b2d", "ink": "#f8fafc", "soft": "#e2e8f0", "muted": "#cbd5e1", "quiet": "#94a3b8",
        "line": "#64748b", "tick": "#475569", "divide": "#334155", "chip": "#475569",
        "chip_bg": "rgba(148,163,184,.10)", "cta": "#99f6e4",
        "dim": .55,   # how far a line that has been read fades back (its opacity)
        "wash": (.15, .22, .18),   # a "between" box, the hub's recap column, a chip's: the actor's fill at this alpha
        "actors": {
            "agent": {"fill": "#7c3aed", "tint": "#a78bfa"},
            "person": {"fill": "#0d9488", "tint": "#14b8a6"},
            "hub": {"fill": "#3b82f6", "tint": "#7dd3fc"},
            "rule": {"fill": "#b45309", "tint": "#fbbf24"},
            "other": {"fill": "#64748b", "tint": "#cbd5e1"},
        },
    },
    "light": {
        "ground": "#f5f7fb", "ink": "#0f1b2d", "soft": "#1e293b", "muted": "#334155", "quiet": "#475569",
        "line": "#64748b", "tick": "#94a3b8", "divide": "#cbd5e1", "chip": "#94a3b8",
        "chip_bg": "rgba(71,85,105,.08)", "cta": "#0f766e",
        "dim": .72,
        "wash": (.12, .16, .14),
        "actors": {
            "agent": {"fill": "#7c3aed", "tint": "#6d28d9"},
            "person": {"fill": "#0f766e", "tint": "#115e59"},
            "hub": {"fill": "#2563eb", "tint": "#1d4ed8"},
            "rule": {"fill": "#b45309", "tint": "#92400e"},
            "other": {"fill": "#64748b", "tint": "#475569"},
        },
    },
}

# ------------------------------------------------------------------------------------------------------- closing
# The closing's sky. Dark: a night with the light drawn in white-blue and added up (screen). Light: a pale dawn with
# the same light drawn as a deeper blue glow that darkens what it lies on (multiply), so the flash and the shell of
# light stay readable. A gradient's stops are written out; the star's own motion is closing.py's.
CLOSING = {
    "dark": {
        "sky": "#0f1b2d", "blend": "screen",
        "star": "radial-gradient(closest-side,#f1f5f9,#e0f2fe 45%,rgba(224,242,254,0))",
        "gather": "radial-gradient(closest-side,rgba(191,219,254,.55),rgba(147,197,253,.16) 48%,rgba(147,197,253,0))",
        "point": "radial-gradient(closest-side,#fff,rgba(224,242,254,.9) 30%,rgba(186,230,253,0))",
        "flash": "radial-gradient(closest-side,#fff,#fff 7%,rgba(224,242,254,.88) 15%,rgba(186,230,253,.42) 30%,"
                 "rgba(96,165,250,.12) 55%,rgba(59,130,246,0))",
        "bloom": "radial-gradient(closest-side,rgba(191,219,254,.26),rgba(147,197,253,.14) 22%,"
                 "rgba(96,165,250,.05) 48%,rgba(59,130,246,.012) 70%,rgba(59,130,246,0) 86%)",
        "core": "radial-gradient(closest-side,#fff,rgba(240,249,255,.92) 9%,rgba(191,219,254,.45) 26%,"
                "rgba(96,165,250,.12) 55%,rgba(59,130,246,0))",
        "halo": "radial-gradient(closest-side,rgba(147,197,253,.15),rgba(96,165,250,.06) 45%,rgba(59,130,246,0))",
        "limb": ("#e0f2fe", "#bfdbfe", "#93c5fd"),     # the shell's rim, from its bright side to its dim one
        "halo_text": "rgba(15,27,45,.9),0 0 6px rgba(15,27,45,.6)",   # what keeps the words clear of the stars
        "glow": (.62, .36, .10),   # each beat's cloud: its fill at these opacities, from the middle out
        "other": {"fill": "#475569", "tint": "#cbd5e1"},   # a beat that is none of the three
    },
    "light": {
        "sky": "linear-gradient(160deg,#eef3fb,#f7f3ee 70%,#fbf1e6)", "blend": "multiply",
        "star": "radial-gradient(closest-side,rgba(30,64,175,.9),rgba(37,99,235,.45) 45%,rgba(37,99,235,0))",
        "gather": "radial-gradient(closest-side,rgba(37,99,235,.5),rgba(59,130,246,.16) 48%,rgba(59,130,246,0))",
        "point": "radial-gradient(closest-side,#1e3a8a,rgba(37,99,235,.9) 30%,rgba(59,130,246,0))",
        "flash": "radial-gradient(closest-side,#1e3a8a,#1e40af 7%,rgba(37,99,235,.85) 15%,rgba(59,130,246,.45) 30%,"
                 "rgba(96,165,250,.14) 55%,rgba(96,165,250,0))",
        "bloom": "radial-gradient(closest-side,rgba(59,130,246,.30),rgba(59,130,246,.18) 22%,"
                 "rgba(59,130,246,.07) 48%,rgba(59,130,246,.02) 70%,rgba(59,130,246,0) 86%)",
        "core": "radial-gradient(closest-side,#1e3a8a,rgba(30,64,175,.85) 9%,rgba(37,99,235,.45) 26%,"
                "rgba(59,130,246,.14) 55%,rgba(59,130,246,0))",
        "halo": "radial-gradient(closest-side,rgba(59,130,246,.2),rgba(59,130,246,.08) 45%,rgba(59,130,246,0))",
        "limb": ("#1e3a8a", "#1d4ed8", "#3b82f6"),
        "halo_text": "rgba(245,247,251,.9),0 0 6px rgba(245,247,251,.7)",
        "glow": (.62, .36, .10),
        "other": {"fill": "#64748b", "tint": "#475569"},
    },
}

# --------------------------------------------------------------------------------------------------------- overlay
# What overlay.js draws over the hub's pages: set on its root as CSS variables (the names are the keys, with "--").
# The callouts (a box and its label) are the actors' own colours in both and sit on any page; the rest takes the look:
# the lower third, the stage strip and an inset's window.
OVERLAY = {
    "dark": {
        "lower-bg": "rgba(15,27,45,.92)", "lower-ink": "#f8fafc", "lower-edge": "rgba(0,0,0,0)",
        "strip-bg": "#0f1b2d", "strip-shadow": "0 2px 10px rgba(0,0,0,.22)", "strip-name": "#cbd5e1",
        "strip-rule": "rgba(148,163,184,.45)", "chip-edge": "rgba(148,163,184,.6)", "chip-ink": "#a5b4c8",
        "chip-done-ink": "#e2e8f0", "chip-done-bg": "rgba(148,163,184,.18)", "chip-now-ink": "#0f1b2d",
        "chip-now-bg": "#f8fafc", "chip-now-glow": "rgba(248,250,252,.22)",
        "chip-now-glow-far": "rgba(248,250,252,.06)", "level-ink": "#e2e8f0", "level-name": "#94a3b8", "level-sep": "#64748b", "sep-bg": "rgba(148,163,184,.4)",
        "tick": "#5eead4",
        "in-bg": "#0f1b2d", "in-shadow": "0 24px 60px rgba(15,23,42,.45),0 0 0 1px rgba(148,163,184,.25)",
        "in-bar": "#1e293b", "in-bar-ink": "#cbd5e1", "in-dot": "#475569", "in-meta": "#94a3b8",
        "ln": "#e2e8f0", "ln-c": "#7d8ba1", "ln-lit-bg": "rgba(124,58,237,.28)", "ln-lit-edge": "#a78bfa",
        "ln-lit-ink": "#ffffff", "syn-k": "#93c5fd", "syn-s": "#86efac", "syn-h": "#fcd34d",
        "in-fade-0": "rgba(15,27,45,0)",
    },
    "light": {
        "lower-bg": "rgba(255,255,255,.95)", "lower-ink": "#0f1b2d", "lower-edge": "rgba(15,27,45,.16)",
        "strip-bg": "#ffffff", "strip-shadow": "0 2px 10px rgba(15,23,42,.16),0 1px 0 rgba(15,27,45,.12)",
        "strip-name": "#334155", "strip-rule": "rgba(71,85,105,.4)", "chip-edge": "rgba(71,85,105,.55)",
        "chip-ink": "#475569", "chip-done-ink": "#1e293b", "chip-done-bg": "rgba(71,85,105,.12)",
        "chip-now-ink": "#ffffff", "chip-now-bg": "#0f1b2d", "chip-now-glow": "rgba(15,27,45,.16)",
        "chip-now-glow-far": "rgba(15,27,45,.06)", "level-ink": "#1e293b", "level-name": "#475569", "level-sep": "#64748b",
        "sep-bg": "rgba(71,85,105,.35)", "tick": "#0f766e",
        "in-bg": "#f8fafc", "in-shadow": "0 24px 60px rgba(15,23,42,.28),0 0 0 1px rgba(100,116,139,.35)",
        "in-bar": "#e2e8f0", "in-bar-ink": "#334155", "in-dot": "#94a3b8", "in-meta": "#475569",
        "ln": "#1e293b", "ln-c": "#64748b", "ln-lit-bg": "rgba(124,58,237,.14)", "ln-lit-edge": "#7c3aed",
        "ln-lit-ink": "#1e1b4b", "syn-k": "#1d4ed8", "syn-s": "#15803d", "syn-h": "#b45309",
        "in-fade-0": "rgba(248,250,252,0)",
    },
}
# the fade at an inset's foot runs to the inset's own background
for _t in THEMES:
    OVERLAY[_t]["in-fade-1"] = OVERLAY[_t]["in-bg"]


# ----------------------------------------------------------------------------------------------------------- reading
def theme_of(directions: dict) -> str:
    """A directions file's theme: its top-level `theme`, else the series' dark. Anything else stops the build."""
    value = (directions or {}).get("theme", DEFAULT)
    if value not in THEMES:
        raise SystemExit(f"theme = {value!r}: \"dark\" (the series' look, the default) or \"light\" "
                         "(pipeline/themes.py)")
    return value


def check(theme: str) -> str:
    if theme not in THEMES:
        raise ValueError(f"no theme {theme!r}: {', '.join(THEMES)}")
    return theme


def rgb(colour: str) -> tuple[int, int, int]:
    c = colour.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def contrast(a: str, b: str) -> float:
    """The WCAG contrast of two colours ("#rrggbb")."""
    def lum(c: str) -> float:
        r, g, bl = [x / 255 / 12.92 if x / 255 <= 0.04045 else ((x / 255 + 0.055) / 1.055) ** 2.4 for x in rgb(c)]
        return 0.2126 * r + 0.7152 * g + 0.0722 * bl
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def over(top: str, under: str, alpha: float) -> str:
    """`top` at `alpha` laid on `under`."""
    return "#" + "".join(f"{round(alpha * a + (1 - alpha) * b):02x}" for a, b in zip(rgb(top), rgb(under)))


def solid(colour: str, under: str) -> str:
    """"rgba(r,g,b,a)" or "#rrggbb" as "#rrggbb": an rgba laid on `under`."""
    if colour.startswith("#"):
        return colour
    r, g, b, a = [float(x) for x in colour[colour.index("(") + 1:colour.index(")")].split(",")]
    return over("#%02x%02x%02x" % (int(r), int(g), int(b)), under, a)


def colours(theme: str) -> list[tuple[str, str, str, float, float]]:
    """Every colour the cards put on the ground in this theme, with its contrast there and the least it needs:
    (what, colour, on what, contrast, least). Type needs 4.5:1; a mark (a node, a line) and the glyph on a node 3:1."""
    p = CARDS[check(theme)]
    g = p["ground"]
    rows = [("text", p["ink"], g, 4.5), ("list text", p["soft"], g, 4.5), ("muted text", p["muted"], g, 4.5),
            ("quiet text, the brand", p["quiet"], g, 4.5),
            ("a line dimmed once read", over(p["ink"], g, p["dim"]), g, 4.5),
            ("the path's line", p["line"], g, 3.0), ("the call to action", p["cta"], g, 4.5)]
    for who, a in p["actors"].items():
        rows += [(f"{who}: type", a["tint"], g, 4.5), (f"{who}: mark", a["fill"], g, 3.0),
                 (f"{who}: the glyph on its mark", "#ffffff", a["fill"], 3.0)]
        for alpha in p["wash"]:   # type on the actor's wash, and the text that goes on it
            wash = over(a["fill"], g, alpha)
            rows += [(f"{who}: type on its {alpha:g} wash", a["tint"], wash, 4.5),
                     (f"text on the {who}'s {alpha:g} wash", p["ink"], wash, 4.5)]
    return [(what, c, on, round(contrast(c, on), 2), least) for what, c, on, least in rows]


def overlay_colours(theme: str) -> list[tuple[str, str, str, float, float]]:
    """The overlay's own text on its grounds (the callouts' labels are white on the actors' fills, the same in both)."""
    o = OVERLAY[check(theme)]
    page = "#ffffff" if theme == "dark" else "#000000"   # the page under a see-through lower third: the worst case
    now = o["chip-now-bg"]
    pairs = [("lower third", o["lower-ink"], solid(o["lower-bg"], page), 4.5), ("strip: the name", o["strip-name"], o["strip-bg"], 4.5),
             ("strip: a chip", o["chip-ink"], o["strip-bg"], 4.5),
             ("strip: a level's mark", o["level-ink"], o["strip-bg"], 4.5), ("strip: a level's name", o["level-name"], o["strip-bg"], 4.5),
             ("strip: the level separator", o["level-sep"], o["strip-bg"], 3.0),   # a "›" mark, not text
             ("strip: a done chip", o["chip-done-ink"], over(o["chip-done-ink"], o["strip-bg"], .12), 4.5),
             ("strip: the current chip", o["chip-now-ink"], now, 4.5),
             ("strip: the tick", o["tick"], o["strip-bg"], 3.0),
             ("inset: the title", o["in-bar-ink"], o["in-bar"], 4.5), ("inset: its note", o["in-meta"], o["in-bar"], 4.5),
             ("inset: a line", o["ln"], o["in-bg"], 4.5), ("inset: a comment", o["ln-c"], o["in-bg"], 4.5),
             ("inset: a lit line", o["ln-lit-ink"], over(o["ln-lit-edge"], o["in-bg"], .28), 4.5)]
    pairs += [(f"inset: {k}", o[f"syn-{k}"], o["in-bg"], 4.5) for k in "ksh"]
    # the callout's label: white on each actor's callout colour (overlay.js KIND), in both themes
    pairs += [(f"callout: {name}", "#ffffff", c, 4.5) for name, c in
              (("agent", "#7c3aed"), ("person", "#0f766e"), ("automation", "#2563eb"), ("rule", "#b45309"))]
    return [(what, c, on, round(contrast(c, on), 2), least) for what, c, on, least in pairs]


def closing_colours(theme: str) -> list[tuple[str, str, str, float, float]]:
    """The closing's words on its sky (the light end of a dawn gradient is the one checked: the darker the ground
    the less the dark ink has), and each beat's tint."""
    p = CARDS[check(theme)]
    sky = CLOSING[theme]["sky"]
    ends = [c for c in sky.replace("linear-gradient(160deg,", "").rstrip(")").replace(" 70%", "").split(",")
            if c.startswith("#")] or [sky]
    rows = []
    for g in ends:
        rows += [("the name and the call to action", p["ink"], g, 4.5)]
        rows += [(f"{who}: the beat", p["actors"][who]["tint"], g, 4.5) for who in ("agent", "person", "hub", "other")]
    return [(what, c, on, round(contrast(c, on), 2), least) for what, c, on, least in rows]


def report() -> int:
    """Print every theme's contrast; returns how many pairs are under their least."""
    low = 0
    for theme in THEMES:
        for group, rows in (("cards", colours(theme)), ("overlay", overlay_colours(theme)),
                            ("closing", closing_colours(theme))):
            for what, c, on, ratio, least in rows:
                bad = ratio < least
                low += bad
                print(f"{'LOW' if bad else 'ok '} {theme:5} {group:7} {ratio:5.2f}:1 (needs {least}:1)  "
                      f"{c} on {on}  {what}")
    print(f"{low} pair(s) under their least" if low else "every pair meets its least")
    return low


if __name__ == "__main__":
    raise SystemExit(1 if report() else 0)
