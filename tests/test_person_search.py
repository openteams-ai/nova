"""Finding records by the people they name and by what is known of those people (#627, phase 4): ``assignee.manager = me`` in a
search, in a list's filters, in a view's numbers, tables, charts and boards, all alike, and for each reader only as far as they may
see of a member. The words of a path are ``test_person_paths.py``'s."""
import json
import re
import urllib.parse
from html import unescape
from types import SimpleNamespace

import pytest
from conftest import M
from gates_yard import FIELDS, job_type
from test_person_paths import MEMBER, people_yard, reports_to
from yardspace import html, shown, view_of

from nova import data_request, listing, person_paths, query, query_help, schema
from nova import views as viewmod
from nova import views_query as vq
from nova.web.add_here import AddHere
from nova.web.server import App

pytestmark = pytest.mark.usefixtures("field_lists_of_old")   # the yard's salary keeps a list of its own, as a type approved before may

TYPES = {"Job": schema.parse(json.dumps(job_type())), "Member": schema.parse(MEMBER),
         "Own": schema.parse(json.dumps(job_type(id="Own", key="OWN", field=[{"name": "reporter", "type": "string"}, *FIELDS])))}


# ------------------------------------------------------------------------------------------------- the rule, with no database
@pytest.mark.parametrize("rtype, path, at, kind, label", [
    ("Job", "assignee", "meta.assignee", "member", "Assignee"), ("Job", "reporter.manager", "manager", "member", "Reporter › Manager"),
    ("Job", "keeper.location", "location", "choice", "Keeper › Location"), ("Own", "reporter", "reporter", "string", "Reporter")])
def test_a_path_is_read_where_the_person_and_their_record_keep_it(rtype, path, at, kind, label):
    c = vq.resolve(TYPES.get, TYPES[rtype], path)
    assert (c.path, c.type, c.label) == (at, kind, label) and (c.target == "Member") is ("." in path)


@pytest.mark.parametrize("path, words", [
    ("assignee.maneger", "a member has no field 'maneger' (did you mean 'manager'?)"), ("assignee.manager.manager", "one name follows the person here, not two"),
    ("keeper.buddies", "may be several values"), ("holder.keeper.manager", "Berth holder")])
def test_one_that_is_not_is_refused_in_words(path, words):
    of = {**TYPES, "Holder": schema.parse(json.dumps({"id": "Holder", "label": "Berth holder", "scheme": "berths", "field": [{"name": "name", "type": "string"}]}))}
    with pytest.raises(ValueError) as no:
        vq.resolve(of.get, TYPES["Job"], path)
    assert words in str(no.value)


def test_whom_every_record_names_is_offered_beside_a_types_own_fields():
    assert [f["name"] for f in person_paths.every(TYPES["Job"])] == ["assignee", "reporter"]
    assert [f["name"] for f in person_paths.every(TYPES["Own"])] == ["assignee"]   # its own ``reporter`` is the one meant
    assert listing._find(TYPES["Own"], "reporter")["path"] == "reporter" and listing._find(TYPES["Job"], "reporter")["path"] == "meta.reporter"
    known = {f["name"] for f in person_paths.known(TYPES.get)}
    assert {"manager", "location", "salary", "phone"} <= known and "buddies" not in known


@pytest.mark.parametrize("lanes, lane, says", [
    ("keeper", "mel", {"keeper": "mel"}), ("keeper", "none", {}), ("assignee", "mel", None), ("assignee", "none", None), ("reporter", "none", None)])
def test_no_record_is_added_in_a_row_for_who_has_it(lanes, lane, says):
    """A new record is its maker's: typed in another's row of the board, or in nobody's, it would not be there."""
    pages = AddHere()
    pages.hub = SimpleNamespace(record_type=TYPES.get)
    assert pages._column_says({"add": "Job", "lanes": lanes}, "lanes", lane) == says


# ------------------------------------------------------------------------------------------------- in an organization
@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return people_yard(tmp_path_factory, monkeypatch)


@pytest.fixture
def jobs(hub):
    """Mel and Alan report to Bo. Mel has one job, Una one that Mel keeps, and Alan one that Mel asked for. (Alan is last by id, first by name.)"""
    hub.add_member(M(hub, "una"), {"id": "zed", "name": "Alan Boudreau", "roles": ["shipwright"]})
    reports_to(hub, "zed", "bo")
    hub.update_record(M(hub, "una"), "Member/mel", {"location": "pier", "salary": 10})
    hub.update_record(M(hub, "una"), "Member/zed", {"location": "town", "salary": 20})
    holder = hub.create_record(M(hub, "una"), "Holder", {"name": "Ida Rafuse", "berth": "C14", "phone": "902 555 0142"})
    out = {}
    for who, what, keeper in (("mel", "Antifoul the hull", "una"), ("una", "Splice the line", "mel"), ("mel", "Prop the keel", "zed")):
        out[what] = "Job/" + hub.create_record(M(hub, who), "Job", {"holder": {"reference": f"Holder/{holder['id']}"}, "what": what, "stage": "asked", "keeper": keeper})["id"]
    hub.records.assign("Job", out["Prop the keel"].partition("/")[2], "zed")
    return out


