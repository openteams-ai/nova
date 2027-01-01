"""What a specification comes to for each type of record, and so what one says that another does not (#774): what its page marks as unlike
Standard, and what a change of it does before anybody approves it.

:func:`comes_to` is the whole of it: for each thing a kind of specification decides (whether a space offers a type, which workflow a type
follows, which screen it has under a name, who is on a list), what holds by one that says ``said``. What is said in rows and what is left to
the usual are the same here when they come to the same, so two that read differently and do the same are alike.

Nothing here asks who is reading: a page names a workflow, a screen or a group only to who may open it (``nova/web/specification_lines.py``).
"""
from __future__ import annotations

from . import permission_lines, plain, schema, space_panel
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
    """The types a specification may say a workflow for, by label: they have states, and no record that owns one chooses its workflow;
    and there is a workflow about them, or they follow one."""
    kept = [hub.record_type(t) for t in hub.kept_in_spaces()]
    return [rt.id for rt in kept if not schema.scope_of(rt) and (rt.lifecycle and (usual_workflow(rt) or about(hub, rt.id))
            or any((wf.shape or {}).get("states") for wf in about(hub, rt.id)))]


def lost(hub, tid: str, was: str | None, now: str | None) -> list[str]:
    """What records of the type ``tid`` that follow the workflow ``now`` no longer have of what those that follow ``was`` have, each as a
    sentence. A workflow alone says what is in force, locked, put aside, approved and who edits where (``catalog.takes_states``), so whoever
    approves the choice of one is told what goes with it."""
    written = hub._written_type(tid)
    if written is None:
        return []

    def held(wid):
        wf = hub._active_workflow(wid) if wid else None
        rt = hub.type_following(written, wf) if wf is not None else hub.record_type(tid)
        asks = wf is not None and (any(s.kind == "gate" for s in wf.steps)
                                   or any(g.get("gate") == "signed" for edge in (wf.shape or {}).get("edges") or [] for g in edge.get("gates") or []))
        return rt, rt.lifecycle or {}, asks

    (old, a, asked), (new, b, asks) = held(was), held(now)
    if not now:
        return []
    one = schema.mid_sentence(written.label)
    out = []
    if old.marked("in_force") and not new.marked("in_force"):
        out.append(f"Nothing in this workflow is marked in force, so no {one} is ever in force here.")
    if old.marked("locked") and not new.marked("locked"):
        out.append(f"Nothing in this workflow is locked, so {schema.a_an(one)} can be edited in every state.")
    if old.marked("put_aside") and not new.marked("put_aside"):
        out.append(f"Nothing in this workflow puts a record aside, so no {one} is discarded here.")
    if asked and not asks:
        out.append(f"None of its moves asks for an approval, so no {one} is approved here.")
    if a.get("edit_by") and not b.get("edit_by"):
        out.append(f"No state says who writes {schema.a_an(one)}: whoever may edit one in the space does, wherever it is not locked.")
    if a.get("comment_by") and not b.get("comment_by"):
        out.append(f"No state opens {schema.a_an(one)}’s file for comments only.")
    gone = [g["meaning"] for g in new.signatures if g["states"] == [None]]
    out += [f"“{meaning}” is not signed here: the workflow has no state it is signed in." for meaning in gone]
    return out


def names(hub, rt) -> list[str]:
    """What a type may have a screen for: a new one, its page, a change, and each other name it has one under."""
    return [*SLOTS, *([schema.BESIDE] if _stands_beside(hub, rt) else []), *(n for n in hub.screen_names(rt) if n not in schema.OPS)]


def _stands_beside(hub, rt) -> bool:
    """Whether there is anything to say about what stands beside this type's pages: a specification gives it or a kind above it such
    a screen, or there is a screen of widgets only that it could be given."""
    kinds = (rt.id, *rt.ancestors, schema.ROOT)
    if any(g["action"] == schema.BESIDE and g["type"] in kinds for g in specs.screens_given(hub)):
        return True
    return any((sc := hub.screen(c["value"])) is not None and sc.of_type in kinds and all(t.get("widgets") and not t["fields"] for t in sc.tabs)
               for c in hub.kept_screens())


def comes_to(hub, kind: str, said: dict | None) -> dict:
    """What holds by a specification of ``kind`` that says ``said``, for each thing it decides. Of a record specification, beside the types
    it offers: ``("workflow", type)``, ``("screen", type, name)`` and :data:`PANEL`."""
    if kind == specs.RECORDS:
        out = dict.fromkeys(offered(hub, said), True)
        if specs.joined(hub):
            out.update({("workflow", t): w for t, w in comes_to(hub, specs.WORKFLOWS, said).items()})
            out.update({k if k == PANEL else ("screen", *k): v for k, v in comes_to(hub, specs.SCREENS, said).items()})
        return out
    if kind == specs.WORKFLOWS:
        given = {r["type"]: r.get("workflow") for r in rows(said, "workflows")}
        return {t: given.get(t) or usual_workflow(hub.record_type(t)) for t in dict.fromkeys([*followers(hub), *given])}
    if kind == specs.SCREENS:
        given = {(r["type"], r.get("action")): r.get("screen") for r in rows(said, "screens")}
        usual = {(t, n): rt.shared_screens.get(n) for t in hub.kept_in_spaces() if (rt := hub.record_type(t)) is not None for n in names(hub, rt)}
        return {**usual, **given, PANEL: tuple(space_panel.entries(space_panel.rows_of(said) or panel_usual(hub)))}
    of = permission_lines.by_type_of((said or {}).get("lines") or [])
    return {(rt.id, a): frozenset(permission_lines.on(of(rt), a, permission_lines.limited_by_editors(hub, rt.id)))
            for rt in permission_lines.in_spaces(hub) for a in permission_lines.ACTS}


