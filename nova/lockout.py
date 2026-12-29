"""An upgrade that changes more records than one transaction holds, made with everyone locked out of Nova.

MongoDB ends a transaction after a minute, so an upgrade that does more is worked out beside the database there is: every
collection is copied, on the server, to one of the same name behind ``upgrade-<token>.``; a hub of its own on those copies
(``SideStore``) makes the upgrade as any other, with no limit to how long it takes; and the copies take the place of the
collections they were made of. It is still whole or not at all, by one mark (``store.SHUT``, a document among the store's
counters):

1. The mark is set, ``aside``: from then on every read of the counters, so every request, tick, job, agent's round and transaction
   of every process on the database, is refused with ``store.Shut``, in words (``Store._load_gens``). A short wait
   (``store.WAIT_SECONDS``) lets what was already going on end.
2. The upgrade is made on the copies. When it fails, or its process stops, they are dropped and the mark is taken away: nothing
   that people had was touched.
3. The mark becomes ``decided``, in one write: that is the moment the upgrade is made. The copies are put in place (a rename each,
   made by the server at once; the track, which is only ever added to, is given its new events) and the mark is taken away.
   Each of these may be done again, so whoever finds a mark that says ``decided`` finishes it.

A lock-out never outlives its upgrade. Whoever is refused by a mark, or opens a hub and finds one, looks whether the process that set
it is still at it (``_over``), and else ends it by what the mark says (``settle``), having made it their own first. A process taken for
gone that was only slow finds the mark is no longer its own and puts nothing in place, so being wrong about it costs the upgrade, never a
record."""

from __future__ import annotations

import os
import secrets
import threading
import time

from pymongo import IndexModel
from pymongo.errors import BulkWriteError, DuplicateKeyError, OperationFailure, PyMongoError
from pymongo.write_concern import WriteConcern

from . import store as st
from .store import DESC, GENS, SHUT, SIDE, Shut, Store

BEAT_SECONDS = 20.0     # how often a process says that it is still at it
KEPT_MS = 180_000       # how long that holds, for one that cannot be looked for (another machine's)
UPGRADES = "upgrades"   # the counter raised by each upgrade put in place
ADDED_TO = ("events",)  # collections that are never replaced: they are given what is new
_AT_IT: set[str] = set()   # the marks this process holds


class Ended(Exception):
    """The upgrade was ended by another process, which took this one for gone: nothing of it is put in place."""


class NoRoom(Exception):
    """There is no room on the database's disk for the copies."""


class _Side:
    """The database as an upgrade on the side sees it: the copies, under the names they stand for. Files are the database's own (they
    are named by what is in them, so one an upgrade that failed left behind is harmless), and so are the locks."""

    def __init__(self, db, prefix: str):
        self._db, self._prefix = db, prefix

    def _named(self, name: str) -> str:
        return name if name == "locks" or name.startswith("files.") else self._prefix + name

    def __getitem__(self, name: str):
        return self._db[self._named(name)]

    def list_collection_names(self) -> list[str]:
        return [n.removeprefix(self._prefix) for n in self._db.list_collection_names()
                if n.startswith((self._prefix, "files."))]

    def drop_collection(self, name: str):
        return self._db.drop_collection(self._named(name))

    def __getattr__(self, name: str):
        return getattr(self._db, name)


class _NoTransaction:
    """What stands for a session: the copies are one process's alone, and thrown away whole."""
    in_transaction = False

    def commit_transaction(self) -> None: ...
    def end_session(self) -> None: ...


class SideStore(Store):
    """The store on the copies. A block is no transaction of MongoDB's (nothing limits it, and nobody else writes here); an inner block
    that fails is undone as ever, and an outermost one that fails ends the upgrade (``spoiled``)."""
    KEEPS = 5000   # reads by id kept in one block, which here may go over every record there is

    def __init__(self, store: Store, token: str):
        super().__init__(store.uri, store.name, client=store.client)
        # nothing here has to last by itself: the mark that decides is written for certain, and all that was written before it is then
        self.db = _Side(self.db.with_options(write_concern=WriteConcern(w=1, j=False)), f"{SIDE}{token}.")
        self._dbid = (store.uri, f"{store.name}/{token}")
        self.spoiled: BaseException | None = None

    def _opened(self):
        return _NoTransaction()

    def _give_lease(self) -> None: ...

    def session(self):
        return None

    def _send(self, coll: str, docs: list[dict], s=None) -> None:
        super()._send(coll, docs)

    def _memo_of(self, coll: str, gets: bool = False) -> dict | None:
        memo = super()._memo_of(coll, gets)
        if gets and memo is not None and len(memo) > self.KEEPS:
            memo.clear()
        return memo

    def __enter__(self):
        if self.spoiled is not None and not self.in_transaction():
            raise Ended(str(self.spoiled)) from self.spoiled
        return super().__enter__()

    def __exit__(self, exc_type, exc, tb):
        if self._depth == 1 and (exc is not None or self._doomed or self._veto):
            self.spoiled = exc or self._veto or Ended("the upgrade was lost")
            self._survivors = []   # what was to outlive the failure would be written to the copies
        return super().__exit__(exc_type, exc, tb)

    def delete_file(self, file_id: str) -> None: ...   # the database's own, whatever becomes of the copies

    def drop_database(self) -> None:
        raise RuntimeError("this is an upgrade's copy of the database")


