"""People as records: one record for each member of the organization, with the member's id, its history and its comments like any
record. Mixed into Hub.

A person's is a ``Person``, an agent's an ``Agent`` and a service's a ``Service``: three types under ``Member``, which no record is made
of. Naming ``Member`` (a field, a path, a gate, a search, a view, a workflow, an overlay) takes in all three, as naming any type takes in
those under it, and what an organization adds to ``Member`` each of them has. Each has the fields that say something of its kind: a person
no owner, an agent and a service no manager, and an agent the model it answers with and how risky the work it does may be. Who may read
one, its key and its workflow are ``Member``'s. An organization that has a type of its own by one of those names keeps it, and Nova's goes by another
(``_free_kind_id``). Records of ``Member`` from before are made ones of their kind at the first start (``_members_by_kind``).

The account (``db.members``) stays the truth for signing in, groups, access, switching off and which kind it is. The record shows of it the
name, the email, the kind, whether it is switched on, an agent's sponsor and what its profile says of it (the fields ``by`` the account of the
core's base type ``OrganizationMember`` and of ``Agent``), and is written in the same transaction as the account (``_keep_member_record``): both change or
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

MEMBER_TYPE = "Member"              # the type of them all, which a reference to a member may name (``Member/<id>``)
KIND_TYPES = {"person": "Person", "agent": "Agent", "service": "Service"}   # the kinds of account, each with the type its records are of
MEMBER_BASE = schema.MEMBER_BASE    # the core base type Nova's own fields are in
MEMBER_SCHEME = "access-members"    # who may view them: everyone, which is people; an agent only when a group of its own is listed
MEMBERS_SEEN = (f"scheme:{MEMBER_SCHEME}", "viewer", "group:everyone#member")   # Nova's own entry: no overlay gives it or takes it away
KEYS = ("MBR", "MEMB", "MBRS", "NMBR", "MBRX")   # what the records are keyed by: the first no other type of the organization has
KEPT = ("name", "email", "kind", "status", "sponsor", "model", "max_risk")   # what the account says
MEMBER_KINDS = {"person": "People", "agent": "Agents", "service": "Services"}   # the kinds of account, each with what several are called
CHUNK = 100   # records made in one transaction, when many are
# what the organization's text of the type may say, and what a field of its own may not
_TYPE_SAYS = frozenset({"id", "label", "plural", "extends", "scheme", "title", "short_title", "key", "summary", "order", "field",
                        "screen", "layout", "remark"})
_KIND_SAYS = _TYPE_SAYS | {"base"}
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


# what each kind says beside its name: what it has none of, and what it alone has
_OF_KIND = {
    "person": {"summary": "A person who works here.", "base": {"sponsor": False}},
    "agent": {"summary": "An agent that works here, and who answers for it.", "base": {"manager": False}, "field": [
        {"name": "model", "label": "Model", "type": "string", "by": "account", "help": "what it answers with, as its profile in force says"},
        {"name": "max_risk", "label": "Highest risk", "type": "choice", "choices": ["low", "medium", "high"],
         "labels": {"low": "Low", "medium": "Medium", "high": "High"}, "by": "account",
         "help": "the riskiest work it does, as its profile in force says"}]},
    "service": {"summary": "A service that works here (a feed, an integration), and who answers for it.", "base": {"manager": False}},
}


def member_kind_source(kind: str, tid: str = "", parent: schema.RecordType | None = None) -> str:
    """The text of the type of one kind's records, under ``Member``, as ``tid`` where the organization has a type of its own by the name. A field
    of its own that ``parent`` (``Member`` as the organization has it) has already, by its name or its label, is left to the organization."""
    one, own, says = kind.capitalize(), tid in ("", KIND_TYPES[kind]), _OF_KIND[kind]
    taken = {w.lower() for f in parent.fields for w in (f["name"], f["label"], f["path"])} if parent is not None else set()
    fields = [f for f in says.get("field", ()) if not {f["name"].lower(), f["label"].lower()} & taken]
    return remarks.dumps({
        "remark": [f"The records of the {MEMBER_KINDS[kind].lower()} who work here (``nova/people.py``). Its fields are ``{MEMBER_TYPE}``'s, less",
                   "what says nothing of this kind; what the organization writes here only this kind has."],
        "id": tid or KIND_TYPES[kind],
        "label": one if own else f"{one} here",
        "plural": MEMBER_KINDS[kind] if own else f"{MEMBER_KINDS[kind]} here",
        "extends": MEMBER_TYPE,
        "summary": says["summary"],
        "order": 911 + list(KIND_TYPES).index(kind),
        "base": says["base"],
        "field": [{"name": "kind", "choices": [kind], "labels": {kind: one}}, *fields],
    })


def kind_ids(kind: str) -> list[str]:
    """What the type of one kind's records may be called, the first that is free."""
    return [KIND_TYPES[kind], f"{MEMBER_TYPE}{KIND_TYPES[kind]}", *(f"{MEMBER_TYPE}{KIND_TYPES[kind]}{n}" for n in range(2, 100))]


