"""The client, databases, collections and sessions, as far as Nova uses them.

A document is kept as the BSON the driver would send (``Row.raw``), so dates, whole numbers, decimals, the order of the fields and
what may be stored at all are the driver's own doing, and nothing a caller changes later reaches it. What is stored is never
changed in place, so a transaction's snapshot, and the one a test starts from, is a reference and not a copy."""

from __future__ import annotations

import contextlib
import hashlib
import inspect
import itertools
import threading
import uuid
from types import SimpleNamespace

import bson
import pymongo
from bson import CodecOptions, ObjectId, Regex
from bson.raw_bson import RawBSONDocument
from pymongo import common, ReturnDocument
from pymongo.errors import (BulkWriteError, CollectionInvalid, DocumentTooLarge, DuplicateKeyError, InvalidOperation, OperationFailure,
                            PyMongoError, WriteError)
from pymongo.operations import DeleteMany, DeleteOne, IndexModel, InsertOne, ReplaceOne, UpdateMany, UpdateOne
from pymongo.read_concern import ReadConcern
from pymongo.read_preferences import ReadPreference
from pymongo.results import (BulkWriteResult, DeleteResult, InsertManyResult, InsertOneResult, UpdateResult)
from pymongo.write_concern import WriteConcern

from . import pipeline
from .collation import words_of
from .expr import working_out
from .match import bad, compiled, entries, ordered, reached
from .update import changed, made, pointed, refused, seeded
from .values import MISSING, NotInStandin, collated, hold, key

PLAIN: CodecOptions = CodecOptions()
MOST = 16 * 1024 * 1024          # a document's size
MOST_SENT = MOST + 16382         # past this the driver sends nothing
_AGES = itertools.count(1)       # one count for every database: a state may be held by several (Held.put_back)
_FILTERS: dict = {}              # a filter's BSON -> (the filter as the server reads it, its test)


class Row:
    """A stored document: its bytes, and what they say (read when first asked for, never changed)."""
    __slots__ = ("raw", "_doc", "at", "_texts")

    def __init__(self, raw: bytes, doc: dict | None = None):
        self.raw, self._doc = raw, doc
        self.at = 0            # its place among the collection's rows: a row changed keeps the place it had
        self._texts = {}

    @property
    def doc(self) -> dict:
        got = self._doc
        if got is None:
            got = self._doc = bson.decode(self.raw, PLAIN)
        return got

    def texts(self, field: str) -> tuple:
        """The texts a condition on ``field`` (a name of the document's own, or a path through objects and arrays) can equal."""
        got = self._texts.get(field)
        if got is None:
            found: list = []
            _texts_at(self.doc, field.split("."), found)
            got = self._texts[field] = tuple(dict.fromkeys(found))
        return got


def _texts_at(v, parts: list[str], found: list) -> None:
    if not parts:
        found += [v] if type(v) is str else [i for i in v if type(i) is str] if type(v) is list else []
    elif type(v) is dict:
        if parts[0] in v:
            _texts_at(v[parts[0]], parts[1:], found)
    elif type(v) is list:
        if parts[0].isdigit() and int(parts[0]) < len(v):
            _texts_at(v[int(parts[0])], parts[1:], found)
        for i in v:
            if type(i) is dict:
                _texts_at(i, parts, found)


class Index:
    def __init__(self, spec: dict):
        self.spec, self.name = spec, spec["name"]
        self.fields, self.unique = list(spec["key"]), bool(spec.get("unique"))
        self.paths = [f.split(".") for f in self.fields]
        partial = spec.get("partialFilterExpression")
        self.holds = compiled(partial) if partial else None
        for k, way in spec["key"].items():
            if way not in (1, -1):
                raise NotInStandin(f"an index of the kind {way!r}")
        if more := set(spec) - {"v", "key", "name", "unique", "partialFilterExpression"}:
            raise NotInStandin(f"an index with {', '.join(sorted(more))}")

    def keys(self, doc: dict) -> set:
        """What the index holds a document under: a field that is not there as null, of an array each element."""
        if self.holds is not None and not self.holds(doc):
            return set()
        try:
            return set(entries(doc, self.paths))
        except OperationFailure as exc:
            raise WriteError("cannot index parallel arrays", 171, {"index": 0, "code": 171, "errmsg": "cannot index parallel arrays"}) from exc


class State:
    """What a collection holds at one time: its rows by their ``_id`` in the order they came, and what its unique indexes hold."""
    __slots__ = ("rows", "taken", "age", "by", "last", "_md5")

    def __init__(self, rows: dict, taken: dict, age, last: int = 0):
        self.rows, self.taken, self.age, self.last = rows, taken, age, last
        self._md5 = ""
        self.by: dict[str, dict] = {}   # field -> {text: {row's id: row}}, made when a search first asks for the field

    def copy(self, age) -> "State":
        return State(dict(self.rows), {n: dict(t) for n, t in self.taken.items()}, age, self.last)

    @property
    def md5(self) -> str:
        """What ``dbHash`` says of it: its documents in the order of their ids."""
        if not self._md5:
            self._md5 = hashlib.md5(b"".join(r.raw for r in sorted(self.rows.values(), key=lambda r: key(r.doc["_id"])))).hexdigest()
        return self._md5

    def holding(self, field: str, texts: list[str]) -> dict:
        """The rows with one of ``texts`` at ``field``, by their id."""
        by = self.by.get(field)
        if by is None:
            by = self.by[field] = {}
            for i, r in self.rows.items():
                for t in r.texts(field):
                    by.setdefault(t, {})[i] = r
        if len(texts) == 1:
            return by.get(texts[0]) or {}
        return {i: r for t in texts for i, r in (by.get(t) or {}).items()}

    def noted(self, i, old: "Row | None", new: "Row | None") -> None:
        """The row ``i`` was changed: so is what the searches go by."""
        self._md5 = ""
        for field, by in self.by.items():
            for t in old.texts(field) if old is not None else ():
                by[t].pop(i, None)
            for t in new.texts(field) if new is not None else ():
                by.setdefault(t, {})[i] = new


