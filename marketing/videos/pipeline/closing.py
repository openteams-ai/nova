"""The series' closing panel: a star going nova at the right, quietly, the name and the three beats at its left.

    html(spec) -> str                    the whole page (1920x1080, inline SVG and CSS; nothing is loaded from outside)
    plan(spec, n_sentences) -> {k: n}    as sentence k (1-based) starts, call window.reveal(n) on that page

A spec has three fields, each optional:

    title     the name, large at the left (brand.NAME)
    beats     the three beats (words, or {who, text}), tinted agent violet, person teal and platform blue
    cta       a line under them; without one its line's height is kept blank, so the card never moves

How it builds, in steps (the page's interface is the story cards', pipeline/storycards.py):

    0   the night, a few faint stars, and one star at the right: its light gathers in for a moment, it brightens once
        to a small clean flash, and a thin shell of light leaves it, spreading slowly and fading; a soft glow stays
        where it was (over by 2.5 s; there when the page opens)
    1   the title
    2-4 the beats, one a step; as each comes in, the glow takes a faint light of its colour and keeps it, so that
        after the third the three sit together as one quiet nebula
    5   the call to action, when there is one

    window.STEPS       the last step's number
    window.reveal(n)   shows every step up to n; the same n, or a lower one, changes nothing. Several steps in one
                       call come 0.3 s apart; past the last step (reveal(1e9)) the finished card comes at once. It
                       returns the milliseconds the build takes to settle (0 when nothing changed).
    window.audit()     what a still of it measures (the smallest type, what is outside the frame's margin, how low
                       and how far right the words go, the nova's box), as the story cards' audit does

After the flash nothing moves fast: the shell slows as it spreads, the nebula breathes (16 s a breath) and a few
stars twinkle, each in a seamless loop; every frame of it reads as a still. Nothing is drawn below y = 800 (the
burned-in captions' band) but the faint stars of an empty sky, and nothing outside the frame's margin.

    python3 marketing/videos/pipeline/closing.py     plan()'s examples, and the loops' periods
"""
from __future__ import annotations

import math
import re
from html import escape

try:
    from .brand import NAME
    from . import themes as T
except ImportError:  # run as a script (its checks, below): brand.py and themes.py are beside it
    from brand import NAME
    import themes as T

W, H = 1920, 1080
MARGIN = 0.05           # of the frame, each side: nothing is drawn outside it
SMALLEST = 38           # px: no type under this
CAPTIONS = 800          # px from the top: words and the nova end here; the burned-in captions' box starts at 836
GROUND = T.CLOSING["dark"]["sky"]   # the series' (dark) sky; a theme's own is T.CLOSING[theme]["sky"]

# The series' three, as the story cards tint them (pipeline/storycards.py, ACTORS; both in pipeline/themes.py): `tint`
# for type, `fill` for a mark (here, the light each beat gives the nebula).
def _actors(theme: str) -> dict:
    """The three's fill and tint in this theme, and a plain one for any other beat."""
    a = {k: v for k, v in T.CARDS[T.check(theme)]["actors"].items() if k in ("agent", "person", "hub")}
    return {**a, "other": T.CLOSING[theme]["other"]}


ACTORS = _actors("dark")
BEATS = [("agent", "Agents prepare."), ("person", "People decide."), ("hub", f"{NAME} does the rest.")]

# ------------------------------------------------------------------------------------------------------- the nova
# Where the star is, and the square every bit of its light is drawn in (centred on it): x 1120-1800, y 60-740, inside
# the frame's margin, above the captions, and right of the widest the words go (180 + 960 = 1140) but for the
# square's transparent corner.
NOVA_X, NOVA_Y = 1460, 400
BOX = 680

# Its time, in seconds from the page's opening: the light gathers in to GATHER, peaks at PEAK, is settled by SETTLED.
GATHER, PEAK, SETTLED = 1.24, 1.38, 2.5
SHELL_FROM, SHELL_TO, SHELL_S = 14, 286, 12.0   # the shell's radius (px) from the flash, and how long it spreads
SHELL_POWER = 0.45   # it spreads as (1 - (1 - u)^2)^0.45 of the way: a burst at the flash (a blast wave goes as
#                      t^0.4), under 40 px a second by 3 s, under 10 by 8 s, and to rest at the end
SHELL_FADE = [(0, 0), (0.35, .55), (1.6, .3), (4.0, .17), (6.6, .1), (SHELL_S, .05)]   # opacity, s from the flash
WITHIN = 70          # px: the gas fades out over this much inside the shell (it never runs ahead of it)
BREATH = 8.0         # s each way: the nebula's breath (in, out: 16 s)

