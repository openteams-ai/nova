"""The databases conftest.py hands to the tests: what one test did never reaches the next, and the indexes are those Nova makes."""
import secrets
import socket
import threading
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import conftest
import pytest
from conftest import _Asked, _db, _fill, _index, _put_back
from nova.db import INDEXES
from nova.store import Store
from nova.web.server import make_handler


@pytest.fixture
def name():
    n = f"{conftest._PREFIX}_t{secrets.token_hex(3)}"
    yield n
    conftest._BASELINE.pop(n, None)
    _db(n).client.drop_database(n)


@pytest.fixture
def commands(monkeypatch):
    import pymongo.collection as pc
    asked, real = [], pc.Collection.create_indexes
    monkeypatch.setattr(pc.Collection, "create_indexes", lambda self, *a, **k: asked.append(self.name) or real(self, *a, **k))
    return asked


def _nova():
    asked = _Asked()
    conftest.ENSURE(SimpleNamespace(db=asked), INDEXES)
    return asked


def _shape(db):
    return {c: sorted((i["name"], bool(i.get("unique")), str(dict(i.get("partialFilterExpression") or {}))) for i in db[c].list_indexes())
            for c in db.list_collection_names()}


@pytest.mark.integration   # MongoDB's own indexes
def test_the_indexes_are_the_ones_nova_makes_and_each_is_asked_for_once(name, commands):
    conftest.ENSURE(SimpleNamespace(db=_db(name)), INDEXES)  # Nova's own way
    wanted = _shape(_db(name))
    _db(name).client.drop_database(name)
    commands.clear()
    _index(_db(name), _nova())
    assert _shape(_db(name)) == wanted and sorted(commands) == sorted(INDEXES)
    commands.clear()
    Store(conftest.TEST_URI, name).ensure_indexes(INDEXES)  # as a hub that opens asks
    assert commands == []


@pytest.mark.integration   # MongoDB's own indexes
def test_an_open_through_another_address_asks_for_every_index_itself(name, commands):
    """An address names a database user, and MongoDB may refuse one what it let another do."""
    _index(_db(name), _nova())
    commands.clear()
    Store(conftest.TEST_URI + "&appName=another", name).ensure_indexes(INDEXES)
    assert sorted(commands) == sorted(INDEXES)


@pytest.mark.integration   # MongoDB's own indexes
def test_a_collection_dropped_and_made_again_gets_its_indexes_again(name, commands):
    db = _db(name)
    _index(db, _nova())
    wanted = _shape(db)
    db.drop_collection("events")
    db.create_collection("events")
    commands.clear()
    _index(db, _nova())
    assert commands == ["events"] and _shape(db) == wanted


def test_a_prepared_database_has_its_indexes_when_a_hub_opens_it(name, commands):
    db = _db(name)
    _index(db, _nova())
    snap = {c: ([], [(list(i["key"].items()), {k: v for k, v in i.items() if k not in ("key", "v", "ns")})
                     for i in db[c].list_indexes() if i["name"] != "_id_"]) for c in db.list_collection_names()}
    wanted = _shape(db)
    db.client.drop_database(name)
    _fill(name, snap)
    assert _shape(db) == wanted
    commands.clear()
    Store(conftest.TEST_URI, name).ensure_indexes(INDEXES)
    assert commands == []


@pytest.mark.parametrize("did", [
    lambda c: c.insert_many([{"_id": 9}, {"_id": 0}]),
    lambda c: c.delete_one({"_id": 2}),
    lambda c: c.update_one({"_id": 2}, {"$set": {"a": "changed"}}),
    lambda c: (c.delete_one({"_id": 1}), c.insert_many([{"_id": 1, "a": "one"}, {"_id": 9}])),  # nothing lost, but in another order
    lambda c: (c.delete_many({}), c.insert_one({"_id": 7})),
    lambda c: c.drop(),
], ids=["added", "deleted", "changed", "moved to the end", "replaced", "dropped"])
def test_a_database_is_put_back_document_for_document_and_in_order(name, did):
    from bson.raw_bson import RawBSONDocument
    import bson
    docs = [{"_id": 3, "a": "three"}, {"_id": 1, "a": "one"}, {"_id": 2, "a": "two"}]
    _fill(name, {"things": ([RawBSONDocument(bson.encode(d)) for d in docs], [([("a", 1)], {"name": "a_1"})])})
    did(_db(name).things)
    _put_back(name)
    assert list(_db(name).things.find()) == docs
    assert "a_1" in _db(name).things.index_information()


def test_what_a_page_was_still_asked_is_answered_before_a_database_is_put_back(monkeypatch):
    """A browser asks for something as its page is closed (that a lesson is finished), and a server that is closed does not wait for the
    thread that answers it, which then wrote while the database was put back. Undo: the ``t.join()`` of ``_answered``."""
    asked, go, answered, join = threading.Event(), threading.Event(), [], threading.Thread.join

    class Page:
        def handle(self, *asks):
            asked.set()
            go.wait(60)
            answered.append(asks[1])
            return 200, {}, b""

    def waited_for(thread, timeout=None):   # the answer is given once somebody waits for it, never sooner
        go.set()
        join(thread, timeout)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(Page()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with socket.create_connection(("127.0.0.1", httpd.server_port)) as browser:
            browser.sendall(b"GET /last HTTP/1.1\r\nHost: x\r\n\r\n")
            assert asked.wait(60)
        httpd.shutdown()
        httpd.server_close()
        monkeypatch.setattr(threading.Thread, "join", waited_for)
        conftest._answered()
        assert answered == ["/last"]
    finally:
        go.set()
