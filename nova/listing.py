"""A list's filters and sort, taken from its address, and the filters a member saves.

    /records/Task?f.status=open,review&f.assignee=me&f.due=2026-01-01..2026-02-01&sort=-priority

``f.<field>`` is a field of the type, by its name; what follows ``=`` is one of:

    a,b          any of these (a list field: holds any of them)
    !a,b         none of these
    lo..hi       from lo to hi, both ends in (a number, decimal, date or time); ``lo..`` and ``..hi`` leave one end open
    none         the field is empty            !none   the field is filled

``me`` is the reader (a member field), ``today`` is the organization's date (a date field). A reference field is given a
record the way a person names one: its address (``Type/id``), its key (``PRJ-1``), its code (``WEB``) or its name
(``Website refresh``), found among the records the reader may read; a value that names none, or more than one, is left
out and the list says so in words, with the keys of those it could be. The filter is then kept as the records' addresses
(a rename does not break it), and its chip says their names. A date given for a time
field is the whole of that day. Several ``f.`` filters must all hold; ``sort=field`` is ascending and ``sort=-field``
descending (a choice sorts in the order its choices are listed), records with no value for it last.

Each filter is a condition ``views_query.Where`` turns into a database expression (``expr.py``'s own nodes, with the
values as data, never text to parse): the database finds the records, nothing is filtered in Python. A reader never
filters or sorts on a field they may not read (its data class), and a value a restriction withholds from them is null
to the filter as it is to a view; a filter on such a field is left out, and the list says so. One filter is one field
and one test: a question over several fields and types is a query, whose language is ``nova/query.py`` (it reads fields
through :class:`Columns` as this does, and the list's page opens its filters as one).

A member keeps at most ``MAX_SAVED`` saved filters (``members.prefs.filters``): a name, a record type they may read,
and the address's filters and sort. Nothing else of the list is kept, and the track says which filter, never its
values. A saved filter belongs to the list it was saved on, that type's own list and no other (one saved on Bugs is
not offered on Stories, nor on the list of the type above them): that list offers them. One saved on the list of what a
space holds is under that space in the left panel (``nova/panel.py``), and their page (``/me/filters``) keeps them all.
"""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass, field as dfield
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from . import ids as newid
from . import schema, state_keys, visibility
from . import views_query as vq
from .person_paths import BY_NAME, every, person_field
from .setup_space import SAYS, SETUP_REF, SETUP_TYPE

PREFIX = "f."
MAX_SAVED = 20
MAX_VALUES = 20
MAX_NAME = 60
FILTER_TYPES = ("string", "choice", "boolean", "number", "decimal", "date", "datetime", "member", "reference")
RANGE_TYPES = ("number", "decimal", "date", "datetime")
SORT_TYPES = ("string", "choice", "boolean", "number", "decimal", "date", "datetime")
ME = "me"
TODAY = "today"
REVISING = "__being_revised"  # the virtual column that tests a record is being revised (the status filter's value "revising")
REVISING_WORDS = ("revising", "being revised")


@dataclass
class Chip:
    """One filter: the address's key (``f.status``), what was typed, and what it says in words."""
    key: str
    text: str
    field: dict
    words: str
    unresolved: bool = False  # a value that cannot be applied: the list shows none until it is corrected


@dataclass
class Listing:
    chips: list[Chip] = dfield(default_factory=list)
    sort: tuple[dict, bool] | None = None  # the field, and whether it runs high to low
    problems: list[str] = dfield(default_factory=list)  # what was left out or matches nothing, and why
    match: dict | None = None  # the database condition (the filters, all of them)
    order: dict | None = None  # the database sort: ``{"_k": the key's expression, "dir": 1 | -1}``

    @property
    def active(self) -> bool:
        return bool(self.chips or self.sort)

    def query(self) -> dict:
        """The address's own parts that make this list, in order."""
        out = {c.key: c.text for c in self.chips}
        if self.sort:
            out["sort"] = ("-" if self.sort[1] else "") + self.sort[0]["name"]
        return out


