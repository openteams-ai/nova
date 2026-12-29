"""Draws the pages of the lessons (``nova/learn.py``): every page Nova shows while a lesson is done in an invented organization.

    python scripts/lessons/record.py                      every lesson, drawn again: after a change to a page they show
    python scripts/lessons/record.py find-your-way        this one
    python scripts/lessons/record.py --walk find-your-way done anew in headless Chrome, after its steps changed or a page asks
                                                          Nova for something else than it did

A walk does the lesson as a person would, with what the player finds and presses things with (``lesson_player.HANDS_JS``), and notes
what the browser asked Nova for. Drawing asks for the same again, in the order it was asked, with no browser, and keeps the answers;
``tests/test_lessons.py`` does that too, and compares. The organization is made for each lesson in a new database (``NOVA_DATABASE``,
or the tests' own MongoDB), which is dropped after; its clock stands still, and its ids are the same each time.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import itertools
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts" / "lessons")]

from nova import clock, ids, learn, remarks  # noqa: E402
from nova.hub import Hub  # noqa: E402
from nova.pack import MODULES_DIR  # noqa: E402
from nova.web.lesson_player import HANDS_JS  # noqa: E402
from nova.web.server import App, make_handler  # noqa: E402

NOW = datetime(2026, 10, 5, 13, 0, tzinfo=timezone.utc)   # a Monday morning, 9:00 in the invented organizations
TESTS_MONGO = "mongodb://127.0.0.1:27118/?replicaSet=rs0&directConnection=true"
WIDE = (1440, 900)   # a window that shows it all: the sidebar in words, and the tree
ID = re.compile(r"(?<![0-9a-f])[0-9a-f]{20}(?![0-9a-f])")
SPLIT = re.compile(r"(?<=>)(?=<(?:a|article|button|details|dialog|div|fieldset|footer|form|h\d|header|input|label|li|main|nav|ol|"
                   r"option|p|section|select|table|textarea|tr|ul)\b)")
# asked by a page that stays open, now and then: not part of the lesson, and never answered in it
NOW_AND_THEN = re.compile(r"/api/me/alive\b|/search/suggest\b|/static/")


def every() -> list[learn.Lesson]:
    """Every lesson of this repository, with its pages or not yet."""
    out = []
    for folder, module in [(learn.HERE, ""), *((p, p.parent.name) for p in sorted(MODULES_DIR.glob(f"*/{learn.FOLDER}")))]:
        out += [learn._read(f, module, f.stat().st_mtime_ns) for f in sorted(folder.glob("*.json"))]
    return out


# ------------------------------------------------------------------------------------------------ the invented organization
@contextlib.contextmanager
def standing_still():
    """The clock at ``NOW``, and ids that are the same each time."""
    real, new, count = clock.real, ids.new, itertools.count(1)
    clock.real, ids.new = lambda: NOW, lambda prefix="": f"{prefix}{next(count):020x}"
    try:
        yield
    finally:
        clock.real, ids.new = real, new


def organization(it: learn.Lesson) -> tuple[Hub, dict]:
    """A new organization as the lesson starts (``core.py``, or the module's own file beside it), and its records by name."""
    world = importlib.import_module(it.module or "core")
    hub = Hub(None, pack=str(world.PACK))
    return hub, world.build(hub, it.id.rpartition(".")[2])


class Names:
    """Ids that say nothing: a record of the invented organization has one made of its name there, whatever was made before it, and
    any other id one made of where it was first seen."""
    def __init__(self, made: dict):
        self.kept = {rid: self._made_of(name) for name, rid in made.items()}
        self.place = ""

    @staticmethod
    def _made_of(words: str) -> str:
        return hashlib.sha256(words.encode()).hexdigest()[:20]

    def keep(self, text: str) -> str:
        return ID.sub(lambda m: self.kept.setdefault(m[0], self._made_of(f"{self.place}, {len(self.kept)}")), text)

    def real(self, text: str) -> str:
        back = {k: r for r, k in self.kept.items()}
        return ID.sub(lambda m: back.get(m[0], m[0]), text)


# ------------------------------------------------------------------------------------------------ what is kept of an answer
def without_scripts(page: str) -> str:
    """The page without what would run or load: its scripts (but data), its styles' and its icon's links. The frame has Nova's own."""
    page = re.sub(r'<script(?![^>]*type="application/json")[^>]*>.*?</script>', "", page, flags=re.S | re.I)
    return re.sub(r"<(?:link|meta)\b[^>]*>", "", page, flags=re.I)


def ask(app: App, it: learn.Lesson, names: Names, step: int, method: str, path: str, dialog: bool, body: str, page: bool) -> list[dict]:
    """Nova asked for one thing, as the kept entries: with the page it leads to, when it leads to one."""
    headers = {"cookie": f"nova_as={it.who}", "host": "nova", "sec-fetch-site": "same-origin"}
    if dialog:
        headers["x-modal"] = "1"
    if body:
        headers["content-type"] = "application/json" if body.startswith("{") else "application/x-www-form-urlencoded"
    names.place = f"{step} {method} {path}"
    status, got, sent = app.handle(method, names.real(path), headers, names.real(body).encode())
    kind, text = got.get("Content-Type", ""), sent.decode()
    out = {"step": step, "method": method, "path": path, **({"dialog": True} if dialog else {}), **({"body": body} if body else {}),
           "status": status}
    if status == 303:
        to = names.keep(got["Location"])
        return [{**out, "sent": True}, *ask(app, it, names, step, "GET", to.partition("#")[0], False, "", True)]
    if status >= 400:
        raise SystemExit(f"{it.id}: {method} {path} was answered {status}: {without_scripts(text)[-600:]}")
    if "html" in kind:
        text = without_scripts(text)
        if dialog and (main := re.search(r"<main\b.*</main>", text, re.S)):   # a dialog takes only this of a page
            text = main[0]
    if page:
        out.update(page=True, at=path)
    headers = {k: names.keep(v) for k, v in got.items() if k in ("Content-Type", "X-Redirect")}
    lines = [part for line in names.keep(text).splitlines(keepends=True) for part in SPLIT.split(line)]
    return [{**out, **({"headers": headers} if headers and not page else {}), **({"lines": lines} if lines else {})}]


def drawn(it: learn.Lesson, asked: list[dict]) -> dict:
    """The lesson's pages as Nova draws them now, for what the browser asked for (``asked``: kept entries, or a walk's)."""
    with standing_still():
        hub, made = organization(it)
        app, names, out = App(hub, dev=True), Names(made), []
        for a in asked:
            if not (out and out[-1].get("page") and a.get("page") and a["step"] == out[-1]["step"]):  # it came with the one before
                out += ask(app, it, names, a["step"], a["method"], a["path"], bool(a.get("dialog")), a.get("body", ""), bool(a.get("page")))
        return {"remark": "Made by scripts/lessons/record.py: never edited by hand.", "lesson": it.written(), "asked": out}


# ------------------------------------------------------------------------------------------------ a walk
def walked(it: learn.Lesson) -> list[dict]:
    """The lesson done in headless Chrome, and what the browser asked for at each step."""
    sys.path.append(str(ROOT / "tests"))
    from chrome_helper import chrome_tab
    from live_page import _serving
    with standing_still():
        hub, made = organization(it)
        app, names, asked, at, last = App(hub, dev=True), Names(made), [], [0], [0.0]
        answer = app.handle

        def noted(method, path, headers, body, **kw):
            low = {k.lower(): v for k, v in headers.items()}
            keep = not NOW_AND_THEN.match(path) and low.get("sec-fetch-dest") in ("document", "empty")
            entry = {"step": at[0], "method": method, "path": path, "dialog": bool(low.get("x-modal")), "body": body.decode(),
                     "page": low.get("sec-fetch-dest") == "document"}
            got = answer(method, path, headers, body, **kw)
            if keep:
                last[0] = time.monotonic()
                names.place = f"{at[0]} {method} {names.keep(path)}"
                entry["path"], entry["body"] = names.keep(path), names.keep(entry["body"])
                names.keep("".join(v for k, v in got[1].items() if k in ("Location", "X-Redirect")))
                names.keep(got[2].decode() if "text" in got[1].get("Content-Type", "") or "json" in got[1].get("Content-Type", "") else "")
                asked.append(entry)
            return got
        app.handle = noted
        with _serving(make_handler(app)) as url:
            with chrome_tab(url + "/", cookie=("nova_as", it.who), window=WIDE) as (_chrome, _tab, run):
                for n, step in enumerate(it.steps):
                    while time.monotonic() - last[0] < 0.7:   # the page has asked for all it asks for by itself
                        time.sleep(0.1)
                    run(HANDS_JS.replace("var NovaHands", "window.NovaHands"))
                    where = json.dumps({k: step.get(k) for k in ("do", "at", "text")})
                    if step.get("if_shown") or not step.get("at"):
                        continue
                    at[0] = n
                    if not run(f"""(async () => {{ const s = {where}, end = Date.now() + 5000; let el;
                            while (!(el = NovaHands.find(s.at)) && Date.now() < end) await new Promise((r) => setTimeout(r, 50));
                            if (el) NovaHands.act(s, el, true); return !!el; }})()"""):
                        raise SystemExit(f"{it.id}, step {n + 1}: not on the page: {json.dumps(step['at'])}, at {run('location.href')}: "
                                         + run("document.body.innerText")[:1500])
                    time.sleep(0.4 + 0.08 * len(step.get("text", "")))
                    last[0] = max(last[0], time.monotonic() - 0.4)
    # a redirect is followed by Nova's own answer when the pages are drawn (``ask``)
    out = []
    for a in asked:
        if out and out[-1]["method"] == "POST" and out[-1]["page"] and a["page"]:
            continue
        out.append(a)
    return out


# ------------------------------------------------------------------------------------------------ the command
def main() -> None:
    ap = argparse.ArgumentParser(description="Draws the pages of the lessons again.")
    ap.add_argument("lesson", nargs="*", help="which; every one without")
    ap.add_argument("--walk", action="store_true", help="do them in headless Chrome first")
    args = ap.parse_args()
    os.environ.setdefault("NOVA_DATABASE", TESTS_MONGO)
    os.environ.pop("NOVA_DATABASE_NAME", None)   # a new one each time, dropped below
    os.environ.setdefault("NOVA_SECRET", "lessons")
    known = {x.id: x for x in every()}
    if wrong := sorted(set(args.lesson) - set(known)):
        ap.error(f"no lesson {', '.join(wrong)}: there are {', '.join(known)}")
    opened, make = [], globals()["organization"]

    def noting(it):
        got = make(it)
        opened.append(got[0])
        return got
    globals()["organization"] = noting
    for lid in args.lesson or known:
        it = known[lid]
        try:
            asked = walked(it) if args.walk or not it.pages_file.is_file() else it.kept()["asked"]
            text = remarks.dumps(drawn(it, asked))
        finally:
            while opened:
                hub = opened.pop()
                hub.db.client.drop_database(hub.db.name)
        same = it.pages_file.is_file() and it.pages_file.read_text() == text
        it.pages_file.parent.mkdir(exist_ok=True)
        it.pages_file.write_text(text)
        print(f"{lid}: {'as it was' if same else 'drawn'}")


if __name__ == "__main__":
    main()
