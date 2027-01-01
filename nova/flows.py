"""Whether what a record says may be carried into another: **everybody who may read the target may also read the source** (#770).

This is the one place that compares who may read two things. It is asked at an action's approval, of the permission specifications in force
(:func:`between`), and at every write, of the records themselves (:func:`lets`). It compares what the lists say, groups, named people and
everyone, never who is in a group today.

Who may read something is written as **clauses**: a reader has to be named by at least one name of every clause (``g:<group>``, ``p:<person>``).
No clause: everyone. An empty clause: nobody. The target's readers are a subset of the source's where each clause of the source has a clause of
the target inside it. Every way to read is counted on the target's side and only the certain ones on the source's side; what cannot be told is
``None``, and nothing is carried into or out of that. The organization's key opens a list of the source as it opens one of the target, and no
limit, so it changes nothing here."""
from __future__ import annotations

import contextlib
import functools

from . import field_lines, field_schemes, limits, permission_lines, schema
from .authz import IMPLIED

EVERYONE = "g:everyone"
NOBODY = frozenset({frozenset()})
EVERY = frozenset()   # no clause


def within(target, source) -> bool:
    """Whether every reader of ``target`` reads ``source`` too. ``None``: it cannot be told, so no."""
    return target is not None and source is not None and all(any(t <= s for t in target) for s in source)


def _named(subject: str) -> str:
    kind, _, rest = subject.partition(":")
    return f"g:{rest.partition('#')[0]}" if kind == "group" else f"p:{rest}"


def _clause(names) -> frozenset | None:
    names = frozenset(names)
    return None if EVERYONE in names else names   # (a clause everyone is named by says nothing)


def _on(hub, obj: str, certain: bool) -> frozenset | None:
    """Who is on the View list ``obj``. ``certain``: without the groups no definition offers any more, which let nobody in now."""
    names = {_named(sub) for relation in ("viewer", *IMPLIED[("scheme", "viewer")]) for _, _, sub in hub.authz.read(obj=obj, relation=relation)}
    if certain:
        names -= {f"g:{r}" for r in hub.undefined_role_ids()}
    return _clause(names)


def readers(hub, rt, spec: str, fields=(), on=(), *, certain: bool = False):
    """The clauses of who may read a record of ``rt`` under the specification ``spec``, and of it the ``fields`` named, under the limits ``on``
    (each ``{"people", "groups"}``)."""
    if rt is None or rt.id == hub.view_type():   # (a view goes by its space's rules, which are no list)
        return None
    listed = [hub.lists_in(rt, spec)]
    if listed[0] == permission_lines.OWNERS:
        return None
    for name in fields:
        if (f := rt.field(name)) is None:
            continue
        if (own := rt.field_class(f)) != rt.scheme and name not in field_schemes.moved(hub, rt):
            listed += hub.class_lists(own, under=spec)
        listed += field_lines.view_lists(hub, spec, rt, name)
    out = {_on(hub, obj, certain) for obj in listed}
    for limit in on:
        groups = set(limit["groups"]) - (hub.undefined_role_ids() if certain else set())
        out.add(_clause({*(f"p:{p}" for p in limit["people"]), *(f"g:{g}" for g in groups)}))
    return frozenset(out - {None})


def of_record(hub, ref: str, fields=(), *, certain: bool = False, held=(), then: str | None = None):
    """:func:`readers` of a record as it is kept now: its space's specification and every limit that holds for it. ``held``: records
    whose limits held when it was read, which count as they stand now; ``then``: the specification it followed then. Both only narrow."""
    rows = hub.db.records.get_many(sorted({*limits.holding(hub, ref), *held}))
    on = [kept[limits.SEE] for r in rows if r and (kept := r.get("limits") or {}).get(limits.SEE)]
    rt, now = hub.record_type(ref.partition("/")[0]), hub.reach(None).follows(ref)
    each = [readers(hub, rt, spec, fields, on, certain=certain) for spec in dict.fromkeys([now, then or now])]
    return None if None in each else frozenset().union(*each)


