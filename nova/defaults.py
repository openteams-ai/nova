"""Generated defaults: the views and screens every record type gets before anyone writes any.

The base organization brings no types. What it brings is these defaults, computed live from the types present (never
stored, so a module that adds a type has them the moment it is installed, and a retired type loses them), and any of
them is replaced by a definition of the same id, or by a view that says it is the default for the type::

    base-<type>-list      a table of a type's records, with a count (every concrete type)
    base-<type>-tree      the outline of a type with its own tree field (parent)
    base-<base>-tree      ONE outline of every kind under a core base that makes one tree of its types (the navigator)
    base-<type>-in-<own>  of one record of an owning type: the records it owns, as a tab on its page (a table, or an
                          outline when the type has a tree)

    base-space-<layout>-<space>  what is kept in one space, of any type, as a List, a Board and a Calendar: the first tabs of every
                          space's page (``space_views``; #554), each replaced by the space's own view of that id

A type is owned when it says ``owner`` (a type id, a list of them), or ``part_of``, or has a required reference field
named ``owner``; the reference field that points at the owner is the one the owner's records are found through
(``via``). A type with no ``[[screen]]`` gets a screen built from its fields (``screen``) once it has many of them.

The hook is small: ``Catalog.view`` asks ``view`` for an id it has no definition of, ``views_for`` and ``record_views``
add ``nav_views`` and ``owner_views``, and the forms ask ``screen``. Defaults reach the list of views, the tabs of a record's
page and the forms only where ``enabled`` says the organization stands on the base organization; asked for by id they
always work.
"""

from __future__ import annotations

import re
from dataclasses import replace

from . import schema
from . import views as viewmod
from .definition_records import is_definition_type
from .module_records import is_module_type
from .setup_space import is_setup_type
from .workflows import DefinitionError

PREFIX = "base-"
SCREEN_AFTER = 6   # a type with more editable fields than this, and no screen of its own, gets one of two tabs
FIRST_TAB = 5      # the fewest fields the first tab holds when few are required
SKIP_COLUMNS = ("markdown", "text", "object", "json", "table", "attachment", "list")


