"""The rows of the bid workbook the analyst is never handed are not found or read by it either (#269, decision 8): a past performance row
that is neither verified nor to be checked against the paper, and a capability claim that rests on no other row, are in nothing an agent's
tools answer in that workbook, nor in a count, a place or a score of what they do answer. A person finds and reads all of it. The
workbook is the invented one of ``test_sbir_rw_fill``: every value is made up and nothing here calls a model."""
import re
from types import SimpleNamespace

import pytest

import test_sbir_rw_fill as fill
from nova import pack as packmod, sources
from nova.agent_reads import NONE_GIVEN, NOTE
from nova.hub import Denied
from nova.live import live_of
from nova.mentions import mentions_of
from nova.web.server import App
from test_dms_facts import tabs_book
from test_filetext_office import sheet as raw_sheet, workbook
from test_sbir import AGENT, firm  # noqa: F401 - firm: the fixture
from test_sbir_rw_fill import CAP_HEAD, CAP_ROWS, FACTS_TITLE, PAST_HEAD, PAST_ROWS, facts_workbook
from test_sbir_step_sources import analyst_item, analyst_profile, ask, claimed, listed

GONE = ("PP-2", "Gap Client", "Gap project", "PP-3", "Unverified Client", "PP-5", "Blank Client", "gapclaim", "unbacked thing")
QUERIES = ("Gap project", "Unverified Client", "Blank project", "gapclaim the gap thing", "PP-2", "unbacked thing", "Paper project", "Dock survey",
           "Past performance rows", "invented")


def holds_none(text, *, but=()):
    assert not [w for w in GONE if w not in but and w in str(text)], text


@pytest.fixture
def book(firm):  # noqa: F811
    analyst_profile(firm)
    return firm, facts_workbook(firm)


# ------------------------------------------------------------------------------------------ one answer (no database)
@pytest.fixture(scope="module")
def alone():
    """The module's facts code beside document control's, and an organization that is no more than the workbook's name."""
    dms = packmod.load_module("dms")
    return packmod.load_module("sbir").module.lib.facts, SimpleNamespace(organization={"dms": {"facts_workbook": FACTS_TITLE}},
                                                                         pack=SimpleNamespace(modules=[dms]))


def tables_of(hub, *tabs):
    lib = hub.pack.modules[0].module.lib
    return lib, tabs_book(lib, [("Company Profile", ["Field", "Value"], [["Legal name", "Acme"]]), *tabs])


RECORD = {"resourceType": "Document", "id": "d1", "title": "bid  WORKBOOK (invented)"}


@pytest.mark.parametrize("past, caps", [
    (PAST_ROWS, CAP_ROWS),
    ([["PP-1", "A", "One", " verified ", ""], [], ["PP-2", "B", "Two", "GAP", ""], ["PP-3", "C", "Three", "Verify  Paper", ""], ["PP-4", "D", "Four", "Verified?", ""]],
     [["none", "x", "PP-2", ""], [], ["both", "y", "PP-3; PP-2 / pp-1", ""], ["odd", "z", "PP-4", ""]]),
    ([r for r in PAST_ROWS if r[3] == "Gap"], CAP_ROWS)])
def test_what_a_search_may_find_of_the_two_tabs_is_the_rows_a_chunk_is_given(alone, past, caps):
    """Undo: choose the rows of ``agent_part`` in any other way than ``past_rows`` and ``claim_rows`` (give the row beside, or every row)."""
    facts, hub = alone
    lib, data = tables_of(hub, ("Past performance", PAST_HEAD, past), ("Capability Statements", CAP_HEAD, caps))
    part = facts.agent_part(hub, RECORD, {}, lambda: data)
    tables = lib.xlsx_write.read_tables(data, numbered=True)
    assert set(part) == {"Past performance", "Capability Statements"} and all(rows[1] == {} for rows in part.values())
    for sheet, words, rows in (("Past performance", facts.past_performance(tables), past), ("Capability Statements", facts.capability(tables), caps)):
        given = [line.replace(facts.MARK, "")[2:].split(" (")[0] for line in words.splitlines()]
        assert [rows[n - 2][0] for n in sorted(part[sheet]) if n > 1] == given    # row 2 is the first under the header, and an empty row keeps its number
    shown = {caps[n - 2][0]: cells for n, cells in part["Capability Statements"].items() if n > 1}
    assert all(f"Past performance rows: {cells[3]}" in facts.capability(tables) for cells in shown.values())


def test_a_tab_with_no_verification_column_and_a_second_tab_of_the_name_give_no_row_and_another_document_is_not_asked(alone):
    """Undo: give a tab with no verification column whole, leave a second tab of the name out of the answer, or answer for any Document."""
    facts, hub = alone
    _, data = tables_of(hub, ("Past Performance", ["ID", "Client"], [["PP-1", "A"]]), ("past  performance", PAST_HEAD, PAST_ROWS))
    assert facts.agent_part(hub, RECORD, {}, lambda: data) == {"Past Performance": {1: {}}, "past  performance": {}}
    for rec in ({**RECORD, "title": "Another"}, {**RECORD, "resourceType": "Template"}):
        assert facts.agent_part(hub, rec, {}, lambda: pytest.fail("its bytes were read")) is None
    assert facts.agent_part(SimpleNamespace(organization={}, pack=hub.pack), {**RECORD, "title": ""}, {}, lambda: data) is None


