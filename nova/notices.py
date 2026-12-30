"""What a notice says, put into words for whoever reads it, when they read it (docs/workflows.md, "What a notice says").

A notice keeps what it is about, not a sentence. Its item has ``says``: ``{"title": pieces, "summary": pieces}`` (a key beside ``title`` is
one of the item's ``output``), where each piece is plain words or a name that is looked up as it is read:

- ``step(id)``, ``work(item)``: a step of the run the notice is of, or the piece of work at one; to whom may not see it, ``visibility.HIDDEN_STEP``;
- ``key(ref)``, ``named(ref)``: a record by its key, or by its title; to whom may not open it, :data:`RECORD`;
- ``who(actor)``: a member, by the name they have now;
- ``steps(ids)``, ``records(refs)``: several of them, by title and by key: the first few, and how many more;
- ``when(then, otherwise, ...)``: words for only some of those who read it.

``kept`` gives the fields of such an item, and ``told`` the item as somebody reads it: ``Engine.item_told`` asks it, wherever an item is read.
Words that were written whole (a notice from before this, or one a module gives a sentence for) are told by ``as_written``."""

from __future__ import annotations

import re

from . import visibility

RECORD = "a record you may not open"
UNREAD = "A notice"   # the title an item keeps that is put into words as it is read
FIRST = 3             # how many of several steps are named
MANY = 8              # and of several records
NAMES = ("about", "given", "follows", "record", "visit", "subject_ref")   # what in a notice's output names the record it is about


# ---------------------------------------------------------------------------------------------- what a notice keeps
def step(sid: str, said: str = "") -> dict:
    """A step by its title, or as ``said`` (a part of its work: "Weigh it: the north field")."""
    return {"step": sid, **({"said": said} if said else {})}


def steps(sids) -> dict:
    return {"steps": list(sids)}


def key(ref: str) -> dict:
    return {"record": ref, "by": "key"}


def named(ref: str) -> dict:
    return {"record": ref, "by": "title"}


def records(refs, after=()) -> dict:
    """``after``: what is said of each, behind its name."""
    return {"records": list(refs), **({"after": list(after)} if any(after) else {})}


def who(actor: dict) -> dict:
    """Whoever did it; ``name`` is for one who is no member (a workflow, the clock)."""
    return {"who": actor["id"], "name": actor.get("name") or actor["id"]}


def work(item: dict) -> list:
    """A piece of work, as ``Engine.what`` says it: the step it is at, else what it is called."""
    said = item.get("step_title") or item.get("title") or ""
    return list((item.get("says") or {}).get("title") or ([step(item["step_id"], said)] if item.get("step_id") else [said]))


def when(then, otherwise=(), **asked) -> dict:
    """``then`` for whoever all that is ``asked`` holds for, ``otherwise`` for anyone else: ``step`` (an id: they may see it), ``opens``
    (records: they may open each), ``reads`` (access classes: they may read what a step was given of each), ``came`` (the Note that came with
    the work is theirs to read, ``Engine.note_told``), ``theirs`` (they may open the record the work is about, or have the work), ``fit``
    (records: neither a directive nor a limit keeps them from what is in it), ``reviews`` (files: ``reviews``), ``owner`` (they are a policy owner)."""
    return {"when": asked, "then": _list(then), "else": _list(otherwise)}


def kept(title, **output) -> dict:
    """The fields of an item that says ``title``, and in its output what is given by name (``summary``)."""
    return {"title": UNREAD, "says": {"title": _list(title), **{k: _list(v) for k, v in output.items()}}}


class Reason(str):
    """Why something is refused, in ``words`` that name a step (``{}``), and its ``pieces``, for a notice that quotes it."""

    def __new__(cls, words: str, named: str, sid: str):
        before, after = words.split("{}")
        out = super().__new__(cls, before + named + after)
        out.pieces = [before, step(sid), after]
        return out


def _list(pieces) -> list:
    return [pieces] if isinstance(pieces, (str, dict)) else list(pieces)


def all_of(pieces) -> list[dict]:
    """Every name and condition in ``pieces``, also those within one, to read ahead what they ask of."""
    out = []
    for p in pieces:
        if isinstance(p, dict):
            out += [p, *all_of(p.get("then", ())), *all_of(p.get("else", ()))]
    return out


