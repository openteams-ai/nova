"""A person deletes their own comment, or their own reply in a thread. It no longer shows to anyone, but what was written stays
in the database, marked deleted with who and when, and ``comment.deleted`` is on the track (records are audited: nothing is
erased). A thread whose first comment was deleted while replies remain says so in its place. Not deleted: someone else's
comment, an agent's, or a note a workflow wrote for a person's move (a send-back or decline is part of the record of that
decision), each refused in words. An agent later given where it was mentioned in a deleted comment is told the comment was
deleted, not what it said. Run on the neutral test organization (the workshop)."""

import re
import urllib.parse

import pytest

from conftest import M
from nova.engine import act_record_comment
from nova.hub import Denied, NotFound
from nova.live import live_of
from nova.mentions import mentions_of
from nova.web.server import App
from test_record_page import _job, _posted_to
from test_web import call, server, token  # noqa: F401 - server is a fixture

WORDS = "Delete this comment? It is removed from the page; the record keeps it."


def _page(hub, server, who="amara", ref=None):
    return call(server, "GET", f"/records/{ref}", token(hub, who))[1]


def _deletes(page) -> list[str]:
    """The delete buttons of comments on the page (deleting the record itself is a link, to its dialog)."""
    return re.findall(r'action="[^"]*/delete"', page)


def _deleted_events(hub, after=0):
    return [e for e in hub.db.events.find({"action": "comment.deleted"}, sort="seq") if e["seq"] > after]


def test_the_author_deletes_a_comment_it_is_gone_from_the_page_and_kept_marked_on_the_record(hub, server):
    ref = _job(hub)
    live, amara = live_of(hub), M(hub, "amara")
    c = live.comment(amara, ref, "Parts are on order, wait for Tuesday.")
    page = _page(hub, server, ref=ref)
    assert "Parts are on order" in page
    # the author sees Delete, with its words; someone else does not
    assert f'action="/records/{ref}/comments/{c["id"]}/delete"' in page and WORDS in page
    assert not _deletes(_page(hub, server, "liam", ref))
    back = _posted_to(server, f"/records/{ref}/comments/{c['id']}/delete", token(hub, "amara"), {})
    assert back == f"/records/{ref}#{c['id']}"
    for who in ("amara", "liam"):
        assert "Parts are on order" not in _page(hub, server, who, ref)
    assert live.comments(M(hub, "liam"), ref) == []
    kept = hub.db.live_comments.get(c["id"])  # the record keeps it, marked, with who and when
    assert kept["body"] == "Parts are on order, wait for Tuesday." and kept["deleted"] is True
    assert kept["deleted_by"] == "amara" and kept["deleted_at"]
    [ev] = _deleted_events(hub)
    assert ev["actor"] == "amara" and ev["subject"] == ref and ev["data"] == {"comment": c["id"]}
    assert "Parts are on order" not in str(ev)  # the track says that it happened, not what it said


def test_a_reply_is_deleted_and_the_thread_stays(hub, server):
    ref = _job(hub)
    live, amara, liam = live_of(hub), M(hub, "amara"), M(hub, "liam")
    c = live.comment(amara, ref, "Who has the seal kit?")
    r = live.reply(liam, ref, c["id"], "Not me, ask the store.")["replies"][-1]
    live.reply(amara, ref, c["id"], "Asked the store.")
    page = _page(hub, server, "liam", ref)
    assert f'/comments/{c["id"]}/replies/{r["id"]}/delete' in page  # Liam's reply: his button
    assert len(_deletes(page)) == 1  # not Amara's comment or reply
    assert _posted_to(server, f"/records/{ref}/comments/{c['id']}/replies/{r['id']}/delete", token(hub, "liam"),
                      {}) == f"/records/{ref}#{c['id']}"
    page = _page(hub, server, "amara", ref)
    assert "Not me, ask the store." not in page and "Who has the seal kit?" in page and "Asked the store." in page
    assert [x["body"] for x in live.comments(amara, ref)[0]["replies"]] == ["Asked the store."]
    kept = hub.db.live_comments.get(c["id"])["replies"][0]
    assert kept["body"] == "Not me, ask the store." and kept["deleted"] and kept["deleted_by"] == "liam"
    [ev] = _deleted_events(hub)
    assert ev["data"] == {"comment": c["id"], "reply": r["id"]}


