"""What the left panel lists inside a space, and in which order (#754): the structure a space's record specification prescribes, for every
space that uses it. A list of sections, top to bottom, each a row of the specification's field ``panel`` that says what it ``shows``:

* ``views``: the space's views, but for those that have a line of their own.
* ``view``: the view called ``view``, on a line of its own. A specification serves many spaces, so it names a view as people do, by its
  title; a space with no view of that name has no such line.
* ``kind``: the records of one ``type``, as one line that leads to their list in the space, or to the view called ``view``, and opens to them,
  each over those kept under it (a task over its own).
* ``kinds``: a line for each other type of record the space offers, once the reader may open something of it.
* ``outline``: the records that hold records of other types, with what is kept in them (folders and their documents), as deep as they go. Not
  those of a type that has a line of its own.
* ``heading``: the words ``text`` over the sections that come after it, down to the next heading. With nothing under it, it is not drawn.
* ``page``: a page of Nova's own by its name (``page``). Only a structure that Nova gives has one.
* ``records``: a line for each type whose records no space holds (``Hub.types_in_no_space``). Only Setup's structure has it.

What a reader may not open is in no section, and nothing says that something was left out: that is for whoever draws it (``nova/panel.py``).

**Where a structure comes from** (:func:`structure`): the approved version of the space's record specification. One that says nothing of the
panel leaves it as Standard has it, and :data:`STANDARD` is what Nova's own Standard says: so a space from before there was a structure has
that one, with no step for anybody. **Setup** follows no specification: its structure is :data:`SETUP`, which Nova gives and nobody edits. It
is written in the same rows, may name a ``page`` or the ``records``, and a ``type`` there may be one of the core's bases, for the type the organization has
under it."""
from __future__ import annotations

from dataclasses import dataclass, replace

from . import approved

VIEWS, VIEW, KIND, KINDS, OUTLINE, HEADING, PAGE = "views", "view", "kind", "kinds", "outline", "heading", "page"
RECORDS = "records"
SHOWS = {VIEWS: "Its views", OUTLINE: "Its outline", KINDS: "Every other type of record", KIND: "One type of record", VIEW: "One view",
         HEADING: "A heading"}   # what a specification may say, in the words of its form (a page and the records are Nova's to give)
ONCE = (VIEWS, KINDS, OUTLINE)
MAX_ROWS = 60
FIELD = {
    "name": "panel", "type": "table", "label": "Left panel", "max_rows": MAX_ROWS,
    "help": "what the left panel lists inside a space, from top to bottom; a heading is over what comes after it; left empty, it is as "
            "Standard has it",
    "column": [
        {"name": "shows", "type": "choice", "label": "Shows", "required": True, "row_key": True, "choices": list(SHOWS), "labels": SHOWS},
        {"name": "type", "type": "choice", "label": "Type of record", "choices_from": "kept-types"},
        {"name": "view", "type": "string", "label": "View, by its name", "max_length": 100},
        {"name": "text", "type": "string", "label": "Words of the heading", "max_length": 40}]}
STANDARD = ({"shows": HEADING, "text": "Views"}, {"shows": VIEWS}, {"shows": HEADING, "text": "Contents"}, {"shows": OUTLINE}, {"shows": KINDS})
# What Setup holds, under its headings (#755). A type or a page that isn't in the organization, or isn't this reader's, has no line; a base with
# several types under it (who works here: people, agents, services) has a line for each. A kind that is kept in Setup one day and named by nobody
# here comes under what the spaces use, so that it is found.
SETUP = (
    {"shows": HEADING, "text": "People"},
    {"shows": KIND, "type": "OrganizationMember"}, {"shows": KIND, "type": "UserGroup"},
    {"shows": HEADING, "text": "How work is done"},
    *({"shows": KIND, "type": f"{k}Definition"} for k in ("Type", "Workflow", "Gate", "Action", "Block", "Skill")),
    {"shows": HEADING, "text": "How it looks"},
    {"shows": KIND, "type": "SavedView"}, {"shows": KIND, "type": "ScreenDefinition"},
    {"shows": KIND, "type": "SettingsDefinition"},
    {"shows": HEADING, "text": "What spaces use"},
    *({"shows": KIND, "type": f"{k}Specification"} for k in ("Record", "Workflow", "Screen", "Permission")),
    {"shows": KIND, "type": "SpaceSpecification"}, {"shows": KINDS},
    {"shows": HEADING, "text": "Records"},
    {"shows": RECORDS},
    {"shows": HEADING, "text": "Installed"},
    {"shows": KIND, "type": "InstalledModule"},
    {"shows": HEADING, "text": "Audit"},
    *({"shows": PAGE, "page": p} for p in ("track", "access", "rights", "analytics", "deleted", "limits", "outbox")))


@dataclass(frozen=True)
class Entry:
    """One section of a structure, as whoever draws it reads it. ``under``: of a heading, the sections it is over."""
    shows: str
    type: str = ""
    view: str = ""
    text: str = ""
    page: str = ""
    under: tuple[Entry, ...] = ()


