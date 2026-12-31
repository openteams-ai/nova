"""The hub's storage: a MongoDB database (a replica set: transactions need one; one node will do), files in GridFS.

``store["members"]`` (or ``store.members``) is a collection with a small, explicit set of methods. Writes are
grouped with ``with store:``, which nests. The outermost block is one MongoDB transaction. MongoDB has no savepoints,
so an inner block keeps a log of every document it changed, as it was before; if the inner block raises, the log is
played back, newest first, inside the same transaction, and the work around it stands. That is how a failed
automation step leaves nothing behind while the step's failure is still recorded. ``surviving`` writes something that
must outlast a rollback: the track's record of a refusal.

Every operation holds the store's lock: one writer at a time in a hub process, so the track's chain and the counters
never race within it. Across processes (the server, and a CLI export, verify or tick beside it) the outermost block
first takes the database's writer lease (``locks``/"writer", outside the transaction): a second process waits for the
first one's transaction to end instead of failing on its writes. The lease names its holder's host and process, so a
process that died holding it is noticed at once on the same host, and every lease expires (twice MongoDB's transaction
lifetime limit), so a holder on another host that died is waited out, never forever.

A transaction can still fail for a reason that goes away (MongoDB's TransientTransactionError: a failover, a write
conflict with something outside the hub): the store raises ``Transient`` and marks the transaction lost, so a block
that catches it cannot go on writing into a transaction that is gone. ``atomic(fn)`` runs ``fn`` as a whole
transaction and runs it again, a few times with a growing pause, when it was ``Transient``; it is for units of work
that only write to the database (a block that also sends a message or writes a file must not run twice). A commit
whose result is unknown is committed again, which MongoDB makes safe.

A collection named in ``store.memoized`` (read on every write, written rarely: the hub's definitions and settings) is read
once in a transaction: a transaction reads one snapshot, so the same read gives the same rows until the transaction writes
to that collection, which forgets what was read of it (as does an inner block undone). A collection named in
``store.memoized_gets`` (the records) has only its reads of one document by its id kept so, since a write's checks read the
same few again and again. Outside a transaction every read goes to the database, where another process may have changed it,
except in a request that only reads (``reads_once``: a page): its reads of those collections, of the rows asked for by their
id too (``read_once_gets``: a run, a member, a record), are made once and kept for the request, and forgotten by this
thread's first write to the collection. A page that names three hundred records asked for the same few rows thousands of times.

A collection named in ``store.cached`` (``cache()``: the definitions, the settings, roles, data classes and who may do what) is also kept for the whole
process, between transactions and requests, and never served stale. The database holds a counter for each of them, in
``cache_gens`` (``{_id: <collection>, gen: n, tok: <random>}``). Every write to a cached collection raises its counter in the
same transaction (a write outside one raises it right after), so a rolled-back write raises nothing and a committed one can
never be seen without it. A transaction reads all the counters once (its first read of a cached collection, inside its
snapshot), a request that only reads does so at its first (``reads_once``), and what is kept is keyed by the collection, the
counter and the read: the rows a snapshot sees are those its counters name, and an older snapshot never gets newer rows. Only
committed rows are kept: a transaction that wrote a collection neither takes the process's copy of it nor adds to it, and a
request that only reads adds a read only when the counter is still the one it began with. Each read is given its own copy.
The last two counters of a collection are kept (``_Shared``), within a bound on the whole. Outside any transaction or request
every read goes to the database (an agent's step is a request for these only: ``reads_once(cached_only=True)``; it goes on for a
while, so it reads them again once the definitions in force have changed: ``steps_read_anew``). ``counters()`` gives them all in
one read, by which a process sees that another wrote to any of them. A collection with no counter (never written through the store) is never kept, and what
writes around the store (``cli`` loads, ``seed``'s drops, a test restoring a snapshot) calls ``forget_cache``.

``get_many(ids)`` reads several documents by id in one ``$in`` query, through the same memos and process copy as ``get``. A
transaction holds the plain inserts it makes to a collection of ``store.grouped`` (events, runs, items, tuples) and sends them in one
``insert_many``: before any read, update or delete of that collection (and before an ``aggregate``, which may read any), and before
the commit, so it always reads its own writes. A row's undo, ``on_write``, the counter bump and the memo's forgetting happen when it
is inserted, as before; a block that is undone takes back what it holds without sending it. A duplicate key in a group is raised at
the read or the commit that sends it (``DuplicateKey``; in ``dup_lost``, the track's events, ``Transient``, as another writer's append
was).
"""

from __future__ import annotations

import collections
import contextlib
import contextvars
import math
import os
import random
import re
import secrets
import socket
import threading
import time
from datetime import datetime, timezone

import gridfs
import pymongo
from pymongo import ReturnDocument, UpdateOne
from pymongo.errors import BulkWriteError, DuplicateKeyError, PyMongoError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from . import clock, decimals

ASC, DESC = pymongo.ASCENDING, pymongo.DESCENDING

DEFAULT_URI = "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true"


class DuplicateKey(Exception):
    """A document with that ``_id`` (or a unique field) is there already."""


class Transient(Exception):
    """The transaction was lost for a reason that goes away (another writer, a failover): run the work again."""


TOO_MUCH = ("too much for one go: it was not done within the time the database keeps one change open, so nothing was changed. "
            "Do it in smaller parts")


class TooLong(Transient):
    """The transaction was lost because it outlived what the database gives one: running it again would take as long, so it is not
    run again. Its message is :data:`TOO_MUCH`, for whoever asked for it."""

    def __init__(self, message: str = TOO_MUCH):
        super().__init__(message)


class Shut(Exception):
    """Everyone is locked out while Nova is upgraded, or while something else is done that takes that (``nova/lockout.py``). ``doing``: what,
    as a sentence's beginning."""

    def __init__(self, mark: dict | None = None):
        self.doing = (mark or {}).get("doing") or "Nova is being upgraded"
        super().__init__(f"{self.doing}, since {mark['at']}" if mark and mark.get("at") else "Nova was upgraded meanwhile")


class TooMuch(Exception):
    """The transaction wrote more than it was to (``Store.at_most``): nothing of it is kept."""


class Tally:
    """What a transaction has written of what takes long (``Store.at_most``)."""

    def __init__(self, most: float, seconds: float, but=()):
        self.most, self.until, self.but, self.done, self.types = most, time.monotonic() + seconds, frozenset(but), 0.0, set()
        self.over = False

    @property
    def late(self) -> bool:
        return time.monotonic() > self.until


WRITE_CONFLICT, NO_SUCH_TRANSACTION = 112, 251


def is_transient(exc: BaseException) -> bool:
    if isinstance(exc, Transient):
        return True
    if not isinstance(exc, PyMongoError):
        return False
    return exc.has_error_label("TransientTransactionError") or getattr(exc, "code", None) in (
        WRITE_CONFLICT, NO_SUCH_TRANSACTION)


def utcnow() -> str:
    return clock.instant().replace(microsecond=0).isoformat().replace("+00:00", "Z")


# Runs, newest or oldest first. ``created_at`` is whole seconds, and the runs one move starts (a review and the notice
# to a record's followers) share a second, so ``n``, the run's number in the order it was made, breaks the tie.
RUNS_NEWEST = [("created_at", -1), ("n", -1)]
RUNS_OLDEST = [("created_at", 1), ("n", 1)]


