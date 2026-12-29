"""``dms.make-package`` (dms 16): a document package made from a released template from any workflow's edge, with the template,
the place, the holder and the title as params. Each param is filled from the run's record as the engine fills any edge's params;
a failure is a note, never a failed workflow; a retry makes nothing twice. Every file is a few invented bytes."""
import pytest

from conftest import M, tree_org
from dmstree import decide, doc, folder, lib, proposal_template, read, ref, release, release_contents, revise_document, space, status, target


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def released(h) -> dict:
    t = proposal_template(h)
    release(h, t["template"])
    return t


RUNS = iter(range(1, 1000))


def make(h, record: dict, params: dict, who: str = "sam") -> dict:
    """What the action answers on the edge of a run (a new one each time) about ``record``: its params filled from the record, as
    the engine fills them. Only the run's id, record and starter are read."""
    run = {"id": f"run-{next(RUNS)}", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": ref(record), "started_by": who}
    filled = h.engine._render(params, {"run": {"record": ref(record)}, "record": h.records.read(record["resourceType"], record["id"])})
    return lib(h).act_make_package(h.engine, run, None, filled, h.engine.automation_actor(run))


@pytest.fixture
def work(dms):
    """A released template "Proposal pack", the space "Station documents" with the folder "Proposals", and a record to make a package for."""
    h = dms
    t = released(h)
    sp = space(h, "Station documents")
    folders = {"space": ref(sp), "Proposals": ref(folder(h, "sam", "Proposals", sp))}
    rec = doc(h, "sam", "Acme proposal", sp, keeper="rana")   # the record the edge is about: its keeper is Rana, its change summary takes the note
    return h, t, folders, rec


def titles(h) -> set:
    return {r["title"] for r in h.records.search("DocumentFolder", limit=None)}


PARAMS = {"template": "Proposal pack", "into": "Station documents/Proposals", "keeper": ["{{record.nobody}}", "{{record.keeper}}"],
          "title": "{{record.title}}", "note": "change_summary"}


def test_a_package_lands_in_the_named_folder_path_held_by_the_member_the_record_names_and_titled_as_it_is(work):
    h, t, folders, rec = work
    out = make(h, rec, PARAMS)
    assert out["made"] is True and not out["gaps"]
    pkg = read(h, out["package"])
    assert pkg["title"] == "Acme proposal" and pkg["keeper"] == "rana"                  # {{record.title}}; the first of the keepers who is a member
    assert target(pkg["made_from"]) == t["template"]                                    # the template, found by its title
    assert target(pkg["owned_by"]) == folders["Proposals"] and target(pkg["parent"]) == folders["Proposals"]   # the path's last folder
    assert read(h, ref(rec))["change_summary"] in ("", None)                            # nothing to say
    assert len(h.records.search("DocumentPackage", limit=None)) == 1
    assert h.records.read(*out["package"].split("/", 1)) is not None and len(h.owned_below(out["package"])) == 8


def test_a_place_may_be_a_key_a_space_by_name_or_a_reference_and_a_template_a_key_or_a_reference(work):
    h, t, folders, rec = work
    for n, (tpl, into) in enumerate([(h.key_of(t["template"]), h.key_of(folders["Proposals"])), (t["template"], folders["space"]),
                                     ("proposal PACK", "station documents")]):
        out = make(h, rec, {**PARAMS, "template": tpl, "into": into, "title": f"Package {n}"})
        assert out["made"] is True, out["summary"]
    where = {r["title"]: target(r["owned_by"]) for r in h.records.search("DocumentPackage", limit=None)}
    assert where == {"Package 0": folders["Proposals"], "Package 1": folders["space"], "Package 2": folders["space"]}


def test_a_folder_of_the_path_that_is_not_there_is_made_only_with_make_folders_else_the_note_says_why(work):
    h, _, folders, rec = work
    gone = {**PARAMS, "into": "Station documents/Proposals/2027"}
    out = make(h, rec, gone)
    assert out["made"] is False and out["package"] is None
    note = read(h, ref(rec))["change_summary"]
    assert note.startswith("No document package was made: there is no folder called “2027” in") and "make_folders" in note
    assert not h.records.search("DocumentPackage", limit=None) and "2027" not in titles(h)
    out = make(h, rec, {**gone, "into": "Station documents/Archive/2027", "make_folders": True})
    assert out["made"] is True and read(h, ref(rec))["change_summary"] == ""
    made = {r["title"]: r for r in h.records.search("DocumentFolder", limit=None)}
    assert {"Proposals", "Archive", "2027"} <= set(made)
    assert target(made["Archive"]["owned_by"]) == folders["space"] and not made["Archive"].get("parent")      # under the space
    assert target(made["2027"]["parent"]) == f"DocumentFolder/{made['Archive']['id']}"                        # under the one before it
    assert target(read(h, out["package"])["parent"]) == f"DocumentFolder/{made['2027']['id']}"
    out = make(h, rec, {**PARAMS, "into": "No such space/Proposals", "make_folders": True})   # a space is never made
    assert out["made"] is False and "no space called “No such space”" in read(h, ref(rec))["change_summary"]


def test_a_missing_or_unreleased_template_gives_the_note_and_makes_nothing_not_even_a_folder(work):
    h, t, _, rec = work
    out = make(h, rec, {**PARAMS, "template": "No such template", "into": "Station documents/New", "make_folders": True})
    assert out["made"] is False
    assert read(h, ref(rec))["change_summary"] == "No document package was made: there is no template called “No such template”."
    draft = h.create_record(M(h, "sam"), "Template", {"title": "Draft pack", "owned_by": {"reference": t["where"]}, "keeper": "sam"})
    out = make(h, rec, {**PARAMS, "template": ref(draft), "into": "Station documents/New", "make_folders": True})
    assert out["made"] is False and "no released revision" in read(h, ref(rec))["change_summary"]
    assert not h.records.search("DocumentPackage", limit=None)
    assert "New" not in titles(h)   # a folder is made only once the template is found


def test_a_package_is_made_from_the_revision_in_force_while_a_newer_one_is_a_draft_and_from_the_newer_once_released(work):
    h, t, folders, rec = work
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")                        # Revise: revision 2 begins
    revise_document(h, t["tech"], title="Technical volume, next revision")                  # a changed word in the draft
    first = make(h, rec, {**PARAMS, "title": "While revision 2 is a draft"})
    titles_of = lambda out: {r["title"] for r in map(lambda x: read(h, x), h.owned_below(out["package"]))}
    assert first["made"] is True
    assert "Technical volume" in titles_of(first) and "Technical volume, next revision" not in titles_of(first)
    assert read(h, first["package"])["made_from_revision"] == 1
    release_contents(h, t["template"])
    h.update_record(M(h, "sam"), t["template"], {"status": "review"})
    in_review = make(h, rec, {**PARAMS, "title": "While revision 2 is in review"})
    assert in_review["made"] is True and "Technical volume" in titles_of(in_review)
    assert "Technical volume, next revision" not in titles_of(in_review)
    assert read(h, in_review["package"])["made_from_revision"] == 1
    decide(h, t["template"], "approve")                                                    # revision 2 released
    second = make(h, rec, {**PARAMS, "title": "After revision 2 is released"})
    assert second["made"] is True
    assert "Technical volume, next revision" in titles_of(second) and "Technical volume" not in titles_of(second)
    assert read(h, second["package"])["made_from_revision"] == 2


def test_making_it_again_finds_the_package_and_a_package_of_the_same_title_made_by_another_run_is_found_not_made_twice(work):
    h, t, folders, rec = work
    first = make(h, rec, PARAMS)
    again = make(h, rec, PARAMS)                                  # another run, the same template, title and place
    assert again["made"] is True and again["package"] == first["package"] and again["gaps"] == []
    assert len(h.records.search("DocumentPackage", limit=None)) == 1
    other = make(h, rec, {**PARAMS, "title": "A second one"})
    assert other["package"] != first["package"] and len(h.records.search("DocumentPackage", limit=None)) == 2


def test_with_no_member_named_the_one_who_started_the_run_holds_it(work):
    h, _, _, rec = work
    out = make(h, rec, {**PARAMS, "keeper": ["{{record.nobody}}", "nobody-here"]}, who="sam")
    assert read(h, out["package"])["keeper"] == "sam"


def test_a_package_made_with_no_task_is_walked_from_the_day_it_is_sent_in_one_run_not_two(work):
    """Re-walk 3: a package that gives its keeper no task (``no_task``) had a run that began and ended as it was made (nothing was
    asked of anyone while it drafted), and sending it began another: "Release a document package, 2nd time". It has no run
    while it drafts, and the run that walks it begins at the send, and is its first."""
    h, t, folders, rec = work
    pkg = make(h, rec, {**PARAMS, "no_task": True})["package"]
    assert read(h, pkg)["no_task"] is True and status(h, pkg) == "drafting"
    assert not h.engine.runs(record=pkg, work=True)                                  # nothing began, so nothing ended at once
    h.update_record(M(h, "sam"), pkg, {"status": "review"})
    (walk,) = h.engine.runs(record=pkg, work=True)                                     # the one run
    assert walk["status"] == "running" and not (walk["ctx"].get("run") or {}).get("previous")
    assert status(h, pkg) == "review"
    h.update_record(M(h, "amara"), pkg, {"status": "withdrawn", "withdrawn_because": "Wrong month"})   # in review, a controller's to withdraw
    assert status(h, pkg) == "withdrawn"


def test_a_package_with_no_task_that_is_returned_is_walked_again_by_its_keeper(work):
    h, t, folders, rec = work
    pkg = make(h, rec, {**PARAMS, "no_task": True})["package"]
    h.update_record(M(h, "sam"), pkg, {"status": "review"})
    decide(h, pkg, "return", workflow="dms-package", note="Fix the dates")
    assert status(h, pkg) == "drafting" and read(h, pkg)["returned_because"] == "Fix the dates"
    runs = h.engine.runs(record=pkg, work=True)
    assert len(runs) == 2 and any(r["status"] == "running" for r in runs)
    live = next(r for r in runs if r["status"] == "running")
    assert any(i["step_id"] == "prepare" for i in h.db.items.find({"run_id": live["id"]}))   # a returned package asks its keeper again


def test_a_kind_that_is_not_a_kind_of_document_package_gives_the_note_and_makes_nothing_and_none_makes_a_document_package(work):
    h, _, _, rec = work
    out = make(h, rec, {**PARAMS, "kind": "Document"})
    assert out["made"] is False
    assert read(h, ref(rec))["change_summary"] == "No document package was made: Document is not a kind of document package, so no package is made as one."
    assert not h.records.search("DocumentPackage", limit=None)
    out = make(h, rec, {**PARAMS, "kind": "DocumentPackage"})
    assert out["made"] is True and out["package"].startswith("DocumentPackage/") and read(h, ref(rec))["change_summary"] == ""
