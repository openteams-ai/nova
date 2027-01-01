"""Groups as records: one record of the core's ``Group`` base type for each group the organization defines, with its
history and comments like any record. Mixed into Hub.

A group is what a role was (it keeps the role's id), defined by the overlay, by a module, or here: a policy owner proposes a new
group with a name and its people, and another approves it, signed (``propose_group``, a policy change of the ``group`` kind:
``nova/policy.py``). Its row says who asked for it (``made_by``), so no upgrade changes it or takes it away. The record is
its page: its name, what it is for and whether only people may be in it. Who is in it is not a field of the record: that
stays in tuples (``group:<id>#member``) and is changed on a person's page, and the record's page shows it
(``group_members``). The records are kept in step with the definitions, not written by hand: ``sync_group_records`` makes
the type and one record for each group, and brings a record up to date when its group's words change, whenever the hub
starts and after an install or an upgrade of the organization or a module (it does nothing when nothing changed).

The records are found in Setup, beside the people (``nova/setup_space.py``), and go by none of the rules of what is defined there.

**One group is Nova's own,** in every organization: Agent sponsors (``SPONSORS``, #773), for people only. Whoever answers for an agent or a
service is in it (``sponsor_refusal``), and leaves it only once nothing they sponsor goes on (``_sponsors_nothing``). It gives no access.
"""
from __future__ import annotations

import re

from . import acting, remarks

GROUP_BASE = "Group"              # the core base type
GROUP_TYPE = "UserGroup"          # the type the records are of, under it
GROUP_SCHEME = "access-groups"    # who may view them: everyone; nobody writes one by hand
GROUPS_SEEN = (f"scheme:{GROUP_SCHEME}", "viewer", "group:everyone#member")   # Nova's own entry: no overlay gives it or takes it away
HUB = {"id": "hub", "kind": "automation", "name": "Nova"}
CHAT_OPENS = ("What the people in it may see and change, their own chats may then too, and what a chat reads goes to the model it runs on. "
              "Which model that is, is set where the chat runs: Nova is not told. Signing, deciding and approving "
              "stay theirs.")   # what "a person's own chat may act with this group" opens, as the page and the approval say it
SPONSORS = "agent-sponsor"        # the group Nova makes itself in every organization: who may answer for an agent or a service
SPONSORS_ARE = {"name": "Agent sponsors", "description": "The people who may answer for an agent or a service, and give it its credentials.",
                "people_only": 1, "agents_only": 0, "made_by": HUB["id"]}


def group_type_source() -> str:
    """The text of the type the group records are of, in the one layout every definition is written in."""
    return remarks.dumps({
        "remark": ["The group records Nova keeps, one for each group the organization defines (``nova/groups.py``). Nobody writes",
                   "one by hand: Nova keeps them in step with the groups' definitions, and a group's members are shown on its page."],
        "id": GROUP_TYPE,
        "label": "Group",
        "plural": "Groups",
        "extends": GROUP_BASE,
        "scheme": GROUP_SCHEME,
        "title": "{name}",   # the list's title column says it: no Name column beside it
        "key": "GRP",   # its own: a key made from the label (GRO) would clash with a type of the organization's, and refuse it
        "summary": "A group of members that access is given to.",
        "order": 900,
    })


