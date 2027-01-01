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


def sections(h, ref):
    return {s["title"]: s["text"] for s in mine(h, "kept-review", ref, "fill", wf=WF)["sections"]}


def unframed(text):
    return text.split("\n", 1)[1].rsplit("\n", 1)[0] if text.startswith("[UNTRUSTED") else text


def same_review(h, ref, want):
    got = sections(h, ref)
    assert got.pop("the month's review") == f"{want['key']} {want['title']}"
    keys = {k for k in want if k not in ("key", "title", "found", "whole")}
    assert set(got) == {k for k in keys if want[k]}
    for k, v in got.items():
        theirs_words = unframed(want[k])
        # (the module's whole review is the file's words as read, the own one the same words with each heading marked)
        assert [x for x in v.replace("#", "").split()] == [x for x in theirs_words.replace("#", "").split()], k


@pytest.mark.parametrize("markdown", ["plain", "no number"])
def test_a_submission_is_given_of_the_kept_review_what_the_module_gives(firm, markdown):  # noqa: F811
    words = sub_tests.REVIEW.format(pad="")
    if markdown == "no number":
        words = words.replace("DEMO-C01-01: Lantern tools", "Lantern tools (no number here)")
    want = sub_tests.own_review(firm, words, ("DEMO-C01-01", "DEMO-N02-01"))
    own_action(firm, "kept-review")
    for number, answer in want.items():
        ref = f"SbirPackage/{research.submission(firm, number)['id']}"
        same_review(firm, ref, answer)
    ref = f"SbirPackage/{research.submission(firm, 'DEMO-N02-01')['id']}"
    said = json.dumps(sections(firm, ref))
    assert "pelican" in said and (markdown == "no number" or ("heron" not in said and "walrus" not in said))
    agent = mine(firm, "kept-review", ref, "fill", AGENT, WF)["sections"]
    assert all(s["text"].startswith("[UNTRUSTED CONTENT FROM THE WEB") for s in agent) and "pelican" in json.dumps(agent)


def test_a_dropped_review_gives_nothing_and_so_does_one_that_rated_no_topic(firm):  # noqa: F811
    """It differs in the second: the module still gives a review that was kept with no topic rated."""
    want = sub_tests.own_review(firm, sub_tests.REVIEW.format(pad=""), bare=True)["DEMO-C01-01"]
    own_action(firm, "kept-review")
    ref = f"SbirPackage/{research.submission(firm, 'DEMO-C01-01')['id']}"
    assert want["found"] and sections(firm, ref) == {}


def test_a_batch_kept_closer_than_the_submission_gives_nothing(firm, monkeypatch):  # noqa: F811
    from test_sbir_limits import Firm
    subs = sub_tests.accepted(firm, ("DEMO-C01-01",))
    own_action(firm, "kept-review")
    ref = subs["DEMO-C01-01"]
    assert mine(firm, "kept-review", ref, "fill", AGENT, WF)["sections"]
    with acting.at_a_page(firm.member("priya")):
        Firm(firm, open=ref).keep("batch", read(firm, ref)["batch"]["reference"])
    assert mine(firm, "kept-review", ref, "fill", AGENT, WF)["sections"] == []
    assert sections(firm, ref) == {}   # nor is a person who is on the limit, whose answer is read by whoever opens the submission


