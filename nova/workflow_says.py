"""What a workflow says of record types, which a type's text said itself before (#783):

* ``"only_makes": {"<Type>": "<words>"}``: nobody makes such a record but this workflow, and the words tell a person who
  would (a type's ``made_by``);
* ``"stands_in": {"<Type>": "<workflow>"}``: this workflow runs for such records in place of that one, which starts on an
  event of a type above it (a type's ``instead_of``);
* ``"change_kind_by": {"<Type>": {"fields": [...], "roles": [...]}}``: only they change such a record's kind (a type's
  ``change_kind_by``). It only narrows: who may not write the record changes no kind, whoever is named.

A kind of the type goes with it. A type's text may still say any of them, and is read as it did.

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


def rows(hub) -> list[dict]:
    """Every version of a workflow that is or was in force, as far as what it says of types goes."""
    return hub._worked_out(("workflow says", "rows"), lambda: list(hub.db.workflow_versions.find(
        {"status": {"$in": ["active", "retired"]}}, fields=["workflow_id", "version", "status", "source"])))


def _said_by(rows, key: str) -> tuple[dict, frozenset]:
    """For a key said once of a type: ``({type id: (workflow id, what it says)}, {(workflow id, type id) ever said})``. Of each
    workflow the version in force says it; of one that was retired, its last, so that taking the workflow away lets nobody do
    what it kept them from."""
    read, ever = {}, set()
    for row in rows:
        wid, said = row["workflow_id"], _said_in(row, key)
        ever |= {(wid, t) for t in said}
        rank = (row["status"] == "active", row["version"])
        if wid not in read or rank > read[wid][0]:
            read[wid] = (rank, said)
    now = {}
    for wid, (_, said) in sorted(read.items(), key=lambda x: (x[1][0][0], x[0])):   # (one in force over one that was)
        now.update({t: (wid, what) for t, what in said.items()})
    return now, frozenset(ever)


def _by_type(hub, key: str) -> tuple[dict, frozenset]:
    return hub._worked_out(("workflows say", key), lambda: _said_by(rows(hub), key))


def _stands_in(hub) -> tuple[dict, frozenset]:
    """``({type id: {the workflow that gives way: the one in its place}}, {(workflow id, type id, gives way) ever said})``, by the
    versions in force: a workflow that is not runs in the place of none."""
    def work():
        now, ever = {}, set()
        for row in sorted(rows(hub), key=lambda r: r["workflow_id"]):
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
    now, ever = _by_type(hub, "only_makes")
    chain = _chain(rt)
    if tid := next((t for t in chain if t in now), None):
        return {"workflow": now[tid][0], "says": str(now[tid][1])}
    for tid in chain:
        if (was := _former(hub, tid, "made_by")) and not any((was["workflow"], t) in ever for t in chain):
            return {"workflow": was["workflow"], "says": was["says"], "lent": True}
    return None


def _keepers(rt, said: dict) -> dict:
    """What a workflow says of who changes a kind, as a type holds it. A field the type has no longer names nobody: the groups
    still hold, and where there are none, nobody is let through."""
    out = copy.copy(rt)
    out.change_kind_by = None
    schema._check_change_kind_by(out, said)
    return out.change_kind_by or {"fields": [], "roles": list(said.get("roles") or [])}


def _kind_keepers(hub, rt) -> dict | None:
    """``change_kind_by`` for a type whose text says nothing of who changes a record's kind, or None."""
    now, ever = _by_type(hub, "change_kind_by")
    chain = _chain(rt)
    said = next((now[t][1] for t in chain if t in now), None)
    if said is None and not any(t in chain for _, t in ever):   # no workflow has said it yet: what a module's version let go
        said = next((was for t in chain if (was := _former(hub, t, "change_kind_by"))), None)
    return None if said is None else _keepers(rt, said)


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
    keepers = None if rt.change_kind_by else _kind_keepers(hub, rt)
    instead, own, alone = _in_place(hub, rt)
    if not said and not keepers and (instead, own) == (rt.instead_of, rt.says_instead_of):
        return rt

    def work():
        out = copy.copy(rt)
        out.made_by = said or rt.made_by
        out.change_kind_by = keepers or rt.change_kind_by
        out.instead_of, out.says_instead_of, out.stands_by_workflow = instead, own, alone
        return rt, out   # (the type it was made from is kept beside it: its id is never another's)
    return hub._worked_out(("workflow says of", id(rt), repr((said, keepers, instead, own, alone))), work)[1]


def problems(hub, wf, before=None) -> list[str]:
    """Why a workflow cannot say what its ``only_makes``, ``stands_in`` and ``change_kind_by`` say. ``before``: the version in force, at an
    approval: only what this one newly says is asked, so nothing in force is refused."""
    old_makes, old_stands, old_kinds = (before.only_makes, before.stands_in, before.change_kind_by) if before is not None \
        else ({}, {}, {})
    return (_only_makes_problems(hub, wf, [t for t in wf.only_makes if t not in old_makes])
            + _stands_in_problems(hub, wf, {t: o for t, o in wf.stands_in.items() if old_stands.get(t) != o})
            + _kind_problems(hub, wf, {t: v for t, v in wf.change_kind_by.items() if old_kinds.get(t) != v}))


