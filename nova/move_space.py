"""Moving a record to another space (#510): it goes there with everything under it, and works as that space says.

``Hub.place`` moves a record. Where the move changes only its place, that is all it does. Where it takes the record to another space, or
under something that numbers it or gives it a workflow otherwise, it asks first. The question (``hub.MoveAsks``) says in plain words

- the key it gets, and how many under it get new ones;
- which workflow each kind follows there, and what becomes of the work on it;
- who may open it afterwards, and who no longer may;
- whose it is then, where whoever has it cannot open it any more;
- what stays behind: its section, and its line in the old space's list unless somebody asks for that;
- and what the types of record that go have to say of it themselves (``nova/move_words.py``).

It is worked out from the records as they would be there: the record is placed in the transaction, the question is read from what is
then true, and all of it is undone. So the question and the move cannot differ. ``agreed`` is the mark the question came with; a move
whose question reads otherwise by then asks again.

What a move does, in one transaction:

- **Keys.** Each record keyed by its owner's code gets the next number there, or the key it had there before. The key it had finds it for
  good (``Hub.find_key`` reads the event that names both).
- **Workflows.** Only where the new space gives the type another one than the space it leaves. Where the two share a record's state
  (``state_keys``) and a record gets there with nobody asked (``begins_at.free_states``), it begins or goes on there. For any other state
  whoever moves it says where it goes (``states``; the question offers the choices: where one begins, a state reached with no check of
  any kind on the way, ``begins_at.open_states``, and the one of the same id and name, chosen beforehand),
  and without that nothing moves. One that is in force, locked or signed, or that a package holds, keeps its state, its signatures and
  its workflow, and follows the new one from its next change on (``meta.then_workflow``); so does one that is finished, unless the
  finished state of the same name is one it may be given.
- **Work.** The run of the old workflow ends, as moved; the new one gives the work to whoever had it, if they may have it. Work in the
  hands of someone who cannot open the record any more goes back, and so does the record: to whoever has what is above it. Work of
  someone who may open it there, and is on no list there for that work, goes back to the groups that are
  (``Hub.work_goes_back``, ``nova/limited_work.py``).
- **People** are told once each, in one notice, whatever number of records it is about.

No record gets a new version for being moved, and nothing that was signed changes: where a record is kept is no part of what it says.
One whose state is said, and is another than the one it had, gets a version that says so, with the event of a change of state.

More records than one transaction holds (``upgrades.ONE_STEP``) are moved with everyone locked out (``nova/lockout.py``), which a policy
owner starts from the same question.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import threading
from dataclasses import dataclass

from . import agent_writes, begins_at, move_words, notices, permission_lines, schema, specifications, state_keys, state_moves
from .limited_work import Said
from .natural import natural_key
from .owners import MAX_OWNER_DEPTH
from .states import status_at
from .store import RUNS_NEWEST

KEYED_BY = ("record.converted", "record.rekeyed", "record.moved")   # the events that name the key a record had (``Hub.find_key``)
LOCKS_OUT = ("Too much goes with it to be moved while people work. A policy owner moves it, with “Move to…” in the tree, and everyone is locked "
             "out of Nova while it runs.")
NAMES = 8   # as many people, or records, as are named one by one
THEN, BEGINS, GOES_ON = "then", "begins", "goes on"   # how a record comes to the workflow of its new space
CHOOSE = "choose"   # it comes to it in a state that whoever moves it has yet to say
UNDER_WAY = (BEGINS, GOES_ON, CHOOSE)   # the work on it ends, and begins again there


@dataclass(eq=False)
class Going:
    """One record that goes: as it was, and what it gets."""
    ref: str
    rec: dict
    base: object                # its type
    rt: object                  # its type, with the workflow it follows
    gave: str | None            # the workflow the space it leaves gives its type
    stop: str | None = None     # where its work stands, when its state does not say it
    settled: bool = False       # its work is finished, or its state is one that is kept as it is
    aside: bool = False         # it was deleted
    seen: bool = True           # whoever moves it may open it
    key: str | None = None      # the key it gets, when that is another
    flow: str | None = None     # the workflow the new space gives its type, when that is another than the old one's
    how: str = ""               # how it comes to it ("": it follows it already)
    at: str | None = None       # the state it is taken up in
    gets: str | None = None     # who has it there, when whoever has it cannot open it any more
    there: object = None        # its type, with the workflow the new space gives it
    where: str | None = None    # where it stands now, when its state there is one that is said
    choose: tuple | None = None   # then: (the key it is said by, the states it may go to, the one of the same id and name or "")
    by_name: bool = False       # kept as it is, and taken up at its next change by the name of its state

    @property
    def was_key(self) -> str | None:
        return (self.rec.get("meta") or {}).get("key")

    @property
    def follows(self) -> str | None:
        return (self.rt.workflow or {}).get("id")


@dataclass
class Moving:
    """What goes, read before anything is written."""
    was: dict | None             # the space it leaves
    now: dict | None             # the space it goes to
    going: list[Going]           # the record that is moved, then what is under it, nearest first
    who: list[dict]              # the people and the agents here
    opened: dict[str, set[str]]  # who may open it, and one of each kind and limit under it: {ref: member ids}
    section: str = ""            # the section it leaves, by title
    states: dict | None = None   # what whoever moves it said: {"<type>|<workflow>|<state>": the state there}

    @property
    def top(self) -> Going:
        return self.going[0]

    @property
    def over(self) -> bool:
        """Whether it leaves its space."""
        return self.was is not None and not same(self.was, self.now)


def same(a: dict | None, b: dict | None) -> bool:
    return (a and (a["resourceType"], a["id"])) == (b and (b["resourceType"], b["id"]))


def _ref(rec: dict) -> str:
    return f"{rec['resourceType']}/{rec['id']}"


def _and(words: list[str], most: int = NAMES) -> str:
    words = words if len(words) <= most + 1 else [*words[:most], f"{len(words) - most} others"]
    *first, last = words
    return f"{', '.join(first)} and {last}" if first else last


class MoveSpaceMixin:
    """``Hub`` is built on it."""

    # ------------------------------------------------------------------ before anything is written
    @staticmethod
    def _asked_there(rt) -> str:
        """The list that whoever brings a record of the type to another space is on there: Create, for it is given a place as one that is made
        there is. Of a type that only a workflow makes, that list says nothing of people, and moving one is not making one: Edit."""
        return "edit" if schema.made_only_by_workflow(rt) else "create"

    def _check_given_a_place(self, member: dict, rt, before: dict, after: dict) -> None:
        """A record that goes to another space is given a place there: whoever moves it is on the list there that says so
        (:meth:`_asked_there`). Who may take it from where it is was asked of the record itself."""
        from .hub import Denied
        there = specifications.space_of(self, after)
        if there is None or same(specifications.space_of(self, before), there):
            return
        act = self._asked_there(rt)
        if self.may(member, act, rt.id, at=there):
            return
        self.require_listed(member, act, rt.id, f"put {self.records_words(rt.id)} in that space", at=there)
        raise Denied(f"{member['name']} may not put {self.records_words(rt.id)} in that space")

    def _leaving(self, member: dict, rt, ref: str, before: dict, after: dict) -> Moving | None:
        """What a move of ``ref`` from where ``before`` has it to where ``after`` has it takes along, or None: it changes the place
        alone, and nobody is asked."""
        was, now = specifications.space_of(self, before), specifications.space_of(self, after)
        if (was is None or same(was, now)) and not self._other_scope(rt, before, after):
            return None
        recs, layer = {ref: before}, [ref]
        for _ in range(MAX_OWNER_DEPTH):
            below = self.records.read_many([r for r in self.owned_by_any(layer) if r not in recs])
            layer = sorted(below, key=lambda r: natural_key((below[r].get("meta") or {}).get("key") or r))   # noqa: B023 (at once)
            recs.update((r, below[r]) for r in layer)
            if not layer:
                break
        aside = self._deleted_under(recs)
        recs.update(aside)
        rows, reach = list(recs.values()), self.reach(member)
        done, stops = self.finished(rows), self.stops_of({"kind": "automation"}, rows)
        going, gave = [], {}
        for r, rec in recs.items():
            base = self.record_type_for_reading(rec["resourceType"])
            if base is None:
                continue
            at = (base.id, self.direct_owner(rec, base))
            if at not in gave:
                gave[at] = self._chosen_workflow(base, rec)   # (a type with no states of its own has its space's workflow)
            own = self.type_for(base, rec)
            going.append(Going(
                r, rec, base, own, gave[at], stop=(stops.get(r) or {}).get("at"), aside=r in aside or self.is_gone(rec, own),
                settled=r in done or r in aside or bool(own.lifecycle) and self._kept_state(own, own.state_of(rec)),
                seen=bool(self.may(member, "view", rec, reach=reach)) and not self.kept_from(member, r, reach=reach)))
        who = [m for m in self.members() if m["status"] == "active" and m["kind"] in ("person", "agent")]
        limits = {r["_id"]: r.get("limit") for r in self.db.records.find({"_id": {"$in": list(recs)}}, fields=["limit"])}
        kinds = {(g.base.id, limits.get(g.ref)): g.ref for g in reversed(going[1:]) if g.seen and not g.aside}   # (one stands for those alike)
        section = next((f for f in rt.fields if f.get("section") and schema.first(before, f["path"])
                        and not schema.first(after, f["path"])), None)
        left = self.resolve_record(schema.ref_of(schema.first(before, section["path"])))[1] if section else None
        return Moving(was, now, going, who, {r: self._who_opens(who, r) for r in dict.fromkeys([ref, *kinds.values()])},
                      section=self.title(left) if left else "")

    def _other_scope(self, rt, before: dict, after: dict) -> bool:
        """Whether what numbers the record, or something under it, or gives it its workflow, is another record there."""
        types = self.record_types().values()
        asked = {u.key_from.get("code") for u in types if (u.key_from or {}).get("owner")} | \
            {schema.scope_of(u)[1] for u in types if (u.workflow or {}).get("owner") and schema.scope_of(u)}
        at = lambda rec, name: (self.owner_scope(rec, name, rt) or (None,))[0]   # noqa: E731
        return any(at(before, name) != at(after, name) for name in asked)

    def _deleted_under(self, recs: dict[str, dict]) -> dict[str, dict]:
        """The deleted records that were under ``recs``: nothing that says what is under a record has them, and one that is restored is
        in the new space too."""
        rows = {_ref(row["data"]): row["data"] for row in self.db.records.find({"data.meta.deleted": {"$type": "object"}}, fields=["data"])}
        out: dict[str, dict] = {}
        while more := {r: rec for r, rec in rows.items() if r not in recs and r not in out
                       and (self.resolve_ref(self.direct_owner(rec)) or "") in recs.keys() | out.keys()}:
            out.update(more)
        return out

    def _kept_state(self, rt, st: str | None) -> bool:
        """Whether a record in state ``st`` is kept as it is there: in force, locked, or changed by nobody."""
        lc = rt.lifecycle or {}
        return st is not None and (schema.sealed(rt, st) or st in (lc.get("locked") or []) or st == lc.get("in_use")
                                   or bool(rt.package) and self.package_hold(rt, st) != "editable")

    def _who_opens(self, who: list[dict], ref: str) -> set[str]:
        return {m["id"] for m in who if self.following.may_read(m, ref)}

    # ------------------------------------------------------------------ what each record gets there
    def _given_there(self, member: dict, mv: Moving) -> None:
        """What each record gets, now that they are there: its key, its workflow and how it comes to it, and who has it. Refused in words
        where one cannot go."""
        from .hub import Invalid
        codes: dict = {}
        flows: dict = {}
        refused, hidden = [], []
        there = self.records.read_many([g.ref for g in mv.going])
        for g in mv.going:
            was, g.rec = g.rec, there[g.ref]
            now = g.rec
            at = (g.base.id, self.direct_owner(now, g.base))
            if g.base.key_from and g.was_key:
                if at not in codes:
                    self._scoped_key(g.base, now)
                    codes[at] = self.scope_code(g.base, now)
                if g.was_key.rsplit("-", 1)[0] != codes[at]:
                    g.key = self._key_there(g.ref, codes[at])
            if not g.rt.lifecycle:   # no states: nothing to take up there
                continue
            if at not in flows:
                flows[at] = self._chosen_workflow(g.base, now)
            if flows[at] and flows[at] != g.gave:
                g.flow = flows[at]
                if g.flow != g.follows and (why := self._comes_to(member, g, was)):
                    (refused if g.seen else hidden).append((g, why))
        for into, more in zip((refused, hidden), self._chosen(member, mv)):
            into.extend(more)
        if refused or hidden:
            words = [why for _, why in refused[:10]]
            if hidden:
                away = {g.ref for g, _ in hidden}
                words.append("Something under it that you cannot open is under way, and cannot go on there as it is"
                             f"{self._whom_to_ask(member, [g.ref for g in mv.going if g.seen], away)}.")   # (never by a record that is hidden)
            raise Invalid(" ".join([*words, "Nothing was moved."]), words)
        for g in mv.going:
            has = self.assignee_of(g.rec)
            if has and not g.aside and not g.base.assignee and self._here(has) and not self.following.may_read(self.member(has), g.ref):
                g.gets = self._first_assignee(g.base, g.rec, ref=g.ref)

    def _key_there(self, ref: str, code: str) -> str:
        """The key ``ref`` gets under ``code``: the one it had there before (no other record is ever given it), else the next number."""
        for e in self.db.events.find({"subject": {"$in": self.refs_of(ref)}, "action": {"$in": list(KEYED_BY)}}, sort=[("seq", -1)],
                                     fields=["data.from_key"]):
            had = (e.get("data") or {}).get("from_key") or ""
            if had.rsplit("-", 1)[0] == code and not self.db.records.exists({"key": had}):
                return had
        return f"{code}-{self.db.next_seq(f'key:{code}')}"

    def _comes_to(self, member: dict, g: Going, was: dict) -> str | None:
        """How the record, which was ``was``, comes to the workflow ``g.flow``; in words, why it cannot, or None. Where the two
        workflows share its state and a record gets there with nobody asked, that is where it goes (``g.how``, ``g.at``). Else whoever
        moves it says which state (``g.choose``): one a record gets to with nobody asked, or where one begins (#768). Nothing is taken
        for the same state by its name unless a person says so."""
        wf, old = self._active_workflow(g.flow), self._active_workflow(g.follows)
        g.there = there = self._as_followed(g.base, {**g.rec, "meta": {**(g.rec.get("meta") or {}), "workflow": g.flow}})
        shared = all(state_keys.known_by_id(self, g.base, own) for own in (there, g.rt))
        stands = g.rt.state_of(g.rec)
        if g.aside or shared and g.settled or self._kept_state(g.rt, stands) or self._governed(g.base, g.rec) \
                or any(s["valid"] and s["current"] for s in self._signatures_of(g.ref, was)):
            g.how, g.by_name = THEN, not shared
            return None
        where, revised = g.stop or stands, self._was_in_force(g)
        begins = set() if revised else self._first_states(g, old)
        have = {s["id"] for s in (wf.shape or {}).get("states", [])}
        free = begins_at.free_states(self, there, wf) & have
        if shared and where in begins:
            g.how = BEGINS
            return None
        if shared and where in free:
            g.how, g.at = GOES_ON, where
            return None
        start = ((wf.shape or {}).get("start") or {}).get("to")
        # the one of its id and name it may keep where no move that asks somebody leads there: it stands there already. Another one
        # that is said passes no check at all on the way, so that nobody names a state to get past one
        kept = where in free | {start} and self._state_said(g.rt, old, where) == self._state_said(there, wf, where)
        same = where if kept else ""
        named = begins_at.open_states(self, there, wf) | {start, same}
        choices = [s["id"] for s in (wf.shape or {}).get("states", []) if s["id"] in named]
        if g.settled:   # finished: to a finished state, where the one of its name is one it may be given
            if not (same and there.is_terminal(same)):
                g.how, g.by_name = THEN, True
                return None
            choices = [s for s in choices if there.is_terminal(s)]
        if not choices:
            why = "asks somebody before a record gets there" if where in have else "has no such state"
            return (f"{self._called(member, g)} is “{self._state_said(g.rt, old, where)}”, and “{wf.title}”, which "
                    f"{schema.mid_sentence(g.base.plural)} follow there, {why}: finish it where it is.")
        g.where, g.choose = where, (f"{g.base.id}|{g.follows}|{where}", choices, same)
        return None

    def _chosen(self, member: dict, mv: Moving) -> tuple[list, list]:
        """The state each record goes to whose state is said: what was said, else (for the question, which shows it chosen, and for
        records that are not the mover's to open) the state of the same id and name. ``(refused, hidden)``."""
        refused, hidden = [], []
        seen = {g.choose[0] for g in mv.going if g.choose and g.seen}
        for g in mv.going:
            if not g.choose:
                continue
            key, choices, same = g.choose
            to = (mv.states or {}).get(key) if key in seen else None
            if to is not None and to not in choices:
                refused.append((g, f"{self._called(member, g)} cannot be taken up in {to!r} there: {self._or(g, choices)}."))
                continue
            to = to or same
            if not to:
                if key not in seen:
                    hidden.append((g, ""))
                g.how = CHOOSE
                continue
            if to != g.where and g.there.is_marked(to, "in_force") and agent_writes.mark_of(g.rec):
                (refused if g.seen else hidden).append((g, f"{self._called(member, g)} would be put into force with what an agent wrote "
                                                           f"into it that nobody has read."))
                continue
            start = ((self._active_workflow(g.flow).shape or {}).get("start") or {}).get("to")
            g.how, g.at = (BEGINS, None) if to == start else (GOES_ON, to)
        return refused, hidden

    def _state_there(self, g: Going) -> str:
        """The state a record that begins or goes on there is in then."""
        return g.at or ((self._active_workflow(g.flow).shape or {}).get("start") or {}).get("to") or ""

    def _or(self, g: Going, choices: list[str]) -> str:
        wf = self._active_workflow(g.flow)
        *first, last = [f"“{self._state_said(g.there, wf, s)}”" for s in choices]
        return f"{', '.join(first)} or {last}" if first else last

    def _states_said(self, member: dict, mv: Moving) -> list[dict]:
        """For each group of records whose state there is said (by type, workflow and state): what the question offers. Only records
        the mover may open make a group, and are counted; where there are others it says so, with no number."""
        groups: dict[str, list[Going]] = {}
        for g in mv.going:
            if g.choose:
                groups.setdefault(g.choose[0], []).append(g)
        out = []
        for key, gs in groups.items():
            mine = [g for g in gs if g.seen]
            if not mine:
                continue
            g, wf = mine[0], self._active_workflow(mine[0].flow)
            count = schema.counted(len(mine), schema.mid_sentence(g.base.label), schema.mid_sentence(g.base.plural))
            given = (mv.states or {}).get(key)
            old = self._state_said(g.rt, self._active_workflow(g.follows), g.where)
            out.append({"key": key, "from": old, "of": self._flow_said(g.follows).strip("“”"), "in": wf.title,
                        "count": count + (", and some you may not open" if len(mine) < len(gs) else ""),
                        "choices": [{"id": s, "label": self._state_said(g.there, wf, s)} for s in g.choose[1]],
                        "chosen": given or g.choose[2], "said": given is not None,
                        "needs": f"{self._called(member, g)}{f' and {len(mine) - 1} more like it' if len(mine) > 1 else ''} is “{old}”: "
                                 f"say which state of “{wf.title}” it goes to, {self._or(g, g.choose[1])}."})
        return out

    def _first_states(self, g: Going, wf) -> set[str]:
        """Where a record of the workflow is that has not begun."""
        start, initial = (((wf.shape if wf else None) or {}).get("start") or {}).get("to"), g.rt.lifecycle.get("initial")
        return {start} if g.stop and start not in g.rt.states() else {x for x in (start, initial) if x}

    def _was_in_force(self, g: Going) -> bool:
        """Whether the record was in force before: it is being revised, and does not begin."""
        lc = g.rt.lifecycle
        return bool(lc.get("in_use")) and self.db.record_versions.find_one(
            {"type": g.base.id, "id": g.rec["id"], f"data.{lc['path']}": lc["in_use"]}, fields=["version"]) is not None

    @staticmethod
    def _state_said(rt, wf, st: str) -> str:
        if st in rt.states():
            return rt.state_label(st)
        return next((s.get("label") for s in ((wf.shape if wf else None) or {}).get("states", []) if s["id"] == st), None) or st

    def _flow_said(self, wid: str | None) -> str:
        wf = self._active_workflow(wid) if wid else None
        return f"“{wf.title if wf else wid}”"

    def _title_to(self, member: dict, rec: dict) -> str:
        """The title of a record that ``member`` may open, as its page shows it to them."""
        return self.title(self.face_of(member, rec))

    def _called(self, member: dict, g: Going) -> str:
        name = self._title_to(member, g.rec)
        return f"{g.was_key}, “{name}”," if g.was_key else f"“{name}”"

    # ------------------------------------------------------------------ the question
    def _too_many(self, mv: Moving) -> bool:
        """Whether the move writes more than one transaction holds: each record, and the work that ends and begins on it."""
        return len(mv.going) + 2 * sum(1 for g in mv.going if g.how in UNDER_WAY) > self.ONE_STEP

    def _move_question(self, member: dict, mv: Moving, target: str) -> dict:
        """What is asked before the move: ``{"title", "says": [sentences], "keep": the space that may go on listing it, by title, or "",
        "lock_out": whether everyone is locked out meanwhile, "mark": what stands for this very question, "ref", "to", "states": the groups
        of records whose state there is said (``_states_said``)}``."""
        top, names = mv.top, {m["id"]: m["name"] for m in mv.who}
        under = [g for g in mv.going[1:] if g.seen and not g.aside]
        hidden = any(not g.seen and not g.aside for g in mv.going[1:])
        to, home = self.records.read(*target.split("/", 1)), self._title_to(member, mv.now) if mv.now else ""
        left = self._title_to(member, mv.was) if mv.over else ""
        place = f"the space “{home}”" if same(to, mv.now) else f"“{self._title_to(member, to)}”" + (f" in the space “{home}”" if home else "")
        own = move_words.before_a_move(self, member, [g.ref for g in mv.going if not g.aside], _ref(mv.now)) if mv.over and mv.now else []
        keep = left if left and self._may_go_on_listing(member, mv) else ""
        says = [*self._along_said(under, hidden), *self._keys_said(top, under), *self._workflows_said(top, under),
                *self._people_said(mv, names), *self._assignees_said(top, under, names)]
        if mv.section:
            says.append(f"It leaves the section “{mv.section}”.")
        if mv.over:
            says.append(f"“{left}” no longer lists it{', unless you ask for that' if keep else ''}.")
        lock_out = self._too_many(mv)
        if lock_out:
            says.append(f"These are {len(mv.going):,} records, more than are moved while people work: everyone is locked out of Nova while it "
                        f"runs, you included.")
        # what is agreed to: all of it but the numbers of the keys, which another record may be given first
        agreed = [top.ref, target, sorted(self._who_opens(mv.who, top.ref)), own,
                  [[g.ref, (g.key or "").rsplit("-", 1)[0], g.flow, *((g.choose,) if g.choose else (g.how, g.at)), g.gets]
                   for g in mv.going]]   # (what is said of a state is no part of the question: what may be said is)
        return {"states": self._states_said(member, mv), "ref": top.ref, "to": target, "title": f"Move “{self._title_to(member, top.rec)}” to {place}?", "says": [*says, *own], "keep": keep,
                "lock_out": lock_out, "mark": hashlib.sha256(json.dumps(agreed).encode()).hexdigest()[:24]}

    @staticmethod
    def _along_said(under: list[Going], hidden: bool) -> list[str]:
        if not under:
            return ["Something under it that you cannot open goes with it."] if hidden else []
        return [f"What is under it goes with it: {schema.counted(len(under), 'record')}{', and something you cannot open' if hidden else ''}."]

    def _keys_said(self, top: Going, under: list[Going]) -> list[str]:
        n = sum(1 for g in under if g.key)
        if not (top.key or n):
            return [f"It keeps its key, {top.was_key}."] if top.was_key else []
        others = f"{schema.counted(n, 'record')} under it get{'s' if n == 1 else ''} {'a new key' if n == 1 else 'new keys'}"
        if not top.key:
            return [f"{others}. The old one{'' if n == 1 else 's'} still find{'s' if n == 1 else ''} {'it' if n == 1 else 'them'}."]
        return [f"Its key {top.was_key} becomes {top.key}, or the next one free by then{f', and {others}' if n else ''}. "
                f"{'The old keys still find them' if n else 'The old key still finds it'}."]

    def _workflows_said(self, top: Going, under: list[Going]) -> list[str]:
        changed = [g for g in (top, *under) if g.how]
        if not changed:
            return ["The workflow stays the same, and the work on it goes on."] if any(g.rt.workflow for g in (top, *under)) else []
        out = []
        if top.how:
            new, old, state = self._flow_said(top.flow), self._flow_said(top.follows), top.rt.state_label(top.rt.state_of(top.rec))
            if top.how == THEN:
                out.append(f"It stays “{state}”, with what was signed, and follows {new} from its next change on.")
            elif top.how == CHOOSE:
                out.append(f"It follows {new} there, not {old}, from the state you say.")
            else:
                wf = self._active_workflow(top.flow)
                at = top.at or ((wf.shape or {}).get("start") or {}).get("to") or ""
                said = self._state_said(top.rt, wf, at)
                way = "begins at" if top.how == BEGINS else "goes on from" if at == (top.stop or top.rt.state_of(top.rec)) else "goes to"
                out.append(f"It follows {new} there, not {old}, and {way} “{said}”.")
        groups: dict[tuple, list[Going]] = {}
        for g in under:
            if g.how:
                groups.setdefault((g.base.id, g.follows, g.flow), []).append(g)
        for (_, old, new), gs in groups.items():
            rt, n = gs[0].base, {how: sum(1 for g in gs if g.how == how) for how in (BEGINS, GOES_ON, THEN)}
            moved = sum(1 for g in gs if g.how == GOES_ON and g.at != (g.stop or g.rt.state_of(g.rec)))
            chosen = moved + sum(1 for g in gs if g.how == CHOOSE)
            n[GOES_ON] -= moved
            what = schema.counted(len(gs), schema.mid_sentence(rt.label), schema.mid_sentence(rt.plural))
            ways = [f"{n[BEGINS]} begin{'s' if n[BEGINS] == 1 else ''} it" if n[BEGINS] else "",
                    f"{n[GOES_ON]} go{'es' if n[GOES_ON] == 1 else ''} on from the state {'it is' if n[GOES_ON] == 1 else 'they are'} in"
                    if n[GOES_ON] else "",
                    f"{chosen} go{'es' if chosen == 1 else ''} to the state said for {'it' if chosen == 1 else 'them'}" if chosen else "",
                    f"{n[THEN]} {'is' if n[THEN] == 1 else 'are'} finished, signed or in force, and follow{'s' if n[THEN] == 1 else ''} it from "
                    f"{'its' if n[THEN] == 1 else 'their'} next change on" if n[THEN] else ""]
            out.append(f"Under it, {what} follow{'s' if len(gs) == 1 else ''} {self._flow_said(new)} there, not {self._flow_said(old)}: "
                       f"{_and([w for w in ways if w])}.")
        if any(g.by_name for g in (top, *under)):
            out.append("What is finished or signed is taken up there, at its next change, in the state of the same name.")
        return out

    def _people_said(self, mv: Moving, names: dict[str, str]) -> list[str]:
        named = lambda ids: _and(sorted((names[m] for m in ids), key=str.casefold))   # noqa: E731
        was, now = mv.opened[mv.top.ref], self._who_opens(mv.who, mv.top.ref)
        people = {m["id"] for m in mv.who if m["kind"] == "person"}
        all_, more, less = people <= now, now - was, was - now   # (everyone: an agent is named, where it changes something for one)
        if was == now:
            out = ["Everyone here can open it, as now." if all_ else f"The same people can open it as now: {named(now)}." if now else
                   "Nobody can open it, as now."]
        else:
            out = [f"Afterwards {'everyone here' if all_ else named(now) if now else 'nobody'} can open it."]
            if more and more != now and not (all_ and more <= people):
                out.append(f"{named(more)} could not before.")
            if less:
                out.append(f"{named(less)} no longer can.")
        under: dict[str, tuple[set[str], set[str]]] = {}
        for ref, before in list(mv.opened.items())[1:]:
            after = self._who_opens(mv.who, ref)
            gone, new = under.setdefault(schema.mid_sentence(self.record_type_for_reading(ref.split("/", 1)[0]).plural), (set(), set()))
            gone |= (before - after) - less
            new |= (after - before) - more
        for what, (gone, new) in under.items():
            if gone:
                out.append(f"{named(gone)} can no longer open the {what} under it.")
            if new:
                out.append(f"{named(new)} can then open the {what} under it.")
        return out

    def _assignees_said(self, top: Going, under: list[Going], names: dict[str, str]) -> list[str]:
        out, groups = [], {}
        if top.gets:
            out.append(f"It is with {names.get(self.assignee_of(top.rec), 'someone')}, who cannot open it there: it goes to "
                       f"{names.get(top.gets, top.gets)}.")
        for g in under:
            if g.gets:
                groups.setdefault((self.assignee_of(g.rec), g.gets), []).append(g)
        for (was, now), gs in groups.items():
            one = len(gs) == 1
            out.append(f"{schema.counted(len(gs), 'record')} under it {'is' if one else 'are'} with {names.get(was, 'someone')}, who cannot open "
                       f"{'it' if one else 'them'} there: {'it goes' if one else 'they go'} to {names.get(now, now)}.")
        return out

    def _may_go_on_listing(self, member: dict, mv: Moving) -> bool:
        """Whether ``member`` may ask that the space the record leaves lists it still (``add_to_space``)."""
        return self.listable(mv.top.base) and self._takes_kind(mv.was["resourceType"], mv.top.base) \
            and self.list_refusal(member, mv.was) is None and not specifications.refusal(self, mv.top.base, mv.was)

    # ------------------------------------------------------------------ the move itself
    def _moved_over(self, member: dict, mv: Moving, target: str, data: dict, *, agreed=None, keep_listed: bool = False,
                    locked_out: bool = False, others_open: set[str] = frozenset()) -> int:
        """The rest of a move, once the record is at ``target`` (``Hub.place``): the question, unless it was ``agreed`` to (its mark, or
        True from Nova's own code), then what it says. ``data``: what the event says of the place. ``locked_out``: everyone is.
        ``others_open``: the records that others may open now, or fewer. The event."""
        from .hub import Invalid, MoveAsks
        self._given_there(member, mv)
        if not (mv.over or any(g.key or g.how for g in mv.going)):
            seq = self.track.append(member, "record.moved", mv.top.ref, data=data)
            self.work_goes_back(member, others_open, cause=seq)
            return seq
        if self._too_many(mv) and not locked_out and not (member.get("kind") == "person" and self.is_policy_owner(member)):
            raise Invalid(LOCKS_OUT)
        ask = self._move_question(member, mv, target)
        unsaid = [x["needs"] for x in ask["states"] if not x["said"]]
        if agreed is not True and agreed != ask["mark"] or ask["lock_out"] and not locked_out:
            raise MoveAsks(ask)
        if unsaid:
            raise Invalid(" ".join([*unsaid, "Nothing was moved."]), unsaid)
        top, refs = mv.top, [g.ref for g in mv.going]
        spaces = {"spaces": {"from": mv.was and _ref(mv.was), "to": mv.now and _ref(mv.now)}} if mv.over else {}
        seq = self.track.append(member, "record.moved", top.ref, data={
            **data, **spaces, **({"from_key": top.was_key, "key": top.key} if top.key else {}),
            **({"workflow": {"from": top.follows, "to": top.flow, "how": top.how, **({"state": top.at} if top.at else {}),
                             **({"from_state": top.where} if top.choose else {})}} if top.how else {}),
        })
        for g in mv.going:
            if g.key or g.flow:
                then = g.flow if g.how == THEN else None if g.flow else (g.rec.get("meta") or {}).get("then_workflow")
                self.records.moved_over(*g.ref.split("/", 1), key=g.key, then=then,
                                        workflow=g.flow if g.how in (BEGINS, GOES_ON) else None)
            if g.key and g is not top:
                self.track.append(member, "record.rekeyed", g.ref, cause=seq, data={
                    "from_key": g.was_key, "key": g.key, "from_scope": mv.was and _ref(mv.was), "scope": mv.now and _ref(mv.now),
                    **({"then_workflow": g.flow} if g.how == THEN else {})})
        if mv.now is not None:   # it lists it no longer beside what it holds: it holds it
            self.db.space_lists.delete({"space": _ref(mv.now), "ref": {"$in": refs}})
        had, was_with = self._hands(refs), {g.ref: self.assignee_of(g.rec) for g in mv.going}
        with self.engine.telling_once() as told:
            for g in mv.going:   # who has each first: the work of a record goes with it
                if g.gets:
                    self._give(member, g.ref, self.records.read(*g.ref.split("/", 1)), g.gets, cause=seq, tell=False)
            for g in mv.going:
                if g.how in (BEGINS, GOES_ON):
                    self._work_begins_there(member, mv, g, seq)
            # what somebody can't open there, or is on no list there to do, isn't theirs any more
            here, was = {*refs, *others_open}, Said(permission_lines.in_force(self, specifications.followed(self, permission_lines.TYPE, mv.was)))
            idle = self.nobody_does(here, was, was)
            handed = self.work_goes_back(member, here, cause=seq, was=was)
        if keep_listed and mv.over:
            self.add_to_space(member, top.ref, _ref(mv.was))
        self._tell_of_move(member, mv, had, was_with, {p for p, _ in told}, seq)
        self.tell_groups(member, here, handed, "What it is about was moved to another place.", seq, idle)
        return seq

    def _hands(self, refs: list[str]) -> dict[str, dict[str, str]]:
        """The open work on each of ``refs`` that is in somebody's hands: ``{ref: {item id: member id}}``."""
        runs = {r["_id"]: r["record"] for r in self.db.runs.find({"record": {"$in": refs}, "status": "running"}, fields=["record"])}
        out: dict[str, dict[str, str]] = {}
        for item in self.db.items.find({"run_id": {"$in": list(runs)}, "kind": {"$in": ["task", "gate"]},
                                        "status": {"$in": ["open", "claimed"]}}):
            if who := self.engine.holder(item):
                out.setdefault(runs[item["run_id"]], {})[item["_id"]] = who
        return out

    def _work_begins_there(self, member: dict, mv: Moving, g: Going, cause: int) -> None:
        """The run of the workflow the record followed ends, and the new space's begins, with its work given to whoever had it."""
        from .hub import HubError, Invalid
        space = f"“{self.title(mv.now)}”" if mv.now else "another place"
        why = f"moved to {space}, where {schema.mid_sentence(g.base.plural)} follow {self._flow_said(g.flow)}"
        if g is not mv.top:
            cause = self.track.append(member, "record.handed_over", g.ref, cause=cause, data={
                "from": g.follows, "to": g.flow, **({"from_state": g.where, "to_state": self._state_there(g)} if g.choose else {})})
        hands = self._hands([g.ref]).get(g.ref, {})
        holder = None
        for r in self.db.runs.find({"workflow_id": g.follows, "record": g.ref, "status": "running"}, fields=["id", "item"]):
            holder = hands.get(r.get("item")) or holder
            self.engine.stop(member, r["id"], why, cause)
        if g.choose:
            self._put_in(member, g, cause)
        try:
            self._starts_handed(member, g.base, g.ref, g.follows, g.flow, g.at, cause, holder)
        except HubError as exc:
            name = self._called(member, g) if g.seen else "Something under it that you cannot open"
            raise Invalid(f"{name} cannot begin {self._flow_said(g.flow)} there{f': {exc}' if g.seen else '.'} Nothing was moved.") from exc

    def _put_in(self, member: dict, g: Going, cause: int) -> None:
        """The state that was said for the record, written where it is another than the one it has: a version of its own, with the event
        of a change of state, so its history says from which to which, and who."""
        rec, path = self.records.read(*g.ref.split("/", 1)), g.there.lifecycle["path"]
        stored, at = g.rt.state_of(rec), self._state_there(g)
        to = status_at(self._active_workflow(g.flow).shape, at, g.there.states(), at)
        if to == stored:
            return
        group = state_moves.Group(g.base.id, g.follows, stored, g.flow, g.rt, g.there, path)
        state_moves._write(self, member, [g.ref], {g.ref: (group, to)}, None, cause, "Moved to another space")
        self._power_follows(member, g.there, g.ref, (stored, to), self.records.read(*g.ref.split("/", 1)), cause)

    def _starts_handed(self, member: dict, base, ref: str, old: str, new: str, at: str | None, cause: int | None,
                       holder: str | None = None) -> None:
        """A run of ``new`` about a record that followed ``old``, where the type starts one: in the state ``at``, or from its first. Who
        began the work and who did it so far still count (``previous``, ``began``), so nobody approves their own work there. ``holder``:
        who had it in hand, who is given it where they may have it and no step says whose it is."""
        rec = self.records.read(*ref.split("/", 1))
        rt = self.type_for(base, rec)
        if getattr(self, "_upgrading", False) or self.record_workflow(rt) != new or schema.starts_workflow(rt, rec) != new \
                or self._governed(rt, rec):
            return
        wf = self._active_workflow(new)
        state = at or ((wf.shape or {}).get("start") or {}).get("to")
        if at and self._rests(rt, at) and not any(s.at_state == at for s in wf.steps):
            return   # it is finished, and there is no work in it there
        picks = {f"{new}/{s.id}": holder for s in wf.steps if s.at_state == state and s.kind in ("task", "gate") and not s.assign_to} if holder else {}
        last = self.db.runs.find_one({"workflow_id": old, "record": ref}, sort=RUNS_NEWEST, fields=["id", "started_by"]) or {}
        with self.engine.holding(picks, if_they_may=True):
            self.engine.start(self._starter(member, base), new, record=ref, cause=cause, via_automation=True, on_create=True, at_state=at,
                              previous=last.get("id"), began=last.get("started_by"))

    # ------------------------------------------------------------------ who is told
    def _tell_of_move(self, member: dict, mv: Moving, had: dict, was_with: dict, told: set[str], cause: int) -> None:
        """Whoever had a record that is not finished, or work on one, and whoever has it now, is told of the move once, where it changed
        something for them. One who cannot open it any more is told no more than that: not where it is. And one whom a limit keeps from it
        there is told nothing (``nova/limits.py``)."""
        now, rows, reach = self._hands([g.ref for g in mv.going]), {}, {}
        for g in mv.going:
            if g.aside or g.settled:
                continue
            before = {was_with[g.ref], *had.get(g.ref, {}).values()} - {None}
            after = {self.assignee_of(self.records.read(*g.ref.split("/", 1))), *now.get(g.ref, {}).values()} - {None}
            for who in before | after:
                if who == member.get("id") or (self.db.members.get(who) or {}).get("kind") != "person":
                    continue
                if not self.following.may_read(self.member(who), g.ref):
                    of = reach.get(who) or reach.setdefault(who, self.reach(self.member(who)))
                    if not of.limit_kept_from(g.ref):
                        rows.setdefault(who, {}).setdefault("lost", []).append(g)
                elif who in after and who not in before:
                    rows.setdefault(who, {}).setdefault("new", []).append(g)
                elif g.how and (who in after or who in told):
                    rows.setdefault(who, {}).setdefault("goes on", []).append(g)
                elif g.how:
                    rows.setdefault(who, {}).setdefault("ended", []).append(g)
                elif who in had.get(g.ref, {}).values() and who not in now.get(g.ref, {}).values():
                    rows.setdefault(who, {}).setdefault("others", []).append(g)
        by, space = notices.who(member), notices.when(["“", notices.named(_ref(mv.now)), "”"], "another place", opens=[_ref(mv.now)]) if mv.now else "another place"
        for who, ways in sorted(rows.items()):
            seen = [g for way in ("goes on", "new", "ended", "others") for g in ways.get(way, [])]
            gone = ways.get("lost", [])
            says = []
            for way, one, many in (("goes on", "The work on it is yours there too", "The work on them is yours there too"),
                                   ("new", "It is yours now", "They are yours now"),
                                   ("ended", "The work you had on it has ended", "The work you had on them has ended"),
                                   ("others", "Others do the work on it there", "Others do the work on them there")):
                if gs := ways.get(way):
                    says += [f"{' ' if says else ''}{one if len(gs) == 1 else many}: ", self._now_called(gs), "."]
            if gone:   # by the key they knew it by
                says.append(f"{' ' if says else ''}{notices.listed([g.was_key or schema.mid_sentence(g.base.label) for g in gone])} went where you cannot open "
                            f"{'it: it is' if len(gone) == 1 else 'them: they are'} no longer yours.")
            alone = seen[0] if len(seen) == 1 and not gone else None
            title = [by, " moved ", self._now_called([alone]), " to ", space, "."] if alone else [by, f" moved {len(seen)} records you have to ", space, "."] \
                if seen else [by, f" moved {gone[0].was_key or 'a record'} you had."] if len(gone) == 1 else [by, f" moved {len(gone)} records you had."]
            self.given._tell(member, who, cause, title, says, alone.ref if alone else None)

    @staticmethod
    def _now_called(going: list[Going]) -> dict:
        return notices.records([g.ref for g in going], [f" (it was {g.was_key})" if g.key else "" for g in going])

    # ------------------------------------------------------------------ a write that names another place
    def _moved_first(self, member: dict, rt, ref: str, before: dict, data: dict, **how) -> tuple[dict, dict, bool]:
        """A person's, an agent's or an import's write that keeps the record in another space (its Location, on a form or through the
        API): it is moved there as any move is, and the rest of ``data`` is written there. ``(the record as it is then, what is left to
        write, whether it was moved)``."""
        from .hub import Invalid, MoveAsks
        if not rt.owner or rt.part_of:
            return before, data, False
        after = {k: v for k, v in {**before, **{k: v for k, v in data.items() if k not in ("resourceType", "id", "meta")}}.items() if v is not None}
        after = {k: v for k, v in self.owner_follows_parent(rt, before, after).items() if v is not None}
        owner = rt.owner["path"]
        to = schema.ref_of(schema.first(after, owner))
        if not to or to == schema.ref_of(schema.first(before, owner)):
            return before, data, False
        was = specifications.space_of(self, before)
        if was is None or same(was, specifications.space_of(self, after)):
            return before, data, False
        try:
            self._place_at(member, rt, ref, before, self.resolve_ref(to) or to, **how)
        except MoveAsks as exc:
            if exc.ask["lock_out"]:   # not with a change of something else beside it
                raise Invalid(LOCKS_OUT) from None
            raise
        now = self.records.read(*ref.split("/", 1))
        places = {p.split(".")[0] for p in (owner, rt.parent and rt.field(rt.parent)["path"]) if p}
        left = {f["path"].split(".")[0] for f in rt.fields if f.get("section")}   # (a form sends the section it left, too)
        rest = {k: v for k, v in data.items() if k not in places and not (k in left and v == before.get(k))}
        return now, rest, True

    def _keys_below(self, member: dict, ref: str, cause: int | None, run_id: str | None) -> None:
        """What is under a record that a workflow gave to another owner is keyed by its code there, too."""
        for r, rec in self.records.read_many(self.owned_below(ref)).items():
            rt, key = self.record_type_for_reading(rec["resourceType"]), (rec.get("meta") or {}).get("key")
            code = self.scope_code(rt, rec) if rt is not None and key and (rt.key_from or {}).get("owner") else None
            if code and key.rsplit("-", 1)[0] != code:
                new = self._key_there(r, code)
                self.records.moved_over(*r.split("/", 1), key=new, then=(rec.get("meta") or {}).get("then_workflow"))
                self.track.append(member, "record.rekeyed", r, cause=cause, run_id=run_id,
                                  data={"from_key": key, "key": new, "from_scope": None, "scope": (self.owner_scope(rec, None, rt) or (None,))[0]})

    # ------------------------------------------------------------------ the first change after it
    def _then_followed(self, rt, before: dict, after: dict, run_id: str | None) -> tuple[str, str] | None:
        """``(the workflow it follows, its space's)`` for a record that was kept as it was when it was moved (``meta.then_workflow``) and is
        changed now to ``after``, or None: it was not, or its space's workflow does not take it up in the state it is in then. Not by a
        step of the work under way on it: that goes on as it began."""
        then, old = (before.get("meta") or {}).get("then_workflow"), (rt.workflow or {}).get("id")
        wf = self._active_workflow(then) if then and then != old and not getattr(self, "_upgrading", False) else None
        if wf is None or not rt.lifecycle or run_id and self.db.runs.exists({"_id": run_id, "workflow_id": old, "status": "running"}):
            return None
        there = self._as_followed(rt.as_named or rt, {**after, "meta": {**(before.get("meta") or {}), "workflow": then}})
        st, own = there.state_of(after), self.type_for(rt, before)
        if st not in {s["id"] for s in (wf.shape or {}).get("states", [])}:
            return None
        # a state of one workflow is no state of another's, unless both share the type's or it has the same name there, which whoever
        # moved it was told and agreed to (``_workflows_said``)
        if not all(state_keys.known_by_id(self, rt, x) for x in (there, own)) and own.state_label(st) != there.state_label(st):
            return None
        return (old, then) if self._rests(there, st) or st in begins_at.free_states(self, there, wf) else None

    def _rests(self, rt, st: str | None) -> bool:
        """Whether a record in ``st`` is finished or kept as it is, so nobody is given work on it."""
        return rt.is_terminal(st) or self._kept_state(rt, st)

    # ------------------------------------------------------------------ more than one transaction holds
    def move_locked_out(self, member: dict, ref: str, to: str, *, agreed: str, keep_listed: bool = False, states: dict | None = None,
                        begun: threading.Event | None = None) -> dict:
        """``Hub.place`` of a record with more under it than one transaction holds, once a policy owner agreed to its question: made
        beside the database with everyone locked out, whole or not at all (``nova/lockout.py``)."""
        from .authz import LocalAuthorizer
        from .hub import Denied
        from .lockout import LockOut
        if member.get("kind") != "person" or not self.is_policy_owner(member):
            raise Denied("only a policy owner locks everyone out of Nova")
        self.sync_modules()
        with LockOut(self.db, self.engine.now().strftime("%H:%M"), begun, doing="Records are being moved to another space") as side:
            beside = type(self)(self.state_dir, database=side, authorizer=None if isinstance(self.authz, LocalAuthorizer) else self.authz)
            beside.alone_via = self.alone_via
            out = beside.place(member, ref, to, agreed=agreed, keep_listed=keep_listed, states=states, locked_out=True)
        self.sync_modules()
        return out

    def start_move_locked_out(self, member: dict, ref: str, to: str, *, agreed: str, keep_listed: bool = False,
                              states: dict | None = None) -> threading.Thread:
        """The same in a thread of its own, for a page: gives back once nobody comes in any more, and raises what kept it from beginning.
        Whoever started it is told where it fails after that."""
        from .lockout import outlasted
        begun, failed = threading.Event(), []

        def run():
            try:
                self.move_locked_out(member, ref, to, agreed=agreed, keep_listed=keep_listed, states=states, begun=begun)
            except Exception as exc:  # noqa: BLE001 - said to whoever started it
                if not begun.is_set():
                    return failed.append(exc)
                why = schema.sentence(str(exc))

                def tell():
                    with self.db:
                        seq = self.track.append(member, "record.not_moved", ref, data={"to": to, "why": why[:500]})
                        self.given._tell(member, member["id"], seq, [notices.key(ref), " was not moved."],
                                         [notices.when(f"{why} ", opens=[ref]), "Everything is as it was."], ref)
                outlasted(tell)
            finally:
                begun.set()
        t = threading.Thread(target=contextvars.copy_context().run, args=(run,), name="move", daemon=True)
        t.start()
        begun.wait()
        if failed:
            raise failed[0]
        return t
