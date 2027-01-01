"""``record is open`` and ``record is finished`` in a view's condition (issue #602): whether the work on a record is finished, by the
marks of its own type and workflow, for a list, a number and records of any type alike. Everything is invented."""
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from conftest import M
from nova import data_request, expr, query, views as viewmod
from nova.finished import Finished
from nova.web.server import App, make_handler
from test_carried_workflow import BY_HAND, lend, lending  # noqa: F401 - lending is a fixture
from test_check_together import FLOW, in_force
from test_dms_revision import _released_then_revised, doc, dms, pdf, ref, space  # noqa: F401 - dms is a fixture
from test_where_a_record_is import open_item, to_the_check, yard as job_yard  # noqa: F401 - a fixture
from test_web import call, token
from yardspace import CHORE, basins, names, shown, view_of


@pytest.fixture
def yard(monkeypatch, tmp_path):
    hub, ids = basins(monkeypatch, tmp_path)
    una = hub.member("una")
    # a chore that is done may be opened again, so its type says that done is finished
    marked = json.dumps({**CHORE, "lifecycle": {**CHORE["lifecycle"], "terminal": ["done"]}})
    hub.approve(hub.member("finn"), "type", "Chore", hub.propose("type", una, marked, "done is finished")["version"])
    hub.move_record(una, ids["Paint the bollards"], "done")
    hub.move_record(una, ids["Bent cleat"], "closed", {"cause": "A barge"})
    return hub, ids


def in_the_database(hub, member, tid) -> dict:
    """The answer for each record of a type, worked out by the database as a number's condition is."""
    rt = hub.record_type(tid)
    e = Finished(hub, member, [tid]).expression(lambda v, rt, path: v)
    return {r["_id"]: r["said"] for r in hub.db.records.aggregate([{"$match": {"type": rt.id}}, {"$project": {"said": e}}])}


def by_a_query(hub, member, tid) -> dict:
    """The answer for each record of a type as an advanced search has it, which a picture's data has too."""
    found = lambda src: {f"{tid}/{r['id']}" for r in query.run(hub, member, f"type = {tid} AND {src}", limit=100).rows}  # noqa: E731
    done, still = found("finished"), found("NOT finished")
    [got] = data_request.run(hub, member, data_request.parse([{"place": "everywhere", "query": f"type = {tid}", "columns": "finished"}]), None)
    assert dict(zip(got.refs, (r["finished"] for r in got.rows))) == {**dict.fromkeys(done, True), **dict.fromkeys(still, False)}
    return {**dict.fromkeys(done, "finished"), **dict.fromkeys(still, "open")}


# ------------------------------------------------------------------------------------------------- the same records, however asked
def test_records_of_types_with_other_states_are_open_and_finished_alike(yard):
    hub, _ = yard
    open_, done = {"Sweep the slip", "Prop the hull", "Settle the scrape"}, {"Paint the bollards", "Bent cleat"}
    kept = " and record.type in ['Chore', 'Fault', 'Claim', 'YardNote', 'Locker']"
    assert set(names(shown(hub, "una", where="record is open" + kept))) == open_
    assert set(names(shown(hub, "una", where="record is finished" + kept))) == done       # a note goes nowhere: it is neither
    assert shown(hub, "una", kind="count", where="record is open" + kept)["total"] == 3
    assert "Tide table" in names(shown(hub, "una", where="not record is open and not record is finished"))
    # a list of one type reads its rows, a number and a chart are worked out in the database: the same records
    for said, chores, faults in (("open", {"Sweep the slip", "Prop the hull"}, set()), ("finished", {"Paint the bollards"}, {"Bent cleat"})):
        for t, want in (("Chore", chores), ("Fault", faults)):
            where = {"type": t, "where": f"record is {said}"}
            assert set(names(shown(hub, "una", columns=["name"], **where))) == want
            assert shown(hub, "una", kind="chart", group_by="owned_by", **where)["total"] == len(want)
    # opened again, it is open again
    hub.move_record(hub.member("una"), _["Paint the bollards"], "doing", comment="The paint ran")
    assert "Paint the bollards" in names(shown(hub, "una", where="record is open"))


