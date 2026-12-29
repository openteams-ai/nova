"""Whose words an agent's save carries, and the mentions in them (issue #92).

One rule for every agent seat (a reply, ``fill_blank``, ``edit``): the people who have the document open to edit are authors
of what the seat saves only when it holds changes that are not the seat's own (``Coedit._reading``, ``Wopi._carries``), and
so may not approve it; and a mention in a comment a person had not saved, which the seat's save carries, is sent on that
save (``Wopi._tell_mentioned``). And what a person typed is not lost when they leave before a seat that saves nothing
(``Wopi._left_behind``). Against the test Collabora, but for those that take ``mock_cool`` or ``ready``, which need no editor."""

import io
import time
import zipfile

import pytest

from conftest import M
from dmslib import coedit as ce, filecomments, lib

from test_coedit import AGENT, NEW, OLD, PERSON, events, replace, stage, versions  # noqa: F401 - stage is a fixture
from test_coedit_blank import MARK, person_saves, plan  # noqa: F401 - plan is a fixture
from test_coedit_reply import (PEOPLE, Seats, TYPED, WORDS, asked_in_file, body_of, file_mention, open_it, ready,  # noqa: F401
                               type_at_end, view, versions_of, words_of)
from test_coedit_sheet import stage_book  # noqa: F401 - fixture
from test_dms_control import approval
from test_file_comment_store import _thread
from test_office import _call, _open, docs, mock_cool  # noqa: F401 - fixtures
from test_office_comments import _notices
from nova import filetext
from nova.hub import Invalid


def closed(w, ref):
    """Once everyone has left, and Collabora has saved what it would and unlocked."""
    end = time.monotonic() + 60
    while any(s.get("lock") for s in w.db.find({"ref": ref})):
        assert time.monotonic() < end, "the document was not closed"
        time.sleep(0.2)


def settled(hub, w, ref):
    """rana accepts what is tracked in the file, in the editor, and saves it: no agent's change is open any more."""
    person = view(w, hub, ref, "rana")
    try:
        person.send_uno(".uno:AcceptAllTrackedChanges")
        person_saves(w, person, ref)
    finally:
        person.leave()
    closed(w, ref)


def approves(hub, w, ref, who) -> bool:
    """The draft is sent for review, once a person has settled what an agent changed in it: whether ``who`` may approve it."""
    if lib.openchanges.changes_in(words_of(hub, ref), "docx"):
        with pytest.raises(Invalid, match="tracked change.* an agent made .* open in its file"):
            hub.update_record(M(hub, "rana"), ref, {"status": "review"})
        settled(hub, w, ref)
    hub.update_record(M(hub, "rana"), ref, {"status": "review"})
    ok, why = hub.engine.eligibility(M(hub, who), approval(hub, ref))
    assert ok or "does not also approve" in why, why
    return ok


def reply(hub, w, ref, row):
    """The agent answers rana's first comment in the document."""
    name = hub.read_record(M(hub, "rana"), ref)["file"]["name"]
    first = filecomments.comments_in(words_of(hub, ref), "docx")[0]["key"]
    w.reply_seconds = 90.0
    got = w.reply_in_file(M(hub, AGENT), file_mention(hub, ref, name, first, "rana"), WORDS)
    assert (got["where"], got["saved"]) == ("live", True), got


def fill(hub, w, ref, row):
    res = ce.Coedit(w).fill_blank(row["id"], "site", "North yard", mark=MARK, title="Site")
    assert res["saved"], res


def edit(hub, w, ref, row):
    """Every kind of step a text edit has, so that none of its own changes is taken for a person's."""
    res = ce.Coedit(w).edit(row["id"], [
        {"op": "replace", "find": "Closing words.", "with": "Closing remarks."},
        {"op": "insert", "after": "of the visit.", "text": " See the notes."},
        {"op": "comment", "on": "Approach", "text": "Which approach?"},
        {"op": "add_row", "after": "Room", "cells": ["Spare", "none"]}])
    assert res["saved"] and res["applied"] == 4, res


ACTS = {"reply": reply, "fill": fill, "edit": edit}


