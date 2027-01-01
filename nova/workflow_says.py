"""What a workflow says of record types, which a type's text said itself before (#783):

* ``"only_makes": {"<Type>": "<words>"}``: nobody makes such a record but this workflow, and the words tell a person who
  would (a type's ``made_by``);
* ``"stands_in": {"<Type>": "<workflow>"}``: this workflow runs for such records in place of that one, which starts on an
  event of a type above it (a type's ``instead_of``).

A kind of the type goes with it. A type's text may still say either, and is read as it did.

A type that let one go in a module's version goes on with it while no version of the named workflow ever in force has said
it: an organization's own version of the workflow keeps what the type said until one it approves says it."""

from __future__ import annotations

import copy

from . import remarks, schema
from .store import DESC
from .workflows import DefinitionError


def _said_in(row: dict, key: str) -> dict:
    """The ``key`` of a stored version of a workflow."""
    try:
        said = remarks.loads(row.get("source") or "").get(key)
    except (remarks.TextError, AttributeError):
        return {}
    return said if isinstance(said, dict) else {}


def _rows(hub) -> list[dict]:
    return hub._worked_out(("workflow says", "rows"), lambda: list(hub.db.workflow_versions.find(
        {"status": {"$in": ["active", "retired"]}}, fields=["workflow_id", "version", "status", "source"])))


def _said_by(rows) -> tuple[dict, frozenset]:
    read, ever = {}, set()
    for row in rows:
        wid, said = row["workflow_id"], _said_in(row, "only_makes")
        ever |= {(wid, t) for t in said}
        rank = (row["status"] == "active", row["version"])
        if wid not in read or rank > read[wid][0]:
            read[wid] = (rank, said)
    now = {}
    for wid, (_, said) in sorted(read.items(), key=lambda x: (x[1][0][0], x[0])):   # (one in force over one that was)
        now.update({t: {"workflow": wid, "says": str(words)} for t, words in said.items()})
    return now, frozenset(ever)


def _only_makes(hub) -> tuple[dict, frozenset]:
    """``({type id: {"workflow", "says"}}, {(workflow id, type id) ever said})``. Of each workflow the version in force says it;
    of one that was retired, its last, so that taking the workflow away lets nobody make by hand what only it made."""
    return hub._worked_out(("only makes",), lambda: _said_by(_rows(hub)))


def _stands_in(hub) -> tuple[dict, frozenset]:
    """``({type id: {the workflow that gives way: the one in its place}}, {(workflow id, type id, gives way) ever said})``, by the
    versions in force: a workflow that is not runs in the place of none."""
    def work():
        now, ever = {}, set()
        for row in sorted(_rows(hub), key=lambda r: r["workflow_id"]):
            wid, said = row["workflow_id"], _said_in(row, "stands_in")
            ever |= {(wid, t, str(old)) for t, old in said.items()}
            if row["status"] == "active":
                for t, old in said.items():
                    now.setdefault(t, {})[str(old)] = wid
        return now, frozenset(ever)
    return hub._worked_out(("stands in",), work)


def _former(hub, tid: str, key: str) -> dict | None:
    """The ``key`` that a module's version of the type ``tid`` let go, or None."""
    from .hub import Invalid

    def work():
        after = None
        for row in hub.db.type_versions.find({"type_id": tid, "status": {"$in": ["active", "retired"]}}, sort=[("version", DESC)]):
            try:
                hub._require_sealed("type", row)
                said = remarks.loads(row["source"]).get(key)
            except (DefinitionError, remarks.TextError, Invalid):
                return None
            if said:
                return said if after is not None and after.get("module") and isinstance(said, dict) else None
            after = row
        return None
    return hub._worked_out(("former", key, tid), work)


def _chain(rt) -> list[str]:
    """The type and those above it that an organization keeps, nearest first."""
    return [t for t in (rt.id, *rt.ancestors) if t not in schema.bases()]


def _made_by(hub, rt) -> dict | None:
    """``{"workflow", "says"[, "lent"]}`` for a type whose text says nothing of who makes its records, or None."""
    now, ever = _only_makes(hub)
    chain = _chain(rt)
    if said := next((now[t] for t in chain if t in now), None):
        return said
    for tid in chain:
        if (was := _former(hub, tid, "made_by")) and not any((was["workflow"], t) in ever for t in chain):
            return {"workflow": was["workflow"], "says": was["says"], "lent": True}
    return None


def _in_place(hub, rt) -> tuple[dict, dict, tuple]:
    """``(instead_of, says_instead_of, those a workflow alone says)`` of ``rt`` with what workflows say, and what a module's
    version let go. Of two that say it, the nearer the type the better, and a type's own text the best."""
    now, ever = _stands_in(hub)
    chain = _chain(rt)
    instead, own, alone = dict(rt.instead_of), dict(rt.says_instead_of), set()
    for tid in reversed(chain):
        was = _former(hub, tid, "instead_of") or {}
        lent = {old: new for old, new in was.items() if not any((new, t, old) in ever for t in chain)}
        for old, new in {**lent, **now.get(tid, {})}.items():
            if old in rt.says_instead_of:
                continue
            instead[old] = new
            if tid == rt.id:
                own[old] = new
                if old in now.get(tid, {}):
                    alone.add(old)
    return instead, own, tuple(sorted(alone))


