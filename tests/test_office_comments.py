"""Comments written inside an office file, in Collabora: the page leaves them on, answers the @ list, and a save Nova keeps
sends a notice to each member the file's comments newly link to. No Collabora runs: a stand-in serves its discovery, and
the files are written by hand."""

import html
import io
import json
import re
import zipfile

import pytest

from conftest import M, make_doc
from dmslib import SCRIPT, collabora as cool, filecomments, of, opened
from nova.web.server import App

from test_office import _call, _open, _page, docs, mock_cool, wopi  # noqa: F401 - the fixtures of the office tests

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
HOST = "https://nova.test/app"


def _docx(*comments: tuple[str, list[str]], extra: dict | None = None, doctype: str = "") -> bytes:
    """A Word file with comments, each ``(words, [member ids it links to])``: the link is on the "@name" at the start,
    as Collabora writes a mention, through ``word/_rels/comments.xml.rels``."""
    body, rels = [], []
    for n, (words, ids) in enumerate(comments):
        runs = ""
        for k, mid in enumerate(ids):
            rels.append(f'<Relationship Id="rId{n}x{k}" Type="{R}/hyperlink" Target="{HOST}/team/{mid}" TargetMode="External"/>')
            runs += f'<w:hyperlink r:id="rId{n}x{k}"><w:r><w:t>@{mid}</w:t></w:r></w:hyperlink><w:r><w:t xml:space="preserve"> </w:t></w:r>'
        body.append(f'<w:comment w:id="{n}" w:author="A"><w:p>{runs}<w:r><w:t>{words}</w:t></w:r></w:p></w:comment>')
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(cool.blank_document("docx"))) as src, zipfile.ZipFile(buf, "w") as out:
        for i in src.infolist():
            if i.filename not in (extra or {}):
                out.writestr(i, src.read(i))
        out.writestr("word/comments.xml", f'<?xml version="1.0"?>{doctype}<w:comments xmlns:w="{W}" xmlns:r="{R}">'
                     + "".join(body) + "</w:comments>")
        out.writestr("word/_rels/comments.xml.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/'
                     'package/2006/relationships">' + "".join(rels) + "</Relationships>")
        for name, data in (extra or {}).items():
            out.writestr(name, data)
    return buf.getvalue()


def _odt(*comments: tuple[str, list[str]]) -> bytes:
    notes = ""
    for words, ids in comments:
        links = "".join(f'<text:a xlink:href="{HOST}/team/{mid}">@{mid}</text:a> ' for mid in ids)
        notes += (f"<office:annotation><dc:creator>A</dc:creator><dc:date>2026-12-11T10:00:00</dc:date>"
                  f"<text:p>{links}{words}</text:p></office:annotation>")
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(cool.blank_document("odt"))) as src, zipfile.ZipFile(buf, "w") as out:
        for i in src.infolist():
            data = src.read(i)
            if i.filename == "content.xml":
                data = data.replace(b"<office:document-content ", b'<office:document-content xmlns:xlink="http://www.w3.org/1999/xlink" '
                                    b'xmlns:dc="http://purl.org/dc/elements/1.1/" ', 1)
                data = data.replace(b"<text:p/>", f"<text:p>Visitors sign in.{notes}</text:p>".encode())
            out.writestr(i, data)
    return buf.getvalue()


def _kept(w, hub, ref, blob, mid, body):
    """``mid`` saves ``body`` as the file (an explicit save: Nova keeps it as a version) and the file's blob is returned."""
    fid, token = _open(w, hub, ref, blob, mid)
    stamp = json.loads(_call(w, "GET", fid, token)[2])["LastModifiedTime"]
    code, _, _ = _call(w, "POST", fid, token, body, x_cool_wopi_timestamp=stamp)
    assert code == 200
    return hub.read_record(M(hub, mid), ref)["file"]["blob"]


def _notices(hub, who):
    return [m for m in hub.db.mentions.find({"member": who})]


@pytest.fixture
def word(docs):
    """A draft document holding a Word file."""
    hub, _, _ = docs
    rana = M(hub, "rana")
    att = hub.add_file(rana, "Document", _docx(), "Notes.docx", cool.mime_of("docx"))
    rec = make_doc(hub, rana, {"title": "Notes", "number": "SOP-022", "status": "draft", "file": att})
    return hub, f"Document/{rec['id']}", att["blob"]