def panel_usual(hub) -> list[dict]:
    """The rows of the left panel where a specification says nothing of it: Standard's."""
    return space_panel.rows_of(specs.says(hub, specs.default(hub, specs.kind_of(hub, specs.SCREENS)))) or [dict(r) for r in space_panel.STANDARD]


# ------------------------------------------------------------------------------------------------ one beside another
def unlike(hub, kind: str, was: dict | None, now: dict | None) -> set:
    """The things for which something else holds by ``now`` than by ``was``."""
    a, b = comes_to(hub, kind, was), comes_to(hub, kind, now)
    return {k for k in {**a, **b} if a.get(k) != b.get(k)}


def unlike_standard(hub, kind: str, said: dict | None) -> set:
    """The things for which something else holds than by Standard. None at all while Standard is not in force."""
    standard = specs.says(hub, f"{kind}/{specs.STANDARD}")
    if standard is None:
        return set()
    if kind == specs.SCREENS or kind == specs.RECORDS and specs.joined(hub):
        # a move's or a piece of work's screen that a specification leaves out is looked up in Standard (``specs.screen_of``)
        named = {(r["type"], r.get("action")) for r in rows(said, "screens")}
        said = {**(said or {}), "screens": [*rows(said, "screens"), *(r for r in rows(standard, "screens") if r.get("action") not in (*schema.OPS, schema.BESIDE)
                                                                     and (r["type"], r.get("action")) not in named)]}
    return unlike(hub, kind, standard, filled(hub, kind, said))


def filled(hub, kind: str, said: dict | None) -> dict | None:
    """``said`` with the lines of Standard about every type that hold where it says none (``specs.workflow_of``): another specification
    than Standard, as it comes to."""
    if not (kind == specs.WORKFLOWS or kind == specs.RECORDS and specs.joined(hub)):
        return said
    standard = specs.says(hub, plain.standard(hub)) or {}
    named = {r["type"] for r in rows(said, "workflows")}
    more = [r for r in rows(standard, "workflows") if r["type"] not in named and plain.every_type(hub, r.get("workflow"))
            and not plain.own_workflow(hub, r["type"])]
    return {**(said or {}), "workflows": [*rows(said, "workflows"), *more]} if more else said


# ------------------------------------------------------------------------------------------------ what a change does
def compared_with(hub, ref: str) -> tuple[dict | None, bool]:
    """What a change of the specification ``ref`` is held against, and whether that is itself: the version in force, else Standard, by which a
    space goes until it is given another. None: neither is in force."""
    now = specs.says(hub, ref)
    return (now, True) if now is not None else (specs.says(hub, f"{ref.partition('/')[0]}/{specs.STANDARD}"), False)


def steps(hub, kind: str, was: dict | None, now: dict | None) -> list[tuple]:
    """What a space would have otherwise by ``now`` than by ``was``, one part at a time: ``("out", types)`` and ``("in", types)`` it offers no
    more, and newly; ``("order", types)`` where only their order is another; ``("workflow", type, was, now)``; ``("screen", type, name, was,
    now)``; ``("panel", was, now)``, the sections of the left panel. Not of a permission specification (``permission_lines.compare``)."""
    a, b = comes_to(hub, kind, was), comes_to(hub, kind, now)
    if kind == specs.RECORDS:
        old, new = ([k for k in x if isinstance(k, str) and k != PANEL] for x in (a, b))
        out, more = [t for t in old if t not in new], [t for t in new if t not in old]
        stay = [t for t in old if t in new] != [t for t in new if t in old]
        got = [("out", out)] * bool(out) + [("in", more)] * bool(more) + [("order", new)] * stay
        return got + (steps(hub, specs.WORKFLOWS, was, now) + steps(hub, specs.SCREENS, was, now) if specs.joined(hub) else [])
    keys = [k for k in dict.fromkeys([*a, *b]) if a.get(k) != b.get(k)]
    if kind == specs.WORKFLOWS:
        return [("workflow", t, a.get(t), b.get(t)) for t in keys]
    return [("panel", a[PANEL], b[PANEL]) if k == PANEL else ("screen", *k, a.get(k), b.get(k)) for k in keys]