def with_it(hub, rt: schema.RecordType) -> schema.RecordType:
    """``rt`` with what workflows say of it."""
    said = None if rt.made_by else _made_by(hub, rt)
    instead, own, alone = _in_place(hub, rt)
    if not said and (instead, own) == (rt.instead_of, rt.says_instead_of):
        return rt

    def work():
        out = copy.copy(rt)
        out.made_by = said or rt.made_by
        out.instead_of, out.says_instead_of, out.stands_by_workflow = instead, own, alone
        return rt, out   # (the type it was made from is kept beside it: its id is never another's)
    return hub._worked_out(("workflow says of", id(rt), repr((said, instead, own, alone))), work)[1]


def problems(hub, wf, before=None) -> list[str]:
    """Why a workflow cannot say what its ``only_makes`` and ``stands_in`` say. ``before``: the version in force, at an
    approval: only what this one newly says is asked, so nothing in force is refused."""
    old_makes, old_stands = (before.only_makes, before.stands_in) if before is not None else ({}, {})
    return (_only_makes_problems(hub, wf, [t for t in wf.only_makes if t not in old_makes])
            + _stands_in_problems(hub, wf, {t: o for t, o in wf.stands_in.items() if old_stands.get(t) != o}))


def told(hub, old, new) -> list[str]:
    """What approving ``new`` in place of ``old`` (the version in force, or None) does to who makes records by hand, for the
    approver to read."""
    was, says = old.only_makes if old is not None else {}, new.only_makes
    changed = [t for t in says if t not in was] + [t for t in was if t not in says]
    if not changed:
        return []
    rows = _rows(hub)
    others = _said_by(r for r in rows if r["workflow_id"] != new.id)[0]
    gone = {t for r in rows if r["workflow_id"] == new.id and r["status"] == "retired" for t in _said_in(r, "only_makes")}
    ever = {t for r in rows if r["workflow_id"] != new.id for t in _said_in(r, "only_makes")} | gone | set(was)
    added, freed = [], []
    for rt in sorted(hub.record_types().values(), key=lambda r: (r.id not in changed, r.id)):
        chain = _chain(rt)
        if rt.abstract or not set(chain) & set(changed):
            continue
        elsewise = bool(rt.doc.get("made_by")) or any(t in others for t in chain)
        before = elsewise or any(t in was for t in chain) or (
            not ever & set(chain) and any(_former(hub, t, "made_by") for t in chain))
        after = elsewise or any(t in says for t in chain) or (before and not any(t in was for t in chain))
        name = schema.mid_sentence(rt.plural)
        if after and not before:
            added.append(name)
        elif before and not after:
            freed.append(name)
    return ([f"Nobody makes {n} by hand any more: only this workflow does." for n in dict.fromkeys(added)]
            + [f"People may make {n} by hand again." for n in dict.fromkeys(freed)])


def _only_makes_problems(hub, wf, said) -> list[str]:
    out = []
    now = _only_makes(hub)[0]
    for tid in said:
        rt = hub.record_type(tid)
        if rt is None:
            out.append(f"only_makes: there is no record type {tid!r}")
            continue
        other = (rt.made_by or {}).get("workflow") if not (rt.made_by or {}).get("lent") else None
        other = now.get(tid, {}).get("workflow") or other
        if other and other != wf.id and hub._active_workflow(other) is not None:
            out.append(f"only_makes: the {other} workflow already says that only it makes {schema.mid_sentence(rt.plural)}")
        if rt.keep:
            out.append(f"only_makes: {tid}: its text keeps an agent's answer as a record (keep), which is made by hand")
    return out


def _stands_in_problems(hub, wf, said) -> list[str]:
    out = []
    now = _stands_in(hub)[0]
    for tid, old in said.items():
        rt = hub.record_type(tid)
        if rt is None:
            out.append(f"stands_in: there is no record type {tid!r}")
            continue
        other = now.get(tid, {}).get(old) or (rt.says_instead_of.get(old) if old not in rt.stands_by_workflow else None)
        if other and other != wf.id and hub._active_workflow(other) is not None:
            out.append(f"stands_in: the {other} workflow already runs in place of {old} for {schema.mid_sentence(rt.plural)}")
        elif old == wf.id:
            out.append(f"stands_in: {old!r} cannot run in place of itself")
        elif not rt.ancestors:
            out.append(f"stands_in: {tid} extends no type, so no workflow of another type starts for its records")
        else:
            out += [f"stands_in: {p}" for p in hub.in_place_problems(rt, old, wf)]
    return out
