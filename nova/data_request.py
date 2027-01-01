"""The data a picture is drawn from: what a request asks for, and its answer for whoever looks.

A picture keeps one request or more, never the data. Each says a place, a query, and either columns (a row for each record)
or totals (a row for each group):

    {"name": "tasks", "place": "here", "query": "type = Task AND status != done ORDER BY due", "columns": "record, due, points as size"}
    {"name": "load", "place": "Site/3f2a", "query": "type = Task", "by": "assignee, due:month as month", "totals": "count, sum(points) as size"}

**place**: ``here`` (all that is kept under the record that owns the picture, at any depth), ``everywhere`` (the whole
organization) or another record, by its address or its key (all that is kept under it). The walk is ``query.below``'s.

**query**: the language of the advanced search (``nova/query.py``); none is every record there.

**columns**: ``record`` (its name), ``key``, ``type``, ``state``, ``updated``, or a field a list may show as a column. **by**: a
field that holds one value, or one followed by one reference (``owner.name``); a date or a time may end in ``:day``, ``:week``,
``:month``, ``:quarter`` or ``:year``, and is then the first day of it. **totals**: ``count``, or ``sum``, ``avg``, ``min`` or ``max`` of
a number (``min`` and ``max``: of a date too). Each may be given a name (``points as size``), which is what the drawing's code calls
it, so one drawing serves requests over different fields.

An answer is worked out each time, as whoever looks (:func:`run`): what they may not read or reach is not in it and not
counted, nor said to be missing; a type, a field or a place that is not theirs to read is answered as one that does not exist. What a template
holds is not counted. A request that cannot be answered is refused in words, whole (``Answer.problem``): a picture is never
drawn from part of what it asks for. The caps are said in ``Answer.notes``.

Words are the reader's: a choice, a state, a person and a record are given by name. :func:`shape` says the columns an answer
will have without reading a record.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field as dfield
from datetime import date
from decimal import Decimal

from . import clock, listing, owners, places_told, query, schema, state_keys, visibility
from . import views_query as vq
from .finished import FINISHED
from .person_paths import EVERY
from .places_told import NO_PLACE
from .query import QueryError, TooCostly

HERE, EVERYWHERE = "here", "everywhere"
MAX_REQUESTS = 5
MAX_ROWS = 1000        # records one request gives; for all of them, no more than the frame takes (``web/viewport.py``)
MAX_COLUMNS = query.MAX_COLUMNS
MAX_BY = 3
MAX_TOTALS = 5
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,39}")
KEYS = ("name", "place", "query", "columns", "by", "totals")
PLACE = re.compile(rf"{schema.REF_TEXT.pattern}|[A-Za-z][A-Za-z0-9]{{0,7}}-\d{{1,9}}")
_ITEM = re.compile(r"(?P<what>.+?)(?:\s+as\s+(?P<name>\S+))?", re.I)
_TOTAL = re.compile(r"(sum|avg|min|max)\s*\(\s*([^()\s]+)\s*\)")
RECORD = "record"
KINDS = {"number": "number", "decimal": "number", "date": "date", "datetime": "time", "boolean": "yes or no"}
UNSEEN = "A record you may not read"   # a record a reference names that the reader may not open: never its name, its key or its address
BUILTIN = {RECORD: "Name", "key": "Key", "type": "Type", "state": "Status", "due": "Due", "finished": "Finished", "in_force": "In force", "updated": "Updated"}


class RequestError(ValueError):
    """A request that cannot be used, in words: ``problems``, each on its own. ``plain``: the same with no record named, which is all a
    model that asks for a person is told (``nova/drawing_agent.py``)."""

    def __init__(self, problems: list[str], plain: list[str] | None = None):
        super().__init__("; ".join(problems))
        self.problems, self.plain = problems, plain or problems


@dataclass(frozen=True)
class Item:
    """One thing asked for: what the code calls it, the field it reads (none: a count), the part of a date it is cut to, and
    for a total what is worked out."""
    name: str
    path: str = ""
    bucket: str | None = None
    fn: str | None = None


@dataclass(frozen=True)
class Request:
    name: str
    place: str = HERE
    query: str = ""
    columns: tuple[Item, ...] = ()
    by: tuple[Item, ...] = ()
    totals: tuple[Item, ...] = ()


@dataclass(frozen=True)
class Column:
    """A column of an answer: the name the code uses, its label, its kind (``text``, ``number``, ``date``, ``time``, ``yes or no``),
    whether it holds a list, its unit, and the period a date is the first day of."""
    name: str
    label: str
    kind: str
    many: bool = False
    unit: str = ""
    period: str | None = None


@dataclass
class Answer:
    """``rows``: what each column holds, by its name; ``refs``: the record each row is of, or None for a group; ``total``: how
    many rows there are in all, or None when that took too long to count; ``notes``: each cap that was met; ``problem``: why it
    was refused, and then nothing else is said."""
    request: Request
    columns: list[Column] = dfield(default_factory=list)
    rows: list[dict] = dfield(default_factory=list)
    refs: list[str | None] = dfield(default_factory=list)
    total: int | None = 0
    notes: list[str] = dfield(default_factory=list)
    problem: str | None = None

    def drawn(self) -> list[dict]:
        """The rows as the drawing's code is given them: an exact number as a plain one."""
        return [{k: float(v) if isinstance(v, Decimal) else v for k, v in r.items()} for r in self.rows]


