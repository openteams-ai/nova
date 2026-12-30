"""What an action may ask of Nova while it runs (#770): the small set of calls behind the ``nova`` its ``run(input, nova)`` is given.

    nova.records.one("Task/task-12")                                      one record, or None
    nova.records.find("Task", {"status": "open"}, sort="due", limit=50)   those that match, written as a list's own filter is (nova/listing.py)
    nova.text("Report/report-3", "file")                                  the words of the file in that field, or None

A question goes over the pipe the action's process has (``nova/sandbox.py``), as data, and is answered here, on Nova's side: the action has no
connection to the database and never gets one. So sealing its process off further changes nothing for an action.

Each question is held to three things, and to the narrowest of them:

* the action's definition, which its approver signed: ``asks``, the record types it reads and which of their fields;
* the step that calls it, which the workflow's approver read: ``reads``, the types it may ask for there;
* whoever set it going (:func:`set_going_by`). A person's click, or an agent's: what they may read, asked again at each question, as a page
  asks it, and noted in the track as read by them. Nobody but the clock: what the step says, as any automation.

A record they may not open is answered as one that isn't there. What it read goes nowhere it could not have gone by hand: every record is
kept with the action's call (``OwnBlock.given``), and the engine holds what the action then writes to their limits and to the permission
specification they are under (``Engine._own_writes_kept``, ``_own_scope_kept``). What it said while it ran is kept only where those hold too.
"""

from __future__ import annotations

from contextlib import contextmanager

from . import acting, limits, listing, schema, visibility
from .actions import given_as
from .records import TooCostly
from .sandbox import Refused

MAX_ASKS = 200    # what one run may ask
MAX_FOUND = 200   # the records of one answer
MAX_MS = 5000     # of the database's time, for one search


class Unknown(Refused):
    """Who set the action going can't be told."""


def set_going_by(hub, cause: int | None) -> dict | None:
    """The event of the member whose act is behind the event ``cause``: the nearest one, followed back through what caused what, from a run into
    the one that started it too. None: nobody's (the clock's, or Nova's own). An event on the way that is not there, or not as Nova wrote it,
    leaves it unknown, and nothing is given then."""
    while cause:
        ev = hub.track.get(cause)
        if ev is None or not hub.track.authentic(ev):
            raise Unknown("Nova can't tell who set this going, so it is given no records")
        if ev["actor_kind"] != "automation":
            return ev
        cause = ev["cause"]
    return None


