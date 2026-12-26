"""SBIR templates by agency and phase: accepting a batch makes each topic's submission from the released template for its agency and
phase (``SbirTemplate``), else the one of the agency it is part of. There is no general fallback: with none, the submission waits in Template missing.

The overlay is the one ``test_openteams_sbir`` builds. The batch's two stand-in topics (DEMO-C01-01, DEMO-N02-01) are given the agency,
branch and phase each test wants (their rows in the batch, before the lead assigns them)."""
import pytest

from nova import schema
from nova.hub import Denied, Invalid
from test_openteams_sbir import (  # noqa: F401  (the fixtures and helpers shared with the batch tests)
    accept, assign_topics, decide, firm, kept, read, refused, run_of, released_submission_template, space_page, stop, submissions,
)
from test_openteams_sbir_submission import SMES

A, B = "DEMO-C01-01", "DEMO-N02-01"
GENERAL = "SBIR submission template"


def agency(h, name, code="", part_of=None):
    data = {"name": name, "identifier": code, **({"part_of": {"reference": part_of}} if part_of else {})}
    return f"Agency/{h.create_record(h.member('priya'), 'Agency', data)['id']}"


def agency_template(h, where, phase, title, released=True):
    """An SbirTemplate for ``where`` (an Agency ref) and ``phase`` with one document, released by Ethan (who wrote none of it) when ``released``."""
    from dmstree import doc, release
    from test_openteams_sbir import _VOLUME
    space = f"DocumentSpace/{space_page(h)['id']}"
    t = h.create_record(h.member("priya"), "SbirTemplate", {"title": title, "owned_by": {"reference": space}, "keeper": "priya",
                                                              "agency": {"reference": where}, "phase": phase})
    ref = f"SbirTemplate/{t['id']}"
    doc(h, "priya", "Technical volume", ref, file=_VOLUME)
    if released:
        release(h, ref, who="priya", controller="ethan")
    return ref


def topics(h, ref, **rows):
    """The batch's rows given the fields in ``rows`` ({topic number: {field: words}})."""
    batch = read(h, ref)
    new = [{**r, **rows.get(r["topic_number"], {})} for r in batch["topics"]]
    h.update_record(h.member("priya"), ref, {"topics": new}, run_id=run_of(h, ref, "openteams-sbir-batch")["id"])   # as the workflow writes them


def batch_of(h, rows):
    ref = kept(h)
    topics(h, ref, **rows)
    assign_topics(h, ref, {n: SMES[n] for n in rows})
    return ref


def made(h):
    """``{topic number: the template its submission was made from}``."""
    return {p["topic_number"]: schema.ref_of(p["made_from"]) if p.get("made_from") else None for p in submissions(h)}


def accept_refused(h, ref):
    said = " ".join(refused(lambda: decide(h, "priya", ref, "openteams-sbir-batch", "assign", "accept")))   # not ``accept``: it makes a general template when there is none
    assert not submissions(h) and read(h, ref)["status"] != "released" and stop(h, ref) == "under-review"
    return said


@pytest.fixture
def navy(firm):
    h = firm
    for name, code in (("Department of Energy", "DOE"), ("National Science Foundation", "NSF"),    # the stand-in's agencies: the batch is made of their topics
                       ("National Aeronautics and Space Administration", "NASA")):
        agency(h, name, code)
    dod = agency(h, "Department of Defense", "DOD")
    return h, dod, agency(h, "Department of the Navy", "NAVY", part_of=dod)


def test_a_navy_topic_gets_the_navy_template_for_its_phase_and_no_other(navy):
    h, dod, nav = navy
    one, two = agency_template(h, nav, "I", "Navy Phase I"), agency_template(h, nav, "II", "Navy Phase II")
    agency_template(h, dod, "I", "DoD Phase I")
    released_submission_template(h)
    ref = batch_of(h, {A: {"agency": "Department of Defense", "branch": "Department of the Navy", "phase": "Phase I"},
                       B: {"agency": "Department of Defense", "branch": "NAVY", "phase": "PHASE II"}})
    accept(h, ref)
    assert made(h) == {A: one, B: two}
    sub = next(p for p in submissions(h) if p["topic_number"] == A)
    assert schema.ref_of(sub["agency_record"]) == nav and schema.ref_of(sub["made_from"]) == one


