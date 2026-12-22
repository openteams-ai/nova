"""Whose words an agent's save carries (issue #92).

One rule for every agent seat (a reply, ``fill_blank``, ``edit``): the people who have the document open to edit are authors
of what the seat saves only when it holds changes that are not the seat's own (``Coedit._reading``, ``Wopi._carries``), and
so may not approve it. Against the test Collabora, but for the last, which needs no editor."""

import time

import pytest

from conftest import M
from nova.integrations import coedit as ce

from test_coedit import AGENT
from test_coedit_blank import MARK, plan  # noqa: F401 - plan is a fixture
from test_coedit_reply import (Seats, WORDS, asked_in_file, file_mention, open_it, ready, type_at_end,  # noqa: F401
                               view, versions_of, words_of)
from test_coedit_sheet import stage_book  # noqa: F401 - fixture
from test_dms_control import approval
from test_office import docs, mock_cool  # noqa: F401 - fixtures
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
