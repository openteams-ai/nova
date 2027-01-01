"""Office documents in Collabora Online: the hub as a WOPI host, against a stand-in Collabora (a discovery document
served from a thread), so no Collabora runs in the tests."""

import base64
import io
import re
import json
import random
import sys
import threading
import time
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from chrome_helper import chrome_json
from conftest import M, dms_org, make_doc, a_document_space
from dmslib import EDITED_BY, SCRIPT, collabora as cool, of, opened
from nova import filetext, hooks
from nova.hub import Denied, Invalid
from nova.integrations import rsa
from nova.web.server import App, make_handler

DISCOVERY = """<?xml version="1.0" encoding="utf-8"?>
<wopi-discovery><net-zone name="external-http">
<app name="writer"><action default="true" ext="odt" name="edit" urlsrc="http://collabora.internal:9980/browser/x/cool.html?"/>
<action ext="odt" name="view" urlsrc="http://collabora.internal:9980/browser/x/cool.html?"/></app>
<app name="calc"><action ext="ods" name="edit" urlsrc="http://collabora.internal:9980/browser/x/cool.html?&lt;ui=UI_LLCC&amp;&gt;"/></app>
<app name="impress"><action ext="odp" name="edit" urlsrc="http://collabora.internal:9980/browser/x/cool.html?"/></app>
<app name="word"><action ext="docx" name="edit" urlsrc="http://collabora.internal:9980/browser/x/cool.html?"/></app>
<app name="excel"><action ext="xlsx" name="edit" urlsrc="http://collabora.internal:9980/browser/x/cool.html?"/></app>
<app name="powerpoint"><action ext="pptx" name="edit" urlsrc="http://collabora.internal:9980/browser/x/cool.html?"/></app>
</net-zone>{proof}</wopi-discovery>"""


def _discovery_server(proof: str = ""):
    body = DISCOVERY.replace("{proof}", proof).encode()

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            ok = self.path == "/hosting/discovery"
            self.send_response(200 if ok else 404)
            self.send_header("Content-Type", "text/xml")
            self.send_header("Content-Length", str(len(body) if ok else 0))
            self.end_headers()
            if ok:
                self.wfile.write(body)

        def log_message(self, *a):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


@pytest.fixture
def mock_cool():
    httpd = _discovery_server()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def docs(hub):
    """Document control installed, and a draft document holding a blank text document."""
    dms_org(hub)
    rana = M(hub, "rana")
    att = hub.add_file(rana, "Document", cool.blank_document("odt"), "Visitors.odt", cool.mime_of("odt"))
    rec = make_doc(hub, rana, {"title": "Visitors", "number": "SOP-021", "status": "draft", "file": att})
    ref, blob = f"Document/{rec['id']}", att["blob"]
    return hub, ref, blob


@pytest.fixture
def wopi(docs, mock_cool):
    hub, ref, blob = docs
    return opened(hub, cool.Collabora(mock_cool, "http://hub.test")), hub, ref, blob


def _call(w, method, fid, token, body=b"", **headers):
    path = f"/wopi/files/{fid}" + ("/contents" if method == "POST" and "override" not in headers
                                    or headers.pop("contents", False) else "")
    if "override" in headers:
        headers["x-wopi-override"] = headers.pop("override")
    raw = f"{path}?access_token={urllib.parse.quote(token)}"
    return w.handle(method, path, {"access_token": token}, {k.replace("_", "-"): v for k, v in headers.items()},
                    body, raw)


def _open(w, hub, ref, blob, mid, write=True):
    sess = w.open(M(hub, mid), ref, "file", blob)
    token, _ = w.issue(M(hub, mid), sess["_id"], write=write, origin="http://hub.test")
    return sess["_id"], token


def _odt(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(cool.blank_document("odt"))) as src, zipfile.ZipFile(buf, "w") as out:
        for i in src.infolist():
            data = src.read(i)
            if i.filename == "content.xml":
                data = data.replace(b"<text:p/>", f"<text:p>{text}</text:p>".encode())
            out.writestr(i, data)
    return buf.getvalue()


# ---------------------------------------------------------------------------------------------------- tokens
def test_access_tokens_are_bound_to_one_file_and_expire(wopi):
    w, hub, ref, blob = wopi
    fid, token = _open(w, hub, ref, blob, "rana")
    claims = w.verify(token, fid)
    assert claims["m"] == "rana" and claims["w"]
    assert w.verify(token, "0" * 40) is None  # another file
    body, sig = token.split(".")
    forged = base64.urlsafe_b64encode(json.dumps({**claims, "m": "jo"}).encode()).decode().rstrip("=")
    assert w.verify(f"{forged}.{sig}", fid) is None  # tampered
    assert w.verify(token[:-2] + ("AA" if token[-2:] != "AA" else "BB"), fid) is None
    old, exp = w.issue(M(hub, "rana"), fid, write=True, origin="", ttl=-1)
    assert w.verify(old, fid) is None and exp < time.time() * 1000  # expired; the ttl is in ms
    _, exp = w.issue(M(hub, "rana"), fid, write=True, origin="")
    assert 9.9 * 3600e3 < exp - time.time() * 1000 <= 10 * 3600e3
    assert _call(w, "GET", fid, old)[0] == 401
    assert w.file_id(ref, "file", blob) == fid and len(fid) == 40 and blob not in fid  # opaque


# ---------------------------------------------------------------------------------------------------- CheckFileInfo
def test_check_file_info_for_a_writer_a_reader_and_a_locked_record(wopi):
    w, hub, ref, blob = wopi
    fid, token = _open(w, hub, ref, blob, "rana")
    code, _, body = _call(w, "GET", fid, token)
    info = json.loads(body)
    assert code == 200 and info["UserCanWrite"] is True and info["Version"] == blob
    assert info["BaseFileName"] == "Visitors.odt" and info["Size"] > 0 and info["UserId"] == "rana"
    assert info["UserFriendlyName"] == "Rana Haddad" and "@" not in json.dumps(info)  # a name, never an email
    assert info["PostMessageOrigin"] == "http://hub.test" and info["HidePrintOption"] is False
    assert info["OwnerId"] and info["LastModifiedTime"]
    assert "IsUserRestricted" not in info  # comments are on in the document: whoever opens it to edit may write them

    fid, jo = _open(w, hub, ref, blob, "jo")  # front desk reads documents, does not write them
    assert json.loads(_call(w, "GET", fid, jo)[2])["UserCanWrite"] is False
    assert _call(w, "POST", fid, jo, b"x", x_cool_wopi_isexitsave="true")[0] == 403

    rana = M(hub, "rana")
    installer = {"id": "module:dms", "kind": "automation", "name": "Document control", "status": "active"}
    att = hub.add_file(rana, "Document", cool.blank_document("odt"), "Released.odt", cool.mime_of("odt"))
    rel = make_doc(hub, installer, {"title": "Released", "status": "released", "file": att})
    fid, token = _open(w, hub, f"Document/{rel['id']}", att["blob"], "rana")
    assert json.loads(_call(w, "GET", fid, token)[2])["UserCanWrite"] is False  # locked: read-only
    assert _call(w, "POST", fid, token, b"x", x_cool_wopi_isexitsave="true")[0] == 403


def test_get_file_needs_read_access(wopi):
    w, hub, ref, blob = wopi
    fid, token = _open(w, hub, ref, blob, "rana")
    code, _, data = _call(w, "GET", fid, token, contents=True)
    assert code == 200 and data == cool.blank_document("odt")
    assert not hub.may_read(M(hub, "billing-agent"), "Document")
    sneaky, _ = w.issue(M(hub, "billing-agent"), fid, write=False, origin="")
    assert _call(w, "GET", fid, sneaky, contents=True)[0] == 403
    assert _call(w, "GET", fid, "nonsense", contents=True)[0] == 401


# ---------------------------------------------------------------------------------------------------- saving
def _versions(hub, ref):
    return hub.record_history(M(hub, "rana"), ref)


def test_an_autosave_is_a_working_copy_and_an_exit_save_a_version_naming_the_editors(wopi):
    w, hub, ref, blob = wopi
    before = len(_versions(hub, ref))
    fid, rana = _open(w, hub, ref, blob, "rana")
    _, amara = _open(w, hub, ref, blob, "amara")  # the second person joins the same session
    assert _ == fid
    stamp = json.loads(_call(w, "GET", fid, rana)[2])["LastModifiedTime"]
    code, _, out = _call(w, "POST", fid, rana, _odt("one"), x_cool_wopi_isautosave="true",
                         x_cool_wopi_timestamp=stamp)
    assert code == 200 and len(_versions(hub, ref)) == before  # no version for an autosave
    assert hub.read_record(M(hub, "rana"), ref)["file"]["blob"] == blob
    assert _call(w, "GET", fid, amara, contents=True)[2] == _odt("one")  # but Collabora reads the working copy
    stamp = json.loads(out)["LastModifiedTime"]
    code, _, _ = _call(w, "POST", fid, amara, _odt("two"), x_cool_wopi_isautosave="false",
                       x_cool_wopi_isexitsave="true", x_cool_wopi_timestamp=stamp)
    assert code == 200
    history = _versions(hub, ref)
    assert len(history) == before + 1
    assert history[0]["comment"] == EDITED_BY + "Rana Haddad, Amara Okafor"
    rec = hub.read_record(M(hub, "rana"), ref)
    assert rec["file"]["blob"] != blob and rec["file"]["name"] == "Visitors.odt"
    assert hub.read_file(M(hub, "rana"), ref, rec["file"]["blob"])[0] == _odt("two")


def _authors(hub, ref):
    """The authors the latest version of the record names."""
    rtype, rid = ref.split("/", 1)
    rows = list(hub.db.record_versions.find({"type": rtype, "id": rid}))
    return max(rows, key=lambda r: r["version"]).get("authors")


