"""An ``@name`` in a comment of a spreadsheet or a presentation tells the person named (#75, phase 2b). Collabora writes no
link and no reply in these comments, only the words the person typed, so the name is read against the members the editor
offers for the record. The files in ``tests/data/file-comments/code-sheets-mentions*`` were made by Collabora CODE 26.04
(two authors, "Avery Tremblay" and "Tom Wilson", invented); ``-resaved`` is the same file after another session saved it. The
deck is of 26.04.5, with its comments in PowerPoint's older form and its newer one; since 26.04.7 only the newer is written."""

import io
import json
import pathlib
import re
import zipfile

import pytest

from conftest import M, make_doc, scheme_write
from dmslib import SCRIPT, collabora as cool, filecomments, opened
from nova.hub import member_ref
from nova.web.server import App

from test_office import _page, docs, mock_cool  # noqa: F401 - the fixtures of the office tests
from test_office_comments import _kept, _notices

DATA = pathlib.Path(__file__).parent / "data" / "file-comments"
KINDS = ("xlsx", "ods", "pptx", "odp")
PART = {"xlsx": "xl/comments1.xml", "ods": "content.xml", "pptx": "ppt/comments/comment1.xml", "odp": "content.xml"}
AGENT = "scribe-agent"
LOEXT = "urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0"


def _fixture(ext: str, resaved: bool = False) -> bytes:
    return (DATA / f"code-sheets-mentions{'-resaved' if resaved else ''}.{ext}").read_bytes()


def _rewrite(data: bytes, ext: str, change) -> bytes:
    """``data`` with ``change`` applied to the text of the part that holds its comments."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for i in src.infolist():
            body = src.read(i)
            if i.filename == PART[ext]:
                body = change(body.decode()).encode()
            dst.writestr(i, body)
    return out.getvalue()


def _rewrite_part(data: bytes, part: str, old: str, new: str) -> bytes:
    """``data`` with ``old`` replaced by ``new`` in the text of one named part."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for i in src.infolist():
            body = src.read(i)
            if i.filename == part:
                assert old in body.decode(), "nothing to change"
                body = body.decode().replace(old, new).encode()
            dst.writestr(i, body)
    return out.getvalue()


def _say(data: bytes, ext: str, old: str, new: str) -> bytes:
    got = _rewrite(data, ext, lambda s: s.replace(old, new))
    assert got != data, "nothing to change"
    return got


@pytest.fixture
def sheets(docs):
    """Whom the files mention exist: Sarah Martin (jo) and Avery Tremblay (liam); the saver is Rana Haddad."""
    hub, _, _ = docs
    for mid, name in (("jo", "Sarah Martin"), ("liam", "Avery Tremblay")):
        hub.db.members.update({"_id": mid}, {"$set": {"name": name}})
    return hub, opened(hub, cool.Collabora("http://127.0.0.1:9", "http://hub.test"))


def _record(hub, ext: str, data: bytes) -> tuple[str, str]:
    """A draft whose file is ``data`` before its comments were written: their words differ (no "@"), so the first save,
    which takes the comments already in the version before it as sent (``Wopi._baseline``), tells what ``data`` adds."""
    rana = M(hub, "rana")
    before = _rewrite(data, ext, lambda xml: xml.replace("@", "at "))
    att = hub.add_file(rana, "Document", before, f"Plan.{ext}", cool.mime_of(ext))
    rec = make_doc(hub, rana, {"title": f"Plan {ext}", "number": f"SOP-9{KINDS.index(ext)}", "status": "draft", "file": att})
    return f"Document/{rec['id']}", att["blob"]


def _unmatched(hub, ref):
    return hub.db.events.find({"action": "mention.unmatched", "subject": ref})


# ------------------------------------------------------------------------------------------ reading the files
@pytest.mark.parametrize("ext", KINDS)
def test_the_comments_of_a_file_collabora_wrote_are_read_with_author_and_words(ext):
    got = filecomments.comments_in(_fixture(ext), ext)
    assert [(c["author"], c["text"], c["links"], c["parent"]) for c in got] == [
        ("Avery Tremblay", "@Sarah Martin please check the quantity", [], ""),
        ("Tom Wilson", "@Avery Tremblay and @Sarah Martin, ok for Friday?", [], "")]
    assert all(len(c["key"]) == 16 and c["sent_key"] != c["key"] for c in got)
    # another save by Collabora renumbers its own ids but changes no key
    assert [c["sent_key"] for c in filecomments.comments_in(_fixture(ext, True), ext)] == [c["sent_key"] for c in got]


