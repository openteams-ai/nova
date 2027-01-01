"""Coming back: a finished record that is pulled back, and one that whoever sent it on takes back.

*Pulled back.* A state in which the work is finished may have a way out to one in which it is not (``RecordType.pulls_back``): a move someone
makes by hand, and says why. The workflow writes it as an edge out of that state (``states.compile_states``, its ``pull_backs``), or the type as a
move of its own. The record is open again, and its work begins again there, given to somebody. What was signed stays in its history. Nothing
above it moves: a finished record it sits under says that something under it came back (``pulled_back_under``), and a workflow may listen for it
(``event.pulled_back`` of ``record.transitioned``).

*Taken back.* Whoever sent a record on may take it back until the next person has acted on it. It is where they sent it from, with the work they
had there, and nobody is asked why: it is as if they had not sent it yet. It is a person's own act, never an agent's.

Mixed into Hub."""
from __future__ import annotations

from . import acting, hooks, schema
from .states import status_at, terminal_states
from .store import DESC, RUNS_NEWEST

SENT = ("item.completed", "gate.decided", "record.transitioned")   # what sends a record on: work done, a decision made, a move by hand
ACTED = (*SENT, "item.claimed", "record.updated", "record.signed", "hold.decided")   # what the next person does with it
_WORDS = ("string", "text", "markdown")
NOTHING_TO_TAKE_BACK = "There is nothing to take back: you did not send it where it is now, or nobody is waited for there."


