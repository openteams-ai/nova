"""A key a record already holds still saves under ``strict`` when no field declares it any more (core 1.46): a type may
drop a field and the records that held it keep what they held. A new or changed one is refused."""
import json

from nova import schema

TYPE = json.dumps({"id": "Slip", "label": "Slip", "scheme": "berths", "strict": True,
                   "field": [{"name": "title", "type": "text"}]})


def _rt():
    return schema.parse(TYPE)


def test_a_key_the_record_held_unchanged_still_saves():
    before = {"title": "a", "body": "old words"}
    assert schema.validate(_rt(), {"title": "b", "body": "old words"}, before=before) == []


def test_a_changed_or_new_key_is_refused_and_so_is_one_with_nothing_before():
    rt = _rt()
    before = {"title": "a", "body": "old words"}
    assert schema.validate(rt, {"title": "a", "body": "new words"}, before=before)
    assert schema.validate(rt, {"title": "a", "body": "old words", "extra": 1}, before=before)
    assert schema.validate(rt, {"title": "a", "body": "old words"})  # a new record
    assert schema.validate(rt, {"title": "a", "body": "old words"}, before={"title": "a"})


def test_the_hub_saves_other_fields_of_a_record_holding_a_dropped_key(hub):
    import pytest

    from nova.hub import Invalid
    rt = hub.record_type("Customer")
    assert rt.strict
    pid = hub.records.search("Customer")[0]["id"]
    before = dict(hub.records.read("Customer", pid))
    before["dropped"] = "kept"
    rec = {**before, "birthDate": "1991-01-01"}
    hub._check_record(rt, rec, before)
    with pytest.raises(Invalid):
        hub._check_record(rt, {**rec, "dropped": "changed"}, before)
    with pytest.raises(Invalid):
        hub._check_record(rt, rec, {k: v for k, v in before.items() if k != "dropped"})
