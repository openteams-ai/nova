"""Whose words an agent's save carries, and the mentions in them (issue #92).

One rule for every agent seat (a reply, ``fill_blank``, ``edit``): the people who have the document open to edit are authors
of what the seat saves only when it holds changes that are not the seat's own (``Coedit._reading``, ``Wopi._carries``), and
so may not approve it; and a mention in a comment a person had not saved, which the seat's save carries, is sent on that
save (``Wopi._tell_mentioned``). Against the test Collabora, but for the two last, which need no editor."""

import time

import pytest

from conftest import M
from nova.integrations import coedit as ce

from test_coedit import AGENT
from test_coedit_blank import MARK, person_saves, plan  # noqa: F401 - plan is a fixture
from test_coedit_reply import (PEOPLE, Seats, WORDS, asked_in_file, file_mention, open_it, ready, type_at_end,  # noqa: F401
                               view, versions_of, words_of)
from test_coedit_sheet import stage_book  # noqa: F401 - fixture
from test_dms_control import approval
from test_file_comment_store import _thread
from test_office import _open, docs, mock_cool  # noqa: F401 - fixtures
from test_office_comments import _notices
from nova import filecomments


def closed(w, ref):
    """Once everyone has left, and Collabora has saved what it would and unlocked."""
    end = time.monotonic() + 60
    while any(s.get("lock") for s in w.db.find({"ref": ref})):
        assert time.monotonic() < end, "the document was not closed"
        time.sleep(0.2)


def approves(hub, ref, who) -> bool:
    """The draft is sent for review: whether ``who`` may approve it."""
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
    assert approves(hub, ref, "amara") is not typed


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
    assert "amara" in hub.revision_authors(ref) and not approves(hub, ref, "amara")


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
    from nova.integrations import collabora as cool
    from nova.integrations.wopi import Wopi
    hub, ref, blob = docs
    w = Wopi(hub, cool.Collabora(mock_cool, "http://hub.test"))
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