@pytest.fixture
def doc(plan, monkeypatch):
    hub, w, host, ref, row = plan
    monkeypatch.setattr(hub, "wopi", w, raising=False)
    return hub, w, ref, row


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("act,typed", [("reply", True), ("reply", False), ("fill", True), ("fill", False),
                                       ("edit", True), ("edit", False)])
def test_only_someone_with_unsaved_changes_is_made_an_author_by_an_agents_save(doc, act, typed):
    """amara has the document open. Having typed and not saved, they are an author of what the agent saves and may not
    approve it; having only had it open, they are not and may. Undo: take ``unsaved`` as False in ``Coedit._reading`` (the
    typed edit fails; the saved file's words still tell a reply's and a fill's) or as True (the others fail)."""
    hub, w, ref, row = doc
    person = view(w, hub, ref, "amara")
    try:
        if typed:
            type_at_end(person)
        ACTS[act](hub, w, ref, row)
    finally:
        person.leave()
    closed(w, ref)
    assert (AGENT in hub.revision_authors(ref)) is (typed or act != "reply")      # a reply of comments only has no author
    # the History tab says the same of the save: the agent's, with amara when the words are theirs too, and what kind it is
    last = [r for r in hub.history_rows(M(hub, "rana"), ref) if r["kind"] == "file" and r.get("saved")][-1]
    assert (last["actor"]["id"], last["actor"]["kind"]) == (AGENT, "agent") and last["version"] == versions_of(hub, ref)[-1]["version"]
    assert last["saved"] == f"version {last['version']}" + ("" if typed or act != "reply" else ", comments only")
    assert (M(hub, "amara")["name"] in last["actor"]["authors"]) is typed
    assert ("amara" in hub.revision_authors(ref)) is typed
    assert approves(hub, w, ref, "amara") is not typed


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("act", ["reply", "fill", "edit"])
def test_what_a_person_types_after_the_seat_has_read_the_session_is_theirs_too(doc, monkeypatch, act):
    """Nothing is unsaved when the seat reads; amara types before it saves. Undo: in ``Wopi._carries`` return False for a
    reply (the reply fails) or a fill (the fill fails), or drop ``changed`` from ``Coedit._save`` (the edit fails)."""
    hub, w, ref, row = doc
    person = view(w, hub, ref, "amara")
    read = ce.Coedit._reading

    def then_types(self, ed, sock):
        read(self, ed, sock)
        assert w.db.get(ed.sess["_id"])["coedit"][ed.id]["unsaved"] is False
        type_at_end(person)
        sock.settle(1.0)

    monkeypatch.setattr(ce.Coedit, "_reading", then_types)
    try:
        ACTS[act](hub, w, ref, row)
    finally:
        person.leave()
    closed(w, ref)
    assert "amara" in hub.revision_authors(ref) and not approves(hub, w, ref, "amara")


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("typed", [True, False])
def test_in_a_workbook_a_cell_typed_after_the_reading_is_its_writers(stage_book, monkeypatch, typed):
    """A workbook's words are not read in the session, so the saved cells are compared. Undo: return False for ``cells`` in
    ``Wopi._carries`` (typed fails), or leave out ``not in mine`` there (the other fails)."""
    hub, w, host, ref, row = stage_book
    person = view(w, hub, ref, "amara")
    read = ce.Coedit._reading

    def then_types(self, ed, sock):
        read(self, ed, sock)
        if typed:
            person.send_uno(".uno:GoToCell", {"ToPoint": {"type": "string", "value": "$A$8"}})
            person.send_uno(".uno:EnterString", {"StringName": {"type": "string", "value": "typed by a person"}})
            person.settle(1.0)
            sock.settle(1.0)

    monkeypatch.setattr(ce.Coedit, "_reading", then_types)
    try:
        res = ce.Coedit(w).edit(row["id"], [{"op": "set", "sheet": "Budget", "cell": "B2", "value": "15"}])
        assert res["saved"], res
    finally:
        person.leave()
    closed(w, ref)
    assert ("amara" in hub.revision_authors(ref)) is typed


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("act", ["reply", "fill"])
def test_a_mention_in_an_unsaved_comment_is_told_on_the_agents_save_and_only_once(doc, act):
    """amara writes a comment that mentions jo and does not save; the agent's save carries it, and amara closes without
    another change. Undo: call ``_tell_mentioned`` only when not ``replying`` (the reply fails), or skip every comment of a
    seat's save (both fail)."""
    hub, w, ref, row = doc
    person = view(w, hub, ref, "amara")
    try:
        person.send_uno(".uno:GoToEndOfDoc")
        person.send_uno(".uno:InsertAnnotation", {"Html": {
            "type": "string", "value": '<a href="https://nova.test/team/jo">@Jo</a> please look'}})
        person.settle(1.0)
        assert _notices(hub, "jo") == []
        ACTS[act](hub, w, ref, row)
        assert [(n["by"], n["ref"]) for n in _notices(hub, "jo")] == [("amara", ref)]
    finally:
        person.leave()
    closed(w, ref)
    assert len(_notices(hub, "jo")) == 1
    later = view(w, hub, ref, "amara")      # and a person's later save does not say it again
    try:
        type_at_end(later)
        person_saves(w, later, ref)
    finally:
        later.leave()
    closed(w, ref)
    assert len(_notices(hub, "jo")) == 1


