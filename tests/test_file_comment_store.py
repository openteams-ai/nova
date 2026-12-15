"""Comments in an office file are sent once each (``file_comments``), per comment and not per member: a second comment
mentioning the same member sends again, an unchanged one never, a person's reply in a thread an agent is in reaches it
without an ``@``, and an autosave sends. No Collabora runs: the files are written by hand."""

import io
import json
import zipfile

import pytest

from conftest import M
from nova.hub import member_ref
from nova.integrations import collabora as cool
from nova.integrations.wopi import Wopi

from test_office import _call, _open, docs, mock_cool  # noqa: F401 - the fixtures of the office tests
from test_office_comments import HOST, _kept, _notices

AGENT = "scribe-agent"
LOEXT = "urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0"


def _thread(*items: tuple) -> bytes:
    """A text document with annotations, each ``(name, parent name or '', author, date, words, [ids linked])``."""
    notes = ""
    for name, parent, author, date, words, ids in items:
        links = "".join(f'<text:a xlink:href="{HOST}/team/{mid}">@{mid}</text:a> ' for mid in ids)
        notes += (f'<office:annotation office:name="{name}"' + (f' loext:parent-name="{parent}"' if parent else "") +
                  f"><dc:creator>{author}</dc:creator><dc:date>{date}</dc:date><text:p>{links}{words}</text:p></office:annotation>")
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(cool.blank_document("odt"))) as src, zipfile.ZipFile(buf, "w") as out:
        for i in src.infolist():
            data = src.read(i)
            if i.filename == "content.xml":
                data = data.replace(b"<office:document-content ", b'<office:document-content xmlns:xlink="http://www.w3.org/1999/xlink" '
                                    b'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:loext="' + LOEXT.encode() + b'" ', 1)
                data = data.replace(b"<text:p/>", f"<text:p>Visitors sign in.{notes}</text:p>".encode())
            out.writestr(i, data)
    return buf.getvalue()


def _first(*ids, words="Is the time right?"):
    return ("a", "", "Jo", "2026-12-15T09:00:00", words, list(ids))


def _reply(words="And the badges?", ids=(), name="b", parent="a", author="Jo", date="2026-12-15T09:05:00"):
    return (name, parent, author, date, words, list(ids))


@pytest.fixture
def wopi_docs(docs):
    hub, ref, blob = docs
    hub.authz.write([("scheme:documents", "viewer", member_ref(AGENT))])
    return hub, ref, blob, Wopi(hub, cool.Collabora("http://127.0.0.1:9", "http://hub.test"))


def test_a_second_comment_mentioning_the_same_agent_is_sent_again(wopi_docs):
    hub, ref, blob, w = wopi_docs
    after = _kept(w, hub, ref, blob, "rana", _thread(_first(AGENT)))
    assert len(_notices(hub, AGENT)) == 1
    _kept(w, hub, ref, after, "rana", _thread(_first(AGENT), ("c", "", "Jo", "2026-12-15T10:00:00", "A new one", [AGENT])))
    got = _notices(hub, AGENT)
    assert len(got) == 2 and got[0]["thread"] != got[1]["thread"]
    assert {r["file"] for r in got} == {"Visitors.odt"} and all(r["comment"] for r in got)


def test_an_unchanged_comment_is_not_sent_again_but_an_edited_one_is(wopi_docs):
    hub, ref, blob, w = wopi_docs
    after = _kept(w, hub, ref, blob, "rana", _thread(_first(AGENT)))
    after = _kept(w, hub, ref, after, "rana", _thread(_first(AGENT), ("z", "", "Jo", "2026-12-15T11:00:00", "Unrelated", [])))
    assert len(_notices(hub, AGENT)) == 1
    _kept(w, hub, ref, after, "rana", _thread(_first(AGENT, words="Is the time wrong?"), ("z", "", "Jo", "2026-12-15T11:00:00", "Unrelated", [])))
    got = _notices(hub, AGENT)
    assert len(got) == 2 and got[0]["comment"] == got[1]["comment"]  # the same identity, new words