def told(hub, old, new) -> list[str]:
    """What approving ``new`` in place of ``old`` (the version in force, or None) does to what people may do, for the
    approver to read: who makes records by hand, and who changes their kind."""
    return _told_makes(hub, old, new) + _told_kinds(hub, old, new)


def _telling(hub, new, key: str):
    """For what an approver reads of ``key``: ``(said before, ever said before, said by the others now)``. "Before" is what was
    in force before this version, and before any that is proposed with it (``Hub._as_if_in_force``), so that a set which only
    moves a line from one workflow to another says nothing."""
    now = rows(hub)
    was = getattr(hub.__dict__.get("_trial"), "said", None) or now
    said, ever = _said_by(was, key)
    return said, {t for _, t in ever}, _said_by((r for r in now if r["workflow_id"] != new.id), key)[0]


def _told_kinds(hub, old, new) -> list[str]:
    was, says = old.change_kind_by if old is not None else {}, new.change_kind_by
    changed = [t for t in {**was, **says} if was.get(t) != says.get(t)]
    if not changed:
        return []
    said, ever, others = _telling(hub, new, "change_kind_by")
    out = []
    for rt in sorted(hub.record_types().values(), key=lambda r: (r.id not in changed, r.id)):
        chain = _chain(rt)
        if rt.abstract or not set(chain) & set(changed) or rt.doc.get("change_kind_by"):
            continue
        before = next((said[t][1] for t in chain if t in said), None)
        lent = None
        if before is None and not ever & set(chain):
            lent = before = next((got for t in chain if (got := _former(hub, t, "change_kind_by"))), None)
        after = next((says[t] for t in chain if t in says), next((others[t][1] for t in chain if t in others), None))
        if after is None and not set(chain) & set(was):
            after = lent
        before, after = (None if x is None else _keepers(rt, x) for x in (before, after))
        if before == after:
            continue
        name = schema.mid_sentence(rt.plural)
        if after is None:
            out.append(f"Whoever may write {name} and the other kind may change their kind again.")
        else:
            who = [rt.field(n)["label"].lower() for n in after["fields"]] + [f"{hub.group_words(r)} group" for r in after["roles"]]
            out.append(f"Only the {' or the '.join(who)} may change the kind of {name}.")
    return list(dict.fromkeys(out))


def _told_makes(hub, old, new) -> list[str]:
    was, says = old.only_makes if old is not None else {}, new.only_makes
    changed = [t for t in says if t not in was] + [t for t in was if t not in says]
    if not changed:
        return []
    said, ever, others = _telling(hub, new, "only_makes")
    added, freed = [], []
    for rt in sorted(hub.record_types().values(), key=lambda r: (r.id not in changed, r.id)):
        chain = _chain(rt)
        if rt.abstract or not set(chain) & set(changed) or rt.doc.get("made_by"):
            continue
        lent = not ever & set(chain) and any(_former(hub, t, "made_by") for t in chain)
        before = lent or any(t in said for t in chain)
        after = any(t in says or t in others for t in chain) or (lent and not set(chain) & set(was))
        name = schema.mid_sentence(rt.plural)
        if after and not before:
            added.append(name)
        elif before and not after:
            freed.append(name)
    return ([f"Nobody makes {n} by hand any more: only this workflow does." for n in dict.fromkeys(added)]
            + [f"People may make {n} by hand again." for n in dict.fromkeys(freed)])


def _kind_problems(hub, wf, says) -> list[str]:
    out = []
    now = _by_type(hub, "change_kind_by")[0]
    for tid, said in says.items():
        rt = hub.record_type(tid)
        if rt is None:
            out.append(f"change_kind_by: there is no record type {tid!r}")
            continue
        other = now.get(tid, (None,))[0]
        if other and other != wf.id and hub._active_workflow(other) is not None:
            out.append(f"change_kind_by: the {other} workflow already says who changes the kind of "
                       f"{schema.a_an(schema.mid_sentence(rt.label))}")
        out += schema._check_change_kind_by(copy.copy(rt), said)
        if roles := [r for r in said.get("roles") or [] if r not in hub.role_ids()]:
            out.append(f"change_kind_by: there is no group {', '.join(map(repr, roles))}")
    return out


def _only_makes_problems(hub, wf, said) -> list[str]:
    out = []
    now = _by_type(hub, "only_makes")[0]
    for tid in said:
        rt = hub.record_type(tid)
        if rt is None:
            out.append(f"only_makes: there is no record type {tid!r}")
            continue
        other = (rt.made_by or {}).get("workflow") if not (rt.made_by or {}).get("lent") else None
        other = now.get(tid, (None,))[0] or other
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
