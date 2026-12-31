"""A record brought in from a file in the state it is in (``importer``), where its states are a workflow's and several moves may lie
between the first and that one (a deal: lead, quoted, negotiating, won).

The file's word is not enough: whoever brings it in is asked all that the way there asks, way out by way out, as the workflow draws
it from its first state. There has to be one such way of which every step is theirs to take by their own hand:

* the way out is not signed, needs no comment, is not Nova's alone, its condition holds, and whoever brings it in is on its list;
* the work of the state it leaves is a person's plain task: no signed decision, no wait, nothing Nova does, nothing it asks to be
  answered or linked first;
* no gate on the way out or on that work wants another person than whoever did the earlier work (``not-earlier``), and every other
  gate, check and required field holds of the record as the file gives it.

Anything this cannot tell is refused. Nothing on the way runs: no automation, no stamp.
"""

from __future__ import annotations

from . import schema
from .gates import each
from .states import status_at


def workflow_of(hub, rt, rec: dict):
    """The workflow written as states whose graph a record of ``rt`` (with the workflow it follows) is walked by, or None."""
    wf = hub._own_workflow(rt) if rt.workflow and rt.lifecycle else None
    return wf if wf is not None and (wf.shape or {}).get("states") else None


def _work_refusal(member: dict, rt, wf, state: str) -> str | None:
    """Why the work of ``state`` keeps a file from bringing a record past it, or None."""
    for step in wf.steps:
        if step.at_state != state:
            continue
        where = f"'{step.title}', the work of {schema.mid_sentence(rt.state_label(state))},"
        if step.kind == "gate":
            return f"{where} is a decision that is signed"
        if step.kind != "task":
            return f"{where} is not a person's to do"
        if step.not_by:
            return f"{where} takes another person than whoever did what led to it"
        if step.persons_only and member.get("kind") != "person":
            return f"{where} takes a person"
        if step.requires_links or any(f.get("required") for f in step.fields):
            return f"{where} asks for an answer before it is done"
    return None


def _way_refusal(hub, member: dict, rt, wf, ref: str, rec: dict, edge: dict) -> str | None:
    """Why ``member`` could not take the way out ``edge`` of the record ``rec``, as if it stood in the state it leaves; or None."""
    from .hub import Denied, Invalid
    path = rt.lifecycle["path"]
    old, new = edge["from"], edge["to"]
    words = f"'{edge.get('label') or edge['id']}'"
    if edge.get("sign"):
        return f"{words} is signed {edge['sign']!r} by the person who moves it"
    if edge.get("comment"):
        return f"{words} asks why, and a file has nowhere to say it"
    if edge.get("by_automation"):
        return f"only Nova takes {words}"
    if why := _work_refusal(member, rt, wf, old):
        return why
    if any(x.get("gate") == "not-earlier" for x in each(edge.get("gates") or [])):
        return f"{words} takes another person than whoever did what led to it"
    before = schema.put(dict(rec), path, old)
    after = schema.put(dict(rec), path, new)
    if not hub.way_offered(edge, before):
        return f"{words} is not open for it"
    moves = [t for t in rt.lifecycle["transition"] if t["to"] == new and schema.leaves(rt.lifecycle, t, old)
             and not (t.get("pull_back") or t.get("entry") or t.get("abandon"))]
    moves = [t for t in moves if t.get("edge") == edge["id"]] or moves
    if not moves:
        return f"{words} is not a move of the record"
    groups = hub.exit_groups(wf.id, edge["id"])
    if not (hub.may_take_exit(member, wf.id, edge["id"]) if groups else hub.listed(member, "move", after)):
        return (f"{words} is for the {hub.role_name(groups)}" if groups else
                hub._who_words("move", hub.lists_or_none(rt.id, after), f"moving {schema.with_article(schema.mid_sentence(rt.label))}"))
    refused = hub.edge_refusal(member, wf, edge, ref, before, after)
    if refused is not None:
        return hub.gate_words(rt, new, refused)
    try:   # the move itself, its list looked at above
        hub._ask_move(member, rt, ref, {**moves[0], "by": "anyone", "hand": False}, before, after, lambda r: r, asked=True)
    except (Denied, Invalid) as exc:
        return str(exc)
    return None


def refusal(hub, member: dict, rt, wf, ref: str, rec: dict) -> str | None:
    """Why ``member`` may not bring ``rec``, kept as ``ref``, in in the state it says, or None. ``rt``: with the workflow ``wf`` it
    follows. The ways the workflow draws are tried from its first state, the shortest first."""
    path = rt.lifecycle["path"]
    target = schema.first(rec, path)
    edges = (wf.shape or {}).get("edges") or []
    states = rt.states()
    first = (wf.shape.get("start") or {}).get("to")
    first = first if first in states else status_at(wf.shape, first, states, rt.lifecycle["initial"])
    seen, todo, told = {first}, [first], []
    while todo:
        here = todo.pop(0)
        for edge in edges:
            there = edge.get("to")
            if edge.get("from") != here or there in seen:
                continue
            why = _way_refusal(hub, member, rt, wf, ref, rec, edge) if there in states else \
                f"'{edge.get('label') or edge['id']}' leads to a step inside a state"
            if why:
                told.append((there != target, why))
                continue
            if there == target:
                return None
            seen.add(there)
            todo.append(there)
    why = min(told, key=lambda x: x[0])[1] if told else "no way of its workflow leads there"
    return (f"{schema.with_article(schema.mid_sentence(rt.label))} can't be brought in as "
            f"{schema.mid_sentence(rt.state_label(target))}: {why}")
