"""Drive a browser through a scene while it is recorded, paced to the scene's narration.

The browser is headless Chromium at 1920x1080. Each frame the page paints is taken over the DevTools screencast
(Page.startScreencast) with the time it was painted, so the video is the page as it was, at the speed it was; no
frame is invented, a still page is one frame held. The callouts, the cursor and the cards are the overlay
(overlay.js), added to every page for the recording only.

A scene is recorded against its timeline (pipeline/pace.py: the voice sets every sentence's start), by timed(): a
step keyed to a sentence starts as that sentence's slot opens, or when the steps before it are done, whichever is
later, and the recording keeps where each sentence and its `after` steps started, and what was put up to read
(showing(): it stays up its reading time, ready() waits for that). The conform (pipeline/conform.py) then fits each
sentence's stretch of frames to its slot. The old path, scene(), is kept for --live: there the next sentence waits for
the steps (the voice waits for the screen), and the voice is placed where each sentence actually started.
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import sync_playwright

from . import pace as P
from . import split as SP
from . import themes as T
from .brand import NAME
from .errors import Failed  # noqa: F401 (the recorder's callers import it from here)

HERE = Path(__file__).resolve().parent
W, H = 1920, 1080
SETTLE = 0.65  # seconds with no new frame before the page is taken once more as it stands
GAP = 0.25  # seconds: the least between one sentence's steps ending and the next sentence starting
# The libraries Chromium needs that this machine lacks (nss, nspr, alsa: README.md); found here without
# LD_LIBRARY_PATH being set by hand.
LIBS = Path.home() / ".cache" / "practicehub-video" / "chromelibs" / "lib"


def browser_env() -> dict | None:
    """The browser's environment: this one, with LIBS on its library path when they are there."""
    if not LIBS.is_dir():
        return None
    have = os.environ.get("LD_LIBRARY_PATH", "")
    return dict(os.environ, LD_LIBRARY_PATH=f"{LIBS}:{have}" if have else str(LIBS))


@dataclass
class Shot:
    """One recorded scene: its frames (path, seconds from the scene's start), where each sentence started, and its
    length. busy: for each sentence, how long its steps took on the scene's clock (a cut's time is not on it): (those
    timed during it, those timed after it); end: the scene's `end` steps'. A rehearsal projects the voiced length
    from them (build.py)."""
    frames: list[tuple[str, float]] = field(default_factory=list)
    marks: list[float] = field(default_factory=list)
    seconds: float = 0.0
    busy: list[tuple[float, float]] = field(default_factory=list)
    end: float = 0.0
    afters: list[float] = field(default_factory=list)  # timed(): where each sentence's `after` steps started
    protect: list[tuple[float, float]] = field(default_factory=list)  # timed(): what was up to read, (from, to)
    events: list[tuple[float, str, str]] = field(default_factory=list)  # timed(): (t, "up" or "down", what)


@dataclass
class Pane:
    """One browser context and its page: a scene has one, or two when it is split (pipeline/split.py)."""
    ctx: object
    page: object
    cdp: object
    w: int
    h: int
    member: str | None = None
    raw: list | None = None  # split scenes: this pane's frames (path, seconds from the scene's start)


CARD = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;width:100%;height:100%;background:{ground};color:{ink};
  font-family:"Ubuntu Sans","Ubuntu","DejaVu Sans",sans-serif;overflow:hidden}
.layer{position:absolute;inset:0;display:flex;flex-direction:column;justify-content:center;padding:0 180px;
  opacity:0;transition:opacity .6s ease}
