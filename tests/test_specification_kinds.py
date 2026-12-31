"""How a space names its specifications (``nova/specifications.py``, #577), walked with kinds that are invented here: a kind is a row and
a field on the type of spaces, and one added later needs nothing else."""
import json
from dataclasses import replace

import pytest

from conftest import M
from nova import approved, schema, specifications
from nova.hub import Denied, Invalid
from nova.specifications import Kind, followed, says
from test_check_together import in_force
from test_module_added_pages import _get

TIDE = Kind("TideRules", ("TIDE", "TIDX"), "Tide rules", "When a yard works.", ({"name": "hours", "type": "string", "label": "Hours"},),
            lambda hub, rec: ["say the hours"] if rec.get("hours") == "?" else [], lambda hub: {"hours": f"any, for {len(hub.members('person'))}"}, 930)
PAINT = Kind("PaintRules", ("PAINT",), "Paint rules", "What a yard paints with.", ({"name": "colour", "type": "string", "label": "Colour"},),
             lambda hub, rec: [], lambda hub: {"colour": "any"}, 931)


def names(kind: Kind, name: str) -> dict:
    return {"name": name, "label": kind.label, "type": "reference", "target": [kind.type], "required": True}


YARD = {"id": "Yard", "label": "Yard", "plural": "Yards", "scheme": "workshop-service", "title": "{name}", "space": True,
        "field": [{"name": "name", "label": "Name", "required": True}]}
BY_TIDE = {**YARD, "field": [*YARD["field"], names(TIDE, "tides")]}
BY_BOTH = {**BY_TIDE, "field": [*BY_TIDE["field"], names(PAINT, "painted")]}
BOAT = {"id": "Boat", "label": "Boat", "plural": "Boats", "scheme": "workshop-service", "title": "{name}", "owner": ["Yard", "Boat"],
        "field": [{"name": "name", "label": "Name", "required": True}]}


@pytest.fixture
def kinds(monkeypatch):
    monkeypatch.setitem(specifications.KINDS, TIDE.type, TIDE)
    monkeypatch.setitem(specifications.KINDS, PAINT.type, PAINT)


@pytest.fixture
def yards(kinds, hub):
    """Yards, which are spaces and were there before they were set up by anything; boats are kept in them, and in boats."""
    in_force(hub, ("type", YARD), ("type", BOAT))
    return hub


def make(hub, tid: str, name: str, who: str = "amara", **says_) -> str:
    return f"{tid}/{hub.create_record(M(hub, who), tid, {'name': name, **says_})['id']}"


def read(hub, ref: str) -> dict:
    return hub.records.read(*ref.split("/"))


def approve(hub, ref: str, by: str = "liam") -> str:
    hub.move_record(M(hub, by), ref, approved.REVIEW)
    hub.approve_record(M(hub, "amara"), ref, approved.IN_FORCE)
    return ref


def used(hub, ref: str) -> dict:
    return {k: schema.ref_of(read(hub, ref).get(k)) for k in ("tides", "painted") if read(hub, ref).get(k)}


def test_a_field_that_points_at_a_kind_names_it_on_a_type_of_spaces_only(kinds):
    """No database."""
    rt = schema.parse(json.dumps({**BY_TIDE, "field": [
        *BY_TIDE["field"], {**names(TIDE, "near"), "label": "Near", "target": ["Yard"]},
        {**names(TIDE, "either"), "label": "Either", "target": [TIDE.type, PAINT.type]}]}))
    assert {k: f["name"] for k, f in specifications.fields_of(rt).items()} == {TIDE.type: "tides"}
    assert specifications.standards(None, rt) == {"tides": {"reference": "TideRules/standard"}}
    assert specifications.fields_of(schema.parse(json.dumps({k: v for k, v in BY_TIDE.items() if k != "space"}))) == {}


