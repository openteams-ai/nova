"""Whoever loses the right to a document they have open in the editor, or only the right to change it (#759): what Collabora is
answered, what their page is told, and what the others go on with. The page's script is in tests/test_editor_access_in_browser.py, the
real editor in tests/test_coedit_limits.py. In the yard of tests/test_limits.py, where Jo writes documents too (all invented)."""
import json

import pytest

from conftest import M
from dmslib import collabora as cool, office_pages, opened
from dmstree import doc, folder, ref, release_document, revise_document
from nova import approved, permission_lines as lines
from nova.access_edit import ACTIONS
from nova.limits import CHANGE, SEE
from nova.web.server import App
from test_by_space import space, specification
from test_limits import AUTHORS, groups, yard  # noqa: F401 - yard is a fixture
from test_limits_open import keep_out, versions
from test_office import _call, _odt, _open, mock_cool  # noqa: F401 - mock_cool is a fixture

pytestmark = pytest.mark.usefixtures("at_a_page")   # who limits a record does it on a page of Nova's
CONTROLLERS, READERS = "document-controller", "workshop-front-desk"   # Rana and Amara, and Jo with them; and Jo's own group
GONE = (404, b'{"error": "no such file"}')   # as for a file that never was


def lists(**said) -> dict:
    return {**dict.fromkeys(ACTIONS, [CONTROLLERS, AUTHORS]), "limit": [AUTHORS], **said}


def open_draft(h) -> str:
    """A draft of Sam's in a space with a specification of its own, by which Jo writes it as a controller and reads it anyhow."""
    groups(h, "jo", READERS, CONTROLLERS)
    shed = space(h, "The shed", specification(h, "Shed", Document=lists(view=[CONTROLLERS, AUTHORS, READERS])))
    r = ref(doc(h, "sam", "Zephyr in words", ref(folder(h, "sam", "Zephyr of the shed", shed))))
    att = h.add_file(M(h, "sam"), "Document", cool.blank_document("odt"), "Words.odt", cool.mime_of("odt"))
    h.update_record(M(h, "sam"), r, {"file": att})
    return r


def says_now(h, **said) -> None:
    """The specification of the shed says something else of documents from now on."""
    at = f"{lines.TYPE}/shed"
    kept = [x for x in h.records.read(lines.TYPE, "shed")["lines"] if x["types"] != ["Document"]]
    approved.put_again(h, at, {"lines": [*kept, {"types": ["Document"], "comment": "view", **lists(**said)}]}, "Who may open a document")
    with h._definitions_change():   # (as an approval of one ends)
        pass


def by_group(h, r):
    h.set_limit(M(h, "sam"), r, SEE, groups=[CONTROLLERS, AUTHORS])
    yield
    groups(h, "jo", READERS)


# how somebody loses the document, and how they lose only the right to change it: what is so before, and then what happens
OUT = {"a limit": lambda h, r: _then(lambda: keep_out(h, r)),
       "a group": by_group,
       "the specification of its space": lambda h, r: _then(lambda: says_now(h, **dict.fromkeys(ACTIONS, [AUTHORS]))),
       "being switched off": lambda h, r: _then(lambda: h.set_status(M(h, "rana"), "jo", "disabled", "Left", stop="all", work={}))}
READS = {"a limit": lambda h, r: _then(lambda: keep_out(h, r, CHANGE)),
         "a group": lambda h, r: _then(lambda: groups(h, "jo", READERS)),
         "the specification of its space": lambda h, r: _then(
             lambda: says_now(h, view=[CONTROLLERS, AUTHORS, READERS], edit=[AUTHORS]))}


def _then(what):
    yield
    what()


@pytest.fixture
def desk(yard, mock_cool, monkeypatch):  # noqa: F811
    """Sam's draft, open to edit for Sam and for Jo: ``(editor, hub, ref, file id, Sam's token, Jo's token, ask)``; ``ask(token)`` is what
    the page is told."""
    h, _ = yard
    r = open_draft(h)
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    app = App(h, dev=True)
    w = opened(h, cool.Collabora(mock_cool, "http://hub.test"))
    blob = h.read_record(M(h, "sam"), r)["file"]["blob"]
    fid, sams = _open(w, h, r, blob, "sam")
    _, jos = _open(w, h, r, blob, "jo")

    def ask(token: str) -> dict:
        code, headers, body = app.handle("POST", office_pages.ASK, {"host": "127.0.0.1:8204"}, token.encode())
        assert headers["Cache-Control"] == "no-store"
        return json.loads(body) if code == 200 else {"code": code}
    return w, h, r, fid, sams, jos, ask


