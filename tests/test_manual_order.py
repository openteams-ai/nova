"""Manual order and sections: a field with ``rank = true`` keeps a record's place in a list people arrange by
dragging; ``Hub.place_record`` (``POST /records/<Type>/<id>/place``) writes a rank halfway between the two records it
was dropped between, so only the dragged record changes. The order is where a record is, not what it says: it makes no version, and
the History words it as "placed". A list split by a reference field (``sections``) sets that field in the same write when a row is
dropped in another section: with no version either when it is the type's ``section``, else as content. The view's ``order = "rank"``, ``sections`` and ``unsectioned`` options are checked against the type."""

import html
import random
import re

import pytest

from conftest import M
from nova import ranks, schema
from nova import views as viewmod
from nova.hub import Conflict, Denied, Invalid, NotFound
from nova.workflows import DefinitionError
from test_web import call, server, token  # noqa: F401 - server is a fixture

CRATE = '''id = "Crate"
title = "{title}"
scheme = "workshop-visits"
[[field]]
name = "title"
required = true
[[field]]
name = "status"
type = "choice"
choices = ["open", "shipped"]
[lifecycle]
terminal = ["shipped"]
field = "status"
initial = "open"
final = ["shipped"]
[[lifecycle.transition]]
from = ["open"]
to = "shipped"
label = "Ship"
'''

PARCEL = '''id = "Parcel"
title = "{name}"
scheme = "workshop-visits"
[[field]]
name = "name"
required = true
[[field]]
name = "place"
rank = true
show = false
[[field]]
name = "crate"
type = "reference"
target = ["Crate"]
[[field]]
name = "weight"
type = "number"
'''

SLIP = '''id = "Slip"
scheme = "workshop-visits"
[[field]]
name = "name"
[[field]]
name = "crate"
type = "reference"
target = ["Crate"]
'''


def _types(hub, *srcs):
    for src in srcs or (CRATE, PARCEL, SLIP):
        tid = re.search(r'id = "(\w+)"', src).group(1)
        hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])


def _parcels(hub, *names):
    amara = M(hub, "amara")
    return [f"Parcel/{hub.create_record(amara, 'Parcel', {'name': n})['id']}" for n in names]


def _order(hub, ref_type="Parcel"):
    recs = hub.records.search(ref_type, limit=None)
    return [r["name"] for r in sorted(recs, key=lambda r: r.get("place") or "~")]


def _versions(hub, ref):
    t, _, i = ref.partition("/")
    return hub.db.record_versions.count({"type": t, "id": i})


def _writes(hub, seq):
    """What was written to records since the event ``seq`` (opening a record is noted on the track too)."""
    return [e for e in hub.db.events.find({"seq": {"$gt": seq}})
            if e["action"] in ("record.created", "record.updated", "record.transitioned", "record.placed")]


def _reader(hub):
    """A person who reads visits records and may not write them."""
    for m in hub.members("person"):
        if hub.may_read(m, "Parcel") and not hub.may_write(m, "Parcel"):
            return m
    pytest.fail("the workshop has no one who reads visits records and may not write them")


def _widget(**kw):
    kw.setdefault("source", "records")
    kw.setdefault("type", "Parcel")
    return viewmod.widget(kw, 0)


def _problems(hub, **kw):
    one, wrong = _widget(**kw)
    return wrong or hub.check_view(viewmod.View(id="t", title="T", widgets=[one]))


# ------------------------------------------------------------------------------------------------ the ranks
def test_a_rank_between_two_ranks_sorts_between_them_and_a_place_is_split_again_and_again():
    assert ranks.valid("V") and not ranks.valid("") and not ranks.valid("V0") and not ranks.valid("a-b")
    first = ranks.between("", None)
    assert ranks.between(first, None) > first and ranks.between("", first) < first
    held = [first]
    rng = random.Random(7)  # its own: the process's generator is nobody's to seed
    for _ in range(500):
        held.sort()
        i = rng.randrange(len(held) + 1)
        low, high = (held[i - 1] if i else ""), (held[i] if i < len(held) else None)
        made = ranks.between(low, high)
        assert ranks.valid(made) and made > low and (high is None or made < high), (low, high, made)
        held.append(made)
    with pytest.raises(ValueError):
        ranks.between("b", "a")
    with pytest.raises(ValueError):
        ranks.between("b", "b")
    gap = ("1", "2")  # the same two places split a hundred times: each is a little longer, never a clash
    for _ in range(100):
        gap = (gap[0], ranks.between(*gap))
    assert gap[0] < gap[1] <= "2"


