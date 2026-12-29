"""People as records: one record of the type ``Member`` for each member of the organization (a person, an agent or a
service), with the member's id, its history and its comments like any record. Mixed into Hub.

The account (``db.members``) stays the truth for signing in, groups, access and switching off. The record shows of it the
name, the email, the kind, whether it is switched on and an agent's sponsor (the fields ``by`` the account of the core's base
type ``OrganizationMember``), and is written in the same transaction as the account (``_keep_member_record``): both change or
neither does. Nobody else makes, imports, converts or deletes one, whoever they are: a page, the API, a tool, an automation or an
own action. Whoever manages members changes the other fields (the job title, the phone, the manager), and a person those of their
own record that say ``self_change``: the phone, never who their manager is. A job title changed here is copied to the account.

The records are found in Setup, by kind (``nova/setup_space.py``), and go by none of the rules of what is defined there.

``sync_member_records`` makes the type and the records an organization does not have yet, whenever the hub starts and after an
install or an upgrade, and writes nothing when nothing changed.
"""
from __future__ import annotations

from . import remarks, schema
from .groups import HUB

MEMBER_TYPE = "Member"              # the type the records are of: what a reference to a member says already (``Member/<id>``)
MEMBER_BASE = schema.MEMBER_BASE    # the core base type Nova's own fields are in
MEMBER_SCHEME = "access-members"    # who may view them: everyone, which is people; an agent only when a group of its own is listed
MEMBERS_SEEN = (f"scheme:{MEMBER_SCHEME}", "viewer", "group:everyone#member")   # Nova's own entry: no overlay gives it or takes it away
KEYS = ("MBR", "MEMB", "MBRS", "NMBR", "MBRX")   # what the records are keyed by: the first no other type of the organization has
KEPT = ("name", "email", "kind", "status", "sponsor")   # what the account says
MEMBER_KINDS = {"person": "People", "agent": "Agents", "service": "Services"}   # the kinds of account, each with what several are called
CHUNK = 100   # records made in one transaction, when many are
# what the organization's text of the type may say, and what a field of its own may not
_TYPE_SAYS = frozenset({"id", "label", "plural", "extends", "scheme", "title", "short_title", "key", "summary", "order", "field",
                        "screen", "layout", "remark"})
_FIELD_NEVER = ("required", "required_unless", "by", "identifier", "key_code", "rank", "from_file", "min_rows", "live")


def member_type_source(key: str = KEYS[0]) -> str:
    """The text of the type the members' records are of, in the one layout every definition is written in."""
    return remarks.dumps({
        "remark": ["The members' records, one for each person, agent and service (``nova/people.py``). Nova keeps them in step with",
                   "their accounts: nobody makes or deletes one by hand. Its own fields are the core's (``OrganizationMember``); what",
                   "is written here is the organization's."],
        "id": MEMBER_TYPE,
        "label": "Member",
        "plural": "Members",
        "extends": MEMBER_BASE,
        "scheme": MEMBER_SCHEME,
        "title": "{name}",
        "key": key,   # said nowhere a person reads: they are named by their name (``key_shown``)
        "summary": "Someone who works here: a person, an agent or a service.",
        "order": 910,
    })


def is_member_type(rt) -> bool:
    """Whether a record type is of the members' records Nova keeps."""
    return rt is not None and rt.is_a(MEMBER_BASE)


def of_account(row: dict) -> dict:
    """What a member's record shows of their account."""
    return {k: row.get(k) or "" for k in KEPT}


