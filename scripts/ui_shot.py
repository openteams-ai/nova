"""Screenshots of a scratch Nova (scripts/ui-instance.sh), signed in as a member, to look at a UI change.

    <python with playwright> scripts/ui_shot.py --base http://127.0.0.1:<port> <member> <out-dir> <path> [<path> ...]
        [--width 1280] [--height 800] [--dark] [--full] [--wait 1500]

Each path (/, /board, /records/Document/<id>, ...) is saved as <out-dir>/<member>__<path>-<width>[-dark].png, and the
page's console errors, failed requests and answers of 400 or more are printed under it. --full takes the whole page,
not only the first screen; --dark asks for the dark colour scheme. Collabora frames take a few seconds: --wait 5000.

To click through a flow, import `session` and drive the page it gives:

    sys.path.insert(0, "scripts"); from ui_shot import session
    with session("priya", base="http://127.0.0.1:8320") as (page, problems):
        page.goto(...); page.click(...)

Chromium's missing system libraries are read from NOVA_TEST_CHROME_LIBS when it is set (the tests use the same
variable), else from ~/.cache/practicehub-video/chromelibs/lib when that is there.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import sync_playwright


def _env() -> dict:
    libs = os.environ.get("NOVA_TEST_CHROME_LIBS") or str(Path.home() / ".cache/practicehub-video/chromelibs/lib")
    if not Path(libs).is_dir():
        return dict(os.environ)
    have = os.environ.get("LD_LIBRARY_PATH", "")
    return dict(os.environ, LD_LIBRARY_PATH=f"{libs}:{have}" if have else libs)


@contextmanager
def session(member: str, base: str, width: int = 1280, height: int = 800, dark: bool = False):
    """A Chromium page signed in as `member` (the dev sign-in); yields (page, problems)."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(env=_env())
        ctx = browser.new_context(viewport={"width": width, "height": height},
                                  color_scheme="dark" if dark else "light")
        page = ctx.new_page()
        problems: list[str] = []
        page.on("console", lambda m: problems.append(f"console {m.type}: {m.text}")
                if m.type in ("error", "warning") else None)
        page.on("requestfailed", lambda r: problems.append(f"failed: {r.url} {r.failure}"))
        page.on("response", lambda r: problems.append(f"HTTP {r.status}: {r.url}") if r.status >= 400 else None)
        page.goto(f"{base}/login?as={member}")
        try:
            yield page, problems
        finally:
            browser.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--base", required=True, help="the scratch Nova's address, e.g. http://127.0.0.1:8320")
    ap.add_argument("member")
    ap.add_argument("out")
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=800)
    ap.add_argument("--dark", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--wait", type=int, default=1500, help="ms to wait after the page loads")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    base = a.base.rstrip("/")
    with session(a.member, base, a.width, a.height, a.dark) as (page, problems):
        for p in a.paths:
            problems.clear()
            page.goto(base + p, wait_until="networkidle")
            page.wait_for_timeout(a.wait)
            slug = re.sub(r"[^A-Za-z0-9]+", "-", p).strip("-") or "home"
            name = f"{a.member}__{slug}-{a.width}{'-dark' if a.dark else ''}.png"
            page.screenshot(path=str(out / name), full_page=a.full)
            print(out / name, "|", page.title())
            for x in problems:
                print("   ", x)
    return 0


if __name__ == "__main__":
    sys.exit(main())
