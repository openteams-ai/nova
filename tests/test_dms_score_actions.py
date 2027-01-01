"""An organization's own workflow scoring a document package (#770): ``dms.start-score``, ``dms.save-score`` and the provider
``dms-scoring``. The package of ``tests/test_dms_scores.py``; everything is invented."""
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from builders import agent_writes as world
from builders.agent_writes import AGENT, SKILL
from conftest import M, private, set_access
from dmstree import read, ref
from nova import agent_writes, web_access
from nova.hub import Conflict, Denied, Invalid
from test_dms_scores import dlib, docs_of, dms, pkg  # noqa: F401 - dms and pkg are fixtures
from test_internet_isolation import internet_on  # noqa: F401 (a fixture)

WID = "scoring-a-bid"
CRITERIA = [{"name": "Technical merit", "asks": "Is the approach sound?", "weight": 2}, {"name": "The team", "asks": "Can they?", "weight": 1}]
PASSAGE = "DOC | 1. The Approach | The depot moves by rail, so no truck enters the harbour"


def work(wid, key, **over):
    params = {"score": "{{%s.score}}", "why": "{{%s.why}}", "passages": "{{%s.passages}}", "suggestions": "{{%s.suggestions}}",
              "agent": "{{%s.by_name}}", "by_kind": "{{%s.by_kind}}"}
    return {"id": wid, "title": "Score", "kind": "task", "skill": SKILL, "risk": "low", "context": ["provider:dms-scoring"],
            "subtasks": f"provider:{key}", "fields": [{"name": "score", "label": "Score", "type": "number"}, {"name": "why", "label": "Why", "type": "text"},
                                                      {"name": "passages", "label": "Passages", "type": "list"},
                                                      {"name": "suggestions", "label": "Suggestions", "type": "list"}],
            "save": {"id": f"save-{wid}", "title": "Save it", "action": "dms.save-score", "unread": True,
                     "params": {k: v % wid for k, v in params.items()}}, **over}


SENT = {"id": "drafting", "label": "Drafting", "work": [{"id": "send", "title": "Send", "kind": "task", "persons_only": True,
                                                         "fields": [{"name": "ok", "label": "Ok", "type": "string", "required": False}]}]}
TO_SCORING = {"id": "go", "from": "drafting", "to": "scoring"}


def flow(criteria=CRITERIA, checks=()):
    return json.dumps({"id": WID, "title": "Scoring a bid", "record": "DocumentPackage", "trigger": {}, "start": {"to": "drafting"}, "state": [
        SENT,
        {"id": "scoring", "label": "Scoring", "within": "drafting", "in_order": True, "work": [
            {"id": "begin", "title": "Begin", "kind": "automation", "action": "dms.start-score",
             "params": {"title": "First score", "criteria": json.dumps(criteria), "checks": json.dumps(list(checks))}},
            work("score", "dms-left-to-score")]},
        {"id": "read", "label": "Read", "within": "drafting", "work": [{"id": "read", "title": "Read the score", "kind": "task", "persons_only": True,
                                                  "context": ["score"], "fields": [{"name": "ok", "label": "Ok", "type": "string", "required": False}]}]},
        {"id": "done", "label": "Done", "terminal": True}],
        "edge": [TO_SCORING, {"id": "to-read", "from": "scoring", "to": "read"}, {"id": "finish", "from": "read", "to": "done"}]})


@pytest.fixture
def bid(dms, pkg, monkeypatch, internet_on):  # noqa: F811
    h = dms
    monkeypatch.setattr(h.pack, "internet", world.OUTSIDE, raising=False)
    monkeypatch.setattr(web_access, "states_for", lambda *a: frozenset())
    first = json.loads(flow())   # (who takes a step is said before a version about an agent that reads outside words is proposed)
    scoring = next(s for s in first["state"] if s["id"] == "scoring")["work"][1]
    del scoring["context"], scoring["save"]["unread"]
    world.in_force(h, json.dumps(first))
    people, agent = M(h, "sam")["roles"], M(h, AGENT)["roles"]
    set_access(h, WID, start=people, exits={"go": people, "score": agent, "to-read": agent, "finish": people})
    return h, pkg


