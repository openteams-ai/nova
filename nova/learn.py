"""Lessons: Nova's own pages with invented work in them, for a new person to press through in the browser (#601).

A lesson is two files. ``lessons/<name>.json`` is written by hand: its words, and for each step what to point at and what to do
there. ``lessons/pages/<name>.json`` is made by ``scripts/lessons/record.py``: that script starts a scratch organization of
invented people, does the lesson in it, and keeps every page Nova drew and every answer it gave. The core's lessons are in
``nova/lessons``; a module's are in its own folder, are about that module, and are there where it is installed. Only the modules that came
with this Nova have lessons: the pages are of the Nova that drew them, and a module's package may have been made with another.

Nothing of a lesson happens in the organization. The browser is given the kept pages all at once and shows them in a sealed frame
(``nova/web/lesson_player.py``); what the page asks for there is answered from what was kept. The one thing Nova is told is which
lesson a person finished (``finish``). That is theirs: it is not on the track, and no page tells anyone else.

``tests/test_lessons.py`` has Nova draw each kept page again, and fails when one is not as it was kept.

A step says ``say`` (the words), ``do`` and, but for ``read``, ``at``:

* ``read``: read the words, then press Next (``at`` may name what they are about);
* ``press``: press it;
* ``type``: write ``text`` in it, after what is there; with ``"over": true``, in place of it, for a field that is filled in already;
* ``choose``: choose ``text`` in it, a list of choices;
* ``send``: press Enter in it;
* ``file``: press it, a field for a file: an invented file named ``text`` is put in it, and nothing of the person's own is asked for.

``at`` names one thing as a person sees it: ``{"link": "Jobs"}``, ``button``, ``field`` or ``choice`` by its words, or ``part``, a
CSS selector; ``in``, a selector, narrows where it is looked for. ``if_shown``: a step only for a window that shows it (the
menu button of a phone).

``for`` says whose lesson it is, by what it shows how to do: ``{"create": "<record type>"}``, ``{"exit": "<workflow>/<exit>"}`` or, for what is set up
by proposing and approving (a record type, a workflow, a screen), ``{"power": "policy_owner"}``: anybody may write such a draft, and a policy
owner is who puts it into force. Whoever may do that is offered it first, and everyone else finds it further down; an organization that does not have the type or the workflow does
not have the lesson. A lesson without it is for everyone.

A lesson may belong to a part (``PARTS``, the core's): ``"part": {"of": "setup", "step": "config"}``. It is listed in that part, under its step, in
place of among the other lessons; a module may put a lesson of its own into a step. At its end it leads to the part's next lesson, and, where
it says ``"real": "/define/types/new"``, to the page where the same is done in the organization, for whoever the lesson is theirs (``for``).
``"draft": true``: the words are written and the pages not yet recorded; such a lesson is on no page.

``"offer"`` says where else a lesson is offered, as a small "Learn this": the address of a page that has its form (``*`` for one part of it),
the address of a list (``/records/<type>``, while nothing of the organization's own is in it) or ``"approval"``, a change that waits to be
approved. Only a person whose lesson it is (``for``) sees it, until they finish the lesson or press "Not now" (``put_away``).
"""
from __future__ import annotations

import functools
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from . import pack as packmod
from . import remarks
from .db import utcnow
from .hub import NotFound

HERE = Path(__file__).with_name("lessons")
FOLDER, PAGES = "lessons", "pages"
NAME = re.compile(r"[a-z][a-z0-9-]{0,60}")
SORTS = ("link", "button", "field", "choice", "part")
DOES = ("read", "press", "type", "choose", "send", "file")
KEYS = {"title", "summary", "minutes", "order", "for", "as", "step", "part", "real", "draft", "offer"}
OPTIONAL = {"order", "for", "part", "real", "draft", "offer"}
POWER = "policy_owner"
OFFER = ""   # stands for the offer of a lesson where a lesson's id does (``put_offer_away``)
AWAY = "-"   # before a lesson's id: its "Learn this" was put away (no id begins so)
APPROVAL = "approval"   # where ``offer`` names no page: a change that waits to be approved
STEP_KEYS = {"say", "do", "at", "text", "over", "if_shown"}


@dataclass(frozen=True)
class Step:
    id: str
    name: str
    say: str        # one sentence on it, on the part's own page


