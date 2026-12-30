"""Who has a record: its assignee.

Every record has one, a space as much as a task, whatever its type: it is the core's, kept beside the record's place and the
workflow it follows, not in its fields. It is a person, never an agent, and it gives no right.

- It is never empty. Whoever makes a record has it, until someone chooses another. What an agent or an automation makes
  goes to whoever has the record above it, and so on up to the space's; with nobody there, to who the agent works for or
  whoever set the automation going, and last to the organization's owner. Someone who cannot open it is passed over
  (``_first_assignee``).
- It says who has the record now: when a step of the record's own workflow gives the work to a person, or a person takes
  that work, the record is theirs (``work_given``). Work spread over several people at once, and work of another workflow
  about the record, change nothing.
- Only a person who can open the record is given it (``may_be_given``). Someone it is withheld from says nothing about who has it, though
  they may write its type: the people offered would tell them who can open it (``assign_refusal``).
- Changing it writes no version, as a move to another place writes none: the record says nothing different, and its
  signatures stand. The track has it (``record.assigned``), and History shows it.
- A type whose records name a person for this already says so in one line, ``"assignee": "keeper"``: that field is the
  record's assignee, so there are never two. Changing it is then an edit of the record like any other, and no step of a
  workflow writes it. Left empty, or naming someone who has left, the record is still with someone.
- When a person is switched off, each record they had goes to whoever has the one above it (``_records_passed_on``).
- The record of a member (``nova/people.py``) is with the person it is about, and an agent's or a service's with its owner, by
  their account: nobody gives it to another, and it is no work of theirs.

A record of a store other than Nova's own has none.
"""
from __future__ import annotations

from . import notices, schema
from .authz import SCHEME_RELATIONS
from .definition_records import is_definition_type
from .module_records import is_module_type
from .people import is_member_type
from .setup_space import is_setup_type
from .owners import MAX_OWNER_DEPTH
from .store import ASC

NOT_THEM = "It cannot be given to them: "


