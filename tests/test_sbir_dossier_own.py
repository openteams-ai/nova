"""``own/check-dossier`` and ``own/without-dossier`` in place of the module's: the module's tests of when a submission is researched, run
with the organization's own actions in the submission's workflow."""
import json

import pytest

import test_sbir_dossier as theirs
from builders.sbir_own import APPROVER
from test_sbir import firm  # noqa: F401
from test_sbir_setup_own import ALONE, OWN, own_action

WF = theirs.WF
SWAPPED = ("check-dossier", "without-dossier")


def swapped(node, count):
    if isinstance(node, dict):
        if str(node.get("action", "")).removeprefix("sbir.") in SWAPPED:
            count.append(node["action"])
            node.update(action="own." + node["action"].removeprefix("sbir."), reads=["SbirPackage"], writes=["SbirPackage"], params={"by": "{{record.lead}}"})
        for v in node.values():
            swapped(v, count)
    elif isinstance(node, list):
        for v in node:
            swapped(v, count)


@pytest.fixture
def team(firm, monkeypatch):  # noqa: F811
    h = theirs.team.__wrapped__(firm, monkeypatch)
    boss = h.member(APPROVER)
    group = next(g for p in h.pack.all_parts() for g in (getattr(p, "settings", None) or []) if g["key"] == "sbir")
    monkeypatch.setitem(group, "fields", [*group["fields"], {"name": "research_areas", "label": "Research areas", "kind": "long", "help": ""}])
    for name in SWAPPED:
        own_action(h, name)
    wf, count = json.loads((OWN.parent / "workflows" / f"{WF}.json").read_text(encoding="utf-8")), []
    swapped(wf, count)
    assert len(count) == 5, count
    try:
        got = h.propose_workflow(boss, json.dumps(wf))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    h.approve_workflow(boss, WF, got["version"], alone=ALONE)
    return h


@pytest.mark.parametrize("case, why", [("switch", "this server lets no agent read the web."), ("search", "web search is not set up."),
                                       ("agent", "no agent here can do it"), ("areas", "keeps no research areas")])
def test_with_no_web_or_nobody_to_do_it_the_submission_goes_straight_to_its_fill_and_says_why(team, monkeypatch, case, why):
    theirs.test_with_no_web_or_nobody_to_do_it_the_submission_goes_straight_to_its_fill_and_says_why(team, monkeypatch, case, why)


def test_research_that_cannot_be_saved_goes_to_the_sme_who_goes_on_without_it(team, monkeypatch):
    theirs.test_research_that_cannot_be_saved_goes_to_the_sme_who_tries_again_or_goes_on_without_it(team, monkeypatch, "without-research")


def test_an_action_asks_only_about_the_works_its_definition_names_and_its_approver_is_told(firm):  # noqa: F811
    from nova import actions, remarks
    doc = {"id": "x", "title": "X", "record": "SbirPackage", "output": [{"name": "summary", "type": "string"}],
           "code": "def run(input, nova):\n    return {'output': {'summary': str(nova.agent_for('dossier'))}}\n"}
    with pytest.raises(actions.DefinitionError, match="not in asks_agents"):
        actions.check_definition(firm, remarks.dumps({**doc, "asks_agents": ["fill"]}))
    got = actions.check_definition(firm, remarks.dumps({**doc, "asks_agents": ["dossier"]}))
    assert "whether an agent here can do the work dossier" in got.agents_in_words() and "never who" in got.agents_in_words()
