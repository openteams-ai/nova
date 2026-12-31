"""Setup: the one space that holds how the organization works. Mixed into Hub.

Nova makes it with the organization, and it is always there: one record (``SETUP_REF``) of a type of Nova's own under the core's
``SetupSpace`` base. It holds a record of each definition the organization runs by (``nova/definition_records.py``); every other space only
points at what it uses. The records of who works here, the people, agents and services (``nova/people.py``) and the groups
(``nova/groups.py``), are found in it too.

A record that no space holds is found in it as well (:meth:`SetupSpaceMixin.types_in_no_space`): an agency, a watched page, a type of the
organization's own that no space was given.

So there are two questions, and each has a name of its own:

* **Is it found there?** (:meth:`SetupSpaceMixin.types_found_in_setup`, :meth:`SetupSpaceMixin.found_in_setup`): Setup's page lists it, its own page
  stands in Setup, and a search of what is under Setup finds it. The definitions are, and so are who works here and what no space holds. It says
  nothing of who may do what.
* **Does it go by Setup's rules?** (:meth:`SetupSpaceMixin.types_ruled_by_setup`, :meth:`SetupSpaceMixin.ruled_by_setup`): the definitions do, and
  nothing else. Who works here does not, and nor does a record that no space holds: who may read, make, change, move, limit and delete it, and what
  an automation may do with it, is said where its type says it (its access lists and its workflow; of who works here ``nova/people.py`` and
  ``nova/groups.py``). Everybody reads Setup, which gives nobody a name they could not read before.

What holds for everything that goes by Setup's rules, whatever it is:

* Nothing the organization automates has to do with it: no workflow, schedule, own action or import is about one, and a step of a workflow
  in another space that reaches for one is refused. Otherwise an automation could change the rules it runs by. Nova's own steps, which
  nobody edits, are not among these: they write past the checks that ask (``definition_records``).
* Nobody makes, renames, hides, empties or deletes the space, by hand, by import or in the chat.
* Only a type Nova put there goes by them. A kind of definition that is a record itself says ``"owner": ["Setup"]`` in the text Nova installs
  it with (:data:`KEPT`), and all of this holds for it with no change here, as for the specifications (``nova/specifications.py``); no type of the
  organization's or a module's own says so.

An organization that has a type of its own called ``Setup`` keeps it, and has the definitions' records without the space.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import remarks, schema
from .groups import GROUP_BASE, GROUP_TYPE, HUB
from .people import MEMBER_KINDS, MEMBER_TYPE, is_member_type, kind_of_type

SETUP_BASE = "SetupSpace"          # the core base type
SETUP_TYPE = "Setup"
SETUP_ID = "setup"
SETUP_REF = f"{SETUP_TYPE}/{SETUP_ID}"
SCHEME = "access-setup"            # who may view it and the definitions' records: everyone, which is people, as every page of a definition is
SETUP_SEEN = (f"scheme:{SCHEME}", "viewer", "group:everyone#member")   # Nova's own entry: no overlay gives it or takes it away
SAYS = {"name": "Setup", "about": "How the organization works: its workflows, record types and every other definition the spaces use."}
RULE = "they change only by a proposal that a second policy owner approves"


def setup_type_source(key: str) -> str:
    """The text of the space's type, in the one layout every definition is written in."""
    return remarks.dumps({
        "remark": ["The space that holds how the organization works (``nova/setup_space.py``). The type is Nova's own: nobody changes it, and",
                   "there is one record of it, which nobody makes, changes or deletes."],
        "id": SETUP_TYPE, "label": "Setup", "plural": "Setup", "extends": SETUP_BASE, "scheme": SCHEME, "title": "{name}", "key": key,
        "space": True,
        "summary": "How the organization works: every definition the spaces use.", "order": 919,
    })


# what the text of a type says whose records go by Setup's rules: they are there without anyone choosing it (``OwnersMixin.owner_follows_parent``)
KEPT = {"owner": [SETUP_TYPE]}
KEPT_FIELD = {"name": schema.OWNER_FIELD, "label": "Kept in", "show": False}


def is_setup_type(rt) -> bool:
    return rt is not None and rt.is_a(SETUP_BASE)


def kept_in(rt, tid: str) -> bool:
    """Whether a type's own text says that its records may be kept in one of the type ``tid``. Of Setup: whether they go by its rules, for only a
    definition's says so (who works here is found there and says nothing of it: ``SetupSpaceMixin.types_found_in_setup``)."""
    return rt is not None and tid in ((rt.owner or {}).get("target") or [])


