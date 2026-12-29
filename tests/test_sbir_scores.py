"""The reviewer agent (#477): a filled submission scored by the agency's own criteria before its SME reads it. What it is given to score by
(and what it is never given), what it may answer, what is kept of it, and that a submission goes on whatever is missing.

After the first score the analyst agent makes the changes it may, once, and the criteria are scored again.

The firm, its people, the invented web and the stand-in models are those of ``test_sbir_dossier``. Everything is invented."""
import io
import json
import zipfile
from datetime import timedelta

import pytest

from conftest import item_for, quiet, snapshot_onto
from dmslib import filecomments
from nova import web_access
from nova.agents.runner import AgentRunner, LocalClient, run_all_local
from nova.fields import ONCE
from nova.hub import Denied, HubError, Invalid
from nova.models import build_prompt
from test_sbir import AGENT, NOON, MODULE, WF, decide, firm, package_docs, read, run_of, settings_with, web  # noqa: F401
from test_sbir_dossier import started, team  # noqa: F401
from test_sbir_submission import fill_loop, running, settle, stage, to_review
from test_web import call, token

REVIEWER, AGAIN = "sbir-reviewer", "score-again"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DOCUMENTS, NEXT = "provider:sbir-scoring-documents", "provider:sbir-scoring-next"
CLAIM = "We ran the workflow engine for a client for six years. The rate is $95 an hour, and it starts in March."
CRITERIA = [{"phase": "I", "order": 1, "name": "Technical merit", "asks": "Is the approach sound, and is it new?"},
            {"phase": "I", "order": 2, "name": "The team", "asks": "Can the people named do the work?"}]


def profile(h, ref, criteria, **more):
    """An approved profile of the submission's solicitation, as the lead leaves one."""
    number = read(h, ref).get("solicitation_number")
    if not number:
        h.records.update("SbirPackage", ref.split("/", 1)[1], {**read(h, ref), "solicitation_number": "DEMO-2027-01"})
        number = "DEMO-2027-01"
    made = {"solicitation_number": number, "title": "An invented solicitation", "status": "in-force", "criteria": criteria,
            "sections": [{"phase": "I", "order": 1, "heading": "Work plan", "guidance": "Say what each month delivers."}], **more}
    have = h.records.search("SbirSolicitation", limit=None)
    if have:
        return h.records.update("SbirSolicitation", have[0]["id"], {**have[0], **made})
    att = h.add_file(h.member("priya"), "SbirSolicitation", b"Solicitation text.", "solicitation.txt", "text/plain")
    rec = h.create_record(h.member("priya"), "SbirSolicitation", {"solicitation_number": number, "keeper": "priya", "file": att})
    return h.records.update("SbirSolicitation", rec["id"], {**h.records.read("SbirSolicitation", rec["id"]), **made})


def dms(h):
    return next(m.module for m in h.pack.modules if m.id == "dms").lib


def engine_project(h):
    """The key of the company document the planted statement cites: it says twelve months."""
    return next(h.key_of(f"Document/{d['id']}") for d in h.records.search("Document", limit=None) if d["title"].startswith("Past performance: Scientific"))


def alone(h, who):
    """One agent works its inbox once, and no other does."""
    return AgentRunner(LocalClient(h, who), h.models, quiet).work_once()


def _build(h):
    ref = started(h, fielded=True)
    cover_sheet = package_docs(h, ref)["Cover sheet"]   # the planted statement, written as the analyst's before it fills the rest: the workbook it fills says a rate of 85
    dms(h).package_fields.fill_document(h, h.member("ethan"), cover_sheet, read(h, cover_sheet), {"abstract": CLAIM}, source={"abstract": [engine_project(h)]}, by="SBIR analyst agent")
    for _ in range(20):
        if stage(h, ref) == "filling":
            break
        alone(h, AGENT)
    else:
        raise AssertionError(f"it is not being filled: {stage(h, ref)}")
    profile(h, ref, CRITERIA)
    h._create_member(h.member("sophie"), {"id": REVIEWER, "kind": "agent", "name": "SBIR reviewer agent", "sponsor": "sophie", "roles": [REVIEWER],
                                           "profile": {"model": "standin", "max_risk": "low", "skills": ["sbir-reviewer"]}})
    h.db.members.set(AGENT, {"profile": {"model": "standin", "max_risk": "low", "skills": ["sbir-review", "sbir-dossier", "sbir-fill", "sbir-improve"]}})
    space = next(s for s in h.records.search("Space", limit=None) if s["name"] == "SBIR Documents")   # the fixture's own list of groups has no reviewer
    h.records.update("Space", space["id"], {**space, "reach_roles": [*space["reach_roles"], REVIEWER]})
    return ref


@pytest.fixture
def filled(team, monkeypatch):  # noqa: F811
    """A submission researched and about to be filled by the analyst agent, its solicitation's criteria approved, and the reviewer agent, another agent."""
    ref = snapshot_onto(team, "sbir:sbir-scores", _build)
    team.engine._now = NOON
    team.ref = ref
    return team


def S(h):
    return h._lib.scores


def lib(h):
    return dms(h).scores


def held(h):
    return lib(h).assessment_of(read(h, h.ref))


def begin(h):
    """The analyst fills what is left, and the workflow sees whether to score it."""
    for _ in range(10):
        if stage(h, h.ref) != "filling":
            return
        alone(h, AGENT)
    raise AssertionError("the fill never ended")


def walk(h, rounds=30):
    """Let the agents work until the SME has the submission. Bounded."""
    return fill_loop(h, h.ref, rounds)


def watch(h, monkeypatch, change=None):
    """Every context the reviewer is given, in order, with the prompt a model would be sent; ``change(ctx, answer)`` changes its answers."""
    seen = []
    for name in ("sbir-reviewer", "research:sbir-reviewer"):
        inner = h.pack.standins[name]

        def put(ctx, inner=inner, name=name):
            seen.append((name, ctx, str(build_prompt(h.member(REVIEWER), ctx)) if not name.startswith("research:") else ""))
            out = inner(ctx)
            return {**out, "answer": change(ctx, out["answer"])} if change and "answer" in out else out
        monkeypatch.setitem(h.pack.standins, name, put)
    return seen


def better(h, change="Say it in fewer words.", place="abstract", kind="better"):
    """A suggestion the analyst agent may act on: at a field it filled."""
    return f"{cover(h)} | {place} | {kind} | some | agent | {change}"


def cover(h):
    return h.key_of(package_docs(h, h.ref)["Cover sheet"])


def at(h, sid):
    """The context the hub's own guard is given for the reviewer's answer to the thing that is next."""
    return {"run": {"record": h.ref}, "by": {"id": REVIEWER, "kind": "agent"}, "step": sid}


