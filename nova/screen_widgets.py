"""Lists, boards and numbers on a record's page (#766): ``{"widget": "list", "title": "Visits", "type": "Visit",
"via": "customer", "where": "record.status != 'done'", "columns": ["title", "due"]}`` on a screen that is shown.

Each is a view's widget in a view of one record (``nova/views.py``): the same keys, checked by the same checks and worked out for the
reader by the same code, the record of the page being ``of``. So a page shows of another record only what a view would.

A list may name an action of the organization's that gives one instead (``{"widget": "list", "action": "own.still-open"}``,
``nova/list_actions.py``), and then says nothing else of what it shows: only ``empty``, words for when there is no row, or ``"hide"``.
"""

from __future__ import annotations

from . import expr, hooks, schema
from . import views as viewmod

KINDS = {"list": "list", "board": "board", "number": "count"}   # a screen's name for it -> the view's
SAYS = {"list": ("type", "via", "where", "columns", "sort", "descending", "empty", "action"),
        "board": ("type", "via", "where", "columns", "group_by", "empty"),
        "number": ("type", "via", "where", "measure")}
LINES = 20   # how many it draws on the page (a board: in each column)


def raw(w: dict) -> dict:
    """The view's widget, as written, that a screen's widget (``w``: as read, ``{"widget", "title", "said"}``) stands for."""
    return {"kind": KINDS[w["widget"]], "source": "records", **({"title": w["title"]} if w["title"] else {}), "limit": LINES,
            **w["said"]}


def _named(problems: list[str], what: str) -> list[str]:
    """A view's problems about its one widget, naming the screen's."""
    return [f"{what}: {p.split(': ', 1)[1]}" if p.startswith("widget ") else f"{what}: {p}" for p in problems]


def read(x: dict, what: str, problems: list[str]) -> dict:
    """A screen's widget as written, read, with what is wrong with it by itself (its type's fields are asked at approval)."""
    name = x["widget"]
    out = {"widget": name, "title": str(x.get("title") or "").strip(), "said": {k: x[k] for k in SAYS[name] if x.get(k) is not None}}
    if "action" in out["said"]:
        if name != "list" or set(out["said"]) - {"action", "empty"} or not all(isinstance(v, str) for v in out["said"].values()):
            problems.append(f'{what}: a list that an action gives says "action" and nothing of what it shows (no type, via, where, columns)')
    elif not isinstance(out["said"].get("type"), str):
        problems.append(f'{what}: say which record type it shows ("type")')
    else:
        problems += _named(viewmod.widget(raw(out), 0)[1], what)
    return out


def stands(hub, member: dict, w: dict, rt, rec: dict | None) -> bool:
    """Whether the widget ``w`` is there on the page of ``rec``, a record of ``rt`` as ``member`` is shown it: its ``when``, in the
    words of a view's condition. ``record.has_changes``: whether a tracked change is still open in a
    file of it or of what it holds (``hooks.open_changes``). ``record.at_start``: whether the record is where its workflow starts, which the name of its state
    does not say (a field of that name is the field). One that cannot be worked out is not there."""
    if not (when := w.get("when")):
        return True
    if rec is None:
        return False
    record = {"at_start": hub.at_start(rec), **schema._named_values(rt, rec), **rec}
    if "has_changes" not in rec and rt.field("has_changes") is None and "record.has_changes" in expr.paths(when):
        record["has_changes"] = bool(hooks.open_changes(hub, member, f"{rec.get('resourceType') or rt.id}/{rec['id']}"))
    try:
        return expr.holds(when, {"record": record, "me": member.get("id"), "today": hub.engine.now().date().isoformat()})
    except expr.ExprError:
        return False


def any_record(sc) -> bool:
    """Whether the screen can stand beside the page of any record (``"for": "Record"``): it holds no field, and each of its widgets is a
    list an action gives."""
    held = [w for t in sc.tabs for w in t.get("widgets", {}).values()]
    return sc.of_type == schema.ROOT and sc.shows is True and not sc.fields and all(w["widget"] == "list" and w["said"].get("action") for w in held)


def view_of(rtype: str, sid: str, one: dict) -> viewmod.View:
    """The view of one record of ``rtype`` whose one widget is ``one`` (as ``views.widget`` reads it)."""
    return viewmod.View(id=f"screen-{sid}", title=one["title"], of=rtype, widgets=[one])


def action_problems(hub, sc, brought: set[str]) -> list[str]:
    """Why a list of the screen that names one of the actions ``brought`` cannot show it (:func:`problems`'s question, of those alone)."""
    from . import list_actions
    return [f"the list widget: {why}" for t in sc.tabs for w in t.get("widgets", {}).values()
            if w["widget"] in KINDS and (key := w["said"].get("action")) in brought for why in list_actions.problems(hub, key, sc.of_type)]


def problems(hub, sc) -> list[str]:
    """Why the record types in force can't answer the screen's lists, boards and numbers, in plain words."""
    out: list[str] = []
    for w in (w for t in sc.tabs for w in t.get("widgets", {}).values() if w["widget"] in KINDS):
        what = f"the {w['widget']} widget{' ' + repr(w['title']) if w['title'] else ''}"
        of = hub.record_type(sc.of_type) if sc.of_type else None
        if of is None and any_record(sc):
            from . import list_actions
            out += [f"{what}: {why}" for why in list_actions.problems(hub, w["said"]["action"], None)]
            continue
        if of is None:
            out.append(f'{what}: the screen says which record type it is for ("for"), so that it can be asked about that record')
            continue
        if key := w["said"].get("action"):
            from . import list_actions   # (it loads the actions, which the schemas' export must not need)
            out += [f"{what}: {why}" for why in list_actions.problems(hub, key, of.id)]
            continue
        one, wrong = viewmod.widget(raw(w), 0)
        if wrong:
            continue   # said when the screen is read
        if of.id not in hub.subject_types() and not one["via"] and not one["under_of"]:
            rt = hub.record_type(one["type"])
            out.append(f"{what}: say which field of {rt.label if rt else one['type']} points at the {of.label} of the page (\"via\")")
            continue
        out += _named(hub.check_view(view_of(of.id, sc.id, one)), what)
    return out


def drawn(hub, member: dict, w: dict, sid: str, rtype: str, ref: str) -> tuple[viewmod.View, dict, dict]:
    """``(view, context, computed)`` of the widget on the page of ``ref``, a record of ``rtype``, for ``member``: what a view of that
    record would work out for them. Raises where a view would."""
    one, wrong = viewmod.widget(raw(w), 0)
    if wrong:
        raise ValueError(wrong[0])
    view = view_of(rtype, sid, one)
    ctx = viewmod.context(hub, member, view, ref)
    return view, ctx, viewmod.compute(hub, member, view, ctx)[0]