def test_another_dod_branch_gets_dods_template_for_the_phase_and_a_phase_ii_topic_never_gets_the_phase_i_one_or_the_general_one(navy):
    h, dod, nav = navy
    agency_template(h, nav, "I", "Navy Phase I")
    mine = agency_template(h, dod, "I", "DoD Phase I")
    general = released_submission_template(h)
    ref = batch_of(h, {A: {"agency": "Department of Defense", "branch": "Army", "phase": "Phase I"},
                       B: {"agency": "Department of Defense", "branch": "Navy", "phase": "Phase II"}})
    accept(h, ref)
    assert made(h) == {A: mine, B: None}      # Navy has only a Phase I template, and neither has DoD a Phase II one: the general one is not used
    assert general


def test_a_topic_with_no_phase_is_a_phase_i_one_and_an_unkept_agency_gets_no_template(navy):
    h, dod, nav = navy
    one = agency_template(h, nav, "I", "Navy Phase I")
    general = released_submission_template(h)
    ref = batch_of(h, {A: {"agency": "Department of the Navy", "branch": "", "phase": ""},
                       B: {"agency": "National Aeronautics and Space Administration", "branch": "Orbital", "phase": "Phase I"}})
    accept(h, ref)
    assert made(h) == {A: one, B: None} and general


def test_a_document_author_refreshes_an_sbir_template_s_field_list_and_its_send_for_review_warns(navy):
    """The kind the overlay's templates are (``SbirTemplate``) has what a ``Template`` has: Refresh the field list, for who may start it
    (document-author), and the warning on Send for review. Undo: give the Start in ``pack.json`` to another group, or let the
    workflow run on a ``Template`` alone, and this fails."""
    h, dod, nav = navy
    from dmstree import doc
    from test_dms_field_definitions import goal, word
    ref = agency_template(h, nav, "I", "Navy draft", released=False)
    doc(h, "priya", "Statement of work", ref, ("Statement of work.dotx", word(goal())))
    step = h.workflow("dms-template")[0].step("revise")
    run = lambda: h.db.runs.find_one({"workflow_id": "dms-template", "record": ref, "status": "running"})   # noqa: E731
    warned = lambda: h.engine.warnings(h.member("priya"), run(), step)   # noqa: E731
    assert "1 field; 1 without a definition" in warned()[0]
    assert "document-author" not in h.member("daniel")["roles"]
    with pytest.raises(Denied):
        h.engine.start(h.member("daniel"), "dms-template-definitions", record=ref)
    assert not read(h, ref).get("field_definitions")
    assert {"document-author", "document-controller"} & set(h.member("chloe")["roles"]) == {"document-author"}
    h.engine.start(h.member("chloe"), "dms-template-definitions", record=ref)
    assert read(h, ref)["field_definitions"]["name"].endswith(".xlsx") and warned() == []


def test_a_draft_or_withdrawn_template_is_never_used(navy):
    h, dod, nav = navy
    draft = agency_template(h, nav, "I", "Navy draft", released=False)
    gone = agency_template(h, dod, "I", "DoD withdrawn")
    h.update_record(h.member("priya"), gone, {"status": "retiring", "withdrawn_because": "Replaced."})
    from dmstree import decide
    decide(h, gone, "withdraw", "ethan", workflow="dms-template", step="retire")
    assert read(h, gone)["status"] == "withdrawn" and read(h, draft)["status"] == "draft"
    general = released_submission_template(h)
    ref = batch_of(h, {A: {"agency": "Department of Defense", "branch": "Navy", "phase": "Phase I"}})
    accept(h, ref)
    assert made(h) == {A: None} and general


