"""A record's work, on the record's own page: where it is, who holds it, and what can be done now.

Like an issue in a tracker, the record is the page people work on. Next to its title: its state, who holds the step it
is at, when that is due and, for a record walked more than once, which pass this is. Under the title, its work: a stuck
step (one that did not go through, nobody may take, or a wait), the moves the member may make now as buttons
(``Hub.transition_screen``; a move that asks for fields, needs something filled in, or is signed opens its transition
screen first) and, beside them, the other work that walks the record the member may start (``start_buttons``), the
buttons of the step it is at when that step is not itself one of the moves (a task with its own answer, a decision),
which the workflow strip carries with the step's title and words (a record type with no lifecycle has no strip: its
step keeps them in its own box), what that step is read with, the step's claim, give back and take over, and
cancelling the work. The moves the member may not make, each with why, are in a quiet disclosure. The steps
themselves are told in the History tab
(``Hub.record_timeline``); a run's own page is only for work about no record.

What a member may not see stays out (``visibility.Viewer``): a step whose data they may not read is not named, only
that the work is at a step kept from them and who holds it.
"""

from __future__ import annotations

import hashlib
import html
import re
import urllib.parse

from .. import doable
from .. import clock
from .. import schema
from .. import scratch as pad
from .. import shown as shownmod
from .. import visibility
from ..engine import notice_workflows
from ..visibility import Viewer
from .holder import SPIN, agent_work_mark, holder, live_attrs, names_an_agent, work_words
from .records_pages import REQ, keep_dates

e = html.escape


