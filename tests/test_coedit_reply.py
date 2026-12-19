"""An agent's reply to a comment inside a file, sent live through the seat (issue #193, phase P6a: the spike).

Against the test Collabora: the seat joins a document that already holds comments, sends ``.uno:ReplyComment`` with the
parent's ``Id`` and the words, reads back the ``comment:`` Add that names the parent, saves, and the saved file's comments
(``filecomments.comments_in``) show the reply threaded under the parent. For Word and OpenDocument text."""

import json
import pathlib

import pytest

from conftest import M, make_doc, dms_org
from nova import filecomments
from nova.hub import member_ref
from nova.integrations import collabora as cool
from nova.integrations import coedit as ce
from nova.integrations.wopi import Wopi
from nova.live import Live

import coedit_host as H
from test_coedit import AGENT, PERSON, asked

FIXTURES = pathlib.Path(__file__).parent / "data" / "file-comments"
KINDS = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "odt": "application/vnd.oasis.opendocument.text"}
WORDS = "The rate is forty litres a minute."


def stage_file(hub, ext):
    """A draft ``ext`` document that already holds a thread of comments; yields ``(hub, wopi, ref, mention)``."""
    H.require_collabora()
    dms_org(hub)
    rana = M(hub, PERSON)
    data = (FIXTURES / f"code-threads.{ext}").read_bytes()
    att = hub.add_file(rana, "Document", data, f"Threads.{ext}", KINDS[ext])
    rec = make_doc(hub, rana, {"title": "Threads", "number": "SOP-031", "status": "draft", "file": att})
    ref = f"Document/{rec['id']}"
    hub.authz.write([("group:document-author", "member", member_ref(AGENT))])
    hub._live = Live(hub)
    w = Wopi(hub, cool.Collabora(H.CODE_URL, f"http://{H.BRIDGE}:{H.free_port()}"))
    host = H.WopiHost(w, ref)
    try:
        yield hub, w, ref, asked(hub, ref)
    finally:
        host.stop()


def seat(w, mention_id, seconds=60.0):
    """The agent's own seat (its token) on the mention's document, joined: ``(sock, edit)``."""
    import time
    import urllib.parse
    co = ce.Coedit(w)
    ed = co.allow(mention_id)
    w.db.update({"_id": ed.sess["_id"]}, {"$set": {f"coedit.{ed.id}": {"mention": mention_id, "by": ed.agent["id"]}}})
    ed.token, ed.ttl = w.issue(ed.agent, ed.sess["_id"], write=True, origin=w.cool.origin, ttl=300, mention=mention_id, edit=ed.id)
    docurl = (f"{w.cool.wopi_base}/wopi/files/{ed.sess['_id']}?access_token={urllib.parse.quote(ed.token)}"
              f"&access_token_ttl={ed.ttl}")
    sock = ce.CoolSocket(w.cool.discovery_url.rsplit("/hosting/discovery", 1)[0], w.cool.origin,
                         deadline=time.monotonic() + seconds)
    sock.join(docurl)
    return sock, ed


def comments(sock) -> list[dict]:
    """The comments Collabora has told this seat of, newest message last: every ``comment:`` message's comment."""
    out = []
    for m in sock.log:
        if m.startswith("comment:"):
            out.append(json.loads(m[len("comment:"):]))
    return out



@pytest.mark.parametrize("ext", ["docx", "odt"])
def test_a_reply_sent_over_the_seat_is_threaded_under_its_parent_and_survives_the_save(hub, ext):
    gen = stage_file(hub, ext)
    hub, w, ref, row = next(gen)
    try:
        sock, ed = seat(w, row["id"])
        try:
            sock.settle(3.0)
            at = sock.send("commandvalues command=.uno:ViewAnnotations")
            got = sock.wait(lambda m: m.startswith("commandvalues:") and '"comments"' in m, 10, "the comments", since=at)
            listed = json.loads(got[len("commandvalues:"):])["comments"]
            first = next(c for c in listed if "Please check the rate" in str(c.get("html")))
            at = sock.send_uno(".uno:ReplyComment", {"Id": {"type": "string", "value": str(first["id"])},
                                                      "Text": {"type": "string", "value": WORDS}})
            got = sock.wait(lambda m: ce._added_comment(m, WORDS), 15.0, "the reply to be added", since=at, required=False)
            print("REPLY-ADD", ext, got)
            print("REPLY-MSGS", ext, [m[:400] for m in sock.log[at:] if m.startswith("comment:")])
            assert got, "no comment Add came back for the reply"
            added = json.loads(got[len("comment:"):])["comment"]
            assert str(added.get("parentId")) == str(first["id"]), added
            res = {"applied": 1}
            ed.deadline = sock.deadline
            co = ce.Coedit(w)
            co._save(ed, sock, res)
            assert res["saved"]
        finally:
            sock.leave()
        rec = hub.read_record(M(hub, PERSON), ref)
        data, _ = hub.read_file(M(hub, PERSON), ref, rec["file"]["blob"])
        rows = filecomments.comments_in(data, ext)
        print("SAVED", ext, [(c["author"], c["parent"][:6], c["text"][:30]) for c in rows])
        mine = [c for c in rows if c["text"] == WORDS]
        parent = next(c for c in rows if "Please check the rate" in c["text"])
        assert len(mine) == 1 and mine[0]["parent"] == parent["key"]
        assert hub.member(AGENT)["name"] == mine[0]["author"]
    finally:
        gen.close()
