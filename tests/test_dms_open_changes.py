"""No approval while a tracked change an agent made is open in the file (#491): what ``modules/dms/lib/openchanges.py`` reads in a Word
file and an OpenDocument text, the gate ``dms-agent-changes-settled`` on a document's and a package's ways out, and the card on the
record's page. Every file is a few invented bytes built in code."""
import dataclasses
import io
import json
import zipfile
from pathlib import Path

import pytest

from conftest import M, item_for
from dmslib import collabora as cool, lib, of, opened
from dmstree import decide, doc, folder, open_run, package, read, ref, revise_document, space, status
from nova import list_actions, screens
from nova.hub import Invalid
from test_dms_required_fields import dms  # noqa: F401 - a fixture
from test_dms_templates import docx, para
from test_module_added_pages import _get
from test_web import call, follow, server, token  # noqa: F401 - server is a fixture

MODULES = Path(__file__).resolve().parents[1] / "modules"
AGENT, PERSON = "Drafting agent", "Sarah Martin"
MIME = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "odt": "application/vnd.oasis.opendocument.text",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
changes_in = lib.openchanges.changes_in


# -------------------------------------------------------------------------------------------------- files built in code
def by(who: str, at: str = "2026-11-20T09:00:00Z") -> str:
    return f'w:id="7" w:author="{who}" w:date="{at}"'


def ins(who: str, *words: str, at: str = "2026-11-20T09:00:00Z") -> str:
    return "".join(f"<w:ins {by(who, at)}><w:r><w:t>{w}</w:t></w:r></w:ins>" for w in words)


def dele(who: str, words: str) -> str:
    return f"<w:del {by(who)}><w:r><w:delText>{words}</w:delText></w:r></w:del>"


def plain(words: str) -> str:
    return f"<w:r><w:t>{words}</w:t></w:r>"


def text(*who: str) -> bytes:
    """A Word file in which each of ``who`` replaced a word (two changes each), with words nobody changed between them."""
    return docx(*[para(plain("Visitors sign in "), dele(w, "at noon"), ins(w, "at the desk"), plain(" and out.")) for w in who], para("The end."))


def odt(*who: str, body: str = "", styles: str = "", after: str = "") -> bytes:
    T = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    ns = f'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="{T}" xmlns:dc="http://purl.org/dc/elements/1.1/"'
    changed = "".join(f'<text:changed-region text:id="c{i}"><text:insertion><office:change-info><dc:creator>{w}</dc:creator>'
                      f'<dc:date>2026-11-20T09:00:00</dc:date></office:change-info></text:insertion></text:changed-region>' for i, w in enumerate(who))
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("mimetype", MIME["odt"])
        z.writestr("content.xml", f"<office:document-content {ns}><office:body><office:text><text:tracked-changes>{changed}{body}"
                                  f"</text:tracked-changes><text:p>Visitors sign in.</text:p>{after}</office:text></office:body></office:document-content>")
        if styles:
            z.writestr("styles.xml", f"<office:document-styles {ns}>{styles}</office:document-styles>")
    return b.getvalue()


# ---------------------------------------------------------------------------------------------------- what a file says
def test_a_word_file_says_who_made_each_change_that_is_open():
    assert changes_in(text(AGENT, PERSON), "docx") == [AGENT, AGENT, PERSON, PERSON]
    assert changes_in(docx(para("Settled.")), "docx") == []


def test_one_change_over_several_runs_and_paragraphs_is_one():
    whole = para(ins(AGENT, "Ring ", "the bell")) + para(ins(AGENT, "and wait."))
    assert changes_in(docx(whole, para("The end.")), "docx") == [AGENT]
    assert changes_in(docx(para(ins(AGENT, "Ring"), plain(" the bell "), ins(AGENT, "twice"))), "docx") == [AGENT, AGENT]   # words between
    assert changes_in(docx(para(ins(AGENT, "Ring"), ins(PERSON, " twice"), ins(AGENT, " more", at="2026-11-20T10:00:00Z"))), "docx") == [AGENT, PERSON, AGENT]


def test_a_change_of_format_over_several_runs_is_one():
    bold = f"<w:r><w:rPr><w:b/><w:rPrChange {by(AGENT)}><w:rPr/></w:rPrChange></w:rPr><w:t>Ring</w:t></w:r>"
    assert changes_in(docx(para(bold, bold)), "docx") == [AGENT]
    assert changes_in(docx(para(bold, plain(" the bell "), bold)), "docx") == [AGENT, AGENT]


