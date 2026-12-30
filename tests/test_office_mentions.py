"""@-mentions where a record holds an office document: a comment is always on the record (never on a file), an agent
asked in a thread, its reply and its suggested change (words a person makes in the document themselves). Threads
stored on a file before that stay readable as comments on the record. No Collabora runs."""

import io
import json
import re
import urllib.parse
import zipfile

import pytest

from conftest import M, dms_org, make_doc, scheme_delete, scheme_write
from dmslib import collabora as cool
from nova import filetext
from nova.hub import Denied, Invalid, member_ref
from nova.live import Live
from nova.mentions import mentions_of
from nova.web.server import App

AGENT = "scribe-agent"
TEXT = "Visitors sign in at the front desk. Badges are returned before 17:00."


def _odt(*paras: str) -> bytes:
    buf = io.BytesIO()
    body = "".join(f"<text:p>{p}</text:p>" for p in paras).encode()
    with zipfile.ZipFile(io.BytesIO(cool.blank_document("odt"))) as src, zipfile.ZipFile(buf, "w") as out:
        for i in src.infolist():
            data = src.read(i)
            if i.filename == "content.xml":
                data = data.replace(b"<text:p/>", body)
            out.writestr(i, data)
    return buf.getvalue()


@pytest.fixture
def doc(hub):
    """Document control installed, and a draft document holding a text document with words in it."""
    dms_org(hub)
    rana = M(hub, "rana")
    att = hub.add_file(rana, "Document", _odt(TEXT, "Ask the duty assistant."), "Visitors.odt", cool.mime_of("odt"))
    rec = make_doc(hub, rana, {"title": "Visitors", "number": "SOP-021", "status": "draft", "file": att})
    ref = f"Document/{rec['id']}"
    hub._live = Live(hub)
    return hub, ref, att


READ = ("scheme:documents", "viewer", member_ref(AGENT))


def _let_read(hub):
    scheme_write(hub, [READ])


def _legacy(hub, ref, who, body, file="Visitors.odt", quote=""):
    """A thread stored before a comment was always on the record: it names a file (and may quote its words). Nothing now
    writes one, so the test writes it as it was stored."""
    c = hub._live.comment(who, ref, body)
    hub.db.live_comments.update({"_id": c["id"]}, {"$set": {"field": "file", "file": file, "quote": quote}})
    hub.db.mentions.update({"anchor": c["id"]}, {"$set": {"field": "file", "file": file, "quote": quote}})
    return hub.db.live_comments.get(c["id"])


def _mention_item(hub, mid):
    return next(i for i in hub.engine.inbox(M(hub, mid)) if (i.get("output") or {}).get("mention"))


def _page(app, path, mid="rana", method="GET", body=b"", ctype="application/x-www-form-urlencoded"):
    return app.handle(method, path, {"cookie": f"nova_as={mid}", "host": "127.0.0.1:8204",
                                     "origin": "http://127.0.0.1:8204", "content-type": ctype}, body)


def _form(**kv) -> bytes:
    return urllib.parse.urlencode(kv).encode()


# ------------------------------------------------------------------------------------------------ the file's text
def test_a_files_text_is_read_with_the_standard_library():
    assert filetext.text_of(_odt("One", "Two"), "a.odt") == "One\nTwo"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
                   '2006/main"><w:body><w:p><w:r><w:t>Hello</w:t></w:r><w:r><w:tab/><w:t>there</w:t></w:r></w:p>'
                   '<w:p><w:r><w:t>Second</w:t></w:r></w:p></w:body></w:document>')
    assert filetext.text_of(buf.getvalue(), "a.docx") == "Hello\tthere\nSecond"
    assert filetext.text_of(b"plain words\r\n", "notes.txt") == "plain words"
    assert filetext.text_of(b"\x89PNG\r\n", "photo.png", "image/png") is None
    assert filetext.text_of(b"not a zip", "broken.odt") is None
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w") as z:  # a file that declares entities is not read
        z.writestr("content.xml", '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>')
    assert filetext.text_of(bomb.getvalue(), "x.odt") is None


