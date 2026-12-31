"""Where a record that a part ships begins (``nova/shipped.py``, #554): where its workflow begins.

Nova writes these records itself, and Nova may make a record in any state. So a file could bring in a record as released that
nobody approved. A file names no state, then, or one that a record gets to from where it begins by moves that ask nobody. A move
asks somebody when

* it is signed, by the move itself, by a signature that makes it, or by what a package needs before that state;
* the work of the state it leaves is an approval, or work that only some may do (a gate on the work);
* a gate on it is about the person who makes it, or asks for a signature, unless another of an ``any`` asks neither. (That a person
  makes it and no agent, ``a-person``, names nobody: people wrote, reviewed and installed the file);
* its type names who may make it (``only_by``);
* it is a workflow's to make and the record's own workflow doesn't make it: what stands before it is said elsewhere.

What only a move or a workflow writes (who approved it, and when) is not a file's to say either. While the workflow is not in
force yet, nobody can say what a move asks, and the record waits.
"""
from __future__ import annotations

from . import schema
from .states import ways

SIGNED = "a signature"
ANYBODY = "a-person"


def refusal(hub, rt, data: dict, *, own_choice: bool = True) -> str | None:
    """Why the record ``data`` of ``rt`` cannot begin as a file has it, in words; None when it can. ``own_choice`` False: by the workflow
    its type names, whichever one the organization chose for its space."""
    one = schema.a_an(schema.mid_sentence(rt.label))
    stamps = schema.stamped(rt)
    said = [f["label"] for f in rt.fields if (f.get("by") in ("workflow", "move") or f["name"] in stamps)
            and any(v not in (None, "", [], {}) for v in schema.get(data, f["path"]))]
    if said:
        return f"{', '.join(said)}: only a move or a workflow writes that, so no file says it"
    to = schema.first(data, rt.lifecycle["path"]) if rt.lifecycle else None
    if to in (None, "", rt.lifecycle and rt.lifecycle.get("initial")):
        return None
    if to not in rt.states():
        return f"{one} has no state {to!r}"
    if own_choice:   # as it is made: with the one its space chose
        rt = hub._as_followed(rt, {**data, "meta": {"workflow": hub._chosen_workflow(rt, data)}})
    first = rt.lifecycle["initial"]
    begins = f"{one} begins as {schema.mid_sentence(rt.state_label(first))}"
    wf = hub._own_workflow(rt)
    if rt.workflow and wf is None:
        return f"{begins}, and its workflow {rt.workflow['id']} is not in force, so what comes before {_said(rt, to)} is not known"
    moves = _moves(hub, rt, wf)
    free = _free(rt, moves)
    if to in free:
        return None
    seen, queue = set(free), [(st, None) for st in sorted(free)]   # the shortest way there, and the first move on it that asks
    while queue:
        st, by = queue.pop(0)
        for m in moves.get(st, ()):
            if m["to"] not in seen:
                seen.add(m["to"])
                queue.append((m["to"], by or m))
                if m["to"] == to:
                    m = by or m
                    return (f"{begins}. On the way to {_said(rt, to)}, the move “{m['label']}” asks for {m['asks']}, which nobody "
                            f"gives by installing something")
    return f"{begins}, and no move leads from there to {_said(rt, to)}"


def free_states(hub, rt, wf) -> set[str]:
    """The states, and the stops inside them, that a record of ``rt`` gets to from where it begins by moves of ``wf`` (``rt`` has its
    moves) that ask nobody: one that comes from another workflow may be taken up in these (``nova/move_space.py``)."""
    return _free(rt, _moves(hub, rt, wf))


def open_states(hub, rt, wf) -> set[str]:
    """Those of :func:`free_states` reached over ways with no check at all, of the record either (a field that has to be filled in,
    children that have to be finished, work that has to be done in a state on the way): a state somebody names for a record that has
    none of its own may be one of these, so that naming it passes no check (``nova/move_space.py``). A gate that a person makes the
    move and no agent (``a-person``) is no check: a person names the state."""
    return _free(rt, {st: [m for m in out if not m["shut"]] for st, out in _moves(hub, rt, wf).items()})


def _free(rt, moves: dict[str, list[dict]]) -> set[str]:
    free, todo = set(), [rt.lifecycle["initial"], *(rt.lifecycle.get("starts") or [])]
    while todo:
        if (st := todo.pop()) not in free:
            free.add(st)
            todo += [m["to"] for m in moves.get(st, ()) if not m["asks"]]
    return free


def _said(rt, st: str) -> str:
    return f"“{rt.state_label(st)}”"