class Asks:
    """The answers for one call of an action. ``Asks(...)(what, given)`` is ``sandbox.run_code``'s ``answer``."""

    def __init__(self, hub, block, step, ref: str, actor: dict, cause: int | None):
        self.hub, self.block, self.a, self.step, self.ref = hub, block, block.action, step, ref
        self.actor, self.cause = actor, cause
        self.asked = 0
        self.given: list[str] = []   # the records it was given, besides the one it works on
        self.limits: set[str] = set()   # the limits on seeing them that held then
        self.apart = ""   # why nothing may be written from what it was given, when that is so whatever limits hold

    def __call__(self, what: str, given: dict):
        from .hub import HubError
        self.asked += 1
        if self.asked > MAX_ASKS:
            raise Refused(f"it asked more than {MAX_ASKS} things of Nova in one run")
        fn = CALLS.get(what)
        if fn is None:
            raise Refused("it asked for something Nova has no answer to")
        try:
            with self._reader() as member:
                return fn(self, member, **given)
        except HubError as exc:
            problems = [p for p in getattr(exc, "problems", None) or [] if p != str(exc)]
            raise Refused(": ".join([str(exc), *(["; ".join(problems)] if problems else [])])) from None
        except TooCostly:
            raise Refused("what it looked for takes too long to find: ask for less") from None

    @contextmanager
    def _reader(self):
        """Who is asked for: the member whose act set the action going (as the model holds them, when one acted for them), else the automation."""
        ev = set_going_by(self.hub, self.cause)
        if ev is None:
            yield self.actor
            return
        who = self.hub.member(ev["actor"])
        client = ((ev.get("data") or {}).get("client") or {}).get("name") if (ev.get("data") or {}).get("via") == "model" else None
        if client := client or acting.cause():
            with acting.acting_for(self.hub, who, client) as mine:
                yield mine
        else:
            with self.hub.reading_as(who):
                yield who

    # ------------------------------------------------------------------------------------------------ what it may read
    def _type(self, name) -> tuple:
        """The record type it asks for by ``name``, with the fields its definition names: refused unless the definition and the step both do."""
        hub, name = self.hub, str(name or "")
        rt = hub.record_type(name)
        named = next((t for t in self.a.asks if rt is not None and hub.is_a(name, t)), None)
        said = schema.mid_sentence(rt.plural) if rt is not None else repr(name)
        if named is None:
            raise Refused(f"it asks for {said}, which its definition does not name (asks)")
        if not any(hub.is_a(name, t) for t in self.step.reads):
            raise Refused(f"it asks for {said}, which the step that calls it does not name (reads)")
        return rt, self.a.asks[named]

    def _give(self, face: dict | None, fields: list[str]) -> dict | None:
        """A record as the action is given it: its address, key, type and state, and the fields its definition names, as the reader sees them. What
        it was given is remembered, for where its words may go."""
        if face is None or (visibility.withheld(face) or {}).get("whole"):
            return None
        hub, ref = self.hub, f"{face['resourceType']}/{face['id']}"
        rt = hub.record_type(face["resourceType"])
        if ref != self.ref and ref not in self.given:
            self.given.append(ref)
            self.limits |= limits.holding(hub, ref)
            self.block.given.append(ref)
            self.block.given_limits |= self.limits
            if hub.reach(None).follows(ref) != self.block.follows:
                self.apart = "that another permission specification holds for than the one it works on"
            if hub.restrictions.restricted(face):
                self.apart = "that is kept from somebody at the request of whom it is about"
            if hub.in_force_rows([face]):   # (being revised while a version of it is in use)
                self.apart = "whose draft its readers are not shown yet"
        return given_as(hub, rt, ref, face, fields)

    def kept(self) -> bool:
        """Whether what it was given may be read by whoever reads the record it works on: what it says may be kept there then."""
        return not self.apart and not limits.missing(self.hub, {*self.limits, *limits.holding(self.hub, *self.given)}, on=self.ref)

    # ------------------------------------------------------------------------------------------------ the calls
    def one(self, member: dict, ref=None) -> dict | None:
        t, _, rid = str(ref or "").partition("/")
        rt, fields = self._type(t)
        return self._give(self._read(member, rt, rid), fields)

    def _read(self, member: dict, rt, rid: str) -> dict | None:
        """The record as the member sees it; None: there is none, it was put aside, or it is closed to them."""
        from .hub import Denied, NotFound
        hub, ref = self.hub, f"{rt.id}/{rid}"
        if member.get("kind") != "automation":
            self._reads(member, rt)
            if not hub.may(member, "view", ref):
                return None
        rec = hub.records.read(rt.id, rid) if rid else None
        if rec is None or hub.is_gone(rec):
            return None
        if member.get("kind") == "automation":
            return hub.face_of(member, rec)
        try:
            return hub.read_record(member, ref)
        except (NotFound, Denied):
            return None

    def text(self, member: dict, ref=None, field=None) -> str | None:
        """The words of a file, as an agent and a search are given them (``Hub.file_words``: cut, and said to be, past ``filetext.MAX_TEXT``)."""
        t, _, rid = str(ref or "").partition("/")
        rt, fields = self._type(t)
        f = rt.field(str(field or ""))
        if f is None or f["name"] not in fields or f["type"] != "attachment":
            raise Refused(f"it asks for the file in {str(field)!r} of {schema.a_an(schema.mid_sentence(rt.label))}, which its definition does not name (asks)")
        face = self._read(member, rt, rid)
        if self._give(face, []) is None or not isinstance(held := schema.first(face, f["path"]), dict) or not held.get("blob"):
            return None
        if member.get("kind") == "automation":
            got = self.hub.db.get_file(held["blob"])   # (the record names it: ``face`` is what it says now)
        else:
            got = self.hub.read_file(member, f"{face['resourceType']}/{face['id']}", held["blob"])
        return self.hub.file_words(held["blob"], got[0], held.get("name") or "", held.get("contentType") or "") if got else None

    def _reads(self, member: dict, rt) -> None:
        if not self.hub.may_read(member, rt.id):
            raise Refused(f"{member.get('name') or 'who set it going'} may not read {schema.mid_sentence(rt.plural)}")

    def find(self, member: dict, type=None, where=None, sort=None, limit=50) -> list[dict]:
        rt, fields = self._type(type)
        if member.get("kind") != "automation":
            self._reads(member, rt)
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_FOUND:
            raise Refused(f"limit is how many records it wants, from 1 to {MAX_FOUND}")
        if where is not None and not isinstance(where, dict):
            raise Refused('what it looks for is written as {field: value}, as in {"status": "open"}')
        query = {listing.PREFIX + self._by(rt, fields, name): _filter(value) for name, value in (where or {}).items()}
        if sort:
            query["sort"] = ("-" if str(sort).startswith("-") else "") + self._by(rt, fields, str(sort).lstrip("-"))
        lst = listing.parse(self.hub, member, rt, query, strict=True)
        recs = self.hub.search_records(member, rt.id, limit=limit, match=lst.match, order=lst.order, max_ms=MAX_MS)
        self.hub.note_list(member, recs, how="action", what=rt.id)
        return [got for r in recs if (got := self._give(r, fields)) is not None]

    @staticmethod
    def _by(rt, fields: list[str], name: str) -> str:
        """A field it looks or sorts by: one its definition names, or the state, which it is always told."""
        lc = rt.lifecycle or {}
        if name in fields or (f := rt.field(name)) is not None and lc and f["path"] == lc.get("path"):
            return name
        raise Refused(f"it looks through {schema.mid_sentence(rt.plural)} by {name}, which its definition does not name (asks)")


CALLS = {"records.one": Asks.one, "records.find": Asks.find, "text": Asks.text}


def _filter(value) -> str:
    """A value to look for as a list's filter is written: one, or any of several, or None for an empty field."""
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ",".join(_filter(v) for v in value)
    return str(value)
