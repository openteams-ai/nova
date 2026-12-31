"""The organization's records, behind one small interface.

Records are JSON documents with a ``resourceType`` and an ``id``. Every organization defines its own record types,
which live in the hub's own database (the local backend).

Every record type belongs to a *data class* (contact, restricted, billing...): permissions are granted per data
class, so a scheduling agent can be given appointments and contact details but never a restricted note.
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Protocol

from pymongo.errors import ExecutionTimeout

from . import acting
from .db import Database, utcnow
from . import clock, decimals
from . import ids as newid
from .natural import COLLATION


def subject_of(rec: dict, subject_types=frozenset()) -> str | None:
    """The record this one is about (``Project/<id>``, ``Client/<id>``), used to gather a file or chart. The hub
    passes its own answer (from the record types' ``subject`` flag and ``rel = "subject"`` references) to each store;
    this is the fallback for a store used on its own."""
    if rec.get("resourceType") in subject_types:
        return f"{rec['resourceType']}/{rec['id']}" if rec.get("id") else None
    def refs(v, depth=0):
        if depth > 3:
            return
        if isinstance(v, dict):
            if isinstance(v.get("reference"), str):
                yield v["reference"]
            for x in v.values():
                yield from refs(x, depth + 1)
        elif isinstance(v, list):
            for x in v:
                yield from refs(x, depth + 1)

    for ref in refs({k: v for k, v in rec.items() if k not in ("meta", "id", "resourceType")}):
        if ref.split("/")[0] in subject_types:
            return ref
    return None


def stamped() -> str:
    """The instant a record row was written, to the microsecond (``updated_at``, which a list sorts on): two records
    written in the same second still list newest first, where the record's own ``lastUpdated`` (to the second)
    could not tell them apart."""
    return clock.instant().strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def new_id() -> str:
    return newid.new()


def fold(text: str) -> str:
    """Text as a search compares it: accents taken off (NFKD, combining marks dropped) and case folded, so "cote",
    "Côté" and "COTE" are the same word."""
    return "".join(c for c in unicodedata.normalize("NFKD", str(text)) if not unicodedata.combining(c)).casefold()


def search_text(rec: dict) -> str:
    """What a search over a record looks in: the whole record, as written, folded."""
    return fold(json.dumps(rec, ensure_ascii=False, default=decimals.jsonable))


_WORD = re.compile(r"\w+")


def words_in(rec) -> list[str]:
    """The words a record is found by: every word of its values (not its keys or ``meta``), folded, once each. A
    search word matches a word that starts with it ("hel" finds "Hélène"), so an index answers it. (``rec`` is without what
    its type keeps out of a search: ``Hub.searched``.)"""
    out: set[str] = set()

    def walk(v, depth=0):
        if depth > 12:
            return
        if isinstance(v, dict):
            for k, x in v.items():
                if k != "meta":
                    walk(x, depth + 1)
        elif isinstance(v, list):
            for x in v:
                walk(x, depth + 1)
        elif isinstance(v, decimals.Decimal):  # its exact text: 12.30 is found by 12.30
            out.update(_WORD.findall(decimals.text(v)))
        elif isinstance(v, (str, int, float)) and not isinstance(v, bool):
            out.update(_WORD.findall(fold(v)))
    walk(rec)
    return sorted(out)


def has_words(rec: dict, text: str | None) -> bool:
    """Whether every word of ``text`` starts a word of ``rec``: what the words index answers, asked of a record in hand
    (one as its reader is shown it, which the index does not hold)."""
    have = words_in(rec)
    return all(any(h.startswith(w) for h in have) for w in search_words(text))


def search_words(text: str | None) -> list[str]:
    """The words a search looks for in the index (at most eight)."""
    return [t for w in words_of(text) for t in _WORD.findall(w)][:8]


def _prefix(word: str) -> dict:
    return {"$regex": "^" + re.escape(word)}


class RecordStore(Protocol):
    def create(self, rtype: str, data: dict, *, key: str | None = None) -> dict: ...
    def read(self, rtype: str, rid: str) -> dict | None: ...
    def read_many(self, refs: list[str]) -> dict[str, dict]: ...
    def update(self, rtype: str, rid: str, data: dict) -> dict: ...
    def search(self, rtype: str | None = None, *, subject: str | None = None, limit: int | None = 200,
               text: str | None = None, field: str | None = None, since: str | None = None,
               until: str | None = None) -> list[dict]:
        """Records, newest first. ``limit`` None is every one. ``text``: every word appears in the record. ``field``
        with ``since``/``until``: a top-level field (a time, as ISO text) in [since, until)."""
        ...


_AS_IT_IS = object()   # an argument not given, where None says something
_SCOPE_COLUMNS = ("scope", "view_in")   # what ``scope_fn`` gives


class LocalRecordStore:
    """Records in the hub's own database: the ``records`` collection, one document per record (``_id`` "Type/id"),
    the record itself in ``data`` and, beside it, its subject, version and ``search``, the record folded (no accents,
    no case) so a search finds "Hélène" by "helene"."""

    def __init__(self, db: Database):
        self.db = db
        self.subject_fn = subject_of  # the hub sets its own, from its record types
        # the hub sets this too: for a record whose type gives some fields a data class of their own, the record as
        # each reader sees it (``[("_", without any of them), (class, with only that class's)]``) and a stamp of the
        # type's classes; a search by someone who may not read a class looks only in the parts they may read
        self.parts_fn = lambda rec: ([], "")
        # and this: what of a record a search looks in (without the fields of its type that say ``"search": false``)
        self.searched_fn = lambda rec: rec
        # and this: the key of a type's records (ENG), or None for a type whose records have none; the record too, for a
        # type keyed from the record it points at (WEB, the code of its client)
        self.key_fn = lambda rtype, rec=None: None
        # and this: a record's own number, for a type that numbers its records ([number]), and the type whose series
        # it is in (the one that numbers them: a type under it numbers in its series), kept beside it, unique there
        self.number_fn = lambda rtype, rec: None
        # and this: what a record's row keeps for scopes (nova/reach.py ``columns``): its scope ref and, for a scope
        # record, its members and whether it is limited; nothing for a record of a type that has no scope
        self.scope_fn = lambda rec, strict=False: {}
        # and this: what a new record's row says of the limits it comes under (nova/limits.py ``of_new``); a write leaves it as it is, and
        # a move marks it anew (``Hub._limits_follow``)
        self.limit_fn = lambda rec: {}
        # and this: the person a record names in the field its type says is its assignee (nova/assignees.py), or None
        self.assignee_fn = lambda rec: None
        # and this: the record type ids a module renamed, each with the id it has now (``Hub.type_renames``): a record
        # asked for by the ref it had is the one it became
        self.renames = lambda: {}
        # and those whose records became those of the types under them, each with these (``Hub.split_types``)
        self.split = lambda: {}

    def _indexed(self, rec: dict) -> dict:
        rec = self.searched_fn(rec)
        parts, stamp = self.parts_fn(rec)
        return {"words": words_in(rec), "ix": stamp,
                "search_parts": [{"c": c, "w": words_in(view)} for c, view in parts] or None}

    def reindex(self, rtype: str, stamp: str) -> int:
        """Rewrite the search words of ``rtype``'s records indexed under another stamp (their type's data classes changed,
        or what it keeps out of a search). Returns how many were rewritten."""
        n = 0
        for row in self.db.records.find({"type": rtype, "ix": {"$ne": stamp}}, fields=["data"]):
            self.db.records.set(row["_id"], self._indexed(row["data"]))
            n += 1
        return n

    def create(self, rtype, data, *, key=None, workflow=None, assignee=None, reporter=None, kept=None, version=1, rank=None):
        """A new record. It is given its key here (ENG-12: its type's key and the next number in that type, never
        reused), in the transaction of the write that makes it: a write undone gives its number back. ``key``: the
        key it keeps instead (a record moved to another type of its family, which shares its key and counter).
        ``workflow``: the workflow it follows from now on (``Hub.type_for``), whatever its type names later.
        ``assignee``: who has it (``nova/assignees.py``), unless the field its type names for that says who. ``reporter``: who
        asked for it (``nova/reporters.py``).
        ``kept``: the mark of a record converted from one made of a kept answer (``mark_kept``), carried over; data
        never sets it. ``version``: the number it is made at, when its history goes on from earlier versions (a record
        whose kind was changed: ``Hub.convert_record``). ``rank``: its place in the order under its parent (``meta.rank``,
        ``nova/ranks.py``), None where nobody put them in order."""
        rec, row = self._new_row(rtype, data, key=key, workflow=workflow, assignee=assignee, reporter=reporter, kept=kept,
                                 version=version, rank=rank)
        self.db.records.insert(row)
        return rec

    def create_many(self, rows: list[tuple[str, dict, dict]]) -> list[dict]:
        """``create`` of several records in one write, each ``(type, data, given)``, with what ``create`` takes by name in ``given``
        (``assignee``, ``reporter``; not ``key``): they are all made or none is. The keys of a type are taken together."""
        want: dict[str, int] = {}
        for rtype, data, _ in rows:
            if code := self.key_fn(rtype, {**data, "resourceType": rtype}):
                want[code] = want.get(code, 0) + 1
        last = {code: self.db.next_seq(f"key:{code}", n) - n for code, n in want.items()}
        out = []
        for rtype, data, given in rows:
            key = None
            if code := self.key_fn(rtype, {**data, "resourceType": rtype}):
                last[code] += 1
                key = f"{code}-{last[code]}"
            out.append(self._new_row(rtype, data, key=key, **given))
        self.db.records.insert_many([row for _, row in out])
        return [rec for rec, _ in out]

    def _new_row(self, rtype, data, *, key=None, workflow=None, assignee=None, reporter=None, kept=None, version=1, rank=None) -> tuple[dict, dict]:
        """A new record (``create``) and the row it is kept as."""
        rec = {**data, "resourceType": rtype, "id": data.get("id") or new_id()}
        kept = self._model_mark() or kept
        rec["meta"] = {"versionId": str(version), "lastUpdated": utcnow(), **({"kept": kept} if kept else {})}
        if workflow:
            rec["meta"]["workflow"] = workflow
        assignee = self.assignee_fn(rec) or assignee
        if assignee:
            rec["meta"]["assignee"] = assignee
        if rank:
            rec["meta"]["rank"] = rank
        if reporter:
            rec["meta"]["reporter"] = reporter
        code, kn = self.key_fn(rtype, rec), None
        if key:
            kn = int(key.rsplit("-", 1)[1])
            rec["meta"]["key"] = key
        elif code:
            kn = self.db.next_seq(f"key:{code}")
            rec["meta"]["key"] = f"{code}-{kn}"
        return rec, {"_id": f"{rtype}/{rec['id']}", "type": rtype, "id": rec["id"],
                     "key": rec["meta"].get("key"), "kn": kn, **({"workflow": workflow} if workflow else {}),
                     **({"assignee": assignee} if assignee else {}), **({"reporter": reporter} if reporter else {}),
                     **self._numbered(rtype, rec), **self.scope_fn(rec), **self.limit_fn(rec), **self._by_model(),
                     "subject": self.subject_fn(rec), "data": rec, "version": version,
                     "updated_at": stamped(), **self._indexed(rec)}

    def _model_mark(self) -> dict | None:
        """The mark of an agent's words for a record a model writes for a person (``nova/acting.py``), or None."""
        got = acting.current()
        if not got:
            return None
        row = self.db.members.get(got[0]) or {}
        return {"by": f"{row.get('name') or got[0]} ({got[1]})"[:80], "at": utcnow(), "outside": True, "model": True}

    def _by_model(self) -> dict:
        """What a row keeps of a write by a model, or by work a model set going (``by_model``: the client). Any other
        write leaves what the row has: only a person's own takes it off (``person_acted``)."""
        client = acting.cause()
        return {"by_model": client} if client else {}

    def changed_by_model(self, ref: str | None) -> str | None:
        """The model client that changed the record ``ref`` with no person's write or retry since, or None. The clock
        does not put such a record into force (``Engine.recheck_waits``, a scheduled sweep)."""
        row = self.db.records.find_one({"_id": ref}, fields=["by_model"]) if ref else None
        return (row or {}).get("by_model")

    def person_acted(self, ref: str) -> None:
        """A person wrote the record, or tried its failed step again: a model's change to it is theirs now."""
        self.db.records.update({"_id": ref, "by_model": {"$exists": True}}, {"$unset": {"by_model": ""}})

    def pin(self, rtype: str, rid: str, workflow: str) -> None:
        """The workflow a record follows from now on, with no new version: the record says nothing different."""
        self.db.records.update({"_id": f"{rtype}/{rid}"},
                               {"$set": {"workflow": workflow, "data.meta.workflow": workflow}})

    def moved_over(self, rtype: str, rid: str, *, key: str | None = None, workflow: str | None = None, then: str | None = None) -> None:
        """What a record is given by the space it was moved to (``nova/move_space.py``), with no new version: its ``key``, the ``workflow`` it
        follows from now on, and the one it follows from its next change on (``then``, ``meta.then_workflow``; None: it goes on with
        the one it has)."""
        put = {**({"key": key, "kn": int(key.rsplit("-", 1)[1]), "data.meta.key": key} if key else {}),
               **({"workflow": workflow, "data.meta.workflow": workflow} if workflow else {}),
               **({"data.meta.then_workflow": then} if then else {})}
        self.db.records.update({"_id": f"{rtype}/{rid}"}, {**({"$set": put} if put else {}),
                                                           **({} if then else {"$unset": {"data.meta.then_workflow": ""}})})

    def give_workflow(self, rtype: str, workflow: str) -> int:
        """Give every record of ``rtype`` that holds no workflow this one, as ``pin`` does. How many were given it."""
        return self.db.records.update({"type": rtype, "workflow": None},
                                      {"$set": {"workflow": workflow, "data.meta.workflow": workflow}}, many=True)

    def assign(self, rtype: str, rid: str, member: str) -> None:
        """Who has a record from now on, with no new version: the record says nothing different (``nova/assignees.py``). An agent
        that was asked beside whoever had it is there no more."""
        self.db.records.update({"_id": f"{rtype}/{rid}"}, {"$set": {"assignee": member, "data.meta.assignee": member},
                                                           "$unset": {"data.meta.agent": ""}})

    def draft_by(self, rtype: str, rid: str, agent: str | None) -> None:
        """The agent asked to write a draft beside whoever has the record (``meta.agent``, ``nova/agent_drafts.py``), or None: nobody
        is. No new version: the record says nothing different."""
        self.db.records.update({"_id": f"{rtype}/{rid}"},
                               {"$set": {"data.meta.agent": agent}} if agent else {"$unset": {"data.meta.agent": ""}})

    def report(self, rtype: str, rid: str, member: str) -> None:
        """Who asked for a record, with no new version (``nova/reporters.py``)."""
        self.db.records.update({"_id": f"{rtype}/{rid}"}, {"$set": {"reporter": member, "data.meta.reporter": member}})

    def mark_kept(self, rtype: str, rid: str, mark: dict) -> bool:
        """Mark a record as made of an agent's kept words (``meta.kept``: ``{by, at, outside}``, ``nova/keep.py``). Only
        the core calls this: no form, tool or write's data reaches ``meta``, and every later version carries the mark
        (``update``). No new version: the record's words are the same."""
        return bool(self.db.records.update({"_id": f"{rtype}/{rid}"}, {"$set": {"data.meta.kept": dict(mark)}}))

    def mark_unread(self, rtype: str, rid: str, mark: dict | None) -> bool:
        """Say that an agent wrote into a record and nobody has read it (``meta.unread``, ``nova/agent_writes.py``), or take that off (None).
        Only the core calls this, as :meth:`mark_kept`; every later version carries it. No new version."""
        ops = {"$set": {"data.meta.unread": dict(mark)}} if mark else {"$unset": {"data.meta.unread": ""}}
        return bool(self.db.records.update({"_id": f"{rtype}/{rid}"}, ops))

    def set_deleted(self, rtype: str, rid: str, mark: dict | None) -> bool:
        """Mark a record as deleted (``meta.deleted``: ``{at, by, why}``), or take the mark off (None: restored). Only the core
        calls this (``Hub.delete_record``, ``Hub.restore_record``). No new version: nothing the record says changes, and
        nothing is erased."""
        ops = {"$set": {"data.meta.deleted": dict(mark)}} if mark else {"$unset": {"data.meta.deleted": ""}}
        return bool(self.db.records.update({"_id": f"{rtype}/{rid}"}, ops))

    def _numbered(self, rtype: str, rec: dict) -> dict:
        number, of = self.number_fn(rtype, rec) or (None, None)
        return {"number": number, "number_of": of}

    def give_series(self) -> int:
        """Name the series of each numbered record kept before numbers were kept with their series (``number_of``).
        Returns how many were named."""
        n = 0
        for row in self.db.records.find({"number": {"$type": "string"}, "number_of": {"$exists": False}},
                                        fields=["type", "data"]):
            self.db.records.set(row["_id"], self._numbered(row["type"], row["data"]))
            n += 1
        return n

    def give_scopes(self, chunk: int = 500, types=None) -> int:
        """Give every record of a scoped type (``types``: of these types only) its ``scope`` column, in chunks, and take it off a record of a type
        that no longer has one. Returns how many rows were written."""
        n = 0

        def put(row):
            nonlocal n
            want = self.scope_fn(row["data"], strict=True)
            have = {k: row[k] for k in _SCOPE_COLUMNS if k in row}
            if want != have:
                gone = {k: "" for k in have if k not in want}
                self.db.records.update({"_id": row["_id"]}, {**({"$set": want} if want else {}),
                                                              **({"$unset": gone} if gone else {})})
                n += 1
        last = ""
        while True:  # in the order of the ids: no chunk is read twice and none holds the whole collection
            rows = self.db.records.find({"_id": {"$gt": last}, **({"type": {"$in": sorted(types)}} if types else {})},
                                        sort=[("_id", 1)], limit=chunk, fields=["type", "data", *_SCOPE_COLUMNS])
            if not rows:
                return n
            for row in rows:
                put(row)
            last = rows[-1]["_id"]

    def scope_disagreements(self, chunk: int = 500) -> list[str]:
        """The refs of records whose scope columns say something other than their record does (``verify``)."""
        out, last = [], ""
        while True:
            rows = self.db.records.find({"_id": {"$gt": last}}, sort=[("_id", 1)], limit=chunk,
                                        fields=["type", "data", *_SCOPE_COLUMNS])
            if not rows:
                return out
            for row in rows:
                want = self.scope_fn(row["data"], strict=True)
                if want != {k: row[k] for k in _SCOPE_COLUMNS if k in row}:
                    out.append(row["_id"])
            last = rows[-1]["_id"]

    def by_key(self, key: str) -> dict | None:
        """The record with this key (ENG-12), or None."""
        row = self.db.records.find_one({"key": key}, fields=["data"])
        return row["data"] if row else None

    def give_keys(self) -> int:
        """Give a key to every record that has none (made before records had keys), in the order they were made (their
        first versions' times). Returns how many were keyed."""
        todo = []
        for row in self.db.records.find({"key": None}, fields=["type", "id", "data"]):
            code = self.key_fn(row["type"], row["data"])
            if code:
                first = self.db.record_versions.find_one({"type": row["type"], "id": row["id"]}, sort="version",
                                                         fields=["at"])
                todo.append(((first or {}).get("at") or "", row["_id"], code))
        for _, _id, code in sorted(todo):
            kn = self.db.next_seq(f"key:{code}")
            self.db.records.update({"_id": _id}, {"$set": {"key": f"{code}-{kn}", "kn": kn, "data.meta.key": f"{code}-{kn}"}})
        return len(todo)

    def read(self, rtype, rid):
        row = self.db.records.get(f"{rtype}/{rid}")
        if row is None and rtype in self.renames():
            row = self.db.records.get(f"{self.renames()[rtype]}/{rid}")
        if row is None and rtype in self.split():
            row = next((r for r in self.db.records.get_many([f"{t}/{rid}" for t in self.split()[rtype]]) if r is not None), None)
        return row["data"] if row else None

    def read_many(self, refs):
        """The records at these addresses ("Type/id"), by address, in one read; one that does not exist is left out."""
        out, split = {}, self.split()
        refs = sorted(set(refs))
        # (one named by the type of them all is looked for as each of the types under it, in the same read)
        under = {f"{t}/{r.split('/', 1)[1]}": r for r in refs if r.split("/", 1)[0] in split for t in split[r.split("/", 1)[0]]} if split else {}
        names = sorted({*refs, *under})
        for i in range(0, len(names), 1000):
            for row in self.db.records.find({"_id": {"$in": names[i:i + 1000]}}, fields=["_id", "data"]):
                out.update({r: row["data"] for r in (row["_id"], under.get(row["_id"])) if r is not None})
        out = {r: out[r] for r in refs if r in out}
        renames = self.renames()
        if renames:  # a ref from before a module renamed the type
            asked = {r: f"{renames[r.split('/', 1)[0]]}/{r.split('/', 1)[1]}" for r in refs
                     if r not in out and r.split("/", 1)[0] in renames}
            for i in range(0, len(asked), 1000):
                names = list(asked.values())[i:i + 1000]
                for row in self.db.records.find({"_id": {"$in": names}}, fields=["_id", "data"]):
                    out.update({r: row["data"] for r, n in asked.items() if n == row["_id"]})
        return out

    def update(self, rtype, rid, data, *, key=None, workflow=None, assignee=None, reporter=None, kept=None, rank=_AS_IT_IS):
        """Replace a record. It keeps its key, unless ``key`` gives it another (a record moved to the scope that
        keys it otherwise), which is then its key from this version on. ``workflow``: the workflow the record
        follows from now on (``Hub._hand_over``); else it keeps its own. It stays with whoever has it, unless the write
        names someone else in the field its type names for that; ``assignee``: who has one that is with nobody yet. Who
        asked for it stays, too (``reporter``: of one that says nobody). It
        keeps its ``meta.kept`` mark (``mark_kept``) too, whoever writes it; ``kept``: the mark of a record converted into this one, which then has it. ``rank``: its place
        in the order under the parent this write moves it to, or None there; else it keeps the one it has."""
        with self.db:
            row = self.db.records.get(f"{rtype}/{rid}")
            if not row:
                raise KeyError(f"{rtype}/{rid}")
            version = row["version"] + 1
            key_kept = key or row.get("key")
            follows = workflow or row.get("workflow")
            named = self.assignee_fn(new := {**data, "resourceType": rtype})
            has = named if named and named != self.assignee_fn(row["data"]) else row.get("assignee") or named or assignee
            asked = row.get("reporter") or reporter
            marked = self._model_mark() or kept or ((row.get("data") or {}).get("meta") or {}).get("kept")
            drafts = ((row.get("data") or {}).get("meta") or {}).get("agent")
            unread = ((row.get("data") or {}).get("meta") or {}).get("unread")
            deleted = ((row.get("data") or {}).get("meta") or {}).get("deleted")   # only an upgrade writes a deleted record
            if rank is _AS_IT_IS:
                rank = ((row.get("data") or {}).get("meta") or {}).get("rank")
            then = ((row.get("data") or {}).get("meta") or {}).get("then_workflow")
            rec = {**new, "id": rid, "meta": {"versionId": str(version), "lastUpdated": utcnow(),
                                                                      **({"key": key_kept} if key_kept else {}),
                                                                      **({"workflow": follows} if follows else {}),
                                                                      **({"assignee": has} if has else {}),
                                                                      **({"reporter": asked} if asked else {}),
                                                                      **({"agent": drafts} if drafts else {}),
                                                                      **({"kept": marked} if marked else {}),
                                                                      **({"unread": unread} if unread else {}),
                                                                      **({"rank": rank} if rank else {}),
                                                                      **({"then_workflow": then} if then and then != follows else {}),
                                                                      **({"deleted": deleted} if deleted else {})}}
            self.db.records.set(row["_id"], {"data": rec, "subject": self.subject_fn(rec), "version": version,
                                             **({"key": key, "kn": int(key.rsplit("-", 1)[1])} if key else {}),
                                             **({"workflow": follows} if follows else {}),
                                             **({"assignee": has} if has else {}), **({"reporter": asked} if asked else {}),
                                             **self._numbered(rtype, rec), **self.scope_fn(rec), **self._by_model(),
                                             "updated_at": stamped(), **self._indexed(rec)})
            return rec

    def restate_many(self, written: list[tuple[dict, dict, int]]) -> None:
        """Replace several records in one write, each ``(its row, the record as it is from now, its version)``: their state and the
        workflow they follow, moved by a change of a workflow (``nova/state_moves.py``)."""
        self.db.records.set_each({row["_id"]: {"data": rec, "subject": self.subject_fn(rec), "version": version,
                                               "workflow": rec["meta"]["workflow"], **self.scope_fn(rec), **self._by_model(),
                                               "updated_at": stamped(), **self._indexed(rec)} for row, rec, version in written})

    def place(self, rtype, rid, data, *, rank=None):
        """Replace where a record is kept, and nothing of what it says: ``data`` is the record as it is now, with its place links
        changed. It keeps its version, its ``meta`` and the time it was last changed, and makes no version: where a record is
        kept is not part of its content. What is read from the record (its subject, scope and search words) is read again.
        ``rank``: its place in the order there (``meta.rank``); None: it has none, whatever it had where it was."""
        with self.db:
            row = self.db.records.get(f"{rtype}/{rid}")
            if not row:
                raise KeyError(f"{rtype}/{rid}")
            meta = {k: v for k, v in ((row.get("data") or {}).get("meta") or {}).items() if k != "rank"}
            rec = {**data, "resourceType": rtype, "id": rid, "meta": {**meta, **({"rank": rank} if rank else {})}}
            self.db.records.set(row["_id"], {"data": rec, "subject": self.subject_fn(rec), **self.scope_fn(rec),
                                             **self._indexed(rec)})
            return rec

    def rank(self, given: dict[str, dict]) -> None:
        """Give records their places in the order under their parent: ``{"Type/id": {"in", "at"}}`` (``meta.rank``). Only the core
        calls this. No new version, and the time they were last changed stays: nothing they say changes."""
        self.db.records.set_each({ref: {"data.meta.rank": rank} for ref, rank in given.items()})

    def _filter(self, rtype, subject, text, field, since, until, visible, plain, match, reach, joins,
                by_hand=None, aside=False) -> tuple[dict, dict | None]:
        """The database filter of a search or a count and, when it joins other records (``joins``), the condition to
        meet after the joins (``match``, which reads what they bring); else ``match`` is in the filter itself. A deleted
        record (``set_deleted``) is left out unless ``aside``. ``by_hand``: ``(found, not found)``, the records whose words
        the index cannot answer for this reader (it holds a draft they are not shown, or what is withheld from them),
        looked at by the hub."""
        flt: dict = {} if aside else {"data.meta.deleted": None}
        renames = self.renames() if rtype else {}
        if renames:  # a type asked for by the id it had before a module renamed it
            rtype = renames.get(rtype, rtype) if isinstance(rtype, str) else list(dict.fromkeys(renames.get(t, t) for t in rtype))
        if isinstance(rtype, str) and rtype in (split := self.split()):   # whose records are those of the types under it
            rtype = [rtype, *split[rtype]]
        if rtype:  # a type, or several (a type and those under it)
            flt["type"] = rtype if isinstance(rtype, str) else rtype[0] if len(rtype) == 1 else {"$in": list(rtype)}
        if subject:
            flt["subject"] = subject
        words = search_words(text)
        if words:
            # every word starts a word of the record, folded as the record is: "helene" finds "Hélène"
            if visible is None:
                flt["$and"] = [{"words": _prefix(w)} for w in words]
            else:
                seen = sorted(set(visible) | {"_"})
                flt["$and"] = [{"$or": [{"type": {"$in": sorted(plain or [])}, "search_parts": None, "words": _prefix(w)},
                                        {"search_parts": {"$elemMatch": {"c": {"$in": seen}, "w": _prefix(w)}}}]}
                               for w in words]
            if by_hand and (by_hand[0] or by_hand[1]):
                yes, no = (sorted(refs) for refs in by_hand)
                flt["$and"] = [{"$or": [{"_id": {"$in": yes}}, {"$and": [*flt["$and"], {"_id": {"$nin": no}}]}]}]
        if field and (since or until):
            if not FIELD.fullmatch(field):
                raise ValueError(f"cannot search by {field!r}")
            rng = {}
            if since:
                rng["$gte"] = since
            if until:
                rng["$lt"] = until
            flt[f"data.{field}"] = rng
        after = None
        if match is not None:
            if joins:
                after = match
            else:
                flt["$expr"] = match
        if reach:
            flt = {"$and": [flt, reach]} if flt else dict(reach)
        return flt, after

    def search(self, rtype=None, *, subject=None, limit=200, text=None, field=None, since=None, until=None,
               offset=0, visible=None, plain=None, match=None, order=None, reach=None, joins=None, max_ms=None,
               by_hand=None, aside=False):
        """``aside``: with the deleted records, which every search and count leaves out otherwise. ``reach``: a database condition (``Reach.filter``) every record must meet, ANDed into the query itself, so
        a record out of the reader's reach is never read and offsets, limits and counts leave it out.
        ``visible`` (with ``plain``): the reader may not read some fields' data classes. Each word must then be
        in a part of the record they may read: one with a data class in ``visible``, or a record of a type in
        ``plain`` (whose fields have no classes of their own). A hidden field's value never matches. ``offset``:
        skip that many (a page further on), counted in the database. ``match``: a database condition (an aggregation
        expression over the stored document, ``nova/listing.py``) every record must meet; ``order``: ``{"_k": the
        sort key's expression, "dir": 1 or -1, "text": true when the key is text, which then sorts with the numbers in it by
        value, "then": [the same, for the keys after it]}``, in place of newest first (records with no key last either
        way). ``joins``: pipeline stages that bring in records a reference names (``Pipeline._hop``), run before
        ``match``, which then reads them. ``max_ms``: the longest the database may work on it; past that, ``TooCostly``.
        ``by_hand``: see ``_filter``."""
        flt, after = self._filter(rtype, subject, text, field, since, until, visible, plain, match, reach, joins, by_hand, aside)
        try:
            if order is not None or joins:
                stages: list[dict] = [{"$match": flt}, *(joins or [])]
                if after is not None:
                    stages.append({"$match": {"$expr": after}})
                if order is not None:
                    keys = [order, *(order.get("then") or [])]
                    stages.append({"$set": {f"_k{i}": k["_k"] for i, k in enumerate(keys)}})
                    stages.append({"$set": {"_n": {"$cond": [{"$eq": ["$_k0", None]}, 1, 0]}}})
                    stages.append({"$sort": {"_n": 1, **{f"_k{i}": k["dir"] for i, k in enumerate(keys)},
                                             "updated_at": -1, "_id": 1}})
                else:
                    stages.append({"$sort": {"updated_at": -1, "_id": 1}})
                if offset:
                    stages.append({"$skip": offset})
                if limit:
                    stages.append({"$limit": limit})
                text_sort = order is not None and any(k.get("text") for k in [order, *(order.get("then") or [])])
                return [r["data"] for r in self.db.records.aggregate(stages + [{"$project": {"data": 1}}],
                                                                     collation=COLLATION if text_sort else None,
                                                                     max_ms=max_ms)]
            return [r["data"] for r in self.db.records.find(flt, sort=[("updated_at", -1)], limit=limit,
                                                             skip=offset or 0, fields=["data"], max_ms=max_ms)]
        except ExecutionTimeout as exc:
            raise TooCostly(max_ms) from exc

    def count(self, rtype=None, *, subject=None, reach=None, text=None, visible=None, plain=None, match=None,
              joins=None, max_ms=None, by_hand=None, aside=False) -> int:
        """How many records the same query as :meth:`search` finds (a type or several, a subject, ``reach``, and the
        ``text``, ``match`` and ``joins`` of a search), counted in the database, so a count beside a list is the list's own."""
        flt, after = self._filter(rtype, subject, text, None, None, None, visible, plain, match, reach, joins, by_hand, aside)
        try:
            if joins:
                stages = [{"$match": flt}, *joins, *([{"$match": {"$expr": after}}] if after is not None else []),
                          {"$count": "n"}]
                got = self.db.records.aggregate(stages, max_ms=max_ms)
                return got[0]["n"] if got else 0
            return self.db.records.count(flt, max_ms=max_ms)
        except ExecutionTimeout as exc:
            raise TooCostly(max_ms) from exc

    def grouped(self, rtype, stages: list[dict], *, reach=None, text=None, visible=None, plain=None, match=None,
                joins=None, max_ms=None, by_hand=None, aside=False) -> list[dict]:
        """The rows the pipeline ``stages`` make of the records :meth:`count` would count, worked out in the database."""
        flt, after = self._filter(rtype, None, text, None, None, None, visible, plain, match, reach, joins, by_hand, aside)
        try:
            return self.db.records.aggregate([{"$match": flt}, *(joins or []),
                                              *([{"$match": {"$expr": after}}] if after is not None else []), *stages], max_ms=max_ms)
        except ExecutionTimeout as exc:
            raise TooCostly(max_ms) from exc


class TooCostly(Exception):
    """A search ran past the time the database was given for it (``max_ms``): the caller says so and keeps what it has."""

    def __init__(self, max_ms: int | None = None):
        super().__init__(f"the search took longer than {max_ms} ms" if max_ms else "the search took too long")
        self.max_ms = max_ms


FIELD = re.compile(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)*")


def words_of(text: str | None) -> list[str]:
    """The words of a search, folded as ``fold`` folds a record (at most eight)."""
    return [w for w in fold(text or "").split() if w][:8]


def _in_range(value, since, until) -> bool:
    v = str(value or "")
    return bool(v) and (not since or v >= since) and (not until or v < until)