@dataclass(frozen=True)
class Part:
    title: str
    page: str       # its own page, the steps as one picture
    steps: tuple    # in the order they are done; ``overview`` stands over them


PARTS = {"setup": Part("Set up Nova", "/learn/setup", (
    Step("overview", "Overview", "The five steps on one picture."),
    Step("config", "Config", "First you make the parts: what you keep a record of, the steps it goes through and the form people fill in."),
    Step("specification", "Specification", "Then you say which parts belong together, and who may do what with them."),
    Step("spaces", "Spaces", "A space is the place where that work is done and where you find it."),
    Step("execution", "Execution", "From then on Nova starts work by the clock, and each thing waits for whoever does it next."),
    Step("result", "Result", "You see how much is open and where it stands, without asking anybody.")))}


@dataclass(frozen=True)
class Lesson:
    id: str                 # "find-your-way"; a module's: "<module>.<name>"
    module: str             # "" for the core's
    title: str
    summary: str            # one line: what it shows
    minutes: int
    order: int              # its place among the lessons of the core, or of its module
    needs: tuple            # ("create", type) or ("exit", workflow, exit): what a person may do whose lesson it is; () everyone's
    who: str                # the invented person whose pages it shows
    steps: tuple            # as written (the module's docstring)
    file: Path              # where it was read from
    part: tuple = ()        # ("setup", "config"): the part it belongs to and its step there; () none
    real: str = ""          # the page where what it shows is done for real
    draft: bool = False     # not recorded yet: on no page
    offer: tuple = ()       # the places "Learn this" offers it (the module's docstring)

    @property
    def pages_file(self) -> Path:
        return self.file.parent / PAGES / self.file.name

    def written(self) -> str:
        """A digest of what the kept pages depend on: whose they are and what each step does. New words need no new pages."""
        does = [{k: v for k, v in s.items() if k != "say"} for s in self.steps]
        return hashlib.sha256(json.dumps([self.who, does], sort_keys=True).encode()).hexdigest()[:16]

    def kept(self) -> dict:
        """What the recorder kept of this lesson (``scripts/lessons/record.py``)."""
        return json.loads(self.pages_file.read_text())


def problems(data) -> list[str]:
    """What is wrong with a lesson as written, in words; empty when nothing is."""
    if not isinstance(data, dict):
        return ["a lesson is an object"]
    out = [f"{k} is no part of a lesson" for k in sorted(set(data) - KEYS)]
    out += [f"it says no {k}" for k in sorted(KEYS - OPTIONAL - set(data))]
    whose = data.get("for", {"create": "x"})
    if not isinstance(whose, dict) or set(whose) not in ({"create"}, {"exit"}, {"power"}) or "exit" in whose and whose["exit"].count("/") != 1 \
            or whose.get("power", POWER) != POWER:
        out.append(f'for is {{"create": "<record type>"}}, {{"exit": "<workflow>/<exit>"}} or {{"power": "{POWER}"}}')
    if "part" in data:
        part = data["part"]
        found = PARTS.get(part.get("of")) if isinstance(part, dict) and set(part) == {"of", "step"} else None
        if found is None or part["step"] not in [x.id for x in found.steps]:
            out.append('part is {"of": "setup", "step": "<one of its steps>"}')
    if not re.fullmatch(r"/(?!/)\S*", str(data.get("real", "/"))):
        out.append("real is the address of a page of Nova, from /")
    places = data.get("offer", [])
    if not isinstance(places, list) or not all(isinstance(x, str) and (x == APPROVAL or re.fullmatch(r"/(?!/)[^\s?#]*", x)) for x in places):
        out.append(f'offer is a list of addresses of pages of Nova, from /, or "{APPROVAL}"')
    if not isinstance(data.get("draft", False), bool):
        out.append("draft is true or false")
    steps = data.get("step") or []
    for n, step in enumerate(steps, 1):
        at, do = step.get("at"), step.get("do")
        out += [f"step {n}: {k} is no part of a step" for k in sorted(set(step) - STEP_KEYS)]
        if not str(step.get("say") or "").strip():
            out.append(f"step {n} says nothing")
        if do not in DOES:
            out.append(f"step {n}: do is one of {', '.join(DOES)}")
        if at is None and do != "read":
            out.append(f"step {n} does not say where (at)")
        if at is not None and (not isinstance(at, dict) or set(at) - {"in", *SORTS} or len(set(at) & set(SORTS)) != 1):
            out.append(f"step {n}: at names one {', '.join(SORTS[:-1])} or {SORTS[-1]}, and may say where it is (in)")
        if "over" in step and (do != "type" or step["over"] is not True):
            out.append(f"step {n}: over goes with type, and is true")
        if (do in ("type", "choose", "file")) != bool(step.get("text")):
            out.append(f"step {n}: text goes with type, choose and file, and they with text")
    if not steps or steps[-1].get("do") != "read":
        out.append("the last step is one to read, so that its page is kept")
    return out


