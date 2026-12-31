"""A record's history as rows: one row for each thing that happened, in words the viewer may read.

``Hub.history_rows(viewer, ref)`` is the one builder behind the History tab (and, later, its CSV and the API). It reads
the record's versions, its track events and its comments once each, and gives plain dicts, oldest first::

    {"seq", "group", "at", "actor": {"id", "name", "kind", "via", "authors", "members"}, "kind", "field", "version", "change",
     "before", "after", "full_before", "full_after", "hidden", "links", "note", "note_links", ...}

``note_links`` says where the note names a record by its key (``{"at", "key"}``: ``nova/keylinks.py``), put there by the code that wrote
the note, never read out of its words; the page links each for a reader who may open the record.

``kind`` is created, field, move, signature, file, comment or package (what the package it was in did: ``Hub.package_moves``). ``group`` is the write the row belongs to (the seq of its
track event): a move's values, the signature that made it and what its edge ran share the move's group; a comment, or a
signature given on its own, is a group alone; a version seeded with no event is the negative of its version number.
``actor.via`` (``{"seq", "id", "name"}``) is the member's own act that set an automation going (a decision, a move), however many
automated steps lie between; ``actor.with_key`` is there, and true, where they did it with the organization's key; ``actor.members`` (``{id: name}``) everyone the row names, which is who the filter finds it by.
``before`` and ``after`` are the words for a cell ("—" when there is nothing), a long value cut at a word within its first 80
characters (``short_form``; the row is then ``long``, a comment's too, ``was_cut`` says which side was cut, and ``row_diff`` tells its
difference: by word, or by line when ``by_line``: a table or a field of several values); ``full_before`` and ``full_after`` are the
whole text ("" when there is nothing), which the page opens under the cut one. A file row has
``before_files`` and ``after_files`` (``blob``, ``name``, ``size`` and ``href``, None where ``Hub.read_file`` would refuse the
viewer), and ``saved`` when a file was saved again under its name: which version it is, and whether only comments changed
(the end value says it after the name); a field or file row has ``compare``, the page that sets its version beside the one
before it, or None. A field the viewer may not read is one row, ``hidden``, naming no field and no value. The writes are told by ``MovesMixin._record_changes`` (never read twice here); what a viewer may read is decided
there and by ``Hub.record_history`` (redaction, reach, a subject's directive), so no value is told that they may not read.

A viewer who is an agent is given the versions framed (``keep.framed_history``); a version's note, a signature's comment and a
comment's words are given as they are written, as ``Hub.record_history`` and ``Live.comments`` give them. A reader with no part in a
revision of a document is told nothing of the draft (``Hub.record_history`` leaves its versions out).

Nothing here knows any one record type or module.
"""

from __future__ import annotations

import re

from . import decimals, keep, keylinks, package_history, schema, visibility
from .elsewhere import Elsewhere
from .limits import CHANGE
from .store import ASC

NONE = "—"
HIDDEN = "Hidden"
HIDDEN_CHANGE = "A field you may not read changed"
WITHHELD = "Withheld at the subject's request"
AWAY = "Kept in a place that is not open to you"   # a version written in one (a private space the record was taken out of since)
NOT_READABLE = "a record you may not read"
WORDS_AT = 80    # a long value is shown as this many characters, with "…"
LONG_AT = 120    # a value is long past this many characters, or when it runs over more than one line


ACTORS = [("people", "People", "person"), ("agents", "Agents", "agent"), ("services", "Services", "service"),
          ("automations", "Automations", "automation")]
FILTERS = ("actor", "kind", "from", "to", "order")
# what is done with who may see a record, or change it (``nova/limits.py``)
LIMIT_WORDS = {"limit.set": "Limited who may {} it", "limit.changed": "Changed who may {} it", "limit.lifted": "Lifted the limit on who may {} it",
               "limit.opened": "Put on the list of who may {} it, as nobody on it could sign in"}


def arrange(rows: list[dict], asked: dict, zone) -> list[list[dict]]:
    """The writes of a history as a reader asked for them (each a GET parameter: ``actor`` a member's id, for every row that names
    them (what they did, wrote with others or set going), or people, agents, services or automations, for what those did;
    ``kind`` a comma list; ``from`` and ``to`` days in the organization's zone; ``order=oldest``): each a list of the rows saved
    together, newest first unless asked for oldest. The page and its export read the same."""
    from . import clock
    kinds = {k for k in (asked.get("kind") or "").split(",") if k}
    actor, lo, hi = asked.get("actor") or "", asked.get("from") or "", asked.get("to") or ""
    kind = next((k for name, _, k in ACTORS if name == actor), None)
    groups: list[list[dict]] = []
    for r in rows:
        if kinds and r["kind"] not in kinds:
            continue
        if actor and ((r["actor"]["kind"] != kind) if kind else (actor != r["actor"]["id"] and actor not in r["actor"]["members"])):
            continue
        day = clock.shown(r["at"], zone)[:10]
        if (lo and day < lo) or (hi and day > hi):
            continue
        if groups and groups[-1][0]["group"] == r["group"]:
            groups[-1].append(r)
        else:
            groups.append([r])
    if asked.get("order") != "oldest":
        groups.reverse()
    return groups


