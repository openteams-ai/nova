"""The OpenTeams overlay's submission workflow draws its course: from drafting through release to the agency's answer."""

import json
from pathlib import Path

from nova import expr
from nova.states import compile_states, stage_path


def test_the_sbir_submission_s_strip_goes_through_release_to_the_agency_s_answer():
    """The submission's workflow strip, from where the SME works on it, passes Released and ends at the agency's answer, not at
    Withdrawn: its way back to the SME and its withdrawals are branches, not the course."""
    doc = json.loads((Path(__file__).parent.parent / "overlays/openteams/workflows/openteams-sbir-submission.json").read_text())
    shape = compile_states(doc, [])[1]       # (the remarks the loader takes out first are its only problems)
    course = stage_path(shape, "drafting")
    assert course == ["finding", "to-research", "researching", "next", "to-score", "drafting", "review", "controller", "approved", "released", "with-agency", "selected"]
    assert stage_path(shape, "withdrawn")[-1] == "withdrawn" and "review" not in stage_path(shape, "withdrawn")
    assert stage_path(shape, "withdrawn-after")[-3:] == ["approved", "released", "withdrawn-after"]
    assert stage_path(shape, "not-selected")[-3:] == ["released", "with-agency", "not-selected"]


def test_the_sbir_submission_s_strip_runs_the_whole_course_while_the_package_is_being_filled():
    """The submission's workflow leaves ``next`` by ``more`` (back to filling) while a chunk is left and by ``done`` otherwise;
    ``done`` has no condition (the first edge whose condition holds is the way out, and ``more`` is written first), so the
    strip, which follows only the edges always offered, draws the course from Filling to the agency's answer."""
    doc = json.loads((Path(__file__).parent.parent / "overlays/openteams/workflows/openteams-sbir-submission.json").read_text())
    steps, shape = compile_states(doc, [])
    course = ["finding", "to-research", "researching", "next", "to-score", "drafting", "review", "controller", "approved", "released", "with-agency", "selected"]
    # the deep research goes on to ``next`` (what an agent that read the web wrote is saved unread, so its edge leads to automations
    # alone), and ``next`` to the fill: a package being filled shows the fill, and the rest of the course
    assert stage_path(shape, "filling") == ["finding", "to-research", "filling", *course[3:]]
    assert stage_path(shape, "next") == course
    assert stage_path(shape) == course
    # the scoring's stages are drawn while the submission is in them; its round of changes and second score only when they come
    scored = ["to-score", "scoring", "next-criterion", "checking", "next-check", "to-improve", "leaving", "drafting"]
    assert stage_path(shape, "scoring") == ["finding", "to-research", "filling", "next", *scored, *course[6:]]
    edges = {e["id"]: e for e in shape["edges"]}
    assert (edges["more"]["from"], edges["more"]["to"]) == ("next", "filling")   # the loop goes back to filling
    assert not edges["done"].get("when") and edges["done"]["to"] == "to-score"
    route = next(s["route"] for s in steps if s.get("id") == "next--route")

    def chosen(left):
        """The edge the engine's route step picks: the first whose condition holds (nova/engine.py)."""
        return next(e for e, c in route if expr.holds(c, {"left": {"next": left}}))
    assert chosen(True) == "more"      # a chunk is left: another pass
    assert chosen(False) == "done"     # nothing left: on to the scoring