def propose(h, source):
    try:
        world.in_force(h, source)
    except Invalid as e:
        raise AssertionError(e.problems) from None


def begun(h, pkg, source=None):
    propose(h, source or flow())
    run = h.engine.start(M(h, "sam"), WID, record=pkg)
    return answer(h, run, {}, who="sam", step="send")


def answer(h, run, body, who=AGENT, step="score"):
    item = next(i for i in h.db.items.find({"run_id": run["id"], "step_id": step}) if i["status"] in ("open", "claimed", "held"))["_id"]
    if who == AGENT:
        h.engine.claim(M(h, who), item)
    h.engine.complete(M(h, who), item, body)
    return h.engine.run(run["id"])


def held(h, pkg):
    return dlib(h).scores.assessment_of(read(h, pkg))


def good(h, pkg, score=4):
    key = h.key_of(docs_of(h, pkg)["Proposal"][0])
    return {"score": score, "why": "Sound.", "passages": [PASSAGE.replace("DOC", key)], "suggestions": []}


def test_an_agent_s_answers_are_kept_one_at_a_time_marked_unread_and_the_round_ends(bid):
    h, pkg = bid
    run = begun(h, pkg)
    now = held(h, pkg)["rounds"][-1]
    assert [c["name"] for c in now["criteria"]] == ["Technical merit", "The team"]
    run = answer(h, run, good(h, pkg))
    mark = agent_writes.mark_of(read(h, pkg))
    assert mark["by"] == M(h, AGENT)["name"] and (read(h, pkg)["meta"]["kept"]["outside"] is True)
    run = answer(h, run, good(h, pkg, 2))
    now = held(h, pkg)["rounds"][-1]
    assert [c["score"] for c in now["criteria"]] == [4, 2] and now["closed"]
    assert read(h, pkg)["score"].quantize(Decimal("0.1")) == Decimal("3.3")


@pytest.mark.parametrize("score", [0, 6, "good"])
def test_a_score_out_of_range_is_refused_and_nothing_is_written(bid, score):
    h, pkg = bid
    run = begun(h, pkg)
    before = read(h, pkg)
    step = h.workflow_of(run)[0].step("save-score")
    fake = {**run, "ctx": {"score": {"by": AGENT}}, "steps": {**run["steps"], "score": {"by": AGENT}}}
    save = dlib(h).scores.act_save_score
    with pytest.raises(ValueError, match="Technical merit: the score is"):
        save(h.engine, fake, step, {**good(h, pkg), "score": score}, h.engine.automation_actor(run))
    assert read(h, pkg) == before


def test_what_was_answered_has_to_be_what_is_next(bid):
    h, pkg = bid
    run = begun(h, pkg)
    step = h.workflow_of(run)[0].step("save-score")
    save = dlib(h).scores.act_save_score
    fake = {**run, "ctx": {"score": {"by": AGENT}}, "steps": {**run["steps"], "score": {"by": AGENT}}}
    for about in ("The team", "Cost"):
        with pytest.raises(ValueError, match="is not what is scored next"):
            save(h.engine, fake, step, {**good(h, pkg), "about": about}, h.engine.automation_actor(run))


def test_a_person_s_score_is_not_marked_and_no_agent_writes_over_it(bid):
    h, pkg = bid
    run = begun(h, pkg)
    step = h.workflow_of(run)[0].step("save-score")
    fake = {**run, "ctx": {"score": {"by": "sam"}}, "steps": {**run["steps"], "score": {"by": "sam"}}}
    dlib(h).scores.act_save_score(h.engine, fake, step, {**good(h, pkg, 5), "agent": "Sam", "by_kind": "person"},
                                  h.engine.automation_actor(run))
    assert agent_writes.mark_of(read(h, pkg)) is None and not (read(h, pkg).get("meta") or {}).get("kept")
    answer(h, run, good(h, pkg, 1))
    assert [c["score"] for c in held(h, pkg)["rounds"][-1]["criteria"]] == [5, 1]


