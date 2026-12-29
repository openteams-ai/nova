"""An agent's work queue on its own page, and how much each agent has in the list of members (#87, ``nova/agent_queue.py``)."""

from __future__ import annotations

import html

from .holder import agent_work_mark

e = html.escape


class QueuePages:
    def queue_routes(self, R) -> None:
        R("GET", r"/team/(?P<mid>[\w-]+)/queue", self.page_member_queue)

    def page_member_queue(self, req, mid):
        """The work queue alone, for the agent's page to stay current (``PartPages.part``)."""
        from ..hub import NotFound
        agent = self.hub.member(mid)
        if agent["kind"] != "agent":
            raise NotFound(f"{agent['name']} has no work queue: only an agent does")
        given = [(r["id"], r.get("seen")) for r in self.hub.db.mentions.find({"member": mid, "answered": False}, sort=[("_id", 1)])]
        return self.part(req, lambda: self.queue_html(req["me"], agent), also=given)

    def queue_html(self, me, agent: dict) -> str:
        """Whether the agent's worker runs, and why not; then what it is working on, what waits for it in the order it is taken,
        what it could not do and what it passed to people, each with its reason. Work ``me`` may not see is counted at the end. The section keeps
        itself current however little is in it, so new work shows as it comes."""
        got, status = self.hub.agent_queue(me, agent), self.hub.worker_status(agent)
        where = f' ({e(status["where"])})' if status["where"] else ""
        worker = (f'<p class="aq-worker">Its worker is running{where}.</p>' if status["running"] else
                  f'<p class="aq-worker">{agent_work_mark("no-worker", words="Its work does not move.")} {e(status["why"])}</p>')
        parts = [self._queue_group("Working on now", got["now"], me, agent), self._queue_group("Waiting", got["waiting"], me, agent)]
        parts += [self._queue_group(title, got[g], me, agent) for g, title in (("failed", "Failed"), ("passed", "Passed to people")) if got[g]]
        if n := got["hidden"]:
            parts.append(f'<p class="muted">{n} more you may not see.</p>')
        busy = " data-busy" if got["now"] else ""
        return (f'<section id="queue" class="agent-queue" aria-labelledby="queue-h" data-live="/team/{e(agent["id"])}/queue"{busy}>'
                f'<h2 id="queue-h">Work queue</h2>{worker}{"".join(parts)}</section>')

    def _queue_group(self, title: str, rows: list[dict], me, agent: dict) -> str:
        lines = "".join(self._queue_line(x, me, agent) for x in rows)
        return (f'<h3>{title} <span class="count">{len(rows)}</span></h3>'
                + (f'<ul class="plain aq-rows">{lines}</ul>' if rows else '<p class="muted">Nothing.</p>'))

    def _queue_line(self, x: dict, me, agent: dict) -> str:
        """One piece of work: its mark, the step or the question, with the way to it, its record, since when, when it is due, and
        why the agent did not do it."""
        item, row, ref = x["item"], x["mention"], x["ref"]
        about = self._family_link(ref, me=me) if ref and "/" in ref and self.hub.listed(me, "view", ref) else ""
        if row:
            at = row.get("anchor") or ""
            link = f'{self.record_href(ref)}#{at if at.startswith("c-") else "comments"}'
            what = f'<a href="{e(link)}">A question from {e(self.member_name(row["by"]) or row["by"])}</a>'
        else:
            link = self._item_home(me, item, x["run"]) or f'/items/{item["id"]}'
            what = f'<a href="{e(link)}">{e(x["title"])}</a>'
        mark = agent_work_mark(x["state"], agent["name"], why=x["why"], compact=True) if x["state"] else ""
        why = f'<div class="muted">{e(x["why"][:300])}</div>' if x["why"] and x["state"] in ("passed", "failed") else ""
        return (f'<li>{mark} {what}{" · " + about if about else ""} <span class="muted">· since {self._at(x["since"])}</span>'
                f'{self._urgency(item)}{why}</li>')

    def queue_counts_html(self, mid: str, counts: dict | None) -> str:
        """How much work an agent has, in words, as a link to its queue: what is nothing is left out."""
        counts = counts or {}
        words = [f"{counts[g]} {w}" for g, w in (("now", "running"), ("waiting", "waiting"), ("failed", "failed"), ("passed", "passed to people")) if counts.get(g)]
        return f'<a href="{e(self.member_href(mid))}#queue">{", ".join(words)}</a>' if words else '<span class="muted">Nothing</span>'
