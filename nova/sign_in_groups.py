"""Groups that come with a person's sign-in (#516).

Where a gateway signs people in (``nova/integrations/tapas.py``) it also says which groups they are in there. The
organization keeps one list of what each of those gives here (``sign_in_groups`` of its settings: ``{"<a group there>":
["<a group here>", ...]}``); one it does not name gives nothing. Whoever runs the sign-in decides who is in a group there,
so the list is a grant like any other: a policy owner proposes it and a second one approves it, signed
(:mod:`nova.policy`, kind ``sign_in``). An overlay may bring one; the organization's own replaces it.

What a sign-in says is read at every visit. A group it gives is held from then on, and lost when the sign-in no longer
gives it. ``sign_in`` of the member keeps what they are in there (``groups``) and which of their groups here came that way
(``gave``): a group a person gave them by hand is not among those, and stays.

* A smaller list takes groups away when it is approved, from whoever was last seen in the group there; a larger one gives at
  the next visit, by what the sign-in says then.
* The organization is never left without a policy owner or someone who manages members: such a group is kept, and said
  (``kept``), until someone else has it.
* Whoever sponsors an agent or a service that is switched on stays in Agent sponsors (``nova/groups.py``) in the same way, until each has
  another sponsor or is switched off: nobody can be asked at a sign-in, and no agent stops unasked. Whoever manages members is told.
* A call by a model for a person carries the groups their token names. It takes away, and never gives.

Mixed into Hub."""

from __future__ import annotations

from . import notices
from .groups import SPONSORS

KEY = "sign_in_groups"
NAME_MAX, ROWS_MAX = 150, 200
HUB = {"id": "hub", "kind": "automation", "name": "Nova"}


def spelled(group) -> str:
    """The name of a group of the sign-in as it is compared: without the ``/`` Keycloak writes before a full path."""
    return str(group or "").strip().removeprefix("/")


def check_map(given, where: str = "sign_in_groups") -> dict[str, list[str]]:
    """The list as it is kept, or ``ValueError`` with what is wrong, in words: names of the sign-in's groups, each with
    the groups here it gives."""
    if given in (None, ""):
        return {}
    if not isinstance(given, dict):
        raise ValueError(f"{where}: name each group people are in where they sign in, with the groups here it gives")
    if len(given) > ROWS_MAX:
        raise ValueError(f"{where}: at most {ROWS_MAX} groups")
    out: dict[str, list[str]] = {}
    for name, gives in given.items():
        g = spelled(name)
        if not g or len(g) > NAME_MAX or not g.isprintable():
            raise ValueError(f"{where}: a group's name has 1 to {NAME_MAX} characters")
        if g in out:
            raise ValueError(f"{where}: {g} is listed twice")
        if not isinstance(gives, (list, tuple)) or not gives or not all(isinstance(r, str) and r for r in gives):
            raise ValueError(f"{where}: say which groups here {g} gives")
        out[g] = sorted(set(gives))
    return dict(sorted(out.items()))