def actor_line(a: dict) -> str:
    """Who did it as one line of words, as the table says it: whose move set an automation going, and who wrote it with them."""
    return a["name"] + (f" after {a['via']['name']}’s move" if a.get("via") else "") + (
        f" with {', '.join(a['authors'])}" if a.get("authors") else "") + (" with the organization’s key" if a.get("with_key") else "")


def cut(text: str) -> str:
    """The whole words in the first ``WORDS_AT`` characters of a text, ending in "…" when it was cut (one word longer than that is
    cut itself: ``schema.clip``)."""
    return text if len(text) <= WORDS_AT else schema.clip(text, WORDS_AT - 1)


def short_form(text: str) -> str:
    """A changed value as a cell shows it: whole when it is short and on one line, else its first line cut to ``WORDS_AT``
    characters with "…" (the whole text is the row's ``full_before`` / ``full_after``, and its difference opens under it)."""
    head, _, rest = text.partition("\n")
    if not rest and len(text) <= LONG_AT:
        return text
    return cut(head) if len(head) > WORDS_AT else head + "…"


def was_cut(r: dict, side: str) -> bool:
    """Whether a row's cell (``side``: before or after) shows less than its whole text (``full_before`` / ``full_after``): there is a
    whole value to open. Never for a value the viewer may not read."""
    return bool(r.get("long") and not r.get("hidden") and r[side] != (r[f"full_{side}"] or NONE))


def row_diff(r: dict) -> list[tuple[str, str]]:
    """What a long field value changed, as runs of ``("same" | "del" | "ins", text)``: word by word for text; a line at a time for
    a table (a row to a line) and for a field that holds several values. ``[]`` for a row that has no difference to open."""
    from .live import word_diff
    if not r.get("long") or r.get("hidden"):
        return []
    a, b = r.get("full_before") or "", r.get("full_after") or ""
    if not r.get("by_line"):
        return word_diff(a, b)
    import difflib
    la, lb = a.split("\n") if a else [], b.split("\n") if b else []
    out: list[tuple[str, str]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, la, lb, autojunk=False).get_opcodes():
        if tag == "equal":
            out += [("same", x) for x in la[i1:i2]]
        else:
            out += [("del", x) for x in la[i1:i2]] + [("ins", x) for x in lb[j1:j2]]
    return out


class _Reads:
    """What one build of words reads, each once: the viewer's reach, a member's name, whether a type may be read, the words of a
    reference. A history of many versions names the same few members and records again and again."""

    def __init__(self, hub, viewer):
        self.hub, self.viewer = hub, viewer
        self._reach = None
        self._names: dict = {}
        self._types: dict = {}
        self._refs: dict = {}
        self._groups: dict = {}
        self._members = hub.member_types()

    @property
    def reach(self):
        if self._reach is None:
            self._reach = self.hub.reach(self.viewer)
        return self._reach

    def member_name(self, mid: str) -> str:
        if mid not in self._names:
            if str(mid).startswith(("workflow:", "trigger:")):
                self._names[mid] = "automation"
            else:
                row = self.hub.db.members.get(mid)
                self._names[mid] = (row or {}).get("name") or self.hub.actor_words(mid) or mid
        return self._names[mid]

    def readable_type(self, t: str) -> bool:
        if t not in self._types:
            self._types[t] = self.hub.record_type_for_reading(t) is not None and bool(self.hub.may_read(self.viewer, t))
        return self._types[t]

    def named_by(self, value) -> tuple[str, str]:
        if value not in self._groups:
            self._groups[value] = self.hub.named_by(value)
        return self._groups[value]

    def may_read_ref(self, ref: str) -> bool:
        """Whether the viewer may read the record ``ref`` names: its type, and not out of their reach under scopes."""
        t = ref.partition("/")[0]
        return t not in self._members and self.readable_type(t) and not self.reach.keeps_from(ref)

    def ref_text(self, ref: str) -> str:
        """A reference in words for a viewer: a member by name; a record they may read by its key and title; one they may not
        read (its type, or out of their reach) as "a record you may not read", never its ref; one gone, as its ref."""
        if ref not in self._refs:
            t, _, rid = ref.partition("/")
            if t in self._members:
                row = self.hub.db.members.get(rid)
                self._refs[ref] = (row or {}).get("name") or ref
            elif not self.may_read_ref(ref):
                self._refs[ref] = NOT_READABLE
            else:
                rec = self.hub.records.read(t, rid)
                self._refs[ref] = self.hub.labelled(rec, short=True) if rec else ref
        return self._refs[ref]


