"""An agent's reply to a comment inside a file, sent live through the seat (issue #193, phase P6).

``test_a_reply_sent_over_the_seat...`` is the spike (P6a): against the test Collabora, the seat joins a document that already
holds comments, sends ``.uno:ReplyComment`` with the parent's ``Id`` and the words, reads back the ``comment:`` Add that names
the parent, saves, and the saved file's comments (``filecomments.comments_in``) show the reply threaded under the parent, for
Word and OpenDocument text.

The rest is Nova's side (P6b): ``Wopi.reply_in_file`` routes a reply through the seat when people have the file open
(``Coedit.reply``), and holds it when the seat cannot send it. Where a test needs Collabora's word it runs against the test
Collabora (a person's view is a second socket); the others drive the seat with a stand-in transport that answers as
Collabora does (the list of comments, the Add, the save, which reaches Nova's own WOPI endpoint with the seat's token)."""

import json
import pathlib
import time
import urllib.parse

import pytest

from conftest import dms_org, M, make_doc, scheme_write
from dmslib import REPLIED_BY, coedit as ce, collabora as cool, filecomments, opened
from nova import filetext
from nova.hub import member_ref
from nova.live import Live
from nova.mentions import mentions_of

import coedit_host as H
from test_coedit import AGENT, PERSON, asked
from test_file_comment_store import _first, _thread
from test_office import _call, docs, mock_cool  # noqa: F401 - fixtures
from test_office_comments import _kept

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
    w = opened(hub, cool.Collabora(H.CODE_URL, f"http://{H.BRIDGE}:{H.free_port()}"))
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



@pytest.mark.integration   # a real Collabora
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


# ------------------------------------------------------------------------------------------------ the reply, from the answer on
LONG_AGO = "2999-01-01T00:00:00.000Z"
PEOPLE = {"rana": "Rana Haddad", "amara": "Amara Okafor", "liam": "Liam Fraser", "jo": "Jo Tremblay"}


def file_mention(hub, ref, name, key, writer):
    """The mention Nova makes of a comment inside the file that names the agent (written by ``writer``, saved by them)."""
    mentions_of(hub).mention(M(hub, writer), ref, f"@{AGENT} please check", anchor=f"file:file:{key}", quote="please check",
                             field="file", file=name, comment=key, thread=key, writer=writer)
    return hub.db.mentions.find_one({"member": AGENT, "comment": key})


def open_it(w, hub, ref, who="rana"):
    """Someone has the file open: the session holds a live lock."""
    rec = hub.read_record(M(hub, who), ref)
    sess = w.open(M(hub, who), ref, "file", rec["file"]["blob"])
    w.db.update({"_id": sess["_id"]}, {"$set": {"lock": {"id": "L1", "exp": LONG_AGO, "by": who}}})
    return w.db.get(sess["_id"])


