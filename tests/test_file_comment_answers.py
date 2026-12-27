"""A person's ``@`` of an agent in a comment inside a file, from the editor to the answer, against the real test Collabora
(issue #75, phase 5): each kind of file people edit here, with the file closed before the agent answers and still open.

The person's browser is a view of their own on Collabora's socket (``test_coedit_reply.view``), which sends what the editor's
page sends; the agent's words are given (what a model makes of what it is given is not tested here). A Word file and a
text document take the answer in the comment's own thread; a workbook and a deck, whose comments hold no reply, have it on
the record's page, with where it belongs."""

import time

import pytest

from conftest import M, dms_org, make_doc
from nova import filecomments
from nova.hub import member_ref
from nova.integrations import coedit as ce
from nova.integrations import collabora as cool
from nova.integrations.wopi import Wopi
from nova.live import Live
from nova.mentions import mentions_of

import coedit_host as H
from test_coedit import AGENT
from test_coedit_reply import FIXTURES, listed, person_saves, view, words_of

ASK = "is the rate right?"
ANSWER = "The rate is forty litres a minute."
WHERE = {"docx": "", "odt": "", "xlsx": "sheet \u201cin\u201d, cell D4", "pptx": "slide 1"}


def staged(hub, ext):
    """A draft of Rana's holding a small file of this kind with comments in it already; yields ``(wopi, ref)``."""
    H.require_collabora()
    dms_org(hub)
    rana = M(hub, "rana")
    name = "code-threads" if ext in filecomments.LINK_KINDS else "code-sheets-mentions"
    att = hub.add_file(rana, "Document", (FIXTURES / f"{name}.{ext}").read_bytes(), f"Plan.{ext}", cool.mime_of(ext))
    rec = make_doc(hub, rana, {"title": "Plan", "number": "SOP-031", "status": "draft", "file": att})
    ref = f"Document/{rec['id']}"
    hub.authz.write([("group:document-author", "member", member_ref(AGENT))])
    hub._live = Live(hub)
    w = Wopi(hub, cool.Collabora(H.CODE_URL, f"http://{H.BRIDGE}:{H.free_port()}"))
    w.reply_seconds = 90.0
    hub.editor = w
    host = H.WopiHost(w, ref)
    try:
        yield w, ref
    finally:
        host.stop()
        del hub.editor


def opened(w, ref):
    """Rana's view of the file, with time enough for the whole of a test on a busy machine."""
    sock = view(w, w.hub, ref, "rana")
    sock.deadline += 240
    sock.settle(2.0)
    return sock


def ask(w, sock, ext):
    """Rana picks the agent after an ``@`` in a new comment and asks: a link in a text document (``Action_Mention``), the
    agent's name in the words of a sheet's or slide's comment, where Collabora keeps no link."""
    hub = w.hub
    name = hub.member(AGENT)["name"]
    if ext == "xlsx":
        sock.send_uno(".uno:GoToCell", {"ToPoint": ce._s("$D$4")})
        sock.settle(1.0)
    words = ({"Html": ce._s(f'<a href="{w.cool.wopi_base}/team/{AGENT}">@{name}</a> {ASK}')} if ext in filecomments.LINK_KINDS
             else {"Text": ce._s(f"@{name} {ASK}")})
    at = sock.send_uno(".uno:InsertAnnotation", {"Author": ce._s(hub.member("rana")["name"]), **words})
    sock.wait(lambda m: m.startswith("comment:") and ASK in m, 30, "the comment to be added", since=at)


def closes(w, sock, sid):
    """The person's view is left, and Collabora has unlocked the file."""
    sock.leave()
    deadline = time.monotonic() + 90
    while w._open_now(w.db.get(sid)):
        assert time.monotonic() < deadline, "Collabora never unlocked the file"
        time.sleep(0.1)


def asked(hub) -> list[dict]:
    return list(hub.db.mentions.find({"member": AGENT}))


