"""Whether an agent's work moves: the heartbeat of what works its inbox, and why it does not when it does not.

Whatever runs an agent (``nova serve --agents``, ``nova agents run``, here or away through the API) says so for each agent it
works for: at the start of each round, before each item, and every half minute while it is kept long by one (``runner.Beating``).
What is kept is only when each agent's worker was last seen (``agent_workers``), so nobody has to guess from the track whether
work is waiting its turn or waiting for a worker nobody started.

``Hub.worker_status`` answers for one agent: running, or the first thing that keeps its work where it is, in words that say who
can put it right."""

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
        mid = agent if isinstance(agent, str) else agent["id"]
        a = self.member(mid)
        row = self.db.agent_workers.get(mid) or {}
        seen = row.get("seen_at")
        fresh = seen is not None and _ago(seen) <= max(AT_LEAST, ROUNDS * row["interval"])
        why = (self._agent_off(a) or self.model_unlisted(a)
               or (None if fresh and row["where"] == APART else self.models.out_of_reach(self.models.spec_of(a)))
               or (None if fresh else self._no_worker(seen)))
        return {"running": why is None, "seen_at": seen, "where": row.get("where"), "why": why}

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
        since = f"No worker has been seen since {clock.shown(seen, self.engine.zone())}" if seen else "No worker has ever been seen"
        return f"{since}. Whoever looks after the server starts one."
