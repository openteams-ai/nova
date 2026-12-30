"""Limits on a single record: who may see it, and who may change it (#682). Mixed into Hub.

A record may be limited to some people and groups, and there are two kinds of limit:

* :data:`SEE` covers the record and everything kept under it, at every level. To open something you are on every such limit at or above it.
* :data:`CHANGE` covers that record alone: editing, moving, deleting and limiting it. Commenting on it, and adding something under it, goes by
  who may see it.

**A limit only narrows.** Whoever is on one still needs the permission specification of the space to let them in, and every other limit
above; being named gives nothing by itself, and being a policy owner opens nothing. For someone who is kept out the record isn't there.

**Where it is kept.** Beside the record, never in it: setting, changing or lifting one is no new version, so signatures on the record stay
good, and an older version put back brings no older limit. Its history is on the track (``limit.set``, ``limit.changed``, ``limit.lifted``,
``limit.opened``), which the record's History shows.

**The mark.** Each record under a limit on seeing is marked with the nearest one at or above it (:func:`mark_for`), and a limited one with
those above it too, so a list, a number and a search ask the database once (``nova/reach.py``). Changing who is on a limit writes one record;
setting or lifting one, and moving a record, marks what is under it anew in the same transaction (:func:`mark`), what was deleted too.
What it is kept under (:func:`kept_under`) is what owns it and what it sits under in its tree, both where they are two.

**A type whose own fields say it** (``[members]``: which field lists the people in a record, which lists groups, which says that it is closed to the
others) goes on saying it there. The limit on seeing of such a record is what its fields come to (:func:`said`): written with every version of the record
(:meth:`LimitsMixin.limit_as_said`), and never set, changed or lifted otherwise. When the type no longer says so, the limits stay as they are and are
the records' own from then on (:meth:`LimitsMixin._limits_as_said`): so a private space became a space with a limit.

**Who.** ``Hub.may(member, "limit", record)`` says who may: someone on the Limit list that holds for the record, who may also open and change
it. Only a person: no agent, no chat and no automation. No second person is asked. And they do it themselves, signed in on a page of Nova's
(``acting.is_at_a_page``): not a token of theirs, no tool, no own action, no workflow and no import does it in their name.

**No write of a record brings one.** ``limits``, ``limit`` and ``limit_above`` stand beside what a record says, so what is written into a record is no
limit (:func:`not_said_in`). What Nova writes by itself goes through :meth:`LimitsMixin.write_limit`, whose callers are listed in
``tests/test_limits_set_by.py``."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

from . import acting, clock, schema
from .records import stamped
from .setup_space import SETUP_TYPE, kept_in

SEE = "see"          # who may see it, and everything under it
CHANGE = "change"    # who may change it, and nothing of what is under it
KINDS = (SEE, CHANGE)
NEVER = "Nova keeps this record itself, or it is part of Setup, which everybody may read: it has no limit."
COLUMNS = ["type", "limit", "limit_above", "limits"]   # what a record's row says of limits
OWN_KEYS = frozenset(COLUMNS) - {"type"}
AT_A_PAGE = "A limit is set, changed and lifted by a person who is signed in on a page of Nova's: not with a token, by a tool, an import or an automation."
OWN_FIELDS = "Its own fields say who may see it: change them there."
SAID = "limits_said"   # setting: the types whose records say in their fields who may see them, and in which, as it was last made limits of
EVENTS = ("limit.set", "limit.changed", "limit.lifted", "limit.opened")
EVER = "limits_ever_set"   # the setting that says whether anybody has set a limit here (:func:`ever`); absent, it is not known
NOVA = {"id": "hub", "kind": "automation", "name": "Nova"}
SEVERAL = "+"   # what a mark of more than one limit begins with: no type's id does, so they are next to each other in the index


@dataclass(frozen=True)
class Limit:
    """One limit: on which record (``on``, ``Type/id``), of which kind, the ids of the people and the groups on it, who set it or changed it
    last, when, and why in their words ("" when they gave none)."""
    on: str
    kind: str
    people: tuple[str, ...]
    groups: tuple[str, ...]
    by: str
    at: str
    why: str = ""


@dataclass(frozen=True)
class Told:
    """What a page may show of who may see and change one record, for the reader it was asked for.

    ``see``, ``change``: the record's own limits, or None. ``above``: the limits on seeing on what it is kept under, the nearest first, each
    on something the reader may open. ``above_unnamed``: how many more there are, on something they may not open (its type is closed to
    them): say that there is one, never on what. ``people``: the ids of the people who can see the record now, by the specification
    and by every limit on it: for "Limited to 4 people"; None when no limit holds for it, so everyone the specification lets in.
    ``may``: whether the reader may set, change and lift its limits, so the panel is theirs to change. ``by_fields``: the record's own fields say
    who may see it (:data:`OWN_FIELDS`), so the limit on seeing is not theirs to change there."""
    see: Limit | None = None
    change: Limit | None = None
    above: tuple[Limit, ...] = ()
    above_unnamed: int = 0
    people: frozenset[str] | None = None
    may: bool = False
    by_fields: bool = False

    @property
    def limited(self) -> bool:
        """Whether any limit on seeing holds for the record: its own, or one above."""
        return bool(self.see or self.above or self.above_unnamed)


@dataclass(frozen=True)
class Stuck:
    """A limit that nobody can open any more: none of its people can sign in (:meth:`LimitsMixin.stuck_limits`). What the organization's
    owner is told of it: the limit, what kind of record it is on and the record's key, never its title."""
    limit: Limit
    label: str
    key: str = ""
    was: tuple[str, ...] = field(default=())   # the names of the people who are on it, by name or by a group


def not_said_in(rt, data: dict) -> dict:
    """What somebody writes into a record of the type, without what looks like a limit: that is kept beside a record and never in it. A type that
    takes only its own fields (``strict``, as most do) refuses it in words by itself (``schema.validate``); from one that takes any it is left out, as
    ``meta`` is. A field that the type itself calls so is a field like any other."""
    extra = () if rt.strict else OWN_KEYS & data.keys() - rt.top_keys()
    return {k: v for k, v in data.items() if k not in extra} if extra else data


# ------------------------------------------------------------------------------------------------ the marks beside each record
def ever(hub) -> bool:
    """Whether anybody has set a limit here, or may have: where nobody has, nothing is asked of any, and to find that out costs nothing, as it
    is kept with the definitions in force. Whatever writes a limit says so first (:func:`_first_one`)."""
    return bool(hub.__dict__.get("_limit_set")) or hub._worked_out(("a limit was set",), lambda: hub.db.get_setting(EVER) is not False)


def was_set(hub) -> bool:
    """Whether anybody has set a limit here, for words that say so: where that is not known yet, whether there is one now."""
    return ever(hub) and (hub.db.get_setting(EVER) is True or _any_of(hub, *KINDS))


def _first_one(hub) -> None:
    """A limit is about to be written, and it may be the first: in its transaction. From here on every thread of this process looks for limits,
    and so does another process from its next piece of work on, which begins with a look at the store's counters (``Hub.sync_modules``)."""
    if hub.db.get_setting(EVER) is not True:
        hub.__dict__["_limit_set"] = True   # (it stays so if this is undone: then they look, and find none)
        hub.db.set_setting(EVER, True)
        hub.db.raise_counter("data_classes")


def in_use(hub, kind: str = SEE) -> bool:
    """Whether anything here has a limit of this kind: one look at an index, and none at all where nobody has ever set one."""
    return ever(hub) and _any_of(hub, kind)