def test_one_list_names_the_kinds_whose_comments_are_read():
    assert set(filecomments.READ_KINDS) == {"docx", "odt", *KINDS}
    for ext in filecomments.READ_KINDS:
        assert filecomments.reads(ext) and filecomments.reads(ext.upper())
    for ext in ("doc", "rtf", "txt", "xls", "ppt", "csv", ""):
        assert not filecomments.reads(ext) and filecomments.comments_in(_fixture("xlsx"), ext) == []


def test_a_name_is_read_against_the_offered_members_longest_first_and_unmatched_says_why():
    people = [{"id": "s", "name": "Sarah"}, {"id": "sm", "name": "Sarah Martin"}, {"id": "t1", "name": "Tom Wilson"},
              {"id": "t2", "name": "tom  wilson"}]
    named = filecomments.named
    assert named("@Sarah Martin, see @sarah.", people) == (["sm", "s"], [])
    assert named("@Sarah Martinez", people) == (["s"], [])  # a name ends at a word end: this is Sarah, then a word
    assert named("@Tom Wilson", people) == ([], ["several"])  # two people of the one name
    assert named("@Zed Nobody and a@Sarah and @ alone and @", people) == ([], ["none"])  # an address is no mention
    assert named("no one", people) == ([], [])
    assert named("@Sarah Martin-Smith", people) == (["sm"], [])  # "-" ends a name: Sarah Martin, when no Martin-Smith exists


def test_a_name_is_compared_composed_and_with_the_curly_apostrophe_read_as_straight():
    people = [{"id": "j", "name": "Jos\u00e9 Roy"}, {"id": "l", "name": "Liam O'Brien"}]
    assert filecomments.named("@Jose\u0301 Roy", people) == (["j"], [])  # e + combining acute reads as the one letter
    assert filecomments.named("@Liam O\u2019Brien", people) == (["l"], [])


def test_an_at_flood_in_one_comment_is_read_only_as_far_as_the_links_cap():
    ids, unmatched = filecomments.named("@x " * 2000, [{"id": "a", "name": "A"}])
    assert ids == [] and unmatched == ["none"] * filecomments.MAX_LINKS


def test_the_kind_is_read_whatever_its_case():
    assert len(filecomments.comments_in(_fixture("xlsx"), "XLSX")) == 2


# ------------------------------------------------------------------------------------------ a save Nova keeps
@pytest.mark.parametrize("ext", KINDS)
def test_a_mention_in_a_comment_tells_the_person_once_and_a_second_save_does_not(sheets, ext):
    hub, w = sheets
    ref, blob = _record(hub, ext, _fixture(ext))
    after = _kept(w, hub, ref, blob, "rana", _fixture(ext))
    assert (len(_notices(hub, "jo")), len(_notices(hub, "liam"))) == (2, 1)  # Sarah in both comments, Avery in one
    one = [r for r in _notices(hub, "liam")][0]
    assert one["by"] == "rana" and one["file"] == f"Plan.{ext}" and one["field"] == "file" and one["comment"]
    assert one["quote"].startswith("@Avery Tremblay and @Sarah Martin")
    assert one["anchor"] == f"file:file:{one['thread']}"
    assert hub.db.events.find_one({"action": "mention.created", "subject": ref, "data.who": "jo"})
    assert _unmatched(hub, ref) == []
    _kept(w, hub, ref, after, "rana", _fixture(ext, True))  # saved again by Collabora, nothing new written
    assert (len(_notices(hub, "jo")), len(_notices(hub, "liam"))) == (2, 1)


def test_an_edited_comment_is_told_again_and_the_unchanged_one_is_not(sheets):
    hub, w = sheets
    ref, blob = _record(hub, "ods", _fixture("ods"))
    after = _kept(w, hub, ref, blob, "rana", _say(_fixture("ods"), "ods", "ok for Friday?", "ok"))
    assert (len(_notices(hub, "jo")), len(_notices(hub, "liam"))) == (2, 1)
    _kept(w, hub, ref, after, "rana", _fixture("ods"))  # Tom's comment was edited: its words are new, so it is told again
    assert (len(_notices(hub, "jo")), len(_notices(hub, "liam"))) == (3, 2)


