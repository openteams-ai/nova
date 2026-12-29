"""Access scoped to a record's members, as every read path keeps it (phase G, plan rules 1, 11, 12 and 15): a list, a
search, a count, a key lookup, a view widget, an export, an MCP read, the API, a followed reference, files, history
and what links to a record leave out what the reader is not a member of, and none says how much it left out.

The fixture is neutral: a ``Client`` that lists its members (a scope), a ``Matter`` that falls under the client it
names, and a ``Memo`` that falls under none and points at a matter."""

import csv
import html
import io
import json
import re

import pytest

from conftest import M
from nova import export, importer, mcp
from nova import views as viewmod
from nova.hub import Denied, NotFound
from test_web import call, server, token  # noqa: F401 - server is a fixture

CLIENT = '''id = "Client"
label = "Client"
key = "CLT"
scheme = "workshop-service"
title = "{name}"
[members]
field = "members"
override = ["workshop-assistant"]
restricted = "private"
[[field]]
name = "name"
required = true
[[field]]
name = "members"
type = "member"
list = true
[[field]]
name = "private"
type = "boolean"
'''
MATTER = '''id = "Matter"
label = "Matter"
key = "MTR"
scheme = "workshop-service"
title = "{title}"
[access]
scope = "client"
[[field]]
name = "title"
required = true
[[field]]
name = "client"
type = "reference"
target = "Client"
required = true
[[field]]
name = "related"
type = "reference"
target = "Matter"
rel = "related"
[[field]]
name = "hours"
type = "number"
[[field]]
name = "ident"
type = "string"
identifier = true
[[field]]
name = "file"
type = "attachment"
'''
MEMO = '''id = "Memo"
label = "Memo"
key = "MEM"
scheme = "workshop-service"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "matter"
type = "reference"
target = "Matter"
'''
BY_MATTER = '''id = "memos-by-matter"
title = "Memos by matter"

[[widget]]
kind = "chart"
title = "Memos"
type = "Memo"
group_by = "matter.title"

[[widget]]
kind = "count"
title = "Hours behind the memos"
type = "Memo"
measure = "sum(matter.hours)"
'''
MATTERS = '''id = "matters"
title = "Matters"

[[widget]]
kind = "table"
title = "Every matter"
type = "Matter"
columns = ["title", "hours"]

[[widget]]
kind = "count"
title = "Hours"
type = "Matter"
measure = "sum(hours)"

[[widget]]
kind = "chart"
title = "By client"
type = "Matter"
group_by = "client"
'''


def _type(hub, src):
    tid = re.search(r'^id = "([^"]+)"', src, re.M).group(1)
    hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])


def _view(hub, src):
    hub.save_view(M(hub, "rana"), src)


def _set_up(hub, *, mine: int = 3, theirs: int = 4, closed: bool = True):
    """Two clients, Acme (amara and jo are in it) and Bolt (liam is), each with matters; the assistant noor holds the
    override role, jo has no grant on the service class. Returns ``(acme, bolt, a_matters, b_matters)`` (refs)."""
    for src in (CLIENT, MATTER, MEMO):
        _type(hub, src)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    acme = hub.create_record(amara, "Client", {"name": "Acme", "members": ["amara", "jo"], "private": closed})
    bolt = hub.create_record(liam, "Client", {"name": "Bolt", "members": ["liam"], "private": closed})
    a, b = f"Client/{acme['id']}", f"Client/{bolt['id']}"

    def matters(who, client, names, base):
        return [f"Matter/{hub.create_record(who, 'Matter', {'title': n, 'client': {'reference': client}, 'hours': base * (i + 1),'ident': f'REF-{base}{i}'})['id']}"
                for i, n in enumerate(names)]
    ours = matters(amara, a, [f"Alpha {w}" for w in ("one", "two", "three", "four", "five", "six", "seven")][:mine], 1)
    theirs = matters(liam, b, [f"Bravo {w}" for w in ("one", "two", "three", "four", "five", "six", "seven")][:theirs], 10)
    return a, b, ours, theirs


