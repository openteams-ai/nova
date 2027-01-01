"""A view's numbers, worked out in the database: a measure, dates by day, week, month, quarter or year, one reference followed,
and a value over time (``views.py`` says what a widget may hold; this is how its numbers are made).

    [[widget]]
    kind = "line"                    # count | chart | line
    type = "Order"
    measure = "sum(total)"           # sum | avg | min | max of a number or decimal field (min, max: a date too);
                                     # none: how many records
    x = "placed_on:month"            # line: a date or time field by month, quarter or year
    series = "customer.owner"        # line, optional: a line per value (the 8 largest, the rest as "Other")
    where = "record.status != 'void'"

A path is a field of the type, by its name or its path (a table's column at ``lines.*.amount``), or one reference
followed to a field of the record it names (``customer.owner``: the reference must be one value naming one type). A
date or time ends in ``:day``, ``:week`` (from its Monday), ``:month``, ``:quarter`` or ``:year`` to group by it; a time with a zone is grouped in the
organization's own time zone.

What it reads is what the member may read. The type, and the type a reference reaches, must be in data classes they
read, and so must every field it reads, or the widget says what it needs instead of a number. What a subject's
restriction withholds from them is null here, as it is missing from the records they are shown, so a withheld
record is still counted as its row is still listed, and none of its values is summed.

A total is exact: a decimal field's sum, least and most are exact, and its average is rounded half up to the field's
places. A number field's are floats, and compare in the database to 15 digits. A table's column is summed in each
record, then over the records (its average is not said: of the lines, or of each record's total?). A computed
widget's ``where`` compares fields with values and ``today``; arithmetic over a record's fields is for a table or a
list. At most 1000 groups are shown.

A view of one record may list, or work out numbers over, the records whose reference field names it (a widget's
``via``): the links index says which records, and the field is read to be sure. ``me`` in a ``where`` is the reader's
member id (``views.scope``), and a reference field in a ``where`` is the record it names, written plainly or with its
display.

A widget may count a table's rows in place of its records (``rows = "lines"``): each row once, carrying its record's
fields. Its paths may name the table's columns (``lines.*.account``) and follow one reference from a column
(``lines.*.account.group``); its measure is a column of the table, or a net of two (``sum(lines.*.amount_in -
lines.*.amount_out)``, a missing side as 0), and in its ``where`` ``it`` is the row. A record withheld from the reader
as a whole is not counted, and the widget says how many were not; nor is a row about a record they may not open. A net of two fields of a record is summed too
(``sum(paid - refunded)``), the two being decimals or numbers alike.
"""

from __future__ import annotations

import functools
import json
import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from bson.decimal128 import Decimal128

from . import decimals, expr, person_paths, schema, state_keys, views_access, visibility
from .finished import Finished

BUCKETS = ("day", "week", "month", "quarter", "year")
MEASURES = ("sum", "avg", "min", "max")
NUMERIC = ("number", "decimal")
DATES = ("date", "datetime")
CHANGED = "meta.lastUpdated"  # when a record last changed: kept on every record, a field of no type
MAX_GROUPS = 1000
MAX_SERIES = 8
OTHER = "Other"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_PATH = re.compile(r"[A-Za-z_][A-Za-z0-9_\-]*(\.([A-Za-z0-9_\-]+|\*))*")
_MEASURE = re.compile(r"\s*([A-Za-z_]+)\s*\((.*)\)\s*")
_ZONED = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?(Z|[+-][0-9]{2}:[0-9]{2})$"
_WORDS = {"sum": "Total", "avg": "Average", "min": "Least", "max": "Most"}
_KEPT = {"resourceType", "id", "meta"}  # what a withheld record's stub keeps, besides whose it is


class Untranslatable(ValueError):
    """A condition the database cannot work out as the hub does."""


# ============================================================================================ paths and columns
def parse_path(text) -> tuple[str, str | None]:
    """``placed_on:month`` as ``("placed_on", "month")``. Raises ValueError, in words."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("a path is a field's name or its path (placed_on, customer.owner); a date or time may end "
                         "in :day, :week, :month, :quarter or :year")
    path, colon, bucket = text.strip().partition(":")
    if not _PATH.fullmatch(path):
        raise ValueError(f"{text!r} is not a path: a field's name, or names joined by dots (customer.owner)")
    if colon and bucket not in BUCKETS:
        raise ValueError(f"{text!r}: a date or time is grouped by :day, :week, :month, :quarter or :year")
    return path, bucket or None


def measure_paths(body: str) -> list[str]:
    """A measure's paths: one, or the two of a net (``amount_in - amount_out``: a minus between spaces)."""
    return [p.strip() for p in re.split(r"\s+-\s+", body.strip())]


def parse_measure(text) -> tuple[str, str]:
    """``sum(total)`` as ``("sum", "total")``; a net, ``sum(paid - refunded)``, as ``("sum", "paid - refunded")``
    (``measure_paths`` splits it). Raises ValueError, in words."""
    m = _MEASURE.fullmatch(text) if isinstance(text, str) else None
    if not m or m.group(1) not in MEASURES:
        raise ValueError("measure is sum(field), avg(field), min(field) or max(field), or a net: sum(field - field)")
    parts = measure_paths(m.group(2))
    if len(parts) > 2:
        raise ValueError("measure: a net is one field less another: sum(amount_in - amount_out)")
    if len(parts) == 2 and m.group(1) != "sum":
        raise ValueError(f"measure: a net of two fields is summed: sum({parts[0]} - {parts[1]})")
    paths = []
    for one in parts:
        path, bucket = parse_path(one)
        if bucket:
            raise ValueError(f"measure: {m.group(1)}() reads a field as it is, not by {bucket}")
        paths.append(path)
    return m.group(1), " - ".join(paths)


@dataclass
class Col:
    """What a widget's path reads: where its value is, in the record it is read from, and what kind of value."""
    text: str
    path: str                # its place in the record it is read from (lines.*.amount)
    label: str
    owner: str               # the type of that record
    type: str | None = None  # the field's type; None: a key of the record that is no field of it
    field: dict | None = None
    bucket: str | None = None
    hop: dict | None = None  # the reference field followed to reach it
    target: str | None = None
    table: bool = False      # a table's column: a value in each row
    many: bool = False       # more than one value in a record
    row: bool = False        # read from each row the widget counts (``rows``), or through a reference in it
    parts: tuple | None = None  # a net: the two columns, the second taken from the first

    @property
    def unit(self) -> str:
        return str((self.field or {}).get("unit") or "")


def _col(f: dict, rt, *, table: bool = False) -> Col:
    many = table or bool(f.get("list")) or "*" in f["path"] or f["type"] in ("list", "table")
    return Col(text=f["path"], path=f["path"], label=f["label"], owner=rt.id, type=f["type"], field=f, table=table,
               many=many)


def table_of(rt, name) -> dict:
    """The table a widget's ``rows`` names, by its name or path. Raises ValueError, in words."""
    t = next((f for f in rt.fields if f["type"] == "table" and name in (f["name"], f["path"])), None)
    if t is None:
        tables = [f["name"] for f in rt.fields if f["type"] == "table"]
        raise ValueError(f"rows: {rt.label} has no table {name!r}" + (f" (its tables: {', '.join(tables)})" if tables
                                                                      else " (it has none)"))
    return t


def _row_col(type_of, rt, rows: dict, path: str) -> Col:
    """A column of the rows a widget counts (``lines.*.account``), or one reference followed from one
    (``lines.*.account.group``)."""
    name, _, rest = path[len(rows["path"]) + 3:].partition(".")
    cell = next((c for c in rt.cells() if c["table"] == rows["name"] and c["name"] == name), None)
    if cell is None:
        raise ValueError(f"{path!r}: {rows['label']} has no column {name!r} (its columns: "
                         f"{', '.join(c['name'] for c in rows['columns'])})")
    if not rest:
        return Col(text=path, path=cell["path"], label=cell["label"], owner=rt.id, type=cell["type"], field=cell,
                   row=True)
    if cell["type"] != "reference":
        raise ValueError(f"{path!r}: {cell['label']} is {schema.a_an(cell['type'])} column, not a reference to follow")
    target = type_of(cell["target"][0]) if len(cell.get("target") or []) == 1 else None
    if target is None:
        raise ValueError(f"{path!r}: {cell['label']} is followed only when it names one type")
    if rest in ("reference", "display"):
        return Col(text=path, path=f"{cell['path']}.{rest}", label=cell["label"], owner=rt.id, row=True)
    inner = _find(type_of, target, rest, False)
    if inner.table:
        raise ValueError(f"{path!r}: a table's column is not read through a reference")
    inner.hop, inner.target, inner.label, inner.row = cell, target.id, f"{cell['label']} › {inner.label}", True
    return inner


def _row_hop(rt, path: str) -> dict | None:
    """The table whose reference column ``path`` follows (``lines.*.account.group``), or None."""
    t = next((t for t in rt.fields if t["type"] == "table" and path.startswith(t["path"] + ".*.")), None)
    name, _, rest = path[len(t["path"]) + 3:].partition(".") if t else ("", "", "")
    ok = rest and any(c["table"] == t["name"] and c["name"] == name and c["type"] == "reference" for c in rt.cells())
    return t if ok else None


def _find(type_of, rt, path: str, hop: bool, rows: dict | None = None) -> Col:
    if rows is not None and path.startswith(rows["path"] + ".*."):
        return _row_col(type_of, rt, rows, path)
    f = next((f for f in rt.fields if path in (f["name"], f["path"])), None)
    if f is not None:
        return _col(f, rt)
    c = next((c for c in rt.cells() if c["path"] == path), None)
    if c is not None:
        return _col(c, rt, table=True)
    if path == CHANGED:
        return Col(text=path, path=path, label="Last changed", owner=rt.id, type="datetime")
    if person_paths.reaches(rt, path):
        return _person_col(type_of, rt, path, hop)
    t = _row_hop(rt, path)
    if t is not None and hop:  # lines.*.account.group: followed from each row
        raise ValueError(f"{path!r}: a table's column is followed to the record it names row by row: say "
                         f"\"rows\": \"{t['name']}\"")
    head, _, rest = path.partition(".")
    ref = next((f for f in rt.fields if f["name"] == head and f["type"] == "reference"), None)
    if ref is not None and rest:
        if not hop:
            raise ValueError(f"{path!r}: a view follows one reference, not two")
        target = type_of(ref["target"][0]) if len(ref["target"]) == 1 else None
        if ref.get("list") or "*" in ref["path"] or target is None:
            raise ValueError(f"{path!r}: {ref['label']} is followed only when it is one reference to one type")
        if rest in ("reference", "display"):
            return Col(text=path, path=f"{ref['path']}.{rest}", label=ref["label"], owner=rt.id)
        inner = _find(type_of, target, rest, False)
        if inner.table:
            raise ValueError(f"{path!r}: a table's column is not read through a reference")
        inner.hop, inner.target, inner.label = ref, target.id, f"{ref['label']} › {inner.label}"
        return inner
    if head in rt.top_keys():
        return Col(text=path, path=path, label=path, owner=rt.id)
    names = [f["name"] for f in rt.fields]
    import difflib
    near = difflib.get_close_matches(head, names, n=1)
    raise ValueError(f"{rt.label} has no field {path!r}" + (f" (did you mean {near[0]!r}?)" if near else
                                                           f" (its fields: {', '.join(names)})"))


