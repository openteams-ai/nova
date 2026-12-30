"""The organization's key (#753): what gets an organization going while its lists are empty and nobody else is there. Mixed into Hub.

One person holds it, at first the first owner (``make_first_owner``). While they are signed in on a page themselves (``acting.is_on_a_page``),
every question a list of groups answers is yes for them, whatever the list says: about types, spaces, records, moves, starts, groups, settings,
modules and definitions. **One step says so, :meth:`OrgKeyMixin.with_key`:** ``Hub.can`` asks it where the lists say no (so every question that ends
there does), and :meth:`OrgKeyMixin.key_for` where a rule names groups of its own (a signature's, a gate's, who takes work). They approve a
change of the organization alone, with a reason, as its owner may (``Hub._owner_alone``), and may put themselves in groups.

**What it does not open** is asked beside the lists, never by them, so it stays as it is: a private space and a limited record of somebody
else (``nova/reach.py``, ``nova/limits.py``), nor does the holder let themselves into one through a group (:meth:`OrgKeyMixin.shut_groups`); what a
person asked to have withheld, with emergency access; what binds an agent; what only Nova or a workflow writes; a finished record; and what
a record says of its own people ("nobody approves what they wrote": :meth:`OrgKeyMixin.guards_give_way`).

An agent, a service, a chat, a token, an own action and an automation never have it, nor does anything Nova works out about a member who is
not there: who is on a list is ``Hub.is_listed``. What was done with it says so on its own event (``with_key``, :meth:`OrgKeyMixin.done_with_key`).

It is handed over or put away by its holder, on Settings > Organization. Put away, or its holder switched off, it comes back only by whoever
holds the server (``nova owners key --give``). There is never a second one, and a seed carries none (``nova/seed.py``)."""
from __future__ import annotations

from . import acting, notices
from .db import utcnow

SETTING = "organization_key"   # {"member": who holds it, "at": since when}
# what it opens, by what a list is on; None: each of its lists. Not emergency access, nor who sends on a channel
OPENS = {"scheme": None, "workflow": ("starter",), "exit": ("taker",), "organization": ("policy_owner", "member_admin")}
SEEN = ("record.viewed", "records.listed", "records.exported")   # events of what was only read
NEVER = ("access.denied", "access.asked", "access.reported", "key.")   # nothing done, or about the key itself