# ------------------------------------------------------------------------------------------------ the whole path
def test_each_criterion_is_scored_and_each_check_made_before_the_sme_has_it(filled, monkeypatch):
    h = filled
    seen = watch(h, monkeypatch)
    begin(h)
    run = walk(h)
    (one,) = held(h)["rounds"]
    assert [(c["name"], c["score"], c["weight"]) for c in one["criteria"]] == [("Technical merit", 3, 3), ("The team", 3, 2)] and one["closed"]
    assert "this organization's own" in one["said"] and one["by"] == "SBIR reviewer agent" and lib(h).total(one) == ("3.0", 2)
    assert all(c["passages"] for c in one["criteria"]) and [c["done"] for c in one["checks"]] == [True] * 3
    assert [c["id"] for c in one["checks"]] == ["claims-1", "agree", "rules"]
    assert held(h)["suggestions"] and all(s["document"] in package_docs(h, h.ref).values() for s in held(h)["suggestions"])
    work = [c["context"][NEXT] for name, c, _ in seen if name == "sbir-reviewer"]
    assert [w.get("criterion") or w["check"] for w in work] == ["Technical merit", "The team", "What the submission says of the company",
                                                                 S(h).TITLES["agree"], S(h).TITLES["rules"]]
    assert {s["who"] for s in held(h)["suggestions"]} == {"person"} and run["steps"]["improve"]["state"] == "skipped"        # they are on a field Nova copied: no agent's to change
    assert read(h, h.ref)["status"] == "drafting"                                               # it moved nothing


# ------------------------------------------------------------------------------------------------ the score is blind
def test_the_score_is_given_nothing_but_the_documents_the_topic_the_solicitation_and_one_criterion(filled, monkeypatch):
    h = filled
    secrets = {"research": "RESEARCH-ONLY words of the notes", "company": "COMPANY-ONLY words of a past project", "fill": "FILL-ONLY gaps the analyst named"}
    monkeypatch.setitem(h.pack.providers, "sbir-dossier", lambda *a: {"found": True, "text": secrets["research"]})
    pkg = read(h, h.ref)
    h.records.update("SbirPackage", h.ref.split("/", 1)[1], {**pkg, "dossier_note": secrets["research"], "reason": secrets["company"]})
    at_ = package_docs(h, h.ref)["Cover sheet"]
    dms(h).package_fields.fill_document(h, h.member("ethan"), at_, read(h, at_), {}, by="SBIR analyst agent", notes=[{"keys": ["abstract"], "text": secrets["fill"]}])
    WHY = "FIRST-SCORE-ONLY words of the reviewer"
    seen = watch(h, monkeypatch, lambda ctx, a: {**a, "why": WHY, "suggestions": [better(h, "ADVICE-ONLY words")]})
    inner = h.pack.standins["sbir-improve"]
    monkeypatch.setitem(h.pack.standins, "sbir-improve", lambda ctx: (a := inner(ctx), a["answer"].update(done=["1 | done | DONE-ONLY words"]), a)[2])
    begin(h)
    walk(h)
    assert len(held(h)["rounds"]) == 2 and any(r["why"] == WHY for r in held(h)["rounds"][0]["criteria"]) and held(h)["suggestions"][0]["done"] == "DONE-ONLY words"
    scoring = [(c, p) for name, c, p in seen if DOCUMENTS in c["context"]]
    assert len(scoring) == 4                                                                    # two criteria, twice
    names = {"Technical merit", "The team"}
    for ctx, prompt in scoring:
        assert set(ctx["context"]) == {DOCUMENTS, NEXT} and not ctx.get("tools")
        assert set(ctx["context"][DOCUMENTS]) == {"documents", "topic", "solicitation", "levels", "not_shown"} and set(ctx["context"][NEXT]) == {"found", "criterion", "asks"}
        for word in (*secrets.values(), WHY, "ADVICE-ONLY", "DONE-ONLY", *(names - {ctx["context"][NEXT]["criterion"]})):
            assert word not in prompt, word
        assert "Technical abstract" in prompt and "DEMO-C01-01" in prompt and "Say what each month delivers." in prompt and "weight" not in str(ctx["context"][NEXT])
        for title in ("Capability statement", "Past performance"):
            assert title not in prompt
    given = [{**c["context"], DOCUMENTS: {k: v for k, v in c["context"][DOCUMENTS].items() if k != "documents"}} for c, _ in scoring]
    assert given[:2] == given[2:]                                                                # the second time it is given just what it was the first, but for the changed documents
    checks = [p for name, c, p in seen if name == "sbir-reviewer" and DOCUMENTS not in c["context"]]
    assert checks and all(secrets["research"] in p for p in checks)                             # the checks do have the research: the marker is a real one


def test_the_step_that_scores_has_no_tool_and_the_one_that_checks_reads_the_companys_documents(filled, monkeypatch):
    h = filled
    seen = watch(h, monkeypatch)
    begin(h)
    walk(h)
    reading = [c for name, c, _ in seen if name.startswith("research:")]
    assert reading and all("sources_search" in c["tools"] and not {t for t in c["tools"] if t.startswith("web_")} for c in reading)
    assert all(NEXT in c["context"] and DOCUMENTS not in c["context"] for c in reading)
    assert h.is_web_agent(h.member(REVIEWER))                                            # the isolation holds for it, and no step gives it a web tool


# ------------------------------------------------------------------------------------------------ what it may answer
def test_a_score_that_is_none_is_refused_and_a_quote_or_place_that_is_not_there_once(filled):
    h = filled
    begin(h)
    k, guard = cover(h), h.pack.guards["sbir-reviewer"]
    text = next(x for d in lib(h).read_package(h, h.ref) if d["key"] == k for x in S(h)._lines_of({"words": lib(h).words_of(d)}))
    good = {"score": 3, "why": "No numbers.", "passages": [f"{k} | | {text}"], "suggestions": [f"{k} | abstract | better | some | agent | Add a number."]}
    assert guard(good, at(h, "score"), h) == []
    assert guard({**good, "score": 7}, at(h, "score"), h) == [lib(h).score_problem(7)] and lib(h).score_problem(7)            # refused each time, not once
    for bad, said in (({"passages": [f"{k} | | We have won forty awards already"]}, "is not in"), ({"suggestions": [f"{k} | The Budget | better | some | agent | x y z"]}, "no heading or field"),
                      ({"why": " "}, "what keeps the score"), ({"passages": []}, "quote at least one")):
        got = guard({**good, **bad}, at(h, "score"), h)
        assert len(got) == 1 and got[0].startswith(ONCE) and said in got[0], bad
    person = {**at(h, "score"), "by": {"id": "ethan", "kind": "person"}}
    assert guard({}, person, h) == [] and guard({"score": 9}, person, h) == []