def test_everyone_whose_save_changed_the_document_is_an_author_of_the_version_whoever_s_save_it_was(wopi):
    """Collabora does not say who typed: a save comes with one person's token and carries everyone's changes (seen
    against a real Collabora: one person types and leaves, and the save arrives when the last one out leaves). So each
    person whose save changed the file in that sitting is an author of the version; someone who only opened it, to edit
    or to read, is not; and the next sitting starts with nobody."""
    w, hub, ref, blob = wopi
    fid, amara = _open(w, hub, ref, blob, "amara")
    _, rana = _open(w, hub, ref, blob, "rana")
    _, jo = _open(w, hub, ref, blob, "jo", write=False)
    for token in (amara, rana, jo):  # Collabora's CheckFileInfo as each of them opens it
        assert _call(w, "GET", fid, token)[0] == 200
    assert _call(w, "POST", fid, amara, override="LOCK", x_wopi_lock="L1")[0] == 200
    # Amara typed and her save changed the file; Rana then typed too, and her save as the last one out changed it again
    # (Jo only read it, whatever Collabora says of the sitting)
    assert _call(w, "POST", fid, amara, _odt("what Amara typed"), x_wopi_lock="L1")[0] == 200
    assert _call(w, "POST", fid, rana, _odt("what Amara and Rana typed"), x_wopi_lock="L1",
                 x_cool_wopi_isexitsave="true")[0] == 200
    assert _call(w, "POST", fid, rana, override="UNLOCK", x_wopi_lock="L1")[0] == 200
    assert _versions(hub, ref)[0]["comment"] == EDITED_BY + "Amara Okafor, Rana Haddad"
    assert _authors(hub, ref) == ["amara", "rana"]
    assert "amara" in hub.revision_authors(ref) and "jo" not in hub.revision_authors(ref)

    # the next sitting: Rana alone. Amara, who is not in it, is not an author of what it saves
    blob2 = hub.read_record(M(hub, "rana"), ref)["file"]["blob"]
    fid2, rana = _open(w, hub, ref, blob2, "rana")
    assert _call(w, "GET", fid2, rana)[0] == 200
    assert _call(w, "POST", fid2, rana, override="LOCK", x_wopi_lock="L2")[0] == 200
    assert _call(w, "POST", fid2, rana, _odt("Rana alone"), x_wopi_lock="L2", x_cool_wopi_isexitsave="true")[0] == 200
    assert _authors(hub, ref) == ["rana"]

    # Collabora went away without unlocking, and left nothing unsaved: once its lock has run out, whoever opens the
    # document next starts a sitting of their own
    w.db.update({"_id": fid2}, {"$set": {"lock": {"id": "L2", "exp": "2001-01-01T00:00:00.000Z", "by": "rana"}}})
    blob3 = hub.read_record(M(hub, "rana"), ref)["file"]["blob"]
    fid3, amara = _open(w, hub, ref, blob3, "amara")
    assert fid3 == fid2 and _call(w, "GET", fid3, amara)[0] == 200
    assert w.db.get(fid3)["joined"] == ["rana"]   # opening it makes her no author, nor does it end the stale sitting
    assert _call(w, "POST", fid3, amara, _odt("Amara's own words"), x_cool_wopi_isautosave="true")[0] == 200
    assert w.db.get(fid3)["joined"] == ["amara"]


def test_a_stale_timestamp_is_a_conflict(wopi):
    w, hub, ref, blob = wopi
    fid, token = _open(w, hub, ref, blob, "rana")
    code, _, body = _call(w, "POST", fid, token, _odt("x"), x_cool_wopi_timestamp="2001-01-01T00:00:00.000Z")
    assert code == 409 and json.loads(body)["COOLStatusCode"] == 1010
    assert hub.read_record(M(hub, "rana"), ref)["file"]["blob"] == blob


def _replace_on_the_record(hub, ref, words="replaced on the record page", who="rana"):
    """The record's file replaced by another, as a person's new attachment or a workflow's own write does."""
    att = hub.add_file(M(hub, who), "Document", _odt(words), "Visitors.odt", cool.mime_of("odt"))
    hub.update_record(M(hub, who), ref, {"file": att}, comment=words)
    return att["blob"]


def _words(hub, blob) -> bytes:
    """The text of an OpenDocument file the hub holds."""
    return zipfile.ZipFile(io.BytesIO(hub.db.get_file(blob)[0])).read("content.xml")


def _refused(w, ref):
    return [s["refused"] for s in w.db.find({"ref": ref}) if s.get("refused")]


