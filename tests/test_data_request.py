"""The data a picture is drawn from (``nova/data_request.py``): each kind of value and total, the place it is about, and above all what
a second person who may read less is given: neither shown nor counted, and told nothing of it."""
from decimal import Decimal

import pytest

from conftest import M, tree_org
from dmstree import doc, proposal_template, ref, space
from nova import data_request as dr
from nova import owners, query
from nova.web import viewport
from test_dms_revision import _released_then_revised
from yard_world import JOB, Yard, approved


@pytest.fixture
def yard(hub):
    return Yard(hub).fill()


def ask(world, who="amara", here=None, **request):
    hub = getattr(world, "hub", world)
    [got] = dr.run(hub, M(hub, who), dr.parse([request]), here if here is not None else getattr(world, "yard", None))
    return got


def given(world, who="amara", here=None, **request) -> list[tuple]:
    """The rows as tuples, of a request that has an answer."""
    got = ask(world, who, here, **request)
    assert got.problem is None, got.problem
    assert all(list(r) == [c.name for c in got.columns] for r in got.rows)
    return [tuple(r.values()) for r in got.rows]


def refused(world, who="amara", here=None, **request) -> str:
    got = ask(world, who, here, **request)
    assert got.problem and not got.rows and not got.columns and not got.notes, got
    return got.problem


def wrong(*requests) -> list[str]:
    with pytest.raises(dr.RequestError) as exc:
        dr.parse(list(requests))
    return exc.value.problems


# ------------------------------------------------------------------------------------------------- a row for each record
def test_each_kind_of_value_is_given_as_its_own_kind_and_a_code_in_words(yard):
    got = ask(yard, query="type = Job AND points >= 3 ORDER BY points", place=yard.open,
              columns="record, type, status, state as at, due, seen, points as size, cost, who, tags, urgent, helps")
    assert got.rows == [
        {"record": "Roof", "type": "Job", "status": "In hand", "at": "In hand", "due": "2026-01-10", "seen": "2026-01-10T09:30:00Z", "size": 3,
         "cost": Decimal("10.10"), "who": M(yard.hub, "sam")["name"], "tags": ["red", "blue"], "urgent": True, "helps": "Open site"},
        {"record": "Tiles", "type": "Job", "status": "Done", "at": "Done", "due": "2026-03-05", "seen": None, "size": 5,
         "cost": Decimal("20.20"), "who": M(yard.hub, "jo")["name"], "tags": [], "urgent": None, "helps": "Far site"}]
    assert [(c.name, c.label, c.kind, c.many, c.unit) for c in got.columns if c.name in ("at", "due", "seen", "size", "cost", "tags", "urgent")] == [
        ("at", "Status", "text", False, ""), ("due", "Due", "date", False, ""), ("seen", "Seen", "time", False, ""),
        ("size", "Points", "number", False, ""), ("cost", "Cost", "number", False, "CAD"), ("tags", "Tags", "text", True, ""),
        ("urgent", "Urgent", "yes or no", False, "")]
    assert [yard.hub.title(yard.hub.records.read(*r.split("/"))) for r in got.refs] == ["Roof", "Tiles"] and got.total == 2 and got.notes == []
    assert got.drawn()[0]["cost"] == 10.1 and type(got.drawn()[0]["cost"]) is float   # the code is given a plain number


def test_records_of_any_type_have_their_name_key_type_state_and_time(yard):
    got = ask(yard, columns="record, key, type, state, updated")
    assert len(got.rows) == 9 and got.total == 9   # two sites and seven jobs, and not the yard itself
    by = {r["record"]: r for r in got.rows}
    assert by["Open site"]["type"] == "Site" and by["Open site"]["state"] is None and by["Open site"]["key"].startswith("SIT-")
    assert by["Door"]["state"] == "To do" and by["Door"]["updated"] == yard.hub.records.read(*_ref(got, "Door").split("/"))["meta"]["lastUpdated"]


def _ref(got, name):
    return next(r for r, row in zip(got.refs, got.rows) if row["record"] == name)


