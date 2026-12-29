"""The OpenTeams overlay on an organization that starts empty (``nova init --overlay openteams``, issue #83): the tests of
``test_sbir_empty_org.py``, run on the overlay in place of the module's test organization."""
from pathlib import Path

import pytest

from test_sbir_empty_org import (  # noqa: F401 - the tests
    empty_of,
    test_installing_the_organization_makes_no_people_and_no_sbir_records,
    test_the_first_month_makes_both_spaces_and_a_plain_batch_document_for_the_one_lead,
    test_several_leads_and_none_named_by_the_setting_stops_the_clock_s_run_and_tells_the_owners,
    test_the_setting_names_the_one_of_several_leads_who_keeps_the_batch,
    test_the_month_the_clock_opens_in_a_new_organization_is_its_first_owner_s,
    test_no_one_in_the_lead_group_stops_the_run_and_a_lead_added_later_opens_the_month,
    test_a_lead_who_starts_the_month_keeps_it_when_there_are_several_and_none_named,
    test_a_named_lead_who_is_not_in_the_group_is_no_lead,
    test_the_clock_opens_the_month_for_the_one_person_in_the_lead_group,
)

OVERLAY = Path(__file__).resolve().parent.parent / "overlays" / "openteams"


@pytest.fixture
def empty(monkeypatch):
    return empty_of(monkeypatch, OVERLAY)