.layer.on{opacity:1}
.bar{width:96px;height:8px;border-radius:4px;background:linear-gradient(90deg,#7c3aed,#0f766e);margin-bottom:44px;
  animation:in .8s ease both}
h1{font-size:104px;line-height:1.05;margin:0 0 34px;font-weight:700;letter-spacing:-.02em;animation:in .8s ease .1s both}
h1.long{font-size:72px;line-height:1.12;max-width:1500px}
p{font-size:46px;line-height:1.35;margin:0 0 18px;color:{muted};max-width:1400px;animation:in .8s ease .35s both}
p.small{font-size:32px;color:{quiet};animation-delay:.6s}
p.cta{font-size:38px;min-height:1.35em;margin-top:22px;color:{cta};animation-delay:.6s}
.layer:not(.on) .bar,.layer:not(.on) h1,.layer:not(.on) p{animation:none}
.brand{position:absolute;left:180px;bottom:90px;font-size:30px;color:{quiet};letter-spacing:.04em}
@keyframes in{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:none}}
</style></head><body>{body}<div class="brand">{brand}</div>
</body></html>""".replace("{brand}", html.escape(NAME))


def card_css(theme: str = T.DEFAULT) -> str:
    """CARD's style, in the theme's colours (pipeline/themes.py)."""
    p = T.CARDS[T.check(theme)]
    css = CARD.split("<style>", 1)[1].split("</style>", 1)[0]
    for key in ("ground", "ink", "muted", "quiet", "cta"):
        css = css.replace("{%s}" % key, p[key])
    return css


def card_page(body: str, theme: str = T.DEFAULT) -> str:
    head, rest = CARD.split("<style>", 1)
    tail = rest.split("</style>", 1)[1]
    return head + "<style>" + card_css(theme) + "</style>" + tail.replace("{body}", body)


def overlay_palette(theme: str) -> str:
    """The init script that gives overlay.js its colours: the theme's OVERLAY palette (pipeline/themes.py)."""
    return "window.__phvPalette = " + json.dumps(T.OVERLAY[T.check(theme)]) + ";"


def keep_together(text: str) -> str:
    """Escaped, with the standards' names held on one line: "ISO 13485", "21 CFR 820"."""
    return re.sub(r"\b(ISO|CFR|21) (?=\d|CFR)", "\\1\u00a0", html.escape(text))


def card_layer(title: str, lines: list, on: bool = False) -> str:
    """One card: its title, and lines under it (a line is its text, or (text, "small") for the smaller print, or
    (text, "cta") for the call to action, whose space is kept when it is blank)."""
    body = f'<h1 class="{"long" if len(title) > 32 else ""}">{keep_together(title)}</h1>'
    for ln in lines:
        text, cls = ln if isinstance(ln, (tuple, list)) else (ln, "small" if len(ln) > 60 else "")
        body += f'<p class="{cls}">{keep_together(text)}</p>'
    return f'<div class="layer{" on" if on else ""}"><div class="bar"></div>{body}</div>'


def card_html(title: str, lines: list, theme: str = T.DEFAULT) -> str:
    return card_page(card_layer(title, lines, on=True), theme)


def cards_html(cards: list[tuple[str, list]], theme: str = T.DEFAULT) -> str:
    """Several cards on one page, the first showing: show_card(k) fades to the k-th (from 0)."""
    return card_page("".join(card_layer(t, ln, on=not k) for k, (t, ln) in enumerate(cards)), theme)


SHOW_CARD = "k => document.querySelectorAll('.layer').forEach((el, i) => el.classList.toggle('on', i === k))"


def cover_html(title: str, lines: list, theme: str = T.DEFAULT) -> str:
    """A card to lay over a hub page (in a shadow root, so neither page's styles reach the other)."""
    style = card_css(theme).replace(
        "html,body{", ":host{position:fixed;inset:0;z-index:2147483000;transition:opacity .6s ease;", 1)
    return f'<style>{style}</style>{card_layer(title, lines, on=True)}<div class="brand">{html.escape(NAME)}</div>'


COVER = """html => { let d = document.getElementById('phv-cover');
  if (!d) { d = document.createElement('div'); d.id = 'phv-cover'; d.attachShadow({mode: 'open'});
            document.documentElement.appendChild(d); }
  d.shadowRoot.innerHTML = html; d.style.opacity = '1'; }"""
UNCOVER = """() => { const d = document.getElementById('phv-cover');
  if (d) { d.style.opacity = '0'; setTimeout(() => d.remove(), 700); } }"""
ONE_PANE = ("strip",)  # kept things drawn once across a split frame: on the left pane only (DIRECTIONS.md, Split screen)
NO_STRIP = {"track": [], "stage": None, "on": False, "name": None}


def collabora_quiet() -> str:
    """Collabora's first-run tour is marked seen in the browser's own storage, for its origin only (a recording of an office
    document would otherwise open on the tour's dialog, and its overlay stops clicks on the document)."""
    port = (re.search(r":(\d+)", os.environ.get("NOVA_COLLABORA_URL", "")) or [None, ""])[1]
    if not port:
        return "/* no Collabora */"
    return ("if (location.port === '%s') { for (const t of ['text', 'spreadsheet', 'presentation', 'drawing']) "
            "localStorage.setItem(t + '.onboardingTourSeen', 'true'); }" % port)


