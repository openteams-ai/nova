"""An agent with internet access that the pack lets comment (``internet.comments``) answers a comment inside an office file in
that comment's own thread, in the file, as any agent does: the one thing written to a record in its name. Everything around
that one write stays refused: another file, another record, another moment, a locked record, a web agent not let comment."""

import json

import pytest

from conftest import M
from nova import filecomments, filetext, visibility, web_access
from nova.hub import Denied
from nova.integrations import collabora as cool
from nova.integrations.wopi import OUTSIDE_NOTE
from nova.mentions import mentions_of

from test_file_comment_store import AGENT, _first, _kept, _reply, _thread, wopi_docs  # noqa: F401 - wopi_docs is a fixture
from test_office import _call, _open, docs, mock_cool  # noqa: F401 - fixtures
from test_office_agent_reply import REPLY, _agent_comments, _mention, _released


@pytest.fixture
def web(wopi_docs):
    """The agent reads documents and the web, holds no write, and the pack lets it answer a mention."""
    hub, ref, blob, w = wopi_docs
    hub.editor = w
    hub.pack.internet = {**(hub.pack.internet or {}), "agents": [AGENT], "comments": [AGENT]}
    assert hub.is_web_agent(M(hub, AGENT)) and hub.web_comments(M(hub, AGENT))
    yield hub, ref, blob, w
    del hub.editor


def _in_file(hub, ref):
    comments, data = _agent_comments(hub, ref)
    return comments, [c for c in comments if c["text"].startswith(REPLY)], data


def _by_agent(hub, after):
    return [e for e in hub.db.events.find({"actor": AGENT}, sort="seq") if e["seq"] > after]


def test_a_web_agent_answers_in_the_comments_own_thread_in_the_file_and_says_it_reads_the_web(web):
    hub, ref, blob, w = web
    row, after = _mention(hub, ref, w, blob)
    words = filetext.document_words(_agent_comments(hub, ref)[1], "Visitors.odt", "")
    mark, notices = hub.track.head()["seq"], hub.db.mentions.count({})
    got = mentions_of(hub).reply(M(hub, AGENT), row["id"], REPLY)
    assert got.get("in_file") is True, got.get("body")
    comments, mine, data = _in_file(hub, ref)
    assert len(mine) == 1 and mine[0]["parent"] == comments[0]["key"] and mine[0]["author"] == hub.member(AGENT)["name"]
    assert mine[0]["text"].endswith(OUTSIDE_NOTE)  # whoever reads the file is told what wrote it
    assert filetext.document_words(data, "Visitors.odt", "") == words  # no word of the document changed
    assert not hub.db.live_comments.find_one({"ref": ref})  # nothing on the record's page
    assert hub.db.mentions.get(row["id"])["answered"] is True
    # that write and the events that close the mention, and nothing else of its
    events = _by_agent(hub, mark)
    assert {e["action"] for e in events} <= (web_access.FILE_REPLY_ACTIONS | web_access.MENTION_ACTIONS | {"record.viewed"})
    assert next(e for e in events if e["action"] == "file.commented")["data"]["outside"] is True
    # it names nobody, and the file saved again, its comment written anew by the editor, tells nobody
    assert hub.db.mentions.count({}) == notices
    hub.db.file_comments.delete({"by": AGENT})
    _kept(w, hub, ref, hub.read_record(M(hub, "rana"), ref)["file"]["blob"], "rana", data)
    assert hub.db.mentions.count({}) == notices


def test_while_the_file_is_open_its_answer_is_held_and_written_when_it_is_closed(web):
    hub, ref, blob, w = web
    row, after = _mention(hub, ref, w, blob)
    fid, token = _open(w, hub, ref, after, "rana")
    assert _call(w, "POST", fid, token, b"", override="LOCK", x_wopi_lock="L1")[0] == 200
    got = mentions_of(hub).reply(M(hub, AGENT), row["id"], REPLY)
    assert got["held"] is True and not _in_file(hub, ref)[1]
    assert _call(w, "POST", fid, token, b"", override="UNLOCK", x_wopi_lock="L1")[0] == 200
    held = hub.db.office_replies.find_one({"ref": ref})
    assert held["applied"] is True and not held["why"]
    assert len(_in_file(hub, ref)[1]) == 1
    # written once: the same reply again finds itself in the file and writes nothing more (noted as sent, no error)
    assert w._write_reply(held) == ""
    assert len(_in_file(hub, ref)[1]) == 1


