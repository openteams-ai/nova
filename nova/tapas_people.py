"""People in a Nova that runs as a Tapas app (``docs/plans/nova-in-tapas.md``, Phase 3A).

Tapas's gateway signs a person in and names them (``nova/integrations/tapas.py``). This is what the hub keeps of
that: which member a Tapas name is (``external_id``), the member a first visit makes (``join_from_sign_in``), the first
owner (``NOVA_TAPAS_OWNER``), the same person found over MCP by the hash Tapas puts in their name.

Whoever the gateway lets through is a member from their first visit, in the groups their sign-in gives (if any): who gets that far is decided where
people sign in. An organization that would rather be asked says so (``ask_to_join``): then a name that is nobody yet
leaves one open **access request**, which an admin admits, and an admin may make **invites** ahead by email.

Nothing here goes by an email: it is Tapas's word for who someone is only if its provider verified it, and Tapas says it
may not have. A person is their sign-in name; an invite only fills in what an admin meant, and an admin still admits."""

from __future__ import annotations

import re

from .db import utcnow
from .integrations import tapas
from .track import SIGNED_IN_THROUGH

DISPLAY = ("username", "email", "display", "groups")


def _slug(text: str) -> str:
    """A member id from a name: ``Dr. Lee Chen`` is ``lee-chen``."""
    text = re.sub(r"^(dr|mr|mrs|ms|mx)\.?\s+", "", str(text or "").lower())
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:56]


def _spaced(text: str) -> str:
    """A name on one line, with single spaces."""
    return " ".join(str(text or "").split())