# ------------------------------------------------------------------------------------------------ the field
def test_a_rank_field_is_a_string_of_one_value_that_is_not_required_and_a_type_has_one():
    def parsed(extra: str) -> list[str]:
        with pytest.raises(DefinitionError) as exc:
            schema.parse(PARCEL.replace('rank = true\nshow = false\n', extra))
        return exc.value.problems
    assert schema.rank_field(schema.parse(PARCEL))["name"] == "place" and schema.rank_field(schema.parse(CRATE)) is None
    assert any("rank is for a string field of one value" in p for p in parsed('rank = true\ntype = "number"\n'))
    assert any("rank is for a string field of one value" in p for p in parsed('rank = true\nlist = true\n'))
    assert any("a rank is not required" in p for p in parsed('rank = true\nrequired = true\n'))
    assert any("a rank is not required" in p for p in parsed('rank = true\nby = "workflow"\n'))
    assert any("rank is true or false" in p for p in parsed('rank = "yes"\n'))
    two = PARCEL + '[[field]]\nname = "other"\nrank = true\n'
    with pytest.raises(DefinitionError) as exc:
        schema.parse(two)
    assert any("a type keeps one manual order" in p for p in exc.value.problems)
    stages = '[lifecycle]\nfield = "%s"\nstates = ["a5", "b5"]\ninitial = "a5"\n[[lifecycle.transition]]\nfrom = "a5"\nto = "b5"\n'
    listed = PARCEL.replace('target = ["Crate"]\n', 'target = ["Crate"]\nsection = true\n')
    for field, word in (("place", "rank"), ("crate", "section")):
        with pytest.raises(DefinitionError) as exc:
            schema.parse(listed + stages % field)
        assert any(f"{field} says where the record is listed ({word}), so it keeps no state" in p for p in exc.value.problems)
    assert schema.parse(listed + '[[field]]\nname = "stage"\n' + stages % "stage").lifecycle["path"] == "stage"
    table = PARCEL + '[[field]]\nname = "rows"\ntype = "table"\n[[field.column]]\nname = "n"\nrank = true\n'
    with pytest.raises(DefinitionError) as exc:
        schema.parse(table)
    assert any("rank is said of the table, not of a column" in p for p in exc.value.problems)


def test_a_rank_the_hub_would_not_write_is_refused_in_words_and_a_new_record_comes_last(hub):
    _types(hub)
    amara = M(hub, "amara")
    with pytest.raises(Invalid) as exc:
        hub.create_record(amara, "Parcel", {"name": "x", "place": "a-b"})
    assert any("is a place in a manual order, which dragging writes" in p for p in exc.value.problems)
    first, second, third = _parcels(hub, "one", "two", "three")
    assert _order(hub) == ["one", "two", "three"]
    ranks_ = [hub.records.read(*r.split("/"))["place"] for r in (first, second, third)]
    assert all(ranks.valid(r) for r in ranks_) and ranks_ == sorted(ranks_) and len(set(ranks_)) == 3


# ------------------------------------------------------------------------------------------------ placing
def test_placing_a_record_changes_only_where_that_record_is_and_makes_no_version(hub):
    _types(hub)
    amara = M(hub, "amara")
    a, b, c, d = _parcels(hub, "a", "b", "c", "d")
    before = {r: (hub.records.read(*r.split("/")), _versions(hub, r)) for r in (a, b, c, d)}
    seq = hub.db.events.max("seq") or 0
    hub.place_record(amara, d, after=a, before=b)  # d between a and b
    assert _order(hub) == ["a", "d", "b", "c"]
    for r in (a, b, c):  # the others: not rewritten, no new version
        assert hub.records.read(*r.split("/")) == before[r][0] and _versions(hub, r) == before[r][1]
    assert _versions(hub, d) == before[d][1]
    now = hub.records.read(*d.split("/"))
    assert {k: v for k, v in now.items() if k != "place"} == {k: v for k, v in before[d][0].items() if k != "place"}
    (event,) = _writes(hub, seq)
    assert (event["action"], event["subject"], event["actor"]) == ("record.placed", d, "amara")
    assert event["data"] == {"listed": {"place": [before[d][0]["place"], now["place"]]}}
    # to the top and to the end; ids alone are taken as the same type's
    hub.place_record(amara, c, before=a.split("/")[1])
    hub.place_record(amara, a, after=b)
    assert _order(hub) == ["c", "d", "b", "a"]
    # dropped where it already is: nothing is written
    seq = hub.db.events.max("seq")
    hub.place_record(amara, c, before=d)
    assert not _writes(hub, seq) and _order(hub) == ["c", "d", "b", "a"]


def test_dropping_a_row_in_another_section_by_a_field_of_its_content_sets_it_in_the_same_write(hub):
    _types(hub)
    amara = M(hub, "amara")
    c1 = f"Crate/{hub.create_record(amara, 'Crate', {'title': 'north'})['id']}"
    c2 = f"Crate/{hub.create_record(amara, 'Crate', {'title': 'south'})['id']}"
    a, b, c = _parcels(hub, "a", "b", "c")
    hub.update_record(amara, a, {"crate": {"reference": c1}})
    hub.update_record(amara, b, {"crate": {"reference": c2}})
    versions = {r: _versions(hub, r) for r in (a, b, c)}
    seq = hub.db.events.max("seq") or 0
    hub.place_record(amara, a, after=b, sections="crate", section=c2)  # a: into south, below b
    rec = hub.records.read(*a.split("/"))
    assert rec["crate"] == {"reference": c2} and _versions(hub, a) == versions[a] + 1
    assert rec["place"] > hub.records.read(*b.split("/"))["place"]
    assert _versions(hub, b) == versions[b] and _versions(hub, c) == versions[c]
    assert [e["action"] for e in _writes(hub, seq)] == ["record.updated"]
    hub.place_record(amara, a, sections="crate", section="")  # into the section of those that point at none
    assert "crate" not in hub.records.read(*a.split("/"))
    versions = _versions(hub, c)
    hub.place_record(amara, c, sections="crate", section=c1)  # an empty section: its field alone, and its place
    assert hub.records.read(*c.split("/"))["crate"] == {"reference": c1} and _versions(hub, c) == versions + 1
    with pytest.raises(Invalid, match="a section is a record"):
        hub.place_record(amara, c, sections="crate", section="north")


