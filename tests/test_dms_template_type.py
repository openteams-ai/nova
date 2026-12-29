"""A template in document control (dms 15): a folder of documents and subfolders drafted, reviewed, released and used as one.
It revises in place like a controlled document (dms-document): Revise takes a released template back to draft on the same
record, the next revision is numbered when it is released, and while it is revised people keep using its last released
revision, read back as it was released. A document controller who wrote none of it releases it, with one signature over
everything below. Everything here is invented; the files are built in code."""
import pytest

from conftest import M, item_for, tree_org
from dmstree import (NOVA, decide, doc, folder, link, office, proposal_template, read, ref, release, release_contents, release_document, space,
                     status, template)
from nova.hub import Denied, Invalid
from test_dms_field_definitions import goal, name, refresh, reword, template_of
from test_dms_templates import sdt
from test_module_workflows import open_run, runs


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def sig_of(h, tref):
    return next(s for s in h._signatures_of(tref, read(h, tref)) if s["meaning"] == "I release this template for use")


def test_a_template_is_a_folder_with_a_package_and_revises_in_place_like_a_document(dms):
    rt = dms.record_type("Template")
    assert dms.is_a("Template", "Folder") and rt.key == "TPL" and rt.data_class == "documents"
    assert rt.package["contents"] == ["DocumentFolder", "Document"]
    assert rt.package["hold"] == {"draft": "editable", "review": "locked", "retiring": "locked", "released": "frozen",
                                  "withdrawn": "frozen"}
    assert rt.package["sign_before"] == ["released"] and rt.lifecycle["in_use"] == "released"
    assert rt.field("revision")["by"] == "workflow" and rt.workflow["id"] == "dms-template"
    assert dms.record_type("DocumentPackage").package["hold"]["released"] == "let_go"
    assert "issued" not in dms.record_type("DocumentPackage").package["hold"]


def test_a_template_is_released_by_a_controller_who_wrote_none_of_it(dms):
    h = dms
    t = proposal_template(h, "sam")
    h.create_record(M(h, "rana"), "Document", {"title": "Added by Rana", "owned_by": link(t["vol2"]), "parent": link(t["vol2"])})
    release_contents(h, t["template"])
    h.update_record(M(h, "sam"), t["template"], {"status": "review"})
    run = open_run(h, "dms-template", t["template"])
    item = item_for(h, run, "approve")
    with pytest.raises(Denied, match="whoever wrote or changed"):   # she wrote something below it
        h.engine.claim(M(h, "rana"), item)
    with pytest.raises(Denied):                                     # sam is no controller
        h.engine.claim(M(h, "sam"), item)
    h.engine.claim(M(h, "amara"), item)
    h.engine.decide(M(h, "amara"), item, "approve")
    rec = read(h, t["template"])
    assert rec["status"] == "released" and rec["revision"] == 1 and rec["effective"]
    sig = sig_of(h, t["template"])
    assert sig["valid"] and sig["current"] and sig["by"] == "amara"   # the gate went through the signing run's tolerance
    assert set(sig["manifest"]) >= {t["vol1"], t["deep"], t["cover"], t["tech"], t["annex"], t["cost"], t["notes"]}
    assert all(m["version"] and m["digest"] for m in sig["manifest"].values())


def test_what_it_holds_is_locked_in_review_and_frozen_once_released_in_words(dms):
    h = dms
    t = proposal_template(h)
    release_contents(h, t["template"])
    h.update_record(M(h, "sam"), t["template"], {"status": "review"})
    with pytest.raises(Invalid, match="is in review .locked.*not changed"):
        h.update_record(M(h, "sam"), t["vol1"], {"title": "Volume A"})
    with pytest.raises(Denied, match="which is in review: that package's own workflow moves it, not a person"):   # nor is a document in it revised now
        h.update_record(M(h, "sam"), t["cover"], {"status": "draft", "revision_reason": "A new title"})
    decide(h, t["template"], "approve")
    with pytest.raises(Invalid, match="is released .frozen.*not changed"):
        h.update_record(M(h, "sam"), t["vol1"], {"title": "Volume A"})
    with pytest.raises(Denied, match="which is released: that package's own workflow moves it, not a person"):
        h.update_record(M(h, "sam"), t["cover"], {"status": "draft", "revision_reason": "A new title"})
    with pytest.raises(Invalid, match="not added"):
        doc(h, "sam", "Late", t["vol1"])
    # each was released by itself, and its own work waits while the template governs it
    assert status(h, t["cover"]) == "released"
    assert not runs(h, "dms-document", t["cover"], "running")


