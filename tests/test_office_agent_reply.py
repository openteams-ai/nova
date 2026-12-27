"""An agent answers a comment inside an office file in that comment's own thread, in the file: written at once when
nobody has the file open, held while it is open and written when the sitting ends, and said on the record's page when
the file cannot take it. No Collabora runs: the hub's own office host (``Wopi``) is driven as Collabora drives it."""

import json
import pathlib

import pytest

from conftest import M
from nova import filecomments, filetext
from nova.hub import Denied, HubError
from nova.integrations import collabora as cool
from nova.integrations.wopi import Wopi
from nova.mentions import mentions_of

from test_file_comment_store import AGENT, _first, _kept, _notices, _thread, wopi_docs  # noqa: F401 - wopi_docs is a fixture
from test_office import _call, _open, docs, mock_cool  # noqa: F401 - fixtures
from test_office_comments import FIXTURES

REPLY = "The rate is forty litres a minute."


def _mention(hub, ref, w, blob):
    """Rana saves the file with a comment that mentions the agent, and the agent is asked: its mention row and the file."""
    after = _kept(w, hub, ref, blob, "rana", _thread(_first(AGENT)))
    return hub.db.mentions.find_one({"member": AGENT}), after


def _agent_comments(hub, ref):
    rec = hub.read_record(M(hub, "rana"), ref)
    data, _ = hub.read_file(M(hub, "rana"), ref, rec["file"]["blob"])
    return filecomments.comments_in(data, "odt"), data


@pytest.fixture
def ready(wopi_docs):
    hub, ref, blob, w = wopi_docs
    hub.editor = w
    hub.authz.write([("scheme:documents", "editor", f"member:{AGENT}")])
    yield hub, ref, blob, w
    del hub.editor


# ------------------------------------------------------------------------------------------ add_reply
@pytest.mark.parametrize("ext", ["docx", "odt"])
@pytest.mark.parametrize("src", ["code-threads", "code-first-save"])
def test_a_reply_is_a_comment_under_its_parent_and_changes_no_word(ext, src):
    data = (FIXTURES / f"{src}.{ext}").read_bytes()
    rows = filecomments.comments_in(data, ext)
    for parent in rows:  # a first comment, a reply, a reply to a reply, a point comment, a resolved one
        new, key = filecomments.add_reply(data, ext, parent["key"], "Analyst agent", "AA", "2026-12-15T19:30:00",
                                          'Rate & <ok> "yes"\nSecond line')
        got = filecomments.comments_in(new, ext)
        mine = [c for c in got if c["author"] == "Analyst agent"]
        assert len(got) == len(rows) + 1 and len(mine) == 1
        assert mine[0]["key"] == key and mine[0]["parent"] == parent["key"]
        assert mine[0]["text"] == 'Rate & <ok> "yes"\nSecond line'
        assert filetext.document_words(new, "x." + ext, "") == filetext.document_words(data, "x." + ext, "")
        assert [c["key"] for c in got if c is not mine[0]] == [c["key"] for c in rows]  # nothing else moved


def test_a_reply_to_a_comment_that_is_not_in_the_file_writes_nothing():
    data = (FIXTURES / "code-threads.docx").read_bytes()
    with pytest.raises(ValueError):
        filecomments.add_reply(data, "docx", "no-such-key", "A", "A", "2026-12-15T19:30:00", "x")
    with pytest.raises(ValueError):
        filecomments.add_reply(data, "xlsx", "k", "A", "A", "2026-12-15T19:30:00", "x")


# ------------------------------------------------------------------------------------------ the narrow write
def test_only_an_agents_reply_is_written_outside_review(ready):
    hub, ref, blob, w = ready
    rec = hub.read_record(M(hub, "rana"), ref)
    agent, rana = M(hub, AGENT), M(hub, "rana")
    with pytest.raises(Denied):  # a person's comments-only write stays a review's
        hub.update_record(rana, ref, {"file": rec["file"]}, _commented="file", _reply=True)
    with pytest.raises(Denied):  # and an agent's without saying it is a reply
        hub.update_record(agent, ref, {"file": rec["file"]}, _commented="file")
    with pytest.raises(Denied):  # one change only: the file
        hub.update_record(agent, ref, {"file": rec["file"], "title": "x"}, _commented="file", _reply=True)


