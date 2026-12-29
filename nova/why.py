"""Why somebody may, or may not, do something with one record: "Why can't someone open this?" (#682). Mixed into Hub.

The answer is ``Hub.may``'s own (``nova/permissions.py``), asked for that person with every step it takes, so it can never differ from what
Nova does. Nothing here decides anything; the page puts the steps into words (``nova/web/why_pages.py``).

Whoever asks may open the record, and may limit it or is a policy owner. What they may not open themselves (the space it is in, what a limit
further up is on) is in the steps, for the page to say that it is there and not which it is. Each question is on the track
(``access.asked``: the record, and whom it was about), where the policy owners read it, as they do who read an access report. A person asks:
no chat, no agent and no automation, so there is no tool for it."""
from __future__ import annotations

from . import acting
from .permission_lines import ACTS
from .people import is_member_type
from .permissions import Answer, Step
from .visibility import withheld

BY_FIELD = "field by field"   # a person's record is changed by the rules of its fields (``nova/people.py``) and by no list


class WhyMixin:
    def why_refusal(self, member: dict, rec: dict | str, reach=None) -> str:
        """Why ``member`` may not ask who may do what with a record (as they read it, or its ``Type/id``), in words, or "": they may."""
        ref, gone = (rec, None) if isinstance(rec, str) else (f"{rec['resourceType']}/{rec['id']}", withheld(rec))
        if member.get("kind") != "person" or acting.is_model(member):
            return "only a person asks why somebody may not open a record"
        if gone and gone.get("whole") or not self.may(member, "view", ref, reach=reach):
            return "you may not open it"
        if not self.is_policy_owner(member) and not self.may(member, "limit", ref, reach=reach):
            return f"that is for whoever may limit the record, and for {self.policy_owners_words()}"
        return ""

    def why(self, member: dict, ref: str, person: str) -> dict[str, Answer]:
        """What ``person`` (a member's id) may do with the record ``ref``, for ``member``, who asks: ``Hub.may``'s answer to each of the seven
        things, with everything that was asked to reach it. "create" is about one more of its type where this one is kept. The question is on
        the track."""
        from .hub import Denied, NotFound
        rec = self.read_record(member, ref, stored=True)   # (refused, for who may not open it, as the record itself is)
        if why := self.why_refusal(member, rec):
            raise Denied(why)
        who = self.db.members.get(person)
        if who is None or who["kind"] != "person":
            raise NotFound(f"there is no person {person!r} here")
        who = self.member(person)
        rtype, _, rid = ref.partition("/")
        another = {k: v for k, v in (self.records.read(rtype, rid) or rec).items() if k not in ("id", "meta")}
        with acting.at_a_page(who, looking=True):   # what they may, signed in themselves: the organization's key counts (nova/org_key.py)
            out = {act: self.may(who, act, rtype, at=another, every=True) if act == "create" else self.may(who, act, ref, every=True) for act in ACTS}
        if is_member_type(self.record_type_for_reading(rtype)):
            out["edit"] = Answer((Step(BY_FIELD, self.may_change_members(who, ref)),))
        self.track.append(member, "access.asked", ref, data={"about": person})
        return out
