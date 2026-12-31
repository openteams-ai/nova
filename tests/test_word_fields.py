"""An office editor writes every fill-in field of a Word file as a plain-text one; a field that was rich-text is one again in what Nova
keeps (``nova/word_fields.py``), so a figure still goes under it."""
import re

import pytest

from conftest import M
from dmslib import collabora as cool, opened
from dmstree import doc, space
from nova import filecomments, word_fields
from test_dms_fill_figures import brief, data_of, field, fill, inside, lib, para, rec, rich, svg_fig, words
from test_dms_templates import dms, docx, document_xml, fake, sdt, tree  # noqa: F401 - fixtures

SAYS_A_KIND = re.compile(r"<w:(?:text|date|picture)\b|<w14:checkbox\b")


def as_the_editor_saves(data: bytes, *, typed: tuple = ("Between.", "Between them."), ids: bool = True) -> bytes:
    """What Collabora 26.04 makes of the file: each field with no kind is a plain-text one, an apostrophe is written as an entity."""
    def properties(m):
        said = m.group(0) if SAYS_A_KIND.search(m.group(0)) else m.group(0).replace("</w:sdtPr>", "<w:text/></w:sdtPr>")
        return (said if ids else re.sub(r'<w:id w:val="(\d+)"/>', r'<w:id w:val="9\1"/>', said)).replace("'", "&apos;")
    xml = re.sub(r"<w:sdtPr>.*?</w:sdtPr>", properties, document_xml(data), flags=re.S).replace(*typed)
    return filecomments.rewrite(data, {"word/document.xml": xml.encode()})


def kinds(data: bytes) -> dict[str, str]:
    out = {}
    for m in re.finditer(r"<w:sdtPr>.*?</w:sdtPr>", document_xml(data), re.S):
        found = SAYS_A_KIND.search(m.group(0))
        out[re.search(r'<w:tag w:val="([^"]*)"', m.group(0)).group(1)] = found.group(0) if found else "rich"
    return out


def made(hub) -> str:
    return f"Document/{doc(hub, 'rana', 'Project brief (invented)', space(hub, 'Work'), ('Brief.docx', brief()))['id']}"


@pytest.mark.parametrize("ids", [True, False], ids=["the ids are kept", "the editor gives other ids"])
def test_each_field_is_of_the_kind_it_was(ids):
    before = docx(para(sdt(1, "open", "What's still open", "rich")), rich(2, "won"), para(sdt(3, "week", "Week")), para(sdt(4, "day", "Day", "date")),
                  para("Between."))
    saved = as_the_editor_saves(before, ids=ids)
    assert set(kinds(saved).values()) == {"<w:text", "<w:date"}
    kept = word_fields.keep_kinds(before, saved)
    assert kinds(kept) == {"open": "rich", "won": "rich", "week": "<w:text", "day": "<w:date"}
    assert "Between them." in document_xml(kept)
    assert document_xml(kept) == document_xml(saved).replace("<w:text/></w:sdtPr>", "</w:sdtPr>", 2)   # and nothing else is another
    assert word_fields.keep_kinds(kept, kept) is kept


def test_a_field_that_is_new_or_of_two_kinds_by_name_is_left_as_the_editor_wrote_it():
    before = docx(para(sdt(1, "twice", "Twice", "rich")), para(sdt(2, "twice", "Twice")), para(sdt(3, "old", "Old", "rich")))
    saved = docx(para(sdt(8, "twice", "Twice")), para(sdt(9, "new", "New")), para(sdt(3, "another", "Another")))   # (an id used again for another field)
    assert word_fields.keep_kinds(before, saved) is saved
    for odd in (b"", b"no archive", brief()[:200]):
        assert word_fields.keep_kinds(odd, saved) is saved and word_fields.keep_kinds(before, odd) is odd


def test_a_figure_goes_under_a_field_of_a_draft_that_was_saved_from_the_editor(dms, fake):  # noqa: F811
    hub, w = dms, opened(dms, cool.Collabora("http://collabora.test", "http://hub.test"))
    fake()
    ref, rana = made(hub), M(hub, "rana")
    blob = rec(hub, ref)["file"]["blob"]
    sess = w.open(rana, ref, "file", blob)
    token, _ = w.issue(rana, sess["_id"], write=True, origin="http://hub.test")
    claims = w.verify(token, sess["_id"])
    for n, exits in enumerate(("isautosave", "isexitsave")):   # the second is made of what the first left
        body = as_the_editor_saves(data_of(hub, ref), typed=("The end.", f"The end, {n}."))
        assert w.put_file(rana, claims, w.db.get(sess["_id"]), {f"x-cool-wopi-{exits}": "true"}, body)[0] == 200
    assert rec(hub, ref)["file"]["blob"] != blob and "The end, 1." in document_xml(data_of(hub, ref))
    assert "<w:text" not in field(hub, data_of(hub, ref), "approach") and "<w:text" in field(hub, data_of(hub, ref), "owner")
    got = fill(hub, ref, values={"approach": "By road."}, figures={"approach": svg_fig("Depot")})
    assert "drew figure approach" in got["summary"] and words(inside(hub, data_of(hub, ref), "approach")) == "By road."


def test_the_fields_a_fill_leaves_for_a_later_step_still_take_a_figure(dms, fake, monkeypatch):  # noqa: F811
    """The numbers first, by Collabora, which writes every field back as a plain-text one; the words with the figure in a later step."""
    hub = dms
    ref = made(hub)
    fake()
    cool_fill = lib(hub).docfill.fill
    monkeypatch.setattr(lib(hub).docfill, "fill", lambda *given: as_the_editor_saves(cool_fill(*given)))
    fill(hub, ref, values={"owner": "Rana"})
    first = data_of(hub, ref)
    assert "Rana" in field(hub, first, "owner") and {t: k for t, k in kinds(first).items() if k != "rich"} == {"owner": "<w:text"}
    fill(hub, ref, values={"approach": "By road."}, figures={"approach": svg_fig("Depot")})
    assert words(inside(hub, data_of(hub, ref), "approach")) == "By road."