def _sort(sort) -> list[tuple[str, int]]:
    if not sort:
        return []
    if isinstance(sort, str):
        return [(sort, ASC)]
    if isinstance(sort, tuple) and len(sort) == 2 and isinstance(sort[1], int):
        return [sort]
    return [(s, ASC) if isinstance(s, str) else (s[0], s[1]) for s in sort]


def _clone(x):
    """A copy of what the database gave (dicts and lists all the way down; everything else it holds is not changed in
    place), a good deal quicker than ``copy.deepcopy``, for the reads a transaction or a page keeps and gives again."""
    if isinstance(x, dict):
        return {k: _clone(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_clone(v) for v in x]
    return x


def _ids(flt) -> list | None:
    """The one id a filter names (``{"_id": x}`` and nothing else), so a write by it changes that document only; None for any other."""
    if isinstance(flt, dict) and len(flt) == 1 and "_id" in flt:
        x = flt["_id"]
        if isinstance(x, (str, int)) and not isinstance(x, bool):
            return [x]
    return None


def _get(doc, path: str):
    for part in path.split("."):
        if not isinstance(doc, dict):
            return None
        doc = doc.get(part)
    return doc


def _guarded(fn):
    """A MongoDB error that loses the transaction marks it lost and is raised as ``Transient``."""
    def run(self, *a, **k):
        try:
            return fn(self, *a, **k)
        except PyMongoError as exc:
            if is_transient(exc) and self.store._lost():
                raise Transient(str(exc)) from exc
            raise
    run.__name__, run.__doc__ = fn.__name__, fn.__doc__
    return run


_MISS = object()


class _Shared:
    """What the process has read of the cached collections, whichever ``Store`` read it: ``{(database, collection, version,
    read): rows}`` where the version is the counter (``cache_gens``) the rows were read under. The last ``KEEP`` versions of
    each collection stay, and ``MAX`` reads in all (least recently used out first)."""
    KEEP, MAX = 2, 40000

    def __init__(self):
        self.lock = threading.RLock()
        self.rows: collections.OrderedDict = collections.OrderedDict()
        self.versions: dict[tuple, list] = {}   # (database, collection) -> versions held, newest first
        self.keys: dict[tuple, set] = {}        # (database, collection, version) -> the reads held

    def get(self, db, coll, ver, read):
        with self.lock:
            k = (db, coll, ver, read)
            got = self.rows.get(k, _MISS)
            if got is not _MISS:
                self.rows.move_to_end(k)
            return got

    def put(self, db, coll, ver, read, value) -> None:
        with self.lock:
            held = self.versions.setdefault((db, coll), [])
            if ver in held:
                held.remove(ver)
            held.insert(0, ver)
            while len(held) > self.KEEP:
                self._drop_version(db, coll, held.pop())
            self.rows[(db, coll, ver, read)] = value
            self.rows.move_to_end((db, coll, ver, read))
            self.keys.setdefault((db, coll, ver), set()).add(read)
            while len(self.rows) > self.MAX:
                (d, c, v, r), _ = self.rows.popitem(last=False)
                self.keys.get((d, c, v), set()).discard(r)

    def _drop_version(self, db, coll, ver) -> None:
        for r in self.keys.pop((db, coll, ver), ()):
            self.rows.pop((db, coll, ver, r), None)

    def forget(self, db=None, name=None) -> None:
        """Everything (or everything of one database, by its ``(uri, name)`` or just its name): what was written around the
        store."""
        with self.lock:
            if db is None and name is not None:
                for k in {k[0] for k in list(self.rows) + list(self.versions) + list(self.keys) if k[0][1] == name}:
                    self.forget(db=k)
                return
            if db is None:
                self.rows.clear(), self.versions.clear(), self.keys.clear()
                return
            for k in [k for k in self.rows if k[0] == db]:
                del self.rows[k]
            for d in (self.versions, self.keys):
                for k in [k for k in d if k[0] == db]:
                    del d[k]


SHARED = _Shared()
GENS = "cache_gens"
SHUT = "upgrade"     # among the counters, while everyone is locked out: whoever reads them is refused (``Shut``)
WAIT_SECONDS = 5.0   # from that mark to the first copy an upgrade makes: what was going on as it was set ends meanwhile
SIDE = "upgrade-"    # what the names of an upgrade's copies of the collections begin with


def _bumping(fn):
    """A write to a cached collection outside a transaction raises its counter when it is done (inside one, ``_wrote`` has
    raised it in the transaction already)."""
    def run(self, *a, **k):
        try:
            return fn(self, *a, **k)
        finally:
            if self.name in self.store.cached and not self.store.in_transaction():
                self.store._bump(self.name, None)
    run.__name__, run.__doc__ = fn.__name__, fn.__doc__
    return run


class Collection:
    def __init__(self, store: "Store", name: str):
        self.store, self.name = store, name
        self.c = store.db[name]

    # reads ---------------------------------------------------------------------------------------------------------
    def _read(self, key, load, gets: bool = False):
        """One read: the transaction's or request's own memo, then the process's (``cached`` collections), then ``load()``."""
        st = self.store
        memo = st._memo_of(self.name, gets=gets)
        if memo is not None and key in memo:
            return _clone(memo[key])
        ver = st._cache_ver(self.name)
        if ver is not None:
            hit = SHARED.get(st._dbid, self.name, ver, key)
            if hit is not _MISS:
                if memo is not None:
                    memo[key] = _clone(hit)
                return _clone(hit)
        got = load()
        if memo is not None:
            memo[key] = _clone(got)
        if ver is not None and st._cache_may_keep(self.name, ver):
            SHARED.put(st._dbid, self.name, ver, key, _clone(got))
        return got

    @_guarded
    def find(self, flt: dict | None = None, *, sort=None, limit: int | None = None, skip: int = 0,
             fields: list[str] | None = None, max_ms: int | None = None) -> list[dict]:
        """``max_ms``: the longest the database may work on it (``pymongo.errors.ExecutionTimeout`` past that)."""
        if limit == 0:
            return []
        key = ("find", repr(flt), repr(sort), limit, skip, tuple(fields) if fields else None, max_ms)

        def load():
            cur = self.c.find(flt or {}, {f: 1 for f in fields} if fields else None, session=self.store.session())
            # always a full order: the insertion order (_id for counters) breaks ties, so a page is the same each time
            # (for the ids ``nova.ids`` makes, _id ascending is the order the rows were made)
            order = _sort(sort)
            cur = cur.sort(order + ([("_id", ASC)] if all(f != "_id" for f, _ in order) else []))
            if skip:
                cur = cur.skip(skip)
            if limit is not None:
                cur = cur.limit(limit)
            if max_ms:
                cur = cur.max_time_ms(max_ms)
            return list(cur)
        with self.store.lock:
            self.store._flush(self.name)
            return self._read(key, load)

    def find_one(self, flt: dict | None = None, *, sort=None, fields: list[str] | None = None) -> dict | None:
        rows = self.find(flt, sort=sort, limit=1, fields=fields)
        return rows[0] if rows else None

    @_guarded
    def get(self, _id) -> dict | None:
        with self.store.lock:
            self.store._flush(self.name)
            return self._read(("get", _id), lambda: self.c.find_one({"_id": _id}, session=self.store.session()), gets=True)

    @_guarded
    def get_many(self, ids) -> list[dict | None]:
        """``get`` of each of ``ids``, in one query: a list as long as ``ids``, row for row in the order asked (an id asked twice
        gives its row twice), and ``None`` in the place of an id with no row (``None`` itself is no id and has none). It goes
        through what ``get`` does: a row the transaction's or request's memo, or the process's copy (``cache``), has is given
        from memory, only the rest is asked of the database (one ``$in``), and each row read is kept as ``get`` keeps it, so
        the ``get`` of it that follows costs nothing. Each row is its own copy."""
        ids = list(ids)
        st = self.store
        with st.lock:
            st._flush(self.name)
            memo = st._memo_of(self.name, gets=True)
            ver = st._cache_ver(self.name)
            got: dict = {}
            want: list = []
            for i in dict.fromkeys(i for i in ids if i is not None):
                key = ("get", i)
                if memo is not None and key in memo:
                    got[i] = memo[key]
                    continue
                hit = SHARED.get(st._dbid, self.name, ver, key) if ver is not None else _MISS
                if hit is not _MISS:
                    if memo is not None:
                        memo[key] = _clone(hit)
                    got[i] = hit
                else:
                    want.append(i)
            if want:
                rows = {r["_id"]: r for r in self.c.find({"_id": {"$in": want}}, session=st.session())}
                keep = ver is not None and st._cache_may_keep(self.name, ver)
                for i in want:
                    got[i] = row = rows.get(i)
                    if memo is not None:
                        memo[("get", i)] = _clone(row)
                    if keep:
                        SHARED.put(st._dbid, self.name, ver, ("get", i), _clone(row))
            return [_clone(got[i]) if i is not None else None for i in ids]

    def last_held(self) -> dict | None:
        """The newest document this transaction has inserted that is not yet sent to the database (``Store.grouped``), a copy. None where there
        is none: outside a transaction, and for a collection whose inserts are sent one by one."""
        with self.store.lock:
            waiting = self.store._pending_of(self.name)
            return _clone(waiting[-1]) if waiting else None

    def prefetch(self, ids) -> list[dict | None] | None:
        """The documents with these ids, read in one query and kept for the rest of the request (``Store.reads_once``), so
        the reads of each of them by its id that follow (``get``) cost none. Nothing outside such a request, and for a
        collection whose reads are not kept so (None, and no read). Otherwise ``get_many(ids)``."""
        with self.store.lock:
            self.store._flush(self.name)
            if self.store._memo_of(self.name, gets=True) is None:
                return None
            return self.get_many(ids)

    def exists(self, flt: dict | None = None) -> bool:
        return self.find_one(flt, fields=["_id"]) is not None

    @_guarded
    def count(self, flt: dict | None = None, *, max_ms: int | None = None) -> int:
        with self.store.lock:
            self.store._flush(self.name)
            return self._read(("count", repr(flt), max_ms), lambda: self.c.count_documents(
                flt or {}, session=self.store.session(), **({"maxTimeMS": max_ms} if max_ms else {})))

    @_guarded
    def distinct(self, field: str, flt: dict | None = None) -> list:
        with self.store.lock:
            self.store._flush(self.name)
            return self._read(("distinct", field, repr(flt)), lambda: sorted(
                self.c.distinct(field, flt or {}, session=self.store.session()), key=lambda v: (str(type(v)), v)))

    def max(self, field: str, flt: dict | None = None, default=None):
        row = self.find_one({**(flt or {}), field: {"$ne": None}} if field not in (flt or {}) else flt,
                            sort=[(field, DESC)], fields=[field])
        return _get(row, field) if row else default

    @_guarded
    def aggregate(self, pipeline: list[dict], collation: dict | None = None, max_ms: int | None = None) -> list[dict]:
        """``collation``: how the database compares text in a sort (``nova.natural.COLLATION``); ``max_ms``: the longest
        the database may work on it."""
        with self.store.lock:
            self.store._flush_all()  # a pipeline may read other collections too
            return list(self.c.aggregate(pipeline, session=self.store.session(),
                                         **({"collation": collation} if collation else {}),
                                         **({"maxTimeMS": max_ms} if max_ms else {})))

    # writes --------------------------------------------------------------------------------------------------------
    @_bumping
    @_guarded
    def insert(self, doc: dict) -> dict:
        if "_id" not in doc:
            raise ValueError(f"a document for {self.name} needs an _id")
        with self.store.lock:
            self.store._wrote(self.name, [doc["_id"]])
            if not self.store._defer(self.name, [doc]):  # else: sent with the others, before the collection is read or changed
                self.store._dup(lambda: self.c.insert_one(doc, session=self.store.session()))
            self.store._log(self.name, [(doc["_id"], None)])
            self.store._tallied(self.name, [doc["_id"]])
        return doc

    @_bumping
    @_guarded
    def insert_many(self, docs: list[dict]) -> list[dict]:
        """``insert`` of several documents in one round trip: one that is a duplicate refuses them all in a transaction, where the
        block undoes the rest."""
        if not docs:
            return docs
        if any("_id" not in d for d in docs):
            raise ValueError(f"a document for {self.name} needs an _id")
        with self.store.lock:
            self.store._wrote(self.name, [d["_id"] for d in docs])
            if not self.store._defer(self.name, docs):
                self.store._send(self.name, docs)
            self.store._log(self.name, [(d["_id"], None) for d in docs])
            self.store._tallied(self.name, [d["_id"] for d in docs])
        return docs

    @_bumping
    @_guarded
    def update(self, flt: dict, ops: dict, *, many: bool = False, upsert: bool = False) -> int:
        """How many documents matched (an upsert that inserted counts one)."""
        with self.store.lock:
            n = self._update(flt, ops, many, upsert)
            self.store._tallied(self.name, _ids(flt), n)
            return n

    def _update(self, flt: dict, ops: dict, many: bool, upsert: bool) -> int:
        with self.store.lock:
            self.store._wrote(self.name, _ids(flt))
            self.store._flush(self.name)
            s = self.store.session()
            if self.store.logging():
                before = list(self.c.find(flt, session=s, limit=0 if many else 1))
                if before:
                    ids = [d["_id"] for d in before]
                    self.store._dup(lambda: self.c.update_many({"_id": {"$in": ids}}, ops, session=s))
                    self.store._log(self.name, [(d["_id"], d) for d in before])
                    return len(before)
                if not upsert:
                    return 0
            fn = self.c.update_many if many else self.c.update_one
            r = self.store._dup(lambda: fn(flt, ops, upsert=upsert, session=s))
            if r.upserted_id is not None:
                self.store._log(self.name, [(r.upserted_id, None)])
                return 1
            return r.matched_count

    def set(self, _id, fields: dict) -> int:
        return self.update({"_id": _id}, {"$set": fields})

    @_bumping
    @_guarded
    def set_each(self, fields: dict) -> int:
        """``set`` of several documents, each its own fields (``{_id: fields}``), in one round trip. How many there were."""
        if not fields:
            return 0
        with self.store.lock:
            self.store._wrote(self.name, list(fields))
            self.store._flush(self.name)
            s = self.store.session()
            before = list(self.c.find({"_id": {"$in": list(fields)}}, session=s)) if self.store.logging() else []
            r = self.c.bulk_write([UpdateOne({"_id": i}, {"$set": f}) for i, f in fields.items()], ordered=False, session=s)
            self.store._log(self.name, [(d["_id"], d) for d in before])
            self.store._tallied(self.name, list(fields))
            return r.matched_count

    @_bumping
    @_guarded
    def replace(self, doc: dict, *, upsert: bool = True) -> None:
        with self.store.lock:
            self.store._wrote(self.name, [doc["_id"]])
            self.store._flush(self.name)
            s = self.store.session()
            before = self.c.find_one({"_id": doc["_id"]}, session=s) if self.store.logging() else None
            r = self.store._dup(lambda: self.c.replace_one({"_id": doc["_id"]}, doc, upsert=upsert, session=s))
            if r.matched_count or r.upserted_id is not None:
                self.store._log(self.name, [(doc["_id"], before)])
            self.store._tallied(self.name, [doc["_id"]])

    @_bumping
    @_guarded
    def delete(self, flt: dict, *, many: bool = True) -> int:
        with self.store.lock:
            self.store._wrote(self.name, _ids(flt))
            self.store._flush(self.name)
            s = self.store.session()
            before = list(self.c.find(flt, session=s, limit=0 if many else 1)) if self.store.logging() else []
            r = (self.c.delete_many if many else self.c.delete_one)(flt, session=s)
            self.store._log(self.name, [(d["_id"], d) for d in before])
            self.store._tallied(self.name, _ids(flt), r.deleted_count)
            return r.deleted_count

    @_bumping
    @_guarded
    def find_one_and_update(self, flt: dict, ops: dict, *, sort=None, upsert: bool = False) -> dict | None:
        """Change the first match and return it as it is after the change: compare-and-set, claims, counters."""
        with self.store.lock:
            self.store._wrote(self.name, _ids(flt))
            self.store._flush(self.name)
            s = self.store.session()
            sort = _sort(sort) or None
            before = self.c.find_one(flt, sort=sort, session=s) if self.store.logging() else None
            after = self.store._dup(lambda: self.c.find_one_and_update(
                flt if before is None else {"_id": before["_id"]}, ops, sort=sort, upsert=upsert,
                return_document=ReturnDocument.AFTER, session=s))
            if after is not None:
                self.store._log(self.name, [(after["_id"], before)])
                self.store._tallied(self.name, [after["_id"]])
            return after


_CLIENTS: dict[str, pymongo.MongoClient] = {}
_CLIENTS_LOCK = threading.Lock()


def client_for(uri: str) -> pymongo.MongoClient:
    """One client (one connection pool) per server address in this process, checked once to be a replica set."""
    with _CLIENTS_LOCK:
        client = _CLIENTS.get(uri)
        if client is None:
            client = pymongo.MongoClient(uri, serverSelectionTimeoutMS=10000)
            hello = client.admin.command("hello")
            if not hello.get("setName") and hello.get("msg") != "isdbgrid":
                client.close()
                raise RuntimeError("Nova needs MongoDB as a replica set (one node will do: start mongod with "
                                   "--replSet rs0, then run rs.initiate()): a standalone server has no transactions")
            _CLIENTS[uri] = client
        return client


_HOST = socket.gethostname()
_HELD: dict[str, tuple[int, str]] = {}  # lease token -> (thread, database) for the leases this process holds now


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OSError, ValueError, TypeError):
        return True  # there, but not ours to signal (or not a pid): taken as alive
    return True


