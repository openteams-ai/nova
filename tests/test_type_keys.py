"""A record type is its fields (#783): the keys it may hold are listed with where each stands and why, and the list of
those that are not what a record is made of can't grow. No database."""
from collections import Counter

from nova import schema, type_keys

SAY_IT_ELSEWHERE = ("A record type is its fields (#783). Say this on the workflow, on a screen or on a specification "
                    "of the space")
TODAY = {"workflow": 54, "space": 1, "screen": 12, "waits": 43, "goes": 7}   # keys that do not stay: only down (but for unique, now a field's to say)


def test_every_key_of_a_type_is_in_the_table_and_no_other():
    new = [f"{t or 'type'}: {k}" for t, keys in schema.KEYS.items() for k in sorted(keys)
           if t not in type_keys.WHERE or k not in type_keys.places(t)]
    assert not new, f"{SAY_IT_ELSEWHERE}. A key that is about what a record is made of goes in nova/type_keys.py: {new}"
    gone = [f"{t or 'type'}: {k}" for t in type_keys.WHERE for k in type_keys.places(t)
            if k not in schema.KEYS.get(t, ())]
    assert not gone, f"no longer a key of a record type: take it out of nova/type_keys.py: {gone}"


def test_each_key_stands_in_one_place_and_says_why():
    for table, at in type_keys.WHERE.items():
        assert set(at) <= set(type_keys.PLACES), table
        listed = [k for why in at.values() for keys in why.values() for k in keys.split()]
        assert len(listed) == len(set(listed)), f"{table or 'type'}: a key is listed twice"
        for k in listed:
            said = type_keys.why(table, k)
            assert said and "\n" not in said, f"{table or 'type'}: {k} says why in one line"


def test_the_keys_that_do_not_stay_only_get_fewer():
    now = Counter(p for t in type_keys.WHERE for p in type_keys.places(t).values() if p != "stays")
    for place, most in TODAY.items():
        assert now[place] <= most, f"{SAY_IT_ELSEWHERE}. {now[place]} keys stand at {place!r}, {most} before"
        assert now[place] == most, f"{place!r} has {now[place]} keys now: lower TODAY in this file from {most}"


def test_a_key_that_waits_says_for_what_and_one_that_goes_says_what_uses_it():
    waiting = [(t, k) for t in type_keys.WHERE for k, p in type_keys.places(t).items() if p == "waits"]
    assert waiting and all(type_keys.why(t, k).startswith("needs ") for t, k in waiting)
    assert set(type_keys.GOES) == {k for k, p in type_keys.places("").items() if p == "goes"}
