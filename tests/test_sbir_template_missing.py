"""A submission is made with no documents and finds the released template of its agency and phase (state Finding the template); with none
it waits in Template missing for its lead, who makes a new template, checks again, or chooses a released one. No general template is used
by itself. The organization is the one ``test_sbir`` builds; nothing here calls a model."""
import pytest

from nova import schema
from nova.hub import Invalid
from test_sbir import (  # noqa: F401  (the fixtures and helpers shared with the batch tests)
    decide, firm, read, refused, released_submission_template, run_of, submissions, volume_to_fill,
)
from test_sbir_agency_templates import A, B, agency, agency_template as template_of, batch_of, navy  # noqa: F401
from test_sbir_submission import WF, comments_on, package_docs, stage

NAVY = {"agency": "Department of Defense", "branch": "Navy", "phase": "Phase I"}
NASA = {"agency": "National Aeronautics and Space Administration", "branch": "", "phase": "Phase I"}


def agency_template(h, where, phase, title, released=True):
    """A template whose document has a field, so its submission waits for the analyst agent to fill it."""
    return template_of(h, where, phase, title, released, volume_to_fill())


def accept_only(h, ref):
    """The lead accepts the batch with no template made first (the shared ``accept`` makes the stand-in agencies' templates)."""
    decide(h, "priya", ref, "sbir-batch", "assign", "accept")


def mine(h, number):
    return next(p for p in submissions(h) if p["topic_number"] == number)


def ref_of_sub(h, number):
    return f"SbirPackage/{mine(h, number)['id']}"


def docs(h, ref):
    return package_docs(h, ref)


def missing(h, rows=None):
    """A batch accepted for the Navy topic (A) and a NASA one (B), the firm holding a Navy Phase I template and the general one only."""
    h, dod, nav = h
    tpl = agency_template(h, nav, "I", "Navy Phase I")
    general = released_submission_template(h, file=volume_to_fill())
    ref = batch_of(h, rows or {A: NAVY, B: NASA})
    accept_only(h, ref)
    return tpl, general, ref


def test_a_submission_is_made_from_the_released_template_of_its_agency_and_phase_before_it_is_filled(navy):
    tpl, general, ref = missing(navy, {A: NAVY})
    sub = ref_of_sub(navy[0], A)
    p = read(navy[0], sub)
    assert schema.ref_of(p["made_from"]) == tpl and docs(navy[0], sub) and stage(navy[0], sub) == "filling"


def test_the_parent_agency_s_template_is_used_when_the_agency_has_none(navy):
    h, dod, nav = navy
    parent = agency_template(h, dod, "I", "DoD Phase I")
    ref = batch_of(h, {A: NAVY})
    accept_only(h, ref)
    assert schema.ref_of(read(h, ref_of_sub(h, A))["made_from"]) == parent


def test_with_no_template_for_its_agency_and_phase_the_submission_waits_in_template_missing_with_no_documents_and_says_which(navy):
    h = navy[0]
    tpl, general, ref = missing(navy)
    assert len(submissions(h)) == 2 and read(h, ref)["status"] == "released"           # the accept is not refused for a topic with no template
    sub = ref_of_sub(h, B)
    assert stage(h, sub) == "template-missing" and not docs(h, sub) and not read(h, sub).get("made_from")
    said = [c["body"] if "body" in c else str(c) for c in comments_on(h, sub)]
    assert any("No released Phase I template for National Aeronautics and Space Administration" in x for x in said), said
    assert stage(h, ref_of_sub(h, A)) == "filling"                                        # the other topic went on


def test_the_general_template_is_never_used_by_itself(navy):
    h = navy[0]
    tpl, general, ref = missing(navy, {A: NASA})
    sub = ref_of_sub(h, A)
    assert not read(h, sub).get("made_from") and stage(h, sub) == "template-missing" and not docs(h, sub)


def test_check_again_while_still_missing_is_refused_in_words_and_after_a_release_goes_on_to_filling(navy):
    h, dod, nav = navy
    tpl, general, ref = missing(navy, {A: NASA})
    sub = ref_of_sub(h, A)
    before = h.db.events.count({"action": "record.transitioned"})
    said = " ".join(refused(lambda: decide(h, "priya", sub, WF, "pick", "check-again")))                                   # refused in words, and still hers to answer
    assert "Release an SBIR template for its agency and phase" in said and h.db.events.count({"action": "record.transitioned"}) == before
    assert stage(h, sub) == "template-missing" and not docs(h, sub) and run_of(h, sub, WF)["steps"]["recheck"]["state"] == "pending"
    nasa = next(a for a in h.records.search("Agency", limit=None) if a["identifier"] == "NASA")
    new = agency_template(h, f"Agency/{nasa['id']}", "I", "NASA Phase I")
    decide(h, "priya", sub, WF, "pick", "check-again")
    assert stage(h, sub) == "filling" and schema.ref_of(read(h, sub)["made_from"]) == new and docs(h, sub)


