"""Document control with every state of a document called something else (#768): the Document type, its workflow and what is
defined about documents are renamed in a copy of the modules, and the document tests themselves run on it, their state names
renamed the same way. The module's code is the shipped one: it goes by marks."""
import re
import shutil
import sys
import types
from pathlib import Path

import pytest

from conftest import M, snapshot_onto
from nova import pack as packmod
from nova.hub import Invalid

HERE = Path(__file__).parent
NAMES = {"draft": "writing", "review": "checking", "released": "live", "retiring": "leaving", "superseded": "replaced",
         "discarded": "dropped", "withdrawn": "called-off"}
QUOTED = re.compile(r"""(["'])(%s)\1""" % "|".join(NAMES))
ABOUT_DOCUMENTS = ("types/Document.json", "workflows/dms-document.json", "workflows/dms-document-fill.json",
                   "workflows/dms-periodic-review.json", "workflows/dms-needed-after-all.json", "workflows/dms-leave-blank.json",
                   "workflows/dms-template-fill.json", "views/dms-documents.json",
                   "types/TrainingRecord.json", "workflows/dms-training.json", "workflows/dms-training-due.json",
                   "workflows/dms-training-ask.json", "types/DocumentPackage.json", "workflows/dms-package.json")


def renamed(text: str) -> str:
    return QUOTED.sub(lambda m: m[1] + NAMES[m[2]] + m[1], text)


def _load(monkeypatch, name: str, path: Path):
    """The file at ``path`` run as module ``name``, its state names renamed."""
    mod = types.ModuleType(name)
    mod.__file__ = str(path)
    monkeypatch.setitem(sys.modules, name, mod)
    exec(compile(renamed(path.read_text()), str(path), "exec"), mod.__dict__)  # noqa: S102 - our own test files
    return mod


@pytest.fixture
def dms(hub, monkeypatch, tmp_path):
    """``tree_org`` with the documents' states renamed."""
    d = tmp_path / "modules"
    shutil.copytree(packmod.MODULES_DIR, d, ignore=shutil.ignore_patterns("__pycache__"))
    for f in ABOUT_DOCUMENTS:
        (d / "dms" / f).write_text(renamed((d / "dms" / f).read_text()))
    monkeypatch.setattr(packmod, "MODULES_DIR", d)
    import notes
    monkeypatch.setattr(notes, "dms_data", _load(monkeypatch, "builders.dms", HERE / "builders" / "dms.py"))
    from builders import org
    snapshot_onto(hub, "dms-org-renamed", org.build_dms, modules=["dms"])
    hub.set_roles(M(hub, "rana"), "sam", ["document-author", "agent-sponsor"])
    return hub


def _as_control_has_it(h):
    """``test_dms_control``'s own additions to the organization."""
    h.set_roles(M(h, "rana"), "liam", [*M(h, "liam")["roles"], "document-author", "document-controller"])
    h.set_roles(M(h, "rana"), "noor", [*M(h, "noor")["roles"], "document-author"])


SAME = {
    "test_dms_revision": (
        "test_revising_a_released_document_clears_the_draft_s_dates_and_its_release_sets_them_again",
        "test_a_document_being_revised_is_counted_as_released_in_the_documents_view",
        "test_the_released_card_of_a_document_being_revised_shows_the_revision_in_force_not_the_draft_s_number",
    ),
    "test_dms_control": (
        "test_the_keeper_may_approve_a_revision_someone_else_wrote_and_one_who_wrote_or_sent_it_may_not",
        "test_a_long_lived_run_does_not_make_its_starter_an_author_of_a_revision_another_person_opened",
        "test_whoever_sent_a_document_for_review_does_not_approve_it_and_the_refusal_says_so",
        "test_whoever_opened_a_revision_does_not_approve_it_and_a_controller_does",
        "test_a_return_needs_its_reason_stays_unsigned_and_tells_its_author",
        "test_revise_is_for_the_keeper_or_a_controller_asks_what_changes_and_why_and_the_reviewer_reads_it",
        "test_a_revision_a_periodic_review_asked_for_is_opened_by_its_workflow_with_its_reason",
        "test_whoever_proposed_superseding_a_document_does_not_decide_it_and_the_refusal_says_so",
        "test_a_superseded_document_says_when_and_by_what_its_badge_is_muted_and_it_has_no_review_date",
        "test_making_a_template_from_a_folder_leaves_out_a_superseded_document",
    ),
}


def test_the_states_are_renamed(dms):
    assert dms.record_type("Document").marked("in_force") == ("live",)
    assert not set(NAMES) & set(dms.record_type("Document").states())


def test_a_document_in_review_is_locked_under_its_new_name(dms):
    from dmstree import doc, pdf, ref, space
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), ("Sharps.pdf", pdf("sharps")), keeper="sam"))
    h.update_record(M(h, "sam"), d, {"status": "checking"})
    with pytest.raises(Invalid, match="is not edited"):
        h.update_record(M(h, "sam"), d, {"title": "Other"})


@pytest.mark.parametrize("name", [(f, t) for f, ts in SAME.items() for t in ts], ids=lambda n: n[1])
def test_the_document_tests_pass_with_every_state_renamed(dms, monkeypatch, name):
    file, test = name
    monkeypatch.setitem(sys.modules, "dmstree", _load(monkeypatch, "dmstree", HERE / "dmstree.py"))
    mod = _load(monkeypatch, f"renamed_{file}", HERE / f"{file}.py")
    if file == "test_dms_control":
        _as_control_has_it(dms)
    getattr(mod, test)(dms)


def _renamed_tests(monkeypatch, file):
    """The helpers of ``file``, over the renamed organization."""
    monkeypatch.setitem(sys.modules, "dmstree", _load(monkeypatch, "dmstree", HERE / "dmstree.py"))
    return _load(monkeypatch, f"renamed_{file}", HERE / f"{file}.py")


def test_readers_are_asked_and_an_untaken_reading_is_withdrawn_under_new_names(dms, monkeypatch):
    t = _renamed_tests(monkeypatch, "test_dms_training")
    h = dms
    ref = t._in_force(h, "Autoclave", ["noor"])   # asked on the approval's way, before the document is in force
    (first,) = t._trainings(h, ref)["noor"]
    h.update_record(M(h, "rana"), ref, {"status": "writing", "revision_reason": "Revised"})
    t._approve(h, ref)
    old = h.records.read(*first["ref"].split("/", 1))
    assert old["status"] == "called-off" and "revision 2" in old["withdrawn_because"]
    assert [x["revision"] for x in t._trainings(h, ref)["noor"]] == [1, 2]


def test_a_package_is_withdrawn_for_a_caller_under_new_names(dms, monkeypatch):
    t = _renamed_tests(monkeypatch, "test_dms_packages")
    h = dms
    act = h.pack.actions["dms.withdraw-package"]
    caller = t.open_run(h, "dms-document", t.ref(t.doc(h, "sam", "Elsewhere", t.space(h, "Plain"), ("Else.pdf", t.pdf("else")))))
    actor = h.engine.automation_actor(caller)
    p = t.a_package(h)
    t.send(h, p)
    ask = {"package": p["package"], "reason": "Not needed"}
    out = act(h.engine, caller, None, ask, actor)
    assert out["withdrawn"] and h.records.read(*p["package"].split("/", 1))["status"] == "called-off"
    assert act(h.engine, caller, None, ask, actor)["summary"].endswith("was already withdrawn.")
