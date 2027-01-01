"""A widget over records of any type (``"type": "Record"``, nova/any_record.py): a list, a table or a number whose rows are of
every type the viewer may read, each read by its own type, found by what every record has (part of #510)."""
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from nova import any_record, clock
from nova import mcp
from nova import views as viewmod
from test_list_in_a_space import ask
from test_web import token  # noqa: F401
from yardspace import basins, html, make, names, shown, view_of


@pytest.fixture
def yard(monkeypatch, tmp_path):
    return basins(monkeypatch, tmp_path)


WORK = "record.type in ['Chore', 'Fault', 'Claim']"


def test_a_list_holds_records_of_every_type_each_in_its_own_words(yard):
    hub, ids = yard
    d = shown(hub, "una", where=WORK, columns=["title", "type", "state", "place"])
    got = {r["name"]: [d["value"](r, c["path"]) for c in d["columns"]] for r in d["rows"]}
    assert got["Paint the bollards"] == ["Paint the bollards", "Chore", "Under way", "LKR-1 Shelf"]
    assert got["Bent cleat"] == ["Bent cleat", "Fault", "Being checked", "LKR-1 Shelf"]      # its own field, its own words
    assert got["Settle the scrape"][1:3] == ["Scrape claim", "Open"]
    assert [c["label"] for c in d["columns"]] == ["Name", "Type", "Status", "Kept in"]
    page = html(hub, "una", d)
    assert f'href="/records/{ids["Bent cleat"]}"' in page and ">FLT-1<" in page   # each row opens its own record, by its key


def test_a_record_of_a_type_the_viewer_may_not_read_is_neither_shown_nor_counted_nor_named(yard):
    hub, _ = yard
    una, kit = shown(hub, "una", where=WORK), shown(hub, "kit", where=WORK)
    assert "Settle the scrape" in names(una) and una["total"] == 5
    assert set(names(kit)) == set(names(una)) - {"Settle the scrape"} and kit["total"] == 4
    for d in (kit, shown(hub, "kit", kind="count", where=WORK), shown(hub, "kit", where="record.type == 'Claim'"),
              shown(hub, "kit", where="record.state == 'settled'")):
        said = html(hub, "kit", d) + str(d["note"])
        assert "laim" not in said and "scrape" not in said and "Not shown" not in said and d["note"] is None
    assert shown(hub, "kit", kind="count", where=WORK)["total"] == 4
    assert shown(hub, "kit", where="record.type == 'Claim'")["total"] == 0


def test_a_record_out_of_the_viewers_reach_is_neither_shown_nor_counted(yard):
    hub, ids = yard
    assert "Count the silver" in names(shown(hub, "finn", where="record.type == 'Chore'"))
    d = shown(hub, "una", where="record.type in ['Chore', 'Basin']")
    assert not {"Count the silver", "Vault"} & set(names(d)) and d["total"] == len(d["rows"]) == 5
    assert shown(hub, "una", kind="count", where="record.type in ['Chore', 'Basin']")["total"] == 5


def test_a_place_the_viewer_may_not_open_isnt_named(yard):
    hub, ids = yard
    dock = make(hub, "Locker", "Sealed box", ids["Dry dock"])
    hub.update_record(hub.member("una"), ids["Dry dock"], {"name": "Dry dock", "people": ["una"], "private": False})
    lone = make(hub, "Chore", "Oil the winch", dock)
    d = shown(hub, "una", where="record.type == 'Chore'", columns=["title", "place"])
    row = next(r for r in d["rows"] if r["name"] == "Oil the winch")
    assert d["value"](row, "place") == "LKR-2 Sealed box"
    raw = {**hub.records.read(*lone.split("/", 1)), "owned_by": ids["Vault"]}   # as it would stand beside a basin closed to her
    assert d["value"](raw, "place") == "Not shown"


