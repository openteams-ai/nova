"""The work under way about a record, and how its workflow is drawn.

Which open runs are about a record (``open_runs``), the way on its workflow means, when a move opens and what follows it, the
records made from it and the one it was made for, what comes after a step, and the map of its workflow, for the dialog. What
waits for someone now is a list of the page (``record_held``); finished runs are on the record's Work tab.

What a member may not see stays out (``visibility.Viewer``): a step whose data they may not read is not named, not placed and not
dated, and which way a record may go next is told only to who may read all its workflow reads.
"""

from __future__ import annotations

import html
import re
import textwrap

from .. import agent_writes, schema
from .. import states as statesmod
from ..store import RUNS_NEWEST
from ..visibility import Viewer
from .holder import agent_work_mark, live_attrs

e = html.escape
STEP_WORDS = {"queued": "In the queue", "running": "Under way"}


class WorkPanel:
    def work_routes(self, R):
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/workflow", self.page_record_workflow)

    # ------------------------------------------------------------------------------------------ the panel
    def open_runs(self, me, ref: str) -> list[tuple[dict, object]]:
        """The running work about this record that has a workflow (a mention or an unhandled event has none): the
        work walking it, or about it, as its subject (a visit's work on the client's file) or as what it was
        started with (a review of a lab result). Not work that only read it along the way (a policy in force that
        another record's step looked up): that is the other record's work, on that record's page."""
        from ..engine import refs_in
        viewer = Viewer(self.hub, me)
        out = []
        for run in self.hub.engine.runs(mentions=ref, status="running", limit=200, member=me):
            if ref not in (run.get("record"), run.get("subject")) \
                    and ref not in refs_in((run.get("ctx") or {}).get("input")):
                continue
            if len(out) >= 50:
                break
            wf = viewer.workflow_of_run(run["id"])
            if wf is not None:
                out.append((run, wf))
        return out

    def main_way(self, rt, shape: dict, at: str | None, offered=()) -> dict | None:
        """The one way out of ``at`` drawn as the main button (``states.main_way``: the one its author marks, or the only
        one that goes forward), the rest being outlined; None where several go forward and none is marked, as Nova does not
        guess which is meant. None too where the work is finished (``RecordType.is_terminal``). A state the workflow gives no tone
        has the one its record's type gives it. One that puts a record aside, whatever its tone, or ends it badly (tone ``ended``:
        Not selected) is no way on."""
        lc = (rt.lifecycle if rt is not None else None) or {}
        tones, aside, edges = lc.get("tones") or {}, {*(lc.get("gone") or []), *self.UNDOING}, shape.get("edges") or []
        # (and an end every way to which undoes the record: "Withdraw", to Withdrawn after it was submitted)
        aside |= ({x["to"] for x in edges} - {x["from"] for x in edges}
                  - {x["to"] for x in edges if not self._undoing({"to": x["to"], "label": x.get("label") or ""})})
        toned, finished = [], set()
        for x in shape.get("states") or []:
            well = rt is not None and self._state_tone(x["id"], rt) == "success"
            toned.append({**x, "tone": x.get("tone") or tones.get(x["id"]) or ("done" if well else None)})
            if x.get("terminal") or rt is not None and rt.is_terminal(x["id"]):
                finished.add(x["id"])
        aside |= {x["id"] for x in toned if x["tone"] == "ended"}
        return statesmod.main_way({**shape, "states": toned}, at, offered, finished=finished, aside=aside)

    def main_move(self, rt, st, here: str | None, moves: list[dict], offered=()) -> dict | None:
        """The one of a record's own ``moves`` (rows of its type's lifecycle that leave ``st``) drawn as the main button: the
        one its type marks, else the one that is its workflow's main way on (``main_way``) from ``here``, the state it
        is at there; ``offered``: the edges its open steps offer. A move that puts the record aside never is."""
        moves = [t for t in moves if not self._undoing(t)]
        marked = [t for t in moves if t.get("main")]
        if marked or rt.only_aside:
            return marked[0] if len(marked) == 1 else None
        shape, wf = self._stage_shape(rt)
        offered = [*offered, *[t["edge"] for t in moves if t.get("edge")]]
        way = self.main_way(rt, shape, here or st, offered)
        # its workflow's way on, made by hand; else, where no open step has that way, the one its type's own moves lead on by
        if way is not None and (t := next((t for t in moves if t.get("edge") == way["id"]), None)
                                or next((t for t in moves if not t.get("edge") and t["to"] == way["to"]), None)):
            return t
        if wf is None or way is not None and way["id"] in offered:
            return None
        way = self.main_way(rt, self._own_moves_shape(rt), st)
        return next((t for t in moves if way is not None and not t.get("edge") and t["to"] == way["to"]), None)

    # ------------------------------------------------------------------------------------ a move's time and words
    def moves_open_now(self, rt, moves: list[dict], rec: dict) -> tuple[list[dict], str]:
        """The moves a person may make now, and a line saying when the others open (a move with ``opens``: a visit's
        check-in from two hours before it is booked for, a no-show from its time)."""
        now = self.hub.engine.now()
        ok, later = [], []
        for t in moves:
            at = schema.opens_at(rt, t, rec)
            if at is not None and now < at:
                same = at.date() == now.date()
                later.append(f"{t['label']} from {at.strftime('%H:%M') if same else at.strftime('%a %d %b %H:%M')}")
            else:
                ok.append(t)
        note = f'<p class="muted small moves-later">{e("; ".join(later))}</p>' if later else ""
        return ok, note

    _CONFIRM = re.compile(r"\{([A-Za-z_][\w.]*)(?::(time|notice))?\}")

    def move_confirm(self, rt, t: dict, rec: dict) -> str:
        """What follows a move, as its type says it (``confirm``), with the record's own values in it: ``{field}``
        as the page shows it, ``{field:time}`` a time's hour and minute, ``{field:notice}`` how long from now until
        that time, in hours ("20 hours' notice"). Empty when the type says nothing."""
        text = t.get("confirm") or ""
        if (found := agent_writes.mark_of(rec)) and rt.is_marked(t["to"], "in_force"):   # told before the move is made
            said = agent_writes.moving_words(self.hub, self.reader(), found)
            return f"{said} {self.move_confirm(rt, t, {**rec, 'meta': {}})}".strip() if text else said
        if not text:
            return ""
        from datetime import datetime

        def fill(m):
            f = rt.field(m.group(1))
            v = schema.first(rec, f["path"]) if f else None
            if v in (None, ""):
                return "its time" if m.group(2) else ""
            try:
                at = datetime.fromisoformat(str(v)[:19])
            except ValueError:
                at = None
            if m.group(2) == "time" and at:
                return at.strftime("%H:%M")
            if m.group(2) == "notice" and at:
                hours = (at - self.hub.engine.now()).total_seconds() / 3600
                if hours <= 0:
                    return "no notice (its time has passed)"
                n = int(hours)
                return "less than an hour's notice" if n < 1 else f"{n} hour's notice" if n == 1 else \
                    f"{n} hours' notice"
            return str(v)[:16].replace("T", " ")
        return self._CONFIRM.sub(fill, text)

    # ---------------------------------------------------------------------------- sub-records and their parent
    def family_panel(self, me, ref: str, *, skip=frozenset()) -> str:
        """The record a sub-record was made for (a link back), and whose move started its work. The sub-records made from
        this one are a list of the page (``started_from``). ``skip``: records the page lists already ("Linked here")."""
        hub = self.hub
        out = []
        parent = hub.engine.parent_record(ref)
        reach = self.reach_of(me)
        if parent and parent not in skip and hub.may(me, "view", parent, reach=reach):
            out.append(f'<p class="wp-parent"><span class="muted">Made for</span> {self._family_link(parent, me=me)}</p>')
        # the move of another record whose automation started the work walking this one (``workflow.start``,
        # ``record.create``): "Started by “Needs a call” on <the lab result>"; one from before moves were noted on
        # their spawns (or started by an action with no edge) says "Started from <the record>"
        runs = sorted(hub.db.runs.find({"record": ref}), key=lambda r: (str(r.get("created_at") or ""), r.get("n") or 0))
        # the latest of its runs that another record's move started: a run a trigger started (its triage), made in
        # the same moment, is not the one that says where the record came from
        by = next((b for b in (hub.engine.started_by(r) for r in reversed(runs)) if b), None)
        src = str((by or {}).get("ref") or "")
        if "/" in src and src != parent and src != ref and src not in skip and hub.may(me, "view", src, reach=reach):
            label = (by or {}).get("label")
            # a move named: "Started by “Needs a call” on <the record>"; no move known (the work was started from the
            # record by an action, not by a person or an agent): "Started from <the record>", never "by" a record
            lead = (f'<span class="muted">Started by</span> “{e(label)}” <span class="muted">on</span> ' if label
                    else '<span class="muted">Started from</span> ')
            out.append(f'<p class="wp-parent wp-started-by">{lead}{self._family_link(src, me=me)}</p>')
        return "".join(out)

    def started_from(self, me, ref: str, rt=None, skip=frozenset()) -> str:
        """The records made from this record, for the main column: its sub-records (``record.child``: a visit's
        referrals, prescriptions and lab orders) and every record a move of it started (``Hub.record_activity``: the
        lab result's follow-up call), once each. Each with its state and, in words, where its own work is (Done,
        Stopped, Stuck: <step> failed, or who holds it and when it is due), stuck, urgent and overdue first. One of a
        type the member may not read keeps its kind, its state and who holds it, but neither its title nor a link.
        ``skip``: records the page lists already (``back_sections``)."""
        hub, rows = self.hub, []
        viewer = Viewer(hub, me)
        kids, seen = [], set()
        for kid in hub.engine.children_of(ref):
            if kid["ref"] not in seen:
                seen.add(kid["ref"])
                kids.append(kid)
        for move in self.activity_of(me, ref):
            for r in move.get("ran") or []:
                for s in r.get("started") or []:
                    run = s.get("run")
                    if isinstance(run, str):
                        row = hub.db.runs.get(run) if run else None
                        run = {**row, "id": row.get("id") or row.get("_id") or run} if row else None
                    kref = str(s.get("ref") or (run or {}).get("record") or "")
                    if "/" in kref and kref != ref and kref not in seen and kref not in skip:
                        seen.add(kref)
                        kids.append({"ref": kref, "run": run})
        reach = self.reach_of(me)
        kids = [k for k in kids if not reach.keeps_from(k["ref"])]  # one out of their reach is not there for them
        for n, kid in enumerate(kids):
            rtype = kid["ref"].split("/", 1)[0]
            krt = hub.record_type(rtype)
            rec = hub.face_of(me, hub.records.read(*kid["ref"].split("/", 1)))  # a stub when out of their reach
            st = schema.first(rec, krt.lifecycle["path"]) if rec and krt and krt.lifecycle else None
            name = self._family_link(kid["ref"], rec) if hub.may_read(me, rtype) else \
                f'<span class="muted">{e(krt.label if krt else rtype)}</span>'
            run = kid["run"] or {}
            if run.get("status") not in (None, "running", "completed"):   # stopped, and maybe begun again since: its work is where that one is
                now = hub.db.runs.find_one({"record": kid["ref"], "workflow_id": run.get("workflow_id")}, sort=RUNS_NEWEST)
                run = {**now, "id": now["_id"]} if now else run
            work, rank = self._child_work(run, viewer, bool(st))
            rows.append((rank, n, self.held_row(name, work, self._state_loz(st, krt) if st else "")))
        if not rows:
            return ""
        what = schema.mid_sentence(rt.label) if rt is not None else "record"
        rows.sort(key=lambda r: r[:2])
        table = self.held_rows([r[2] for r in rows], ("Record", "Its work", "Status"))
        return self.held_list(f"Started from this {what}", len(rows), table, anchor="started-from", cls="started-from",
                              attrs=live_attrs(table, f"/records/{ref}/started-from"))

    def _child_work(self, run: dict, viewer, state_shown: bool = False, *, marks: bool = True) -> tuple[str, tuple]:
        """Where a sub-record's own work is, in words, and its rank in the list: stuck first, then urgent, then due
        soonest (overdue before due); one with no work of its own after those, finished last. A record whose state is
        shown beside it says nothing of its finished run: "Done" after "Won't do" would contradict the state. ``marks``: with the
        turning mark of what an agent or an automation has of it, for a part of a page that keeps itself current (``live_attrs``)."""
        if not run:
            return "", (3, "")
        if run.get("status") == "completed":
            return ("" if state_shown else '<span class="muted">Done</span>'), (4, "")
        if run.get("status") != "running":
            return '<span class="loz removed">Stopped</span>', (4, "")
        wf = viewer.workflow_of_run(run["id"])
        for sid, sst in (run.get("steps") or {}).items():
            if (sst or {}).get("state") == "failed":
                shown = wf is not None and viewer.step_state(wf, run, sid) is not None
                title = wf.step(sid).title if shown else "a step you may not see"
                return f'<span class="loz removed">Stuck: {e(title)} failed</span>', (0, "")
        live = [it for sst in (run.get("steps") or {}).values() if (sst or {}).get("item")
                for it in [self.hub.db.items.get(sst["item"])]
                if it and it.get("status") in ("open", "claimed", "held") and it.get("kind") != "notice"]
        if not live:
            job = next((sid for sid, sst in (run.get("steps") or {}).items()
                        if (sst or {}).get("state") in ("queued", "running")), None)
            if job is not None:  # a job a worker runs: it will go on by itself
                shown = wf is not None and viewer.step_state(wf, run, job) is not None
                title = wf.step(job).title if shown else "a step you may not see"
                state = run["steps"][job]["state"]
                return (agent_work_mark(state, words=f"{STEP_WORDS[state]}: {title}") if marks else
                        f'<span class="loz inprogress">Under way: {e(title)}</span>'), (2, "")
            return '<span class="muted">waiting</span>', (3, "")
        it = min(live, key=lambda i: (i.get("priority") != "urgent", i.get("due_at") or "~"))
        return self._holder(it, mark=marks and self.may_see_item(viewer.me, it, run)) + self._urgency(it), (1 if it.get("priority") == "urgent" else 2, it.get("due_at") or "~")

    def _family_link(self, ref: str, rec: dict | None = None, me: dict | None = None) -> str:
        """A link to a parent or sub-record this member was checked for already, named by its title (``me`` is asked when the
        record is read here)."""
        if me is not None and not self._told_of(me, ref):
            return ""  # one they may not open is not named, keyed or linked, whoever asks
        rec = rec if rec is not None else self.hub.face_of(me, self.hub.records.read(*ref.split("/", 1)))
        name = self.hub.short_title(rec) if rec else ref
        return f'{self.key_tag_of(rec, name)}<a href="{e(self.record_href(ref))}">{e(name)}</a>'

    def _holder(self, item: dict, mark: bool = True) -> str:
        """Who holds a piece of work, in words: the member who took it or it was given to, else its role; and the mark of what an
        agent has of it (``mark``: not for a step the reader may not see)."""
        if mark and (does := self.work_mark(item, only=("queued", "running"))):
            return does   # it says who
        does = self.work_mark(item) if mark else ""
        return self._held_by(item) + (f" {does}" if does else "")

    def _held_by(self, item: dict) -> str:
        who = item.get("claimed_by") or item.get("assignee")
        if who:
            return f"with {self.who(who)}"
        if item.get("role"):
            try:
                name = self.hub.role(item["role"]).get("name") or item["role"]
            except Exception:  # noqa: BLE001 - a role since removed
                name = item["role"]
            agent = self._agent_of_role(item["role"])
            return (f'<span class="muted">waiting for</span> {e(agent)}' if agent else
                    f'<span class="muted">waiting for someone in</span> {e(name)}')
        return '<span class="muted">unassigned</span>'

    def _role_name(self, role: str | None) -> str:
        if not role:
            return ""
        try:
            return self.hub.role(role).get("name") or role
        except Exception:  # noqa: BLE001 - a role since removed
            return role

    def comes_next(self, me, run: dict, wf, step) -> list[str]:
        """What comes after the step a run is at, in words: the ways on from where its record is, or the steps after this one."""
        viewer, ref = Viewer(self.hub, me), str(run.get("record") or "")
        rt = self.hub.record_type(ref.split("/", 1)[0]) if "/" in ref else None
        if (getattr(wf, "shape", None) or {}).get("states"):
            return self._ways_on(wf, run, rt, viewer)
        return self._next_steps(wf, run, {step.id}, rt, {s.id for s in wf.steps if viewer.step_state(wf, run, s.id) is not None})

    def _next_steps(self, wf, run: dict, now_ids: set, rt, visible: set) -> list[str]:
        """What comes next: the steps waiting on the ones open now, with the state each puts the record in."""
        out = []
        for s in wf.steps:
            if s.id not in visible or (run["steps"].get(s.id) or {}).get("state") not in (None, "pending") \
                    or not set(s.after) & now_ids:
                continue
            label = f" ({rt.state_label(s.state)})" if s.state and rt is not None and rt.lifecycle else ""
            who = f" · {self._role_name(s.role)}" if s.role else ""
            out.append(f"{s.title}{who}{label}")
        return out

    def _ways_on(self, wf, run: dict, rt, viewer: Viewer) -> list[str]:
        """Where a record walked by a workflow of states and edges can go from where it is now: each edge out, by
        its label and the state it leads to ("Disposition proposed, to Disposition"). None to a member who may not
        read what the workflow reads (which way it may go would say something of it)."""
        if not viewer.full(wf):
            return []
        at = run.get("at")
        ref = str(run.get("record") or "")
        if not at and rt is not None and rt.lifecycle and "/" in ref:
            rec = self.hub.face_of(viewer.me, self.hub.records.read(*ref.split("/", 1)))
            at = schema.first(rec, rt.lifecycle["path"]) if rec else None
        words = {x["id"]: x.get("label") or x["id"] for x in wf.shape.get("states") or []}
        out = []
        for x in wf.shape.get("edges") or []:
            if not at or x.get("from") != at:
                continue
            to = (rt.state_label(x["to"]) if rt is not None and rt.lifecycle and x["to"] in rt.states()
                  else words.get(x["to"], self.human(x["to"])))
            label = x.get("label") or to
            out.append(label if label.lower() == to.lower() else f"{label}, to {to}")
        return list(dict.fromkeys(out))

    # ------------------------------------------------------------------------------------------ the lifecycle
    def page_record_workflow(self, req, rtype, rid):
        """The record's workflow as a map, for the dialog: its states and the moves between them, the way this record
        came drawn over it (numbered, in order), where it is now, and the moves a person can make from here. Below
        the map, folded, every move in words and its workflow stage by stage."""
        me, hub = req["me"], self.hub
        from ..hub import Invalid
        rt = hub.record_type(rtype)
        if not rt or not rt.lifecycle:
            raise Invalid(f"{rtype} records have no lifecycle")
        ref = f"{rtype}/{rid}"
        from .. import keep
        rec = keep.framed_for(hub, me, hub.read_record(me, ref, stored=True))  # an agent: a kept-outside page's text framed
        rt = hub.type_for(rt, rec)  # the moves of the workflow this record follows
        st = schema.first(rec, rt.lifecycle["path"])
        url = f"/records/{e(rtype)}/{e(rid)}"
        journey = hub.record_journey(me, ref)
        been = [s for s in journey["stages"] if s["kind"] == "lifecycle"]
        came = (f' It has been through {len(been)} stages to get here; the way it came is numbered.'
                if len(been) > 1 else "")
        wf = hub.workflow_at(hub._own_workflow(rt), ref)
        outline, own = "", False
        if wf is not None and getattr(wf, "shape", None) and Viewer(hub, me).full(wf):
            taken = {m["edge"] for s in journey["stages"] for m in self._moves_of(s) if m.get("edge")}
            marks = {"visited": {s["state"] for s in journey["stages"]}, "current": st, "taken": taken}
            # a workflow whose stages are more than the lifecycle's statuses (a batch collecting, being reviewed, assigning) is what
            # this record moves by: the map is of its stages, not of the statuses; every state and way out is under it, folded
            own = any(x.get("id") not in rt.lifecycle["states"] for x in (wf.shape.get("states") or []))
            outline = (f'<details class="lc-moves"><summary>Its workflow, stage by stage</summary>'
                       f'{self._states_view(wf, marks, me)}</details>')
        stop = hub.stops_of(me, [rec]).get(ref)
        been = hub.states_been(me, rt, ref) or []
        if own:  # its statuses are only part of where it can be: the map is of the stages, as the strip has them
            life = self._map_html(self.stage_map(rt, wf, stop["at"] if stop else st, [x["state"] for x in been]))
        else:
            life = f'{self._lifecycle_drawing(rt, st, journey)}{self._lifecycle_table(rt, st)}'
        stages, here = self.workflow_stages(rt, st, stop["at"] if stop else None, [x["state"] for x in been])
        at = [x["id"] for x in stages].index(here) if here in [x["id"] for x in stages] else None
        now_word = next((x["label"] for x in stages if x["id"] == here), rt.state_label(st))  # the stage, as the strip says it
        stage_list = ('<ol class="wfs wfs-stages" aria-label="Its stages">' + "".join(
            self.stage_html(x, "now" if n == at else "past" if at is not None and n < at else "future") + "</li>"
            for n, x in enumerate(stages)) + "</ol>" + self._stages_table(stages, at, been, wf, rt)) if stages else ""
        body = (f'<div data-modal-body class="lc-modal"><h2>How {e(self._lower(rt.plural))} move</h2>'
                f'<p class="muted">{e(hub.title(rec))} is <b>{e(now_word)}</b>.{e(came)}</p>'
                f'{stage_list}{life + outline}'
                f'<div class="filters"><a class="btn secondary" href="{url}" data-modal-close>Close</a></div></div>')
        return self.layout(req, f"Workflow: {hub.title(rec)}", body,
                           crumbs=[("/records", "Records"), (f"/records/{rtype}", rt.plural), (url, hub.title(rec)),
                                   (None, "Workflow")])

    def _stages_table(self, stages: list[dict], at: int | None, been: list[dict], wf, rt) -> str:
        """What happened in each stage, one row each: when the record came to it, and what it went through there (each
        state that is more than on the way, with how many times when more than once). Nothing where its history is not told."""
        from .. import states as statesmod
        if at is None or not been:
            return ""
        shape = (getattr(wf, "shape", None) or {})
        own = {x["id"]: x.get("label") for x in shape.get("states") or []}
        rows = []
        for n, x in enumerate(stages):
            went = [b for b in been if b["state"] in x["states"]]
            count: dict = {}
            for b in went if n <= at else []:
                if own and statesmod.runs_itself(shape, b["state"]) and not (n == at and b["state"] == x["id"]):
                    continue
                count[b["state"]] = count.get(b["state"], 0) + 1
            did = ", ".join(e(own.get(s) or rt.state_label(s)) + (f" ({k} times)" if k > 1 else "") for s, k in count.items())
            first = next((b["at"] for b in went if b["at"]), None) if n <= at else None
            rows.append(f'<tr{" class=here" if n == at else ""}><td>{e(x["label"])}</td>'
                        f'<td>{"Done" if n < at else "Now" if n == at else "Not yet"}</td>'
                        f'<td>{self._at(first) if first else ""}</td><td>{did}</td></tr>')
        return ('<div class="tablewrap"><table class="wfs-table"><tr><th>Stage</th><th>Where it is</th><th>Came to it</th>'
                '<th>What it went through</th></tr>' + "".join(rows) + "</table></div>")

    @staticmethod
    def _moves_of(stage: dict) -> list[dict]:
        """A stage's moves and the ones that followed on from them, flat."""
        out, todo = [], list(stage.get("moves") or [])
        while todo:
            m = todo.pop(0)
            out.append(m)
            todo += m.get("then") or []
        return out

    def _lifecycle_table(self, rt, st) -> str:
        lc = rt.lifecycle
        rows = []
        for t in lc["transition"]:
            if t.get("entry"):
                continue  # where its workflow starts it: the map's Start, not a move out of every state
            frm = "any state" if "*" in t["from"] else ", ".join(rt.state_label(f) for f in t["from"])
            here = schema.leaves(rt.lifecycle, t, st) and t["by"] != "workflow"
            who = "only when its work is cancelled" if t.get("abandon") else \
                "only a workflow" if t["by"] == "workflow" else "anyone who may change it"
            rows.append(f'<tr{" class=here" if here and t["to"] != st else ""}><td>{e(frm)}</td>'
                        f'<td>{e(rt.state_label(t["to"]))}</td><td>{e(t["label"])}</td><td>{e(who)}</td></tr>')
        return ('<details class="lc-moves"><summary>Every move, in words</summary><div class="tablewrap"><table>'
                '<tr><th>From</th><th>To</th><th>Button</th><th>Who</th></tr>' + "".join(rows) + "</table></div></details>")

    MAP_START = "\x00start"  # the map's own node for where a record begins: no state has this name
    MAP_W, MAP_TITLE = 190, 24  # a state's card: its width in the map, and about how many letters a line takes

    def lifecycle_graph(self, rt) -> dict:
        """A type's states and moves as the map draws them: ``{"nodes", "edges": {(a, b): [move]}, "start": [state],
        "endings": [state], "any": {state: [move]}}``. The moves are the type's own and its workflow's edges
        (``catalog._with_workflow_moves``). Where its workflow starts a record is one Start node with a move to each
        such state, never a move from every state into them; a move from any state is kept apart (``any``): it is
        said on its target, not drawn from everywhere."""
        lc = rt.lifecycle
        states = list(lc["states"])
        edges: dict = {}
        begins: list = []
        anywhere: dict = {}
        for t in lc["transition"]:
            if t["to"] not in states:
                continue
            if t.get("entry"):
                if t["to"] not in begins:
                    begins.append(t["to"])
                continue
            if "*" in t["from"]:
                anywhere.setdefault(t["to"], []).append(t)
                continue
            for f in t["from"]:
                if f in states and f != t["to"]:
                    edges.setdefault((f, t["to"]), []).append(t)
        first = [s for s in [lc.get("initial"), *(lc.get("starts") or [])] if s in states]
        start = list(dict.fromkeys(begins or first))
        leaves = {a for a, _ in edges}
        endings = [s for s in states if s not in leaves and s not in start]
        return {"nodes": states, "edges": edges, "start": start, "endings": endings, "any": anywhere}

    def lifecycle_map(self, rt, st, journey: dict | None = None) -> dict:
        """The map, as the node graph's plain data (``window.NovaNodeGraph``): states as boxes, moves as wires, left
        to right from where a record starts to where it ends. Drawn over it, the way this record came (``journey``,
        from ``Hub.record_journey``): its moves numbered in order and named as History names them (of two moves
        between the same states, the one it made), the states it has not been in quiet, where it is now ringed. The
        moves a person can make from here are in the accent colour and named; moves only its workflow makes are
        dashed. Every other wire says what it is when pointed at. A way to an ending (cancelled, entered in error)
        that many states have is not a wire from each: the state says it, so the map keeps to the ways a record
        usually goes. What the colour or the line says, the box or the wire also says in words (``label``)."""
        g = self.lifecycle_graph(rt)
        states, edges, START = g["nodes"], dict(g["edges"]), self.MAP_START
        # the way it came: each change of state in order (a stop only its workflow keeps is no state of the map)
        been = [s for s in (journey or {}).get("stages") or [] if s["kind"] == "lifecycle" and s["state"] in states]
        walked = [s["state"] for s in been]
        if len(walked) > 1 and (walked[0], walked[1]) not in edges and walked[1] in g["start"]:
            walked, been = walked[1:], been[1:]  # made, then put where its workflow starts it: that is where it began
        route: dict = {}
        took: dict = {}  # each arrow it came along: the words of the moves it made there, as History has them
        for n, (a, b) in enumerate(zip(been, been[1:]), 1):
            if a["state"] != b["state"]:
                pair = (a["state"], b["state"])
                route.setdefault(pair, []).append(n)
                made = next((m["label"] for m in self._moves_of(a) if m.get("to") == b["state"] and m.get("label")),
                            None)
                if made and made not in took.setdefault(pair, []):
                    took[pair].append(made)
        visited = set(walked) or {st}
        entered = walked[0] if walked else None
        # a way to an ending that three or more states have is said on each state, not drawn (unless it was taken)
        into: dict = {}
        for (a, b) in edges:
            if b in g["endings"]:
                into.setdefault(b, []).append(a)
        crowded = {b for b, froms in into.items() if len(froms) >= 3}
        said: dict = {}  # state -> the endings it can also go to, in words
        drawn: dict = {}
        ways_on = {s: sum(1 for (a, _) in edges if a == s) for s in states}
        for (a, b), moves in edges.items():
            # ... but a state whose only way on is that ending keeps its arrow: the map still ends somewhere
            if b in crowded and (a, b) not in route and ways_on[a] > 1:
                said.setdefault(a, []).append(b)
            else:
                drawn[(a, b)] = moves
        for pair in route:  # a move it made that no arrow says (one from any state, a correction): drawn as made
            if pair not in drawn:
                drawn[pair] = list(g["any"].get(pair[1], [])) or edges.get(pair) or []
        # one arrow from Start: to where this record began (else where the type says a record begins); the other
        # states a record can start in say so when pointed at
        begin = entered or next(iter(g["start"]), None)
        pairs = ([(START, begin)] if begin else []) + list(drawn)
        joined = {x for pair in pairs for x in pair} | set(said) | set(g["any"]) | crowded | visited | {st}
        states = [s for s in states if s in joined]  # a value no move reaches or leaves is no part of the map
        own = self.hub._own_workflow(rt)
        shape = (getattr(own, "shape", None) or {}) if own else {}
        begin_label = (shape.get("start") or {}).get("label")
        runs_of = {x["id"]: len(x.get("steps") or []) for x in shape.get("edges") or []}
        key = lambda s: "start" if s == START else f"s:{s}"
        wrap = lambda words, lines: textwrap.wrap(words, self.MAP_TITLE, max_lines=lines, placeholder="…")
        nodes = [{"id": "start", "kind": "start", "w": 96, "h": 40, "pill": True, "title": "Start",
                  "label": "Start: where a record begins"}]
        for s in states:
            also = [rt.state_label(b) for b in said.get(s, [])]
            if s in g["any"] and (s not in visited or s == st):
                note = "from any state"
            elif also:
                note = "or: " + ", ".join(also)
            else:
                note = ""
            current, unseen = s == st, bool(journey) and s not in visited
            heading = wrap(rt.state_label(s), 2) or [s]
            lines = (wrap(note, 2) if note else []) + (["where it is now"] if current else [])
            words = [rt.state_label(s), "where it is now" if current else "", note,
                     "a record can start here" if s in g["start"] else "",
                     "not been there" if unseen else "been there" if journey and not current else ""]
            label = "; ".join(x for x in words if x)
            nodes.append({"id": key(s), "kind": "state", "w": self.MAP_W, "title": heading, "lines": lines,
                          "h": max(24, 15 * len(heading) + 8) + (15 * len(lines) + 9 if lines else 6),
                          "tone": self._state_tone(s, rt), "current": current, "dim": unseen and not current,
                          "label": label, "tip": label})
        wires = []
        for a, b in pairs:
            wire = {"id": f"w{len(wires)}", "from": key(a), "to": key(b)}
            wires.append(wire)
            if a == START:
                on = b == entered
                wire.update(trail=on, dim=bool(journey) and not on,
                            tip=f"A {self._lower(rt.label)} can start as {rt.state_label(b)}")
                if on and begin_label:
                    wire.update(text=begin_label, label=f"{begin_label}: where it began, as {rt.state_label(b)}")
                continue
            moves = drawn[(a, b)]
            auto = bool(moves) and all(t["by"] == "workflow" for t in moves)
            mine = a == st and any(t["by"] != "workflow" for t in moves) and b != st
            came = route.get((a, b))
            names = list(dict.fromkeys(t["label"] for t in moves if t.get("label"))) or ["Moved"]
            ran = sum(runs_of.get(t.get("edge"), 0) for t in moves)
            made = took.get((a, b))  # the moves it made here, not the first of the moves between the two
            runs = lambda n: f"running {n} automation{'s' if n != 1 else ''}"
            how = ("its workflow makes it" + (f", {runs(ran)}" if ran else "")) if auto else "made by hand"
            ends = f"{rt.state_label(a)} to {rt.state_label(b)}"
            wire.update(auto=auto, on=mine and not came, dim=bool(journey) and not came and not mine,
                        tip=f"{ends}: {'; '.join(names)} ({how})")
            if not came and not mine:
                continue
            if made:
                ran = sum(runs_of.get(t.get("edge"), 0) for t in moves if t.get("label") in made)
            text = "; ".join(made) if made else names[0]
            step = ""
            if came:
                nums = [str(n) for n in came]
                wire["num"] = ", ".join(nums)
                step = (f"step {nums[0]}" if len(nums) == 1 else
                        f"steps {', '.join(nums[:-1])} and {nums[-1]}") + " of the way it came"
            if ran:
                wire["count"] = ran
            wire.update(text=text, label=", ".join(x for x in (
                f"{text}: {ends}", step, "a move you can make from here" if mine else "",
                "only its workflow makes it" if auto else "", runs(ran) if ran else "") if x))
        went = f'; it went {", then ".join(rt.state_label(s) for s in walked)}' if len(walked) > 1 else ""
        label = (f'How {self._lower(rt.label)} records move: {", ".join(rt.state_label(s) for s in states)}{went}; '
                 f'now {rt.state_label(st)}')
        return {"nodes": nodes, "edges": wires, "label": label}

    def stage_map(self, rt, wf, here: str | None, been: list[str]) -> dict:
        """The map of a workflow whose stages are more than its record's statuses, as ``lifecycle_map`` gives one: a box
        for each stage as the strip has them (a phase, or a state with none), a wire for each way between two of them,
        and the way this record came (``been``) numbered. A state a record never waits in, and that is in no phase, is
        no box: the wire goes on through it. A way to an end three or more stages have is said on each of them."""
        from .. import states as statesmod
        shape = self._phased(rt, wf.shape) or wf.shape
        by_id = {x["id"]: x for x in shape["states"]}
        through = {s for s, x in by_id.items() if not x.get("phase") and s != here and statesmod.passes_through(wf, s)}
        group = lambda s: by_id[s].get("phase") or f"\x00{s}"  # noqa: E731 - a state by itself is never a phase's name
        groups: dict = {}
        for s in by_id:
            if s not in through:
                groups.setdefault(group(s), []).append(s)
        words = lambda s: by_id[s].get("label") or (rt.state_label(s) if s in rt.states() else schema.state_words(s))  # noqa: E731
        name = lambda g: words(g[1:]) if g.startswith("\x00") else g  # noqa: E731

        def ends_in(s: str, seen=()) -> list[str]:
            if s not in through:
                return [s]
            return [y for x in shape["edges"] if x.get("from") == s and s not in seen for y in ends_in(x["to"], (*seen, s))]
        pairs: dict = {}  # (stage, stage) -> the edges between them
        for x in shape["edges"]:
            if x.get("from") in by_id and x["from"] not in through:
                for to in (y for lands in (x.get("lands") or [x["to"]]) for y in ends_in(lands)):
                    if group(to) != group(x["from"]):
                        pairs.setdefault((group(x["from"]), group(to)), []).append(x)
        way = [s for s in been if s in by_id and s not in through]
        route, took = {}, {}
        steps = [(a, b) for a, b in zip(way, way[1:]) if group(a) != group(b)]
        for n, (a, b) in enumerate(steps, 1):
            pair = (group(a), group(b))
            route.setdefault(pair, []).append(n)
            pairs.setdefault(pair, [])
            made = next((x["label"] for x in pairs[pair] if x.get("from") == a and b in (x.get("lands") or [x["to"]]) and x.get("label")), None)
            if made and made not in took.setdefault(pair, []):
                took[pair].append(made)
        out_of = {a for a, _ in pairs}
        into: dict = {}
        for a, b in pairs:
            if b not in out_of:
                into.setdefault(b, []).append(a)
        said: dict = {}
        for a, b in list(pairs):
            if len(into.get(b, [])) >= 3 and (a, b) not in route and any(x == a and y != b for x, y in pairs):
                said.setdefault(a, []).append(b)
                del pairs[(a, b)]
        now = group(here) if here in by_id else None
        visited = {group(s) for s in way} | ({now} if now else set())
        first = group(way[0]) if way else group((ends_in(shape["start"]["to"]) or [shape["start"]["to"]])[0])
        ids = {g: f"g{n}" for n, g in enumerate(groups)}
        wrap = lambda text: textwrap.wrap(text, self.MAP_TITLE, max_lines=2, placeholder="…")  # noqa: E731
        nodes = [{"id": "start", "kind": "start", "w": 96, "h": 40, "pill": True, "title": "Start",
                  "label": "Start: where a record begins"}]
        joined = {x for pair in pairs for x in pair} | visited | {first}
        for g, of in groups.items():
            if g not in joined:
                continue
            current, note = g == now, "or: " + ", ".join(name(b) for b in said[g]) if g in said else ""
            heading = wrap(name(g)) or [name(g)]
            state = words(here) if current and words(here) != name(g) else ""
            lines = [*(wrap(state) if state else []), *(wrap(note) if note else []), *(["where it is now"] if current else [])]
            told = "; ".join(x for x in (name(g), state, note, "where it is now" if current else
                                         "been there" if g in visited else "not been there") if x)
            nodes.append({"id": ids[g], "kind": "state", "w": self.MAP_W, "title": heading, "lines": lines,
                          "h": max(24, 15 * len(heading) + 8) + (15 * len(lines) + 9 if lines else 6), "current": current,
                          "tone": self.TONE_CLASS.get(by_id[here if current else of[0]].get("tone") or "", "default"),
                          "dim": bool(way) and g not in visited, "label": told, "tip": told})
        begins = shape["start"].get("label")
        wires = [{"id": "w0", "from": "start", "to": ids[first], "trail": bool(way), "dim": False,
                  "tip": f"A {self._lower(rt.label)} starts in {name(first)}",
                  **({"text": begins, "label": f"{begins}: where it began, in {name(first)}"} if begins and way else {})}]
        for (a, b), moves in pairs.items():
            auto = bool(moves) and all(by_id[x["from"]].get("automated") for x in moves)
            mine = [x for x in moves if x["from"] == here and not by_id[here].get("automated")]
            came, ends = route.get((a, b)), f"{name(a)} to {name(b)}"
            names = list(dict.fromkeys(x["label"] for x in moves if x.get("label"))) or ["Moved"]
            wire = {"id": f"w{len(wires)}", "from": ids[a], "to": ids[b], "auto": auto, "on": bool(mine) and not came,
                    "dim": bool(way) and not came and not mine,
                    "tip": f"{ends}: {'; '.join(names)} ({'its workflow makes it' if auto else 'made by hand'})"}
            wires.append(wire)
            if came:
                nums = [str(n) for n in came]
                wire["num"] = ", ".join(nums)
            if came or mine:
                text = "; ".join(took.get((a, b)) or list(dict.fromkeys(x["label"] for x in mine if x.get("label"))) or names[:1])
                wire.update(text=text, label=", ".join(x for x in (
                    f"{text}: {ends}", f"step {wire['num']} of the way it came" if came else "",
                    "a way out of where it is" if mine else "", "only its workflow makes it" if auto else "") if x))
        label = (f"How {self._lower(rt.label)} records move: {', '.join(name(g) for g in groups if g in joined)}"
                 + (f"; now {name(now)}" if now else ""))
        return {"nodes": nodes, "edges": wires, "label": label}

    def _lifecycle_drawing(self, rt, st, journey: dict | None = None) -> str:
        """The map of a record's statuses (``lifecycle_map``), with its key."""
        return self._map_html(self.lifecycle_map(rt, st, journey))

    def _map_html(self, graph: dict) -> str:
        """A map (``lifecycle_map``, ``stage_map``) where the page's script draws it, with its key."""
        legend = ['<span class="lc-key cur"></span> where it is now']
        if any(w.get("num") for w in graph["edges"]):
            legend.append('<span class="lc-key came"></span> the way it came, in order')
        legend.append('<span class="lc-key here"></span> a move you can make from here')
        legend.append('<span class="lc-key auto"></span> only its workflow makes it')
        if any(w.get("count") for w in graph["edges"]):
            legend.append('<b class="n-mark">A 2</b> a move that runs 2 automations')
        if any(n.get("dim") for n in graph["nodes"]):
            legend.append('<span class="lc-key faint"></span> not been there')
        wide = len(graph["nodes"]) > 4  # a broad map asks its dialog for room
        return self.graph_html(graph, wide=wide) + f'<p class="lc-legend ng-key muted small">{" ".join(legend)}</p>'
