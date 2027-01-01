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
  workflow's words. ``place``: the record it is kept in. ``due``: the day its own type says it is due by (``"due"``), whatever that
  field is called there. ``updated``: when it last changed. ``assignee``, who has it, and ``reporter``, who asked for it. These are its
  columns.
- A condition reads ``type`` (a type takes in those under it), ``state`` (by its name or its words), ``place``, ``due`` (a day), ``key`` and
  ``updated`` (a day is the whole of that day, in the organization's time zone). ``place ==`` is what is kept in that very place, ``place under`` what is kept
  anywhere below it too; a place is named by its key, its title or its address, or it is ``of``, the record the view is of.
  ``assignee`` and ``reporter`` are a person's id or ``me``, and one name may follow either: a field of the record Nova keeps of that
  person (``record.assignee.manager == me``: the work of my team). ``record is open`` and ``record is finished`` ask whether the work on
  it is finished, by its own type's marks (``nova/finished.py``). A list is ordered by ``type``, ``due``, ``key``, ``updated``, ``assignee`` or
  ``reporter`` (by the person's name), else newest first.
- A record whose type names no due date, or keeps it from the viewer, has none: it is on no day, and last in that order.

``"query": "type = Task AND status != done ORDER BY due"`` is a search as it was typed (``/search/advanced``), beside the condition or in place of
it. It has its own order, and when it names types, a column may also be a field each of them has, and a calendar's date a date each has.

It is an advanced search: the condition becomes that search's (``query.compile``) and the database finds, orders and counts
the records, so a long list costs what one page of it does. Each is found and shown as its own page shows it to the viewer,
and read by its own type. The types are the ones the viewer may read (``views_access.seen_by``): a record of any other is
in no row and no number, and nothing says that it was left out. In a view of one subject (a client) it holds the records about
it; in a view of any other record, those its condition ties to it (``record.place under of``).

In a space's view it holds what the space only lists too (``record.listed == of``, #510), which is kept in another space.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from functools import partial

from . import clock, expr, places_told, query, schema, state_keys
from .person_paths import BY_NAME as PEOPLE, EVERY, in_database
from .views_query import NoPlace, named_refs, places_of, under_problem

DAY = re.compile(r"\d{4}-\d\d-\d\d(T.*)?")
SAME = ("==", "!=", "in")
BEFORE = ("==", "!=", "<", "<=", ">", ">=")
# What a widget reads of every record. ``ops``: what a condition compares it by, none for one it doesn't read (a name is made of a
# type's own fields, so the database can't look for it). ``sort``: a list may be ordered by it. ``column``: a list may show it (a key is
# shown before each name already).
FIELDS = (
    {"name": "title", "label": "Name", "type": "string", "ops": (), "sort": False, "column": True},
    {"name": "type", "label": "Type", "type": "choice", "ops": SAME, "sort": True, "column": True},
    {"name": "state", "label": "Status", "type": "choice", "ops": SAME, "sort": False, "column": True},
    {"name": "place", "label": "Kept in", "type": "reference", "ops": ("under", *SAME), "sort": False, "column": True},
    {"name": "due", "label": "Due", "type": "date", "ops": BEFORE, "sort": True, "column": True},
    {"name": "key", "label": "Key", "type": "string", "ops": SAME, "sort": True, "column": False},
    {"name": "updated", "label": "Last changed", "type": "datetime", "ops": BEFORE, "sort": True, "column": True},
    *({"name": f["name"], "label": f["label"], "type": "member", "ops": SAME, "sort": True, "column": True} for f in EVERY),
)
BY_NAME = {f["name"]: f for f in FIELDS}
KINDS = ("count", "table", "list", "board", "calendar")
COLUMNS = [{"label": f["label"], "path": f["name"]} for f in FIELDS if f["name"] in ("title", "type", "state")]  # with none named
# what reads a type's own fields, and so asks for a type
OWN = {"via": "via", "rows_of": "rows", "measure": "measure", "order": "order", "sections": "sections", "edit": "edit",
       "group_by": "group_by", "lanes": "lanes", "board_columns": "column"}


LISTED = ("path", "record.listed")   # what a space only lists (``nova/space_lists.py``), asked of the record a view is of and of nothing else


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
        out.append(f"{where}: a widget of records of any type ({schema.ROOT}) is a number, a table, a list, a board or a calendar: "
                   f"name one type for "
                   f"{schema.a_an(w['kind'])}")
        return out
    out += [f"{where}: {k} reads the fields of one type, and this widget is of records of any type: name the type, or leave {k} out"
            for key, k in OWN.items() if w.get(key)
            and not (key == "board_columns" and w["kind"] == "board" and all(c.get("mark") for c in w[key]))]
    if w.get("every_kind"):
        out.append(f"{where}: every_kind is for one tree of types: {schema.ROOT} lists every type already")
    try:
        kinds = [_type(hub, t) for t, _ in query.parse(w.get("query") or "").types]
        out += [f"{where}: query: there is no record type {t!r}" for t, _ in query.parse(w.get("query") or "").types if _type(hub, t) is None]
    except query.QueryError as exc:
        kinds = []
        out.append(f"{where}: query: {exc.message} (at character {exc.pos + 1})")
    for c in w["columns"]:
        if (BY_NAME.get(c["path"]) or {}).get("column") or kinds and all(rt is not None and rt.field(c["path"]) for rt in kinds):
            continue
        out.append(f"{where}: a record of any type has no column {c['path']!r} (its columns: {_names('column')}"
                   + (", and a field each type its query names has)" if w.get("query") else ")"))
    if w.get("sort") and not (BY_NAME.get(w["sort"]) or {}).get("sort"):
        out.append(f"{where}: records of any type are not ordered by {w['sort']!r} (by: {_names('sort')})")
    if w["kind"] == "calendar" and w.get("date") and (BY_NAME.get(w["date"]) or {}).get("type") not in ("date", "datetime") \
            and w["date"] not in own_days(kinds):
        dates = ", ".join(f["name"] for f in FIELDS if f["type"] in ("date", "datetime"))
        out.append(f"{where}: a record of any type has no date {w['date']!r} (its dates: {dates}"
                   + (", and a date each type its query names has)" if w.get("query") else ")"))
    for name, cond in [("where", w.get("where")), *((f"quick filter {i}: where", q["where"]) for i, q in enumerate(w.get("quick") or [], 1))]:
        out += [f"{where}: {name}: {x}" for x in _asks(hub, cond, of)]
    return out


def named(hub, w: dict) -> list[tuple]:
    """The fields of its types' own that a widget may name, each with the type: in what its query asks and orders by, its columns and its
    calendar's date."""
    try:
        q = query.parse(w.get("query") or "")
    except query.QueryError:
        return []
    names = [*(_paths(q.ast) if q.ast else ()), *(name for name, *_ in q.order), *(c["path"] for c in w["columns"]), w.get("date")]
    return [(rt, n) for t, _ in q.types if (rt := _type(hub, t)) is not None for n in dict.fromkeys(names) if n]


def _asks(hub, cond: str | None, of: str | None) -> list[str]:
    """What is wrong with a condition over records of any type."""
    try:
        node = expr.Parser(cond).parse() if cond else None
        if node is not None:
            why = under_problem(hub, None, node, of)
            if why:
                raise ValueError(why)
            _known(hub, asked(node, {"today": "2000-01-01", "zone": timezone.utc, "me": "me", "of": {"resourceType": "Record", "id": "x"}}, lambda *_: frozenset()))
    except expr.ExprError:
        pass  # said when the view is read
    except ValueError as exc:
        return [str(exc)]
    return []


def _known(hub, n) -> None:
    """Refuse a type, or a state, that nothing here is called, and a field no member has."""
    if n[0] in ("and", "or", "not"):
        for x in n[1:]:
            _known(hub, x)
    at = n[1][1] if n[0] == "empty" else n[2][1] if n[0] == "cmp" else ""
    if "." in at:
        f = in_database(hub.record_type, schema.bases()[schema.MEMBER_BASE], at)[1]   # (raises, in words, for one that isn't there)
        if f["type"] not in ("string", "choice", "member"):
            raise ValueError(f"{at} is {schema.a_an(f['type'])}: a condition here compares words, a choice or a person")
    if n[0] != "cmp" or n[2][1] not in ("type", "state"):
        return
    for lit in n[3][1] if n[3][0] == "list" else [n[3]]:
        if n[2][1] == "type" and _type(hub, lit[1]) is None:
            raise ValueError(f"there is no record type {lit[1]!r}")
        if n[2][1] == "state" and lit[1] is not None and not _some_state(hub, lit[1]):
            raise ValueError(f"no type has a state {lit[1]!r}")


def _type(hub, text):
    return next(iter(hub.types_called(str(text or ""))), None)


def own_days(types) -> list[str]:
    """The date fields each of ``types`` has, in the order the first has them: what a calendar of a search that names those types may be by.
    A time is not among them: which day it falls on is the organization's to say, and a search reads it as it is written."""
    if not types or None in types:
        return []
    days = [[f["name"] for f in rt.fields if f["type"] == "date" and not f.get("list") and "*" not in f["path"] and f.get("show", True) is not False]
            for rt in types]
    return [d for d in days[0] if d not in BY_NAME and all(d in more for more in days)]


def _some_state(hub, text) -> bool:
    """Whether a type or a workflow in force has a state called ``text``: by its id, its words, or as ``<workflow>/<state>``."""
    low = str(text).strip().lower()
    return any(low in (str(s).lower(), rt.state_label(s).lower()) for rt in hub.record_types().values() for s in rt.states()) \
        or any(low in (str(st["id"]).lower(), str(st.get("label") or "").lower(), f"{w['workflow'].id}/{st['id']}".lower())
               for w in hub.workflows() for st in (w["workflow"].shape or {}).get("states") or [])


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
    if expr.of_work(n):
        return ("work", n[2][1].rpartition(".")[2], n[3][1])
    sym, a, b = n[1:]
    if a == LISTED:
        if (sym, b) != ("==", ("path", "of")):
            raise ValueError("listed asks what the space a view is of lists: say record.listed == of")
        return ("listed", places("listed", b))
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
        if not isinstance(x, str) or f["type"] in ("date", "datetime") and not (_is_time(x) and (f["type"] == "datetime" or len(x) == 10)):
            what = {"datetime": "a day or a time ('2026-01-31', today - 7d)", "date": "a day ('2026-01-31', today + 7d)"}.get(f["type"], "words")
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
    if sym == "listed":
        of = fixed.get("of")
        return hub.listed_refs(f"{of['resourceType']}/{of['id']}") if of else frozenset()
    kinds = hub.place_types()
    if sym == "under":
        return places_of(hub, member, right, kinds, fixed)
    v = expr._comparable(expr.evaluate(right, fixed))
    texts = [x.strip() for x in (v if isinstance(v, list) else [v]) if isinstance(x, str) and x.strip()]
    refs = [r for x in texts for r in ([x] if schema.REF_TEXT.fullmatch(x) else named_refs(hub, member, {"target": kinds}, x))]
    return hub.place_names(member, refs)


def _fixed(hub, ctx: dict | None) -> dict:
    """What a condition reads beside a record: today and the organization's time zone, and what the view is of."""
    from .views import scope
    return {"today": hub.engine.now().date().isoformat(), "zone": hub.engine.zone(), **scope(ctx)}


def _finder(hub, member: dict, ctx: dict | None):
    """``asked``'s ``places`` for one viewer, each place walked once however often it is asked for."""
    fixed, kept = _fixed(hub, ctx), {}

    def places(sym: str, right) -> frozenset[str]:
        at = sym, repr(right)
        if at not in kept:
            kept[at] = _places(hub, member, fixed, sym, right)
        return kept[at]
    return places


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
    if f is None and root in ("record", "row") and name.partition(".")[0] in PEOPLE:  # what is known of who has it (assignee.manager)
        f = {"name": name, "type": "string", "ops": SAME}
    if f is None or not f["ops"]:
        raise ValueError(f"a record of any type is asked by {_names('ops')}" + (f", not by {name!r}" if name else ""))
    return f


def _paths(n) -> list[str]:
    from .views_query import _paths_in
    return _paths_in(n)


class _Condition(query._Compiler):
    """A widget's condition for one viewer. A view is written once for everyone, so a type or a state the viewer doesn't read is
    no mistake of theirs, as it is in a search they typed: it finds nothing, and isn't said. ``("work", "open")``: the work on it
    isn't finished; ``("kept", names)``: the record names one
    of them as the place it is kept in (None: it names none); ``("listed", refs)``: it is one of them; ``("column", "done")``: it is in that column of a board."""

    def __init__(self, hub, member, q, kinds=()):
        super().__init__(hub, member, q)
        self.stages: dict[tuple, list] = {}   # the types whose states are to do, and done, alike
        self.kinds = list(kinds)
        for t in kinds:
            rt = hub.record_type(t)
            said = self.flows().states(rt)
            if said:   # by the keys of its states, its own and each workflow's, as each of them says how far it is
                self.stages.setdefault(tuple(tuple(key for key, own, st in said if own.progress(st) == c)
                                             for c in ("todo", "done")), []).append(t)
        self.exprs["$due"] = self.due(kinds)

    def placed(self) -> list[str]:
        return self.kinds

    def order(self):
        if [name for name, *_ in self.q.order] != ["due"]:
            return super().order()
        return {"_k": self.exprs["$due"], "dir": -1 if self.q.order[0][1] else 1}

    def _column(self):
        """The column of a board each record is in (``RecordType.progress``), by its own type and the state its page shows; None for one
        whose type has no states."""
        self.path(("path", "state", 0))
        branches = []
        for (todo, done), ts in self.stages.items():
            mine = {"$in": ["$type", ts]}
            branches += [{"case": {"$and": [mine, {"$in": ["$$st", list(done)]}]}, "then": "done"},
                         {"case": {"$and": [mine, {"$in": ["$$st", [None, "", *todo]]}]}, "then": "todo"},
                         {"case": mine, "then": "doing"}]
        return {"$let": {"vars": {"st": {"$ifNull": [self.exprs["state"], None]}}, "in": {"$switch": {"branches": branches, "default": None}}}} \
            if branches else None

    def rewrite(self, n):
        if n[0] == "work":
            what = n[1]
            self.exprs[what] = self.work(self.kinds) if what == expr.WORK else self.live(self.kinds)
            return ("cmp", "==", ("path", f"record.{what}"), ("lit", n[2]))
        if n[0] == "listed":
            self.exprs["$ref"] = "$_id"
            return ("cmp", "in", ("path", "record.$ref"), ("lit", n[1]))
        if n[0] == "column":
            self.exprs["$column"] = self._column()
            return ("cmp", "==", ("path", "record.$column"), ("lit", n[1]))
        if n[0] in ("cmp", "empty") and (n[2] if n[0] == "cmp" else n[1])[1] == "due":
            due = ("path", "record.$due")
            return ("cmp", n[1], due, self.rewrite(n[3])) if n[0] == "cmp" else ("cmp", "==", due, ("lit", None))
        return self.kept(n[1]) if n[0] == "kept" else super().rewrite(n)

    def _type(self, text: str, at: int):
        rt = _type(self.hub, text)
        if rt is None:
            raise query.QueryError(f"there is no record type {text!r}", at)
        return rt

    def _state(self, text: str, at: int):
        try:
            keys = self.flows().resolve(text, self.staged())
        except state_keys.Ambiguous:   # two workflows' states of that name, and none of a type's own: it names neither
            keys = []
        return ("list", [("lit", s) for s in keys or [text]])


# ------------------------------------------------------------------------------------------------ its rows and its number
def found(hub, member: dict, w: dict, ctx: dict | None, seen, *, limit: int | None, column: str | None = None,
          places=None) -> tuple[list[dict], int, str | None]:
    """The first ``limit`` records of the widget as the viewer may see them (None: all; 0: none, only their number), how many
    there are, and why there are none when it can't be worked out. ``column``: those in that column of a board alone. ``places``:
    what finds the places its condition names (``_finder``), when several of these ask for the same ones."""
    ctx = ctx or {}
    fixed = _fixed(hub, ctx)
    q = query.Query("")
    try:
        if w.get("where"):
            q.ast = asked(expr.Parser(w["where"]).parse(), fixed, places or _finder(hub, member, ctx))
        if column:
            node = column if isinstance(column, tuple) else ("column", column)
            q.ast = ("and", node, q.ast) if q.ast else node
        if w.get("sort"):
            q.order = [(f"{w['sort']}.name" if w["sort"] in PEOPLE else w["sort"], bool(w.get("descending")), 0)]
        if w.get("query"):
            if places_told.left(places_told.told(hub, member, "", {"query": w["query"]})):
                raise NoPlace
            typed = query.parse(w["query"])
            q.ast = ("and", q.ast, typed.ast) if q.ast and typed.ast else q.ast or typed.ast
            q.types, q.text, q.order = [x for x in typed.types if _reads(hub, x[0], seen.kinds)], typed.text, q.order or typed.order   # (a calendar's own order)
            if typed.types and not q.types:   # of types they don't read: nothing is found, and nothing is said of it
                return [], 0, None
        if w.get("between"):   # a calendar by a date of the types' own; with no days, what has none
            name, *span = w["between"]
            days = ("and", *(("cmp", op, ("path", name, 0), ("lit", d.isoformat(), 0)) for op, d in zip((">=", "<="), span))) if span else \
                ("empty", ("path", name, 0))
            q.ast, q.order = ("and", q.ast, days) if q.ast else days, [(name, False, 0)]
        c = query.compile(hub, member, q, by=partial(_Condition, kinds=seen.kinds))
    except NoPlace as exc:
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
    if order and w.get("sort") == "type":  # by the words each row says
        order = {**order, "_k": {"$switch": {"branches": [{"case": {"$eq": ["$type", t]}, "then": hub.record_type(t).label} for t in kin],
                                             "default": None}}}
    at = {"text": c.text, "match": match, "joins": c.joins, "as_seen": True, "aside": c.aside, "max_ms": hub.search_ms()}
    try:
        rows = hub.search_records(member, kin, limit=limit, order=order, **at) if limit != 0 else []
        total = len(rows) if limit is None or len(rows) < limit else hub.count_records(member, kin, **at)   # fewer than asked for: all of them
    except query.TooCostly as exc:
        return [], 0, (f"it took longer than {query.seconds(exc.max_ms or hub.search_ms())} to work out: ask for fewer types, or for what "
                       f"changed lately")
    return rows, total, None


def _reads(hub, text: str, kinds) -> bool:
    """Whether the viewer reads the type a search names, or one under it. A name nothing has any more is left for the search to say."""
    rt = _type(hub, text)
    return rt is None or any(t in kinds for t in hub.family(rt.id))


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


def due_of(hub, row: dict) -> str | None:
    """The date or time a record is due by, in the field its own type says it is in; None for one with none."""
    rt = hub.record_type_for_reading(row.get("resourceType") or "")
    return schema.first(row, rt.due) if rt is not None and rt.due else None


def value(hub, member: dict, rows: list[dict]):
    """What a cell of ``rows`` says: ``value(row, name)``, each row read by its own type."""
    from .views import _words_value, ref_words
    in_use, reach, kept, stops = hub.in_force_states(rows), hub.reach(member), {}, hub.stops_of(member, rows)
    field = _words_value(hub, member, schema.ROOT, True)   # a field of the types a query names, as a list of its own type says it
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
        if name == "due":
            return due_of(hub, row)
        if name == "state" and rt is not None and rt.lifecycle:
            ref = f"{rt.id}/{row.get('id')}"
            s = stops.get(ref)
            if s and (s["ended"] or ref not in in_use):  # its own work is at a stop its status has no value for: as its page says it
                return hub.stop_words(hub.type_for(rt, row), s)
            st = in_use.get(ref) or schema.first(row, rt.lifecycle["path"])
            return rt.state_label(st) if st else None
        if name in PEOPLE:
            who = hub.db.members.get(str(schema.first(row, PEOPLE[name]["path"]) or ""))
            return who["name"] if who else None
        if name == "place":
            ref = hub.found_where(row)
            if ref and ref not in kept:
                kept[ref] = ref_words(hub, member, ref, reach)   # "Not shown" for one they may not open
            return kept.get(ref)
        return field(row, name)
    return words


def compute(hub, member: dict, w: dict, ctx: dict | None, seen) -> dict:
    """The widget as it is drawn (``views.compute``): its rows, its number, and what each cell says."""
    from . import keep
    if w["kind"] == "board":
        return _board(hub, member, w, ctx, seen)
    if w["kind"] == "calendar":
        return _calendar(hub, member, w, ctx, seen)
    w = {**w, "columns": _headed(hub, w)}
    rows, total, note = found(hub, member, w, ctx, seen, limit=0 if w["kind"] == "count" else w["limit"])
    said = value(hub, member, rows)
    rows = keep.framed_all(hub, member, rows)
    return {**w, "note": note, "total": total, "rows": rows, "value": said, **({"refused": True} if note else {}),
            "every_kind": all(c["path"] != "type" for c in w["columns"] or COLUMNS)}  # each row says its type, beside its name if in no column


def _headed(hub, w: dict) -> list[dict]:
    """The widget's columns, each that has no heading of its own under its field's label: that of every record, or of the first type its
    query names (a task's "Location", not "Owned by")."""
    own = {n: f for rt, n in reversed(named(hub, w)) if (f := rt.field(n))}
    return [{**c, "label": f["label"]} if _unnamed(c) and (f := BY_NAME.get(c["path"]) or own.get(c["path"])) else c for c in w["columns"]]


def _with_kind(hub, w: dict) -> list[dict]:
    """The widget's columns, with the type and the status whatever it names: records of several types are drawn together."""
    said = _headed(hub, w) or COLUMNS
    return said + [c for c in COLUMNS if c["path"] in ("type", "state") and c["path"] not in {x["path"] for x in said}]


def _board(hub, member: dict, w: dict, ctx: dict | None, seen) -> dict:
    """The widget as a board: a column for what is to do, in progress and done (``schema.PROGRESS``), each with the first ``limit`` of
    the records whose own type puts their state there, and how many there are. A record of a type with no states is on none.
    Each card says its type and its status, whatever other columns the widget names."""
    from . import keep, views
    w = {**w, "columns": _with_kind(hub, w)}
    places = _finder(hub, member, ctx)
    columns = {c: c for c in schema.PROGRESS}
    if marks := [c["mark"] for c in w.get("board_columns") or []]:   # a column for each mark, then what is none of them
        columns, not_yet = {}, ("or", ("column", "todo"), ("or", ("column", "doing"), ("column", "done")))
        for mark in marks:
            asks = ("work", expr.FORCE, mark) if mark == expr.IN_FORCE else ("work", expr.WORK, mark)
            columns[f"mark:{mark}"] = ("and", asks, not_yet)
            not_yet = ("and", ("not", asks), not_yet)
        columns["other"] = not_yet
        w = {**w, "board_columns": views.marked_columns(w["board_columns"])}
    got = {c: found(hub, member, w, ctx, seen, limit=w["limit"], column=ast, places=places) for c, ast in columns.items()}
    note = next((n for _, _, n in got.values() if n), None)
    rows = [r for some, _, _ in got.values() for r in some]
    counts = {c: n for c, (_, n, _) in got.items()}
    return {**w, "note": note, "total": sum(counts.values()), "value": value(hub, member, rows), "mixed": True, "every_kind": True,
            "groups": {c: keep.framed_all(hub, member, some) for c, (some, _, _) in got.items()}, "counts": counts,
            **({"refused": True} if note else {})}


def _calendar(hub, member: dict, w: dict, ctx: dict | None, seen) -> dict:
    """The widget as a month of days (or a week): the first ``limit`` records whose date is in the weeks drawn, by it, and how many there are.
    Each says its type and its status, whatever other columns the widget names."""
    from . import keep, views_calendar
    lo, hi = views_calendar.span(w["first"])
    dated = " and ".join([*([f"({w['where']})"] if w.get("where") else []), f"record.{w['date']} >= '{lo}'", f"record.{w['date']} <= '{hi}'"])
    within = {"where": dated, "sort": w["date"], "descending": False} if w["date"] in BY_NAME else {"between": (w["date"], lo, hi)}
    rows, total, note = found(hub, member, {**w, **within}, ctx, seen, limit=w["limit"])
    said = value(hub, member, rows)
    return {**w, "columns": _with_kind(hub, w), "note": note, "value": said, "every_kind": True,
            **views_calendar.month(hub, w, keep.framed_all(hub, member, rows)), "total": total,
            "undated": 0 if note or w["date"] == "updated" else found(hub, member, {**w, "between": (w["date"],)}, ctx, seen, limit=0)[1],
            **({"refused": True} if note else {})}


def _unnamed(c: dict) -> bool:
    """Whether a column has no heading of its own (``views.widget`` makes one of its path)."""
    return c["label"] == c["path"].split(".")[-1].replace("_", " ").capitalize()
