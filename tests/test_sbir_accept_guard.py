"""The batch's accept, before the lead's decision is taken (the walk-fix lane W3): a missing template is said in the dialog."""

from test_openteams_sbir import _VOLUME  # noqa: F401
from test_openteams_sbir import (  # noqa: F401  (fixtures and helpers shared with the batch tests)
    accept, assign_topics, decide, fielded_submission_template, firm, history_comments, kept, package_docs, read, refused, released_submission_template, web, word_field,
)
from test_openteams_sbir_submission import stage


def test_accepting_with_no_released_template_is_no_refusal_and_the_submission_waits_in_template_missing(firm):
    ref = kept(firm)
    assign_topics(firm, ref, {"DEMO-C01-01": "ethan"})
    decide(firm, "priya", ref, "openteams-sbir-batch", "assign", "accept")
    (sub,) = firm.records.search("SbirPackage", limit=None)
    assert read(firm, ref)["status"] == "released" and not package_docs(firm, f"SbirPackage/{sub['id']}")
    assert stage(firm, f"SbirPackage/{sub['id']}") == "template-missing"


def test_a_template_that_is_not_released_yet_is_not_used_and_the_submission_waits_in_template_missing(firm):
    from dmstree import doc, ref as ref_of_record, template
    from test_openteams_sbir import ref_of, space_page
    t = template(firm, "priya", "SBIR submission template", ref_of("DocumentSpace", space_page(firm, "SBIR Documents")))
    doc(firm, "priya", "Technical volume", t, file=_VOLUME)
    ref = kept(firm)
    assign_topics(firm, ref, {"DEMO-C01-01": "ethan"})
    decide(firm, "priya", ref, "openteams-sbir-batch", "assign", "accept")
    (sub,) = firm.records.search("SbirPackage", limit=None)
    assert stage(firm, f"SbirPackage/{sub['id']}") == "template-missing" and not package_docs(firm, f"SbirPackage/{sub['id']}")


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
    assert lib.package_fields.still_filled(firm, cover, read(firm, cover))["proposal_key"]["from"] == "the submission's own key"
    said = " ".join(history_comments(firm, cover))
    assert f"Filled from the submission's own key ({key}): Proposal key." in said
    unfilled = [f["key"] for d in lib.package_fields.unfilled_fields(firm, sub) for f in d["fields"]]
    assert "proposal_key" not in unfilled
