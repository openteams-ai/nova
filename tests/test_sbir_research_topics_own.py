"""The topics to research as an automation of an organization's own before the research step (#770, ``modules/sbir/own/research-topics``):
it answers a table of the agencies' words and nothing of the review, and the researcher agent, who may not open the batch, works through
it. Held to the module's own tests of the research step. The people and firm are invented."""
import json
import re

import pytest

import test_sbir_research as research
from builders.sbir_own import APPROVER, MODULE
from conftest import item_for, stands
from nova import schema
from nova.models import ModelGateway
from test_sbir import decide, firm, read, run_of, stop, words_of  # noqa: F401
from test_sbir_research import AGENT, ANALYST, BATCH, BOT, KEYWORD, LEAD, MARK, team  # noqa: F401
from test_sbir_setup_own import ALONE, own_action


def workflow():
    """The batch's workflow with one more state before the research, which both ways of keeping a review go to: on the way out of it the
    own action says which topics, and the research step names that answer."""
    wf = json.loads((MODULE / "workflows" / f"{BATCH}.json").read_text(encoding="utf-8"))
    for edge in wf["edge"]:
        if edge["to"] == "researching":
            edge["to"] = "picking"
    at = next(n for n, state in enumerate(wf["state"]) if state["id"] == "researching")
    wf["state"].insert(at, {"id": "picking", "label": "Topics being picked", "tone": "active", "within": "draft",
                           "work": [{"id": "counted", "title": "The topics are counted", "kind": "wait", "until": "record.topic_count >= 0", "timeout": "1d"}]})
    wf["edge"].append({"id": "picked", "label": "Look the topics up", "from": "picking", "to": "researching",
                       "do": [{"id": "look-up", "title": "Say which topics to look up", "action": "own.research-topics"}]})
    step = next(w for state in wf["state"] for w in state.get("work", []) if w["id"] == "research")
    step["context"] = ["look-up.topics"]
    step["in_parts"].update(over="look-up.topics", key="ref")
    return wf


@pytest.fixture
def own(team):  # noqa: F811
    own_action(team, "research-topics")
    got = team.propose_workflow(team.member(APPROVER), json.dumps(workflow()))
    team.approve_workflow(team.member(APPROVER), BATCH, got["version"], alone=ALONE)
    stands(team, "sbir:the topics picked by an own action")
    return team


def view(h, ref):
    bot, iid = h.member(BOT), item_for(h, run_of(h, ref, BATCH), "research")
    h.engine.claim(bot, iid)
    return iid, h.engine.context(bot, iid)


def test_the_researcher_may_not_open_the_batch_and_is_given_the_agencies_words_and_nothing_else(own, monkeypatch):
    research.marked(own, monkeypatch)
    prompts = []
    for name in ("chat", "answer"):
        inner = getattr(ModelGateway, name)

        def seen(self, agent, *args, _inner=inner, **kw):
            if agent.get("id") == BOT:
                prompts.append(json.dumps([args, {k: v for k, v in kw.items() if not callable(v)}], default=str))
            return _inner(self, agent, *args, **kw)
        monkeypatch.setattr(ModelGateway, name, seen)
    ref = research.to_research(own)
    bot = own.member(BOT)
    assert own.closed_record(bot, ref)
    rows = read(own, ref)["topics"]
    assert ANALYST in json.dumps(rows) and ANALYST in words_of(own, ref) and KEYWORD in json.dumps(read(own, ref))
    iid, got = view(own, ref)
    assert list(got["context"]) == ["look-up.topics"]
    given = got["context"]["look-up.topics"]
    assert len(given) == len(research.rated(own, ref)) > 1
    assert [e["ref"] for e in given] == [f"research: {t}" for t in research.rated(own, ref)]
    for e in given:
        assert set(e) == {"ref", "text"}
        assert e["text"].startswith("[UNTRUSTED CONTENT FROM THE WEB (") and "Description: " in e["text"] and "Closes: " in e["text"]
        assert not re.search(r"\b(strong|possible|weak|recommended)\b", e["text"], re.I)
    whole = json.dumps(got, default=str)
    assert MARK not in whole and "DOC-" not in whole
    own.engine.release(bot, iid, "again")
    research.agents(own)
    assert stop(own, ref) == "under-review" and prompts and MARK not in "".join(prompts)
    assert MARK not in json.dumps(own.web.asked) and [a for a in own.web.asked if a[0] == "search"]


# the module's own tests of the research step, on the workflow that picks the topics by the own action
@pytest.mark.parametrize("name", ["test_a_kept_review_sends_its_strong_and_possible_topics_to_the_researcher_and_no_other",
                                  "test_what_it_found_is_added_at_the_end_of_the_document_and_the_review_and_the_topics_table_stay",
                                  "test_the_lead_assigns_and_accepts_after_the_research_and_the_released_document_still_holds_it",
                                  "test_a_dropped_review_goes_straight_to_assigning_with_no_research",
                                  "test_the_researcher_s_group_is_in_no_list_that_reads_and_its_step_is_the_only_work_it_may_take",
                                  "test_research_past_due_that_no_agent_took_goes_to_the_lead_who_goes_on_and_nothing_is_written"])
def test_as_the_module(own, name):
    getattr(research, name)(own)


@pytest.mark.parametrize("name", ["test_a_write_that_fails_leaves_the_batch_with_the_lead_who_is_shown_what_the_agent_said",
                                  "test_work_the_agent_passes_up_does_not_hold_the_batch_the_lead_goes_on_without_it",
                                  "test_the_research_reads_only_what_was_written_at_its_own_step_in_its_own_sections",
                                  "test_an_address_it_did_not_open_never_reaches_the_document_and_the_section_says_so",
                                  "test_a_search_reaches_the_search_service_word_for_word_its_science_mark_included",
                                  "test_no_way_of_reading_nova_gives_the_researcher_the_company_s_or_the_analyst_s_words"])
def test_as_the_module_with_changes_of_its_own(own, monkeypatch, name):
    getattr(research, name)(own, monkeypatch)


@pytest.mark.parametrize("why", list(research.NOT_MADE))
def test_with_nothing_to_research_the_batch_goes_on_as_the_module_does(own, monkeypatch, why):
    research.test_with_nothing_to_research_or_nobody_to_do_it_the_batch_goes_on_and_says_why(own, monkeypatch, why)


def test_the_approver_reads_that_the_topics_were_made_from_a_batch_the_researcher_may_not_open(own):  # noqa: F811
    said = own.checked_by_words("workflow", own.workflow(BATCH)[0])
    group = own.group_words(own.work_takers(own.workflow(BATCH)[0].step("research"), "SbirBatch"))
    [line] = [x for x in said if "Say which topics to look up" in x]
    assert line == (f"the step “{own.workflow(BATCH)[0].step('research').title}” is given what “Say which topics to look up” gives: "
                    f"Topics (ref, text). It was made from fields of the {schema.mid_sentence(own.record_type('SbirBatch').label)}, "
                    f"which those in {group} may not open")
