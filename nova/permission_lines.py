"""What a permission specification says (#682): for each type of record, which groups may view, create, edit, move, comment on, delete
and limit its records. It is one of the specifications of ``nova/specifications.py``: a record that is shared by name and counts once it
is approved.

* **Lines** (the field ``lines``): each names the types it is about and, for each of :data:`ACTS`, the groups on that list, or, in one
  word, the list it goes by (``"comment": "view"``: whoever may view). Types share a line.
* **A type that no line names is closed:** nobody may do anything with its records, a policy owner no more than others
  (:data:`NOBODY`). A kind of a type follows the line of the nearest type above it that is named.
* **The lists themselves** are entries of the authorizer (``nova/authz.py``), as every list of groups is; a line says under which id
  (``lists``). They are asked there: ``PermissionsMixin.lists_for`` is where a type's line becomes the lists that hold.

**Standard** is Nova's own first one, for every space and for the records in none. It has a line for each access scheme, with the types that
name it, so it says what the record types and the access lists say, and Nova keeps it in step (:func:`keep_in_step`, at the end of every
change to a definition or a list, in its transaction): who may do what is changed as it was, on a type's Access tab, by a proposal that
a second policy owner approves. Nobody writes one by hand yet (:func:`problems`).

An organization from before it had one goes by its types' schemes until Standard is there. It is made whole or not at all, and only when
it gives the same lists for every type (:func:`_others_than_now`); until then everybody may do what they could, and policy owners are told
(``Hub.permissions_not_said``)."""
from __future__ import annotations

import logging

from . import approved
from .authz import SCHEME_RELATIONS

log = logging.getLogger(__name__)

TYPE = "PermissionSpecification"
SCHEME = "permission-specifications"   # who may read and write one: nobody, until there is a page for it
STANDARD = f"{TYPE}/standard"
ACTS = ("view", "create", "edit", "move", "comment", "delete", "limit")
NOBODY = "scheme:no lists"   # what holds for a type that is not named: no id of a scheme has a space in it, so nobody is ever on it
MADE = "What the organization's record types and access lists say: nobody may do more, or less, than before"
KEPT = "Kept in step with the organization's record types and access lists"

FIELDS = ({"name": "lines", "type": "json", "label": "Who may do what", "help": "a line for the types that share their lists; "
           "a type that is not named is closed to everybody"},)


def problems(hub, rec: dict) -> list[str]:
    """What is wrong with one that somebody writes: that they do."""
    return ["Nova keeps it in step with the access lists: who may do what is changed on the Access tab of a record type"]


# ------------------------------------------------------------------------------------------------ what holds
def named(hub) -> dict[str, str] | None:
    """Each type that Standard names, and the lists its line gives (as the lists name themselves). None: there is no Standard yet, so a type
    goes by its scheme; none named: what there is of it is not in force."""
    from . import specifications
    said = specifications.says(hub, STANDARD)
    if said is None:
        return None if hub.records.read(*STANDARD.split("/")) is None else {}
    return by_type(said["lines"])


def by_type(lines: list[dict]) -> dict[str, str]:
    return {t: f"scheme:{line['lists']}" for line in lines for t in line["types"]}


def others(hub) -> dict[str, dict[str, str]]:
    """The other specifications there are, by reference, each with the types it names and the lists it gives (none for one that is not in
    force: whoever goes by it goes by nobody's). Worked out once until a definition or a list changes, which putting one into force is
    (:func:`keep_in_step`)."""
    from . import specifications

    def work():   # (every one that ever was: a space whose own is gone goes by nobody's lists, not by Standard's)
        refs = [f"{TYPE}/{rid}" for rid in hub.db.record_versions.distinct("id", {"type": TYPE})]
        return {ref: _own(ref, (specifications.says(hub, ref) or {}).get("lines") or []) for ref in sorted(refs) if ref != STANDARD}
    return hub._worked_out(("permission specifications",), work)