def value_lines(hub, viewer, rec: dict | None, f: dict, rt=None, *, strict: bool = False, reads: _Reads | None = None) -> list[str]:
    """A field's value as lines of words, for a history and what changed in it: each value (each row of a table) on a
    line; a reference by its key and title, a member by name, a choice in words, a number as written, yes or no. The
    lifecycle's own field stays its code (the caller says it in the lifecycle's words). ``strict``: a reference to a
    record the viewer may not read is "a record you may not read", as a history says it (a page that compares two
    versions says "Not shown", as a view does). ``reads``: the build's one set of reads, when it has one."""
    from .views import ref_words
    if rec is None:
        return []
    reads = reads or _Reads(hub, viewer)
    state = (rt.lifecycle or {}).get("field") if rt is not None else None

    def word(g, x) -> str:
        if isinstance(x, bool):
            return "Yes" if x else "No"
        if isinstance(x, decimals.Decimal):
            return decimals.words(x)
        if g.get("type") == "member" and isinstance(x, str):
            return reads.member_name(x.removeprefix("member:"))
        if g.get("type") == "choice" and g.get("name") != state and isinstance(x, (str, int)):
            return schema.choice_label(g, x)
        if g.get("people") and isinstance(x, str):  # a role or a member, by name
            kind, words = reads.named_by(x)
            return f"{words} (group)" if kind == "role" else words
        ref = schema.ref_of(x)
        if ref and (isinstance(x, dict) or schema.REF_TEXT.fullmatch(x)):
            if strict:
                return reads.ref_text(ref)
            return str(ref_words(hub, viewer, ref)) if viewer else ref
        return schema.words(x) if isinstance(x, dict) else visibility.text_told(hub, rt, x, shut) if viewer and isinstance(x, str) else str(x)

    out, shut = [], visibility.shut_to(hub, viewer, reads.reach) if viewer else None
    for v in (v for v in schema.get(rec, f["path"]) if v not in (None, "", [], {})):
        if viewer and f.get("type") in ("table", "object"):   # (not its rows about a record the viewer may not open)
            v = visibility.without_closed(hub, viewer, f, v, reads.reach)[0]
        if f.get("type") == "table" and isinstance(v, list):  # a row a line: "No. 1 · Clause 7.4 · Grade Minor"
            out += [" · ".join(f"{c['label']} {word(c, x)}" for c in f.get("columns") or []
                               for x in [schema.first(row, c["path"])] if x not in (None, "", [], {}))
                    for row in v if isinstance(row, dict)]
            continue
        for x in (v if isinstance(v, list) else [v]):
            x = visibility.told(hub, viewer, x, reads.reach) if viewer and isinstance(x, dict) and not schema.ref_of(x) else x
            said = word(f, x) if x is not None else ""
            if said and not (said in out and said == NOT_READABLE):   # (that there are some they may not read is said once, not how many)
                out.append(said)
    return out


def shown_lines(hub, viewer, rt, rec: dict, f: dict, reads: _Reads | None = None) -> list[str]:
    """The field ``f`` of a version of a record, in words: what the compare page puts side by side."""
    reads = reads or _Reads(hub, viewer)
    if f["path"] == (rt.lifecycle or {}).get("path"):
        return [rt.state_label(v) for v in schema.get(rec, f["path"]) if v not in (None, "")]
    return value_lines(hub, viewer, rec, {**f, "path": schema.locate(rec, f["path"], f.get("with"))}, rt, strict=True, reads=reads)


def differences(hub, viewer, rt, before: dict, after: dict) -> list[tuple[dict, list[str], list[str]]]:
    """The fields that differ between two contents of a record: each with its words before and after. What the compare page shows."""
    out, reads = [], _Reads(hub, viewer)
    for f in rt.fields:
        if f.get("show", True) is False:
            continue
        x = schema.get(before, schema.locate(before, f["path"], f.get("with")))
        y = schema.get(after, schema.locate(after, f["path"], f.get("with")))
        if f.get("type") in ("table", "object"):   # (a change in a row, or in a link, that the reader is not shown is none)
            x, y = ([visibility.without_closed(hub, viewer, f, v, reads.reach) for v in vs] for vs in (x, y))
        if x != y:
            out.append((f, shown_lines(hub, viewer, rt, before, f, reads), shown_lines(hub, viewer, rt, after, f, reads)))
    return out


def _refs_in_value(reads: _Reads, rec, f) -> list[str]:
    """The records a field names that the viewer may read: what a row links to."""
    out = []
    for v in schema.get(rec or {}, f["path"]):
        for x in (v if isinstance(v, list) else [v]):
            ref = schema.ref_of(x)
            if ref and (isinstance(x, dict) or schema.REF_TEXT.fullmatch(str(x))) and reads.may_read_ref(ref):
                out.append(ref)
    return out


def _saved_words(v: dict) -> str:
    """What tells two files of one name apart, for a file saved again under its name (a save in the office editor): the version of the
    record it is, and that a save of comments only changed no words. Who saved it is the row's actor."""
    return f"version {v['version']}" + (", comments only" if v.get("commented") else "")