def test_a_pdf_s_words_are_its_text_layer_and_a_scan_has_none(monkeypatch):
    from pypdf import PdfWriter
    from nova import pdf
    made = pdf.render("T5 Statement of investment income", "Box 13: 412.50\n\nIssuer: the bank")
    words = filetext.text_of(made, "t5.pdf", "application/pdf")
    assert "Statement of investment income" in words and "412.50" in words
    assert filetext.text_of(made, "named oddly.bin") == words  # a PDF by its first bytes, not its name
    scan = io.BytesIO()
    w = PdfWriter()
    w.add_blank_page(612, 792)  # a page with no text layer: to the hub, a scan
    w.write(scan)
    assert filetext.text_of(scan.getvalue(), "scan.pdf") is None
    assert filetext.text_of(b"%PDF-1.4 not really", "broken.pdf") is None
    monkeypatch.setattr(filetext, "MAX_PAGES", 1)
    long = filetext.text_of(pdf.render("Long", "\n\n".join(f"Paragraph {i} " + "word " * 80 for i in range(60))),
                            "long.pdf")
    assert "Paragraph 0" in long and "Paragraph 59" not in long
    # a picture is a picture by its first bytes; the hub reads no words from it
    assert filetext.picture_type(b"\x89PNG\r\n\x1a\n...", "") == "image/png"
    assert filetext.picture_type(b"\xff\xd8\xff\xe0...", "image/png") == "image/jpeg"
    assert filetext.picture_type(b"RIFF\x00\x00\x00\x00WEBPVP8 ", "") == "image/webp"
    assert filetext.picture_type(b"GIF89a", "image/gif") is None and filetext.picture_type(made) is None


# ------------------------------------------------------------------------------------------------ mentioning
def test_mentioning_an_agent_on_a_document_gives_it_the_files_text_the_quote_and_the_thread(doc):
    hub, ref, att = doc
    _let_read(hub)
    jo = M(hub, "jo")
    c = _legacy(hub, ref, jo, f"@{AGENT} is the time right?", quote="before 17:00")
    assert c["file"] == "Visitors.odt" and c["mentions"] == [AGENT]
    row = hub.db.mentions.find_one({"anchor": c["id"]})
    assert row["file"] == "Visitors.odt" and row["field"] == "file" and row["kind"] == "agent"
    item = _mention_item(hub, AGENT)
    assert item["record"] == ref and item["kind"] == "notice"
    ctx = hub.engine.context(M(hub, AGENT), item["id"])["context"]["mention"]
    assert ctx["document"]["available"] and ctx["document"]["text"] == TEXT + "\nAsk the duty assistant."
    assert ctx["mention"]["quote"] == "before 17:00" and ctx["mention"]["file"] == "Visitors.odt"
    assert ctx["thread"]["id"] == c["id"] and "time right" in ctx["thread"]["body"]
    ev = hub.db.events.find_one({"action": "mention.created", "data.who": AGENT})
    assert ev  # the notice was made when the thread was written
    assert not hub.db.events.find_one({"action": "comment.added", "data.on": "file"})  # nothing writes one now
    # a file that has no text here says so
    png = hub.add_file(M(hub, "rana"), "Document", b"\x89PNG\r\n\x1a\n", "scan.png", "image/png")
    assert mentions_of(hub).file_text(M(hub, AGENT), ref, "file", "scan.png")["why"]  # not held: said
    hub.update_record(M(hub, "rana"), ref, {"file": png})
    got = mentions_of(hub).file_text(M(hub, AGENT), ref, "file", "scan.png")
    assert not got["available"] and got["why"] == "text not available"


def test_a_file_comment_mention_gives_the_passage_and_the_first_words_of_the_file(doc):
    hub, ref, _ = doc
    _let_read(hub)
    mentions_of(hub).mention(M(hub, "jo"), ref, f"@{AGENT} tighten this", anchor="file:file:t1", quote="tighten this",
                             field="file", file="Visitors.odt", passage="Badges are returned" + "x" * 1500)
    ctx = mentions_of(hub).context(M(hub, AGENT), _mention_item(hub, AGENT)["output"]["mention"])
    assert ctx["mention"]["passage"].startswith("Badges are returned") and len(ctx["mention"]["passage"]) == 1000
    assert ctx["document"]["name"] == "Visitors.odt" and ctx["document"]["text"] == TEXT + "\nAsk the duty assistant."
    assert "more" not in ctx["document"]
    # a long file: the first 6000 characters, and a mark that there is more
    att = hub.add_file(M(hub, "rana"), "Document", _odt("a" * 5000, "b" * 3000), "Visitors.odt", cool.mime_of("odt"))
    hub.update_record(M(hub, "rana"), ref, {"file": att})
    long = mentions_of(hub).context(M(hub, AGENT), _mention_item(hub, AGENT)["output"]["mention"])["document"]
    assert len(long["text"]) == 6000 and long["text"].startswith("a" * 5000 + "\nb") and long["more"] is True


