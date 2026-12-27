"""Reading a file's comment threads: the key, the parent, the thread and resolved, from the files Collabora CODE 26.04
wrote (``tests/data/file-comments``). No Collabora runs and no database is used."""

import io
import pathlib
import zipfile

import pytest

from dmslib import filecomments

DATA = pathlib.Path(__file__).parent / "data" / "file-comments"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
EXTS = pytest.mark.parametrize("ext", ["docx", "odt"])


def read(name: str, ext: str) -> list[dict]:
    return filecomments.comments_in((DATA / f"{name}.{ext}").read_bytes(), ext)


def by_text(comments: list[dict], start: str) -> dict:
    (got,) = [c for c in comments if c["text"].startswith(start)]
    return got


@EXTS
def test_a_comment_keeps_its_key_across_saves_that_renumber_it(ext):
    first, later = read("code-first-save", ext), read("code-threads", ext)
    assert len({c["key"] for c in first}) == 3 == len({c["sent_key"] for c in first})
    for start in ("Please check", "To be resolved"):
        for k in ("key", "sent_key"):
            assert by_text(first, start)[k] == by_text(later, start)[k]


@EXTS
def test_editing_a_comments_words_changes_its_sent_key_and_not_its_key_and_resolving_changes_neither(ext):
    first, later = read("code-first-save", ext), read("code-threads", ext)
    edited = by_text(later, "A point comment, edited")
    assert edited["key"] == by_text(first, "A point comment")["key"]
    assert edited["sent_key"] != by_text(first, "A point comment")["sent_key"]
    assert (edited["author"], edited["date"]) == (by_text(first, "A point comment")["author"], by_text(first, "A point comment")["date"])
    done = by_text(later, "To be resolved")
    assert done["resolved"] is True and by_text(first, "To be resolved")["resolved"] is False
    assert done["key"] == by_text(first, "To be resolved")["key"]
    assert done["sent_key"] == by_text(first, "To be resolved")["sent_key"]


@EXTS
def test_a_reply_names_its_parents_key_through_a_reply_to_a_reply(ext):
    c = read("code-threads", ext)
    root, jordan, avery = by_text(c, "Please check"), by_text(c, "Reply from Jordan"), by_text(c, "Reply to the reply")
    assert root["parent"] == "" and jordan["parent"] == root["key"] and avery["parent"] == jordan["key"]
    assert (jordan["author"], avery["author"]) == ("Jordan Leblanc", "Avery Tremblay")
    assert root["links"] == ["http://nova.example/team/analyst-agent"] and root["date"] and jordan["date"] != root["date"]


@EXTS
def test_the_comments_group_into_threads_in_file_order(ext):
    t = filecomments.threads(read("code-threads", ext))
    assert [[c["text"][:12] for c in x["comments"]] for x in t] == [
        ["Please check", "Reply from J", "Reply to the"],
        ["A point comm"],
        ["To be resolv"],
    ]
    assert [x["resolved"] for x in t] == [False, False, True]
    assert all(x["key"] == x["comments"][0]["key"] for x in t)


@EXTS
def test_a_reply_written_by_script_and_the_same_file_saved_by_code_hold_the_same_keys(ext):
    written, saved = read("agent-reply-written", ext), read("agent-reply-saved-by-code", ext)
    assert sorted(c["key"] for c in written) == sorted(c["key"] for c in saved)
    reply = by_text(saved, "Answer from the agent")
    assert reply["author"] == "Analyst agent" and reply["parent"] == by_text(saved, "Please check")["key"]
    thread = [x for x in filecomments.threads(saved) if x["key"] == reply["parent"]][0]
    assert [c["author"] for c in thread["comments"]] == ["Avery Tremblay", "Jordan Leblanc", "Avery Tremblay", "Analyst agent"]
    assert reply in thread["comments"]


@EXTS
def test_the_agents_reply_leaves_the_other_keys_as_they_were(ext):
    before = {c["key"] for c in read("code-threads", ext)}
    after = {c["key"] for c in read("agent-reply-written", ext)}
    assert before < after and len(after - before) == 1


