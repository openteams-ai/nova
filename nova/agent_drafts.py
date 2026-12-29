"""An agent asked to write a draft beside whoever has a record (#510; core contract 1.181), for a type that says ``"agent_drafts": true``.

A record is with a person, always (``nova/assignees.py``): they answer for it and finish it. Beside them it may name an agent, who is asked
to write. That is all it is:

- It gives the agent no right. Only an agent that may open the record already is offered, as for an ``@`` of one, and what it may read,
  change or do is what its groups say, the same before, during and after.
- The agent is asked in a comment on the record, by an ``@`` of it, and answers there, marked as an agent's: a draft in the thread. The
  record, its status and its version stay as they are until a person puts something of it in.
- The person still has the record and its work, so the agent can't finish it, move it on or approve it, and can't give it to anyone.
- Only a person asks, on the record's page: whoever may say who has the record (``Hub.assign_refusal``). No agent does, and no chat.

The agent is on the record as ``meta.agent``: it makes no version, and signatures stand. The track has ``record.drafts``, and History shows
it. It is taken off by hand, or when the record is given to someone else, who may ask again.
"""
from __future__ import annotations

from . import acting

ASK = "Write a first draft of what this asks for."


class AgentDraftsMixin:
    """The agent asked to write beside whoever has a record. ``Hub`` is built on it."""

    def draft_agent(self, rec: dict) -> dict | None:
        """The agent asked to write a draft for the record, as a member, while there is something to write: it is switched on and the
        work on the record isn't finished."""
        mid = ((rec or {}).get("meta") or {}).get("agent")
        m = self.db.members.get(mid) if mid else None
        return m if m and m["kind"] == "agent" and m["status"] == "active" and not self.finished([rec]) else None

    def draft_agents(self, ref: str) -> list[dict]:
        """The agents that may be asked: those an ``@`` in a comment on the record reaches, which can open it already."""
        from .mentions import mentions_of
        return mentions_of(self).answerers(ref)

    def draft_refusal(self, member: dict, rt, rec: dict) -> str | None:
        """Why ``member`` may not say which agent writes for whoever has the record, or None."""
        from .schema import mid_sentence
        if not rt.agent_drafts or not hasattr(self.records, "draft_by"):
            return f"no agent is asked to write for {mid_sentence(rt.plural)}"
        if member.get("kind") != "person" or acting.is_model(member):
            return "only a person asks an agent to write, on the record's page"
        return self.assign_refusal(member, rt, rec) or ("the work on it is finished" if self.finished([rec]) else None)

    def ask_agent(self, member: dict, ref: str, agent: str, ask: str = "") -> dict:
        """Ask ``agent`` to write a draft of what the record asks for, in ``ask``'s words or the usual ones: it is named on the record beside
        the person who has it, and asked in a comment by an ``@``, which tells that person too when someone else asks. Who has the record
        and whose its work is stay as they are. Refused in words, and nothing is written. Returns the comment."""
        from .hub import Invalid
        from .live import live_of
        ref = self.resolve_ref(ref) or ref
        agent = str(agent or "").removeprefix("member:")
        with self.db:
            rec = self._to_draft(member, ref)
            if agent not in {m["id"] for m in self.draft_agents(ref)}:
                raise Invalid("Choose one of the agents that can open this record.")
            was, has = rec["meta"].get("agent"), self.assignee_of(rec)
            seq = None
            if was != agent:
                self.records.draft_by(*ref.split("/", 1), agent)
                seq = self.track.append(member, "record.drafts", ref, data={"from": was, "to": agent})
            others = f" @{has} has it and finishes it." if has and has != member["id"] and not self.may_be_given(ref, has) else ""
            return live_of(self).comment(member, ref, f"@{agent} {ask.strip() or ASK}{others}", cause=seq)

    def drop_agent(self, member: dict, ref: str) -> None:
        """No agent writes for the record any more. What one wrote stays in its comments."""
        ref = self.resolve_ref(ref) or ref
        with self.db:
            was = self._to_draft(member, ref)["meta"].get("agent")
            if was:
                self.records.draft_by(*ref.split("/", 1), None)
                self.track.append(member, "record.drafts", ref, data={"from": was, "to": None})

    def _to_draft(self, member: dict, ref: str) -> dict:
        """The record as it is kept, for one who may say which agent writes for it."""
        from .hub import Denied, Invalid, NotFound
        rec = self.records.read(*ref.split("/", 1)) if "/" in ref else None
        if not rec:
            raise NotFound(f"there is no {ref}")
        rt = self.type_for(self._type(rec["resourceType"]), rec)
        self._check_reach_before(member, rt, ref, rec)
        why = self.draft_refusal(member, rt, rec)
        if why:
            raise (Invalid if self.deleted_mark(rec) else Denied)(f"You cannot say which agent writes for this: {why}")
        return rec