def encode(query: dict) -> str:
    return urllib.parse.urlencode(query, safe=",:!.~")


def is_filter_key(k: str) -> bool:
    return k.startswith(PREFIX) or k == "sort"


# ------------------------------------------------------------------------------------------------ what may be used
def _kin(hub, rt) -> list[str]:
    return list(hub.family(rt.id)) or [rt.id]


def filterable(hub, member, rt) -> list[dict]:
    """The fields of ``rt`` a reader may filter by: a plain field they may read, in the type and any type under it, and whom every
    record names (its assignee, its reporter)."""
    rt = _viewed(hub, rt)
    return [f for f in (*rt.fields, *every(rt)) if f["type"] in FILTER_TYPES and "*" not in f["path"] and f.get("show", True) is not False
            and not _hidden(hub, member, rt, f)]


def _viewed(hub, rt):
    """``rt``, with a field for its records' state where no field of it says it (``state_keys.viewed``)."""
    top = (rt.lifecycle or {}).get("path", schema.STATE_KEY).split(".")[0]
    if not getattr(rt, "id", "") or any(f["path"].split(".")[0] == top for f in rt.fields):
        return rt
    return state_keys.viewed(hub, rt.id) or rt


def sortable(hub, member, rt) -> list[dict]:
    return [f for f in filterable(hub, member, rt) if f["type"] in SORT_TYPES and not f.get("list")]


def _hidden(hub, member, rt, f: dict) -> bool:
    """Whether the reader is not shown the field, in the type or any type under it: its scheme is not theirs to view, or it
    holds a file's words and they are an agent kept from those (``visibility.from_files``)."""
    return any(visibility.hides_path(hub, member, t, f["path"]) for t in _kin(hub, rt)) \
        or any(g["path"] == f["path"] for t in _kin(hub, rt) for g in visibility.from_files(hub, member, hub.record_type(t)))


def _find(rt, name: str) -> dict | None:
    own = next((f for f in rt.fields if name in (f["name"], f["path"])), None)
    return own or (person_field(rt, name) if name in BY_NAME else None)


# ------------------------------------------------------------------------------------------------ values
class _Bad(ValueError):
    """A value that cannot be used, in words. ``plain``: the same with no record named, for a reader who is told no record's name."""

    def __init__(self, words: str, plain: str = ""):
        super().__init__(words)
        self.plain = plain or words


def _day(text: str) -> str:
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise _Bad(f"{text!r} is not a date (write it 2026-01-31)") from None


def _next_day(day: str) -> str:
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


def _state_paths(rt) -> tuple:
    """Where a record of ``rt`` may keep its state: its lifecycle's field, or where its workflow's states are kept (``status``)."""
    if not getattr(rt, "id", ""):
        return ()
    return (rt.lifecycle["path"],) if rt.lifecycle else (schema.STATE_KEY,)


