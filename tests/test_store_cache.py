"""The process-wide cache of the definitions, settings and who may do what: kept between transactions and requests, never stale."""

import pytest

from nova import store as st
from nova.db import SHAPES
from nova.store import Store

pytestmark = pytest.mark.own_shapes  # the store is tried with documents made for the trial, not the hub's


@pytest.fixture
def two(store):
    """Two Stores on one database, as two processes are, each with ``roles`` cached."""
    store.cache("roles", "settings")
    other = Store(database=store.name)
    other.cache("roles", "settings")
    return store, other


class Reads:
    """What reaches the database: the reads of cached collections that neither a memo nor the process's copy answered."""

    def __init__(self, monkeypatch, store_):
        self.n = 0
        real = st.Collection._read
        reads = self

        def counted(self_, key, load, gets=False):
            def counting():
                reads.n += 1
                return load()
            return real(self_, key, counting, gets)
        monkeypatch.setattr(st.Collection, "_read", counted)


def test_no_part_of_the_store_has_a_collection_s_name():
    """``store.<collection>`` is the collection."""
    assert [name for name in SHAPES if hasattr(Store, name)] == []


def test_a_definition_one_store_wrote_is_read_new_by_another_at_its_next_transaction(two):
    a, b = two
    with a:
        a.roles.insert({"_id": "r", "v": 1})
    with b:
        assert b.roles.get("r")["v"] == 1
    with a:
        a.roles.update({"_id": "r"}, {"$set": {"v": 2}})
    with b:
        assert b.roles.get("r")["v"] == 2
    with b.reads_once():
        assert b.roles.get("r")["v"] == 2
    with a:
        a.roles.delete({"_id": "r"})
    with b.reads_once():
        assert b.roles.get("r") is None


def test_a_second_transaction_reads_what_the_first_read_from_the_process_copy(two, monkeypatch):
    a, _ = two
    with a:
        a.roles.insert({"_id": "r", "v": 1})
    reads = Reads(monkeypatch, a)
    for _ in range(3):
        with a:
            assert a.roles.get("r")["v"] == 1
            assert a.roles.find({"v": 1})[0]["_id"] == "r"
            assert a.roles.count() == 1
    assert reads.n == 3  # the get, the find and the count, once, in the first transaction


def test_a_write_that_is_rolled_back_raises_no_counter_and_poisons_nothing(two):
    a, b = two
    with a:
        a.roles.insert({"_id": "r", "v": 1})
    with b:
        b.roles.get("r")
    before = {d["_id"]: d for d in a.db[st.GENS].find()}
    with pytest.raises(RuntimeError):
        with a:
            a.roles.update({"_id": "r"}, {"$set": {"v": 99}})
            assert a.roles.get("r")["v"] == 99
            raise RuntimeError("refused")
    assert {d["_id"]: d for d in a.db[st.GENS].find()} == before
    for s in (a, b):
        with s:
            assert s.roles.get("r")["v"] == 1


def test_a_transaction_that_wrote_a_collection_reads_its_own_write_and_the_process_does_not_keep_it(two):
    a, b = two
    with a:
        a.roles.insert({"_id": "r", "v": 1})
    with pytest.raises(RuntimeError):
        with a:
            assert a.roles.get("r")["v"] == 1
            a.roles.update({"_id": "r"}, {"$set": {"v": 2}})
            assert a.roles.get("r")["v"] == 2      # its own write
            assert a.roles.find()[0]["v"] == 2     # a read it made after the write: never kept for others
            assert a.roles.count({"v": 2}) == 1
            raise RuntimeError("refused")
    for s in (a, b):   # the counter is the old one again: whatever the process holds under it is the old rows
        with s:
            assert s.roles.find()[0]["v"] == 1
            assert s.roles.count({"v": 2}) == 0
    with a:
        a.roles.update({"_id": "r"}, {"$set": {"v": 3}})
        with pytest.raises(RuntimeError):
            with a:
                a.roles.update({"_id": "r"}, {"$set": {"v": 4}})
                raise RuntimeError("undone")
        assert a.roles.get("r")["v"] == 3
    with b:
        assert b.roles.get("r")["v"] == 3


