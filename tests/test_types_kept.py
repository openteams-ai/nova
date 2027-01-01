"""A record type is parsed from its text once and kept by what it was made of (``CatalogMixin._type_parsed``), whatever other
definitions change, and one walk of all the types reads each row once. Nothing kept may be stale, and nobody who is handed a type
may change what is kept. Counted, never timed."""
import copy
from collections import Counter

import pytest

from conftest import M, workshop_overlay
from nova import engine, schema
from nova.hub import Hub, Invalid
from nova.store import Store
from test_check_together import in_force, item

CRATE = {"id": "Crate", "label": "Crate", "plural": "Crates", "scheme": "workshop-service", "title": "{name}",
         "field": [{"name": "name", "label": "Name", "required": True}]}
BIG = {"id": "BigCrate", "label": "Big crate", "plural": "Big crates", "extends": "Crate"}
SACK = {**CRATE, "id": "Sack", "label": "Sack", "plural": "Sacks"}
MORE = {**CRATE, "field": [*CRATE["field"], {"name": "colour", "label": "Colour"}]}


@pytest.fixture
def crates(hub):
    in_force(hub, ("type", CRATE), ("type", BIG), ("type", SACK))
    hub.record_types()
    return hub


@pytest.fixture
def parsed(monkeypatch):
    """How often each type was parsed from its text, by id."""
    count, real = Counter(), schema.parse

    def parse(*a, **k):
        rt = real(*a, **k)
        count[rt.id] += 1
        return rt
    monkeypatch.setattr(schema, "parse", parse)
    return count


def names(hub, tid: str) -> list[str]:
    """The fields of a type by name, as one type and among all."""
    one = [f["name"] for f in hub.record_type(tid).fields]
    assert [f["name"] for f in hub.record_types()[tid].fields] == one
    return one


def test_a_change_of_one_type_parses_it_and_what_is_under_it_and_no_other(crates, parsed):
    in_force(crates, ("type", MORE))
    crates.record_types()
    assert set(parsed) == {"Crate", "BigCrate"}
    parsed.clear()
    crates._defs_reset()
    assert set(crates.record_types()) >= {"Crate", "BigCrate", "Sack"} and not parsed


def test_an_approved_version_is_seen_by_the_type_and_by_the_one_under_it(crates):
    assert "colour" not in names(crates, "BigCrate")
    in_force(crates, ("type", MORE))
    assert "colour" in names(crates, "Crate") and "colour" in names(crates, "BigCrate")


def test_a_retired_type_is_gone_and_still_read_by(crates):
    crates.retire(M(crates, "rana"), "type", "Sack")
    crates.approve_retirement(M(crates, "amara"), "type", "Sack")
    assert crates.record_type("Sack") is None and "Sack" not in crates.record_types()
    assert crates.record_types_for_reading()["Sack"].label == "Sack"


def test_what_another_process_approved_is_in_the_next_reading(crates):
    served = Hub(None, pack=workshop_overlay(), database=Store(crates.db.uri, crates.db.name))
    assert "colour" not in names(served, "BigCrate")
    in_force(crates, ("type", MORE))
    served.sync_modules()
    assert "colour" in names(served, "BigCrate")


def test_a_change_that_is_undone_or_only_tried_leaves_what_was_there(crates):
    new = item("type", MORE)
    with crates._as_if_in_force([("type", "Crate", new["source"])]):
        assert "colour" in names(crates, "BigCrate")
    assert "colour" not in names(crates, "BigCrate")
    with pytest.raises(KeyError):
        with crates._definitions_change():
            crates.approve(M(crates, "amara"), "type", "Crate", crates.propose("type", M(crates, "rana"), new["source"])["version"])
            assert "colour" in names(crates, "BigCrate")
            raise KeyError("undone")
    assert "colour" not in names(crates, "BigCrate")


def test_the_organization_s_number_series_is_read_into_the_types_under_one(crates, monkeypatch):
    numbered = {**CRATE, "field": [*CRATE["field"], {"name": "number"}], "number": {"field": "number", "pattern": "C-{seq}"}}
    in_force(crates, ("type", numbered))
    assert crates.record_type("BigCrate").number["pattern"] == "C-{seq}"
    monkeypatch.setattr(crates.pack, "type_numbers", {"Crate": "BOX-{seq}"})
    crates._defs_reset()
    assert crates.record_type("BigCrate").number["pattern"] == "BOX-{seq}"


def test_a_type_is_parsed_again_under_a_parent_that_reads_otherwise(crates, monkeypatch):
    """What a parent is read with (its workflow's states, a provider's choices) is not in its text: the one under it is kept by all
    of the parent it was parsed under."""
    real = crates.record_type
    other = copy.copy(real("Crate"))
    other.key = "ZZZ"
    crates._defs_reset()
    monkeypatch.setattr(crates, "record_type", lambda tid, version=None: other if tid == "Crate" else real(tid, version))
    assert crates._def_get("type", "BigCrate").key == "ZZZ"


def test_a_row_that_the_track_did_not_put_in_force_is_refused_though_its_text_was_read(crates):
    in_force(crates, ("type", MORE))
    crates.db.type_versions.update({"type_id": "Crate", "version": 2}, {"$set": {"status": "retired"}})
    crates.db.type_versions.update({"type_id": "Crate", "version": 1}, {"$set": {"status": "active"}})
    crates._sealed_ok = set()
    crates._defs_reset()
    with pytest.raises(Invalid, match="did not put it in force"):
        crates.record_type("Crate")


def test_who_is_handed_a_type_cannot_change_what_is_kept(crates):
    got = crates.record_type("Sack")
    got.label, got.fields[0]["label"] = "Changed", "Changed"
    got.fields.clear()
    crates._defs_reset()
    again = crates.record_type("Sack")
    assert again is not got and again.label == "Sack" and [f["label"] for f in again.fields] == ["Name"]


def test_a_list_a_provider_gives_is_asked_at_each_reading(crates, monkeypatch):
    offered = ["a"]
    monkeypatch.setitem(engine.CORE_PROVIDERS, "groups", lambda *a: list(offered))
    picked = {**CRATE, "field": [*CRATE["field"], {"name": "keeper", "label": "Keeper", "type": "choice", "choices_from": "groups"}]}
    in_force(crates, ("type", picked))
    assert crates.record_types()["BigCrate"].field("keeper")["choices"] == ["a"]
    offered.append("b")
    assert crates.record_types()["BigCrate"].field("keeper")["choices"] == ["a", "b"]


def test_one_reading_of_all_the_types_reads_each_row_once(crates, monkeypatch):
    """Outside a request too, where nothing else keeps the rows: two types under one ask for its row once, and the next reading
    reads it anew."""
    in_force(crates, ("type", {**BIG, "id": "TallCrate", "label": "Tall crate", "plural": "Tall crates"}))
    asked = Counter()
    for table in (crates.db.type_versions, crates.db.workflow_versions):
        def find_one(flt, *a, _real=table.find_one, _table=table.name, **k):
            asked[_table, repr(flt)] += 1
            return _real(flt, *a, **k)
        monkeypatch.setattr(table, "find_one", find_one)
    crates.record_types()
    assert {table for table, _ in asked} == {"type_versions", "workflow_versions"} and max(asked.values()) == 1
    crates.record_types()
    assert set(asked.values()) == {2}