def _raw(store: Store):
    """The database with every value as it is stored (exact numbers among them), its writes kept for certain."""
    return store.client.get_database(store.name, write_concern=WriteConcern("majority"))


def _me() -> dict:
    return {"host": st._HOST, "pid": os.getpid()}


_STILL = {"$add": ["$$NOW", KEPT_MS]}


def _over(store: Store, mark: dict) -> bool:
    """Whether the process that holds the mark is gone: it is this one, which no longer works at it; one of this machine that is
    not there any more; or one that has not said for long that it is at it."""
    if mark.get("host") == st._HOST:
        if mark.get("pid") == os.getpid():
            return mark["owner"] not in _AT_IT
        if not st._alive(mark.get("pid")):
            return True
    return _raw(store)[GENS].find_one({"_id": SHUT, "owner": mark["owner"], "$expr": {"$lt": ["$until", "$$NOW"]}}) is not None


def settle(store: Store) -> bool:
    """End an upgrade whose process is gone, by what its mark says: put in place when it was decided, else thrown away. True when
    nobody is locked out any more."""
    marks = _raw(store)[GENS]
    mark = marks.find_one({"_id": SHUT})
    if mark is None:
        return True
    if not _over(store, mark):
        return False
    mine = f"{st._HOST}:{os.getpid()}:{secrets.token_hex(6)}"
    _AT_IT.add(mine)
    try:
        if marks.update_one({"_id": SHUT, "owner": mark["owner"]}, [{"$set": {"owner": mine, **_me(), "until": _STILL}}]).matched_count:
            (_put_in_place if mark["state"] == "decided" else _throw_away)(store, mark["token"])
    finally:
        _AT_IT.discard(mine)
    return marks.find_one({"_id": SHUT}) is None


def opened(store: Store, read_only: bool = False) -> None:
    """Asked where a database is opened: refused while everyone is locked out. An upgrade whose process is gone is settled first
    (``read_only``: by the next who may write)."""
    mark = _raw(store)[GENS].find_one({"_id": SHUT})
    if mark is not None and (read_only or not settle(store)):
        raise Shut(mark)


def outlasted(fn, every: float = 5.0):
    """``fn()``, again until nobody is locked out any more: for what must be written down whatever happens meanwhile."""
    while True:
        try:
            return fn()
        except Shut:
            time.sleep(every)


def _sides(store: Store, token: str = "") -> list[str]:
    return sorted(n for n in store.client.get_database(store.name).list_collection_names() if n.startswith(SIDE + token))


def _throw_away(store: Store, token: str) -> None:
    db = _raw(store)
    for name in _sides(store, token):
        db.drop_collection(name)
    db[GENS].delete_one({"_id": SHUT, "token": token})


def _put_in_place(store: Store, token: str) -> None:
    db, prefix = _raw(store), f"{SIDE}{token}."
    for side in _sides(store, token):
        name = side.removeprefix(prefix)
        if name == GENS:
            continue
        if name in ADDED_TO:
            _add_what_is_new(db, side, name)
            db.drop_collection(side)
            continue
        try:
            db[side].rename(name, dropTarget=True)
        except OperationFailure as exc:
            if exc.code != 26:   # NamespaceNotFound: another process that settles it was there first
                raise
    counted = {"$inc": {"gen": 1}, "$set": {"tok": secrets.token_hex(6)}}
    db[GENS].update_one({"_id": UPGRADES}, counted, upsert=True)
    db[GENS].update_many({"_id": {"$nin": [SHUT, UPGRADES]}}, counted)   # so every process reads anew all that it kept
    db.drop_collection(prefix + GENS)
    db[GENS].delete_one({"_id": SHUT, "token": token})


def _add_what_is_new(db, side: str, name: str) -> None:
    last = db[name].find_one({}, {"_id": 1}, sort=[("_id", DESC)])
    rows = db[side].find({"_id": {"$gt": last["_id"]}} if last else {}).sort("_id", 1)
    while chunk := [r for _, r in zip(range(500), rows)]:
        try:
            db[name].insert_many(chunk, ordered=False)
        except BulkWriteError as exc:
            if any(e.get("code") != 11000 for e in exc.details.get("writeErrors", [])):
                raise


def _room(store: Store) -> None:
    db = _raw(store)
    said, files = db.command("dbStats"), db.command("collStats", "files.chunks")
    needs = said.get("storageSize", 0) + said.get("indexSize", 0) - files.get("storageSize", 0) - files.get("totalIndexSize", 0)
    free = said.get("fsTotalSize", 0) - said.get("fsUsedSize", 0)
    if said.get("fsTotalSize") and free < 2 * needs:
        raise NoRoom(f"the database's disk has {free // 2 ** 20:,} MB free, and this upgrade works on a copy of the database, "
                     f"which takes about {needs // 2 ** 20:,} MB: make room for twice that first")


