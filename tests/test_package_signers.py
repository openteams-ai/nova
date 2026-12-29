"""Who may release a governed package (dms templates): the two-person rule over everything below it. Whoever wrote or
changed any folder or document since the last release signature does not release it, however the writing came to be
(a folder made into a template is written by the workflow, for the person who started it, from what others wrote), and
only a signature that released the package, a gate's or a hand one that passed the same rule, starts the count again."""
import pytest

from conftest import M, item_for, tree_org
from dmstree import (decide, doc, folder, from_folder, link, office, proposal_template, read, ref, release, release_contents,
                     revise_document, space, status)
from nova.hub import Denied
from test_module_workflows import open_run

REL = "I release this template for use"


def controllers(h) -> None:
    """A second document controller, who wrote nothing."""
    h.set_roles(M(h, "rana"), "liam", sorted(set(M(h, "liam")["roles"]) | {"document-controller"}))


@pytest.fixture
def dms(hub):
    tree_org(hub)
    controllers(hub)
    return hub


def to_review(h, tpl: str, who: str = "sam") -> dict:
    h.update_record(M(h, who), tpl, {"status": "review"})
    return open_run(h, "dms-template", tpl)


def refused(h, run: dict, who: str) -> bool:
    try:
        h.engine.claim(M(h, who), item_for(h, run, "approve"))
    except Denied:
        return True
    return False


def test_a_template_made_from_a_folder_is_not_released_by_whoever_wrote_the_documents(dms):
    h = dms
    h.set_roles(M(h, "rana"), "amara", list(set(M(h, "amara")["roles"]) | {"document-author"}))
    src = folder(h, "amara", "Mine", space(h, "Work"))
    doc(h, "amara", "Written by Amara", src, ("A.docx", office("docx", "amara")))
    _run, got = from_folder(h, ref(src), "Made from a folder", who="rana")   # a person who wrote nothing starts it
    tpl = got["template"]
    run = to_review(h, tpl, "rana")
    assert "amara" in h.package_writers(tpl)             # the source's author is the writer of what was made
    assert refused(h, run, "amara")
    assert not refused(h, run, "liam")                   # another controller may


def test_whoever_starts_the_making_of_a_template_from_a_folder_does_not_release_it(dms):
    h = dms
    src = folder(h, "sam", "Sam's", space(h, "Work"))
    doc(h, "sam", "Written by Sam", src, ("A.docx", office("docx", "sam")))
    _run, got = from_folder(h, ref(src), "Made by Amara", who="amara")
    tpl = got["template"]
    assert "amara" in h.package_writers(tpl) and "amara" in h.revision_authors(tpl)   # the run was hers
    building = item_for(h, open_run(h, "dms-template", tpl), "revise")
    h.engine.take_over(M(h, "rana"), building, "Rana sends it for review", to="rana")   # it was Amara's to build
    run = to_review(h, tpl, "rana")
    assert refused(h, run, "amara")
    assert not refused(h, run, "liam")


def test_a_hand_signature_by_a_writer_is_refused_and_does_not_restart_the_count(dms):
    h = dms
    t = proposal_template(h)
    release(h, t["template"])
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")
    revise_document(h, t["tech"], "amara", title="Technical volume, by Amara")
    run = to_review(h, t["template"])
    assert refused(h, run, "amara")
    with pytest.raises(Denied):                              # she wrote below it: her hand signature is refused too
        h.sign_record(M(h, "amara"), t["template"], REL)
    assert refused(h, run, "amara")
    assert not refused(h, run, "liam")


def test_a_hand_signature_by_a_non_writer_restarts_the_count(dms):
    h = dms
    t = proposal_template(h)
    release(h, t["template"])
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")
    revise_document(h, t["tech"], "amara", title="Technical volume, by Amara")
    run = to_review(h, t["template"])
    h.sign_record(M(h, "liam"), t["template"], REL)
    assert "amara" not in h.package_writers(t["template"], since=h._released_at(t["template"], REL))


def test_a_gate_release_restarts_the_count_for_the_next_revision(dms):
    h = dms
    t = proposal_template(h)
    h.create_record(M(h, "rana"), "Document", {"title": "Revision 1, by Rana", "owned_by": link(t["vol2"]),
                                               "parent": link(t["vol2"])})
    release(h, t["template"])                                # amara releases revision 1
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")
    revise_document(h, t["tech"], title="Revision 2, by Sam")
    release_contents(h, t["template"])                       # by amara: approving a document is not writing it
    run = to_review(h, t["template"])
    assert refused(h, run, "sam") and h.not_by_refusal(["record.editors"], M(h, "sam"), t["template"])
    assert h.not_by_refusal(["record.editors"], M(h, "amara"), t["template"]) is None   # released 1, wrote nothing since
    assert not refused(h, run, "rana")                       # she wrote only in revision 1
    h.engine.decide(M(h, "rana"), item_for(h, run, "approve"), "approve")
    assert status(h, t["template"]) == "released" and read(h, t["template"])["revision"] == 2


def test_a_document_moved_out_of_a_package_still_counts_its_writer_until_the_next_release(dms):
    h = dms
    t = proposal_template(h)
    release(h, t["template"])
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")
    elsewhere = folder(h, "sam", "Elsewhere", t["where"])   # a document stays in the space it is kept in
    # amara moves a document out of the template (she may write documents): that is a change of what it holds
    h.set_roles(M(h, "rana"), "amara", list(set(M(h, "amara")["roles"]) | {"document-author"}))
    revise_document(h, t["notes"], "amara", owned_by=link(elsewhere), parent=link(elsewhere))
    assert t["notes"] not in h.package_contents(t["template"])
    run = to_review(h, t["template"])
    assert "amara" in h.package_writers(t["template"], since=h._released_at(t["template"], REL))
    assert refused(h, run, "amara")
    assert not refused(h, run, "liam")