# ------------------------------------------------------------------------------------------------ what is asked
def parse(raw) -> list[Request]:
    """The requests ``raw`` says: a list of mappings. Raises :class:`RequestError` with everything that is wrong. What needs the
    organization to know (a type, a field, a place) is said when it is run."""
    if not isinstance(raw, list) or not raw or not all(isinstance(r, dict) for r in raw):
        raise RequestError(["say one request or more"])
    if len(raw) > MAX_REQUESTS:
        raise RequestError([f"a picture has at most {MAX_REQUESTS} requests"])
    out, problems = [], []
    for i, r in enumerate(raw, 1):
        name = str(r.get("name") or (f"data{i}" if len(raw) > 1 else "data")).strip()
        where = f"request {i}" if len(raw) > 1 else "the request"
        if not NAME.fullmatch(name):
            problems.append(f"{where}: its name is letters, digits and _, from a letter ({name[:40]!r})")
        if any(name == q.name for q in out):
            problems.append(f"{where}: another request is called {name!r}")
        unknown = [str(k) for k in r if k not in KEYS]
        if unknown:
            problems.append(f"{where}: a request says {', '.join(KEYS)}, not {', '.join(unknown)}")
        place = str(r.get("place") or HERE).strip()
        if place.lower() in (HERE, EVERYWHERE):
            place = place.lower()
        elif not PLACE.fullmatch(place) and not places_told.is_told(place):   # (told so, it is a place they may not open: said when it is run)
            problems.append(f"{where}: its place is {HERE}, {EVERYWHERE}, or a record by its key or its address")
        got = {}
        for key, most in (("columns", MAX_COLUMNS), ("by", MAX_BY), ("totals", MAX_TOTALS)):
            got[key], bad = _items(r.get(key), key, most)
            problems += [f"{where}: {b}" for b in bad]
        if got["columns"] and (got["by"] or got["totals"]):
            problems.append(f"{where}: it has columns (a row for each record), or by and totals (a row for each group), not both")
        elif not any(got.values()) and not any(r.get(k) for k in got):
            problems.append(f"{where}: say its columns, or its totals")
        if got["by"] and not got["totals"]:
            got["totals"] = (Item("count"),)
        names = [x.name for v in got.values() for x in v]
        for twice in dict.fromkeys(n for n in names if names.count(n) > 1):
            problems.append(f"{where}: two columns are called {twice!r}: name one of them (points as size)")
        src = str(r.get("query") or "").strip()
        try:
            q = query.parse(src)
            if q.order and not got["columns"]:
                problems.append(f"{where}: totals are in the order of what they are by, so its query has no ORDER BY")
        except QueryError as exc:
            problems.append(f"{where}: {_query_words(exc)}")
        out.append(Request(name, place, src, **got))
    if problems:
        raise RequestError(problems)
    return out