@pytest.mark.parametrize("ext", KINDS)
def test_a_name_that_matches_no_member_and_one_that_matches_two_send_nothing_and_are_on_the_track(sheets, ext):
    hub, w = sheets
    hub.db.members.update({"_id": "liam"}, {"$set": {"name": "Sarah Martin"}})  # two Sarah Martins now; no Avery Tremblay
    data = _say(_fixture(ext), ext, "please check the quantity", "please check the quantity, @Zed Nobody too")
    ref, blob = _record(hub, ext, data)
    after = _kept(w, hub, ref, blob, "rana", data)
    assert hub.db.mentions.find() == []
    rows = _unmatched(hub, ref)
    assert len(rows) == 2  # one row for each comment, with how many names of each kind
    assert all(set(r["data"]) == {"field", "file", "comment", "none", "several"} for r in rows)
    assert sorted((r["data"]["none"], r["data"]["several"]) for r in rows) == [(1, 1), (1, 1)]  # Zed, Sarah; Avery, Sarah
    flat = json.dumps(rows, default=str)
    assert not any(w_ in flat for w_ in ("Zed", "Nobody", "Sarah", "Avery", "quantity", "Friday"))  # no words, no name typed
    _kept(w, hub, ref, after, "rana", data)  # the same file again: said once
    assert len(_unmatched(hub, ref)) == 2


def test_a_comment_of_many_unmatched_names_writes_one_row_with_a_count_capped_at_the_links_cap(sheets):
    hub, w = sheets
    data = _say(_fixture("xlsx"), "xlsx", "please check the quantity", "@x " * 2000)
    ref, blob = _record(hub, "xlsx", data)
    _kept(w, hub, ref, blob, "rana", data)
    rows = _unmatched(hub, ref)
    assert len(rows) == 1 and rows[0]["data"]["none"] == filecomments.MAX_LINKS - 1  # Sarah, then the rest


def test_a_comment_with_a_name_matched_and_one_not_tells_the_one_and_says_the_other(sheets):
    hub, w = sheets
    data = _say(_fixture("xlsx"), "xlsx", "@Sarah Martin please", "@Sarah Martin and @Zed please")
    ref, blob = _record(hub, "xlsx", data)
    _kept(w, hub, ref, blob, "rana", data)
    assert len(_notices(hub, "jo")) == 2 and len(_unmatched(hub, ref)) == 1


@pytest.mark.parametrize("ext", KINDS)
def test_a_member_who_may_not_read_the_record_is_not_told(sheets, ext):
    hub, w = sheets
    assert not hub.may_read(M(hub, "billing-agent"), "Document")
    data = _say(_fixture(ext), ext, "@Avery Tremblay and", "@Billing agent and")
    ref, blob = _record(hub, ext, data)
    _kept(w, hub, ref, blob, "rana", data)
    assert _notices(hub, "billing-agent") == [] and len(_notices(hub, "jo")) == 2 and _notices(hub, "liam") == []
    assert hub.db.events.find_one({"action": "mention.refused", "subject": ref}) and _unmatched(hub, ref) == []


def test_the_person_who_saved_is_not_told_their_own_mention(sheets):
    hub, w = sheets
    data = _say(_fixture("pptx"), "pptx", "@Avery Tremblay and", "@Rana Haddad and")
    data = _rewrite_part(data, "ppt/commentAuthors.xml", 'name="Tom Wilson"', 'name="Rana Haddad"')  # her own comment
    ref, blob = _record(hub, "pptx", data)
    _kept(w, hub, ref, blob, "rana", data)
    assert _notices(hub, "rana") == [] and len(_notices(hub, "jo")) == 2


def test_another_author_who_mentions_the_person_who_saved_tells_them(sheets):
    hub, w = sheets
    data = _say(_fixture("pptx"), "pptx", "@Avery Tremblay and", "@Rana Haddad and")  # Tom's comment, Rana saves
    # the comment's author must be a member told apart from Rana; an author nobody is named (Tom) counts as the saver
    data = _rewrite_part(data, "ppt/commentAuthors.xml", 'name="Tom Wilson"', 'name="Sarah Martin"')
    ref, blob = _record(hub, "pptx", data)
    _kept(w, hub, ref, blob, "rana", data)
    assert len(_notices(hub, "rana")) == 1


