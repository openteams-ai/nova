"""A controlled document is a page (the core's ``Page``): title, parent and keeper, in the one page tree. The
module's upgrade carries documents an older version stored (status words, the ``owner`` field) across."""

from builders import dms as dms_data
import pytest

from conftest import M, snapshot_onto, make_doc
from test_module_workflows import install


@pytest.fixture
def dms(hub):
    def build(h):
        install(h, "dms")
        dms_data.build(h)
    snapshot_onto(hub, "dms-page", build, modules=["dms"])
    return hub


def test_a_document_is_a_page_with_a_keeper_and_its_own_states(dms):
    hub = dms
    rt = hub.record_type("Document")
    assert hub.is_a("Document", "Page") and rt.field("keeper") and not rt.field("owner")
    assert rt.field("status")["choices"] == ["draft", "review", "released", "retiring", "superseded", "discarded"]
    assert rt.workflow["id"] == "dms-document" and rt.field("file")["office"] is True
    rana = M(hub, "rana")
    d = make_doc(hub, rana, {"title": "Sharps", "keeper": "rana"})
    f = hub.create_record(rana, "DocumentFolder", {"title": "Annexes", "owned_by": d["owned_by"]})
    p = make_doc(hub, rana, {"title": "Sharps annex", "parent": f"DocumentFolder/{f['id']}"})
    assert hub.records.read("Document", p["id"])["parent"] == f"DocumentFolder/{f['id']}"


def test_the_upgrade_carries_old_statuses_and_owners_across(dms):
    dmspack = next(m for m in dms.pack.modules if m.id == "dms").module
    hub = dms
    me = M(hub, "rana")
    old = hub.records.create("Document", {"resourceType": "Document", "title": "Filed before", "status": "approved",
                                          "owner": "rana", "revision": 2})
    ref = f"Document/{old['id']}"
    actor = {"id": "hub", "kind": "automation", "name": "Nova"}
    got = dmspack.upgrade_documents_to_pages(hub, actor)
    assert got and ref in " ".join(got["documents_moved"])
    rec = hub.records.read("Document", old["id"])
    assert (rec["status"], rec.get("keeper"), "owner" in rec) == ("released", "rana", False)
    assert hub.engine.runs(record=ref) and me


def test_a_controlled_document_has_no_live_text_of_its_own_its_words_are_its_file(dms):
    """What a page's live editor did to a document's body is gone (dms 56): the editor offers nothing for it, and a save of a body is refused."""
    from nova.hub import Invalid
    from nova.live import live_of
    hub = dms
    rana = M(hub, "rana")
    assert hub.record_type("Document").field("body") is None
    d = make_doc(hub, rana, {"title": "Handwashing", "keeper": "rana", "words": "Wash."})
    ref = f"Document/{d['id']}"
    with pytest.raises(Exception):
        live_of(hub).join(rana, ref, "body")
    with pytest.raises(Invalid):
        hub.update_record(rana, ref, {"body": "Wash twice."})
    assert "body" not in hub.records.read("Document", d["id"])
