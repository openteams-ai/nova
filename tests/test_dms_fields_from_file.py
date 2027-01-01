"""A document's file is the one source of its fill-in fields (dms 71): the record keeps no copy of what the file says (no
``to_fill``, no ``prefilled``), where Nova's words came from is read from the history, and the fill-in form reads the file each
time it is shown. Every file is a few invented bytes built in code."""
import io
import re
import zipfile

import pytest

from conftest import M, item_for
from dmstree import decide, doc, read, ref, release, space, status
from nova import list_actions
from test_dms_required_fields import (dlib, dms, docs_of, edit_file, file_of, filled_by_a_member, made, sources)  # noqa: F401 - dms: a fixture
from test_dms_pptx_fill import deck, para as slide_para, shape
from test_dms_templates import docx, fake, para, sdt  # noqa: F401 - fake: a Collabora that reads and fills
from test_dms_xlsx_fill import book
from test_module_workflows import open_run

WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def brief(h, *paragraphs) -> str:
    """A draft by hand with a Word file of the fields given (Client and Theme, both empty, when none are)."""
    body = paragraphs or (para("Client: ", sdt(1, "client", "Client")), para("Theme: ", sdt(2, "theme", "Theme")))
    return ref(doc(h, "sam", "Brief", space(h, "Work"), ("Brief.docx", docx(*body))))


def save(h, ref_: str, *paragraphs, who: str = "sam") -> None:
    """A new version of the file and nothing else, as a save from the office editor makes one."""
    member = M(h, who)
    h.update_record(member, ref_, {"file": h.add_file(member, "Document", docx(*paragraphs), "Brief.docx", WORD)})


def filled(n, tag, title, words):
    """A content control holding words of its own."""
    return (f'<w:sdt><w:sdtPr><w:alias w:val="{title}"/><w:tag w:val="{tag}"/><w:id w:val="{n}"/><w:text/></w:sdtPr>'
            f'<w:sdtContent><w:r><w:t>{words}</w:t></w:r></w:sdtContent></w:sdt>')


def words_of(h, ref_: str) -> dict:
    return dlib(h).package_fields.held_words(file_of(h, ref_), "docx")


def open_fill(h, ref_: str):
    """A Fill in its fields started by sam and taken: the item."""
    sam = M(h, "sam")
    run = h.engine.start(sam, "dms-document-fill", record=ref_)
    item = item_for(h, run, "supply")
    h.engine.claim(sam, item)
    return run, item


def test_a_field_filled_in_the_file_alone_counts_as_filled_for_the_card_the_warning_and_the_offer(dms, fake):
    """Undo: keep a flag on the record that only Nova's own writes clear, and OR it in: all three still say fields are left."""
    fake()
    h = dms
    d = brief(h)
    mod = next(m for m in h.pack.modules if m.id == "dms").module
    asked = {"run": {"record": d}, "by": {"id": "sam"}}
    h.records.update("Document", d.split("/")[1], {**read(h, d), "to_fill": True})   # a flag an older version left: nothing reads it

    def said():
        return (list_actions.worked_out(h, M(h, "sam"), "dms.fields-to-fill", d)["rows"],
                mod.provide_still_to_fill(h.engine, {"record": d}, None, M(h, "amara")),
                mod.lib.templates.fill_start_guard({}, asked, hub=h))
    card, warned, refused = said()
    assert card and warned and refused == []
    save(h, d, para("Client: ", filled(1, "client", "Client", "Acme (invented)")), para("Theme: ", filled(2, "theme", "Theme", "Depot")))
    card, warned, refused = said()
    assert card == [] and warned == [] and "no fields still to fill" in refused[0]


def test_making_and_filling_a_document_keeps_no_copy_of_its_fields_on_the_record(dms, fake):
    """Undo: write to_fill or prefilled on make or fill."""
    fake()
    h = dms
    pkg = made(h, values={"client": "Acme (invented)"})
    cover = docs_of(h, pkg)["Cover letter"][0]
    filled_by_a_member(h, pkg, {"theme": []}, {"theme": "Moving the depot"})
    run, item = open_fill(h, cover)
    h.engine.complete(M(h, "sam"), item, {"lead": "Sam"})
    for _, record in docs_of(h, pkg).values():
        assert "to_fill" not in record and "prefilled" not in record
    assert h.record_type("Document").field("to_fill") is None and h.record_type("Document").field("prefilled") is None


def test_filled_from_comes_from_the_history_and_goes_once_a_person_edits_the_field(dms, fake):
    """Undo: say the history's source whatever the file holds now."""
    fake()
    h = dms
    pkg = made(h)
    cover, _ = filled_by_a_member(h, pkg, {"client": ["DOC-12"]}, {"client": "Acme (invented)"})
    wrote = [e["data"]["wrote"] for e in h.db.events.find({"subject": cover, "action": "record.updated"}) if e["data"].get("wrote")]
    assert [w["fields"]["client"]["from"] for w in wrote] == ["DOC-12"] and wrote[0]["blob"] == read(h, cover)["file"]["blob"]
    assert set(sources(h, cover)) == {"client"}
    edit_file(h, cover, b"Acme (invented)", b"Edited by hand")
    assert sources(h, cover) == {}