def test_a_deleted_first_comment_with_replies_says_so_and_the_replies_stay(hub, server):
    ref = _job(hub)
    live, amara, liam = live_of(hub), M(hub, "amara"), M(hub, "liam")
    c = live.comment(amara, ref, "Secret first words.")
    live.reply(liam, ref, c["id"], "Replying to the first words.")
    live.delete(amara, ref, c["id"])
    page = _page(hub, server, "liam", ref)
    assert "This comment was deleted" in page and "Secret first words." not in page
    assert "Replying to the first words." in page
    thread = live.comments(liam, ref)[0]
    assert thread["body"] == "" and thread["deleted"] and len(thread["replies"]) == 1
    # with its last reply deleted too, nothing visible remains: the thread is gone from the page
    live.delete(liam, ref, c["id"], live.comments(liam, ref)[0]["replies"][0]["id"])
    page = _page(hub, server, "liam", ref)
    assert "This comment was deleted" not in page and "Replying to the first words." not in page
    assert live.comments(liam, ref) == []
    assert 'class="thread' not in page.split('id="comments"', 1)[1] and 'class="stack c-new"' in page   # the box alone
    with pytest.raises(NotFound):  # and nothing is replied to in it
        live.reply(liam, ref, c["id"], "Anyone?")


def test_another_person_cannot_delete_it_there_is_no_button_and_the_post_is_refused(hub, server):
    ref = _job(hub)
    live, amara, liam = live_of(hub), M(hub, "amara"), M(hub, "liam")
    c = live.comment(amara, ref, "Mine to keep.")
    r = live.reply(amara, ref, c["id"], "Mine too.")["replies"][-1]
    with pytest.raises(Denied, match="only the person who wrote a comment may delete it"):
        live.delete(liam, ref, c["id"])
    with pytest.raises(Denied, match="only the person who wrote"):
        live.delete(liam, ref, c["id"], r["id"])
    code, body = call(server, "POST", f"/records/{ref}/comments/{c['id']}/delete", token(hub, "liam"), form={})
    assert code == 403 and "Only the person who wrote a comment may delete it" in body
    code, _ = call(server, "POST", f"/records/{ref}/comments/{c['id']}/replies/{r['id']}/delete", token(hub, "liam"), form={})
    assert code == 403
    assert not hub.db.live_comments.get(c["id"]).get("deleted") and not hub.db.live_comments.get(c["id"])["replies"][0].get("deleted")
    assert not _deleted_events(hub)
    assert "Mine to keep." in _page(hub, server, "liam", ref)
    with pytest.raises(NotFound):  # a comment of another record is not found under this one
        live.delete(amara, _job(hub, "Another job"), c["id"])


def test_an_agents_comment_cannot_be_deleted_by_anyone(hub, server):
    ref = _job(hub)
    live, agent = live_of(hub), M(hub, "scribe-agent")
    c = live.comment(agent, ref, "Drafted the note for the visit.")
    page = _page(hub, server, "amara", ref)
    assert "Drafted the note for the visit." in page and not _deletes(page)
    for who in ("scribe-agent", "amara", agent["sponsor"]):
        with pytest.raises(Denied, match="an agent's comment is part of the record of its work"):
            live.delete(M(hub, who), ref, c["id"])
    code, body = call(server, "POST", f"/records/{ref}/comments/{c['id']}/delete", token(hub, "amara"), form={})
    assert code == 403 and "comment is part of the record of its work" in body
    r = live.reply(agent, ref, live.comment(M(hub, "amara"), ref, "Question?")["id"], "Answer.")
    with pytest.raises(Denied, match="an agent's comment"):  # nor an agent's reply in a person's thread
        live.delete(M(hub, "amara"), ref, r["id"], r["replies"][-1]["id"])
    assert not _deleted_events(hub) and not hub.db.live_comments.get(c["id"]).get("deleted")


