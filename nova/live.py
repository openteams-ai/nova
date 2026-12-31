"""Live co-editing of formatted text, comments anchored in it, and comparing and restoring versions.

A record type opts a markdown field in with ``live = true``. Everyone who may write the record and opens it to edit
joins one *session* for that field (``live_sessions``): the text as it stands, a sequence number, and who is in it.
Each change is an operation (``ot``) tagged with the sequence number it was made on. The server transforms it past
every operation logged since (``live_ops``), applies it, numbers it, and wakes everyone waiting for news. Clients wait
for news with a long poll; an operation is acknowledged by coming back in that ordered stream, so a client that lost
its connection sends its unacknowledged operation again, with the same id, and the server keeps it once.

The record itself changes only at a *checkpoint*: when the last editor leaves, after two quiet minutes, or when
someone presses Done. A checkpoint is one version, made through ``Hub.update_record``, that names everyone who wrote
it (its ``authors``), so a review's "not by the record's editors" counts each of them. A change made to the record
outside the session (a form, an import, a workflow) is merged into the session as one more operation; a record that
was locked meanwhile (sent for review) ends the session, and its editors are told and keep what they wrote.

Whoever may write the record may edit; the check is made on every operation, so a grant taken away mid-session stops
the next keystroke. Whoever may read it may watch, and may comment: reading a page is enough to comment on it (no
separate grant), and resolving a comment is for its author or anyone who may write the page. A comment is open or
resolved, and goes from one to the other by its own small workflow (:data:`COMMENT_SHAPE`, ``Live.move``).
"""

from __future__ import annotations

import difflib
import re
import threading
import time

from . import ids as newid
from . import acting, keep, ot, schema, visibility
from .hub import Conflict, Denied, Invalid, NotFound
from .store import DuplicateKey, utcnow
from .view_records import is_view_type
from .workflows import Step, Workflow

PRESENCE_TIMEOUT = 60      # seconds without a word from an editor before they are taken out of the session
IDLE_CHECKPOINT = 120      # seconds without a change before what was written is saved as a version
POLL_WAIT = 25             # how long a long poll is held
MAX_TEXT = 400_000         # characters a live text may grow to
MAX_OP_PARTS = 2000


# A comment's own workflow: its two states and the moves between them, in the shape a workflow of states and edges compiles
# to (``Workflow.shape``). It is Nova's and fixed: a comment is no record, so no run walks it and nobody proposes a change
# to it. ``Live.move`` takes its edges, and the comment keeps the ones it took (``moves``).
COMMENT_SHAPE = {
    "start": {"id": "start", "label": "Written", "to": "open", "do": [{"id": "told"}], "steps": ["told"]},
    "states": [
        {"id": "open", "label": "Open", "tone": "active", "work": [], "out": ["resolve"],
         "help": "It waits for an answer, a change, or someone to say it is settled. Whoever wrote it, or may change the record, "
                 "resolves it."},
        {"id": "resolved", "label": "Resolved", "tone": "done", "terminal": True, "work": [], "out": ["reopen"],
         "help": "It is settled, and folded away on the record. The same people may reopen it, and a person's reply reopens it "
                 "too; the reply of an agent that reads the internet does not."}],
    "edges": [{"id": "resolve", "label": "Resolve", "from": "open", "to": "resolved"},
              {"id": "reopen", "label": "Reopen", "from": "resolved", "to": "open", "do": [{"id": "told"}], "steps": ["told"]}]}
COMMENT_EDGES = {x["id"]: x for x in COMMENT_SHAPE["edges"]}
COMMENT_WORKFLOW = "comment"   # the id its page has


def comment_workflow() -> Workflow:
    """A comment's own workflow, for the page that draws it. Its one automation is Told: whoever a comment, or a reply, names
    with ``@`` gets a notice (``Mentions``; the run the notice hangs on is of the workflow ``mention``)."""
    return Workflow(id=COMMENT_WORKFLOW, title="Comment", record=None, event=None, inputs=[], shape=COMMENT_SHAPE,
                    summary="A comment on a record is open or resolved. Whoever it names with @, or a reply to it does, is "
                            "told: a notice in their Your work, which leads to the comment.",
                    steps=[Step(id="told", title="Told: whoever is named with @", kind="automation")])


def names(people: list[str]) -> str:
    """"Jo", "Jo and Noor", "Jo, Noor and Sam"."""
    people = [p for p in people if p]
    if len(people) <= 1:
        return "".join(people)
    return ", ".join(people[:-1]) + " and " + people[-1]


def color_of(mid: str) -> int:
    """Which of the avatar colours a member has (the same one the pages give their avatar)."""
    return sum(map(ord, mid)) % 8


