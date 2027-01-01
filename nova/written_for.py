"""The record specification that another specification is written for (#785). A permission, a workflow and a screen specification are each
written for one (the field :data:`LINK`): it says which types need a line, in which order. It never gives, takes or changes access, and
nothing that answers who may do what reads it. All three say it, show its types and refuse a line by what is here.

A permission specification's next version may name another. A workflow's or a screen specification's may not once it has been in force:
its spaces were given it for the record specification it names, so another one is another specification.
"""
from __future__ import annotations

import contextlib
from contextvars import ContextVar

from . import approved, schema

LINK = "record_specification"
RECORD_SPECS = "RecordSpecification"   # (``specifications.RECORDS``, which imports this module)
STANDARD_ID = "standard"
STANDARD_RECORDS = f"{RECORD_SPECS}/{STANDARD_ID}"
FIELD = {"name": LINK, "type": "reference", "target": [RECORD_SPECS], "label": "Record specification", "help": "the types it has a line for"}


# the specifications that Nova is sending or approving together (``nova/specification_set.py``), for the length of that one write
_TOGETHER: ContextVar[frozenset] = ContextVar("nova_specifications_together", default=frozenset())


@contextlib.contextmanager
def together(refs):
    """While these are sent for approval, or approved, as one: each may name another of them, which is not in force yet."""
    token = _TOGETHER.set(frozenset(refs))
    try:
        yield
    finally:
        _TOGETHER.reset(token)


def unborn(hub, ref: str) -> bool:
    """Whether ``ref`` is a specification that was never in force: a draft, or one that waits for its first approval."""
    tid, _, rid = ref.partition("/")
    rec = hub.records.read(tid, rid) if rid else None
    return rec is not None and rec.get(approved.STATUS) not in (approved.IN_FORCE, approved.RETIRED) and not hub.deleted_mark(rec) \
        and hub.db.record_versions.find_one({"type": tid, "id": rid, f"data.{approved.STATUS}": {"$in": [approved.IN_FORCE, approved.RETIRED]}}) is None


def takes(hub, ref: str, rec: dict) -> bool:
    """Whether the specification ``rec`` may name ``ref``, which was never in force: while ``rec`` is a draft, or as the two are sent or
    approved together. Anywhere else a specification names what is in force."""
    return unborn(hub, ref) and (rec.get(approved.STATUS) in (None, approved.DRAFT) or ref in _TOGETHER.get())


def said(hub, ref: str | None) -> dict | None:
    """What a specification says, for writing and judging one that names it: the version in force, else, of one that never was, its draft.
    Never asked about who may do what (``specifications.says`` is)."""
    from . import specifications
    if not ref:
        return None
    return specifications.says(hub, ref) or (hub.records.read(*ref.split("/", 1)) if unborn(hub, ref) else None)


def linkable(hub, kind: str) -> bool:
    """Whether specifications of ``kind`` here name a record specification: spaces are set up by them, and the type has the field (not one
    the organization changed)."""
    from . import specifications
    rt = hub.record_type(kind)
    return rt is not None and rt.field(LINK) is not None and any(specifications.set_up_by(specifications.fields_of(hub.record_type(t)))
                                                                 for t in hub.space_types())


def linked(rec: dict | None) -> str | None:
    """The record specification that ``rec`` names."""
    return schema.ref_of((rec or {}).get(LINK))


def written_against(hub, kind: str, records: str) -> list[str]:
    """The specifications of ``kind`` in force that name the record specification ``records``."""
    from . import specifications
    return [r for r in specifications.in_force_of(hub, kind) if linked(specifications.says(hub, r)) == records]


def types_of(hub, said: dict) -> list[str]:
    """The types of a record specification that says ``said``, in its order; where it offers every type, those it lists come first."""
    from . import specifications
    live = hub.record_types()
    listed = [r["type"] for r in said.get("types") or [] if isinstance(r, dict) and r.get("type") in live]
    if said.get("offers") != specifications.LISTED:
        listed += sorted((t for t in hub.kept_in_spaces() if t not in listed and t in live), key=lambda t: (live[t].label.casefold(), t))
    return list(dict.fromkeys(listed))


def unlisted(hub, said: dict):
    """Asks of a type whether a record specification that says ``said`` does not list it: one that is chosen for a space, or is gone, and
    neither it nor a kind of it is offered. What only comes along with other records (a part of one) is never listed, and is not asked; nor
    are the spaces themselves, which are what follows the specification."""
    from . import specifications
    types, live = hub.record_types_for_reading(), hub.record_types()
    above = lambda ids: {x for i in ids if i in types for x in (i, *types[i].ancestors)}   # noqa: E731
    used, chosen = above(specifications.offers_of(hub, said)), above(hub.kept_in_spaces()) - above(hub.space_types())
    return lambda t: t != schema.ROOT and t not in used and (t in chosen or t not in live)


def newly_unlisted(hub, records: str, named: list, before: set) -> list[str]:
    """Of the types a draft names, those its record specification doesn't list and no version of it named ``before``: a line that is there
    for one stays."""
    left = unlisted(hub, said(hub, records) or {})
    return [t for t in dict.fromkeys(named) if isinstance(t, str) and t not in before and left(t)]


def problems(hub, kind: str, rec: dict) -> list[str]:
    """What is wrong with the record specification that ``rec``, a specification of ``kind`` that somebody writes, names."""
    if not linkable(hub, kind):
        return []
    records = linked(rec)
    if records is None:
        return ["say which record specification it is written for"]
    if rec.get("id") == STANDARD_ID and records != STANDARD_RECORDS:
        return ["Standard is written for the record specification Standard: it is about every type"]
    if approved.in_force(hub, records) is None and not takes(hub, records, rec):
        return ["Record specification: it is not in force: name one that was approved"]
    return []


def settled_problems(hub, kind: str, rec: dict) -> list[str]:
    """Why a workflow or a screen specification does not name another record specification than it did when it was last approved, or
    nothing."""
    if not rec.get("id") or not linkable(hub, kind):
        return []
    row = hub.db.record_versions.find_one({"type": kind, "id": rec["id"], f"data.{approved.STATUS}": approved.IN_FORCE}, sort=[("version", -1)])
    was = linked(row["data"]) if row else None
    return [] if was is None or was == linked(rec) else [
        "Record specification: it has been in force for another one, and that does not change: write a new specification for this one"]


def copied(hub, kind: str, like: str, records: str | None) -> dict:
    """What the workflow or screen specification ``like`` says in force, to begin one for the record specification ``records`` with: the
    lines of the types that one has too, and no word of what becomes of records."""
    from . import specifications
    records_said = said(hub, records)
    left = unlisted(hub, records_said) if records_said else lambda t: False
    was, out, may = specifications.says(hub, like) or {}, {}, specifications.screened(hub)
    for f in ("workflows", "screens", "panel"):   # (Standard has lines for screens of types that no space holds)
        if rows := [dict(r) for r in was.get(f) or [] if not (r.get("type") and (left(r["type"]) or f == "screens" and not may(r["type"])))]:
            out[f] = rows
    return out