class SignInGroupsMixin:
    SIGN_IN_GROUPS = KEY

    # ------------------------------------------------------------------ the list
    def sign_in_map(self) -> dict[str, list[str]]:
        """What each group of the sign-in gives here, as approved."""
        try:
            return check_map(self.organization.get(KEY))
        except ValueError:  # an older overlay's, or damaged: it gives nothing
            return {}

    def _sign_in_gives(self) -> dict[str, frozenset]:
        """The same, with only the groups a person can be in now: one no definition offers any more, and one for agents
        only, is given to nobody."""
        got = self.sign_in_map()
        if not got:
            return {}
        gone = self.undefined_role_ids()
        fit = {r["id"] for r in self.db.roles.find({}, fields=["id", "agents_only"]) if r["id"] not in gone and not r.get("agents_only")}
        return {g: frozenset(r for r in gives if r in fit) for g, gives in got.items()}

    def sign_in_groups_seen(self) -> list[str]:
        """The groups people were in when they last signed in, and those who asked to join: what the list may name."""
        seen = {g for m in self.db.members.find({"sign_in": {"$ne": None}}, fields=["sign_in"])
                for g in (m.get("sign_in") or {}).get("groups") or []}
        seen |= {spelled(g) for r in self.db.access_requests.find({}, fields=["groups"]) for g in r.get("groups") or []}
        return sorted(g for g in seen if g and len(g) <= NAME_MAX)

    def propose_sign_in_groups(self, actor: dict, given: dict, note: str = "") -> dict:
        """Propose the whole list anew. A second policy owner approves it (the organization's owner may alone, with a
        reason)."""
        from .setup_flow import RULES   # (here: the two files import each other, by way of nova/gates.py)
        from .hub import Invalid
        try:
            wanted = check_map(given, "groups")
        except ValueError as exc:
            raise Invalid(str(exc)) from None
        known = set(self.db.roles.distinct("_id")) - self.undefined_role_ids()
        for g, gives in wanted.items():
            bad = [r for r in gives if r not in known]
            if bad:
                raise Invalid(f"{g}: there is no group {', '.join(bad)}")
            agents = [r for r in gives if self.role_agents_only(r)]
            if agents:
                raise Invalid(f"{g}: {', '.join(self._role_name(r) for r in agents)} is for agents only")
        now = self.sign_in_map()
        if wanted == now:
            raise Invalid("that is the list as it is: there is nothing to propose")
        return self._policy_propose(actor, "sign_in", KEY, {"map": wanted, "was": now}, note,
                                    "The groups people get by signing in wait for your approval",
                                    f"{actor.get('name') or actor['id']} proposed which groups people get by signing in. "
                                    f"{self.approver_of(RULES, True)} approves it, on its page under Settings.", "/settings/sign-in-groups")

    def _sign_in_words(self, row: dict) -> dict:
        """What approving the list does, against what is in force now."""
        new, now = row["payload"]["map"], self.sign_in_map()
        def said(gives):
            return ", ".join(self._role_name(r) for r in gives)
        lines = []
        for g in sorted({*new, *now}):
            if new.get(g) == now.get(g):
                continue
            if g not in new:
                lines.append(f"{g} gives nothing any more (it gives {said(now[g])}). Whoever has a group only from there "
                             f"loses it at once.")
            else:
                lines.append(f"Whoever is in {g} where they sign in is given {said(new[g])}"
                             + (f" (now {said(now[g])})." if g in now else "."))
        added = {r for g, gives in new.items() for r in set(gives) - set(now.get(g) or ())}
        for r in sorted(added & self.privileged_roles()):
            lines.append(f"{self._role_name(r)} approves changes here or manages members: whoever runs the sign-in decides "
                         f"who that is, and nobody here is asked each time.")
        for r, reach in sorted(self.role_reach(added, None, many=True).items()):
            lines.append(f"{self._role_name(r)}: they {reach}.")
        return {"title": "Change the groups people get by signing in", "lines": lines}

    def _apply_sign_in(self, actor: dict, row: dict) -> None:
        """The approved list in force. What it no longer gives is taken from whoever had it that way; what it gives newly
        comes with their next visit, by what their sign-in says then."""
        wanted, now = check_map(row["payload"]["map"]), self.sign_in_map()
        self.db.set_setting("organization_local", {**(self.db.get_setting("organization_local", {}) or {}), KEY: wanted})
        self.track.append(actor, "organization.changed", f"organization:{self.organization.get('id', 'main')}",
                          data={"changed": {KEY: {"from": now, "to": wanted}}, "asked_by": row["author"]})
        for m in self.db.members.find({"kind": "person", "sign_in": {"$ne": None}}, fields=["id", "sign_in"]):
            if (m.get("sign_in") or {}).get("gave"):
                self.follow_sign_in_groups(self.member(m["id"]), m["sign_in"].get("groups") or [], only_less=True)

    # ------------------------------------------------------------------ what a person's sign-in gives them
    def sign_in_gave(self, member: dict) -> set[str]:
        """The member's groups that came with their sign-in."""
        return set((member.get("sign_in") or {}).get("gave") or ()) & set(member.get("roles") or ())

    def sign_in_from(self, member: dict) -> dict[str, list[str]]:
        """Each of those with the groups of the sign-in that give it, for the member's page (none: it is kept because the
        organization needs someone in it)."""
        state, gives = member.get("sign_in") or {}, self._sign_in_gives()
        return {r: [g for g in state.get("groups") or [] if r in gives.get(g, ())] for r in sorted(self.sign_in_gave(member))}

    def _sign_in_change(self, member: dict, seen: list[str], only_less: bool) -> tuple[set, set]:
        """``(lost, given)``: how the member's groups differ from what a sign-in in the groups ``seen`` gives them."""
        gives = self._sign_in_gives()
        wanted = {r for g in seen for r in gives.get(g, ())}
        held = set(member["roles"])
        return self.sign_in_gave(member) - wanted, set() if only_less else wanted - held

    def follow_sign_in_groups(self, member: dict, groups, *, only_less: bool = False) -> dict:
        """The member, holding what the groups they are in where they sign in give here: called at each visit with what the
        sign-in says now. ``only_less``: take away what it no longer gives, and give nothing."""
        from .hub import Invalid
        if member.get("kind") != "person" or member.get("status") != "active":
            return member
        seen = sorted({s for g in groups if (s := spelled(g))})
        state = member.get("sign_in") or {}
        lost, given = self._sign_in_change(member, seen, only_less)
        if not lost and not given and seen == (state.get("groups") or []) and not state.get("kept"):
            return member

        def settle(keep: bool) -> None:
            with self.db:
                now = self.member(member["id"])   # another request of theirs may have been here first
                was = now.get("sign_in") or {}
                lost, given = self._sign_in_change(now, seen, only_less)
                kept, own = lost & self.privileged_roles() if keep else set(), self.dependents(now["id"]) if SPONSORS in lost else []
                kept |= {SPONSORS} if own else set()
                before = set(now["roles"])
                self.db.members.set(now["id"], {"sign_in": {
                    "groups": seen, "gave": sorted((self.sign_in_gave(now) - lost) | given | kept),
                    **({"kept": sorted(kept)} if kept else {})}})
                self._apply_roles(HUB, now["id"], before, (before - (lost - kept)) | given,
                                  why={"by": "their sign-in", "sign_in_groups": seen})
                if kept and sorted(kept) != (was.get("kept") or []):
                    why = (["the organization would have nobody left to approve changes or to manage members"] if kept - {SPONSORS} else []) + (
                        [f"they sponsor {', '.join(d['name'] for d in own)}"] if own else [])
                    seq = self.track.append(HUB, "member.sign_in_group_kept", f"member:{now['id']}",
                                            data={"kept": sorted(kept), "sign_in_groups": seen, "why": "; ".join(why)})
                    if own and SPONSORS not in (was.get("kept") or []):
                        self._tell_approvers(HUB, seq, set(), [notices.who(now), f" still sponsors {len(own)} agent{'s' if len(own) > 1 else ''} or "
                                             f"service{'s' if len(own) > 1 else ''}"], ["Where they sign in, ", notices.who(now), " is no longer in a group that "
                                             f"gives {self._role_name(SPONSORS)}. They stay in it here while they sponsor "
                                             f"{', '.join(d['name'] for d in own)}: give each a new sponsor, or switch it off, on its own page."],
                                             f"/team/{now['id']}", to=self.member_admins())
        try:
            settle(False)
        except Invalid:  # only the rules that keep a policy owner and a member admin refuse (``_apply_roles``)
            settle(True)
        return self.member(member["id"])

    def follow_token_groups(self, member: dict, claims: dict) -> dict:
        """The member, without what their sign-in no longer gives them, as a model's token for them says (``groups`` in its
        ``claims``; a token that names none changes nothing). It never gives: a call by a model leaves a person with no
        more than they had. One client's tokens may name a group by its path and another's by its name alone, so a group
        seen before counts as still there by either."""
        named = claims.get("groups")
        state = member.get("sign_in") or {}
        if not isinstance(named, list) or not state.get("gave"):
            return member
        named = [g for g in named if isinstance(g, str)]
        now, bare = {spelled(g) for g in named}, not any(g.startswith("/") for g in named)   # (a path starts with "/")
        still = [g for g in state.get("groups") or [] if g in now or (bare and g.rsplit("/", 1)[-1] in now)]
        return member if still == (state.get("groups") or []) else self.follow_sign_in_groups(member, still, only_less=True)
