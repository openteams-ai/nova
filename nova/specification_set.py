"""A space specification and what it names that was never in force, sent for approval and approved as one (#791). What is made while a space
specification is written would otherwise be approved one after the other, and in an order.

**The set** is worked out, never written down by anybody: of the four a space specification names, those that were never in force, and itself
(:func:`parts`). One that is in force already is shared and is not part of it.

**Nothing is decided here that one approval does not decide.** Each part is moved and signed as it is on its own (``Hub.move_record``, the
move a power signs), with every check of that move, in one transaction: all of them, or none. Two things are asked of the set as a whole:
who wrote or sent any part approves none of it where any part asks for a second person (the organization's owner alone may, with a reason),
and what was sent is what is approved, part by part.
"""
from __future__ import annotations

import json

from . import approved, permission_lines, schema, specifications, written_for
from .hub import Denied, Invalid

ORDER = (specifications.RECORDS, specifications.PERMISSIONS, specifications.WORKFLOWS, specifications.SCREENS)   # as they are put into force
SENT = "specification_set:"   # the setting that keeps what was sent: by whom, and what each part said


def _read(hub, ref: str) -> dict:
    return hub.records.read(*ref.split("/", 1)) or {}


def named(hub, ref: str) -> dict[str, str]:
    """What the space specification ``ref`` names, as it is written now, by kind."""
    rec = _read(hub, ref)
    got = {k: schema.ref_of(rec.get(specifications.NAMES[k])) for k in ORDER}
    return {k: v for k, v in got.items() if v and v.partition("/")[0] == k}


def parts(hub, ref: str) -> list[str]:
    """What is approved together with the space specification ``ref``, in the order it is put into force, ``ref`` last."""
    return [*(r for r in named(hub, ref).values() if written_for.unborn(hub, r)), ref]


def sent(hub, ref: str) -> dict | None:
    """What was last sent for approval of the set of ``ref``, or None."""
    return hub.db.get_setting(f"{SENT}{ref}")


def content(hub, ref: str) -> str:
    """A digest of what a part says, whatever state it is in."""
    rec = _read(hub, ref)
    return hub._sha(json.dumps([rec.get("name"), rec.get("about"), specifications.lists(ref.partition("/")[0], rec)], sort_keys=True, default=str))


def _power_move(hub, ref: str) -> dict | None:
    """The move a power signs that puts the record into force from where it is, or None."""
    rec = _read(hub, ref)
    rt = hub.record_type(ref.partition("/")[0])
    return next((t for t in hub.power_moves(rt, rt.state_of(rec)) if t["to"] == approved.IN_FORCE), None) if rec else None


def waiting(hub, ref: str) -> list[str]:
    """The parts of what was sent that wait for the approval. None where nothing was sent, or the space specification itself does not wait."""
    got = sent(hub, ref)
    return [p for p in got["parts"] if _power_move(hub, p)] if got and _power_move(hub, ref) else []


def changed(hub, ref: str) -> list[str]:
    """The parts that are not as they were sent: one that says something else, came since, or neither waits nor is in force."""
    got = sent(hub, ref) or {"parts": {}}
    out = [p for p, was in got["parts"].items()
           if content(hub, p) != was or not _power_move(hub, p) and specifications.says(hub, p) is None]
    return list(dict.fromkeys([*out, *(p for p in parts(hub, ref) if p not in got["parts"])]))


def send(hub, actor: dict, ref: str) -> list[str]:
    """Send every part for approval, those that wait already as they are, and keep what was sent. All of them, or none."""
    if ref.partition("/")[0] != specifications.SPACE:
        raise Invalid("only a space specification is sent with what it names")
    hub.read_record(actor, ref, raw=True)
    if not permission_lines.holds(hub, actor, "editor"):
        raise Denied("only a policy owner says who may do what, in person")
    all_ = parts(hub, ref)
    with hub.db, written_for.together(all_):
        for p in all_:
            hub.read_record(actor, p, raw=True)
            if _power_move(hub, p):
                continue
            rec = _read(hub, p)
            rt = hub.record_type(p.partition("/")[0])
            if rec.get(approved.STATUS) != approved.DRAFT or rt.transition(rt.state_of(rec), approved.REVIEW) is None:
                raise Invalid(f"{_called(hub, p, actor)} is not a draft that is sent for approval from where it is: send it on its own page")
            hub.move_record(actor, p, approved.REVIEW)
        if not all(_power_move(hub, p) for p in all_):
            raise Invalid("Setup’s workflow has more steps before an approval: send each part on its own page")
        hub.db.set_setting(f"{SENT}{ref}", {"by": actor["id"], "parts": {p: content(hub, p) for p in all_}})
    return all_


def _called(hub, ref: str, member: dict) -> str:
    name = _read(hub, ref).get("name") if hub.may(member, "view", ref, reach=hub.reach(member)) else None
    what = schema.mid_sentence(specifications.KINDS[ref.partition("/")[0]].label)
    return f"the {what} {name}" if name else schema.a_an(what)


def judged(hub, actor: dict, ref: str) -> tuple[str | None, bool]:
    """Why ``actor`` may not approve the set of ``ref`` as it was sent, or None; and whether that is only the rule of two people, which the
    organization's owner may set aside with a reason."""
    got = sent(hub, ref)
    if not got or not (wait := waiting(hub, ref)):
        return "nothing of this waits for approval: send it for approval", False
    if moved := changed(hub, ref):
        first = schema.sentence(_called(hub, moved[0], actor))
        return f"{first} changed since it was sent, so none of it is approved: send it for approval again", False
    if not hub.is_policy_owner(actor):
        return f"it is signed by {hub.policy_owners_words()}", False
    asked = [p for p in wait if hub.signing_rule(p)[0]]
    if not asked:
        return None, False
    wrote = {got["by"], *(a for p in got["parts"] for a in hub.revision_authors(p))}
    why = ("whoever wrote or sent a part of it does not also approve it" if actor["id"] in wrote else
           next((w for w in (hub.approval_refusal(actor, {"author": a}) for a in sorted(wrote)) if w), None))
    return why, bool(why) and all(hub.signing_rule(p)[1] for p in asked)


def approve(hub, actor: dict, ref: str, seen: dict[str, str], comment: str = "", alone: str = "") -> list[str]:
    """Put every part that waits into force, in order, or none. ``seen``: the ``record_digest`` of each part as the approver read it.
    ``alone``: the reason of the organization's owner for approving it alone."""
    why, may_alone = judged(hub, actor, ref)
    sole = hub._alone_data(actor, alone, may_alone) if alone and may_alone else {}
    if why and not sole:
        hub.track.append(actor, "access.denied", ref, data={"what": "approve with what it names", "why": why})
        raise Denied(why)
    got, wait = sent(hub, ref), waiting(hub, ref)
    with hub.db, written_for.together(got["parts"]):
        for p in wait:
            hub._request_forgets()   # what was just put into force holds for the next
            t = _power_move(hub, p)
            hub._move_record(actor, p, approved.IN_FORCE, None,
                             {"meaning": t["sign"], "comment": comment, "seen": seen.get(p) or "-"},
                             comment=comment if t["comment"] else None, _sole=sole)
        hub.db.del_setting(f"{SENT}{ref}")
    hub._request_forgets()
    return wait
