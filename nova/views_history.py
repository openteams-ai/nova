"""A history chart: how many records, or the sum of a measure, stood under a condition on each day of a window, read
from each record's versions (``record_versions``): on a day, a record is as its latest version at or before the end of
that day (in the organization's time zone) left it.

    [[widget]]
    kind = "history"
    type = "Parcel"
    where = "record.status != 'delivered'"                 # read of each record as it stood that day (``today``: now)
    measure = "sum(weight)"                           # sum of a number or decimal field; none: how many records
    group_by = "status"                               # a line per value (the 8 largest, the rest as "Other")
    stack = true                                      # with group_by: the values stacked, a cumulative flow
    days = 30                                         # the last 30 days, up to today
    window = { from = "of.starts", to = "of.ends" }   # or: the days a view's record gives (a day, or ``today``)
    window = { from = ["of.started", "of.starts"], to = "of.ends" }   # the first of several that the record has set
    kept = "carried"                                  # with ``via``: what left the record still counts, as it stood
    guide = true                                      # a straight line from what stood as the window opened to zero
                                                      # (the first day's, when nothing stood as it opened)

The window is the last ``days`` days, or from ``window.from`` to ``window.to`` (a day written 2026-03-01,
``today``, or ``of.<field>``: a date field of the record a view is of; ``record.<field>`` says the same). It covers at
most 366 days, and the chart reads at most 5000 records and 50000 changes of them; past either it says so in words and
draws nothing (what it counts is what the reader reaches under scopes). A day after today is left empty (a line stops there, a guide goes on). The records are those the reader
may read; a record withheld from them as a whole is not counted (the widget says how many), and a value withheld is
not added up. In a view of one record, a record counts on the days it is about that one, or, with ``via``, on the
days its field of that name named it (a record that moves from one to another counts for each in its own days).

A window's end may be written as a list of them (``from = ["of.started", "of.starts"]``): the first that the record has
set is the day, so a record that says when it really began is read from then, and from its plan when it does not.

``kept`` names a list field of the viewed record that says which records left it (a shipment's ``returned``): they go on
counting, as each stood when it left, for the rest of the window, so the chart shows what was still there when the window
ended rather than what the move after it took away. A record that is not in that list counts only on its own days.

What it reads of the database is bounded: each record's latest version before the window (one per record, found by the
``record_versions`` index on ``type`` and ``at``), then the versions written in the window; the days are worked out in
Python from those.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from . import clock, decimals, expr, person_paths, schema, state_keys, views_access
from .views_query import (MAX_SERIES, MONTHS, NUMERIC, OTHER, DATES, Col, Labels, _WORDS, _exact, _names, empty, measure_paths,
                          order, parse_measure, resolve, text_of, via_field)

MAX_DAYS = 366
MAX_RECORDS = 5000
MAX_CHANGES = 50000

DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
OF = re.compile(r"(?:of|record)\.([A-Za-z_][A-Za-z0-9_\-]*(?:\.[A-Za-z0-9_\-]+)*)")
WINDOW_KEYS = ("from", "to")


# ============================================================================================ as written
def parse_end(text) -> tuple[str, str] | None:
    """One end of a window: ``("day", "2026-03-01")``, ``("today", "")`` or ``("of", "starts")``; None when it is
    none of them."""
    if not isinstance(text, str):
        return None
    t = text.strip()
    if DAY.fullmatch(t):
        try:
            date.fromisoformat(t)
        except ValueError:
            return None
        return "day", t
    if t == "today":
        return "today", ""
    m = OF.fullmatch(t)
    return ("of", m.group(1)) if m else None


def parse_ends(value) -> list[tuple[str, str]] | None:
    """One end of a window as written: a day, ``today`` or ``of.<field>``, or a list of them (the first that is set is
    the day); the parsed ends, or None when any is none of them."""
    parts = value if isinstance(value, list) and value else [value]
    got = [parse_end(p) for p in parts]
    return None if any(g is None for g in got) else got


def window_problems(w: dict, where: str) -> list[str]:
    """What is wrong with a history chart's days, window, stack and guide, as written."""
    out = []
    days, window = w.get("days"), w.get("window")
    if days is None and window is None:
        out.append(f"{where}: a history chart needs a window: days = 30 (the last 30 days), or window = "
                   f"{{ from = \"of.starts\", to = \"of.ends\" }} (a day, today, or a date of the record the view is of)")
    elif days is not None and window is not None:
        out.append(f"{where}: give days or a window, not both")
    elif days is not None:
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
            out.append(f"{where}: days is a whole number of days, 1 to {MAX_DAYS}")
    else:
        if not isinstance(window, dict) or set(window) != set(WINDOW_KEYS):
            out.append(f"{where}: window is {{ from = ..., to = ... }}: each a day (2026-03-01), today, or a date "
                       f"of the record the view is of (of.starts)")
        else:
            ends = {k: parse_ends(window[k]) for k in WINDOW_KEYS}
            for k, v in ends.items():
                if v is None:
                    out.append(f"{where}: window.{k} is a day (2026-03-01), today, or a date of the record the view "
                               f"is of (of.starts), or a list of them: not {window[k]!r}")
            if all(v and len(v) == 1 and v[0][0] == "day" for v in ends.values()):
                a, b = (date.fromisoformat(ends[k][0][1]) for k in WINDOW_KEYS)
                if b < a:
                    out.append(f"{where}: the window ends before it starts ({window['from']} is after {window['to']})")
                elif (b - a).days + 1 > MAX_DAYS:
                    out.append(f"{where}: a history chart covers at most {MAX_DAYS} days; this window is "
                               f"{(b - a).days + 1}")
    for k in ("stack", "guide"):
        if w.get(k) is not None and not isinstance(w[k], bool):
            out.append(f"{where}: {k} is true or false")
    if w.get("stack") is True and not w.get("group_by"):
        out.append(f"{where}: stack = true stacks the values group_by names: say group_by")
    kept = w.get("kept")
    if kept is not None and (not isinstance(kept, str) or not kept.strip()):
        out.append(f"{where}: kept is the name of a list field of the record the view is of that names the records "
                   f"that left it (\"kept\": \"carried\")")
    elif kept is not None and not w.get("via"):
        out.append(f"{where}: kept goes with via: it keeps counting the records that left the one the view is of")
    return out


