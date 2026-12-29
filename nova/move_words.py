"""What a type of record has to say before its records go to another space, in the one question that is asked before such a move (#510).

The question says by itself what is true of every record: the key and the workflow it gets, and who may open it there. Where a type's records
mean more than that by the place they are in, its answer (:data:`ANSWERS`) says so, and the question shows it under its own words; the
type has no question of its own. A picture answers: it draws what is kept around it, and shows code (``pictures.on_a_move``).

``Answer(hub, member, recs, space) -> [sentence, ...]``: ``recs`` are the records of the type that go, each as ``member`` may read it, and
``space`` the one they go to, as they may read it too. Each sentence is whole and plain text, for a page and for a chat alike.
"""
from __future__ import annotations

from typing import Any, Callable

from . import pictures

Answer = Callable[[Any, dict, list[dict], dict], list[str]]

ANSWERS: dict[str, Answer] = {pictures.PICTURE: pictures.on_a_move}   # by the type above all it is true of


def before_a_move(hub, member: dict, refs: list[str], space: str) -> list[str]:
    """What the types of ``refs`` (the record that is moved, and whatever goes with it) say of their going to ``space``, for ``member``, who
    moves them. Nothing is said of one they may not open, not even that there is one. Empty: no type has more to say. Writes nothing."""
    kinds = list(ANSWERS.items())
    held = hub.records.read_many([r for r in refs if any(hub.is_a(r.partition("/")[0], t) for t, _ in kinds)])
    reach = hub.reach(member)
    if not held or not hub.may_read(member, space.partition("/")[0]) or hub.kept_from(member, space, reach=reach):   # (the move itself is refused there)
        return []
    recs = [hub.face_of(member, rec, reach) for ref, rec in held.items()
            if hub.may_read(member, rec["resourceType"]) and not hub.is_gone(rec) and not hub.kept_from(member, ref, reach=reach)]
    there = hub.face_of(member, hub.records.read(*space.split("/", 1)), reach)
    return [said for t, answer in kinds if (mine := [r for r in recs if hub.is_a(r["resourceType"], t)]) for said in answer(hub, member, mine, there)]