def _items(raw, key: str, most: int) -> tuple[tuple[Item, ...], list[str]]:
    """``"due:month as month, points"``, or a list of the same, as items; and what is wrong with it."""
    parts = [str(p).strip() for p in (raw.split(",") if isinstance(raw, str) else raw if isinstance(raw, list) else [])]
    out, bad = [], []
    for p in filter(None, parts):
        m = _ITEM.fullmatch(p)
        what, name = (m["what"].strip(), m["name"]) if m else (p, None)
        path, bucket, fn = what, None, None
        if key == "totals":
            t = _TOTAL.fullmatch(what)
            if what.lower() != "count" and not t:
                bad.append(f"{p[:60]!r} is no total: write count, or sum, avg, min or max of a field (sum(points))")
                continue
            fn, path = (t[1], t[2]) if t else (None, "")
        elif key == "by" and ":" in what:
            path, _, bucket = what.partition(":")
            if bucket not in vq.BUCKETS:
                bad.append(f"{what[:60]!r}: a date is by {', '.join(vq.BUCKETS)}")
                continue
        if path and not vq._PATH.fullmatch(path):
            bad.append(f"{p[:60]!r} is not a field's name")
            continue
        name = name or (path.replace(".", "_").replace("-", "_") if path else "count")
        if not NAME.fullmatch(name):
            bad.append(f"{name[:60]!r}: a column's name is letters, digits and _, from a letter: give it one (… as size)")
            continue
        out.append(Item(name, path, bucket, fn))
    if len(out) > most:
        bad.append(f"{key} holds at most {most}")
    return tuple(out), bad


def _query_words(exc: QueryError, plain: bool = False) -> str:
    return f"the query, at character {exc.pos + 1}: {exc.plain if plain else exc.message}"


# ------------------------------------------------------------------------------------------------ the answer
class _Refused(Exception):
    """A request that has no answer for this reader, in words. ``plain``: with no record named."""

    def __init__(self, words: str, plain: str = ""):
        super().__init__(words)
        self.plain = plain or words


class _Names(vq.Labels):
    """What a column's values are called for this reader. A record they may not open is one thing whatever record it is, and never
    named: two of them make one group."""

    def __init__(self, hub, member):
        super().__init__(hub, member)
        self.reach = hub.reach(member)

    def title(self, ref: str) -> str:
        t, _, rid = ref.partition("/")
        if ref in self._titles or rid and t in self.hub.member_types():
            return super().title(ref)
        rec = self.hub.records.read(t, rid) if rid and self.hub.record_type(t) and self.hub.may_read(self.member, t) else None
        red = None if rec is None or self.reach.keeps_from(rec) else self.hub.face_of(self.member, rec, reach=self.reach)
        if red is None or (visibility.withheld(red) or {}).get("whole"):
            self._titles[ref] = UNSEEN
        else:
            self.seen.append(red)
            self._titles[ref] = self.hub.short_title(red)
        return self._titles[ref]

    def __call__(self, col, k) -> str:
        if (col.field or {}).get("people") and isinstance(k, str):   # a group or a person, by name
            return self.hub.named_by(k)[1]
        return super().__call__(col, k)

    def names(self, col, keys) -> dict:
        """Two with the same words are told apart, as in a view's chart: but not two the reader may not open."""
        keys = list(dict.fromkeys(keys))
        unseen = {k: UNSEEN for k in keys if col.type == "reference" and k is not None and self.title(str(k)) == UNSEEN}
        return {**super().names(col, [k for k in keys if k not in unseen]), **unseen}


def _named(col: vq.Col) -> bool:
    """Whether a column's values are codes a person reads in words."""
    return col.type in ("choice", "member", "reference") or bool((col.field or {}).get("people"))


def _compiled(hub, member, req: Request, place: tuple | None = None):
    try:
        c = query.compile(hub, member, req.query, place)
    except QueryError as exc:
        raise _Refused(_query_words(exc), _query_words(exc, plain=True)) from None
    fields = []
    for it in (*req.columns, *req.by, *req.totals):
        try:
            fields.append((it, _field(hub, c.names, it, req)))
        except QueryError as exc:
            raise _Refused(exc.message) from None
    return c, fields