def found(hub, who, q) -> list[str]:
    got = query.run(hub, M(hub, who), q)
    assert got.total == len(got.rows)
    return sorted(r.get("what") or r["name"] for r in got.rows)


TEAM = ["Antifoul the hull", "Prop the keel"]


@pytest.mark.parametrize("q, who, what", [
    ("type = Job AND assignee.manager = me", "bo", TEAM), ("assignee.manager = me", "bo", TEAM), ("assignee.manager = me", "una", []),
    ("type in (Job, Holder) AND assignee.manager = 'Bo Zwicker'", "una", TEAM), ("type = Job AND assignee = me", "una", ["Splice the line"]),
    ("assignee = me", "una", ["Ida Rafuse", "Splice the line"]), ("type = Job AND reporter != mel", "bo", ["Splice the line"]),
    ("type = Job AND keeper.manager = bo", "una", ["Prop the keel", "Splice the line"]), ("reporter.location = pier AND assignee.location = town", "bo", ["Prop the keel"]),
    ("type = Job AND assignee.manager is empty", "bo", ["Splice the line"]),
    ("type = Member AND manager = bo", "una", ["Alan Boudreau", "Mel Tanner"]), ("assignee.manager = bo AND NOT (type != Member)", "una", ["Alan Boudreau", "Mel Tanner"])])
def test_a_search_finds_records_by_whom_they_name_and_what_is_known_of_them(hub, jobs, q, who, what):
    assert found(hub, who, q) == what   # (a member's own record only where its type is named)


def test_it_is_ordered_by_name_and_says_whose_each_is(hub, jobs):
    got = query.run(hub, M(hub, "bo"), "type = Job ORDER BY assignee.name")
    assert [hub.assignee_of(r) for r in got.rows] == ["zed", "mel", "una"]
    d = shown(hub, "bo", where="record.type == 'Job'", columns=["title", "assignee"], sort="assignee")
    assert [d["value"](r, "assignee") for r in d["rows"]] == ["Alan Boudreau", "Mel Tanner", "Una Falk"]
    cols, wrong = query.choose(hub, M(hub, "bo"), [], ["assignee", "reporter"])
    assert [c.name for c in cols] == ["assignee", "reporter"] and not wrong
    assert [c.name for c in query.choose(hub, M(hub, "bo"), [], [])[0]] == ["updated"]   # and none that wasn't asked for
    page = App(hub, dev=True).page_query({"me": M(hub, "bo"), "query": {"q": "assignee.manager = me", "cols": "assignee"}, "path": "/search/advanced"})
    assert "Alan Boudreau" in page and "Prop the keel" in page and "Splice the line" not in page


def numbers(hub, who, where) -> dict:
    """How many records hold ``where`` as each kind of widget says it, and as a search does."""
    at = lambda **w: shown(hub, who, **{"type": "Job", "where": where, **w})  # noqa: E731
    line = at(kind="line", x="meta.lastUpdated:year")["line"]
    return {"count": at(kind="count")["total"], "table": len(at(kind="table")["rows"]), "list": len(at(kind="list")["rows"]),
            "chart": sum(at(kind="chart", group_by="stage")["counts"].values()), "by person": sum(at(kind="chart", group_by="assignee")["counts"].values()),
            "by manager": sum(at(kind="chart", group_by="assignee.manager")["counts"].values()), "line": sum(line["series"][0]["values"]) if line["series"] else 0,
            "board": at(kind="board", group_by="stage", lanes="assignee")["total"],
            "search": len(found(hub, who, "type = Job AND " + where.replace("record.", "").replace("==", "=")))}


@pytest.mark.parametrize("where, n", [("record.assignee.manager == me", 2), ("record.assignee == me", 0), ("record.reporter == 'mel'", 2),
                                      ("record.keeper.manager != 'bo'", 1), ("record.assignee.location == 'town' or record.reporter.location == 'town'", 1)])
def test_every_widget_and_a_search_agree(hub, jobs, where, n):
    got = numbers(hub, "bo", where)
    assert got == dict.fromkeys(got, n)