def reads_of(w: dict) -> list[str]:
    """The fields of the record a view is of that the window reads."""
    window = w.get("window")
    if not isinstance(window, dict):
        return []
    return [e[1] for k in WINDOW_KEYS for e in (parse_ends(window.get(k)) or []) if e[0] == "of"]


# ============================================================================================ what it reads
def history_columns(type_of, rt, w: dict) -> dict:
    """The widget's paths, resolved: ``{"fn", "m", "g"}``. Raises ValueError, in words."""
    out: dict = {"fn": None, "m": None, "g": None}
    if w.get("measure"):
        fn, body = parse_measure(w["measure"])
        if fn != "sum" or len(measure_paths(body)) != 1:
            raise ValueError("measure: a history chart adds up one field: sum(weight)")
        c = resolve(type_of, rt, body)
        if c.type not in NUMERIC or c.many or c.hop:
            raise ValueError(f"measure: sum() reads a number or decimal field of the record itself; {c.label} is "
                             f"{c.type or 'no field of ' + rt.label}")
        out["fn"], out["m"] = fn, c
    if w.get("group_by"):
        c = resolve(type_of, rt, w["group_by"])
        if c.bucket:
            raise ValueError(f"group_by: a history chart groups by a field's value; a date by {c.bucket} is not one")
        if c.many or c.hop or c.table:
            raise ValueError(f"group_by: {c.label} must be one value of the record itself")
        if c.field in person_paths.EVERY:
            raise ValueError("group_by: a record's versions don't say who had it, nor who asked for it")
        out["g"] = c
    return out


def of_problems(type_of, ot, w: dict, where: str) -> list[str]:
    """What is wrong with the fields the window reads of the record the view is of (``ot``, its type)."""
    out = []
    for path in reads_of(w):
        try:
            c = resolve(type_of, ot, path)
        except ValueError as exc:
            out.append(f"{where}: window: {exc}")
            continue
        if c.type not in DATES or c.many or c.hop:
            out.append(f"{where}: window: {c.label} is {c.type or 'no field'}; the window reads a date or time "
                       f"of the record the view is of")
    kept = w.get("kept")
    if isinstance(kept, str) and kept.strip():
        try:
            c = resolve(type_of, ot, kept.strip())
            if c.type != "reference" or not c.many or c.hop:
                out.append(f"{where}: kept: {c.label} is {c.type or 'no field'}; it is a list of references on the "
                           f"record the view is of")
        except ValueError as exc:
            out.append(f"{where}: kept: {exc}")
    return out