def _files_of(b, rec, f) -> list[dict]:
    """The files a field holds, each with where the viewer may open it (``href``) or None when ``read_file`` would refuse it."""
    return [{"blob": x["blob"], "name": str(x.get("name") or x["blob"][:12]), "size": x.get("size"),
             "href": f"/records/{b.ref}/files/{x['blob']}" if b.can_open(x["blob"]) else None}
            for v in schema.get(rec or {}, f["path"]) for x in (v if isinstance(v, list) else [v])
            if isinstance(x, dict) and isinstance(x.get("blob"), str)]


class HistoryMixin:
    # The sources of rows, in the order they are read: each is a method that takes the build and returns rows. A source
    # an extension adds (what an agent read, say) is added here and reads the same build.
    HISTORY_SOURCES = ("_history_writes", "_history_signatures", "_history_limits", "_history_package", "_history_comments")

    def history_rows(self, viewer: dict, ref: str) -> list[dict]:
        """Every row of ``ref``'s history as ``viewer`` may read it, oldest first (a write's rows in the order its group
        tells them: the move, its signature, then its fields). Refused as the record is when it is out of their reach.
        The record is noted as viewed, once."""
        rtype, _, rid = ref.partition("/")
        rt = self.type_at(self._type(rtype), ref)
        self.require_listed(viewer, "view", ref, f"read {self.records_words(rtype)}")
        self.require_reach(viewer, ref)
        rows: list[dict] = []
        with self.db.reads_once(), self.definitions_read_once():  # the definitions, lists and members it reads over and over are read once
            b = _Build(self, viewer, rt, ref)
            for source in self.HISTORY_SOURCES:
                rows += getattr(self, source)(b)
            if self.definition_of(ref):   # its versions are Nova's copy of what the definition's own events tell
                rows = [r for r in rows if r["version"] is None] + self._history_definition(b)
            elif self.module_at(ref):   # and so are a module's
                rows = [r for r in rows if r["version"] is None] + self._history_module(b)
        self._history_regroup(rows)
        rows.sort(key=lambda r: (max(r["group"], -1), (r["version"] or 0) if r["group"] < 0 else 0, r["_rank"], r["seq"], r["_sub"]))
        keyed = {e["seq"] for e in self.db.events.find({"subject": ref, "data.with_key": True}, fields=["seq"])}   # (nova/org_key.py)
        for r in rows:
            r.pop("_sub"), r.pop("_rank"), r.pop("_moved", None)
            if r["seq"] in keyed:
                r["actor"]["with_key"] = True
        return rows

    @staticmethod
    def _history_regroup(rows: list[dict]) -> None:
        """A workflow's signed decision is in the group of the move it made: the signature, what its run wrote on the way
        (the numbers and dates its edge sets) and the move itself, up to the first move that run made after it. So is what an
        edge wrote that a decision with no signature (a return) or a person's own move set going: with the move of the same
        beginning (``actor.via``) that came next, else the last before it."""
        moves = sorted((r for r in rows if r["kind"] == "move" and r.get("run")), key=lambda r: r["seq"])
        for sig in [r for r in rows if r["kind"] == "signature" and r.get("run") and r["group"] == r["seq"]]:
            move = next((m for m in moves if m["run"] == sig["run"] and m["seq"] > sig["seq"]), None)
            if move is None:
                continue
            for r in rows:
                if r is sig or (r["run"] == sig["run"] and sig["seq"] < r["seq"] <= move["seq"] and r["kind"] != "comment"):
                    r["group"] = move["group"]
                    r["_rank"] = 1 if r is sig else 0 if r is move else 2   # the move, its signature, then what its run wrote
        begun: dict = {}
        for m in (r for r in rows if r["kind"] == "move"):
            begun.setdefault(m["actor"]["via"]["seq"] if m["actor"]["via"] else m.get("_moved"), []).append(m)
        for r in rows:
            if r["kind"] not in ("field", "file") or not r["run"] or not r["actor"]["via"] or r["group"] != r["seq"]:
                continue
            mine = begun.get(r["actor"]["via"]["seq"]) or []
            move = next((m for m in mine if m["seq"] >= r["seq"]), mine[-1] if mine else None)
            if move is not None and move["seq"] != r["seq"]:
                r["group"], r["_rank"] = move["group"], 2

    # ------------------------------------------------------------------------------------------ the writes
    def _history_writes(self, b) -> list[dict]:
        rt, ref, viewer = b.rt, b.ref, b.viewer
        lc = rt.lifecycle or {}
        state_label = (rt.field(lc["field"]) or {}).get("label") if lc.get("field") and rt.field(lc["field"]) else None
        fields = [f for f in rt.fields if "*" not in f["path"] and not (lc and f["path"] == lc.get("path"))]
        out, where = [], schema.place_paths(rt)
        for c in b.changes:
            if c["kind"] == "relocated":   # a move to another place: no version of its own, so no field's value changed
                out.append(b.row(seq=c["seq"], group=c["seq"], at=c["at"], actor=b.actor(c["actor"]), version=None, sub=0,
                                 kind="field", change="Moved", before=c["from_label"], after=c["to_label"]))
                continue
            if c["kind"] == "rekeyed":   # with the move that gave it, where it was moved
                out.append(b.row(seq=c["seq"], group=c["seq"], at=c["at"], actor=b.actor(c["actor"]), version=None, sub=1,
                                 kind="field", change="Key", before=c["from_label"], after=c["to_label"]))
                continue
            if c["kind"] in ("assigned", "reported"):   # who has it, who asked for it: no version either
                out.append(b.row(seq=c["seq"], group=c["seq"], at=c["at"], actor=b.actor(c["actor"]), version=None, sub=0,
                                 kind="field", change="Assignee" if c["kind"] == "assigned" else "Reporter", before=c["from_label"], after=c["to_label"]))
                continue
            if c["kind"] == "stayed":   # a workflow meant to give it to someone who can't have it
                out.append(b.row(seq=c["seq"], group=c["seq"], at=c["at"], actor=b.actor(c["actor"]), version=None, sub=0,
                                 kind="field", change=c["text"], before="", after="", note=c["why"]))
                continue
            if c["kind"] == "drafts":   # an agent asked to write beside whoever has it: nothing it says changed
                out.append(b.row(seq=c["seq"], group=c["seq"], at=c["at"], actor=b.actor(c["actor"]), version=None, sub=0,
                                 kind="field", change="Writes a draft", before=c["from_label"], after=c["to_label"]))
                continue
            if c["kind"] == "listed":   # what another space lists is no part of the record
                out.append(b.row(seq=c["seq"], group=c["seq"], at=c["at"], actor=b.actor(c["actor"]), version=None, sub=0,
                                 kind="field", change="Also in", before=c["from_label"],
                                 after=c["to_label"] + (f", needed by {c['needed_by']}" if c["needed_by"] else "")))
                continue
            if c.get("placed") and c["version"] is None:   # put in order under its parent: no version either
                said = lambda f, ref_: "\n".join(value_lines(  # noqa: E731
                    self, viewer, schema.put({}, f["path"], {"reference": ref_} if ref_ else None), f, rt, strict=True, reads=b.reads))
                for i, (label, *at) in enumerate([(f["label"], said(f, x), said(f, y)) for f, x, y in c.get("sections") or ()] or [("Placed", "", "")]):
                    out.append(b.row(seq=c["seq"], group=c["seq"], at=c["at"], actor=b.actor(c["actor"]), version=None, sub=i,
                                     kind="field", change=label, before=at[0], after=at[1]))
                continue
            if c["kind"] in ("deleted", "restored"):   # put aside, and put back: no version of its own either
                out.append(b.row(seq=c["seq"], group=c["seq"], at=c["at"], actor=b.actor(c["actor"]), version=None, sub=0, kind="field",
                                 change=c["kind"].capitalize(), before="", after="",
                                 note="" if b.withheld and b.withheld.get("whole") else c.get("comment") or ""))
                continue
            v = b.versions.get(c.get("version"))
            if v is None:
                continue
            seq = c["seq"]
            group = seq if seq >= 0 else -v["version"]
            actor = b.actor(c["actor"], run=v.get("run_id") or c.get("run"), via=b.set_going(v, c), authors=v.get("authors"))
            note = c.get("comment") or ""
            base = dict(seq=seq, group=group, at=v["at"], actor=actor, version=v["version"], note=note, run=v.get("run_id"),
                        note_links=keylinks.clean(note, c.get("comment_links")))   # the keys Nova itself named in it, for the page to link
            kind = c["kind"]
            # what a subject's directive withholds from this viewer: the whole record, or fields it names. A place that is not open to
            # them keeps only the versions written there: each says so itself
            own = visibility.withheld(v["data"])
            kept = own if any((x or {}).get("scope") for x in (own, b.withheld)) else b.withheld
            if kept and kept.get("whole"):  # it says nothing of the record: not its states, values or notes
                out.append(b.row(**{**base, "note": "", "note_links": []}, sub=0, kind="field", change=AWAY if kept.get("scope") else WITHHELD, before=HIDDEN, after=HIDDEN, hidden=True))
                continue
            if kind in ("filed", "created"):
                after = rt.state_label(c.get("state")) if lc and c.get("state") else ""
                said = (b.others.making(c.get("run"), seq) or {}).get("said")   # the work that made it, in its own words
                out.append(b.row(**base, sub=0, kind="created", change="Created", after=after,
                                 **({"ran": [{"step": None, "title": None, "state": "done", "said": said}]} if said else {})))
                continue
            if kind == "move":
                ran = b.ran(c)
                out.append(b.row(**base, sub=0, kind="move", change=state_label or "State",
                                 before=rt.state_label(c.get("from")) if c.get("from") else "",
                                 after=rt.state_label(c.get("to")) if c.get("to") else "", ran=ran, _moved=c.get("moved")))
            elif kind == "same" and note:
                out.append(b.row(**base, sub=0, kind="field", change="Saved with a note"))
            if kind in ("move", "edit"):
                prev = b.versions.get(v["version"] - 1)
                from_away = bool((visibility.withheld((prev or {}).get("data")) or {}).get("scope"))   # what it was before is not told
                if c.get("converted"):
                    out.append(b.row(**base, sub=1, kind="field", change="Kind", before=c["converted"][0] or "",
                                     after=c["converted"][1] or ""))
                n = 2
                for f in fields:
                    if c.get("placed") and f.get("rank"):
                        continue
                    if c.get("wrote") is not None and f["path"] in where and f["path"].split(".")[0] not in c["wrote"]:
                        continue   # it was moved or dragged since the version before: a line of its own
                    if from_away and f["path"] not in c["paths"]:
                        continue   # it is as it was there
                    old = [HIDDEN] if from_away else value_lines(self, viewer, prev["data"] if prev else None, f, rt, strict=True, reads=b.reads)
                    new = value_lines(self, viewer, v["data"], f, rt, strict=True, reads=b.reads)
                    files = f.get("type") == "attachment"
                    # a file written again under its own name reads the same: its bytes are what changed
                    if old == new and not (files and _files_of(b, prev["data"] if prev else None, f) != _files_of(b, v["data"], f)):
                        continue
                    links = _refs_in_value(b.reads, v["data"], f) + _refs_in_value(b.reads, prev["data"] if prev else None, f)
                    was, now = "\n".join(old), "\n".join(new)
                    if files:   # both versions' files, each linked where the viewer may open it
                        extra = {"before_files": _files_of(b, prev["data"] if prev else None, f), "after_files": _files_of(b, v["data"], f)}
                        shown = (was, now)
                        if old == new:   # the same name, a new file: the row says which version it is
                            extra["saved"] = _saved_words(v)
                            now = f"{now} ({extra['saved']})"
                            shown = (was, now)
                    else:       # a long value is shown short, and its difference opens under it
                        # (an agent is given the whole of it: a frame its words may carry runs longer than the cut, and it reads no cell)
                        shown = (was, now) if viewer.get("kind") == "agent" else (short_form(was), short_form(now))
                        extra = {"long": shown != (was, now), "by_line": f.get("type") == "table" or len(old) > 1 or len(new) > 1}
                    out.append(b.row(**base, sub=n, kind="file" if files else "field", change=f["label"], field=f["name"],
                                     before=shown[0], after=shown[1], full_before=was, full_after=now,
                                     links=[{"ref": r} for r in dict.fromkeys(links)],
                                     compare=f"/records/{ref}/compare?a={prev['version']}&b={v['version']}" if prev and not from_away else None, **extra))
                    n += 1
                if c.get("unread") or c.get("hide"):
                    # (the schemes of what the viewer may not read, by name, whether the write held other fields or not)
                    named = " and ".join(b.scheme_name(s) for s in c.get("unread_classes") or ())
                    classes = f" ({named})" if named else ""
                    # (a field its scheme hides is hidden by its scheme, not withheld at a request)
                    out.append(b.row(**base, sub=n, kind="field", change=WITHHELD if kept and b.scheme_hides <= set(kept.get("fields") or ()) else HIDDEN_CHANGE + classes,
                                     before=HIDDEN, after=HIDDEN, hidden=True))
        return out

    def _history_signatures(self, b) -> list[dict]:
        """Every signature the viewer may know of (a person's on the record, a signed decision of a workflow): in the group of
        the move it made, else a group of its own."""
        rtype, _, rid = b.ref.partition("/")
        self.require_reach(b.viewer, b.ref)  # (history_rows has, too: the signatures' covering is worked out on the record as it is)
        rec = self.records.read(rtype, rid)
        if rec is None:
            return []
        moved = {}
        for c in b.changes:
            if c.get("signed") and c["signed"].get("seq") is not None:
                moved[c["signed"]["seq"]] = c
        out = []
        for s in self._signatures_of(b.ref, rec):
            c = moved.get(s["seq"])
            tail = f"{s['name']}, covers version {s['version']}" if s.get("version") else s["name"]
            if not s.get("current"):
                tail += ", no longer current"
            if not s.get("valid"):
                tail += ", not valid"
            who = b.actor(s["by"], run=s.get("run"))
            out.append(b.row(seq=c["seq"] if c else s["seq"], group=c["seq"] if c else s["seq"], at=s["at"], actor=who,
                             version=(b.versions.get(c.get("version")) or {}).get("version") if c else None,
                             sub=1 if c else 0, kind="signature", change=f"Signed “{s['meaning']}”", after=tail,
                             note=s.get("comment") or "", run=s.get("run"), signature={"seq": s["seq"], "by": s["by"], "version": s.get("version"),
                                                                    "current": bool(s.get("current")), "valid": bool(s.get("valid"))}))
        return out

    # ------------------------------------------------------------------------------------------ who may see and change it
    def _history_limits(self, b) -> list[dict]:
        """Each limit set on the record itself, changed and lifted (``nova/limits.py``; no version of the record), with who was on it
        before and after, and why. One on what the record is kept in is told in the history of that."""
        from .hub import _and
        out = []
        for e in self.db.events.find({"subject": {"$in": self.refs_of(b.ref)}, "action": {"$in": list(LIMIT_WORDS)}}, sort=[("seq", ASC)]):
            d, seeing = e.get("data") or {}, (e.get("data") or {}).get("kind") != CHANGE

            def named(on: dict | None) -> str:
                if not on:
                    return "Everyone who may"
                groups = [b.reads.named_by(g)[1] for g in on.get("groups") or []]
                return _and([*sorted(groups, key=str.casefold), *sorted((b.reads.member_name(m) for m in on.get("people") or []), key=str.casefold)])

            opened = e["action"] == "limit.opened"   # (somebody put on it by the organization's owner, as nobody on it could sign in)
            out.append(b.row(seq=e["seq"], group=e["seq"], at=e["at"], actor=b.actor(e["actor"]), version=None, sub=0, kind="field",
                             change=LIMIT_WORDS[e["action"]].format("see" if seeing else "change"), before="" if opened else named(d.get("was")),
                             after=b.reads.member_name(d["person"]) if opened else named(None if e["action"] == "limit.lifted" else d), note=d.get("why") or ""))
        return out

    # ------------------------------------------------------------------------------------------ what its package did
    def _history_package(self, b) -> list[dict]:
        """Each move of a package the record was below, and each signature over one that names the record (``package_moves``: only of
        a package the viewer may open), a group of its own. ``change`` says which package it came through, ``before`` and ``after``
        the package's own stages. ``through``: ``{"ref", "name", "words"}``, the same words in the three parts around the
        package's name (``package_history.words``), for a page that links it."""
        out = []
        for m in self.package_moves(b.viewer, b.ref):
            said = package_history.words(m, schema.mid_sentence(b.rt.label))
            out.append(b.row(seq=m["seq"], group=m["seq"], at=m["at"], actor=b.actor((m["by"] or {}).get("id"), run=m["run"]), version=None,
                             sub=0, kind="package", change=f"{said[0]}{said[1]}{m['package']['name']}{said[2]}", before=m["from_label"],
                             after=m["to_label"], note=(m["note"] or {}).get("text") or "",
                             through={"ref": m["package"]["ref"], "name": m["package"]["name"], "words": said}))
        return out

    # ------------------------------------------------------------------------------------------ the comments
    def _history_comments(self, b) -> list[dict]:
        from .live import Live
        refs = self.refs_of(b.ref)
        events = self.db.events.find({"subject": {"$in": refs},
                                      "action": {"$in": ["comment.added", "comment.replied", "comment.deleted"]}},
                                     sort=[("seq", ASC)])
        if not events:
            return []
        threads = {t["id"]: t for t in self.db.live_comments.find({"ref": {"$in": refs}})}
        out = []
        for e in events:
            d = e.get("data") or {}
            t = threads.get(d.get("comment"))
            if t is None:
                continue
            rid = d.get("reply")
            item = next((r for r in t.get("replies") or [] if r.get("id") == rid), None) if rid else t
            if item is None:
                continue
            kind = "Reply" if rid else "Comment"
            who = b.actor(e["actor"])
            base = dict(seq=e["seq"], group=e["seq"], at=e["at"], actor=who, version=None, sub=0, kind="comment",
                        links=[{"anchor": t["id"]}] if Live.shown(t) else [])   # (a thread with nothing left to read is not on the page)
            if e["action"] == "comment.deleted":
                out.append(b.row(**base, change=f"{kind} deleted"))
            else:
                body = "" if item.get("deleted") else str(visibility.told(self, b.viewer, item.get("body"), b.reads.reach) or "")
                out.append(b.row(**base, change=f"{kind} added", long=cut(body) != body,
                                 after=cut(body) if body else "This comment was deleted", full_after=body))
        return out