# ------------------------------------------------------------------------------------------ the file's comments
def test_the_comments_of_a_word_file_and_a_text_document_name_whom_they_link_to():
    d = filecomments.comments_in(_docx(("Please check", ["amara"]), ("No one", [])), "docx")
    assert [c["text"] for c in d] == ["@amara Please check", "No one"] and filecomments.mentioned(d) == {"amara": "@amara Please check"}
    o = filecomments.comments_in(_odt(("Please check", ["amara", "jo"])), "odt")
    assert len(o) == 1 and set(filecomments.mentioned(o)) == {"amara", "jo"} and "Please check" in o[0]["text"]
    assert filecomments.comments_in(_docx(("x", ["amara"])), "xlsx") == []  # a sheet's comments hold no link: none read


def test_a_link_names_a_member_only_when_it_is_a_members_page():
    of = filecomments.member_of
    assert of("https://nova.test/team/amara") == "amara" and of("/app/team/jo/") == "jo"
    assert of("https://nova.test/team/amara?x=1#y") == "amara"
    assert of("https://nova.test/team/new") == "new"  # (an id nobody has is no one: the mention rules drop it)
    for no in ("https://nova.test/records/Document/1", "https://nova.test/team/", "https://nova.test/team/a/b", "https://x/team/@amara",
               "", "mailto:amara"):
        assert of(no) == ""


def test_a_file_that_is_not_safe_to_read_names_nobody():
    bomb = '<!DOCTYPE comments [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
    assert filecomments.comments_in(_docx(("x", ["amara"]), doctype=bomb), "docx") == []  # a DTD: not read
    many = {f"word/x{i}.xml": b"" for i in range(filecomments.MAX_PARTS + 1)}
    assert filecomments.comments_in(_docx(("x", ["amara"]), extra=many), "docx") == []  # too many parts
    assert filecomments.comments_in(b"not a zip", "docx") == [] and filecomments.comments_in(b"", "odt") == []
    big = _docx(*[("x", ["amara"])] * (filecomments.MAX_COMMENTS + 50))
    assert len(filecomments.comments_in(big, "docx")) == filecomments.MAX_COMMENTS


# ------------------------------------------------------------------------------------------ the passage a comment is on
FIXTURES = __import__("pathlib").Path(__file__).parent / "data" / "file-comments"


def _ranged_docx(passage: str) -> bytes:
    """A Word file whose first comment (an @amara one) is attached to ``passage``: the range in ``word/document.xml``."""
    doc = (f'<?xml version="1.0"?><w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>Before. </w:t></w:r>'
           f'<w:commentRangeStart w:id="0"/><w:r><w:t>{passage}</w:t></w:r><w:commentRangeEnd w:id="0"/>'
           f'<w:r><w:commentReference w:id="0"/></w:r><w:r><w:t> After.</w:t></w:r></w:p></w:body></w:document>')
    return _docx(("Please check", ["amara"]), extra={"word/document.xml": doc})


@pytest.mark.parametrize("ext", ["docx", "odt"])
def test_a_comment_gives_the_words_it_is_attached_to_and_a_point_comment_none(ext):
    got = filecomments.comments_in((FIXTURES / f"code-first-save.{ext}").read_bytes(), ext)  # saved by CODE 26.04
    assert [c["passage"] for c in got] == ["The pump", "", "The"]  # a range, a point comment, a range
    assert all(c["passage"] == "" for c in filecomments.comments_in((FIXTURES / "code-threads.docx").read_bytes(), "docx")[1:3])


def test_a_passage_stops_at_the_end_of_the_range_and_is_cut():
    d = filecomments.comments_in(_ranged_docx("the ratio"), "docx")
    assert d[0]["passage"] == "the ratio"  # not "Before." and not "After."
    long = filecomments.comments_in(_ranged_docx("w" * 3000), "docx")
    assert len(long[0]["passage"]) == filecomments.MAX_PASSAGE