def test_a_note_that_moves_is_not_told_again(sheets):
    hub, w = sheets
    ref, blob = _record(hub, "xlsx", _fixture("xlsx"))
    after = _kept(w, hub, ref, blob, "rana", _fixture("xlsx"))
    assert (len(_notices(hub, "jo")), len(_notices(hub, "liam"))) == (2, 1)
    moved = _say(_say(_fixture("xlsx"), "xlsx", 'ref="A1"', 'ref="A7"'), "xlsx", 'ref="B2"', 'ref="C9"')  # a row inserted above
    _kept(w, hub, ref, after, "rana", moved)
    assert (len(_notices(hub, "jo")), len(_notices(hub, "liam"))) == (2, 1)


def test_two_notes_of_one_author_with_the_same_words_are_one_and_tell_once(sheets):
    hub, w = sheets  # a known trade-off: "told once" is per author and words, not per note
    data = _say(_fixture("xlsx"), "xlsx", 'authorId="1"', 'authorId="0"')
    data = _say(data, "xlsx", "@Avery Tremblay and @Sarah Martin, ok for Friday?", "@Sarah Martin please check the quantity")
    comments = filecomments.comments_in(data, "xlsx")
    assert len(comments) == 2 and comments[0]["sent_key"] == comments[1]["sent_key"]
    ref, blob = _record(hub, "xlsx", data)
    _kept(w, hub, ref, blob, "rana", data)
    assert len(_notices(hub, "jo")) == 1


MODERN = "ppt/comments/modernComment_1.xml"


def _newer_only(data: bytes) -> bytes:
    """The deck as CODE 26.04.7 writes it: its comments in PowerPoint's newer form alone."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        assert {PART["pptx"], MODERN} <= set(src.namelist())
        for i in src.infolist():
            if i.filename not in (PART["pptx"], "ppt/commentAuthors.xml"):
                dst.writestr(i, src.read(i))
    return out.getvalue()


def test_a_deck_s_comments_are_the_same_from_powerpoint_s_older_form_and_its_newer_one():
    """The keys too: nobody is told again of a comment because the version of Collabora that wrote the file is another."""
    both = _fixture("pptx")
    rows = filecomments.comments_in(both, "pptx")
    assert [r["text"] for r in rows] == ["@Sarah Martin please check the quantity", "@Avery Tremblay and @Sarah Martin, ok for Friday?"]
    assert filecomments.comments_in(_newer_only(both), "pptx") == rows


def test_a_newer_comment_s_lines_replies_and_parts_of_a_second_are_read():
    deck = _rewrite_part(_newer_only(_fixture("pptx")), MODERN, "</a:t></a:r></a:p></p188:txBody></p188:cm>",
                         "</a:t></a:r><a:r><a:t> now</a:t></a:r></a:p><a:p/><a:p><a:r><a:t>Thanks &amp; bye</a:t></a:r></a:p></p188:txBody></p188:cm>")
    author = re.search(r'authorId="([^"]+)"', zipfile.ZipFile(io.BytesIO(deck)).read(MODERN).decode())[1]
    reply = (f'<p188:replyLst><p188:reply id="{{1}}" authorId="{author}" created="2026-12-15T21:00:00.25Z"><p188:txBody><a:p><a:r>'
             '<a:t>Done, @Tom Wilson</a:t></a:r></a:p></p188:txBody></p188:reply></p188:replyLst></p188:cm></p188:cmLst>')
    first, second, answer = filecomments.comments_in(_rewrite_part(deck, MODERN, "</p188:cm></p188:cmLst>", reply), "pptx")
    assert first["text"] == "@Sarah Martin please check the quantity now\n\nThanks & bye" and first["parent"] == second["parent"] == ""
    assert (answer["text"], answer["date"], answer["parent"]) == ("Done, @Tom Wilson", "2026-12-15T21:00:00.250000000", second["key"])
    assert answer["author"] == first["author"] == "Avery Tremblay" and second["text"].endswith("ok for Friday? now\n\nThanks & bye")


def _deck(parts: int, per_part: int, pad: int = 0, rels_pad: int = 0) -> bytes:
    """A deck of ``parts`` slides, each with a comments part of ``per_part`` comments padded with ``pad`` blanks."""
    p = "http://schemas.openxmlformats.org/presentationml/2006/main"
    r = "http://schemas.openxmlformats.org/package/2006/relationships"
    o = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("ppt/commentAuthors.xml", f'<p:cmAuthorLst xmlns:p="{p}"><p:cmAuthor id="0" name="Tom Wilson"/></p:cmAuthorLst>')
        z.writestr("ppt/presentation.xml", f'<p:presentation xmlns:p="{p}" xmlns:r="{o}"><p:sldIdLst>' + "".join(
            f'<p:sldId id="{256 + n}" r:id="rId{n}"/>' for n in range(parts)) + "</p:sldIdLst></p:presentation>")
        z.writestr("ppt/_rels/presentation.xml.rels", f'<Relationships xmlns="{r}">' + "".join(
            f'<Relationship Id="rId{n}" Type="{o}/slide" Target="slides/slide{n}.xml"/>' for n in range(parts)) + "</Relationships>")
        for n in range(parts):
            z.writestr(f"ppt/slides/slide{n}.xml", f'<p:sld xmlns:p="{p}"/>')
            z.writestr(f"ppt/slides/_rels/slide{n}.xml.rels", f'<Relationships xmlns="{r}"><Relationship Id="c" Type="{o}/comments" '
                       f'Target="../comments/comment{n}.xml"/></Relationships>' + " " * rels_pad)
            z.writestr(f"ppt/comments/comment{n}.xml", f'<p:cmLst xmlns:p="{p}">' + "".join(
                f'<p:cm authorId="0" dt="2026-01-01T00:{n % 60:02d}:{k:02d}"><p:text>hello</p:text></p:cm>' for k in range(per_part))
                       + " " * pad + "</p:cmLst>")
    return out.getvalue()


def _parts_read(monkeypatch) -> list[str]:
    """The names of the archive's parts opened for reading."""
    seen: list[str] = []
    real = zipfile.ZipFile.open

    def spy(self, name, *a, **k):
        seen.append(getattr(name, "filename", name))
        return real(self, name, *a, **k)
    monkeypatch.setattr(zipfile.ZipFile, "open", spy)
    return seen