def test_a_person_who_goes_on_with_no_score_ends_the_scoring(bid):
    h, pkg = bid
    run = begun(h, pkg)
    step = h.workflow_of(run)[0].step("save-score")
    fake = {**run, "ctx": {"score": {"by": "sam"}}, "steps": {**run["steps"], "score": {"by": "sam"}}}
    dlib(h).scores.act_save_score(h.engine, fake, step, {"agent": "Sam", "by_kind": "person"}, h.engine.automation_actor(run))
    got = held(h, pkg)
    assert got["note"].startswith("The reviewer agent did not finish") and got["rounds"][-1]["closed"]


@pytest.mark.parametrize("criteria, checks, words", [
    ([{"name": "A"}, {"name": "a "}], [], "Two criterions are named a"),
    ([{"name": f"c{i}"} for i in range(51)], [], "at most 50 criteria"),
    ([{"name": "x" * 201}], [], "at most 200 characters"),
    ([{"name": "A", "asks": "x" * 2001}], [], "more than 2000 characters"),
    ([{"name": "A", "weight": 0}], [], "from 1 to 100"),
    ([], [{"id": "one", "title": "T"}, {"id": "one", "title": "U"}], "Two check ids are named one"),
    ([], [], "say why there is no score")])
def test_a_round_is_bounded_and_names_its_rows_once(bid, criteria, checks, words):
    h, pkg = bid
    run = {"id": "run-made", "record": pkg}
    with pytest.raises(ValueError, match=words):
        dlib(h).scores.act_start_score(h.engine, run, None, {"criteria": criteria, "checks": checks}, h.engine.automation_actor(
            {**run, "workflow_id": WID, "version": 1, "title": "x", "started_by": "sam"}))
    assert not held(h, pkg)["rounds"]


def test_why_there_is_no_score_is_said(bid):
    h, pkg = bid
    run = {"id": "run-made", "workflow_id": WID, "version": 1, "title": "x", "record": pkg, "started_by": "sam"}
    got = dlib(h).scores.act_start_score(h.engine, run, None, {"note": "No profile names its criteria."}, h.engine.automation_actor(run))
    assert got["next"] == "" and held(h, pkg)["note"] == "No profile names its criteria."


@pytest.mark.parametrize("record", ["Document", ""])
def test_only_a_package_takes_a_score(bid, record):
    h, pkg = bid
    run = {"id": "run-made", "record": docs_of(h, pkg)["Proposal"][0] if record else ""}
    for act in (dlib(h).scores.act_start_score, dlib(h).scores.act_save_score):
        with pytest.raises(ValueError, match="Name the document package"):
            act(h.engine, run, None, {}, {"id": "x"})


def test_a_package_that_is_no_draft_takes_none(bid, monkeypatch):
    h, pkg = bid
    monkeypatch.setattr(agent_writes, "not_a_draft", lambda *a: "is locked")
    for act in (dlib(h).scores.act_start_score, dlib(h).scores.act_save_score):
        with pytest.raises(ValueError, match="it is locked"):
            act(h.engine, {"id": "run-made", "record": pkg}, None, {"criteria": CRITERIA}, {"id": "x"})


def test_a_document_whoever_scores_may_not_open_is_left_out_and_said(bid, monkeypatch):
    h, pkg = bid
    run = begun(h, pkg)
    step = h.workflow_of(run)[0].step("score")
    scores = dlib(h).scores
    costs = docs_of(h, pkg)["Costs"][0]
    monkeypatch.setattr(scores, "_may_read", lambda hub, member, r: r != costs)
    got = scores.provide_scoring(h.engine, run, step, M(h, AGENT))
    assert [d["title"] for d in got["documents"]] == ["Proposal"] and "A document you may not open was not shown." in got["not_shown"]
    assert got["criterion"] == "Technical merit" and "weight" not in json.dumps(got) and got["levels"]
    answer(h, run, good(h, pkg))
    assert "A document you may not open was not shown." in json.dumps(held(h, pkg)["rounds"][-1]["cut"])