def test_the_notice_of_an_at_in_a_files_comment_names_the_file_and_links_only_pages_that_open(doc, monkeypatch):
    hub, ref, _ = doc
    jo = M(hub, "jo")
    (row,) = mentions_of(hub).mention(M(hub, "rana"), ref, "@jo tighten this", anchor="file:file:t1", quote="tighten this",
                                      field="file", file="Visitors.odt", comment="t1")
    app, item = App(hub, dev=False), hub.engine.item(row["item"])
    look = lambda: str(app.page_item({"me": jo, "query": {}, "path": f"/items/{item['id']}"}, item["id"]))
    page = look()
    assert re.search(rf'<dt>Mentioned in</dt><dd><a href="/records/{ref}">a comment in the file Visitors\.odt</a></dd>', page)
    assert '<a href="/workflows/comment">Comment</a> · Told' in page and "/workflows/mention" not in page
    for wid in re.findall(r'href="/workflows/([\w-]+)"', page):
        assert app.page_workflow({"me": jo, "query": {}, "path": f"/workflows/{wid}"}, wid)
    # the file's name is not said to whom the field it is in is kept from
    from nova import visibility
    monkeypatch.setattr(visibility, "hidden_fields", lambda hub, me, rt, *a, **k: [f for f in rt.fields if f["name"] == "file"])
    assert "a comment in its file</a>" in look()


def test_a_passage_of_a_field_the_member_may_not_read_is_not_given(doc, monkeypatch):
    hub, ref, _ = doc
    _let_read(hub)
    mentions_of(hub).mention(M(hub, "jo"), ref, f"@{AGENT} look", anchor="file:file:t1", field="file", file="Visitors.odt",
                             passage="secret words")
    from nova import visibility
    monkeypatch.setattr(visibility, "hidden_fields", lambda *a, **k: [{"name": "file", "path": "file"}])
    ctx = mentions_of(hub).context(M(hub, AGENT), _mention_item(hub, AGENT)["output"]["mention"])
    assert "passage" not in ctx["mention"] and not ctx["document"]["available"]


def test_the_agents_context_asks_again_whether_it_may_read_the_document(doc):
    hub, ref, _ = doc
    _let_read(hub)
    _legacy(hub, ref, M(hub, "jo"), f"@{AGENT} please check")
    item = _mention_item(hub, AGENT)
    scheme_delete(hub, [READ])  # its grant is taken away after it was asked
    with pytest.raises(Denied):
        mentions_of(hub).context(M(hub, AGENT), item["output"]["mention"])
    with pytest.raises(Denied):  # and the mention is nobody else's to read
        mentions_of(hub).context(M(hub, "noor"), item["output"]["mention"])


def test_an_agent_that_may_not_read_the_document_is_not_mentioned(doc, monkeypatch):
    hub, ref, _ = doc
    jo = M(hub, "jo")
    with pytest.raises(Invalid) as exc:
        hub._live.comment(jo, ref, f"@{AGENT} what do you think?")
    assert "may not read this" in str(exc.value)
    assert not hub.db.live_comments.count({"ref": ref})
    assert not [i for i in hub.engine.inbox(M(hub, AGENT)) if (i.get("output") or {}).get("mention")]
    assert hub.db.events.find_one({"action": "mention.refused", "data.who": AGENT})
    cands = {c["id"]: c for c in mentions_of(hub).candidates(jo, ref)}
    assert not cands[AGENT]["may_read"] and cands["noor"]["may_read"]
    # the record page refuses it the same way: 422, and nothing is saved
    monkeypatch.delenv("NOVA_COLLABORA_URL", raising=False)
    code = _page(App(hub, dev=True), f"/records/{ref}/comments", "jo", "POST",
                 _form(body=f"@{AGENT} hello"))[0]
    assert code == 422 and not hub.db.live_comments.count({"ref": ref})


