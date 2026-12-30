"""What is under way about a record that somebody may no longer open, or do the work on (#682, #510). Mixed into Hub, beside
``nova/limits.py``.

A limit is set or changed, a record is moved under one, or a person leaves a group that is on one: whoever that keeps out had things to
do there, and nobody else would know. In the same transaction, for the record and everything under it (:meth:`~LimitedWorkMixin.work_goes_back`):

* **Work** they had taken, or that was given to them, goes back to its group, as when somebody leaves, and the group is told
  (``Engine.release_claims_of``). One person's own work, which no group takes, stays theirs and is raised with somebody who may open the
  record. Work that an agent did goes to people when no agent may open it.
* **A screen** an automation asked them to fill in is asked of the next person it would have gone to (``nova/shown.py``), and the
  **approval of an agent's work** that waited for them of somebody who may open the record.
* **Records they have** go to whoever has what is above each, as when they are switched off (``nova/assignees.py``). A field that names them,
  a keeper's, stays as it is: a limit writes no version of the record.
* **They are told nothing,** and the notices that had told them of it are done.

Where nobody who takes the work may open the record, it is raised, with the names, and the panel said so before it was saved
(:meth:`~LimitedWorkMixin.work_newly_kept`). What tells people later of work that is late or due asks who may open the record
(``Engine.alert``), so none of it goes to somebody who is kept out, and none is told to nobody.

**A limit on changing** sends back one thing only: work that is to change that record itself, which is what its lifecycle's ``edit_by`` names
(``work``) or a task that is done by moving it, of somebody who may not change it now. A review, an approval and every other piece of work about it is still theirs: they can open
it, and finishing work is not changing the record by hand.

**Other lists** hold for a record than did when it is moved to a space that follows another permission specification
(``nova/move_space.py``), when its space is given another one (``nova/space_choice.py``), and when one in force gets a new version
(``permission_lines.keep_in_step`` and ``counts_whole``; :meth:`~LimitedWorkMixin.lists_changed`). So they do when the own list of an exit, or of
a piece of work done in order, is another one (#761), for the open work that leads out that way. It is the same function, which is then told what
the lists said until now (``was``, :class:`Said`), and does this besides:

* **Work waits for the groups that do it by the new lists**, also where nobody has it yet, unless it was passed up to another group.
* Work of somebody who **may open the record, and is on no list for that work,** goes back to those groups too.
* Work that **no group does** by the new lists stays with whoever has it, and the policy owners are told: there is nobody to give it to.
* What an agent **passed up to people** stays with people, with what it had written so far.
* **Each is told once** of all of it: whoever had something, whoever has it now, and the group it waits for. It is no secret that the lists
  were changed, so somebody who can't open a record any more is told that it isn't theirs, by the key they knew it by.

How much would change hands is said before a change is approved (:meth:`~LimitedWorkMixin.work_that_would_go`)."""
from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from . import approved, limits, permission_lines, schema
from . import shown as shownmod
from . import workflows as wfmod
from .given import GIVEN_WORKFLOW
from .reach import Reach
from .store import utcnow

NO_LONGER = {limits.SEE: "may not open it any more", limits.CHANGE: "may not change it any more"}   # "(Emily Clark: may not ...)"
OTHERS = "others do this work now"
WORK = ["task", "gate"]
NAMES = 8   # as many records as a notice names
CHANGED = "Who may do what was changed."
SAID = (("new", "It is yours now", "They are yours now"), ("others", "Others do the work on it now", "Others do the work on them now"),
        ("stays", "Nobody may do the work on it now, so it waits", "Nobody may do the work on them now, so it waits"))
TITLES = {"new": "{} is yours now.", "others": "Others do the work on {} now.", "stays": "Nobody may do the work on {} now.", "lost": "{} is no longer yours."}


