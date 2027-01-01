"""What a widget reads, and what its viewer may see of it: the one answer every widget of records is drawn and counted by.

A view is the same for everyone who opens it, and each of its widgets is worked out for whoever is looking. However it is
worked out (rows listed here, groups made in the database, a record's versions day by day), these hold in every kind of it,
so its rows, its number and its chart are of the same records (``seen_by``, ``closed``, ``group_of``):

- It holds records of the kinds the viewer may read. A kind under the widget's type may have a scheme of its own, so each
  kind is asked for itself, and one that isn't theirs is left out and not said.
- Where a condition reads a field they may not read, the widget isn't worked out for them: no rows, no number, and a line
  that says what it needs and doesn't name the field. The same where it can't be drawn without such a field (a measure,
  a chart's or a board's group, a line's or a timeline's dates).
- What only dresses its records is left out, and the records stay: a column, a sort, a board's lanes, a list's sections or
  hand-made order, a timeline's bands and how far along each bar is.
- A cell, a group, a lane, a section or a series that points at a record they can't open says ``NOT_SHOWN``. All of those
  are one group, so nothing says how many records they are.
- A row of a table about a record they can't open is no part of the record: its page leaves it out (``visibility.row_shown``),
  and nothing here lists it, counts it, adds it up or tests it (``open_rows``, and ``views_query.Pipeline.table`` in the database).

``views.py``, ``views_query.py`` and ``views_history.py`` ask here, and so do a list's export (``export.py``) and the views
read over MCP (``mcp.py``).
"""

from __future__ import annotations

from dataclasses import dataclass

from . import expr, field_lines, person_paths, schema, state_keys, views_rows, views_words, visibility

NOT_SHOWN = visibility.NOT_SHOWN  # what stands for a record the viewer can't open


@dataclass(frozen=True)
class Seen:
    """What one viewer sees of a widget: ``note``, why it isn't worked out for them (None: it is); ``kinds``, the kinds of
    its type they may read; ``widget``, the widget without what is left out for them."""
    note: str | None
    kinds: tuple[str, ...]
    widget: dict