def test_a_table_says_which_row_and_column_of_the_sheet_it_is_from_only_when_asked(alone):
    """Undo: count the rows that hold something instead of giving their numbers."""
    read_tables = alone[1].pack.modules[0].module.lib.xlsx_write.read_tables
    cells = {"A1": "A", "C1": "C", "A2": "1", "B2": "x", "C2": "2", "A4": "3", "C4": "4"}      # no header over B, and nothing in row 3
    rows = "".join(f'<row r="{n}">' + "".join(f'<c r="{at}" t="inlineStr"><is><t>{w}</t></is></c>' for at, w in cells.items() if at[1:] == n)
                   + "</row>" for n in "1234")
    data = workbook([("Log", "rId1", "")], {"rId1": ("worksheets/sheet1.xml", raw_sheet(rows))})
    assert read_tables(data)[0] == {"sheet": "Log", "headers": ["A", "C"], "rows": [{"A": "1", "C": "2"}, {"A": "3", "C": "4"}]}
    got = read_tables(data, numbered=True)[0]
    assert got["numbers"] == [2, 4] and got["columns"] == {"A": 1, "C": 3}


# ------------------------------------------------------------------------------------------ the tools of a step
def test_a_step_s_search_read_and_list_give_the_analyst_none_of_the_rows_and_the_rest_of_the_workbook(book):
    """Undo: take ``sbir.bid-workbook`` out of the module's ``AGENT_READS``."""
    h, ref = book
    _, item = analyst_item(h)
    claimed(h, item)
    for q in QUERIES:
        got = ask(h, item, q)
        holds_none(got["body"].replace(f'"{q}"', ""), but=[w for w in GONE if w in q and w not in got["body"].replace(q, "")])
    assert "Paper project" in ask(h, item, "Paper project")["body"] and "Dock survey" in ask(h, item, "Dock survey")["body"]
    key = next(cells for cells in listed(h, item)[1] if FACTS_TITLE in " ".join(cells))[0]
    for more in ({"count": 100}, {}):
        body = h.engine.sources(h.member(AGENT), item, "sources_read", {"ref": key, "part": 0, **more})["body"]
        holds_none(body)
    body = h.engine.sources(h.member(AGENT), item, "sources_read", {"ref": key, "part": 0, "count": 100})["body"]
    assert "PP-1 | Harbour Authority" in body and "PP-4 | Paper Client" in body and "mixed | We did two things (invented). | PP-4" in body
    assert "Hard stop" in body and body.count(NOTE) == 2                       # the other tabs whole, and the two say that rows may be left out


def test_nothing_an_agent_is_told_differs_from_a_workbook_that_never_had_the_rows(book, monkeypatch):
    """Every answer, with its passage numbers, its counts, its places, its scores and its length, is that of a workbook without the rows,
    whoever read it first. Undo: search the whole file's index and drop the hits that hold such a row (the scores, the counts and the
    length then differ), or number the rows."""
    h, ref = book
    left = [r for r in PAST_ROWS if r[0] in ("PP-1", "PP-4")]
    monkeypatch.setattr(fill, "CAP_ROWS", [CAP_ROWS[0], [*CAP_ROWS[2][:2], "PP-4", ""]])
    twin = facts_workbook(h, past=left)
    priya, agent = h.member("priya"), h.member(AGENT)

    def told(r):
        spec = [{"kind": "record", "ref": r}]
        whole = sources.search_specs(h, priya, spec, "Gap project")                  # a person first: the whole file is in the index
        found = [sources.search_specs(h, priya, spec, q, also=agent) for q in QUERIES]
        key = next(d["key"] for d in sources.resolve(h, spec) if d["kind"] == "file")
        read = [sources.read_specs(h, priya, spec, key, n, also=agent, count=c) for n in range(4) for c in (None, 100)]
        rows = sources.list_specs(h, priya, spec, also=agent)["rows"]
        blob, sha = h.db.source_docs.get(key)["blob"], key.partition("#file:")[2]
        return whole, re.sub(r"'(version|at)': [^,}]+", "", repr((found, read, rows)).replace(r, "REF").replace(blob, "BLOB").replace(sha, "SHA").replace(h.key_of(r), "KEY"))
    (whole, full), (bare, without) = told(ref), told(twin)
    assert "Gap project" in str(whole["hits"]) and "Gap project" not in str(bare["hits"])       # a person: found in the one that holds it
    assert full == without and "PP-1" in full
    holds_none(full)


