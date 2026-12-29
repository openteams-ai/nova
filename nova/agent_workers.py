"""Whether an agent's work moves: the heartbeat of what works its inbox, and why it does not when it does not.

Whatever runs an agent (``nova serve --agents``, ``nova agents run``, here or away through the API) says so for each agent it
works for: at the start of each round, before each item, and every half minute while it is kept long by one (``runner.Beating``).
What is kept is only when each agent's worker was last seen (``agent_workers``), so nobody has to guess from the track whether
work is waiting its turn or waiting for a worker nobody started.

``Hub.worker_status`` answers for one agent: running, or the first thing that keeps its work where it is, in words that say who
can put it right. ``Hub.agent_work_state`` answers for one piece of work: which agent has it, and whether it waits, is worked on
or is over."""

from __future__ import annotations

import math
from datetime import datetime

from . import clock
from .store import utcnow

HERE = "in this server"       # the loop of the served hub itself (``nova serve --agents``)
APART = "separate process"    # ``nova agents run``: beside the server, or away through the API with the agent's token
EVERY = 10          # seconds: a worker seen again within this is not written down again
AT_LEAST = 90       # seconds a worker counts as running after it was seen, however short its interval
ROUNDS = 3          # and at least this many of its intervals
LONGEST = 3600      # seconds: the longest interval a worker may say it has (it could say it is running for ever)


def work_state(status: str, *, taken: str | None = None, queue=(), halted=lambda agent: None,
               passed: tuple[str, str] | None = None, broke: bool = False) -> dict | None:
    """The state of a piece of work as far as an agent has it, ``{"state", "agent", "why"}``, or None when it is people's: ``done``
    by it (``status`` done, ``taken`` who did it), ``passed`` on to people with the words it gave (``passed``: who and why), ``failed``
    when it was its model that could not (``broke``), ``running`` once an agent took it, ``queued`` while it is only in the
    ``queue`` of some, and ``no-worker`` in place of either when none of them moves it now (``halted``: None for one that does, ""
    for one with no worker, else ``why``: what else keeps its worker from it)."""
    if status not in ("open", "claimed", "done"):
        return None   # stopped, held for a person's approval, or between two steps
    if status == "done":
        return {"state": "done", "agent": taken, "why": ""} if taken else None
    if passed:
        return {"state": "failed" if broke else "passed", "agent": passed[0], "why": passed[1]}
    theirs = [taken] if taken else list(queue)
    if not theirs:
        return None
    why = {a: halted(a) for a in theirs}
    up = next((a for a in theirs if why[a] is None), None)
    if up is None:
        return {"state": "no-worker", "agent": theirs[0], "why": why[theirs[0]]}
    return {"state": "running" if taken else "queued", "agent": up, "why": ""}


def _ago(at: str) -> float:
    return (clock.instant() - datetime.fromisoformat(str(at).replace("Z", "+00:00"))).total_seconds()


