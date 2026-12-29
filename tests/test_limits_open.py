"""What somebody had open as a limit came to keep them out of it (#682): a page they write in with others, the forms on a record, a document in the
editor. None of it can be saved, sent, commented on or moved any more, and nothing more of it comes to them. In the yard of tests/test_limits.py: Jo,
who writes documents here too, is the one who is kept out (all invented)."""
import json
import re
import socket
import threading
from collections import defaultdict

import pytest

from conftest import M
from dmslib import collabora as cool, coolpass, opened
from dmstree import doc, ref
from nova import live as livemod
from nova.hub import Denied
from nova.limits import CHANGE, SEE
from nova.live import Live
from nova.web.server import App
from notes import named
from test_limits import AUTHORS, groups, may_limit, yard  # noqa: F401 - yard is a fixture
from test_live import Clock, ins
from test_office import _call, _odt, _open, mock_cool  # noqa: F401 - mock_cool is a fixture

pytestmark = pytest.mark.usefixtures("at_a_page")   # who limits a record does it on a page of Nova's


@pytest.fixture
def both(yard):  # noqa: F811
    """The yard, with Jo writing documents as Sam does, and a note everybody writes: ``(hub, refs)``."""
    h, at = yard
    groups(h, "jo", *M(h, "jo")["roles"], AUTHORS)
    may_limit(h, "Note", AUTHORS)
    at["note"] = ref(named(h, "On-call guide"))
    h._live = Live(h, clock=Clock())
    return h, at


def keep_out(h, r: str, kind: str = SEE) -> None:
    h.set_limit(M(h, "sam"), r, kind, people=["sam", "amara"])


def versions(h, r: str) -> int:
    rtype, rid = r.split("/", 1)
    return h.db.record_versions.count({"type": rtype, "id": rid})


def refused(call) -> str:
    with pytest.raises(Denied) as e:
        call()
    return str(e.value)


# ------------------------------------------------------------------------------------------------ a page written together
def test_whoever_waits_for_news_of_a_page_is_told_none_of_what_is_written_after(both, monkeypatch):
    h, at = both
    live, jo, sam, r = h._live, M(h, "jo"), M(h, "sam"), at["note"]
    live.join(jo, r, "body")
    text = live.join(sam, r, "body")["text"]

    class Meanwhile:   # what happens while Jo waits
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def notify_all(self): pass

        def wait(self, seconds):
            keep_out(h, r)
            live.submit(sam, r, "body", "sam-1-aaaa", 0, ins(text, 0, "Only for Amara. "))
    monkeypatch.setattr(live, "_cond", lambda sid: Meanwhile())
    pv = live.session(r, "body")["pv"]
    assert "Only for Amara" not in refused(lambda: live.poll(jo, r, "body", 0, pv=pv, wait=5))
    assert live.poll(M(h, "amara"), r, "body", 0, wait=0)["ops"]


def test_nothing_is_written_there_by_somebody_kept_out_and_nothing_in_their_name(both):
    h, at = both
    live, jo, sam, r = h._live, M(h, "jo"), M(h, "sam"), at["note"]
    text = live.join(jo, r, "body")["text"]
    live.join(sam, r, "body")
    c = live.comment(jo, r, "Is this so?")
    live.submit(jo, r, "body", "jo-1-aaaa", 0, ins(text, 0, "By Jo. "))
    before = versions(h, r)
    keep_out(h, r)
    calls = [lambda: live.submit(jo, r, "body", "jo-2-aaaa", 1, [text, "x"]), lambda: live.caret(jo, r, "body", 1, 1, 1), lambda: live.join(jo, r, "body"),
             lambda: live.watch(jo, r, "body"), lambda: live.poll(jo, r, "body", 0, wait=0), lambda: live.comments(jo, r), lambda: live.comment(jo, r, "And this?"),
             lambda: live.reply(jo, r, c["id"], "Yes"), lambda: live.resolve(jo, r, c["id"]), lambda: live.delete(jo, r, c["id"]), lambda: live.restore(jo, r, 1)]
    for call in calls:
        assert "On-call" not in refused(call)
    live.done(jo, r, "body")   # they may leave: nobody who wrote it may write it now, so nothing is saved
    assert versions(h, r) == before and [m["id"] for m in live.editing(r)] == ["sam"]
    s = live.session(r, "body")
    live.submit(sam, r, "body", "sam-1-aaaa", s["seq"], ins(s["text"], 0, "By Sam. "))
    live.done(sam, r, "body")   # Sam's change is saved, by Sam alone
    assert versions(h, r) == before + 1
    last = h.db.record_versions.find_one({"type": "Note", "id": r.partition("/")[2]}, sort=[("version", -1)])
    assert last["actor"] == "sam" and last["comment"] == "Edited by Sam Comeau"