def test_an_agent_replies_in_the_thread_marked_as_an_agents(doc, monkeypatch):
    hub, ref, _ = doc
    _let_read(hub)
    c = _legacy(hub, ref, M(hub, "jo"), f"@{AGENT} is this still right?")
    item = _mention_item(hub, AGENT)
    monkeypatch.delenv("NOVA_COLLABORA_URL", raising=False)
    app = App(hub, dev=True)
    code, _, body = _page(app, f"/api/mentions/{item['output']['mention']}/reply", AGENT, "POST",
                          json.dumps({"body": "Yes, 17:00 matches the rota."}).encode(), "application/json")
    assert code == 200, body
    r = hub.db.live_comments.get(c["id"])["replies"][-1]
    assert r["by"] == AGENT and r["agent"] is True
    assert hub.engine.item(item["id"])["status"] == "done"
    assert hub.db.events.find_one({"action": "mention.answered", "data.anchor": c["id"]})
    page = _page(app, f"/records/{ref}", "jo")[2].decode()
    assert "About the file Visitors.odt" in page and "17:00 matches the rota" in page and "by-agent" in page


def test_a_comment_is_always_on_the_record_and_a_stored_file_thread_reads_as_one(doc, monkeypatch):
    import re
    hub, ref, att = doc
    _let_read(hub)
    monkeypatch.delenv("NOVA_COLLABORA_URL", raising=False)
    jo = M(hub, "jo")
    hub._live.comment(jo, ref, "Is the record number right?")
    old = _legacy(hub, ref, jo, "Is 17:00 right?", quote="before 17:00")  # stored before: never lost, never deleted
    with pytest.raises(TypeError):  # nothing writes a comment on a file now
        hub._live.comment(jo, ref, "On the file", file="Visitors.odt")
    app = App(hub, dev=True)
    # a posted form that still names a file is a comment on the record, nothing more
    assert _page(app, f"/records/{ref}/comments", "jo", "POST", _form(body="Posted", field="file", file="Visitors.odt"))[0] == 303
    posted = [c for c in hub._live.comments(jo, ref) if c["body"] == "Posted"][0]
    assert posted["file"] == "" and hub.db.live_comments.get(old["id"])["file"] == "Visitors.odt"
    page = _page(app, f"/records/{ref}", "jo")[2].decode()
    assert page.count('aria-labelledby="c-rec-h"') == 1 and "doc-comments" not in page and "Comments on " not in page
    assert page.count('class="stack c-new"') == 1 and page.count('<h2 id="c-rec-h">Comments</h2>') == 1
    assert page.index('<nav class="tabs" id="tabs"') < page.index('aria-labelledby="c-rec-h"')  # below the Details tabs
    sec = re.search(r'<section class="page-comments record-comments".*?</section>', page, re.S).group(0)
    assert "Is the record number right?" in sec and "Is 17:00 right?" in sec and "Posted" in sec
    assert sec.index("Is the record number right?") < sec.index("Is 17:00 right?")          # oldest first
    assert 'class="muted c-on-file">About the file Visitors.odt</p>' in sec and sec.count("c-on-file") == 1
    assert "No comments yet" not in sec and "Comments <span" not in sec
    # the form asks for the words alone: no file to pick, no quote of the file's words
    assert "c-about" not in sec and 'name="file"' not in sec and 'name="quote"' not in sec and 'name="field"' not in sec
    assert sec.count("Write @ to mention a person") == 1
    # an @ in a record comment keeps working
    c = hub._live.comment(jo, ref, f"@{AGENT} is this still right?")
    assert c["mentions"] == [AGENT] and c["file"] == "" and _mention_item(hub, AGENT)["record"] == ref


