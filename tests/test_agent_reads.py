"""A file a module gives agents only in part (``AGENT_READS`` in its pack.py; ``nova/agent_reads.py``, core 1.169): what an agent
is given of a workbook, that nothing it is told counts or places the rows left out, that what cannot be told apart is not given, and that
neither the file itself nor an edit of it is an agent's. A person is given all of it. Every name and value is invented; a module that
has rows left out in earnest has tests of its own."""

from types import SimpleNamespace

import pytest

from conftest import M
from nova import agent_reads, filetext, hooks, sources
from nova.agent_reads import NONE_GIVEN, NOT_WHOLE, NOTE, Part
from nova.hub import Denied
from nova.mentions import mentions_of
from test_file_in_a_steps_context import DOSSIER, READ, _install
from test_filetext_convert import ODS, fake  # noqa: F401 - the fixture: a converter that answers with what it is given
from test_filetext_office import small_xlsx
from test_module_editing import AGENT, mention, named, places, quay, sheet, worked  # noqa: F401 - quay, places: the fixtures

PAINT_OUT = {"Budget": {1: {}, 3: {1: "Brooms"}}}   # of the rows of small_xlsx: the header and Brushes, which is called otherwise
AGENTS = {"id": "helper", "kind": "agent"}
PERSON = {"id": "lee", "kind": "person"}


# ------------------------------------------------------------------------------------------ the words of a part (no database)
def test_a_sheet_given_in_part_has_the_rows_named_and_no_other_a_note_and_no_row_numbers():
    """Undo: keep the rows that are not named (``if n in given`` in ``Part.rows``), and Paint is there."""
    text = filetext.text_of(small_xlsx(), "budget.xlsx", part=Part([PAINT_OUT]))
    assert text == "\n".join(["Budget", NOTE, "   | A | B | C | D", "   | Item | Total cost", "   | Brooms |  |  | 4", "Notes", "   | A", "1 | Second sheet"])
    blocks = filetext.blocks_of(small_xlsx(), "budget.xlsx", part=Part([PAINT_OUT]))["blocks"]
    assert [b["text"] for b in blocks] == [line.strip() for line in text.splitlines()]


def test_the_same_part_is_given_of_a_workbook_the_document_converter_read(fake):  # noqa: F811
    """Undo: leave ``part`` out where ``text_of`` (or ``blocks_of``) reads the converted file, and Paint is there."""
    fake({"ods": ODS})
    part = Part([{"Budget": {1: {}}}])
    text = filetext.text_of(b"an old workbook", "b.xls", part=None)
    assert "Paint" in text
    got = filetext.text_of(small_xlsx(), "b.xlsx", part=part)
    assert "Item | Cost" in got and "Paint" not in got and "Second" in got and "Total cost" not in got      # the converter's reading, not Nova's own
    assert "Paint" not in str(filetext.blocks_of(small_xlsx(), "b.xlsx", part=part))


def test_how_many_rows_a_sheet_has_is_not_said_of_one_given_in_part(monkeypatch):
    """Undo: write the note that the sheet was cut for a sheet given in part too."""
    monkeypatch.setattr(filetext, "MAX_SHEET_ROWS", 1)
    for data, name in ((small_xlsx(), "budget.xlsx"), (ODS, "budget.ods")):
        assert "(sheet cut at 1 rows)" in filetext.text_of(data, name)
        assert "cut at" not in filetext.text_of(data, name, part=Part([PAINT_OUT]))


def test_a_file_that_is_no_workbook_has_no_words_for_a_reader_given_a_part():
    """Undo: read any other kind of file whole when a part is asked for."""
    part = Part([{}])
    assert filetext.text_of(b"All of it.", "notes.txt") == "All of it."
    assert filetext.text_of(b"All of it.", "notes.txt", part=part) is None and filetext.blocks_of(b"All of it.", "notes.txt", part=part) is None