def test_a_seats_save_tells_what_people_wrote_and_never_what_its_agent_wrote(docs, mock_cool):
    """Undo: drop the ``persons`` test in ``_tell_mentioned`` (liam is told), or the row noted for the agent's own comment
    (the person's later save tells liam)."""
    from dmslib import collabora as cool
    from dmslib import opened
    hub, ref, blob = docs
    w = opened(hub, cool.Collabora(mock_cool, "http://hub.test"))
    hub.add_member(M(hub, "rana"), {"id": "amara2", "kind": "person", "name": PEOPLE["amara"], "roles": []})
    agent = M(hub, AGENT)
    fid, _ = _open(w, hub, ref, blob, "rana")
    sess = w.db.get(fid)
    body = _thread(("a", "", PEOPLE["rana"], "2026-12-15T09:00:00", "Please look", ["jo"]),
                   ("b", "", agent["name"], "2026-12-15T09:01:00", "And you", ["liam"]),
                   ("c", "", PEOPLE["amara"], "2026-12-15T09:02:00", "Which of us?", ["noor"]))
    new = hub.add_file(M(hub, "rana"), "Document", body, "Threads.odt", "application/vnd.oasis.opendocument.text")["blob"]
    sess = {**sess, "name": "Threads.odt", "contentType": "application/vnd.oasis.opendocument.text"}
    w._tell_mentioned(agent, sess, new, {"views": []})
    assert [n["by"] for n in _notices(hub, "jo")] == ["rana"]
    assert _notices(hub, "liam") == []      # the agent's own
    assert _notices(hub, "noor") == []      # two people hold that name: left for a person's save
    w._tell_mentioned(agent, sess, new, {"views": ["amara"]})      # one of them has the document open
    assert [n["by"] for n in _notices(hub, "noor")] == ["amara"]
    w._tell_mentioned(M(hub, "rana"), sess, new)
    assert [len(_notices(hub, who)) for who in ("jo", "liam", "noor")] == [1, 0, 1]


def test_a_save_the_editor_makes_with_the_seats_token_before_the_reading_counts_as_unsaved(ready, monkeypatch):
    """An autosave clears the editor's flag, so one with the seat's own token, which names nobody, is remembered. Undo: drop
    the ``early`` update in ``Wopi._put_file``."""
    hub, ref, blob, w = ready
    row, after = asked_in_file(hub, w, ref, blob)
    open_it(w, hub, ref)

    class Early(Seats):
        def __call__(self, base, origin, *, deadline):
            seat = super().__call__(base, origin, deadline=deadline)
            join = seat.join

            def joined(docurl):
                join(docurl)
                seat.save()
                seat.q.clear()
            seat.join = joined
            return seat

    w.reply_transport = Early(w)
    seen = []
    note = ce.Coedit._note
    monkeypatch.setattr(ce.Coedit, "_note", lambda self, ed, **k: (seen.append(k), note(self, ed, **k))[1])
    got = w.reply_in_file(M(hub, AGENT), row, WORDS)
    assert (got["where"], got["saved"]) == ("live", True), got
    assert next(k["unsaved"] for k in seen if "unsaved" in k) is True