def test_what_is_still_wrong_when_it_is_saved_is_left_out_and_counted(filled, monkeypatch):
    h = filled
    k = cover(h)
    watch(h, monkeypatch, lambda ctx, a: {**a, "passages": [*a.get("passages", []), f"{k} | | We have won forty awards already"],
                                            "suggestions": [f"{k} | The Budget | wrong | level | agent | Say so."]} if ctx["context"][NEXT].get("criterion") else a)
    begin(h)
    walk(h)
    (one,) = held(h)["rounds"]
    assert [(c["score"], len(c["passages"]), c["dropped"]) for c in one["criteria"]] == [(3, 1, 2)] * 2 and held(h)["suggestions"] == []


# ------------------------------------------------------------------------------------------------ what the checks are made on
def test_a_wrong_claim_a_mismatch_and_a_broken_limit_are_each_in_front_of_the_check_that_looks_for_them(filled, monkeypatch):
    """The planted faults reach the reviewer in the check made for them, and what it says of each is kept as wrong, first, at its place. (That a real model
    sees them is not a test's to say: this one's answers are written here.)"""
    h = filled
    docs, company = package_docs(h, h.ref), engine_project(h)
    monkeypatch.setattr(dms(h).package_fields, "limit_problems", lambda hub, rec, member=None, **_: (["Cover sheet: 3 pages, and the limit is 2"], []))
    k, w = cover(h), h.key_of(docs["Cost workbook"])

    def find(ctx, a):
        now = ctx["context"][NEXT]
        out = []
        if f"[{k}, field abstract, written from {company}]\n{CLAIM}" in (now.get("statements") or ""):
            out.append(f"{k} | abstract | wrong | level | agent | {company} says twelve months, not six years.")
        if now.get("what", "").startswith("Compare the documents with each other") and "$95" in str(now["documents"]) and w in str(now["documents"]):
            out.append(f"{k} | abstract | wrong | some | agent | The workbook ({w}) gives another rate.")
        if "Cover sheet: 3 pages, and the limit is 2" in (now.get("counted") or []):
            out.append(f"{k} | abstract | wrong | some | person | It is a page over the limit.")
        return {**a, "suggestions": out} if now.get("check") else a
    watch(h, monkeypatch, find)
    begin(h)
    walk(h)
    got = [s for s in held(h)["suggestions"] if s["wrong"]]
    assert [s["change"].split()[-1] for s in got] == ["years.", "rate.", "limit."] and held(h)["suggestions"][:3] == got and all(s["field"] == "abstract" for s in got)
    assert [s["who"] for s in got] == ["agent", "agent", "person"] and [s["state"] for s in got] == ["done", "open", "open"]


def test_statements_are_the_agents_own_in_pieces_with_the_ones_that_cite_a_document_first(filled, monkeypatch):
    h = filled
    docs = package_docs(h, h.ref)
    begin(h)
    (piece,), left = S(h).statements(h, h.ref)
    assert (piece[0]["field"], piece[0]["words"], piece[0]["cites"]) == ("abstract", CLAIM, engine_project(h)) and left == 0
    assert {r["field"]: r["cites"] for r in piece[1:]} == {"rate": "no document", "start": "no document", "pi_name": "no document"}   # not what Nova copied (the topic, the agency)
    ref = docs["Cover sheet"]
    monkeypatch.setattr(dms(h).package_fields, "still_filled", lambda hub, r, d: {f"f{n}": {"by": "SBIR analyst agent", "from": "DOC-7" if n == 11 else ""} for n in range(12)} if r == ref else {})
    monkeypatch.setattr(lib(h), "agent_fields", lambda hub, r, d: {f"f{n}": "x" * 2500 for n in range(12)} if r == ref else {})
    pieces, left = S(h).statements(h, h.ref)
    assert pieces[0][0]["field"] == "f11" and [len(p) for p in pieces] == [3, 3, 3, 3] and left == 0
    monkeypatch.setattr(S(h), "MAX_PIECES", 2)
    assert S(h).statements(h, h.ref)[1] == 6
    walk(h)
    assert "What 6 more fields say was not checked against the company's documents." in held(h)["rounds"][0]["cut"]


def test_documents_left_blank_have_a_check_of_their_own(filled, monkeypatch):
    h = filled
    inner = dms(h).package_fields.package_documents
    monkeypatch.setattr(dms(h).package_fields, "package_documents", lambda hub, r: [
        (x, {**d, "left_blank": "intentionally left blank", "blank_because": "No partner takes part.", "needed_when": "When a partner takes part."} if d["title"] == "Cost workbook" else d)
        for x, d in inner(hub, r)])
    assert [c["id"] for c in S(h).checks_for(h, h.ref)] == ["claims-1", "agree", "rules", "blanks"]
    monkeypatch.setattr(lib(h), "next_of", lambda rec: {"check": {"id": "blanks", "title": "t"}, "at": 4, "of": 4})
    run = begin_run(h)
    assert [d["title"] for d in S(h).provide_documents(h.engine, run, None, None)["documents"]] == ["Cover sheet"]        # what is not sent is not scored
    got = S(h).provide_next(h.engine, run, None, None)
    assert "No partner takes part." in str(got["documents"])
    assert got["left_blank"][0]["because"] == "No partner takes part." and got["left_blank"][0]["needed_when"] == "When a partner takes part." and "solicitation" in got


def begin_run(h):
    begin(h)
    return run_of(h, h.ref, WF)


# ------------------------------------------------------------------------------------------------ what fits
def test_what_does_not_fit_the_models_window_is_cut_and_said_on_the_page(filled, monkeypatch):
    h = filled
    step, run = h.workflow(WF)[0].step("score"), begin_run(h)
    whole = S(h).provide_documents(h.engine, run, step, h.member(REVIEWER))
    assert whole["not_shown"] == [] and "(cut:" not in str(whole["documents"])
    rest = len(json.dumps({k: whole[k] for k in ("topic", "solicitation", "levels")}, indent=1))
    monkeypatch.setattr(h._lib.solicitation, "_room", lambda *a: rest + S(h).KEPT_FREE + 1500)
    got = S(h).provide_documents(h.engine, run, step, h.member(REVIEWER))
    assert len(json.dumps(got["documents"], indent=1)) <= 1500 + 200 and got["not_shown"] and all("were read." in w for w in got["not_shown"])
    walk(h)
    kept = [c for c in held(h)["rounds"][0]["cut"] if isinstance(c, dict)]                       # each with its document, which only who may open it is told of
    assert len(kept) >= len(got["not_shown"]) and {c["document"] for c in kept} <= set(package_docs(h, h.ref).values()) and all("were read." in c["said"] for c in kept)