def _titles(recs):
    return [r["title"] for r in recs]


# ------------------------------------------------------------------------------------------------ lists and counts
def test_a_member_lists_only_what_falls_under_the_scopes_they_are_in(hub):
    """Plan rule 1: a list, a search by words and a search across every type hold only the records of the clients the
    reader is in; a reader who holds the override role reaches every one; a member without the grant reaches none."""
    _set_up(hub)
    amara, liam, noor, jo = (M(hub, m) for m in ("amara", "liam", "noor", "jo"))
    assert sorted(_titles(hub.search_records(amara, "Matter", limit=None))) == ["Alpha one", "Alpha three", "Alpha two"]
    assert sorted(_titles(hub.search_records(liam, "Matter", limit=None))) == \
        ["Bravo four", "Bravo one", "Bravo three", "Bravo two"]
    assert len(hub.search_records(noor, "Matter", limit=None)) == 7  # the override role: every client's
    assert hub.search_records(amara, "Matter", text="bravo", limit=None) == []  # a word of one out of reach finds none
    assert _titles(hub.search_records(amara, "Matter", text="alpha two", limit=None)) == ["Alpha two"]
    everything = hub.search_records(amara, None, text="bravo", limit=None)  # across every type: left out too
    assert everything == [] and len(hub.search_records(noor, None, text="bravo", limit=None)) == 4
    clients = hub.search_records(amara, "Client", limit=None)  # the scope itself is seen by its members only
    assert [c["name"] for c in clients] == ["Acme"]
    assert [c["name"] for c in hub.search_records(liam, "Client", limit=None)] == ["Bolt"]
    with pytest.raises(Denied):  # in a client, but with no grant on the service class: nothing
        hub.search_records(jo, "Matter", limit=None)


def test_a_count_is_its_list_and_a_page_is_full(hub):
    """Plan rule 11: the number beside a list is worked out in the database with the list's own condition, so it never
    differs from the list, and the pages of a list are as long as they are asked for, whoever is left out of them."""
    _set_up(hub, mine=7, theirs=7)
    amara, liam, noor = M(hub, "amara"), M(hub, "liam"), M(hub, "noor")
    for who, n in ((amara, 7), (liam, 7), (noor, 14)):
        assert hub.count_records(who, "Matter") == n == len(hub.search_records(who, "Matter", limit=None))
    pages = [hub.search_records(amara, "Matter", limit=3, offset=o) for o in (0, 3, 6, 9)]
    assert [len(p) for p in pages] == [3, 3, 1, 0]  # full pages, then the rest: no gaps where others' were
    seen = [t for p in pages for t in _titles(p)]
    assert len(set(seen)) == 7 and all(t.startswith("Alpha") for t in seen)
    # nothing in the length of any answer says how many were left out
    assert len(hub.search_records(amara, "Matter", limit=100)) == 7
    # the types list and the export page count what the list shows
    app = _app(hub)
    page = app.page_record_types({"me": amara, "query": {}, "path": "/records"})
    row = r"<a href=\"/records/Matter\">Matters</a>(?:(?!</tr>).)*?"   # in Matters' own row (a later row may say 14: the groups, say)
    assert re.search(row + r"<td>7</td>", page, re.S)
    assert not re.search(row + r"<td>14</td>", page, re.S)


def _app(hub):
    from nova.web.server import App
    return App(hub, dev=False)