def test_a_persons_reply_without_an_at_reaches_the_agent_in_the_thread(wopi_docs):
    hub, ref, blob, w = wopi_docs
    after = _kept(w, hub, ref, blob, "rana", _thread(_first(AGENT)))
    root = _notices(hub, AGENT)[0]["thread"]
    _kept(w, hub, ref, after, "rana", _thread(_first(AGENT), _reply("What about the badges?")))
    got = _notices(hub, AGENT)
    assert len(got) == 2 and got[1]["thread"] == root and got[1]["anchor"] == f"file:file:{root}"
    assert "badges" in got[1]["quote"]


def test_a_reply_in_a_thread_no_agent_is_in_sends_nothing(wopi_docs):
    hub, ref, blob, w = wopi_docs
    _kept(w, hub, ref, blob, "rana", _thread(_first(), _reply("Just people talking")))
    assert hub.db.mentions.find() == [] and hub.db.file_comments.find() == []


def test_an_agents_own_reply_sends_nothing_and_keeps_it_in_the_thread(wopi_docs):
    hub, ref, blob, w = wopi_docs
    name = M(hub, AGENT)["name"]
    after = _kept(w, hub, ref, blob, "rana", _thread(_first(AGENT)))
    n = len(_notices(hub, AGENT))
    after = _kept(w, hub, ref, after, "rana", _thread(_first(AGENT), _reply("The time is right.", name="b", author=name)))
    assert len(_notices(hub, AGENT)) == n and len(hub.db.mentions.find()) == n  # it told neither itself nor anyone
    _kept(w, hub, ref, after, "rana", _thread(_first(AGENT), _reply("The time is right.", name="b", author=name),
                                              _reply("Thanks, and the rota?", name="c", parent="b", date="2026-12-15T09:09:00")))
    assert len(_notices(hub, AGENT)) == n + 1  # a person answered the agent: it is sent


def test_a_person_who_may_not_read_the_record_is_left_out_of_a_follow_up(wopi_docs):
    hub, ref, blob, w = wopi_docs
    after = _kept(w, hub, ref, blob, "rana", _thread(_first(AGENT)))
    assert not hub.may_read(M(hub, "billing-agent"), "Document")
    _kept(w, hub, ref, after, "rana", _thread(_first(AGENT), _reply("And you?", ids=["billing-agent"])))
    assert _notices(hub, "billing-agent") == [] and hub.db.events.find_one({"action": "mention.refused", "subject": ref})


def test_an_autosave_sends_and_the_kept_save_after_it_does_not_repeat(wopi_docs):
    hub, ref, blob, w = wopi_docs
    fid, token = _open(w, hub, ref, blob, "rana")
    stamp = json.loads(_call(w, "GET", fid, token)[2])["LastModifiedTime"]
    code, _, _ = _call(w, "POST", fid, token, _thread(_first(AGENT)), x_cool_wopi_isautosave="true", x_cool_wopi_timestamp=stamp)
    assert code == 200 and len(_notices(hub, AGENT)) == 1
    _kept(w, hub, ref, blob, "rana", _thread(_first(AGENT)))
    assert len(_notices(hub, AGENT)) == 1


def test_the_stored_row_names_the_comment_its_thread_and_whom_it_went_to(wopi_docs):
    hub, ref, blob, w = wopi_docs
    _kept(w, hub, ref, blob, "rana", _thread(_first(AGENT, "amara")))
    (row,) = hub.db.file_comments.find()
    assert set(row) == {"_id", "ref", "field", "key", "sent_key", "thread", "by", "sent_to", "at"}
    assert row["ref"] == ref and row["field"] == "file" and row["by"] == "rana" and row["thread"] == row["key"]
    assert sorted(row["sent_to"]) == ["amara", AGENT] and row["_id"] == f"{ref}|file|{row['sent_key']}"