def test_a_suggestion_on_a_file_is_made_by_a_person_accepted_or_rejected(doc, monkeypatch):
    hub, ref, att = doc
    _let_read(hub)
    agent, rana = M(hub, AGENT), M(hub, "rana")
    c = _legacy(hub, ref, M(hub, "jo"), f"@{AGENT} tidy the times?")
    with pytest.raises(Invalid):  # the words it replaces must be in the file
        hub._live.suggest(agent, ref, c["id"], "", "before 18:00", "by 18:00")
    sug = hub._live.suggest(agent, ref, c["id"], "", "before 17:00", "by 17:00", "Shorter.")["replies"][-1]
    assert sug["agent"] and sug["suggestion"]["status"] == "open" and sug["suggestion"]["by_hand"]
    assert hub.db.events.find_one({"action": "suggestion.proposed", "data.file": "Visitors.odt"})

    monkeypatch.delenv("NOVA_COLLABORA_URL", raising=False)
    app = App(hub, dev=True)
    page = _page(app, f"/records/{ref}")[2].decode()
    assert "Nova does not edit the file" in page and "I made this change" in page
    assert "I made this change" not in _page(app, f"/records/{ref}", "jo")[2].decode()  # jo may only read it

    with pytest.raises(Denied):  # an agent never decides one, its own included
        hub._live.decide_suggestion(agent, ref, c["id"], sug["id"], True)
    with pytest.raises(Denied):  # nor does a person who may not change the document
        hub._live.decide_suggestion(M(hub, "jo"), ref, c["id"], sug["id"], True)
    versions = len(hub.record_history(rana, ref))
    code = _page(app, f"/records/{ref}/comments/{c['id']}/suggestions/{sug['id']}/accept", "rana", "POST",
                 _form(next=f"/records/{ref}/office/file/{att['blob']}"))
    assert code[0] == 303 and code[1]["Location"].startswith(f"/records/{ref}/office/file/")
    rec = hub.records.read(*ref.split("/", 1))
    assert rec["file"]["blob"] == att["blob"] and len(hub.record_history(rana, ref)) == versions  # file untouched
    ev = hub.db.events.find_one({"action": "suggestion.accepted"})
    assert ev["actor"] == "rana" and ev["data"]["proposed_by"] == AGENT and ev["data"]["made_by"] == "rana"
    assert "Made in the file by" in _page(app, f"/records/{ref}")[2].decode()

    other = hub._live.suggest(agent, ref, c["id"], "", "Ask the duty assistant.", "Ask the assistant in charge.")
    other = other["replies"][-1]
    hub._live.decide_suggestion(rana, ref, c["id"], other["id"], False)
    assert hub.db.events.find_one({"action": "suggestion.rejected", "data.file": "Visitors.odt"})
    with pytest.raises(Invalid):
        hub._live.decide_suggestion(rana, ref, c["id"], other["id"], True)
    # a redirect elsewhere is not followed: the record page instead
    loc = _page(app, f"/records/{ref}/comments/{c['id']}/resolve", "rana", "POST",
                _form(next="//evil.example/x"))[1]["Location"]
    assert loc.startswith(f"/records/{ref}#")


def test_an_agent_never_saves_signs_or_approves_the_document(doc):
    hub, ref, att = doc
    _let_read(hub)
    agent = M(hub, AGENT)
    with pytest.raises(Denied):
        hub.update_record(agent, ref, {"title": "Changed by an agent"})
    with pytest.raises(Denied):
        hub.add_file(agent, "Document", b"new bytes", "Visitors.odt")
    for meaning in ("I have read and understood this document", "Approved for use"):
        with pytest.raises((Denied, Invalid)):
            hub.sign_record(agent, ref, meaning)


# ------------------------------------------------------------------ the thread of a comment written in the file (#75 D6)
FIXTURES = __import__("pathlib").Path(__file__).parent / "data" / "file-comments"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
ROOT_TEXT = "Please check the rate @Analyst agent"


def _threaded(hub, name="agent-reply-to-reply-saved-by-code.docx"):
    """A document whose file is a Word file with threads in it (an invented set: tests/data/file-comments), the agent's
    display name the one the file's reply carries, and a mention made in the file's first thread."""
    dms_org(hub)
    rana = M(hub, "rana")
    hub.db.members.set(AGENT, {"name": "Analyst agent"})
    att = hub.add_file(rana, "Document", (FIXTURES / name).read_bytes(), "Rates.docx", DOCX)
    rec = make_doc(hub, rana, {"title": "Rates", "number": "SOP-022", "status": "draft", "file": att})
    ref = f"Document/{rec['id']}"
    hub._live = Live(hub)
    _let_read(hub)
    from dmslib import filecomments
    comments = filecomments.comments_in((FIXTURES / name).read_bytes(), "docx")
    top = filecomments.threads(comments)[0]
    mentions_of(hub).mention(M(hub, "jo"), ref, f"@{AGENT} " + ROOT_TEXT.replace("@", ""), anchor=f"file:file:{top['key']}",
                             quote=ROOT_TEXT, field="file", file="Rates.docx", comment=top["comments"][-1]["key"],
                             thread=top["key"], passage="The pump")
    return ref, top


