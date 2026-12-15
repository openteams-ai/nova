"""A controlled document has no body (dms 56): the words are its file. Text an older document held stays in its stored
record and is shown once as a comment by Nova (the upgrade writes no new version); the record still saves."""
import pytest

from conftest import M
from nova.live import live_of
from notes import notes  # noqa: F401 - a fixture: dms and its demo
from test_dms_spaces import _old, _space
from test_web import server  # noqa: F401 - a fixture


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
