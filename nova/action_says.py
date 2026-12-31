"""What an own action says and does about other records (#770): a comment on one (``comments``), a notice to a named group or person
(``notices``) and a move of one (``moves``). Its definition names each (``writes.comments``, ``writes.tells``, ``writes.move``),
``actions.check_writes`` holds the answer to that, and here it is asked again of the records themselves, as the writes are made.

One rule for all three: what an action read goes only where it could go by a change of another record (``Engine._own_change_kept``: the same
permission specification, every limit), and what whoever set it going may not do is not done for them. A refusal of a record says the same
words whether it is there or not."""

from __future__ import annotations

import dataclasses

from . import agent_writes, limits, notices, schema, web_access
from .actions import KeptApart
from .states import ways

NOT_THERE = "the action would {doing} a record it may not {doing_on}, or one that is not there"


class Says:
    """The writes about other records of one answer. ``note(ref, names)`` puts the unread mark on a record before it is written, ``mark(ref)``
    says it holds words from outside."""

    def __init__(self, engine, run: dict, step, block, *, note, mark, outside: bool, cause):
        self.engine, self.hub, self.run, self.step, self.block = engine, engine.hub, run, step, block
        self.note, self.mark, self.outside, self.cause = note, mark, outside, cause
        self.mine = str(run["record"])

    def _record(self, ref: str, doing: str, doing_on: str, may: str) -> str:
        """``ref``, for a comment or a move: the step names its type, whoever set the action going (or the workflow) may open it and may do
        this to it."""
        hub, asks = self.hub, self.block.asks
        type_id, _, rid = ref.partition("/")
        rt = hub.record_type(type_id)
        if rt is None or not any(hub.is_a(type_id, x) for x in self.step.writes):
            raise ValueError(f"the action would {doing} a record of a type the step that calls it does not name (writes)")
        from .hub import HubError
        try:
            with asks._reader() as member:
                if member.get("kind") == "automation":
                    asks._not_named(ref, rt)
                ok = asks._read(member, rt, rid) is not None
                if ok and member.get("kind") != "automation":
                    if may == "comment":
                        from .live import live_of
                        hub.require_listed(member, "comment", ref, f"comment on {hub.records_words(type_id)}")
                        live_of(hub)._reached(member, ref, "comment on it")
                    else:
                        ok = bool(hub.may(member, may, ref))
        except (HubError, ValueError):
            ok = False
        if not ok:
            raise ValueError(NOT_THERE.format(doing=doing, doing_on=doing_on))
        return ref

    def comments(self, asked: list[dict]) -> None:
        from .live import live_of
        for c in asked:
            ref = self._record(c["ref"], "comment on", "comment on", "comment")
            held = limits.holding(self.hub, ref)
            self.engine._own_change_kept(self.run, self.block, ref, held, "comment on")
            self.note(ref, ["comment"], words=True)
            # written as the workflow, in nobody's name: it mentions nobody
            live_of(self.hub).comment(self.engine.automation_actor(self.run), ref, c["body"], run=self.run["id"], elsewhere=True,
                                      fetched=self.outside, cause=self.cause)

    def moves(self, asked: list[dict], act) -> list[str]:
        """Each record moved, by the way out its own workflow has, as a workflow's write of its state does. Returns the types moved."""
        moved = []
        for m in asked:
            ref = self._record(m["ref"], "move", "move", "move")
            if ref == self.mine:
                raise ValueError("the action would move the record it works on: its own workflow does that (moves are of other records)")
            rec = self.hub.records.read(*ref.split("/", 1))
            rt = self.hub.type_for(self.hub.record_type(ref.partition("/")[0]), rec)
            if rt.lifecycle and rt.state_of(rec) == m["to"]:
                continue   # already there
            self._way_out(rt, ref, rec, m["to"])
            held = limits.holding(self.hub, ref)
            self.note(ref, [rt.lifecycle["field"]], words=False)
            try:
                act("record.update", {"ref": ref, "set": {rt.lifecycle["path"]: m["to"]}})
            except Exception:  # noqa: BLE001 - why is about the other record, which not everybody who reads this run may open
                raise ValueError("the action would move a record, and that move was refused") from None
            self.engine._own_change_kept(self.run, self.block, ref, held, "move")
            self.mark(ref)
            moved.append(rt.id)
        return moved

    def _way_out(self, rt, ref: str, rec: dict, to: str) -> None:
        """Refuse unless the record's own workflow has a way from where it is to ``to`` that nobody signs for, out of a state no decision is taken
        in, with no decision open."""
        hub = self.hub
        refused = ValueError("the action would move a record a way its workflow does not let it: only a way out of where it is, that nobody "
                             "signs for or decides, is taken")
        if not rt.lifecycle:
            raise refused
        old = rt.state_of(rec)
        t = rt.transition(old, to)
        own = hub.workflow_at(hub._own_workflow(rt), ref)
        if t is None or t.get("sign") or t.get("entry") or t.get("pull_back") or own is None:
            raise refused
        if any(g["moves_to"] == to and (not g["states"] or old in g["states"]) for g in rt.signatures):   # a person's signature makes this one
            raise refused
        if any(s.kind == "gate" and s.at_state == old for s in own.steps):   # (with a run at it or none: the decision is not passed by)
            raise refused
        for wf, run in hub._walking(rt, ref):
            if wf.id == own.id:
                at = (run or {}).get("at")
                if not any(e["to"] == to and e["from"] in (at, old) for e in ways(wf.shape or {})):
                    raise refused
        opened = hub.open_step(rt, ref)
        if opened and (opened[2].kind != "task" or web_access.decides_on_draft(opened[1], opened[2], hub.web_roles(), hub.pack)):
            raise refused

    def _people_read(self, a) -> set[str]:
        """The members named in the person fields the definition names, on the records the action was given those fields of, as they are now."""
        out: set[str] = set()
        given = {ref: set(names) for ref, names in self.block.asks.read_for.items()}
        given[self.mine] = given.get(self.mine, set()) | set(a.reads)
        for ref, names in given.items():
            rec = self.hub.records.read(*ref.split("/", 1))
            rt = self.hub.record_type(ref.partition("/")[0])
            for name in names & set(a.tell_people):
                if rec is not None and (f := rt.field(name)) is not None and f["type"] == "member":
                    for v in schema.get(rec, f["path"]):
                        out.update(x for x in (v if isinstance(v, list) else [v]) if isinstance(x, str) and x)
        return out

    def _may_hear(self, mid: str, ref: str) -> bool:
        """Whether the person may open the record the notice is of, and everything the action was given that its words may say."""
        hub = self.hub
        member = hub.member(mid)
        given = {r: list(names) for r, names in self.block.asks.read_for.items()}
        given[self.mine] = [*given.get(self.mine, ()), *self.block.action.reads]
        for other in dict.fromkeys([ref, *self.block.given]):
            given.setdefault(other, [])
        for other, names in given.items():
            if not self.engine.may_be_given(member, other) or not agent_writes._opens(hub, member, other):
                return False
            rec = hub.records.read(*other.split("/", 1))
            if names and rec is not None and not agent_writes._sees(hub, member, rec, names):
                return False
        return True

    def notices(self, asked: list[dict]) -> set[str]:
        """Tell each, one notice a person. Returns those left out, who may not open what it is about."""
        a, hub, asks = self.block.action, self.hub, self.block.asks
        left: set[str] = set()
        if not asked:
            return left
        given = {self.mine, *self.block.given, *asks.read_for}
        allowed = self._people_read(a)
        scheme = hub.record_type(self.mine.partition("/")[0]).scheme
        for n in asked:
            ref, text = n["ref"], n["text"]
            named = [r for p in (text if isinstance(text, list) else []) if isinstance(p, dict) for r in p.values()]
            if any(r not in given for r in (ref, *named)):
                raise ValueError("its notice is of, or names, a record it was not given")
            if hub.record_type(ref.partition("/")[0]).scheme != scheme:
                raise KeptApart("the action would tell somebody of a record kept in another access scheme than the one it works on")
            self.engine._own_change_kept(self.run, self.block, ref, limits.holding(hub, ref), "tell somebody of")
            self.note(ref, [], words=True)
            to = n["to"]
            if "group" in to:
                people = [m["id"] for m in hub.active_holders(to["group"], persons_only=True)]
            elif to["person"] in allowed:
                m = hub.db.members.find_one({"_id": to["person"]}, fields=["status", "kind"])
                people = [to["person"]] if m and m["status"] == "active" and m["kind"] == "person" else []
            else:
                raise ValueError("the action would tell somebody who is in no person field it read (writes.tells.people)")
            said = [p[:200] if isinstance(p, str) else notices.key(p["key"]) if "key" in p else notices.named(p["title"])
                    for p in text] if isinstance(text, list) else [text.strip()[:200]]
            words = notices.when(said, ["Something about ", notices.key(ref), "."], step=self.step.id,
                                 opens=list(dict.fromkeys([ref, self.mine, *self.block.given])))
            for mid in people:
                if self._may_hear(mid, ref):
                    self.engine._notice(self.run, self.step, [words], assignee=mid, about=ref)
                else:
                    left.add(mid)
        return left


def step_for(step, ref: str):
    """The step as one that names the record it writes, for ``record.update``."""
    return dataclasses.replace(step, params={"ref": ref})


def left_words(n: int) -> str:
    return f"{n} {'person was' if n == 1 else 'people were'} not told"