def test_with_no_template_at_all_the_accept_is_not_refused_and_the_submissions_wait_in_template_missing(navy):
    h, dod, nav = navy
    agency_template(h, nav, "I", "Navy draft", released=False)
    ref = batch_of(h, {A: {"agency": "Department of Defense", "branch": "Navy", "phase": "Phase II"}, B: {"phase": "Phase I"}})
    decide(h, "priya", ref, "openteams-sbir-batch", "assign", "accept")
    assert len(submissions(h)) == 2 and read(h, ref)["status"] == "released" and made(h) == {A: None, B: None}
    from test_openteams_sbir_submission import comments_on
    mine = next(p for p in submissions(h) if p["topic_number"] == A)
    said = " ".join(str(c) for c in comments_on(h, f"SbirPackage/{mine['id']}"))
    assert "No released Phase II template for Department of the Navy." in said


def test_two_released_templates_for_one_agency_and_phase_are_refused_naming_both(navy):
    h, dod, nav = navy
    released_submission_template(h)
    agency_template(h, nav, "I", "Navy one")
    agency_template(h, nav, "I", "Navy two")
    agency_template(h, nav, "II", "Navy Phase II")      # one for each phase of an agency is fine
    ref = batch_of(h, {A: {"agency": "Department of Defense", "branch": "Navy", "phase": "Phase I"}, B: {"agency": "Department of Defense", "branch": "Navy", "phase": "Phase II"}})
    said = accept_refused(h, ref)
    assert "Navy one" in said and "Navy two" in said and "Phase I of Department of the Navy" in said, said


def test_one_topic_without_a_template_holds_back_no_other_submission(navy):
    h, dod, nav = navy
    one = agency_template(h, nav, "I", "Navy Phase I")                  # none for NASA
    ref = batch_of(h, {A: {"agency": "Department of Defense", "branch": "Navy", "phase": "Phase I"},
                       B: {"agency": "National Aeronautics and Space Administration", "branch": "", "phase": "Phase I"}})
    decide(h, "priya", ref, "openteams-sbir-batch", "assign", "accept")
    assert made(h) == {A: one, B: None}


def test_an_agency_that_is_part_of_another_is_not_asked_for_topics(firm):
    h = firm
    cf = h._lib.config
    before = cf.followed(h, ["DOE"])
    dod = agency(h, "Department of Defense", "DOD")
    asked = cf.followed(h, ["DOE"])
    assert "DOD" in asked and asked == sorted({*before, "DOD"}, key=str.casefold) or "DOD" in asked
    agency(h, "Department of the Navy", "NAVY", part_of=dod)
    assert cf.followed(h, ["DOE"]) == asked and "NAVY" not in cf.followed(h, ["DOE"])


def test_a_topic_is_matched_to_its_branch_first_then_its_agency(navy):
    h, dod, nav = navy
    find = h._lib.assign.find_agency
    assert find(h, "Department of Defense", "Department of the Navy") == nav and find(h, "Department of Defense", "navy") == nav
    assert find(h, "Department of Defense", "Army") == dod and find(h, "DOD") == dod and find(h, "Nobody", "Nowhere") is None


def test_the_phase_is_read_from_how_a_topic_names_it(firm):
    phase = firm._lib.assign.phase_of
    assert [phase(x) for x in ("Phase I", "I", "1", "PHASE I", "", None, "Phase II", "phase 2", "II", "Phase III", "3")] == \
        ["I", "I", "I", "I", "I", "I", "II", "II", "II", "III", "III"]


def test_an_sbir_template_must_name_an_agency_and_a_phase(navy):
    h, dod, nav = navy
    space = {"reference": f"DocumentSpace/{space_page(h)['id']}"}
    with pytest.raises(Invalid):
        h.create_record(h.member("priya"), "SbirTemplate", {"title": "No agency", "owned_by": space, "phase": "I"})
    with pytest.raises(Invalid):
        h.create_record(h.member("priya"), "SbirTemplate", {"title": "No phase", "owned_by": space, "agency": {"reference": nav}})