class _Asks:
    """What the viewer would need to read a path, in words, or None: each type's hidden fields are worked out once."""

    def __init__(self, hub, member):
        self.hub, self.member, self._hidden = hub, member, {}

    def kinds(self, rtype: str) -> list[str]:
        """Those of a type and the types under it that they may read."""
        return self.hub.readable_family(self.member, rtype)

    def kind(self, rtype: str) -> str | None:
        return None if self.hub.may_read(self.member, rtype) else f"needs access to {self.hub.class_of(rtype)} records"

    def field(self, kinds, path: str, where: str | None = None) -> str | None:
        """Of a field at ``path`` in records of these kinds: its scheme, the permissions of their spaces, or the file its words are
        from. ``where``: as ``visibility.hidden_fields`` has it; by itself, a field that any space of theirs closes is closed, so
        that nothing is filtered, sorted, grouped or counted by it."""
        for t in kinds:
            if (t, where) not in self._hidden:
                rt = self.hub.record_type_for_reading(t)
                files = visibility.from_files(self.hub, self.member, rt)
                self._hidden[t, where] = visibility.hidden_fields(self.hub, self.member, rt, where=where) + files, files
            hidden, files = self._hidden[t, where]
            f = visibility.looks_into(hidden, path)
            if f:
                if own := f.get("data_class"):
                    return f"needs access to {own} records"
                return "it reads the words of a file, which this model is not given" if f in files else \
                    "needs access to a field that not everyone may read"
        return None

    def status(self, kinds) -> str | None:
        """Of whether the work on records of these kinds is finished: their status says it."""
        for t in kinds:
            lc = getattr(self.hub.record_type_for_reading(t), "lifecycle", None)
            if lc and (what := self.field([t], lc["path"])):
                return what
        return None

    def path(self, kinds, rt, text: str | None, rows: dict | None = None, where: str | None = None) -> str | None:
        """Of a widget's path (a field by its name or path, one reference followed, a date by month). One that can't be
        followed needs nothing here: whoever works the widget out says what is wrong with it."""
        from .views_query import resolve
        if not text:
            return None
        try:
            c = resolve(self.hub.record_type, rt, text, rows)
        except ValueError:
            return None
        if not c.hop:
            return self.field(kinds, c.path, where)
        return self.kind(c.target) or self.field(kinds, c.hop["path"]) \
            or self.field(self.kinds(c.target), c.path)

    def person(self, path: str) -> str | None:
        """Of a path from who has any record, or who asked for it, to a field of theirs (``assignee.manager``)."""
        head, _, rest = path.partition(".")
        if head not in person_paths.BY_NAME or not rest:
            return None
        members = person_paths.members_type(self.hub.record_type)
        f = members.field(rest) if members else None
        return self.kind(members.id) or self.field((members.id,), f["path"]) if f else None

    def condition(self, kinds, where: str | None, ctx: dict | None, rows: dict | None = None) -> str | None:
        """Of a condition: every field it reads of the record, of whom the record names, of a row the widget counts, and of the
        record the view is of."""
        try:
            paths = expr.paths(where) if where else []
        except expr.ExprError:
            return None
        of = ((ctx or {}).get("of") or {}).get("resourceType")
        rt = self.hub.record_type_for_reading(kinds[0]) if kinds else None
        for p in paths:
            root, _, rest = p.partition(".")
            if rest and root in ("record", "row") and rt is not None and person_paths.reaches(rt, rest):
                what = self.path(kinds, rt, rest)
                if what:
                    return what
                continue
            what = None if not rest else self.status(kinds) if rest in (expr.WORK, expr.FORCE) else self.field(kinds, rest) if root in ("record", "row") else \
                self.field(kinds, f"{rows['path']}.*.{rest}") if root == "it" and rows else \
                self.field([of], rest) if root == "of" and of else None
            if what:
                return what
        return None

    def progress(self, rt, p: dict) -> str | None:
        """Of how far along each record of ``rt`` is: the records counted for it, by the field that ties them to it and both conditions."""
        counted = self.hub.record_type(p["type"])
        if counted is None:
            return None
        kinds, ctx = tuple(self.kinds(counted.id)), {"of": {"resourceType": rt.id}}
        return self.kind(counted.id) or next((x for c in (p.get("where"), p["done"]) if (x := _stopped(
            self, kinds, counted, {"kind": "count", "via": p["via"], "where": c}, ctx))), None)


class _Losing(_Asks):
    """The same questions, asked for nobody: what a widget reads that types would no longer have. ``lost``: those fields, by type."""

    def __init__(self, hub, lost: dict[str, list[dict]]):
        super().__init__(hub, None)
        self.lost = lost

    def kinds(self, rtype: str) -> list[str]:
        return self.hub.family(rtype)

    def kind(self, rtype: str) -> None:
        return None

    def field(self, kinds, path: str, where: str | None = None) -> str | None:
        return next((f["label"] for t in kinds if (f := visibility.looks_into(self.lost.get(t) or [], path))), None)


def reads_lost(hub, v, lost: dict[str, list[dict]]) -> bool:
    """Whether a widget of the view ``v`` reads one of ``lost`` (fields, by the type that would no longer have them), whoever opens it."""
    asks, ctx = _Losing(hub, lost), {"of": {"resourceType": v.of}} if v.of else None
    return any(_loses(asks, w, ctx) for w in v.widgets)


def _loses(asks: _Losing, w: dict, ctx: dict | None) -> bool:
    from .any_record import is_any, named
    hub = asks.hub
    if is_any(w):   # of who has a record it may read more, and of the types its query names their own fields
        people = [*(p.partition(".")[2] for c in (w.get("where"), *(q["where"] for q in w.get("quick") or [])) for p in _read_by(c)), f"{w.get('sort')}.name"]
        return any(asks.person(p) for p in people) or any(asks.path(asks.kinds(rt.id), rt, name) for rt, name in named(hub, w))
    rt = state_keys.viewed(hub, w["type"]) if w.get("source", "records") == "records" and w.get("type") else None
    if rt is None:
        return False
    w = views_rows.resolved(hub, w)
    kinds, more = _listed(asks, rt, w, tuple(asks.kinds(rt.id))), hub.record_type(w["add"]) if w.get("add") else None
    return bool(_stopped(asks, kinds, rt, w, ctx) or _dressed(asks, kinds, rt, w, ctx) != w
                or any(asks.condition(kinds, q["where"], ctx) for q in w.get("quick") or [])
                or more and asks.path(asks.kinds(more.id), more, w.get("via")))   # (what its Add fills in)