def test_what_the_solicitation_asks_is_cut_past_its_cap_and_said(filled, monkeypatch):
    h = filled
    monkeypatch.setattr(S(h), "RULES_CAP", 60)
    said = S(h).rules_of(h, read(h, h.ref))
    assert S(h).rules_of(h, {**read(h, h.ref), "phase": "BOTH"}) == said     # a topic of both phases: what is asked of Phase I
    text, cut = said
    assert "(cut:" in text and "Only the first part" in cut
    assert S(h).provide_documents(h.engine, begin_run(h), None, None)["not_shown"] == [cut]


# ------------------------------------------------------------------------------------------------ it goes on whatever is missing
def note(h):
    return held(h)["note"]


def test_with_no_reviewer_agent_it_goes_straight_to_the_sme_and_says_so(filled):
    h = filled
    h.db.members.set(REVIEWER, {"status": "inactive"})
    begin(h)
    run = walk(h, rounds=1)
    assert not h.db.items.find_one({"run_id": run["id"], "step_id": {"$in": ["score", "verify", "improve", "rescore"]}}) and run["status"] == "running"
    said = [t for s in h.record_journey(h.member("ethan"), h.ref)["stages"] for ln in s["lines"] if ln["kind"] == "work" for t in [ln.get("title")]]
    assert not [t for t in said if "criterion" in str(t) or "check" in str(t)], said           # and its History does not say anything was scored
    assert note(h).startswith("No score was made: no agent here can do it") and held(h)["rounds"] == []


def test_the_analyst_that_filled_it_does_not_score_it(filled):
    h = filled
    step = h.workflow(WF)[0].step("score")
    assert [a["id"] for a in h.engine.agents_that_could(step)] == [REVIEWER]                    # not the analyst agent, whose documents these are


@pytest.mark.parametrize("given", [{}, {"score": 9}])
def test_a_reviewer_that_gives_up_hands_the_step_to_the_sme(filled, monkeypatch, given):
    h = filled
    monkeypatch.setitem(h.pack.standins, "sbir-reviewer", lambda ctx: {"answer": {}, "escalate": True, "reason": "It is shown no documents."})
    begin(h)
    run_all_local(h, log=quiet)
    iid = item_for(h, run_of(h, h.ref, WF), "score")
    assert h.db.items.get(iid)["assignee"] == "ethan"
    h.engine.complete(h.member("ethan"), iid, given)
    walk(h, rounds=1)
    assert note(h).startswith("The reviewer agent did not finish its scoring, and Ethan") and lib(h).open_round(read(h, h.ref)) is None


def test_with_no_criteria_there_are_suggestions_and_no_score(filled):
    h = filled
    profile(h, h.ref, [])
    begin(h)
    walk(h)
    (one,) = held(h)["rounds"]
    assert one["criteria"] == [] and all(c["done"] for c in one["checks"]) and lib(h).total(one) == ("", 0)
    assert note(h) == "There is no score, only suggestions: the solicitation has no approved profile that names its criteria."


def test_settings_that_cannot_be_read_are_a_reason_and_not_a_failure(filled):
    h = filled
    settings_with(h, criteria_weights="heavy")
    begin(h)
    walk(h)
    assert held(h)["rounds"][0]["criteria"] == [] and "criteria_weights is a list of whole numbers" in note(h)


def test_a_person_who_takes_a_late_agents_step_sends_it_on_with_what_there_is(filled):
    h = filled
    begin(h)
    run = run_of(h, h.ref, WF)
    iid, sme = item_for(h, run, "score"), h.member("ethan")
    with pytest.raises(Denied):
        h.engine.take_over(sme, iid, "I go on.")                                                # not late yet: it is the agent's
    h.engine._now = NOON + timedelta(hours=30)
    h.engine.tick(h.engine._now)
    notice = h.db.items.find_one({"kind": "notice", "escalates": iid, "assignee": {"$in": ["ethan", None]}})
    h.engine.take_over(sme, notice["_id"], "I go on.")
    h.engine.complete(sme, iid, {})
    walk(h, rounds=1)
    assert "did not finish its scoring" in note(h) and "Not finished: Technical merit, The team" in held(h)["rounds"][0]["note"]
    assert lib(h).open_round(read(h, h.ref)) is None


def test_a_submission_that_has_a_score_is_not_scored_again_by_itself(filled):
    h = filled
    begin(h)
    walk(h)
    act, run = h.pack.actions["sbir.start-scoring"], run_of(h, h.ref, WF)
    who = h.engine.automation_actor(run)
    assert act(h.engine, run, None, {}, who) == {"next": "", "summary": "It has its score already."}
    assert act(h.engine, run, None, {"after_changes": True}, who)["next"] == "" and len(held(h)["rounds"]) == 1    # nothing was changed
    assert act(h.engine, run, None, {"again": True}, who)["next"] == "score" and [r["title"] for r in held(h)["rounds"]] == ["First score", "Score 2"]


def test_the_second_score_stands_beside_the_first_and_what_went_down_is_said(filled, monkeypatch):
    h = filled
    marks = iter([4, 4, 5, 2])
    watch(h, monkeypatch, lambda ctx, a: {**a, "score": next(marks), "suggestions": [better(h)]} if ctx["context"][NEXT].get("criterion") else a)
    begin(h)
    walk(h)
    first, second = held(h)["rounds"]
    assert [[c["score"] for c in r["criteria"]] for r in (first, second)] == [[4, 4], [5, 2]] and second["title"] == "After the changes" and second["checks"] == []
    assert lib(h).went_down(held(h)) == ["The team went down, from 4 to 2."]


def test_open_suggestions_are_left_in_the_documents_in_the_reviewers_name(filled):
    h = filled
    begin(h)
    walk(h)
    data, name = h.db.get_file(read(h, held(h)["suggestions"][0]["document"])["file"]["blob"])[0], "xlsx"
    said = [c["text"] for c in filecomments.comments_in(data, name) if c["author"] == "SBIR reviewer agent"]
    assert len(held(h)["suggestions"]) >= 1 and all(s["commented"] for s in held(h)["suggestions"]) and "Say more on Technical merit." in str(said)


def test_the_submissions_page_shows_its_sme_the_score_and_the_suggestions_as_an_estimate(filled, web):  # noqa: F811
    h = filled
    begin(h)
    walk(h)
    (status, first), (again, html) = [call(web, "GET", f"/records/{h.ref}{tab}", token(h, "ethan"))[:2] for tab in ("", "?tab=screen-agent-review")]
    assert status == again == 200 and '3.0 <span class="unit">of 5</span>' in first and "Technical merit" not in first
    assert "An agent&#x27;s estimate, not a prediction" in html and "Technical merit" in html and "scope=colgroup>Suggestions</th>" in html
    assert "<h2>Score</h2>" not in first + html and "<h2>Suggestions</h2>" not in first + html                # on the tab Agent review: no card
    assert "the weights are this organization&#x27;s own" in html