def records_in(item: dict) -> set[str]:
    """The records an item's words name or ask of (those of words that were written whole: ``visibility.refs_in``), and those its output does."""
    said = all_of(p for pieces in (item.get("says") or {}).values() for p in pieces)
    out = item.get("output") if isinstance(item.get("output"), dict) else {}
    refs = [*(p.get("record") for p in said), *(r for p in said for r in (*p.get("records", ()), *(r for k in ("opens", "fit", "reviews") for r in p.get("when", {}).get(k, ())))), *(out.get(k) for k in NAMES), item.get("given")]
    words = () if item.get("says") else visibility.refs_in(" ".join(str(v) for v in (item.get("title"), out.get("summary")) if v))
    return {*words, *(r for r in refs if isinstance(r, str) and "/" in r)}


def listed(names: list[str], rest=()) -> str:
    """Names in a sentence, the first of them and how many more, and after them the ``rest``."""
    names = [*(names if len(names) <= MANY + 1 else [*names[:MANY], f"{len(names) - MANY} more"]), *rest]
    return f"{', '.join(names[:-1])} and {names[-1]}" if len(names) > 1 else names[0]


def members_in(item: dict) -> set[str]:
    return {p["who"] for p in all_of(p for pieces in (item.get("says") or {}).values() for p in pieces) if "who" in p}


# ---------------------------------------------------------------------------------------------- as somebody reads it
def _any(viewer, ref) -> bool:
    """Whether there is nothing to ask: the hub itself reads, or ``ref`` names no record of a type there is (an agent, a piece of work)."""
    return viewer.me is None or not isinstance(ref, str) or "/" not in ref or viewer.hub.record_type_for_reading(ref.partition("/")[0]) is None


def opens(viewer, ref) -> bool:
    """Whether they may be told what is in the record ``ref``."""
    return _any(viewer, ref) or viewer.hub.may_know_of(viewer.me, ref, viewer.reach())


def shut(viewer, ref) -> bool:
    """Whether its page is not there for them. A record whose subject's directive withholds what is in it has one, and a name that says nothing
    (``Restrictions.neutral_title``)."""
    return not _any(viewer, ref) and (viewer.hub.closed_record(viewer.me, ref, viewer.reach()) or visibility.kept_by_reach(viewer.hub, viewer.me, ref, viewer.reach()))


def reviews(viewer, ref) -> bool:
    """Whether why somebody used emergency access to the file ``ref`` is theirs to read, as it was as they were told of it: no directive on it
    is to keep them out, and no limit does (``Restrictions._reviewers``)."""
    kept = viewer.hub.restrictions
    return _any(viewer, ref) or not kept.excluded_by(viewer.me, kept.of_subject(ref)) and not viewer.reach().keeps_from(ref)


def sees(viewer, item: dict, sid: str) -> bool:
    """Whether they may see the step ``sid`` of the run the item is of, or have the work at it (``visibility.may_see_item``)."""
    if viewer.me is None or not sid:
        return True
    wf = viewer.workflow_of_run(item["run_id"])
    return bool(wf) and viewer.step_visible(wf, sid)[0] or sid == item.get("step_id") and viewer.hub.engine._has_work(viewer.me, item)


def told(viewer, item: dict) -> dict:
    """``item``, a notice or an approval, in words for the member ``viewer`` is of (for the hub itself, where it is of nobody): all of it."""
    if not item.get("says"):
        return item if viewer.me is None or item["kind"] not in ("notice", "hold") else as_written(viewer, item)
    said = {k: _worded(viewer, item, pieces) for k, pieces in item["says"].items()}
    title, out = said.pop("title"), item.get("output")
    if said or out:   # what is said in no words is left out
        out = {k: v for k, v in {**(out or {}), **said}.items() if said.get(k) != "" and (k not in NAMES or not shut(viewer, v))} or None
    return {**{k: v for k, v in item.items() if k != "says" and (k != "given" or not shut(viewer, v))}, "title": title, "output": out}


def _worded(viewer, item: dict, pieces) -> str:
    text = "".join(_piece(viewer, item, p) for p in pieces)
    return text[:1].upper() + text[1:] if text.startswith((visibility.HIDDEN_STEP, RECORD)) else text


def _piece(viewer, item: dict, p) -> str:
    hub = viewer.hub
    if isinstance(p, str):
        return p
    if "when" in p:
        return "".join(_piece(viewer, item, x) for x in p["then" if _holds(viewer, item, p["when"]) else "else"])
    if "who" in p:
        return (hub.db.members.get(p["who"]) or p).get("name") or p["who"]
    if "record" in p:
        return _record(viewer, p["record"], p["by"])
    if "records" in p:
        mine = [(r, n) for n, r in enumerate(p["records"]) if opens(viewer, r)]
        rest = len(p["records"]) - len(mine)
        return listed([_record(viewer, r, "key") + (p["after"][n] if p.get("after") else "") for r, n in mine], [f"{rest} that you cannot open"] if rest else [])
    if "steps" in p:
        titles = list(dict.fromkeys(_step(viewer, item, sid) for sid in p["steps"]))
        shown = [t for t in titles if t != visibility.HIDDEN_STEP]
        rest = [f"{'; '.join(shown[:FIRST])}{f' and {len(shown) - FIRST} more' if len(shown) > FIRST else ''}"] if shown else []
        return "; ".join([*rest, *([visibility.HIDDEN_STEP] if visibility.HIDDEN_STEP in titles else [])])   # those kept from them are said once, last
    return _step(viewer, item, p["step"], p.get("said") or "")