class _Reader:
    """What one field's values mean: the typed text as the value to compare with."""

    def __init__(self, hub, member, rt, f: dict, today: str):
        self.hub, self.member, self.rt, self.f, self.today = hub, member, rt, f, today
        self.t = f["type"]
        self.canon: str | None = None
        lc = rt.lifecycle or {}
        # the status of a type that has a revision in force: "being revised" is a value of it beside its states
        self.revisable = bool(lc.get("in_use") and lc.get("revising") and f["path"] == lc.get("path"))
        # (a reader of what is no type's field, asked of any record, is given no type)
        flows = state_keys.of(hub, member, rt) if f["path"] in _state_paths(rt) else None
        self.flows = flows if flows is not None and f["path"] == flows.path(rt) else None   # a state of a workflow's own is filtered by its key

    def value(self, text: str):
        text, t, f = text.strip(), self.t, self.f
        if not text:
            raise _Bad("a value is missing")
        if len(text) > 200:
            raise _Bad("a value is longer than 200 characters")
        if t in ("string",):
            return text
        if t == "choice" and self.flows is not None and (self.flows or "/" in text):
            try:
                keys = self.flows.resolve(text)
            except state_keys.Ambiguous as exc:
                raise _Bad(str(exc)) from None
            if keys:
                return keys[0]
        if t == "choice":
            choices = f.get("choices") or []
            if not choices:
                if self.flows:   # a status that is workflows' own states alone, and none of them is called that
                    raise _Bad(f"no state is called {text!r}: say {' or '.join(sorted(k for k, *_ in self.flows.options()))}")
                return text
            hit = next((c for c in choices if c == text or str(c).lower() == text.lower()), None)
            if hit is None:
                raise _Bad(f"{text!r} is not one of its choices ({', '.join(map(str, choices))})")
            return hit
        if t == "boolean":
            low = text.lower()
            if low in ("true", "yes", "1"):
                return True
            if low in ("false", "no", "0"):
                return False
            raise _Bad(f"{text!r} is not yes or no")
        if t in ("number", "decimal"):
            try:
                n = Decimal(text)
            except InvalidOperation:
                raise _Bad(f"{text!r} is not a number") from None
            if not n.is_finite():
                raise _Bad(f"{text!r} is not a number")
            return n
        if t in ("date", "datetime"):
            if text.lower() == TODAY:
                return self.today
            if len(text) == 10:
                return _day(text)
            if t == "datetime" and len(text) > 10 and text[10] == "T":
                _day(text[:10])
                return text
            raise _Bad(f"{text!r} is not a " + ("date or a time" if t == "datetime" else "date") + " (write it 2026-01-31)")
        if t == "member":
            who = self.member["id"] if text.lower() == ME else text.removeprefix("member:")
            if self.hub.db.members.get(who) is None:
                raise _Bad(f"there is no member {text!r}")
            return who  # as a member field keeps it: the id (a view's ``me`` is the same)
        if t == "reference":
            return self._record(text)
        raise _Bad("it cannot be filtered")  # not reached: FILTER_TYPES

    def _exists(self, t: str, rid: str, members, listed: bool = False) -> bool:
        """Whether the address ``t/rid`` is a record (or a person) the reader may read: one they may not read is, to
        them, no record there. ``listed``: and one a list has, not put aside."""
        from .hub import HubError
        hub = self.hub
        if t in members:
            return hub.db.members.get(rid) is not None
        try:
            # (the hub's own automation reads every record, as ``search_records`` and ``face_of`` take it to: no line of a specification is of it)
            if not visibility._sees_all(self.member) and not hub.may_read(self.member, t):
                return False
            rec = hub.records.read(t, rid)
            if listed and hub.is_gone(rec):
                return False
            # one a restriction withholds whole from them is, to them, no record there (read as the record page reads it)
            return bool(rec and not (visibility.withheld(hub.redact(self.member, rec)) or {}).get("whole"))
        except HubError:
            return False

    def _record(self, text: str, listed: bool = False, whole: bool = False) -> str:
        """The address (``Type/id``) of the one record ``text`` names: that address, a key or an own number (``PRJ-1``),
        a code (``WEB``), or a name, found among the records the reader may read that the field may point at. A name
        that no record has, or that more than one has, is refused in words. No name finds a record that is put aside; its
        address and its key do, for the records that still name it, unless ``listed``. ``whole``: not by a part of its name, or by its other words."""
        from .hub import HubError
        hub, member, f = self.hub, self.member, self.f
        members = hub.member_types()
        if "/" in text:
            t, _, rid = text.partition("/")
            if schema.REF_TEXT.fullmatch(text) and (hub.record_type(t) or t in members):
                if self._exists(t, rid, members, listed):
                    return hub.own_ref(text)
                kind = hub.record_type(t)
                raise _Bad(f"no {schema.mid_sentence(kind.label) if kind else 'record'} has the address {text!r}: write its "
                           f"name, its key or its code, or pick one from the list")
        targets = hub.concrete(f["target"])
        anywhere = "*" in targets
        kin = {k for t in targets if t != "*" for k in (hub.family(t) if hub.record_type(t) else [t])}
        hit = hub.find_listed(member, text) if listed else hub.find_key(member, text)
        if hit and hit.get("ref") and (anywhere or hit["ref"].split("/", 1)[0] in kin) \
                and self._exists(hit["ref"].split("/", 1)[0], hit["ref"].split("/", 1)[1], members):
            return hit["ref"]
        low = text.lower()
        found: dict[str, dict] = {}
        exact: list[str] = []
        for t in ([None] if anywhere else [t for t in targets if t not in members and hub.record_type(t)]):
            try:
                rows = hub.search_records(member, t, limit=50, text=text, as_seen=True)
            except HubError:  # a type they may not read: nothing there for them
                continue
            for r in rows:
                if r.get("resourceType") and r.get("id") and not (visibility.withheld(r) or {}).get("whole"):
                    found.setdefault(f"{r['resourceType']}/{r['id']}", r)
        for ref, r in found.items():
            rt = hub.record_type(r["resourceType"])
            code = schema.first(r, rt.code_field["path"]) if rt is not None and rt.code_field else None
            names = {hub.title(r).strip().lower(), hub.short_title(r).strip().lower(), str(code or "").lower(),
                     str(hub.key_of(ref) or "").lower(), str(r["id"]).lower()}
            if low in names:
                exact.append(ref)
        if named := [t for t in targets if t in members]:  # a person: by their id or their name
            kinds = {t: k for k, t in hub.member_kind_types().items()}
            exact += [f"{t}/{m['id']}" for t in named for kind in [kinds.get(t, "person")] if kind == "person" or t in f["target"]
                      for m in hub.members(kind) if low in (m["id"].lower(), m["name"].lower())]
        if not exact and anywhere and low == SAYS["name"].lower() and hub.setup_type() is not None and hub.may_read(member, SETUP_TYPE):
            exact = [SETUP_REF]   # (a search of everything leaves it out; a record of the organization's own by that name is the one meant)
        hits = list(dict.fromkeys(exact if whole else exact or found))
        kinds = {t for t in targets if t != "*"}
        kinds = kinds if not kinds <= set(hub.types_of_members()) else {*f["target"]}   # (of every member: "member")
        one = hub.record_type(next(iter(kinds))) if len(kinds) == 1 else None
        what = schema.mid_sentence(one.label) if one is not None else "record"
        many = schema.mid_sentence(one.plural) if one is not None else "records"
        plain = f"{text!r} is not the name of exactly one {what}"
        if not hits:
            raise _Bad(f"no {what} is called {text!r}: write its name, its key or its code, or pick one from the list", plain)
        if len(hits) > 1:
            named = ", ".join(self._words(h) for h in hits[:5]) + (f" and {len(hits) - 5} more" if len(hits) > 5 else "")
            raise _Bad(f"{len(hits)} {many} match {text!r} ({named}): write its key, or pick one from the list", plain)
        return hits[0]

    def node(self, text: str):
        """The condition of ``text`` over the field, and its words. ``self.canon`` is the text to keep when it is
        better said otherwise (a reference named by its name, kept as its address); None: as typed."""
        f, t = self.f, self.t
        path = ("path", "record." + f["path"])
        many = bool(f.get("list"))
        neg = text.startswith("!")
        body = text[1:].strip() if neg else text.strip()
        if not body:
            raise _Bad("a value is missing")
        if body.lower() == "none":
            empty = ("or", ("cmp", "==", path, ("lit", None)),
                     ("cmp", "==", path, ("list", []) if many else ("lit", "")))
            return (("not", empty) if neg else empty), ("filled" if neg else "empty")
        if ".." in body and t in RANGE_TYPES and "," not in body:
            if many:
                raise _Bad("a list is not filtered by a range")
            lo, _, hi = (x.strip() for x in body.partition(".."))
            if not lo and not hi:
                raise _Bad("a range needs a start or an end")
            lo_v = self.value(lo) if lo else None
            hi_v = self.value(hi) if hi else None
            if lo_v is not None and hi_v is not None and lo_v > hi_v:
                raise _Bad(f"{lo} is after {hi}")
            parts = []
            if lo_v is not None:
                parts.append(("cmp", ">=", path, ("lit", lo_v)))
            if hi_v is not None:
                whole = t == "datetime" and len(hi_v) == 10  # a day: up to the end of it
                parts.append(("cmp", "<", path, ("lit", _next_day(hi_v))) if whole
                             else ("cmp", "<=", path, ("lit", hi_v)))
            node = parts[0] if len(parts) == 1 else ("and", parts[0], parts[1])
            words = f"{lo} to {hi}" if lo and hi else (f"from {lo}" if lo else f"up to {hi}")
            return (("not", node) if neg else node), ("not " if neg else "") + words
        if ".." in body and t not in RANGE_TYPES:
            raise _Bad("only a number, date or time is filtered by a range")
        raw = [v.strip() for v in body.split(",") if v.strip()]
        if not raw:
            raise _Bad("a value is missing")
        if len(raw) > MAX_VALUES:
            raise _Bad(f"at most {MAX_VALUES} values")
        if t == "reference" and len(raw) > 1:  # a name with a comma in it: the whole of it, if it names one record
            try:
                raw = [self._record(body)]
            except _Bad:
                pass
        nodes, shown, kept = [], [], []
        for r in raw:
            if self.revisable and r.lower() in REVISING_WORDS:  # the records being revised, whose draft they are shown
                nodes.append(("cmp", "==", ("path", "record." + REVISING), ("lit", True)))
                shown.append("being revised")
                continue
            v = self.value(r)
            kept.append(v)
            shown.append(ME if t == "member" and r.lower() == ME else self._words(v))
            if t == "datetime" and isinstance(v, str) and len(v) == 10:  # a day: any time in it
                nodes.append(("and", ("cmp", ">=", path, ("lit", v)), ("cmp", "<", path, ("lit", _next_day(v)))))
            elif many:
                nodes.append(("cmp", "in", ("lit", v), path))
            else:
                nodes.append(("cmp", "==", path, ("lit", v)))
        node = nodes[0]
        for n in nodes[1:]:
            node = ("or", node, n)
        if t == "reference":
            self.canon = ("!" if neg else "") + ",".join(kept)
        return (("not", node) if neg else node), ("not " if neg else "") + ", ".join(shown)

    def _words(self, v) -> str:
        if self.t == "boolean":
            return "yes" if v else "no"
        if self.t == "member":
            try:
                return self.hub.member(v)["name"]
            except Exception:  # noqa: BLE001 - a member no longer there: the id will do
                return v
        if self.flows and v in (words := self.flows.words()):
            return words[v]
        if self.t == "choice" and self.rt.lifecycle and f"{self.f['path']}" == self.rt.lifecycle.get("path"):
            return self.rt.state_label(v)
        if self.t == "reference":
            return reference_words(self.hub, self.member, v)
        if isinstance(v, Decimal):
            return format(v.normalize(), "f")
        return str(v)