# ============================================================================================ the window
def _day_of(v, zone) -> date | None:
    """A date or time a record holds, as a day (a time with a zone, on its day in the organization's)."""
    if not isinstance(v, str):
        return None
    try:
        if len(v) > 10 and re.search(r"(Z|[+-]\d{2}:\d{2})$", v):
            return datetime.fromisoformat(v.replace("Z", "+00:00")).astimezone(zone).date()
        return date.fromisoformat(v[:10])
    except ValueError:
        return None


def window_days(hub, w: dict, ctx: dict | None) -> tuple[date, date]:
    """The first and last day of the window. Raises ValueError, in words."""
    today = hub.engine.now().date()
    if w.get("days"):
        return today - timedelta(days=int(w["days"]) - 1), today
    window, of = w["window"], (ctx or {}).get("of")
    zone = hub.engine.zone()
    days = []
    for k in WINDOW_KEYS:
        day, missing = None, None
        for kind, what in parse_ends(window[k]):  # the first that is set
            if kind == "day":
                day = date.fromisoformat(what)
            elif kind == "today":
                day = today
            else:
                day = _day_of(schema.first(of, what) if of else None, zone)
                if day is None and missing is None:
                    missing = what
            if day is not None:
                break
        if day is None:
            rt = hub.record_type(of.get("resourceType", "")) if of else None
            label = next((f["label"] for f in (rt.fields if rt else []) if missing in (f["name"], f["path"])), missing)
            raise ValueError(f"the window needs this {schema.mid_sentence(rt.label if rt else 'record')}'s "
                             f"{label.lower()}, and it has none")
        days.append(day)
    a, b = days
    if b < a:
        raise ValueError(f"the window ends before it starts ({a.isoformat()} is after {b.isoformat()})")
    if (b - a).days + 1 > MAX_DAYS:
        raise ValueError(f"a history chart covers at most {MAX_DAYS} days; this window is {(b - a).days + 1}")
    return a, b


def _label(d: date, with_year: bool) -> str:
    return f"{MONTHS[d.month - 1]} {d.day}" + (f" {d.year}" if with_year else "")


# ============================================================================================ the numbers
def _read(rec: dict, col: Col):
    """A record's value at a column, as one hashable key."""
    v = schema.first(rec, col.path)
    if col.type == "reference":
        return schema.ref_of(v)
    if isinstance(v, dict):
        v = v.get("text") or v.get("display") or v.get("reference") or v.get("value")
    if isinstance(v, (list, dict)):
        return str(v)
    return v if v != "" else None


def _amount(rec: dict, col: Col):
    n = decimals.number(schema.first(rec, col.path))
    return None if n is None else Decimal(n)


def _read_rows(coll, flt: dict, limit: int) -> list[dict]:
    """The rows that match, in no order (the caller sorts, so the database never sorts what an index holds by
    something else)."""
    with coll.store.lock:
        coll.store._flush(coll.name)
        return list(coll.c.find(flt, limit=limit, session=coll.store.session()))


def _reached(hub, kin: list[str], frag: dict, ids: list[str] | None = None) -> list[str]:
    """The ids of the records of these types the member reaches (``frag``: ``Hub.reach_filter``), of ``ids`` when
    given."""
    flt = {"type": {"$in": kin}, **({"id": {"$in": ids}} if ids is not None else {})}
    return [r["id"] for r in hub.db.records.find({"$and": [flt, frag]}, fields=["id"])]


def _as_told(hub, member, kin: list[str], found: dict[str, list[dict]], end: str) -> dict[str, list[dict]]:
    """``found`` (each record's versions, oldest first) without what the member is told nothing of: of a record being revised
    whose draft they are not shown (``Hub.faces``), the versions after the one in force, as its history says it to them. One
    whose versions here are all the draft's stands as the one in force left it."""
    for ref, row in hub.faces(member, kin).items():
        rows = found.get(rid := ref.partition("/")[2])
        if rows:
            found[rid] = [r for r in rows if r["version"] <= row["version"]] or ([row] if row["at"] < end else [])
    return found


