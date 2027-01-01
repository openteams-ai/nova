"""``own/facts-agent``: what agents are given of the bid workbook, as an organization's own action (``"agent_reads"``), held to the module's
``AGENT_READS``: the module's own tests of it, run with the module's rule taken out and the action in force in its place."""
import pytest

from nova import actions, agent_reads, filetext, remarks
from test_sbir import AGENT, firm, quiet  # noqa: F401 - firm: the fixture
from test_sbir_facts_search import (  # noqa: F401 - the module's tests, and what they use
    RECORD, alone, book, tables_of,
    test_a_person_told_what_an_agent_read_is_told_the_file_s_name_though_only_the_agent_s_part_was_indexed,
    test_a_step_s_search_read_and_list_give_the_analyst_none_of_the_rows_and_the_rest_of_the_workbook,
    test_a_workbook_that_cannot_be_read_as_tables_is_not_shown_to_an_agent_and_a_person_reads_it,
    test_an_agent_asked_about_the_workbook_in_a_comment_finds_reads_and_is_given_none_of_the_rows,
    test_an_agent_s_own_search_leaves_the_rows_out_and_a_person_s_finds_and_reads_the_whole_workbook,
    test_nothing_an_agent_is_told_differs_from_a_workbook_that_never_had_the_rows,
    test_the_workbook_itself_is_a_person_s_to_open_and_no_agent_s,
)
from test_sbir_fill_shown_own import answered
from test_sbir_rw_fill import CAP_HEAD, CAP_ROWS, FACTS_TITLE, PAST_HEAD, PAST_ROWS, facts_workbook, given
from test_sbir_setup_own import OWN, own_action
from test_sbir_submission import accepted_defined


@pytest.fixture(autouse=True)
def in_its_place(firm, monkeypatch):  # noqa: F811
    monkeypatch.delitem(firm.pack.agent_reads, "sbir.bid-workbook")
    own_action(firm, "facts-agent")
    assert agent_reads.own_rules(firm)


def answer(data, record=RECORD, title=FACTS_TITLE):
    """What the action's code answers of a workbook, as ``nova/agent_reads.py`` runs it."""
    code = (OWN / "facts-agent.py").read_text(encoding="utf-8")
    sheets = [{"name": n, "rows": [[i, cells] for i, cells in rows]} for n, rows in filetext.numbered_sheets(data)]
    got = actions.run_sandboxed(code, {"record": {"fields": {"title": record["title"]}}, "organization": {"dms": {"facts_workbook": title}},
                                       "sheets": sheets})["output"]["sheets"]
    return got if got is None else {s: {int(n): {int(c): w for c, w in cells.items()} for n, cells in rows.items()} for s, rows in got.items()}


@pytest.mark.parametrize("past_head, past, caps", [
    (PAST_HEAD, PAST_ROWS, CAP_ROWS),
    (PAST_HEAD, [["PP-1", "A", "One", " verified ", ""], [], ["PP-2", "B", "Two", "GAP", ""], ["PP-3", "C", "Three", "Verify  Paper", ""],
                 ["PP-4", "D", "Four", "Verified?", ""]],
     [["none", "x", "PP-2", ""], [], ["both", "y", "PP-3; PP-2 / pp-1", ""], ["odd", "z", "PP-4", ""]]),
    (PAST_HEAD, [r for r in PAST_ROWS if r[3] == "Gap"], CAP_ROWS),
    (["ID", "Client"], [["PP-1", "A"]], CAP_ROWS),
    (PAST_HEAD, PAST_ROWS, [])])
def test_the_action_answers_what_the_module_answers(alone, past_head, past, caps):  # noqa: F811
    facts, hub = alone
    _, data = tables_of(hub, ("Past performance", past_head, past), ("Capability Statements", CAP_HEAD, caps))
    theirs = facts.agent_part(hub, RECORD, {}, lambda: data)
    assert answer(data) == theirs and set(theirs) == {"Past performance", "Capability Statements"}


def test_a_second_tab_of_the_name_gives_no_row_and_another_document_is_not_the_action_s(alone):  # noqa: F811
    _, hub = alone
    _, data = tables_of(hub, ("Past Performance", ["ID", "Client"], [["PP-1", "A"]]), ("past  performance", PAST_HEAD, PAST_ROWS))
    assert answer(data) == {"Past Performance": {1: {}}, "past  performance": {}}
    assert answer(data, {**RECORD, "title": "Another"}) is None and answer(data, title="") is None


def test_a_workbook_past_what_is_read_as_tables_is_refused(alone):  # noqa: F811
    _, hub = alone
    wide = [f"Column {i}" for i in range(61)]
    _, data = tables_of(hub, ("Past Performance", wide, [["x"] * 61]))
    with pytest.raises(actions.ActionRefused, match="more than is read"):
        answer(data)


def test_the_fill_s_own_facts_action_gives_the_agent_the_facts_the_module_gives(firm):  # noqa: F811
    """``own/facts-shown`` asked for the analyst agent, which may open the workbook and is given it in part."""
    own_action(firm, "facts-shown")
    ref = accepted_defined(firm)["DEMO-C01-01"]
    facts_workbook(firm)
    firm.authz.write([("scheme:documents", "viewer", f"member:{AGENT}")])
    theirs, mine = given(firm, ref), answered(firm, ref, "facts-shown", who=AGENT)
    assert mine == answered(firm, ref, "facts-shown", who="priya")
    assert mine["past_performance"] == theirs["past_performance"] and mine["capability_statements"] == theirs["capability_statements"]
    assert mine["names"] == ", ".join(theirs["names"]) and "Gap Client" not in str(mine)


def test_a_workbook_with_no_sheets_to_read_gives_an_agent_none_of_it():
    code = (OWN / "facts-agent.py").read_text(encoding="utf-8")
    with pytest.raises(actions.ActionRefused, match="cannot be read as tables"):
        actions.run_sandboxed(code, {"record": {"fields": {"title": FACTS_TITLE}}, "organization": {"dms": {"facts_workbook": FACTS_TITLE}},
                                     "sheets": None})