# ------------------------------------------------------------------------------------------ a mention, its own search, the file
def test_an_agent_asked_about_the_workbook_in_a_comment_finds_reads_and_is_given_none_of_the_rows(book):
    """Undo: read the record's documents for a mention, or the words an answer may name, as the person who asked would."""
    h, ref = book
    h.authz.write([("scheme:documents", "viewer", f"member:{AGENT}")])
    c = live_of(h).comment(h.member("priya"), ref, f"@{AGENT} which projects may we cite?")
    row = h.db.mentions.find_one({"anchor": c["id"], "member": AGENT})
    agent, m = h.member(AGENT), mentions_of(h)
    for q in ("the gap thing", "Paper project"):
        got = m.read_tool(agent, row["id"], "mention_search", {"query": q})
        holds_none(got["body"])
    assert "Paper Client" in got["body"]
    key = re.search(r"for mention_read: ref (\S+?),", got["body"])[1]
    got = m.read_tool(agent, row["id"], "mention_read", {"ref": key, "part": 0})
    assert not got["error"] and "Harbour Authority" in got["body"]
    holds_none(got["body"])
    known = m._read_words(agent, h.db.mentions.get(row["id"]))
    assert "Paper Client" in str(known)
    holds_none(known)
    mine, theirs = (m.file_text(who, ref, "file", "bid.xlsx")["text"] for who in (agent, h.member("priya")))
    assert "Paper Client" in mine and "Gap Client" in theirs
    holds_none(mine)


def test_an_agent_s_own_search_leaves_the_rows_out_and_a_person_s_finds_and_reads_the_whole_workbook(book):
    """Undo: index a file once for all its readers, or leave the rows out for a person too."""
    h, ref = book
    h.authz.write([("scheme:documents", "viewer", f"member:{AGENT}")])
    agent, priya = h.member(AGENT), h.member("priya")
    for who in (agent, priya, agent):                                           # whoever comes first, and after the other
        got = sources.own_search(h, who, "Gap project Paper project", 10)
        assert "Paper Client" in got["body"]
        if who is priya:
            assert "Gap Client" in got["body"]
            continue
        holds_none(got["body"])
    key = next(d["key"] for d in sources.resolve(h, [{"kind": "record", "ref": ref}]) if d["kind"] == "file")
    parts = range(h.db.source_docs.get(key)["n"])
    whole = " ".join(sources.own_read(h, priya, key, n)["body"] for n in parts)
    assert not [w for w in GONE if w not in whole]
    holds_none([sources.own_read(h, agent, key, n) for n in parts])


def test_a_person_told_what_an_agent_read_is_told_the_file_s_name_though_only_the_agent_s_part_was_indexed(book):
    """Undo: look the file up by the whole file's id alone (``App._passage_words``)."""
    h, ref = book
    spec = [{"kind": "record", "ref": ref}]
    sources.search_specs(h, h.member("priya"), spec, "Paper project", also=h.member(AGENT))
    key = next(d["key"] for d in sources.resolve(h, spec) if d["kind"] == "file")
    assert h.db.source_docs.get(key) is None and "(bid.xlsx)" in App(h, dev=True)._passage_words(h.member("priya"), key)


def test_the_workbook_itself_is_a_person_s_to_open_and_no_agent_s(book):
    """Undo: hand an agent the file, which holds every row."""
    h, ref = book
    h.authz.write([("scheme:documents", "viewer", f"member:{AGENT}")])
    blob = h.records.read(*ref.split("/", 1))["file"]["blob"]
    assert h.read_file(h.member("priya"), ref, blob)[0][:2] == b"PK"
    with pytest.raises(Denied, match="only in part"):
        h.read_file(h.member(AGENT), ref, blob)


def test_a_workbook_that_cannot_be_read_as_tables_is_not_shown_to_an_agent_and_a_person_reads_it(firm):  # noqa: F811
    """Undo: take a workbook whose rows cannot be told apart for one that has none to leave out."""
    wide = [f"Column {i}" for i in range(70)]                                   # more columns than are read as a table
    analyst_profile(firm)
    ref = facts_workbook(firm, past=[[*r, *[""] * 70] for r in PAST_ROWS], past_head=[*PAST_HEAD, *wide])
    spec, priya, agent = [{"kind": "record", "ref": ref}], firm.member("priya"), firm.member(AGENT)
    assert "Gap Client" in str(sources.search_specs(firm, priya, spec, "Gap project")["hits"])
    got = sources.search_specs(firm, priya, spec, "invented project", also=agent)
    assert not [x for x in got["hits"] if "#file:" in x["doc"]]
    holds_none(got)
    assert mentions_of(firm).file_text(firm.member("priya"), ref, "file", "bid.xlsx")["available"]
    firm.authz.write([("scheme:documents", "viewer", f"member:{AGENT}")])
    assert mentions_of(firm).file_text(agent, ref, "file", "bid.xlsx")["why"] == NONE_GIVEN
