"""The batch's two writes of an agent's words, ``sbir.write-draft`` and ``sbir.write-research``, and the researcher's guard, as actions of an
organization's own (``modules/sbir/own``, #770): the two actions only work out the words, and document control's ``dms.write-words`` writes
them into the batch's Word document. The firm, the web and the stand-in agents are those of ``test_sbir_research``."""
import json

import pytest

import test_sbir_research as theirs
from builders.sbir_own import APPROVER
from test_sbir import decide, file_of, firm, note_of, read, run_of, stop, words_of  # noqa: F401 - firm is a fixture
from test_sbir_research import (AWARDS, BATCH, BOT, agents, drafted, item_for, rated, research_part, researched, to_research,  # noqa: F401
                                write_parts)
from test_sbir_setup_own import ALONE, own_action

OWN = theirs.__file__.rsplit("/", 2)[0] + "/modules/sbir/"


def through(step, work, params, body):
    way = {"action": f"own.{step}", "params": {n: f"{{{{{work}.{n}}}}}" for n in params}, "reads": ["SbirBatch"], "as": "workflow"}
    return {"action": "dms.write-words", "through": way, "params": body}


DRAFT = ("title", "body", "assessments", "gaps", "kept")
RESEARCH = ("overview", "gaps", "kept", "by_kind")


def own_workflow():
    with open(OWN + "workflows/sbir-batch.json", encoding="utf-8") as f:
        wf = json.load(f)
    swapped = 0
    # the state the others are within has no way out of its own, so unmarked it counts as finished work, and ``dms.write-words`` writes
    # only a draft: the organization's workflow says it is not
    next(s for s in wf["state"] if s["id"] == "draft")["terminal"] = False
    for edge in wf["edge"]:
        for step in edge.get("do", []):
            if step.get("action") == "sbir.write-draft":
                work = "redo" if step["id"] == "write-draft-again" else "review"
                body = {"how": "anew", "title": "{{through.title}}", "template_named": "SBIR monthly opportunities", "words": "{{through.words}}",
                        "values": "{{through.values}}", "places": "{{through.places}}"}
                step.update(through("write-draft", work, DRAFT, body))
                swapped += 1
            if step.get("action") == "sbir.write-research":
                body = {"how": "append", "heading": "Research from the web", "words": "{{through.words}}", "keep_as": "research"}
                step.update(through("write-research", "research", RESEARCH, body))
                swapped += 1
    assert swapped == 3
    return wf


@pytest.fixture
def team(firm, monkeypatch):  # noqa: F811
    h = theirs.team.__wrapped__(firm, monkeypatch)
    boss = h.member(APPROVER)
    own_action(h, "write-draft")
    own_action(h, "write-research")
    try:
        got = h.propose_workflow(boss, json.dumps(own_workflow()))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    h.approve_workflow(boss, BATCH, got["version"], alone=ALONE)
    return h


def test_the_review_is_written_by_document_control_with_each_topic_s_section(team):
    ref = drafted(team)
    text = words_of(team, ref)
    topics = read(team, ref)["topics"]
    assert "Topics" in text and "Why, topic by topic" in text and "What the topic asks for" in text and topics[0]["title"] in text
    assert "No person has checked it yet." in note_of(team, ref)


def test_the_second_draft_takes_the_first_one_s_place_with_the_sections_of_the_redraft(team):
    ref = drafted(team, again=True)
    text = words_of(team, ref)
    assert "What the topic asks for" in text and "No person has checked it yet." in note_of(team, ref)


def test_the_research_is_added_under_a_note_with_each_topic_s_parts_and_unopened_addresses_taken_out(team, monkeypatch):
    bad = "Said at https://made-up.example/report and see [[DOC-1]].\n# A heading of its own"
    write_parts(team, monkeypatch, lambda parts, topic: {**parts, "need": bad, "prior_awards": f"See {AWARDS}."})
    ref = researched(team)
    part = research_part(team, ref)
    assert "SBIR researcher agent wrote this part on 2026-12-01. No person has checked it." in part and "nothing here says what the company has done" in part
    for number in rated(team, ref):
        assert f"{number}: " in part
    assert "The state of the art" in part and "(answered)" in part and "- [x]" not in part
    assert "made-up.example" not in words_of(team, ref) and AWARDS in part and "[[" not in part
    assert part.count("A heading of its own") and not [b for b in theirs.blocks_of(team, ref) if b.get("level") and b["text"] == "A heading of its own"]
    kept = _kept(team, ref)
    assert "The state of the art" in kept and AWARDS in kept and "made-up.example" not in kept and "No person has checked" not in kept
    for number in rated(team, ref):
        assert f"{number}: " in kept


def _kept(h, ref) -> str:
    att = read(h, ref)["research"]
    assert att["name"].endswith(".md")
    return h.db.get_file(att["blob"])[0].decode("utf-8")


def test_when_a_person_goes_on_for_the_agent_what_it_had_noted_is_written_as_the_agent_s(team, monkeypatch):
    monkeypatch.setitem(team.pack.standins, "sbir-research", lambda ctx: {"answer": {}, "escalate": True, "reason": "too little was found"})
    ref = to_research(team)
    agents(team)
    assert theirs.held(team, ref)                                    # it had noted something before it passed the work up
    iid = item_for(team, run_of(team, ref, BATCH), "research")
    team.engine.complete(team.member("priya"), iid, {"overview": "I found this myself, at https://made-up.example/mine."})
    assert stop(team, ref) == "under-review"
    part = research_part(team, ref)
    assert "I found this myself" in part and "The state of the art" in part
    assert "SBIR researcher agent wrote this part" in part and "made-up.example" not in part      # held to what the agent opened


def test_the_check_takes_and_refuses_what_the_module_s_guard_does_of_the_answer(firm):  # noqa: F811
    h = firm
    own_action(h, "check-research")
    theirs.add_researcher(h)
    by = {"id": h.member(BOT)["id"], "kind": "agent"}
    read_ = [{"url": "https://awards.example/sbir/list", "final": "http://www.awards.example/sbir/list/", "title": "A page"}]

    def asked(answer, who=by):
        return h.answer_refusal("check-research", by=who, answer=answer, inputs={}, read=read_)
    assert asked({"overview": "Two awards, at awards.example.", "gaps": "See HTTPS://www.awards.example/sbir/list."}) is None
    assert "write the overview" in asked({"overview": " ", "gaps": ""})
    assert "longer than 4000" in asked({"overview": "ok", "gaps": "g" * 4001})
    assert "picture or an HTML tag" in asked({"overview": "<b>ok</b>"}) and "picture or an HTML tag" in asked({"overview": "![x](y)"})
    assert "https://made-up.example/r, which you did not open" in asked({"overview": "See https://made-up.example/r."})
    assert asked({"overview": ""}, {"id": h.member("priya")["id"], "kind": "person"}) is None