# ------------------------------------------------------------------------------------------------- a row for each group
def test_totals_are_exact_and_in_the_order_of_what_they_are_by(yard):
    asked = {"query": "type = Job", "place": yard.open}
    assert given(yard, **asked, by="status", totals="count, sum(points) as size, avg(points) as mean, min(due) as first, max(cost) as top") == [
        ("To do", 3, 3.5, 1.75, "2026-03-20", Decimal("30.30")), ("In hand", 1, 3, 3.0, "2026-01-10", Decimal("10.10")),
        ("Done", 1, 5, 5.0, "2026-03-05", Decimal("20.20"))]
    assert given(yard, **asked, totals="sum(cost)") == [(Decimal("60.60"),)]   # 0.1 + 0.2 + 0.3, exactly
    assert given(yard, **asked, by="who") == [(M(yard.hub, "jo")["name"], 1), (M(yard.hub, "sam")["name"], 2), (None, 2)]
    assert given(yard, **asked, by="who, status", totals="count") == [
        (M(yard.hub, "jo")["name"], "Done", 1), (M(yard.hub, "sam")["name"], "To do", 1), (M(yard.hub, "sam")["name"], "In hand", 1), (None, "To do", 2)]
    assert given(yard, place=yard.open, query="type = Job AND points > 1000", totals="count, sum(cost) as c, max(due) as d") == [(0, Decimal("0.00"), None)]
    yard.job("Mast", yard.open, points=12)
    assert given(yard, **asked, by="points") == [(1, 1), (2.5, 1), (3, 1), (5, 1), (12, 1), (None, 1)]   # by value, not by its letters


def test_a_date_is_grouped_by_a_period_and_given_as_its_first_day(yard):
    asked = {"query": "type = Job", "place": yard.open}
    assert given(yard, **asked, by="due:month") == [("2026-01-01", 1), ("2026-03-01", 2), ("2026-04-01", 1), (None, 1)]
    assert given(yard, **asked, by="due:quarter") == [("2026-01-01", 3), ("2026-04-01", 1), (None, 1)]
    assert given(yard, **asked, by="due:year") == [("2026-01-01", 4), (None, 1)]
    assert given(yard, **asked, by="due:week")[:2] == [("2026-01-05", 1), ("2026-03-02", 1)]   # a Monday
    assert given(yard, **asked, by="due:day")[0] == ("2026-01-10", 1)
    [column, _] = ask(yard, **asked, by="due:month as month").columns
    assert (column.name, column.kind, column.period) == ("month", "date", "month")


def test_groups_across_types_and_through_one_reference(yard):
    assert given(yard, by="type") == [("Job", 7), ("Site", 2)]
    assert given(yard, by="state") == [("Active", 2), ("Done", 1), ("In hand", 1), ("To do", 5)]   # (the sites: Nova's plain workflow)
    assert given(yard, query="type = Job", by="helps.name as site") == [("Far site", 1), ("Open site", 1), ("Shut site", 1), (None, 4)]
    approved(yard.hub, JOB.replace('label = "Job"', 'label = "Yard job"'))
    assert given(yard, by="type") == [("Site", 2), ("Yard job", 7)]   # by the word people read, not its id


# ------------------------------------------------------------------------------------------------- the place
def test_a_place_is_all_that_is_kept_under_it_at_any_depth(yard):
    jobs = {"query": "type = Job ORDER BY title", "columns": "record"}
    assert given(yard, **jobs) == [("Door",), ("Gutter",), ("Lock",), ("Roof",), ("Safe",), ("Sign",), ("Tiles",)]   # here: its yard
    assert given(yard, **jobs, here=yard.other) == [("Fence",)]
    assert given(yard, **jobs, place=yard.hub.key_of(yard.open)) == [("Door",), ("Gutter",), ("Roof",), ("Sign",), ("Tiles",)]
    assert ("Fence",) in given(yard, **jobs, place="everywhere") and len(given(yard, **jobs, place="everywhere")) == 8
    assert given(yard, query="type = Job", totals="count", here=yard.other) == [(1,)]


