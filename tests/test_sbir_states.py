"""The SBIR module's submission workflow draws its course: from drafting through release to the agency's answer."""

import json
from pathlib import Path

from nova.states import compile_states, stage_path, terminal_states


def test_the_sbir_submission_s_strip_goes_through_release_to_the_agency_s_answer():
    """The submission's workflow strip, from where the SME works on it, passes Released and ends at the agency's answer, not at
    Withdrawn: its way back to the SME and its withdrawals are branches, not the course."""
    doc = json.loads((Path(__file__).parent.parent / "modules/sbir/workflows/sbir-submission.json").read_text())
    shape = compile_states(doc, [])[1]       # (the remarks the loader takes out first are its only problems)
    course = stage_path(shape, "drafting")
    assert course == ["researching", "filling", "scoring", "drafting", "review", "controller", "approved", "released", "with-agency", "selected"]
    assert stage_path(shape, "withdrawn")[-1] == "withdrawn" and "review" not in stage_path(shape, "withdrawn")
    assert stage_path(shape, "withdrawn-after")[-3:] == ["approved", "released", "withdrawn-after"]
    assert stage_path(shape, "not-selected")[-3:] == ["released", "with-agency", "not-selected"]


def test_the_sbir_submission_s_strip_runs_the_whole_course_from_every_state_an_agent_works_in():
    """Every state an agent works in (the research, the fill, the review) has one way on, taken by Nova once its work is done, so the strip draws the course to
    the agency's answer from wherever the submission is."""
    doc = json.loads((Path(__file__).parent.parent / "modules/sbir/workflows/sbir-submission.json").read_text())
    shape = compile_states(doc, [])[1]
    course = ["researching", "filling", "scoring", "drafting", "review", "controller", "approved", "released", "with-agency", "selected"]
    assert stage_path(shape) == course
    for at in ("researching", "filling", "scoring"):
        assert stage_path(shape, at) == course
    assert stage_path(shape, "template-missing") == ["template-missing", *course]


def test_no_state_of_the_submission_is_there_to_run_a_script_or_to_go_round():
    """A state says where the submission is (#535): each but Approved, a status in itself, has work of a person's or an agent's, or is where it ends."""
    doc = json.loads((Path(__file__).parent.parent / "modules/sbir/workflows/sbir-submission.json").read_text())
    only_scripts = [s["id"] for s in doc["state"] if s.get("work") and all(w["kind"] == "automation" for w in s["work"])]
    assert only_scripts == ["approved"] and len(doc["state"]) == 16


def test_a_submission_is_finished_in_the_four_ways_it_can_end():
    doc = json.loads((Path(__file__).parent.parent / "modules/sbir/workflows/sbir-submission.json").read_text())
    assert terminal_states(compile_states(doc, [])[1]) == ["selected", "not-selected", "withdrawn-after", "withdrawn"]


def test_a_submission_goes_to_management_the_agency_and_release_only_with_no_tracked_change_of_an_agent_s_open():
    """The three ways out name document control's gate (#491), and no other does."""
    doc = json.loads((Path(__file__).parent.parent / "modules/sbir/workflows/sbir-submission.json").read_text())
    assert [e["id"] for e in doc["edge"] if {"gate": "dms-agent-changes-settled"} in e.get("gates", [])] == ["to-management", "approve", "approve-release"]
