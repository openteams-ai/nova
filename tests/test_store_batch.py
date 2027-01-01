"""Batched database work: ``get_many`` reads several documents by id in one query, and a transaction sends its plain inserts
(events, runs, items, tuples) together, before anything reads or changes the collection and before it commits."""

import pytest

import station
from conftest import M
from conftest import M, collection_class
from nova import drawings
from nova.groups import HUB
from nova.store import DuplicateKey, Transient
from test_advance import _chore, chores  # noqa: F401  (the fixture and the helper of a record that walks a workflow)

pytestmark = pytest.mark.own_shapes

READS = ("find", "find_one", "count_documents", "distinct", "aggregate")
WRITES = ("insert_one", "insert_many", "update_one", "update_many", "replace_one", "delete_one", "delete_many",
          "find_one_and_update", "bulk_write")


class Trips:
    """The round trips that reach MongoDB, by (operation, collection), counted outside the driver's own calls inside one another."""

    def __init__(self, monkeypatch):
        self.log: list[tuple[str, str]] = []
        self.depth = 0
        for name in READS + WRITES:
            monkeypatch.setattr(collection_class(), name, self._wrap(name, getattr(collection_class(), name)))

    def _wrap(self, name, real):
        def run(coll, *a, **k):
            if self.depth:
                return real(coll, *a, **k)
            self.log.append((name, coll.name))
            self.depth += 1
            try:
                return real(coll, *a, **k)
            finally:
                self.depth -= 1
        return run

    def of(self, coll, *ops):
        return [o for o, c in self.log if c == coll and (not ops or o in ops)]

    def reads(self, coll=None):
        return len([1 for o, c in self.log if o in READS and (coll is None or c == coll)])

    def writes(self, coll=None):
        return len([1 for o, c in self.log if o in WRITES and (coll is None or c == coll)])


@pytest.fixture
def trips(monkeypatch):
    return Trips(monkeypatch)


# ------------------------------------------------------------------------------------------------------- get_many
def test_get_many_gives_the_rows_in_the_order_asked_with_none_for_a_missing_id(store, trips):
    for i in "abc":
        store.recs.insert({"_id": i, "n": i})
    trips.log.clear()
    got = store.recs.get_many(["c", "zz", "a", "c", None])
    assert [g and g["_id"] for g in got] == ["c", None, "a", "c", None]   # as long as the ids, a missing id and None give None
    assert got[0] is not got[3] and got[0] == got[3]                      # an id asked twice: two copies of its row
    assert trips.of("recs") == ["find"]                                   # one query for all of them
    assert store.recs.get_many([]) == []
    assert trips.of("recs") == ["find"]                                   # nothing asked, nothing read


def test_get_many_is_served_from_the_transactions_memo_and_asks_only_for_what_it_has_not_read(store, trips):
    store.memoized_gets.add("recs")
    for i in "abcd":
        store.recs.insert({"_id": i})
    with store:
        store.recs.get("a")
        trips.log.clear()
        assert [g["_id"] for g in store.recs.get_many(["a", "b", "c"])] == ["a", "b", "c"]
        assert trips.of("recs") == ["find"]               # b and c, not a
        store.recs.get_many(["a", "b", "c"])
        assert store.recs.get("c")["_id"] == "c"
        assert trips.of("recs") == ["find"]               # every one of them is in the memo now: none was asked
        assert store.recs.get_many(["zz"]) == [None] and store.recs.get("zz") is None
        assert trips.of("recs") == ["find", "find"]       # the missing row is kept as missing too: one query for it
        store.recs.set("a", {"x": 1})                     # a write by id forgets that row only
        trips.log.clear()
        assert store.recs.get("b")["_id"] == "b" and trips.of("recs") == []   # b stands in the memo
        assert store.recs.get_many(["a", "b"])[0]["x"] == 1
        assert trips.of("recs") == ["find"]


def test_get_many_takes_what_the_process_holds_of_a_cached_collection(store, trips):
    store.cache("roles")
    store.roles.insert({"_id": "r1", "v": 1})
    with store:
        assert store.roles.get_many(["r1", "r2"])[0]["v"] == 1
    trips.log.clear()
    with store:
        assert store.roles.get_many(["r2", "r1"])[1]["v"] == 1
        assert store.roles.get_many(["r1"])[0]["v"] == 1
    assert trips.reads("roles") == 0                        # the second transaction asked the process's copy