def test_a_condition_asks_by_type_state_key_and_when_it_changed(yard, frozen_clock):
    hub, _ = yard

    def by(where):
        return set(names(shown(hub, "una", where=where)))
    assert by("record.state == 'checking'") == by("record.state == 'Being checked'") == {"Bent cleat"}   # its name or its words
    assert by(f"{WORK} and not record.state in ['todo', 'open']") == {"Paint the bollards", "Bent cleat"}
    # (what spaces are set up by at first is a record with a state too, which everyone may read: #577; and a place with no workflow of its own is active)
    assert by("record.type != 'Chore' and record.state != null") == {"Bent cleat", "Settle the scrape", "Standard", "Dry dock", "Harbour", "Shelf"}
    assert by("record.type != 'Chore' and record.state == 'Active'") == {"Dry dock", "Harbour", "Shelf"}
    assert by("record.key in ['chr-1', 'FLT-1']") == {"Sweep the slip", "Bent cleat"}
    assert by("record.updated > today") == set() and "Tide table" in by("record.updated <= today")
    assert by("record.type == 'Fault' or record.key == 'CHR-1'") == {"Bent cleat", "Sweep the slip"}


def test_a_day_a_record_changed_on_is_the_organizations_day(yard, monkeypatch):
    hub, ids = yard
    monkeypatch.setattr(clock, "real", lambda: datetime(2026, 12, 11, 2, 30, tzinfo=timezone.utc))   # 22:30 on the 10th in Halifax
    make(hub, "Chore", "Bail the skiff", ids["Harbour"])

    def by(where):
        return "Bail the skiff" in names(shown(hub, "una", where=where))
    for where, found in (("== '2026-12-10'", True), ("== '2026-12-11'", False), ("== today", True), ("!= '2026-12-10'", False),
                         (">= today", True), (">= '2026-12-11'", False), ("< '2026-12-11'", True), ("< today", False), ("<= '2026-12-10'", True),
                         ("> '2026-12-10'", False), ("> '2026-12-09'", True), (">= '2026-12-10T22:15'", True), (">= '2026-12-10T22:45'", False)):
        assert by(f"record.updated {where}") is found, where
    d = shown(hub, "una", where="record.updated == today", columns=["title", "updated"])
    assert "2026-12-10 22:30" in html(hub, "una", d)


def test_a_list_is_ordered_and_cut_in_the_database_and_its_number_is_all_of_them(yard):
    hub, _ = yard
    d = shown(hub, "una", where=WORK, sort="key", limit=2)
    assert [hub.key_shown(r) for r in d["rows"]] == ["CHR-1", "CHR-2"] and d["total"] == 5
    assert [hub.record_type(r["resourceType"]).label for r in shown(hub, "una", where=WORK, sort="type", descending=True)["rows"]] == \
        ["Scrape claim", "Fault", "Chore", "Chore", "Chore"]   # by its label
    assert names(shown(hub, "una", where=WORK, sort="updated", descending=True, limit=1)) == names(shown(hub, "una", where=WORK, limit=1)) \
        == ["Bent cleat"]   # newest first when it says nothing


def test_a_column_is_headed_as_the_type_the_search_names_has_it(yard):
    hub, _ = yard
    for kind in ("table", "calendar"):
        d = shown(hub, "una", kind=kind, query="type = Chore", columns=["title", "owned_by", "updated"], **({"date": "due"} if kind == "calendar" else {}))
        assert [c["label"] for c in d["columns"]][:3] == ["Name", "Kept in", "Last changed"]


def test_a_row_says_its_type_once(yard):
    hub, _ = yard
    one = {"where": "record.key == 'FLT-1'"}
    assert html(hub, "una", shown(hub, "una", kind="list", columns=["title"], **one)).count(">Fault<") == 1   # beside its name
    assert html(hub, "una", shown(hub, "una", kind="list", columns=["title", "type"], **one)).count(">Fault<") == 1
    assert html(hub, "una", shown(hub, "una", **one)).count(">Fault<") == 1   # a table with no columns named has a Type column


@pytest.mark.parametrize("widget, words", [
    ({"kind": "chart", "group_by": "type"}, "name one type for a chart"),
    ({"columns": ["cause"]}, "a record of any type has no column 'cause' (its columns: title, type, state, place, due, updated, assignee, reporter)"),
    ({"sort": "state"}, "not ordered by 'state' (by: type, due, key, updated, assignee, reporter)"),
    ({"where": "record.cause == 'rot'"}, "a record of any type is asked by type, state, place, due, key, updated, assignee, reporter, not by 'cause'"),
    ({"where": "record.due <= '2026-12-10T12:00'"}, "due is compared with a day ('2026-01-31', today + 7d)"),
    ({"where": "record.assignee > 'mel'"}, "assignee is compared by ==, !=, in, not by >"),
    ({"where": "record.type == 'Raft'"}, "there is no record type 'Raft'"),
    ({"where": "record.state == 'afloat'"}, "no type has a state 'afloat'"),
    ({"where": "record.state < 'open'"}, "state is compared by ==, !=, in, not by <"),
    ({"where": "record.updated >= 'spring'"}, "updated is compared with a day or a time"),
    ({"where": "record.type == record.state"}, "compared with a value, not with another field"),
    ({"where": "count(record.lines.*) > 0"}, "a record of any type is asked by"),
    ({"via": "owned_by"}, "via reads the fields of one type"),
    ({"edit": True}, "edit reads the fields of one type"),
    ({"kind": "count", "measure": "sum(hours)"}, "measure reads the fields of one type"),
    ({"every_kind": True}, "Record lists every type already")])