@functools.lru_cache(maxsize=256)
def _read(file: Path, module: str, _stamp: int) -> Lesson:
    data = remarks.loads(file.read_text())
    if wrong := problems(data):
        raise ValueError(f"the lesson {file} does not read: " + "; ".join(wrong))
    return Lesson(id=f"{module}.{file.stem}" if module else file.stem, module=module, title=data["title"], summary=data["summary"],
                  minutes=data["minutes"], order=data.get("order", 100),
                  needs=tuple(x for k, v in data.get("for", {}).items() for x in (k, *v.split("/"))), who=data["as"], steps=tuple(data["step"]), file=file,
                  part=tuple(data["part"][k] for k in ("of", "step")) if "part" in data else (), real=data.get("real", ""),
                  draft=data.get("draft", False), offer=tuple(data.get("offer", ())))


def in_folder(folder: Path, module: str = "", *, drafts: bool = False) -> list[Lesson]:
    """The lessons in ``folder`` that have their pages and are no drafts, in their order; ``drafts``: every one written there."""
    if not folder.is_dir():
        return []
    found = [_read(f, module, f.stat().st_mtime_ns) for f in sorted(folder.glob("*.json"))
             if NAME.fullmatch(f.stem) and f.stem not in PARTS and (drafts or (folder / PAGES / f.name).is_file())]
    return sorted((x for x in found if drafts or not x.draft), key=lambda x: (x.order, x.id))


def _installed(hub) -> list[Lesson]:
    out = in_folder(HERE)
    for mid in sorted(hub.installed_modules()):
        out += in_folder(packmod.MODULES_DIR / mid / FOLDER, mid)
    return out


def lessons(hub) -> list[Lesson]:
    """Every lesson there is here: the core's, then those of each installed module that are about what the organization has of it."""
    return [x for x in _installed(hub) if _has(hub, x.needs)]


def of_part(those: list[Lesson], part: str) -> list[Lesson]:
    """Of ``those``, the lessons of ``part``, in the order of its steps."""
    steps = [x.id for x in PARTS[part].steps]
    return sorted((x for x in those if x.part[:1] == (part,)), key=lambda x: (steps.index(x.part[1]), x.order, bool(x.module), x.id))


def after(hub, it: Lesson) -> Lesson | None:
    """The lesson that comes after ``it`` in its part."""
    those = of_part(lessons(hub), it.part[0]) if it.part else []
    ids = [x.id for x in those]
    return next(iter(those[ids.index(it.id) + 1:]), None) if it.id in ids else None


def _has(hub, needs: tuple) -> bool:
    if needs[:1] == ("power",):
        return True
    if needs[:1] == ("exit",):
        try:
            return any(x["id"] == needs[2] for x in hub.workflow(needs[1])[0].shape.get("edges", []))
        except NotFound:
            return False
    return not needs or bool(hub.record_type(needs[1]))


def may(hub, member: dict, it: Lesson) -> bool:
    """Whether ``member`` may do, in the organization, what the lesson shows."""
    if it.needs[:1] == ("power",):
        return member["kind"] == "person" and hub.is_policy_owner(member)
    if it.needs[:1] == ("exit",):
        return hub.may_take_exit(member, *it.needs[1:])
    return not it.needs or hub.may_create(member, it.needs[1])


def lesson(hub, lid: str) -> Lesson | None:
    return next((x for x in lessons(hub) if x.id == lid), None)


