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
    """What a page's live editor did to a document's body is gone (dms 57): the editor offers nothing for it, and a save of a body is refused."""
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


# A kind of document with text written live: what the lifecycle's and a package's locks say to a live session (a document
# itself has none; an organization may give a kind of it one).
PROCEDURE = """{"id": "Procedure", "extends": "Document", "key": "PRC", "label": "Procedure", "plural": "Procedures",
  "field": [{"name": "wording", "label": "Wording", "type": "markdown", "live": true}]}"""


def _procedure(hub, **data):
    if not hub.record_type("Procedure"):
        hub.approve(M(hub, "amara"), "type", "Procedure", hub.propose("type", M(hub, "rana"), PROCEDURE)["version"])
    from conftest import a_document_space, words_file
    rana = M(hub, "rana")
    where = {} if data.get("owned_by") else {"owned_by": {"reference": a_document_space(hub)}}
    return hub.create_record(rana, "Procedure", {"keeper": "rana", "file": words_file(hub, rana, "The words."), **where, **data})


def test_a_live_field_is_edited_live_while_its_document_is_a_draft_and_is_locked_in_review_and_released(dms):
    from nova import ot
    from nova.hub import Denied
    from nova.live import live_of
    hub, live = dms, live_of(dms)
    rana = M(hub, "rana")

    def ins(text, words):
        return [ot.u16len(text), words]

    d = _procedure(hub, title="Handwashing", wording="Wash.")
    ref = f"Procedure/{d['id']}"
    got = live.join(rana, ref, "wording")
    assert got["mode"] == "edit" and not got.get("why")
    assert live.submit(rana, ref, "wording", "rana-1-aaaa", got["seq"], ins(got["text"], " Twice."))["seq"] == 1
    hub.update_record(rana, ref, {"status": "review"})        # in review the words are what is being reviewed: not edited
    seen = live.join(rana, ref, "wording")
    assert seen["mode"] == "watch" and seen["why"]
    with pytest.raises(Denied):
        live.submit(rana, ref, "wording", "rana-2-bbbb", 1, ins("Wash. Twice.", " More."))
    from dmstree import decide
    decide(hub, ref, "approve", "amara", workflow="dms-document", step="approve")
    assert hub.records.read("Procedure", d["id"])["status"] == "released"
    done = live.join(rana, ref, "wording")
    assert done["mode"] == "watch" and "released" in done["why"]
    with pytest.raises(Denied):
        live.submit(rana, ref, "wording", "rana-3-cccc", 1, ins("Wash. Twice.", " More."))


def test_a_draft_in_a_package_under_review_is_not_edited_live_and_says_why_in_the_save_s_own_words(dms):
    """The live editor refuses whenever the save would refuse the text for a lock: the document's own locked state (above),
    and a package that holds it. A draft below a package in review is watched, not edited, with the words the save gives."""
    from nova.hub import Denied, Invalid
    from nova.live import live_of
    from conftest import a_document_space
    hub, live = dms, live_of(dms)
    rana = M(hub, "rana")
    pkg = hub.create_record(rana, "DocumentPackage", {"title": "Spring review", "keeper": "rana",
                                                      "owned_by": {"reference": a_document_space(hub)}})
    pref = f"DocumentPackage/{pkg['id']}"
    d = _procedure(hub, title="Visitor log", wording="Sign in.", owned_by={"reference": pref}, parent={"reference": pref})
    ref = f"Procedure/{d['id']}"
    got = live.join(rana, ref, "wording")
    assert got["mode"] == "edit" and not got.get("why")        # drafting: the package lets its documents be edited
    live.leave(rana, ref, "wording")
    hub.update_record(rana, pref, {"status": "review"})
    assert hub.records.read("Procedure", d["id"])["status"] == "draft"   # its own state is not locked
    with pytest.raises(Invalid) as saved:
        hub.update_record(rana, ref, {"wording": "Sign in and out."})
    seen = live.join(rana, ref, "wording")
    assert seen["mode"] == "watch" and seen["why"] == str(saved.value) and "in review (locked)" in seen["why"]
    with pytest.raises(Denied):
        live.submit(rana, ref, "wording", "rana-1-dddd", seen["seq"], [len("Sign in."), " And out."])
    assert hub.records.read("Procedure", d["id"])["wording"] == "Sign in."