class Held:
    """A database's contents."""

    def __init__(self, name: str):
        self.name, self.age = name, next(_AGES)
        self.states: dict[str, State] = {}
        self.indexes: dict[str, dict[str, Index]] = {}
        self.uuids: dict[str, uuid.UUID] = {}
        self.open: list[Transaction] = []

    def freeze(self) -> dict:
        """Everything as it is now. What is written after goes into copies."""
        self.age = next(_AGES)
        return dict(self.states)

    def make(self, name: str) -> None:
        if name not in self.states:
            self.states[name] = State({}, {}, self.age)
            self.indexes[name] = {}
            self.uuids[name] = uuid.uuid4()

    def snapshot(self) -> tuple:
        """For the tests' own databases (tests/conftest.py): all of it, to be put back with ``put_back``."""
        return self.freeze(), {n: dict(i) for n, i in self.indexes.items()}, dict(self.uuids)

    def is_at(self, snap: tuple | None) -> bool:
        """Whether nothing was written since ``snap`` was taken or put back: a write makes a collection's state another one."""
        states, indexes, uuids = snap or ({}, {}, {})
        return not self.open and self.states.keys() == states.keys() and all(s is states[n] for n, s in self.states.items()) \
            and self.indexes == indexes and self.uuids == uuids

    def put_back(self, snap: tuple | None) -> None:
        states, indexes, uuids = snap or ({}, {}, {})
        self.age = next(_AGES)
        self.states, self.indexes, self.uuids = dict(states), {n: dict(i) for n, i in indexes.items()}, dict(uuids)
        self.open = []

    def lost(self, id_: tuple, words: str = "Write conflict during plan execution and yielding is disabled.") -> OperationFailure:
        return _transient(f"Caused by :: {words} :: Please retry your operation or multi-document transaction.", 112)


class Transaction:
    def __init__(self, held: Held):
        self.held, self.base, self.mine = held, held.freeze(), {}
        self.touched: dict[str, dict] = {}     # collection -> {row's id: True}
        self.claimed: dict[str, set] = {}      # collection -> {(index, key)} it put in a unique index
        held.open.append(self)


def _transient(words: str, code: int) -> OperationFailure:
    exc = OperationFailure(words, code, {"ok": 0.0, "errmsg": words, "code": code, "errorLabels": ["TransientTransactionError"]})
    exc._add_error_label("TransientTransactionError")
    return exc


def _unknown(owner, what: str):
    """An attribute the stand-in has not got: refused when the driver has it (``AttributeError`` for a private one)."""
    if what.startswith("_"):
        raise AttributeError(what)
    if hasattr(owner, what):
        raise NotInStandin(f"{owner.__name__}.{what}")


# ------------------------------------------------------------------------------------------------------------- sessions
class Session:
    def __init__(self, client: "Client", snapshot: bool = False):
        self.client, self.snapshot = client, snapshot
        self.state = "none"         # none, begun, committed, aborted
        self.gone = False           # the server dropped the transaction (an error in it)
        self.txn: dict[str, Transaction] = {}
        self.has_ended = False
        self._views: dict = {}

    def __getattr__(self, what):
        _unknown(pymongo.client_session.ClientSession, what)
        raise AttributeError(what)

    @property
    def in_transaction(self) -> bool:
        return self.state == "begun"

    def start_transaction(self, read_concern=None, write_concern=None, read_preference=None, max_commit_time_ms=None):
        if self.has_ended:
            raise InvalidOperation("Cannot use ended session")
        if self.snapshot:
            raise InvalidOperation("Transactions are not supported in snapshot sessions")
        if self.in_transaction:
            raise InvalidOperation("Transaction already in progress")
        self.state, self.gone, self.txn = "begun", False, {}
        return contextlib.nullcontext(self)

    def at(self, held: Held) -> Transaction:
        """The open transaction's own view of a database, as it was at the transaction's first look at it."""
        if self.gone:
            raise _transient("Given transaction number does not match any in-progress transactions.", 251)
        if held.name not in self.txn:
            if self.txn:   # one snapshot holds for every database
                raise NotInStandin("a transaction over two databases")
            self.txn[held.name] = Transaction(held)
        return self.txn[held.name]

    def view(self, held: Held) -> dict:
        if held.name not in self._views:
            self._views[held.name] = held.freeze()
        return self._views[held.name]

    def drop(self) -> None:
        for t in self.txn.values():
            if t in t.held.open:
                t.held.open.remove(t)
        self.txn = {}

    def commit_transaction(self) -> None:
        with self.client.lock:
            if self.state == "none":
                raise InvalidOperation("No transaction started")
            if self.state == "aborted":
                raise InvalidOperation("Cannot call commitTransaction after calling abortTransaction")
            if self.state == "committed":
                return
            self.state = "committed"
            if self.gone:
                raise _transient("Given transaction number does not match any in-progress transactions.", 251)
            for t in self.txn.values():
                for name, mine in t.mine.items():
                    held = t.held
                    if held.states.get(name) is t.base.get(name):
                        mine.age = held.age
                        held.states[name] = mine
                        continue
                    now = _writable(held, name)       # someone else committed other rows meanwhile
                    for i in t.touched[name]:
                        if (r := mine.rows.get(i)) is not None and i not in now.rows:
                            r.at = 0   # its place is after those that were committed before it
                        _swap(held.indexes[name], now, i, r)
            self.drop()

    def abort_transaction(self) -> None:
        with self.client.lock:
            if self.state == "none":
                raise InvalidOperation("No transaction started")
            if self.state == "aborted":
                raise InvalidOperation("Cannot call abortTransaction twice")
            if self.state == "committed":
                raise InvalidOperation("Cannot call abortTransaction after calling commitTransaction")
            self.state = "aborted"
            self.drop()

    def end_session(self) -> None:
        if not self.has_ended:
            if self.in_transaction:
                self.abort_transaction()
            self.has_ended = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.end_session()


