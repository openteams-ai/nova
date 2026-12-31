"""A field that has another name now, in what an organization wrote for itself (#768): a pack's upgrade step that renames a field of a
record type calls :func:`rename`. Its own views and saved filters say the new name from then on, a view with a line on its history. A
workflow or gate of its own changes only with its approval, so its policy owners are told in words what to change there."""
import re
from urllib.parse import parse_qsl, urlencode

from . import listing, remarks
from .groups import HUB

# keys of a widget whose text is a condition, and those whose text is a field's name
_CONDITIONS = ("where", "when", "until", "of_where")
_NAMES = ("path", "sort", "group_by", "lanes", "x", "series", "columns", "order")


def _in_condition(text: str, old: str, new: str, roots: str = "record|row") -> str:
    """``text`` with ``record.<old>`` written as ``record.<new>``, outside quoted words."""
    seen = re.compile(rf"""'[^']*'|"[^"]*"|(?<![\w.])({roots})\.{re.escape(old)}(?![\w.])""")
    return seen.sub(lambda m: f"{m.group(1)}.{new}" if m.group(1) else m.group(0), text)


def _widget(value, old: str, new: str, roots: str, key: str = ""):
    if isinstance(value, dict):
        return {k: _widget(v, old, new, roots, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_widget(v, old, new, roots, key) for v in value]
    if not isinstance(value, str):
        return value
    if key in _CONDITIONS:
        return _in_condition(value, old, new, roots)
    if key in _NAMES and value.lstrip("-") == old:
        return value[:-len(old)] + new
    if key == "measure":
        return re.sub(rf"\({re.escape(old)}\)", f"({new})", value)
    return value


def _views(hub, actor, types: set, old: str, new: str, why: str) -> tuple[int, list[tuple]]:
    done, kept = 0, []
    vt = hub.view_type()
    for row in hub.db.records.find({"type": vt}, sort="_id", fields=["_id"]) if vt else []:
        rec = hub.records.read(*row["_id"].split("/", 1))
        if rec is None or hub.is_gone(rec) or not isinstance(rec.get("widgets"), list):
            continue
        roots = "record|row|of" if rec.get("of") in types else "record|row"
        widgets = [_widget(w, old, new, roots) if isinstance(w, dict) and w.get("source", "records") == "records" and w.get("type") in types
                   else w for w in rec["widgets"]]
        if widgets == rec["widgets"]:
            continue
        changed = {**rec, "widgets": widgets}
        if hub.view_problems(changed):   # (what is written is never one that does not read)
            kept.append((row["_id"], rec.get("name") or rec["id"]))
            continue
        hub.rewrite_record(actor, changed, why=why, changed=["widgets"])
        done += 1
    return done, kept


def _filters(hub, actor, types: set, old: str, new: str, why: str) -> int:
    n = 0
    for row in hub.db.members.find({}, sort="_id"):
        rows = (row.get("prefs") or {}).get("filters") or []
        out = []
        for saved in rows:
            if saved.get("type") in types:
                pairs = parse_qsl(saved.get("query") or "", keep_blank_values=True)
                now = [(listing.PREFIX + new if k == listing.PREFIX + old else k,
                        v[:-len(old)] + new if k == "sort" and v.lstrip("-") == old else v) for k, v in pairs]
                if now != pairs:
                    saved = {**saved, "query": urlencode(now, safe=",:!.~")}
                    n += 1
            out.append(saved)
        if out != rows:
            hub.db.members.update({"_id": row["_id"]}, {"$set": {"prefs.filters": out}})
            hub.track.append(actor, "member.filters_rewritten", f"member:{row['_id']}", data={"comment": why})
    return n


def _definitions(hub, types: set, old: str) -> list[tuple]:
    """``(words, address)`` for each workflow and gate of the organization's own, in force, that still names the field."""
    names = re.compile(rf"""(?<![\w.])(?:record|row)\.{re.escape(old)}(?![\w.])|"{re.escape(old)}\"""")
    out = []
    for table, column, word, page in (("workflow_versions", "workflow_id", "workflow", "/workflows/"),
                                      ("gate_versions", "gate_id", "gate", "/define/gate/")):
        for row in getattr(hub.db, table).find({"status": "active"}, sort=[(column, 1)]):
            if row.get("module") or not names.search(row["source"]):
                continue
            try:
                doc = remarks.loads(row["source"])
            except remarks.TextError:
                continue
            about = {doc.get("record"), (doc.get("trigger") or {}).get("type"), *(doc.get("types") or [])}
            if about & types:
                out.append((f"the {word} {doc.get('title') or row[column]}", page + row[column]))
    return out


def _tell(hub, words: str, href: str, old: str, new: str, plural: str, to: list | None = None) -> None:
    said = words[0].upper() + words[1:]
    hub._tell_approvers(HUB, None, set(), f"{said} names a field that was renamed",
                        [f"{said} still names {old!r} of {plural}. It is {new!r} now: write record.{new} where it says record.{old}."],
                        href, to=to)


def rename(hub, actor, rtype: str, old: str, new: str, *, why: str) -> dict:
    """The field ``old`` of ``rtype``'s records (and of every kind under it) is ``new`` now: said so in the organization's views and
    saved filters; its policy owners are told of what else of its own still names it. A view is named only to an owner who may open it.
    Returns how many of each: ``{"views": n, "filters": n, "told": n}``."""
    types = {t for t in hub.record_types() if hub.is_a(t, rtype)}
    views, left = _views(hub, actor, types, old, new, why)
    filters = _filters(hub, actor, types, old, new, why)
    theirs = _definitions(hub, types, old)
    plural = hub.record_type(rtype).plural.lower()
    for words, href in theirs:
        _tell(hub, words, href, old, new, plural)
    for ref, name in left:
        may = [m for m in hub.policy_owners() if not hub.view_kept_from(m, ref)]
        if may:
            _tell(hub, f"the view {name}", f"/records/{ref}", old, new, plural, to=may)
        else:   # nobody told may open it: nothing of it is said, its address included
            _tell(hub, "a view", "/", old, new, plural)
    return {"views": views, "filters": filters, "told": len(theirs) + len(left)}