def reference_words(hub, member, ref: str) -> str:
    """A reference in words: the record's name, and its key when it has one (``Website refresh (PRJ-1)``); a person
    by name. A record the reader may not read, or that is gone, is its address."""
    from .hub import HubError
    t, _, rid = str(ref).partition("/")
    if rid and t in hub.member_types():
        try:
            return hub.member(rid)["name"]
        except Exception:  # noqa: BLE001 - gone: its address
            return str(ref)
    try:
        rec = hub.records.read(t, rid) if rid and hub.record_type(t) and hub.may_read(member, t) else None
    except HubError:
        rec = None
    if not rec:
        return str(ref)
    seen = hub.face_of(member, rec)  # by the name its page has for them, not a draft's
    if not hub.reachable([seen]):  # out of their reach under scopes: its address, no name and no key
        return str(ref)
    name = hub.short_title(seen) or str(ref)
    key = hub.key_of(f"{rec.get('resourceType') or t}/{rid}")
    return f"{name} ({key})" if key and key not in name else name


class Columns:
    """How a field of ``rt``'s records is read in the database for ``member``, shared by a list's filters and a search's
    query so both resolve a field the same way: a field they may not read is hidden (:meth:`hidden`), the status of a
    record being revised is the state in force, a reference is the record it names, and a value a restriction
    withholds is null (``Pipeline.masked``)."""

    def __init__(self, hub, member, rt):
        self.hub, self.member, self.rt = hub, member, rt
        self.pipe = vq.Pipeline(hub, member, rt, today="")
        self._held: list = []  # the records being revised, with the state each is in force in: read once, when first asked

    def hidden(self, f: dict) -> bool:
        return _hidden(self.hub, self.member, self.rt, f)

    def revised(self) -> dict[str, str]:
        if not self._held:
            self._held.append(self.hub.in_force_refs(self.rt.id))
        return self._held[0]

    def status(self, path: str):
        """The value at ``path``: for the status of a record being revised, the state in use, as its page and board
        say, not the draft's. That swap is made before the mask, so what a directive withholds stays null."""
        rt = self.rt
        v = vq._walk("$data", path, index=False)
        if rt.lifecycle and path == rt.lifecycle["path"] and rt.lifecycle.get("initial"):   # none written: where it begins (``state_of``)
            v = {"$ifNull": [v, rt.lifecycle["initial"]]}
        if rt.lifecycle and path == rt.lifecycle["path"] and rt.lifecycle.get("in_use"):
            by_state: dict[str, list[str]] = {}
            for ref, st in self.revised().items():
                by_state.setdefault(st, []).append(ref)
            for st, refs in by_state.items():
                v = {"$cond": [{"$in": ["$_id", sorted(refs)]}, st, v]}
        flows = state_keys.of(self.hub, self.member, rt) if path in _state_paths(rt) else None
        if flows and path == flows.path(rt):   # a state of a workflow's own is its key: no other workflow's of that name
            v = flows.expression(v)
        return self.pipe.masked(v, rt, path, "$subject", "$_id")

    def column(self, f: dict):
        """The function a ``Where`` reads ``record.<path>`` through, for the field ``f``."""
        def col(path: str):
            if path == REVISING:  # being revised, to a reader of the draft: never of a record whose status is withheld
                shown = self.status(self.rt.lifecycle["path"])
                return {"$and": [{"$ne": [shown, None]},
                                 {"$in": ["$_id", self.hub.revising_refs(self.member, self.rt.id, self.revised())]}]}
            v = self.status(path)
            return vq._ref(v) if f["type"] == "reference" else v
        return col

    def order(self, f: dict, desc: bool) -> dict:
        """The sort by ``f``. A record being revised sorts by the state in force, as :meth:`status` reads it: by its draft's
        it would say, by where it stands, that there is a draft."""
        flows = state_keys.of(self.hub, self.member, self.rt)
        if flows and f["path"] == flows.path(self.rt) and f.get("choices"):   # each workflow's states after the type's
            f = {**f, "choices": list(dict.fromkeys([*f["choices"], *(k for k, *_ in flows.options() if "/" in k or k in flows.dropped())]))}
        return _order(self.status(f["path"]), f, desc)