# ------------------------------------------------------------------------------------------------------ keys
def test_a_key_out_of_reach_is_answered_as_a_key_nothing_has(hub):
    """Plan rule 1 (key lookup): a key, an identifier or a start of one names a record only to a reader who reaches it,
    and for one who does not it is answered exactly as a key no record has, in words and in what is returned."""
    _, _, ours, theirs = _set_up(hub)
    amara, noor = M(hub, "amara"), M(hub, "noor")
    mine, other = hub.key_of(ours[0]), hub.key_of(theirs[0])
    assert mine and other and mine != other
    assert hub.find_key(amara, mine)["ref"] == ours[0]
    assert hub.find_key(amara, other) is None and hub.find_key(amara, "MTR-999") is None  # one answer for both
    assert hub.find_key(noor, other)["ref"] == theirs[0]
    # an identifier (a document's number) is found the same way
    assert hub.find_key(amara, "REF-10")["ref"] == ours[0] and hub.find_key(amara, "REF-100") is None
    assert hub.find_key(noor, "REF-100")["ref"] == theirs[0]
    # the names that start so
    named = lambda who, start: sorted(n["ref"] for n in hub.names_starting(who, start, limit=50))  # noqa: E731
    assert named(amara, "MTR-") == sorted(ours) and named(noor, "MTR-") == sorted(ours + theirs)
    assert named(amara, "REF-") == sorted(ours) and named(amara, "REF-10") == [ours[0]]
    # over MCP: the same words as for a key nothing has
    gone = mcp.call_tool(hub, "core", amara, "find_by_key", {"key": "MTR-999"})
    out = mcp.call_tool(hub, "core", amara, "find_by_key", {"key": other})
    assert out["isError"] and out["content"] == gone["content"] or out["content"][0]["text"].replace(other, "X") \
        == gone["content"][0]["text"].replace("MTR-999", "X")
    assert not mcp.call_tool(hub, "core", amara, "find_by_key", {"key": mine})["isError"]


# ------------------------------------------------------------------------------------------------- widgets
def test_a_view_widget_counts_and_lists_what_the_reader_reaches(hub):
    """Plan rule 1 (a view widget): the sum, the groups and the rows of a widget are of the records the reader
    reaches; the same widget for a reader in the other client, or one with the override role, adds up differently."""
    _set_up(hub)
    _view(hub, MATTERS)
    v = hub.view("matters")
    amara, liam, noor = M(hub, "amara"), M(hub, "liam"), M(hub, "noor")

    def shown(who):
        table, count, chart = viewmod.compute(hub, who, v)
        return table, count, chart
    for who, hours, rows in ((amara, 6, 3), (liam, 100, 4), (noor, 106, 7)):
        table, count, chart = shown(who)
        assert count["number"] == hours and len(table["rows"]) == rows
        assert sum(chart["counts"].values()) == rows
    table, count, chart = shown(amara)
    assert not any("Bravo" in t["title"] for t in table["rows"]) and "Bolt" not in json.dumps(chart, default=str)
    assert "Bravo" not in json.dumps(table, default=str)


def test_a_view_followed_through_a_reference_out_of_reach_reads_nothing(hub):
    """Plan rule 12: a widget over records that are in reach, followed through a reference to a record that is not
    (a memo, read by everyone, points at a matter in the other client), reads that record's fields as nothing, never as
    the value; for a reader who reaches the matter it reads the value."""
    _, _, ours, theirs = _set_up(hub)
    amara, liam, noor = M(hub, "amara"), M(hub, "liam"), M(hub, "noor")
    hub.create_record(amara, "Memo", {"title": "About ours", "matter": {"reference": ours[0]}})
    hub.create_record(liam, "Memo", {"title": "About theirs", "matter": {"reference": theirs[0]}})
    _view(hub, BY_MATTER)
    v = hub.view("memos-by-matter")
    chart, hours = viewmod.compute(hub, amara, v)
    assert chart["counts"].get("Alpha one") == 1 and "Bravo one" not in json.dumps(chart, default=str)
    assert chart["counts"].get("none") == 1  # the memo about the other client's matter: no value to read
    assert hours["number"] == 1  # 1 hour behind amara's memo; the 10 behind liam's is not added
    chart, hours = viewmod.compute(hub, noor, v)  # the override role reads both
    assert chart["counts"].get("Bravo one") == 1 and hours["number"] == 11


