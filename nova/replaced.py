"""An organization's own version of a module's action, which stands in for the module's (#769).

The module says what the action is given and what it gives back: an action in ``actions/<name>.json`` in that file, one in its
``pack.py`` in the tables ``ACTION_PARAMS`` and ``ACTION_OUTPUT``. A version takes each of those parameters and gives back each of
those outputs, under the same name and of the same type; it may give more. Everything else of it is an own action's: what it reads,
asks for and writes is what its definition names, which is what its approver signs."""

from __future__ import annotations

from . import actions as actionsmod, schema

UNSAID = "{name} does not say what {what} this action {does}, so no version of yours can stand in for it yet"


def of_module(hub, aid: str):
    """``(the part that brought it, its parameters, its outputs, what it gives)`` of the action ``aid`` that a module or a connector
    brought; None for any other. Either list is None where the part does not say it."""
    if "." not in aid or not hub.pack:
        return None
    for part in (*hub.pack.modules, *hub.pack.connectors):
        if aid in part.action_sources:
            a = actionsmod.parse(part.action_sources[aid])
            return part, a.params, a.output, a.gives
        if aid in part.actions:
            return part, hub.pack.action_params.get(aid), hub.pack.action_outputs.get(aid), ""
    return None


def cannot(hub, aid: str) -> str | None:
    """Why no version of a module's action can stand in for it, whatever it says, or None."""
    if (got := of_module(hub, aid)) is None:
        return None
    part, params, output, _ = got
    name = str(part.organization.get("name") or part.id)
    from .web_access import unread_of
    if aid in unread_of(hub.pack) or getattr(hub.pack.actions.get(aid), "into", None):
        return ("It writes an agent's words before anybody has read them, through checks of Nova's that an action of your own "
                "does not have, so no version of yours can stand in for it yet")
    if params is None:
        return UNSAID.format(name=name, what="parameters", does="takes")
    if output is None:
        return UNSAID.format(name=name, what="outputs", does="gives")
    return None


def problems(hub, a) -> list[str]:
    """Why the action ``a`` cannot stand in for the module's action of its id; [] for one no module brought."""
    if (got := of_module(hub, a.id)) is None:
        return []
    if why := cannot(hub, a.id):
        return [why]
    _, params, output, gives = got
    out = []
    for key, verb, mine, theirs in (("params", "is given", a.params, params), ("output", "gives back", a.output, output)):
        have = {f["name"]: f for f in mine}
        for f in theirs:
            kind = f.get("type", "string")
            if (own := have.get(f["name"])) is None or own["type"] != kind:
                out.append(f"{key}: the module's action {verb} {f['name']} ({schema.field_type_words({**f, 'type': kind})}): "
                           f"{'take' if key == 'params' else 'give'} it too, under that name and as that kind")
    if a.gives != gives:
        out.append("gives: the module's action " + ("gives a list, so yours does too" if gives else "gives no list, so yours does not"))
    return out


def uses(hub, key: str):
    """``[(workflow, step, on cancel)]`` of the workflows in force that name the action ``key``."""
    out = []
    for w in hub.workflows():
        wf = w["workflow"]
        out += [(wf, s, cancel) for steps, cancel in ((wf.steps, False), (wf.on_cancel, True)) for s in steps
                if key in (s.action, s.through.action if s.through else None)]
    return out


def barred(step, cancel: bool) -> str | None:
    """Why no version of a module's action can be run as this step runs it (what ``Hub._own_action_problems`` refuses), or None."""
    if cancel:
        return "runs it when the work is cancelled"
    if step.for_each:
        return "runs it once for each item of a list"
    if step.refuses:
        return "lets it refuse the answer being given"
    return "runs it to keep each answer as it is handed in" if step.answers else None