class AssigneesMixin:
    """Who has each record. ``Hub`` is built on it."""

    RECORDS_ASSIGNED = "records_assigned"   # the field each type named for it when its records were last looked at

    @staticmethod
    def assignee_of(rec: dict | None) -> str | None:
        """The id of the person who has the record; None for one in another store."""
        return ((rec or {}).get("meta") or {}).get("assignee")

    def _here(self, mid: str | None) -> bool:
        """Whether ``mid`` is a person who is switched on: nobody else has a record."""
        m = self.db.members.get(mid) if mid else None
        return bool(m) and m["kind"] == "person" and m["status"] == "active"

    def named_assignee(self, rec: dict, rt=None) -> str | None:
        """The person the record names in the field its type says is its assignee, when they are switched on; None when its
        type names no field, or the field names nobody. The record store asks it of every record it writes."""
        rt = rt or self.record_type_for_reading(rec.get("resourceType") or "")
        v = schema.first(rec, rt.assignee) if rt is not None and rt.assignee else None
        mid = v.removeprefix("member:") if isinstance(v, str) else None
        return mid if self._here(mid) else None

    # ------------------------------------------------------------------ who has it, when nobody was chosen
    def _first_assignee(self, rt, rec: dict, actor: dict | None = None, cause: int | None = None, ref: str | None = None,
                        run_id: str | None = None) -> str | None:
        """Who has a record nobody was chosen for: whoever makes it, a person; else whoever has the record above it, the
        nearest first; else who the agent works for, or whoever set the automation going; else whoever answers for the
        organization (``_answering_people``). One who cannot open it is passed over, unless nobody can (``ref``: the record,
        when it is kept already; a new one is asked of by its type)."""
        if not hasattr(self.records, "assign"):
            return None
        own = self.member_assignee(rec) if is_member_type(rt) else None
        if own or actor and not is_member_type(rt) and self._here(actor.get("id")):
            return own or actor["id"]

        def opens(m: dict) -> bool:
            return self.following.may_read(m, ref) if ref else self.may_read(m, rt.id)
        for mid in self._above_and_behind(rt, rec, actor, cause, run_id):
            if self._here(mid) and opens(self.member(mid)):
                return mid
        last = self._answering_people()
        return next((m["id"] for m in last if opens(m)), last[0]["id"] if last else None)

    def _with_first(self, rt, rec: dict, actor: dict, cause: int | None, run_id: str | None) -> dict:
        """What a write of a record that is with nobody yet gives the store: ``{"assignee": id}``, or nothing."""
        has = self._first_assignee(rt, rec, actor, cause, run_id=run_id)
        return {"assignee": has} if has else {}

    def _above_and_behind(self, rt, rec: dict, actor: dict | None, cause: int | None, run_id: str | None):
        seen, at, art = set(), rec, rt
        while len(seen) < MAX_OWNER_DEPTH:
            ref, up = self._owner_record(at, art)
            if up is None and art is not None:
                ref, up = self.resolve_record(self.parent_of(art, at))
            if up is None or ref in seen:
                break
            seen.add(ref)
            yield self.assignee_of(up)
            at, art = up, self.record_type_for_reading(up["resourceType"])
        if actor:
            yield (self.db.members.get(actor.get("id")) or {}).get("sponsor")
        yield self.set_going_by(cause, run_id)

    def set_going_by(self, cause: int | None, run_id: str | None = None) -> str | None:
        """Whose act set an automation going: back from the event ``cause`` through what automations did, to the first act of a
        member. What a workflow's own step writes names no cause, only its run (``run_id``): it goes on from what started that.
        None when nobody's act did (a schedule)."""
        seen = set()
        while len(seen) < 60:
            if not isinstance(cause, int):
                cause, run_id = ((self.db.runs.get(run_id) if run_id else None) or {}).get("root_event"), None
            if not isinstance(cause, int) or cause in seen:
                return None
            seen.add(cause)
            ev = self.db.events.find_one({"seq": cause}, fields=["actor", "actor_kind", "cause", "run_id"])
            if ev is None or ev.get("actor_kind") != "automation":
                return ev["actor"] if ev else None
            cause, run_id = ev.get("cause"), ev.get("run_id")
        return None

    def _answering_people(self) -> list[dict]:
        """Everyone here, whoever answers for what is with nobody first: the organization's owner, its policy owners, the others."""
        people, owners = [m for m in self.members("person") if m["status"] == "active"], {m["id"] for m in self.organization_owners()}
        return sorted(people, key=lambda m: (m["id"] not in owners, not self.is_listed(m, "policy_owner", "organization:main")))

    # ------------------------------------------------------------------ choosing someone
    def may_be_given(self, ref: str, to: str) -> str | None:
        """Why the record cannot be with ``to``, in words, or None: a person, switched on, who can open it."""
        m = self.db.members.get(to)
        if not m or m["kind"] != "person":
            return f"{(m or {}).get('name') or to} is not a person: a record is with a person"
        if m["status"] != "active":
            return f"{m['name']} is switched off"
        if not self.following.may_read(self.member(to), ref):
            return f"{m['name']} cannot open this record"
        return None

    def assignable_people(self, ref: str) -> list[dict]:
        """The people the record may be given to: switched on, and able to open it."""
        return [m for m in self.members("person") if m["status"] == "active" and self.following.may_read(m, ref)]

    def assign_refusal(self, member: dict, rt, rec: dict) -> str | None:
        """Why ``member`` may not say who has the record, or None. Whoever may edit records of its type may, in any state of it,
        and whoever has it; where a field of the type says it, whoever may edit that field as the record stands. A definition's
        record, which nobody edits, is a policy owner's to give, and whoever's its scheme lets edit. Nobody it is withheld from may."""
        if not hasattr(self.records, "assign"):
            return "it is kept in a store that does not say who has a record"
        if self.deleted_mark(rec):
            return "it was deleted"
        if is_member_type(rt):
            return "a person has their own record, and the owner of an agent or a service has its"
        if untold := self.untold(member, rec):   # the people who can open it are nothing to tell one who can't
            return untold[:1].lower() + untold[1:]
        if rt.assignee:
            f = next(f for f in rt.fields if f["path"] == rt.assignee)
            return self.edit_refusal(member, rt, f"{rec['resourceType']}/{rec['id']}", rec) or self.field_refusal(member, rt, f, rec)
        if self.assignee_of(rec) == member["id"] or self.listed(member, "edit", rec):
            return None
        if (is_definition_type(rt) or is_module_type(rt) or is_setup_type(rt)) and member.get("kind") == "person" and (
                self.can(member, SCHEME_RELATIONS["edit"], self.lists_for(rt.id, rec)) or self.is_policy_owner(member)):   # (whoever is on the list, though only Nova writes it)
            return None
        return f"{member['name']} may not write {self.records_words(rt.id)}"

    def assign(self, member: dict, ref: str, to: str, *, cause: int | None = None) -> dict:
        """Give the record to the person ``to``. No version is written and nothing it says changes: its signatures and approvals
        stand. Work of its own workflow that is in another person's hands goes with it (``Engine.take_over``, by its own
        rules), so the record and the work are never with two people; work that waits for a group goes with it too where they
        may do it and ``member`` may give it. Where a field of its type is its assignee, that field is edited. Refused in
        words, and nothing is written. Returns the record as the member may read it. ``cause``: the event that asked for it."""
        from .hub import Denied, Invalid, NotFound
        ref = self.resolve_ref(ref) or ref
        rtype, _, rid = ref.partition("/")
        to = str(to or "").removeprefix("member:")
        with self.db:
            before = self.records.read(rtype, rid)
            if not before:
                raise NotFound(f"there is no {ref}")
            rt = self.type_for(self._type(rtype), before)
            self._check_reach_before(member, rt, ref, before)
            why = self.assign_refusal(member, rt, before)
            if why:
                raise (Invalid if self.deleted_mark(before) else Denied)(f"You cannot say who has this: {why}")
            why = self.may_be_given(ref, to)
            if why:
                raise Invalid(f"{NOT_THEM}{why}.")
            if rt.assignee and self.named_assignee(before, rt) != to:
                return self.update_record(member, ref, schema.put(before, rt.assignee, to), cause=cause)
            if not rt.assignee:   # (there, who has the record and who does a step of it are not the same question)
                self._work_goes_too(member, rt, ref, to)
            now = self.records.read(rtype, rid)
            if self.assignee_of(now) != to:
                self._give(member, ref, now, to, cause=cause)
        return self.face_of(member, self.records.read(rtype, rid))

    def assign_by_workflow(self, actor: dict, ref: str, to: str, *, run_id: str | None = None, cause: int | None = None) -> bool:
        """A workflow's automation gives the record to the person ``to`` (``record.assign``), by the rules of a person who does: they
        are here and can open it. Work of its own workflow in someone else's hands is theirs to finish, so it is refused then: the
        record and the work are never with two people. False when they had it already. Refused in words, and nothing is written."""
        from .hub import Invalid, NotFound
        rtype, _, rid = ref.partition("/")
        with self.db:
            before = self.records.read(rtype, rid)
            if not before:
                raise NotFound(f"there is no {ref}")
            rt = self.type_for(self._type(rtype), before)
            why = "it was deleted" if self.deleted_mark(before) else \
                "a person has their own record, and the owner of an agent or a service has its" if is_member_type(rt) else \
                self.may_be_given(ref, to)
            if why:
                raise Invalid(f"{NOT_THEM}{why}.")
            if (self.named_assignee(before, rt) or self.assignee_of(before)) == to:
                return False
            row = self._own_work(rt, ref)
            has = self.engine.holder(self.engine.item(row["_id"])) if row and not rt.assignee else None
            if has and has != to:
                raise Invalid(f"{NOT_THEM}{self.member(has)['name']} has the work on it now, and it goes with the record.")
            if rt.assignee:
                self.update_record(actor, ref, schema.put(before, rt.assignee, to), run_id=run_id)
            else:
                self._give(actor, ref, before, to, cause=cause, run_id=run_id)
        return True

    def stays_with(self, actor: dict, ref: str, why: str, *, run_id: str | None = None, cause: int | None = None) -> str:
        """A workflow meant to give the record to someone who can't have it, and goes on (``record.assign`` with ``or_stay``): the track
        says that it stayed, with whom and why, and so does History. Returns why, in words that stand alone."""
        why = why.removeprefix("record.assign: ").removeprefix(NOT_THEM).rstrip(".")
        rtype, _, rid = ref.partition("/")
        rec, rt = self.records.read(rtype, rid) or {}, self.record_type_for_reading(rtype)
        has = rt is not None and self.named_assignee(rec, rt) or self.assignee_of(rec)
        self.track.append(actor, "record.stayed", ref, cause=cause, run_id=run_id, data={"with": has, "why": why})
        return why

    def _own_work(self, rt, ref: str) -> dict | None:
        """The piece of work the record's own workflow has under way on it, that goes from one step's people to the next's."""
        run = self.db.runs.find_one({"record": ref, "workflow_id": (rt.workflow or {}).get("id"), "status": "running"},
                                    fields=["item"]) if rt.workflow else None
        item = self.db.items.get(run["item"]) if run and run.get("item") else None
        return item if item and item["kind"] in ("task", "gate") and item["status"] in ("open", "claimed") else None

    def _work_goes_too(self, member: dict, rt, ref: str, to: str) -> None:
        from .hub import Invalid
        row = self._own_work(rt, ref)
        item = self.engine.item(row["_id"]) if row else None
        has = self.engine.holder(item) if item else None
        if item is None or has == to or has and (self.db.members.get(has) or {}).get("kind") != "person":
            return
        may = self.engine.may_reassign(member, item)
        fits, why = self.engine.eligibility(self.member(to), {**item, "status": "open", "claimed_by": None, "assignee": None})
        if has and not (may and fits):
            why = self.engine.reassign_refusal(member, item) if not may else f"{self.member(to)['name']} cannot do it: {why}"
            raise Invalid(f"{self.member(has)['name']} has the work on it now, \u201c{self.engine.what(self.engine.item_told(member, item))}\u201d, and it goes with "
                          f"the record. {why}.")
        if may and fits:
            self.engine.take_over(member, item["id"], f"the record is with {self.member(to)['name']} now", to=to, with_record=True)

    def _give(self, actor: dict, ref: str, rec: dict, to: str, *, cause: int | None = None, run_id: str | None = None,
              tell: bool = True) -> int:
        """The record is with ``to`` from now on: no version, one event. They are told (``nova/given.py``), unless not ``tell``."""
        self.records.assign(rec["resourceType"], rec["id"], to)
        seq = self.track.append(actor, "record.assigned", ref, cause=cause, run_id=run_id,
                                data={"from": self.assignee_of(rec), "to": to})
        self.given.changed(actor, ref, self.assignee_of(rec), seq, tell=tell)
        return seq

    # ------------------------------------------------------------------ the workflow's steps
    def work_given(self, run_id: str, item_id: str, person: str | None, actor: dict, cause: int | None) -> None:
        """A step gave its work to ``person``, or they took it: when it is the one piece of work the record's own workflow has
        under way, the record is with them. Not when a field of its type says who has it."""
        run = self.db.runs.get(run_id) or {}
        ref = str(run.get("record") or "")
        if run.get("item") != item_id or "/" not in ref or not self._here(person):
            return
        rec = self.records.read(*ref.split("/", 1))
        rt = self.record_type(ref.split("/", 1)[0]) if rec else None
        rt = self.type_for(rt, rec) if rt is not None else None
        if rt is None or rt.assignee or not hasattr(self.records, "assign") or (rt.workflow or {}).get("id") != run["workflow_id"] \
                or self.assignee_of(rec) == person or not self.following.may_read(self.member(person), ref):
            return
        self._give(actor, ref, rec, person, cause=cause, run_id=run_id)

    # ------------------------------------------------------------------ someone leaves
    def records_with(self, mid: str) -> int:
        """How many records are with this member, those of members aside (their own is no work of theirs)."""
        return self.db.records.count({"assignee": mid, "type": {"$nin": self.types_no_work()}})

    def _records_passed_on(self, mid: str, actor: dict, cause: int | None) -> int:
        """``mid`` was switched off: each record they still had is with whoever has the one above it. How many there were. (A field
        that names them is left as it is: what the record says, and what was signed, does not change because they left.)"""
        rows, went = self.db.records.find({"assignee": mid}, fields=["_id"], sort="_id"), {}
        for row in rows:
            rec = self.records.read(*row["_id"].split("/", 1))
            rt = self.record_type_for_reading(rec["resourceType"])
            to = self._first_assignee(rt, rec, ref=row["_id"]) if rt is not None else None
            if to:
                self._give(actor, row["_id"], rec, to, cause=cause, tell=False)
                went[row["_id"]] = to
        if went:
            self.given.passed_on(actor, notices.who(self.member(mid)), went, cause)
        return len(rows)

    # ------------------------------------------------------------------ records from before
    def _assignees_ready(self) -> None:
        """Every record is with someone: those made before records had an assignee, or before there was anyone, are given one,
        and those of a type that now names a field for it are with whoever the field names. No version, nothing on the track
        and nobody told: nothing changed hands. Run when the hub opens and after a change of the types."""
        if not hasattr(self.records, "assign"):
            return
        was, now = self.db.get_setting(self.RECORDS_ASSIGNED), {t: rt.assignee for t, rt in self.record_types().items() if rt.assignee}
        named = [t for t, path in now.items() if was is not None and was.get(t) != path]
        if was == now and not self.db.records.exists({"assignee": None}):
            return
        with self.db:
            for row in self.db.records.find({"type": {"$in": named}}, fields=["type", "id", "data", "assignee"]) if named else []:
                to = self.named_assignee(row["data"])
                if to and to != row.get("assignee"):
                    self.records.assign(row["type"], row["id"], to)
            self._give_assignees()
            self.db.set_setting(self.RECORDS_ASSIGNED, now)

    def _give_assignees(self, chunk: int = 500) -> int:
        """Give a person to each record that is with nobody: the one its field names, else whoever made it, else whoever has the
        record above it. How many were given one."""
        if not self._answering_people():
            return 0   # nobody is here yet
        n, last = 0, ""
        while True:
            rows = self.db.records.find({"_id": {"$gt": last}, "assignee": None}, fields=["_id"], sort=[("_id", ASC)], limit=chunk)
            if not rows:
                return n
            for row in rows:
                n += self._give_first(row["_id"], set())
            last = rows[-1]["_id"]

    def _give_first(self, ref: str, asked: set) -> int:
        rec = self.records.read(*ref.split("/", 1))
        rt = self.record_type_for_reading(rec["resourceType"]) if rec else None
        if rt is None or self.assignee_of(rec) or ref in asked:
            return 0
        asked.add(ref)
        first = self.db.record_versions.find_one({"type": rec["resourceType"], "id": rec["id"]}, sort=[("version", ASC)], fields=["actor"])
        maker = {"id": (first or {}).get("actor")}
        to = self.named_assignee(rec, rt)
        if not to and not self._here(maker["id"]):   # the one above first: it may be with nobody yet either
            up = self._owner_record(rec, rt)[0] or self.resolve_ref(self.parent_of(rt, rec))
            if up:
                self._give_first(up, asked)
        to = to or self._first_assignee(rt, rec, maker, ref=ref)
        if to:
            self.records.assign(rec["resourceType"], rec["id"], to)
        return 1 if to else 0
