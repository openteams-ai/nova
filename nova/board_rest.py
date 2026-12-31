"""The way from a board's column to all of its records: the address of the type's own list (``nova/listing.py``) that
shows exactly the records the column counts, for a column that draws only some of them.

    a board of Task by status, where "record.assignee == me", lanes "team":
    /records/Task?f.assignee=ada&f.status=open&f.team=core

The widget's condition, the record the view is of, the column's values and the lane's are each made a filter of that
list. What a list's filters cannot say (an ``or`` over two fields, a sum, words inside a text, a stage a card waits at
that is no state of its own) gives no address: the column then says how many it left out and links to nothing, never to
other records. Nor does it hold the reference of a record its reader can't open: a column or a lane "Not shown" gives no
address (``nova/views_access.py``). An address made is still counted, as its reader would see the list, and is given only
when the list holds as many records as the column.
"""

from __future__ import annotations

from datetime import date, timedelta

from . import expr, listing, person_paths, schema, state_keys, views_access, views_query

EMPTY = (None, "", [], {})
RANGES = ("number", "decimal", "date")  # what ``<=`` and ``>=`` say as a list's range does (a time's day is a whole day there)


class _Unsaid(Exception):
    """A list's filters cannot say this."""


def link(hub, member: dict, w: dict, ctx: dict | None, rows: list[dict], *, column: list, lane: list | None = None,
         places=None, others: bool = False) -> str | None:
    """The address of the list of exactly ``rows`` (every record of one column of the board ``w``, in one ``lane`` of it
    when it has lanes), or None when there is no such list. ``column`` and ``lane``: the keys they are drawn under
    (``places``: the key each row has, ``views.board_key``). ``others``: the column is the board's "Other", the records in
    none of its named ones."""
    if not rows:
        return None

    def first(rt, said: dict) -> None:
        asked = {p.partition(".")[2] for p in expr.paths(w["where"])} if w.get("where") else set()
        _put(said, *_column(hub, member, rt, w["group_by"], rows, column, places, others, w["group_by"] in asked))
        if lane is not None:
            _put(said, *_column(hub, member, rt, w["lanes"], rows, lane, None, False, w["lanes"] in asked))
    return _address(hub, member, w, ctx, len(rows), first)


def every(hub, member: dict, w: dict, ctx: dict | None, count: int) -> str | None:
    """The address of the list of the ``count`` records the widget ``w`` lists, when it draws only some of them; None when a list's
    filters can't say which they are."""
    return _address(hub, member, w, ctx, count, lambda rt, said: None)


def _address(hub, member: dict, w: dict, ctx: dict | None, count: int, first) -> str | None:
    """The list of the widget's records, with what ``first`` adds to its filters; None unless it holds exactly ``count``."""
    rt = hub.record_type(w["type"]) if w.get("source") == "records" and w.get("type") else None
    if rt is None or w.get("every_kind") or not hasattr(hub.records, "reindex"):
        return None
    today = hub.engine.now().date().isoformat()
    try:
        said: dict[str, str] = {}
        first(rt, said)
        _of(hub, rt, w, ctx, said)
        if w.get("where"):
            fixed = {"today": today, **{k: ctx[k] for k in ("of", "period", "me") if k in (ctx or {})}}
            node = expr.Parser(w["where"]).parse()
            if expr.unders(node):
                raise _Unsaid  # a list's filters say what a record is kept in, not what lies anywhere below
            node = views_query.reference_words(hub, member, rt, node)
            _where(rt, node, fixed, said)
    except _Unsaid:
        return None
    named = {x.removeprefix("!") for k, text in said.items() if (rt.field(k) or {}).get("type") == "reference" for x in text.split(",")}
    if views_access.closed(hub, member, named):
        return None  # a record they can't open is named by no address, though they see how many point at it
    query = {listing.PREFIX + k: v for k, v in said.items()}
    lst = listing.parse(hub, member, rt, query)
    if lst.problems or len(lst.chips) != len(query):
        return None
    if hub.count_records(member, w["type"], match=lst.match) != count:
        return None  # the list and the board read some of these records differently: not the same set
    return f"/records/{rt.id}?{listing.encode(query)}"