def _writable(held: Held, name: str) -> State:
    held.make(name)
    st = held.states[name]
    if st.age != held.age:   # someone holds it as it is
        st = held.states[name] = st.copy(held.age)
    return st


def _swap(indexes: dict, st: State, i, new: Row | None, claimed: set | None = None) -> None:
    """Put ``new`` in the place of the row ``i`` (None: take it out), or refuse it for a key that is taken."""
    old = st.rows.get(i)
    if new is old:
        return
    puts = []
    for ix in indexes.values():
        if ix.unique:
            taken = st.taken.setdefault(ix.name, {})
            had, has = ix.keys(old.doc) if old is not None else set(), ix.keys(new.doc) if new is not None else set()
            for k in has:
                if taken.get(k, i) != i:
                    raise _duplicate(ix, new.doc)
            puts.append((ix.name, taken, had - has, has - had))
    for n, taken, out, put in puts:
        for k in out:
            taken.pop(k, None)
        for k in put:
            taken[k] = i
            if claimed is not None:
                claimed.add((n, k))
    st.noted(i, old, new)
    if new is None:
        del st.rows[i]
        return
    if not new.at:   # (one that is put in again as it is, by a commit, has its place)
        new.at = old.at if old is not None else st.last + 1
    st.last = max(st.last, new.at)
    st.rows[i] = new


def _duplicate(ix: Index, doc: dict) -> DuplicateKeyError:
    at = {f: next((None if v is MISSING else v for v, _ in reached(doc, f.split("."))), None) for f in ix.fields}
    words = f"E11000 duplicate key error collection index: {ix.name} dup key: {at!r}"
    return DuplicateKeyError(words, 11000, {"index": 0, "code": 11000, "errmsg": words, "keyPattern": dict(ix.spec["key"]),
                                            "keyValue": at})


_ID = Index({"v": 2, "key": {"_id": 1}, "name": "_id_"})


# -------------------------------------------------------------------------------------------------------------- the client
class Client:
    """In place of a ``pymongo.MongoClient``. It holds its databases in memory and speaks to nothing."""

    def __init__(self):
        self.lock = threading.RLock()
        self.held: dict[str, Held] = {}
        self.codec_options = PLAIN
        self.options = SimpleNamespace(timeout=None)   # (gridfs asks)

    def __getattr__(self, what):
        _unknown(pymongo.MongoClient, what)
        return self[what]

    def __getitem__(self, name: str) -> "Database":
        return Database(self, name)

    def get_database(self, name: str, codec_options=None, read_preference=None, write_concern=None, read_concern=None) -> "Database":
        _answered(write_concern)
        return Database(self, name, codec_options)

    @property
    def admin(self) -> "Database":
        return Database(self, "admin")

    def of(self, name: str) -> Held:
        got = self.held.get(name)
        if got is None:
            got = self.held[name] = Held(name)
        return got

    def list_database_names(self) -> list[str]:
        with self.lock:
            return sorted(n for n, h in self.held.items() if h.states)

    def drop_database(self, name, session=None) -> None:
        with self.lock:
            if session is not None:
                raise NotInStandin("a database dropped in a session")
            self.held.pop(name if isinstance(name, str) else name.name, None)

    def start_session(self, causal_consistency=None, default_transaction_options=None, snapshot=False) -> Session:
        return Session(self, bool(snapshot))

    def close(self) -> None:
        pass


def _none_of(what: str, more: dict) -> None:
    if more := {k: v for k, v in more.items() if v is not None}:
        raise NotInStandin(f"{what} with {', '.join(sorted(more))}")


def _answered(write_concern) -> None:
    """A write is answered here whatever is said of how many servers keep it; one that is not to be answered is refused."""
    if write_concern is not None and not write_concern.acknowledged:
        raise NotInStandin("a write that is not acknowledged")


