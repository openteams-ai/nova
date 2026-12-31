"""What each move of a record set going: the automations on the edge it took, their outcomes, and the records they
started.

Nothing stores a move as such. A workflow written as states and edges compiles each edge's automations to steps
with ``on_edge`` and ends the edge with an arrive step (``states.ARRIVE``); within one time round of a run each step
runs once, so ``(run, edge)`` names a move in it. A run that went back round a loop of its own to a stop
(``Engine._go_round``) is read as each time round it went (``laps_of``). ``Hub.record_activity`` reads the moves of
every run about a record, oldest first, from
the runs' pinned workflow versions, their step states and outputs, the track and the outbox. What the viewer may not
see is marked, never given: a hidden automation carries no title, words, error or started records; a started record
of a type they may not read is ``readable`` False (the page then names and links nothing).
"""
from __future__ import annotations

from . import visibility
from .states import ARRIVE, FAILED, moved_by
from .store import ASC, RUNS_OLDEST

# the worst of several messages first: one refused, one not delivered, then one still waiting, ...
_MESSAGE_ORDER = {s: i for i, s in enumerate(("refused", "failed", "held", "dropped", "queued", "sending", "sent", "delivered"))}
_UNSENT = ("failed", "held", "queued", "sending")


def laps_of(run: dict) -> list[dict]:
    """A run as each time round it went, oldest first (``Engine._go_round``, ``run.laps``): one run-like dict each,
    with its steps and their outputs as they were then. ``lap`` is its number (from 0), and ``lap_seq`` the stretch of
    the track it covers, (after, up to] (up to None: the time round it is in now); a time round before the last has
    ended (status completed). A step is a time round's when it was set going again for it, or was still open when the
    one before ended (the first has every step); elsewhere it is pending, as one not reached. A run that never went
    round is itself, alone."""
    from .engine import _finished
    laps = run.get("laps") or []
    if not laps:
        return [run]
    steps_now, ctx_now = run.get("steps") or {}, run.get("ctx") or {}
    out, owned, after = [], set(steps_now), 0
    for k in range(len(laps) + 1):
        lap = laps[k] if k < len(laps) else None
        if lap is None:
            steps = {sid: st if sid in owned else {"state": "pending"} for sid, st in steps_now.items()}
        else:
            steps = {sid: st if sid in owned and _finished(st) else {"state": "pending"}
                     for sid, st in (lap.get("steps") or {}).items()}
        ctx = dict(ctx_now)
        for later in reversed(laps[k:]):  # each output as it was when that time round ended: the earliest wins
            ctx.update(later.get("ctx") or {})
        for sid in (lap or {}).get("reset") or []:
            if sid not in (lap.get("ctx") or {}):
                ctx.pop(sid, None)
        out.append({**run, "steps": steps, "ctx": ctx, "lap": k, "lap_seq": (after, lap["seq"] if lap else None),
                    **({"status": "completed"} if lap else {})})
        if lap is not None:
            owned = set(lap.get("reset") or []) | {sid for sid, st in (lap.get("steps") or {}).items()
                                                   if not _finished(st)}
            after = lap["seq"]
    return out


def lap_events(lap: dict, evs: dict) -> dict:
    """``evs`` (``(run id, step id)`` -> events, oldest first) as far as they are this time round's (``laps_of``)."""
    lo, hi = lap.get("lap_seq") or (0, None)
    if not lo and hi is None:
        return evs
    return {key: [e for e in mine if lo < e["seq"] and (hi is None or e["seq"] <= hi)]
            for key, mine in evs.items() if key[0] == lap["id"]}