def test_changes_in_a_header_and_a_footnote_count_and_a_second_rendering_does_not():
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    more = {"word/header1.xml": f"<w:hdr {W}>{para(ins(AGENT, 'Draft'))}</w:hdr>",
            "word/footnotes.xml": f"<w:footnotes {W}>{para(ins(PERSON, 'See the plan'))}</w:footnotes>",
            "word/comments.xml": f"<w:comments {W}>{para(ins(AGENT, 'a comment is no text of the document'))}</w:comments>"}
    assert sorted(changes_in(docx(para("Body."), extra=more), "docx")) == [AGENT, PERSON]
    twice = '<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"><mc:Choice>{0}</mc:Choice><mc:Fallback>{0}</mc:Fallback>' \
            '</mc:AlternateContent>'.format(para(plain("In a box: "), ins(AGENT, "ring"), plain(".")))
    assert changes_in(docx(twice), "docx") == [AGENT]


def test_the_place_of_an_agents_comment_is_no_change():
    """Collabora marks a comment put in while changes are tracked as an insertion with nothing in it."""
    empty = f'<w:ins {by(AGENT)}><w:r><w:rPr></w:rPr></w:r></w:ins>'
    assert changes_in(docx(para(plain("Badges"), empty, plain(" are returned."))), "docx") == []
    new_line = f"<w:p><w:pPr><w:rPr><w:ins {by(AGENT)}/></w:rPr></w:pPr></w:p>"   # a paragraph put in is one, and holds no words either
    assert changes_in(docx(para("One."), new_line, para("Two.")), "docx") == [AGENT]
    marks = '<text:p>Badges<text:change-start text:change-id="c0"/>{}<text:change-end text:change-id="c0"/> are returned.</text:p>'
    note = "<office:annotation><dc:creator>Drafting agent</dc:creator><text:p>The same day?</text:p></office:annotation>"
    assert changes_in(odt(AGENT, after=marks.format(note)), "odt") == []
    assert changes_in(odt(AGENT, after=marks.format(note + "twice")), "odt") == [AGENT]
    assert changes_in(odt(AGENT, after=marks.format("</text:p><text:p>")), "odt") == [AGENT]


def test_an_opendocument_text_lists_its_changes():
    note = ('<text:changed-region text:id="d"><text:deletion><office:change-info><dc:creator>{}</dc:creator></office:change-info><text:p>gone'
            '<office:annotation><dc:creator>{}</dc:creator></office:annotation></text:p></text:deletion></text:changed-region>').format(PERSON, AGENT)
    assert changes_in(odt(AGENT, AGENT, body=note), "odt") == [AGENT, AGENT, PERSON]   # not who wrote a comment in the words that went
    head = '<text:tracked-changes><text:changed-region text:id="h"><text:insertion><office:change-info><dc:creator>{}</dc:creator>' \
           '</office:change-info></text:insertion></text:changed-region></text:tracked-changes>'.format(AGENT)
    assert changes_in(odt(styles=head), "odt") == [AGENT]
    assert changes_in(odt(), "odt") == []


def test_a_workbook_has_none_and_a_file_that_cannot_be_read_is_said_to_be_so(monkeypatch):
    assert changes_in(b"anything", "xlsx") == [] and changes_in(b"anything", "pptx") == []
    assert changes_in(b"not a zip", "docx") is None
    assert changes_in(odt(AGENT), "docx") is None                                                    # no main part of its kind
    assert changes_in(docx(para("x"), extra={"word/header1.xml": "<w:hdr"}), "docx") is None         # a part of it is broken
    monkeypatch.setattr(lib.filecomments.filetext, "MAX_XML", 40)
    assert changes_in(text(AGENT), "docx") is None                                                   # more than is read of any file


def test_every_way_to_review_and_approval_of_a_document_or_package_names_the_gate():
    gated = {(p.stem, e["id"]) for p in MODULES.glob("dms/workflows/*.json") for e in json.loads(p.read_text()).get("edge") or []
             if {"gate": "dms-agent-changes-settled"} in e.get("gates", [])}
    assert gated == {("dms-document", "send"), ("dms-document", "approve"), ("dms-package", "send"), ("dms-package", "approve")}


# ---------------------------------------------------------------------------------------------------- a document's moves
def agent_of(h) -> dict:
    return h.db.members.find({"kind": "agent"}, sort=[("id", 1)])[0]


def a_doc(h, data: bytes, ext: str = "docx", **more) -> str:
    return ref(doc(h, "sam", "Visitors", ref(space(h, "Work")), (f"Visitors.{ext}", data), **more))


def replace(h, r: str, data: bytes, ext: str = "docx") -> None:
    sam = M(h, "sam")
    h.update_record(sam, r, {"file": h.add_file(sam, "Document", data, f"Visitors.{ext}", MIME[ext])})


def send(h, r: str):
    return h.update_record(M(h, "sam"), r, {"status": "review", "change_summary": "First issue"})


def words_of(call, *args) -> str:
    with pytest.raises(Invalid) as e:
        call(*args)
    return str(e.value)