# ---------------------------------------------------------------- a person who leaves before the seat does
EDIT = [replace(), {"op": "insert", "after": "Badges", "text": "!"}]


def leaves(person, sock):
    """rana leaves, and the editor has told the seat (``sock``) so: the seat is the last one in."""
    at = sock.mark()
    person.leave()
    sock.wait(lambda m: m.startswith("viewinfo:") and PERSON not in ce.Coedit._editing_views(sock), 30, "rana has left", since=at)


def leaves_with_the_seat_in(hub, w, ref, row, ends, does, when, steps=None):
    """rana has the file open, does something in it (``does``, given their view of it) before the seat joins, before its first step
    or after it (``when``), saves nothing and leaves; then the agent's edit ends without a save (``ends``). The session, once
    Collabora has closed the file."""
    person = view(w, hub, ref, PERSON)
    if when == "before it joins":
        does(person)

    class Seat(ce.Coedit):
        def _apply(self, sock, who, st):
            if not person.sock:      # (the next step of an edit whose time ran out in the first)
                return super()._apply(sock, who, st)
            if when == "before its step":
                does(person)
            if when != "after its step":
                leaves(person, sock)
            got = super()._apply(sock, who, st)
            if when == "after its step":
                does(person)
                leaves(person, sock)
            if ends == "time":
                sock.deadline = time.monotonic()
            elif ends == "switched off":
                hub.set_status(hub.member(hub.member(AGENT)["sponsor"]), AGENT, "disabled", "test")
            elif ends == "cut off":
                sock.sock.close()
            elif ends == "no answer to its step":
                raise ce.Stopped("lost", "Collabora did not answer")
            return got
    res = Seat(w).edit(row["id"], {"steps": steps or ([replace("nothing like this", "x")] if ends == "nothing applied" else EDIT)})
    assert not res["saved"] and bool(res["stopped"]) is (ends != "nothing applied")
    closed(w, ref)
    return w.db.find({"ref": ref})[0]


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("ends,when", [("nothing applied", "before its step"), ("nothing applied", "before it joins"),
                                       ("time", "before its step"), ("switched off", "before it joins")])
def test_what_a_person_typed_and_left_unsaved_is_their_version_when_the_agents_edit_saves_nothing(stage, ends, when):
    """Collabora does not save when the person leaves, as the seat is still in: it saves as the seat leaves, with the seat's token.
    Refused, as that save was, the person's words were in no version and no kept file. Undo: return None from
    ``Wopi._left_behind`` and this fails."""
    hub, w, host, ref, row = stage
    sess = leaves_with_the_seat_in(hub, w, ref, row, ends, type_at_end, when)
    words = body_of(hub, ref)
    assert TYPED in words and OLD in words and NEW not in words          # theirs, and nothing of the agent's
    assert [v["actor"] for v in versions(hub, ref)] == [PERSON, PERSON] and hub.revision_authors(ref) == {PERSON}
    assert not sess.get("working") and not sess.get("refused") and not sess["joined"] and not events(hub, "coedit.saved")


def kept_words(hub, w, ref, name):
    """The words of the file kept when a save was not taken, which the track names and the person is told of on the record's page."""
    sess = w.db.find({"ref": ref})[0]
    assert len(versions(hub, ref)) == 1 and not sess.get("working")
    blob = sess["refused"]["blob"]
    assert [e["data"]["blob"] for e in events(hub, "office.save_refused")] == [blob]
    rec = hub.read_record(M(hub, PERSON), ref)
    assert "unfinished change" in w.refusal(M(hub, PERSON), rec, "file", rec["file"]["blob"])
    return filetext.document_words(hub.db.get_file(blob)[0], name, "")


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("ends,when", [("switched off", "after its step"), ("cut off", "after its step"),
                                       ("no answer to its step", "before its step")])
