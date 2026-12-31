"""A workflow that the clock starts in each space that uses it (``trigger.in_spaces``, core 1.324). Its run is about a record that is not made yet:
the run knows its space from its first moment (its field ``space``, which Nova sets, and no definition and no input), the record it makes is made
there, and until it has that record only whoever may see work of that type in that space sees the run and what is said of it."""
from __future__ import annotations

from datetime import datetime, timedelta

from . import schema, specifications

NOT_YOURS = "this item is not yours to open"


def stub(rt, space: str) -> dict:
    """A record of ``rt`` as it would be made in the space ``space``: what is asked of one that is not there yet."""
    return schema.put({"resourceType": rt.id}, rt.owner["path"], {"reference": space})


def may_see(hub, member: dict | None, of: str, space: str, reach=None) -> bool:
    """Whether ``member`` may see work of the type ``of`` in the space: they may open the space and view such a record there. Nova's own
    automation may. A type that is no longer there, or that no space holds, is nobody's to see."""
    if member is None or member.get("kind") == "automation":
        return True
    rt = hub.record_type_for_reading(of or "")
    if rt is None or not rt.owner:
        return False
    return not hub.kept_from(member, space, reach=reach) and bool(hub.may(member, "view", stub(rt, space)))


def unmade(run: dict | None) -> bool:
    """Whether the run was set in a space and has no record."""
    return bool(run and run.get("space") and not run.get("record"))


def kept(hub, member: dict | None, run: dict | None, reach=None) -> bool:
    """Whether a run that was set in a space and has no record is kept from ``member``. A run with a record goes by that record."""
    return unmade(run) and not may_see(hub, member, run.get("of"), run["space"], reach)


def spaces(hub, wf) -> list[str]:
    """The spaces that use ``wf`` (by reference, oldest first): those in which a new record of its type is offered and follows it. None that is
    deleted, put aside or finished, and none that is only a pattern."""
    rt = _record_type(hub, wf)
    if rt is None:
        return []
    types = [t for t in hub.space_types() if any(hub.is_a(t, x) for x in rt.owner["target"])]
    return [f"{rec['resourceType']}/{rec['id']}" for t in types for rec in hub.records.search(t, limit=None) if _uses(hub, wf, rt, rec)]


def used_by(hub, wf, space: str) -> bool:
    """Whether the one space ``space`` uses ``wf``."""
    rt, (t, _, rid) = _record_type(hub, wf), space.partition("/")
    if rt is None or t not in hub.space_types() or not any(hub.is_a(t, x) for x in rt.owner["target"]):
        return False
    rec = hub.records.read(t, rid) if rid else None
    return rec is not None and _uses(hub, wf, rt, rec)


def _record_type(hub, wf):
    """The type of which ``wf`` makes a record in a space, or None."""
    rt = hub.record_type(wf.record) if wf.record else None
    return None if rt is None or rt.abstract or not rt.owner or hub.runs_instead(rt, wf.id) else rt


def _uses(hub, wf, rt, rec: dict) -> bool:
    srt = hub.record_type(rec["resourceType"])
    if srt is None or not list(hub.without_gone(hub.without_patterns([rec]))):
        return False
    if srt.lifecycle and srt.is_terminal(schema.first(rec, srt.lifecycle["path"])) or specifications.refusal(hub, rt, rec):
        return False
    given = specifications.workflow_of(hub, rt, stub(rt, f"{rec['resourceType']}/{rec['id']}"))
    return (given or (wf.id if hub.record_workflow(rt) == wf.id else None)) == wf.id


def may_start_in(hub, member: dict, wf, space: str) -> bool:
    """Whether a person may start ``wf`` in the space: they may see work of its type there and make a record of it there."""
    rt = hub.record_type(wf.record)
    return may_see(hub, member, wf.record, space) and hub.listed(member, "create", stub(rt, space), by_hand=False)