# ------------------------------------------------------------------------------------------------ the address
def parse(hub, member, rt, query: dict, *, strict: bool = False) -> Listing:
    """The filters and sort of ``query`` (an address's parameters) over ``rt``'s records, for ``member``. A value
    that cannot be applied (a choice not on its list, a bad date, an unknown person, a name or address no record the
    reader may read has) is said in ``problems`` and matches nothing, and its chip stays; a field the reader may not
    read, or one the type does not have, is left out and said in ``problems``; ``strict`` (a filter being saved): the
    first is refused, in words (``hub.Invalid``)."""
    from .hub import Invalid
    out = Listing()
    rt = _viewed(hub, rt)
    cols = Columns(hub, member, rt)
    today = hub.engine.now().date().isoformat()
    conds = []

    def skip(why: str):
        if strict:
            raise Invalid(why)
        out.problems.append(why)

    column = cols.column

    for key, text in query.items():
        if not key.startswith(PREFIX):
            continue
        name = key[len(PREFIX):]
        f = _find(rt, name)
        if f is None or f["type"] not in FILTER_TYPES or "*" in f["path"]:
            near = ", ".join(x["name"] for x in rt.fields if x["type"] in FILTER_TYPES and "*" not in x["path"])
            skip(f"{rt.plural} have no field {name!r} to filter by" + (f" (its fields: {near})" if near else ""))
            continue
        if cols.hidden(f):
            skip(f"You may not read {f['label']}, so the list is not filtered by it.")
            continue
        rd = _Reader(hub, member, rt, f, today)
        try:
            node, words = rd.node(str(text))
        except _Bad as exc:  # asked for and cannot be applied: kept, and the list shows none (never every one, as if unfiltered)
            skip(f"{f['label']}: {exc}")
            if not strict:
                out.chips.append(Chip(key=key, text=str(text), field=f, words=str(text).lstrip("!").strip() or "(no value)",
                                      unresolved=True))
                conds.append((f, None))
            continue
        out.chips.append(Chip(key=key, text=rd.canon if rd.canon is not None else str(text), field=f, words=words))
        conds.append((f, node))
    if conds:
        parts = [Where_cond(today, column(f), node) if node is not None else {"$literal": False} for f, node in conds]
        out.match = parts[0] if len(parts) == 1 else {"$and": parts}
    raw = str(query.get("sort") or "").strip()
    if raw:
        desc = raw.startswith("-")
        f = _find(rt, raw.lstrip("-+ "))
        if f is None or f["type"] not in SORT_TYPES or f.get("list") or "*" in f["path"]:
            skip(f"{rt.plural} cannot be sorted by {raw.lstrip('-+ ')!r}")
        elif cols.hidden(f):
            skip(f"You may not read {f['label']}, so the list is not sorted by it.")
        else:
            out.sort = (f, desc)
            staged = rt.lifecycle and f["path"] == rt.lifecycle["path"] and not f.get("choices")
            out.order = cols.order({**f, "choices": state_keys.all_keys(hub, rt)} if staged else f, desc)
    return out