def _read_by(cond: str | None) -> list[str]:
    try:
        return expr.paths(cond) if cond else []
    except expr.ExprError:
        return []


def seen_by(hub, member: dict, w: dict, ctx: dict | None = None) -> Seen:
    """What ``member`` sees of the widget ``w`` in a view opened as ``ctx`` (``views.context``) says. It reads definitions
    and access only, never a record. A widget of work, of runs or of sign-offs reads no field that is kept apart here: its
    rows are worked out for the viewer where they are read (``views.rows_for``, ``views.signature_rows``)."""
    from .any_record import is_any   # it stands on the views' queries, which read this module as they load
    if is_any(w):  # it reads what every record has, none of it kept apart, and of whom each names what they may read of a member
        apart = hub.fixed_types()   # as a search of everything has it (``query.readable_types``)
        kinds = tuple(t for t in hub.record_types() if t not in apart and t != hub.view_type() and hub.may_read(member, t))
        asks = _Asks(hub, member)
        note = next((x for p in _read_by(w.get("where")) if (x := asks.person(p.partition(".")[2]))), None)   # (what they know of a person)
        if w.get("sort") and asks.person(f"{w['sort']}.name"):
            w = {**w, "sort": None}
        return Seen(note if kinds else "needs access to a type of record", kinds, w)
    rt = state_keys.viewed(hub, w["type"]) if w.get("source", "records") == "records" and w.get("type") else None
    if rt is None:
        return Seen(None, (), w)
    w = views_rows.resolved(hub, w)
    asks = _Asks(hub, member)
    note = asks.kind(rt.id)
    if note:
        return Seen(note, (), w)
    kinds = tuple(asks.kinds(rt.id))
    reads = _listed(asks, rt, w, kinds)
    return Seen(_stopped(asks, reads, rt, w, ctx), kinds, _dressed(asks, reads, rt, w, ctx))


def _listed(asks: _Asks, rt, w: dict, kinds: tuple[str, ...]) -> tuple[str, ...]:
    """The kinds of record the widget's rows may be of: the viewer's kinds of its type, and the others in its tree when it
    lists every kind of it or all that is under the viewed record."""
    from .views import kinds_base
    from .views_query import subtree_via
    hub = asks.hub
    more = hub.family(kinds_base(hub, rt.id)) if w.get("every_kind") else hub.tree_types(rt.id) if subtree_via(hub, w) else ()
    return tuple(dict.fromkeys((*kinds, *(t for t in more if asks.kind(t) is None))))


def _stopped(asks: _Asks, kinds, rt, w: dict, ctx: dict | None) -> str | None:
    """Why the widget isn't worked out for the viewer, or None: what it needs of a field it can't be drawn without."""
    from . import views_history
    from .views_query import measure_paths, parse_measure, table_of, via_field
    kind, rows, via, needed = w.get("kind"), None, None, []
    try:
        rows = table_of(rt, w["rows_of"]) if w.get("rows_of") else None
        needed += measure_paths(parse_measure(w["measure"])[1]) if w.get("measure") else []
        via = via_field(rt, w["via"])["path"] if w.get("via") else None
    except ValueError:
        pass  # said by whoever works it out
    needed += [w.get(k) for k in ("x", "series", *(("group_by",) if kind in ("board", "chart", "history") else ()),
                                  *(("start", "end") if kind == "timeline" else ("date",) if kind == "calendar" else ()))]
    of = ((ctx or {}).get("of") or {}).get("resourceType")
    days = [*views_history.reads_of(w), w.get("kept")] if kind == "history" and of else []
    return next((x for x in (
        asks.field(kinds, rows["path"]) if rows else None, *(asks.path(kinds, rt, p, rows) for p in needed),
        asks.condition(kinds, w.get("where"), ctx, rows), asks.field((rt.id,), via) if via else None,
        *(asks.field((of,), p) for p in days if p)) if x), None)