# ------------------------------------------------------------------------------------------------ the one round of changes
def abstract(h):
    att = read(h, package_docs(h, h.ref)["Cover sheet"])["file"]
    return dms(h).package_fields.held_words(h.db.get_file(att["blob"])[0], "docx")["abstract"]


def only_first(h, *lines):
    """A reviewer that makes ``lines`` its suggestions on the first criterion, and no other."""
    return lambda ctx, a: {**a, "suggestions": list(lines) if ctx["context"][NEXT].get("criterion") == "Technical merit" else []}


def test_the_analyst_is_given_only_what_it_may_act_on_and_what_it_did_is_kept_beside_each(filled, monkeypatch):
    h, k = filled, cover(filled)
    watch(h, monkeypatch, only_first(h, better(h, "Take out the six years.", kind="wrong"), f"{k} | topic_title | better | some | agent | Shorten the title.",
                                     better(h, "Name the lead.", "pi_name").replace("| agent |", "| person |"), better(h, "Name the lead's degree.", "pi_name")))
    seen, inner = [], h.pack.standins["sbir-improve"]

    def improve(ctx):
        seen.append(ctx)
        return {**inner(ctx), "answer": {"changes": [f"{k} | abstract | We ran the workflow engine for twelve months. [[{engine_project(h)}]]"],
                                         "done": ["1 | done | It says twelve months, as the project's own document does.", "4 | left | No document gives a degree."]}}
    monkeypatch.setitem(h.pack.standins, "sbir-improve", improve)
    monkeypatch.setitem(h.pack.standins, "research:sbir-improve", lambda ctx: {"text": "Read."} if ctx.get("results") else
                        {"calls": [{"name": "sources_search", "args": {"query": "scientific workflow engine twelve months"}}]})
    begin(h)
    run = walk(h)
    (ctx,) = seen                                                                                # one round, one visit
    got = ctx["context"]["provider:sbir-changes"]
    assert [(s["n"], s["fields"]) for s in got["suggestions"]] == [(1, ["abstract"]), (4, ["pi_name"])] and "Shorten the title" not in str(got) and "Name the lead." not in str(got)
    assert {f["tag"] for f in got["fields"]} == {"abstract", "pi_name"} and CLAIM in str(got["fields"])
    assert abstract(h) == "We ran the workflow engine for twelve months."
    at = package_docs(h, h.ref)["Cover sheet"]
    assert dms(h).package_fields.still_filled(h, at, read(h, at))["abstract"] == {"from": engine_project(h), "by": "SBIR analyst agent"}
    assert {s["change"]: (s["state"], s["done"]) for s in held(h)["suggestions"] if s.get("done")} == {
        "Take out the six years.": ("done", "It says twelve months, as the project's own document does."), "Name the lead's degree.": ("open", "Not changed. No document gives a degree.")}
    assert len(held(h)["suggestions"]) == 4 and len(held(h)["rounds"]) == 2 and run["steps"]["improve"]["state"] == "done"


def test_a_workbook_the_analyst_changed_is_calculated_once_and_an_error_value_is_told(filled, monkeypatch):
    h = filled
    docs = package_docs(h, h.ref)
    k = h.key_of(docs["Cost workbook"])
    watch(h, monkeypatch, only_first(h, f"{k} | rate | better | some | agent | Ask for less.", better(h)))
    monkeypatch.setitem(h.pack.standins, "sbir-improve", lambda ctx: {"answer": {
        "changes": [f"{k} | rate | 91", f"{cover(h)} | abstract | Fewer words."], "done": ["1 | done | Asked for less.", "2 | done | Cut it."]}, "reason": "scripted"})
    asked, real = [], dms(h).package_fields.check_workbooks
    monkeypatch.setattr(dms(h).package_fields, "check_workbooks", lambda hub, refs: asked.append(list(refs)) or real(hub, refs))
    monkeypatch.setattr(dms(h).xlsx_formulas, "check", lambda data, until: {"checked": True, "errors": ["Inputs, Total: #VALUE!"]})
    begin(h)
    asked.clear()   # the analyst's own fill had it calculated too
    walk(h)
    ran = [str((e["data"].get("output") or {}).get("summary")) for e in h.db.events.find({"run_id": run_of(h, h.ref, WF)["id"], "action": "action.ran"})]
    assert [s for s in ran if "acted on" in s] == [
        f"2 of 2 suggestion(s) acted on, 2 field(s) changed. {k} Cost workbook shows 1 error value once it is calculated: Inputs, Total: #VALUE!."]
    assert asked == [sorted([docs["Cost workbook"], docs["Cover sheet"]])]   # every document it changed in one call: they share one time limit


def test_words_a_person_changed_meanwhile_are_left_and_so_is_every_field_that_was_not_offered(filled, monkeypatch):
    h, at = filled, package_docs(filled, filled.ref)["Cover sheet"]
    watch(h, monkeypatch, only_first(h, better(h)))
    monkeypatch.setitem(h.pack.guards, "sbir-improve", lambda *a: [])                    # whatever the agent answers, the write is what holds

    def improve(ctx):
        data = h.db.get_file(read(h, at)["file"]["blob"])[0]
        flat = dms(h).office_flip
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            xml = zf.read("word/document.xml").decode()
        assert "for six years" in xml
        att = h.add_file(h.member("ethan"), "Document", flat.rewrite(data, {"word/document.xml": xml.replace("for six years", "for a year").encode()}), "Cover sheet.docx", DOCX)
        h.update_record(h.member("ethan"), at, {"file": att})
        return {"answer": {"changes": [f"{cover(h)} | abstract | AGENT words", f"{cover(h)} | pi_name | AGENT words"], "done": ["1 | done | I did."]}, "reason": "scripted"}
    monkeypatch.setitem(h.pack.standins, "sbir-improve", improve)
    begin(h)
    walk(h)
    assert abstract(h) == CLAIM.replace("for six years", "for a year")
    data = h.db.get_file(read(h, at)["file"]["blob"])[0]
    assert "AGENT words" not in str(dms(h).package_fields.held_words(data, "docx"))
    (one,) = held(h)["suggestions"]
    assert one["state"] == "open" and len(held(h)["rounds"]) == 1                                  # nothing was changed, so it is not scored again