# A seed load marks the database before it looks whether it is empty, and takes the mark off when it has finished, so
# that a load that was killed half way shows: nothing is served from a database that holds a mark, except to the load
# whose mark it is (``OWN_LOAD``). In ``locks``, which no dump, seed or emptiness check looks at.
LOAD_MARK = "seed-load"
OWN_LOAD: contextvars.ContextVar = contextvars.ContextVar("nova_own_load", default=None)


class Store:
    """One MongoDB database."""

    ATTEMPTS = 6        # atomic(): how many times a unit of work is tried before its Transient is raised
    LEASE_SECONDS = None  # the writer lease's length; None: twice the server's transactionLifetimeLimitSeconds

    def __init__(self, uri: str | None = None, database: str | None = None, *, client=None):
        uri = uri or os.environ.get("NOVA_DATABASE") or DEFAULT_URI
        self.uri = uri
        self.client = client or client_for(uri)
        self.name = database or pymongo.uri_parser.parse_uri(uri).get("database") or "nova"
        # exact numbers (decimals.py) go in as Decimal128 and come back as Decimal, with their places
        self.db = self.client.get_database(
            self.name, codec_options=self.client.codec_options.with_options(type_registry=decimals.REGISTRY))
        self.fs = gridfs.GridFSBucket(self.db, bucket_name="files")
        self.lock = threading.RLock()
        self._depth = 0
        self._owner = None
        self._session = None
        self._undo: list[list] = []   # one log per open inner block: [(collection, _id, document before or None)]
        self._survivors: list[list] = []  # [depth, fn, rolled_back]
        self._colls: dict[str, Collection] = {}
        self._doomed = False  # the open transaction was lost (Transient): nothing more is written into it
        self._veto = None  # a refusal of the whole open transaction (``veto``)
        self._token = f"{_HOST}:{os.getpid()}:{secrets.token_hex(6)}"
        self._lease_ms = None
        self._limit, self._began = None, 0.0   # what one transaction is given, and when the open one began
        self.memoized: set[str] = set()  # collections read once in a transaction (see the module's notes)
        self.memoized_gets: set[str] = set()  # collections whose reads of one document by its id are memoized, and no others
        self.read_once: set[str] = {"roles", "data_classes", "runs", "items", "links"}  # read once a request, whatever the read (``reads_once``)
        self.read_once_gets: set[str] = {"records", "runs", "members", "items", "events"}  # read once a request by their id
        self._request = threading.local()  # this thread's request: its reads, while a page that only reads is made
        self._steps = 0  # raised for the steps under way to read anew what they keep (``steps_read_anew``)
        self.on_begin: list = []  # called when a transaction has begun, before anything is read in it, in its thread
        self.on_write: list = []  # called with the name of each collection written (or put back by a rollback), in the writing thread
        self.before_commit: list = []  # called with the cached collections the transaction wrote, before it is committed (``_settle``)
        self._memo: dict[str, dict] | None = None  # the open transaction's reads of them: {collection: {read: rows}}
        self.cached: set[str] = set()  # collections kept for the whole process, by their counters (``cache``)
        self._dbid = (uri, self.name)  # what the process's copy is keyed by, with the collection
        self._txn_gens: dict | None = None  # the counters the open transaction's snapshot has, read at its first need
        self._dirty: set[str] = set()  # cached collections the open transaction wrote: read as it has them, kept nowhere
        self._bumped: set[str] = set()  # ... whose counter it has raised
        self._raised: dict[str, tuple] = {}  # ... from what to what, told once it is committed (``_tell_raised``)
        self.on_raised: list = []  # called with {collection: (its counter before, after)} once a write of this store's is so
        self._gens_made = False  # every cached collection has its counter (made at the first transaction)
        self._open_at = float("-inf")  # when this process last saw that nobody is locked out
        self.grouped: set[str] = {"events", "runs", "items", "tuples"}  # collections whose plain inserts a transaction sends together
        self.dup_lost: set[str] = {"events"}  # ... of which a duplicate _id is another writer's append: the transaction is lost (Transient)
        self._pending: dict[str, list[dict]] = {}  # the open transaction's inserts not yet sent: {collection: [documents]}
        self.tallied: set[str] = {"records", "runs"}  # what a transaction that is to stay small writes little of (``at_most``)
        self._tally: Tally | None = None

    def __getitem__(self, name: str) -> Collection:
        c = self._colls.get(name)
        if c is None:
            if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
                raise ValueError(f"bad collection name {name!r}")
            c = self._colls[name] = Collection(self, name)
        return c

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return self[name]

    def ensure_indexes(self, spec: dict[str, list]) -> None:
        """``{collection: [field | (field, ...) | {"fields": [...], "unique": True, "partial": {filter}}]}``.
        ``partial``: the index holds only the documents that match the filter (a unique key that only some have)."""
        for coll, idx in spec.items():
            models = []
            for i in idx:
                if isinstance(i, str):
                    i = {"fields": [i]}
                elif isinstance(i, tuple):
                    i = {"fields": list(i)}
                extra = {"partialFilterExpression": i["partial"]} if i.get("partial") else {}
                models.append(pymongo.IndexModel([(f, ASC) for f in i["fields"]], unique=bool(i.get("unique")), **extra))
            if models:  # one createIndexes command per collection: one round trip, not one per index
                self.db[coll].create_indexes(models)

    def drop_indexes(self, coll: str, *fields: str) -> None:
        """Drop these indexes of one field each, which nothing asks for any more, where they are there."""
        for f in fields:
            try:
                self.db[coll].drop_index(f"{f}_1")
            except pymongo.errors.OperationFailure as exc:
                if exc.code not in (26, 27):   # (no such collection, no such index)
                    raise

    def drop_database(self) -> None:
        self.client.drop_database(self.name)
        self.forget_cache()

    def cache(self, *names: str) -> None:
        """Keep these collections' reads for the whole process (see the module's notes). Each is read once in a transaction."""
        self.cached |= set(names)
        self.memoized |= set(names)

    def forget_cache(self) -> None:
        """What was written to this database around the store (a load, a drop, a restore): the process holds none of it."""
        SHARED.forget(self._dbid)
        self._gens_made = False

    def bumped(self, names) -> None:
        """Documents were written to these collections around the store (a load): their counters are raised, so no process
        takes what it kept of them, and this one forgets all it kept."""
        for name in names:
            self._bump(name, None)
        self.forget_cache()

    def _make_gens(self) -> None:
        """The counter of each cached collection, where it has none (one is made, at 0, once: a collection with no counter is
        not kept). Under the writer lease, before the transaction begins."""
        for name in sorted(self.cached):
            self.db[GENS].update_one({"_id": name}, {"$setOnInsert": {"gen": 0, "tok": secrets.token_hex(6)}}, upsert=True)
        self._gens_made = True

    def write_counters(self) -> dict:
        """The counter of every collection kept for the process, as the database has them now (in a transaction: as its snapshot
        does, with what it raised itself): one small read. One that is not what it was says that its collection was written
        since, whichever process did it and whatever for."""
        with self.lock:
            if self.in_transaction() and self._txn_gens is not None and not self._bumped:
                return self._txn_gens  # read as it began
            return self._load_gens(self.session())

    def _load_gens(self, session) -> dict:
        rows = {d["_id"]: d for d in self.db[GENS].find({}, session=session)}
        if SHUT in rows:
            self._shut(rows[SHUT])
            return self._load_gens(session)   # it was over, and may have put another version in place
        self._open_at = time.monotonic()
        return {k: (d.get("gen"), d.get("tok")) for k, d in rows.items()}

    def _shut(self, mark: dict) -> None:
        """Everyone is locked out: refused, unless the upgrade that did so is over (its process stopped) and is settled here."""
        from . import lockout
        if self.in_transaction() or not lockout.settle(self):
            raise Shut(mark)

    def _not_shut(self) -> None:
        """Refused where everyone is locked out: asked of the database where nobody has for a moment."""
        if time.monotonic() - self._open_at > WAIT_SECONDS / 5:
            mark = self.db[GENS].find_one({"_id": SHUT}, session=self.session())
            if mark:
                self._shut(mark)
            self._open_at = time.monotonic()

    def _bump(self, coll: str, session) -> None:
        tok = secrets.token_hex(6)
        was = self.db[GENS].find_one_and_update({"_id": coll}, {"$inc": {"gen": 1}, "$set": {"tok": tok}},
                                                upsert=True, session=session)
        self._raised[coll] = (was and (was.get("gen"), was.get("tok")), ((was or {}).get("gen", 0) + 1, tok))
        if not self.in_transaction():
            self._tell_raised()

    def raise_counter(self, coll: str) -> None:
        """Raise the counter of a collection kept for the process, though nothing in it changes, for something kept elsewhere that is
        worked out as seldom: another process works it out anew. In the open transaction, once it is committed."""
        if coll not in self._bumped:
            self._bump(coll, self.session())
            if self.in_transaction():
                self._bumped.add(coll)

    def _tell_raised(self) -> None:
        """What this store wrote is so: which counters it raised, from what to what, for a process that knows its own writes
        from another's (``on_raised``)."""
        raised, self._raised = self._raised, {}
        for fn in self.on_raised if raised else ():
            fn(raised)

    def _cache_ver(self, coll: str):
        """The counter that names what this read may take from the process's copy of ``coll`` (and add to), read from the
        database once for the transaction (inside its snapshot) or the request. None: nothing kept for this read: not a
        cached collection, outside any transaction or request, written already by this transaction or request, or never
        written through the store."""
        if coll not in self.cached:
            return None
        if self._memo is not None and self._owner == threading.get_ident():
            if coll in self._dirty:
                return None
            if self._txn_gens is None:
                self._txn_gens = self._load_gens(self.session())
            return self._txn_gens.get(coll)
        req = self._request
        if self._reads() is None or coll in req.dirty:
            return None
        if req.gens is None:
            req.gens = self._load_gens(None)
        return req.gens.get(coll)

    def written(self) -> dict | None:
        """The counter of every cached collection as this request reads them: equal ones mean nothing was written to any of them
        in between. None where one cannot say (outside a request that only reads, after a write of its own, or a collection
        never written through the store)."""
        vers = {coll: self._cache_ver(coll) for coll in sorted(self.cached)}
        return None if None in vers.values() else vers

    def _cache_may_keep(self, coll: str, ver) -> bool:
        """What was just read under ``ver`` is that version's rows: always in a transaction (its snapshot is what the
        counter names), in a request only when the counter has not moved since (a writer may have committed between
        the counters' read and this one)."""
        if self._memo is not None and self._owner == threading.get_ident():
            return True
        row = self.db[GENS].find_one({"_id": coll})
        return row is not None and (row.get("gen"), row.get("tok")) == ver

    def close(self) -> None:
        """Done with this database. The connection pool is shared by every Store on the same server, and stays."""
        self._colls.clear()

    def collections(self) -> list[str]:
        return sorted(n for n in self.db.list_collection_names()
                      if not n.startswith(("files.", "system.", SIDE)) and n not in ("locks", GENS))

    # the mark of a seed load --------------------------------------------------------------------------------------------
    def load_mark(self) -> dict | None:
        return self.db["locks"].find_one({"_id": LOAD_MARK})

    def claim_load(self, token: str) -> bool:
        """Mark that the load ``token`` names has begun. False where a mark is there already."""
        try:
            self.db["locks"].insert_one({"_id": LOAD_MARK, "token": token, "at": datetime.now(timezone.utc)})
        except DuplicateKeyError:
            return False
        return True

    def release_load(self, token: str) -> None:
        """Take the mark off, where it is still that load's."""
        self.db["locks"].delete_one({"_id": LOAD_MARK, "token": token})

    def unfinished_load(self) -> str:
        """What to say of a database that holds a load's mark."""
        at = (self.load_mark() or {}).get("at")
        return (f"a seed load into the database {self.name} began{f' at {at:%Y-%m-%d %H:%M} UTC' if at else ''} and did "
                f"not finish: it was stopped, or is still running. What is there is part of a seed, so Nova does not "
                f"serve it. When no load is running, empty the database (drop its collections, `locks` among them) and "
                f"load the seed again, or load it into another database.")

    # counters and settings ------------------------------------------------------------------------------------------
    def next_seq(self, name: str, n: int = 1) -> int:
        """The next number of a sequence (1, 2, ...); given back if the transaction it was taken in is undone. ``n``: takes so many at
        once, and gives the last of them."""
        return int(self["counters"].find_one_and_update({"_id": name}, {"$inc": {"n": n}}, upsert=True)["n"])

    def get_setting(self, key: str, default=None):
        row = self["settings"].get(key)
        return row["value"] if row else default

    def set_setting(self, key: str, value) -> None:
        self["settings"].replace({"_id": key, "value": value})

    def del_setting(self, key: str) -> None:
        self["settings"].delete({"_id": key})

    # transactions ---------------------------------------------------------------------------------------------------
    def session(self):
        """The open transaction's session, for this thread; None outside one."""
        return self._session if self._depth and self._owner == threading.get_ident() else None

    def logging(self) -> bool:
        return bool(self._undo) and self._owner == threading.get_ident()

    def _memo_of(self, coll: str, gets: bool = False) -> dict | None:
        """What the open transaction has read of ``coll``, when it is memoized and this thread's transaction is open:
        the reads to give again. ``gets``: for the read of one document by its id, which a collection in ``memoized_gets``
        has memoized too. Outside a transaction, in a request that only reads (``reads_once``), what the request has read
        of it (a collection in ``memoized`` or ``read_once``, and by its id one in ``read_once_gets``). None: read the database."""
        if self._memo is not None and self._owner == threading.get_ident():
            if not (coll in self.memoized or (gets and coll in self.memoized_gets)):
                return None
            return self._memo.setdefault("get:" + coll if gets else coll, {})
        once = self._reads()
        if once is None or not (coll in self.memoized or coll in self.read_once or (gets and coll in self.read_once_gets)):
            return None
        if getattr(self._request, "cached_only", False) and coll not in self.cached:
            return None
        return once.setdefault("get:" + coll if gets else coll, {})

    @contextlib.contextmanager
    def reads_once(self, cached_only: bool = False):
        """For the length of one request that only reads, in this thread: the rows it reads of the definitions, of the
        settings and of who may do what, and each run, member, role and record it reads by its id, are read from the
        database once and kept (a write to the collection, by this thread, forgets what was kept of it). Each request
        starts from the database as it is then. Not for a request that writes: it reads what it checks in its own
        transaction. ``cached_only``: only the collections in ``cached`` are read once so (the counters once): for a stretch
        of work that goes on for a while and writes (an agent's step), whose runs, items and records must be read as they are."""
        if getattr(self._request, "reads", None) is not None:
            yield
            return
        self._request.cached_only = cached_only
        self._reads_begin()
        try:
            yield
        finally:
            self._request.reads = None

    def _reads_begin(self) -> None:
        self._request.step = self._steps
        self._request.reads, self._request.gens, self._request.dirty = {}, None, set()

    def _reads(self) -> dict | None:
        """What the request in this thread has read and keeps; None outside one."""
        if getattr(self._request, "reads", None) is not None and self._request.cached_only and self._request.step != self._steps:
            self._reads_begin()
        return getattr(self._request, "reads", None)

    def only_reads(self) -> bool:
        """Whether this thread is in a request that only reads (a page), which keeps the definitions it began with."""
        return self._reads() is not None and not self._request.cached_only

    def steps_read_anew(self) -> None:
        """A stretch of work under way in any thread (``reads_once(cached_only=True)``) reads what it kept again at its next
        read. A page's request keeps what it began with."""
        self._steps += 1

    @staticmethod
    def _forget(memo: dict, coll: str, ids) -> None:
        """What a memo holds of ``coll`` after a write: all of it, or (``ids``: the write changed only the documents with these
        ids) every read but those of the other documents by their ids, which it cannot have changed."""
        memo.pop(coll, None)
        if ids is None:
            memo.pop("get:" + coll, None)
        else:
            gets = memo.get("get:" + coll)
            if gets:
                for i in ids:
                    gets.pop(("get", i), None)

    def _wrote(self, coll: str, ids=None) -> None:
        """``coll`` is written: what the transaction read of it may no longer be so. ``ids``: only the documents with these ids
        were changed (an insert, or an update, replace or delete by id), so the reads of the others by their ids stand."""
        if not self.in_transaction():
            self._not_shut()   # (a transaction has asked as it began)
        if self._memo is not None:
            self._forget(self._memo, coll, ids)
        once = getattr(self._request, "reads", None)
        if once is not None:
            self._forget(once, coll, ids)
        if coll in self.cached:
            if self._memo is not None and self._owner == threading.get_ident():
                self._dirty.add(coll)
                if coll not in self._bumped:
                    self._bump(coll, self.session())
                    self._bumped.add(coll)
            if once is not None:  # in a transaction too: once it ends, the request reads what it wrote, not what was kept before
                self._request.dirty.add(coll)
        for fn in self.on_write:
            fn(coll)

    # grouped inserts --------------------------------------------------------------------------------------------------
    def _pending_of(self, coll: str) -> list[dict]:
        return self._pending.get(coll, ()) if self._owner == threading.get_ident() else ()

    def _defer(self, coll: str, docs: list[dict]) -> bool:
        """Hold these inserts to send with the others (True), when the open transaction is this thread's and ``coll`` is a
        grouped collection; else False, and the caller sends them now."""
        if coll not in self.grouped or not self.in_transaction() or self._doomed:
            return False
        self._pending.setdefault(coll, []).extend(_clone(d) for d in docs)
        return True

    def _send(self, coll: str, docs: list[dict], s=None) -> None:
        """Insert these documents in one round trip. A duplicate key is a ``DuplicateKey``."""
        if not docs:
            return
        s = s or self.session()
        try:
            if len(docs) == 1:
                self._dup(lambda: self.db[coll].insert_one(docs[0], session=s))
            else:
                self._dup(lambda: self.db[coll].insert_many(docs, session=s))
        except BulkWriteError as exc:
            if any(e.get("code") == 11000 for e in (exc.details or {}).get("writeErrors", [])):
                raise DuplicateKey(f"{coll}: one of {len(docs)} documents sent together has a key that is taken: {exc}") from None
            raise

    def _flush(self, coll: str, s=None) -> None:
        """Send what the transaction holds for ``coll`` before it is read, changed or committed (it reads its own writes).
        Pending inserts are removed first: a refused group is not sent twice, and what it already put in is undone as any row."""
        docs = self._pending.pop(coll, None)
        if docs:
            try:
                self._send(coll, docs, s)
            except DuplicateKey as exc:
                if coll in self.dup_lost:
                    self._lost()
                    raise Transient(f"{coll}: a document was appended by another writer: {exc}") from None
                raise

    def _flush_all(self, s=None) -> None:
        for coll in list(self._pending):
            self._flush(coll, s)

    def _unsend(self, coll: str, _id) -> bool:
        """Take back an insert not sent yet (a rolled-back block): True if it was held."""
        held = self._pending.get(coll)
        if held:
            for k in range(len(held) - 1, -1, -1):
                if held[k].get("_id") == _id:
                    del held[k]
                    return True
        return False

    def _log(self, coll: str, before: list[tuple]) -> None:
        if self.logging():
            self._undo[-1].extend((coll, i, d) for i, d in before)

    @staticmethod
    def _dup(fn):
        try:
            return fn()
        except DuplicateKeyError as exc:
            raise DuplicateKey(str(exc)) from None

    # the writer lease: one transaction at a time on this database, across processes -------------------------------
    def _lease_length_ms(self) -> int:
        if self._lease_ms is None:
            secs = self.LEASE_SECONDS
            self._lease_ms = int((2 * self._transaction_limit() if secs is None else secs) * 1000)
        return self._lease_ms

    def _transaction_limit(self) -> float:
        """The longest the database lets one transaction be open, in seconds."""
        if self._limit is None:
            try:
                limit = self.client.admin.command("getParameter", 1, transactionLifetimeLimitSeconds=1)
                self._limit = int(limit.get("transactionLifetimeLimitSeconds") or 60)
            except PyMongoError:
                self._limit = 60
        return self._limit

    def _outlived(self, began: float) -> bool:
        """Whether a transaction begun at ``began`` has had all the time one is given (a little is left for the clocks to differ)."""
        return time.monotonic() - began >= 0.9 * self._transaction_limit()

    def _take_lease(self) -> None:
        locks = self.db["locks"]
        ms = self._lease_length_ms()
        pause = 0.001
        _HELD[self._token] = (threading.get_ident(), self.name)  # before it is ours: no thread here takes it as stale
        while True:
            try:
                got = locks.find_one_and_update(
                    {"_id": "writer", "$or": [{"owner": self._token}, {"$expr": {"$lt": ["$until", "$$NOW"]}}]},
                    [{"$set": {"owner": self._token, "host": _HOST, "pid": os.getpid(),
                               "until": {"$add": ["$$NOW", ms]}}}])
            except BaseException:
                _HELD.pop(self._token, None)
                raise
            if got is not None:
                return
            holder = locks.find_one({"_id": "writer"})
            if holder is None:  # a new database: the lease is made, free
                try:
                    locks.insert_one({"_id": "writer", "owner": None, "until": datetime(1970, 1, 1)})
                except DuplicateKeyError:
                    pass
                continue
            if holder.get("host") == _HOST and holder.get("pid") is not None:
                mine = holder.get("pid") == os.getpid()
                held = _HELD.get(holder.get("owner"))
                if mine and held and held[0] == threading.get_ident():
                    _HELD.pop(self._token, None)
                    raise RuntimeError("this thread already has a transaction open on this database through another "
                                       "Store: it would wait for itself")
                if (mine and held is None) or (not mine and not _alive(holder["pid"])):
                    # its holder is gone (a process that died, or a block of this one that never finished): free it
                    locks.update_one({"_id": "writer", "owner": holder.get("owner")},
                                     {"$set": {"until": datetime(1970, 1, 1)}})
                    continue
            time.sleep(pause * random.uniform(0.5, 1.5))
            pause = min(pause * 2, 0.05)

    def _give_lease(self) -> None:
        _HELD.pop(self._token, None)
        try:
            self.db["locks"].update_one({"_id": "writer", "owner": self._token},
                                        {"$set": {"until": datetime(1970, 1, 1)}})
        except PyMongoError:
            pass  # it runs out on its own

    def _lost(self) -> bool:
        """The open transaction was lost (Transient): mark it, so nothing more goes into it. False outside one."""
        if self.in_transaction():
            self._doomed = True
            return True
        return False

    def veto(self, exc: Exception) -> None:
        """Refuse the whole open transaction, whatever catches ``exc`` on the way out: when its outermost block ends
        nothing is kept and ``exc`` is raised. For a refusal that must not leave part of a call done (a failed
        workflow step is caught and noted, and the work around it goes on)."""
        if self.in_transaction():
            self._veto = exc

    @contextlib.contextmanager
    def at_most(self, most: float, seconds: float = math.inf, but=()):
        """For the length of the block, in the transaction open in this thread: ``most`` documents of ``tallied`` may be written,
        those one write changes together (an update by a filter) counting a hundredth each, and records of the types ``but`` not at
        all; and nothing at all after ``seconds``. At the first write past that the whole transaction is refused with ``TooMuch``,
        whatever catches it. The ``Tally`` given says whether it was (``over``), whether its time is up (``late``), and which types
        of record were being written."""
        self._tally = tally = Tally(most, seconds, but)
        try:
            yield tally
        finally:
            self._tally = None

    def _tallied(self, coll: str, ids, n: int = 0) -> None:
        """``coll`` was written: the documents with these ids, or ``n`` of them in one write."""
        t = self._tally
        if t is None or not self.in_transaction():
            return
        if coll == "records" and ids is not None:
            ids = [i for i in ids if str(i).partition("/")[0] not in t.but]
            t.types.update(str(i).partition("/")[0] for i in ids)
        if coll in self.tallied:
            t.done += len(ids) if ids is not None else n / 100
        if (many := t.done > t.most) or t.late:
            t.over = True
            exc = TooMuch(f"more than {t.most} records are written in one transaction" if many else
                          "a transaction that is to stay short goes on too long")
            self.veto(exc)
            raise exc

    def _opened(self):
        """A transaction, begun, with the lease to write: its session."""
        self._take_lease()
        try:
            if self.cached and not self._gens_made:
                self._make_gens()
            s = self.client.start_session()
            s.start_transaction(read_concern=ReadConcern("snapshot"), write_concern=WriteConcern("majority"))
            return s
        except BaseException:
            self._give_lease()
            raise

    def __enter__(self):
        self.lock.acquire()
        try:
            if self._depth == 0:
                self._session = self._opened()
                self._began = time.monotonic()
                self._owner = threading.get_ident()
                self._undo = []
                self._pending = {}
                self._doomed = False
                self._veto = None
                self._memo = {}
                self._txn_gens, self._dirty, self._bumped = None, set(), set()
            elif self._doomed and self._owner == threading.get_ident():
                raise Transient("the transaction was lost; the work is run again")
            else:
                self._undo.append([])
        except BaseException:
            self.lock.release()
            raise
        self._depth += 1
        if self._depth == 1:
            try:
                if self.cached:
                    self._txn_gens = self._load_gens(self.session())   # refused where everyone is locked out
                else:
                    self._not_shut()
                for fn in self.on_begin:
                    fn()
            except BaseException as exc:
                self.__exit__(type(exc), exc, exc.__traceback__)
                raise
        return self

    def _commit(self, s) -> None:
        for attempt in range(4):
            try:
                s.commit_transaction()
                return
            except PyMongoError as exc:
                if exc.has_error_label("UnknownTransactionCommitResult") and attempt < 3:
                    time.sleep(0.01 * 2 ** attempt)
                    continue  # committing again is safe: MongoDB applies a transaction once
                if is_transient(exc):
                    raise Transient(str(exc)) from exc
                raise

    def _settle(self) -> None:
        """What is kept in step with the cached collections (``before_commit``) is written before the outermost block of a transaction that
        wrote one is committed, in that transaction: both are kept or neither is, whoever wrote the first."""
        if self._dirty and not self._doomed and not self._veto:
            for fn in self.before_commit:
                fn(set(self._dirty))

    def __exit__(self, exc_type, exc, tb):
        unsettled = None
        if exc_type is None and self._depth == 1:
            try:
                self._settle()
            except BaseException as e:  # noqa: BLE001 - as if the block itself had raised it: nothing of the transaction is kept
                exc_type, exc, unsettled = type(e), e, e
        self._depth -= 1
        replay = []
        lost = veto = flush_failed = None
        if exc is not None and is_transient(exc) and self._owner == threading.get_ident():
            self._doomed = True
        try:
            if self._depth == 0:
                s, self._session = self._session, None
                began = self._began
                doomed, self._doomed = self._doomed, False
                veto, self._veto = self._veto, None
                try:
                    if exc_type or doomed or veto:
                        if s.in_transaction:
                            try:
                                s.abort_transaction()
                            except PyMongoError:
                                pass  # the server dropped it already
                        if doomed and not veto and not isinstance(exc, Transient):
                            # the body caught what lost the transaction and went on: what it did is not there
                            lost = Transient("the transaction was lost (another writer, or a failover); the work "
                                             "is run again")
                    else:
                        try:
                            self._flush_all(s)  # what the transaction holds is sent before it is committed
                        except BaseException as e:
                            if s.in_transaction:
                                try:
                                    s.abort_transaction()
                                except PyMongoError:
                                    pass
                            flush_failed = Transient(str(e)) if isinstance(e, PyMongoError) and is_transient(e) else e
                        else:
                            try:
                                self._commit(s)
                            except Transient as e:
                                if self._outlived(began):
                                    raise TooLong() from e
                                raise
                            self._tell_raised()
                finally:
                    self._raised = {}
                    s.end_session()
                    self._owner = None
                    self._undo = []
                    self._pending = {}
                    self._memo = None
                    self._txn_gens, self._dirty, self._bumped = None, set(), set()
                    survivors, self._survivors = self._survivors, []
                    self._give_lease()
                # a lost transaction is run again by atomic(), which records its refusals afresh
                if not doomed:
                    replay = [x[1] for x in survivors if exc_type or veto or flush_failed or x[2]]
            elif exc_type:
                log = self._undo.pop()
                if not self._doomed:  # in a lost transaction there is nothing to undo, and nothing can be written
                    s = self.session()
                    for coll, _id, before in reversed(log):
                        self._wrote(coll, [_id])
                        if before is None:
                            if not self._unsend(coll, _id):
                                self.db[coll].delete_one({"_id": _id}, session=s)
                        else:
                            self.db[coll].replace_one({"_id": _id}, before, upsert=True, session=s)
                    for x in self._survivors:
                        if x[0] > self._depth:
                            x[2] = True
            else:
                done = self._undo.pop()
                if self._undo:
                    self._undo[-1].extend(done)  # the block around it may still be undone
            for fn in replay:  # writes that must outlive a rollback (a refusal in the audit track)
                self.atomic(fn)
            # lost, and only now that it is over: was it for want of time, which no second run would give it
            if self._depth == 0 and self._outlived(began) and (lost is not None or isinstance(flush_failed, Transient)
                                                              or exc is not None and is_transient(exc)):
                raise TooLong() from (exc or flush_failed or lost)
            if flush_failed is not None:  # the grouped inserts were refused at the commit: nothing is kept
                raise flush_failed
        finally:
            self.lock.release()
        if lost is not None:
            raise lost
        if veto is not None and exc is None:  # the body caught the refusal and went on: the caller still gets it
            raise veto
        if exc is not None and not isinstance(exc, Transient) and is_transient(exc):
            raise Transient(str(exc)) from exc
        if unsettled is not None:
            raise unsettled
        return False

    def atomic(self, fn, *args, **kwargs):
        """``fn(*args, **kwargs)`` as one transaction; when it is the outermost one and is lost for a reason that goes
        away (``Transient``), run again from the start, up to ATTEMPTS times with a growing, jittered pause. Inside a
        transaction already, it is one block of that transaction (the outermost one is what is run again). ``fn``
        must only write to the database: anything else it does would be done again."""
        if self.in_transaction():
            with self:
                return fn(*args, **kwargs)
        for attempt in range(self.ATTEMPTS):
            try:
                with self:
                    return fn(*args, **kwargs)
            except TooLong:
                raise
            except Transient:
                if attempt == self.ATTEMPTS - 1:
                    raise
                time.sleep(min(0.02 * 2 ** attempt, 0.5) * random.uniform(0.5, 1.5))

    def in_transaction(self) -> bool:
        return self._depth > 0 and self._owner == threading.get_ident()

    def surviving(self, fn) -> None:
        """Run ``fn`` now; if the transaction around it is rolled back, run it again afterwards. For audit events
        about a refusal, which must stay in the track although the refused operation is undone."""
        with self.lock:
            fn()
            if self.in_transaction():
                self._survivors.append([self._depth, fn, False])

    # files: GridFS, named by their id. Written outside any transaction: they are content-addressed, so one left by a
    # rolled-back write is harmless and is the one the next write of the same content finds.
    def put_file(self, file_id: str, data: bytes, meta: dict) -> None:
        if self.file_meta(file_id) is None:
            self.fs.upload_from_stream_with_id(file_id, file_id, data, metadata=meta)

    def note_file(self, file_id: str, **sets) -> None:
        """Add to what is known of a file: ``adders`` (who added its bytes), ``records`` (which records named it).
        Outside any transaction, like the file itself: a record noted here whose write was rolled back never named
        the file, and whoever relies on the note reads the record's versions to see that it does."""
        add = {f"metadata.{k}": v for k, v in sets.items() if v}
        if add:
            self.db["files.files"].update_one({"_id": file_id}, {"$addToSet": add})

    def note_unread(self, file_id: str, note: dict | None) -> None:
        """Keep on a file, or take off it, that its words could not be read (``Hub.file_words``). Outside any transaction, as
        ``note_file`` is: it says how the last reading went, whatever became of the write that asked for it."""
        self.db["files.files"].update_one({"_id": file_id}, {"$set": {"metadata.unread": note}} if note
                                          else {"$unset": {"metadata.unread": ""}})

    def get_file(self, file_id: str) -> tuple[bytes, dict] | None:
        meta = self.file_meta(file_id)
        if meta is None:
            return None
        return self.fs.open_download_stream(file_id).read(), meta

    def file_meta(self, file_id: str) -> dict | None:
        doc = self.db["files.files"].find_one({"_id": file_id})
        return dict(doc.get("metadata") or {}) if doc else None

    def file_metas(self, ids: list[str]) -> dict[str, dict]:
        """What is kept beside each of these files (:meth:`file_meta`), of those there are, in one query."""
        return {d["_id"]: dict(d.get("metadata") or {}) for d in self.db["files.files"].find({"_id": {"$in": ids}}, {"metadata": 1})} if ids else {}

    def delete_file(self, file_id: str) -> None:
        """Take a file out (its bytes and its metadata). Only for a file that is named by its own id, never a
        content-addressed attachment (those may be named by a record): the organization's logo."""
        if self.file_meta(file_id) is not None:
            self.fs.delete(file_id)

    def file_ids(self) -> list[str]:
        return sorted(d["_id"] for d in self.db["files.files"].find({}, {"_id": 1}))

    def files_at(self, session):
        """Every stored file as ``session``'s snapshot has it, ``(id, bytes, metadata)`` by id: one deleted since is
        still there, one added since is not."""
        ids = sorted(d["_id"] for d in self.db["files.files"].find({}, {"_id": 1}, session=session))
        for fid in ids:
            got = self.fs.open_download_stream(fid, session=session)
            yield fid, got.read(), dict(got.metadata or {})


def scratch_store(prefix: str = "ph") -> Store:
    """A new, empty database on the configured server, for a test or a throwaway hub."""
    return Store(database=f"{prefix}_{secrets.token_hex(6)}")
