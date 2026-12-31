"""The hub as a WOPI host for Collabora Online: a record's office attachment, opened and edited in the browser.

Collabora calls these (``/wopi/files/<file_id>``, every call with ``?access_token=``):

* **CheckFileInfo** (GET): the file's name, size and version, who the user is, and whether they may write.
* **GetFile** (GET ``/contents``): the bytes, read through the record like any download (permission, audit).
* **PutFile** (POST ``/contents``): a save. See *Saving* below.
* **Lock, Unlock, RefreshLock, GetLock** (POST, ``X-WOPI-Override``): one lock per document while it is open.
  PutRelativeFile ("save as") is not offered (``UserCanNotWriteRelative``).

**Identity.** ``file_id`` is opaque: an HMAC of the record, its attachment field and the blob first opened. Everyone
who opens that attachment while a session on it is open joins the same ``file_id``, so Collabora puts them in one
editing session. A record being revised is the exception: someone who has no part in the draft (``Hub.sees_draft``) is
given the released file in a session of its own (the id says ``@in_force``), read only, and never the author's, which
may hold the same blob; their open does not touch the author's session. An earlier released revision
(``Hub.revisions``) is opened the same way, in a read-only session of its own (``@rev<version>``), and only its own
file. The **access token** is short-lived (10 hours; a page load issues a new one), an HMAC with the hub's
secret over the member, the ``file_id``, whether it may write and the hub's origin, and is checked on every call. The
member must still be active and still pass the hub's read (and write) checks: a kill switch or a role taken away
stops the next call.

**Loaded afresh.** A document opened after somebody's right to write it ended is loaded from what Nova holds, under a
``file_id`` of its own, unless somebody else is writing in it (:meth:`Wopi._afresh`). The session left behind is read only
(``spent``).

**Saving.** Collabora saves often (autosave). An autosave keeps the bytes as the session's working copy (a blob in
GridFS, named in the ``office_drafts`` collection) and makes no record version. An explicit save, the save when the
last person leaves (``IsExitSave``), or the unlock that ends the session (or a working copy left idle for an hour)
makes one: the record's attachment is changed to the new blob through ``Hub.update_record``, so the history keeps
every saved version, who saved it, and everyone who wrote it. Collabora does not say who typed: a save comes with one
person's token (whoever saved, or edited last) and carries everyone's changes, so one person's words often reach the
hub in another's save. The hub therefore counts as the version's **authors** everyone who saved a change to
the document in that sitting (``joined``: each person whose PutFile changed the file; opening it, with a write token or not,
makes nobody one), until the last of them leaves. They are named in
the version's comment and are its ``authors``, so a review that is "not by the record's editors" excludes each of
them, whoever's save it was. Opening a document to read (Open) makes nobody an author.

An agent's seat (``coedit.py``) saves the whole session too. The people who have the document open to edit are authors of
what it saves, beside the agent, only when it holds changes that are not the seat's own: the session had unsaved changes
when the seat read it, or a person has typed since (``Coedit._reading``, :meth:`Wopi._carries`). Else the agent alone is.
Collabora saves a session when the last in it leaves, so what a person typed before leaving a seat in it comes with the
seat's token: that save is theirs, never the agent's (:meth:`Wopi._left_behind`).

**Comments in the file.** A comment may be written in the document itself (Collabora's own comments), and a mention in one
is a link to the member's page (in a spreadsheet or a presentation, which hold no link, the words ``@<name>``, read against the
members the editor offers for the record: a name that is no one, or more than one, sends nothing and is noted on the track as
``mention.unmatched``). When Nova receives a save (an autosave too), each comment in the file it has not sent before is
sent (``_tell_mentioned``, ``filecomments.py``): to each member it names and, for a person's reply in a thread, to each agent
in that thread, by whoever saved, as a comment on the record would. ``file_comments`` remembers the comments sent (by
``sent_key``), so each is sent once, whatever else the file mentions; a comment never saved sends nothing. An agent's
seat may save what a person wrote and had not saved: that save sends a person's comments as theirs, and never its agent's.

**Comments only.** While a record is in a state its lifecycle's ``comment_by`` names (a document in review), whoever holds the
open work it names (the approval) opens the file with editing, so that they can comment in it (this Collabora has no
comment-only mode), and every save of it is comments only: it is kept only when the document's words are as they were
(``filetext.document_words``: body, tables, headers, footers, footnotes, endnotes, never a comment), as the file the
session started from says; else it is refused in words (``COMMENTS_ONLY``, which the editor page shows: ``/saves``).
A kept save is a version made by ``Hub.update_record(..., _commented=...)``: it makes its saver no author of the
revision, so they may still approve it, and the track says ``file.commented``.

A signature covers a record's contents, the attachment's blob included, so a new version is not signed by a
signature on the old one; the record page says so.

**Conflicts.** A save carries ``X-COOL-WOPI-Timestamp``, the ``LastModifiedTime`` Collabora last had. If the file
changed since (another save, or a new file attached on the record page), the save is refused with 409 and
``COOLStatusCode: 1010``, and Collabora asks the user whether to overwrite or reload. The one save that carries no
timestamp is the user's "Overwrite" after such a refusal (seen in CODE 26.04: the same headers otherwise, the header
dropped), so a save without one replaces a file the record holds in place of the one it was opened on only when the hub
refused a save of this session before (``conflict``); else it is refused too, and noted (``_lost``). A save whose
commit fails (the record locked, moved on or replaced the file in the meantime) is noted too, with the text it sent kept
as the session's ``refused`` file, and is not left as a working copy a later move would commit.

**Knowing a save arrived.** Collabora answers the page's Action_Save as soon as it has saved on its side, before (and
whether or not) its PutFile reaches the hub (seen: 40 ms, then the PutFile a second later, even one the hub refused). So the
session counts the explicit saves (not autosaves) the hub has answered, and how the last one went (``saves``,
``save_result``); the record's page reads them (``/saves`` beside the editor page) and moves only when the count has
passed what it was before it asked.

**Proof keys.** When Collabora's discovery has a proof key, every call must carry a valid proof (``collabora.py``).
"""

# ruff: noqa: F821 - ``lib`` is this module's own code, put here when it is loaded
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta

from nova import clock, decimals, filecomments, filetext, schema, web_access, word_fields
from nova import ids as newid
from nova.hub import Conflict, Denied, HubError, Invalid, NotFound

TOKEN_TTL = 10 * 3600  # seconds
LOCK_TTL = 30 * 60
IDLE_COMMIT = 3600  # a working copy idle this long becomes a version (the session ended without saying so)
DRAFTS = "office_drafts"
EDITED_BY = "Edited in Collabora Online while open to edit by "
COMMENTED_BY = "Comments added in Collabora Online by "
REPLIED_BY = "Replied in a comment in the file, in Collabora Online, by "
REPLIES = "office_replies"
NO_THREADS = "replies are written into Word and text documents only"  # (Collabora writes no reply in a sheet or a slide)
OUTSIDE_NOTE = web_access.FILE_REPLY_NOTE
COMMENTS_ONLY = ("In review, only comments are kept. Undo the change to the text, or return the document to its author "
                 "to change it.")
COMMENTS_UNREAD = ("In review, only comments are kept, and the words of this file could not be read to check that none "
                   "changed. Return the document to its author to change it.")


class CommentsOnly(Denied):
    """A save the record refused because the document is in review (``comment_by``) and the save changed its words."""


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def only_replaced(was: str, now: str, old: str, new: str, most: int) -> bool:
    """Whether ``now`` is ``was`` with at most ``most`` of its ``old`` written as ``new``, and nothing else changed."""
    longer = len(new) - len(old)       # so a place in ``was`` and the number written so far give the place in ``now``
    reached: dict[int, set[int]] = {0: {0}}
    for i in range(len(was) + 1):
        for used in reached.pop(i, ()):
            j = i + used * longer
            if i == len(was):
                if j == len(now):
                    return True
                continue
            if 0 <= j < len(now) and was[i] == now[j]:
                reached.setdefault(i + 1, set()).add(used)
            if used < most and old and was.startswith(old, i) and now.startswith(new, j):
                reached.setdefault(i + len(old), set()).add(used + 1)
    return False