# ------------------------------------------------------------------------------------------ the reply in the file
def test_the_agents_answer_is_written_into_the_comment_thread_when_the_file_is_closed(ready):
    hub, ref, blob, w = ready
    row, after = _mention(hub, ref, w, blob)
    before = hub.read_record(M(hub, "rana"), ref)
    got = mentions_of(hub).reply(M(hub, AGENT), row["id"], REPLY)
    assert got.get("in_file") is True, got.get("body")
    comments, data = _agent_comments(hub, ref)
    first = comments[0]
    mine = [c for c in comments if c["text"] == REPLY]
    assert len(mine) == 1 and mine[0]["parent"] == first["key"] and mine[0]["author"] == hub.member(AGENT)["name"]
    assert "Visitors sign in." in filetext.document_words(data, "Visitors.odt", "")
    after_rec = hub.read_record(M(hub, "rana"), ref)
    assert after_rec["file"]["blob"] != before["file"]["blob"]
    assert hub.db.mentions.get(row["id"])["answered"] is True
    assert hub.db.events.find_one({"action": "file.commented", "data.reply": True, "subject": ref})
    assert hub.db.events.find_one({"action": "mention.answered", "data.mention": row["id"]})
    assert not hub.db.live_comments.find_one({"ref": ref})  # nothing was put on the record's page
    # the file saved again later: the agent's own reply sends nothing to anyone
    n = hub.db.mentions.count({})
    _kept(w, hub, ref, after_rec["file"]["blob"], "rana", data)
    assert hub.db.mentions.count({}) == n
    # the record's version is a comments-only one: its saver is no author, so the reviewer may still approve
    last = hub.db.record_versions.find_one({"id": ref.split("/", 1)[1]}, sort=[("version", -1)])
    assert last["actor"] == AGENT and last.get("commented")


def test_one_agents_written_reply_is_not_sent_to_the_other_agent_in_the_thread_when_the_file_is_saved_again(ready):
    other = "billing-agent"
    hub, ref, blob, w = ready
    hub.authz.write([("scheme:documents", "viewer", f"member:{other}")])
    after = _kept(w, hub, ref, blob, "rana", _thread(_first(AGENT, other)))
    row = hub.db.mentions.find_one({"member": AGENT})
    assert len(_notices(hub, AGENT)) == 1 and len(_notices(hub, other)) == 1       # both are in the thread, each told once
    assert mentions_of(hub).reply(M(hub, AGENT), row["id"], REPLY).get("in_file") is True
    comments, data = _agent_comments(hub, ref)
    assert [c["parent"] for c in comments if c["text"] == REPLY] == [comments[0]["key"]]
    # someone saves the file again, as it now stands, with the first agent's reply in it: it is the first agent's own words, noted
    # as sent when written, so the second agent in the thread is not sent it as a follow-up (agents never bring each other in)
    _kept(w, hub, ref, hub.read_record(M(hub, "rana"), ref)["file"]["blob"], "rana", data)
    assert len(_notices(hub, AGENT)) == 1 and len(_notices(hub, other)) == 1


def test_while_the_file_is_open_the_answer_is_held_and_written_when_it_is_closed(ready):
    hub, ref, blob, w = ready
    row, after = _mention(hub, ref, w, blob)
    fid, token = _open(w, hub, ref, after, "rana")
    assert _call(w, "POST", fid, token, b"", override="LOCK", x_wopi_lock="L1")[0] == 200
    got = mentions_of(hub).reply(M(hub, AGENT), row["id"], REPLY)
    assert got["held"] is True and got["in_file"] is False
    assert [c for c in _agent_comments(hub, ref)[0] if c["text"] == REPLY] == []  # not in the file yet
    held = hub.db.office_replies.find_one({"ref": ref})
    assert held["text"] == REPLY and held["applied"] is False
    assert hub.db.mentions.get(row["id"])["answered"] is True
    from nova.web.live_pages import LivePages  # the record page says it waits
    page = LivePages.__dict__["_held_replies_html"](type("P", (), {"hub": hub, "_member_name": lambda s, m: m})(), ref)
    assert REPLY in page and "when the file is closed" in page
    assert _call(w, "POST", fid, token, b"", override="UNLOCK", x_wopi_lock="L1")[0] == 200
    assert [c["parent"] for c in _agent_comments(hub, ref)[0] if c["text"] == REPLY] == [_agent_comments(hub, ref)[0][0]["key"]]
    assert hub.db.office_replies.find_one({"ref": ref})["applied"] is True


def test_a_held_answer_is_written_before_a_move_too(ready):
    hub, ref, blob, w = ready
    row, after = _mention(hub, ref, w, blob)
    fid, token = _open(w, hub, ref, after, "rana")
    _call(w, "POST", fid, token, b"", override="LOCK", x_wopi_lock="L1")
    mentions_of(hub).reply(M(hub, AGENT), row["id"], REPLY)
    w.commit_pending(M(hub, "rana"), ref)  # a move of the record first settles the file
    assert not hub.db.office_replies.find_one({"ref": ref, "applied": False})
    assert [c for c in _agent_comments(hub, ref)[0] if c["text"] == REPLY]


def test_an_agent_that_may_not_change_the_file_gets_the_answer_on_the_record_page_with_the_reason(ready):
    hub, ref, blob, w = ready
    row, after = _mention(hub, ref, w, blob)
    hub.authz.delete([("scheme:documents", "editor", f"member:{AGENT}")])  # the agent may read it, not change it
    got = mentions_of(hub).reply(M(hub, AGENT), row["id"], REPLY)
    assert "in_file" not in got or got.get("in_file") is not True
    assert [c for c in _agent_comments(hub, ref)[0] if c["text"] == REPLY] == []
    thread = hub.db.live_comments.find_one({"ref": ref})
    assert thread and REPLY in json.dumps(thread, default=str) and "could not be written into the file" in json.dumps(thread, default=str)
    assert hub.db.mentions.get(row["id"])["answered"] is True