# --------------------------------------------------------------------------------------------------- exports
def test_an_export_holds_what_the_reader_reaches_and_says_nothing_of_what_a_limit_keeps_from_them(hub):
    """Plan rule 1 (export): a list, one record and the organization's whole export of a reader hold only what they reach;
    a record out of reach is refused as opening it is. Nothing is counted as left out either: the other client has a limit on who sees it, and for
    whoever a limit keeps from a record it isn't there, so a number would tell them that it is. (What a space's own lists keep from them is
    counted: tests/test_by_space.py.)"""
    _, bolt, ours, theirs = _set_up(hub)
    amara, noor = M(hub, "amara"), M(hub, "noor")  # amara is also a policy owner
    body = export.records_list(hub, amara, "Matter", "csv").body.decode()
    assert "Alpha one" in body and "Bravo" not in body
    assert "Bravo one" in export.records_list(hub, noor, "Matter", "csv").body.decode()
    assert "Alpha one" in export.record(hub, amara, ours[0], "json").body.decode()
    with pytest.raises(Denied):
        export.record(hub, amara, theirs[0], "json")
    every = export.records_list(hub, amara, "Matter", "csv", every=True)
    assert "Bravo" not in every.body.decode()
    assert (every.count, every.left_out) == (3, 0)
    files, manifest = export.everything(hub, amara)
    assert {o["type"]: o["count"] for o in manifest["output"]}["Matter"] == 3
    assert not [x for x in manifest["left_out"] if x["type"] in ("Client", "Matter")]
    said = b"".join(files.values()).decode()
    assert "Alpha one" in said and "Bravo" not in said and "Bolt" not in said and not [r for r in (bolt, *theirs) if r.split("/")[1] in said]
    whole, manifest = export.everything(hub, M(hub, "rana"))   # a policy owner on no client's list either
    assert not [x for x in manifest["left_out"] if x["type"] in ("Client", "Matter")] and "Matter.ndjson" not in whole


# ------------------------------------------------------------------------------------------------- MCP and API
def test_mcp_reads_and_searches_only_what_the_reader_reaches(hub):
    _, _, ours, theirs = _set_up(hub)
    amara, noor = M(hub, "amara"), M(hub, "noor")
    out = mcp.call_tool(hub, "organization", amara, "read_matter", {"id": theirs[0].split("/", 1)[1]})
    assert out["isError"] and "Bravo" not in json.dumps(out)
    assert not mcp.call_tool(hub, "organization", amara, "read_matter", {"id": ours[0].split("/", 1)[1]})["isError"]
    found = mcp.call_tool(hub, "organization", amara, "search_matter", {"text": "bravo"})
    assert found["structuredContent"]["records"] == [] and "Bravo" not in json.dumps(found)
    allmine = mcp.call_tool(hub, "organization", amara, "search_matter", {})
    assert len(allmine["structuredContent"]["records"]) == 3
    assert len(mcp.call_tool(hub, "organization", noor, "search_matter", {})["structuredContent"]["records"]) == 7
    # a search about a record out of reach says there is none, as for one that is not there
    gone = mcp.call_tool(hub, "organization", amara, "search_matter", {"about": "Matter/nothing"})
    out = mcp.call_tool(hub, "organization", amara, "search_matter", {"about": theirs[0]})
    assert out["isError"] == gone["isError"]


