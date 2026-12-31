"""A widget over the rows of a table field (``"rows": "lines"``), and a column worked out from a date (``days_until``).

A widget of records may count (``views_query``) or list (``views.rows_for``) each row of one of its type's tables, in
place of each record. It names a row's column ``row.<column>`` and the record's own fields as ever. ``resolved`` turns
those names into the ones the views already work with (``lines.*.amount`` for a path, ``it.amount`` in a condition), so
that what a viewer may read of them is asked the same way (``views_access``). A listed line is its record with the row
beside it (``LINE``), as the viewer is shown both."""

from __future__ import annotations

import re
from datetime import date, datetime

from . import acting, schema, state_keys, views_access, visibility

LISTS = ("table", "list")   # the kinds that list the rows, a line each
LINE = "_line"
_ROW = re.compile(r"""'[^']*'|"[^"]*"|(?<![\w.])row\.""")   # ``row.`` outside quoted words


def table(hub, w: dict) -> dict | None:
    """The table field whose rows the widget is over, or None (it is over records, or names no table of the type)."""
    from .views_query import table_of
    rt = hub.record_type(w.get("type") or "") if w.get("rows_of") and w.get("source", "records") == "records" else None
    try:
        return table_of(rt, w["rows_of"]) if rt is not None else None
    except ValueError:
        return None   # said by the view's check


def resolved(hub, w: dict) -> dict:
    """The widget with every ``row.<column>`` it names, and ``state`` (``state_keys.spelled``), written as the views read it.
    Asked again, it changes nothing."""
    w = state_keys.spelled(hub, w)
    t = table(hub, w)
    if t is None:
        return w
    pre = f"{t['path']}.*."

    def named(text, new):
        return _ROW.sub(lambda m: new if m.group(0) == "row." else m.group(0), text) if text else text
    out = {**w, "where": named(w.get("where"), "it.")}
    for k in ("sort", "group_by", "x", "series", "measure"):
        if isinstance(w.get(k), str):
            out[k] = named(w[k], pre)
    if w.get("columns"):
        out["columns"] = [{**c, "path": named(c["path"], pre)} for c in w["columns"]]
    if w.get("quick"):
        out["quick"] = [{**q, "where": named(q.get("where"), "it.")} for q in w["quick"]]
    return out


def lines(hub, member: dict, t: dict, recs: list[dict], shown: list[str], left: set | None = None) -> list[dict]:
    """A line for each row of ``t`` in ``recs``, which are as the member is shown them (``views_access.open_rows``):
    ``shown``, the paths its cells are read from, whose records are read together. ``left``: given the table's name and
    path where a record says rows were already left out of it."""
    held = [(r, [x for x in rows if isinstance(x, dict)]) for r in recs
            if isinstance(rows := schema.first(r, t["path"]), list)]
    if left is not None and any(t["name"] in schema.rows_left_out(r) for r in recs):
        left |= {t["name"], t["path"]}
    pre = f"{t['path']}.*."
    cols = [c for c in t["columns"] if c["type"] == "reference" and pre + c["name"] in shown]
    refs = {ref for _, rows in held for x in rows for c in cols if (ref := schema.ref_of(schema.first(x, c["path"])))}
    hub.db.records.prefetch(refs)
    out = []
    shut = visibility.shut_to(hub, member)
    for rec, rows in held:
        rows = [{k: visibility.told(hub, member, v, shut=shut) if isinstance(v, str) and "[[" in v else v   # (a link in a cell's words
                 for k, v in x.items()} for x in rows]                                              # to a record they can't open)
        rec = schema.put(rec, t["path"], rows)
        out += [{**rec, LINE: x, "_at": i} for i, x in enumerate(rows)]
    return out


def framed(hub, member: dict, t: dict, found: list[dict]) -> list[dict]:
    """``found`` lines as an agent is given them: each record's kept-outside words framed, once, the row's with them."""
    if not acting.reads_as_model(member):
        return found
    from . import keep
    recs = {(r.get("resourceType"), r["id"]): {k: v for k, v in r.items() if k not in (LINE, "_at")} for r in found}
    done = {(r.get("resourceType"), r["id"]): r for r in keep.framed_all(hub, member, list(recs.values()))}
    return [{**(rec := done[(r.get("resourceType"), r["id"])]), LINE: (schema.first(rec, t["path"]) or [])[r["_at"]],
             "_at": r["_at"]} for r in found]


def days_until(hub, value) -> int | None:
    """Whole days from today in the organization's time zone to a date or time, negative when past; None for none."""
    if not isinstance(value, str) or not value:
        return None
    try:
        day = date.fromisoformat(value) if len(value) == 10 else None
        if day is None:
            at = datetime.fromisoformat(value.replace("Z", "+00:00"))
            day = (at.astimezone(hub.engine.zone()) if at.tzinfo else at).date()
    except ValueError:
        return None
    return (day - hub.engine.now().date()).days


def cell(hub, w: dict, r: dict, c: dict):
    """What the column ``c`` of a widget says for the row ``r``."""
    v = w["value"](r, c["path"])
    return days_until(hub, v) if c.get("days_until") else v


def rows_left(w: dict, left: set[str]) -> str | None:
    """That rows were left out, where the widget lists the rows of the table they were in."""
    return views_access.ROWS_SHUT if w.get("kind") in LISTS and w.get("rows_of") in left else None


def problems(type_of, rt, w: dict, where: str) -> list[str]:
    """What is wrong with the columns a resolved widget works out or takes from a table's rows (``catalog.check_view``)."""
    from . import expr
    from .views_query import DATES, resolve, table_of
    try:
        rows = table_of(rt, w["rows_of"]) if w.get("rows_of") else None
    except ValueError as exc:
        return [f"{where}: {exc}"]
    out = []
    pre = f"{rows['path']}.*." if rows else None
    listed = rows is not None and w["kind"] in LISTS
    paths = [(c["path"], bool(c.get("days_until"))) for c in w.get("columns") or []]
    paths += [(w["sort"], False)] if w.get("sort") else []
    for path, days in paths:
        row = bool(pre) and path.startswith(pre)
        if not days and not (listed and row):
            continue
        try:
            c = resolve(type_of, rt, path, rows)
        except ValueError as exc:
            out.append(f"{where}: {exc}")
            continue
        if c.hop is not None and (row or days):
            out.append(f"{where}: {path!r}: a column reads a field of the record or of the row, not of what it names")
        elif days and (c.type not in DATES or c.many and not c.row):
            out.append(f"{where}: days_until counts to a date or a time, one in each line; {c.label} is not that")
    if rows is not None:
        names = [c["name"] for c in rows["columns"]]
        for cond in (w.get("where"), *(q["where"] for q in w.get("quick") or [])):
            try:
                read = expr.paths(cond) if cond else []
            except expr.ExprError:
                continue
            out += [f"{where}: where: {rows['label']} has no column {p[3:]!r} (its columns: {', '.join(names)})"
                    for p in read if p.startswith("it.") and p.split(".")[1] not in names]
    return out