def _any_of(hub, *kinds: str) -> bool:
    return any(hub.db.records.find_one({f"limits.{k}.at": {"$exists": True}}, fields=["_id"]) is not None for k in kinds)


def but_on_views(hub) -> bool:
    """Whether a limit on seeing holds for any record that is no view. Modules bring views that are for some groups, and such a limit keeps
    nothing else from anybody."""
    return ever(hub) and hub.db.records.find_one({"limit": {"$gt": ""}, "type": {"$ne": hub.view_type()}}, fields=["_id"]) is not None


def open_to(hub, mid: str | None, groups: set[str]) -> frozenset[str]:
    """The marks of what someone may open, by the limits that name them or a group they are in: a limited record is among them only with
    every limit above it. The directives, the specification and the scopes are asked beside this."""
    named = [*([{"limits.see.people": mid}] if mid else []), *([{"limits.see.groups": {"$in": sorted(groups)}}] if groups else [])]
    on = {r["_id"]: r.get("limit_above") or [] for r in hub.db.records.find({"$or": named}, fields=["limit_above"])} if named else {}
    mine = {ref for ref, over in on.items() if all(x in on for x in over)}
    return frozenset({*mine, *(m for m in several_marks(hub) if mine.issuperset(refs_in(m)))})


def stood_for(hub, marks: list[str]) -> dict[str, list[dict | None]]:
    """Every limit that each of these marks stands for: those on the records it names, and those above them. None: a limit that is not there,
    which nobody is on."""
    named = {m: refs_in(m) for m in marks}
    rows = {r["_id"]: r for r in hub.db.records.get_many(sorted({x for of in named.values() for x in of})) if r}
    every = {m: [*of, *(x for ref in of for x in (rows.get(ref) or {}).get("limit_above") or [])] for m, of in named.items()}
    if more := sorted({x for of in every.values() for x in of} - rows.keys()):
        rows.update({r["_id"]: r for r in hub.db.records.get_many(more) if r})
    return {m: [((rows.get(x) or {}).get("limits") or {}).get(SEE) for x in of] for m, of in every.items()}


def refs_in(mark: str) -> list[str]:
    """The records a mark names."""
    return mark[len(SEVERAL):].split(" ") if mark.startswith(SEVERAL) else [mark]


def mark_for(over: tuple[str, ...], of: Callable[[str], tuple[str, ...]]) -> str | None:
    """The mark of a record that is under the limits ``over`` (its own among them): the nearest one, when the rest are above that. A record that
    is owned by one thing and sits under another, each with a limit that the other has not, has a mark that names them all. ``of``: the
    limits at and above a limited record. None: it is under none."""
    if not over:
        return None
    nearest = next((ref for ref in over if set(of(ref)) == set(over)), None)
    return nearest or SEVERAL + " ".join(sorted(r for r in over if not any(o != r and r in of(o) for o in over)))


def said(hub, rec: dict) -> dict[str, list[str]] | None:
    """Who may see a record by its own fields, where its type says that they say it (``[members]``): ``{"people", "groups"}``, the groups that are in
    every record of the type among them. None: it is open, or its type says nothing of it."""
    from .reach import plan_of
    return _said_by(plan_of(hub).scopes.get(rec.get("resourceType") or ""), rec)


def _said_by(m, rec: dict) -> dict[str, list[str]] | None:
    from .reach import _ids, _words
    if m is None or m.restricted_path and schema.first(rec, m.restricted_path) is not True:
        return None
    return {"people": _ids(rec, m.path), "groups": list(dict.fromkeys([*_words(rec, m.roles_path), *m.override]))}


def not_as_fields_say(hub, rt) -> list[str]:
    """The records of a type, as this version of it reads them, that are limited to others than their own fields say (``rt.members``)."""
    m, out = rt.members, []
    for row in hub.db.records.find({"type": rt.id, f"limits.{SEE}.at": {"$exists": True}}, sort=[("_id", 1)], fields=["data", "limits"]):
        now, want = row["limits"][SEE], _said_by(m, row["data"])
        if want is None or any(set(now[k]) != set(want[k]) for k in ("people", "groups")):
            out.append(row["_id"])
    return out


def above(hub, marks: Iterable[str], own: str) -> list[tuple[str, dict]]:
    """The limits on seeing that these marks stand for, each with the record it is on: the one on ``own`` first, then the nearest first."""
    rows: dict[str, dict] = {}
    for ref in (r for m in marks for r in refs_in(m)):
        got = [ref, *((hub.db.records.get(ref) or {}).get("limit_above") or [])]
        rows.update({r["_id"]: r for r in hub.db.records.get_many([x for x in got if x not in rows]) if r})
    return sorted(((ref, r["limits"][SEE]) for ref, r in rows.items() if (r.get("limits") or {}).get(SEE)), key=lambda x: x[0] != own)


def _paths(hub) -> dict[str, tuple[str, ...]]:
    """Of each type, where its records say what they are kept under: what owns it, what it sits under in its tree, and the record whose
    access it says it shares (``[access]``), also where that one's type says nothing of who is in it."""
    def work():
        out = {}
        for t, rt in hub.record_types_for_reading().items():
            shares = rt.field(rt.access) if rt.access else None
            said = ("space",) if rt.is_a(schema.VIEW_BASE) else ((rt.owner or {}).get("path"), rt.parent, (shares or {}).get("path"))
            if paths := tuple(dict.fromkeys(p for p in said if p)):
                out[t] = paths
        return out
    return hub._worked_out(("kept under",), work)


def stamp(hub) -> str:
    """What the types say of where their records are kept, as a short string: another one, and the marks are worked out anew."""
    import hashlib
    import json
    return hashlib.sha256(json.dumps(_paths(hub), sort_keys=True).encode()).hexdigest()[:16]


def named_above(hub, rec: dict) -> list[str]:
    """What a record says it is kept under, as it says it."""
    return list(dict.fromkeys(ref for p in _paths(hub).get(rec.get("resourceType") or "", ()) if (ref := schema.ref_of(schema.first(rec, p)))))


def kept_under(hub, rec: dict) -> list[str]:
    """The records a record is kept under, by the ref each has now."""
    return list(dict.fromkeys(row["_id"] for ref in named_above(hub, rec) if (row := _row(hub, ref))))


def _row(hub, ref: str) -> dict | None:
    return hub.db.records.get(ref) or hub.db.records.get(hub.resolve_ref(ref) or "")


NO_LIMIT = {"limit": {"$in": [None]}}   # the condition on a row of ``records`` for whoever is on no limit: that none on seeing holds for it


class _Over:
    """The limits on seeing at and above records, worked out from what the records say (where each is kept, and which has a limit) and never from
    a mark, for one pass over many: what is above is read once."""

    def __init__(self, hub):
        self.hub, self._of = hub, {}

    def of(self, ref: str, row: dict | None = None) -> tuple[str, ...]:
        """The records with a limit at or above ``ref``, the nearest first."""
        if ref not in self._of:
            self._of[ref] = ()   # (a record that is its own owner's owner is under what was met first)
            row = row or _row(self.hub, ref)
            self._of[ref] = self.of_row(row) if row else ()
        return self._of[ref]

    def of_row(self, row: dict) -> tuple[str, ...]:
        own = (row["_id"],) if (row.get("limits") or {}).get(SEE) else ()
        return tuple(dict.fromkeys([*own, *(x for up in named_above(self.hub, row["data"]) for x in self.of(up))]))

    def columns(self, row: dict) -> dict:
        """What the row of a record is to say of the limits it is under."""
        over = self._of[row["_id"]] = self.of_row(row)
        mark_ = mark_for(over, self.of)
        rest = [x for x in over if x != row["_id"]] if (row.get("limits") or {}).get(SEE) else []
        return {**({"limit": mark_} if mark_ else {}), **({"limit_above": rest} if rest else {})}