@dataclass(frozen=True)
class Said:
    """What the lists say at another time than now, until a change or after it. ``lines``: those of a permission specification, of ``of`` alone when
    that is named (a record that goes by another is read by that one). ``exits``: the own list of an exit, or of a piece of work done in order, as
    ``workflow/exit`` to its groups. What it doesn't name is as it is now."""
    lines: list[dict] | None = None
    of: str | None = None
    exits: dict[str, list[str]] = field(default_factory=dict)

    def lines_at(self, hub, under: str | None) -> list[dict]:
        """The lines for what goes by the specification ``under`` (None: there is only Standard)."""
        under = under or permission_lines.STANDARD
        if self.lines is not None and self.of in (None, under):
            return self.lines
        return permission_lines.in_force(hub, under) or (permission_lines.standard(hub) if under == permission_lines.STANDARD else [])


@dataclass(frozen=True)
class WorkOf:
    """The open work that leads out by one of these ``exits`` (``workflow/exit``; a piece of work done in order is its own), and with it the work
    about the records of ``rows``, a filter."""
    exits: frozenset[str]
    rows: dict | None = None


@dataclass(frozen=True)
class Handed:
    """One thing that ``had`` had about the record ``ref`` and may not go on with: a piece of work (``item``) or the record itself (None). ``to``:
    who has it now, None where it waits. ``lost``: they can't open the record any more. ``stays``: no group does the work, so they have it still."""
    ref: str
    item: str | None
    had: str
    to: str | None = None
    lost: bool = False
    stays: bool = False


def _ref(rec: dict) -> str:
    return f"{rec['resourceType']}/{rec['id']}"


def _and(words: list[str]) -> str:
    words = words if len(words) <= NAMES + 1 else [*words[:NAMES], f"{len(words) - NAMES} others"]
    return f"{', '.join(words[:-1])} and {words[-1]}" if len(words) > 1 else words[0]


class AsIf(Reach):
    """What a member would reach if the limit of one kind on one record were another one: asked before it is saved. ``to``: the people and the
    groups who would be on it, None for no limit; ``under``: whether a record is that one, or kept under it."""

    def __init__(self, hub, member: dict, ref: str, kind: str, to: dict | None, under: Callable[[str], bool]):
        super().__init__(hub, member)
        self._on, self._kind, self._to, self._under = ref, kind, to, under

    def _would(self) -> bool:
        return self._to is None or self.is_on(self._to)

    def limit_kept_from(self, what) -> bool:
        if self._kind != limits.SEE:
            return super().limit_kept_from(what)
        ref = what if isinstance(what, str) else f"{what.get('resourceType')}/{what.get('id')}"
        return any(not on for over, on in self.limits_on(what) if over != self._on) or (self._under(ref) and not self._would())

    def change_kept_from(self, what) -> bool:
        ref = what if isinstance(what, str) else f"{what.get('resourceType')}/{what.get('id')}"
        return not self._would() if self._kind == limits.CHANGE and ref == self._on else super().change_kept_from(what)