def test_a_mention_whose_comment_is_gone_is_answered_on_the_record_page(ready):
    hub, ref, blob, w = ready
    row, after = _mention(hub, ref, w, blob)
    hub.db.mentions.update({"_id": row["id"]}, {"$set": {"comment": "gone"}})
    mentions_of(hub).reply(M(hub, AGENT), row["id"], REPLY)
    assert hub.db.live_comments.find_one({"ref": ref}) and "no longer in the file" in json.dumps(
        hub.db.live_comments.find_one({"ref": ref}), default=str)


def _released(hub, ref):
    rtype, rid = ref.split("/", 1)
    hub.records.update(rtype, rid, {**hub.records.read(rtype, rid), "status": "released"})  # a locked state of a document


def test_a_locked_record_takes_no_reply_in_its_file(ready):
    hub, ref, blob, w = ready
    row, after = _mention(hub, ref, w, blob)
    _released(hub, ref)
    rec = hub.read_record(M(hub, "rana"), ref)
    other = hub.add_file(M(hub, "rana"), "Document", b"PK other", "Visitors.odt", cool.mime_of("odt"))
    with pytest.raises(HubError):  # the narrow write is no way round a lock
        hub.update_record(M(hub, AGENT), ref, {"file": other}, _commented="file", _reply=True, _files=(other["blob"],))
    mentions_of(hub).reply(M(hub, AGENT), row["id"], REPLY)
    assert hub.read_record(M(hub, "rana"), ref)["file"]["blob"] == rec["file"]["blob"]  # the file is as it was
    assert REPLY in json.dumps(hub.db.live_comments.find_one({"ref": ref}), default=str)  # the record's page has it


def test_an_agent_not_let_edit_the_type_writes_no_reply_in_a_file(ready):
    hub, ref, blob, w = ready
    row, after = _mention(hub, ref, w, blob)
    hub.authz.delete([("scheme:documents", "editor", f"member:{AGENT}")])
    rec = hub.read_record(M(hub, "rana"), ref)
    with pytest.raises(Denied):
        hub.update_record(M(hub, AGENT), ref, {"file": rec["file"]}, _commented="file", _reply=True)


def test_an_answer_that_can_never_go_into_the_file_is_on_the_record_at_once_though_the_file_is_open(ready):
    """Held, it would say it goes into the file when the file is closed, which is not so: an agent that may read and not
    change the document, and a workbook or a deck, whose comments hold no reply."""
    hub, ref, blob, w = ready
    hub.authz.delete([("scheme:documents", "editor", f"member:{AGENT}")])
    row, after = _mention(hub, ref, w, blob)
    fid, token = _open(w, hub, ref, after, "rana")
    assert _call(w, "POST", fid, token, b"", override="LOCK", x_wopi_lock="L1")[0] == 200
    got = mentions_of(hub).reply(M(hub, AGENT), row["id"], REPLY)
    assert got["body"].startswith(REPLY) and "may read the document but not change it" in got["body"]
    assert not hub.db.office_replies.find_one({"ref": ref}) and hub.db.live_comments.find_one({"ref": ref})["by"] == AGENT


@pytest.mark.parametrize("ext", ["xlsx", "ods", "pptx", "odp"])
def test_an_answer_to_a_comment_in_an_open_workbook_or_deck_is_a_thread_on_the_record_that_reaches_the_agent(ready, ext):
    from conftest import make_doc
    from nova.live import live_of
    hub, _, _, w = ready
    rana, name = M(hub, "rana"), M(hub, AGENT)["name"]
    src = (FIXTURES / f"code-sheets-mentions.{ext}").read_bytes()
    part = {"xlsx": "xl/comments1.xml", "pptx": "ppt/comments/comment1.xml"}.get(ext, "content.xml")
    att = hub.add_file(rana, "Document", src, f"Plan.{ext}", cool.mime_of(ext))
    ref = f"Document/{make_doc(hub, rana, {'title': 'Plan', 'number': 'SOP-091', 'status': 'draft', 'file': att})['id']}"
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(src)) as z:
        asked = filecomments.rewrite(src, {part: z.read(part).replace(b"@Sarah Martin please", f"@{name} please".encode())})
    after = _kept(w, hub, ref, att["blob"], "rana", asked)
    row = hub.db.mentions.find_one({"member": AGENT, "ref": ref})
    fid, token = _open(w, hub, ref, after, "rana")
    assert _call(w, "POST", fid, token, b"", override="LOCK", x_wopi_lock="L1")[0] == 200
    got = mentions_of(hub).reply(M(hub, AGENT), row["id"], REPLY)
    assert not hub.db.office_replies.find_one({"ref": ref})
    assert got["quote"] == f"@{name} please check the quantity" and got["body"].startswith(REPLY)
    assert f"a comment in Plan.{ext}" in got["body"] and "Word and text documents only" in got["body"]
    live_of(hub).reply(rana, ref, got["id"], "And the next one?")       # asked on, where the answer is
    assert hub.db.mentions.find_one({"member": AGENT, "ref": ref, "anchor": got["id"]})["follow_up"] is True