def test_nova_gives_collabora_a_last_modified_time_it_hands_back_as_the_save_s_timestamp(wopi):
    """Seen against CODE 26.04: the PutFile of a normal save carries X-COOL-WOPI-Timestamp, the very string CheckFileInfo's
    LastModifiedTime gave (ISO 8601, milliseconds, Z); only the user's Overwrite after a conflict drops it."""
    w, hub, ref, blob = wopi
    fid, token = _open(w, hub, ref, blob, "rana")
    stamp = json.loads(_call(w, "GET", fid, token)[2])["LastModifiedTime"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", stamp)
    code, _, out = _call(w, "POST", fid, token, _odt("x"), x_cool_wopi_timestamp=stamp, x_cool_wopi_isautosave="true")
    assert code == 200
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", json.loads(out)["LastModifiedTime"])


def test_a_save_after_the_record_replaced_the_file_is_a_conflict_and_never_overwrites_it(wopi):
    """A workflow's own write (or a person's new attachment) replaced the file while the editor held the old one. The
    editor's save, with or without a timestamp, is refused (1010) and noted: it never replaces the newer file. Only the
    user's Overwrite, which comes after such a refusal and carries no timestamp, does."""
    w, hub, ref, blob = wopi
    fid, token = _open(w, hub, ref, blob, "rana")
    stamp = json.loads(_call(w, "GET", fid, token)[2])["LastModifiedTime"]
    newer = _replace_on_the_record(hub, ref)
    # with the timestamp Collabora last had: a conflict, and the text it sent is kept and said
    code, _, body = _call(w, "POST", fid, token, _odt("typed"), x_cool_wopi_timestamp=stamp)
    assert code == 409 and json.loads(body)["COOLStatusCode"] == 1010
    assert hub.read_record(M(hub, "rana"), ref)["file"]["blob"] == newer
    assert hub.db.events.count({"action": "office.save_refused", "subject": ref}) == 1
    (lost,) = _refused(w, ref)
    assert lost["blob"] and b"typed" in _words(hub, lost["blob"])
    # even after a refusal (the Overwrite is allowed), a save that does carry a timestamp is a stale one, never an Overwrite
    assert _call(w, "POST", fid, token, _odt("stale"), x_cool_wopi_timestamp=w.db.get(fid)["modified"])[0] == 409
    assert hub.read_record(M(hub, "rana"), ref)["file"]["blob"] == newer
    # a fresh session of the same file, and a save with no timestamp that was never refused first: refused as well (the
    # header cannot be told from a user's Overwrite, so it does not replace a file the record holds in its place)
    w.db.update({"_id": fid}, {"$unset": {"conflict": "", "refused": ""}})
    code, _, body = _call(w, "POST", fid, token, _odt("typed again"))
    assert code == 409 and json.loads(body)["COOLStatusCode"] == 1010
    assert hub.read_record(M(hub, "rana"), ref)["file"]["blob"] == newer
    assert hub.db.events.count({"action": "office.save_refused", "subject": ref}) == 3
    # the user's Overwrite (no timestamp, after that refusal): kept, as the record's newest version, and the refusal cleared
    code, _, _ = _call(w, "POST", fid, token, _odt("overwritten"))
    assert code == 200
    now = hub.read_record(M(hub, "rana"), ref)["file"]["blob"]
    assert now not in (blob, newer) and hub.read_file(M(hub, "rana"), ref, now)[0] == _odt("overwritten")
    assert not _refused(w, ref) and not w.db.get(fid).get("conflict")


def test_a_save_that_cannot_be_made_a_version_is_said_and_not_left_as_a_working_copy(wopi, monkeypatch):
    """The record locked between the save being read and its commit (a move was running): the failure is noted like any
    refused save (the track and the page's words), and the text is not left as a working copy a later move would commit."""
    w, hub, ref, blob = wopi
    fid, token = _open(w, hub, ref, blob, "rana")
    hub.editor = None   # the race: the move got in first, without making a version of what was saved
    hub.update_record(M(hub, "rana"), ref, {"status": "review"})
    assert hub.records.read(*ref.split("/", 1))["status"] == "review"
    monkeypatch.setattr(w, "may_edit", lambda *a, **kw: True)   # the save was let in while the record still read as a draft
    monkeypatch.setattr(w, "comment_state", lambda rec: False)   # (which is not a state whose saves are comments only)
    code, _, body = _call(w, "POST", fid, token, _odt("too late"))
    assert code in (403, 409) and "error" in json.loads(body)
    assert hub.db.events.count({"action": "office.save_refused", "subject": ref}) == 1
    (lost,) = _refused(w, ref)
    assert b"too late" in _words(hub, lost["blob"])   # the text the editor sent is findable
    sess = w.db.get(fid)
    assert sess["working"] is None and w.refusal(M(hub, "rana"), hub.read_record(M(hub, "rana"), ref), "file", sess["base"])
    assert hub.records.read(*ref.split("/", 1))["file"]["blob"] == blob   # the record's file is as the move left it


def test_a_working_copy_made_from_a_file_the_record_replaced_is_never_committed_over_it(wopi):
    w, hub, ref, blob = wopi
    fid, token = _open(w, hub, ref, blob, "rana")
    stamp = json.loads(_call(w, "GET", fid, token)[2])["LastModifiedTime"]
    assert _call(w, "POST", fid, token, _odt("typed"), x_cool_wopi_timestamp=stamp, x_cool_wopi_isautosave="true")[0] == 200
    newer = _replace_on_the_record(hub, ref)
    from nova.hub import Conflict
    with pytest.raises(Conflict):   # the commit itself, as an unlock, a move or the idle commit would make it
        w.commit(M(hub, "rana"), w.db.get(fid))
    assert hub.records.read(*ref.split("/", 1))["file"]["blob"] == newer
    # a move: the copy is set aside and said, the move goes on, and the record keeps the newer file
    hub.editor = w
    hub.update_record(M(hub, "rana"), ref, {"status": "review"})
    assert hub.records.read(*ref.split("/", 1))["status"] == "review"
    assert hub.records.read(*ref.split("/", 1))["file"]["blob"] == newer
    assert hub.db.events.count({"action": "office.save_refused", "subject": ref}) == 1
    assert w.db.get(fid)["working"] is None and _refused(w, ref)


def test_a_working_copy_that_cannot_be_made_a_version_never_holds_a_move_back_and_is_said(wopi, monkeypatch):
    """Seen: a late save left a working copy the record would not take, and every later move (an automation's edge too)
    failed on it, in a record whose editor was read only: stuck for good. The copy is set aside and said, and the move goes on."""
    from nova.hub import Invalid
    w, hub, ref, blob = wopi
    fid, token = _open(w, hub, ref, blob, "rana")
    assert _call(w, "POST", fid, token, _odt("typed"), x_cool_wopi_isautosave="true")[0] == 200
    assert w.db.get(fid)["working"]

    def cannot(*a, **k):
        raise Invalid("the record would not take it")
    monkeypatch.setattr(w, "commit", cannot)
    hub.update_record(M(hub, "rana"), ref, {"status": "review"})   # the move: commit_pending runs first, and fails
    assert hub.records.read(*ref.split("/", 1))["status"] == "review"   # not held back
    assert hub.db.events.count({"action": "office.save_refused", "subject": ref}) == 1
    sess = w.db.get(fid)
    assert sess["working"] is None and "the record would not take it" in sess["refused"]["why"]
    monkeypatch.undo()
    # a later move finds nothing to commit, and goes on
    w.commit_pending(M(hub, "rana"), ref)
    assert hub.db.events.count({"action": "office.save_refused", "subject": ref}) == 1


def test_the_note_of_a_refused_save_outlives_the_transaction_it_was_made_in(wopi):
    """An automation's edge moves the record inside its step's transaction; when that is rolled back, the note (the
    session's `refused`, the track's office.save_refused, the copy set aside) must not go with it."""
    w, hub, ref, blob = wopi
    fid, token = _open(w, hub, ref, blob, "rana")
    assert _call(w, "POST", fid, token, _odt("typed"), x_cool_wopi_isautosave="true")[0] == 200
    with pytest.raises(RuntimeError):
        with hub.db:
            w._set_aside(M(hub, "rana"), w.db.get(fid), "the record would not take it")
            raise RuntimeError("the step failed and was rolled back")
    assert hub.db.events.count({"action": "office.save_refused", "subject": ref}) == 1
    sess = w.db.get(fid)
    assert sess["refused"]["why"] == "the record would not take it" and sess["working"] is None


def test_a_document_closed_after_the_record_locked_is_said_not_kept_and_closing_still_succeeds(wopi):
    w, hub, ref, blob = wopi
    fid, token = _open(w, hub, ref, blob, "rana")
    assert _call(w, "POST", fid, token, override="LOCK", x_wopi_lock="L1")[0] == 200
    assert _call(w, "POST", fid, token, _odt("typed"), x_wopi_lock="L1", x_cool_wopi_isautosave="true")[0] == 200
    hub.editor = None   # the record moved on without making a version of the working copy
    hub.update_record(M(hub, "rana"), ref, {"status": "review"})
    assert _call(w, "POST", fid, token, override="UNLOCK", x_wopi_lock="L1")[0] == 200
    assert hub.db.events.count({"action": "office.save_refused", "subject": ref}) == 1
    assert w.db.get(fid)["working"] is None and _refused(w, ref)


def test_the_hub_counts_the_explicit_saves_it_has_answered_so_the_page_can_tell_that_it_holds_one(wopi):
    """Collabora answers the page's Action_Save before its PutFile reaches the hub (and whether or not the hub keeps it), so
    the record's page reads this count: an explicit save moves it once answered (kept, or refused, with the words); an
    autosave does not."""
    w, hub, ref, blob = wopi
    assert w.saves(ref, "file", blob) is None   # no editor has had it open
    fid, token = _open(w, hub, ref, blob, "rana")
    assert w.saves(ref, "file", blob) == {"saves": 0, "ok": True, "why": ""}
    stamp = json.loads(_call(w, "GET", fid, token)[2])["LastModifiedTime"]
    assert _call(w, "POST", fid, token, _odt("a"), x_cool_wopi_isautosave="true", x_cool_wopi_timestamp=stamp)[0] == 200
    assert w.saves(ref, "file", blob)["saves"] == 0   # an autosave is not a save asked for
    stamp = w.db.get(fid)["modified"]
    assert _call(w, "POST", fid, token, _odt("b"), x_cool_wopi_timestamp=stamp)[0] == 200
    now = hub.read_record(M(hub, "rana"), ref)["file"]["blob"]
    assert w.saves(ref, "file", blob) == {"saves": 1, "ok": True, "why": ""}   # the address it was drawn with still finds it
    assert w.saves(ref, "file", now) == {"saves": 1, "ok": True, "why": ""}
    _replace_on_the_record(hub, ref)
    assert _call(w, "POST", fid, token, _odt("c"), x_cool_wopi_timestamp=w.db.get(fid)["modified"])[0] == 409
    got = w.saves(ref, "file", now)
    assert got["saves"] == 2 and got["ok"] is False and "changed since it was opened" in got["why"]


def test_the_page_reads_the_save_count_at_the_editors_address_for_whoever_may_read_the_record(docs, mock_cool, monkeypatch):
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    app = App(hub, dev=True)
    url = f"/records/{ref}/office/file/{blob}/saves"
    assert _page(app, url)[0] == 404   # no editor has had it open yet
    assert _page(app, f"/records/{ref}/office/file/{blob}?view=1&embed=1")[0] == 200   # the editor page opens the session
    code, headers, body = _page(app, url)
    assert code == 200 and headers["Content-Type"] == "application/json" and json.loads(body) == {"saves": 0, "ok": True, "why": ""}
    assert _save(hub.editor, hub, ref, blob, "typed", exit_save=True)[0] == 200
    assert json.loads(_page(app, url, "jo")[2])["saves"] == 1   # a reader of the record may read it
    code, _, _ = app.handle("GET", url, {"host": "127.0.0.1:8204"}, b"")   # nobody signed in
    assert code != 200


def test_locks(wopi):
    w, hub, ref, blob = wopi
    fid, token = _open(w, hub, ref, blob, "rana")
    assert _call(w, "POST", fid, token, override="LOCK", x_wopi_lock="L1")[0] == 200
    assert _call(w, "POST", fid, token, override="LOCK", x_wopi_lock="L2")[0] == 409
    assert _call(w, "POST", fid, token, override="GET_LOCK")[1]["X-WOPI-Lock"] == "L1"
    assert _call(w, "POST", fid, token, _odt("y"), x_wopi_lock="L2")[0] == 409
    assert _call(w, "POST", fid, token, override="REFRESH_LOCK", x_wopi_lock="L1")[0] == 200
    assert _call(w, "POST", fid, token, override="UNLOCK", x_wopi_lock="L1")[0] == 200
    assert _call(w, "POST", fid, token, override="GET_LOCK")[1]["X-WOPI-Lock"] == ""


# ---------------------------------------------------------------------------------------------------- proof keys
def _prime(bits):
    while True:
        n = random.getrandbits(bits) | (1 << bits - 1) | 1
        if all(pow(a, n - 1, n) == 1 for a in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)):
            return n