class _Has:
    """What a database and a collection share: the options documents are read with. (No concern changes what one process sees.)"""
    codec_options = PLAIN
    read_preference = ReadPreference.PRIMARY
    write_concern = WriteConcern()
    read_concern = ReadConcern()


class Database(_Has):
    def __init__(self, client: Client, name: str, codec_options=None):
        self.client, self.name, self.codec_options = client, name, codec_options or client.codec_options

    @property
    def __class__(self):   # gridfs asks whether it was given a database
        return pymongo.database.Database

    def __getattr__(self, what):
        _unknown(pymongo.database.Database, what)
        return self[what]

    def __getitem__(self, name: str) -> "Collection":
        return Collection(self, name)

    def get_collection(self, name: str, codec_options=None, read_preference=None, write_concern=None, read_concern=None) -> "Collection":
        _answered(write_concern)
        return Collection(self, name, codec_options)

    def with_options(self, codec_options=None, read_preference=None, write_concern=None, read_concern=None) -> "Database":
        _answered(write_concern)
        return Database(self.client, self.name, codec_options or self.codec_options)

    def list_collection_names(self, session=None) -> list[str]:
        with self.client.lock:
            return list(self.client.of(self.name).states)

    def list_collections(self, session=None):
        with self.client.lock:
            held = self.client.of(self.name)
            return iter([{"name": n, "type": "collection", "options": {}, "info": {"readOnly": False, "uuid": held.uuids[n]}}
                         for n in held.states])

    def create_collection(self, name: str, **more) -> "Collection":
        _none_of("create_collection", more)
        with self.client.lock:
            held = self.client.of(self.name)
            if name in held.states:
                raise CollectionInvalid(f"collection {name} already exists")
            held.make(name)
        return self[name]

    def drop_collection(self, name, session=None) -> None:
        name = name if isinstance(name, str) else name.name
        with self.client.lock:
            held = self.client.of(self.name)
            if any(name in t.touched for t in held.open):
                raise NotInStandin("a collection dropped while a transaction that wrote to it is open")
            for of in (held.states, held.indexes, held.uuids):
                of.pop(name, None)

    def command(self, command, value=1, **more) -> dict:
        if command == "hello":
            return {"isWritablePrimary": True, "setName": "standin", "ok": 1.0}
        if command == "ping":
            return {"ok": 1.0}
        if command == "getParameter" and set(more) == {"transactionLifetimeLimitSeconds"}:
            return {"transactionLifetimeLimitSeconds": 60, "ok": 1.0}
        if command == "dbHash" and not more:
            with self.client.lock:
                return {"collections": {n: st.md5 for n, st in self.client.of(self.name).states.items()}, "ok": 1.0}
        raise NotInStandin(f"the command {command!r}")


# --------------------------------------------------------------------------------------------------------- the collections
def _operation(fn):
    """One operation: alone on the client, in the transaction its session has open, which an error ends (as on the server)."""
    where = inspect.signature(fn)
    if "session" not in where.parameters:
        raise TypeError(f"{fn.__name__} needs a session")

    def run(self, *a, session=None, **k):
        if session is not None and type(session) is not Session:
            raise NotInStandin("a session of another client")
        with self.database.client.lock:
            try:
                return fn(self, *a, session=session, **k)
            except PyMongoError:
                if session is not None and session.in_transaction:
                    session.gone = True
                    session.drop()
                raise
    run.__name__, run.__doc__ = fn.__name__, fn.__doc__
    return run


@contextlib.contextmanager
def _written():
    """An error of an update or a delete comes back from the server as one of that write."""
    try:
        yield
    except WriteError:
        raise
    except OperationFailure as exc:
        if exc.has_error_label("TransientTransactionError"):
            raise
        raise refused(str(exc.details["errmsg"]), exc.code) from exc


def _same_kind(doc) -> None:
    common.validate_is_document_type("document", doc)