# The light each beat gives: a soft ellipse of its colour about the centre, (dx, dy, width, height, rotation, the
# seed of its cloud), the first up and to the left, the second down and to the right, the third up and to the right.
# Its cloud: the ellipse pushed about by a slow noise and thinned by a finer one, so it reads as gas, not a disc.
GLOWS = [(-50, -18, 440, 330, -24, 3), (46, 42, 410, 320, 32, 11), (28, -46, 400, 350, 74, 7)]

# The faint stars: (x, y, radius px, opacity, seconds each way it twinkles or 0, its phase). None where the words
# go (x 180-1140, y 64-700) or within 330 px of the nova; the twinkles' periods divide the breath's, so the page as a
# whole repeats every 16 s.
STARS = [
    (128, 300, 1.2, .38, 0, 0), (116, 556, 1.0, .30, 8, -3), (1236, 92, 1.3, .42, 4, -1),
    (1590, 70, 1.0, .32, 0, 0), (1792, 118, 1.5, .50, 8, -6), (1810, 590, 1.2, .40, 4, -3),
    (1716, 762, 1.0, .30, 0, 0), (1178, 746, 1.4, .44, 8, -1), (1388, 812, 1.0, .28, 0, 0),
    (1040, 770, 1.1, .34, 4, -2), (848, 818, 1.0, .26, 0, 0), (540, 758, 1.3, .40, 8, -4),
    (250, 792, 1.0, .30, 0, 0), (330, 930, 1.2, .32, 0, 0), (770, 984, 1.0, .26, 8, -5),
    (1130, 902, 1.3, .36, 0, 0), (1540, 992, 1.1, .30, 4, 0), (1760, 958, 1.0, .26, 0, 0),
]


