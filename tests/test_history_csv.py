"""A record's History as a CSV file (``export.history``, ``GET /records/T/id/history.csv``): the rows of its History tab,
the tab's filters and order carried over, whole values, "Hidden" where the reader may not read, spreadsheet formulas
quoted, and each export on the track. Walked on the boatyard copy of tests/test_history_rows.py."""

import csv
import io
import urllib.error
import urllib.request

import pytest

from conftest import M
from test_history_page import web  # noqa: F401 - the fixture
from test_history_rows import ann, made, yard  # noqa: F401 - the fixture
from test_web import call, opener, token

COLUMNS = ["Date", "Actor", "Actor kind", "Kind", "Change", "Initial value", "End value", "Group", "Note"]


def sheet(web, hub, who, ref, query=""):
    code, body = call(web, "GET", f"/records/{ref}/history.csv{query}", token(hub, who))
    assert code == 200, body
    rows = list(csv.reader(io.StringIO(body)))
    return rows[0], rows[1:]


def test_the_file_has_the_columns_and_the_whole_values_in_the_organizations_zone(yard, web):
    hub = yard
    ref = made(hub)
    story = "The gate sticks in the cold and the latch needs oil. " * 8
    hub.update_record(ann(hub), ref, {"log": story, "weather": "fair"})
    hub.move_record(ann(hub), ref, "review", comment="Over to you")
    header, rows = sheet(web, hub, "ann", ref)
    assert header == COLUMNS
    assert [r[3] for r in rows] == ["move", "field", "field", "created"]   # newest first, a write's rows together
    move, log = rows[0], next(r for r in rows if r[4] == "Log")
    assert move[:3] == ["2026-12-08T13:00:00-04:00", "Ann Lowe", "person"] and move[4:7] == ["State", "Open", "In review"]
    assert move[8] == "Over to you" and move[7] == str(int(move[7]))
    assert log[5] == "" and log[6] == story and "…" not in log[6] and "Show the difference" not in "".join(log)   # whole, no short form, no diff
    assert log[7] != move[7] and next(r for r in rows if r[4] == "Weather")[5:7] == ["", "Fair skies"]


def test_the_filters_and_the_order_of_the_tab_carry_over_to_the_file(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"note": "A", "weather": "fair"})
    hub.move_record(ann(hub), ref, "review", comment="Ready")
    hub.update_record(M(hub, "eli"), ref, {"mate": "member:bo"})
    hub.db.record_versions.update({"_id": f"{ref}@2"}, {"$set": {"at": "2026-12-01T15:00:00Z"}})   # the second version, a week back

    def kinds(query):
        return [r[3] for r in sheet(web, hub, "ann", ref, query)[1]]
    assert kinds("") == ["field", "move", "field", "field", "created"]
    assert kinds("?order=oldest") == ["created", "field", "field", "move", "field"]
    assert kinds("?kind=move") == ["move"] and kinds("?kind=field,created") == ["field", "field", "field", "created"]
    assert [r[1] for r in sheet(web, hub, "ann", ref, "?actor=eli")[1]] == ["Eli Munro"]
    assert len(sheet(web, hub, "ann", ref, "?actor=agents")[1]) == 0 and len(sheet(web, hub, "ann", ref, "?actor=people")[1]) == 5
    assert len(sheet(web, hub, "ann", ref, "?to=2026-12-02")[1]) == 2 and len(sheet(web, hub, "ann", ref, "?from=2026-12-02")[1]) == 3
    assert sheet(web, hub, "ann", ref, "?from=2026-12-09")[1] == []


def test_the_actor_is_said_in_the_file_as_on_the_tab_with_who_wrote_it_too_and_whose_move_it_followed(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"weather": "fair"}, authors=["ann", "eli"])
    went = hub.track.append(M(hub, "max"), "gate.decided", ref, data={})
    hub.update_record(ann(hub), ref, {"note": "Rounds, late"})
    hub.db.record_versions.update({"_id": f"{ref}@3"}, {"$set": {"actor": "tick:yard.tides", "run_id": "run-1", "via": went}})
    assert [r[1:3] for r in sheet(web, hub, "ann", ref)[1]] == [
        ["Scheduled work (yard) after Max Pye’s move", "automation"], ["Ann Lowe with Eli Munro", "person"], ["Ann Lowe", "person"]]
    assert [r[4] for r in sheet(web, hub, "ann", ref, "?actor=max")[1]] == ["Note"]


def test_the_link_on_the_tab_carries_the_filters_to_the_file(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"note": "A"})
    page = call(web, "GET", f"/records/{ref}?tab=history&kind=field&order=oldest&from=2026-12-01", token(hub, "ann"))[1]
    assert f'<a href="/records/{ref}/history.csv?kind=field&amp;from=2026-12-01&amp;order=oldest">Export this history (CSV)</a>' in page
    plain = call(web, "GET", f"/records/{ref}?tab=history", token(hub, "ann"))[1]
    assert f'<a href="/records/{ref}/history.csv">Export this history (CSV)</a>' in plain


def test_a_field_the_reader_may_not_read_is_hidden_in_the_file_too(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"code": "4417", "weather": "fair"})
    _, rows = sheet(web, hub, "vic", ref)
    body = str(rows)
    assert "4417" not in body and "Gate code" not in body
    (hid,) = [r for r in rows if r[5] == "Hidden"]
    assert hid[4].startswith("A field you may not read changed") and hid[6] == "Hidden"
    assert [r[6] for r in sheet(web, hub, "eli", ref)[1] if r[4] == "Gate code"] == ["4417"]


def test_a_cell_a_spreadsheet_would_read_as_a_formula_is_quoted(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"note": "=SUM(A1:A9)", "weather": "fair"}, comment="@everyone -1")
    hub.update_record(ann(hub), ref, {"log": "+1 gate"})
    _, rows = sheet(web, hub, "ann", ref)
    note = next(r for r in rows if r[4] == "Note")
    assert note[6] == "'=SUM(A1:A9)" and note[8] == "'@everyone -1"
    assert next(r for r in rows if r[4] == "Log")[6] == "'+1 gate"
    assert not [c for r in rows for c in r if c[:1] in ("=", "+", "-", "@")]


def test_each_export_is_on_the_track_as_a_read_and_an_export_of_its_own(yard, web):
    hub = yard
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"note": "A"})
    last = hub.db.events.find_one({}, sort=[("seq", -1)])["seq"]
    sheet(web, hub, "eli", ref, "?kind=field")
    after = [e for e in hub.db.events.find({"actor": "eli", "seq": {"$gt": last}}, sort=[("seq", 1)])]
    exported = [e for e in after if e["action"] == "records.exported"]
    assert len(exported) == 1 and exported[0]["subject"] == ref
    assert exported[0]["data"]["history"] is True and exported[0]["data"]["format"] == "csv" and exported[0]["data"]["kind"] == "field"
    assert exported[0]["data"]["rows"] == 1
    assert [e["data"].get("how") for e in after if e["action"] == "record.viewed" and e["data"].get("how") == "export"] == ["export"]


def test_a_viewer_out_of_reach_is_refused_and_nothing_is_exported(yard, web):
    hub = yard
    ref = made(hub)
    last = hub.db.events.find_one({}, sort=[("seq", -1)])["seq"]
    code, _ = call(web, "GET", f"/records/{ref}/history.csv", token(hub, "bo"))   # bo is a shipwright: he may not read the logbooks at all
    assert code == 403
    assert not hub.db.events.exists({"action": "records.exported", "seq": {"$gt": last}})
    assert call(web, "GET", f"/records/{ref}/history.csv")[0] == 303   # to the sign-in page