def _put(said: dict, name: str, text: str) -> None:
    """One filter a field, as an address holds them."""
    if said.setdefault(name, text) != text:
        raise _Unsaid


def _field(rt, path: str) -> dict:
    """The field at a path as a view reads it (by where it is kept, never by its name), one a list can be filtered by."""
    f = next((g for g in rt.fields if g["path"] == path), None) \
        or next((g for g in rt.fields if g["type"] == "reference" and path == g["path"] + ".reference"), None) \
        or next((g for g in person_paths.every(rt) if path == g["name"]), None)
    if f is None or f["type"] not in listing.FILTER_TYPES or "*" in f["path"]:
        raise _Unsaid
    return f


def _text(f: dict, v) -> str:
    """A value as an address says it, refused where the address would read it as something else."""
    if isinstance(v, bool):
        if f["type"] != "boolean":
            raise _Unsaid
        return "true" if v else "false"
    if f["type"] == "reference":
        v = schema.ref_of(v)
    if f["type"] == "boolean" or v in EMPTY or isinstance(v, (dict, list)):
        raise _Unsaid
    text = str(v)
    if text != text.strip() or "," in text or ".." in text or text.startswith("!") \
            or text.lower() in ("none", listing.ME, listing.TODAY, *listing.REVISING_WORDS):
        raise _Unsaid
    if f["type"] == "choice" and f.get("choices") != [] and next((c for c in f.get("choices") or [text] if str(c).lower() == text.lower()), None) != v:
        raise _Unsaid  # not one of its choices any more, or another that differs only by its capitals
    return text


def _any(f: dict, values: list) -> str:
    texts = list(dict.fromkeys(_text(f, v) for v in values))
    if not texts or len(texts) > listing.MAX_VALUES:
        raise _Unsaid
    return ",".join(texts)


# ------------------------------------------------------------------------------------------ the column and the lane
def _column(hub, member, rt, path: str, rows: list, keys: list, places, others: bool,
            asked: bool) -> tuple[str, str]:
    """The filter of the records in one column (or lane): the values its records hold, and those a column of states
    holds with no record in them now (``asked``: not those, the widget's own condition reads the field)."""
    f = _field(rt, path)
    if f.get("list"):
        raise _Unsaid
    lc = rt.lifecycle or {}
    states = bool(lc) and f["path"] == lc["path"]
    in_force = hub.in_force_states(rows) if states and lc.get("in_use") else {}
    flows = state_keys.of(hub, member, rt) if states else None

    def held(r):
        ref = f"{r.get('resourceType') or rt.id}/{r.get('id')}"
        v = in_force.get(ref) or schema.first(r, f["path"])
        if states and flows:
            v = flows.key(r, v, rt.id)
        if states and places is not None and places(r) != str(v or "none"):
            raise _Unsaid  # drawn at a stage of its work, which its state (what a list reads) does not say
        return v
    values = [held(r) for r in rows]
    if f["type"] == "boolean":
        yes = {bool(v) for v in values}
        if len(yes) > 1:
            raise _Unsaid
        return f["name"], "true" if yes == {True} else "!true"  # no and nothing written are one column
    filled = [v for v in values if v not in EMPTY]
    if any(v == 0 and isinstance(v, (int, float)) for v in filled):
        raise _Unsaid  # a board has nought with what is not set
    choices = f.get("choices") or []
    if states and flows:
        choices = [k for k, *_ in flows.states(rt)]
    empty = len(filled) < len(values)
    if f["type"] == "choice" and not asked:  # (a condition on the field itself may keep one of them out)
        filled += [k for k in keys if k in choices]
    if not empty or not filled:
        return f["name"], _any(f, filled) if filled else "none"
    if not choices or not others:  # some with a value and some with none: only "not these" says it
        raise _Unsaid
    return f["name"], "!" + _any(f, [c for c in choices if c not in filled])


def _of(hub, rt, w: dict, ctx: dict | None, said: dict) -> None:
    """The record a view is of: the filter that its records' field names it."""
    ref = (ctx or {}).get("ref")
    if w.get("via"):
        if views_query.subtree_via(hub, w):
            raise _Unsaid  # every level below it, not the records whose field names it
        f = next((g for g in rt.fields if w["via"] in (g["name"], g["path"]) and g["type"] == "reference"), None)
    elif (ctx or {}).get("about"):
        f = next((g for g in rt.fields if g["type"] == "reference" and g.get("rel") == "subject"), None)
    else:
        return
    if f is None or not ref or f.get("list") or "*" in f["path"]:
        raise _Unsaid
    _put(said, f["name"], ref)