class Collection(_Has):
    def __init__(self, database: Database, name: str, codec_options=None):
        if not name or ".." in name or "$" in name or name[0] == "." or name[-1] == ".":
            raise pymongo.errors.InvalidName(f"collection names must not be {name!r}")
        self.database, self.name, self.codec_options = database, name, codec_options or database.codec_options
        self.full_name = f"{database.name}.{name}"

    @property
    def __class__(self):   # gridfs asks whether it was given a collection
        return pymongo.collection.Collection

    def __getattr__(self, what):
        _unknown(pymongo.collection.Collection, what)
        return self[what]

    def __getitem__(self, name: str) -> "Collection":
        return Collection(self.database, f"{self.name}.{name}", self.codec_options)

    def __eq__(self, other):
        return type(other) is Collection and (self.database.client, self.full_name) == (other.database.client, other.full_name)

    __hash__ = None

    def with_options(self, codec_options=None, read_preference=None, write_concern=None, read_concern=None) -> "Collection":
        _answered(write_concern)
        return Collection(self.database, self.name, codec_options or self.codec_options)

    # what a read or a write is of -----------------------------------------------------------------------------------
    @property
    def _held(self) -> Held:
        return self.database.client.of(self.database.name)

    def _state(self, session, name: str | None = None) -> State | None:
        name, held = name or self.name, self._held
        if session is not None:
            if session.in_transaction:
                t = session.at(held)
                return t.mine.get(name) or t.base.get(name)
            if session.snapshot:
                return session.view(held).get(name)
        return held.states.get(name)

    def _rows_of(self, session):
        def rows(name: str) -> list:
            st = self._state(session, name)
            return [r.doc for r in st.rows.values()] if st else []
        return rows

    def _sent(self, x):
        """A value as the server reads what the driver sends."""
        return bson.decode(bson.encode({"x": x}, False, self.codec_options), PLAIN)["x"]

    def _filter(self, flt):
        """The filter as the server reads it, and its test."""
        if flt is None:
            flt = {}
        common.validate_is_mapping("filter", flt)
        raw = bson.encode(flt, False, self.codec_options)
        got = _FILTERS.get(raw)
        if got is None:
            read = bson.decode(raw, PLAIN)
            if len(_FILTERS) > 20000:
                _FILTERS.clear()
            got = _FILTERS[raw] = (read, compiled(read))
        return got

    def _found(self, session, flt) -> list[Row]:
        read, test = self._filter(flt)
        st = self._state(session)
        if st is None:
            return []
        rows = st.rows
        if "_id" in read:
            x = read["_id"]
            if type(x) is dict and list(x) == ["$in"] and type(x["$in"]) is list and not any(type(i) in (Regex, list) for i in x["$in"]):
                ids = {hold(i) for i in x["$in"]}
                return sorted((r for i in ids if (r := rows.get(i)) is not None and test(r.doc)), key=lambda r: key(r.doc["_id"]))
            if type(x) not in (dict, Regex, list, type(None)):
                r = rows.get(hold(x))
                return [r] if r is not None and test(r.doc) else []
        if not read:
            return list(rows.values())
        some = rows
        if len(rows) > 8:   # only the rows that hold the texts asked for are looked at
            for field, x in read.items():
                texts = [x] if type(x) is str else x["$in"] if type(x) is dict and list(x) == ["$in"] and type(x["$in"]) is list else ()
                if texts and field[0] != "$" and all(type(t) is str for t in texts) and len(got := st.holding(field, texts)) < len(some):
                    some = got
        with working_out():
            found = [r for r in some.values() if test(r.doc)]
        return found if some is rows else sorted(found, key=lambda r: r.at)

    def _row(self, doc) -> Row:
        """A document to insert, as the driver sends it and the server keeps it (its ``_id`` first)."""
        if isinstance(doc, RawBSONDocument):
            raw = doc.raw
            if raw[5:8] != b"_id":
                raise NotInStandin("a raw document whose first field is not its _id")
        else:
            if next(iter(doc)) != "_id":
                doc = {"_id": doc["_id"], **doc}
            raw = bson.encode(doc, False, self.codec_options)
        if len(raw) > MOST_SENT:
            raise DocumentTooLarge(f"BSON document too large ({len(raw)} bytes) - the connected server supports BSON document sizes up "
                                   f"to {MOST_SENT} bytes.")
        if len(raw) > MOST:
            raise refused(f"object to insert too large. size in bytes: {len(raw)}, max size: {MOST}", 10334)
        row = Row(raw)
        if type(row.doc["_id"]) in (list, Regex):
            raise refused("The '_id' value cannot be of type array or regex", 53)
        if any(k.startswith("$") for k in row.doc):
            raise NotInStandin("a document with a field whose name starts with a $")
        return row

    def _store(self, session, i, new: Row | None) -> None:
        """Write one row (None: delete it), in the open transaction or for everyone at once."""
        held, name = self._held, self.name
        if session is not None and session.snapshot:
            raise InvalidOperation("Snapshot reads do not support writes")
        others = [t for t in held.open if session is None or t is not session.txn.get(held.name)]
        if session is None or not session.in_transaction:
            if any(i in t.touched.get(name, ()) for t in others):
                raise NotInStandin("a write that waits for another thread's transaction to end")
            _swap(held.indexes.get(name) or {}, _writable(held, name), i, new)
            return
        t = session.at(held)
        others = [o for o in held.open if o is not t]
        if name not in t.mine:
            held.make(name)
            base = t.base.get(name)
            t.mine[name] = base.copy(None) if base else State({}, {}, None)
            t.touched[name], t.claimed[name] = {}, set()
        mine, base, now = t.mine[name], t.base.get(name), held.states[name]
        if any(i in o.touched.get(name, ()) for o in others) or (now is not base and now.rows.get(i) is not (base.rows.get(i) if base else None)):
            raise held.lost(i)
        indexes, claimed = held.indexes[name], set()
        _swap(indexes, mine, i, new, claimed)
        for n, k in claimed:
            if any((n, k) in o.claimed.get(name, ()) for o in others) or (now is not base and now.taken.get(n, {}).get(k, i) != i):
                raise held.lost(i)
        t.claimed[name] |= claimed
        t.touched[name][i] = True

    def _insert(self, session, row: Row):
        i = hold(row.doc["_id"])
        if session is not None and session.in_transaction:
            t = session.at(self._held)
            st = t.mine.get(self.name) or t.base.get(self.name)
        else:
            st = self._held.states.get(self.name)
        if st is not None and i in st.rows:
            raise _duplicate(_ID, row.doc)
        self._store(session, i, row)

    def _change(self, session, rows: list[Row], change, asked: dict) -> int:
        """Make the change to each row. How many it changed anything in."""
        n = 0
        for r in rows:
            new, counted = made(r.doc, pointed(r.doc, change, asked))
            n += self._put_in_place(session, r, new) or int(counted)
        return n

    def _put_in_place(self, session, r: Row, new: dict) -> int:
        old = r.doc["_id"]
        if "_id" not in new:
            new = {"_id": old, **new}
        if key(new["_id"]) != key(old):
            raise refused(f"After applying the update, the (immutable) field '_id' was found to have been altered to _id: {new['_id']!r}", 66)
        raw = bson.encode(new, False, PLAIN)
        if raw == r.raw:
            return 0
        if len(raw) > MOST:
            raise refused(f"Resulting document after update is larger than {MOST}", 17419)
        self._store(session, hold(old), Row(raw))
        return 1

    # reads -----------------------------------------------------------------------------------------------------------
    def find(self, filter=None, projection=None, skip=0, limit=0, *, sort=None, session=None, batch_size=0, max_time_ms=None,
             **more) -> "Cursor":
        _none_of("find", more)
        self._filter(filter)   # (what the driver, or the stand-in, refuses is refused here)
        return Cursor(self, filter, projection, skip, limit, sort, session)

    def find_one(self, filter=None, projection=None, *, sort=None, session=None, skip=0, max_time_ms=None, **more):
        _none_of("find_one", more)
        if filter is not None and not hasattr(filter, "keys"):
            filter = {"_id": filter}
        for doc in Cursor(self, filter, projection, skip, 1, sort, session):
            return doc
        return None

    @_operation
    def _read(self, c: "Cursor", *, session=None) -> list[bytes]:
        rows = self._found(session, c.filter)
        end = c.skipped + abs(c.most) if c.most else None
        if c.order:
            rows = ordered(rows, c.order, lambda r: r.doc, most=end)
        rows = rows[c.skipped:end]
        if not c.fields:
            return [r.raw for r in rows]
        spec = self._sent(c.fields)
        if any(type(v) in (dict, list, str) for v in spec.values()) or any(k.startswith("$") or ".$" in k for k in spec):
            raise NotInStandin("a projection that does more than keep or leave out fields")
        of = pipeline.projection(spec)
        return [bson.encode(of(r.doc), False, PLAIN) for r in rows]

    @_operation
    def count_documents(self, filter, session=None, skip=0, limit=0, maxTimeMS=None, **more) -> int:
        _none_of("count_documents", more)
        n = max(len(self._found(session, filter)) - skip, 0)
        return min(n, limit) if limit else n

    @_operation
    def estimated_document_count(self, session=None) -> int:
        return len(self._found(session, {}))

    @_operation
    def distinct(self, key_, filter=None, session=None, **more) -> list:
        _none_of("distinct", more)
        got: dict = {}
        for r in self._found(session, filter):
            for v, _ in reached(r.doc, key_.split(".")):
                for x in v if type(v) is list else [v]:
                    if x is not MISSING:
                        got.setdefault(key(x), x)
        return bson.decode(bson.encode({"x": [got[k] for k in sorted(got)]}, False, PLAIN), self.codec_options)["x"]

    @_operation
    def aggregate(self, pipeline_, session=None, collation=None, maxTimeMS=None, batchSize=None, **more):
        _none_of("aggregate", more)
        common.validate_list("pipeline", pipeline_)
        stages = self._sent(list(pipeline_))
        first = stages[0].get("$match") if stages and type(stages[0]) is dict and collation is None else None
        if first is not None and type(first) is dict:   # the filter's own way in, by the _id where it names one
            rows, stages = [r.doc for r in self._found(session, first)], stages[1:]
        else:
            rows = self._rows_of(session)(self.name)
        with collated(words_of(collation) if collation is not None else None):
            got = pipeline.run(rows, stages, self._rows_of(session))
        return iter([bson.decode(bson.encode(d, False, PLAIN), self.codec_options) for d in got])

    # writes ----------------------------------------------------------------------------------------------------------
    @_operation
    def insert_one(self, document, bypass_document_validation=None, session=None, comment=None) -> InsertOneResult:
        _same_kind(document)
        if not (isinstance(document, RawBSONDocument) or "_id" in document):
            document["_id"] = ObjectId()
        row = self._row(document)
        self._insert(session, row)
        return InsertOneResult(document["_id"] if not isinstance(document, RawBSONDocument) else None, True)

    @_operation
    def insert_many(self, documents, ordered=True, bypass_document_validation=None, session=None, comment=None) -> InsertManyResult:
        documents = list(documents)
        if not documents:
            raise TypeError("documents must be a non-empty list")
        self._bulk([InsertOne(d) for d in documents], ordered, session)
        return InsertManyResult([None if isinstance(d, RawBSONDocument) else d["_id"] for d in documents], True)

    @_operation
    def bulk_write(self, requests, ordered=True, bypass_document_validation=None, session=None, comment=None, let=None) -> BulkWriteResult:
        requests = list(requests)
        if not requests:
            raise InvalidOperation("No operations to execute")
        return BulkWriteResult(self._bulk(requests, ordered, session), True)

    def _bulk(self, requests, in_order: bool, session) -> dict:
        got = {"writeErrors": [], "writeConcernErrors": [], "nInserted": 0, "nUpserted": 0, "nMatched": 0, "nModified": 0,
               "nRemoved": 0, "upserted": []}
        rows = {}
        for n, r in enumerate(requests):   # all are written out before any is sent
            if type(r) is InsertOne:
                _same_kind(r._doc)
                if not (isinstance(r._doc, RawBSONDocument) or "_id" in r._doc):
                    r._doc["_id"] = ObjectId()
                rows[n] = self._row(r._doc)
        for n, r in enumerate(requests):
            try:
                if type(r) is InsertOne:
                    self._insert(session, rows[n])
                    got["nInserted"] += 1
                elif type(r) in (UpdateOne, UpdateMany, ReplaceOne):
                    if getattr(r, "_collation", None) or getattr(r, "_array_filters", None) or getattr(r, "_hint", None):
                        raise NotInStandin(f"{type(r).__name__} with a collation, array filters or a hint")
                    m, c, up = self._update(session, r._filter, r._doc, many=type(r) is UpdateMany, upsert=bool(r._upsert),
                                            replace=type(r) is ReplaceOne)
                    if up is not MISSING:
                        got["nUpserted"] += 1
                        got["upserted"].append({"index": n, "_id": up})
                    got["nMatched"] += m
                    got["nModified"] += c
                elif type(r) in (DeleteOne, DeleteMany):
                    got["nRemoved"] += self._delete(session, r._filter, type(r) is DeleteMany)
                else:
                    raise NotInStandin(f"{type(r).__name__} in a bulk write")
            except WriteError as exc:
                op = r._doc if type(r) is InsertOne else {"q": r._filter}
                got["writeErrors"].append({**(exc.details or {}), "index": n, "op": op})
                if in_order or (session is not None and session.in_transaction):
                    break
        if got["writeErrors"]:
            raise BulkWriteError(got)
        return got

    def _update(self, session, flt, change, **how):
        """``(found, changed, the _id an upsert made or MISSING)``."""
        with _written():
            return self._updating(session, flt, change, **how)

    def _updating(self, session, flt, change, *, many: bool, upsert: bool, replace: bool = False, order=None):
        if replace:
            common.validate_ok_for_replace(change)
        else:
            common.validate_ok_for_update(change)
        change = self._sent(change if not isinstance(change, tuple) else list(change))
        rows = self._found(session, flt)
        if order:
            rows = ordered(rows, order, lambda r: r.doc, most=1)
        rows = rows if many else rows[:1]
        if rows:
            if replace:
                return 1, self._put_in_place(session, rows[0], {"_id": rows[0].doc["_id"], **change}), MISSING
            return len(rows), self._change(session, rows, change, self._filter(flt)[0]), MISSING
        if not replace and type(change) is dict:
            from .update import plan
            plan(change, any_element=not upsert)       # a change that can't be read is refused though nothing is found
        if not upsert:
            return 0, 0, MISSING
        read, _ = self._filter(flt)
        start = seeded(read)
        if replace:
            new = {**({"_id": start["_id"]} if "_id" in start else {}), **change}
        else:
            new = changed(start, change, inserting=True)
            if "_id" in start and key(new.get("_id")) != key(start["_id"]):
                raise refused("Performing an update on the path '_id' would modify the immutable field '_id'", 66)
        if "_id" not in new:
            new = {"_id": ObjectId(), **new}
        row = Collection(self.database, self.name, PLAIN)._row(new)
        self._insert(session, row)
        return 0, 0, row.doc["_id"]

    @staticmethod
    def _updated(got) -> UpdateResult:
        n, c, up = got
        raw = {"n": n or int(up is not MISSING), "nModified": c, "ok": 1.0, "updatedExisting": bool(n)}
        if up is not MISSING:
            raw["upserted"] = up
        return UpdateResult(raw, True)

    @_operation
    def update_one(self, filter, update, upsert=False, session=None, **more) -> UpdateResult:
        _none_of("update_one", more)
        return self._updated(self._update(session, filter, update, many=False, upsert=upsert))

    @_operation
    def update_many(self, filter, update, upsert=False, session=None, **more) -> UpdateResult:
        _none_of("update_many", more)
        return self._updated(self._update(session, filter, update, many=True, upsert=upsert))

    @_operation
    def replace_one(self, filter, replacement, upsert=False, session=None, **more) -> UpdateResult:
        _none_of("replace_one", more)
        return self._updated(self._update(session, filter, replacement, many=False, upsert=upsert, replace=True))

    def _delete(self, session, flt, many: bool) -> int:
        with _written():
            rows = self._found(session, flt)
        rows = rows if many else rows[:1]
        for r in rows:
            self._store(session, hold(r.doc["_id"]), None)
        return len(rows)

    @_operation
    def delete_one(self, filter, session=None, **more) -> DeleteResult:
        _none_of("delete_one", more)
        return DeleteResult({"n": self._delete(session, filter, False), "ok": 1.0}, True)

    @_operation
    def delete_many(self, filter, session=None, **more) -> DeleteResult:
        _none_of("delete_many", more)
        return DeleteResult({"n": self._delete(session, filter, True), "ok": 1.0}, True)

    @_operation
    def find_one_and_update(self, filter, update, projection=None, sort=None, upsert=False, return_document=ReturnDocument.BEFORE,
                            session=None, **more):
        _none_of("find_one_and_update", more)
        if projection is not None:
            raise NotInStandin("find_one_and_update with a projection")
        rows = self._found(session, filter)
        if sort:
            rows = ordered(rows, sort, lambda r: r.doc, most=1)
        before = rows[0] if rows else None
        found = {"_id": before.doc["_id"]} if before else filter
        try:
            _, _, up = self._update(session, found, update, many=False, upsert=upsert)
        except DuplicateKeyError:
            raise
        except WriteError as exc:   # (the driver names an error of this command so)
            raise bad(str(exc.details["errmsg"]), exc.code) from exc
        if return_document is ReturnDocument.BEFORE:
            return bson.decode(before.raw, self.codec_options) if before else None
        i = before.doc["_id"] if before else up
        return None if i is MISSING else bson.decode(self._state(session).rows[hold(i)].raw, self.codec_options)

    # indexes ------------------------------------------------------------------------------------------------------------
    def create_index(self, keys, session=None, **options) -> str:
        return self.create_indexes([IndexModel(keys, **options)])[0]

    def create_indexes(self, indexes, session=None) -> list[str]:
        if session is not None:
            raise NotInStandin("indexes made in a session")
        with self.database.client.lock:
            held, names = self._held, []
            held.make(self.name)
            have = held.indexes[self.name]
            for m in indexes:
                spec = bson.decode(bson.encode({"v": 2, **m.document}), PLAIN)
                spec = {k: v for k, v in spec.items() if k == "v" or v is not False}
                spec = {"v": spec["v"], "key": spec["key"], "name": spec["name"], **spec}
                ix, was = Index(spec), have.get(spec["name"])
                names.append(ix.name)
                if was is not None:
                    if was.spec != ix.spec:
                        raise bad("An existing index has the same name as the requested index.", 86)
                    continue
                if any(o.spec["key"] == ix.spec["key"] and list(o.spec["key"]) == list(ix.spec["key"]) for o in have.values()):
                    raise bad("Index already exists with a different name", 85)
                st = _writable(held, self.name)
                if ix.unique:
                    taken: dict = {}
                    for i, r in st.rows.items():
                        for k in ix.keys(r.doc):
                            if taken.setdefault(k, i) != i:
                                raise _duplicate(ix, r.doc)
                    st.taken[ix.name] = taken
                have[ix.name] = ix
            return names

    def drop_index(self, index_or_name, session=None, **more) -> None:
        """Without a word where there is no such collection, as the driver has it; an index that is not there is refused."""
        _none_of("drop_index", more)
        name = pymongo.helpers_shared._gen_index_name(index_or_name) if isinstance(index_or_name, list) else index_or_name
        if session is not None or name == "*":
            raise NotInStandin("indexes dropped in a session" if session is not None else "every index dropped at once")
        with self.database.client.lock:
            held = self._held
            if any(self.name in t.touched for t in held.open):
                raise NotInStandin("an index dropped while a transaction that wrote to its collection is open")
            if self.name not in held.states:
                return
            if name == _ID.name:
                raise bad("cannot drop _id index", 72)
            if name not in held.indexes[self.name]:
                raise bad(f"index not found with name [{name}]", 27)
            _writable(held, self.name).taken.pop(name, None)
            del held.indexes[self.name][name]

    def list_indexes(self, session=None):
        with self.database.client.lock:
            held = self._held
            if self.name not in held.states:
                return iter([])
            return iter([bson.decode(bson.encode(ix.spec)) for ix in [_ID, *held.indexes[self.name].values()]])

    def index_information(self, session=None) -> dict:
        return {i["name"]: {"v": i["v"], "key": list(i["key"].items()), **{k: v for k, v in i.items() if k not in ("v", "key", "name", "ns")}}
                for i in self.list_indexes()}

    def drop(self, session=None, **more) -> None:
        _none_of("drop", more)
        self.database.drop_collection(self.name)