def is_member_type(rt) -> bool:
    """Whether a record type is of the members' records Nova keeps."""
    return rt is not None and rt.is_a(MEMBER_BASE)


def names_all(rt) -> bool:
    """Whether a type is ``Member``: no record is of it, and naming it means every member's, so it is offered wherever a type is named (an own
    action, a workflow, a view, a block), and has the chat's tools for them all."""
    return is_member_type(rt) and rt.id == MEMBER_TYPE


def kind_of_type(rt) -> str | None:
    """The kind of member a type's records are of; None of ``Member``, which takes in all of them, and of any other type."""
    kinds = (rt.field("kind") or {}).get("choices") if is_member_type(rt) and rt.id != MEMBER_TYPE else None
    return kinds[0] if kinds and len(kinds) == 1 and kinds[0] in KIND_TYPES else None


def of_account(row: dict) -> dict:
    """What a member's record shows of their account."""
    profile = row.get("profile") or {} if row.get("kind") == "agent" else {}
    said = {"model": str(profile.get("model") or ""), "max_risk": str(profile.get("max_risk") or "low") if profile else ""}
    return {k: said[k] if k in said else row.get(k) or "" for k in KEPT}


def kept_fields(rt) -> list[str]:
    """What a type's records show of the account: the fields that are ``by`` it."""
    return [k for k in KEPT if (f := rt.field(k)) is not None and f["by"] == "account"]