def _now() -> datetime:
    return clock.real()


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class Wopi:
    def __init__(self, hub, collabora: lib.collabora.Collabora):
        self.hub, self.cool = hub, collabora
        self.key = hmac.new(hub.track.secret.encode(), b"nova wopi v1", hashlib.sha256).digest()
        self.door = lib.doorkeeper.Doorkeeper(self)

    @property
    def db(self):
        return self.hub.db[DRAFTS]

    # ------------------------------------------------------------------------------------------ ids and tokens
    def file_id(self, ref: str, field: str, blob: str, *, in_force: bool = False, past: int | None = None,
                again: int = 0) -> str:
        """``in_force``: the id of the released file's own, read-only session, while the record is revised (its draft may
        hold the same blob, and a session of the draft is never a reader's). ``past``: that of a released revision's
        file, read only. ``again``: how many sessions on this file have been left behind (:meth:`_afresh`)."""
        kind = f"@rev{past}" if past is not None else "@in_force" if in_force else f"@again{again}" if again else ""
        return hmac.new(self.key, f"file|{ref}|{field}{kind}|{blob}".encode(),
                        hashlib.sha256).hexdigest()[:40]

    def issue(self, member: dict, file_id: str, *, write: bool, origin: str, ttl: int = TOKEN_TTL,
              mention: str = "", edit: str = "", door: bool = False) -> tuple[str, int]:
        """An access token and its ``access_token_ttl``: its expiry, in milliseconds since the epoch. ``mention`` and
        ``edit``: the token of an agent asked, in a comment that mentions it, to edit this file (``coedit.py``): the
        mention it is given by and the one edit (``sess["coedit"]``) it is for. See :meth:`_acting`. ``door``: Nova's own, to take
        somebody out of the document (``doorkeeper.py``)."""
        exp = int((time.time() + ttl) * 1000)
        body = _b64(json.dumps({"m": member["id"], "f": file_id, "w": int(bool(write)), "o": origin, "exp": exp,
                                **({"a": mention, "e": edit} if mention else {}), **({"k": 1} if door else {})},
                               separators=(",", ":"), sort_keys=True, default=decimals.jsonable).encode())
        mac = _b64(hmac.new(self.key, f"token|{body}".encode(), hashlib.sha256).digest())
        return f"{body}.{mac}", exp

    def _claims(self, token: str, file_id: str | None = None) -> dict | None:
        """What a token says, if it is ours, unexpired, and for this file (``file_id``; None: whichever it is for); else None.
        Whether it still holds: :meth:`verify`."""
        body, _, mac = (token or "").partition(".")
        want = _b64(hmac.new(self.key, f"token|{body}".encode(), hashlib.sha256).digest())
        if not body or not hmac.compare_digest(mac.encode(), want.encode()):
            return None
        try:
            claims = json.loads(_unb64(body))
        except ValueError:
            return None
        if not isinstance(claims, dict) or claims.get("f") != (file_id or claims.get("f")) or claims.get("exp", 0) <= time.time() * 1000:
            return None
        return claims

    def verify(self, token: str, file_id: str) -> dict | None:
        """The token's claims, if it is ours, unexpired, and for this file; else None."""
        claims = self._claims(token, file_id)
        if claims and claims.get("a"):  # an agent's edit token: a kill switch ends it at once, not at the next call that reads the member
            who = self.hub.db.members.get(str(claims.get("m")))
            if not who or who.get("status") != "active":
                return None
        return claims

    def _acting(self, member: dict, claims: dict, sess: dict) -> tuple[dict, str | None]:
        """Whom the access checks of one call are made for, and the run the write belongs to: ``(member, None)``, unless the
        token is an agent's edit token (``a``: a mention). A comment that mentions an agent is the work it is given
        (``coedit.py``), so the agent edits as that comment's writer may: the draft rules, ``may_edit`` and what it may see
        are the writer's, the writes are the agent's, and the mention's run is the run they are made in
        (``Hub.require_writer``), so the agent has no standing right to write. The edit holds only while it is the one the
        session was opened for (``sess["coedit"][edit]``), the mention is open and for this agent and this file, the
        writer is still an active person, and the agent may still read the record."""
        mid = claims.get("a")
        if not mid:
            return member, None
        row = self.hub.db.mentions.get(str(mid))
        edit = (sess.get("coedit") or {}).get(str(claims.get("e")))
        field = row.get("field") if row else ""
        if (not row or member.get("kind") != "agent" or row["member"] != member["id"] or row["ref"] != sess["ref"]
                or row.get("answered") or row.get("declined") or row.get("deleted") or not edit
                or edit.get("mention") != mid or (field and field != sess["field"])):
            raise Denied("this edit is no longer asked of the agent")
        try:
            writer = self.hub.member(row.get("writer") or row["by"])
        except HubError:
            writer = None
        if not writer or writer.get("kind") != "person" or writer.get("status") != "active":
            raise Denied("the person whose comment asked for this edit is no longer here to ask it")
        self.hub.require_listed(member, "view", sess["ref"], "read this record")
        from nova.mentions import mentions_of
        mentions_of(self.hub)._reach_checks(member, sess["ref"])
        return writer, row.get("run")

    @staticmethod
    def _reply_seat(claims: dict, sess: dict) -> bool:
        """Whether the token is an agent's seat for one reply in a comment thread (``Coedit.reply``): what it may do is
        :meth:`may_reply`, the comment's writer's right to comment; what it saves is comments only, unless the writer may
        edit the draft and it carries what people have typed (``_put_file``)."""
        if not claims.get("a"):
            return False
        return bool(((sess.get("coedit") or {}).get(str(claims.get("e"))) or {}).get("reply"))

    def _seat_people(self, seat: dict) -> list[str]:
        """The people an agent's seat found with the document open to edit, when it read the session and just before it
        saved (``seat``: its entry in ``sess["coedit"]``)."""
        said = dict.fromkeys([*(seat.get("views") or []), *(seat.get("later") or [])])
        found = []
        for mid in said:
            m = self.hub.db.members.get(str(mid))
            if m and m.get("kind") == "person" and m.get("status") == "active":
                found.append(m["id"])
        return found

    def may_reply(self, member: dict, rec: dict, field: str, *, name: str = "", ctype: str = "") -> bool:
        """Whether the person ``member`` (the writer of a comment in the file) may be answered in it live: they may comment in
        the file. In review that is whoever the review is given to (``may_comment``); otherwise whoever may edit the draft
        (they wrote the comment in a session that let them type), and a record that is locked for any other reason takes
        no reply. It is the right to comment. A reply seat changes no words; where the writer may edit the draft, its save may
        carry what people have typed in the session and not saved (``_typed``, ``_put_file``)."""
        if member.get("kind") != "person" or member.get("status") != "active":
            return False
        if self.may_comment(member, rec, field, name=name, ctype=ctype):
            return True
        return (not self.comment_state(rec) and not self.locked(rec) and filetext.words_comparable(name, ctype)
                and self.may_edit(member, rec, field, name=name, ctype=ctype))

    # ------------------------------------------------------------------------------------------ the record's file
    def _field(self, rtype: str, field: str) -> dict:
        rt = self.hub.record_type(rtype)
        f = rt.field(field) if rt else None
        if not f or f["type"] != "attachment":
            raise NotFound(f"{rtype} has no attachment field {field!r}")
        return f

    def attachment(self, rec: dict, field: str, blob: str) -> dict | None:
        """The attachment in the record's field that names this blob, as the record holds it now."""
        f = self._field(rec["resourceType"], field)
        now = rec.get(f["path"].removesuffix(".*"))
        for a in (now if isinstance(now, list) else [now]):
            if isinstance(a, dict) and a.get("blob") == blob:
                return a
        return None

    def in_force_attachment(self, member: dict, ref: str, field: str, blob: str) -> dict | None:
        """While a record is revised, the attachment of the version in use that names this blob: read only (a record's
        page shows the revision in force beside the draft). None when the record is not revised or it has no such file."""
        used = self.hub.in_use_version(member, ref)
        return self.attachment(used["data"], field, blob) if used else None

    def past_revision(self, member: dict, ref: str, field: str, blob: str, version: int) -> dict | None:
        """The released revision ``version`` of the record (``Hub.revisions``, so as the member may see it), when its
        ``field`` holds this blob; None for any other version or file, a draft's included."""
        rtype = ref.partition("/")[0]
        self._field(rtype, field)
        return next((r for r in self.hub.revisions(member, ref) if r["version"] == version and r["state"] != "draft"
                     and self.attachment({**r["data"], "resourceType": rtype}, field, blob)), None)

    def only_in_force(self, member: dict, ref: str) -> bool:
        """Whether this member is given only the released file of the record: it is being revised, and they read it
        rather than write it (``Hub.only_in_force_files``, the rule ``read_file`` keeps). The draft's file is not
        theirs, whether they ask for it by its blob, or reach it through a session an author has open."""
        rtype, _, rid = ref.partition("/")
        return self.hub.only_in_force_files(member, rtype, rid) is not None

    def refuse_draft(self, member: dict, sess: dict) -> None:
        """Refuse a member who is given only the released file the session's current file, when that is the draft's.
        A session of a released revision's file is asked whether the member is still shown that revision's file."""
        if sess.get("past") is not None:
            if not self.past_revision(member, sess["ref"], sess["field"], sess["base"], sess["past"]):
                raise Denied("that revision's file is not open to you")
            return
        if self.only_in_force(member, sess["ref"]) \
                and not self.in_force_attachment(member, sess["ref"], sess["field"], self.current_blob(sess)):
            raise Denied("this is the draft of a document being revised: it is shown to the people who write it. The "
                         "revision in force is open to read on the record's page")

    def locked(self, rec: dict) -> bool:
        """Whether the record is not edited now: its lifecycle locks it, or the package it is below holds it locked or
        frozen."""
        if self.hub.marked(rec, "locked"):
            return True
        return self._package_held(rec)

    def _package_held(self, rec: dict) -> bool:
        rt = self.hub.record_type(rec["resourceType"])
        pkg = self.hub.package_of(rec, rt) if rt else None
        return pkg is not None and pkg.hold in ("locked", "frozen")

    def comment_state(self, rec: dict) -> bool:
        """Whether every save of the record's file is comments only now: it is in a state its lifecycle's ``comment_by``
        names (a document in review). The state's, not the person's: whoever saves, the words must be as they were."""
        rt = self.hub.record_type(rec["resourceType"])
        if rt is None or not (rt.lifecycle or {}).get("comment_by"):
            return False
        raw = self.hub.records.read(rec["resourceType"], rec["id"]) or rec
        return self.hub.comment_state(self.hub.type_for(rt, raw), raw)

    def may_comment(self, member: dict, rec: dict, field: str, *, name: str = "", ctype: str = "") -> bool:
        """Whether this member opens the file with editing only to comment in it: the record is in a ``comment_by`` state,
        open work it names is theirs (``Hub.may_comment``), the field is an office one, its package does not hold it, and
        the kind of file is one whose words can be compared (``filetext.words_comparable``: else it stays read only)."""
        rtype = rec["resourceType"]
        if not (self.comment_state(rec) and bool(self._field(rtype, field).get("office"))
                and filetext.words_comparable(name, ctype) and not self._package_held(rec)):
            return False
        raw = self.hub.records.read(rtype, rec["id"]) or rec
        return self.hub.may_comment(member, self.hub.type_for(self.hub.record_type(rtype), raw), f"{rtype}/{rec['id']}", raw)

    def may_edit(self, member: dict, rec: dict, field: str, *, name: str = "", ctype: str = "") -> bool:
        """The hub's own write check for the record, and its lifecycle: a released document opens read-only. Only a
        field that says ``office = true`` is edited in the office suite; any other attachment opens to read only. A
        document in review is opened with editing by whoever the review is given to, to comment (``may_comment``; the
        file's ``name`` and ``ctype`` say whether its kind can be compared): what they save is kept as comments only."""
        if self.may_comment(member, rec, field, name=name, ctype=ctype):
            return True
        return self._writes(member, rec, field) and not self.locked(rec)

    def _writes(self, member: dict, rec: dict, field: str) -> bool:
        """Whether the member may change the file, but for a lock on the record, which holds for everybody alike."""
        return (member.get("status") == "active" and bool(self.hub.may(member, "edit", rec))
                and bool(self._field(rec["resourceType"], field).get("office")) and not self.edit_by_refusal(member, rec))

    def standing(self, mid: str, sess: dict) -> str:
        """What the member ``mid`` may do in this open file now: "edit" (or comment, in a review), "read", or "" when it is not theirs to
        have open any more. The same questions as each call of Collabora's is asked, for whoever holds the file open between two
        of them: the page (``ask``), the connection (``still_shown``) and the look at every open file (``doorkeeper.py``). A record that is
        locked for now takes nothing from anybody: who was writing goes on as before, and is told when they save."""
        ref, field = sess["ref"], sess["field"]
        rtype, _, rid = ref.partition("/")
        try:
            member = self.hub.member(mid)
        except HubError:   # (no such member any more)
            return ""
        if member.get("status") != "active" or not self.hub.listed(member, "view", ref) or self.hub.kept_from(member, ref):
            return ""
        rec = self.hub.records.read(rtype, rid)
        if not rec:
            return ""
        try:
            self.refuse_draft(member, sess)
        except HubError:
            return ""
        writes = not sess.get("in_force") and (
            self._writes(member, rec, field)
            or self.may_comment(member, rec, field, name=sess["name"], ctype=sess.get("contentType") or ""))
        return "edit" if writes else "read"

    def ask(self, token: str) -> dict | None:
        """What a page that has a file open asks every few seconds, with the token its editor was opened with: ``may``
        (:meth:`standing`), and ``saved``, how many seconds ago the file was last made a version of the record, or None. It says no more than
        that, also to somebody who can't sign in any more: their page has to tell them. Whoever may do nothing is told that alone, the same
        each time, whatever becomes of the file. None: no such token."""
        claims = self._claims(token)
        if not claims or claims.get("a") or claims.get("k"):
            return None
        sess = self.db.get(claims["f"])
        may = self.standing(claims["m"], sess) if sess else ""
        if not may:
            return {"may": "", "saved": None}
        at = sess.get("saved_at")
        ago = max(0, (_now() - datetime.fromisoformat(at.replace("Z", "+00:00"))).total_seconds()) if at else None
        return {"may": may if claims.get("w") else "read", "saved": ago}

    def edit_by_refusal(self, member: dict, rec: dict) -> str | None:
        """Why the member may not edit the record while it is as it is (a draft only its keeper, authors and a document
        controller edit: ``Hub.edit_by_refusal``, the question a save asks too), or None."""
        rtype = rec["resourceType"]
        raw = self.hub.records.read(rtype, rec["id"]) or rec  # the record whole: who a field names is not redacted
        return self.hub.edit_by_refusal(member, self.hub.type_for(self.hub.record_type(rtype), raw), f"{rtype}/{rec['id']}", raw)

    def open(self, member: dict, ref: str, field: str, blob: str, *, past: int | None = None) -> dict:
        """The session for this attachment: the open one whose current blob this is, else a new one. Reading the
        record is checked here; the attachment must be the one the record holds now. ``past``: the released revision
        of that version, whose file is opened to read and never written (``in_force`` on its session, so no save, commit
        or move ever takes it up)."""
        rec = self.hub.read_record(member, ref)
        if past is not None:
            got = self.past_revision(member, ref, field, blob, past)
            if not got:
                raise NotFound("no released revision of this record holds that file")
            fid = self.file_id(ref, field, blob, past=past)
            sess = self.db.get(fid)
            if not sess:
                a = self.attachment({**got["data"], "resourceType": ref.partition("/")[0]}, field, blob)
                sess = self._session(fid, ref, field, blob, a, in_force=True, past=past)
            return sess
        # a reader of a record being revised is given the released file, never the draft's, as a download is
        mine = None if self.only_in_force(member, ref) else self.attachment(rec, field, blob)
        a = mine or self.in_force_attachment(member, ref, field, blob)
        if not a:
            raise NotFound("the record does not hold that file now (it may have been saved again): reload the record")
        reading = self.only_in_force(member, ref)
        # a reader of a record being revised has a session of the released file of their own, read only: the draft may
        # hold that very blob, and a session the author has open (its edits, its lock, who joined) is not theirs, nor
        # is it theirs to replace
        fid = self.file_id(ref, field, blob, in_force=reading)
        if reading:
            sess = self.db.get(fid)
            if sess and sess.get("in_force") and sess.get("base") == blob:
                return sess
        else:
            sess = self.db.find_one({"ref": ref, "field": field, "base": blob, "in_force": {"$ne": True}})
            if sess:
                lost = {m for m in sess.get("writers") or [] if self.standing(m, sess) != "edit"}
                return self._afresh(sess, lost) if lost and not self.door.written_by_others(sess, lost) else sess
            fid = self._unspent_id(ref, field, blob)  # a session on this blob that moved on, and is back: it starts again
        return self._session(fid, ref, field, blob, a, **({"in_force": True} if reading else {}))

    def _unspent_id(self, ref: str, field: str, blob: str) -> str:
        """The first id for this file that no session left behind has (Collabora may still hold that one's document)."""
        again = 0
        while (self.db.get(fid := self.file_id(ref, field, blob, again=again)) or {}).get("spent"):
            again += 1
        return fid

    def _afresh(self, sess: dict, lost: set) -> dict:
        """The session that takes the place of ``sess``, under an id of its own, so Collabora loads the file from what Nova
        holds. It has what Nova accepted: the working copy, unless only ``lost`` (who may write it no more) saved it, which is
        set aside as it is when the document closes. ``sess`` stays, read only and left out of what looks for the file's
        session, for what Collabora still asks of it. It is made once: of two who open the file at the same moment, the one
        that marks ``sess`` makes it, and the other is given what that one made."""
        with self.hub.db:
            if not self.db.update({"_id": sess["_id"], "spent": {"$ne": True}}, {"$set": {"spent": True, "in_force": True}}):
                return self.db.find_one({"ref": sess["ref"], "field": sess["field"], "base": sess["base"],
                                         "in_force": {"$ne": True}})
            sess = self.db.get(sess["_id"])
            editors = sess.get("editors") or []
            if sess.get("working") and editors and lost.issuperset(editors):
                self._set_aside(self.hub.member(editors[-1]), sess, "the record could not be edited when the document was closed")
                sess = self.db.get(sess["_id"])
            kept = {k: v for k, v in sess.items() if k not in ("spent", "in_force", "writers", "coedit", "left", "conflict",
                                                               "save_result", "opened_at", "open_edit", "open_read")}
            new = {**kept, "_id": self._unspent_id(sess["ref"], sess["field"], sess["origin"]), "lock": None}
            self.db.update({"_id": sess["_id"]}, {"$set": {"working": None, "editors": [], "joined": []}})
            self.db.replace(new)
        return new

    def _session(self, fid: str, ref: str, field: str, blob: str, a: dict, **marks) -> dict:
        """A new editing session on the attachment, kept."""
        sess = {"_id": fid, "ref": ref, "field": field, "origin": blob, "base": blob, "working": None,
                "name": a.get("name") or f"{blob[:12]}", "contentType": a.get("contentType") or "",
                "modified": _iso(_now()), "editors": [], "lock": None, "updated_at": _iso(_now()), **marks}
        self.db.replace(sess)
        return sess

    def successor(self, rec: dict, field: str, blob: str) -> str | None:
        """The file the record holds now in place of ``blob``, when a save made it a version of the record since the
        address naming ``blob`` was drawn (a page opened before the editor saved, or the way back from the editor): the
        blob of the newest session that had it and has moved on, if the record holds that. None when the record
        still holds ``blob``, or no session says where it went."""
        if self.attachment(rec, field, blob) is not None:
            return None
        ref = f"{rec['resourceType']}/{rec['id']}"
        for sess in sorted(self.db.find({"ref": ref, "field": field, "in_force": {"$ne": True},
                                         "$or": [{"was": blob}, {"origin": blob}]}),
                           key=lambda x: str(x.get("updated_at") or ""), reverse=True):
            now = sess.get("base")
            if now and now != blob and self.attachment(rec, field, now) is not None:
                return now
        return None

    def current_blob(self, sess: dict) -> str:
        return sess.get("working") or sess["base"]

    # ------------------------------------------------------------------------------------------ versions
    def commit(self, member: dict, sess: dict, *, reason: str = "save", run_id: str | None = None,
               reply: bool = False) -> dict | None:
        """Make the session's working copy a version of the record: the attachment now names its blob. ``run_id``: the run
        the member does this work in (an agent's edit, given by a comment that mentions it: ``_acting``). ``reply``: the
        save is an agent's reply in a comment thread (``Coedit.reply``) that changed no words: comments only, whatever state
        the record is in, as the agent's own comments-only version (``update_record(..., _reply=True)``)."""
        work = sess.get("working")
        if not work:
            return None
        hub, ref = self.hub, sess["ref"]
        rtype = ref.split("/", 1)[0]
        f = self._field(rtype, sess["field"])
        path = f["path"].removesuffix(".*")
        rec = hub.read_record(member, ref)
        was = self.attachment(rec, sess["field"], sess["base"])
        if was is None:  # the record holds another file now: this copy is not a version of it
            raise Conflict("the record's file was replaced since this was opened, so these changes are not made a version "
                           "of it")
        meta = hub.db.file_meta(work) or {}
        new = {**was, "blob": work, "size": meta.get("size"),
               "contentType": sess.get("contentType") or meta.get("contentType") or "application/octet-stream",
               "name": sess["name"]}
        now = rec.get(path)
        if isinstance(now, list):
            value = [new if isinstance(x, dict) and x.get("blob") == sess["base"] else x for x in now]
            if new not in value:
                value.append(new)
        else:
            value = new
        # Whoever's save this is, it carries the changes of everyone in the document: each person who had it open to
        # edit in this sitting is an author of the version (and so does not approve it), as far as they may still write
        expected = str((rec.get("meta") or {}).get("versionId", "")) or None
        if reply:  # an agent's reply, live: a version of comments made by the agent
            self._check_words(sess, work)
            rec = hub.update_record(member, ref, {path: value}, comment=REPLIED_BY + self._name(member["id"]),
                                    _files=(work,), expected_version=expected, _commented=path, _reply=True)
            hub.track.append(member, "file.commented", ref, data={"field": sess["field"], "blob": work, "was": sess["base"],
                                                                  "reply": True})
        elif self.comment_state(rec):  # in review: a version of comments, whose saver wrote none of the revision
            self._check_words(sess, work)
            rec = hub.update_record(member, ref, {path: value}, comment=COMMENTED_BY + self._name(member["id"]),
                                    _files=(work,), expected_version=expected, _commented=path)
            hub.track.append(member, "file.commented", ref, data={"field": sess["field"], "blob": work, "was": sess["base"]})
        else:
            authors = [a for a in dict.fromkeys([*(sess.get("joined") or []), *(sess.get("editors") or []), member["id"]])
                       if a == member["id"] or self._may_still_write(a, ref)]
            names = [self._name(m) for m in authors]
            rec = hub.update_record(member, ref, {path: value}, comment=EDITED_BY + ", ".join(names), authors=authors,
                                    _files=(work,), expected_version=expected, run_id=run_id)
        self.db.update({"_id": sess["_id"]}, {"$set": {"base": work, "working": None, "editors": [], "refused": None,
                                                        "saved_at": _iso(_now()), "updated_at": _iso(_now())},
                                              "$addToSet": {"was": sess["base"]}})  # an address naming it still finds the file
        return rec

    def _words(self, blob: str, sess: dict) -> str | None:
        got = self.hub.db.get_file(blob)
        return filetext.document_words(got[0], sess["name"], sess.get("contentType") or got[1].get("contentType") or ""
                                       ) if got else None

    def _check_words(self, sess: dict, new: "str | bytes") -> None:
        """In review, a save is kept only when the words of the file are those of the file the session started from
        (``sess['base']``); else ``CommentsOnly``. ``new``: the new file's blob, or its bytes."""
        sha = lambda w: hashlib.sha256(w.encode()).hexdigest()  # noqa: E731
        kept = sess.get("words") or {}
        if kept.get("blob") == sess["base"]:
            was = kept["sha"]
        else:
            w = self._words(sess["base"], sess)
            was = sha(w) if w is not None else None
            if was is not None:
                self.db.update({"_id": sess["_id"]}, {"$set": {"words": {"blob": sess["base"], "sha": was}}})
        ctype = sess.get("contentType") or lib.collabora.mime_of(lib.collabora.extension(sess["name"]))
        now = filetext.document_words(new, sess["name"], ctype) if isinstance(new, bytes) else self._words(new, sess)
        if was is None or now is None:
            raise CommentsOnly(COMMENTS_UNREAD)
        if sha(now) != was:
            raise CommentsOnly(COMMENTS_ONLY)

    def _typed(self, sess: dict, new: bytes, since: str = "") -> bool:
        """Whether the words of ``new`` are not those of the file the session started from (``sess['base']``; ``since``: of
        that blob instead), or either cannot be read."""
        was = self._words(since or sess["base"], sess)
        ctype = sess.get("contentType") or lib.collabora.mime_of(lib.collabora.extension(sess["name"]))
        return was is None or was != filetext.document_words(new, sess["name"], ctype)

    def _carries(self, sess: dict, seat: dict, body: bytes, replying: bool) -> bool:
        """Whether the file an agent's seat saves holds changes that are not the seat's own: the session had unsaved changes
        when the seat read it, before changing anything (``Coedit._reading``); the seat has since seen the document's words
        change by other than its commands (``changed``); or the saved file differs from the last saved one by more than
        what the seat did (a reply changes no words, a fill writes its value over its mark, a cell edit writes its cells)."""
        if seat["unsaved"] or seat.get("changed"):
            return True
        last = sess.get("working") or sess["base"]
        if replying:
            return self._typed(sess, body, last)
        fill, cells = seat.get("filled"), seat.get("cells")
        if fill is None and cells is None:
            return False
        got = self.hub.db.get_file(last)
        if fill is not None:
            was, now = self._words(last, sess), filetext.document_words(body, sess["name"], sess.get("contentType") or "")
            squash = lambda t: " ".join(t.split())  # noqa: E731 - as ``document_words`` squashes
            return was is None or now is None or not only_replaced(was, now, squash(fill["mark"]), squash(fill["value"]),
                                                                  fill["n"])
        was, now = filetext.xlsx_entered(got[0]) if got else None, filetext.xlsx_entered(body)
        mine = {tuple(c) for c in cells}
        return was is None or now is None or ({k: v for k, v in was.items() if k not in mine}
                                              != {k: v for k, v in now.items() if k not in mine})

    def _tell_mentioned(self, member: dict, sess: dict, blob: str, seat: dict | None = None) -> None:
        """A save Nova has received (an autosave too, and before it is a version: a save the record then refuses has
        sent its comments already): each comment of the file that was not sent before (a comment is told by its
        ``sent_key``, kept in ``file_comments``) is sent, to each member it links to and, when it is a person's reply
        in a thread, to each agent already mentioned in that thread. The member who wrote the comment (its author's
        display name, one member's) is not sent their own; if the author is not told apart, the saver is not. A member
        who may not read the record is left out, as in any comment. The first time a file is seen, the comments of the
        version before this save (``sess["base"]``) are taken as sent, as the rule before this one sent them when it
        was kept. A comment is checked, sent and noted in one transaction, so two saves that overlap send it once. Noting
        it never fails the save.

        ``seat``: the save is an agent's seat's (``member`` is the agent), and may carry comments people wrote and had not
        saved, which no later save may follow. Those are sent here, each as its writer's own save would send it. A comment
        that is not known to be a person's is not: the seat's agent's own is noted, to nobody, so that no later save sends
        it, and a name two people hold is told apart by who has the document open, or else left for a person's save."""
        ext = lib.collabora.extension(sess["name"], sess.get("contentType") or "")
        if not filecomments.reads(ext):
            return
        try:
            got = self.hub.db.get_file(blob)
            comments = filecomments.comments_in(got[0], ext) if got else []
            ref, field = sess["ref"], sess["field"]
            self._baseline(ref, field, sess, ext)
            if not comments:
                return
            from nova.mentions import mentions_of
            mentions = mentions_of(self.hub)
            people: dict[str, list[str]] = {}
            for m in self.hub.members():
                people.setdefault(m["name"], []).append(m["id"])
            agents = {m["id"] for m in self.hub.members("agent")}
            persons = {m["id"] for m in self.hub.members("person")}
            there = set(self._seat_people(seat)) if seat is not None else set()
            offered: dict[str, list[dict]] = {}  # by saver: the names a comment with no link (a workbook, a deck) is read against
            for t in filecomments.threads(comments):
                present: dict[str, None] = {}  # the agents mentioned in this thread so far
                for c in t["comments"]:
                    try:
                        with self.hub.db:
                            row = self.hub.db.file_comments.get(f"{ref}|{field}|{c['sent_key']}")
                            if row:
                                present.update({m: None for m in row["sent_to"] if m in agents})
                                continue
                            authors = people.get(c["author"]) or []
                            saver = member
                            if seat is not None:
                                if not authors or not persons.issuperset(authors):
                                    if c["author"] == member["name"] and not seat.get("reply"):   # (a reply's is ``_noted``)
                                        self.hub.db.file_comments.insert(
                                            {"_id": f"{ref}|{field}|{c['sent_key']}", "ref": ref, "field": field,
                                             "key": c["key"], "sent_key": c["sent_key"], "thread": t["key"],
                                             "by": member["id"], "sent_to": [], "at": _iso(_now())})
                                    continue
                                if len(authors) > 1:
                                    authors = [a for a in authors if a in there]
                                if len(authors) != 1:
                                    continue
                                saver = self.hub.member(authors[0])
                            writer = authors[0] if len(authors) == 1 else saver["id"]
                            if self.hub.is_web_agent(self.hub.db.members.get(writer)):
                                continue  # its words name nobody and tell nobody, however the editor wrote them again
                            unmatched: list[str] = []
                            if ext in filecomments.PLAIN_KINDS:
                                if saver["id"] not in offered:
                                    offered[saver["id"]] = self._offered(mentions, saver, ref)
                                named, unmatched = filecomments.named(c["text"], offered[saver["id"]])
                            else:
                                named = filecomments.linked(c)
                            ids = [m for m in dict.fromkeys([*named, *(present if c["parent"] else ())]) if m != writer]
                            if not ids and not unmatched:
                                continue
                            if unmatched:  # one row for the comment, said once: the comment is noted below, so later saves do not say it again
                                self.hub.track.append(saver, "mention.unmatched", ref, data={
                                    "field": field, "file": sess["name"], "comment": c["key"],
                                    "none": unmatched.count("none"), "several": unmatched.count("several")})
                            sent = mentions.mention(
                                saver, ref, " ".join(f"@{m}" for m in ids) + " " + c["text"].replace("@", ""),
                                anchor=f"file:{field}:{t['key']}", quote=c["text"][:500], field=field, file=sess["name"],
                                skip_refused=True, comment=c["key"], thread=t["key"], writer=writer,
                                follow_ups=set(present) - set(named) if c["parent"] else (),
                                passage=c.get("passage") or t["comments"][0].get("passage") or "")
                            to = [r["member"] for r in sent]
                            self.hub.db.file_comments.insert(
                                {"_id": f"{ref}|{field}|{c['sent_key']}", "ref": ref, "field": field, "key": c["key"],
                                 "sent_key": c["sent_key"], "thread": t["key"], "by": saver["id"], "sent_to": to,
                                 "at": _iso(_now())})
                        present.update({m: None for m in to if m in agents})
                    except Exception:  # noqa: BLE001 - one comment that cannot be sent costs neither the others nor the save
                        continue
        except Exception:  # noqa: BLE001 - a notice that cannot be sent never costs the person their save
            return

    def _baseline(self, ref: str, field: str, sess: dict, ext: str) -> None:
        """The first time ``ref``'s ``field`` is seen (no ``*`` row): the comments of the version before this save are
        noted as sent, without sending, so a file saved before ``file_comments`` existed is not told again."""
        marker = f"{ref}|{field}|*"
        if self.hub.db.file_comments.get(marker):
            return
        with self.hub.db:
            before = self.hub.db.get_file(sess["base"])
            for t in filecomments.threads(filecomments.comments_in(before[0], ext) if before else []):
                for c in t["comments"]:
                    _id = f"{ref}|{field}|{c['sent_key']}"
                    if not self.hub.db.file_comments.get(_id):
                        self.hub.db.file_comments.insert(
                            {"_id": _id, "ref": ref, "field": field, "key": c["key"], "sent_key": c["sent_key"],
                             "thread": t["key"], "by": "", "sent_to": [], "at": _iso(_now()), "baseline": True})
            self.hub.db.file_comments.insert({"_id": marker, "ref": ref, "field": field, "key": "", "sent_key": "*",
                                              "thread": "", "by": "", "sent_to": [], "at": _iso(_now()), "baseline": True})

    @staticmethod
    def _offered(mentions, member: dict, ref: str) -> list[dict]:
        """Whom the editor offers ``member`` to mention on ``ref`` (the list ``UI_Mention`` answers): who a typed name is
        read against. Nobody when ``member`` may not mention anyone here."""
        try:
            return [{"id": m["id"], "name": m["name"]} for m in mentions.candidates(member, ref)]
        except HubError:
            return []

    def _last_editor(self, sess: dict, fallback: dict) -> dict:
        """The member a working copy is made a version by when the session ends without an explicit save: the last who
        saved it and may still write the record (where none may, the last who saved it: the record refuses them), but never an agent
        asked in a comment to edit (its explicit save makes its own version, with its run; a save of its that Collabora made on
        its own, as an autosave, is kept as the working copy, and a person ends it)."""
        last = None
        for mid in reversed(sess.get("editors") or []):
            m = self.hub.member(mid)  # (a member that is gone raises, as it did: the caller says the copy was not kept)
            if m.get("kind") == "agent" and not self.hub.writes_directly(m):
                continue
            if self._may_still_write(mid, sess["ref"]):
                return m
            last = last or m
        return last or fallback

    def _may_still_write(self, mid: str, ref: str) -> bool:
        try:
            m = self.hub.member(mid)
        except HubError:
            return False
        return m.get("status") == "active" and bool(self.hub.may(m, "edit", ref))

    def still_shown(self, mid: str, fid: str):
        """What to ask, time and again, of an editor somebody has open (``coolpass.py``, which carries its connection): a function
        that says whether it may stay open (:meth:`standing`). It may not once the file is not theirs to have open; nor, once they
        may not change it, where they could as they opened it: others would save what they type. (Collabora then connects again, and
        is told that they read.)"""
        def now() -> str:
            sess = self.db.get(fid)
            return self.standing(mid, sess) if sess else "read"   # (a file nobody has opened here: Collabora is given nothing of it)
        first = now()
        return lambda: now() in ("edit", first or "edit")

    def _join(self, sess: dict, mid: str) -> None:
        """This member has the document open to edit. A sitting that ended without saying so (its lock ran out, and
        it left no working copy) is over: its people are not carried into this one."""
        lock = sess.get("lock")
        if lock and lock.get("exp", "") <= _iso(_now()) and not sess.get("working"):
            self.db.update({"_id": sess["_id"]}, {"$set": {"joined": [mid], "lock": None}})
        elif mid not in (sess.get("joined") or []):
            self.db.update({"_id": sess["_id"]}, {"$addToSet": {"joined": mid}})

    def _name(self, mid: str) -> str:
        try:
            return self.hub.member(mid)["name"]
        except HubError:
            return mid

    def commit_pending(self, member: dict, ref: str) -> None:
        """Before a record moves: each working copy an editor saved for it and nobody has made a version becomes one, as
        the last person who edited it. A copy that cannot be committed is set aside and said (``_set_aside``), never held
        against the move: the person is told in words that their last changes were not kept."""
        for sess in self.db.find({"ref": ref, "working": {"$ne": None}, "in_force": {"$ne": True}}):  # the author's own
            if sess["working"] == sess["base"]:
                continue
            try:
                m = self._last_editor({**sess, "editors": sess.get("editors") or [member["id"]]}, member)
                self.commit(m, sess, reason="before a move")
            except HubError as exc:
                # It cannot be a version (the file was replaced since, the editor may no longer write, the record would
                # not take it): set aside and said, durably, and the move goes on. Holding the move for a copy only the
                # editor could discard (and it is read only now) would stop the record for good.
                self._set_aside(member, sess, str(exc))
                continue
            self.db.update({"_id": sess["_id"]}, {"$set": {"joined": []}})
        self.flush_replies(ref, moving=True)

    # ------------------------------------------------------------------------------------------ an agent's reply in the file
    def _open_now(self, sess: dict | None) -> bool:
        """Whether people have this session's file open: a live lock, or edits kept as a working copy no version holds."""
        if not sess:
            return False
        lock = sess.get("lock")
        return bool(sess.get("working")) or bool(lock and lock.get("exp", "") > _iso(_now()))

    def reply_in_file(self, agent: dict, row: dict, body: str) -> dict:
        """An agent's answer to the comment that mentioned it (``row``, a mention of a comment inside an office file) goes into
        that comment's own thread in the file, as a reply by the agent. ``{"where": "file"}`` when it was written now
        (nobody had the file open: a comments-only version, ``Hub.update_record(..., _reply=True)``), ``{"where": "held"}``
        when people have it open (the reply waits in ``office_replies``, and is written when the sitting ends: the unlock,
        ``settle`` or ``commit_pending``; Collabora does not reload a file changed on the server while it is open), and
        ``{"where": "record", "why": ...}`` when it cannot be written into the file (locked, held, not a Word or text
        document, the comment gone, the agent not let write it): the caller says the answer on the record's page."""
        ref, field, name = row["ref"], row["field"], row.get("file") or ""
        parent = row.get("comment") or row.get("thread") or ""
        reply = {"_id": newid.new("or-"), "ref": ref, "field": field, "name": name, "parent": parent,
                 "author": agent["id"], "mention": row["id"], "text": str(body or "").strip()[:5000],
                 "at": _iso(_now()), "applied": False}
        try:
            rec = self.hub.read_record(agent, ref)
            a = self._named(rec, field, name)
            if not a or not parent:
                return {"where": "record", "why": "the record does not hold that file now"}
            why = self._never_replies(agent, ref, a)
            if why:  # not now, and not when the file is closed: said on the record at once, never held
                return {"where": "record", "why": why}
            sess = self.db.find_one({"ref": ref, "field": field, "base": a["blob"], "in_force": {"$ne": True}})
            if self._open_now(sess):
                seat = self._reply_live(reply)
                if seat["live"]:   # in the session at once (and saved, or carried by the next save of the people in it)
                    self.hub.db[REPLIES].insert({**reply, "applied": True, "applied_at": _iso(_now()), "live": True,
                                                 "saved": seat["saved"], "seat": seat["why"]})
                    return {"where": "live", "id": reply["_id"], "saved": seat["saved"], "why": seat["why"]}
                self.hub.db[REPLIES].insert({**reply, "seat": seat["why"]})   # held, and why it was not sent live
                return {"where": "held", "id": reply["_id"], "why": seat["why"]}
            why = self._write_reply(reply)
        except HubError as exc:
            why = str(exc)
        return {"where": "record", "why": why} if why else {"where": "file", "id": reply["_id"]}

    def _never_replies(self, agent: dict, ref: str, a: dict) -> str:
        """Why ``agent``'s answer goes into this file neither while it is open nor when it is closed ('' when it may): a file
        whose comments hold no reply, or an agent that may not change the record (a web agent the pack lets comment
        holds no write: its reply is let through on its own, ``_replying``)."""
        if lib.collabora.extension(a.get("name") or "", a.get("contentType") or "") not in filecomments.LINK_KINDS:
            return NO_THREADS
        if not (self.hub.is_web_agent(agent) or self.hub.may(agent, "edit", ref, by_hand=False)):
            return f"{agent['name']} may read the document but not change it"
        return ""

    reply_seconds = 60.0   # a live reply, from the first join to the leave
    reply_transport = None   # a stand-in for Collabora's socket (tests); None is the real one

    def _reply_live(self, reply: dict) -> dict:
        """Send a reply through a seat in the session people have open (``Coedit.reply``): ``{live, saved, why}``. Whatever goes
        wrong there (the agent may not answer, the comment is gone, the time limit passes, Collabora is not there) is a
        ``live: False`` and its words, so the reply is held as before."""
        Coedit, CoolSocket = lib.coedit.Coedit, lib.coedit.CoolSocket
        try:
            return Coedit(self, transport=self.reply_transport or CoolSocket, edit_seconds=self.reply_seconds).reply(reply)
        except Exception as exc:  # noqa: BLE001 - a seat that fails never costs the answer: it is held
            return {"live": False, "saved": False, "why": f"the session could not be joined: {exc}", "edit": ""}

    def _named(self, rec: dict, field: str, name: str) -> dict | None:
        path = self._field(rec["resourceType"], field)["path"]
        from nova.mentions import Mentions
        return Mentions.attachment_named(rec, path, name)

    def _write_reply(self, reply: dict) -> str:
        """Write a reply into the file now, as a comments-only version made by the agent. '' when it is written, else why
        not (in words). It is also noted in ``file_comments`` as sent, so no save of the file sends it on to anyone."""
        hub = self.hub
        try:
            agent = hub.member(reply["author"])
            ref, field = reply["ref"], reply["field"]
            if agent.get("status") != "active" or agent.get("kind") != "agent":
                return "the agent is no longer able to write here"
            rtype = ref.split("/", 1)[0]
            rec = hub.read_record(agent, ref)
            f = self._field(rtype, field)
            a = self._named(rec, field, reply["name"])
            if not a:
                return "the record does not hold that file now"
            why = self._never_replies(agent, ref, a)
            if why:
                return why
            ext = lib.collabora.extension(a.get("name") or reply["name"], a.get("contentType") or "")
            web = hub.is_web_agent(agent)  # it holds no write: it may reply only as ``_replying`` lets it
            if self.locked(rec) or not f.get("office"):
                return "the document is locked"
            data, meta = hub.read_file(agent, ref, a["blob"], within=True)   # to write the reply in it: the agent is not given it
            ctype = a.get("contentType") or meta.get("contentType") or lib.collabora.mime_of(ext)
            when = _now().strftime("%Y-%m-%dT%H:%M:%S")
            initials = "".join(w[0] for w in agent["name"].split()[:2]).upper()
            words = reply["text"] + (f"\n\n{OUTSIDE_NOTE}" if web else "")
            plain = lambda t: " ".join(str(t).split())  # noqa: E731
            there = next((c for c in filecomments.comments_in(data, ext) if c["author"] == agent["name"]
                          and c["parent"] == reply["parent"] and plain(c["text"]) == plain(words)), None)
            if there:  # already in the file (it was sent live, or written before): noted as sent, nothing written
                if not hub.db.file_comments.get(f"{ref}|{field}|{there['sent_key']}"):
                    hub.db.file_comments.insert({
                        "_id": f"{ref}|{field}|{there['sent_key']}", "ref": ref, "field": field, "key": there["key"],
                        "sent_key": there["sent_key"], "thread": "", "by": agent["id"], "sent_to": [agent["id"]],
                        "at": _iso(_now())})
                return ""
            try:
                new, key = filecomments.add_reply(data, ext, reply["parent"], agent["name"], initials, when, words)
            except ValueError as exc:
                return str(exc)
            before, after = (filetext.document_words(x, reply["name"], ctype) for x in (data, new))
            if before is None or before != after:
                return "the words of the file could not be checked unchanged"
            path = f["path"].removesuffix(".*")
            expected = str((rec.get("meta") or {}).get("versionId", "")) or None
            with self._replying(agent, reply, new) if web else nullcontext(), hub.db:
                att = hub.add_file(agent, rtype, new, a.get("name") or reply["name"], ctype, _commenting=True)
                value = {**a, "blob": att["blob"], "size": att.get("size"), "contentType": ctype}
                now = rec.get(path)
                if isinstance(now, list):
                    value = [value if isinstance(x, dict) and x.get("blob") == a["blob"] else x for x in now]
                hub.update_record(agent, ref, {path: value}, comment=REPLIED_BY + agent["name"], _files=(att["blob"],),
                                  expected_version=expected, _commented=path, _reply=True)
                hub.track.append(agent, "file.commented", ref, data={"field": field, "blob": att["blob"], "was": a["blob"],
                                                                      "reply": True, **({"outside": True} if web else {})})
                sent = next((c for c in filecomments.comments_in(new, ext) if c["key"] == key), None)
                if sent:  # its own words are not sent on to anyone when the file is next saved
                    hub.db.file_comments.insert({
                        "_id": f"{ref}|{field}|{sent['sent_key']}", "ref": ref, "field": field, "key": key,
                        "sent_key": sent["sent_key"], "thread": "", "by": agent["id"], "sent_to": [agent["id"]],
                        "at": _iso(_now())})
                for sess in self.db.find({"ref": ref, "field": field, "base": a["blob"], "in_force": {"$ne": True}}):
                    self.db.update({"_id": sess["_id"]}, {"$set": {"base": att["blob"], "updated_at": _iso(_now())},
                                                           "$addToSet": {"was": a["blob"]}})
            return ""
        except HubError as exc:
            return str(exc)

    @contextmanager
    def _replying(self, agent: dict, reply: dict, data: bytes):
        """While it runs, ``agent`` (a web agent the pack lets comment) is writing ``reply`` into the file, whose bytes are then
        ``data``: the one fact ``Hub.web_file_reply`` reads to let that write through, and nothing else of the agent's. Refused
        (:class:`~nova.hub.Denied`) unless the reply is its answer to a comment a person made in this file that mentions it:
        one it is answering now (``Mentions.answering``), or one it gave while the file was open, held until now."""
        hub = self.hub
        row = hub.db.mentions.get(reply.get("mention") or "") or {}
        now, was = hub.mentions_now, getattr(hub.mentions_now, "file_reply", None)
        answering = getattr(now, "row", None) or {}
        asked = (row.get("member") == agent["id"] and row.get("ref") == reply["ref"] and row.get("field") == reply["field"]
                 and str(row.get("anchor") or "").startswith("file:") and not row.get("declined")
                 and reply["parent"] == (row.get("comment") or row.get("thread"))
                 and (hub.db.members.get(row.get("by") or "") or {}).get("kind") == "person")
        if row.get("answered"):  # answered while the file was open: the reply that was held, as it was held
            held = hub.db[REPLIES].get(reply["_id"]) or {}
            due = not held.get("applied") and all(held.get(k) == reply[k] for k in ("mention", "author", "ref", "parent", "text"))
        else:
            due = answering.get("id") == row.get("id") and answering.get("agent") == agent["id"]
        if not (asked and due and hub.web_comments(agent)):
            raise Denied(web_access.barred_words(agent, "reply in a file but to a person's comment that mentions it",
                                                 hub.answer_only_why(agent)))
        now.file_reply = {"agent": agent["id"], "ref": reply["ref"], "blob": hashlib.sha256(data).hexdigest()}
        try:
            yield
        finally:
            now.file_reply = was

    def flush_replies(self, ref: str, *, moving: bool = False) -> None:
        """The agents' replies held for ``ref`` are written into the file, for each file nobody has open now (the people's
        own save is a version by then). One that cannot be written is kept with the reason (``why``), for the record's
        page to say. ``moving``: the record is about to move on (and may lock), so they are written though the file is still
        open: Collabora's next save is then refused as a conflict, and its person is asked to reload."""
        replies = self.hub.db[REPLIES]
        for r in replies.find({"ref": ref, "applied": False, "why": {"$in": [None, ""]}}, sort=[("at", 1)]):
            try:
                rec = self.hub.read_record(self.hub.member(r["author"]), ref)
                a = self._named(rec, r["field"], r["name"])
                sess = a and self.db.find_one({"ref": ref, "field": r["field"], "base": a["blob"], "in_force": {"$ne": True}})
                if self._open_now(sess) and not moving:
                    continue
                why = self._write_reply(r)
            except HubError as exc:
                why = str(exc)
            replies.update({"_id": r["_id"]}, {"$set": {"applied": not why, "applied_at": _iso(_now()), "why": why}})

    def refusal(self, member: dict, rec: dict, field: str, blob: str) -> str | None:
        """Why the record refused this member's last save of this file (it locked, or moved on, while they typed), as
        ``_lost`` noted it; None when none was refused, or a later save has been kept since. Shown to the person whose
        changes were not kept, and to anyone else who had the document open to edit."""
        found = self.db.find({"ref": f"{rec['resourceType']}/{rec['id']}", "field": field, "base": blob,
                              "$or": [{"in_force": {"$ne": True}}, {"spent": True}]})
        sess = next((s for s in found if s.get("refused")), None)
        lost = (sess or {}).get("refused")
        if not lost or member["id"] not in {lost.get("by"), *(sess.get("editors") or []), *(sess.get("joined") or [])}:
            return None
        return str(lost.get("why") or "it could not be saved")

    def _lost(self, member: dict, sess: dict, why: str, blob: str | None = None, *, set_aside: bool = False) -> None:
        """A save the record refused (it locked, or moved on, since) is not dropped silently: the session is flagged with
        the file the editor sent, and the track says so, so the text can be found. Written so that it outlives the
        transaction it is noted in (a move that fails, an automation's step rolled back: ``Store.surviving``), or the
        note would go with it. ``set_aside``: the working copy is no longer the session's."""
        keep = blob or sess.get("working")
        sets = {"refused": {"blob": keep, "by": member["id"], "why": why, "at": _iso(_now())},
                **({"working": None, "editors": []} if set_aside else {})}

        def write():
            self.db.update({"_id": sess["_id"]}, {"$set": sets})
            self.hub.track.append(member, "office.save_refused", sess["ref"], data={"blob": keep, "why": why})
        try:
            self.hub.db.surviving(write)
        except Exception:  # noqa: BLE001 - noting it never fails what was being done
            pass

    def settle(self, ref: str) -> None:
        """Working copies of this record left idle (Collabora went away without its exit save) become versions,
        saved as the last person who edited them."""
        cutoff = _iso(_now() - timedelta(seconds=IDLE_COMMIT))
        for sess in self.db.find({"ref": ref, "working": {"$ne": None}, "in_force": {"$ne": True},
                                 "updated_at": {"$lt": cutoff}}):
            lock = sess.get("lock")
            if lock and lock.get("exp", "") > _iso(_now()):
                continue  # still open in Collabora
            editors = sess.get("editors") or []
            m = None
            try:
                m = self._last_editor(sess, None) if editors else None
                if m and m["status"] == "active":
                    self.commit(m, sess, reason="idle")
                    self.db.update({"_id": sess["_id"]}, {"$set": {"joined": []}})  # that sitting is over
            except HubError as exc:   # (nobody who saved it may write it now: set aside, or it would be tried, and said, at every look)
                self._lost(m or {"id": "hub", "kind": "automation", "name": "Nova"}, sess, str(exc),
                           set_aside=bool(m) and not self._may_still_write(m["id"], ref))
        self.flush_replies(ref)

    # ------------------------------------------------------------------------------------------ WOPI
    def handle(self, method: str, path: str, query: dict, headers: dict, body: bytes, raw_path: str):
        """One WOPI call: (status, headers, body). ``path`` is ``/wopi/files/<id>[/contents]``."""
        parts = path.rstrip("/").split("/")
        if len(parts) not in (4, 5) or parts[:3] != ["", "wopi", "files"] or (len(parts) == 5 and parts[4] != "contents"):
            return self._json(404, {"error": "no such WOPI endpoint"})
        fid, contents = parts[3], len(parts) == 5
        token = query.get("access_token", "")
        d = self.cool.discovery()
        if d and d.proof and not lib.collabora.check_proof(d, token, self.cool.wopi_base + raw_path, headers):
            self.cool.forget()  # keys may have rotated: the next call reads them again
            d = self.cool.discovery()
            if not (d and d.proof and lib.collabora.check_proof(d, token, self.cool.wopi_base + raw_path, headers)):
                return self._json(401, {"error": "the WOPI proof is not valid"})
        claims = self.verify(token, fid)
        if not claims:
            off = self._claims(token, fid)   # (an agent's seat, and the agent switched off since: its lock goes, and nothing is taken as its own)
            sess = self.db.get(fid) if off else None
            gone = self._seat_gone(off, sess, method, contents, headers, body) if sess else None
            return gone or self._json(401, {"error": "the access token is not valid, or has expired"})
        sess = self.db.get(fid)
        if not sess:
            return self._json(404, {"error": "no such file"})
        if claims.get("k"):
            return self.door.answer(sess, claims, method, contents)
        try:
            member = self.hub.member(claims["m"])
        except HubError:
            return self._json(401, {"error": "no such member"})
        if member.get("status") != "active":
            return self._json(401, {"error": "the member is not active"})
        try:
            try:
                acting, run_id = self._acting(member, claims, sess)
                if claims.get("a") and contents and self._exiting(headers):   # (the seat was cut off, and has not said so yet)
                    raise Denied("an agent's edit is saved when it asks for it, not as the document closes")
            except Denied:
                if gone := self._seat_gone(claims, sess, method, contents, headers, body):
                    return gone
                raise
            if method == "GET" and not contents:
                return self._json(200, self.check_file_info(member, claims, sess, acting))
            if method == "GET" and contents:
                return self.get_file(member, sess, acting)
            if method == "POST" and contents:
                return self.put_file(member, claims, sess, headers, body, acting, run_id)
            if method == "POST":
                return self.override(member, claims, sess, headers)
        except Denied as exc:
            if method == "POST" and contents:
                self._not_taken(sess, headers)
            if self.hub.kept_from(member, sess["ref"]):   # (a token given out before it was: answered as for a file that never was)
                return self._json(404, {"error": "no such file"})
            return self._json(403, {"error": str(exc)})
        except NotFound as exc:
            return self._json(404, {"error": str(exc)})
        except HubError as exc:
            return self._json(409, {"error": str(exc)})
        return self._json(405, {"error": "method not allowed"})

    @staticmethod
    def _json(code: int, obj, extra: dict | None = None):
        return code, {"Content-Type": "application/json", **(extra or {})}, json.dumps(obj, default=decimals.jsonable).encode()

    def check_file_info(self, member: dict, claims: dict, sess: dict, acting: dict | None = None) -> dict:
        acting = acting or member  # whom the access checks are for (an agent asked in a comment: its writer)
        rec = self.hub.read_record(acting, sess["ref"])
        self.refuse_draft(acting, sess)
        replying = self._reply_seat(claims, sess)
        write = bool(claims.get("w")) and not sess.get("in_force") and (
            self.may_reply(acting, rec, sess["field"], name=sess["name"], ctype=sess.get("contentType") or "") if replying
            else self.may_edit(acting, rec, sess["field"], name=sess["name"], ctype=sess.get("contentType") or "")
            and not (acting is not member and self.comment_state(rec)))  # an agent asked in a comment writes no review's
        rtype = sess["ref"].split("/", 1)[0]
        self.hub.note_view(member, sess["ref"], how="office")
        if not claims.get("a"):
            if write:
                self.db.update({"_id": sess["_id"]}, {"$addToSet": {"writers": member["id"]}})
            self.door.opened(member, sess, write)
        rt = self.hub.record_type(rtype)
        out_of_use = bool(rt) and self.hub.obsolete_state(self.hub.type_for(rt, rec), rec)
        past = sess.get("past")
        old = past is not None and (self.past_revision(member, sess["ref"], sess["field"], sess["base"], past) or {}
                                    ).get("state") == "superseded"
        mark = "OBSOLETE" if out_of_use else "SUPERSEDED" if old else ""
        return {**self.file_info(sess, member, write, claims.get("o") or ""),
                **({"WatermarkText": mark} if mark else {})}  # on the view, print and export of what is no longer in force

    def file_info(self, sess: dict, member: dict, write: bool, origin: str) -> dict:
        """What Collabora is told of the file and of whose view it is. The document's owner is who made the record, or Nova itself
        where that is how it takes somebody out (``doorkeeper.py``)."""
        blob = self.current_blob(sess)
        meta = self.hub.db.file_meta(blob) or {}
        rtype, rid = sess["ref"].split("/", 1)
        first = self.hub.db.record_versions.find_one({"type": rtype, "id": rid}, sort=[("version", 1)])
        owner = lib.doorkeeper.KEEPER if self.door.needed() else (first or {}).get("actor") or "organization"
        return {
            "BaseFileName": sess["name"], "Size": int(meta.get("size") or 0), "Version": blob,
            "OwnerId": owner, "UserId": member["id"],
            "UserFriendlyName": member["name"], "UserCanWrite": write, "ReadOnly": not write,
            "UserCanNotWriteRelative": True, "UserCanRename": False, "SupportsRename": False,
            "SupportsLocks": True, "SupportsUpdate": True, "SupportsGetLock": True,
            "PostMessageOrigin": origin, "LastModifiedTime": sess["modified"],
            "DisablePrint": False, "DisableExport": False, "DisableCopy": False, "HidePrintOption": False,
            "HideExportOption": False, "HideSaveOption": False, "EnableShare": False, "IsAdminUser": False,
            "UserExtraInfo": {},
        }

    def get_file(self, member: dict, sess: dict, acting: dict | None = None):
        acting = acting or member
        self.refuse_draft(acting, sess)
        if sess.get("working"):  # the session's working copy: no record names it yet, so read the record instead
            self.hub.read_record(acting, sess["ref"])
            got = self.hub.db.get_file(sess["working"])
            if not got:
                raise NotFound("the working copy is missing")
            data = got[0]
            self.hub.note_view(member, sess["ref"], how="file")
        else:
            data, _ = self.hub.read_file(acting, sess["ref"], sess["base"])
        return 200, {"Content-Type": "application/octet-stream", "X-WOPI-ItemVersion": self.current_blob(sess)}, data

    def _lock_of(self, sess: dict) -> str:
        lock = sess.get("lock") or {}
        return lock.get("id", "") if lock.get("exp", "") > _iso(_now()) else ""

    def put_file(self, member: dict, claims: dict, sess: dict, headers: dict, body: bytes, acting: dict | None = None,
                 run_id: str | None = None):
        """A save. Every explicit one (not an autosave) is counted when it has been answered, however it went (kept, refused,
        conflicted), so the record's page can tell that the hub holds the save it asked Collabora for (``saves``)."""
        autosave = headers.get("x-cool-wopi-isautosave", headers.get("x-lool-wopi-isautosave", "")).lower() == "true"
        try:
            out = self._put_file(member, claims, sess, headers, body, acting or member, run_id)
        except HubError as exc:
            if not autosave:
                self._answered(sess["_id"], False, str(exc))
            raise
        if not autosave:
            why = "" if out[0] == 200 else str(json.loads(out[2]).get("error") or "the save was not kept")
            self._answered(sess["_id"], out[0] == 200, why)
        return out

    def forget_refusal(self, sess: dict) -> None:
        """A document opened afresh (nobody has it open: no lock) says nothing of a save refused in an earlier sitting; the
        words of a refusal belong to the changes still open in the editor."""
        if not self._lock_of(sess) and (sess.get("save_result") or {}).get("ok") is False:
            self.db.update({"_id": sess["_id"]}, {"$set": {"save_result": {"ok": True, "why": ""}}})

    def _as_opened(self, sess: dict, body: bytes) -> bytes:
        """The saved file with what Collabora drops from every Word file it writes put back: the kind of the fill-in fields."""
        if lib.collabora.extension(sess["name"]) not in ("docx", "docm", "dotx"):
            return body
        had = self.hub.db.get_file(self.current_blob(sess))
        return word_fields.keep_kinds(had[0], body) if had else body

    def _answered(self, sid: str, ok: bool, why: str = "") -> None:
        self.db.update({"_id": sid}, {"$inc": {"saves": 1}, "$set": {"save_result": {"ok": ok, "why": why}}})

    def saves(self, ref: str, field: str, blob: str) -> dict | None:
        """How many explicit saves of this file the hub has answered, and how the last went: ``{saves, ok, why}``. The file
        is named as the record's page drew it, so the session that had it, and has moved on since, answers (as
        ``successor`` follows it). None when no session has had it."""
        found = sorted(self.db.find({"ref": ref, "field": field, "in_force": {"$ne": True},
                                     "$or": [{"base": blob}, {"was": blob}, {"origin": blob}]}),
                       key=lambda x: str(x.get("updated_at") or ""), reverse=True)
        if not found:
            return None
        last = found[0].get("save_result") or {}
        return {"saves": int(found[0].get("saves") or 0), "ok": bool(last.get("ok", True)), "why": str(last.get("why") or "")}

    def _set_aside(self, member: dict, sess: dict, why: str) -> None:
        """A working copy the record would not take: noted (``_lost``: the track, and the page's "not kept" words), kept as
        the session's ``refused`` file, and no longer the session's working copy, so a later move does not commit it over a
        record that has moved on, nor holds a move back. The editor still holds the text."""
        self._lost(member, sess, why, set_aside=True)

    def _keep(self, member: dict, sess: dict, body: bytes, why: str, run_id: str | None = None) -> None:
        """The text of a save that is not taken, kept as the session's ``refused`` file, and said (``_lost``)."""
        try:
            blob = self.hub.add_file(member, sess["ref"].split("/", 1)[0], body, sess["name"],
                                     sess.get("contentType") or lib.collabora.mime_of(lib.collabora.extension(sess["name"])), run_id=run_id)["blob"]
        except HubError:
            blob = None
        self._lost(member, sess, why, blob)

    def _conflict(self, member: dict, sess: dict, body: bytes, why: str, *, kept: bool):
        """Refuse a save: 409 with ``COOLStatusCode`` 1010 (Collabora asks the user to overwrite or reload). The refusal is
        remembered (``conflict``): the user's Overwrite that follows carries no timestamp. An explicit save's text is kept
        and the track says so (an autosave of another's session is not worth a file each)."""
        self.db.update({"_id": sess["_id"]}, {"$set": {"conflict": {"by": member["id"], "at": _iso(_now())}}})
        if kept:
            self._keep(member, sess, body, why)
        return self._json(409, {"COOLStatusCode": 1010, "LOOLStatusCode": 1010, "error": why})

    def _put_file(self, member: dict, claims: dict, sess: dict, headers: dict, body: bytes, acting: dict, run_id: str | None):
        hdr = lambda name: headers.get(f"x-cool-wopi-{name}", headers.get(f"x-lool-wopi-{name}", ""))
        held = self._lock_of(sess)
        if held and headers.get("x-wopi-lock", "") != held:
            return self._json(409, {"error": "the file is locked"}, {"X-WOPI-Lock": held})
        rec = self.hub.read_record(acting, sess["ref"])
        asked = acting is not member  # an agent asked in a comment (``_acting``): it edits a draft, and comments in no review
        seat = ((sess.get("coedit") or {}).get(str(claims.get("e"))) or {}) if claims.get("a") else None
        replying = self._reply_seat(claims, sess)  # ... or it answers a comment, which a review takes too: comments only
        if replying:
            refused = not (claims.get("w") and not sess.get("in_force") and self.may_reply(
                acting, rec, sess["field"], name=sess["name"], ctype=sess.get("contentType") or ""))
        else:
            refused = (not claims.get("w") or sess.get("in_force") or not self.may_edit(
                acting, rec, sess["field"], name=sess["name"], ctype=sess.get("contentType") or "")
                or (asked and self.comment_state(rec)))
        if refused:
            if sess.get("past") is None and self.locked(rec) and self.hub.may(acting, "edit", rec) \
                    and not self.edit_by_refusal(acting, rec) \
                    and len(body) <= self.hub.MAX_FILE:   # the record locked while they were typing: the text they sent is kept
                self._keep(member, sess, body, "the record was locked when this was saved", run_id)
            raise Denied(("the comment's writer may not comment in this document now" if replying else
                          self.edit_by_refusal(acting, rec)) or "you may read this document but not change it"
                         + (": revise the record first" if self.locked(rec) else ""))
        autosave = hdr("isautosave").lower() == "true"
        exitsave = hdr("isexitsave").lower() == "true"
        stamp = hdr("timestamp")
        changed = self.attachment(rec, sess["field"], sess["base"]) is None  # replaced on the record since it was opened
        if stamp and (stamp != sess["modified"] or changed):
            return self._conflict(member, sess, body, "the file changed since it was opened", kept=not autosave)
        if changed:
            # No timestamp: the user's Overwrite, after a conflict the hub refused. Any other save without one must not
            # replace a file the record holds in its place (an automation's, or another person's).
            if not sess.get("conflict"):
                return self._conflict(member, sess, body, "the record holds another file now (it was replaced since this "
                                      "was opened), so this save, which does not say what it was made from, did not "
                                      "replace it", kept=not autosave)
            f = self._field(sess["ref"].split("/", 1)[0], sess["field"])
            now = rec.get(f["path"].removesuffix(".*"))
            cur = now[-1] if isinstance(now, list) and now else now
            if isinstance(cur, dict) and cur.get("blob"):
                self.db.update({"_id": sess["_id"]}, {"$set": {"base": cur["blob"]}})
                sess["base"] = cur["blob"]
        if len(body) > self.hub.MAX_FILE:
            return self._json(413, {"error": "the file is too large"})
        rtype = sess["ref"].split("/", 1)[0]
        # a reply seat whose comment's writer may edit this draft carries what has been typed in the session and not saved
        typed = (replying and not self.comment_state(rec) and self.may_edit(
            acting, rec, sess["field"], name=sess["name"], ctype=sess.get("contentType") or "") and self._typed(sess, body))
        # in review: the state's, so whoever saves, only comments are kept
        comments = self.comment_state(rec) or (replying and not typed)
        if comments:
            try:
                self._check_words(sess, body)
            except CommentsOnly as exc:
                self.db.update({"_id": sess["_id"]}, {"$set": {"save_result": {"ok": False, "why": str(exc)}}})
                raise
        body = self._as_opened(sess, body)
        att = self.hub.add_file(member, rtype, body, sess["name"], sess.get("contentType") or lib.collabora.mime_of(
            lib.collabora.extension(sess["name"])), _commenting=comments, run_id=run_id)
        if seat is not None and "unsaved" not in seat:
            # Collabora's own save with the seat's token before the seat has read the session (an autosave): it holds what
            # people typed, which the reading would no longer show
            self.db.update({"_id": sess["_id"]}, {"$set": {f"coedit.{claims['e']}.early": True}})
        if seat and "unsaved" in seat and not comments and self._carries(sess, seat, body, replying):
            # not all of it is the agent's: the people who have the document open to edit are authors beside it
            for mid in self._seat_people(seat) or [acting["id"]]:
                self._join(sess, mid)
                sess = self.db.get(sess["_id"])
        elif att["blob"] != sess["base"] and not comments:  # their save changed the file: only then are they an author of what it becomes
            self._join(sess, member["id"])
        modified = _iso(_now())
        editors = [m for m in (sess.get("editors") or []) if m != member["id"]] + [member["id"]]
        self.db.update({"_id": sess["_id"]}, {"$set": {"working": att["blob"], "modified": modified,
                                                        "editors": editors, "updated_at": modified},
                                              "$unset": {"conflict": "", "left": "", **({"lock.left": ""} if held else {})}})   # (what seats left behind is in it)
        sess = self.db.get(sess["_id"])
        self._tell_mentioned(member, sess, att["blob"], seat)  # every save, an autosave too: each comment is sent once
        if exitsave or not autosave:
            if sess["working"] == sess["base"]:  # saved, but unchanged: no new version
                self.db.update({"_id": sess["_id"]}, {"$set": {"working": None, "editors": []}})
            else:
                try:
                    self.commit(member, sess, reason="exit" if exitsave else "save", run_id=run_id, reply=replying and comments)
                except HubError as exc:  # it locked, moved on or replaced the file meanwhile: said, never left as a copy
                    self._set_aside(member, sess, str(exc))
                    raise
        elif comments:  # a kept autosave: the words once said refused are no longer
            self.db.update({"_id": sess["_id"]}, {"$set": {"save_result": {"ok": True, "why": ""}}})
        return self._json(200, {"LastModifiedTime": modified}, {"X-WOPI-ItemVersion": att["blob"]})

    @staticmethod
    def _exiting(headers: dict) -> bool:
        """Whether this save is the one Collabora makes as the last who had the document open leaves."""
        return headers.get("x-cool-wopi-isexitsave", headers.get("x-lool-wopi-isexitsave", "")).lower() == "true"

    def _seat_gone(self, claims: dict, sess: dict, method: str, contents: bool, headers: dict, body: bytes):
        """What Collabora still asks with the token of an agent's seat that has left, or whose agent was switched off: only now
        does it release the lock it took with that token, and that is answered (else None: the call is refused). A session
        the seat changed and did not save (track changes on and off, steps undone) with nobody else in it is saved on the way
        out: that save is never the agent's. What people left in it is kept as theirs (:meth:`_left_behind`); else it is refused,
        and Collabora then gives the file up without unlocking, so the lock goes with the refusal."""
        if not claims.get("a") or method != "POST":
            return None
        if contents:
            if self._exiting(headers) and self._lock_of(sess) in ("", headers.get("x-wopi-lock", "")):
                if kept := self._left_behind(claims, sess, headers, body):
                    return kept
                self._release(sess, headers)
            return None
        return self._release(sess, headers) if headers.get("x-wopi-override", "").upper() == "UNLOCK" else None

    def _left_behind(self, claims: dict, sess: dict, headers: dict, body: bytes):
        """The file as it closes on an agent's seat, when somebody had it open to edit during the seat's stay and has left: what
        they had not saved is in this save and nowhere else. It is taken as that person's own exit save is (the same checks,
        their version, each of them an author). Not when something of the agent's may be in it that it did not save: then it is
        no version, and the file is kept and they are told (:meth:`_keep`). None: nobody changed it, or it was not taken."""
        left, cut = sess.get("left") or {}, (sess.get("coedit") or {}).get(str(claims.get("e"))) or {}   # (``cut``: it has not left yet)
        people = self._seat_people({"views": left.get("people"), "later": cut.get("views")})
        ext, last = lib.collabora.extension(sess["name"], sess.get("contentType") or ""), sess.get("working") or sess["base"]
        was, now = ({c["sent_key"]: c["author"] for c in filecomments.comments_in(data, ext)}
                    for data in ((self.hub.db.get_file(last) or (b"",))[0], body))
        if not people or not (left.get("unsaved") or cut.get("unsaved") or was.keys() != now.keys() or self._typed(sess, body, last)):
            return None
        who = self.hub.member(people[0])
        agents = {self._name(a) for a in [*(left.get("agents") or []), claims["m"]]}
        if cut or left.get("wrote") or agents & {now[k] for k in now.keys() - was.keys()}:
            self._keep(who, sess, body, "the document closed with an agent's unfinished change in it, so it was not made a version")
            return None
        for mid in people:
            self._join(sess, mid)
        try:
            out = self.put_file(who, {"w": True}, self.db.get(sess["_id"]), headers, body)
        except HubError:   # (said, and kept, as it is for any person's save the record does not take)
            return None
        return out if out[0] == 200 else None

    def _not_taken(self, sess: dict, headers: dict) -> None:
        """A save was refused to who sent it, and Collabora asks nothing more with that token, not to release its lock either: the next to
        open the file would be given it read only for ``LOCK_TTL``. So the lock goes with the save the file closes with, and one that is
        kept, for whoever else may have the file open, is the next one's who asks (``override``) until a save under it is taken."""
        if self._exiting(headers):
            self._release(sess, headers)
        elif self._lock_of(sess):
            self.db.update({"_id": sess["_id"]}, {"$set": {"lock.left": True}})

    def _release(self, sess: dict, headers: dict):
        """Release the lock the call names, where nothing else will (``_seat_gone``, ``_not_taken``); refused, a kept lock would
        stand for ``LOCK_TTL`` and the next to join the file would be given it read only. Nothing is saved and no version
        is made here: a working copy left behind waits for ``settle``, as any does."""
        held = self._lock_of(sess)
        if held != headers.get("x-wopi-lock", ""):
            return self._json(409, {"error": "lock mismatch"}, {"X-WOPI-Lock": held})
        self.db.update({"_id": sess["_id"]}, {"$set": {"lock": None}})
        if not sess.get("working"):   # nobody's changes wait: the sitting is over
            self.db.update({"_id": sess["_id"]}, {"$set": {"joined": []}})
            self.flush_replies(sess["ref"])
        return 200, {}, b""

    def override(self, member: dict, claims: dict, sess: dict, headers: dict):
        op = headers.get("x-wopi-override", "").upper()
        want, held = headers.get("x-wopi-lock", ""), self._lock_of(sess)
        exp = _iso(_now() + timedelta(seconds=LOCK_TTL))
        conflict = lambda: self._json(409, {"error": "lock mismatch"}, {"X-WOPI-Lock": held})
        if op == "GET_LOCK":
            return 200, {"X-WOPI-Lock": held}, b""
        if op == "LOCK" and headers.get("x-wopi-oldlock"):  # unlock and relock
            if held != headers["x-wopi-oldlock"]:
                return conflict()
            self.db.update({"_id": sess["_id"]}, {"$set": {"lock": {"id": want, "exp": exp, "by": member["id"]}}})
            return 200, {}, b""
        if op in ("LOCK", "REFRESH_LOCK"):
            if not want or (held and held != want and not (op == "LOCK" and sess["lock"].get("left"))) or (op == "REFRESH_LOCK" and held != want):
                return conflict()
            # (nobody had it open: a sitting starts, and what seats said as they left, ``left``, is of an earlier one)
            self.db.update({"_id": sess["_id"]}, {"$set": {"lock": {"id": want, "exp": exp, "by": member["id"]}},
                                                  **({} if held else {"$unset": {"left": ""}})})
            return 200, {}, b""
        if op == "UNLOCK":
            if held != want:
                return conflict()
            self.db.update({"_id": sess["_id"]}, {"$set": {"lock": None}})
            sess = self.db.get(sess["_id"])
            if sess.get("working"):  # the session ended with edits not yet a version
                try:
                    by = self._last_editor({**sess, "editors": sess.get("editors") or [member["id"]]}, member)
                except HubError:
                    by = member
                try:
                    rec = self.hub.read_record(by, sess["ref"])
                    if not self.may_edit(by, rec, sess["field"], name=sess["name"], ctype=sess.get("contentType") or ""):
                        raise Denied("the record could not be edited when the document was closed")
                    self.commit(by, sess, reason="closed")
                except HubError as exc:  # the editor's text is said not kept, never left as a copy (closing still succeeds)
                    self._set_aside(by, sess, str(exc))
            self.db.update({"_id": sess["_id"]}, {"$set": {"joined": []}})  # the last person left: the sitting is over
            self.flush_replies(sess["ref"])  # an agent's answers held while it was open go in now
            return 200, {}, b""
        if op == "PUT_USER_INFO":
            return 200, {}, b""
        return self._json(501, {"error": f"{op or 'that operation'} is not supported"})