def _docx(comments: str, extended: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/comments.xml", f'<w:comments xmlns:w="{W}" xmlns:w14="{W14}">{comments}</w:comments>')
        z.writestr("word/commentsExtended.xml", f'<w15:commentsEx xmlns:w15="{W15}">{extended}</w15:commentsEx>')
    return buf.getvalue()


def _c(i: int, pid: str, text: str) -> str:
    return f'<w:comment w:id="{i}" w:author="A" w:date="2026-01-01T00:00:0{i}Z"><w:p w14:paraId="{pid}"><w:r><w:t>{text}</w:t></w:r></w:p></w:comment>'


def test_a_parent_that_is_missing_or_loops_back_starts_a_thread_instead_of_failing():
    data = _docx(
        _c(1, "0A", "one") + _c(2, "0B", "two") + _c(3, "0C", "orphan") + _c(4, "0D", "self"),
        '<w15:commentEx w15:paraId="0A" w15:paraIdParent="0B"/><w15:commentEx w15:paraId="0B" w15:paraIdParent="0A"/>'
        f'<w15:commentEx w15:paraId="0C" w15:paraIdParent="FF"/><w15:commentEx w15:paraId="0D" w15:paraIdParent="0D"/>',
    )
    c = filecomments.comments_in(data, "docx")
    assert [x["text"] for x in c] == ["one", "two", "orphan", "self"]
    assert by_text(c, "orphan")["parent"] == "" and by_text(c, "self")["parent"] == ""
    assert by_text(c, "two")["parent"] == "" and by_text(c, "one")["parent"] == by_text(c, "two")["key"]  # the loop is cut once
    assert [len(t["comments"]) for t in filecomments.threads(c)] == [2, 1, 1]


def test_editing_a_parents_words_moves_nothing_below_it():
    def made(parent_words, reply_words="reply"):
        return filecomments.comments_in(
            _docx(_c(1, "0A", parent_words) + _c(2, "0B", reply_words), '<w15:commentEx w15:paraId="0B" w15:paraIdParent="0A"/>'),
            "docx",
        )

    one, two = made("question"), made("question, reworded")
    assert by_text(one, "question")["key"] == by_text(two, "question")["key"]
    assert by_text(one, "question")["sent_key"] != by_text(two, "question")["sent_key"]
    assert by_text(one, "reply") == by_text(two, "reply")  # its parent link, key and sent key
    assert by_text(made("question", "reply, reworded"), "reply")["key"] == by_text(one, "reply")["key"]
    assert by_text(made("question", "reply, reworded"), "reply, reworded")["sent_key"] != by_text(one, "reply")["sent_key"]


def test_a_resolved_reply_does_not_resolve_its_thread():
    data = _docx(_c(1, "0A", "ask") + _c(2, "0B", "answer"), '<w15:commentEx w15:paraId="0B" w15:paraIdParent="0A" w15:done="1"/>')
    (t,) = filecomments.threads(filecomments.comments_in(data, "docx"))
    assert [c["resolved"] for c in t["comments"]] == [False, True] and t["resolved"] is False


def test_word_comments_come_in_the_order_of_their_references_then_by_date():
    refs = "".join(f'<w:r><w:commentReference w:id="{i}"/></w:r>' for i in (3, 1))  # ids 2 and 4 are never referenced
    late = _c(4, "0D", "four").replace("00:00:04Z", "00:00:00Z")  # unreferenced, and dated before "two"
    data = _docx(_c(1, "0A", "one") + _c(2, "0B", "two") + _c(3, "0C", "three") + late, "")
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(buf, "w") as out:
        for i in src.infolist():
            out.writestr(i, src.read(i))
        out.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body><w:p>{refs}</w:p></w:body></w:document>')
    assert [c["text"] for c in filecomments.comments_in(buf.getvalue(), "docx")] == ["three", "one", "four", "two"]


def test_a_file_that_is_not_read_has_no_threads_and_other_kinds_have_none():
    bomb = _docx("", "").replace(b"<w:comments", b'<!DOCTYPE x [<!ENTITY a "b">]><w:comments', 1)
    assert filecomments.comments_in(bomb, "docx") == [] and filecomments.comments_in(b"nope", "docx") == []
    assert filecomments.comments_in((DATA / "code-threads.docx").read_bytes(), "xlsx") == []
    assert filecomments.threads([]) == []


def test_two_replies_by_one_person_in_one_second_under_different_parents_have_different_keys():
    data = _docx(
        _c(1, "0A", "first") + _c(2, "0B", "second") + _c(3, "0C", "same words") + _c(3, "0D", "same words"),
        '<w15:commentEx w15:paraId="0C" w15:paraIdParent="0A"/><w15:commentEx w15:paraId="0D" w15:paraIdParent="0B"/>',
    )
    c = filecomments.comments_in(data, "docx")
    a, b = [x for x in c if x["text"] == "same words"]
    assert a["parent"] != b["parent"] and a["key"] != b["key"] and a["sent_key"] != b["sent_key"]


@EXTS
def test_a_reply_to_a_reply_from_codes_own_save_keeps_its_chain_and_the_written_file_agrees(ext):
    saved, written = read("agent-reply-to-reply-saved-by-code", ext), read("agent-reply-to-reply-written", ext)
    root, jordan = by_text(saved, "Please check"), by_text(saved, "Reply from Jordan")
    avery, agent = by_text(saved, "Reply to the reply"), by_text(saved, "Answer from the agent")
    assert (jordan["parent"], avery["parent"], agent["parent"]) == (root["key"], jordan["key"], avery["key"])
    assert sorted(c["key"] for c in saved) == sorted(c["key"] for c in written)
    (thread,) = [t for t in filecomments.threads(saved) if t["key"] == root["key"]]
    assert [c["key"] for c in thread["comments"]] == [root["key"], jordan["key"], avery["key"], agent["key"]]


@EXTS
def test_a_first_reply_in_a_file_that_had_no_extended_part_is_a_child_with_its_paragraphs_and_escapes(ext):
    if ext == "docx":  # the file the reply was written into had no part saying who replies to whom
        assert "word/commentsExtended.xml" not in zipfile.ZipFile(DATA / "code-first-save.docx").namelist()
    for name in ("agent-reply-first-written", "agent-reply-first-saved-by-code"):
        c = read(name, ext)
        reply = by_text(c, "First reply")
        assert reply["text"] == 'First reply & <checked> "rate"\nA second paragraph'
        assert reply["parent"] == by_text(c, "Please check")["key"] and reply["author"] == "Analyst agent"
        assert by_text(c, "Please check")["parent"] == "" and by_text(c, "A point comment")["parent"] == ""
    assert by_text(read("agent-reply-first-written", ext), "First reply")["key"] == by_text(read("agent-reply-first-saved-by-code", ext), "First reply")["key"]


def test_an_odt_point_comment_with_no_name_takes_a_reply_and_the_reply_stays_with_it():
    for name in ("agent-reply-point-written", "agent-reply-point-saved-by-code"):
        c = read(name, "odt")
        point, reply = by_text(c, "A point comment, edited"), by_text(c, "Answer from the agent")
        assert reply["parent"] == point["key"] and point["parent"] == ""
        (t,) = [x for x in filecomments.threads(c) if x["key"] == point["key"]]
        assert [x["key"] for x in t["comments"]] == [point["key"], reply["key"]]


def test_a_chain_of_over_a_thousand_replies_listed_child_first_is_still_read_whole():
    n = 1500
    comments = "".join(
        f'<w:comment w:id="{i}" w:author="A" w:date="2026-01-01T00:00:00Z"><w:p w14:paraId="{i + 1:08X}"><w:r><w:t>c{i}</w:t></w:r></w:p></w:comment>'
        for i in reversed(range(n))  # the deepest reply first, the first comment last
    )
    ext = "".join(f'<w15:commentEx w15:paraId="{i + 1:08X}" w15:paraIdParent="{i:08X}"/>' for i in range(1, n))
    c = filecomments.comments_in(_docx(comments, ext), "docx")
    assert len(c) == n
    by = {x["text"]: x for x in c}
    assert by["c0"]["parent"] == "" and by["c1"]["parent"] == by["c0"]["key"] and by[f"c{n - 1}"]["parent"] == by[f"c{n - 2}"]["key"]
    assert len({x["key"] for x in c}) == n
    (t,) = filecomments.threads(c)
    assert len(t["comments"]) == n


def _odt_file(body: str) -> bytes:
    ns = " ".join(f'xmlns:{k}="{v}"' for k, v in {
        "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0", "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
        "dc": "http://purl.org/dc/elements/1.1/", "xlink": "http://www.w3.org/1999/xlink"}.items())
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("content.xml", f"<office:document-content {ns}><office:body><office:text>{body}</office:text></office:body>"
                                  "</office:document-content>")
    return out.getvalue()


def test_the_blanks_collabora_writes_as_elements_are_in_an_odt_comments_words_and_its_sent_key_is_as_it_was():
    """Collabora writes the blank after a mention as ``<text:s/>``: read without it, "@Tom Reid" and "is" run together, and
    the comment is not found again in the editor's own list. The sent key is still made of the words without the blanks: a
    comment noted as sent before Nova read them is not sent once more."""
    note = ('<office:annotation><dc:creator>Avery Tremblay</dc:creator><dc:date>2026-12-15T09:00:00</dc:date>\n'
            '<text:p><text:a xlink:href="http://h/team/tom">@Tom Reid</text:a><text:s/>is it right?<text:tab/>Or<text:s text:c="3"/>'
            'not?</text:p>\n<text:p>Please<text:line-break/>say</text:p></office:annotation>')
    (c,) = filecomments.comments_in(_odt_file(f"<text:p>One.{note}</text:p>"), "odt")
    assert c["text"] == "@Tom Reid is it right?\tOr   not?\nPlease\nsay"
    assert c["sent_key"] == filecomments._hash(c["key"], "@Tom Reidis it right?Ornot?\nPleasesay") and "_told" not in c


def test_a_passage_over_several_paragraphs_keeps_its_lines_tabs_and_blanks_in_both_formats():
    odt = _odt_file(
        '<text:p>Before. <office:annotation office:name="n"><dc:creator>A</dc:creator><dc:date>2026-12-15T09:00:00</dc:date>'
        '<text:p>why<text:s/>so?</text:p></office:annotation>The pump<text:tab/>runs.</text:p><text:p>The<text:s text:c="2"/>valve'
        '<text:line-break/>closes<office:annotation-end office:name="n"/> here.</text:p>')
    assert filecomments.comments_in(odt, "odt")[0]["passage"] == "The pump\truns.\nThe  valve\ncloses"
    ref = '<w:commentRange%s w:id="0"/>'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/comments.xml", f'<w:comments xmlns:w="{W}"><w:comment w:id="0" w:author="A" w:date="2026-12-15T09:00:00Z">'
                                        "<w:p><w:r><w:t>why?</w:t></w:r></w:p></w:comment></w:comments>")
        z.writestr("word/document.xml", (
            f'<w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>Before. </w:t></w:r>{ref % "Start"}<w:r><w:t>The pump</w:t><w:tab/>'
            '<w:t>runs.</w:t></w:r></w:p><w:p><w:pPr><w:tabs><w:tab w:val="left" w:pos="720"/></w:tabs></w:pPr><w:r><w:t>The valve'
            f'</w:t><w:br/><w:t>closes</w:t></w:r>{ref % "End"}<w:r><w:t> here.</w:t></w:r></w:p></w:body></w:document>'))
    # the tab stop in the second paragraph's properties is no tab of its words
    assert filecomments.comments_in(out.getvalue(), "docx")[0]["passage"] == "The pump\truns.\nThe valve\ncloses"