def _field(hub, names, it: Item, req: Request) -> tuple[vq.Col, Column]:
    """What an item reads and the column it gives, its name resolved as the query resolves its own, in the same words when it
    is no field, or none of the reader's."""
    if not it.path:
        return vq.Col(text="count", path="", label="How many", owner="", type="number"), Column(it.name, "How many", "number")
    low = it.path.lower()
    row = it in req.columns
    if low in (RECORD, "key"):
        if not row:
            raise QueryError(f"`{low}` is another in each record: ask for columns to have a row for each")
        return vq.Col(text=low, path=low, label=BUILTIN[low], owner="", type="string"), Column(it.name, BUILTIN[low], "text")
    info = names.field(it.path, 0)
    rt, f = info.per[0] if info.per else (None, None)
    if f is None and info.name == "state":   # its type's own lifecycle field, whose states have words, when there is one type
        staged = names.staged()
        if names.exprs["state"] is None:
            raise QueryError("no type here has a state")
        if len(staged) == 1 and len(names.scope) == 1:
            rt = staged[0]
            f = next((x for x in rt.fields if x["path"] == rt.lifecycle["path"]), None)
    label = f["label"] if f else BUILTIN.get(info.name, info.name)
    col = vq.Col(text=it.path, path=f["path"] if f else info.name, label=label, owner=rt.id if rt is not None else "", type=info.kind if f is None
                 else f["type"], field=f, bucket=it.bucket, many=info.many)
    if row:
        if "." in info.name:
            raise QueryError(f"`{it.path}` follows a reference: a column is a field of the record itself (a total may be by it)")
        return col, Column(it.name, label, KINDS.get(col.type, "text"), info.many, col.unit)
    if info.many:
        raise QueryError(f"`{it.path}` holds more than one value in a record: a group is by a field that holds one" if it.fn is None else
                         f"`{it.path}` holds more than one value in a record: a total reads one of each")
    if it.fn is None:
        if it.bucket and col.type not in vq.DATES:
            raise QueryError(f"`{it.path}` is not a date: only a date or a time is by {it.bucket}")
        return col, Column(it.name, label, "date" if it.bucket else KINDS.get(col.type, "text"), False, col.unit, it.bucket)
    if col.type not in vq.NUMERIC + (vq.DATES if it.fn in ("min", "max") else ()):
        raise QueryError(f"{it.fn} is of a number{' or a date' if it.fn in ('min', 'max') else ''}, and `{it.path}` is not one")
    return col, Column(it.name, f"{vq._WORDS[it.fn]} of {schema.mid_sentence(label)}", KINDS[col.type], False, col.unit)


def shape(hub, member, req: Request) -> list[Column]:
    """The columns the answer has for ``member``, without reading a record. Raises :class:`RequestError`, in the words its answer
    is refused in."""
    try:
        return [c for _, (_, c) in _compiled(hub, member, req)[1]]
    except _Refused as exc:
        raise RequestError([str(exc)], [exc.plain]) from None


def run(hub, member, requests: list[Request], here: str | None) -> list[Answer]:
    """Each request's answer for ``member``, now. ``here``: the record that owns the picture. What it lists is noted as shown to them
    (``Hub.note_list``)."""
    names = _Names(hub, member)
    walked: dict[str, tuple] = {}
    out, shown = [], []
    for req in requests:
        try:
            place = _place(hub, member, req.place, here, walked)
            c, fields = _compiled(hub, member, req, place)
            if req.columns:
                got, recs = _records(hub, member, req, c, fields, names)
                shown += recs
            else:
                got = _totals(hub, member, req, c, fields, names)
            out.append(got)
        except _Refused as exc:
            out.append(Answer(req, problem=str(exc)))
        except TooCostly as exc:
            out.append(Answer(req, problem=f"it took longer than {query.seconds(exc.max_ms or hub.search_ms())}, so it was stopped: name a "
                                           f"type, or add a condition on a date or a state"))
    hub.note_list(member, [*shown, *names.seen], how="picture", what="records", text="; ".join(r.query for r in requests if r.query) or None)
    return out


def _place(hub, member, place: str, here: str | None, walked: dict) -> frozenset | None:
    """The place asked for and those below it (``query.below``), walked once for all the requests about it; None: everywhere."""
    if place == EVERYWHERE:
        return None
    try:
        if place == HERE and not here:
            raise listing._Bad("")
        ref = query.place_of(hub, member, here if place == HERE else place, whole=True)
        if ref not in walked:
            walked[ref] = query.below(hub, member, ref)
    except listing._Bad:
        raise _Refused(NO_PLACE) from None
    except query.TooMany:
        raise _Refused(f"the place it is about has more than {owners.MAX_PLACES:,} places below it: choose one further down") from None
    return walked[ref]


def may_open(hub, member, place: str) -> bool:
    """Whether the place a request names is one ``member`` may open (``here`` and ``everywhere`` name none)."""
    if place in (HERE, EVERYWHERE):
        return True
    try:
        return query.place_of(hub, member, place, whole=True) is not None
    except listing._Bad:
        return False


def _asked(hub, c) -> dict:
    return {"text": c.text, "match": c.match, "joins": c.names.joins or None, "max_ms": hub.search_ms(), "as_seen": True, "aside": c.aside}