def test_a_view_says_the_people_by_name_and_reads_them_once(hub, jobs, monkeypatch):
    reads, read = [], type(hub.records).read_many

    def seen(self, refs, *a, **k):
        refs = list(refs)
        reads.extend([refs] if any(str(x).startswith("Member/") for x in refs) else [])
        return read(self, refs, *a, **k)
    monkeypatch.setattr(type(hub.records), "read_many", seen)
    d = shown(hub, "bo", type="Job", where="record.assignee.manager == me", columns=["what", "assignee", "assignee.manager", "assignee.location"], sort="assignee")
    assert [[d["value"](r, c["path"]) for c in d["columns"]] for r in d["rows"]] == [
        ["Prop the keel", "Alan Boudreau", "Bo Zwicker", "Town"], ["Antifoul the hull", "Mel Tanner", "Bo Zwicker", "Pier"]]
    assert [c["label"] for c in d["columns"]][1:] == ["Assignee", "Assignee › Manager", "Assignee › Location"]
    assert len(reads) <= 2 and shown(hub, "una", type="Job", kind="chart", group_by="assignee.manager")["counts"] == {"Bo Zwicker": 2, "none": 1}
    d = shown(hub, "una", type="Job", kind="board", group_by="stage", lanes="assignee")
    assert d["lane_names"] == {"zed": "Alan Boudreau", "mel": "Mel Tanner", "una": "Una Falk", "none": "Unassigned"}


def test_the_work_of_a_team_of_every_type(hub, jobs):
    d = shown(hub, "bo", where="record.assignee.manager == me", columns=["title", "assignee", "reporter"], sort="assignee")
    assert [[d["value"](r, c["path"]) for c in d["columns"]] for r in d["rows"]] == [
        ["Prop the keel", "Alan Boudreau", "Mel Tanner"], ["Antifoul the hull", "Mel Tanner", "Mel Tanner"]]
    assert shown(hub, "bo", kind="count", where="record.assignee.location in ['pier', 'town']")["total"] == 2
    assert sum(shown(hub, "bo", kind="board", where="record.assignee == 'mel'")["counts"].values()) == 1


def test_a_list_is_filtered_by_them_and_a_boards_column_leads_to_it(hub, jobs):
    rt = hub.record_type("Job")
    lst = listing.parse(hub, M(hub, "una"), rt, {"f.assignee": "me", "f.reporter": "una"})
    assert not lst.problems and [r["what"] for r in hub.search_records(M(hub, "una"), "Job", match=lst.match)] == ["Splice the line"]
    d = shown(hub, "bo", type="Job", kind="board", group_by="paint", where="record.assignee == 'mel'", limit=1)
    assert d["list_of"](["none"]) == "/records/Job?f.paint=none&f.assignee=mel"
    page = App(hub, dev=True).page_records({"me": M(hub, "bo"), "query": {"f.assignee": "mel"}, "path": "/records/Job"}, "Job")
    assert "Antifoul the hull" in page and "Prop the keel" not in page and '<option value="reporter">Reporter</option>' in page


# ------------------------------------------------------------------------------------------------- who may ask what
def test_a_field_kept_from_a_reader_finds_them_nothing_and_is_no_field_to_them(hub, jobs):
    assert found(hub, "una", "type = Job AND assignee.salary > 5") == TEAM
    said = {}
    for name in ("salary", "nosuch"):
        for q in (f"type = Job AND assignee.{name} > 5", f"assignee.{name} > 5"):
            with pytest.raises(query.QueryError) as no:
                query.run(hub, M(hub, "bo"), q)
            said.setdefault(name, []).append(str(no.value).replace(name, "x"))
    assert said["salary"] == said["nosuch"]
    for w in ({"kind": "table"}, {"kind": "count"}, {"kind": "chart", "group_by": "stage"}, {"kind": "chart", "group_by": "holder.name"}):
        d = shown(hub, "bo", type="Job", where="record.assignee.salary > 5", **w)
        assert "needs access to books" in d["note"] and not d["rows"] and not d["total"]
    d = shown(hub, "bo", type="Job", columns=["what", "assignee.salary"], sort="assignee.salary")
    assert [c["path"] for c in d["columns"]] == ["what"] and not d["sort"]
    assert "needs access to books" in shown(hub, "bo", type="Job", kind="chart", group_by="assignee.salary")["note"]


def test_an_agent_that_may_not_read_of_the_members_finds_nobody_by_what_is_known_of_them(hub, jobs):
    assert found(hub, "yard-agent", "type = Job AND assignee = mel") == ["Antifoul the hull"]   # who has it, it may read
    for q in ("type = Job AND assignee.manager = bo", "assignee.manager = bo", "type = Job AND keeper.manager = bo"):
        with pytest.raises(query.QueryError, match="no field"):
            query.run(hub, M(hub, "yard-agent"), q)
    for w in ({"type": "Job"}, {"type": "Job", "kind": "chart", "group_by": "holder.name"}, {"type": "Record"}, {"type": "Record", "kind": "count"}):
        d = shown(hub, "yard-agent", where="record.assignee.manager == 'bo'", **w)
        assert "needs access to" in d["note"] and not d["total"] and not d["rows"]
    d = shown(hub, "yard-agent", columns=["title", "assignee"], sort="assignee", where="record.type == 'Job'")
    assert not d["note"] and len(d["rows"]) == 3
    assert not [i.put for i in query_help.suggest(hub, M(hub, "yard-agent"), "assignee.", 9).items]