def test_a_request_that_writes_in_a_transaction_reads_what_it_wrote_and_not_what_was_kept_before(two):
    """A page is a request that only reads, but its sign-in may write (the groups a person has now): the rest of it must not
    go by the copy the process kept of the rows before."""
    a, _ = two
    with a:
        a.roles.insert({"_id": "r", "v": 1})
    with a.reads_once():
        assert a.roles.find({"v": 1}) and a.roles.get("r")["v"] == 1   # kept by the process, under the counter as it is
    with a.reads_once():
        assert a.roles.find({"v": 1})
        with a:
            a.roles.update({"_id": "r"}, {"$set": {"v": 2}})
        assert not a.roles.find({"v": 1}) and a.roles.get("r")["v"] == 2
    with a.reads_once():   # and so does the next one
        assert not a.roles.find({"v": 1})


def test_an_older_snapshot_never_gets_newer_rows(two):
    a, b = two
    with a:
        a.roles.insert({"_id": "r", "v": 1})
    with b.reads_once():
        assert b.roles.get("r")["v"] == 1                 # this request has the counters as they are now
        old = b._request.gens["roles"]
        with a:
            a.roles.update({"_id": "r"}, {"$set": {"v": 2}})
        with a:
            assert a.roles.get("r")["v"] == 2              # the process now holds the new counter's rows
        # a read the request makes now finds the database newer than its counters: it is not kept under the old one
        assert b.roles.find()[0]["v"] == 2
        assert st.SHARED.get(b._dbid, "roles", old, ("find", "None", "None", None, 0, None)) is st._MISS
        assert st.SHARED.get(b._dbid, "roles", old, ("get", "r"))["v"] == 1   # what it read in time stays as it was
    with b:
        assert b.roles.find()[0]["v"] == 2


def test_the_process_keeps_the_last_two_counters_of_a_collection_and_a_bounded_number_of_reads(two, monkeypatch):
    a, _ = two
    with a:
        a.roles.insert({"_id": "r", "v": 0})
    for n in range(1, 5):
        with a:
            a.roles.update({"_id": "r"}, {"$set": {"v": n}})
        with a:
            a.roles.get("r")
    held = [k for k in st.SHARED.rows if k[0] == a._dbid and k[1] == "roles"]
    assert len({k[2] for k in held}) == 2
    monkeypatch.setattr(st.SHARED, "MAX", 3)
    with a:
        for n in range(10):
            a.roles.find({"v": n})
    assert len(st.SHARED.rows) <= 3


def test_every_read_is_given_a_copy(two):
    a, _ = two
    with a:
        a.roles.insert({"_id": "r", "tags": ["x"], "o": {"k": 1}})
    for _ in range(2):
        with a:
            row = a.roles.get("r")
            row["tags"].append("y")
            row["o"]["k"] = 2
            got = a.roles.find()[0]
            got["tags"].append("z")
    with a:
        assert a.roles.get("r") == {"_id": "r", "tags": ["x"], "o": {"k": 1}}
        assert a.roles.find()[0]["tags"] == ["x"]


def test_outside_any_transaction_or_request_every_read_goes_to_the_database(two, monkeypatch):
    a, b = two
    with a:
        a.roles.insert({"_id": "r", "v": 1})
    with a:
        a.roles.get("r")
    reads = Reads(monkeypatch, a)
    for _ in range(3):
        a.roles.get("r")
    assert reads.n == 3


def test_a_write_outside_a_transaction_raises_the_counter(two):
    a, b = two
    with a:
        pass   # the first transaction makes the counters
    a.roles.insert({"_id": "r", "v": 1})
    with b.reads_once():
        assert b.roles.get("r")["v"] == 1
    a.roles.update({"_id": "r"}, {"$set": {"v": 2}})
    with b.reads_once():
        assert b.roles.get("r")["v"] == 2