class PullBackMixin:
    @staticmethod
    def asks_why(rt, t: dict, st) -> bool:
        """Whether the move ``t`` of a record in the state ``st`` pulls it back and asks why in its comment: it always says why, there or
        in the words of a field it requires (a document's reason for the revision)."""
        return rt.pulls_back(st, t["to"]) and not any((rt.field(n) or {}).get("type") in _WORDS for n in t["requires"])

    def _back_at(self, rt, owner: str, t: dict, rec: dict) -> str | None:
        """The state its own workflow takes a record up in that the move ``t`` pulled back: the one it came back to, when that has work,
        so that what the workflow did as it began (a proposal filled from its template) is not done over. None: from its start, as ever."""
        if not (t.get("pull_back") or any(rt.pulls_back(f, t["to"]) for f in t["from"])):
            return None
        state, takes = rt.state_of(rec), self.engine.takes_up_in(self.workflow(owner)[0], rt)
        if takes is None or state not in takes[1] or state in takes[0] and not t.get("pull_back"):
            return None
        return state

    # ---------------------------------------------------------------- what is under a finished record
    def pulled_back_under(self, member: dict, rt, rec: dict) -> list[str]:
        """The records right under the finished record ``rec`` that were pulled back since it was finished and are open again, by reference:
        those ``member`` may read. It stays as it is: the same work may not need doing again."""
        if not rt.is_terminal(rt.state_of(rec)):
            return []
        ref = f"{rec['resourceType']}/{rec['id']}"
        done = self.db.events.find_one({"action": "record.transitioned", "subject": {"$in": self.refs_of(ref)}}, sort=[("seq", DESC)], fields=["seq"])
        under = {r: None for r in self.owned_directly(ref)}
        under.update((f"{k['resourceType']}/{k['id']}", None) for k in self.children(member, ref))
        if not done or not under:
            return []
        back = {e["subject"] for e in self.db.events.find({"action": "record.transitioned", "subject": {"$in": list(under)}, "data.pulled_back": True,
                                                           "seq": {"$gt": done["seq"]}}, fields=["subject"])}
        kids = self.reachable([r for r in self.records.read_many(sorted(back)).values() if self.may_read(member, r["resourceType"])])
        finished = self.finished(kids)
        return [ref for r in kids if (ref := f"{r['resourceType']}/{r['id']}") not in finished and not self.is_gone(r)
                and (own := self.type_for(self.record_type(r["resourceType"]), r)).counts(own.state_of(r))]

    # ---------------------------------------------------------------- taking it back
    def _sent(self, member: dict, rt, ref: str, rec: dict) -> dict | None:
        """What sent the record where it is, when that was ``member`` and it waits there for somebody: ``{seq, run, wf, from (the state of the
        workflow it was sent from), step (the work that sent it), here (where it is)}``. None for any other record, or any other member."""
        wid = self.record_workflow(rt)
        run = self.db.runs.find_one({"workflow_id": wid, "record": ref, "status": "running"}, sort=RUNS_NEWEST) if wid else None
        wf = self._active_workflow(wid, run["version"]) if run else None
        if wf is None or not (wf.shape or {}).get("states"):
            return None
        here = run.get("at") or rt.state_of(rec)
        waits = [s for s in wf.steps if s.at_state == here and s.kind in ("task", "gate") and (run["steps"].get(s.id) or {}).get("state") == "active"]
        if not waits or rt.is_terminal(here):
            return None
        walked = [run["id"], *([before] if (before := ((run.get("ctx") or {}).get("run") or {}).get("previous")) else [])]
        ev = self.db.events.find_one({"action": {"$in": list(SENT)}, "actor_kind": "person",
                                      "$or": [{"run_id": {"$in": walked}, "action": {"$in": list(SENT[:2])}},
                                              {"subject": {"$in": self.refs_of(ref)}, "action": SENT[2]}]}, sort=[("seq", DESC)])
        if ev is None or ev["actor"] != member["id"]:
            return None
        data, step = ev.get("data") or {}, None
        if ev["action"] == SENT[2]:
            origin = None if data.get("taken_back") or data.get("pulled_back") else data.get("from")
        else:
            step = next((s for s in wf.steps if s.id == data.get("step")), None)
            origin = step.at_state if step else None
        if origin not in {s["id"] for s in wf.shape["states"]} - set(terminal_states(wf.shape)) or rt.is_terminal(origin) \
                or self._status_at(rt, wf, origin) == rt.state_of(rec):   # (between two stops inside one status the record itself did not move)
            return None
        return {"seq": ev["seq"], "run": run, "wf": wf, "from": origin, "step": step, "here": here}

    def take_back_offer(self, member: dict, ref: str, *, prepared: bool = False) -> dict | None:
        """The way back for whoever sent the record ``ref`` on: ``{"from", "to" (where they sent it from), "to_label", "why"}`` (``why``: in words, why it
        can't be taken back now, or None). None when ``member`` did not send it where it is, or nobody waits for it there, and for a record
        whose module was removed: it is only read. ``prepared``: whether their chat may point them to it."""
        from .hub import HubError
        rec = self.records.read(*ref.split("/", 1))
        kind = self.record_type(rec["resourceType"]) if rec else None
        rt = self.type_for(kind, rec) if kind is not None else None
        if rt is None or not rt.lifecycle or self.deleted_mark(rec) or not self._sends(member, prepared=prepared):
            return None
        sent = self._sent(member, rt, ref, rec)
        if sent is None:
            return None
        why = None
        try:
            self._check_taken_back(member, rt, ref, rec, sent, offer=True)
        except HubError as exc:
            why = "; ".join(getattr(exc, "problems", None) or []) or str(exc)
        return {"from": sent["here"], "to": sent["from"], "to_label": self._stop_label(rt, sent["wf"], sent["from"]), "why": why}

    @staticmethod
    def _sends(member: dict, *, prepared: bool = False) -> bool:
        """Whether ``member`` takes back what they sent: a person, themselves. ``prepared``: asked only to point their chat to the button."""
        return member.get("kind") == "person" and member.get("status") == "active" and (prepared or not acting.is_model(member) and not acting.cause())

    @staticmethod
    def _status_at(rt, wf, state: str) -> str | None:
        return status_at(wf.shape, state, rt.states(), rt.lifecycle.get("initial"))

    @staticmethod
    def _stop_label(rt, wf, state: str) -> str:
        return rt.state_label(state) if state in rt.states() else next((s.get("label") for s in wf.shape["states"] if s["id"] == state), None) or state

    def _check_taken_back(self, member: dict, rt, ref: str, rec: dict, sent: dict, *, offer: bool = False) -> dict:
        """The record as it would be, taken back; refused in words once somebody else has acted on it, or where a rule keeps it as it is."""
        from .hub import Denied, Invalid
        self.refuse_deleted(rec)
        acted = self.db.events.find_one({"seq": {"$gt": sent["seq"]}, "action": {"$in": list(ACTED)}, "actor": {"$ne": member["id"]},
                                         "actor_kind": {"$in": ["person", "agent", "service"]},
                                         "$or": [{"run_id": sent["run"]["id"]}, {"subject": {"$in": self.refs_of(ref)}}]}, sort=[("seq", DESC)])
        if acted:
            who = (self.db.members.get(acted["actor"]) or {}).get("name") or "someone else"
            raise Invalid(f"{who} has started on it since you sent it on: ask them to send it back")
        if not self.listed(member, "move", rec):
            raise Denied(self._who_words("move", self.lists_or_none(rt.id, rec), f"moving {schema.with_article(schema.mid_sentence(rt.label))}"))
        if limited := self.change_limit_refusal(member, rec, "take it back"):
            raise Denied(limited)
        after = schema.put(dict(rec), rt.lifecycle["path"], self._status_at(rt, sent["wf"], sent["from"]))
        self._check_package_lock(rt, rec, after, member, None)
        if rt.package and (why := self.package_refusal(member, f"{rt.id}/{rec['id']}", after, schema.first(after, rt.lifecycle["path"]))):
            raise Invalid(why)
        self.require_gates(member, rt, ref, rec, after, offer=offer)   # a way out with these two ends that is not for them is not for them this way either
        self._check_record(rt, after, rec, member)
        return after

    def take_back(self, member: dict, ref: str, comment: str = "", *, expected_version: str | None = None) -> dict:
        """Take back the record ``ref`` that ``member`` sent on: it is where they sent it from, and the work they did there is theirs to do again.
        ``expected_version``: the version they read. On the track it is a move whose data says ``taken_back``. Returns the record as they may read it."""
        from .hub import Conflict, Denied, Invalid, NotFound
        ref = self.resolve_ref(ref) or ref
        rtype, _, rid = ref.partition("/")
        self.read_record(member, ref, raw=True)   # refused as opening it is
        if not self._sends(member):
            raise Denied("only the person who sent it on takes it back")
        for commit in hooks.commits(self.pack):   # what people have typed in an open file is a version first, as before a move
            commit(self, member, ref)
        with self.db:
            rec = self.records.read(rtype, rid)
            if not rec:
                raise NotFound(f"there is no {ref}")
            rt = self.type_for(self._type(rtype), rec)
            sent = self._sent(member, rt, ref, rec) if rt.lifecycle else None
            if sent is None:
                raise Invalid(NOTHING_TO_TAKE_BACK)
            now = str((rec.get("meta") or {}).get("versionId", ""))
            if expected_version is not None and str(expected_version) != now:
                raise Conflict(f"This record was changed since you read it (it is now version {now}). Open it again, then take it back.")
            after = self._check_taken_back(member, rt, ref, rec, sent)
            path, said = rt.lifecycle["path"], " ".join(str(comment or "").split())
            new = self.records.update(rt.id, rid, after)
            self.records.person_acted(ref)
            self._write_version(rt, new, member, None, comment=said or None)
            ev = self.track.append(member, "record.updated", ref, data={"changed": [path.split(".")[0]]})
            ev = self.track.append(member, "record.transitioned", ref, cause=ev, data={
                "from": schema.first(rec, path), "to": schema.first(new, path), "taken_back": True, **({"comment": said} if said else {})})
            self.engine.stop(member, sent["run"]["id"], "taken back by whoever sent it on", ev)
            self._work_again(member, rt, ref, sent, ev)
            self._others_follow_move(rt, ref, member, None, rt.state_of(new), ev)
            self.engine.on_record("transitioned", rt, new, rec, member, ev, event={"taken_back": True})
            self.following.changed(member, ref, new, cause=ev)
        return self.redact(member, new)

    def _work_again(self, member: dict, rt, ref: str, sent: dict, cause: int) -> None:
        """Its workflow goes on where the record was sent from: the work that sent it is its sender's again, and what others had done beside it
        there stays done."""
        run, wf = sent["run"], self._active_workflow(self.record_workflow(rt))
        here = [s for s in wf.steps if s.at_state == sent["from"]]
        if not here:
            return   # the version in force has no work there
        before = next((r for r in self.db.runs.find({"workflow_id": wf.id, "record": ref}, sort=RUNS_NEWEST)
                       if sent["step"] is not None and ((r.get("steps") or {}).get(sent["step"].id) or {}).get("state") == "done"), run)
        carry = {} if sent["step"] is None else {
            s.id: (before["steps"][s.id], (before.get("ctx") or {}).get(s.id)) for s in here
            if s.id != sent["step"].id and s.kind in ("task", "gate") and (before["steps"].get(s.id) or {}).get("state") == "done"}
        picks = {}
        for s in here:
            if s.kind in ("task", "gate") and not s.assign_to and not s.for_each and s.id not in carry:
                # (an agent may do it too, or they may not have it now: ``Engine._route`` asks that)
                mine = sent["step"] is not None and s.id == sent["step"].id
                picks[f"{wf.id}/{s.id}"] = member["id"] if mine else self.engine.last_doer(ref, wf.id, s.id) or member["id"]
        with self.engine.holding(picks):
            self.engine.start(member, wf.id, record=ref, cause=cause, via_automation=True, on_create=True, previous=run["id"],
                              inputs=dict((run.get("ctx") or {}).get("input") or {}), at_state=sent["from"], carry=carry)