def _copied(store: Store, prefix: str) -> None:
    """Every collection but the files, with its indexes, made by the server."""
    db = _raw(store)
    for name in [*store.collections(), GENS]:
        db[name].aggregate([*([{"$match": {"_id": {"$ne": SHUT}}}] if name == GENS else []), {"$out": prefix + name}])
        indexes = [dict(i) for i in db[name].list_indexes() if i["name"] != "_id_"]
        if indexes:
            db[prefix + name].create_indexes([IndexModel(list(i.pop("key").items()), **{k: v for k, v in i.items() if k not in ("v", "ns")})
                                              for i in indexes])


def _goes_on(store: Store, prefix: str) -> bool:
    """Whether the copies' track is the database's with more at its end: nothing was added to that one since it was copied."""
    db = _raw(store)
    for name in ADDED_TO:
        last = db[name].find_one({}, sort=[("_id", DESC)])
        if last is not None and db[prefix + name].find_one({"_id": last["_id"]}) != last:
            return False
    return True


class LockOut:
    """``with LockOut(store, at="14:02") as side:`` everyone is locked out, and what is done to ``side`` takes the place of the
    database when the block ends; nothing of it does when the block, or this process, fails. ``at``: since when, as people read it.
    ``begun`` is set once nobody comes in any more. ``doing``: what is done meanwhile, as everyone is told ("" : an upgrade)."""

    def __init__(self, store: Store, at: str, begun: threading.Event | None = None, doing: str = ""):
        self.store, self.at, self.begun, self.doing = store, at, begun or threading.Event(), doing
        self.token = secrets.token_hex(6)
        self.owner = f"{st._HOST}:{os.getpid()}:{self.token}"
        self._ends = threading.Event()

    def __enter__(self) -> SideStore:
        _room(self.store)
        store, marks = self.store, _raw(self.store)[GENS]
        _AT_IT.add(self.owner)
        try:
            with store.lock:   # with the writers' lease, so no transaction is open as the mark is set
                store._take_lease()
                try:
                    marks.insert_one({"_id": SHUT, "token": self.token, "owner": self.owner, **_me(), "state": "aside", "at": self.at,
                                      **({"doing": self.doing} if self.doing else {})})
                    marks.update_one({"_id": SHUT}, [{"$set": {"until": _STILL}}])
                except DuplicateKeyError:
                    raise Shut(marks.find_one({"_id": SHUT}) or {}) from None
                finally:
                    store._give_lease()
        except BaseException:
            _AT_IT.discard(self.owner)
            raise
        self.begun.set()
        self.side = SideStore(store, self.token)
        self._beats = threading.Thread(target=self._beat, name="upgrade-beat", daemon=True)
        self._beats.start()
        try:
            for name in _sides(store):   # what one that was ended left, writing on
                if not name.startswith(SIDE + self.token):
                    _raw(store).drop_collection(name)
            self._ends.wait(st.WAIT_SECONDS)
            _copied(store, f"{SIDE}{self.token}.")
        except BaseException:
            self._end(False)
            raise
        return self.side

    def __exit__(self, exc_type, exc, tb) -> None:
        self._end(exc is None and self.side.spoiled is None)
        if exc is None and self.side.spoiled is not None:
            raise Ended(str(self.side.spoiled)) from self.side.spoiled

    def _beat(self) -> None:
        marks = _raw(self.store)[GENS]
        while not self._ends.wait(BEAT_SECONDS):
            try:
                if not marks.update_one({"_id": SHUT, "owner": self.owner}, [{"$set": {"until": _STILL}}]).matched_count:
                    self.side.spoiled = Ended("another process ended it")
                    return
            except Exception:  # noqa: BLE001 - the database could not be reached: said again at the next beat
                pass

    def _end(self, good: bool) -> None:
        marks = _raw(self.store)[GENS]
        try:
            if not good:
                _throw_away(self.store, self.token)
                return
            mine = {"_id": SHUT, "owner": self.owner, "state": "aside"}
            goes_on = _goes_on(self.store, f"{SIDE}{self.token}.")
            if goes_on and marks.update_one(mine, {"$set": {"state": "decided"}}).matched_count:
                _put_in_place(self.store, self.token)
                return
            ended = marks.find_one(mine) is None   # (its copies were thrown away: what it wrote since goes too)
            _throw_away(self.store, self.token)
            raise Ended("another process ended it" if ended else "something was written to the track meanwhile")
        except PyMongoError as exc:   # whether it was decided is on the database: whoever reaches it again goes by that
            if good:
                raise Shut({"at": self.at, "doing": self.doing}) from exc
        finally:   # what could not be ended here (the database is away) is settled by whoever finds the mark
            self._ends.set()
            _AT_IT.discard(self.owner)
            self.store.forget_cache()
            st.SHARED.forget(self.side._dbid)
