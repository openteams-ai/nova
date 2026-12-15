"""People in a Nova that runs as a Tapas app (``docs/plans/nova-in-tapas.md``, Phase 3A).

Tapas's gateway signs a person in and names them (``nova/integrations/tapas.py``). This is what the hub keeps of
that: which member a Tapas name is (``external_id``), the one open **access request** a name that is nobody yet leaves,
the **invites** an admin made ahead by email, the first owner (``NOVA_TAPAS_OWNER``), the same person found over MCP
by the hash Tapas puts in their name, and which of a demo's people each viewer acts as (the demo picker).

Nothing here admits anyone by itself: an email is Tapas's word for who someone is only if its provider verified it, and
Tapas says it may not have, so an invite only fills in what an admin meant, and an admin still admits."""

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
        names, which it does not promise, so a change there refuses calls, never gives them to someone else."""
        from .hub import Denied
        if not issuer or not subject:
            raise Denied("the token names no issuer and subject")
        full = tapas.subject_hash(issuer, subject)
        row = self.db.members.find_one({"tapas_hash": full}, fields=["id"])
        if row:
            found = self.member(row["id"])
        else:  # a member who has a hash of their own is another person with the same start, never this one
            rows = [r for r in self.db.members.find({"external_id": {"$type": "string"}, "kind": "person"},
                                                    fields=["id", "external_id", "tapas_hash"])
                    if not r.get("tapas_hash") and (part := tapas.hex_part(r["external_id"])) and full.startswith(part)]
            if not rows:
                raise Denied("no one here is that Tapas account: an admin adds them when they first open Nova")
            if len(rows) > 1:
                raise Denied("more than one member could be that Tapas account, so none is chosen: an admin sorts it "
                                 "out")
            found = self.member(rows[0]["id"])
            with self.db:
                self.db.members.set(found["id"], {"tapas_hash": full})
                self.track.append(found, "member.tapas_linked", f"member:{found['id']}",
                                  data={"tapas_id": found.get("external_id"), "hash": full})
        if found["status"] != "active":
            raise Denied(f"{found['name']} is switched off")
        return found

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
        """The organization's first owner, made by the installer: a person in the groups that hold ``policy_owner`` and
        ``member_admin``, with the organization's ``owner`` relation, and then every agent the overlay says is
        sponsored by ``"first-owner"`` (an agent has no Tapas name to be found by, so it is made with the person who
        is accountable for it). Used for the first visit of ``NOVA_TAPAS_OWNER`` and by ``nova init --owner``. None when
        the organization has a policy owner already."""
        from .hub import Invalid, member_ref
        name = " ".join(str(name or "").split())
        if not name:
            raise Invalid("the first owner needs a name")
        installer = {"id": f"tapas:{tapas_id}" if tapas_id else "installer:first-owner", "kind": "installer"}

        def granted(rel):
            return {t[2].removeprefix("group:").removesuffix("#member")
                    for t in self.authz.read(obj="organization:main", relation=rel) if t[2].startswith("group:")}
        owners, admins = granted("policy_owner"), granted("member_admin")
        roles = sorted(owners & admins) or sorted(owners | admins)  # one role that does both, else the roles that do
        mid = self._free_member_id(_slug(name) or "owner")
        with self.db:
            if self.policy_owner_count() or (tapas_id and self.member_by_tapas(tapas_id)):  # another visit got there first
                return self.member_by_tapas(tapas_id) if tapas_id else None
            self._create_member(installer, {"id": mid, "kind": "person", "name": name, "email": email, "roles": roles,
                                            **({"external_id": tapas_id} if tapas_id else {})})
            if not roles:
                self.authz.write([("organization:main", "policy_owner", f"member:{mid}"),
                                  ("organization:main", "member_admin", f"member:{mid}")])
            self.authz.write([("organization:main", "owner", member_ref(mid))])
            made = self._make_agents_of_first_owner(installer, mid)
            self.track.append(installer, "member.owner_first", f"member:{mid}",
                              data={"tapas_id": tapas_id or None, "roles": roles, "agents": made,
                                    "by": how or "the person who set the organization up"})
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
    def confirm_tapas_signer(self, member: dict, tapas_id: str, *, picked: bool = False) -> None:
        """A signature in Tapas mode asks for no passphrase: Tapas signed the person in. What it can say goes on the
        signature event itself (``through``: the Tapas name, and that the person signed in through Tapas: Nova holds no
        token of theirs to check), so the signature covers it. This only says so for the rest of the request, until
        ``App.respond`` ends it; the event is made by whatever signs. ``picked``: on a demo, the viewer picked who
        they act as."""
        from .hub import Denied
        if member.get("kind") != "person":
            raise Denied("only a person signs")
        SIGNED_IN_THROUGH.set({"member": member["id"], "how": "tapas", "tapas_id": tapas_id, "picked": bool(picked)})

    # ------------------------------------------------------------------ the demo picker
    def demo_people(self) -> list[dict]:
        """The people a demo viewer may pick: the demo's own switched-on people, never agents or services, and never
        a member with a Tapas name (``external_id``): one admitted through Tapas, or the first owner, is a real person
        who only their own Tapas name signs in as."""
        return [m for m in self.members("person") if m["status"] == "active" and not m.get("external_id")]

    def demo_pick(self, tapas_id: str) -> dict | None:
        """The person this Tapas name acts as, or None: not picked, or the person has gone."""
        row = self.db.demo_picks.get(tapas_id)
        if not row:
            return None
        found = self.db.members.get(row["member"])
        return (self.member(found["id"]) if found and found["kind"] == "person" and found["status"] == "active"
                and not found.get("external_id") else None)

    def set_demo_pick(self, tapas_id: str, mid: str) -> dict:
        """``tapas_id`` acts as person ``mid``, on a demo hub only."""
        from .hub import Denied, Invalid
        if not self.is_demo():
            raise Denied("only an organization made with `nova init --demo` lets a viewer pick who they act as")
        row = self.db.members.get(mid)
        if not row or row["kind"] != "person" or row["status"] != "active" or row.get("external_id"):
            raise Invalid("pick one of the people shown")
        with self.db:
            self.db.demo_picks.replace({"_id": tapas_id, "id": tapas_id, "member": mid, "at": utcnow()})
            self.track.append({"id": f"tapas:{tapas_id}", "kind": "visitor"}, "demo.picked", f"member:{mid}",
                              data={"tapas_id": tapas_id})
        return self.member(mid)

    def clear_demo_pick(self, tapas_id: str) -> None:
        """Signing out: the viewer picks again."""
        with self.db:
            if self.db.demo_picks.delete({"_id": tapas_id}):
                self.track.append({"id": f"tapas:{tapas_id}", "kind": "visitor"}, "demo.unpicked", f"tapas:{tapas_id}",
                                  data={"tapas_id": tapas_id})