def test_a_chip_of_a_board_asks_it(yard):
    hub, _ = yard
    v, wrong = view_of(hub, {"kind": "board", "type": "Chore", "group_by": "status", "quick": [{"label": "Still open", "where": "record is open"}]})
    assert not wrong
    me = hub.member("una")
    assert viewmod.compute(hub, me, v, None, {1: [0]})[0]["counts"] == {"todo": 2}


# ------------------------------------------------------------------------------------ what the status alone does not say
def test_a_record_at_an_outcome_its_status_has_no_value_for_is_finished_by_the_outcome(job_yard):  # noqa: F811
    hub, job = job_yard
    una = M(hub, "una")
    said = lambda: (Finished(hub, una, ["Job"]).of(hub.records.read(*job.split("/"))), in_the_database(hub, una, "Job")[job])  # noqa: E731
    to_the_check(hub, job)
    assert said() == ("open", "open")
    hub.engine.decide(M(hub, "bo"), open_item(hub, job)["id"], "passed", "")
    assert hub.records.read(*job.split("/"))["stage"] == "working" and said() == ("finished", "finished")
    assert by_a_query(hub, una, "Job")[job] == "finished"


GIVEN = {**FLOW, "id": "give-away", "title": "Give it away", "state": [FLOW["state"][0], {"id": "lent", "label": "Given", "terminal": True}],
         "edge": [{"id": "given", "from": "asked", "to": "lent"}]}


def test_a_record_is_asked_by_the_workflow_it_carries_and_the_version_it_is_on(lending):  # noqa: F811
    """Two loans in one state: by the workflow the old one was made with it is still to come back, by the type's workflow of now it is
    the end. A third began on a version of that which went on from there."""
    hub, me = lending, M(lending, "amara")
    old = lend(hub, "ladder")
    goes_on = {**GIVEN, "state": [*FLOW["state"][:2], {"id": "back", "label": "Thanked for", "terminal": True}],
               "edge": [*GIVEN["edge"], {"id": "thanked", "from": "lent", "to": "back"}]}
    in_force(hub, ("workflow", goes_on), ("type", {**BY_HAND, "workflow": "give-away", "lifecycle": {**BY_HAND["lifecycle"], "terminal": ["back"]}}))
    begun = lend(hub, "drill")
    in_force(hub, ("workflow", GIVEN))
    new = lend(hub, "level")
    hub.db.records.update({"_id": {"$in": [old, begun, new]}}, {"$set": {"data.status": "lent"}}, many=True)
    recs = {r: hub.records.read(*r.split("/")) for r in (old, begun, new)}
    want = {old: "open", begun: "open", new: "finished"}
    assert hub.finished(recs.values()) == {new}
    asks = Finished(hub, me, ["EquipmentLoan"])
    assert {r: asks.of(rec) for r, rec in recs.items()} == in_the_database(hub, me, "EquipmentLoan") == want == by_a_query(hub, me, "EquipmentLoan")


def test_a_reader_who_is_not_shown_the_draft_is_told_the_version_in_force_is_finished(dms):  # noqa: F811
    h = dms
    d, *_ = _released_then_revised(h)
    listed = lambda who, said, **w: shown(h, who, type="Document", where=f"record is {said}", **{"columns": ["title"], **w})  # noqa: E731
    for who, says in (("sam", "open"), ("liam", "finished")):
        other = {"open": "finished", "finished": "open"}[says]
        assert d in {f"Document/{r['id']}" for r in listed(who, says)["rows"]} and d not in {f"Document/{r['id']}" for r in listed(who, other)["rows"]}
        assert in_the_database(h, M(h, who), "Document")[d] == by_a_query(h, M(h, who), "Document")[d] == says
        found = shown(h, who, where=f"record is {says} and record.type == 'Document'")
        assert d in {f"Document/{r['id']}" for r in found["rows"]}