def test_a_passage_of_a_document_the_answerer_may_not_open_is_not_looked_for(bid, monkeypatch):
    h, pkg = bid
    run = begun(h, pkg)
    scores = dlib(h).scores
    proposal = docs_of(h, pkg)["Proposal"][0]
    monkeypatch.setattr(scores, "_may_read", lambda hub, member, r: r != proposal)
    answer(h, run, good(h, pkg))
    first = held(h, pkg)["rounds"][-1]["criteria"][0]
    assert first["passages"] == [] and first["dropped"] == 1


def test_the_approver_reads_that_the_score_is_saved_unread(bid):
    h, _ = bid
    wid = world.in_force(h, flow())
    assert "saves an agent's score" in " ".join(agent_writes.told(h, h.workflow(wid)[0]))


def agents(h, run, by=AGENT):
    """The run as it is when ``by`` has answered the work that scores, and the step that saves it."""
    step = h.workflow_of(run)[0].step("save-score")
    return {**run, "ctx": {"score": {"by": by}}, "steps": {**run["steps"], "score": {"by": by}}}, step


def save_now(h, run, step, params):
    return dlib(h).scores.act_save_score(h.engine, run, step, params, h.engine.automation_actor(run))


@pytest.mark.parametrize("closed", ["assessment", "score_passages", "suggestions"])
def test_every_field_a_score_is_said_in_is_asked_who_may_read_it(bid, monkeypatch, closed):
    h, pkg = bid
    scores = dlib(h).scores
    assert scores.WRITES_FIELDS == ["assessment", *scores.SAID] == scores.act_start_score.into["DocumentPackage"]
    assert h.pack.unread["dms.save-score"]["into"] == {"DocumentPackage": scores.WRITES_FIELDS}
    run = begun(h, pkg)
    fake, step = agents(h, run)
    shown = docs_of(h, pkg)["Proposal"][0]
    monkeypatch.setattr(h.engine, "sources_shown", lambda run, sid: [{"ref": shown}])
    monkeypatch.setattr(scores.flows, "lets", lambda hub, sources, target, fields=(), **kw: closed not in fields)
    before = read(h, pkg)
    with pytest.raises(ValueError, match="Not everybody who may open"):
        save_now(h, fake, step, good(h, pkg))
    with pytest.raises(ValueError, match="Not everybody who may open"):   # (the round's start too, by what its parameters quote)
        scores.act_start_score(h.engine, fake, SimpleNamespace(params={"title": "{{score.why}}"}), {"criteria": CRITERIA},
                               h.engine.automation_actor(run))
    assert read(h, pkg) == before


def test_a_write_made_between_the_read_and_the_write_is_read_again_and_nothing_is_lost(bid, monkeypatch):
    h, pkg = bid
    run = begun(h, pkg)
    fake, step = agents(h, run)
    scores = dlib(h).scores
    real, calls = scores.sort_answer, []

    def between(*a):
        if not calls:
            h.update_record(M(h, "sam"), pkg, {"title": "Harbour bid, renamed"})
        calls.append(1)
        return real(*a)
    monkeypatch.setattr(scores, "sort_answer", between)
    save_now(h, fake, step, good(h, pkg))
    assert len(calls) == 2 and held(h, pkg)["rounds"][-1]["criteria"][0]["score"] == 4