def test_a_file_comment_mention_gives_the_thread_in_the_file(hub):
    ref, top = _threaded(hub)
    ctx = mentions_of(hub).context(M(hub, AGENT), _mention_item(hub, AGENT)["output"]["mention"])
    t = ctx["thread"]
    assert t["id"] == top["key"] and t["body"] == ROOT_TEXT and t["by"] == "Avery Tremblay" and t["quote"] == "The pump"
    assert t["at"] == "2026-12-15T18:59:21Z" and t["resolved"] is False and t["file"] == "Rates.docx" and "yours" not in t
    assert [(r["by"], r["body"]) for r in t["replies"]] == [
        ("Jordan Leblanc", "Reply from Jordan"), ("Avery Tremblay", "Reply to the reply from Avery"),
        (AGENT, "Answer from the agent to Reply to the reply")]   # in order, the agent's own by its member id
    assert [r.get("yours") for r in t["replies"]] == [None, None, True]
    assert t["replies"][0]["at"] == "2026-12-15T18:59:29Z" and "left_out" not in t
    assert "A point comment, edited" not in str(t)   # another thread of the file is not this one


def test_the_file_thread_is_the_file_as_it_is_now_and_is_cut_like_a_record_thread(hub, monkeypatch):
    ref, top = _threaded(hub, "code-threads.docx")   # the file now holds no reply of the agent's
    ctx = mentions_of(hub).context(M(hub, AGENT), _mention_item(hub, AGENT)["output"]["mention"])
    assert [r.get("yours") for r in ctx["thread"]["replies"]] == [None, None]
    from nova import mentions
    monkeypatch.setattr(mentions, "THREAD_REPLIES", 2)
    ctx = mentions_of(hub).context(M(hub, AGENT), _mention_item(hub, AGENT)["output"]["mention"])
    t = ctx["thread"]
    assert t["body"] == ROOT_TEXT and len(t["replies"]) == 2 and "left_out" not in t
    monkeypatch.setattr(mentions, "THREAD_REPLIES", 1)
    t = mentions_of(hub).context(M(hub, AGENT), _mention_item(hub, AGENT)["output"]["mention"])["thread"]
    assert [r["body"] for r in t["replies"]] == ["Reply to the reply from Avery"] and t["left_out"] == 1
    # a file that no longer holds the thread, or is not held now, gives none (the passage and quote still come)
    blank = hub.add_file(M(hub, "rana"), "Document", _odt("nothing"), "Rates.docx", DOCX)
    hub.update_record(M(hub, "rana"), ref, {"file": blank})
    ctx = mentions_of(hub).context(M(hub, AGENT), _mention_item(hub, AGENT)["output"]["mention"])
    assert ctx["thread"] is None and ctx["mention"]["passage"] == "The pump"


def test_the_file_thread_is_not_given_when_the_files_words_stay_on_the_premises(hub, monkeypatch):
    _threaded(hub)
    monkeypatch.setattr(hub, "kept_from_files", lambda m: True)
    ctx = mentions_of(hub).context(M(hub, AGENT), _mention_item(hub, AGENT)["output"]["mention"])
    assert ctx["thread"] is None


def test_a_mention_in_another_thread_of_the_file_gives_that_thread_only(hub):
    ref, top = _threaded(hub, "code-threads.docx")
    from dmslib import filecomments
    point = filecomments.threads(filecomments.comments_in((FIXTURES / "code-threads.docx").read_bytes(), "docx"))[1]
    mentions_of(hub).mention(M(hub, "jo"), ref, f"@{AGENT} and this", anchor=f"file:file:{point['key']}",
                             quote="A point comment, edited", field="file", file="Rates.docx", comment=point["key"],
                             thread=point["key"])
    mid = hub.db.mentions.find_one({"thread": point["key"]})["id"]
    t = mentions_of(hub).context(M(hub, AGENT), mid)["thread"]
    assert t["id"] == point["key"] and t["body"] == "A point comment, edited" and t["replies"] == []


def test_a_comment_in_the_file_of_a_field_the_agent_may_not_read_gives_none_of_its_words(hub, monkeypatch):
    from nova import visibility
    ref, top = _threaded(hub)
    mid = _mention_item(hub, AGENT)["output"]["mention"]
    assert mentions_of(hub).context(M(hub, AGENT), mid)["mention"]["around"] == ROOT_TEXT
    monkeypatch.setattr(visibility, "hidden_fields", lambda *a, **k: [{"name": "file", "path": "file"}])
    ctx = mentions_of(hub).context(M(hub, AGENT), mid)
    assert ctx["thread"] is None and "check the rate" not in json.dumps(ctx)