# ------------------------------------------------------------------------------------------------ a row for each record
def _records(hub, member, req: Request, c, fields: list, names: _Names) -> tuple[Answer, list]:
    asked, notes = _asked(hub, c), []
    recs = hub.search_records(member, c.kin, limit=MAX_ROWS, order=c.order, **asked) if c.kin else []
    total: int | None = len(recs)
    if len(recs) == MAX_ROWS:
        try:
            total = hub.count_records(member, c.kin, **asked)
        except TooCostly:
            total = None
        if total != MAX_ROWS:
            notes.append(f"Only the first {MAX_ROWS:,} records are here" + (f", of {total:,}." if total else ", of more that were not counted."))
    rows: list[dict] = [{} for _ in recs]
    for it, (col, shown) in fields:
        raw = [_value(hub, c.names, r, it) for r in recs]
        if _named(col) or it.path.lower() == "state":
            flat = [v for x in raw for v in (x if isinstance(x, list) else [x]) if v is not None]
            said = names.names(col, flat) if _named(col) else _state_names(c.names, flat)
            raw = [[said[v] for v in x] if isinstance(x, list) else None if x is None else said[x] for x in raw]
        for row, v in zip(rows, raw):
            row[it.name] = v
    return Answer(req, [s for _, (_, s) in fields], rows, [f"{r['resourceType']}/{r['id']}" for r in recs], total, notes), recs


def _value(hub, names, rec: dict, it: Item):
    """What a record, as its reader sees it, holds in a column: a plain value, or what :class:`_Names` puts in words."""
    rt = hub.record_type_for_reading(rec["resourceType"])
    low = it.path.lower()
    if low == RECORD:
        return hub.title(rec)
    if low == "key":
        return (rec.get("meta") or {}).get("key")
    if low == "type":
        return rt.label if rt is not None else rec["resourceType"]
    if low == "updated":
        return (rec.get("meta") or {}).get("lastUpdated")
    if low == "state":
        return _status(names, rt, rec) if rt is not None and rt.lifecycle else None
    info = names.field(it.path, 0)
    if info.name in query.BUILTIN and not info.per:   # the day it is due and whether it is done, whatever its type calls that
        from .any_record import due_of
        if info.name == "finished":
            return names.ends.of(rec) == FINISHED
        if info.name == "in_force":
            return names.ends.in_force(rec) is not None
        return clock.shown(due_of(hub, rec) or "", hub.engine.zone())[:10] or None
    f = next((f for t, f in info.per if rt is not None and (f in EVERY or rt.is_a(t.id))), None)
    if f is None or not schema.shows(rt, f, rec):
        return None
    if rt.lifecycle and f["path"] == rt.lifecycle["path"]:
        return _status(names, rt, rec)
    vals = [schema.ref_of(v) if f["type"] == "reference" else v for v in _flat(schema.get(rec, f["path"])) if v not in (None, "")]
    return vals if f.get("list") else vals[0] if vals else None


def _flat(vals: list) -> list:
    return [x for v in vals for x in (v if isinstance(v, list) else [v])]


def _status(names, rt, rec: dict):
    """A record's state as the query reads it: of one being revised, the state it is in force in (``listing.Columns.status``)."""
    of = next((t for t in names.scope if rt.is_a(t.id)), rt)
    st = names.columns(of).revised().get(f"{rec['resourceType']}/{rec['id']}") or schema.first(rec, rt.lifecycle["path"])
    return names.flows().key(rec, st)


