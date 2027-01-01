"""What the month's review and the research are shown, and the review's check, as an organization's own actions (#770,
``modules/sbir/own/batch-topics``, ``topic``, ``kept-review``, ``research-topics``, ``check-review``), each held to the module's
provider or guard on the same records, and what differs, said. The people and firm are invented."""
import io
import json
import zipfile

import pytest

import test_sbir_research as research
import test_sbir_submission as sub_tests
from builders.sbir_own import APPROVER, AUTHOR, MODULE
from conftest import item_for, quiet
from nova import acting, context_actions, web_access
from nova.agents.runner import run_all_local
from nova.hub import ProviderMissing
from test_sbir import AGENT, company_documents, decide, export_of, file_of, firm, loaded, opened, put_file, read, reviewed, run_of, stop  # noqa: F401
from test_sbir_research import team  # noqa: F401
from test_sbir_setup_own import ALONE, own_action

BATCH, WF = "sbir-batch", "sbir-submission"
SOURCE = "solicitations and topics, written by the agencies and by whoever republished them"


def mine(h, name, ref, step, who="priya", wf=BATCH):
    """What the own action ``name`` shows ``who`` at ``step`` of ``ref``'s run."""
    run = run_of(h, ref, wf)
    got = context_actions.shown(h.engine, run, h.workflow(wf)[0].step(step), h.member(who), f"action:own.{name}")
    assert "not_shown" not in got, got
    return got


def theirs(h, name, ref, step, wf=BATCH):
    return h.pack.providers[name](h.engine, run_of(h, ref, wf), h.workflow(wf)[0].step(step), h.member(AGENT))


def by_ref(got):
    return {p["ref"]: p["text"] for p in got["parts"]}


def framed(text, source=SOURCE):
    return web_access.framed(source, text)


# ============================================================================================================ the month's topics
def test_each_topic_is_given_as_the_module_gives_it_and_the_redraft_s_parts_have_their_own_names(firm, monkeypatch):  # noqa: F811
    one = json.loads(export_of([("DEMO-DUP-1", "python tools " * 300)], number="DEMO-SOL-A"))[0]
    two = json.loads(export_of([("DEMO-DUP-1", "python tools"), ("DEMO-ONE-2", "python")], number="DEMO-SOL-B", program="STTR"))[0]
    one["solicitation_topics"][0]["subtopics"] = [{"subtopic_number": "a", "subtopic_title": "Pipelines", "subtopic_description": "Flow. " * 100}]
    ref = loaded(firm, monkeypatch, json.dumps([one, two]).encode())
    own_action(firm, "batch-topics")
    for step in ("review", "redo"):
        want = theirs(firm, "sbir-batch", ref, step)["topics"]
        got = by_ref(mine(firm, "batch-topics", ref, step))
        assert list(got) == [e["section"] for e in want] and (step == "review") != all(r.startswith("redo: ") for r in got)
        assert [framed(t) for t in got.values()] == [e["text"] for e in want]
    agent = mine(firm, "batch-topics", ref, "review", AGENT)
    assert all(p["text"].startswith("[UNTRUSTED CONTENT FROM THE WEB") and "Description: python" in p["text"] for p in agent["parts"])


def test_a_month_too_long_for_one_answer_is_cut_and_says_so(firm, monkeypatch):  # noqa: F811
    """It differs: the module gives every topic whole. An action gives a step 400,000 characters."""
    numbers = [f"DEMO-L-{n:03}" for n in range(60)]
    ref = loaded(firm, monkeypatch, export_of([(n, "python " * 1300) for n in numbers], ), max_topics=60)
    own_action(firm, "batch-topics")
    got = by_ref(mine(firm, "batch-topics", ref, "review"))
    assert list(got) == numbers                                                           # every topic is listed
    assert sum(map(len, got.values())) <= 380000
    assert all("(cut: the first" in t and len(t) > 7000 for t in list(got.values())[:50])   # the fifty the step works, an equal part each
    assert all(len(t) <= 600 for t in list(got.values())[50:])                             # past them, the head: they are listed as not assessed


# ============================================================================================================ the research
def test_the_topics_to_research_are_given_as_the_module_gives_them(team):  # noqa: F811
    ref = research.to_research(team)
    own_action(team, "research-topics")
    want = theirs(team, "sbir-research-topics", ref, "research")["topics"]
    got = by_ref(mine(team, "research-topics", ref, "research"))
    assert want and list(got) == [e["section"] for e in want]
    assert [framed(t) for t in got.values()] == [e["text"] for e in want]
    said = json.dumps(list(got.values())).casefold()
    assert not any(w in said for w in ('"fit', "strong", "possible", "recommended"))


def test_the_researcher_may_not_open_the_batch_and_is_given_none_of_it(team):  # noqa: F811
    """It differs, and is why no workflow can name it for the researcher (REBUILD.md): the action reads as whoever does the step."""
    ref = research.to_research(team)
    own_action(team, "research-topics")
    with pytest.raises(ProviderMissing):
        context_actions.shown(team.engine, run_of(team, ref, BATCH), team.workflow(BATCH)[0].step("research"), team.member(research.BOT),
                              "action:own.research-topics")


# ============================================================================================================ a submission
def test_the_submission_s_topic_is_given_as_the_module_gives_it_and_says_when_it_is_gone(firm):  # noqa: F811
    subs = sub_tests.accepted(firm)
    own_action(firm, "topic")
    for ref in subs.values():
        want = theirs(firm, "sbir-topic", ref, "fill", WF)
        got = mine(firm, "topic", ref, "fill", wf=WF)["sections"][0]["text"]
        assert want["found"] and framed(got) == want["topic"]
    ref = subs["DEMO-C01-01"]
    firm.db.records.update({"_id": read(firm, ref)["batch"]["reference"]}, {"$unset": {"data.snapshot": ""}})
    want = theirs(firm, "sbir-topic", ref, "fill", WF)
    got = mine(firm, "topic", ref, "fill", wf=WF)["sections"][0]["text"]
    assert not want["found"] and framed(got) == want["topic"]