def info(w, fid, token) -> dict:
    code, _, body = _call(w, "GET", fid, token)
    return json.loads(body) if code == 200 else {"code": code}


@pytest.mark.parametrize("way", OUT)
def test_nothing_more_is_sent_to_them_or_saved_in_their_name_and_their_page_is_told(desk, way):
    w, h, r, fid, sams, jos, ask = desk
    going = OUT[way](h, r)
    next(going)
    stays, goes = w.still_shown("sam", fid), w.still_shown("jo", fid)
    assert info(w, fid, jos)["UserCanWrite"] and ask(jos)["may"] == ask(sams)["may"] == "edit" and stays() and goes()
    _call(w, "POST", fid, jos, b"", override="LOCK", x_wopi_lock="L1")
    before = versions(h, r)
    next(going, None)
    assert ask(jos) == {"may": "", "saved": None} and not goes()
    refused = [_call(w, "GET", fid, jos), _call(w, "GET", fid, jos, contents=True), _call(w, "POST", fid, jos, _odt("By Jo"), x_wopi_lock="L1")]
    assert {code for code, _, _ in refused} <= {401, 403, 404} and not any(b"Zephyr" in out or b"Words" in out for _, _, out in refused)
    assert versions(h, r) == before
    # Sam goes on as before, with what Jo had typed in the document they share, and the version is Sam's alone
    assert info(w, fid, sams)["UserCanWrite"] and ask(sams)["may"] == "edit" and stays()
    assert _call(w, "POST", fid, sams, _odt("By Jo and Sam"), x_wopi_lock="L1")[0] == 200 and versions(h, r) == before + 1
    last = h.db.record_versions.find_one({"type": "Document", "id": r.partition("/")[2]}, sort=[("version", -1)])
    assert last["actor"] == "sam" and "Jo Tremblay" not in last["comment"]


@pytest.mark.parametrize("way", READS)
def test_whoever_loses_only_the_right_to_change_it_reads_on(desk, way):
    w, h, r, fid, sams, jos, ask = desk
    writes = w.still_shown("jo", fid)
    assert ask(jos)["may"] == "edit" and writes()
    going = READS[way](h, r)
    next(going), next(going, None)
    assert ask(jos)["may"] == "read" and not writes()   # the connection they write by ends, and the one they come back by stays
    assert w.still_shown("jo", fid)() and ask(sams)["may"] == "edit"
    said = info(w, fid, jos)
    assert said["ReadOnly"] and not said["UserCanWrite"] and _call(w, "GET", fid, jos, contents=True)[0] == 200
    before = versions(h, r)
    assert _call(w, "POST", fid, jos, _odt("By Jo"))[0] == 403 and versions(h, r) == before


def test_a_record_that_is_locked_takes_the_document_from_nobody(desk):
    """Who was writing is told when they save, as before: a lock holds for everybody, and is no right that they lost."""
    w, h, r, fid, sams, jos, ask = desk
    writes = w.still_shown("sam", fid)
    lc = h.record_type("Document").lifecycle
    row = h.db.records.get(r)
    state = next(s for s in lc["locked"] if s not in ((lc.get("comment_by") or {}).get("states") or []))
    h.db.records.set(r, {"data": {**row["data"], lc["path"]: state}})
    assert w.locked(h.records.read(*r.split("/"))) and not info(w, fid, sams).get("UserCanWrite")
    assert ask(sams)["may"] == "edit" and writes()


def test_a_draft_that_is_shown_to_its_writers_alone_is_closed_for_whoever_is_none_any_more(desk):
    """While a document is revised, whoever may not change it is shown the version in force: they read on while that is what the file holds."""
    w, h, r, fid, sams, jos, ask = desk
    release_document(h, r)
    revise_document(h, r)
    keep_out(h, r, CHANGE)
    assert ask(jos)["may"] == "read"
    _call(w, "POST", fid, sams, _odt("Of the next revision"))
    assert ask(jos)["may"] == "" and ask(sams)["may"] == "edit"
    at = w.open(M(h, "jo"), r, "file", h.read_record(M(h, "jo"), r)["file"]["blob"])   # what Jo is given now
    assert at["in_force"] and {w.standing(who, at) for who in ("jo", "sam")} == {"read"}   # nobody writes in that one


