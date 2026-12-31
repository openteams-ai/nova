"""A record's journey: the stages it was in, the work done in each, and the moves between them with what they ran.

``Hub.record_timeline`` (moves.py) tells a record's history as one list; this tells the same history nested, as the
record's page shows it. A **stage** is a stretch the record spent in one state (a value of its state field, or a stop
only its own workflow keeps; another workflow's stop is its run's, and the move there is told in the stage the record
stayed in). The first stage names whoever made the record, and the work it came from only when a run made it. In a
stage are its **lines**: the work done there (a person's task, a decision, a wait, an
automated state's own work), each with who did it and whether that was a person, an agent or the workflow; the
record's edits; and what its work began or ended. Out of a stage lead its **moves**: the one that ended it, and any
that were tried and did not go through. A move made along a workflow's edge carries the edge's **steps** (its
automations, each done, failed, held behind a failed one, in the queue or under way), how many of its automations
were not needed, and the other ways out that were not taken. A move made by hand that the workflow then followed
carries what followed (``then``).

Nothing stores a journey. The record's own writes come from ``MovesMixin._record_changes``; the rest is read here
from the runs about the record, their pinned workflow versions (``shape``, nova/states.py), their step states
and the track. A step belongs to a move by the edge it was written on, never by when it ran: an edge's automations
may run after the move they belong to, and a wait ends after the move that ended it. A run that went back round a
loop of its own to a stop (``Engine._go_round``) is read as each time round it went (``activity.laps_of``), one after
another, each its own run here (an earlier one's id is the run's with ``#<n>``; ``_of`` is the run's own).

A piece of work an agent did carries what its model thought, attempt by attempt (``thoughts``, kept by
``Engine.think`` as the model thinks): shown to whoever may see the step, and never for a run withheld from them.
Thinking still coming makes the journey live, so the page fetches it again while the model is at it.

What the viewer may not see is counted, never told: a hidden piece of work is a fold with its data classes; a move
along an edge whose choice they may not know (``Viewer.edge_visible``) keeps where the record went, which is the
record's own history, without the edge's name or the ways out it was chosen over.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from . import clock, retrievals
from . import schema, visibility
from .activity import _action, _has, laps_of, said_of
from .elsewhere import Elsewhere, why_of
from .states import ARRIVE, FAILED, moved_by
from .store import ASC

_STEP_ACTIONS = ["run.started", "run.completed", "run.cancelled", "run.stopped", "step.activated", "step.done",
                 "step.skipped", "step.waiting", "step.failed", "step.refused", "step.withdrawn", "step.timed_out", "step.retried",
                 "step.queued", "step.started", "step.later", "item.claimed", "item.completed", "item.held", "item.released",
                 "item.escalated", "item.asked_again", "gate.decided", "action.ran", "item.answer_refused",
                 "item.taken_over", "item.passed_on", "item.overdue"]
_OWN_ACTIONS = ["record.created", "record.updated", "record.transitioned", "record.signed", "record.moved", "record.rekeyed",
                "record.placed", "record.deleted", "record.restored", "record.assigned", "record.reported", "record.stayed",
                "record.listed", "record.unlisted", "record.drafts", "limit.set", "limit.changed", "limit.lifted", "limit.opened"]
_GOING = ("queued", "running")
LIVE_FOR = 600  # seconds an agent's open work, or a message waiting to be sent, keeps the page asking for news
THINKING_FOR = 300  # seconds thinking that has not ended may go unwritten (the model is writing its answer) before
                    # it is taken to have stopped with whatever was running it


def _kind(actor_kind) -> str:
    return actor_kind if actor_kind in ("person", "agent", "service") else "automatic"


def _seconds(a, b) -> int | None:
    try:
        x, y = (datetime.fromisoformat(str(t).replace("Z", "+00:00")) for t in (a, b))
    except (TypeError, ValueError):
        return None
    x, y = (t if t.tzinfo else t.replace(tzinfo=timezone.utc) for t in (x, y))
    return max(0, int((y - x).total_seconds()))


class JourneyMixin:
    def record_journey_token(self, viewer: dict, ref: str, *, thinking: bool = True) -> str:
        """What changes whenever the journey could: the last event of the runs about the record (their steps, their
        messages), the last write of the record itself (a view is not one), the same of each package it was below that they
        may open, whose workers run and who is asking. Cheap: nothing is built, so a page that asks again and again is answered
        from a few index reads. ``thinking=False``: for a page that shows no thinking (the list of changes), which a model's
        next words do not change."""
        ids = [r["id"] for r in self.db.runs.find({"record": ref}, fields=["id"])]
        cut = self._told_through(viewer, ref)   # a draft the viewer has no part in changes nothing of what they are told
        upto = {"seq": {"$lt": cut[1]}} if cut and cut[1] is not None else {}
        a = self.db.events.max("seq", {"run_id": {"$in": ids}, **upto}, default=0) if ids else 0
        b = self.db.events.max("seq", {"subject": {"$in": self.refs_of(ref)}, "action": {"$in": _OWN_ACTIONS}, **upto},
                               default=0)
        c = self.db.thoughts.max("tick", {"run_id": {"$in": ids}}, default=0) if ids and not upto and thinking else 0  # a model thinking
        said = f"{viewer.get('id')}|{ref}|{a}|{b}|{c}|{self.workers_now()}"
        # the packages it was below, as the viewer is told of them: one they may not open changes nothing here
        if packages := sorted({s["package"] for s in self.packages_told(viewer, ref)}):
            runs = [r["id"] for r in self.db.runs.find({"record": {"$in": packages}}, fields=["id"])]
            names = [n for p in packages for n in self.refs_of(p)]
            work = self.db.events.max("seq", {"run_id": {"$in": runs}, **upto}, default=0) if runs else 0
            own = self.db.events.max("seq", {"subject": {"$in": names}, "action": {"$in": _OWN_ACTIONS}, **upto}, default=0)
            said += f"|{','.join(packages)}|{work}|{own}"
        return hashlib.sha256(said.encode()).hexdigest()[:24]

    def record_journey(self, viewer: dict, ref: str) -> dict:
        """The record's journey as ``{"stages", "live", "busy", "going", "token"}``, oldest stage first::

            stage = {"key", "kind": "lifecycle" | "stop" | "none", "state", "label", "tone", "at", "until",
                     "seconds", "now", "entered": {"how", "by", "label", "from", "work", "said"} | None, "by", "lines", "moves"}
                     (``work``: the title of another record's work that made it, ``said``: what its step says it did)
            line  = {"kind": "work", "what": "task" | "decision" | "wait" | "automatic", "title", "status", "by",
                     "for", "at", "done_at", "seconds", "since", "chose", "signed", "approved_by", "via_move",
                     "error", "thoughts", "retrievals", "going" (``{"state", "by", "since"}``, or None: below),
                     "frames" (an agent's step done with Frames: "name version" each)}
                  | {"kind": "edit", "at", "by", "changed", "unread", "comment", "placed" (drags in a row: how many), "retrievals"}
                  | {"kind": "relocated", "at", "by", "from", "to"} (moved to another place: no version)
                  | {"kind": "rekeyed", "at", "by", "from", "to"} (it got another key, in another space: no version)
                  | {"kind": "assigned", "at", "by", "from", "to"} (someone gave it to another person, by name: no version)
                  | {"kind": "reported", "at", "by", "from", "to"} (who asked for it was corrected: no version)
                  | {"kind": "stayed", "at", "by", "text", "why"} (a workflow meant to give it to someone who can't have it)
                  | {"kind": "listed", "at", "by", "text"} (another space lists it, or no longer does: no version)
                  | {"kind": "drafts", "at", "by", "text"} (an agent was asked to write a draft beside whoever has it: no version)
                  | {"kind": "deleted" or "restored", "at", "by", "why"} (put aside, or back: no version)
                  | {"kind": "signature", "at", "by", "meaning"}
                  | {"kind": "package", "at", "by", "package": {"ref", "name", "label"}, "move": {"label", "to", "to_label",
                     "note": {"by", "text"}, "signed": {"meaning", "by"}}, "covers", "retrievals"} (a move of the package the record was in, or
                    a signature over it: ``Hub.package_moves``. ``covers``: the signature names the record. ``retrievals``, here and on an edit:
                    what the agent looked up whose answer to the package's work wrote this record, and no other the package holds)
                  | {"kind": "handover", "what": "passed" | "asked-again" | "claimed" | "released" | "switched-off" |
                     "reassigned" | "passed-on" | "late", "title", "at", "by", "note", "from", "to", "level"}
                    (who has the work: an agent passed it up to people, a person sent it back to the agent, took it, gave
                    it back, gave it to someone, or its holder was switched off, or it ran late: in their place in time)
                  | {"kind": "note", "what": "began" | "finished" | "cancelled" | "stopped", "title", "by", "why",
                     "at", "again"}
                  | {"kind": "fold", "what": "step" | "change" | "not-needed", "count", "classes", "titles"}
            move  = {"how": "edge" | "hand" | "auto", "label", "edge", "to", "to_label", "status": "done" | "going" |
                     "failed" | "fell-back", "at", "by", "note" ({"by", "text", "at"}: the Note given with the answer that took it), "values", "unread",
                     "signed", "comment", "steps",
                     "not_needed", "hidden", "not_taken", "then", "place"}
                     (``place``: for a move that did not end its stage, how many of the stage's lines happened before it)
            step  = {"title", "status": "queued" | "running" | "done" | "failed" | "held", "lands", "at", "ms",
                     "error", "said", "retried", "message", "message_id", "message_why", "started"}

        ``by`` is ``{"id", "name", "kind"}`` (a member; ``kind``: person, agent, service or automatic). ``status`` of a piece of
        work: open (no one has it), taken (someone does: an agent's is being worked on now), held (waiting for a
        sponsor), waiting, queued, running, done, timed-out, failed, withdrawn or cancelled. Open work says where it
        is now, which is the item's to say and not the step's: ``for`` (the role it waits on), ``assigned`` (the one
        person, when it has one), ``people_only``, and ``passed`` (``{"by", "at", "up", "note"}``) when whoever last
        had it gave it back or, an agent that could not do it, passed it up to a person. ``live``: something is
        going on that will change this without anyone here doing anything (a job in the queue or under way, an agent
        with open work or thinking now, a message on its way); ``busy``: a job is in the queue or under way, or a
        model is thinking.

        ``going``: each piece of work an agent or an automation has now, among the lines and steps told here, the one that has
        gone on longest first: ``{"title", "state": "queued" (it is in an agent's queue, ``Engine.agents_due``, or a job in the
        queue) | "running", "by" (the agents who have it, or who may take it; none for an automation), "since"}``. Work that
        waits for a person is not one, nor is work the viewer may not see: nothing here tells of it.

        ``thoughts`` (an agent's work): what its model thought, one per attempt, oldest first: ``{"key", "attempt",
        "model", "text", "cut", "end", "going", "refused", "at", "seconds", "words"}``. ``end``: answered,
        escalated, failed, looped (stopped going round in a loop), stopped (whatever ran it stopped) or None while it
        is still coming (``going``); ``refused``: its answer was not taken, and another attempt followed; ``cut``:
        characters left out of the middle of very long thinking.

        ``retrievals`` (an agent's work, never for a run withheld from the viewer): what it looked up, call by call, oldest
        first (``nova/retrievals.py``): ``{"at", "by", "for", "tool" (sources_search, sources_read, web_search, web_fetch,
        outside_tool),
        "status", "found", "query" (None when the viewer may not read every document that came back: ``query_hidden``),
        "documents": [{"doc", "ref", "key", "title", "file", "version", "where", "cited" (the step's answer cites it, ``[[KEY]]``), "passages": [{"n", "where"}], "placed"
        (false: a call written before places were kept), "href"}], "unseen" (whether there are documents they may not read: neither
        named nor counted), "span": [first, last] (of a read of several passages in one call), "outside": {"kind" (search, fetch, mcp),
        "query", "url", "href", "read" (whether it brought anything back to read), "start" (the character a page was read from),
        "server", "tool", "at", "version": None} | None}``; each document as it was in the version read."""
        rtype, _, rid = ref.partition("/")
        rt = self._type(rtype)
        self.require_listed(viewer, "view", ref, f"read {self.records_words(rtype)}")
        self.require_reach(viewer, ref)
        return _Journey(self, viewer, self.type_at(rt, ref), ref).build()


class _Journey:
    def __init__(self, hub, viewer, rt, ref):
        self.hub, self.viewer, self.rt, self.ref = hub, viewer, rt, ref
        self.view = visibility.Viewer(hub, viewer)
        self.others = Elsewhere(hub, viewer, ref)
        self.names: dict = {}
        self.lc = rt.lifecycle or None
        self.states = set(rt.states()) if self.lc else set()
        self.live = self.busy = False
        self.going: list[dict] = []
        self.now = clock.real().isoformat()

    # ------------------------------------------------------------------ small things
    def who(self, mid, kind=None) -> dict | None:
        if not mid:
            return None
        if kind is None:
            row = self.hub.db.members.get(mid)
            kind = (row or {}).get("kind") if row else "automation"
        return {"id": mid, "name": self.hub._who(self.names, mid), "kind": _kind(kind)}

    def label(self, state, wf=None) -> str:
        if state in self.states or wf is None:
            return self.rt.state_label(state)
        st = next((s for s in (wf.shape or {}).get("states") or [] if s["id"] == state), None)
        return (st or {}).get("label") or schema.state_words(state)

    def tone(self, state, wf=None) -> str | None:
        declared = ((self.lc or {}).get("tones") or {}).get(str(state))
        if declared or wf is None:
            return declared
        st = next((s for s in (getattr(wf, "shape", None) or {}).get("states") or [] if s["id"] == state), None)
        return (st or {}).get("tone")

    @staticmethod
    def step(wf, sid):
        try:
            return wf.step(sid)
        except KeyError:
            return None

    # ------------------------------------------------------------------ reading
    def read(self, work: bool = True) -> None:
        """Read the record's changes and the runs about it. ``work``: with what the lines of its work say too (what agents
        looked up and thought, the items open now), which its moves alone do not need."""
        hub, ref = self.hub, self.ref
        self.changes = hub._record_changes(self.viewer, self.rt, ref)
        cut = hub._told_through(self.viewer, ref)
        before = cut[1] if cut else None  # the first event of a draft the viewer has no part in
        found = hub.db.runs.find({"record": ref})
        found = hub._runs_told(found, before)
        self.runs, self.laps = [], {}  # each time round a run went, its own run here (``laps_of``)
        for r in sorted(found, key=lambda r: (str(r.get("created_at") or ""), r.get("n") or 0, r["id"])):
            laps, kept = laps_of(r), r.get("laps") or []
            for lap in laps:
                last = lap is laps[-1]
                lid = r["id"] if last else f"{r['id']}#{lap['lap']}"
                self.runs.append({**lap, "id": lid, "_of": r["id"]})
                if kept:  # where each time round ends: the track's seq, and the time
                    self.laps.setdefault(r["id"], []).append(
                        (lap["lap_seq"][1], None if last else kept[lap["lap"]].get("at"), lid))
        ids = list(dict.fromkeys(r["_of"] for r in self.runs))
        self.wfs = {r["id"]: self.view.workflow_of_run(r["_of"]) for r in self.runs}
        for c in self.changes:
            if c.get("run"):
                c["run"] = self.lap_of(c["run"], seq=c.get("moved") or c["seq"])
        self.events: list[dict] = []
        if self.runs:
            self.events = hub.db.events.find(
                {"run_id": {"$in": ids}, "action": {"$in": _STEP_ACTIONS}},
                sort=[("seq", ASC)],
                fields=["seq", "at", "actor", "actor_kind", "action", "cause", "run_id", "signature", "data.step",
                        "data.output.outcome", "data.output.comment", "data.output.outside", "data.error", "data.state", "data.reason", "data.why",
                        "data.approved_by", "data.attested", "data.failed", "data.ms", "data.how", "data.note",
                        "data.attempt", "data.problems", "data.from", "data.to", "data.claimed", "data.frames", "data.switched_off",
                        "data.level", "data.left"])
        if before is not None:
            self.events = [e for e in self.events if e["seq"] < before]
        for e in self.events:
            e["run_id"] = self.lap_of(e["run_id"], seq=e["seq"])
        self.by_seq = {e["seq"]: e for e in self.events}
        self.by_step: dict = {}
        for e in self.events:
            sid = (e.get("data") or {}).get("step")
            if isinstance(sid, str):
                self.by_step.setdefault((e["run_id"], sid), []).append(e)
        self.looked, self.cites, self.thoughts, self.items = {}, {}, {}, {}
        if not work:
            return
        self.looked = retrievals.read(hub, ids, before, self.lap_of)   # what agents looked up, by (run, step)
        self.lookups = retrievals.Lines(hub, self.viewer, self.who)
        self.cites = retrievals.cited(hub, self.looked, before, self.lap_of)   # what each step's answer cites, by (run, step)
        # thinking and open items are the run's as it is now, so a reader cut at a draft (``before``) is told neither (a
        # thought or an item kept on a step they are told of may be the draft's; the events above are what is theirs)
        if self.runs and before is None:
            for t in hub.db.thoughts.find({"run_id": {"$in": ids}},
                                          sort=[("started_at", ASC), ("attempt", ASC)]):
                self.thoughts.setdefault((self.lap_of(t["run_id"], at=t.get("started_at")), t["step_id"]), []).append(t)
        self.items = {i["id"]: i for i in hub.db.items.find(
            {"run_id": {"$in": [r["_of"] for r in self.runs if r.get("status") == "running"]},
             "kind": {"$ne": "notice"}}, fields=["id", "run_id", "step_id", "kind", "status", "claimed_by", "updated_at", "role", "assignee",
                                              "persons_only"])} \
            if self.runs and before is None else {}

    def staged(self) -> tuple[list[dict], list[dict]]:
        """The stages the record was in, each with the moves made in it, and the changes of where it is."""
        insts = [i for run in self.runs for i in self.edges_taken(run)]
        bounds = self.boundaries(insts)
        stages = self.stages(bounds)
        self.place_moves(stages, bounds, insts)
        return stages, bounds

    def moves_made(self) -> list[tuple[dict, str]]:
        """The moves that took the record from one stage to the next, oldest first, each with the label of the stage it left:
        what the history of a record in this one tells of it (``Hub.package_moves``). A move still has its private keys:
        ``_seq`` (the event that set it going), ``_landed`` (the one that made it), ``_signed`` (the signature by hand that
        made it) and ``_of`` (its run)."""
        self.read(work=False)
        return [(m, st["label"]) for st in self.staged()[0] for m in st["moves"] if m.get("_exit")]

    def build(self) -> dict:
        hub, ref = self.hub, self.ref
        self.read()
        stages, bounds = self.staged()
        self.place_lines(stages, bounds)
        self.package_lines(stages)
        prev = None
        for n, st in enumerate(stages):
            st["key"] = f"s{n}"
            st["lines"] = self.fold([{**line, "_seq": seq} for seq, line in sorted(st.pop("_lines"), key=lambda x: x[0])])
            st.pop("_from", None)
            self.order_moves(st)
            for m in st["moves"]:
                self.finish(m)
            st["by"] = self.brought(prev, st)
            prev = st
        return {"stages": stages, "live": self.live or self.busy, "busy": self.busy,
                "going": sorted(self.going, key=lambda g: str(g["since"] or "")),
                "token": hub.record_journey_token(self.viewer, ref)}

    def lap_of(self, run_id: str, *, seq=None, at=None) -> str:
        """The id here of the time round of run ``run_id`` that the event at ``seq`` (or the thinking begun ``at``)
        happened in: the first that ended after it, else the one it is in now."""
        for end, ended_at, lid in self.laps.get(run_id) or []:
            if end is None or (seq is not None and seq <= end) or (seq is None and at is not None and ended_at
                                                                    and str(at) <= str(ended_at)):
                return lid
        return run_id

    @staticmethod
    def brought(prev: dict | None, st: dict) -> dict | None:
        """Who or what put the record in this stage: whoever made it, for its first; else whoever made the move
        that took it there (``kind`` automatic when no one did: the workflow moved it). None when no move the
        viewer is told of led there."""
        if prev is None:
            return (st.get("entered") or {}).get("by")

        def flat(moves):
            for m in moves:
                yield m
                yield from flat(m.get("then") or [])
        went = [m for m in flat(prev["moves"]) if m["status"] != "failed"]
        took = [m for m in went if m.get("to") == st["state"]] or went
        if not took:
            return None
        return took[-1].get("by") or {"id": None, "name": "", "kind": "automatic"}

    def finish(self, m: dict) -> None:
        for k in [k for k in m if k.startswith("_")]:
            m.pop(k)
        for t in m.get("then") or []:
            self.finish(t)

    # ------------------------------------------------------------------ the edges a run took
    def edge_words(self, wf, edge: dict, landed: tuple | None) -> str | None:
        """What a move is called: its edge's label, but the title of the diversion that landed it when the entry's own
        move did not (``states.moved_by``: a next pass entered by the diversion that restarts it), if it may be seen."""
        by = moved_by(wf, edge, landed[2] if landed else None)
        return by if by and self.view.step_visible(wf, landed[2])[0] else edge.get("label")

    def edges_taken(self, run: dict) -> list[dict]:
        """Each edge the run took (or is taking), with its steps as they are: a move in the making."""
        wf = self.wfs.get(run["id"])
        shape = getattr(wf, "shape", None) or {}
        if not shape:
            return []
        hub, view = self.hub, self.view
        steps = run.get("steps") or {}
        running = run.get("status") == "running"
        withheld = bool(view.run_withheld(run))
        named = view.run_names_kept(run)  # its words name a record out of the viewer's reach: none of them is theirs
        full = view.full(wf)
        out_of = {s["id"]: s.get("out") or [] for s in shape.get("states") or []}
        labels = {x["id"]: x.get("label") or x["id"] for x in shape.get("edges") or []}
        out = []
        for edge in [shape.get("start"), *(shape.get("edges") or [])]:
            if not edge:
                continue
            own = [s for s in edge.get("steps") or [] if _has(wf, s)]
            fails = [FAILED.format(step=s) for s in own if _has(wf, FAILED.format(step=s))]
            arrive = ARRIVE.format(edge=edge["id"])
            every = own + fails + ([arrive] if _has(wf, arrive) else [])
            state_of = lambda s: (steps.get(s) or {}).get("state")
            if not any(state_of(s) in ("done", "failed", "waiting", *_GOING) for s in every):
                continue
            evs = sorted((e for s in every for e in self.by_step.get((run["id"], s)) or []), key=lambda e: e["seq"])
            if not evs and not edge.get("from") and all(state_of(s) not in ("failed", *_GOING) for s in every):
                continue  # the run was taken up in a state the record was in already: its start is marked done, and none of it was
            first = evs[0] if evs else None
            going = first
            if first is not None and first.get("cause") in self.by_seq:
                going = self.by_seq[first["cause"]]  # the decision or completion that chose the edge
            seen = view.edge_visible(wf, edge["id"])
            psteps, hidden, not_needed, landed = [], 0, [], None
            failed = held = busy = fell = False
            for sid in every:
                st = state_of(sid)
                mine = self.by_step.get((run["id"], sid)) or []
                step = self.step(wf, sid)
                mover = sid not in own
                if st == "skipped":
                    if not mover:
                        not_needed.append(step.title or sid)
                    continue
                if st == "done":
                    status = "done"
                elif st == "failed":
                    status = "failed"
                elif st == "waiting" and running and (steps.get(sid) or {}).get("later"):
                    status = "running"  # it goes on later
                elif st in _GOING:
                    status = st
                elif st == "pending" and running and not mover:
                    status = "held"
                elif st == "pending" and running and sid == arrive and any(state_of(s) == "failed" for s in own):
                    continue  # the move itself waits on what failed: the failed step says so
                else:
                    continue
                failed = failed or status == "failed"
                held = held or status == "held"
                busy = busy or status in _GOING
                fell = fell or (status == "done" and sid in fails)
                if step.state and status == "done":
                    seq = max((e["seq"] for e in mine), default=0)
                    if landed is None or seq >= landed[1]:
                        landed = (step.state, seq, sid)
                if not view.step_visible(wf, sid)[0]:
                    hidden += 1
                    continue
                output = (run.get("ctx") or {}).get(sid)
                if status == "done" and isinstance(output, dict) and output.get("unchanged"):
                    continue  # it changed nothing (``act_record_update``): nothing to tell, as on the record's page
                started = hub._started_by_step(self.viewer, run, output, _action(wf, sid), mine)
                msg = hub._message_of(self.viewer, output) or {}
                message = msg.get("status")
                last = mine[-1] if mine else None
                if message in ("queued", "sending") and last and (_seconds(last["at"], self.now) or 0) < LIVE_FOR:
                    self.live = True
                psteps.append({
                    "title": step.title or sid, "status": status, "lands": bool(step.state),
                    "at": last["at"] if last else None,
                    "ms": (steps.get(sid) or {}).get("ms"),
                    "since": (steps.get(sid) or {}).get("started_at") or (steps.get(sid) or {}).get("queued_at"),
                    "error": self.view.step_error(wf, run, sid) if status == "failed" and not withheld and not named else None,
                    "said": (hub.engine.goes_on_words(steps[sid]) if (steps.get(sid) or {}).get("state") == "waiting" and "later" in steps[sid]   # it goes on later
                             else said_of(self.view.step_output(wf, run, sid)) if status == "done" else None)
                    if not withheld and not named else None,
                    "retried": [{"at": e["at"], "by": self.who(e["actor"], e.get("actor_kind")),
                                 "reason": (e.get("data") or {}).get("reason") or None}
                                for e in mine if e["action"] == "step.retried"],
                    "message": None if withheld else message,
                    "message_id": None if withheld else msg.get("id"),
                    "message_why": None if withheld or named else msg.get("why"),
                    "started": [] if withheld else [{k: s[k] for k in ("ref", "run", "readable")} for s in started]})
                if running and status in _GOING:
                    self.going.append({"title": step.title or sid, "state": status, "by": [], "since": psteps[-1]["since"]})
            if busy and running:
                self.busy = True
            # behind a failure nothing more will happen by itself; behind a job it will
            status = "failed" if failed else "going" if busy or held else "fell-back" if fell else "done"
            frm = edge.get("from")
            others = [labels[x] for x in out_of.get(frm, []) if x != edge["id"]] if frm else []
            out.append({
                "how": "edge", "label": self.edge_words(wf, edge, landed) if seen else None,
                "note": self.note_of(wf, going) if seen and not withheld and not named else None,
                "edge": edge["id"] if seen else None,
                "to": (landed[0] if landed else None) or edge.get("to"), "status": status,
                "at": going["at"] if going else None,
                "by": self.who(going["actor"], going.get("actor_kind")) if going and seen
                and going.get("actor_kind") in ("person", "agent", "service") else None,
                "values": [], "unread": False, "signed": None, "comment": None,
                "steps": psteps,
                "not_needed": {"count": len(not_needed), "titles": not_needed} if not_needed and full and seen
                else None,
                "hidden": {"count": hidden} if hidden else None,
                "not_taken": others if seen else [], "then": [],
                "_run": run["id"], "_edge": edge["id"], "_wf": wf, "_steps": set(every),
                "_seq": going["seq"] if going else 0, "_first": first, "_moved": False,
                # nothing of its own ran: only the step that moves the record along it
                "_plain": not any(state_of(s) in ("done", "failed", "pending", *_GOING) for s in own + fails)})
        return out

    def note_of(self, wf, going: dict | None) -> dict | None:
        """The Note on the answer that chose an edge (the optional Note of a dialog, the answer's ``comment``): who
        wrote it and what it says, told under the move. Not a comment on the record, and not the same as the one a
        move by hand carries (``comment``)."""
        if not going or going["action"] not in ("item.completed", "gate.decided"):
            return None
        text = (((going.get("data") or {}).get("output") or {}).get("comment"))
        sid = (going.get("data") or {}).get("step")
        if not isinstance(text, str) or not text.strip() or not self.view.step_visible(wf, sid)[0]:
            return None
        return {"by": self.who(going["actor"], going.get("actor_kind")), "text": text.strip(), "at": going["at"]}

    # ------------------------------------------------------------------ where the record went, in order
    def boundaries(self, insts: list[dict]) -> list[dict]:
        """Each change of where the record is, oldest first: a move of its state field (by hand, by an edge of a run
        about it, or by the hub), and a stop only its own workflow keeps (the one its type names; for a type with no
        states, any workflow that walks it). All the changes one edge made are one. Another workflow's stop is where
        its run is, not the record, which stays in the state it was in: its edge is marked ``_kept``, to be told in
        that stage."""
        own = self.hub.own_workflows(self.rt)  # a record's history may span several of them
        by_edge = {(i["_run"], i["_edge"]): i for i in insts}
        bounds: list[dict] = []
        for c in self.changes:
            if c["kind"] != "move":
                continue
            inst = self.made_by(c, by_edge)
            b = {"seq": c["moved"], "at": c["at"], "from": c["from"], "to": c["to"], "change": c, "inst": inst,
                 "how": "edge" if inst else "hand" if c.get("by_kind") in ("person", "agent", "service")
                 and not c.get("run") else "auto"}
            if inst and inst.get("to") and inst["to"] != c["to"] and inst["to"] not in self.states \
                    and inst["_wf"] is not None and inst["_wf"].id in own:
                # back round a loop of its own workflow to a stop inside the status it moved to (a send-back): the record
                # is at the stop, which is where the move took it
                b.update(to=inst["to"], stop=True)
            if inst and inst["_moved"]:
                prior = next(x for x in bounds if x["inst"] is inst)
                prior["to"] = c["to"]  # one edge, one move: it took the record where its last landing says
                prior["change"] = {**prior["change"], "said": prior["change"]["said"] + c["said"]}
                continue
            if inst:
                inst["_moved"] = True
            bounds.append(b)
        for inst in insts:  # a stop the record's state field has no value for: the run keeps it, no event says it
            if inst["_moved"] or inst["status"] not in ("done", "fell-back"):
                continue
            wf, run_id = inst["_wf"], inst["_run"]
            landed = [(e["seq"], e, self.step(wf, sid)) for sid in inst["_steps"]
                      for e in self.by_step.get((run_id, sid)) or [] if e["action"] == "action.ran"]
            landed = [(seq, e, s) for seq, e, s in landed if s is not None and s.state and s.state not in self.states]
            if landed and self.lc and wf.id not in own:
                inst["_kept"] = True  # another workflow's stop: its run is there, the record stayed where it was
                continue
            landed = [x for x in landed if self.view.step_visible(wf, x[2].id)[0]]  # the workflow's to tell
            if landed:
                seq, e, s = max(landed, key=lambda x: x[0])
                inst["_moved"] = True
                bounds.append({"seq": seq, "at": e["at"], "from": None, "to": s.state, "change": None, "inst": inst,
                               "how": "edge", "stop": True})
        bounds.sort(key=lambda b: b["seq"])
        return bounds

    def made_by(self, c: dict, by_edge: dict) -> dict | None:
        """The edge of a run that made this move of the record: the step whose completion caused the write (a
        person's task that is the move), else the run's next automation after it (the edge's arrive step, or the
        automation whose action moved the record)."""
        run_id = c.get("run")
        if not run_id or run_id not in self.wfs or self.wfs[run_id] is None:
            return None
        wf = self.wfs[run_id]
        cause = self.by_seq.get(c.get("cause"))
        if cause and cause["run_id"] == run_id and cause["action"] in ("item.completed", "gate.decided", "step.done"):
            step = self.step(wf, (cause.get("data") or {}).get("step"))
            if step is not None and step.on_edge and (step.state == c["to"] or step.state not in self.states):
                return by_edge.get((run_id, step.on_edge))  # (the move to a stop inside the status it moved to)
        for e in self.events:
            if e["seq"] > c["moved"] and e["run_id"] == run_id and e["action"] in ("action.ran", "step.failed"):
                step = self.step(wf, (e.get("data") or {}).get("step"))
                if step is not None and step.on_edge:
                    return by_edge.get((run_id, step.on_edge))
                return None
        return None

    def stages(self, bounds: list[dict]) -> list[dict]:
        first = next((c for c in self.changes if c["kind"] in ("created", "filed")), None)
        run0 = self.runs[0] if self.runs else None
        wf0 = self.wfs.get(run0["id"]) if run0 else None
        entered = None
        if first is not None:
            by = self.who(first["actor"])
            # the first run tells how the record came only when it came with it: the run made it, or the run that
            # made it started this one; work begun on it later (a week on, say) is a move, not its making
            made = first.get("run")
            came = run0 is not None and made is not None and made in (
                run0["id"], ((run0.get("ctx") or {}).get("run") or {}).get("parent"))
            # the work of another record made it (a template's made its package and all in it): which work, and what it says it did
            work = self.others.making(made, first["seq"]) or {}
            origin = self.hub.engine.started_by(run0) if came else None
            apart = origin and not (self.others.known(origin["ref"]) and (origin["label"] or work))
            if apart:
                origin = None  # work on a record the viewer may not open started it, or work that names one: they are told nothing of it
            if by and by["kind"] == "automatic" and came and not apart and run0.get("started_by"):
                by = self.who(run0["started_by"]) or by  # a workflow made it: who asked for the work says more
            if by and by["kind"] == "automatic" and work.get("by"):
                by = self.who(work["by"]) or by
            # made by that work itself, as a template's makes a document: that is how it came, whether or not work of its own began with it
            # (a package may leave what it holds to its own workflows). ``started``: a way out of the other's work, which has a name
            how = "started" if origin and origin["label"] else first["kind"]
            entered = {"how": how, "by": by, "label": (origin or {}).get("label"),
                       "from": (origin or {}).get("ref"), "work": work.get("work"), "said": work.get("said")}
        state0 = first["state"] if first is not None and self.lc else None
        at0 = first["at"] if first is not None else (run0 or {}).get("created_at")
        stages = [self.stage("lifecycle" if state0 is not None else "none", state0, at0, None, entered, -2)]
        for b in bounds:
            wf = b["inst"]["_wf"] if b["inst"] else wf0
            stages[-1]["until"] = b["at"]
            stages[-1]["seconds"] = _seconds(stages[-1]["at"], b["at"])
            stages.append(self.stage("stop" if b.get("stop") else "lifecycle", b["to"], b["at"], wf, None, b["seq"]))
        stages[-1]["now"] = True
        return stages

    def stage(self, kind, state, at, wf, entered, seq) -> dict:
        return {"kind": kind, "state": state, "label": self.label(state, wf) if state is not None else "",
                "tone": self.tone(state, wf) if state is not None else None, "at": at, "until": None,
                "seconds": None, "now": False, "entered": entered, "moves": [], "_lines": [], "_from": seq}

    def stage_at(self, stages: list[dict], seq: int) -> dict:
        """The stage the record was in at ``seq``."""
        found = stages[0]
        for st in stages:
            if st["_from"] <= seq:
                found = st
        return found

    # ------------------------------------------------------------------ moves
    def place_moves(self, stages: list[dict], bounds: list[dict], insts: list[dict]) -> None:
        made: dict = {}
        for n, b in enumerate(bounds):
            c, inst = b["change"], b["inst"]
            wf = inst["_wf"] if inst else None
            if inst:
                m = inst
            else:
                t = self.lc["drop_revision"] if (c or {}).get("dropped") and self.lc.get("drop_revision") else \
                    self.rt.transition(b["from"], b["to"]) or {}
                m = {"how": b["how"], "label": t.get("label") if b["how"] == "hand" else None, "edge": None,
                     "status": "done",
                     "by": self.who(c["actor"], c.get("by_kind")) if b["how"] == "hand" else None,
                     "steps": [], "not_needed": None, "hidden": None, "not_taken": [], "then": [],
                     "_seq": b["seq"]}
            m.update(to=b["to"], to_label=self.label(b["to"], wf), at=b["at"])
            if c is not None:
                kept = inst is not None and bool(self.view.run_withheld(self.run(inst["_run"])))
                m.update(values=[] if kept else c["said"], unread=c["unread"], comment=c.get("comment"),
                         signed={"meaning": c["signed"]["meaning"], "by": self.who(c["signed"]["actor"])}
                         if c.get("signed") else None)
            m.setdefault("values", [])
            m.setdefault("unread", False)
            m.setdefault("signed", None)
            m.setdefault("comment", None)
            m.setdefault("note", None)
            m.update(_exit=True, _landed=b["seq"], _signed=((c or {}).get("signed") or {}).get("seq"),
                     _of=self.run(inst["_run"])["_of"] if inst else (c or {}).get("run"))
            stages[n]["moves"].append(m)
            made[b["seq"]] = m
        for inst in sorted(insts, key=lambda i: i["_seq"]):
            if inst["_moved"]:
                continue
            if inst["status"] == "done" and inst["_plain"] and not inst.get("_kept"):
                continue  # the workflow followed a move already made, and ran nothing: the move itself tells it
            if inst.get("_kept"):  # it took the record nowhere: where its run went, and the step there, are the run's
                inst["to"] = None
                inst["steps"] = [s for s in inst["steps"] if not s["lands"]]
            inst["to_label"] = self.label(inst["to"], inst["_wf"]) if inst.get("to") else ""
            after = self.follows(inst, made, bounds)
            if after is not None and after is not inst:
                after["then"].append(inst)
            else:  # tried from where the record was (it did not go through), or it moved nothing
                self.stage_at(stages, inst["_seq"])["moves"].append(inst)
        for st in stages:
            st["moves"].sort(key=lambda m: m["_seq"])

    def follows(self, inst: dict, made: dict, bounds: list[dict]) -> dict | None:
        """The move this edge followed on from by itself: climb what caused it through the run's own automations and
        waits to a move of the record made by hand (one the workflow then followed), or to a task that such a move
        did (moving the record by hand along its one way on does the task that asked for it)."""
        e, hops = inst["_first"], 0
        steps = self.run(inst["_run"]).get("steps") or {}
        while e is not None and hops < 50:
            hops += 1
            cause = e.get("cause")
            if cause in made:
                return made[cause]
            nxt = self.by_seq.get(cause)
            if nxt is None:
                return None
            if nxt["action"] in ("item.completed", "gate.decided"):
                step = self.step(inst["_wf"], (nxt.get("data") or {}).get("step"))
                b = next((b for b in reversed(bounds) if b["seq"] < nxt["seq"]), None)
                if step is not None and step.state and (steps.get(step.id) or {}).get("moved") is True \
                        and b is not None and b["how"] == "hand" and b["to"] == step.state:
                    return made.get(b["seq"])
                return None
            if nxt["action"] not in ("action.ran", "step.done", "step.skipped", "step.waiting"):
                return None
            e = nxt
        return None

    def run(self, run_id: str) -> dict:
        return next(r for r in self.runs if r["id"] == run_id)

    @staticmethod
    def order_moves(st: dict) -> None:
        """Say where in the stage's lines each move that did not end the stage happened (``place``: how many of the
        lines came before it; None for the move that ended it, which is the stage's last word): the move that started
        the stage's next pass (a send-back's) happened before the work done in it, whatever order the lists are kept in.
        A line is placed by the event it began with."""
        lines = st["lines"]
        for m in st["moves"]:
            m["place"] = None
            if m.pop("_exit", False) or not m.get("_seq"):
                continue
            m["place"] = next((i for i, ln in enumerate(lines) if ln.get("_seq", 0) > m["_seq"]), None)
        for ln in lines:
            ln.pop("_seq", None)

    # ------------------------------------------------------------------ lines
    def place_lines(self, stages: list[dict], bounds: list[dict]) -> None:
        last = stages[-1]
        self.wrote = self.others.writers(self.changes)
        for c in self.changes:
            if c["kind"] in ("created", "filed", "move"):
                continue
            st = self.stage_at(stages, c["seq"])
            if c.get("hide"):
                st["_lines"].append((c["seq"], {"kind": "fold", "what": "change", "count": 1, "classes": c["hide"],
                                                "titles": []}))
            elif c["kind"] in ("relocated", "rekeyed", "assigned", "reported"):
                if c.get("run"):   # a step gave it to them: the step's own line says so
                    continue
                st["_lines"].append((c["seq"], {"kind": c["kind"], "at": c["at"], "by": self.who(c["actor"]),
                                                "from": c["from_label"], "to": c["to_label"]}))
            elif c["kind"] == "stayed":
                st["_lines"].append((c["seq"], {"kind": "stayed", "at": c["at"], "by": self.who(c["actor"]), "text": c["text"], "why": c["why"]}))
            elif c["kind"] in ("deleted", "restored"):
                st["_lines"].append((c["seq"], {"kind": c["kind"], "at": c["at"], "by": self.who(c["actor"]), "why": c.get("comment")}))
            elif c["kind"] == "drafts":
                st["_lines"].append((c["seq"], {"kind": "drafts", "at": c["at"], "by": self.who(c["actor"]), "text": c["text"]}))
            elif c["kind"] == "listed":
                st["_lines"].append((c["seq"], {"kind": "listed", "at": c["at"], "by": self.who(c["actor"]), "text": self.hub.listing_words(c)}))
            elif c["kind"] == "signature":
                st["_lines"].append((c["seq"], {"kind": "signature", "at": c["at"], "by": self.who(c["actor"]),
                                                "meaning": c["meaning"]}))
            else:
                st["_lines"].append((c["seq"], {"kind": "edit", "at": c["at"], "by": self.who(self.wrote.get(c["seq"], (None,))[0] or c["actor"]),
                                                "changed": c.get("changed") or [], "unread": c["unread"],
                                                "comment": c.get("comment"),
                                                **({"placed": 1} if c.get("placed") else {})}))
        seen_wf: dict = {}
        apart = self.others.set_apart([e for e in self.events if e["action"].startswith("run.")])   # nobody is named there, nor why
        for run in self.runs:
            wf = self.wfs.get(run["id"])
            title = str(run.get("title") or "").split(": ", 1)[0] or "the work"
            if not run.get("lap"):  # a run's first time round: a time round after it is the same run, not again
                again = seen_wf.get(run["workflow_id"], 0)
                seen_wf[run["workflow_id"]] = again + 1
            for e in self.events:
                if e["run_id"] != run["id"] or not e["action"].startswith("run."):
                    continue
                what = {"run.started": "began", "run.completed": "finished", "run.cancelled": "cancelled",
                        "run.stopped": "stopped"}[e["action"]]
                by = self.who(e["actor"], e.get("actor_kind")) if what != "finished" and e["seq"] not in apart else None
                self.stage_at(stages, e["seq"])["_lines"].append((e["seq"], {
                    "kind": "note", "what": what, "title": title, "at": e["at"],
                    "by": by if by and by["kind"] != "automatic" else None,
                    "why": None if e["seq"] in apart else why_of(e), "again": again + 1 if again else None}))
            if wf is None:
                continue
            for step in wf.steps:
                if not getattr(step, "at_state", None):
                    continue  # an edge's automation (its move tells it), or the choice of a way out
                self.work_line(stages, bounds, last, run, wf, step)

    def package_lines(self, stages: list[dict]) -> None:
        """What the packages the record was below did meanwhile, in the stage the record was in then: a package's moves take
        what it holds with them, so they are part of its history (``Hub.package_moves``, nothing of a package the viewer may
        not open)."""
        # what an agent looked up is told where what it wrote here is: on the package's move its answer made, else on the first change
        looked = self.others.looked_up([act for _, act in self.wrote.values() if act], self.who)
        for m in self.hub.package_moves(self.viewer, self.ref):
            self.stage_at(stages, m["seq"])["_lines"].append((m["seq"], {
                "kind": "package", "at": m["at"], "by": m["by"], "package": m["package"],
                "move": {"label": m["label"], "to": m["to"], "to_label": m["to_label"], "note": m["note"], "signed": m["signed"]},
                "covers": m["covers"], "retrievals": looked.pop(m["seq"], [])}))
        for seq, line in (x for st in stages for x in st["_lines"] if x[1]["kind"] == "edit"):
            line["retrievals"] = looked.pop((self.wrote.get(seq, (None, None))[1] or {}).get("seq"), [])

    def work_line(self, stages, bounds, last, run, wf, step) -> None:
        sid = step.id
        evs = self.by_step.get((run["id"], sid)) or []
        st = (run.get("steps") or {}).get(sid) or {}
        state = st.get("state")
        running = run.get("status") == "running"
        # work left undone when its run ended: stopped only when the run was; a run that ran its course (the record
        # moved on another way) no longer needed it
        undone = "withdrawn" if run.get("status") == "completed" else "cancelled"
        if state in (None, "pending") or not evs and state == "skipped":
            return
        skipped = next((e for e in evs if e["action"] == "step.skipped"), None)
        withdrawn = next((e for e in evs if e["action"] == "step.withdrawn"), None)
        # done as sub-tasks, and none was left as it began: nobody was asked, so it is told as work that was not needed
        none_left = next((e for e in evs if step.subtasks and e["action"] == "step.done" and (e.get("data") or {}).get("left") == []), None)
        if state == "skipped" and not withdrawn or none_left:
            # not needed where the record was (its own condition did not hold): told only of a state it reached
            skipped = skipped or none_left
            if skipped and any((run["steps"].get(a) or {}).get("state") == "done" for a in step.after) \
                    and self.view.full(wf) and self.view.step_visible(wf, sid)[0]:
                self.stage_at(stages, skipped["seq"])["_lines"].append((skipped["seq"], {
                    "kind": "fold", "what": "not-needed", "count": 1, "classes": None, "titles": [step.title or sid]}))
            return
        first = evs[0] if evs else None
        ok, missing = self.view.step_visible(wf, sid)
        closing = next((e for e in reversed(evs) if e["action"] in (
            "item.completed", "gate.decided", "step.done", "step.timed_out", "step.withdrawn", "action.ran")), None)
        if step.kind in ("task", "gate"):
            where = self.stage_at(stages, closing["seq"]) if closing else last
            seq = closing["seq"] if closing else (first["seq"] if first else 0)
        else:
            where = self.stage_at(stages, first["seq"]) if first else last
            seq = first["seq"] if first else 0
        via_move = False
        if closing is not None and step.kind == "task" and step.state and st.get("moved") is True:
            # done by moving the record by hand: it belongs to the stage that move ended, just above the move
            b = next((b for b in reversed(bounds) if b["seq"] < closing["seq"]), None)
            if b is not None and b["how"] == "hand" and b["to"] == step.state:
                via_move = True
                where = self.stage_at(stages, b["seq"] - 1)
                seq = b["seq"] - 0.5
        if not ok:
            where["_lines"].append((seq, {"kind": "fold", "what": "step", "count": 1,
                                          "classes": " and ".join(missing), "titles": []}))
            return
        withheld = bool(self.view.run_withheld(run)) or self.view.run_names_kept(run)  # (a run naming what is kept)
        for ev in evs:  # work passed up to people, sent back to the agent, taken, given back, given on or late
            what = self.handover_of(ev)
            if what:
                data = ev.get("data") or {}
                note = data.get("note")
                where_said = self.stage_at(stages, ev["seq"])
                line = {"kind": "handover", "what": what, "title": step.title or sid, "at": ev["at"],
                        "by": self.who(ev["actor"], ev.get("actor_kind")),
                        "note": note if isinstance(note, str) and note and not withheld
                        and what in ("released", "reassigned", "passed", "asked-again")
                        and self.hub.engine.may_read_handoff_note(self.viewer, ev) else None}
                if what in ("reassigned", "switched-off", "passed-on"):  # who it was with, and who has it now
                    line["from"] = self.who(data["from"]) if data.get("from") else None
                    line["to"] = self.who(data["to"]) if data.get("to") else None
                elif what == "late":
                    line["level"] = int(data.get("level") or 1)
                where_said["_lines"].append((ev["seq"], line))
        thoughts = [] if withheld else self.thought_lines(self.thoughts.get((run["id"], sid)) or [])
        looked = [] if withheld else self.lookups.lines(self.looked.get((run["id"], sid)) or [], self.cites.get((run["id"], sid)))
        opened = next((e for e in evs if e["action"] in ("step.activated", "step.waiting", "step.queued")), first)
        claimed = next((e for e in reversed(evs) if e["action"] == "item.claimed"), None)
        item = self.items.get(st.get("item")) if st.get("item") else None
        given = [] if withheld or claimed is None else [f"{f['name']} {f['version']}" for f in (claimed.get("data") or {}).get("frames") or []]
        line = {"kind": "work", "title": f"{step.title or sid}: {st['about']}" if st.get("about") else step.title or sid, "at": opened["at"] if opened else None,
                "done_at": None, "seconds": None, "by": None, "for": None, "assigned": None, "people_only": False,
                "passed": None, "since": None, "chose": None, "going": None,
                "signed": False, "approved_by": None, "via_move": via_move, "error": None, "thoughts": thoughts,
                "retrievals": looked, **({"frames": given} if given else {}),
                "what": {"task": "task", "gate": "decision", "wait": "wait"}.get(step.kind, "automatic"),
                # an agent's answers the hub refused (``Engine._answer_refused``), each with the hub's reasons
                "refusals": [] if withheld else [
                    {"by": self.who(r["actor"], r.get("actor_kind")), "at": r["at"],
                     "attempt": (r.get("data") or {}).get("attempt") or n + 1,
                     "problems": [str(p) for p in (r.get("data") or {}).get("problems") or []]}
                    for n, r in enumerate(e for e in evs if e["action"] == "item.answer_refused")]}
        if step.kind in ("task", "gate"):
            # a task done by the move it asked for says step.done, its mover the one who did it
            done = next((e for e in reversed(evs) if e["action"] in ("item.completed", "gate.decided", "step.done")),
                        None)
            if state == "done" and done is not None:
                data = done.get("data") or {}
                outcome = (data.get("output") or {}).get("outcome")
                labels = getattr(step, "outcome_labels", None) or {}
                line.update(status="done", done_at=done["at"], by=self.who(done["actor"], done.get("actor_kind")),
                            seconds=_seconds(opened["at"], done["at"]) if opened else None,
                            signed=bool(done.get("signature")),
                            approved_by=self.hub._who(self.names, data["approved_by"]) if data.get("approved_by")
                            else None)
                mark = (data.get("output") or {}).get("outside")
                if isinstance(mark, dict) and not withheld:  # the hub's mark on a draft an agent wrote from outside words
                    line["outside"] = {"web": int(mark.get("web") or 0) if isinstance(mark.get("web"), int) else 0,
                                       "kind": "web" if mark.get("kind") == "web" else "words",
                                       # whether a call to the web brought anything back, and whether the web was switched off
                                       "read": any((c["outside"] or {}).get("read") for c in looked),
                                       **({"without": True} if mark.get("without") else {})}
                if outcome and not withheld and (outcome in labels or step.kind == "gate"):
                    line["chose"] = labels.get(outcome) or schema.state_words(outcome)  # the way out it chose
                # a task whose own move of the record was refused: its edge says so, once
                failed = next((e for e in evs if e["action"] == "step.failed"), None)
                if failed is not None and st.get("moved") == "failed" and not step.on_edge:
                    line.update(status="failed", error=None if withheld else (failed.get("data") or {}).get("error"))
            elif withdrawn is not None:
                line.update(status="withdrawn", done_at=withdrawn["at"])
            elif not running:
                line.update(status=undone)
                # work its run left open belongs where its run ended (a record handed to another workflow, stopped
                # in its state then), not at the foot of the history, where it would read as work left undone by a
                # record that has since gone on and finished
                end = next((e for e in self.events if e["run_id"] == run["id"]
                            and e["action"] in ("run.cancelled", "run.stopped", "run.completed")), None)
                if end is not None and closing is None:
                    where, seq = self.stage_at(stages, end["seq"]), end["seq"] - 0.5
            else:
                # where the work is now is the item's to say: handed on, it is no longer for the role the step names
                mine = item if (item or {}).get("step_id") == sid else {}
                holder = mine.get("claimed_by")
                held = next((e for e in reversed(evs) if e["action"] == "item.held"), None)
                role = mine.get("role") or step.role
                people_only = bool(mine.get("persons_only") or step.persons_only)
                line["for"] = self.hub.role_name(role) if role else None
                if held is not None and (claimed is None or held["seq"] > claimed["seq"]):
                    line.update(status="held", by=self.who(held["actor"], held.get("actor_kind")))
                elif holder:
                    line.update(status="taken", by=self.who(holder))
                else:
                    line.update(status="open", people_only=people_only,
                                assigned=self.who(mine["assignee"]) if mine.get("assignee") else None)
                    # given back or passed up since it was last taken: who did, and why, in their own words
                    gave = next((e for e in reversed(evs) if e["action"] in ("item.released", "item.escalated")), None)
                    if gave is not None and (claimed is None or gave["seq"] > claimed["seq"]):
                        note = (gave.get("data") or {}).get("note")
                        line["passed"] = {"by": self.who(gave["actor"], gave.get("actor_kind")), "at": gave["at"],
                                          "up": gave["action"] == "item.escalated",
                                          "off": (self.who((gave.get("data") or {}).get("from"))
                                                  if (gave.get("data") or {}).get("switched_off") else None),
                                          "note": note if isinstance(note, str) and note and not withheld
                                          and self.hub.engine.may_read_handoff_note(self.viewer, gave) else None}
                kids = [self.items[i] for i in (st.get("each") or []) if i in self.items] if step.for_each else []
                theirs = [mine] if mine else []
                if kids:
                    # done once per person: each person's piece is its own child item, so it is they who hold it,
                    # not the role the step names
                    left = [k for k in kids if k.get("status") in ("open", "claimed", "held")]
                    # a piece the viewer may not see is counted, never named (as "Work going on side by side" does)
                    shown = [k for k in left if visibility.may_see_item(self.hub, self.viewer, k, {**run, "id": run["_of"]})]
                    theirs = shown
                    holders = [k.get("claimed_by") or k.get("assignee") for k in shown]
                    line.update(people=[self.who(h) for h in holders if h], still=len(left), of=len(kids),
                                unseen=len(left) - len(shown), assigned=None)
                    if left and all(k.get("claimed_by") for k in left):
                        line["status"] = "taken"
                line["going"] = self.agents_at(theirs, evs)
                fresh = (_seconds(mine.get("updated_at") or (opened or {}).get("at"), self.now) or 0) < LIVE_FOR
                if fresh and ((line["by"] or {}).get("kind") == "agent"
                              or line["status"] == "open" and step.agents_may and not people_only):
                    self.live = True
                if where is last and opened is not None:
                    began = self.stage_at(stages, opened["seq"])
                    line["since"] = began["label"] if began is not last else None
        elif step.kind == "wait":
            over = next((e for e in reversed(evs) if e["action"] in ("step.done", "step.timed_out")), None)
            if over is not None:
                line.update(status="timed-out" if over["action"] == "step.timed_out" else "done", done_at=over["at"],
                            seconds=_seconds(opened["at"], over["at"]) if opened else None)
            elif state == "failed":
                line.update(status="failed", error=None if withheld else st.get("error"))
            else:
                line.update(status="waiting" if running else undone)
        else:  # an automated state's own work
            line["by"] = {"name": "", "kind": "automatic"}
            if state == "done":
                line.update(status="done", done_at=closing["at"] if closing else None)
            elif state == "failed":
                line.update(status="failed", error=None if withheld else self.view.step_error(wf, run, sid))
            elif state == "waiting" and st.get("later"):   # not done: it says how far it is, and runs again then
                line.update(status="waiting" if running else undone,
                            later=None if withheld or not running else self.hub.engine.goes_on_words(st))
            elif state in _GOING:
                line.update(status=state if running else undone)
                self.busy = self.busy or running
                if running:
                    line["going"] = {"state": state, "by": [], "since": st.get("started_at") or st.get("queued_at") or line["at"]}
            else:
                return
        if line["going"]:
            self.going.append({"title": line["title"], **line["going"]})
        where["_lines"].append((seq, line))

    def agents_at(self, items: list[dict], evs: list[dict]) -> dict | None:
        """What agents have of a piece of open work (``items``: the ones of it the viewer may see; ``evs``: its events): running,
        by those who took it, since they did; else queued, for those whose queue it is in, since it was last put there; either is
        no-worker while none of them moves it (``why``: ``Hub.worker_halted``); else None, when it waits for people."""
        at = [i["claimed_by"] for i in items if i.get("status") == "claimed"]
        by = [w for w in map(self.who, dict.fromkeys(at)) if w and w["kind"] == "agent"]
        state, since = "running", ("item.claimed",)
        if not by:
            due = {m["id"]: m for i in items for m in self.hub.engine.agents_due(i)}
            by = [self.who(m["id"], m["kind"]) for m in due.values()]
            state, since = "queued", ("step.activated", "item.released", "item.asked_again", "item.taken_over")
        if not by:
            return None
        last = next((e for e in reversed(evs) if e["action"] in since), evs[0] if evs else None)
        halted = [self.hub.worker_halted(w["id"]) for w in by]
        still = {"state": "no-worker", "why": halted[0]} if None not in halted else {}
        return {"state": state, "by": by, "since": last["at"] if last else None, **still}

    @staticmethod
    def handover_of(ev: dict) -> str | None:
        """What a track event of an item says about who has the work, for History (a ``handover`` line), or None when it
        says nothing of that: ``passed`` (an agent passed it up to people), ``asked-again`` (a person sent it back to
        the agent), ``claimed`` (taken by a person; taking it by finishing it is not told), ``released`` (given back),
        ``switched-off`` (given on, or back to the queue, because its holder was switched off), ``reassigned``
        (given to a named person, or back to the queue, by whoever may), ``passed-on`` (a notice or approval of
        someone gone, passed on) and ``late`` (its time ran out)."""
        data = ev.get("data") or {}
        act = ev["action"]
        if act == "item.escalated":
            return "passed"
        if act == "item.asked_again":
            return "asked-again"
        if act == "item.claimed":
            return None if data.get("how") else "claimed"
        if act == "item.released":
            return "switched-off" if data.get("switched_off") else "released"
        if act == "item.taken_over":
            return "switched-off" if data.get("switched_off") else "reassigned"
        if act == "item.passed_on":
            return "passed-on"
        if act == "item.overdue":
            return "late"
        return None

    def thought_lines(self, rows: list[dict]) -> list[dict]:
        """A step's thinking as the History shows it. Thinking still coming makes the journey live and busy, so the
        page asks again within a couple of seconds."""
        out = []
        for n, t in enumerate(rows):
            end, quiet = t.get("end"), _seconds(t.get("at"), self.now)
            going = end is None and quiet is not None and quiet < THINKING_FOR
            if end is None and not going:
                end = "stopped"
            later = any(r["item"] == t["item"] and r["attempt"] > t["attempt"] for r in rows[n + 1:])
            text = t.get("text") or ""
            out.append({"key": t["_id"], "attempt": t["attempt"], "model": t.get("model"), "text": text,
                        "cut": t.get("cut") or 0, "end": end, "going": going,
                        "refused": end == "answered" and later, "at": t.get("at"),
                        "seconds": _seconds(t.get("started_at"), t.get("at")), "words": len(text.split())})
            if going:
                self.live = self.busy = True
        return out

    @staticmethod
    def fold(lines: list[dict]) -> list[dict]:
        """One line per stretch of what the viewer may not read, and per stretch of work that was not needed, and per
        stretch of drags to a place that one person made one after another and that changed nothing else."""
        out: list[dict] = []
        for line in lines:
            prev = out[-1] if out else None
            if line["kind"] == "edit" and line.get("placed") and not line["changed"] and not line["unread"] \
                    and not line.get("comment") and prev is not None and prev["kind"] == "edit" \
                    and prev.get("placed") and not prev["changed"] and not prev["unread"] \
                    and not prev.get("comment") and prev["by"] == line["by"]:
                prev["placed"] += 1
                prev["at"] = line["at"]
            elif line["kind"] == "fold" and prev is not None and prev["kind"] == "fold" \
                    and (prev["what"], prev["classes"]) == (line["what"], line["classes"]):
                prev["count"] += line["count"]
                prev["titles"] += line["titles"]
            else:
                out.append(line)
        return out