def of_new(hub, rec: dict) -> dict:
    """What the row of a new record says of the limits it is under: what the rows of what it is kept under say."""
    if not ever(hub):
        return {}
    marks = {row["limit"] for ref in named_above(hub, rec) if (row := _row(hub, ref)) and row.get("limit")}
    if len(marks) < 2:
        return {"limit": marks.pop()} if marks else {}
    return _Over(hub).columns({"_id": f"{rec['resourceType']}/{rec['id']}", "data": rec})


def holding(hub, *refs: str) -> set[str]:
    """The records whose limits on seeing hold for any of these, by where each is kept now: itself, when it has one, and those above it."""
    over = _Over(hub)
    return {x for ref in refs for x in over.of(ref)} if refs and in_use(hub) else set()


def missing(hub, held: Iterable[str], *, on: str = "", rec: dict | None = None) -> set[str]:
    """Which of these limits (``holding``), of those there still are, do not hold for the record ``on``, or for a new one (``rec``) by what it says
    of where it is kept: somebody whom such a limit keeps out could read it there."""
    held = {row["_id"] for ref in held if (row := _row(hub, ref)) and (row.get("limits") or {}).get(SEE)}
    if not held:
        return held
    over = _Over(hub)
    return held - set(over.of(on) if rec is None else over.of_row({"_id": "", "data": rec}))


def limited(hub, refs: Iterable[str | None]) -> set[str]:
    """Which of these records a limit on seeing holds for, whoever is on it: their own, or one above them. For who is on none and never will be:
    the people the organization serves (``nova/portal.py``)."""
    refs = sorted({ref for ref in refs if ref}) if ever(hub) else []
    return {r["_id"] for r in hub.db.records.find({"_id": {"$in": refs}, "limit": {"$gt": ""}}, fields=["_id"])} if refs else set()


def under(hub, ref: str) -> set[str]:
    """A record and everything kept under it, at every level, what was deleted too: what a limit on seeing it would cover."""
    fields = where_kept(hub)
    return {r["_id"] for rows in _down(hub, hub.db.records.find({"_id": ref}, fields=fields), fields) for r in rows}


def _fields(hub) -> list[str]:
    return [*COLUMNS, *where_kept(hub)]


def where_kept(hub) -> list[str]:
    """What to read of a row to know which record it is and what it is kept under."""
    return ["data.resourceType", "data.id", *sorted({f"data.{p.split('.')[0]}" for paths in _paths(hub).values() for p in paths})]


def _write(hub, rows: list[dict], over: _Over) -> int:
    """Give these rows the marks they are to have: how many had others."""
    todo: dict[tuple, list[str]] = {}
    for row in rows:
        want = over.columns(row)
        if want != {k: row[k] for k in ("limit", "limit_above") if row.get(k)}:
            todo.setdefault((want.get("limit"), tuple(want.get("limit_above") or ())), []).append(row["_id"])
    for (mark_, rest), ids in todo.items():
        put = {k: v for k, v in (("limit", mark_), ("limit_above", list(rest))) if v}
        gone = {k: "" for k in ("limit", "limit_above") if k not in put}
        hub.db.records.update({"_id": {"$in": ids}}, {**({"$set": put} if put else {}), **({"$unset": gone} if gone else {})}, many=True)
    return sum(map(len, todo.values()))


def mark(hub, refs: Iterable[str], *, moved: bool = False) -> set[str]:
    """Mark these records and everything under them anew, at every level, what was deleted too. ``moved``: they were put elsewhere, so nothing
    under one is marked otherwise where its own mark stays. Returns the records it went over: who may open them may be somebody else now."""
    over, fields = _Over(hub), _fields(hub)
    layer = hub.db.records.find({"_id": {"$in": sorted(refs)}}, fields=fields)
    if moved:
        layer = [r for r in layer if over.columns(r) != {k: r[k] for k in ("limit", "limit_above") if r.get(k)}]
    seen = set()
    for rows in _down(hub, layer, fields):
        _write(hub, rows, over)
        seen |= {r["_id"] for r in rows}
    return seen


def _down(hub, layer: list[dict], fields: list[str]) -> Iterator[list[dict]]:
    """The rows of these records, then of what is directly under them, and so on down, each once, what was deleted too."""
    deleted = hub.db.records.find({"data.meta.deleted.at": {"$exists": True}}, fields=fields) if layer else []   # (the index of links has none of them)
    seen = {r["_id"] for r in layer}
    while layer:
        yield layer
        layer = [r for r in _directly_under(hub, [r["_id"] for r in layer], deleted, fields) if r["_id"] not in seen]
        seen |= {r["_id"] for r in layer}


def covered(hub, refs: Iterable[str]) -> dict:
    """The rows that the limits on seeing on these records hold for, those and everything under them, as a filter: found by their marks."""
    refs = sorted(refs)
    on = {*refs, *(r["_id"] for some in in_thousands(refs) for r in hub.db.records.find({"limit_above": {"$in": some}}, fields=["_id"]))}
    return {"limit": {"$in": sorted({*on, *(m for m in several_marks(hub) if on.intersection(refs_in(m)))})}}


def several_marks(hub) -> list[str]:
    """The marks in use that name several limits."""
    return hub.db.records.distinct("limit", {"limit": {"$gte": SEVERAL, "$lt": chr(ord(SEVERAL) + 1)}})


def kept_within(hub, ref: str) -> Callable[[str], bool]:
    """Whether a record is ``ref``, or kept under it at any level: read upward from the record, what is above it once for all that are asked."""
    known = {ref: True}

    def within(other: str) -> bool:
        if other not in known:
            known[other] = False   # (a record that is its own owner's owner)
            row = _row(hub, other)
            known[other] = bool(row) and any(within(up) for up in kept_under(hub, row["data"]))
        return known[other]
    return within


def uppermost_first(hub, refs: Iterable[str]) -> list[str]:
    """These records, each after those of them it is kept under."""
    deep: dict[str, int] = {}

    def depth(ref: str) -> int:
        if ref not in deep:
            deep[ref] = 0
            row = _row(hub, ref)
            deep[ref] = 1 + max(map(depth, kept_under(hub, row["data"]) if row else ()), default=0)
        return deep[ref]
    return sorted(refs, key=lambda ref: (depth(ref), ref))


def _directly_under(hub, refs: list[str], deleted: list[dict], fields: list[str]) -> list[dict]:
    names, out = set(), {}
    for t, _, rid in (ref.partition("/") for ref in refs):   # (a reference may name a type above the record's own)
        rt = hub.record_type_for_reading(t)
        names |= {f"{x}/{rid}" for x in (t, *(rt.ancestors if rt else ()))}
    every = sorted(names)
    for i in range(0, len(every), 1000):
        some = {"$in": every[i:i + 1000]}
        found = {r["from_ref"] for r in hub.db.links.find({"to_ref": some, "hand": {"$ne": True}}, fields=["from_ref"])}
        found |= {r["_id"] for r in hub.db.records.find({"view_in": some}, fields=["_id"])}
        for ref_group in in_thousands(sorted(found - out.keys())):
            out.update({r["_id"]: r for r in hub.db.records.find({"_id": {"$in": ref_group}}, fields=fields)})
    out.update({r["_id"]: r for r in deleted})
    return [r for r in out.values() if names.intersection(named_above(hub, r["data"]))]   # (what it says now, not what a link remembers)


