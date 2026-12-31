"""Dropping a revision opened by mistake.

A record in use (a released document) that is opened for revision is a draft again, while its version in use stays in use. When it
should not have been opened, the draft is dropped: the version in use is the record again, word for word, file for file, so the
approval given over it holds and the next revision is numbered as if this one had never been. Nothing is deleted: the draft's
versions, its work and its comments stay in the record's history, with who dropped it and why.

A type allows it in its lifecycle (``drop_revision``, contract 1.116): the states a revision is dropped from, who may
(``only_by``, as a move's), and the notes that are emptied with it (``clear``: what had asked for the revision). It is a person's act,
never an agent's: it puts a version into force. What the draft had started ends with it: its workflow's run and any other work
about the record whose workflow is not for a record in use (``trigger.where``), and the links made by hand since are as they were
when it was opened. A module ends what is its own by a workflow that listens for it: the record's ``record.updated`` event says
``event.dropped``.

Mixed into Hub."""
from __future__ import annotations

from . import acting, hooks, schema
from .places import kept_where
from .store import ASC, DESC


class DropRevisionMixin:
    DROP_WHY_MAX = 480   # characters of a reason: with the words before it, what the comment of a version keeps

    def droppable(self, rt, rec: dict | None) -> dict | None:
        """The version in use (its row) that comes back when the revision ``rec`` is dropped, or None: its type drops none, it
        is in no state one is dropped from, or it was never in use. What the workflow that opened the revision wrote before it moved
        the record (``_opening``) is no part of what was in use."""
        lc = (rt.lifecycle if rt is not None else None) or {}
        says = lc.get("drop_revision")
        if not says or not rec or rt.state_of(rec) not in says["from"] or self.out_of_use(rt, [rec["id"]]):
            return None
        ref = f"{rt.id}/{rec['id']}"
        run, began = self._opening(ref, self._left_use(rt, ref))
        rows = self.db.record_versions.find({"type": rt.id, "id": rec["id"], f"data.{lc['path']}": lc["in_use"]}, sort=[("version", DESC)])
        return next((v for v in rows if not (run and v.get("run_id") == run and (v.get("via") or -1) >= began)), None)

    def _left_use(self, rt, ref: str) -> dict:
        """The event of the record's last move out of use: it opened the revision being written. ({} when the track has none.)"""
        return self.db.events.find_one({"subject": {"$in": self.refs_of(ref)}, "action": "record.transitioned", "data.from": rt.lifecycle["in_use"]},
                                       sort=[("seq", DESC)], fields=["seq", "cause", "run_id"]) or {}

    def _opening(self, ref: str, left: dict) -> tuple[str | None, int]:
        """``(the run, the event that set it going)`` when a workflow opened the revision: what its automations wrote on the way out
        (the next number, the dates emptied) they wrote before the record moved, so while it still said it was in use. No approval
        was given over that. ``(None, 0)`` when a person moved it: what the workflow writes then comes after."""
        run, seq = left.get("run_id"), left.get("cause")   # (the write that moved it)
        if not run:
            return None, 0
        step = "record.updated"   # that write, then each automation of the edge before it, back to what set the first of them going
        while (e := self.db.events.find_one({"seq": seq}, fields=["seq", "action", "run_id", "cause"])) and e["action"] == step \
                and e.get("run_id") == run and isinstance(e.get("cause"), int) and e["cause"] < e["seq"]:
            seq, step = e["cause"], "action.ran"
        return run, seq if isinstance(seq, int) else left["seq"]

    def drop_refusal(self, member: dict, ref: str, *, prepared: bool = False) -> str | None:
        """Why ``member`` may not drop the revision ``ref`` is now, in words, or None. ``drop_revision`` checks the same. ``prepared``: asked
        only to point their chat to the button, which a person presses."""
        from .hub import HubError
        rec = self.records.read(*ref.split("/", 1))
        if rec is None:
            return "it is not there"
        try:
            self._check_droppable(member, self.type_for(self._type(rec["resourceType"]), rec), rec, prepared=prepared)
        except HubError as exc:
            return "; ".join(getattr(exc, "problems", None) or []) or str(exc)
        return None

    def _check_droppable(self, member: dict, rt, rec: dict, *, prepared: bool = False) -> tuple[dict, dict]:
        """``(the record as it would be, the row of its version in use)``; refused in words, unless ``member`` may drop it now."""
        from .hub import Denied, Invalid
        self.refuse_deleted(rec)
        row = self.droppable(rt, rec)
        if row is None:
            raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} that is {schema.mid_sentence(rt.state_label(rt.state_of(rec)))} "
                          f"has no revision to drop" if rt.lifecycle else "it has no revision to drop")
        if member.get("kind") != "person" or member.get("status") != "active" or not prepared and (acting.is_model(member) or acting.cause()):
            raise Denied("only a person drops a revision, never an agent: it puts the version in force back")
        if not self.listed(member, "move", rec):
            raise Denied(self._who_words("move", self.lists_or_none(rt.id, rec), f"dropping a revision of {schema.with_article(schema.mid_sentence(rt.label))}"))
        if limited := self.change_limit_refusal(member, rec, "drop its revision"):
            raise Denied(limited)
        who = self.who_only(member, rt, rt.lifecycle["drop_revision"]["only_by"], rec)
        if who:
            raise Denied(f"only the {who} may drop a revision of it")
        after = self._as_in_use(rt, rec, row["data"])
        if rt.package and (why := self.package_refusal(member, f"{rt.id}/{rec['id']}", after, rt.lifecycle["in_use"])):
            raise Invalid(why)
        self._check_package_lock(rt, rec, after, member, None)
        self._check_unique(rt, after, rec, member)   # a number or a title the draft had let go of may be another's by now
        self._check_record(rt, after, after, member)
        return after, row

    @staticmethod
    def _as_in_use(rt, rec: dict, was: dict) -> dict:
        """``rec`` saying what its version in use (``was``) says: where it is kept is no part of what it says, so it stays where it
        is now, and what the type clears with a revision is empty."""
        after = {**{k: v for k, v in was.items() if k != "meta"}, **{k: rec[k] for k in ("resourceType", "id", "meta") if k in rec}}
        after = kept_where(rt, after, rec)
        for n in rt.lifecycle["drop_revision"]["clear"]:
            after = schema.put(after, rt.field(n)["path"], None)
        return {k: v for k, v in after.items() if v is not None}

    def drop_revision(self, member: dict, ref: str, why: str, *, expected_version: str | None = None) -> dict:
        """Drop the revision the record ``ref`` is being written as, for the reason ``why``: its version in use is the record again,
        in a version of its own. ``expected_version``: the version the person read, so that nothing someone wrote since is dropped
        unseen. On the track it is an update and a move whose data says ``dropped``: ``{why, version (the draft's last), in_use
        (the version that is back), opened (the event that opened the revision)}``. Returns the record as the member may read it."""
        from .hub import Conflict, Denied, Invalid, NotFound
        ref = self.resolve_ref(ref) or ref
        rtype, _, rid = ref.partition("/")
        why = " ".join(str(why or "").split())
        rec = self.read_record(member, ref, raw=True)   # refused as opening it is
        rt = self.type_for(self._type(rtype), rec)
        try:
            self._check_droppable(member, rt, rec)
        except Denied as exc:
            said = str(exc)
            self.db.surviving(lambda: self.track.append(member, "access.denied", ref, data={"what": "drop a revision", "why": said}))
            raise
        if not why:
            raise Invalid("Say why the revision is dropped: the reason is kept with the record.")
        if len(why) > self.DROP_WHY_MAX:
            raise Invalid(f"The reason is at most {self.DROP_WHY_MAX} characters.")
        for commit in hooks.commits(self.pack):   # what people have typed in an open file is a version of the draft first, as before a move
            commit(self, member, ref)
        with self.db:
            rec = self.records.read(rtype, rid)
            if not rec:
                raise NotFound(f"there is no {ref}")
            now = str((rec.get("meta") or {}).get("versionId", ""))
            if expected_version is not None and str(expected_version) != now \
                    and not self._only_own_office_saves(member, rtype, rid, expected_version):
                raise Conflict(f"This record was changed since you read it (it is now version {now}). Nothing was dropped: "
                               f"open it again, then drop the revision.")
            after, row = self._check_droppable(member, rt, rec)
            path, live, said = rt.lifecycle["path"], rt.lifecycle["in_use"], f"Revision dropped: {why}"
            left = self._left_use(rt, ref)
            new = self.records.update(rt.id, rid, after)
            self.records.person_acted(ref)
            self._write_version(rt, new, member, None, comment=said)
            changed = sorted(k for k in set(rec) | set(new) if k != "meta" and rec.get(k) != new.get(k))
            ev = self.track.append(member, "record.updated", ref, data={"changed": changed})
            ev = self.track.append(member, "record.transitioned", ref, cause=ev, data={
                "from": schema.first(rec, path), "to": live, "comment": said,
                "dropped": {"why": why, "version": row_version(now), "in_use": row["version"], "opened": left.get("seq")}})
            if left.get("seq"):
                self._links_since(member, rt, ref, left["seq"], ev)
            self._end_work_of(member, rt, ref, rec, new, ev)
            if (rt.workflow or {}).get("id") and self.record_workflow(rt) == rt.workflow["id"]:
                self._pick_up(rt, ref, new, member, ev, again=True)
            self.engine.on_record("updated", rt, new, rec, member, ev, event={"dropped": True})
            self.following.changed(member, ref, new, cause=ev)
        return self.redact(member, new)

    def _links_since(self, member: dict, rt, ref: str, since: int, cause: int) -> None:
        """The links people made from the record by hand, as they were at the event ``since``: one made after it is taken off, one
        taken off after it is back. (What its fields and its text link follows from what they say.)"""
        first: dict[tuple, str] = {}   # what was done first to each of them says whether it was there
        for e in self.db.events.find({"subject": {"$in": self.refs_of(ref)}, "action": {"$in": ["record.linked", "record.unlinked"]},
                                      "seq": {"$gt": since}}, sort=[("seq", ASC)]):
            d = e.get("data") or {}
            if d.get("to"):   # (the other end's own line names where it is from)
                first.setdefault((d["rel"], d["to"]), e["action"])
        for (rel, to), did in first.items():
            key = f"{ref}|{rel}|{to}"
            there = self.db.links.get(key)
            make = did == "record.unlinked"
            if make == bool(there) or there and not there.get("hand") or make and self.records.read(*to.split("/", 1)) is None:
                continue
            if make:
                self.db.links.insert({"_id": key, "from_ref": ref, "rel": rel, "to_ref": to, "hand": True})
            else:
                self.db.links.delete({"_id": key})
            self._note_link(member, rt, "record.linked" if make else "record.unlinked", ref, rel, to, cause)

    def _end_work_of(self, member: dict, rt, ref: str, draft: dict, rec: dict, cause: int) -> None:
        """The work on the dropped draft ends: its own workflow's runs, and each other run about the record whose workflow is for a
        record as the draft was and not as it is now (``trigger.where``: filling in a draft). What goes on beside it only
        withdraws what no longer holds, as after any move."""
        own, why = self.own_workflows(rt), "the revision was dropped"
        for r in self.db.runs.find({"record": ref, "status": "running"}, fields=["id", "workflow_id", "version"]):
            wf = self.workflow_of(r)[0]
            if r["workflow_id"] in own or wf.where and self.engine._where_holds(wf, draft) and not self.engine._where_holds(wf, rec):
                self.engine.stop(member, r["id"], why, cause)
        self._others_follow_move(rt, ref, member, None, rt.state_of(rec), cause)


def row_version(said: str) -> int | None:
    return int(said) if said.isdigit() else None