# ------------------------------------------------------------------------------------------------ a row for each group
def _totals(hub, member, req: Request, c, fields: list, names: _Names) -> Answer:
    by, totals = fields[:len(req.by)], fields[len(req.by):]
    groups = _grouped(hub, member, c, by, totals) if c.kin else []
    notes = []
    if len(groups) > vq.MAX_GROUPS:
        groups = groups[:vq.MAX_GROUPS]
        notes.append(f"Only the first {vq.MAX_GROUPS:,} groups are here.")
    said, rank = [], []
    for i, (it, (col, _)) in enumerate(by):
        keys = list(dict.fromkeys(g["_id"].get(f"k{i}") for g in groups))
        words = _type_names(hub, keys) if it.path.lower() == "type" else names.names(col, keys) if _named(col) else \
            _state_names(c.names, keys) if it.path.lower() == "state" else {k: k for k in keys}
        said.append({k: None if k is None else _first_day(k, col.bucket) if col.bucket else words[k] for k in keys})
        if col.type in (*vq.NUMERIC, *vq.DATES, "boolean"):   # numbers and times by their value
            order = sorted(k for k in keys if k is not None) + [None] * (None in keys)
        else:
            order = vq.order(hub, col, keys, {k: str(v) for k, v in words.items()})
        place = {w: n for n, w in enumerate(dict.fromkeys(said[i][k] for k in order))}
        rank.append({k: place[said[i][k]] for k in keys})
    same: dict[tuple, list] = {}   # by what each is called: several records the reader may not open are one group
    for g in groups:
        same.setdefault(tuple(rank[i][g["_id"].get(f"k{i}")] for i in range(len(by))), []).append(g)
    rows = []
    for _, held in sorted(same.items()):
        first = held[0]["_id"]
        rows.append({it.name: said[i][first.get(f"k{i}")] for i, (it, _) in enumerate(by)} | _worked_out(totals, held))
    if not by and not rows:   # nothing to add up is a total too: none of them
        rows = [_worked_out(totals, [])]
    return Answer(req, [s for _, (_, s) in fields], rows, [None] * len(rows), None if notes else len(rows), notes)


def _worked_out(totals: list, groups: list[dict]) -> dict:
    out = {}
    for i, (it, (col, _)) in enumerate(totals):
        accs = [{"n": g["n"], "sum": g[f"s{i}"], "c": g[f"c{i}"], "lo": g[f"lo{i}"], "hi": g[f"hi{i}"]} for g in groups]
        out[it.name] = vq.value_of(it.fn, col if it.fn else None, vq.merge(accs) if accs else None)
    return out


def _grouped(hub, member, c, by: list, totals: list) -> list[dict]:
    """The groups, worked out in the database over what the query finds for the reader (``Hub.group_records``)."""
    proj: dict = {"_id": 0}
    for i, (it, (col, _)) in enumerate(by):
        e = c.names.exprs[c.names.field(it.path, 0).name]
        proj[f"k{i}"] = vq._bucket_expr(e, col.bucket, _zone(hub, col), col.type == "datetime") if col.bucket else {"$ifNull": [e, None]}
    group: dict = {"_id": {k: f"${k}" for k in proj if k != "_id"}, "n": {"$sum": 1}}
    for i, (it, (col, _)) in enumerate(totals):
        e = c.names.exprs[c.names.field(it.path, 0).name] if it.fn else None
        ok = {"$isNumber": "$$m"} if col.type in vq.NUMERIC else {"$eq": [{"$type": "$$m"}, "string"]}
        proj[f"m{i}"] = {"$let": {"vars": {"m": e}, "in": {"$cond": [ok, "$$m", None]}}}
        m = f"$m{i}"
        group |= {f"s{i}": {"$sum": m}, f"c{i}": {"$sum": {"$cond": [{"$isNumber": m}, 1, 0]}}, f"lo{i}": {"$min": m}, f"hi{i}": {"$max": m}}
    return hub.group_records(member, c.kin, [{"$project": proj}, {"$group": group}, {"$sort": {"_id": 1}},
                                             {"$limit": vq.MAX_GROUPS + 1}], **_asked(hub, c))


def _zone(hub, col: vq.Col) -> str:
    if col.type != "datetime":
        return "UTC"
    try:
        return hub.engine.zone().key
    except clock.ZoneError as exc:
        raise _Refused(str(exc)) from None


def _first_day(k: str | None, bucket: str) -> str | None:
    """The first day of the period ``k`` names (``2026-03``, ``2026-Q2``, ``2026``): a date, whatever the period."""
    if k is None or bucket in ("day", "week"):
        return k
    if bucket == "quarter":
        return date(int(k[:4]), 3 * int(k[-1]) - 2, 1).isoformat()
    return f"{k}-01" if bucket == "month" else f"{k}-01-01"


def _type_names(hub, keys: list) -> dict:
    out = {}
    for k in keys:
        rt = hub.record_type_for_reading(k)
        out[k] = rt.label if rt is not None else k
    return out


def _state_names(names, keys: list) -> dict:
    """States of several types: the word every type that has the state gives it, or its code in words."""
    out, options = {None: None}, names.flows().options(names.staged())
    for k in dict.fromkeys(k for k in keys if k is not None):
        said = {words for key, words, _, _ in options if key == k}
        out[k] = said.pop() if len(said) == 1 else schema.state_words(k)
    return out