def _rgba(hexc: str, alpha: float) -> str:
    r, g, b = (int(hexc[i:i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},{alpha:g})"


def _keys(name: str, total: float, stops) -> str:
    """@keyframes from (seconds, css) stops over an animation `total` seconds long that starts with the page."""
    return f"@keyframes {name}{{" + "".join(f"{100 * t / total:.3f}%{{{css}}}" for t, css in stops) + "}"


def _mark(cls: str, size: int, extra: str = "", dx: float = 0, dy: float = 0, w: int | None = None) -> str:
    """A glow, a box of `size` px (or w x size) centred on the star, moved dx, dy."""
    w = w or size
    left, top = BOX / 2 + dx - w / 2, BOX / 2 + dy - size / 2
    return f'<div class="mark {cls}" style="left:{left:g}px;top:{top:g}px;width:{w}px;height:{size}px{extra}"></div>'


def _svg(cls: str, inner: str, step: str = "") -> str:
    return (f'<svg{step} class="mark {cls}" width="{BOX}" height="{BOX}" viewBox="0 0 {BOX} {BOX}" '
            f'aria-hidden="true">{inner}</svg>')


def _nova(beats, theme: str = T.DEFAULT) -> str:
    c = BOX / 2
    sky, actors = T.CLOSING[theme], _actors(theme)
    top, mid, low = sky["glow"]
    defs = ""
    glows = ""
    for k, (dx, dy, w, h, rot, seed) in enumerate(GLOWS):   # each with its beat's step (none for a beat not given)
        if k >= len(beats):
            continue
        fill = actors[beats[k][0]]["fill"]
        defs += (f'<radialGradient id="glow{k}"><stop offset="0" stop-color="{fill}" stop-opacity="{top:g}"/>'
                 f'<stop offset=".4" stop-color="{fill}" stop-opacity="{mid:g}"/>'
                 f'<stop offset=".72" stop-color="{fill}" stop-opacity="{low:g}"/>'
                 f'<stop offset="1" stop-color="{fill}" stop-opacity="0"/></radialGradient>'
                 f'<filter id="cloud{k}" x="-30%" y="-30%" width="160%" height="160%" '
                 f'color-interpolation-filters="sRGB">'
                 f'<feTurbulence type="fractalNoise" baseFrequency=".0065" numOctaves="2" seed="{seed}" result="slow"/>'
                 f'<feDisplacementMap in="SourceGraphic" in2="slow" scale="90" xChannelSelector="R" '
                 f'yChannelSelector="G" result="pushed"/>'
                 f'<feTurbulence type="fractalNoise" baseFrequency=".018" numOctaves="3" seed="{seed + 20}"/>'
                 f'<feColorMatrix type="matrix" values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  1.6 0 0 0 -.2" '
                 f'result="thin"/>'
                 f'<feComposite in="pushed" in2="thin" operator="in"/>'
                 f'<feGaussianBlur stdDeviation="4.5"/></filter>')
        glows += _svg(f"glow {beats[k][0]}",
                      f'<ellipse cx="{c + dx:g}" cy="{c + dy:g}" rx="{w / 2:g}" ry="{h / 2:g}" '
                      f'transform="rotate({rot} {c + dx:g} {c + dy:g})" fill="url(#glow{k})" '
                      f'filter="url(#cloud{k})"/>', f' data-step="{k + 2}"')
    # the shell: a thin soft rim, a little uneven (a slow noise pushes it about as it spreads through it), brighter
    # to the upper right, and a faint wider glow along it
    defs += ('<filter id="rim" x="-20%" y="-20%" width="140%" height="140%" color-interpolation-filters="sRGB">'
             '<feTurbulence type="fractalNoise" baseFrequency=".0035" numOctaves="2" seed="5"/>'
             '<feDisplacementMap in="SourceGraphic" scale="9" xChannelSelector="R" yChannelSelector="G"/>'
             '<feGaussianBlur stdDeviation="1"/></filter>'
             '<filter id="rimglow" x="-20%" y="-20%" width="140%" height="140%" color-interpolation-filters="sRGB">'
             '<feTurbulence type="fractalNoise" baseFrequency=".0035" numOctaves="2" seed="5"/>'
             '<feDisplacementMap in="SourceGraphic" scale="9" xChannelSelector="R" yChannelSelector="G"/>'
             '<feGaussianBlur stdDeviation="7"/></filter>'
             '<linearGradient id="limb" x1="1" y1="0" x2="0" y2="1"><stop offset="0" stop-color="' + sky["limb"][0] + '"/>'
             '<stop offset=".5" stop-color="' + sky["limb"][1] + '" stop-opacity=".6"/>'
             '<stop offset="1" stop-color="' + sky["limb"][2] + '" stop-opacity=".22"/></linearGradient>')
    ring = f'cx="{c:g}" cy="{c:g}" r="{SHELL_FROM}" fill="none" stroke="url(#limb)"'
    shell = _svg("shell", f'<circle class="edge" {ring} stroke-width="14" stroke-opacity=".35" '
                          f'filter="url(#rimglow)"/><circle class="edge" {ring} stroke-width="1.8" '
                          f'filter="url(#rim)"/>')
    return (f'<div class="nova" aria-hidden="true"><svg width="0" height="0" style="position:absolute">'
            f'<defs>{defs}</defs></svg>'
            + _mark("gather", 260) + shell
            + '<div class="nebula"><div class="gas">' + glows + "</div>" + _mark("halo", 400) + _mark("core", 150) + "</div>"
            + _mark("point", 18) + _mark("bloom", 500) + _mark("flash", 260) + "</div>")


def _spread() -> str:
    """The shell's radius: a burst at the flash, slowing all the way to rest, in 48 straight stops."""
    stops = []
    for i in range(49):
        u = i / 48
        r = SHELL_FROM + (SHELL_TO - SHELL_FROM) * (1 - (1 - u) ** 2) ** SHELL_POWER
        stops.append((f"{100 * u:.3f}%", r))
    return ("@keyframes spread{" + "".join(f"{at}{{r:{r:.2f}px}}" for at, r in stops) + "}\n"
            + "@keyframes within{" + "".join(f"{at}{{--r:{r:.2f}px}}" for at, r in stops) + "}")


def _stars() -> str:
    out = []
    for x, y, r, o, each, phase in STARS:
        d = 2 * r + 4   # the dot and a little soft edge
        tw = f";animation-duration:{each}s;animation-delay:{phase}s" if each else ""
        out.append(f'<i class="star{" tw" if each else ""}" style="left:{x - d / 2:g}px;top:{y - d / 2:g}px;'
                   f'width:{d:g}px;height:{d:g}px;--o:{o}{tw}"></i>')
    return '<div class="stars" aria-hidden="true">' + "".join(out) + "</div>"


def _motion() -> str:
    """The star's keyframes, in seconds from the page's opening."""
    end = SETTLED + 0.1
    return "\n".join([
        # its light drawn in: a soft glow closing on the star and brightening, gone into the flash
        _keys("gather", end, [(0, "opacity:0;transform:scale(1.5)"), (0.25, "opacity:.18;transform:scale(1.32)"),
                              (GATHER, "opacity:.62;transform:scale(.16);animation-timing-function:linear"),
                              (PEAK, "opacity:0;transform:scale(.1)"), (end, "opacity:0;transform:scale(.1)")]),
        # the star itself: faint at first, brighter as its light comes in, then the flash has it
        _keys("point", end, [(0, "opacity:.55;transform:scale(.8)"), (GATHER, "opacity:1;transform:scale(1.25)"),
                             (PEAK, "opacity:0;transform:scale(1.4)"), (end, "opacity:0;transform:scale(1.4)")]),
        # the flash: up in a seventh of a second, down over the next second
        _keys("flash", end, [(0, "opacity:0;transform:scale(.2)"),
                             (GATHER, "opacity:0;transform:scale(.2);animation-timing-function:cubic-bezier(.3,0,.4,1)"),
                             (PEAK, "opacity:1;transform:scale(1);animation-timing-function:cubic-bezier(.2,.6,.4,1)"),
                             (SETTLED, "opacity:0;transform:scale(.62)"), (end, "opacity:0;transform:scale(.62)")]),
        _keys("bloom", end, [(0, "opacity:0;transform:scale(.45)"),
                             (GATHER, "opacity:0;transform:scale(.45);animation-timing-function:ease-out"),
                             (PEAK + 0.06, "opacity:1;transform:scale(.9);animation-timing-function:ease-in-out"),
                             (SETTLED - 0.1, "opacity:0;transform:scale(1)"), (end, "opacity:0;transform:scale(1)")]),
        # what stays: the core and its halo come up under the flash as it goes
        _keys("stay", end, [(0, "opacity:0"), (PEAK - 0.02, "opacity:0;animation-timing-function:ease-out"),
                            (SETTLED - 0.2, "opacity:1"), (end, "opacity:1")]),
        # the shell: from the flash, spreading and fading to a faint ring
        _spread(),
        _keys("shell", SHELL_S, [(t, f"opacity:{o:g}") for t, o in SHELL_FADE]),
    ])


# ------------------------------------------------------------------------------------------------------- spec
def words(text) -> str:
    return escape(re.sub(r"\b(ISO|CFR|21) (?=\d|CFR)", "\\1\u00a0", "" if text is None else str(text)))


def _who(who) -> str:
    who = str(who or "").strip().lower()
    who = {"people": "person", "persons": "person", "agents": "agent", "automation": "hub", "the hub": "hub",
           "platform": "hub", NAME.lower(): "hub"}.get(who, who)
    return who if who in ACTORS else "other"


def _beats(spec: dict) -> list[tuple[str, str]]:
    """The beats: the series' three, or the spec's own (words, or {who, text}); three at most, one for each glow."""
    given = spec.get("beats")
    given = list(given) if isinstance(given, (list, tuple)) else ([] if given in (None, "") else [given])
    out = []
    for k, beat in enumerate(given[:3]):
        if isinstance(beat, dict):
            out.append((_who(beat.get("who")), str(beat.get("text", ""))))
        else:
            out.append((BEATS[k][0], str(beat)))
    return out or BEATS


def _cta(spec: dict) -> str:
    return str(spec.get("cta") or "").strip()


def steps(spec: dict) -> int:
    """The last step: the title, a step for each beat, and the call to action when there is one."""
    spec = spec or {}
    return 1 + len(_beats(spec)) + (1 if _cta(spec) else 0)


def plan(spec: dict, n_sentences: int) -> dict[int, int]:
    """{sentence (1-based): the step to reveal as it starts}. The title on sentence 1, a beat on each of the next
    three, the call to action on the one after; with fewer sentences they share them, the later steps doubling up
    first, so the last step is reached by the last sentence and the title still comes alone when it can."""
    last, n = steps(spec), int(n_sentences)
    if n < 1:
        return {}
    out: dict[int, int] = {}
    for step in range(1, last + 1):
        sentence = step if last <= n else math.ceil(step * n / last)
        out[sentence] = step
    return out


# ------------------------------------------------------------------------------------------------------- the page
CSS = """
*{box-sizing:border-box}
html,body{margin:0;width:100%;height:100%;background:{ground};color:{ink};overflow:hidden;
  font-family:"Ubuntu Sans","Ubuntu","DejaVu Sans",sans-serif;font-kerning:normal;text-rendering:geometricPrecision}
body{--s:1}
h1,p{margin:0;padding:0;font-weight:400}

/* the night: a few faint stars */
.star{position:absolute;border-radius:50%;opacity:var(--o);
  background:{star}}
.star.tw{animation:twinkle 8s ease-in-out infinite alternate}
@keyframes twinkle{to{opacity:calc(var(--o) * .4)}}

/* the nova: every bit of its light in one square about the star */
.nova{position:absolute;left:{box_left}px;top:{box_top}px;width:{box}px;height:{box}px;pointer-events:none}
.mark{position:absolute;border-radius:50%;mix-blend-mode:{blend}}
.gather{background:{gather};
  animation:gather {end}s linear both}
.point{background:{point};
  animation:point {end}s ease-in both}
.flash{background:{flash};
  animation:flash {end}s linear both}
.bloom{background:{bloom};
  animation:bloom {end}s linear both}
svg.mark{left:0;top:0;border-radius:0;overflow:visible}
.shell{animation:shell {shell_s}s ease-in-out {peak}s both}
.shell circle{animation:spread {shell_s}s linear {peak}s both}
@property --r{syntax:'<length>';inherits:false;initial-value:{shell_from}px}
.gas{position:absolute;inset:0;animation:within {shell_s}s linear {peak}s both;
  -webkit-mask-image:radial-gradient(circle at 50% 50%,#000 calc(var(--r) - {within}px),transparent calc(var(--r) + 4px));
  mask-image:radial-gradient(circle at 50% 50%,#000 calc(var(--r) - {within}px),transparent calc(var(--r) + 4px))}
.nebula{position:absolute;inset:0;isolation:isolate;
  animation:breathe {breath}s ease-in-out infinite alternate}
@keyframes breathe{from{transform:scale(1);opacity:1}to{transform:scale(1.035);opacity:.86}}
.core{background:{core};
  animation:stay {end}s linear both}
.halo{background:{halo};
  animation:stay {end}s linear both}
.glow{opacity:0;transition:opacity 1.6s ease calc(var(--b,0s) + .25s)}
.glow.on{opacity:1}
{motion}

/* the words: at the left, as on every card; the script below sets their height */
.content{position:absolute;left:180px;top:100px;width:960px;
  text-shadow:0 0 22px {halo_text}}
.bar{width:96px;height:8px;border-radius:4px;background:linear-gradient(90deg,#7c3aed,#0f766e);
  margin-bottom:calc(var(--s)*40px)}
h1{font-size:max(80px,calc(var(--s)*168px));font-weight:700;letter-spacing:-.035em;line-height:1;
  margin-bottom:calc(var(--s)*36px);text-wrap:balance}
h1.long{font-size:max(64px,calc(var(--s)*120px));line-height:1.04}
.beats{font-size:max(40px,calc(var(--s)*58px));line-height:1.25;font-weight:600;letter-spacing:-.01em}
.beats span{display:block;color:var(--t);text-wrap:balance}
.cta{font-size:38px;line-height:1.35;min-height:1.35em;margin-top:calc(var(--s)*30px);font-weight:500;
  text-wrap:balance}
{actors}

/* what builds: off until its step is revealed. --b is its step's place in the call */
.content [data-step]{opacity:0;transform:translateY(16px);
  transition:opacity .6s ease var(--b,0s),transform .6s ease var(--b,0s)}
.content [data-step].on{opacity:1;transform:none}
"""

JS = """
(function () {
  var d = document, body = d.body, content = d.querySelector('.content');
  var TOP = 64, FLOOR = {floor}, GAP = 0.3;

  // The words at full size, or as much smaller as it takes to end above FLOOR (type keeps its floor), placed in
  // the middle of the space above it.
  function tall() { return content.getBoundingClientRect().height; }
  function scale(s) { body.style.setProperty('--s', s); }
  if (tall() > FLOOR - TOP) {
    var lo = 0.5, hi = 1;
    for (var i = 0; i < 9; i++) {
      var mid = (lo + hi) / 2;
      scale(mid);
      if (tall() > FLOOR - TOP) hi = mid; else lo = mid;
    }
    scale(lo);
  }
  var h = tall();
  content.style.top = Math.round(Math.max(TOP, Math.min((TOP + FLOOR) / 2 - h / 2, FLOOR - h))) + 'px';

  var els = [].slice.call(d.querySelectorAll('[data-step]'));
  var last = 0, cur = 0;
  els.forEach(function (e) { e._k = parseInt(e.getAttribute('data-step'), 10) || 0; if (e._k > last) last = e._k; });

  window.STEPS = last;
  window.reveal = function (n) {
    n = Number(n);
    var to = Math.min(Math.floor(n), last);
    if (!(to > cur)) return 0;                      // the same step, a lower one, or not a number: nothing changes
    var whole = n > last, from = cur, wait = 0;     // past the last step: the finished card, at once
    cur = to;
    els.forEach(function (e) {
      var k = e._k;
      if (k > from && k <= to) {
        var b = whole ? 0 : (k - from - 1) * GAP;   // seconds after the call's first step
        e.style.setProperty('--b', b + 's');
        e.classList.add('on');
        wait = Math.max(wait, b + (e.classList.contains('glow') ? 1.85 : 0.6));
      }
    });
    body.setAttribute('data-shown', cur);
    return Math.round((wait + 0.15) * 1000);
  };

  // A still, measured: the smallest type showing, what is outside the frame's margin, how low and how far right
  // the words go, and the nova's box. For the preview; the recording does not call it.
  window.audit = function () {
    var W = innerWidth, H = innerHeight, mx = W * {margin}, my = H * {margin}, out = [], small = 1e9, low = 0,
        right = 0;
    function box(r, what) {
      if (r.width < 1 || r.height < 1) return;
      if (r.left < mx - 0.5 || r.right > W - mx + 0.5 || r.top < my - 0.5 || r.bottom > H - my + 0.5) out.push(what);
    }
    function shown(e) {
      for (; e && e !== body; e = e.parentElement) if (getComputedStyle(e).opacity === '0') return false;
      return true;
    }
    var walk = d.createTreeWalker(content, NodeFilter.SHOW_TEXT);
    for (var t = walk.nextNode(); t; t = walk.nextNode()) {
      var p = t.parentElement, said = t.nodeValue.trim().slice(0, 40);
      if (!said || !p || !shown(p)) continue;
      var size = parseFloat(getComputedStyle(p).fontSize);
      if (size < small) small = size;
      var range = d.createRange(); range.selectNodeContents(t);
      var r = range.getBoundingClientRect();
      box(r, said);
      low = Math.max(low, r.bottom);
      right = Math.max(right, r.right);
      if (p.scrollWidth > p.clientWidth + 1) out.push('too wide: ' + said);
    }
    var n = d.querySelector('.nova').getBoundingClientRect();
    box(n, 'the nova');
    d.querySelectorAll('.star').forEach(function (e) { box(e.getBoundingClientRect(), 'a star'); });
    var edge = d.querySelector('.shell .edge');
    return {smallest: small === 1e9 ? null : Math.round(small * 10) / 10, outside: out, lowest: Math.round(low),
            right: Math.round(right),
            nova: {left: Math.round(n.left), right: Math.round(n.right), top: Math.round(n.top),
                   bottom: Math.round(n.bottom)},
            shell: {r: parseFloat(getComputedStyle(edge).r), opacity: +getComputedStyle(d.querySelector('.shell')).opacity},
            scale: +getComputedStyle(body).getPropertyValue('--s'), steps: last, step: cur};
  };
})();
"""


def html(spec: dict, theme: str = T.DEFAULT) -> str:
    """The closing panel as a whole page, in the theme's sky (pipeline/themes.py). Open it at 1920x1080; window.reveal(n) builds it."""
    spec = spec or {}
    title = str(spec.get("title") or NAME)
    beats = _beats(spec)
    cta = _cta(spec)

    sky = T.CLOSING[T.check(theme)]
    actors = "\n".join(f".{who}{{--t:{a['tint']}}}" for who, a in _actors(theme).items())
    css = CSS
    for key, value in {"{actors}": actors, "{motion}": _motion(), "{ground}": sky["sky"], "{ink}": T.CARDS[theme]["ink"], "{blend}": sky["blend"],
                       "{halo_text}": sky["halo_text"], **{"{%s}" % k: sky[k] for k in
                                                           ("star", "gather", "point", "flash", "bloom", "core", "halo")},
                       "{box_left}": NOVA_X - BOX // 2, "{box_top}": NOVA_Y - BOX // 2,
                       "{box}": BOX, "{end}": f"{SETTLED + 0.1:g}", "{peak}": f"{PEAK:g}",
                       "{shell_s}": f"{SHELL_S:g}", "{shell_from}": SHELL_FROM, "{within}": WITHIN, "{breath}": f"{BREATH:g}"}.items():
        css = css.replace(key, str(value))
    floor = 700   # the words end here, a hundred px above the captions
    js = JS.replace("{floor}", str(floor)).replace("{margin}", str(MARGIN))

    beat_html = "".join(f'<span class="{who}" data-step="{k + 2}">{words(text)}</span>'
                        for k, (who, text) in enumerate(beats))
    last = 2 + len(beats)
    cta_step = f' data-step="{last}"' if cta else ""
    content = (f'<div class="content"><div class="bar" data-step="1"></div>'
               f'<h1 class="{"long" if len(title) > 12 else ""}" data-step="1">{words(title)}</h1>'
               f'<p class="beats">{beat_html}</p>'
               f'<p class="cta"{cta_step}>{words(cta) or "&nbsp;"}</p>'
               f'</div>')
    body = _stars() + _nova(beats, theme) + content
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>' + escape(title)
            + "</title><style>" + css + "</style></head><body>" + body + "<script>" + js + "</script></body></html>")