@pytest.mark.parametrize("build, ext, said", [(text, "docx", "2 tracked changes an agent made are still open in its file: a person has to accept or reject each of them first"),
                                              (odt, "odt", "a tracked change an agent made is still open in its file: a person has to accept or reject it first")])
def test_a_document_is_not_sent_for_review_until_a_person_settled_an_agents_changes(dms, build, ext, said):  # noqa: F811
    h, name = dms, agent_of(dms)["name"]
    r = a_doc(h, build(name, PERSON), ext)
    before = read(h, r)
    no = words_of(send, h, r)
    assert said in no and name not in no and "Visitors" not in no
    assert read(h, r) == before
    replace(h, r, build(PERSON), ext)   # a person's own hold nothing back
    send(h, r)
    assert status(h, r) == "review"


def test_the_changes_of_an_agent_switched_off_since_still_count(dms):  # noqa: F811
    h, agent = dms, agent_of(dms)
    r = a_doc(h, text(agent["name"]))
    h.db.members.set(agent["id"], {"status": "disabled"})
    assert "2 tracked changes" in words_of(send, h, r)


def test_a_document_in_review_with_an_agents_change_open_is_returned_not_approved(dms, monkeypatch):  # noqa: F811
    h = dms
    r = a_doc(h, text(agent_of(h)["name"]))
    with monkeypatch.context() as before:   # sent for review before anything held it back
        before.setitem(h.pack.gates, "dms.agent-changes-settled", lambda record, settings: True)
        send(h, r)
    signed = h.db.events.count({"signed": {"$ne": None}})
    assert "2 tracked changes" in words_of(lambda: decide(h, r, "approve", workflow="dms-document"))
    assert status(h, r) == "review" and h.db.events.count({"signed": {"$ne": None}}) == signed
    i = item_for(h, open_run(h, "dms-document", r), "approve")
    h.engine.decide(M(h, "amara"), i, "return", "Settle the agent's changes first")
    assert status(h, r) == "draft"


def test_what_an_open_editor_has_saved_is_what_the_move_is_judged_by(dms):  # noqa: F811
    """Settled on the screen and not yet a version: the move makes it one, so nobody is asked to save and wait first."""
    h, name = dms, agent_of(dms)["name"]
    w = opened(h, cool.Collabora("http://127.0.0.1:1", "http://127.0.0.1:1"))

    def typed(r: str, data: bytes) -> None:
        att = read(h, r)["file"]
        sess = w._session(w.file_id(r, "file", att["blob"]), r, "file", att["blob"], att)
        new = h.add_file(M(h, "sam"), "Document", data, "Visitors.docx", MIME["docx"])
        w.db.update({"_id": sess["_id"]}, {"$set": {"working": new["blob"], "editors": ["sam"]}})
    r = a_doc(h, text(name))
    typed(r, docx(para("All settled.")))
    send(h, r)
    assert status(h, r) == "review" and changes_in(h.db.get_file(read(h, r)["file"]["blob"])[0], "docx") == []
    r = a_doc(h, docx(para("Nothing open.")))
    typed(r, text(name))
    assert "2 tracked changes" in words_of(send, h, r)


def test_a_file_that_cannot_be_read_holds_back_only_what_an_agent_has_written_in(dms):  # noqa: F811
    h, agent = dms, agent_of(dms)
    r = a_doc(h, b"locked with a password")
    send(h, r)
    assert status(h, r) == "review"
    r = a_doc(h, b"locked with a password, again")
    h.db.record_versions.update({"type": "Document", "id": r.split("/")[1]}, {"$set": {"authors": ["sam", agent["id"]]}})
    assert "its file cannot be read here, and an agent has written in it" in words_of(send, h, r)


# ----------------------------------------------------------------------------------------------------------- a package
def a_package(h, *files: bytes) -> tuple[str, list[str]]:
    p = package(h, "Harbour bid", ref(space(h, "Work")))
    inside = folder(h, "sam", "Volume 1", p)
    return ref(p), [ref(doc(h, "sam", f"Part {i}", inside, (f"Part {i}.docx", x))) for i, x in enumerate(files, 1)]


def test_a_package_waits_for_the_changes_in_every_document_it_holds(dms):  # noqa: F811
    h, name = dms, agent_of(dms)["name"]
    p, docs = a_package(h, text(name), text(PERSON), text(name, name))
    go = lambda: h.update_record(M(h, "sam"), p, {"status": "review"})   # noqa: E731
    assert "6 tracked changes an agent made are still open in 2 of its documents: " in (no := words_of(go)) and "Part" not in no
    replace(h, docs[2], docx(para("Settled.")))
    assert "2 tracked changes an agent made are still open in one of its documents: " in words_of(go)
    replace(h, docs[0], docx(para("Settled.")))
    go()
    assert status(h, p) == "review"