def test_a_deck_with_many_comment_parts_stops_reading_at_the_comments_cap(monkeypatch):
    monkeypatch.setattr(filecomments, "MAX_COMMENTS", 3)
    data = _deck(40, 2)
    seen = _parts_read(monkeypatch)  # after the deck is written: writing opens parts too
    assert len(filecomments.comments_in(data, "pptx")) == 3
    assert [m for m in seen if "comments/" in m] == ["ppt/comments/comment0.xml", "ppt/comments/comment1.xml"]


def test_a_deck_of_oversized_comment_parts_is_read_only_as_far_as_the_xml_budget(monkeypatch):
    monkeypatch.setattr(filecomments.filetext, "MAX_XML", 1_000_000)
    data = _deck(60, 1, pad=300_000)
    seen = _parts_read(monkeypatch)
      # 60 parts of 300 KB inflated, each a few hundred bytes zipped
    assert len(filecomments.comments_in(data, "pptx")) == 3
    assert len([m for m in seen if "comments/" in m]) == 3


def test_a_deck_of_oversized_relationship_files_is_read_only_as_far_as_the_xml_budget(monkeypatch):
    monkeypatch.setattr(filecomments.filetext, "MAX_XML", 1_000_000)
    data = _deck(60, 1, rels_pad=300_000)
    seen = _parts_read(monkeypatch)
      # 60 slides, each with a 300 KB relationships file
    assert len(filecomments.comments_in(data, "pptx")) <= 3
    assert len([m for m in seen if m.endswith(".rels")]) <= 4


def _threaded(data: bytes, ext: str, who: str) -> bytes:
    """The file with Tom's comment as a reply to Avery's, as OpenDocument writes one (``loext:parent-name``), and Avery's
    mentioning ``who``. Collabora CODE 26.04 writes no reply in a sheet or a slide: this is the file another program, or a
    later editor, could write (made by hand from the real one)."""
    tag = "office:annotation" if ext == "ods" else "officeooo:annotation"

    def change(s):
        s = s.replace("@Sarah Martin please", f"@{who} please").replace("@Avery Tremblay and @Sarah Martin, ok", "ok")
        a = s.index(f"<{tag} ")
        b = s.index(f"<{tag} ", a + 1)
        s = s[:b] + f'<{tag} loext:parent-name="n1" ' + s[b + len(tag) + 2:]
        return s[:a] + f'<{tag} office:name="n1" ' + s[a + len(tag) + 2:]
    return _rewrite(data, ext, change)