SHELVED = PARCEL.replace('target = ["Crate"]\n', 'target = ["Crate"]\nsection = true\n')


def test_the_section_a_record_is_listed_in_is_where_it_is_and_makes_no_version(hub):
    _types(hub, CRATE, SHELVED)
    amara = M(hub, "amara")
    north, south = (f"Crate/{hub.create_record(amara, 'Crate', {'title': t})['id']}" for t in ("north", "south"))
    a, b = _parcels(hub, "a", "b")
    seq = hub.db.events.max("seq")
    hub.place_record(amara, b, before=a, sections="crate", section=north)
    hub.update_record(amara, a, {"crate": {"reference": south}})   # by any other write of nothing else
    assert _versions(hub, a) == _versions(hub, b) == 1
    assert [e["action"] for e in _writes(hub, seq)] == ["record.placed"] * 2
    assert _writes(hub, seq)[0]["data"]["listed"]["crate"] == [None, north]
    assert {e["from_ref"] for e in hub.db.links.find({"to_ref": north})} == {b}   # and it is linked from there
    hub.update_record(amara, a, {"crate": {"reference": north}, "weight": 2})   # with what it says: a version, as any edit
    assert _versions(hub, a) == 2 and _order(hub) == ["b", "a"]


def test_a_section_is_one_reference_a_person_gives():
    for extra in ("list = true", "pin = true", 'by = "workflow"'):
        with pytest.raises(DefinitionError) as exc:
            schema.parse(SHELVED.replace("section = true", "section = true\n" + extra))
        assert any("section is for a reference to one record that a person gives" in p for p in exc.value.problems)
    with pytest.raises(DefinitionError):
        schema.parse(PARCEL.replace('type = "number"', 'type = "number"\nsection = true'))


def test_two_people_who_drop_rows_between_the_same_two_lose_neither(hub):
    """Each page was drawn with a above b: the second drop goes between a and what the first put there."""
    _types(hub)
    a, b, c, d, e_ = _parcels(hub, "a", "b", "c", "d", "e")
    hub.place_record(M(hub, "amara"), c, after=a, before=b)
    second = next(m for m in hub.members("person") if m["id"] != "amara" and hub.may_write(m, "Parcel"))
    hub.place_record(second, d, after=a, before=b)
    held = {r["name"]: r["place"] for r in hub.records.search("Parcel", limit=None)}
    assert _order(hub) == ["a", "d", "c", "b", "e"] and len(set(held.values())) == 5
    hub.place_record(second, e_, after=d, before=c)   # and there is room between those two again
    assert _order(hub) == ["a", "d", "e", "c", "b"]


def test_a_row_dropped_at_an_end_of_a_list_goes_beside_the_one_there_not_past_what_the_list_leaves_out(hub):
    _types(hub)
    amara = M(hub, "amara")
    a, b, c, d = _parcels(hub, "a", "b", "c", "d")
    hub.place_record(amara, d, before=b)   # the list shows b, c and d: its first row is b
    assert _order(hub) == ["a", "d", "b", "c"]
    hub.place_record(amara, a, after=d)    # and this one shows a and d alone
    assert _order(hub) == ["d", "a", "b", "c"]


def test_many_records_made_one_after_the_other_keep_short_ranks(hub):
    _types(hub)
    _parcels(hub, *[f"p{i:02}" for i in range(40)])
    held = [r["place"] for r in hub.records.search("Parcel", limit=None)]
    assert len(set(held)) == 40 and max(map(len, held)) <= 3


def test_a_signature_and_a_state_that_locks_do_not_mind_where_a_record_is_listed(hub):
    signed = SHELVED + '''
[[field]]
name = "status"
type = "choice"
choices = ["open", "sealed", "gone"]
[[signature]]
meaning = "Packed"
[lifecycle]
terminal = ["gone"]
field = "status"
initial = "open"
locked = ["sealed"]
final = ["gone"]
[[lifecycle.transition]]
from = ["open"]
to = "sealed"
[[lifecycle.transition]]
from = ["sealed"]
to = "gone"
'''
    _types(hub, CRATE, signed)
    amara = M(hub, "amara")
    crate = f"Crate/{hub.create_record(amara, 'Crate', {'title': 'north'})['id']}"
    a, b, c = _parcels(hub, "a", "b", "c")
    hub.sign_record(amara, a, "Packed")
    for state in ("sealed", "gone"):
        hub.move_record(amara, a, state)
        versions = _versions(hub, a)
        hub.place_record(amara, a, after=c if state == "sealed" else b, sections="crate", section=crate if state == "sealed" else "")
        assert _versions(hub, a) == versions and [s["current"] for s in hub.signatures(amara, a)] == [True]
        with pytest.raises((Invalid, Denied)):
            hub.update_record(amara, a, {"weight": 9})   # what it says stays locked
    assert _order(hub) == ["b", "a", "c"]