def test_several_requests_about_one_place_walk_it_once(yard, monkeypatch):
    walks, real = [], query.below
    monkeypatch.setattr(query, "below", lambda hub, member, ref, *a, **k: walks.append(ref) or real(hub, member, ref, *a, **k))
    got = dr.run(yard.hub, M(yard.hub, "amara"), dr.parse([
        {"name": "jobs", "query": "type = Job", "columns": "record"}, {"name": "load", "query": "type = Job", "by": "who"},
        {"name": "all", "place": "everywhere", "totals": "count"}]), yard.yard)
    assert [a.request.name for a in got] == ["jobs", "load", "all"] and not [a.problem for a in got if a.problem]
    assert walks == [yard.yard]


def test_a_record_put_aside_is_left_out_unless_it_is_asked_for_by_its_state(yard):
    yard.job("Old gate", yard.open, "dropped")
    asked = {"place": yard.open, "totals": "count"}
    assert given(yard, **asked, query="type = Job") == [(5,)]
    assert given(yard, **asked, query="type = Job AND status = dropped") == [(1,)]
    yard.hub.delete_record(M(yard.hub, "amara"), yard.job("Twice", yard.open), "Made twice")
    assert given(yard, **asked, query="type = Job") == [(5,)]


# ------------------------------------------------------------------------------------------------- a second person, who may read less
def test_a_private_place_s_records_are_neither_shown_nor_counted(yard):
    """The shut site is under the yard both look at. To Liam nothing of it is there, in a row, a total or a cap's words."""
    for place in ("here", "everywhere"):
        asked = {"query": "type = Job", "place": place}
        more = {"here": 0, "everywhere": 1}[place]
        assert len(given(yard, **asked, columns="record")) == 7 + more
        got = ask(yard, "liam", **asked, columns="record, points")
        assert {r["record"] for r in got.rows}.isdisjoint({"Safe", "Lock"}) and got.total == len(got.rows) == 5 + more and got.notes == []
        assert given(yard, "liam", **asked, totals="count, max(points) as most") == [(5 + more, 7 if more else 5)]
        assert sum(n for _, n in given(yard, "liam", **asked, by="status")) == 5 + more
    assert given(yard, "liam", by="type") == [("Job", 5), ("Site", 1)]
    found = [query.below(yard.hub, M(yard.hub, who), yard.yard) for who in ("amara", "liam")]
    assert [(yard.shut in refs, len({r.partition("/")[2] for r in refs})) for refs in found] == [(True, 10), (False, 7)]   # nor in how many places it has


def test_a_record_a_reference_names_that_the_reader_may_not_open_is_not_named(yard):
    """Two shut sites are one group to who may open neither, with no name, key or address."""
    cellar = yard.make("Site", name="Cellar", owned_by={"reference": yard.yard}, people=["amara"], private=True)
    yard.job("Lamp", yard.open, helps={"reference": cellar}, points=4)
    asked = {"query": "type = Job AND helps is not empty", "place": yard.open}
    assert given(yard, **asked, by="helps", totals="count, sum(points) as p") == [
        ("Cellar", 1, 4), ("Far site", 1, 5), ("Open site", 1, 3), ("Shut site", 1, 2.5)]
    assert given(yard, "liam", **asked, by="helps", totals="count, sum(points) as p") == [
        ("A record you may not read", 2, 6.5), ("Far site", 1, 5), ("Open site", 1, 3)]
    assert given(yard, "liam", query=asked["query"] + " ORDER BY title", place=yard.open, columns="record, helps") == [
        ("Gutter", None), ("Lamp", None), ("Roof", "Open site"), ("Tiles", "Far site")]   # (a limit keeps the two sites from Liam: a field without one)
    assert given(yard, "liam", **asked, by="helps.name as site") == [("Far site", 1), ("Open site", 1), (None, 2)]


