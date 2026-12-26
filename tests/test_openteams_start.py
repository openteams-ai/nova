"""What Start offers in the OpenTeams organization: the tests of ``test_sbir_start.py``, run on the overlay in place of the module's
test organization."""
from pathlib import Path

import pytest

from test_sbir import firm_of, web  # noqa: F401 - web is a fixture
from test_sbir_start import (  # noqa: F401 - the tests
    test_the_sbir_types_name_the_workflow_that_makes_them,
    test_start_offers_no_bare_sbir_batch_or_submission_and_nothing_made_by_hand_is_lost,
    test_start_lists_only_what_can_be_started_from_it_with_each_description_whole,
    test_a_space_that_takes_no_sbir_batch_is_not_offered_one_by_its_folders_plus,
    test_start_is_hidden_when_there_is_nothing_to_start,
    test_only_a_run_of_its_own_workflow_makes_a_record_that_names_one,
    test_a_template_made_from_a_folder_holding_a_batch_holds_a_plain_document_and_starts_no_batch_workflow,
    test_a_current_place_outside_a_members_reach_is_not_named,
    test_a_folder_s_location_label_starts_with_its_space_for_a_member_who_reads_the_space_and_leaks_nothing_to_one_who_does_not,
    test_whether_start_has_anything_stops_at_the_first_and_is_worked_once_for_a_request,
)

OVERLAY = Path(__file__).resolve().parent.parent / "overlays" / "openteams"


@pytest.fixture
def firm(monkeypatch):
    return firm_of(monkeypatch, OVERLAY)
