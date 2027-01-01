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
import base64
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
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts" / "lessons")]

from nova import clock, ids, learn, remarks  # noqa: E402
from nova.hub import Hub  # noqa: E402
from nova.pack import MODULES_DIR  # noqa: E402
from nova.web import records_pages, view_live  # noqa: E402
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
    """Every lesson of this repository, with its pages or not yet, drafts too."""
    out = []
    for folder, module in [(learn.HERE, ""), *((p, p.parent.name) for p in sorted(MODULES_DIR.glob(f"*/{learn.FOLDER}")))]:
        out += [learn._read(f, module, f.stat().st_mtime_ns) for f in sorted(folder.glob("*.json"))]
    return out


# ------------------------------------------------------------------------------------------------ the invented organization
@contextlib.contextmanager
def standing_still():
    """The clock at ``NOW``, and ids that are the same each time: of what is made, and of the fields of a form."""
    count = itertools.count(1)
    with mock.patch.object(clock, "real", lambda: NOW), mock.patch.object(records_pages, "_IDS", itertools.count(1)), \
            mock.patch.object(view_live, "_KEY", b"lessons"), \
            mock.patch.object(ids, "new", lambda prefix="": f"{prefix}{next(count):020x}"):
        yield


def world_of(it: learn.Lesson):
    """The file that makes the lesson's organization: ``core.py``, ``setup.py`` for the core's lessons of that part, or a module's own
    beside them."""
    return importlib.import_module(it.module or ("setup" if it.part[:1] == ("setup",) else "core"))


def organization(it: learn.Lesson) -> tuple[Hub, dict]:
    """A new organization as the lesson starts, and its records by name."""
    world = world_of(it)
    hub = Hub(None, pack=str(world.PACK))
    made = world.build(hub, it.id.rpartition(".")[2])
    offered = [x.id for x in every() if x.offer]   # a lesson's pages show no "Learn this": whoever takes it is taking one
    for member in hub.members("person"):
        for lid in offered:
            learn.put_away(hub, member, lid)
    return hub, made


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
    """The page without what would run or load: its scripts (but data), its handlers, its styles' and its icon's links. The frame has
    Nova's own."""
    page = re.sub(r'<script(?![^>]*type="application/json")[^>]*>.*?</script>', "", page, flags=re.S | re.I)
    page = re.sub(r"<[a-zA-Z][^<>]*>", lambda tag: re.sub(r'\son[a-z]+="[^"]*"', "", tag[0]), page)
    return re.sub(r"<(?:link|meta)\b[^>]*>", "", page, flags=re.I)


def sent_as(body: bytes, kind: str) -> dict:
    """What a form sent, as it is kept: ``body``, or for one with a file ``form``, its fields in order and of a file its name."""
    if not kind.startswith("multipart/"):
        return {"body": body.decode()} if body else {}
    fields = []
    for part in body.split(b"--" + kind.partition("boundary=")[2].encode())[1:-1]:
        head, _, value = part[2:-2].partition(b"\r\n\r\n")
        name, file = (re.search(rf'\b{k}="([^"]*)"', head.decode()) for k in ("name", "filename"))
        fields.append([name[1], {"file": file[1]} if file else value.decode()])
    return {"form": fields}


def to_send(it: learn.Lesson, a: dict, names: Names) -> tuple[str, bytes]:
    """The other way: the content type and the bytes. A file is one of the invented organization's (``FILES``)."""
    if "form" not in a:
        body = names.real(a.get("body", ""))
        return "application/json" if body.startswith("{") else "application/x-www-form-urlencoded", body.encode()
    out = b""
    for name, value in a["form"]:
        file = f'; filename="{value["file"]}"' if isinstance(value, dict) else ""
        data = world_of(it).FILES.get(value["file"], b"") if file else names.real(value).encode()
        out += f'--lesson\r\nContent-Disposition: form-data; name="{name}"{file}\r\n\r\n'.encode() + data + b"\r\n"
    return "multipart/form-data; boundary=lesson", out + b"--lesson--\r\n"