def test_proof_keys_are_checked_with_the_standard_library():
    e = 65537
    while True:
        p, q = _prime(512), _prime(512)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e:
            break
    n, d = p * q, pow(e, -1, phi)
    k = (n.bit_length() + 7) // 8

    def sign(msg):
        t = rsa._SHA256_INFO + __import__("hashlib").sha256(msg).digest()
        em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
        return base64.b64encode(pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")).decode()

    b64 = lambda i: base64.b64encode(i.to_bytes((i.bit_length() + 7) // 8, "big")).decode()
    xml = DISCOVERY.replace("{proof}", f'<proof-key value="x" modulus="{b64(n)}" exponent="{b64(e)}"/>').encode()
    disc = cool.parse_discovery(xml, "http://127.0.0.1:9981")
    assert disc.proof.modulus == n
    assert disc.action("odt") == "http://127.0.0.1:9981/browser/x/cool.html?"
    assert disc.action("ods") == "http://127.0.0.1:9981/browser/x/cool.html?"  # placeholders dropped
    url, tok, ticks = "http://hub/wopi/files/abc?access_token=t", "t", cool.ticks_now()
    good = {"x-wopi-timestamp": str(ticks), "x-wopi-proof": sign(cool.proof_message(tok, url, ticks))}
    assert cool.check_proof(disc, tok, url, good)
    assert not cool.check_proof(disc, "other", url, good)
    assert not cool.check_proof(disc, tok, url + "x", good)
    stale = ticks - 3600 * 10_000_000
    assert not cool.check_proof(disc, tok, url, {"x-wopi-timestamp": str(stale),
                                                 "x-wopi-proof": sign(cool.proof_message(tok, url, stale))})


# ---------------------------------------------------------------------------------------------------- pages
def _page(app, path, mid="rana", method="GET", body=b""):
    return app.handle(method, path, {"cookie": f"nova_as={mid}", "host": "127.0.0.1:8204",
                                     "origin": "http://127.0.0.1:8204",
                                     "content-type": "application/x-www-form-urlencoded"}, body)


def test_office_buttons_only_when_collabora_is_set_up(docs, mock_cool, monkeypatch):
    hub, ref, blob = docs
    path = "/records/" + ref
    monkeypatch.delenv("NOVA_COLLABORA_URL", raising=False)
    page = _page(App(hub, dev=True), path)[2].decode()
    assert "Visitors.odt" in page and ">Edit document<" not in page and "data-office-new" not in page
    assert _page(App(hub, dev=True), f"/wopi/files/{'0' * 40}?access_token=x")[0] == 404

    monkeypatch.setenv("NOVA_COLLABORA_URL", "http://127.0.0.1:9")  # set, but unreachable
    assert ">Edit document<" not in _page(App(hub, dev=True), path)[2].decode()

    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://172.17.0.1:8204")
    app = App(hub, dev=True)
    page = _page(app, path)[2].decode()
    assert ">Edit document<" in page and ">Full screen<" in page
    assert ">Edit document<" not in _page(app, path, "jo")[2].decode()  # a reader only opens it
    code, headers, editor = _page(app, f"{path}/office/file/{blob}")
    editor = editor.decode()
    assert code == 200 and f"frame-src {mock_cool}" in headers["Content-Security-Policy"]
    assert 'name="access_token"' in editor and 'name="access_token_ttl"' in editor
    assert "WOPISrc=http%3A%2F%2F172.17.0.1%3A8204%2Fwopi%2Ffiles%2F" in editor
    assert "permission=readonly" in _page(app, f"{path}/office/file/{blob}?view=1")[2].decode()


def test_an_office_template_is_viewed_in_the_page_like_a_document(docs, monkeypatch):
    """A .dotx (Collabora's discovery offers it a view) shows in the record's page in the embedded office frame, with
    the link that opens it alone; without a view action it is only a download box."""
    hub, _, _ = docs
    extra = '<app name="writer-template"><action ext="dotx" name="view" urlsrc="http://collabora.internal:9980/browser/x/cool.html?"/></app>'
    monkeypatch.setattr(sys.modules[__name__], "DISCOVERY", DISCOVERY.replace("</net-zone>", extra + "</net-zone>"))
    httpd = _discovery_server()
    try:
        monkeypatch.setenv("NOVA_COLLABORA_URL", f"http://127.0.0.1:{httpd.server_port}")
        rana = M(hub, "rana")
        from test_dms_templates import brief  # a Word template the document control accepts
        att = hub.add_file(rana, "Document", brief(), "Letter.dotx", cool.mime_of("dotx"))
        rec = make_doc(hub, rana, {"title": "Letter template", "keeper": "rana", "file": att, "template": True})
        page = _page(App(hub, dev=True), f"/records/Document/{rec['id']}")[2].decode()
        assert 'class="doc-frame doc-office"' in page and f"/office/file/{att['blob']}?view=1&amp;embed=1" in page
        assert ">Full screen<" in page and "comes with Collabora" not in page
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_collabora_opens_in_the_theme_nova_shows(docs, mock_cool, monkeypatch):
    """A chosen theme goes to Collabora in the address (``ui_defaults=UITheme=``, which this Collabora reads, and
    ``darkTheme=true`` for the first paint) in the view, the edit and the embedded page; "system" sends nothing from the
    server and the page's script asks the browser."""
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    app = App(hub, dev=True)
    path = f"/records/{ref}/office/file/{blob}"
    me = M(hub, "rana")

    def forms(suffix):
        page = _page(app, path + suffix)[2].decode()
        action = page.split('<form id="office-form" method="post" target="office-frame" action="')[1].split('"')[0]
        return page, urllib.parse.unquote(action.replace("&amp;", "&"))

    for suffix in ("", "?view=1", "?embed=1"):
        hub.set_preferences(me, {"theme": "dark"})
        page, action = forms(suffix)
        assert 'lang="en" data-theme="dark"' in page
        assert "&darkTheme=true" in action and "ui_defaults=UITheme=dark;SavedUIState=false" in action
        hub.set_preferences(me, {"theme": "light"})
        page, action = forms(suffix)
        assert 'lang="en" data-theme="light"' in page
        assert "darkTheme" not in action and "ui_defaults=UITheme=light;SavedUIState=false" in action
        hub.set_preferences(me, {"theme": "system"})
        page, action = forms(suffix)
        assert "data-theme" not in page.split("<body")[0] and "ui_defaults" not in action and "darkTheme" not in action
    js = _page(app, SCRIPT)[2].decode()
    assert "prefers-color-scheme: dark" in js and "UITheme=" in js and js.index("UITheme=") < js.index("form.submit()")


def test_the_editor_page_marks_collaboras_first_run_tour_seen_before_it_opens_the_document(docs, mock_cool, monkeypatch):
    """CODE 26.04 starts a tour of its screen on a browser's first document of each kind unless the browser's stored
    preference ``<kind>.onboardingTourSeen`` is set (it has no coolwsd, ``ui_defaults`` or CheckFileInfo setting; checked
    against the real editor). The page's script sets it for the four kinds, only on Collabora's own origin (the pod), only
    where nothing is stored, and before the form that opens the document is submitted."""
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    js = _page(App(hub, dev=True), SCRIPT)[2].decode()
    assert "origin === location.origin" in js
    for kind in ("text", "spreadsheet", "presentation", "drawing"):
        assert f"'{kind}'" in js
    assert "kind + '.onboardingTourSeen'" in js and "localStorage.getItem(key) === null" in js
    assert "localStorage.setItem(key, 'true')" in js
    assert js.index("onboardingTourSeen") < js.index("form.submit()")


def test_the_editor_page_leaves_every_comment_control_in_collabora_on(docs, mock_cool, monkeypatch):
    """Comments may be written in the file: the page's script hides nothing, and answers Collabora's @ in a comment."""
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    js = _page(App(hub, dev=True), SCRIPT)[2].decode()
    for gone in ("HIDDEN", "hideComments", "Hide_Command", "Remove_Button", "Hide_Menu_Item", "Remove_Statusbar_Element",
                 ".uno:InsertAnnotation"):
        assert gone not in js
    assert "'Frame_Ready') { post('Host_PostmessageReady'); }" in js
    assert "'Document_Loaded') {\n      post('Host_PostmessageReady'); post('Get_Views');" in js
    assert "tell({nova: 'office-loaded'})" in js


def test_open_now_names_each_person_once_and_reading_only_when_every_view_of_theirs_reads(docs, mock_cool, monkeypatch):
    """Walk 4: "Open now: Chloe Campbell, Chloe Campbell (reading)", one person editing here and reading in another tab.
    The views Collabora reports are told by person (its UserId), each named once."""
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    js = _page(App(hub, dev=True), SCRIPT)[2].decode()
    draw = js.split("const draw = () => {")[1].split("};", 1)[0]
    assert "const k = v.UserId || v.UserName" in draw and "who.set(k," in draw   # one entry for each person
    assert "was.reads && reads" in draw   # reading only when every view of theirs reads
    assert "list.map(v => v.UserName" not in draw   # never one name for each view


def test_an_old_powerpoint_word_or_excel_file_has_its_buttons_on_the_page_and_opens_on_the_editors_own(docs, mock_cool, monkeypatch):
    """A kind of file the record's page does not frame (.ppt, .doc, .xls) is opened and edited from its buttons all the same."""
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setattr(of(hub).collabora.Collabora, "action", lambda self, ext, want="edit": "http://office.test/cool.html?")   # it edits them all
    app, rana = App(hub, dev=True), M(hub, "rana")
    for ext in ("ppt", "doc", "xls"):
        att = hub.add_file(rana, "Document", b"invented", f"Old.{ext}", cool.mime_of(ext))
        rec = make_doc(hub, rana, {"title": f"Old {ext}", "status": "draft", "file": att})
        path = f"/records/Document/{rec['id']}"
        page, reader = (_page(app, path, who)[2].decode() for who in ("rana", "jo"))
        at = f"{path}/office/file/{att['blob']}"
        assert f'href="{at}?view=1">Full screen<' in page and f'href="{at}">Edit document<' in page and "<iframe" not in page, ext
        assert f'href="{at}?view=1">Read full screen<' in reader and "Edit document" not in reader, ext
        assert _page(app, at)[0] == 200
        html = app._revision_files(hub.record_type("Document"), "Document", rec["id"], hub.read_record(rana, f"Document/{rec['id']}"), [], 3)
        assert f"{at}?view=1&amp;revision=3" in html and "Open read only" in html and "<iframe" not in html, ext
    monkeypatch.delenv("NOVA_COLLABORA_URL")   # no Collabora: only the download
    assert "Open<" not in _page(App(hub, dev=True), path)[2].decode()


def test_a_new_blank_document(docs, mock_cool, monkeypatch):
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    app = App(hub, dev=True)
    rec = make_doc(hub, M(hub, "rana"), {"title": "Rota", "status": "draft"})
    path = f"/records/Document/{rec['id']}"
    assert "data-office-new" in _page(app, path)[2].decode()
    hub.set_organization(M(hub, "rana"), {"blank_kinds": ["ods", "docx", "xlsx", "odt", "odp"]})
    code, headers, _ = _page(app, f"{path}/office/file/new", method="POST", body=b"kind=ods&name=Rota")
    assert code == 303 and "/office/file/" in headers["Location"]
    att = hub.read_record(M(hub, "rana"), f"Document/{rec['id']}")["file"]
    assert att["name"] == "Rota.ods" and att["contentType"] == cool.mime_of("ods")
    data = hub.read_file(M(hub, "rana"), f"Document/{rec['id']}", att["blob"])[0]
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.namelist()[0] == "mimetype" and z.read("mimetype") == cool.mime_of("ods").encode()
    assert z.infolist()[0].compress_type == zipfile.ZIP_STORED
    for kind in cool.BLANK_KINDS:
        part, words = (("word/document.xml", b"<w:body>") if kind == "docx" else
                       ("xl/worksheets/sheet1.xml", b"<worksheet") if kind == "xlsx" else
                       ("ppt/presentation.xml", b"<p:presentation") if kind == "pptx" else
                       ("content.xml", b"office:document-content"))
        assert words in zipfile.ZipFile(io.BytesIO(cool.blank_document(kind))).read(part)


def test_a_blank_presentation_is_a_valid_pptx_with_a_mime_type_and_the_same_bytes_each_time():
    data = cool.blank_document("pptx")
    z = zipfile.ZipFile(io.BytesIO(data))
    assert {"[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml", "ppt/slides/slide1.xml"} <= set(z.namelist())
    assert b"presentationml.presentation.main+xml" in z.read("[Content_Types].xml")
    assert filetext.words_comparable("Deck.pptx")
    out = io.BytesIO()   # the text reader finds a typed title on the blank's one slide
    with zipfile.ZipFile(out, "w") as w:
        for n in z.namelist():
            body = z.read(n)
            if n == "ppt/slides/slide1.xml":
                body = body.replace(b'<a:endParaRPr lang="en-US"/>', b"<a:r><a:t>Quarterly plan</a:t></a:r>")
            w.writestr(n, body)
    assert "Quarterly plan" in filetext.text_of(out.getvalue(), "Deck.pptx")
    assert cool.blank_document("pptx") == data
    assert cool.mime_of("pptx") == "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    assert cool.BLANK_KINDS["pptx"] == "PowerPoint presentation"


def test_the_ppt_mime_type_is_powerpoints():
    assert cool.mime_of("ppt") == "application/vnd.ms-powerpoint"


def test_a_presentation_is_offered_only_when_the_setting_lists_it(docs, mock_cool, monkeypatch):
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    rana = M(hub, "rana")
    app = App(hub, dev=True)
    rec = make_doc(hub, rana, {"title": "Deck", "status": "draft"})
    path = f"/records/Document/{rec['id']}"
    hub.set_organization(rana, {"blank_kinds": ["odt", "odp"]})
    assert "pptx" not in _new_document_kinds(_page(app, path)[2].decode())
    code, _, body = _page(app, f"{path}/office/file/new", method="POST", body=b"kind=pptx&name=Deck")
    assert code != 303 and hub.read_record(rana, f"Document/{rec['id']}").get("file") is None   # refused, nothing attached
    hub.set_organization(rana, {"blank_kinds": ["docx", "pptx"]})
    page = _page(app, path)[2].decode()
    assert "pptx" in _new_document_kinds(page) and "PowerPoint presentation" in page
    code, headers, _ = _page(app, f"{path}/office/file/new", method="POST", body=b"kind=pptx&name=Deck")
    assert code == 303 and "/office/file/" in headers["Location"]
    att = hub.read_record(rana, f"Document/{rec['id']}")["file"]
    assert att["name"] == "Deck.pptx" and att["contentType"] == cool.mime_of("pptx")
    assert hub.read_file(rana, f"Document/{rec['id']}", att["blob"])[0] == cool.blank_document("pptx")


def _new_document_kinds(page: str) -> list[str]:
    box = page.split("data-office-new", 1)[1].split("</form>", 1)[0]
    return re.findall(r'name="kind" value="(\w+)"', box)


def test_new_document_offers_what_the_organization_ticked_that_the_field_accepts(docs, mock_cool, monkeypatch):
    """#119: the kinds of blank file are the organization's ``blank_kinds`` setting (until it is saved, what its
    ``office_format`` gives), only those the field accepts. A kind not offered is refused, a kind that is, is made."""
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    app = App(hub, dev=True)
    rana = M(hub, "rana")
    rec = make_doc(hub, rana, {"title": "Rota", "status": "draft"})
    path = f"/records/Document/{rec['id']}"
    assert hub.organization["blank_kinds"] == ["odt", "ods", "odp"]   # a new organization starts on these
    assert _new_document_kinds(_page(app, path)[2].decode()) == ["odt", "ods", "odp"]
    local = hub.db.get_setting("organization_local", {})   # an organization from before the setting: no key, so office_format
    hub.db.set_setting("organization_local", {k: v for k, v in local.items() if k != "blank_kinds"})
    assert "blank_kinds" not in hub.organization and hub.blank_kinds() == ["docx", "xlsx", "pptx"]
    assert _new_document_kinds(_page(app, path)[2].decode()) == ["docx", "xlsx", "pptx"]
    hub.set_organization(rana, {"office_format": "opendocument"})
    assert hub.blank_kinds() == ["odt", "ods", "odp"]
    assert _new_document_kinds(_page(app, path)[2].decode()) == ["odt", "ods", "odp"]
    hub.set_organization(rana, {"blank_kinds": ["ods", "docx"]})   # the setting wins, in the catalogue's order
    assert hub.blank_kinds() == ["docx", "ods"]
    assert _new_document_kinds(_page(app, path)[2].decode()) == ["docx", "ods"]
    hub.set_organization(rana, {"office_format": "word"})   # exports only: the blanks stay
    assert _new_document_kinds(_page(app, path)[2].decode()) == ["docx", "ods"]
    code, _, body = _page(app, f"{path}/office/file/new", method="POST", body=b"kind=odt&name=Rota")   # not ticked
    assert code == 422 and b"kinds of blank file" in body
    assert not hub.read_record(rana, f"Document/{rec['id']}").get("file")
    code, _, _ = _page(app, f"{path}/office/file/new", method="POST", body=b"kind=docx&name=Rota")
    assert code == 303
    att = hub.read_record(rana, f"Document/{rec['id']}")["file"]
    assert att["name"] == "Rota.docx" and att["contentType"] == cool.mime_of("docx")
    z = zipfile.ZipFile(io.BytesIO(hub.read_file(rana, f"Document/{rec['id']}", att["blob"])[0]))
    assert b"<w:body>" in z.read("word/document.xml")


def test_a_blank_kind_the_field_does_not_accept_is_not_offered(docs, mock_cool, monkeypatch):
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    app = App(hub, dev=True)
    pages = of(hub).office_pages.OfficePages(app)
    f = dict(hub.record_type("Document").field("file"))
    assert [k for k, _ in pages.blank_kinds_for(f)] == ["odt", "ods", "odp"]
    assert [k for k, _ in pages.blank_kinds_for({**f, "accept": ["ods", "pdf"]})] == ["ods"]
    assert pages.blank_kinds_for({**f, "office": False}) == []


def test_the_blank_kinds_setting_is_checked_and_tracked(docs):
    hub, _, _ = docs
    rana = M(hub, "rana")
    for bad, words in (([], "at least one"), (["pdf"], "Nova makes"), (["odt", "odt"], "once")):
        with pytest.raises(Invalid, match=words):
            hub.set_organization(rana, {"blank_kinds": bad})
    assert hub.db.events.find_one({"action": "organization.changed", "data.changed.blank_kinds": {"$exists": True}}) is None
    hub.set_organization(rana, {"blank_kinds": [".ODT", "ods"]})
    assert hub.blank_kinds() == ["odt", "ods"]
    ev = hub.db.events.find_one({"action": "organization.changed", "data.changed.blank_kinds": {"$exists": True}})
    assert ev["data"]["changed"]["blank_kinds"]["to"] == ["odt", "ods"]
    n = len(list(hub.db.events.find({"action": "organization.changed"})))
    hub.set_organization(rana, {"blank_kinds": ["odt", "ods"]})   # no change, nothing tracked
    assert len(list(hub.db.events.find({"action": "organization.changed"}))) == n


def test_the_settings_page_shows_the_blank_kinds_as_checkboxes_and_saves_them(docs):
    hub, _, _ = docs
    app = App(hub, dev=True)
    page = _page(app, "/settings/organization", "rana")[2].decode()
    assert "Exports are made as" in page and "Blank files offered" in page
    assert re.search(r'name="blank_kinds" value="odt" checked', page) and not re.search(r'name="blank_kinds" value="docx" checked', page)
    base = b"name=Test&escalation_role=document-controller&timezone=America%2FHalifax&_blank_kinds=1"
    code, _, body = _page(app, "/settings/organization", "rana", "POST", base + b"&blank_kinds=odt&blank_kinds=ods")
    assert code == 200, body.decode()[:300]
    assert hub.blank_kinds() == ["odt", "ods"]
    assert re.search(r'name="blank_kinds" value="odt" checked', _page(app, "/settings/organization", "rana")[2].decode())
    code, _, body = _page(app, "/settings/organization", "rana", "POST", base)   # none ticked: refused
    assert code == 422 and b"at least one" in body and hub.blank_kinds() == ["odt", "ods"]


def test_wopi_listener_serves_nothing_else(docs):
    hub, _, _ = docs
    handler = make_handler(App(hub, dev=True), only="/wopi/")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        import urllib.request
        import urllib.error
        for path in ("/login?as=rana", "/records"):
            with pytest.raises(urllib.error.HTTPError) as exc:
                urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_port}{path}", timeout=60)
            assert exc.value.code == 404
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_signed_file_saved_again_is_said_to_be_unsigned(docs, mock_cool, monkeypatch):
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    app = App(hub, dev=True)
    installer = {"id": "module:dms", "kind": "automation", "name": "Document control", "status": "active"}
    att = hub.add_file(M(hub, "rana"), "Document", cool.blank_document("odt"), "Signed.odt", cool.mime_of("odt"))
    ref, blob = f"Document/{make_doc(hub, installer, {'title': 'S', 'status': 'released', 'file': att})['id']}", att["blob"]
    hub.sign_record(M(hub, "amara"), ref, "I have read and understood this document")
    assert "Revise" in _page(app, f"/records/{ref}/office/file/{blob}")[2].decode()  # released: read-only, says why
    hub.update_record(M(hub, "amara"), ref, {"status": "draft", "revision_reason": "Revised"})  # Revise: numbered as the next revision
    assert hub.records.read(*ref.split("/", 1))["revision"] == 1
    assert "This version is signed" not in _page(app, f"/records/{ref}/office/file/{blob}")[2].decode()  # the signature is the last revision's
    fid, token = _open(hub.editor, hub, ref, blob, "rana")
    assert _call(hub.editor, "POST", fid, token, _odt("changed"), x_cool_wopi_isexitsave="true")[0] == 200
    assert "this version is not signed" in _page(app, f"/records/{ref}")[2].decode()


# ---------------------------------------------------------------------------------------------------- the field's flag
def test_only_an_attachment_field_that_says_office_is_edited_in_the_office_suite(wopi, monkeypatch):
    """The capability is the field's: Document's file says ``office = true``. A field without it opens to read only
    (a person who may write the record is not offered the editor), and ``office`` on anything but an attachment is
    refused."""
    w, hub, ref, blob = wopi
    f = hub.record_type("Document").field("file")
    assert f["office"] is True
    fid, token = _open(w, hub, ref, blob, "rana")
    assert json.loads(_call(w, "GET", fid, token)[2])["UserCanWrite"] is True
    monkeypatch.setitem(f, "office", False)
    assert json.loads(_call(w, "GET", fid, token)[2])["UserCanWrite"] is False
    assert _call(w, "POST", fid, token, b"x", x_cool_wopi_isexitsave="true")[0] == 403
    monkeypatch.undo()
    bad = 'id = "Thing"\nscheme = "service"\n[[field]]\nname = "title"\noffice = true\n'
    with pytest.raises(Exception, match="office is for an attachment field"):
        hub.check_definition("type", bad)


def test_the_pod_leaves_collaboras_comment_commands_on(tmp_path):
    import importlib.util
    import xml.etree.ElementTree as ET
    spec = importlib.util.spec_from_file_location("tapas_cool_setup", "scripts/tapas_cool_setup.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert not hasattr(mod, "NO_COMMENTS")
    src = tmp_path / "in.xml"
    src.write_text("<config><net><post_allow/><lok_allow/></net><storage><wopi><alias_groups/></wopi></storage>"
                   "<restricted_commands>.uno:InsertAnnotation</restricted_commands></config>")
    mod.main(str(src), str(tmp_path / "out.xml"), "http://127.0.0.1:8200")
    out = ET.parse(tmp_path / "out.xml").getroot()
    assert out.findall("restricted_commands") == [] and "Annotation" not in (tmp_path / "out.xml").read_text()


# ------------------------------------------------------------------------------------------ a draft beside the released file
def _revised(hub, ref):
    """The draft's author (rana, who made it and so keeps it) has it released, then revised: the draft starts on the file in force."""
    from dmstree import decide
    rana = M(hub, "rana")
    hub.update_record(rana, ref, {"status": "review"})
    decide(hub, ref, "approve", "amara", workflow="dms-document")
    hub.update_record(rana, ref, {"status": "draft", "revision_reason": "Fix the wording"})   # Revise: the draft holds the same file as the one in force
    assert hub.records.read(*ref.split("/", 1))["status"] == "draft"


def _save(w, hub, ref, blob, words, who="rana", exit_save=True):
    sess = w.open(M(hub, who), ref, "file", blob)
    token, _ = w.issue(M(hub, who), sess["_id"], write=True, origin="http://hub.test")
    claims = w.verify(token, sess["_id"])
    w.check_file_info(M(hub, who), claims, sess)
    return w.put_file(M(hub, who), claims, w.db.get(sess["_id"]),
                      {"x-cool-wopi-isexitsave": "true"} if exit_save else {"x-cool-wopi-isautosave": "true"}, _odt(words))


def test_after_the_author_saves_a_revision_the_file_in_force_still_opens_to_a_reader_and_the_writer(docs, mock_cool, monkeypatch):
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://172.17.0.1:8204")
    app = App(hub, dev=True)
    _revised(hub, ref)
    assert _save(hub.editor, hub, ref, blob, "the revision")[0] == 200
    now = hub.records.read(*ref.split("/", 1))["file"]["blob"]
    assert now != blob   # the draft's file moved on; the released version still holds the first
    for who, query in (("jo", "?view=1"), ("rana", "?view=1&embed=1"), ("rana", "?embed=1")):
        code, headers, _ = _page(app, f"/records/{ref}/office/file/{blob}{query}", who)
        assert code == 200 and "Location" not in headers, (who, query, code)   # not sent on to the draft's file
    code, headers, _ = _page(app, f"/records/{ref}/office/file/{blob}?view=1", "jo")
    assert code == 200


def test_a_save_not_yet_a_version_is_made_one_before_the_record_moves_and_a_refused_save_is_not_lost(docs, mock_cool, monkeypatch):
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    App(hub, dev=True)
    rana = M(hub, "rana")
    assert _save(hub.editor, hub, ref, blob, "typed last", exit_save=False)[0] == 200   # kept as a working copy, no version yet
    assert hub.records.read(*ref.split("/", 1))["file"]["blob"] == blob
    hub.update_record(rana, ref, {"status": "review"})   # Send for review, from the same page
    held = hub.records.read(*ref.split("/", 1))
    assert held["status"] == "review" and held["file"]["blob"] != blob
    assert b"typed last" in zipfile.ZipFile(io.BytesIO(hub.db.get_file(held["file"]["blob"])[0])).read("content.xml")
    with pytest.raises(Denied):   # a save that comes after it locked is refused, and not dropped silently
        _save(hub.editor, hub, ref, held["file"]["blob"], "too late")
    assert hub.db.events.count({"action": "office.save_refused", "subject": ref}) == 1
    assert any((s.get("refused") or {}).get("blob") for s in hub.editor.db.find({"ref": ref}))


def test_someone_who_may_not_edit_a_draft_is_given_a_read_only_frame_on_its_page(docs, mock_cool, monkeypatch):
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://172.17.0.1:8204")
    app = App(hub, dev=True)
    hub.set_roles(M(hub, "rana"), "noor", [*M(hub, "noor")["roles"], "document-author"])   # writes documents, keeps and wrote none of this
    if hub.role_request("noor"):
        hub.approve_roles(M(hub, "amara"), "noor")
    assert hub.may_write(M(hub, "noor"), "Document")
    theirs = _page(app, f"/records/{ref}", "noor")[2].decode()
    assert ">Edit document<" not in theirs and "view=1&amp;embed=1" in theirs and "you can comment" in theirs
    mine = _page(app, f"/records/{ref}", "rana")[2].decode()
    assert ">Edit document<" in mine and "view=1&amp;embed=1" not in mine


def _version_of(hub, ref):
    return str(hub.records.read(*ref.split("/", 1))["meta"]["versionId"])


def test_a_move_after_the_persons_own_save_of_the_open_document_is_not_a_conflict_but_another_persons_change_is(docs, mock_cool, monkeypatch):
    """The page saves the open document before a move, so the move's form holds the version from before that save: the
    person's own save is not a change made by someone else (it was refused as "Rana Haddad changed this record")."""
    from nova.hub import Conflict
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    App(hub, dev=True)
    rana = M(hub, "rana")
    amara = M(hub, "amara")
    # another person's save of the document, or any other change of theirs, since the form was drawn: still the guard's
    opened = _version_of(hub, ref)
    assert _save(hub.editor, hub, ref, blob, "by amara", who="amara")[0] == 200
    with pytest.raises(Conflict, match="Amara Okafor changed this record"):
        hub.update_record(rana, ref, {"status": "review"}, expected_version=opened)
    opened = _version_of(hub, ref)
    hub.update_record(amara, ref, {"title": "Visitors, again"})
    with pytest.raises(Conflict):
        hub.update_record(rana, ref, {"status": "review"}, expected_version=opened)
    assert hub.records.read(*ref.split("/", 1))["status"] == "draft"
    # the person's own save, then the move from the form drawn before it: goes through
    opened = _version_of(hub, ref)   # the version the page's form holds
    now = hub.records.read(*ref.split("/", 1))["file"]["blob"]
    assert _save(hub.editor, hub, ref, now, "typed first")[0] == 200   # the page's save before the move: a new version
    assert _version_of(hub, ref) != opened
    hub.update_record(rana, ref, {"status": "review"}, expected_version=opened)   # not refused
    assert hub.records.read(*ref.split("/", 1))["status"] == "review"


def test_a_save_the_record_refused_is_said_on_its_page_to_the_person_whose_text_it_was(docs, mock_cool, monkeypatch):
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    app = App(hub, dev=True)
    assert "were not kept" not in _page(app, f"/records/{ref}")[2].decode()
    hub.update_record(M(hub, "rana"), ref, {"status": "review"})   # locks the record
    held = hub.records.read(*ref.split("/", 1))["file"]["blob"]
    with pytest.raises(Denied):
        _save(hub.editor, hub, ref, held, "too late")
    page = _page(app, f"/records/{ref}")[2].decode()
    assert "data-save-refused" in page and "Your last changes to this file were not kept: the record was locked" in page
    assert "data-save-refused" not in _page(app, f"/records/{ref}", "amara")[2].decode()   # not her text


def test_every_form_that_moves_or_answers_work_saves_the_open_document_first_and_the_edit_page_guards_leaving():
    """The page script's own text: the forms it saves before (a move, a task's answer, a decision, taking work, a
    signature) and the guard on the Edit page."""
    from nova.web import assets
    m = re.search(r"const SAVES_FIRST = /(.*)/;\n", assets.JS)
    assert m
    saves = re.compile(m.group(1).replace("[/]", "/"))   # the script's own pattern, read as Python reads it
    for url in ("/records/Document/ab12/move", "/items/item-9f2c/complete", "/items/item-9f2c/decide",
                "/items/item-9f2c/claim", "/items/item-9f2c/take-over", "/items/item-9f2c/release",
                "/runs/run-1/cancel", "/records/Document/ab12/sign"):
        assert saves.search(url), url
    for url in ("/records/Document/ab12/edit", "/items/item-9f2c/ack", "/records/Document/ab12/attach"):
        assert not saves.search(url), url
    assert "function leaveGuard()" in assets.JS and "leaveGuard();" in assets.JS and "beforeunload" in assets.JS


def test_the_editor_page_asks_collabora_to_answer_its_save_and_tells_the_record_page_how_it_went(docs, mock_cool, monkeypatch):
    """Collabora answers an Action_Save only when it was asked with Notify; without it the record's page never heard and
    its move always went ahead on a timer, saved or not. The answer is relayed as saved or as a failure."""
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    js = _page(App(hub, dev=True), SCRIPT)[2].decode()
    assert re.search(r"post\('Action_Save', \{[^}]*DontSaveIfUnmodified: true[^}]*Notify: true[^}]*\}\)", js)
    resp = js[js.index("MessageId === 'Action_Save_Resp'"):]
    resp = resp[:resp.index("});")]
    assert "{nova: 'saved', unmodified: v.result === 'unmodified'}" in resp   # "nothing to save" is told apart: it needs no wait
    assert "nova: 'save-failed'" in resp and "v.success" in resp
    assert "v.result === 'unmodified'" in resp   # nothing to save is a good answer, not a failure
    assert "nova: 'office-loaded'" in js   # the page asks only editors that have a document open


def _save_before_move_script() -> str:
    from nova.web import assets
    start = assets.JS.index("function saveBeforeMove()")
    return assets.JS[start:assets.JS.index("// A form marked data-leave-guard")]


def test_a_move_waits_for_the_save_and_does_not_go_on_when_it_failed_or_never_answered():
    """The page script's text: the move is submitted only on the editor's `saved`; a failure, or no answer within the
    wait, says in words that the document could not be saved and does not submit (there is no timer that submits)."""
    from nova.web import assets
    js = _save_before_move_script()
    assert 'm.data.nova === "saved"' in js and 'm.data.nova === "save-failed"' in js
    assert "const SAVE_WAIT_MS = 15000;" in assets.JS and "setTimeout(() => stop(" in js and "SAVE_WAIT_MS" in js
    # the only submit is `go`, and `go` is reached from the answer alone (never from the timer)
    assert js.count("requestSubmit(") == 1 and "setTimeout(go" not in js and "setTimeout(() => go" not in js
    assert "if (!waiting.size) go();" in js
    stop = js[js.index("const stop ="):js.index("const go =")]
    assert "The document could not be saved yet, so nothing was sent" in stop and "try again" in stop
    assert "requestSubmit" not in stop and "form.submit" not in stop and "go()" not in stop
    assert 'role: "alert"' in stop
    # while it waits: the pressed button is off with "Saving the document first…" beside it; at the end (go or stop) both undone
    assert "submitter.disabled = true" in js and "Saving the document first\\u2026" in js and "submitter.after(saying)" in js
    end = js[js.index("const end ="):js.index("const stop =")]
    assert "submitter.disabled = false" in end and "saying.remove()" in end
    assert js.index("const end =") < js.index("const stop =") < js.index("const go =")
    assert "end();" in stop and "end();" in js[js.index("const go ="):js.index("const heard =")]   # both ways out re-enable it


def test_the_move_waits_until_nova_holds_the_save_not_until_collabora_says_it_saved():
    """The page script's text. Collabora's `saved` is early (before its PutFile reaches Nova): the page reads Nova's save
    count before it asks, and goes on when the count has passed that and the last save was kept; an answer of `unmodified`
    needs no wait, a save Nova refused stops the move, and a save still owed from a try that timed out is waited for next time."""
    js = _save_before_move_script()
    assert 'fetch(f.getAttribute("src").split("?")[0] + "/saves"' in js
    # the count before the ask, then the ask (a save that lands later is the one waited for)
    assert js.index("before.set(f.contentWindow") < js.index('postMessage({ nova: "save" }')
    # `saved` from Collabora alone does not release the move: only the count (`held`) does, and nothing-to-save
    heard = js[js.index("const heard ="):js.index('window.addEventListener("message", heard);')]
    assert "go()" not in heard and "waiting.delete" not in heard
    assert "m.data.unmodified && !owed.has(m.source)" in heard and "held(m.source)" in heard and "watch()" in heard
    watch = js[js.index("const watch ="):js.index("const heard =")]
    assert "s.saves > before.get(w)" in watch and "if (s.ok) held(w)" in watch and "stop(String(s.why" in watch
    assert "setTimeout(watch, 250)" in watch   # polls until it moves; the one timer (SAVE_WAIT_MS) ends the wait
    held = js[js.index("const held ="):js.index("// Nova has the save")]
    assert "owed.delete(w)" in held and "if (!waiting.size) go();" in held
    stop = js[js.index("const stop ="):js.index("const go =")]
    assert "owed.set(w" in stop and "requestSubmit" not in stop   # an unseen save is waited for on the next try
    assert js.count("requestSubmit(") == 1


def test_the_record_edit_page_is_marked_to_ask_before_it_is_left(docs, mock_cool, monkeypatch):
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    page = _page(App(hub, dev=True), f"/records/{ref}?edit=1")[2].decode()
    assert re.search(r'<form[^>]*action="/records/Document/[^"]*/edit"[^>]*data-leave-guard', page)


# ------------------------------------------------------------------------------------------------ a blank on create
def _create(app, hub, fields: dict, file=None, mid="rana"):
    """POST the create form of a Document as the browser does (multipart: the file box is always sent)."""
    b = "----blankcreate"
    out = b""
    for k, v in {"owned_by": a_document_space(hub), **fields}.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    name, ctype, data = file or ("", "application/octet-stream", b"")
    out += (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n").encode() + data + f"\r\n--{b}--\r\n".encode()
    return app.handle("POST", "/records/Document", {"cookie": f"nova_as={mid}", "host": "127.0.0.1:8204",
                                                    "origin": "http://127.0.0.1:8204",
                                                    "content-type": f"multipart/form-data; boundary={b}"}, out)


def _the_new_document(hub, title):
    found = [r for r in hub.records.search("Document", limit=None) if r.get("title") == title]
    assert len(found) == 1
    return found[0]


def test_the_create_form_offers_one_drop_down_of_blank_kinds_then_attach_a_completed_file(docs, mock_cool, monkeypatch):
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    hub.set_organization(M(hub, "rana"), {"blank_kinds": ["odt", "ods", "odp"]})
    page = _page(App(hub, dev=True), "/records/Document/new")[2].decode()
    box = page.split("data-attach>", 1)[1].split("</select>", 1)[0]
    assert re.findall(r'<option value="(\w+)"( selected)?', box) == [("odt", " selected"), ("ods", ""), ("odp", ""), ("attach", "")]
    assert "Attach a completed file" in box and "data-attach-box hidden" in page   # the file box waits for "attach"
    monkeypatch.delenv("NOVA_COLLABORA_URL")   # no Collabora: the file box only
    page = _page(App(hub, dev=True), "/records/Document/new")[2].decode()
    assert "data-attach" not in page and 'type="file" name="file"' in page


def test_a_blank_word_or_powerpoint_file_keeps_the_capitals_of_its_name_in_a_sentence(docs, mock_cool, monkeypatch):
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    hub.set_organization(M(hub, "rana"), {"blank_kinds": ["docx", "pptx", "odt", "odp"]})
    app = App(hub, dev=True)
    box = _page(app, "/records/Document/new")[2].decode().split("data-attach>", 1)[1].split("</select>", 1)[0]
    assert re.findall(r">(Blank [^<]+)<", box) == ["Blank Word document (.docx)", "Blank PowerPoint presentation (.pptx)",
                                                   "Blank text document (.odt)", "Blank presentation (OpenDocument) (.odp)"]
    rec = make_doc(hub, M(hub, "rana"), {"title": "Rota", "status": "draft"})
    assert _page(app, f"/records/Document/{rec['id']}/office/file/new", method="POST", body=b"kind=pptx&name=Rota")[0] == 303
    said = [ev["data"].get("comment") for ev in hub.db.events.find({"action": "record.updated", "subject": f"Document/{rec['id']}"})]
    assert "New PowerPoint presentation: Rota.pptx" in said


def test_creating_a_document_from_a_blank_names_it_after_the_title_and_opens_the_editor(docs, mock_cool, monkeypatch):
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    rana = M(hub, "rana")
    hub.set_organization(rana, {"blank_kinds": ["odt", "ods", "odp"]})
    app = App(hub, dev=True)
    for kind in ("odt", "ods", "odp"):
        code, headers, body = _create(app, hub, {"title": f"Plan {kind}", "_blank_file": kind})
        assert code == 303, body.decode()[:300]
        rec = _the_new_document(hub, f"Plan {kind}")
        att = rec["file"]
        assert att["name"] == f"Plan {kind}.{kind}" and att["contentType"] == cool.mime_of(kind)
        assert headers["Location"] == f"/records/Document/{rec['id']}/office/file/{att['blob']}"
        z = zipfile.ZipFile(io.BytesIO(hub.read_file(rana, f"Document/{rec['id']}", att["blob"])[0]))
        assert z.namelist()[0] == "mimetype" and z.infolist()[0].compress_type == zipfile.ZIP_STORED
        assert z.read("mimetype") == cool.mime_of(kind).encode()
        assert any(ev for ev in hub.db.events.find({"action": "record.created", "subject": f"Document/{rec['id']}"}))
    assert _page(app, headers["Location"])[0] == 200   # the editor page opens on the new file


def test_a_blank_kind_not_offered_or_with_a_file_too_is_refused_and_the_choice_is_kept(docs, mock_cool, monkeypatch):
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    hub.set_organization(M(hub, "rana"), {"blank_kinds": ["odt"]})
    app = App(hub, dev=True)
    code, _, body = _create(app, hub, {"title": "Nope", "_blank_file": "ods"})
    assert code == 422 and b"blank files offered" in body
    code, _, body = _create(app, hub, {"title": "Both", "_blank_file": "odt"}, ("a.pdf", "application/pdf", b"%PDF-1.4 x"))
    assert code == 422 and b"choose one" in body
    page = body.decode()
    assert re.search(r'<option value="odt" selected>', page)   # the choice is kept
    assert not [r for r in hub.records.search("Document", limit=None) if r.get("title") in ("Nope", "Both")]
    code, _, body = _create(app, hub, {"title": "Kept", "_blank_file": "attach"}, ("a.pdf", "application/pdf", b"%PDF-1.4 x"))
    assert code == 303
    rec = _the_new_document(hub, "Kept")
    assert rec["file"]["name"] == "a.pdf" and rec["file"]["contentType"] == "application/pdf"
    assert hub.read_file(M(hub, "rana"), f"Document/{rec['id']}", rec["file"]["blob"])[0] == b"%PDF-1.4 x"
    assert "/office/" not in _create(app, hub, {"title": "Plain", "_blank_file": "attach"}, ("b.pdf", "application/pdf", b"%PDF-1.4 y"))[1]["Location"]


def test_the_refused_form_keeps_attach_as_the_choice(docs, mock_cool, monkeypatch):
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    hub.set_organization(M(hub, "rana"), {"blank_kinds": ["odt"]})
    code, _, body = _create(App(hub, dev=True), hub, {"title": "", "_blank_file": "attach"}, ("a.pdf", "application/pdf", b"%PDF-1.4 x"))
    assert code == 422
    assert re.search(r'<option value="attach" selected>', body.decode()) and "data-attach-box hidden" not in body.decode()

def test_saving_a_new_export_format_keeps_the_blank_files_of_an_organization_that_never_chose_them(docs):
    hub, _, _ = docs
    app = App(hub, dev=True)
    local = hub.db.get_setting("organization_local", {})   # an organization from before the setting
    hub.db.set_setting("organization_local", {k: v for k, v in local.items() if k != "blank_kinds"})
    assert hub.blank_kinds() == ["docx", "xlsx", "pptx"]
    page = _page(app, "/settings/organization", "rana")[2].decode()
    shown = re.findall(r'name="blank_kinds" value="(\w+)" checked', page)
    assert shown == ["docx", "xlsx", "pptx"]
    body = ("name=Test&escalation_role=document-controller&timezone=America%2FHalifax&office_format=opendocument&_blank_kinds=1"
            + "".join(f"&blank_kinds={k}" for k in shown)).encode()
    assert _page(app, "/settings/organization", "rana", "POST", body)[0] == 200
    assert hub.office_format() == "opendocument" and hub.blank_kinds() == ["docx", "xlsx", "pptx"]   # the blanks did not move


def test_a_blank_kind_the_field_does_not_accept_is_refused_on_post(docs, mock_cool, monkeypatch):
    hub, _, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    rana = M(hub, "rana")
    hub.set_organization(rana, {"blank_kinds": ["odt", "ods"]})
    rec = make_doc(hub, rana, {"title": "Rota", "status": "draft"})
    app = App(hub, dev=True)
    rt = hub.record_type("Document")
    monkeypatch.setitem(rt.field("file"), "accept", ["odt"])   # the field takes text documents only
    monkeypatch.setattr(hub, "record_type", lambda t, *a, **k: rt if t == "Document" else type(hub).record_type(hub, t, *a, **k))
    code, _, body = _page(app, f"/records/Document/{rec['id']}/office/file/new", method="POST", body=b"kind=ods&name=Rota")
    assert code == 422 and b"kinds of blank file" in body
    assert not hub.read_record(rana, f"Document/{rec['id']}").get("file")
    assert _page(app, f"/records/Document/{rec['id']}/office/file/new", method="POST", body=b"kind=odt&name=Rota")[0] == 303


def _watched(app, hub, ref, who="rana"):
    """The record's page, and the address and stamp it watches its files by."""
    page = _page(app, f"/records/{ref}", who)[2].decode()
    got = re.search(r'id="content" data-files-watch="([^"]+)" data-files-stamp="([^"]+)"', page)
    assert got, "the page does not watch its files"
    return page, got[1], got[2].replace("&quot;", '"')


def _asked(app, url, tag, who="rana"):
    code, headers, _ = app.handle("GET", url, {"cookie": f"nova_as={who}", "host": "127.0.0.1:8204", "if-none-match": tag}, b"")
    return code, headers.get("ETag")


def test_a_save_that_changes_the_file_moves_the_stamp_the_open_page_watches_and_one_that_does_not_leaves_it(docs, mock_cool, monkeypatch):
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://172.17.0.1:8204")
    app = App(hub, dev=True)
    _, url, first = _watched(app, hub, ref)
    assert url == f"/records/{ref}/files-stamp" and _asked(app, url, first) == (304, first)
    assert _save(hub.editor, hub, ref, blob, "typed", exit_save=False)[0] == 200   # a working copy: the record is as it was
    assert _asked(app, url, first) == (304, first)
    assert _save(hub.editor, hub, ref, blob, "typed")[0] == 200
    code, second = _asked(app, url, first)
    assert code == 200 and second != first
    held = hub.records.read(*ref.split("/", 1))["file"]["blob"]
    assert _save(hub.editor, hub, ref, held, "typed")[0] == 200   # saved again with the same bytes
    assert hub.records.read(*ref.split("/", 1))["file"]["blob"] == held
    assert _asked(app, url, second) == (304, second) and _watched(app, hub, ref)[2] == second
    code, _, _ = app.handle("GET", url, {"host": "127.0.0.1:8204"}, b"")   # nobody signed in
    assert code != 200


@pytest.mark.integration   # a browser
def test_the_open_page_redraws_its_parts_after_a_save_and_leaves_the_document_frame_alone(docs, mock_cool, monkeypatch):
    """The page script, in headless Chrome, over the record's own page before and after a save: ``fetch`` answers as
    the server did."""
    from nova.web import assets
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://172.17.0.1:8204")
    app = App(hub, dev=True)
    before, url, first = _watched(app, hub, ref)
    assert _save(hub.editor, hub, ref, blob, "typed")[0] == 200
    after, _, second = _watched(app, hub, ref)
    # the open tab as it comes back holds parts that need the page's script: tabbed form parts, a slot picker, a row
    # grid, a markdown box and a list's filter
    wired = (
        '<form id="w-form"><nav class="form-tabs"><a href="#w-one">One</a><a href="#w-two">Two</a></nav>'
        '<fieldset id="w-one" class="tabpanel"><input name="a"></fieldset>'
        '<fieldset id="w-two" class="tabpanel"><input name="b"></fieldset><button>Save</button></form>'
        '<div data-slots><select data-slot-day><option value="">Any</option><option value="mon">Mon</option></select>'
        '<select data-slot-with><option value="">Anyone</option></select><select data-slot-time><optgroup label="x">'
        '<option value="1" data-day="mon">9</option><option value="2" data-day="tue">10</option></optgroup></select></div>'
        '<div data-grid="g"><table><thead><tr><th>A</th></tr></thead><tbody data-grid-rows><tr><td><input name="g.0.a"></td></tr>'
        '<tr data-grid-new="1"><td><input name="g.1.a"></td></tr>'
        '</tbody></table><button type="button" data-grid-add hidden>Add a row</button></div>'
        '<label>Notes<textarea class="markdown" id="w-md" name="notes"></textarea></label>'
        '<form><select data-filter-field><option value="">(none)</option><option value="state">State</option></select>'
        '<span data-filter-pick="state" hidden><select><option>Open</option></select></span></form>')
    after, put = re.subn(r'<div class="rec-tab" id="tab-details">', lambda m: m[0] + wired, after)
    assert put == 1
    main = lambda page: re.search(r"<main[^>]*>.*</main>", page, re.S)[0]
    stub = ("const AFTER=" + json.dumps(after).replace("</", "<\\/") + ", NEW=" + json.dumps(second) + ";"
            "window.asked=[];"
            "window.fetch=(u,o)=>{asked.push(u);const h=(o&&o.headers)||{};"
            # a card whose list is asked for once the page is drawn is answered its rows: answered the page, it would ask without end
            "if(String(u).includes('/listed/'))return Promise.resolve({ok:true,text:()=>Promise.resolve('<p>Rows</p>')});"
            f"if(String(u)==={json.dumps(url)})return Promise.resolve(h['If-None-Match']===NEW"
            "?{status:304,ok:false,headers:new Headers()}:{status:200,ok:true,headers:new Headers({ETag:NEW})});"
            "return Promise.resolve({status:200,ok:true,headers:new Headers(),text:()=>Promise.resolve(AFTER)});};")
    look = ("const tabs=()=>document.querySelector('#tabs').textContent,"
            "head=()=>document.querySelector('figure[data-doc] .rec-file-head a[download]').getAttribute('href');"
            "const frame=document.querySelector('iframe.doc-office'),src=frame.getAttribute('src'),was=[tabs(),head()];"
            "const $=(s)=>document.querySelector(s),all=(s)=>document.querySelectorAll(s).length;"
            "const used=()=>{"  # first as the redraw left them
            "$('#w-form nav a[href=\"#w-two\"]').click();const day=$('[data-slot-day]');day.value='mon';"
            "day.dispatchEvent(new Event('change'));$('[data-grid-add]').click();const by=$('[data-filter-field]');"
            "by.value='state';by.dispatchEvent(new Event('change'));"
            "const first={tab:[$('#w-one').hidden,$('#w-two').hidden],"
            "off:$('[data-slot-time] option[value=\"2\"]').disabled,rows:all('[data-grid] tbody tr'),"
            "editors:all('.rec-tab .md-editor'),pick:!$('[data-filter-pick]').hidden};"
            # run again over the same nodes: nothing is made or bound twice (one click still adds one row)
            "PH.wire(document);PH.wire($('.rec-tab'));$('[data-grid-add]').click();"
            "return {...first,again:[all('[data-grid] tbody tr'),all('.rec-tab .md-editor'),all('#w-form .tab-next'),"
            "all('[data-grid-remove]')]};};"
            "setTimeout(()=>{const wired=used();document.getElementById('out').textContent=JSON.stringify({wired,was,now:[tabs(),head()],"
            "same:frame===document.querySelector('iframe.doc-office')&&frame.getAttribute('src')===src,"
            f"pages:asked.filter((u)=>String(u)!=={json.dumps(url)}&&!String(u).includes('/saves')&&!String(u).includes('/listed/')).length}});}},20000);")
    doc = ("<!doctype html><meta charset=utf-8><body>" + main(before) + "<pre id=out></pre>"
           f"<script>{stub}</script><script>{assets.JS}</script>"
           "<script>window.addEventListener('load',()=>{" + look + "});</script>")
    got = chrome_json(doc=doc)
    held = hub.records.read(*ref.split("/", 1))["file"]["blob"]
    assert blob in got["was"][1] and held in got["now"][1]
    assert got["was"][0] != got["now"][0]   # the History tab counts the new version
    assert got["same"] is True
    assert got["pages"] == 1   # one fetch of the page for one change, however often the stamp is asked
    assert got["wired"] == {"tab": [True, False], "off": True, "rows": 2, "editors": 1, "pick": True, "again": [3, 1, 1, 3]}


def test_a_file_is_held_open_while_somebody_has_it_open_or_has_typed_what_no_version_holds(wopi):
    """What an action asks before it replaces a file (``hooks.held_open``, #770)."""
    w, hub, ref, blob = wopi
    assert not hooks.held_open(hub, ref, "file", blob)
    fid, token = _open(w, hub, ref, blob, "rana")
    assert not hooks.held_open(hub, ref, "file", blob)   # asked for, not yet opened by the editor
    assert _call(w, "POST", fid, token, override="LOCK", x_wopi_lock="L1")[0] == 200
    assert hooks.held_open(hub, ref, "file", blob) and not hooks.held_open(hub, ref, "file", "0" * 64)
    assert _call(w, "POST", fid, token, override="UNLOCK", x_wopi_lock="L1")[0] == 200
    assert not hooks.held_open(hub, ref, "file", blob)
    assert _call(w, "POST", fid, token, override="LOCK", x_wopi_lock="L2")[0] == 200
    assert _call(w, "POST", fid, token, _odt("typed"), x_wopi_lock="L2", x_cool_wopi_isautosave="true")[0] == 200
    hub.db["office_drafts"].update({"_id": fid}, {"$set": {"lock": None}})   # their lock ran out, what they typed is no version yet
    assert hooks.held_open(hub, ref, "file", blob)


def test_how_many_pages_a_file_comes_to_is_counted_on_the_pdf_the_editor_makes(docs, monkeypatch):
    from nova import filetext, hooks
    from nova.integrations import convert
    hub = docs[0]
    asked = []
    monkeypatch.setattr(convert, "convert_url", lambda: "http://editor.invalid")
    monkeypatch.setattr(convert, "convert", lambda data, ext, to: asked.append((ext, to)) or b"%PDF")
    monkeypatch.setattr(filetext, "pdf_page_count", lambda pdf: 3)
    assert hooks.pages_of(hub, b"words", "report.docx") == 3 and asked == [("docx", "pdf")]
    monkeypatch.setattr(convert, "convert", lambda data, ext, to: None)
    assert hooks.pages_of(hub, b"words", "report.docx") is None
    monkeypatch.setattr(convert, "convert_url", lambda: None)
    assert hooks.pages_of(hub, b"words", "report.docx") is None