# ------------------------------------------------------------------------------------------------------ grouped inserts
def test_a_transaction_sends_its_inserts_to_a_grouped_collection_together_and_reads_its_own_writes(store, trips):
    with store:
        for i in range(5):
            store.items.insert({"_id": f"i{i}", "n": i})
        assert trips.writes("items") == 0                   # held
        assert store.items.get("i3")["n"] == 3              # a read sends them first
        assert trips.of("items", "insert_one", "insert_many") == ["insert_many"]
        store.items.insert({"_id": "i5", "n": 5})
        assert store.items.count() == 6
        store.items.insert({"_id": "i6"})
        store.items.update({"_id": "i6"}, {"$set": {"n": 6}})        # an update sends them first, and finds its row
        store.items.insert({"_id": "i7"})
        assert store.items.delete({"_id": "i7"}) == 1               # so does a delete
        store.items.insert({"_id": "i8"})
        assert store.items.find_one_and_update({"_id": "i8"}, {"$set": {"n": 8}})["n"] == 8
        store.items.insert({"_id": "i9"})
        assert [d["_id"] for d in store.items.aggregate([{"$match": {"_id": "i9"}}])] == ["i9"]
    assert sorted(d["_id"] for d in store.items.find()) == ["i0", "i1", "i2", "i3", "i4", "i5", "i6", "i8", "i9"]


def test_inserts_still_held_at_the_end_of_the_transaction_are_sent_before_it_commits(store, trips):
    with store:
        store.runs.insert({"_id": "r1"})
        store.runs.insert_many([{"_id": "r2"}, {"_id": "r3"}])
        assert trips.writes("runs") == 0
    assert trips.of("runs", "insert_one", "insert_many") == ["insert_many"]    # one trip for the three
    assert sorted(d["_id"] for d in store.runs.find()) == ["r1", "r2", "r3"]


def test_a_collection_that_is_not_grouped_and_a_write_outside_a_transaction_are_sent_at_once(store, trips):
    store.runs.insert({"_id": "outside"})
    assert trips.of("runs", "insert_one") == ["insert_one"]
    with store:
        store.recs.insert({"_id": "x"})
        assert trips.of("recs", "insert_one") == ["insert_one"]


def test_each_inserted_row_is_logged_written_and_undone_on_its_own(store, trips):
    seen = []
    store.on_write.append(seen.append)
    with pytest.raises(RuntimeError):
        with store:
            store.items.insert({"_id": "keep-until-the-end"})
            with pytest.raises(KeyError):
                with store:
                    store.items.insert({"_id": "a"})
                    store.items.insert({"_id": "b"})
                    assert store.items.get("a") is not None          # "a" and "b" are in the database now
                    store.items.insert({"_id": "c"})                 # ... and "c" is held
                    raise KeyError("this block")
            assert trips.of("items", "delete_one") == ["delete_one", "delete_one"]   # a and b are taken back; c was never sent
            assert [d["_id"] for d in store.items.find()] == ["keep-until-the-end"]
            assert "items" in seen
            store.items.insert({"_id": "later"})
            raise RuntimeError("the whole transaction")
    assert store.items.count() == 0
    assert store.items.get("later") is None and store.items.get("c") is None


def test_a_rolled_back_group_that_was_never_read_is_never_sent(store, trips):
    with pytest.raises(RuntimeError):
        with store:
            store.tuples.insert_many([{"_id": "t1"}, {"_id": "t2"}])
            raise RuntimeError("refused")
    assert trips.writes("tuples") == 0 and store.tuples.count() == 0


def test_a_duplicate_in_a_group_is_refused_at_the_read_and_leaves_nothing_behind(store):
    store.items.insert({"_id": "taken"})
    with pytest.raises(DuplicateKey) as raised:
        with store:
            store.items.insert({"_id": "n1"})
            store.items.insert({"_id": "taken"})
            store.items.insert({"_id": "n2"})
            store.items.count()                                   # the group is sent here and refused
    assert all(w in str(raised.value) for w in ("items", "3 documents sent together", "key that is taken"))
    assert [d["_id"] for d in store.items.find()] == ["taken"]


def test_a_duplicate_in_a_group_is_refused_at_the_commit_when_nothing_read_the_collection(store):
    store.items.insert({"_id": "taken"})
    with pytest.raises(DuplicateKey):
        with store:
            store.recs.insert({"_id": "other-work"})
            store.items.insert({"_id": "taken"})
    assert store.recs.count() == 0 and [d["_id"] for d in store.items.find()] == ["taken"]