def test_what_comes_next_at_the_cursor(hub, jobs):
    offered = lambda who, src: [i.put.strip() for i in query_help.suggest(hub, M(hub, who), src, len(src)).items]  # noqa: E731
    assert {"assignee", "reporter"} <= set(offered("bo", "")) and "assignee" in offered("bo", "type = Job AND ")
    for src in ("assignee.", "type = Job AND assignee.", "type = Job AND keeper."):
        got = offered("bo", src)
        assert any(x.endswith(".manager") for x in got) and not any("salary" in x for x in got) and any("salary" in x for x in offered("una", src))
    assert {"me", '"Mel Tanner"'} <= set(offered("bo", "assignee.manager = ")) and offered("bo", "assignee.location = ") == ["pier", "town"]


def test_a_picture_counts_by_person_everywhere_and_in_one_place(hub, jobs):
    for place in ("everywhere", hub.records.read("Job", jobs["Prop the keel"].partition("/")[2])["holder"]["reference"]):
        [got] = data_request.run(hub, M(hub, "bo"), data_request.parse([
            {"place": place, "query": "type = Job AND assignee.manager = me", "by": "assignee", "totals": "count"}]), None)
        assert got.problem is None and sorted(tuple(r.values()) for r in got.rows) == [("Alan Boudreau", 1), ("Mel Tanner", 1)]


# ------------------------------------------------------------------------------------------------- writing a view
@pytest.mark.parametrize("w, words", [
    ({"where": "record.assignee.maneger == me"}, "a member has no field 'maneger'"), ({"columns": ["what", "assignee.manager.name"]}, "one name follows the person here"),
    ({"kind": "board", "group_by": "assignee"}, 'say lanes = "assignee"'), ({"kind": "board", "group_by": "stage", "lanes": "assignee.manager"}, "not one a reference reaches"),
    ({"kind": "history", "days": 7, "where": "record.assignee == 'mel'"}, "versions don't say who had it"),
    ({"kind": "history", "days": 7, "group_by": "assignee"}, "versions don't say who had it"),
    ({"type": "Record", "where": "record.assignee.nosuch == 'x'"}, "a member has no field 'nosuch'"),
    ({"type": "Record", "where": "record.assignee.salary == 'x'"}, "compares words, a choice or a person"),
    ({"type": "Record", "columns": ["assignee.manager"]}, "has no column 'assignee.manager'")])
def test_a_view_that_cannot_be_worked_out_is_refused(hub, w, words):
    _, wrong = view_of(hub, {"type": "Job", **w})
    assert any(words in p for p in wrong) and len(wrong) == len(set(wrong)), wrong


def test_the_view_editor_offers_them_where_they_can_be_used(hub):
    job = next(t for t in App(hub, dev=True)._dashboard_catalog()["types"] if t["id"] == "Job")
    by = {f["name"]: f for f in job["fields"]}
    assert by["assignee"]["kept"] and by["assignee.manager"]["far"] and by["assignee.manager"]["label"] == "Assignee › Manager"
    assert by["keeper.location"]["choices"] == ["pier", "town"] and "assignee.buddies" not in by
    parts = viewmod.where_parts(viewmod.where_of({"rules": [{"path": "assignee.manager", "op": "==", "me": True}]}))
    assert parts["rules"] == [{"path": "assignee.manager", "op": "==", "me": True}]


def test_a_persons_page_leads_to_what_they_and_their_team_have(hub, jobs):
    page = lambda mid: App(hub, dev=True)._what_they_have(M(hub, "una"), hub.member(mid))  # noqa: E731
    assert "Every record they have" in page("mel") and "What their team has" not in page("mel") and page("yard-agent") == ""
    href = unescape(re.search(r'href="([^"]+)">What their team has', page("bo")).group(1))
    asked = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
    assert found(hub, "una", asked["q"][0]) == TEAM and asked["cols"] == ["assignee,updated"]


def test_a_team_board_is_drawn(hub, jobs):
    page = html(hub, "bo", shown(hub, "bo", kind="board", type="Job", group_by="stage", lanes="assignee", where="record.assignee.manager == me"))
    assert page.index("Alan Boudreau") < page.index("Mel Tanner") and "Prop the keel" in page and "Splice the line" not in page
