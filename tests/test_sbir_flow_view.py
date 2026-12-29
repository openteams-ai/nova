"""The module's submission workflow on its page, in headless Chrome: the checks tests/test_flow_view_in_browser.py makes
of an invented workflow of its size, made of the real one, with its own stages and ways out by name."""

import pytest

from builders.sbir import sbir_org
from test_flow_view_in_browser import SIZES, drawn_clear_with_its_ways_back, every_stop_is_reached_on_a_phone, read_stage_by_stage

pytestmark = pytest.mark.integration   # a browser

WORKFLOW = "sbir-submission"


def submissions(monkeypatch):
    """The organization and its policy owner."""
    hub = sbir_org(monkeypatch)
    return hub, next(m["id"] for m in hub.members("person") if hub.is_policy_owner(m))


def test_the_submission_workflow_s_many_automations_and_ways_back_are_drawn_clear_of_each_other(monkeypatch):
    hub, who = submissions(monkeypatch)
    drawn_clear_with_its_ways_back(hub, WORKFLOW, who, "withdrawn")   # it has no way back now: the ways that meet are those into Withdrawn


def test_every_stop_of_the_submission_workflow_is_on_a_phone_s_screen_when_the_keyboard_reaches_it(monkeypatch):
    hub, who = submissions(monkeypatch)
    every_stop_is_reached_on_a_phone(hub, WORKFLOW, who)


@pytest.mark.parametrize("width,height,zoom,most", SIZES)
def test_the_submission_workflow_is_read_stage_by_stage_with_every_stop_named_apart(monkeypatch, width, height, zoom, most):
    hub, who = submissions(monkeypatch)
    names = read_stage_by_stage(hub, WORKFLOW, who, width, height, zoom, most)
    assert names["edge:withdraw"] == "Withdraw the submission, from With the SME to Withdrawn; runs 3 automations on the way"
    assert names["do:withdraw:withdraw-said"] == "Automation: Say why it was withdrawn, on Withdraw the submission from With the SME"
