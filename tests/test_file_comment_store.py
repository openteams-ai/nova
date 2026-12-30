"""Comments in an office file are sent once each (``file_comments``), per comment and not per member: a second comment
mentioning the same member sends again, an unchanged one never, a person's reply in a thread an agent is in reaches it
without an ``@``, and an autosave sends. No Collabora runs: the files are written by hand."""

import io
import json
import zipfile

import pytest

from conftest import M, scheme_write
from dmslib import collabora as cool, opened
from nova.hub import member_ref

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
    scheme_write(hub, [("scheme:documents", "viewer", member_ref(AGENT))])
    return hub, ref, blob, opened(hub, cool.Collabora("http://127.0.0.1:9", "http://hub.test"))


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


def test_a_reply_without_an_at_is_given_as_a_follow_up_and_a_comment_with_one_as_all_it_says(wopi_docs):
    from nova.mentions import mentions_of
    hub, ref, blob, w = wopi_docs
    ask = "Is the time right? " + "The sign at the gate says something else. " * 5
    after = _kept(w, hub, ref, blob, "rana", _thread(_first(AGENT, words=ask)))
    _kept(w, hub, ref, after, "rana", _thread(_first(AGENT, words=ask), _reply("And the badges?"),
                                              _reply("This too", ids=[AGENT], name="c", date="2026-12-15T09:09:00")))
    first, plain, named = [mentions_of(hub).context(M(hub, AGENT), r["id"])["mention"] for r in _notices(hub, AGENT)]
    assert first["around"] == f"@{AGENT} {ask}".strip() and "follow_up" not in first      # not 80 characters of it
    assert plain["follow_up"] is True and plain["around"] == "And the badges?"            # no @ that nobody wrote
    assert "follow_up" not in named and named["around"] == f"@{AGENT} This too"
    said = [hub.engine.item_told(M(hub, AGENT), hub.db.items.get(r["item"]))["title"] for r in _notices(hub, AGENT)]
    assert ["replied in a thread you are in" in t for t in said] == [False, True, False]


def test_a_reply_in_a_thread_no_agent_is_in_sends_nothing(wopi_docs):
    hub, ref, blob, w = wopi_docs
    _kept(w, hub, ref, blob, "rana", _thread(_first(), _reply("Just people talking")))
    assert hub.db.mentions.find() == [] and [r["_id"] for r in hub.db.file_comments.find()] == [f"{ref}|file|*"]  # only the marker


def test_a_person_who_shares_an_agents_name_is_still_heard(wopi_docs):
    hub, ref, blob, w = wopi_docs
    name = M(hub, AGENT)["name"]
    _kept(w, hub, ref, blob, "rana", _thread(("a", "", name, "2026-12-15T09:00:00", "Is this right?", ["amara"])))
    assert len(_notices(hub, "amara")) == 1  # a file holds only display names: a name is no proof of who wrote it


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
    (row,) = [r for r in hub.db.file_comments.find() if not r.get("baseline")]
    assert set(row) == {"_id", "ref", "field", "key", "sent_key", "thread", "by", "sent_to", "at"}
    assert row["ref"] == ref and row["field"] == "file" and row["by"] == "rana" and row["thread"] == row["key"]
    assert sorted(row["sent_to"]) == ["amara", AGENT] and row["_id"] == f"{ref}|file|{row['sent_key']}"


def test_a_member_is_told_of_a_comment_a_colleague_wrote_even_when_they_saved_it(wopi_docs):
    hub, ref, blob, w = wopi_docs
    amara = M(hub, "amara")["name"]
    _kept(w, hub, ref, blob, "rana", _thread(("a", "", amara, "2026-12-15T09:00:00", "Rana, please look", ["rana"])))
    assert len(_notices(hub, "rana")) == 1
    _kept(w, hub, ref, hub.read_record(M(hub, "rana"), ref)["file"]["blob"], "rana",
          _thread(("a", "", amara, "2026-12-15T09:00:00", "Rana, please look", ["rana"]),
                  ("b", "", M(hub, "rana")["name"], "2026-12-15T09:30:00", "A note to self", ["rana"])))
    assert len(_notices(hub, "rana")) == 1  # a comment rana wrote does not tell rana