def lets(hub, sources: dict, target: str, fields=(), *, held=(), then=None) -> bool:
    """Whether what was read of ``sources`` (``{ref: field names}``; ``None``: any field of it) may be written on the record ``target``, in
    ``fields`` (none named: in what everybody who opens the record reads). ``held`` and ``then`` (``{ref: specification}``): what held when
    they were read (:func:`of_record`)."""
    targets = [of_record(hub, target, [n]) for n in fields] or [of_record(hub, target)]
    for ref, names in sources.items():
        rt, rec = hub.record_type(ref.partition("/")[0]), hub.records.read(*ref.split("/", 1))
        # what is kept from somebody for a reason that is no list or limit goes nowhere else
        if rt is None or rec is None or hub.restrictions.restricted(rec) or hub.in_force_rows([rec]):
            return False
        source = of_record(hub, ref, [f["name"] for f in rt.fields] if names is None else sorted(names), certain=True,
                           held=held, then=(then or {}).get(ref))
        if not all(within(t, source) for t in targets):
            return False
    return True


def places(hub, rt) -> list[str]:
    """The specifications in force that a record of ``rt`` may stand under."""
    elsewhere = sorted(set(permission_lines.elsewhere(hub).values())) if rt.id in permission_lines.held(hub) else []
    return list(dict.fromkeys([permission_lines.usual_for(hub, rt.id), *elsewhere]))


def between(hub, source, names, target, into=(), *, one_record: bool = False) -> bool:
    """Whether by the specifications alone the fields ``names`` of the type ``source`` may go into the fields ``into`` of the type ``target``,
    wherever each may stand. The limits on a record are asked at the write. ``one_record``: what is read and what is written are of one
    record, which stands in one place, as the write asks it (:func:`lets`): only its fields can then have other readers."""
    if source.abstract or target.abstract:   # (a base type has no records: the definition is refused for it)
        return False
    return all(within(readers(hub, target, there, into), readers(hub, source, here, names, certain=True))
               for here in places(hub, source) for there in ([here] if one_record else places(hub, target)))


def closer(hub, source, names, target, into=()) -> bool:
    """Whether the lines of some specification keep the fields ``names`` of the type ``source`` from somebody who may read the fields ``into``
    of the type ``target``. The name of an access class does not say it: a type under another has its class, and a line of its own may
    give it other lists. Asked where some specification in force gives the two other lists."""
    if source.id == target.id or source.abstract or target.abstract:
        return False
    same = all(hub.lists_in(source, here) == hub.lists_in(target, there) for here in places(hub, source) for there in places(hub, target))
    return not same and not between(hub, source, names, target, into)


def given_nobody(hub, rt) -> bool:
    """Whether no permission specification in force names the type, or one above it: who may read its records is not said yet."""
    if not permission_lines.written(hub):
        return False
    said = [permission_lines.named(hub) or {}, *permission_lines.others(hub).values()]
    return all(permission_lines.line_for(x, rt) == permission_lines.NOBODY for x in said)


def not_said(source, target) -> str:
    """The same of a flow from a type that nobody is given yet (:func:`given_nobody`)."""
    return (f"What {schema.mid_sentence(source.plural)} say goes into {schema.mid_sentence(target.plural)}. Who may see "
            f"{schema.mid_sentence(source.plural)} isn't said yet: this is asked again at each write")


def _by_lines(hub, rt, ref: str, lines: list[dict], fields, *, certain: bool = False):
    """:func:`readers` by the lines ``lines`` of a specification ``ref`` that is not in force yet, which holds for ``rt``."""
    gone = hub.undefined_role_ids() if certain else set()
    clause = lambda groups: _clause(f"g:{g}" for g in set(groups) - gone)   # noqa: E731
    out = {clause(permission_lines.on(permission_lines.by_type_of(lines)(rt), "view"))}
    for name in fields:
        if (f := rt.field(name)) is None:
            continue
        if (own := rt.field_class(f)) != rt.scheme and name not in field_schemes.moved(hub, rt):
            out |= {_on(hub, obj, certain) for obj in hub.class_lists(own, under=permission_lines.STANDARD)}
        for line in lines:
            out |= {clause(said[name]["view"]) for t, said in (line.get("fields") or {}).items() if rt.is_a(t) and "view" in said.get(name, {})}
    return frozenset(out - {None})


