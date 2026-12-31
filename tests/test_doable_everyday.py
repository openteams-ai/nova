"""The everyday changes a person's chat makes through ``what_can_be_done``, ``do_it`` and ``remove_it`` (``nova/doable_more.py``,
#790): each done once, refused once for who asks, and refused once by the page's own rule."""
import json

from conftest import M, private
from nova import mcp
from nova.live import live_of
from tasks_yard import space, task
from test_doable import call, offered, ok, refused, yard  # noqa: F401 - the fixture
from test_mentions import AGENT, _let_read, _page, notes  # noqa: F401 - the fixture


def do(hub, who, action, of=None, tool="do_it", **given):
    return call(hub, who, tool, action=action, **({"of": of} if of else {}), **({"with": given} if given else {}))


def agreed(hub, who, action, of=None, tool="do_it", **given):
    """The question the page asks, then the same call with its mark."""
    first = ok(do(hub, who, action, of, tool, **given))
    assert first["done"] is False and first["question"], first
    return first, do(hub, who, action, of, tool, confirm=first["confirm"], **given)


def shut_task(hub):
    """A task only Mel may open."""
    return task(hub, space(hub, "Refit", people=["mel"]), "Survey the keel", who="mel")


def kept_out(res):
    """Refused, and the words say nothing of the record."""
    assert res["isError"] and "Survey" not in res["content"][0]["text"], res


def comment(hub, who, ref, words="Is the primer on?"):
    return live_of(hub).comment(M(hub, who), ref, words)["id"]


# ------------------------------------------------------------------------------------------------- comments
def test_a_comment_is_replied_to_resolved_and_opened_again(yard):
    hub, _, sign = yard
    cid = comment(hub, "bo", sign)
    ok(call(hub, "mel", "add_comment", record=sign, body="It is.", thread=cid))
    assert hub.db.live_comments.get(cid)["replies"][0]["model"] is True
    assert cid in offered(hub, "mel", sign)["comment.resolve"]["needs"][0]["choices"]
    assert "comment.reopen" not in offered(hub, "mel", sign)
    ok(do(hub, "mel", "comment.resolve", sign, comment=cid))
    assert hub.db.live_comments.get(cid)["resolved"]
    assert "already resolved" in refused(do(hub, "mel", "comment.resolve", sign, comment=cid), "invalid")
    ok(do(hub, "bo", "comment.reopen", sign, comment=cid))
    assert not hub.db.live_comments.get(cid)["resolved"]
    keel = shut_task(hub)
    theirs = comment(hub, "mel", keel)
    for action in ("comment.resolve", "comment.reopen"):
        kept_out(do(hub, "finn", action, keel, comment=theirs))
    kept_out(call(hub, "finn", "add_comment", record=keel, body="x", thread=theirs))


def test_only_ones_own_comment_is_deleted_and_only_after_the_pages_question(yard):
    hub, _, sign = yard
    cid = comment(hub, "mel", sign)
    reply = live_of(hub).reply(M(hub, "bo"), sign, cid, "Done.")["replies"][0]["id"]
    assert list(offered(hub, "mel", sign)["comment.delete"]["needs"][0]["choices"]) == [cid]
    assert list(offered(hub, "bo", sign)["comment.delete"]["needs"][0]["choices"]) == [f"{cid}/{reply}"]
    asked, res = agreed(hub, "mel", "comment.delete", sign, "remove_it", comment=cid)
    assert asked["question"] == live_of(hub).DELETE_ASK
    ok(res)
    assert hub.db.live_comments.get(cid)["deleted"]
    res = do(hub, "mel", "comment.delete", sign, "remove_it", comment=f"{cid}/{reply}")
    assert "only the person who wrote" in refused(res, "denied")   # (refused, not asked about)
    keel = shut_task(hub)
    kept_out(do(hub, "finn", "comment.delete", keel, "remove_it", comment=comment(hub, "mel", keel), confirm="x"))
    assert refused(do(hub, "mel", "comment.delete", sign, comment=cid), "invalid")   # (not an action of do_it)


def suggestion(hub, ref, cid, words):
    live_of(hub).suggest(M(hub, AGENT), ref, cid, "body", *words)
    return f"{cid}/{hub.db.live_comments.get(cid)['replies'][-1]['id']}"


def test_a_suggested_edit_is_taken_or_turned_down(notes):
    hub = notes
    _let_read(hub)
    ref, rec = _page(hub, "Backups")
    cid = live_of(hub).comment(M(hub, "jo"), ref, f"@{AGENT} tidy this?")["id"]
    taken = suggestion(hub, ref, cid, ("IT only", "the IT contractor only"))
    left = suggestion(hub, ref, cid, ("every night", "every night at 02:00"))
    shown = ok(call(hub, "jo", "read_comments", record=ref))["comments"]
    assert shown[0]["replies"][0]["id"] == taken and shown[0]["replies"][0]["suggests"]["status"] == "open"
    assert set(offered(hub, "jo", ref)["comment.accept"]["needs"][0]["choices"]) == {taken, left}
    ok(do(hub, "jo", "comment.accept", ref, comment=taken))
    now = hub.records.read("Note", rec["id"])
    assert "the IT contractor only" in now["body"] and now["meta"]["kept"]["model"] is True
    assert "already" in refused(do(hub, "jo", "comment.accept", ref, comment=taken), "invalid")
    ok(do(hub, "jo", "comment.reject", ref, comment=left))
    assert "already" in refused(do(hub, "jo", "comment.reject", ref, comment=left), "invalid")
    again = suggestion(hub, ref, cid, ("IT", "our IT"))
    private(hub, ref, ["jo"])
    for action in ("comment.accept", "comment.reject"):
        res = do(hub, "sam", action, ref, comment=again)
        assert res["isError"] and "Backups" not in res["content"][0]["text"], res