def kept_in(hub, member, rt, places) -> dict | None:
    """The condition that a record of ``rt`` is kept in one of ``places`` (``Hub.places_under``), read as a filter by its owner is: one whose
    owner is withheld from the reader is in none. None: the type's records are kept in nothing, or the reader may not read in what."""
    f = rt.field(rt.owner["field"]) if rt.owner else None
    cols = Columns(hub, member, rt)
    if f is None or cols.hidden(f):
        return None
    return {"$in": [cols.column(f)(f["path"]), {"$literal": sorted(places)}]}


def Where_cond(today: str, column, node):
    return vq.Where(today, column).cond(node)


def _order(v, f: dict, desc: bool) -> dict:
    if f["type"] == "choice" and f.get("choices"):  # in the order its choices are listed
        k = {"$let": {"vars": {"i": {"$indexOfArray": [{"$literal": list(f["choices"])}, v]}},
                      "in": {"$cond": [{"$lt": ["$$i", 0]}, None, "$$i"]}}}
    elif f["type"] == "string":  # not by case, and the numbers in it by value (Stage 2 before Stage 10)
        k = {"$cond": [{"$eq": [{"$type": v}, "string"]}, {"$toLower": v}, None]}
        return {"_k": k, "dir": -1 if desc else 1, "text": True}
    else:
        k = v
    return {"_k": k, "dir": -1 if desc else 1}