def _moves(hub, rt, wf) -> dict[str, list[dict]]:
    """Every move out of each state, and out of each stop its workflow has inside one: ``{"to", "label", "asks", "shut"}``, ``asks``
    what it asks somebody for, in words, or None; ``shut``: something has to hold, or be done, before a record goes this way."""
    lc = rt.bare_lifecycle or rt.lifecycle
    rows = [t for t in lc.get("transition") or [] if not t.get("abandon")]
    edges = ways(wf.shape or {}) if wf else []
    lands = lambda e: e.get("lands") or [e["to"]]  # noqa: E731
    out: dict[str, list[dict]] = {}
    former = [move for _, move in hub.former_checks(rt)]   # a check that became a gate is asked of a way that lists no such gate
    bare_of_gates = lambda e: not e.get("when") and all(_no_check(x) for x in e.get("gates") or [])  # noqa: E731

    def add(st, to, label, *asks, shut=False):
        if to and st != to:
            asked = next((a for a in asks if a), None)
            shut = shut or bool(asked) or any(m is None or (to == m[1] and {st, "*"} & set(m[0])) for m in former)
            out.setdefault(st, []).append({"to": to, "label": label or rt.state_label(to), "asks": asked, "shut": shut})
    for t in rows:
        to = t["to"]
        for st in rt.states() if "*" in t["from"] else t["from"]:
            if not schema.leaves(lc, t, st):
                continue
            signed = SIGNED if t.get("sign") or any(g.get("moves_to") == to for g in rt.signatures) or _package_signs(rt, to) else None
            same = [e for e in edges if e["from"] == st and to in lands(e)]
            if t["by"] == "workflow":
                if not any(to in lands(e) for e in edges):   # (else the edge says it)
                    add(st, to, t["label"], signed, "work outside its own workflow")
                continue
            asked = [_gates_ask(hub, e.get("gates")) for e in same]   # by hand, it is that way out: one that is open lets it through
            add(st, to, t["label"], signed, "somebody its type names" if t.get("only_by") else None, _work_asks(hub, wf, st),
                next(iter(asked), None) if all(asked) else None,
                shut=bool(t.get("check") or t.get("requires")) or bool(same) and not any(map(bare_of_gates, same)))
    automations = (wf.shape or {}).get("automation_edges") or [] if wf else []
    for e in edges:
        st = e["from"] or lc["initial"]   # (none: the way in)
        for to in lands(e):
            signed = _package_signs(rt, to) or any(t.get("sign") and t["to"] == to and (st in t["from"] or "*" in t["from"] or st not in rt.states())
                                                   for t in rows)
            shut = (not bare_of_gates(e) or e in automations or not e.get("hand") and _work_holds(wf, e["from"], to)
                    or any(s.on_edge == e.get("id") and s.refuses for s in wf.steps))
            add(st, to, e.get("label"), SIGNED if signed else None, _work_asks(hub, wf, e["from"]), _gates_ask(hub, e.get("gates")), shut=shut)
    return out


def _work_holds(wf, st: str | None, to: str) -> bool:
    """Whether work of the state ``st`` has to be done before a record leaves it for ``to``: not work a person does by making that
    very move (its ``moves``), which asks for nothing to be written."""
    return bool(st) and any(s.at_state == st and not (to in s.moves and not s.fields) for s in wf.steps)


def _no_check(x: dict) -> bool:
    """Whether a gate as a way lists it holds of every record, for whichever person makes the move."""
    if "all" in x:
        return all(map(_no_check, x["all"]))
    if "any" in x:
        return any(map(_no_check, x["any"]))
    return x["gate"] == ANYBODY


def _package_signs(rt, to: str) -> bool:
    return bool(rt.package) and to in (rt.package.get("sign_before") or ())


def _work_asks(hub, wf, st: str | None) -> str | None:
    """What the work of a state asks of somebody before the record leaves it: an approval, or to be one of those who may do it."""
    here = [s for s in wf.steps if s.at_state == st] if wf and st else []
    return "an approval" if any(s.kind == "gate" for s in here) else next((a for s in here if (a := _gates_ask(hub, s.gates))), None)


def _gates_ask(hub, listed) -> str | None:
    """What a list of gates, of which every one has to hold, asks of a person; None when it can hold with nobody asked."""
    return next((a for x in listed or [] if (a := _gate_asks(hub, x))), None)


def _gate_asks(hub, x: dict) -> str | None:
    if "all" in x:
        return _gates_ask(hub, x["all"])
    if "any" in x:
        asked = [_gate_asks(hub, y) for y in x["any"]]
        return asked[0] if asked and all(asked) else None
    g = hub.gate(x["gate"])
    if g is None:   # what cannot be read has not been answered
        return f"the gate {x['gate']!r}, which is not in force"
    if g.id == "signed":
        return SIGNED
    return f"somebody in particular (“{g.title}”)" if g.about == "person" and g.id != ANYBODY else None