def hub_with(**functions):
    pack = SimpleNamespace(agent_reads={f"desk.{k}": fn for k, fn in functions.items()})
    return SimpleNamespace(pack=pack, _row_once=lambda key, read: read(), db=SimpleNamespace(get_file=lambda blob: (b"bytes of " + blob.encode(), {}),
                                                         action_versions=SimpleNamespace(find=lambda query: [])),   # no own action says anything
                           file_words=lambda blob, data, name, ctype, read: read(data, name, ctype))


def test_only_an_agent_is_given_a_part_and_every_module_s_answer_holds():
    """Undo: answer for a person too, or keep only the last module's answer."""
    seen = []

    def one(hub, record, file, data):
        seen.append((record["id"], file["blob"], data()))
        return {"Budget": {1: {}, 2: {}}}
    hub = hub_with(one=one, two=lambda *a: {"Budget": {1: {}, 3: {}}}, other=lambda *a: None)
    file, rec = {"blob": "b1"}, {"id": "s1"}
    assert agent_reads.of(hub, PERSON, "Sheet/s1", file, rec=rec) is None and agent_reads.of(hub, None, "Sheet/s1", file, rec=rec) is None and not seen
    part = agent_reads.of(hub, AGENTS, "Sheet/s1", file, rec=rec)
    assert seen == [("s1", "b1", b"bytes of b1")] and part.rows("Budget", [(1, ["a"]), (2, ["b"]), (3, ["c"])]) == ([(1, ["a"])], NOTE)
    assert agent_reads.of(hub_with(other=lambda *a: None), AGENTS, "Sheet/s1", file, rec=rec) is None


@pytest.mark.parametrize("answer", ["Budget", {"Budget": [1, 2]}, {"Budget": {"1": {}}}, {"Budget": {0: {}}}, {"Budget": {1: {1: 5}}}, ValueError("no table")])
def test_an_answer_that_cannot_be_used_gives_none_of_the_file(answer):
    """Undo: take a function that raises, or answers something else, for one that has no say in the file."""
    def fn(hub, record, file, data):
        if isinstance(answer, Exception):
            raise answer
        return answer
    hub = hub_with(rota=fn)
    part = agent_reads.of(hub, AGENTS, "Sheet/s1", {"blob": "b1"}, rec={"id": "s1"})
    assert part is not None and part.nothing
    assert agent_reads.words(hub, part, "b1", small_xlsx(), "budget.xlsx", "", filetext.text_of) is None


def test_the_table_is_read_at_load_and_a_mistake_in_it_is_said_in_words():
    """Undo: leave out the check of the name or of the function."""
    def fn(hub, record, file, data):
        return None
    assert hooks.read_agent_reads({"desk.rota": fn}, "desk", "desk/pack.py") == {"desk.rota": fn}
    for table, words in (({"rota": fn}, "AGENT_READS"), ({"other.rota": fn}, "AGENT_READS"), ({"desk.rota": "fn"}, "a function"), ([fn], "a table")):
        with pytest.raises(ValueError, match=words):
            hooks.read_agent_reads(table, "desk", "desk/pack.py")


# ------------------------------------------------------------------------------------------ the file itself, an edit, a step's file
def in_part(h, monkeypatch, type_id, answer):
    monkeypatch.setitem(h.pack.agent_reads, "desk.rota", lambda hub, record, file, data: answer if record["resourceType"] == type_id else None)


def test_an_agent_is_not_handed_a_file_it_is_given_in_part_and_a_person_is(quay, monkeypatch):  # noqa: F811
    """Undo: hand ``read_file`` to an agent whatever the file."""
    ref = sheet(quay)
    blob = quay.records.read(*ref.split("/", 1))["file"]["blob"]
    assert quay.read_file(M(quay, AGENT), ref, blob)[0] == b"Lee, Kai"
    in_part(quay, monkeypatch, "Sheet", {"Rota": {1: {}}})
    with pytest.raises(Denied, match="only in part"):
        quay.read_file(M(quay, AGENT), ref, blob)
    assert quay.db.events.count({"action": "access.denied", "subject": ref, "actor": AGENT}) == 1
    assert quay.read_file(M(quay, "lee"), ref, blob)[0] == b"Lee, Kai"