def test_a_change_that_does_not_fit_and_a_suggestion_not_answered_are_refused(filled, monkeypatch):
    h, k = filled, cover(filled)
    watch(h, monkeypatch, only_first(h, better(h)))
    tried = []
    monkeypatch.setitem(h.pack.standins, "sbir-improve", lambda ctx: (tried.append(1), {"answer": {}, "escalate": True, "reason": "I stop here."})[1])
    begin(h)
    for _ in range(10):
        if tried:
            break
        run_all_local(h, log=quiet)
    guard, ctx = h.pack.guards["sbir-improve"], {"run": {"record": h.ref}, "by": {"kind": "agent"}}
    good = {"changes": [f"{k} | abstract | Shorter."], "done": ["1 | done | Cut it."]}
    assert guard(good, ctx, h) == []
    for bad, said in (({"changes": [f"{k} | pi_name | Somebody"], "done": ["1 | left | No."]}, "not one of the fields"), ({"done": []}, "no line for: 1"), ({"changes": []}, "none of its fields"),
                      ({"changes": good["changes"] * 2}, "more than once"), ({"changes": [f"{k} | abstract | TBD"]}, "placeholder"), ({"changes": ["words"], "done": ["1 | left | No."]}, "do not read"), ({"done": ["1 | left | No."]}, "no suggestion about it is said to be done"),
                      ({"changes": [f"{k} | abstract | See https://x.example"]}, "web addresses"), ({"changes": [f"{k} | abstract | " + "x" * 4001]}, "at most 4000")):
        got = guard({**good, **bad}, ctx, h)
        assert len(got) == 1 and said in got[0] and got[0].startswith(ONCE), (bad, got)
        assert guard({**good, **bad}, {**ctx, "by": {"kind": "person"}}, h) == []
    # the agent gave it up: the SME goes on with nothing changed
    iid = item_for(h, run_of(h, h.ref, WF), "improve")
    h.engine.complete(h.member("ethan"), iid, {})
    walk(h, rounds=1)
    assert abstract(h) == CLAIM and held(h)["suggestions"][0]["done"].startswith("Not changed. Ethan") and len(held(h)["rounds"]) == 1


@pytest.mark.parametrize("words", ["TBD", "See https://x.example for it.", "x" * 4001])
def test_words_that_still_do_not_fit_when_they_are_saved_are_left_out_and_said(filled, monkeypatch, words):
    h = filled
    watch(h, monkeypatch, only_first(h, better(h)))
    tried = []
    monkeypatch.setitem(h.pack.standins, "sbir-improve", lambda ctx: (tried.append(1), {"answer": {"changes": [f"{cover(h)} | abstract | {words}"], "done": ["1 | done | Cut it."]}})[1])
    begin(h)
    walk(h)
    assert len(tried) == 2 and abstract(h) == CLAIM and held(h)["suggestions"][0]["done"].startswith("Not changed: the new words do not fit (")   # told once, then on


def test_a_field_that_signs_or_is_a_persons_to_answer_is_never_offered(filled, monkeypatch):
    h, pf = filled, dms(filled).package_fields
    watch(h, monkeypatch, only_first(h, better(h), better(h, "Name the lead.", "pi_name")))
    seen, inner = [], h.pack.standins["sbir-improve"]
    monkeypatch.setitem(h.pack.standins, "sbir-improve", lambda ctx: (seen.append([s["fields"] for s in ctx["context"]["provider:sbir-changes"]["suggestions"]]), inner(ctx))[1])
    monkeypatch.setattr(h._lib.fill, "signs", lambda tag, title: tag == "abstract")
    begin(h)
    while run_of(h, h.ref, WF)["steps"]["improve"]["state"] == "pending":
        assert alone(h, REVIEWER)
    offered = h._lib.changes.offered
    assert [s["fields"] for s in offered(h, h.ref)[0]] == [["pi_name"]]
    monkeypatch.setattr(pf, "definition_of", lambda defs, tag: {"key": tag, "tag": tag, "by": "person"} if tag == "pi_name" else None)
    assert offered(h, h.ref) == ([], {})


def test_one_round_of_changes_is_enforced_by_the_workflow_and_by_its_action(filled, monkeypatch):
    h = filled
    watch(h, monkeypatch, only_first(h, better(h), better(h, "Name the lead.", "pi_name")))
    monkeypatch.setitem(h.pack.standins, "sbir-improve", lambda ctx: {"answer": {"changes": [f"{cover(h)} | abstract | Other words."], "done": ["1 | done | Cut.", "2 | left | No."]}})
    begin(h)
    run = walk(h)
    assert len(h._lib.changes.offered(h, h.ref)[0]) == 1                                           # one is still an agent's to make
    act, who = h.pack.actions["sbir.pick-changes"], h.engine.automation_actor(run)
    assert act(h.engine, run, None, {}, who) == {"improve": False, "summary": "The round of changes was made already."}
    rounds = held(h)["rounds"]
    monkeypatch.setattr(lib(h), "assessment_of", lambda rec: {"rounds": rounds, "suggestions": [], "note": ""})
    assert act(h.engine, run, None, {}, who)["summary"] == "The round of changes was made already."
    monkeypatch.undo()
    for asked in (AGAIN, True):                                                                     # nor when its SME asked for the score, though it is the first
        assert act(h.engine, run, None, {"asked_again": asked}, who)["improve"] is False


def test_a_field_is_changed_only_for_a_suggestion_the_analyst_says_it_acted_on(filled, monkeypatch):
    h = filled
    watch(h, monkeypatch, only_first(h, better(h)))
    monkeypatch.setitem(h.pack.standins, "sbir-improve", lambda ctx: {"answer": {"changes": [f"{cover(h)} | abstract | Other words."], "done": ["1 | left | It is good as it is."]}})
    begin(h)
    walk(h)
    assert abstract(h) == CLAIM and held(h)["suggestions"][0]["done"] == "Not changed. It is good as it is." and len(held(h)["rounds"]) == 1


def test_an_analyst_without_the_skill_leaves_every_suggestion_for_a_person(filled, monkeypatch):
    h = filled
    h.db.members.set(AGENT, {"profile": {**h.member(AGENT)["profile"], "skills": ["sbir-fill"]}})
    watch(h, monkeypatch, only_first(h, better(h)))
    begin(h)
    run = walk(h)
    assert run["steps"]["improve"]["state"] == "skipped" and abstract(h) == CLAIM and held(h)["suggestions"][0]["commented"]


def test_a_document_that_cannot_be_written_is_said_and_holds_nothing_up(filled, monkeypatch):
    h = filled
    watch(h, monkeypatch, only_first(h, better(h)))

    def refuse(*a, **kw):
        raise HubError("somebody has it open")
    monkeypatch.setattr(lib(h), "change_fields", refuse)
    begin(h)
    walk(h)
    assert held(h)["suggestions"][0]["done"] == "Not changed: the document could not be written (somebody has it open)." and abstract(h) == CLAIM