class PeopleMixin:
    def member_ref_of(self, mid: str) -> str:
        return f"{MEMBER_TYPE}/{mid}"

    def accounts_only(self, rtype: str) -> bool:
        """Whether the type names members of whom no records are kept: another name for them, or one the organization has a type of
        its own by. Lists, exports and the chat's tools have nothing of it; the members' records are read like any."""
        return rtype in self.member_types() and not is_member_type(self.record_type(rtype))

    def member_record_type(self) -> schema.RecordType | None:
        """The type the members' records are of, or None: not made yet (an organization being installed), or the organization has a
        type of its own called ``Member``, which is not under the core's base, so no records are kept."""
        rt = self.record_type(MEMBER_TYPE) if self.pack else None
        return rt if is_member_type(rt) else None

    # ------------------------------------------------------------------ the type
    def _member_type_ready(self, actor: dict) -> bool:
        """The type, its scheme and who views it, in force (made once; Nova's own text put right when it moved on, an organization's
        left as it is). False: the organization has a type of its own by that id."""
        row = self._active_row("type", MEMBER_TYPE)
        table, col = self.KINDS["type"]
        if row is None and self.db[table].exists({col: MEMBER_TYPE}):
            return False  # it had one, and retired it
        if row is not None and self.member_record_type() is None:
            return False  # a module's or the organization's own, about something else
        if self.db.data_classes.get(MEMBER_SCHEME) is None:
            self.db.data_classes.insert({"_id": MEMBER_SCHEME, "id": MEMBER_SCHEME, "name": "Members",
                                         "description": "The records of the people, agents and services who work here.",
                                         "module": "", "made_by": None})
        self.authz.write([MEMBERS_SEEN])
        if row is None:
            self._install_put(actor, "", None, "type", MEMBER_TYPE, member_type_source(self._free_member_key()), MEMBER_TYPE)
            self._defs_reset()
        elif row.get("author") == HUB["id"] and not row.get("module") \
                and row["source"] != (src := member_type_source(self.record_type(MEMBER_TYPE).key)):
            self._put_version(actor, "type", MEMBER_TYPE, src, "Kept in step with Nova", "", None, "type.upgraded")
        return self.member_record_type() is not None

    def _free_member_key(self) -> str:
        """The first of ``KEYS`` that no type, record or organization code here has: a type may not take another's."""
        for key in KEYS:
            if not self._key_problems(schema.parse(member_type_source(key))):
                return key
        return KEYS[0]

    def member_type_problems(self, rt: schema.RecordType) -> list[str]:
        """What is wrong with a type under the core's ``OrganizationMember``: it is Nova's one type of members' records, to which an
        organization adds fields. Nova writes a record of it as someone signs in, so nothing in it may stop that."""
        if not is_member_type(rt):
            return []
        if rt.id != MEMBER_TYPE:
            return [f"extends: Nova keeps the records of members itself, as {MEMBER_TYPE}: no other type is under it"]
        own = remarks.loads(rt.source) if rt.source else {}
        out = [f"{k}: a member's record is made and kept by Nova, so its type does not say {k}: add fields to it"
               for k in own if k not in _TYPE_SAYS]
        nova = {f["name"] for f in schema.bases()[MEMBER_BASE].fields}
        for f in own.get("field") or []:
            name = f.get("name") if isinstance(f, dict) else None
            if name in nova:
                out.append(f"field {name}: it is Nova's own: every member's record has it as it is")
            if isinstance(f, dict) and f.get("type") == "attachment":
                out.append(f"field {name}: a member's record keeps no file")
            out += [f"field {name}: {k} is not for a field of a member's record: Nova makes one as someone signs in, knowing only "
                    f"their name and email" for k in _FIELD_NEVER if isinstance(f, dict) and f.get(k) not in (None, False)]
        return out

    # ------------------------------------------------------------------ keeping them in step
    def _keep_member_record(self, mid: str, cause: int | None = None) -> None:
        """The member's record made, or put right, from their account as it is now. Called in the transaction that changes the account,
        with the event that says so (``cause``)."""
        rt = self.member_record_type()
        row = self.db.members.get(mid) if rt is not None else None
        if row:
            self._write_member_record(rt, row, self.records.read(MEMBER_TYPE, mid), cause)

    def member_assignee(self, rec: dict, here=None) -> str | None:
        """Who has a member's record: the person it is about, or an agent's or a service's owner; None when they are switched off.
        ``here``: whether someone works here, when the caller has read it."""
        to = rec.get("id") if rec.get("kind") == "person" else str(rec.get("sponsor") or "").removeprefix("member:")
        return to if (here or self._here)(to) else None

    def _write_member_record(self, rt, row: dict, have: dict | None, cause: int | None) -> str:
        """Nova's own write of a member's record: ``made``, ``changed`` or "" (it says what the account does already). It is a
        version, an event and what an automation may listen for, as any record's; nothing of the organization's own is checked,
        for it is as it was."""
        said = of_account(row)
        with self.db:
            if have is None:
                new = {"id": row["id"], **{k: v for k, v in said.items() if v}, **({"title": row["title"]} if row.get("title") else {})}
                has = self._first_assignee(rt, {"resourceType": MEMBER_TYPE, **new}, HUB, cause)
                asked = next((m for m in (self.set_going_by(cause), has) if self._person(m)), None)
                rec = self.records.create(MEMBER_TYPE, new, **({"assignee": has} if has else {}), **({"reporter": asked} if asked else {}))
                data = {"summary": self.title_for_the_record(rec)}
            else:
                changed = sorted(k for k, v in said.items() if (have.get(k) or "") != v)
                if not changed:
                    return ""
                after = {k: v for k, v in {**have, **said}.items() if v != "" or k not in KEPT}
                rec, data = self.records.update(MEMBER_TYPE, row["id"], after), {"changed": changed}
            what = "created" if have is None else "updated"
            ref = self.member_ref_of(row["id"])
            self._write_version(rt, rec, HUB, None)
            ev = self.track.append(HUB, f"record.{what}", ref, cause=cause, data=data)
            self.engine.on_record(what, rt, rec, have, HUB, ev)
            if have is not None:
                self.following.changed(HUB, ref, rec, cause=ev)
                if (to := self.member_assignee(rec)) and to != self.assignee_of(rec):   # back again, or another owner
                    self._give(HUB, ref, rec, to, cause=ev)
        return "made" if have is None else "changed"

    def sync_member_records(self, actor: dict | None = None) -> dict:
        """The type, and one record for each member, as their accounts say now. Idempotent: returns what it did (``made``,
        ``changed``: ids). Everyone's account is read in one query and their records in another."""
        done: dict[str, list[str]] = {"made": [], "changed": []}
        if not self.pack:
            return done
        actor = actor if actor and actor.get("kind") == "automation" else HUB
        with self._definitions_change():
            if not self._member_type_ready(actor):
                return done
        rt = self.member_record_type()
        rows = self.db.members.find({}, sort="_id")
        have = {r["id"]: r["data"] for r in self.db.records.find({"type": MEMBER_TYPE}, fields=["id", "data"])}
        behind = [r for r in rows if r["id"] not in have
                  or any((have[r["id"]].get(k) or "") != v for k, v in of_account(r).items())]
        for i in range(0, len(behind), CHUNK):
            with self.db:   # read again in the transaction that writes: an account or a record may have changed since
                ids = [r["id"] for r in behind[i:i + CHUNK]]
                kept = self.db.records.get_many(map(self.member_ref_of, ids))
                for row, held in zip(self.db.members.get_many(ids), kept):
                    if what := self._write_member_record(rt, row, held["data"] if held else None, None):
                        done[what].append(row["id"])
        # one from before that someone else was given: theirs, with nothing on the track, for it never was another's to have
        on = {r["id"] for r in rows if r["kind"] == "person" and r["status"] == "active"}
        astray = [(r["id"], to) for r in rows if r["id"] in have and (to := self.member_assignee(r, on.__contains__))
                  and to != self.assignee_of(have[r["id"]])]
        for i in range(0, len(astray), CHUNK):
            with self.db:
                for mid, to in astray[i:i + CHUNK]:
                    self.records.assign(MEMBER_TYPE, mid, to)
        return done

    # ------------------------------------------------------------------ who changes one
    NOT_A_PERSONS = "a member's record is changed by a person who manages members, not by an agent, a service or an automation"

    def member_record_refusal(self, rt, what: str = "made") -> str:
        """Why nobody makes, converts or deletes a member's record."""
        return (f"a member's record is not {what} by hand: Nova keeps one for each person, agent and service, and makes it when "
                f"they join")

    def may_change_members(self, member: dict, ref: str | None = None) -> bool:
        """Whether the member may change anything of the member's record ``ref``, or, with none, of any: whether its form, a value in
        a list and the chat's tool are offered at all. ``member_field_refusal`` says which fields. The type's Edit list is not asked."""
        rt = self.member_record_type()
        if rt is None or member.get("kind") != "person":
            return False
        own = ref is None or ref.partition("/")[2] == member["id"]
        return own and any(f.get("self_change") for f in rt.fields) or self.can(member, "member_admin", "organization:main")

    def member_fields_kept(self, member: dict, ref: str | None, rt, rec: dict | None = None) -> list[str]:
        """The names of the fields of a member's record that the member may not change, on ``ref`` (as it stands: ``rec``) or, with
        none, on any."""
        manages = self.can(member, "member_admin", "organization:main")
        at = ref or self.member_ref_of("" if manages else member["id"])
        return [f["name"] for f in rt.fields if self.member_field_refusal(member, at, f, manages=manages, rec=rec)]

    def member_field_refusal(self, member: dict, ref: str, f: dict, *, manages: bool | None = None, rec: dict | None = None) -> str | None:
        """Why ``member`` may not change the field ``f`` of the member's record ``ref``, or None. ``manages``: whether they manage
        members, when the caller has asked. ``rec``: the record, for what does not go with what it is about."""
        if f.get("by") == "account":
            return (f"{f['label']} is the account's: it is changed where people sign in or on the account, and the record follows")
        if member.get("kind") != "person":
            return self.NOT_A_PERSONS
        if f["name"] == "manager" and rec and rec.get("kind") != "person":
            return "an agent or a service has an owner, not a manager"
        own = ref.partition("/")[2] == member["id"]
        if manages is None:
            manages = self.can(member, "member_admin", "organization:main")
        if own and f["type"] == "member":
            return f"nobody changes their own {schema.mid_sentence(f['label'])}: someone else who manages members does"
        if manages or own and f.get("self_change"):
            return None
        return (f"{f['label']} is changed by whoever manages members" if not own else
                f"{f['label']} is not yours to change: whoever manages members does")

    def _check_member_write(self, member: dict, rt, ref: str, before: dict, after: dict, run_id: str | None) -> None:
        """A change of a member's record, whichever way it is asked (a page, a list, the API, a tool, a workflow, an own action):
        only its fields, each by whom it is for. What signs a member in, gives them groups or access, or switches them off is
        no field of it."""
        from .hub import Denied, Invalid
        keys = {k for k in {*before, *after} if k != "meta" and before.get(k) != after.get(k)}
        fields = [f for f in rt.fields if f["path"].split(".")[0] in keys]
        stray = keys - {f["path"].split(".")[0] for f in fields}
        if stray:
            raise Invalid(f"a member's record has no {', '.join(sorted(stray))}: groups, access, signing in and switching off are "
                          f"changed on the account, by whoever manages members")
        if run_id is not None:
            member = HUB
        person = member.get("kind") == "person"
        manages = person and self.can(member, "member_admin", "organization:main")
        if not person or not manages and ref.partition("/")[2] != member["id"]:   # asked first: a write of nothing is a version too
            raise Denied(self.NOT_A_PERSONS if not person else "a member's record is changed by whoever manages members")
        for f in fields:
            if why := self.member_field_refusal(member, ref, f, manages=manages):
                raise Denied(why)
        for f in fields:
            if f["name"] != "manager" or f["path"] not in after:
                continue
            to = str(after[f["path"]] or "").removeprefix("member:")
            boss = self.db.members.get(to) or {}
            if before.get("kind") != "person":
                raise Invalid("an agent or a service has an owner, not a manager")
            if to == after["id"]:
                raise Invalid("nobody is their own manager")
            if boss and boss.get("status") != "active":
                raise Invalid(f"{boss['name']} is switched off: name a manager who works here")

    def _account_follows(self, ref: str, before: dict, rec: dict) -> None:
        """What the record is the place to change and the account has a copy of: the job title. In the record's transaction."""
        if (before.get("title") or "") != (rec.get("title") or ""):
            self.db.members.set(ref.partition("/")[2], {"title": rec.get("title") or ""})
