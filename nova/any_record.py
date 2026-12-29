"""A widget over records of any type (``"type": "Record"``): what it may read of them, and how it is worked out.

    {
      "kind": "table",
      "type": "Record",
      "where": "record.place under 'WEB-1' and record.type in ['Task', 'Document'] and record.updated >= today - 7d",
      "columns": ["title", "type", "state", "place", "updated"],
      "sort": "updated"
    }

A widget of one type reads that type's fields. Records of several types share no field that is sure to mean the same in each,
so this one reads what every record has, by the names advanced search has for them (``nova/query.py``):

- ``title``: what the record is called. ``type``: its type, by its label. ``state``: where it is in its own workflow, in that
  workflow's words. ``place``: the record it is kept in. ``updated``: when it last changed. These are its columns.
- A condition reads ``type`` (a type takes in those under it), ``state`` (by its name or its words), ``place``, ``key`` and
  ``updated`` (a day is the whole of that day, in the organization's time zone). ``place ==`` is what is kept in that very place, ``place under`` what is kept
  anywhere below it too; a place is named by its key, its title or its address, or it is ``of``, the record the view is of. A list is ordered by ``type``, ``key`` or ``updated``, else newest first.

It is an advanced search: the condition becomes that search's (``query.compile``) and the database finds, orders and counts
the records, so a long list costs what one page of it does. Each is found and shown as its own page shows it to the viewer,
and read by its own type. The types are the ones the viewer may read (``views_access.seen_by``): a record of any other is
in no row and no number, and nothing says that it was left out. In a view of one subject (a client) it holds the records about
it; in a view of any other record, those its condition ties to it (``record.place under of``).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from functools import partial

from . import clock, expr, query, schema, views_query  # (a circle: ``views_query`` reads this module, so its names are asked for when used)

DAY = re.compile(r"\d{4}-\d\d-\d\d(T.*)?")
SAME = ("==", "!=", "in")
# What a widget reads of every record. ``ops``: what a condition compares it by, none for one it doesn't read (a name is made of a
# type's own fields, so the database can't look for it). ``sort``: a list may be ordered by it. ``column``: a list may show it (a key is
# shown before each name already).
FIELDS = (
    {"name": "title", "label": "Name", "type": "string", "ops": (), "sort": False, "column": True},
    {"name": "type", "label": "Type", "type": "choice", "ops": SAME, "sort": True, "column": True},
    {"name": "state", "label": "Status", "type": "choice", "ops": SAME, "sort": False, "column": True},
    {"name": "place", "label": "Kept in", "type": "reference", "ops": ("under", *SAME), "sort": False, "column": True},
    {"name": "key", "label": "Key", "type": "string", "ops": SAME, "sort": True, "column": False},
    {"name": "updated", "label": "Last changed", "type": "datetime", "ops": ("==", "!=", "<", "<=", ">", ">="), "sort": True,
     "column": True},
)
BY_NAME = {f["name"]: f for f in FIELDS}
KINDS = ("count", "table", "list")
COLUMNS = [{"label": f["label"], "path": f["name"]} for f in FIELDS if f["name"] in ("title", "type", "state")]  # with none named
# what reads a type's own fields, and so asks for a type
OWN = {"via": "via", "rows_of": "rows", "measure": "measure", "order": "order", "sections": "sections", "edit": "edit"}


def is_any(w: dict) -> bool:
    """Whether a widget is of records of any type."""
    return w.get("source", "records") == "records" and w.get("type") == schema.ROOT


def _names(what: str) -> str:
    return ", ".join(f["name"] for f in FIELDS if f[what])


# ------------------------------------------------------------------------------------------------ what it may say
def problems(hub, w: dict, where: str, of: str | None = None) -> list[str]:
    """What is wrong with a widget of records of any type, in words (``catalog.check_view``). ``of``: the type its view is of."""
    out = []
    if w["kind"] not in KINDS:
        out.append(f"{where}: a widget of records of any type ({schema.ROOT}) is a number, a table or a list: name one type for "
                   f"{schema.a_an(w['kind'])}")
    out += [f"{where}: {k} reads the fields of one type, and this widget is of records of any type: name the type, or leave {k} out"
            for key, k in OWN.items() if w.get(key)]
    if w.get("every_kind"):
        out.append(f"{where}: every_kind is for one tree of types: {schema.ROOT} lists every type already")
    for c in w["columns"]:
        if not (BY_NAME.get(c["path"]) or {}).get("column"):
            out.append(f"{where}: a record of any type has no column {c['path']!r} (its columns: {_names('column')})")
    if w.get("sort") and not (BY_NAME.get(w["sort"]) or {}).get("sort"):
        out.append(f"{where}: records of any type are not ordered by {w['sort']!r} (by: {_names('sort')})")
    try:
        node = expr.Parser(w["where"]).parse() if w.get("where") else None
        if node is not None:
            why = views_query.under_problem(hub, None, node, of)
            if why:
                raise ValueError(why)
            _known(hub, asked(node, {"today": "2000-01-01", "zone": timezone.utc, "me": "", "of": {"resourceType": "Record", "id": "x"}}, lambda *_: frozenset()))
    except expr.ExprError:
        pass  # said when the view is read
    except ValueError as exc:
        out.append(f"{where}: where: {exc}")
    return out


def _known(hub, n) -> None:
    """Refuse a type, or a state, that nothing here is called."""
    if n[0] in ("and", "or", "not"):
        for x in n[1:]:
            _known(hub, x)
    if n[0] != "cmp" or n[2][1] not in ("type", "state"):
        return
    for lit in n[3][1] if n[3][0] == "list" else [n[3]]:
        if n[2][1] == "type" and _type(hub, lit[1]) is None:
            raise ValueError(f"there is no record type {lit[1]!r}")
        if n[2][1] == "state" and lit[1] is not None and not _states(hub.record_types().values(), lit[1]):
            raise ValueError(f"no type has a state {lit[1]!r}")


def _type(hub, text):
    low = str(text or "").strip().lower()
    return next((rt for t, rt in hub.record_types().items() if low in (t.lower(), str(rt.label).lower(), str(rt.plural).lower())), None)


def _states(types, text) -> list[str]:
    """The states called ``text``, by their name or by their words, in any of ``types``."""
    low = str(text).strip().lower()
    return list(dict.fromkeys(s for rt in types for s in rt.states() if low in (str(s).lower(), rt.state_label(s).lower())))


# ------------------------------------------------------------------------------------------------ its condition, as a search's
def asked(n, fixed: dict, places):
    """A widget's condition (``expr``'s nodes) as advanced search has it: a field by its bare name, and what it is compared with
    worked out (``fixed``: today, me, and what a view of one record over a period reads; ``places(op, right side)``: the names of the
    places it may be kept in). ValueError, in words, for what is not asked of a record of any type."""
    op = n[0]
    if op in ("and", "or"):
        return (op, asked(n[1], fixed, places), asked(n[2], fixed, places))
    if op == "not":
        return (op, asked(n[1], fixed, places))
    if op == "truthy":
        if n[1][0] in ("and", "or", "not", "cmp", "truthy"):
            return asked(n[1], fixed, places)
        return ("not", _empty(_field(n[1])))
    if op != "cmp":
        raise ValueError(f"a condition compares one of {_names('ops')} with a value")
    sym, a, b = n[1:]
    f = _field(a)
    if any(p.partition(".")[0] in ("record", "row") for p in _paths(b)):
        raise ValueError(f"{f['name']} is compared with a value, not with another field")
    if sym not in f["ops"]:
        raise ValueError(f"{f['name']} is compared by {', '.join(f['ops'])}, not by {sym}")
    if f["name"] == "place" and b != ("lit", None):
        return ("not", ("kept", places("==", b))) if sym == "!=" else ("kept", places(sym, b))
    v = expr._comparable(expr.evaluate(b, fixed))
    values = v if isinstance(v, list) else [v]
    if sym == "in" and not isinstance(v, list):
        raise ValueError(f"{f['name']} in: a list of values follows it, in square brackets")
    if v is None or v == "":
        return _empty(f) if sym == "==" else ("not", _empty(f))
    for x in values:
        if not isinstance(x, str) or f["type"] == "datetime" and not _is_time(x):
            what = "a day or a time ('2026-01-31', today - 7d)" if f["type"] == "datetime" else "words"
            raise ValueError(f"{f['name']} is compared with {what}, not with {x!r}")
    left = ("path", f["name"], 0)
    if f["type"] == "datetime":
        return _at_time(sym, left, v, fixed["zone"])
    return ("cmp", sym, left, ("list", [("lit", x, 0) for x in values]) if sym == "in" else ("lit", v, 0))


def _at_time(sym: str, left, v: str, tz):
    """When a record changed, compared with a day or a time of the organization's: it is kept in UTC, so a day is the instants from its
    midnight there to the next."""
    then = datetime.fromisoformat(v)
    ends = clock.stamp(then, tz), clock.stamp(then + timedelta(days=1), tz) if len(v) == 10 else None

    def cmp(op, x):
        return ("cmp", op, left, ("lit", x, 0))
    if ends[1] is None:
        return cmp(sym, ends[0])
    if sym in ("==", "!="):
        within = ("and", cmp(">=", ends[0]), cmp("<", ends[1]))
        return within if sym == "==" else ("not", within)
    return {">=": cmp(">=", ends[0]), "<": cmp("<", ends[0]), ">": cmp(">=", ends[1]), "<=": cmp("<", ends[1])}[sym]


def _places(hub, member: dict, fixed: dict, sym: str, right) -> frozenset[str]:
    """The names of the places ``record.place`` is compared with: those at and below them (``under``), or those very ones, as far as
    the member may open them."""
    kinds = hub.place_types()
    if sym == "under":
        return views_query.places_of(hub, member, right, kinds, fixed)
    v = expr._comparable(expr.evaluate(right, fixed))
    texts = [x.strip() for x in (v if isinstance(v, list) else [v]) if isinstance(x, str) and x.strip()]
    refs = [r for x in texts for r in ([x] if schema.REF_TEXT.fullmatch(x) else views_query.named_refs(hub, member, {"target": kinds}, x))]
    return hub.place_names(member, refs)


def _is_time(x: str) -> bool:
    try:
        return bool(DAY.fullmatch(x) and datetime.fromisoformat(x))
    except ValueError:  # the 31st of February
        return False


def _empty(f: dict):
    if f["name"] == "type":
        raise ValueError("every record has a type")
    if f["name"] == "place":
        return ("kept", None)
    return ("empty", ("path", f["name"], 0))


def _field(n) -> dict:
    root, _, name = n[1].partition(".") if n[0] == "path" else ("", "", "")
    f = BY_NAME.get(name) if root in ("record", "row") else None
    if f is None or not f["ops"]:
        raise ValueError(f"a record of any type is asked by {_names('ops')}" + (f", not by {name!r}" if name else ""))
    return f


def _paths(n) -> list[str]:
    from .views_query import _paths_in
    return _paths_in(n)


class _Condition(query._Compiler):
    """A widget's condition for one viewer. A view is written once for everyone, so a type or a state the viewer doesn't read is
    no mistake of theirs, as it is in a search they typed: it finds nothing, and isn't said. ``("kept", names)``: the record names one
    of them as the place it is kept in (None: it names none)."""

    def __init__(self, hub, member, q, kinds=()):
        super().__init__(hub, member, q)
        said: dict[str, list] = {}   # each way a type says it: most say it in the one field, so the database tries few
        for t in kinds:
            rt = hub.record_type(t)
            f = rt.field(rt.owner["field"]) if rt.owner else None
            if f is not None and not self.columns(rt).hidden(f):
                e = self.columns(rt).column(f)(f["path"])
                said.setdefault(repr(e), [e, []])[1].append(t)
        self.exprs["$place"] = {"$switch": {"branches": [{"case": {"$in": ["$type", ts]}, "then": e} for e, ts in said.values()],
                                            "default": None}} if said else None

    def rewrite(self, n):
        if n[0] != "kept":
            return super().rewrite(n)
        at = ("path", "record.$place")
        return ("cmp", "==", at, ("lit", None)) if n[1] is None else ("cmp", "in", at, ("lit", n[1]))

    def _type(self, text: str, at: int):
        rt = _type(self.hub, text)
        if rt is None:
            raise query.QueryError(f"there is no record type {text!r}", at)
        return rt

    def _state(self, text: str, at: int):
        return ("list", [("lit", s) for s in _states(self.staged(), text) or [text]])


# ------------------------------------------------------------------------------------------------ its rows and its number
def found(hub, member: dict, w: dict, ctx: dict | None, seen, *, limit: int | None) -> tuple[list[dict], int, str | None]:
    """The first ``limit`` records of the widget as the viewer may see them (None: all; 0: none, only their number), how many
    there are, and why there are none when it can't be worked out."""
    from .views import scope
    ctx = ctx or {}
    fixed = {"today": hub.engine.now().date().isoformat(), "zone": hub.engine.zone(), **scope(ctx)}
    q = query.Query("")
    try:
        if w.get("where"):
            q.ast = asked(expr.Parser(w["where"]).parse(), fixed, partial(_places, hub, member, fixed))
        if w.get("sort"):
            q.order = [(w["sort"], bool(w.get("descending")), 0)]
        c = query.compile(hub, member, q, by=partial(_Condition, kinds=seen.kinds))
    except views_query.NoPlace as exc:
        return [], 0, str(exc)
    except (ValueError, expr.ExprError) as exc:  # a type retired since, or a condition nothing reads any more
        return [], 0, f"its condition can't be read: {exc}"
    kin = [t for t in _narrowed(hub, q.ast, seen.kinds) if t in c.kin]
    if not kin:
        return [], 0, None
    match, order = c.match, c.order
    if ctx.get("about") and not w.get("under_of"):  # a view of one subject: what is about it, by its own type or one above it
        about = {"$in": ["$subject", {"$literal": list(ctx["about"])}]}
        match = {"$and": [match, about]} if match is not None else about
    if order and w["sort"] == "type":  # by the words each row says
        order = {**order, "_k": {"$switch": {"branches": [{"case": {"$eq": ["$type", t]}, "then": hub.record_type(t).label} for t in kin],
                                             "default": None}}}
    at = {"match": match, "joins": c.joins, "as_seen": True, "aside": c.aside, "max_ms": hub.search_ms()}
    try:
        total = hub.count_records(member, kin, **at)
        rows = hub.search_records(member, kin, limit=limit, order=order, **at) if total and limit != 0 else []
    except query.TooCostly as exc:
        return [], 0, (f"it took longer than {query.seconds(exc.max_ms or hub.search_ms())} to work out: ask for fewer types, or for what "
                       f"changed lately")
    return rows, total, None


