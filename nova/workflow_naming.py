"""Where records follow a workflow, in words, for whoever writes or approves it (#768). A record type is its fields only: the
workflow specification a space follows says which workflow its records follow there. A type may still name one (``workflow``), which
its records follow where no specification names another."""
from __future__ import annotations

from . import schema, specifications

UNNAMED = "No workflow specification names it yet."
WHERE = "Records follow it in the spaces whose workflow specification names it."
LIST = f"/records/{specifications.WORKFLOWS}"


def of(hub, wf) -> dict | None:
    """What is to be said of the workflow ``wf`` and the record type it is about, or None: that type names it and no specification
    names another, or it only runs beside the one that walks the record. ``says``: the parts of a ``specifications.reason``.
    ``listed``: whether the list of workflow specifications is where to go on. ``on_type``: no specification can name it for this
    type, whose records no space keeps."""
    rt = hub.record_type(wf.record) if wf.record else None
    if rt is None:
        return None
    other = (rt.workflow or {}).get("id")
    stops = [s.state for s in wf.steps if s.state]
    started = bool(wf.event or wf.schedule)
    if rt.states():
        if not any(s in rt.states() for s in stops) and (other not in (None, wf.id) or started):
            return None   # it moves no record, and something else walks or starts it
    elif other != wf.id and (other or started or not stops):
        return None
    family = hub.family(rt.id)
    rows = [g for g in specifications.workflows_given(hub) if g["type"] in family]
    naming = list(dict.fromkeys(g["by"] for g in rows if g["workflow"] == wf.id))
    instead = list(dict.fromkeys(g["by"] for g in rows if g["workflow"] != wf.id))
    records = schema.mid_sentence(rt.plural)
    if other == wf.id:
        if not instead:
            return None
        return _said([f"{rt.plural} follow it where no workflow specification names another for them: the {rt.label} record type "
                      f"still names it. Another is named for them by ", *_each(instead), "."])
    if scope := schema.scope_of(rt):
        written = hub._def_get("type", rt.id)
        if written is not None and wf.id in hub._scope_choices(written, {})[0]:
            return None
        return _said([f"Which workflow {records} follow is chosen by their {schema.mid_sentence(rt.field(scope[0])['label'])}: "
                      f"add this one to its choices."], listed=False)
    title = None
    if other:
        now = hub._workflow_in_force(other)
        title = now.title if now else other
    if naming:
        return _said([f"It is named for {records} by ", *_each(naming), "."]
                     + ([f" Where none names one, they follow {title}, which the {rt.label} record type still names."] if other else []))
    if n := hub.db.records.count({"type": {"$in": family}, "workflow": wf.id}):   # the type named it once: they go on with it
        return _said([f"{n} {schema.mid_sentence(rt.plural if n != 1 else rt.label)} made with it follow{'s' if n == 1 else ''} it; "
                      f"new ones follow " + (f"the {other} workflow." if other else "no workflow.")])
    if specifications.WORKFLOWS in specifications.KINDS and hub.record_type(specifications.WORKFLOWS) is not None \
            and set(family) & set(hub.kept_in_spaces()):
        return _said([f"{UNNAMED} {WHERE}"]
                     + ([f" Elsewhere {records} follow {title}, which the {rt.label} record type still names."] if other else []))
    return _said([f"{rt.plural} are kept in no space, so no workflow specification can name it."]
                 + ([f" They follow {title}, which their record type names."] if other else []), listed=False, on_type=bool(rt.states()))


def _each(refs: list[str]) -> list:
    return [x for ref in refs for x in (" and ", specifications.Of(ref))][1:]


def _said(says: list, listed: bool = True, on_type: bool = False) -> dict:
    return {"says": says, "listed": listed, "on_type": on_type}
