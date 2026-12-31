"""Spaces that nobody can open (#791): a space that names no space specification, one that is not in force, or one whose permission
specification is not. Nobody may view them, the policy owners included, so none of them could choose another from the space's own page. Setup
tells the policy owners of each, by its key and why, and they propose a space specification for it there; another approves it
(``Hub.propose_space_permissions``). Nothing of the space is said: no title, content, member or count. A space that is open to somebody,
however few, is never one of them: what counts is what holds there, not who is in its groups.
"""
from __future__ import annotations

from . import schema
from . import specifications as specs

NO_SPECIFICATION = "it names no space specification"
NOT_IN_FORCE = "the space specification it names is not in force"
NO_PERMISSIONS = "the permission specification that its space specification names is not in force"


def why(hub, ref: str) -> str:
    """Why nobody can open the space ``ref``, or "" where that is not so (or it is no space that names a space specification, or is
    deleted)."""
    rtype, _, rid = ref.partition("/")
    rt = hub.record_type(rtype)
    if rt is None or specs.SPACE not in specs.fields_of(rt):
        return ""
    rec = hub.records.read(rtype, rid)
    if rec is None or hub.deleted_mark(rec) is not None:
        return ""
    named = specs.named(rt, rec, specs.SPACE)
    if not named:
        return NO_SPECIFICATION
    if (said := specs.says(hub, named)) is None:
        return NOT_IN_FORCE
    to = schema.ref_of(said.get(specs.NAMES[specs.PERMISSIONS]))
    return "" if to and specs.says(hub, to) is not None else NO_PERMISSIONS


def listed(hub) -> list[tuple[str, str, str]]:
    """Each space that nobody can open: its key, its reference (not for showing: an id may be made of a title) and why."""
    out = []
    for ref, _, _ in specs.linked_spaces(hub):
        if reason := why(hub, ref):
            out.append((hub.key_of(ref) or ref.partition("/")[0], ref, reason))
    return sorted(out)