def test_the_spaces_there_are_are_given_the_standard_one_and_again_for_a_kind_added_later(yards):
    first, old = make(yards, "Yard", "East"), make(yards, "Yard", "North")
    in_force(yards, ("type", BY_TIDE))   # its approval is an upgrade: the kind's type, the standard one, and that on each space
    assert [r["name"] for r in yards.records.search("Yard")] == ["North", "East"] and used(yards, first) == used(yards, old)   # as they stood
    assert used(yards, old) == {"tides": "TideRules/standard"} and says(yards, "TideRules/standard")["hours"].startswith("any, for ")
    own = approve(yards, make(yards, TIDE.type, "Early", who="liam", hours="5 to 9"))
    new = make(yards, "Yard", "South", tides={"reference": own})
    versions, seq = yards.record_version(new), yards.db.events.max("seq")
    yards.keep_own_types()
    assert yards.db.events.max("seq") == seq   # once
    in_force(yards, ("type", BY_BOTH))
    assert used(yards, old) == {"tides": "TideRules/standard", "painted": "PaintRules/standard"}
    assert used(yards, new) == {"tides": own, "painted": "PaintRules/standard"}   # what it had stays
    assert yards.record_version(new) == versions + 1
    ev = yards.db.events.find_one({"subject": new}, sort=[("seq", -1)])
    assert (ev["action"], ev["actor"], ev["data"]["changed"]) == ("record.updated", "hub", ["painted"])


def test_what_nova_brings_for_them_is_there_whole_or_not_at_all_and_in_one_change(yards, monkeypatch):
    def refused(hub):
        raise Invalid("not today")
    monkeypatch.setitem(specifications.KINDS, PAINT.type, replace(PAINT, standard=refused))   # the last of all that is written
    with pytest.raises(Invalid, match="not today"):
        in_force(yards, ("type", BY_BOTH))
    both, db = [TIDE.type, PAINT.type], yards.db
    assert (db.type_versions.count({"type_id": {"$in": both}}), db.records.count({"type": {"$in": both}}),
            db.events.count({"subject": {"$regex": f"^(type:)?({'|'.join(both)})"}})) == (0, 0, 0)
    assert [yards.record_type(t) for t in both] == [None, None]   # nor does this process think otherwise
    monkeypatch.setitem(specifications.KINDS, PAINT.type, replace(PAINT, keys=(TIDE.keys[0], "PAINT")))   # (made with one that takes that key)
    changes, told = [], type(yards)._told_what_runs
    monkeypatch.setattr(type(yards), "_told_what_runs", lambda hub: changes.append(1) or told(hub))   # once for each change, at its end
    yards.keep_own_types()   # as when Nova is opened again
    assert changes == [1] and [says(yards, f"{t}/standard")["name"] for t in both] == ["Standard", "Standard"]
    assert [yards.record_type(t).key for t in both] == ["TIDE", "PAINT"]


def test_a_record_follows_the_space_it_is_kept_in_and_the_default_in_none(yards):
    in_force(yards, ("type", BY_TIDE))
    own = approve(yards, make(yards, TIDE.type, "Early", who="liam", hours="5 to 9"))
    south, north = make(yards, "Yard", "South", tides={"reference": own}), make(yards, "Yard", "North", **yards.space_defaults("Yard"))
    ship = make(yards, "Boat", "Ship", owned_by={"reference": south})
    skiff = make(yards, "Boat", "Skiff", owned_by={"reference": ship})
    of = lambda rec: followed(yards, TIDE.type, rec)   # noqa: E731
    assert [of(read(yards, r)) for r in (south, ship, skiff, north)] == [own, own, own, "TideRules/standard"]
    assert of({"resourceType": "Boat", "owned_by": {"reference": skiff}}) == own   # one that is not made yet
    assert of(None) == of({"resourceType": "Boat"}) == of(yards.records.search("Member", limit=1)[0]) == "TideRules/standard"
    assert followed(yards, PAINT.type, read(yards, south)) == "PaintRules/standard"   # a kind its type has no field for