class _Build:
    """What one build of a record's history reads once: its versions, the writes told against its events, the names."""

    def __init__(self, hub, viewer, rt, ref):
        self.hub, self.viewer, self.rt, self.ref = hub, viewer, rt, ref
        self.reads = _Reads(hub, viewer)
        self.names: dict = {}
        self.others = Elsewhere(hub, viewer, ref, self.reads.reach)
        self.titles: dict = {}  # a run's workflow's title, by the run
        self.schemes: dict = {}
        rows = keep.framed_history(hub, viewer, ref, hub.record_history(viewer, ref))  # noted as viewed; an agent: framed
        self.versions = {v["version"]: v for v in rows}
        self.withheld = visibility.withheld(rows[0]["data"]) if rows else None  # (newest first)
        # the fields of this type its data classes hide from the viewer: a hidden row is said withheld at a request only when
        # a directive withholds every one of them (else it cannot be told which it was, and says only that it was hidden)
        self.scheme_hides = {f["label"] for f in visibility.hidden_fields(hub, viewer, rt, where=ref)}
        self.changes = hub._record_changes(viewer, rt, ref)
        self.vias = self.others.acts_behind({self.set_going(self.versions.get(c.get("version")) or {}, c) for c in self.changes} - {None})
        self._activity = None
        self._openable: set | None = None

    # ------------------------------------------------------------------ the files
    def can_open(self, blob: str) -> bool:
        """Whether the viewer may open this file through the record (``Hub.read_file``'s rule, worked out once for all of them): its
        model is not kept from files, and some version of the record, as the viewer is shown it, names it; a reader of a record
        being revised, who is given only the files of the version in force, is not given a draft's."""
        if self._openable is None:
            self._openable = self._files_to_open()
        return blob in self._openable

    def _files_to_open(self) -> set:
        from .hub import _files_in
        hub, viewer = self.hub, self.viewer
        if hub.kept_from_files(viewer):
            return set()
        rtype, _, rid = self.ref.partition("/")
        masked = hub.restrictions.mask(viewer, hub.records.read(rtype, rid))
        in_force = hub.only_in_force_files(viewer, rtype, rid)
        path = self.rt.lifecycle["path"] if in_force else ""
        out: set = set()
        for v in hub.db.record_versions.find({"type": rtype, "id": rid}, fields=["data"]):
            if in_force and schema.first(v["data"], path) != in_force:
                continue
            out |= {a["blob"] for a in _files_in(hub.restrictions.apply(viewer, v["data"]) if masked else v["data"])}
        return out

    def scheme_name(self, sid: str) -> str:
        if sid not in self.schemes:
            self.schemes[sid] = self.hub._class_label(sid)
        return self.schemes[sid]

    # ------------------------------------------------------------------ who
    @staticmethod
    def set_going(v: dict, c: dict) -> int | None:
        """The event that set a run's write going: the one its version names, or for the move a run made, its event's cause."""
        return v.get("via") or (c.get("cause") if c["kind"] == "move" and v.get("run_id") else None)

    def member(self, mid) -> dict | None:
        """The row of a member who acts for themselves (a person, an agent or a service), else None."""
        return self.others.member(mid)

    def actor(self, mid, *, run=None, via=None, authors=None) -> dict:
        hub = self.hub
        row = self.member(mid)
        kind = row["kind"] if row else "automation"
        name = hub._who(self.names, mid) if self.others.members[mid] else (hub.actor_words(mid) or "Nova")
        if kind == "automation" and run and not self.others.run_known(run):
            mid = None   # the work of a record they may not open (the package this one is in): not said which, nor whose
        elif kind == "automation" and run:
            title = self.workflow_title(run)
            if title:
                name = f"the {title} workflow"
        out = {"id": mid, "name": name, "kind": kind, "via": None, "authors": [], "members": {mid: name} if row else {}}
        if (ev := self.vias.get(via)) and ev["actor"] != mid:   # (what a member's own act set going under their own name is theirs)
            out["via"] = {"seq": ev["seq"], "id": ev["actor"], "name": hub._who(self.names, ev["actor"])}
            out["members"][ev["actor"]] = out["via"]["name"]
        if others := [a for a in authors or () if a != mid]:   # (a live session's version names everyone who wrote it, whoever saved it too)
            out["authors"] = [hub._who(self.names, a) for a in others]
            out["members"].update(zip(others, out["authors"]))
        return out

    def workflow_title(self, run_id) -> str | None:
        if run_id not in self.titles:
            row = self.others.run(run_id)
            title = None
            if row:
                try:
                    title = self.hub.workflow_of(row)[0].title
                except Exception:  # noqa: BLE001 - a workflow since removed
                    title = row.get("workflow_id")
            self.titles[run_id] = title
        return self.titles[run_id]

    # ------------------------------------------------------------------ what a move ran
    def ran(self, c) -> list[dict]:
        """What the edge a move took ran, as ``record_activity`` tells it: ``{"step", "title", "state", "said"}``."""
        if not c.get("run"):
            return []
        if self._activity is None:
            self._activity = self.hub.record_activity(self.viewer, self.ref)
        mine = [m for m in self._activity if m.get("run") == c.get("run") and m.get("to") == c.get("to")]
        m = min(mine, key=lambda m: abs((m.get("seq") or 0) - (c.get("moved") or c["seq"])), default=None)
        return [{"step": r.get("step"), "title": r.get("title"), "state": r.get("state"), "said": r.get("said")}
                for r in (m or {}).get("ran") or [] if not r.get("hidden")]

    # ------------------------------------------------------------------ a row
    @staticmethod
    def row(*, seq, group, at, actor, version, sub, kind, change, before="", after="", full_before=None, full_after=None,
            hidden=False, links=None, note="", field="", run=None, compare=None, **extra) -> dict:
        return {"seq": seq, "group": group, "at": at, "actor": actor, "kind": kind, "field": field, "version": version,
                "change": change, "before": before or NONE, "after": after or NONE,
                "full_before": before if full_before is None else full_before,
                "full_after": after if full_after is None else full_after,
                "hidden": hidden, "links": links or [], "compare": compare, "note": note, "run": run, "_sub": sub, "_rank": 0, **extra}