def reword(h, ref, old, new):
    """The lead changes words in the batch's Word document."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(file_of(h, ref))) as was, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in was.infolist():
            data = was.read(item.filename)
            if item.filename == "word/document.xml":
                assert old.encode() in data
                data = data.replace(old.encode(), new.encode())
            zf.writestr(item, data)
    put_file(h, ref, out.getvalue())


@pytest.mark.parametrize("lead", ["as written", "reworded", "gone"])
def test_a_submission_is_given_its_topic_s_research_as_it_stands_in_the_document(team, lead):  # noqa: F811
    ref = research.researched(team)
    picked = research.rated(team, ref)
    if lead == "reworded":
        reword(team, ref, "Not established by the stand-in.", "The lead wrote this.")
    if lead == "gone":
        reword(team, ref, "Research from the web", "Notes")
    research.assign_topics(team, ref, {picked[0]: "ethan"})
    decide(team, "priya", ref, BATCH, "assign", "accept")
    sref = f"SbirPackage/{research.submission(team, picked[0])['id']}"
    own_action(team, "kept-review")
    want = research.brief(team, picked[0])
    got = sections(team, sref)
    assert ("research" in want) == (lead != "gone") == ("research" in got)
    assert ("The lead wrote this." in got.get("research", "")) == (lead == "reworded")
    if "research" in got:
        assert "NEVER evidence of what the company has done" in got["research"]
        assert "The questions it set itself" not in got["research"]
        theirs_words = unframed(want["research"]).replace("#", "").split()
        assert got["research"].replace("#", "").split() == theirs_words


# ============================================================================================================ the check
DOCUMENTS = [{"ref": "Document/doc-1", "key": "DOC-2", "number": "QP-7", "title": "A past proposal", "doc": "doc-1"}]
LINK = "https://topics.example/demo/doe-2027-01/c01-01"


@pytest.fixture
def checking(firm):  # noqa: F811
    ref = opened(firm)
    company_documents(firm)
    own_action(firm, "batch-topics")
    own_action(firm, "check-review")
    shown = mine(firm, "batch-topics", ref, "review", AGENT)
    return firm, ref, shown, [r["topic_number"] for r in read(firm, ref)["topics"]]


def both(checking, by, answer, read_pages=()):
    """The module's guard and the own check on one answer: ``(the module's problems, the own check's words or None)``."""
    h, ref, shown, _ = checking
    step = {"id": "review", "in_parts": {"over": "provider:sbir-batch.topics"}}
    ctx = {"run": {"record": ref, "id": run_of(h, ref, BATCH)["id"]}, "step": step, "by": {"id": by, "kind": h.member(by)["kind"]},
           "context": {"provider:sbir-kept-review": {"found": False}}, "sources": {"read": DOCUMENTS}}
    own = h.answer_refusal("check-review", by={"id": by, "kind": h.member(by)["kind"]}, answer=answer,
                           inputs={"action:own.batch-topics": shown}, read=list(read_pages), documents=DOCUMENTS)
    return h._lib.guards.review_draft(answer, ctx, h), own


GOOD = {"title": "A month", "body": f"Summary of [[DOC-2]] and [[QP-7]]. See {LINK}.", "gaps": ""}
BAD = {"headline": {"title": ""}, "two lines": {"title": "A\nmonth"}, "long headline": {"title": "x" * 201}, "no body": {"body": " "},
       "long gaps": {"gaps": "x" * 4001}, "long body": {"body": "x" * 30001}, "made up": {"body": "See https://made.example/up."},
       "not web": {"body": "See ftp://topics.example/x."}, "no such doc": {"body": "As [[DOC-9]] says."},
       "relative": {"body": "[here](/records/Document/1)"}, "picture": {"body": "![a](b)"}, "html": {"body": "<b>bold</b>"},
       "gaps address": {"gaps": "https://made.example/up"}, "headline address": {"title": "See https://made.example/up"}}


@pytest.mark.parametrize("why", [None, *BAD])
def test_an_agent_s_review_is_taken_and_refused_as_the_module_does(checking, why):
    want, got = both(checking, AGENT, {**GOOD, **BAD.get(why, {})})
    assert bool(want) == bool(got) == (why is not None), (want, got)


def test_a_page_it_opened_may_be_named(checking):
    answer = {**GOOD, "body": "See https://opened.example/page."}
    assert both(checking, AGENT, answer)[1]
    assert not both(checking, AGENT, answer, [{"url": "https://opened.example/page", "final": ""}])[1]


def lines(numbers, **change):
    return [change.get(n, f"{n} | possible | no | A reason.") for n in numbers]


@pytest.mark.parametrize("why", ["good", "none", "one missing", "unknown", "fit", "pursue", "reason", "long reason", "twice", "not a line"])
def test_a_person_s_lines_are_asked_as_the_module_asks_them(checking, why):
    numbers = checking[3]
    first = numbers[0]
    given = {"good": lines(numbers), "none": [], "one missing": lines(numbers[1:]), "unknown": lines(numbers) + ["X-1 | weak | no | r"],
             "fit": lines(numbers, **{first: f"{first} | great | no | r"}), "pursue": lines(numbers, **{first: f"{first} | weak | maybe | r"}),
             "reason": lines(numbers, **{first: f"{first} | weak | no | "}), "long reason": lines(numbers, **{first: f"{first} | weak | no | {'r' * 601}"}),
             "twice": lines(numbers) + lines([first]), "not a line": ["nothing"] + lines(numbers)}[why]
    want, got = both(checking, "priya", {**GOOD, "assessments": given})
    assert bool(want) == bool(got) == (why != "good"), (want, got)