def test_a_stopped_agents_unfinished_change_is_in_no_version_and_the_persons_words_with_it_are_kept(stage, ends, when):
    """What a person typed after the agent's step keeps the editor from undoing the step, an agent cut off from Collabora can undo
    nothing, and a step it had no answer to may have been made: the closing save holds both. It is nobody's version; the
    file is kept, and the person told. Undo: leave ``wrote`` out of ``Coedit._leave``, or for the last set it once the step is made,
    and this fails."""
    hub, w, host, ref, row = stage
    leaves_with_the_seat_in(hub, w, ref, row, ends, type_at_end, when)
    words = kept_words(hub, w, ref, "Visitors.docx")
    assert TYPED in words and NEW in words


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("ends", ["nothing applied", "switched off"])
def test_in_a_workbook_a_cell_typed_and_left_unsaved_is_kept(stage_book, ends):
    """A workbook's words are not read, so whether the agent's cell was put back is not known: once it has set one, the file is kept
    and is no version. Undo: say True at the end of ``Coedit._take_back`` (switched off), or return None from
    ``Wopi._left_behind`` (nothing applied)."""
    hub, w, host, ref, row = stage_book

    def cell(person):
        person.send_uno(".uno:GoToCell", {"ToPoint": {"type": "string", "value": "$A$8"}})
        person.send_uno(".uno:EnterString", {"StringName": {"type": "string", "value": "typed by a person"}})
        person.settle(1.0)
    leaves_with_the_seat_in(hub, w, ref, row, ends, cell, "before its step", [
        {"op": "set", "sheet": "Budget", "cell": "B4" if ends == "nothing applied" else "B2", "value": "15"}])     # (B4 is a formula)
    if ends == "switched off":
        assert "typed by a person" in kept_words(hub, w, ref, "Budget.xlsx")
    else:
        assert [v["actor"] for v in versions(hub, ref)] == [PERSON, PERSON]
        assert "typed by a person" in filetext.document_words(words_of(hub, ref), "Budget.xlsx", "")


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("back", [True, False])
def test_a_filled_field_that_was_not_saved_is_not_the_persons(doc, monkeypatch, back):
    """A field is filled without a tracked change, so only the seat knows whether the mark is back (``back``). Undo: leave ``wrote`` out
    of ``fill_blank``'s ``_leave`` and the second case fails: the agent's value is in the person's version."""
    hub, w, ref, row = doc
    person = view(w, hub, ref, PERSON)

    class Full(ce.Coedit):
        def _save(self, ed, sock, result):
            type_at_end(person)
            leaves(person, sock)
            raise ce.Stopped("save", "the disk is full")
    if not back:
        monkeypatch.setattr(ce.Coedit, "_take_blank_back", lambda *a: False)
    res = Full(w).fill_blank(row["id"], "site", "North yard", mark=MARK, title="Site")
    assert "disk" in res["stopped"] and res["applied"] is not back
    closed(w, ref)
    if back:
        words = filetext.document_words(words_of(hub, ref), "Plan.docx", "")
        assert [v["actor"] for v in versions(hub, ref)] == [PERSON, PERSON] and TYPED in words and "North yard" not in words
    else:
        words = kept_words(hub, w, ref, "Plan.docx")
        assert TYPED in words and "North yard" in words


@pytest.mark.integration   # a real Collabora
def test_someone_who_only_had_the_file_open_is_given_no_version(stage):
    """The seat turned track changes on and off, so the file is saved as it closes, with the words it had. Undo: take ``_typed`` as
    True in ``Wopi._left_behind`` and this fails."""
    hub, w, host, ref, row = stage
    sess = leaves_with_the_seat_in(hub, w, ref, row, "nothing applied", lambda person: None, "before its step")
    assert len(versions(hub, ref)) == 1 and not sess.get("refused") and not events(hub, "office.save_refused")


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("what,when", [("a comment", "before its step"), ("bold words", "before it joins")])
def test_a_change_a_person_left_unsaved_that_is_not_words_is_kept_too(stage, what, when):
    """The document's words are the same. Undo: in ``Wopi._left_behind`` do not compare the comments (the comment is lost), or leave out
    ``unsaved`` (the bold words are)."""
    hub, w, host, ref, row = stage

    def does(person):
        if what == "bold words":
            person.send_uno(".uno:SelectAll")
            person.send_uno(".uno:Bold")
            return person.settle(1.0)
        at = person.send_uno(".uno:InsertAnnotation", {"Text": {"type": "string", "value": "Which day is meant?"}})
        person.wait(lambda m: ce._added_comment(m, "Which day is meant?"), 30, "the comment", since=at)
    leaves_with_the_seat_in(hub, w, ref, row, "nothing applied", does, when)
    assert [v["actor"] for v in versions(hub, ref)] == [PERSON, PERSON]
    comments = [(c["author"], c["text"]) for c in filecomments.comments_in(words_of(hub, ref), "docx")]
    assert comments == ([(M(hub, PERSON)["name"], "Which day is meant?")] if what == "a comment" else [])


