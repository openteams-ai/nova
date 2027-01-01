"""Which records only one workflow makes (#783): that workflow says so, ``"only_makes": {"<Type>": "<words>"}``, the words
telling a person who makes one. A kind of the type goes with it. A type's text may still say it itself (``made_by``), and
is read as it did.

A type that let its ``made_by`` go in a module's version goes on with it while no version of that workflow ever in force has said
it: an organization's own version of the workflow keeps what the type said until one it approves says it. Such a ``made_by`` is
marked ``lent``."""

from __future__ import annotations

import copy

from . import remarks, schema
from .store import DESC
from .workflows import DefinitionError


def _said_in(row: dict) -> dict:
    """The ``only_makes`` of a stored version of a workflow."""
    try:
        said = remarks.loads(row.get("source") or "").get("only_makes")
    except (remarks.TextError, AttributeError):
        return {}
    return said if isinstance(said, dict) else {}


def _in_workflows(hub) -> tuple[dict, frozenset]:
    """``({type id: {"workflow", "says"}}, {(workflow id, type id) ever said})``. Of each workflow the version in force says it;
    of one that was retired, its last, so that taking the workflow away lets nobody make by hand what only it made."""
    def work():
        rows = list(hub.db.workflow_versions.find({"status": {"$in": ["active", "retired"]}},
                                                  fields=["workflow_id", "version", "status", "source"]))
        read, ever = {}, set()
        for row in rows:
            wid, said = row["workflow_id"], _said_in(row)
            ever |= {(wid, t) for t in said}
            rank = (row["status"] == "active", row["version"])
            if wid not in read or rank > read[wid][0]:
                read[wid] = (rank, said)
        now = {}
        for wid, (_, said) in sorted(read.items(), key=lambda x: (x[1][0][0], x[0])):   # (one in force over one that was)
            now.update({t: {"workflow": wid, "says": str(words)} for t, words in said.items()})
        return now, frozenset(ever)
    return hub._worked_out(("only makes",), work)


def _former(hub, tid: str) -> dict | None:
    """The ``made_by`` that a module's version of the type ``tid`` let go, or None."""
    from .hub import Invalid

    def work():
        after = None
        for row in hub.db.type_versions.find({"type_id": tid, "status": {"$in": ["active", "retired"]}}, sort=[("version", DESC)]):
            try:
                hub._require_sealed("type", row)
                said = remarks.loads(row["source"]).get("made_by")
            except (DefinitionError, remarks.TextError, Invalid):
                return None
            if said:
                return said if after is not None and after.get("module") and isinstance(said, dict) else None
            after = row
        return None
    return hub._worked_out(("former made by", tid), work)


def said_of(hub, rt: schema.RecordType) -> dict | None:
    """``{"workflow", "says"[, "lent"]}`` for a type whose text says nothing of it, or None."""
    now, ever = _in_workflows(hub)
    chain = (rt.id, *rt.ancestors)
    if said := next((now[t] for t in chain if t in now), None):
        return said
    for tid in chain:
        if tid in schema.bases():
            continue
        if (was := _former(hub, tid)) and not any((was["workflow"], t) in ever for t in chain):
            return {"workflow": was["workflow"], "says": was["says"], "lent": True}
    return None


def with_it(hub, rt: schema.RecordType) -> schema.RecordType:
    """``rt`` with what a workflow says of who makes its records."""
    if rt.made_by or not (said := said_of(hub, rt)):
        return rt

    def work():
        out = copy.copy(rt)
        out.made_by = said
        return rt, out   # (the type it was made from is kept beside it: its id is never another's)
    return hub._worked_out(("made by", id(rt), said["workflow"], said["says"]), work)[1]


def problems(hub, wf) -> list[str]:
    """Why a workflow cannot say what its ``only_makes`` says."""
    out = []
    now = _in_workflows(hub)[0]
    for tid in wf.only_makes:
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