class Recorder:
    def __init__(self, base: str, work: Path, log=print, passphrases: dict | None = None, slow: float = 1.0,
                 dev: bool = True, theme: str = T.DEFAULT):
        self.base, self.work, self.log, self.dev = base, work, log, dev
        self.theme = T.check(theme)  # the video's look (the directions' `theme`): the cards, the overlay, the browser
        self.passphrases = passphrases or {}
        self.slow = slow  # 1 / the video's pace: the settling pauses, the cursor's glide and typing (Actor)
        self.pace = 1.0 / slow
        self.fast = False  # playing a scene off camera (to reach a later scene's state): no pauses at all
        self.timing = False  # recording a scene by timed(): what is put up to read is kept up its reading time
        self._up: dict[str, float] = {}  # timed(): what is up to read now, and when it has been read
        self._cutting: list | None = None  # inside cut(): what was put up there, to count from the cut's end
        self.sentence = None  # the sentence being spoken (1-based), "end", or None between scenes: for reports
        self.current: Shot | None = None  # the scene being recorded
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(args=["--hide-scrollbars", "--force-color-profile=srgb"],
                                               env=browser_env())
        self.panes: list[Pane] = []
        self.pane: Pane | None = None  # the pane steps run in now
        self.split_names: list[str] | None = None  # a split scene's people, left then right; None: one pane
        self.split_labels: list[str] = []
        self._mix = None  # the page that joins a split scene's frames (split.js), opened when first needed
        self.strip_state = dict(NO_STRIP)  # the stage strip (Recorder.strip)
        self.inset_state = None  # the inset over the page (Recorder.inset)
        self.lower_where = "bottom"  # where the lower third goes (Recorder.lower_at)
        self._kept = {}  # the init scripts that carry those to every page, by name (Recorder.keep)
        self._context()
        self._frames: list[tuple[str, float]] | None = None
        self._n = 0

    # the pane steps run in: what the rest of the recorder and the Actor call the page, context and person
    @property
    def page(self):
        return self.pane.page

    @property
    def ctx(self):
        return self.pane.ctx

    @property
    def cdp(self):
        return self.pane.cdp

    @property
    def member(self):
        return self.pane.member

    @member.setter
    def member(self, v):
        self.pane.member = v

    def _context(self):
        pane = self._new_pane(W, H, first=True)
        self.panes, self.pane = [pane], pane

    def _new_pane(self, w: int, h: int, first: bool = False) -> Pane:
        # bypass_csp: this browser doesn't enforce a page's content security policy, so the overlay's styles and an
        # inset's drawn page (inline styles, a data: image) work on the portal too. The hub and portal are unchanged.
        ctx = self.browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1,
                                       locale="en-CA", timezone_id="America/Halifax",
                                       reduced_motion="no-preference", bypass_csp=True,
                                       **({"color_scheme": "light"} if self.theme == "light" else {}))
        # the overlay's colours for this theme, before the overlay itself (overlay.js reads window.__phvPalette)
        ctx.add_init_script(script=overlay_palette(self.theme))
        ctx.add_init_script(path=str(HERE / "overlay.js"))
        ctx.add_init_script(script=collabora_quiet())
        for name, (script, handles) in self._kept.items():  # what the scenes before kept on every page
            if first or name not in ONE_PANE:
                handles.append(ctx.add_init_script(script=script))  # tracked: the next keep() takes it back too
        page = ctx.new_page()
        page.set_default_timeout(30000)
        cdp = ctx.new_cdp_session(page)
        pane = Pane(ctx, page, cdp, w, h)
        cdp.on("Page.screencastFrame", lambda ev: self._frame(ev, pane))
        return pane

    # ------------------------------------------------------------------ split scenes (pipeline/split.py)
    def open_split(self, names: list[str], labels: list[str] | None = None):
        """Off camera, before a split scene: two panes, left and right, each half the video's width, the first
        page's context and a second one (so two people, two cookies). Steps run in the left one until use()."""
        self.close_split()
        self.split_names, self.split_labels = list(names), list(labels or names)
        first = self.panes[0]
        first.page.set_viewport_size({"width": SP.PANE_W, "height": SP.PANE_H})
        first.w, first.h = SP.PANE_W, SP.PANE_H
        self.panes.append(self._new_pane(SP.PANE_W, SP.PANE_H))
        self.use("left")

    def close_split(self):
        """Back to one full-size pane (the left one's page and context stay; the right one goes)."""
        if self.split_names is None:
            return
        for p in self.panes[1:]:
            p.ctx.close()
        self.panes = self.panes[:1]
        self.pane = self.panes[0]
        self.pane.page.set_viewport_size({"width": W, "height": H})
        self.pane.w, self.pane.h = W, H
        self.split_names = None

    def use(self, which: str):
        """The pane steps run in now: "left" or "right" (a split scene only)."""
        self.pane = self.panes[SP.PANES.index(which)]

    def sign_in_split(self):
        """Off camera: each pane signs in as its person."""
        for which, name in zip(SP.PANES, self.split_names):
            self.use(which)
            self.sign_in(name)
        self.use("left")

    def _mix_frames(self) -> list[tuple[str, float]]:
        """A split scene's frames: the panes' joined, each at the time either pane changed (split.merge)."""
        if self._mix is None:
            self._mix = self.browser.new_page()
            self._mix.add_script_tag(path=str(HERE / "split.js"))
        left, right = (p.raw for p in self.panes)
        out = []
        for k, (lp, rp, t) in enumerate(SP.merge(left, right)):
            got = self._mix.evaluate("([l, r, n, o]) => __split.compose(l, r, n, o)",
                                     [base64.b64encode(Path(lp).read_bytes()).decode(),
                                      base64.b64encode(Path(rp).read_bytes()).decode(),
                                      self.split_labels, SP.layout(self.theme)])
            path = self._dir / f"mix{k:06d}.jpg"
            path.write_bytes(base64.b64decode(got))
            out.append((str(path), t))
        for p in self.panes:
            for path, _ in p.raw:
                Path(path).unlink(missing_ok=True)
            p.raw = None
        return out

    def use_theme(self, theme: str):
        """Change the video's look between videos (cards.py draws several in one browser): a new browser context, as
        the colour scheme and the overlay's colours are set on it."""
        if T.check(theme) != self.theme:
            self.theme = theme
            self.ctx.close()
            self._context()

    def close(self):
        try:
            if self._mix is not None:
                self._mix.close()
            self.browser.close()
        finally:
            self.pw.stop()

    # ------------------------------------------------------------------ frames
    def _frame(self, ev, pane: Pane):
        try:
            pane.cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})
        except Exception:
            return
        if self._frames is None:
            return
        ts = (ev.get("metadata") or {}).get("timestamp")
        now = time.time()
        if not ts or abs(ts - now) > 5:  # the browser's own paint time, when it is on our clock
            ts = now
        self._n += 1
        self._last, self._settled = time.time(), False
        path = self._dir / f"{self._n:06d}.jpg"
        path.write_bytes(base64.b64decode(ev["data"]))
        (pane.raw if self.split_names else self._frames).append((str(path), ts - self._t0))

    def _start(self, name: str):
        self._dir = self.work / name
        self._dir.mkdir(parents=True, exist_ok=True)
        for old in self._dir.glob("*.jpg"):
            old.unlink()
        self._n = 0
        self._t0 = time.time()
        shots = []
        for p in self.panes:
            self._n += 1
            first = self._dir / f"{self._n:06d}.jpg"
            p.page.screenshot(path=str(first), type="jpeg", quality=92)
            shots.append(str(first))
        self._t0 = time.time()
        self._last, self._settled = self._t0, True
        if self.split_names:  # the panes' frames are kept apart, and joined when the scene stops
            self._frames = []
            for p, first in zip(self.panes, shots):
                p.raw = [(first, 0.0)]
        else:
            self._frames = [(shots[0], 0.0)]
        for p in self.panes:
            p.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": p.w, "maxHeight": p.h,
                                                "everyNthFrame": 1})

    def _settle(self):
        """The page as it stands, once it has been quiet a while. The screencast can leave out the last paints of a fade, and
        what is kept would then stay half drawn until the page next changed."""
        if self._frames is None or self._settled or time.time() - self._last < SETTLE:
            return
        self._settled = True
        for p in self.panes:
            t = self.now()
            self._n += 1
            path = self._dir / f"{self._n:06d}.jpg"
            p.page.screenshot(path=str(path), type="jpeg", quality=92, caret="initial")
            (p.raw if self.split_names else self._frames).append((str(path), t))

    def _stop(self) -> list[tuple[str, float]]:
        for p in self.panes if self.split_names else ():
            p.raw.sort(key=lambda f: f[1])
        for p in self.panes:
            p.cdp.send("Page.stopScreencast")
        frames, self._frames = self._frames, None
        return self._mix_frames() if self.split_names else sorted(frames, key=lambda f: f[1])

    def now(self) -> float:
        return time.time() - self._t0

    def until(self, t: float):
        """Wait (letting the page paint and the frames come in) until `t` seconds into the scene."""
        while True:
            left = t - self.now()
            if left <= 0:
                return
            self.page.wait_for_timeout(min(250, left * 1000))
            self._settle()

    def pause(self, s: float):
        if self.fast:
            return
        if self._frames is not None and s * self.slow > SETTLE:  # a still held on camera: its settled frame too
            return self.until(self.now() + s * self.slow)
        self.page.wait_for_timeout(s * 1000 * self.slow)

    # ------------------------------------------------------------------ the scene
    def sign_in(self, member: str):
        """Off camera: in dev mode by member; else as a person does, with their member id and passphrase."""
        if member == self.member:
            return
        if self.dev:
            self.page.goto(f"{self.base}/login?as={member}")
        else:
            words = self.passphrases.get(member)
            if not words:
                raise Failed(f"{member} has no passphrase for this recording, so cannot sign in")
            self.page.goto(f"{self.base}/logout")
            self.page.goto(f"{self.base}/login")
            self.page.fill("form[action='/login'] input[name=member]", member)
            self.page.fill("form[action='/login'] input[name=passphrase]", words)
            with self.page.expect_navigation():
                self.page.click("form[action='/login'] button")
            if "/login" in self.page.url:
                raise Failed(f"{member} could not sign in")
        self.page.wait_for_load_state("networkidle")
        self.member = member

    def cut(self, fn):
        """Do `fn` off camera (a switch of person, a page opened between shots): the frames it paints are dropped
        and the scene's clock stops while it runs, so the video cuts from before it to after it."""
        if self._frames is None:  # not recording (a scene's prep): nothing to cut
            return fn()
        held, self._frames = self._frames, None
        self._cutting = []
        t = time.time()
        try:
            fn()
        finally:
            self._t0 += time.time() - t
            for p in self.panes:  # each pane as the cut left it
                self._n += 1
                path = self._dir / f"{self._n:06d}.jpg"
                p.page.screenshot(path=str(path), type="jpeg", quality=92)
                (p.raw if self.split_names else held).append((str(path), self.now()))
            self._frames = held
            self._last, self._settled = time.time(), False
            put_up, self._cutting = self._cutting, None
            for key, text in put_up:  # up from the cut's end, which is when the viewer first sees them
                self.showing(key, text)

    def leave(self):
        """Off the hub (to the portal, say): the next sign_in signs in again."""
        self.member = None

    def show(self, name: str, page: str):
        """Open a page of our own (a card): written beside the frames and opened as a file, so the overlay is on it."""
        self.work.mkdir(parents=True, exist_ok=True)
        f = self.work / f"{name}.html"
        f.write_text(page)
        self.page.goto(f.as_uri())
        self.page.evaluate("() => window.__phv && __phv.hideCursor(true)")
        self.member = None

    def cover(self, title: str, lines: list):
        """A card over the page now showing (a title card before a hub page), the cursor and the stage strip hidden
        under it."""
        self.ready(["cover"])  # a card in place of one up: that one has been read first
        self.page.evaluate(COVER, cover_html(title, lines, self.theme))
        self.page.evaluate("() => window.__phv && (__phv.hideCursor(true), __phv.covered(true))")
        self.showing("cover", " ".join([title] + [x if isinstance(x, str) else x[0] for x in lines]))

    def uncover(self):
        """The card fades from the page (0.6 s), and the cursor and the stage strip are back."""
        self.ready(["cover"])
        self.page.evaluate("() => window.__phv && __phv.covered(false)")
        self.page.evaluate(UNCOVER)
        if not self.fast:  # the fade's own 0.6 s, at any pace
            self.page.wait_for_timeout(700)
        self.page.evaluate("() => window.__phv && __phv.hideCursor(false)")

    def strip(self, state: dict | None):
        """The stage strip, {track: [chips], stage: the lit one or None, on, name: shown at its left or None}: on
        every page from now on (it outlasts pages, people and the portal, but never shows on a card or under a
        cover), and on the page now showing, animated while a scene is recorded."""
        state = {**NO_STRIP, **(state or {})}
        if state == self.strip_state:
            return
        self.strip_state = state
        self.keep("strip", f"window.__phvStrip = {json.dumps(state)};")
        self._draw("strip", "([s, a]) => window.__phv && __phv.strip(s, a)", state, self.panes[:1])

    def inset(self, state: dict | None):
        """An inset over the page (pipeline/inset.py builds it), or None to take it down: on every page from now on
        (never on a card, faded under a cover), and on the page now showing, fading in while a scene is recorded."""
        if (state or {}).get("key") == (self.inset_state or {}).get("key"):
            return
        self.inset_state = state
        self.keep("inset", f"window.__phvInset = {json.dumps(state)};")
        self._draw("inset", "([s, a]) => window.__phv && __phv.inset(s, a)", state)

    def lower_at(self, where):
        """Where the lower third goes from now on: "bottom" (its foot 290 px up, the default), "top" (under the stage
        strip) or its foot's height in px. One that is up moves there (a cross-fade while a scene is recorded)."""
        where = "bottom" if where is None else where
        if where == self.lower_where:
            return
        self.lower_where = where
        self.keep("lower_at", f"window.__phvLowerAt = {json.dumps(where)};")
        self._draw("lower third", "([w, a]) => window.__phv && __phv.lowerAt(w, a)", where)

    def keep(self, name: str, script: str):
        """`script` run on every page from now on, in place of the one kept under `name` before (Playwright runs
        several in no set order, so only the latest is kept)."""
        old = self._kept.pop(name, None)
        for each in old[1] if old else []:
            try:
                each.close()
            except Exception as e:  # noqa: BLE001 (gone with its page or context: nothing left to take back)
                self.log(f"[{name}] the script before was not taken back ({type(e).__name__})")
        panes = self.panes[:1] if name in ONE_PANE else self.panes
        self._kept[name] = (script, [p.ctx.add_init_script(script=script) for p in panes])

    def _draw(self, what: str, js: str, value, panes: list | None = None):
        animate = self._frames is not None and not self.fast
        for p in panes or self.panes:
            try:
                p.page.evaluate(js, [value, animate])
            except Exception as e:  # noqa: BLE001 (a page between documents: the next one draws it from its init script)
                self.log(f"[{what}] not drawn on this page ({type(e).__name__}); the next page draws it")

    def card(self, name: str, title: str, lines: list, durations: list[float], gaps: list[float],
             lead: float = 0.8, tail: float = 1.2) -> Shot:
        return self.cards(name, [(title, lines)], {}, durations, gaps, lead=lead, tail=tail)

    def cards(self, name: str, cards: list[tuple[str, list]], at: dict[int, int], durations: list[float],
              gaps: list[float], lead: float = 0.8, tail: float = 1.2) -> Shot:
        """One card scene of several cards: at {sentence (1-based): card (from 0)} says when each one shows."""
        self.show(name, cards_html(cards, self.theme))
        steps = {k: ([lambda c=c: self.page.evaluate(SHOW_CARD, c)], []) for k, c in at.items()}
        return self.scene(name, durations, gaps, steps, lead=lead, tail=tail, run=lambda act: act())

    def scene(self, name: str, durations: list[float], gaps: list[float], steps: dict, lead: float = 0.6,
              tail: float = 1.0, run=None) -> Shot:
        """Record one scene. steps: {sentence (1-based): (during, after)} lists of actions, done by `run`."""
        shot = self.current = Shot()
        self._start(name)
        nxt = lead
        for k, dur in enumerate(durations, 1):
            self.until(nxt)
            start = self.now()
            shot.marks.append(start)
            self.sentence = k
            during, after = steps.get(k, ([], []))
            for act in during:
                run(act)
            took = self.now() - start
            self.until(start + dur)
            then = self.now()
            for act in after:
                run(act)
            shot.busy.append((round(took, 3), round(self.now() - then, 3)))
            gap = gaps[k - 1] if k - 1 < len(gaps) else 0.0
            nxt = max(start + dur + gap, self.now() + GAP)
        self.sentence = "end"
        then = self.now()
        for act in steps.get("end", ([], []))[0]:
            run(act)
        shot.end = round(self.now() - then, 3)
        self.until(max(nxt, self.now()) + tail)
        shot.seconds = self.now()
        shot.frames = self._stop()
        self.current = self.sentence = None
        return shot

    # ------------------------------------------------------------------ the timeline (pipeline/pace.py)
    def timed(self, name: str, plan, steps: dict, run, ahead: float = 0.0) -> Shot:
        """Record one scene against its timeline, plan (a pace.Plan): steps {sentence (1-based): (during, after)}, and
        "end", done by `run`. Sentence k's steps start as soon as its slot has opened (the plan's distance from the
        sentence before has passed since that one started), or when the steps before are done, whichever is later;
        its `after` steps once its voice has had its time. A quick page records each stretch as long as its slot
        (the conform plays it as it was); a slow one, longer (the conform speeds that stretch up, or cuts it). The
        voice never waits for the screen.

        `ahead`: a sentence's `during` steps start this many seconds before its slot opens (the close's lines, so a
        line's fade is up as its words are said: pace.REVEAL_AHEAD). Its mark, where its voice goes, stays at the
        slot's opening; steps still running then run on into its voice, as they would without it."""
        shot = self.current = Shot()
        self.timing, self._up = True, {}
        self._start(name)
        starts = plan.starts
        try:
            for k in range(len(starts)):
                due = starts[0] if k == 0 else shot.marks[-1] + starts[k] - starts[k - 1]
                during, after = steps.get(k + 1, ([], []))
                self.until(due - (ahead if during else 0.0))
                began = self.now()  # `ahead` before the slot opens, or later when the steps before ran on
                start = max(due, began)
                shot.marks.append(start)
                self.sentence = k + 1
                for act in during:
                    run(act)
                took = self.now() - began
                self.until(start + plan.spoken(k))
                then = self.now()
                shot.afters.append(then if after else None)
                for act in after:
                    run(act)
                shot.busy.append((round(took, 3), round(self.now() - then, 3)))
            self.sentence = "end"
            then = self.now()
            for act in steps.get("end", ([], []))[0]:
                run(act)
            shot.end = round(self.now() - then, 3)
            self.until((shot.marks[-1] + plan.seconds - starts[-1]) if starts else plan.seconds)
            self.ready()  # whatever is still up has had its reading time
        finally:
            self.timing = False
        shot.seconds = self.now()
        shot.frames = self._stop()
        self.current = self.sentence = None
        self._up = {}
        return shot

    def showing(self, key: str, text: str):
        """Words just put up to read: a callout ("box:N"), the lower third ("lower") or a card over the page
        ("cover"). They stay up at least their reading time (pace.read_time) on the recording's clock (ready() waits
        for it before they come down), and the conform plays that time as it was: never sped up, never cut."""
        if not self.timing or self.fast or self.current is None:
            return
        if self._cutting is not None:  # off camera: counted from the cut's end
            self._cutting.append((key, text))
            return
        if self._frames is None:
            return
        t = self.now()
        read = P.read_time(len(re.findall(r"[\w'%-]+", text or "")), self.pace)
        self._up[key] = t + read
        self.current.protect.append((round(t, 3), round(t + read, 3)))
        self.current.events.append((round(t, 3), "up", key))

    def ready(self, keys=None):
        """Before words come down: wait until each has been up its reading time. keys: a list; "page" (every callout
        and a card over the page: they go with it, when it is left); None: all."""
        if not self._up or self.current is None:
            return
        if keys is None:
            keys = list(self._up)
        elif keys == "page":
            keys = [k for k in self._up if k.startswith("box:") or k == "cover"]
        else:
            keys = [k for k in keys if k in self._up]
        if not keys:
            return
        if self._frames is not None:  # inside a cut, off camera: they go at the cut, which was waited for before it
            self.until(max(self._up[k] for k in keys))
        for k in keys:
            del self._up[k]
            self.current.events.append((round(self.now(), 3), "down", k))

    def up(self, prefix: str = "") -> list[str]:
        """What is up to read now, of the keys starting `prefix`."""
        return [k for k in self._up if k.startswith(prefix)]

    def abort(self) -> Shot:
        """The scene being recorded, stopped where it is (a rehearsal goes on to the next scene): what it has."""
        shot = self.current or Shot()
        if self._frames is not None:
            shot.seconds = self.now()
            shot.frames = self._stop()
        self.current = self.sentence = None
        self.timing, self._up = False, {}
        return shot