def test_the_comments_of_a_file_saved_before_the_store_are_taken_as_sent_but_a_new_one_is_sent(wopi_docs):
    hub, ref, blob, w = wopi_docs
    old = hub.add_file(M(hub, "rana"), "Document", _thread(_first(AGENT)), "Visitors.odt", cool.mime_of("odt"))
    hub.update_record(M(hub, "rana"), ref, {"file": old})  # kept before the store existed: no rows, nothing sent
    assert hub.db.file_comments.find() == []
    _kept(w, hub, ref, old["blob"], "rana", _thread(_first(AGENT), ("c", "", "Jo", "2026-12-15T10:00:00", "Another", [AGENT])))
    got = _notices(hub, AGENT)
    assert len(got) == 1 and "Another" in got[0]["quote"]  # the new comment of that save is sent, the old one is not
    assert hub.db.file_comments.get(f"{ref}|file|*")


def test_two_saves_that_overlap_send_a_comment_once(wopi_docs, monkeypatch):
    """The first save is held while sending until the second has looked whether the comment was sent (a save that does
    its check, send and note in one transaction keeps the second out, so the hold ends at its limit and it looks after)."""
    import threading
    from nova.mentions import Mentions
    from nova.store import Collection
    hub, ref, blob, w = wopi_docs
    new = hub.add_file(M(hub, "rana"), "Document", _thread(_first(AGENT)), "Visitors.odt", cool.mime_of("odt"))["blob"]
    fid, _ = _open(w, hub, ref, blob, "rana")
    rana, checked, first_in = M(hub, "rana"), threading.Event(), threading.Event()
    real, real_get = Mentions.mention, Collection.get

    def mention(self, *a, **k):
        if not first_in.is_set():
            first_in.set()
            checked.wait(5)
        return real(self, *a, **k)

    def get(self, _id):
        got = real_get(self, _id)
        if threading.current_thread().name == "second" and self.name == "file_comments" and not str(_id).endswith("*"):
            checked.set()
        return got
    monkeypatch.setattr(Mentions, "mention", mention)
    monkeypatch.setattr(Collection, "get", get)
    one = threading.Thread(target=lambda: w._tell_mentioned(rana, w.db.get(fid), new), name="first")

    def other():
        assert first_in.wait(30)
        w._tell_mentioned(rana, w.db.get(fid), new)
    two = threading.Thread(target=other, name="second")
    one.start(); two.start(); one.join(60); two.join(60)
    assert len(_notices(hub, AGENT)) == 1
    assert len([r for r in hub.db.file_comments.find() if not r.get("baseline")]) == 1


def test_a_bad_comment_does_not_stop_the_ones_after_it(wopi_docs, monkeypatch):
    from nova.mentions import Mentions
    hub, ref, blob, w = wopi_docs
    real = Mentions.mention

    def mention(self, author, ref, text, **k):
        if "first" in text:
            raise RuntimeError("could not send")
        return real(self, author, ref, text, **k)
    monkeypatch.setattr(Mentions, "mention", mention)
    _kept(w, hub, ref, blob, "rana", _thread(_first(AGENT, words="first one"),
                                             ("c", "", "Jo", "2026-12-15T10:00:00", "second one", [AGENT])))
    got = _notices(hub, AGENT)
    assert len(got) == 1 and "second" in got[0]["quote"]


def test_answering_the_first_mention_of_a_thread_leaves_its_follow_up_open(wopi_docs):
    hub, ref, blob, w = wopi_docs
    after = _kept(w, hub, ref, blob, "rana", _thread(_first(AGENT)))
    _kept(w, hub, ref, after, "rana", _thread(_first(AGENT), _reply("What about the badges?")))
    first, follow = sorted(_notices(hub, AGENT), key=lambda r: r["at"])
    assert first["anchor"] == follow["anchor"]
    from nova.mentions import mentions_of
    mentions_of(hub).reply(M(hub, AGENT), first["id"], "Yes, the time is right.")
    assert hub.db.mentions.get(first["id"])["answered"] and not hub.db.mentions.get(follow["id"])["answered"]
    assert hub.db.items.get(follow["item"])["status"] == "open"


def test_the_comments_sent_stay_sent_when_a_record_changes_its_ref(wopi_docs):
    hub, ref, blob, w = wopi_docs
    _kept(w, hub, ref, blob, "rana", _thread(_first(AGENT)))
    (row,) = [r for r in hub.db.file_comments.find() if not r.get("baseline")]
    hub._carry_over(ref, "Policy/p1")
    moved = [r for r in hub.db.file_comments.find() if r["ref"] == "Policy/p1"]
    assert {r["_id"] for r in moved} >= {row["_id"].replace(ref, "Policy/p1", 1)} and not any(
        r["_id"].startswith(ref) for r in hub.db.file_comments.find())
