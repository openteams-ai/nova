"""A controlled document has no body (dms 57): the words are its file. Text an older document held stays in its stored
record and is shown once as a comment by Nova (the upgrade writes no new version); the record still saves."""
import pytest

from conftest import M, make_doc
from dmstree import decide
from nova import keep
from nova.live import live_of
from notes import notes  # noqa: F401 - a fixture: dms and its test data
from test_dms_spaces import _old, _space
from test_web import server  # noqa: F401 - a fixture

BODY_NOTE = "Text this document held before documents lost their body:"


@pytest.fixture
def dms(notes):  # noqa: F811
    return notes[0]


def _upgrade(hub):
    dmspack = next(m for m in hub.pack.modules if m.id == "dms").module
    actor = {"id": "hub", "kind": "automation", "name": "Nova"}
    hub.upgrade_state, posted, got = {}, [], {"more": True}
    while got and got.get("more"):
        got = dmspack.upgrade_body_to_comment(hub, actor)
        posted += got["documents_with_a_comment"]
    return posted


def _held(hub, status="released"):
    rec = {"resourceType": "Document", "title": "Old", "status": status, "keeper": "rana", "body": "Wash hands twice.",
           "owned_by": {"reference": f"DocumentSpace/{_space(hub)['id']}"}}
    return f"Document/{hub.records.create('Document', rec)['id']}"


def test_a_document_has_no_body_field(dms):
    assert dms.record_type("Document").field("body") is None


def test_the_upgrade_shows_old_body_text_once_as_a_comment_and_keeps_the_record_as_it_was(dms):
    hub = dms
    ref = _held(hub)
    empty = _old(hub, "Empty")
    before = hub.records.read(*ref.split("/", 1))
    assert _upgrade(hub) == [ref]
    assert _upgrade(hub) == []   # marked by the comment it posted
    said = [c["body"] for c in live_of(hub).comments(M(hub, "rana"), ref)]
    assert len(said) == 1 and said[0].startswith("Text this document held before documents lost their body:")
    assert said[0].endswith("Wash hands twice.")
    assert hub.records.read(*ref.split("/", 1)) == before and before["body"] == "Wash hands twice."   # untouched, no new version
    assert live_of(hub).comments(M(hub, "rana"), empty) == []


def test_a_document_still_holding_its_old_body_saves_other_fields_and_refuses_a_changed_body(dms):
    from nova.hub import Invalid
    hub = dms
    ref = _held(hub, "draft")
    rana = M(hub, "rana")
    hub.update_record(rana, ref, {"title": "Renamed"})
    got = hub.records.read(*ref.split("/", 1))
    assert got["title"] == "Renamed" and got["body"] == "Wash hands twice."
    with pytest.raises(Invalid):
        hub.update_record(rana, ref, {"body": "new words"})


def _said(hub, ref):
    return [c["body"] for c in live_of(hub).comments(M(hub, "rana"), ref)]


def _draft_with_body(hub, text, title="Hand washing"):
    """A draft document holding ``text`` as an older dms did (written to the store: no write accepts a body any more)."""
    d = make_doc(hub, M(hub, "rana"), {"title": title, "keeper": "rana", "words": "In the file."})
    hub.records.update("Document", d["id"], {**hub.records.read("Document", d["id"]), "body": text})
    return f"Document/{d['id']}"


def _release(hub, ref):
    hub.update_record(M(hub, "rana"), ref, {"status": "review"})
    decide(hub, ref, "approve", "amara", workflow="dms-document")


def test_a_long_body_is_split_in_order_with_the_note_on_the_first_and_a_blank_one_posts_nothing(dms):
    hub = dms
    text = "".join(f"line {n:05d}. " for n in range(1000))   # about 12000 characters
    ref, blank = _draft_with_body(hub, text), _draft_with_body(hub, "  \n\n  ", "Blank")
    _upgrade(hub)
    said = _said(hub, ref)
    assert len(said) == 3 and all(len(s) <= 5000 for s in said)
    assert said[0].startswith(BODY_NOTE) and not any(BODY_NOTE in s for s in said[1:])
    assert said[0].split("\n\n", 1)[1] + "".join(said[1:]) == text.strip()
    assert _said(hub, blank) == []


def test_a_person_s_comment_that_begins_like_the_note_does_not_stop_the_upgrade(dms):
    hub = dms
    ref = _draft_with_body(hub, "Real words.")
    live_of(hub).comment(M(hub, "rana"), ref, BODY_NOTE + " (pasted)")
    assert _upgrade(hub) == [ref]
    assert _upgrade(hub) == []