# ------------------------------------------------------------------------------------------------ saved filters
def saved(hub, mid: str) -> list[dict]:
    """A member's saved filters, in the order they were saved: ``{id, name, type, query}``."""
    row = hub.db.members.get(mid) or {}
    return [dict(s) for s in ((row.get("prefs") or {}).get("filters") or [])]


def links(hub, member, rtype: str | None = None) -> list[dict]:
    """The member's saved filters over types they may still read, each with its address and, where it was saved on the list of what one place
    holds, that place (``in``). ``rtype``: only those saved on that type's list: a saved filter belongs to the list it was saved on, and no
    other (not one of the types under it, nor the type above)."""
    out = []
    for s in saved(hub, member["id"]):
        if rtype is not None and s["type"] != rtype:
            continue
        rt = hub.record_type(s["type"])
        try:
            ok = rt is not None and hub.may_read(member, rt.id)
        except Exception:  # noqa: BLE001 - not readable: not offered
            ok = False
        if ok:
            out.append({**s, "in": dict(urllib.parse.parse_qsl(s["query"])).get("in", ""), "href": f"/records/{s['type']}" + (f"?{s['query']}" if s["query"] else "")})
    return out


def _clean_name(name) -> str:
    from .hub import Invalid
    name = " ".join(str(name or "").split())
    if not name:
        raise Invalid("Give the saved filter a name.")
    if len(name) > MAX_NAME:
        raise Invalid(f"A saved filter's name is at most {MAX_NAME} characters.")
    return name