def stopped_by(hub, ref: str, lines: list[dict]) -> list[tuple]:
    """The copies of the actions in force that would be refused at the write once the specification ``ref`` says ``lines``, as
    ``(action id, its title, source type, target type)``: those that may be written now, and those approved while who may see the source
    was not said (:func:`given_nobody`). Where ``lines`` name a type, ``ref`` holds for it; else what holds now."""
    from . import actions
    named_, out = permission_lines.by_type_of(lines), {}

    def of(rt, fields, where, certain=False):
        if where is None:
            return _by_lines(hub, rt, ref, lines, fields, certain=certain)
        return readers(hub, rt, where, fields, certain=certain)
    for aid in hub.db.action_versions.distinct("action_id", {"status": "active"}):
        a, _ = hub.action(aid)
        if (rt := hub.record_type(a.record)) is None:
            continue
        for source, name, target, into, one in actions.flow_pairs(hub, a, rt):
            if source is None or target is None or source.abstract or target.abstract or named_(source) is None and named_(target) is None:
                continue
            fields = [name] if name else []
            if not (given_nobody(hub, source) or between(hub, source, fields, target, into, one_record=one)):
                continue   # (refused as things are)
            here = [None] if named_(source) is not None else places(hub, source)
            if not all(within(of(target, into, there), of(source, fields, at, True)) for at in here
                       for there in ([at] if one else [None] if named_(target) is not None else places(hub, target))):
                out[aid, source.id, target.id] = (aid, a.title, source, target)
    return list(out.values())


def in_words(source, target) -> str:
    """One flow, as its approver reads it."""
    return (f"What {schema.mid_sentence(source.plural)} say goes into {schema.mid_sentence(target.plural)}. Everybody who may open "
            f"{schema.a_an(schema.mid_sentence(target.label))} may open the {schema.mid_sentence(source.label)} too: asked again at each write, "
            f"of the records themselves")


# ------------------------------------------------------------------ a change to who may read what
def held(hub) -> dict:
    """``{action id: (its title, the flows of it that hold now)}`` for each own action in force."""
    from . import actions
    out = {}
    for aid in hub.db.action_versions.distinct("action_id", {"status": "active"}):
        a, _ = hub.action(aid)
        if (rt := hub.record_type(a.record)) is None:
            continue
        out[aid] = (a.title, {(s.id, name, t.id, into, one): (s, t) for s, name, t, into, one in actions.flow_pairs(hub, a, rt)
                              if between(hub, s, [name] if name else [], t, into, one_record=one)})
    return out


@contextlib.contextmanager
def watched(hub, actor: dict, cause: int | None = None):
    """Around a change to who may read what: whoever approved it is told once which actions it stops, of those they may open. What was
    written stays; the next write is refused."""
    before = held(hub)
    yield
    if not before:
        return
    hub._request_forgets()
    said, where = [], ""
    for aid, (title, now) in held(hub).items():
        lost = [pair for ids, pair in before.get(aid, ("", {}))[1].items() if ids not in now]
        ref = hub.definition_ref("action", aid)
        if not lost or ref is None or not hub.may(hub.member(actor["id"]), "view", ref):
            continue
        where = where or f"/actions/{aid}"
        said += dict.fromkeys(f"{title} would no longer be let to carry what {schema.mid_sentence(s.plural)} say into "
                              f"{schema.mid_sentence(t.plural)}. " for s, t in lost)
    if said:
        hub._tell_approvers(actor, cause, set(), "Some actions would be refused now", [*said, "What was written stays."],
                            where, to=[hub.member(actor["id"])], asker_too=True)


def watching(apply):
    """:func:`watched`, around ``apply(hub, actor, row)``."""
    @functools.wraps(apply)
    def made(hub, actor: dict, row: dict):
        with watched(hub, actor):
            return apply(hub, actor, row)
    return made