# ------------------------------------------------------------------------------------------------------ the words of it
def test_it_is_said_in_words_and_picked_like_a_field():
    where = "record is open and record.due <= today"
    rules = viewmod.where_parts(where)["rules"]
    assert rules == [{"path": "$work", "op": "==", "value": "open"}, {"path": "due", "op": "<=", "today": ""}]
    assert viewmod.where_of({"rules": rules}) == where
    assert viewmod.where_parts("not record is finished") is None            # as text: no picker says it
    assert expr.words("record is finished") == "the work on it is finished"
    assert expr.words("not record is finished") == "the work on it is not finished"
    for bad in ({"path": "$work", "op": "!=", "value": "open"}, {"path": "$work", "op": "==", "value": "stuck"}):
        with pytest.raises(viewmod.DefinitionError):
            viewmod.where_of({"rules": [bad]})


@pytest.mark.parametrize("src", ["record is stuck", "record is", "record.status is open", "today is open"])
def test_nothing_else_is_said_with_is(src):
    with pytest.raises(expr.ExprError):
        expr.check(src, reader=True, places=True)


def test_a_check_or_a_workflow_never_asks_it():
    with pytest.raises(expr.ExprError, match="asked by a view"):
        expr.check("input.urgent == true or not record is open")
    with pytest.raises(expr.ExprError, match="asked by a view"):   # and a reader that was not given it does not guess
        expr.holds("record is open", {"record": {"status": "open"}})


@pytest.mark.parametrize("widget, words", [
    ({"type": "YardNote", "where": "record is open"}, "a Yard note goes through no states"),
    ({"type": "YardNote", "kind": "board", "group_by": "owned_by", "quick": [{"label": "Open", "where": "record is open"}]}, "goes through no states"),
    ({"source": "items", "type": None, "where": "row is open"}, expr.NO_WORK),
    ({"kind": "history", "type": "Chore", "days": 7, "where": "record is open"}, expr.NO_WORK),
    ({"type": "Chore", "columns": ["name"], "sections": {"field": "owned_by", "where": "record is open"}}, expr.NO_WORK)])
def test_where_it_cannot_be_asked_is_refused_in_words(yard, widget, words):
    hub, _ = yard
    wrong = view_of(hub, widget)[1]
    assert [p for p in wrong if words in p], wrong


def test_the_view_is_accepted_and_its_editor_offers_the_condition(yard):
    from nova.web.server import App
    hub, _ = yard
    doc = {"id": "still-open", "title": "Still open", "widget": [{"kind": "table", "type": "Record", "where": "record is open"},
                                                                 {"kind": "count", "type": "Chore", "where": "record is open"}]}
    hub.save_view(hub.member("una"), json.dumps(doc), "what is left")
    offers = {t["id"]: t["work"] for t in App(hub, dev=False)._dashboard_catalog()["types"]}
    assert offers["Record"] == offers["Chore"] and offers["Chore"]["choices"] == ["open", "finished", "in force"] and offers["YardNote"] is None


# ------------------------------------------------------------------------------------------------------ in force
def found_in_force(hub, who: str, tid: str = "Document") -> set:
    """The records of ``tid`` in force, asked every way, which agree."""
    me = M(hub, who)
    listed = {f"{tid}/{r['id']}" for r in shown(hub, who, type=tid, columns=["title"], where="record is in force")["rows"]}
    across = {f"{tid}/{r['id']}" for r in shown(hub, who, where=f"record is in force and record.type == '{tid}'")["rows"]}
    searched = {f"{tid}/{r['id']}" for r in query.run(hub, me, f"type = {tid} AND in_force", limit=100).rows}
    asked = Finished(hub, me, [tid])
    one_by_one = {f"{tid}/{r['id']}" for r in hub.search_records(me, tid, limit=None) if asked.in_force(r)}
    assert listed == across == searched == one_by_one
    assert shown(hub, who, kind="count", type=tid, where="record is in force")["total"] == len(listed)
    return listed