def in_thousands(refs: list[str]) -> Iterator[list[str]]:
    """A long list of records for the database to look among, some at a time."""
    for i in range(0, len(refs), 1000):
        yield refs[i:i + 1000]


def _every_row(hub) -> Iterator[list[dict]]:
    last, fields = "", _fields(hub)
    while rows := hub.db.records.find({"_id": {"$gt": last}}, sort=[("_id", 1)], limit=1000, fields=fields):
        yield rows
        last = rows[-1]["_id"]


def give(hub) -> int:
    """Mark every record there is as it is to be: how many were marked otherwise."""
    over = _Over(hub)
    return sum(_write(hub, rows, over) for rows in _every_row(hub))


def renamed(hub, now: dict[str, str]) -> None:
    """Records have another ref (``{old: new}``): what names one as the limit it is under names it by that. The marks are put right by
    :func:`mark` or :func:`give` where a record is also kept elsewhere."""
    for old, new in now.items():
        hub.db.records.update({"limit": old}, {"$set": {"limit": new}}, many=True)
        for row in hub.db.records.find({"limit_above": old}, fields=["limit_above"]):
            hub.db.records.set(row["_id"], {"limit_above": [new if x == old else x for x in row["limit_above"]]})
    for m in hub.db.records.distinct("limit", {"limit": {"$gte": SEVERAL, "$lt": chr(ord(SEVERAL) + 1)}}):
        if now.keys() & set(refs_in(m)):
            hub.db.records.update({"limit": m}, {"$set": {"limit": SEVERAL + " ".join(sorted(now.get(x, x) for x in refs_in(m)))}}, many=True)


# ------------------------------------------------------------------------------------------------ the calls

