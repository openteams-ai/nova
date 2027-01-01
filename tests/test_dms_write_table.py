"""``dms.write-table`` and the ways ``dms.write-words`` changes a file that is there (#770): the table of a record in its own Word file, fields
that are filled, the note, a part after the note. Invented: a roster of a small hall."""
import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from conftest import M
from dmstree import doc, read, space
from nova import agent_writes, filetext, visibility
from test_dms_required_fields import dlib, dms, file_of  # noqa: F401 - dms is a fixture
from test_dms_templates import docx, para, sdt, sdt_block

ROSTER = {"id": "Roster", "extends": "Document", "label": "Roster", "plural": "Rosters", "key": "ROS",
          "field": [{"name": "shifts", "label": "Shifts", "type": "table",
                     "column": [{"name": "day", "label": "Day", "type": "string"}, {"name": "job", "label": "Job", "type": "string"}]}]}
COLUMNS = [{"label": "Day", "field": "day"}, {"label": "Job", "field": "job"}]
SHIFTS = [{"day": "Monday", "job": "Sweeping"}, {"day": "Friday", "job": "Keys"}]


@pytest.fixture
def roster(dms):  # noqa: F811
    h = dms
    try:
        got = h.propose("type", M(h, "rana"), json.dumps(ROSTER), "Roster")
    except Exception as exc:
        raise AssertionError(exc.problems) from None
    h.approve(M(h, "amara"), "type", "Roster", got["version"])
    sam = M(h, "sam")
    data = docx(para("Hall: ", sdt(1, "hall", "Hall")), para("Caretaker: ", sdt(2, "keeper", "Caretaker")), sdt_block(3, "week", "Week"))
    word = h.add_file(sam, "Roster", data, "Roster.docx", dlib(h).word_write.DOCX)
    got = h.create_record(sam, "Roster", {"title": "Hall roster", "shifts": SHIFTS, "file": word, "keeper": "sam",
                                          "owned_by": {"reference": f"Space/{space(h, 'Work')['id']}"}})
    return h, f"Roster/{got['id']}"


def run(h, action, ref, **params):
    return h.pack.actions[action](h.engine, {"id": "run-by-hand", "record": ref, "steps": {}, "ctx": {}, "workflow_id": "dms-document",
                                             "version": 1, "started_by": "sam"}, SimpleNamespace(params=params, through=None), params, M(h, "sam"))


def words(h, ref) -> str:
    return "\n".join(b["text"] for b in filetext.blocks_of(file_of(h, ref), "a.docx", dlib(h).word_write.DOCX)["blocks"])


def xml(h, ref) -> str:
    return zipfile.ZipFile(io.BytesIO(file_of(h, ref))).read("word/document.xml").decode()


def test_the_rows_are_written_as_a_table_in_the_place_and_updated_by_their_key(roster):
    h, ref = roster
    got = run(h, "dms.write-table", ref, field="shifts", columns=COLUMNS, key="day", place="week")
    assert got["written"] and "<w:tbl>" in xml(h, ref) and "Sweeping" in words(h, ref)
    h.update_record(M(h, "sam"), ref, {"shifts": [{"day": "Monday", "job": "Windows"}, SHIFTS[1]]})
    run(h, "dms.write-table", ref, field="shifts", columns=COLUMNS, key="day", make=False)
    assert "Windows" in words(h, ref) and "Sweeping" not in words(h, ref) and xml(h, ref).count("<w:tbl>") == 1


def test_a_group_s_column_is_a_drop_down_of_its_people(roster):
    h, ref = roster
    group = M(h, "sam")["roles"][0]
    columns = [*COLUMNS, {"label": "Who", "field": "who", "group": group, "none": "Nobody yet"}]
    run(h, "dms.write-table", ref, field="shifts", columns=columns, key="day")
    assert "w:dropDownList" in xml(h, ref) and "Nobody yet" in xml(h, ref) and M(h, "sam")["name"] in xml(h, ref)


@pytest.mark.parametrize("why", ["kept from some", "not a draft", "a template", "no document"])
def test_what_may_not_be_written_is_not(roster, monkeypatch, why):
    h, ref = roster
    was, target = file_of(h, ref), ref
    if why == "kept from some":   # the table field is one some who open the record may not read
        monkeypatch.setattr(visibility, "hidden_fields", lambda hub, m, rt, **k: [f for f in rt.fields if f["name"] == "shifts"])
    if why == "not a draft":
        monkeypatch.setattr(agent_writes, "not_a_draft", lambda hub, rec: "is in review")
    if why == "a template":
        real = h.records.read
        monkeypatch.setattr(h.records, "read", lambda *a: {**real(*a), "template": True})
    if why == "no document":
        target = "Space/nothing"
    with pytest.raises(Exception, match="nothing was written"):
        run(h, "dms.write-table", target, field="shifts", columns=COLUMNS, key="day")
    monkeypatch.undo()
    assert file_of(h, ref) == was


def test_the_fields_nobody_has_filled_are_filled_and_what_a_field_holds_stays(roster):
    h, ref = roster
    run(h, "dms.write-words", ref, how="fill", values={"hall": "North hall"})
    got = run(h, "dms.write-words", ref, how="fill", values={"hall": "South hall", "keeper": "Marie Tremblay", "other": "x"})
    text = words(h, ref)
    assert "North hall" in text and "South hall" not in text and "Marie Tremblay" in text and got["summary"]
    assert run(h, "dms.write-words", ref, how="fill", values={"hall": "South hall"})["already"] is True


def test_the_note_is_replaced_and_a_part_goes_in_after_it_once(roster):
    h, ref = roster
    run(h, "dms.write-words", ref, how="note", words="Checked by Marie Tremblay.\nSecond line.")
    run(h, "dms.write-words", ref, how="note", words="Checked by Luc Gagnon.")
    assert dlib(h).word_write.note_text(file_of(h, ref)) == "Checked by Luc Gagnon."
    run(h, "dms.write-words", ref, how="after-note", heading="Summary", words="Two shifts.")
    text = words(h, ref)
    assert text.index("Checked by Luc") < text.index("Two shifts.") < text.index("Hall:")
    assert run(h, "dms.write-words", ref, how="after-note", heading="Summary", words="Two shifts.")["already"] is True


@pytest.mark.parametrize("how,params", [("fill", {"values": {"hall": "x"}}), ("note", {"words": "x"}),
                                        ("after-note", {"heading": "x", "words": "x"})])
def test_an_agent_s_words_go_in_by_none_of_the_new_ways(roster, monkeypatch, how, params):
    h, ref = roster
    was = file_of(h, ref)
    monkeypatch.setattr(agent_writes, "author", lambda *a: "the helper")
    with pytest.raises(Exception, match="takes a person's own words"):
        run(h, "dms.write-words", ref, how=how, **params)
    assert file_of(h, ref) == was