def slug(tid: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", tid.lower()).strip("-") or "type"


def _id(*parts: str) -> str:
    return PREFIX + "-".join(slug(p) for p in parts)


def enabled(catalog) -> bool:
    """Whether the organization stands on the base organization (so its defaults show in navigation, on record pages and
    in forms): the loader marks an overlay on ``base = "base"``."""
    pack = getattr(catalog, "pack", None)
    if pack is None:
        return False
    return bool(getattr(pack, "on_base", False))


# ---------------------------------------------------------------------------------------------------- owners
def _names(v) -> list[str]:
    if isinstance(v, str):
        return [v] if v else []
    if isinstance(v, dict):
        return _names(v.get("target") or v.get("types") or v.get("type") or v.get("id"))
    if isinstance(v, (list, tuple)):
        return [n for x in v for n in _names(x)]
    return []


def owners(catalog, rt) -> list[tuple[str, dict]]:
    """The owners of a type's records, each with the reference field that points at it: ``[(owner type, field)]``.
    Read from ``owner`` (when the type says it), from ``part_of`` and from a required reference called ``owner``; a
    type that is its own owner is reached through its tree field."""
    refs = [f for f in rt.fields if f["type"] == "reference" and not f.get("list") and "*" not in f["path"]
            and f.get("show", True) is not False]
    declared = _names(getattr(rt, "owner", None))
    part = rt.part_of or None
    if part:
        declared += [t for t in _names(part.get("target")) if t not in declared]
    if not declared:  # a required reference called "owner" says who owns the record without saying so
        f = next((f for f in refs if f["name"] == "owner" and f.get("required")), None)
        declared = _names(f["target"]) if f else []
    out = []
    for owner in declared:
        if owner == rt.id or owner in rt.ancestors:
            f = next((f for f in refs if rt.parent and f["path"] == rt.parent), None)
        else:
            f = next((f for f in refs if part and f["name"] == part["field"] and
                      any(catalog.is_a(owner, t) for t in f["target"])), None) or _field_to(catalog, refs, owner)
        if f is not None:
            out.append((owner, f))
    return out


def _field_to(catalog, refs: list[dict], owner: str) -> dict | None:
    pointing = [f for f in refs if any(catalog.is_a(owner, t) or catalog.is_a(t, owner) for t in f["target"])]
    pointing.sort(key=lambda f: (not f.get("required"), f["name"] not in ("owner", slug(owner).replace("-", "_"),
                                                                           owner.lower())))
    return pointing[0] if pointing else None


# ---------------------------------------------------------------------------------------------------- views
def _columns(rt) -> list:
    out = [f["name"] for f in schema.list_columns(rt) if f["type"] not in SKIP_COLUMNS]
    state = (rt.lifecycle or {}).get("field")
    if state and rt.field(state) and state not in out:
        out.insert(0, state)
    return out[:4]


def _make(catalog, doc: dict) -> viewmod.View | None:
    """A view from its document (written as the editor writes one, so it reads, checks and edits like any); None when
    it does not check against the types as they are (a default never breaks a page)."""
    try:
        v = viewmod.parse(viewmod.to_text(doc), catalog)
    except DefinitionError:
        return None
    return replace(v, generated=True)


def _list(catalog, rt) -> viewmod.View | None:
    cols = _columns(rt)
    return _make(catalog, {
        "id": _id(rt.id, "list"), "title": rt.plural or rt.label, "summary": rt.summary or "",
        "widget": [{"kind": "count", "title": f"{rt.plural or rt.label}", "type": rt.id},
                   {"kind": "table", "type": rt.id, "columns": [{"path": "title", "label": rt.label}] +
                    [{"path": c} for c in cols], "limit": 100}]})


def _tree(catalog, rt, base=None) -> viewmod.View | None:
    named = base or rt
    return _make(catalog, {
        "id": _id(named.id, "tree"), "title": f"{named.plural or named.label}, as a tree",
        "widget": [{"kind": "tree", "type": rt.id, "every_kind": base is not None, "columns": _columns(rt)[:2],
                    "limit": 500}]})


def _owned(catalog, rt, owner: str, f: dict) -> viewmod.View | None:
    tree = bool(rt.parent) or schema.tree_base(rt) is not None
    return _make(catalog, {
        "id": _id(rt.id, "in", owner), "title": rt.plural or rt.label, "of": owner,
        "widget": [{"kind": "tree" if tree else "table", "type": rt.id, "via": f["name"],
                    "columns": ([] if tree else [{"path": "title", "label": rt.label}]) +
                    [{"path": c} for c in _columns(rt) if c != f["name"]][:3], "limit": 500 if tree else 100}]})


def _declared(stored: list[viewmod.View]) -> set[str]:
    return {t for v in stored for t in (v.default_for or [])}


def generate(catalog, stored: list[viewmod.View] | None = None) -> dict[str, viewmod.View]:
    """Every default the organization's types give, by id, in the order of the types. Kept for as long as the types and
    the views stored are the ones it was worked out from. ``stored``: the views the organization has of its own."""
    rts = catalog.record_types()
    if stored is None:
        stored = [v for v in (catalog._def_get("view", i) for i in catalog._def_ids("view")) if v]
    key = ("defaults",)
    seen = (tuple(rts.values()), tuple(sorted((v.id, v.source) for v in stored)))
    kept = catalog._defs.get(key)
    if kept is not None and len(kept[0]) == len(seen[0]) and all(a is b for a, b in zip(kept[0], seen[0])) \
            and kept[1] == seen[1]:
        return kept[2]
    own, mine = {v.id for v in stored}, _declared(stored)
    out: dict[str, viewmod.View] = {}
    bases: set[str] = set()

    def add(v):
        if v is not None and v.id not in own and v.id not in out:
            out[v.id] = v
    for tid, rt in rts.items():
        if rt.abstract:
            continue
        # (the first two are listed with the team, the definitions and the modules with the setup, not among these; views on the Views page)
        if tid not in mine and not rt.is_a("Group") and not rt.is_a(schema.MEMBER_BASE) and not rt.is_a(schema.VIEW_BASE) \
                and not is_definition_type(rt) and not is_module_type(rt) and not is_setup_type(rt):
            add(_list(catalog, rt))
        base = schema.tree_base(rt)
        if base is not None:
            if base.id not in bases and base.id not in mine:
                bases.add(base.id)
                add(_tree(catalog, rt, base))
        elif rt.parent and tid not in mine:
            add(_tree(catalog, rt))
        for owner, f in owners(catalog, rt):
            if tid not in mine and not is_setup_type(catalog.record_type(owner)):   # (its page lists what it holds itself)
                add(_owned(catalog, rt, owner, f))
    catalog._defs[key] = (seen[0], seen[1], out)
    return out


def view(catalog, vid: str) -> viewmod.View | None:
    if at := layout_of(vid):
        space = next((f"{t}/{at[1]}" for t in catalog.space_types() if catalog.records.read(t, at[1]) is not None), None)
        return space_view(catalog, space, at[0]) if space else None
    return generate(catalog).get(vid) if vid.startswith(PREFIX) else None


# ---------------------------------------------------------------------------------------------------- the tabs every space has
LAYOUTS = {
    "list": ("List", {"kind": "table", "columns": ["title", "type", "state", "assignee", "due", "updated"], "limit": 50, "add": schema.ROOT}),
    "board": ("Board", {"kind": "board", "columns": ["title", "assignee", "due"], "add": schema.ROOT}),
    "calendar": ("Calendar", {"kind": "calendar", "date": "due", "empty": "Nothing is due then."})}
SPACE = PREFIX + "space-"


def layout_id(layout: str, space: str) -> str:
    return f"{SPACE}{layout}-{space.partition('/')[2]}"


def layout_of(vid: str) -> tuple[str, str] | None:
    """``(layout, the space's id)`` of the id of one of the tabs every space has; None for any other id."""
    layout, _, rid = vid[len(SPACE):].partition("-") if vid.startswith(SPACE) else ("", "", "")
    return (layout, rid) if layout in LAYOUTS and rid else None


def space_view(catalog, space: str, layout: str) -> viewmod.View | None:
    """One of the tabs every space has, as nobody has changed it."""
    key, vid = ("space view", space, layout), layout_id(layout, space)
    if key not in catalog._defs:
        title, widget = LAYOUTS[layout]
        text = viewmod.to_text({"id": vid, "title": title, "nav": False, "widget": [{**widget, "title": title, "type": schema.ROOT}]})
        try:
            v = viewmod.parse(catalog.as_in_space(text, space), catalog)
        except DefinitionError:   # (an id no view may have)
            v = None
        catalog._defs[key] = v and replace(v, generated=True, source=text, space=space)
    return catalog._defs[key]


def space_views(catalog, space: str) -> list[viewmod.View]:
    return [v for v in (space_view(catalog, space, layout) for layout in LAYOUTS) if v] if enabled(catalog) else []


def nav_views(catalog) -> list[viewmod.View]:
    """The defaults of the whole organization (a list of each type, the outline of each tree), when the organization stands on the
    base organization."""
    return [v for v in generate(catalog).values() if v.nav and not v.of] if enabled(catalog) else []


def owner_views(catalog, rtype: str) -> list[viewmod.View]:
    """The defaults of one record that are tabs on the page of a record of ``rtype``: what it owns."""
    if not enabled(catalog):
        return []
    return [v for v in generate(catalog).values() if v.of and catalog.is_a(rtype, v.of)]


# ---------------------------------------------------------------------------------------------------- screens
def screen(catalog, rt, fields: list[dict]) -> list[dict] | None:
    """The tabs of a form built from the fields of a type that has no screen of any name: what is required (or the first
    few) as Details, the rest as More. None while it has few fields, which the form shows as they are, and when the
    organization is not on the base organization. ``fields``: what the form edits, in order."""
    if rt.screen_names or not enabled(catalog):
        return None
    plain = [f for f in fields if not f.get("advanced")]
    if len(plain) <= SCREEN_AFTER:
        return None
    first = [f for f in plain if f.get("required")]
    for f in plain:
        if len(first) >= FIRST_TAB:
            break
        if f not in first:
            first.append(f)
    first = [f for f in plain if f in first]
    more = [f for f in plain if f not in first]
    return [{"label": "Details", "fields": [f["name"] for f in first]},
            *([{"label": "More", "fields": [f["name"] for f in more]}] if more else [])]