def place(hub, rt, data: dict, run_id: str) -> dict:
    """What the step that makes a run's record writes: a record of the run's type, made by a run that was set in a space and has no record, that
    names no place is kept in that space. (That it is in that space, whatever it names, is asked when the run takes it: ``Engine._take_made``.)"""
    run = hub.db.runs.get(run_id)
    if not unmade(run) or not rt.owner or not hub.is_a(rt.id, run.get("of") or "") or schema.first(data, rt.owner["path"]) not in (None, "", {}):
        return data
    return schema.put(data, rt.owner["path"], {"reference": run["space"]})


def space_of(hub, rec: dict) -> str | None:
    """The space a record is kept in, at any depth, by reference."""
    at = specifications.space_of(hub, rec)
    return f"{at['resourceType']}/{at['id']}" if at else None


def definition_problems(hub, wf) -> list[str]:
    """What is wrong with a workflow that starts in each space that uses it, as far as the definitions tell: its record is made in the run's
    space, so its type is one a space holds, and no automation of the start names another place."""
    if not wf.in_spaces:
        return []
    rt = hub.record_type(wf.record) if wf.record else None
    if rt is None:
        return []
    what = schema.a_an(schema.mid_sentence(rt.label))
    if not rt.owner or not any(hub.is_a(t, x) for t in hub.space_types() for x in rt.owner["target"]):
        return [f"trigger.in_spaces: {what} is not kept in a space, so nothing can be made in one"]
    out = []
    names = {rt.owner["path"], rt.owner["field"]}
    for d in ((wf.shape or {}).get("start") or {}).get("do") or []:
        params = d.get("params") or {}
        data = params.get("data")
        if d.get("action") != "record.create" or not isinstance(data, dict) or not hub.is_a(str(params.get("type") or ""), rt.id):
            continue
        for name in sorted(names & set(data)):
            said = data[name].get("reference") if isinstance(data[name], dict) else data[name]
            if said and "{{" not in str(said):
                out.append(f"start {d['id']}: {name}: this workflow starts in each space that uses it, and the record is made in the space the run "
                           f"starts in. Leave {name} out")
    return out


def next_time(schedule: str, now: datetime) -> datetime | None:
    """When the schedule next comes round after ``now``, or None."""
    from .engine import _slot
    at = now.replace(second=0, microsecond=0)
    if schedule == "hourly" or schedule.startswith("every "):
        here = _slot(schedule, at)
        return next((t for m in range(1, 24 * 60 + 1) if _slot(schedule, t := at + timedelta(minutes=m)) != here), None)
    hh, mm = map(int, schedule.split()[-1].split(":"))
    for day in range(400):
        t = at.replace(hour=hh, minute=mm) + timedelta(days=day)
        if t > now and _slot(schedule, t):
            return t
    return None


def used_in(hub, member: dict, wf) -> tuple[list[str], int]:
    """The spaces that use ``wf``: those ``member`` may open, and how many others there are."""
    all_ = spaces(hub, wf)
    mine = [ref for ref in all_ if not hub.kept_from(member, ref) and hub.may(member, "view", hub.records.read(*ref.split("/", 1)))]
    return mine, len(all_) - len(mine)


def startable(hub, member: dict, wf) -> list[str]:
    """The spaces in which ``member`` may start ``wf`` by hand."""
    return [ref for ref in spaces(hub, wf) if may_start_in(hub, member, wf, ref)]


def here(hub, member: dict, space: str) -> list:
    """The workflows that start by the clock in the space ``space``, of types whose work ``member`` may see there, with when each next does."""
    out = []
    for w in hub.workflows():
        wf = w["workflow"]
        if wf.in_spaces and may_see(hub, member, wf.record, space) and space in spaces(hub, wf):
            out.append((wf, next_time(wf.schedule, hub.engine.now())))
    return out


def brings(hub, data: dict) -> list:
    """The workflows that start by the clock in each space that uses them and that a specification's rows (``workflows``) name."""
    out = []
    for row in data.get("workflows") or []:
        wf = hub._active_workflow(str(row.get("workflow") or "")) if isinstance(row, dict) else None
        if wf is not None and wf.in_spaces:
            out.append(wf)
    return out