@pytest.mark.parametrize("request_", [
    {"query": "type = Job AND FIELD > 1", "columns": "record"}, {"query": "type = Job ORDER BY FIELD", "columns": "record"},
    {"query": "type = Job", "columns": "record, FIELD"}, {"query": "type = Job", "by": "FIELD"}, {"query": "type = Job", "by": "FIELD:month as m"},
    {"query": "type = Job", "totals": "sum(FIELD)"}, {"query": "type = Job", "totals": "max(FIELD)"}])
def test_a_field_the_reader_may_not_read_is_answered_as_one_that_is_not_there(yard, request_):
    """Jo may not read a cost: the picture does not run, in the words it has for a field nobody made."""
    def of(field):
        return {k: v.replace("FIELD", field) for k, v in request_.items()}
    hidden, missing = refused(yard, "jo", **of("cost")), refused(yard, "jo", **of("cask"))
    assert hidden == missing.replace("cask", "cost") and "no field `cost` on Job" in hidden
    amara = ask(yard, **of("cost")).problem
    assert amara is None or "no field" not in amara
    with pytest.raises(dr.RequestError) as exc:   # and the same is said of its columns before it is run
        dr.shape(yard.hub, M(yard.hub, "jo"), dr.parse([of("cost")])[0])
    assert exc.value.problems == [hidden]


def test_a_place_the_reader_may_not_open_is_answered_as_one_that_is_gone_and_is_not_named(yard):
    asked = {"query": "type = Job", "totals": "count"}
    assert given(yard, **asked, place=yard.shut) == [(2,)]
    said = refused(yard, "liam", **asked, place=yard.shut)
    assert said == "the place it is about is not there, or is not one you may open"
    assert refused(yard, "liam", **asked, place="Site/nowhere") == refused(yard, "liam", **asked, place=yard.hub.key_of(yard.shut)) == said
    assert refused(yard, "liam", **asked, here=yard.shut) == refused(yard, **asked, here="") == said


def test_a_type_the_reader_may_not_read_is_answered_as_one_that_is_not_there(yard):
    approved(yard.hub, 'id = "Ledger"\nlabel = "Ledger"\nscheme = "workshop-service"\n[[field]]\nname = "title"\nrequired = true\n')
    yard.make("Ledger", title="Petty cash")
    assert given(yard, query="type = Ledger", place="everywhere", columns="title") == [("Petty cash",)]
    assert refused(yard, "jo", query="type = Ledger", place="everywhere", columns="title").replace("Ledger", "Lodger") == \
        refused(yard, "jo", query="type = Lodger", place="everywhere", columns="title")
    assert "Ledger" not in str(given(yard, "jo", place="everywhere", by="type"))


def test_what_a_template_holds_is_not_counted(hub):
    tree_org(hub)
    where = space(hub, "Bids")
    held = proposal_template(hub, where=where)
    doc(hub, "sam", "Cover letter for Bid 7", where, keeper="sam")
    asked = {"query": "type = Document", "here": ref(where)}
    assert given(hub, "sam", **asked, columns="record") == [("Cover letter for Bid 7",)]
    assert given(hub, "sam", **asked, totals="count") == [(1,)]
    everywhere = [name for name, in given(hub, "sam", **asked, place="everywhere", columns="record")]
    assert "Cover letter for Bid 7" in everywhere and not {"Cover letter", "Technical volume", "Annex A", "Cost volume", "Notes"} & set(everywhere)
    assert given(hub, "sam", **asked, place="everywhere", totals="count") == [(len(everywhere),)]
    # who writes that it is about the template asks for what it holds, as in a search
    assert given(hub, "sam", place="everywhere", query=f'type = Document AND under "{held["template"]}"', totals="count") == [(5,)]