def _versions(hub, kin: list[str], bounds: list[str], about: list[str] | None, member=None, gone=frozenset()):
    """Each record's versions that matter, ``{id: [row, ...]}`` oldest first: the latest before the window (one) and
    those written in it; with ``about``, every version of each record that ever named it, up to the window's end.
    Raises ValueError, in words, past the limits. The limits count what the member reaches: the records, and the changes
    of them, that fall under a scope they are not in are never read, so are not counted (``record_versions`` has no
    scope of its own: the records the member reaches are asked of ``records``, and their ids go into each query).
    ``gone``: the ids of the records put aside (``Hub.gone_ids``), which are on no day of a chart."""
    vs, t = hub.db.record_versions, {"$in": kin}
    frag = hub.reach_filter(member, kin)
    if about:
        ids = [i for i in vs.distinct("id", {"type": t, "refs": {"$in": about}}) if i not in gone]
        if frag and ids:
            ids = _reached(hub, kin, frag, ids)
        if len(ids) > MAX_RECORDS:
            raise ValueError(f"a history chart reads at most {MAX_RECORDS:,} records, and {len(ids):,} are about this "
                             f"one")
        rows = _read_rows(vs, {"type": t, "id": {"$in": ids}, "at": {"$lt": bounds[-1]}}, MAX_CHANGES + 1) \
            if ids else []
    else:
        count = hub.count_records(member, kin)  # of those they reach: what a message says is never more
        if count > MAX_RECORDS:
            raise ValueError(f"a history chart reads at most {MAX_RECORDS:,} records, and there are {count:,} of "
                             f"these")
        only = {"id": {"$in": [i for i in _reached(hub, kin, frag) if i not in gone]}} if frag else \
            {"id": {"$nin": sorted(gone)}} if gone else {}  # (at most MAX_RECORDS: counted above)
        rows = _read_rows(vs, {"type": t, **only, "at": {"$gte": bounds[0], "$lt": bounds[-1]}}, MAX_CHANGES + 1)
        if len(rows) <= MAX_CHANGES:  # and the latest of each before it, by its index on type and at
            before = vs.aggregate([{"$match": {"type": t, **only, "at": {"$lt": bounds[0]}}},
                                   {"$group": {"_id": "$id", "last": {"$max": {"$concat": ["$at", "|", "$_id"]}}}}])
            if len(before) > MAX_RECORDS:
                raise ValueError(f"a history chart reads at most {MAX_RECORDS:,} records, and {len(before):,} stood "
                                 f"before this window")
            rows += _read_rows(vs, {"_id": {"$in": [b["last"].partition("|")[2] for b in before]}}, MAX_RECORDS) if before else []
    if len(rows) > MAX_CHANGES:
        raise ValueError(f"a history chart reads at most {MAX_CHANGES:,} changes, and this window holds more")
    out: dict[str, list[dict]] = {}
    for r in sorted(rows, key=lambda r: (r["at"], r["version"])):
        out.setdefault(r["id"], []).append(r)
    return out