def test_what_is_in_force_is_asked_of_any_state_so_marked_and_of_a_revision_beside_it(dms):  # noqa: F811
    h = dms
    d, *_ = _released_then_revised(h)
    draft = ref(doc(h, "sam", "Not yet", space(h, "Drafts"), ("n.pdf", pdf("not yet")), keeper="sam"))
    for who in ("sam", "liam"):   # who writes the draft, and who is shown the released one only
        got = found_in_force(h, who)
        assert d in got and draft not in got, who
        assert draft not in {f"Document/{r['id']}" for r in shown(h, who, where="record is in force")["rows"]}
    assert expr.words("record is in force") == "it is in force"
    rules = viewmod.where_parts("record is in force")["rules"]
    assert viewmod.where_of({"rules": rules}) == "record is in force"


# ------------------------------------------------------------------------------------------------ a board's column for each mark
MARKS = [{"label": "Done with", "mark": "finished"}, {"mark": "open"}]


def columns_of(hub, who: str, widget: dict) -> dict:
    """``{column: the names on it}`` of a board as its page is worked out, every card in one column."""
    v, wrong = view_of(hub, widget)
    assert not wrong, wrong
    [d] = viewmod.compute(hub, hub.member(who), v, None)
    return {c["label"] or c["states"][0]: sorted(hub.title(r) for r in c["rows"])
            for c in viewmod.board_columns(d.get("board_columns") or [], d["groups"], d["counts"], d.get("reach"))}


@pytest.mark.parametrize("widget", [{"kind": "board", "type": "Record", "where": "record.type in ['Chore', 'Fault', 'Claim']", "column": MARKS},
                                    {"kind": "board", "type": "Chore", "group_by": "status", "column": MARKS}], ids=["any type", "one type"])
def test_a_board_has_a_column_for_each_mark_whatever_the_states_are_called(yard, widget):
    hub, _ = yard
    got = columns_of(hub, "una", widget)
    done = {"Paint the bollards", "Bent cleat"} if widget["type"] == "Record" else {"Paint the bollards"}
    open_ = {"Sweep the slip", "Prop the hull", "Settle the scrape"} if widget["type"] == "Record" else {"Sweep the slip", "Prop the hull"}
    assert got == {"Done with": sorted(done), "Open": sorted(open_)}


@pytest.mark.parametrize("column, words", [
    ({"mark": "stuck"}, "mark is one of open, finished, in force"),
    ({"mark": "open", "states": ["todo"]}, "in place of states"),
])
def test_a_column_s_mark_is_checked(yard, column, words):
    hub, _ = yard
    wrong = view_of(hub, {"kind": "board", "type": "Chore", "group_by": "status", "column": [column]})[1]
    assert [p for p in wrong if words in p], wrong


def test_a_board_of_any_type_takes_no_column_of_states(yard):
    hub, _ = yard
    wrong = view_of(hub, {"kind": "board", "type": "Record", "column": [{"states": ["todo"]}]})[1]
    assert [p for p in wrong if "reads the fields of one type" in p], wrong


def test_the_page_of_a_board_of_any_type_shows_its_columns_of_marks(yard):
    hub, _ = yard
    doc = {"id": "by-mark", "title": "By mark", "widget": [{"kind": "board", "type": "Record", "column": MARKS}]}
    hub.save_view(hub.member("una"), json.dumps(doc), "what is done")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        code, page = call(f"http://127.0.0.1:{httpd.server_port}", "GET", "/views/by-mark", token(hub, "una"))
    finally:
        httpd.shutdown()
        httpd.server_close()
    board = page.split("class='board'", 1)[1]
    assert code == 200 and "Done with" in board and "In progress" not in board