class LimitsMixin:
    # ------------------------------------------------------------------ setting one
    def limit_refusal(self, member: dict, ref: str, kind: str, people=(), groups=()) -> list[str]:
        """Why ``member`` may not limit ``ref`` to these people and groups, in words for the page, one for each reason; [] when they may. It
        changes nothing and tells nobody, so a form asks it as it is filled in; :meth:`set_limit` asks it again. For someone who may not
        open the record it is refused as opening it is.

        The words, in this order:

        * who asks: "Only a person limits a record ...", "Emily Clark is not on the list of who may limit this controlled document",
          "You may not change this record, so you may not limit it";
        * what it is on: :data:`NEVER`;
        * who is on it: "Name at least one person or group", "There is nobody here by the id ...", "There is no group ...",
          "Nobody on it can sign in", "You are not on it yourself: you would no longer open it" (for :data:`CHANGE`: "... no longer change it").

        Before these, for a limit on seeing of a record whose own fields say it: :data:`OWN_FIELDS`."""
        ref, rec = self._limited_record(member, ref)
        why = self._may_not_limit(member, ref, rec) or (OWN_FIELDS if kind == SEE and self.fields_say_who(ref) else None)
        return [why] if why else self._limit_problems(member, kind, *_cleaned(people, groups))

    def set_limit(self, member: dict, ref: str, kind: str, people=(), groups=(), why: str = "", *, seen: str | None = None) -> Limit:
        """Limit ``ref`` to these people (member ids) and groups (group ids), or change who is on the limit it has: the whole list, as it is to
        be. ``Invalid`` with the reasons of :meth:`limit_refusal`; ``Denied``, on the track, for who may not, and for a person who isn't at a
        page of Nova's (:data:`AT_A_PAGE`); someone who may not open the record is refused as opening it is. ``seen``: the ``Limit.at`` the page
        showed ("" for none), so that two people who change it at once don't undo each other: ``Conflict`` when it is another one by now.

        One transaction with the marks on everything under it. Open work about it of whoever is now kept out goes back to its group."""
        from .hub import Invalid
        people, groups = _cleaned(people, groups)
        with self.db:
            ref, now = self._to_limit(member, ref, kind, seen, writes=True)
            if problems := self._limit_problems(member, kind, people, groups):
                raise Invalid("the limit has problems: " + "; ".join(problems), problems)
            if now and (sorted(now["people"]), sorted(now["groups"])) == (sorted(people), sorted(groups)):
                return _limit(ref, kind, now)
            return self.write_limit(member, ref, kind, people, groups, why)

    def lift_limit(self, member: dict, ref: str, kind: str, why: str = "", *, seen: str | None = None) -> None:
        """Take the limit of this kind off ``ref``. Whoever may change the limit may lift it, and as they set it: at a page. ``Invalid``
        when there is none."""
        from .hub import Invalid
        with self.db:
            ref, now = self._to_limit(member, ref, kind, seen, writes=True)
            if not now:
                raise Invalid("There is no such limit on it.")
            self.take_limit_off(member, ref, kind, why)

    def take_limit_off(self, actor: dict, ref: str, kind: str, why: str = "", *, cause: int | None = None) -> None:
        """Take a limit off with its marks and its event, and ask nobody: what :meth:`write_limit` is to setting one. Nothing where there is none."""
        with self.db:
            now = ((self.db.records.get(ref) or {}).get("limits") or {}).get(kind)
            if not now:
                return
            self.db.records.update({"_id": ref}, {"$unset": {f"limits.{kind}": ""}})
            if kind == SEE:
                mark(self, [ref])
                self._view_column(ref)
            self.track.append(actor, "limit.lifted", ref, cause=cause, data={"kind": kind, "people": [], "groups": [], "was": _who(now), "why": _why(why)})

    def write_limit(self, actor: dict, ref: str, kind: str, people, groups, why: str = "", *, cause: int | None = None, opened: Iterable[str] = (),
                    back: bool = True, stays: bool = False) -> Limit:
        """Write a limit on ``ref`` with its marks and its event, and ask nobody: for :meth:`set_limit`, which has, and for what decides by
        itself who may (what a record's own fields say, a space that is made limited). Never on what :meth:`never_limited`
        names, whoever asks. ``opened``: those of the people whom the organization's owner put on it (:meth:`open_limit`). ``back``: the open work of
        whoever is kept out goes back to its group; False where the caller gives it to somebody itself (``nova/seed_owner.py``). ``stays``: also where the record's own fields say
        who may see it, until they say something else (:meth:`_as_fields_say`)."""
        from .hub import Invalid, NotFound
        assert kind in KINDS, kind
        if self.never_limited(self.record_type_for_reading(ref.partition("/")[0])):
            raise Invalid(NEVER)
        people, groups = _cleaned(people, groups)
        with self.db:
            row = self.db.records.get(ref)
            if row is None:
                raise NotFound(f"there is no {ref}")
            was = (row.get("limits") or {}).get(kind)
            now = {"people": people, "groups": groups, "by": actor["id"], "at": stamped(), "why": _why(why), **({"opened": list(opened)} if opened else {}),
                   **({"until": said(self, row["data"])} if stays and self.fields_say_who(ref) else {})}
            lost = self._ids_on(was) - self._ids_on(now) if was else None   # (None: anybody who was let in till now)
            _first_one(self)
            self.db.records.update({"_id": ref}, {"$set": {f"limits.{kind}": now}})
            if kind == SEE and not was:
                mark(self, [ref])
                self._view_column(ref)
            seq = self.track.append(actor, "limit.changed" if was else "limit.set", ref, cause=cause, data={
                "kind": kind, **_who(now), **({"was": _who(was)} if was else {}), "why": now["why"]})
            if back and (lost is None or lost):
                self.work_goes_back(actor, covered(self, [ref]) if kind == SEE else {ref}, kind=kind, only=lost, cause=seq)
        return _limit(ref, kind, now)

    def limit_as(self, ref: str, of: Iterable[str], *, cause: int | None = None) -> None:
        """What somebody outside sends about records that are limited starts with the same limit (``nova/portal.py``): Nova writes on ``ref`` each
        limit on seeing that holds for one of ``of`` and does not hold for it by where it is kept. Of one limit it takes the people and the
        groups; of several, or where it has a limit already, the people who are on every one of them. Where that is nobody who can sign in, its own
        limit names nobody, and the policy owners are told that something came in (:meth:`_tell_nobody_opens`)."""
        held = holding(self, ref)
        each, there = ([r["limits"][SEE] for r in self.db.records.get_many(sorted(on)) if r] for on in (missing(self, holding(self, *of), on=ref), held))
        if not each and not there:
            return
        both = set.intersection(*map(self._can_sign_in, [*each, *there]))
        with self.db:
            if each:
                same = len(each) == 1 and ref not in held and (both or not there)
                people, groups = (each[0]["people"], each[0]["groups"]) if same else (sorted(both), [])
                self.write_limit(NOVA, ref, SEE, people, groups, "It was sent about a record that has this limit.", cause=cause, stays=True)
            if not both:
                self._tell_nobody_opens(own=bool(each))

    def _tell_nobody_opens(self, own: bool) -> None:
        """The organization's owner and each policy owner get a notice, one for all that comes in at one time, that something came in through the portal
        that nobody may open: when, and what to do. Not what it is, from whom, or about what: they may not open that either. ``own``: whether the
        limit on it is one that the owner can put somebody on (:meth:`stuck_limits`), and not only those of what it is kept in."""
        owners = self.organization_owners()
        do = ("The organization's owner puts one person on its limit, under “Limits nobody can open” in Setup, under Audit." if own else
              "Whoever is on one of these limits changes who is on it.")
        summary = (f"It came in at {clock.shown(stamped(), self.engine.zone())}. What it was sent about is limited, and nobody who can sign in is on every "
                   f"limit that holds for it. {do} For what comes in next, one person has to be on all of these limits.")
        others = [m for m in self.policy_owners() if m["id"] not in {o["id"] for o in owners}]
        told = {i["assignee"] for i in self.db.items.find({"kind": "notice", "assignee": {"$in": [m["id"] for m in (*owners, *others)]}, "says.summary": [summary]},
                                                          fields=["assignee"])}
        for to, where in ((owners, "/settings/limits" if own else "/team"), (others, f"/team/{owners[0]['id']}" if owners else "/team")):
            self._tell_approvers(NOVA, None, told, "Something came in through the portal that nobody may open", summary, where, to=to)   # (no cause: it would name the record)

    def limited_as_made(self, rt) -> bool:
        """Whether a record of the type may be limited as it is made: a space, which holds nothing yet that somebody could be kept from."""
        return bool(rt.space) and not self.fields_say_who(rt.id) and not self.never_limited(rt)

    def _limit_as_made(self, member: dict, rt, on: list[str]) -> tuple[list[str], list[str]]:
        """The people and groups that a space which a person makes is limited to from the start, or refused as :meth:`set_limit` refuses them, and by them alone
        and on a page, as there. It asks for no more than to make one: who may see it is part of what they say of it."""
        from .hub import Denied, Invalid
        if not self.limited_as_made(rt):
            raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} is limited on its page, once it is made")
        if member.get("kind") != "person" or acting.is_model(member):
            raise Denied("Only a person limits a record: no agent, no chat and no automation does.")
        self._at_a_page_only(member, rt.id)
        people, groups = _cleaned(*([x.partition(":")[2] for x in on if x.startswith(f"{k}:")] for k in ("member", "group")))
        if problems := self._limit_problems(member, SEE, people, groups):
            raise Invalid("the limit has problems: " + "; ".join(problems), problems)
        return people, groups

    def never_limited(self, rt) -> bool:
        """Whether records of the type have no limit, whoever asks: those Nova keeps itself (the members', the definitions'), the space Setup and
        everything kept in it. How the organization works is for everybody to read, and no limit may shut the policy owners out of it."""
        return bool(self.kept_record_refusal(rt)) or kept_in(rt, SETUP_TYPE)

    def _limited_record(self, member: dict, ref: str) -> tuple[str, dict]:
        """The record a limit is asked about, for someone who may open it; else refused as opening it is."""
        from .hub import NotFound
        ref = self.resolve_ref(ref) or ref
        what = f"open this {self._label_of(ref.partition('/')[0])}"
        self.require_listed(member, "view", ref, f"read {self.records_words(ref.partition('/')[0])}")
        rec = self.reached_record(member, ref, what)
        if rec is None:
            raise NotFound(f"there is no {ref}")
        return ref, rec

    def _to_limit(self, member: dict, ref: str, kind: str, seen: str | None, *, writes: bool = False) -> tuple[str, dict | None]:
        """The record, and the limit of this kind that it has, for someone who may set, change and lift it; and, when it ``writes``, who does it
        themselves at a page (:meth:`_at_a_page_only`)."""
        from .hub import Conflict, Denied, Invalid
        if kind not in KINDS:
            raise Invalid(f"{kind!r} is no kind of limit: say {' or '.join(KINDS)}")
        ref, rec = self._limited_record(member, ref)
        if why := self._may_not_limit(member, ref, rec):
            self.db.surviving(lambda: self.track.append(member, "access.denied", ref, data={"relation": "limiter", "what": "limit this record"}))
            raise Denied(why)
        if kind == SEE and self.fields_say_who(ref):
            raise Invalid(OWN_FIELDS)
        if writes:
            self._at_a_page_only(member, ref)
        now = ((self.db.records.get(ref) or {}).get("limits") or {}).get(kind)
        if seen is not None and seen != (now or {}).get("at", ""):
            raise Conflict("Somebody else changed this limit while you were at it. Nothing was saved: look at it again, then make your change.")
        return ref, now

    def _at_a_page_only(self, member: dict, ref: str) -> None:
        """Refused, and on the track, unless a person does it who is signed in on a page of Nova's (``acting.is_at_a_page``)."""
        from .hub import Denied
        if not acting.is_at_a_page(member):
            self.db.surviving(lambda: self.track.append(member, "access.denied", ref, data={"relation": "limiter", "what": "limit this record, not from a page"}))
            raise Denied(AT_A_PAGE)

    def _may_not_limit(self, member: dict, ref: str, rec: dict) -> str | None:
        """Why ``member``, who may open the record, may not limit it, or None: the first step of :meth:`may` that does not hold, in words."""
        from . import permissions
        step = self.may(member, "limit", rec).stopped
        if step is None:
            return "It was deleted: restore it first." if self.is_gone(rec) else None
        rtype = ref.partition("/")[0]
        if step.rule == permissions.PERSON:
            return "Only a person limits a record: no agent, no chat and no automation does."
        if step.rule == permissions.KEPT:
            return NEVER
        if step.rule == permissions.LIST and step.act == "limit":
            return f"{member['name']} is not on the list of who may limit this {self._label_of(rtype)}."
        return "You may not change this record, so you may not limit it."

    def _limit_problems(self, member: dict, kind: str, people: list[str], groups: list[str]) -> list[str]:
        """What is wrong with a limit to these people and groups that ``member`` sets, in words."""
        from .access_edit import EVERYONE
        if not people and not groups:
            return ["Name at least one person or group."]
        out = []
        for mid in people:
            m = self.db.members.get(mid)
            if m is None:
                out.append(f"There is nobody here by the id {mid}.")
            elif m.get("kind", "person") != "person":
                out.append(f"{m.get('name') or mid} is no person: only people are named on a limit, and anyone else by a group they are in.")
        out += [f"There is no group {g}." for g in groups if g != EVERYONE and not self._role_known(g)]
        if EVERYONE in groups:
            out.append("Everyone is no limit: lift it instead.")
        if out:
            return out
        on = self._can_sign_in({"people": people, "groups": groups})
        if not on:
            return ["Nobody on it can sign in."]
        return [] if member["id"] in on else [f"You are not on it yourself: you would no longer {'open' if kind == SEE else 'change'} it."]

    def _ids_on(self, limit: dict) -> set[str]:
        """The ids of everyone on a limit, by name or by a group."""
        gone, ids = self.undefined_role_ids(), set(limit["people"])
        for g in limit["groups"]:
            if g not in gone:
                ids |= {sub.removeprefix("member:") for (_, _, sub) in self.authz.read(obj=f"group:{g}", relation="member") if sub.startswith("member:")}
        return ids

    def _can_sign_in(self, limit: dict) -> set[str]:
        """The people on a limit, by name or by a group, who can sign in."""
        ids = self._ids_on(limit)
        return {m["id"] for m in self.db.members.find({"_id": {"$in": sorted(ids)}, "kind": "person", "status": "active"}, fields=["id"])} if ids else set()

    def anyone_kept_out(self) -> bool:
        """Whether there may be somebody who can't open a record they may read the type of: a type falls under a scope, or something is limited."""
        return bool(self.scoped_types()) or in_use(self)

    def limited_groups_beyond(self, actor: dict | None) -> set[str]:
        """The groups that a limit of either kind names on a record ``actor`` may not open, or, for one on changing it, may not change by
        that limit: whoever is given one of them can do there what ``actor`` can't (``Hub.beyond_roles``). None: those that any limit names."""
        out: set[str] = set()
        if not ever(self):
            return out
        reach = self.reach(actor)
        for kind in KINDS:
            for row in self.db.records.find({f"limits.{kind}.at": {"$exists": True}}, fields=["limits"]):
                named = set(row["limits"][kind]["groups"])
                if named - out and (not reach.is_on(row["limits"][kind]) or reach.keeps_from(row["_id"])):
                    out |= named
        return out

    def kept_closer(self, refs: Iterable[str], than: str) -> set[str]:
        """Of the records ``refs``, those that fewer may see than the record ``than``, by a limit on seeing that holds for them and not for it,
        unless everybody on one of its own is on that one too. What Nova writes in ``than``, or gives an agent to read for it, is there for
        everybody who opens it: it says nothing of them."""
        refs = [r for r in refs if r != than]
        if not refs or not in_use(self):
            return set()
        marks = {r["_id"]: r["limit"] for r in self.db.records.find({"_id": {"$in": [*refs, than]}, "limit": {"$gt": ""}}, fields=["limit"])}
        on = {m: dict(above(self, [m], "")) for m in set(marks.values())}
        its = on.get(marks.get(than), {})
        named = lambda x: {*x["people"], *(("group", g) for g in x["groups"])}   # noqa: E731
        lets_in = lambda x: any(named(one) <= named(x) for one in its.values())   # noqa: E731
        return {r for r in refs if r in marks and any(ref not in its and not lets_in(x) for ref, x in on[marks[r]].items())}

    # ------------------------------------------------------------------ showing one
    def limits_told(self, member: dict, ref: str, *, reach=None) -> Told:
        """What the page of ``ref`` shows ``member`` of its limits. Refused, for someone who may not open it, as opening it is."""
        ref, rec = self._limited_record(member, ref)
        row, reach = self.db.records.get(ref) or {}, reach or self.reach(member)
        own = row.get("limits") or {}
        every = above(self, [row["limit"]] if row.get("limit") else [], ref)
        over = [(on, x) for on, x in every if on != ref]
        told = [(on, x) for on, x in over if self.may(member, "view", on, reach=reach) and not self.kept_from(member, on, reach=reach)]
        return Told(see=_limit(ref, SEE, own[SEE]) if own.get(SEE) else None, change=_limit(ref, CHANGE, own[CHANGE]) if own.get(CHANGE) else None,
                    above=tuple(_limit(on, SEE, x) for on, x in told), above_unnamed=len(over) - len(told),
                    people=self._who_sees(rec, [x for _, x in every]) if every else None, may=self._may_not_limit(member, ref, rec) is None,
                    by_fields=self.fields_say_who(ref))

    def _who_sees(self, rec: dict, limits: list[dict]) -> frozenset[str]:
        """The people who can see a record that these limits hold for: on each of them, and let in by everything else that is asked."""
        on = set.intersection(*(self._can_sign_in(x) for x in limits))
        return frozenset(m["id"] for m in self.members_by_id(sorted(on)) if m is not None and self.may(m, "view", rec))

    def limits_told_of(self, member: dict, recs: list[dict], *, reach=None) -> dict[str, str]:
        """For a page of records the member is shown, by ``Type/id``: the mark of the nearest limit on seeing that holds for each, and "" where none
        does, read in one query. A lock goes beside a row whose mark is another than that of the row above it, or of the page it stands on. A mark
        is compared and never shown: it may name what the member can't open."""
        refs = [f"{r['resourceType']}/{r['id']}" for r in recs]
        on = {r["_id"]: r["limit"] for r in self.db.records.find({"_id": {"$in": refs}, "limit": {"$gt": ""}}, fields=["limit"])} if refs and in_use(self) else {}
        return {ref: on.get(ref, "") for ref in refs}

    def newly_kept_out(self, member: dict, ref: str, kind: str, people=(), groups=()) -> dict:
        """What the panel says before it saves: ``{"loses": [names], "gains": [names], "work": [titles], "nobody": [titles], "records": [keys]}``.
        ``loses`` and ``gains``: who can see (or change) the record now and no longer would, and who newly would. The rest is of what is under
        way about it or about what is under it (``Hub.work_newly_kept``): the open work of somebody who is kept out, which goes back to its
        group; the open work that nobody who takes it could do any more; and the other unfinished records that somebody who is kept out has,
        which go to whoever has what is above them. For who may limit it alone, and only what they may read. With nobody named, for lifting
        the limit."""
        ref, _ = self._to_limit(member, ref, kind, None)
        new = dict(zip(("people", "groups"), _cleaned(people, groups)))
        act, rule = ("view", "limit") if kind == SEE else ("edit", "limit on changing")
        loses, gains = [], []
        for m in self.members("person"):
            if m["status"] != "active":
                continue
            steps = self.may(m, act, ref, every=True).steps
            now, rest = all(s.ok for s in steps), all(s.ok for s in steps if not (s.rule == rule and s.of == ref))
            then = rest and (not (new["people"] or new["groups"]) or self.reach(m).is_on(new))
            if now != then:
                (loses if now else gains).append(m["name"])
        return {"loses": sorted(loses), "gains": sorted(gains),
                **self.work_newly_kept(member, ref, kind, new if new["people"] or new["groups"] else None)}

    # ------------------------------------------------------------------ nobody left on one (the organization's owner)
    def stuck_limits(self, member: dict) -> list[Stuck]:
        """The limits that none of its people can sign in for any more, for the organization's owner; [] for anyone else. The owner may not
        open what they are on, and isn't told what it is called."""
        if not self._may_open_limits(member):
            return []
        out = []
        for kind in KINDS:
            for row in self.db.records.find({f"limits.{kind}.at": {"$exists": True}}, fields=["type", "key", "limits"]):
                limit = row["limits"][kind]
                if not self._can_sign_in(limit):
                    out.append(Stuck(_limit(row["_id"], kind, limit), self._label_of(row["type"]), row.get("key") or "", self._names_on(limit)))
        return sorted(out, key=lambda s: (s.limit.at, s.limit.on, s.limit.kind))

    def open_limit(self, member: dict, ref: str, kind: str, person: str, why: str) -> Limit:
        """The owner puts one ``person`` who can sign in (themselves, or anyone) on a limit in :meth:`stuck_limits`, beside those on it.
        ``Denied`` for anyone but the owner at a page, and as long as somebody on it can sign in; ``Invalid`` without a reason. It is in the
        record's History, and the policy owners get a notice, which names the type and the key to those who may open it. Where the record's own fields say who
        may see it, they are on it until these name somebody who can sign in (:meth:`_as_fields_say`)."""
        from .hub import Denied, Invalid
        if not self._may_open_limits(member):
            self.db.surviving(lambda: self.track.append(member, "access.denied", ref, data={"what": "put somebody on a limit"}))
            raise Denied("Only the organization's owner puts somebody on a limit that nobody can open any more.")
        self._at_a_page_only(member, ref)
        with self.db:
            row = self.db.records.get(self.resolve_ref(ref) or ref) or {}
            now = (row.get("limits") or {}).get(kind)
            if not now or self._can_sign_in(now):   # (the same for a record with no such limit, one that is not stuck, and none at all)
                raise Denied("There is no such limit that nobody can open any more: whoever is on it changes it.")
            if not _why(why):
                raise Invalid("Say why: the reason is kept with the record.")
            who = self.db.members.get(person)
            if who is None or who.get("kind", "person") != "person" or who.get("status") != "active":
                raise Invalid("Name one person who can sign in.")
            new = {**now, "people": [*now["people"], *([person] if person not in now["people"] else [])], "by": member["id"], "at": stamped(), "why": _why(why),
                   **({"opened": [*now.get("opened", ()), person]} if kind == SEE and self.fields_say_who(row["_id"]) else {})}
            self.db.records.update({"_id": row["_id"]}, {"$set": {f"limits.{kind}": new}})
            seq = self.track.append(member, "limit.opened", row["_id"], data={"kind": kind, "person": person, "why": new["why"]})
            from . import notices   # (it reads visibility, which reads this module)
            on = [" on the ", *([f"{self._label_of(row['type'])} "] if row.get("key") else []), notices.key(row["_id"]), f": {new['why']}"]
            self._tell_approvers(member, seq, set(), [notices.who({**who, "id": person}), " was put on a limit that nobody could open any more"],
                                 [notices.who(member), " did it as the organization's owner,", notices.when(on, f" on {notices.RECORD}.", opens=[row["_id"]])],
                                 f"/track?actor={member['id']}")   # (what they did, as far as the reader may read it: the page of these limits is the owner's alone)
        return _limit(row["_id"], kind, new)

    def _may_open_limits(self, member: dict) -> bool:
        return member.get("kind") == "person" and member.get("status") == "active" and not acting.is_model(member) and self.is_organization_owner(member)

    def _names_on(self, limit: dict) -> tuple[str, ...]:
        ids = {*limit["people"], *(sub.removeprefix("member:") for g in limit["groups"] for (_, _, sub) in self.authz.read(obj=f"group:{g}", relation="member"))}
        return tuple(sorted(m.get("name") or m["_id"] for m in self.db.members.find({"_id": {"$in": sorted(ids)}}, fields=["name"])))

    # ------------------------------------------------------------------ what a record's own fields say
    def fields_say_who(self, ref: str) -> bool:
        """Whether the fields of a record of this type (a ``Type/id``, or a type) say who may see it (``[members]``)."""
        from .reach import plan_of
        return bool(plan_of(self).scopes.get(ref.partition("/")[0]))

    def _as_fields_say(self, row: dict) -> dict | None:
        """The limit on seeing that a record is to have by its own fields: ``{"people", "groups"}``, or None. Whoever the organization's owner put on it
        is on it (``opened``) until the fields name somebody who can sign in. One that was set on its page before it could only be set by the fields
        (``until``: what they said then) stays as it is until they say something else."""
        want, now = said(self, row["data"]), (row.get("limits") or {}).get(SEE) or {}
        if "until" in now and _alike(now["until"], want):
            return now
        opened = now.get("opened")
        if want is None or not opened or self._can_sign_in(want):
            return want
        return {**want, "people": list(dict.fromkeys([*want["people"], *opened])), "opened": opened}

    def limit_as_said(self, actor: dict, rec: dict, *, cause: int | None = None, back: bool = True) -> None:
        """A version of a record was written whose own fields say who may see it: its limit on seeing is what they come to now. In the transaction of
        the write, by whoever wrote it. Nothing for a record of any other type. ``back``: as :meth:`write_limit` has it."""
        if not self.fields_say_who(rec["resourceType"]):
            return
        ref = f"{rec['resourceType']}/{rec['id']}"
        row = self.db.records.get(ref)
        want, now = self._as_fields_say(row), (row.get("limits") or {}).get(SEE)
        if want is None:
            self.take_limit_off(actor, ref, SEE, cause=cause)
        elif not _alike(now, want):
            self.write_limit(actor, ref, SEE, want["people"], want["groups"], cause=cause, opened=want.get("opened", ()), back=back)

    def _limits_as_said(self) -> None:
        """The limits that records have by their own fields are what the types in force make of these, whatever the types said before. A type that
        names such fields: its records are limited to who is in them, in every state and also when they were deleted. One that no longer does: its
        records stay limited to the same people and groups, and that is a limit of theirs like any other. Who may see what is as it was either way.

        In the transaction that puts the types in force, or as Nova opens. The first time, Nova itself went by the fields before: nobody is newly kept
        out, so no work goes back to anybody."""
        from .reach import plan_of
        now = {t: [m.path, m.restricted_path, m.roles_path, sorted(m.override)] for t, m in sorted(plan_of(self).scopes.items()) if m}
        was, names, here = self.db.get_setting(SAID), self.type_renames(), self.record_types()
        before = {names.get(t, t): v for t, v in (was or {}).items()}
        now.update({t: v for t, v in before.items() if t not in here})   # (one that is not in force now says nothing else)
        if was == now:
            return
        with self.db:
            for t in sorted(before.keys() - now.keys()):
                self._limits_of_their_own(t)
            changed = [ref for t in now if before.get(t) != now[t] for ref in self._limit_all_as_said(t, first=was is None)]
            if changed:
                mark(self, changed)
            self.db.set_setting(SAID, now)
            if changed and was is not None:
                self.work_goes_back(NOVA, covered(self, changed))

    def _limit_all_as_said(self, t: str, first: bool = False) -> list[str]:
        """Give every record of the type the limit on seeing that its fields say, or none, without the marks. Returns those that had another. ``first``:
        till now somebody had to be let in by the fields and by the limit that was set beside them, so only who is on both is on the one there is now."""
        out = []
        for row in self.db.records.find({"type": t}, sort=[("_id", 1)], fields=["data", "limits"]):
            want, now = self._as_fields_say(row), (row.get("limits") or {}).get(SEE)
            if want is None and not now or want is not None and _alike(now, want):
                continue
            if not out:
                _first_one(self)
            out.append(row["_id"])
            put = want and {**want, "by": NOVA["id"], "at": stamped(), "why": ""}
            if first and now:
                put = {**now, "until": want} if want is None else {**self._on_both(want, now), "by": NOVA["id"], "at": stamped(), "why": now["why"], "until": want}
            self.db.records.update({"_id": row["_id"]}, {"$set": {f"limits.{SEE}": put}} if put else {"$unset": {f"limits.{SEE}": ""}})
            if not (put and now and _alike(put, now)):
                self.track.append(NOVA, "limit.changed" if put and now else "limit.set" if put else "limit.lifted", row["_id"], data={
                    "kind": SEE, **_who(put or {"people": [], "groups": []}), **({"was": _who(now)} if now else {}), "why": (put or {}).get("why", "")})
        return out

    def _on_both(self, a: dict, b: dict) -> dict:
        """The people and groups of one limit that lets in who is on both of these: each group that is on both, and by name whoever else is on each of them,
        by name or by a group, as the groups are now."""
        groups = [g for g in a["groups"] if g in b["groups"]]
        both, by_group = self._ids_on(a) & self._ids_on(b), self._ids_on({"people": [], "groups": groups})
        return {"people": sorted(both - by_group | set(a["people"]) & set(b["people"])), "groups": groups}

    def _limits_of_their_own(self, t: str) -> None:
        """The type no longer says that its records' fields say who may see them: each limit there is stays, as one that is set on the record's page."""
        rt = self.record_type_for_reading(t)
        why, at = f"It was a private {schema.mid_sentence(rt.label if rt is not None else t)}.", stamped()
        flt = {"type": t, f"limits.{SEE}.at": {"$exists": True}}
        rows = self.db.records.find(flt, sort=[("_id", 1)], fields=["limits"])
        if rows:
            self.db.records.update(flt, {"$set": {f"limits.{SEE}.{k}": v for k, v in (("by", NOVA["id"]), ("at", at), ("why", why))},
                                         "$unset": {f"limits.{SEE}.opened": "", f"limits.{SEE}.until": ""}}, many=True)
        for row in rows:
            who = _who(row["limits"][SEE])
            self.track.append(NOVA, "limit.changed", row["_id"], data={"kind": SEE, **who, "was": who, "why": why})

    # ------------------------------------------------------------------ kept as the records are
    def _limits_follow(self, ref: str, before: dict, rec: dict) -> set[str]:
        """A record is kept elsewhere: it leaves the limits above where it was and comes under those above where it is, with all that is under
        it. Its own stay. In the transaction that moves it. Returns what is marked anew (:func:`mark`)."""
        return mark(self, [ref], moved=True) if named_above(self, before) != named_above(self, rec) and in_use(self) else set()

    def _limits_carried(self, old: str, was: dict, new: str) -> set[str]:
        """A record became another one (``convert_record``): its limits are the new one's, where that has none of the kind, and what was marked
        by the old ref is marked by the new one. Returns what is marked anew (:func:`mark`)."""
        mine = {k: v for k, v in (was.get("limits") or {}).items() if v}
        have = (self.db.records.get(new) or {}).get("limits") or {}
        if mine:
            self.db.records.set(new, {"limits": {**mine, **have}})
        if mine or in_use(self):
            renamed(self, {old: new})
            return mark(self, [new])
        return set()

    def _limits_ready(self) -> None:
        """Every row says of the limits above it what the types in force make of where it is kept: worked out anew once they say otherwise."""
        said = self.db.get_setting(EVER)
        if said is None or said is False and _any_of(self, *KINDS):   # (never back to False: another process may be writing one)
            with self.db:
                if _any_of(self, *KINDS):
                    _first_one(self)
                else:
                    self.db.set_setting(EVER, False)
            self._defs.pop(("a limit was set",), None)   # (it may have been asked for before)
        now = stamp(self)
        if (self.db.get_setting("records_limited") or "") == now:
            return
        with self.db:
            if in_use(self):
                give(self)
            self.db.set_setting("records_limited", now)

    def limit_marks_problems(self) -> list[str]:
        """What ``verify`` finds wrong with limits: a mark that is not what the records say, which would show or hide the wrong ones, a limit
        that is not as the track has it, and one that is not what the record's own fields say, where these say it."""
        over, bad, limited = _Over(self), [], {}
        if in_use(self) or self.db.records.find_one({"limit": {"$gt": ""}}, fields=["_id"]):
            for rows in _every_row(self):
                bad += [r["_id"] for r in rows if over.columns(r) != {k: r[k] for k in ("limit", "limit_above") if r.get(k)}]
        for row in self.db.records.find({"$or": [{f"limits.{k}.at": {"$exists": True}} for k in KINDS]}, fields=["limits"]):
            limited.update({(row["_id"], k): (set(v["people"]), set(v["groups"])) for k, v in row["limits"].items()})
        had: dict[tuple[str, str], tuple[set, set]] = {}
        named = lambda ref: now["_id"] if (now := self.row_of(ref)) else ref   # noqa: E731
        told = self.db.events.find_one({"action": {"$in": list(EVENTS)}}, fields=["_id"]) is not None
        for e in self.db.events.find({"action": {"$in": [*EVENTS, "record.converted"]}}, sort=[("seq", 1)], fields=["subject", "action", "data"]) if told else ():
            d = e["data"]
            if e["action"] == "record.converted":   # it took its limits with it, where it had none of the kind
                for k in KINDS:
                    was = had.pop((named(d["from"]), k), None)
                    if was:
                        had.setdefault((named(e["subject"]), k), was)
                continue
            key = (named(e["subject"]), d["kind"])
            if e["action"] == "limit.lifted":
                had.pop(key, None)
            elif e["action"] == "limit.opened":
                had[key] = (had.get(key, (set(), set()))[0] | {d["person"]}, had.get(key, (set(), set()))[1])
            else:
                had[key] = (set(d["people"]), set(d["groups"]))
        odd = sorted({ref for ref, k in had.keys() | limited.keys() if had.get((ref, k)) != limited.get((ref, k)) and self.db.records.exists({"_id": ref})})
        from .reach import plan_of
        own = [r["_id"] for r in self.db.records.find({"type": {"$in": sorted(t for t, m in plan_of(self).scopes.items() if m)}}, fields=["data", "limits"])
               if not _alike((r.get("limits") or {}).get(SEE), self._as_fields_say(r))]
        names = lambda refs: f"{', '.join(refs[:3])}{'...' if len(refs) > 3 else ''}"   # noqa: E731
        return [*(["records: some are limited, and the setting that says whether any ever was says no, so none of these limits holds"]
                  if limited and not ever(self) else []),
                *([f"records: {len(bad)} say otherwise than what they are kept under which limits hold for them ({names(bad)})"] if bad else []),
                *([f"records: the limits of {len(odd)} are not the ones the track has ({names(odd)})"] if odd else []),
                *([f"records: {len(own)} are limited to others than their own fields say ({names(own)})"] if own else [])]


def _cleaned(people, groups) -> tuple[list[str], list[str]]:
    ids = lambda xs, prefix: list(dict.fromkeys(str(x).removeprefix(prefix) for x in xs or () if x))   # noqa: E731
    return ids(people, "member:"), ids(groups, "group:")


def _alike(a: dict | None, b: dict | None) -> bool:
    """Whether two limits, or none, have the same people and groups on them."""
    return (a is None) == (b is None) and (a is None or all(set(a[k]) == set(b[k]) for k in ("people", "groups")) and a.get("opened") == b.get("opened"))


def _who(limit: dict) -> dict:
    return {"people": list(limit["people"]), "groups": list(limit["groups"])}


def _why(text: str) -> str:
    return " ".join(str(text or "").split())[:500]


def _limit(ref: str, kind: str, x: dict) -> Limit:
    return Limit(ref, kind, tuple(x["people"]), tuple(x["groups"]), x["by"], x["at"], x.get("why") or "")
