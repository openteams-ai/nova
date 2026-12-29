"""What each agent has to do (#87): what it is working on, what waits for it in the order its worker takes it, what it
could not do and what it passed on to people. Pieces of work on records and questions that name it alike, each in the state its mark gives
(``Hub.agent_work_state``).

``Hub.agent_queue`` is one agent's, as one member may see it: work they may not see is counted, never named.
``Hub.agent_queue_counts`` is how much each agent has, for a list of members."""

from __future__ import annotations

from datetime import timedelta

from . import clock, visibility

PASSED_FOR = 14   # days it is said that an agent could not do a piece of work, or passed it on
OVER = ("failed", "passed")
GROUPS = ("now", "waiting", *OVER)


class AgentQueueMixin:
    def agent_queue(self, viewer: dict, agent: dict | str) -> dict:
        """The agent's work as ``viewer`` may see it: ``{"now", "waiting", "failed", "passed", "hidden"}``. ``now``: what it has taken or is
        answering; ``waiting``: what it may take, in the order it does (urgent, then due soonest, then oldest, as ``Engine.inbox``);
        ``failed``: open work it could not do, which people have now, and questions it put aside; ``passed``: open work it gave to people; both
        of the last ``PASSED_FOR`` days, the latest first; ``hidden``: how many
        of all these the viewer may not see. Each is ``{"item", "run", "ref" (the record it is about, or None), "title" (the step's), "mention"
        (its row, for a question that names the agent), "state", "why", "since", "due_at"}``. A step is seen by whoever may see it on
        its run (``visibility.may_see_item``); a question by whoever may read the record it was asked on, and the field, since
        its thread is there for them to read."""
        mid = agent if isinstance(agent, str) else agent["id"]
        reach, hidden = self.reach(viewer), 0
        out: dict = {g: [] for g in GROUPS}
        for group, entries in self._agents_work([mid])[mid].items():
            for x in entries:
                if self._may_see_queued(viewer, x, reach):
                    out[group].append(x)
                elif not visibility.not_there(reach, x["ref"] or ""):
                    hidden += 1
        return {**out, "hidden": hidden}

    def agent_queue_counts(self, viewer: dict | None = None) -> dict[str, dict[str, int]]:
        """How much each agent has in each group of ``agent_queue``, seen or not, by its id; for a ``viewer``, without what is about a record
        that a limit keeps from them."""
        ids, reach = [m["id"] for m in self.members("agent")], self.reach(viewer) if viewer else None
        there = lambda x: reach is None or not visibility.not_there(reach, x["ref"] or "")  # noqa: E731
        return {a: {g: sum(map(there, work[g])) for g in GROUPS} for a, work in self._agents_work(ids).items()}

    def _may_see_queued(self, viewer: dict, x: dict, reach) -> bool:
        if x["mention"]:
            from .mentions import mentions_of
            asked = mentions_of(self)
            return asked.may_see(viewer, x["ref"]) and not asked.field_hidden(viewer, x["mention"])
        return visibility.may_see_item(self, viewer, x["item"], x["run"], reach)

    def _agents_work(self, ids: list[str]) -> dict[str, dict[str, list[dict]]]:
        """``agent_queue`` of each of these agents, whoever may see it, read in one pass over the open work."""
        from .engine import _queue_key, handed_at
        out: dict = {a: {g: [] for g in GROUPS} for a in ids}
        if not ids:
            return out
        oldest = (clock.instant() - timedelta(days=PASSED_FOR)).strftime("%Y-%m-%dT%H:%M:%SZ")

        def put(agent, group, item, since, *, mention=None, state=None):
            if agent not in out or group == "passed" and (since or "") < oldest:
                return
            state = state or self.agent_work_state(item) or {"state": "", "why": ""}
            group = "failed" if group == "passed" and state["state"] == "failed" else group
            run = self.engine.run(item["run_id"])
            out[agent][group].append({
                "item": item, "run": run, "ref": mention["ref"] if mention else run.get("record"), "mention": mention,
                "title": "" if mention else item.get("step_title") or item.get("title") or "", "state": state["state"], "why": state["why"],
                "since": since, "due_at": item.get("due_at")})
        rows = self.engine._open_items()
        self.db.runs.prefetch(r["run_id"] for r in rows)
        for item in map(self.engine._item_row, rows):
            if item["kind"] not in ("task", "gate"):
                continue   # a notice is a person's to read, but for a mention's (below)
            if item.get("persons_only"):
                ev = self.engine._agent_escalation(item)
                if ev:
                    put(ev["actor"], "passed", item, ev["at"])
            elif item["status"] == "claimed":
                put(item.get("claimed_by"), "now", item, handed_at(item))
            else:
                for m in self.engine.agents_due(item):
                    put(m["id"], "waiting", item, handed_at(item))
        for row in self.db.mentions.find({"kind": "agent", "member": {"$in": list(out)}, "answered": False}):
            item, state = self.db.items.get(row.get("item") or ""), self.mention_state(row)
            if not item or state is None:
                continue
            item = self.engine._item_row(item)
            at_it = item["status"] == "claimed" or row.get("seen") is not None
            put(row["member"], "passed" if row.get("declined") else "now" if at_it else "waiting", item,
                row.get("declined_at") or row["at"], mention=row, state=state)
        for work in out.values():
            for group in ("now", "waiting"):
                work[group].sort(key=lambda x: _queue_key(x["item"]))
            for group in OVER:
                work[group].sort(key=lambda x: x["since"], reverse=True)
        return out