def test_a_note_a_workflow_wrote_for_a_move_cannot_be_deleted(hub, server):
    ref = _job(hub)
    live, amara = live_of(hub), M(hub, "amara")
    done = act_record_comment(hub.engine, {"id": "run-1", "record": ref}, {}, {"by": "amara", "body": "Sent back: the seal is wrong."},
                              amara)
    assert done["commented"] is True
    assert hub.db.live_comments.get(done["comment"])["run"] == "run-1"
    page = _page(hub, server, "amara", ref)
    assert "Sent back: the seal is wrong." in page and not _deletes(page)  # her own words, but no button
    with pytest.raises(Denied, match="part of the record of that decision"):
        live.delete(amara, ref, done["comment"])
    code, body = call(server, "POST", f"/records/{ref}/comments/{done['comment']}/delete", token(hub, "amara"), form={})
    assert code == 403 and "send-back or a decline" in body
    assert not _deleted_events(hub) and not hub.db.live_comments.get(done["comment"]).get("deleted")
    # she may still delete a comment she types herself on the same record
    own = live.comment(amara, ref, "A thought of my own.")
    live.delete(amara, ref, own["id"])
    assert "A thought of my own." not in _page(hub, server, "amara", ref)


def test_a_mention_of_a_deleted_comment_stays_but_its_context_does_not_carry_the_text(hub):
    ref = _job(hub)
    live, amara, liam = live_of(hub), M(hub, "amara"), M(hub, "liam")
    ms = mentions_of(hub)
    c = live.comment(amara, ref, "Liam, the hidden words about the gasket are for you: @liam")
    row = hub.db.mentions.find_one({"anchor": c["id"], "member": "liam"})
    item = hub.engine.item(row["item"])
    assert "hidden words" in ms.context(liam, row["id"])["mention"]["around"]
    assert "hidden words" in ms.context(liam, row["id"])["thread"]["body"]
    live.delete(amara, ref, c["id"])
    assert hub.engine.item(row["item"])["status"] == item["status"]  # the notice sent stays: deleting does not unsay it
    assert hub.db.mentions.get(row["id"])  # and so does the mention
    ctx = ms.context(liam, row["id"])
    assert "hidden words" not in str(ctx) and "gasket" not in str(ctx)
    assert ctx["mention"]["around"] == "This comment was deleted."
    assert ctx["thread"] is None  # the thread has nothing left to read
    # in a thread that has a reply, the first comment reads as deleted for whoever is given it
    c2 = live.comment(amara, ref, "More secret words for @liam")
    live.reply(M(hub, "rana"), ref, c2["id"], "A reply that stays.")
    row2 = hub.db.mentions.find_one({"anchor": c2["id"], "member": "liam"})
    live.delete(amara, ref, c2["id"])
    ctx = ms.context(liam, row2["id"])
    assert "secret words" not in str(ctx) and ctx["thread"]["body"] == "This comment was deleted."
    assert ctx["thread"]["deleted"] is True and [r["body"] for r in ctx["thread"]["replies"]] == ["A reply that stays."]


def test_a_reply_with_a_mention_deleted_forgets_only_its_own_words(hub):
    ref = _job(hub)
    live, amara, liam = live_of(hub), M(hub, "amara"), M(hub, "liam")
    ms = mentions_of(hub)
    c = live.comment(amara, ref, "First words for @liam, kept.")
    first = hub.db.mentions.find_one({"anchor": c["id"], "member": "liam"})
    r = live.reply(amara, ref, c["id"], "Second reply words for @liam.")["replies"][-1]
    second = [m for m in hub.db.mentions.find({"anchor": c["id"], "member": "liam"}) if m["id"] != first["id"]][0]
    assert second["source"] == r["id"] and first["source"] == c["id"]
    live.delete(amara, ref, c["id"], r["id"])
    assert "Second reply words" not in str(ms.context(liam, second["id"]))
    assert "First words" in ms.context(liam, first["id"])["mention"]["around"]