def test_the_api_refuses_a_record_out_of_reach_and_lists_none_of_them(hub, server):
    _, _, ours, theirs = _set_up(hub)
    amara = token(hub, "amara")
    code, got = call(server, "GET", f"/api/records/{ours[0]}", amara)
    assert code == 200 and "Alpha one" in got
    code, got = call(server, "GET", f"/api/records/{theirs[0]}", amara)
    assert code == 403 and "Bravo" not in got
    code, got = call(server, "GET", "/api/records/Matter/$export?format=csv", amara)
    assert code == 200 and "Alpha" in got and "Bravo" not in got
    code, got = call(server, "GET", f"/records/{theirs[0]}", amara)  # its page, by its address
    assert code == 403 and "Bravo" not in got
    # its key is answered as a key no record has: the same status and the same words
    key, missing = hub.key_of(theirs[0]), "MTR-999"
    gone = call(server, "GET", f"/api/keys/{missing}", amara)
    out = call(server, "GET", f"/api/keys/{key}", amara)
    assert out[0] == gone[0] == 404 and out[1].replace(key, "X") == gone[1].replace(missing, "X")
    assert call(server, "GET", f"/api/keys/{hub.key_of(ours[0])}", amara)[0] == 200
    assert call(server, "GET", f"/{key}", amara)[0] == 404


# ------------------------------------------------------------------------------- links, files, history, import
def _linked(hub):
    """The same fixture with the clients open while the matters are linked across them (one links to the other: the
    write refuses it once they are private), then closed."""
    a, b, ours, theirs = _set_up(hub, closed=False)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    hub.update_record(amara, ours[0], {"related": {"reference": theirs[0]}})
    hub.update_record(liam, theirs[0], {"related": {"reference": ours[0]}})
    hub.update_record(amara, a, {"private": True})
    hub.update_record(liam, b, {"private": True})
    return a, b, ours, theirs


def test_what_links_to_a_record_leaves_out_what_is_out_of_reach_and_a_page_with_such_a_link_renders(hub, server):
    """Plan rule 11 (linked here, children) and the risk 'a stub breaks a caller': a page whose record points at one
    out of reach, and is pointed at by one, renders without error and names neither; the reader who reaches both
    sees both."""
    _, _, ours, theirs = _linked(hub)
    amara, noor = M(hub, "amara"), M(hub, "noor")
    assert [x["ref"] for x in hub.linked(amara, ours[0])] == []
    assert [x["ref"] for x in hub.linked(noor, ours[0])] == [theirs[0]]
    for path in (f"/records/{ours[0]}", f"/records/{ours[0]}?tab=history", "/records/Matter", f"/records/Matter?q=alpha",
                 "/records", "/records/Client", f"/records/Matter?linked={ours[0]}"):
        code, page = call(server, "GET", path, token(hub, "amara"))
        assert code == 200, (path, page[:300])
        assert "Bravo" not in html.unescape(page) and hub.key_of(theirs[0]) not in page, path
    code, page = call(server, "GET", f"/records/{ours[0]}", token(hub, "noor"))
    assert code == 200 and "Bravo one" in html.unescape(page)


def test_a_file_history_and_journey_of_a_record_out_of_reach_are_refused(hub):
    _, _, ours, theirs = _set_up(hub)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    att = hub.add_file(liam, "Matter", b"the plan of the other client", "plan.txt", "text/plain")
    hub.update_record(liam, theirs[0], {"file": att})
    assert hub.read_file(liam, theirs[0], att["blob"])[0] == b"the plan of the other client"
    with pytest.raises(Denied):
        hub.read_file(amara, theirs[0], att["blob"])
    assert hub._reads_file_in(liam, theirs[0], att["blob"]) and not hub._reads_file_in(amara, theirs[0], att["blob"])
    for ask in (hub.record_history, hub.record_journey, hub.record_activity):
        with pytest.raises(Denied):
            ask(amara, theirs[0])
        ask(amara, ours[0])  # her own is read as before


