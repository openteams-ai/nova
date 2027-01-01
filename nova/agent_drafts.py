"""An agent asked to write a draft beside whoever has a record (#510; core contract 1.181), where the workflow the record follows says
``agent_drafts`` (or an older type's text does; ``nova/workflow_says.py``).

A record is with a person, always (``nova/assignees.py``): they answer for it and finish it. Beside them it may name an agent, who is asked
to write. That is all it is:

- It gives the agent no right. Only an agent that may open the record already is offered, as for an ``@`` of one, and what it may read,
  change or do is what its groups say, the same before, during and after.
- The agent is asked in a comment on the record, by an ``@`` of it, and answers there, marked as an agent's: a draft in the thread. The
  record, its status and its version stay as they are until a person puts something of it in.
- The person still has the record and its work, so the agent can't finish it, move it on or approve it, and can't give it to anyone.
- Only a person asks, on the record's page: whoever may say who has the record (``Hub.assign_refusal``). No agent does, and no chat: a chat
  fills in the box for the person (:meth:`AgentDraftsMixin.prepare_agent_ask`), and nothing is asked until they press its button. They may stop
  an agent from the page or from their chat.

The agent is on the record as ``meta.agent``: it makes no version, and signatures stand. The track has ``record.drafts``, and History shows
it. It is taken off by hand, or when the record is given to someone else, who may ask again.
"""
from __future__ import annotations

from . import acting, workflow_says

ASK = "Write a first draft of what this asks for."
PREPARED_MOST, ASK_MOST = 20, 2000   # prepared and not sent, per person; characters of one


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

    def takes_drafts(self, rt) -> bool:
        """Whether an agent may be asked to write for records of ``rt`` (the type as a record follows it) in any state."""
        return workflow_says.drafts(self, rt)

    def draft_refusal(self, member: dict, rt, rec: dict, *, prepared: bool = False, stopping: bool = False) -> str | None:
        """Why ``member`` may not say which agent writes for whoever has the record, or None. ``prepared``: for what a person's chat may do
        of it, filling in the question for them or stopping the agent. ``stopping``: of taking the agent off, which no state bars."""
        from .schema import mid_sentence
        if not workflow_says.drafts(self, rt) or not hasattr(self.records, "draft_by"):
            return f"no agent is asked to write for {mid_sentence(rt.plural)}"
        if member.get("kind") != "person" or acting.is_model(member) and not prepared:
            return "only a person asks an agent to write, on the record's page"
        why = self.assign_refusal(member, rt, rec) or ("the work on it is finished" if self.finished([rec]) else None)
        if why or stopping:
            return why
        state = rt.state_of(rec)
        return None if workflow_says.drafts(self, rt, state) else \
            f"no agent is asked to write for one that is {mid_sentence(rt.state_label(state))}"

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
            written = self.prepared_ask(member, ref)
            if written and written["ask"] == (ask.strip() or ASK):   # sent as their chat wrote it: the track says whose words they are
                self.track.append(member, "record.ask_written_in_chat", ref, cause=seq, data={"agent": agent})
            self._keep_asks(member, ref)
            return live_of(self).comment(member, ref, f"@{agent} {ask.strip() or ASK}{others}", cause=seq)

    def prepare_agent_ask(self, member: dict, ref: str, agent: str, ask: str = "") -> str:
        """Keep the question for ``agent`` as ``member``'s own, to fill in the box of the record's page. Nothing is asked, told or written
        on the record. Returns the record."""
        from .hub import Invalid
        ref = self.resolve_ref(ref) or ref
        self._to_draft(member, ref, prepared=True)
        agent = str(agent or "").removeprefix("member:")
        if agent not in {m["id"] for m in self.draft_agents(ref)}:
            raise Invalid("Choose one of the agents that can open this record.")
        if len(ask or "") > ASK_MOST:
            raise Invalid(f"what is asked is at most {ASK_MOST} characters")
        self._keep_asks(member, ref, {"ref": ref, "agent": agent, "ask": (ask or "").strip() or ASK})
        return ref

    def prepared_ask(self, member: dict, ref: str) -> dict | None:
        """The question ``member``'s chat filled in for the record and they have not sent: ``{ref, agent, ask}``."""
        return next((x for x in self._asks(member) if x["ref"] == ref), None)

    def _asks(self, member: dict) -> list[dict]:
        return list(((self.db.members.get(member["id"]) or {}).get("prefs") or {}).get("agent_asks") or [])

    def _keep_asks(self, member: dict, ref: str, row: dict | None = None) -> None:
        was = self._asks(member)
        now = [x for x in was if x["ref"] != ref] + ([row] if row else [])
        if now != was:
            with self.db:
                self.db.members.update({"_id": member["id"]}, {"$set": {"prefs.agent_asks": now[-PREPARED_MOST:]}})

    def drop_agent(self, member: dict, ref: str) -> None:
        """No agent writes for the record any more. What one wrote stays in its comments."""
        ref = self.resolve_ref(ref) or ref
        with self.db:
            was = self._to_draft(member, ref, prepared=True, stopping=True)["meta"].get("agent")
            if was:
                self.records.draft_by(*ref.split("/", 1), None)
                self.track.append(member, "record.drafts", ref, data={"from": was, "to": None})

    def _to_draft(self, member: dict, ref: str, *, prepared: bool = False, stopping: bool = False) -> dict:
        """The record as it is kept, for one who may say which agent writes for it."""
        from .hub import Denied, Invalid, NotFound
        rec = self.records.read(*ref.split("/", 1)) if "/" in ref else None
        if not rec:
            raise NotFound(f"there is no {ref}")
        rt = self.type_for(self._type(rec["resourceType"]), rec)
        self._check_reach_before(member, rt, ref, rec)
        why = self.draft_refusal(member, rt, rec, prepared=prepared, stopping=stopping)
        if why:
            raise (Invalid if self.deleted_mark(rec) else Denied)(f"You cannot say which agent writes for this: {why}")
        return rec