def test_a_document_being_revised_shows_the_text_in_force_never_the_draft_s(dms):
    hub = dms
    ref = _draft_with_body(hub, "The text in force.")
    _release(hub, ref)
    hub.move_record(M(hub, "rana"), ref, "draft", {"revision_reason": "Changing it"})
    rid = ref.split("/")[1]
    hub.records.update("Document", rid, {**hub.records.read("Document", rid), "body": "Secret draft text."})
    _upgrade(hub)
    said = _said(hub, ref)
    assert len(said) == 1 and "The text in force." in said[0] and "Secret draft" not in said[0]
    assert hub.records.read("Document", rid)["body"] == "Secret draft text."   # the draft's stays in the record


def test_a_released_document_s_signatures_stay_current(dms):
    hub = dms
    ref = _draft_with_body(hub, "Signed words.")
    _release(hub, ref)
    before = [(s["by"], s["current"]) for s in hub.signatures(M(hub, "rana"), ref)]
    assert before and all(c for _, c in before)
    _upgrade(hub)
    assert [(s["by"], s["current"]) for s in hub.signatures(M(hub, "rana"), ref)] == before


def test_text_written_after_reading_outside_words_is_marked_on_the_comment_and_framed_in_the_record(dms):
    hub = dms
    ref = _draft_with_body(hub, "What the web said.")
    keep.mark_kept(hub, ref, by="An agent", outside=True)
    _upgrade(hub)
    (c,) = live_of(hub).comments(M(hub, "rana"), ref)
    assert c["outside"] is True
    rec = hub.records.read(*ref.split("/", 1))
    agent = hub.member("scribe-agent")
    assert "What the web said." in keep.framed_for(hub, agent, rec)["body"]
    assert keep.framed_for(hub, agent, rec)["body"] != rec["body"]
    assert keep.framed_for(hub, M(hub, "rana"), rec)["body"] == rec["body"]


@pytest.mark.parametrize("old_body", ["An older text.", None])
def test_restoring_a_version_leaves_a_held_body_as_the_record_has_it(dms, old_body):
    hub = dms
    rana = M(hub, "rana")
    ref = _draft_with_body(hub, old_body) if old_body else f"Document/{make_doc(hub, rana, {'title': 'T', 'keeper': 'rana'})['id']}"
    hub.update_record(rana, ref, {"title": "First"})
    version = hub.record_history(rana, ref)[0]["version"]
    rid = ref.split("/")[1]
    hub.records.update("Document", rid, {**hub.records.read("Document", rid), "body": "The text held now."})
    hub.update_record(rana, ref, {"title": "Second"})
    live_of(hub).restore(rana, ref, version)
    got = hub.records.read("Document", rid)
    assert got["title"] == "First" and got["body"] == "The text held now."


PROCEDURE = '''{"id": "Procedure", "extends": "Document", "key": "PRC", "label": "Procedure", "plural": "Procedures",
  "field": [{"name": "wording", "label": "Wording", "type": "markdown", "live": true}]}'''


def _procedure(hub):
    hub.approve(M(hub, "amara"), "type", "Procedure", hub.propose("type", M(hub, "rana"), PROCEDURE)["version"])


def test_a_kind_change_after_the_upgrade_drops_the_body_and_the_comment_keeps_its_text(dms):
    hub = dms
    _procedure(hub)
    ref = _draft_with_body(hub, "Kept in the comment.")
    _upgrade(hub)
    for run in hub.engine.runs(record=ref, status="running"):
        hub.engine.cancel(M(hub, "rana"), run["id"], "to change its kind")
    new = hub.change_kind(M(hub, "rana"), ref, "Procedure")
    after = f"Procedure/{new['id']}"
    assert "body" not in hub.records.read("Procedure", new["id"])
    assert any("Kept in the comment." in s for s in _said(hub, after))


def test_a_kind_stored_before_that_still_narrows_body_gets_no_body_of_its_own(dms):
    """An organization's kept definition may still hide the body the parent has since dropped (an overlay's did): the narrowing
    is ignored, never read as a new field of the kind's own (which would bring the body back)."""
    hub = dms
    src = '''{"id": "Notice", "extends": "Document", "key": "NTC", "label": "Notice", "plural": "Notices",
      "field": [{"name": "body", "show": false}]}'''
    hub.approve(M(hub, "amara"), "type", "Notice", hub.propose("type", M(hub, "rana"), src)["version"])
    assert hub.record_type("Notice").field("body") is None
    assert "body" not in hub.record_type("Notice").top_keys()