@pytest.mark.parametrize("ext", ("ods", "odp"))
def test_a_reply_in_a_thread_with_an_agent_tells_the_agent_without_an_at(sheets, ext):
    hub, w = sheets
    scheme_write(hub, [("scheme:documents", "viewer", member_ref(AGENT))])
    ref, blob = _record(hub, ext, _fixture(ext))
    data = _threaded(_fixture(ext), ext, "Scribe agent")
    got = filecomments.threads(filecomments.comments_in(data, ext))
    assert len(got) == 1 and [c["author"] for c in got[0]["comments"]] == ["Avery Tremblay", "Tom Wilson"]
    after = _kept(w, hub, ref, blob, "rana", data)
    told = _notices(hub, AGENT)
    assert len(told) == 2 and told[1]["quote"] == "ok for Friday?" and told[1]["thread"] == told[0]["thread"]  # the reply, no @
    _kept(w, hub, ref, after, "rana", data)
    assert len(_notices(hub, AGENT)) == 2


# ------------------------------------------------------------------------------------------ the editor
@pytest.mark.parametrize("ext", ("xlsx", "pptx"))
def test_the_editor_of_a_sheet_and_a_deck_answers_collabora_with_names_and_shows_no_notice(docs, mock_cool, monkeypatch, ext):
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    ref, blob = _record(hub, ext, _fixture(ext))
    app = App(hub, dev=True)
    js = _page(app, SCRIPT)[2].decode()
    assert "'UI_Mention'" in js and "'Action_Mention'" in js and "filter(m => m.may_read)" in js
    assert "holds_no_links" not in js and "Mentions work in text documents" not in js and "document.body.dataset.kind" not in js
    page = _page(app, f"/records/{ref}/office/file/{blob}")[2].decode()
    assert f'data-ref="{ref}"' in page and "Mentions work in text documents" not in page
    names = json.loads(_page(app, f"/api/mentions/candidates?ref={ref}&q=am")[2])["members"]
    assert names and names[0]["id"] == "amara" and names[0]["may_read"]  # the list the page answers Collabora with
    assert "Mentions work in text documents" not in _page(app, f"/records/Document/{ref.split('/')[1]}")[2].decode()


# ------------------------------------------------------------------------------------------ where the comment is
@pytest.mark.parametrize("ext", KINDS)
def test_a_comment_says_its_cell_or_its_slide_and_the_mention_carries_it(sheets, ext):
    where = ["sheet \u201cin\u201d, cell A1", "sheet \u201cin\u201d, cell B2"] if ext in ("xlsx", "ods") else ["slide 1"] * 2
    assert [c["passage"] for c in filecomments.comments_in(_fixture(ext), ext)] == where
    hub, w = sheets
    ref, blob = _record(hub, ext, _fixture(ext))
    _kept(w, hub, ref, blob, "rana", _fixture(ext))
    assert _notices(hub, "liam")[0]["passage"] == where[1]


def test_a_cell_past_repeated_rows_and_columns_and_a_later_slide_are_named_by_their_own_place():
    def odf(kind: str, body: str) -> bytes:
        ns = " ".join(f'xmlns:{k}="urn:oasis:names:tc:opendocument:xmlns:{v}:1.0"' for k, v in (
            ("office", "office"), ("text", "text"), ("table", "table"), ("draw", "drawing")))
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("content.xml", f'<office:document-content {ns} xmlns:o="http://openoffice.org/2009/office"><office:body>'
                                      f"<office:{kind}>{body}</office:{kind}></office:body></office:document-content>")
        return out.getvalue()
    note = "<{0}:annotation><text:p>here</text:p></{0}:annotation>"
    row = ('<table:table-row table:number-rows-repeated="4"><table:table-cell/></table:table-row><table:table-row><table:table-cell '
           f'table:number-columns-repeated="26"/><table:table-cell>{note.format("office")}</table:table-cell></table:table-row>')
    sheet = odf("spreadsheet", f'<table:table table:name="Rates"/><table:table table:name="Costs">{row}</table:table>')
    assert [c["passage"] for c in filecomments.comments_in(sheet, "ods")] == ["sheet \u201cCosts\u201d, cell AA5"]
    deck = odf("presentation", f"<draw:page/><draw:page>{note.format('o')}</draw:page>")
    assert [c["passage"] for c in filecomments.comments_in(deck, "odp")] == ["slide 2"]
    assert [c["passage"] for c in filecomments.comments_in(_deck(3, 1), "pptx")] == ["slide 1", "slide 2", "slide 3"]