def test_a_duplicate_event_loses_the_transaction_so_that_it_is_run_again(store):
    store.events.insert({"_id": 1})
    with pytest.raises(Transient):
        with store:
            store.items.insert({"_id": "x"})
            store.events.insert({"_id": 1})
    assert store.items.count() == 0
    with pytest.raises(Transient):                                # and at the commit, where nothing read the events
        with store:
            store.events.insert({"_id": 1})
    # atomic() runs the unit again: the second try finds the head as it is
    tries = []

    def unit():
        tries.append(1)
        store.events.insert({"_id": 1 if len(tries) == 1 else 2})
        store.events.count()
    store.atomic(unit)
    assert len(tries) == 2 and sorted(d["_id"] for d in store.events.find()) == [1, 2]


def test_the_last_that_is_held_is_given_as_a_copy_and_nothing_outside_a_transaction(store):
    assert store.events.last_held() is None
    with store:
        store.events.insert({"_id": 1, "hash": "a"})
        store.events.insert({"_id": 2, "hash": "b"})
        held = store.events.last_held()
        assert held == {"_id": 2, "hash": "b"}
        held["hash"] = "changed"
        assert store.events.last_held()["hash"] == "b"
        store.events.count()
        assert store.events.last_held() is None                    # sent


def test_an_event_copies_one_of_those_that_wait_however_many_do(hub, monkeypatch):
    from nova import store as storemod
    copied, clone = [], storemod._clone
    monkeypatch.setattr(storemod, "_clone", lambda x: (copied.append(1) if isinstance(x, dict) and "prev" in x else None, clone(x))[1])
    with hub.db:
        for n in range(60):
            hub.track.append({"id": "hub", "kind": "automation"}, "record.updated", f"Note/{n}")
        assert len(copied) <= 2 * 60 + 2   # as it is put in, and as the one after it asks for its number


def test_a_document_changed_after_it_was_inserted_is_inserted_as_it_was(store):
    doc = {"_id": "d", "n": 1, "parts": [1]}
    with store:
        store.items.insert(doc)
        doc["n"] = 2
        doc["parts"].append(2)
    assert store.items.get("d") == {"_id": "d", "n": 1, "parts": [1]}


def test_the_track_numbers_each_event_after_the_one_it_holds_and_chains_them(hub, trips):
    amara = M(hub, "amara")
    with hub.db:
        first = hub.track.append(amara, "a.one", "X/1")
        second = hub.track.append(amara, "a.two", "X/1")
        third = hub.track.append(amara, "a.three", "X/1")
        assert trips.of("events", "find", "find_one").count("find") <= 1   # the head once, then from what is held
    rows = {e["seq"]: e for e in hub.db.events.find({"seq": {"$in": [first, second, third]}})}
    assert second == first + 1 and third == second + 1
    assert rows[second]["prev"] == rows[first]["hash"] and rows[third]["prev"] == rows[second]["hash"]


# ----------------------------------------------------------------------------------------------------------------- the guard
def _walked(hub, ref, trips):
    """A record made under its workflow, its first step claimed and done: the round trips each part took."""
    from conftest import item_for
    from test_advance import _run
    amara = M(hub, "amara")
    made = (trips.reads(), trips.writes(), trips.of("events", "insert_one", "insert_many"))
    item = item_for(hub, _run(hub, ref), "take")
    hub.engine.claim(amara, item)
    hub.engine.complete(amara, item, {"note": "started", "outcome": "took"})
    return made, (trips.reads(), trips.writes(), trips.of("events", "insert_one", "insert_many"))


def test_a_fixed_action_stays_within_its_round_trips(chores, monkeypatch):
    """Upper bounds, so the gain cannot slip back: a record made under a workflow, then its first step claimed and done. Counted at
    MongoDB (not at the store): each bound is the number measured, with a little room."""
    hub = chores
    # what is worked out of the definitions is read once after one changed, as some just did, and kept: no action's own. A first chore
    # reads it (which groups are offered, the types of space, who may make what), and the one counted after it pays for itself alone
    M(hub, "amara")
    trips = Trips(monkeypatch)
    _walked(hub, _chore(hub, "Mop"), trips)
    trips.log.clear()
    ref = _chore(hub)
    made, done = _walked(hub, ref, trips)
    assert trips.reads("roles") == 0 and trips.reads("data_classes") <= 1   # (the one read is the retired types, once: #791)
    assert made[0] <= MADE["reads"] and made[1] <= MADE["writes"]
    assert done[0] <= DONE["reads"] and done[1] <= DONE["writes"]
    # the events of an action are sent together, not one trip each (13 trips for 13 events before; the bound is 5)
    assert len(done[2]) <= 5 < hub.db.events.count()