# ------------------------------------------------------------------------------------------ a save Nova keeps
def test_a_kept_save_mentions_each_member_the_comments_newly_link_to_once(word):
    hub, ref, blob = word
    w = opened(hub, cool.Collabora("http://127.0.0.1:9", "http://hub.test"))
    words = "Please check the badges. " + "x" * 600
    after = _kept(w, hub, ref, blob, "rana", _docx((words, ["amara"])))
    got = _notices(hub, "amara")
    assert len(got) == 1 and got[0]["by"] == "rana" and got[0]["ref"] == ref
    assert got[0]["anchor"] == f"file:file:{got[0]['thread']}" and got[0]["field"] == "file" and got[0]["file"] == "Notes.docx"
    assert got[0]["quote"].startswith("@amara Please check the badges.") and len(got[0]["quote"]) == 500
    assert hub.db.events.find_one({"action": "mention.created", "subject": ref, "data.who": "amara"})
    # the next save, with the same comment and another word, tells nobody again
    _kept(w, hub, ref, after, "rana", _docx((words, ["amara"]), ("Another note", [])))
    assert len(_notices(hub, "amara")) == 1


def test_a_kept_save_sends_the_passage_the_comment_is_attached_to(word):
    hub, ref, blob = word
    w = opened(hub, cool.Collabora("http://127.0.0.1:9", "http://hub.test"))
    _kept(w, hub, ref, blob, "rana", _ranged_docx("the ratio " + "p" * 1500))
    got = _notices(hub, "amara")
    assert len(got) == 1 and got[0]["passage"].startswith("the ratio p") and len(got[0]["passage"]) == 1000


def test_a_second_member_in_a_later_save_is_told_and_the_first_is_not_told_again(word):
    hub, ref, blob = word
    w = opened(hub, cool.Collabora("http://127.0.0.1:9", "http://hub.test"))
    after = _kept(w, hub, ref, blob, "rana", _docx(("one", ["amara"])))
    _kept(w, hub, ref, after, "rana", _docx(("one", ["amara"]), ("two", ["jo"])))
    assert len(_notices(hub, "amara")) == 1 and len(_notices(hub, "jo")) == 1


def test_a_member_who_may_not_read_the_record_is_not_mentioned(word):
    hub, ref, blob = word
    w = opened(hub, cool.Collabora("http://127.0.0.1:9", "http://hub.test"))
    assert not hub.may_read(M(hub, "billing-agent"), "Document")
    _kept(w, hub, ref, blob, "rana", _docx(("see this", ["billing-agent", "amara"])))
    assert _notices(hub, "billing-agent") == [] and len(_notices(hub, "amara")) == 1  # the save is kept, the others told
    assert hub.db.events.find_one({"action": "mention.refused", "subject": ref})


def test_a_member_who_is_switched_off_is_not_mentioned_from_a_file_and_the_save_is_kept(word):
    hub, ref, blob = word
    w = opened(hub, cool.Collabora("http://127.0.0.1:9", "http://hub.test"))
    hub.set_status(M(hub, "rana"), "liam", "disabled", "left the practice")
    _kept(w, hub, ref, blob, "rana", _docx(("see this", ["liam", "amara"])))
    assert _notices(hub, "liam") == [] and len(_notices(hub, "amara")) == 1
    assert hub.db.events.find_one({"action": "mention.refused", "subject": ref})["data"]["inactive"] == ["liam"]


def test_a_comment_that_names_the_saver_sends_nothing(word):
    hub, ref, blob = word
    w = opened(hub, cool.Collabora("http://127.0.0.1:9", "http://hub.test"))
    fid, token = _open(w, hub, ref, blob, "rana")
    stamp = json.loads(_call(w, "GET", fid, token)[2])["LastModifiedTime"]
    _call(w, "POST", fid, token, _docx(("draft", ["amara"])), x_cool_wopi_isautosave="true", x_cool_wopi_timestamp=stamp)
    assert len(_notices(hub, "amara")) == 1  # an autosave sends too (each comment once: tests/test_file_comment_store.py)
    _kept(w, hub, ref, blob, "rana", _docx(("note to self", ["rana"])))
    assert _notices(hub, "rana") == []


