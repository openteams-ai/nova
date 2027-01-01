"""The two columns of a view that are worked out for each line, as words: ``{"label", "holder": true}``, who has the work of
the record now, and ``{"label", "cases": [{"when", "say", "tone"}, ...]}``, the words of the first condition that holds.

Neither is a field: nothing sorts, filters, groups or counts by one. Who has the work is said only to somebody who may see that
work (``visibility.may_see_item``, ``may_see_run``); else the cell is empty. A column of cases is left out for somebody who may
not read a field its conditions or its words read (``readable``), and a cell is empty where its record was told to them without
some of what it reads: the words of a later case are never said in place of a condition that could not be asked."""

from __future__ import annotations

import re
from datetime import datetime

from . import acting, clock, expr, schema, state_keys, visibility

NOVA = "Nova is working on it"
STUCK = "Stuck: a step did not go through, and an owner of the organization can try it again"
NOBODY = "Nobody has it: no work is open on it"
_PART = re.compile(r"\{([A-Za-z_][\w.]*)\}")   # ``{row.title}`` in the words of a case


class Said(str):
    """Words with the tone they are shown in."""
    tone = ""


def computed(c: dict) -> bool:
    return bool(c.get("holder") or c.get("cases"))


def column(c: dict, i: int, where: str, problems: list[str]) -> dict | None:
    """The column as the views read it, or None with what is wrong. Its ``path`` is no field's, so it names no other."""
    label = c.get("label")
    if not isinstance(label, str) or not label:
        problems.append(f"{where}: a column that is worked out needs a label")
    elif c.get("path") or c.get("days_until") or (c.get("holder") and c.get("cases")):
        problems.append(f"{where}: a column is one of a path, days_until, holder or cases")
    elif "holder" in c:
        if c["holder"] is True:
            return {"label": label, "path": "$holder", "holder": True}
        problems.append(f"{where}: holder is true: who has the work")
    else:
        cases = c["cases"] if isinstance(c["cases"], list) else []
        for n, x in enumerate(cases):
            if not isinstance(x, dict) or not isinstance(x.get("say"), str) or set(x) - {"when", "say", "tone", "remark"}:
                problems.append(f"{where}: {label}: each case is a say (words), with a when (a condition) and a tone")
            elif x.get("tone") not in (None, *schema.TONES):
                problems.append(f"{where}: {label}: a tone is one of {', '.join(schema.TONES)}")
            elif "when" not in x and n != len(cases) - 1:
                problems.append(f"{where}: {label}: only the last case may be without a when")
            else:
                try:
                    if "when" in x:
                        expr.paths(x["when"])
                    continue
                except (expr.ExprError, TypeError) as exc:
                    problems.append(f"{where}: {label}: when: {exc}")
            return None
        if cases:
            return {"label": label, "path": f"$cases{i}", "cases": cases}
        problems.append(f"{where}: {label}: cases is a list of them")
    return None


def _reads(case: dict) -> list[str]:
    return [*(expr.paths(case["when"]) if case.get("when") else []), *_PART.findall(case["say"])]


def _field(path: str, rows: dict | None) -> str | None:
    """The field a case reads at ``path``, by its path in the record; None for what is no field (``today``, ``me``)."""
    root, _, rest = path.partition(".")
    if root in ("record", "row", "it"):
        if not rest:
            return None
        return f"{rows['path']}.*.{rest}" if rows and root in ("row", "it") else rest
    return None if path in ("today", "me") or root == "me" else path


def problems(rt, w: dict, rows: dict | None, where: str) -> list[str]:
    """What the cases of a widget of records of ``rt`` read that is no field of its own record or row."""
    out = []
    names = {f["name"]: f for f in rt.fields}
    for c in w.get("columns") or []:
        for case in c.get("cases") or []:
            for p in _reads(case):
                path = _field(p, rows)
                if path is None or path in (expr.WORK, expr.FORCE) or path == "title" or path in rt.top_keys():
                    continue
                head, _, rest = path.partition(".")
                f = names.get(head) or next((g for g in rt.fields if g["path"] == head), None)
                table = {x["name"] for x in (f or {}).get("columns") or []}
                if f is None or (rest and f["type"] == "reference") or (rest.startswith("*.") and table and rest[2:].split(".")[0] not in table):
                    out.append(f"{where}: {c['label']}: {p!r} is no field of {rt.label} or of its row (a case reads no record it refers to)")
    return out


def readable(asks, kinds, c: dict, rows: dict | None) -> bool:
    """Whether the viewer may read, in every record of these kinds, all that the column's cases read."""
    paths = [_field(p, rows) for case in c.get("cases") or [] for p in _reads(case)]
    return not any(asks.status(kinds) if p in (expr.WORK, expr.FORCE) else asks.field(kinds, p) for p in paths if p)


# ------------------------------------------------------------------------------------------------------------- the cells
def _ref(rec: dict) -> str:
    return f"{rec.get('resourceType')}/{rec.get('id')}"