class OrgKeyMixin:
    def key_holder(self) -> dict | None:
        """Who holds the organization's key, a person who is switched on, or None: nobody."""
        row = self.db.members.get((self.db.get_setting(SETTING) or {}).get("member") or "")
        return row if row and row["kind"] == "person" and row["status"] == "active" else None

    def holds_key(self, member: dict) -> bool:
        """Whether ``member`` holds the key and is on a page here themselves: what it opens is open to them now."""
        return acting.is_on_a_page(member) and (self.db.get_setting(SETTING) or {}).get("member") == member["id"] and self.key_holder() is not None

    def with_key(self, member: dict, relation: str, obj: str) -> bool:
        """The one step of the key: whether it lets ``member`` do what the lists alone said no to. It is noted, for the track."""
        if not self.holds_key(member):
            return False
        acting.by_key().add((relation, obj))
        return True

    def key_opens(self, member: dict, relation: str, obj: str) -> bool:
        """:meth:`with_key`, for a list as the lists name it (``Hub.can``)."""
        opens = OPENS.get(obj.partition(":")[0], ())
        return (opens is None or relation in opens) and self.with_key(member, relation, obj)

    def key_for(self, member: dict, groups) -> bool:
        """:meth:`with_key`, where a rule names groups and ``member`` is in none of them. False where it names none: then it is about
        somebody else (whom a field names, who wrote it), and no list."""
        return bool(groups) and self.with_key(member, "member", f"group:{sorted(groups)[0]}")

    def guards_give_way(self, member: dict) -> bool:
        """Whether what a record says of its own people (``not_by``: nobody approves what they wrote) gives way to the holder of the key
        while they are the only person here. It does not. The one place that says so."""
        return False

    def shut_groups(self, member: dict) -> set[str]:
        """The groups that would let ``member`` into what somebody else limited or made private: the key does not put them in one."""
        return self.limited_groups_beyond(member)

    # ------------------------------------------------------------------ on the track
    def done_with_key(self, actor: dict, action: str, subject: str) -> bool:
        """Whether an event says what ``actor`` did with the key: since the request began, the lists alone said no to something it took. About
        a record: one of the lists of its type, or a group, a start or a way out; what was only read, that they may view it."""
        noted = acting.by_key()
        if not noted or action.startswith(NEVER) or not self.holds_key(actor):
            return False
        rtype, seen = subject.partition("/")[0] if "/" in subject else "", action in SEEN
        if rtype and self.record_type_for_reading(rtype) is not None:
            types = [rtype, *(self.space_types() if rtype == self.view_type() else ())]   # (a view goes by its space)
            lists = {x for t in types for x in self.lists_anywhere(t)}
            return any(obj in lists or not (seen or obj.startswith("scheme:")) for rel, obj in noted if rel == "viewer" or not seen)
        return any((rel == "viewer") == seen for rel, _ in noted)

    # ------------------------------------------------------------------ who holds it
    def _key_goes_to(self, by: dict, target: dict, action: str, data: dict) -> int:
        was = (self.key_holder() or {}).get("id")
        with self.db:
            self.db.set_setting(SETTING, {"member": target["id"], "at": utcnow()})
            return self.track.append(by, action, f"member:{target['id']}", data={**({"from": was} if was else {}), **data})

    def _own_key(self, actor: dict) -> None:
        from .hub import Denied
        if not acting.is_at_a_page(actor) or not self.holds_key(actor):
            raise Denied("only whoever holds the organization's key hands it over or puts it away, signed in on a page")

    def hand_over_key(self, actor: dict, to: str) -> dict:
        """The holder gives the key to another person here, who is told; they have it no more."""
        from .hub import Invalid
        self._own_key(actor)
        target = self.db.members.get(to or "")
        if target is None or target["kind"] != "person" or target["status"] != "active" or to == actor["id"]:
            raise Invalid("choose another person who is switched on here")
        with self.db:
            seq = self._key_goes_to(actor, target, "key.handed_over", {})
            self._tell_approvers(actor, seq, set(), "You hold the organization's key", [notices.who(actor), " handed it to you. While you are signed in, "
                                 "you may see, make and change what the lists here would not let you. You may put it away, or hand it on, under "
                                 "Settings, Organization."], "/settings/organization#key", to=[target])
            self._ends_if_by_one(actor, to)
        return self.member(to)

    def put_key_away(self, actor: dict) -> None:
        """The holder gives it up: nobody has it, until whoever holds the server gives it again."""
        self._own_key(actor)
        self._key_ends(actor, actor["id"])

    def _key_ends(self, actor: dict, mid: str, **data) -> None:
        """Where ``mid`` holds it, nobody does any more."""
        if (self.db.get_setting(SETTING) or {}).get("member") != mid:
            return
        with self.db:
            self.db.del_setting(SETTING)
            self.track.append(actor, "key.put_away", f"member:{mid}", data=data)

    def give_key(self, mid: str) -> dict:
        """Whoever holds the server and the track's secret gives the key to a person here. It is taken from who had it."""
        from .hub import Denied, Invalid
        if not self.track.holds_secret():
            raise Denied("this server does not hold the secret that sealed the track: set NOVA_SECRET to it")
        target = self.member(mid)
        if target["kind"] != "person" or target["status"] != "active":
            raise Invalid("the organization's key is held by a person who is switched on")
        if (self.key_holder() or {}).get("id") == mid:
            raise Invalid(f"{target['name']} holds it already")
        holder = {"id": "server-holder", "kind": "installer"}
        with self.db:
            self._key_goes_to(holder, target, "key.given", {"by": "the holder of the server and its secret"})
            self._ends_if_by_one(holder, mid)
        return target