# measured: made 70 reads and 18 writes, then 129 and 45 in all (before: 82 and 21, then 167 and 55, with 13 trips for the events)
MADE = {"reads": 79, "writes": 20}   # (one, kept until the definitions change, the types of space there were too, for which spaces follow other lists: #791; one of them the start of its workflow, whose gates are asked before anything is written: #768; and one,
#                                       kept until the definitions change, the checks an earlier version of the type had: #768)
DONE = {"reads": 141, "writes": 48}


def test_who_is_here_is_read_once_for_all_the_records_a_transaction_makes(chores, trips):
    """Whose a record is when an automation makes it, and whom it may name, are asked of everyone here: once, not for each record."""
    made = []
    with chores.db:
        for title in ("Sweep", "Mop", "Dust"):
            chores.create_record(HUB, "Chore", {"title": title}, start_workflow=False)
            made.append(len(trips.of("members", "find", "distinct")))
    assert made[0] > 0 and made == [made[0]] * 3


def test_what_nova_keeps_itself_is_looked_at_once_and_not_written_again(hub, monkeypatch):
    asked, seq = [], hub.db.events.max("seq")
    with monkeypatch.context() as watched:
        watched.setattr(collection_class(), "find", _noting(collection_class().find, asked))
        hub.keep_own_types()                                             # all of it is there: the organization was installed with it
    tables = {t for t, _ in hub.KINDS.values()} | {"roles", "data_classes"}
    asked = [a for a in asked if a[0] in tables]
    assert asked and len(asked) == len(set(asked))                       # no type, workflow or list is read a second time
    assert hub.db.events.max("seq") == seq


def _noting(real, asked):
    def find(coll, flt=None, *a, **k):
        asked.append((coll.name, repr(flt), repr(a)))
        return real(coll, flt, *a, **k)
    return find


def test_one_install_of_an_overlay_with_document_control_stays_within_its_round_trips(monkeypatch):
    """Upper bounds for an install, and for the groups it keeps (``keep_groups``): the tuples it writes go in one read and one insert, and
    the group records are read in one query. Measured alone on tests/packs/station: 596 reads and 191 writes in all, of which
    keep_groups 281 and 90 (342 and 120 when it was a change of its own, after the install). What Nova keeps itself is made there too:
    the members' type, the three types of what spaces are set up by with the first one of each (``Hub.keep_own_types``), the seven
    types of the definitions' records with a record of each definition (#623), however many there are, and the type of the permission
    specifications with the standard one, written twice (#682: 66 reads and 20 writes), and the type of the
    connectors' records (#771: 3 reads), and the four workflows of what is asked for (#772: 6 reads), and which workflows the types named before,
    in one read each time the definitions change (#768: 7 reads), and the checks an earlier version of a type had (#768: 1 read), and the connector
    that document control is installed with (#771: 2 reads), and the seals of a document folder's workflow and its gate (#768: 2 reads), and the type of the space specifications with the standard
    one (#791: 7 reads), and the proposals of a type's own access lists that may still wait, closed at the upgrade (#782: 4 reads), and what Standard's screen
    specification gives, which the names of a type's screens and the screens shipped parts bring are worked out from, read once and not for each
    type (#766: 3 reads), and which screens were made from what types draw (#766: 1 read). The tuples went one trip each (79)."""
    from nova.hub import Hub
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    trips = Trips(monkeypatch)
    h = Hub(None, pack=station.NAME)
    kept = []
    real = Hub.keep_groups

    def counted(self, *a, **k):
        r0, w0 = trips.reads(), trips.writes()
        try:
            return real(self, *a, **k)
        finally:
            kept.append((trips.reads() - r0, trips.writes() - w0))
    monkeypatch.setattr(Hub, "keep_groups", counted)
    h.install(station.NAME)
    # what an install writes beyond this varies with what ran before it in the process (what its caches hold): the bounds are on what
    # this change controls, the tuples and the groups. One of the reads is of the names screens were made for (#766).
    # And 40 for the screen document control brings beside a document's page (#770): Standard gets a version that names it, once (and 10 writes).
    # And what putting Nova's "plain" workflow in takes, once (#768): the workflow, Standard's lines and permission lines, 72 reads and
    # 12 writes. A type made later costs nothing of it, and Standard is not read again for each type of Nova's own.
    assert max(r for r, _ in kept) <= 526 and max(w for _, w in kept) <= 142
    assert len(trips.of("tuples", "insert_many")) + len(trips.of("tuples", "insert_one")) <= 15   # (who may see Setup comes with the first thing kept in it)
    assert len(trips.of("tuples", "update_one")) == 0     # none written one by one
    assert h.authz.read(obj="organization:main")             # and they are there