class Holding:
    """Who has a piece of work, in words; each member and group looked up once. Whoever asks has checked that the reader may see the work."""

    def __init__(self, hub):
        self.hub, self.members, self.groups = hub, {}, {}

    def member(self, mid) -> dict:
        mid = str(mid).removeprefix("member:")
        if mid not in self.members:
            self.members[mid] = self.hub.db.members.get(mid) or {"name": mid}
        return self.members[mid]

    def group(self, gid: str) -> str:
        if gid not in self.groups:
            try:
                got = self.hub.role(gid)
                name, there = str(got.get("name") or gid), [m for m in got.get("holders") or [] if m.get("status") == "active"]
            except Exception:  # noqa: BLE001 - a group that is gone: its id says which
                name, there = gid, []
            if not there:
                self.groups[gid] = f"Waiting for {name}, a group nobody is in"
            else:
                self.groups[gid] = f"Waiting for {'an agent' if all(m.get('kind') == 'agent' for m in there) else 'anyone'} in {name}"
        return self.groups[gid]

    def said(self, run: dict | None, item: dict | None) -> str:
        from .web.holder import holder
        if any((s or {}).get("state") == "failed" and not s.get("failed_over") for s in ((run or {}).get("steps") or {}).values()):
            return STUCK
        if not run or run.get("status") != "running" or not item or item.get("status") in ("done", "cancelled"):
            return NOBODY
        if item.get("status") == "waiting":   # between two people's steps: it still names who did the last one
            return NOVA
        held = holder(item)
        if held["member"]:
            m = self.member(held["member"])
            name = str(m.get("name") or held["member"])
            if m.get("kind") != "agent":
                return f"With {name}"
            return f"With the {name}" if name.casefold().endswith("agent") else f"With {name}, an agent"
        return self.group(held["role"]) if held["role"] else NOVA


def holders(hub, member: dict, recs: list[dict]) -> dict[str, str]:
    """``{ref: words}``: who has the work of each record now, by the newest run of its own workflow, for those whose work the
    viewer may see; two queries for however many records there are."""
    from .store import RUNS_NEWEST
    types = {r.get("resourceType") for r in recs}
    flows = {f for t in types if (rt := hub.record_type(t or "")) is not None for f in hub.own_workflows(rt)}
    if not flows:
        return {}
    newest: dict = {}
    for run in hub.db.runs.find({"record": {"$in": sorted({_ref(r) for r in recs})}, "workflow_id": {"$in": sorted(flows)}}, sort=RUNS_NEWEST):
        newest.setdefault(run["record"], run)
    ids = [run["item"] for run in newest.values() if run.get("item")]
    items = {i["_id"]: i for i in hub.db.items.find({"_id": {"$in": ids}})} if ids else {}
    reach, today, zone, words = hub.reach(member), hub.engine.now().date(), hub.engine.zone(), Holding(hub)
    out = {}
    for ref, run in newest.items():
        item = items.get(run.get("item"))
        if not visibility.may_see_run(hub, member, run, reach) or hub.kept_from(member, ref, reach=reach) \
                or (acting.is_model(member) and acting.hides_run(hub, member, run)) \
                or (item is not None and not visibility.may_see_item(hub, member, item, run, reach)):
            continue
        said = words.said(run, item)
        if said not in (STUCK, NOBODY, NOVA) and item.get("due_at") and item.get("status") in ("open", "claimed", "held"):
            due = datetime.fromisoformat(str(item["due_at"]).replace("Z", "+00:00"))
            if due < hub.engine.instant():
                on = clock.local(due, zone).date()
                days = (today - on).days
                said += f" · this step was due {on}, " + ("earlier today" if days < 1 else f"{days} day{'' if days == 1 else 's'} ago")
        out[ref] = said
    return out


def values(hub, member: dict, w: dict, rows_of: dict | None, records: list[dict], value, left: set, scope: dict):
    """``value`` (what a column says of a line), answering the widget's worked-out columns too."""
    cols = {c["path"]: c for c in w.get("columns") or [] if computed(c)}
    if not cols:
        return value
    held = holders(hub, member, records) if any(c.get("holder") for c in cols.values()) else {}
    today = hub.engine.now().date().isoformat()
    asks_work = any({expr.WORK, expr.FORCE} & set(_reads(x)) for c in cols.values() for x in c.get("cases") or [])
    work = None
    if asks_work:
        from .finished import Finished
        work = Finished(hub, member, {r["resourceType"]: 1 for r in records if r.get("resourceType")})
    from .views_rows import LINE

    def part(r, path: str) -> str:
        root, _, rest = path.partition(".")
        if root in ("record", "row", "it"):
            path = f"{rows_of['path']}.*.{rest}" if rows_of and root != "record" else rest
        got = value(r, path)
        return "" if got is None else str(got)

    def case(r, c: dict):
        reads = [p for x in c["cases"] for p in _reads(x)]
        tables = [f for p in reads if (f := _field(p, rows_of)) and ".*" in f]
        gone = {*left, *schema.rows_left_out(r)}
        if visibility.withheld(r) or any(f.split(".*")[0] in gone for f in tables):
            return None
        rec = {**r, **work.said(r)} if work else r
        ctx = {"record": rec, "row": rec, "today": today, **scope, **({"it": r[LINE]} if LINE in r else {})}
        for x in c["cases"]:
            when = x.get("when")
            if when:
                when = state_keys.of_record(hub, r, when)
            if when and rows_of:
                when = re.sub(r"(?<![\w.'\"])row\.", "it.", when)
            if not when or expr.holds(when, ctx):
                said = Said(" ".join(_PART.sub(lambda m: part(r, m.group(1)), x["say"]).split()))
                said.tone = x.get("tone") or ""
                return said or None
        return None

    def worked(r, path: str):
        c = cols.get(path)
        if c is None:
            return value(r, path)
        return held.get(_ref(r)) if c.get("holder") else case(r, c)
    return worked