def _own(ref: str, lines: list[dict]) -> dict[str, str]:
    return {t: f"scheme:{lists_id(ref, n)}" for n, line in enumerate(lines) for t in line["types"]}


def lists_id(ref: str, n: int) -> str:
    """The id under which the lists of the ``n``th line of a specification are kept with the authorizer, beside the access schemes'."""
    return f"{ref}/{n}"


def elsewhere(hub) -> dict[str, str]:
    """The spaces that follow another specification than Standard, each with it. Read once for a request, and not at all while there is no other."""
    from . import specifications
    refs = list(others(hub))
    if not refs:
        return {}
    rels = {t: f["rel"] for t in space_types(hub) if (f := specifications.fields_of(hub.record_type_for_reading(t)).get(TYPE))}
    return {r["from_ref"]: r["to_ref"] for r in hub.db.links.find({"to_ref": {"$in": refs}, "hand": {"$ne": True}}, fields=["from_ref", "to_ref", "rel"])
            if rels.get(r["from_ref"].partition("/")[0]) == r["rel"]}


def space_types(hub) -> frozenset[str]:
    """The types of space there are, and those there were: a space goes by its own specification also once its type is retired."""
    from .setup_space import is_setup_type
    return hub._worked_out(("types of space",), lambda: frozenset({
        *hub.space_types(), *(t for t, rt in hub.record_types_for_reading().items() if rt.space and not rt.abstract and not is_setup_type(rt))}))


def held(hub) -> frozenset[str]:
    """The types whose records can be in a space, at any depth, and the spaces themselves, by id: what a space's own specification holds for. Any
    other goes by Standard, wherever it is: a view of a space is seen by who sees the space, and its type's lists are the organization's."""
    def work():
        types, found = hub.record_types_for_reading(), set(space_types(hub))
        while more := {t for t, rt in types.items() if t not in found and rt.owner and any(types[s].is_a(x) for s in found if s in types for x in rt.owner["target"])}:
            found |= more
        return frozenset(found)
    return hub._worked_out(("held in spaces",), work)


def named_lists(hub) -> dict[str, tuple[str, dict]]:
    """The lists of every specification but Standard, by their id: which specification each is of, and its line."""
    from . import specifications
    return {lists_id(ref, n): (ref, line) for ref in others(hub)
            for n, line in enumerate((specifications.says(hub, ref) or {}).get("lines") or [])}


def line_for(named_: dict[str, str], rt) -> str:
    """The lists that hold for the records of ``rt``: those of the line that names it, or the nearest type above it; else nobody's."""
    return next((named_[t] for t in (rt.id, *rt.ancestors) if t in named_), NOBODY)


# ------------------------------------------------------------------------------------------------ Standard
def standard(hub) -> list[dict]:
    """The lines of Standard as the types and the lists are now: one for each scheme, with the types that name it and no kind that would follow
    the type above it anyway. Spaces have a line of their own: whoever may edit one may limit who is in it."""
    types, groups = hub.record_types_for_reading(), {rel: {} for rel in SCHEME_RELATIONS.values()}
    for obj, rel, sub in hub.authz.read():
        if rel in groups and obj.startswith("scheme:") and sub.startswith("group:"):
            groups[rel].setdefault(obj[7:], set()).add(sub[6:].partition("#")[0])
    spaces = space_types(hub)
    where = {t: (rt.data_class, t in spaces) for t, rt in types.items() if rt.data_class}
    lines: dict[tuple, list[str]] = {}
    for t, at in where.items():
        if at != next((where[a] for a in types[t].ancestors if a in where), None):
            lines.setdefault(at, []).append(t)
    return [{"types": sorted(ts), "lists": sid, **{a: sorted(groups[r].get(sid, ())) for a, r in SCHEME_RELATIONS.items()},
             "comment": "view", "limit": "edit" if space else []} for (sid, space), ts in sorted(lines.items())]