def test_the_form_starts_each_box_with_the_files_words_and_asks_the_unfilled_first(dms, fake):
    """Undo: give a box no default, or keep the file's order."""
    fake()
    h = dms
    d = brief(h, para("Client: ", filled(1, "client", "Client", "Acme (invented)")), para("Theme: ", sdt(2, "theme", "Theme")))
    run, item = open_fill(h, d)
    form = [f for f in h.engine.context(M(h, "sam"), item)["fields"] if not f.get("hidden")]
    assert [(f["name"], f.get("default"), f.get("group")) for f in form] == [
        ("theme", None, None), ("client", "Acme (invented)", "Already filled")]
    from nova.web.server import App
    from test_web import token
    page = App(h, dev=False).handle("GET", f"/items/{item}/answer", {"authorization": f"Bearer {token(h, 'sam')}"}, b"")[2].decode()
    before, folded = page.split('<details class="field-group"><summary>Already filled</summary>', 1)
    assert 'name="theme"' in before and 'name="client"' not in before and 'name="client"' in folded and '>Acme (invented)</textarea>' in folded
    assert f'type="hidden" name="shown_file" value="{read(h, d)["file"]["blob"]}"' in page


def test_the_form_reads_the_file_when_it_is_shown_and_a_box_sent_back_unchanged_writes_nothing(dms, fake):
    """Undo: read the fields once when the run starts, or write every value sent."""
    fake()
    h = dms
    d = brief(h)
    run, item = open_fill(h, d)
    save(h, d, para("Client: ", filled(1, "client", "Client", "Written since (invented)")), para("Theme: ", sdt(2, "theme", "Theme")))
    form = {f["name"]: f for f in h.engine.context(M(h, "sam"), item)["fields"]}
    assert form["client"]["default"] == "Written since (invented)"
    blob = read(h, d)["file"]["blob"]
    h.engine.complete(M(h, "sam"), item, {"client": "Written since (invented)", "theme": "", "shown_file": blob})
    assert h.engine.run(run["id"])["status"] == "completed" and read(h, d)["file"]["blob"] == blob


def test_a_field_changed_in_the_file_after_the_form_was_shown_is_named_and_not_written_over(dms, fake):
    """Undo: write what was sent whatever the file holds now."""
    fake()
    h = dms
    d = brief(h)
    run, item = open_fill(h, d)
    shown = {f["name"]: f.get("default") for f in h.engine.context(M(h, "sam"), item)["fields"]}["shown_file"]
    save(h, d, para("Client: ", filled(1, "client", "Client", "From the editor (invented)")), para("Theme: ", sdt(2, "theme", "Theme")))
    h.engine.complete(M(h, "sam"), item, {"client": "From the form (invented)", "theme": "Depot", "shown_file": shown})
    assert words_of(h, d) == {"client": "From the editor (invented)", "theme": "Depot"}
    assert h.engine.run(run["id"])["status"] == "completed"
    told = [i for i in h.db.items.find({}) if "Not written, because the file was changed" in str(i)]
    assert told and "Client" in str(told[0]) and told[0]["assignee"] == "sam"
    assert any("Client" in str(e.get("data")) and "Not written" in str(e.get("data")) for e in h.db.events.find({"subject": d}))


def test_a_field_of_several_paragraphs_keeps_them_through_the_form(dms, fake):
    """Undo: read a field's words run together (``c.shown``) instead of ``held_text``."""
    fake()
    h = dms
    block = ('<w:sdt><w:sdtPr><w:alias w:val="Client"/><w:tag w:val="client"/><w:id w:val="1"/></w:sdtPr><w:sdtContent>'
             + para("First  part.") + para("Second part.") + para("Third part.") + "</w:sdtContent></w:sdt>")
    d = brief(h, block, para("Theme: ", sdt(2, "theme", "Theme")))
    words = "First part.\nSecond part.\nThird part."
    run, item = open_fill(h, d)
    form = {f["name"]: f for f in h.engine.context(M(h, "sam"), item)["fields"]}
    assert form["client"]["default"] == words and form["client"]["type"] == "text"
    blob = read(h, d)["file"]["blob"]   # sent back as a browser sends a textarea
    h.engine.complete(M(h, "sam"), item, {"client": words.replace("\n", "\r\n"), "theme": "", "shown_file": blob})
    assert read(h, d)["file"]["blob"] == blob

    run, item = open_fill(h, d)
    h.engine.complete(M(h, "sam"), item, {"client": words.replace("Second", "Middle"), "theme": "", "shown_file": blob})
    assert h.engine.run(run["id"])["status"] == "completed"
    assert words_of(h, d)["client"] == "First part.\nMiddle part.\nThird part."
    xml = zipfile.ZipFile(io.BytesIO(file_of(h, d))).read("word/document.xml").decode()
    assert re.findall(r"<w:p>.*?<w:t[^>]*>([^<]*part\.)</w:t>.*?</w:p>", xml) == ["First part.", "Middle part.", "Third part."]


