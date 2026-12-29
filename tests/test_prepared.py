"""``conftest.prepared``: what many tests begin with is done once and then given as a copy, and only to a test that changed nothing before it.
On MongoDB (``--integration``) it is done every time."""
import uuid
from datetime import datetime

import pytest

import conftest
from conftest import prepared, stands
from nova import clock

DONE = []


def named(name) -> dict:
    given, family = name.split()
    return {"name": [{"given": [given], "family": family}]}


@prepared
def two_customers(h, first="Ann Roy", second="Ben Cole"):
    DONE.append((first, second))
    h.engine._now = datetime(2027, 1, 13, 9, 0)
    return [h.records.create("Customer", named(n))["id"] for n in (first, second)]


@prepared
def one_renamed(h):
    ids = two_customers(h)
    DONE.append("renamed")
    h.records.update("Customer", ids[0], named("Ann Lee"))
    return ids


@prepared
def another(h):
    DONE.append("another")
    h.records.create("Customer", named("Gus Pine"))


@pytest.fixture
def again(hub):
    """A function that gives the hub back as every test gets it."""
    DONE.clear()
    what = uuid.uuid4().hex   # no test before this one left a copy

    def back():
        conftest._put_back(hub.db.name)
        hub.engine._now = None
        conftest._cooled(hub)
        stands(hub, what)
        return hub
    back()
    return back


def kept(times: int, on_mongodb: int) -> bool:
    """That what was asked for has been done ``times`` times, where copies are given."""
    return len(DONE) == (times if conftest.STANDIN else on_mongodb)


def names(h) -> set:
    return {" ".join([*c["name"][0]["given"], c["name"][0]["family"]]) for c in h.records.search("Customer", limit=None)}


def test_what_many_tests_begin_with_is_done_once_and_every_test_gets_what_it_left_and_returned(again):
    h = again()
    ids = two_customers(h)
    held, day = names(h), h.engine._now
    assert {"Ann Roy", "Ben Cole"} <= held and DONE == [("Ann Roy", "Ben Cole")]
    ids_again = two_customers(again())
    assert (names(h), h.engine._now) == (held, day) and kept(1, 2)
    assert (ids_again == ids) == bool(conftest.STANDIN) and ids_again is not ids   # a test may change what it was given
    h.records.create("Customer", named("Cam Fox"))                # and go on from there
    assert names(h) == held | {"Cam Fox"}


def test_asked_for_with_other_words_it_is_another_and_a_name_left_out_is_no_other(again):
    two_customers(again())
    h = again()
    two_customers(h, second="Dan Hill")
    assert "Dan Hill" in names(h) and "Ben Cole" not in names(h)
    assert DONE == [("Ann Roy", "Ben Cole"), ("Ann Roy", "Dan Hill")]
    two_customers(again(), "Ann Roy", second="Dan Hill")
    assert kept(2, 3) and "Dan Hill" in names(h)


def test_one_may_follow_another(again):
    for _ in range(2):
        h = again()
        two_customers(h)
        another(h)
        assert {"Ann Roy", "Ben Cole", "Gus Pine"} <= names(h)
    assert kept(2, 4)


def test_one_may_begin_with_another(again):
    h = again()
    ids = one_renamed(h)
    assert DONE == [("Ann Roy", "Ben Cole"), "renamed"]
    assert (one_renamed(again()) == ids) == bool(conftest.STANDIN) and "Ann Lee" in names(h) and "Ann Roy" not in names(h)
    two_customers(again())
    assert "Ann Roy" in names(h) and kept(2, 5)          # the first of the two was kept by itself


@pytest.mark.parametrize("change", ["a write", "a patch", "a patch taken back", "another day"])
def test_a_test_that_changed_anything_before_it_has_it_done_for_itself(again, monkeypatch, change):
    two_customers(again())
    h = again()
    if change == "a write":
        h.records.create("Customer", named("Eve Shaw"))
    elif change.startswith("a patch"):
        with monkeypatch.context() as m:
            m.setattr(conftest, "quiet", print)
            if change == "a patch":
                return done_again(h, change)
    else:
        h.engine._now = datetime(2027, 2, 1, 9, 0)
    done_again(h, change)


def done_again(h, change):
    two_customers(h)
    assert len(DONE) == 2 and {"Ann Roy", "Ben Cole"} <= names(h)
    assert ("Eve Shaw" in names(h)) is (change == "a write")


def test_what_is_done_while_the_clock_stands_still_is_given_to_nobody_else(again, monkeypatch):
    """Also where the clock was stopped before the hub was made, and so before the hub's fixture gave its word."""
    monkeypatch.setattr(clock, "real", lambda: conftest.FROZEN_AT)
    two_customers(again())
    two_customers(again())
    assert kept(2, on_mongodb=2)
    monkeypatch.setattr(clock, "real", conftest._CLOCK.read)
    two_customers(again())
    two_customers(again())
    assert kept(3, on_mongodb=4)


def test_a_copy_holds_every_collection_as_it_was_left(again):
    left = []
    for _ in range(2):
        h = again()
        two_customers(h)
        left.append(conftest._db(h.db.name).command("dbHash")["collections"])
    assert left[0].keys() == left[1].keys() and (left[0] == left[1]) == bool(conftest.STANDIN)   # (done anew, each has ids of its own)