def _dressed(asks: _Asks, kinds, rt, w: dict, ctx: dict | None) -> dict:
    """The widget without what only dresses its records and the viewer may not read."""
    hub, out = asks.hub, dict(w)
    rows = views_rows.table(hub, w)
    if w.get("columns"):
        # a column is there where any space of theirs shows the field: each row is as its record is told to them, empty where it is closed.
        # Over a table's rows: only where every space shows it
        listed = None if w.get("rows_of") else field_lines.SOMEWHERE
        out["columns"] = [c for c in w["columns"] if (views_words.readable(asks, kinds, c, rows) if views_words.computed(c)
                                                      else not asks.path(kinds, rt, c["path"], rows, where=listed))]
    for k in ("sort", "lanes", "sections", *(("group_by",) if w.get("kind") == "timeline" else ())):
        if w.get(k) and asks.path(kinds, rt, w[k], rows):
            out[k] = None
    f = rt.field(w["sections"]) if out.get("sections") and w.get("sections_where") else None
    if f and any(asks.condition(asks.kinds(t), w["sections_where"], ctx)
                 for t in f.get("target") or [] if hub.record_type(t) and not asks.kind(t)):
        out["sections"] = None
    rank = schema.rank_field(rt) if w.get("order") else None
    if rank and asks.field(kinds, rank["path"]):
        out["order"] = None
    if w.get("progress") and asks.progress(rt, w["progress"]):
        out["progress"] = None
    return out


def reads(hub, member: dict, rtype: str) -> bool:
    """Whether the viewer may read records of a widget's type: for one of any type (``Record``), of one type at least."""
    if rtype == schema.ROOT:
        return any(hub.may_read(member, t) for t in hub.record_types())
    return hub.record_type_for_reading(rtype) is not None and hub.may_read(member, rtype)


# ------------------------------------------------------------------------------------------------ records pointed at
def may_open(hub, member: dict, ref: str, reach=None) -> bool:
    """Whether the viewer may open the record at ``ref``: they read its kind, and it is in their reach (``reach``: theirs,
    when the caller has it). A member, and a kind this organization doesn't have, are nothing to keep."""
    t = ref.partition("/")[0]
    return t in hub.member_types() or hub.record_type_for_reading(t) is None or bool(hub.may(member, "view", ref, reach=reach))


def closed(hub, member: dict, refs) -> set[str]:
    """Those of ``refs`` the viewer can't open (``may_open``), asked of the database together: one read for the lot, and
    none where the viewer reaches every record of the kinds they read."""
    out, left, ok = set(), set(), {}
    for ref in {r for r in refs if isinstance(r, str) and "/" in r}:
        t = ref.partition("/")[0]
        if t not in ok:
            ok[t] = None if t in hub.member_types() or hub.record_type_for_reading(t) is None else hub.may_read(member, t)
        if ok[t] is not None:
            (left if ok[t] else out).add(ref)
    frag = hub.reach_filter(member, sorted({r.partition("/")[0] for r in left})) if left else None
    if frag:
        out |= {r["_id"] for r in hub.db.records.find({"$and": [{"_id": {"$in": sorted(left)}}, {"$nor": [frag]}]}, fields=["_id"])}
    return out


def rows_shut(hub, member: dict | None, refs) -> set[str]:
    """Those of the records ``refs`` that the viewer is shown no row about, and no link to in one (``visibility.row_shown``), asked together: the ones they can't
    open (``closed``), and the ones a subject's directive withholds from them."""
    if visibility._sees_all(member):
        return set()
    refs = {r for r in refs if r}
    out = closed(hub, member, refs)
    if hub.restrictions.any():
        kinds = {t for t in {r.partition("/")[0] for r in refs - out} if t not in hub.member_types() and hub.record_type_for_reading(t) is not None}
        reach = hub.reach(member)
        out |= {r for r in refs - out if r.partition("/")[0] in kinds and hub.kept_from(member, r, reach=reach)}
    return out