def test_use_this_template_takes_a_released_template_and_refuses_one_that_is_not_released(navy):
    h, dod, nav = navy
    tpl, general, ref = missing(navy, {A: NASA})
    sub = ref_of_sub(h, A)
    draft = agency_template(h, nav, "II", "Navy draft", released=False)
    said = " ".join(refused(lambda: decide(h, "priya", sub, WF, "pick", "use-this", template=draft)))
    assert "no released revision" in said or "released" in said, said
    assert stage(h, sub) == "template-missing" and not docs(h, sub)
    decide(h, "priya", sub, WF, "pick", "use-this", template=general)        # the general one, chosen by the lead
    assert stage(h, sub) == "filling" and schema.ref_of(read(h, sub)["made_from"]) == general and docs(h, sub)


def test_two_released_templates_for_one_agency_and_phase_still_refuse_the_accept(navy):
    h, dod, nav = navy
    agency_template(h, nav, "I", "Navy one")
    agency_template(h, nav, "I", "Navy two")
    ref = batch_of(h, {A: NAVY})
    said = " ".join(refused(lambda: decide(h, "priya", ref, "sbir-batch", "assign", "accept")))
    assert "Navy one" in said and "Navy two" in said and not submissions(h)


def test_make_a_new_template_makes_a_draft_for_the_agency_and_phase_copied_from_the_general_one_and_links_it(navy):
    h, dod, nav = navy
    tpl, general, ref = missing(navy, {A: NASA})
    sub = ref_of_sub(h, A)
    decide(h, "priya", sub, WF, "pick", "new-template")
    new = schema.ref_of(read(h, sub)["new_template"])
    t = read(h, new)
    nasa = next(a for a in h.records.search("Agency", limit=None) if a["identifier"] == "NASA")
    assert t["resourceType"] == "SbirTemplate" and t["status"] == "draft" and t["keeper"] == "priya" and t["phase"] == "I"
    assert schema.ref_of(t["agency"]) == f"Agency/{nasa['id']}" and "Phase I submission template" in t["title"]
    assert list(docs(h, new)) == list(docs(h, tpl)) and docs(h, new)                    # a copy of the general template's documents
    said = " ".join(str(c) for c in comments_on(h, sub))
    assert h.key_of(new) in said and "must be revised, reviewed and released" in said
    assert stage(h, sub) == "template-coming" and not docs(h, sub)


def test_a_second_new_template_while_one_is_a_draft_is_refused_naming_it(navy):
    h, dod, nav = navy
    tpl, general, ref = missing(navy, {A: NASA})
    sub = ref_of_sub(h, A)
    decide(h, "priya", sub, WF, "pick", "new-template")
    new = schema.ref_of(read(h, sub)["new_template"])
    again = refused(lambda: h._lib.assign.act_new_template(h.engine, run_of(h, sub, WF), None, {}, h.member("priya")), ValueError)   # the action's own words
    assert h.key_of(new) in " ".join(again) and "already a draft template" in " ".join(again)
    decide(h, "priya", sub, WF, "await-template", "another-way")
    assert stage(h, sub) == "template-missing"
    assert h.key_of(new) in " ".join(refused(lambda: decide(h, "priya", sub, WF, "pick", "new-template")))                 # by hand: refused in the same words
    assert stage(h, sub) == "template-missing" and len(h.records.search("SbirTemplate", limit=None)) == 2
    assert schema.ref_of(read(h, sub)["new_template"]) == new


def test_a_new_template_is_used_only_once_a_person_releases_it(navy):
    h, dod, nav = navy
    tpl, general, ref = missing(navy, {A: NASA})
    sub = ref_of_sub(h, A)
    decide(h, "priya", sub, WF, "pick", "new-template")
    new = schema.ref_of(read(h, sub)["new_template"])
    refused(lambda: decide(h, "priya", sub, WF, "await-template", "template-released"))   # still a draft
    assert stage(h, sub) == "template-coming" and not docs(h, sub)
    from dmstree import release
    release(h, new, who="priya", controller="ethan")
    decide(h, "priya", sub, WF, "await-template", "template-released")
    assert stage(h, sub) == "filling" and schema.ref_of(read(h, sub)["made_from"]) == new and docs(h, sub)


def test_another_open_template_for_the_agency_and_phase_refuses_a_new_one_whatever_the_submission_links(navy):
    h, dod, nav = navy
    tpl, general, ref = missing(navy, {A: NASA})
    sub = ref_of_sub(h, A)
    decide(h, "priya", sub, WF, "pick", "new-template")
    mine_ = schema.ref_of(read(h, sub)["new_template"])
    from dmstree import release
    release(h, mine_, who="priya", controller="ethan")                                   # the linked one is released: it is no open draft
    nasa = next(a for a in h.records.search("Agency", limit=None) if a["identifier"] == "NASA")
    other = agency_template(h, f"Agency/{nasa['id']}", "I", "NASA by hand", released=False)
    said = refused(lambda: h._lib.assign.act_new_template(h.engine, run_of(h, sub, WF), None, {}, h.member("priya")), ValueError)
    assert h.key_of(other) in " ".join(said) and "already a draft template" in " ".join(said)