def versions_of(hub, ref):
    rtype, rid = ref.split("/", 1)
    return list(hub.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", 1)]))


def words_of(hub, ref):
    rec = hub.read_record(M(hub, "rana"), ref)
    data, _ = hub.read_file(M(hub, "rana"), ref, rec["file"]["blob"])
    return data


class Clock:
    """The time the seat's limits are counted in here: it passes only while the seat waits for Collabora to say something, so a
    limit runs out at the same step on every machine, however busy."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class Seats:
    """A stand-in for Collabora's websocket that answers as Collabora does, for the reply seat: the list of the document's
    comments, the Add for a reply (``silent``: none), and a save that reaches Nova's own WOPI endpoint with the seat's token."""

    def __init__(self, w, *, silent=False, late=False):
        # ``late``: the reply is in the session (the list shows it) but its Add is never said within the limit
        self.w, self.silent, self.late, self.seats = w, silent, late, []

    def __call__(self, base, origin, *, deadline):
        seats = self

        class Seat(ce.CoolSocket):
            def join(self, docurl):
                seats.seats.append(self)
                url = urllib.parse.urlsplit(docurl)
                self.fid = url.path.rsplit("/", 1)[1]
                self.token = dict(urllib.parse.parse_qsl(url.query))["access_token"]
                self.q: list[str] = []
                self.kind = "text"
                self.log = ['status: {"type": "text"}', ce.MODIFIED + "false"]
                code, _, self.data = seats.wopi("GET", self.fid, self.token, contents=True)
                assert code == 200, code
                self.ext = cool.extension(seats.w.db.get(self.fid)["name"])

            def send(self, line):
                at = self.mark()
                if "ViewAnnotations" in line:
                    rows = filecomments.comments_in(self.data, self.ext)
                    ids = {c["key"]: n for n, c in enumerate(rows, 1)}
                    self.q.append("commandvalues: " + json.dumps({"comments": [
                        {"id": ids[c["key"]], "parentId": ids.get(c["parent"], 0), "author": c["author"],
                         "html": f"<div>{c['text']}</div>", "dateTime": str(c["date"])[:19]} for c in rows]}))
                return at

            def send_uno(self, command, args=None):
                at = self.mark()
                if command == ".uno:ReplyComment" and not seats.silent:
                    rows = filecomments.comments_in(self.data, self.ext)
                    parent = rows[int(args["Id"]["value"]) - 1]
                    self.data, _ = filecomments.add_reply(self.data, self.ext, parent["key"], seats.w.hub.member(
                        seats.w.verify(self.token, self.fid)["m"])["name"], "SA", "2026-12-18T10:00:00", args["Text"]["value"])
                    if not seats.late:
                        self.q.append("comment: " + json.dumps({"comment": {
                            "action": "Add", "id": "99", "parentId": args["Id"]["value"],
                            "html": f"<div>{args['Text']['value']}</div>"}}))
                return at

            def save(self):
                at = self.mark()
                sess = seats.w.db.get(self.fid)
                lock = (sess.get("lock") or {}).get("id", "")
                code, _, _ = seats.wopi("POST", self.fid, self.token, body=self.data, contents=True,
                                        headers={"x-cool-wopi-timestamp": sess["modified"], **({"x-wopi-lock": lock} if lock else {})})
                self.q.append("unocommandresult: " + json.dumps({"commandName": ".uno:Save", "success": code == 200}))
                return at

            def pump(self, seconds):
                if self.q:
                    self.log.append(self.q.pop(0))
                    return self.log[-1]
                ce.time.sleep(seconds)   # nothing was said for that long
                return None

            def leave(self):
                self.left = True
        return Seat(base, origin, deadline=deadline)

    def wopi(self, method, fid, token, *, body=b"", contents=False, headers=None):
        path = f"/wopi/files/{fid}" + ("/contents" if contents else "")
        return self.w.handle(method, path, {"access_token": token}, headers or {}, body,
                             f"{path}?access_token={urllib.parse.quote(token)}")


@pytest.fixture
def ready(docs, mock_cool, monkeypatch):
    """A draft document of rana's, a Wopi with a stand-in socket and its clock, and the agent let change documents (its grant)."""
    monkeypatch.setattr(ce, "time", Clock())
    hub, ref, blob = docs
    scheme_write(hub, [("scheme:documents", "editor", member_ref(AGENT))])
    w = opened(hub, cool.Collabora(mock_cool, "http://hub.test"))
    hub.editor = w
    w.reply_transport = Seats(w)
    yield hub, ref, blob, w
    del hub.editor


def thread_by(who: str) -> bytes:
    return _thread(("a", "", PEOPLE[who], "2026-12-15T09:00:00", "Is the time right?", [AGENT]))


@pytest.mark.parametrize("html, words", [
    ('<div><a href="http://hub.test/team/a">@Sam Roy</a> please check<br/>the rate</div>', "@Sam Roy please check the rate"),
    # since CODE 26.04.7: a link for each letter of the name
    ("<div>" + "".join(f'<a href="http://hub.test/team/a">{c}</a>' for c in "@Sam Roy") + " please check<br/>the rate</div>",
     "@Sam Roy please check the rate"),
    ("<div>one</div><div><b>tw</b><i>o</i> &amp; three</div>", "one two & three")])
def test_a_comment_s_words_are_read_whole_whatever_marks_its_letters(html, words):
    assert ce._plain(html) == words


def asked_in_file(hub, w, ref, blob, who="rana"):
    """``who`` saved the file with a comment in it that mentions the agent: its mention row, and the file."""
    after = _kept(w, hub, ref, blob, "rana", thread_by(who))
    return hub.db.mentions.find_one({"member": AGENT}), after


def agent_replies(hub, ref):
    got = filecomments.comments_in(words_of(hub, ref), "odt")
    return [c for c in got if c["text"] == WORDS], got


def test_a_reply_goes_into_the_open_session_and_is_the_agents_comments_only_version(ready):
    hub, ref, blob, w = ready
    row, after = asked_in_file(hub, w, ref, blob)
    open_it(w, hub, ref)
    seats = w.reply_transport
    before = len(versions_of(hub, ref))
    got = w.reply_in_file(M(hub, AGENT), row, WORDS)
    assert (got["where"], got["saved"]) == ("live", True), got
    mine, rows = agent_replies(hub, ref)
    assert len(mine) == 1 and mine[0]["parent"] == rows[0]["key"] and mine[0]["author"] == hub.member(AGENT)["name"]
    last = versions_of(hub, ref)[-1]
    assert len(versions_of(hub, ref)) == before + 1 and last["actor"] == AGENT and last.get("commented") is True
    assert REPLIED_BY in (last.get("comment") or "")
    assert hub.db.office_replies.find_one({"ref": ref})["live"] is True and hub.db.office_replies.find_one({"ref": ref})["applied"] is True
    assert hub.db.file_comments.get(f"{ref}|file|{mine[0]['sent_key']}")["sent_to"] == [AGENT]   # its words are sent to no one
    assert not (w.db.find_one({"ref": ref}).get("coedit") or {}) and seats.seats[0].left        # the seat's token is spent


def test_a_document_in_review_takes_a_reply_from_the_one_whose_review_it_is(ready):
    from test_dms_control import approval
    hub, ref, blob, w = ready
    row, after = asked_in_file(hub, w, ref, blob, who="amara")
    hub.update_record(M(hub, "rana"), ref, {"status": "review"})
    hub.engine.claim(M(hub, "amara"), approval(hub, ref)["id"])
    open_it(w, hub, ref, "amara")
    assert w.locked(hub.read_record(M(hub, "rana"), ref))
    got = w.reply_in_file(M(hub, AGENT), row, WORDS)
    assert (got["where"], got["saved"]) == ("live", True), got
    mine, rows = agent_replies(hub, ref)
    assert len(mine) == 1 and mine[0]["parent"] == rows[0]["key"]
    last = versions_of(hub, ref)[-1]
    assert last["actor"] == AGENT and last.get("commented") is True
    assert hub.records.read(*ref.split("/", 1))["status"] == "review"      # the document is where it was


def test_someone_who_may_not_comment_in_the_file_gets_no_seat_and_the_reply_waits(ready):
    hub, ref, blob, w = ready
    row, after = asked_in_file(hub, w, ref, blob, who="jo")      # jo may read the draft and comment on its page, not in the file
    open_it(w, hub, ref)
    got = w.reply_in_file(M(hub, AGENT), row, WORDS)
    assert got["where"] == "held" and "may not comment in this document" in got["why"], got
    assert w.reply_transport.seats == [] and agent_replies(hub, ref)[0] == []
    held = hub.db.office_replies.find_one({"ref": ref})
    assert held["applied"] is False and "may not comment" in held["seat"]
    page = type("P", (), {"hub": hub, "_member_name": lambda s, m: m})()
    from nova.web.live_pages import LivePages
    assert "may not comment" in LivePages.__dict__["_held_replies_html"](page, ref)       # the record page says why


def test_a_seat_that_runs_out_of_time_holds_the_reply_with_the_reason(ready):
    hub, ref, blob, w = ready
    row, after = asked_in_file(hub, w, ref, blob)
    open_it(w, hub, ref)
    w.reply_transport = Seats(w, silent=True)       # Collabora never says the reply was added
    w.reply_seconds = 0.5
    got = w.reply_in_file(M(hub, AGENT), row, WORDS)
    assert got["where"] == "held" and "time allowed" in got["why"], got
    held = hub.db.office_replies.find_one({"ref": ref})
    assert held["applied"] is False and "time allowed" in held["seat"] and agent_replies(hub, ref)[0] == []
    assert w.reply_transport.seats[0].left and not (w.db.find_one({"ref": ref}).get("coedit") or {})
    # and it is written when the sitting ends, as a held reply always was
    w.db.update({"ref": ref}, {"$set": {"lock": None}})
    w.flush_replies(ref)
    assert len(agent_replies(hub, ref)[0]) == 1 and hub.db.office_replies.find_one({"ref": ref})["applied"] is True


def test_a_parent_comment_that_is_gone_holds_the_reply(ready):
    hub, ref, blob, w = ready
    row, after = asked_in_file(hub, w, ref, blob)
    open_it(w, hub, ref)
    hub.db.mentions.set(row["id"], {"comment": "gone", "thread": "gone"})
    got = w.reply_in_file(M(hub, AGENT), hub.db.mentions.get(row["id"]), WORDS)
    assert got["where"] == "held" and "not in the document" in got["why"], got


def test_a_file_nobody_has_open_is_written_as_before_and_no_seat_is_made(ready):
    hub, ref, blob, w = ready
    row, after = asked_in_file(hub, w, ref, blob)
    got = w.reply_in_file(M(hub, AGENT), row, WORDS)
    assert got["where"] == "file" and w.reply_transport.seats == []
    mine, rows = agent_replies(hub, ref)
    assert len(mine) == 1 and mine[0]["parent"] == rows[0]["key"]


def test_an_agent_s_reply_is_written_in_a_file_it_is_given_only_in_part(ready, monkeypatch):
    """Nova writes the words in the file and gives the agent nothing of it (``AGENT_READS``, core 1.169). Undo: take ``within`` from the
    ``read_file`` of ``_write_reply``."""
    hub, ref, blob, w = ready
    row, _ = asked_in_file(hub, w, ref, blob)
    monkeypatch.setitem(hub.pack.agent_reads, "desk.rota", lambda *a: {})
    assert w.reply_in_file(M(hub, AGENT), row, WORDS)["where"] == "file"
    assert len(agent_replies(hub, ref)[0]) == 1


# ------------------------------------------------------------------------------------------------ with Collabora
def listed(sock) -> list[dict]:
    at = sock.send("commandvalues command=.uno:ViewAnnotations")
    got = sock.wait(lambda m: m.startswith("commandvalues:") and '"comments"' in m, 10, "the comments", since=at)
    return json.loads(got[len("commandvalues:"):])["comments"]


@pytest.mark.integration   # a real Collabora
def test_a_live_reply_is_seen_in_a_persons_open_view_threaded_under_its_parent(hub):
    gen = stage_file(hub, "docx")
    hub, w, ref, _ = next(gen)
    try:
        hub.editor = w
        w.reply_seconds = 90.0
        data = words_of(hub, ref)
        rows = filecomments.comments_in(data, "docx")
        row = file_mention(hub, ref, "Threads.docx", rows[0]["key"], "rana")
        rana = M(hub, "rana")
        sess = w.open(rana, ref, "file", hub.read_record(rana, ref)["file"]["blob"])
        token, ttl = w.issue(rana, sess["_id"], write=True, origin=w.cool.origin)
        docurl = (f"{w.cool.wopi_base}/wopi/files/{sess['_id']}?access_token={urllib.parse.quote(token)}&access_token_ttl={ttl}")
        person = ce.CoolSocket(w.cool.discovery_url.rsplit("/hosting/discovery", 1)[0], w.cool.origin, deadline=time.monotonic() + 120)
        person.join(docurl)
        try:
            person.wait(lambda m: False, 3.0, "the lock", required=False)          # the view takes its lock
            assert w._open_now(w.db.get(sess["_id"]))
            parent = next(c for c in listed(person) if "Please check the rate" in str(c["html"]))
            at = person.mark()
            got = w.reply_in_file(M(hub, AGENT), row, WORDS)
            assert (got["where"], got["saved"]) == ("live", True), got
            seen = person.wait(lambda m: ce._added_reply(m, WORDS, parent["id"]), 15, "the reply in the person's view", since=at)
            assert ce._comment_of(seen)["author"] == hub.member(AGENT)["name"]
        finally:
            person.leave()
        mine = [c for c in filecomments.comments_in(words_of(hub, ref), "docx") if c["text"] == WORDS]
        assert len(mine) == 1 and mine[0]["parent"] == rows[0]["key"]
        last = versions_of(hub, ref)[-1]
        assert last["actor"] == AGENT and last.get("commented") is True
    finally:
        del hub.editor
        gen.close()


def test_a_reply_whose_add_is_late_but_is_in_the_session_counts_as_live_and_is_never_held_or_written_twice(ready):
    hub, ref, blob, w = ready
    row, after = asked_in_file(hub, w, ref, blob)
    open_it(w, hub, ref)
    w.reply_transport = Seats(w, late=True)
    w.reply_seconds = 0.5
    got = w.reply_in_file(M(hub, AGENT), row, WORDS)
    assert got["where"] == "live", got
    held = hub.db.office_replies.find_one({"ref": ref})
    assert held["live"] is True and held["applied"] is True
    w.db.update({"ref": ref}, {"$set": {"lock": None}})
    w.flush_replies(ref)
    assert len(agent_replies(hub, ref)[0]) == 1


def test_a_held_reply_already_in_the_file_under_its_parent_is_noted_and_not_written_again(ready):
    hub, ref, blob, w = ready
    row, after = asked_in_file(hub, w, ref, blob)
    assert w.reply_in_file(M(hub, AGENT), row, WORDS)["where"] == "file"
    n = len(versions_of(hub, ref))
    parent = row["comment"]
    hub.db.office_replies.insert({"_id": "or-held", "ref": ref, "field": "file", "name": row["file"], "parent": parent,
                                  "author": AGENT, "mention": row["id"], "text": WORDS, "at": "2026-12-18T10:00:00.000Z",
                                  "applied": False})
    w.flush_replies(ref)
    assert hub.db.office_replies.get("or-held")["applied"] is True and not hub.db.office_replies.get("or-held").get("why")
    assert len(agent_replies(hub, ref)[0]) == 1 and len(versions_of(hub, ref)) == n


# ------------------------------------------------------------------------------------------------ a reply and unsaved typing
TYPED = "Typed by a person and not saved."


def view(w, hub, ref, who, write=True):
    """``who``'s own view of the file, kept open (its socket)."""
    me = M(hub, who)
    sess = w.open(me, ref, "file", hub.read_record(me, ref)["file"]["blob"])
    token, ttl = w.issue(me, sess["_id"], write=write, origin=w.cool.origin)
    sock = ce.CoolSocket(w.cool.discovery_url.rsplit("/hosting/discovery", 1)[0], w.cool.origin, deadline=time.monotonic() + 120)
    sock.join(f"{w.cool.wopi_base}/wopi/files/{sess['_id']}?access_token={urllib.parse.quote(token)}&access_token_ttl={ttl}")
    sock.wait(lambda m: False, 2.0, "the lock", required=False)
    return sock


def type_at_end(sock):
    sock.send_uno(".uno:GoToEndOfDoc")
    sock.send_uno(".uno:InsertText", {"Text": {"type": "string", "value": " " + TYPED}})
    sock.settle(1.0)


def body_of(hub, ref) -> str:
    return filetext.document_words(words_of(hub, ref), "Threads.docx", KINDS["docx"])


@pytest.mark.integration   # a real Collabora
def test_a_reply_after_unsaved_typing_is_saved_with_the_words_and_names_who_wrote_them(hub):
    """rana has typed and not saved when the agent replies. They may edit the draft, so the reply's save carries the words,
    and the version names rana beside the agent; jo, who only reads along, is not named. Undo: take ``typed`` as False in
    ``Wopi._put_file`` and this fails."""
    gen = stage_file(hub, "docx")
    hub, w, ref, _ = next(gen)
    try:
        hub.editor = w
        w.reply_seconds = 90.0
        parent = filecomments.comments_in(words_of(hub, ref), "docx")[0]["key"]
        row = file_mention(hub, ref, "Threads.docx", parent, "rana")
        n = len(versions_of(hub, ref))
        reader = view(w, hub, ref, "jo", write=False)
        person = view(w, hub, ref, "rana")
        try:
            type_at_end(person)
            got = w.reply_in_file(M(hub, AGENT), row, WORDS)
            assert (got["where"], got["saved"]) == ("live", True), got
            made = versions_of(hub, ref)[n:]
            assert len(made) == 1 and TYPED in body_of(hub, ref)
        finally:
            person.leave()
            reader.leave()
        mine = [c for c in filecomments.comments_in(words_of(hub, ref), "docx") if c["text"] == WORDS]
        assert len(mine) == 1 and mine[0]["parent"] == parent
        assert made[0]["actor"] == AGENT and not made[0].get("commented")
        assert sorted(made[0]["authors"]) == sorted(["rana", AGENT])
        assert "rana" in hub.revision_authors(ref) and "jo" not in hub.revision_authors(ref)
        assert not (w.db.find_one({"ref": ref}).get("coedit") or {})
    finally:
        del hub.editor
        gen.close()


@pytest.mark.integration   # a real Collabora
def test_a_reply_in_review_keeps_no_typed_words(hub):
    """The writer may only comment, so a save with changed words is refused as before: the reply is in the session and not
    saved. It holds what was so before this: Nova's other bars on a document in review stand behind ``typed``."""
    from test_dms_control import approval
    gen = stage_file(hub, "docx")
    hub, w, ref, _ = next(gen)
    try:
        hub.editor = w
        w.reply_seconds = 90.0
        parent = filecomments.comments_in(words_of(hub, ref), "docx")[0]["key"]
        row = file_mention(hub, ref, "Threads.docx", parent, "amara")
        hub.update_record(M(hub, "rana"), ref, {"status": "review"})
        hub.engine.claim(M(hub, "amara"), approval(hub, ref)["id"])
        n = len(versions_of(hub, ref))
        person = view(w, hub, ref, "amara")
        try:
            type_at_end(person)
            got = w.reply_in_file(M(hub, AGENT), row, WORDS)
            assert (got["where"], got["saved"]) == ("live", False) and "only comments are kept" in got["why"], got
            assert len(versions_of(hub, ref)) == n and TYPED not in body_of(hub, ref)
        finally:
            person.leave()
    finally:
        del hub.editor
        gen.close()


def test_a_view_that_only_reads_is_not_counted_among_the_people_editing():
    """Undo: drop the ``readonly`` test in ``Coedit._editing_views`` and this fails."""
    views = [{"userid": "rana", "readonly": "0"}, {"userid": "liam", "readonly": "1"}]
    sock = type("S", (), {"log": ["viewinfo: []", "viewinfo: " + json.dumps(views), "statechanged: x"]})
    assert ce.Coedit._editing_views(sock) == ["rana"]


def test_an_agent_with_internet_access_replies_in_no_open_session(ready, monkeypatch):
    """It reads outside words, so it takes no seat. Undo: drop the ``is_web_agent`` refusal in ``Coedit.allow_reply`` and this
    fails."""
    hub, ref, blob, w = ready
    row, after = asked_in_file(hub, w, ref, blob)
    open_it(w, hub, ref)
    monkeypatch.setattr(hub, "is_web_agent", lambda m: bool(m) and m["id"] == AGENT)
    with pytest.raises(ce.EditRefused, match="reads outside words"):
        ce.Coedit(w).allow_reply({"mention": row["id"], "author": AGENT})
    got = w.reply_in_file(M(hub, AGENT), row, WORDS)
    assert got["where"] != "live" and w.reply_transport.seats == [], got


def person_saves(w, sock, sid):
    """The person's explicit save, taken in once Nova has answered it (``Wopi.saves`` counts the saves it has answered)."""
    counted = int(w.db.get(sid).get("saves") or 0)
    at = sock.save()
    sock.wait(lambda m: m.startswith("unocommandresult:") and '".uno:Save"' in m and '"success":true' in m, 30, "the save", since=at)
    while int(w.db.get(sid).get("saves") or 0) <= counted:
        sock.pump(0.05)
    assert w.db.get(sid)["save_result"]["ok"]


@pytest.mark.integration   # a real Collabora
def test_a_comment_saved_by_collabora_that_picks_the_agent_is_answered_in_the_file_and_seen_threaded_on_reopening(hub):
    gen = stage_file(hub, "docx")
    hub, w, ref, _ = next(gen)
    try:
        hub.editor = w
        link = f"{w.cool.wopi_base}/team/{AGENT}"       # what Action_Mention gives a picked name: a link to the member's page
        sock = view(w, hub, ref, "rana")
        sid = w.db.find_one({"ref": ref})["_id"]
        try:
            sock.settle(2.0)
            sock.send_uno(".uno:InsertAnnotation", {"Author": ce._s(hub.member("rana")["name"]),
                                                    "Html": ce._s(f'<a href="{link}">@{AGENT}</a> please check the flow rate')})
            sock.wait(lambda m: m.startswith("comment:") and "please check the flow rate" in m, 15, "the comment to be added")
            person_saves(w, sock, sid)
            # Collabora saved it, Nova read the link in the saved file and told the agent, once, in that comment's own thread
            rows = list(hub.db.mentions.find({"member": AGENT, "field": "file"}))
            assert len(rows) == 1 and rows[0]["file"] == "Threads.docx" and rows[0]["by"] == "rana", rows
            row = rows[0]
            assert row["comment"] == row["thread"] and row["anchor"] == f"file:file:{row['thread']}"
            assert w._open_now(w.db.get(sid))                            # the person still has the file open
        finally:
            sock.leave()
        deadline = time.monotonic() + 90
        while w._open_now(w.db.get(sid)):                               # the session closes: Collabora unlocks the file
            assert time.monotonic() < deadline, "Collabora never unlocked the file"
            time.sleep(0.25)
        assert not hub.db.office_replies.find_one({"ref": ref})
        got = mentions_of(hub).reply(M(hub, AGENT), row["id"], WORDS)   # the stand-in's answer
        assert got.get("in_file") is True, got
        mine = [c for c in filecomments.comments_in(words_of(hub, ref), "docx") if c["text"] == WORDS]
        assert len(mine) == 1 and mine[0]["parent"] == row["comment"] and mine[0]["author"] == hub.member(AGENT)["name"]
        held = hub.db.office_replies.find_one({"ref": ref})
        assert held is None or held["applied"] is True
        assert hub.db.events.find_one({"action": "mention.answered", "data.mention": row["id"]})
        # opened again in Collabora, the reply sits under the person's comment, written by the agent
        again = view(w, hub, ref, "rana")
        try:
            again.settle(2.0)
            seen = listed(again)
            parent = next(c for c in seen if "please check the flow rate" in str(c["html"]))
            reply = next(c for c in seen if WORDS in str(c["html"]))
            assert str(reply["parentId"]) == str(parent["id"]) and reply["author"] == hub.member(AGENT)["name"], seen
        finally:
            again.leave()
    finally:
        del hub.editor
        gen.close()