CLOSING = {"x_cool_wopi_isexitsave": "true", "x_wopi_lock": "seat"}


@pytest.mark.parametrize("case,code,made,kept", [
    ("left by two", 200, True, False), ("the lock ran out", 200, True, False), ("nobody was seen", 403, False, False),
    ("cut off, nobody seen", 403, False, False), ("cut off", 403, False, True), ("the agent's comment is in it", 403, False, True)])
def test_the_save_a_file_closes_with_is_never_the_agents(ready, case, code, made, kept):
    """What Collabora sends with a seat's token as the file closes, the seat gone or still there (``cut off``: its socket failed, and
    Nova has not heard so). The words are the people's who were seen in the session, each an author of the version; with
    something of the agent's in it, it is kept and is no version. Undo, in ``Wopi``: the refusal of an exit save in
    ``handle`` (cut off), the authors among the new comments in ``_left_behind`` (the agent's comment), ``_join`` there (left by two)."""
    hub, ref, blob, w = ready
    row, after = asked_in_file(hub, w, ref, blob)
    sess = open_it(w, hub, ref)
    agent, fid = M(hub, AGENT), sess["_id"]
    token, _ = w.issue(agent, fid, write=True, origin="http://hub.test", mention=row["id"], edit="ce-1")
    seen = [] if "nobody" in case else ["amara", "rana"]
    sets = ({"coedit": {"ce-1": {"mention": row["id"], "by": AGENT, "views": seen}}} if "cut off" in case
            else {"left": {"people": [AGENT, *seen], "agents": [AGENT]}})
    w.db.update({"_id": fid}, {"$set": {**sets, "joined": [], "lock": None if case == "the lock ran out" else {"id": "seat", "exp": "9999", "by": AGENT}}})
    notes = [("a", "", PEOPLE["rana"], "2026-12-15T09:00:00", "Is the time right?", [AGENT])]
    if case == "the agent's comment is in it":
        notes.append(("b", "", agent["name"], "2026-12-15T09:05:00", "Which?", []))
    was = len(versions_of(hub, ref))
    body = _thread(*notes)
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        body = filecomments.rewrite(body, {"content.xml": z.read("content.xml").replace(b"Visitors sign in.", b"Visitors sign in at the desk.")})
    assert _call(w, "POST", fid, token, body, **CLOSING)[0] == code
    if made and case != "the lock ran out":      # (a save that is taken is followed by the unlock; one that is refused is not)
        assert _call(w, "POST", fid, token, override="UNLOCK", x_wopi_lock="seat")[0] == 200
    now, sess = versions_of(hub, ref), w.db.get(fid)
    assert len(now) - was == int(made) and bool(sess.get("refused")) is kept and not w._lock_of(sess)
    if made:
        assert now[-1]["actor"] == "amara" and set(now[-1]["authors"]) == {"amara", "rana"} and not sess.get("left")
    assert AGENT not in hub.revision_authors(ref)


def test_who_was_seen_in_a_file_is_forgotten_with_the_sitting(ready):
    """The lock Collabora takes when nobody holds one starts a sitting: the people an earlier one named have no part in it. Undo:
    leave ``left`` out of ``LOCK`` in ``Wopi.override`` and this fails."""
    hub, ref, blob, w = ready
    fid, token = _open(w, hub, ref, blob, "rana")
    for lock, stays in (({"id": "L1", "exp": "9999", "by": AGENT}, True), (None, False)):
        w.db.update({"_id": fid}, {"$set": {"left": {"people": ["amara"], "wrote": True}, "lock": lock}})
        assert _call(w, "POST", fid, token, override="LOCK", x_wopi_lock="L1")[0] == 200
        assert ("left" in w.db.get(fid)) is stays