def test_a_page_only_they_wrote_in_does_not_stop_the_others_from_being_saved(both):
    h, at = both
    live, jo, sam, r = h._live, M(h, "jo"), M(h, "sam"), at["note"]
    other = ref(named(h, "Onboarding"))
    for who, page, words in ((jo, r, "By Jo. "), (sam, other, "By Sam. ")):
        text = live.join(who, page, "body")["text"]
        live.submit(who, page, "body", f"{who['id']}-1-aaaa", 0, ins(text, 0, words))
    keep_out(h, r)
    was = versions(h, r), versions(h, other)
    live.sweep(live.clock() + livemod.IDLE_CHECKPOINT + 1)
    assert (versions(h, r), versions(h, other)) == (was[0], was[1] + 1)


def test_somebody_who_may_not_change_it_any_more_reads_on_and_comments(both):
    h, at = both
    live, jo, sam, r = h._live, M(h, "jo"), M(h, "sam"), at["note"]
    text = live.join(jo, r, "body")["text"]
    live.join(sam, r, "body")
    c = live.comment(sam, r, "Which one?", quote="On-call")
    c = live.suggest(sam, r, c["id"], "body", text.splitlines()[0], "Another first line")
    keep_out(h, r, CHANGE)
    said = refused(lambda: live.submit(jo, r, "body", "jo-1-aaaa", 0, ins(text, 0, "By Jo. ")))
    assert said == "Jo Tremblay may not change this note: who may change it is limited to some people."
    assert refused(lambda: live.decide_suggestion(jo, r, c["id"], c["replies"][0]["id"], True)).endswith("limited to some people.")
    assert live.join(jo, r, "body")["mode"] == "watch" and live.comment(jo, r, "Fine by me")
    live.clock.t += livemod.PRESENCE_TIMEOUT + 1
    live.poll(sam, r, "body", 0, wait=0), live.poll(jo, r, "body", 0, wait=0)   # Jo's page goes on reading, and is no longer one that writes
    live.sweep()
    assert [m["id"] for m in live.editing(r)] == ["sam"]
    live.decide_suggestion(sam, r, c["id"], c["replies"][0]["id"], False)


# ------------------------------------------------------------------------------------------------ the forms on a record
BODIES = {"to": "review", "body": "And this?", "title": "Another", "name": "Another", "version": "1", "reason": "Because", "who": "sam", "assignee": "jo"}