class GroupsMixin:
    def group_ref(self, gid: str) -> str:
        return f"{GROUP_TYPE}/{gid}"

    def group_members(self, gid: str) -> list[dict]:
        """Everyone in a group, by name: the members (switched on or off) the tuples put in it."""
        out = []
        for (_, _, s) in self.authz.read(obj=f"group:{gid}", relation="member"):
            row = self.db.members.get(s.split(":", 1)[1])
            if row:
                out.append(self.member(row["id"]))
        return sorted(out, key=lambda m: (m["name"].casefold(), m["id"]))

    def _group_type_ready(self, actor: dict) -> bool:
        """The type, its scheme and who views it, in force (made once, put right if Nova's own text moved on)."""
        row = self._active_row("type", GROUP_TYPE)
        src = group_type_source()
        if row is not None and (row.get("module") or "") != "":
            return True   # a module defined it: its type is the one kept
        table, col = self.KINDS["type"]
        if row is None and self.db[table].exists({col: GROUP_TYPE}):
            return False  # it was retired by two policy owners: Nova does not bring it back
        if self.db.data_classes.get(GROUP_SCHEME) is None:
            self.db.data_classes.insert({"_id": GROUP_SCHEME, "id": GROUP_SCHEME, "name": "Groups",
                                         "description": "The records of the groups the organization defines.",
                                         "module": "", "made_by": None})
        self.authz.write([GROUPS_SEEN])
        if row is None:
            self._install_put(actor, "", None, "type", GROUP_TYPE, src, GROUP_TYPE)
            self._defs_reset()
        elif row["source"] != src and row.get("author") == actor["id"]:
            self._put_version(actor, "type", GROUP_TYPE, src, "Kept in step with Nova", "", None, "type.upgraded")
        return self.record_type(GROUP_TYPE) is not None

    def sync_group_records(self, actor: dict | None = None) -> dict:
        """Make the group type and one record of it for each group, and put each record right with its group's words. A
        group no definition offers any more keeps its record, marked as no longer defined. Idempotent: returns what it
        did (``made``, ``changed``)."""
        done = {"made": [], "changed": []}
        if not self.pack:
            return done
        actor = actor if actor and actor.get("kind") == "automation" else HUB
        with self.db:
            if not self._group_type_ready(actor):
                return done
            gone = self.undefined_role_ids()
            rows = self.db.roles.find({}, sort="name")
            kept = dict(zip((r["id"] for r in rows), self.db.records.get_many(f"{GROUP_TYPE}/{r['id']}" for r in rows)))  # every group's record, in one query
            renamed = GROUP_TYPE in self.records.renames()
            for row in rows:
                gid = row["id"]
                want = {"name": row["name"], "description": row.get("description") or "",
                        "people_only": bool(row.get("people_only")),
                        "agents_only": bool(row.get("agents_only")), "retired": gid in gone}
                ref = self.group_ref(gid)
                have = kept[gid]["data"] if kept.get(gid) else (self.records.read(GROUP_TYPE, gid) if renamed else None)
                if have is None:
                    self.create_record(actor, GROUP_TYPE, {"id": gid, **want})
                    done["made"].append(gid)
                elif any(have.get(k) != v for k, v in want.items() if not (v in ("", False) and have.get(k) in (None, "", False))):
                    self.update_record(actor, ref, want)
                    done["changed"].append(gid)
        return done

    # ------------------------------------------------------------------ Agent sponsors, the group Nova makes itself (#773)
    def keep_sponsors_group(self) -> list[str]:
        """The group, made where it is not there: as an organization is installed, and once when one from before it is opened. Then
        whoever sponsors an agent or a service that is switched on, and the organization's owner, are put in it, so that nothing
        stops. One of the same id that somebody else made is that group from now on, with the people it had. Returns who was put in it;
        nothing the second time."""
        row = self.db.roles.get(SPONSORS)
        if row is not None and row.get("made_by") == HUB["id"]:
            return []
        with self.db:
            if row is None:
                self.db.roles.insert({"_id": SPONSORS, "id": SPONSORS, "module": "", **SPONSORS_ARE})
            else:
                self.db.roles.set(SPONSORS, SPONSORS_ARE)
            self._defs_reset()
            self._drop_non_people(HUB, SPONSORS, "the group is for people only")
            stand = {m["sponsor"] for m in self.db.members.find({"status": "active", "kind": {"$ne": "person"}}, fields=["sponsor"])}
            owners, there = {m["id"] for m in self.organization_owners()}, {m["id"] for m in self.group_members(SPONSORS)}
            put = [m["id"] for m in self.members("person") if m["status"] == "active" and m["id"] in stand | owners and m["id"] not in there]
            self.track.append(HUB, "group.made", self.group_ref(SPONSORS), data={"name": SPONSORS_ARE["name"], "people": put})
            if put:
                self.authz.write([(f"group:{SPONSORS}", "member", f"member:{mid}") for mid in put])
            for mid in put:
                self.track.append(HUB, "member.roles_changed", f"member:{mid}", data={
                    "added": [SPONSORS], "removed": [], "why": "they sponsor an agent or a service" if mid in stand else "the organization's owner"})
        return put

    def may_sponsor(self, mid: str) -> bool:
        """Whether the member is in Agent sponsors."""
        return bool(self.authz.read(obj=f"group:{SPONSORS}", relation="member", subject=f"member:{mid}"))

    def sponsor_refusal(self, who: dict | None) -> str | None:
        """Why ``who`` may not be named the sponsor of an agent or a service, in words with what to do, or None: they may, by themselves too.
        Whether they reach what it does is asked apart (``reach_beyond``)."""
        if not who or who["kind"] != "person" or who["status"] != "active":
            return "a sponsor is an active person"
        if acting.is_model(who):   # the group is for people only: a model that acts for one of them holds nothing of it
            return f"a model that works for {who['name']} does not make them a sponsor: they do that themselves, on a page"
        if not self.may_sponsor(who["id"]):
            return (f"{who['name']} is not in {self._role_name(SPONSORS)}: put them in that group first, or name somebody who is in it. "
                    f"Only the people in it answer for an agent or a service")
        return None

    def _sponsors_nothing(self, target: dict) -> None:
        """Refuses taking someone out of Agent sponsors while an agent or a service of theirs is switched on: each has a new sponsor
        first, or stops, as when a person is switched off (``Hub._dependents_plan``)."""
        from .hub import Invalid
        deps = self.dependents(target["id"])
        if deps:
            raise Invalid(f"{target['name']} sponsors {', '.join(d['name'] for d in deps)}, so stays in {self._role_name(SPONSORS)} for now: "
                          f"give each a new sponsor first, or switch it off, on its own page",
                          [f"{d['name']} needs a new sponsor, or to be switched off" for d in deps])

    # ------------------------------------------------------------------ a new group, made here
    GROUPS_HREF = "/settings/access?by=group"   # where a proposed group is read and approved

    def _new_group_id(self, name: str) -> str:
        """An id for a group of this name that nothing here uses yet: no group, and no list or definition that would give it
        something the moment it is there."""
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:36].strip("-") or "group"
        base = base if base[0].isalpha() else f"group-{base}"
        n, gid = 1, base
        while not self._group_id_free(gid):
            n += 1
            gid = f"{base}-{n}"
        return gid

    def _group_id_free(self, gid: str) -> bool:
        return not (gid == "everyone" or self.db.roles.exists({"_id": gid}) or gid in self.pack.role_ids()
                    or self.authz.read(obj=f"group:{gid}") or self.authz.read(subject=f"group:{gid}#member"))

    def _group_people(self, people, by: str) -> list[dict]:
        """The people a new group starts with. Not those who approve changes: nobody proposes or approves a group they are put in
        themselves (``set_roles``, ``approve_roles``), so they are added on their own page, as today; but for whoever holds the organization's
        key (``nova/org_key.py``), in one they propose themselves (``by``)."""
        from .hub import Invalid
        out = []
        for mid in dict.fromkeys(str(x) for x in people or [] if str(x)):
            row = self.db.members.get(mid)
            if row is None or row["kind"] != "person" or row["status"] != "active":
                raise Invalid(f"{(row or {}).get('name') or mid} is not a person who is switched on here")
            m = self.member(mid)
            if self.is_listed(m, "policy_owner", "organization:main") and not (mid == by and mid == (self.key_holder() or {}).get("id")):
                raise Invalid(f"{m['name']} approves changes here: put them in the group on their own page, once it is made")
            out.append(m)
        return out

    def propose_group(self, actor: dict, name: str, description: str = "", people=(), *, people_only: bool = False,
                      agents_only: bool = False, note: str = "") -> dict:
        """Propose a new group with its people. It may do nothing until a list names it: that is a change of its own, on an Access
        tab. A second policy owner approves it (the organization's owner may alone, with a reason)."""
        from .hub import Invalid
        self._may_propose(actor, "group")
        name, description = " ".join(str(name or "").split()), " ".join(str(description or "").split())[:300]
        if not name or len(name) > 80:
            raise Invalid("a group needs a name of at most 80 characters")
        if name.casefold() in {n.casefold() for n in self.group_names().values()}:
            raise Invalid(f"there is a group called {name} already")
        if people_only and agents_only:
            raise Invalid("a group is for people only or for agents only: both would leave nobody who can be in it")
        if agents_only and list(people or ()):
            raise Invalid("only agents can be in this group, so choose no people: put its agents in it on their own pages, once it is made")
        payload = {"name": name, "description": description, "people_only": bool(people_only), "agents_only": bool(agents_only),
                   "people": [m["id"] for m in self._group_people(people, actor["id"])]}
        from .setup_flow import RULES   # (it imports this module)
        return self._policy_propose(actor, "group", self._new_group_id(name), payload, note,
                                    f"A new group waits for your approval: {name}",
                                    f"{actor.get('name') or actor['id']} proposed a new group, {name}. {self.approver_of(RULES, True)} "
                                    f"approves it, on Who may do what, in Setup.", self.GROUPS_HREF)

    def chat_opening_refusal(self, gid: str) -> str | None:
        """Why a person's own chat cannot be let act with a group, in words, or None: it is a group for people only that a definition
        offers, and not Nova's own of agent sponsors (who answers for an agent is a person's own matter)."""
        row = self.db.roles.get(gid) if gid else None
        if not row or gid in self.undefined_role_ids():
            return "there is no such group"
        if not row.get("people_only"):
            return "only a group for people only is closed to chats"
        if gid == SPONSORS:
            return "the agent sponsors are for people themselves, not their chats"
        return None

    def propose_group_chat(self, actor: dict, gid: str, opened: bool, note: str = "") -> dict:
        """Propose that a person's own chat may (or no longer may) act with a group for people only. Approved as a new group is."""
        from .hub import Invalid
        self._may_propose(actor, "group_chat")
        if why := self.chat_opening_refusal(gid):
            raise Invalid(why)
        row = self.db.roles.get(gid)
        if bool(row.get("chat_may_act")) == bool(opened):
            raise Invalid("a person's own chat may act with this group already" if opened else "a person's own chat does not act with this group")
        from .setup_flow import RULES   # (it imports this module)
        name = row.get("name") or gid
        return self._policy_propose(actor, "group_chat", gid, {"open": bool(opened), "name": name}, note,
                                    f"A change to the group {name} waits for your approval",
                                    f"{actor.get('name') or actor['id']} proposed a change to what chats may do with the group {name}. "
                                    f"{self.approver_of(RULES, True)} approves it, on Who may do what, in Setup.", self.GROUPS_HREF)

    def _group_chat_words(self, row: dict) -> dict:
        p = row["payload"]
        if p["open"]:
            return {"title": f"Let chats act with the group {p['name']}",
                    "lines": ["A person's own chat may act with this group.", CHAT_OPENS]}
        return {"title": f"Stop chats acting with the group {p['name']}",
                "lines": ["A person's own chat no longer acts with this group: it is left out of what their chat may see and change."]}

    def _apply_group_chat(self, actor: dict, row: dict) -> None:
        from .hub import Invalid
        gid, opened = row["key"], bool(row["payload"]["open"])
        if why := self.chat_opening_refusal(gid):
            raise Invalid(why)
        self.db.roles.set(gid, {"chat_may_act": 1 if opened else 0})
        self._defs_reset()
        self.track.append(actor, "group.chat_opened" if opened else "group.chat_closed", self.group_ref(gid), data={"asked_by": row["author"]})

    def _group_words(self, row: dict) -> dict:
        p = row["payload"]
        lines = ([f"What it is for: {p['description']}"] if p["description"] else []) + [
            "In it: " + (", ".join(self.member_name_of(m) for m in p["people"]) or "nobody yet"),
            "Only people may be in it, never an agent or a service." if p["people_only"]
            else "Only agents and services can be in it, never a person." if p.get("agents_only")
            else "An agent or a service may be put in it too.",
            "It may do nothing until a list names it: in a permission specification or on a workflow's Access tab, a change of its own."]
        return {"title": f"A new group, {p['name']}", "lines": lines}

    def _apply_group(self, actor: dict, row: dict) -> None:
        """The approved group: its row, its people (each on the track as any change of their groups is) and its record."""
        from .hub import Denied, Invalid
        gid, p = row["key"], row["payload"]
        if not self._group_id_free(gid) or p["name"].casefold() in {n.casefold() for n in self.group_names().values()}:
            raise Invalid(f"there is a group {p['name']} now: propose this again")
        if actor["id"] in p["people"] and not self.with_key(actor, "member", f"group:{gid}"):   # (alone or not: the rule of ``approve_roles``)
            raise Denied("nobody approves a group they are put in themselves")
        people = self._group_people(p["people"], row["author"])
        self.db.roles.insert({"_id": gid, "id": gid, "name": p["name"], "description": p["description"], "module": "",
                              "people_only": 1 if p["people_only"] else 0, "agents_only": 1 if p.get("agents_only") else 0, "made_by": row["author"]})
        self._defs_reset()
        self.track.append(actor, "group.made", self.group_ref(gid),
                          data={"name": p["name"], "people": p["people"], "asked_by": row["author"]})
        for m in people:
            self._apply_roles(actor, m["id"], set(m["roles"]), {*m["roles"], gid}, approved_from=row["author"])
        self.sync_group_records()