def _person_col(type_of, rt, path: str, hop: bool) -> Col:
    """The record's assignee or reporter, or a field of the record Nova keeps of a person it names (``assignee.manager``)."""
    who, f, members = person_paths.in_database(type_of, rt, path)
    if f is None:
        return Col(text=path, path=who["path"], label=who["label"], owner=rt.id, type="member", field=who)
    if not hop:
        raise ValueError(f"{path!r}: a view follows one reference, not two")
    col = _col(f, members)
    col.text, col.hop, col.target, col.label = path, who, members.id, f"{who['label']} › {f['label']}"
    return col


def resolve(type_of, rt, text: str, rows: dict | None = None) -> Col:
    """What a widget's path (``customer.owner``, ``placed_on:month``) reads of ``rt``'s records, or of each of the
    ``rows`` it counts (a table field); ``type_of`` gives a record type by its id. Raises ValueError, in words."""
    path, bucket = parse_path(text)
    col = _find(type_of, rt, path, True, rows)
    col.text, col.bucket = text, bucket
    if bucket and col.type not in DATES:
        raise ValueError(f"{text!r}: only a date or a time is grouped by {bucket} ({col.label} is "
                         f"{col.type or 'no field'})")
    return col


def columns_of(type_of, rt, w: dict) -> dict:
    """A widget's paths, resolved: ``{"fn", "m", "g", "s", "x", "rows"}`` (a measure's function and column, the
    group's, the series' and the x axis' columns, or None; the table whose rows it counts, or None). Raises
    ValueError, in words."""
    rows = table_of(rt, w["rows_of"]) if w.get("rows_of") else None
    out = {"fn": None, "m": None, "g": None, "s": None, "x": None, "rows": rows}
    if w.get("measure"):
        fn, body = parse_measure(w["measure"])
        parts = [resolve(type_of, rt, p, rows) for p in measure_paths(body)]
        ok = NUMERIC + (DATES if fn in ("min", "max") else ())
        for c in parts:
            if c.type not in ok:
                raise ValueError(f"measure: {fn}() reads {schema.a_an(' or '.join(ok))} field; {c.label} is "
                                 f"{c.type or 'no field of ' + rt.label}")
            if c.many and not c.table:
                raise ValueError(f"measure: {c.label} holds a list; a measure reads one value of each record, or a "
                                 f"table's column")
            if rows is not None and not c.row:
                raise ValueError(f"measure: each row of {rows['label']} is counted once, so the measure is one of "
                                 f"its columns ({rows['path']}.*.<column>); {c.label} is in every row of its record")
            if c.table and len(parts) == 2:
                raise ValueError(f"measure: a net of a table's columns is worked out row by row: say "
                                 f"\"rows\": \"{c.field['table']}\"")
            if c.table and fn == "avg":
                raise ValueError(f"measure: avg() over a table's column is not said (the average of the lines, or "
                                 f"of each record's total?): use sum(), or a field of the record")
        c = parts[0]
        if len(parts) == 2:
            a, b = parts
            if a.type != b.type:
                raise ValueError(f"measure: a net is of two decimal fields or two number fields ({a.label} is "
                                 f"{a.type}, {b.label} is {b.type})")
            if a.unit and b.unit and a.unit != b.unit:
                raise ValueError(f"measure: {a.label} is in {a.unit} and {b.label} in {b.unit}")
            scale = max(int((x.field or {}).get("scale") or 0) for x in parts)
            c = Col(text=body, path=a.path, label=f"{a.label} less {b.label}", owner=a.owner, type=a.type,
                    field={"scale": scale, "unit": a.unit or b.unit}, row=a.row, parts=(a, b))
        out["fn"], out["m"] = fn, c
    for key, name in (("group_by", "g"), ("series", "s"), ("x", "x")):
        if w.get(key) and not (key == "group_by" and w["kind"] not in ("chart", "board")):
            c = resolve(type_of, rt, w[key], rows)
            if c.many:
                raise ValueError(f"{key}: {c.label} holds more than one value in a record; use a field that holds "
                                 f"one")
            out[name] = c
    return out


def computed(hub, w: dict) -> bool:
    """Whether the widget's numbers are worked out here, not by counting the rows it lists."""
    if w["kind"] not in ("count", "chart", "line") or w["source"] not in ("records", "signatures"):
        return False
    if w["kind"] == "line" or w.get("measure") or w.get("series") or w.get("rows_of"):
        return True
    if w["source"] == "signatures":  # a chart of sign-offs: by who signed in their names, by record in its title
        return w["kind"] == "chart"
    g = w.get("group_by") if w["kind"] == "chart" else None
    if not g:
        return False
    if ":" in g:
        return True
    rt = state_keys.viewed(hub, w["type"]) if w["source"] == "records" and w.get("type") else None
    if rt is None:
        return False
    try:
        c = resolve(hub.record_type, rt, g)
        return c.hop is not None or c.field in person_paths.EVERY or c.type == "reference"   # (named by its title, for whoever may open it)
    except ValueError:  # a path through a reference that cannot be followed: worked out here, so it is said
        if person_paths.reaches(rt, g):
            return True
        head, _, rest = g.partition(".")
        return (bool(rest) and any(f["name"] == head and f["type"] == "reference" for f in rt.fields)) or \
            _row_hop(rt, g) is not None


