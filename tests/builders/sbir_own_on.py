"""``pytest -p tests.builders.sbir_own_on``: the module's tests run on an organization that made the SBIR work its own
(``builders/sbir_own.py``). The same as ``NOVA_SBIR_OWN=1``, for a runner that passes no environment."""
import os

import pytest

os.environ["NOVA_SBIR_OWN"] = "1"


# The module's month tests left out on the own organization, each with why. Two reasons so far, both about the test and not the
# organization: it calls something of the module by its name, which an organization without the module has not; or it builds an
# organization of its own from the module's files and never makes it own. Whole files are named without ``::``.
MODULE_NAME = "calls an action, provider or skill of the module by its name"
ITS_OWN_ORG = "builds an organization of its own on the module and does not make it own"
LEFT_OUT = {
    **{f"tests/test_sbir.py::{name}": MODULE_NAME for name in (
        "test_a_draft_that_could_not_be_written_comes_to_the_lead_all_the_same_and_keeping_it_writes_it",
        "test_a_topic_number_two_solicitations_share_is_named_with_its_solicitation_and_never_copied",
        "test_the_analyst_is_shown_the_topics_framed_and_no_company_page_and_reads_no_record",
        "test_the_summary_is_written_once_and_a_step_tried_again_leaves_the_word_document_as_it_is",
        "test_thirty_long_topics_are_each_given_whole_as_an_element_of_their_own_with_no_share_of_a_cap",
        "test_writing_the_table_again_updates_it_in_place_and_keeps_the_lead_s_choice")},
    "tests/test_sbir_analyst_web.py::test_the_review_s_own_text_is_refused_an_address_it_did_not_open_and_may_name_one_it_did": MODULE_NAME,
    "tests/test_sbir_step_sources.py::test_a_listed_document_that_was_not_read_cannot_be_cited_until_a_passage_of_it_is_shown": MODULE_NAME,
    "tests/test_sbir_step_sources.py::test_the_analyst_s_draft_may_cite_a_document_it_was_shown_and_no_other": MODULE_NAME,
    "tests/test_sbir_templates.py::test_a_new_released_revision_is_used_next_time_and_a_draft_revision_is_not": MODULE_NAME,
    "tests/test_sbir_templates.py::test_a_submission_of_a_batch_made_from_the_summary_template_is_given_the_review_s_own_summary_and_its_topic_s_section_not_the_table": MODULE_NAME,
    "tests/test_sbir_batch_let_go.py": ITS_OWN_ORG,
    "tests/test_sbir_package_let_go.py": ITS_OWN_ORG,
    "tests/test_sbir_spaces_upgrade.py": ITS_OWN_ORG,
    "tests/test_sbir.py::test_the_demo_makes_the_private_sbir_documents_space_and_a_started_batch_is_filed_in_it": ITS_OWN_ORG,
    "tests/test_sbir.py::test_the_test_organization_makes_no_batch_and_the_lead_starts_the_month_from_scratch": ITS_OWN_ORG,
    "tests/test_sbir_templates.py::test_the_test_organization_keeps_the_templates_in_their_own_private_space_and_each_month_s_batch_in_the_document_space": ITS_OWN_ORG,
}


def pytest_collection_modifyitems(items):
    for item in items:
        name = item.nodeid.split("[")[0]
        if why := LEFT_OUT.get(name) or LEFT_OUT.get(name.split("::")[0]):
            item.add_marker(pytest.mark.skip(reason=f"on the own organization: {why}"))
