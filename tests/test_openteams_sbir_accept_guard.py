"""The batch's accept, before the lead's decision is taken (the walk-fix lane W3): a missing template is said in the dialog."""

from test_openteams_sbir import _VOLUME  # noqa: F401
from test_openteams_sbir import (  # noqa: F401  (fixtures and helpers shared with the batch tests)
    accept, assign_topics, decide, fielded_submission_template, firm, history_comments, kept, package_docs, read, refused, released_submission_template, web, word_field,
)


def test_accepting_with_no_released_template_is_refused_in_words_before_anything_is_made(firm):
    ref = kept(firm)
    assign_topics(firm, ref, {"DEMO-C01-01": "ethan"})
    said = " ".join(refused(lambda: decide(firm, "priya", ref, "openteams-sbir-batch", "assign", "accept")))
    assert "Not accepted, the batch is still open." in said
    assert "“SBIR submission template”" in said and "there is no template called" in said and "release" in said
    assert read(firm, ref)["status"] != "released" and not firm.records.search("SbirPackage", limit=None)


def test_accepting_with_a_template_that_is_not_released_yet_says_so(firm):
    from dmstree import doc, ref as ref_of_record, template
    from test_openteams_sbir import ref_of, space_page
    t = template(firm, "priya", "SBIR submission template", ref_of("DocumentSpace", space_page(firm, "SBIR Documents")))
    doc(firm, "priya", "Technical volume", t, file=_VOLUME)
    ref = kept(firm)
    assign_topics(firm, ref, {"DEMO-C01-01": "ethan"})
    said = " ".join(refused(lambda: decide(firm, "priya", ref, "openteams-sbir-batch", "assign", "accept")))
    assert "Not accepted, the batch is still open." in said and "has no released revision yet" in said


def test_accepting_with_a_released_template_goes_through(firm):
    released_submission_template(firm)
    ref = kept(firm)
    assign_topics(firm, ref, {"DEMO-C01-01": "ethan"})
    accept(firm, ref)
    assert len(firm.records.search("SbirPackage", limit=None)) == 1


def test_the_proposal_field_of_every_document_is_the_submission_s_own_key_filled_by_nova_when_it_is_made(firm):
    from nova import schema
    fielded_submission_template(firm)
    ref = kept(firm)
    assign_topics(firm, ref, {"DEMO-C01-01": "ethan"})
    accept(firm, ref)
    (row,) = [r for r in read(firm, ref)["topics"] if r.get("submission")]
    sub = schema.ref_of(row["submission"])
    key = firm.key_of(sub)
    assert key and key.startswith("SBIR-")
    pkg_docs = package_docs(firm, sub)
    cover = pkg_docs["Cover sheet"]
    got = word_field(firm, cover, "proposal_key")
    assert key in got and "showingPlcHdr" not in got
    lib = next(m for m in firm.pack.modules if m.id == "dms").module.lib
    assert lib.package_fields.prefilled_of(read(firm, cover))["proposal_key"] == "the submission's own key"
    said = " ".join(history_comments(firm, cover))
    assert f"Filled from the submission's own key ({key}): Proposal key." in said
    unfilled = [f["key"] for d in lib.package_fields.unfilled_fields(firm, sub) for f in d["fields"]]
    assert "proposal_key" not in unfilled