def test_an_agent_is_not_offered_the_edit_of_a_file_it_is_given_in_part_and_a_call_of_it_changes_nothing(quay, monkeypatch):  # noqa: F811
    """Undo: leave ``_given_in_part`` out of ``edit_refusal`` (it is offered) or of ``_edit_file`` (it is made)."""
    row = mention(quay, sheet(quay))
    agent = M(quay, AGENT)
    assert mentions_of(quay).edit_refusal(agent, row) == ""
    in_part(quay, monkeypatch, "Sheet", {"Rota": {1: {}}})
    assert mentions_of(quay).edit_refusal(agent, row) == NOT_WHOLE
    got = mentions_of(quay).read_tool(agent, row["id"], "edit_file", {"steps": ["swap"]})
    assert got["refused"] and got["body"] == NOT_WHOLE and not named(quay, "edit")
    assert worked(quay, {"steps": ["swap"]})[0] == ["mention_search", "mention_read"] and not named(quay, "edit")


def test_the_file_of_a_step_s_record_is_given_an_agent_in_part_and_a_person_whole(hub, monkeypatch):
    """Undo: read ``file:<field>`` whole in ``Engine._file_context``."""
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.approve(amara, "type", "Dossier", hub.propose("type", rana, DOSSIER, "dossiers")["version"])
    att = hub.add_file(amara, "Dossier", small_xlsx(), "budget.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    ref = f"Dossier/{hub.create_record(amara, 'Dossier', {'title': 'Costs', 'file': att})['id']}"
    wid = _install(hub, READ % {"classes": "workshop-service", "field": "file"})
    run = hub.engine.run(hub.engine.start(amara, wid, record=ref)["id"])
    step = hub.workflow(wid)[0].step("read")
    in_part(hub, monkeypatch, "Dossier", PAINT_OUT)
    whole, part = (hub.engine._file_context(who, run, step, "file") for who in (amara, M(hub, "service-admin-agent")))
    assert "Paint" in whole["text"] and "Paint" not in part["text"] and "Brooms" in part["text"] and NOTE in part["text"]
    in_part(hub, monkeypatch, "Dossier", "not an answer")
    assert hub.engine._file_context(M(hub, "service-admin-agent"), run, step, "file")["text"] is None


def test_a_file_none_of_which_can_be_given_says_so_to_the_agent_that_is_asked_about_it(quay, monkeypatch):  # noqa: F811
    """Undo: read the file of a mention whole in ``Mentions.file_text``."""
    ref = sheet(quay)
    in_part(quay, monkeypatch, "Sheet", "not an answer")
    got = mentions_of(quay).file_text(M(quay, AGENT), ref, "file", "rota.nvx")
    assert not got["available"] and got["why"] == NONE_GIVEN and "Kai" not in str(got)


def test_an_agent_s_index_of_a_file_is_kept_apart_from_the_whole_one_and_made_again_when_the_part_changes():
    """Undo: give the part's index the file's own id (``as_read``), or leave the part out of its hash (``_hash``)."""
    answers = [{"Budget": {1: {}}}, {"Budget": {1: {}, 2: {}}}]
    hub = hub_with(rota=lambda *a: answers[0])
    d = {"key": "Sheet/s1#file:b1", "ref": "Sheet/s1", "kind": "file", "blob": "b1"}
    memo = {"Sheet/s1": {"id": "s1"}}
    assert sources.as_read(hub, d, PERSON, memo=memo) is d and sources._hash(d) == "b1"
    first = sources.as_read(hub, d, PERSON, AGENTS, memo)       # an agent working for a person: what the agent is given
    assert first["index"] == "Sheet/s1#file:b1~agent" and first["key"] == d["key"] and sources._hash(first) not in ("", "b1")
    answers.pop(0)
    assert sources._hash(sources.as_read(hub, d, AGENTS, memo=memo)) != sources._hash(first)