def live_fields(rt) -> list[dict]:
    return [f for f in (rt.fields if rt else []) if f.get("live") and f["type"] == "markdown"
            and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", f["path"])]


class Live:
    """The live sessions of one hub. ``hub.live`` (made on first use) is the one the pages use."""

    def __init__(self, hub, clock=time.time):
        self.hub = hub
        self.db = hub.db
        self.clock = clock
        self._conds: dict[str, threading.Condition] = {}
        self._locks: dict[str, threading.RLock] = {}
        self._guard = threading.Lock()

    # ------------------------------------------------------------------ helpers
    def _cond(self, sid: str) -> threading.Condition:
        with self._guard:
            c = self._conds.get(sid)
            if c is None:
                c = self._conds[sid] = threading.Condition(threading.Lock())
            return c

    def _lock(self, sid: str) -> threading.RLock:
        with self._guard:
            lk = self._locks.get(sid)
            if lk is None:
                lk = self._locks[sid] = threading.RLock()
            return lk

    def _wake(self, sid: str) -> None:
        c = self._cond(sid)
        with c:
            c.notify_all()

    @staticmethod
    def sid(ref: str, field: str) -> str:
        return f"{ref}#{field}"

    def _field(self, ref: str, field: str, member: dict | None = None):
        rtype = ref.split("/", 1)[0]
        rt = self.hub.record_type(rtype)
        if not rt:
            raise NotFound(f"there is no record type {rtype}")
        f = next((f for f in live_fields(rt) if f["name"] == field), None)
        if f is None:
            raise Invalid(f"{rt.label}: {field!r} is not edited live")
        if member is not None and f in visibility.hidden_fields(self.hub, member, rt, where=ref):
            why = f" (it is {rt.field_class(f)})" if f.get("data_class") else ""
            raise Denied(f"{member.get('name', 'they')} may not read {schema.mid_sentence(rt.label)} {f['label']}{why}")
        if member is not None:
            self._reached(member, ref, f"edit this {schema.mid_sentence(rt.label)}")
        return rt, f

    def _reached(self, member: dict, ref: str, what: str) -> None:
        """The record is in the member's reach (a scope they are in, and no limit that keeps it from them), on every operation of a
        session, as the grant is asked on every one: whoever is kept out is out of the session at once. Denied in words."""
        self.hub.require_there(member, ref)
        if self.hub.anyone_kept_out():
            rec = self.hub.records.read(*ref.split("/", 1))
            if rec:
                self.hub._require_reach(member, rec, what)

    def _still(self, mid: str, ref: str) -> dict | None:
        """The member, if they may still change the record: what they wrote is saved in their name only then."""
        try:
            m = self.hub.member(mid)
        except NotFound:
            return None
        return m if self.hub.may(m, "edit", ref) else None

    def _shut_out(self, member: dict, ref: str) -> bool:
        """Whether a limit on changing the record (``nova/limits.py``) keeps the member, who may read it, from writing it."""
        return self.hub.anyone_kept_out() and bool(self.hub.change_limit_refusal(member, self._record(ref)))

    def _record(self, ref: str) -> dict:
        rec = self.hub.records.read(*ref.split("/", 1))
        if not rec:
            raise NotFound(f"there is no {ref}")
        return rec

    @staticmethod
    def _text(rec: dict, f: dict) -> str:
        v = rec.get(f["path"])
        return v if isinstance(v, str) else ""

    @staticmethod
    def _version(rec: dict) -> str:
        return str((rec.get("meta") or {}).get("versionId", ""))

    def _locked_state(self, rt, rec) -> str | None:
        lc = rt.lifecycle
        if not lc:
            return None
        st = schema.first(rec, lc["path"])
        return st if st in lc.get("locked", []) else None

    def _name(self, mid: str) -> str:
        try:
            return self.hub.member(mid)["name"]
        except NotFound:
            return mid

    def _framed(self, member: dict, ref: str, rec: dict | None = None) -> bool:
        """Whether the words of this record are framed for this member: an agent, and a record marked as kept from
        an answer written after outside words were read (``keep.framed_for``). A person: no, and no read to say so."""
        if member.get("kind") != "agent":
            return False
        rec = rec or self.hub.records.read(*ref.split("/", 1))
        return bool(rec) and keep.is_framed_for(member, rec)

    def _may_edit(self, member: dict, rt, rec) -> str | None:
        """Why this member may not edit now, or None."""
        if member.get("kind") not in ("person", "agent"):
            return "only people and agents edit"
        if self._framed(member, f"{rt.id}/{rec['id']}", rec):  # it would be editing a view it is given framed
            return ("it holds words an agent wrote after reading the web, which an agent is given framed as content "
                    "to read: a person edits it")
        if not self.hub.listed(member, "edit", rec):
            return f"you may read {schema.mid_sentence(rt.plural)} but not change them"
        if why := self.hub.change_limit_refusal(member, rec):
            return why
        # refused whenever the save would refuse it for a lock (its own locked state, a package that holds it), in the
        # save's own words: what reopens it is the workflow it follows's
        return self.hub.edit_lock_refusal(member, rt, rec)

    def _members(self, s: dict) -> list[dict]:
        return [{"id": mid, "name": p.get("name", mid), "color": color_of(mid), "caret": p.get("caret"),
                 "end": p.get("end"), "since": p.get("joined")}
                for mid, p in sorted((s.get("members") or {}).items(), key=lambda kv: kv[1].get("joined", 0))]

    def _state(self, s: dict | None, *, mode: str, rec: dict | None = None, f: dict | None = None,
               viewer: dict | None = None) -> dict:
        """The state as ``viewer`` is given it: for an agent and a record kept from words written after outside ones
        were read, the text is framed and the mode is watch (an agent never edits a framed view)."""
        if s is None:
            out = {"mode": mode, "active": False, "seq": 0, "text": self._text(rec, f) if rec else "",
                   "version": self._version(rec) if rec else "", "members": [], "pv": 0}
        else:
            out = {"mode": mode, "active": True, "session": s["_id"], "seq": s["seq"], "text": s["text"],
                   "version": s["base_version"], "members": self._members(s), "pv": s.get("pv", 0),
                   "dirty": s["text"] != s["base_text"], "contributors": list(s.get("contributors") or [])}
        ref = s["ref"] if s else (f"{rec['resourceType']}/{rec['id']}" if rec else None)
        if viewer is not None and ref and self._framed(viewer, ref, rec):
            rec = rec or self._record(ref)
            out["text"] = keep.framed_words(viewer, rec, out["text"])
            out["mode"] = "watch"
        if viewer is not None and ref:
            out["text"] = self._told_text(viewer, ref, out["text"])
        return out

    def _told_text(self, viewer: dict, ref: str, text: str) -> str:
        """The text as ``viewer`` is given it: a link to a record they may not open reads "Not shown", in as many characters as it has, since all
        who have the text open count their places in the same one. What they type goes in beside it, and it stays."""
        if "[[" not in text:
            return text
        rt = self.hub.record_type_for_reading(ref.partition("/")[0])
        return visibility.text_told(self.hub, rt, text, visibility.shut_to(self.hub, viewer), as_long=True)

    def session(self, ref: str, field: str) -> dict | None:
        return self.db.live_sessions.get(self.sid(ref, field))

    def editing(self, ref: str) -> list[dict]:
        """Who is editing the record live now, across its fields (for "Jo is editing" on the page)."""
        seen, out = set(), []
        for s in self.db.live_sessions.find({"ref": ref}):
            for m in self._members(s):
                if m["id"] not in seen:
                    seen.add(m["id"])
                    out.append(m)
        return out

    # ------------------------------------------------------------------ joining and leaving
    def join(self, member: dict, ref: str, field: str) -> dict:
        """Open the field to edit together (or, for someone who may only read it, to watch). The state to start
        from: the text, its sequence number, and who else is in."""
        rt, f = self._field(ref, field, member)
        self.hub.require_listed(member, "view", ref, f"read {self.hub.records_words(rt.id)}")
        sid = self.sid(ref, field)
        with self._lock(sid):
            rec = self._record(ref)
            why = self._may_edit(member, rt, rec)
            s = self.db.live_sessions.get(sid)
            if why:
                out = self._state(s, mode="watch", rec=rec, f=f, viewer=member)
                out["why"] = why
                return out
            now = self.clock()
            if s is None:
                s = {"_id": sid, "ref": ref, "field": field, "base_version": self._version(rec),
                     "base_text": self._text(rec, f), "base_seq": 0, "text": self._text(rec, f), "seq": 0,
                     "members": {}, "contributors": [], "pv": 0, "started": utcnow(), "last_op": now,
                     "checkpoints": 0}
                try:
                    self.db.live_sessions.insert(s)
                except DuplicateKey:  # another worker started it a moment ago
                    s = self.db.live_sessions.get(sid)
            else:
                s = self._sync_outside(s, rt, f) or s
                if s.get("ended"):
                    return {**self._state(None, mode="watch", rec=self._record(ref), f=f, viewer=member),
                            "why": s["ended"]}
            first = member["id"] not in (s.get("members") or {})
            self.db.live_sessions.update({"_id": sid}, {
                "$set": {f"members.{member['id']}": {"name": member["name"], "joined": now, "seen": now,
                                                      "caret": None, "end": None}},
                "$inc": {"pv": 1}})
            if first:
                self.hub.track.append(member, "live.joined", ref, data={"field": field})
            s = self.db.live_sessions.get(sid)
        self._wake(sid)
        return self._state(s, mode="edit")

    def watch(self, member: dict, ref: str, field: str) -> dict:
        """The session as it stands, for someone reading the page while others edit it (nothing joined)."""
        rt, f = self._field(ref, field, member)
        self.hub.require_listed(member, "view", ref, f"read {self.hub.records_words(rt.id)}")
        s = self.session(ref, field)
        return self._state(s, mode="watch", rec=None if s else self._record(ref), f=f, viewer=member)

    def leave(self, member: dict, ref: str, field: str) -> dict:
        """Out of the session (the tab closed, or the editor left the page). The last one out saves."""
        sid = self.sid(ref, field)
        with self._lock(sid):
            s = self.db.live_sessions.get(sid)
            if not s or member["id"] not in (s.get("members") or {}):
                return {"left": True}
            self.db.live_sessions.update({"_id": sid}, {"$unset": {f"members.{member['id']}": ""}, "$inc": {"pv": 1}})
            s = self.db.live_sessions.get(sid)
            saved = None
            if not s.get("members"):
                saved = self._end(s, member, "everyone left")
        self._wake(sid)
        return {"left": True, "saved": saved}

    def done(self, member: dict, ref: str, field: str) -> dict:
        """Save what has been written now, as one version, and leave."""
        sid = self.sid(ref, field)
        with self._lock(sid):
            s = self.db.live_sessions.get(sid)
            saved = self.checkpoint(s, member, "done") if s else None
        out = self.leave(member, ref, field)
        return {**out, "saved": saved or out.get("saved")}

    def _end(self, s: dict, member: dict | None, reason: str) -> int | None:
        """Save, then close the session. A session whose record was locked meanwhile closes without saving."""
        saved = None
        if not s.get("ended"):
            saved = self.checkpoint(s, member, reason)
        self.db.live_sessions.delete({"_id": s["_id"]})
        self.db.live_ops.delete({"session": s["_id"]})
        self.db.live_ended.replace({"_id": s["_id"], "reason": s.get("ended") or reason, "at": self.clock(),
                                    "text": s["text"], "seq": s["seq"]})
        return saved

    # ------------------------------------------------------------------ changes
    def submit(self, member: dict, ref: str, field: str, cid: str, base: int, op, caret=None) -> dict:
        """One change, made on the text at sequence number ``base``. Returns its sequence number. The same ``cid``
        sent twice (after a lost connection) is kept once."""
        rt, f = self._field(ref, field, member)
        sid = self.sid(ref, field)
        if not isinstance(cid, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{6,80}", cid):
            raise Invalid("an operation needs an id")
        if not isinstance(op, list) or len(op) > MAX_OP_PARTS:
            raise Invalid("an operation is a list of at most 2000 parts")
        try:
            op = ot.normalize(op)
        except ot.OTError as exc:
            raise Invalid(str(exc)) from None
        with self._lock(sid):
            rec = self._record(ref)
            why = self._may_edit(member, rt, rec)  # checked on every operation: a grant taken away stops the next one
            if why:
                self.hub.track.append(member, "access.denied", ref, data={"what": f"edit {field} live"})
                raise Denied(why)
            s = self.db.live_sessions.get(sid)
            if s is None:
                raise NotFound("the editing session ended: open the page again")
            s = self._sync_outside(s, rt, f) or s
            if s.get("ended"):
                raise Invalid(s["ended"])
            dup = self.db.live_ops.find_one({"session": sid, "cid": cid})
            if dup:
                return {"seq": dup["seq"], "duplicate": True}
            if not isinstance(base, int) or isinstance(base, bool) or base < 0 or base > s["seq"]:
                raise Invalid("the operation was made on a text the session never had: open the page again")
            for past in self.db.live_ops.find({"session": sid, "seq": {"$gt": base}}, sort="seq"):
                op, _ = ot.transform(op, past["op"])
            try:
                ot.check(op, ot.u16len(s["text"]))
                text = ot.apply(op, s["text"])
                text.encode("utf-8")
            except (ot.OTError, UnicodeEncodeError) as exc:
                raise Invalid(f"the change does not fit the text: {exc}") from None
            if len(text) > MAX_TEXT:
                raise Invalid(f"a page is at most {MAX_TEXT} characters")
            seq = s["seq"] + 1
            now = self.clock()
            self.db.live_ops.insert({"_id": f"{sid}@{seq}", "session": sid, "seq": seq, "cid": cid, "op": op,
                                     "by": member["id"], "at": now})
            members = s.get("members") or {}
            moved = {}
            for mid, p in members.items():  # everyone's caret moves with the text
                if mid == member["id"]:
                    continue
                if isinstance(p.get("caret"), int):
                    moved[f"members.{mid}.caret"] = ot.transform_index(op, p["caret"])
                if isinstance(p.get("end"), int):
                    moved[f"members.{mid}.end"] = ot.transform_index(op, p["end"])
            mine = {}
            if isinstance(caret, list) and len(caret) == 2 and all(isinstance(x, int) and 0 <= x <= ot.u16len(text)
                                                                   for x in caret):
                mine = {f"members.{member['id']}.caret": caret[0], f"members.{member['id']}.end": caret[1]}
            if member["id"] not in members:
                mine[f"members.{member['id']}"] = {"name": member["name"], "joined": now, "seen": now,
                                                   "caret": None, "end": None}
            else:
                mine[f"members.{member['id']}.seen"] = now
            done = self.db.live_sessions.find_one_and_update(
                {"_id": sid, "seq": s["seq"]},
                {"$set": {"text": text, "seq": seq, "last_op": now, **moved, **mine},
                 "$addToSet": {"contributors": member["id"]}, "$inc": {"pv": 1}})
            if done is None:  # another worker numbered an operation first: undo ours, the client sends it again
                self.db.live_ops.delete({"_id": f"{sid}@{seq}"})
                raise Conflict("the text changed as you typed: sending again")
        self._wake(sid)
        return {"seq": seq}

    def caret(self, member: dict, ref: str, field: str, at: int, end: int, seq: int) -> dict:
        """Where an editor's caret (or selection) is, in the text at ``seq``: shown to the others."""
        self._field(ref, field, member)
        sid = self.sid(ref, field)
        with self._lock(sid):
            s = self.db.live_sessions.get(sid)
            if not s or member["id"] not in (s.get("members") or {}):
                return {"ok": False}
            if not all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in (at, end, seq)):
                raise Invalid("a caret is a position in the text")
            for past in self.db.live_ops.find({"session": sid, "seq": {"$gt": seq}}, sort="seq"):
                at, end = ot.transform_index(past["op"], at), ot.transform_index(past["op"], end)
            n = ot.u16len(s["text"])
            self.db.live_sessions.update({"_id": sid}, {"$set": {
                f"members.{member['id']}.caret": min(at, n), f"members.{member['id']}.end": min(end, n),
                f"members.{member['id']}.seen": self.clock()}, "$inc": {"pv": 1}})
        self._wake(sid)
        return {"ok": True}

    def poll(self, member: dict, ref: str, field: str, since: int, pv: int = -1, wait: float = POLL_WAIT) -> dict:
        """What happened after ``since``: the operations in order (each with the id its sender gave it, which is
        how a sender knows it was kept), and who is in the session. Waits up to ``wait`` seconds for news."""
        rt, f = self._field(ref, field, member)
        self.hub.require_listed(member, "view", ref, f"read {self.hub.records_words(rt.id)}")
        sid = self.sid(ref, field)
        cond = self._cond(sid)
        deadline = self.clock() + max(0.0, min(wait, POLL_WAIT + 5))
        touched = False
        framed = self._framed(member, ref)  # an agent on a kept-outside page: the text, framed, never the raw changes
        while True:
            s = self.db.live_sessions.get(sid)
            if s is None:
                gone = self.db.live_ended.get(sid)
                text = (gone or {}).get("text")
                if framed and text:
                    text = keep.framed_words(member, self._record(ref), text)
                text = self._told_text(member, ref, text) if text else text
                return {"ended": (gone or {}).get("reason") or "the session ended", "seq": since, "text": text}
            if not touched and member["id"] in (s.get("members") or {}) and not self._shut_out(member, ref):
                self.db.live_sessions.update({"_id": sid}, {"$set": {f"members.{member['id']}.seen": self.clock()}})
                touched = True
            if since > s["seq"] or (framed and s["seq"] != since):
                return {"reset": True, **self._state(s, mode="edit", viewer=member)}
            if s["seq"] > since or s.get("pv", 0) != pv:
                break
            left = deadline - self.clock()
            if left <= 0:
                break
            with cond:
                cond.wait(min(left, 5.0))
            self._reached(member, ref, f"edit this {schema.mid_sentence(rt.label)}")   # (kept out while they waited: no word of what came)
        ops = self.db.live_ops.find({"session": sid, "seq": {"$gt": since}}, sort="seq", limit=500)
        return {"seq": ops[-1]["seq"] if ops else since, "ops": [{"seq": o["seq"], "op": o["op"], "by": o["by"],
                                                                   "cid": o["cid"]} for o in ops],
                "members": self._members(s), "pv": s.get("pv", 0), "dirty": s["text"] != s["base_text"],
                "more": bool(ops) and ops[-1]["seq"] < s["seq"]}

    # ------------------------------------------------------------------ saving
    def checkpoint(self, s: dict, member: dict | None, reason: str) -> int | None:
        """What was written since the last checkpoint, saved as one version naming everyone who wrote it. Returns
        the version, or None when nothing changed."""
        if s is None:
            return None
        sid = s["_id"]
        with self._lock(sid):
            s = self.db.live_sessions.get(sid)
            if not s or s.get("ended") or s["text"] == s["base_text"]:
                return None
            rt, f = self._field(s["ref"], s["field"])
            authors = [a for a in (s.get("contributors") or [])]
            still = [m for a in authors if (m := self._still(a, s["ref"]))]
            if not still:
                return None  # nobody who wrote it may still write it: nothing is saved in their name
            by = next((m for m in still if member and m["id"] == member.get("id")), still[0])
            authors = [m["id"] for m in still]
            comment = "Edited by " + names([self._name(a) for a in authors])
            for attempt in range(2):
                try:
                    rec = self.hub.update_record(by, s["ref"], {f["path"]: s["text"]}, comment=comment,
                                                 expected_version=s["base_version"], authors=authors)
                    break
                except Conflict:
                    if attempt:
                        raise
                    s = self._sync_outside(s, rt, f, saving=False) or s
                    if s.get("ended"):
                        return None
                except Invalid as exc:  # the record was locked meanwhile
                    self._mark_ended(s, str(exc))
                    return None
            version = int(self._version(rec) or 0)
            from .mentions import mentioned_ids
            before = set(mentioned_ids(s["base_text"]))
            if set(mentioned_ids(s["text"])) - before:  # someone was newly named in the text: tell them
                fresh = "\n".join(line for line in s["text"].splitlines()
                                   if set(mentioned_ids(line)) - before)
                self.mentions.mention(by, s["ref"], fresh, anchor=f"field:{f['name']}", quote=fresh[:500],
                                      field=f["name"], skip_refused=True)
            self.db.live_sessions.update({"_id": sid}, {"$set": {
                "base_text": s["text"], "base_version": self._version(rec), "base_seq": s["seq"], "contributors": [],
                "checkpoints": s.get("checkpoints", 0) + 1, "saved_at": utcnow(), "saved_reason": reason},
                "$inc": {"pv": 1}})
        self._wake(sid)
        return version

    def _mark_ended(self, s: dict, why: str) -> None:
        self.db.live_sessions.update({"_id": s["_id"]}, {"$set": {"ended": why}, "$inc": {"pv": 1}})
        s["ended"] = why
        self._wake(s["_id"])

    def _sync_outside(self, s: dict, rt, f, *, saving: bool = True) -> dict | None:
        """A change made to the record outside the session (a form, a workflow, an import) is merged in as one more
        operation, then saved, so the record and the session agree. Nothing anyone wrote is dropped."""
        rec = self._record(s["ref"])
        if self._version(rec) == s["base_version"]:
            return None
        if self._locked_state(rt, rec):
            st = self._locked_state(rt, rec)
            self._mark_ended(s, f"the {schema.mid_sentence(rt.label)} became {st} while you were editing: what you wrote since it "
                                f"was last saved is not saved (copy it below), and it is edited again once revised")
            return self.db.live_sessions.get(s["_id"]) or s
        ext = self._text(rec, f)
        sid = s["_id"]
        upd = {"base_version": self._version(rec)}
        if ext != s["base_text"]:
            op = ot.diff(s["base_text"], ext)
            for past in self.db.live_ops.find({"session": sid, "seq": {"$gt": s.get("base_seq", 0)}}, sort="seq"):
                op, _ = ot.transform(op, past["op"])
            text = ot.apply(op, s["text"])
            seq = s["seq"] + 1
            last = self.db.record_versions.find_one({"type": rt.id, "id": rec["id"]}, sort=[("version", -1)])
            self.db.live_ops.insert({"_id": f"{sid}@{seq}", "session": sid, "seq": seq,
                                     "cid": newid.new("outside-"), "op": op,
                                     "by": (last or {}).get("actor", ""), "at": self.clock(), "outside": True})
            # the record now says ext; what the session has beyond it is saved just below
            upd.update({"text": text, "seq": seq, "base_text": ext, "base_seq": seq})
        else:
            upd.update({"base_seq": s["seq"]} if s["text"] == s["base_text"] else {})
        upd["outside_at"] = utcnow()
        self.db.live_sessions.update({"_id": sid}, {"$set": upd, "$inc": {"pv": 1}})
        s = self.db.live_sessions.get(sid)
        if saving and s["text"] != s["base_text"]:
            self.checkpoint(s, None, "merged a change made outside")
            s = self.db.live_sessions.get(sid)
        self._wake(sid)
        return s

    def sweep(self, now: float | None = None) -> dict:
        """What time makes due: editors silent for a minute leave; text quiet for two minutes is saved; a session
        nobody is in closes. The server runs this every few seconds."""
        now = self.clock() if now is None else now
        left, saved, ended = [], [], []
        for s in self.db.live_sessions.find({}):
            sid = s["_id"]
            with self._lock(sid):
                s = self.db.live_sessions.get(sid)
                if not s:
                    continue
                gone = [mid for mid, p in (s.get("members") or {}).items()
                        if now - float(p.get("seen") or 0) > PRESENCE_TIMEOUT]
                if gone:
                    self.db.live_sessions.update({"_id": sid}, {"$unset": {f"members.{m}": "" for m in gone},
                                                                "$inc": {"pv": 1}})
                    left += [(sid, m) for m in gone]
                    s = self.db.live_sessions.get(sid)
                if not s.get("members"):
                    v = self._end(s, None, "everyone left")
                    ended.append(sid)
                    if v:
                        saved.append((sid, v))
                elif s["text"] != s["base_text"] and now - float(s.get("last_op") or 0) > IDLE_CHECKPOINT:
                    v = self.checkpoint(s, None, "quiet for two minutes")
                    if v:
                        saved.append((sid, v))
            self._wake(sid)
        for row in self.db.live_ended.find({"at": {"$lt": now - 3600}}):
            self.db.live_ended.delete({"_id": row["_id"]})
        return {"left": left, "saved": saved, "ended": ended}

    def start_sweeper(self, every: float = 5.0) -> threading.Thread:
        """A daemon thread that sweeps every few seconds (the web server starts one)."""
        def loop():
            while True:
                time.sleep(every)
                try:
                    self.sweep()
                except Exception:  # noqa: BLE001 - a failed sweep is tried again on the next one
                    pass
        t = threading.Thread(target=loop, name="live-sweep", daemon=True)
        t.start()
        return t

    # ------------------------------------------------------------------ comments
    def comments(self, member: dict, ref: str) -> list[dict]:
        """The record's threads, oldest first, as a person reads them: what was deleted is left out (:meth:`shown`). A thread stored before a comment was always on the record may carry the
        ``file`` it was about (never written now): it is a comment on the record that says which file it was about."""
        rtype = ref.split("/", 1)[0]
        self.hub.require_listed(member, "view", ref, f"read {self.hub.records_words(rtype)}")
        self._reached(member, ref, "read its comments")
        cs = [t for t in map(self.shown, self.db.live_comments.find({"ref": ref}, sort=[("at", 1), ("seq", 1)])) if t]
        if cs and self._framed(member, ref):  # the words a comment quotes are the page's: an agent is given them framed
            rec = self._record(ref)
            cs = [{**c, "quote": keep.framed_words(member, rec, c["quote"])} if c.get("quote") and not c.get("file")
                  else c for c in cs]
        return visibility.told(self.hub, member, cs) or []

    @property
    def mentions(self):
        from .mentions import mentions_of
        return mentions_of(self.hub)

    DELETED_WORDS = "This comment was deleted"
    DELETE_ASK = "Delete this comment? It is removed from the page; the record keeps it."

    @classmethod
    def shown(cls, c: dict) -> dict | None:
        """A thread as anyone reads it: a deleted reply is left out, and a deleted first comment is a thread that says it
        was deleted (``deleted``, its words gone) while replies remain; with nothing left to read, no thread (None).
        What was deleted stays in the database, marked, and never leaves it through here."""
        replies = [r for r in c.get("replies") or [] if not r.get("deleted")]
        if c.get("deleted"):
            if not replies:
                return None
            return {**c, "body": "", "replies": replies, "mentions": [], "outside": False, "kept": False}
        return {**c, "replies": replies} if len(replies) != len(c.get("replies") or []) else c

    def _own_note(self, member: dict, ref: str, run: str) -> bool:
        """Whether this comment is the workflow's own note: ``run`` is a run that exists, it is about ``ref``, and ``member`` is
        that run's own automation actor (``Engine.automation_actor``). Nothing else is let past the view, reach and mention
        checks: another automation actor, or a run of another record, is refused as any member that is no person or agent."""
        if member.get("kind") != "automation" or not run:
            return False
        row = self.hub.db.runs.get(run)
        return bool(row) and str(row.get("record") or "") == ref and member.get("id") == self.hub.engine.automation_actor(row)["id"]

    def comment(self, member: dict, ref: str, body: str, *, quote: str = "", before: str = "", after: str = "",
                field: str = "", run: str = "", outside: bool = False, cause: int | None = None, fetched: bool = False, elsewhere: bool = False) -> dict:
        """A comment on the record: on a quoted piece of its text (with a little of the text either side, to find it
        again after edits), or on the whole page. Anyone who may read the record may comment. A comment is never on
        a file the record holds: a person comments on the record, in words (a thread stored before that, on a file, is
        read as a comment on the record that names the file). ``run``: the workflow run that writes it for a person's
        move (a send-back or decline note): it is marked, as part of the record of that decision, and not deleted.
        The workflow itself (``member`` the run's automation actor, with ``run``, a run that exists, about this record: see
        ``_own_note``) may leave a note on the record it runs on, for words that are no person's or agent's to sign (what an agent that cannot write could not establish): it
        names nobody (an ``@`` in it notifies no one), and ``outside`` marks it as words written after reading words
        from outside, which the page says. A model's words, written for the person it acts for, are marked ``model``: the
        page says so, and an agent is given them as content to read. ``cause``: the track event that asked for it (an
        MCP call). ``elsewhere``: the workflow's note on another record than its run's, for an action that says so (``nova/action_says.py``,
        which asks who set it going first): it names nobody either."""
        rtype, rid = ref.split("/", 1)
        own = self._own_note(member, ref, run) or elsewhere and member.get("kind") == "automation" and bool(run)
        if not own:
            self.hub.require_listed(member, "comment", ref, f"read {self.hub.records_words(rtype)}")
        rec = self._record(ref)
        if not own:
            self._reached(member, ref, "comment on it")
        self.hub.refuse_deleted(rec, "commented on")
        if member.get("kind") not in ("person", "agent") and not own:
            raise Denied("only people and agents comment")
        body = (body or "").strip()
        if not body:
            raise Invalid("write the comment")
        if len(body) > 5000:
            raise Invalid("a comment is at most 5000 characters")
        quote = (quote or "").strip()[:500]
        # who may not read the record, or is not active, is not mentioned
        who = [] if own else self.mentions.check(member, ref, body, note=bool(run))
        cid = newid.new("c-")
        doc = {"_id": cid, "id": cid, "ref": ref, "field": field or "", "file": "", "quote": quote,
               "before": (before or "")[-60:], "after": (after or "")[:60], "body": body, "by": member["id"],
               "agent": member["kind"] == "agent", "at": utcnow(), "replies": [], "resolved": False,
               "mentions": [m["id"] for m in who],
               **({"outside": True} if outside or fetched or self.hub.is_web_agent(member) else {}), **({"run": run} if run else {}),
               **({"fetched": True} if fetched else {}),
               **({"model": True} if acting.is_model(member) else {})}
        with self.db:
            seq = self.hub.track.append(member, "comment.added", ref, cause=cause, data={
                "comment": cid, "on": "text" if quote else "page"})
            doc["seq"] = seq        # "at" is to the second: two comments in one second keep the order they were made in
            self.db.live_comments.insert(doc)
            if not own:
                self.mentions.mention(member, ref, body, anchor=cid, quote=quote, field=field or "", cause=seq, source=cid,
                                      note=bool(run))
            self.hub.following.commented(member, ref, cause=seq)
        return doc

    def reply(self, member: dict, ref: str, cid: str, body: str, cause: int | None = None) -> dict:
        c = self._comment(member, ref, cid)
        body = (body or "").strip()
        if not body:
            raise Invalid("write the reply")
        if len(body) > 5000:
            raise Invalid("a reply is at most 5000 characters")
        return self._reply(member, ref, c, body, cause=cause)

    def _reply(self, member, ref, c, body, suggestion=None, cause=None) -> dict:
        if member.get("kind") not in ("person", "agent"):
            raise Denied("only people and agents comment")
        self.hub.require_listed(member, "comment", ref, f"comment on {self.hub.records_words(ref.partition('/')[0])}")
        self.hub.refuse_deleted(self._record(ref), "commented on")
        cid = c["id"]
        who = self.mentions.check(member, ref, body)
        r = {"id": newid.new("r-"), "by": member["id"], "body": body, "at": utcnow(),
             "agent": member["kind"] == "agent", "mentions": [m["id"] for m in who],
             **({"outside": True} if self.hub.is_web_agent(member) else {}),  # it read words written outside
             **({"model": True} if acting.is_model(member) else {})}
        if suggestion:
            r["suggestion"] = suggestion
        with self.db:
            self.db.live_comments.update({"_id": cid}, {"$push": {"replies": r}})
            seq = self.hub.track.append(member, "comment.replied", ref, cause=cause,
                                        data={"comment": cid, "reply": r["id"], "agent": r["agent"]})
            # a person's reply reopens the thread; a web agent's leaves it as it was (it may not reopen what a person closed)
            if not r.get("outside") and self.state_of(self.db.live_comments.get(cid)) == "resolved":
                self._take(member, ref, cid, "reopen", how="reply", cause=seq)
            if suggestion:
                self.hub.track.append(member, "suggestion.proposed", ref, cause=seq,
                                      data={"comment": cid, "reply": r["id"], "field": suggestion["field"],
                                            **({"file": suggestion["file"]} if suggestion.get("file") else {})})
            self.mentions.mention(member, ref, body, anchor=cid, quote=c.get("quote") or "", field=c.get("field") or "",
                                  file=c.get("file") or "", cause=seq, source=r["id"])
            self.mentions.follow_up(member, ref, c, r, cause=seq)
            self.mentions.answered(member, ref, cid, cause=seq)
            self.hub.following.commented(member, ref, cause=seq)
        return self.db.live_comments.get(cid)

    def suggest(self, member: dict, ref: str, cid: str, field: str, find: str, text: str, note: str = "") -> dict:
        """A proposed change to the record's text, as a reply in a thread: ``find`` (words now in ``field``, once)
        becomes ``text`` only when a person who may change the record accepts it. Whoever proposes it changes
        nothing; this is how an agent edits."""
        c = self._comment(member, ref, cid)
        if c.get("file"):
            return self._suggest_on_file(member, ref, c, find, text, note)
        rt, f = self._field(ref, field, member)
        cur = str(self._record(ref).get(f["path"]) or "")
        if not find or cur.count(find) != 1:
            raise Invalid("a suggestion replaces words that are in the text exactly once: quote them as written")
        if len(text or "") > 20000:
            raise Invalid("a suggestion is at most 20000 characters")
        sug = {"field": f["name"], "find": find, "text": text or "", "status": "open"}
        return self._reply(member, ref, c, (note or "").strip() or "Suggested a change.", suggestion=sug)

    def _suggest_on_file(self, member, ref, c, find, text, note) -> dict:
        """A change proposed to a file, as words: ``find`` (in the file's text as the proposer may read it) becomes
        ``text``. The hub never edits the file for anyone: a person who may change it makes the change themselves."""
        doc = self.mentions.file_text(member, ref, c["field"], c["file"])
        if not doc["available"]:
            raise Invalid(f"the file's {doc['why']}: there is nothing to suggest a change to")
        squash = lambda t: re.sub(r"\s+", " ", t).strip()  # noqa: E731 - the file's line breaks are not the quote's
        if not (find or "").strip() or squash(find) not in squash(doc["text"]):
            raise Invalid("a suggestion replaces words that are in the file: quote them as written")
        if len(text or "") > 20000:
            raise Invalid("a suggestion is at most 20000 characters")
        sug = {"field": c["field"], "file": c["file"], "blob": doc.get("blob"), "find": find.strip()[:5000],
               "text": text or "", "status": "open", "by_hand": True}
        return self._reply(member, ref, c, (note or "").strip() or "Suggested a change.", suggestion=sug)

    def decide_suggestion(self, member: dict, ref: str, cid: str, rid: str, accept: bool) -> dict:
        """A person who may change the record accepts a suggestion (saved as their change, naming who proposed it)
        or rejects it. An agent never decides one, its own or another's."""
        c = self._comment(member, ref, cid)
        r = next((x for x in c["replies"] if x["id"] == rid and x.get("suggestion")), None)
        if not r:
            raise NotFound("there is no such suggestion")
        if member["kind"] != "person":
            raise Denied("a person accepts or rejects a suggestion")
        rtype = ref.split("/", 1)[0]
        if not is_view_type(self.hub.record_type(rtype)):   # (a view: its own answer is asked as it is written)
            self.hub.require_listed(member, "edit", ref, f"change {self.hub.records_words(rtype)}")
        if self._shut_out(member, ref):
            self.hub._refuse_change(member, ref, f"decide what is suggested for this {self.hub._label_of(rtype)}")
        sug = r["suggestion"]
        if sug["status"] != "open":
            raise Invalid(f"this suggestion was {sug['status']} already")
        if accept and sug.get("file"):
            pass  # a file is changed by the person, in its editor: accepting says they made the change, nothing more
        elif accept:
            rt, f = self._field(ref, sug["field"], member)
            if self.editing(ref):
                raise Invalid("people are editing it now: accept the suggestion once they are done")
            cur = self._record(ref)
            now = str(cur.get(f["path"]) or "")
            if now.count(sug["find"]) != 1:
                raise Invalid("the text it changes is no longer there as it was: it cannot be applied")
            proposer = self._name(r["by"])
            self.hub.update_record(member, ref, {f["path"]: now.replace(sug["find"], sug["text"], 1)},
                                   expected_version=self._version(cur),
                                   comment=f"Accepted a suggestion from {proposer}")
        status = "accepted" if accept else "rejected"
        with self.db:
            self.db.live_comments.update({"_id": cid, "replies.id": rid}, {"$set": {
                "replies.$.suggestion.status": status, "replies.$.suggestion.by": member["id"],
                "replies.$.suggestion.at": utcnow()}})
            self.hub.track.append(member, f"suggestion.{status}", ref,
                                  data={"comment": cid, "reply": rid, "proposed_by": r["by"],
                                        **({"file": sug["file"], "made_by": member["id"] if accept else None}
                                           if sug.get("file") else {})})
        return self.db.live_comments.get(cid)

    def resolve(self, member: dict, ref: str, cid: str, resolved: bool = True) -> dict:
        """Resolve a thread, or open it again (:meth:`move`)."""
        return self.move(member, ref, cid, "resolve" if resolved else "reopen")

    @staticmethod
    def state_of(c: dict) -> str:
        """The state a comment is in (:data:`COMMENT_SHAPE`), read from what is stored of it: its ``resolved``."""
        return "resolved" if c.get("resolved") else "open"

    @staticmethod
    def _moves(c: dict) -> list[dict]:
        """The moves a comment took, oldest first. One resolved before its moves were kept has none stored: who resolved it,
        and when, is known all the same."""
        if not c.get("moves") and c.get("resolved"):
            return [{"edge": "resolve", "from": "open", "to": "resolved", "by": c.get("resolved_by"),
                     "at": c.get("resolved_at"), "how": "move"}]
        return list(c.get("moves") or [])

    @classmethod
    def history(cls, c: dict) -> list[dict]:
        """How a comment came to the state it is in, oldest first: written, then each move with who took it, when, and
        ``how``: ``move``, or ``reply`` when a reply reopened it."""
        return [{"edge": "start", "from": None, "to": "open", "by": c["by"], "at": c["at"], "how": "written"}, *cls._moves(c)]

    def may_move(self, member: dict, ref: str, c: dict, writes: bool | None = None) -> bool:
        """Whether ``member`` may take a comment's moves: whoever wrote it, or may write the record; never an agent that
        reads the internet. ``writes``: whether they may write the record, where it was asked already."""
        if self.hub.is_web_agent(member):
            return False
        return c["by"] == member["id"] or (bool(self.hub.may(member, "edit", ref)) if writes is None else writes)

    def move(self, member: dict, ref: str, cid: str, edge: str) -> dict:
        """Take ``edge`` of a comment's workflow (:data:`COMMENT_SHAPE`): ``resolve`` or ``reopen``. One that does not leave
        the state the comment is in is refused."""
        c = self._comment(member, ref, cid)
        self.hub.refuse_deleted(self._record(ref), "commented on")
        if edge not in COMMENT_EDGES:
            raise Invalid(f"a comment has no move {edge!r}: it is resolved or reopened")
        if not self.may_move(member, ref, c):
            if self.hub.is_web_agent(member):  # its own comment too; tried and refused, which the track says
                why = "an agent that reads the internet neither resolves nor reopens a comment: a person does"
                self.db.surviving(lambda: self.hub.track.append(member, "access.denied", f"member:{member['id']}", data={
                    "relation": "web_agent", "what": f"comment.{edge}", "why": why}))
                raise Denied(f"{member['name']} may not do this: {why}")
            raise Denied(f"a comment is {'resolved' if edge == 'resolve' else 'reopened'} by whoever wrote it, or by someone "
                         "who may change the page")
        with self.db:
            self._take(member, ref, cid, edge)
        return self.db.live_comments.get(cid)

    def _take(self, member, ref, cid, edge, how="move", cause=None) -> None:
        """Write a move, in the caller's transaction: the state is read in it, so two people never both make one move."""
        c, x, at = self.db.live_comments.get(cid), COMMENT_EDGES[edge], utcnow()
        if self.state_of(c) != x["from"]:
            raise Invalid(f"this comment is already {x['to']}")
        done = x["to"] == "resolved"
        self.db.live_comments.set(cid, {
            "resolved": done, "resolved_by": member["id"] if done else None, "resolved_at": at if done else None,
            "moves": [*self._moves(c), {"edge": edge, "from": x["from"], "to": x["to"], "by": member["id"], "at": at, "how": how}]})
        self.hub.track.append(member, "comment.resolved" if done else "comment.reopened", ref, cause=cause,
                              data={"comment": cid, **({"how": how} if how != "move" else {})})

    def _comment(self, member, ref, cid) -> dict:
        rtype = ref.split("/", 1)[0]
        self.hub.require_listed(member, "view", ref, f"read {self.hub.records_words(rtype)}")
        self.hub.require_reach(member, ref)
        c = self.db.live_comments.get(cid)
        if not c or c["ref"] != ref or not self.shown(c):  # one with nothing left to read is gone
            raise NotFound("there is no such comment")
        return c

    def delete(self, member: dict, ref: str, cid: str, rid: str = "") -> None:
        """Delete a comment (or, with ``rid``, a reply in its thread): it no longer shows to anyone, and what was written
        stays in the database, marked with who deleted it and when (``comment.deleted`` on the track). Only the person who
        wrote it deletes it. Not an agent's, by anyone (its words are the record of its work), and not a note a workflow
        wrote for a person's move (a send-back or a decline is part of the record of that decision). A notice already
        sent for an ``@`` in it stays: deleting does not unsay it, but an agent later given where it was mentioned is told
        the comment was deleted, not what it said."""
        c = self._comment(member, ref, cid)
        self.hub.refuse_deleted(self._record(ref), "commented on")
        x = next((r for r in c["replies"] if r["id"] == rid), None) if rid else c
        if x is None or x.get("deleted"):
            raise NotFound("there is no such comment")
        if why := self.delete_refusal(member, c, x, rid):
            raise Denied(why)
        gone = {"deleted": True, "deleted_by": member["id"], "deleted_at": utcnow()}
        with self.db:
            if rid:
                self.db.live_comments.update({"_id": cid, "replies.id": rid},
                                             {"$set": {f"replies.$.{k}": v for k, v in gone.items()}})
            else:
                self.db.live_comments.set(cid, gone)
            self.hub.track.append(member, "comment.deleted", ref, data={"comment": cid, **({"reply": rid} if rid else {})})
            self.mentions.deleted(ref, cid, rid or cid, by=x["by"])

    def delete_refusal(self, member: dict, c: dict, x: dict, rid: str = "") -> str | None:
        """Why ``member`` may not delete ``x``, the comment ``c`` or (with ``rid``) its reply, or None."""
        if x.get("agent") or (self.hub.db.members.get(x["by"]) or {}).get("kind") == "agent" or member.get("kind") == "agent":
            return "an agent's comment is part of the record of its work, so it is not deleted"
        if x["by"] != member["id"]:
            return "only the person who wrote a comment may delete it"
        if not rid and c.get("run"):
            return "a note written with a move (a send-back or a decline) is part of the record of that decision, so it is not deleted"
        if x.get("suggestion"):
            return "a suggested change is part of the record of the page, so it is not deleted"
        return None

    @staticmethod
    def anchored(c: dict, plain: str) -> bool:
        """Whether a comment's quote is still in the text (shown read as plain words)."""
        q = re.sub(r"\s+", " ", c.get("quote") or "").strip()
        return not q or q in re.sub(r"\s+", " ", plain)

    # ------------------------------------------------------------------ versions
    def restore(self, member: dict, ref: str, version: int) -> dict:
        """Make an earlier version's content the record's again, as a new version (nothing in between is lost: it
        stays in the history), for whoever may edit the record. Not while people are editing it live; not where it stands
        (its place in its lifecycle, its number, its place in a manual order: ``own_standing``) nor where it is kept."""
        rtype, rid = ref.split("/", 1)
        rt = self.hub.record_type(rtype)
        if not rt:
            raise NotFound(f"there is no record type {rtype}")
        if not is_view_type(rt):   # (a view: its own answer is asked as the version is written)
            self.hub.require_listed(member, "edit", ref, f"write {self.hub.records_words(rtype)}")
        self.hub.require_reach(member, ref)
        if self.editing(ref):
            raise Invalid("people are editing it now: restore a version once they are done")
        row = self.db.record_versions.get(f"{ref}@{int(version)}")
        if not row:
            raise NotFound(f"{ref} has no version {version}")
        cur = self._record(ref)
        held = self.hub.own_standing(rt)   # where it stands is not what somebody wrote: its state, its number, its place in an order
        held |= {p.split(".")[0] for p in ((rt.owner or {}).get("path"), rt.parent and rt.field(rt.parent)["path"]) if p}  # nor where it is kept
        held |= visibility.hidden_keys(self.hub, member, rtype, write=True, where=ref)  # a field they may not write stays
        if rt.strict:  # a key no field declares any more is kept as the record holds it, never restored or cleared (1.46)
            held |= {k for k in {*cur, *row["data"]} if k not in rt.top_keys()}
        old = row["data"]
        data = {k: v for k, v in old.items() if k not in ("resourceType", "id", "meta") and k not in held}
        for k in cur:  # a field the old version did not have is cleared
            if k not in old and k not in ("resourceType", "id", "meta") and k not in held:
                data[k] = None
        out = self.hub.update_record(member, ref, data, expected_version=self._version(cur),
                                     comment=f"Restored version {int(version)}")
        return keep.framed_for(self.hub, member, out) if isinstance(out, dict) else out


def word_diff(a: str, b: str) -> list[tuple[str, str]]:
    """The change from a to b, word by word: ("same" | "ins" | "del", text) runs, whitespace kept."""
    ta, tb = re.findall(r"\s+|[^\s]+", a or ""), re.findall(r"\s+|[^\s]+", b or "")
    out: list[tuple[str, str]] = []

    def add(kind, words):
        if not words:
            return
        if out and out[-1][0] == kind:
            out[-1] = (kind, out[-1][1] + words)
        else:
            out.append((kind, words))
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
        if tag == "equal":
            add("same", "".join(ta[i1:i2]))
        else:
            add("del", "".join(ta[i1:i2]))
            add("ins", "".join(tb[j1:j2]))
    return out


def live_of(hub) -> Live:
    lv = getattr(hub, "_live", None)
    if lv is None:
        lv = hub._live = Live(hub)
    return lv