def test_with_no_topics_shown_nothing_is_taken(checking):
    h = checking[0]
    got = h.answer_refusal("check-review", by={"id": AGENT, "kind": "agent"}, answer=GOOD, inputs={})
    assert got and "could not be shown" in got


def test_a_decision_is_not_its_business(checking):
    h = checking[0]
    assert h.answer_refusal("check-review", by={"id": "priya", "kind": "person"}, answer={"outcome": "accept"}, inputs={}) is None


# ============================================================================================================ the review, worked by them
def own_batch_workflow():
    wf = json.loads((MODULE / "workflows" / f"{BATCH}.json").read_text(encoding="utf-8"))
    swapped = 0
    for state in wf["state"]:
        for work in state.get("work", []):
            if work["id"] in ("review", "redo"):
                work["context"] = ["action:own.batch-topics" if c == "provider:sbir-batch" else c for c in work["context"]]
                work["in_parts"].update(over="action:own.batch-topics.parts", key="ref")
                swapped += 1
    assert swapped == 2
    return wf


@pytest.fixture
def working(firm):  # noqa: F811
    """The firm with the batch's workflow showing and checking the review by its own actions, and no guard of the module's."""
    h = firm
    own_action(h, "batch-topics")
    own_action(h, "check-review")
    skill = (MODULE / "skills" / "sbir-review.md").read_text(encoding="utf-8").replace("\nid: sbir-review\n", "\nid: sbir-review\ncheck: check-review\n")
    got = h.propose("skill", h.member(AUTHOR), skill)
    h.approve(h.member(APPROVER), "skill", "sbir-review", got["version"])
    got = h.propose_workflow(h.member(APPROVER), json.dumps(own_batch_workflow()))
    h.approve_workflow(h.member(APPROVER), BATCH, got["version"], alone=ALONE)
    return h


def test_the_analyst_works_the_review_and_the_redraft_topic_by_topic(working, monkeypatch):
    h = working
    monkeypatch.delitem(h.pack.guards, "sbir-review")
    ref = reviewed(h)
    assert stop(h, ref) == "to-keep"
    first = run_of(h, ref, BATCH)["steps"]["review"]["item"]
    names = lambda: [s["name"] for s in h.db.scratch.get(first)["sections"].values()]
    numbers = [r["topic_number"] for r in read(h, ref)["topics"]]
    assert set(names()) == set(numbers)
    decide(h, "priya", ref, BATCH, "look", "redraft", changes="Shorter.")
    run_all_local(h, log=quiet)
    assert stop(h, ref) == "to-keep-again"
    again = run_of(h, ref, BATCH)["steps"]["redo"]["item"]
    assert {s["name"] for s in h.db.scratch.get(again)["sections"].values()} >= {f"redo: {n}" for n in numbers}
    decide(h, "priya", ref, BATCH, "look-again", "keep-again")
    assert {r["fit"] for r in read(h, ref)["topics"]} <= {"strong", "possible", "weak"} and all(r.get("fit") for r in read(h, ref)["topics"])


def test_what_nova_will_take_out_of_the_notes_is_said_once(working, monkeypatch):
    h = working
    monkeypatch.delitem(h.pack.guards, "sbir-review")
    parts = h._lib.drafts._scripted_parts
    monkeypatch.setattr(h._lib.drafts, "_scripted_parts", lambda t, d: {**parts(t, d), "asks": "See https://made.example/up."})
    ref = reviewed(h)
    assert stop(h, ref) == "to-keep"                                    # the second answer is taken
    item = run_of(h, ref, BATCH)["steps"]["review"]["item"]
    refusals = [e for e in h.db.events.find({"subject": f"item:{item}"}) if "refused" in e["action"]]
    assert len(refusals) == 1, [e["action"] for e in h.db.events.find({"subject": f"item:{item}"})]


def test_the_redraft_s_notes_are_read_as_their_topic_s(checking):
    h, _ref, shown, numbers = checking
    note = {n: "x" for n in ("matches", "angle", "missing", "rules_out", "award", "fit", "recommend", "reason")}
    note["asks"] = "See https://made.example/up."
    got = h.answer_refusal("check-review", by={"id": AGENT, "kind": "agent"}, answer=GOOD, inputs={"action:own.batch-topics": shown},
                           documents=DOCUMENTS, kept=[{"section": f"redo: {numbers[0]}", "parts": note}])
    assert got and got.startswith("once: ") and numbers[0] in got