@pytest.mark.parametrize("where,name", [("scores", "checks_for"), ("dms", "save_answer"), ("dms", "close_round"), ("changes", "offered"), ("dms", "place_comments")])
def test_whatever_goes_wrong_in_the_scoring_the_sme_gets_the_submission(filled, monkeypatch, where, name):
    h = filled

    def fail(*a, **kw):
        raise RuntimeError("something broke")
    monkeypatch.setattr({"scores": S(h), "dms": lib(h), "changes": h._lib.changes}[where], name, fail)
    if name == "close_round":
        monkeypatch.setattr(lib(h), "no_score", lambda *a, **kw: None)                              # it closes a round too
    begin(h)
    run = walk(h)
    assert run["status"] == "running" and (name == "close_round" or "The scoring stopped, because something in Nova went wrong (something broke)" in note(h))


def test_who_approves_is_told_the_score_and_a_submission_sent_back_is_not_scored_again(filled, monkeypatch):
    h = filled
    watch(h, monkeypatch, only_first(h, better(h), better(h, "Name the lead.", "pi_name").replace("| agent |", "| person |")))
    begin(h)
    walk(h)
    to_review(h, h.ref)
    step = h.workflow(WF)[0].step("manage")
    said = h.pack.providers[step.warn](h.engine, run_of(h, h.ref, WF), step, h.member("daniel"))
    assert said[0].startswith("Score: 3.0 of 5; before that, 3.0 of 5. An agent's estimate, not a prediction") and "suggestion" in said[-1]
    decide(h, "daniel", h.ref, WF, "manage", "send-back", comment="Say more of the team.")
    settle(h, h.ref)
    assert len(held(h)["rounds"]) == 2 and note(h) == ""


def test_a_volume_of_twenty_pages_and_110_fields_is_given_whole(filled, monkeypatch):
    h = filled
    big = {"ref": "Document/x", "key": "DOC-900", "title": "Technical volume", "fields": [{"key": f"field_{n}", "title": f"Field {n}", "state": "filled"} for n in range(110)],
           "sections": [{"heading": f"{n}. Part", "text": f"Part {n} says \u201cthis\u201d. " * 200} for n in range(1, 21)]}
    monkeypatch.setattr(lib(h), "read_package", lambda *a: [big])
    h.db.members.set(REVIEWER, {"profile": {**h.member(REVIEWER)["profile"], "model": "anthropic/claude-opus-5-5"}})
    begin(h)
    run, step = run_of(h, h.ref, WF), h.workflow(WF)[0].step("score")
    got = S(h).provide_documents(h.engine, run, step, h.member(REVIEWER))
    assert len(lib(h).words_of(big)) > 75000 and got["not_shown"] == [] and lib(h).words_of(big) in got["documents"][0]["words"] and "field_109" in got["documents"][0]["fields"]


# ------------------------------------------------------------------------------------------------ one more score, when the SME asks
def again(h, who="ethan"):
    """The SME asks for one more score, from their own task."""
    decide(h, who, h.ref, WF, "finish", AGAIN)


def test_the_sme_may_have_it_scored_again_while_it_is_with_them_and_nothing_is_changed(filled, monkeypatch, web):  # noqa: F811
    """What the workflow Score again did, now a way back to the review from the SME's own task (#535): a full review, as blind as the first, its score beside
    the others, no change in the documents, and the submission with its SME again."""
    h = filled
    seen = watch(h, monkeypatch, only_first(h, better(h), better(h, "Name the lead.", "pi_name")))
    begin(h)
    run = walk(h)
    assert h.engine.run(run["id"])["steps"]["improve"]["state"] == "done"
    pages = {who: "Score again" in call(web, "GET", f"/records/{h.ref}", token(h, who))[1] for who in ("ethan", "daniel")}
    assert pages == {"ethan": True, "daniel": False}
    before, n = abstract(h), len(seen)
    for lap in (3, 4):
        again(h)
        now = h.engine.run(run["id"])
        assert stage(h, h.ref) == "scoring" and read(h, h.ref)["status"] == "drafting" and now["status"] == "running"
        assert not h.db.items.find_one({"run_id": run["id"], "step_id": "finish", "status": {"$in": ["open", "claimed"]}})   # one at a time: there is no task to ask from
        walk(h)
        rounds = held(h)["rounds"]
        assert [r["title"] for r in rounds] == ["First score", "After the changes", "Score 3", "Score 4"][:lap] and rounds[-1]["closed"]
        assert all(c["score"] for c in rounds[-1]["criteria"]) and rounds[-1]["checks"] and all(c["done"] for c in rounds[-1]["checks"])
    now = h.engine.run(run["id"])
    assert (now["steps"]["improve"]["state"], now["steps"]["rescore"]["state"]) == ("skipped", "done") and len([r for r in h.engine.runs(record=h.ref) if r["workflow_id"] == WF]) == 1
    assert abstract(h) == before and stage(h, h.ref) == "drafting"
    scoring = [p for _, c, p in seen[n:] if DOCUMENTS in c["context"]]
    assert len(scoring) == 4 and not any(w in p for p in scoring for w in ("Name the lead.", "First score", "After the changes", "Score 3"))
    assert all(s["commented"] for s in held(h)["suggestions"] if s["state"] == "open")
    to_review(h, h.ref)                                                                            # and on to management from there
    assert stage(h, h.ref) == "review"


def test_after_management_sends_it_back_the_sme_may_have_it_scored_again_and_nobody_else(filled, monkeypatch):
    """In the run that takes a submission sent back: its SME's choice is there too, and the agent changes nothing."""
    h = filled
    begin(h)
    walk(h)
    to_review(h, h.ref)
    with pytest.raises(HubError):
        decide(h, "daniel", h.ref, WF, "manage", AGAIN)                                             # not a manager's to ask
    decide(h, "daniel", h.ref, WF, "manage", "send-back", comment="Say more of the team.")
    settle(h, h.ref)
    n, before = len(held(h)["rounds"]), abstract(h)
    again(h)
    walk(h)
    assert len(held(h)["rounds"]) == n + 1 and held(h)["rounds"][-1]["closed"] and abstract(h) == before
    assert read(h, h.ref)["returned_because"] == "Say more of the team."                            # and why it came back still stands