class TapasMixin:
    """The Tapas side of members, mixed into the Hub."""

    # ------------------------------------------------------------------ who a Tapas name is
    def member_by_tapas(self, tapas_id: str) -> dict | None:
        """The member whose Tapas name is ``tapas_id``, or None."""
        row = self.db.members.find_one({"external_id": str(tapas_id)}, fields=["id"]) if tapas_id else None
        return self.member(row["id"]) if row else None

    def member_by_tapas_hash(self, issuer: str, subject: str) -> dict:
        """The member a Keycloak token's ``iss`` and ``sub`` name, for an MCP call. Tapas names a person
        ``<readable part>-<hex>``, the hex the start of ``sha256(iss + "\\n" + sub)`` (8 characters, 12 on a clash).
        One member whose Tapas name ends in a hex the hash starts with is that person, and the whole hash is kept on
        them: they are found by it from then on. No member, or more than one, is refused: this is how Tapas forms
        names, which it does not promise, so a change there refuses calls, never gives them to someone else.
        A call makes nobody a member: a token of the realm does not say that Nova was shared with whoever holds it, as
        opening Nova does."""
        from .hub import Denied
        if not issuer or not subject:
            raise Denied("the token names no issuer and subject")
        found = self._member_by_hash(tapas.subject_hash(issuer, subject))
        if found is None:
            raise Denied("no one here is that Tapas account: " + (
                "an admin adds them when they first open Nova" if self.asks_to_join()
                else "open Nova once in a browser, and it is a member from then on"))
        if found["status"] != "active":
            raise Denied(f"{found['name']} is switched off")
        return found

    def _member_by_hash(self, full: str) -> dict | None:
        """The member whose sign-in has this whole hash: the one it is kept on, else the only one whose Tapas name ends in
        its start and who has none kept yet (it is kept on them now). None when there is no such member; refused when
        there is more than one."""
        from .hub import Denied
        row = self.db.members.find_one({"tapas_hash": full}, fields=["id"])
        if row:
            return self.member(row["id"])
        # a member who has a hash of their own is another person with the same start, never this one
        rows = [r for r in self.db.members.find({"external_id": {"$type": "string"}, "kind": "person"},
                                                fields=["id", "external_id", "tapas_hash"])
                if not r.get("tapas_hash") and (part := tapas.hex_part(r["external_id"])) and full.startswith(part)]
        if not rows:
            return None
        if len(rows) > 1:
            raise Denied("more than one member could be that Tapas account, so none is chosen: an admin sorts it out")
        found = self.member(rows[0]["id"])
        with self.db:
            self.db.members.set(found["id"], {"tapas_hash": full})
            self.track.append(found, "member.tapas_linked", f"member:{found['id']}",
                              data={"tapas_id": found.get("external_id"), "hash": full})
        return found

    # ------------------------------------------------------------------ joining by signing in
    def asks_to_join(self) -> bool:
        """Whether someone who is nobody here yet waits for an admin (the organization's ``ask_to_join``), rather than
        being a member from their first visit."""
        return self.organization.get("ask_to_join") is True

    def _member_signed_in(self, who: tapas.Viewer, subject_hash: str) -> dict | None:
        """The member who signed in, or None. With the whole hash of their identity (``subject_hash``) they are found by
        it; a member of the same name with another hash is someone else, and is never handed over."""
        from .hub import Denied
        if not subject_hash:
            return self.member_by_tapas(who.id)
        found = self._member_by_hash(subject_hash)
        if found is None and self.member_by_tapas(who.id):
            raise Denied("another person here signs in by that name: an admin sorts it out")
        return found

    def join_from_sign_in(self, who: tapas.Viewer, *, subject_hash: str = "") -> dict:
        """The member the signed-in person is, made now when they are nobody here yet: a person by the name the sign-in
        gives, in no group yet (``follow_sign_in``), so with what everyone in the organization has. Two first visits at once make
        one member. They are never matched by a name or an email, which are not proof of anything.

        Their id ends in the hash of their sign-in: people choose the name they are shown by, and it must not give them
        the id of an agent, of the hub's own work, or of anyone the organization knows."""
        found = self._member_signed_in(who, subject_hash)
        if found is not None:
            return found
        name = _spaced(who.name) or _spaced(who.user) or who.id
        tail = (tapas.hex_part(who.id) or subject_hash)[:12]
        base = f"{(_slug(name) or 'member')[:40].strip('-')}-{tail}" if tail else f"member-{who.id}"[:56].strip("-")
        with self.db:
            found = self._member_signed_in(who, subject_hash)
            if found is not None:  # another visit of theirs got there first
                return found
            mid = self._free_member_id(base)
            me = {"id": mid, "kind": "person"}
            self._create_member(me, {"id": mid, "kind": "person", "name": name, "email": who.email, "roles": [],
                                     "external_id": who.id})
            if subject_hash:
                self.db.members.set(mid, {"tapas_hash": subject_hash})
            asked = self.db.access_requests.delete({"_id": who.id})  # left while the organization asked first
            self.track.append(me, "member.joined", f"member:{mid}",
                              data={"tapas_id": who.id, "by": "signing in", **({"request_closed": True} if asked else {})})
        return self.member(mid)

    def follow_sign_in(self, member: dict, who: tapas.Viewer) -> dict:
        """The member, with the name, the email and the groups (``nova/sign_in_groups.py``) their sign-in gives now: they are
        kept where people sign in, not here.
        What the sign-in leaves out stays as it was. A member a seed's load linked to whoever runs this host
        (``seed.link_owner``) keeps their name: what they did before was done by the person of that name."""
        member = self.follow_sign_in_groups(member, who.groups)
        said = {"name": _spaced(who.name), "email": str(who.email or "").strip()}
        if not any(v and v != member.get(k) for k, v in said.items()) or member["id"] in self._linked_at_seed():
            return member
        with self.db:
            row = self.db.members.get(member["id"]) or {}
            changed = {k: {"from": row.get(k), "to": v} for k, v in said.items() if v and v != row.get(k)}
            if changed:
                self.db.members.set(member["id"], {k: c["to"] for k, c in changed.items()})
                ev = self.track.append(member, "member.details_changed", f"member:{member['id']}",
                                       data={"changed": changed, "by": "their sign-in"})
                self._keep_member_record(member["id"], ev)
        return self.member(member["id"])

    def _linked_at_seed(self) -> frozenset:
        """The members a seed's load linked to a sign-in. Kept: a load ends before the hub that serves opens."""
        got = getattr(self, "_seed_linked", None)
        if got is None:
            got = self._seed_linked = frozenset(
                str(s).removeprefix("member:") for s in self.db.events.distinct("subject", {"action": "member.linked_at_seed"}))
        return got

    # ------------------------------------------------------------------ the first owner
    FIRST_OWNER = "first-owner"   # what a pack member's ``sponsor`` says for "whoever is made the first owner"

    def first_tapas_owner(self, viewer: tapas.Viewer) -> dict | None:
        """On a fresh install, the first visit by ``NOVA_TAPAS_OWNER`` makes that Tapas name the organization's first
        owner, by the installer (as ``recover_policy_owner`` does for the server holder). None when it is not that
        name, or the organization has an owner already. Where another visit by the same name made them first, that member
        is returned: a name that has a member never has an access request recorded for it."""
        if not tapas.owner_name() or viewer.id != tapas.owner_name():
            return None
        if self.policy_owner_count() or self.member_by_tapas(viewer.id):
            return self.member_by_tapas(viewer.id)
        return self.make_first_owner(viewer.name or viewer.user or viewer.id, email=viewer.email, tapas_id=viewer.id,
                                     how="NOVA_TAPAS_OWNER, the first time they opened a fresh install")

    def make_first_owner(self, name: str, *, email: str = "", tapas_id: str = "", how: str = "") -> dict | None:
        """The organization's first owner, made by the installer: a person in every group a person may be in
        (``Hub.groups_for_a_person``: nobody changes their own groups, and there is nobody else here to do it for them, so
        without it they could not make the first of what a group's list lets someone make), with the organization's
        ``owner`` relation and its key (``nova/org_key.py``), and then every agent the overlay says is sponsored by ``"first-owner"`` (an agent has no Tapas
        name to be found by, so it is made with the person who is accountable for it). Used for the first visit of
        ``NOVA_TAPAS_OWNER`` or ``NOVA_GATEWAY_OWNER`` and by ``nova init --owner``. None when the organization has a
        policy owner already: whoever that is, and whoever owns it later, keeps the groups they have."""
        from .hub import Invalid, member_ref
        name = " ".join(str(name or "").split())
        if not name:
            raise Invalid("the first owner needs a name")
        installer = {"id": f"tapas:{tapas_id}" if tapas_id else "installer:first-owner", "kind": "installer"}
        roles = self.groups_for_a_person()
        mid = self._free_member_id(_slug(name) or "owner")
        with self.db:
            if self.policy_owner_count() or (tapas_id and self.member_by_tapas(tapas_id)):  # another visit got there first
                return self.member_by_tapas(tapas_id) if tapas_id else None
            self._create_member(installer, {"id": mid, "kind": "person", "name": name, "email": email, "roles": roles,
                                            **({"external_id": tapas_id} if tapas_id else {})})
            if not self.privileged_roles() & set(roles):   # no group of a person's approves changes or manages members
                self.authz.write([("organization:main", "policy_owner", f"member:{mid}"),
                                  ("organization:main", "member_admin", f"member:{mid}")])
            self.authz.write([("organization:main", "owner", member_ref(mid))])
            made = self._make_agents_of_first_owner(installer, mid)
            self.track.append(installer, "member.owner_first", f"member:{mid}",
                              data={"tapas_id": tapas_id or None, "roles": roles, "agents": made,
                                    "by": how or "the person who set the organization up"})
            self._key_goes_to(installer, {"id": mid}, "key.given", {"by": how or "the person who set the organization up"})   # (nova/org_key.py)
            self._assignees_ready()   # what was made while nobody was here is theirs
            self._reporters_ready()
        return self.member(mid)

    def _make_agents_of_first_owner(self, installer: dict, owner_id: str) -> list[str]:
        """The agents and services the overlay (or a module) names with ``"sponsor": "first-owner"``, made now with the first
        owner as their sponsor, unless they are there already."""
        made = []
        for part in self.pack.all_parts() if getattr(self, "pack", None) else []:
            for m in part.members:
                if m.get("sponsor") == self.FIRST_OWNER and not self.db.members.exists({"_id": m["id"]}):
                    self._create_member(installer, {**m, "sponsor": owner_id})
                    made.append(m["id"])
        return made

    def _free_member_id(self, base: str) -> str:
        """``base``, or ``base-2``, ``base-3`` ... the first no member has."""
        mid, n = base, 1
        while self.db.members.get(mid):
            n += 1
            mid = f"{base}-{n}"
        return mid

    # ------------------------------------------------------------------ access requests and invites
    def record_access_request(self, viewer: tapas.Viewer) -> dict:
        """What a Tapas name that is nobody here yet leaves: one open request, whatever the number of visits. A later
        visit refreshes what Tapas says of them (their email, say) and the time, never adds a second."""
        want = {"username": viewer.user, "email": viewer.email, "display": viewer.name, "groups": list(viewer.groups)}
        row = self.db.access_requests.get(viewer.id)
        if row is None:
            row = {"_id": viewer.id, "id": viewer.id, **want, "at": utcnow(), "seen_at": utcnow()}
            with self.db:
                self.db.access_requests.insert(row)
                self.track.append({"id": f"tapas:{viewer.id}", "kind": "visitor"}, "access.requested",
                                  f"tapas:{viewer.id}", data={k: row[k] for k in (*DISPLAY, "at")})
        elif any(row.get(k) != v for k, v in want.items()):
            self.db.access_requests.set(viewer.id, {**want, "seen_at": utcnow()})
            row = {**row, **want}
        return self.access_request_view(row)

    def access_request_view(self, row: dict) -> dict:
        """A request as an admin reads it. ``invited`` says only that its email matches an invite (Tapas says an email
        may be unverified, so it never says the person was invited), with the invite's ``invite_roles`` as a
        suggestion and who made it. ``same_email_requests``: the Tapas names of other open requests that carry the
        same email; ``member_with_email``: the members who have it already. Either says someone may be claiming an
        email that is not theirs."""
        email = str(row.get("email") or "").strip().lower()
        invite = self.db.access_invites.get(email) if email else None
        same, members = [], []
        if email:
            same = [r["id"] for r in self.db.access_requests.find(sort=[("at", 1)])
                    if r["id"] != row.get("id") and str(r.get("email") or "").strip().lower() == email]
            members = [m["id"] for m in self.db.members.find({"email": {"$type": "string"}}, fields=["id", "email"])
                       if str(m["email"]).strip().lower() == email]
        return {**row, "invited": bool(invite), "invite_roles": list((invite or {}).get("roles") or []),
                "invited_by": (invite or {}).get("invited_by"), "same_email_requests": same,
                "member_with_email": members}

    def access_requests(self, actor: dict) -> list[dict]:
        """The open requests, oldest first, for someone who manages members."""
        self.require(actor, "member_admin", "organization:main", "see who asked to be added")
        return [self.access_request_view(r) for r in self.db.access_requests.find(sort=[("at", 1)])]

    def access_invites(self, actor: dict) -> list[dict]:
        """The emails invited ahead, with the roles each was given."""
        self.require(actor, "member_admin", "organization:main", "see the invites")
        return self.db.access_invites.find(sort=[("at", 1)])

    def invite_email(self, actor: dict, email: str, roles: list[str]) -> dict:
        """An admin invites ``email`` ahead, with ``roles``. A visit by someone with that email shows their request as
        matching the invite, with those roles suggested in words (never ticked). It admits no one: the admin does that,
        on the request, and the email is only Tapas's word."""
        from .hub import Invalid
        self.require(actor, "member_admin", "organization:main", "invite people")
        email = str(email or "").strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise Invalid("an invite is for an email address")
        roles = list(dict.fromkeys(str(r) for r in roles or []))
        known = set(self.db.roles.distinct("_id")) - self.undefined_role_ids()
        for r in roles:
            if r not in known:
                raise Invalid(f"there is no group {r!r}")
        with self.db:
            self.db.access_invites.replace({"_id": email, "email": email, "roles": roles, "invited_by": actor["id"],
                                            "at": utcnow()})
            self.track.append(actor, "access.invited", f"tapas-invite:{email}", data={"email": email, "roles": roles})
        return self.db.access_invites.get(email)

    def withdraw_invite(self, actor: dict, email: str) -> None:
        """An invite taken back."""
        self.require(actor, "member_admin", "organization:main", "withdraw invites")
        email = str(email or "").strip().lower()
        with self.db:
            if self.db.access_invites.delete({"_id": email}):
                self.track.append(actor, "access.invite_withdrawn", f"tapas-invite:{email}", data={"email": email})

    def admit_access_request(self, actor: dict, tapas_id: str, roles: list[str], *, name: str = "", mid: str = "",
                             title: str = "", use_invite: bool = False) -> dict:
        """An admin admits a request: a person is added as ``add_member`` adds one (a role that approves changes waits
        for a second policy owner), keyed by the Tapas name. The request is closed. An invite of its email stays,
        for the person it was meant for, until the admin withdraws it, or closes it here with ``use_invite``: the
        email on a request is Tapas's word and may not be the person's own, so admitting one never consumes an invite
        unasked."""
        from .hub import Invalid, NotFound
        self.require(actor, "member_admin", "organization:main", "admit people")
        req = self.db.access_requests.get(tapas_id)
        if not req:
            raise NotFound("there is no open request from that Tapas name")
        if self.member_by_tapas(tapas_id):
            raise Invalid("that Tapas name is a member already")
        name = str(name or "").strip() or req.get("display") or req.get("username") or tapas_id
        mid = str(mid or "").strip() or self._free_member_id(_slug(name) or "member")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", mid):
            raise Invalid("the short id is lower-case letters, digits and dashes")
        with self.db:
            out = self.add_member(actor, {"kind": "person", "id": mid, "name": name, "title": str(title or ""),
                                          "email": req.get("email") or "", "roles": list(roles or []),
                                          "external_id": tapas_id})
            self.db.access_requests.delete({"_id": tapas_id})
            used = bool(use_invite and req.get("email") and self.db.access_invites.delete(
                {"_id": req["email"].strip().lower()}))
            self.track.append(actor, "access.admitted", f"member:{out['id']}",
                              data={"tapas_id": tapas_id, "roles": list(roles or []), "invite_used": used})
        return self.member(out["id"])

    def decline_access_request(self, actor: dict, tapas_id: str, reason: str = "") -> None:
        """An admin declines a request. It is closed and on the track; a later visit asks again."""
        from .hub import NotFound
        self.require(actor, "member_admin", "organization:main", "decline requests")
        if not self.db.access_requests.get(tapas_id):
            raise NotFound("there is no open request from that Tapas name")
        with self.db:
            self.db.access_requests.delete({"_id": tapas_id})
            self.track.append(actor, "access.declined", f"tapas:{tapas_id}",
                              data={"tapas_id": tapas_id, "reason": str(reason or "")[:500]})

    # ------------------------------------------------------------------ signing through Tapas
    def confirm_tapas_signer(self, member: dict, tapas_id: str) -> None:
        """A signature in Tapas mode asks for no passphrase: Tapas signed the person in. What it can say goes on the
        signature event itself (``through``: the Tapas name, and that the person signed in through Tapas: Nova holds no
        token of theirs to check), so the signature covers it. This only says so for the rest of the request, until
        ``App.respond`` ends it; the event is made by whatever signs."""
        from .hub import Denied
        if member.get("kind") != "person":
            raise Denied("only a person signs")
        SIGNED_IN_THROUGH.set({"member": member["id"], "how": "tapas", "tapas_id": tapas_id})

    def confirm_gateway_signer(self, member: dict, name: str, issuer: str, client: str) -> None:
        """As ``confirm_tapas_signer``, behind a cluster's gateway (``NOVA_AUTH=gateway``): the signature event says that
        the person was signed in through the gateway, who they are there (``name``, of a Tapas name's form), and the
        issuer and client of the token Nova checked for this very request."""
        from .hub import Denied
        if member.get("kind") != "person":
            raise Denied("only a person signs")
        SIGNED_IN_THROUGH.set({"member": member["id"], "how": "gateway", "name": name, "issuer": issuer,
                               "client": client})