def test_another_s_score_saved_meanwhile_stands_and_this_one_is_refused_in_words(bid, monkeypatch):
    h, pkg = bid
    run = begun(h, pkg)
    fake, step = agents(h, run)
    scores = dlib(h).scores
    real_open, real_save, reads = scores._open_package, scores.save_answer, []

    def meanwhile(hub, r):   # another's answer is there when the package is read again
        reads.append(1)
        if len(reads) == 2:
            real_save(h, h.engine.automation_actor(run), pkg, score=2, by="Sam", run_id=run["id"])
        return real_open(hub, r)

    def clash(*a, **kw):
        raise Conflict("changed meanwhile")
    monkeypatch.setattr(scores, "_open_package", meanwhile)
    monkeypatch.setattr(scores, "save_answer", clash)
    with pytest.raises(ValueError, match="Technical merit was answered meanwhile"):
        save_now(h, fake, step, good(h, pkg))
    assert len(reads) == 2


def test_a_refusal_of_the_write_is_said_as_it_is_and_nothing_is_written(bid, monkeypatch):
    h, pkg = bid
    run = begun(h, pkg)
    fake, step = agents(h, run)

    def no(*a, **kw):
        raise Denied("not yours to change")
    before = read(h, pkg)
    monkeypatch.setattr(h, "update_record", no)
    with pytest.raises(Denied):
        save_now(h, fake, step, good(h, pkg))
    assert read(h, pkg) == before


def test_what_went_wrong_is_told_to_the_run_and_not_on_the_package(bid, monkeypatch):
    h, pkg = bid
    run = begun(h, pkg)
    fake, step = agents(h, run)

    def fail(*a, **kw):
        raise RuntimeError("a secret word")
    monkeypatch.setattr(dlib(h).scores, "sort_answer", fail)
    got = save_now(h, fake, step, good(h, pkg))
    assert "a secret word" in got["summary"] and "a secret word" not in json.dumps(read(h, pkg), default=str)
    assert held(h, pkg)["note"] == "The scoring stopped, because something in Nova went wrong."


@pytest.mark.parametrize("by_kind", ["person", "agent", ""])
def test_the_scorer_is_who_nova_says_answered_whatever_the_step_types(bid, by_kind):
    h, pkg = bid
    run = begun(h, pkg)
    fake, step = agents(h, run)
    save_now(h, fake, step, {**good(h, pkg), "agent": "Sam", "by_kind": by_kind})
    assert held(h, pkg)["rounds"][-1]["by"] == M(h, AGENT)["name"] and agent_writes.mark_of(read(h, pkg))["by"] == M(h, AGENT)["name"]


def test_a_person_s_answer_is_theirs_by_name_unless_the_step_says_it_is_an_agent_s(bid):
    h, pkg = bid
    run = begun(h, pkg)
    fake, step = agents(h, run, "sam")
    save_now(h, fake, step, {**good(h, pkg), "agent": "Somebody else", "by_kind": "agent"})
    assert held(h, pkg)["rounds"][-1]["by"] == M(h, "sam")["name"] and agent_writes.mark_of(read(h, pkg))


def test_with_nobody_known_only_what_everybody_who_opens_the_package_may_read_is_looked_in(bid, monkeypatch):
    h, pkg = bid
    run = begun(h, pkg)
    fake, step = agents(h, run, None)
    scores = dlib(h).scores
    proposal = docs_of(h, pkg)["Proposal"][0]
    monkeypatch.setattr(scores.flows, "lets", lambda hub, sources, target, fields=(), **kw: proposal not in sources)
    save_now(h, fake, step, good(h, pkg))
    first = held(h, pkg)["rounds"][-1]["criteria"][0]
    assert first["passages"] == [] and first["dropped"] == 1 and agent_writes.mark_of(read(h, pkg))


def test_all_a_round_asks_is_bounded(bid):
    h, pkg = bid
    run = {"id": "run-made", "record": pkg}
    checks = [{"id": f"c{i}", "title": f"Check {i}", "asks": "x" * 40000} for i in range(6)]
    with pytest.raises(ValueError, match="at most 200000 characters"):
        dlib(h).scores.act_start_score(h.engine, run, None, {"checks": checks}, {"id": "x"})
    assert not held(h, pkg)["rounds"]