def loops() -> dict[str, float]:
    """Each motion's period in seconds (a loop there and back counts both ways)."""
    out = {"nebula breathing (in and out)": 2 * BREATH}
    for each in sorted({s[4] for s in STARS if s[4]}):
        out[f"twinkle ({sum(1 for s in STARS if s[4] == each)} stars, there and back)"] = 2 * each
    return out


if __name__ == "__main__":
    for theme in T.THEMES:
        for what, c, on, ratio, least in T.closing_colours(theme):
            print(f"{'ok ' if ratio >= least else 'LOW'} {theme:5} {ratio:5.2f}:1 (needs {least}:1)  {c} on {on}  {what}")
    for spec, n, want in [
            ({}, 4, {1: 1, 2: 2, 3: 3, 4: 4}),                         # "Nova. Agents prepare. People decide..."
            ({}, 6, {1: 1, 2: 2, 3: 3, 4: 4}),
            ({}, 3, {1: 1, 2: 2, 3: 4}),
            ({}, 2, {1: 2, 2: 4}),
            ({}, 1, {1: 4}),
            ({"cta": "x"}, 5, {1: 1, 2: 2, 3: 3, 4: 4, 5: 5}),
            ({"cta": "x"}, 4, {1: 1, 2: 2, 3: 3, 4: 5}),
            ({"beats": ["a", "b"]}, 4, {1: 1, 2: 2, 3: 3})]:
        got = plan(spec, n)
        print(f"{'ok ' if got == want else 'BAD'} plan({spec}, {n}) = {got}")
    for what, secs in loops().items():
        print(f"{what}: {secs:g} s")