def test_revise_takes_it_back_to_draft_on_the_same_record_and_the_next_revision_is_numbered_at_release(dms):
    h = dms
    t = proposal_template(h)
    release(h, t["template"])
    first = h.record_version(t["template"])
    first_run = open_run(h, "dms-template", t["template"])
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")   # Revise
    rec = read(h, t["template"])
    assert rec["status"] == "draft" and rec["revision"] == 1           # the record is the same; 1 is still the one in use
    assert h.engine.run(first_run["id"])["status"] == "completed"      # a revision is a run
    nxt = open_run(h, "dms-template", t["template"])
    assert nxt["ctx"]["run"]["previous"] == first_run["id"]
    h.update_record(M(h, "sam"), t["tech"], {"status": "draft", "revision_reason": "A new title"})   # open again: a document is revised by itself
    h.update_record(M(h, "sam"), t["tech"], {"title": "Technical volume, revised"})
    release(h, t["template"])
    assert read(h, t["template"])["revision"] == 2 and h.record_version(t["template"]) > first
    sig = sig_of(h, t["template"])
    assert sig["current"] and sig["manifest"][t["tech"]]["version"] == h.record_version(t["tech"])


def test_a_released_template_is_not_changed_by_a_controller_who_wrote_the_revision(dms):
    h = dms
    t = proposal_template(h)
    release(h, t["template"])
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")
    h.update_record(M(h, "amara"), t["tech"], {"status": "draft", "revision_reason": "A new title"})
    h.update_record(M(h, "amara"), t["tech"], {"title": "Technical volume, by Amara"})   # the controller writes the revision
    release_document(h, t["tech"], "rana")
    h.update_record(M(h, "sam"), t["template"], {"status": "review"})
    run = open_run(h, "dms-template", t["template"])
    with pytest.raises(Denied, match="whoever wrote or changed"):
        h.engine.claim(M(h, "amara"), item_for(h, run, "approve"))
    decide(h, t["template"], "approve", "rana")
    assert read(h, t["template"])["revision"] == 2


def test_returned_with_a_reason_it_goes_back_to_draft_and_the_next_pass_is_reviewed_again(dms):
    h = dms
    t = proposal_template(h)
    h.update_record(M(h, "sam"), t["template"], {"status": "review"})
    decide(h, t["template"], "return", note="The cost volume needs its guidance")
    rec = read(h, t["template"])
    assert rec["status"] == "draft" and rec["returned_because"] == "The cost volume needs its guidance"
    assert not rec.get("revision")                                    # never released: no revision yet
    h.update_record(M(h, "sam"), t["cost"], {"title": "Cost volume with guidance"})   # editable again
    release(h, t["template"])
    rec = read(h, t["template"])
    assert rec["revision"] == 1 and rec["returned_because"] == ""


def test_an_empty_template_is_not_sent_for_review(dms):
    h = dms
    t = template(h, "sam", "Nothing yet", space(h))
    with pytest.raises(Invalid, match="holds nothing yet"):
        h.update_record(M(h, "sam"), ref(t), {"status": "review"})
    doc(h, "sam", "A page", t)
    h.update_record(M(h, "sam"), ref(t), {"status": "review"})


def test_withdrawing_it_needs_a_reason_and_a_controller_and_keeping_it_leaves_the_release_current(dms):
    h = dms
    t = proposal_template(h)
    release(h, t["template"])
    with pytest.raises(Invalid):   # a reason is asked
        h.update_record(M(h, "sam"), t["template"], {"status": "retiring"})
    h.update_record(M(h, "sam"), t["template"], {"status": "retiring", "withdrawn_because": "Replaced by a new form"})
    assert status(h, t["template"]) == "retiring"
    with pytest.raises(Invalid, match="not changed"):   # locked while it is decided
        h.update_record(M(h, "sam"), t["vol1"], {"title": "Volume A"})
    decide(h, t["template"], "keep", step="retire")   # kept: back in force, signature still current
    assert status(h, t["template"]) == "released" and read(h, t["template"])["withdrawn_because"] == ""
    assert sig_of(h, t["template"])["current"]
    h.update_record(M(h, "sam"), t["template"], {"status": "retiring", "withdrawn_because": "Replaced again"})
    decide(h, t["template"], "withdraw", step="retire")
    assert status(h, t["template"]) == "withdrawn"
    with pytest.raises(Invalid, match="is withdrawn .frozen."):
        h.update_record(M(h, "sam"), t["vol1"], {"title": "Volume A"})


def said(exc) -> str:
    """What a refusal says: its message and each problem."""
    return " ".join([str(exc.value), *getattr(exc.value, "problems", [])])


def test_a_package_is_never_made_below_a_template_or_a_package_and_a_folder_with_one_is_not_moved_in(dms):
    h = dms
    t = proposal_template(h)
    with pytest.raises(Invalid) as e:
        template(h, "sam", "Inside", t["vol1"])
    assert "never another template or document package" in said(e)
    with pytest.raises(Invalid) as e:
        h.create_record(M(h, "sam"), "DocumentPackage", {"title": "Inside", "owned_by": link(t["vol1"]), "parent": link(t["vol1"])})
    assert "never another template or document package" in said(e)
    plain = folder(h, "sam", "Plain", t["where"])   # a folder stays in the space of the template it joins
    inner = template(h, "sam", "Held in a plain folder", plain)
    with pytest.raises(Invalid) as e:
        h.update_record(M(h, "sam"), ref(plain), {"owned_by": link(t["vol1"]), "parent": link(t["vol1"])})
    assert "holds TPL-" in said(e) and "never another package" in said(e)
    assert read(h, ref(inner))["owned_by"]