def _step(viewer, item: dict, sid: str, said: str = "") -> str:
    if not sees(viewer, item, sid):
        return visibility.HIDDEN_STEP
    wf = None if said else viewer.workflow_of_run(item["run_id"])
    return said or next((s.title for s in wf.steps if s.id == sid) if wf else iter(()), None) or sid


def _record(viewer, ref: str, by: str) -> str:
    hub = viewer.hub
    if shut(viewer, ref) or by == "key" and not opens(viewer, ref):
        return RECORD
    rec = hub.records.read(*ref.split("/", 1))
    if rec is None or by == "key":
        return hub.following.named(ref, rec)
    with hub.reading_as(viewer.me):   # the title names what they may read of other records, and no more
        return hub.short_title(rec)


def _holds(viewer, item: dict, asked: dict) -> bool:
    if viewer.me is None:
        return True
    hub = viewer.hub
    wf = viewer.workflow_of_run(item["run_id"]) if "reads" in asked else None
    return (("step" not in asked or sees(viewer, item, asked["step"]))
            and all(opens(viewer, r) for r in asked.get("opens", ()))
            and not any(hub.kept_from(viewer.me, r, reach=viewer.reach()) for r in asked.get("fit", ()))
            and all(reviews(viewer, r) for r in asked.get("reviews", ()))
            and ("owner" not in asked or viewer._is_owner())
            and ("reads" not in asked or bool(wf) and viewer.may_read_classes(set(asked["reads"]), wf.under))
            and ("came" not in asked or hub.engine.note_told(viewer.me, item, viewer.reach()))
            and ("theirs" not in asked or hub.engine.work_told(viewer.me, item, viewer.reach())))


# ---------------------------------------------------------------------------------------------- words that were written whole
def as_written(viewer, item: dict) -> dict:
    """An item with a sentence for a title, to a member: as it is, as long as they may open every record it is about or names, and see the
    step it is at and every step it names; else only that there is something. Its words are never put together again."""
    from .restrictions import OVERRIDE_WORKFLOW
    hub, sid = viewer.hub, item.get("step_id") or ""
    out = item.get("output") if isinstance(item.get("output"), dict) else {}
    if hub.engine._came_with(item)[1]:   # work of theirs: who gave it, and why
        passed = (hub.db.events.get(item["cause"]) or {}).get("action") == "item.taken_over" if item.get("cause") else False
        may = hub.engine.work_told if passed else hub.engine.note_told
        if sees(viewer, item, sid) and may(viewer.me, item, viewer.reach()):
            return item
        way = "came back to you" if "\u201d came back to you" in str(item["title"]) else "is yours to do"
        return {**item, "title": f"\u201c{_step(viewer, item, sid)}\u201d {way}.", "output": {k: v for k, v in out.items() if k not in NAMES or not shut(viewer, v)} or None}
    run, wf = viewer.run(item["run_id"]) or {}, viewer.workflow_of_run(item["run_id"])
    words = " ".join(str(v) for v in (item.get("title"), out.get("summary")) if v)
    refs = {*records_in(item), *([run["record"]] if run.get("record") else [])}
    review = run.get("workflow_id") == OVERRIDE_WORKFLOW   # of an emergency access: whom the file is kept from reviews it too, and why it was used is asked by itself
    if review and out.get("reason") and not reviews(viewer, run.get("record")):
        item = {**item, "output": {k: v for k, v in out.items() if k != "reason"}}
    ask = (lambda r: not shut(viewer, r)) if review else lambda r: opens(viewer, r)
    if not all(map(ask, refs)) or viewer.run_names_kept(run):
        about = RECORD
    elif not sees(viewer, item, sid) or any(s.title and s.title in words and not sees(viewer, item, s.id) for s in (wf.steps if wf else ())):
        about = visibility.HIDDEN_STEP
    else:
        return item
    left = {k: v for k, v in out.items() if k in ("holds", "action", "mention", "waits")}   # what the hub finds it by, and no words
    return {**{k: v for k, v in item.items() if k != "given"}, "output": left or None,
            "title": f"Overdue: {about}." if item.get("escalates") else f"Something about {about}."}