def test_a_held_answer_is_written_only_as_it_was_given(web):
    hub, ref, blob, w = web
    row, after = _mention(hub, ref, w, blob)
    fid, token = _open(w, hub, ref, after, "rana")
    _call(w, "POST", fid, token, b"", override="LOCK", x_wopi_lock="L1")
    mentions_of(hub).reply(M(hub, AGENT), row["id"], REPLY)
    held = hub.db.office_replies.find_one({"ref": ref})
    for change in ({"text": "Other words"}, {"_id": "or-none"}, {"mention": "mn-none"}, {"parent": "elsewhere"}):
        assert w._write_reply({**held, **change})
    hub.pack.internet = {**hub.pack.internet, "comments": []}  # the pack stopped letting it comment since
    assert "may not reply in a file" in w._write_reply(held)
    assert len(_agent_comments(hub, ref)[0]) == 1


def test_nothing_else_is_written_to_a_file_in_its_name(web):
    hub, ref, blob, w = web
    row, after = _mention(hub, ref, w, blob)
    agent, rec = M(hub, AGENT), hub.read_record(M(hub, "rana"), ref)
    other = hub.add_file(M(hub, "rana"), "Document", b"PK other", "Visitors.odt", cool.mime_of("odt"))
    reply = {"_id": "or-1", "ref": ref, "field": "file", "name": "Visitors.odt", "parent": row["comment"],
             "author": AGENT, "mention": row["id"], "text": REPLY, "applied": False}

    def swap():
        hub.update_record(agent, ref, {"file": other}, _commented="file", _reply=True, _files=(other["blob"],))
    with pytest.raises(Denied, match="may not change a file"):  # the record's narrow write, called by itself
        swap()
    with pytest.raises(Denied):  # a file of its own
        hub.add_file(agent, "Document", b"PK mine", "Visitors.odt", cool.mime_of("odt"), _commenting=True)
    assert "may not reply in a file" in w._write_reply(reply)  # a reply nobody is waiting for: it is not answering
    ms = mentions_of(hub)
    with ms.answering(agent, row):
        with pytest.raises(Denied):  # answering opens the comment, not the record
            swap()
        with w._replying(agent, reply, b"the file"):  # while it is written: these events on this record and file alone
            for action, subject in (("file.added", "file:" + "0" * 64), ("file.added", ref), ("record.updated", "Document/x"),
                                    ("record.transitioned", ref), ("record.created", ref), ("run.started", ref)):
                with pytest.raises(Denied):
                    hub.track.append(agent, action, subject)
            hub.track.append(agent, "file.commented", ref, data={})
        with pytest.raises(Denied):  # and it ends with the write
            hub.track.append(agent, "file.commented", ref, data={})
    assert hub.read_record(M(hub, "rana"), ref)["file"]["blob"] == rec["file"]["blob"]


def test_a_comment_no_person_made_is_not_answered_in_the_file(web):
    hub, ref, blob, w = web
    row, after = _mention(hub, ref, w, blob)
    hub.db.mentions.set(row["id"], {"by": AGENT})
    row = hub.db.mentions.get(row["id"])
    reply = {"_id": "or-1", "ref": ref, "field": "file", "name": "Visitors.odt", "parent": row["comment"],
             "author": AGENT, "mention": row["id"], "text": REPLY, "applied": False}
    with mentions_of(hub).answering(M(hub, AGENT), row):
        assert "may not reply in a file" in w._write_reply(reply)
    assert len(_agent_comments(hub, ref)[0]) == 1