# ------------------------------------------------------------------------------------------------ what the browser is given
def to_play(it: Lesson) -> dict:
    """All the browser needs to play the lesson with no further word from Nova: ``pages`` (each with its address, ``at``, its
    ``html`` and the ``answers`` to what it asked for) and ``steps`` (as written, each with the number of its ``page``)."""
    pages, on = [], [0] * len(it.steps)
    for got in it.kept()["asked"]:
        if got.get("page"):
            pages.append({"at": got["path"], "html": "".join(got["lines"]), "answers": []})
            on[got["step"] + 1:] = [len(pages) - 1] * (len(on) - got["step"] - 1)   # the step that asked for it was on the page before
        elif not got.get("sent"):
            pages[-1]["answers"].append({"method": got["method"], "path": got["path"], "dialog": bool(got.get("dialog")),
                                         "body": got.get("body", ""),
                                         "status": got["status"], "headers": got.get("headers") or {},
                                         "text": "".join(got.get("lines") or [])})
    return {"id": it.id, "title": it.title, "pages": pages,
            "steps": [{**s, "n": n, "page": on[n]} for n, s in enumerate(it.steps)]}


# ------------------------------------------------------------------------------------------------ what a person finished
def finish(hub, member: dict, lid: str) -> None:
    """``member`` finished a lesson. Kept for them alone: nothing on the track, and no notice."""
    with hub.db:
        hub.db.lessons_done.replace({"_id": f"{member['id']}|{lid}", "member": member["id"], "lesson": lid, "at": utcnow()})


def finished(hub, member: dict) -> set[str]:
    """The lessons ``member`` finished."""
    return {r["lesson"] for r in hub.db.lessons_done.find({"member": member["id"]}) if r["lesson"] != OFFER and not r["lesson"].startswith(AWAY)}


def put_offer_away(hub, member: dict) -> None:
    """``member`` wants no lesson offered on Your work: kept with what they finished, and as much theirs alone."""
    finish(hub, member, OFFER)


def put_away(hub, member: dict, lid: str) -> None:
    """``member`` wants no "Learn this" for the lesson ``lid``. The lesson stays under Learn Nova, and unfinished."""
    finish(hub, member, AWAY + lid)


# ------------------------------------------------------------------------------------------------ "Learn this"
def _at(place: str, path: str) -> bool:
    want, got = place.split("/"), path.split("/")
    return len(want) == len(got) and all(a in ("*", b) for a, b in zip(want, got))


def _nothing_of_ones_own(hub, member: dict, rtype: str) -> bool:
    """Whether the list of ``rtype``, as ``member`` reads it, holds nothing a person of the organization made: what Nova, a module or
    the organization's files brought (Standard, the core's types) is there from the start."""
    if kind := hub.definition_types().get(rtype):
        people = {m["id"] for m in hub.members("person")}
        return not any(row["author"] in people for row in hub.db[hub.KINDS[kind][0]].find({}, fields=["author"]))
    return all(r.get("module") or r.get("id") == "standard" for r in hub.search_records(member, rtype, limit=None))


def to_learn(hub, member: dict | None, place: str) -> Lesson | None:
    """The lesson "Learn this" opens at ``place`` (a page's address, or :data:`APPROVAL`) for ``member``: the first of theirs offered
    there that they have neither finished nor put away. None where there is none."""
    if not member or member["kind"] != "person":
        return None
    # (every page asks: the database is not read for one no lesson is offered on)
    those = [x for x in _installed(hub) if any(_at(p, place) for p in x.offer) and _has(hub, x.needs)]
    if not those:
        return None
    gone = {r["lesson"].removeprefix(AWAY) for r in hub.db.lessons_done.find({"member": member["id"]})}
    it = next((x for x in those if x.id not in gone and may(hub, member, x)), None)
    if it and (listed := re.fullmatch(r"/records/(\w+)", place)) and not _nothing_of_ones_own(hub, member, listed[1]):
        return None
    return it


def theirs(hub, member: dict, those: list[Lesson]) -> bool:
    """Whether a part with the lessons ``those`` is ``member``'s: one of them is theirs by what it shows."""
    return any(x.needs and may(hub, member, x) for x in those)


def offered(hub, member: dict) -> Lesson | None:
    """The lesson to offer a person who has nothing to do: the first of theirs they have not finished, unless they put the offer away. Those
    of no part come first (using Nova before setting it up), then a part that is theirs, in its order; a part that isn't is never offered."""
    if member["kind"] != "person" or hub.db.lessons_done.find_one({"_id": f"{member['id']}|{OFFER}"}):
        return None
    done = finished(hub, member)
    every = lessons(hub)
    order = [x for x in every if not x.part] + [x for pid in PARTS if theirs(hub, member, of_part(every, pid)) for x in of_part(every, pid)]
    return next((x for x in order if x.id not in done and may(hub, member, x)), None)