class ActivityMixin:
    def _runs_told(self, runs: list[dict], before: int | None) -> list[dict]:
        """The runs as they stood before event ``before`` (``_told_through``: the first of a draft the viewer has no part
        in): the steps first done since are left out of each, as are
        the times round that began since; a run that ended since was still going. All of them when ``before`` is None."""
        if before is None or not runs:
            return runs
        events = self.db.events.find({"run_id": {"$in": [r["id"] for r in runs]}}, fields=["seq", "run_id", "data.step"])
        late: set = set()
        steps_early: set = set()
        steps_all: set = set()
        for e in events:
            if e["seq"] >= before:
                late.add(e["run_id"])
            step = (e.get("data") or {}).get("step")
            if isinstance(step, str):
                steps_all.add((e["run_id"], step))
                if e["seq"] < before:
                    steps_early.add((e["run_id"], step))

        def told(run: dict, steps: dict) -> dict:
            return {s: v for s, v in (steps or {}).items() if (run["id"], s) in steps_early or (run["id"], s) not in steps_all}
        out = []
        for r in runs:
            r = {**r, "steps": told(r, r.get("steps"))}
            if r.get("laps"):
                r["laps"] = [{**lap, "steps": told(r, lap.get("steps"))} for lap in r["laps"]
                             if (lap.get("lap_seq") or [0])[0] < before]
            if r["id"] in late:
                r["status"] = "running"
            out.append(r)
        return out

    def record_activity(self, viewer: dict, ref: str) -> list[dict]:
        """Every move of ``ref`` (over runs about it, of any status), oldest first, each with what it ran::

            {"run", "edge", "label", "to", "seq", "at", "who", "after_person", "set_off",
             "ran": [{"step", "title", "state", "at", "error", "said", "hidden", "started", "message", "message_id",
                      "message_why"}],
             "settled"}

        ``said`` is what an automation that is done says it did in its own words (its output's ``summary``), else
        None; ``started`` the records it started or made (``_started_by_step``).

        ``label`` is "" when the viewer may not know which way the record left its state (``Viewer.edge_visible``).
        ``state`` is done, failed, held (pending behind a failed one, or behind a job, while the run still runs),
        or queued or running (a block a worker runs: ``since`` when it began, ``ms`` how long it took). ``who`` is the
        actor id of the event that set the move going (a decision, a completion, ``run.started`` for the start edge,
        an automation's for an automated state, unless a person's own move of the record chose it: theirs).
        ``after_person`` False: the move followed on from the one before (an automated state's edge, unless a
        person's move of the record, or another run's, chose it or a wait there ended later, or the start edge of a
        run walking a record's next pass, which follows on from the pass before); a cascade is a move with it True
        and the moves after it with it False. ``set_off``: for an automated state's edge taken when a wait there
        ended later (a record changed, its time came), what ended it (``_set_off``); the move is then the hub's own
        (``who`` the automation), heading its cascade; else None. ``message`` is the
        status of what the automation queued (the worst, if several): queued, sending, sent, delivered, failed or
        refused, held or dropped; ``message_id`` that message's outbox number, and ``message_why`` why it failed, was refused or is held, for a
        viewer who may read the message. A run whose workflow version cannot be read gives no moves."""
        rtype = ref.split("/", 1)[0]
        self.require_allowed(viewer, "view", ("type", rtype), f"read {self.records_words(rtype)}")
        self.require_reach(viewer, ref)
        view = visibility.Viewer(self, viewer)
        runs = self.db.runs.find({"record": ref})
        cut = self._told_through(viewer, ref) if runs else None
        before = cut[1] if cut else None
        runs = self._runs_told(runs, before)
        if not runs:
            return []
        evs: dict = {}  # (run id, step id) -> its action.ran / step.failed events, oldest first
        for e in self.db.events.find({"run_id": {"$in": [r["id"] for r in runs]},
                                      "action": {"$in": ["action.ran", "step.failed", "step.queued",
                                                         "step.started"]}}, sort=[("seq", ASC)]):
            sid = (e.get("data") or {}).get("step")
            if isinstance(sid, str) and (before is None or e["seq"] < before):  # (the steps are cut too: a second guard)
                evs.setdefault((e["run_id"], sid), []).append(e)
        moves: list[dict] = []
        for run in runs:
            for lap in laps_of(run):
                moves += self._run_moves(viewer, view, lap, lap_events(lap, evs))
        moves.sort(key=lambda m: m["seq"])
        return moves

    def _run_moves(self, viewer, view, run: dict, evs: dict) -> list[dict]:
        wf = view.workflow_of_run(run["id"])
        if wf is None:
            return []
        shape = wf.shape
        # a state Nova leaves by itself once its work is done: an automated one, or one whose work is done in order and ends with a script
        automated = {s["id"]: bool(s.get("automated") or s.get("in_order") and wf.step(s["work"][-1]).kind == "automation")
                     for s in shape.get("states") or []}
        steps = run.get("steps") or {}
        running = run.get("status") == "running"
        withheld = bool(view.run_withheld(run))
        named = view.run_names_kept(run)  # its words name a record out of the viewer's reach: none of them is theirs
        out = []
        for edge in [shape.get("start"), *(shape.get("edges") or [])]:
            if not edge:
                continue
            own = [s for s in edge.get("steps") or [] if _has(wf, s)]
            fails = [FAILED.format(step=s) for s in own if _has(wf, FAILED.format(step=s))]
            arrive = ARRIVE.format(edge=edge["id"])
            every = own + fails + ([arrive] if _has(wf, arrive) else [])
            if not any((steps.get(s) or {}).get("state") in ("done", "failed", "queued", "running", "waiting") for s in every):
                continue  # not taken
            landed = self._landed(wf, run, every, evs)
            first = min((evs[(run["id"], s)][0] for s in every if (run["id"], s) in evs),
                        key=lambda e: e["seq"], default=None)
            start = self._set_going(run, first)
            by_hand = None  # an automated state's way out that a person's own move of the record chose
            set_off = None  # one that something outside the run set going (a wait there that ended later)
            if edge.get("from") and automated.get(edge["from"], False):
                by_hand = self._moved_by_hand(run, start)
                start = by_hand or start
                if not by_hand:
                    set_off = self._set_off(viewer, view, wf, run, edge["from"], first, withheld)
            ran, settled = [], True
            for sid in every:
                st = (steps.get(sid) or {}).get("state")
                mine = evs.get((run["id"], sid)) or []
                if sid not in own and st != "failed":
                    continue  # the move itself (arriving, or the on_fail move), not something it ran
                if st == "done":
                    state = "done"
                elif st == "failed":
                    state = "failed"
                elif st == "waiting" and running:
                    state = "running"  # it goes on later
                elif st in ("queued", "running") and running:
                    state = st  # a block a worker runs: in the queue, then under way
                elif st == "pending" and running:
                    state = "held"
                else:
                    continue  # skipped (its own when was false), or never to run (the work was cancelled)
                if state != "done" and not (state == "failed" and (steps.get(sid) or {}).get("failed_over")):
                    settled = False  # (one the record went on without, on_fail, is never run again: settled)
                output = (run.get("ctx") or {}).get(sid)
                if state == "done" and isinstance(output, dict) and output.get("unchanged"):
                    continue  # it changed nothing (``act_record_update``): nothing to tell
                started = self._started_by_step(viewer, run, output, _action(wf, sid), mine)
                msg = self._message_of(viewer, output) or {}
                message = msg.get("status")
                if message in _UNSENT or any(self._goes_by_itself(s.get("run")) for s in started):
                    settled = False
                ok = view.step_visible(wf, sid)[0]
                said = said_of(view.step_output(wf, run, sid)) if state == "done" and ok and not withheld and not named else None
                if (steps.get(sid) or {}).get("state") == "waiting" and "later" in steps[sid] and ok and not withheld and not named:   # it goes on later
                    said = self.engine.goes_on_words(steps[sid])
                try:
                    title = wf.step(sid).title or sid
                except KeyError:
                    title = sid
                error = view.step_error(wf, run, sid) if state == "failed" else None
                ran.append({"step": sid, "title": title if ok else "", "state": state,
                            "since": (steps.get(sid) or {}).get("started_at") if ok else None,
                            "ms": (steps.get(sid) or {}).get("ms") if ok else None,
                            "at": mine[-1]["at"] if mine else None,
                            "error": error if ok and not withheld and not named else None, "said": said, "hidden": not ok,
                            "started": [{k: s[k] for k in ("ref", "run", "readable")} for s in started] if ok else [],
                            "message": message if ok else None, "message_id": msg.get("id") if ok else None,
                            "message_why": msg.get("why") if ok and not withheld and not named else None})
            # which way a record went is told only to who may see the work that chose it (``Viewer.edge_visible``)
            out.append({"run": run["id"], "edge": edge["id"],
                        "label": self._said_edge(view, wf, edge, landed) if view.edge_visible(wf, edge["id"]) else "",
                        "to": landed[0] if landed else edge.get("to"),
                        "seq": start["seq"] if start else 0, "at": start["at"] if start else None,
                        "who": start["actor"] if start else None,
                        "after_person": (not (run.get("ctx") or {}).get("run", {}).get("previous")
                                         if not edge.get("from")
                                         else not automated.get(edge["from"], False) or bool(by_hand or set_off)
                                         or self._moved_by_another_run(run, start)),
                        "set_off": set_off, "ran": ran, "settled": settled})
        return out

    def _set_off(self, viewer, view, wf, run: dict, state: str, first: dict | None, withheld: bool) -> dict | None:
        """For the way out of an automated state that no person's move chose: what set it going from outside the
        run, when a wait there ended later (on a record's change, or on the clock), else None and the move followed
        on from the one before, in the same go (a wait over as it began)::

            {"wait", "timed_out", "time", "ref", "readable", "change", "to", "by", "via", "workflow"}

        ``wait`` is the title of the wait that ended ("" for a viewer who may not see it, who is then told nothing
        of what ended it); ``timed_out`` it ran out of time; ``time`` it was a wait on time, whose time came.
        ``ref`` is the record whose change ended it (None for the clock, and for a run withheld from the viewer),
        named only to a viewer who may read its type (``readable``); ``change`` what happened to it (transitioned,
        updated, created, signed), ``to`` the state it moved to; ``by`` the member who changed it, or, when an
        automation of another run did (no person, agent or service), ``workflow`` the title of that run's workflow
        and ``via`` its record when that is another record than the one changed, each for a viewer who may see that
        run (not withheld from them) and read both records' types."""
        works = next((s.get("work") or [] for s in wf.shape.get("states") or [] if s["id"] == state), [])
        waits = [w for w in works if _has(wf, w) and wf.step(w).kind == "wait"]
        if first is None or not waits:
            return None
        over = max((ev for ev in self.db.events.find({"run_id": run["id"], "data.step": {"$in": waits},
                                                      "action": {"$in": ["step.done", "step.timed_out"]}})
                    if ev["seq"] < first["seq"]), key=lambda ev: ev["seq"], default=None)
        cause = self.db.events.find_one({"seq": over["cause"]}) if over and over.get("cause") is not None else None
        if cause is None or cause.get("run_id") == run["id"]:
            return None  # over as it began: by what came before it in the run
        sid = over["data"]["step"]
        seen = view.step_visible(wf, sid)[0]
        out = {"wait": (wf.step(sid).title or sid) if seen else "", "timed_out": over["action"] == "step.timed_out",
               "time": bool(over["data"].get("woke_at")), "ref": None, "readable": False, "change": None,
               "to": None, "by": None, "via": None, "workflow": None}
        act, subject = str(cause.get("action") or ""), str(cause.get("subject") or "")
        if seen and not withheld and act.startswith("record.") and "/" in subject \
                and not self.reach(viewer).keeps_from(subject):  # one out of their reach is not said to have moved
            out["ref"], out["change"] = subject, act.split(".", 1)[1].split(":", 1)[0]
            out["readable"] = self._readable_type(viewer, subject.split("/", 1)[0], subject)
            if out["change"] == "transitioned":
                out["to"] = (cause.get("data") or {}).get("to")
            m = self.db.members.get(str(cause.get("actor") or "")) if out["readable"] else None
            other = (self.db.runs.get(cause["run_id"]) or {}) if out["readable"] and cause.get("run_id") else {}
            rec = str(other.get("record") or "")
            if m and m.get("kind") in ("person", "agent", "service"):
                out["by"] = cause["actor"]
            elif "/" in rec and not view.run_withheld(other) and self._readable_type(viewer, rec.split("/", 1)[0], rec):
                did = view.workflow_of_run(cause["run_id"])  # changed by an automation of another run: which work
                out["workflow"] = (did.title or did.id) if did is not None else None
                if rec != subject:
                    out["via"] = rec  # the work on another record
        return out

    def _set_going(self, run: dict, first: dict | None) -> dict | None:
        """The event that set a move going: what caused its first event (the decision or completion that chose the
        edge, ``run.started`` for the start edge), else that first event itself."""
        if first is None:
            return None
        cause = self.db.events.find_one({"seq": first["cause"]}) if first.get("cause") is not None else None
        if cause is not None and cause.get("run_id") == run["id"]:
            return cause
        return first

    def _moved_by_hand(self, run: dict, start: dict | None) -> dict | None:
        """For the way out of an automated state: the event of a person (or an agent) who moved the record by hand,
        outside the run, when that is what set this move going (a record sent back to work from a state where its
        workflow only waits); else None, and the move followed on from the one before. Never an automation's, the
        clock's or another run's doing."""
        if start is None or start.get("cause") is None:
            return None
        cause = self.db.events.find_one({"seq": start["cause"]})
        if cause is None or cause.get("run_id") or cause.get("subject") != run.get("record"):
            return None
        m = self.db.members.get(str(cause.get("actor") or ""))
        return cause if m and m.get("kind") in ("person", "agent") else None

    def _moved_by_another_run(self, run: dict, start: dict | None) -> bool:
        """For the way out of an automated state: whether another run's automation moved the record (the work on
        another record sending this one back to work from a state where its workflow only waits), and that is what
        set this move going. The move then heads what it set going (``who`` this run's automation), never as
        following on from whatever moved the record before, in this run or another."""
        if start is None or start.get("cause") is None:
            return False
        cause = self.db.events.find_one({"seq": start["cause"]})
        return bool(cause and cause.get("run_id") and cause["run_id"] != run["id"]
                    and str(cause.get("action") or "").startswith("record.")
                    and cause.get("subject") == run.get("record"))

    @staticmethod
    def _said_edge(view, wf, edge: dict, landed: tuple[str, str] | None) -> str:
        """An edge's name for the move it made: its label, but for the entry (``[start]``) when one of its diversions
        sent the record elsewhere than the entry goes (a pass that starts again where an earlier one ended): the
        diversion's own title (``states.moved_by``), when the viewer may see that step."""
        by = moved_by(wf, edge, landed[1] if landed else None)
        return by if by and view.step_visible(wf, landed[1])[0] else (edge.get("label") or edge["id"])

    @staticmethod
    def _landed(wf, run: dict, every: list[str], evs: dict) -> tuple[str, str] | None:
        """Where the move put the record, and the step that put it there: the last of its steps that moves it (a
        diversion, the on_fail move, the arrive step) to have been done."""
        best, at = None, -1
        for sid in every:
            try:
                step = wf.step(sid)
            except KeyError:
                continue
            if step.state and (run.get("steps", {}).get(sid) or {}).get("state") == "done":
                seq = max((e["seq"] for e in evs.get((run["id"], sid)) or []), default=0)
                if seq >= at:
                    best, at = (step.state, sid), seq
        return best

    def _started_by_step(self, viewer, run: dict, output, action: str | None = None,
                         events: list | None = None) -> list[dict]:
        """The records an automation started, from its output, in the order it names them: a run it started
        (``run_id``) and the record it walks, and each record it made and names under any key, as a reference or a
        list of them (``reference``, or a key of the action's own), with the run walking it. Made means this
        run's track says the record was made while the automation ran (``events``: the step's own; from what set its
        ``action.ran`` going to that event): never one it only updated or names in passing, nor the run's own record.
        Inside ``each`` for an automation done once per item. Each ``{ref, run, readable, status}``."""
        if not isinstance(output, dict):
            return []
        outs = output.get("each") if isinstance(output.get("each"), list) else [output]
        picks: list[tuple[str, str]] = []  # ("run", run id) or ("ref", a reference), as the output names them
        for o in outs:
            if not isinstance(o, dict):
                continue
            if o.get("run_id"):
                picks.append(("run", o["run_id"]))
            if action == "record.update":
                continue
            for v in o.values():
                picks += [("ref", x) for x in (v if isinstance(v, list) else [v])
                          if isinstance(x, str) and "/" in x and x != run.get("record")]
        made: set = set()
        own = run.get("_of") or run["id"]  # (one time round of it, as the History reads it: ``laps_of``)
        refs = list(dict.fromkeys(x for k, x in picks if k == "ref"))
        if refs:
            ran = [ev for ev in events or [] if ev.get("action") == "action.ran"]
            lo = min((ev["cause"] for ev in ran if ev.get("cause") is not None), default=None)
            hi = max((ev["seq"] for ev in ran), default=None)
            made = {ev["subject"] for ev in self.db.events.find({"action": "record.created", "run_id": own,
                                                                  "subject": {"$in": refs}})
                    if (lo is None or ev["seq"] > lo) and (hi is None or ev["seq"] < hi)}
        found: list[dict] = []
        seen: set = set()
        for kind, x in picks:
            if kind == "run":
                row = self.db.runs.get(x)
                if row is None:
                    continue
                ref = row.get("record")
            elif x in made:
                from .engine import notice_workflows   # (its holder was told of it: that is no work on it)
                ref = x
                row = self.db.runs.find_one({"record": ref, "ctx.run.parent": own}, sort=RUNS_OLDEST) \
                    or self.db.runs.find_one({"record": ref, "workflow_id": {"$nin": notice_workflows()}}, sort=RUNS_OLDEST)
            else:
                continue
            key = ref or (row or {}).get("id")
            if key in seen:
                continue
            seen.add(key)
            if ref and "/" in ref and self.reach(viewer).keeps_from(ref):
                continue  # a record out of the viewer's reach was started: they are told nothing of it
            readable = bool(ref) and "/" in ref and self._readable_type(viewer, ref.split("/", 1)[0], ref)
            found.append({"ref": ref, "run": (row or {}).get("id"), "readable": readable,
                          "status": (row or {}).get("status")})
        return found

    def _goes_by_itself(self, run_id: str | None) -> bool:
        """Whether a run a move started is going on without anyone here: a job in the queue or under way, or work an
        agent may take or has taken. A run only waiting on a person (or a wait) is theirs to move on, not something
        this move is still doing: the move is settled though that run is open."""
        run = self.db.runs.get(run_id) if run_id else None
        if not run or run.get("status") != "running":
            return False
        steps = run.get("steps") or {}
        if any((st or {}).get("state") in ("queued", "running") for st in steps.values()):
            return True
        try:
            wf = self.workflow_of(run)[0]
        except Exception:  # noqa: BLE001 - a workflow no longer readable: nothing to say is going on
            return False
        for item in self.db.items.find({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}}):
            holder = self.db.members.get(item["claimed_by"]) if item.get("claimed_by") else None
            if holder and holder.get("kind") == "agent":
                return True
            try:
                if not item.get("claimed_by") and self.engine._agent_capability(wf.step(item["step_id"])):
                    return True
            except KeyError:
                continue
        return False

    def _readable_type(self, viewer, rtype: str, ref: str | None = None) -> bool:
        """Whether the viewer may be told of a record of this type and, of the record ``ref``, reach it."""
        try:
            return bool(self.may_read(viewer, rtype)) and not (ref and self.reach(viewer).keeps_from(ref))
        except Exception:  # noqa: BLE001 - a type no longer installed is not one they may read
            return False

    def _message_status(self, output) -> str | None:
        """The status of the messages an automation queued (``message_id``, ``message_ids``), the worst of them."""
        return (self._message_of(None, output) or {}).get("status")

    def _message_of(self, viewer, output) -> dict | None:
        """The worst of the messages an automation queued (``message_id``, ``message_ids``): ``{"status", "id",
        "why"}``, its outbox status and number, and why it failed, was refused or is held (the outbox's note), only for a
        ``viewer`` who may read the message. None when it queued none that is there for them (``Hub.messages_there``)."""
        if not isinstance(output, dict):
            return None
        outs = output.get("each") if isinstance(output.get("each"), list) else [output]
        ids: list = []
        for o in outs:
            if isinstance(o, dict):
                ids += [o.get("message_id"), *(o.get("message_ids") or [])]
        worst = None
        for oid in dict.fromkeys(i for i in ids if i is not None):
            row = self.db.outbox.get(oid)
            if row is None or viewer is not None and not self.messages_there(viewer, [row]):
                continue
            st = row.get("status")
            if st in _MESSAGE_ORDER and (worst is None or _MESSAGE_ORDER[st] < _MESSAGE_ORDER[worst["status"]]):
                worst = {"status": st, "id": row.get("id", oid), "row": row}
        if worst is None:
            return None
        row = worst.pop("row")
        why = row.get("note") if worst["status"] in ("failed", "refused", "held") else None
        worst["why"] = (str(why) if why and viewer is not None and self.may_read_message(viewer, row) else None)
        return worst


def said_of(output) -> str | None:
    """What an automation says it did, in its own words: its output's ``summary`` (an action's sentence), else None."""
    s = output.get("summary") if isinstance(output, dict) else None
    return s.strip() if isinstance(s, str) and s.strip() else None


def _action(wf, sid: str) -> str | None:
    try:
        return getattr(wf.step(sid), "action", None)
    except KeyError:
        return None


def _has(wf, sid: str) -> bool:
    try:
        wf.step(sid)
        return True
    except KeyError:
        return False