class RecordWork:
    # the notices that are one person's own, in their Your work: no work about the record they hang on, so not on its Work tab
    NOTICES = tuple(notice_workflows())

    # ------------------------------------------------------------------------------------------ where work lives
    def about_href(self, run) -> str:
        """The page of the record a piece of work is about, else, where there is none or whoever reads now may not open it, the run's own."""
        me = self.reader()
        ref = self.hub.ref_told(me, run.get("record"), self.reach_of(me) if me else None)
        return self.record_href(ref) if ref else f"/runs/{run['id']}"

    def run_href(self, run) -> str:
        """Where a piece of work is worked on: its record's page, on its Work tab, at that work expanded
        (``#work-<the work's item>``), else, for work about no record, the run's own page. A notice of a mention or of a
        change to a record someone follows is no work about the record, so that tab does not list it (``NOTICES``): it leads
        to the comment it was made in, else to the record. Where whoever reads now may not open the record, the run's own page. ``run``: a run, or
        its id."""
        if isinstance(run, str):
            row = self.hub.db.runs.get(run) if run else None
            if not row:
                return f"/runs/{run}"
            run = {**row, "id": row.get("id") or row.get("_id") or run}
        me = self.reader()
        ref = self.hub.ref_told(me, run.get("record"), self.reach_of(me) if me else None)
        if ref and "/" in str(ref):
            if run.get("version") == 0 and run.get("workflow_id") in self.NOTICES:
                row = self.hub.db.mentions.get((run.get("ctx") or {}).get("mention") or "") or {}
                at = str(row.get("anchor") or "")
                return self.record_href(ref) + (f"#{at}" if at.startswith("c-") else "")
            return f"{self.record_href(ref)}?tab=work#work-{run.get('item') or run['id']}"
        return f"/runs/{run['id']}"

    def work_rows(self, req, me, ref: str, runs: list[dict], *, alone: bool = False) -> str:
        """The Work tab: each piece of work about the record, a row that opens (``<details id="work-<its item>">``, which
        an address ending ``#work-<item>`` opens: every link to work lands here): its status and when it began, then,
        for work still going, where it is now, who holds it and when it is due, who is told when it is late, what comes next,
        and, for whoever it is waiting on, the way to do it (the open work at the top of the page). What an agent kept in its
        scratchpad while it did a step of it is there to read once the work has gone on from that step (``_pad_open``). Work about
        another record says so and opens that
        record's Work tab. What the member may not see of a step is said, not shown. Work an agent has is marked, and while it is
        the rows keep themselves current (``page_record_work_rows``): ``alone``, for a page opened before, whose top may not have
        the way to do a step, so that the row opens the page anew."""
        hub, eng = self.hub, self.hub.engine
        rows, pads = [], pad.held(hub, [r["item"] for r in runs if r.get("item") and r.get("record") == ref])
        for r in runs:
            key = r.get("item") or r["id"]
            title = e(hub.run_title(me, r))
            own = r.get("record") == ref
            item = hub.db.items.get(r["item"]) if r.get("item") else None
            item = item and eng.wait_given(me, {**item, "id": item.get("id") or item.get("_id")})
            body, step, mark = [], None, ""
            if r["status"] == "running" and item and item.get("status") in ("open", "claimed", "held", "waiting"):
                try:
                    wf = hub.workflow_of(r)[0]
                    step = wf.step(item["step_id"]) if item.get("step_id") else None
                except Exception:  # noqa: BLE001 - a workflow that cannot be read says no step
                    step = None
                if item["status"] == "waiting":
                    if step is None or self.may_see_item(me, item, r):  # (a step the member may not see is not named)
                        said = str(item.get("waiting") or "waiting for the workflow to go on")
                        body.append(f'<p>{e(said[:1].upper() + said[1:])}</p>')
                    else:
                        body.append('<p><span class="muted">Waiting at a step you may not see.</span></p>')
                elif step is not None and self.may_see_item(me, item, r):
                    mark = self.work_mark(item)   # on the row itself, which is folded
                    body.append(f'<p><span class="muted">Now:</span> <b>{e(step.title)}</b> <span class="muted">·</span> '
                                f'{self.holder_html(item)}{self._urgency(item)}</p>')
                    if step.escalate_to:
                        body.append(f'<p class="muted">Late: {e(self._role_name(step.escalate_to))} is told.</p>')
                    if ahead := self.comes_next(me, r, wf, step):
                        body.append(f'<p><span class="muted">Next:</span> {e("; ".join(ahead))}</p>')
                    if item["kind"] in ("task", "gate") and eng.eligibility(me, item)[0]:
                        body.append(f'<p><a class="btn primary" href="{e(self.record_href(ref))}">Show what is yours to do</a></p>' if alone else
                                    '<p><a class="btn primary" href="#work">Do it: it is at the top of this page</a></p>')
                else:
                    body.append('<p><span class="muted">Now:</span> a step you may not see</p>')
            if not own and r.get("record"):
                body.append(f'<p><a href="{e(self.run_href(r))}">Open it on its own record</a></p>')
            elif own:
                body.append('<p class="muted">Each step is told in <a href="?tab=history#tabs">History</a>.</p>')
            if own and item and item["id"] in pads and not self._pad_open(item, step):
                body.append(self._scratch_html(me, item, None))
            body.append(f'<p class="muted small">Walked by <a href="/workflows/{e(r["workflow_id"])}">'
                        f'{e(self._workflow_title(r))}</a>, started {self._at(r["created_at"])}.</p>')
            rows.append(f'<details class="work-row" id="work-{e(key)}" data-key="work-{e(key)}"><summary><b>{title}</b> '
                        f'{self._loz(self.RUN_STATUS, "failed" if r.get("failed") else r["status"])}{mark and f" {mark}"} <span class="muted small">started '
                        f'{self._at(r["created_at"])}</span></summary><div class="work-body">{"".join(body)}</div>'
                        f'</details>')
        said = "".join(rows)
        return f'<div class="work-rows" id="work-rows"{live_attrs(said, f"/records/{ref}/work-rows")}>{said}</div>'

    def _workflow_title(self, run: dict) -> str:
        try:
            return self.hub.workflow_of(run)[0].title
        except Exception:  # noqa: BLE001 - a workflow since removed: its id
            return str(run["workflow_id"])

    def own_runs(self, me, ref: str) -> list[tuple[dict, object]]:
        """The running work walking this record (its ``record``), each with the workflow the member sees it by."""
        return [(run, wf) for run, wf in self.open_runs(me, ref) if run.get("record") == ref]

    def stop_loz(self, run: dict, wf, rt, st=None) -> str | None:
        """The lozenge of the stop a record's own workflow keeps where the record's state field has no value for it
        (a decision stop where a person reads an agent's draft): where the run is, as the record's page says the
        record is, after the record's status ``st`` when it is given (``Draft · Peer review``: the status is never
        hidden by the stop). None when the run is at a state of the record (its own state field says it) or at none."""
        at = run.get("at")
        if not at or rt is None or not rt.lifecycle or wf.id not in self.hub.own_workflows(rt) or at in rt.states():
            return None
        here = next((x for x in wf.shape["states"] if x["id"] == at), None)
        if here is None:
            return None
        tone = self.TONE_CLASS.get(here.get("tone") or "", "default")
        words = here.get("label") or at
        status = rt.status_label(st) if st is not None and st in rt.states() else None
        return f'<span class="loz {tone}">{e(schema.stage_words(status, words))}</span>'

    def ended_loz(self, run: dict, wf, rt, st) -> str | None:
        """The lozenge of the stop a record's own workflow ended at, when that stop is no state of the record (an
        outcome its work wrote down: Accepted) and the record is still in the state the edge into it left
        (``Released · Accepted``, ``states.resting_stops``), as ``stop_loz`` says a stop. None for work that
        did not complete there, or a record moved on since."""
        from ..states import resting_stops
        at = run.get("at")
        if run.get("status") != "completed" or not at or st is None or rt is None or not rt.lifecycle:
            return None
        if resting_stops(wf.shape or {}, rt.states()).get(at) != st:
            return None
        return self.stop_loz(run, wf, rt, st)

    def _older_version(self, me, run: dict, wf) -> str:
        """For a policy owner, a note under the work that is on an older version of its workflow than the one in force,
        with the button that moves it there (``Hub.move_run_to_version_in_force``: matched by state id, refused in
        words when the record's state is not one the version in force has). Else nothing."""
        hub = self.hub
        if run.get("status") != "running" or not hub.is_policy_owner(me) or me.get("kind") != "person":
            return ""
        try:
            now = hub.workflow(run["workflow_id"])[1]["version"]
        except Exception:  # noqa: BLE001 - none in force: nothing to move it to
            return ""
        if now == run["version"]:
            return ""
        return (f'<div class="flash warning older-version" role="status"><p>This work is on version {run["version"]} of '
                f'{e(wf.title)}; version {now} is in force. It finishes on the version it began on, unless you move it.</p>'
                f'<form method="post" action="/runs/{e(run["id"])}/move-to-version-in-force" class="inline">'
                f'<input type="hidden" name="_back" value="{{back}}">'
                f'<label>Why{REQ} <input name="reason" required></label> <button class="secondary">'
                f'Move it to version {now}</button></form></div>')

    def _ended_stop(self, me, ref: str, rt, st) -> tuple[str, str] | None:
        """``ended_loz`` of the record's newest work of its own workflows, when that work is done (none runs now), and
        the id of the stop it ended at."""
        rec = self.hub.records.read(*ref.split("/", 1))
        stop = self.hub.stops_of(me, [rec]).get(ref) if rec else None
        if stop is None or not stop["ended"]:
            return None
        loz = self.ended_loz(stop["run"], stop["wf"], self.hub.type_for(rt, rec), st)
        return (loz, stop["at"]) if loz else None

    def stop_lozenges(self, me, recs) -> dict[str, str]:
        """The stop lozenge (``stop_loz``) of each of ``recs`` whose own workflow's run waits at a stop that is not one
        of its states, or ended at an outcome that is none (``ended_loz``), by reference, as the record's page says it,
        for the rows of a tree, a list or the records linked to one: where each stands is ``Hub.stops_of``, the one
        reading every place that says it takes, so none says a stop another has left."""
        out: dict[str, str] = {}
        ended: set[str] = set()
        recs = list(recs)
        by_ref = {f"{r.get('resourceType')}/{r.get('id')}": r for r in recs}
        for ref, stop in self.hub.stops_of(me, recs).items():
            rec = by_ref.get(ref) or {}
            rt = self.hub.type_for(self.hub.record_type(ref.split("/", 1)[0]), rec)
            loz = (self.ended_loz if stop["ended"] else self.stop_loz)(stop["run"], stop["wf"], rt, stop["status"])
            if loz:
                out[ref] = loz
                if stop["ended"]:
                    ended.add(ref)
        # a record being revised while a version of it is in use is where it is in use, as its page says (the same
        # order the boards keep: an outcome its work ended at first, then the state in force, then a stop it waits at)
        for ref, state in self.hub.in_force_states(recs).items():
            if ref not in ended:
                out[ref] = self._state_loz(state, self.hub.record_type(ref.split("/", 1)[0]))
                if self.hub.sees_draft(me, ref):  # who is shown the draft is told there is one
                    out[ref] += ' <span class="muted">being revised</span>'
        return out

    def _has_outside_stop(self, rt) -> bool:
        """Whether one of the type's own workflows has a state that is not a state of the type (a stop only the run keeps)."""
        return self.hub.has_stops(rt)

    # ------------------------------------------------------------------------------------------ the header
    def record_work(self, req, ref: str, rt, rec: dict | None, st, url: str, *, editing: bool = False
                    ) -> tuple[str, str]:
        """(the status line beside the title, the open work under it), as HTML: the open work is a section only when
        it asks something of the member (a step of theirs to do, a refusal to read, work that is stuck), else an
        empty anchor. ``req["_work"]``, after a refused step or move sent from this page: ``{"iid", "kept",
        "error"}``. The rest of what this page used to hold in one box is in ``record_work_parts``."""
        parts = self.record_work_parts(req, ref, rt, rec, st, url, editing=editing)
        return parts["head"], parts["alerts"] + parts["open"]

    @staticmethod
    def _wait_says(what: str, settled: bool = False) -> str:
        """The engine's words for a wait as a sentence: a step named "Wait for the parts" reads "Waiting for the parts.", and
        two of them "Waiting for the parts; waiting for the form." ``settled``: it holds nothing back, so its name alone."""
        parts = [re.sub(r"^waiting: Wait\b", "waiting", x) for x in what.split("; ")]
        said = what.split(": ", 1)[1] if settled and what.startswith("waiting: ") else "; ".join(parts)
        return said[:1].upper() + said[1:] + ("" if said[-1:] in ".!?" else ".")

    def _waits_for(self, item: dict, where: str, visible: bool, me: dict | None = None, work: dict | None = None) -> str:
        """The one sentence under the workflow strip on what the record waits for and who, with the due date, each said once:
        "Waiting for Priya: <b>Attach the month's export</b>, due 2026-12-12 14:00." and to Priya (``me``) "Yours: ...". Red is
        kept for what is late or urgent. ``where``: the step, as its title or "a step you may not see". ``work``
        (``Hub.agent_work_state``): while an agent has it or it is in its queue, the turning mark says who; that no worker runs, or that an
        agent passed it to people, is said after it."""
        h, said = holder(item), ""
        name = self.member_name(work["agent"]) or work["agent"] if work else ""
        if me is not None and h["member"] == me.get("id"):
            lead = "Yours"
        elif work and work["state"] in ("queued", "running"):
            lead = agent_work_mark(work["state"], name)
        else:
            who = self.holder_html(item)
            agent = bool(h["member"]) and (self.hub.db.members.get(h["member"]) or {}).get("kind") == "agent"
            lead = (f'<span class="muted">Waiting for{" the" if agent else ""}</span> {who}'   # "the review agent"
                    if h["member"] else who)  # a role's already says it
        due = item.get("due_at")
        when = (f', due {keep_dates(clock.shown(due, self.hub.engine.zone()))}'
                if due and item.get("status") in ("open", "claimed", "held") else "")
        marks = "".join(f" {x}" for x in re.findall(r'<span class="badge (?:urgent|overdue)".*?</span>', self._urgency(item)))
        if work and work["state"] in ("no-worker", "passed", "failed"):
            words = work_words(work["state"], name, work["why"]).removeprefix("Waiting: ")
            said = " " + agent_work_mark(work["state"], words=f"{words[:1].upper()}{words[1:]}{'' if words[-1:] in '.!?…' else '.'}")
        return f'{lead}: {where}{when}.{said}{marks}'

    def _agent_did(self, me, ref: str) -> str:
        """What is said of a record nothing is waited for on, whose last work ended with an agent's step: who did it, and what."""
        run = next(iter(self.hub.engine.runs(record=ref, limit=1, work=True)), None)
        item = self.hub.db.items.get(run["item"]) if run and run.get("status") == "completed" and run.get("item") else None
        if not item or not self.may_see_item(me, item, run):
            return ""
        mark = self.work_mark(item, only=("done",))
        title = item.get("step_title") or item.get("title") or ""
        return f'<p class="wfs-did">{mark}: <b>{e(title)}</b>.</p>' if mark else ""

    def _package_work(self, me, ref: str, rec: dict | None, rt) -> str:
        """What is said on a record of a package an agent is working on as a whole (filling it, reading it): which package, who and
        what ("" when there is none, or none the reader may see)."""
        hub = self.hub
        pkg = hub.package_of(rec, rt) if rec and rt is not None else None
        if pkg is None or not hub.may_read(me, pkg.rt.id) or self.reach_of(me).keeps_from(pkg.ref):
            return ""
        for run in hub.db.runs.find({"record": pkg.ref, "status": "running"}, sort=[("created_at", 1), ("n", 1)]):
            for item in hub.db.items.find({"run_id": run["id"], "kind": {"$in": ["task", "gate"]}, "status": {"$in": ["open", "claimed"]}},
                                          sort=[("n", 1)]):
                work = hub.agent_work_state(item) if self.may_see_item(me, item, run) else None
                if work and work["state"] in ("queued", "running", "no-worker"):
                    name = hub.key_of(pkg.ref) or hub.short_title(hub.records.read(*pkg.ref.split("/", 1)))
                    return (f'<span class="muted">All of</span> <a href="{e(self.record_href(pkg.ref))}">{e(name)}</a>: '
                            f'{self.work_mark(item)}: <b>{e(item.get("step_title") or item.get("title") or "")}</b>.')
        return ""


    def record_work_parts(self, req, ref: str, rt, rec: dict | None, st, url: str, *, editing: bool = False,
                          in_force: str | None = None, beside: str = "") -> dict:
        """What a record's work says, in the pieces the page places apart: ``head`` (what is said of it under the
        title); ``open`` (the open work: what asks something of the member, in a section with the ``work`` anchor);
        ``act`` (on a record with a workflow strip, the open step the member may do: ``{"title", "about",
        "buttons": [(the state it leads to or None, its button)], "leads": the states its ways lead to}``, which the strip carries; ``acts`` is every such step, for a person who holds
        more than one on the record, and ``act`` the first of them); ``screen``
        (``Hub.transition_screen``, for the moves the workflow strip draws); ``quiet`` (the moves and cancels the
        member may not make, each with why, as list items); ``starts`` (the work that walks the record
        they may start, as buttons); ``ends`` (cancelling the work, as buttons); ``recap`` (what the latest move ran,
        for the History tab); ``stop`` (the lozenge of a stop only the run keeps, where the record's status has not
        caught up with it, or None: the strip rings it as the badge says it), ``moves`` and ``later`` (``move_buttons_by_state``), ``states`` (the words of its state), ``set_aside``
        (the buttons that set the record aside or drop a revision, ``drop_offer``, for the header's "…" menu), ``been``, ``stages`` and ``here`` (where it was, its
        workflow's stages and the one it is at), ``aside`` (for a type whose lifecycle only puts a
        record aside, ``RecordType.only_aside``: that move's button, when they may make it) and ``stop_at`` (the id of that stop, or of the
        state its work ended at); ``now`` (what the workflow strip says under its stages: the one sentence on what the
        record waits for and who, with its due date, and the rest of where it is: a pass, other work about it); ``at`` (what the rest of the page goes by); ``alerts``
        (what is wrong or was refused: a stuck step, a refused move, an older version, which the page shows above the
        content, while ``open`` (the step to do) goes under it). ``head`` is what is said under the title: what it came from; no status: the status is only in the strip (a record
        with no lifecycle has no strip: its flag and its work are here). ``hand``: the ways to hand its open work on, for the "…" menu. ``req["_work"]``, after a refused step or move sent from this page: ``{"iid", "kept",
        "error"}``."""
        me, hub, eng = req["me"], self.hub, self.hub.engine
        viewer = Viewer(hub, me)
        back = f"{url}#work"
        again = req.get("_work") or {}
        # a record being revised says it is in force (``in_force``: the state in use) with the draft named beside it
        status: list[str] = [x for x in (self._state_loz(in_force or st, rt),) if x] if rt is not None and rt.lifecycle and st is not None else []
        in_force_loz = status[0] if status and in_force else None  # the revision in force, beside the draft being written
        if status and beside:
            status.append(f'<span class="rs-item">{e(beside)}</span>')
        waits: list[str] = []  # what the record waits for and who (the strip's sentence), one for each piece of work
        given_up: list[str] = []  # the mark of each piece an agent gave to people, for a strip put into a page without that piece's card
        told: list[str] = [str(((rec or {}).get("meta") or {}).get("versionId", ""))]  # what the page around the strip goes by
        hand: list[dict] = []  # the ways to hand on the open steps (``hand_on_ways``): in the header's "…" menu
        meta: list[str] = []  # beside the title: what it came from
        if rt is not None and not rt.stages and rec:  # no lifecycle: its flag, when that is a choice, says its state
            status += [x for x in (self._flag_loz(rt, rec),) if x]
        stuck: list[str] = []  # what is wrong with the work: told whoever is looking
        context: list[str] = []  # what a step of theirs is read with: told only beside that step
        steps: list[str] = []
        pieces: list[str] = []  # the work done in pieces: as sub-tasks, or side by side
        scratch: list[str] = []  # the scratchpads of the open steps an agent wrote in
        theirs = False  # a step here is theirs to do: its buttons may be up in the strip, with no box of its own
        quiet: list[str] = []
        ends: list[str] = []
        screen = (hub.transition_screen(me, ref) if rt is not None and rt.lifecycle and not editing
                  else {"may": [], "may_not": []})
        by_move = {m["to"] for m in screen["may"] if m.get("does")}
        in_strip = rt is not None and bool(rt.stages) and not editing  # the workflow strip carries the step's buttons
        acts: list[dict] = []  # the open steps the member may do, for the strip, one for each piece of work: its title, words and
        # buttons (see ``workflow_strip``). A person may hold two on one record (the draft's own, and a fill-in of it): none hides the other
        stopped = None  # the lozenge of a stop only the run keeps: the strip rings it as the badge says it (``stop_loz``)
        stopped_at = None  # and the stop's id
        gone = hub.workflow_retired(rt.workflow["id"]) if rt is not None and rt.workflow else None
        if gone:  # its own workflow was retired: no work of it starts or goes on for this record
            stuck.append(f'<div class="flash warning" role="status"><p>Its workflow, {e(gone["title"])}, was retired '
                         f'on {self._at(gone["at"])} by {self.who(gone["by"])}: '
                         f'nothing of it starts or goes on for this {e(self._lower(rt.label))} now.</p></div>')
        for run, wf in self.own_runs(me, ref):
            here = next((x for x in wf.shape["states"] if x["id"] == run.get("at")), None)
            asks = shownmod.is_shown(run)   # a screen an automation asks for: one thing to do, said by its own name, and no place of the record's
            if asks:
                pass
            elif here and rt is not None and wf.id not in hub.own_workflows(rt):
                # work about the record, not its own (a triage, a draft of notes): where it is stays apart from the
                # record's status, which only the type's own workflow says
                status.append(f'<span class="rs-item" title="{e(wf.title)}"><span class="muted">{e(wf.title)}:</span> '
                              f'<b>{e(here.get("label") or run["at"])}</b></span>')
            elif here and status and rt.lifecycle and (stop := self.stop_loz(run, wf, rt, st)):  # a stop only the run keeps
                status[0] = stopped = stop
                stopped_at = run.get("at")
            old_version = self._older_version(me, run, wf)
            if old_version:
                stuck.append(old_version.replace("{back}", e(back)))
            for sid, sst in (run.get("steps") or {}).items():
                if (sst or {}).get("again") and sst.get("state") != "done" and viewer.step_state(wf, run, sid) is not None:
                    stuck.append(f'<div class="flash error" role="alert"><p>{e(viewer.again_words(wf, run, sid))}.</p></div>')   # (``Engine._ask_again``)
                if (sst or {}).get("state") != "failed" or sst.get("failed_over"):
                    continue  # failed with the record sent on without it (on_fail): not stuck, and not retried
                shown = viewer.step_state(wf, run, sid) is not None
                title = wf.step(sid).title if shown else ""
                said = (viewer.run_withheld(run) or str(viewer.step_error(wf, run, sid) or "")) if shown else ""
                retry = ""
                if shown and hub.is_policy_owner(me):
                    lacks = eng.missing_for_move(run, sid)  # the move was stopped for want of a value: ask for it here
                    if lacks:
                        # each as the record's own form shows it (a table, a choice, a reference, a yes or no), and sent
                        # back under its own name for ``post_retry`` to read as that form is
                        seed = {"resourceType": rt.id, **(rec or {})} if rt is not None else (rec or {})
                        ask = "".join(self._input({**f, "required": True}, seed, me) for f in lacks) \
                            + f'<input type="hidden" name="_fields" value="{e(",".join(f["name"] for f in lacks))}">'
                        retry = (f'<form method="post" action="/runs/{e(run["id"])}/steps/{e(sid)}/retry" '
                                 f'class="inline"><input type="hidden" name="_back" value="{e(back)}">'
                                 f'<input type="hidden" name="reason" value="a missing value was filled in">'
                                 f'{ask}<button>Fill it in and try again</button></form>')
                    else:
                        retry = (f'<form method="post" action="/runs/{e(run["id"])}/steps/{e(sid)}/retry" class="inline">'
                                 f'<input type="hidden" name="_back" value="{e(back)}">'
                                 f'<label>What was fixed{REQ} <input name="reason" required></label> '
                                 f'<button>{doable.title("work.retry")}</button></form>')
                elif shown:
                    retry = '<span class="muted">A policy owner has been told and can try it again.</span>'
                stuck.append(f'<div class="flash error stuck" role="alert"><p><b>Stuck: '
                             + (f"“{e(title)}” did not go through" if shown else "a step you may not see did not go "
                                                                               "through")
                             + "</b>" + (f' <span class="muted">{e(said[:200])}</span>' if said else "")
                             + (self._moved_words(run, wf, wf.step(sid).on_edge)
                                if shown and getattr(wf.step(sid), "on_edge", None) else "") + "</p>"
                             + retry + "</div>")
            item = hub.db.items.get(run["item"]) if run.get("item") else None
            if item:
                item = hub.engine.item_given(me, {**item, "id": item.get("id") or item.get("_id")})
            live = item and item.get("status") in ("open", "claimed", "held", "waiting")
            step = None
            if live and item.get("step_id"):
                try:
                    step = wf.step(item["step_id"])
                except KeyError:
                    step = None
            visible = bool(live and step and self.may_see_item(me, item, run))
            named = (item["title"] if asks else step.title) if visible else ""   # (its step is named the same for every screen)
            if live and item["status"] == "waiting":
                wait = self._open_wait(run, wf)
                # the engine's words: "waiting: <a wait step>", "waiting until <when>", "waiting on 2 of 3"
                what = item.get("waiting") or "waiting for the workflow to go on"
                # a wait where the work on the record is finished (in force) holds nothing back: it says where the record is
                at = getattr(step, "at_state", None) if step else None
                settled = bool(at) and rt is not None and rt.is_terminal(at)
                said = e(self._wait_says(what, settled))
                job = next((x["state"] for x in (run.get("steps") or {}).values() if (x or {}).get("state") in ("queued", "running")), None)
                if job and (visible or not step):  # an automation's work: it goes on by itself
                    said = agent_work_mark(job, words=html.unescape(said))
                waits.append(said if visible or not step else
                             '<span class="muted">Waiting at a step you may not see.</span>')
                if visible:
                    stuck.append(self._wait_records_html(me, run, wait))
            elif live:
                where = (f"<b>{e(named)}</b>" if visible else
                         '<span class="muted">a step you may not see</span>')
                may_do = eng.eligibility(me, item)[0] if visible else False
                work = hub.agent_work_state(item) if visible else None
                told.append(f'{item["id"]}.{item.get("step_id")}.{int(may_do)}.{int(bool(item.get("persons_only")))}')  # (passed to people: with why)
                # (whoever may do what an agent passed up reads why on its card, ``_passed_up_html``)
                on_card = bool(may_do and work and work["state"] in ("passed", "failed"))
                given_up += [f"{where}: {self.work_mark(item)}"] if on_card else []
                says = self._waits_for(item, where, visible, me, None if on_card else work)
                if (visible and not may_do and item["status"] == "open" and item["kind"] in ("task", "gate") and not holder(item)["member"]
                        and hub.takes_work(me, step, item["role"])):   # it waits for a group of theirs: why not for them
                    bars = "; ".join(eng.bars(me, item))
                    says += f' {e(bars[:1].upper() + bars[1:])}.' if bars else ""
                waits.append(says)
                stuck.append(self._blocked_html(item))
                if visible and item.get("note", "").startswith("Note from "):  # the Note on the move that gave it
                    context.append(f'<div class="card hand-note" role="note">{e(item["note"])}</div>')
                if visible:
                    context.append(self._passed_up_html(me, item))  # an agent gave it up: what it said, and what to do
                if visible:
                    # how the time before ended (which time it is, the status above says)
                    context.append(self._pass_strip(me, run, lead=False))
                if visible and item["kind"] in ("task", "gate"):
                    done_by_move = step.state and step.state in by_move
                    mine = again if again.get("iid") == item["id"] else {}
                    form = ""
                    theirs = theirs or bool(may_do)
                    if in_strip and may_do and done_by_move:  # the move is the step: its words go up with its title
                        acts.append({"title": step.title, "about": step.instructions, "ways": [], "own": True})
                    if not done_by_move and may_do:
                        err = mine.get("error")
                        refused = (f'<div class="flash error" role="alert">'
                                   f'{self.refusal_html(err, "That did not go through: ")}{self.waits_html(getattr(err, "gate", None))}'
                                   f'<p>Nothing was saved. What you typed is kept below.</p></div>' if err else "")
                        if not in_strip:  # no strip to carry the buttons: they lead the step, in its own box
                            form = refused + self._work_form(me, item, item["id"], step, mine.get("kept"), back=back,
                                                             on_record=True)
                        else:
                            w = self._work_parts(me, item, item["id"], step, mine.get("kept"), back=back,
                                                 on_record=True)
                            form = refused + "".join(w["up"]) + w["head"] + w["tail"]
                            if w["buttons"] is not None:  # the buttons and the step's words go up into the strip
                                own = wf.id in hub.own_workflows(rt)
                                # a way on whose own move the record's checks refuse now (a document with no file is not
                                # sent for review) is in the strip greyed, with why. Only this edge's move is asked (``Hub.edge_move_refusals``): a refusal of another move
                                # to the same state (a person's by hand, or only the workflow's) never hides it
                                stopped_by = (hub.edge_move_refusals(
                                    me, rt, ref, {self._outcome_state(wf, step, b["outcome"]) for b in w["buttons"]})
                                    if own else {})
                                shut = [(b, stopped_by[to]) for b in w["buttons"]
                                        if (to := self._outcome_state(wf, step, b["outcome"])) in stopped_by]
                                # one a gate keeps shut for now is greyed the same way; one that is never the reader's is said once, in words
                                shut = [(b, b["shut"]) for b in w["buttons"] if b.get("shut")] + [(b, x) for b, x in shut if not b.get("shut")]
                                drawn = {b["outcome"] for b in w["buttons"]}
                                if asks:   # its button opens the screen: that saves it
                                    w["buttons"] = [{**b, "label": "Fill it in"} for b in w["buttons"]]
                                acts.append({"title": named, "own": own,  # own: it walks the record's own status (its moves are the record's)
                                       "about": w["about"],
                                       "shut": [(b["label"], why) for b, why in shut],  # in sight, greyed, each with why
                                       "not_yours": [words for o, words, no in w["gates"] if o not in drawn or no is None],   # (None: asked when taken)
                                       "leads": {self._outcome_state(wf, step, o) for o in [b["outcome"] for b in w["buttons"]] + [o for o, *_ in w["gates"]]}
                                       if own else set(),  # every state a way of the step leads to, offered or refused here
                                       "ways": [(self._outcome_state(wf, step, b["outcome"]) if own else None, b)
                                                for b in w["buttons"] if all(b is not x for x, _ in shut)]})
                    hand += self.hand_on_ways(me, item, back)
                    claim = self._claim_html(me, item, back, hint=False)
                    if in_strip:  # beside the sentence on who it waits for
                        waits[-1] += f" {claim}" if claim else ""
                    verbs = ("" if in_strip else claim) + self._ask_again_html(me, item, back)
                    if form or verbs:
                        steps.append('<div class="rw-step">' + ("" if in_strip else f'<h3>{e(step.title)}</h3>')
                                     + (f'<div class="rw-verbs">{verbs}</div>' if verbs else "") + form + "</div>")
                elif visible and item["kind"] == "hold":
                    steps.append(f'<p><a class="btn secondary" href="/items/{e(item["id"])}">Open the approval</a></p>')
                if visible and self._pad_open(item, step) and (panel := self._scratch_html(me, item, step)):
                    scratch.append(panel)  # what the agent has written so far, read only, with how far it is: in the Details tab
            if item and (subs := self._subtasks_html(me, run, wf, viewer, again, back)):
                pieces.append(subs)  # work done as sub-tasks: every one planned, and how far each is
            if item and (kids := self._child_work_html(me, run, wf, item, again, back)):
                pieces.append(kids)  # work side by side (or once per person): each piece, who holds it, its button
            # the work as a whole: cancelling it, or why not
            if run["status"] == "running":
                why = eng.cancel_refusal(me, run)
                if why:
                    quiet.append(f"<li><b>Cancel “{e(wf.title)}”</b>: {e(why)}</li>")
                else:
                    ends.append(f'<details class="cancel-work"><summary class="btn subtle">Cancel '
                                f'“{e(wf.title)}”…</summary><form method="post" '
                                f'action="/runs/{e(run["id"])}/cancel" class="inline">'
                                f'<input type="hidden" name="_back" value="{e(back)}"><label>Why it is cancelled{REQ} '
                                f'<input name="reason" required></label> <button class="danger">{doable.title("work.cancel")}'
                                f'</button></form></details>')
        if stopped is None and status and rt is not None and rt.lifecycle and self._has_outside_stop(rt):
            if (ended := self._ended_stop(me, ref, rt, st)):  # its work ended at an outcome the status does not take
                status[0] = stopped = ended[0]
                stopped_at = ended[1]
        # the ways and moves that set the record aside are in the header's "…" menu, not in the strip
        lc = rt.lifecycle if rt is not None else None
        set_aside = [self.work_button_html({**b, "kind": "danger-subtle"}) for a in acts for to, b in a["ways"] if to in (lc or {}).get("gone", ())]
        for a in acts:
            a["ways"] = [(to, b) for to, b in a["ways"] if to not in (lc or {}).get("gone", ())]
        # one filled button at most: that of the step that walks the record, else that of the first other step with one
        filled = [b for a in sorted(acts, key=lambda a: not a.get("own")) for _, b in a["ways"] if b["kind"] == "primary"]
        for b in filled[1:]:
            b["kind"] = "secondary"
        for a in acts:
            a["offered"] = [b["outcome"] for _, b in a["ways"] if a.get("own") and b["outcome"]]
            a["buttons"] = [(to, self.work_button_html(b)) for to, b in a.pop("ways")]
        act = acts[0] if acts else None  # the first of them: what a page with one step reads (``parts["act"]``)
        reached = {to for a in acts for to, _ in a["buttons"] if to} | {to for a in acts for to in a.get("leads", ())}  # the states the steps' ways lead to
        aside = ""  # a record that goes through no stages has no strip: the move that puts it aside is a button of its own
        if rt is not None and rt.only_aside and rec and not editing:
            aside = "".join(f'<a class="btn danger-subtle" href="{url}/delete" data-modal>{e(m["label"])}…</a>'   # its dialog asks why
                            for m in screen["may"] if m["to"] in rt.lifecycle["gone"])
            if hub.package_of(rec, rt) is None:   # nothing holds it: it has nowhere to be taken out of, and why is not said on every page
                screen = {**screen, "may_not": []}
        for m in screen["may_not"]:  # a refusal that leads with what cannot be done is said as the dialog says it
            if m["to"] in reached:  # the step's own way makes that move (its button, or its own refusal in the strip): this one would contradict it
                continue
            quiet.append(f"<li>{e(m['why'])}</li>" if m["why"].startswith("Can't ")
                         else f"<li><b>{e(m['label'])}</b>: {e(m['why'])}</li>")
        drop, no_drop = self.drop_offer(me, rt, ref) if rt is not None and rec and not editing else ("", "")
        back, no_back = self.take_back_offer(me, ref) if rt is not None and rec and not editing else ("", "")
        quiet += [x for x in (no_drop, no_back) if x]
        moved_err = again.get("error") if not again.get("iid") else None
        for f in (rt.references if rt is not None and rec else []):  # a link that reads back (``back``): where it
            to = schema.ref_of(schema.first(rec, f["path"])) if f.get("back") else None  # came from, by its title
            seen = self._seen(me, to) if to and "/" in to and to != ref and self._may_read(me, to.split("/")[0]) \
                else None
            if seen:
                meta.append(f'<span class="rs-item rs-back"><span class="muted">{e(f["label"])}</span> '
                            f'{self._family_link(to, seen)}</span>')
        # the status is the strip's alone (the stage it rings, a sentence under it); a record with no strip keeps it here
        strip_says = rt is not None and bool(rt.stages)
        whole = self._package_work(me, ref, rec, rt) if not editing else ""
        head_items = meta if strip_says else [*status, *[f'<span class="rs-item">{w}</span>' for w in waits],
                                              *([f'<span class="rs-item">{whole}</span>'] if whole else []), *meta]
        at = hashlib.sha256("|".join(told).encode()).hexdigest()[:12]  # when it changes, the rest of the page has gone stale
        head = "".join(head_items)
        if head:
            live = f' id="strip" data-version="{at}"{live_attrs(head, f"/records/{ref}/strip?at={at}")}' if not strip_says else ""
            head = f'<div class="rec-status"{live}>{head}</div>'
        now, (version_waits, to_approve) = "", self.module_waits(me, ref) if self.hub.module_at(ref) else self.definition_waits(me, ref)
        if strip_says:  # under the strip's stages: what it waits for and who, then the rest of where it is
            now = "".join(f'<p class="wfs-waits">{w}</p>' for w in waits) + (f'<p class="wfs-package">{whole}</p>' if whole else "")
            if not waits and rec and not editing:
                now += self._agent_did(me, ref)
            if version_waits:
                now += f'<p class="wfs-waits">{version_waits}</p>'
            also = ([f'<span class="rs-item"><span class="muted">In force:</span> {in_force_loz}</span>']
                    if in_force_loz else []) + status[1:]
            if also:  # beside the stage: the revision in force, the draft beside it, a pass, other work about the record
                sep = '<span class="wfs-sep muted" aria-hidden="true"> · </span>'  # text readers and copy-paste read two things
                now += f'<p class="wfs-also small">{sep.join(also)}</p>'
            now += self.under_note(me, rt, rec) if rec and not editing else ""
        # what is wrong or was refused (the page shows it above the content) and the step of the member's own with what
        # it is read with (under the content); a pass strip or a note alone asks nothing of them
        alerts = [p for p in stuck if p]
        if moved_err is not None:
            alerts.insert(0, f'<div class="flash error" role="alert">{self.refusal_html(moved_err)}</div>')
        parts = []
        if pieces:  # they keep themselves current: an agent does one after another
            done = "".join(pieces)
            steps.append(f'<div id="pieces"{live_attrs(done, f"/records/{ref}/pieces")}>{done}</div>')
        if steps or theirs or hand:  # given to them and not yet taken, it is still theirs, as is work they may hand on: the Note it came with is read with it
            parts += [p for p in context if p]
        parts += steps
        recap = ""
        if rt is not None:  # what the latest move set going, from work of any status (a closed one's open follow-up)
            recap = self._activity_html(me, ref, url)
        # the work that walks it that the member may start (filling a template into a new document)
        starts = (self.start_buttons(me, ref.partition("/")[0], ref, walks=True, kind="secondary")
                  if rt is not None and rec is not None and not editing else "")
        body = (f'<section id="work" class="rec-work" aria-label="Open work">{"".join(parts)}</section>'
                if parts else '<span id="work"></span>')
        been = hub.states_been(me, rt, ref) if in_strip else None
        stages, here = self.workflow_stages(rt, st, stopped_at, [x["state"] for x in been or []]) if in_strip else ([], None)
        moves, later, put_aside = self.move_buttons_by_state(
            rt, rec, st, url, screen["may"], here=here, filled=bool(filled),
            offered=[x for a in acts for x in a["offered"]]) if in_strip else ({}, "", [])
        for m in screen["may_not"] if in_strip else ():
            if m.get("alone"):   # the rule of two people is all that keeps it from them: its dialog asks for their reason
                moves[m["to"]] = [f'<a class="btn secondary" href="{url}/move?to={e(urllib.parse.quote(m["to"]))}" data-modal>{e(m["label"])} alone…</a>']
        # the words the page says its state in, so that its title does not (``unsaid``)
        states = [html.unescape(x) for h in [*status[:1], *([stopped] if stopped else [])] for x in re.findall(r">([^<>]+)<", h)]
        return {"head": head, "states": states, "now": now, "alerts": "".join(alerts), "open": body, "been": been, "stages": stages, "here": here,
                "moves": moves, "later": later, "set_aside": "".join(dict.fromkeys([back, *set_aside, *put_aside, drop])), "act": act, "acts": acts, "screen": screen,
                "quiet": quiet, "at": at, "pieces": steps[-1] if pieces else "", "starts": starts, "ends": "".join(ends), "recap": recap, "stop": stopped,
                "asks": theirs or to_approve or any("<button" in x or 'class="btn' in x for x in steps),  # something here is theirs to do
                "stop_at": stopped_at, "waits": waits, "given_up": given_up, "aside": aside, "hand": hand, "scratch": "".join(scratch)}

    def _child_work_html(self, me, run: dict, wf, item: dict, again: dict, back: str) -> str:
        """The run's work done side by side with other work (or once per person): one line for each piece in the
        item's wave, with its step, who holds it, how far it is, and, for whoever may do it, its button here. A piece
        the member may not see is said as one they may not see. Empty when the item has no child work."""
        hub, eng = self.hub, self.hub.engine
        wave = [str(i) for i in item.get("wave") or []]
        if not wave:
            return ""
        rows = {str(r.get("id") or r.get("_id")): r for r in hub.db.items.find({"_id": {"$in": wave}})}
        said = {"open": "to do", "claimed": "being done", "held": "held for approval", "waiting": "waiting",
                "done": "done", "cancelled": "cancelled"}
        lines = []
        for iid in wave:
            kid = rows.get(iid)
            if kid is None:
                continue
            kid = {**kid, "id": iid}
            try:
                cstep = wf.step(kid["step_id"])
            except KeyError:
                cstep = None
            if cstep is not None and cstep.subtasks:
                continue   # listed with the sub-tasks planned and done (``_subtasks_html``)
            if cstep is None or not self.may_see_item(me, kid, run):
                lines.append('<li class="rw-kid"><span class="muted">A piece of work you may not see</span></li>')
                continue
            live = kid.get("status") in ("open", "claimed", "held")
            do = self._child_do(me, kid, cstep, again, back) if live else ""
            lines.append(f'<li class="rw-kid"><b>{e(cstep.title)}</b> <span class="muted">·</span> '
                         f'{self.holder_html(kid, mark=bool(live))} <span class="muted">·</span> '
                         f'<span class="rw-kid-state">{e(said.get(kid.get("status"), str(kid.get("status") or "")))}</span>'
                         f'{self._urgency(kid) if live else ""}{do}</li>')
        if not lines:
            return ""
        return (f'<div class="rw-step rw-kids"><h3>Work going on side by side</h3>'
                f'<ul class="plain">{"".join(lines)}</ul></div>')

    def _child_do(self, me, kid: dict, step, again: dict, back: str) -> str:
        """What the member may do to an open child item, on the record's page: its button, and its item's own actions. Empty when it
        is not theirs to do."""
        if kid.get("kind") not in ("task", "gate") or not self.hub.engine.eligibility(me, kid)[0]:
            return ""
        mine = again if again.get("iid") == kid["id"] else {}
        err = mine.get("error")
        refused = (f'<div class="flash error" role="alert">{self.refusal_html(err, "That did not go through: ")}{self.waits_html(getattr(err, "gate", None))}'
                   f'<p>Nothing was saved. What you typed is kept below.</p></div>' if err else "")
        w = self._work_parts(me, kid, kid["id"], step, mine.get("kept"), back=back, on_record=True)
        for b in w["buttons"] or []:  # a piece among others: the page's filled button is the strip's
            b["kind"] = "secondary" if b["kind"] == "primary" else b["kind"]
        return (refused + "".join(w["up"]) + (f'<span class="rw-moves" role="group">'
                                              f'{"".join(self.work_button_html(b) for b in w["buttons"])}</span>'
                                              if w["buttons"] else "") + self.gates_html(w["gates"]) + w["head"] + w["tail"]
                + self._item_actions(me, kid, back=back, folded=True))

    SUBTASK = {"planned": ("Planned", ""), "in-progress": ("In progress", "prog"), "done": ("Done", "done"), "failed": ("Failed", "removed")}

    def _subtasks_html(self, me, run: dict, wf, viewer, again: dict, back: str) -> str:
        """The work of the record's state that is done as sub-tasks: each one planned, in progress, done or failed, in order, with
        who has or did it and, for whoever may do the open one, its button. Nothing once all are done (the History tells them) and
        nothing of work the member may not see. Why one failed is in the Stuck box, with the way to try it again."""
        out = []
        for step in wf.steps:
            subs = self.hub.engine.subtasks(run, step) if step.subtasks else []
            if all(s["state"] == "done" for s in subs) or not viewer.step_visible(wf, step.id)[0]:
                continue
            rows = []
            for s in subs:
                kid = self.hub.db.items.get(s["item"]) if s["item"] else None
                kid = {**kid, "id": s["item"]} if kid and self.may_see_item(me, kid, run) else None
                live = kid and kid.get("status") in ("open", "claimed", "held")
                rows.append(f'<li class="rw-kid"><b>{e(s["title"])}</b> {self._loz(self.SUBTASK, s["state"])}'
                            + (f' {self.holder_html(kid, mark=bool(live))}' if kid else "") + (self._urgency(kid) if live else "")
                            + (self._child_do(me, kid, step, again, back) if live else "") + "</li>")
            done = sum(s["state"] == "done" for s in subs)
            out.append(f'<div class="rw-step rw-kids rw-subtasks"><h3>{e(step.title)} <span class="muted">{done} of {len(subs)} done</span></h3>'
                       f'<ul class="plain">{"".join(rows)}</ul></div>')
        return "".join(out)

    # ------------------------------------------------------------------------------- an agent's scratchpad
    SCRATCH_NOTE = ("An agent wrote this while it worked, after reading words written outside the organization: read it, "
                    "check it before you rely on it, and know that no person has. You can read it here, not change it.")

    @staticmethod
    def _pad_open(item: dict, step) -> bool:
        """Whether the step a piece of work is at now keeps a scratchpad: it is then on the record's Details tab, and once the work has
        gone on (or ended) under that work on the Work tab. In one place at a time."""
        return bool(step) and step.scratch is not None and item["kind"] == "task" and item.get("status") in ("open", "claimed", "held")

    def _scratch_html(self, me, item: dict, step) -> str:
        """The scratchpad of the item's step, read only: how far it is ("4 of 30 sections written") and each section with its
        parts, the words as the agent wrote them (never as markup, and no ``@`` names anyone), under a note that says what they
        are. Nothing for a step that keeps none (None: no step) and an item that holds none, and nothing for whom the item is not
        shown to (``Engine.scratchpad`` asks again)."""
        from ..hub import Denied, NotFound
        try:
            view = self.hub.engine.scratchpad(me, item["id"])
        except (Denied, NotFound):
            return ""
        if not view["count"] and (step is None or step.scratch is None):
            return ""
        bar = (f'<progress max="{view["expected"]}" value="{min(view["count"], view["expected"])}"></progress>'
               if view.get("expected") else "")
        out = []
        for sec in view["sections"]:
            parts = "".join(
                f'<p class="muted small">{e(p["name"])} ({p["size"]:,} characters)</p>'
                f'<div class="scratch-text">{e(p["text"]).replace(chr(10), "<br>")}</div>' for p in sec["parts"])
            out.append(f'<div class="scratch-sec"><h4>{e(sec["name"])}</h4>{parts}</div>')
        at = ' id="scratchpad"' if step is not None else ""   # one on the Details tab; the Work tab has one for each piece of work
        return (f'<details class="rw-step rw-scratch"{at}><summary><b>Scratchpad</b> '
                f'<span class="muted">{bar}{e(view["words"])}</span></summary>'
                f'<p class="muted c-outside">{e(self.SCRATCH_NOTE)}</p>'
                + ("".join(out) if out else '<p class="muted">Nothing is written yet.</p>') + '</details>')

    # ------------------------------------------------------------------------------- a draft from outside words
    @staticmethod
    def outside_words(mark: dict, by: str | None = None, *, said: bool = False) -> str:
        """What is said of a draft an agent wrote from words the organization did not write (``Engine._outside_marked``):
        who wrote it, from what, and, on the task, that it is to be read before it is decided on. ``said``: of work that is finished (History), where only that is told."""
        web = (mark or {}).get("kind") == "web"
        what = "the web" if web else "text written outside the organization"
        who = ("An agent" if not by else by if names_an_agent(by) else f"{by}, an agent,")
        if web and mark.get("without"):   # the step can be done without the web, and was (``internet_optional``)
            return (f"Written by {by or 'an agent'} without the web: internet access was off." if said else
                    f"{who} wrote this draft without the web: internet access was off on this server. No person has checked it. "
                    f"Read it before you decide.")
        if said and web and mark.get("read") is False:
            return f"Written by {by or 'an agent'}, which could read the web and read nothing there."
        if said:
            return f"Written by {by or 'an agent'} after reading {what}."
        # only a draft made after reading the web has pages (sources) to open
        return (f"{who} wrote this draft after reading {what}. No person has checked it. Read it "
                + ("and open its sources " if web else "") + "before you decide.")

    def outside_callout(self, entries: dict) -> str:
        """A callout above what a step reads when an entry of it is such a draft: one for each, plain text."""
        out = []
        for val in (entries or {}).values():
            mark = val.get("outside") if isinstance(val, dict) else None
            if isinstance(mark, dict):
                by = str(val.get("by_name") or val.get("by") or "") or None
                out.append(f'<div class="flash info outside-draft" role="note"><p>{e(self.outside_words(mark, by))}'
                           f'</p></div>')
        return "".join(out)

    # ------------------------------------------------------------------------------- what a move set going
    MESSAGE_WORDS = {"queued": "waiting to be sent", "sending": "being sent", "sent": "sent",
                     "delivered": "delivered", "failed": "not delivered", "refused": "refused, not delivered",
                     "held": "held, not sent", "dropped": "dropped, not sent"}
    MESSAGE_BAD = ("failed", "refused", "held", "dropped")
    RECENT = 600  # seconds: a settled move this recent still shows its list open

    def activity_of(self, me, ref: str) -> list[dict]:
        """``Hub.record_activity``, read once a request: the block, History and "Started from" all ask for it."""
        cache = getattr(self._local, "activity", None)
        if cache is None:
            return self.hub.record_activity(me, ref)
        key = (me.get("id"), ref)
        if key not in cache:
            cache[key] = self.hub.record_activity(me, ref)
        return cache[key]

    def activity_url(self, ref: str) -> str:
        """Where the block alone is fetched from: the record's flat address (a part's too), never a run's."""
        return f"/records/{ref}/activity"

    def _activity_html(self, me, ref: str, url: str) -> str:
        """The block in the work section: what the latest move (a person's, with the moves that followed on from it
        by themselves) ran and started, each in words with its outcome, from ``Hub.record_activity``. A move the hub
        made by itself, when a wait ended later (``set_off``), heads a block of its own, credited to the automation,
        with what set it off (``_set_off_html``), though it ran nothing. Empty when the record has no such move or the
        move ran nothing. ``url``: the record page's address, already escaped. While
        anything is still going on, the section carries ``data-live`` (the script fetches it again) and a Refresh
        link; ``data-at`` is the record's version and its work's last change, so the script can tell a page that
        has moved on from one whose follow-ups only changed."""
        from .records_pages import ran_summary  # History's words for the same list
        hub = self.hub
        moves = self.activity_of(me, ref)
        if not moves:
            return ""
        first = max((i for i, m in enumerate(moves) if m.get("after_person")), default=len(moves) - 1)
        cascade = moves[first:]
        lead = cascade[0]
        if not any(m.get("ran") for m in cascade) and not lead.get("set_off"):
            return ""  # (a move the hub made by itself is told though it ran nothing: it is how the record got here)
        settled = all(m.get("settled") for m in cascade)
        ran = [r for m in cascade for r in m.get("ran") or []]
        when = (f'{self.who(lead["who"])} ' if lead.get("who") else "") + (self._at(lead["at"]) if lead.get("at")
                                                                           else "")
        recent = False
        if lead.get("at") or cascade[-1].get("at"):
            from datetime import datetime, timezone
            try:
                at = datetime.fromisoformat(str(cascade[-1].get("at") or lead["at"]).replace("Z", "+00:00"))
                if at.tzinfo is None:
                    at = at.replace(tzinfo=timezone.utc)
                recent = (clock.real() - at).total_seconds() < self.RECENT
            except ValueError:
                recent = False
        body = [self._set_off_html(me, lead["set_off"], ref) if lead.get("set_off") else "",
                self._ran_list_html(me, lead.get("ran") or [])]
        for m in cascade[1:]:
            if not m.get("ran"):
                continue  # a move that ran nothing (the next pass entering where it began): nothing to say
            body.append(f'<h4 class="ra-then">{"Then, “" + e(m["label"]) + "”" if m.get("label") else "Then"}</h4>'
                        + self._ran_list_html(me, m.get("ran") or []))
        live = ""
        if not settled and any(r.get("state") == "failed" for r in ran):  # said plainly: what ran stays done, it stays put
            rt0 = hub.record_type(ref.split("/", 1)[0])
            rec0 = hub.records.read(*ref.split("/", 1))
            at0 = schema.first(rec0, rt0.lifecycle["path"]) if rec0 is not None and rt0 is not None and rt0.lifecycle else None
            failed = [m for m in cascade if any(r.get("state") == "failed" for r in m.get("ran") or [])]
            run0 = hub.db.runs.find_one({"_id": failed[-1].get("run")}) if failed else None   # where the record is, asked
            there = bool(run0) and at0 is not None and hub.engine.stands_at(run0) == failed[-1].get("to")
            said = "The record is " if there else "The record did not move"
            where = (f"{e(schema.mid_sentence(rt0.state_label(at0)))}" if there else
                     f": it is still {e(schema.mid_sentence(rt0.state_label(at0)))}" if at0 else "")
            body.append(f'<p class="ra-why bad">{said}{where}. What already ran stays done; the rest waits until what failed '
                        "is put right.</p>")
        if not settled:
            live = (f'<p class="ra-live"><span class="muted small">Some of this is still going on.</span> '
                    f'<a href="{url}#activity">Refresh</a></p>')
        rec = hub.face_of(me, hub.records.read(*ref.split("/", 1))) or {}
        runs = list(hub.db.runs.find({"record": ref}))
        changed = max((str(r.get("updated_at") or r.get("created_at") or "") for r in runs), default="")
        at_attr = f'{((rec.get("meta") or {}).get("versionId", ""))}|{changed}'
        data_live = f' data-live="{e(self.activity_url(ref))}"' if not settled else ""
        if any(r.get("state") in ("queued", "running") for r in ran):
            data_live += " data-busy"  # a job in the queue or under way: the script asks again sooner
        # still going, or a message it sent refused or not delivered: open, so the outcome is seen; just done, open
        # too, but work about the record, not its own (a draft, a triage), folds to its one line once it is done
        rt = hub.record_type(ref.split("/", 1)[0])
        lead_run = hub.db.runs.get(lead["run"]) if lead.get("run") else None
        helper = bool(rt is not None and lead_run and lead_run.get("workflow_id") not in hub.own_workflows(rt))
        opened = " open" if not settled or (recent and not helper) \
            or any(r.get("message") in self.MESSAGE_BAD for r in ran) else ""
        summary = ran_summary(ran)
        if lead.get("set_off"):
            summary = "Moved on by itself" + (f", {summary}" if ran else "")
        return (f'<section id="activity" class="rw-activity" aria-labelledby="rw-activity-h" data-at="{e(at_attr)}"'
                f'{data_live}><details class="ra-fold"{opened}><summary><h3 id="rw-activity-h" class="ra-h">'
                + ("After “" + e(lead["label"]) + "”" if lead.get("label") else "After its last move") + '</h3>'   # (which way it took is not everyone's to know)
                + (f' <span class="muted small ra-when">{when}</span>' if when else "")
                + f' <span class="muted small ra-sum">{e(summary)}</span></summary>'
                + "".join(body) + live + "</details></section>")

    def _set_off_html(self, me, so: dict, own: str) -> str:
        """What set off a move the hub made by itself (``ActivityMixin._set_off``), in one sentence: the wait that
        was over, in its own words, and what ended it: its time came, or ran out; or a record changed (a link, "it"
        for ``own``, the record itself, or its kind for a member who may not read it), how, and who changed it, or
        whose work did: the work on another record (``via``, a link), else the workflow whose run did, by its title
        (``workflow``: "… was over when it was changed by “Follow-up dates that have come”."), each only as far as
        the member may see it."""
        wait = f"“{e(so['wait'])}”" if so.get("wait") else "A wait you may not see"
        if so.get("timed_out"):
            return f'<p class="ra-why">{wait} ran out of time.</p>'
        how = ""
        if so.get("time"):
            how = "its time came"
        elif so.get("ref"):
            ref = so["ref"]
            rt = self.hub.record_type(ref.split("/", 1)[0])
            label = rt.label if rt else "record"
            kind = label if label[:2].isupper() else label[:1].lower() + label[1:]  # an initialism keeps its capitals
            rec = self.hub.face_of(me, self.hub.records.read(*ref.split("/", 1))) if so.get("readable") and rt else None
            if ref == own:
                name = "it"
            elif rec:
                name = self._family_link(ref, rec)
            else:  # one they may not read is named by its kind alone, and one since gone
                name = (f'<span class="muted">{"an" if kind[:1].lower() in "aeiou" else "a"} {e(kind)}'
                        f'{"" if so.get("readable") else " you may not open"}</span>')
            did = {"transitioned": "moved", "updated": "was changed", "created": "was made",
                   "signed": "was signed"}.get(str(so.get("change") or ""), "was changed")
            if so.get("to"):
                did += f" to {e(rt.state_label(so['to']) if rt and rt.lifecycle else so['to'])}"
            how = f"{name} {did}"
            via = self.hub.face_of(me, self.hub.records.read(*so["via"].split("/", 1))) \
                if so.get("via") and not so.get("by") else None
            if so.get("by"):
                how += f", by {self.who(so['by'])}"
            elif via:
                how += f" by the work on {self._family_link(so['via'], via)}"
            elif so.get("workflow"):
                how += f" by “{e(so['workflow'])}”"
        return f'<p class="ra-why">{wait} was over' + (f" when {how}" if how else "") + ".</p>"

    def _moved_words(self, run: dict, wf, edge_id: str) -> str:
        """What a failed step of a way out says of the record: that it did not move, or where it is."""
        left = self.hub.engine.left_for(run, wf, edge_id)
        return f' <span class="muted">{e(f"The record is in “{left}”." if left else "The record did not move.")}</span>'

    def _ran_list_html(self, me, ran: list[dict]) -> str:
        """What one move ran, one line per automation: its title and, in words, what it did (its own words, ``said``,
        else done), did not go through (with what went wrong) or waiting on the one that did not; a message's own
        status (waiting to be sent, sent, not delivered); and under it each record it started or made, as it is now:
        its state and where its own work is (Done, Stopped, Stuck, or who holds it and when it is due). One the member
        may not read keeps its kind, state and holder but neither its title nor a link. Automations kept from the
        member fold to one line. Shared by the work section's block and the History tab."""
        hub, viewer = self.hub, Viewer(self.hub, me)
        failed = next((r for r in ran if r.get("state") == "failed"), None) \
            or next((r for r in ran if r.get("state") in ("running", "queued")), None)
        blocker = ("a step you may not see" if failed is None or failed.get("hidden")
                   else f"“{failed.get('title') or ''}”")
        lines, hidden = [], 0
        for r in ran:
            if r.get("hidden"):
                hidden += 1
                continue
            state = r.get("state")
            title = e(r.get("title") or "")
            if state == "failed":
                said = '<span class="ra-mark" aria-hidden="true">✕</span> <span class="ra-word bad">did not go through</span>'
                if r.get("error"):
                    said += f' <span class="muted small">{e(str(r["error"])[:200])}</span>'
            elif state == "held":
                said = (f'<span class="ra-mark" aria-hidden="true">…</span> '
                        f'<span class="ra-word">waiting on {e(blocker)}</span>')
            elif state == "queued":
                said = f'<span class="ra-mark">{SPIN.strip()}</span> <span class="ra-word going">in the queue</span>'
            elif state == "running":
                said = (f'<span class="ra-mark">{SPIN.strip()}</span> <span class="ra-word going">under way</span>'
                        + (f' <span class="muted small">since {self._at(r["since"])}</span>' if r.get("since") else ""))
            elif r.get("message"):
                word = e(self.MESSAGE_WORDS.get(r["message"], r["message"]))
                bad = r["message"] in self.MESSAGE_BAD
                mark = "✕" if bad else "✓" if r["message"] in ("sent", "delivered") else "…"
                if r.get("message_id") is not None and self._may_open_outbox(me):  # the message itself, in the outbox
                    oid = e(str(r["message_id"]))
                    word = f'<a href="/outbox?msg={oid}#msg-{oid}">{word}</a>'
                said = (f'<span class="ra-mark" aria-hidden="true">{mark}</span> '
                        f'<span class="ra-word{" bad" if bad else ""}">{word}</span>')
                if r.get("message_why") and bad:
                    said += f' <span class="muted small">{e(str(r["message_why"])[:200])}</span>'
            else:  # done: in the automation's own words when it gives any
                words = self._said_html(me, str(r["said"])) if r.get("said") else "done"
                said = f'<span class="ra-mark" aria-hidden="true">✓</span> <span class="ra-word">{words}</span>'
                if r.get("ms") is not None:  # a job that ran by itself: how long it took
                    took = f'{r["ms"] / 1000:.1f} s' if r["ms"] >= 1000 else "under a second"
                    said += f' <span class="muted small">in {e(took)}</span>'
            for t in r.get("retried") or []:
                said += (f' <span class="muted small ra-retried">tried again by '
                         f'{e((t.get("by") or {}).get("name") or "someone")}'
                         + (f': {e(str(t["reason"])[:120])}' if t.get("reason") else "") + "</span>")
            kids = "".join(self._started_html(me, s, viewer) for s in r.get("started") or [])
            lines.append(f'<li class="ra-{e(str(state or ""))}"><b>{title}</b>: {said}'
                         + (f'<ul class="plain ra-started">{kids}</ul>' if kids else "") + "</li>")
        if hidden:
            lines.append(f'<li class="muted ra-hidden">{"a step" if hidden == 1 else f"{hidden} steps"} '
                         f'you may not see</li>')
        return f'<ul class="plain ra-list">{"".join(lines)}</ul>' if lines else ""

    def _said_html(self, me, said: str) -> str:
        """An automation's own words, escaped, each reference to a record in them a link named in words
        (``_ref_html``: its title, or its kind for a member who may not read it)."""
        if visibility.names_kept(self.hub, me, said, self.reach_of(me)):
            return "done"  # a sentence that names a record out of their reach is not told
        out, at = [], 0
        for m in self.REF_RE.finditer(said):
            ref = m.group(0).rstrip("._-")  # the sentence's own stop is not part of the reference
            link = self._ref_html(me, ref)
            if link:
                out += [e(said[at:m.start()]), link]
                at = m.start() + len(ref)
        return "".join(out) + e(said[at:])

    def _started_html(self, me, s: dict, viewer) -> str:
        """One record a move started, as it is now (``started_from``'s words for it)."""
        from .. import schema
        hub = self.hub
        ref = str(s.get("ref") or "")
        run = s.get("run")
        if isinstance(run, str):
            row = hub.db.runs.get(run) if run else None
            run = {**row, "id": row.get("id") or row.get("_id") or run} if row else None
        if "/" not in ref:
            ref = str((run or {}).get("record") or "")
        if "/" not in ref:
            return ""
        if self.reach_of(me).keeps_from(ref):
            return ""  # a record out of the member's reach: no kind, state or holder, nothing
        rtype = ref.split("/", 1)[0]
        krt = hub.record_type(rtype)
        rec = hub.face_of(me, hub.records.read(*ref.split("/", 1)))
        st = schema.first(rec, krt.lifecycle["path"]) if rec and krt and krt.lifecycle else None
        readable = s.get("readable", True) and hub.may_read(me, rtype)
        name = (self._family_link(ref, rec) if readable and rec else
                f'<span class="muted">{e(krt.label if krt else "a record")}</span>')
        work = self._child_work(run or {}, viewer, bool(st), marks=False)[0]
        return f'<li>{name} {self._state_loz(st, krt) if st else ""} {work}</li>'

    def move_buttons_by_state(self, rt, rec, st, url: str, may: list[dict], *, here: str | None = None,
                              filled: bool = False, offered=()) -> tuple[dict[str, list[str]], str, list[str]]:
        """The moves a member may make now, as buttons, kept by the state each moves the record to (``{to: [button]}``, in the
        order of ``may``), the line saying when the moves that open later open, and apart from them the buttons that undo the
        record or set it aside, in red (``_undoing``: the header's "…" menu has them): the main one filled (``main_move``, from
        ``here``, the state it is at in its workflow, beside the ways the open steps offer: ``offered``; none when a step's button
        is the page's one already: ``filled``), the rest outlined. One that asks for something (``Hub.move_asks``) opens its screen, in a
        dialog; one that asks nothing is made on the press, with no "Are you sure?", but for one whose type says something first
        (``confirm``). The buttons, their dialogs and their endpoints are the record page's one way to move a record."""
        trans = {m["to"]: rt.transition(st, m["to"]) for m in may}
        open_now, later = self.moves_open_now(rt, [t for t in trans.values() if t], rec or {})
        ok = {t["to"] for t in open_now}
        main = None if filled else self.main_move(rt, st, here, open_now, offered)
        ahead = main["to"] if main else None
        out: dict[str, list[str]] = {}
        undo: list[str] = []
        for m in may:
            t = trans.get(m["to"])
            if t is None or m["to"] not in ok:
                continue
            undoes = self._undoing(t) or m["to"] in (rt.lifecycle.get("gone") or ())
            kind = "danger-subtle" if undoes else "primary" if m["to"] == ahead else "secondary"
            put = undo if undoes else out.setdefault(m["to"], [])
            if m["asks_first"]:
                put.append(
                    f'<a class="btn {kind}" href="{url}/move?to={e(urllib.parse.quote(m["to"]))}" '
                    f'data-modal>{e(m["label"])}…</a>')
                continue
            said = self.move_confirm(rt, t, rec or {})
            confirm = f' data-confirm="{e(said)}"' if said else ""
            put.append(
                f'<form method="post" action="{url}/move" class="inline" data-quick>'
                f'<input type="hidden" name="to" value="{e(m["to"])}">'
                f'<input type="hidden" name="_version" value="{e(str(((rec or {}).get("meta") or {}).get("versionId", "")))}">'
                f'<button class="{kind}"{confirm}>{e(m["label"])}{"…" if said else ""}</button></form>')
        return out, later, undo

    # ------------------------------------------------------------------------------- the workflow strip
    @staticmethod
    def _outcome_state(wf, step, outcome: str) -> str | None:
        """The state the edge of an outcome leads to in a workflow written as states and edges (a task with one way
        on and no outcomes: the state it moves the record to); None when the workflow does not say."""
        if not outcome:
            return step.state
        edge = next((x for x in (wf.shape or {}).get("edges") or [] if x["id"] == outcome), None)
        return edge["to"] if edge else None

    def workflow_stages(self, rt, st, at: str | None = None, been: list[str] | None = None) -> tuple[list[dict], str | None]:
        """The stages of the record's workflow, as the strip and View workflow both draw them: ``([{"id", "label",
        "tone", "states"}], the id of the stage it is at)``: the ones it went through (``been``, ``Hub.states_been``: the
        states it came to), the one it is at, and the main course on (``states.way_taken``). A type whose workflow is
        written as states and edges has that workflow's states (its own words for each, the stops its status has no
        value for too); any other has its lifecycle's states and moves. ``at``: the stop only its work keeps, when
        the record is at one; else the stage is its status. ``states``: every state a stage stands for: itself or, where
        the workflow's states name their ``phase``, all of that phase (``states.in_phases``)."""
        from .. import states as statesmod
        shape, wf = self._stage_shape(rt)
        words = {x["id"]: x for x in shape["states"]}
        here = at if at in words else st if st in words else None
        aside = (rt.lifecycle or {}).get("gone")   # where a record is put aside is no part of the main course
        way = statesmod.way_taken(shape, here, been, aside) if here else statesmod.stage_path(shape, here, aside)
        if wf is not None and (shape := self._phased(rt, shape)):
            return self._phase_stages(rt, shape, way, here), here
        out = [self._state_stage(rt, words.get(sid) or {}, sid, st if sid == at else None) for sid in way
               if sid == here or wf is None or not statesmod.passes_through(wf, sid)]  # the run never waits there: it is not a stage
        return (out if been and here in been else self._stopped_at(rt, out, here)), here

    def _state_stage(self, rt, words: dict, sid: str, inside: str | None = None) -> dict:
        """One state as a stage of its own. ``words``: the workflow's for it; ``inside``: the status a stop only the
        workflow keeps is inside, where the record is at it."""
        if sid in rt.states():  # a status of the record: its own words lead, then the workflow's (In review · Management review)
            return {"id": sid, "label": schema.stage_words(rt.status_label(sid), rt.state_label(sid)),
                    "tone": self._state_tone(sid, rt), "states": [sid]}
        # a stop only the workflow keeps: after the status it is inside (Draft · Deciding on the draft) where the record is at it
        said = words.get("label") or schema.state_words(sid)
        return {"id": sid, "label": schema.stage_words(rt.status_label(inside) if inside in rt.states() else None, said),
                "tone": self.TONE_CLASS.get(words.get("tone") or "", "default"), "states": [sid]}

    def _near_stages(self, rt, stages: list[dict], here: str | None, been: list[str] | None = None, only=None) -> list[dict]:
        """Of a record's stages (``workflow_stages``), the ones its page's strip draws: the one it came from, the one it is at and
        each one it can come to next (``states.next_states``), the main course first. Where it came from is read
        from ``been`` (``Hub.states_been``): the last stage it waited in before this one, so one sent back came from the stage that
        sent it; the stage before it where its history does not say. A way back to that stage is on it, not drawn again, unless
        it is the main course on. ``only``: for a viewer who may not read all the workflow reads, the states their own moves lead
        to; a branch off the main course is drawn only for those (None: every one). All the stages where the record is at none."""
        from .. import states as statesmod
        at = next((n for n, x in enumerate(stages) if x["id"] == here), None)
        if at is None:
            return stages
        shape, wf = self._stage_shape(rt)
        phased = self._phased(rt, shape) if wf is not None else None
        shape = phased or shape
        by_id = {x["id"]: x for x in shape["states"]}
        through = lambda s: wf is not None and not by_id[s].get("phase") and statesmod.passes_through(wf, s)  # noqa: E731

        def stage_of(sid: str) -> tuple[int, dict]:
            known = next((n for n, x in enumerate(stages) if sid in x["states"]), None)
            if known is not None:
                return known, stages[known]
            name = by_id[sid].get("phase")
            return -1, {**self._state_stage(rt, by_id[sid], sid), **({"label": name, "states": [
                x["id"] for x in shape["states"] if x.get("phase") == name]} if name else {})}
        if been and been[-1] == here:
            last = next((s for s in reversed(been) if s in by_id and s not in stages[at]["states"]
                         and not statesmod.runs_itself(shape, s) and not through(s)), None)
            behind = [stage_of(last)[1]] if last else []
        else:
            behind = stages[max(at - 1, 0):at]
        ahead: dict = {}
        for sid in statesmod.next_states(shape, here, through):
            n, stage = stage_of(sid)
            if n <= at and only is not None and not only.intersection(stage["states"]):
                continue  # a way the workflow has that the viewer is not told of
            if stage["id"] != here and (n > at or stage["states"] not in [x["states"] for x in behind]):
                ahead.setdefault(tuple(stage["states"]), (n if n > at else len(stages), stage))
        return [*behind, stages[at], *[x for _, x in sorted(ahead.values(), key=lambda x: x[0])]]

    def _stage_shape(self, rt) -> tuple[dict, object]:
        """The states and edges a record's stages are read from, and its workflow: the workflow's own where it is written as
        states and edges, else the type's lifecycle in the same shape. The workflow is None when there is none to read."""
        try:
            wf = self.hub._own_workflow(rt)
        except Exception:  # noqa: BLE001 - a workflow that cannot be read: the lifecycle is the stages
            wf = None
        shape = getattr(wf, "shape", None) or {}
        if shape.get("states") and (shape.get("start") or {}).get("to"):
            return shape, wf
        return self._own_moves_shape(rt), wf

    def _own_moves_shape(self, rt) -> dict:
        """A type's lifecycle in the shape of a workflow written as states and edges: its states and the moves between them."""
        lc, edges = rt.lifecycle, []
        for i, t in enumerate(lc["transition"]):
            if t.get("abandon") or t.get("entry"):
                continue
            for f in t["from"]:
                if f != "*" and f != t["to"]:
                    edges.append({"id": f"t{i}-{f}", "from": f, "to": t["to"], "do": [], **({"main": False} if t.get("main") is False else {}),
                                  "when": "back" if self._undoing(t) else "its workflow's own" if t.get("edge") else None})
        return {"start": {"to": lc.get("initial") or lc["states"][0]},
                "states": [{"id": x} for x in lc["states"]], "edges": edges}

    def _phased(self, rt, shape: dict) -> dict | None:
        """The workflow's shape with the phase of each state, or None when no state names one. A record that finishes on
        an older version of its workflow has the phases of the one in force: they are only how its page draws it."""
        states = shape.get("states") or []
        if rt.on_version is not None:
            now = self.hub._active_workflow(rt.workflow["id"])
            phases = {x["id"]: x["phase"] for x in ((now.shape if now else None) or {}).get("states") or [] if x.get("phase")}
            states = [{**x, "phase": x.get("phase") or phases.get(x["id"])} for x in states]
        return {**shape, "states": states} if any(x.get("phase") for x in states) else None

    def _phase_stages(self, rt, shape: dict, way: list[str], here: str | None) -> list[dict]:
        """``workflow_stages`` of a workflow with phases: each by its name, and the one the record is at with the words
        of the state it is in (Agent review · Being checked), unless one says the other or it is the phase's only state."""
        from .. import states as statesmod
        by_id = {x["id"]: x for x in shape["states"]}
        out = []
        for g in statesmod.in_phases(shape, way, here):
            sid = here if g["when"] == "now" else g["states"][0]
            said = by_id[sid].get("label") or (rt.state_label(sid) if sid in rt.states() else schema.state_words(sid))
            label, of = g["phase"], [sid]
            if label:
                of = [x["id"] for x in shape["states"] if x.get("phase") == label]
                if sid == here and len(of) > 1:
                    label = said if label.lower() in said.lower() else f"{label} · {said}"
            out.append({"id": sid, "label": label or said, "states": of,
                        "tone": self.TONE_CLASS.get(by_id[sid].get("tone") or "", "default")})
        return out

    @staticmethod
    def _stopped_at(rt, stages: list[dict], here: str | None) -> list[dict]:
        """A record put aside (a state its lifecycle lists as ``gone``: a discarded draft) never went past where it was put
        aside from: the stages between that and the end it was put to are left out, not drawn as passed. Where it was
        is read from the moves that lead to the state (the first stage they leave from, so no stage is shown as passed that
        may not have been); a state any stage may be put aside from, or none the strip draws, leaves the stages as they are."""
        lc = rt.lifecycle or {}
        if not here or here not in (lc.get("gone") or []):
            return stages
        left = {f for t in lc.get("transition") or [] if t["to"] == here for f in t["from"] if f != "*"}
        at = [n for n, x in enumerate(stages) if x["id"] in left]
        end = next((n for n, x in enumerate(stages) if x["id"] == here), None)
        if not at or end is None:
            return stages
        return [*stages[:min(at) + 1], stages[end]]

    @staticmethod
    def stage_html(stage: dict, kind: str, now: str | None = None) -> str:
        """One stage as a list item, as the strip and View workflow draw it: ``kind`` is ``past`` (plain), ``now``
        (ringed, with the slow pulse) or ``future`` (greyed); the words say it too, for who does not see colour.
        ``now``: the lozenge to ring (where the page says the stage in more words). ``any``: a stage of no record (a
        type's preview), neither behind nor ahead."""
        loz = now or f'<span class="loz {stage["tone"]}">{e(stage["label"])}</span>'
        if kind == "now":
            return (f'<li class="wfs-now" aria-current="step"><span class="visually-hidden">Now: </span>'
                    f'<span class="wfs-ring">{loz}</span>')
        if kind == "any":
            return f'<li class="wfs-any">{loz}'
        said = "done" if kind == "past" else "not yet"
        return f'<li class="wfs-{kind}">{loz}<span class="visually-hidden"> ({said})</span>'

    @staticmethod
    def _why_not_yet(label: str, why: str) -> tuple[str, str]:
        """Why a move can't be made yet, as ``(what is in sight, the rest)``: one line, or its first sentence and the rest folded."""
        said = (why if why.startswith("Can't ") else f"{label}: {why}").strip()
        said += "" if said[-1:] in ".!?" else "."
        first = re.match(r".+?[.!?](?=\s)", said, re.S)
        return (said, "") if len(said) <= 160 or first is None else (first.group(0), said[first.end():].strip())

    def _not_yet_html(self, n: int, label: str, why) -> tuple[str, str]:
        """A next move that can't be made yet, and why, as the strip has them: its button, greyed but still reached with the
        keyboard, whose description is the line that says why. ``why``: in words, or a gate's ``Refusal``, whose records follow."""
        first, rest = self._why_not_yet(label, why if isinstance(why, str) else why.words)
        return (f'<button type="button" class="secondary" aria-disabled="true" aria-describedby="wfs-why-{n}">{e(label)}</button>',
                f'<div class="wfs-why"><p id="wfs-why-{n}">{e(first)}</p>'
                + (f'<details><summary>More</summary><p>{e(rest)}</p></details>' if rest else "")
                + ("" if isinstance(why, str) else self.waits_html(why)) + '</div>')

    def workflow_strip(self, me, ref: str, rt, rec: dict, st, url: str, parts: dict, *, opened: str | None = None) -> str:
        """The record's workflow, above its content: the stage it came from, the one it is at, ringed with a slow pulse, and each
        one it can come to next (``_near_stages``; View workflow has them all), but none that only sets it aside, whose move is
        in the "…" menu; under them one sentence on what it waits for and who, with the due date (``parts["now"]``), and that
        nothing waits for this reader when nothing does. At the right, together, what they may do now: the moves of
        ``record_work_parts``' screen (the record page's one way to move a record: the same dialogs, the same checks) and
        the buttons of the open steps that are theirs (``parts["acts"]``), outlined, with the main one filled and last. When
        they hold more than one step, each one's buttons are under its title. A next move the record's own checks refuse now
        stays there, greyed, with why in one line, and so does one a gate of its workflow keeps shut; a way out of a step that a
        gate keeps for others is said in a line, with whose it is; why they may not make any other is in the menu's dialog. A step's own words
        are under "How this step works". Empty for a type with no lifecycle. ``parts``: ``record_work_parts``. While an agent or an
        automation has work on it, the strip fetches itself again (``page_record_strip``), and says what it was opened at
        (``parts["at"]``): put into a page ``opened`` at another, it gives no step's buttons, as what that step is read with is
        not on that page, but one that opens it as it is now."""
        lc = rt.lifecycle
        if not lc:
            return ""
        been, stages, here, buttons, later = (parts[k] for k in ("been", "stages", "here", "moves", "later"))
        acts = parts["acts"] if "acts" in parts else ([parts["act"]] if parts.get("act") else [])  # a person may hold more than one
        stale = opened is not None and opened != parts.get("at") and bool(acts)
        acts = [] if stale else acts
        shape, wf = self._stage_shape(rt)
        told = wf is None or not getattr(wf, "shape", None) or Viewer(self.hub, me).full(self.hub.workflow_at(wf, ref))
        offered = {to: v for to, v in buttons.items() if v}
        mine = set(offered) | {to for act in acts for to, _ in act["buttons"] if to}
        near = self._near_stages(rt, stages, here, [x["state"] for x in been or []], None if told else mine)
        gone = {*(lc.get("gone") or []), *self.UNDOING} - mine
        at = next((n for n, x in enumerate(near) if x["id"] == here), None)
        stages = [x for n, x in enumerate(near) if at is None or n <= at or not gone.issuperset(x["states"])]
        items = []
        for n, stage in enumerate(stages):
            li = self.stage_html(stage, "now" if n == at else "past" if at is not None and n < at else "future")
            items.append(li + f'<a class="wfs-open" href="{url}/workflow" data-modal tabindex="-1" aria-hidden="true"></a></li>')
        # the moves the record's own checks refuse now, of those that lead to a stage ahead
        ahead = {s for x in stages[at + 1:] for s in x["states"]} if at is not None else set()
        led = {to for a in acts for to in a.get("leads", ())} | mine
        refused = {m["to"]: m for m in parts["screen"]["may_not"] if m["to"] in ahead - led}
        checks = self.hub.edge_move_refusals(me, rt, ref, set(refused)) if refused else {}
        shut = [(m["label"], m["why"]) for to, m in refused.items() if checks.get(to) == m["why"]]
        if at == 0:  # nothing behind it, and at an end no way on (nor back, nor one the viewer is not told of): said, so that neither looks left out
            items.insert(0, '<li class="wfs-none">Starts here</li>')
        ends = at is not None and not mine and not any(x.get("from") == here for x in shape["edges"])
        if ends:
            items.append('<li class="wfs-none">Ends here</li>')
        whys: list[str] = []

        def row(may: list[str], not_yet: list[tuple[str, str]]) -> str:
            """The buttons of one group: what may not be done yet, what may, and the main one last."""
            grey = []
            for label, why in not_yet:
                button, said = self._not_yet_html(len(whys), label, why)
                grey.append(button)
                whys.append(said)
            filled = [b for b in may if 'class="primary"' in b or 'class="btn primary"' in b]
            return "".join([*[b for b in may if b not in filled], *grey, *filled])

        moves = [b for v in offered.values() for b in v]  # the record's own, by hand
        whys += [f'<div class="wfs-why"><p>{e(x)}</p></div>' for a in acts for x in a.get("not_yours", ())]
        multi = len(acts) > 1  # one person's two open steps: each one's buttons are under a line of its own that names it
        own = next((a for a in acts if a.get("own")), None) if multi else None  # the step that walks the record: its own moves are this step's
        groups = []
        for act in acts if multi else []:
            does = row([*(moves if act is own else []), *[b for _, b in act["buttons"]]], [*(shut if act is own else []), *act.get("shut", [])])
            if does:
                groups.append(f'<div class="wfs-act wfs-step" role="group" aria-label="{e(act["title"])}">'
                              f'<span class="wfs-k">{e(act["title"])}</span> <span class="wfs-do">{does}</span></div>')
        if own is None:
            one = acts[0] if acts and not multi else None
            does = row([*moves, *([b for _, b in one["buttons"]] if one else [])], [*shut, *(one.get("shut", []) if one else [])])
            if does:
                name = "Other moves" if multi else one["title"] if one else "What you can do now"
                groups.append(f'<div class="wfs-act" role="group" aria-label="{e(name)}">'
                              + (f'<span class="wfs-k">{name}</span> ' if multi else "") + f'<span class="wfs-do">{does}</span></div>')
        if stale:
            groups.append(f'<div class="wfs-act"><span class="wfs-do"><a class="btn primary" href="{url}" data-as-now>Show what is yours to do</a></span></div>')
        if parts.get("starts"):
            groups.insert(0, f'<div class="wfs-act wfs-starts" role="group" aria-label="Start work on it"><span class="wfs-do">{parts["starts"]}</span></div>')
        now = parts.get("now", "")
        if stale:  # why it is theirs now is on that page's card, not on this one
            now += "".join(f'<p class="wfs-waits">{x}</p>' for x in parts.get("given_up", ()))
        if not groups and not ends and not parts.get("asks") and "<button" not in now:
            now += '<p class="wfs-nothing">Nothing is waiting for you.</p>'
        how = "".join(f'<details class="wfs-how"><summary>{"How “" + e(a["title"]) + "” works" if multi else "How this step works"}</summary>'
                      f'<p class="wfs-about">{e(a["about"])}</p></details>' for a in acts if a["about"])
        at_ = parts.get("at", "")
        live = f' data-version="{at_}"' + live_attrs(now, f"/records/{ref}/strip?at={opened or at_}")
        return (f'<section class="wf-strip" id="strip" aria-label="Its workflow"{live}><div class="wfs-where"><ol class="wfs">{"".join(items)}</ol>'
                f'{now}{"".join(whys)}{later and f"<div class=wfs-later>{later}</div>"}{how}</div>'
                + (f'<div class="wfs-acts">{"".join(groups)}</div>' if groups else "") + '</section>')