def test_a_text_document_saved_with_a_comment_mentions_too(docs):
    hub, ref, blob = docs
    w = opened(hub, cool.Collabora("http://127.0.0.1:9", "http://hub.test"))
    after = _kept(w, hub, ref, blob, "rana", _odt(("Look at this", ["amara"])))
    got = _notices(hub, "amara")
    assert len(got) == 1 and "Look at this" in got[0]["quote"] and got[0]["anchor"].startswith("file:file:")
    _kept(w, hub, ref, after, "rana", _odt(("Look at this", ["amara"]), ("more", [])))
    assert len(_notices(hub, "amara")) == 1
    assert not hub.may_read(M(hub, "billing-agent"), "Document")
    _kept(w, hub, ref, hub.read_record(M(hub, "rana"), ref)["file"]["blob"], "rana", _odt(("for the agent", ["billing-agent"])))
    assert _notices(hub, "billing-agent") == []


# ------------------------------------------------------------------------------------------ the editor page
def test_the_editor_page_answers_collaboras_at_list_and_says_where_a_reader_comments(docs, mock_cool, monkeypatch):
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    app = App(hub, dev=True)
    js = _page(app, SCRIPT)[2].decode()
    assert "'UI_Mention'" in js and "type === 'autocomplete'" in js and "'Action_Mention'" in js
    assert "/api/mentions/candidates?ref=" in js and "filter(m => m.may_read)" in js
    assert "pfx.url('/team/'" in js and "n !== asked" in js  # the page's address, under the prefix; the latest ask only
    path = f"/records/{ref}/office/file/{blob}"
    editing, reading = (_page(app, path, who)[2].decode() for who in ("rana", "jo"))
    assert f'data-ref="{ref}"' in editing and f'data-ref="{ref}"' in _page(app, path + "?embed=1")[2].decode()
    hint = "To comment, use the comments on this record."
    assert hint in reading and hint not in editing
    assert hint not in _page(app, path + "?embed=1", "jo")[2].decode()  # the frame is only the document: no new bar
    asked = _page(app, f"/api/mentions/candidates?ref={ref}&q=am")[2]
    assert [m["id"] for m in json.loads(asked)["members"]][:1] == ["amara"]  # the list the page answers Collabora with
    assert re.search(r'"may_read": true', asked.decode())


UNREAD = "An @ in this file's comments tells no one: comment on the record instead."


def _file_document(hub, ext: str):
    """A draft document of rana's holding a file of the kind ``ext``, as the address of its editor page."""
    rana = M(hub, "rana")
    data = cool.blank_document(ext) if ext in cool.BLANK_KINDS else b"invented"
    att = hub.add_file(rana, "Document", data, f"Notes.{ext}", cool.mime_of(ext))
    rec = make_doc(hub, rana, {"title": f"Notes in {ext}", "status": "draft", "file": att})
    return f"/records/Document/{rec['id']}/office/file/{att['blob']}"


def test_the_editor_says_an_at_tells_no_one_in_exactly_the_kinds_whose_comments_nova_does_not_read(docs, mock_cool, monkeypatch):
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setattr(of(hub).collabora.Collabora, "action", lambda self, ext, want="edit": "http://office.test/cool.html?")   # it edits them all
    app = App(hub, dev=True)

    def shown(path, who="rana"):
        return UNREAD in html.unescape(_page(app, path, who)[2].decode())
    at = {ext: _file_document(hub, ext) for ext in ("ppt", "doc", "xls", "rtf", "txt", "csv", "ott", "ots", "otp",
                                                   "docx", "xlsx", "pptx", "odt", "ods", "odp")}
    assert [ext for ext in at if shown(at[ext])] == ["ppt", "doc", "xls", "rtf", "txt", "csv", "ott", "ots", "otp"]
    assert shown(at["ppt"] + "?embed=1") and not shown(at["pptx"] + "?embed=1")   # the frame on the record's page is edited in too
    for path in (at["ppt"], at["ppt"] + "?embed=1", at["ppt"] + "?view=1"):       # who only reads writes no comment in it
        assert not shown(path, "jo")
    assert not shown(at["ppt"] + "?view=1")
    monkeypatch.setattr(of(hub).filecomments, "READ_KINDS", (*filecomments.READ_KINDS, "ppt"))   # one list: what Nova reads is said nowhere else
    assert not shown(at["ppt"]) and shown(at["doc"])
