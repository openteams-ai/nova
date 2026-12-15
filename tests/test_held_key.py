"""A key a record already holds still saves under ``strict`` when no field declares it any more (core 1.47): a type may
drop a field and the records that held it keep what they held. A new or changed one is refused."""
import json

import pytest

from conftest import M
from nova import remarks, schema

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


def test_a_held_key_saves_when_the_value_comes_back_as_an_equal_but_separate_object(hub):
    """A client sends fresh objects, and a type with a decimal field is validated on a deep copy: held means equal, not the same object."""
    pid = hub.records.search("Customer")[0]["id"]
    held = {"words": ["old", {"a": 1}], "n": 2}
    hub.records.update("Customer", pid, {**hub.records.read("Customer", pid), "dropped": held})
    ref = f"Customer/{pid}"
    hub.update_record(M(hub, "jo"), ref, {"birthDate": "1991-01-01", "dropped": json.loads(json.dumps(held))})
    got = hub.records.read("Customer", pid)
    assert got["birthDate"] == "1991-01-01" and got["dropped"] == held
    with pytest.raises(Exception):
        hub.update_record(M(hub, "jo"), ref, {"dropped": {"words": ["old", {"a": 2}], "n": 2}})


def test_the_note_for_a_removed_field_says_records_keep_it_and_counts_them_as_passing(hub):
    pid = hub.records.search("Customer")[0]["id"]
    hub.records.update("Customer", pid, {**hub.records.read("Customer", pid), "dropped": "kept"})
    rt = hub.record_type("Customer")
    src = remarks.raw(rt.source)
    src["field"].append({"name": "dropped", "label": "Dropped"})
    first = hub.propose("type", M(hub, "scribe-agent"), remarks.dumps(src), "add it")
    hub.approve(M(hub, "rana"), "type", "Customer", first["version"])
    src["field"] = [f for f in src["field"] if f["name"] != "dropped"]
    p = hub.propose("type", M(hub, "scribe-agent"), remarks.dumps(src), "drop it")
    notes = hub.impact("type", "Customer", p["version"])
    assert any("keep it; it is no longer shown or changed" in n for n in notes), notes
    assert any("all of them pass this version" in n for n in notes), notes