def test_every_address_under_a_record_refuses_whoever_is_kept_out(both):
    h, at = both
    r = at["deep"]
    rtype, _, rid = r.partition("/")
    app = App(h, dev=True)
    keep_out(h, at["level 2"])
    said, odd = [], {}
    of = lambda x: (h.db.record_versions.count({"type": rtype, "id": x}), h.db.live_comments.count({"ref": f"{rtype}/{x}"}),   # noqa: E731
                    h.db.links.count({"from_ref": f"{rtype}/{x}"}), h.db.records.get(f"{rtype}/{x}"))
    was = of(rid)

    def send(method, rx, x, verb):
        path = re.sub(r"\(\?P<(\w+)>((?:[^()\[\]]|\[[^\]]*\]|\((?:[^()\[\]]|\[[^\]]*\])*\))*)\)", lambda m: given(x, verb)[m[1]], rx.pattern).replace("/?$", "")
        path = path.replace("\\", "")
        api = path.startswith("/api/")
        body = json.dumps({**BODIES, "op": [1], "base": 0, "cid": "jo-1-aaaa"}) if api else "&".join(f"{k}={v}" for k, v in BODIES.items())
        got = app.handle(method, path, {"cookie": "nova_as=jo", "host": "127.0.0.1:8204", "origin": "http://127.0.0.1:8204",
                                        "content-type": "application/json" if api else "application/x-www-form-urlencoded"}, body.encode())
        return path, got[0], got[2].decode("utf-8", "replace")

    def given(x, verb):
        return defaultdict(lambda: "r-0", {"rtype": rtype, "rid": x, "field": "title", "blob": "0" * 64, "cid": "c-0", "verb": verb, "stype": rtype})
    for method, rx, _, _ in app.routes:
        if method == "GET" or not {"rtype", "rid"} <= set(rx.groupindex):
            continue
        verbs = re.search(r"P<verb>([a-z|-]+)\)", rx.pattern)
        for verb in verbs[1].split("|") if verbs else [""]:
            path, code, page = send(method, rx, rid, verb)
            said.append(code)
            if code < 400 and not path.endswith(("/leave", "/done", "/unfollow")) or "Zephyr" in page:   # (leaving is always let)
                odd[f"{method} {path}"] = (code, re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", page))[-300:])
    assert odd == {} and of(rid) == was and sum(c in (403, 404) for c in said) > 25, (said, odd)


def test_a_limit_is_asked_where_no_type_falls_under_a_scope_too(both, monkeypatch):
    h, at = both
    h._live.join(M(h, "jo"), at["note"], "body")
    keep_out(h, at["note"])
    monkeypatch.setattr(h, "scoped_types", lambda: [])
    assert not h._live.comments(M(h, "sam"), at["note"])
    refused(lambda: h._live.comments(M(h, "jo"), at["note"]))
    refused(lambda: h._live.poll(M(h, "jo"), at["note"], "body", 0, wait=0))


# ------------------------------------------------------------------------------------------------ a document in the editor
@pytest.fixture
def editor(both, mock_cool):  # noqa: F811
    """A draft of Sam's with a text document in it: ``(editor, hub, refs, ref, blob)``."""
    h, at = both
    sam = M(h, "sam")
    groups(h, "jo", *M(h, "jo")["roles"], "document-controller")   # (a draft is edited by who writes it, and by whoever controls documents)
    r = ref(doc(h, "sam", "Zephyr in words", at["level 3"]))
    att = h.add_file(sam, "Document", cool.blank_document("odt"), "Words.odt", cool.mime_of("odt"))
    h.update_record(sam, r, {"file": att})
    return opened(h, cool.Collabora(mock_cool, "http://hub.test")), h, at, r, att["blob"]


@pytest.mark.parametrize("kind", [SEE, CHANGE])
def test_an_editor_left_open_saves_nothing_of_somebody_kept_out(editor, kind):
    w, h, at, r, blob = editor
    jo_file, jo_token = _open(w, h, r, blob, "jo")
    sam_file, sam_token = _open(w, h, r, blob, "sam")
    assert _call(w, "POST", jo_file, jo_token, _odt("By Jo"), x_cool_wopi_isautosave="true")[0] == 200
    keep_out(h, r if kind == CHANGE else at["level 2"], kind)
    before, gone = versions(h, r), (404, b'{"error": "no such file"}')   # as for a file that never was
    for body, head in ((_odt("By Jo again"), {}), (_odt("By Jo, leaving"), {"x_cool_wopi_isexitsave": "true"})):
        code, _, out = _call(w, "POST", jo_file, jo_token, body, **head)
        assert (code, out) == gone if kind == SEE else code == 403
    if kind == SEE:
        for contents in (False, True):
            assert _call(w, "GET", jo_file, jo_token, contents=contents)[::2] == gone == _call(w, "GET", "0" * 40, w.issue(M(h, "jo"), "0" * 40, write=True, origin="")[0])[::2]
    else:
        assert _call(w, "GET", jo_file, jo_token, contents=True)[0] == 200
        assert json.loads(_call(w, "GET", jo_file, jo_token)[2])["ReadOnly"] is True
    assert versions(h, r) == before and "refused" not in w.db.get(jo_file)   # nor is what they sent kept as a file
    assert _call(w, "POST", sam_file, sam_token, _odt("By Sam"))[0] == 200 and versions(h, r) == before + 1


def test_what_an_editor_kept_for_them_is_no_version_and_is_said_once(editor):
    w, h, at, r, blob = editor
    fid, token = _open(w, h, r, blob, "jo")
    _call(w, "POST", fid, token, b"", override="LOCK", x_wopi_lock="L1")
    _call(w, "POST", fid, token, _odt("By Jo"), x_cool_wopi_isautosave="true", x_wopi_lock="L1")
    keep_out(h, at["level 2"])
    before = versions(h, r)
    assert _call(w, "POST", fid, token, b"", override="UNLOCK", x_wopi_lock="L1")[0] == 200   # closing goes on
    sess = w.db.get(fid)
    assert versions(h, r) == before and not sess["lock"] and not sess["working"] and sess["refused"]["by"] == "jo"
    w.settle(r)
    assert h.db.events.count({"action": "office.save_refused", "subject": r}) == 1


@pytest.mark.parametrize("kind", [SEE, CHANGE])
@pytest.mark.parametrize("leaving", [True, False])
def test_a_save_that_is_not_taken_keeps_nobody_else_from_writing(editor, kind, leaving):
    """Collabora asks nothing more with that token, not to release its lock either."""
    w, h, at, r, blob = editor
    fid, jo_token = _open(w, h, r, blob, "jo")
    _, sam_token = _open(w, h, r, blob, "sam")
    lock = lambda name, op="LOCK": _call(w, "POST", fid, sam_token, b"", override=op, x_wopi_lock=name)[0]
    _call(w, "POST", fid, jo_token, b"", override="LOCK", x_wopi_lock="L1")
    keep_out(h, r if kind == CHANGE else at["level 2"], kind)
    assert lock("L2") == 409
    _call(w, "POST", fid, jo_token, _odt("By Jo"), x_wopi_lock="L0", x_cool_wopi_isexitsave="true")   # (not under the lock there is)
    assert lock("L2") == 409
    _call(w, "POST", fid, jo_token, _odt("By Jo"), x_wopi_lock="L1", **({"x_cool_wopi_isexitsave": "true"} if leaving else {}))
    assert bool(w.db.get(fid)["lock"]) != leaving and lock("L2", "REFRESH_LOCK") == 409
    if not leaving:   # Sam has it open too: the lock is theirs as well, and a save under it says so
        assert _call(w, "POST", fid, sam_token, _odt("By Sam"), x_wopi_lock="L1")[0] == 200 and lock("L2") == 409
        _call(w, "POST", fid, jo_token, _odt("By Jo"), x_wopi_lock="L1")
    assert lock("L2") == 200 and _call(w, "POST", fid, sam_token, _odt("By Sam again"), x_wopi_lock="L2")[0] == 200


def test_a_copy_others_worked_in_too_is_saved_by_one_of_them(editor):
    w, h, at, r, blob = editor
    fid, sam_token = _open(w, h, r, blob, "sam")
    _, jo_token = _open(w, h, r, blob, "jo")
    _call(w, "POST", fid, sam_token, _odt("By Sam"), x_cool_wopi_isautosave="true")
    _call(w, "POST", fid, jo_token, _odt("By Sam, and Jo"), x_cool_wopi_isautosave="true")
    keep_out(h, at["level 2"])
    w.commit_pending(M(h, "sam"), r)
    last = h.db.record_versions.find_one({"type": "Document", "id": r.partition("/")[2]}, sort=[("version", -1)])
    assert last["actor"] == "sam" and not w.db.get(fid).get("refused")


def test_the_connection_of_an_open_document_ends_once_it_is_kept_from_whoever_has_it(editor):
    w, h, at, r, blob = editor
    fid, _ = _open(w, h, r, blob, "jo")
    jo, sam, writes = w.still_shown("jo", fid), w.still_shown("sam", fid), w.still_shown("jo", fid)
    assert jo() and sam()
    keep_out(h, r, CHANGE)
    assert not writes() and sam()   # what they type would be saved with what others write
    reads = w.still_shown("jo", fid)   # opened again, to read
    assert reads()
    keep_out(h, at["level 2"])
    assert not reads() and sam()
    assert not w.still_shown("nobody", fid)()   # nor of somebody who is no member any more


def test_what_carries_the_connection_asks_again_and_closes_both_ends():
    (a, left), (b, right) = socket.socketpair(), socket.socketpair()
    answers = [True, True, False]

    class Over:   # the connection has not ended by itself, each time it is asked
        def wait(self, seconds): return False
    coolpass._watch(lambda: answers.pop(0), Over(), a, b)
    assert not answers and left.recv(1) == right.recv(1) == b""
    over = threading.Event()
    over.set()
    coolpass._watch(lambda: pytest.fail("it is over"), over, left, right)


@pytest.mark.parametrize("path, fid", [
    ("/cool/cool/http%3A%2F%2F127.0.0.1%3A8200%2Fwopi%2Ffiles%2Fabc123%3Faccess_token%3Dx/ws", "abc123"),
    ("/cool/cool/ws?WOPISrc=http%3A%2F%2F127.0.0.1%3A8200%2Fwopi%2Ffiles%2Fabc123&compat=", "abc123"),
    ("/cool/cool/ws?wopi%53rc=http%3A%2F%2F127.0.0.1%3A8200%2Fwopi%2Ffiles%2Fabc123&compat=", "abc123"),
    ("/cool/browser/x/cool.html", None)])
def test_the_document_is_read_from_every_address_that_is_passed_on(path, fid):
    assert coolpass.document_id(path) == fid