# --------------------------------------------------------------------------------------------------------- the page
def card(h, who: str, r: str) -> list[tuple]:
    """The rows of the card beside the page of ``r`` as ``who`` has it: ``(what it says, the document it is in, its mark)``."""
    got = list_actions.worked_out(h, M(h, who), "dms.open-changes", r)
    assert got.get("notes") == (["Each is accepted or rejected in the document itself."] if got["rows"] else [])
    return [(x["cells"][1], (x["cells"][0] or {}).get("ref"), x["tone"] or "") for x in got["rows"]]


def test_the_records_page_says_how_many_are_open_and_whose(dms, server):  # noqa: F811
    h, name = dms, agent_of(dms)["name"]
    r = a_doc(h, text(PERSON, PERSON, name))
    tok = token(h, "sam")
    assert "dms.open-changes" in follow(server, f"/records/{r}", tok)[1]
    shown = call(server, "GET", f"/listed/screen/dms-document-beside/dms.open-changes?of={r}&part=first", tok)[1]
    assert f'<span class="loz moved">{name}: 2 changes</span>' in shown and f"<li>{PERSON}: 4 changes</li>" in shown   # the agent's is marked
    assert card(h, "sam", r) == [(f"{name}: 2 changes", None, "attention"), (f"{PERSON}: 4 changes", None, "")]
    assert card(h, "sam", a_doc(h, odt(PERSON, ""), "odt")) == [("Someone the file does not name: 1 change", None, ""), (f"{PERSON}: 1 change", None, "")]
    assert card(h, "sam", a_doc(h, docx(para("Settled.")))) == []


def test_a_packages_page_says_in_which_of_its_documents_and_only_of_those_the_reader_may_see(dms, monkeypatch):  # noqa: F811
    h, name = dms, agent_of(dms)["name"]
    p, docs = a_package(h, text(name, PERSON), docx(para("Settled.")), text(PERSON))
    assert card(h, "sam", p) == [("2 changes by an agent, 2 changes by people", docs[0], "attention"), ("2 changes by people", docs[2], "")]
    assert "dms.open-changes" in _get(h, "sam", f"/records/{p}")
    kept = type(h).kept_from
    monkeypatch.setattr(type(h), "kept_from", lambda self, member, r, *a, **k: r == docs[0] or kept(self, member, r, *a, **k))
    assert card(h, "sam", p) == [("2 changes by people", docs[2], "")]


def test_a_page_with_no_change_open_asks_for_none(dms):  # noqa: F811
    h = dms
    asks = lambda r, who="sam": "dms.open-changes" in _get(h, who, f"/records/{r}")
    assert not asks(ref(folder(h, "sam", "Empty", space(h, "Work"))))
    assert not asks(a_doc(h, docx(para("Settled."))))
    assert asks(a_doc(h, text(PERSON)))


def test_a_card_beside_any_record_holds_lists_of_actions_and_nothing_else(dms):  # noqa: F811
    h = dms
    source = lambda fields: json.dumps({"id": "anywhere", "title": "Anywhere", "for": "Record", "shows": True, "tab": [{"fields": fields}]})
    asked = {"widget": "list", "action": "dms.open-changes"}
    assert h.check_screen(screens.parse(source([asked]))) == []
    for held in (["title"], [{"widget": "list", "type": "Document"}], [{"widget": "list", "action": "dms.fields-to-fill"}]):
        assert h.check_screen(screens.parse(source(held))), held


def test_its_approver_is_told_of_the_call_and_code_that_reaches_it_by_another_name_is_not(dms):  # noqa: F811
    h = dms
    page = _get(h, "rana", "/actions/dms.open-changes")
    assert "how many tracked changes are open" in page and "the page of any record" in page
    brought = h.action("dms.open-changes")[0]
    assert brought.asks_changes()
    aliased = dataclasses.replace(brought, code="def run(input, nova):\n    ask = nova.changes\n    return {'rows': [], 'notes': [str(ask())]}\n")
    assert not aliased.asks_changes()


def test_who_is_shown_the_revision_in_force_is_not_told_of_changes_in_the_draft_beside_it(dms):  # noqa: F811
    h, name = dms, agent_of(dms)["name"]
    r = a_doc(h, docx(para("Settled.")))
    h.update_record(M(h, "sam"), r, {"status": "review"})
    decide(h, r, "approve", "amara", workflow="dms-document")
    revise_document(h, r)
    replace(h, r, text(name))
    assert card(h, "sam", r) == [(f"{name}: 2 changes", None, "attention")]
    assert card(h, "liam", r) == []
    assert "dms.open-changes" in _get(h, "sam", f"/records/{r}") and "dms.open-changes" not in _get(h, "liam", f"/records/{r}")