def test_an_import_matches_only_what_the_importer_reaches(hub):
    _, _, ours, theirs = _set_up(hub)
    amara = M(hub, "amara")
    spec = 'type = "Matter"\nmatch = "id"\non_match = "update"\n[columns]\nid = "Id"\nhours = "Hours"\n'
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Id", "Hours"])
    w.writerow([ours[0].split("/", 1)[1], "9"])
    w.writerow([theirs[0].split("/", 1)[1], "9"])
    got = importer.run(hub, amara, spec, buf.getvalue().encode(), dry_run=True)
    assert got["updated"] == [ours[0]]  # the row for her own matter is matched; the other is no match: a new record, refused
    assert len(got["problems"]) == 1 and got["problems"][0].startswith("row 3: ")  # (as taken: next test)
    assert "Bravo" not in json.dumps(got)


NOTE = '''id = "Note"
label = "Note"
key = "NOT"
scheme = "workshop-service"
title = "{subject}"
unique = ["ref"]
[access]
scope = "client"
[[field]]
name = "subject"
required = true
[[field]]
name = "ref"
required = true
[[field]]
name = "client"
type = "reference"
target = "Client"
required = true
'''


def test_an_import_row_that_matches_a_record_out_of_reach_is_a_new_record_refused_as_taken(hub):
    """Decision: matching reads only what the importer reaches (plan, "Export and import"), so a row whose unique key
    or id is held by a record out of reach finds no match, whatever ``on_match`` says (no ``skipped``, no
    ``updated``, no "not a member of this ..."). It is then a new record, and the write's own checks refuse it in the
    words anyone typing it gets: the value is taken, saying nothing of what holds it. One they reach is matched."""
    a, b, ours, theirs = _set_up(hub)
    _type(hub, NOTE)
    amara, liam, noor = M(hub, "amara"), M(hub, "liam"), M(hub, "noor")
    hub.create_record(amara, "Note", {"subject": "Ours", "ref": "N-1", "client": {"reference": a}})
    hub.create_record(liam, "Note", {"subject": "Bravo secret", "ref": "N-2", "client": {"reference": b}})

    def run(who, rows, on_match, **kw):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Ref", "Subject", "Client"])
        for r in rows:
            w.writerow([r, "Changed", a])
        spec = f'type = "Note"\nmatch = "ref"\non_match = "{on_match}"\n[columns]\nref = "Ref"\nsubject = "Subject"\nclient = "Client"\n'
        return importer.run(hub, who, spec, buf.getvalue().encode(), dry_run=True, **kw)
    for on_match in ("update", "skip", "refuse"):
        got = run(amara, ["N-1", "N-2"], on_match)
        assert len(got["problems"]) == 1 or on_match == "refuse", got
        said = json.dumps(got["problems"])
        assert "Bravo" not in said and "Note/" not in said and "not a member" not in said, said
        out = [p for p in got["problems"] if p.startswith("row 3: ")]
        assert out and "N-2 is already taken" in out[0], got["problems"]
    got = run(amara, ["N-1", "N-2"], "update")
    assert len(got["updated"]) == 1 and got["skipped"] == [] and got["created"] == []
    assert run(noor, ["N-2"], "skip")["skipped"], "an override role reaches it: matched as before"
    # by id: a row for an id a record out of reach holds is a new record with a taken id
    spec = 'type = "Matter"\nmatch = "id"\non_match = "skip"\n[columns]\nid = "Id"\ntitle = "Title"\nclient = "Client"\n'
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Id", "Title", "Client"])
    w.writerow([theirs[0].split("/", 1)[1], "Again", a])
    got = importer.run(hub, amara, spec, buf.getvalue().encode(), dry_run=True)
    assert got["skipped"] == [] and got["problems"] == [f"row 2: the id {theirs[0].split('/', 1)[1]} is already taken"], got