RECORDS = "RecordSpecification"   # (``specifications.RECORDS``, which imports this module)


@dataclass
class WorksHere:
    """A row of who works here on Setup's page: the type of the records and, of a member's, the kind of member (``person``, ``agent``,
    ``service``); what they are called; how many there are, and how many of those are switched off (a group: no longer defined)."""
    type: str
    kind: str
    words: str
    n: int = 0
    off: int = 0


class SetupSpaceMixin:
    def setup_type(self) -> schema.RecordType | None:
        """The space's type, or None: not made yet (an organization being installed), or the organization has a type of its own by that id."""
        rt = self.record_type(SETUP_TYPE) if getattr(self, "pack", None) else None
        return rt if is_setup_type(rt) else None

    # ---- does it go by Setup's rules?
    def types_ruled_by_setup(self) -> dict[str, schema.RecordType]:
        """The type of the space, and those that go by its rules: the definitions'. Not who works here, who are only found there."""
        if self.setup_type() is None:
            return {}
        return dict(self._worked_out(("ruled by setup",), lambda: {
            t: rt for t, rt in self.record_types().items() if t == SETUP_TYPE or kept_in(rt, SETUP_TYPE)}))

    def ruled_by_setup(self, ref: str | None) -> bool:
        """Whether a record is the space, or a definition, which goes by its rules (also in an organization that has none)."""
        return (ref or "").partition("/")[0] in self.types_not_automated()

    def types_not_automated(self) -> set[str]:
        """The types nothing the organization automates is about."""
        return {*self.types_ruled_by_setup(), *self.definition_types()}

    # ---- is it found there?
    def types_of_who_works_here(self) -> list[str]:
        """The types of the members' and the groups' records, where they are Nova's: an organization may have a type of its own by such an id."""
        return [*self.types_of_members(), *([GROUP_TYPE] if (rt := self.record_type(GROUP_TYPE)) is not None and rt.is_a(GROUP_BASE) else [])]

    def types_in_no_space(self) -> frozenset[str]:
        """The types whose records no space holds, whoever asks: not those that are Nova's own, are a space or a part of another record, or say
        who works here. A type that is given a space is no longer one."""
        def work():
            from .drawings import DRAWING_TYPE
            apart = {*self.kept_in_any_space(), *self.space_types(), *self.types_ruled_by_setup(), *self.types_of_who_works_here(),
                     *self.fixed_types(), self.view_type(), DRAWING_TYPE}
            return frozenset(t for t, rt in self.record_types().items() if t not in apart and not (rt.abstract or rt.part_of or is_member_type(rt)))
        return self._worked_out(("in no space",), work)

    def types_found_in_setup(self) -> dict[str, schema.RecordType]:
        """The types of what is found in the space, beside its own: the definitions', those of who works here, the modules'
        (``nova/module_records.py``), and those no space holds. Whether somebody may read a record of one is asked of that type, as anywhere."""
        if self.setup_type() is None:
            return {}
        return dict(self._worked_out(("found in setup",), lambda: {
            **{t: rt for t, rt in self.types_ruled_by_setup().items() if t != SETUP_TYPE},
            **{t: self.record_type(t) for t in self.types_of_who_works_here()},
            **self.module_record_types(),
            **{t: self.record_type(t) for t in sorted(self.types_in_no_space())}}))

    def found_in_setup(self, ref: str | None) -> bool:
        """Whether a record is one that is found in the space."""
        return (ref or "").partition("/")[0] in self.types_found_in_setup()

    def found_where(self, rec: dict) -> str | None:
        """Where a reader finds a record: with the one that owns it, or in Setup where it is one that is found there. It gives no rule: whatever follows
        an owner (a key, a limit, who may open it) asks ``direct_owner``."""
        return self.direct_owner(rec) or (SETUP_REF if self.found_in_setup(f"{(rec or {}).get('resourceType')}/") else None)

    def setup_counts(self, member: dict) -> list[tuple[schema.RecordType, dict[str, int]]]:
        """The definitions Setup holds, for the member: each type they may read, with how many of its records are in each state. One read for all."""
        from . import specifications
        types = [rt for t, rt in self.types_ruled_by_setup().items() if t != SETUP_TYPE and rt.lifecycle and not rt.abstract
                 and t not in specifications.replaced(self) and self.may_read(member, t)]
        types.sort(key=lambda rt: rt.plural.lower())
        found: dict[str, dict[str, int]] = {rt.id: {} for rt in types}
        for f in {rt.lifecycle["field"] for rt in types}:
            mine = [rt.id for rt in types if rt.lifecycle["field"] == f]
            for row in self._setup_tally(member, mine, {"s": f"$data.{f}"}):
                found[row["_id"]["t"]][row["_id"].get("s") or ""] = row["n"]
        return [(rt, found[rt.id]) for rt in types]

    def who_works_here(self, member: dict) -> list[WorksHere]:
        """Who works here, for the member, as Setup lists them: the people, the agents, the services and the groups, of the types they may read,
        each with how many there are. One read for all, however many there are."""
        mine = [t for t in self.types_of_who_works_here() if t != MEMBER_TYPE and self.may_read(member, t)] if self.setup_type() is not None else []
        if not mine:
            return []
        kinds = {t: kind_of_type(rt) or "" for t in mine if (rt := self.record_type(t))}
        out = {t: WorksHere(t, kind, MEMBER_KINDS.get(kind) or self.record_type(t).plural) for t, kind in kinds.items()}
        for row in self._setup_tally(member, mine, {"off": {"$or": [{"$eq": ["$data.status", "disabled"]}, {"$eq": ["$data.retired", True]}]}}):
            at = row["_id"]
            out[at["t"]].n += row["n"]
            out[at["t"]].off += row["n"] if at["off"] else 0
        return list(out.values())

    def how_many(self, member: dict, rtype: str) -> int:
        """How many records of a type the member's lists have."""
        return sum(row["n"] for row in self._setup_tally(member, [rtype], {}))

    def how_many_of(self, member: dict, types: list[str]) -> dict[str, int]:
        """:meth:`how_many` of each of several types, in one read."""
        return {row["_id"]["t"]: row["n"] for row in self._setup_tally(member, types, {})} if types else {}

    def _setup_tally(self, member: dict, types: list[str], by: dict) -> list[dict]:
        """How many records of the types the member's lists have, by type (``t``) and what else is asked."""
        here = {"$and": [{"type": {"$in": types}, "data.meta.deleted": None}, self._listed_where(member, types, None, False) or {}]}
        return list(self.db.records.aggregate([{"$match": here}, {"$group": {"_id": {"t": "$type", **by}, "n": {"$sum": 1}}}]))

    # ------------------------------------------------------------------ made once, and there from then on
    def _setup_space_ready(self, actor: dict) -> None:
        """The access scheme, the type and the one record, each made where it isn't there and put right where it says something else.
        Idempotent."""
        table, col = self.KINDS["type"]
        if self.db.data_classes.get(SCHEME) is None:
            self.db.data_classes.insert({"_id": SCHEME, "id": SCHEME, "name": "Setup",
                                         "description": "How the organization works: its workflows, record types and other definitions.",
                                         "module": "", "made_by": None})
        self.authz.write([SETUP_SEEN])
        row = self._active_row("type", SETUP_TYPE)
        if row is None:
            if self.db[table].exists({col: SETUP_TYPE}):   # it had a type of its own by that id, and retired it
                return
            key = next((k for k in ("SETUP", *(f"SETUP{n}" for n in range(2, 10))) if not self._key_problems(schema.parse(setup_type_source(k)))), "SETUP")
            self._install_put(actor, "", None, "type", SETUP_TYPE, setup_type_source(key), SETUP_TYPE)
            self._defs_reset()
        elif self.setup_type() is not None and row["source"] != (src := setup_type_source(self.setup_type().key)):
            self._put_version(actor, "type", SETUP_TYPE, src, "Kept in step with Nova", "", None, "type.upgraded")
        rt = self.setup_type()
        if rt is None:
            return
        have = self.records.read(SETUP_TYPE, SETUP_ID)
        if have is None:
            nobody = {"id": None}
            rec = self.records.create(SETUP_TYPE, {"id": SETUP_ID, **SAYS}, **self._with_first(rt, SAYS, nobody, None, None),
                                      **self._with_reporter(rt, SAYS, nobody, None, None))
            self._write_version(rt, rec, HUB, None)
            self.track.append(HUB, "record.created", SETUP_REF, data={"summary": self.title_for_the_record(rec)})
        elif self.setup_space_problems():
            rec = self.records.update(SETUP_TYPE, SETUP_ID, SAYS)
            self.records.set_deleted(SETUP_TYPE, SETUP_ID, None)
            self._write_version(rt, rec, HUB, None)
            self.track.append(HUB, "record.updated", SETUP_REF, data={"summary": self.title_for_the_record(rec)})

    def setup_space_problems(self) -> list[str]:
        """What is wrong with the space as it is: somebody wrote it around Nova (``verify``)."""
        if self.setup_type() is None:
            return []
        rec = self.records.read(SETUP_TYPE, SETUP_ID)
        if rec is None or self.deleted_mark(rec) or {k: rec.get(k) for k in SAYS} != SAYS:
            return [f"the space {SETUP_REF} is not as Nova keeps it: the next start of Nova puts it right"]
        return []

    # ------------------------------------------------------------------ what is not done with it
    def setup_refusal(self, rt, what: str = "made") -> str:
        """Why nobody makes, changes, converts or deletes the space."""
        return f"Setup is not {what} by hand: there is one, Nova keeps it, and it is always there"

    def setup_lists_refusal(self, scheme: str, lists: dict) -> str | None:
        """Why the lists of ``scheme`` are not changed to ``lists``, or None: everyone views Setup, so whoever changes how the organization works
        can always get back to it. What else is on its lists gives nobody anything: Nova alone writes what is there by them.
        Record specifications stay viewed by everyone where they are: a permission specification can't be written without one. Where
        they are closed already, nothing is opened."""
        from .access_edit import EVERYONE
        from .permission_lines import reads
        rt = self.setup_type()
        if rt is not None and rt.data_class == scheme and "view" in lists and EVERYONE not in lists["view"]:
            return "everyone views Setup: without that, those who change how the organization works could lock themselves out of it"
        spec = self.record_type(RECORDS)
        if spec is not None and spec.data_class == scheme:
            now = self.scheme_lists(scheme)
            if EVERYONE in reads(now) and EVERYONE not in reads({**now, **lists}):
                return "everyone views record specifications: without that, a permission specification could not be written"
        return None

    def setup_type_problems(self, rt: schema.RecordType) -> list[str]:
        """What is wrong with a type that is, or is kept in, the space: only Nova says what that is."""
        row = self._active_row("type", rt.id)
        if is_setup_type(rt):
            if rt.id != SETUP_TYPE:
                return [f"extends: Nova keeps the one space of how the organization works itself: no other type is under {SETUP_BASE}"]
            if remarks.meaning(rt.source) not in (remarks.meaning(setup_type_source(rt.key)), remarks.meaning(row["source"]) if row else None):
                return [f"{SETUP_TYPE}: it is Nova's own type for the space that holds how the organization works, and nobody changes it"]
            return []
        if self.setup_type() is None or not kept_in(rt, SETUP_TYPE) or self.definition_type_ours(rt):
            return []
        if row and kept_in(self.record_type(rt.id), SETUP_TYPE):
            said, now = remarks.meaning(rt.source), remarks.meaning(row["source"])
            return [f"{k}: everything in Setup goes by Setup's workflow, which is changed on its own page, not here"
                    for k in ("lifecycle", "signature") if said.get(k) != now.get(k)]
        return [
            f"owner: only the definitions the organization runs by are kept in {self.setup_type().label}, and Nova says which those are"]

    def setup_use_problems(self, wf) -> list[str]:
        """What a workflow may not have to do with what is kept in Setup: nothing the organization automates runs on it or changes it,
        or a workflow could change how workflows work."""
        types, out = self.types_not_automated(), []
        for tid, where in ((wf.record, "record"), ((wf.event or "").partition(":")[2], "trigger.event"), (wf.for_each, "trigger.for_each")):
            if tid in types or tid in (SETUP_BASE, "Definition"):
                out.append(f"{where}: no workflow is about definitions ({tid}): {RULE}")
        for s in [*wf.steps, *wf.on_cancel]:
            for v in (s.params or {}).values() if (s.action or "").startswith("record.") else ():
                if isinstance(v, str) and v.partition("/")[0] in types:
                    out.append(f"step {s.id}: {s.action} works on no definition ({v}): {RULE}")
        return out

    def automation_refusal(self, rt, member: dict, run_id: str | None) -> str | None:
        """Why work the organization automates (a workflow's step in any space, an own action, a schedule) may not write a record that is
        kept in Setup, or None. What a person does there, themselves or with a tool that acts for them, is not automated."""
        if self._by_workflow(member, run_id) and rt.id in self.types_not_automated():
            return f"nothing that is automated writes {self.records_words(rt.id)}: {RULE}"
        return None