def history_numbers(hub, member, w: dict, ctx: dict | None = None, seen=None) -> tuple[dict, list[dict]]:
    """A history chart's numbers for the member, and the records whose titles it shows (to be noted as listed). ``seen``:
    what they see of it (``views_access.seen_by``), when the caller has it."""
    from . import visibility
    from .records import LocalRecordStore
    from .views import scope
    rt = hub.record_type(w["type"]) if w.get("type") else None
    if rt is None:
        return empty(f"there is no record type {w.get('type')!r}"), []
    may = seen or views_access.seen_by(hub, member, w, ctx)
    if may.note:
        return empty(may.note), []
    if not isinstance(hub.records, LocalRecordStore):
        return empty("it is worked out in Nova's own record store, and this organization keeps its records elsewhere"), []
    try:
        cols = history_columns(hub.record_type, rt, w)
        node = expr.Parser(w["where"]).parse() if w.get("where") else None
    except (ValueError, expr.ExprError) as exc:
        return empty(f"it cannot be worked out: {exc}"), []
    try:
        zone = hub.engine.zone()
        first, last = window_days(hub, w, ctx)
    except (ValueError, clock.ZoneError) as exc:
        return empty(str(exc)), []
    today = hub.engine.now().date()
    if first > today:
        return empty(f"the window has not begun: it starts on {first.isoformat()}"), []
    span = (last - first).days + 1                      # the days drawn
    drawn = (min(last, today) - first).days + 1         # those with a count: up to today
    # the instant each day begins, in the organization's zone, as the track writes it: a version is on the day it falls in
    bounds = [clock.stamp(datetime.combine(first + timedelta(days=i), time.min), zone) for i in range(drawn + 1)]
    kin = list(may.kinds)
    about = (ctx or {}).get("about")
    try:
        found = _as_told(hub, member, kin, _versions(hub, kin, bounds, about, member, hub.gone_ids(
            kin, aside=hub.asks_for_gone(rt, w.get("where")))), bounds[-1])
    except ValueError as exc:
        return empty(str(exc)), []
    read = [r for rows in found.values() for r in rows]
    left: set[str] = set()
    for r, data in zip(read, views_access.open_rows(hub, member, [r["data"] for r in read], left)):
        r["data"] = data
    about_set = set(about or [])
    named_by = None
    if w.get("via") and about_set:  # the records whose field named the viewed record, as each version had it
        try:
            named_by = via_field(rt, w["via"], hand=False)  # its versions hold fields, not links
        except ValueError as exc:
            return empty(f"it cannot be worked out: {exc}"), []
    kept: set[str] = set()  # the records that left the viewed one, which go on counting as they stood when they left
    if w.get("kept") and named_by and (ctx or {}).get("of"):
        try:
            kept = {schema.ref_of(x) for v in schema.get(ctx["of"], resolve(hub.record_type, hub.record_type(
                ctx["of"].get("resourceType", "")), w["kept"].strip()).path) for x in (v if isinstance(v, list) else [v])}
        except (ValueError, AttributeError):
            return empty("it cannot be worked out: kept is not a list of references on this record"), []
    fixed = {"today": today.isoformat(), **scope(ctx)}
    fn, mc, gc = cols["fn"], cols["m"], cols["g"]
    dn: dict = {}      # per group: the change in how many stood, at each day (a record stands from its version's day)
    dm: dict = {}      # and in the total of the measure
    start_n, start_m, withheld = 0, Decimal(0), set()
    for rid, rows in found.items():
        steps = []     # (day index, standing as that version left the record: (group, amount) or None)
        stood = None   # how it stood as a version that named the viewed record left it
        for r in rows:
            data = r["data"]
            if about_set and (not _names(data, named_by, about_set) if named_by else
                              hub.subject_of(data) not in about_set):
                # one that left stands as it did when it left, when the viewed record says it was kept
                steps.append((r["at"], stood if f"{r['type']}/{rid}" in kept else None))
                continue
            seen = hub.redact(member, data)
            if (visibility.withheld(seen) or {}).get("scope"):  # out of their reach: counted nowhere, said nowhere
                stood = None
                steps.append((r["at"], None))
                continue
            if visibility.withheld(seen) and visibility.withheld(seen).get("whole"):
                withheld.add(rid)
                stood = None
                steps.append((r["at"], None))
                continue
            stood = None
            if expr.holds(state_keys.of_record(hub, seen, w.get("where")), {"record": seen, "row": seen, **fixed}):
                stood = (_read(seen, gc) if gc else None, _amount(seen, mc) if mc else None)
            steps.append((r["at"], stood))
        days = [0 if at < bounds[0] else bisect_right(bounds, at) - 1 for at, _ in steps]
        for i, (at, held) in enumerate(steps):
            nxt = days[i + 1] if i + 1 < len(steps) else drawn
            if at < bounds[0] and (i + 1 == len(steps) or steps[i + 1][0] >= bounds[0]) and held:
                start_n += 1
                start_m += held[1] or 0
            if held and days[i] < nxt:
                key, amount = held
                a = dn.setdefault(key, [0] * (drawn + 1))
                a[days[i]] += 1
                a[nxt] -= 1
                if amount:
                    b = dm.setdefault(key, [Decimal(0)] * (drawn + 1))
                    b[days[i]] += amount
                    b[nxt] -= amount
    labels = Labels(hub, member)
    shut = labels.closed(gc, dn)
    for diff in (dn, dm):  # the records the member can't open are one line
        for k in [k for k in diff if k in shut]:
            into, days_ = labels.shut_group(k), diff.pop(k)
            diff[into] = [sum(day) for day in zip(diff[into], days_)] if into in diff else days_
    series = _series(hub, w, cols, dn, dm, drawn, labels)
    unit = mc.unit if mc else ""
    texts = lambda vs: [text_of(v, unit) if v is not None else "–" for v in vs]  # noqa: E731
    pad = [None] * (span - drawn)
    out_series = [{"name": s["name"], "values": s["values"] + pad, "texts": texts(s["values"] + pad)} for s in series]
    measure = f"{_WORDS[fn]} of {schema.mid_sentence(mc.label)}" if fn else "How many"
    guide = None
    if w.get("guide"):
        top = start_m if fn else start_n
        if not top:  # nothing stood as the window opened (the records came after it began): what stood first
            src = dm if fn else dn
            top = next((t for t in (sum((_at(src, k, i) for k in src), Decimal(0)) for i in range(drawn)) if t), 0)
        step = span - 1 or 1
        vals = [round(float(top) * (1 - i / step), 2) if span > 1 else float(top) for i in range(span)]
        if mc is not None and mc.type == "decimal":
            vals = [_exact(v, (mc.field or {}).get("scale")) for v in vals]
        elif not fn and all(float(v).is_integer() for v in vals):
            vals = [int(v) for v in vals]
        guide = {"name": "Guide", "values": vals, "texts": texts(vals)}
    wide = first.year != last.year
    total = sum(_at(dn, key, drawn - 1) for key in dn)  # the records that stood on the last day
    measured = None  # what the badge shows beside a measure: its total on the last day, not how many records
    if fn:
        got = sum((_at(dm, key, drawn - 1) for key in dm), Decimal(0))
        measured = text_of(_exact(got, (mc.field or {}).get("scale")) if mc.type == "decimal"
                           else int(got) if got == got.to_integral_value() else float(got), unit)
    out = {"computed": True, "note": None, "total": total, "measured": measured, "rows": [], "counts": {},
           "texts": {}, "stat": None, "line": None, "aside": None,
           "history": {"days": [(first + timedelta(days=i)).isoformat() for i in range(span)],
                       "x": [_label(first + timedelta(days=i), wide) for i in range(span)],
                       "series": out_series, "unit": unit, "measure": measure, "stack": bool(w.get("stack")),
                       "guide": guide, "drawn": drawn}}
    if withheld:
        one = len(withheld) == 1
        out["aside"] = (f"{len(withheld)} record{'' if one else 's'} withheld from you at "
                        f"{'its' if one else 'their'} subject's request {'is' if one else 'are'} not counted")
    if said := views_access.rows_said(w, left):
        out["aside"] = f"{out['aside']}; {said}" if out["aside"] else said
    return out, labels.seen