def _narrowed(hub, node, kinds) -> list[str]:
    """Those of ``kinds`` a condition's types leave (each type named with those under it), so that no others are read. Only what
    must hold of every record narrows them: a type under an ``or`` or a ``not`` is left to the database."""
    out, todo = list(kinds), [node] if node else []
    while todo:
        n = todo.pop()
        if n[0] == "and":
            todo += [n[1], n[2]]
        elif n[0] == "cmp" and n[2][1] == "type" and n[1] in ("==", "in"):
            named = {k for lit in (n[3][1] if n[3][0] == "list" else [n[3]]) for rt in [_type(hub, lit[1])] if rt for k in hub.family(rt.id)}
            out = [t for t in out if t in named]
    return out


def value(hub, member: dict, rows: list[dict]):
    """What a cell of ``rows`` says: ``value(row, name)``, each row read by its own type."""
    from .views import ref_words
    in_use, reach, kept = hub.in_force_states(rows), hub.reach(member), {}
    hub.db.records.prefetch(ref for r in rows if (ref := hub.direct_owner(r)))

    def words(row: dict, name: str):
        rt = hub.record_type_for_reading(row.get("resourceType") or "")
        if name == "title":
            return hub.title(row)
        if name == "type":
            return rt.label if rt is not None else row.get("resourceType")
        if name == "key":
            return hub.key_shown(row) or None
        if name == "updated":
            return (row.get("meta") or {}).get("lastUpdated")
        if name == "state" and rt is not None and rt.lifecycle:
            st = in_use.get(f"{rt.id}/{row.get('id')}") or schema.first(row, rt.lifecycle["path"])
            return rt.state_label(st) if st else None
        if name == "place":
            ref = hub.direct_owner(row)
            if ref and ref not in kept:
                kept[ref] = ref_words(hub, member, ref, reach)   # "Not shown" for one they may not open
            return kept.get(ref)
        return None
    return words


def compute(hub, member: dict, w: dict, ctx: dict | None, seen) -> dict:
    """The widget as it is drawn (``views.compute``): its rows, its number, and what each cell says."""
    from . import keep
    w = {**w, "columns": [{**c, "label": BY_NAME[c["path"]]["label"] if c["path"] in BY_NAME and _unnamed(c) else c["label"]}
                          for c in w["columns"]]}
    rows, total, note = found(hub, member, w, ctx, seen, limit=0 if w["kind"] == "count" else w["limit"])
    said = value(hub, member, rows)
    rows = keep.framed_all(hub, member, rows)
    return {**w, "note": note, "total": total, "rows": rows, "value": said, **({"refused": True} if note else {}),
            "every_kind": all(c["path"] != "type" for c in w["columns"] or COLUMNS)}  # each row says its type, beside its name if in no column


def _unnamed(c: dict) -> bool:
    """Whether a column has no heading of its own (``views.widget`` makes one of its path)."""
    return c["label"] == c["path"].split(".")[-1].replace("_", " ").capitalize()
