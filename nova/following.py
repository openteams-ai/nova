"""Following a record: a person is told when someone else moves, comments on or changes a record they follow.

A person follows a record by asking (the Follow button on its page), by commenting on it, by being given work on it by name
(``assigned``: ``Engine.told_of_work``; not when they had unfollowed it), or because a field of it names
them and its type says that field's people follow (``followers = ["owner", "reviewer"]``, see ``nova/schema.py``). They
stop with Unfollow, which also stops a type's ``followers`` naming them. Only people follow: an agent is given work, never
a record to keep an eye on. What they chose is kept in ``follows`` (``nova/db.py``), one row each for ``how``: ``asked``,
``commented`` (the follow came with a comment; a person's own choice, once made, is never undone by commenting again),
``assigned`` or ``off``.

A move, a comment, a reply or a change by someone else tells each follower once. The notice is the one the inbox already
has (a notice on a run of its own, the built-in ``follow-notice`` workflow, as a mention is): one open notice for each
follower and record, which counts repeats ("ENX-12: 3 changes") rather than piling up, until the person acknowledges it.
It names the record by its key and says nothing of what changed: not the old or the new value, not the comment, not the
state it moved to. Whoever opens the record sees what they may read of it.

Whoever may no longer read the record (their role or grant, or its subject's directive) is not told, and is not asked
again: a person who follows a record they may not read says nothing to anyone. Email stays with the outbox connectors;
nothing here sends any.

Every follow and unfollow, and every change that told someone, is on the track (``follow.added``, ``follow.removed``,
``follow.told``: who was told, never what changed).
"""

from __future__ import annotations

from . import schema
from .hub import Denied, NotFound
from .store import utcnow
from .workflows import acts_only_source

FOLLOW_WORKFLOW = "follow-notice"
FOLLOW_SOURCE = acts_only_source(
    FOLLOW_WORKFLOW, "A record you follow", "A record someone follows was moved, commented on or changed by someone else.",
    "look", "See what changed")


def changes_words(n: int) -> str:
    return f"{n} change" + ("" if n == 1 else "s")


