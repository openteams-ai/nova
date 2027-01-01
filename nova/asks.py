"""What an action may ask of Nova while it runs (#770): the small set of calls behind the ``nova`` its ``run(input, nova)`` is given.

    nova.records.one("Task/task-12")                                      one record, or None
    nova.records.find("Task", {"status": "open"}, sort="due", limit=50)   those that match, written as a list's own filter is (nova/listing.py);
                                                                        with ``whole=True``, None where more match than ``limit``
    nova.text("Report/report-3", "file")                                  the words of the file in that field, or None
    nova.change("Task/task-12", {"due": "2027-01-04"})                    a change of another record, or of the one it works on
    nova.keep({"page": 7})   nova.kept()                                  where it stopped, for the next time this step runs on this record
    nova.fetch("topics", start=100)                                       a page from a place its definition names (``nova/fetches.py``)
    nova.file("Report/report-3", "file")                                  {"name", "content_type", "size", "bytes"} of the file there, or None
    nova.limited(ref)                                                     whether a limit on who may see holds for a record it may read
    nova.active("lead")                                                   whether whom that member field of its record names can still take work
    nova.group("manager")                                                 [{"id", "name", "kind"}] of the people and agents in a group (``groups``)
    nova.later(5, "40 of 300 read")                                       not done: run this step again in 5 minutes (``goes_on``)
    nova.blocks("Report/report-3", "file")                                {"blocks": [{"text", "level"}], "cut"} of its words, or None
    nova.table("Report/report-3", "file", 1)                              the rows of its first table (Word) or sheet (Excel), or None
    nova.cells("Report/report-3", "file")                                 the cells a workbook names (``filetext.named_cells``), or None
    nova.pages("Report/report-3", "file")                                 how many pages the office editor lays it out on; None: not counted
    nova.fields("Report/report-3", "file")                                [{"key", "title", "state", "by"}] of its fields to fill in, or None
    nova.comments("Report/report-3", "file")                              [{"text", "author", "passage", "resolved", "reply"}] left in it, or None

A question goes over the pipe the action's process has (``nova/sandbox.py``), as data, and is answered here, on Nova's side: the action has no
connection to the database and never gets one. So sealing its process off further changes nothing for an action.

Each question is held to three things, and to the narrowest of them:

* the action's definition, which its approver signed: ``asks``, the record types it reads and which of their fields;
* the step that calls it, which the workflow's approver read: ``reads``, the types it may ask for there;
* whoever set it going (:func:`set_going_by`). A person's click, or an agent's: what they may read, asked again at each question, as a page
  asks it, and noted in the track as read by them. Nobody but the clock: what the step says, as any automation.

A file's bytes (``nova.file``) are given only as opening the file on its page would give them (``Hub.read_file``), of a field the definition names:
``reads`` for the record it works on, ``asks`` for another. A file is written as any value is, by ``nova.change`` or a record it makes, and a change
of one is refused too while somebody has that file open in an editor (``hooks.held_open``).

A record they may not open is answered as one that isn't there. What it read goes nowhere it could not have gone by hand: every record is
kept with the action's call (``OwnBlock.given``), and the engine holds what the action then writes to their limits and to the permission
specification they are under (``Engine._own_writes_kept``, ``_own_scope_kept``). What it said while it ran is kept only where those hold too.

A change is asked, never made, while it runs. It is checked at once (:meth:`Asks.change`): the definition and the step name the type, whoever set
it going may make it by hand as the record stands (``Hub.change_refusal``), and a refusal is told to the code in the words a person reads.
When the action has ended they are checked again and all made by Nova, with everything else it writes, or none of them
(:meth:`Asks.changes_to_make`, ``Engine._own_result``). It signs nothing, approves nothing and moves no record: there is no call for it, and the state is
a field no action sets.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from types import SimpleNamespace
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from . import agent_reads, acting, agent_writes, clock, decimals, fetches, filecomments, filetext, flows, hooks, internet, limits, listing, models, outside, permission_lines, schema, space_starts, visibility, web_access
from .actions import MAX_FILE_BYTES, MAX_FILES_BYTES, MAX_LATER, bytes_of, file_of, given_as, has_bytes, held_value, too_much_written, unchangeable
from .fields import coerce
from .records import TooCostly
from .sandbox import NEVER, Refused

MAX_ASKS = 200    # what one run may ask
MAX_FOUND = 200   # the records of one answer
MAX_MS = 5000     # of the database's time, for one search
MAX_CHANGED = 50  # the records one run may change
MAX_KEPT = 64 * 1024   # bytes of what it keeps for the next time
MAX_WORDS = 200   # characters of what it says of how far it is
MAX_COMMENTS = 500   # of one file
CSV_ROWS = 1000   # the rows of a CSV file one call gives
CSV_ANSWER = 600_000   # and the characters, so that an answer fits one message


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

    def __init__(self, hub, block, step, ref: str, actor: dict, cause: int | None, flow: str = "", run_id: str = ""):
        self.hub, self.block, self.a, self.step, self.ref = hub, block, block.action, step, ref
        self.run_id = run_id
        self.run: dict | None = None   # the run itself, where it runs in one: what ``agent_for`` finds the work in
        self.pure = False   # it stands between an agent's answer and what is written (``nova/through.py``)
        self.trying = False   # it is tried before it is proposed (``nova/replaced.py``): it reads, and no more
        self.saves = False   # it runs as a step of a run: what is open in an editor is saved before a file is read (``_saved_first``)
        self.saved: set[str] = set()   # the records whose open files were saved for this run of it
        self.fetched, self.waited = 0, 0.0   # how often it fetched, and the seconds it waited for the network
        self.outside = False   # it was given a record that holds what an action fetched
        self.actor, self.cause, self.flow = actor, cause, flow
        self.asked = 0
        self.took = False   # it was given something of a record, or told there is none (``given_nothing``)
        self.not_read: set[str] = set()   # the types it asked for that whoever it reads as may not read, for who is told why it stopped
        self.given: list[str] = []   # the records it was given, besides the one it works on
        self.read_for: dict[str, set[str]] = {}   # each record it was given, with the fields of it, for who is then given its answer
        self.limits: set[str] = set()   # the limits on seeing them that held then
        self.apart = ""   # why nothing may be written from what it was given, when that is so whatever limits hold
        self.elsewhere = False   # it was given a record that another permission specification holds for than the one it works on
        self.followed: dict[str, str] = {}   # the permission specification that held for each record when it was given it
        self.recalled: set[str] = set()   # the records it was given the last time, of which what it kept may say any field
        self.steered = False   # what it was given may hold an agent's answer, which could name what it asks for (``agent_writes.steered``)
        self.keeping: str | None = None   # what it would keep for the next time, as JSON
        self.going: tuple[int, str] | None = None   # it is not done: ``(minutes until it runs again, how far it is)``
        self.changes: dict[str, dict] = {}   # the changes it asked for, by record: {field name: (its value as the code could read it, the new one)}
        self.read, self.wrote = 0, 0   # the bytes of the files it was given, and of those it put in records
        self.tables: dict = {}   # the tables read, by ``(blob, n)``
        self.opened: dict = {}   # what was made of the files opened, by ``(blob, what)``

    def __call__(self, what: str, given: dict):
        from .hub import HubError
        self.asked += 1
        if what != "group" or self.asked > MAX_ASKS:   # (``group`` says itself whether it held anybody)
            self.took = True
        if self.asked > MAX_ASKS:
            raise Refused(f"it asked more than {MAX_ASKS} things of Nova in one run")
        fn = CALLS.get(what)
        if fn is None:
            raise Refused(NEVER % str(what)[:40])
        if self.trying and what not in SHOWING:
            raise Refused(f"a try reads, changes nothing and reaches nothing outside, so it is not given {what}")
        if what == "changes" and not isinstance(self, Shows):
            raise Refused("the open changes are only given to an action that shows them")
        if self.pure and what in CHANGING:
            raise Refused(f"between an agent's answer and a document it changes nothing and reaches nothing outside, so it is not given {what}")
        try:
            with self._reader() as member:
                return fn(self, member, **given)
        except HubError as exc:
            problems = [p for p in getattr(exc, "problems", None) or [] if p != str(exc)]
            raise Refused(": ".join([str(exc), *(["; ".join(problems)] if problems else [])])) from None
        except TooCostly:
            raise Refused("what it looked for takes too long to find: ask for less") from None

    def _who(self) -> tuple[dict | None, str | None]:
        """The member whose act set the action going (None: nobody's), and the model that acted for them, if one did."""
        ev = set_going_by(self.hub, self.cause)
        if ev is None:
            return None, None
        client = ((ev.get("data") or {}).get("client") or {}).get("name") if (ev.get("data") or {}).get("via") == "model" else None
        return self.hub.member(ev["actor"]), client or acting.cause()

    @contextmanager
    def _reader(self):
        """Who is asked for: the member whose act set the action going (as the model holds them, when one acted for them), else the automation."""
        who, client = self._who()
        if who is None or agent_writes.reads_as_workflow(self.step, who, client):
            yield self.actor
        elif client:
            with acting.acting_for(self.hub, who, client) as mine:
                yield mine
        else:
            with self.hub.reading_as(who):
                yield who

    def sees_space(self, ref: str) -> bool:
        """Whether ``ref`` is a space that is there for whoever set it going: before a new one takes its limits."""
        type_id, _, rid = ref.partition("/")
        rt = self.hub.record_type(type_id)
        if rt is None or type_id not in self.hub.space_types():
            return False
        try:
            with self._reader() as member:
                return self._read(member, rt, rid) is not None
        except Refused:
            return False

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
        self._not_named(ref, rt)
        if ref != self.ref and self._left_out(face, ref, fields):
            return None
        self.outside = self.outside or bool(((face.get("meta") or {}).get("kept") or {}).get("fetched"))
        self.read_for.setdefault(ref, set()).update(fields)
        self.followed.setdefault(ref, hub.reach(None).follows(ref))
        if ref != self.ref and ref not in self.given:
            self.given.append(ref)
            self.limits |= limits.holding(hub, ref)
            self.block.given.append(ref)
            self.block.given_limits |= self.limits
            types = [ref.partition("/")[0], self.ref.partition("/")[0]]
            if not permission_lines.alike(hub, hub.reach(None).follows(ref), self.block.follows, types):
                self.elsewhere = True
            if hub.restrictions.restricted(face):
                self.apart = "that is kept from somebody at the request of whom it is about"
            if hub.in_force_rows([face]):   # (being revised while a version of it is in use)
                self.apart = "whose draft its readers are not shown yet"
        return given_as(hub, rt, ref, face, fields)

    def _left_out(self, face: dict, ref: str, fields: list[str]) -> bool:
        """Whether it is left without this record, as its ask says (``leaves_out``): one whose words could not be written on the record it
        works on, so that being given it would have every write there refused (``Engine._own_writes_kept``). It is as if there were none:
        nothing of it is remembered, counted or said."""
        if not any(self.hub.is_a(face["resourceType"], t) for t in self.a.leaves_out):
            return False
        return self._kept_from_here(face, ref, fields)

    def _kept_from_here(self, face: dict, ref: str, fields: list[str]) -> bool:
        """Whether what this record says (``fields``; none: that it is there) may not be written on the record the action works on."""
        hub = self.hub
        if not self.ref or ref == self.ref:
            return False
        if hub.restrictions.restricted(face) or hub.in_force_rows([face]):
            return True
        holding, follows = limits.holding(hub, ref), hub.reach(None).follows(ref)
        types = [face["resourceType"], self.ref.partition("/")[0]]
        if not limits.missing(hub, holding, on=self.ref) and permission_lines.alike(hub, follows, self.block.follows, types) \
                and not flows.closer(hub, hub.record_type(types[0]), fields, hub.record_type(types[1])):
            return False
        then = {**({self.ref: self.block.follows} if self.block.follows else {}), ref: follows}
        return not flows.lets(hub, {ref: set(fields)}, self.ref, held=holding, then=then)

    def _not_named(self, ref: str, rt) -> None:
        """As the workflow, after an agent's answer reached the action: only the record it works on, those it belongs to and those belonging to
        it. Any other might be one the answer named."""
        if self.steered and getattr(self.step, "as_workflow", False) and ref != self.ref and not agent_writes.related(self.hub, ref, self.ref):
            raise Refused(f"it asks for {schema.a_an(schema.mid_sentence(rt.label))} that an agent's answer may have named: as the workflow it is "
                          f"given only the record it works on, those that record belongs to and those belonging to it")

    def kept(self) -> bool:
        """Whether what it was given may be read by whoever reads the record it works on: what it says may be kept there then."""
        if not self.ref:   # (its run has no record yet: anybody's words may be kept from somebody)
            return not (self.apart or self.elsewhere or self.limits or self.block.beyond or self.block.given_limits
                        or limits.holding(self.hub, *self.given))
        under = limits.missing(self.hub, {*self.limits, *limits.holding(self.hub, *self.given)}, on=self.ref)
        if self.apart or not (under or self.elsewhere or self.block.beyond):
            return not self.apart
        sources = {ref: None if ref in self.recalled else names for ref, names in self.read_for.items()}
        if self.ref:
            sources[self.ref] = {*sources.get(self.ref, ()), *self.a.reads}
        return flows.lets(self.hub, sources, self.ref, **self.block.when_read(self.ref))

    def given_nothing(self) -> bool:
        """Whether the run has no record yet and this was given nothing of any: it asked for nothing (an ask of records that answered
        none says there are none; a group that holds nobody gave nobody), and its parameters take nothing from a step's answer or the
        start's form. Its own words of why it refuses can then say nothing of a record: only what its code and the organization's
        settings hold."""
        return not (self.ref or self.took or self.block.given or self.block.quoted or self.block.from_run)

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
        rec = hub.records.read(rt.id, rid) if rid else None
        if rec is None or hub.is_gone(rec) or self.a.within and not self._in_own_space(rec):
            return None
        if member.get("kind") == "automation":
            return hub.face_of(member, rec)
        try:
            return hub.read_record(member, ref)
        except (NotFound, Denied):
            return None

    def _own_space(self) -> str | None:
        """The space the work is in, at any depth: that of the record it works on, or, while the run has none, the one the run was set in.
        None: in no space, and then an action that is given only its own space's records is given none."""
        if "/" in self.ref and (rec := self.hub.records.read(*self.ref.split("/", 1))) is not None:
            return space_starts.space_of(self.hub, rec)
        return (self.hub.db.runs.get(self.run_id) or {}).get("space") if self.run_id else None

    def _in_own_space(self, rec: dict) -> bool:
        own = self._own_space()
        return own is not None and space_starts.space_of(self.hub, rec) == own

    def text(self, member: dict, ref=None, field=None) -> str | None:
        """The words of a file, as an agent and a search are given them (``Hub.file_words``: cut, and said to be, past ``filetext.MAX_TEXT``)."""
        return self._words(member, ref, field, filetext.text_of)

    def blocks(self, member: dict, ref=None, field=None) -> dict | None:
        """A file's words in their order, each with its heading level: ``{"blocks": [{"text", "level"}], "cut"}``, or None where
        :meth:`text` gives None, whose words and rules these are (cut at ``filetext.MAX_TEXT`` characters in all)."""
        if not (got := self._words(member, ref, field, filetext.blocks_of)):
            return None
        out, room = [], filetext.MAX_TEXT
        for b in got["blocks"]:
            if len(b["text"]) > room:
                return {"blocks": out, "cut": True}
            room -= len(b["text"])
            out.append({"text": b["text"], "level": b.get("level") or 0})
        return {"blocks": out, "cut": bool(got.get("cut"))}

    def _words(self, member: dict, ref, field, read):
        t, _, rid = str(ref or "").partition("/")
        rt, fields = self._type(t)
        f = rt.field(str(field or ""))
        if f is None or f["name"] not in fields or f["type"] != "attachment":
            raise Refused(f"it asks for the file in {str(field)!r} of {schema.a_an(schema.mid_sentence(rt.label))}, which its definition does not name (asks)")
        face = self._read(member, rt, rid)
        if self._give(face, [f["name"]]) is None or not isinstance(held := schema.first(face, f["path"]), dict) or not held.get("blob"):
            return None
        at = f"{face['resourceType']}/{face['id']}"
        if not (got := self._saved_first(member, at, f, face)):
            return None
        face, held = got
        part = self._part(member, at, held)
        if member.get("kind") == "automation":
            got = self.hub.db.get_file(held["blob"])   # (the record names it: ``face`` is what it says now)
        else:   # (``within``: asked as ever who may open it; for a part, what is made of the bytes here is the part)
            got = self.hub.read_file(member, at, held["blob"], within=part is not None)
        return agent_reads.words(self.hub, part, held["blob"], got[0], held.get("name") or "", held.get("contentType") or "", read) if got else None

    def file(self, member: dict, ref=None, field=None) -> dict | None:
        """The bytes of the file in a field, as whoever set it going would get them opening it on the record's page."""
        if (got := self._file(member, ref, field)) is None:
            return None
        held, data = got
        return {"name": held.get("name") or "", "content_type": held.get("contentType") or "", "size": len(data), "bytes": data}

    def table(self, member: dict, ref=None, field=None, n=1, start=0, count=None) -> list[list[str]] | None:
        """The rows of the ``n``-th table of a Word file, or of the ``n``-th sheet of an Excel one (from 1), of a file it may be given (``file``),
        or the rows of a CSV file (its one table). From row ``start`` (from 0), ``count`` of them: for a CSV file at most :data:`CSV_ROWS`, and
        fewer where they would not fit one answer, so the code reads on from where it got to until none come back. The file is read once a
        run, by Nova, and its bytes counted once."""
        if not isinstance(n, int) or isinstance(n, bool) or n < 1:
            raise Refused("n is which table or sheet it wants, from 1")
        if not isinstance(start, int) or isinstance(start, bool) or start < 0:
            raise Refused("start is the row it wants the first of, from 0")
        if count is not None and (not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= CSV_ROWS):
            raise Refused(f"count is how many rows it wants, from 1 to {CSV_ROWS}")
        if (got := self._file(member, ref, field, self.tables, rows=True)) is None:
            return None
        held, data = got
        name = held.get("name") or ""
        csv = filetext.extension(name) == "csv" or str(held.get("contentType") or "").partition(";")[0] == filetext.CSV
        part = self._part(member, str(ref), held)
        if part is not None and filetext.extension(name) not in filetext.XLSX:   # only a workbook is given in part
            raise Refused(agent_reads.NOT_WHOLE)
        if (key := (held["blob"], 1 if csv else n)) not in self.tables:
            if data is None:   # (another sheet of a file read before)
                data = self.hub.db.get_file(held["blob"])[0]
            try:
                if part is None:
                    self.tables[key] = filetext.csv_table(data) if csv else filetext.table_of(data, name, n)
                else:
                    sheets = filetext.numbered_sheets(data)
                    self.tables[key] = [cells for _, cells in part.rows(*sheets[n - 1])[0]] if n <= len(sheets) else None
            except ValueError as exc:
                raise Refused(str(exc)) from None
        rows = self.tables[key]
        if not csv:
            return rows if rows is None else rows[start:None if count is None else start + count]
        if n != 1:
            return None
        out, size = [], 0
        for row in rows[start:start + (count or CSV_ROWS)]:
            size += sum(len(cell) + 8 for cell in row)
            if size > CSV_ANSWER:
                if not out:
                    raise Refused("one row of the file is more than can be given at once")
                break
            out.append(row)
        return out

    def cells(self, member: dict, ref=None, field=None) -> dict | None:
        """The named cells of a workbook it may be given (``file``)."""
        return self._made(member, ref, field, "cells", lambda data, name: filetext.named_cells(data))

    def pages(self, member: dict, ref=None, field=None) -> int | None:
        """How many pages the file comes to, as whatever edits office files here lays it out. None where nothing does, or it cannot:
        never a guess."""
        return self._made(member, ref, field, "pages", lambda data, name: hooks.pages_of(self.hub, data, name))

    def fields(self, member: dict, ref=None, field=None) -> list[dict] | None:
        """The fields to fill in of a Word document, workbook or presentation, as the module that keeps documents reads them, each with
        who it says answers it (``by``: "person", "agent", or "" where nothing says), of the record that holds the file."""
        got = self._made(member, ref, field, "fields", lambda data, name: hooks.fields_of(self.hub, data, filetext.extension(name)))
        if not got:
            return got
        by = hooks.answered_by(self.hub, str(ref), [f["key"] for f in got])
        return [{**f, "by": by.get(f["key"], "")} for f in got]

    def changes(self, member: dict) -> list[dict]:
        """The tracked changes still open in the files of the record it is shown on and of what that record holds (a package's documents),
        counted by file's record and author: ``[{"ref", "own", "by", "agent", "count"}]``, ``own`` for the record itself, ``agent`` for an author who goes by the name of an agent
        here. Of the records the person may open, each at the revision they are shown, and of the fields they may read: nothing of the rest,
        not even that there is more. A person only: nobody else is given words of a file this way. Only for an action that shows (``Shows``)."""
        hub = self.hub
        if not self.a.asks_changes():
            raise Refused("it asks for the open changes by a call its approver was not told of: write it as nova.changes()")
        if member.get("kind") != "person" or "/" not in self.ref:
            return []
        return hooks.open_changes(hub, member, self.ref)

    def comments(self, member: dict, ref=None, field=None) -> list[dict] | None:
        """The comments left in a Word document, workbook, presentation or OpenDocument text it may be given (``file``), in the file's
        order; ``resolved`` is the thread's. None where there is no file, or it is of a kind whose comments Nova does not read."""
        return self._made(member, ref, field, "comments", _comments)

    def _made(self, member: dict, ref, field, what: str, make):
        """``make(bytes, file name)`` of a file it may be given, asked of whoever set it going every time and worked out once a run."""
        if (got := self._file(member, ref, field, self.opened)) is None:
            return None
        held, data = got
        if (key := (held["blob"], what)) not in self.opened:
            if data is None:   # (something else was made of it before)
                data = self.hub.db.get_file(held["blob"])[0]
            self.opened[key] = make(data, held.get("name") or "")
        return self.opened[key]

    def _file(self, member: dict, ref, field, had: dict = {}, rows: bool = False) -> tuple[dict, bytes | None] | None:
        """``(what the record says of it, its bytes)`` of the file in a field, counted against what one run reads. ``had``: the tables read
        already, by ``(blob, n)``: for a file there, everything is asked again and no bytes are read."""
        hub, name = self.hub, str(field or "")
        t, _, rid = str(ref or "").partition("/")
        if str(ref) == self.ref and name in self.a.reads:
            rt = hub.record_type(t)
        else:
            rt, fields = self._type(t)
            if name not in fields:
                raise Refused(f"it asks for the file in {name!r} of {schema.a_an(schema.mid_sentence(rt.label))}, which its definition does not name (asks)")
        f = rt.field(name)
        if f is None or f["type"] != "attachment":
            raise Refused(f"{name!r} of {schema.a_an(schema.mid_sentence(rt.label))} holds no file")
        face = self._read(member, rt, rid)
        if self._give(face, [name]) is None or not isinstance(held := schema.first(face, f["path"]), dict) or not held.get("blob"):
            return None
        at = f"{face['resourceType']}/{face['id']}"
        if not (got := self._saved_first(member, at, f, face)):
            return None
        face, held = got
        part = self._part(member, at, held) if rows else None
        if not rows:
            self._whole_for_doer(at, held)
        if any(blob == held["blob"] for blob, _ in had):
            return held, None
        size = (hub.db.file_meta(held["blob"]) or {}).get("size") or 0
        if size > MAX_FILE_BYTES:
            raise Refused(f"the file in {f['label']} is over {MAX_FILE_BYTES // 2**20} MB, which an action is not given")
        if self.read + size > MAX_FILES_BYTES:
            raise Refused(f"an action is given at most {MAX_FILES_BYTES // 2**20} MB of files in one run")
        if member.get("kind") == "automation":
            got = hub.db.get_file(held["blob"])   # (the record names it: ``face`` is what it says now)
        else:
            got = hub.read_file(member, at, held["blob"], within=part is not None)
        if not got:
            return None
        self.read += len(got[0])
        return held, got[0]

    def _saved_first(self, member: dict, at: str, f: dict, face: dict) -> tuple[dict, dict] | None:
        """``(the record, what it says of the file)`` once what people are typing in it is saved, as a version of theirs: at a step
        of a run only, never inside a transaction (a click's), and only for a file whoever set it going may read. An editor that
        cannot save leaves the file as it was last saved. None: after the save there is no such file for them."""
        hub, held = self.hub, schema.first(face, f["path"])
        if not self.saves or at in self.saved or hub.db.in_transaction():
            return face, held
        if member.get("kind") != "automation" and not hub.may_read_file(member, at, held["blob"]):
            return face, held   # (the read that follows refuses it)
        self.saved.add(at)
        hooks.save_open(hub, at)
        t, _, rid = at.partition("/")
        face = self._read(member, hub.record_type(t), rid)
        if face is None or not isinstance(held := schema.first(face, f["path"]), dict) or not held.get("blob"):
            return None
        return face, held

    def _whole_for_doer(self, ref: str, held: dict) -> None:
        """Refused where it is worked out for an agent (``Shows.doer``, read as the workflow) that is given the file only in part."""
        if (doer := getattr(self, "doer", None)) is not None and agent_reads.of(self.hub, doer, ref, held) is not None:
            raise Refused(agent_reads.NOT_WHOLE)

    def _part(self, member: dict, ref: str, held: dict):
        """What the agent it is for (``Shows.doer``, where it reads as the workflow, else ``member``) is given of the file, asked for its words or
        rows: None, all of it. A part said by the organization's own actions alone is what it is given here, as on every other road; refused where
        a module has a say, or none of it is given."""
        reader = getattr(self, "doer", None) or member
        part = agent_reads.of(self.hub, reader, ref, held)
        if part is not None and (part.nothing or not part.own or not self.hub.may_read_file(reader, ref, held["blob"])):
            raise Refused(agent_reads.NOT_WHOLE)
        return part

    def _reads(self, member: dict, rt) -> None:
        if not self.hub.may_read(member, rt.id):
            self.not_read.add(rt.id)
            raise Refused(f"{member.get('name') or 'who set it going'} may not read {schema.mid_sentence(rt.plural)}")

    def find(self, member: dict, type=None, where=None, sort=None, limit=50, whole=False) -> list[dict] | None:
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
        match = lst.match
        if self.a.within:   # (asked of the database, so that other spaces' records take none of the places)
            own = self._own_space()
            there = {"$in": ["$scope", self.hub.reach(None).under(own) if own else []]}
            match = {"$and": [match, there]} if match else there
        # where some may be left out, more are looked through, so that a shorter list says nothing of how many were
        leaves = any(self.hub.is_a(rt.id, t) for t in self.a.leaves_out)
        look = MAX_FOUND + 1 if leaves else limit + 1 if whole is True else limit
        recs = self.hub.search_records(member, rt.id, limit=look, match=match, order=lst.order, max_ms=MAX_MS)
        if leaves:
            if whole is True and len(recs) > MAX_FOUND:
                return None
            recs = [r for r in recs if f"{rt.id}/{r['id']}" == self.ref or not self._left_out(r, f"{rt.id}/{r['id']}", fields)]
        if whole is True and len(recs) > limit:   # cut: it is told so, and given none of them
            return None
        recs = recs[:limit]
        if self.a.within:
            recs = [r for r in recs if (full := self.hub.records.read(r["resourceType"], r["id"])) is not None and self._in_own_space(full)]
        self.hub.note_list(member, recs, how="action", what=rt.id)
        return [got for r in recs if (got := self._give(r, fields)) is not None]

    @staticmethod
    def _by(rt, fields: list[str], name: str) -> str:
        """A field it looks or sorts by: one its definition names, or the state, which it is always told."""
        lc = rt.lifecycle or {}
        if name in fields or (f := rt.field(name)) is not None and lc and f["path"] == lc.get("path"):
            return name
        raise Refused(f"it looks through {schema.mid_sentence(rt.plural)} by {name}, which its definition does not name (asks)")

    # ------------------------------------------------------------------------------------------------ what it may change
    def change(self, member: dict, ref=None, values=None) -> None:
        t, _, rid = str(ref or "").partition("/")
        hub, rt = self.hub, self.hub.record_type(t)
        named = next((x for x in self.a.change if rt is not None and hub.is_a(t, x)), None)
        said = schema.mid_sentence(rt.plural) if rt is not None else repr(t)
        if named is None:
            raise Refused(f"it would change {said}, which its definition does not name (writes.change)")
        if not any(hub.is_a(t, x) for x in self.step.writes):
            raise Refused(f"it would change {said}, which the step that calls it does not name (writes)")
        if not isinstance(values, dict) or not values:
            raise Refused('a change is written as {field: value}, as in {"due": "2027-01-04"}')
        for name in values:
            if name not in self.a.change[named]:
                raise Refused(f"it would change {name} of {schema.a_an(schema.mid_sentence(rt.label))}, which its definition does not name (writes.change)")
        if member.get("kind") == "automation":
            self._not_named(f"{rt.id}/{rid}", rt)
        if self._read(member, rt, rid) is None:
            raise Refused(f"there is no {rt.id}/{rid} it may change")
        ref, rec = f"{rt.id}/{rid}", hub.records.read(rt.id, rid)
        if ref not in self.changes and len(self.changes) >= MAX_CHANGED:
            raise Refused(f"an action changes at most {MAX_CHANGED} records in one run")
        try:
            new = {name: held_value(rt.field(name), value) for name, value in values.items()}
        except ValueError as exc:
            raise Refused(f"it would change {exc}") from None
        size = sum(len(v["bytes"]) for v in new.values() if isinstance(v, dict) and "bytes" in v)
        if why := too_much_written(self.wrote + size):
            raise Refused(why)
        self._may_change(member, rt, ref, rec, new)
        self.wrote += size
        was = self.changes.setdefault(ref, {})
        for name, value in new.items():
            was[name] = (was[name][0] if name in was else schema.first(rec, rt.field(name)["path"]), value)

    def _may_change(self, member: dict, rt, ref: str, rec: dict, new: dict) -> None:
        kept, after = unchangeable(self.hub, rt), rec
        for name, value in new.items():
            if name in kept:
                raise Refused(f"it may not change {name} of {schema.a_an(schema.mid_sentence(rt.label))}: {kept[name]}")
            after = schema.put(after, rt.field(name)["path"], file_of(value) if rt.field(name)["type"] == "attachment" else value)
        if why := self.hub.change_refusal(member, rt, ref, rec, after, new):
            raise Refused(why)
        for name in new:
            f = rt.field(name)
            if f["type"] == "attachment" and isinstance(held := schema.first(rec, f["path"]), dict) and hooks.held_open(self.hub, ref, name, held.get("blob") or ""):
                raise Refused(f"the file in {f['label']} of {schema.a_an(schema.mid_sentence(rt.label))} is open in the editor: it is not replaced while "
                              f"somebody has it open. Run this again once it is closed")

    def changes_to_make(self):
        """Each change it asked for, checked again now that they are made: ``(ref, its type, {field: value})``. Raises ``Refused``, or ValueError where
        somebody changed one of them since."""
        for ref, asked in self.changes.items():
            rt, rec = self.hub.record_type(ref.partition("/")[0]), self.hub.records.read(*ref.split("/", 1))
            new = {name: value for name, (_, value) in asked.items()}
            with self._reader() as member:
                if rec is None or self._read(member, rt, rec["id"]) is None:
                    raise Refused(f"there is no {ref} it may change")
                if moved := [name for name, (was, _) in asked.items() if schema.first(rec, rt.field(name)["path"]) != was]:
                    raise ValueError(f"{', '.join(moved)} of {schema.a_an(schema.mid_sentence(rt.label))} changed while the action ran: run it again")
                self._may_change(member, rt, ref, rec, new)
            yield ref, rt, new

    # ------------------------------------------------------------------------------------------------ what it may fetch
    def fetch(self, member: dict, id=None, values=None) -> dict:
        """A GET from a place the definition names, approved by the organization: the same for a click and for an automation."""
        hub = self.hub
        place = next((p for p in self.a.fetches if p["id"] == id), None)
        if place is None:
            raise Refused(f"it fetches {str(id)[:48]!r}, which its definition does not name (fetches)")
        address = fetches.address(place, values or {}, coerce(self.a.settings, {}))
        send = fetches.sent(place, values or {}, coerce(self.a.settings, {})) if place.get("send") else None
        if not web_access.server_allows():   # the server's own key, over whatever was approved
            raise Refused(f"this server does not reach the internet ({web_access.ENV} is not 1): {place['id']} is not fetched")
        if not hub.action_runs(self.a.id):
            raise Refused(f"{self.a.title} is not an approved action any more: it fetches nothing")
        if not hub.place_approved(self.a.id, place):
            raise Refused(f"{place['id']} of {self.a.title} waits for the organization's approval: a policy owner proposes and approves it on "
                          f"Settings, Where data goes, under What actions ask to fetch ({place['address']})")
        if self.fetched >= fetches.MAX_FETCHES:
            raise Refused(f"an action fetches at most {fetches.MAX_FETCHES} times in one run")
        self.fetched += 1
        began, got, failed = fetches._clock(), None, ""
        try:
            fetches.turn(internet._split(address)[1])
            if (left := fetches.WAIT - self.waited - (fetches._clock() - began)) <= 0:
                raise Refused(f"it waited {fetches.WAIT:g} seconds for the network in one run, and fetches no more")
            got = self._submit(address, send, fetches.most(place)) if send else internet.fetch(address, {}, https_only=True, same_host=True, raw=True,
                                                                          max_bytes=fetches.most(place), timeout=min(fetches.EACH, left))
        except (internet.InternetError, outside.Blocked, outside.Failed) as exc:
            failed = type(exc).__name__
            raise Refused(f"{place['id']} was not fetched: {exc}") from None
        finally:
            self.waited += fetches._clock() - began
            if got is not None or failed:   # what was asked for and how it went, never what came back
                data = {"action": self.a.key, "version": self.block.version, "place": place["id"], "address": address, **({"sent": send} if send else {}),
                        "status": got["status"] if got else None, "size": got["size"] if got else 0, **({"error": failed} if failed else {})}
                # it was asked for whether or not the step is kept, so the event stays when the step is undone
                hub.db.surviving(lambda: hub.track.append(self.actor, "action.fetched", self.ref, run_id=self.run_id, cause=self.cause, data=data))
        return {k: got[k] for k in ("status", "content_type", "text", "truncated", "wait_until") if k in got}

    @staticmethod
    def _submit(address: str, send: dict, most: int) -> dict:
        """The form on the page at ``address``, sent: answered as a fetch is."""
        parts = urlsplit(address)
        service = outside.Service(f"{parts.scheme}://{parts.netloc}", public=True, forms=(parts.path,))
        got = {"status": 200, "content_type": "", "text": "", "truncated": False, "size": 0}
        try:
            status, headers, raw = service.submit_form(parts.path, fields=send, max_bytes=most)
        except outside.RateLimited as exc:
            return {**got, "status": 429, "wait_until": clock.stamp(exc.until, ZoneInfo("UTC"))}
        except outside.Refused as exc:
            return {**got, "status": exc.status}
        return {**got, "status": status, "content_type": headers.get("content-type", "").split(";")[0].strip().lower(),
                "text": raw.decode("utf-8-sig", "replace"), "size": len(raw)}

    # ------------------------------------------------------------------------------------------------ where it stopped
    def _place(self) -> str:
        """What it keeps is for the same action in the same step on the same record, set going by the same member (or the clock) in the same way:
        nobody is handed what somebody else's run was given."""
        who, client = self._who()
        return "|".join([self.a.id, self.flow, self.step.id, self.ref, (who or {}).get("id") or "", client or ""])

    def recall(self, member: dict):
        """What it kept the last time, or None. It may say what records said that it was given then, so when one of them is closed to whoever set
        it going now, or gone, it has nothing: and what holds for where those words may go holds again."""
        row = self.hub.db.action_kept.get(self._place())
        for ref in (row or {}).get("given") or ():
            rt = self.hub.record_type(ref.partition("/")[0])
            try:
                face = self._read(member, rt, ref.partition("/")[2]) if rt is not None else None
            except Refused:
                face = None
            if self._give(face, []) is None:
                return None
            self.recalled.add(ref)
        return json.loads(row["value"]) if row else None

    def keep(self, member: dict, value=None) -> None:
        if has_bytes(value):
            raise Refused("it keeps a file's bytes for the next time, which is not kept: keep where the file is")
        text = json.dumps(value, default=decimals.jsonable)
        if len(text) > MAX_KEPT:
            raise Refused(f"what it keeps for the next time is at most {MAX_KEPT // 1024} KiB")
        self.keeping = text

    def limited(self, member: dict, ref=None) -> bool:
        """Whether a limit on who may see holds for the record: asked of one whoever set it going may read, of a type the definition names,
        which is what its page says to them."""
        t, _, rid = str(ref or "").partition("/")
        rt, _fields = self._type(t)
        if self._read(member, rt, rid) is None:
            raise Refused(f"there is no {ref} for whoever set it going")
        return bool(limits.holding(self.hub, str(ref)))

    def agent_for(self, member: dict, work=None) -> dict:
        """Whether an agent here can do a work of the workflow this runs in: ``{"web": this server lets an agent read the web, "agent":
        some active agent here could take the work, "search": one of those could both search and read a page there, "room": the
        characters its prompt for that work still holds, or None}``. Never who, how many agents, which model or why not; it gives nobody
        work."""
        if work not in self.a.asks_agents:
            raise Refused(f"it asks whether an agent can do {str(work)[:48]!r}, which its definition does not name (asks_agents)")
        run = self.run
        wf = self.hub.workflow_of(run)[0] if run else None
        step = wf.step(str(work)) if wf else None
        if step is None:
            raise Refused(f"the workflow it runs in has no work {str(work)[:48]!r}")
        able = self.hub.engine.agents_that_could(step, wf)
        return {"web": web_access.server_allows(), "agent": bool(able),
                "search": any({"web_search", "web_fetch"} <= {t["name"] for t in web_access.step_tools(self.hub, m, step)} for m in able), "room": self._room(run, step, able)}

    def _room(self, run: dict, step, able: list[dict]) -> int | None:
        """The characters a step's prompt can still hold beside what Nova itself puts in it (and the frame round this action's
        ``outside`` words): by the model of the agent it is worked out for, else the smallest of those that could take the work.
        None where no agent could (a person does it): there is no model to measure."""
        doer = getattr(self, "doer", None) or self.actor
        agents = [doer] if (doer or {}).get("kind") == "agent" else able
        if not agents:
            return None
        skill = self.hub.engine.skill_of(run, step)
        used = (len(models.SYSTEM) + len(skill.instructions if skill else "") + len(step.instructions or "")
                + sum(len(str(f.get("help") or "")) for f in step.fields or [])
                + (len(web_access.framed(self.a.outside, "")) if self.a.outside else 0))
        return min(self.hub.models.text_room(self.hub.models.spec_of(m), used) for m in agents)

    def shown(self, member: dict, work=None) -> dict:
        """The documents the agent working ``work`` (a work of the workflow this runs in) was shown a passage of, as Nova keeps it
        (``Engine.sources_shown``): ``{"keys": [...], "others": n}``, the keys of those the one it runs for may open and whose key could
        be written on the record it works on; the others are only counted. No word of any of them is given."""
        from .hub import Denied, NotFound
        hub = self.hub
        if work not in self.a.asks_shown:
            raise Refused(f"it asks what was shown at {str(work)[:48]!r}, which its definition does not name (asks_shown)")
        run = self.run or (hub.engine.run(self.run_id) if self.run_id else None)
        if not run or hub.workflow_of(run)[0].step(str(work)) is None:
            raise Refused(f"the workflow it runs in has no work {str(work)[:48]!r}")
        keys, others = [], 0
        for d in hub.engine.sources_shown(run, str(work)):
            ref = str(d.get("ref") or "")
            t, _, rid = ref.partition("/")
            rt = hub.record_type(t)
            try:
                face = self._read(member, rt, rid) if rt and rid else None
            except (Refused, Denied, NotFound):
                face = None
            if face is None or (visibility.withheld(face) or {}).get("whole") or self._kept_from_here(face, ref, []):
                others += 1
            else:
                keys.append(str(d.get("key") or "") or hub.key_of(ref) or ref)
        return {"keys": keys, "others": others}

    def group(self, member: dict, id=None) -> list[dict]:
        """Who is in a group the definition names, by name: the people and agents switched on whose own record the one it runs for may read
        (the clock: every one). Their name and which they are, and nothing else of them. It gives nobody work."""
        hub = self.hub
        was, self.took = self.took, True   # (in doubt, and when asking fails, it was told something)
        if id not in self.a.groups:
            raise Refused(f"it asks who is in {str(id)[:48]!r}, which its definition does not name (groups)")
        holders = [m for m in hub.active_holders(id) if m["kind"] in ("person", "agent")]
        if not holders:
            self.took = was   # (nobody is in it: no member's record was looked at, which one whose members they may not see is not)
        out = []
        for m in holders:
            if member.get("kind") != "automation" and m["id"] != member["id"]:
                kind, _, rid = hub.member_ref_of(m).partition("/")
                try:
                    if self._read(member, hub.record_type(kind), rid) is None:
                        continue
                except Refused:   # they may read no record of that kind: it shows them nobody
                    continue
            out.append({"id": m["id"], "name": m["name"], "kind": m["kind"]})
        return sorted(out, key=lambda m: (m["name"].casefold(), m["id"]))

    def active(self, member: dict, field=None) -> bool:
        """Whether whom a member field of the run's own record names can still take work: switched on and, where the field names groups, in one
        of them. Only a field the definition names in ``reads``, and only where the one it runs for may read it. Yes or no, and the same no for
        whoever is not there, is switched off or is in none of the groups: nothing of who it is or why."""
        hub, name = self.hub, str(field or "")
        t, _, rid = self.ref.partition("/")
        rt = hub.record_type(t) if rid else None
        f = rt.field(name) if rt is not None else None
        if name not in self.a.reads:
            raise Refused(f"it asks whether the member in {name[:48]!r} can still take work, which its definition does not name (reads)")
        if name not in self.a.active_fields():
            raise Refused(f"it asks whether the member in {name[:48]!r} can still take work by a call its approver was not told of: write it as "
                          f"nova.active({name[:48]!r})")
        if f is None or f["type"] != "member" or f.get("list") or "*" in f["path"]:
            raise Refused(f"it asks whether the member in {name[:48]!r} can still take work: the record it works on has no such field that names one member")
        face = self._read(member, rt, rid)
        if face is None or visibility.withheld(face) \
                or any(h["path"] == f["path"] for h in visibility.hidden_fields(hub, member, rt, where=face)):
            raise Refused(f"it asks whether the member in {name!r} can still take work, which whoever set it going may not read on {self.ref}")
        who = str(schema.first(face, f["path"]) or "").removeprefix("member:")
        m = hub.db.members.get(who) if who else None
        if not m or m.get("status") != "active" or m.get("kind") not in (("person", "agent") if f.get("agents") else ("person",)):
            return False
        return not f.get("roles") or bool(set(f["roles"]) & set(hub.roles_of(who)))

    def later(self, member: dict, minutes=None, words=None) -> dict:
        """Not done: its step stays open and it runs again in ``minutes``. Answers with what ``run`` may return when it writes nothing."""
        if not self.a.goes_on:
            raise Refused("it would go on later, which its definition does not say (goes_on)")
        if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= MAX_LATER:
            raise Refused(f"it goes on in a whole number of minutes, from 1 to {MAX_LATER}")
        said = " ".join("".join(c if c.isprintable() else " " for c in words).split()) if isinstance(words, str) else ""
        if not said:
            raise Refused('say in words how far it is, as in "40 of 300 read"')
        self.going = (minutes, said[:MAX_WORDS])
        return {}

    def keep_it(self, run_id: str, at: str) -> None:
        """Keep it, with everything else the action writes (``Engine._own_result``)."""
        if self.keeping is not None:
            if len(self.given) > MAX_FOUND:
                raise ValueError(f"the action was given more than {MAX_FOUND} records, too many to keep where it stopped: have it look at fewer in one run")
            self.hub.db.action_kept.update({"_id": self._place()}, {"$set": {"value": self.keeping, "given": self.given, "run_id": run_id, "at": at}}, upsert=True)


CALLS = {"cells": Asks.cells, "pages": Asks.pages, "fields": Asks.fields, "comments": Asks.comments, "changes": Asks.changes, "file": Asks.file, "table": Asks.table, "fetch": Asks.fetch, "records.one": Asks.one, "records.find": Asks.find, "text": Asks.text, "blocks": Asks.blocks, "change": Asks.change, "keep": Asks.keep, "kept": Asks.recall, "later": Asks.later, "group": Asks.group, "active": Asks.active, "agent_for": Asks.agent_for, "shown": Asks.shown, "limited": Asks.limited}
CHANGING = ("change", "keep", "kept", "later", "fetch")   # what one that changes nothing and reaches nothing outside is not given


SHOWING = ("records.one", "records.find", "text", "blocks", "file", "table", "cells", "pages", "fields", "comments", "changes", "group", "active", "agent_for")   # what one that shows a step may ask: reading, and nothing kept


class Shows(Asks):
    """What an action asks while it works out a step: answered for ``member``, who does the step, and only to read."""

    def __init__(self, hub, block, ref: str, member: dict, *, doer: dict | None = None, steered: bool = False):
        """``doer``: the agent it is worked out for, where ``member`` is the workflow (``context_actions.as_workflow``)."""
        step = SimpleNamespace(reads=list(block.action.asks), as_workflow=doer is not None)
        super().__init__(hub, block, step, ref, member, None)
        self.doer, self.steered = doer, steered
        self.strangers = False   # it was given a record that holds words from outside

    def __call__(self, what: str, given: dict):
        if what not in SHOWING:
            raise Refused(f"an action that shows a step only reads: it may not ask {str(what)[:40]!r}")
        if what == "changes" and self.doer is not None:
            raise Refused("the open changes are given to the person looking, and here it is worked out as the workflow")
        if what == "group" and self.doer is not None:   # who is in a group is no flow a step can name: as the agent itself
            return Asks.group(self, self.doer, **given)
        if what == "active" and self.doer is not None:   # a yes or no about a member: asked for the agent that does the step
            return Asks.active(self, self.doer, **given)
        return super().__call__(what, given)

    @contextmanager
    def _reader(self):
        yield self.actor

    def _give(self, face, fields):
        got = super()._give(face, fields)
        if got is not None:
            mark = (face.get("meta") or {}).get("kept") or {}
            self.strangers = self.strangers or bool(mark.get("outside") or mark.get("fetched"))
        return got


def _comments(data: bytes, name: str) -> list[dict] | None:
    ext = filetext.extension(name)
    if not filecomments.reads(ext):
        return None
    out = [{"text": str(c.get("text") or ""), "author": str(c.get("author") or ""), "passage": str(c.get("passage") or ""),
            "resolved": t["resolved"], "reply": i > 0}
           for t in filecomments.threads(filecomments.comments_in(data, ext)) for i, c in enumerate(t["comments"])]
    if len(out) > MAX_COMMENTS:   # (never a part given as the whole)
        raise Refused(f"the file holds more than {MAX_COMMENTS} comments, which an action is not given")
    return out


def _filter(value) -> str:
    """A value to look for as a list's filter is written: one, or any of several, or None for an empty field."""
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ",".join(_filter(v) for v in value)
    return str(value)