def test_a_record_being_revised_is_given_and_counted_in_the_version_its_reader_has(hub):
    """Sam writes the draft; Liam is given the title in force, and both are told the state it is in force in, in a row and in a group."""
    tree_org(hub)
    d, *_ = _released_then_revised(hub)
    hub.update_record(M(hub, "sam"), d, {"title": "Zebra gloves"})
    asked = {"query": "type = Document", "place": "everywhere"}
    mine, theirs = (next(r for r, at in zip(got.rows, got.refs) if at == d)
                    for got in (ask(hub, who, **asked, columns="title, status, state as at") for who in ("sam", "liam")))
    assert mine["title"] == "Zebra gloves" and theirs["title"] == "Sharps"
    for who, row in (("sam", mine), ("liam", theirs)):
        groups = dict(given(hub, who, query='type = Document AND status = released', place="everywhere", by="status"))
        assert row["status"] == row["at"] and row["status"] in groups, who


def test_what_a_picture_lists_is_noted_as_shown_to_its_reader(hub, monkeypatch):
    y = Yard(hub).fill()
    noted = []
    monkeypatch.setattr(hub, "note_list", lambda member, recs, **k: noted.append((member["id"], sorted(hub.title(r) for r in recs), k["how"])))
    ask(y, "liam", query="type = Job AND points > 4", columns="record, helps")
    ask(y, "liam", query="type = Job AND points > 4", by="helps")
    assert noted == [("liam", ["Far site", "Tiles"], "picture"), ("liam", ["Far site"], "picture")]


# ------------------------------------------------------------------------------------------------- the caps, said
def test_each_cap_is_said(yard, monkeypatch):
    monkeypatch.setattr(dr, "MAX_ROWS", 3)
    got = ask(yard, "liam", query="type = Job ORDER BY title", columns="record")
    assert [r["record"] for r in got.rows] == ["Door", "Gutter", "Roof"] and got.total == 5
    assert got.notes == ["Only the first 3 records are here, of 5."]   # of those Liam may read, not of seven
    assert ask(yard, "liam", query="type = Job AND points > 2", columns="record").notes == []   # three, and no more
    monkeypatch.setattr(dr.vq, "MAX_GROUPS", 2)
    got = ask(yard, "liam", query="type = Job", by="points")
    assert len(got.rows) == 2 and got.notes == ["Only the first 2 groups are here."] and got.total is None
    monkeypatch.setattr(owners, "MAX_PLACES", 9)   # the yard, its two sites and seven jobs, each of which may hold others
    assert refused(yard, query="type = Job", totals="count") == "the place it is about has more than 9 places below it: choose one further down"
    assert given(yard, "liam", query="type = Job", totals="count") == [(5,)]   # told nothing of what is closed to them


def test_a_request_that_takes_too_long_is_stopped_and_the_others_are_answered(yard, monkeypatch):
    def slow(*_a, **_k):
        raise query.TooCostly(2000)
    monkeypatch.setattr(yard.hub, "group_records", slow)
    slow_one, other = dr.run(yard.hub, M(yard.hub, "amara"), dr.parse([
        {"name": "a", "query": "type = Job", "by": "status"}, {"name": "b", "query": "type = Job", "columns": "record"}]), yard.yard)
    assert slow_one.problem.startswith("it took longer than 2 seconds, so it was stopped") and not slow_one.rows
    assert other.problem is None and len(other.rows) == 7
    monkeypatch.setattr(yard.hub, "count_records", slow)
    monkeypatch.setattr(dr, "MAX_ROWS", 3)
    got = ask(yard, query="type = Job", columns="record")
    assert got.total is None and got.notes == ["Only the first 3 records are here, of more that were not counted."]


def test_all_the_requests_of_a_picture_fit_the_frame():
    assert dr.MAX_REQUESTS * max(dr.MAX_ROWS, dr.vq.MAX_GROUPS) <= viewport.MAX_ROWS