class PeopleMixin:
    # ------------------------------------------------------------------ which type, and which record
    def member_kind_types(self) -> dict[str, str]:
        """The type each kind of member's records are of here, by kind. Empty where no records are kept."""
        if not self.pack:
            return {}
        return self._worked_out(("member kinds",), lambda: {k: t for t, rt in self._types_by_name().items() if (k := kind_of_type(rt))})

    def types_of_members(self) -> list[str]:
        """The types of the members' records Nova keeps: ``Member``, and each kind's. Empty where it keeps none."""
        return [MEMBER_TYPE, *self.member_kind_types().values()] if self.member_record_type() is not None else []

    def types_no_work(self) -> list[str]:
        """The types of the records somebody has that are no work of theirs: the members' own."""
        return [MEMBER_TYPE, *self.member_kind_types().values()]

    def split_types(self) -> dict[str, list[str]]:
        """The types whose records became those of the types under them (``nova/retype.py``): ``Member``'s did."""
        return {MEMBER_TYPE: kinds} if (kinds := [*self.member_kind_types().values()]) else {}

    def member_types(self) -> set[str]:
        """The names a reference to a member may have: what the organization calls them, and each kind of member's records."""
        return (self.pack.member_types() if self.pack else {MEMBER_TYPE}) | set(self.member_kind_types().values())

    def member_ref_of(self, who: str | dict) -> str:
        """The record of a member (their id, or their account when the caller has read it): ``Person/<id>``, ``Agent/<id>``, ``Service/<id>``."""
        row = who if isinstance(who, dict) and who.get("kind") else self.db.members.get(mid := who["id"] if isinstance(who, dict) else who) or {"id": mid}
        return f"{self.member_kind_types().get(row.get('kind') or 'person', MEMBER_TYPE)}/{row['id']}"

    def ref_to_member(self, mid: str) -> str:
        """What a record writes that refers to a member: their record, or what the organization calls them (``member_types``)."""
        kinds = list(self.pack.organization.get("member_types", []) if self.pack else [])
        return f"{kinds[0]}/{mid}" if kinds else self.member_ref_of(mid)

    def own_ref(self, ref: str) -> str:
        """``ref`` by the type its record is of: ``Member/bo``, as anyone may write it, is kept and compared as ``Person/bo``."""
        return (self.resolve_ref(ref) or ref) if ref.partition("/")[0] in self.split_types() else ref

    def references_held(self, rt, rec: dict) -> dict:
        """``schema.with_references_held``, and each reference by ``own_ref``, whoever wrote it."""
        rec = schema.with_references_held(rt, rec)
        said = {to: now for _, to in schema.links(rt, rec) if (now := self.own_ref(to)) != to} if self.split_types() else {}
        return schema.with_each_reference(rt, rec, said) if said else rec

    def members_offered(self, f: dict) -> list[tuple[str, str]]:
        """Who a reference offers of the members, ``(ref, name)`` by name: the people who are switched on, and the agents or the services only
        where the field names their type itself. Of those, with ``roles``, who holds one."""
        kinds, called = {t: k for k, t in self.member_kind_types().items()}, self.member_types()
        held = {m["id"] for r in f.get("roles") or () for m in self.active_holders(r)}
        out = {}
        for t in self.concrete(f.get("target") or ()):
            kind = kinds.get(t, "person")
            if t in called and (kind == "person" or t in f["target"]):
                out.update({f"{t}/{m['id']}": m["name"] for m in self.members(kind) if m["status"] == "active" and (not f.get("roles") or m["id"] in held)})
        return sorted(out.items(), key=lambda x: x[1])

    def accounts_only(self, rtype: str) -> bool:
        """Whether the type names members of whom no records are kept: another name for them, or one the organization has a type of
        its own by. Lists, exports and the chat's tools have nothing of it; the members' records are read like any."""
        return rtype in self.member_types() and not is_member_type(self.record_type(rtype))

    def member_record_type(self) -> schema.RecordType | None:
        """The type all the members' records are under, or None: not made yet (an organization being installed), or the organization has a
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
        return self.member_record_type() is not None and self._member_kinds_ready(actor)

    def _member_kinds_ready(self, actor: dict) -> bool:
        """The type of each kind of member, in force, likewise."""
        have = self.member_kind_types()
        for kind in KIND_TYPES:
            top, tid = self.record_type(MEMBER_TYPE), have.get(kind)
            if tid is None:
                tid = self._free_kind_id(kind)
                self._install_put(actor, "", None, "type", tid, member_kind_source(kind, tid, top), tid)
            else:
                row = self._active_row("type", tid)
                src = member_kind_source(kind, tid, top)
                if row.get("author") != HUB["id"] or row.get("module") or row["source"] == src:
                    continue
                self._put_version(actor, "type", tid, src, "Kept in step with Nova", "", None, "type.upgraded")
            self._defs_reset()
        return len(self.member_kind_types()) == len(KIND_TYPES)

    def _free_kind_id(self, kind: str) -> str:
        """The id of the type of one kind's records: ``Person``, unless the organization has, had, proposed or is to get a type of its own by it,
        or calls one so: what a query or a condition of its own means by the word stays what it means."""
        table, col = self.KINDS["type"]
        words = (w for rt in self.record_types().values() if not is_member_type(rt) for w in (rt.id, rt.label, rt.plural))
        taken = {str(w).lower() for w in (*self.pack.record_types(), *words, *self.type_renames(), *self._former_words())}
        return next(t for t in kind_ids(kind) if t.lower() not in taken and not self.db[table].exists({col: t}) and not self.db.records.exists({"type": t}))

    def _free_member_key(self) -> str:
        """The first of ``KEYS`` that no type, record or organization code here has: a type may not take another's."""
        for key in KEYS:
            if not self._key_problems(schema.parse(member_type_source(key))):
                return key
        return KEYS[0]

    def member_type_problems(self, rt: schema.RecordType) -> list[str]:
        """What is wrong with a type under the core's ``OrganizationMember``: it is Nova's type of the members' records, or of those of one
        kind of member, to which an organization adds fields. Nova writes a record of it as someone signs in, so nothing in it may stop that."""
        if not is_member_type(rt):
            here = self.member_kind_types() if self is not None else {}
            return [f"id: {rt.id} is Nova's own, the type of the {MEMBER_KINDS[k].lower()} who work here: give this type another id"
                    for k, t in here.items() if t == rt.id]
        kind = kind_of_type(rt)
        if rt.id != MEMBER_TYPE and (kind is None or rt.id not in kind_ids(kind) or self is not None and self.member_kind_types().get(kind, rt.id) != rt.id):
            return [f"extends: Nova keeps the records of members itself, as {MEMBER_TYPE}: no other type is under it"]
        own = remarks.loads(rt.source) if rt.source else {}
        out = [f"{k}: a member's record is made and kept by Nova, so its type does not say {k}: add fields to it"
               for k in own if k not in (_KIND_SAYS if kind else _TYPE_SAYS)]
        nova = {f["name"] for f in schema.bases()[MEMBER_BASE].fields}
        novas = {f["name"]: f for f in remarks.loads(member_kind_source(kind, rt.id))["field"]} if kind else {}
        alone = {w.lower(): (f["label"], k) for k, t in (self.member_kind_types() if self is not None and not kind else {}).items()
                 for f in self.record_type(t).fields if f["by"] == "account" and f["name"] not in nova for w in (f["name"], f["label"])}
        for f in own.get("field") or []:   # what one kind's record says already, of the account
            if isinstance(f, dict) and (its := alone.get(str(f.get("name")).lower()) or alone.get(str(f.get("label")).lower())):
                out.append(f"field {f.get('name')}: {schema.a_an(its[1])}'s record has a {its[0]} of Nova's own: give this field another name and label")
        if kind and own.get("base") != _OF_KIND[kind]["base"]:
            out.append(f"base: what {schema.a_an(kind)}'s record has none of is Nova's to say: leave it as it is")
        for f in own.get("field") or []:
            name = f.get("name") if isinstance(f, dict) else None
            if name in novas and f == novas[name]:
                continue
            if name in nova or name in novas:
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
        row = self.db.members.get(mid) if self.member_kind_types() else None
        if row:
            self._write_member_record(row, self.records.read(self._member_type_of(row), mid), cause)

    def _member_type_of(self, row: dict) -> str:
        """The type a member's record is of, by the kind their account says; ``Member`` while there is none for it."""
        return self.member_ref_of(row).partition("/")[0]

    def member_assignee(self, rec: dict, here=None) -> str | None:
        """Who has a member's record: the person it is about, or an agent's or a service's owner; None when they are switched off.
        ``here``: whether someone works here, when the caller has read it."""
        to = rec.get("id") if rec.get("kind") == "person" else str(rec.get("sponsor") or "").removeprefix("member:")
        return to if (here or self._here)(to) else None

    def _write_member_record(self, row: dict, have: dict | None, cause: int | None, quiet: bool = False) -> str:
        """Nova's own write of a member's record: ``made``, ``changed`` or "" (it says what the account does already). It is a
        version, an event and what an automation may listen for, as any record's; nothing of the organization's own is checked,
        for it is as it was. ``quiet``: nothing happened to them, their type only has more to say: it is on the record's track, and sets nothing going."""
        ref = self.member_ref_of(row)
        tid = ref.partition("/")[0]
        rt = self.record_type(tid)
        said = {k: v for k, v in of_account(row).items() if k in kept_fields(rt)}
        with self.db:
            if have is None:
                new = {"id": row["id"], **{k: v for k, v in said.items() if v}, **({"title": row["title"]} if row.get("title") else {})}
                has = self._first_assignee(rt, {"resourceType": tid, **new}, HUB, cause)
                asked = next((m for m in (self.set_going_by(cause), has) if self._person(m)), None)
                rec = self.records.create(tid, new, **({"assignee": has} if has else {}), **({"reporter": asked} if asked else {}))
                data = {"summary": self.title_for_the_record(rec)}
            else:
                changed = sorted(k for k, v in said.items() if (have.get(k) or "") != v)
                if not changed:
                    return ""
                after = {k: v for k, v in {**have, **said}.items() if v != "" or k not in said}
                rec, data = self.records.update(tid, row["id"], after), {"changed": changed}
            what = "created" if have is None else "updated"
            self._write_version(rt, rec, HUB, None)
            ev = self.track.append(HUB, f"record.{what}", ref, cause=cause, data=data)
            if quiet:
                return "changed"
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
            self._members_by_kind(actor)
        rows = self.db.members.find({}, sort="_id")
        have = {r["id"]: r["data"] for r in self.db.records.find({"type": {"$in": self.types_of_members()}}, fields=["id", "data"])}
        shows = {t: kept_fields(self.record_type(t)) for t in self.types_of_members()}
        behind = [r for r in rows if r["id"] not in have
                  or any((have[r["id"]].get(k) or "") != v for k, v in of_account(r).items() if k in shows[self._member_type_of(r)])]
        for i in range(0, len(behind), CHUNK):
            with self.db:   # read again in the transaction that writes: an account or a record may have changed since
                now = self.db.members.get_many([r["id"] for r in behind[i:i + CHUNK]])
                for row, held in zip(now, self.db.records.get_many(map(self.member_ref_of, now))):
                    if what := self._write_member_record(row, held["data"] if held else None, None):
                        done[what].append(row["id"])
        # one from before that someone else was given: theirs, with nothing on the track, for it never was another's to have
        on = {r["id"] for r in rows if r["kind"] == "person" and r["status"] == "active"}
        astray = [(r["id"], to) for r in rows if r["id"] in have and (to := self.member_assignee(r, on.__contains__))
                  and to != self.assignee_of(have[r["id"]])]
        for i in range(0, len(astray), CHUNK):
            with self.db:
                for mid, to in astray[i:i + CHUNK]:
                    self.records.assign(have[mid]["resourceType"], mid, to)
        return done

    def _members_by_kind(self, actor: dict) -> None:
        """Every record of ``Member`` from before the kinds had types of their own, one of its kind from now on: with its id, its key, its history,
        its comments, whoever follows it and whatever refers to it (``split_type``). In the transaction that makes the types: all of it, or none."""
        rows = self.db.records.find({"type": MEMBER_TYPE}, fields=["id", "data"])
        if not rows:
            return
        kinds = {r["id"]: r["kind"] for r in self.db.members.find({}, fields=["id", "kind"])}
        types = self.member_kind_types()
        self.split_type(actor, MEMBER_TYPE, {r["id"]: types.get(kinds.get(r["id"]) or r["data"].get("kind"), types["person"]) for r in rows})
        for row in self.db.members.find({"kind": "agent"}, sort="_id"):   # what only an agent's says, from the start
            self._write_member_record(row, self.records.read(types["agent"], row["id"]), None, quiet=True)

    # ------------------------------------------------------------------ who changes one
    NOT_A_PERSONS = "a member's record is changed by a person who manages members, not by an agent, a service or an automation"

    def member_record_refusal(self, rt, what: str = "made") -> str:
        """Why nobody makes, converts or deletes a member's record."""
        return (f"a member's record is not {what} by hand: Nova keeps one for each person, agent and service, and makes it when "
                f"they join")

    def may_change_members(self, member: dict, ref: str | None = None) -> bool:
        """Whether the member may change anything of the member's record ``ref``, or, with none, of any: whether its form, a value in
        a list and the chat's tool are offered at all. ``member_field_refusal`` says which fields. The type's Edit list is not asked."""
        rt = self.record_type(self.member_kind_types()["person"]) if self.member_kind_types() else None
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
        if none := [schema.mid_sentence(f["label"]) for f in schema.bases()[MEMBER_BASE].fields if f["path"] in stray]:
            raise Invalid(f"{schema.a_an(before.get('kind') or 'person')} has no {' and no '.join(none)}")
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
            if to == after["id"]:
                raise Invalid("nobody is their own manager")
            if boss and boss.get("status") != "active":
                raise Invalid(f"{boss['name']} is switched off: name a manager who works here")

    def _account_follows(self, ref: str, before: dict, rec: dict) -> None:
        """What the record is the place to change and the account has a copy of: the job title. In the record's transaction."""
        if (before.get("title") or "") != (rec.get("title") or ""):
            self.db.members.set(ref.partition("/")[2], {"title": rec.get("title") or ""})