def test_a_signature_from_before_the_rank_was_left_out_of_it_still_covers_the_record(hub, monkeypatch):
    _types(hub, CRATE, PARCEL + '[[signature]]\nmeaning = "Packed"\n')
    amara, (a,) = M(hub, "amara"), _parcels(hub, "a")
    now = type(hub)._own_digest
    with monkeypatch.context() as then:   # as it was hashed then
        then.setattr(type(hub), "_own_digest", lambda self, rec, **kw: now(self, rec, **{**kw, "listed": True}))
        hub.sign_record(amara, a, "Packed")
    assert [s["current"] for s in hub.signatures(amara, a)] == [True]
    hub.update_record(amara, a, {"weight": 1})
    assert [s["current"] for s in hub.signatures(amara, a)] == [False]


def test_a_row_that_has_no_place_yet_and_stale_neighbours_are_refused_in_words(hub):
    _types(hub)
    amara = M(hub, "amara")
    a, b, c = _parcels(hub, "a", "b", "c")
    hub.update_record(amara, a, {"place": None})  # a was never placed (a record from before the order): last
    assert _order(hub) == ["b", "c", "a"]
    with pytest.raises(Invalid, match="has no place in the order yet"):
        hub.place_record(amara, c, after=a)
    hub.place_record(amara, b, after=c, before=a)  # but one is dropped above it
    assert _order(hub) == ["c", "b", "a"]
    with pytest.raises(Invalid, match="no longer in that order"):
        hub.place_record(amara, a, after=b, before=c)
    with pytest.raises(Invalid, match="not beside itself"):
        hub.place_record(amara, a, after=a)
    with pytest.raises(NotFound, match="there is no Parcel/nothing"):
        hub.place_record(amara, a, after="nothing")
    with pytest.raises(Invalid, match="is not a parcel"):
        hub.place_record(amara, a, after="Crate/x")
    crate = f"Crate/{hub.create_record(amara, 'Crate', {'title': 'north'})['id']}"
    stale = str(hub.records.read(*b.split("/"))["meta"]["versionId"])
    hub.update_record(amara, b, {"weight": 3})
    with pytest.raises(Conflict, match="changed this record while you were editing it"):   # its crate is content, which someone may have changed
        hub.place_record(amara, b, before=c, sections="crate", section=crate, expected_version=stale)
    hub.place_record(amara, b, before=c, expected_version=stale)   # its place alone puts nobody's edit away
    assert _order(hub) == ["b", "c", "a"] and hub.records.read(*b.split("/"))["weight"] == 3


def test_placing_is_refused_without_the_right_to_edit_a_field_that_is_not_a_reference_and_a_missing_rank(hub):
    _types(hub)
    a, b = _parcels(hub, "a", "b")
    reader = _reader(hub)
    seen = _versions(hub, b)
    with pytest.raises(Denied) as exc:
        hub.place_record(reader, b, before=a)
    assert str(exc.value) == f"{reader['name']} may not edit parcel records, and putting one in a place is editing it"
    assert _versions(hub, b) == seen and _order(hub) == ["a", "b"]
    amara = M(hub, "amara")
    with pytest.raises(Invalid, match="Weight is not a reference to one record, so a list cannot be split into "
                                      "sections by it and a row is not dropped into one"):
        hub.place_record(amara, b, before=a, sections="weight", section="")
    with pytest.raises(Invalid, match="Parcel has no field 'nothing' to split a list by"):
        hub.place_record(amara, b, before=a, sections="nothing", section="")
    with pytest.raises(Invalid, match="Name is not a field that keeps an order"):
        hub.place_record(amara, b, before=a, rank="name")
    crate = f"Crate/{hub.create_record(amara, 'Crate', {'title': 'north'})['id']}"
    with pytest.raises(Invalid, match="Crate has no field that keeps an order \\(a string field with rank = true\\), "
                                      "so its records are not placed by hand"):
        hub.place_record(amara, crate)
    assert _versions(hub, b) == seen


# ------------------------------------------------------------------------------------------------ History
def test_the_history_folds_drags_and_words_them_as_placed(hub):
    _types(hub)
    amara = M(hub, "amara")
    c1 = f"Crate/{hub.create_record(amara, 'Crate', {'title': 'north'})['id']}"
    a, b, c = _parcels(hub, "a", "b", "c")
    hub.place_record(amara, a, after=c)
    hub.place_record(amara, a, before=b)
    hub.place_record(amara, a, after=b)
    hub.update_record(amara, a, {"weight": 4})
    hub.place_record(amara, a, before=b, sections="crate", section=c1)
    texts = [r["text"] for r in hub.record_timeline(amara, a)]
    assert texts[0] == "Parcel created"
    assert texts[1] == "Placed 3 times", texts
    assert texts[2] == "Changed Weight" and texts[3] == "Placed, changing Crate", texts
    assert not any("Place" == t or "Changed Place" in t for t in texts)
    journey = hub.record_journey(amara, a)
    lines = [ln for st in journey["stages"] for ln in st["lines"] if ln["kind"] == "edit"]
    assert [(ln.get("placed"), ln["changed"]) for ln in lines] == [(3, []), (None, ["Weight"]), (1, ["Crate"])]


