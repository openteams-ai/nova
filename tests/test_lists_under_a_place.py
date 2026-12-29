"""What is anywhere under a place: ``record.<where it is kept> under 'LKR-3'`` in the condition of a view's widget, of one type or
of any (part of #510 and #554)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from nova import expr, owners, views as viewmod
from nova.hub import Invalid
from nova.web.server import App
from yardspace import basins, html, make, names, shown, view_of


@pytest.fixture
def yard(monkeypatch, tmp_path):
    return basins(monkeypatch, tmp_path)


def test_what_is_seven_levels_down_is_found(yard):
    hub, ids = yard
    at = ids["Harbour"]
    for n in range(1, 8):
        at = make(hub, "Locker", f"Level {n}", at)
    deep = make(hub, "Chore", "Grease the hinge", at)
    where = f"under '{hub.key_of(ids['Harbour'])}'"
    assert "Grease the hinge" in names(shown(hub, "una", where=f"record.place {where}"))
    assert "Grease the hinge" in names(shown(hub, "una", type="Chore", columns=["name"], where=f"record.owned_by {where}"))
    assert shown(hub, "una", kind="chart", type="Chore", group_by="owned_by", where=f"record.owned_by {where}")["total"] == 3   # in the database
    assert shown(hub, "una", kind="count", where=f"record.key == '{hub.key_of(deep)}' and record.place {where}")["total"] == 1


def test_it_takes_in_what_is_kept_right_there_and_leaves_out_the_place_and_everything_beside_it(yard):
    hub, ids = yard
    here = {"Shelf", "Sweep the slip", "Paint the bollards", "Bent cleat", "Settle the scrape", "Tide table"}
    assert set(names(shown(hub, "una", where="record.place under 'Harbour'"))) == here         # by its title
    assert set(names(shown(hub, "una", where=f"record.place under '{ids['Harbour']}'"))) == here   # by its address
    assert set(names(shown(hub, "una", where="record.place under 'LKR-1'"))) == here - {"Shelf", "Sweep the slip"}   # by its key
    assert set(names(shown(hub, "una", where="record.place under ['LKR-1', 'BSN-2']"))) == here - {"Shelf", "Sweep the slip"} | {"Prop the hull"}
    assert set(names(shown(hub, "una", where="record.type == 'Chore' and not record.place under 'BSN-1'"))) == {"Prop the hull"}
    assert set(names(shown(hub, "una", where="record.place == 'BSN-1'"))) == {"Shelf", "Sweep the slip"}   # that very place
    assert set(names(shown(hub, "una", where="record.type == 'Chore' and record.place != 'BSN-1'"))) == {"Paint the bollards", "Prop the hull"}
    assert set(names(shown(hub, "una", where="record.place == null"))) >= {"Harbour", "Dry dock"}


def test_a_record_moved_is_under_its_new_place_and_one_deleted_or_in_a_deleted_place_is_under_none(yard):
    hub, ids = yard
    una = hub.member("una")
    rec = hub.records.read(*ids["Bent cleat"].split("/", 1))
    hub.update_record(una, ids["Bent cleat"], {**{k: rec[k] for k in ("name", "stage")}, "owned_by": ids["Dry dock"]})
    assert "Bent cleat" in names(shown(hub, "una", where="record.place under 'BSN-2'"))
    assert "Bent cleat" not in names(shown(hub, "una", where="record.place under 'BSN-1'"))
    hub.db.records.update({"_id": ids["Shelf"]}, {"$set": {"data.meta.deleted": {"at": "2026-01-01T00:00:00Z", "by": "una", "why": "gone"}}})
    assert names(shown(hub, "una", where="record.place under 'BSN-1'")) == ["Sweep the slip"]


def test_it_goes_only_through_places_the_viewer_may_open(yard):
    hub, ids = yard
    finn = shown(hub, "finn", where=f"record.place under '{ids['Vault']}'")
    assert names(finn) == ["Count the silver"] and finn["note"] is None
    for who, where in (("una", f"record.place under '{ids['Vault']}'"), ("una", "record.place under 'BSN-3'"), ("una", "record.place under 'Vault'"),
                       ("una", "record.place under 'No such place'")):
        for w in ({"kind": "table"}, {"kind": "count"}, {"kind": "table", "type": "Chore", "columns": ["name"]},
                  {"kind": "board", "type": "Chore", "group_by": "status"}, {"kind": "chart", "type": "Chore", "group_by": "status"}):
            asks = where.replace("record.place", "record.owned_by") if w.get("type") else where
            d = shown(hub, who, where=asks, **w)
            assert d["note"] == "the place it asks for isn't there, or isn't open to you" and d["refused"] and not d["rows"]
            page = html(hub, who, d)
            assert "Vault" not in page and "silver" not in page and "BSN-3" not in page and ">0<" not in page   # no number either
    assert not names(shown(hub, "una", where=f"record.place == '{ids['Vault']}'"))


def test_it_finds_what_an_advanced_search_finds_under_the_same_place(yard):
    from nova import query
    hub, _ = yard
    for who in ("una", "kit"):
        found = query.run(hub, hub.member(who), 'under "BSN-1"')
        d = shown(hub, who, where="record.place under 'BSN-1'")
        assert {r["id"] for r in found.rows} == {r["id"] for r in d["rows"]} and found.total == d["total"]
    assert "Settle the scrape" not in names(d) and d["total"] == 5   # a claim, which Kit may not read


def test_a_view_of_a_place_lists_everything_in_it(yard):
    hub, ids = yard
    for t, w in (("Record", {"where": "record.place under of"}), ("Chore", {"where": "record.owned_by under of", "columns": ["name"]})):
        got = {r["name"] for r in shown(hub, "una", of=ids["Shelf"], type=t, **w)["rows"]}
        assert "Paint the bollards" in got and "Sweep the slip" not in got and "Prop the hull" not in got
    una, finn = hub.member("una"), hub.member("finn")
    number = shown(hub, "una", of=ids["Shelf"], kind="chart", type="Chore", group_by="status", where="record.owned_by under of")
    assert number["total"] == 1   # counted in the database, of the same records
    by_month = {"kind": "chart", "type": "Chore", "group_by": "due:month", "where": "record.owned_by under of"}
    assert shown(hub, "una", of=ids["Shelf"], **by_month)["counts"] == shown(hub, "una", of=ids["Shelf"], **by_month, via="owned_by")["counts"] == {"Dec 2026": 1}
    wrong = view_of(hub, {}, {"type": "Chore", "where": "record.owned_by under of"}, of="Locker")[1]
    assert len(wrong) == 1 and "says what ties them to it: record.place under of" in wrong[0]
    doc = {"id": "in-it", "title": "Everything in it", "of": "Locker", "widget": [{"kind": "table", "type": "Record", "where": "record.place under of"}]}
    hub.approve(finn, "view", "in-it", hub.propose("view", una, json.dumps(doc), "what a locker holds")["version"])


def test_a_place_with_more_below_it_than_are_walked_says_so_and_gives_no_number(yard, monkeypatch):
    hub, _ = yard
    monkeypatch.setattr(owners, "MAX_PLACES", 1)
    d = shown(hub, "una", where="record.place under 'BSN-1'")   # the basin and its shelf: two
    assert "more than 1 places under" in d["note"] and d["refused"] and not d["rows"]
    assert names(shown(hub, "una", where="record.place under 'BSN-2'")) == ["Prop the hull"]


@pytest.mark.parametrize("widget, words", [
    ({"type": "Chore", "where": "record.name under 'BSN-1'"}, "under asks where a record is kept: say record.owned_by under"),
    ({"type": "Basin", "where": "record.name under 'BSN-1'"}, "a Basin is kept in nothing"),
    ({"where": "record.type under 'BSN-1'"}, "under asks where a record is kept: say record.place under"),
    ({"where": "record.place under record.key"}, "a place follows it, by its key or its address"),
    ({"where": "record.place under 7"}, "a place follows it"),
    ({"where": "record.place under of"}, "this view is of none"),
    ({"type": "Chore", "where": "record.owned_by under of"}, "this view is of none"),
    ({"source": "items", "type": None, "where": "row.place under 'BSN-1'"}, expr.NO_PLACES),
    ({"kind": "history", "type": "Chore", "days": 7, "where": "record.owned_by under 'BSN-1'"}, expr.NO_PLACES),
    ({"type": "Chore", "columns": ["name"], "sections": {"field": "owned_by", "where": "record.owned_by under 'BSN-1'"}}, expr.NO_PLACES)])
def test_what_it_cannot_ask_is_refused_in_words(yard, widget, words):
    hub, _ = yard
    wrong = view_of(hub, widget)[1]
    assert [p for p in wrong if words in p], wrong


def test_a_type_and_a_workflow_never_ask_it(yard):
    hub, _ = yard
    with pytest.raises(expr.ExprError, match="under .anywhere under a place. is asked by a view"):
        expr.check("record.owned_by under 'BSN-1'")
    with pytest.raises(expr.ExprError):
        expr.holds("record.owned_by under 'BSN-1'", {"record": {"owned_by": "Basin/1"}})
    doc = {"id": "Buoy", "label": "Buoy", "scheme": "yardwork", "field": [{"name": "name"}],
           "check": [{"rule": "record.name under 'BSN-1'", "says": "in the harbour"}]}
    with pytest.raises(Invalid):
        hub.propose("type", hub.member("una"), json.dumps(doc), "asks what lies around it")


def test_a_chip_and_a_filter_of_pickers_say_it(yard):
    hub, _ = yard
    chips = [{"label": "In the harbour", "where": "record.owned_by under 'BSN-1'"}]
    v, wrong = view_of(hub, {"kind": "board", "type": "Chore", "group_by": "status", "quick": chips})
    assert not wrong
    me = hub.member("una")
    page = html(hub, "una", viewmod.compute(hub, me, v, None, {1: [0]})[0])
    assert "Sweep the slip" in page and "Paint the bollards" in page and "Prop the hull" not in page
    rules = {"rules": [{"path": "place", "op": "under", "value": "Basin/1"}, {"path": "type", "op": "==", "value": "Chore"}]}
    assert viewmod.where_of(rules) == "record.place under 'Basin/1' and record.type == 'Chore'"
    assert viewmod.where_parts(viewmod.where_of(rules))["rules"] == rules["rules"]
    here = {"rules": [{"path": "place", "op": "under", "of": True}]}
    assert viewmod.where_of(here) == "record.place under of" and viewmod.where_parts("record.place under of")["rules"] == here["rules"]


def test_a_type_kept_only_deeper_is_asked_by_a_place_above_the_ones_it_may_be_kept_in(yard):
    hub, _ = yard
    assert hub.record_type("Claim").owner["target"] == ["Locker"] and hub.place_types(hub.record_type("Claim")) == ["Locker", "Basin"]
    for named in ("BSN-1", "Harbour"):
        assert names(shown(hub, "una", type="Claim", columns=["name"], where=f"record.owned_by under '{named}'")) == ["Settle the scrape"]


def _places(hub, who, **query):
    app = App(hub, dev=False)
    return [(p["target"], p["words"], p["about"]) for p in app.api_places({"me": hub.member(who), "query": query})["records"]]


def test_the_picker_offers_only_places_the_editor_may_open_by_name_and_key(yard):
    hub, ids = yard
    shelf = (ids["Shelf"], "Harbour › Shelf (LKR-1)", "Locker")
    assert _places(hub, "una", type="Chore", q="shelf") == _places(hub, "una", type="Record", q="lkr-1") == [shelf]
    assert _places(hub, "una", ref=ids["Shelf"]) == [shelf]
    first = _places(hub, "una", type="Chore")
    assert {w for _, w, _ in first} == {"Harbour (BSN-1)", "Dry dock (BSN-2)", "Harbour › Shelf (LKR-1)"} and first[-1] == shelf   # what is in nothing first
    assert _places(hub, "finn", q="vault")[0][1] == "Vault (BSN-3)"
    assert not _places(hub, "una", q="vault") and not _places(hub, "una", q="BSN-3") and not _places(hub, "una", ref=ids["Vault"])
    assert not _places(hub, "una", type="Chore", q="scrape") and not _places(hub, "una", type="Holder")   # no place; a type kept in nothing
    fields = {f["name"]: f for f in next(t for t in App(hub, dev=False)._dashboard_catalog()["types"] if t["id"] == "Chore")["fields"]}
    assert fields["owned_by"]["place"] and not fields["name"]["place"]


@pytest.mark.parametrize("first", ["views_query", "views_access", "any_record"])
def test_the_modules_of_a_list_are_read_in_any_order(first):
    """They ask each other for names: whichever another module reads first is whole."""
    done = subprocess.run([sys.executable, "-c", f"import nova.{first}"], cwd=Path(viewmod.__file__).parents[1], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