class Following:
    def __init__(self, hub):
        self.hub = hub
        self.db = hub.db

    def may_read(self, member: dict, ref: str) -> bool:
        """Whether ``member`` may read ``ref`` now, as a mention asks it (``Mentions.may_see``: its data class, and no
        directive of its subject's keeping it from them)."""
        from .mentions import mentions_of
        return mentions_of(self.hub).may_see(member, ref)

    # ------------------------------------------------------------------ who follows
    def _type_followers(self, ref: str, rec: dict | None) -> set[str]:
        """The ids the record's own fields name, as its type's ``followers`` say."""
        rtype, rid = ref.split("/", 1)
        rt = self.hub.record_type(rtype)
        if not rt or not rt.followers:
            return set()
        rec = rec if rec is not None else self.hub.records.read(rtype, rid)
        out: set[str] = set()
        for path in rt.followers:
            for got in schema.get(rec or {}, path):
                for v in got if isinstance(got, list) else [got]:
                    if isinstance(v, str) and v:
                        out.add(v.removeprefix("member:"))
        return out

    def _chosen(self, ref: str) -> dict[str, str]:
        return {r["member"]: r["how"] for r in self.db.follows.find({"ref": ref})}

    def following_ids(self, ref: str, rec: dict | None = None) -> set[str]:
        """The ids of those who follow ``ref`` now, whether or not they may still read it."""
        chosen = self._chosen(ref)
        return ({m for m, how in chosen.items() if how != "off"}
                | {m for m in self._type_followers(ref, rec) if chosen.get(m) != "off"})

    def is_following(self, member: dict, ref: str, rec: dict | None = None) -> bool:
        return member["id"] in self.following_ids(ref, rec)

    def followers(self, ref: str, rec: dict | None = None) -> list[dict]:
        """The people who follow ``ref`` and may read it now: active people, no agents."""
        out = []
        for mid in sorted(self.following_ids(ref, rec)):
            try:
                m = self.hub.member(mid)
            except NotFound:
                continue
            if m.get("kind") == "person" and m.get("status") == "active" and self.may_read(m, ref):
                out.append(m)
        return out

    # ------------------------------------------------------------------ following and stopping
    def _require_record(self, member: dict, ref: str) -> None:
        rtype, rid = ref.split("/", 1)
        self.hub.require_there(member, ref)
        if self.hub.record_type(rtype) is None or self.hub.records.read(rtype, rid) is None:
            raise NotFound(f"there is no record {ref}")
        if not self.may_read(member, ref):
            raise Denied("you may not read this record, so you cannot follow it")

    def follow(self, member: dict, ref: str, how: str = "asked", by: dict | None = None) -> bool:
        """``member`` follows ``ref``. Returns whether it changed anything. A person who may read it; never an agent.
        ``by``: who made them follow it (whoever gave them work, or the automation that did), the actor on the track."""
        if member.get("kind") != "person":
            raise Denied("an agent does not follow records: only people do")
        self._require_record(member, ref)
        if member["id"] in self.following_ids(ref):
            return False
        self._set(member, ref, how)
        self.hub.track.append(by or member, "follow.added", ref, data={"member": member["id"], "how": how})
        return True

    def unfollow(self, member: dict, ref: str) -> bool:
        """``member`` stops following ``ref`` (and a type's ``followers`` stop naming them). Whether it changed anything."""
        if member.get("kind") != "person":
            raise Denied("an agent does not follow records: only people do")
        if member["id"] not in self.following_ids(ref):
            return False
        self._set(member, ref, "off")
        self.hub.track.append(member, "follow.removed", ref, data={"member": member["id"]})
        return True

    def _set(self, member: dict, ref: str, how: str) -> None:
        mid = f"{member['id']}|{ref}"
        self.db.follows.replace({"_id": mid, "member": member["id"], "ref": ref, "how": how, "at": utcnow()})

    # ------------------------------------------------------------------ telling followers
    def commented(self, actor: dict, ref: str, cause: int | None = None) -> None:
        """``actor`` commented on ``ref``: a person follows it with their comment (unless they chose already), and
        the others who follow are told."""
        if actor.get("kind") == "person" and actor["id"] not in self._chosen(ref) and self.may_read(actor, ref):
            self._set(actor, ref, "commented")
            self.hub.track.append(actor, "follow.added", ref, cause=cause, data={"member": actor["id"], "how": "commented"})
        self.changed(actor, ref, cause=cause)

    def changed(self, actor: dict, ref: str, rec: dict | None = None, cause: int | None = None, besides=()) -> list[str]:
        """``ref`` was moved, commented on or changed by ``actor``: each follower but ``actor`` who may read it is told,
        once (an open notice counts it). ``besides``: the ids of those told of this very change already, in other words
        (it gave them the record: ``nova/given.py``). Returns the ids of the notices told."""
        told, items = [], []
        for m in self.followers(ref, rec):
            if m["id"] == actor.get("id") or m["id"] in besides:
                continue
            told.append(m["id"])
            items.append(self._tell(actor, ref, m, cause))
        if told:
            self.hub.track.append(actor, "follow.told", ref, cause=cause, data={"told": told})
        return items

    def _named(self, ref: str) -> str:
        """How a notice names the record: its key, else its type and id; never its title (a value people change). A definition's or a
        module's by its id, which is what people know it by: its record's key is shown nowhere (``Hub.key_shown``)."""
        rtype, rid = ref.split("/", 1)
        rt = self.hub.record_type(rtype)
        return (None if self.hub.definition_of(ref) or self.hub.module_at(ref) else self.hub.key_of(ref)) or f"{rt.label if rt else rtype} {rid}"

    def _tell(self, actor: dict, ref: str, m: dict, cause: int | None) -> str:
        from .engine import _item_doc, _new_id, home_run
        hub, name = self.hub, self._named(ref)
        prior = self.db.items.find_one({"kind": "notice", "assignee": m["id"], "output.follows": ref,
                                        "status": {"$in": ["open", "claimed"]}})
        if prior:
            n = int(prior.get("repeats") or 1) + 1
            self.db.items.set(prior["_id"], {"title": f"{name}: {changes_words(n)}", "repeats": n, "cause": cause,
                                             "output": self._output(ref, name, n), "updated_at": utcnow()})
            return prior["_id"]
        run_id = home_run(hub, FOLLOW_WORKFLOW, title=f"A record you follow: {name}", started_by=actor.get("id") or "hub",
                          cause=cause, record=ref, ctx={"follows": ref})
        item_id = _new_id("item")
        self.db.items.insert(_item_doc(
            hub, id=item_id, run_id=run_id, step_id="look", kind="notice", role=None, assignee=m["id"],
            persons_only=1, status="open", cause=cause, title=f"{name}: {changes_words(1)}", repeats=1,
            output=self._output(ref, name, 1)))
        return item_id

    @staticmethod
    def _output(ref: str, name: str, n: int) -> dict:
        return {"summary": f"{name} has {changes_words(n)} since you last looked. Open it to see what changed.",
                "follows": ref}


def following_of(hub) -> Following:
    f = getattr(hub, "_following", None)
    if f is None:
        f = hub._following = Following(hub)
    return f