@pytest.mark.parametrize("state", ["closed", "open"])
@pytest.mark.parametrize("ext", ["docx", "odt", "xlsx", "pptx"])
def test_an_at_in_a_comment_inside_a_file_is_answered_where_the_file_can_take_it(hub, ext, state):
    gen = staged(hub, ext)
    w, ref = next(gen)
    sock = None
    try:
        sock = opened(w, ref)
        sid = w.db.find_one({"ref": ref})["_id"]
        ask(w, sock, ext)
        person_saves(w, sock, sid)
        # told once, of the comment as the person wrote it (its blanks too), with where in the file it is
        (row,) = asked(hub)
        said = f"@{hub.member(AGENT)['name']} {ASK}"
        assert (row["quote"], row["by"], row["file"], row.get("passage") or "") == (said, "rana", f"Plan.{ext}", WHERE[ext])
        ctx = mentions_of(hub).context(M(hub, AGENT), row["id"])
        assert ctx["mention"]["around"] == said and ctx["thread"]["body"] == said and ctx["thread"]["by"] == "rana"
        assert ctx["document"]["available"] and ctx["document"]["text"]
        if state == "closed":
            closes(w, sock, sid)
        before = hub.read_record(M(hub, "rana"), ref)["file"]["blob"]
        got = mentions_of(hub).reply(M(hub, AGENT), row["id"], ANSWER)
        assert hub.db.mentions.get(row["id"])["answered"] is True
        assert not hub.db.office_replies.find_one({"ref": ref, "applied": False}), list(hub.db.office_replies.find({"ref": ref}))
        if ext not in filecomments.LINK_KINDS:
            # on the record's page, naming the comment and the file, and why it is not in it; the file is as it was
            (c,) = hub.db.live_comments.find({"ref": ref})
            assert c["by"] == AGENT and c["quote"] == said and c["body"].startswith(ANSWER)
            assert f"a comment in Plan.{ext}" in c["body"] and "Word and text documents only" in c["body"]
            assert hub.read_record(M(hub, "rana"), ref)["file"]["blob"] == before
            return
        assert got["in_file"] is True, got
        mine = [c for c in filecomments.comments_in(words_of(hub, ref), ext) if c["text"] == ANSWER]
        assert [(c["author"], c["parent"]) for c in mine] == [(hub.member(AGENT)["name"], row["comment"])]
        assert not hub.db.live_comments.find_one({"ref": ref})
        # the person sees it under their comment: in the editor they have open, or when they open the file again
        if state == "closed":
            sock = opened(w, ref)
        sock.settle(2.0)
        seen = listed(sock)
        theirs = next(c for c in seen if ASK in str(c["html"]))
        answer = next(c for c in seen if ANSWER in str(c["html"]))
        assert str(answer["parentId"]) == str(theirs["id"]) and answer["author"] == hub.member(AGENT)["name"]
        # and answers it there, naming nobody: the agent is asked again, once, however often the file is saved
        sock.send_uno(".uno:ReplyComment", {"Id": ce._s(str(answer["id"])), "Text": ce._s("And on Sundays?")})
        sock.wait(lambda m: m.startswith("comment:") and "And on Sundays?" in m, 30, "the reply to be added")
        person_saves(w, sock, w.db.find_one({"ref": ref}, sort=[("updated_at", -1)])["_id"])
        person_saves(w, sock, w.db.find_one({"ref": ref}, sort=[("updated_at", -1)])["_id"])
        (again,) = [r for r in asked(hub) if r["id"] != row["id"]]
        assert again["follow_up"] is True and again["thread"] == row["thread"]
        thread = mentions_of(hub).context(M(hub, AGENT), again["id"])["thread"]
        assert [(r["by"], r["body"], r.get("yours", False)) for r in thread["replies"]] == [
            (AGENT, ANSWER, True), ("rana", "And on Sundays?", False)]
    finally:
        if sock is not None:
            sock.leave()
        gen.close()
