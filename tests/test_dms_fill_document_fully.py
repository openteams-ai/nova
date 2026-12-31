"""``dms.fill-document`` where a fill says more than words (#770): the package's next part, notes said when they are so, marks, sources
and who answered. All invented: the bid of ``tests/test_dms_required_fields.py``."""
import pytest

from dmslib import filecomments
from dmstree import read
from test_dms_fill_comments import attach, cover, history
from test_dms_required_fields import dlib, dms, docs_of, file_of, made  # noqa: F401 - dms is a fixture
from test_dms_templates import fake  # noqa: F401 - fake is a fixture


def fill(h, record: str, **params):
    run = {"id": "run-fill", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": record, "started_by": "sam"}
    return dlib(h).templates.act_fill_document(h.engine, run, None, params, h.engine.automation_actor(run))


def left(h, ref_: str) -> list[str]:
    return [c["text"] for c in filecomments.comments_in(file_of(h, ref_), "docx")]


def test_the_next_part_is_filled_marked_and_noted_as_said(dms, fake):
    h = dms
    pkg = made(h)
    ref_ = dlib(h).package_fields.next_to_fill(h, pkg)["document"]
    attach(h, ref_, cover(), "Cover.docx")
    assert dlib(h).package_fields.next_to_fill(h, pkg)["document"] == ref_
    got = fill(h, pkg, next_part=True, mark=True, by="sam", values={"client": "Harbour Yard", "another part's": "kept for later"},
               sources=[{"field": "client", "from": "DOC-12"}],
               notes=[{"field": "client", "words": "Check the name, @sam", "when": "written"},
                      {"field": "client", "words": "never: it was written", "when": "unanswered"},
                      {"field": "theme", "words": "Nothing was found", "when": "unanswered"},
                      {"field": "theme", "words": "never: no value was refused", "when": "refused"}])
    assert got["document"] == ref_ and got["filled"] and got["marked"] and got["noted"] == 2
    assert sorted(left(h, ref_)) == ["Check the name, sam", "Nothing was found"]
    assert "DOC-12" in history(h, ref_) and read(h, ref_)["status"] == "draft"
    assert got["more"] == (dlib(h).package_fields.next_to_fill(h, pkg) is not None)


def test_a_note_that_says_no_time_that_is_one_writes_nothing(dms, fake):
    h = dms
    pkg = made(h)
    ref_ = docs_of(h, pkg)["Cover letter"][0]
    attach(h, ref_, cover(), "Cover.docx")
    was = file_of(h, ref_)
    with pytest.raises(ValueError, match="is not one of"):
        fill(h, ref_, values={"client": "Harbour Yard"}, notes=[{"field": "client", "words": "x", "when": "sometimes"}])
    assert file_of(h, ref_) == was
    with pytest.raises(ValueError, match="not both"):
        fill(h, pkg, next_part=True, document=ref_, values={})


def test_an_agent_s_words_never_go_into_a_field_a_person_answers(dms, fake, monkeypatch):
    h = dms
    pkg = made(h)
    ref_ = docs_of(h, pkg)["Cover letter"][0]
    attach(h, ref_, cover(), "Cover.docx")
    monkeypatch.setattr(dlib(h).package_fields, "definitions_of_document", lambda hub, doc: {"client": {"by": "person"}})
    agent = next(m["id"] for m in h.db.members.find({"kind": "agent"}))
    got = fill(h, ref_, by=agent, values={"client": "Harbour Yard", "theme": "Tidal power"})
    assert got["person"] == ["Client"] and got["filled"] == ["Theme"] and "Left for a person" in got["summary"]
    assert "Harbour Yard" not in str(dlib(h).package_fields.held_words(file_of(h, ref_), "docx"))
    was = file_of(h, ref_)
    again = fill(h, ref_, by=agent, values={"client": "Harbour Yard"}, said="Filled by the agent")
    assert again["person"] == ["Client"] and not again["filled"] and file_of(h, ref_) == was
    assert fill(h, ref_, by="sam", values={"client": "Harbour Yard"})["filled"] == ["Client"]   # a person's words go in