ROWS_SHUT = "rows about records you may not open are not counted"


def open_rows(hub, member: dict | None, recs: list[dict], left: set | None = None) -> list[dict]:
    """``recs``, as the viewer is handed them, with the rows of their tables as they are shown them (``visibility.row_shown``), whoever fills
    the table in: a view lists, counts and compares a record as its page shows it, and saves none back. ``left`` is given the names and paths
    of the tables that lose a row (``rows_said``), but for a row about a record that a limit keeps from them; of a link that a row is
    without, nothing says so."""
    tables = {t: [f for f in rt.fields if f["type"] == "table" and "*" not in f["path"]] for t in {r.get("resourceType") or "" for r in recs}
              if (rt := hub.record_type_for_reading(t)) is not None}
    if visibility._sees_all(member) or not any(tables.values()):
        return recs
    of = [[(f, [x for x in rows if isinstance(x, dict)]) for f in tables.get(r.get("resourceType") or "", ())
           if isinstance(rows := schema.first(r, f["path"]), list)] for r in recs]
    shut = rows_shut(hub, member, (x for fs in of for f, rows in fs for row in rows for x in visibility.row_refs(all_about(f["columns"]), row)))
    if not shut:
        return recs
    reach, out = hub.reach(member), []
    silent = {r for r in shut if visibility.not_there(reach, r)}
    for rec, fs in zip(recs, of):
        for f, rows in fs:
            kept = [x for row in rows if (x := visibility.row_shown(f["columns"], row, shut.__contains__)) is not None]
            if kept != rows:
                rec = schema.put(rec, f["path"], kept)
            if left is not None and any(not silent.intersection(on) for row in rows if shut.intersection(on := visibility.row_refs(f["columns"], row))):
                left |= {f["name"], f["path"]}
        out.append(rec)
    return out


def all_about(cols: list[dict]) -> list[dict]:
    """The columns of a table, those that only link to a record (``row_link``) as any others: for every record a row names."""
    return [{**c, "row_link": False} for c in cols]


def rows_said(w: dict, left: set[str]) -> str | None:
    """That rows were left out, where a widget's condition, group or measure reads one of the tables they were in."""
    read = [p.removeprefix("record.").removeprefix("row.") for x in (w.get("where"), w.get("measure")) for p in _read_by(x)]
    return ROWS_SHUT if any(p == t or p.startswith(f"{t}.") for p in [*read, w.get("group_by") or ""] for t in left) else None


def once(words: list) -> list:
    """The words of a cell that holds several values, with ``NOT_SHOWN`` said once however many records it stands for."""
    return [x for i, x in enumerate(words) if x != NOT_SHOWN or NOT_SHOWN not in words[:i]]


def pointed_at(rt, row: dict, path: str | None) -> str | None:
    """The record a row points at by ``path`` (a field that names one record, or what is kept beside it: its display); a
    row of work or of a run (``rt`` None) points at its ``record``."""
    if rt is None:
        return schema.ref_of(row.get("record")) if path == "record" else None
    path = str(path or "")
    f = next((f for f in rt.fields if f["type"] == "reference" and not f.get("list") and "*" not in f["path"]
              and path in (n + end for n in (f["name"], f["path"]) for end in ("", ".display", ".reference"))), None)
    return schema.ref_of(schema.first(row, f["path"])) if f else None


def group_of(hub, member: dict, w: dict, path: str, rows: list[dict], plain):
    """What puts each of ``rows`` in its group by ``path``: ``plain(row)``, or ``NOT_SHOWN`` for one that points at a
    record the viewer can't open."""
    rt = state_keys.viewed(hub, w["type"]) if w.get("source", "records") == "records" and w.get("type") else None
    shut = closed(hub, member, {pointed_at(rt, r, path) for r in rows})
    return (lambda r: NOT_SHOWN if pointed_at(rt, r, path) in shut else plain(r)) if shut else plain
