"""Another permission specification for a space that is there, or for records in no space (#682). Mixed into Hub.

Whoever makes a space picks an approved specification (``nova/specifications.py``). To give it another one later changes who may do what with all
that the space holds, so it is a change like any other to who may do what (``nova/policy.py``): a policy owner who may open the space proposes it,
a second one approves it, and Nova then writes it on the space. The approver may be one who may not open that space. They are told what changes
for whom, and that it is a space they may not open; no title, notice or line of the change names it. The open work of whoever may not finish it
any more goes to others in the same transaction (``Hub.lists_changed``, ``nova/limited_work.py``), and how much that is, is said before.

What records in no space go by, and whoever makes a space, is chosen the same way, for the whole organization (:data:`ORGANIZATION` in place
of a space; ``permission_lines.usual``).
"""
from __future__ import annotations

from . import approved, permission_lines, schema, specifications
from .reach import Reach
from .setup_flow import RULES

KIND = "space_permissions"
ORGANIZATION = "organization"


class SpaceChoiceMixin:
    def permissions_followed(self, ref: str) -> str:
        """The permission specification that the space ``ref`` follows, or records in no space (:data:`ORGANIZATION`)."""
        if ref == ORGANIZATION:
            return permission_lines.usual(self)
        return specifications.followed(self, permission_lines.TYPE, self.records.read(*ref.split("/", 1)))

    def _space_to_change(self, ref: str) -> tuple:
        """The space, its type and the field that names its permission specification; Invalid for anything else."""
        from .hub import Invalid
        rtype, _, rid = ref.partition("/")
        rt, rec = self.record_type(rtype), self.records.read(rtype, rid) if rid else None
        f = specifications.fields_of(rt).get(permission_lines.TYPE) if rt is not None else None
        if f is None or rec is None or self.deleted_mark(rec) is not None:
            raise Invalid("there is no such space now")
        return rt, rec, f

    def propose_space_permissions(self, actor: dict, ref: str, to: str, note: str = "") -> dict:
        """Propose that the space ``ref``, or records in no space (:data:`ORGANIZATION`), follow the permission specification ``to`` from now
        on. Another policy owner approves it."""
        from .hub import Denied, Invalid
        self._may_propose(actor, KIND)
        if not permission_lines.holds(self, actor, "editor"):   # (a chat that acts for one too)
            raise Denied(f"which permission specification is followed is changed by {self.policy_owners_words()}, in person")
        if ref != ORGANIZATION:
            self.read_record(actor, ref, raw=True)   # refused as opening it is
        self._may_follow(ref, to)
        was, what = self.permissions_followed(ref), _what(ref)
        if to == was:
            raise Invalid("that is the one followed now: there is nothing to propose")
        return self._policy_propose(actor, KIND, ref, {"to": to, "was": was}, note, f"A change to who may do what {what[0]} waits for your approval",
                                    f"{actor.get('name') or actor['id']} proposed that {what[1]} another permission specification. "
                                    f"{self.approver_of(RULES, True)} approves it, on that specification's page.", f"/records/{to}")

    def _may_follow(self, ref: str, to: str) -> None:
        from .hub import Invalid
        if ref == ORGANIZATION:
            types, why = [self.record_type(t) for t in self.space_types()], "nobody could make a space that they may open"
        else:
            types, why = [self._space_to_change(ref)[0]], "nobody could open the space"
        if not types:
            raise Invalid("nothing is kept in a space here, so every record goes by Standard")
        if to.partition("/")[0] != permission_lines.TYPE or specifications.says(self, to) is None:
            raise Invalid("choose a permission specification that is in force")
        if not any(permission_lines.opens(self, to, rt) for rt in types):
            raise Invalid(f"it lets nobody view {' or '.join(schema.a_an(schema.mid_sentence(rt.label)) for rt in types)}: {why}")

    def _space_permissions_words(self, row: dict) -> dict:
        name = lambda ref: (specifications.says(self, ref) or {}).get("name") or "one that is not in force"   # noqa: E731
        where, _, who = _what(row["key"])
        return {"title": f"Change who may do what {where}",
                "lines": [f"{who} {name(row['payload']['to'])} from then on (now {name(row['payload']['was'])})"]}

    def _apply_space_permissions(self, actor: dict, row: dict) -> None:
        from .hub import Denied, Invalid
        ref, to, was = row["key"], row["payload"]["to"], row["payload"]["was"]
        cause = None
        if not permission_lines.holds(self, actor, "editor"):
            raise Denied(f"which permission specification is followed is approved by {self.policy_owners_words()}, in person")
        self._may_follow(ref, to)
        if self.permissions_followed(ref) != was:
            raise Invalid("another permission specification is followed since this was proposed: propose it again")
        if ref == ORGANIZATION:
            self.db.set_setting(permission_lines.USUAL, to)
            self.db.data_classes.update({"_id": permission_lines.SCHEME}, {"$set": {"usual": to}})   # (a list: another process reads what holds anew)
        else:
            cause = self._give_space(actor, row, ref, to)
        self._defs_reset()
        self._request_forgets()
        self.reach_sweep(actor, f"who may do what {_what(ref)[0]} was changed")
        self.lists_changed(self.kept_there(ref), permission_lines.in_force(self, was), permission_lines.in_force(self, to), cause)

    def kept_there(self, ref: str) -> dict:
        """The rows of everything the space ``ref`` holds, or of the records in no space (:data:`ORGANIZATION`), as a filter."""
        reach = Reach(self, None)
        return reach.in_no_space() if ref == ORGANIZATION else {"scope": {"$in": reach.under(ref)}}

    def _give_space(self, actor: dict, row: dict, ref: str, to: str) -> int:
        rt, rec, f = self._space_to_change(ref)
        now = self.records.update(rt.id, rec["id"], schema.put(rec, f["path"], {"reference": to}))
        self._write_version(rt, now, approved.HUB, None, comment="Follows another permission specification: a policy owner proposed it, and another approved it")
        return self.track.append(approved.HUB, "record.updated", ref, data={"changed": [f["path"].split(".")[0]], "asked_by": row["author"], "approved_by": actor["id"]})


def _what(ref: str) -> tuple[str, str, str]:
    """What a change is about, in words that name no space."""
    if ref == ORGANIZATION:
        return "with records in no space", "records in no space follow", "Records in no space, and whoever makes a space, follow"
    return "in a space", "a space follows", "The space follows"