def test_a_first_score_the_sme_asks_for_changes_nothing_in_the_documents(filled, monkeypatch):
    """No reviewer agent when it was filled, one when the SME asks: the first score there is, and what it suggests is the SME's to act on."""
    h = filled
    watch(h, monkeypatch, only_first(h, better(h)))
    h.db.members.set(REVIEWER, {"status": "inactive"})
    begin(h)
    walk(h, rounds=1)
    assert held(h)["rounds"] == []
    h.db.members.set(REVIEWER, {"status": "active"})
    again(h)
    run = walk(h)
    assert [r["title"] for r in held(h)["rounds"]] == ["First score"] and h.engine.run(run["id"])["steps"]["improve"]["state"] == "skipped"
    assert abstract(h) == CLAIM and [s["state"] for s in held(h)["suggestions"]] == ["open"] and held(h)["suggestions"][0]["commented"]


def test_asked_to_score_again_with_no_reviewer_it_is_refused_in_words_and_stays_with_the_sme(filled):
    h = filled
    h.db.members.set(REVIEWER, {"status": "inactive"})
    begin(h)
    walk(h, rounds=1)
    was, moved = note(h), h.db.events.count({"action": "record.transitioned", "subject": h.ref})
    with pytest.raises(Invalid, match="No score was made: no agent here can do it"):
        again(h)
    assert stage(h, h.ref) == "drafting" and note(h) == was and h.db.events.count({"action": "record.transitioned", "subject": h.ref}) == moved


def test_asked_to_score_again_with_nothing_to_score_by_it_is_refused_in_words(filled):
    """No criteria any more, and nobody to make the checks: there is nothing the reviewer agent could do."""
    h = filled
    begin(h)
    walk(h)
    h.records.update("SbirSolicitation", (have := h.records.search("SbirSolicitation", limit=None)[0])["id"], {**have, "criteria": []})
    h.authz.delete([(f"exit:{WF}/verify", "taker", f"group:{REVIEWER}#member")])
    h.authz.write([(f"exit:{WF}/verify", "taker", "group:sbir-lead#member")])
    h._defs_reset()
    with pytest.raises(Invalid, match="No score was made: "):
        again(h)
    assert stage(h, h.ref) == "drafting" and len(held(h)["rounds"]) == 1


def test_the_sme_ends_a_score_they_asked_for_when_the_reviewer_is_late(filled):
    """The submission can't be sent on while it is scored again, so whoever asked can always have it back."""
    h = filled
    begin(h)
    walk(h)
    again(h)
    iid, sme = item_for(h, running(h, h.ref), "score"), h.member("ethan")
    h.engine._now = NOON + timedelta(hours=30)
    h.engine.tick(h.engine._now)
    notice = h.db.items.find_one({"kind": "notice", "escalates": iid, "assignee": {"$in": ["ethan", None]}})
    h.engine.take_over(sme, notice["_id"], "I go on.")
    h.engine.complete(sme, iid, {})
    walk(h, rounds=1)
    assert stage(h, h.ref) == "drafting" and "did not finish its scoring" in note(h) and held(h)["rounds"][-1]["closed"]


# ------------------------------------------------------------------------------------------------ the rules it is under
def test_its_words_reach_the_submission_only_by_the_one_unread_write(filled):
    h = filled
    wf = h.workflow(WF)[0]
    assert web_access.work_problems(wf, h.web_roles(), h.pack) == []
    source = json.loads((MODULE / "workflows" / f"{WF}.json").read_text())
    for piece in ("score", "verify", "improve", "rescore"):
        broken = json.loads(json.dumps(source))
        next(w for s in broken["state"] if s["id"] == "scoring" for w in s["work"] if w["id"] == piece)["save"].pop("unread")
        with pytest.raises(Invalid) as no:
            h.propose_workflow(h.member("sophie"), json.dumps(broken))
        assert any(piece in p for p in no.value.problems), (piece, no.value.problems)
    assert {"sbir-scoring-documents", "sbir-scoring-next", "sbir-changes"} <= set(h.pack.outside)
    assert REVIEWER in h.pack.internet["agents"] and REVIEWER not in h.pack.internet["comments"] and REVIEWER not in h.pack.internet["only"]


def test_a_hub_that_had_its_space_before_gets_the_reviewers_reach_by_the_modules_upgrade(filled):
    h = filled
    space = next(s for s in h.records.search("Space", limit=None) if s["name"] == "SBIR Documents")
    h.records.update("Space", space["id"], {**space, "reach_roles": [r for r in space["reach_roles"] if r != REVIEWER]})
    h.db.set_setting("pack_upgrades_done", [u for u in h.db.get_setting("pack_upgrades_done") or [] if u != "sbir-3-reviewer-reach"])
    h.run_pack_upgrades()
    assert REVIEWER in h.records.read("Space", space["id"])["reach_roles"]


def test_an_organization_whose_lists_name_the_old_exits_keeps_who_does_what(filled):
    """Its own access lists were written when each piece had a state, and Score again a workflow, of its own. The module's upgrade carries them over once; a list it has for a
    new name already is left."""
    h, act = filled, {"id": "hub", "kind": "automation", "name": "Nova"}
    pieces = {"score": [REVIEWER], "verify": [REVIEWER], "improve": [AGENT], "rescore": [REVIEWER], AGAIN: ["sbir-sme"]}

    def lists():
        return {x["id"]: x["groups"] for x in h.workflow_lists(WF)["exits"] if x["id"] in pieces}
    assert lists() == pieces
    for piece, old in (("score", "scored"), ("verify", "verified"), ("improve", "improved"), ("rescore", "rescored")):
        h.authz.delete([(f"exit:{WF}/{piece}", "taker", f"group:{pieces[piece][0]}#member")])
        h.authz.write([(f"exit:{WF}/{old}", "taker", f"group:{pieces[piece][0]}#member")])
    h.authz.delete([(f"exit:{WF}/{AGAIN}", "taker", "group:sbir-sme#member")])
    h.authz.write([("workflow:sbir-score-again", "starter", "group:sbir-sme#member"), (f"exit:{WF}/verify", "taker", "group:sbir-lead#member")])
    h._defs_reset()
    h.db.set_setting("pack_upgrades_done", [u for u in h.db.get_setting("pack_upgrades_done") or [] if u != "sbir-4-review-lists"])
    h.run_pack_upgrades()
    assert lists() == {**pieces, "verify": ["sbir-lead"]}
    assert [a["id"] for a in h.engine.agents_that_could(h.workflow(WF)[0].step("score"))] == [REVIEWER]
    sbir = next(m for m in h.pack.modules if m.id == "sbir")
    assert "sbir-score-again" in sbir.organization["replaces"] and not {"sbir-score-again"} & {w["workflow"].id for w in h.workflows()}   # an upgrade ends the runs of it there are
    assert h.carry_exit_lists(act, WF, {"score": "scored", "nowhere": "scored"}) == 0            # once, and never for what the workflow has not
    assert h.verify()["ok"] if "ok" in h.verify() else h.verify()["events"]