def _at(diff: dict, key, i: int) -> int:
    return sum(diff[key][: i + 1])


def _series(hub, w: dict, cols: dict, dn: dict, dm: dict, drawn: int, labels: Labels) -> list[dict]:
    """The lines or bands: one per group (the 8 largest, the rest as Other), each day's number."""
    fn, mc, gc = cols["fn"], cols["m"], cols["g"]
    diff = dm if fn else dn
    zero = Decimal(0) if fn else 0
    keys = list(dn)

    def run(source: list) -> list:
        out, tot = [], zero
        for i in range(drawn):
            tot += source[i]
            out.append(tot)
        return out
    daily = {k: run(diff[k] if k in diff else [zero] * (drawn + 1)) for k in keys}
    if gc is not None and len(keys) > MAX_SERIES:
        size = {k: sum(abs(decimals.number(v) or 0) for v in daily[k]) for k in keys}
        keep = sorted(keys, key=lambda k: -size[k])[: MAX_SERIES - 1]
        rest = [k for k in keys if k not in keep]
        daily[OTHER] = [sum((daily[k][i] for k in rest), zero) for i in range(drawn)]
        for k in rest:
            del daily[k]
        keys = keep + [OTHER]
    else:
        keys = sorted(keys, key=lambda k: (k is None, str(k)))
    if gc is not None:
        named = labels.names(gc, [k for k in keys if k != OTHER])
        shown = order(hub, gc, [k for k in keys if k != OTHER], named)
        keys = shown + ([OTHER] if OTHER in keys else [])
        name_of = {**named, OTHER: OTHER}
    else:
        name_of = {None: f"{_WORDS[fn]} of {schema.mid_sentence(mc.label)}" if fn else "How many"}
        keys = keys or [None]
        daily.setdefault(None, [zero] * drawn)

    def shaped(v):
        if mc is None:
            return v
        if mc.type == "decimal":
            return _exact(v, (mc.field or {}).get("scale"))
        return int(v) if v == v.to_integral_value() else float(v)
    return [{"key": k, "name": name_of[k], "values": [shaped(v) for v in daily[k]]} for k in keys]