def test_the_history_says_which_section_a_record_was_put_in_and_the_next_edit_does_not_say_it_again(hub):
    _types(hub, CRATE, SHELVED)
    amara = M(hub, "amara")
    crate = f"Crate/{hub.create_record(amara, 'Crate', {'title': 'north'})['id']}"
    a, b = _parcels(hub, "a", "b")
    hub.place_record(amara, a, after=b, sections="crate", section=crate)
    hub.update_record(amara, a, {"weight": 4})
    assert [r["text"] for r in hub.record_timeline(amara, a)] == ["Parcel created", "Placed, changing Crate", "Changed Weight"]
    rows = [(r["change"], r["full_before"], r["full_after"].split()[-1], r["version"]) for r in hub.history_rows(amara, a) if r["kind"] == "field"]
    assert rows == [("Crate", "", "north", None), ("Weight", "", "4", 2)]


# ------------------------------------------------------------------------------------------------ the view
def test_a_views_order_and_sections_are_checked_against_the_type(hub):
    _types(hub)
    assert _problems(hub, kind="list", order="rank", sections="crate", unsectioned="Loose") == []
    assert _problems(hub, kind="board", group_by="crate", order="rank") == []
    assert any("order is \"rank\"" in p for p in _problems(hub, kind="list", order="newest"))
    assert any("order is for a list or a board of records" in p for p in _problems(hub, kind="table", order="rank"))
    assert any("not also sorted" in p for p in _problems(hub, kind="list", order="rank", sort="name"))
    assert any("sections is for a list of records" in p
               for p in _problems(hub, kind="board", group_by="crate", order="rank", sections="crate"))
    assert any("sections are for a list in manual order" in p for p in _problems(hub, kind="list", sections="crate"))
    assert any("unsectioned names the last section" in p
               for p in _problems(hub, kind="list", order="rank", unsectioned="Loose"))
    assert any("unsectioned is the words" in p for p in _problems(hub, kind="list", order="rank", sections="crate",
                                                                   unsectioned=""))
    assert any("Crate has no field that holds it (a string field with rank = true)" in p
               for p in _problems(hub, kind="list", type="Crate", order="rank"))
    assert any("Parcel has no field 'nothing'" in p
               for p in _problems(hub, kind="list", order="rank", sections="nothing"))
    assert any("Weight is not a reference to one record, so a list cannot be split by it" in p
               for p in _problems(hub, kind="list", order="rank", sections="weight"))


def _show(hub, who="amara", **kw):
    one, wrong = _widget(**kw)
    assert not wrong, wrong
    view = viewmod.View(id="t", title="T", widgets=[one])
    assert hub.check_view(view) == []
    return viewmod.compute(hub, M(hub, who), view)[0]


def test_a_list_in_manual_order_is_split_into_sections_with_those_not_in_a_final_state(hub):
    _types(hub)
    amara = M(hub, "amara")
    north = f"Crate/{hub.create_record(amara, 'Crate', {'title': 'north'})['id']}"
    south = f"Crate/{hub.create_record(amara, 'Crate', {'title': 'south'})['id']}"
    gone = hub.create_record(amara, "Crate", {"title": "gone"})
    hub.update_record(amara, f"Crate/{gone['id']}", {"status": "shipped"})
    a, b, c, d = _parcels(hub, "a", "b", "c", "d")
    for r, crate in ((a, north), (b, south), (c, north)):
        hub.update_record(amara, r, {"crate": {"reference": crate}})
    hub.place_record(amara, c, before=a)  # north: c, a
    w = _show(hub, kind="list", order="rank", sections="crate", unsectioned="Loose", limit=50)
    assert [r["name"] for r in w["rows"]] == ["c", "a", "b", "d"] and w["rank"] == "place"
    split = w["split"]
    assert split["field"] == "crate" and split["label"] == "Loose"
    assert {s["title"]: [r["name"] for r in s["rows"]] for s in split["sections"]} == \
        {"north": ["c", "a"], "south": ["b"]}  # a shipped crate with nothing in it is not offered
    assert [r["name"] for r in split["unsectioned"]] == ["d"]
    hub.update_record(amara, d, {"crate": {"reference": f"Crate/{gone['id']}"}})
    split = _show(hub, kind="list", order="rank", sections="crate", limit=50)["split"]
    assert {s["title"] for s in split["sections"]} == {"north", "south", "gone"} and split["label"] == "Not in crate"
    flat = _show(hub, kind="board", group_by="crate", order="rank", limit=50)
    assert [r["name"] for rows in flat["groups"].values() for r in rows if r["name"] in ("c", "a")] == ["c", "a"]


# ------------------------------------------------------------------------------------------------ the page
def _view(hub, extra=""):
    body = f'''id = "parcels"
title = "Parcels"
[[widget]]
kind = "list"
type = "Parcel"
columns = ["name"]
order = "rank"
sections = "crate"
unsectioned = "Loose parcels"
limit = 50
{extra}'''
    hub.approve(M(hub, "amara"), "view", "parcels", hub.propose("view", M(hub, "rana"), body)["version"])


