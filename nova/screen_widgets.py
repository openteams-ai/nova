"""Lists, boards and numbers on a record's page (#766): ``{"widget": "list", "title": "Visits", "type": "Visit",
"via": "customer", "where": "record.status != 'done'", "columns": ["title", "due"]}`` on a screen that is shown.

Each is a view's widget in a view of one record (``nova/views.py``): the same keys, checked by the same checks and worked out for the
reader by the same code, the record of the page being ``of``. So a page shows of another record only what a view would.

``{"widget": "picture", "picture": "SpacePicture/<id>", "version": 3}`` is a view's picture (#511): it draws what it draws in its own
space, whatever record the page is of. Whoever may not open it gets nothing in its place, and the screen's text does not say which it
is (:func:`told`, :func:`kept`).

A list may name an action of the organization's that gives one instead (``{"widget": "list", "action": "own.still-open"}``,
``nova/list_actions.py``), and then says nothing else of what it shows: only ``empty``, words for when there is no row, or ``"hide"``,
and ``see``, the id of a view that says it all, linked by its title under the rows for whoever may open it.
"""

from __future__ import annotations

from . import expr, hooks, pictures, remarks, schema, visibility
from . import views as viewmod

KINDS = {"list": "list", "board": "board", "number": "count", "picture": "picture"}   # a screen's name for it -> the view's
SAYS = {"list": ("type", "via", "where", "columns", "sort", "descending", "empty", "action", "see"),
        "board": ("type", "via", "where", "columns", "group_by", "empty"),
        "number": ("type", "via", "where", "measure"),
        "picture": ("picture", "version", "closed")}   # ``closed``: one its reader may not open (:func:`told`)
LINES = 20   # how many it draws on the page (a board: in each column)
MOVED = ("width", "at", "when")   # of a picture widget: what is changed by somebody who may not open the picture


def raw(w: dict) -> dict:
    """The view's widget, as written, that a screen's widget (``w``: as read, ``{"widget", "title", "said"}``) stands for."""
    title = {"title": w["title"]} if w["title"] else {}
    if w["widget"] == "picture":   # it asks for its own data
        return {"kind": "picture", **title, **w["said"]}
    return {"kind": KINDS[w["widget"]], "source": "records", **title, "limit": LINES, **w["said"]}


def _named(problems: list[str], what: str) -> list[str]:
    """A view's problems about its one widget, naming the screen's."""
    return [f"{what}: {p.split(': ', 1)[1]}" if p.startswith("widget ") else f"{what}: {p}" for p in problems]


def read(x: dict, what: str, problems: list[str]) -> dict:
    """A screen's widget as written, read, with what is wrong with it by itself (its type's fields are asked at approval)."""
    name = x["widget"]
    out = {"widget": name, "title": str(x.get("title") or "").strip(), "said": {k: x[k] for k in SAYS[name] if x.get(k) is not None}}
    if "action" in out["said"]:
        if name != "list" or set(out["said"]) - {"action", "empty", "see"} or not all(isinstance(v, str) for v in out["said"].values()):
            problems.append(f'{what}: a list that an action gives says "action" and nothing of what it shows (no type, via, where, columns)')
    elif "see" in out["said"]:
        problems.append(f'{what}: "see" names the view that says it all, and goes with a list an action gives')
    elif name != "picture" and not isinstance(out["said"].get("type"), str):
        problems.append(f'{what}: say which record type it shows ("type")')
    else:
        problems += _named(viewmod.widget(raw(out), 0)[1], what)
    return out


def stands(hub, member: dict, w: dict, rt, rec: dict | None) -> bool:
    """Whether the widget ``w`` is there on the page of ``rec``, a record of ``rt`` as ``member`` is shown it: its ``when``, in the
    words of a view's condition. ``record.has_changes``: whether a tracked change is still open in a
    file of it or of what it holds (``hooks.open_changes``). ``record.at_start``: whether the record is where its workflow starts, which the name of its state
    does not say, ``record.stage`` the stage of its workflow as their page says it (a field of either name is the field). One that cannot be
    worked out is not there."""
    if not (when := w.get("when")):
        return True
    if rec is None:
        return False
    record = {"at_start": hub.at_start(rec), **schema._named_values(rt, rec), **rec}
    if "stage" not in rec and rt.field("stage") is None and "record.stage" in expr.paths(when):
        record["stage"] = hub.shown_stage(member, rec)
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
    for w in (w for t in sc.tabs for w in t.get("widgets", {}).values() if w["widget"] in KINDS and w["widget"] != "picture"):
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


