"""Stills (and a short clip) of the closing panel, pipeline/closing.py, before anything is recorded.

    <video-venv>/bin/python marketing/videos/closing_preview.py [--no-video] [--cta TEXT]

Writes to out/v3/cards-preview/ (and nothing else there is touched):

    closing-nova.html               the page
    closing-nova-t<s>.png           at 0.5, 1.5, 3, 5 and 8 s, the steps revealed in turn about a second apart
    closing-nova-strip.png          those five side by side
    closing-nova-all.png            a fresh page, everything shown at once (reveal(1e9)), at 8 s: the same picture
    closing-nova-long.png           a two-line title, three long beats and a call to action, everything shown, at 8 s
    closing-nova-seam-*.png         each loop alone, at a time and one period later: the pairs must be the same picture
    closing-nova.mp4                unless --no-video: eight seconds at 30 frames a second

The page's clock is held: every animation is paused and set to the time wanted before each still, and a step's
fades are timed from when reveal() was called on that clock. So a still is the frame the recording would hold at
that moment, whatever the machine's speed. Each still is measured with the page's audit(); a line marked [!] says
what to look at, and the exit status is then 1.

No hub, no GPU, nothing recorded.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

VIDEOS = Path(__file__).resolve().parent
sys.path.insert(0, str(VIDEOS))
from pipeline import closing as C  # noqa: E402

OUT = VIDEOS / "out" / "v3" / "cards-preview"
LIBS = Path.home() / ".cache" / "practicehub-video" / "chromelibs" / "lib"
STILLS = [0.5, 1.4, 1.5, 3, 5, 8]
FPS, SECONDS = 30, 8
NAME = "closing-nova"
LONG = {"title": f"{C.NAME} Organization Platform",
        "beats": ["Agents draft every return and reconciliation.", "People review, decide and sign.",
                  f"{C.NAME} files, follows up and keeps the record."],
        "cta": "Book a walkthrough at nova.example: thirty minutes, your own workflows."}

# The page's clock, held. Every animation the page has made is paused and set to `t`; one made by a reveal() is
# timed from the clock's time when that was called (__clock.at), the rest from the page's opening.
CLOCK = """
() => {
  window.__clock = {at: 0, from: new Map()};
  window.__seek = function (t) {
    var c = window.__clock;
    document.getAnimations().forEach(function (a) {
      if (!c.from.has(a)) c.from.set(a, a instanceof CSSTransition ? c.at : 0);
      a.pause();
      a.currentTime = Math.max(0, (t - c.from.get(a)) * 1000);
    });
  };
  window.__reveal = function (n, t) {
    window.__clock.at = t;
    var ms = window.reveal(n);
    window.__seek(t);
    return ms;
  };
  window.__seek(0);
}
"""

# what moves, and what to hide to see one loop alone
ALONE = {
    "breath": ".content,.stars,.shell,.gather,.point,.flash,.bloom{display:none}",
    "twinkle": ".content,.nova{display:none}",
}


def shot(page, path=None) -> bytes:
    """A screenshot once the page has settled: taken again until two in a row are the same picture (a filter or a
    mask can paint a frame late after a long seek)."""
    last = page.screenshot()
    for _ in range(6):
        now = page.screenshot()
        if now == last:
            break
        last = now
    if path:
        Path(path).write_bytes(last)
    return last


def reveals(steps: int) -> list[tuple[float, int]]:
    """(the clock's time, step): the steps in turn, a second or a little less apart, from 0.7 s."""
    return [(round(0.7 + 0.9 * (k - 1), 2), k) for k in range(1, steps + 1)]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--no-video", action="store_true", help="the stills only")
    ap.add_argument("--cta", default="", help="a call to action to show (none: its line is kept blank)")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--theme", default="dark", choices=C.T.THEMES, help="the look to draw in (pipeline/themes.py)")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright
    import imageio_ffmpeg
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    spec = {"cta": a.cta} if a.cta else {}
    a.out.mkdir(parents=True, exist_ok=True)
    page_file = a.out / f"{NAME}.html"
    page_file.write_text(C.html(spec, a.theme))
    long_file = Path(tempfile.mkdtemp(prefix="closing-long-")) / "long.html"
    long_file.write_text(C.html(LONG, a.theme))
    marked = []

    env = None
    if LIBS.is_dir():
        have = os.environ.get("LD_LIBRARY_PATH", "")
        env = dict(os.environ, LD_LIBRARY_PATH=f"{LIBS}:{have}" if have else str(LIBS))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--hide-scrollbars", "--force-color-profile=srgb"], env=env)
        ctx = browser.new_context(viewport={"width": C.W, "height": C.H}, device_scale_factor=1,
                                  reduced_motion="no-preference")

        def opened(file=page_file, style=""):
            page = ctx.new_page()
            page.goto(file.as_uri())
            if style:
                page.add_style_tag(content=style)
            page.evaluate(CLOCK)
            return page

        def audit(page, when):
            m = page.evaluate("() => window.audit()")
            if m["smallest"] and m["smallest"] < C.SMALLEST:
                marked.append(f"{when}: type at {m['smallest']} px")
            if m["outside"]:
                marked.append(f"{when}: outside the margin: {'; '.join(m['outside'])}")
            if m["lowest"] > C.CAPTIONS - 100:
                marked.append(f"{when}: words down to y = {m['lowest']}")
            if m["nova"]["bottom"] > C.CAPTIONS:
                marked.append(f"{when}: the nova down to y = {m['nova']['bottom']}")
            if m["right"] > C.NOVA_X - C.SHELL_TO - 10:
                marked.append(f"{when}: the words reach x = {m['right']}, into the nova's shell")
            return m

        def run(times, shoot, file=page_file):
            """The page from its opening, the steps revealed in turn, shoot(page, t) at each of `times`."""
            page = opened(file)
            steps = page.evaluate("() => window.STEPS")
            due = reveals(steps)
            for t in times:
                while due and due[0][0] <= t + 1e-9:
                    at, k = due.pop(0)
                    page.evaluate("([n, t]) => window.__reveal(n, t)", [k, at])
                    again = page.evaluate("([n, t]) => window.reveal(n) + window.reveal(n - 1) + window.reveal(0)",
                                          [k, at])
                    if again:
                        marked.append(f"step {k}: reveal() changed something when called again")
                page.evaluate("t => window.__seek(t)", t)
                shoot(page, t)
            page.close()
            return steps

        # the stills, the steps in turn
        def still(page, t):
            name = f"{NAME}-t{t:g}.png"
            shot(page, a.out / name)
            m = audit(page, f"{t:g} s")
            print(f"{name}: step {m['step']} of {m['steps']}, shell r {m['shell']['r']:.0f} px at "
                  f"{m['shell']['opacity']:.2f}, words to x {m['right']}, y {m['lowest']}")
        steps = run(STILLS, still)
        subprocess.run([ffmpeg, "-y", "-loglevel", "error"]
                       + sum((["-i", str(a.out / f"{NAME}-t{t:g}.png")] for t in STILLS), [])
                       + ["-filter_complex", "".join(f"[{i}]scale=640:-1[s{i}];" for i in range(len(STILLS)))
                          + "".join(f"[s{i}]" for i in range(len(STILLS))) + f"hstack={len(STILLS)}",
                          str(a.out / f"{NAME}-strip.png")], check=True)

        # the flash is over, and the motion slow, by the time the coordinator asked
        page = opened()
        lit = []
        for t in (2.5, 2.6):
            page.evaluate("t => window.__seek(t)", t)
            lit.append(page.evaluate("() => ['.gather','.point','.flash','.bloom'].map(s => "
                                     "+getComputedStyle(document.querySelector(s)).opacity)"))
        r = []
        for t in (3, 3.1, 5, 5.1, 8, 8.1, 14, 20):
            page.evaluate("t => window.__seek(t)", t)
            r.append(page.evaluate("() => parseFloat(getComputedStyle(document.querySelector('.shell .edge')).r)"))
        page.close()
        print(f"flash, bloom, gather, point at 2.5 s: {lit[0]}; at 2.6 s: {lit[1]}")
        print(f"shell spreads {10 * (r[1] - r[0]):.0f} px/s at 3 s, {10 * (r[3] - r[2]):.0f} at 5 s, "
              f"{10 * (r[5] - r[4]):.0f} at 8 s; r {r[6]:.1f} at 14 s, {r[7]:.1f} at 20 s")
        if max(lit[1]) > 0.004:
            marked.append(f"the flash is still lit at 2.6 s: {lit[1]}")

        # everything at once, on a fresh page: at the last still's time, the same picture
        page = opened()
        page.evaluate("() => window.__reveal(1e9, 0)")
        page.evaluate("t => window.__seek(t)", STILLS[-1])
        picture = shot(page, a.out / f"{NAME}-all.png")
        m = audit(page, "all")
        print(f"{NAME}-all.png: step {m['step']} of {m['steps']}, type from {m['smallest']} px, scale {m['scale']}, "
              f"nova x {m['nova']['left']}-{m['nova']['right']}, y {m['nova']['top']}-{m['nova']['bottom']}")
        same = picture == (a.out / f"{NAME}-t{STILLS[-1]:g}.png").read_bytes()
        print(f"reveal(1e9) on a fresh page at {STILLS[-1]:g} s: {'the same picture' if same else 'DIFFERENT'}")
        if not same:
            marked.append(f"reveal(1e9) on a fresh page is not, at {STILLS[-1]:g} s, the steps' picture")
        page.close()

        # a long title (two lines), long beats and a call to action: everything shown, at 8 s
        page = opened(long_file)
        page.evaluate("() => window.__reveal(1e9, 0)")
        page.evaluate("t => window.__seek(t)", 8)
        shot(page, a.out / f"{NAME}-long.png")
        m = audit(page, "long")
        lines = page.evaluate("() => Math.round(document.querySelector('h1').getBoundingClientRect().height / "
                              "parseFloat(getComputedStyle(document.querySelector('h1')).lineHeight))")
        print(f"{NAME}-long.png: title in {lines} lines, type from {m['smallest']} px, scale {m['scale']}, "
              f"words to x {m['right']}, y {m['lowest']}")
        page.close()

        # the seams: each loop alone, everything shown and the shell spread, at a time and one period later
        periods = C.loops()
        for key, style in ALONE.items():
            period = max(v for k, v in periods.items() if k.startswith("nebula" if key == "breath" else "twinkle"))
            page = opened(style=style)
            page.evaluate("() => window.__reveal(1e9, 0)")
            shots = []
            for t in (20.0, 20.0 + period):
                page.evaluate("t => window.__seek(t)", t)
                shots.append(shot(page, a.out / f"{NAME}-seam-{key}-{t:g}.png"))
            page.evaluate("t => window.__seek(t)", 20.0 + period / 4)
            moved = shot(page) != shots[0]
            print(f"seam, {key}: {period:g} s apart, {'the same picture' if shots[0] == shots[1] else 'DIFFERENT'}"
                  f"{'' if moved else ' (but nothing moved a quarter period on)'}")
            if shots[0] != shots[1] or not moved:
                marked.append(f"the {key} loop is not seamless (or does not move)")
            page.close()
        # and the whole page, a common period apart
        page = opened()
        page.evaluate("() => window.__reveal(1e9, 0)")
        whole = 2 * C.BREATH
        shots = []
        for t in (20.0, 20.0 + whole):
            page.evaluate("t => window.__seek(t)", t)
            shots.append(shot(page))
        print(f"the whole page, {whole:g} s apart: {'the same picture' if shots[0] == shots[1] else 'DIFFERENT'}")
        if shots[0] != shots[1]:
            marked.append("the whole page is not the same picture a breath apart")
        page.close()

        if not a.no_video:
            frames = Path(tempfile.mkdtemp(prefix="closing-frames-"))
            times = [i / FPS for i in range(FPS * SECONDS)]
            run(times, lambda page, t: shot(page, frames / f"{round(t * FPS):04d}.png"))
            video = a.out / f"{NAME}.mp4"
            subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-framerate", str(FPS), "-i",
                            str(frames / "%04d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16",
                            "-preset", "slow", str(video)], check=True)
            shutil.rmtree(frames)
            print(f"{video.name}: {SECONDS} s at {FPS} frames a second")
        browser.close()
    shutil.rmtree(long_file.parent)

    print(f"{steps} steps; plan for the spoken close (4 sentences): {C.plan(spec, 4)}")
    for what, secs in C.loops().items():
        print(f"loop, {what}: {secs:g} s")
    for note in dict.fromkeys(marked):
        print(f"[!] {note}")
    return 1 if marked else 0


if __name__ == "__main__":
    sys.exit(main())