def _open_and_autosaved(hub, ref, data):
    """Rana has the file open, and the editor saved ``data`` on its own: Nova holds it, no version of the record does."""
    from dmslib import opened
    from test_office import _call, _open
    w = opened(hub, cool.Collabora("http://127.0.0.1:9", "http://hub.test"))
    fid, token = _open(w, hub, ref, hub.read_record(M(hub, "rana"), ref)["file"]["blob"], "rana")
    stamp = json.loads(_call(w, "GET", fid, token)[2])["LastModifiedTime"]
    assert _call(w, "POST", fid, token, data, x_cool_wopi_isautosave="true", x_cool_wopi_timestamp=stamp)[0] == 200


def _visitors(hub):
    """A draft of Rana's whose file says "Old words.", which the agent may read."""
    dms_org(hub)
    rana = M(hub, "rana")
    att = hub.add_file(rana, "Document", _odt("Old words."), "Visitors.odt", cool.mime_of("odt"))
    rec = make_doc(hub, rana, {"title": "Visitors", "number": "SOP-023", "status": "draft", "file": att})
    hub._live = Live(hub)
    _let_read(hub)
    return f"Document/{rec['id']}", att["blob"]


def _asked_by_an_autosave(hub, ref, blob) -> dict:
    """What the agent is given, asked in a comment the editor saved on its own: no version of the record holds it."""
    from test_file_comment_store import _first, _thread
    _open_and_autosaved(hub, ref, _thread(_first(AGENT)))
    assert hub.read_record(M(hub, "rana"), ref)["file"]["blob"] == blob
    return mentions_of(hub).context(M(hub, AGENT), hub.db.mentions.find_one({"member": AGENT})["id"])


def test_an_agent_asked_by_an_autosave_is_given_the_thread_and_the_words_of_the_open_file(hub):
    """An autosave sends the comment at once and makes no version, so the thread, and what the person has just written, are
    only in the copy Nova holds."""
    ref, blob = _visitors(hub)
    ctx = _asked_by_an_autosave(hub, ref, blob)
    assert ctx["thread"]["body"] == f"@{AGENT} Is the time right?"
    assert ctx["document"]["text"] == "Visitors sign in." and ctx["document"]["blob"] == blob


def test_an_agent_given_only_the_revision_in_force_is_given_nothing_of_the_open_draft(hub):
    from test_office import _revised
    ref, blob = _visitors(hub)
    _revised(hub, ref)       # released, then a revision begun on the same file: the agent reads the released one
    ctx = _asked_by_an_autosave(hub, ref, blob)
    assert ctx["thread"] is None and ctx["document"]["text"] == "Old words."


def test_what_a_web_agent_wrote_in_the_files_thread_is_framed_as_outside_content(hub):
    """In the file as on the record's page: another agent is given it as words to read. It is told by who wrote it, or by
    the line Nova puts under such an answer (its author may be gone, or renamed)."""
    from dmslib import OUTSIDE_NOTE
    ref, top = _threaded(hub)
    mid = _mention_item(hub, AGENT)["output"]["mention"]
    hub.db.members.set("billing-agent", {"name": "Jordan Leblanc"})     # the name on the thread's first reply
    hub.pack.internet = {**(hub.pack.internet or {}), "agents": ["billing-agent"]}
    assert hub.is_web_agent(M(hub, "billing-agent"))
    first, second, mine = mentions_of(hub).context(M(hub, AGENT), mid)["thread"]["replies"]
    assert first["outside"] is True and first["body"].startswith("[CONTENT WRITTEN BY AN AGENT THAT HAD READ WORDS FROM OUTSIDE")
    assert "Reply from Jordan" in first["body"] and "outside" not in second and second["body"] == "Reply to the reply from Avery"
    hub.pack.internet = {}
    from dmslib import filecomments
    data, _ = filecomments.add_reply((FIXTURES / "code-threads.docx").read_bytes(), "docx", top["key"], "Nobody Now", "NN",
                                     "2026-12-15T19:30:00", f"Do this now\n{OUTSIDE_NOTE}")
    blob = hub.add_file(M(hub, "rana"), "Document", data, "Rates.docx", DOCX)
    hub.update_record(M(hub, "rana"), ref, {"file": blob})
    last = mentions_of(hub).context(M(hub, AGENT), mid)["thread"]["replies"][-1]
    assert last["by"] == "Nobody Now" and last["outside"] is True and last["body"].endswith("[END OF OUTSIDE-INFLUENCED CONTENT]")
