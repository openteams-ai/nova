"""What a specification comes to for each type of record, and so what one says that another does not (#774): what its page marks as unlike
Standard, and what a change of it does before anybody approves it.

:func:`comes_to` is the whole of it: for each thing a kind of specification decides (whether a space offers a type, which workflow a type
follows, which screen it has under a name, who is on a list), what holds by one that says ``said``. What is said in rows and what is left to
the usual are the same here when they come to the same, so two that read differently and do the same are alike.

Nothing here asks who is reading: a page names a workflow, a screen or a group only to who may open it (``nova/web/specification_lines.py``).
"""
from __future__ import annotations

from . import permission_lines, schema, space_panel
from . import specifications as specs

SLOTS = ("create", "view", "edit")   # the screens of a type side by side, as people meet them (``schema.OPS`` in another order)
PANEL = "panel"   # the left panel, beside the screens of the types


def rows(said: dict | None, field: str) -> list[dict]:
    return [r for r in (said or {}).get(field) or [] if isinstance(r, dict) and r.get("type")]


# ------------------------------------------------------------------------------------------------ what each decides
def offered(hub, said: dict | None) -> list[str]:
    """The types a space offers by a record specification, in its order: those it lists, then, of one that offers every type, the others."""
    kept, listed = hub.kept_in_spaces(), [r["type"] for r in rows(said, "types")]
    return listed if (said or {}).get("offers") == specs.LISTED else [*listed, *(t for t in kept if t not in listed)]


def usual_workflow(rt) -> str | None:
    return (rt.workflow or {}).get("id") if rt is not None else None


def about(hub, tid: str) -> list:
    """The workflows in force about records of the type, by title: those one could follow, and those it could not."""
    flows = hub._row_once(("workflows about a record",), lambda: [w["workflow"] for w in hub.workflows() if w["workflow"].record])
    return sorted((wf for wf in flows if hub.is_a(tid, wf.record)), key=lambda wf: (wf.title.casefold(), wf.id))


def followers(hub) -> list[str]:
    """The types a workflow specification may say a workflow for, by label: they have states, and no record that owns one chooses its workflow;
    and there is a workflow about them, or they follow one."""
    kept = [hub.record_type(t) for t in hub.kept_in_spaces()]
    return [rt.id for rt in kept if rt.lifecycle and not schema.scope_of(rt) and (usual_workflow(rt) or about(hub, rt.id))]


def names(rt) -> list[str]:
    """What a type may have a screen for: a new one, its page, a change, and each other name it has one under."""
    return [*SLOTS, *(n for n in rt.screen_names if n not in schema.OPS)]


def comes_to(hub, kind: str, said: dict | None) -> dict:
    """What holds by a specification of ``kind`` that says ``said``, for each thing it decides."""
    if kind == specs.RECORDS:
        return dict.fromkeys(offered(hub, said), True)
    if kind == specs.WORKFLOWS:
        given = {r["type"]: r.get("workflow") for r in rows(said, "workflows")}
        return {t: given.get(t) or usual_workflow(hub.record_type(t)) for t in dict.fromkeys([*followers(hub), *given])}
    if kind == specs.SCREENS:
        given = {(r["type"], r.get("action")): r.get("screen") for r in rows(said, "screens")}
        usual = {(t, n): rt.shared_screens.get(n) for t in hub.kept_in_spaces() if (rt := hub.record_type(t)) is not None for n in names(rt)}
        return {**usual, **given, PANEL: tuple(space_panel.entries(space_panel.rows_of(said) or panel_usual(hub)))}
    of = permission_lines.by_type_of((said or {}).get("lines") or [])
    return {(rt.id, a): frozenset(permission_lines.on(of(rt), a, permission_lines.limited_by_editors(hub, rt.id)))
            for rt in permission_lines.in_spaces(hub) for a in permission_lines.ACTS}


def panel_usual(hub) -> list[dict]:
    """The rows of the left panel where a screen specification says nothing of it: Standard's."""
    return space_panel.rows_of(specs.says(hub, specs.default(hub, specs.SCREENS))) or [dict(r) for r in space_panel.STANDARD]


# ------------------------------------------------------------------------------------------------ one beside another
def unlike(hub, kind: str, was: dict | None, now: dict | None) -> set:
    """The things for which something else holds by ``now`` than by ``was``."""
    a, b = comes_to(hub, kind, was), comes_to(hub, kind, now)
    return {k for k in {**a, **b} if a.get(k) != b.get(k)}


def unlike_standard(hub, kind: str, said: dict | None) -> set:
    """The things for which something else holds than by Standard. None at all while Standard is not in force."""
    standard = specs.says(hub, f"{kind}/{specs.STANDARD}")
    return unlike(hub, kind, standard, said) if standard is not None else set()