def test_a_history_chart_counts_the_changes_it_reads_of_what_the_member_reaches_only(hub, monkeypatch):
    """The limits of a history chart (changes read, records that stood before the window) count only the records the
    member reaches: a scope they are not in adds nothing to the count, so neither the message nor the chart tells how
    much lies out of reach (``record_versions`` has no scope column: the reached records' ids go into the query)."""
    from nova import views_history
    _set_up(hub, mine=3, theirs=4)
    amara, liam, noor = M(hub, "amara"), M(hub, "liam"), M(hub, "noor")
    one, wrong = viewmod.widget({"kind": "history", "type": "Matter", "days": 3}, 0)
    assert not wrong, wrong
    view = viewmod.View(id="t", title="T", widgets=[one])

    def note(who):
        return viewmod.compute(hub, who, view)[0].get("note")
    monkeypatch.setattr(views_history, "MAX_CHANGES", 3)  # three changes of her own, four of his, seven in all
    assert note(amara) is None
    assert note(liam) == "a history chart reads at most 3 changes, and this window holds more"
    assert note(noor) == "a history chart reads at most 3 changes, and this window holds more"  # the override role: all
    monkeypatch.setattr(views_history, "MAX_CHANGES", 50000)
    hub.db.record_versions.c.update_many({"type": "Matter"}, {"$set": {"at": "2020-01-01T00:00:00Z"}})  # all before it
    monkeypatch.setattr(views_history, "MAX_RECORDS", 3)
    assert note(amara) is None
    assert note(liam) == "a history chart reads at most 3 records, and there are 4 of these"  # his four, not seven
    assert note(noor) == "a history chart reads at most 3 records, and there are 7 of these"  # the override role: all
    monkeypatch.setattr(views_history, "MAX_RECORDS", 5)  # five fit all of hers and his, not all seven that stood
    assert note(amara) is None and note(liam) is None
    assert note(noor) == "a history chart reads at most 5 records, and there are 7 of these"


# ---------------------------------------------------------------------------------------- the plan of a query
@pytest.mark.integration   # MongoDB's own plan for a query
def test_a_list_of_a_member_is_read_by_the_index_on_limit_and_time(hub):
    """Plan rule 15: the query a list is made of is answered by the index on (limit, updated_at): one read of each limited client
    the member is in, merged in the order of time, and not a walk down every record of the type and a filter. Shown
    on twelve thousand records in two hundred clients, a member of fifty, a page of fifty-one: the keys looked at stay
    about the page."""
    from collections.abc import Mapping
    _set_up(hub, mine=3, theirs=4)
    amara = M(hub, "amara")
    base = hub.db.records.find_one({"type": "Matter"})
    hub.db.records.c.insert_many([{**{k: v for k, v in base.items() if k != "_id"}, "_id": f"Matter/x{i}", "id": f"x{i}",
                                   "key": None, "scope": f"Client/s{i % 200}", "limit": f"Client/s{i % 200}",
                                   "updated_at": f"2031-01-01T00:00:00.{i:06d}Z"} for i in range(12000)])
    mine = [f"Client/s{i}" for i in range(0, 200, 4)]
    frag = hub.reach_filter(amara, hub.family("Matter"))
    # the limits that let the member in are three of the fifty: put them into the fragment as a member of fifty has it
    assert set(frag) == {"limit"} and len(frag["limit"]["$in"]) > 1
    found = {"limit": {"$in": [None, *mine]}}
    flt = {"$and": [{"type": "Matter"}, found]}
    out = hub.db.records.c.database.command({"explain": {"find": hub.db.records.c.name, "filter": flt,
                                                        "sort": {"updated_at": -1}, "limit": 51},
                                             "verbosity": "executionStats"})

    def walk(node, out):
        if isinstance(node, Mapping):
            if "stage" in node:
                out.append((node["stage"], node.get("indexName")))
            for v in node.values():
                walk(v, out)
        elif isinstance(node, list):
            for v in node:
                walk(v, out)
        return out
    stages = walk(out["queryPlanner"]["winningPlan"], [])
    assert ("IXSCAN", "limit_1_updated_at_1") in stages and not any(s == "COLLSCAN" for s, _ in stages), stages
    assert out["executionStats"]["totalKeysExamined"] < 400, out["executionStats"]["totalKeysExamined"]