class WorkersMixin:
    def note_worker(self, agent: str, where: str = HERE, interval: float = 30.0) -> bool:
        """The heartbeat: what works the agent's inbox is running, ``where``, and looks at it every ``interval`` seconds. Written
        at most once every ``EVERY`` seconds for an agent, unless what it says changed. Whether it was written."""
        try:
            interval = float(interval)
        except (TypeError, ValueError):
            interval = 30.0
        interval = min(max(interval, 0.0), LONGEST) if math.isfinite(interval) else 30.0
        row = self.db.agent_workers.get(agent)
        if row and (row["where"], row["interval"]) == (where, interval) and 0 <= _ago(row["seen_at"]) < EVERY:
            return False
        self.db.agent_workers.update({"_id": agent}, {"$set": {"agent": agent, "seen_at": utcnow(), "where": where,
                                                                  "interval": interval}}, upsert=True)
        return True

    def worker_status(self, agent: dict | str) -> dict:
        """Whether an agent's work moves now: ``{"running", "seen_at", "where", "why"}``. ``why`` is None while it is running,
        else the first of these that holds, in words, with who can put it right: the agent or its sponsor is switched off; its
        model is no longer allowed (``Hub.model_unlisted``); this server may not use its model, or the model's server does not
        answer (not asked of a worker running elsewhere, which has its own); no worker was seen within ``ROUNDS`` of its intervals
        and ``AT_LEAST`` seconds. ``seen_at`` and ``where`` are what its worker last said, None when none ever did."""
        return self._worker(agent)[0]

    def _worker(self, agent: dict | str) -> tuple[dict, bool]:
        """``worker_status``, and whether a worker was seen lately whatever else it says."""
        mid = agent if isinstance(agent, str) else agent["id"]
        a = self.member(mid)
        row = self.db.agent_workers.get(mid) or {}
        seen = row.get("seen_at")
        fresh = seen is not None and _ago(seen) <= max(AT_LEAST, ROUNDS * row["interval"])
        why = (self._agent_off(a) or self.model_unlisted(a)
               or (None if fresh and row["where"] == APART else self.models.out_of_reach(self.models.spec_of(a)))
               or (None if fresh else self._no_worker(seen)))
        return {"running": why is None, "seen_at": seen, "where": row.get("where"), "why": why}, fresh

    def agent_work_state(self, item: dict) -> dict | None:
        """What an agent has of this piece of work now, as every mark of it says (``web/holder.py``, ``agent_work_mark``):
        ``work_state``, or None for work that is people's. Read from the item, the last time an agent passed it to people at its step
        (``Engine._agent_escalation``: with ``failed`` when its model gave no answer) and how its thinking ended then, whose queue it is in (``Engine.agents_due``) and whether
        their workers run. The notice of a mention of an agent is work of that agent's too (``mention_state``)."""
        if item["kind"] == "notice":
            row = self.db.mentions.get((item.get("output") or {}).get("mention") or "")
            return self.mention_state(row, item) if row else None
        if item["kind"] not in ("task", "gate"):
            return None
        status, who = item["status"], (item.get("done_by") if item["status"] == "done" else None) or item.get("claimed_by")
        taken = who if who and (self.db.members.get(who) or {}).get("kind") == "agent" else None
        passed, broke = None, False
        if status in ("open", "claimed") and item.get("persons_only") and (ev := self.engine._agent_escalation(item)):
            gave = ev.get("data") or {}
            passed = (ev["actor"], str(gave.get("note") or ""))
            last = next(iter(self.db.thoughts.find({"run_id": item["run_id"], "step_id": item["step_id"], "item": item["id"]},
                                                   sort=[("started_at", -1), ("attempt", -1)], limit=1)), None)
            broke = gave.get("failed") is True or bool(last) and last.get("end") in ("failed", "looped")
        queue = [m["id"] for m in self.engine.agents_due(item)] if status == "open" and not passed else ()
        return work_state(status, taken=taken, queue=queue, halted=self.worker_halted, passed=passed, broke=broke)

    def mention_state(self, row: dict, item: dict | None = None) -> dict | None:
        """``agent_work_state`` of a mention of an agent (a row of ``mentions``): ``done`` once it answered, ``failed`` when it put the
        question aside, else in its queue, or worked on from when it was given what to answer (``Mentions.context``)."""
        if row.get("kind") != "agent":
            return None
        agent = row["member"]
        if row.get("answered"):
            return {"state": "done", "agent": agent, "why": ""}
        if row.get("declined"):
            return {"state": "failed", "agent": agent, "why": "it put the question aside"}
        item = item or self.db.items.get(row.get("item") or "")
        if not item or item["status"] not in ("open", "claimed"):
            return None   # its notice was closed without an answer
        at_it = item["status"] == "claimed" or row.get("seen") is not None
        return work_state(item["status"], taken=agent if at_it else None, queue=[agent], halted=self.worker_halted)

    def worker_halted(self, agent: str) -> str | None:
        """None while an agent's work moves (``worker_status``), "" when no worker runs for it, else that it cannot work now: which of
        them it is is all a mark says. Asked once for a page, however many pieces of work it lists."""
        def ask():
            told, seen = self._worker(agent)
            return None if told["running"] else "it cannot work now" if seen else ""
        return self._row_once(("worker", agent), ask)

    def workers_now(self) -> list[tuple[str, str | None]]:
        """Every agent that ever had a worker, with ``worker_halted``: what a page that shows any of their work goes by, beside what was
        written since."""
        return [(r["agent"], self.worker_halted(r["agent"])) for r in self.db.agent_workers.find({}, sort=[("_id", 1)])
                if self.db.members.get(r["agent"])]

    def _agent_off(self, a: dict) -> str | None:
        if a.get("status") != "active":
            return f"{a['name']} is switched off. A member administrator switches it on again."
        sponsor = self.db.members.get(a["sponsor"]) if a.get("sponsor") else None
        if sponsor is None:
            return f"{a['name']} has no sponsor, the person who answers for it. A member administrator names one."
        if sponsor.get("status") != "active":
            return (f"{sponsor['name']}, who answers for {a['name']}, is switched off. A member administrator names another sponsor.")
        return None

    def _no_worker(self, seen: str | None) -> str:
        if not seen:   # nor may one be missing: it says so of itself for an agent that was just added
            return "No worker has ever been seen. One that is running shows here within a few minutes; else whoever looks after the server starts one."
        return f"No worker has been seen since {clock.shown(seen, self.engine.zone())}. Whoever looks after the server starts one."