# ------------------------------------------------------------------------------------------------- what may be asked
def test_the_columns_of_an_answer_are_said_without_reading_a_record(yard, monkeypatch):
    monkeypatch.setattr(yard.hub, "search_records", None)
    monkeypatch.setattr(yard.hub, "group_records", None)
    rows, groups = dr.parse([{"name": "a", "query": "type = Job", "columns": "title, cost as money"},
                             {"name": "b", "query": "type = Job", "by": "due:week as week", "totals": "sum(cost) as money"}])
    me = M(yard.hub, "amara")
    assert [(c.name, c.label, c.kind) for c in dr.shape(yard.hub, me, rows)] == [("title", "Title", "text"), ("money", "Cost", "number")]
    assert [(c.name, c.label, c.unit) for c in dr.shape(yard.hub, me, groups)] == [("week", "Due", ""), ("money", "Total of cost", "CAD")]


@pytest.mark.parametrize("request_,said", [
    ({"query": "type = Job", "columns": "notes"}, "`notes` on Job holds writing"),
    ({"query": "type = Job", "columns": "helps.name"}, "`helps.name` follows a reference: a column is a field of the record itself"),
    ({"query": "type = Job", "by": "tags"}, "`tags` holds more than one value in a record"),
    ({"query": "type = Job", "by": "title:month as m"}, "`title` is not a date"),
    ({"query": "type = Job", "by": "key"}, "`key` is another in each record"),
    ({"query": "type = Job", "by": "record"}, "`record` is another in each record"),
    ({"query": "type = Job", "totals": "sum(title)"}, "sum is of a number, and `title` is not one"),
    ({"query": "type = Job", "totals": "sum(due)"}, "sum is of a number, and `due` is not one"),
    ({"query": "type = UserGroup", "by": "state"}, "no type here has a state"),
    ({"columns": "seen"}, "`seen` is a field of a type: start with type = <Type>"),
    ({"query": "type = Job AND due > soon", "columns": "record"}, "the query, at character")])
def test_a_request_that_cannot_be_answered_says_why(yard, request_, said):
    assert refused(yard, **request_).startswith(said)


@pytest.mark.parametrize("request_,said", [
    ({}, "the request: say its columns, or its totals"),
    ({"columns": "title", "totals": "count"}, "the request: it has columns (a row for each record), or by and totals (a row for each group), not both"),
    ({"columns": "due, points as due"}, "the request: two columns are called 'due': name one of them (points as size)"),
    ({"columns": "title as 2nd"}, "the request: '2nd': a column's name is letters, digits and _, from a letter: give it one (… as size)"),
    ({"columns": "$where"}, "the request: '$where' is not a field's name"),
    ({"totals": "median(points)"}, "the request: 'median(points)' is no total: write count, or sum, avg, min or max of a field (sum(points))"),
    ({"by": "due:decade as d"}, "the request: 'due:decade': a date is by day, week, month, quarter, year"),
    ({"by": "a, b, c, d"}, "the request: by holds at most 3"),
    ({"columns": "title", "place": "Open site"}, "the request: its place is here, everywhere, or a record by its key or its address"),
    ({"columns": "title", "name": "my jobs"}, "the request: its name is letters, digits and _, from a letter ('my jobs')"),
    ({"columns": "title", "filter": "x"}, "the request: a request says name, place, query, columns, by, totals, not filter"),
    ({"by": "status", "query": "type = Job ORDER BY due"}, "the request: totals are in the order of what they are by, so its query has no ORDER BY"),
    ({"columns": "title", "query": "type = "}, "the request: the query, at character 7: a value is missing after =")])
def test_a_request_that_is_not_one_is_refused_in_words(request_, said):
    [problem] = wrong(request_)
    assert problem.startswith(said)


def test_a_picture_has_one_request_to_five_each_with_its_own_name():
    one = {"columns": "title"}
    assert [r.name for r in dr.parse([one])] == ["data"] and [r.name for r in dr.parse([one, one])] == ["data1", "data2"]
    assert wrong() == ["say one request or more"] == wrong("type = Job")
    assert wrong(*[one] * 6) == ["a picture has at most 5 requests"]
    assert wrong(one | {"name": "a"}, one | {"name": "a"}) == ["request 2: another request is called 'a'"]
    assert dr.parse([{"columns": ["title", "due as end"], "place": "HERE"}]) == dr.parse([{"name": "data", "columns": "title, due as end"}])
