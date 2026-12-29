"""What is under way about a record that somebody may no longer open (#682). Mixed into Hub, beside ``nova/limits.py``.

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
it, and finishing work is not changing the record by hand."""
from __future__ import annotations

from collections.abc import Callable, Iterable

from . import limits, schema
from . import shown as shownmod
from .people import MEMBER_TYPE
from .reach import Reach

NO_LONGER = {limits.SEE: "may not open it any more", limits.CHANGE: "may not change it any more"}   # "(Emily Clark: may not ...)"
WORK = ["task", "gate"]


def _ref(rec: dict) -> str:
    return f"{rec['resourceType']}/{rec['id']}"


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
    def work_goes_back(self, actor: dict, covers: set[str] | dict, *, kind: str = limits.SEE, only: Iterable[str] | None = None,
                       cause: int | None = None) -> None:
        """Who may open these records is not who it was: what somebody who is kept out now had to do there goes to others. ``covers``: each of the
        records, or the filter of their rows (``limits.covered``). ``only``: the members who may have lost it, when that is known. Called in the
        transaction that changed it, after the marks."""
        only = None if only is None else set(only)
        if not covers or only is not None and not only:
            return
        reach: dict[str, Reach] = {}

        def of(m: dict) -> Reach:
            return reach.get(m["id"]) or reach.setdefault(m["id"], self.reach(m))

        def kept(mid: str, recs: list[dict]) -> set[str]:
            """Those of the records that are kept from the member now."""
            if only is not None and mid not in only or not self.db.members.exists({"_id": mid}):
                return set()
            mine = of(self.member(mid))
            mine.ahead(recs)
            asks = mine.keeps_from if kind == limits.SEE else mine.change_kept_from
            return {_ref(r) for r in recs if asks(r)}
        if kind == limits.SEE:
            self._records_go_on(actor, covers, kept, cause)
        engine, about = self.engine, self._open_work_on(covers)
        if kind == limits.CHANGE:
            about = [(row, rec) for row, rec in about if row["kind"] != "hold" and self.work_changes(rec, *engine.step_of(row)[1:])]
        had: dict[str, list] = {}
        for row, rec in about:
            if mid := row.get("claimed_by") or row.get("assignee"):
                had.setdefault(mid, []).append((row, rec))
        for mid, theirs in sorted(had.items()):
            gone, back, give = kept(mid, [rec for _, rec in theirs]), set(), {}
            for row, rec in theirs:
                if _ref(rec) not in gone:
                    continue
                if row["kind"] == "hold":
                    engine._pass_on(row, actor, f"{self.db.members.get(mid)['name']}: {NO_LONGER[kind]}")
                    continue
                back.add(row["id"])
                run = engine.run(row["run_id"])
                if shownmod.is_shown(run) and (to := shownmod.person(engine, run, self.assignee_of(rec))):
                    give[row["id"]] = to
            if back:
                engine.release_claims_of(mid, actor, NO_LONGER[kind], only=lambda row, back=back: row["id"] in back, notices=False, give=give)
                for iid in sorted(back):
                    engine.close_hand_notices(actor, cause, item_id=iid)
        for row, _ in about:
            if row["kind"] in WORK:
                engine.kept_from_all(row["id"], kind, cause, of)

    def _open_work_on(self, covers: set[str] | dict | Callable[[str], bool]) -> list[tuple[dict, dict]]:
        """The open work about these records (as :meth:`work_goes_back` has them, or a question asked of each), each with its record."""
        rows, of, recs = self.db.items.find({"status": {"$in": ["open", "claimed"]}, "kind": {"$in": [*WORK, "hold"]}}, sort="n"), {}, {}
        for some in limits.in_thousands(sorted({r["run_id"] for r in rows})):
            of.update({r["_id"]: r.get("record") for r in self.db.runs.find({"_id": {"$in": some}}, fields=["record"])})
        about = {ref for ref in of.values() if ref}
        about = {ref for ref in about if covers(ref)} if callable(covers) else about if isinstance(covers, dict) else about & covers
        for some in limits.in_thousands(sorted(about)):
            flt = covers if isinstance(covers, dict) else {}
            recs.update({r["_id"]: r["data"] for r in self.db.records.find({**flt, "_id": {"$in": some}}, fields=["data"])})
        return [(r, recs[ref]) for r in rows if (ref := of.get(r["run_id"])) in recs]

    def work_changes(self, rec: dict, wf, step) -> bool:
        """Whether a step's work is to change the record itself: in the state it is in, its lifecycle lets whoever has that work edit it, or
        it is a task of the record's own workflow that is done by moving the record (``Hub.step_makes_move``)."""
        rt = self.record_type_for_reading(rec["resourceType"])
        lc = (self.type_for(rt, rec).lifecycle or {}) if rt is not None else {}
        by = lc.get("edit_by") or {}
        return (rt is not None and wf.id in self.own_workflows(rt) and self.step_makes_move(step, step.state)
                or step.id in (by.get("work") or ()) and schema.first(rec, lc["path"]) in by["states"])

    def _records_go_on(self, actor: dict, covers: set[str] | dict, kept: Callable[[str, list[dict]], set[str]], cause: int | None) -> None:
        """Each of these records that is with somebody who may not open it is with whoever has what is above it, the upper ones first. No
        version, one event each; who has them now is told of all that came from one person in one notice."""
        had: dict[str, list[dict]] = {}
        theirs: dict[str, str] = {}
        went: dict[str, dict[str, str]] = {}
        for flt in [covers] if isinstance(covers, dict) else ({"_id": {"$in": some}} for some in limits.in_thousands(sorted(covers))):
            for r in self.db.records.find({**flt, "assignee": {"$gt": ""}, "type": {"$ne": MEMBER_TYPE}}, fields=["assignee", *limits.where_kept(self)]):
                had.setdefault(r["assignee"], []).append(r["data"])
        for mid, recs in had.items():
            theirs.update(dict.fromkeys(kept(mid, recs), mid))
        for ref in limits.uppermost_first(self, theirs):
            rec = self.records.read(*ref.split("/", 1))
            to = self._first_assignee(self.record_type_for_reading(rec["resourceType"]), rec, ref=ref)
            if to and to != theirs[ref] and self.following.may_read(self.member(to), ref):   # (nobody may: it stays as it is)
                self._give(actor, ref, rec, to, cause=cause, tell=False)
                went.setdefault(theirs[ref], {})[ref] = to
        for mid, now in sorted(went.items()):
            self.given.passed_on(actor, self.db.members.get(mid)["name"], now, cause, limited=True)

    def left_groups(self, actor: dict, mid: str, groups: Iterable[str], cause: int | None = None) -> None:
        """A member is in these groups no more: what a limit names one of them for, they may be kept out of now."""
        for kind in (limits.SEE, limits.CHANGE) if limits.ever(self) else ():
            on = [r["_id"] for r in self.db.records.find({f"limits.{kind}.groups": {"$in": sorted(groups)}}, fields=["_id"])]
            if on:
                self.work_goes_back(actor, limits.covered(self, on) if kind == limits.SEE else set(on), kind=kind, only=[mid], cause=cause)

    # ------------------------------------------------------------------ before it is saved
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
            held = [r for r in self.db.records.find({"assignee": {"$in": people}, "type": {"$ne": MEMBER_TYPE}}, fields=["type", "assignee", "data"])
                    if (r["assignee"], r["_id"]) not in theirs and under(r["_id"])]
            done = self.finished([r["data"] for r in held])
            out["records"] = [self.following._named(r["_id"]) for r in held if r["_id"] not in done and not may.keeps_from(r["_id"])
                              and self.given.has_work(self.record_type_for_reading(r["type"])) and loses(r["assignee"], r["_id"])]
        return {k: sorted(v) for k, v in out.items()}