def test_what_it_cannot_read_is_refused_in_words(yard, widget, words):
    hub, _ = yard
    wrong = view_of(hub, widget)[1]
    assert len([p for p in wrong if words in p]) == 1, wrong


def test_a_view_of_a_subject_lists_what_is_about_it_whatever_its_type(yard):
    hub, _ = yard
    una = hub.member("una")
    ada, ben = (f"Holder/{hub.create_record(una, 'Holder', {'name': n, 'berth': b})['id']}" for n, b in (("Ada Roy", "C1"), ("Ben Hart", "C2")))
    for h, what in ((ada, "Fit a cleat"), (ben, "Scrape the keel")):
        hub.create_record(una, "Job", {"holder": h, "what": what})
    d = shown(hub, "una", of=ada, columns=["title", "type"])
    assert [r["what"] for r in d["rows"] if r["resourceType"] == "Job"] == ["Fit a cleat"] and "Ben Hart" not in html(hub, "una", d)
    assert "says what ties them to it" in "".join(view_of(hub, {}, {"type": "Chore", "via": "owned_by"}, of="Basin")[1])


def test_a_condition_a_view_kept_after_its_type_went_says_so(yard):
    hub, _ = yard
    v, _ = view_of(hub, {"where": "record.type == 'Chore'"})
    v.widgets[0]["where"] = "record.type == 'Raft'"
    d = viewmod.compute(hub, hub.member("una"), v)[0]
    assert d["note"] == "its condition can't be read: there is no record type 'Raft'" and d["refused"] and not d["rows"]


def test_a_view_of_only_such_lists_is_everybody_s_and_read_over_mcp(yard):
    hub, ids = yard
    una = hub.member("una")
    doc = {"id": "lately", "title": "Changed lately", "nav": True, "widget": [{"kind": "table", "type": "Record", "where": WORK, "limit": 3}]}
    hub.save_view(una, json.dumps(doc), "what changed")
    assert "lately" in [v.id for v in hub.views_for(hub.member("kit"))]
    for page in ("/views/lately", f"/records/{hub.view_type()}"):   # its page, and Setup's list of the organization's views
        code, said = ask(hub, "kit", page)
        assert code == 200 and "Changed lately" in said, page
    d = shown(hub, "kit", where="record.key == 'FLT-1'")
    assert mcp._row(hub, d, d["rows"][0])["ref"] == ids["Bent cleat"]


def test_the_view_editor_offers_any_type_of_record_and_keeps_its_condition_as_pickers(yard):
    hub, _ = yard
    from nova.web.server import App
    one = next(t for t in App(hub, dev=False)._dashboard_catalog()["types"] if t["id"] == "Record")
    by = {f["name"]: f for f in one["fields"]}
    assert one["kinds"] == list(any_record.KINDS) and by["type"]["labels"]["Fault"] == "Fault"
    assert by["state"]["labels"]["checking"] == "Being checked" and not by["title"]["filter"]
    text = {"id": "x", "title": "X", "widget": [{"kind": "table", "type": "Record", "where": "record.type in ['Chore'] and record.updated >= today - 7d"}]}
    rules = viewmod.doc_of(json.dumps(text))["widget"][0]["filter"]["rules"]
    assert rules == [{"path": "type", "op": "in", "value": ["Chore"]}, {"path": "updated", "op": ">=", "today": "-7d"}]


@pytest.mark.parametrize("first", ["query", "views_query", "views_access", "any_record"])
def test_any_of_the_modules_that_read_a_view_may_be_loaded_first(first):
    got = subprocess.run([sys.executable, "-c", f"import nova.{first}"], cwd=Path(any_record.__file__).parents[1], capture_output=True, text=True)
    assert got.returncode == 0, got.stderr