def test_the_list_page_offers_each_row_to_those_who_may_edit_it_and_the_place_endpoint_writes_it(hub, server):
    _types(hub)
    amara = M(hub, "amara")
    north = f"Crate/{hub.create_record(amara, 'Crate', {'title': 'north'})['id']}"
    a, b, c = _parcels(hub, "a", "b", "c")
    _view(hub)
    tok = token(hub, "amara")
    code, page = call(server, "GET", "/views/parcels", tok)
    assert code == 200
    cfg = re.search(r"data-ranked='([^']*)'", page)
    assert cfg and html.unescape(cfg.group(1)) == '{"kind": "list", "rank": "place", "sections": "crate"}'
    assert f'data-section="{north}"' in page and 'data-section=""' in page and "Loose parcels" in page
    for ref in (a, b, c):
        assert re.search(rf'<li data-place="{ref}" data-version="\d+" draggable="true"', page)
    assert page.index(f'data-place="{a}"') < page.index(f'data-place="{b}"') < page.index(f'data-place="{c}"')
    assert "Drag a row to a place or into another section" in page
    # someone who may not edit parcels sees the rows in order, with nothing to drag
    reader = _reader(hub)
    code, page = call(server, "GET", "/views/parcels", token(hub, reader["id"]))
    assert code == 200 and "data-place" not in page and "Drag a row" not in page and "Loose parcels" in page
    # a drop: after b, into north; back to the list
    ver = str(hub.records.read(*c.split("/"))["meta"]["versionId"])
    code, _ = call(server, "POST", f"/records/{c}/place", tok,
                   form={"after": a, "before": b, "rank": "place", "sections": "crate", "section": north,
                         "_version": ver, "_back": "/views/parcels"})
    assert code == 303
    rec = hub.records.read(*c.split("/"))
    assert rec["crate"] == {"reference": north} and _order(hub) == ["a", "c", "b"]
    page = call(server, "GET", "/views/parcels", tok)[1]
    assert page.index(f'data-place="{c}"') < page.index(f'data-place="{a}"') < page.index(f'data-place="{b}"')
    section = page.split(f'data-section="{north}"')[1].split("</section>")[0]
    assert f'data-place="{c}"' in section and f'data-place="{a}"' not in section


def test_a_refused_drop_says_why_in_the_dialog_and_changes_nothing(hub, server):
    _types(hub)
    a, b = _parcels(hub, "a", "b")
    _view(hub)
    reader = _reader(hub)
    seen = _versions(hub, b)
    code, page = call(server, "POST", f"/records/{b}/place", token(hub, reader["id"]),
                      form={"before": a, "_back": "/views/parcels"})
    assert code == 403 and "data-modal-body" in page and 'role="alert"' in page
    assert f"{reader['name']} may not edit parcel records, and putting one in a place is editing it" in html.unescape(page)
    amara = token(hub, "amara")
    code, page = call(server, "POST", f"/records/{b}/place", amara,
                      form={"before": a, "sections": "weight", "section": "", "_back": "/views/parcels"})
    assert code == 422 and "It was not placed: Weight is not a reference to one record" in html.unescape(page)
    north = f"Crate/{hub.create_record(M(hub, 'amara'), 'Crate', {'title': 'north'})['id']}"   # its crate is content: not over another's edit
    code, page = call(server, "POST", f"/records/{b}/place", amara,
                      form={"before": a, "sections": "crate", "section": north, "_version": "0", "_back": "/views/parcels"})
    assert code == 409 and "changed this record while you were editing it" in page
    assert _versions(hub, b) == seen and _order(hub) == ["a", "b"]
    # without a page to go back to: the record's own page says why
    code, page = call(server, "POST", f"/records/{b}/place", token(hub, reader["id"]), form={"before": a})
    assert code == 403 and "putting one in a place is editing it" in html.unescape(page)


def test_a_board_in_manual_order_keeps_its_cards_in_order_and_may_place_them_in_their_column(hub, server):
    _types(hub)
    amara = M(hub, "amara")
    north = f"Crate/{hub.create_record(amara, 'Crate', {'title': 'north'})['id']}"
    a, b, c = _parcels(hub, "a", "b", "c")
    for r in (a, b, c):
        hub.update_record(amara, r, {"crate": {"reference": north}})
    hub.place_record(amara, c, before=a)
    body = '''id = "crates"
title = "Crates"
[[widget]]
kind = "board"
type = "Parcel"
group_by = "weight"
columns = ["name"]
order = "rank"
'''
    hub.approve(amara, "view", "crates", hub.propose("view", M(hub, "rana"), body)["version"])
    page = call(server, "GET", "/views/crates", token(hub, "amara"))[1]
    assert "data-ranked='" in page and 'data-slot' in page
    assert page.index(f'data-place="{c}"') < page.index(f'data-place="{a}"') < page.index(f'data-place="{b}"')
    reader = _reader(hub)
    assert "data-place" not in call(server, "GET", "/views/crates", token(hub, reader["id"]))[1]


# ------------------------------------------------------------------------------------------------ limited sections
DEPOT = '''id = "Depot"
title = "{name}"
scheme = "workshop-visits"
[[field]]
name = "name"
required = true
'''

BIN = '''id = "Bin"
title = "{name}"
scheme = "workshop-visits"
[[field]]
name = "name"
required = true
[[field]]
name = "depot"
type = "reference"
target = ["Depot"]
required = true
rel = "depot"
[[field]]
name = "status"
type = "choice"
choices = ["open", "sealed"]
[lifecycle]
terminal = ["sealed"]
field = "status"
initial = "open"
[[lifecycle.transition]]
from = ["open"]
to = "sealed"
label = "Seal"
'''

CARTON = '''id = "Carton"
title = "{name}"
scheme = "workshop-visits"
[[field]]
name = "name"
required = true
[[field]]
name = "place"
rank = true
show = false
[[field]]
name = "depot"
type = "reference"
target = ["Depot"]
rel = "depot"
[[field]]
name = "bin"
type = "reference"
target = ["Bin"]
same = "depot"
'''