@pytest.mark.parametrize("no", ["not a member now", "not on the list", "kept from the record"])
def test_each_question_closes_it_by_itself(desk, monkeypatch, no):
    """The lists, the reach and the member are asked one by one, as one may say no where the others don't."""
    w, h, r, fid, *_ = desk
    monkeypatch.setattr(h, "listed", lambda *a, **k: no != "not on the list")
    monkeypatch.setattr(h, "kept_from", lambda *a, **k: "a limit" if no == "kept from the record" else None)
    if no == "not a member now":
        me = M(h, "jo")
        monkeypatch.setattr(h, "member", lambda mid: {**me, "status": "disabled"})
    assert w.standing("jo", w.db.get(fid)) == ""


def test_whoever_is_given_the_review_has_it_open_to_comment(desk, monkeypatch):
    w, h, r, fid, sams, jos, ask = desk
    monkeypatch.setattr(w, "_writes", lambda *a: False)
    assert ask(jos)["may"] == "read"
    monkeypatch.setattr(w, "may_comment", lambda member, *a, **k: member["id"] == "jo")
    assert ask(jos)["may"] == "edit" and ask(sams)["may"] == "read"


def test_nobody_has_a_document_open_that_is_gone_nor_anybody_who_is_not_there(desk):
    w, h, r, fid, *_ = desk
    sess = w.db.get(fid)
    assert w.standing("sam", sess) == "edit" and w.standing("nobody", sess) == ""
    assert w.standing("sam", {**sess, "ref": "Document/not-there"}) == ""


def test_the_page_is_told_when_the_file_was_last_made_a_version_and_nothing_else(desk):
    w, h, r, fid, sams, jos, ask = desk
    assert ask(sams) == {"may": "edit", "saved": None}
    _call(w, "POST", fid, sams, _odt("By Sam"), x_cool_wopi_isautosave="true")
    assert ask(jos)["saved"] is None   # (a working copy is no version yet)
    _call(w, "POST", fid, sams, _odt("By Sam"))
    assert 0 <= ask(jos)["saved"] < 600 and set(ask(jos)) == {"may", "saved"}
    h.db.office_drafts.update({"_id": fid}, {"$set": {"saved_at": "2026-12-01T00:00:00.000Z"}})
    assert ask(jos)["saved"] > 600


def test_whoever_may_do_nothing_is_told_nothing_that_happens_to_it_after(desk):
    w, h, r, fid, sams, jos, ask = desk
    nobodys, _ = w.issue({"id": "nobody"}, fid, write=True, origin="")   # a member who is gone
    _call(w, "POST", fid, sams, _odt("By Sam"))
    assert ask(jos)["saved"] is not None
    keep_out(h, r)
    told = {"may": "", "saved": None}
    assert ask(jos) == ask(nobodys) == told
    before = versions(h, r)
    _call(w, "POST", fid, sams, _odt("By Sam again"))
    assert versions(h, r) == before + 1 and ask(sams)["saved"] is not None
    assert ask(jos) == ask(nobodys) == told
    h.db.office_drafts.delete({"_id": fid})   # nor that the file is gone
    assert ask(jos) == ask(nobodys) == told


def test_the_page_is_answered_for_the_token_of_its_editor_alone(desk):
    w, h, r, fid, sams, jos, ask = desk
    reads, _ = w.issue(M(h, "jo"), fid, write=False, origin="")
    assert ask(reads)["may"] == "read"   # opened to read, and told of no more than that
    old, _ = w.issue(M(h, "jo"), fid, write=True, origin="", ttl=-1)
    agents, _ = w.issue(M(h, "jo"), fid, write=True, origin="", mention="m-1", edit="e-1")
    for token in ("", "nonsense", jos[:-4] + "AAAA", old, agents):
        assert ask(token) == {"code": 404}, token
    h.editor = None   # (Collabora is not set up any more)
    assert ask(jos) == {"code": 404}
