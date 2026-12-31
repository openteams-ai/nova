"""``own/pick-research`` in place of ``sbir.pick-research``: the module's tests of what is sent to the researcher, run with the
organization's own action in the batch's workflow."""
import json

import pytest

import test_sbir_research as theirs
from builders.sbir_own import APPROVER
from conftest import item_for
from test_sbir import decide, firm, run_of, stop  # noqa: F401
from test_sbir_setup_own import ALONE, OWN, own_action
from test_sbir_research import (  # noqa: F401
    BATCH,
    test_a_dropped_review_goes_straight_to_assigning_with_no_research,
    test_a_kept_review_sends_its_strong_and_possible_topics_to_the_researcher_and_no_other,
)


def own_workflow():
    wf = json.loads((OWN.parent / "workflows" / "sbir-batch.json").read_text(encoding="utf-8"))
    swapped = 0
    for edge in wf["edge"]:
        for step in edge.get("do", []):
            if step.get("action") == "sbir.pick-research":
                step.update(action="own.pick-research", reads=["SbirBatch"], writes=["SbirBatch"])
                swapped += 1
    assert swapped == 2
    return wf


@pytest.fixture
def team(firm, monkeypatch):  # noqa: F811
    h = theirs.team.__wrapped__(firm, monkeypatch)
    boss = h.member(APPROVER)
    own_action(h, "pick-research")
    try:
        got = h.propose_workflow(boss, json.dumps(own_workflow()))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    h.approve_workflow(boss, BATCH, got["version"], alone=ALONE)
    return h


@pytest.mark.parametrize("why", ["nothing rated", "no agent"])
def test_with_nothing_to_research_or_nobody_to_do_it_the_batch_goes_on_and_says_why(team, monkeypatch, why):
    theirs.test_with_nothing_to_research_or_nobody_to_do_it_the_batch_goes_on_and_says_why(team, monkeypatch, why)


def test_with_no_search_set_up_the_research_waits_for_the_lead(team, monkeypatch):
    """It differs: the module goes on and says why. An action cannot ask what the server lets an agent do."""
    ref = theirs.drafted(team)
    monkeypatch.delenv("NOVA_SEARCH_URL")
    decide(team, "priya", ref, BATCH, "look", "keep")
    assert stop(team, ref) == "researching" and item_for(team, run_of(team, ref, BATCH), "research")