BINS_VIEW = '''id = "depot-cartons"
title = "Cartons"
of = "Depot"
[[widget]]
kind = "list"
type = "Carton"
via = "depot"
columns = ["name"]
order = "rank"
sections = { field = "bin", where = "record.depot == of and record.status == 'open'" }
unsectioned = "Loose"
limit = 50
'''


def _depots(hub):
    """Two depots; each has an open bin (north, south) and a sealed one (old-north); a carton of the first."""
    _types(hub, DEPOT, BIN, CARTON)
    hub.approve(M(hub, "amara"), "view", "depot-cartons", hub.propose("view", M(hub, "rana"), BINS_VIEW)["version"])
    amara = M(hub, "amara")
    one, two = (f"Depot/{hub.create_record(amara, 'Depot', {'name': n})['id']}" for n in ("one", "two"))
    bins = {}
    for name, depot in (("north", one), ("south", two), ("old-north", one)):
        bins[name] = f"Bin/{hub.create_record(amara, 'Bin', {'name': name, 'depot': {'reference': depot}})['id']}"
    hub.update_record(amara, bins["old-north"], {"status": "sealed"})
    carton = f"Carton/{hub.create_record(amara, 'Carton', {'name': 'a', 'depot': {'reference': one}})['id']}"
    return amara, one, two, bins, carton


def test_a_list_given_a_where_for_its_sections_has_only_the_records_that_hold_it(hub):
    amara, one, two, bins, carton = _depots(hub)
    view = hub.view("depot-cartons")
    assert hub.check_view(view) == []
    w = viewmod.compute(hub, amara, view, viewmod.context(hub, amara, view, one))[0]
    assert [s["title"] for s in w["split"]["sections"]] == ["north"]  # not south (the other depot's), not the sealed bin
    assert w["offers"] == {"view": "depot-cartons", "widget": 1, "of": one}
    # a carton that already names a bin the list does not offer still shows it, with its rows, as no place to drop into
    hub.update_record(amara, carton, {"bin": {"reference": bins["old-north"]}})
    w = viewmod.compute(hub, amara, view, viewmod.context(hub, amara, view, one))[0]
    assert {s["title"]: len(s["rows"]) for s in w["split"]["sections"]} == {"north": 0, "old-north": 1}
    offered = {s["title"]: s.get("offered", True) for s in w["split"]["sections"]}
    assert offered == {"north": True, "old-north": False}
    # the plain form keeps listing every record the field may point at
    plain = _show(hub, kind="list", type="Carton", order="rank", sections="bin", limit=50)
    assert {s["title"] for s in plain["split"]["sections"]} == {"north", "south", "old-north"}


def test_a_views_sections_where_is_checked_against_the_type_and_what_it_reads(hub):
    _types(hub, DEPOT, BIN, CARTON)

    def problems(src):
        w, wrong = viewmod.widget({"source": "records", "type": "Carton", "kind": "list", "order": "rank",
                                   "via": "depot", "sections": src}, 0)
        return wrong or hub.check_view(viewmod.View(id="t", title="T", of="Depot", widgets=[w]))
    assert problems({"field": "bin", "where": "record.depot == of"}) == []
    assert any("sections has no key 'when'" in p for p in problems({"field": "bin", "when": "x"}))
    assert any("sections: where is a condition" in p for p in problems({"field": "bin", "where": ""}))
    assert any("sections: where:" in p for p in problems({"field": "bin", "where": "record.depot =="}))
    assert any("Bin has no field 'colour'" in p for p in problems({"field": "bin", "where": "record.colour == 'red'"}))
    for cond, said in (("me.name == 'x'", "sections: where: me is the member looking at the view"),
                       ("record.depot == of", "sections: where: of is the record a view is of, and this view is of none"),
                       ("record.name == period.from", "sections: where: period is the view's period")):
        w, wrong = viewmod.widget({"source": "records", "type": "Carton", "kind": "list", "order": "rank",
                                   "sections": {"field": "bin", "where": cond}}, 0)
        assert not wrong and any(said in p for p in viewmod._scope_problems([w], None, False)), cond


def test_a_row_is_not_dropped_into_a_section_the_list_does_not_offer(hub):
    amara, one, two, bins, carton = _depots(hub)
    saw = _versions(hub, carton)
    here = ("depot-cartons", 1, one)
    for name, why in (("south", "south is not one of the sections this list offers, so a row is not dropped into it"),
                      ("old-north", "old-north is not one of the sections this list offers, so a row is not dropped "
                                    "into it")):
        with pytest.raises(Invalid, match=why):
            hub.place_record(amara, carton, sections="bin", section=bins[name], list_of=here)
    assert _versions(hub, carton) == saw
    hub.place_record(amara, carton, sections="bin", section=bins["north"], list_of=here)  # one it offers
    assert hub.records.read(*carton.split("/"))["bin"] == {"reference": bins["north"]}
    hub.place_record(amara, carton, sections="bin", section="", list_of=here)  # the last section is always there
    assert not hub.records.read(*carton.split("/")).get("bin")