def test_what_it_says_is_the_version_that_was_approved(yards):
    in_force(yards, ("type", BY_TIDE))
    own = make(yards, TIDE.type, "Early", who="liam", hours="5 to 9")
    assert says(yards, own) is None
    with pytest.raises(Invalid) as no:
        make(yards, "Yard", "South", tides={"reference": own})
    assert no.value.problems == ["Yard: Tide rules: it is not in force: a space follows one that was approved"]
    with pytest.raises(Denied):   # no policy owner
        yards.move_record(M(yards, "liam"), own, approved.REVIEW)
        yards.approve_record(M(yards, "liam"), own, approved.IN_FORCE)
    yards.approve_record(M(yards, "amara"), own, approved.IN_FORCE)
    south = make(yards, "Yard", "South", tides={"reference": own})
    yards.move_record(M(yards, "liam"), own, approved.DRAFT)
    yards.update_record(M(yards, "liam"), own, {"hours": "all night"})
    assert says(yards, own)["hours"] == "5 to 9"
    yards.update_record(M(yards, "amara"), south, {"name": "South yard"})   # the space goes on, and is still changed
    robot = {"id": "workflow:tidy", "kind": "automation", "name": "Tidy", "status": "active"}
    forced = {"name": "Mine", "hours": "none", approved.STATUS: approved.IN_FORCE}
    with pytest.raises(Denied):   # what is kept in Setup, no automation writes
        yards.create_record(robot, TIDE.type, forced)
    rec = yards.records.create(TIDE.type, forced)   # and around Nova
    yards._write_version(yards.record_type(TIDE.type), rec, robot, None)
    assert says(yards, f"{TIDE.type}/{rec['id']}") is None   # nobody approved it, whatever it says of itself


def test_a_space_is_not_saved_without_one_and_one_in_use_is_not_retired(yards):
    in_force(yards, ("type", BY_TIDE))
    with pytest.raises(Invalid):
        make(yards, "Yard", "South")
    own = approve(yards, make(yards, TIDE.type, "Early", who="liam", hours="5 to 9"))
    south = make(yards, "Yard", "South", tides={"reference": own})
    for ref, why in ((own, "1 space uses it: give it another one first"), ("TideRules/standard", "a new space starts with it")):
        with pytest.raises(Invalid) as no:
            yards.move_record(M(yards, "liam"), ref, approved.RETIRED, comment="Not wanted")
        assert why in "; ".join(no.value.problems)
    yards.update_record(M(yards, "amara"), south, yards.space_defaults("Yard"))
    yards.move_record(M(yards, "liam"), own, approved.RETIRED, comment="Not wanted")
    assert says(yards, own) is None


def test_what_one_says_is_checked_when_it_is_saved(yards):
    in_force(yards, ("type", BY_TIDE))
    with pytest.raises(Invalid) as no:
        make(yards, TIDE.type, "Late", who="liam", hours="?")
    assert no.value.problems == ["Tide rules: say the hours"]


def test_the_form_for_a_new_space_starts_with_standard_and_offers_those_in_force(yards):
    in_force(yards, ("type", BY_TIDE))
    waiting = make(yards, TIDE.type, "Late", who="liam", hours="9 to 5")
    own = approve(yards, make(yards, TIDE.type, "Early", who="liam", hours="5 to 9"))
    page = _get(yards, "amara", "/records/Yard/new")
    assert '<option value="TideRules/standard" selected>' in page and f'<option value="{own}">' in page and waiting not in page


def test_a_key_that_is_taken_is_left_to_the_type_that_has_it(yards):
    gauge = {**{k: v for k, v in BOAT.items() if k != "owner"}, "id": "Gauge", "label": "Gauge", "plural": "Gauges", "key": "TIDE"}
    assert yards.check_together([{"kind": "type", "id": "Gauge", "source": json.dumps(gauge)}])[0]["problems"] == []
    in_force(yards, ("type", gauge), ("type", BY_TIDE))
    assert yards.record_type("Gauge").key == "TIDE" and yards.record_type(TIDE.type).key == "TIDX"