class LimitedWorkMixin:
    # ------------------------------------------------------------------ after it is written
    def work_goes_back(self, actor: dict, covers: set[str] | dict | WorkOf, *, kind: str = limits.SEE, only: Iterable[str] | None = None,
                       cause: int | None = None, was: Said | None = None) -> list[Handed]:
        """Who may open these records is not who it was: what somebody who is kept out now had to do there goes to others. ``covers``: each of the
        records, or the filter of their rows (``limits.covered``). ``only``: the members who may have lost it, when that is known. Called in the
        transaction that changed it, after the marks.

        ``was``: what the lists said of them until now, where others may hold. The work goes by the lists that
        hold now, and nobody is told here: the caller does that once, of what is returned (within ``Engine.telling_once``)."""
        only = None if only is None else set(only)
        if not covers or only is not None and not only and was is None:
            return []
        reach: dict[str, Reach] = {}

        def of(m: dict) -> Reach:
            return reach.get(m["id"]) or reach.setdefault(m["id"], self.reach(m))

        def kept(mid: str, recs: list[dict]) -> set[str]:
            """Those of the records that are kept from the member now."""
            if only is not None and mid not in only or not self.db.members.exists({"_id": mid}):
                return set()
            mine = of(self.member(mid))
            if was is not None:   # by the lists too, and by whoever a file is withheld from
                opens = self.those(mine.member, "view", recs, reach=mine)
                return {ref for r in recs if (ref := _ref(r)) not in opens or self.kept_from(mine.member, ref, reaching=True, reach=mine)}
            mine.ahead(recs)
            asks = mine.keeps_from if kind == limits.SEE else mine.change_kept_from
            return {_ref(r) for r in recs if asks(r)}
        rows = covers.rows if isinstance(covers, WorkOf) else covers
        went = self._records_go_on(actor, rows, kept, cause, only, tell=was is None) if kind == limits.SEE and rows else {}
        handed = [Handed(ref, None, mid, to, lost=True) for mid, now in went.items() for ref, to in now.items()]
        engine, about = self.engine, self._open_work_on(covers)
        others = self._waits_by_the_lists(covers, was) if was is not None else set()
        if kind == limits.CHANGE:
            about = [(row, rec) for row, rec in about if row["kind"] != "hold" and self.work_changes(rec, *engine.step_of(row)[1:])]
        had: dict[str, list] = {}
        for row, rec in about:
            if mid := row.get("claimed_by") or row.get("assignee"):
                had.setdefault(mid, []).append((row, rec))
        for mid, theirs in sorted(had.items()):
            gone, back, give = kept(mid, [rec for _, rec in theirs]), {}, {}
            for row, rec in theirs:
                ref, iid = _ref(rec), row["id"]
                if ref not in gone and iid not in others:
                    continue
                if row["kind"] == "hold":
                    engine._pass_on(row, actor, f"{self.db.members.get(mid)['name']}: {NO_LONGER[kind]}")
                    handed.append(Handed(ref, iid, mid, lost=True))
                    continue
                item = engine.item(iid)
                run, _, step = engine.step_of(item)
                to = self._goes_to(run, step, item, self.assignee_of(rec), mid, of)
                if to:
                    give[iid] = to
                elif was is not None and not item["role"]:
                    if not self.everyone_alone_takes(step):
                        handed.append(Handed(ref, iid, mid, lost=ref in gone, stays=True))
                        continue
                    self.db.items.set(iid, {"claimed_by": mid, "assignee": None})   # (not theirs by name: anybody takes it)
                back.setdefault(NO_LONGER[kind] if ref in gone else OTHERS, set()).add(iid)
                handed.append(Handed(ref, iid, mid, to, lost=ref in gone))
            for why, ids in back.items():
                with_it = {h.item for h in handed if h.item in ids and h.to and h.to == went.get(mid, {}).get(h.ref)}   # told with the record
                for some, told in ((with_it, True), (ids - with_it, False)):
                    if some:
                        with engine.telling_once() if told and was is None else contextlib.nullcontext():
                            engine.release_claims_of(mid, actor, why, only=lambda row, some=some: row["id"] in some, notices=False, give=give)
                for iid in sorted(ids):
                    engine.close_hand_notices(actor, cause, item_id=iid)
        for row, _ in about if was is None else ():
            if row["kind"] in WORK:
                engine.kept_from_all(row["id"], kind, cause, of)
        return handed

    def _goes_to(self, run: dict, step, item: dict, has: str | None, had: str, of: Callable[[dict], Reach]) -> str | None:
        """Who is given a piece of work that ``had`` may not go on with, and not the group: the next person an automation's screen is asked of; and
        whoever ``has`` the record, for the work that goes with it, when they may do it."""
        if shownmod.is_shown(run):
            return shownmod.person(self.engine, run, has)
        if has and has != had and wfmod.goes_with_the_record(step) and self.db.members.exists({"_id": has}):
            m = self.member(has)
            return has if self.engine.could_take(m, item, of(m)) else None
        return None

    def _waits_by_the_lists(self, covers: set[str] | dict | WorkOf, was: Said) -> set[str]:
        """This open work waits for the groups that do it by the lists that hold now; ``was``: what they said until now. What was
        passed up to another group stays there, and what an agent passed up to people with people. The pieces, by id, whose holder is in none of
        those groups."""
        engine, out = self.engine, set()
        for row, _ in self._open_work_on(covers, ("open", "claimed", "waiting", "held")):
            if row["kind"] not in WORK:
                continue
            run, _, step = engine.step_of(row)
            old = self.takers_by(step, was)
            if old == set(self.work_takers(step)) or row["role"] is not None and row["role"] not in old:
                continue
            role, people, _ = engine.waits_for(run, step)
            people = people or bool(row["persons_only"]) and engine._agent_escalation(engine.item(row["id"])) is not None
            if (role, people) != (row["role"], bool(row["persons_only"])):
                self.db.items.set(row["id"], {"role": role, "persons_only": int(people), "updated_at": utcnow()})
            who = row.get("claimed_by") or row.get("assignee")
            if who and self.db.members.exists({"_id": who}) and not engine._may_be_given(self.member(who), step):
                out.add(row["id"])
        return out

    def _open_work_on(self, covers: set[str] | dict | WorkOf | Callable[[str], bool], states=("open", "claimed")) -> list[tuple[dict, dict]]:
        """The open work about these records (as :meth:`work_goes_back` has them, or a question asked of each), or of these exits, each with its record."""
        rows, of, recs = self.db.items.find({"status": {"$in": list(states)}, "kind": {"$in": [*WORK, "hold"]}}, sort="n"), {}, {}
        exits, covers = (covers.exits, covers.rows or set()) if isinstance(covers, WorkOf) else (frozenset(), covers)
        for some in limits.in_thousands(sorted({r["run_id"] for r in rows})):
            of.update({r["_id"]: r for r in self.db.runs.find({"_id": {"$in": some}}, fields=["record", "workflow_id"])})
        every = {ref for run in of.values() if (ref := run.get("record"))}
        about = {ref for ref in every if covers(ref)} if callable(covers) else every if isinstance(covers, dict) else every & covers
        for some in limits.in_thousands(sorted(about)):
            flt = covers if isinstance(covers, dict) else {}
            recs.update({r["_id"]: r["data"] for r in self.db.records.find({**flt, "_id": {"$in": some}}, fields=["data"])})
        flows, out = {x.partition("/")[0] for x in exits}, {r["id"]: ref for r in rows if (ref := of.get(r["run_id"], {}).get("record")) in recs}
        for r in rows if flows else ():
            wid, ref = (run := of.get(r["run_id"], {})).get("workflow_id"), run.get("record")
            if ref and wid in flows and r["kind"] in WORK and not exits.isdisjoint(f"{wid}/{e}" for e in self.engine.step_of(r)[2].exits):
                out[r["id"]] = ref
        for some in limits.in_thousands(sorted({*out.values()} - recs.keys())):
            recs.update({r["_id"]: r["data"] for r in self.db.records.find({"_id": {"$in": some}}, fields=["data"])})
        return [(r, recs[ref]) for r in rows if (ref := out.get(r["id"])) in recs]

    def work_changes(self, rec: dict, wf, step) -> bool:
        """Whether a step's work is to change the record itself: in the state it is in, its lifecycle lets whoever has that work edit it, or
        it is a task of the record's own workflow that is done by moving the record (``Hub.step_makes_move``)."""
        rt = self.record_type_for_reading(rec["resourceType"])
        lc = (self.type_for(rt, rec).lifecycle or {}) if rt is not None else {}
        by = lc.get("edit_by") or {}
        return (rt is not None and wf.id in self.own_workflows(rt) and self.step_makes_move(step, step.state)
                or step.id in (by.get("work") or ()) and schema.first(rec, lc["path"]) in by["states"])

    def _records_go_on(self, actor: dict, covers: set[str] | dict, kept: Callable[[str, list[dict]], set[str]], cause: int | None,
                       only: set[str] | None = None, tell: bool = True) -> dict[str, dict[str, str]]:
        """Each of these records that is with somebody who may not open it is with whoever has what is above it, the upper ones first. No
        version, one event each; who has them now is told of all that came from one person in one notice (``tell``). ``{who had them: {ref:
        who has it now}}``. ``only``: as :meth:`work_goes_back` has it."""
        had: dict[str, list[dict]] = {}
        theirs: dict[str, str] = {}
        went: dict[str, dict[str, str]] = {}
        for flt in [covers] if isinstance(covers, dict) else ({"_id": {"$in": some}} for some in limits.in_thousands(sorted(covers))):
            for r in self.db.records.find({"$and": [flt, {"assignee": {"$gt": ""} if only is None else {"$in": sorted(only)}, "type": {"$nin": self.types_no_work()}}]},
                                          fields=["assignee", *limits.where_kept(self)]):
                had.setdefault(r["assignee"], []).append(r["data"])
        for mid, recs in had.items():
            theirs.update(dict.fromkeys(kept(mid, recs), mid))
        for ref in limits.uppermost_first(self, theirs):
            rec = self.records.read(*ref.split("/", 1))
            to = self._first_assignee(self.record_type_for_reading(rec["resourceType"]), rec, ref=ref)
            if to and to != theirs[ref] and self.following.may_read(self.member(to), ref):   # (nobody may: it stays as it is)
                self._give(actor, ref, rec, to, cause=cause, tell=False)
                went.setdefault(theirs[ref], {})[ref] = to
        for mid, now in sorted(went.items()) if tell else ():
            self.given.passed_on(actor, self.db.members.get(mid)["name"], now, cause, limited=True)
        return went

    def _lists_differ(self, covers: dict, was: list[dict], now: list[dict], exits: Iterable[str]) -> tuple[dict | WorkOf | None, set[str]]:
        """What work a change of lists is about, and who is off one: of the types whose lines differ, about the records ``covers``; and of the
        ``exits`` (``workflow/exit``) that have another list of their own. None: about none."""
        types, off = permission_lines.differ(self, was, now)
        rows = {"$and": [covers, {"type": {"$in": types}}]} if types else None
        return WorkOf(frozenset(exits), rows) if exits else rows, off

    def lists_changed(self, covers: dict, was: list[dict], now: list[dict], cause: int | None = None, exits: dict[str, list[str]] | None = None) -> None:
        """Another permission specification holds for these records (the filter of their rows), or another version of it: its lines were ``was``
        until now, and are ``now``. ``exits``: the own list of each exit that has another one now, as it was until now (``workflow/exit`` to its
        groups); the lines are then Standard's. What somebody may not go on with goes to others, and each is told once. Nova does it, so whoever
        approved the change is told as anybody is."""
        covers, off = self._lists_differ(covers, was, now, exits or ())
        if covers is None:
            return
        was = Said(was, permission_lines.STANDARD if exits else None, exits or {})
        idle = self.nobody_does(covers, was, was)
        with self.engine.telling_once():
            handed = self.work_goes_back(approved.HUB, covers, only=off, cause=cause, was=was)
        self._tell_each(handed, cause)
        self.tell_groups(approved.HUB, covers, handed, CHANGED, cause, idle)

    def _tell_each(self, handed: list[Handed], cause: int | None) -> None:
        """Whoever had something that others go on with now, and whoever has it now, is told of all of it in one notice."""
        recs = self.records.read_many({h.ref for h in handed})
        done, rows = self.finished(list(recs.values())), {}
        for h in handed:
            if h.ref not in recs or h.item is None and (h.ref in done or not self.given.has_work(self.record_type_for_reading(recs[h.ref]["resourceType"]))):
                continue
            for who, way in ((h.had, "lost" if h.lost else "stays" if h.stays else "others"), (h.to, "new")):
                if who and (self.db.members.get(who) or {}).get("kind") == "person":
                    rows.setdefault(who, {}).setdefault(way, {})[h.ref] = (recs[h.ref].get("meta") or {}).get("key") or schema.mid_sentence(
                        self.record_type_for_reading(recs[h.ref]["resourceType"]).label)
        for who, ways in sorted(rows.items()):
            says = [f"{one if len(ways[way]) == 1 else many}: {_and(list(ways[way].values()))}." for way, one, many in SAID if way in ways]
            if lost := list(ways.get("lost", {}).values()):
                says.append(f"You cannot open {_and(lost)} any more: {'it is' if len(lost) == 1 else 'they are'} no longer yours.")
            every = {ref: (way, name) for way, refs in ways.items() for ref, name in refs.items()}
            alone, (way, name) = next(iter(every.items()))
            title = schema.sentence(TITLES[way].format(name)) if len(every) == 1 else f"{len(every)} records are yours now." if set(ways) == {"new"} else \
                "Nobody may do work that you have." if set(ways) == {"stays"} else "Others go on with work that you had."
            about = alone if len(every) == 1 and way != "lost" else None
            self.given._tell(approved.HUB, who, cause, title, {"summary": " ".join([CHANGED, *says]), **({"about": about} if about else {})}, about, name if about else "")

    def nobody_does(self, covers: set[str] | dict | WorkOf, by: Said, was: Said) -> set[str]:
        """The open work about these records, by id, that nobody could do if the lists were ``by``: no active member is in a group that does it
        and may open the record. ``was``: what the lists say as this is asked, by which a piece was passed up to another group or not."""
        here, out = [m for m in self.members() if m["status"] == "active" and m["kind"] != "automation"], set()
        gone, sees = self.undefined_role_ids(), self._seen_by(by)
        for row, rec in self._open_work_on(covers):
            if row["kind"] not in WORK:
                continue
            step = self.engine.step_of(row)[2]
            does = self._does(row, step, by, was) - gone
            if step.exits and not any((step.agents_may or m["kind"] == "person") and self._holds_any(m, does) and sees(m, rec, step.under) for m in here):
                out.add(row["id"])
        return out

    def _seen_by(self, by: Said) -> Callable[[dict, dict, str | None], bool]:
        """Whether a member may open a record if the lists were ``by``, as a question: of the member, the record and the specification it goes by, as
        a step says it (``Step.under``)."""
        gone, on = self.undefined_role_ids(), {}

        def sees(m: dict, rec: dict, under: str | None = None) -> bool:
            if (key := (under, rec["resourceType"])) not in on:
                on[key] = permission_lines.on(permission_lines.by_type_of(by.lines_at(self, under))(self.record_type_for_reading(key[1])), "view") - gone
            return self._holds_any(m, on[key])
        return sees

    def _does(self, row: dict, step, by: Said, was: Said) -> set[str]:
        """The groups that a piece of open work would wait for if the lists were ``by``; what was passed up to another group stays there."""
        return self.takers_by(step, by) if row["role"] is None or row["role"] in self.takers_by(step, was) else {row["role"]}

    def tell_groups(self, actor: dict, covers: set[str] | dict | WorkOf, handed: list[Handed], why: str, cause: int | None, idle: set[str]) -> None:
        """Each group that work about these records is back with is told once, however many pieces; and so is each policy owner, of the work
        that nobody may do as the lists are now, and somebody could until then (it is not ``idle``: :meth:`nobody_does`). ``why``: what
        happened, a sentence."""
        from .engine import home_run
        engine, of, reach = self.engine, {h.item: h for h in handed if h.item}, {}
        back: dict[str, list[tuple[dict, Handed]]] = {}
        nobody: list[str] = []
        for row, rec in self._open_work_on(covers):
            h, item = of.get(row["id"]), engine.item(row["id"])
            if row["kind"] not in WORK or not h and row["id"] in idle or engine.holder(item) and not (h and h.stays):
                continue
            if not item["role"] and self.everyone_alone_takes(engine.step_of(item)[2]):
                continue
            if h and h.stays or not any(engine.could_take(m, item, reach.get(m["id"]) or reach.setdefault(m["id"], self.reach(m))) for m in engine._item_holders(item)):
                if not self.db.items.exists({"kind": "notice", "output.about": f"item:{item['id']}", "status": {"$in": ["open", "claimed"]}}):   # (raised already)
                    nobody.append(_ref(rec))
            elif h:
                back.setdefault(item["role"], []).append((row, h))
        for role, rows in sorted(back.items()):
            if len(rows) == 1:
                (row, h), = rows
                engine.back_in_the_queue({**row, "role": role}, f"{self.db.members.get(h.had)['name']}: {NO_LONGER[limits.SEE] if h.lost else OTHERS}", cause)
            else:
                run = engine.run(home_run(self, GIVEN_WORKFLOW, title="Work that is back in the queue", started_by=actor.get("id") or "hub", cause=cause))
                engine.alert(run, None, f"{len(rows)} pieces of work are back in the queue. {why}", role=role, cause=cause)
        for m in self.policy_owners() if nobody else ():
            seen = [self.following._named(ref) for ref in dict.fromkeys(nobody) if self.following.may_read(m, ref)]
            rest = len(set(nobody)) - len(seen)
            named = [*seen[:NAMES], *([f"{len(seen) - NAMES} more"] if len(seen) > NAMES else []), *([f"{rest} that you cannot open"] if rest else [])]
            self.given._tell(actor, m["id"], cause, f"Nobody may do {schema.counted(len(nobody), 'piece')} of open work now.",
                             {"summary": f"{why} Put somebody who can open {'it' if len(set(nobody)) == 1 else 'them'} on the lists that hold: {_and(named)}."})

    def left_groups(self, actor: dict, mid: str, groups: Iterable[str], cause: int | None = None) -> None:
        """A member is in these groups no more: what a limit names one of them for, they may be kept out of now."""
        for kind in (limits.SEE, limits.CHANGE) if limits.ever(self) else ():
            on = [r["_id"] for r in self.db.records.find({f"limits.{kind}.groups": {"$in": sorted(groups)}}, fields=["_id"])]
            if on:
                self.work_goes_back(actor, limits.covered(self, on) if kind == limits.SEE else set(on), kind=kind, only=[mid], cause=cause)

    # ------------------------------------------------------------------ before it is saved
    def work_that_would_go(self, covers: dict, was: list[dict], now: list[dict], exits: dict[str, list[str]] | None = None) -> dict[str, int]:
        """What :meth:`lists_changed` would do, for whoever approves the change, in numbers alone: ``work``, the open pieces of work that would go
        to others; ``records``, the other unfinished records that would; ``nobody``, the open work that no one could do then. ``exits``: the own
        list of each exit that would have another one, as it would be."""
        (covers, off), out = self._lists_differ(covers, was, now, exits or ()), {"work": 0, "records": 0, "nobody": 0}
        if covers is None:
            return out
        of = permission_lines.STANDARD if exits else None
        was, then, gone = Said(was, of), Said(now, of, exits or {}), self.undefined_role_ids()
        here = {m["id"]: m for m in self.members() if m["status"] == "active" and m["kind"] != "automation"}
        idle, said, sees = self.nobody_does(covers, then, was), set(), self._seen_by(then)
        already = self.nobody_does(covers, was, was) if idle else set()
        for row, rec in self._open_work_on(covers):
            if row["kind"] not in WORK:
                continue
            step, m = self.engine.step_of(row)[2], here.get(row.get("claimed_by") or row.get("assignee") or "")
            if m is not None and sees(m, rec, step.under) and (not step.exits or self._holds_any(m, self._does(row, step, then, was) - gone)):
                continue
            if m is not None:
                said.add((m["id"], _ref(rec)))
            if row["id"] in idle:
                out["nobody"] += m is not None or row["id"] not in already
            elif m is not None:
                out["work"] += 1
        rows = covers.rows if isinstance(covers, WorkOf) else covers
        if rows is None:
            return out
        held = [r for r in self.db.records.find({"$and": [rows, {"assignee": {"$in": sorted(off)}, "type": {"$nin": self.types_no_work()}}]}, fields=["assignee", "data"])
                if r["assignee"] in here and (r["assignee"], r["_id"]) not in said and not sees(here[r["assignee"]], r["data"])
                and self.given.has_work(self.record_type_for_reading(r["data"]["resourceType"]))]
        out["records"] = len({r["_id"] for r in held} - self.finished([r["data"] for r in held]))
        return out

    def work_newly_kept(self, member: dict, ref: str, kind: str, to: dict | None) -> dict[str, list[str]]:
        """What another limit of this kind on ``ref`` would do to what is under way, each as ``member`` may read of it: ``work``, the open work of
        somebody it keeps out, which goes back to its group; ``nobody``, the open work that no one who takes it could do then; ``records``,
        the other unfinished records that somebody it keeps out has, which go to whoever has what is above them. ``to``: the people and groups who
        would be on it, None when there is to be none."""
        out: dict[str, list[str]] = {"work": [], "nobody": [], "records": []}
        if to is None:
            return out
        engine, may, now, then, theirs = self.engine, self.reach(member), {}, {}, set()
        under = limits.kept_within(self, ref) if kind == limits.SEE else ref.__eq__

        def would(m: dict) -> AsIf:
            return then.get(m["id"]) or then.setdefault(m["id"], AsIf(self, m, ref, kind, to, under))

        def loses(mid: str, on: str) -> bool:
            if mid not in now:
                m = self.member(mid) if self.db.members.exists({"_id": mid}) else None
                now[mid] = m and (self.reach(m), would(m))
            asks = (lambda r: r.keeps_from(on)) if kind == limits.SEE else (lambda r: r.change_kept_from(on))
            return bool(now[mid]) and asks(now[mid][1]) and not asks(now[mid][0])
        for row, rec in self._open_work_on(under):
            on = _ref(rec)
            if row["kind"] == "hold" or may.keeps_from(rec) or kind == limits.CHANGE and not self.work_changes(rec, *engine.step_of(row)[1:]):
                continue
            title = engine.what(row) + (f" ({self.following._named(on)})" if on != ref else "")
            mid = row.get("claimed_by") or row.get("assignee")
            if mid and loses(mid, on):
                out["work"].append(title)
                theirs.add((mid, on))
            if row.get("role") and not any(engine.could_take(m, row, would(m)) for m in engine._item_holders(row)):
                out["nobody"].append(title)
        if kind == limits.SEE:
            people = [m["id"] for m in self.members("person") if would(m).limit_kept_from(ref)]
            held = [r for r in self.db.records.find({"assignee": {"$in": people}, "type": {"$nin": self.types_no_work()}}, fields=["type", "assignee", "data"])
                    if (r["assignee"], r["_id"]) not in theirs and under(r["_id"])]
            done = self.finished([r["data"] for r in held])
            out["records"] = [self.following._named(r["_id"]) for r in held if r["_id"] not in done and not may.keeps_from(r["_id"])
                              and self.given.has_work(self.record_type_for_reading(r["type"])) and loses(r["assignee"], r["_id"])]
        return {k: sorted(v) for k, v in out.items()}