class Cursor:
    def __init__(self, of: Collection, filter, fields, skip, limit, sort, session):
        self.of, self.filter, self.session = of, filter, session
        if fields is not None and not hasattr(fields, "keys"):
            fields = {f: 1 for f in fields} or {"_id": 1}
        self.fields, self.skipped, self.most = fields, skip, limit
        self.order = pymongo.helpers_shared._index_list(sort) if sort else None
        self._rows = None

    def __getattr__(self, what):
        _unknown(pymongo.cursor.Cursor, what)
        raise AttributeError(what)

    def _still(self) -> "Cursor":
        if self._rows is not None:
            raise InvalidOperation("cannot set options after executing query")
        return self

    def sort(self, key_or_list, direction=None) -> "Cursor":
        self._still().order = pymongo.helpers_shared._index_list(key_or_list, direction)
        return self

    def skip(self, n: int) -> "Cursor":
        self._still().skipped = n
        return self

    def limit(self, n: int) -> "Cursor":
        self._still().most = n
        return self

    def max_time_ms(self, ms) -> "Cursor":
        return self._still()

    def batch_size(self, n) -> "Cursor":
        return self._still()

    def __iter__(self):
        return self

    def __next__(self):
        if self._rows is None:
            self._rows = iter(self.of._read(self, session=self.session))
        return bson.decode(next(self._rows), self.of.codec_options)

    next = __next__

    def to_list(self) -> list:
        return list(self)

    def close(self) -> None:
        self._rows = iter(())

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
