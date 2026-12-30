"""The outbox: messages a workflow sent, and their delivery.

A workflow's ``message.send`` queues a message. A delivery connector (a *service* member with a token, granted the
channels it delivers on) lists what is queued for its channels, claims a message, and marks it sent or failed. A
message records the data classes it quotes; a connector, like a person, sees its body only if it reads all of them,
and claims only what it can read. Every change of status is on the track.

A message still undelivered past its channel's deadline is escalated by the clock (``nova tick``); on an
urgent channel (a page) a person is also given the work of delivering it by hand ("Phone the manager"), as they are
whenever a connector reports a failure. A person who reads the message may mark it delivered by hand, with a note.

A message says its ``purpose``. A *commercial* one (Canada's anti-spam law, CASL) goes only to a record whose type
declares ``[consent]`` and whose recorded consent holds on the day: express until withdrawn, implied for as long as the
type says (two years), with its date and source on record, and not withdrawn. ``Hub.consent_problem`` is the rule; it
is checked when the message is queued and again when it is delivered, so a withdrawal in between stops it (the
message is *refused*). A message to a record that declares consent must say its purpose; nothing is assumed.

A message may go to someone outside the organization (a bank asked to confirm a balance): a record whose type names the
field that holds its address (``contact``). The address is copied onto the message when it is queued, so the message
says where it went, and a message to such a record with no address on the channel is refused. A message may carry
files (``files``: a signed letter), read by the connector that claimed it while it sends it, or by a person who may
deliver it by hand; each read is on the track. Such a message is about the client its work was about, not the
outside party, so the client's directives still keep it from whom they keep the client's file.

A message to anybody outside the organization about a record that is limited to some people (``nova/limits.py``) is *held*: whoever is on a
limit is a member, so nobody else may see that record, in the portal or anywhere. ``Hub.messages_limited`` is the rule; it is asked when the
message is written and again when it is sent, and what is held then stays held until a person who may open the record sends it, which they can
once no limit holds for it any more, or drops it. For everybody else, the connector too, it isn't there. A sign-in code says nothing of a
record, and goes.

Deadlines and who delivers by hand come from the organization's ``[organization.outbox.<channel>]`` settings:
``deadline_minutes``, ``urgent``, ``deliver_role``, ``task`` (the work's wording; ``{to}`` is the recipient).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from . import clock
from . import limits
from . import notices
from . import schema
from . import views_access
from . import visibility
from .db import utcnow

DEFAULTS = {
    "page": {"deadline_minutes": 5, "urgent": True, "task": "Phone {to}"},
    "fax": {"deadline_minutes": 120, "task": "Fax this to {to}"},
    "default": {"deadline_minutes": 240, "task": "Deliver this {channel} message to {to}"},
}
LEASE = timedelta(minutes=10)  # a claim not finished in this time may be claimed again
OPEN = ("queued", "sending", "failed")  # not delivered yet
HELD = "held"   # written, and not to be sent: it is about a record that is limited (:meth:`OutboxMixin.messages_limited`)
DROPPED = "dropped"   # it was held, and a person said that it is not to go
WHY_HELD = "It is about a record that is limited to some people, and whoever it is to is not one of them."
PURPOSES = ("commercial", "transactional")  # commercial: consent is checked; transactional: what they asked for, or owe
SHA256 = re.compile(r"[0-9a-f]{64}")  # a kept file's name


def _parse(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _stamp(t: datetime) -> str:
    return t.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def held(refs: list[str]) -> dict:
    """What the row of a message says that is held for these records."""
    return {"status": HELD, "note": WHY_HELD, "held_for": refs}


class OutboxMixin:
    """The outbox's rules, mixed into the Hub."""

    # ------------------------------------------------------------------ consent (CASL)
    def consent_problem(self, recipient: str, purpose: str | None, today: str | None = None) -> str | None:
        """Why a message for ``purpose`` may not go to ``recipient`` today, or None when it may. A commercial message
        needs the recipient's consent, recorded and holding; a message to a record whose type declares consent must
        say its purpose."""
        from datetime import date
        from .expr import shift_date
        from . import schema
        today = today or self.engine.now().date().isoformat()
        rtype, _, rid = str(recipient or "").partition("/")
        rt = self.record_type(rtype) if rid else None
        if purpose not in (None, "", *PURPOSES):
            return f"a message's purpose is {' or '.join(PURPOSES)}, not {purpose!r}"
        if not purpose:
            return (f"say whether a message to {schema.mid_sentence(rt.label)} {rid} is commercial or transactional: "
                    f"its consent to commercial messages is on record") if rt and rt.consent else None
        if purpose != "commercial":
            return None
        if not rt or not rt.consent:
            return (f"a commercial message goes only to someone whose consent is on record; {recipient or 'nobody'} "
                    f"is not a record that holds consent")
        rec = self.records.read(rtype, rid)
        if rec is None:
            return f"there is no {schema.mid_sentence(rt.label)} {rid}"
        c = rt.consent
        name = self.title(rec) or f"{rt.label} {rid}"
        kind, given = schema.first(rec, c["kind"]), str(schema.first(rec, c["date"]) or "")[:10]
        source, withdrawn = schema.first(rec, c["source"]), str(schema.first(rec, c["withdrawn"]) or "")[:10]
        if not kind:
            return f"{name} has no consent to commercial messages on record"
        if kind not in c["lasts"]:
            return f"{name}'s consent is {kind!r}, which does not permit commercial messages"
        if not given or not str(source or "").strip():
            return f"{name}'s {kind} consent has no {'date' if not given else 'source'} on record"
        try:
            date.fromisoformat(given)
        except ValueError:
            return f"{name}'s consent date {given!r} is not a date"
        if given > today:
            return f"{name}'s consent is dated {given}, after today"
        if withdrawn and withdrawn <= today:
            return f"{name} withdrew consent on {withdrawn}"
        lasts = c["lasts"][kind]
        if lasts:
            ends = shift_date(given, "+", int(lasts[:-1]), lasts[-1])
            if ends <= today:
                return f"{name}'s {kind} consent (given {given}) lapsed on {ends}"
        return None

    # ------------------------------------------------------------------ outside parties
    def message_address(self, recipient: str, channel: str) -> dict | None:
        """Where a message on ``channel`` to ``recipient`` goes, when its type names the field that holds its address
        (``contact``): ``{"address", "class"}``, the address as the record has it now and the data class it is kept
        in. None when the recipient is no record, or its type names no address for the channel (the portal reaches a
        subject by their record). A ValueError says why a message to it may not be queued: there is no such record,
        or it has no address there."""
        to = str(recipient or "")
        if "/" not in to or to.startswith(("role:", "member:")):
            return None
        rt = self.record_type(to.split("/", 1)[0])
        path = (rt.contact.get(channel) or rt.contact.get("*")) if rt is not None else None
        if not path:
            return None
        own = self.resolve_ref(to)
        rec = self.records.read(*own.split("/", 1)) if own else None
        if rec is None:
            raise ValueError(f"there is no {to}")
        # where the field is in this record, read as the record page reads it: through lists (telecom.1.value), and
        # an email beside its ``with`` (system = email) wherever it sits in the list
        f = next((f for f in rt.fields if f["path"] == path), None)
        address = schema.first(rec, schema.locate(rec, path, (f or {}).get("with")))
        if not isinstance(address, str) or not address.strip():
            name = self.title(rec) or f"{rt.label} {to.split('/', 1)[1]}"
            raise ValueError(f"{name} has no {channel} address on record")
        return {"address": address.strip(), "class": self.class_of(own.split("/", 1)[0])}

    def message_files(self, files) -> list[dict]:
        """The files a message carries (``files``: one attachment or a list, as a record's attachment fields hold
        them), each one kept: ``[{blob, name, contentType, size, data_class}]``. A ValueError names one that is
        not a file or is not kept."""
        if files in (None, "", []):
            return []
        out = []
        for f in files if isinstance(files, list) else [files]:
            blob = f.get("blob") if isinstance(f, dict) else None
            meta = self.db.file_meta(blob) if isinstance(blob, str) and SHA256.fullmatch(blob) else None
            if meta is None:
                raise ValueError(f"files: {str(f)[:80]!r} is not a file Nova keeps (an attachment field's value)")
            out.append({"blob": blob, "name": str(f.get("name") or blob[:12])[:200],
                        "contentType": meta.get("contentType") or "application/octet-stream",
                        "size": meta.get("size"), "data_class": meta.get("data_class")})
        return out

    def outbox_file(self, member: dict, oid, blob: str) -> tuple[bytes, dict]:
        """A file a message carries (a signed letter), for the service that claimed the message while it sends it,
        or for a person who may deliver it by hand. Reading it is on the track, and is a view of the file the message
        is about."""
        from .hub import Denied, NotFound
        row = self._message(oid, member)
        named = next((f for f in row.get("files") or [] if f.get("blob") == blob), None)
        if named is None:
            raise NotFound(f"message {row['id']} carries no such file")
        sending = (member.get("kind") == "service" and row["status"] == "sending"
                   and row.get("claimed_by") == member["id"] and self.may_read_message(member, row))
        if not (sending or self.may_deliver_by_hand(member, row)):
            self.track.append(member, "access.denied", f"outbox:{row['id']}",
                              data={"what": "read a file a message carries"})
            raise Denied(f"{member.get('name') or member['id']} may not read message {row['id']}'s files: they are "
                         f"read by the service that claimed it while it sends it, or by a person who may deliver it")
        got = self.db.get_file(blob)
        if got is None:
            raise NotFound(f"message {row['id']} carries no such file")
        data, meta = got
        with self.db:
            self._outbox_event(member, "outbox.file_read", row, file=blob)
        about = self.message_about(row)
        if about:
            self.note_view(member, about, how=f"outbox message {row['id']}")
        return data, {"name": named.get("name") or blob[:12], "contentType": named.get("contentType")
                      or meta.get("contentType") or "application/octet-stream", "size": len(data)}

    def _refuse_if_no_consent(self, member: dict, row: dict) -> None:
        """At delivery, a commercial message whose consent no longer holds is refused, not delivered."""
        from .hub import Invalid
        if row.get("purpose") != "commercial":
            return
        why = self.consent_problem(row["recipient"], "commercial")
        if not why:
            return
        with self.db:
            self.db.outbox.set(row["id"], {"status": "refused", "done_at": utcnow(), "done_by": member["id"],
                                           "note": why[:2000]})
            row = self._message(row["id"])
            seq = self._outbox_event(member, "outbox.refused", row, reason=why[:2000])
            self._close_delivery_work(row, member, seq)
        raise Invalid(f"message {row['id']} is refused: {why}")

    # ------------------------------------------------------------------ what is about a limited record
    def _message_records(self, rows: list[dict], runs: dict[str, dict] | None = None) -> dict[int, list[str]]:
        """The records each of these messages has to do with, by its number: the one it is about, the one it is to, the one the work that sent it
        is about, and those its words may come from: the others this work names, those read as it was written (``names``), those that alone have a
        file it carries, and those it was held for. ``runs``: the work, where it is not written yet as it is now."""
        ids = sorted({r["run_id"] for r in rows if r.get("run_id")} - (runs or {}).keys())
        runs = {**{r["_id"]: r for r in (self.db.runs.find({"_id": {"$in": ids}}, fields=["record", "ctx"]) if ids else ())}, **(runs or {})}
        out = {}
        for row in rows:
            run = runs.get(row.get("run_id")) or {}
            refs = [self.message_about(row), row.get("recipient"), run.get("record"), *visibility.refs_named(self, run.get("ctx"), True),
                    *(row.get("names") or ()), *(row.get("held_for") or ())]
            for f in row.get("files") or ():
                has = (self.db.file_meta(f["blob"]) or {}).get("records") or []
                refs += has if limits.limited(self, has).issuperset(has) else []
            out[row["id"]] = [r for r in dict.fromkeys(filter(None, refs)) if "/" in r]
        return out

    def messages_limited(self, rows: list[dict], runs: dict[str, dict] | None = None) -> dict[int, list[str]]:
        """Which of these messages may not go as things are now, by number, each with the limited records it is about or its words may come from:
        those to somebody outside the organization. Whose own record is limited is told of the rest of what is theirs, as in the portal
        (``nova/portal.py``): it counts only where the message is about that one."""
        rows = [r for r in rows if not str(r.get("recipient") or "").startswith(("role:", "member:")) and r.get("purpose") != "sign-in"]
        if not rows or not limits.in_use(self):
            return {}
        named = self._message_records(rows, runs)
        refs = sorted({ref for of in named.values() for ref in of})
        here = {r["_id"] for r in self.db.records.find({"_id": {"$in": refs}}, fields=["_id"])}
        now = {ref: ref if ref in here else self.resolve_ref(ref) for ref in refs}
        shut = limits.limited(self, now.values())
        out = {}
        for row in rows:
            to, held = now.get(row.get("recipient")), row.get("held_for") or ()
            about = self._work_about(row, runs)
            theirs = to if about and (now.get(about) or about) != to else None   # (it is about something else: their own record says nothing)
            if on := [ref for ref in named[row["id"]] if now[ref] in shut and now[ref] != theirs or now[ref] is None and ref in held]:
                out[row["id"]] = on
        return out

    def _work_about(self, row: dict, runs: dict[str, dict] | None = None) -> str | None:
        """The record that the work which sent a message is about, or None."""
        rid = row.get("run_id")
        run = (runs or {}).get(rid) or (self.db.runs.find_one({"_id": rid}, fields=["record"]) if rid else None)
        return (run or {}).get("record")

    def hold_limited(self, rows: list[dict]) -> list[dict]:
        """Those of these messages that may go. One that may not (:meth:`messages_limited`) and still waits is held from now on; one that a
        connector is sending at this moment is left to it."""
        rows = [r for r in rows if r["status"] in OPEN]
        shut = self.messages_limited(rows)
        for row in rows:
            if row["id"] in shut:
                self._hold(row, shut[row["id"]])
        return [r for r in rows if r["id"] not in shut]

    def _hold(self, row: dict, refs: list[str]) -> None:
        with self.db:
            if self.db.outbox.update({"_id": row["id"], "$or": [{"status": {"$in": ["queued", "failed"]}}, self._stale()]},
                                     {"$set": {**held(refs), "claimed_by": None, "claimed_at": None, "done_at": None, "done_by": None}}):
                seq = self._outbox_event(limits.NOVA, "outbox.held", row)
                self._close_delivery_work(row, limits.NOVA, seq, why=f"message {row['id']} is not waiting to be delivered any more")

    @staticmethod
    def _stale() -> dict:
        """The rows a connector claimed and did not finish in time, as a condition."""
        return {"status": "sending", "$or": [{"claimed_at": None}, {"claimed_at": {"$lt": _stamp(clock.real() - LEASE)}}]}

    # ------------------------------------------------------------------ configuration
    def channel_settings(self, channel: str) -> dict:
        conf = (self.organization.get("outbox") or {}) if isinstance(self.organization.get("outbox"), dict) else {}
        base = {**DEFAULTS["default"], **(conf.get("default") or {})}
        out = {**base, **DEFAULTS.get(channel, {}), **(conf.get(channel) or {})}
        try:
            out["deadline_minutes"] = max(1, int(out.get("deadline_minutes") or 240))
        except (TypeError, ValueError):
            out["deadline_minutes"] = 240
        out["urgent"] = bool(out.get("urgent"))
        return out

    @property
    def message_class(self) -> str:
        """The data class a message of fixed wording is read under (``[organization] message_class``): who reads it
        reads the outbox."""
        return (self.pack.organization if self.pack else {}).get("message_class") or "messages"

    def message_classes_of(self, row: dict) -> list[str]:
        """The data classes a message's words come from (``engine.message_classes``): never none."""
        return list(row["classes"])

    def message_about(self, row: dict) -> str | None:
        """Whose message it is (a client's record): the record it is sent to when that is a subject's or in one's
        file; else the record its run is about (a page to a role or a member, a letter to an outside party such as a
        bank asked to confirm a balance: the work was about the client, whose directives still hold); else the
        record it is sent to."""
        to = row.get("recipient") or ""
        to_rec = to if "/" in to and not to.startswith(("role:", "member:")) else None
        if to_rec and to_rec.split("/", 1)[0] in self.subject_types():
            return to_rec
        run = self.db.runs.find_one({"_id": row["run_id"]}, fields=["record"]) if row.get("run_id") else None
        if to_rec and (not run or not run.get("record")):
            return to_rec
        if to_rec:
            rec = self.records.read(*to_rec.split("/", 1))
            if rec and self.subject_of(rec):
                return to_rec
        return run["record"] if run else to_rec

    def message_from(self, row: dict) -> list[str]:
        """The records a message's words may come from: whose it is (``message_about``), and the one its work is about, which is another
        when it is sent to a subject."""
        run = self.db.runs.find_one({"_id": row["run_id"]}, fields=["record"]) if row.get("run_id") else None
        return list(dict.fromkeys(ref for ref in (self.message_about(row), (run or {}).get("record")) if ref))

    def _message_kept_by(self, member: dict, row: dict) -> str | None:
        """The record that keeps this message from the member, or None (``message_restricted``)."""
        if row.get("recipient") == f"member:{member.get('id')}":
            # addressed to them by name: a directive does not keep it from them, but a scope they are not in does
            return next((ref for ref in self.message_from(row) if visibility.kept_by_reach(self, member, ref)), None)
        if member.get("kind") == "service" and self.can(member, "sender", f"channel:{row['channel']}"):
            return None
        return next((ref for ref in self.message_from(row) if self.kept_from(member, ref, reaching=True)), None)

    def message_restricted(self, member: dict, row: dict) -> bool:
        """Whether a subject's directive (a lockbox), a scope or a limit keeps this message from the member: its words may come from a
        record that is withheld from them (``message_from``). A message quotes that record, so it is kept from whoever the record is kept
        from, wherever it is listed. Two are not kept out: whoever the message is addressed to by name (a role's message
        about such a file is split when queued, and those it is kept from get wording that says nothing), and the
        connector that carries it on a channel it was granted (it delivers the message to whom it is for; data
        classes still limit it)."""
        return self._message_kept_by(member, row) is not None

    def messages_there(self, member: dict, rows: list[dict], reach=None) -> list[dict]:
        """Those of the messages that are there for the member. One is not where a limit keeps from them the record it is about, the one it is
        to, the one the work that sent it is about, or another that its words may quote (:meth:`_message_records`): it is in no list then, and
        answers as one that isn't there.
        All are there for the connector that carries them (:meth:`message_restricted`), but those that are held."""
        reach = reach or self.reach(member)
        if not reach.limited_somewhere():
            return rows
        named = self._message_records(rows)
        carries: dict[str, bool] = {}

        def there(row: dict) -> bool:
            channel = row["channel"]
            if member.get("kind") == "service" and carries.setdefault(channel, self.can(member, "sender", f"channel:{channel}")):
                return row["status"] not in (HELD, DROPPED)
            return not any(visibility.not_there(reach, r) for r in named[row["id"]])
        return [r for r in rows if there(r)]

    def message_kept_note(self, row: dict, member: dict | None = None) -> str:
        """What is said in place of a message a directive keeps from the reader (``Information withheld at the
        client's request``)."""
        about = (self._message_kept_by(member, row) if member is not None else None) or self.message_about(row)
        if member is not None and visibility.kept_by_reach(self, member, about):
            return visibility.reach_note(self, member, about)
        return self.restrictions.note(self.restrictions.subject_of_ref(about) or about)

    def may_read_message(self, member: dict, row: dict) -> bool:
        """A message's words are read by a member who reads every data class they come from, and from whom no
        directive on the file it is about withholds it."""
        return not self.message_missing(member, row) and not self.message_restricted(member, row)

    def message_missing(self, member: dict, row: dict) -> list[str]:
        """The access classes a message's words come from that the member does not read, each in the space of the record its words are of:
        the one the work is about, and the one it is sent to where that record holds such words itself (its address, say)."""
        about, *work = self.message_from(row) or [None]
        rt = self.record_type_for_reading(about.split("/", 1)[0]) if work else None
        held = {rt.data_class, *(f["data_class"] for f in rt.classed_fields)} if rt else set()
        return sorted(c for c in self.message_classes_of(row)
                      if not all(self.reads_class(member, c, ref) for ref in ([about] if not work or c in held else []) + work))

    def _message(self, oid, member: dict | None = None) -> dict:
        """``member``: who asks for it; one that is not there for them (:meth:`messages_there`) is refused as one that isn't."""
        from .hub import NotFound
        try:
            row = self.db.outbox.get(int(oid))
        except (TypeError, ValueError):
            row = None
        if not row or member is not None and not self.messages_there(member, [row]):
            raise NotFound(f"there is no message {oid}")
        return row

    def _outbox_event(self, actor: dict, action: str, row: dict, cause: int | None = None, **data) -> int:
        return self.track.append(actor, action, f"outbox:{row['id']}", run_id=row.get("run_id"), cause=cause,
                                 data={"message": row["id"], "channel": row["channel"],
                                       "classes": self.message_classes_of(row), **data})

    # ------------------------------------------------------------------ grants
    def grant_channel(self, actor: dict, mid: str, channel: str, *, revoke: bool = False) -> None:
        """A member admin lets a service deliver on a channel (or stops it)."""
        from .hub import Invalid, member_ref
        self.require(actor, "member_admin", "organization:main", "grant delivery channels")
        target = self.member(mid)
        channel = str(channel or "").strip()
        if not channel or not channel.replace("-", "").replace("_", "").isalnum():
            raise Invalid("a channel is a name like fax or page: letters, digits, - and _")
        if target["kind"] != "service" and not revoke:
            raise Invalid("only a service delivers messages: a person marks one delivered by hand on the outbox page")
        t = [(f"channel:{channel}", "sender", member_ref(mid))]
        with self.db:
            (self.authz.delete if revoke else self.authz.write)(t)
            self.track.append(actor, "outbox.channel_revoked" if revoke else "outbox.channel_granted",
                              member_ref(mid), data={"channel": channel})

    def channels_of(self, member: dict) -> list[str]:
        known = set(self.db.outbox.distinct("channel"))
        known |= {o.split(":", 1)[1] for (o, _, _) in self.authz.read(relation="sender") if o.startswith("channel:")}
        known |= set(DEFAULTS) - {"default"}
        return sorted(c for c in known if self.can(member, "sender", f"channel:{c}"))

    # ------------------------------------------------------------------ the connector's API
    def outbox_pending(self, member: dict) -> list[dict]:
        """What this connector may deliver: queued messages on its channels, and the ones it has claimed. The body
        only of a message whose every data class it reads."""
        from .hub import Denied
        chans = self.channels_of(member)
        if not chans:
            raise Denied(f"{member['name']} delivers on no channel: a member admin grants a service its channels")
        rows = self.db.outbox.find({"channel": {"$in": chans},
                                    "$or": [{"status": "queued"}, {"status": "sending", "claimed_by": member["id"]}]},
                                   sort="id", limit=200)
        return [self._as_seen(member, r) for r in self.hold_limited(rows)]

    def _as_seen(self, member: dict, r: dict) -> dict:
        """The message as the connector may see it: one it may not read is listed without its words (subject line and body), and
        without whom it is to when that is a record it may not open."""
        readable = self.may_read_message(member, r)
        out = {k: r.get(k) for k in ("id", "at", "channel", "recipient", "subject", "status", "run_id", "claimed_by")}
        out["classes"] = self.message_classes_of(r)
        if readable:
            out["body"] = r["body"]
            if r.get("address"):
                out["address"] = r["address"]
            if r.get("files"):
                out["files"] = [{k: f.get(k) for k in ("blob", "name", "contentType", "size")} for f in r["files"]]
        else:
            out["body"] = out["subject"] = None
            if views_access.closed(self, member, [r.get("recipient")]):
                out["recipient"] = None
            out["withheld"] = self.message_missing(member, r)
            if self.message_restricted(member, r):  # its subject line may quote the file too
                out["subject"], out["restricted"] = self.message_kept_note(r, member), True
        return out

    def _require_channel(self, member: dict, row: dict, what: str) -> None:
        if not self.can(member, "sender", f"channel:{row['channel']}"):
            self.require(member, "sender", f"channel:{row['channel']}", what)

    def outbox_claim(self, member: dict, oid) -> dict:
        from .hub import Denied, Invalid, NotFound
        row = self._message(oid)
        self._require_channel(member, row, f"deliver {row['channel']} messages")
        if not self.may_read_message(member, row):
            missing = self.message_missing(member, row)
            self.track.append(member, "access.denied", f"outbox:{row['id']}",
                              data={"what": "claim a message it may not read", "classes": missing})
            raise Denied(f"{member['name']} may not deliver this message: it holds {', '.join(missing)} information "
                         f"it does not read")
        if row["status"] in (HELD, DROPPED) or row["status"] in OPEN and not self.hold_limited([row]):
            raise NotFound(f"there is no message {oid}")   # (a connector is told of none that is held)
        if row["status"] in OPEN:
            self._refuse_if_no_consent(member, row)
        with self.db:
            # compare-and-set: only one claimer finds it queued (or its lease run out)
            n = self.db.outbox.update(
                {"_id": row["id"], "$or": [{"status": "queued"}, self._stale()]},
                {"$set": {"status": "sending", "claimed_by": member["id"], "claimed_at": utcnow()}})
            if n != 1:
                raise Invalid(f"message {row['id']} is {row['status']}: it is not waiting to be sent")
            row = self._message(row["id"])
            self._outbox_event(member, "outbox.claimed", row)
        return self._as_seen(member, row)

    def _finish_claim(self, member: dict, oid, status: str, note: str, field: str) -> dict:
        from .hub import Invalid, NotFound
        row = self._message(oid)
        self._require_channel(member, row, f"deliver {row['channel']} messages")
        if row["status"] in (HELD, DROPPED):
            raise NotFound(f"there is no message {oid}")
        if row["status"] != "sending" or row.get("claimed_by") != member["id"]:
            raise Invalid(f"message {row['id']} is not being sent by {member['name']}: claim it first")
        with self.db:
            self.db.outbox.set(row["id"], {"status": status, "done_at": utcnow(), "done_by": member["id"],
                                           "note": note[:2000]})
            row = self._message(row["id"])
            seq = self._outbox_event(member, f"outbox.{status}", row, **({field: note[:2000]} if note else {}))
            if status == "sent":
                self._close_delivery_work(row, member, seq)
            elif self.hold_limited([row]):
                self._escalate_message(row, seq, why=f"the {row['channel']} connector could not deliver it")
        return self._as_seen(member, row)

    def outbox_sent(self, member: dict, oid, reference: str = "") -> dict:
        return self._finish_claim(member, oid, "sent", str(reference or ""), "reference")

    def outbox_failed(self, member: dict, oid, reason: str) -> dict:
        from .hub import Invalid
        if not str(reason or "").strip():
            raise Invalid("say why it could not be delivered")
        return self._finish_claim(member, oid, "failed", str(reason).strip(), "reason")

    # ------------------------------------------------------------------ people
    def may_deliver_by_hand(self, member: dict, row: dict) -> bool:
        return (member.get("kind") == "person" and member.get("status") == "active" and row["status"] in OPEN
                and self.may_read_message(member, row) and not self.messages_limited([row]))

    def outbox_delivered_by_hand(self, member: dict, oid, note: str) -> dict:
        """A person who reads the message delivered it themselves (phoned, faxed): it is marked delivered."""
        from .hub import Denied, Invalid
        row = self._message(oid, member)
        if member.get("kind") != "person":
            raise Denied("a message is marked delivered by hand by a person")
        if row["status"] == HELD:
            raise Invalid(f"message {row['id']} is held: {WHY_HELD}")
        if row["status"] not in OPEN:
            raise Invalid(f"message {row['id']} is already {row['status']}")
        if not self.may_read_message(member, row):
            self.track.append(member, "access.denied", f"outbox:{row['id']}",
                              data={"what": "mark delivered a message they may not read"})
            raise Denied(f"{member['name']} may not deliver this message: it holds information they do not read")
        note = str(note or "").strip()
        if not note:
            raise Invalid("say how it was delivered (who you reached, and when)")
        if not self.hold_limited([row]):
            raise Invalid(f"message {row['id']} is held: {WHY_HELD}")
        self._refuse_if_no_consent(member, row)
        with self.db:
            self.db.outbox.set(row["id"], {"status": "delivered", "done_at": utcnow(), "done_by": member["id"],
                                           "note": note[:2000]})
            row = self._message(row["id"])
            seq = self._outbox_event(member, "outbox.delivered", row, how="by hand", note=note[:2000])
            self._close_delivery_work(row, member, seq)
        return row

    def may_decide_held(self, member: dict, row: dict) -> bool:
        """Whether the member may send or drop a message that is held: a person who may open what it is about and reads it."""
        return (member.get("kind") == "person" and member.get("status") == "active" and row["status"] == HELD
                and self.may_read_message(member, row) and bool(self.messages_there(member, [row])))

    def outbox_send_held(self, member: dict, oid) -> dict:
        """A person sends a message that was held: it waits for its connector again, as one written now. Only once no limit holds for what it is
        about: nobody sends it against one."""
        from .hub import Invalid
        row = self._held_one(member, oid, "send")
        if self.messages_limited([row]):
            raise Invalid(f"message {row['id']} is still held: {WHY_HELD}")
        return self._decided(member, row, "outbox.released", status="queued", note="", again_at=utcnow(), escalated=0)

    def outbox_drop(self, member: dict, oid) -> dict:
        """A person says that a message that was held is not to go."""
        return self._decided(member, self._held_one(member, oid, "drop"), "outbox.dropped", status=DROPPED, done_at=utcnow(), done_by=member["id"])

    def _held_one(self, member: dict, oid, what: str) -> dict:
        from .hub import Denied, Invalid
        row = self._message(oid, member)
        if row["status"] != HELD:
            raise Invalid(f"message {row['id']} is not held")
        if not self.may_decide_held(member, row):
            self.track.append(member, "access.denied", f"outbox:{row['id']}", data={"what": f"{what} a message that is held"})
            raise Denied("a message that is held is sent or dropped by a person who may open what it is about, and reads what it says")
        return row

    def _decided(self, member: dict, row: dict, event: str, **now) -> dict:
        from .hub import Invalid
        with self.db:
            if self.db.outbox.update({"_id": row["id"], "status": HELD}, {"$set": now}) != 1:
                raise Invalid(f"message {row['id']} is not held")
            row = self._message(row["id"])
            self._outbox_event(member, event, row)
        return row

    # ------------------------------------------------------------------ escalation
    def _to_words(self, recipient: str) -> str | dict:
        """Whom a message is for, as a notice of it says (a piece of its words: ``nova/notices.py``)."""
        r = str(recipient or "")
        if r.startswith("role:"):
            rid = r.split(":", 1)[1]
            row = self.db.roles.get(rid)
            return "the " + (row["name"] if row else rid).lower()
        if r.startswith("member:"):
            return notices.who({"id": r.split(":", 1)[1]})
        if "/" in r:  # a record (a client): not named in a work title
            return notices.when(f"the {r.split('/', 1)[0].lower()}", "somebody", opens=[r])
        return r[:120]

    def _escalate_message(self, row: dict, cause: int, why: str) -> list[str]:
        """Tell the escalation role, and give a person the work of delivering it by hand (urgent channels, and every
        failure)."""
        if not row.get("run_id") or not self.db.runs.exists({"_id": row["run_id"]}):
            return []
        conf = self.channel_settings(row["channel"])
        run = self.engine.run(row["run_id"])
        failed = row["status"] == "failed"
        urgent = conf["urgent"] or failed
        prio = "urgent" if conf["urgent"] else "normal"
        to = self._to_words(row["recipient"])
        out = self.engine.alert(run, None, [f"{'Urgent: ' if conf['urgent'] else ''}{row['channel']} message #{row['id']} to ", to, f" was not delivered: {why}."],
                                role=conf.get("escalate_to") or self.organization.get("escalation_role"), cause=cause,
                                priority=prio, about=f"outbox:{row['id']}")
        if urgent:
            task = str(conf.get("task") or DEFAULTS["default"]["task"])
            title = [x for part in task.replace("{channel}", row["channel"]).split("{to}") for x in (to, part)][1:]
            out += self.engine.alert(run, None, [*title, f": {row['channel']} message #{row['id']} ({why}). Deliver it, then mark it delivered."],
                                     role=conf.get("deliver_role") or self.organization.get("escalation_role"),
                                     cause=cause, priority="urgent", about=f"outbox:{row['id']}")
        return out

    def _close_delivery_work(self, row: dict, actor: dict, cause: int, why: str = "") -> list[str]:
        """The notices about a message (late, failed, deliver it by hand) are done once it is delivered, or is not to be."""
        ids = [r["id"] for r in self.db.items.find({"kind": "notice", "status": {"$in": ["open", "claimed"]},
                                                    "output.about": f"outbox:{row['id']}"}, fields=["id"])]
        for iid in ids:
            self.db.items.set(iid, {"status": "done", "updated_at": utcnow()})
            self.track.append(actor, "notice.closed", f"item:{iid}", run_id=row.get("run_id"), cause=cause,
                              data={"why": why or f"message {row['id']} was delivered"})
        return ids

    def outbox_tick(self, now: datetime | None = None) -> list[int]:
        """Escalate every message still undelivered past its channel's deadline, once."""
        now = (now or clock.real()).astimezone(timezone.utc)
        late = []
        if limits.in_use(self):
            self.hold_limited(self.db.outbox.find({"status": {"$in": list(OPEN)}}))
        for row in self.db.outbox.find({"status": {"$in": ["queued", "sending"]}, "escalated": 0}):
            conf = self.channel_settings(row["channel"])
            if _parse(row.get("again_at") or row["at"]) + timedelta(minutes=conf["deadline_minutes"]) > now:
                continue
            with self.db:
                self.db.outbox.set(row["id"], {"escalated": 1})
                seq = self._outbox_event({"id": "clock", "kind": "automation", "name": "Nova"},
                                         "outbox.overdue", row, status=row["status"],
                                         deadline_minutes=conf["deadline_minutes"])
                self._escalate_message(row, seq, why=f"still {'queued' if row['status'] == 'queued' else 'not sent'} "
                                                     f"after {conf['deadline_minutes']} minutes")
            late.append(row["id"])
        return late