def entries(rows) -> tuple[Entry, ...]:
    """The rows of a structure as its sections, each heading with those under it."""
    out: list[Entry] = []
    for r in rows or ():
        s = Entry(r["shows"], *(str(r.get(k) or "") for k in ("type", "view", "text", "page")))
        if out and out[-1].shows == HEADING and s.shows != HEADING:
            out[-1] = replace(out[-1], under=(*out[-1].under, s))
        else:
            out.append(s)
    return tuple(out)


def every(structure) -> list[Entry]:
    """The sections of a structure that show something, in their order: each but the headings, and what is under those."""
    return [x for s in structure for x in (s.under if s.shows == HEADING else (s,))]


def rows_of(rec: dict | None) -> list[dict]:
    """The rows a specification has for the panel."""
    return [r for r in (rec or {}).get(FIELD["name"]) or [] if isinstance(r, dict) and r.get("shows")]


def _usual_views():
    """The views that every space has: their name, and what is said of each."""
    from .defaults import LAYOUTS   # (which reads views, and they the queries, which a specification is read for)
    return LAYOUTS.values()


def structure(hub, space: dict) -> tuple[Entry, ...]:
    """The sections of the panel inside the space ``space``."""
    from . import specifications as specs
    if hub.ruled_by_setup(f"{space['resourceType']}/{space['id']}"):
        return entries(SETUP)
    kind = specs.kind_of(hub, specs.SCREENS)
    ref, usual = specs.followed(hub, kind, space), specs.default(hub, kind)
    said = [rows for r in dict.fromkeys((ref, usual)) if hub.record_type(kind) is not None and (rows := rows_of(specs.says(hub, r)))]
    return entries(said[0] if said else STANDARD)


# ------------------------------------------------------------------------------------------------ what one may say
def problems(hub, rec: dict, member: dict | None = None) -> list[str]:
    """What is wrong with the structure of a specification as it would be written, in words that say what to do. ``member``: who
    writes it; a view is named by whoever may open it, so one in a space closed to them is as none. None: whoever may open it."""
    rows, out = rows_of(rec), []
    kept = hub.kept_in_spaces()
    kinds, views = [r["type"] for r in rows if r["shows"] == KIND and r.get("type")], [_name(r) for r in rows if r["shows"] == VIEW and _name(r)]
    out += [f"“{SHOWS[s]}” is there twice: keep one of them" for s in ONCE if [r["shows"] for r in rows].count(s) > 1]
    out += [f"{_label(hub, t)} has two lines of its own: keep one of them" for t in dict.fromkeys(kinds) if kinds.count(t) > 1]
    out += [f"the view “{v}” has two lines of its own: keep one of them" for v in dict.fromkeys(views) if [x.casefold() for x in views].count(v.casefold()) > 1
            and v == next(x for x in views if x.casefold() == v.casefold())]
    for r in rows:
        shows, tid, view, text = r["shows"], r.get("type"), _name(r), str(r.get("text") or "").strip()
        if shows == KIND and not tid:
            out.append(f"“{SHOWS[KIND]}” says which: choose the type of record")
        elif shows == KIND and tid not in kept:
            out.append(f"{_label(hub, tid)} is not a type of record a space may hold: choose one that is")
        if shows == VIEW and not view:
            out.append(f"“{SHOWS[VIEW]}” says which: give the view's name")
        if view and shows in (VIEW, KIND) and not is_there(hub, view, member):
            out.append(f"there is no view called “{view}” in a space{' that you may open' if member is not None else ''}: make one there first, or name "
                       f"one that every space has: {_or(x for x, _ in _usual_views())}")
        if shows == HEADING and not text:
            out.append("a heading has words: say what is under it")
        out += [f"“{SHOWS[shows]}” has {what}, which only {of} has: take {'them' if key == 'text' else 'it'} out"
                for key, what, of, where in (("type", "a type of record", f"“{SHOWS[KIND]}”", (KIND,)),
                                             ("view", "a view's name", f"“{SHOWS[VIEW]}” or “{SHOWS[KIND]}”", (VIEW, KIND)),
                                             ("text", "words", "a heading", (HEADING,)))
                if r.get(key) and shows not in where]
    out += [f"nothing is under the heading “{s.text}”: put a section after it, or take it out" for s in entries(rows) if s.shows == HEADING and s.text and not s.under]
    return out


def _name(r: dict) -> str:
    return str(r.get("view") or "").strip()


def _label(hub, tid: str) -> str:
    rt = hub.record_type(tid)
    return rt.label if rt is not None else str(tid)


def _or(words) -> str:
    *most, last = words
    return f"{', '.join(most)} or {last}"


def is_there(hub, name: str, member: dict | None) -> bool:
    """Whether some space has a view of that name, for ``member``: the ones every space has are in all of them."""
    if name.casefold() in (t.casefold() for t, _ in _usual_views()):
        return True
    tid = hub.view_type()
    return bool(tid) and any(v.get("space") and str(v.get("name") or "").casefold() == name.casefold()
                             for v in hub.search_records(member or approved.HUB, tid, limit=None))