def test_a_collection_with_no_counter_is_not_kept(two, monkeypatch):
    a, _ = two
    with a:
        a.roles.insert({"_id": "r", "v": 1})
    a.db.cache_gens.delete_one({"_id": "roles"})   # the counter is gone (the database was emptied around the store)
    reads = Reads(monkeypatch, a)
    for _ in range(2):
        with a:
            a.roles.get("r")
    assert reads.n == 2


def test_rows_loaded_around_the_store_are_read_new_after_the_counters_are_raised(two):
    a, b = two
    with a:
        a.roles.insert({"_id": "r", "v": 1})
    with b:
        assert b.roles.get("r")["v"] == 1
    a.db.roles.replace_one({"_id": "r"}, {"_id": "r", "v": 2})   # a load writes around the store ...
    a.bumped(["roles"])                                          # ... and raises the counters
    for s in (a, b):
        with s:
            assert s.roles.get("r")["v"] == 2


def test_forgetting_the_cache_makes_the_next_read_go_to_the_database(two, monkeypatch):
    a, _ = two
    with a:
        a.roles.insert({"_id": "r", "v": 1})
    with a:
        a.roles.get("r")
    a.forget_cache()
    reads = Reads(monkeypatch, a)
    with a:
        a.roles.get("r")
    assert reads.n == 1


def test_a_fixed_action_reads_no_cached_collection_from_the_database_once_the_process_holds_them(hub, monkeypatch):
    """The guard of the gain: what an action asks of the database, once the definitions are in the process's copy."""
    asked = []
    real = st.Collection._read

    def counted(self_, key, load, gets=False):
        def counting():
            asked.append(self_.name)
            return load()
        return real(self_, key, counting, gets)
    monkeypatch.setattr(st.Collection, "_read", counted)

    def action():
        with hub.db:   # a transaction that reads the definitions, roles and settings, as every write does
            hub.record_types()
            hub.db.roles.find()
            hub.db.data_classes.find()
            for table, _ in hub.KINDS.values():
                hub.db[table].find({"status": "active"})
    action()
    asked.clear()
    for _ in range(3):
        hub._defs_reset()
        action()
    assert [n for n in asked if n in hub.db.cached] == []


def test_a_share_or_an_unshare_one_store_made_takes_effect_at_the_next_transaction_of_another(store):
    from nova.authz import LocalAuthorizer
    a = LocalAuthorizer(store)
    other = Store(database=store.name)
    b = LocalAuthorizer(other)
    a.write([("group:x", "member", "member:p")])
    with other:
        assert b.read(obj="group:x") == [("group:x", "member", "member:p")]
    a.delete([("group:x", "member", "member:p")])
    with other:
        assert b.read(obj="group:x") == []
    a.write([("group:x", "member", "member:q")])
    with other.reads_once():
        assert b.read(obj="group:x") == [("group:x", "member", "member:q")]


def test_an_agent_step_reads_the_definitions_once_and_the_rest_as_it_is(hub, monkeypatch):
    from nova.agents.runner import AgentRunner, LocalClient
    me = next(m["id"] for m in hub.members("agent"))
    runner = AgentRunner(LocalClient(hub, me), hub.models, lambda *_: None)
    asked = []
    real = st.Collection._read

    def counted(self_, key, load, gets=False):
        def counting():
            asked.append(self_.name)
            return load()
        return real(self_, key, counting, gets)
    monkeypatch.setattr(st.Collection, "_read", counted)
    with hub.db:   # makes the counters
        hub.db.roles.find()
    with runner._step_scope():
        asked.clear()
        for _ in range(4):
            hub.db.roles.find({"x": 1})      # a cached collection: read once in the step
            hub.db.items.find({"x": 1})      # one that changes as the step works: read each time
        assert asked.count("roles") == 1
        assert asked.count("items") == 4
    asked.clear()
    hub.db.roles.find({"x": 1})
    hub.db.roles.find({"x": 1})
    assert asked.count("roles") == 2   # outside the step, as before
