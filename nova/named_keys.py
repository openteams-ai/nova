"""A workflow that names a key of a step's answer that the step never gives (``{{load.sumary}}``): refused when it is proposed.

Only what is declared is judged: a task's fields, a block's outputs, an own action's ``output`` and a module's ``ACTION_OUTPUT``,
with what Nova itself puts beside an answer. A step whose answer nothing declares (a core action, a form made as it is asked, a
screen) is left alone."""
from __future__ import annotations

import difflib

from . import actions as actionsmod, expr, remarks, workflows as wfmod
from .agent_writes import KEPT, OPENED, SHOWN

# what Nova puts in an answer, whatever the step declares
ENGINE = frozenset({"outcome", "comment", "note", "problems", "reason", "filled", "left_empty", "by", "by_kind", "by_name",
                    "approved_by", "event", "signature", "meaning", "outside", "each", "passed_over", "withdrawn", "moved", "moved_to",
                    "moved_by", "left", "reference", "made", "summary", "timed_out", "waited_for", "ended_at", "woke_at"})


def _declared(hub, step) -> set[str] | None:
    """The keys the step says it answers, or None where nothing says."""
    try:
        if step.block:
            return {f["name"] for f in (*hub.block(step.block)[0].outputs, *step.fields)}
        if step.kind in ("task", "gate"):
            if step.screen or step.fields_from or step.kind == "task" and not step.fields:   # (a task that asks nothing by name keeps what it is given)
                return None
            return {f["name"] for f in step.fields}
        if step.kind != "automation":
            return None
        if hub.action_is_written(step.action):
            return {f["name"] for f in hub.action(actionsmod.id_of(step.action))[0].output}
        said = hub.pack.action_outputs.get(step.action) if hub.pack else None
        return None if said is None else {f["name"] for f in said}
    except Exception:  # noqa: BLE001 - not in force yet, or not readable: nothing is said of it
        return None


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            if k != "remark":
                yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def _paths(wf, source: str):
    """Every path the workflow names: in ``{{}}`` anywhere in its text, in its conditions, and where a step takes a part of an
    earlier answer by name."""
    for text in _strings(remarks.raw(source)):
        for m in wfmod.TEMPLATE.finditer(text):
            yield m.group(1)
    for s in (*wf.steps, *wf.on_cancel):
        for cond in (s.when, s.agent_criteria, s.where, s.until, *(r[1] for r in s.route if len(r) == 2)):
            if cond:
                try:
                    yield from expr.paths(cond)
                except expr.ExprError:
                    pass
        yield from (str(x) for x in (s.fields_from, (s.in_parts or {}).get("over"), *(f.get("lines_for") for f in s.fields)) if x)


def problems(hub, wf, source: str) -> list[str]:
    steps = {s.id: s for s in (*wf.steps, *wf.on_cancel)}
    out, said = [], {}
    for path in _paths(wf, source):
        sid, _, rest = path.partition(".")
        key = rest.partition(".")[0]
        if sid not in steps or not key or key in ENGINE or key in (KEPT, SHOWN, OPENED) and steps[sid].kind == "task":
            continue   # (what an agent kept, was shown and opened is worked out as the action after it is run: nova/agent_writes.py)
        if sid not in said:
            said[sid] = _declared(hub, steps[sid])
        if said[sid] is not None and key not in said[sid]:
            gives = ", ".join(sorted(said[sid])) or "nothing of its own"
            line = f"step {sid}: {path!r} is named, but the step gives no {key!r} (it gives {gives})"
            if line not in out:
                out.append(line)
    return out


# what a step's ``context`` may name that is checked elsewhere
PREFIXED = ("record:", "file:", "action:", "provider:", "input.")


def unread(hub, wf) -> list[str]:
    """What the steps of a workflow name in ``context`` that none of its start fields, steps or step fields has, so that the step
    would read nothing there. In words, each naming the step and the nearest name this workflow's own text has."""
    steps = {s.id: s for s in (*wf.steps, *wf.on_cancel)}
    steps |= {s.through.id: s.through for s in steps.values() if s.through}
    inputs = [f"input.{i.get('name')}" for i in wf.inputs]
    written = {sid: [f"{sid}.{f['name']}" for f in s.fields] for sid, s in steps.items()}
    names = ["input", *inputs, *steps, *(n for each in written.values() for n in each)]
    out = []
    for s in steps.values():
        for c in s.context:
            head, _, rest = c.partition(".")
            # (``run`` and, for a workflow an event starts, ``event``: Nova fills them as the run goes)
            if c.startswith(PREFIXED) or c == "input" or head == "run" or head == "event" and wf.event:
                continue
            where = f"step {s.id}: it reads {c!r}"
            if head in steps:
                key = rest.partition(".")[0]
                other = steps[head]
                declared = set(other.params) if other.action == "context.set" else _declared(hub, other)
                if not key or declared is None or key in declared | ENGINE \
                        or other.kind == "task" and key in (KEPT, SHOWN, OPENED):
                    continue
                near = difflib.get_close_matches(c, written[head], 1)
                hint = f"did you mean {near[0]!r}?" if near else f"name {head!r} to read all it gives"
                line = f"{where}, and the step {head!r} gives no {key!r} ({hint})"
            elif head == "record" and (rt := hub.record_type(wf.record) if wf.record else None) is not None:
                line = f"{where}, which gives it nothing: to read the record the work is about, name 'record:{rt.scheme}'"
            else:
                bare = f"input.{c}"
                near = [bare] if bare in inputs else difflib.get_close_matches(c, names, 1)
                line = f"{where}, and no start field or step of this workflow is called that" \
                    + (f" (did you mean {near[0]!r}?)" if near else "")
            if line not in out:
                out.append(line)
    return out