def test_a_folder_whose_document_has_its_own_work_open_is_moved_into_a_template_and_the_work_goes_on(dms):
    h = dms
    t = proposal_template(h)
    outside = folder(h, "sam", "Outside", t["where"])
    d = doc(h, "sam", "Has its own work", outside)
    (run,) = runs(h, "dms-document", ref(d), "running")
    h.update_record(M(h, "sam"), ref(outside), {"owned_by": link(t["vol1"]), "parent": link(t["vol1"])})
    assert h.package_of(read(h, ref(d))).ref == t["template"]
    assert [r["id"] for r in runs(h, "dms-document", ref(d), "running")] == [run["id"]]


def test_a_document_or_folder_may_be_kept_in_a_template_and_a_package(dms):
    h = dms
    t = proposal_template(h)
    assert h.owner_chain(read(h, t["annex"]))[-1].startswith("Space/")
    assert h.package_of(read(h, t["annex"])).ref == t["template"]
    assert h.record_type("Document").owner["target"] == ["Space", "DocumentFolder", "Template", "DocumentPackage"]


def test_the_page_says_what_a_record_is_part_of_in_the_words_of_its_package(dms):
    h = dms
    t = proposal_template(h)
    key = h.key_of(t["template"])
    me = M(h, "sam")
    words = lambda r: h.package_words(me, r, read(h, r), h.record_type(r.split("/")[0]))   # noqa: E731
    assert words(t["cover"]).startswith(f"Part of {key}, draft (editable)")
    release(h, t["template"])
    assert words(t["cover"]) == f"Part of {key}, released, revision 1. Kept as it was when {key} was released: nothing in it changes"
    assert "copy" not in words(t["cover"]).lower()
    assert words(t["template"]) is None   # its signature covers what it holds: nothing to say


def test_send_for_review_warns_of_the_field_list_with_the_list_and_still_moves(dms):
    h = dms
    tref, docs = template_of(h, Cover=[goal(), name()], Plan=[name(4)])
    step = h.workflow("dms-template")[0].step("revise")
    warned = lambda: h.engine.warnings(M(h, "sam"), open_run(h, "dms-template", tref), step)   # noqa: E731
    assert step.warn == "dms-template-undefined" and step.moves == ["review", "retiring"]
    said = warned()                                  # no list yet: both fields lack a definition
    assert "2 fields; 2 without a definition, 0 unused, 0 conflicts" in said[0] and "sending it for review goes on either way" in said[0]
    n = lambda t: f"{h.key_of(docs[t])} {t}"   # noqa: E731
    assert said[1:] == [f"intro__goal has no definition (in {n('Cover')}).", f"intro__name has no definition (in {n('Cover')}, {n('Plan')})."]
    refresh(h, tref)                                 # every field has a row that says what goes in it
    assert warned() == []
    reword(h, docs["Plan"], name(4), sdt(5, "plan__extra", "Extra", "text", "More"))
    reword(h, docs["Cover"], name())                 # the goal is no document's any more; the extra is new
    said = warned()
    assert "1 without a definition, 1 unused" in said[0]
    assert "plan__extra has no definition" in said[1] and "intro__goal is in the field list, but no document holds it." in said[2]
    h.update_record(M(h, "sam"), tref, {"status": "review"})   # it warned and did not refuse
    assert status(h, tref) == "review"


def test_the_send_dialog_on_the_template_s_page_shows_the_field_list_s_warning(dms):
    """A template is sent for review from its own page, whose dialog is the record's move and not the step's form: it says what the
    step warns of too, above the form. Undo: leave the step's warning out of ``_move_page`` and nobody who sends it there sees it."""
    from nova.web.server import App
    from test_web import token
    h = dms
    tref, docs = template_of(h, Cover=[goal(), name()])
    app, sam = App(h, dev=False), {"authorization": f"Bearer {token(h, 'sam')}"}

    def dialog(to="review"):
        code, _, body = app.handle("GET", f"/records/{tref}/move?to={to}", sam, b"")[:3]
        assert code == 200
        return body.decode()
    page = dialog()
    said = page.split("step-warning", 1)[1].split("</div>", 1)[0]
    assert "2 fields; 2 without a definition" in said and f"intro__goal has no definition (in {h.key_of(docs['Cover'])} Cover)." in said
    assert page.index("step-warning") < page.index("Send for review</button>")   # read before it is sent
    refresh(h, tref)
    assert "step-warning" not in dialog()   # nothing to say: nothing is shown