def ask(app: App, it: learn.Lesson, names: Names, a: dict) -> list[dict]:
    """Nova asked for one thing (``a``, a kept entry), as the entries to keep: with the page it leads to, when it leads to one."""
    a = {k: a[k] for k in ("step", "method", "path", "dialog", "body", "form", "page") if a.get(k) or k == "step"}
    kind, body = to_send(it, a, names)
    headers = {"cookie": f"nova_as={it.who}", "host": "nova", "sec-fetch-site": "same-origin", **({"content-type": kind} if body else {}),
               **({"x-modal": "1"} if a.get("dialog") else {})}
    names.place = f"{a['step']} {a['method']} {a['path']}"
    status, got, sent = app.handle(a["method"], names.real(a["path"]), headers, body)
    text = sent.decode()
    if status == 303:
        page = {"step": a["step"], "method": "GET", "path": names.keep(got["Location"]).partition("#")[0], "page": True}
        return [{k: v for k, v in a.items() if k != "page"} | {"status": status, "sent": True}, *ask(app, it, names, page)]
    if status >= 400:
        raise SystemExit(f"{it.id}: {a['method']} {a['path']} was answered {status}: {without_scripts(text)[-600:]}")
    if "html" in got.get("Content-Type", ""):
        text = without_scripts(text)
        if a.get("dialog") and (main := re.search(r"<main\b.*</main>", text, re.S)):   # a dialog takes only this of a page
            text = main[0]
    told = {} if a.get("page") else {k: names.keep(v) for k, v in got.items() if k in ("Content-Type", "X-Redirect")}
    lines = [part for line in names.keep(text).splitlines(keepends=True) for part in SPLIT.split(line)]
    return [{**a, "status": status, **({"headers": told} if told else {}), **({"lines": lines} if lines else {})}]


def drawn(it: learn.Lesson, asked: list[dict]) -> dict:
    """The lesson's pages as Nova draws them now, for what the browser asked for (``asked``: kept entries, or a walk's)."""
    with standing_still():
        hub, made = organization(it)
        app, names, out = App(hub, dev=True), Names(made), []
        for a in asked:
            if not (out and out[-1].get("page") and a.get("page") and a["step"] == out[-1]["step"]):  # it came with the one before
                out += ask(app, it, names, a)
        return {"remark": "Made by scripts/lessons/record.py: never edited by hand.", "lesson": it.written(), "asked": out}


# ------------------------------------------------------------------------------------------------ a walk
def do_steps(it: learn.Lesson, run, at: list, last: list) -> None:
    """Each step of ``it`` done in the page ``run`` is on. ``at[0]`` is set to the number of the step being done; ``last[0]`` is
    when Nova was last asked, as whoever serves the page notes it."""
    for n, step in enumerate(it.steps):
        while time.monotonic() - last[0] < 0.7:   # the page has asked for all it asks for by itself
            time.sleep(0.1)
        run(HANDS_JS.replace("var NovaHands", "window.NovaHands"))
        where = json.dumps({**step, "bytes": base64.b64encode(world_of(it).FILES[step["text"]]).decode()} if step["do"] == "file" else step)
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
            entry = {"step": at[0], "method": method, "path": path, "dialog": bool(low.get("x-modal")),
                     "page": low.get("sec-fetch-dest") == "document", **sent_as(body, low.get("content-type", ""))}
            got = answer(method, path, headers, body, **kw)
            if keep:
                last[0] = time.monotonic()
                entry = json.loads(names.keep(json.dumps(entry)))
                names.place = f"{at[0]} {method} {entry['path']}"
                names.keep("".join(v for k, v in got[1].items() if k in ("Location", "X-Redirect")))
                names.keep(got[2].decode() if "text" in got[1].get("Content-Type", "") or "json" in got[1].get("Content-Type", "") else "")
                asked.append(entry)
            return got
        app.handle = noted
        with _serving(make_handler(app)) as url:
            with chrome_tab(url + "/", cookie=("nova_as", it.who), window=WIDE) as (_chrome, _tab, run):
                do_steps(it, run, at, last)
    return without_redirects(asked)


def without_redirects(asked: list[dict]) -> list[dict]:
    """``asked`` without the page a browser asks for when a form it sent is answered with a redirect: Nova's own answer is followed when the
    pages are drawn (``ask``). A form sent again from the page the last one drew is kept, and so is a page a later step opens."""
    out = []
    for a in asked:
        if out and out[-1]["method"] == "POST" and out[-1]["page"] and a["page"] and a["method"] == "GET" and a.get("step") == out[-1].get("step"):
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
    for lid in args.lesson or [x for x, it in known.items() if not it.draft]:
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