def _others_than_now(hub, lines: list[dict]) -> list[str]:
    """The types that ``lines`` would give other lists than they have now: with none, nobody may do more, or less, once they hold, for each
    type has the very lists it had, and so the same people on them.

    There are none, by how :func:`standard` makes them. A type under another has its scheme, or one of its own, and is read with that type as it
    is in force (``CatalogMixin._parent_read``), so what is above it is that type and what is above that one. So a type that is left out has the
    lists of the nearest one above it that has any, which is named, or was left out in the same way. It is looked at all the same, as this is
    who may do what: nothing is taken for granted here, and nothing stops for it."""
    named_ = by_type(lines)
    return sorted(t for t, rt in hub.record_types_for_reading().items() if line_for(named_, rt) != (f"scheme:{rt.data_class}" if rt.data_class else NOBODY))


def not_said(hub) -> list[str]:
    """The types for which Standard can't be made here, by their labels (:func:`keep_in_step`): none, once it is there."""
    if not hub.pack or hub.record_type(TYPE) is None or hub.records.read(*STANDARD.split("/")) is not None:
        return []
    return sorted(hub.record_types_for_reading()[t].label for t in _others_than_now(hub, standard(hub)))


def keep(hub, actor: dict | None = None) -> None:
    """The type of permission specifications and Standard, in every organization, in one transaction. When the hub opens, and after an
    install or an upgrade. Idempotent."""
    from . import specifications
    if not hub.pack:
        return
    kind, actor = specifications.KINDS[TYPE], approved.by_nova(actor)
    with hub._definitions_change():   # which ends by putting Standard in step
        if hub.setup_type() is None:
            hub._setup_space_ready(actor)
        approved.keep_types(hub, actor, [(TYPE, specifications.source_here(hub, kind, specifications.free_key(hub, kind)), {
            "id": SCHEME, "name": "Permission specifications", "description": "Who may do what with each type of record. Nova keeps them."})],
            lists=lambda scheme: ())


def keep_in_step(hub) -> None:
    """Standard says what the types and the lists say, at the end of a change to them and in its transaction. Nova writes it: what it says
    was approved where it was changed. A first one that would say anything else is not made, and that stops neither the change nor the start of
    Nova: a type goes on by its scheme, and it is tried again at the next change and the next start."""
    from . import specifications
    if not hub.pack or hub.record_type(TYPE) is None:
        return
    _keep_lists(hub)
    lines, said = standard(hub), specifications.says(hub, STANDARD)
    if said is not None and said["lines"] == lines:
        return
    if hub.records.read(*STANDARD.split("/")) is None:
        if other := _others_than_now(hub, lines):
            log.error("the permission specification %s was not made: it would not say who may do what as it is now, for %s", STANDARD, ", ".join(other))
            return
        approved.put(hub, [(TYPE, STANDARD.split("/")[1], {"name": "Standard", "about": MADE, "lines": lines})])
    else:
        approved.put_again(hub, STANDARD, {"lines": lines}, KEPT)
    hub._defs.pop(("permission lines",), None)
    if (now := hub.records.read(*STANDARD.split("/"))) is not None:   # (gone where another process has ended the upgrade this is part of: its end says so)
        hub.db.data_classes.update({"_id": SCHEME}, {"$set": {"in_step": now["meta"]["versionId"]}})   # (another process reads it anew)


def _keep_lists(hub) -> None:
    """The lists of every other specification are, with the authorizer, what its lines say now: where who is on one is asked. Those of a line
    that is no longer there are taken away."""
    hub._defs.pop(("permission specifications",), None)
    if not others(hub):
        return
    want = {(f"scheme:{sid}", rel, f"group:{g}#member") for sid, (_, line) in named_lists(hub).items()
            for a, rel in SCHEME_RELATIONS.items() for g in line[a]}
    have = {tuple(t) for t in hub.authz.read() if t[0].startswith(f"scheme:{TYPE}/")}
    if want != have:
        hub.authz.delete(sorted(have - want))
        hub.authz.write(sorted(want - have))
        hub._defs.pop(("exit takers",), None)   # (the Move lists among them: ``Hub._taker_lists``)