def _read_text(source: str) -> dict | None:
    try:
        return remarks.raw(source)
    except remarks.TextError:
        return None


def _pictured(doc: dict | None) -> list[tuple[list, int, dict]]:
    """``(the tab's entries, the place in them, the entry)`` of each picture widget of a screen's text."""
    tabs = (doc or {}).get("tab")
    return [(t["fields"], i, x) for t in tabs if isinstance(t, dict) and isinstance(t.get("fields"), list)
            for i, x in enumerate(t["fields"]) if isinstance(x, dict) and x.get("widget") == "picture"] if isinstance(tabs, list) else []


def _version_said(x: dict) -> tuple[str, int | None] | None:
    """``(address, version)`` of the picture an entry names, or None where it names none that can be asked about."""
    ref, version = x.get("picture"), x.get("version")
    return (ref, version) if isinstance(ref, str) and (version is None or type(version) is int) else None


def _mark(hub, sid: str, x: dict) -> str:
    return pictures._mark(hub, f"screen:{sid}", x)


def told(hub, member: dict | None, sid: str, source: str) -> str:
    """The text of the screen ``sid``, of any version, as ``member`` is told it: a picture they may not open is there as one that is not
    open to them, with neither its address nor its version, as on a view (``pictures.told``). ``closed`` is a mark that tells nothing, by
    which the screen is kept with the picture still on it (:func:`kept`)."""
    if visibility._sees_all(member) or "picture" not in source:
        return source
    if (doc := _read_text(source)) is None:
        return ""
    shut = [(entries, i, x) for entries, i, x in _pictured(doc) if isinstance(x.get("picture"), str)
            and (member is None or (said := _version_said(x)) is None or not pictures.is_there(hub, member, *said))]
    for entries, i, x in shut:
        entries[i] = {"widget": "picture", "title": pictures.NOT_OPEN, "closed": _mark(hub, sid, x), **{k: x[k] for k in MOVED if k in x}}
    return remarks.dumps(doc) if shut else source


def rows_told(hub, member: dict | None, rows: list[dict]) -> list[dict]:
    """A screen's versions, each with its text as ``member`` is told it (:func:`told`)."""
    return [{**r, "source": told(hub, member, r["screen_id"], r["source"])} for r in rows]


def kept(hub, member: dict, sid: str, source: str) -> str:
    """The text of the screen ``sid`` as ``member`` sends it to be kept or proposed: each picture they were told of as not open
    (:func:`told`) back in its place. Raises where one of those is changed, or where they name a picture that they may not open and that
    is not on the screen already: in force, proposed or in a draft."""
    from .hub import Invalid
    if visibility._sees_all(member) or getattr(hub, "_upgrading", False) or not _pictured(doc := _read_text(source)):
        return source
    rows = [r for r in hub.definition_versions("screen", sid) if r["status"] != "retired"]
    first = lambda r: (r["status"] != "draft" or r["author"] != member["id"], r["status"] != "active")
    there, by_mark = set(), {}
    for row in sorted(rows, key=first):   # (their own draft, then the one in force: the text they were most likely given)
        marks = {}
        for _, _, x in _pictured(_read_text(row["source"])):
            if said := _version_said(x):
                there.add(said)
                marks.setdefault(_mark(hub, sid, x), []).append(x)
        by_mark = {**marks, **by_mark}
    problems, put_back = [], False
    for entries, i, x in _pictured(doc):
        if "closed" in x:
            mark = x["closed"]
            was = by_mark.get(mark) if isinstance(mark, str) else None
            if not was or {k: v for k, v in x.items() if k not in MOVED} != {"widget": "picture", "title": pictures.NOT_OPEN, "closed": mark}:
                problems.append(f"{pictures.NOT_OPEN} stays on its screen as it is: put it elsewhere on the page or take it off, and change "
                                "nothing else of it")
                continue
            held = was.pop(0) if len(was) > 1 else was[0]
            entries[i] = {**{k: v for k, v in held.items() if k not in MOVED}, **{k: x[k] for k in MOVED if k in x}}
            put_back = True
        elif (said := _version_said(x)) and said not in there and not pictures.is_there(hub, member, *said):
            problems.append(f"the picture widget: there is no picture {said[0]!r} that you may open")
    if problems:
        raise Invalid("the screen has problems", list(dict.fromkeys(problems)))
    return remarks.dumps(doc) if put_back else source