def test_a_reference_that_must_share_a_scope_names_a_record_of_the_same_scope(hub):
    amara, one, two, bins, carton = _depots(hub)
    saw = _versions(hub, carton)
    with pytest.raises(Invalid) as no:  # whatever says so: the field's own rule, with no list named
        hub.place_record(amara, carton, sections="bin", section=bins["south"])
    assert "Bin: south is not of the same depot as this carton: choose a bin of its own depot" in str(no.value.problems)
    with pytest.raises(Invalid) as no:
        hub.update_record(amara, carton, {"bin": {"reference": bins["south"]}})
    assert "Bin: south is not of the same depot as this carton" in str(no.value.problems)
    with pytest.raises(Invalid) as no:
        hub.create_record(amara, "Carton", {"name": "b", "depot": {"reference": two}, "bin": {"reference": bins["north"]}})
    assert "Bin: north is not of the same depot as this carton" in str(no.value.problems)
    assert _versions(hub, carton) == saw
    hub.update_record(amara, carton, {"bin": {"reference": bins["north"]}})  # its own depot's
    # the depot it names changes while the bin stays: the bin is no longer of its depot
    with pytest.raises(Invalid) as no:
        hub.update_record(amara, carton, {"depot": {"reference": two}})
    assert "Bin: north is not of the same depot as this carton: clear bin or choose a bin of its own depot" in str(
        no.value.problems)  # the depot changed under the bin it kept: it says what to do about it
    hub.update_record(amara, carton, {"depot": {"reference": two}, "bin": {"reference": bins["south"]}})  # both together
    hub.update_record(amara, carton, {"name": "a2"})  # something else changes: nothing to say
    assert hub.records.read(*carton.split("/"))["name"] == "a2"


def test_a_record_others_name_by_a_shared_scope_does_not_change_it_while_they_keep_the_old_one(hub):
    amara, one, two, bins, carton = _depots(hub)
    hub.update_record(amara, carton, {"bin": {"reference": bins["north"]}})
    other = f"Carton/{hub.create_record(amara, 'Carton', {'name': 'b', 'depot': {'reference': one}, 'bin': {'reference': bins['north']}})['id']}"
    saw = _versions(hub, bins["north"])
    with pytest.raises(Invalid) as no:  # the bin moves to another depot while two cartons of the first still name it
        hub.update_record(amara, bins["north"], {"depot": {"reference": two}})
    assert no.value.problems == ["Depot: CAR-1 a, CAR-2 b have this bin as their bin, in its old depot: "
                                 "clear bin on them first"]
    assert _versions(hub, bins["north"]) == saw
    hub.update_record(amara, carton, {"bin": None})
    with pytest.raises(Invalid) as no:
        hub.update_record(amara, bins["north"], {"depot": {"reference": two}})
    assert no.value.problems == ["Depot: CAR-2 b has this bin as its bin, in its old depot: clear bin on it first"]
    hub.update_record(amara, other, {"bin": None})
    hub.update_record(amara, bins["north"], {"depot": {"reference": two}})  # no one is left in the old depot
    hub.update_record(amara, other, {"depot": {"reference": two}, "bin": {"reference": bins["north"]}})  # and follows it


def test_a_field_that_must_share_a_scope_names_one_the_type_and_its_targets_have(hub):
    _types(hub, DEPOT, BIN)
    amara, rana = M(hub, "amara"), M(hub, "rana")

    def refused(src):
        try:
            hub.approve(amara, "type", "Carton", hub.propose("type", rana, src)["version"])
        except (DefinitionError, Invalid) as exc:
            return str(exc) + " ".join(getattr(exc, "problems", []) or [])
        return ""
    assert "no field 'zone'" in refused(CARTON.replace('same = "depot"', 'same = "zone"'))
    assert "cannot share a scope with itself" in refused(CARTON.replace('same = "depot"', 'same = "bin"'))
    assert "same is for a reference to one record" in refused(CARTON.replace('name = "place"\nrank = true',
                                                                             'name = "place"\nrank = true\nsame = "name"'))
    assert "Bin has no string field 'place' to share it by" in refused(CARTON.replace('same = "depot"', 'same = "place"'))
    assert refused(CARTON) == ""


def test_the_page_sends_the_list_a_row_was_dragged_on_and_refuses_a_drop_into_a_section_it_does_not_offer(hub, server):
    amara, one, two, bins, carton = _depots(hub)
    tok = token(hub, "amara")
    code, page = call(server, "GET", f"/views/depot-cartons?of={one}", tok)
    assert code == 200
    cfg = html.unescape(re.search(r"data-ranked='([^']*)'", page).group(1))
    assert '"offers": {"view": "depot-cartons", "widget": 1, "of": "%s"}' % one in cfg
    assert f'data-section="{bins["north"]}"' in page and bins["south"] not in page
    saw = _versions(hub, carton)
    code, page = call(server, "POST", f"/records/{carton}/place", tok,
                      form={"rank": "place", "sections": "bin", "section": bins["south"], "view": "depot-cartons",
                            "widget": "1", "of": one, "_back": f"/views/depot-cartons?of={one}"})
    assert code == 422 and "It was not placed: south is not one of the sections this list offers" in html.unescape(page)
    assert _versions(hub, carton) == saw
    code, _ = call(server, "POST", f"/records/{carton}/place", tok,
                   form={"rank": "place", "sections": "bin", "section": bins["north"], "view": "depot-cartons",
                         "widget": "1", "of": one, "_back": f"/views/depot-cartons?of={one}"})
    assert code == 303 and hub.records.read(*carton.split("/"))["bin"] == {"reference": bins["north"]}