# ------------------------------------------------------------------------------------------ the widget's condition
def _where(rt, node, fixed: dict, said: dict) -> None:
    """The condition's parts (all of them true) as filters. A part that is only about a field already given its values
    (the column's own) says nothing more: every record with those values has passed it."""
    parts, todo = [], [node]
    while todo:
        n = todo.pop()
        if n[0] == "truthy" and n[1][0] in ("and", "or", "not", "cmp"):  # (a and b), in brackets
            n = n[1]
        if n[0] == "and":
            todo += [n[2], n[1]]
        else:
            parts.append(n)
    given, ranges = set(said), {}
    for n in parts:
        about = {p.split(".", 1)[1] if "." in p else "" for p in views_query._paths_in(n) if p.split(".")[0] in ("record", "row")}
        if not about:
            if not expr.evaluate(n, fixed):
                raise _Unsaid
            continue
        if len(about) == 1:
            f = next((g for g in rt.fields if about & {g["path"], g["path"] + ".reference"}), None)
            if f is not None and f["name"] in given:
                continue
        name, text, side = _part(rt, n, fixed)
        if side is None:
            _put(said, name, text)
        elif (name, side) in ranges or name in said:
            raise _Unsaid
        else:
            ranges[name, side] = text
    for name in dict.fromkeys(k for k, _ in ranges):
        _put(said, name, f"{ranges.get((name, 'lo'), '')}..{ranges.get((name, 'hi'), '')}")


def _path(n) -> str | None:
    root, _, rest = n[1].partition(".") if n[0] == "path" else ("", "", "")
    return rest if root in ("record", "row") and rest else None


def _part(rt, n, fixed: dict) -> tuple[str, str, str | None]:
    """One comparison as ``(field, what follows =, which end of a range it is)``."""
    neg = False
    while n[0] in ("not", "truthy") and n[1][0] in ("not", "truthy", "cmp", "path"):
        neg, n = neg != (n[0] == "not"), n[1]
    if n[0] == "path":  # record.done: it is set, or yes
        f = _field(rt, _path(n) or "")
        if f["type"] in ("number", "decimal"):
            raise _Unsaid  # nought is as good as nothing there
        if f["type"] == "boolean":
            return f["name"], "!true" if neg else "true", None
        return f["name"], "none" if neg else "!none", None
    if n[0] != "cmp":
        raise _Unsaid
    sym, a, b = n[1:]
    if _path(a) is None and _path(b) is not None:
        if sym == "in":  # 'red' in record.tags: a list that holds it (inside a text, no filter says)
            f = _field(rt, _path(b))
            if not f.get("list") or views_query._reads_record(a):
                raise _Unsaid
            return f["name"], ("!" if neg else "") + _text(f, expr.evaluate(a, fixed)), None
        a, b, sym = b, a, {"<": ">", ">": "<", "<=": ">=", ">=": "<="}.get(sym, sym)
    if _path(a) is None or views_query._reads_record(b):
        raise _Unsaid
    f = _field(rt, _path(a))
    if f.get("list"):
        raise _Unsaid
    v = expr._comparable(expr.evaluate(b, fixed))
    if sym in ("==", "!="):
        neg = neg != (sym == "!=")
        text = "none" if v is None else _text(f, v)
        return f["name"], ("!" if neg else "") + text, None
    if sym == "in":
        if not isinstance(v, list):
            raise _Unsaid
        return f["name"], ("!" if neg else "") + _any(f, v), None
    if neg or f["type"] not in RANGES or v is None:
        raise _Unsaid
    if sym in ("<", ">"):  # a day before or after: the next one, in or out
        if f["type"] != "date":
            raise _Unsaid
        try:
            v = (date.fromisoformat(v) + timedelta(days=1 if sym == ">" else -1)).isoformat()
        except (TypeError, ValueError, OverflowError):
            raise _Unsaid from None
    return f["name"], _text(f, v), "hi" if sym in ("<", "<=") else "lo"