# ============================================================================================ dates in buckets
def bucket_of(v, unit: str, tz=None, aware: bool = False) -> str | None:
    """The bucket of a date or time (``2025-03``, ``2025-Q1``, ``2025``; a day is its date, a week the date of its Monday), as the database works it out: a time with
    a zone (``aware``) on its date in ``tz``; anything that does not begin with a date, None."""
    if not isinstance(v, str):
        return None
    d = v
    if aware and re.fullmatch(_ZONED, v):
        from datetime import datetime
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00")).astimezone(tz).date().isoformat()
        except (ValueError, OverflowError):
            return None
    if unit in ("day", "week"):
        try:
            day = date.fromisoformat(d[:10]) if re.match(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", d) else None
        except ValueError:
            day = None
        if day is None:
            return None
        return (day - timedelta(days=day.weekday()) if unit == "week" else day).isoformat()
    if not re.match(r"[0-9]{4}" if unit == "year" else r"[0-9]{4}-[0-9]{2}", d):
        return None
    if unit == "year":
        return d[:4]
    if unit == "month":
        return d[:7]
    return f"{d[:4]}-Q{math.ceil(int(d[5:7]) / 3)}"


def _bucket_expr(v, unit: str, tz: str, aware: bool):
    d = "$$b"
    if aware:
        d = {"$cond": [{"$regexMatch": {"input": "$$b", "regex": _ZONED}},
                       {"$dateToString": {"date": {"$dateFromString": {"dateString": "$$b", "onError": None,
                                                                       "onNull": None}},
                                          "format": "%Y-%m-%d", "timezone": tz, "onNull": None}},
                       "$$b"]}
    if unit in ("day", "week"):
        whole = {"$dateFromString": {"dateString": {"$substrCP": ["$$d", 0, 10]}, "format": "%Y-%m-%d",
                                     "onError": None, "onNull": None}}
        if unit == "week":
            whole = {"$dateTrunc": {"date": whole, "unit": "week", "startOfWeek": "monday"}}
        cut = {"$dateToString": {"date": whole, "format": "%Y-%m-%d", "onNull": None}}
        pat = "^[0-9]{4}-[0-9]{2}-[0-9]{2}"
    elif unit == "year":
        cut, pat = {"$substrCP": ["$$d", 0, 4]}, "^[0-9]{4}"
    elif unit == "month":
        cut, pat = {"$substrCP": ["$$d", 0, 7]}, "^[0-9]{4}-[0-9]{2}"
    else:
        q = {"$toInt": {"$ceil": {"$divide": [{"$toInt": {"$substrCP": ["$$d", 5, 2]}}, 3]}}}
        cut, pat = {"$concat": [{"$substrCP": ["$$d", 0, 4]}, "-Q", {"$toString": q}]}, "^[0-9]{4}-[0-9]{2}"
    inner = {"$let": {"vars": {"d": d}, "in": {"$cond": [
        {"$and": [{"$eq": [{"$type": "$$d"}, "string"]}, {"$regexMatch": {"input": {"$ifNull": ["$$d", ""]},
                                                                          "regex": pat}}]}, cut, None]}}}
    return {"$let": {"vars": {"b": v}, "in": {"$cond": [{"$eq": [{"$type": "$$b"}, "string"]}, inner, None]}}}


def bucket_label(k: str, unit: str) -> str:
    """``2025-03`` as Mar 2025, ``2025-Q1`` as Q1 2025, a day as 14 Mar 2025, a week (its Monday) as Week of 10 Mar 2025."""
    if unit in ("day", "week") and len(k) == 10:
        try:
            d = date.fromisoformat(k)
        except ValueError:
            return k
        words = f"{d.day} {MONTHS[d.month - 1]} {d.year}"
        return f"Week of {words}" if unit == "week" else words
    if unit == "month" and len(k) == 7 and k[5:].isdigit() and 1 <= int(k[5:]) <= 12:
        return f"{MONTHS[int(k[5:]) - 1]} {k[:4]}"
    if unit == "quarter" and len(k) == 7:
        return f"{k[5:]} {k[:4]}"
    return k


def _next(k: str, unit: str) -> str:
    if unit in ("day", "week"):
        return (date.fromisoformat(k) + timedelta(days=1 if unit == "day" else 7)).isoformat()
    if unit == "year":
        return f"{int(k) + 1:04d}"
    y, n = int(k[:4]), int(k[6:] if unit == "quarter" else k[5:7])
    last = 4 if unit == "quarter" else 12
    y, n = (y + 1, 1) if n >= last else (y, n + 1)
    return f"{y:04d}-Q{n}" if unit == "quarter" else f"{y:04d}-{n:02d}"


def fill(keys, unit: str) -> list[str]:
    """Every bucket from the first to the last, those with nothing in them too."""
    ks = sorted(k for k in keys if k is not None)
    if not ks:
        return []
    out, k = [], ks[0]
    try:
        while k <= ks[-1] and len(out) < MAX_GROUPS:
            out.append(k)
            k = _next(k, unit)
    except ValueError:
        return ks
    return out if k > ks[-1] else ks


# ============================================================================================ via
def via_field(rt, name: str, hand: bool = True) -> dict:
    """The reference field of ``rt`` a widget's ``via`` names, or (``hand``) the link made by hand that ``rt`` allows
    (its ``[[link]]``, by its rel): read as a field with ``hand`` set and no path. Raises ValueError, in words (the
    checks and the page say it as it is)."""
    f = next((f for f in rt.fields if name in (f["name"], f["path"])), None)
    refs = [x["name"] for x in rt.fields if x["type"] == "reference"]
    if f is None and hand:
        x = next((x for x in rt.links if x["rel"] == name), None)
        if x:
            return {"name": x["rel"], "rel": x["rel"], "path": None, "type": "reference", "target": list(x["to"]),
                    "label": x["label"], "hand": True}
    refs += [x["rel"] for x in rt.links] if hand else []
    if f is None:
        raise ValueError(f"via: {rt.label} has no field {name!r}"
                         + (f" (its references: {', '.join(refs)})" if refs else " (it has no reference field)"))
    if f["type"] != "reference":
        raise ValueError(f"via: {rt.label}'s {f['label'].lower()} is {schema.a_an(f['type'])} field, not a reference to a record"
                         + (f" (its references: {', '.join(refs)})" if refs else ""))
    return f


def via_problem(type_of, rt, name: str, of: str) -> str | None:
    """Why ``rt``'s ``via`` field cannot name a record of the type ``of`` (a type, by its id), in words, or None."""
    try:
        f = via_field(rt, name)
    except ValueError as exc:
        return str(exc)
    vt = type_of(of)
    if vt is not None and not any(x in ("*", schema.ROOT) or x == vt.id or vt.is_a(x) for x in f["target"]):
        return (f"via: {rt.label}'s {f['label'].lower()} points at {' or '.join(f['target'])}, not at a "
                f"{schema.mid_sentence(vt.label)} (the view is of one)")
    return None


def via_ids(hub, rt, f: dict, refs: list[str], where: str | None = None, kinds=None, member: dict | None = None) -> list[str]:
    """The records of ``rt`` (and the types under it; ``kinds``: of these alone) whose field ``f`` names one of ``refs``
    (the record a view is of, under its own type and each type above it), read from the links index, each once, in order. Not one put aside,
    unless ``where`` (the widget's condition) asks for those. The links are the draft's of a record being revised: one whose
    revision in force names it is among them for a ``member`` who is shown that one, and the caller reads the field."""
    kin = set(hub.family(rt.id) if kinds is None else kinds)
    found = hub.db.links.find({"to_ref": {"$in": list(refs)}, "rel": f["rel"]}, sort=[("from_ref", 1)])
    named = {x["from_ref"] for x in found if x["from_ref"].partition("/")[0] in kin}
    if not f.get("hand"):
        named |= {ref for ref, row in hub.faces(member, sorted(kin)).items() if _names(row["data"], f, refs)}
    return sorted(named if hub.asks_for_gone(rt, where) else named - hub.gone_among(named))


def _names(rec: dict, f: dict, refs) -> bool:
    """Whether the record's field ``f`` names one of ``refs`` (a rel can be shared by two of a type's fields); a link
    made by hand is in the links index only, which has said so already."""
    return f.get("hand") or any(schema.ref_of(x) in refs for v in schema.get(rec, f["path"]) for x in (v if isinstance(v, list) else [v]))


def via_rows(hub, member, w: dict, ctx: dict | None, seen=None) -> tuple[list[dict], str | None]:
    """A records widget's records for a view of one record (``ctx``: ``views.context``), as the member may see them:
    those whose field ``w["via"]`` names it, of the kinds the member may read (``seen``: ``views_access.seen_by``). None
    of them for no record; the widget says what it needs when the member may not read the field."""
    rt = hub.record_type(w["type"])
    seen = seen or views_access.seen_by(hub, member, w, ctx)
    if seen.note:
        return [], seen.note
    refs = (ctx or {}).get("about")
    if rt is None or not refs:
        return [], None
    try:
        f = via_field(rt, w["via"])
    except ValueError as exc:
        return [], f"it cannot be worked out: {exc}"
    got = hub.records.read_many(via_ids(hub, rt, f, refs, w.get("where"), seen.kinds, member))
    shown = hub.as_shown(member, [r for r in got.values() if r])
    return hub.reachable(hub.redact_all(member, [r for r in shown if _names(r, f, refs)])), None


def subtree_via(hub, w: dict) -> bool:
    """Whether a records widget's ``via`` is its type's own tree field (``parent = "parent"``): of any kind (a tree,
    a list, a number, a chart), it then reads the whole subtree of the viewed record, every level below it, not only
    the records directly under it."""
    rt = hub.record_type(w.get("type") or "") if w.get("via") and w.get("source", "records") == "records" else None
    f = rt.field(rt.parent) if rt and rt.parent else None
    try:
        return bool(f) and via_field(rt, w["via"], hand=False)["path"] == f["path"]
    except ValueError:
        return False


def subtree_refs(hub, w: dict, ctx: dict | None, *, keep=None, cap: int | None = None) -> list[str]:
    """The records below the viewed one in its tree (``ctx``: ``views.context``), at any depth and of any type that
    shares its tree (``Hub.tree_types``), nearest first, as references: the link walk both the rows of a tree widget
    and the numbers of any other widget start from. The links index says which records name which (never a raw read of
    the records). ``keep`` (a type's id to whether to list its records): a type not kept is still walked through, so
    what is below it is found, and is left out of the answer; ``cap``: stop once that many are listed (the walk is
    bounded either way)."""
    rt = hub.record_type(w["type"])
    ctx = ctx or {}
    ref = ctx.get("ref") or next(iter(ctx.get("about") or []), None)
    if rt is None or not ref or not rt.parent:
        return []
    kinds = []
    for kt in hub.tree_types(rt.id):
        krt = hub.record_type(kt)
        kf = krt.field(krt.parent)
        kinds.append((kt, kf["rel"] or krt.parent, keep(kt) if keep else True))
    found: list[str] = []
    with_gone = hub.asks_for_gone(rt, w.get("where"))
    seen, frontier = {ref}, [ref]
    while frontier and (cap is None or len(found) < cap) and len(seen) < 20000:  # the cap bounds the walk too
        below, level = [], []
        for kt, rel, ok in kinds:
            for x in hub.db.links.find({"to_ref": {"$in": frontier}, "rel": rel,
                                        "from_ref": {"$regex": f"^{re.escape(kt)}/"}}, sort=[("from_ref", 1)]):
                if x["from_ref"] not in seen:
                    seen.add(x["from_ref"])
                    below.append(x["from_ref"])
                    if ok:
                        level.append(x["from_ref"])
        gone = set() if with_gone else hub.gone_among(level)   # one put aside is not listed
        found += [r for r in level if r not in gone]
        frontier = below
    return found


def subtree_rows(hub, member, w: dict, ctx: dict | None) -> tuple[list[dict], str | None]:
    """A records widget's records for a view of one record whose ``via`` is the tree field: every record below the
    viewed one, at any depth and of any type that shares its tree (``Hub.tree_types``), nearest first, as the member
    may see them. A tree widget shows at most ``limit`` and one more (it says when there are more); any other kind
    reads them all. A record of a type the member may not read, or whose tree field they may not read, is left out,
    and what is below it is still found: it is shown (``Hub.tree`` puts a record whose parent is left out at the
    top). (A widget whose own type's tree field is not theirs to read is not worked out: ``views_access.seen_by``.)"""
    from .visibility import hides_path
    rt = hub.record_type(w["type"])
    ctx = ctx or {}
    ref = ctx.get("ref") or next(iter(ctx.get("about") or []), None)
    if rt is None or not ref:
        return [], None

    def readable(kt: str) -> bool:
        return hub.may_read(member, kt) and not hides_path(hub, member, kt, hub.record_type(kt).field(
            hub.record_type(kt).parent)["path"])
    cap = int(w["limit"]) + 1 if w.get("kind") == "tree" else None
    found = subtree_refs(hub, w, ctx, keep=readable, cap=cap)
    shown = found if cap is None else found[:cap]
    got = hub.records.read_many(shown)
    return hub.reachable(hub.redact_all(member, [got[r] for r in shown if got.get(r)])), None


# ============================================================================================ the pipeline
def _walk(base, path: str, *, index: bool = True):
    """The value at ``path`` below ``base``, null when it is missing; ``index``: a digit takes a list's item (a
    field's path), else it is only a key (a condition reads paths as keys)."""
    e = base
    for p in path.split("."):
        step = {"$cond": [{"$eq": [{"$type": "$$o"}, "object"]},
                          {"$getField": {"field": {"$literal": p}, "input": "$$o"}}, None]}
        if index and p.isdigit():
            step = {"$cond": [{"$isArray": "$$o"}, {"$arrayElemAt": ["$$o", int(p)]}, step]}
        e = {"$let": {"vars": {"o": e}, "in": step}}
    return {"$ifNull": [e, None]}


def _ref(v):
    """A reference as the record it names (``Client/7``), whether written plainly or with its display or pin."""
    return {"$let": {"vars": {"r": v}, "in": {"$ifNull": [{"$cond": [
        {"$eq": [{"$type": "$$r"}, "object"]}, {"$getField": {"field": "reference", "input": "$$r"}}, "$$r"]}, None]}}}


def _naming(t: dict, link: bool = False) -> list[dict]:
    """The columns of a table that may name a record its rows are about: a reference, or words that are one's ``Type/id``. ``link``: those
    that only link to one (``row_link``)."""
    return [c for c in t["columns"] if c["type"] not in (*NUMERIC, *DATES, "boolean") and bool(c.get("row_link")) == link]


def _about(cols: list[dict], row: str):
    """The records a table's row names in these columns, as ``visibility.row_refs`` has them (with other words, which are no record's address)."""
    return {"$concatArrays": [{"$let": {"vars": {"v": _walk(row, c["path"])}, "in": {"$map": {
        "input": {"$cond": [{"$isArray": "$$v"}, "$$v", ["$$v"]]}, "as": "x", "in": _ref("$$x") if c["type"] == "reference" else "$$x"}}}}
        for c in cols]}


def _person(v):
    """A person as their id, however a member field holds them (``member:sam``)."""
    return {"$let": {"vars": {"m": v}, "in": {"$cond": [
        {"$eq": [{"$type": "$$m"}, "string"]}, {"$replaceOne": {"input": "$$m", "find": "member:", "replacement": ""}}, None]}}}


def _num(x):
    """A number as an exact decimal, so a decimal field and a number compare by value (0.10 == 0.1)."""
    return {"$let": {"vars": {"n": x}, "in": {"$cond": [{"$isNumber": "$$n"}, {"$toDecimal": "$$n"}, "$$n"]}}}


def _lit(v):
    if isinstance(v, Decimal):
        return Decimal128(v)
    if isinstance(v, list):
        return {"$literal": [Decimal128(x) if isinstance(x, Decimal) else x for x in v]}
    return {"$literal": v}


def _truthy(v):
    return {"$let": {"vars": {"t": v}, "in": {"$and": [
        "$$t", {"$ne": ["$$t", ""]}, {"$ne": ["$$t", {"$literal": []}]}, {"$ne": ["$$t", {"$literal": {}}]}]}}}


def _paths_in(n) -> list[str]:
    out = []
    if isinstance(n, tuple) and n and n[0] == "path":
        return [n[1]]
    for child in (n[1:] if isinstance(n, tuple) else n):
        if isinstance(child, (tuple, list)):
            out += _paths_in(child)
    return out


def _reads_record(n) -> bool:
    return any(p.split(".")[0] in ("record", "row", "it") for p in _paths_in(n))


# ---------------------------------------------------------------------------------------- a reference named in words
def _reference_field(rt, path: str) -> dict | None:
    """The one reference field of ``rt`` that ``path`` (of ``record.<path>`` or ``row.<path>``) names, else None."""
    return next((f for f in rt.fields if f["type"] == "reference" and not f.get("list") and path in (f["name"], f["path"])),
                None)


def named_refs(hub, member, f: dict, text: str) -> list[str]:
    """The records a reference field ``f`` may point at that ``text`` names, as ``Type/id``: the one whose key it is
    (``T1-12``, in any case) and those whose title it is (case and accents aside), among the types the field targets,
    as ``member`` reaches them. A title is matched only among the types the member may read (a type whose class they
    cannot read does not answer to its titles: that a record of that name exists is not for them to learn), and a field
    that may point at any record (``*``) names by key only. A condition on a reference reads a key or a title, not only
    the record's address."""
    from .records import fold
    targets = f.get("target") or []
    kin = None if not targets or any(x in ("*", schema.ROOT) for x in targets) else \
        {k for t in targets for k in hub.family(t)}
    readable = sorted(t for t in (kin or ()) if hub.record_type(t) is not None and hub.may_read(member, t))
    for t in readable:  # the titles of each type are indexed the first time they are asked for
        hub._index_titles(hub.record_type(t))
    refs: list[str] = []
    found = hub.find_key(member, text)
    if found and found.get("ref"):
        refs.append(found["ref"])
    key = fold(text).strip()
    if key and readable:
        refs += [r["_id"] for r in hub.db.titles.find({"key": key, "type": {"$in": readable}})]
    reach = hub.reach(member)
    return [r for r in dict.fromkeys(refs) if (kin is None or r.partition("/")[0] in kin) and not reach.keeps_from(r)]


class NoPlace(ValueError):
    """What is asked anywhere under a place can't be worked out for the reader: why, in words that name no place."""

    def __init__(self, words: str = "the place it asks for isn't there, or isn't open to you"):
        super().__init__(words)


def places_of(hub, member, right, targets, fixed: dict | None = None) -> frozenset[str]:
    """The places at and anywhere below what the right side of ``under`` names (a key, a title or an address, several of them,
    or ``of``, the record the view is of: ``fixed``), by the names a record's own field gives them (``Hub.places_under``).
    ``targets``: the types that may be named. Raises :class:`NoPlace`: a widget says that, never that nothing is there."""
    if right == ("path", "of") and not (fixed or {}).get("of"):
        raise NoPlace("it is of one record: open it from that record's page")
    v = expr._comparable(expr.evaluate(right, fixed or {}))
    refs: list[str] = []
    for x in v if isinstance(v, list) else [v]:
        if isinstance(x, str) and x.strip():
            refs += [x] if schema.REF_TEXT.fullmatch(x.strip()) else named_refs(hub, member, {"target": list(targets)}, x.strip())
    got = hub.places_under(member, refs)
    if got is None:
        from .owners import MAX_PLACES
        raise NoPlace(f"there are more than {MAX_PLACES} places under the one it asks for: ask for one further down")
    if not got:
        raise NoPlace
    return got


def under_problem(hub, rt, node, of: str | None) -> str | None:
    """What is wrong with what a condition over records of ``rt`` asks ``under``: another field than the one that says where
    they are kept, or something that names no place. ``rt`` None: records of any type. ``of``: the type a view is of."""
    for _, _, a, b in expr.unders(node):
        said = a[1].partition(".")[2] if a[0] == "path" else ""
        own = "place" if rt is None else (rt.owner or {}).get("field")
        if rt is not None and not own:
            return f"under asks where a record is kept, and {f'{rt.plural} are all in Setup' if hub.found_in_setup(f'{rt.id}/') else f'{schema.a_an(rt.label)} is kept in nothing'}"
        if said not in ((own,) if rt is None else (own, rt.owner["path"])):
            return f"under asks where a record is kept: say record.{own} under"
        if b == ("path", "of"):
            if not of:
                return "of is the record a view is of, and this view is of none"
        elif not (x := b[1] if b[0] == "list" else [b]) or not all(n[0] == "lit" and isinstance(n[1], str) and n[1].strip() for n in x):
            return f"record.{own} under: a place follows it, by its key or its address ('LKR-3'), or of"
    return None


def places_aside(node):
    """``node`` with each ``under`` as a comparison with no place: to check the rest of it, with no reader to find places for."""
    if isinstance(node, list):
        return [places_aside(x) for x in node]
    if not isinstance(node, tuple) or not node:
        return node
    return ("cmp", "in", node[2], ("lit", frozenset())) if node[:2] == ("cmp", "under") else tuple(places_aside(x) for x in node)


def reference_words(hub, member, rt, node, fixed: dict | None = None):
    """``node`` (a parsed condition over records of ``rt``) with each comparison of a reference field to a text that is
    no address (``owner == 'ENX-12'``, ``parent in ['Spring batch']``) made over the references that text names
    (:func:`named_refs`): ``==`` and ``in`` hold for any of them, ``!=`` for none. A text that names nothing is left as it
    was, so it matches nothing, as before. Each comparison with an address (``Batch/7f3a``) is untouched, but one by the type of every member
    (``Hub.own_ref``). What is asked
    ``under`` a place is made over the places at and below it (:func:`places_of`; ``fixed``: what the view is of), and raises
    :class:`NoPlace` when the reader has no such place."""
    def field_of(n):
        if isinstance(n, tuple) and n and n[0] == "path":
            root, _, rest = n[1].partition(".")
            if root in ("record", "row") and rest:
                return _reference_field(rt, rest)
        return None

    def wordy(n):
        return isinstance(n, tuple) and n and n[0] == "lit" and isinstance(n[1], str) and n[1].strip() \
            and not schema.REF_TEXT.fullmatch(n[1].strip())

    def former(n):   # an address by the type of them all (``Member/bo``), which the records hold by the record's own
        return n[0] == "lit" and isinstance(n[1], str) and hub.own_ref(n[1]) != n[1]

    def pick(f, lits):
        refs = []
        for lit in lits:
            refs += named_refs(hub, member, f, lit[1].strip()) if wordy(lit) else [hub.own_ref(lit[1])] if former(lit) else [lit[1]]
        return ("list", [("lit", r) for r in dict.fromkeys(refs)])

    flows = state_keys.of(hub, member, rt) if rt is not None else None
    states = {f"{root}.{p}" for root in ("record", "row") for p in (flows.path(rt), (rt.lifecycle or {}).get("field"))} if flows else set()

    def keys(lit):
        """The keys a text compared with a state names, as a search takes it; itself where it names none."""
        if lit[0] != "lit" or not isinstance(lit[1], str):
            return [lit]
        try:
            return [("lit", k) for k in flows.resolve(lit[1])] or [lit]
        except state_keys.Ambiguous as exc:
            raise NoPlace(str(exc)) from None

    def walk(n):
        if not isinstance(n, tuple) or not n:
            return n
        if n[0] == "cmp" and n[1] in ("==", "!=", "in") and n[2][0] == "path" and n[2][1] in states:
            sym, a, b = n[1], n[2], n[3]
            lits = b[1] if b[0] == "list" else [b] if sym != "in" else None
            if lits is None:
                return n
            said = [k for x in lits for k in keys(x)]
            if said == lits:
                return n
            node_in = ("cmp", "in", a, ("list", said))
            return ("not", node_in) if sym == "!=" else node_in
        if n[:2] == ("cmp", "under"):
            return ("cmp", "in", n[2], ("lit", places_of(hub, member, n[3], hub.place_types(rt), fixed)))
        if n[0] == "cmp" and n[1] in ("==", "!=", "in"):
            sym, a, b = n[1], n[2], n[3]
            f = field_of(a)
            if f is not None and sym in ("==", "!=") and (wordy(b) or former(b)):
                hit = pick(f, [b])
                if hit[1]:
                    node_in = ("cmp", "in", a, hit)
                    return node_in if sym == "==" else ("not", node_in)
            elif f is not None and sym == "in" and isinstance(b, tuple) and b[0] == "list" \
                    and all(x[0] == "lit" for x in b[1]) and any(wordy(x) or former(x) for x in b[1]):
                return ("cmp", "in", a, pick(f, b[1]))
            return n
        if n[0] in ("and", "or"):
            return (n[0], walk(n[1]), walk(n[2]))
        if n[0] in ("not", "truthy"):
            return (n[0], walk(n[1]))
        return n
    return walk(node)


class Where:
    """A view's condition as a database expression that holds exactly where ``expr.holds`` would over the
    member's records: ``column(path)`` gives the expression of ``record.<path>``, ``it(path)`` of ``it.<path>`` (a
    column of the row a widget with ``rows`` counts); ``fixed``, what a view of one record over a period reads as
    values (``of``, ``period``, ``me``: ``views.scope``). Raises Untranslatable."""

    def __init__(self, today: str, column, it=None, fixed: dict | None = None):
        self.today, self.column, self.it, self.fixed = today, column, it, fixed or {}

    def cond(self, n):
        op = n[0]
        if op == "truthy":
            return _truthy(self.val(n[1]))
        if op == "not":
            return {"$not": [self.cond(n[1])]}
        if op in ("and", "or"):  # a chain of them side by side: the database takes only so many levels one inside another
            parts, todo = [], [n]
            while todo:
                x = todo.pop()
                if x[0] == op:
                    todo += [x[2], x[1]]
                else:
                    parts.append(self.cond(x))
            return {f"${op}": parts}
        if op == "cmp" and n[3][0] == "lit" and isinstance(n[3][1], frozenset):  # the places something is kept in, however many
            return {"$in": [self.val(n[2]), {"$literal": sorted(n[3][1])}]}
        if op == "cmp":
            return self.cmp(n[1], self.val(n[2]), self.val(n[3]))
        return _truthy(self.val(n))

    def cmp(self, sym: str, a, b):
        if sym == "==":
            return {"$eq": [_num(a), _num(b)]}
        if sym == "!=":
            return {"$ne": [_num(a), _num(b)]}
        if sym == "in":
            both = {"$and": [{"$eq": [{"$type": "$$a"}, "string"]}, {"$eq": [{"$type": "$$b"}, "string"]}]}
            return {"$let": {"vars": {"a": _num(a), "b": b}, "in": {"$cond": [
                {"$isArray": "$$b"}, {"$in": ["$$a", {"$map": {"input": "$$b", "as": "x", "in": _num("$$x")}}]},
                {"$cond": [both, {"$gte": [{"$indexOfCP": ["$$b", "$$a"]}, 0]}, False]}]}}}
        same = {"$or": [{"$and": [{"$isNumber": "$$a"}, {"$isNumber": "$$b"}]},
                        {"$and": [{"$eq": [{"$type": "$$a"}, "string"]}, {"$eq": [{"$type": "$$b"}, "string"]}]}]}
        op = {"<": "$lt", "<=": "$lte", ">": "$gt", ">=": "$gte"}[sym]
        return {"$let": {"vars": {"a": _num(a), "b": _num(b)}, "in": {"$cond": [same, {op: ["$$a", "$$b"]}, False]}}}

    def val(self, n):
        op = n[0]
        if op == "lit":
            return _lit(n[1])
        if op == "list":
            if all(x[0] == "lit" for x in n[1]):
                return _lit([x[1] for x in n[1]])
            return [self.val(x) for x in n[1]]
        if op == "path":
            root, _, rest = n[1].partition(".")
            if root in ("record", "row"):
                if not rest:
                    raise Untranslatable("a computed widget's where compares fields with values and today, not "
                                         "the whole record")
                return self.column(rest)
            if root == "it" and self.it is not None:
                if not rest:
                    raise Untranslatable("a computed widget's where compares a row's columns with values, not the "
                                         "whole row")
                return self.it(rest)
            if root == "today":
                return _lit(None if rest else self.today)
            if root == "me" and "me" in self.fixed:  # the reader's own id: a value, not a record
                return _lit(None if rest else self.fixed["me"])
            if root in self.fixed:
                if not rest:
                    raise Untranslatable(f"a computed widget's where compares {root}'s fields with values, not "
                                         f"{root} itself")
                return _lit(expr.evaluate(n, self.fixed))
            return _lit(None)  # nothing else is in a view's condition
        if op in ("shift", "arith", "neg", "call"):
            if _reads_record(n):
                raise Untranslatable("a computed widget's where compares fields with values and today (a sum or a "
                                     "sum of fields is for a table or a list widget)")
            return _lit(expr.evaluate(n, {"today": self.today, **self.fixed}))
        return self.cond(n)


def face_stages(versions: str, faces: dict[str, dict], at: str = "", where: Iterable[str] = ()) -> list[dict]:
    """The stages that put the revision in force in the place of a draft (``Hub.faces``: ``{Type/id: its version row}``) in
    each record of a pipeline, or in the record a reference named (``at``: the ``h0`` of :meth:`Pipeline._hop`), so all that
    reads the record after them reads what its page shows: its values, and never the draft's. ``versions``: the
    collection the versions are kept in; ``where``: the paths that say where a record is kept, which stay the record's own (a
    move makes no version). Nothing for no such record. ``Hub.face_stages`` is the way to it."""
    if not faces:
        return []
    refs = sorted(faces)
    data, rid = (f"{at}.data", f"${at}._id") if at else ("data", "$_id")
    which = {"$let": {"vars": {"i": {"$indexOfArray": [{"$literal": refs}, rid]}}, "in": {"$cond": [
        {"$gte": ["$$i", 0]}, {"$arrayElemAt": [{"$literal": [faces[r]["_id"] for r in refs]}, "$$i"]}, ""]}}}
    where = list(where)
    return [{"$set": {"_face": which, **({"_kept": {f"p{i}": f"${data}.{p}" for i, p in enumerate(where)}} if where else {})}},
            {"$lookup": {"from": versions, "localField": "_face", "foreignField": "_id",
                         "pipeline": [{"$project": {"data": 1}}], "as": "_face"}},
            {"$set": {data: {"$cond": [{"$gt": [{"$size": "$_face"}, 0]}, {"$mergeObjects": [
                {"$arrayElemAt": ["$_face.data", 0]}, {"meta": f"${data}.meta"}]}, f"${data}"]}}},
            *([{"$set": {f"{data}.{p}": f"$_kept.p{i}" for i, p in enumerate(where)}}] if where else []),
            {"$unset": ["_face", "_kept"]}]


class Pipeline:
    """The aggregation that works out a widget's groups over the records of ``rt`` the member may see: of its type
    and every type under it (a widget reads the fields the named type has)."""

    def __init__(self, hub, member, rt, *, today: str, tz: str = "UTC", rows: dict | None = None,
                 about: list[str] | None = None, fixed: dict | None = None, via: dict | None = None,
                 where: str | None = None):
        self.hub, self.member, self.rt, self.today, self.tz, self.rows = hub, member, rt, today, tz, rows
        self.fixed = fixed or {}
        self.coll = hub.db.records.c.name
        kin = hub.readable_family(member, rt.id)   # each kind by its own scheme
        first: dict = {"type": kin[0] if len(kin) == 1 else {"$in": kin}}
        # what the member may reach under scopes: in the first match, so a record out of reach is never counted, and
        # (below) in each reference followed, so one out of reach reads as a value they need access to
        self.reach_cond = hub.there_filter(member, kin, aside=hub.asks_for_gone(rt, where))   # nor what is put aside
        self.hop_reach = hub.reach_filter(member, None)
        if via:  # a view of one record: the records whose field ``via`` names it (the links index says which)
            first["_id"] = {"$in": via_ids(hub, rt, via, about or [], where, kin, member)}
        elif about:  # ... or the records about it, by its reference under any type it is
            first["subject"] = {"$in": list(about)}
        self.kin = kin
        self.stages: list[dict] = [{"$match": {"$and": [first, self.reach_cond]}}]
        if via and via.get("path"):  # the field is read, to be sure of what a rel shared by two fields of a type says
            held = _walk("$data", via["path"].removesuffix(".*"))
            named = {"$in": [_ref("$$v"), {"$literal": list(about or [])}]}
            self.stages.append({"$match": {"$expr": {"$let": {"vars": {"v": held}, "in": {"$cond": [
                {"$isArray": "$$v"},
                {"$anyElementTrue": [{"$map": {"input": "$$v", "as": "x", "in": {"$in": [
                    _ref("$$x"), {"$literal": list(about or [])}]}}}]}, named]}}}}})
        self.after: list[dict] = []  # once the rows are unwound: the references followed from a row
        self.hops: dict[str, int] = {}
        self.where_cols: dict[str, tuple[str, dict]] = {}
        self._masks: dict[str, dict] = {}
        self._base = list(self.stages)   # the records it is of, before anything is followed
        self._shut: dict[str, tuple[list[str], list[str]]] = {}

    # ---------------------------------------------------------------- what a restriction withholds
    def masks(self, rt) -> dict:
        """What is withheld of records of ``rt``'s family: each type's, together."""
        if rt.id not in self._masks:
            out: dict = {"subjects": set(), "records": set(), "fields": {}}
            for t in self.hub.family(rt.id):
                one = self.hub.restrictions.masks_for(self.member, self.hub.record_type(t) or rt)
                out["subjects"] |= set(one["subjects"])
                out["records"] |= set(one["records"])
                for fp, ss in one["fields"].items():
                    out["fields"].setdefault(fp, set()).update(ss)
            self._masks[rt.id] = out
        return self._masks[rt.id]

    @staticmethod
    def _kept(rt) -> set[str]:
        return _KEPT | {f["path"].split(".")[0] for f in rt.fields if f["type"] == "reference" and (
            f.get("rel") == "subject" or (rt.part_of or {}).get("field") == f["name"])}

    def withheld(self, rt, subj: str, rid: str):
        """Whether a record of ``rt`` is withheld from the member as a whole (at its subject's request), or false."""
        mk, conds = self.masks(rt), []
        if mk["subjects"]:
            conds.append({"$and": [{"$in": [subj, sorted(mk["subjects"])]}, {"$ne": [rid, subj]}]})
        if mk["records"]:
            conds.append({"$in": [{"$concat": [rid, "|", {"$ifNull": [subj, ""]}]}, sorted(mk["records"])]})
        return {"$or": conds} if conds else {"$literal": False}

    def masked(self, v, rt, path: str, subj: str, rid: str):
        """``v`` (the value at ``path`` of a record of ``rt``), or null where the member is not shown it."""
        from .visibility import _inside
        mk, conds = self.masks(rt), []
        if path.split(".")[0] not in self._kept(rt) and (mk["subjects"] or mk["records"]):
            conds.append(self.withheld(rt, subj, rid))
        subs = sorted({s for fp, ss in mk["fields"].items()
                       if path == fp or _inside(path, fp) or _inside(fp, path) for s in ss})
        if subs:
            conds.append({"$in": [subj, subs]})
        return {"$cond": [{"$or": conds}, None, v]} if conds else v

    # ---------------------------------------------------------------- a table's rows
    def table(self, t: dict):
        """The rows of the table ``t`` in each record as its page shows them (``visibility.row_shown``): without those about a record the
        member may not open, so nothing counts, adds up or tests what such a row says, and with nothing in a cell that only links to one."""
        rows, (about, links) = _walk("$data", t["path"]), self.shut(t)
        kept = "$$t"
        if about:
            kept = {"$filter": {"input": kept, "as": "row", "cond": {
                "$eq": [{"$setIntersection": [_about(_naming(t), "$$row"), {"$literal": about}]}, {"$literal": []}]}}}
        if links:
            row = "$$row"
            for c in _naming(t, True):
                row = {"$let": {"vars": {"row": row}, "in": {"$cond": [{"$in": [_ref(_walk("$$row", c["path"])), {"$literal": links}]},
                                                                      {"$unsetField": {"field": {"$literal": c["path"]}, "input": "$$row"}}, "$$row"]}}}
            kept = {"$map": {"input": kept, "as": "row", "in": row}}
        return rows if kept == "$$t" else {"$let": {"vars": {"t": rows}, "in": {"$cond": [{"$isArray": "$$t"}, kept, "$$t"]}}}

    def shut(self, t: dict) -> tuple[list[str], list[str]]:
        """The records the member may not open that rows of the table ``t`` are about, and those that rows only link to: read once, however
        many rows there are. Not of a record withheld from them, whose rows are said to be nothing (``unwind``, ``masked``)."""
        if t["path"] not in self._shut:
            rows, kinds = _walk("$data", t["path"]), [cols for cols in (_naming(t), _naming(t, True))]
            named = [{"$reduce": {"input": {"$cond": [{"$isArray": rows}, rows, {"$literal": []}]}, "initialValue": {"$literal": []},
                                  "in": {"$setUnion": ["$$value", _about(cols, "$$this")]}}} if cols else {"$literal": []} for cols in kinds]
            found = list(self.hub.db.records.aggregate([
                *self._base, {"$match": {"$expr": {"$not": [self.withheld(self.rt, "$subject", "$_id")]}}},
                {"$project": {"_id": 0, "r": {"$concatArrays": [{"$map": {"input": x, "as": "r", "in": {"r": "$$r", "link": {"$literal": bool(n)}}}}
                                                               for n, x in enumerate(named)]}}}, {"$unwind": "$r"},
                {"$match": {"r.r": {"$regex": f"^{schema.REF_TEXT.pattern}$"}}}, {"$group": {"_id": "$r"}}])) if any(kinds) else []
            shut = views_access.rows_shut(self.hub, self.member, [x["_id"]["r"] for x in found])
            self._shut[t["path"]] = tuple(sorted(x["_id"]["r"] for x in found if x["_id"]["link"] == link and x["_id"]["r"] in shut) for link in (False, True))
        return self._shut[t["path"]]

    # ---------------------------------------------------------------- values
    def _hop(self, f: dict, target: str, row: bool = False) -> int:
        """The reference ``f`` followed to a record of ``target`` (a column of the rows counted, ``row``: from each row), or the person a
        member field names, to the record Nova keeps of them, read as its own page shows it."""
        if f["path"] not in self.hops:
            i = len(self.hops)
            at = _walk("$_rows", f["path"].rpartition(".*.")[2]) if row else _walk("$data", f["path"])
            to = _ref(at) if f["type"] != "member" else {"$let": {"vars": {"p": _person(at)}, "in": {   # (null: null; a person's is of their kind)
                "$cond": [{"$eq": [{"$type": "$$p"}, "string"]}, [{"$concat": [f"{t}/", "$$p"]} for t in self.hub.member_kind_types().values()], None]}}}
            ref = self.masked(to, self.rt, f["path"], "$subject", "$_id")
            (self.after if row else self.stages).extend([
                {"$set": {f"r{i}": ref}},
                {"$lookup": {"from": self.coll, "localField": f"r{i}", "foreignField": "_id",
                             "pipeline": [*([{"$match": self.hop_reach}] if self.hop_reach else []),
                                          {"$project": {"type": 1, "subject": 1, "data": 1}}], "as": f"h{i}"}},
                {"$set": {f"h{i}": {"$arrayElemAt": [f"$h{i}", 0]}}},
                *self.hub.face_stages(self.member, self.hub.family(target), f"h{i}")])
            self.hops[f["path"]] = i
        return self.hops[f["path"]]

    def unwind(self) -> list[dict]:
        """Each of the table's rows as one document, carrying its record (``_rows``); a record withheld from the
        member as a whole is one row of nothing, marked (``_h``) to be said and not counted."""
        rows = self.table(self.rows)
        return [{"$set": {"_h": self.withheld(self.rt, "$subject", "$_id")}},
                {"$set": {"_rows": {"$cond": ["$_h", {"$literal": [None]}, {"$let": {"vars": {"t": rows}, "in": {
                    "$cond": [{"$isArray": "$$t"}, "$$t", {"$literal": []}]}}}]}}},
                {"$unwind": "$_rows"}]

    def read(self, col: Col):
        """A column's value in each record (a table's column: its values in the record's rows; a column of the rows
        counted: its value in the row), masked."""
        if col.hop:
            i = self._hop(col.hop, col.target, col.row)
            kin = self.hub.readable_family(self.member, col.target)   # a kind the member may not read: no value
            base = {"$cond": [{"$in": [f"$h{i}.type", kin]}, f"$h{i}.data", None]}
            rt, subj, rid = self.hub.record_type(col.target), f"$h{i}.subject", f"$h{i}._id"
        else:
            base, rt, subj, rid = "$data", self.rt, "$subject", "$_id"
        if col.table:
            tpath, _, name = col.path.rpartition(".*.")
            t = next((f for f in self.rt.fields if f["type"] == "table" and f["path"] == tpath), None) if base == "$data" else None
            rows = self.table(t) if t else _walk(base, tpath)
            v = {"$map": {"input": {"$cond": [{"$isArray": rows}, rows, []]}, "as": "row",
                          "in": _walk("$$row", name)}}
        elif col.row and not col.hop:
            v = _walk("$_rows", col.path[len(self.rows["path"]) + 3:])
            if col.type == "reference":
                v = _ref(v)
        else:
            v = _walk(base, col.path)
            if col.type == "reference":
                v = _ref(v)
            elif col.type == "member" and col.hop:
                v = _person(v)
            elif base == "$data":
                v = self.keyed(col.path, v)
        return self.masked(v, rt, col.path, subj, rid)

    def keyed(self, path: str, v):
        """``v``, the value at ``path``; where it is a record's state, its key (``state_keys``)."""
        flows = state_keys.of(self.hub, self.member, self.rt)
        return flows.expression(v) if flows and path == flows.path(self.rt) else v

    def key(self, col: Col):
        v = self.read(col)
        return _bucket_expr(v, col.bucket, self.tz, col.type == "datetime") if col.bucket else v

    def measure(self, fn: str, col: Col):
        if col.parts:  # a net: the first less the second, a missing one as 0; nothing when both are missing
            a, b = (self.measure("sum", c) for c in col.parts)
            return {"$let": {"vars": {"a": a, "b": b}, "in": {"$cond": [
                {"$and": [{"$eq": ["$$a", None]}, {"$eq": ["$$b", None]}]}, None,
                {"$subtract": [{"$ifNull": ["$$a", 0]}, {"$ifNull": ["$$b", 0]}]}]}}}
        v = self.read(col)

        def ok(x):
            return {"$isNumber": x} if col.type in NUMERIC else {"$eq": [{"$type": x}, "string"]}
        if col.table:
            return {"$let": {"vars": {"cells": v}, "in": {"$cond": [
                {"$isArray": "$$cells"},
                {f"${'sum' if fn == 'sum' else fn}": {"$filter": {"input": "$$cells", "as": "c", "cond": ok("$$c")}}},
                None]}}}
        return {"$let": {"vars": {"m": v}, "in": {"$cond": [ok("$$m"), "$$m", None]}}}

    def where_col(self, path: str):
        if path in (expr.WORK, expr.FORCE) and path not in self.where_cols:   # whether the work on it is finished, or it is in
            kin = self.hub.readable_family(self.member, self.rt.id)          # force: each kind by its own marks
            ends = Finished(self.hub, self.member, kin)
            made = ends.expression if path == expr.WORK else ends.live_expression
            self.where_cols[path] = (f"w{len(self.where_cols)}", made(lambda v, rt, at: self.masked(v, self.rt, at, "$subject", "$_id")))
        if path not in self.where_cols:
            if person_paths.reaches(self.rt, path):
                try:
                    v = self.read(_person_col(self.hub.record_type, self.rt, path, True))
                except ValueError as exc:
                    raise Untranslatable(str(exc)) from None
            else:
                t = next((f for f in self.rt.fields if f["type"] == "table" and path in (f["name"], f["path"])), None)
                v = self.masked(self.table(t) if t else self.keyed(path, _walk("$data", path, index=False)), self.rt, path,
                                "$subject", "$_id")
            if self._is_reference(path):  # the record it names, written plainly or with its display, as Python reads it
                v = _ref(v)
            self.where_cols[path] = (f"w{len(self.where_cols)}", v)
        return "$" + self.where_cols[path][0]

    def _is_reference(self, path: str) -> bool:
        """Whether ``record.<path>`` is one reference field of the type (a list of them is read as it is)."""
        return any(f["type"] == "reference" and not f.get("list") and path in (f["name"], f["path"])
                   for f in self.rt.fields)

    def it_col(self, path: str):
        """``it.<path>`` in a condition: the column of the row counted."""
        if "it." + path not in self.where_cols:
            v = self.masked(_walk("$_rows", path, index=False), self.rt, f"{self.rows['path']}.*.{path}", "$subject",
                            "$_id")
            if any(c["table"] == self.rows["name"] and c["name"] == path and c["type"] == "reference"
                   for c in self.rt.cells()):
                v = _ref(v)
            self.where_cols["it." + path] = (f"w{len(self.where_cols)}", v)
        return "$" + self.where_cols["it." + path][0]

    # ---------------------------------------------------------------- the stages
    def build(self, cols: dict, node=None, *, group: bool = True) -> list[dict]:
        """The pipeline; ``group=False``: each record's projected row (``g``, ``s``, ``x``, ``m``; counting rows,
        ``h``: of a record withheld), for checking. Counting rows, a group's ``held`` is how many withheld records
        it would have had, and its ``n`` leaves them out."""
        proj: dict = {"_id": 0}
        for k in ("g", "s", "x"):
            proj[k] = self.key(cols[k]) if cols.get(k) else {"$literal": None}
        proj["m"] = self.measure(cols["fn"], cols["m"]) if cols.get("m") else {"$literal": None}
        match = Where(self.today, self.where_col, self.it_col if self.rows else None, self.fixed).cond(node) \
            if node is not None else None
        for name, e in self.where_cols.values():
            proj[name] = e
        if self.rows:
            proj["h"] = "$_h"
        # each record as the member is shown it, before anything of it is read
        out = [self.stages[0], *self.hub.face_stages(self.member, self.kin), *self.stages[1:],
               *(self.unwind() + self.after if self.rows else []), {"$project": proj}]
        if match is not None:
            out.append({"$match": {"$expr": {"$or": ["$h", match]} if self.rows else match}})
        if group:
            n = {"$sum": {"$cond": ["$h", 0, 1]}} if self.rows else {"$sum": 1}
            held = {"held": {"$sum": {"$cond": ["$h", 1, 0]}}} if self.rows else {}
            out += [{"$group": {"_id": {"g": "$g", "s": "$s", "x": "$x"}, "n": n, "sum": {"$sum": "$m"},
                                "c": {"$sum": {"$cond": [{"$isNumber": "$m"}, 1, 0]}},
                                "lo": {"$min": "$m"}, "hi": {"$max": "$m"}, **held}},
                    {"$sort": {"_id": 1}}, {"$limit": MAX_GROUPS + 1}]
        return out


# ============================================================================================ groups in Python
def _hkey(v):
    n = decimals.number(v)
    return ("n", n) if n is not None else ("v", json.dumps(v, sort_keys=True, default=str))


def _add(a, b):
    """a + b: exactly when either is a decimal (a float through its text), else as Python adds."""
    if a is None:
        return b
    if b is None:
        return a
    if isinstance(a, Decimal) or isinstance(b, Decimal):
        return decimals.CTX.add(Decimal(decimals.number(a)), Decimal(decimals.number(b)))
    return a + b


def _sum(nums: list):
    if any(isinstance(n, Decimal) for n in nums):
        total = Decimal(0)
        for n in nums:
            total = decimals.CTX.add(total, Decimal(decimals.number(n)))
        return total
    if any(isinstance(n, float) for n in nums):
        return math.fsum(nums)  # as the database adds floats
    return sum(nums)


def group_rows(rows) -> list[dict]:
    """Rows of ``g``, ``s``, ``x`` and ``m`` in groups, as the pipeline's ``$group`` makes them (the signatures
    source, worked out here, and the check that the two agree)."""
    acc: dict = {}
    for r in rows:
        k = {"g": r.get("g"), "s": r.get("s"), "x": r.get("x")}
        a = acc.setdefault(tuple(_hkey(k[x]) for x in ("g", "s", "x")), {"_id": k, "n": 0, "vals": [], "held": 0})
        if r.get("h"):  # a row of a record withheld: said, not counted
            a["held"] += 1
            continue
        a["n"] += 1
        if r.get("m") is not None:
            a["vals"].append(r["m"])
    out = []
    for a in acc.values():
        nums = [v for v in a["vals"] if decimals.number(v) is not None]
        out.append({"_id": a["_id"], "n": a["n"], "sum": _sum(nums), "c": len(nums),
                    "lo": min(a["vals"], default=None), "hi": max(a["vals"], default=None), "held": a["held"]})
    return out


def merge(accs) -> dict:
    out = {"n": 0, "sum": 0, "c": 0, "lo": None, "hi": None}
    for a in accs:
        out["n"] += a["n"]
        out["sum"] = _add(out["sum"], a["sum"])
        out["c"] += a["c"]
        for k, pick in (("lo", min), ("hi", max)):
            if a[k] is not None:
                out[k] = a[k] if out[k] is None else pick(out[k], a[k])
    return out


def _exact(v, scale) -> Decimal:
    d = Decimal(decimals.number(v)) if not isinstance(v, Decimal) else v
    return d.quantize(Decimal(1).scaleb(-int(scale or 0)), context=decimals.CTX)


def value_of(fn: str | None, col: Col | None, acc: dict | None):
    """A group's number: how many, or the measure (exact for a decimal field)."""
    if acc is None:  # nothing in the group: none of them, a sum of nothing; no average, least or most
        if fn == "sum" and col is not None and col.type == "decimal":
            return _exact(0, (col.field or {}).get("scale"))
        return 0 if fn in (None, "sum") else None
    if fn is None:
        return acc["n"]
    if fn == "avg":
        if not acc["c"]:
            return None
        if col.type != "decimal":
            return float(acc["sum"]) / acc["c"]
        v = decimals.CTX.divide(Decimal(decimals.number(acc["sum"])), Decimal(acc["c"]))
    else:
        v = acc["sum" if fn == "sum" else "lo" if fn == "min" else "hi"]
    if v is None:
        return None
    if col.type == "decimal":
        return _exact(v, (col.field or {}).get("scale"))
    return v


def text_of(v, unit: str = "") -> str:
    """A number as a person reads it: 12,345.60 CAD, 14%; a date as it is; nothing as a dash."""
    if v is None:
        return "–"
    if isinstance(v, bool) or not isinstance(v, (int, float, Decimal)):
        return str(v)
    if isinstance(v, Decimal):
        t = format(v, ",f")
    elif isinstance(v, int):
        t = format(v, ",")
    else:
        t = format(Decimal(repr(round(v, 6))), ",f")
    return t + ("%" if unit == "%" else f" {unit}" if unit else "")


# ============================================================================================ labels
class Labels:
    """A group's value in words, for this member: a record by its title (those they can't open are one group, "Not
    shown": ``together``), a member by name, a choice or state in its words, a bucket as Mar 2025."""

    def __init__(self, hub, member):
        self.hub, self.member, self.seen, self.reach = hub, member, [], None
        self._titles: dict[str, str] = {views_access.NOT_SHOWN: views_access.NOT_SHOWN}

    def closed(self, col: Col | None, keys) -> set[str]:
        """Those of a column's values that point at a record the member can't open."""
        return views_access.closed(self.hub, self.member, keys) if col is not None and col.type == "reference" else set()

    def together(self, cols: dict, groups: list[dict]) -> list[dict]:
        """The groups with every record the member can't open as one value (``finish`` adds up those of one value)."""
        for name in ("g", "s"):
            shut = self.closed(cols[name], (g["_id"][name] for g in groups))
            for g in groups if shut else ():
                if g["_id"][name] in shut:
                    g["_id"] = {**g["_id"], name: self.shut_group(g["_id"][name])}
        return groups

    def said(self, refs: list[str]) -> bool:
        """Whether a widget says that it leaves out rows about records the member can't open, where these are all of them."""
        self.reach = self.reach or self.hub.reach(self.member)
        return bool(visibility.kept_quiet(self.reach, refs))

    def shut_group(self, ref: str) -> str | None:
        """The group of the rows that point at a record the member can't open: "Not shown", or, where a limit keeps it from them, that of the rows
        that point at none (``visibility.without_limited``)."""
        self.reach = self.reach or self.hub.reach(self.member)
        return None if visibility.not_there(self.reach, ref) else views_access.NOT_SHOWN

    def title(self, ref: str) -> str:
        if ref in self._titles:
            return self._titles[ref]
        hub, t, rid = self.hub, *ref.partition("/")[::2]
        out = ref
        if rid and t in hub.member_types():
            out = self.member_name(rid)
        elif rid and hub.record_type(t) and hub.may_read(self.member, t):
            rec = hub.records.read(t, rid)
            if rec:
                red = hub.face_of(self.member, rec)
                self.seen.append(red)
                out = hub.short_title(red)
        self._titles[ref] = out
        return out

    def member_name(self, mid) -> str:
        mid = str(mid).removeprefix("member:")
        try:
            return self.hub.member(mid)["name"]
        except Exception:  # noqa: BLE001 - gone: its id
            return mid

    def __call__(self, col: Col, k) -> str:
        if k is None:
            return "none"
        if col.bucket:
            return bucket_label(str(k), col.bucket)
        if col.type == "reference":
            return self.title(str(k))
        if col.type == "member":
            return self.member_name(k)
        if col.type == "choice" and col.field is not None:
            rt = state_keys.viewed(self.hub, col.owner)
            if rt is not None and rt.lifecycle and col.field["path"] == rt.lifecycle["path"]:
                return state_keys.of(self.hub, self.member, rt).words().get(k) or rt.state_label(k)
            words = schema.choice_words(col.field, k)
            return schema.state_words(words) if words == str(k) and re.fullmatch(r"[a-z][a-z0-9_-]*", words) else words
        if isinstance(k, bool):
            return "Yes" if k else "No"
        if decimals.number(k) is not None:
            return text_of(decimals.number(k))
        return str(k)

    def tag(self, col: Col, k) -> str:
        """What tells apart two values with the same words: a record's key, else the value itself."""
        return (self.hub.key_of(str(k)) or str(k)) if col.type == "reference" else str(k)

    def names(self, col: Col, keys) -> dict:
        out = {k: self(col, k) for k in keys}
        same = Counter(out.values())
        return {k: (f"{v} ({self.tag(col, k)})" if same[v] > 1 and k not in (None, views_access.NOT_SHOWN) else v)
                for k, v in out.items()}


def order(hub, col: Col, keys, names: dict) -> list:
    """A chart's bars: a bucket's in time, a choice's (a lifecycle's too) in its own order, others by their words; none last."""
    if col.bucket:
        return sorted(keys, key=lambda k: (k is None, str(k or "")))
    rank: dict = {}
    if col.type == "choice":
        rt = state_keys.viewed(hub, col.owner)
        if rt is not None and rt.lifecycle and (col.field or {}).get("path") == rt.lifecycle["path"]:
            rank = {s: i for i, s in enumerate(state_keys.all_keys(hub, rt))}
        elif col.field is not None and not col.field.get("list"):  # a choice in the order its field lists them
            rank = {str(c): i for i, c in enumerate(col.field.get("choices") or [])}
    return sorted(keys, key=lambda k: (k is None, rank.get(k, len(rank)), names[k].casefold()))


# ============================================================================================ the widget's numbers
def finish(hub, w: dict, cols: dict, groups: list[dict], labels, *, truncated: bool = False) -> dict:
    """The computed part of a widget from its groups: ``stat`` (a count), ``counts`` and ``texts`` (a chart, by
    label), ``line`` (``{"x", "series": [{"name", "values", "texts"}], "unit", "measure"}``)."""
    fn, mc = cols["fn"], cols["m"]
    unit = mc.unit if mc else ""
    out = {"computed": True, "total": sum(g["n"] for g in groups), "rows": [], "counts": {}, "texts": {},
           "stat": None, "line": None, "aside": None}
    asides = [f"only the first {MAX_GROUPS} groups are shown"] if truncated else []
    if w["kind"] == "count":
        v = value_of(fn, mc, merge(groups) if groups else None)
        out["number"], out["stat"] = v, text_of(v, unit)
    elif w["kind"] == "chart":
        gc = cols["g"]
        by: dict = {}
        for g in groups:
            by.setdefault(_hkey(g["_id"]["g"]), []).append(g)
        accs = {v[0]["_id"]["g"]: merge(v) for v in by.values()}
        keys = list(accs)
        if gc.bucket:
            keys = fill(keys, gc.bucket) + ([None] if None in accs else [])
        names = labels.names(gc, keys)
        for k in order(hub, gc, keys, names):
            v = value_of(fn, mc, accs.get(k))
            out["counts"][names[k]] = v
            out["texts"][names[k]] = text_of(v, unit)
        if fn == "sum":  # the badge beside a total says the total of the bars, not how many records they hold
            got = sum((Decimal(decimals.number(v) or 0) for v in out["counts"].values()), Decimal(0))
            out["measured"] = text_of(_exact(got, (mc.field or {}).get("scale")) if mc.type == "decimal"
                                      else int(got) if got == got.to_integral_value() else float(got), unit)
    else:
        xc, sc = cols["x"], cols["s"]
        dropped = sum(g["n"] for g in groups if g["_id"]["x"] is None)
        if dropped:
            asides.append(f"{dropped} with no {schema.mid_sentence(xc.label)} {'is' if dropped == 1 else 'are'} not drawn")
        xs = fill({g["_id"]["x"] for g in groups}, xc.bucket)
        cells: dict = {}
        for g in groups:
            if g["_id"]["x"] is not None:
                cells.setdefault(_hkey(g["_id"]["s"]), {"key": g["_id"]["s"], "at": {}})["at"].setdefault(
                    g["_id"]["x"], []).append(g)
        series = list(cells.values())
        if sc is not None:
            def size(s):
                total = merge([a for v in s["at"].values() for a in v])
                return value_of(fn, mc, total) if fn in (None, "sum") else total["n"]
            series.sort(key=lambda s: -(decimals.number(size(s)) or 0))
            if len(series) > MAX_SERIES:
                rest, series = series[MAX_SERIES - 1:], series[:MAX_SERIES - 1]
                other = {"key": OTHER, "other": True, "at": {}}
                for s in rest:
                    for x, v in s["at"].items():
                        other["at"].setdefault(x, []).extend(v)
                series.append(other)
            names = labels.names(sc, [s["key"] for s in series if not s.get("other")])
        else:
            names = {}
        drawn = []
        for s in series or ([{"key": None, "at": {}}] if xs else []):
            vals = [value_of(fn, mc, merge(s["at"][x]) if x in s["at"] else None) for x in xs]
            name = OTHER if s.get("other") else names.get(s["key"]) if sc is not None else (
                f"{_WORDS[fn]} of {schema.mid_sentence(mc.label)}" if fn else "How many")
            drawn.append({"name": name, "values": vals, "texts": [text_of(v, unit) for v in vals]})
        out["line"] = {"x": [bucket_label(k, xc.bucket) for k in xs], "keys": xs, "series": drawn, "unit": unit,
                       "measure": f"{_WORDS[fn]} of {schema.mid_sentence(mc.label)}" if fn else "How many"}
    out["aside"] = "; ".join(asides) or None
    return out


def empty(note: str) -> dict:
    return {"computed": True, "note": note, "total": 0, "rows": [], "counts": {}, "texts": {}, "stat": None,
            "line": None, "aside": None}


def records_numbers(hub, member, w: dict, ctx: dict | None = None, seen=None) -> tuple[dict, list[dict]]:
    """A records widget's numbers for the member, and the records whose titles it shows (to be noted as listed). In
    a view of one record over a period (``ctx``: ``views.context``), of the records about it, its condition reading
    ``of`` and ``period``. ``seen``: what they see of it (``views_access.seen_by``), when the caller has it."""
    from .views import scope
    from . import clock
    from .records import LocalRecordStore
    rt = state_keys.viewed(hub, w["type"]) if w.get("type") else None
    if rt is None:
        return empty(f"there is no record type {w.get('type')!r}"), []
    seen = seen or views_access.seen_by(hub, member, w, ctx)
    if seen.note:
        return empty(seen.note), []
    if not isinstance(hub.records, LocalRecordStore):
        return empty("it is worked out in Nova's own record store, and this organization keeps its records elsewhere"), []
    try:
        cols = columns_of(functools.partial(state_keys.viewed, hub), rt, w)
        node = expr.Parser(w["where"]).parse() if w.get("where") else None
    except (ValueError, expr.ExprError) as exc:
        return empty(f"it cannot be worked out: {exc}"), []
    if node is not None:
        node = reference_words(hub, member, rt, node, scope(ctx))  # a reference compared with a key or a title, or a place
    tz = "UTC"
    if any(c is not None and c.bucket and c.type == "datetime" for c in (cols["g"], cols["s"], cols["x"])):
        try:
            tz = hub.engine.zone().key
        except clock.ZoneError as exc:
            return empty(str(exc)), []
    via = None
    if w.get("via"):  # the records whose field names the one the view is of: none, for no record
        try:
            via = via_field(rt, w["via"])
        except ValueError as exc:
            return empty(f"it cannot be worked out: {exc}"), []
        if not (ctx or {}).get("about"):
            return empty("it is of one record: open it from that record's page"), []
    about = None if w.get("under_of") and not via else (ctx or {}).get("about")
    if via and subtree_via(hub, w):  # by its own tree field: the viewed record and everything below it, so the
        about = list(dict.fromkeys([*about, *subtree_refs(hub, w, ctx)]))  # query still carries the reader's reach
    p = Pipeline(hub, member, rt, today=hub.engine.now().date().isoformat(), tz=tz, rows=cols["rows"],
                 about=about, fixed=scope(ctx), via=via, where=w.get("where"))
    try:
        stages = p.build(cols, node)
    except Untranslatable as exc:
        return empty(str(exc)), []
    groups = list(hub.db.records.aggregate(stages))
    held = sum(g.get("held") or 0 for g in groups)
    if cols["rows"]:  # a group only a withheld record was in is not shown
        groups = [g for g in groups if g["n"]]
    labels = Labels(hub, member)
    out = finish(hub, w, cols, labels.together(cols, groups[:MAX_GROUPS]), labels, truncated=len(groups) > MAX_GROUPS)
    if held:
        one = held == 1
        said = (f"{held} record{'' if one else 's'} withheld from you at {'its' if one else 'their'} subject's "
                f"request {'is' if one else 'are'} not counted")
        out["aside"] = "; ".join(x for x in (out["aside"], said) if x)
    if any(labels.said(about) for about, _ in p._shut.values()):
        out["aside"] = "; ".join(x for x in (out["aside"], views_access.ROWS_SHUT) if x)
    out["note"] = None
    return out, labels.seen


# ============================================================================================ sign-offs
def signature_col(text: str) -> Col:
    """What a sign-offs widget's path reads of each sign-off (``views.ROW_FIELDS["signatures"]``). Raises
    ValueError, in words."""
    from .views import ROW_FIELDS
    path, bucket = parse_path(text)
    fields = [f for f in ROW_FIELDS["signatures"] if f.get("filter") is not False]
    f = next((f for f in fields if f["path"] == path), None)
    if f is None:
        import difflib
        near = difflib.get_close_matches(path, [g["path"] for g in fields], n=1)
        raise ValueError(f"a sign-off has no {path!r}" + (f" (did you mean {near[0]!r}?)" if near else
                                                         f" (it has: {', '.join(g['path'] for g in fields)})"))
    if bucket and f["type"] not in DATES:
        raise ValueError(f"{text!r}: only a date or a time is grouped by {bucket} ({f['label']} is {f['type']})")
    return Col(text=text, path=path, label=f["label"], owner="", type=f["type"], field=f, bucket=bucket)


def signature_columns(w: dict) -> dict:
    """``columns_of`` for a sign-offs widget: a sign-off is counted, so there is no measure."""
    if w.get("measure"):
        raise ValueError("measure reads the fields of records; a sign-off is counted")
    out = {"fn": None, "m": None, "g": None, "s": None, "x": None}
    for key, name in (("group_by", "g"), ("series", "s"), ("x", "x")):
        if w.get(key) and not (key == "group_by" and w["kind"] not in ("chart", "board")):
            out[name] = signature_col(w[key])
    return out


def signature_numbers(hub, member, w: dict, rows: list[dict], note: str | None) -> tuple[dict, list[dict]]:
    """A sign-offs widget's numbers from the sign-offs the member may see (``views.signature_rows``), grouped here
    as the database groups records: by who signed, the record (its title), its type (in words), a date by month.
    Returns them and the records whose titles they show."""
    from . import clock
    try:
        cols = signature_columns(w)
    except ValueError as exc:
        return empty(f"it cannot be worked out: {exc}"), []
    tz = None
    if any(c is not None and c.bucket for c in (cols["g"], cols["s"], cols["x"])):
        try:
            tz = hub.engine.zone()
        except clock.ZoneError as exc:
            return empty(str(exc)), []

    def key(c, r):
        if c is None:
            return None
        v = r.get(c.path)
        if c.bucket:
            return bucket_of(v, c.bucket, tz, aware=True)
        if c.path == "type":
            rt = hub.record_type(v or "")
            return rt.label if rt else v
        return v

    groups = group_rows({"g": key(cols["g"], r), "s": key(cols["s"], r), "x": key(cols["x"], r), "m": None}
                        for r in rows)
    labels = Labels(hub, member)
    out = finish(hub, w, cols, groups[:MAX_GROUPS], labels, truncated=len(groups) > MAX_GROUPS)
    out["note"] = note
    return out, labels.seen