def _write(hub, actor: dict, rows: list[dict], action: str, row: dict) -> None:
    with hub.db:
        hub.db.members.update({"_id": actor["id"]}, {"$set": {"prefs.filters": rows}})
        hub.track.append(actor, action, f"member:{actor['id']}", data={"filter": row["id"], "type": row["type"]})


def _taken(rows: list[dict], name: str, but: str | None = None):
    from .hub import Invalid
    if any(r["name"].lower() == name.lower() and r["id"] != but for r in rows):
        raise Invalid(f"You already have a saved filter named {name!r}: choose another name.")


def save(hub, actor: dict, name: str, rtype: str, query: dict) -> dict:
    """Keep the filters and sort of ``query`` over ``rtype``'s records as the actor's saved filter ``name``. Refused
    (``hub.Invalid`` or ``hub.Denied``, in words): past ``MAX_SAVED``, a type they may not read, a filter that cannot be
    used, nothing to keep, a name another of theirs has."""
    from .hub import Denied, Invalid
    name = _clean_name(name)
    rt = hub.record_type(rtype)
    if rt is None:
        raise Invalid(f"there is no record type {rtype}")
    if not hub.may_read(actor, rt.id):
        raise Denied(f"{actor['name']} may not read {schema.mid_sentence(rt.plural)}, so cannot keep a filter of them")
    rows = saved(hub, actor["id"])
    if len(rows) >= MAX_SAVED:
        raise Invalid(f"You already have {MAX_SAVED} saved filters, the most there can be: delete one to save another.")
    _taken(rows, name)
    lst = parse(hub, actor, rt, {k: v for k, v in query.items() if is_filter_key(k)}, strict=True)
    if not lst.active:
        raise Invalid("There is nothing to save: filter or sort the list first.")
    place = {}
    if at := str(query.get("in") or ""):   # the list of what one place holds
        ref = hub.resolve_record(at)[0]
        if ref is None or not rt.owner or not hub.places_under(actor, [ref]):   # (as the list itself opens: ``RecordPages._listed_in``)
            raise Invalid("There is no such place to keep a filter of: save it from the list of a space you may open.")
        place = {"in": ref}
    row = {"id": newid.new("flt-"), "name": name, "type": rt.id, "query": encode({**place, **lst.query()})}
    _write(hub, actor, rows + [row], "member.filter_saved", row)
    return row


def rename(hub, actor: dict, fid: str, name: str) -> dict:
    from .hub import NotFound
    name = _clean_name(name)
    rows = saved(hub, actor["id"])
    row = next((r for r in rows if r["id"] == fid), None)
    if row is None:
        raise NotFound("you have no such saved filter")
    _taken(rows, name, but=fid)
    row["name"] = name
    _write(hub, actor, rows, "member.filter_renamed", row)
    return row


def delete(hub, actor: dict, fid: str) -> None:
    from .hub import NotFound
    rows = saved(hub, actor["id"])
    row = next((r for r in rows if r["id"] == fid), None)
    if row is None:
        raise NotFound("you have no such saved filter")
    _write(hub, actor, [r for r in rows if r["id"] != fid], "member.filter_deleted", row)