def test_a_slide_s_paragraphs_and_a_cell_s_lines_are_kept_through_the_box(dms):
    """Undo: flatten a presentation's or a workbook's words to one line in ``held_words``."""
    lib = dlib(dms)
    held, templates = lib.package_fields.held_words, lib.templates
    deck_ = deck([shape("fill_summary", slide_para("One."), "<a:p/>", slide_para("Two."))])
    cells = lib.xlsx_fill.fill(book(), {"client": "North depot\nSouth depot"})
    for data, ext, tag, words, write in ((deck_, "pptx", "summary", "One.\n\nTwo.", templates.fill_slides),
                                         (cells, "xlsx", "client", "North depot\nSouth depot", templates.fill_sheet)):
        assert held(data, ext)[tag] == words
        assert write(data, {tag: words.replace("\n", "\r\n")}) == data
        assert held(write(data, {tag: words.replace("o", "0")}), ext)[tag] == words.replace("o", "0")
    (spec,) = [f for f in templates.read_sheet_fields(cells, True)["form"] if f["name"] == "client"]
    assert spec["type"] == "text" and spec["default"] == "North depot\nSouth depot"   # a one-line input would drop the break


def test_words_too_long_for_their_box_are_not_cut_into_it(dms, fake):
    fake()
    h = dms
    long = "word " * 200
    d = brief(h, para("Client: ", filled(1, "client", "Client", long)), para("Theme: ", sdt(2, "theme", "Theme")))
    run, item = open_fill(h, d)
    client = next(f for f in h.engine.context(M(h, "sam"), item)["fields"] if f["name"] == "client")
    if client["type"] == "string":   # one line takes 500 characters
        assert "default" not in client and "more than 500 characters" in client["help"]
    else:
        assert client["default"] == long.strip()


def test_the_upgrade_takes_the_old_copies_off_and_a_signature_still_covers_an_approved_document(dms):
    """A document approved while it held to_fill (a note) stays covered once the type drops it, and the upgrade removes it; a
    draft also loses prefilled, a document past draft keeps what its signature covered. Undo: leave ``dropped_notes`` out."""
    h = dms
    mod = next(m for m in h.pack.modules if m.id == "dms").module
    signed, plain = brief(h), brief(h)
    for r in (signed, plain):
        h.records.update("Document", r.split("/")[1], {**read(h, r), "to_fill": True, "prefilled": "client\tDOC-12"})
    h.update_record(M(h, "sam"), signed, {"change_summary": "First issue (invented).", "status": "review"})
    item = item_for(h, open_run(h, "dms-document", signed), "approve")
    h.engine.claim(M(h, "amara"), item)
    h.engine.decide(M(h, "amara"), item, "approve")
    assert status(h, signed) == "released"
    before = [s["current"] for s in h.signatures(M(h, "amara"), signed)]
    assert before and all(before)
    assert mod.UPGRADES["dms-71-fields-from-file"] is mod.upgrade_fields_from_file
    covered = h.record_digest(M(h, "amara"), signed)   # what a signature on it covers: not the note the type dropped
    h.upgrade_state = {}
    got = mod.upgrade_fields_from_file(h, {"id": "hub", "kind": "automation", "name": "Nova"})
    assert got["documents_cleared"] == 2 and got["more"] is False
    assert "to_fill" not in read(h, signed) and read(h, signed)["prefilled"] == "client\tDOC-12"
    assert "to_fill" not in read(h, plain) and "prefilled" not in read(h, plain)
    assert [s["current"] for s in h.signatures(M(h, "amara"), signed)] == before
    assert h.record_digest(M(h, "amara"), signed) == covered


def test_a_kind_that_still_narrows_a_dropped_note_adds_no_field():
    """An organization's own kind of Document written before dms 71 says to_fill is not shown: it loads, with no such field."""
    from nova import schema
    parent = schema.parse('{"id": "Paper", "scheme": "documents", "dropped_notes": ["to_fill"], "field": [{"name": "title", "type": "string"}]}')
    kind = schema.parse('{"id": "Memo", "extends": "Paper", "field": [{"name": "to_fill", "show": false}]}', parent=parent)
    assert kind.field("to_fill") is None and kind.dropped_notes == ("to_fill",)