def test_a_locked_record_takes_no_reply_and_the_answer_is_on_its_page(web):
    hub, ref, blob, w = web
    row, after = _mention(hub, ref, w, blob)
    _released(hub, ref)
    was = hub.read_record(M(hub, "rana"), ref)["file"]["blob"]
    mentions_of(hub).reply(M(hub, AGENT), row["id"], REPLY)
    assert hub.read_record(M(hub, "rana"), ref)["file"]["blob"] == was
    thread = hub.db.live_comments.find_one({"ref": ref})
    assert REPLY in json.dumps(thread, default=str) and thread["outside"] is True


def test_a_web_agent_the_pack_does_not_let_comment_writes_nothing_in_a_file(web):
    hub, ref, blob, w = web
    row, after = _mention(hub, ref, w, blob)
    hub.pack.internet = {**hub.pack.internet, "comments": []}
    with pytest.raises(Denied, match="may not answer a mention"):
        mentions_of(hub).reply(M(hub, AGENT), row["id"], REPLY)
    assert len(_agent_comments(hub, ref)[0]) == 1 and not hub.db.live_comments.find_one({"ref": ref})


def test_a_persons_reply_in_the_thread_still_reaches_the_agent(web):
    hub, ref, blob, w = web
    _kept(w, hub, ref, blob, "rana", _thread(_first(AGENT), _reply("What about the badges?")))
    assert len(hub.db.mentions.find({"member": AGENT})) == 2
    assert filecomments.comments_in(_agent_comments(hub, ref)[1], "odt")[1]["text"] == "What about the badges?"


def test_words_in_its_name_in_a_file_tell_nobody(web):
    """A person's save of the file whose comment by the agent links a person: the person linked is not told."""
    hub, ref, blob, w = web
    name = hub.member(AGENT)["name"]
    for author, told in ((name, 0), (hub.member("jo")["name"], 1)):  # the same words by a person do tell them
        blob = _kept(w, hub, ref, blob, "rana", _thread(("a", "", author, "2026-12-15T09:00:00", "Look here", ["rana"])))
        assert len(hub.db.mentions.find({"member": "rana"})) == told


def test_agents_run_from_the_command_line_answer_in_the_file_too(web, monkeypatch):
    """``nova agents run`` has the office host the server has: without it the answer goes to the record's page."""
    from types import SimpleNamespace

    from nova import cli
    from nova.agents import runner
    hub, ref, blob, w = web
    row, _ = _mention(hub, ref, w, blob)
    hub.editor = None
    got = {}
    monkeypatch.setenv("NOVA_COLLABORA_URL", w.cool.url)
    monkeypatch.setattr(cli, "build_hub", lambda args: hub)
    monkeypatch.setattr(runner, "run_all_local", lambda h, **kw: got.update(
        mentions_of(h).reply(M(h, AGENT), row["id"], REPLY)) or 1)
    cli.cmd_agents_run(SimpleNamespace(url=None, agent=None, once=True))
    assert got.get("in_file") is True, got.get("body")
    assert len(_in_file(hub, ref)[1]) == 1


def test_its_answer_may_name_an_address_the_file_or_its_thread_gave_it_and_no_other(web, monkeypatch):
    """The passage, the file's words and the thread are given to it, so an address in them is not a new one."""
    hub, ref, blob, w = web
    _kept(w, hub, ref, blob, "rana", _thread(
        _first(AGENT, words="Is https://rates.example/2026 the right page?"), _reply("Or https://rates.example/2025?")))
    row = hub.db.mentions.find_one({"member": AGENT})
    hub.db.mentions.set(row["id"], {"passage": "See https://rates.example/passage"})
    known = mentions_of(hub)._known_words(M(hub, AGENT), hub.db.mentions.get(row["id"]))
    for said in ("2026", "2025", "passage"):
        assert web_access.comment_problems(f"It is https://rates.example/{said}", known) == []
    assert web_access.comment_problems("It is https://rates.example/other", known)
    assert "Visitors sign in." in known                                  # the document's own words
    monkeypatch.setattr(visibility, "hidden_fields", lambda *a, **k: [{"name": "file", "path": "file"}])
    known = mentions_of(hub)._known_words(M(hub, AGENT), hub.db.mentions.get(row["id"]))
    assert "passage" not in known and "2025" not in known                # a field it may not read gave it nothing
